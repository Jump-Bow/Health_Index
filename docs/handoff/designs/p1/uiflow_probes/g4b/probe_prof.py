import os, sys, cProfile, pstats, io
G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code"); RUN = os.path.join(G, "run_cost_rows")
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
assert not os.path.normcase(os.environ["HEALTH_INDEX_DATA_DIR"]).startswith(os.path.normcase(r"D:奇美PIMS資料分析data"))
sys.path[:0] = [os.path.join(CODE, "src"), CODE]
import warnings; warnings.filterwarnings("ignore")
import health_index; assert health_index.__file__.lower().startswith(CODE.lower())
from health_index.adapters import registry as reg
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.bundle import load
ro = wsd._connect_ro(wsd.data_dir()); sid = ro.execute("SELECT id FROM snapshots").fetchone()["id"]; ro.close()
name = wsd.dataset_name(sid, 1); bp = os.path.join(os.environ["HEALTH_INDEX_MODELS_DIR"], "model.joblib")
ds, _ = reg.build(name); n = len(ds.frame)
b = load(bp); print("window", b.window, "compute_fwer", b.compute_fwer, "x", len(b.x_columns))
import numpy as np, time
X = ds.frame[list(b.x_columns)].to_numpy(float)[n-60:n]
t0=time.perf_counter(); r = b.health.score(X, compute_fwer=False); print("hi.score last", round(time.perf_counter()-t0,3), "alarm", r["alarm"], "hi", r["health_index"])
X0 = ds.frame[list(b.x_columns)].to_numpy(float)[0:60]
t0=time.perf_counter(); r0 = b.health.score(X0, compute_fwer=False); print("hi.score first", round(time.perf_counter()-t0,3), "alarm", r0["alarm"])
pr = cProfile.Profile(); pr.enable()
demo.window_detail(bp, name, n-60, n, compute_fwer=False)
pr.disable(); s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(18); print(s.getvalue()[:4000])
