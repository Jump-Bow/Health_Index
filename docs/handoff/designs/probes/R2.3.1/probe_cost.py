"""成本探針：取樣間隔中位數與重疊檢查在大資料上的耗時（純 numpy/pandas，不 import 專案）。"""
import time
import numpy as np
import pandas as pd

for n in (14_016, 100_000, 1_000_000):
    ts = pd.Series(pd.date_range("2026-01-01", periods=n, freq="min"))
    rows = np.arange(n)
    t0 = time.perf_counter()
    for _ in range(5):
        d = ts.iloc[rows].diff().dropna().dt.total_seconds().to_numpy()
        dt_h = float(np.median(d[d > 0])) / 3600
    t_dt = (time.perf_counter() - t0) / 5
    a = np.arange(0, n // 2)
    b = np.arange(n // 2, n)
    t0 = time.perf_counter()
    for _ in range(5):
        ov = np.intersect1d(a, b, assume_unique=True).size
    t_ov = (time.perf_counter() - t0) / 5
    print(f"n={n:>9,}: median-interval {t_dt*1000:7.2f} ms, overlap check {t_ov*1000:7.2f} ms (dt_h={dt_h:.4f}, ov={ov})")
