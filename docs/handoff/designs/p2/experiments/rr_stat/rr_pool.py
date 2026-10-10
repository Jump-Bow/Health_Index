"""紅隊（統計）RR-POOL：成績單 DoD1「synthetic 20 種子 × ~60 段合併成一個二項 CP」在種子間異質（每個種子各自建模、
門檻估計誤差使同一種子內各段誤報相關）時的誤判率；比較「種子層 bootstrap 上限」與「合併 CP ＋ 單種子無超標證據」守門。
純模擬，種子 93000+。輸出 rr_pool.json。"""
import json
import os

import numpy as np
from scipy.stats import beta

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = 0.05
S, NSEG, REPS = 20, 60, 4000


def up(k, n):
    return 1.0 if k >= n else beta.ppf(0.95, k + 1, n - k)


def lo(k, n):
    return 0.0 if k <= 0 else beta.ppf(0.05, k, n - k + 1)


def draw_ps(rng, mu, rho, mode):
    if mode == "beta":
        if rho == 0:
            return np.full(S, mu)
        ab = (1 - rho) / rho
        return rng.beta(mu * ab, (1 - mu) * ab, size=S)
    # "one_bad"：1 個種子壞掉（誤報 p_bad），其餘 0.5%
    ps = np.full(S, 0.005)
    ps[0] = mu
    return ps


def evaluate(rng, mu, rho, mode):
    res = {"pooled_pass": 0, "boot_pass": 0, "guard_pass": 0, "per_seed_fail_any": 0}
    for _ in range(REPS):
        ps = draw_ps(rng, mu, rho, mode)
        k = rng.binomial(NSEG, ps)
        K, N = int(k.sum()), S * NSEG
        pooled = up(K, N) <= TARGET
        # 種子層 bootstrap（以種子為單位重抽，取比例的 95 百分位）
        idx = rng.integers(0, S, size=(400, S))
        bs = k[idx].sum(1) / (NSEG * S)
        boot = np.quantile(bs, 0.95) <= TARGET
        anyfail = any(lo(int(x), NSEG) > TARGET for x in k)
        res["pooled_pass"] += pooled
        res["boot_pass"] += bool(boot)
        res["guard_pass"] += pooled and not anyfail
        res["per_seed_fail_any"] += anyfail
    return {k: round(v / REPS, 4) for k, v in res.items()}


rng = np.random.default_rng(93000)
out = {"S": S, "NSEG": NSEG, "REPS": REPS, "target": TARGET}
for mu in (0.03, 0.05, 0.06, 0.08):
    for rho in (0.0, 0.05, 0.2, 0.5):
        out[f"beta_mu{mu}_rho{rho}"] = evaluate(rng, mu, rho, "beta")
        print(mu, rho, out[f"beta_mu{mu}_rho{rho}"], flush=True)
for pbad in (0.2, 0.3, 0.5):
    out[f"one_bad_seed_p{pbad}"] = evaluate(rng, pbad, 0, "one_bad")
    print("one_bad", pbad, out[f"one_bad_seed_p{pbad}"], flush=True)
with open(os.path.join(HERE, "rr_pool.json"), "w", encoding="utf-8") as fh:
    json.dump(out, fh, indent=1)
