"""P2-7 實驗 5：換種子時，產品驗收路徑的 DoD 結果穩不穩（v1 benchmark 只跑一個種子）。

synthetic seeds 0–9（drift_strength 1.2）、tep_tp seeds 0–4（drift_strength 0.7）。量：乾淨回歸段持續告警、偏移段第一個
持續告警時段、同等誤報預算管制圖（訓練列滑動窗最大|z| 的 95 百分位）在偏移段內的第一個持續告警時段。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"]

import numpy as np  # noqa: E402

from health_index.adapters import registry  # noqa: E402
from health_index.deploy import policy  # noqa: E402
from health_index.deploy.acceptance import acceptance_from_dataset  # noqa: E402
from health_index.validation.benchmark import _segment_roles, evaluate_dataset  # noqa: E402


def matched_spc(X, fit_rows, drift_rows, W, k):
    G = X[fit_rows]
    mu, sd = G.mean(0), G.std(0) + 1e-9
    z = np.abs((X - mu) / sd).max(1)  # 每列所有儀表的最大 |z|
    zf = z[fit_rows]
    roll = np.array([zf[i:i + W].max() for i in range(0, len(zf) - W + 1)])  # 滑動窗（步長 1）
    lim = float(np.quantile(roll, 0.95))
    zd = z[drift_rows]
    run = 0
    for i in range(len(zd) // W):
        run = run + 1 if zd[i * W:(i + 1) * W].max() > lim else 0
        if run >= k:
            return lim, i + 1
    return lim, None


out = []
for name, seeds, ds_kw in (("synthetic", range(10), {"drift_strength": 1.2}), ("tep_tp", range(5), {"drift_strength": 0.7})):
    for s in seeds:
        kw = {"seed": s, **ds_kw}
        v1 = evaluate_dataset(name, **kw)
        rep, bundle = acceptance_from_dataset(name, policy=policy.snapshot(None), return_bundle=True, **kw)
        ds, gt = registry.build(name, **kw)
        _g, clean, drift = _segment_roles(gt)
        X = ds.frame[list(gt.x_columns)].to_numpy(float)
        lim, spc_first = matched_spc(X, np.asarray(bundle.training_rows), np.arange(drift.start, drift.end),
                                     rep.window, rep.persistence_k)
        o = rep.groups["outside"]
        row = {"name": name, "seed": s, "v1_passed": v1.passed, "outside_single": o["single"],
               "outside_persistent": o["persistent"], "outside_eligible": o["eligible"],
               "drift_first_persistent_window": (rep.drift_stats or {}).get("first_persistent_window"),
               "drift_persistent": (rep.drift_stats or {}).get("persistent"),
               "spc_matched_limit": round(lim, 2), "spc_matched_first_window": spc_first,
               "fwer": (rep.fwer_rule or {}).get("enabled"), "blockers": [b.get("code") for b in rep.blockers]}
        out.append(row)
        print(row, flush=True)

with open(os.path.join(HERE, "exp5_result.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
