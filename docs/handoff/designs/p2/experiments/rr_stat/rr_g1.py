"""紅隊（統計）RR-G1：C8／C8A 在設計未涵蓋的雜訊結構下的誤報與漏報。種子 90000+。
用法：python rr_g1.py fa|det NS
"""
import json
import math
import os
import sys
import time
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.environ[k].lower().startswith(HERE.lower()), k
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402

from g1impl import G1  # noqa: E402

ALPHA = 0.10


def ar1(rng, n, phi, burn=500):
    e = rng.normal(size=n + burn)
    x = np.zeros_like(e)
    for t in range(1, len(e)):
        x[t] = phi * x[t - 1] + e[t]
    return x[burn:] / math.sqrt(1 / (1 - phi * phi))


def gen(rng, n, kind):
    if kind == "iid":
        return rng.normal(size=n)
    if kind == "ar0.6":
        return ar1(rng, n, 0.6)
    if kind == "ar-0.5":
        return ar1(rng, n, -0.5)
    if kind.startswith("slow"):  # slow{phi}_{snr}：AR(1) 信號變異 : 量測雜訊變異 = snr : 1
        a, b = kind[4:].split("_")
        f, snr = float(a), float(b)
        return (math.sqrt(snr) * ar1(rng, n, f) + rng.normal(size=n)) / math.sqrt(1 + snr)
    if kind == "rw_noise":  # 隨機漫步（創新 sd 0.1）＋量測雜訊 sd 1
        return np.cumsum(0.1 * rng.normal(size=n)) + rng.normal(size=n)
    if kind.startswith("q"):  # q{res}_{base}：量化到 res 個標準差（化驗值解析度）
        a, b = kind[1:].split("_")
        base = gen(rng, n, b)
        return np.round(base / float(a)) * float(a)
    if kind.startswith("lots"):  # 原料批次級位準：平均每 L 筆換一次位準 N(0, .5)，加 iid 雜訊 N(0, .5)
        L = float(kind[4:])
        sw = rng.random(n) < 1 / L
        lev = np.empty(n)
        cur = rng.normal(scale=math.sqrt(0.5))
        for t in range(n):
            if sw[t]:
                cur = rng.normal(scale=math.sqrt(0.5))
            lev[t] = cur
        return lev + rng.normal(scale=math.sqrt(0.5), size=n)
    if kind.startswith("season"):  # season{P}：週期 P、振幅 1 的正弦＋iid 雜訊（隨機相位）
        P = float(kind[6:])
        ph = rng.uniform(0, 2 * math.pi)
        t = np.arange(n)
        return (math.sqrt(2) * 0.7 * np.sin(2 * math.pi * t / P + ph) + rng.normal(scale=0.7, size=n))
    if kind == "t3":
        return rng.standard_t(3, size=n)
    raise ValueError(kind)


def gen_pair(rng, kind, m, H, contiguous):
    if contiguous:
        x = gen(rng, m + H, kind)
        return x[:m], x[m:]
    return gen(rng, m, kind), gen(rng, H, kind)


def one_fa(args):
    kind, variant, s, m, contiguous = args
    rng = np.random.default_rng(90000 + s)
    yg, yo = gen_pair(rng, kind, m, 200, contiguous)
    g = G1(variant, alpha=ALPHA).fit(10 + yg)
    return (g.first_alarm(10 + yo) is not None, g.dep, float(np.sum(g.phi)), g.th)


def one_det(args):
    kind, variant, s, shift = args
    rng = np.random.default_rng(91000 + s)
    yg, yo = gen_pair(rng, kind, 200, 200, False)
    yo = yo.copy()
    if shift.startswith("step"):
        yo[50:] += float(shift[4:])
    else:
        yo[50:] += np.linspace(0, 1.5, 150)
    f = G1(variant, alpha=ALPHA).fit(10 + yg).first_alarm(10 + yo)
    return None if f is None else f


if __name__ == "__main__":
    part, NS = sys.argv[1], int(sys.argv[2])
    out = {}
    t0 = time.time()
    with Pool(int(os.environ.get("RR_WORKERS", "6"))) as pool:
        if part == "fa":
            cells = [(k, 200, False) for k in (
                "iid", "ar0.6", "slow0.95_1",            # 重現設計格
                "slow0.95_3", "slow0.95_0.33", "slow0.99_1", "rw_noise", "ar-0.5",
                "q0.5_iid", "q0.25_iid", "q0.5_ar0.6", "q1_iid",
                "lots40", "lots10", "season6", "season100", "t3")] + [("slow0.95_1", 200, True), ("ar0.6", 200, True)]
            for kind, m, contig in cells:
                for v in ("C8", "C8A"):
                    r = pool.map(one_fa, [(kind, v, s, m, contig) for s in range(NS)])
                    fa = sum(x[0] for x in r)
                    out[f"{kind}_m{m}{'_contig' if contig else ''}_{v}"] = {
                        "fa": fa, "n": NS, "rate": fa / NS,
                        "arma_chosen": sum(x[1] == "arma" for x in r),
                        "phi_sum_median": float(np.median([x[2] for x in r]))}
                    print(kind, contig, v, fa / NS, round(time.time() - t0), flush=True)
        else:
            for kind in ("iid", "slow0.95_1", "slow0.95_3", "lots40", "season6", "q0.5_iid"):
                for shift in ("step1", "step2", "drift1.5"):
                    for v in ("C8", "C8A"):
                        r = pool.map(one_det, [(kind, v, s, shift) for s in range(NS)])
                        pre = sum(1 for f in r if f is not None and f < 50)
                        miss = sum(1 for f in r if f is None)
                        dl = [f - 50 for f in r if f is not None and f >= 50]
                        out[f"{kind}_{shift}_{v}"] = {"pre": pre, "miss": miss, "n": NS,
                                                      "median_delay": float(np.median(dl)) if dl else None}
                        print(kind, shift, v, out[f"{kind}_{shift}_{v}"], round(time.time() - t0), flush=True)
    out["_meta"] = {"NS": NS, "alpha": ALPHA, "seconds": round(time.time() - t0, 1), "seeds": "90000+ (fa), 91000+ (det)"}
    with open(os.path.join(HERE, f"rr_g1_{part}.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
