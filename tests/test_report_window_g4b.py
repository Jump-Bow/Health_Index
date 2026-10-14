"""13a UI-G4b：檢查報告看單一時段的參數排行（設計 docs/handoff/designs/p1/uiflow_G4b_design.md §6.1 T-PR1～T-PR6）。

WHY 總述（Rule 9）：在「資料管理」用舊模型檢查新的 CSV 之後，報告只畫出每個時段的健康度、哪幾個時段觸發，看不出是哪個
參數偏了（畫面走查 T4 的死路）。使用者裁決 2026-10-14 G4-1 選 B：「讓檢查報告可以『點某一段，看這段各參數的偏移排行』，
用產線頁已經在用的同一套排行計算」。本檔守住：
- 隱性偏移（每個參數都在範圍內、只有彼此關係變了，單變數管制圖抓不到）在檢查報告也指得出是哪個參數——本系統存在的理由；
- 報告存的 start／end 是「生產段內」的列號，對到資料會指到別的時段；只能用原檔列號 source_rows 逐筆核對，對不上就照實說；
- 排行只是查核線索：沒觸發、無法判讀不算；同分不點名主因；不寫「告警」（檢查報告沒有發出告警）；判定照報告存的、不重算。

與既有測試的關係（使用者 2026-10-14 測試規則）：
- direction_of 的五個鍵、偏多少的寫法、instrument_card／contributor_table 的字樣、variable_trend 的取數與其他產品灰底、
  variable_trend_figure 的預設註記：test_line_page_l3.py 已測，這裡不再測這些函式本身，只測檢查報告這條路有沒有把正確的
  列與參數交給它們（T-PR1、T-PR2），以及新參數 picked、tag_hint 的效果（併在 T-PR1）。
- ws- 資料集的機台篩選：test_workspace_datasets.py 已測；T-PR2 測的是「報告的時段 → 資料集列號」這個新對應。
- 鎖定擁有者與自動捲動名單：test_ui_common_g1 的 T-K1、T-S1 擴充期望值（不另寫平行測試）。
"""
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import Dash, dcc, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import fleet
from frontend import workbench as wb
from frontend import data_workspace as view
from health_index.deploy import data_workspace as dwmod
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.bundle import BundleIntegrityError, build_bundle, load, save
from health_index.deploy.data_workspace import DataWorkspace, _json, match_rows
from health_index.health import HealthIndex
from p011_fixtures import fast_config

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；本檔 import demo_app、建立資料工作區，再確認一次不是專案的 data/
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, "data"))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, "data"))

TPE = "Asia/Taipei"


# ---------------- helpers ----------------
def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    return " ".join(str(c.children) for c in _walk(node) if isinstance(getattr(c, "children", None), str))


def _graphs(node):
    return [c for c in _walk(node) if isinstance(c, dcc.Graph)]


def _calls(root, registry=None, models=None):
    app = Dash(__name__)
    view.register(app, data_dir=root, registry_path=registry or Path(root) / "registry.json", models_dir=models or root)
    return {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values() if "callback" in v}


def _registry(mods):
    regp = os.path.join(mods, "registry.json")
    with open(regp, "w", encoding="utf-8") as f:
        json.dump(dict(processes=[dict(id="P", display_name="R-101", created_at="fixture-process", deleted=False,
                                       dataset="fixture", area="test", current_model_id="v1")],
                       models=[dict(id="v1", process_id="P", version=1, path="model.joblib")]), f)
    return regp


def _isolate(base, monkeypatch):
    """每條測試自己的資料管理資料夾；ws- 資料集依環境變數找資料夾，所以一起指過去（不是 repo 的 data/）。"""
    ws_dir, mods = base / "ws", base / "models"
    assert not str(ws_dir.resolve()).startswith(os.path.join(_ROOT, "data"))
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws_dir))
    wsd.clear_cache()
    mods.mkdir(parents=True, exist_ok=True)
    return DataWorkspace(ws_dir), str(mods)


FX8_COLS = [f"TI{100 + j}" for j in range(8)]
FX8_DATA = [f"D{j}" for j in range(8)]


def _fx8(base, monkeypatch):
    """8 個參數、1,200 列、每分鐘一筆；第 960 列起第 4 個參數（TI103／資料欄 D3）改成 100 − 原值：與其他參數的關係翻轉，
    平均與波動不變（隱性偏移）。模型用前 600 列（探針 probe_fixture.py、probe_rev.py 已驗證）。"""
    ws, mods = _isolate(base, monkeypatch)
    P, N, GOLD, DRIFT = 8, 1200, 600, 960
    rng = np.random.default_rng(2026)
    X = rng.normal(size=(N, 3)) @ rng.normal(size=(3, P)) + 0.3 * rng.normal(size=(N, P)) + 50
    X[DRIFT:, 3] = 100 - X[DRIFT:, 3]
    df = pd.DataFrame(np.round(X, 4), columns=FX8_DATA)
    df.insert(0, "時間", pd.date_range("2026-09-01 08:00", periods=N, freq="min").strftime("%Y-%m-%d %H:%M:%S"))
    df["產品"], df["機台"] = "A", "R-101"
    up = ws.upload("fx8.csv", df.to_csv(index=False).encode("utf-8"))
    rec = ws.create_snapshot(up["id"], dict(timestamp="時間", features=FX8_DATA, timezone=TPE, machine_column="機台",
                                             product_column="產品", machine=None, product=None, mode_column=None,
                                             campaign_column=None, mode="steady", y_column=None,
                                             units={c: "kg/h" for c in FX8_DATA}, sample_seconds=60), title="FX8")
    save(build_bundle("A", HealthIndex(fast_config()).fit(X[:GOLD]), FX8_COLS, golden=X[:GOLD], created_at="v1",
                      window=20, compute_fwer=False), os.path.join(mods, "model.joblib"))
    regp = _registry(mods)
    decl = dict(machine="R-101", product="A", feature_map=dict(zip(FX8_COLS, FX8_DATA)),
                model_units={c: "kg/h" for c in FX8_COLS}, sample_seconds=60, anchor="2026-09-01T08:00:00+08:00",
                confirmed=True, actor="qa", note="fixture")
    return ws, ws.evaluate(rec["id"], regp, mods, "v1", decl), regp, mods


def _two_machines(base, monkeypatch):
    """M1、M2 交錯；M1 第 400–499 分鐘產品 B、第 700–759 分鐘停機、第 850 分鐘起隱性偏移；M1 第 330 筆 P1＝-9999（宣告為
    無效值）；資料欄名與模型欄名互換（FEED↔TEMP）。探針 probe_map_fast.py：觸發 34–41、第 16 個無法判讀；觸發段在資料集裡的
    起點都和段內位置不同。"""
    ws, mods = _isolate(base, monkeypatch)
    rng = np.random.default_rng(11)
    rows = []
    for t in range(1000):
        ts = pd.Timestamp("2026-09-01 08:00") + pd.Timedelta(minutes=t)
        for m in ("M1", "M2"):
            if m == "M1" and 700 <= t < 760:
                continue
            z1, z2 = rng.normal(size=2)
            prod = "B" if (m == "M1" and 400 <= t < 500) else "A"
            feed = 10 + z1
            temp = 50 + 0.97 * z1 + 0.25 * z2
            if m == "M1" and t >= 850:
                temp = 50 - 0.97 * z1 + 0.25 * z2
            rows.append({"時間": ts.strftime("%Y-%m-%d %H:%M:%S"), "機台": m, "產品": prod,
                         "TEMP": feed, "FEED": temp, "P1": 3 + z2})
    df = pd.DataFrame(rows)
    df.loc[(df["機台"] == "M1").to_numpy().nonzero()[0][330], "P1"] = -9999
    up = ws.upload("two_machines.csv", df.to_csv(index=False).encode("utf-8"))
    rec = ws.create_snapshot(up["id"], dict(timestamp="時間", features=["TEMP", "FEED", "P1"], timezone=TPE,
                                             machine_column="機台", product_column="產品", machine=None, product=None,
                                             mode_column=None, campaign_column=None, mode="steady", y_column=None,
                                             units={"TEMP": "t/h", "FEED": "C", "P1": "bar"}, sample_seconds=60,
                                             invalid_codes={"P1": [-9999.0]}), title="兩機台")
    m1 = df[df["機台"] == "M1"].reset_index(drop=True)
    train = np.c_[m1["TEMP"].to_numpy()[:300], m1["FEED"].to_numpy()[:300], m1["P1"].to_numpy()[:300]].astype(float)
    save(build_bundle("A", HealthIndex(fast_config()).fit(train), ["FEED", "TEMP", "PRES"], golden=train,
                      created_at="v1", window=20, compute_fwer=False), os.path.join(mods, "model.joblib"))
    regp = _registry(mods)
    decl = dict(machine="M1", product="A", feature_map={"FEED": "TEMP", "TEMP": "FEED", "PRES": "P1"},
                model_units={"FEED": "t/h", "TEMP": "C", "PRES": "bar"}, sample_seconds=60,
                anchor="2026-09-01T08:00:00+08:00", confirmed=True, actor="qa", note="fixture")
    return ws, ws.evaluate(rec["id"], regp, mods, "v1", decl)


def _fired(report):
    return [i for i, p in enumerate(report["result"]["points"]) if p["raw_alarm"]]


# ---------------- T-PR1 ----------------
def test_tpr1_hidden_drift_in_a_check_report_names_the_parameter_that_changed(tmp_path, monkeypatch):
    """T-PR1 WHY：本功能存在的理由——每個參數都在範圍內、單變數管制圖看不出來的偏移，檢查報告也要指得出是哪個參數。
    偵測停了 → 前提紅；排行換算法或對錯列 → 第一名不是 TI103 → 紅；picked、tag_hint 沒傳 → 字樣紅；排序改了 → 第一個
    選項不是持續觸發 → 紅。"""
    ws, report, regp, mods = _fx8(tmp_path / "fx8", monkeypatch)
    pts = report["result"]["points"]
    # 前提：偵測到隱性偏移、正常基準期間沒有觸發
    assert any(p["persisted_alarm"] for p in pts)
    assert not any(p["raw_alarm"] for p in pts[:30])
    calls = _calls(ws.root, registry=regp, models=mods)
    options, value = calls["window_choices"](report["id"])
    assert value is None
    first = options[0]
    assert "持續觸發" in first["label"]
    index = int(first["value"])
    # 前提：所選時段每個參數的平均都在正常平均 ± 1 個正常波動內（單變數看不出來）、排行前兩名不同分
    info = ws.report_window(report["id"], index)
    bundle = load(str(ws.root / report["model"]["path"]))
    m = bundle.health.mspc_
    frame = wsd.build(info["dataset"])[0].frame
    Xw = frame[FX8_DATA].iloc[info["start"]:info["end"]].to_numpy(float)
    assert np.all(np.abs((Xw.mean(axis=0) - m.mean_) / m.std_) < 1)
    assert info["ranking"][0][1] != info["ranking"][1][1]

    panel = calls["show_window"](first["value"], report["id"])
    text = _text(panel)
    assert "主因參數：TI103（資料欄 D3）" in text and "關係改變" in text, text
    # 主因卡的數字帶匯入時宣告的單位（fx8 宣告 kg/h）：沒有單位的數字現場無法對照儀表（收尾補）
    assert "kg/h" in text, text
    for bad in ("偏高：這段", "偏低：這段", "位號對照", "告警"):
        assert bad not in text, bad
    table = next(c for c in _walk(panel) if getattr(c, "className", None) == "pg-evidence-table")
    first_row = table.children[1]
    assert first_row.children[0].children == "TI103"
    [graph] = _graphs(panel)
    fig = graph.figure
    assert any(t.name == "數值" for t in fig.data)
    notes = [a.text for a in fig.layout.annotations]
    assert fleet.TREND_PICKED in notes and "最嚴重的一段" not in notes
    assert fleet.TREND_IN_RANGE_NOTE_PICKED in notes or fleet.TREND_RELATION_NOTE in notes, notes
    title = fig.layout.title.text
    assert "這個時段前後" in title and "異常" not in title, title
    assert all("最嚴重" not in (n or "") for n in notes + [title])


# ---------------- T-PR2 ----------------
def test_tpr2_every_fired_window_maps_to_the_rows_it_was_scored_on_and_ranks_like_the_line_page(tmp_path, monkeypatch):
    """T-PR2 WHY：對錯列會點名錯的參數而且畫面看不出來（報告的 start／end 是生產段內的位置）；「和產線頁同一套」由這條保證
    （產線頁 demo.window_detail 的 rbc_ranking 與 direction 逐項相同；日後誰改了任一邊的算法這條就紅）。沒觸發的時段不該花時間
    讀資料、載模型。"""
    ws, report = _two_machines(tmp_path / "two", monkeypatch)
    pts = report["result"]["points"]
    fired = _fired(report)
    assert fired, "前提：要有觸發的時段"
    calls = {"load": 0, "build": 0}
    real_load, real_build = dwmod.load, wsd.build

    def spy_load(*a, **k):
        calls["load"] += 1
        return real_load(*a, **k)

    def spy_build(*a, **k):
        calls["build"] += 1
        return real_build(*a, **k)

    monkeypatch.setattr(dwmod, "load", spy_load)
    monkeypatch.setattr(wsd, "build", spy_build)
    dataset = wsd.dataset_name(report["snapshot"]["id"], report["snapshot"]["summary"]["machines"].index("M1") + 1)
    model_path = str(ws.root / report["model"]["path"])
    fmap = report["declaration"]["feature_map"]
    moved = 0
    for i, p in enumerate(pts):
        calls.update(load=0, build=0)
        info = ws.report_window(report["id"], i)
        assert info["point"] == p
        if not p["raw_alarm"]:
            assert info["ranking"] == [] and info["dataset"] is None and info["direction"] is None, i
            assert calls == {"load": 0, "build": 0}, (i, calls)
            continue
        assert info["dataset"] == dataset
        src = real_build(dataset)[0].frame["source_row"].to_numpy()
        assert src[info["start"]:info["end"]].tolist() == p["source_rows"], i
        moved += info["start"] != p["start"]
        line = demo.window_detail(model_path, dataset, info["start"], info["end"], feature_map=fmap)
        assert info["ranking"] == line["rbc_ranking"], i
        assert info["direction"] == line["direction"], i
    assert moved, "前提：至少一個觸發的時段在資料集裡的起點和段內位置不同（否則抓不到用 start／end 對列的錯）"


# ---------------- T-PR3 ----------------
def test_tpr3_refuses_instead_of_ranking_other_rows_or_another_model(tmp_path, monkeypatch):
    """T-PR3 WHY：拿別的資料或模型算出的排行看起來一樣合理，只有擋下來才不會誤導；讀不到時要講對原因（原本的「找不到這條線
    的建模資料」在這裡指錯方向）。一律選觸發的時段：沒觸發的會提早返回，測不到核對。"""
    ws, report, _regp, _mods = _fx8(tmp_path / "fx8", monkeypatch)
    rid, i = report["id"], _fired(report)[0]
    assert ws.report_window(rid, i)["ranking"]
    # (a) 資料夾指到別處：說讀不到、哪個資料夾、為什麼
    other = tmp_path / "empty"
    other.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(other))
    wsd.clear_cache()
    with pytest.raises(ValueError) as e:
        ws.report_window(rid, i)
    msg = str(e.value)
    assert "讀不到" in msg and "這個資料夾裡沒有這份資料版本" in msg and str(other) in msg, msg
    assert "找不到這條線的建模資料" not in msg
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws.root))
    wsd.clear_cache()
    # (f) 程式環境重算不出建模時的結果
    def broken(*a, **k):
        raise BundleIntegrityError("fingerprint mismatch")
    with monkeypatch.context() as mp:
        mp.setattr(dwmod, "load", broken)
        with pytest.raises(ValueError, match="重算不出建模時的結果"):
            ws.report_window(rid, i)
    # (d) 序號不對
    n = len(report["result"]["points"])
    for bad in (-1, n, True, "3"):
        with pytest.raises(ValueError, match="找不到這個時段"):
            ws.report_window(rid, bad)
    # (b) 封存模型檔被改一個位元組
    path = ws.root / report["model"]["path"]
    original = path.read_bytes()
    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(ValueError) as e:
        ws.report_window(rid, i)
    assert "模型檔核對沒有通過" in str(e.value) and "摘要不符" in str(e.value), str(e.value)
    path.write_bytes(original)
    # (c) 資料版本紀錄被改（同 test_ui_next_step_g4 T-W2d 的寫法）
    rec = dict(report["snapshot"], title="被改過")
    con = sqlite3.connect(ws.db)
    con.execute("UPDATE snapshots SET body=? WHERE id=?", (_json(rec), rec["id"]))
    con.commit()
    con.close()
    with pytest.raises(ValueError, match="資料版本與已保存報告不一致"):
        ws.report_window(rid, i)
    # (e) 對列：起點唯一、逐筆相同才算對上
    col = np.array([10, 12, 14, 16, 18, 20])
    assert match_rows(col, [14, 16, 18]) == (2, 5)
    assert match_rows(col, [11, 12]) is None                                  # 起點不存在
    # 起點出現兩次：第一處（0–1）就能完整對上也不算——原檔列號在資料集裡應該唯一，出現兩次表示資料不是當初評分的那份，
    # 挑哪一處都是猜（收尾補：原本的資料第一處對不上，「只要有一處」的寫法也會回 None，測不到唯一性）
    assert match_rows(np.array([14, 16, 12, 14, 16]), [14, 16]) is None
    assert match_rows(col, [12, 16, 18]) is None                              # 中間缺一筆
    assert match_rows(col, [12, 16, 14]) is None                              # 順序不同
    assert match_rows(col, [18, 20, 22]) is None                              # 超出資料尾端


# ---------------- T-PR4 ----------------
def _point(**kw):
    base = dict(start=0, end=20, health_index=0.43, subscores={}, hard_gates={}, raw_alarm=True, persisted_alarm=True,
                consecutive=2, status="evaluated", reasons=[], segment=0,
                timestamp="2026-09-01T06:20:00+00:00", end_timestamp="2026-09-01T06:39:00+00:00",
                source_rows=list(range(852, 872)))
    base.update(kw)
    return base


_DIR = dict(variable="A", z=0.3, column="A", data_column="A", value=50.1, normal_mean=50.0, normal_sd=1.0)


def _info(point, ranking=None, direction=None):
    fired = bool(point.get("raw_alarm"))
    return dict(point=point, dataset="ws-x-m1" if fired else None, start=100 if fired else None,
                end=120 if fired else None, ranking=ranking or [], direction=direction, feature_map={"A": "A", "B": "B"})


def test_tpr4_panel_never_overstates_the_ranking(tmp_path, monkeypatch):
    """T-PR4 WHY：排行被當成結論時會誤導——沒觸發的時段不能看起來像有問題；同分不能看起來有唯一主因；無法判讀不能硬算；
    附屬的趨勢壞了不能讓整塊消失；任何錯誤都要有說明（例外不能漏出 callback）；看完要知道下一步。檢查報告沒有發出告警，
    畫面不寫「告警」。"""
    calls = _calls(tmp_path / "ws")
    box = {}
    monkeypatch.setattr(DataWorkspace, "report_window", lambda self, rid, index: box["info"])
    trend = {"n": 0, "fail": False}

    def fake_trend(name, column, start, end, *, pad_rows, **k):
        trend["n"] += 1
        trend["args"] = (name, column, start, end, pad_rows)
        if trend["fail"]:
            raise OSError("資料檔不見了")
        return dict(name=name, column=column, x=["2026-09-01 06:00:00+00:00", "2026-09-01 07:00:00+00:00"],
                    x_kind="time", v=[50.0, 50.2], rows=[0, 2], worst=[start, end],
                    worst_x=["2026-09-01 06:00:00+00:00", "2026-09-01 07:00:00+00:00"], worst_range=[50.0, 50.2],
                    other_spans=[], step=1, downsampled=False)

    monkeypatch.setattr(demo, "variable_trend", fake_trend)

    def show(info):
        box["info"] = info
        trend["n"] = 0
        return calls["show_window"]("0", "R")

    # (a) 無法判讀
    bad = _point(raw_alarm=None, persisted_alarm=False, health_index=None, reasons=["nonfinite_input"],
                 invalid_inputs={"PRES": dict(source="PRES", rows=5, source_rows=[232, 233, 234, 235, 236],
                                              last_row=236)})
    text = _text(show(_info(bad)))
    assert "無法判讀" in text and "PRES 5 筆無效值（原檔列 232–236）" in text and "沒有參數排行" in text, text
    assert trend["n"] == 0
    texts = {"unreadable": text}
    # (b) 沒觸發：不算、也不能寫得像有問題
    text = _text(show(_info(_point(raw_alarm=False, persisted_alarm=False, health_index=0.912))))
    assert "這個時段沒有觸發，不計算參數排行" in text and "0.912" in text, text
    for word in ("異常在於", "關係改變", "主因參數", "一起偏的參數"):
        assert word not in text, word
    assert trend["n"] == 0
    texts["quiet"] = text
    # (c) 觸發但前兩名同分（另一案全部 0）：不點名主因、不畫趨勢
    for ranking in ([["A", 0.2597], ["B", 0.2597], ["C", 0.1]], [["A", 0.0], ["B", 0.0]]):
        panel = show(_info(_point(), ranking=ranking, direction=_DIR))
        text = _text(panel)
        assert "分不出哪個是主因" in text and "A、B" in text and "主因參數：" not in text, text
        assert trend["n"] == 0 and not _graphs(panel)
        assert "不會開待辦" in text and "建立候選並比較" in text  # (g)
        texts["tie"] = text
    # 不同分：有主因卡、沒有同分提醒
    panel = show(_info(_point(), ranking=[["A", 0.9], ["B", 0.1]], direction=_DIR))
    text = _text(panel)
    assert "分不出" not in text and "主因參數：A" in text and trend["n"] == 1 and _graphs(panel), text
    # 趨勢取的是這個資料集、主因的資料欄、對到的列，前後各補 10 個時段（20 列 × 10）：畫面小字寫「前後各 10 個時段」，
    # 取數範圍要和它一致；補 0 列時圖只剩選的這一段，看不出前後比較（收尾補）
    assert trend["args"] == ("ws-x-m1", "A", 100, 120, 10 * (120 - 100)), trend["args"]
    # 資料欄名＝模型欄名時，產線頁的主因卡會加「可請工程師設定位號對照」；檢查報告不套位號表，設了也不會變（§2、F-S4）
    assert "位號對照" not in text, text
    assert "不會開待辦" in text and "建立候選並比較" in text  # (g)
    texts["fired"] = text
    # (d) 標題：台灣時間的時段寫法與原檔列；交錯的原檔列寫「之間」；四種狀態各對到自己的字
    assert wb.data_span("2026-09-01T06:20:00+00:00", "2026-09-01T06:39:00+00:00") in text and "原檔第 852–871 列" in text
    text = _text(show(_info(_point(raw_alarm=False, persisted_alarm=False, source_rows=list(range(2, 41, 2))))))
    assert "原檔第 2–40 之間 列" in text, text
    states = {"持續觸發：請核對製程": _point(), "觸發（還沒達到持續觸發）": _point(persisted_alarm=False),
              "沒有觸發": _point(raw_alarm=False, persisted_alarm=False), "無法判讀": bad}
    for word, p in states.items():
        assert view.window_state(p) == word
        assert word in _text(show(_info(p, ranking=[["A", 0.9], ["B", 0.1]], direction=_DIR))), word
    texts["raw"] = _text(show(_info(_point(persisted_alarm=False), ranking=[["A", 0.9], ["B", 0.1]], direction=_DIR)))
    for key, t in texts.items():
        assert "告警" not in t, (key, t)
    # (e) 趨勢讀不到：其他照顯示
    trend["fail"] = True
    text = _text(show(_info(_point(), ranking=[["A", 0.9], ["B", 0.1]], direction=_DIR)))
    assert "這個參數的趨勢讀不到：資料檔不見了" in text and "主因參數：A" in text and "一起偏的參數" in text, text
    trend["fail"] = False

    # (f) 任何例外都有說明，不漏出 callback
    def boom(exc):
        def raise_(self, rid, index):
            raise exc
        return raise_
    for exc, word in ((ValueError("X 原因"), "X 原因"), (RuntimeError("Y 原因"), "Y 原因")):
        monkeypatch.setattr(DataWorkspace, "report_window", boom(exc))
        text = _text(calls["show_window"]("0", "R"))
        assert "這個時段的參數排行算不出來" in text and word in text, text


# ---------------- T-PR5 ----------------
def _report(points, rid="R1"):
    result = dict(status="attention", points=points, valid_windows=len(points), excluded_rows=0, unavailable_windows=0,
                  raw_alarm_windows=sum(bool(p["raw_alarm"]) for p in points),
                  persisted_alarm_windows=sum(bool(p["persisted_alarm"]) for p in points), settings={}, segments=[])
    out = dict(result=result, snapshot=dict(id="s", summary=dict(start="2026-09-01T00:00:00+00:00",
                                                                 end="2026-09-01T02:00:00+00:00"), mapping={}),
               model=dict(display_name="甲線", id="m", version=1, sha256="x"), title="報告", limitations="",
               declaration=dict(machine="M", product="A", actor="王", note="n"))
    if rid is not None:
        out["id"] = rid
    return out


def _ts(k):
    return (pd.Timestamp("2026-09-01T00:00:00+00:00") + pd.Timedelta(minutes=20 * k)).isoformat()


def _mixed():
    """依時間：0 沒觸發、1 觸發未持續、2 無法判讀、（換生產段）3 持續觸發、4 觸發未持續、5 持續觸發。"""
    q = dict(raw_alarm=False, persisted_alarm=False)
    kinds = [(0, q), (0, dict(persisted_alarm=False)), (0, dict(raw_alarm=None, persisted_alarm=False, health_index=None)),
             (1, {}), (1, dict(persisted_alarm=False)), (1, {})]
    return [_point(segment=seg, timestamp=_ts(k), end_timestamp=_ts(k), source_rows=[20 * k + 1, 20 * k + 2],
                   health_index=kw.pop("health_index", 0.5 + k / 100), **kw) for k, (seg, kw) in enumerate(kinds)]


def test_tpr5_picking_a_window_by_list_or_by_click_shows_that_window(tmp_path, monkeypatch):
    """T-PR5 WHY：點了要算到點的那一個時段——序號錯一格就是另一個時段的排行；第一個時段（序號 0）不能點了沒反應；換報告
    時舊的選擇與舊圖的點不能帶到新報告；沒觸發時不能引人去找問題。"""
    pts = _mixed()
    # (a) 下拉：持續觸發 → 觸發未持續 → 其他，同組依報告順序；值是序號字串
    options = view.window_options(dict(points=pts))
    assert len(options) == len(pts)
    assert [o["value"] for o in options] == ["3", "5", "1", "4", "0", "2"]
    labels = {o["value"]: o["label"] for o in options}
    assert "持續觸發" in labels["3"] and wb.shown_time(pts[3]["timestamp"]) in labels["3"] and "健康度 0.530" in labels["3"]
    assert "觸發（還沒達到持續觸發）" in labels["1"] and "沒有觸發" in labels["0"]
    assert "無法判讀" in labels["2"] and "健康度 —" in labels["2"]
    # (b) 換報告：選項重來、值清掉；沒有報告就空的
    root = tmp_path / "ws"
    calls = _calls(root)
    assert calls["window_choices"](None) == ([], None)
    monkeypatch.setattr(DataWorkspace, "report", lambda self, rid: _report(pts, rid))
    opts, value = calls["window_choices"]("R1")
    assert value is None and opts == options
    # (c) 圖：pattern id 帶報告 id；customdata 第 4 格＝全報告序號（跨生產段連續）、第 5 格＝台灣時間（觸發的點加提示）
    rendered = view.report_view(_report(pts))
    [graph] = [c for c in rendered.children if isinstance(c, dcc.Graph)]
    assert graph.id == {"type": "dm-report-graph", "report": "R1"}
    seen = {}
    for trace in graph.figure.data:
        assert "%{customdata[4]}" in trace.hovertemplate
        for row in trace.customdata:
            seen[int(row[3])] = row[4]
    assert sorted(seen) == list(range(len(pts)))
    for i, p in enumerate(pts):
        assert wb.shown_time(p["timestamp"]) in seen[i]
        assert ("點一下看這個時段是哪些參數偏了" in seen[i]) == bool(p["raw_alarm"]), (i, seen[i])
    noid = view.report_view(_report(pts, rid=None))
    assert next(c for c in noid.children if isinstance(c, dcc.Graph)).id == {"type": "dm-report-graph", "report": ""}
    # (d) 點圖與序號 0
    click = {"points": [{"customdata": ["s", 1, 2, 3, "t"]}]}
    assert view.window_from_click(click) == 3
    assert view.window_from_click({"points": [{"customdata": ["s", 1, 2, 0, "t"]}]}) == 0
    assert view.window_from_click({"points": [{"customdata": ["s", 1, 2, 4.0, "t"]}]}) == 4
    for bad in (None, {}, {"points": []}, {"points": [{"customdata": ["s", 1, 2]}]},
                {"points": [{"customdata": ["s", 1, 2, True, "t"]}]}, {"points": [{"customdata": ["s", 1, 2, "3", "t"]}]},
                {"points": [{"customdata": ["s", 1, 2, 1.5, "t"]}]}):
        assert view.window_from_click(bad) is None, bad
    assert view.window_index("0") == 0 and view.window_index("12") == 12 and view.window_index(3) == 3
    for bad in (None, "", "x", True, "-1", "1.0"):
        assert view.window_index(bad) is None, bad
    assert view.window_value(0) == "0"
    assert calls["show_window"](None, "R1") == ""
    asked = []
    monkeypatch.setattr(DataWorkspace, "report_window",
                        lambda self, rid, index: asked.append((rid, index)) or _info(_point(raw_alarm=False,
                                                                                          persisted_alarm=False)))
    calls["show_window"]("0", "R1")
    assert asked == [("R1", 0)]
    # (e) 指路句：有觸發才出現，寫觸發數與持續觸發數
    assert "有 4 個時段觸發（其中 2 個持續觸發）" in _text(view.report_view(_report(pts)))
    quiet = [p for p in pts if not p["raw_alarm"]]
    assert "點圖上的紅點" not in _text(view.report_view(_report(quiet)))

    # (f) pick_window：Dash 傳進來的是 list；只認目前報告的圖；重新掛載（clickData None）不動作
    def pick(report_in_id, value, state):
        monkeypatch.setattr(view, "ctx", SimpleNamespace(
            triggered_id={"type": "dm-report-graph", "report": report_in_id}, triggered=[{"value": value}]))
        return calls["pick_window"]([value], state)

    got = pick("R1", click, "R1")
    assert got == "3" and got in [o["value"] for o in options]
    assert pick("R1", {"points": [{"customdata": ["s", 1, 2, 0, "t"]}]}, "R1") == "0"
    assert pick("OLD", click, "R1") is no_update
    assert pick("R1", None, "R1") is no_update
    monkeypatch.setattr(view, "ctx", SimpleNamespace(triggered_id=None, triggered=[{"value": None}]))
    assert calls["pick_window"]([None], "R1") is no_update


# ---------------- T-PR6 ----------------
def _output_parts(c):
    return [p.split("@")[0] for p in c["output"].strip(".").split("...")]


def test_tpr6_callback_wiring_matches_the_design():
    """T-PR6 WHY：直接呼叫函式的測試看不到接線：pattern 的鍵兩邊不一致時點圖沒有反應、漏設 prevent_initial_call 會在載入時
    報錯、計算沒有鎖整頁會被重複送出，其他測試仍綠。"""
    def find(unique):
        hits = [c for c in ui.app._callback_list if unique in _output_parts(c)
                and (ui.app.callback_map.get(c["output"]) or {}).get("callback")]
        return hits

    [show] = find("dm-window-body.children")
    assert ui.app.callback_map[show["output"]]["callback"].__name__ == "show_window"
    assert [f"{i['id']}.{i['property']}" for i in show["inputs"]] == ["dm-window.value"]
    assert [f"{i['id']}.{i['property']}" for i in show["state"]] == ["dm-report.value"]
    assert show["prevent_initial_call"] is True
    assert any(k.startswith("ui-busy-report_window") for k in (show.get("running") or {}).get("running") or {})
    [choices] = find("dm-window.options")
    assert ui.app.callback_map[choices["output"]]["callback"].__name__ == "window_choices"
    assert _output_parts(choices) == ["dm-window.options", "dm-window.value"]
    assert [f"{i['id']}.{i['property']}" for i in choices["inputs"]] == ["dm-report.value"]
    picks = [c for c in ui.app._callback_list
             if ((ui.app.callback_map.get(c["output"]) or {}).get("callback") or SimpleNamespace(__name__="")).__name__
             == "pick_window"]
    [pick] = picks
    assert len(pick["inputs"]) == 1 and pick["inputs"][0]["property"] == "clickData"
    pattern = json.loads(pick["inputs"][0]["id"])
    assert pattern == {"type": "dm-report-graph", "report": ["ALL"]}
    graph = next(c for c in view.report_view(_report(_mixed())).children if isinstance(c, dcc.Graph))
    assert set(pattern) == set(graph.id)
    assert [f"{i['id']}.{i['property']}" for i in pick["state"]] == ["dm-report.value"]
    assert "@" in pick["output"] and _output_parts(pick) == ["dm-window.value"]
    assert pick["prevent_initial_call"] is True
    layout_ids = [getattr(c, "id", None) for c in _walk(ui.app.layout)]
    for target in ("dm-window", "dm-window-body"):
        assert layout_ids.count(target) == 1, target
