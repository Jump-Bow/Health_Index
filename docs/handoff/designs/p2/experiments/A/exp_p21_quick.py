"""P2-1 快篩：指定方法、只跑「沒有漂移」的誤報（φ × m 網格）。用法：python exp_p21_quick.py <種子數> <方法,...>"""
import json
import sys

import _env  # noqa
import numpy as np

import exp_p21_g1 as E
from g1_proto import G1Calibrated

N = int(sys.argv[1]); methods = sys.argv[2].split(",")
cache = {}
for m in (200, 60):
    for phi in (0.0, 0.3, 0.6, 0.9, (0.5, 0.3), (0.3, 0.3, 0.2)):
        row = {"phi": list(phi) if isinstance(phi, tuple) else phi, "m": m}
        for k in methods:
            c = 0
            for s in range(N):
                rng = np.random.default_rng(50_000 + s)
                yg, yo = E.scenario(rng, phi, m, "gauss", "none")
                c += G1Calibrated(cache=cache, **E.METHOD_KW[k]).fit(yg).first_alarm(yo) is not None
            row[k] = round(c / N, 3)
        print(json.dumps(row), flush=True)
