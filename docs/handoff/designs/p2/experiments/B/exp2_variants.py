"""exp2: candidate fixes for normal-batch false flags on IndPenSim (design B, P2-4). Repo code untouched; variants are
computed here on top of the repo's fit_batch_model / score_batches.

X* built with the proposed batch-id cut (pen_bridge.batch_matrix, slot=False) + repo batch_indicator_matrix
(mean,std; trim 5 %) -- exp2 first asserts X* equals the wizard's fixed-slot X* of exp1 for batches 1-30.

Flag = what the wizard shows as 「需確認」 = anomaly (T2/SPE over) OR g3_ad_alarm.
Variants:
 V0  current: T2/SPE in-sample 99 % quantile limits; G3 = leverage(pinv on standardized X*, limit 3(rank+1)/n) OR Yhat out of range
 V1  G3 leverage computed in the PLS score space (h = 1/n + t (T'T)^-1 t'), limit 3(A+1)/n
 V2  G3 leverage as V0 but limit = max of leave-one-out golden leverages
 V3  G3 leverage in PLS score space, limit = max LOO golden leverage
 L   T2/SPE limits = max of leave-one-out golden T2/SPE (instead of in-sample 99 % quantile)
 combos: L+V0, L+V2, L+V3, and "Yrange only" (leverage removed from G3) for reference.
Sets: normal 21-30 (golden 1-20); 3 contiguous rotations over 1-30; 30 seeded random 20/10 splits of 1-30;
operator 31-60; APC 61-90; fault 91-100.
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
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.preprocess.batch_features import batch_indicator_matrix

FR, XC, INFO = pb.frame(slot=False)
X, spans, Y = pb.batch_matrix(FR, XC)
xs = batch_indicator_matrix(X, spans, list(XC), stats=("mean", "std"), trim_frac=0.05)
cols = [c for c in xs.columns if c not in ("batch", "start", "end", "len")]
XS = xs[cols].to_numpy(float)
assert XS.shape[0] == 100
base1 = json.load(open(os.path.join(HERE, "exp1_baseline.json"), encoding="utf-8"))


def pls_scores(model, Xk):
    ss = model.ss_
    return ss.pls_.transform((Xk - ss.x_mean_) / ss.x_std_)


def lev_feature(model, Xg_all, Xq):
    """current definition (applicability.py), recomputed from the given golden set."""
    ad = model.ad_
    Xk = model._kept(Xq)
    Xs = (Xk - ad.x_mean_) / ad.x_std_
    return 1.0 / ad.n_ + np.einsum("ij,ij->i", Xs, Xs @ ad.Ginv_)


def lev_score(model, Xg, Xq):
    T = pls_scores(model, model._kept(Xg))
    G = np.linalg.inv(T.T @ T)
    t = pls_scores(model, model._kept(Xq))
    return 1.0 / len(Xg) + np.einsum("ij,ij->i", t, t @ G)


def loo(Xg, yg, cols):
    """leave-one-out golden statistics: (lev_feature, lev_score, t2, spe) of each held-out golden batch."""
    out = []
    for i in range(len(Xg)):
        keep = np.arange(len(Xg)) != i
        m = fit_batch_model(Xg[keep], yg[keep], columns=cols)
        q = Xg[i:i + 1]
        Z = m._mspc_space(m._kept(q))
        out.append((float(lev_feature(m, Xg[keep], q)[0]) if m.ad_ is not None else np.nan,
                    float(lev_score(m, Xg[keep], q)[0]),
                    float(m.mspc_.t2(Z)[0]), float(m.mspc_.spe(Z)[0])))
    return np.array(out)


def evaluate(gidx, tidx, with_loo=True):
    Xg, yg = XS[gidx], Y[gidx]
    m = fit_batch_model(Xg, yg, columns=cols)
    Xt = XS[tidx]
    sc = score_batches(m, Xt)
    B = sc["batches"]
    anom = np.array([b["anomaly"] for b in B])
    g3 = np.array([bool(b["g3_ad_alarm"]) for b in B])
    yr_out = np.array([not b["yhat_in_range"] for b in B])
    levf = np.array([b["leverage"] for b in B])
    lim_f = m.ad_.lev_limit_
    A = m.ss_.n_components_
    levs = lev_score(m, Xg, Xt)
    lim_s = 3.0 * (A + 1) / len(gidx)
    Z = m._mspc_space(m._kept(Xt))
    t2, spe = m.mspc_.t2(Z), m.mspc_.spe(Z)
    r = {}
    r["V0"] = anom | g3
    r["V1"] = anom | (levs > lim_s) | yr_out
    r["Yrange_only"] = anom | yr_out
    r["T2SPE_only"] = anom
    if with_loo:
        L = loo(Xg, yg, cols)
        lf, ls, lt2, lspe = L[:, 0].max(), L[:, 1].max(), L[:, 2].max(), L[:, 3].max()
        anomL = (t2 > lt2) | (spe > lspe)
        r["V2"] = anom | (levf > lf) | yr_out
        r["V3"] = anom | (levs > ls) | yr_out
        r["L_only"] = anomL
        r["L+V0"] = anomL | g3
        r["L+V2"] = anomL | (levf > lf) | yr_out
        r["L+V3"] = anomL | (levs > ls) | yr_out
        r["L+Yrange"] = anomL | yr_out
        r["_limits"] = dict(lev_feat_formula=float(lim_f), lev_feat_loo=float(lf), lev_score_formula=float(lim_s),
                            lev_score_loo=float(ls), t2_insample=float(m.mspc_.t2_lim_), t2_loo=float(lt2),
                            spe_insample=float(m.mspc_.spe_lim_), spe_loo=float(lspe), A=int(A), r=int(m.r_))
        r["_top"] = [b["g3_ad_top"] for b in B]
    return r


def count(r):
    return {k: int(np.sum(v)) for k, v in r.items() if not k.startswith("_")}


t0 = time.perf_counter()
res = {}
g = np.arange(0, 20)
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    r = evaluate(g, np.arange(a - 1, b))
    res[name] = dict(n=b - a + 1, counts=count(r), limits=r["_limits"])
# sanity: V0 on 21-30 must equal exp1 (wizard path) -> proves bridge/cut equivalence
assert res["normal_21_30"]["counts"]["V0"] == base1["normal_21_30"]["flagged"], (res["normal_21_30"]["counts"], base1["normal_21_30"]["flagged"])
assert res["fault_91_100"]["counts"]["V0"] == base1["fault_91_100"]["flagged"]
# rotations over 1-30 (contiguous blocks)
rot = {}
for k in range(3):
    t = np.arange(10 * k, 10 * k + 10)
    gg = np.setdiff1d(np.arange(30), t)
    rot[f"test_{10*k+1}_{10*k+10}"] = count(evaluate(gg, t))
res["rotations_1_30"] = rot
# seeded random splits of 1-30
rng = np.random.default_rng(20261010)
tot = {}
for s in range(30):
    perm = rng.permutation(30)
    c = count(evaluate(np.sort(perm[:20]), np.sort(perm[20:])))
    for k2, v in c.items():
        tot[k2] = tot.get(k2, 0) + v
res["random30_splits_of_1_30"] = dict(n_tests=300, flagged=tot)
res["elapsed_s"] = round(time.perf_counter() - t0, 1)
json.dump(res, open(os.path.join(HERE, "exp2_variants.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps(res, ensure_ascii=False, indent=1))
