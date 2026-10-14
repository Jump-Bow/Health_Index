"""紅隊（簡單性視角）：A 的 C8 在批次情境（歷史 m=20/30 批、線上 40 批、批與批獨立）下的誤報與偵測。
只讀 A 的原型；不 import repo 的 frontend。輸出 rt_g1_m20.json。"""
import json, math, os, sys
A = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "A")
sys.path.insert(0, A)
import _env  # noqa  (sets HEALTH_INDEX_* to A/ and asserts)
import numpy as np
import exp_p21_g1 as E
from g1_proto import G1Calibrated
a = 1 - math.exp(-200 / 2000)
out = []
for m in (20, 30):
    for drift in (0.0, 2.0, 3.0):
        c0 = []; c8 = []
        cache = {}
        for s in range(200):
            rng = np.random.default_rng(70_000 + s)
            yg = rng.standard_normal(m)
            yo = rng.standard_normal(40)
            yo[10:] += drift
            c0.append(E.c0_first(yg, yo))
            c8.append(G1Calibrated(alpha=a, cache=cache, **E.METHOD_KW["C8"]).fit(yg).first_alarm(yo))
        def summ(v):
            if drift == 0.0:
                return {"any_alarm_in_40": round(sum(x is not None for x in v) / 200, 3)}
            det = [x - 10 for x in v if x is not None and x >= 10]
            return {"pre": sum(x is not None and x < 10 for x in v), "missed_in_30": sum(x is None for x in v),
                    "median_delay": float(np.median(det)) if det else None}
        phis = [float(np.sum(G1Calibrated(alpha=a, cache={}, **E.METHOD_KW["C8"]).fit(np.random.default_rng(70_000+s).standard_normal(m)).phi)) for s in range(20)]
        row = {"m": m, "step_sigma": drift, "C0": summ(c0), "C8": summ(c8), "C8_phi_used_sum_median_iid": round(float(np.median(phis)), 3)}
        print(json.dumps(row), flush=True); out.append(row)
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rt_g1_m20.json"), "w"), indent=1)
