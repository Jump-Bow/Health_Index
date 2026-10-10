"""紅隊（統計）RR-SPE：批次關係檢查穩健界線「反覆排除 最大/第二大 ≥ 10、至少留 3 批」在其他資料上的行為。
獨立實作的輕量版：只重寫原特徵空間 SPE（golden 標準化→SVD→保留 r 個主成分的殘差平方和），
r 依 repo `detectors.highdim.reduction_plan`（唯讀 import，與 fit_batch_model 相同決策）。不建 GPR/CV+（與 SPE 界線無關）。
種子 92000+。輸出 rr_spe.json。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.environ[k].lower().startswith(HERE.lower()), k
sys.path.insert(0, r"D:\奇美\PIMS資料分析\src")
import numpy as np  # noqa: E402

from health_index.config import DEFAULT as CFG  # noqa: E402
from health_index.detectors.highdim import effective_rank, reduction_plan  # noqa: E402

P = 44
L = np.random.default_rng(99).normal(size=(4, P))
NOISE = np.geomspace(0.003, 1.0, P)


def gen(rng, n, tail="gauss"):
    if tail == "gauss":
        Z = rng.normal(size=(n, 4)); E = rng.normal(size=(n, P))
    else:
        df = float(tail[1:])
        sc = np.sqrt((df - 2) / df) if df > 2 else 0.5
        Z = rng.standard_t(df, size=(n, 4)) * sc; E = rng.standard_t(df, size=(n, P)) * sc
    return Z @ L + NOISE * E


def pca(Xg):
    n, p = Xg.shape
    mu = Xg.mean(0); sd = Xg.std(0) + 1e-9
    Xs = (Xg - mu) / sd
    _, sv, vt = np.linalg.svd(Xs, full_matrices=False)
    ev = sv ** 2
    rank = effective_rank(ev, rtol=CFG.hd_rank_rtol)
    cum = np.cumsum(ev) / ev.sum()
    vc = int(np.searchsorted(cum, CFG.pca_var_explained) + 1)
    need, r, _ = reduction_plan(n, p, rank=rank, var_components=vc,
                                min_n_over_p=CFG.hd_min_n_over_p, max_frac=CFG.hd_reduce_max_frac)
    assert need, "本夾具 p>n，應走降維"
    V = vt[:r].T
    return mu, sd, V


def spe(model, X):
    mu, sd, V = model
    xs = (X - mu) / sd
    r = xs - xs @ V @ V.T
    return (r ** 2).sum(1)


def heldout(Xg, K=20):
    n = len(Xg)
    K = min(n, K)
    out = np.empty(n)
    f = np.arange(n) % K
    for j in range(K):
        te = f == j
        out[te] = spe(pca(Xg[~te]), Xg[te])
    return out


def rule_design(h, ratio=10.0):
    """設計 §6.3：由大到小，最大/第二大 ≥ ratio 且剩下 ≥3 → 排除最大，重複。界線＝剩下的 quantile(0.99, higher)。"""
    order = np.argsort(h)[::-1]
    keep = list(order)
    exc = []
    while len(keep) > 3 and h[keep[1]] > 0 and h[keep[0]] / h[keep[1]] >= ratio:
        exc.append(int(keep.pop(0)))
    v = h[keep]
    return float(np.quantile(v, 0.99, method="higher")), exc


def rule_median(h, ratio=10.0):
    """紅隊替代：相對中位數——留出 SPE > ratio × 中位數者全部排除（一次判定，不受遮蔽）。"""
    med = float(np.median(h))
    exc = [int(i) for i in np.flatnonzero(h > ratio * med)]
    keep = np.setdiff1d(np.arange(len(h)), exc)
    if len(keep) < 3:
        keep = np.argsort(h)[:3]; exc = [int(i) for i in np.setdiff1d(np.arange(len(h)), keep)]
    return float(np.quantile(h[keep], 0.99, method="higher")), exc


def scenario(name, n, tail, outliers, seeds=60):
    """outliers: list of (batch_idx, feature_idx, k_sigma)。"""
    agg = {"n_golden": n, "tail": tail, "outliers": outliers, "seeds": seeds,
           "seeds_any_excluded": {"design": 0, "median": 0},
           "seeds_clean_batch_excluded": {"design": 0, "median": 0},
           "seeds_outlier_not_excluded": {"design": 0, "median": 0},
           "normal_flag": {"loo_max": 0, "design": 0, "median": 0}, "normal_n": 0,
           "covert_hit": {"loo_max": 0, "design": 0, "median": 0}, "covert_n": 0,
           "max_over_2nd_clean_p95": None}
    ratios = []
    for s in range(seeds):
        rng = np.random.default_rng(92000 + s)
        Xg = gen(rng, n, tail)
        mu0 = Xg.mean(0)
        sd0 = Xg.std(0, ddof=1)
        oidx = set()
        for (b, f, k) in outliers:
            Xg[b, f] += k * sd0[f]
            oidx.add(b)
        h = heldout(Xg)
        hs = np.sort(h)[::-1]
        ratios.append(hs[0] / hs[1])
        model = pca(Xg)
        Xn = gen(rng, 200, tail)
        Xt = gen(rng, 100, tail)
        Xc = Xt.copy(); Xc[:, :4] = 2 * mu0[:4] - Xt[:, :4]   # 隱性鏡射（同 F2/B exp11）
        sn, sc = spe(model, Xn), spe(model, Xc)
        lim = {"loo_max": float(h.max())}
        for nm, fn in (("design", rule_design), ("median", rule_median)):
            l, exc = fn(h)
            lim[nm] = l
            if exc:
                agg["seeds_any_excluded"][nm] += 1
            if set(exc) - oidx:
                agg["seeds_clean_batch_excluded"][nm] += 1
            if oidx - set(exc):
                agg["seeds_outlier_not_excluded"][nm] += 1
        for nm, l in lim.items():
            agg["normal_flag"][nm] += int((sn > l).sum())
            agg["covert_hit"][nm] += int((sc > l).sum())
        agg["normal_n"] += 200
        agg["covert_n"] += 100
    agg["max_over_2nd_p50_p95_max"] = [round(float(np.percentile(ratios, q)), 2) for q in (50, 95, 100)]
    del agg["max_over_2nd_clean_p95"]
    return agg


if __name__ == "__main__":
    res = {}
    cases = [
        ("clean_gauss_n20", 20, "gauss", []),
        ("clean_t3_n20", 20, "t3", []),
        ("clean_t2.5_n20", 20, "t2.5", []),
        ("clean_t2.5_n10", 10, "t2.5", []),
        ("clean_gauss_n10", 10, "gauss", []),
        ("clean_t3_n40", 40, "t3", []),
        ("out1_5sd", 20, "gauss", [(3, 0, 5)]),
        ("out1_10sd", 20, "gauss", [(3, 0, 10)]),
        ("out1_20sd", 20, "gauss", [(3, 0, 20)]),
        ("out1_40sd", 20, "gauss", [(3, 0, 40)]),
        ("out2_40sd_samefeat", 20, "gauss", [(3, 0, 40), (8, 0, 40)]),
        ("out2_40sd_difffeat", 20, "gauss", [(3, 0, 40), (8, 5, 40)]),
        ("out2_40_25sd", 20, "gauss", [(3, 0, 40), (8, 5, 25)]),
    ]
    for nm, n, tail, outs in cases:
        res[nm] = scenario(nm, n, tail, outs)
        print(nm, json.dumps(res[nm], ensure_ascii=False), flush=True)
    with open(os.path.join(HERE, "rr_spe.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, ensure_ascii=False)
