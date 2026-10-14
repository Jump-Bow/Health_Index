"""GAP-R1.1.1.2 修訂版探針（設計者自己查證紅隊的事實主張；唯讀）。

只讀 copy/data 下的唯讀副本；不 import frontend、不 import tests、不建工作區、不啟動伺服器。
(1) T-DQ3 用的資料：偏移段內相鄰相同格數、各種規則下被標格數與段數（紅隊 A-5）。
(2) 自家資料前後各半：前半最長停留 vs 後半最長停留（紅隊 A-1）。
(3) 量化不同（建模全精度、之後四捨五入）時的誤判（紅隊 B-10）。
(4) uci_gas_drift 基準段之後被標段數（紅隊 nit）。
"""
import os
import sys

SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
os.chdir(os.path.join(SP, "copy"))  # adapters 讀相對路徑 data/...（唯讀副本）
sys.path.insert(0, os.path.join(SP, "copy", "src"))

import numpy as np  # noqa: E402

import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(SP), health_index.__file__
from health_index.adapters import registry  # noqa: E402

W = 60


def run_lengths(col):
    col = np.asarray(col, dtype=float)
    n = len(col)
    same = np.zeros(n, dtype=bool)
    same[1:] = (col[1:] == col[:-1]) & np.isfinite(col[1:]) & np.isfinite(col[:-1])
    idx = np.arange(n)
    last_break = np.where(~same, idx, 0)
    np.maximum.accumulate(last_break, out=last_break)
    return idx - last_break + 1


def longest(col):
    return int(run_lengths(col).max()) if len(col) else 0


def runs_of(mask):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    cuts = np.flatnonzero(np.diff(idx) > 1)
    starts = np.r_[idx[0], idx[cuts + 1]]
    ends = np.r_[idx[cuts], idx[-1]] + 1
    return list(zip(starts.tolist(), ends.tolist()))


def thresholds(G, rule, k=5):
    out = []
    for j in range(G.shape[1]):
        L = longest(G[:, j])
        if rule == "fixed":
            out.append(k)
        elif L >= len(G):
            out.append(np.inf)  # not_applicable
        elif rule == "x2":
            out.append(max(k, 2 * L))
        elif rule == "x1":
            out.append(max(k, L))
        else:
            raise ValueError(rule)
    return np.array(out, dtype=float)


def flags(X, thr, rnd=None):
    Xr = np.round(X, rnd) if rnd is not None else X
    F = np.zeros(X.shape, dtype=bool)
    for j in range(X.shape[1]):
        if np.isfinite(thr[j]):
            F[:, j] = run_lengths(Xr[:, j]) >= thr[j]
    return F


def windows_flagged(F, mask):
    tot = bad = 0
    for a, b in runs_of(mask):
        for s in range(a, b - W + 1, W):
            tot += 1
            bad += bool(F[s:s + W].any())
    return bad, tot


def adjacent_equal(X, mask):
    n = 0
    for a, b in runs_of(mask):
        seg = X[a:b]
        n += int((seg[1:] == seg[:-1]).sum())
    return n


print("=== (1) 偏移段（drift_mask）：相鄰相同格數與各規則被標格數／段數（run 在整份資料上算） ===")
for name in ("tep_tp", "synthetic", "steel_covert", "ccpp_covert"):
    ds, gt = registry.build(name)
    cols = list(gt.x_columns)
    X = ds.frame[cols].to_numpy(dtype=float)
    gm = np.asarray(gt.golden_mask, dtype=bool)
    dm = np.asarray(gt.drift_mask, dtype=bool) if gt.drift_mask is not None else np.zeros(len(X), bool)
    G = X[gm]
    cells = int(dm.sum()) * len(cols)
    print(f"\n{name}: n={len(X)} p={len(cols)} golden={int(gm.sum())} drift 列={int(dm.sum())} "
          f"drift 格={cells} 相鄰相同格={adjacent_equal(X, dm)}")
    for label, rule, k, rnd in (("2x,k=5", "x2", 5, None), ("2x,k=1", "x2", 1, None), ("fixed5", "fixed", 5, None),
                                ("1x,k=5", "x1", 5, None), ("2x,k=5,round1(比較前四捨五入)", "x2", 5, 1)):
        thr = thresholds(np.round(G, rnd) if rnd is not None else G, rule, k) if rule != "fixed" else thresholds(G, "fixed", k)
        F = flags(X, thr, rnd)
        bad, tot = windows_flagged(F, dm)
        print(f"  {label:28s} 被標格={int(F[dm].sum()):6d}  被標段={bad}/{tot}")

print("\n=== (2) 前後各半：前半最長停留 L1、後半最長停留 L2；L2 >= 2*L1 的參數會讓段內驗收出現無法判讀 ===")
for name in ("steel", "ccpp", "tep_tp", "uci_gas_drift"):
    ds, gt = registry.build(name)
    cols = list(gt.x_columns)
    X = ds.frame[cols].to_numpy(dtype=float)
    gi = np.flatnonzero(np.asarray(gt.golden_mask, dtype=bool))
    half = len(gi) // 2
    A, B = X[gi[:half]], X[gi[half:]]
    hits = []
    for j, c in enumerate(cols):
        L1, L2 = longest(A[:, j]), longest(B[:, j])
        if L1 < len(A) and L2 >= max(5, 2 * L1):
            hits.append(f"{c}(L1={L1},L2={L2})")
    print(f"{name}: golden={len(gi)} 前半={len(A)} 後半={len(B)}；會被標的參數 {len(hits)}/{len(cols)} {hits[:8]}")

# 鋼廠：用不同長度的前段當「使用者選的正常基準段」，前後各半
ds, gt = registry.build("steel")
cols = list(gt.x_columns)
X = ds.frame[cols].to_numpy(dtype=float)
for days in (7, 14, 30, 91):
    n = days * 96
    A, B = X[: n // 2], X[n // 2: n]
    hits = []
    for j, c in enumerate(cols):
        L1, L2 = longest(A[:, j]), longest(B[:, j])
        if L1 < len(A) and L2 >= max(5, 2 * L1):
            hits.append(f"{c}(L1={L1},L2={L2})")
    print(f"steel 前 {days} 天當基準、前後各半：會讓段內出現卡值的參數 {hits}")

print("\n=== (3) 建模用全精度、之後收到的資料四捨五入：基準之後被標段數 ===")
for name in ("tep_tp", "steel"):
    ds, gt = registry.build(name)
    cols = list(gt.x_columns)
    X = ds.frame[cols].to_numpy(dtype=float)
    gm = np.asarray(gt.golden_mask, dtype=bool)
    after = np.zeros(len(X), bool)
    after[np.flatnonzero(gm).max() + 1:] = True
    thr = thresholds(X[gm], "x2", 5)
    for rnd in (None, 2, 1, 0):
        Xa = X.copy()
        if rnd is not None:
            Xa[after] = np.round(Xa[after], rnd)
        F = flags(Xa, thr)
        bad, tot = windows_flagged(F, after)
        print(f"{name}: 之後的資料 round={rnd}: 被標段 {bad}/{tot}")

print("\n=== (4) uci_gas_drift：基準段之後被標段數（2x,k=5） ===")
ds, gt = registry.build("uci_gas_drift")
cols = list(gt.x_columns)
X = ds.frame[cols].to_numpy(dtype=float)
gm = np.asarray(gt.golden_mask, dtype=bool)
after = np.zeros(len(X), bool)
after[np.flatnonzero(gm).max() + 1:] = True
thr = thresholds(X[gm], "x2", 5)
F = flags(X, thr)
bad, tot = windows_flagged(F, after)
na = int(np.isinf(thr).sum())
print(f"uci_gas_drift: p={len(cols)} 不檢查={na} 被標段 {bad}/{tot}")
