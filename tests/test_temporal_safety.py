"""WHY: hindsight must not change what a historical monitoring window could know."""

import numpy as np
import pandas as pd
import pytest

from health_index.adapters.dataframe import from_frame
from health_index.deploy.sources import FrameSource


def test_lab_result_waits_for_availability_but_keeps_sample_row():
    ts = pd.date_range("2026-01-01", periods=5, freq="h")
    frame = pd.DataFrame({"timestamp": ts, "x": range(5), "y": [10., np.nan, 20., np.nan, np.nan],
                          "sample": [ts[0], pd.NaT, ts[2], pd.NaT, pd.NaT],
                          "available": [ts[3], pd.NaT, ts[2], pd.NaT, pd.NaT]})
    src = FrameSource(frame, ["x"], y_value="y", y_timestamp="sample", y_available_at="available")
    assert src.y_arrivals_until(2) == []
    assert src.y_arrivals_until(3) == [(2, 20.)]
    assert src.y_arrivals_until(4) == [(0, 10.), (2, 20.)]


@pytest.mark.parametrize("times", [["2026-01-02", "2026-01-01"], ["2026-01-01"] * 2])
def test_ambiguous_process_order_rejected_before_replay(times):
    with pytest.raises(ValueError, match="timestamp"):
        FrameSource(pd.DataFrame({"timestamp": pd.to_datetime(times), "x": [1., 2.]}), ["x"])


def test_future_sample_timestamp_is_not_visible_early():
    src = FrameSource(pd.DataFrame({"timestamp": pd.date_range("2026", periods=2),
                                   "sample": pd.to_datetime(["2099-01-01", None]),
                                   "x": [1., 2.], "y": [3., np.nan]}),
                      ["x"], y_value="y", y_timestamp="sample")
    assert src.y_arrivals_until(1) == []


def test_leading_gap_never_backfilled_from_future():
    with pytest.raises(ValueError, match="首|leading"):
        from_frame(pd.DataFrame({"x": [np.nan, 2., 3.]}), x_columns=["x"], golden=.5, impute="ffill")


def test_median_requires_explicit_training_reference_and_ignores_test_tail():
    reference = pd.DataFrame({"x": [1., 3., 5.]})
    raw = pd.DataFrame({"x": [np.nan, 2., 100., 200.]})
    with pytest.raises(ValueError, match="reference"):
        from_frame(raw, x_columns=["x"], golden=.5, impute="median")
    with pytest.warns(RuntimeWarning, match="填補"):
        first, _ = from_frame(raw, x_columns=["x"], golden=.5, impute="median", impute_reference=reference)
    raw.iloc[2:] = 1e9
    with pytest.warns(RuntimeWarning, match="填補"):
        second, _ = from_frame(raw, x_columns=["x"], golden=.5, impute="median", impute_reference=reference)
    assert first.frame.x.iloc[0] == second.frame.x.iloc[0] == 3.


def test_adapter_preserves_sample_and_availability_as_distinct_utc_times():
    raw = pd.DataFrame({"t": pd.date_range("2026", periods=3, freq="h", tz="Asia/Taipei"),
                        "x": [1., 2., 3.], "y": [5., np.nan, np.nan]})
    raw["reported"] = [raw.t.iloc[2], pd.NaT, pd.NaT]
    ds, _ = from_frame(raw, x_columns=["x"], timestamp="t", y_value="y",
                       y_available_at="reported", golden=.5)
    src = FrameSource(ds.frame, ["x"], y_value="y_value", y_timestamp="y_timestamp")
    assert src.y_arrivals_until(1) == []
    assert src.y_arrivals_until(3) == [(0, 5.)]


def test_lab_can_arrive_after_x_recording_stops_without_inventing_x_rows():
    frame = pd.DataFrame({"timestamp": pd.date_range("2026", periods=2, freq="h"), "x": [1., 2.],
                          "y": [5., np.nan], "available": pd.to_datetime(["2026-01-01 04:00", None])})
    src = FrameSource(frame, ["x"], y_value="y", y_available_at="available")
    assert src.y_arrivals_until(2) == []
    assert src.y_arrivals_until(2, as_of="2026-01-01 04:00") == [(0, 5.)]
