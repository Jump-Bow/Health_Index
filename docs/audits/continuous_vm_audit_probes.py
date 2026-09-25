"""Read-only characterization probes for the continuous-VM architecture audit.

These assertions reproduce current limitations; passing is evidence of the
limitation, not a production acceptance result. No source data is modified.
Run explicitly with: python -m pytest -q -s docs/audits/continuous_vm_audit_probes.py
The filename deliberately avoids pytest's default test discovery patterns.
"""

import json

import numpy as np
import pandas as pd
import pytest

from health_index.adapters.dataframe import from_frame
from health_index.batch_avm.selection import cut_batches
from health_index.deploy.sources import FrameSource
from health_index.preprocess.batch_features import batch_indicator_matrix


def _record(case, **evidence):
    print(json.dumps({"case": case, **evidence}, ensure_ascii=True))


def test_y_arrival_ignores_supplied_timestamp():
    frame = pd.DataFrame({
        "x": [1.0, 2.0], "y": [7.0, np.nan],
        "arrived": pd.to_datetime(["2026-09-10", None]),
    })
    source = FrameSource(frame, ["x"], y_value="y", y_timestamp="arrived")
    arrivals = source.y_arrivals_until(1)
    frame.loc[0, "arrived"] = pd.Timestamp("2099-01-01")
    later = FrameSource(frame, ["x"], y_value="y", y_timestamp="arrived")
    assert later.y_arrivals_until(1) == arrivals == [(0, 7.0)]
    _record("y_timestamp_not_used", arrivals=arrivals, changed_timestamp="2099-01-01")


def test_fixed_bucket_can_cross_grade_boundary():
    frame = pd.DataFrame({
        "timestamp": pd.date_range("2026-09-09", periods=4, freq="min"),
        "grade_label": ["A", "A", "B", "B"],
        "x": [1.0, 1.0, 2.0, 2.0], "y_value": [0.0, 0.0, 10.0, 10.0],
    })
    result = cut_batches(frame, ["x"], batch_minutes=4)
    assert result["spans"] == [(0, 4)]
    assert result["y"].tolist() == [5.0]
    _record("mixed_grade_pseudo_batch", spans=result["spans"], batch_y=result["y"].tolist())


def test_optional_median_imputation_changes_past_when_future_changes():
    original = pd.DataFrame({"x": [1.0, np.nan, 2.0, 3.0]})
    changed = pd.DataFrame({"x": [1.0, np.nan, 100.0, 200.0]})
    with pytest.warns(RuntimeWarning):
        ds1, _ = from_frame(original, x_columns=["x"], golden=(0, 2), impute="median")
    with pytest.warns(RuntimeWarning):
        ds2, _ = from_frame(changed, x_columns=["x"], golden=(0, 2), impute="median")
    past1, past2 = float(ds1.frame.loc[1, "x"]), float(ds2.frame.loc[1, "x"])
    assert past1 == 2.0 and past2 == 100.0
    _record("future_suffix_changes_past_imputation", before=past1, after=past2)


def test_marginal_aggregation_loses_within_window_correlation():
    normal = np.array([[1., 2.], [2., 4.], [3., 6.], [4., 8.]])
    changed = normal.copy()
    changed[:, 1] = changed[::-1, 1]
    a = batch_indicator_matrix(normal, [(0, 4)], ["x1", "x2"], trim_frac=0)
    b = batch_indicator_matrix(changed, [(0, 4)], ["x1", "x2"], trim_frac=0)
    np.testing.assert_allclose(a.to_numpy(), b.to_numpy())
    r1, r2 = float(np.corrcoef(normal.T)[0, 1]), float(np.corrcoef(changed.T)[0, 1])
    assert r1 > 0.999 and r2 < -0.999
    _record("identical_xstar_opposite_correlation", xstar_identical=True, correlation_before=r1,
            correlation_after=r2)


def test_raw_contract_accepts_unsorted_duplicate_timestamps():
    frame = pd.DataFrame({"x": [1., 2., 3.], "time": pd.to_datetime([
        "2026-09-09 00:02", "2026-09-09 00:01", "2026-09-09 00:01"
    ])})
    dataset, _ = from_frame(frame, x_columns=["x"], timestamp="time", golden=(0, 2))
    ts = dataset.frame["timestamp"]
    assert ts.duplicated().any() and not ts.is_monotonic_increasing
    _record("raw_contract_accepts_duplicate_unsorted_time", duplicate=True, sorted=False)


def test_wizard_quality_step_is_advisory():
    from frontend.batch_wizard import guard_next
    next_step, message = guard_next(6, {})
    assert (next_step, message) == (7, "")
    _record("quality_step_does_not_block_build", next_step=next_step, message=message)
