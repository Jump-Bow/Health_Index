import os, sys, time
G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code"); RUN = os.path.join(G, "run_cost_rows")
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
assert not os.path.normcase(os.environ["HEALTH_INDEX_DATA_DIR"]).startswith(os.path.normcase(r"D:\奇美\PIMS資料分析\data"))
sys.path[:0] = [os.path.join(CODE, "src"), CODE]
import warnings; warnings.filterwarnings("ignore")
import health_index; assert health_index.__file__.lower().startswith(CODE.lower())
import numpy as np
from health_index.adapters import registry as reg
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.alarms import build_alarm_event
from health_index.deploy.bundle import load
from health_index.deploy.episodes import direction_of
from health_index.deploy.runner import WindowScore
ro = wsd._connect_ro(wsd.data_dir()); sid = ro.execute("SELECT id FROM snapshots").fetchone()["id"]; ro.close()
name = wsd.dataset_name(sid, 1); bp = os.path.join(os.environ["HEALTH_INDEX_MODELS_DIR"], "model.joblib")
ds, _ = reg.build(name); n = len(ds.frame)
t0 = time.perf_counter()
b = load(bp); cols = list(b.x_columns)
X = ds.frame[cols].to_numpy(float)[n-60:n]
sc = WindowScore(n-60, n, 0.5, {"L1": 1.0}, {}, True, True, 3, status="alarm", reasons=[])
ev = build_alarm_event(b, sc, X)
top = ev.top_contributors[0][0]
d = direction_of(b.health.mspc_.mean_, b.health.mspc_.std_, X, cols.index(top), variable=top, column_name=top, data_column=top)
print(f"stored-score path (load+X+RBC+direction): {time.perf_counter()-t0:.3f} s", ev.top_contributors[:3], d["z"])
