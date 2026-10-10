"""P2-1：採用版 C8（常態分數＋AIC 選 AR(1..3)＋沿持續性推 1 標準誤）的偵測延遲與誤報（m=200、N=2000→α=0.095、200 種子）。
情境同 exp_p21_target.py，另加 AR(2) φ=(0.5,0.3)。輸出 exp_p21_c8_detect.json。"""
import json, math, os
import _env  # noqa
import numpy as np
import exp_p21_g1 as E
from g1_proto import G1Calibrated
a = 1 - math.exp(-200 / 2000)
rows, cache = [], {}
for phi in (0.0, 0.6, (0.5, 0.3)):
    row = {"phi": list(phi) if isinstance(phi, tuple) else phi, "alpha_200": round(a, 3)}
    for drift in ("none", "creep", "step", "step2"):
        f = []
        for s in range(200):
            rng = np.random.default_rng(50_000 + s)
            yg, yo = E.scenario(rng, phi, 200, "gauss", drift)
            f.append(G1Calibrated(alpha=a, cache=cache, **E.METHOD_KW["C8"]).fit(yg).first_alarm(yo))
        if drift == "none":
            row["fa_200"] = round(sum(x is not None for x in f) / 200, 3)
        else:
            det = [x - 50 for x in f if x is not None and x >= 50]
            row[drift] = {"missed": sum(x is None for x in f), "pre": sum(x is not None and x < 50 for x in f),
                          "median_delay": float(np.median(det)) if det else None}
    print(json.dumps(row), flush=True); rows.append(row)
json.dump(rows, open(os.path.join(_env.A, "exp_p21_c8_detect.json"), "w"), indent=1)
