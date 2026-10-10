"""畫面流程定稿 G3：首頁排序（§4.1）、建模失敗不留空殼產線（§4.2）WHY 測試（Rule 9；§8.4 T-H1–H3、T-E1–E10）。

WHY 總述：
- 排序：報告實測有 3 件未結待辦的綠燈線排在第 18 列（舊排序只看燈號、其餘照名稱），值班要一路捲下去才看得到；
  同是紅燈，「沒人接」的要比「已有人在處理」的先看。首頁、產線卡（之後的「下一條需要確認」）若各排各的，
  會讓人以為是兩份資料，所以三處共用 ``workbench.line_priority``。待辦數讀不到時不能當成 0 藏到後面。
- 空殼：精靈新增產線時先建線再建模；建模沒完成（驗收跑不起來、模型檔已存在、建模拋錯、寫本線停機門檻失敗）就會
  在首頁留下一條「待建模」的空殼線，值班會以為有線待處理，重試又會再多一條。只能收回「這一下剛建、一個版本都
  沒有」的線（軟刪除、留稽核），既有產線重建失敗絕不能動。
"""
import ast
import json
import os
import re

import pytest

from frontend import demo_app as ui
from frontend import fleet
from frontend import workbench as wb
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；這個檔案會 import demo_app、建立產線，再確認一次不是專案的 data/
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, "data"))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, "data"))

_AT = "2026-10-11T09:00:00+08:00"


# ================================================================ 首頁排序（§4.1）

def _asset(name, status="healthy", *, n=0, n_open=0, sev=None, health=0.9, pending=False):
    return {"process_id": name, "display_name": name, "dataset": "synthetic", "area": None, "status": status,
            "health": health, "alarm": status == "alarm", "version": 1 if status in ("alarm", "healthy") else None,
            "bundle_path": None, "current_model_id": None, "pending": pending,
            "active_incidents": n, "active_open": n_open, "active_severity": sev}


# 名稱刻意取成「照名稱排會是錯的順序」（z 開頭的應排前面），測試才分得出排序真的用了待辦與健康度。
_EXPECTED = [
    _asset("z紅燈1件待認領", "alarm", n=1, n_open=1, sev="warning", health=0.40),
    _asset("y紅燈2件都處理中", "alarm", n=2, n_open=0, sev="critical", health=0.10),
    _asset("x紅燈沒有待辦", "alarm", health=0.05),
    _asset("w過期有1件待認領", "stale", n=1, n_open=1, sev="info", health=None),
    _asset("v無法判斷", "data_unavailable", health=None),
    _asset("u待確認單次超標", "healthy", pending=True, health=0.70),
    _asset("t綠燈3件高", "healthy", n=3, n_open=1, sev="critical", health=0.80),
    _asset("s綠燈1件提示", "healthy", n=1, n_open=1, sev="info", health=0.60),
    _asset("r待建模", "placeholder", health=None),
    _asset("q綠燈沒有待辦低分", "healthy", health=0.50),
    _asset("p綠燈沒有待辦高分", "healthy", health=0.95),
]


def _row_names(table):
    """首頁表格每一列的產線名稱（依畫面順序）。"""
    body = next(n for n in _walk(table) if getattr(n, "_type", None) == "Tbody")
    names = []
    for row in body.children:
        strong = next(n for n in _walk(row) if getattr(n, "_type", None) == "Strong")
        names.append(strong.children)
    return names


def _walk(node):
    from dash.development.base_component import Component
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _overview(assets):
    return {"assets": list(assets), "plant_status": "alarm", "n_monitored": 0, "n_alarm": 0, "n_placeholder": 0,
            "stop_gap_minutes": 30, "n_line_stop_gap": 0}


def test_t_h1_home_order_follows_the_priority_rules():
    """T-H1 WHY：先看需要確認 → 無法判斷 → 待確認 → 有未結待辦的綠燈 → 待建模 → 其餘；同組內沒人接的先看（紅燈 2 件都
    處理中要排在紅燈 1 件待認領之後），再看嚴重度、件數、健康度低的、名稱。打亂輸入後首頁的列順序必須完全等於期望。"""
    names = [a["display_name"] for a in _EXPECTED]
    shuffled = list(reversed(_EXPECTED))
    assert [a["display_name"] for a in sorted(shuffled, key=wb.line_priority)] == names
    assert _row_names(wb.overview(_overview(shuffled), summary=False)) == names


def test_t_h1b_tie_breaks_are_severity_count_health_then_name():
    """T-H1 補充 WHY：同組、同樣有人沒接時，嚴重度高的先看；同嚴重度件數多的先看；都一樣才看健康度（沒有分數的排在
    有分數之後），最後才是名稱——不能退回只照名稱排。"""
    a = [_asset("a綠燈1件中", n=1, n_open=1, sev="warning"), _asset("b綠燈1件高", n=1, n_open=1, sev="critical"),
         _asset("c綠燈2件中", n=2, n_open=1, sev="warning"), _asset("d綠燈沒分數", n=2, n_open=1, sev="warning", health=None),
         _asset("e綠燈2件中低分", n=2, n_open=1, sev="warning", health=0.3)]
    got = [x["display_name"] for x in sorted(a, key=wb.line_priority)]
    assert got == ["b綠燈1件高", "e綠燈2件中低分", "c綠燈2件中", "d綠燈沒分數", "a綠燈1件中"]


def test_t_h1c_home_explains_the_order_and_why_each_row_is_there():
    """T-H1 補充 WHY：排序規則要寫在畫面上（不然值班看不懂為什麼綠燈排在待建模前）；每列寫出最高嚴重度與幾件沒人接，
    看得出它為什麼排在前面。"""
    text = str(wb.overview(_overview(_EXPECTED), summary=False))
    assert "排序：需要確認 → 無法判斷 → 待確認 → 有未結待辦 → 待建模 → 其餘" in text
    assert "同類先看沒人接的，再看嚴重度與件數" in text
    assert "異常優先顯示" not in text
    assert "最高嚴重度：高" in text and "1 件沒人接" in text


def _incidents(path):
    st = IncidentStore(path)
    a1 = st.open_incident(product="a-line", window=[0, 60], health=0.1, confidence=0.9, top_cause="p1",
                          severity="critical", kind="process", detected_at=_AT, opened_at=_AT)
    a2 = st.open_incident(product="a-line", window=[0, 60], health=0.5, confidence=0.9, top_cause="p2",
                          severity="warning", kind="quality", detected_at=_AT, opened_at=_AT)
    st.ack(a2.id, by="王小明", at=_AT)
    b1 = st.open_incident(product="b-line", window=[0, 60], health=0.1, confidence=0.9, top_cause="p1",
                          severity="critical", kind="process", detected_at=_AT, opened_at=_AT)
    st.close(b1.id, note="已處置", by="王小明", at=_AT)
    st.open_incident(product="b-line", window=[0, 60], health=0.7, confidence=0.9, top_cause="p3",
                     severity="info", kind="quality", detected_at=_AT, opened_at=_AT)
    return a1


def test_t_h2_overview_gives_open_counts_and_worst_open_severity(tmp_path):
    """T-H2 WHY：排序依據要來自資料層（首頁、產線卡、下一條共用）。只算未結（待認領＋處理中）：已關案的「高」不能讓
    這條線排到前面；待認領件數只算沒人接的。"""
    reg, inc = str(tmp_path / "registry.json"), str(tmp_path / "incidents.json")
    store = AssetStore(reg)
    for name in ("a line", "b line", "c line"):
        store.create_process(display_name=name, dataset="synthetic", at=_AT)
    _incidents(inc)
    ov = demo.assets_overview(reg, str(tmp_path), incidents_path=inc)
    by = {a["process_id"]: a for a in ov["assets"]}
    assert (by["a-line"]["active_incidents"], by["a-line"]["active_open"], by["a-line"]["active_severity"]) == \
        (2, 1, "critical")
    assert (by["b-line"]["active_incidents"], by["b-line"]["active_open"], by["b-line"]["active_severity"]) == \
        (1, 1, "info")
    assert (by["c-line"]["active_incidents"], by["c-line"]["active_open"], by["c-line"]["active_severity"]) == \
        (0, 0, None)


def test_t_h2b_unreadable_incidents_are_unknown_not_zero(tmp_path):
    """T-H2 WHY：事件檔讀不到時，件數、待認領、嚴重度都是「不知道」（None），不能當成 0 把可能有待辦的線藏到後面：
    排在所屬組最前，列上寫「待辦數讀不到」。"""
    reg, inc, ws = str(tmp_path / "registry.json"), str(tmp_path / "incidents.json"), tmp_path / "ws"
    ws.mkdir()
    AssetStore(reg).create_process(display_name="a line", dataset="synthetic", at=_AT)
    with open(inc, "w", encoding="utf-8") as f:
        f.write("{壞掉")
    ov = demo.assets_overview(reg, str(tmp_path), incidents_path=inc, workspace_dir=str(ws))
    a = ov["assets"][0]
    assert a["active_incidents"] is None and a["active_open"] is None and a["active_severity"] is None
    unknown = _asset("z綠燈待辦數讀不到", n=None, n_open=None, sev=None)
    others = [_asset("a綠燈3件高", n=3, n_open=3, sev="critical", health=0.1), _asset("b待建模", "placeholder", health=None)]
    assert sorted(others + [unknown], key=wb.line_priority)[0] is unknown
    red_unknown = _asset("z紅燈待辦數讀不到", "alarm", n=None, n_open=None)
    red = _asset("a紅燈1件待認領", "alarm", n=1, n_open=1, sev="critical", health=0.1)
    assert sorted([red, red_unknown], key=wb.line_priority)[0] is red_unknown
    assert "待辦數讀不到" in str(wb.overview(_overview([unknown]), summary=False))


def test_t_h3_line_cards_use_the_same_order_as_home():
    """T-H3 WHY：產線卡與首頁順序不同，會讓人以為是兩份資料；兩處必須同一個排序鍵。"""
    shuffled = list(reversed(_EXPECTED))
    cards = fleet.line_cards(_overview(shuffled))
    card_names = [c.children[0].children for c in cards[1].children]
    assert card_names == [a["display_name"] for a in _EXPECTED]
    assert card_names == _row_names(wb.overview(_overview(shuffled), summary=False))


# ================================================================ 建模失敗不留空殼（§4.2）

def _wizard_env(monkeypatch, tmp_path):
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir()
    data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    return str(models / "registry.json"), data


def _new(created=None, *extra, user="王小明"):
    """精靈第①關「新增產線」按「建立模型」（current_user 用關鍵字帶入）。"""
    args = (1, {"mode": "new"}, "反應器甲線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], created, *extra)
    return ui._build(*args, current_user=user)


def _assert_no_shell(reg, out):
    store = AssetStore(reg)
    assert store.list_processes() == [], "建模沒完成，首頁不能留下空殼產線"
    gone = store.list_processes(include_deleted=True)
    assert gone and all(p["deleted"] for p in gone), "收回是軟刪除（留紀錄），不是永久刪除"
    # wiz-created 不能再帶著已收回的產線（下一次按會建新的，不沿用已刪除的那條）
    assert not (out[4] or {}).get("process_id")
    assert ui._created_process(out[4]) is None
    text = str(out[1])
    assert "這次沒有留下產線" in text and "重試會用新的內部代號（畫面名稱不變）" in text
    return gone


def _fail_with(monkeypatch, result=None, exc=None):
    def fake(*a, **k):
        if exc is not None:
            raise exc
        return result
    monkeypatch.setattr(demo, "build_model_for_process", fake)


def test_t_e1_acceptance_unavailable_leaves_no_line(tmp_path, monkeypatch):
    """T-E1 WHY（S4）：驗收跑不起來時不存檔；原本線已建好、沒有版本，首頁多一條「待建模」。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, {"saved": False, "acceptance": {"available": False, "error": "資料不足"},
                             "block_reason": "acceptance_unavailable",
                             "block_message": {"reason": "驗收跑不起來（模擬）。", "remedy": "請選更長的正常基準段。"}})
    out = _new()
    gone = _assert_no_shell(reg, out)
    assert "驗收跑不起來（模擬）" in str(out[1])
    removed = str(ui._settings_metrics("settings", 0, "", None))
    assert gone[0]["display_name"] in removed and "建模沒有完成，系統收回" in removed


def test_t_e2_artifact_exists_leaves_no_line(tmp_path, monkeypatch):
    """T-E2 WHY（S5）：模型檔已存在（不覆寫）時同樣沒有版本，不能留下空殼。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, {"saved": False, "acceptance": {"available": False}, "block_reason": "artifact_exists",
                             "message": "模型檔已存在（模擬），不覆寫。"})
    out = _new()
    _assert_no_shell(reg, out)
    assert "模型檔已存在（模擬）" in str(out[1])


def test_t_e3_build_exception_leaves_no_line(tmp_path, monkeypatch):
    """T-E3 WHY（S6）：建模拋例外時原本只回失敗訊息，空殼線留在首頁。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))
    out = _new()
    _assert_no_shell(reg, out)
    assert "模擬建模失敗" in str(out[1])


def _conflict_policy(ws):
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試：調到不大於取樣間隔")


def test_t_e4_line_policy_write_failure_leaves_no_line_and_no_dead_end(tmp_path, monkeypatch):
    """T-E4 WHY（S3）：寫這條線的停機門檻失敗時，原文叫人「再從製程清單按建立監控基準」——那條線已收回，照做是死路。
    改成：這次沒有留下產線，修正後再按一次建立模型。"""
    reg, ws = _wizard_env(monkeypatch, tmp_path)
    _conflict_policy(ws)

    def boom(*a, **k):
        raise ValueError("模擬寫入失敗")
    monkeypatch.setattr(demo, "set_line_policy", boom)
    out = _new(None, 5, "李工程師", "每分鐘一筆")
    _assert_no_shell(reg, out)
    text = str(out[1])
    assert "模擬寫入失敗" in text and "再從製程清單" not in text
    assert "請修正上面的問題後再按一次「建立模型」" in text


def test_t_e5_written_line_policy_is_cleared_with_the_line(tmp_path, monkeypatch):
    """T-E5 WHY：收回產線卻留下這條線的停機門檻，等於換個地方留空殼（判斷規則多一筆「沒有產線在使用的設定」）。
    收回與清除兩筆稽核都記目前使用者，看得出是誰的操作。"""
    reg, ws = _wizard_env(monkeypatch, tmp_path)
    _conflict_policy(ws)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))
    out = _new(None, 5, "李工程師", "每分鐘一筆", user="陳值班")
    gone = _assert_no_shell(reg, out)
    pid = gone[0]["id"]
    state = policy.read(ws)
    assert pid not in (state.get("lines") or {}), "收回的線不得留下本線設定"
    written, cleared = state["audit"][-2], state["audit"][-1]
    assert written["line"]["id"] == pid and written["new"] == 5 and written["by"] == "李工程師"
    assert cleared["line"]["id"] == pid and cleared["new"] is None and cleared["by"] == "陳值班"
    assert "建模沒有完成" in cleared["reason"]
    delete = next(a for a in AssetStore(reg).audit_log(pid) if a["action"] == "delete_process")
    assert delete["actor"] == "陳值班"
    text = str(out[1])
    assert "已寫入「反應器甲線」的停機門檻 5 分鐘" in text and "一併清除" in text
    assert "設定已生效" not in text  # 已清除，不能再說「已生效」
    assert policy.read(ws)["values"]["stop_gap_minutes"]["value"] == 1  # 全系統預設不動


def test_t_e6_existing_line_rebuild_failure_keeps_the_line(tmp_path, monkeypatch):
    """T-E6 WHY（S10、S8）：只能收回這一下自己建的。既有產線（含「只登記名稱、稍後建模」的線）重建失敗，線本來就在，
    絕不能被收回。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    p = AssetStore(reg).create_process(display_name="只登記的線", dataset="synthetic", at=_AT)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))
    wp = {"mode": "build", "process_id": p["id"], "dataset": "synthetic", "display_name": "只登記的線"}
    out = ui._build(1, wp, "", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None, current_user="王小明")
    assert [x["id"] for x in AssetStore(reg).list_processes()] == [p["id"]]
    assert "這次沒有留下產線" not in str(out[1])


def test_t_e7_discard_refuses_lines_with_models_or_another_identity(tmp_path):
    """T-E7 WHY（防呆）：絕不能收回有模型紀錄（含已刪除版本）的線，也不能收回同代號、不同建立時間的另一條線；
    拒絕時登錄檔一個位元都不變。"""
    reg, ws = str(tmp_path / "registry.json"), tmp_path / "ws"
    ws.mkdir()
    store = AssetStore(reg)
    p = store.create_process(display_name="有模型", dataset="synthetic", at=_AT)
    m = store.record_build(p["id"], path="a.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9,
                           activate=False)
    store.soft_delete_model(m["id"], by="t", at=_AT)
    q = store.create_process(display_name="空線", dataset="synthetic", at=_AT)
    before = open(reg, "rb").read()
    with pytest.raises(ValueError, match="模型"):
        demo.discard_new_process(reg, ws, p["id"], created_at=p["created_at"], by="王小明", at=_AT)
    with pytest.raises(ValueError, match="建立時間"):
        demo.discard_new_process(reg, ws, q["id"], created_at="2020-01-01T00:00:00+08:00", by="王小明", at=_AT)
    with pytest.raises(ValueError):
        demo.discard_new_process(reg, ws, "沒有這條", created_at=_AT, by="王小明", at=_AT)
    assert open(reg, "rb").read() == before
    demo.discard_new_process(reg, ws, q["id"], created_at=q["created_at"], by="王小明", at=_AT)
    with pytest.raises(ValueError, match="已"):
        demo.discard_new_process(reg, ws, q["id"], created_at=q["created_at"], by="王小明", at=_AT)


def test_t_e8_retry_after_discard_leaves_exactly_one_line(tmp_path, monkeypatch):
    """T-E8 WHY：P0 收尾「同一精靈不得多開同名線」仍要成立——失敗收回後再按一次建模成功，使用中只有一條同名產線
    （新的內部代號），之後在同一個精靈再建也沿用它。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    real = demo.build_model_for_process
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))
    first = _new()
    monkeypatch.setattr(demo, "build_model_for_process", real)
    second = _new(first[4])
    live = AssetStore(reg).list_processes()
    assert [p["display_name"] for p in live] == ["反應器甲線"] and second[4]["process_id"] == live[0]["id"]
    third = _new(second[4])
    assert [p["id"] for p in AssetStore(reg).list_processes()] == [live[0]["id"]]
    assert third[4]["process_id"] == live[0]["id"]


def test_t_e9_only_known_paths_create_lines():
    """T-E9 WHY：新增建線的呼叫點要自己處理「建模沒完成就收回」，否則空殼會從新路徑回來。frontend 只有精靈
    （_build，有收回）與「只登記名稱、稍後建模」（_np_create，刻意只登記）兩處呼叫 create_process。"""
    found = set()
    folder = os.path.join(_ROOT, "frontend")
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(folder, name), encoding="utf-8").read())
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Call):
                    f = node.func
                    called = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                    if called == "create_process":
                        found.add(f"{name}:{fn.name}")
    assert found == {"demo_app.py:_build", "demo_app.py:_np_create"}, found
    src = open(os.path.join(folder, "demo_app.py"), encoding="utf-8").read()
    build_src = src[src.index("def _build("):src.index("def _created_process(")]
    assert "discard_new_process" in build_src or "_discard_new_line" in build_src


def test_t_e10_audit_says_which_attempt_of_the_same_wizard(tmp_path, monkeypatch):
    """T-E10 WHY（工程紅隊）：同一次精靈重試會在稽核留下「建立、收回、建立、收回」；理由要寫第幾次嘗試，看得出是同一次
    重試，不是有人反覆建刪。已移除清單直接寫原因，不另列一行。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))
    first = _new()
    second = _new(first[4])
    gone = AssetStore(reg).list_processes(include_deleted=True)
    assert len(gone) == 2 and len({p["id"] for p in gone}) == 2  # 重試用新的內部代號
    details = {p["id"]: next(a["detail"] for a in AssetStore(reg).audit_log(p["id"]) if a["action"] == "delete_process")
               for p in gone}
    assert sorted(re.findall(r"第 (\d+) 次嘗試", " ".join(details.values()))) == ["1", "2"]
    removed = str(ui._settings_metrics("settings", 0, "", None))
    assert "建模沒有完成，系統收回（同一次精靈第 2 次嘗試）" in removed
    assert "第 1 次嘗試" in removed
    assert not (second[4] or {}).get("process_id")


def test_t_e11_discard_failure_is_reported_not_swallowed(tmp_path, monkeypatch):
    """§4.2 WHY（Rule 12）：收回本身失敗時照實寫「產線已建立但沒有模型，請到監控設定移除」，不吞錯；這時 wiz-created
    仍帶著那條線，下一次按會沿用它，不會再多一條空殼。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))

    def refuse(*a, **k):
        raise ValueError("模擬收回失敗")
    monkeypatch.setattr(demo, "discard_new_process", refuse)
    out = _new()
    text = str(out[1])
    assert "產線已建立但沒有模型，請到監控設定移除" in text and "模擬收回失敗" in text
    live = AssetStore(reg).list_processes()
    assert len(live) == 1 and out[4]["process_id"] == live[0]["id"]
    assert json.dumps(out[4], ensure_ascii=False)


def test_t_e12_take_back_does_not_reload_own_data_or_clear_choices(tmp_path, monkeypatch):
    """§4.2＋使用者裁決 Q2「不用重選、沒有死路」WHY（第 1 輪兩位驗證者：程式審查與瀏覽器實跑）：從資料管理「用這份資料
    建第一個基準」進來（自家資料預先選定）、建模失敗被收回後，wiz-created 變成只記嘗試次數（沒有 process_id）。
    _wiz_bind 若把它當成「剛進精靈」，會把資料來源再設成「資料管理的資料版本」→ _wiz_source 把 dataset 設回同一份資料
    → Dash 不比對值、照樣連鎖重跑 _on_dataset（第②關選段、第③關每段筆數、參數勾選回預設）、清掉第②關人工確認、
    蓋掉失敗原因（瀏覽器實測約 2 秒後只剩「設定已更新」）。收回只能解除鎖定、顯示命名欄，不能重新載入資料。"""
    from dash import no_update
    _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))
    out = _new()
    assert not (out[4] or {}).get("process_id") and out[4].get("attempts") == 1  # 前提：這次真的收回了
    wp = {"mode": "new", "preset": "ws-20261011-0900-m1"}
    for trig in ("wiz-created", None):  # Dash 觸發（wiz-created）與直接呼叫（沒有 callback context）都一樣
        value, disabled, name_style, info, source, source_box = ui._wiz_bind(wp, out[4], triggered=trig)
        assert value is no_update, "收回後不能重設資料源（會連鎖清掉第②、③關的選擇）"
        assert source is no_update, "收回後不能重設資料來源（會把 dataset 設回同一份、Dash 照樣連鎖重跑）"
        assert disabled is False and name_style.get("display") == "block" and source_box == {"display": "block"}
    # 對照：真的剛進精靈（wiz-proc 觸發、wiz-created 已被 _reset_wiz_created 清成 None）仍要預先選「資料管理的資料版本」
    assert ui._wiz_bind(wp, None, triggered="wiz-proc")[4] == "workspace"
    # 對照：同一分頁上次精靈收回後留下的嘗試次數，不能讓下一次從資料管理進來（wiz-proc 觸發）時不預選資料來源
    assert ui._wiz_bind(wp, {"attempts": 1}, triggered="wiz-proc")[4] == "workspace"
