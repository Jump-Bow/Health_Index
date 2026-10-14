"""資料來源卡（監控設計 §9.5；P1-4 檔案部分，批次 5）WHY 測試（Rule 9）。

WHY：設計紅隊 2-M1 指出，若第⑤關只寫「抓取成功」，使用者會以為這條線已經在被監控，其實沒有現役模型時自動監控只收
資料、不評分、不開待辦。資料來源卡必須把「收資料」與「評分」分兩行寫清楚；用自家資料建模的線要能在這裡綁檔案資料
來源（沿用資料版本的欄位對應，不猜欄位），預設從建模資料的最後一筆之後開始收（使用者裁決 Q-M2）；改綁要講清楚哪種
修改沿用同一條資料流、哪種從目前水位接續（D-7）；必填設定人與理由（會留紀錄）。
"""
import json

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import demo, monitor
from health_index.deploy.ingest import SourceCatalog
from frontend import data_sources as ds
from frontend import demo_app  # noqa: F401 先在 conftest 的隔離路徑下載入
from test_workspace_datasets import own  # noqa: F401（pytest 夾具）
from test_workspace_datasets import _AT, _line_with_gap


def _text(component) -> str:
    return json.dumps(component.to_plotly_json(), ensure_ascii=False, default=str)


def _new_rows_csv(start, n, *, machine="L1"):
    t = pd.date_range(start, periods=n, freq="h")
    rng = np.random.default_rng(5)
    z = rng.normal(size=(n, 2))
    frame = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"), "FEED": 10 + z[:, 0], "TEMP": 50 + 0.97 * z[:, 0],
                          "PRES": 3 + z[:, 1], "產品": "A", "機台": machine, "模式": "steady", "批次": "C3"})
    return frame.to_csv(index=False)


def test_unbound_own_data_line_offers_form_with_snapshot_defaults(own):
    """WHY（Q-M2、不猜欄位）：自家資料的線沿用資料版本的欄位對應，只要填資料夾；「只收這個時間之後」預設＝建模資料
    （該機台）的最後一筆，中間沒人看過的資料也要收進來。
    期望值改變（TF-3 (c)）：預設值以台灣時間寫（同一個時刻、帶 +08:00），不再顯示 UTC 寫法——試用者照畫面時間對操作紀錄，
    差 8 小時會收錯時段。"""
    p = _line_with_gap(own)
    info = ds.card_data(own["ws"], own["reg"], str(own["md"]), p["id"])
    assert info["defaults"]["machine"] == "L1" and info["defaults"]["mapping"]["timestamp"] == "時間"
    last = pd.Timestamp(info["defaults"]["start_after"])
    from health_index.adapters import registry
    assert last == registry.build(own["name"])[0].frame["timestamp"].max()
    text = _text(ds.source_card(info, where="fleet"))
    shown = pd.Timestamp(info["defaults"]["start_after"]).tz_convert("Asia/Taipei").isoformat()
    assert shown.endswith("+08:00") and info["defaults"]["start_after"].endswith("+00:00")
    assert "還沒有綁資料來源" in text and "綁定資料來源" in text and shown in text
    assert info["defaults"]["start_after"] not in text and "以台灣時間（+08:00）寫" in text


def test_demo_data_line_cannot_bind_and_says_why(tmp_path):
    """WHY：示範資料的線沒有欄位對應，系統不能猜檔案的欄位；要講清楚為什麼不能綁、該怎麼做，而不是給一個會失敗的表單。"""
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name="示範線", dataset="synthetic", at=_AT)
    info = ds.card_data(data, reg, str(models), p["id"])
    text = _text(ds.source_card(info, where="fleet"))
    assert info["defaults"] is None and "不能在這裡" in text and "src-bind" not in text
    assert not (data / "catalog.sqlite3").exists()  # 只是看卡片：不建檔


def test_bind_then_collect_shows_collect_and_scoring_on_two_lines(own, tmp_path):
    """WHY（設計紅隊 2-M1、M24）：綁好之後收資料成功，卡片的「評分」那一行必須寫「未進行——沒有現役模型、只收資料、不評分、
    不開待辦」，不能只寫「抓取成功」讓人以為已在監控；必填設定人與理由。"""
    p = _line_with_gap(own)
    folder = tmp_path / "share"
    folder.mkdir()
    bad = ds.bind_action(own["ws"], own["reg"], str(own["md"]), p["id"], {"folder": str(folder), "pattern": "*.csv"})
    assert not bad["ok"] and "設定人" in bad["text"]
    out = ds.bind_action(own["ws"], own["reg"], str(own["md"]), p["id"],
                         {"folder": str(folder), "pattern": "*.csv", "settle": 0, "actor": "王小明", "reason": "開始收"})
    assert out["ok"], out
    assert "只收資料" in out["text"] and "不評分" in out["text"]
    (folder / "L1_1001.csv").write_text(_new_rows_csv("2026-10-01 00:00", 24), encoding="utf-8")
    rep = monitor.run_once(str(own["md"]), str(own["ws"]), now="2026-10-02T09:00:00+08:00")
    assert rep.exit_code == 0, rep.lines
    info = ds.card_data(own["ws"], own["reg"], str(own["md"]), p["id"])
    collect, _ = ds.collect_line(info)
    scoring, _ = ds.scoring_line(info)
    assert collect.startswith("收資料：") and "新增 24 筆" in collect and "機台 L1" in collect
    assert scoring.startswith("評分：未進行") and "不開待辦" in scoring
    text = _text(ds.source_card(info, where="wizard"))
    assert "已收 24 筆" in text and "改綁" in text and "重新開始收" in text


def test_rebind_explains_same_stream_or_continue_and_rebase_needs_reason(own, tmp_path):
    """WHY（D-7）：只改等待秒數沿用同一條資料流；改資料夾開新資料流、從目前水位接續——畫面回饋要說是哪一種。重新開始收
    必填時間、設定人、理由（有稽核）。"""
    p = _line_with_gap(own)
    f1, f2 = tmp_path / "a", tmp_path / "b"
    f1.mkdir()
    f2.mkdir()
    form = {"folder": str(f1), "pattern": "*.csv", "settle": 0, "actor": "王小明", "reason": "開始收"}
    first = ds.bind_action(own["ws"], own["reg"], str(own["md"]), p["id"], form)
    (f1 / "x.csv").write_text(_new_rows_csv("2026-10-01 00:00", 5), encoding="utf-8")
    monitor.run_once(str(own["md"]), str(own["ws"]), now="2026-10-02T09:00:00+08:00")
    same = ds.bind_action(own["ws"], own["reg"], str(own["md"]), p["id"], {**form, "settle": 30, "reason": "等久一點"})
    assert same["ok"] and "沿用同一條資料流" in same["text"]
    assert same["binding"]["stream_id"] == first["binding"]["stream_id"]
    moved = ds.bind_action(own["ws"], own["reg"], str(own["md"]), p["id"], {**form, "folder": str(f2), "reason": "換資料夾"})
    assert moved["ok"] and "新的資料流" in moved["text"] and "接續" in moved["text"]
    r = ds.rebase_action(own["ws"], own["reg"], p["id"], {"at": "2026-10-01T02:00:00+08:00", "actor": "李主任"})
    assert not r["ok"] and "理由" in r["text"]
    r = ds.rebase_action(own["ws"], own["reg"], p["id"], {"at": "2026-10-01 02:00", "actor": "李主任", "reason": "重收"})
    assert not r["ok"] and "時差" in r["text"]
    r = ds.rebase_action(own["ws"], own["reg"], p["id"], {"at": "2026-10-01T02:00:00+08:00", "actor": "李主任",
                                                         "reason": "來源重新匯出"})
    assert r["ok"] and r["binding"]["action"] == "rebase" and r["binding"]["by"] == "李主任"
    hist = SourceCatalog(own["ws"]).bindings_history(r["binding"]["line"])
    assert [b["action"] for b in hist] == ["bind", "rebind", "rebind", "rebase"]


def test_demo_app_registers_source_card_callbacks():
    """WHY：卡片按鈕要真的接到後端（綁定、重新開始收），結果經 src-result 顯示在產線頁與第⑤關。"""
    keys = " ".join(demo_app.app.callback_map)
    assert "src-result.data" in keys and "wizard-source.children" in keys
    assert any("src-result" in str(getattr(c, "id", "")) for c in _walk(demo_app.app.layout))


def _walk(node):
    yield node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            yield from _walk(c)
    elif children is not None and hasattr(children, "children"):
        yield from _walk(children)


def test_home_row_links_to_the_source_card_for_lines_without_active_model(own):
    """WHY：還沒有現役模型的自家資料線，首頁沒有「查看製程」可按；若沒有入口，就到不了產線頁綁資料來源、也看不到
    「只收資料」的情形。"""
    from frontend import workbench as wb
    p = _line_with_gap(own)
    ov = demo.assets_overview(own["reg"], str(own["md"]), incidents_path=str(own["md"] / "incidents.json"),
                              workspace_dir=own["ws"])
    text = str(wb.overview(ov))
    assert "'type': 'ui-line'" in text and p["id"] in text and "資料來源" in text


def test_recent_runs_keep_one_time_warnings_visible():
    """WHY：檔案變短、數值被修正這類提醒只在發生那一輪出現；下一輪（檔沒變、沒有提醒）首頁就看不到了。卡片的「最近
    收資料」歷程要留著它，不然一次性的警告會被下一輪蓋掉、沒人看到。"""
    runs = [{"ok": True, "at": "2026-10-08T10:05:00+08:00", "new_rows": 0, "notices": []},
            {"ok": True, "at": "2026-10-08T10:00:00+08:00", "new_rows": 3,
             "notices": ["L1.csv 變短了：原本收到 10/08 09:59，檔案現在只到 09:00。"]}]
    text = str(ds._runs_view(runs))
    assert "變短了" in text and "提醒" in text
