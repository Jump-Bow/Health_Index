"""U1「(a-i) 模擬 7%」再確認：(1) 用設計者的生成器與種子 70000–70099 重現 C8A；(2) 自寫生成器、新種子 90800+ 共 NS 個。"""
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
_SC = {}
def _ar_raw(rng, n, phi):
    e = rng.normal(size=n); x = np.zeros_like(e)
    for t in range(n):
        acc = e[t]
        for i in range(len(phi)):
            if t-1-i >= 0: acc += phi[i]*x[t-1-i]
        x[t] = acc
    return x
def ar_unit(rng, n, phi, burn=500):
    phi = tuple(phi)
    if phi not in _SC: _SC[phi] = float(_ar_raw(np.random.default_rng(1), 200_000, phi)[1000:].std())
    return _ar_raw(rng, n+burn, phi)[burn:] / _SC[phi]
def gen_designer(rng, n): return (ar_unit(rng, n, [0.95]) + rng.normal(size=n)) / math.sqrt(2)
def gen_mine(rng, n, phi=0.95, burn=2000):
    e = rng.normal(size=n+burn); x = np.empty_like(e); x[0] = e[0]
    for t in range(1, len(e)): x[t] = phi*x[t-1] + e[t]
    return (x[burn:]/math.sqrt(1/(1-phi**2)) + rng.normal(size=n)) / math.sqrt(2)
NS = int(sys.argv[1])
out = {}
def run(tag, gen, base, n, variants):
    for v in variants:
        cache = {}; fa = 0; narma = 0
        for s in range(n):
            rng = np.random.default_rng(base + s)
            yg = 10 + gen(rng, 200); yo = 10 + gen(rng, 200)
            mon = G1V(v, alpha=ALPHA, cache=cache).fit(yg)
            narma += (mon.theta != 0.0)
            fa += mon.first_alarm(yo) is not None
        out[f"{tag}_{v}"] = {"fa": fa/n, "k": fa, "n": n, "arma_selected": narma}
        print(tag, v, out[f"{tag}_{v}"], flush=True)
run("designer_seeds70000", gen_designer, 70000, 100, ("C8A",))
run("new_seeds90800", gen_mine, 90800, NS, ("C8A", "C8"))
json.dump(out, open(os.path.join(HERE, "g1_u1_rep2.json"), "w"), indent=1)
