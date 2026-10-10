"""C8A 在非「慢製程＋雜訊」資料上誤選 ARMA(1,1) 的比例（畫面會因此顯示「慢慢起伏、小偏移分不出來」）。種子 90900+。"""
import os, sys, math, json
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "rr_field" in os.environ["HEALTH_INDEX_DATA_DIR"]
P2 = os.path.dirname(HERE)
for p in (os.path.join(P2, "A"), os.path.join(P2, "F")): sys.path.insert(0, p)
import g1_proto as gp
from g1_variants import ar_aic, arma11_css
def ar(rng, n, phi, burn=1000):
    e = rng.normal(size=n+burn); x = np.zeros_like(e)
    for t in range(len(e)):
        x[t] = e[t] + sum(phi[i]*x[t-1-i] for i in range(len(phi)) if t-1-i >= 0)
    return x[burn:]
gens = {"iid": lambda r, n: r.normal(size=n), "ar1_0.6": lambda r, n: ar(r, n, [0.6]),
        "ar2": lambda r, n: ar(r, n, [0.5, 0.3]), "ar1_0.9": lambda r, n: ar(r, n, [0.9]),
        "slow0.95+noise": lambda r, n: ar(r, n, [0.95])/math.sqrt(1/(1-0.95**2)) + r.normal(size=n)}
out = {}
NS = 200
for m in (200, 60):
    for name, g in gens.items():
        k = 0
        for s in range(NS):
            u = gp.normal_scores(10 + g(np.random.default_rng(90900 + s), m))
            aic_ar = ar_aic(u, 3)[0]; aic_arma = arma11_css(u)[3]
            k += aic_arma < aic_ar
        out[f"m{m}_{name}"] = k / NS
        print(m, name, k / NS, flush=True)
json.dump(out, open(os.path.join(HERE, "arma_select_rate.json"), "w"), indent=1)
