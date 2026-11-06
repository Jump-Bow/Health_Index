"""畫面流程定稿 G2：P0／P1 畫面殘留（§5 V2、V3、V6–V11、V16；§8.3 T-V*）WHY 測試（Rule 9）。

WHY 總述：這些都是先前批次驗證者記下、畫面上仍在誤導使用者的地方——
- 時間：卡片「開案：…+00:00」等原始 UTC 字串會讓人看錯 8 小時（devlog 10-07）；4 張圖的橫軸時區只靠程式碼，沒有測試守住。
- 舊說法：側欄「尚未連接現場資料」、「回播現役版本時持續告警會建立事件」「不建立正式告警」「開啟異常證據完成歷史回播後才會
  記錄持續告警待辦」在 P1-M3 自動監控上線後都不對了，會讓值班以為系統沒在收資料、或以為看頁面才會開待辦。
- 死路與殘值：處理中的待辦沒有「改由我負責」、新增產線沿用上一次的資料版本、量測極限勾選框在改時段後還留著、
  效益估算輸入框改了沒反應、第②關對自家資料顯示用不到的建模方式說明。
T-V1、T-V2（回退到內容相同的快照）在 tests/test_replay_workspace.py 與 tests/test_replay_workspace_ui.py。
"""
import os
import re
from types import SimpleNamespace

import pandas as pd
import pytest
from dash import Dash, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import workbench as wb
from test_candidate_workspace import case  # noqa: F401  (pytest fixture)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；這個檔案會 import demo_app、建立產線與待辦，再確認一次不是專案的 data/
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, "data"))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, "data"))

_UTC = "2026-10-10T01:00:00+00:00"       # 紀錄時間（系統時鐘，有時區）→ 台灣時間 09:00
_SHOWN = "2026-10-10 09:00（台灣時間）"
# 原始 ISO 寫法：日期與時間之間的 T、或 +hh:mm 時差（畫面上不得出現；devlog 10-07「開案：…+00:00」看錯 8 小時）
_ISO = re.compile(r"\dT\d\d:\d\d|\+\d\d:\d\d")


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    """畫面上看得到的文字（children 字串；不含 id、樣式等屬性，避免把元件屬性裡的 ISO 字串當成畫面文字）。"""
    out = []
    for c in _walk(node):
        kids = getattr(c, "children", None)
        for k in (kids if isinstance(kids, (list, tuple)) else [kids]):
            if isinstance(k, (str, int, float)):
                out.append(str(k))
    if isinstance(node, str):
        out.append(node)
    return "\n".join(out)


def _no_iso(text, where):
    hits = _ISO.findall(text)
    assert not hits, f"{where} 仍印原始 ISO 時間：{hits}\n{text}"


def _env(monkeypatch, tmp_path):
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir()
    data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    monkeypatch.setattr(ui, "_MODELS_IS_DEFAULT", False)
    monkeypatch.setattr(ui, "_LEGACY_DIRS", ())
    return str(models / "registry.json")


def _incident(**kw):
    it = {"id": "INC-0001", "kind": "process", "status": "open", "top_cause": "TI101", "health": 0.2,
          "confidence": 0.9, "detected_at": _UTC, "opened_at": _UTC, "severity": "warning", "product": "P",
          "title_prefix": None, "evidence": [{"key": "k1", "source_mode": "static"}], "status_rev": 0}
    it.update(kw)
    return it


# ---------------------------------------------------------------- V3（T-V8）時間不印原始 ISO

def test_tv8_event_card_opened_time_is_taiwan_time_not_raw_utc():
    """T-V8 WHY（devlog 10-07）：待辦卡「開案：2026-10-10T01:00:00+00:00」——值班看到 01:00 會以為是凌晨一點開的，
    實際是台灣時間 09:00。開案是系統時鐘（有時區）→ 一律換台灣時間並標「（台灣時間）」。"""
    card = _text(wb.event_list({"incidents": [_incident()]}, {"P": "A 線"}, "active"))
    _no_iso(card, "待辦卡")
    assert f"開案：{_SHOWN}" in card, card


def test_tv8_data_time_of_timezone_less_data_is_not_called_taiwan_time():
    """T-V8 WHY：沒有時差的資料（期間標 naive_time）存檔時是 UTC 寫法；卡片與產線頁告警紀錄要換回原本的寫法、標「資料未標
    時區」，不能說成台灣時間（P0 收尾 shown_time 規則：不猜），也不能印 +00:00。"""
    from frontend import fleet
    from health_index.deploy.episodes import utc_text
    # 存檔：沒有時差的資料時間依既有規則當本機時間換成 UTC 存（utc_text）；畫面要換回原本的 11:00
    naive = _incident(detected_at=utc_text("2026-10-09 11:00:00"), episode={"naive_time": True})
    for where, view in (("待辦卡", wb.event_list({"incidents": [naive]}, {"P": "A 線"}, "active")),
                        ("產線頁告警紀錄", fleet._alarm_history_view([naive]))):
        text = _text(view)
        _no_iso(text, where)
        assert "2026-10-09 11:00（資料未標時區）" in text and "台灣時間）" not in text.replace(f"開案：{_SHOWN}", ""), text


def test_tv8_line_page_alarm_list_shows_taiwan_time():
    """T-V8 WHY：產線頁告警紀錄原本印 detected_at[:19]（「2026-10-10T01:00:00」），沒有時區、還差 8 小時。"""
    from frontend import fleet
    text = _text(fleet._alarm_history_view([_incident()]))
    _no_iso(text, "產線頁告警紀錄")
    assert _SHOWN in text, text


def test_tv8_version_table_audit_table_and_model_info_use_taiwan_time(tmp_path, monkeypatch):
    """T-V8 WHY：版本表「建立時間」、稽核表「時間」、產線頁模型資訊「建於」原本都印 created_at[:19]／at[:19]（UTC 或含 T），
    主管核對「哪一版、誰、什麼時候」時會看錯 8 小時。"""
    from frontend import fleet
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    registry = _env(monkeypatch, tmp_path)
    store = AssetStore(registry)
    p = store.create_process(display_name="甲線", dataset="tep_tp", by="王小明", at=_UTC)
    store.record_build(p["id"], path="m.joblib", dataset="tep_tp", golden_range=[0, 300], fingerprint_hi=0.9,
                       by="王小明", at=_UTC)
    body = _text(ui._history_body(p["id"], 0))
    _no_iso(body, "版本與稽核表")
    assert body.count(_SHOWN) >= 3, body  # 版本表 1 列＋稽核表 2 列（建立產線、建模）
    info = _text(fleet._model_info_view(demo.model_history(registry, p["id"])))
    _no_iso(info, "產線頁模型資訊")
    assert f"建於 {_SHOWN}" in info, info


def test_tv8_activation_and_policy_records_use_taiwan_time(tmp_path):
    """T-V8 WHY：啟用區「（某某 於 … 啟用）」、判斷規則「上次修改」、修改紀錄與產線身分的「建立於」原本印 ISO 字串。"""
    from health_index.deploy import policy
    m = {"id": "m1", "version": 3, "pending_activation": False, "activated_by": "王小明", "activated_at": _UTC,
         "acceptance": {}}
    panel = _text(wb.activation_panel(m, current=m, criteria={"min_windows": 0, "alarm_count": 2}))
    _no_iso(panel, "啟用區")
    assert f"王小明 於 {_SHOWN} 啟用" in panel, panel
    policy.update(str(tmp_path), "stop_gap_minutes", 45, by="李工程師", reason="依停機紀錄", at=_UTC)
    line = {"id": "old", "created_at": _UTC, "display_name": "舊線"}
    state = policy.read(str(tmp_path))
    text = _text(wb.policy_panel(state))
    _no_iso(text, "判斷規則設定")
    assert f"上次修改：李工程師，{_SHOWN}" in text and f"{_SHOWN} · 李工程師" in text, text
    # 產線身分的建立時間（殘留設定取代、建模快照屬於另一條線、清除殘留設定的訊息）
    audit = wb._audit_line({"at": _UTC, "by": "李工程師", "key": "stop_gap_minutes", "line": line, "old": None, "new": 60,
                            "reason": "r", "replaced_stale": {"created_at": _UTC, "value": 30}})
    mismatch = _text(wb.policy_diff_notes([{"key": "stop_gap_minutes", "label": "停機門檻", "unit": "分鐘", "scope": "live",
                                            "then": 30, "now": None, "kind": "line_mismatch", "snapshot_line": line}]))
    for where, t in (("修改紀錄", audit), ("設定差異提示", mismatch)):
        _no_iso(t, where)
        assert _SHOWN in t, t
    policy.update_line(str(tmp_path), "stop_gap_minutes", line, 90, by="李工程師", reason="r",
                       expected_version=policy.read(str(tmp_path))["version"], at=_UTC)
    cleared = wb.clear_line_policy(str(tmp_path), line, "李工程師", "清掉殘留", policy.read(str(tmp_path))["version"])
    _no_iso(cleared, "清除殘留設定訊息")
    assert f"建立於 {_SHOWN}" in cleared, cleared


# ---------------------------------------------------------------- V2（T-V3～T-V6）4 張圖的時間軸

_NAIVE = pd.to_datetime(["2026-01-03 20:00:00", "2026-01-03 20:01:00", "2026-01-03 20:02:00"])
_AWARE = _NAIVE.tz_localize("UTC")


def _frame(stamps):
    f = pd.DataFrame({"timestamp": stamps, "p": [1.0, 2.0, 3.0], "machine_id": "M1", "source_row": [0, 1, 2],
                      "grade_label": "A", "mode": "steady", "campaign_id": "A1"})
    return f


def _assert_axis(title_of):
    """沒有時區 → 標「資料未標時區」、不得寫 UTC（不能叫人對沒有時區的資料自己加 8 小時）；有時區 → 標 UTC 並附換算。
    兩種情況都要測：把 axis_time_title 換成任一種常數，其中一種一定紅（變異確認）。"""
    naive = title_of(_NAIVE)
    assert "資料未標時區" in naive and "UTC" not in naive, naive
    aware = title_of(_AWARE)
    assert "UTC" in aware and "台灣時間" in aware and "資料未標時區" not in aware, aware


def _calls(register, **kw):
    app = Dash(__name__)
    register(app, **kw)
    return {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values()}


def test_tv3_replay_window_detail_axis_follows_data_timezone(tmp_path, monkeypatch):
    """T-V3 WHY：資料管理「④ 查看單一視窗的參數」圖直接畫資料版本的時間欄；P0 收尾只用測試鎖住了 2 張圖，這張改壞了
    （例如寫死「UTC」）不會有人發現。

    期望值跟著程式改（W1b §3.9）：window_detail 先依驗證紀錄的機台篩資料，再核對原檔列號取到的列數；真的驗證紀錄一定有 machine
    （replay_workspace.py:504-505），假紀錄補上同一個值。這張圖的時區斷言照舊。"""
    from frontend import replay_workspace as rw
    from health_index.deploy.replay_workspace import ReplayWorkspace
    report = {"snapshot_id": "s", "results": {"reference": {"points": [
        {"source_rows": [0, 1, 2], "persisted_alarm": False, "raw_alarm": False, "health_index": 0.9,
         "timestamp": None, "end_timestamp": None}]}},
        "declaration": {"machine": "M1", "feature_map": {"p": "p"}, "model_units": {"p": "kPa"}}}
    window_detail = _calls(rw.register, data_dir=tmp_path, registry_path=str(tmp_path / "r.json"),
                           models_dir=str(tmp_path))["window_detail"]
    monkeypatch.setattr(ReplayWorkspace, "validation", lambda self, i: report)

    def title(stamps):
        monkeypatch.setattr(ReplayWorkspace, "read_snapshot", lambda self, s: ({}, _frame(stamps)))
        graph = next(c for c in _walk(window_detail("reference:0", "v")) if hasattr(c, "figure"))
        return graph.figure.layout.xaxis.title.text
    _assert_axis(title)


def test_tv4_candidate_comparison_axis_follows_data_timezone(case):
    """T-V4 WHY：新舊模型比較圖的橫軸同樣要依資料本身標時區（P0 收尾）；這張圖原本沒有測試。用真的候選比較報告，
    再把它的時間換成沒有時區的寫法（舊快照、內建資料常見）。"""
    import copy
    from frontend import candidate_workspace as cw
    from test_candidate_workspace import APPROVAL
    w, _, imported, _ = case
    inputs = imported()
    candidate = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    report = w.compare(candidate['id'])

    def title(stamps):
        r = copy.deepcopy(report)
        for key in ('reference_result', 'candidate_result'):
            for i, p in enumerate(r[key]['points']):
                p['timestamp'] = stamps[i % len(stamps)].isoformat()
        graph = next(c for c in _walk(cw.comparison_view(r)) if hasattr(c, "figure"))
        return graph.figure.layout.xaxis.title.text
    _assert_axis(title)


def test_tv5_candidate_plan_preview_axis_follows_data_timezone(tmp_path, monkeypatch):
    """T-V5 WHY：建立候選前的「訓練段／比較段」預覽圖直接畫資料版本的時間欄；沒有時區的資料不能宣稱 UTC。"""
    from frontend import candidate_workspace as cw
    from health_index.deploy.candidate_workspace import CandidateWorkspace
    plan = {"snapshot_id": "s", "declaration": {"machine": "M1", "feature_map": {"p": "p"}, "sample_seconds": 60},
            "training": {"start": "2026-01-03 20:00:00", "end": "2026-01-03 20:01:00"},
            "comparison": {"start": "2026-01-03 20:01:00", "end": "2026-01-03 20:02:00"},
            "snapshot": {"mapping": {"units": {"p": "kPa"}}}}
    preview_plan = _calls(cw.register, data_dir=tmp_path)["preview_plan"]
    monkeypatch.setattr(CandidateWorkspace, "plan", lambda self, i: plan)

    def title(stamps):
        monkeypatch.setattr(CandidateWorkspace, "read_snapshot", lambda self, s: ({}, _frame(stamps)))
        graph = next(c for c in _walk(preview_plan("plan", "p")) if hasattr(c, "figure"))
        return graph.figure.layout.xaxis.title.text
    _assert_axis(title)


def test_tv6_data_management_curve_axis_follows_data_timezone(tmp_path, monkeypatch):
    """T-V6 WHY：資料管理「資料曲線」圖（選資料版本後第一張圖）的橫軸；沒有時區的資料不能叫人加 8 小時。"""
    from frontend import data_workspace as dw
    from health_index.deploy.data_workspace import DataWorkspace
    curve = _calls(dw.register, data_dir=tmp_path, registry_path=str(tmp_path / "r.json"),
                   models_dir=str(tmp_path))["curve"]
    rec = {"mapping": {"features": ["p"], "units": {"p": "kPa"}}}

    def title(stamps):
        monkeypatch.setattr(DataWorkspace, "read_snapshot", lambda self, s: (rec, _frame(stamps)))
        return curve("s", "p").layout.xaxis.title.text
    _assert_axis(title)


# ---------------------------------------------------------------- V6（T-V11）側欄、頁首

def test_tv11_sidebar_and_header_do_not_say_no_field_data():
    """T-V11 WHY：P1-M3 起有自動監控、P1-M5／M7 可接檔案與 API 資料來源；側欄「尚未連接現場資料」、頁首「歷史資料／模擬」
    會讓值班以為系統沒在收資料、待辦不會自己開。改寫成「資料來源依產線而定」。"""
    layout = str(ui.app.layout)
    assert "尚未連接現場資料" not in layout and "歷史資料／模擬" not in layout
    assert "依產線而定" in layout and "自動監控" in layout


# ---------------------------------------------------------------- V7（T-V12）改由我負責

def test_tv12_in_progress_incident_can_be_taken_over_and_history_keeps_the_previous_owner(tmp_path, monkeypatch):
    """T-V12 WHY（devlog 10-08 已知限制）：交班時處理中的待辦沒有按鈕可以換人，只能關案重開或照舊掛在上一班名下。
    store 已支援 ack→ack 換人；卡片要有「改由我負責」，按下後負責人換成這一欄的名字（已帶入目前使用者），歷程留著舊負責人。"""
    from health_index.deploy.events import IncidentStore
    path = str(tmp_path / "events.json")
    monkeypatch.setattr(ui, "_INCIDENTS", path)
    s = IncidentStore(path)
    inc = s.open_incident(product="P", window=[0, 60], health=0.4, confidence=0.9, top_cause="T1",
                          detected_at=_UTC, opened_at=_UTC)
    open_card = wb.event_list({"incidents": s.list()}, {"P": "A 線"}, "active")
    assert "改由我負責" not in _text(open_card) and "認領此事件" in _text(open_card)
    s.ack(inc.id, by="乙", expected_status_rev=0)
    card = wb.event_list({"incidents": s.list()}, {"P": "A 線"}, "active")
    take = [c for c in _walk(card) if getattr(c, "id", None) == {"type": "ack-inc", "id": inc.id}]
    assert len(take) == 1 and "改由我負責" in _text(take[0])  # 沿用既有認領 callback 的按鈕 id
    rev = next(c for c in _walk(card) if getattr(c, "id", None) == {"type": "rev-inc", "id": inc.id}).data
    states = [[{"id": {"type": "note-inc", "id": inc.id}, "value": None}],
              [{"id": {"type": "reason-inc", "id": inc.id}, "value": "real"}],
              [{"id": {"type": "rev-inc", "id": inc.id}, "value": rev}], []]
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id={"type": "ack-inc", "id": inc.id},
                                                   triggered=[{"value": 1}], states_list=states))
    ui._event_action([1], [], [], [None], ["real"], [rev], [], "丙", 0)
    rec = next(it for it in s.list() if it["id"] == inc.id)
    assert rec["ack_by"] == "丙" and rec["status"] == "ack"
    assert rec["history"][-1].get("previous_ack_by") == "乙"
    history = _text(wb.event_list({"incidents": s.list()}, {"P": "A 線"}, "active"))
    assert "乙　認領" in history and "丙　認領" in history, history
    s.close(inc.id, note="ok", by="丙", expected_status_rev=rec["status_rev"])
    assert "改由我負責" not in _text(wb.event_list({"incidents": s.list()}, {"P": "A 線"}, "all"))


# ---------------------------------------------------------------- V8（T-V13）新增產線不沿用上次的資料版本

_A, _B = "ws-" + "a" * 32 + "-m1", "ws-" + "b" * 32 + "-m1"


def test_tv13_new_line_does_not_reuse_the_last_data_version(monkeypatch):
    """T-V13 WHY（devlog 10-09 M4）：建好一條自家資料線後再按「新增產線」，第①關沿用上次選的資料版本，一路按下一步就會
    把新產線建到上一條線的資料上。從「新增產線」進來時清空，要人自己選；從資料管理「用這份資料建第一個基準」進來時照帶
    那份資料。"""
    monkeypatch.setattr(ui._wsd, "options", lambda root=None: [{"label": "A 線九月", "value": _A},
                                                              {"label": "B 線九月", "value": _B}])
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-new", triggered=[{"value": 1}]))
    wp, screen, _ = ui._enter_wizard(1, [])
    assert screen == "wizard" and not wp.get("preset")
    options, value = ui._wiz_source("workspace", wp, current=_A, triggered="wiz-proc")
    assert value is None and {o["value"] for o in options} == {_A, _B}
    # 示範資料也一樣（上一次選的示範資料不沿用）
    assert ui._wiz_source("demo", wp, current="tep_tp", triggered="wiz-proc")[1] is None
    # 已經在精靈裡、自己換資料來源：照原本規則（原本選的仍在清單就不變）
    assert ui._wiz_source("workspace", wp, current=_A, triggered="wiz-source")[1] == _A
    # 從資料管理「用這份資料建第一個基準」進來：照帶那份資料
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="dm-build-first", triggered=[{"value": 1}]))
    wp_first, _, _ = ui._enter_wizard(None, [], 1, "b" * 32)
    assert ui._wiz_source("workspace", wp_first, current=_A, triggered="wiz-proc")[1] == _B
    # 清空之後第①關要請人選，不能說成「資料管理裡還沒有資料版本」（清單其實有資料）
    text = _text(ui._on_dataset(None, [{"label": "A 線九月", "value": _A}])[0])
    assert "請" in text and "選" in text and "還沒有資料版本" not in text, text
    assert "還沒有資料版本" in _text(ui._on_dataset(None, [])[0])


def test_tv13_build_without_a_chosen_dataset_says_so_and_creates_nothing(tmp_path, monkeypatch):
    """T-V13 WHY：清空之後若沒選資料就按「建立模型」，要明講「請先選資料」，不能建出一條沒有資料的產線。"""
    from health_index.deploy.assets import AssetStore
    registry = _env(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "新線", None, None, [0, 600], 60, [], [], None)
    assert "請先在第①關選擇資料" in _text(out[1]), out[1]
    assert AssetStore(registry).list_processes(include_deleted=True) == []


# ---------------------------------------------------------------- V9 第②關說明（定稿 §8.3 未編號，沿用 V 號）

def test_tv9_step2_build_method_text_is_hidden_for_own_data(monkeypatch):
    """T-V9 WHY（devlog 10-09 M4 已知限制）：第②關「所選基準段外若有至少 2 段已確認正常的資料…就整段建模」這段通用說明，
    對自家資料（沒有標準答案、一律前後各半）不成立，卻照樣顯示，讓人以為自家資料也可能整段建模。依資料切換顯示。"""
    note = [c for c in _walk(ui.app.layout) if getattr(c, "id", None) == "wiz-method-note"]
    assert len(note) == 1 and "整段建模" in _text(note[0])
    key = next(k for k in ui.app.callback_map if "wiz-method-note.style" in k)
    assert ui.app.callback_map[key]["callback"].__name__ == "_on_dataset"
    monkeypatch.setattr(ui, "_own_overview", lambda name, cat, ov: "自家資料摘要")
    monkeypatch.setattr(ui.catalog, "describe", lambda name: {"title": "x", "blurb": "", "y_label": None,
                                                              "default_window": 60})
    monkeypatch.setattr(ui.demo, "dataset_overview", lambda name: {"n_rows": 300, "golden_suggested": [0, 100],
                                                                    "n_features": 2, "segments": [], "x_columns": ["a", "b"]})
    monkeypatch.setattr(ui.demo, "dataset_preview", lambda name: {"segments": []})
    monkeypatch.setattr(ui.demo, "sample_seconds", lambda name: 60)
    assert ui._on_dataset(_A)[-1] == {"display": "none"}
    assert ui._on_dataset("tep_tp")[-1].get("display") != "none"


# ---------------------------------------------------------------- V10 資料管理量測極限勾選框（未編號，沿用 V 號）

def test_tv10_data_management_range_confirmation_is_reset_when_period_or_setting_changes():
    """T-V10 WHY（devlog 10-10）：資料管理從 API 抓時，提醒「量測極限可能填成了規格界限」後改時段或設定重新試抓，勾選框
    還看得到、甚至還勾著——沒看到新提醒就沿用舊確認。比照精靈的 _wiz_api_range_reset：時段、設定或重新試抓時一起收起並清勾。

    篩選跟著程式改（D2，W1b §3.5 (d)；W1b §6 沒列到這一條）：資料夾匯入多了第三顆保存按鈕 dm-folder-save，它的 callback 和 save_snapshot 同樣
    8 個輸出，也要排除，才找得到「重置」那一個 callback；斷言不變。

    擴充（D2 修正回合，V1 建議修 3）：重新讀取或重新列出（dm-parsed 變了）也一起收起並清勾，同一個 WHY：換了資料，舊的確認不算數。"""
    from frontend import api_sources
    resets = [v for k, v in ui.app.callback_map.items()
              if "dm-range-confirm-box.style@" in k and "dm-range-confirm.value@" in k
              and not any(i["id"] in ("dm-api-save", "dm-save", "dm-folder-save") for i in v["inputs"])]
    assert len(resets) == 1, [k for k in ui.app.callback_map if "dm-range-confirm" in k]
    triggers = {i["id"] for i in resets[0]["inputs"]}
    assert {"dm-api-from", "dm-api-to", "dm-api-test", "dm-api-existing"} <= triggers
    assert {f"dm-api-{k.replace('_', '-')}" for k in api_sources._FIELDS} <= triggers  # 每個連線設定欄
    assert "dm-parsed" in triggers
    assert resets[0]["callback"].__wrapped__("x") == ({"display": "none"}, [])


# ---------------------------------------------------------------- V11（T-V14）效益估算輸入框

def test_tv14_roi_input_that_did_nothing_is_removed():
    """T-V14 WHY（報告 ux T8 死路、U8(d)）：「效益估算設定」輸入框改了畫面沒有任何變化（數字沒顯示在任何地方），是死路。
    先拿掉，P2-5 接回數字時再放回。"""
    assert not [c for c in _walk(ui.app.layout) if getattr(c, "id", None) == "roi-loss"]
    assert "效益估算設定" not in str(ui.app.layout)
    for v in ui.app.callback_map.values():
        assert all(i["id"] != "roi-loss" for i in v["inputs"] + v.get("state", []))


# ---------------------------------------------------------------- V16 會誤導「會不會開待辦」的舊說法

_OLD = ("才會記錄持續告警待辦", "持續告警會建立事件", "不建立正式告警")


def test_tv16_no_old_claims_about_when_tasks_are_opened(tmp_path, monkeypatch):
    """T-V16 WHY：P1-M3 起待辦由自動監控開立（沒人開網頁也會開）、看頁面不會開；套用的線自動監控依報告開待辦。三句舊說法
    （產線頁告警列空清單、啟用結果、套用版本頁）會讓人以為「要打開頁面才會開待辦」或「套用的線不會開待辦」。"""
    from frontend import fleet, replay_workspace as rw
    from health_index.deploy.assets import AssetStore
    empty = _text(fleet._alarm_history_view([]))
    assert "待辦由自動監控開立" in empty and "不會新增待辦" in empty, empty
    registry = _env(monkeypatch, tmp_path)
    store = AssetStore(registry)
    p = store.create_process(display_name="甲線", dataset="tep_tp", by="王小明")
    m = store.record_build(p["id"], path="m.joblib", dataset="tep_tp", golden_range=[0, 300], fingerprint_hi=0.9)
    done = _text(ui._wizard_done({"process_id": p["id"], "model_id": m["id"]}))
    assert "待辦由自動監控開立" in done and "不會新增待辦" in done, done
    report = {"title": "報告", "id": "r", "created_at": _UTC, "results": {"reference": {"points": []}},
              "artifacts": {"reference": {"id": "m", "sha256": "x"}}, "limitations": []}
    view = {"binding": {"revision": 2, "created_at": _UTC, "approval": {"actor": "王小明", "note": "n"}, "id": "b",
                        "evidence": {"kind": "validation", "id": "r", "role": "reference"}}, "report": report}
    bound = _text(rw.bound_panel(view, p["id"]))
    assert "看這一頁不會重新評分" in bound and "自動監控會依這份報告開待辦" in bound, bound
    for where, text in (("告警列空清單", empty), ("啟用結果", done), ("套用版本頁", bound)):
        assert not [s for s in _OLD if s in text], (where, text)
    manual = open(os.path.join(_ROOT, "docs", "operator_manual.html"), encoding="utf-8").read()
    for old in ("開啟結果會記錄持續告警事件", "依持續告警條件建立", "此流程不新增正式告警", "尚未接入現場持續採集"):
        assert old not in manual, old


def test_tv3b_lowered_cap_notice_shows_record_time_not_raw_iso():
    """V3 WHY（G2 程式審查 minor，主代理修正）：「計算上限被調低而關閉」的橘色提示（Q3 裁決，第④關與版本紀錄都會出現）原本直接
    印出設定的修改時間原始字串「2026-10-10T01:00:00+00:00」，會被看成 01:00（其實是台灣時間 09:00）。紀錄時間一律用畫面寫法。"""
    from frontend import workbench as wb
    rule = {"enabled": False, "reason_code": "iid_slow", "seconds_per_window": 1.5, "max_seconds": 0.5}
    snap = {"values": {"fwer_max_seconds_per_window": 0.5},
            "changes": {"fwer_max_seconds_per_window": {"by": "李", "at": "2026-10-10T01:00:00+00:00", "reason": "測試"}}}
    text = str(wb.fwer_cap_lowered(rule, snap))
    assert "李" in text and "T01:00:00" not in text and "+00:00" not in text, text
