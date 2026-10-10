"""exp6: would adding the L5 DTW trajectory signal to the batch result help? Union of package P1 / P2 (exp4) with
BatchDTW (repo defaults) fitted on the same golden batches, same 22 online X. IndPenSim only.
"""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
sys.path.insert(0, HERE)
import pen_bridge as pb
import exp4_candidates as e4  # re-runs exp4 at import (prints); acceptable for a scratch experiment
from health_index.detectors.batch_dtw import BatchDTW
from health_index.batch_avm.mapping import fit_batch_model

traj = [e4.X[s:e] for s, e in e4.spans]


def run(gidx, tidx):
    m = fit_batch_model(e4.XS[gidx], e4.Y[gidx], columns=e4.cols)
    _c, d = e4.packages(m, e4.XS[gidx], e4.XS[tidx])
    p1 = np.array([x["t2_insample_over"] or x["lev_over"] or x["yr_out"] for x in d])
    p2 = np.array([x["t2_F_over"] or x["lev_over"] or x["yr_out"] for x in d])
    det = BatchDTW().fit([traj[i] for i in gidx])
    dt = np.array([det.score(traj[i]) > det.threshold_ for i in tidx])
    return dict(P1=int(p1.sum()), P2=int(p2.sum()), DTW=int(dt.sum()), P1_or_DTW=int((p1 | dt).sum()),
                P2_or_DTW=int((p2 | dt).sum()))


res = {}
g = np.arange(20)
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    res[name] = run(g, np.arange(a - 1, b))
rng = np.random.default_rng(20261010)
agg = {}
t0 = time.perf_counter()
for s in range(30):
    perm = rng.permutation(30)
    r = run(np.sort(perm[:20]), np.sort(perm[20:]))
    for k, v in r.items():
        agg[k] = agg.get(k, 0) + v
res["random30_splits_of_1_30(300 tests)"] = agg
res["random_splits_elapsed_s"] = round(time.perf_counter() - t0, 1)
json.dump(res, open(os.path.join(HERE, "exp6_union_dtw.json"), "w"), indent=1)
print("EXP6", json.dumps(res, indent=1))
