"""畫面流程定稿 G1 全站共用元件（§1.1–§1.4、§8.2 T-N／T-K／T-D／T-S）WHY 測試（Rule 9）。

WHY 總述：
- 目前使用者（使用者裁決 Q1）：頁首填一次、各處自動帶入；只記在這個分頁；閒置 30 分鐘連同帶入的欄位一起清除。
  控制室是共用電腦，帶入規則一旦寫錯，稽核就會記成上一班的人（冒名）；刻意改成別人的名字也不能被蓋掉。
- 計算中：只有使用者按下的短計算鎖整頁；長計算（小波法 6 分鐘、抓 API 歷史資料範圍越長越久）與一開程式就跑的計算只鎖自己的
  工具——整頁鎖 6 分鐘會讓值班看不到告警。
- 危險動作：以「會執行寫入的按鈕 id」定義，紅色、最後按鈕寫明以誰的名義；只換頁的按鈕不能紅（紅色會失去警示作用）。
- 做完一步自動捲到結果：結果在畫面外時才捲，本來看得到不亂捲；行為只能在瀏覽器驗證（W 之前 NOT VERIFIED）。
"""
import inspect
import json
import os
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from dash import no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import fleet
from frontend import workbench as wb

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；這個檔案會 import demo_app、建立產線，再確認一次不是專案的 data/
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, "data"))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, "data"))

_AT = "2026-10-10T09:00:00+08:00"


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _by_type(node, kind):
    return [c for c in _walk(node) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == kind]


def _by_id(node, cid):
    return [c for c in _walk(node) if getattr(c, "id", None) == cid]


def _callbacks():
    return {c["callback"].__name__: c for c in ui.app.callback_map.values() if c.get("callback")}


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


def _trigger(monkeypatch, target, value=1, states=None):
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=target, triggered=[{"value": value}],
                                                   states_list=states or []))


# ---------------------------------------------------------------- §1.2 目前使用者

def test_tn1_one_current_user_field_remembered_only_in_this_tab():
    """T-N1 WHY：姓名只記在這個瀏覽器分頁（session）——換班關掉分頁就清空；不能是 local（下一班打開還在）。"""
    found = _by_id(ui.app.layout, "current-user")
    assert len(found) == 1
    field = found[0]
    assert field.persistence is True and field.persistence_type == "session"
    assert wb.CURRENT_USER == ("current-user", "value")  # 姓名來源集中一處（11 月改接 Windows AD 時只換這裡）
    assert "不是登入" in str(ui.app.layout)
    # 舊的「啟用人存在這台瀏覽器（local）」退場：不能讓下一班沿用
    assert not _by_id(ui.app.layout, "activate-actor-last")


def test_tn2_prefill_rule_never_overwrites_a_deliberately_changed_name():
    """T-N2 WHY：空欄與「還是上一位」的欄位換成目前使用者（含清空）；被刻意改成別人的欄位不動——帶入不能蓋掉人為修改，
    換班也不能留著上一位。"""
    assert wb.prefill_value("王小明", None, "") == "王小明"
    assert wb.prefill_value("王小明", None, None) == "王小明"
    assert wb.prefill_value("李大華", "王小明", "王小明") == "李大華"     # 換班：上一位換成新的
    assert wb.prefill_value("", "王小明", "王小明") == ""                # 閒置清空：帶入的一起清
    assert wb.prefill_value("李大華", "王小明", "陳主任") == "陳主任"     # 刻意改過：不動
    assert wb.prefill_value("", "王小明", "陳主任") == "陳主任"


def _scan_layout_actor_ids():
    static, pattern = set(), set()
    for c in _walk(ui.app.layout):
        cid = getattr(c, "id", None)
        if isinstance(cid, str) and (cid.endswith("-actor") or cid.endswith("-by")):
            static.add(cid)
        elif isinstance(cid, dict) and str(cid.get("type", "")).endswith("actor"):
            pattern.add(cid["type"])
    return static, pattern


def _policy_state(tmp_path):
    from health_index.deploy import policy
    return policy.read(str(tmp_path))


def _policy_lines():
    return {"options": [{"label": "甲線", "value": "a"}], "focus": None, "n_default": 1, "focus_info": None,
            "overview": {"in_use": [], "stale": [{"id": "old", "display_name": "舊線", "created_at": _AT,
                                                  "values": {"stop_gap_minutes": {"value": 120}}, "why": "已刪除"}],
                         "ambiguous": []}}


def _source_info(bound, data_dir, *, api=False, backlog=3):
    defaults = {"title": "九月資料", "machine": "L1", "start_after": "2026-09-30T23:59:00+08:00", "mapping": {}}
    if not bound:
        if api:
            defaults["api"] = {"title": "A 線 API", "latest": 2, "url": "https://x.invalid/api", "env": []}
        return {"process_id": "P1", "status": {"bound": False}, "defaults": defaults, "model": None, "monitor": None,
                "data_dir": str(data_dir)}
    spec = {"id": "s1", "kind": "api" if api else "file", "title": "A 線匯出檔", "revision": 2,  # 最新第 2 版
            "connection": {"folder": "f", "pattern": "*.csv", "url": "https://x.invalid/api"}}
    st = {"bound": True, "spec": spec, "stream": {"watermark": None, "rows": 10},
          "binding": {"spec": {"id": "s1", "title": "A 線匯出檔", "revision": 1}, "machine": "L1", "stream_id": "st1",
                      "revision": 1}, "runs": []}
    return {"process_id": "P1", "status": st, "defaults": defaults, "model": None, "data_dir": str(data_dir),
            "monitor": {"backlog_windows": backlog, "scoring": {"state": "scored", "text": "x"}, "mode": "stream"}}


def _dynamic_views(tmp_path, actor):
    """所有會產生姓名欄的動態畫面（帶入目前使用者 actor）。"""
    from frontend import data_sources as ds
    m = {"id": "m1", "version": 4, "pending_activation": True, "acceptance": {}}
    p = dict(id="A", display_name="1號反應器", dataset="synthetic", area=None, deleted=False)
    removed = dict(id="R", display_name="舊線", dataset="synthetic", area=None, deleted=True)
    return {
        "activation": wb.activation_panel(m, criteria={"min_windows": 0, "alarm_count": 2}, actor=actor),
        "policy": wb.policy_panel(_policy_state(tmp_path), lines=_policy_lines(), actor=actor),
        "source_unbound": ds.source_card(_source_info(False, tmp_path), where="fleet", actor=actor),
        "source_api_unbound": ds.source_card(_source_info(False, tmp_path, api=True), where="fleet", actor=actor),
        "source_bound": ds.source_card(_source_info(True, tmp_path), where="fleet", actor=actor),
        "source_api_bound": ds.source_card(_source_info(True, tmp_path, api=True), where="fleet", actor=actor),
        "settings": wb.settings_list([(p, {"version": 1}), (removed, None)], actor=actor, open_counts={"A": 2}),
        "restore": ui._restore_box("R", actor),
        # 期望值改變（A7）：使用者 10/14 16:26 加「退回上一個啟用過的版本」，會刪除現役、改變監看用的模型，屬 UI-G1 §1.3
        # 危險動作（沒有其他關卡 → 兩步紅框）；姓名欄要帶入目前使用者、理由欄不帶入
        "rollback": wb.rollback_panel({"pid": "A", "from": {"id": "A__v2", "version": 2},
                                       "to": {"id": "A__v1", "version": 1, "n_params": 3, "window": 30,
                                              "unverified": False},
                                       "live": False,
                                       "gate": "用目前的判斷規則看，v1 可以啟用；退回不重新檢查這一點（恢復的是先前核可過的狀態）。",
                                       "newer_pending": []}, actor=actor),
        # 期望值改變（A8 b1）：產線頁「不檢查卡值的例外」的新增與解除會讓一支儀表卡住時不被發現，要留下是誰做的——姓名欄
        # （新增與解除共用）要帶入目前使用者，理由欄（新增、每一筆的解除）不帶入
        "exempt": fleet.exempt_section({"pid": "A", "columns": ["TI101", "PI201"], "error": None, "records": [
            {"id": "if-1", "column": "PI201", "declared_by": "王小明", "declared_at": _AT, "reason": "閥門全開",
             "resolved_at": None}]}, actor=actor),
    }


def test_tn3_prefill_outputs_cover_every_name_field_and_never_reason_or_values(tmp_path):
    """T-N3 WHY：以 id 規則（靜態 id 結尾 -actor／-by、pattern type 結尾 actor）掃版面與動態產生的畫面——用 placeholder
    找會漏掉 cw-actor、dm-actor、rv-v-actor、rv-actor；理由、說明、門檻值一律不帶入（帶入就等於替人填了理由）。"""
    static, pattern = _scan_layout_actor_ids()
    for view in _dynamic_views(tmp_path, "王小明").values():
        for c in _walk(view):
            cid = getattr(c, "id", None)
            if isinstance(cid, dict) and str(cid.get("type", "")).endswith("actor"):
                pattern.add(cid["type"])
    cb = _callbacks()["_prefill_actors"]
    outs = cb["output"] if isinstance(cb["output"], list) else [cb["output"]]
    out_static, out_pattern = set(), set()
    for o in outs:
        cid, prop = o.component_id, o.component_property
        if isinstance(cid, dict):
            out_pattern.add(cid["type"])
            assert prop == "value", o
        elif cid != "current-user-prev":
            out_static.add(cid)
            assert prop == "value", o
    assert {"cw-actor", "dm-actor", "rv-v-actor", "rv-actor", "wiz-api-by", "dm-api-by"} <= static
    assert out_static == static, (out_static ^ static)
    assert out_pattern == pattern, (out_pattern ^ pattern)
    assert not [o for o in out_static | out_pattern if re.search(r"-(reason|note|value|confirm|at|ack)$", o)]
    assert {"current-user", "value"} == {cb["inputs"][0]["id"], cb["inputs"][0]["property"]}


def test_tn4_dynamic_forms_are_born_with_the_current_user(tmp_path):
    """T-N4 WHY：動態產生的表單（啟用區、判斷規則、資料來源、危險確認框）最容易漏帶——產生時就要填好目前使用者。"""
    views = _dynamic_views(tmp_path, "王小明")
    for kind, view in (("activate-actor", views["activation"]), ("policy-actor", views["policy"]),
                       ("policy-line-actor", views["policy"]), ("src-actor", views["source_unbound"]),
                       ("src-actor", views["source_bound"]), ("src-rebase-actor", views["source_bound"]),
                       ("del-proc-actor", views["settings"]), ("restore-proc-actor", views["restore"]),
                       ("rollback-actor", views["rollback"]),  # 期望值改變（A7）：退回紅框的姓名欄
                       ("exempt-actor", views["exempt"])):  # 期望值改變（A8 b1）：例外表單的姓名欄
        fields = _by_type(view, kind)
        assert fields and all(f.value == "王小明" for f in fields), kind
    # 理由欄不帶入
    for kind, view in (("policy-reason", views["policy"]), ("src-reason", views["source_bound"]),
                       ("del-proc-reason", views["settings"]), ("activate-note", views["activation"]),
                       ("rollback-reason", views["rollback"]),  # 期望值改變（A7）：退回的理由不帶入
                       ("exempt-reason", views["exempt"]),  # 期望值改變（A8 b1）：例外的理由（新增、解除）不帶入
                       ("exempt-resolve-reason", views["exempt"])):
        assert all(not getattr(f, "value", None) for f in _by_type(view, kind)), kind


class _FakeApp:
    """取出 register() 內的閉包（指到本測試的暫存路徑）；同 test_storage_ui 的做法。"""

    def __init__(self):
        self.fns = {}

    def callback(self, *args, **kwargs):
        def deco(fn):
            self.fns[fn.__name__] = fn
            return fn
        return deco

    def clientside_callback(self, *args, **kwargs):
        return None


def _actor_values(view, kind):
    fields = _by_type(view, kind)
    assert fields, kind
    return {f.value for f in fields}


def test_tn4b_callbacks_that_draw_dynamic_forms_read_the_current_user():
    """T-N4 WHY：產生動態表單的 callback 要拿得到目前使用者（State current-user），否則產生時無從帶入。"""
    cbs = _callbacks()
    for name in ("_wizard_activation", "_history_body", "_policy_panel", "_settings_metrics", "_wizard_source",
                 "_fleet_detail"):
        states = {(s["id"], s["property"]) for s in cbs[name]["state"]}
        assert wb.CURRENT_USER in states, name


def test_tn4c_callbacks_that_draw_dynamic_forms_put_the_current_user_into_the_form(tmp_path, monkeypatch):
    """T-N4 WHY（驗證者變異：只查 State 的測試在 callback 讀了目前使用者卻丟掉時仍會綠）：直接呼叫產生動態表單的
    callback，畫出來的姓名欄必須是傳入的目前使用者——判斷規則區、移除產線紅框、精靈第⑤關與產線明細的資料來源卡、
    已移除產線的還原框。漏帶任何一處，那一處的稽核就得靠人自己再填一次（或留著空白／上一位的名字）。"""
    reg = _env(monkeypatch, tmp_path)
    from health_index.deploy.assets import AssetStore
    from frontend import data_sources as ds, fleet
    store = AssetStore(reg)
    p = store.create_process(display_name="甲線", dataset="synthetic", at=_AT)
    # 判斷規則設定區：全系統修改人與各線修改人
    panel, _version = ui._policy_panel("settings", 0, None, None, 0, "王小明")
    assert _actor_values(panel, "policy-actor") == {"王小明"}
    assert _actor_values(panel, "policy-line-actor") == {"王小明"}
    # 監控設定的產線清單：移除產線紅框
    assert _actor_values(ui._settings_metrics("settings", 0, "", None, None, "王小明"), "del-proc-actor") == {"王小明"}
    # 精靈第⑤關資料來源卡
    monkeypatch.setattr(ds, "card_data", lambda *a, **k: _source_info(False, tmp_path))
    card = ui._wizard_source({"process_id": p["id"]}, 0, None, "王小明")
    assert _actor_values(card, "src-actor") == {"王小明"}
    # 產線明細（fleet 閉包；資料來源卡）
    monkeypatch.setattr(fleet, "_source_info", lambda *a, **k: _source_info(False, tmp_path))
    app = _FakeApp()
    fleet.register(app, registry_path=reg, models_dir=ui._MODELS_DIR, incidents_path=ui._INCIDENTS,
                   workspace_dir=ui._DATA_DIR)
    detail = app.fns["_fleet_detail"](p["id"], 0, 0, "fleet", 0, None, "王小明")
    assert _actor_values(detail, "src-actor") == {"王小明"}
    # 已移除產線的歷史頁：還原框
    store.soft_delete_process(p["id"], reason="測試", by="李大華", at=_AT)
    assert _actor_values(ui._history_body(p["id"], 0, 0, "王小明"), "restore-proc-actor") == {"王小明"}


def test_tn5_wizard_creates_and_builds_in_the_current_users_name(tmp_path, monkeypatch):
    """T-N5 WHY：精靈新增產線並建模原本不記名（紀錄寫「未具名」），稽核追不到是誰建的線與模型。"""
    reg = _env(monkeypatch, tmp_path)
    seen = {}
    real_create = ui.demo.create_process

    def create(*a, **k):
        seen["create_by"] = k.get("by")
        return real_create(*a, **k)

    def build(*a, **k):
        seen["build_by"] = k.get("by")
        raise ValueError("測試停在建模")
    monkeypatch.setattr(ui.demo, "create_process", create)
    monkeypatch.setattr(ui.demo, "build_model_for_process", build)
    out = ui._build(1, {"mode": "new"}, "記名線", "synthetic", {"range": [0, 600]}, [0, 600], 60, [], [],
                    current_user="王小明")
    assert seen == {"create_by": "王小明", "build_by": "王小明"}, (seen, out[1])
    from health_index.deploy.assets import AssetStore
    # 期望值改變（畫面流程定稿 G3 §4.2「建模失敗不留空殼」）：這條測試讓建模停在例外，這一下新建的產線會被收回，
    # out[4]（wiz-created）不再帶 process_id；改從登錄（含已移除）找這條線。記名的意圖不變：建立與收回兩筆稽核
    # 都必須記在目前使用者名下。
    gone = AssetStore(reg).list_processes(include_deleted=True)
    assert len(gone) == 1 and gone[0]["deleted"] and not (out[4] or {}).get("process_id")
    audit = AssetStore(reg).history(gone[0]["id"])["audit"]
    assert audit[0]["actor"] == "王小明"
    assert [a["actor"] for a in audit if a["action"] == "delete_process"] == ["王小明"]
    # 沒填仍可建（待啟用版本不是上線動作），紀錄「未具名」並小字提醒
    seen.clear()
    out2 = ui._build(1, {"mode": "new"}, "未記名線", "synthetic", {"range": [0, 600]}, [0, 600], 60, [], [],
                     current_user="")
    assert seen["create_by"] == "未具名" and seen["build_by"] == "未具名"
    assert "未具名" in str(out2[1])
    # 只登記產線（_np_create）同樣記名
    np = ui._np_create(1, "只登記線", "synthetic", "", current_user="李大華")
    assert "只登記線" in str(np[0])
    assert AssetStore(reg).history(np[3])["audit"][0]["actor"] == "李大華"


def test_tn6_remove_and_restore_never_read_a_name_from_another_page():
    """T-N6 WHY：移除與還原原本讀「告警待辦」頁的姓名欄（看不到的欄位）——會記錯人。"""
    cbs = _callbacks()
    for name in ("_del_proc", "_restore_proc"):
        ids = {str(s["id"]) for s in cbs[name]["state"]}
        assert "event-actor" not in ids, name
    assert {"del-proc-actor", "del-proc-reason"} <= {json.loads(s["id"])["type"] if s["id"].startswith("{") else s["id"]
                                                      for s in cbs["_del_proc"]["state"]}


def test_tn6b_restore_records_the_name_typed_next_to_the_restore_button(tmp_path, monkeypatch):
    """T-N6 WHY（驗證者變異：只查 State 的測試在還原一律記「未具名」、不看自己的姓名欄時仍會綠）：還原產線的稽核要記
    還原鈕旁那一欄的名字；沒填才記「未具名」。"""
    reg = _env(monkeypatch, tmp_path)
    from health_index.deploy.assets import AssetStore
    store = AssetStore(reg)
    p = store.create_process(display_name="甲線", dataset="synthetic", at=_AT)
    store.soft_delete_process(p["id"], reason="測試", by="王小明", at=_AT)
    t = {"type": "restore-proc", "pid": p["id"]}
    _trigger(monkeypatch, t, 1, [[{"id": {"type": "restore-proc-actor", "pid": p["id"]}, "value": "李大華"}]])
    assert ui._restore_proc([1], ["李大華"]) is not no_update
    audit = store.history(p["id"])["audit"]
    assert audit[-1]["action"] == "restore_process" and audit[-1]["actor"] == "李大華", audit[-1]
    assert not store.get_process(p["id"])["deleted"]


def test_tn7a_audit_records_the_name_on_the_form_not_the_header(tmp_path, monkeypatch):
    """T-N7 (a) WHY：稽核記的是送出時看得到的那一欄；頁首是王小明、欄位被改成李大華 → 記李大華。"""
    reg = _env(monkeypatch, tmp_path)
    from health_index.deploy.assets import AssetStore
    p = AssetStore(reg).create_process(display_name="甲線", dataset="synthetic", at=_AT)
    t = {"type": "del-proc", "pid": p["id"]}
    states = [[{"id": {"type": "del-proc-actor", "pid": p["id"]}, "value": "李大華"}],
              [{"id": {"type": "del-proc-reason", "pid": p["id"]}, "value": ""}]]
    _trigger(monkeypatch, t, 1, states)
    ui._del_proc([1], ["李大華"], [""])
    audit = AssetStore(reg).history(p["id"])["audit"]
    assert audit[-1]["action"] == "delete_process" and audit[-1]["actor"] == "李大華"


def test_tn7b_idle_clear_empties_every_prefilled_field_and_locks_danger_buttons():
    """T-N7 (b) WHY：閒置後不能沿用上一班——清空目前使用者時，帶入的欄位一起變空，危險動作的最終鈕停用並寫「請先填姓名」。"""
    cb = _callbacks()["_prefill_actors"]
    n_static = len(wb.PREFILL_STATIC)
    statics = ["王小明"] * n_static
    patterns = [["王小明", "王小明"] for _ in wb.PREFILL_PATTERN]
    out = ui._prefill_actors("", "王小明", *statics, *patterns)
    assert out[-1] == ""  # 上一位＝空
    assert all(v == "" for v in out[:n_static])
    assert all(v == ["", ""] for v in out[n_static:-1])
    assert cb  # 已註冊
    label = wb.danger_label("", "移除「甲線」")
    assert label.startswith("請先填姓名") and "移除「甲線」" in label
    btn = wb.danger_button("移除「甲線」", {"type": "del-proc", "pid": "A"}, "")
    assert btn.disabled is True and btn.children.startswith("請先填姓名")
    # 閒置清空是瀏覽器端的計時（每分鐘 tick 檢查最後一次點擊／按鍵）；條件寫在 clientside 程式碼（行為 W 前 NOT VERIFIED）
    js = ui._IDLE_JS
    assert str(wb.USER_IDLE_MINUTES * 60000) in js or "USER_IDLE_MS" in js
    assert "keydown" in js and "click" in js and f"已閒置 {wb.USER_IDLE_MINUTES} 分鐘" in js


def test_tn8_wizard_reset_keeps_the_current_user_but_clears_the_rest():
    """T-N8 WHY（工程紅隊 must 8）：既有清空 callback 會把帶入的名字抹掉；T27 的意圖（不沿用上一條線的門檻與理由、
    核對不能預勾）仍成立——清空時修改人／核對人＝目前使用者，其餘照舊清空。"""
    assert ui._reset_wiz_confirm({"mode": "new"}, "tep_tp", "auto", [0, 1], None, 60, current_user="王小明") == \
        ([], "王小明", "")
    assert ui._reset_wiz_stopgap({"mode": "new"}, current_user="王小明") == (None, "王小明", "")
    assert ui._reset_wiz_stopgap({"mode": "new"}) == (None, "", "")
    cbs = _callbacks()
    for name in ("_reset_wiz_confirm", "_reset_wiz_stopgap"):
        assert wb.CURRENT_USER in {(s["id"], s["property"]) for s in cbs[name]["state"]}, name


def _output_parts(c):
    return [p.split("@")[0] for p in c["output"].strip(".").split("...")]


def test_tn9_prefill_runs_when_the_page_loads_or_is_refreshed():
    """T-N2／T-N7 WHY（行為驗證者在瀏覽器重現）：按 F5 重新整理後，頁首靠 persistence 留著名字，但各姓名欄是空的；
    帶入 callback 一定要在載入時跑一次，否則 (1) 欄位不會帶入，(2) 「上一位」沒記到，之後換人或閒置清空時，被別的
    callback 填了上一位名字的欄位（例如精靈的核對人）會被當成「刻意改過」而留著上一班的名字（冒名）。

    Dash 的規則：某 callback 的 Input 是另一個「載入時也會跑」的 callback 的輸出，而那個 callback 載入時回 no_update，
    下游的載入呼叫就被略過。所以除了帶入 callback 本身，任何輸出到目前使用者欄位的 callback 都不得在載入時跑。"""
    target = ".".join(wb.CURRENT_USER)
    writers = [c for c in ui.app._callback_list if target in _output_parts(c)]
    assert writers, "閒置清空的 clientside callback 應輸出到目前使用者欄位"
    for c in writers:
        assert c.get("prevent_initial_call") is True, c["output"]
    prefill = [c for c in ui.app._callback_list
               if any(i["id"] == wb.CURRENT_USER[0] and i["property"] == wb.CURRENT_USER[1] for i in c["inputs"])
               and "current-user-prev.data" in _output_parts(c)]
    assert len(prefill) == 1 and not prefill[0].get("prevent_initial_call")  # 帶入 callback 載入時要跑
    # 重新整理後的順序：載入時帶入（上一位＝None）→ 精靈清空 callback 填了核對人 → 換人 → 閒置清空
    n = len(wb.PREFILL_STATIC)
    confirm = wb.PREFILL_STATIC.index("wiz-confirm-actor")
    empty_patterns = [[] for _ in wb.PREFILL_PATTERN]
    out = ui._prefill_actors("陳大華", None, *([None] * n), *empty_patterns)
    assert out[:n] == ("陳大華",) * n and out[-1] == "陳大華"
    filled = list(out[:n])
    filled[confirm] = ui._reset_wiz_confirm({"mode": "new"}, "tep_tp", "auto", [0, 1], None, 60,
                                            current_user="陳大華")[1]
    out2 = ui._prefill_actors("林小美", out[-1], *filled, *empty_patterns)
    assert out2[confirm] == "林小美" and out2[:n] == ("林小美",) * n
    out3 = ui._prefill_actors("", out2[-1], *out2[:n], *empty_patterns)
    assert out3[:n] == ("",) * n


def _run_idle_js(steps, last_active_min_ago):
    """用 node 依序執行閒置清空的 clientside 函式：steps＝[(觸發的 prop_id, 目前使用者)]；回傳每一步的輸出。"""
    node = shutil.which("node")
    if node is None:
        pytest.skip("找不到 node，無法執行 clientside 程式碼（改在 W 瀏覽器驗證）")
    script = ("globalThis.window = {dash_clientside: {no_update: null, callback_context: {triggered: []}}};\n"
              "globalThis.document = {addEventListener: () => {}};\n"
              f"const f = ({ui._IDLE_JS});\n"
              f"window._pgIdleWatch = true; window._pgLastActive = Date.now() - {last_active_min_ago} * 60000;\n"
              f"const steps = {json.dumps(steps, ensure_ascii=False)}; const outs = [];\n"
              "for (const [prop, user] of steps) {\n"
              "  window.dash_clientside.callback_context.triggered = [{prop_id: prop, value: user}];\n"
              "  outs.push(f(1, user));\n"
              "}\n"
              "console.log(JSON.stringify(outs));\n")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_tn7c_idle_clear_counts_from_the_last_activity_including_typing_a_name():
    """T-N7 WHY：閒置 30 分鐘才清空（不能提早清掉正在值班的人）；重新填名字本身就是操作——若只靠點擊／按鍵監聽，用貼上
    或瀏覽器自動填入改名字時沒有按鍵事件，下一次每分鐘檢查就會把剛填的名字當成閒置清掉（瀏覽器實測重現）。"""
    target = ".".join(wb.CURRENT_USER)
    # 閒置 31 分鐘、有名字 → 下一次 tick 清空並說明
    [out] = _run_idle_js([["tick.n_intervals", "王小明"]], 31)
    assert out == ["", f"已閒置 {wb.USER_IDLE_MINUTES} 分鐘，請重新填寫目前使用者。"]
    # 只閒置 29 分鐘 → 不動
    assert _run_idle_js([["tick.n_intervals", "王小明"]], 29) == [[None, None]]
    # 閒置清空後重新填名字（沒有點擊／按鍵事件）→ 下一次 tick 不得再清
    outs = _run_idle_js([[target, "李大華"], ["tick.n_intervals", "李大華"]], 45)
    assert outs[0] == [None, ""]  # 填了名字：收起提示
    assert outs[1] == [None, None], outs


# ---------------------------------------------------------------- §1.1 計算中與鎖定

_OWNERS = {"auto_golden": "_auto_golden", "upload": "receive", "parse": "parse_file", "save_snapshot": "save_snapshot",
           "source_bind": "_source_action", "bw_convert": "_bw_convert", "segview": "_segview_run",
           "api_test": "test", "api_pull": "save", "wiz_api_pull": "_wiz_api_pull", "dataset_preview": "_on_dataset",
           "line_evidence": "_line_evidence",  # L3：產線頁告警列「看這個參數的趨勢」（使用者按的短計算，整頁鎖）
           # 13a UI-G4b WHY：檢查報告選一個時段算參數排行是使用者按的新計算，要有自己的鎖、鎖在對的 callback
           "report_window": "show_window",
           # D2 加了三個計算中的鎖，要鎖在對的 callback 上（T-K1 原本的 WHY）
           "folder_scan": "scan_folder", "folder_save": "save_folder_snapshot", "folder_compare": "compare_overlaps"}


def _busy_owners():
    owners = {}
    for c in ui.app._callback_list:
        running = (c.get("running") or {}).get("running") or {}
        for key in running:
            if key.startswith("ui-busy-"):
                op = key[len("ui-busy-"):].rsplit(".", 1)[0]
                owners.setdefault(op, []).append(c)
    return owners


def test_tk1_every_long_computation_owns_its_own_lock():
    """T-K1 WHY：短的不能解鎖長的；小波法原本沒鎖、可以重複送出三份。每個 op 恰好一個擁有者，彙總 Input＝BUSY_OPERATIONS。"""
    owners = _busy_owners()
    assert set(owners) == set(wb.BUSY_OPERATIONS)
    assert all(len(v) == 1 for v in owners.values()), {k: len(v) for k, v in owners.items() if len(v) != 1}
    assert len(set(wb.BUSY_OPERATIONS)) == len(wb.BUSY_OPERATIONS)
    for op, fn in _OWNERS.items():  # 鎖在對的 callback 上（不是隨便某個 callback 帶了這個 op）
        [c] = owners[op]
        assert ui.app.callback_map[c["output"]]["callback"].__name__ == fn, (op, fn)
    aggregate = next(c for c in ui.app._callback_list if "pg-controls.className" in c["output"])
    assert {i["id"] for i in aggregate["inputs"]} == {f"ui-busy-{op}" for op in wb.BUSY_OPERATIONS}


def test_tk2_busy_labels_say_what_is_computing_and_never_invent_times():
    """T-K2 WHY：提示要說得出在算什麼；沒實測的不寫「通常約幾秒」（Rule 12）；有寫的要附出處註解。"""
    assert set(wb.BUSY_LABELS) == set(wb.BUSY_OPERATIONS)
    full = inspect.getsource(wb)
    block = full[full.index("BUSY_LABELS = {"):]
    src = block[:block.index("\n}\n")].splitlines()
    for op, (name, typical, page_lock) in wb.BUSY_LABELS.items():
        assert isinstance(name, str) and name and isinstance(page_lock, bool), op
        if typical is not None:
            line = next(s for s in src if re.match(rf"\s*['\"]{op}['\"]\s*:", s))
            assert "出處" in line, (op, line)
    aggregate = next(c for c in ui.app._callback_list if "pg-controls.className" in c["output"])
    assert aggregate.get("clientside_function")  # 彙總在瀏覽器端（每秒更新秒數不能來回伺服器）
    assert json.dumps(wb.BUSY_LABELS, ensure_ascii=False) in ui._BUSY_JS  # 注入的是同一份 BUSY_LABELS


def test_tk2b_api_waiting_text_matches_how_the_request_is_actually_made():
    """T-K2 WHY（驗證者查出處：「最久約 2 分鐘」是「立即檢查」的最壞情況，被抄到 API 試抓與抓歷史資料）：等待提示
    不能編數字（Rule 12）。試抓只發一次請求、不重試、逾時 10 秒（ingest.test_spec）——寫 2 分鐘是誇大約 12 倍；
    抓歷史資料每 24 小時發一次請求、逾時與重試照設定——範圍越長越久，寫「最久 2 分鐘」會讓人以為卡住而重按。"""
    from health_index.deploy import ingest
    assert inspect.signature(ingest.SourceCatalog.test_spec).parameters["timeout_s"].default == 10
    assert ingest.API_SPAN_NS == 24 * 3600 * 10**9
    test_text = wb.BUSY_LABELS["api_test"][1] or ""
    assert "10 秒" in test_text and "不重試" in test_text, test_text
    for op in ("api_pull", "wiz_api_pull"):
        typical = wb.BUSY_LABELS[op][1]
        assert typical is None or ("24 小時" in typical and "分鐘" not in typical), (op, typical)
    for op, (_name, typical, _lock) in wb.BUSY_LABELS.items():
        if op != "monitor_check":
            assert "2 分鐘" not in (typical or ""), op


def test_tk3_automatic_refresh_never_locks_the_page():
    """T-K3 WHY：每分鐘的自動刷新若整頁鎖 10–18 秒，值班就無法操作。"""
    cbs = _callbacks()
    for name in ("_fleet_detail", "_fleet_metrics", "_home_metrics", "_fleet_tick"):
        if name not in cbs:
            continue  # _fleet_tick 是 L1 才新增
        running = (cbs[name].get("running") or {}).get("running") or {}
        assert not [k for k in running if "ui-busy-" in k], name
    for c in ui.app._callback_list:
        if "fleet-detail.children" in c["output"] or "home-metrics.children" in c["output"]:
            assert not [k for k in ((c.get("running") or {}).get("running") or {}) if "ui-busy-" in k]


def _run_busy_js(flags):
    """用 node 執行彙總 clientside 函式（只有 node 可用時）：回傳 (輸出, pg-controls.inert)。"""
    node = shutil.which("node")
    if node is None:
        pytest.skip("找不到 node，無法執行 clientside 程式碼（改在 W 瀏覽器驗證）")
    script = ("globalThis.window = {dash_clientside: {no_update: null}};\n"
              "const controls = {inert: 'unset'}; const msg = {textContent: ''};\n"
              "globalThis.document = {getElementById: id => id === 'pg-controls' ? controls : (id === 'ui-busy-message' ? msg : null)};\n"
              "globalThis.setInterval = () => 1; globalThis.clearInterval = () => {};\n"
              f"const f = ({ui._BUSY_JS});\n"
              f"const out = f(...{json.dumps(flags)});\n"
              "console.log(JSON.stringify({out, inert: controls.inert}));\n")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_tk4_long_and_startup_computations_only_lock_their_own_tool():
    """T-K4 WHY：6 分鐘的小波法、範圍越長越久的 API 抓取、一開程式就跑的資料預覽，整頁鎖會讓整個分頁看不到告警（程式一開就鎖住）；
    只停用自己的工具，頂端仍寫在算什麼、已等幾秒。短計算（建模）照舊整頁鎖。
    A4b（規格 specs/A4b.md §6、§11 D9）：用原模型檢查（data_check）檢查點 1 實測 114～216 秒（2～4 分鐘），照 G1 §1.1
    長計算列與使用者選擇 #3「超過 1 分鐘的計算不鎖整頁（只停用那個工具）」加進 long_ops——期望值跟著已定的規則走，
    不是放寬；其餘斷言照舊。
    D2（W1b）：期望值跟著已定的規則走（使用者選擇 #3）：資料夾的列出檔案到上限約 45～47 秒、合併保存約 2.5 分鐘（W1b §2.6，
    開發機），現場約慢 2～3 倍；比對重疊每個檔讀一次原始表，57 個檔時十幾秒；只停用匯入那一區。其餘斷言照舊。"""
    long_ops = ("segview", "api_test", "api_pull", "wiz_api_pull", "dataset_preview", "data_check",
                "folder_scan", "folder_save", "folder_compare")
    for op in long_ops:
        assert wb.BUSY_LABELS[op][2] is False, op
    assert all(v[2] for op, v in wb.BUSY_LABELS.items() if op not in long_ops)
    ops = list(wb.BUSY_OPERATIONS)
    for op in long_ops:
        r = _run_busy_js([o == op for o in ops])
        assert r["out"][0] == "pg-controls" and r["inert"] is False, op
        assert wb.BUSY_LABELS[op][0] in r["out"][1] and "已等" in r["out"][1] and "其他頁" in r["out"][1], r["out"][1]
        assert not any(r["out"][2:]), op  # 組合控制項也不停用
    r = _run_busy_js([o in ("build", "segview") for o in ops])
    assert r["out"][0] == "pg-controls busy" and r["inert"] is True and all(r["out"][2:])
    assert wb.BUSY_LABELS["build"][0] in r["out"][1]  # 整頁鎖住時，提示寫鎖住的那一個
    r = _run_busy_js([False] * len(ops))
    assert r["out"][:2] == ["pg-controls", ""] and r["inert"] is False
    # 小波法：送出鈕、資料源、方法與參數欄一起停用（結果才不會和畫面上的設定對不上）
    [seg] = _busy_owners()["segview"]
    off = set(seg["running"]["running"])
    assert {"btn-segview-run.disabled", "seg-dataset.disabled", "segview-form.className"} <= off
    [prev] = _busy_owners()["dataset_preview"]
    assert "dataset.disabled" not in prev["running"]["running"]  # 不碰 _wiz_bind 鎖定資料源的停用狀態


# ---------------------------------------------------------------- §1.3 危險動作

# 期望值改變（A7）：使用者 10/14 16:26 加「退回上一個啟用過的版本」（rollback-model），會刪除現役、改變監看用的模型，
# 屬 UI-G1 §1.3 危險動作（沒有其他關卡 → 兩步紅框）
_DANGER_TYPES = ("del-proc", "activate-model", "policy-line-reset", "policy-line-clear", "src-rebase", "rollback-model")


def _danger_details(view, kind):
    """kind 最終鈕所在的危險框（html.Details，預設收起）。"""
    hits = []
    for d in _walk(view):
        if type(d).__name__ == "Details" and "pg-danger" in (getattr(d, "className", "") or ""):
            if _by_type(d, kind):
                hits.append(d)
    return hits


def test_td1_two_step_danger_actions_hide_the_final_button_and_name_the_actor(tmp_path):
    """T-D1 WHY：第一下不能直接執行（先展開紅框看後果）；按下前必然看到是以誰的名義、對哪個對象。"""
    views = _dynamic_views(tmp_path, "王小明")
    cases = (("del-proc", views["settings"], "1號反應器"), ("policy-line-clear", views["policy"], "舊線"),
             ("policy-line-reset", views["policy"], "這條線"), ("src-rebase", views["source_bound"], "重新開始收"),
             ("src-bind", views["source_bound"], "改綁"), ("src-bind", views["source_api_bound"], "最新版本"),
             ("src-bind", views["source_unbound"], "綁定資料來源"), ("src-bind", views["source_api_unbound"], "綁定資料來源"),
             # 期望值改變（A7）：「退回上一個啟用過的版本」刪除現役、改變監看用的模型 → 兩步紅框、寫明以誰的名義退回哪一版
             ("rollback-model", views["rollback"], "退回 v1"))
    for kind, view, target in cases:
        boxes = _danger_details(view, kind)
        assert boxes, kind
        for box in boxes:
            assert not getattr(box, "open", False), kind
            [final] = _by_type(box, kind)
            assert "danger" in final.className, kind
            assert "以 王小明 的名義" in final.children and target in final.children, (kind, final.children)
    del_box = _danger_details(views["settings"], "del-proc")[0]
    text = str(del_box)
    assert "未結的 2 件待辦會被關閉" in text and "產線移除" in text and "不會自動重開" in text
    assert "還沒評到的 3 段" in str(_danger_details(views["source_bound"], "src-rebase")[0])
    # TF-3 (a)：第一次綁定的紅框寫明三個後果（只顯示新資料、看不到歷史；還沒評過的不補評；不能解除）
    for view in (views["source_unbound"], views["source_api_unbound"]):
        text = str(_danger_details(view, "src-bind")[0])
        assert "只顯示收進來的新資料" in text and "不會補評" in text and "不能解除" in text
        # 第一次綁定的按鈕也是危險動作：src-bind-label 的 danger 若退回「只有已綁定才算」，填姓名後的 clientside
        # callback 會直接 no_update，紅色按鈕一直停用、根本綁不了（TF-3 程式審查變異 X4 存活，補這一句）
        labels = _by_type(view, "src-bind-label")
        assert labels and all(lb.data.get("danger") is True for lb in labels)


def test_td2_red_only_on_buttons_that_write_never_on_navigation(tmp_path):
    """T-D2 WHY：會執行寫入的不能漏紅；只換頁的塗紅會讓紅色失去警示作用（以按鈕 id 定義，不以文字掃描）。"""
    views = _dynamic_views(tmp_path, "王小明")
    seen = set()
    for view in views.values():
        for c in _walk(view):
            cid = getattr(c, "id", None)
            kind = cid.get("type") if isinstance(cid, dict) else cid
            cls = getattr(c, "className", "") or ""
            if kind in _DANGER_TYPES and type(c).__name__ == "Button":
                assert "danger" in cls, kind
                seen.add(kind)
            if kind in ("ui-validation", "ui-step", "ui-history", "ui-events", "line-tab", "hist-cta", "build-cta"):
                assert "danger" not in cls, kind
    assert seen == set(_DANGER_TYPES)
    # 期望值改變（TF-3 (a)）：第一次綁定也是紅色——綁了不能解除、產線頁看不到綁定前那份資料的歷史、還沒評過的不補評
    # （原寫「沒綁時不紅：綁新來源不會讓任何資料不再評」只看了資料流，沒看到歷史那一半）
    for view in ("source_bound", "source_unbound", "source_api_unbound"):
        assert all("danger" in b.className for b in _by_type(views[view], "src-bind")), view
    [commit] = _by_id(ui.app.layout, "rv-commit")
    assert "danger" in commit.className


def test_td3_remove_requires_a_name_but_not_a_reason(tmp_path, monkeypatch):
    """T-D3 WHY：移除會關掉未結待辦，不能無名；理由選填（不新增必填要求）。"""
    reg = _env(monkeypatch, tmp_path)
    from health_index.deploy.assets import AssetStore
    store = AssetStore(reg)
    p = store.create_process(display_name="甲線", dataset="synthetic", at=_AT)
    t = {"type": "del-proc", "pid": p["id"]}
    states = [[{"id": {"type": "del-proc-actor", "pid": p["id"]}, "value": ""}],
              [{"id": {"type": "del-proc-reason", "pid": p["id"]}, "value": ""}]]
    _trigger(monkeypatch, t, 1, states)
    refresh, feedback = ui._del_proc([1], [""], [""])
    assert refresh is no_update and "姓名" in str(feedback) and not store.get_process(p["id"])["deleted"]
    states[0][0]["value"] = "王小明"
    _trigger(monkeypatch, t, 1, states)
    refresh, _fb = ui._del_proc([1], ["王小明"], [""])
    assert refresh is not no_update and store.get_process(p["id"])["deleted"]
    assert store.history(p["id"])["audit"][-1]["actor"] == "王小明"


def test_td4_commit_and_activate_buttons_are_red_and_say_what_and_who():
    """T-D4 WHY：同一顆鍵容易把回退當套用——文字跟著預覽寫「回退到 rN／套用 rN」與姓名，兩者都紅；啟用已有姓名、理由、
    勾選關卡，不再包一層紅框，但按鈕紅色並寫版本與姓名。"""
    from frontend import replay_workspace as rw
    plan = {"id": "x", "selection": {}, "time_regression": False, "action": "rollback", "target_revision": 0}
    disabled, label, cls = rw.commit_button(plan, ["yes"], "王小明", "回到舊版", [])
    assert disabled is False and label == "以 王小明 的名義回退到 r0" and "danger" in cls
    plan2 = {**plan, "action": "activate", "target_revision": 2}
    disabled, label, cls = rw.commit_button(plan2, ["yes"], "王小明", "換資料", [])
    assert label == "以 王小明 的名義套用 r2" and "danger" in cls
    disabled, label, _ = rw.commit_button(plan2, ["yes"], "", "換資料", [])
    assert disabled is True and label.startswith("請先填姓名")
    disabled, label, cls = rw.commit_button(None, [], "王小明", "", [])
    assert disabled is True and "danger" in cls
    m = {"id": "m1", "version": 4, "pending_activation": True, "acceptance": {}}
    from unittest import mock
    from health_index.deploy import activation as act
    with mock.patch.object(act, "describe", lambda acc, crit: {"allowed": True, "unverified": False, "blockers": [],
                                                              "data_limited_note": None}):
        panel = wb.activation_panel(m, criteria={"min_windows": 0, "alarm_count": 2}, actor="王小明")
        [btn] = _by_type(panel, "activate-model")
        assert "danger" in btn.className and btn.children == "以 王小明 的名義把 v4 設為現役" and btn.disabled is False
        assert not _danger_details(panel, "activate-model")  # 不包兩步紅框
        empty = wb.activation_panel(m, criteria={"min_windows": 0, "alarm_count": 2}, actor="")
        [btn2] = _by_type(empty, "activate-model")
        assert btn2.disabled is True and btn2.children.startswith("請先填姓名")


def test_td4b_activation_button_gate_follows_name_and_acknowledgement():
    """T-D4 WHY：啟用鈕在「可以啟用」時，名字空白或（效能未驗證時）沒勾我了解 → 停用；不能啟用的維持停用（不由這裡打開）。"""
    meta_ok = {"allowed": True, "unverified": False}
    meta_unv = {"allowed": True, "unverified": True}
    assert ui._ack_gate([], "王小明", meta_ok) is False
    assert ui._ack_gate([], "", meta_ok) is True
    assert ui._ack_gate([], "王小明", meta_unv) is True and ui._ack_gate(["yes"], "王小明", meta_unv) is False
    assert ui._ack_gate(["yes"], "王小明", {"allowed": False}) is no_update


def test_td5_live_name_on_final_buttons_is_wired_for_every_danger_button():
    """§1.3 WHY：按鈕上的名字跟著姓名欄即時更新（只改文字）；漏接一種，按鈕就會寫著舊名字。"""
    parts = [p.split("@")[0] for c in ui.app._callback_list if c.get("clientside_function")
             for p in c["output"].strip(".").split("...")]
    for kind in ("del-proc", "activate-model", "policy-line-reset", "policy-line-clear", "src-rebase", "src-bind"):
        assert any(f'"type":"{kind}"' in p and p.endswith(".children") for p in parts), kind
    assert "請先填姓名" in ui._DANGER_LABEL_JS and "的名義" in ui._DANGER_LABEL_JS


def test_td6_global_default_save_says_how_many_lines_it_affects(tmp_path):
    """§1.3 末 WHY：改全系統停機門檻會影響所有沒另設的線——按鈕上方要寫影響幾條線、幾條不受影響；不是危險動作，不塗紅。"""
    lines = {**_policy_lines(), "n_default": 3,
             "overview": {**_policy_lines()["overview"], "in_use": [{"id": "b", "display_name": "乙線", "values": {
                 "stop_gap_minutes": {"value": 60, "updated_by": "王", "updated_at": _AT, "reason": "x"}}}]}}
    panel = wb.policy_panel(_policy_state(tmp_path), lines=lines, actor="王小明")
    assert "儲存全系統預設會影響 3 條線（另有 1 條線用自己的設定，不受影響）" in str(panel)
    assert all("danger" not in (b.className or "") for b in _by_type(panel, "policy-save"))


# ---------------------------------------------------------------- §1.4 做完一步自動捲到結果

def test_ts1_every_result_area_registers_autoscroll_and_exists():
    """T-S1 WHY：漏註冊就不會捲（按了以為沒反應，結果其實在畫面外）。"""
    layout_ids = {getattr(c, "id", None) for c in _walk(ui.app.layout)}
    for target in ("build-result", "fwer-preview-result", "golden-readout", "dm-upload-message", "dm-parse-message",
                   "dm-save-message", "dm-eval-message", "rv-report-body", "rv-preview", "rv-commit-message",
                   "wizard-activate-feedback", "history-activate-feedback", "segview-status", "np-status",
                   "window-detail", "event-evidence", "line-evidence",  # line-evidence：L3 產線頁的參數面板（§1.4 名單）
                   "dm-window-body",  # 13a UI-G4b WHY：選時段後的排行結果在報告下方、常在畫面外，要捲過去
                   # 期望值改變（A8 b1）WHY：例外表單在「儀表問題紀錄」那一節最下面，回饋區在產線頁上方、離按鈕約一千多
                   # 像素；沒填理由按「標記」或「解除」時面板不變，不捲過去就完全看不到「沒有標記／請填寫理由」
                   "fleet-exempt-feedback"):
        assert target in wb.AUTOSCROLL_TARGETS, target
    for target in wb.AUTOSCROLL_TARGETS:
        assert target in layout_ids, target
        regs = [c for c in ui.app._callback_list
                if any(i["id"] == target and i["property"] == "children" for i in c["inputs"])
                and any(i["id"] == "pg-controls" and i["property"] == "className" for i in c["inputs"])]
        assert len(regs) == 1, target


def test_ts2_autoscroll_only_when_visible_unlocked_and_out_of_view():
    """T-S2 WHY：結果本來看得到還亂捲比不捲更糟；三個條件（畫面可見、不在鎖定中、頂端不在視窗內）寫在程式碼裡。
    實際行為只能在瀏覽器驗證（W 走查之前 NOT VERIFIED）。"""
    js = wb.autoscroll_js("build-result")
    assert "getClientRects" in js            # 所屬畫面可見
    assert "'pg-controls'" in js             # 不在整頁鎖定中
    assert "innerHeight" in js               # 頂端不在視窗內
    assert "scrollIntoView" in js and "preventScroll" in js
