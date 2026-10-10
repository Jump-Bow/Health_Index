"""P2-1 實驗：誤報設定值（平均每 N 筆化驗值誤報一次）對偵測延遲的影響（C5 校準版；供使用者決定 Q-A2）。

N ∈ {1000, 2000, 5000} → 200 筆內誤報機率 α = 1 − exp(−200/N)（近似幾何分布）。
情境（模擬，每組 200 種子 50_000+s）：φ ∈ {0, 0.6}、歷史 200 筆；無漂移（實測誤報）、緩漂 1.5σ（50 筆後 150 筆內）、
階躍 1σ、階躍 2σ。輸出 exp_p21_target.json。
"""
import json
import math
import os

import _env  # noqa: F401
import numpy as np

import exp_p21_g1 as E
from g1_proto import G1Calibrated

N_SEED = 200
OUT = os.path.join(_env.A, "exp_p21_target.json")

if __name__ == "__main__":
    rows = []
    cache = {}
    for N in (1000, 2000, 5000):
        a = 1 - math.exp(-200 / N)
        for phi in (0.0, 0.6):
            row = {"N": N, "alpha_200": round(a, 3), "phi": phi}
            for drift in ("none", "creep", "step", "step2"):
                firsts = []
                for s in range(N_SEED):
                    rng = np.random.default_rng(50_000 + s)
                    yg, yo = E.scenario(rng, phi, 200, "gauss", drift)
                    firsts.append(G1Calibrated(alpha=a, ns=True, ar1=True, conservative=True, cache=cache)
                                  .fit(yg).first_alarm(yo))
                if drift == "none":
                    row["fa_200"] = round(sum(f is not None for f in firsts) / N_SEED, 3)
                else:
                    det = [f - 50 for f in firsts if f is not None and f >= 50]
                    row[drift] = {"missed": sum(f is None for f in firsts),
                                  "pre": sum(f is not None and f < 50 for f in firsts),
                                  "median_delay": float(np.median(det)) if det else None}
            print(json.dumps(row), flush=True)
            rows.append(row)
    json.dump(rows, open(OUT, "w", encoding="utf-8"), indent=1)
