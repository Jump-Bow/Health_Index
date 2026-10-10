"""界線／中位數 比值的分布（med20 規則排除後），用來定「關係檢查界線不可靠」的提示倍數。種子 96000+，同 lead_spe 模型。"""
import _env  # noqa
import json
import numpy as np
from lead_spe import make, heldout, rule_median, limit, R, P

out = {}
for scn in ("clean", "clean_t", "one5", "one10"):
    rs = []
    for s in range(60):
        rng = np.random.default_rng(96000 + s)
        W = rng.normal(size=(R, P))
        X = make(rng, 20, W, "t" if scn == "clean_t" else "normal")
        sdf = X.std(0)
        if scn == "one5":
            X[2, 5] += 5 * sdf[5]
        if scn == "one10":
            X[2, 5] += 10 * sdf[5]
        h = heldout(X)
        exc = rule_median(h, 20)
        rest = np.delete(h, exc)
        rs.append(limit(h, exc) / float(np.median(rest)))
    rs = np.array(rs)
    out[scn] = {"q50": float(np.median(rs)), "q90": float(np.quantile(rs, 0.9)), "max": float(rs.max()), "ge5": int((rs >= 5).sum()), "ge8": int((rs >= 8).sum())}
    print(scn, out[scn], flush=True)
json.dump(out, open("lead_spe_ratio.json", "w"), indent=1)
