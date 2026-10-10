"""紅隊：AR 最高階數 3→P（AIC 選），ARMA(1,1) 誤設下誤報能否回到 ≈0.095；iid/AR(1) 是否過度保守。"""
import os, sys, json, math
R = os.path.dirname(os.path.abspath(__file__)); SCR = os.path.dirname(os.path.dirname(R))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(R, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(R, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.path.abspath(os.environ[k]).lower().startswith(SCR.lower())
sys.path[:0] = [r"D:\奇美\PIMS資料分析\src", os.path.join(os.path.dirname(R), "A")]
import numpy as np, g1_proto
P = int(sys.argv[1]); NS = int(sys.argv[2])
_orig = g1_proto.fit_ar_aic
g1_proto.fit_ar_aic = lambda u, max_order=3, min_order=1: _orig(u, max_order=P, min_order=1)
from g1_proto import G1Calibrated
KW = {"ns": True, "aic": True, "conservative": True, "z_se": 1.0}
def ar1(rng, n, phi, burn=300):
    e = rng.normal(size=n + burn) * math.sqrt(1 - phi ** 2); x = np.zeros_like(e)
    for i in range(1, len(e)): x[i] = phi * x[i - 1] + e[i]
    return x[burn:]
def gen(rng, n, kind):
    if kind == "arma": return (ar1(rng, n, 0.95) + rng.normal(size=n)) / math.sqrt(2)
    if kind == "iid": return rng.normal(size=n)
    return ar1(rng, n, float(kind))
out = {}
for kind in ("arma", "iid", "0.6"):
    a = 1 - math.exp(-0.1); cache = {}; fa = 0
    for s in range(NS):
        rng = np.random.default_rng(90_000 + s)
        yg = 10 + gen(rng, 200, kind); yo = 10 + gen(rng, 200, kind)
        fa += G1Calibrated(alpha=a, cache=cache, **KW).fit(yg).first_alarm(yo) is not None
    out[kind] = fa / NS; print("P", P, kind, fa / NS, flush=True)
json.dump(out, open(os.path.join(R, f"r2_g1_order_P{P}.json"), "w"))
