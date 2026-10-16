"""A7 a（GAP-R1.1.1.2-a）卡值檢查的畫面：首頁講對要找誰、產線頁「儀表問題紀錄」與等料說明、設定差異、小數位數提醒、
升級前開的待辦證據頁（T-DQ8、T-DQ12、T-DQ15、T-DQ18）——WHY 測試（Rule 9）。規格：docs/handoff/specs/A7.md §3.17、§5.3。

WHY：值班要知道找儀電還是找資料來源、按鈕要帶到看得到紀錄的地方；使用者要求把「整條線變灰」的代價、等料時的補救與
「可以改成其他儀表照常監看」放在網頁上；畫面不能叫人按不存在的按鈕（設計查證時就發現原本寫的「切回原版本」不存在）；
新的 live 設定不能被說成停機門檻；匯出小數位數不同是試點最可能踩到的誤判；升級前因卡值被報成製程偏移的待辦，打開
證據頁要看得到開案時存的內容。

這些測試在下列任一情況回來時必須失敗：種類判斷反了、純無效值的字被改掉、按鈕仍帶去監控設定、琥珀小字寫「照常
評分」、時間單位一律寫分鐘、拿掉等料收合區或「可以改」那一段、按鈕／欄名／分頁改名卻沒改等料說明、兩種線同一句、
兩個收合區都預設展開、設定差異一律寫停機門檻、不算或不顯示卡值比例、證據頁在無法判讀時提早結束。
"""
import csv
import io
import os
import re
from pathlib import Path

import numpy as np
import pytest
from dash.development.base_component import Component

from frontend import data_workspace as fdw
from frontend import demo_app as ui
from frontend import fleet
from frontend import workbench as wb
from health_index.deploy import demo, policy, validity
from health_index.deploy.bundle import build_bundle
from health_index.deploy.data_workspace import normalize_frame, score_snapshot
from health_index.health import HealthIndex
from p011_fixtures import FEATURES as FX3, declaration as fx3_declaration, fx3_frame, spec as fx3_spec
from test_a7_versions_rollback import _ids, _text, _ui_line, _ui_paths, _walk
from test_line_page_l3 import _point_ui, line  # noqa: F401（pytest 夾具：真模型開的靜態待辦）
from test_unverified_activation import _no_truth
from test_workbench_ui import _CRIT3C, _acc3c

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；本檔會 import demo_app、建立產線，再確認一次
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))

SINCE = "2026-09-11T10:59:00+00:00"   # 台灣時間 09-11 18:59
DQ1 = {"kind": "stuck", "columns": ["PI310"], "n_columns": 8, "since_ts": SINCE, "since_exact": True,
       "since_row": 359, "value": 3.5}
DQ5 = {**DQ1, "columns": ["PI310", "TI205", "FI503", "TI606", "AI808"], "value": None}
DQF = {"kind": "frozen_row", "columns": [], "n_columns": 8, "since_ts": SINCE, "since_exact": False, "since_row": 359,
       "value": None}
WAIT_TITLE = "儀表卡住時，整條線為什麼變灰？等料、維修要很久怎麼辦"
MISJUDGE_TITLE = "儀表其實正常、被誤判成卡值時怎麼辦"


def _asset(**kw):
    a = {"process_id": "P1", "display_name": "甲線", "dataset": "synthetic", "area": "一廠", "status": "data_unavailable",
         "health": None, "alarm": None, "version": 1, "active_incidents": 0, "current_model_id": "P1__v1"}
    a.update(kw)
    return a


def _all_text(node):
    """畫出來的字：children 的字串，加上選項（RadioItems／Checklist）的標籤。"""
    out = [_text(node)]
    for c in _walk(node):
        for opt in getattr(c, "options", None) or []:
            label = opt.get("label") if isinstance(opt, dict) else opt
            out.append(_text(label) if isinstance(label, Component) else str(label))
    return "\n".join(out)


def _details(node, title):
    return [d for d in _walk(node) if type(d).__name__ == "Details" and _text(d.children[0]).startswith(title)]


def _quality(items, *, scope="static", days=None):
    th = {"multiplier": 2.0, "n_train": 2850,
          "columns": {"PI310": {"k": 184, "longest": 92, "not_applicable": False},
                      "TI205": {"k": None, "longest": 2850, "not_applicable": True}},
          "row": {"k": 5, "longest": 1, "not_applicable": False}}
    return {"rule": validity.RULE, "multiplier": 2.0, "thresholds": th, "sample_seconds": 900, "scope": scope,
            "days": days, "items": items, "more": 0}


def _item(**kw):
    it = {"column": "PI310", "kind": "stuck", "since_ts": SINCE, "since_exact": True, "since_row": 359,
          "end_ts": "2026-09-12T02:00:00+00:00", "ongoing": True, "value": 3.5, "rows": 40, "end_reason": None,
          "replaced_by": None}
    it.update(kw)
    return it


def _section(q, *, stream=False, alarms=(), applied=False):
    detail = {"asset": {"monitor_line": {"quality": q} if q is not None else {}, "stream": stream},
              "alarms": list(alarms)}
    if applied:
        detail["workspace_view"] = {}
    return fleet.quality_section(detail)


# ---------------------------------------------------------------- T-DQ8

def test_tdq8_screens_send_people_to_the_right_place_and_waiting_text_matches_the_buttons(tmp_path, monkeypatch):
    """T-DQ8 WHY：值班要知道找儀電還是找製程、按鈕要帶到看得到紀錄的地方；舊紀錄不能被猜成卡值；「整條線變灰」的代價、
    等料時的補救與「可以改成其他儀表照常監看」要放在網頁上，畫面不能叫人按不存在的按鈕。
    （「舊明細 reason_text 與 HEAD 逐字相同」已由 test_replay_workspace_p011.py::test_reason_text_keeps_old_reports_readable
    守；「夾具線版本表 golden 格以選段開頭」已由 test_a7_versions_rollback.py T-RB5 (e) 守；兩者不重寫。）"""
    # 首頁：卡值 → 請儀電確認、主按鈕到產線頁；純無效值照 HEAD
    tree = wb.overview({"assets": [_asset(data_quality=DQ1, unavailable_reason="（舊字不顯示）")], "n_alarm": 0})
    text = _text(tree)
    assert "請儀電確認 PI310（卡值）" in text and "模型載入紀錄" not in text
    assert "PI310 卡值" in text and "等料" in text and "（舊字不顯示）" not in text
    [primary] = [c for c in _walk(tree) if getattr(c, "id", None) == {"type": "ui-line", "pid": "P1"}]
    assert _text(primary) == "查看製程"
    assert not [i for i in _ids(tree) if isinstance(i, dict) and i.get("type") == "ui-config"]
    plain = _text(wb.overview({"assets": [_asset(unavailable_reason="最後一段無法判讀（x03 在第 1495–1495 列）；下一段照常評分。")], "n_alarm": 0}))
    assert "先查資料來源與模型載入紀錄" in plain and "檢查資料與模型" in plain and "下一段照常評分" in plain
    frozen = _text(wb.overview({"assets": [_asset(data_quality=DQF)], "n_alarm": 0}))
    assert "請先確認資料來源有沒有在更新" in frozen and "請儀電" not in frozen and "至少從" in frozen
    for dq in (DQ1, DQ5):
        reason = validity.quality_text(dq, kind="reason")
        assert "等料" in reason and "儀表問題紀錄" in reason
    assert "PI310、TI205、FI503 等 5 支" in validity.quality_text(DQ5, kind="reason")
    # 琥珀小字：卡值與資料來源凍結都不寫「照常評分」（之後的段也會無法判讀）
    for dq in (DQ1, DQF):
        assert "照常評分" not in validity.quality_text(dq, kind="notice", n_bad=3, latest_ts=SINCE)
    # 資料來源已恢復、最後一段已評分（ongoing=False）：不能再寫「恢復變動之前，之後的段也會無法判讀」（與綠燈打架；
    # 驗證者 r1 行為重現）。卡值那一種的接線與字由 test_validity_lines T-DQ2 (a) 第 3 輪守，這裡只補資料來源凍結那一句
    healed = validity.quality_text(DQF, kind="notice", n_bad=3, latest_ts=SINCE, ongoing=False)
    assert "資料來源凍結" in healed and "恢復評分" in healed
    assert "恢復變動之前" not in healed and "照常評分" not in healed
    # 產線頁「儀表問題紀錄」：門檻用時間講、不檢查的參數照實寫、與沒解除的持續告警重疊時加註
    alarm = {"kind": "process", "status": "open", "episode": {"start_ts": "2026-09-11T12:00:00+00:00",
                                                             "last_seen_ts": "2026-09-11T20:00:00+00:00",
                                                             "cleared_ts": None}}
    sec = _section(_quality([_item()]), alarms=[alarm])
    text = _all_text(sec)
    assert "184 筆（約 46 小時" in text and "最長停過 92 筆" in text
    assert "TI205：建模用的正常資料裡完全沒有變過，無法分辨卡住或本來就不動，不檢查卡值" in text
    assert "同期間還有沒解除的持續告警" in text and "（進行中）" in text and "同一個值 3.5" in text
    assert "同期間還有沒解除的持續告警" not in _all_text(_section(_quality([_item()]), alarms=[
        {**alarm, "episode": {**alarm["episode"], "cleared_ts": "2026-09-11T13:00:00+00:00"}}]))
    # (1) 展開規則：有進行中的卡值 → 誤判收合區展開、等料收合區收合；沒有 → 兩個都收合；不會兩個同時展開
    for q, want in ((_quality([_item()]), True), (_quality([_item(ongoing=False)]), False), (_quality([]), False)):
        s = _section(q)
        [mis], [wait] = _details(s, MISJUDGE_TITLE), _details(s, WAIT_TITLE)
        assert bool(mis.open) is want and not wait.open
    # (2) 等料說明的內容；兩種線第 4 步不同句
    static_wait = _all_text(_details(_section(_quality([_item()])), WAIT_TITLE)[0])
    stream_wait = _all_text(_details(_section(_quality([_item()], scope="stream", days=30), stream=True), WAIT_TITLE)[0])
    for s in ("等料件 3 天＝這 3 天這條線沒有監看", "數字還在跳（不是卡住）時，系統看不出來", "監控參數", "每窗資料筆數",
              "選段", "訓練用的列", "退回上一個啟用過的版本", "另一條路", "只能等儀表修好", "這是可以改的做法",
              "R1.1.1.2-Q3"):
        assert s in static_wait and s in stream_wait, s
    # 期望值改變（A8 b1，設計 §3.5-C「b1 批補的字」）：有了逐支例外之後，第一句的出路多一條；同時要講清楚不能用例外讓灰色
    # 消失（例外會把卡住的值放回評分）
    for t in (static_wait, stream_wait):
        assert "直到這支儀表的值恢復變動、標了「不檢查卡值」的例外、或改用不含它的版本為止" in t
        assert "不要用「不檢查卡值」的例外讓灰色消失" in t and "例外只給本來就會長時間停在同一個值的儀表用" in t
    [mis_ol] = [c for c in _walk(_details(_section(_quality([_item()])), MISJUDGE_TITLE)[0]) if type(c).__name__ == "Ol"]
    assert _text(mis_ol.children[0]).startswith("在下方「不檢查卡值的例外」標這支儀表")  # b1：最前面插一點
    assert "所有產線一起變" in _text(mis_ol.children[1])  # 原第 1 點往後移
    step4 = lambda t: t.split("儀表修好、值恢復變動之後")[1].split("按過資料管理")[0]  # noqa: E731
    assert "整份重新評分" in step4(static_wait) and "不重算" not in step4(static_wait)
    assert "已評過的時段不重算" in step4(stream_wait)
    # (3′) 不出現不存在的出路
    for d in (_details(_section(_quality([_item()])), WAIT_TITLE)[0], _details(_section(_quality([_item()])),
                                                                               MISJUDGE_TITLE)[0]):
        t = _all_text(d)
        assert "切回原版本" not in t and not re.search(r"沒有[^。]*按鈕", t)
    # (3) 對照實際畫出來的元件：第 1～4 步引號裡的名稱，每一個都要在畫面上找得到
    [wait] = _details(_section(_quality([_item()])), WAIT_TITLE)
    [steps] = [c for c in _walk(wait) if type(c).__name__ == "Ol"]
    names = set()
    for li in steps.children:
        names |= {n.replace("…", "").replace("vN", "v3").replace("您的名字", "王小明").strip()
                  for n in re.findall(r"「([^」]+)」", _text(li))}
    # 白名單：只收狀態字、引述句與格子內容的格式（格子格式另由 T-RB5 (e) 核對）；不得收按鈕、選項、勾選框、欄名、分頁名
    whitelist = {"選段 [起:迄]": "golden 格的格式", "選段 [120:720]": "golden 格的例子", "列 [起:迄]": "第②關讀數的格式",
                 "訓練用": "golden 格括號裡的字", "訓練用的列": "golden 格的格式（沒有選段的紀錄）",
                 "不能啟用": "啟用區的狀態字"}
    store = _ui_paths(tmp_path, monkeypatch)
    (tmp_path / "ws").mkdir()
    p, recs = _ui_line(store, "aa")
    rendered = [_all_text(ui._history_body(p["id"], 0, 0, "王小明")),
                _all_text(wb.settings_list([(store.get_process(p["id"]), recs[-1])], actor="王小明")),
                _all_text(ui._wizard_view()),
                " ".join(label for _k, label in wb.LINE_TABS)]
    for acc in (_acc3c(), _no_truth()):
        pend = {"id": "A__v3", "version": 3, "pending_activation": True, "acceptance": acc}
        rendered.append(_all_text(wb.activation_panel(pend, current={"id": "A__v2", "version": 2}, criteria=_CRIT3C,
                                                      actor="王小明")))
    d = fleet.line_detail_data(ui._REGISTRY, ui._MODELS_DIR, ui._INCIDENTS, p["id"], with_timeline=False,
                               workspace_dir=ui._DATA_DIR)
    rendered.append(_all_text(fleet.detail_panel(d)))
    screen = "\n".join(rendered)
    missing = sorted(n for n in names if n not in whitelist and n not in screen)
    assert not missing, missing
    # A8 b1：「誤判時怎麼辦」第 1 點叫人到下方「不檢查卡值的例外」標記——那一節要真的畫在產線頁上（不能指到不存在的地方）
    assert fleet.EXEMPT_TITLE == "不檢查卡值的例外" and fleet.EXEMPT_TITLE in screen
    assert {"管理此製程的監控基準", "重建基準", "監控參數", "每窗資料筆數", "建立模型", "退回上一個啟用過的版本",
            "模型與版本"} <= names
    # CSV 最後一欄分得出卡值與無效值（沒有 kind 的舊明細算無效值）
    out = demo.timeline_to_csv([{"ts": "t", "start": 0, "end": 10, "status": "unavailable",
                                 "invalid_inputs": {"PI310": {"kind": "stuck"}, "PRES": {"rows": 2}}}])
    rows = list(csv.reader(io.StringIO(out)))
    assert rows[0][-1] == "invalid_inputs" and rows[1][-1] == "PI310:stuck;PRES:invalid"
    # 建模訊息：停很久與完全沒變過的參數各一句；都沒有 → None
    info = {"n_train": 300, "sample_seconds": 60.0, "thresholds": {"columns": {
        "A": {"k": 200, "longest": 100, "not_applicable": False},
        "B": {"k": None, "longest": 300, "not_applicable": True},
        "C": {"k": 5, "longest": 1, "not_applicable": False}}}}
    note = _text(wb.stuck_build_note(info))
    assert "A 最長停 100 筆（約 100 分鐘），卡值門檻是 200 筆" in note and "B 在建模用的正常資料裡完全沒有變過" in note
    assert "C" not in note.replace("卡值", "")
    assert wb.stuck_build_note({**info, "thresholds": {"columns": {"C": info["thresholds"]["columns"]["C"]}}}) is None
    assert wb.stuck_build_note(None) is None


def test_tdq8_record_states_for_applied_unscored_and_replaced_instruments():
    """T-DQ8／T-DQ17 (c) WHY：套用的線、還沒評過的線、改用不含這支儀表的版本，紀錄區各說各的實情；換成不含它的版本
    之後不能寫成恢復（不寫期間長度），空白時要說只檢查哪些參數。"""
    assert "資料管理套用的版本" in _all_text(_section(None, applied=True))
    assert "自動監控還沒有評過這條線" in _all_text(_section(None))
    text = _all_text(_section(_quality([_item(ongoing=False, end_reason="not_monitored", replaced_by="v2")])))
    assert "之後改用不含這支儀表的 v2" in text and "是否還卡著不知道" in text
    row = text.split("同一個值 3.5")[0]
    assert "約" not in row.split("2026-09-11")[-1]
    assert "只檢查評分當時的版本監看的參數" in _all_text(_section(_quality([], scope="stream", days=30), stream=True))
    assert "只檢查目前版本監看的參數" in _all_text(_section(_quality([])))
    assert "門檻要等自動監控下一次評分才看得到" in _all_text(_section({**_quality([]), "thresholds": None}))


# ---------------------------------------------------------------- T-DQ12

def test_tdq12_live_setting_differences_are_named_by_key():
    """T-DQ12 WHY：新的 live 設定不能被說成停機門檻（Rule 12）；舊模型的快照沒有這個鍵＝不比較。"""
    text = _text(html_div(wb.policy_diff_notes([{"key": "stuck_multiplier", "label": "卡值倍數", "unit": "倍",
                                                 "scope": "live", "then": 2, "now": 3}])))
    assert "驗收時卡值倍數是 2 倍，線上目前用 3 倍" in text and "停機門檻" not in text
    old = policy.snapshot(None)
    old["values"].pop("stuck_multiplier")
    now = {"values": {k: {"value": (3 if k == "stuck_multiplier" else s.default)} for k, s in policy.SETTINGS.items()}}
    assert not [d for d in policy.diff(old, now, line=None) if d["key"] == "stuck_multiplier"]


def html_div(children):
    from dash import html
    return html.Div(children)


# ---------------------------------------------------------------- T-DQ15

def test_tdq15_rounded_export_is_flagged_with_a_reason():
    """T-DQ15 WHY：建模資料全精度、之後匯出的檔只留 1 位小數時，變化慢的儀表會常常連續好幾筆相同而大量誤判卡值——試點
    最可能踩到的誤判；報告要算比例並在上方指出原因與出路（顯示門檻 20%，不影響判斷）。"""
    rng = np.random.default_rng(5)
    x = 10 + 0.05 * rng.normal(size=(300, 3))
    b = build_bundle("A", HealthIndex().fit(x[:200]), FX3, golden=x[:200], created_at="t", window=20, compute_fwer=False)
    data, _ = normalize_frame(fx3_frame(np.round(x, 1)), fx3_spec())
    res = score_snapshot(b, data, fx3_spec(), fx3_declaration(), stop_gap_minutes=30)
    assert res["validity_ratio"] > 0.2 and res["settings"]["validity"]["multiplier"] == 2.0
    view = fdw.invalid_view(res, "Asia/Taipei")
    first = _text(view[0])
    assert "大量時段因儀表卡值而無法判讀" in first and "小數位數" in first and "卡值倍數" in first
    assert any("卡值" in _text(v) for v in view[1:])
    full, _ = normalize_frame(fx3_frame(x), fx3_spec())
    clean = score_snapshot(b, full, fx3_spec(), fx3_declaration(), stop_gap_minutes=30)
    assert "validity_ratio" not in clean and "invalid_inputs" not in clean


# ---------------------------------------------------------------- T-DQ18

def test_tdq18_old_static_case_on_a_stuck_window_still_shows_what_was_saved(line, monkeypatch):
    """T-DQ18 WHY：升級前因卡值被報成製程偏移、已開的待辦正是本批要修的案子；打開證據頁只剩一個框，開案時存的主因與
    一起偏的參數都看不到，處理的人沒有東西可核對。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    it = line.it
    before = _text(ui._event_evidence_view(it["id"]))
    assert "依目前的卡值檢查" not in before and "主因參數" in before
    real = demo.window_detail

    def stuck(*a, **k):
        d = real(*a, **k)
        return {**d, "status": "unavailable", "rbc_ranking": [], "invalid_inputs": {"TI101": {"kind": "stuck"}},
                "verdict": {"label": "無法判斷", "tone": "warn", "reason": "TI101 卡值 30 筆（同一個值 80，從 … 起）"}}
    monkeypatch.setattr(demo, "window_detail", stuck)
    out = ui._event_evidence_view(it["id"])
    text = _text(out)
    assert "依目前的卡值檢查，這段無法判讀" in text and "TI101 卡值" in text and "依當時的規則開立" in text
    assert "主因參數" in text  # 開案時存的主因卡照畫
    top = [str(c) for c, _s in (it.get("top_contributors") or [])][:1]
    assert top and top[0] in text  # 一起偏的參數用待辦存的那一份（這次的排行是空的）
    assert "無法載入" not in text


# ---------------------------------------------------------------- S1 T-ST7（一格一格的慢慢變化：畫面說明）

def _stair_item(col="TI205", **kw):
    it = {"column": col, "kind": "stair", "since_ts": SINCE, "since_exact": True, "since_row": 359,
          "end_ts": "2026-09-11T13:00:00+00:00", "ongoing": False, "value": None, "rows": 30, "end_reason": None,
          "replaced_by": None, "quantum": 0.01}
    it.update(kw)
    return it


def _row_cells(sec, col):
    rows = [c for c in _walk(sec) if type(c).__name__ == "Tr" and c.children and _text(c.children[0]) == col]
    return [[_text(td) for td in r.children] for r in rows]


def _stair_snapshot(rule=None):
    """真的跑 score_snapshot：FEED、TEMP 在第 100～219 列直線補值（兩端差 0.03、兩位小數 → 樓梯），PRES 同一段兩端四捨五入
    後相同（平的，照判卡值）；LEVEL 是沒補值的真實資料（三支同時不動會被整列規則判成資料來源凍結，S1 不改那條規則）。
    建模資料也只留兩位小數（最小單位才是 0.01）。"""
    import pandas as pd

    from p011_fixtures import UNITS, fx3_clean
    cols = [*FX3, "LEVEL"]
    rng = np.random.default_rng(12)
    x = np.c_[np.round(fx3_clean(), 2), np.round(70 + rng.normal(size=300), 2)]
    b = build_bundle("A", HealthIndex().fit(x[:200]), cols, golden=x[:200], created_at="t", window=20, compute_fwer=False)
    v = np.c_[np.round(fx3_clean()[::-1], 2), np.round(70 + rng.normal(size=300), 2)]
    for j, (lo, hi) in enumerate(((9.97, 10.0), (49.97, 50.0))):
        v[99, j], v[220, j] = lo, hi
        v[100:220, j] = np.round(np.interp(np.arange(100, 220), [99, 220], [lo, hi]), 2)
    v[99:221, 2] = 3.0
    v[98, 2], v[221, 2] = 2.5, 3.5
    frame = pd.DataFrame({"時間": pd.date_range("2026-09-01 08:00", periods=len(v), freq="min").strftime("%Y-%m-%d %H:%M:%S"),
                          **{c: v[:, j] for j, c in enumerate(cols)}, "產品": "A", "機台": "R-101"})
    units = {**UNITS, "LEVEL": "%"}
    mapping = fx3_spec(features=cols, units=units)
    data, _ = normalize_frame(frame, mapping)
    res = score_snapshot(b, data, mapping, fx3_declaration(feature_map={c: c for c in cols}, model_units=units),
                         stop_gap_minutes=30)
    if rule is not None:
        res["settings"]["validity"]["rule"] = rule
    return res


def _snapshot_report(result):
    return dict(id="r", created_at="2026-10-16T10:00:00+08:00", title="T", limitations="X only",
                snapshot=dict(id="s1", mapping=dict(timezone="Asia/Taipei"),
                              summary=dict(start="2026-09-01T00:00:00+00:00", end="2026-09-01T05:00:00+00:00")),
                model=dict(id="m", version=1, display_name="L", sha256="h"),
                declaration=dict(machine="R-101", product="A", actor="e", note="n"), result=result)


def test_tst7_screens_say_what_the_staircase_is_and_what_to_do(line, monkeypatch):
    """T-ST7 WHY（使用者 2026-10-16：「頁面上要有顯示說明當下判斷到這種情況，這人員才知道什麼問題，以及如何用資料往下
    做」）：判斷到階梯時，產線頁、檢查報告、驗證報告、下鑽都要寫出是什麼問題、為什麼不算卡值、資料接下來怎麼做；套用的
    線沒有儀表問題紀錄，要在驗證報告看到。字句被刪、接線漏掉、或把階梯說成卡住時要紅（Rule 9）。"""
    import time

    from dash import html as _html

    from frontend import replay_workspace as frw
    alarm = {"kind": "process", "status": "open", "episode": {"start_ts": "2026-09-11T12:00:00+00:00",
                                                             "last_seen_ts": "2026-09-11T20:00:00+00:00",
                                                             "cleared_ts": None}}
    # (a) 只有階梯紀錄：問題欄、說明欄（取代卡值的句子，不出現「卡住」「卡著」）、收合區預設打開、沒有「無法判讀」那句
    for kw, alarms, extra in (({}, [], None), ({}, [alarm], "alarm"),
                              ({"end_reason": "not_monitored", "replaced_by": "v2"}, [], "nm")):
        it = _stair_item(**kw)
        sec = _section(_quality([it]), alarms=alarms)
        [cells] = _row_cells(sec, "TI205")
        assert cells[1] == validity.KIND_ZH["stair"] and cells[3].startswith(validity.stair_note(it))
        assert "卡住" not in cells[3] and "卡著" not in cells[3]
        if extra == "alarm":
            assert validity.stair_alarm_note(wb.shown_time(alarm["episode"]["start_ts"])) in cells[3]
        if extra == "nm":
            assert validity.stair_not_monitored_note("v2") in cells[3]
        [how] = _details(sec, validity.STAIR_HOWTO_TITLE)
        assert how.open is True and validity.STAIR_WHAT in _all_text(how)
        [ol] = [c for c in _walk(how) if type(c).__name__ == "Ol"]
        assert [_text(li) for li in ol.children] == list(validity.STAIR_STEPS) and len(ol.children) == 5
        assert fleet._QUALITY_GRAY not in _all_text(sec)
    # (b) 卡值完全落在兩筆別支階梯的時段裡 → 加註（n 不含自己）；長卡值只和一小段階梯部分重疊 → 不加；同一支卡值後緊接
    #     著自己的階梯 → 加「緊接著」那句
    stuck = _item(column="PI310", ongoing=False, since_ts="2026-09-11T11:10:00+00:00", end_ts="2026-09-11T12:50:00+00:00")
    stairs = [_stair_item("TI205", since_ts="2026-09-11T11:00:00+00:00", end_ts="2026-09-11T13:00:00+00:00"),
              _stair_item("FI503", since_ts="2026-09-11T11:05:00+00:00", end_ts="2026-09-11T12:55:00+00:00")]
    sec = _section(_quality([stuck, *stairs]))
    [cells] = _row_cells(sec, "PI310")
    assert validity.stuck_near_stair_note(2) in cells[3] and fleet._QUALITY_GRAY in _all_text(sec)
    long_stuck = _item(column="PI310", ongoing=False, since_ts="2026-09-09T00:00:00+00:00",
                       end_ts="2026-09-12T00:00:00+00:00")
    [cells] = _row_cells(_section(_quality([long_stuck, stairs[0]])), "PI310")
    assert "也可能是補值" not in cells[3]
    own = _stair_item("PI310", since_ts="2026-09-11T12:51:00+00:00", end_ts="2026-09-11T14:00:00+00:00")
    rows = _row_cells(_section(_quality([stuck, own])), "PI310")
    assert any(validity.stuck_then_stair_note() in r[3] for r in rows)
    # 自己那支的階梯紀錄不算「別支」（只有自己時不加「也可能是補值」）
    overlap = _stair_item("PI310", since_ts="2026-09-11T12:40:00+00:00", end_ts="2026-09-11T14:00:00+00:00")
    rows = _row_cells(_section(_quality([stuck, overlap])), "PI310")
    assert rows and not any("也可能是補值" in r[3] for r in rows)
    assert not any(validity.stuck_then_stair_note() in r[3] for r in _row_cells(_section(_quality([stuck])), "PI310"))
    # (c) 卡值怎麼判斷：有規則說明；有最小單位寫出來；舊門檻沒有這個鍵 → 不寫、不出錯
    q = _quality([_item()])
    q["thresholds"]["columns"]["PI310"]["quantum"] = 0.010000000000005116
    text = _all_text(_html.Div(fleet._threshold_text(q)))
    assert validity.STAIR_RULE_TEXT in text and "最長停過 92 筆；最小單位 0.01）" in text
    assert "最小單位" not in _all_text(_html.Div(fleet._threshold_text(_quality([_item()])))).replace(
        validity.STAIR_RULE_TEXT, "")
    # (d) 檢查報告（經 report_view 畫出來）：提醒框、兩支欄名、收合區；平的那支卡值完全落在補值時段裡 → 點名；舊規則提醒
    res = _stair_snapshot()
    assert set(res["stair_inputs"]) == {"FEED", "TEMP"}
    assert validity.stuck_beside_stair(res["points"]) == {"PRES": 2}
    text = _all_text(fdw.report_view(_snapshot_report(res)))
    assert "有儀表一格一格慢慢變（這幾支不算卡值，照常用來評分）" in text and "FEED（首次" in text and "TEMP（首次" in text
    assert validity.STAIR_HOWTO_TITLE in text and validity.stuck_near_stair_note(2, columns=["PRES"]) in text
    assert "這份報告用舊版卡值規則算的" not in text
    old = _all_text(fdw.report_view(_snapshot_report(_stair_snapshot(rule="stuck_v1"))))
    assert "這份報告用舊版卡值規則算的" in old and "「用原模型檢查」" in old
    # (e) 驗證報告（套用的線看這裡）：同一份結果當原模型
    report = dict(id="v", title="驗證", created_at="2026-10-16T10:00:00+08:00", results={"reference": res},
                  artifacts={"reference": {"id": "m", "sha256": "h"}}, independence={})
    text = _all_text(frw.report_view(report))
    assert "有儀表一格一格慢慢變（這幾支不算卡值，照常用來評分）" in text and validity.STAIR_HOWTO_TITLE in text
    text = _all_text(frw.report_view({**report, "results": {"reference": _stair_snapshot(rule="stuck_v1")}}))
    assert "這份報告用舊版卡值規則算的" in text and "「驗證與使用版本」重新驗證" in text
    # (f) 意圖斷言：兩種成因、不講死、教人用資料確認、不把它叫成卡住
    note = validity.stair_note({"quantum": 0.5})
    assert "不當成卡值" in note and "補" in note and "製程" in note and "（每格 0.5）" in note
    assert not validity.STAIR_WHAT.startswith("這不是") and "分不出來" in validity.STAIR_WHAT
    steps = "".join(validity.STAIR_STEPS)
    assert all(s in steps for s in ("原始紀錄", "留空白", "重建基準", "儀電")) and "整條線為什麼變灰" not in steps
    assert "卡住" not in validity.KIND_ZH["stair"]
    # (g) 下鑽：有 stair_inputs 的段，最上面寫一句（無法判讀時加在「無法判斷」後面）；沒有就不寫
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    s, e = line.it["window"]
    pts = [{"start": s, "end": e, "ts": "2026-01-01 21:00:00", "evaluated_at": "2026-01-01 21:59:00"}]
    click = {"points": [{"x": "2026-01-01 21:00:00", "customdata": [None, None, None, None, s, e - s]}]}
    run = {"key": wb.run_key(bundle), "at": time.time()}
    st = {"TI101": {"rows": 30, "quantum": 0.01}}
    real = demo.window_detail
    want = validity.stair_drill_text(st)
    monkeypatch.setattr(demo, "window_detail", lambda *a, **k: {**real(*a, **k), "stair_inputs": st})
    for role in ("operator", "engineer"):
        assert _text(ui._detail(click, role, bundle, "synthetic", 60, pts, run)).startswith(want), role
    monkeypatch.setattr(demo, "window_detail", lambda *a, **k: {"status": "unavailable", "stair_inputs": st,
                                                                 "verdict": {"reason": "PRES 卡值 30 筆"}})
    out = _text(ui._detail(click, "operator", bundle, "synthetic", 60, pts, run))
    assert out.startswith("無法判斷：PRES 卡值 30 筆") and want in out
    monkeypatch.setattr(demo, "window_detail", real)
    assert want not in _text(ui._detail(click, "operator", bundle, "synthetic", 60, pts, run))
