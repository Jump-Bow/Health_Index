"""Boundary time checks; sample time and result availability are distinct.

Naive clocks remain naive. Aware clocks are normalized to UTC; mixing the two
is rejected rather than silently assuming a plant timezone.
"""
from __future__ import annotations

import pandas as pd


def time_index(values, *, name: str, ordered: bool = False) -> pd.DatetimeIndex:
    stamps = [pd.Timestamp(v) for v in values]
    awareness = {t.tzinfo is not None for t in stamps if not pd.isna(t)}
    if len(awareness) > 1:
        raise ValueError(f"{name}: mixed naive/aware timestamps")
    result = pd.DatetimeIndex(pd.to_datetime(stamps, utc=True if True in awareness else False))
    if ordered and (result.hasnans or not result.is_unique or not result.is_monotonic_increasing):
        raise ValueError(f"{name}: timestamp must be non-null, unique and increasing")
    return result


def same_clock(left: pd.DatetimeIndex, right: pd.DatetimeIndex) -> None:
    if not right.isna().all() and (left.tz is None) != (right.tz is None):
        raise ValueError("timestamp: sample and availability must use the same timezone convention")
