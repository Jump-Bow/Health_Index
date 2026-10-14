"""T7 probe 5: false 'significant' rate on CLEAN comparisons (same distribution) vs reference/comparison length ratio."""
import os, sys, time, warnings, json, functools, builtins, dataclasses
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(S, "ws2")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(S, "models")
print = functools.partial(builtins.print, flush=True)
import health_index
assert os.path.normcase(os.path.abspath(health_index.__file__)).startswith(os.path.normcase(os.path.abspath(os.path.join(S, "repo"))))
import numpy as np
from health_index.config import DEFAULT
from health_index.preprocess.features import detect_steady_segments, segment_drift_view
P = 22
def series(n, phi, seed):
    rng = np.random.default_rng(seed)
    e = rng.normal(size=(n, P))
    x = np.empty_like(e); x[0] = e[0]
    for t in range(1, n):
        x[t] = phi * x[t - 1] + np.sqrt(1 - phi ** 2) * e[t]
    return 50 + 5 * x
res = {}
cols = [f"T{i:02d}" for i in range(P)]
for phi in (0.0, 0.9):
    X = series(40000, phi, 7)
    for ratio in (2, 3, 5, 10):
        nref = 6000; nq = nref // ratio
        g = X[:nref]; q = X[20000:20000 + nq]   # same distribution, later period
        for stats in (None, ["mean", "std", "median"]):
            m_est = P * (6 if stats is None else 3)
            reps = int(np.ceil(m_est / DEFAULT.fwer_alpha))
            cfg = dataclasses.replace(DEFAULT, w_null_reps=reps)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                t0 = time.time()
                v = segment_drift_view(g, q, detect_steady_segments(q, method="trim", config=cfg), cols, stats=stats, config=cfg)
            sig = [c for c in v["cells"] if c["significant_holm"]]
            by = {}
            for c in sig: by[c["stat"]] = by.get(c["stat"], 0) + 1
            band = v["chance_band_z"]
            over = sum(1 for c in v["cells"] if not np.isnan(c["z"]) and abs(c["z"]) > band)
            key = f"phi{phi}_ratio{ratio}_{'6stats' if stats is None else '3stats'}"
            res[key] = dict(sec=round(time.time() - t0, 2), m=v["n_comparisons"], reps=reps, n_sig=len(sig), by_stat=by, over_band=over)
            print(key, res[key])
json.dump(res, open(os.path.join(S, "out", "p5.json"), "w"), indent=1)
