"""第二輪複核（總設計者）：批次關係檢查（原特徵空間 SPE＋留出界線）的離群批排除規則，自寫最小模型（不 import 設計者或紅隊程式）。
模型：基準 n 批、p 個特徵、潛在維度 3；留一（LOO）重建標準化＋PCA(r=3)，留出批的原空間殘差平方和＝SPE。
規則：design＝反覆排除「最大／第二大 ≥ 10」（剩 ≥ 3）；medC＝一次排除 SPE > C×中位數（上限 floor(n/4) 批）。
界線＝剩下留出 SPE 的 np.quantile(0.99, method="higher")（n<100 時＝最大值）。種子 96000+。
"""
import _env  # noqa
import json, sys
import numpy as np

P, R = 40, 3


def make(rng, n, W, noise="normal"):
    Z = rng.normal(size=(n, R))
    e = rng.standard_t(2.5, size=(n, P)) * 0.3 / np.sqrt(5) if noise == "t" else rng.normal(scale=0.3, size=(n, P))
    return Z @ W + e


def fit(X):
    mu, sd = X.mean(0), X.std(0, ddof=1) + 1e-9
    U, S, Vt = np.linalg.svd((X - mu) / sd, full_matrices=False)
    return mu, sd, Vt[:R]


def spe(m, x):
    mu, sd, V = m
    z = (np.atleast_2d(x) - mu) / sd
    r = z - (z @ V.T) @ V
    return (r ** 2).sum(1)


def heldout(X):
    return np.array([spe(fit(np.delete(X, i, 0)), X[i])[0] for i in range(len(X))])


def rule_design(h, ratio=10.0):
    keep = list(np.argsort(h)[::-1])
    exc = []
    while len(keep) > 3 and h[keep[0]] >= ratio * h[keep[1]]:
        exc.append(keep.pop(0))
    return exc


def rule_median(h, c):
    cap = len(h) // 4
    idx = [i for i in np.argsort(h)[::-1] if h[i] > c * np.median(h)]
    return idx[:cap]


def limit(h, exc):
    rest = np.delete(h, exc)
    return float(np.quantile(rest, 0.99, method="higher"))


def run(scn, NS=60, n=20):
    rules = {"design": rule_design, "med10": lambda h: rule_median(h, 10), "med20": lambda h: rule_median(h, 20)}
    res = {k: {"hidden_hit": 0, "hidden_n": 0, "normal_flag": 0, "normal_n": 0, "excl_normal_seeds": 0, "excl_outlier_seeds": 0} for k in rules}
    for s in range(NS):
        rng = np.random.default_rng(96000 + s)
        W = rng.normal(size=(R, P))
        X = make(rng, n, W, "t" if scn == "clean_t" else "normal")
        outl = []
        sdf = X.std(0)
        if scn == "two40":
            X[2, 5] += 40 * sdf[5]; X[7, 17] += 40 * sdf[17]; outl = [2, 7]
        elif scn == "one40":
            X[2, 5] += 40 * sdf[5]; outl = [2]
        elif scn == "one5":
            X[2, 5] += 5 * sdf[5]; outl = [2]
        h = heldout(X)
        m = fit(X)
        Tn = make(rng, 100, W, "t" if scn == "clean_t" else "normal")
        Th = make(rng, 100, W, "t" if scn == "clean_t" else "normal") + 0.6 * rng.choice([-1.0, 1.0], size=(100, P)) * 0.3 / 0.3 * 0.5
        sn, sh = spe(m, Tn), spe(m, Th)
        for k, f in rules.items():
            exc = f(h)
            L = limit(h, exc)
            res[k]["hidden_hit"] += int((sh > L).sum()); res[k]["hidden_n"] += len(sh)
            res[k]["normal_flag"] += int((sn > L).sum()); res[k]["normal_n"] += len(sn)
            res[k]["excl_normal_seeds"] += int(any(i not in outl for i in exc))
            res[k]["excl_outlier_seeds"] += int(all(i in exc for i in outl)) if outl else 0
    return res


if __name__ == "__main__":
    out = {}
    for scn, n in (("clean", 20), ("clean_t", 20), ("clean_t", 10), ("one40", 20), ("two40", 20), ("one5", 20)):
        out[f"{scn}_n{n}"] = run(scn, n=n)
        print(scn, n, json.dumps(out[f"{scn}_n{n}"], ensure_ascii=False), flush=True)
    json.dump(out, open("lead_spe.json", "w"), indent=1)
