"""紅隊（統計）RR-G1-TIE：化驗值有解析度（量化）時，常態分數用中位名次（平手各算一半）能否把誤報拉回。種子 90000+／91000+。"""
import json, os, sys, time
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import rr_g1 as R
from g1impl import G1

def fa(a):
    kind, tie, s = a
    rng = np.random.default_rng(90000 + s)
    yg, yo = R.gen_pair(rng, kind, 200, 200, False)
    return G1("C8A", alpha=0.10, tie=tie).fit(10 + yg).first_alarm(10 + yo) is not None

def det(a):
    kind, tie, s, step = a
    rng = np.random.default_rng(91000 + s)
    yg, yo = R.gen_pair(rng, kind, 200, 200, False)
    yo = yo.copy(); yo[50:] += step
    yo = np.round(yo / 0.5) * 0.5 if kind.startswith("q0.5") else yo
    f = G1("C8A", alpha=0.10, tie=tie).fit(10 + yg).first_alarm(10 + yo)
    return f

if __name__ == "__main__":
    out = {}; t0 = time.time()
    with Pool(6) as p:
        for kind in ("q0.5_iid", "q1_iid", "q0.5_ar0.6", "q0.25_iid", "iid"):
            for tie in ("left", "mid"):
                r = p.map(fa, [(kind, tie, s) for s in range(200)])
                out[f"fa_{kind}_{tie}"] = {"fa": int(sum(r)), "n": 200}
                print(kind, tie, sum(r) / 200, round(time.time() - t0), flush=True)
        for tie in ("left", "mid"):
            for step in (1.0, 2.0):
                r = p.map(det, [("q0.5_iid", tie, s, step) for s in range(100)])
                out[f"det_q0.5_iid_step{step}_{tie}"] = {"pre": sum(1 for f in r if f is not None and f < 50),
                    "miss": sum(1 for f in r if f is None), "n": 100,
                    "median_delay": float(np.median([f - 50 for f in r if f is not None and f >= 50] or [np.nan]))}
                print(tie, step, out[f"det_q0.5_iid_step{step}_{tie}"], flush=True)
    json.dump(out, open(os.path.join(HERE, "rr_g1_tie.json"), "w"), indent=1)
