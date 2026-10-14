"""score_timeline 不開 profiler 的耗時拆解；y_values_asof 向量化原型是否逐位相同（只在本腳本 monkeypatch，不改程式）。"""
import os, sys, time, json, pickle
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
import numpy as np
from health_index.deploy import demo, policy, sources, runner
from health_index.deploy.assets import AssetStore
from health_index.preprocess.temporal import time_index, same_clock

ds_name = sys.argv[1]
store = AssetStore(REG)
p = next(x for x in store.list_processes() if x["dataset"] == ds_name)
cur = store.current_model(p["id"])
eff = policy.resolve(DATA, "stop_gap_minutes", policy.line_ref(p))
bp = os.path.join(MODELS, cur["path"])

acc = {"y": 0.0, "n": 0, "replay": 0.0}
orig_y = sources.FrameSource.y_values_asof
orig_rr = demo.run_replay
def timed_y(self, cursor, *, as_of=None):
    t = time.perf_counter(); r = orig_y(self, cursor, as_of=as_of); acc["y"] += time.perf_counter() - t; acc["n"] += 1; return r
def timed_rr(*a, **k):
    t = time.perf_counter(); r = orig_rr(*a, **k); acc["replay"] += time.perf_counter() - t; return r

def vec_arrivals(self, cursor, *, as_of=None):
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
    ok = np.isfinite(yv[:limit])
    if self._available is not None and limit:
        ok &= np.asarray(self._available[:limit] <= cutoff)
    return [(int(i), float(yv[i])) for i in np.flatnonzero(ok)]

def run(label):
    acc.update(y=0.0, n=0, replay=0.0)
    t = time.perf_counter()
    tl = demo.score_timeline(bp, ds_name, window=None, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"],
                             line_name=p["display_name"], acceptance=cur.get("acceptance"), activation_mode=cur.get("activation_mode"))
    dt = time.perf_counter() - t
    print(f"[time] {label}: total {dt:.2f}s; run_replay {acc['replay']:.2f}s; y_values_asof {acc['y']:.2f}s over {acc['n']} calls; other {dt-acc['replay']-acc['y']:.2f}s", flush=True)
    return tl

sources.FrameSource.y_values_asof = timed_y
demo.run_replay = timed_rr
tl_a = run("original")
sources.FrameSource.y_arrivals_until = vec_arrivals
tl_b = run("vectorized y_arrivals_until")
ja = json.dumps(tl_a, sort_keys=True, default=repr); jb = json.dumps(tl_b, sort_keys=True, default=repr)
print("identical(json repr):", ja == jb, "pickle-equal:", pickle.dumps(tl_a) == pickle.dumps(tl_b))
# 第二次同樣輸入：確定性（同程序重算逐位相同）
tl_c = run("vectorized again")
print("deterministic rerun identical:", json.dumps(tl_c, sort_keys=True, default=repr) == jb)
