"""G4b 探針 3：10 萬列資料版本（probe_cost.py rows 已建好的資料版本與模型）上，單一時段下鑽的成本。
不等完整檢查（10 萬列的檢查本身很久），直接以資料集列號呼叫同一套 window_detail／variable_trend。只讀自己的探針資料夾。"""
import os
import sys
import time

G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code")
RUN = os.path.join(G, "run_cost_rows")
REPO = r"D:\奇美\PIMS資料分析"
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.normcase(os.path.abspath(os.environ[k])).startswith(os.path.normcase(os.path.join(REPO, "data")))
sys.path[:0] = [os.path.join(CODE, "src"), CODE]
import warnings
warnings.filterwarnings("ignore")
import numpy as np

import health_index
assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(CODE)), health_index.__file__
from health_index.adapters import registry as reg
from health_index.deploy import demo, workspace_datasets as wsd


def clock(label, fn, *a, **k):
    t0 = time.perf_counter()
    out = fn(*a, **k)
    print(f"{label}: {time.perf_counter() - t0:.3f} s", flush=True)
    return out


ro = wsd._connect_ro(wsd.data_dir())
sid = ro.execute("SELECT id FROM snapshots").fetchone()["id"]
ro.close()
name = wsd.dataset_name(sid, 1)
bp = os.path.join(os.environ["HEALTH_INDEX_MODELS_DIR"], "model.joblib")
wsd.clear_cache()
ds, _ = clock("registry.build(ws-) 冷（10 萬列×8）", reg.build, name)
n = len(ds.frame)
print("rows", n, flush=True)
clock("registry.build(ws-) 暖", reg.build, name)
src = ds.frame["source_row"].to_numpy()
t0 = time.perf_counter(); pos = int(np.flatnonzero(src == src[n - 60])[0]); print(f"列號對應 {time.perf_counter() - t0:.4f} s")
for label, s in (("第一段", 0), ("中間", (n // 2 // 60) * 60), ("最後", n - 60)):
    d = clock(f"window_detail {label} fwer=False", demo.window_detail, bp, name, s, s + 60, compute_fwer=False)
    clock(f"window_detail {label} fwer=True", demo.window_detail, bp, name, s, s + 60, compute_fwer=True)
col = d["direction"]["data_column"]
clock("variable_trend 最後", demo.variable_trend, name, col, n - 60, n, pad_rows=600)
wsd.clear_cache()
t0 = time.perf_counter()
demo.window_detail(bp, name, n - 60, n, compute_fwer=False)
demo.variable_trend(name, col, n - 60, n, pad_rows=600)
print(f"冷啟動：下鑽＋趨勢 {time.perf_counter() - t0:.3f} s", flush=True)
