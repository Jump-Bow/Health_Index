"""自動監控的「收資料」路徑（監控設計批次 5：§6.2、§6.5-1／2、§9.1、§9.5；M9、M10、M24）WHY 測試（Rule 9）。

WHY：綁了資料來源的線，自動監控每輪要向來源收新資料；沒有現役模型的線**只收資料**，畫面必須讓人一眼看出「沒有在
評分、也不會開待辦」——不能顯示綠燈或「正常」，否則就是「看起來有在監控、其實沒有」（C4 同類）。來源出問題（疑似
換檔）時那條線要大聲失敗（結束碼 1），其他線照常；修好之後從原來的水位接著收，不從頭重算。
"""
import json
import sqlite3
from pathlib import Path

import pytest

from health_index.deploy import demo, monitor, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore
from health_index.deploy.ingest import SourceCatalog
from test_ingest_file import CONTRACT, MAPPING, _csv, _write

_NOW = "2026-10-08T09:00:00+08:00"
_LATER = "2026-10-08T09:05:00+08:00"


def _line(tmp_path, reg, data, name, folder, settle=0):
    p = demo.create_process(reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    cat = SourceCatalog(data)
    spec = cat.save_spec({"kind": "file", "title": f"{name}匯出檔",
                          "connection": {"folder": str(folder), "pattern": "L1*.csv",
                                         "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                   "sheet": None}, "settle_seconds": settle},
                          "mapping": dict(MAPPING)}, by="王小明", reason="測試")
    b = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                      reason="開始自動監控")
    return p, b


def _env(tmp_path):
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    data.mkdir()
    return str(models), str(data), str(models / "registry.json")


def _body(data, p):
    con = sqlite3.connect(Path(data) / "catalog.sqlite3")
    try:
        r = con.execute("SELECT body FROM monitor_lines WHERE line_key=?",
                        (monitor.line_key(policy.line_ref(p)),)).fetchone()
    finally:
        con.close()
    return json.loads(r[0])


def test_m24_bound_line_without_active_model_only_collects_and_is_never_green(tmp_path):
    """M24 WHY：綁了來源、沒有現役模型的線照收資料，但線狀態必須寫「只收資料、不評分、不開待辦」、燈號灰色；首頁
    不能把它算成「監控中／未觸發告警」。"""
    models, data, reg = _env(tmp_path)
    folder = tmp_path / "share"
    folder.mkdir()
    p, b = _line(tmp_path, reg, data, "A 線", folder)
    _write(folder / "L1.csv", _csv(range(0, 30)))
    rep = monitor.run_once(models, data, now=_NOW)
    key = monitor.line_key(policy.line_ref(p))
    assert rep.exit_code == 0 and rep.lines[key]["mode"] == "stream" and rep.lines[key]["collect_only"]
    body = _body(data, p)
    assert body["light"]["tone"] == "gray" and body["scoring"]["state"] == "no_active_model"
    assert "只收資料" in body["last"]["message"] and "不評分" in body["last"]["message"] and "不開待辦" in body["last"]["message"]
    assert body["source"]["ok"] and body["source"]["new_rows"] == 30 and body["last"]["ingest_run_id"]
    assert not (Path(models) / "incidents.json").exists() or json.loads((Path(models) / "incidents.json").read_text(
        encoding="utf-8")) in ([], {"incidents": []})
    ov = demo.assets_overview(reg, models, incidents_path=str(Path(models) / "incidents.json"), workspace_dir=data)
    a = next(x for x in ov["assets"] if x["process_id"] == p["id"])
    assert a["status"] == "placeholder" and ov["n_monitored"] == 0 and ov["plant_status"] != "healthy"
    from frontend import workbench as wb
    notes = " ".join(str(n.children) for n in wb.monitor_line_notes(a["monitor_line"]))
    assert "只收資料" in notes and "不評分" in notes
    _write(folder / "L1.csv", _csv(range(0, 35)))
    rep = monitor.run_once(models, data, now=_LATER)
    assert _body(data, p)["source"]["new_rows"] == 5 and rep.exit_code == 0


def test_m9_history_changed_fails_that_line_only_and_resumes_from_watermark(tmp_path):
    """M9 WHY：疑似換成另一份資料時，那條線本輪要明講失敗（白話原因、結束碼 1），另一條線照常收；來源修好後從原來的
    水位接著收（不從頭重算、不重收）。"""
    models, data, reg = _env(tmp_path)
    fa, fb = tmp_path / "a", tmp_path / "b"
    fa.mkdir()
    fb.mkdir()
    pa, ba = _line(tmp_path, reg, data, "A 線", fa)
    pb, bb = _line(tmp_path, reg, data, "B 線", fb)
    _write(fa / "L1.csv", _csv(range(0, 120)))
    _write(fb / "L1.csv", _csv(range(0, 120)))
    assert monitor.run_once(models, data, now=_NOW).exit_code == 0
    changed = {i: ("99", "9") for i in range(30, 110)}
    _write(fa / "L1.csv", _csv(range(0, 130), override=changed))
    _write(fb / "L1.csv", _csv(range(0, 130)))
    rep = monitor.run_once(models, data, now=_LATER)
    ka, kb = (monitor.line_key(policy.line_ref(p)) for p in (pa, pb))
    assert rep.exit_code == 1 and rep.lines[ka]["failed"] and not rep.lines[kb]["failed"]
    body = _body(data, pa)
    assert not body["last"]["ok"] and "另一份資料" in body["last"]["message"] and "重新開始收" in body["last"]["message"]
    assert body["source"]["error"]["code"] == "history_changed"
    assert _body(data, pb)["source"]["new_rows"] == 10
    cat = SourceCatalog(data)
    assert len(cat.stream(ba["stream_id"], ["TI101"])) == 120
    _write(fa / "L1.csv", _csv(range(0, 135)))
    rep = monitor.run_once(models, data, now="2026-10-08T09:10:00+08:00")
    assert rep.exit_code == 0 and _body(data, pa)["source"]["new_rows"] == 15
    assert len(cat.stream(ba["stream_id"], ["TI101"])) == 135


def test_m10_rolling_file_keeps_being_collected_by_the_monitor(tmp_path):
    """M10 WHY（P1-4）：只保留最近幾天的滾動檔，自動監控每一輪都要照常收（評分在批次 6 起），線狀態寫明舊資料被移除
    是正常的，不是錯誤。"""
    models, data, reg = _env(tmp_path)
    folder = tmp_path / "share"
    folder.mkdir()
    p, b = _line(tmp_path, reg, data, "A 線", folder)
    for k, (lo, hi) in enumerate([(0, 120), (60, 180), (120, 240)]):
        _write(folder / "L1.csv", _csv(range(lo, hi)))
        rep = monitor.run_once(models, data, now=f"2026-10-08T09:{k:02d}:00+08:00")
        assert rep.exit_code == 0
    body = _body(data, p)
    assert body["source"]["ok"] and body["source"]["new_rows"] == 60 and body["source"]["removed_head"]
    assert any("移除" in n for n in body["source"]["notices"])
    assert len(SourceCatalog(data).stream(b["stream_id"], ["TI101"])) == 240



def test_m10_rewritten_rolling_file_with_default_settle_is_not_reported_as_no_new_data(tmp_path):
    """M10 WHY（第二輪驗證者重現；預設「等檔案寫完的秒數」60 秒）：每輪整檔重寫、修改時間都是剛剛的滾動檔，線狀態
    不能寫「收資料：沒有新資料」（那等於默默停住）；要寫「有檔還在寫、等下一輪」，連續延後後照讀並橘字寫明。"""
    models, data, reg = _env(tmp_path)
    folder = tmp_path / "share"
    folder.mkdir()
    p, b = _line(tmp_path, reg, data, "A 線", folder, settle=60)
    msgs = []
    for k, lo in enumerate((0, 10, 20, 30)):
        _write(folder / "L1.csv", _csv(range(lo, lo + 120)))
        assert monitor.run_once(models, data, now=f"2026-10-08T09:{k:02d}:00+08:00").exit_code == 0
        msgs.append(_body(data, p)["source"]["message"])
        if k == 1:  # 產線頁資料來源卡、首頁小字也一樣（三處共用同一句）
            from frontend import data_sources as ds, workbench as wb
            card, _color = ds.collect_line(ds.card_data(data, reg, models, p["id"]))
            notes = " ".join(str(n.children) for n in wb.monitor_line_notes(_body(data, p)))
            assert "還在寫" in card and "沒有新資料" not in card, card
            assert "還在寫" in notes and "沒有新資料" not in notes, notes
    assert "新增 120 筆" in msgs[0]
    assert all("還在寫" in m and "沒有新資料" not in m for m in msgs[1:3]), msgs
    src = _body(data, p)["source"]
    assert src["new_rows"] == 30 and any("一直在被改寫" in n for n in src["notices"]), src
    assert len(SourceCatalog(data).stream(b["stream_id"], ["TI101"])) == 150

def test_bound_line_with_active_model_scores_new_data_and_reports_collection_failure(tmp_path, monkeypatch):
    """§6.2／§6.5-1 WHY：有現役模型的線綁了來源，不能因為綁了來源就默默停掉評分；收資料失敗時這條線本輪算失敗
    （結束碼 1），之前已收進來的資料照評、分數照存。

    期望值改變（P1-M6，監控設計批次 6；Rule 9 註明）：批次 5 時這種線照原本的方式回播建模資料（static）、線狀態寫「即時
    評分在下一個版本」；批次 6 起改用現役模型評**收進來的新資料**（stream 模式，任務指定「改用資料流評分」），所以模式是
    stream、評分說明是「自動監控 v1｜已評到…」，而不是回播建模資料。"""
    from test_monitor_stream import _csv as _stream_csv, _save_model
    models, data, reg = _env(tmp_path)
    folder = tmp_path / "share"
    folder.mkdir()
    p, b = _line(tmp_path, reg, data, "A 線", folder)
    m = _save_model(models, "a_v1.joblib")
    AssetStore(reg).record_build(p["id"], path="a_v1.joblib", dataset="synthetic", golden_range=(3000, 3300),
                                 fingerprint_hi=m.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    monkeypatch.setattr(demo, "score_timeline", lambda *a, **k: pytest.fail("綁了來源的線不回播建模資料"))
    _write(folder / "L1.csv", _stream_csv(range(0, 60), drift=range(30, 60)))
    rep = monitor.run_once(models, data)
    key = monitor.line_key(policy.line_ref(p))
    assert rep.exit_code == 0 and rep.lines[key]["mode"] == "stream" and rep.lines[key]["created"] == 1
    n = _body(data, p)["n_windows"]
    folder.rename(tmp_path / "gone")  # 共用資料夾連不到
    rep = monitor.run_once(models, data)
    assert rep.exit_code == 1 and rep.lines[key]["failed"] and rep.lines[key]["mode"] == "stream"
    body = _body(data, p)
    assert body["source"]["error"]["code"] == "unavailable" and "暫時" in body["last"]["message"]
    assert body["scoring"]["state"] == "scored" and "自動監控 v1" in body["scoring"]["text"]
    assert body["n_windows"] == n > 0 and len(IncidentStore(str(Path(models) / "incidents.json")).list()) == 1
