"""R1.1.1.2 探針 B2：較長的正常資料（TEP m1d00 第 3700–6460 列，46 段×60 列）上，單一參數卡值 3／10／30 段時，
現在的程式（HEAD）有幾個參數會被報成持續告警（製程待辦）。golden＝第 500–3500 列。只讀唯讀副本。"""
import os, sys, warnings
SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))
warnings.filterwarnings("ignore")
import numpy as np, pandas as pd, scipy.io
import health_index
assert os.path.abspath(health_index.__file__).startswith(SP)
from health_index.health import HealthIndex
from health_index.deploy.bundle import build_bundle
from health_index.deploy.runner import run_replay
from health_index.deploy.sources import FrameSource

m1 = scipy.io.loadmat(os.path.join(SP, "ro_data", "tep", "m1d00.mat"))["m1d00"].astype(float)[:, :22]
cols = [f"x{i+1}" for i in range(22)]
g = m1[500:3500]
hi = HealthIndex().fit(g)
b = build_bundle("A", hi, cols, golden=g, created_at="probe", window=60, compute_fwer=True)
test = m1[3700:3700 + 46 * 60]

def score(Xp):
    out = run_replay(b, FrameSource(pd.DataFrame(Xp, columns=cols), cols), window=60, step=60)
    return sum(s.raw_alarm is True for s in out), sum(bool(s.persisted_alarm) for s in out), len(out)

print("不改：單次超標、持續告警、段數 =", score(test))
start = 600
for L in (180, 600, 1800):
    rows = []
    for j in range(22):
        Xs = test.copy()
        Xs[start:start + L, j] = Xs[start, j]
        raw, per, n = score(Xs)
        rows.append((cols[j], raw, per))
    print(f"卡值 {L} 列（{L//60} 段，約 {L*36/3600:.1f} 小時）：{sum(r[2] > 0 for r in rows)}/22 個參數造成持續告警；"
          f"{sum(r[1] > 0 for r in rows)}/22 個造成單次超標；持續告警段數最多 {max(r[2] for r in rows)}；"
          f"前 5：{sorted(rows, key=lambda r: -r[2])[:5]}")
