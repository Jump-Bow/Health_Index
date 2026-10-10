"""紅隊（統計）RR-G1-LONG：T1-11（線上 2000 筆、不 reset，每 200 筆的告警段數平均 ≤ 1.5α）在 C8A 下是否成立。種子 94000+、各 60 種子。"""
import json, os, sys
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import rr_g1 as R
from g1impl import G1

def one(a):
    kind, s = a
    rng = np.random.default_rng(94000 + s)
    yg, yo = R.gen_pair(rng, kind, 200, 2000, False)
    al = G1("C8A", alpha=0.10).fit(10 + yg).run(10 + yo)
    ep = int(np.sum(al[1:] & ~al[:-1]) + al[0])
    return ep, bool(al.any()), int(al.sum())

if __name__ == "__main__":
    out = {}
    with Pool(6) as p:
        for kind in ("iid", "ar0.6", "slow0.95_1"):
            r = p.map(one, [(kind, s) for s in range(60)])
            ep = np.array([x[0] for x in r])
            out[kind] = {"episodes_total": int(ep.sum()), "per200_mean": float(ep.sum() / (60 * 10)), "limit_1.5a": 0.15,
                         "any_alarm_2000": float(np.mean([x[1] for x in r])), "alarm_points_mean": float(np.mean([x[2] for x in r])),
                         "episodes_max_seed": int(ep.max())}
            print(kind, out[kind], flush=True)
    json.dump(out, open(os.path.join(HERE, "rr_g1_long.json"), "w"), indent=1)
