"""總設計者 E-F2：批次 B4-1「關係檢查（原特徵空間 SPE）」界線被一批離群基準批撐大時的處理。

比較兩種界線（其餘＝設計 B 的 Q1：T² in-sample、PLS 潛在空間 leverage、Ŷ 範圍）：
- loo    ：留一 SPE 的最大值（設計 B 原案；n≤100 時 99% 分位 method="higher" 即最大值）
- loo_ex ：先排除離群基準批再取最大值——留一 SPE 由大到小，若「最大／第二大 ≥ 10」就排除最大那批，重複至不成立
           （10 為設計 B 基準批提示的暫定倍數）；被排除的批仍留在模型裡，只是不參與界線（提示照常顯示）
資料：
- IndPenSim：基準 1–20（含批 7，留一 SPE 3004 對第二名 27）；測 21–30／31–60／61–90／91–100；1–30 隨機 30 組 20/10 切分
- 合成 hetero（設計 B exp8/exp11 的夾具）：5 seeds × (正常 200 批、隱性鏡射 100 批)，基準 20 批；
  另做「基準第 3 批的第 1 個特徵加 40 個標準差」的版本
IndPenSim 唯讀讀 repo data/indpensim/process_only.csv；不 import frontend；HEALTH_INDEX_* 指向本目錄。
"""
import _env  # noqa: F401
import json
import os
import sys
import warnings

import numpy as np

warnings.simplefilter("ignore")
sys.path.insert(0, os.path.join(os.path.dirname(_env.F), "B"))
import pen_bridge as pb  # noqa: E402
from health_index.batch_avm.mapping import fit_batch_model, score_batches  # noqa: E402
from health_index.preprocess.batch_features import batch_indicator_matrix  # noqa: E402

RATIO = 10.0


def spe_x(m, X):
    Xk = m._kept(X)
    if m.reduce_V_ is not None:
        xs = (Xk - m.red_mean_) / m.red_std_
        V = m.reduce_V_
    else:
        xs = (Xk - m.mspc_.mean_) / m.mspc_.std_
        V = m.mspc_.P_k_
    r = xs - xs @ V @ V.T
    return (r ** 2).sum(axis=1)


def loo_spe(Xg, yg, cols):
    out = []
    for i in range(len(Xg)):
        k = np.arange(len(Xg)) != i
        mi = fit_batch_model(Xg[k], yg[k], columns=cols)
        out.append(float(spe_x(mi, Xg[i:i + 1])[0]))
    return np.asarray(out)


def limits(loo):
    v = np.sort(loo)[::-1]
    excluded = 0
    while len(v) >= 3 and v[1] > 0 and v[0] / v[1] >= RATIO:
        v = v[1:]
        excluded += 1
    return {"loo": float(np.max(loo)), "loo_ex": float(v[0]), "excluded": excluded}


def other_flags(m, Xg, Xt):
    sc = score_batches(m, Xt)
    B = sc["batches"]
    n = len(Xg)
    t2_over = np.array([b["t2_over"] for b in B])
    yr_out = np.array([b["yhat_in_range"] is False for b in B])
    ss = m.ss_

    def T(X):
        return ss.pls_.transform((m._kept(X) - ss.x_mean_) / ss.x_std_)

    Tg = T(Xg)
    G = np.linalg.inv(Tg.T @ Tg)
    tt = T(Xt)
    lev = 1.0 / n + np.einsum("ij,ij->i", tt, tt @ G)
    lev_over = lev > 3.0 * (tt.shape[1] + 1) / n
    return t2_over | lev_over | yr_out


def count(m, lim, Xg, Xt):
    o = other_flags(m, Xg, Xt)
    s = spe_x(m, Xt)
    return {"Q1_loo": int((o | (s > lim["loo"])).sum()), "Q1_loo_ex": int((o | (s > lim["loo_ex"])).sum()),
            "SPE_loo": int((s > lim["loo"]).sum()), "SPE_loo_ex": int((s > lim["loo_ex"]).sum()), "n": len(Xt)}


def add(agg, d):
    for k, v in d.items():
        agg[k] = agg.get(k, 0) + v


res = {"ratio": RATIO}
# ---------------- IndPenSim
FR, XC, INFO = pb.frame(slot=False)
X, spans, Y = pb.batch_matrix(FR, XC)
xs = batch_indicator_matrix(X, spans, list(XC), stats=("mean", "std"), trim_frac=0.05)
cols = [c for c in xs.columns if c not in ("batch", "start", "end", "len")]
XS = xs[cols].to_numpy(float)
g = np.arange(20)
m = fit_batch_model(XS[g], Y[g], columns=cols)
lo = loo_spe(XS[g], Y[g], cols)
lim = limits(lo)
ip = {"limits": lim, "top3_loo": [round(float(v), 2) for v in np.sort(lo)[::-1][:3]]}
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    ip[name] = count(m, lim, XS[g], XS[a - 1:b])
rng = np.random.default_rng(20261010)
agg: dict = {}
n_ex = 0
for s in range(30):
    perm = rng.permutation(30)
    gg, tt = np.sort(perm[:20]), np.sort(perm[20:])
    mm = fit_batch_model(XS[gg], Y[gg], columns=cols)
    ll = limits(loo_spe(XS[gg], Y[gg], cols))
    n_ex += ll["excluded"] > 0
    add(agg, count(mm, ll, XS[gg], XS[tt]))
agg["splits_with_exclusion"] = n_ex
ip["random30_splits"] = agg
res["indpensim"] = ip
print("indpensim", json.dumps(ip), flush=True)


# ---------------- synthetic hetero（設計 B exp8 的 gen）
def gen(n, seed, p=44):
    r = np.random.default_rng(seed)
    L = np.random.default_rng(99).normal(size=(4, p))
    w = np.random.default_rng(98).normal(size=4)
    Z = r.normal(size=(n, 4))
    Xx = Z @ L + np.geomspace(0.003, 1.0, p) * r.normal(size=(n, p))
    return Xx, Z @ w + 0.2 * r.normal(size=n)


scols = [f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(44)]
for tag, outlier in (("clean_golden", False), ("golden_with_40sd_outlier", True)):
    an, ac = {}, {}
    exs = []
    for seed in range(5):
        Xg, yg = gen(20, seed)
        mu = Xg.mean(0)  # 鏡射中心用未注入離群前的基準平均（兩版公平比較）
        if outlier:
            Xg = Xg.copy()
            Xg[3, 0] += 40 * Xg[:, 0].std(ddof=1)
        mm = fit_batch_model(Xg, yg, columns=scols)
        ll = limits(loo_spe(Xg, yg, scols))
        exs.append(ll["excluded"])
        add(an, count(mm, ll, Xg, gen(200, 100 + seed)[0]))
        Xt, _ = gen(100, 300 + seed)
        Xc = Xt.copy()
        Xc[:, :4] = 2 * mu[:4] - Xt[:, :4]
        add(ac, count(mm, ll, Xg, Xc))
    res[f"synthetic_{tag}"] = {"normal(1000)": an, "covert_mirror(500)": ac, "excluded_per_seed": exs}
    print(tag, json.dumps(res[f"synthetic_{tag}"]), flush=True)
with open(os.path.join(_env.F, "exp_f2_spe_robust.json"), "w", encoding="utf-8") as fh:
    json.dump(res, fh, indent=1)
