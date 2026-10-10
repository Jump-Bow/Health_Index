"""P2-1 實驗：G1（純 Y 對歷史）在「沒有漂移」時的誤報率，以及偵測延遲；現行 vs 兩種校準候選。

資料：模擬（不是專案資料）。Y = μ + σ·(AR(1) 自相關雜訊，邊際變異 1)；φ＝前後相關強度。
- 誤報：歷史 m 筆、線上 H=200 筆、無漂移（另含 AR(2) φ=(0.5,0.3)、右偏 Gamma(2) 邊際）；每組設定 N_SEED 個種子（50_000+s，與校準種子 20261010 無關）。
- 偵測：線上前 50 筆平穩，之後 (a) 150 筆內線性緩漂到 1.5σ（instrument_drift 預設形狀），或 (b) 第 50 筆起階躍 1σ；
  或 (c) 階躍 2σ；記錄第一次告警位置（<50＝漂移前誤報；None＝漏抓），延遲＝告警位置−50。
方法：
- C0＝現行 YHistoryMonitor（HEAD）。
- C1＝模擬校準（原尺度，依配適的 AR 模型）α=0.10／200 筆。
- C2＝先 AR 白化再模擬校準（白化後當獨立資料）α=0.10／200 筆。
- C3＝C1，但 CUSUM 改用常態分數（以歷史 Y 的名次轉成標準常態，不受邊際分布形狀影響）。
- C4＝C2＋常態分數（先轉常態分數、再 AR 白化）。
- C3b＝C3，但 AR(1) 係數做小樣本偏誤修正並加 1 個標準誤（保守，壓低短歷史時的誤報）。
- C5＝常態分數＋一律 AR(1)（不經 Ljung-Box 閘）＋偏誤修正＋1 標準誤；C6＝C5 但不加標準誤。
- C7＝常態分數＋AIC 選 AR(1..3)（不經閘）；C8／C9＝C7 再沿「係數和增加」方向推 1／1.5 個標準誤（保守）。
用法：python exp_p21_g1.py <種子數> [方法清單，如 C0,C3,C3b]
輸出 exp_p21_g1.json；文字摘要印在 stdout。
"""
import json
import os
import sys
import time

import _env  # noqa: F401
import numpy as np

from g1_proto import G1Calibrated
from health_index.y_history import YHistoryMonitor

N_SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = os.path.join(_env.A, f"exp_p21_g1_{N_SEED}_{'-'.join(sys.argv[2].split(',')) if len(sys.argv) > 2 else 'all'}.json")
H = 200
METHOD_KW = {"C1": {}, "C2": {"prewhiten": True}, "C3": {"ns": True}, "C4": {"ns": True, "prewhiten": True},
             "C3b": {"ns": True, "conservative": True},
             "C5": {"ns": True, "ar1": True, "conservative": True},          # AR(1) 一律配適＋偏誤修正＋1 標準誤
             "C6": {"ns": True, "ar1": True, "conservative": True, "z_se": 0.0},
             "C7": {"ns": True, "aic": True},                                  # AIC 選 AR(1..3)，不保守
             "C8": {"ns": True, "aic": True, "conservative": True, "z_se": 1.0},  # AIC＋沿持續性推 1 標準誤
             "C9": {"ns": True, "aic": True, "conservative": True, "z_se": 1.5}}  # AIC＋推 1.5 標準誤  # AR(1) 一律配適＋偏誤修正
METHODS = (sys.argv[2].split(",") if len(sys.argv) > 2 else ["C0", "C5"])


def ar1(rng, n, phi, burn=200):
    """邊際變異 1 的 AR 雜訊；phi 為數字＝AR(1)，為 (φ1, φ2)＝AR(2)。"""
    if isinstance(phi, tuple) and len(phi) == 3:  # AR(3)：長模擬估邊際標準差（固定種子，確定性）
        e = rng.normal(size=n + burn)
        x = np.zeros_like(e)
        for i in range(3, len(e)):
            x[i] = phi[0] * x[i - 1] + phi[1] * x[i - 2] + phi[2] * x[i - 3] + e[i]
        r2 = np.random.default_rng(7)
        z = np.zeros(200_000)
        ez = r2.normal(size=200_000)
        for i in range(3, len(z)):
            z[i] = phi[0] * z[i - 1] + phi[1] * z[i - 2] + phi[2] * z[i - 3] + ez[i]
        return x[burn:] / float(z[1000:].std())
    if isinstance(phi, tuple):
        f1, f2 = phi
        g0 = (1 - f2) / ((1 + f2) * ((1 - f2) ** 2 - f1 ** 2))  # 單位創新變異下的邊際變異（Yule-Walker）
        e = rng.normal(size=n + burn)
        x = np.zeros_like(e)
        for i in range(2, len(e)):
            x[i] = f1 * x[i - 1] + f2 * x[i - 2] + e[i]
        return x[burn:] / np.sqrt(g0)
    e = rng.normal(size=n + burn) * np.sqrt(1 - phi ** 2)
    x = np.zeros_like(e)
    for i in range(1, len(e)):
        x[i] = phi * x[i - 1] + e[i]
    return x[burn:]


def marginal(x, kind):
    if kind == "gauss":
        return 10 + x
    if kind == "gamma2":  # 右偏：Gaussian copula 轉成 Gamma(2) 邊際，再標準化到變異 1
        from scipy import stats
        g = stats.gamma(2).ppf(stats.norm.cdf(x))
        return 10 + (g - 2) / np.sqrt(2)
    raise ValueError(kind)


def c0_first(yg, yo):
    pts = YHistoryMonitor().fit(yg).score(yo)["points"]
    for i, p in enumerate(pts):
        if p["g1_alarm"]:
            return i
    return None


def scenario(rng, phi, m, kind, drift):
    x = ar1(rng, m + 50 + H, phi)
    # 歷史段與線上段相隔（模擬換線後回來）：線上另抽一段獨立序列
    yg = marginal(x[:m], kind)
    yo = marginal(ar1(rng, H, phi), kind)
    if drift == "creep":
        yo[50:] += np.linspace(0, 1.5, H - 50)
    elif drift == "step":
        yo[50:] += 1.0
    elif drift == "step2":
        yo[50:] += 2.0
    return yg, yo


def run_cfg(phi, m, kind, drift, cache1, cache2):
    res = {k_: [] for k_ in METHODS}
    for s in range(N_SEED):
        rng = np.random.default_rng(50_000 + s)
        yg, yo = scenario(rng, phi, m, kind, drift)
        for k_ in METHODS:
            if k_ == "C0":
                res[k_].append(c0_first(yg, yo))
            else:
                res[k_].append(G1Calibrated(cache=cache1, **METHOD_KW[k_]).fit(yg).first_alarm(yo))
    out = {}
    for k_, v in res.items():
        v = [None if a is None else int(a) for a in v]
        if drift == "none":
            out[k_] = {"P_any_alarm_in_200": round(sum(a is not None for a in v) / len(v), 3)}
        else:
            pre = sum(a is not None and a < 50 for a in v)
            det = [a - 50 for a in v if a is not None and a >= 50]
            out[k_] = {"pre_drift_alarm": pre, "missed": sum(a is None for a in v), "n_detected": len(det),
                       "median_delay": float(np.median(det)) if det else None}
    return out


if __name__ == "__main__":
    t0 = time.time()
    cache1, cache2 = {}, {}
    rows = []
    cfgs = [(phi, m, "gauss", "none") for m in (200, 60) for phi in (0.0, 0.3, 0.6, 0.8, 0.9)]
    cfgs += [((0.5, 0.3), 200, "gauss", "none"), ((0.5, 0.3), 60, "gauss", "none")]
    cfgs += [(0.6, 200, "gamma2", "none"), (0.0, 200, "gamma2", "none"), (0.6, 60, "gamma2", "none")]
    cfgs += [(phi, 200, "gauss", d) for d in ("creep", "step", "step2") for phi in (0.0, 0.6)]
    for phi, m, kind, drift in cfgs:
        r = run_cfg(phi, m, kind, drift, cache1, cache2)
        row = {"phi": list(phi) if isinstance(phi, tuple) else phi, "m": m, "marginal": kind, "drift": drift, **r}
        print(json.dumps(row, ensure_ascii=False), flush=True)
        rows.append(row)
    json.dump({"n_seed": N_SEED, "H": H, "alpha_target": 0.10, "rows": rows, "elapsed_s": round(time.time() - t0, 1)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("elapsed", round(time.time() - t0, 1))
