"""畫面流程定稿 L4：版本時間軸與步驟條——WHY 測試（Rule 9）。

WHY：審查（報告 T8「主管看版本」、T5「基準更新→啟用→回退」）指出：監控設定的模型版本 v 與資料管理的工作區版本 r 分在兩處，
沒有排成同一條時間軸，主管要跑兩個地方、自己對時間，才看得出「現在用哪一版、怎麼來的」；檢查→建候選→比較→驗證→啟用／回退
每一步都要回首頁重選產線（T5 重選 4 次）。L4 之後：

- 「模型與版本」分頁把 v 與「工作區版本 rN」依實際時間排成一條（不是照字串排；紀錄時間有 +08:00 也有 UTC），只有目前使用的
  那一列標「← 目前使用」（有工作區使用版本 → 那一筆 r；否則現役 v）；使用版本無法判斷時不標，也不假裝知道；
- 上方步驟條五步，每顆按鈕都帶著這條線過去（不用重選）；第一版**沒有次數欄**；工作區紀錄讀不到時寫讀不到，不寫成「沒有」
  「沒做過」（Rule 12）。

這些測試在下列任一情況回來時必須失敗：時間軸照字串排序、漏了 v 或 r 其中一種、把多列標成目前使用（或在無法判斷時標了）、
用語退回「工作區 rN」；步驟條按鈕沒帶產線、出現次數、讀不到時寫「沒有／沒做過」；步驟條的導覽沒有推歷史或上一頁回不去
（T-U3，在 tests/test_line_page_l2.py）。

設計：docs/handoff/designs/p1/uiflow_design_final.md §2.7、§8.8；uiflow_design_A.md §3.4、§5.3。
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

from dash import no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import workbench as wb
from test_candidate_workspace import case  # noqa: F401（pytest 夾具，ready 依賴它）
from test_replay_workspace import apply, preview, ready  # noqa: F401（pytest 夾具）

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；這裡再確認一次（本檔會 import demo_app、建立產線）
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    out = []
    for c in _walk(node):
        kids = getattr(c, "children", None)
        for k in (kids if isinstance(kids, (list, tuple)) else [kids]):
            if isinstance(k, (str, int, float)):
                out.append(str(k))
    return "\n".join(out)


def _ids(node):
    return [c.id for c in _walk(node) if getattr(c, "id", None) is not None]


# ---------------------------------------------------------------- 假紀錄（形狀照 AssetStore.history 與 ReplayWorkspace.history）

_M = [  # v1：舊紀錄（沒有分開啟用）；v2：存成待啟用、之後啟用；v3：存成待啟用後刪除
    {"id": "A__v1", "version": 1, "created_at": "2026-10-01T09:00:00+08:00", "created_by": "王工程師", "deleted": False},
    {"id": "A__v2", "version": 2, "created_at": "2026-10-08T14:02:00+08:00", "created_by": "王工程師", "deleted": False,
     "pending_activation": False, "activated_at": "2026-10-09T08:30:00+08:00", "activated_by": "王工程師",
     "activation_note": "九月基準較新"},
    {"id": "A__v3", "version": 3, "created_at": "2026-10-08T15:00:00+08:00", "created_by": "林工程師", "deleted": True,
     "pending_activation": True},
]
_AUDIT = [{"action": "delete_model", "model_id": "A__v3", "at": "2026-10-08T16:00:00+08:00", "actor": "林工程師"}]
_APPROVAL = {"actor": "李主任", "note": "換成九月資料", "confirmed": True}
# r0、r1 同一次套用寫入（同一個時間）；紀錄時間是 UTC。r1 的 01:00Z＝台灣 09:00，晚於 v2 啟用的 08:30（台灣）；
# 照字串排會把 r1（"…T01:00"）排在 v2 啟用（"…T08:30"）之前。
_B = [
    {"id": "b2", "revision": 2, "action": "rollback", "rollback_id": "b0", "created_at": "2026-10-09T03:30:00+00:00",
     "approval": {"actor": "李主任", "note": "九月資料有問題"}, "evidence": {"kind": "baseline"}, "title": "首次切換前快照"},
    {"id": "b1", "revision": 1, "action": "activate", "created_at": "2026-10-09T01:00:00+00:00", "approval": _APPROVAL,
     "evidence": {"kind": "validation", "id": "v9", "role": "reference"}, "title": "九月報告"},
    {"id": "b0", "revision": 0, "action": "initial", "created_at": "2026-10-09T01:00:00+00:00", "approval": _APPROVAL,
     "evidence": {"kind": "baseline"}, "title": "首次切換前快照"},
]


def _rows(bindings=_B, **kw):
    args = dict(current_model_id="A__v2", head_binding_id="b2", audit=_AUDIT)
    args.update(kw)
    return wb.version_timeline(_M, bindings, **args)


# ---------------------------------------------------------------- T-U14：時間軸

def test_tu14_versions_and_workspace_versions_in_one_timeline_by_real_time():
    """T-U14 WHY：主管要一眼看出「現在用哪一版、怎麼來的」——v 與工作區版本 rN 依實際時間排成一條（紀錄時間有台灣時間也有
    UTC，照字串排會把 09:00 的套用排到 08:30 的啟用前面），每一列寫做了什麼、誰做的；用語「工作區版本 rN」（定稿 §1.5 #28）。"""
    rows = _rows()
    texts = [r["text"] for r in rows]
    assert texts == [
        "建立 v1（舊紀錄：建立即為現役）",
        "建立 v2（存成待啟用版本）",
        "建立 v3（存成待啟用版本）",
        "v3 已刪除",
        "啟用 v2 為現役",
        "封存原登錄版本的快照，記為工作區版本 r0",
        "套用工作區版本 r1（離線回播・效能未驗證）",
        "回退：改用工作區版本 r0 的內容，記為工作區版本 r2",
    ], texts
    by = {r["text"]: r for r in rows}
    assert by["啟用 v2 為現役"]["who"] == "王工程師" and "九月基準較新" in by["啟用 v2 為現役"]["detail"]
    assert by["套用工作區版本 r1（離線回播・效能未驗證）"]["who"] == "李主任"
    assert "九月報告" in by["套用工作區版本 r1（離線回播・效能未驗證）"]["detail"]
    assert "九月資料有問題" in by["回退：改用工作區版本 r0 的內容，記為工作區版本 r2"]["detail"]
    assert all("工作區 r" not in t for t in texts)  # 用語統一「工作區版本 rN」
    assert by["v3 已刪除"]["when"] == wb.shown_time("2026-10-08T16:00:00+08:00")


def test_tu14_only_the_version_in_use_is_marked():
    """T-U14 WHY：「目前使用」只能有一列——有工作區使用版本時是那一筆 r（首頁用的是它，不是原登錄的現役 v）；沒有時是現役 v
    的啟用那一列（舊紀錄沒有啟用時間，就標它的建立列）；使用版本無法判斷（兩個參數都不給）時一列都不標，不猜。"""
    def marked(rows):
        return [r["text"] for r in rows if r["current"]]
    assert marked(_rows()) == ["回退：改用工作區版本 r0 的內容，記為工作區版本 r2"]
    assert marked(_rows(head_binding_id=None)) == ["啟用 v2 為現役"]
    legacy = wb.version_timeline(_M[:1], [], current_model_id="A__v1", head_binding_id=None)
    assert marked(legacy) == ["建立 v1（舊紀錄：建立即為現役）"]
    assert marked(_rows(head_binding_id=None, current_model_id=None)) == []
    view = _text(wb.version_timeline_view(_rows()))
    assert view.count("← 目前使用") == 1


def test_tu14_unreadable_workspace_records_are_said_not_hidden():
    """T-U14 WHY（Rule 12）：工作區版本紀錄讀不到（bindings=None）時，時間軸仍列出 v，但要寫明「讀不到」，不能讓人以為這條線
    從沒套用過工作區版本。說法要白話（L4 驗證回報：原本照抄例外原文「[Errno 2] No such file or directory: '…'」，現場看不懂）：
    寫「檔案找不到或讀不了」，讀得出是哪個檔案時另列一行路徑（含 raise … from 包起來的原因）；不顯示英文錯誤碼或英文原文。"""
    rows = _rows(bindings=None, head_binding_id=None)
    assert all(r["kind"] == "model" for r in rows)
    missing = r"C:\ws\artifacts\abc123.json"
    gone = FileNotFoundError(2, "No such file or directory", missing)
    wrapped = ValueError("製程登錄無法核對")
    wrapped.__cause__ = gone
    for err in (gone, wrapped):
        text = _text(wb.version_timeline_view(rows, bindings_error=err))
        assert "工作區版本紀錄讀不到" in text and "找不到或讀不了" in text and "不代表沒有" in text, text
        assert missing in text and "Errno" not in text and "No such file" not in text, text
    text = _text(wb.version_timeline_view(rows, bindings_error=json.JSONDecodeError("Expecting value", "{", 0)))
    assert "找不到或讀不了" in text and "Expecting" not in text, text


# ---------------------------------------------------------------- T-U15：步驟條

def _steps(**kw):
    args = dict(models=_M, current_model_id="A__v2", head=None)
    args.update(kw)
    return wb.lifecycle_steps("A", **args)


def test_tu15_every_step_button_carries_this_line_and_there_is_no_count():
    """T-U15 WHY：步驟條要帶著這條線過去（審查 T5 重選 4 次），所以每顆按鈕的 id 都帶 pid；第一版不算次數（定稿 §2.7：
    檢查報告、候選、比較紀錄對到產線的欄位沒查證），畫面上不能出現「已做 N 次」「還沒做」這類說法。"""
    info = _steps()
    assert [s["key"] for s in info["steps"]] == ["check", "candidate", "compare", "validate", "finish"]
    buttons = [b for s in info["steps"] for b in s["buttons"]]
    assert buttons and all(b["id"]["pid"] == "A" and b["id"]["type"] == "ui-step" for b in buttons)
    # 有現役的線：①–④ 各有一顆（⑤ 沒有待啟用、也沒有工作區版本，所以沒有按鈕）
    assert [b["id"]["step"] for b in buttons] == ["check", "candidate", "compare", "validate"]
    text = _text(wb.lifecycle_bar(info))
    for word in ("次", "沒做過", "還沒做"):
        assert word not in text, word
    assert "這條線的模型怎麼更新" in text


def test_tu15_states_read_from_records_and_unreadable_is_not_none():
    """T-U15 WHY（Rule 12）：步驟條只寫從紀錄判斷得出的兩種狀態（有待啟用版本 vN、目前使用工作區版本 rN）。使用版本無法
    判斷時寫「無法判斷」，不寫成「沒有工作區版本」；比現役舊的待啟用版本永遠不能啟用，不能寫成「有待啟用版本」。
    「⑤」的按鈕文字（L4 驗證回報）：vN 依目前設定不能啟用時寫「去啟用 vN」會讓人以為按了就能啟用——文字跟版本表「啟用」欄
    同一個判斷（activatable，由頁面讀版本表的判斷傳進來，不另算規則）：能啟用「去啟用 vN」、不能「看 vN 為什麼還不能啟用」、
    判斷不到時中性的「看待啟用的 vN」。"""
    pending = [*_M, {"id": "A__v4", "version": 4, "created_at": "2026-10-10T09:00:00+08:00", "deleted": False,
                     "pending_activation": True}]
    info = _steps(models=pending, head={"binding_id": "b2", "revision": 2})
    assert info["states"] == ["有待啟用版本 v4", "目前使用工作區版本 r2"]
    finish = info["steps"][-1]
    assert [b["id"]["step"] for b in finish["buttons"]] == ["activate", "rollback"]
    for ok, want in ((True, "去啟用 v4"), (False, "看 v4 為什麼還不能啟用"), (None, "看待啟用的 v4")):
        got = _steps(models=pending, activatable=None if ok is None else {"A__v4": ok})["steps"][-1]["buttons"]
        assert [b["text"] for b in got] == [want], (ok, got)
    old = [*_M, {"id": "A__v0", "version": 0, "deleted": False, "pending_activation": True}]
    assert _steps(models=old)["states"] == []
    text = _text(wb.lifecycle_bar(_steps(head={"unresolved": "兩個位置各有一份"})))
    assert "無法判斷" in text and "沒有工作區" not in text and "沒做過" not in text


def test_tu15_line_without_any_model_goes_to_build_its_first_model():
    """T-U15 WHY（定稿 §2.7、A §3.4）：沒有任何模型的線，「建新模型」直接帶這條線進建模精靈（不另跑一遍挑線）；沒有模型可以
    拿來檢查或比較時不給按鈕，並說明原因，不給一顆按下去才發現沒得選的按鈕。驗證也一樣（L4 驗證回報）：沒有現役模型、也
    沒有工作區使用版本的線，沒有原模型或報告可以驗證——「④」不給「去驗證」，改寫一句原因；「⑤」沒有東西可以啟用或回退時
    也不給按鈕。只有待啟用版本的線：「④」同樣不給（待啟用版本要先啟用），「⑤」給去啟用。"""
    info = wb.lifecycle_steps("N", models=[], current_model_id=None, head=None)
    by = {s["key"]: s for s in info["steps"]}
    assert [b["id"]["step"] for b in by["candidate"]["buttons"]] == ["build"]
    assert not by["check"]["buttons"] and "沒有現役模型" in by["check"]["note"]
    assert not by["compare"]["buttons"]
    assert not by["validate"]["buttons"] and "建好第一個模型後才有東西可以驗證" in by["validate"]["note"]
    assert not by["finish"]["buttons"]
    only_pending = [{"id": "N__v1", "version": 1, "deleted": False, "pending_activation": True}]
    by = {s["key"]: s for s in wb.lifecycle_steps("N", models=only_pending, current_model_id=None, head=None)["steps"]}
    assert not by["validate"]["buttons"] and "待啟用版本要先啟用" in by["validate"]["note"]
    assert [b["id"]["step"] for b in by["finish"]["buttons"]] == ["activate"]


def _click(monkeypatch, step, pid="A"):
    fake = SimpleNamespace(triggered_id={"type": "ui-step", "pid": pid, "step": step}, triggered=[{"value": 1}])
    monkeypatch.setattr(ui, "ctx", fake)
    return ui._open_step([1])


def test_tu15_open_step_goes_to_the_right_place_with_this_line(tmp_path, monkeypatch):
    """T-U15 WHY：每一步按下去就到對應的地方、帶著這條線——檢查：資料管理「用原模型檢查」並預選這條線的現役模型（選項與值
    同一次送出：Dash 4 的下拉選單在選項還沒到時會把值清掉）；建候選與比較：資料管理「建立候選」；驗證與回退：資料管理
    「驗證與使用版本」並選好這條線——產線選項也要同一次送出（驗證回報：只送值時，第一次進資料管理「監控製程」是空的，
    要按上一頁再按一次才帶入；資料管理的產線選項要等畫面切過去才送）；去啟用：留在本頁（往下捲到版本表，不換頁）；
    沒有模型的線：進建模精靈。登錄讀不到時驗證／回退只切換模式，不送一個沒有選項可對的值（步驟說明寫沒帶入時自己選）。"""
    from health_index.deploy.assets import AssetStore
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path / "ws"))
    s = AssetStore(ui._REGISTRY)
    p = s.create_process(display_name="甲線", dataset="synthetic", by="王小明")
    s.record_build(p["id"], path="a__v1.joblib", dataset="synthetic", golden_range=[0, 10], fingerprint_hi=0.9, by="王")
    cur = s.get_process(p["id"])["current_model_id"]
    screen, action, proc_opts, proc, options, value, wiz, wstep = _click(monkeypatch, "check", p["id"])
    assert (screen, action, proc_opts, proc, value, wiz, wstep) == ("data", "check", no_update, no_update, cur,
                                                                     no_update, no_update)
    assert cur in [o["value"] for o in options]
    for step in ("candidate", "compare"):
        assert _click(monkeypatch, step, p["id"])[:6] == ("data", "candidate") + (no_update,) * 4
    n = s.create_process(display_name="乙線", dataset="synthetic", by="王小明")
    for step in ("validate", "rollback"):
        out = _click(monkeypatch, step, p["id"])
        assert (out[0], out[1], out[3]) == ("data", "validate", p["id"])
        assert [o["value"] for o in out[2]] == [p["id"], n["id"]]  # 選項與值同一次送出（含這條線）
        assert {o["value"]: o["label"] for o in out[2]}[p["id"]] == "甲線"
    assert _click(monkeypatch, "activate", p["id"]) == (no_update,) * 8
    out = _click(monkeypatch, "build", n["id"])
    assert out[0] == "wizard" and out[6] == {"mode": "build", "process_id": n["id"], "dataset": "synthetic",
                                              "display_name": "乙線"} and out[7] == 1
    # 登錄讀不到：驗證／回退只切換模式（不送沒有選項可對的值）——所以步驟說明要寫沒帶入時自己選哪裡（否則到了資料管理
    # 「監控製程」是空的，不知道要做什麼）
    validate_note = {s["key"]: s for s in wb.lifecycle_steps(p["id"], models=[], current_model_id=cur,
                                                             head=None)["steps"]}["validate"]["note"]
    assert "沒帶入時請在「監控製程」選這條線" in validate_note
    Path(ui._REGISTRY).write_text("{壞掉", encoding="utf-8")
    assert _click(monkeypatch, "validate", p["id"]) == ("data", "validate") + (no_update,) * 6
    # 重新掛載的按鈕（值 0）不是點擊——即使同一頁另一顆步驟按鈕之前被按過（clicks 裡有 1）：只看觸發的那一顆的值
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id={"type": "ui-step", "pid": "A", "step": "check"},
                                                   triggered=[{"value": 0}]))
    assert ui._open_step([0, 1]) == (no_update,) * 8


def test_tu15_ui_validation_also_sends_line_options_with_the_value(tmp_path, monkeypatch):
    """WHY（L4 驗證回報，同一個根因）：產線頁「檢查與回退版本」等 ui-validation 按鈕原本只送「監控製程」的值；資料管理的
    產線選項要等畫面切過去才送，Dash 4 的下拉選單在選項還沒到時把值清掉——第一次進去「監控製程」是空的。改為選項與值
    同一次送出；登錄讀不到時只切換模式。"""
    from frontend import replay_workspace as rw
    from health_index.deploy.assets import AssetStore

    class _App:
        def __init__(self):
            self.fns = {}

        def callback(self, *args, **kwargs):
            def deco(fn):
                self.fns[fn.__name__] = fn
                return fn
            return deco

        def clientside_callback(self, *args, **kwargs):
            return None

    models = tmp_path / "models"
    models.mkdir()
    reg = str(models / "registry.json")
    p = AssetStore(reg).create_process(display_name="甲線", dataset="synthetic", by="王小明")
    app = _App()
    rw.register(app, data_dir=str(tmp_path / "ws"), registry_path=reg, models_dir=str(models))
    monkeypatch.setattr(rw, "ctx", SimpleNamespace(triggered_id={"type": "ui-validation", "pid": p["id"]},
                                                   triggered=[{"value": 1}]))
    screen, action, options, value = app.fns["navigate"]([1])
    assert (screen, action, value) == ("data", "validate", p["id"])
    assert options == [{"label": "甲線", "value": p["id"]}]
    Path(reg).write_text("{壞掉", encoding="utf-8")
    assert app.fns["navigate"]([1]) == ("data", "validate", no_update, no_update)


def test_tu15_history_tab_shows_bar_and_timeline_and_no_back_to_settings_button(tmp_path, monkeypatch):
    """T-U15／T-U14 WHY：「模型與版本」分頁就是原版本頁加上步驟條與時間軸（定稿 §2.7）；原本的「← 監控設定」在分頁列與
    瀏覽器上一頁出現後只會把人帶離這條線（L2 過渡期，本批拿掉）。工作區紀錄讀不到時，頁面照樣出來並寫讀不到（白話，不照抄
    「[Errno 2] …」）。使用版本無法判斷時（Rule 12）：時間軸一列都不標「← 目前使用」（標原登錄 v 等於假裝知道首頁用哪一版），
    並寫明「無法判斷，所以時間軸不標」。已移除的線：只剩時間軸與還原入口，不放步驟條（移除的線不能檢查、建模或啟用）。"""
    from health_index.deploy.assets import AssetStore
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path / "ws"))
    s = AssetStore(ui._REGISTRY)
    p = s.create_process(display_name="甲線", dataset="synthetic", by="王小明")
    s.record_build(p["id"], path="a__v1.joblib", dataset="synthetic", golden_range=[0, 10], fingerprint_hi=0.9, by="王")
    body = ui._history_body(p["id"], 0)
    text = _text(body)
    assert "這條線的模型怎麼更新" in text and "版本時間軸" in text
    assert "建立 v1（舊紀錄：建立即為現役）" in text and text.count("← 目前使用") == 1
    assert {"type": "ui-step", "pid": p["id"], "step": "check"} in _ids(body)

    real_bindings, real_head = ui._workspace_bindings, ui._workspace_head
    missing = str(tmp_path / "ws" / "artifacts" / "abc123.json")

    def broken(_pid):
        raise FileNotFoundError(2, "No such file or directory", missing)
    monkeypatch.setattr(ui, "_workspace_bindings", broken)
    text = _text(ui._history_body(p["id"], 0))
    assert "工作區版本紀錄讀不到" in text and "找不到或讀不了" in text and missing in text
    assert "Errno" not in text and "No such file" not in text
    monkeypatch.setattr(ui, "_workspace_bindings", real_bindings)

    monkeypatch.setattr(ui, "_workspace_head", lambda _ctx: {"unresolved": "這條線在 2 個位置各有一份使用版本紀錄"})
    text = _text(ui._history_body(p["id"], 0))
    assert "使用版本無法判斷" in text and "建立 v1（舊紀錄：建立即為現役）" in text
    assert "← 目前使用" not in text and "目前使用的工作區版本無法判斷，所以時間軸不標「目前使用」" in text
    monkeypatch.setattr(ui, "_workspace_head", real_head)

    s.soft_delete_process(p["id"], by="王小明")
    removed = ui._history_body(p["id"], 0)
    text = _text(removed)
    assert "這條線的模型怎麼更新" not in text and not [i for i in _ids(removed) if isinstance(i, dict)
                                                   and i.get("type") == "ui-step"]
    assert "版本時間軸" in text and {"type": "restore-proc", "pid": p["id"]} in _ids(removed)
    layout = json.dumps(ui.app.layout.to_plotly_json(), default=str, ensure_ascii=False)
    assert "btn-hist-home" not in layout and "← 監控設定" not in layout



def test_tu14_real_workspace_records_apply_then_rollback(ready, monkeypatch):
    """T-U14 WHY（接真紀錄，不只假資料）：資料管理真的套用一次再回退之後，「模型與版本」分頁的時間軸要列出 r0（封存原登錄
    版本）、r1（套用，執行人與理由取自確認時填的）、r2（回退到 r0），只有 r2 標「目前使用」——首頁用的是它，原登錄的 v1
    不能也被標成目前使用。欄位名稱（revision、action、rollback_id、approval）若與封存紀錄對不上，這條會紅。"""
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / "registry.json", models_dir=root)
    first = apply(w, preview(w, r, root), root)
    r0 = w.binding(first["previous_id"])
    plan = w.prepare_change(root / "registry.json", root, rollback_id=r0["id"])
    w.commit_change(plan["id"], root / "registry.json", root,
                    dict(actor="李主任", note="回到原本的模型", confirmed=True, ack_time_regression=True))
    reg = json.loads((root / "registry.json").read_text(encoding="utf-8"))
    for m in reg["models"]:  # fixture 是最小登錄：補上 AssetStore 正常會寫的欄位（不動身分欄位）
        m.setdefault("created_at", "2026-09-01T00:00:00+08:00")
        m.setdefault("deleted", False)
    reg.setdefault("audit", [])
    (root / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
    for k, v in (("_MODELS_DIR", root), ("_REGISTRY", root / "registry.json"), ("_INCIDENTS", root / "incidents.json"),
                 ("_DATA_DIR", w.root)):
        monkeypatch.setattr(ui, k, str(v))
    pid = reg["processes"][0]["id"]
    text = _text(ui._history_body(pid, 0))
    lines = [ln for ln in text.splitlines() if "工作區版本 r" in ln and ("記為" in ln or "套用" in ln)]
    assert lines == ["封存原登錄版本的快照，記為工作區版本 r0", "套用工作區版本 r1（離線回播・效能未驗證）",
                     "回退：改用工作區版本 r0 的內容，記為工作區版本 r2"], lines
    assert text.count("← 目前使用") == 1
    after = text.split("回退：改用工作區版本 r0 的內容，記為工作區版本 r2", 1)[1]
    assert after.lstrip().startswith("← 目前使用") and "李主任" in after and "回到原本的模型" in after
    assert "目前使用工作區版本 r2" in text
