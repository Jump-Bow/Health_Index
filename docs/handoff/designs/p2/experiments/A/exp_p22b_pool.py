"""P2-2b 實驗：化驗值稀疏時「累積到 5 筆才比對一次」（較長的比對時段）的效果與誤報。

模型：exp_p22_softsensor.py 建好的 p22-ccpp_sparse20（ccpp 每 20 列留 1 筆 Y，正常基準＝前 40%）。
做法（與設計 P2-2b 相同的規則）：依窗序累積「尚未用過的已到化驗值」；同一段內（本資料無換產品／停機）滿
y_map_min_obs=5 筆就用這些列的 X 與 Y 算一次 map_health（YHealthIndex.map_health，偵測器數學不變），旗標＝<0.5；
持續＝連續 2 次比對都旗標（中間沒有新比對的窗不重置）。
量測：
- 正常（基準段外、沒有動 Y）：比對次數、單次旗標比例、持續告警次數。
- 純 Y 偏移（X 不動、最後 30% 列的 Y 加 1、2σ_Y，或加 1–4 倍基準段外殘差標準差）：偏移後第幾次比對第一次旗標、第一次持續告警。
- 對照：現行規則（窗內 ≥5 筆才比對）的比對次數（預期 0）。
輸出 exp_p22b_pool.json。
"""
import json
import os

import _env  # noqa: F401
import numpy as np

from exp_p22_softsensor import _register_sparse
from health_index.adapters import registry
from health_index.deploy.bundle import load
from health_index.interface import Y_VALUE

OUT = os.path.join(_env.A, "exp_p22b_pool.json")
BP = os.path.join(_env.A, "models", "p22", "p22-ccpp_sparse20.joblib")


def pooled_eval(yh, X, y, windows, K=5, thr=0.5):
    pool, res = [], []
    for (s, e) in windows:
        rows = [r for r in range(s, e) if np.isfinite(y[r])]
        pool += rows
        if len(pool) >= K:
            mh = yh.map_health(X[pool], y[pool])
            res.append({"window": (s, e), "rows": (pool[0], pool[-1]), "n": len(pool), "mh": mh, "flag": mh < thr})
            pool = []
    run, per = 0, []
    for r in res:
        run = run + 1 if r["flag"] else 0
        r["persisted"] = run >= 2
    return res


if __name__ == "__main__":
    _register_sparse("ccpp", 20, "ccpp_sparse20")
    b = load(BP)
    ds, gt = registry.build("ccpp_sparse20")
    fr = ds.frame
    cols = list(b.x_columns)
    X = fr[cols].to_numpy(float)
    y0 = fr[Y_VALUE].to_numpy(float)
    gm = np.asarray(gt.golden_mask)
    n, W = len(fr), 60
    g_end = int(np.flatnonzero(gm)[-1]) + 1
    windows = [(s, s + W) for s in range(g_end - g_end % W + (W if g_end % W else 0), n - W + 1, W)]
    sd = float(np.nanstd(y0[gm]))
    out = {"window": W, "n_windows_outside_golden": len(windows), "sigma_y_golden": round(sd, 3),
           "current_rule_evaluations": sum(int(np.isfinite(y0[s:e]).sum()) >= 5 for s, e in windows)}
    res = pooled_eval(b.y_health, X, y0, windows)
    out["normal"] = {"evaluations": len(res), "single_flag_frac": round(np.mean([r["flag"] for r in res]), 4),
                     "persisted_count": int(sum(r["persisted"] for r in res)),
                     "median_rows_span": float(np.median([r["rows"][1] - r["rows"][0] + 1 for r in res]))}
    d0 = int(0.7 * n)
    gobs = gm & np.isfinite(y0)
    rs = float(np.std(y0[gobs] - b.y_health.ss_.predict(X[gobs])))  # 殘差標準差（建模段，偏樂觀）
    hold = (~gm) & np.isfinite(y0)
    rs_h = float(np.std(y0[hold] - b.y_health.ss_.predict(X[hold])))
    out["resid_sd_train"], out["resid_sd_holdout"] = round(rs, 3), round(rs_h, 3)
    out["band_half"] = round(float(b.y_health._band_half(X[:1])[0]), 3)
    for unit, mag in (("y", 1.0), ("y", 2.0), ("resid", 1.0), ("resid", 2.0), ("resid", 3.0), ("resid", 4.0)):
        y = y0.copy()
        y[d0:] += mag * (sd if unit == "y" else rs_h)
        r2 = pooled_eval(b.y_health, X, y, windows)
        after = [r for r in r2 if r["rows"][0] >= d0]
        fi = next((i for i, r in enumerate(after) if r["flag"]), None)
        pi = next((i for i, r in enumerate(after) if r["persisted"]), None)
        out[f"shift_{mag}sigma_{unit}"] = {"evaluations_after_shift": len(after), "first_flag_eval": fi,
                                    "first_persisted_eval": pi,
                                    "flag_frac_after": round(np.mean([r["flag"] for r in after]), 3) if after else None}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
