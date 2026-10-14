"""紅隊探針（R1.1.1.2 技術相容）：設計 §1.4 沒量的示範資料集上，2x 規則的誤標，以及
「k_eff 用前半（_golden_）算、卻套到基準段後半（段內驗收）」會不會讓段內出現無法判讀段（-> 建模被擋）。
只讀 run/data 的唯讀副本；不 import frontend、不 import tests、不建工作區。"""
import os
import sys

SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))
os.chdir(os.path.join(SP, "run"))

import numpy as np

import health_index
assert os.path.abspath(health_index.__file__).startswith(SP), health_index.__file__
from health_index.adapters import registry


def run_lengths(col):
    col = np.asarray(col, dtype=float)
    n = len(col)
    same = np.zeros(n, dtype=bool)
    same[1:] = col[1:] == col[:-1]
    idx = np.arange(n)
    last_break = np.where(~same, idx, 0)
    np.maximum.accumulate(last_break, out=last_break)
    return idx - last_break + 1


def longest(X):
    return [int(run_lengths(X[:, j]).max()) if len(X) else 0 for j in range(X.shape[1])]


def flags(Xall, L, n_base, k=5):
    out = np.zeros(Xall.shape, dtype=bool)
    for j in range(Xall.shape[1]):
        if L[j] >= n_base:  # not_applicable
            continue
        keff = max(k, 2 * L[j])
        out[:, j] = run_lengths(Xall[:, j]) >= keff
    return out


def windows_hit(rows, F, w=60):
    rows = np.asarray(rows)
    if not len(rows):
        return 0, 0
    edges = np.r_[0, np.flatnonzero(np.diff(rows) != 1) + 1, len(rows)]
    tot = hit = 0
    for a, b in zip(edges[:-1], edges[1:]):
        seg = rows[a:b]
        for s in range(0, len(seg) - w + 1, w):
            tot += 1
            hit += bool(F[seg[s:s + w]].any())
    return hit, tot


for name in ["synthetic", "synthetic_pgn", "tep_tp", "tep_fleet", "uci_gas_drift", "ccpp", "ccpp_covert",
             "steel", "steel_covert"]:
    try:
        ds, gt = registry.build(name)
    except Exception as exc:  # noqa: BLE001
        print(f"{name}: build failed {type(exc).__name__}: {exc}"[:200])
        continue
    fr = ds.frame
    cols = list(gt.x_columns)
    X = fr[cols].to_numpy(dtype=float)
    gidx = np.flatnonzero(np.asarray(gt.golden_mask))
    half = gidx[: int(len(gidx) * 0.5)]
    hold = gidx[int(len(gidx) * 0.5):]
    Lf, Lh = longest(X[gidx]), longest(X[half])
    after = np.setdiff1d(np.arange(len(fr)), gidx)
    Ff = flags(X, Lf, len(gidx))
    Fh = flags(X, Lh, len(half))
    na_h = sum(1 for j in range(len(cols)) if Lh[j] >= len(half))
    mach = None
    if "machine_id" in fr.columns:
        m = fr["machine_id"].astype(str).to_numpy()
        mach = (len(set(m)), int((m[1:] != m[:-1]).sum()))
    print(f"== {name}: n={len(fr)} p={len(cols)} golden={len(gidx)} contiguous_runs_in_golden="
          f"{len(np.flatnonzero(np.diff(gidx) != 1)) + 1} machines(n,switches)={mach}")
    print(f"   L(golden full) max={max(Lf)} top={sorted(Lf)[-4:]} | L(fit half) max={max(Lh)} top={sorted(Lh)[-4:]} "
          f"not_applicable(half)={na_h}")
    print(f"   after-golden windows flagged: full-L {windows_hit(after, Ff.any(axis=1))}, half-L "
          f"{windows_hit(after, Fh.any(axis=1))}")
    print(f"   inside holdout (2nd half of golden) windows flagged with half-L: {windows_hit(hold, Fh.any(axis=1))}")
