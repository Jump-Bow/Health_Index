"""exp8: replace the degenerate in-Z SPE by the SPE of X* against the r-dim reduction subspace (what the pre-projection
throws away), so correlation-breaking shifts outside the kept subspace are still seen once the noisy pinv leverage is
gone. Limits tried: in-sample 99 % quantile ("ins"), leave-one-out max ("loo"), Box g*chi2 from in-sample moments ("box",
Nomikos & MacGregor 1995 style -- formula NOT VERIFIED this session).

Packages (on top of exp4):
 Q1 = T2(in-sample) | SPE_X(loo) | lev_score | Yrange
 Q2 = T2(F)         | SPE_X(loo) | lev_score | Yrange
 Q1b/Q2b same with SPE_X(box);  Q1c/Q2c with SPE_X(ins)
Datasets: IndPenSim (golden 1-20; 21-30 / 31-60 / 61-90 / 91-100; 30 random 20/10 splits of 1-30),
synthetic hetero (n=20, p=44, latent 4, per-feature noise geomspace(0.003,1)), 200 normal + 20 shifted (+4 on 4
low-noise features = correlation break) x 5 seeds.
"""
import os, sys, io, json, contextlib
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
from scipy import stats as sst
sys.path.insert(0, HERE)
os.chdir(r"D:/奇美/PIMS資料分析")  # TEP relative path inside exp4 import; read-only
with contextlib.redirect_stdout(io.StringIO()):
    import exp4_candidates as e4
from health_index.batch_avm.mapping import fit_batch_model


def spe_x(m, X):
    """residual of standardized kept X* outside the reduction subspace (or outside the MSPC k PCs if not reduced)."""
    Xk = m._kept(X)
    if m.reduce_V_ is not None:
        xs = (Xk - m.red_mean_) / m.red_std_
        V = m.reduce_V_
    else:
        xs = (Xk - m.mspc_.mean_) / m.mspc_.std_
        V = m.mspc_.P_k_
    r = xs - xs @ V @ V.T
    return (r ** 2).sum(axis=1)


def spe_limits(Xg, yg, cols):
    m = fit_batch_model(Xg, yg, columns=cols)
    ins = spe_x(m, Xg)
    loo = []
    for i in range(len(Xg)):
        k = np.arange(len(Xg)) != i
        mi = fit_batch_model(Xg[k], yg[k], columns=cols)
        loo.append(float(spe_x(mi, Xg[i:i + 1])[0]))
    mu, var = ins.mean(), ins.var(ddof=1)
    g, h = var / (2 * mu), 2 * mu * mu / var
    return m, dict(ins=float(np.quantile(ins, 0.99)), loo=float(max(loo)), box=float(g * sst.chi2.ppf(0.99, h)))


def flags(m, lim, Xg, Xt):
    _c, d = e4.packages(m, Xg, Xt)
    s = spe_x(m, Xt)
    t2i = np.array([x["t2_insample_over"] for x in d]); t2f = np.array([x["t2_F_over"] for x in d])
    lev = np.array([x["lev_over"] for x in d]); yr = np.array([x["yr_out"] for x in d])
    out = {}
    for tag, key in (("", "loo"), ("b", "box"), ("c", "ins")):
        sp = s > lim[key]
        out["Q1" + tag] = int((t2i | sp | lev | yr).sum())
        out["Q2" + tag] = int((t2f | sp | lev | yr).sum())
        out["SPEX_" + key] = int(sp.sum())
    out["P0"], out["P1"], out["P2"] = _c["P0"], _c["P1"], _c["P2"]
    return out


res = {"indpensim": {}, "synthetic_hetero": {}}
g = np.arange(20)
m, lim = spe_limits(e4.XS[g], e4.Y[g], e4.cols)
res["indpensim"]["limits"] = lim
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    res["indpensim"][name] = flags(m, lim, e4.XS[g], e4.XS[a - 1:b])
rng = np.random.default_rng(20261010)
agg = {}
for s in range(30):
    perm = rng.permutation(30)
    gg, tt = np.sort(perm[:20]), np.sort(perm[20:])
    mm, ll = spe_limits(e4.XS[gg], e4.Y[gg], e4.cols)
    for k, v in flags(mm, ll, e4.XS[gg], e4.XS[tt]).items():
        agg[k] = agg.get(k, 0) + v
res["indpensim"]["random30_splits(300)"] = agg


def gen(n, seed, p=44, shift=0.0):
    rng = np.random.default_rng(seed)
    L = np.random.default_rng(99).normal(size=(4, p)); w = np.random.default_rng(98).normal(size=4)
    Z = rng.normal(size=(n, 4))
    X = Z @ L + np.geomspace(0.003, 1.0, p) * rng.normal(size=(n, p))
    X[:, :4] += shift
    return X, Z @ w + 0.2 * rng.normal(size=n)


cols = [f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(44)]
aggn, aggf = {}, {}
for seed in range(5):
    Xg, yg = gen(20, seed)
    m, lim = spe_limits(Xg, yg, cols)
    for k, v in flags(m, lim, Xg, gen(200, 100 + seed)[0]).items():
        aggn[k] = aggn.get(k, 0) + v
    for k, v in flags(m, lim, Xg, gen(20, 200 + seed, shift=4.0)[0]).items():
        aggf[k] = aggf.get(k, 0) + v
res["synthetic_hetero"] = {"normal(1000)": aggn, "shifted(100)": aggf}
json.dump(res, open(os.path.join(HERE, "exp8_spe_xspace.json"), "w"), indent=1)
print("EXP8", json.dumps(res, indent=1))
