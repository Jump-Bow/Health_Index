"""第二輪複核（總設計者）：C8A 配適結果觸發畫面揭露與「近單位根」旗標的比例（不跑校準，只配適）。種子 97000+，m=200（另 m=60）。
揭露條件候選：arma 且 φ_used ≥ 0.8 且 φ+θ ≥ {0.2, 0.3}；近單位根：arma 且 φ_used ≥ 0.98，或 AR 推安全量時被平穩限制縮小。"""
import _env  # noqa
import json, sys
import numpy as np
import g1_proto as gp
from g1_variants import ar_aic, arma11_css
from lead_g1 import gen


def fitinfo(y):
    u = gp.normal_scores(y)
    aic_ar, phi, cov = ar_aic(u, 3)
    one = np.ones(len(phi)); v = cov @ one; step = v / float(np.sqrt(max(one @ v, 1e-12)))
    shrunk = not gp.stationary(phi + step)
    f, th, c2, aic_arma = arma11_css(u)
    if aic_arma < aic_ar:
        fu = min(0.98, f + float(np.sqrt(max(c2[0, 0], 1e-12))))
        return {"arma": True, "phi_used": fu, "theta": th, "near_unit": fu >= 0.98 - 1e-9}
    return {"arma": False, "phi_used": float(np.sum(gp.inflate(phi, cov, 1.0))), "theta": 0.0, "near_unit": bool(shrunk)}


if __name__ == "__main__":
    out = {}
    for m in (200, 60):
        for kind in ("iid", "ar0.6", "slow0.9", "slow0.95", "slow0.99", "rw"):
            rs = []
            for s in range(200):
                x = gen(np.random.default_rng(97000 + s), m, kind)
                rs.append(fitinfo(x))
            a = [r for r in rs if r["arma"]]
            d = lambda c: sum(1 for r in a if r["phi_used"] >= 0.8 and r["phi_used"] + r["theta"] >= c)
            out[f"{kind}_m{m}"] = {"n": 200, "arma": len(a), "disclose_0.2": d(0.2), "disclose_0.3": d(0.3),
                                   "near_unit": sum(r["near_unit"] for r in rs), "persistent_union": sum(1 for r in rs if r["near_unit"] or (r["arma"] and r["phi_used"] >= 0.8 and r["phi_used"] + r["theta"] >= 0.2))}
            print(kind, m, out[f"{kind}_m{m}"], flush=True)
    json.dump(out, open("lead_flags.json", "w"), indent=1)
