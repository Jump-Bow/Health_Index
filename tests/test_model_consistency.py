"""WHY: a saved model's reference and replay decisions cannot depend on display limits."""
import numpy as np
import pytest

from health_index.deploy import demo
from health_index.deploy.bundle import load
from health_index.deploy.runner import replay_to_file
from health_index.deploy.sources import FrameSource


@pytest.fixture
def built(tmp_path):
    return demo.build_and_save_model("synthetic", golden=(0, 300), models_dir=str(tmp_path),
                                     created_at="2026-09-15", window=60, seed=5)


def test_y_reference_is_frozen_at_training_and_replay_labels_cannot_change_it(built, monkeypatch):
    bundle = load(built["bundle_path"])
    assert bundle.y_reference is not None
    first = demo.score_timeline(built["bundle_path"], "synthetic", seed=5, max_windows=1000, stop_gap_minutes=30)
    original = demo.registry.build
    def changed(*args, **kwargs):
        ds, gt = original(*args, **kwargs)
        gt.golden_mask[:] = False
        gt.golden_mask[-300:] = True
        return ds, gt
    monkeypatch.setattr(demo.registry, "build", changed)
    second = demo.score_timeline(built["bundle_path"], "synthetic", seed=5, max_windows=1000, stop_gap_minutes=30)
    assert first["golden_yhat_mean"] == second["golden_yhat_mean"]
    assert [p["yhat_drift_z"] for p in first["points"]] == [p["yhat_drift_z"] for p in second["points"]]


def test_plot_limit_does_not_skip_scoring_or_change_alarm_count(built):
    full = demo.score_timeline(built["bundle_path"], "synthetic", seed=5, max_windows=1000, stop_gap_minutes=30)
    small = demo.score_timeline(built["bundle_path"], "synthetic", seed=5, max_windows=3, stop_gap_minutes=30)
    assert len(small["points"]) <= 3
    assert small["n_alarms"] == full["n_alarms"]
    assert small["coverage_frac"] == full["coverage_frac"]
    assert small["n_quality_alarms"] == full["n_quality_alarms"]
    assert small["n_quality_unreliable"] == full["n_quality_unreliable"]
    assert not small["persistence_spans_gaps"]


def test_timeline_and_detail_do_not_see_delayed_y(built, monkeypatch):
    original = demo.registry.build
    def delayed(*args, **kwargs):
        ds, gt = original(*args, **kwargs)
        ds.frame["y_available_at"] = ds.frame["timestamp"] + __import__("pandas").Timedelta(days=10)
        return ds, gt
    monkeypatch.setattr(demo.registry, "build", delayed)
    tl = demo.score_timeline(built["bundle_path"], "synthetic", seed=5, stop_gap_minutes=30)
    assert all(p.get("y_actual_mean") is None for p in tl["points"])
    detail = demo.window_detail(built["bundle_path"], "synthetic", 0, 60, compute_fwer=False, seed=5)
    assert detail["soft_sensor"]["n_y_obs"] == 0


def test_replay_checkpoint_is_idempotent_and_rejects_changed_history(built, tmp_path):
    bundle = load(built["bundle_path"])
    ds, gt = demo.registry.build("synthetic", seed=5)
    path = str(tmp_path / "replay.json")
    half = FrameSource(ds.frame.iloc[:600], bundle.x_columns)
    first = replay_to_file(bundle, half, path, compute_fwer=False)
    full = FrameSource(ds.frame, bundle.x_columns)
    second = replay_to_file(bundle, full, path, compute_fwer=False)
    again = replay_to_file(bundle, full, path, compute_fwer=False)
    assert len(first["scores"]) < len(second["scores"]) and second == again
    full.frame.iloc[0, full.frame.columns.get_loc(bundle.x_columns[0])] += 1
    with pytest.raises(ValueError, match="history changed"):
        replay_to_file(bundle, full, path, compute_fwer=False)


def test_registry_saves_the_same_model_that_was_accepted(tmp_path, monkeypatch):
    calls = []
    original = demo.HealthIndex.fit
    def tracked(self, x, *args, **kwargs):
        calls.append(len(x))
        return original(self, x, *args, **kwargs)
    monkeypatch.setattr(demo.HealthIndex, "fit", tracked)
    reg = str(tmp_path / "registry.json")
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at="t")
    result = demo.build_model_for_process(reg, str(tmp_path), p["id"], golden=(0, 300), window=60, at="t")
    assert result["saved"]
    # 期望值改變（2026-10 第三步 3e，使用者裁決 Q1 (e)）：synthetic 選 (0,300) 時基準段外有 4 段已確認正常的資料
    # 可判定，精靈改用整段建模（300 筆全部訓練、誤報只在段外量），原本是前後各半（150 筆）。這條要守的 WHY 不變：
    # 驗收過的模型就是存檔的模型——只擬合一次，存檔前不得再把驗收資料加回去重訓（3e 也不得因加強檢查沒開而再擬合一次）。
    assert result["acceptance"]["fit_plan"]["mode"] == "full"
    assert calls == [300]  # No refit after acceptance.
    assert load(result["build"]["bundle_path"]).training_rows == list(range(300))


def test_noncontiguous_golden_split_uses_selected_row_count():
    from health_index.deploy.acceptance import split_golden_indices
    indices = np.r_[np.arange(100), np.arange(1000, 1300)]
    train, holdout = split_golden_indices(indices, .5)
    assert len(train) == len(holdout) == 200
    assert train[-1] < holdout[0]


def test_late_result_can_reassess_original_window_without_rewriting_original(built, monkeypatch):
    import pandas as pd
    original = demo.registry.build
    def delayed(*args, **kwargs):
        ds, gt = original(*args, **kwargs)
        ds.frame["y_available_at"] = ds.frame["timestamp"] + pd.Timedelta(minutes=60)
        return ds, gt
    monkeypatch.setattr(demo.registry, "build", delayed)
    first = demo.window_detail(built["bundle_path"], "synthetic", 0, 60, seed=5)
    late = demo.window_detail(built["bundle_path"], "synthetic", 0, 60, as_of_cursor=180, seed=5)
    assert first["soft_sensor"]["n_y_obs"] == 0
    assert late["soft_sensor"]["n_y_obs"] > 0 and late["reassessment"]
