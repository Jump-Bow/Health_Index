"""P1-4 檔案資料來源與資料流（監控設計批次 5，§4.1–§4.4、§4.7；T-I7–T-I24）WHY 測試（Rule 9）。

WHY：審查報告 P1-4——自動監控要從「會一直長大的資料來源」收資料，而現場的檔案會滾動（只留最近幾天）、變短、事後被
PI 補值或修正、一格寫著「Bad Input」。附錄 A3 C4 的失誤是：資料檔滾動或截短被**靜默略過**、只用產線代號記進度、
清單損毀仍回報成功。這些測試在下列任一情況回來時必須失敗：滾動或變短就停住（或默默略過）；已收的資料被改寫或
插回過去；同一筆資料重收；長大的檔撞到 10 萬列上限而永久停擺；每輪重讀沒變的檔；兩個程式同時收同一條資料流而
重複或遺失；刪掉重建同名的線接到舊進度；登錄壞了還回報成功；只改傳輸設定就整段重收。
"""
import json
import os
import sqlite3
import threading
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import demo, ingest
from health_index.deploy.ingest import SourceCatalog, SourceError

FEATURES = ["TI101", "PI201"]
MAPPING = {"timestamp": "time", "features": FEATURES, "units": {"TI101": "degC", "PI201": "bar"},
           "timezone": "Asia/Taipei", "sample_seconds": 60, "machine": "L1", "product": "A", "mode": "steady"}
CONTRACT = {"x_columns": FEATURES, "units": {"TI101": "degC", "PI201": "bar"}, "sample_seconds": 60,
            "timezone": "Asia/Taipei"}
T0 = pd.Timestamp("2026-10-08 00:00")


def _ti(i):
    return round(80.0 + 0.1 * np.sin(i / 7.0) + 0.01 * (i % 5), 6)


def _pi(i):
    return round(2.0 + 0.05 * np.cos(i / 5.0) + 0.002 * (i % 3), 6)


def _line(i, *, ti=None, pi=None, machine=None):
    t = (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M")
    cells = [t] + ([machine] if machine is not None else []) + [str(_ti(i) if ti is None else ti),
                                                               str(_pi(i) if pi is None else pi)]
    return ",".join(cells)


def _csv(idx, *, header=True, machine_col=False, override=None):
    """idx＝分鐘序號；override＝{分鐘: (ti, pi)}（字串原樣寫入）。"""
    override = override or {}
    head = "time," + ("machine," if machine_col else "") + "TI101,PI201\n"
    lines = []
    for i in idx:
        if isinstance(i, tuple):
            i, m = i
        else:
            m = "L1" if machine_col else None
        ti, pi = override.get(i, (None, None))
        lines.append(_line(i, ti=ti, pi=pi, machine=m))
    return (head if header else "") + "".join(x + "\n" for x in lines)


def _write(path, text):
    Path(path).write_bytes(text.encode("utf-8"))


def _setup(tmp_path, *, pattern="L1*.csv", mapping=None, name="A 線", start_after=None, settle=0):
    models, data, folder = tmp_path / "models", tmp_path / "ws", tmp_path / "share"
    for d in (models, data, folder):
        d.mkdir(exist_ok=True)
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    cat = SourceCatalog(data)
    spec = cat.save_spec({"kind": "file", "title": "A 線匯出檔",
                          "connection": {"folder": str(folder), "pattern": pattern,
                                         "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                   "sheet": None}, "settle_seconds": settle},
                          "mapping": dict(mapping or MAPPING)}, by="王小明", reason="測試")
    b = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=start_after, contract=CONTRACT,
                      by="王小明", reason="A 線開始自動監控")
    return cat, b, folder, reg, p, spec


def _rows(cat, b):
    src = cat.stream(b["stream_id"], FEATURES)
    return src.frame()


# ---------------------------------------------------------------- T-I7 資料夾

def test_ti7_folder_new_files_collected_unchanged_not_recollected_removed_only_noted(tmp_path):
    """T-I7 WHY：資料夾每天多一個匯出檔；新檔要逐一收，同一個檔沒變不能重收（重複的列會讓連續計數錯位），舊檔被
    匯出排程刪掉只是正常的保留期限，只能記一筆說明、不能影響進度。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1_d1.csv", _csv(range(0, 30)))
    _write(folder / "L1_d2.csv", _csv(range(30, 60)))
    _write(folder / "other.csv", _csv(range(100, 110)))  # 不符合檔名規則
    r1 = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r1.ok and r1.status == "new_rows" and r1.new_rows == 60
    r2 = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r2.ok and r2.status == "no_new_data" and r2.new_rows == 0 and r2.duplicate_rows == 0
    _write(folder / "L1_d3.csv", _csv(range(60, 90)))
    (folder / "L1_d1.csv").unlink()
    r3 = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r3.ok and r3.new_rows == 30
    assert any("L1_d1.csv" in n and "不在" in n for n in r3.notices), r3.notices
    fr = _rows(cat, b)
    assert len(fr) == 90 and fr["timestamp"].is_monotonic_increasing
    assert fr["source_ref"].iloc[0] == "L1_d1.csv:2" and fr["source_ref"].iloc[-1] == "L1_d3.csv:31"


# ---------------------------------------------------------------- T-I8 長大的 CSV

def test_ti8_growing_csv_reads_only_new_complete_lines(tmp_path):
    """T-I8 WHY：DCS 一直往同一個 CSV 後面寫；多了 5 列就只收 5 列；最後一行還沒寫完（沒換行）不能收成半行，
    寫完之後下一輪要補收，不能漏。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 10)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 10
    _write(f, _csv(range(0, 15)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 5 and r.duplicate_rows == 0
    partial = _csv(range(0, 15)) + _line(15)[:12]
    _write(f, partial)
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0
    _write(f, _csv(range(0, 17)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 2
    fr = _rows(cat, b)
    assert len(fr) == 17 and fr["TI101"].iloc[15] == pytest.approx(_ti(15))


# ---------------------------------------------------------------- T-I9 滾動、變短、疑似換檔

def test_ti9_rolling_file_keeps_collecting_and_reports_removed_head(tmp_path):
    """T-I9 WHY（P1-4）：只保留最近幾天的滾動檔每輪頭被剪、尾變長；這是正常的，不能停住（舊做法會永久停擺），
    也不能默默不說——要照常收新列並寫明「舊資料已從檔案移除」。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 120)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 120
    _write(f, _csv(range(60, 180)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.status == "new_rows" and r.new_rows == 60 and r.duplicate_rows == 60
    assert r.removed_head and r.removed_head["file"] == "L1.csv"
    assert len(_rows(cat, b)) == 180


def test_ti9_truncated_file_warns_but_keeps_monitoring(tmp_path):
    """T-I9 WHY（P1-4「檔案變短發警告」）：檔案被截短時已收的資料不刪、之後的新資料照收，但要橘字警告（不是錯誤，
    監控不能因此停）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 120)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(f, _csv(range(0, 90)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.truncated and r.truncated["file"] == "L1.csv"
    assert any("變短" in n for n in r.notices), r.notices
    assert len(_rows(cat, b)) == 120
    _write(f, _csv(range(0, 130)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 10 and len(_rows(cat, b)) == 130


def test_ti9_rewritten_history_over_5_percent_stops_this_line_loudly(tmp_path):
    """T-I9 WHY：只有「看起來像換成另一份資料」（比對範圍內 > 5% 的格子不同）才停住該線，而且要大聲停：ok=False、
    這批一列都不收、游標不動；之後修好來源就從原來的水位接著收（不從頭重算）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 120)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    changed = {i: (str(_ti(i) + 5), str(_pi(i))) for i in range(40, 100)}
    _write(f, _csv(range(0, 130), override=changed))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.status == "error" and r.error["code"] == "history_changed"
    assert "重新開始收" in r.error["message"] and r.new_rows == 0
    assert len(_rows(cat, b)) == 120
    _write(f, _csv(range(0, 130)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 10 and len(_rows(cat, b)) == 130


# ---------------------------------------------------------------- T-I10 重疊、更正、rebase

def test_ti10_overlap_is_duplicate_and_changed_value_keeps_first_and_is_recorded(tmp_path):
    """T-I10 WHY（lifecycle §6.2：X 的更正要「連回被更正版本、不覆寫既有報告」）：重疊的匯出檔是常態，重疊的列只計
    重複；同時間數值不同不能讓監控停擺，資料流保留第一次收到的值（已評分的結果才不會變），新值另存更正紀錄並醒目寫出。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1_d1.csv", _csv(range(0, 60)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(folder / "L1_d2.csv", _csv(range(50, 90), override={55: ("80.3", str(_pi(55)))}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 30 and r.duplicate_rows == 9 and r.corrections["changed"] == 1
    assert any("和第一次收到的不同" in n and "L1_d2.csv" in n for n in r.notices), r.notices
    fr = _rows(cat, b)
    assert fr["TI101"].iloc[55] == pytest.approx(_ti(55))
    fixes = cat.corrections(b["stream_id"])
    assert len(fixes) == 1 and fixes[0]["col"] == "TI101" and fixes[0]["later"] == pytest.approx(80.3)
    # 下一輪同一個檔沒變：不重複記更正
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.status == "no_new_data" and len(cat.corrections(b["stream_id"])) == 1
    # 檔案被重新匯出（頭少一列＝要整檔重新對帳），同一個不同的值再看到一次：更正紀錄不重複記、也不再橘字
    _write(folder / "L1_d2.csv", _csv(range(51, 91), override={55: ("80.3", str(_pi(55)))}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 1 and r.corrections["changed"] == 0 and len(cat.corrections(b["stream_id"])) == 1
    assert not any("和第一次收到的不同" in n for n in r.notices), r.notices


def test_ti10_rebase_starts_a_new_stream_from_given_time_with_audit(tmp_path):
    """T-I10 WHY：真的需要從某個時間重新收時（例如來源檔被整個換掉），要開新的資料流、從指定時間起收，並留下誰、
    什麼理由的紀錄；舊資料流保留不改。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 60)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    nb = cat.rebase(reg, p["id"], start_after="2026-10-08T00:29:00+08:00", by="李主任", reason="來源檔重新匯出")
    assert nb["stream_id"] != b["stream_id"] and nb["revision"] == b["revision"] + 1
    assert nb["by"] == "李主任" and nb["reason"] == "來源檔重新匯出" and nb["predecessor_stream_id"] == b["stream_id"]
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 30 and r.skipped_before_start == 30
    assert len(_rows(cat, b)) == 60  # 舊資料流不動
    assert cat.binding(reg, p["id"])["id"] == nb["id"]


def test_ti19_late_fill_keeps_stream_and_records_correction(tmp_path):
    """T-I19 WHY：PI 常常晚一點才補送原本空白的值；不能因此停監控，也不能改寫已評分的資料——資料流維持空值（當時
    已知），補送的值存進更正紀錄（晚到補值）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 60), override={30: ("", str(_pi(30)))}))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(f, "time,TI101,PI201\n" + "".join(_line(i) + "\n" for i in range(0, 65)))  # 重新匯出：第 30 分鐘有值
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.corrections["late_fill"] == 1 and r.corrections["changed"] == 0 and r.new_rows == 5
    fr = _rows(cat, b)
    assert np.isnan(fr["TI101"].iloc[30])
    assert cat.corrections(b["stream_id"])[0]["kind"] == "late_fill"


def test_ti20_float_spelling_difference_is_a_duplicate_not_a_correction(tmp_path):
    """T-I20 WHY：重新匯出時 80.1 變成 80.10000000001 只是浮點寫法不同，不是資料修正；算成更正會讓線狀態一直橘字。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1_a.csv", _csv(range(0, 20), override={10: ("80.1", "2.0")}))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(folder / "L1_b.csv", _csv(range(10, 25), override={10: ("80.10000000001", "2.0")}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.duplicate_rows == 10 and r.corrections["changed"] == 0 and r.new_rows == 5


# ---------------------------------------------------------------- T-I21／T-I22／T-I23 成本上限

def test_ti21_growing_csv_past_100k_rows_only_normalizes_new_rows(tmp_path, monkeypatch):
    """T-I21 WHY：每分鐘一筆約 69 天就超過 10 萬列；若每輪重新正規化整個檔，會撞匯入的 MAX_ROWS 上限而永久停擺。
    持續長大的檔每輪只正規化新增的列。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    n = 150_000
    times = (T0 + pd.to_timedelta(np.arange(n), unit="min")).strftime("%Y-%m-%d %H:%M")
    body = "time,TI101,PI201\n" + "".join(f"{t},{80 + (i % 7) * 0.1:.1f},{2 + (i % 3) * 0.01:.2f}\n"
                                          for i, t in enumerate(times))
    _write(f, body)
    r = cat.ingest_once(b["stream_id"], registry_path=reg, max_rows=200_000)
    assert r.ok and r.new_rows == n, r.error
    sizes = []
    real = ingest.normalize_frame
    monkeypatch.setattr(ingest, "normalize_frame", lambda frame, mapping, **kw: (sizes.append(len(frame)),
                                                                                 real(frame, mapping, **kw))[1])
    extra = "".join(_line(n + i) + "\n" for i in range(5))
    with open(f, "ab") as fh:
        fh.write(extra.encode())
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 5 and sizes and max(sizes) == 5, sizes
    assert len(cat.stream(b["stream_id"], FEATURES)) == n + 5


def test_ti22_many_old_files_are_read_over_several_rounds_without_skips(tmp_path):
    """T-I22 WHY：第一次綁一個累積了很多舊檔的資料夾，不能一輪卡死（Rule 6），也不能跳檔或重收；剩下的寫進 pending，
    畫面才能說「還有 N 個檔等下一輪讀」。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    for k in range(120):
        _write(folder / f"L1_{k:03d}.csv", _csv(range(k * 3, k * 3 + 3)))
    pend = []
    for _ in range(3):
        r = cat.ingest_once(b["stream_id"], registry_path=reg, max_files=50)
        assert r.ok
        pend.append(len(r.pending.get("files") or []))
    assert pend == [70, 20, 0]
    fr = _rows(cat, b)
    assert len(fr) == 360 and fr["timestamp"].is_monotonic_increasing and fr["timestamp"].is_unique


def test_ti23_unchanged_files_are_not_opened(tmp_path, monkeypatch):
    """T-I23 WHY（Rule 6）：資料夾裡一年份的日檔，每 5 分鐘全部重讀是浪費；大小與修改時間沒變的檔不讀內容。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    for k in range(5):
        _write(folder / f"L1_{k}.csv", _csv(range(k * 10, k * 10 + 10)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    opened = []
    real = ingest._read_bytes
    monkeypatch.setattr(ingest, "_read_bytes", lambda path: (opened.append(Path(path).name), real(path))[1])
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.status == "no_new_data" and opened == []
    _write(folder / "L1_9.csv", _csv(range(90, 95)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    assert opened == ["L1_9.csv"]


# ---------------------------------------------------------------- T-I11–T-I14

def test_ti11_late_earlier_rows_are_counted_not_inserted(tmp_path):
    """T-I11 WHY：評分游標用列號；把晚到的較早資料插回過去，已評分的時段就錯位。只計數、畫面寫可另做事後檢查。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1_b.csv", _csv(range(100, 130)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(folder / "L1_a.csv", _csv(range(90, 100)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.late_rows == 10 and r.new_rows == 0
    fr = _rows(cat, b)
    assert len(fr) == 30 and fr["source_ref"].iloc[0] == "L1_b.csv:2"


def test_ti12_deleted_and_recreated_line_has_no_binding(tmp_path):
    """T-I12 WHY（C4「只用產線代號記進度」）：刪掉再建同名的線不是同一條線，不能接到舊的資料來源與進度。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path)
    assert cat.binding(reg, p["id"])["stream_id"] == b["stream_id"]
    demo.delete_process(reg, p["id"], by="王小明", at="2026-02-01T00:00:00+08:00", reason="重建")
    assert cat.binding(reg, p["id"]) is None
    q = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-03-01T00:00:00+08:00")
    assert cat.binding(reg, q["id"]) is None
    _write(folder / "L1.csv", _csv(range(0, 10)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "config" and len(cat.stream(b["stream_id"], FEATURES)) == 0


def test_ti13_corrupt_registry_is_never_reported_as_success(tmp_path):
    """T-I13 WHY（C4「清單損毀仍回報成功」）：登錄讀不到時，收資料必須明講失敗，不能當成「沒有新資料」。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 10)))
    Path(reg).write_text("{broken", encoding="utf-8")
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "registry_unreadable" and r.status == "error"
    with pytest.raises(Exception, match="registry|登錄|無法"):
        cat.binding(reg, p["id"])


def test_ti14_two_writers_on_one_stream_one_succeeds_one_busy(tmp_path, monkeypatch):
    """T-I14 WHY（報告 §3.3 併寫遺失的教訓）：網頁「立即檢查」與排程同時收同一條資料流，不能重複追加、也不能遺失。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 40)))
    barrier = threading.Barrier(2)
    real = ingest._read_cursor

    def slow(con):
        out = real(con)
        barrier.wait(timeout=10)
        return out
    monkeypatch.setattr(ingest, "_read_cursor", slow)
    results = []

    def go():
        results.append(SourceCatalog(cat.root).ingest_once(b["stream_id"], registry_path=reg))
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=30)
    statuses = sorted(r.status for r in results)
    assert statuses == ["busy", "new_rows"], [(r.status, r.error) for r in results]
    assert [r.ok for r in results if r.status == "busy"] == [False]
    assert len(cat.stream(b["stream_id"], FEATURES)) == 40


# ---------------------------------------------------------------- T-I15–T-I18

def test_ti15_gradual_excursion_past_range_is_collected_and_flagged(tmp_path):
    """T-I15 WHY：監控中「數值逐步越過量測極限」若擋下，等於停止監控一條可能正在偏移的線；照收（該格無效）並醒目
    指名參數。"""
    mapping = {**MAPPING, "valid_ranges": {"TI101": [None, 81.0]}}
    cat, b, folder, reg, *_ = _setup(tmp_path, mapping=mapping)
    over = {i: (f"{80.5 + 0.1 * (i - 20):.2f}", str(_pi(i))) for i in range(20, 40)}
    _write(folder / "L1.csv", _csv(range(0, 40), override=over))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 40 and r.suspected_excursion == ["TI101"]
    assert np.isnan(_rows(cat, b)["TI101"].iloc[-1])


def test_ti16_stream_scores_equal_one_shot_replay_and_old_state_is_rejected(tmp_path):
    """T-I16 WHY：資料層分次長大不能改變評分結果（同一套窗、同一個連續計數）；換資料流後拿舊的 RunnerState 一定要
    拋錯，不能沿用舊計數（C4）。"""
    from health_index.deploy.bundle import build_bundle
    from health_index.deploy.runner import RunnerState, poll_once
    from health_index.deploy.sources import FrameSource
    from health_index.health import HealthIndex
    cat, b, folder, reg, p, spec = _setup(tmp_path)
    rng = np.random.default_rng(3)
    n = 400
    x = rng.normal(size=(n, 2)) * [0.2, 0.01] + [80, 2]
    x[300:, 0] += 2.0
    times = (T0 + pd.to_timedelta(np.arange(n), unit="min")).strftime("%Y-%m-%d %H:%M")
    rows = [f"{t},{float(a)!r},{float(c)!r}" for t, (a, c) in zip(times, x)]
    golden = x[:200]
    bundle = build_bundle("A", HealthIndex().fit(golden), FEATURES, golden=golden, created_at="t", window=20)
    f = folder / "L1.csv"
    st = RunnerState()
    got = []
    for cut in (130, 260, 400):
        _write(f, "time,TI101,PI201\n" + "".join(r + "\n" for r in rows[:cut]))
        assert cat.ingest_once(b["stream_id"], registry_path=reg).ok
        src = cat.stream(b["stream_id"], FEATURES)
        out, st = poll_once(bundle, src, st, window=20, step=20, compute_fwer=False)
        got += out
    ref, _ = poll_once(bundle, FrameSource(pd.DataFrame(x, columns=FEATURES), FEATURES), RunnerState(), window=20,
                       step=20, compute_fwer=False)
    assert [(s.start, s.end, s.raw_alarm, s.persisted_alarm, s.consecutive) for s in got] == \
           [(s.start, s.end, s.raw_alarm, s.persisted_alarm, s.consecutive) for s in ref]
    assert np.allclose([s.health_index for s in got], [s.health_index for s in ref])
    assert any(s.persisted_alarm for s in got)
    nb = cat.rebase(reg, p["id"], start_after="2026-10-08T05:00:00+08:00", by="王小明", reason="換資料流")
    _write(f, "time,TI101,PI201\n" + "".join(r + "\n" for r in rows))
    cat.ingest_once(nb["stream_id"], registry_path=reg)
    with pytest.raises(ValueError, match="identity"):
        poll_once(bundle, cat.stream(nb["stream_id"], FEATURES), st, window=20, step=20, compute_fwer=False)


def test_ti17_binding_rejects_unit_mismatch_with_new_spec_revision(tmp_path):
    """T-I17 WHY：本版不自動換算單位；資料來源設定改成另一個單位時，綁定要被拒、指名參數與兩個單位（否則 °C 的模型
    會拿 K 的資料評分）。"""
    cat, b, folder, reg, p, spec = _setup(tmp_path)
    new = cat.save_spec({**{k: spec[k] for k in ("id", "kind", "title", "connection")},
                         "mapping": {**MAPPING, "units": {"TI101": "K", "PI201": "bar"}}},
                        by="王小明", reason="改單位", expected_revision=spec["revision"])
    with pytest.raises(SourceError) as exc:
        cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                      reason="改綁", expected_revision=b["revision"], spec_revision=new["revision"])
    assert "TI101" in str(exc.value) and "degC" in str(exc.value) and "K" in str(exc.value)
    assert cat.binding(reg, p["id"])["id"] == b["id"]


def test_ti18_other_machines_ignored_and_bound_machine_time_backwards_names_row(tmp_path):
    """T-I18 WHY：一條線＝一個機台；別的機台的列交錯是正常的（只計數），但綁定機台自己的時間倒退是資料錯誤，要指名
    原檔列，不能默默排序。"""
    mapping = {k: v for k, v in MAPPING.items() if k != "machine"}
    mapping["machine_column"] = "machine"
    cat, b, folder, reg, *_ = _setup(tmp_path, mapping=mapping)
    idx = [x for i in range(0, 20) for x in ((i, "L1"), (i, "L2"))]
    _write(folder / "L1.csv", _csv(idx, machine_col=True))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 20 and r.other_machine_rows == 20
    bad = [(i, "L1") for i in (20, 21, 23, 22, 24)]
    _write(folder / "L1_x.csv", _csv(bad, machine_col=True))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid" and "第 5 列" in r.error["message"], r.error
    assert len(_rows(cat, b)) == 20


def test_ti18_time_going_back_before_watermark_inside_a_file_is_still_invalid(tmp_path):
    """T-I18 WHY：同一個檔裡時間倒退到已收過的時段（30、31、10、32），拆成「新列」與「舊列」各自看都是由早到晚；不能因此
    默默把第 10 分鐘當成晚到資料、繼續收——同一機台時間倒退一律擋下並指名原檔列。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1_a.csv", _csv(range(0, 30)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(folder / "L1_b.csv", _csv([30, 31, 10, 32]))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid" and "第 4 列" in r.error["message"], r.error
    assert len(_rows(cat, b)) == 30


# ---------------------------------------------------------------- T-I24 傳輸設定 vs 資料語意

def test_ti24_transport_change_keeps_stream_and_folder_change_continues_from_watermark(tmp_path):
    """T-I24 WHY：只改「等檔案寫完的秒數」這類傳輸設定不影響資料語意，不該換資料流、整段重評；改資料夾是換來源，要開
    新資料流，但從目前水位之後接續，不重收已收過的時段。"""
    cat, b, folder, reg, p, spec = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 30)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    s2 = cat.save_spec({**{k: spec[k] for k in ("id", "kind", "title", "mapping")},
                        "connection": {**spec["connection"], "settle_seconds": 30}},
                       by="王小明", reason="等久一點", expected_revision=1)
    b2 = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                       reason="改等待秒數", expected_revision=b["revision"], spec_revision=s2["revision"])
    assert b2["revision"] == 2 and b2["stream_id"] == b["stream_id"] and b2["spec"]["revision"] == 2
    new_folder = tmp_path / "share2"
    new_folder.mkdir()
    _write(new_folder / "L1.csv", _csv(range(0, 50)))
    s3 = cat.save_spec({**{k: spec[k] for k in ("id", "kind", "title", "mapping")},
                        "connection": {**spec["connection"], "folder": str(new_folder)}},
                       by="王小明", reason="換資料夾", expected_revision=2)
    b3 = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                       reason="換資料夾", expected_revision=2, spec_revision=s3["revision"])
    assert b3["stream_id"] != b["stream_id"] and b3["predecessor_stream_id"] == b["stream_id"]
    assert pd.Timestamp(b3["continues_from_ts"]) == pd.Timestamp("2026-10-08 00:29", tz="Asia/Taipei")
    r = cat.ingest_once(b3["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 20 and r.skipped_before_start == 30
    with pytest.raises(SourceError, match="版"):
        cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                      reason="過期的畫面", expected_revision=1)


# ---------------------------------------------------------------- Q-M3：沒宣告的文字

def test_qm3_undeclared_text_becomes_invalid_with_position_and_next_rows_continue(tmp_path):
    """Q-M3 WHY（使用者裁決 (b)）：自動監控遇到沒宣告的文字（Bad Input），只把那一格當無效值，該段變無法判讀，之後的
    資料照常收；並醒目指出是哪個檔、第幾列、哪個參數、什麼文字（不猜數值）。手動匯入仍擋（另一支測試）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 30), override={12: ("Bad Input", str(_pi(12)))}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 30
    assert r.invalid_text and r.invalid_text[0] == {"file": "L1.csv", "row": 14, "column": "TI101", "text": "Bad Input"}
    assert any("L1.csv 第 14 列" in n and "Bad Input" in n and "無效值代碼" in n for n in r.notices), r.notices
    fr = _rows(cat, b)
    assert np.isnan(fr["TI101"].iloc[12]) and np.isfinite(fr["TI101"].iloc[13])


def test_qm3_declared_text_code_is_counted_as_invalid_not_as_undeclared(tmp_path):
    """Q-M3 WHY：每個參數可以宣告文字型無效值代碼；宣告過的文字照宣告處理（計入該參數的無效筆數），不再被當成
    「沒宣告的文字」一直提醒。"""
    mapping = {**MAPPING, "invalid_codes": {"TI101": ["-9999", "Bad Input"]}}
    cat, b, folder, reg, *_ = _setup(tmp_path, mapping=mapping)
    _write(folder / "L1.csv", _csv(range(0, 30), override={12: ("Bad Input", str(_pi(12))), 13: ("-9999", "2")}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and not r.invalid_text and r.invalid_counts.get("TI101") == 2


# ---------------------------------------------------------------- st- 資料集

def test_st_dataset_resolves_whole_stream_via_environment(tmp_path, monkeypatch):
    """§3.3／§5.1 WHY：異常證據頁逐窗下鑽要用資料流本身（st-<資料流>），不能回播建模快照；名稱由解析器依環境變數
    找資料夾，任何程式都不用先註冊。找不到時講清楚，不改用別的資料。"""
    from health_index.adapters import registry
    from health_index.deploy import catalog, workspace_datasets
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 25)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(cat.root))
    name = workspace_datasets.stream_dataset_name(b["stream_id"])
    assert name == f"st-{b['stream_id']}" and registry.exists(name) and name not in registry.available()
    ds, gt = registry.build(name)
    assert list(ds.x_columns) == FEATURES and len(ds.frame) == 25 and not gt.golden_mask.any()
    assert ds.frame["timestamp"].dt.tz is not None and ds.frame["y_value"].isna().all()
    assert "A 線匯出檔" in catalog.describe(name)["title"]
    _write(folder / "L1.csv", _csv(range(0, 30)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    assert len(registry.build(name)[0].frame) == 30  # 快取鍵含列數：資料流長大後看得到新列
    other = "st-" + "0" * 32
    assert not registry.exists(other)
    with pytest.raises(ValueError, match="找不到"):
        registry.build(other)


# ---------------------------------------------------------------- B1 備份含資料流

def test_b1_backup_includes_stream_databases_and_refuses_journal(tmp_path, monkeypatch):
    """B1 WHY（P0-4）：搬移與備份不能漏掉資料流（那是已收的現場資料，來源檔可能已滾掉、找不回來）；資料流用 SQLite
    backup API 複製，有 -journal／-wal 時代表還有程式在寫，拒絕備份。"""
    import socket
    from health_index.deploy import storage
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 25)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    models = Path(reg).parent
    ctx = storage.StorageContext(models_dir=str(models), data_dir=str(cat.root), registry_path=reg,
                                 incidents_path=str(models / "incidents.json"))
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    used = []
    real = storage._sqlite_copy
    monkeypatch.setattr(storage, "_sqlite_copy", lambda src, dst: (used.append(Path(src).name), real(src, dst))[1])
    out = storage.backup(ctx, tmp_path / "bk", port=port)
    assert sorted(used) == sorted(["catalog.sqlite3", f"{b['stream_id']}.sqlite3"])
    name = f"workspace/streams/{b['stream_id']}.sqlite3"
    with zipfile.ZipFile(out) as z:
        assert name in z.namelist()
        copy = tmp_path / "copy.sqlite3"
        copy.write_bytes(z.read(name))
    con = sqlite3.connect(copy)
    try:
        assert con.execute("SELECT COUNT(*) FROM rows").fetchone()[0] == 25
    finally:
        con.close()
    journal = cat.root / "streams" / f"{b['stream_id']}.sqlite3-journal"
    journal.write_bytes(b"x")
    with pytest.raises(storage.StorageToolError, match="journal"):
        storage.backup(ctx, tmp_path / "bk2", port=port)


# ---------------------------------------------------------------- 等檔案寫完、只有表頭、Excel、格式錯誤

def test_settle_waits_for_rewritten_files_but_not_for_appends(tmp_path):
    """§4.4-1 WHY：修改時間在「等檔案寫完的秒數」內、而且不是單純往後寫（被整個重寫）的檔，這輪先不讀——讀到寫一半的
    檔會被誤判成「變短」；但單純往後寫的 CSV 照讀（最後一行沒換行就不收），否則每分鐘寫一次的檔永遠讀不到。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, settle=3600)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 10)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 10  # 新檔：照讀
    _write(f, _csv(range(0, 15)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 5   # 往後寫：照讀
    _write(f, _csv(range(5, 20)))                                              # 被重寫且剛改過：等寫完
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and r.pending["files"] == ["L1.csv"] and r.truncated is None


def test_header_only_file_is_not_an_error_and_later_rows_are_read(tmp_path):
    """WHY：匯出程式剛建立的檔可能只有表頭；這不是格式錯誤，不能讓這條線失敗。之後寫進來的列照收。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, "time,TI101,PI201\n")
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.status == "no_new_data"
    _write(f, _csv(range(0, 4)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 4


def test_excel_files_in_folder_are_collected(tmp_path):
    """WHY：現場也有 Excel 匯出；與 CSV 走同一套讀檔與正規化規則（表頭列、時區、無效值代碼）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, pattern="L1*.xlsx")
    rows = [((T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M"), _ti(i), _pi(i)) for i in range(12)]
    pd.DataFrame(rows, columns=["time", "TI101", "PI201"]).to_excel(folder / "L1_a.xlsx", index=False)
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 12, r.error
    assert _rows(cat, b)["source_ref"].iloc[0] == "L1_a.xlsx:2"


def test_renamed_column_fails_loudly_and_reports_nothing_half_done(tmp_path):
    """WHY（C4「失敗但回報成功」）：欄位改名時這批不收、ok=False、白話指名少了哪一欄；結果不能同時寫「新增／重複 N 列」
    這種沒發生的事。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1_a.csv", _csv(range(0, 10), override={3: ("Bad Input", "2")}))
    _write(folder / "L1_b.csv", "time,TI-101,PI201\n" + "".join(_line(i) + "\n" for i in range(10, 15)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "format" and "TI101" in r.error["message"] and "L1_b.csv" in r.error["message"]
    assert r.new_rows == 0 and r.duplicate_rows == 0 and r.notices == [] and r.invalid_text == []
    assert r.invalid_counts == {} and len(_rows(cat, b)) == 0
    assert cat.runs(b["stream_id"])[0]["ok"] is False and cat.stream_info(b["stream_id"])["consecutive_failures"] == 1


# ---------------------------------------------------------------- 等檔案寫完：被整個重寫的檔不得默默停住（第二輪驗證）

def test_settle_rewritten_rolling_file_is_never_silently_stuck(tmp_path):
    """P1-4／M10 WHY（第二輪驗證者重現）：滾動匯出常是每次整檔重寫（保留最近 N 列、往後多幾列），修改時間永遠「剛剛」。
    只用牆鐘判斷「還在寫」會讓這種檔在預設等待秒數（60 秒）下**永遠讀不到**，結果卻是 ok=True、「沒有新資料」——等於
    默默停住。修正後：被延後時收資料那一行要說「有檔還在寫、等下一輪」（不是沒有新資料、也不是每輪上限）；同一個檔
    連續延後 2 輪仍在改寫就照讀，並橘字寫明「一直在被改寫，已照讀」。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, settle=60)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 120)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 120  # 新檔：照讀
    texts = []
    for k, lo in enumerate((10, 20)):                                          # 每輪整檔重寫、修改時間都是剛剛
        _write(f, _csv(range(lo, lo + 120)))
        r = cat.ingest_once(b["stream_id"], registry_path=reg)
        assert r.ok and r.new_rows == 0 and r.pending["settle"] == ["L1.csv"], (r.pending, r.notices)
        assert not any("每輪最多" in n for n in r.notices), r.notices           # 原因不是每輪上限
        texts.append(ingest.collect_text(r.new_rows, r.pending))
    assert all("還在寫" in t and "沒有新資料" not in t for t in texts), texts
    _write(f, _csv(range(30, 150)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.status == "new_rows" and r.new_rows == 30 and not r.pending.get("settle"), (r.pending, r.notices)
    assert any("一直在被改寫" in n and "L1.csv" in n and "已照讀" in n for n in r.notices), r.notices
    assert len(_rows(cat, b)) == 150 and _rows(cat, b)["timestamp"].is_monotonic_increasing
    # 已知一直被改寫：之後只要每輪都還在改寫就每輪照讀（再等也等不到，等了只是落後），每輪橘字提醒調等待秒數
    _write(f, _csv(range(40, 160)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 10 and not r.pending.get("settle") and any("一直在被改寫" in n for n in r.notices)
    # 這個檔停下來（大小與修改時間沒變）：照讀、不再提醒；下一次又被改寫時重新從「等一輪」開始
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.status == "no_new_data" and not any("一直在被改寫" in n for n in r.notices)
    _write(f, _csv(range(50, 170)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and r.pending["settle"] == ["L1.csv"]


def test_settle_rewritten_file_that_stopped_changing_is_read_next_round(tmp_path):
    """§4.4-1 WHY：「還在寫」要和上一輪比——上一輪延後時記下的大小與修改時間這輪都沒變，代表已經寫完，就算修改時間
    仍在等待秒數內也要讀，不能再多等。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, settle=3600)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 60)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(f, _csv(range(10, 70)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and r.pending["settle"] == ["L1.csv"]
    r = cat.ingest_once(b["stream_id"], registry_path=reg)                    # 檔案沒再變
    assert r.ok and r.new_rows == 10 and not r.pending.get("settle")
    assert not any("一直在被改寫" in n for n in r.notices), r.notices


def test_settle_excel_rewritten_every_round_is_read_after_two_waits(tmp_path):
    """P1-4 WHY：Excel 匯出每次都是整檔重寫；每分鐘改寫一次的 Excel 在預設等待秒數下不能永遠讀不到。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, pattern="L1*.xlsx", settle=60)

    def put(lo, hi):
        rows = [((T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M"), _ti(i), _pi(i)) for i in range(lo, hi)]
        pd.DataFrame(rows, columns=["time", "TI101", "PI201"]).to_excel(folder / "L1_a.xlsx", index=False)
    for lo, hi in ((0, 10), (0, 12)):
        put(lo, hi)
        r = cat.ingest_once(b["stream_id"], registry_path=reg)
        assert r.ok and r.new_rows == 0 and r.pending["settle"] == ["L1_a.xlsx"], (r.pending, r.error)
    put(0, 14)
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 14 and any("一直在被改寫" in n for n in r.notices), (r.error, r.notices)


# ---------------------------------------------------------------- 時間倒退：只讀新增與整檔讀同一套規則、rebase 是出路

def _bad_growing():
    """一直長大的 CSV：0–19 分鐘之後，多一列時間倒退到第 18 分鐘，之後照常往後寫到第 30 分鐘。"""
    good = _csv(range(0, 20))
    bad = good + _line(18, ti=81.5) + "\n" + "".join(_line(i) + "\n" for i in range(20, 31))
    return good, bad


def test_time_backwards_same_verdict_whether_read_as_append_or_whole(tmp_path):
    """T-I18 WHY（第二輪驗證者重現）：同一份檔案，只讀新增時把倒退的那列當成「數值和第一次收到的不同」的更正收下，
    整檔讀（例如 rebase 之後）卻擋下——同一份資料兩種結論。兩種讀法都要拿新列和這個檔上一筆比，一律擋下並指名原檔列
    （第 22 列：表頭＋20 列之後的那一列）。"""
    good, bad = _bad_growing()
    verdicts = []
    for mode in ("append", "whole"):
        sub = tmp_path / mode
        sub.mkdir()
        cat, b, folder, reg, *_ = _setup(sub)
        f = folder / "L1.csv"
        if mode == "append":
            _write(f, good)
            assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 20
        _write(f, bad)
        r = cat.ingest_once(b["stream_id"], registry_path=reg)
        verdicts.append((r.ok, (r.error or {}).get("code"), "第 22 列" in str((r.error or {}).get("message"))))
        assert not r.corrections["changed"]
    assert verdicts == [(False, "data_invalid", True)] * 2, verdicts


def test_rebase_after_bad_rows_recovers_growing_file(tmp_path):
    """WHY（第二輪驗證者重現）：畫面給的出路「從某個時間之後重新開始收」必須真的能救回來——只有檔案開頭那段早於
    開始收的時間的列跳過，所以 rebase 到壞列之後就能恢復；data_invalid 的訊息也要寫出這條出路。"""
    good, bad = _bad_growing()
    cat, b, folder, reg, p, _ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, good)
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(f, bad)
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid"
    assert "重新開始收" in r.error["message"] and "移走" in r.error["message"], r.error
    nb = cat.rebase(reg, p["id"], start_after="2026-10-08T00:19:00+08:00", by="李主任", reason="跳過時間倒退的列")
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 11 and r.skipped_before_start == 21, (r.error, r.new_rows, r.skipped_before_start)
    with open(f, "ab") as fh:
        fh.write((_line(31) + "\n").encode())
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 1


def test_rebase_after_bad_file_lets_new_daily_files_in(tmp_path):
    """WHY（第二輪驗證者重現）：資料夾裡一個舊檔有時間倒退的列時，整批不收（§4.4-9）；但 rebase 到壞列之後必須讓
    之後每天的新檔收得進來，不能永久卡住。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path)
    _write(folder / "L1_0001.csv", _csv(range(0, 20)))
    cat.ingest_once(b["stream_id"], registry_path=reg)
    _write(folder / "L1_0002.csv", _csv([20, 21, 23, 22, 24]))
    _write(folder / "L1_0003.csv", _csv(range(25, 40)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid"
    nb = cat.rebase(reg, p["id"], start_after="2026-10-08T00:23:00+08:00", by="李主任", reason="跳過壞檔")
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 16, (r.error, r.new_rows)                    # 第 24 分鐘＋第 25–39 分鐘
    _write(folder / "L1_0004.csv", _csv(range(40, 50)))
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 10


def test_row_cap_inside_one_growing_file_never_reports_false_time_backwards(tmp_path):
    """WHY：每輪列數上限把同一個檔切成幾輪讀時，下一輪「只讀新增」拿來比的是**上次真正收進來的最後一列**，不能拿整個
    檔的最後一列（否則會把還沒收的列誤判成時間倒退而停住這條線）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path)
    _write(folder / "L1.csv", _csv(range(0, 30)))
    got = [cat.ingest_once(b["stream_id"], registry_path=reg, max_rows=12) for _ in range(3)]
    assert [(r.ok, r.new_rows) for r in got] == [(True, 12), (True, 12), (True, 6)], [(r.ok, r.error) for r in got]
    assert len(_rows(cat, b)) == 30


# ---------------------------------------------------------------- 時間倒退到「開始收的時間」以前：不能默默丟掉（第 3 輪）

def _reset_lines(start_minute, n):
    """匯出端時鐘被重設：時間蓋成一個月前（2026-09-08），早於開始收的時間。"""
    t0 = pd.Timestamp("2026-09-08 00:00")
    return "".join(f"{(t0 + pd.Timedelta(minutes=start_minute + j)).strftime('%Y-%m-%d %H:%M')},80.0,2.0\n"
                   for j in range(n))


def test_time_backwards_to_before_start_is_blocked_in_both_reads(tmp_path):
    """WHY（第 2 輪程式審查重現）：時間順序只看「開始收的時間之後」的列時，倒退到開始收的時間以前的列會被默默丟掉
    （ok=True、沒有提醒，只有畫面上看不到的 skipped_before_start 加一）——P1-4「不能默默停住」、Rule 12。只有檔案
    開頭那段早於開始收的時間的列可以跳過；從第一個要收的列開始，之後每一列都要檢查。兩種讀法都要擋下並指名
    第 22 列（表頭＋第 0–19 分鐘之後的那一列「00:02」）。"""
    head = _csv(range(0, 20))
    tail = _line(2) + "\n" + "".join(_line(i) + "\n" for i in range(20, 25))
    verdicts = []
    for mode in ("append", "whole"):
        sub = tmp_path / mode
        sub.mkdir()
        cat, b, folder, reg, *_ = _setup(sub, start_after="2026-10-08T00:05:00+08:00")
        f = folder / "L1.csv"
        if mode == "append":
            _write(f, head)
            assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 14
        _write(f, head + tail)
        r = cat.ingest_once(b["stream_id"], registry_path=reg)
        verdicts.append((r.ok, (r.error or {}).get("code"), "第 22 列" in str((r.error or {}).get("message"))))
    assert verdicts == [(False, "data_invalid", True)] * 2, verdicts


def test_exporter_clock_reset_never_shows_no_new_data_round_after_round(tmp_path):
    """WHY（第 2 輪程式審查重現）：已收到 00:19 之後，匯出端時鐘被重設、往後追加的列都蓋成一個月前（早於開始收的
    時間）。不能每輪 ok=True、顯示「收資料：沒有新資料」——那就是這條線默默停住。要擋下（data_invalid）並指名
    第一列倒退的原檔列。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, start_after="2026-10-07T23:00:00+08:00")
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 20)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 20
    text = _csv(range(0, 20))
    for k in range(3):
        text += _reset_lines(5 * k, 5)
        _write(f, text)
        r = cat.ingest_once(b["stream_id"], registry_path=reg)
        assert not r.ok and r.status != "no_new_data", (r.ok, r.status, r.skipped_before_start, r.notices)
        assert r.error["code"] == "data_invalid" and "第 22 列" in r.error["message"], r.error


def test_appended_rows_all_before_start_get_a_visible_notice(tmp_path):
    """WHY：rebase 到比檔案最後一列還晚的時間之後，這個檔「只讀新增」時新增的列還在開始收的時間以前（還在檔案開頭那段
    可以跳過的範圍）——可能是正常的（還沒到開始收的時間），也可能是匯出端時鐘被調過。不擋，但要醒目提醒「新增的 N 列
    時間都在開始收的時間以前，沒有收」，不能只在看不到的計數加一（否則 rebase 之後的時鐘重設也會默默停住）。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path)
    f = folder / "L1.csv"
    _write(f, _csv(range(0, 20)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 20
    nb = cat.rebase(reg, p["id"], start_after="2026-10-08T00:30:00+08:00", by="李主任", reason="從 00:30 之後重新收")
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and r.skipped_before_start == 20
    _write(f, _csv(range(0, 20)) + _reset_lines(0, 5))
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and r.skipped_before_start == 5
    assert any("新增的 5 列" in n and "開始收的時間" in n and "沒有收" in n for n in r.notices), r.notices


def test_new_file_entirely_before_start_after_data_flowing_gets_a_notice(tmp_path):
    """WHY：每天一個新檔的匯出，時鐘被重設後新檔的時間全部早於開始收的時間；這條線已經在收資料（有進度）時，整個新檔
    被跳過不能只在看不到的計數加一，要醒目提醒。第一次收（還沒有進度）資料夾裡本來就有的舊檔不提醒（那是正常的）。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, start_after="2026-10-08T00:09:00+08:00")
    _write(folder / "L1_0000.csv", _csv(range(0, 10)))
    _write(folder / "L1_0001.csv", _csv(range(10, 20)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 10 and r.skipped_before_start == 10
    # 第一次收時資料夾裡本來就有的舊檔不提醒（第 3 輪程式審查：原本比對「開始收的時間以前」，實際文字中間夾著括號，
    # 斷言恆成立；改比對「沒有收」）
    assert not any("沒有收" in n for n in r.notices), r.notices
    _write(folder / "L1_0002.csv", "time,TI101,PI201\n" + _reset_lines(0, 5))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and r.skipped_before_start == 5
    assert any("L1_0002.csv" in n and "開始收的時間" in n and "以前，沒有收" in n for n in r.notices), r.notices


def test_daily_file_with_clock_moved_back_days_after_start_still_gets_a_notice(tmp_path):
    """WHY（批次 5 第 3 輪驗證 blocking，主代理修正）：每天一個新檔的匯出，時鐘被往回調幾天、但仍晚於開始收的時間；
    資料流已超過比對範圍（2,000 列）時，新檔整份只進「比對範圍以前的舊列」計數，每輪 ok=True、「沒有新資料」、沒有任何
    提醒——這條線就默默停住（P1-4、Rule 12）。依 Q-M2，開始收的時間預設是建模資料最後一筆，通常早好幾週，這才是最
    可能撞到的情況。新出現的檔整份都不晚於已收到的時間時，一律醒目提醒；第一次收時資料夾裡本來就有的舊檔不提醒。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, start_after="2026-09-01T00:00:00+08:00")
    _write(folder / "L1_1008.csv", _csv(range(0, ingest.COMPARE_ROWS + 100)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == ingest.COMPARE_ROWS + 100 and not any("沒有收" in n for n in r.notices)
    for day in (5, 6):  # 兩天的新檔，時間蓋成 10/05、10/06：早於已收到的 10/08–10/09，但晚於開始收的 09/01
        t0 = pd.Timestamp(f"2026-10-0{day} 00:00")
        body = "".join(f"{(t0 + pd.Timedelta(minutes=j)).strftime('%Y-%m-%d %H:%M')},80.0,2.0\n" for j in range(60))
        _write(folder / f"L1_10{day:02d}x.csv", "time,TI101,PI201\n" + body)
        r = cat.ingest_once(b["stream_id"], registry_path=reg)
        assert r.ok and r.new_rows == 0
        assert any(f"L1_10{day:02d}x.csv" in n and "不晚於已收到的資料" in n and "沒有收新資料" in n
                   for n in r.notices), (r.status, r.notices)


def test_new_file_before_start_gets_a_notice_even_before_any_row_was_collected(tmp_path):
    """WHY（批次 5 第 3 輪程式審查 minor E7，主代理修正）：綁定時匯出端時鐘就已經錯了，資料流一列都還沒收進來（沒有
    進度）；之後幾輪新出現的檔整份早於開始收的時間時，原本不提醒，這條線會一直顯示「沒有新資料」。只有這條資料流的
    第一輪（資料夾裡本來就有的舊檔）不提醒。"""
    cat, b, folder, reg, *_ = _setup(tmp_path, start_after="2026-10-08T00:30:00+08:00")
    _write(folder / "L1_0000.csv", _csv(range(0, 10)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0 and not any("沒有收" in n for n in r.notices)
    _write(folder / "L1_0001.csv", _csv(range(10, 20)))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 0
    assert any("L1_0001.csv" in n and "開始收的時間" in n and "沒有收" in n for n in r.notices), r.notices


# ---------------------------------------------------------------- T-LS9 標籤空白、模式看不懂時的出路（GAP-R1.1.3.1 批 1，A6）

LABEL_MAPPING = {**{k: v for k, v in MAPPING.items() if k != "product"}, "product_column": "prod"}


def _label_csv(idx, *, prod=None, mode=None):
    """time,prod[,mode],TI101,PI201；prod／mode＝{分鐘: 值}（沒列的分鐘：產品 A；mode 給了才有模式欄，預設 steady）。"""
    head = "time,prod," + ("mode," if mode is not None else "") + "TI101,PI201\n"
    lines = []
    for i in idx:
        t = (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M")
        cells = [t, (prod or {}).get(i, "A")] + ([mode.get(i, "steady")] if mode is not None else []) + [str(_ti(i)),
                                                                                                         str(_pi(i))]
        lines.append(",".join(cells))
    return head + "".join(x + "\n" for x in lines)


def _restart_time(message):
    """出路句「時間填 {時間} 或更晚」裡的時間文字（值班人員要貼進「重新開始收」那一格的就是它）。"""
    assert "時間填 " in message and " 或更晚" in message, message
    return message.split("時間填 ", 1)[1].split(" 或更晚", 1)[0]


def _rebase_like_the_button(data_dir, reg, pid, at):
    """照訊息的時間按「重新開始收」：走按鈕實際呼叫的純函式（先經 _parse_time 再交給 rebase；補-12、獨立檢查 F4）。"""
    from frontend.data_sources import rebase_action
    out = rebase_action(data_dir, reg, pid, {"at": at, "actor": "值班 林", "reason": "照收資料失敗的訊息重新開始收"})
    assert out["ok"], out
    return out["binding"]


def test_tls9_file_blank_product_names_rows_whom_to_notify_and_a_restart_time_that_really_works(tmp_path):
    """T-LS9 (1) WHY：線停收時，值班人員要知道是哪幾列、找誰、怎麼救；出路一定要走得通——時間給錯（例如給第一列空白、
    或沒有時差而貼不進那一格），照著重新開始收也救不回來。時間要**等於最後一列空白本身**：開始收的時間那一列本身不收，
    給它就夠；再晚（例如下一分鐘、下一整秒）會少收空白之後第一筆好資料（補-4 理由第 3 點）。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path, mapping=LABEL_MAPPING)
    _write(folder / "L1_a.csv", _label_csv(range(0, 10)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 10
    _write(folder / "L1_b.csv", _label_csv(range(10, 20), prod={10: "", 11: ""}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid", r.error
    msg = r.error["message"]
    assert msg.startswith("L1_b.csv：prod（產品欄）有 2 列空白：第 2～3 列（時間「2026-10-08 00:10」～「2026-10-08 00:11」）"), msg
    assert "這條線先停住" in msg and "通知負責這條線資料來源的工程師" in msg
    assert "模式填 maintenance" not in msg  # 模式是固定值：沒有模式欄可以填（F1）
    at = _restart_time(msg)
    assert at == pd.Timestamp("2026-10-08 00:11", tz="Asia/Taipei").isoformat() == "2026-10-08T00:11:00+08:00"
    assert len(_rows(cat, b)) == 10  # 這批一列都沒收
    nb = _rebase_like_the_button(tmp_path / "ws", reg, p["id"], at)
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 8, r.error
    fr = _rows(cat, nb)
    assert pd.Timestamp(fr["timestamp"].iloc[0]) == pd.Timestamp("2026-10-08 00:12", tz="Asia/Taipei")  # 空白後第一筆


def test_tls9_file_mode_codes_tell_whom_to_notify_and_never_send_people_to_settings_that_do_not_exist(tmp_path):
    """T-LS9 (2) WHY：檔案資料流的欄位對應是綁定時從建模用的資料版本整份複製來的，產線頁沒有地方改；初稿的訊息叫人
    去「改這份資料來源設定」，是畫面上不存在的死路（違反使用者 10/10 Q2「沒有死路」）。出路只能是請匯出端寫成三個值
    （建模前在 Excel 換過代碼的，放進資料夾的檔也要同樣換）。"""
    mapping = {**{k: v for k, v in LABEL_MAPPING.items() if k != "mode"}, "mode_column": "mode"}
    cat, b, folder, reg, *_ = _setup(tmp_path, mapping=mapping)
    _write(folder / "L1.csv", _label_csv(range(0, 10), mode={i: "RUN" for i in range(10)}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid", r.error
    msg = r.error["message"]
    assert "mode（模式欄）有 10 列不是 steady、transition、maintenance（例如「RUN」10 列）" in msg, msg
    assert "通知" in msg and "steady" in msg and "在產線頁不能改" in msg and "同樣換過" in msg
    for dead_end in ("改這份資料來源設定", "改選", "固定模式"):
        assert dead_end not in msg, msg
    assert len(_rows(cat, b)) == 0


def test_tls9_file_blank_machine_says_restarting_cannot_help_and_to_fix_or_move_the_file(tmp_path):
    """T-LS9 (3) WHY：檔案資料夾的機台欄在讀檔時整個檔都檢查（在「只收開始收的時間之後」那道篩選之前），所以
    「從某個時間之後重新開始收」救不了；訊息要直接說要修正這個檔或把它移出資料夾，不能給一個照填也沒用的時間。"""
    mapping = {k: v for k, v in MAPPING.items() if k != "machine"}
    mapping["machine_column"] = "machine"
    cat, b, folder, reg, *_ = _setup(tmp_path, mapping=mapping)
    _write(folder / "L1.csv", _csv([(0, "L1"), (1, ""), (2, "L1")], machine_col=True))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid", r.error
    msg = r.error["message"]
    assert "machine（機台欄）有 1 列空白：第 3 列" in msg, msg
    assert "移出資料夾" in msg and "救不了" in msg and "時間填" not in msg


def test_tls9_file_restart_time_is_never_before_what_was_already_collected(tmp_path):
    """T-LS9 (7) WHY（補-4 理由第 4 點、獨立檢查 F5）：檔案被整份重寫時，已收過的舊列也會再檢查一次；舊列被改成空白時，
    訊息給的時間若是那一列（早於已收到的時間），照填會在新資料流重收舊資料流已經有的時段，違反「不重收、不重評已收過的
    時段」。時間要取已存的水位（第 29 分），重新開始收之後只收第 30 分以後。"""
    cat, b, folder, reg, p, _ = _setup(tmp_path, mapping=LABEL_MAPPING)
    _write(folder / "L1.csv", _label_csv(range(0, 30)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 30
    _write(folder / "L1.csv", _label_csv(range(0, 40), prod={10: ""}))
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid", r.error
    msg = r.error["message"]
    assert "第 12 列（時間「2026-10-08 00:10」）" in msg, msg
    at = _restart_time(msg)
    assert at == "2026-10-08T00:29:00+08:00", msg
    nb = _rebase_like_the_button(tmp_path / "ws", reg, p["id"], at)
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 10, r.error
    fr = _rows(cat, nb)
    assert pd.Timestamp(fr["timestamp"].iloc[0]) == pd.Timestamp("2026-10-08 00:30", tz="Asia/Taipei")


def test_tls9_file_restart_time_uses_what_was_stored_before_this_round_not_rows_read_earlier_in_the_failed_round(tmp_path):
    """T-LS9 (7b) WHY（補-4 擇定第 1 點）：同一輪先讀的檔會把「讀到哪裡」往前推，但這一輪因為後面的檔標籤空白而失敗時，
    那些列一列都沒存。訊息給的時間若用這個被推過的位置（第 35 分），照填會把第 30～35 分永遠跳過；要用這一輪開始前
    已存的位置（第 29 分）。（(7) 只有一個檔，殺不掉「改用 self.wm」這個變異，這條補上。）"""
    cat, b, folder, reg, p, _ = _setup(tmp_path, mapping=LABEL_MAPPING)
    _write(folder / "L1_a.csv", _label_csv(range(0, 20)))
    _write(folder / "L1_b.csv", _label_csv(range(20, 30)))
    assert cat.ingest_once(b["stream_id"], registry_path=reg).new_rows == 30
    _write(folder / "L1_0.csv", _label_csv(range(15, 36)))  # 第一筆比 L1_b 早 → 這一輪先讀：新列 30～35
    _write(folder / "L1_b.csv", _label_csv(range(20, 30), prod={25: ""}))  # 已收過的第 25 分被改成空白
    r = cat.ingest_once(b["stream_id"], registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid" and r.error["message"].startswith("L1_b.csv："), r.error
    at = _restart_time(r.error["message"])
    assert at == "2026-10-08T00:29:00+08:00", r.error["message"]
    nb = _rebase_like_the_button(tmp_path / "ws", reg, p["id"], at)
    r = cat.ingest_once(nb["stream_id"], registry_path=reg)
    assert r.ok and r.new_rows == 6, r.error
