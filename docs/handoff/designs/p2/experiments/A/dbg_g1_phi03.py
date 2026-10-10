"""除錯：φ=0.3、m=200 時 C3 誤報偏高的來源（φ̂ 分布、各層誤報）。"""
import _env  # noqa
import numpy as np
from g1_proto import G1Calibrated, ns_transform
from exp_p21_g1 import scenario
cache = {}
phis, lay = [], {"cusum": 0, "ks": 0, "any": 0}
N = 200
for s in range(N):
    rng = np.random.default_rng(50_000 + s)
    yg, yo = scenario(rng, 0.3, 200, "gauss", "none")
    m = G1Calibrated(ns=True, cache=cache).fit(yg)
    phis.append(m.phi[0] if len(m.phi) else 0.0)
    # 分層
    z = m._z(yo)
    cp = cn = 0.0; c_al = False
    for v in z:
        cp = max(0, cp + v - 0.5); cn = max(0, cn - v - 0.5)
        if cp > m.h or cn > m.h: c_al = True; break
    a = m.first_alarm(yo)
    lay["cusum"] += c_al; lay["any"] += a is not None
    lay["ks"] += (a is not None) and not c_al
print("phi_hat mean", np.mean(phis), "sd", np.std(phis), "frac zero", np.mean(np.array(phis) == 0))
print({k: v / N for k, v in lay.items()})
print("h/d examples", list(cache.items())[:5])
