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
