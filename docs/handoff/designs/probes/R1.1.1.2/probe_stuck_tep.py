"""R1.1.1.2 探針 B（HEAD 複本）：TEP 保時序資料上，單一儀表卡值／單點尖峰在「現在的程式」會不會變成製程告警。

情境：以 tep_tp 的正常基準段建模（窗長 60、步長 60、持續告警 2 段），取「乾淨回歸 A」那一段（正常資料），
逐一把 22 個參數各自卡在某個值（從該段第 120 列起卡 60／180／600 列），看持續告警（會開待辦）的段數。
另外：單點尖峰（該值 +1000 倍標準差）在沒有量測極限時的結果；有宣告量測極限（變成無效值）時的結果；
以及 drift 段（每個參數都在正常範圍、只有關係改變）上卡值規則會不會誤標。
只讀 ro_data 唯讀副本；不 import frontend、不建工作區。
"""
import os
import sys
import time

SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))
import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

import health_index
assert os.path.abspath(health_index.__file__).startswith(SP), health_index.__file__
from health_index.adapters import tep
from health_index.health import HealthIndex
from health_index.deploy.bundle import build_bundle
from health_index.deploy.runner import run_replay
from health_index.deploy.sources import FrameSource

ds, gt = tep.generate(data_dir=os.path.join(SP, "ro_data", "tep"), time_preserving=True)
cols = list(gt.x_columns)
frame = ds.frame.reset_index(drop=True)
X = frame[cols].to_numpy(dtype=float)
print("campaign_bounds:", gt.campaign_bounds)
g = X[gt.golden_mask]
t0 = time.perf_counter()
hi = HealthIndex().fit(g)
bundle = build_bundle("A", hi, cols, golden=g, created_at="probe", window=60, compute_fwer=True)
print(f"建模 {time.perf_counter()-t0:.1f} 秒；golden {g.shape}")

bounds = list(gt.campaign_bounds)
clean = [b for b in bounds if b[2] == "A"][1]  # 第 2 個 A＝乾淨回歸
drift = [b for b in bounds if b[2] == "A"][2]  # 第 3 個 A＝殘留關係偏移
print("clean:", clean, "drift:", drift)
cs, ce = clean[0], clean[1]


def score(Xpart):
    src = FrameSource(pd.DataFrame(Xpart, columns=cols), cols)
    out = run_replay(bundle, src, window=60, step=60)
    raw = sum(1 for s in out if s.raw_alarm)
    per = sum(1 for s in out if s.persisted_alarm)
    unav = sum(1 for s in out if s.status == "unavailable")
    return len(out), raw, per, unav


base = X[cs:ce].copy()
print("乾淨回歸段（不改）：段數、單次超標、持續告警、無法判讀 =", score(base))
gsd = g.std(axis=0)
for L in (60, 180, 600):
    if 120 + L > len(base):
        continue
    hits = []
    for j in range(len(cols)):
        Xs = base.copy()
        Xs[120:120 + L, j] = Xs[120, j]
        n, raw, per, unav = score(Xs)
        hits.append((cols[j], raw, per))
    n_per = sum(1 for _, _, p in hits if p > 0)
    n_raw = sum(1 for _, r, _ in hits if r > 0)
    print(f"卡值 {L} 列（約 {L*36/60:.0f} 分鐘）：22 個參數中，{n_raw} 個造成至少 1 段單次超標、{n_per} 個造成持續告警（會開製程待辦）")
    print("   持續告警段數前 6：", sorted(hits, key=lambda h: -h[2])[:6])

# 單點尖峰：不宣告量測極限 vs 宣告後（變成無效值 NaN）
for j in (0, 8, 20):
    Xs = base.copy()
    Xs[150, j] = Xs[150, j] + 1000 * gsd[j]
    a = score(Xs)
    Xn = base.copy()
    Xn[150, j] = np.nan
    b = score(Xn)
    print(f"單點尖峰 {cols[j]}：沒有量測極限 → {a}；有量測極限（無效值）→ {b}")

# drift 段（關係改變、每個參數都在正常範圍）：同值連續長度
D = X[drift[0]:drift[1]]
same = (D[1:] == D[:-1])
print("drift 段：相鄰兩列同一參數完全相同的格數 =", int(same.sum()), "／", same.size)
print("drift 段本身：", score(D))
