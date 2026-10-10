"""第二輪複核（總設計者）：三態規則的作業特性（精確二項）與 DoD1 合併的簡單反例；自寫，不 import 紅隊腳本。"""
import json
import numpy as np
from scipy import stats

def up(k, n):  # CP 單側 95% 上限
    return 1.0 if k >= n else float(stats.beta.ppf(0.95, k + 1, n - k))

def lo(k, n):
    return 0.0 if k <= 0 else float(stats.beta.ppf(0.05, k, n - k + 1))

def oc(n, tgt, p, rule):
    ks = np.arange(n + 1); pm = stats.binom.pmf(ks, n, p)
    if rule == "pass_upper":
        return float(sum(pm[k] for k in ks if up(k, n) <= tgt))
    if rule == "fail_lower":
        return float(sum(pm[k] for k in ks if lo(k, n) > tgt))
    if rule == "notfail":
        return float(sum(pm[k] for k in ks if lo(k, n) <= tgt))

out = {}
for n, t in ((500, 0.15), (500, 0.125), (1000, 0.125)):
    out[f"N{n}_tgt{t}"] = {f"{p:.3f}": {"pass": oc(n, t, p, "pass_upper"), "fail": oc(n, t, p, "fail_lower")} for p in (0.08, 0.10, 0.12, 0.125, 0.15, 0.18)}
out["T1-1_cell_N30_notfail"] = {f"{p:.2f}": oc(30, 0.15, p, "notfail") for p in (0.10, 0.20, 0.25, 0.30)}
out["T1-1_pool_N120_pass_upper"] = {f"{p:.2f}": oc(120, 0.15, p, "pass_upper") for p in (0.05, 0.07, 0.08, 0.10)}
out["T1-1_pool_N120_maxk"] = max(k for k in range(121) if up(k, 120) <= 0.15)
out["T1-1_full_N1100_pass_upper"] = {f"{p:.2f}": oc(1100, 0.15, p, "pass_upper") for p in (0.10, 0.12)}
out["T2-3_N20_notfail"] = {f"{p:.2f}": oc(20, 0.15, p, "notfail") for p in (0.10, 0.25, 0.30)}
# DoD1 合併反例：19 個種子各 60 段、誤報 0.5%（期望值），1 個種子 60 段中 18 段
k = 18 + round(19 * 60 * 0.005); out["DoD1_one_bad_seed"] = {"k": k, "n": 1200, "pooled_upper": up(k, 1200), "bad_seed_lower": lo(18, 60)}
# 守門：單一種子 CP 下限 > 5% 的最小 k（60 段）
out["guard_min_k_of_60"] = min(k for k in range(61) if lo(k, 60) > 0.05)
for kk, v in out.items():
    print(kk, v)
json.dump(out, open("lead_oc.json", "w"), indent=1)
