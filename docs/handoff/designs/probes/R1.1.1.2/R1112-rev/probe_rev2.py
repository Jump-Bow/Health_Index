"""GAP-R1.1.1.2 修訂版探針 2：不靠下載資料的「量化過的合成資料」能不能殺掉 T-DQ3 的變異（固定 k、1 倍）。

synthetic 預設資料四捨五入到解析度 q（模擬儀表量化），用量化後的正常基準段建模；偏移段：
各規則被標格數、段數，以及不檢查卡值時偏移段的持續告警段數。唯讀；不 import frontend／tests。
"""
import os
import sys
import warnings

SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))
warnings.filterwarnings("ignore")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(SP), health_index.__file__
from health_index.adapters import synthetic  # noqa: E402
from health_index.deploy.bundle import build_bundle  # noqa: E402
from health_index.deploy.runner import run_replay  # noqa: E402
from health_index.deploy.sources import FrameSource  # noqa: E402
from health_index.health import HealthIndex  # noqa: E402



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


W = 30
ds, gt = synthetic.generate()
cols = list(gt.x_columns)
X0 = ds.frame[cols].to_numpy(float)
gm = np.asarray(gt.golden_mask, bool)
dm = np.asarray(gt.drift_mask, bool)
print("std of golden per col:", np.round(X0[gm].std(axis=0), 3))
for q in (0.25, 0.5, 1.0):
    X = np.round(X0 / q) * q
    G = X[gm]
    L = np.array([longest(G[:, j]) for j in range(len(cols))])
    b = build_bundle("A", HealthIndex().fit(G), cols, golden=G, created_at="probe", window=W, compute_fwer=False)
    di = np.flatnonzero(dm)
    D = X[di[0]:di[-1] + 1]
    out = run_replay(b, FrameSource(pd.DataFrame(D, columns=cols), cols), window=W, step=W)
    pers = sum(bool(s.persisted_alarm) for s in out)
    res = {}
    for label, thr in (("2x,k=5", np.maximum(5, 2 * L)), ("fixed5", np.full(len(cols), 5)),
                       ("1x,k=5", np.maximum(5, L)), ("2x,k=2", np.maximum(2, 2 * L))):
        thr = np.where(L >= len(G), np.inf, thr)
        F = np.zeros(X.shape, bool)
        for j in range(len(cols)):
            if np.isfinite(thr[j]):
                F[:, j] = run_lengths(X[:, j]) >= thr[j]
        Fd = F[di[0]:di[-1] + 1]
        segs = sum(bool(Fd[s:s + W].any()) for s in range(0, len(Fd) - W + 1, W))
        res[label] = (int(Fd.sum()), segs)
    print(f"q={q}: L={L.tolist()} 偏移段 {len(out)} 段、持續告警 {pers} 段（不檢查卡值）；被標(格,段)={res}")
