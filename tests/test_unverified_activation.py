"""啟用為現役（效能未驗證）（監控設計批次 4b；使用者裁決 Q-M1 (b)）WHY 測試（Rule 9）：T-W5b（四條）、D2b、P1-M4b 收尾。

WHY：自家資料（以及其他沒有標準答案的資料）沒有已知偏移的時段，系統量不到模型抓不抓得到偏移。照 D2 這種模型不能
設為現役，「匯入檔案→建模→自動監控」整條路走不到底。使用者裁決 Q-M1 採 (b)：**只豁免「偵測力未驗證」這一條**，
其他關卡照擋（誤報有證據顯示超標、沒有可判定的時段、未達驗收最少時段數、品質側誤報超標）；啟用要勾「我了解這個
模型抓偏移的能力沒有驗證過」並填姓名與理由；登錄記 ``activation_mode="performance_unverified"``、稽核
``activate_unverified``；首頁、產線頁、每件待辦都標「效能未驗證」；資料管理套用的線（離線回播）用同一個說法。

這些測試在下列任一情況回來時必須失敗：豁免擴大到其他關卡、有標準答案的資料也被豁免（那時「偵測力未驗證」代表選段
沒涵蓋已知偏移，是可以改正的）、沒勾確認或沒填理由也能啟用、啟用後畫面或待辦看不出這個模型效能未驗證。
"""
import copy
import json
from types import SimpleNamespace

import pytest

from health_index.deploy import activation, demo, monitor, policy
from health_index.deploy.assets import ActivationBlocked, AssetStore
from health_index.deploy.events import IncidentStore
from test_candidate_workspace import case  # noqa: F401（pytest 夾具）
from test_incident_episodes import _timeline
from test_replay_workspace import apply, preview, ready  # noqa: F401（pytest 夾具）
from test_workspace_datasets import _build, _line_with_gap, _wizard, own  # noqa: F401（pytest 夾具）

_AT = "2026-10-09T10:00:00+08:00"
_NOW = "2026-10-09T10:05:00+08:00"
_CRIT = {"min_windows": 0, "alarm_count": 2}
ACK = activation.UNVERIFIED_ACK_TEXT


def _no_truth(**kw):
    """沒有標準答案的資料的驗收紀錄（與自家資料建模實際存下的欄位同形：段外不可得、沒有偏移統計、前後各半 no_truth）。"""
    acc = {"available": True, "schema": 2, "window": 20, "persistence_k": 2, "primary_group": "inside",
           "groups": {"inside": dict(source="holdout_in_selection", rows=60, windows=6, not_applicable=0, unavailable=0,
                                     scored=6, eligible=5, single=0, persistent=0, events=0),
                      "outside": {"source": "unavailable"}},
           "drift": None, "drift_recall": None, "recall_ok": None, "y_fpr_ok": None,
           "fit_plan": {"mode": "half", "reason_code": "no_truth"}}
    acc.update(kw)
    return acc


def _with_truth(**kw):
    """有標準答案（adapter 有 drift_mask）、但所選範圍外沒有可評分的已知偏移時段：偵測力也是「未驗證」。"""
    acc = _no_truth(primary_group="outside", fit_plan={"mode": "full", "reason_code": "outside_available"},
                    drift={"rows": 0, "windows": 0, "scored": 0, "single": 0, "eligible": 0, "persistent": 0})
    acc["groups"] = {"inside": {"source": "full_fit"},
                     "outside": dict(source="truth_normal", rows=300, windows=6, not_applicable=0, unavailable=0,
                                     scored=6, eligible=5, single=0, persistent=0, events=0)}
    acc.update(kw)
    return acc


def _pending(store, pid, acc, version_path="v.joblib"):
    return store.record_build(pid, path=version_path, dataset="synthetic", golden_range=(0, 10), fingerprint_hi=1.0,
                              acceptance=acc, at=_AT, activate=False)


# ---------------------------------------------------------------- T-W5b-1 只豁免「偵測力未驗證」

def test_tw5b_1_only_detection_power_is_waived_and_every_other_gate_still_blocks(tmp_path):
    """T-W5b-1 WHY：使用者只同意放寬「偵測力未驗證」這一條。誤報有證據顯示超標、沒有可判定的時段、未達驗收最少
    時段數、品質側誤報超標，都還是會亂報或沒量過的證據——同一份沒有標準答案的資料上仍要擋，而且擋下原因只列真的
    擋住的那幾條（被豁免的那條不能混在「不能啟用」的原因裡，使用者會以為勾了確認就能過）。"""
    ok = activation.describe(_no_truth(), _CRIT)
    assert ok["allowed"] is True and ok["unverified"] is True
    [b] = ok["blockers"]
    assert b["code"] == "drift_unmeasured" and b["waivable"] is True
    high = _no_truth()
    high["groups"]["inside"].update(eligible=5, persistent=5, single=6, events=2)
    none = _no_truth()
    none["groups"]["inside"].update(windows=1, scored=1, eligible=0)
    y_bad = _no_truth(y_fpr_ok=False, y_holdout_fpr=0.4)
    cases = [(high, _CRIT, "fpr_high_inside"), (none, _CRIT, "fpr_unmeasured"),
             (_no_truth(), {"min_windows": 30, "alarm_count": 2}, "fpr_unverified"), (y_bad, _CRIT, "y_fpr_high")]
    path = tmp_path / "registry.json"
    s = AssetStore(str(path))
    p = s.create_process(display_name="A", dataset="synthetic", at=_AT)
    for i, (acc, crit, code) in enumerate(cases):
        view = activation.describe(acc, crit)
        assert view["allowed"] is False and code in {x["code"] for x in view["blockers"]}, code
        m = _pending(s, p["id"], acc, f"v{i}.joblib")
        before = path.read_bytes()
        with pytest.raises(ActivationBlocked) as exc:
            s.activate_model(m["id"], by="王工", at=_AT, note="先觀察", criteria=crit, acknowledge_unverified=True)
        codes = [x["code"] for x in exc.value.blockers]
        assert code in codes and "drift_unmeasured" not in codes, codes
        assert path.read_bytes() == before
    assert s.current_model(p["id"]) is None


# ---------------------------------------------------------------- T-W5b-2 有標準答案的資料不適用豁免

def test_tw5b_2_data_with_truth_is_never_waived():
    """T-W5b-2 WHY：有標準答案的示範資料出現「偵測力未驗證」，代表所選範圍外沒有可評分的已知偏移（選段把偏移包進去、
    或偏移時段無法評分）——那是可以改正的，不是資料本身的限制；豁免它就等於默默放寬 D2。舊格式驗收也不能被豁免。"""
    view = activation.describe(_with_truth(), _CRIT)
    b = next(x for x in view["blockers"] if x["code"] == "drift_unmeasured")
    assert b["waivable"] is False and view["allowed"] is False and view["unverified"] is False
    assert activation.truth_none(_no_truth()) is True and activation.truth_none(_with_truth()) is False
    # 只要有任何一個「有標準答案」的跡象（有偏移統計、或段外是已確認正常資料）就不算沒有標準答案
    assert activation.truth_none(_no_truth(drift={"scored": 0})) is False
    assert activation.truth_none(_no_truth(groups={**_no_truth()["groups"], "outside": {"source": "truth_normal"}})) is False
    assert activation.truth_none({"schema": 1}) is False and activation.truth_none(None) is False
    legacy = activation.describe({"schema": 1, "drift_recall": None}, _CRIT)
    assert legacy["allowed"] is False and legacy["unverified"] is False


def test_tw5b_2b_with_truth_registry_refuses_even_with_the_acknowledgement(tmp_path):
    """T-W5b-2 WHY（registry 層）：關卡在 registry，畫面以外的呼叫端帶了確認也繞不過有標準答案資料的「偵測力未驗證」。"""
    path = tmp_path / "registry.json"
    s = AssetStore(str(path))
    p = s.create_process(display_name="A", dataset="synthetic", at=_AT)
    m = _pending(s, p["id"], _with_truth())
    before = path.read_bytes()
    with pytest.raises(ActivationBlocked, match="偵測力未驗證"):
        s.activate_model(m["id"], by="王工", at=_AT, note="想先上線", criteria=_CRIT, acknowledge_unverified=True)
    assert path.read_bytes() == before


# ---------------------------------------------------------------- T-W5b-3 登錄與稽核

def test_tw5b_3_own_data_model_activates_as_performance_unverified_with_audit(own):
    """T-W5b-3 WHY：事後要查得到「這個現役模型是在偵測力沒驗證過的情況下、由誰、為什麼啟用的」——登錄記
    ``activation_mode="performance_unverified"``，稽核動作是 ``activate_unverified``（不是一般的 activate_model），細節
    含確認文字、被豁免的項目與理由。用真的自家資料走一遍（建模→啟用），不是只測假紀錄。"""
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    assert r["activation"]["allowed"] is True and r["activation"]["unverified"] is True
    rec = demo.activate_model_for_process(own["reg"], str(own["md"]), own["ws"], r["model"]["id"], by="李主任", at=_AT,
                                          note="先上線一個月，每週對照品質報表", acknowledge_unverified=True)
    assert rec["activation_mode"] == activation.UNVERIFIED_MODE == "performance_unverified"
    assert rec["activated_by"] == "李主任" and rec["activation_note"] == "先上線一個月，每週對照品質報表"
    assert rec["unverified"]["waived"] == ["drift_unmeasured"] and rec["unverified"]["ack"] == ACK
    store = AssetStore(own["reg"])
    assert store.current_model(p["id"])["id"] == r["model"]["id"]
    audit = store.audit_log(p["id"])[0]
    assert audit["action"] == "activate_unverified" and audit["actor"] == "李主任"
    assert ACK in audit["detail"] and "偵測力未驗證" in audit["detail"] and "先上線一個月" in audit["detail"]


def test_tw5b_3b_ordinary_activation_is_unchanged(tmp_path):
    """T-W5b-3 WHY（不回歸）：一般啟用（沒有被豁免的項目）不得被標成效能未驗證，稽核動作仍是 activate_model；帶了
    確認也一樣（確認只在真的有被豁免的項目時才有意義）。"""
    s = AssetStore(str(tmp_path / "registry.json"))
    p = s.create_process(display_name="A", dataset="synthetic", at=_AT)
    good = _with_truth(drift={"rows": 50, "windows": 5, "scored": 5, "single": 5}, drift_recall=1.0, recall_ok=True)
    m = _pending(s, p["id"], good)
    rec = s.activate_model(m["id"], by="王工", at=_AT, criteria=_CRIT, acknowledge_unverified=True)
    assert "activation_mode" not in rec and "unverified" not in rec
    assert s.audit_log(p["id"])[0]["action"] == "activate_model"


# ---------------------------------------------------------------- T-W5b-4 未勾確認、缺啟用人或理由 → 拒絕

def test_tw5b_4_refused_without_acknowledgement_actor_or_reason(tmp_path):
    """T-W5b-4 WHY：使用者裁決要「勾我了解＋填姓名、理由」才能啟用為現役（效能未驗證）。任何一項缺了都要拒絕、登錄一個位元組都不變，
    訊息要講缺了什麼（不是籠統的「不能啟用」）。一般啟用的理由維持選填，不能因為本批而變成必填。"""
    path = tmp_path / "registry.json"
    s = AssetStore(str(path))
    p = s.create_process(display_name="A", dataset="synthetic", at=_AT)
    m = _pending(s, p["id"], _no_truth())
    before = path.read_bytes()
    with pytest.raises(ValueError, match="我了解"):
        s.activate_model(m["id"], by="王工", at=_AT, note="先觀察", criteria=_CRIT)
    with pytest.raises(ValueError, match="理由"):
        s.activate_model(m["id"], by="王工", at=_AT, note="   ", criteria=_CRIT, acknowledge_unverified=True)
    with pytest.raises(ValueError, match="啟用人"):
        s.activate_model(m["id"], by=" ", at=_AT, note="先觀察", criteria=_CRIT, acknowledge_unverified=True)
    assert path.read_bytes() == before and s.current_model(p["id"]) is None


def test_tw5b_4b_activation_panel_asks_for_the_acknowledgement_and_passes_it_through(own, monkeypatch):
    """T-W5b-4 WHY（畫面）：啟用區要讓使用者看得到「勾我了解、填理由」這一步，並把勾選傳到 registry；沒勾就按 →
    「沒有啟用」並講要勾什麼。有標準答案的資料不出現這個勾選（不是可以豁免的情況）。"""
    from frontend import workbench as wb
    ui = _wizard(own, monkeypatch)
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    m = r["model"]
    panel = wb.activation_panel(m, criteria=_CRIT, where="wizard")
    text = str(panel)
    assert "效能未驗證" in text and ACK in text and "理由（必填" in text
    acks = [c for c in _walk(panel) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-ack"]
    buttons = [c for c in _walk(panel) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-model"]
    # 期望值改變（P1-M4b 收尾 (6)）：原本斷言按鈕一開始就能按（只靠 registry 拒絕）；現在沒勾「我了解」之前按鈕停用
    # （前端先擋，使用者不會按了才知道少勾），registry 仍保留拒絕（下面直接呼叫 _activate 驗證雙重把關）。
    assert len(acks) == 1 and len(buttons) == 1 and buttons[0].disabled is True
    trig = {"type": "activate-model", "mid": m["id"], "where": "wizard"}
    # 期望值改變（畫面流程定稿 G1 §1.2）：_activate 不再把啟用人記在這台瀏覽器（activate-actor-last 退場，啟用人改由
    # 頁首目前使用者帶入），回傳少了第三個值；勾選要傳到 registry、沒勾不啟用的意圖不變。
    _ts, res = ui._activate([1], ["李主任"], ["先上線"], [[]], triggered=trig)
    assert res["ok"] is False and "我了解" in res["text"]
    assert AssetStore(own["reg"]).current_model(p["id"]) is None
    _ts, res = ui._activate([1], ["李主任"], ["先上線"], [["yes"]], triggered=trig)
    assert res["ok"] is True and "效能未驗證" in res["text"], res
    assert AssetStore(own["reg"]).current_model(p["id"])["activation_mode"] == "performance_unverified"
    # 有標準答案、可正常啟用的版本：勾選框照樣存在（ALL 依序對應）但隱藏，按鈕文字不提效能未驗證
    normal = wb.activation_panel({**m, "acceptance": _with_truth(drift={"scored": 5, "single": 5}, drift_recall=1.0,
                                                                  recall_ok=True)}, criteria=_CRIT, where="wizard")
    hidden = [c for c in _walk(normal) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-ack"]
    assert len(hidden) == 1 and "效能未驗證" not in str(normal)


def _walk(c):
    yield c
    kids = getattr(c, "children", None)
    if kids is None:
        return
    for k in kids if isinstance(kids, (list, tuple)) else [kids]:
        if hasattr(k, "to_plotly_json"):
            yield from _walk(k)


# ---------------------------------------------------------------- D2b 首頁、產線頁、每件待辦都標「效能未驗證」

def _unverified_line(tmp_path, monkeypatch, tl, *, unverified=True):
    """一條現役模型為「效能未驗證」啟用的線（假時間線，不讀模型檔），與 test_monitor_static._setup 同一套假評分。"""
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    s = AssetStore(reg)
    acc = _no_truth() if unverified else _with_truth(drift={"scored": 5, "single": 5}, drift_recall=1.0, recall_ok=True)
    m = _pending(s, p["id"], acc, "a_v1.joblib")
    s.activate_model(m["id"], by="李主任", at=_AT, note="先上線一個月", criteria=_CRIT, acknowledge_unverified=unverified)

    def fake_tl(bundle_path, name, **kw):
        return copy.deepcopy(tl)

    def fake_detail(*a, **k):
        return {"rbc_ranking": [["TI101", 0.8]], "layers": {"L1": {"unhealthy": True}},
                "direction": {"variable": "TI101", "z": 2.5}}
    monkeypatch.setattr(demo, "score_timeline", fake_tl)
    monkeypatch.setattr(demo, "window_detail", fake_detail)
    return SimpleNamespace(models=str(models), data=str(data), reg=reg, p=p, m=m,
                           inc=IncidentStore(str(models / "incidents.json")), key=monitor.line_key(policy.line_ref(p)))


def test_d2b_every_task_opened_by_an_unverified_model_says_so(tmp_path, monkeypatch):
    """D2b WHY：Q-M1 (b) 的代價是待辦可能來自一個抓偏移能力沒驗證過的模型；每件待辦都要標「效能未驗證」，處理的人才
    知道要對照現場紀錄判斷。自動監控照常評分、開案（效能未驗證啟用的意義就在這裡），停機門檻用這條線目前的有效值。
    一般啟用的線維持沒有前綴（不回歸）。"""
    s = _unverified_line(tmp_path, monkeypatch, _timeline("NAAANNAAAN"))
    rep = monitor.run_once(s.models, s.data, now=_NOW)
    assert rep.exit_code == 0, rep.lines
    items = s.inc.list()
    assert len(items) == 2 and all(it["title_prefix"] == activation.PERFORMANCE_UNVERIFIED == "效能未驗證" for it in items)
    assert all(it["evidence"][0].get("performance_unverified") is True for it in items)
    assert all(it["stop_gap"]["minutes"] == policy.effective(policy.read(s.data), "stop_gap_minutes",
                                                              policy.line_ref(s.p))["value"] for it in items)
    body = monitor.status(s.models, s.data)["lines"][s.key]
    assert any("效能未驗證" in n for n in body.get("notices") or []), body
    from frontend import workbench as wb
    cards = str(wb.event_list({"incidents": items}, {s.p["id"]: "A 線"}, "active"))
    # 不只是標題小字：每張卡片都有橘字說明「開這件待辦的模型抓不抓得到偏移沒有驗證過」（處理的人才知道要對照現場紀錄）
    assert cards.count("效能未驗證：開這件待辦的模型抓不抓得到偏移沒有驗證過") == 2, cards
    # 資料管理套用的線（離線回播・效能未驗證）的待辦是同一句話（標示一致）
    offline = str(wb.event_list({"incidents": [{**items[0], "title_prefix": "離線回播・效能未驗證"}]},
                                {s.p["id"]: "A 線"}, "active"))
    assert "離線回播・效能未驗證：開這件待辦的模型抓不抓得到偏移沒有驗證過" in offline
    other = _unverified_line(tmp_path / "b", monkeypatch, _timeline("NAAAN"), unverified=False)
    monitor.run_once(other.models, other.data, now=_NOW)
    [it] = other.inc.list()
    assert it["title_prefix"] is None and "performance_unverified" not in it["evidence"][0]


def test_d2b_home_and_line_page_say_performance_unverified(tmp_path, monkeypatch):
    """D2b WHY：首頁與產線頁是使用者每天看的地方；效能未驗證的線若和驗證過的線長得一樣，「綠燈」會被當成「確定沒偏移」。
    首頁版本欄用與資料管理套用的線同一套橘字標示；產線頁寫明誰在什麼理由下啟用、綠燈不代表沒有偏移。"""
    from frontend import fleet, workbench as wb
    s = _unverified_line(tmp_path, monkeypatch, _timeline("NNNN"))
    ov = demo.assets_overview(s.reg, s.models, incidents_path=str(tmp_path / "models" / "incidents.json"),
                              workspace_dir=s.data)
    [a] = ov["assets"]
    assert a["version_label"] == "模型 v1 · 效能未驗證" and a["performance_unverified"] is True
    cells = wb.version_cells(a)
    assert cells[-1].children == "效能未驗證" and cells[-1].style["color"] == "#c2410c"  # 與「離線回播・效能未驗證」同色
    assert "效能未驗證" in str(wb.overview(ov))
    detail = fleet.line_detail_data(s.reg, s.models, str(tmp_path / "models" / "incidents.json"), s.p["id"],
                                    overview=ov, workspace_dir=s.data)
    page = str(fleet.detail_panel(detail))
    assert "效能未驗證" in page and "李主任" in page and "先上線一個月" in page and "不代表沒有偏移" in page


def test_d2b_pending_hints_say_activation_is_possible_as_performance_unverified(own):
    """D2b WHY：自家資料模型建好後，首頁、監控設定與產線頁原本寫「未通過：偵測力未驗證」，使用者以為走不下去；
    現在這一條可以勾確認後啟用，提示要改寫成「可啟用（效能未驗證）」，並指出要勾確認與填理由。
    期望值改變（P1-M4b 收尾 (1)，主代理裁定）：原本斷言「可試用啟用」；畫面不用「試用」（會讓人以為有期限或範圍受限，
    使用者只要求標「效能未驗證」），改斷言「可啟用（效能未驗證）」且不得出現「試用」。"""
    from frontend import fleet, workbench as wb
    p = _line_with_gap(own)
    _build(own, p["id"])
    pv = demo._pending_version(AssetStore(own["reg"]).list_models(p["id"]), _CRIT)["pending_version"]
    assert pv["allowed"] is True and pv["unverified"] is True and pv["first_reason"] is None
    step = str(wb._pending_next_step(pv))
    assert "可啟用（效能未驗證）" in step and "未通過" not in step and "試用" not in step
    text = fleet._pending_text({"status": "placeholder", "pending_version": pv})
    assert "可啟用（效能未驗證）" in text and "試用" not in text


def test_d2b_workspace_lines_use_the_same_words_even_for_the_original_snapshot(ready, monkeypatch):
    """D2b WHY（資料管理套用的線標示一致）：套用的線一律「離線回播・效能未驗證」，與效能未驗證啟用的模型是同一個詞。
    若原登錄的現役模型本身是效能未驗證啟用的，回退到「原登錄版本快照」時也要保留「效能未驗證」——否則套用再回退一次，
    標示就不見了；首頁、產線頁、預覽與自動監控開的待辦四處要一致。"""
    from frontend import replay_workspace as ui
    from health_index.deploy.replay_workspace import BASELINE_REPLAY, OFFLINE_UNVERIFIED
    assert OFFLINE_UNVERIFIED.endswith(activation.PERFORMANCE_UNVERIFIED)
    w, v, root, _inputs, _c = ready
    reg = root / "registry.json"
    content = json.loads(reg.read_text())
    content["models"][0].update(activation_mode="performance_unverified")  # 原登錄現役模型是效能未驗證啟用的
    reg.write_text(json.dumps(content))
    r = w.validate(v, registry_path=reg, models_dir=root)
    apply(w, preview(w, r, root), root)
    original = w.history(reg, "P")[-1]
    back = w.prepare_change(reg, root, rollback_id=original["id"])
    expected = f"{BASELINE_REPLAY}・{activation.PERFORMANCE_UNVERIFIED}"
    assert expected in str(ui.preview_view(back))
    w.commit_change(back["id"], reg, root, dict(actor="engineer", note="回退", confirmed=True, ack_time_regression=True))
    assert w.asset(reg, "P")["version_label"].endswith(expected)
    assert expected in str(ui.bound_panel(w.current(reg, "P"), "P"))
    monkeypatch.setattr("health_index.deploy.monitor.ReplayWorkspace.current",
                        _crafted_current(w.current, "NAAAN"))
    monitor.run_once(str(root), str(w.root), now=_NOW)
    [it] = IncidentStore(str(root / "incidents.json")).list()
    assert it["title_prefix"] == expected


def _crafted_current(real, pattern):
    from test_monitor_static import _crafted

    def current(self, reg, pid):
        return _crafted(real(reg, pid), pattern)
    return current


# ================================================================ P1-M4b 收尾（前一輪驗證者 minor：會讓使用者看錯的地方）

_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


def _code_strings(path):
    """原始碼裡的字串常數（含 f-string 的固定片段），不含 docstring（說明文字不是畫面）。"""
    import ast
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(id(first.value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def _sources():
    return sorted((_ROOT / "frontend").glob("*.py")) + sorted((_ROOT / "src" / "health_index" / "deploy").glob("*.py"))


def _record(tmp_path, acc, *, activate=True, ack=True, name="A 線"):
    """真的經過 registry 的模型紀錄（一般或效能未驗證啟用）。回傳 (store, process, model)。"""
    reg = tmp_path / "models" / "registry.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    s = AssetStore(str(reg))
    p = s.create_process(display_name=name, dataset="synthetic", at=_AT)
    m = _pending(s, p["id"], acc, "a_v1.joblib")
    if activate:
        m = s.activate_model(m["id"], by="李主任", at=_AT, note="先上線一個月", criteria=_CRIT, acknowledge_unverified=ack)
    return s, p, m


_GOOD = dict(drift={"rows": 50, "windows": 5, "scored": 5, "single": 5}, drift_recall=1.0, recall_ok=True)


def test_closeout_1_screens_never_say_trial_activation(tmp_path, own, monkeypatch):
    """收尾 (1) WHY（主代理裁定）：使用者只要求標「效能未驗證」；「試用啟用／試用」會讓人以為有期限或範圍受限，
    實際上這是正式設為現役、沒有期限，只是各處標「效能未驗證」。畫面上（按鈕、啟用結果、啟用區、提示、registry
    拒絕訊息、監控說明）一律寫「啟用為現役（效能未驗證）」「可啟用（效能未驗證）」，不得出現「試用啟用」。
    掃原始碼字串常數＋實際畫面兩頭驗：只掃原始碼的話，從資料組出來的字會漏掉；只看畫面的話，沒走到的分支會漏掉。"""
    import re
    # 單獨的「試用」也不行（收尾複驗：只禁「試用啟用」時，把說明改成「試用（沒有期限）」的變異會存活）；「測試用」不算
    hits = [(f.name, s) for f in _sources() for s in _code_strings(f) if re.search(r"(?<!測)試用", s)]
    assert not hits, hits
    from frontend import workbench as wb
    ui = _wizard(own, monkeypatch)
    p = _line_with_gap(own)
    m = _build(own, p["id"])["model"]
    panel = wb.activation_panel(m, criteria=_CRIT, where="wizard", actor="李主任")
    [button] = [c for c in _walk(panel) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-model"]
    # 期望值改變（畫面流程定稿 G1 §1.3，使用者裁決 Q1）：最終鈕寫明以誰的名義、哪個版本（「以 李主任 的名義把 v1
    # 啟用為現役（效能未驗證）」）；用語仍取共用常數 ACTIVATE_UNVERIFIED、不得出現「試用」的意圖不變。
    assert button.children == f"以 李主任 的名義把 v{m['version']} {activation.ACTIVATE_UNVERIFIED}"
    assert activation.ACTIVATE_UNVERIFIED == "啟用為現役（效能未驗證）" and "試用" not in button.children
    text = str(panel)
    assert "可以啟用（效能未驗證）" in text and "試用" not in text
    assert "沒有期限" in text  # 講清楚這是正式啟用，不是有期限的試用
    assert "可啟用（效能未驗證）" in wb.UNVERIFIED_PENDING_TEXT and "試用" not in wb.UNVERIFIED_PENDING_TEXT
    assert "試用" not in wb.OWN_DATA_ACTIVATION
    brief = wb.acceptance_brief(m["acceptance"], _CRIT)
    assert "可啟用（效能未驗證）" in brief and "符合啟用條件" not in brief and "試用" not in brief
    # 第④關驗收卡：只剩可豁免的偵測力未驗證時不能寫紅色「不符合啟用條件」，與正下方啟用區的「可以啟用」矛盾（收尾複驗）
    card = str(wb.acceptance_card(m["acceptance"], _CRIT))
    assert "不符合啟用條件" not in card and "可啟用（效能未驗證）" in card and "pg-status warning" in card
    s = AssetStore(own["reg"])
    for kw in ({}, {"note": " ", "acknowledge_unverified": True}):
        with pytest.raises(ValueError) as exc:
            s.activate_model(m["id"], by="王工", at=_AT, criteria=_CRIT, **kw)
        assert "試用" not in str(exc.value) and "啟用為現役（效能未驗證）" in str(exc.value)
    trig = {"type": "activate-model", "mid": m["id"], "where": "wizard"}
    # 期望值改變（G1 §1.2）：_activate 回傳少了「記住啟用人」那一個值（activate-actor-last 退場）；意圖不變
    _ts, res = ui._activate([1], ["李主任"], ["先上線"], [["yes"]], triggered=trig)
    assert res["ok"] is True and res["title"] == "已啟用為現役（效能未驗證）" and "試用" not in res["text"]


def test_closeout_8_labels_come_from_the_shared_constants():
    """收尾 (8) WHY：「效能未驗證」的標示散在首頁、產線頁、版本表、證據頁、精靈、待辦；各處手寫 " · 效能未驗證"、
    "performance_unverified"，之後改一處就會漏一處（前一輪已有一處用「・」、一處用「 · 」）。標示片段與模式代碼只能出現在
    activation.py，其他地方一律引用常數。"""
    banned = ("performance_unverified", " · 效能未驗證", "・效能未驗證", "（效能未驗證）")
    hits = [(f.name, s) for f in _sources() if f.name != "activation.py"
            for s in _code_strings(f) if any(b in s for b in banned)]
    assert not hits, hits
    assert activation.UNVERIFIED_TAG == " · 效能未驗證" and activation.EVIDENCE_FLAG == "performance_unverified"


def test_closeout_2_step4_head_and_activated_panel_say_performance_unverified(tmp_path):
    """收尾 (2) WHY：同一個精靈畫面上，第⑤關、首頁、版本表都標「效能未驗證」，第④關卡片標題與啟用區卻只寫綠色的
    「✅ 已啟用為現役」——使用者看第④關會以為這是驗證過的一般啟用。兩處都要標；一般啟用不標（不回歸）。"""
    from frontend import demo_app as ui, workbench as wb
    _s, _p, m = _record(tmp_path, _no_truth())
    head = str(ui._build_head_children(m, "A 線", m))
    panel = str(wb.activation_panel(m, current=m, criteria=_CRIT))
    for text in (head, panel):
        assert "已啟用為現役" in text and "v1 · 效能未驗證" in text and "沒有驗證過" in text, text
    assert "#c2410c" in head  # 橘字（與首頁版本欄同一套），不是一般啟用的綠字（收尾複驗：改回綠色的變異會存活）
    _s2, _p2, plain = _record(tmp_path / "b", _with_truth(**_GOOD), ack=False)
    assert "效能未驗證" not in str(ui._build_head_children(plain, "A 線", plain))
    assert "效能未驗證" not in str(wb.activation_panel(plain, current=plain, criteria=_CRIT))


def _alarm(**kw):
    it = {"id": "INC-0001", "kind": "process", "status": "open", "top_cause": "TI101", "health": 0.2,
          "confidence": 0.9, "detected_at": "2026-10-09T09:00:00+08:00", "severity": "warning", "product": "P",
          "title_prefix": None, "evidence": [{"key": "k1", "source_mode": "static"}]}
    it.update(kw)
    return it


def test_closeout_3_line_page_alarm_list_shows_each_tasks_label():
    """收尾 (3) WHY：產線頁「告警紀錄」逐件列出待辦；頂端說明只講目前的現役模型，換過模型或套用過工作區後，舊的
    待辦可能來自效能未驗證的模型或離線回播。逐件不寫標示，使用者會把它當成驗證過的模型開的。"""
    from frontend import fleet
    rows = str(fleet._alarm_history_view([
        _alarm(id="INC-0001", title_prefix="效能未驗證"),
        _alarm(id="INC-0002", title_prefix="離線回播・效能未驗證", detected_at="2026-10-08T09:00:00+08:00"),
        _alarm(id="INC-0003", detected_at="2026-10-07T09:00:00+08:00")]))
    assert rows.count("離線回播・效能未驗證") == 1 and rows.count("效能未驗證") == 2, rows
    plain = str(fleet._alarm_history_view([_alarm()]))
    assert "效能未驗證" not in plain


def test_closeout_4_merged_evidence_from_an_unverified_model_is_marked_on_the_card():
    """收尾 (4) WHY：一件待辦在一般模型下開立（沒有前綴），之後換成效能未驗證模型、同一段異常的證據併進來；前綴只在
    開案時寫，卡片若只看前綴，處理的人不會知道這件待辦有一部分判斷來自抓偏移能力沒驗證過的模型。看證據旗標補標。"""
    from frontend import fleet, workbench as wb
    merged = _alarm(evidence=[{"key": "k1", "source_mode": "static"},
                              {"key": "k2", "source_mode": "static", activation.EVIDENCE_FLAG: True}])
    card = str(wb.event_list({"incidents": [merged]}, {"P": "A 線"}, "active"))
    # 標題小字與橘字說明各一次（只寫說明、標題沒標，列表掃過去會漏看）
    assert card.count("含效能未驗證模型的證據") == 2 and "沒有驗證過" in card, card
    assert "含效能未驗證模型的證據" in str(fleet._alarm_history_view([merged]))
    # 開案時就是效能未驗證：照原本寫前綴，不重複加「含…證據」
    own = _alarm(title_prefix="效能未驗證", evidence=[{"key": "k2", activation.EVIDENCE_FLAG: True}])
    card = str(wb.event_list({"incidents": [own]}, {"P": "A 線"}, "active"))
    assert "含效能未驗證模型的證據" not in card and "效能未驗證：開這件待辦的模型抓不抓得到偏移沒有驗證過" in card
    assert "效能未驗證" not in str(wb.event_list({"incidents": [_alarm()]}, {"P": "A 線"}, "active"))


def test_closeout_5_blocked_panel_separates_the_waivable_reason_and_matches_the_registry(tmp_path):
    """收尾 (5) WHY：誤報有證據超標（真的擋住）＋偵測力未驗證（可豁免）同時出現時，若兩條混在「不能啟用的原因」裡，
    使用者會以為勾了「我了解」就能過，或以為兩條都沒救。畫面要把可豁免的分開寫，並說明「勾選我了解只能豁免偵測力
    未驗證這一條，其他原因仍要先解決」；registry 拒絕訊息列的原因與畫面「不能啟用」清單一致，也帶同一句說明。"""
    from frontend import workbench as wb
    high = _no_truth()
    high["groups"]["inside"].update(eligible=5, persistent=5, single=6, events=2)
    s, p, m = _record(tmp_path, high, activate=False)
    panel = wb.activation_panel(m, criteria=_CRIT)
    lists = [c for c in _walk(panel) if type(c).__name__ == "Ul"]
    hard_list = str(lists[0])
    assert "偵測力未驗證" not in hard_list and "基準段後半" in hard_list
    text = str(panel)
    assert "偵測力未驗證" in text and "可豁免" in text and activation.WAIVE_ONLY_NOTE in text
    with pytest.raises(ActivationBlocked) as exc:
        s.activate_model(m["id"], by="王工", at=_AT, note="x", criteria=_CRIT, acknowledge_unverified=True)
    assert activation.WAIVE_ONLY_NOTE in str(exc.value)
    for b in exc.value.blockers:
        assert b["reason"] in hard_list
    # 沒有可豁免的原因（有標準答案的資料）：不提「我了解」可以豁免
    truth_high = _with_truth(**_GOOD)
    truth_high["groups"]["outside"].update(eligible=5, persistent=5, single=6, events=2)
    s2, _p2, m2 = _record(tmp_path / "b", truth_high, activate=False)
    assert activation.WAIVE_ONLY_NOTE not in str(wb.activation_panel(m2, criteria=_CRIT))
    with pytest.raises(ActivationBlocked) as exc2:
        s2.activate_model(m2["id"], by="王工", at=_AT, criteria=_CRIT)
    assert activation.WAIVE_ONLY_NOTE not in str(exc2.value)


def test_closeout_6_button_waits_for_the_acknowledgement_and_registry_still_refuses(tmp_path):
    """收尾 (6) WHY：沒勾「我了解」就能按的按鈕，使用者按了才知道少勾；前端先停用，勾了才能按。前端不是唯一關卡：
    繞過畫面直接呼叫仍會被 registry 拒絕（雙重把關）。一般啟用的面板（勾選框隱藏）不受這個開關影響。"""
    from dash import no_update
    from frontend import demo_app as ui, workbench as wb
    s, _p, m = _record(tmp_path, _no_truth(), activate=False)
    panel = wb.activation_panel(m, criteria=_CRIT)
    [btn] = [c for c in _walk(panel) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-model"]
    [ack] = [c for c in _walk(panel) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-ack"]
    assert btn.disabled is True
    # 期望值改變（畫面流程定稿 G1 §1.3）：_ack_gate 改依「可不可以啟用」（activate-meta）與啟用人姓名判斷——姓名空白也
    # 停用（最終鈕寫明以誰的名義）；原本用勾選框是否隱藏推斷，改成直接讀啟用區畫出的 meta。意圖不變：效能未驗證時沒勾
    # 「我了解」不能按、勾了才能按；不能啟用的版本不由這裡打開。
    [meta] = [c for c in _walk(panel) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-meta"]
    assert ack.style == {} and meta.data["unverified"] is True
    assert ui._ack_gate(["yes"], "王工", meta.data) is False and ui._ack_gate([], "王工", meta.data) is True
    assert ui._ack_gate(None, "王工", meta.data) is True
    assert ui._ack_gate(["yes"], "", meta.data) is True  # G1：沒有名字不能按
    assert ui._ack_gate([], "王工", {"allowed": False}) is no_update  # 不能啟用：不動按鈕
    with pytest.raises(ValueError, match="我了解"):
        s.activate_model(m["id"], by="王工", at=_AT, note="x", criteria=_CRIT)


def test_closeout_7_drift_unmeasured_wording_depends_on_whether_the_data_has_truth():
    """收尾 (7) WHY：有標準答案的資料出現「偵測力未驗證」，是所選基準段把已知偏移包進去（或偏移落在不評分的時段）——
    改選基準段讓已知偏移落在段外就能量到，不是資料本身的限制。寫「這是資料本身的限制，不是操作錯誤」會讓使用者放棄
    本來做得到的修正（設計 §3.4：選段問題不算資料限制）。沒有標準答案的資料維持原說法（換哪一段都一樣）。"""
    from frontend import workbench as wb
    truth = next(b for b in activation.activation_blockers(_with_truth(), _CRIT) if b["code"] == "drift_unmeasured")
    assert "偵測力未驗證" in truth["reason"] and "這份資料沒有已知偏移" not in truth["reason"]
    assert "資料本身的限制" not in truth["remedy"] and "不是操作錯誤" not in truth["remedy"] and "改選" in truth["remedy"]
    assert truth["data_limited"] is False
    view = activation.describe(_with_truth(), _CRIT)
    assert view["data_limited_note"] is None
    assert "不是操作錯誤" not in str(wb.activation_panel({"id": "m", "version": 1, "pending_activation": True,
                                                         "acceptance": _with_truth()}, criteria=_CRIT))
    none = next(b for b in activation.activation_blockers(_no_truth(), _CRIT) if b["code"] == "drift_unmeasured")
    assert "這份資料沒有已知偏移的時段" in none["reason"] and "資料本身的限制" in none["remedy"]
    assert none["data_limited"] is True
    card_truth, card_none = str(wb.acceptance_card(_with_truth(), _CRIT)), str(wb.acceptance_card(_no_truth(), _CRIT))
    assert "這份資料沒有已知偏移的時段" not in card_truth and "基準段之外" in card_truth
    assert "這份資料沒有已知偏移的時段" in card_none


def test_closeout_9_secondary_screens_say_performance_unverified(tmp_path, monkeypatch):
    """收尾 (9) WHY：前一輪只有首頁、產線頁頂端與待辦有測試；監控設定清單、版本表、異常證據頁、驗收摘要、第⑤關、產線頁
    模型資訊標頭也都標「效能未驗證」，但沒測到——之後改壞了沒人知道，使用者在那幾頁就會把它看成驗證過的模型。
    每處同時驗一般啟用不標（不回歸）。"""
    from frontend import demo_app as ui, fleet, workbench as wb
    s, p, m = _record(tmp_path, _no_truth())
    s2, p2, plain = _record(tmp_path / "b", _with_truth(**_GOOD), ack=False)
    # 監控設定清單
    listing = str(wb.settings_list([(p, m)]))
    assert "目前使用 v1 · 效能未驗證" in listing and "沒有驗證過" in listing
    assert "效能未驗證" not in str(wb.settings_list([(p2, plain)]))
    pv = demo._pending_version([{**m, "pending_activation": True}], _CRIT)["pending_version"]
    assert "可啟用（效能未驗證）" in str(wb.settings_list([({**p, "pending_version": pv}, None)]))
    # 版本表狀態欄
    assert ui._version_state(m, m["id"], m, False, _CRIT) == "現役 · 效能未驗證"
    assert ui._version_state({**m, "pending_activation": True}, None, None, False, _CRIT) == "待啟用・可啟用（效能未驗證）"
    assert ui._version_state(plain, plain["id"], plain, False, _CRIT) == "現役"
    # 驗收摘要
    assert "可啟用（效能未驗證）" in wb.acceptance_brief(m["acceptance"], _CRIT)
    assert "符合啟用條件" in wb.acceptance_brief(plain["acceptance"], _CRIT)
    # 異常證據頁、第⑤關（讀 registry）
    monkeypatch.setattr(ui, "_REGISTRY", str(tmp_path / "models" / "registry.json"))
    note = ui._unverified_notice({"process_id": p["id"], "model_id": m["id"]})
    assert note is not None and "v1 · 效能未驗證" in str(note)
    done = ui._wizard_done({"process_id": p["id"], "model_id": m["id"]})
    assert "已啟用為現役（v1 · 效能未驗證）" in done
    monkeypatch.setattr(ui, "_REGISTRY", str(tmp_path / "b" / "models" / "registry.json"))
    assert ui._unverified_notice({"process_id": p2["id"], "model_id": plain["id"]}) is None
    assert "效能未驗證" not in ui._wizard_done({"process_id": p2["id"], "model_id": plain["id"]})
    # 產線頁模型資訊標頭
    info = str(fleet._model_info_view({"process": {**p, "current_model_id": m["id"]}, "models": [m], "criteria": _CRIT}))
    assert info.count("現役 v1 · 效能未驗證") == 2, info  # 標頭（資料源 · 現役 vN）與下面的模型細節各一次
    info2 = str(fleet._model_info_view({"process": {**p2, "current_model_id": plain["id"]}, "models": [plain],
                                        "criteria": _CRIT}))
    assert "效能未驗證" not in info2
