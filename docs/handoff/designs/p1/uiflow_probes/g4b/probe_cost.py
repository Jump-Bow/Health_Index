"""G4b 探針 2：大的自家資料版本上，檢查報告「看單一時段的參數排行」一次要多久（Rule 6）。
用法：python probe_cost.py <列數> <參數數> <標籤>。只在 scratchpad 複本與自己的資料夾跑；不碰 repo data/。"""
import json
import os
import sys
import time

ROWS, P, LABEL = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code")
RUN = os.path.join(G, "run_cost_" + LABEL)
REPO = r"D:\奇美\PIMS資料分析"
os.makedirs(RUN, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.normcase(os.path.abspath(os.environ[k])).startswith(os.path.normcase(os.path.join(REPO, "data")))
sys.path[:0] = [os.path.join(CODE, "src"), CODE]
import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

import health_index
assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(CODE)), health_index.__file__
print("health_index from", health_index.__file__, flush=True)

from health_index.adapters import registry as reg
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.bundle import build_bundle, save
from health_index.deploy.data_workspace import DataWorkspace, MAX_BYTES
from health_index.health import HealthIndex


def clock(label, fn, *a, **k):
    t0 = time.perf_counter()
    out = fn(*a, **k)
    print(f"{label}: {time.perf_counter() - t0:.3f} s", flush=True)
    return out


rng = np.random.default_rng(5)
lat = rng.normal(size=(ROWS, 4))
load_m = rng.normal(size=(4, P))
X = lat @ load_m + 0.3 * rng.normal(size=(ROWS, P)) + 50
drift_from = int(ROWS * 0.9)
X[drift_from:, 3] = 50 + (X[drift_from:, 3] - 50) * -1.0  # 一個參數與其他參數的關係翻轉（值域不變）
cols = [f"TI{100 + j}" for j in range(P)]
df = pd.DataFrame(np.round(X, 3), columns=cols)
df.insert(0, "時間", pd.date_range("2026-09-01 08:00", periods=ROWS, freq="min").strftime("%Y-%m-%d %H:%M:%S"))
df["產品"], df["機台"] = "A", "R-101"
content = df.to_csv(index=False).encode("utf-8")
print("csv MB", round(len(content) / 1e6, 2), "limit MB", round(MAX_BYTES / 1e6, 2), flush=True)
assert len(content) <= MAX_BYTES

ws = DataWorkspace(os.environ["HEALTH_INDEX_DATA_DIR"])
up = clock("upload", ws.upload, "big.csv", content)
mapping = dict(timestamp="時間", features=cols, timezone="Asia/Taipei", machine_column="機台", product_column="產品",
               machine=None, product=None, mode_column=None, campaign_column=None, mode="steady", y_column=None,
               units={c: "C" for c in cols}, sample_seconds=60)
rec = clock("create_snapshot", ws.create_snapshot, up["id"], mapping, title="大資料")
train = X[:3000]
mods = os.environ["HEALTH_INDEX_MODELS_DIR"]
os.makedirs(mods, exist_ok=True)
hi = clock("fit", HealthIndex().fit, train)
bundle = build_bundle("A", hi, cols, golden=train, created_at="v1", window=60, compute_fwer=False)
save(bundle, os.path.join(mods, "model.joblib"))
regp = os.path.join(mods, "registry.json")
with open(regp, "w", encoding="utf-8") as f:
    json.dump(dict(processes=[dict(id="P", display_name="R-101", created_at="fixture-process", deleted=False,
                                   dataset="fixture", area="test", current_model_id="v1")],
                   models=[dict(id="v1", process_id="P", version=1, path="model.joblib")]), f)
decl = dict(machine="R-101", product="A", feature_map={c: c for c in cols}, model_units={c: "C" for c in cols},
            sample_seconds=60, anchor="2026-09-01T08:00:00+08:00", confirmed=True, actor="qa", note="probe")
report = clock("evaluate (compute_fwer=False)", ws.evaluate, rec["id"], regp, mods, "v1", decl)
rid = report["id"]
idx = next(r for r in ws.reports() if r["id"] == rid)
print("report json MB", round(os.path.getsize(ws.root / idx["path"]) / 1e6, 2), "points", len(report["result"]["points"]),
      "raw alarms", report["result"]["raw_alarm_windows"], flush=True)

print("--- 冷啟動（清快取，模擬伺服器剛啟動或快取被擠掉）---", flush=True)
wsd.clear_cache()
t_all = time.perf_counter()
rep = clock("store.report(id)", ws.report, rid)
pts = rep["result"]["points"]
target = max(range(len(pts)), key=lambda i: (bool(pts[i]["raw_alarm"]), -(pts[i]["health_index"] or 1)))
p = pts[target]
k = rep["snapshot"]["summary"]["machines"].index(rep["declaration"]["machine"]) + 1
name = wsd.dataset_name(rep["snapshot"]["id"], k)
ds, _ = clock("registry.build(ws-) 冷", reg.build, name)
t0 = time.perf_counter()
src = ds.frame["source_row"].to_numpy()
pos = np.flatnonzero(src == p["source_rows"][0]); s = int(pos[0]); e = s + len(p["source_rows"])
assert len(pos) == 1 and src[s:e].tolist() == p["source_rows"]
print(f"列號對應: {time.perf_counter() - t0:.4f} s", flush=True)
bp = str(ws.root / rep["model"]["path"])
d = clock("window_detail 暖（compute_fwer 依模型=False）", demo.window_detail, bp, name, s, e,
          feature_map=rep["declaration"]["feature_map"])
tr = clock("variable_trend 暖", demo.variable_trend, name, d["direction"]["data_column"], s, e, pad_rows=10 * (e - s))
print(f"冷啟動合計: {time.perf_counter() - t_all:.3f} s", flush=True)
print("target window", target, p["timestamp"], "hi", p["health_index"], "rbc top5", d["rbc_ranking"][:5],
      "direction z", d["direction"]["z"], "trend points", len(tr["v"]), "step", tr["step"], flush=True)

print("--- 暖（快取命中）---", flush=True)
clock("store.report(id) 暖", ws.report, rid)
clock("registry.build(ws-) 暖", reg.build, name)
for label, i in (("第一段", 0), ("中間", len(pts) // 2), ("最後", len(pts) - 1)):
    q = pts[i]
    s3 = int(np.flatnonzero(src == q["source_rows"][0])[0]); e3 = s3 + len(q["source_rows"])
    clock(f"window_detail {label} fwer=模型(False)", demo.window_detail, bp, name, s3, e3,
          feature_map=rep["declaration"]["feature_map"])
    clock(f"window_detail {label} fwer=True", demo.window_detail, bp, name, s3, e3,
          feature_map=rep["declaration"]["feature_map"], compute_fwer=True)
print("drift windows rbc:", flush=True)
for i in [j for j, q in enumerate(pts) if q["raw_alarm"]][:4]:
    q = pts[i]
    s3 = int(np.flatnonzero(src == q["source_rows"][0])[0]); e3 = s3 + len(q["source_rows"])
    d3 = demo.window_detail(bp, name, s3, e3, feature_map=rep["declaration"]["feature_map"])
    print(" ", i, q["timestamp"], [(a, round(b, 3)) for a, b in d3["rbc_ranking"][:4]], "z", d3["direction"]["z"], flush=True)
