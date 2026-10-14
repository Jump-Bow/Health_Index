"""R1.1.1.2 探針 A：各示範資料「同一個值連續出現」的最長長度，以及三種卡值規則在正常資料上會誤標多少。

只讀 ro_data 下的唯讀副本；不 import frontend、不建工作區。
規則：
  fixed(k)      ：同一參數連續 k 筆完全相同 → 第 k 筆起標卡值（與 detectors.dqi_x.sanity_check 的 frozen_window 同語意）
  base1(k)      ：k_eff = max(k, Lg + 1)，Lg＝正常基準段內該參數最長的相同值連續長度
  base2(k)      ：k_eff = max(k, 2 * Lg)
"""
import os
import sys
import time

SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))

import numpy as np
import pandas as pd
import scipy.io

import health_index
assert os.path.abspath(health_index.__file__).startswith(SP), health_index.__file__
from health_index.detectors.dqi_x import sanity_check

RO = os.path.join(SP, "ro_data")


def run_lengths(col):
    """每列的「到這一列為止，與前列相同的連續長度」（1＝自己一個）；NaN 斷開。"""
    col = np.asarray(col, dtype=float)
    n = len(col)
    same = np.zeros(n, dtype=bool)
    same[1:] = col[1:] == col[:-1]
    # 向量化：run[i] = i - (最近一個 not same 的位置) + 1
    idx = np.arange(n)
    last_break = np.where(~same, idx, 0)
    np.maximum.accumulate(last_break, out=last_break)
    return idx - last_break + 1


def longest(col):
    return int(run_lengths(col).max()) if len(col) else 0


def flagged(col, k):
    if not np.isfinite(k):
        return np.zeros(len(col), dtype=bool)
    return run_lengths(col) >= k


def report(name, golden, test, cols, ks=(5, 10, 30)):
    print(f"\n=== {name}: golden {golden.shape[0]} 列、test {test.shape[0]} 列 ===")
    print("參數 | Lg(基準最長) | Lt(之後最長) | " + " | ".join(
        f"fixed{k}% base1-{k}% base2-{k}%" for k in ks))
    tot = {k: [0, 0, 0] for k in ks}
    for j, c in enumerate(cols):
        lg, lt = longest(golden[:, j]), longest(test[:, j])
        parts = []
        for k in ks:
            f0 = flagged(test[:, j], k).mean() * 100
            f1 = flagged(test[:, j], max(k, lg + 1)).mean() * 100
            f2 = flagged(test[:, j], max(k, 2 * lg)).mean() * 100
            parts.append(f"{f0:6.2f} {f1:6.2f} {f2:6.2f}")
            tot[k][0] += flagged(test[:, j], k).any()
            tot[k][1] += flagged(test[:, j], max(k, lg + 1)).any()
            tot[k][2] += flagged(test[:, j], max(k, 2 * lg)).any()
        print(f"{c[:28]:28s} | {lg:6d} | {lt:6d} | " + " | ".join(parts))
    # 任一參數被標 → 整段無法判讀（Q2-3）：以 60 列一段估「無法判讀的段占比」
    w = 60
    nwin = test.shape[0] // w
    for k in ks:
        for label, rule in (("fixed", lambda lg: k), ("base1", lambda lg: max(k, lg + 1)), ("base2", lambda lg: max(k, 2 * lg))):
            any_row = np.zeros(test.shape[0], dtype=bool)
            for j in range(test.shape[1]):
                any_row |= flagged(test[:, j], rule(longest(golden[:, j])))
            bad = sum(any_row[i * w:(i + 1) * w].any() for i in range(nwin))
            print(f"  k={k:3d} {label}: 至少一個參數被標的列 {any_row.mean()*100:6.2f}%｜每段 {w} 列時無法判讀的段 {bad}/{nwin}")


# --- 等價性：run_lengths 與 sanity_check(frozen_window=k) 逐列相同 ---
rng = np.random.default_rng(0)
for trial in range(200):
    x = rng.integers(0, 3, size=rng.integers(1, 80)).astype(float)
    if trial % 3 == 0 and len(x) > 4:
        x[rng.integers(0, len(x))] = np.nan
    for k in (2, 3, 5, 8):
        a = ~sanity_check(x[:, None], frozen_window=k) & np.isfinite(x)
        b = flagged(x, k) & np.isfinite(x)
        assert (a == b).all(), (x, k, a, b)
print("run_lengths 與 sanity_check（逐欄套用）逐列一致：200 組隨機序列 × k∈{2,3,5,8}")

# --- 成本 ---
for n, p in ((7201, 22), (35040, 4), (100_000, 50)):
    X = rng.standard_normal((n, p)).round(1)
    t0 = time.perf_counter()
    for j in range(p):
        sanity_check(X[:, [j]], frozen_window=5)
    t1 = time.perf_counter()
    for j in range(p):
        flagged(X[:, j], 5)
    t2 = time.perf_counter()
    print(f"成本 n={n} p={p}: sanity_check 逐欄 {t1-t0:.3f} 秒；向量化 {t2-t1:.4f} 秒")

# --- TEP m1d00 XMEAS1-22（約 36 秒一筆）---
m1 = scipy.io.loadmat(os.path.join(RO, "tep", "m1d00.mat"))["m1d00"].astype(float)
X = m1[:, :22]
report("TEP m1d00 XMEAS1-22（基準 500–3500、之後 3500–7201）", X[500:3500], X[3500:], [f"XMEAS{i+1}" for i in range(22)])

# --- 鋼廠（15 分鐘一筆；4 個模型參數＋CO2 對照）---
st = pd.read_csv(os.path.join(RO, "steel", "Steel_industry_data.csv"), encoding="utf-8-sig")
cols = ["Lagging_Current_Reactive.Power_kVarh", "Leading_Current_Reactive_Power_kVarh",
        "Lagging_Current_Power_Factor", "Leading_Current_Power_Factor", "CO2(tCO2)"]
S = st[cols].to_numpy(dtype=float)
cut = len(S) // 4
report("鋼廠（基準＝前 1/4，約 3 個月；之後 3/4）", S[:cut], S[cut:], ["lag_react", "lead_react", "lag_pf", "lead_pf", "CO2(對照，非模型參數)"])

# --- IndPenSim 第 1 批 vs 第 2–30 批（批次；只看相同值連續長度）---
ip = pd.read_csv(os.path.join(RO, "indpensim", "process_only.csv"))
excl = ("offline", "Time", "Fault", "ref", "Raman", "PAT", "Batch", "flag", "Control")
xc = [c for c in ip.columns if not any(t.lower() in c.lower() for t in excl)]
t = ip["Time (h)"].to_numpy()
starts = np.concatenate([[0], np.where(np.diff(t) < 0)[0] + 1])
ends = np.concatenate([starts[1:], [len(t)]])
B = ip[xc].to_numpy(dtype=float)
g = B[starts[0]:ends[0]]
rest = B[starts[1]:ends[29]]
report("IndPenSim（基準＝第 1 批，之後＝第 2–30 批，12 分鐘一筆）", g, rest, xc)
