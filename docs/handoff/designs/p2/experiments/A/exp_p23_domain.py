"""P2-3 現況量測（HEAD，未改程式）：預測超出經驗範圍時，畫面後端還會不會給出 Ŷ 數字？

用 exp_p22_softsensor.py 建好的 tep_tp 模型（正常基準 0–3000 列、有品質模型）：
1. score_timeline：產品 B/C（different_product）的窗是否還帶 Ŷ；模型產品 A 的窗中 prediction_status=out_of_domain 幾窗、
   這些窗是否仍帶 yhat_mean／yhat_band。
2. window_detail（點窗下鑽，操作員／工程師視圖都讀它）：對產品 B 的列區間呼叫，soft_sensor 是否仍給 yhat_mean。
3. 越域窗的「哪個參數超出」候選資訊：每個參數該窗平均相對正常基準的 z、超出正常基準 [最小, 最大] 的列比例。
輸出 exp_p23_domain.json。
"""
import json
import os

import _env  # noqa: F401
import numpy as np

from health_index.adapters import registry
from health_index.deploy import demo
from health_index.deploy.bundle import load
from health_index.interface import GRADE_LABEL

BP = os.path.join(_env.A, "models", "p22", "p22-tep_tp.joblib")
OUT = os.path.join(_env.A, "exp_p23_domain.json")

if __name__ == "__main__":
    b = load(BP)
    ds, gt = registry.build("tep_tp")
    fr = ds.frame
    grade = fr[GRADE_LABEL].astype(str).to_numpy()
    runs = []
    s = 0
    for i in range(1, len(grade) + 1):
        if i == len(grade) or grade[i] != grade[s]:
            runs.append((grade[s], s, i))
            s = i
    tl = demo.score_timeline(BP, "tep_tp", stop_gap_minutes=1e9, stop_gap_source="global")
    pts = tl["all_points"]
    ood = [p for p in pts if p.get("prediction_status") == "out_of_domain"]
    excl = tl["excluded_windows"]
    excl_prod = [e for e in excl if e["reason"] in ("different_product", "product_change")]
    out = {"grade_runs": runs, "n_points": len(pts), "n_excluded": len(excl),
           "excluded_reasons": tl["n_excluded_by_reason"],
           "n_out_of_domain_scored": len(ood),
           "ood_with_yhat_number": sum(p.get("yhat_mean") is not None for p in ood),
           "ood_examples": [{k: p.get(k) for k in ("start", "end", "region", "confidence", "yhat_mean", "yhat_band",
                                                   "y_quality_raw", "yhat_drift_z")} for p in ood[:5]],
           "excluded_points_have_yhat": False}  # 被排除的窗不在 points 裡（P0-8），本欄固定 False
    # 2. 對產品 B 的列區間下鑽
    gm = np.asarray(gt.golden_mask)
    hi = b.health
    g = hi._golden_
    cols = list(b.x_columns)
    details = []
    for e in excl_prod[:3]:
        d = demo.window_detail(BP, "tep_tp", e["start"], e["end"], compute_fwer=False)
        ss = d.get("soft_sensor", {})
        X = fr.iloc[e["start"]:e["end"]][cols].to_numpy(float)
        z = (X.mean(0) - g.mean(0)) / (g.std(0) + 1e-12)
        outside = ((X < g.min(0)) | (X > g.max(0))).mean(0)
        top = sorted(range(len(cols)), key=lambda j: -abs(z[j]))[:4]
        details.append({"start": e["start"], "end": e["end"], "grade": grade[e["start"]], "reason": e["reason"],
                        "detail_confidence": d.get("confidence"), "soft_sensor_yhat_mean": ss.get("yhat_mean"),
                        "soft_sensor_band": ss.get("band_half_mean"), "n_y_obs": ss.get("n_y_obs"),
                        "top_z": [[cols[j], round(float(z[j]), 2), round(float(outside[j]), 2)] for j in top]})
    out["window_detail_on_other_product"] = details
    print(json.dumps(out, ensure_ascii=False, indent=1))
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
