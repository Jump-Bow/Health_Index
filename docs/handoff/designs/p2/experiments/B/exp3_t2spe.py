"""exp3: what drives the remaining T2/SPE false flags on normal IndPenSim batches; candidate limits.

Breakdown T2 vs SPE; MSPC k vs reduced dimension r (SPE degenerate when k == r);
candidate T2 limit for a NEW observation, F-based (Nomikos & MacGregor 1995 Technometrics 37(1):41-59, listed VERIFIED
in docs/literature_crossref.md row 4/5; the exact formula used here is the textbook new-observation form
A(n^2-1)/(n(n-A)) F_{A,n-A}(1-alpha) -- formula text NOT re-verified against the paper in this session: NOT VERIFIED).
"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
from scipy import stats as sst
sys.path.insert(0, HERE)
import pen_bridge as pb
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.preprocess.batch_features import batch_indicator_matrix

FR, XC, INFO = pb.frame(slot=False)
X, spans, Y = pb.batch_matrix(FR, XC)
xs = batch_indicator_matrix(X, spans, list(XC), stats=("mean", "std"), trim_frac=0.05)
cols = [c for c in xs.columns if c not in ("batch", "start", "end", "len")]
XS = xs[cols].to_numpy(float)
ALPHA = 0.01


def ev(gidx, tidx):
    m = fit_batch_model(XS[gidx], Y[gidx], columns=cols)
    Z = m._mspc_space(m._kept(XS[tidx]))
    t2, spe = m.mspc_.t2(Z), m.mspc_.spe(Z)
    n, A = len(gidx), m.mspc_.k_
    f_lim = A * (n * n - 1) / (n * (n - A)) * sst.f.ppf(1 - ALPHA, A, n - A) if n > A else np.inf
    sc = score_batches(m, XS[tidx])
    yr = np.array([not b["yhat_in_range"] for b in sc["batches"]])
    return dict(k=int(A), r=int(m.r_), dimZ=int(Z.shape[1]), spe_lim=float(m.mspc_.spe_lim_), spe_max_test=float(spe.max()),
                t2_lim=float(m.mspc_.t2_lim_), t2_F=float(f_lim),
                t2_over=int((t2 > m.mspc_.t2_lim_).sum()), spe_over=int((spe > m.mspc_.spe_lim_).sum()),
                t2F_over=int((t2 > f_lim).sum()), yrange_out=int(yr.sum()),
                flag_F_yr=int(((t2 > f_lim) | yr).sum()),
                flag_F_spe_yr=int(((t2 > f_lim) | (spe > m.mspc_.spe_lim_) | yr).sum()))


res = {}
g = np.arange(20)
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    res[name] = ev(g, np.arange(a - 1, b))
rng = np.random.default_rng(20261010)
agg = {}
for s in range(30):
    perm = rng.permutation(30)
    e = ev(np.sort(perm[:20]), np.sort(perm[20:]))
    for k, v in e.items():
        if k.endswith("over") or k.startswith("flag") or k == "yrange_out":
            agg[k] = agg.get(k, 0) + v
res["random30_splits_of_1_30(300 tests)"] = agg
json.dump(res, open(os.path.join(HERE, "exp3_t2spe.json"), "w"), indent=1)
print(json.dumps(res, indent=1))
