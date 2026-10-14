"""P3-7-a 設計版（只比有化驗值的列）在「化驗值晚到」時是否與 HEAD 逐列寫法逐位相同（ccpp；只在本腳本 monkeypatch）。"""
import os, sys, pickle, time
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "run", "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "run", "models")
assert "P3-7-rev" in os.environ["HEALTH_INDEX_DATA_DIR"] and "P3-7-rev" in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path[:0] = [os.path.join(HERE, "repo", "src"), os.path.join(HERE, "repo")]
os.chdir(os.path.join(HERE, "repo"))
import numpy as np, pandas as pd
from health_index.deploy import demo, sources
from health_index.preprocess.temporal import time_index, same_clock
assert os.path.realpath(demo.__file__).startswith(os.path.realpath(os.path.join(HERE, "repo")))
MODEL = os.path.join(os.environ["HEALTH_INDEX_MODELS_DIR"], "ccpp__v3.joblib")
orig_build, orig_arr = demo.registry.build, sources.FrameSource.y_arrivals_until

def design_arrivals(self, cursor, *, as_of=None):
    if self._y_value is None or self._y_value not in self.frame.columns:
        return []
    yv = self.frame[self._y_value].to_numpy(dtype=float)
    limit = max(0, min(cursor, len(yv)))
    cutoff = self._clock[limit - 1] if self._clock is not None and limit else None
    if as_of is not None:
        if self._clock is None:
            raise ValueError("timestamp is required for an explicit as_of time")
        clock = time_index([as_of], name="as_of", ordered=True)
        same_clock(self._clock, clock)
        if cutoff is not None and clock[0] < cutoff:
            raise ValueError("as_of cannot precede the requested process window")
        cutoff = clock[0]
    rows = np.flatnonzero(np.isfinite(yv[:limit]))
    if self._available is not None and rows.size:
        rows = rows[np.asarray(self._available[rows] <= cutoff)]
    return [(int(i), float(yv[i])) for i in rows]

for minutes in (60, 240):
    def delayed(*a, **k):
        ds, gt = orig_build(*a, **k)
        ds.frame["y_available_at"] = ds.frame["timestamp"] + pd.Timedelta(minutes=minutes)
        return ds, gt
    demo.registry.build = delayed
    out = {}
    for label, impl in (("head", orig_arr), ("design", design_arrivals)):
        sources.FrameSource.y_arrivals_until = impl
        t = time.perf_counter()
        tl = demo.score_timeline(MODEL, "ccpp", stop_gap_minutes=240)
        wd = demo.window_detail(MODEL, "ccpp", 600, 600 + 60, compute_fwer=False)
        out[label] = (pickle.dumps(tl), pickle.dumps(wd), time.perf_counter() - t,
                      sum(1 for p in tl["all_points"] if p.get("y_observed")), len(tl["all_points"]))
    h, d = out["head"], out["design"]
    print(f"delay {minutes} min: timeline bytes equal={h[0]==d[0]} detail bytes equal={h[1]==d[1]} "
          f"head {h[2]:.1f}s design {d[2]:.1f}s; windows with Y observed {h[3]}/{h[4]}")
demo.registry.build, sources.FrameSource.y_arrivals_until = orig_build, orig_arr
# 對照：晚到確實改變了結果（整批分支真的有排除列，不是空轉）
base = pickle.loads(pickle.dumps(demo.score_timeline(MODEL, "ccpp", stop_gap_minutes=240)))
def delayed240(*a, **k):
    ds, gt = orig_build(*a, **k)
    ds.frame["y_available_at"] = ds.frame["timestamp"] + pd.Timedelta(minutes=240)
    return ds, gt
demo.registry.build = delayed240
sources.FrameSource.y_arrivals_until = design_arrivals
dl = demo.score_timeline(MODEL, "ccpp", stop_gap_minutes=240)
diff = sum(1 for a, b in zip(base["all_points"], dl["all_points"]) if a.get("y_actual_mean") != b.get("y_actual_mean"))
print("windows whose y_actual_mean changed by 240-min delay:", diff, "/", len(dl["all_points"]))
