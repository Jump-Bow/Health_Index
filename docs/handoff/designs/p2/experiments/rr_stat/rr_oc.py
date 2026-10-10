"""紅隊（統計）RR-OC：成績單 G1 三態規則（N=500、1.5α）與測試 T1-1/T2-3/T1-11 規則的作業特性（精確二項）。
純計算，不 import repo。CP 上下限公式與 deploy/activation.fpr_upper95/fpr_lower95 相同（beta.ppf）。"""
import json
import os

import numpy as np
from scipy.stats import beta, binom

HERE = os.path.dirname(os.path.abspath(__file__))


def up(k, n):
    return 1.0 if k >= n else beta.ppf(0.95, k + 1, n - k)


def lo(k, n):
    return 0.0 if k <= 0 else beta.ppf(0.05, k, n - k + 1)


def three_state(n, target, ps):
    ks = np.arange(n + 1)
    U = np.array([up(k, n) for k in ks])
    L = np.array([lo(k, n) for k in ks])
    kpass = int(ks[U <= target].max()) if (U <= target).any() else -1
    kfail = int(ks[L > target].min()) if (L > target).any() else n + 1
    rows = {}
    for p in ps:
        pm = binom.pmf(ks, n, p)
        rows[f"{p:.3f}"] = {"P_pass": round(float(pm[U <= target].sum()), 4),
                            "P_fail": round(float(pm[L > target].sum()), 4),
                            "P_insuff": round(float(pm[(U > target) & (L <= target)].sum()), 4)}
    return {"n": n, "target": target, "pass_if_k<=": kpass, "fail_if_k>=": kfail, "by_true_p": rows}


def reject_prob(n, target, ps, rule):
    ks = np.arange(n + 1)
    ok = np.array([(lo(k, n) <= target) if rule == "lower" else (up(k, n) <= target) for k in ks])
    return {f"{p:.3f}": round(float(binom.pmf(ks, n, p)[~ok].sum()), 4) for p in ps}


a = 0.10
ps = [0.05, 0.07, 0.08, 0.10, 0.12, 0.13, 0.15, 0.18, 0.20, 0.25, 0.30, 0.37]
res = {
    "scorecard_G1_N500_1.5a": three_state(500, 1.5 * a, ps),
    "scorecard_G1_N500_1.0a": three_state(500, a, ps),
    "scorecard_G1_N500_1.25a": three_state(500, 1.25 * a, ps),
    "scorecard_G1_N1000_1.25a": three_state(1000, 1.25 * a, ps),
    # T1-1 每格（預設 30 種子、完整 100 種子）：lower95 ≤ 1.5α 才過 → 「測試失敗機率」
    "T1-1_cell_N30_lower": reject_prob(30, 1.5 * a, ps, "lower"),
    "T1-1_cell_N100_lower": reject_prob(100, 1.5 * a, ps, "lower"),
    # T1-1 合併（預設 4 格×30=120；完整 11 格×100=1100）：upper95 ≤ 1.5α 才過
    "T1-1_pooled_N120_upper": reject_prob(120, 1.5 * a, ps, "upper"),
    "T1-1_pooled_N1100_upper": reject_prob(1100, 1.5 * a, ps, "upper"),
    # T2-3：20 種子 lower ≤ 1.5α
    "T2-3_N20_lower": reject_prob(20, 1.5 * a, ps, "lower"),
}
with open(os.path.join(HERE, "rr_oc.json"), "w", encoding="utf-8") as fh:
    json.dump(res, fh, indent=1)
for k, v in res.items():
    print(k, json.dumps(v))
