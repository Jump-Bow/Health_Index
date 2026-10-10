"""總設計者 E-F1：G1 校準變體在誤設（慢製程＋化驗雜訊）與高階相依下的誤報、偵測代價；短歷史（批次）情境。

種子 70000+（與設計 A 的 50000+、紅隊 90000+ 不重疊）。
用法：python exp_f1_g1.py <NS> <part>；part=fa（誤報網格）｜det（偵測）｜short（短歷史批次情境）
輸出：exp_f1_<part>.json
"""
import _env  # noqa: F401
import json
import math
import os
import sys
import time

import numpy as np

from g1_variants import G1V

NS = int(sys.argv[1])
PART = sys.argv[2]
ALPHA = 1 - math.exp(-200 / 2000)
_SC: dict = {}


def _ar_raw(rng, n, phi):
    p = len(phi)
    e = rng.normal(size=n)
    x = np.zeros_like(e)
    for t in range(n):
        acc = e[t]
        for i in range(p):
            if t - 1 - i >= 0:
                acc += phi[i] * x[t - 1 - i]
        x[t] = acc
    return x


def ar_unit(rng, n, phi, burn=500):
    phi = tuple(float(v) for v in phi)
    if phi not in _SC:
        _SC[phi] = float(_ar_raw(np.random.default_rng(1), 200_000, phi)[1000:].std())
    return _ar_raw(rng, n + burn, phi)[burn:] / _SC[phi]


def gen(rng, n, kind):
    if kind == "iid":
        return rng.normal(size=n)
    if kind.startswith("arma"):  # 慢製程 AR(1) φ ＋ 等變異的化驗量測白雜訊
        f = float(kind[4:])
        return (ar_unit(rng, n, [f]) + rng.normal(size=n)) / math.sqrt(2)
    if kind == "ar2":
        return ar_unit(rng, n, [0.5, 0.3])
    if kind == "ar3":
        return ar_unit(rng, n, [0.3, 0.3, 0.2])
    return ar_unit(rng, n, [float(kind)])


out: dict = {}
t0 = time.time()
if PART == "fa":
    for m in (200, 60):
        for kind in ("iid", "0.6", "0.9", "0.95", "ar2", "ar3", "arma0.95", "arma0.9"):
            row = {}
            for v in ("C8", "C8P", "C8A"):
                cache: dict = {}
                fa = 0
                for s in range(NS):
                    rng = np.random.default_rng(70_000 + s)
                    yg = 10 + gen(rng, m, kind)
                    yo = 10 + gen(rng, 200, kind)
                    fa += G1V(v, alpha=ALPHA, cache=cache).fit(yg).first_alarm(yo) is not None
                row[v] = fa / NS
            out[f"m{m}_{kind}"] = row
            print(m, kind, row, round(time.time() - t0), flush=True)
elif PART == "det":
    for kind in ("iid", "0.6", "arma0.95"):
        for shift in ("step1", "step2", "drift1.5"):
            row = {}
            for v in ("C8", "C8P", "C8A"):
                cache = {}
                pre = miss = 0
                delays = []
                for s in range(NS):
                    rng = np.random.default_rng(71_000 + s)
                    yg = 10 + gen(rng, 200, kind)
                    yo = 10 + gen(rng, 200, kind)
                    if shift.startswith("step"):
                        yo[50:] += float(shift[4:])
                    else:
                        yo[50:] += np.linspace(0, 1.5, 150)
                    f = G1V(v, alpha=ALPHA, cache=cache).fit(yg).first_alarm(yo)
                    if f is None:
                        miss += 1
                    elif f < 50:
                        pre += 1
                    else:
                        delays.append(f - 50)
                row[v] = {"pre": pre, "miss": miss, "median_delay": float(np.median(delays)) if delays else None}
            out[f"{kind}_{shift}"] = row
            print(kind, shift, row, round(time.time() - t0), flush=True)
elif PART in ("fa_g", "det_g"):
    # E-F1b：C8G（ARMA 守門版）補量；與 C8 同種子
    V = ("C8G",)
    if PART == "fa_g":
        for m in (200, 60):
            for kind in ("iid", "0.6", "0.9", "ar2", "ar3", "arma0.95", "arma0.9"):
                cache = {}
                fa = 0
                for s in range(NS):
                    rng = np.random.default_rng(70_000 + s)
                    yg = 10 + gen(rng, m, kind)
                    yo = 10 + gen(rng, 200, kind)
                    fa += G1V("C8G", alpha=ALPHA, cache=cache).fit(yg).first_alarm(yo) is not None
                out[f"m{m}_{kind}"] = {"C8G": fa / NS}
                print(m, kind, out[f"m{m}_{kind}"], round(time.time() - t0), flush=True)
    else:
        for kind in ("iid", "0.6", "arma0.95", "arma0.9"):
            for shift in ("step1", "step2", "drift1.5"):
                cache = {}
                pre = miss = 0
                delays = []
                for s in range(NS):
                    rng = np.random.default_rng(71_000 + s)
                    yg = 10 + gen(rng, 200, kind)
                    yo = 10 + gen(rng, 200, kind)
                    if shift.startswith("step"):
                        yo[50:] += float(shift[4:])
                    else:
                        yo[50:] += np.linspace(0, 1.5, 150)
                    f = G1V("C8G", alpha=ALPHA, cache=cache).fit(yg).first_alarm(yo)
                    if f is None:
                        miss += 1
                    elif f < 50:
                        pre += 1
                    else:
                        delays.append(f - 50)
                out[f"{kind}_{shift}"] = {"C8G": {"pre": pre, "miss": miss,
                                                  "median_delay": float(np.median(delays)) if delays else None}}
                print(kind, shift, out[f"{kind}_{shift}"], round(time.time() - t0), flush=True)
elif PART == "short":
    # 批次情境：歷史 m 批、測試 40 批（彼此獨立）、第 10 批起階躍；Hc＝校準用的線上長度
    for m in (20, 30):
        for Hc in (200, 40):
            for ns in (True, False):
                row = {}
                for step in (0.0, 2.0, 3.0):
                    cache = {}
                    pre = miss = fa = 0
                    delays = []
                    for s in range(NS):
                        rng = np.random.default_rng(72_000 + s)
                        yg = 10 + rng.normal(size=m)
                        yo = 10 + rng.normal(size=40)
                        if step:
                            yo[10:] += step
                        f = G1V("C8", alpha=ALPHA, H=Hc, ns=ns, cache=cache).fit(yg).first_alarm(yo)
                        if step == 0.0:
                            fa += f is not None
                        elif f is None:
                            miss += 1
                        elif f < 10:
                            pre += 1
                        else:
                            delays.append(f - 10)
                    row[f"step{step}"] = ({"fa_in_40": fa / NS} if step == 0.0 else
                                          {"pre": pre, "miss_in_30": miss,
                                           "median_delay": float(np.median(delays)) if delays else None})
                out[f"m{m}_Hcal{Hc}_{'ns' if ns else 'mad'}"] = row
                print(m, Hc, ns, row, round(time.time() - t0), flush=True)
out["_meta"] = {"NS": NS, "alpha": ALPHA, "seconds": round(time.time() - t0, 1)}
with open(os.path.join(_env.F, f"exp_f1_{PART}.json"), "w", encoding="utf-8") as fh:
    json.dump(out, fh, indent=1)
