"""WHY: missing data must not become green; replay must retain every evaluated window."""
from dataclasses import asdict
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.deploy.alarms import AlarmEvent
from health_index.deploy.runner import RunnerState, poll_once
from health_index.deploy.sources import FrameSource
from health_index.deploy.events import IncidentStore


def _bundle():
    def score(x, **kw):
        return {"alarm": bool(x.mean() > 1), "health_index": .2 if x.mean() > 1 else .9,
                "subscores": {}, "hard_gates": {}, "pvalues": None}
    return SimpleNamespace(config=SimpleNamespace(drift_window=2, drift_persistence_k=2),
                           window=4, compute_fwer=False, x_columns=("a", "b"), product="A", created_at="v1",
                           health=SimpleNamespace(score=score))


def _source(values, cols=("a", "b")):
    return FrameSource(pd.DataFrame(values, columns=cols), cols)


def test_runner_uses_deployed_window_and_rejects_swapped_columns():
    b = _bundle()
    scores, _ = poll_once(b, _source(np.zeros((8, 2))), RunnerState())
    assert [(s.start, s.end) for s in scores] == [(0, 4), (4, 8)]
    with pytest.raises(ValueError, match="column|欄"):
        poll_once(b, _source(np.zeros((8, 2)), ("b", "a")), RunnerState())


def test_invalid_window_breaks_persistence_and_serializes_without_nan():
    values = np.full((12, 2), 5.)
    values[4, 0] = np.nan
    scores, _ = poll_once(_bundle(), _source(values), RunnerState(), window=4)
    assert scores[1].status == "unavailable" and scores[1].health_index is None
    assert scores[1].raw_alarm is None
    assert scores[2].consecutive == 1 and not scores[2].persisted_alarm
    json.dumps([asdict(s) for s in scores], allow_nan=False)


def test_resume_rejects_model_or_policy_change():
    b = _bundle()
    _, state = poll_once(b, _source(np.zeros((4, 2))), RunnerState(), window=4)
    b.created_at = "v2"
    with pytest.raises(ValueError, match="identity|設定|模型"):
        poll_once(b, _source(np.zeros((8, 2))), state, window=4)


def test_sampling_gap_cannot_count_as_consecutive_alarm():
    scores, _ = poll_once(_bundle(), _source(np.full((12, 2), 5.)), RunnerState(), window=2, step=4)
    assert all(s.consecutive == 1 and not s.persisted_alarm for s in scores)


def test_pending_alarm_never_renders_as_normal():
    event = AlarmEvent("A", 0, 4, True, False, 1, .2, {}, [], None, "v1")
    assert "正常" not in event.operator_view()
    assert "待確認" in event.operator_view()


def test_corrupt_history_is_not_replaced(tmp_path):
    path = tmp_path / "events.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError):
        IncidentStore(str(path)).list()
    assert path.read_text(encoding="utf-8") == "{broken"


def test_closed_replay_evidence_is_not_reopened(tmp_path):
    store = IncidentStore(str(tmp_path / "events.json"))
    kwargs = dict(product="A", window=[0, 4], health=.2, confidence=.8, top_cause="a",
                  evidence_id="replay-A-v1-window0", model_version="v1", detected_at="2026-01-01")
    first = store.open_incident(**kwargs)
    store.close(first.id, note="checked", by="engineer")
    again = store.open_incident(**kwargs)
    assert again.id == first.id and again.status == "closed"


def test_active_episode_remembers_every_absorbed_evidence(tmp_path):
    store = IncidentStore(str(tmp_path / "events.json"))
    base = dict(product="A", window=[0, 4], health=.2, confidence=.8, top_cause="a")
    first = store.open_incident(**base, evidence_id="a")
    assert store.open_incident(**base, evidence_id="b").id == first.id
    store.close(first.id, note="checked", by="engineer")
    assert store.open_incident(**base, evidence_id="b").id == first.id


def test_config_change_and_failed_fwer_cannot_appear_healthy():
    bundle = _bundle()
    src = _source(np.zeros((8, 2)))
    _, state = poll_once(bundle, src, RunnerState())
    bundle.config.hi_alarm_threshold = .99
    with pytest.raises(ValueError, match="identity"):
        poll_once(bundle, src, state)
    scores, _ = poll_once(bundle, src, RunnerState(), compute_fwer=True)
    assert all(s.status == "unavailable" and "fwer_unavailable" in s.reasons for s in scores)


def test_overlap_replay_hash_protects_entire_evaluated_window(tmp_path):
    from health_index.deploy.runner import replay_to_file
    path = str(tmp_path / "replay.json")
    replay_to_file(_bundle(), _source(np.zeros((4, 2))), path, window=4, step=2)
    changed = np.zeros((6, 2))
    changed[3, 0] = 5.
    with pytest.raises(ValueError, match="history changed"):
        replay_to_file(_bundle(), _source(changed), path, window=4, step=2)


def test_signal_lifecycle_distinguishes_clear_from_missing_data():
    from health_index.deploy.runner import alarm_episodes
    points = [dict(start=0, end=4, raw_alarm=True, persisted_alarm=False),
              dict(start=4, end=8, raw_alarm=True, persisted_alarm=True),
              dict(start=8, end=12, raw_alarm=False, persisted_alarm=False, status="healthy")]
    episode = alarm_episodes(points)[0]
    assert (episode["start"], episode["confirmed_at"], episode["cleared_at"]) == (0, 8, 12)
    points[-1].update(raw_alarm=None, status="unavailable")
    episode = alarm_episodes(points)[0]
    assert episode["status"] == "interrupted" and episode["cleared_at"] is None


def test_ui_unknown_and_pending_status_are_not_green():
    from frontend import demo_app
    from health_index.deploy.demo import timeline_status
    assert "無法判斷" in timeline_status({"points": [{"status": "unavailable"}], "n_alarms": 0})
    assert "待確認" in timeline_status({"points": [{"raw_alarm": True, "status": "pending"}], "n_alarms": 0})
    demo_app._recolor(.6, [{"start": 0, "end": 4, "health_index": None, "confidence": None,
                           "region": "other", "persisted_alarm": False, "raw_alarm": None,
                           "spe_mean": None, "gsi_mean": None}])


def test_old_severe_incident_does_not_hide_new_milder_evidence(tmp_path, monkeypatch):
    from health_index.deploy import demo
    a = dict(start=0, end=4, health_index=.1, confidence=.8, persisted_alarm=True, evidence_id="a")
    b = dict(start=8, end=12, health_index=.3, confidence=.8, persisted_alarm=True, evidence_id="b")
    timeline = {"product": "A", "model_version": "v1", "all_points": [a]}
    monkeypatch.setattr(demo, "score_timeline", lambda *args, **kwargs: timeline)
    monkeypatch.setattr(demo, "window_detail", lambda *args, **kwargs: {"rbc_ranking": []})
    path = str(tmp_path / "events.json")
    first = demo.ingest_incidents("unused", "A", path, stop_gap_minutes=30)
    IncidentStore(path).close(first["incident_id"], note="resolved", by="engineer")
    timeline["all_points"] = [a, b]
    second = demo.ingest_incidents("unused", "A", path, stop_gap_minutes=30)
    assert second["incident_id"] != first["incident_id"]
    assert not demo.ingest_incidents("unused", "A", path, stop_gap_minutes=30)["opened"]


def test_empty_start_does_not_bind_a_source_before_any_window_is_scored():
    bundle = _bundle()
    scores, state = poll_once(bundle, _source(np.empty((0, 2))), RunnerState())
    assert not scores
    scores, state = poll_once(bundle, _source(np.zeros((4, 2))), state)
    assert len(scores) == 1 and state.cursor == 4


def test_ui_rereading_alarm_retains_summary_without_reopening(tmp_path, monkeypatch):
    from frontend import demo_app
    p = dict(start=0, end=4, health_index=.2, confidence=.8, persisted_alarm=True,
             raw_alarm=True, status="alarm", evidence_id="a", spe_mean=1., gsi_mean=.5, region="other")
    tl = dict(points=[p], all_points=[p], n_alarms=1, model_version="v1")
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *args, **kwargs: tl)
    monkeypatch.setattr(demo_app.demo, "window_detail", lambda *args, **kwargs: {"rbc_ranking": [("temperature", .8)]})
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(tmp_path / "events.json"))
    bundle = {"bundle_path": "unused"}
    first = demo_app._run("results", bundle, "A", 4)[0]
    store = IncidentStore(demo_app._INCIDENTS)
    store.close(store.list()[0]["id"], note="resolved", by="engineer")
    again = demo_app._run("results", bundle, "A", 4)[0]
    assert "最嚴重" in str(first) and "最嚴重" in str(again)
    assert "temperature" in str(again)
    assert len(store.list()) == 1 and store.list()[0]["status"] == "closed"


def test_ui_unavailable_has_no_green_quality_or_status(tmp_path, monkeypatch):
    from frontend import demo_app
    p = dict(start=0, end=4, health_index=None, confidence=None, persisted_alarm=False,
             raw_alarm=None, status="unavailable", spe_mean=None, gsi_mean=None, region="other")
    tl = dict(points=[p], all_points=[p], n_alarms=0, has_y_mapping=True)
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *args, **kwargs: tl)
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(tmp_path / "events.json"))
    status = demo_app._run("results", {"bundle_path": "unused"}, "A", 4)[0]
    assert "預測品質穩定" not in str(status)
    assert "無法判斷" in str(status)
    assert status.children[1].children[0].style["color"] != demo_app._OK


def test_episode_interrupted_by_product_change():
    """WHY（2026-10 P0-8）：換產品不等於異常已解除；not_applicable 窗要把事件標成中斷，不是 cleared。"""
    from health_index.deploy.runner import alarm_episodes
    points = [dict(start=0, end=4, raw_alarm=True, persisted_alarm=False),
              dict(start=4, end=8, raw_alarm=True, persisted_alarm=True),
              dict(start=8, end=12, raw_alarm=None, persisted_alarm=False, status="not_applicable")]
    episode = alarm_episodes(points)[0]
    assert episode["status"] == "interrupted" and episode["cleared_at"] is None


def _pending_line(tmp_path, monkeypatch):
    from frontend import demo_app
    from health_index.deploy import demo
    models = tmp_path / "models"; models.mkdir()
    monkeypatch.setattr(demo_app, "_MODELS_DIR", str(models))
    monkeypatch.setattr(demo_app, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(models / "incidents.json"))
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at="2026-10-07T10:00:00+08:00")
    r = demo.build_model_for_process(reg, str(models), p["id"], golden=(0, 300), window=60,
                                     at="2026-10-07T10:00:00+08:00")
    p_ = dict(start=0, end=4, health_index=.2, confidence=.8, persisted_alarm=True,
              raw_alarm=True, status="alarm", evidence_id="a", spe_mean=1., gsi_mean=.5, region="other")
    tl = dict(points=[p_], all_points=[p_], n_alarms=1, model_version="v1")
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *args, **kwargs: tl)
    monkeypatch.setattr(demo_app.demo, "window_detail", lambda *args, **kwargs: {"rbc_ranking": [("temperature", .8)]})
    bundle = {"bundle_path": str(models / r["model"]["path"]), "dataset": "synthetic", "process_id": p["id"],
              "display_name": "A", "model_id": r["model"]["id"]}
    return demo_app, reg, bundle


def test_pending_replay_opens_no_incidents(tmp_path, monkeypatch):
    """T6-7 WHY（D2）：待啟用版本可以回播歷史資料看表現（第⑤關），但它不是現役；若回播時照常開事件，
    沒通過啟用關卡的模型就會產生正式待辦。事件檔要一個位元組都不變，畫面要寫明這是尚未啟用的版本。"""
    ui, reg, bundle = _pending_line(tmp_path, monkeypatch)
    status = str(ui._run("results", bundle, "A", 4)[0])
    assert "這是尚未啟用的版本 v1：只回播歷史資料，不建立事件" in status
    assert not (tmp_path / "models" / "incidents.json").exists()


def test_unknown_or_activated_bundle_keeps_existing_event_behavior(tmp_path, monkeypatch):
    """T6-7b WHY（相容紅隊 M3）：擋事件的判定只能對到「registry 中 pending_activation 為 True 的紀錄」。若擴大成
    「找不到紀錄就不開事件」，舊的、沒帶 model_id 的回播與已啟用的版本都會悄悄失去事件。對不到紀錄、或同一版本
    啟用之後，要照常開事件。"""
    from health_index.deploy import demo
    ui, reg, bundle = _pending_line(tmp_path, monkeypatch)
    unknown = {**bundle, "model_id": None, "bundle_path": str(tmp_path / "models" / "someone_else.joblib")}
    ui._run("results", unknown, "A", 4)
    assert len(IncidentStore(ui._INCIDENTS).list()) == 1
    IncidentStore(ui._INCIDENTS).close(IncidentStore(ui._INCIDENTS).list()[0]["id"], note="ok", by="engineer")
    data = tmp_path / "ws"; data.mkdir()
    demo.activate_model_for_process(reg, ui._MODELS_DIR, str(data), bundle["model_id"], by="王工", at="2026-10-07T11:00:00+08:00")
    monkeypatch.setattr(ui, "_INCIDENTS", str(tmp_path / "models" / "incidents_after.json"))
    status = str(ui._run("results", bundle, "A", 4)[0])
    assert "尚未啟用" not in status and "最嚴重" in status
    assert len(IncidentStore(ui._INCIDENTS).list()) == 1  # 已啟用的同一版本：照常開事件
