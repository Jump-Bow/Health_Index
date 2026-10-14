"""R1.1.1.2 探針 B3：合成資料（synthetic，預設）乾淨回歸段上單一參數卡值 60／120 列，HEAD 會不會開成持續告警。"""
import os, sys, warnings
SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))
warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
import health_index
assert os.path.abspath(health_index.__file__).startswith(SP)
from health_index.adapters import synthetic
from health_index.health import HealthIndex
from health_index.deploy.bundle import build_bundle
from health_index.deploy.runner import run_replay
from health_index.deploy.sources import FrameSource
ds, gt = synthetic.generate()
cols = list(gt.x_columns); X = ds.frame[cols].to_numpy(float)
g = X[gt.golden_mask]
b = build_bundle("A", HealthIndex().fit(g), cols, golden=g, created_at="probe", window=30, compute_fwer=True)
print("bounds", gt.campaign_bounds, "p", len(cols))
A = [bb for bb in gt.campaign_bounds if bb[2] == "A"]
clean = A[1]
base = X[clean[0]:clean[1]].copy()
def sc(Xp):
    out = run_replay(b, FrameSource(pd.DataFrame(Xp, columns=cols), cols), window=30, step=30)
    return sum(s.raw_alarm is True for s in out), sum(bool(s.persisted_alarm) for s in out), len(out)
print("乾淨回歸（不改）", sc(base))
for L in (30, 60, 120):
    r = []
    for j in range(len(cols)):
        Xs = base.copy(); Xs[30:30 + L, j] = Xs[30, j]
        r.append((cols[j],) + sc(Xs))
    print(f"卡值 {L} 列：{sum(x[2] > 0 for x in r)}/{len(cols)} 個參數造成持續告警；{r}")
