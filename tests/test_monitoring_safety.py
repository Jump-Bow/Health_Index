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


def test_old_severe_incident_does_not_hide_new_milder_evidence(tmp_path):
    """WHY：已關的嚴重舊案不能把之後另一段較輕的持續異常吞掉（舊做法用證據編號判斷「看過沒」）。
    期望值改變（P1-M3）：原本經 demo.ingest_incidents（舊 open_incident／unseen_windows 開案路徑，已移除，正式待辦
    只由自動監控開）測；改用自動監控同一套「每窗分數 → 期間 → upsert_episode」（demo.incident_plans）。
    第二段被正常窗隔開＝另一件；同樣的資料再看一次，不再多開。"""
    from health_index.deploy import demo

    def pt(i, raw, persisted, h):
        return dict(start=i * 4, end=i * 4 + 4, start_ts=None, end_ts=None, status="ok", new_segment=False,
                    raw_alarm=raw, persisted_alarm=persisted, health_index=h, confidence=.8, evidence_id=f"e{i}")
    a = [pt(0, True, False, .1), pt(1, True, True, .1), pt(2, False, False, .9)]
    b = [pt(3, True, False, .3), pt(4, True, True, .3)]
    path = str(tmp_path / "events.json")
    store = IncidentStore(path)
    line = {"id": "A", "created_at": "2026-01-01T00:00:00+08:00", "display_name": "A"}

    def upsert(points):
        out = []
        for plan in demo.incident_plans(points, key="static|e1", evidence={"model_version": "v1"},
                                        detail=lambda w: {"top_cause": "T", "top_contributors": [],
                                                          "n_layers_consistent": 0, "direction": None},
                                        until_ts=None, until_row=points[-1]["end"], kinds=("process",)):
            plan.pop("kind")
            out.append(store.upsert_episode(line=line, kind="process", source_mode="static", **plan))
        return out
    [(first, _)] = upsert(a)
    store.close(first["id"], note="resolved", by="engineer")
    outcomes = upsert(a + b)
    # 第一段只是證據的「已讀到的資料範圍」變長（併入、不重開、沒有紅框）；第二段另開一件
    assert [o for _, o in outcomes] == ["merged", "created"] and outcomes[1][0]["id"] != first["id"]
    assert outcomes[0][0]["status"] == "closed" and outcomes[0][0]["after_close"]["count"] == 0
    assert [o for _, o in upsert(a + b)] == ["unchanged", "unchanged"]


def test_empty_start_does_not_bind_a_source_before_any_window_is_scored():
    bundle = _bundle()
    scores, state = poll_once(bundle, _source(np.empty((0, 2))), RunnerState())
    assert not scores
    scores, state = poll_once(bundle, _source(np.zeros((4, 2))), state)
    assert len(scores) == 1 and state.cursor == 4


def test_ui_rereading_alarm_retains_summary_without_reopening(tmp_path, monkeypatch):
    """WHY：重新整理異常證據頁時，最嚴重窗的摘要與主因要一樣看得到。
    期望值改變（P1-M3，lifecycle §6.3.1-5）：原本頁面看一次就開一件、關案後重看不重開；批次 3 起頁面一律不開案
    （待辦只由自動監控開），所以重看兩次事件檔都不存在。"""
    from frontend import demo_app
    p = dict(start=0, end=4, health_index=.2, confidence=.8, persisted_alarm=True,
             raw_alarm=True, status="alarm", evidence_id="a", spe_mean=1., gsi_mean=.5, region="other")
    tl = dict(points=[p], all_points=[p], n_alarms=1, model_version="v1")
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *args, **kwargs: tl)
    monkeypatch.setattr(demo_app.demo, "window_detail", lambda *args, **kwargs: {"rbc_ranking": [("temperature", .8)]})
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(tmp_path / "events.json"))
    bundle = {"bundle_path": "unused"}
    first = demo_app._run("results", bundle, "A", 4)[0]
    again = demo_app._run("results", bundle, "A", 4)[0]
    assert "最嚴重" in str(first) and "最嚴重" in str(again)
    assert "temperature" in str(again)
    assert not (tmp_path / "events.json").exists()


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
    """T6-7b WHY（相容紅隊 M3）：擋事件的判定只能對到「registry 中 pending_activation 為 True 的紀錄」，已啟用的版本
    要照常開事件。期望值改變（P1-M3）：開案改由自動監控（頁面一律不開案）；自動監控只用現役模型——待啟用時不開、
    同一版本啟用之後照常開。頁面對不到紀錄的舊回播，畫面照常顯示、不加「尚未啟用」。"""
    from health_index.deploy import demo, monitor
    ui, reg, bundle = _pending_line(tmp_path, monkeypatch)
    data = tmp_path / "ws"; data.mkdir()
    unknown = {**bundle, "model_id": None, "bundle_path": str(tmp_path / "models" / "someone_else.joblib")}
    status_unknown = str(ui._run("results", unknown, "A", 4)[0])
    assert "尚未啟用" not in status_unknown and not (tmp_path / "models" / "incidents.json").exists()
    assert monitor.run_once(ui._MODELS_DIR, str(data), now="2026-10-07T10:30:00+08:00").exit_code == 0
    assert IncidentStore(ui._INCIDENTS).list() == []  # 只有待啟用版本：自動監控不評分、不開案
    demo.activate_model_for_process(reg, ui._MODELS_DIR, str(data), bundle["model_id"], by="王工", at="2026-10-07T11:00:00+08:00")
    status = str(ui._run("results", bundle, "A", 4)[0])
    assert "尚未啟用" not in status and "最嚴重" in status
    assert monitor.run_once(ui._MODELS_DIR, str(data), now="2026-10-07T11:30:00+08:00").exit_code == 0
    assert len(IncidentStore(ui._INCIDENTS).list()) == 1  # 已啟用的同一版本：照常開事件
