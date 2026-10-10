"""exp4: proposed fix packages, evaluated on IndPenSim and on the wizard's own TEP quick demo (run_demo).

Packages (flag = 「需確認」 shown by the wizard):
 P0 current
 P1 = SPE treated as unavailable when the MSPC keeps every component of its input (k == dim -> residual space empty;
      SPE values are float noise ~1e-29) + G3 leverage computed in the PLS score space with limit 3(A+1)/n
      (+ Yhat range unchanged). T2 limit unchanged (in-sample 99 % quantile).
 P2 = P1 + T2 limit for a new batch from the F distribution  A(n^2-1)/(n(n-A)) F_{A,n-A}(0.99)   (formula NOT VERIFIED
      against Nomikos & MacGregor 1995 in this session)
Also per fault batch: which signal fires, and the G3 / T2 top parameter under P1 (feature contributions of the
score-space leverage: c_j = xs_j (M xs)_j, sum c_j = h - 1/n).
"""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
from scipy import stats as sst
sys.path.insert(0, HERE)
import pen_bridge as pb
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.preprocess.batch_features import batch_indicator_matrix

ALPHA = 0.01


def packages(m, Xg, Xt):
    sc = score_batches(m, Xt)
    B = sc["batches"]
    n = len(Xg)
    t2_over = np.array([b["t2_over"] for b in B])
    spe_over = np.array([b["spe_over"] for b in B])
    g3_cur = np.array([bool(b["g3_ad_alarm"]) for b in B])
    yr_out = np.array([b["yhat_in_range"] is False for b in B])
    Zdim = m._mspc_space(m._kept(Xg[:1])).shape[1]
    spe_ok = m.mspc_.k_ < Zdim
    ss = m.ss_
    W = ss.pls_.x_rotations_
    def T(X):
        return ss.pls_.transform((m._kept(X) - ss.x_mean_) / ss.x_std_)
    Tg = T(Xg)
    G = np.linalg.inv(Tg.T @ Tg)
    tt = T(Xt)
    lev = 1.0 / n + np.einsum("ij,ij->i", tt, tt @ G)
    A = tt.shape[1]
    lev_lim = 3.0 * (A + 1) / n
    xs_t = (m._kept(Xt) - ss.x_mean_) / ss.x_std_
    M = W @ G @ W.T
    contrib = xs_t * (xs_t @ M.T)
    cols = [m.columns_[i] for i in m.kept_idx_]
    top = [cols[int(np.argmax(np.abs(c)))].rsplit("__", 1)[0] for c in contrib]
    Z = m._mspc_space(m._kept(Xt))
    t2 = m.mspc_.t2(Z)
    k = m.mspc_.k_
    t2F = k * (n * n - 1) / (n * (n - k)) * sst.f.ppf(1 - ALPHA, k, n - k) if n > k else np.inf
    spe_flag = spe_over if spe_ok else np.zeros_like(spe_over)
    p0 = t2_over | spe_over | g3_cur
    p1 = t2_over | spe_flag | (lev > lev_lim) | yr_out
    p2 = (t2 > t2F) | spe_flag | (lev > lev_lim) | yr_out
    detail = [dict(t2=round(float(t2[i]), 1), t2_insample_over=bool(t2_over[i]), t2_F_over=bool(t2[i] > t2F),
                   spe_over_noise=bool(spe_over[i]) and not spe_ok, lev_score=round(float(lev[i]), 3),
                   lev_over=bool(lev[i] > lev_lim), yhat=round(B[i]["yhat"], 2), yr_out=bool(yr_out[i]),
                   g3_top_current=B[i]["g3_ad_top"], lev_top_score_space=top[i]) for i in range(len(B))]
    return dict(P0=int(p0.sum()), P1=int(p1.sum()), P2=int(p2.sum()),
                meta=dict(n=n, A=int(A), lev_lim=lev_lim, k=int(k), Zdim=int(Zdim), spe_available=bool(spe_ok),
                          t2_lim_insample=float(m.mspc_.t2_lim_), t2_lim_F=float(t2F), reduced=bool(m.reduced_))), detail


out = {}
# ---------------- IndPenSim
FR, XC, INFO = pb.frame(slot=False)
X, spans, Y = pb.batch_matrix(FR, XC)
xs = batch_indicator_matrix(X, spans, list(XC), stats=("mean", "std"), trim_frac=0.05)
cols = [c for c in xs.columns if c not in ("batch", "start", "end", "len")]
XS = xs[cols].to_numpy(float)
g = np.arange(20)
m = fit_batch_model(XS[g], Y[g], columns=cols)
ip = {}
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    c, d = packages(m, XS[g], XS[a - 1:b])
    ip[name] = dict(n=b - a + 1, **{k: v for k, v in c.items()})
    if name == "fault_91_100":
        ip["fault_detail"] = {f"batch_{a + i}": x for i, x in enumerate(d)}
    if name == "normal_21_30":
        ip["normal_detail"] = {f"batch_{a + i}": x for i, x in enumerate(d)}
rng = np.random.default_rng(20261010)
agg = {"P0": 0, "P1": 0, "P2": 0}
for s in range(30):
    perm = rng.permutation(30)
    gg, tt = np.sort(perm[:20]), np.sort(perm[20:])
    mm = fit_batch_model(XS[gg], Y[gg], columns=cols)
    c, _ = packages(mm, XS[gg], XS[tt])
    for k in agg:
        agg[k] += c[k]
ip["random30_splits_of_1_30"] = dict(n_tests=300, **agg)
out["indpensim"] = ip

# ---------------- TEP quick demo (wizard's own run_demo: clean A re-entry, ground truth drift_mask=0)
from frontend import batch_wizard as bw, batch_onboarding as bo
t0 = time.perf_counter()
model_tok, score_tok = bo.run_demo()
mtep, feat, gx, gy = bw._MODELS[model_tok]
res = bw._SCORES[score_tok]
xt = res["_xstar"]
c, d = packages(mtep, gx, xt)
out["tep_quick_demo"] = dict(n=len(d), **c, elapsed_s=round(time.perf_counter() - t0, 2))
json.dump(out, open(os.path.join(HERE, "exp4_candidates.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps({k: ({kk: vv for kk, vv in v.items() if not kk.endswith("detail")} if isinstance(v, dict) else v)
                  for k, v in out.items()}, ensure_ascii=False, indent=1))
print(json.dumps(ip["fault_detail"], ensure_ascii=False))
print(json.dumps(ip["normal_detail"], ensure_ascii=False))
