"""WHY: users must see an actionable next step, never act on stale or unknown evidence."""
import pytest
from dash import html
from frontend import batch_wizard as bw, fleet
from health_index.deploy.events import IncidentStore


def test_unavailable_fleet_is_visible_and_never_green():
    view = fleet.line_cards(dict(assets=[], plant_status="data_unavailable", n_monitored=0, n_alarm=0, n_placeholder=1))
    assert "無法判斷" in str(view)
    assert "全部產線健康" not in str(view)


def test_actions_require_actor_and_disposition_before_changing_incident(tmp_path):
    from frontend.workbench import act_on_incident
    path = str(tmp_path / "events.json")
    store = IncidentStore(path)
    inc = store.open_incident(product="A", window=[0, 60], health=.2, confidence=.8, top_cause="T1")
    with pytest.raises(ValueError, match="姓名"):
        act_on_incident(path, inc.id, "ack", "")
    with pytest.raises(ValueError, match="處置"):
        act_on_incident(path, inc.id, "close", "測試工程師", note="")
    assert store.list()[0]["status"] == "open"
    act_on_incident(path, inc.id, "ack", "測試工程師")
    assert store.list()[0]["ack_by"] == "測試工程師"


def test_priority_list_keeps_pending_work_ahead_of_closed_history():
    from frontend.workbench import ordered_incidents
    events = [dict(id="old", status="closed", severity="critical"),
              dict(id="working", status="ack", severity="warning"),
              dict(id="urgent", status="open", severity="critical")]
    assert [r["id"] for r in ordered_incidents(events, "active")] == ["urgent", "working"]


def test_configuration_edits_invalidate_the_right_downstream_results():
    from frontend.demo_app import app
    stages = [c for c in app.callback_map.values() if c.get("callback") and c["callback"].__name__ == "clear_stage"]

    def cleared_after(field):
        changed, cleared = {field}, set()
        for _ in stages:
            for cb in stages:
                if any(i["id"] in changed for i in cb["inputs"]):
                    result = cb["callback"].__wrapped__(*([None] * len(cb["inputs"])))
                    for output, value in zip(cb["output"], result):
                        if output.component_property == "data" and value is None:
                            cleared.add(output.component_id)
            changed |= cleared
        return cleared

    assert "bw-model" in cleared_after("bw-batches")
    assert "bw-score-token" in cleared_after("bw-tstart")
    assert "bw-model" not in cleared_after("bw-tstart")
    assert {"bw-q1", "bw-cut-token", "bw-job", "bw-reviewed", "bw-model", "bw-score-token"} <= cleared_after("bw-dataset")


def test_unavailable_quality_and_g3_only_alarm_are_actionable():
    from frontend.workbench import channel_status
    assert channel_status({"unavailable": "Y 太少"})[1] == "unknown"
    assert channel_status({})[1] == "unknown"
    assert channel_status({"alarm": False, "n_measured": 0})[1] == "unknown"
    view = bw.result_summary(dict(batches=[dict(anomaly=False, g3_ad_alarm=True, gsi=.9)],
                                  summary=dict(cv_available=False), y_monitor={}))
    assert "預測適用域" in str(view) and "1" in str(view)
    assert "補足" in str(view)


def test_legacy_completion_requires_current_built_model():
    from frontend.workbench import legacy_next
    assert legacy_next(4, None, ["a", "b"])[0] == 4
    assert legacy_next(1, None, ["a"])[0] == 1
    assert legacy_next(4, {"bundle_path": "model.joblib"}, ["a", "b"])[0] == 5


def test_quality_only_alarm_cannot_be_overruled_by_healthy_x():
    from frontend.workbench import window_guidance, quality_evidence
    detail = dict(alarm=False, soft_sensor=dict(available=True, y_flagged=True, n_y_obs=8,
                  y_actual_mean=12, yhat_mean=9, map_health=.2, band_half_mean=1, cp_available=True))
    label, tone, action = window_guidance(detail)
    assert tone == "alarm" and "品質" in label and "量測" in action
    evidence = str(quality_evidence(detail["soft_sensor"]))
    assert "實際 Y" in evidence and "12" in evidence and "預測 Ŷ" in evidence
    detail["soft_sensor"] = dict(available=True, y_flagged=None, n_y_obs=0)
    assert window_guidance(detail)[1] == "unknown"


def test_remounted_action_button_does_not_route_from_an_old_click(monkeypatch):
    from types import SimpleNamespace
    from dash import no_update
    from frontend import demo_app as ui
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id={"pid": "new", "type": "ui-events", "source": "fleet"},
                                                  triggered=[{"value": 0}]))
    assert ui._events_for_line([1, 0], 0) == (no_update,) * 5
    assert ui._open_model([1, 0]) == (no_update,) * 2
    assert ui._enter_history([1, 0]) == (no_update,) * 2
    assert ui._enter_wizard(0, [1, 0]) == (no_update,) * 3


def test_failed_replay_clears_old_timeline(monkeypatch):
    from frontend import demo_app as ui
    monkeypatch.setattr(ui.demo, "score_timeline", lambda *a, **k: (_ for _ in ()).throw(ValueError("test failure")))
    assert ui._run("results", {"bundle_path": "missing", "dataset": "tep"}, "tep", 60)[3] == []


def test_pending_model_operations_lock_controls_until_response():
    # WHY: a late response must not overwrite the results of an edit made while fitting.
    from frontend.demo_app import app
    from frontend.workbench import BUSY_OPERATIONS, COMPOSITE_CONTROLS
    owners_seen = set()
    for output in ("bw-model.data", "bw-score-token.data", "wizard-bundle.data", "tl-store.data", "window-detail.children", "event-evidence.children"):
        owners = [c for c in app._callback_list if output in c["output"] and output + "@" not in c["output"]]
        assert owners
        for callback in owners:
            running = callback["running"]["running"]
            key = next(iter(running))
            assert key.startswith("ui-busy-") and running[key] is True
            assert callback["running"]["runningOff"][key] is False
            assert key not in owners_seen  # One callback cannot release another one's lock.
            owners_seen.add(key)
    aggregate = next(c for c in app._callback_list if "pg-controls.className" in c["output"])
    assert {i["id"] for i in aggregate["inputs"]} == {f"ui-busy-{op}" for op in BUSY_OPERATIONS}
    assert all(f"{id}.disabled" in aggregate["output"] for id in COMPOSITE_CONTROLS)


def test_initial_layout_has_the_machine_selector_required_by_callbacks():
    # WHY: missing dynamic inputs produce a client error before the user can load data.
    from frontend.demo_app import app
    from dash.development.base_component import Component
    ids = set()
    def visit(node):
        if isinstance(node, Component):
            if isinstance(getattr(node, "id", None), str):
                ids.add(node.id)
            visit(getattr(node, "children", None))
        elif isinstance(node, (list, tuple)):
            for child in node:
                visit(child)
    visit(app.layout)
    missing = {i["id"] for c in app._callback_list for i in c["inputs"] + c["state"]
               if not i["id"].startswith("{") and i["id"] not in ids}
    assert not missing


# ---------- 2026-10 P0-8／P0-9：三處畫面同一套告警定義，首頁待確認 ----------

def _asset(**kw):
    a = dict(process_id="P", display_name="一號線", dataset="synthetic", area=None, current_model_id="m", version=1,
             health=.81, alarm=False, status="healthy", bundle_path="x", active_incidents=0)
    a.update(kw)
    return a


def _overview(*assets):
    assets = list(assets)
    return dict(plant_status="healthy", n_assets=len(assets), n_monitored=len(assets),
                n_alarm=sum(a["status"] == "alarm" for a in assets), n_placeholder=0, configured=False,
                areas=[dict(area="未分區", assets=assets, n_alarm=0)], assets=assets)


def test_alarm_rule_note_on_three_pages(tmp_path, monkeypatch):
    """WHY：使用者裁決的告警口徑（連續 2 段、換產品或停機重新計算）必須寫在畫面上；
    首頁、產線明細、異常證據三處文字不同步，就是新的兩套說法。"""
    from frontend import workbench as wb, demo_app
    home = str(wb.overview(_overview(_asset())))
    for token in ("連續", "換產品", "停機", "同一套規則", "待確認"):
        assert token in home, token
    rt = dict(points=[], n_alarms=0, window=20, has_y_mapping=False, current_health=.8, current_status="healthy",
              n_excluded_by_reason={"different_product": 3}, unconfirmed_segments=[{"closed": True}],
              model_grades=["A"], stop_gap_minutes=30)
    detail = str(fleet._realtime_view(rt))
    for token in ("連續", "換產品", "同一套規則", "每段 20 筆", "其他產品 3 段", "未能確認", "此模型適用產品：A", "30 分鐘"):
        assert token in detail, token
    p = dict(start=0, end=4, health_index=.9, confidence=.8, persisted_alarm=False, raw_alarm=False,
             status="healthy", evidence_id="a", spe_mean=1., gsi_mean=.5, region="golden")
    tl = dict(points=[p], all_points=[p], n_alarms=0, model_version="v1", window=4, stop_gap_minutes=30)
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *a, **k: tl)
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(tmp_path / "events.json"))
    status = str(demo_app._run("results", {"bundle_path": "unused"}, "A", 4)[0])
    for token in ("連續", "換產品", "同一套規則", "每段 4 筆"):
        assert token in status, token


def test_home_shows_pending_when_last_window_single_exceedance(tmp_path, monkeypatch):
    """WHY（使用者裁決 2）：首頁改成持續口徑後，最後一段只超標一次的線不能只顯示綠色「未觸發告警」；
    要標「待確認：最後一段單次超標」並附資料時間；狀態、排序、告警計數不變（pending 是旗標不是狀態）。"""
    import numpy as np
    import pandas as pd
    from health_index.adapters.dataframe import from_frame
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    from frontend import workbench as wb
    rng = np.random.default_rng(1)
    x = rng.normal(size=(300, 4)); x[280:] += 6.0  # 只有最後一窗（20 筆）偏移
    f = pd.DataFrame(x, columns=["p1", "p2", "p3", "p4"])
    f["timestamp"] = pd.date_range("2026-01-01", periods=300, freq="min"); f["grade_label"] = "A"
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: from_frame(
        f, x_columns=["p1", "p2", "p3", "p4"], timestamp="timestamp", grade="grade_label", golden=(0, 200)))
    reg, md = str(tmp_path / "registry.json"), str(tmp_path)
    p = demo.create_process(reg, display_name="一號線", dataset="synthetic", at="2026-10-06T00:00:00+08:00")
    m = demo.build_and_save_model("synthetic", models_dir=md, created_at="t", window=20, product="line1")
    AssetStore(reg).record_build(p["id"], path="line1.joblib", dataset="synthetic", golden_range=[0, 200],
                                 fingerprint_hi=m["fingerprint_hi"], has_y_health=False, acceptance=None,
                                 by="t", at="2026-10-06T00:00:00+08:00")
    ov = demo.assets_overview(reg, md)
    a = ov["assets"][0]
    assert a["status"] == "healthy" and a["pending"] is True and ov["n_alarm"] == 0
    assert a["evidence_time"] == str(f["timestamp"].iloc[-1])
    text = str(wb.overview(ov))
    assert "待確認：最後一段單次超標" in text and a["evidence_time"] in text
    assert "待確認：最後一段單次超標" in str(fleet._line_card(a, False))


def test_home_and_line_detail_name_stop_gap_conflict_instead_of_unknown_source(monkeypatch):
    """WHY（驗證者 8142 回報）：停機門檻不大於資料取樣間隔時，首頁只寫「無法判斷」、產線明細只寫「資料源不可得」，
    人員會去查資料來源，而真正要改的是判斷規則設定的停機門檻。原因必須寫在首頁與產線明細上。"""
    from frontend import workbench as wb
    why = "停機門檻（30 分鐘）不大於這份資料的取樣間隔（60 分鐘），每一筆都會被當成停機、無法評分"
    a = _asset(status="data_unavailable", health=None, alarm=None, unavailable_reason=why)
    assert why in str(wb.overview(_overview(a)))
    assert why in str(fleet._line_card(a, False))
    monkeypatch.setattr(fleet.demo, "model_history", lambda *a, **k: {"incidents": []})
    detail = fleet.line_detail_data("unused", "unused", "unused", "P", overview=_overview(a))
    assert detail["realtime"]["unavailable"] == why


# ---------------- 2026-10 第三步 3a：驗收卡新口徑、舊紀錄照常顯示 ----------------

_LEGACY_ACC = {"available": True, "holdout_golden_fpr": 0.0, "fpr_ok": True, "drift_recall": 1.0, "recall_ok": True,
               "spc_blind": True, "y_holdout_fpr": None, "y_fpr_ok": None, "passed": True, "verdict": "PASS：可部署"}


@pytest.fixture(scope="module")
def syn_acc():
    from health_index.deploy import demo, policy
    from health_index.deploy.acceptance import acceptance_from_dataset
    return demo._acceptance_dict(acceptance_from_dataset("synthetic", golden=(0, 300), window=60,
                                                         policy=policy.snapshot(None)))


def test_legacy_records_render_everywhere(tmp_path, monkeypatch):
    """T5-8 WHY：舊模型的驗收快照沒有 schema、段外群組與上限；版本紀錄頁與產線明細若直接讀新欄位，整頁會因
    KeyError 失效（舊資料仍在用）。舊快照要照常顯示，並明講「舊版驗收（只看基準段後半，單次超標）」。"""
    from frontend import demo_app as ui, workbench as wb
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    assert "舊版驗收" in str(wb.acceptance_brief(_LEGACY_ACC)) and "沒有統計上限" in str(wb.acceptance_brief(_LEGACY_ACC))
    assert "無驗收快照" in str(wb.acceptance_brief(None))
    models = tmp_path / "models"; models.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path / "workspace"))
    store = AssetStore(str(models / "registry.json"))
    p = store.create_process(display_name="舊線", dataset="synthetic")
    store.record_build(p["id"], path="old.joblib", dataset="synthetic", golden_range=[0, 300], fingerprint_hi=0.9,
                       acceptance=_LEGACY_ACC)
    assert "舊版驗收" in str(ui._history_body(p["id"], 0))
    assert "舊版驗收" in str(fleet._model_info_view(demo.model_history(str(models / "registry.json"), p["id"])))


def test_scorecard_shows_bounds_basis_and_small_sample(syn_acc):
    """T5-10 WHY（使用者裁決）：95% 上限一律醒目顯示（大字＋固定小字「很可能不超過」），誤報口徑要寫在畫面上；
    樣本少時通過不能只打一個 ✓（會讓人略過上限）；偵測力要寫明以單次超標計；設了最少時段而不足要標「誤報未驗證」；
    計法改成單次時要說首頁仍用持續告警。"""
    from frontend import workbench as wb
    text = str(wb.acceptance_card(syn_acc, {"min_windows": 0, "alarm_count": 2}))
    for token in ("95% 上限", "很可能不超過", "✓ 樣本少", "持續告警", "59 段", "以單次超標計", "20px",
                  "基準段外的已確認正常資料", "基準段後半", "段外資料隨所選基準段不同而不同"):
        assert token in text, token
    assert "誤報未驗證" not in text
    t30 = str(wb.acceptance_card(syn_acc, {"min_windows": 30, "alarm_count": 2}))
    assert "誤報未驗證" in t30 and "依目前設定" in t30
    t1 = str(wb.acceptance_card(syn_acc, {"min_windows": 0, "alarm_count": 1}))
    assert "單次超標" in t1 and "首頁燈號仍用持續告警" in t1
    brief = str(wb.acceptance_brief(syn_acc))
    assert "段外" in brief and "上限" in brief and "舊版驗收" not in brief


def _wizard_ui(monkeypatch, tmp_path):
    from frontend import demo_app as ui
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir(); data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    return ui


def test_golden_readout_warns_when_too_short_for_fwer(tmp_path, monkeypatch):
    """T7-10 WHY（使用者裁決）：所選基準段太短時，第②關要先提示「加強檢查不會開」與需要的長度（精確數字 2,876，
    與測試一致、不四捨五入），並指向「試算」按鈕確認實際判定；但不得把「改用長度優先」當補救（流程紅隊 M3）。
    長度足夠（長度優先 3000 筆）時不出現這個提示。兩種自動建議都要讓使用者選、說明差異。"""
    from health_index.deploy import demo
    ui = _wizard_ui(monkeypatch, tmp_path)
    pv = demo.dataset_preview("tep_tp")
    fig, readout, spec = ui._golden_preview("auto", [0, 600], [], None, pv, 60)
    text = str(readout)
    assert spec == "auto" and "735" in text and "不會開" in text and "2,876" in text and "試算" in text
    assert "長度優先" not in text
    fig, readout, spec = ui._golden_preview("auto_long", [0, 600], [], None, pv, 60)
    assert spec == "auto_long" and "3000" in str(readout) and "不會開" not in str(readout)
    options = {o["value"]: o["label"] for o in ui.app.layout["golden-mode"].options}
    assert "穩定優先" in str(options["auto"]) and "長度優先" in str(options["auto_long"])
    assert "推薦" not in str(options)
    page = str(ui.app.layout["wp2"])
    assert "加強檢查開了也不代表一定能通過驗收" in page and "對照操作紀錄" in page


def test_fwer_preview_matches_build_decision(tmp_path, monkeypatch):
    """T7-15 WHY：第②關「試算加強檢查會不會開」若和建模後的實際判定不同，提示就是誤導（例如 iid 的 tep 只看長度會說
    「不會開」，實際上會開）。試算要走與建模相同的選段、切分與 D1 判定。"""
    from health_index.deploy import acceptance, demo, policy
    snap = policy.snapshot(None)
    for name, spec in (("tep_tp", "auto"), ("tep", "auto")):
        preview = demo.fwer_preview(name, spec, 60, policy=snap)
        _, bundle = acceptance.acceptance_from_dataset(name, golden=demo.golden_arg_from_spec(name, spec), window=60,
                                                       policy=snap, return_bundle=True)
        assert (preview["enabled"], preview["reason_code"]) == (bundle.fwer_rule["enabled"],
                                                                 bundle.fwer_rule["reason_code"]), name
        assert preview["n_fit"] == bundle.fwer_rule["n_fit"] == len(bundle.health._golden_)
    ui = _wizard_ui(monkeypatch, tmp_path)
    monkeypatch.setattr(ui, "ctx", type("C", (), {"triggered_id": "btn-fwer-preview"})())
    text = str(ui._fwer_try(1, "tep_tp", "auto", 60, [], []))
    assert "試算結果" in text and "不會開" in text and "2 段" in text and "門檻 8 段" in text
