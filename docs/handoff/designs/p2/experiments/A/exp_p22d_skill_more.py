"""P2-2d：其他示範資料（synthetic、steel）與既有測試常用資料的「預測力」（連續 5 塊交叉驗證 R²），
用來估計「預測力門檻」會影響哪些資料／既有測試。輸出 exp_p22d_skill_more.json。"""
import json, os
import _env  # noqa
from exp_p22c_skill import blocked_cv_r2, golden_xy
rows = []
for name, kw in (("synthetic", dict(seed=5, drift_strength=1.2)), ("synthetic", dict(seed=0)), ("steel", {}), ("ccpp_covert", {})):
    try:
        from health_index.adapters import registry
        import numpy as np
        from health_index.interface import Y_VALUE
        ds, gt = registry.build(name, **kw)
        fr = ds.frame
        gm = np.asarray(gt.golden_mask)
        X = fr.loc[gm, list(gt.x_columns)].to_numpy(float)
        y = fr.loc[gm, Y_VALUE].to_numpy(float) if Y_VALUE in fr else None
        if y is None:
            rows.append({"dataset": name, "kw": kw, "note": "沒有 Y"}); continue
        r2, n = blocked_cv_r2(X, y)
        rows.append({"dataset": name, "kw": kw, "n_y": n, "p": X.shape[1], "blocked_cv_r2": round(r2, 4)})
    except Exception as e:
        rows.append({"dataset": name, "kw": kw, "error": repr(e)})
    print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
json.dump(rows, open(os.path.join(_env.A, "exp_p22d_skill_more.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
