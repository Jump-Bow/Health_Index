"""U1 白話數字的重跑（新種子 90700+、40 種子；重用設計者原型 G1V，生成器自己寫）。
慢製程 φ=0.95＋等變異化驗雜訊，m=200、H=200：誤報、1σ／2σ 階躍（第 50 筆起）200 筆內漏抓。"""
import os, sys, math, json
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "rr_field" in os.environ["HEALTH_INDEX_DATA_DIR"]
P2 = os.path.dirname(HERE)
for p in (r"D:\奇美\PIMS資料分析\src", os.path.join(P2, "A"), os.path.join(P2, "F")):
    sys.path.insert(0, p)
from g1_variants import G1V
ALPHA = 1 - math.exp(-0.1)
def slow(rng, n, phi=0.95, burn=2000):
    e = rng.normal(size=n + burn); x = np.empty_like(e); x[0] = e[0]
    for t in range(1, len(e)): x[t] = phi * x[t-1] + e[t]
    x = x[burn:] / math.sqrt(1 / (1 - phi**2))
    return (x + rng.normal(size=n)) / math.sqrt(2)
NS = int(sys.argv[1]) if len(sys.argv) > 1 else 40
out = {}
for v in ("C8", "C8A"):
    fa = 0; miss = {1.0: 0, 2.0: 0}
    cache = {}
    for s in range(NS):
        rng = np.random.default_rng(90700 + s)
        yg = 10 + slow(rng, 200); yo = 10 + slow(rng, 200)
        mon = G1V(v, alpha=ALPHA, cache=cache).fit(yg)
        fa += mon.first_alarm(yo) is not None
        for st in (1.0, 2.0):
            y2 = yo.copy(); y2[50:] += st
            f = mon.first_alarm(y2)
            miss[st] += (f is None)
    out[v] = {"fa": fa / NS, "miss_step1": miss[1.0] / NS, "miss_step2": miss[2.0] / NS, "NS": NS}
    print(v, out[v], flush=True)
json.dump(out, open(os.path.join(HERE, "g1_u1_rep.json"), "w"), indent=1)
