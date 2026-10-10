"""紅隊：YHealthIndex.fit 以同一批資料校準 split-CP（in-sample）時，GPR 路徑（Y 200–1000 筆）段外覆蓋率是否仍約 90%。"""
import os, sys, json
R = os.path.dirname(os.path.abspath(__file__)); SCR = os.path.dirname(os.path.dirname(R))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(R, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(R, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.path.abspath(os.environ[k]).lower().startswith(SCR.lower())
sys.path[:0] = [r"D:\奇美\PIMS資料分析\src"]
import warnings; warnings.filterwarnings("ignore")
import numpy as np
from health_index.y_health import YHealthIndex
out = []
for s in range(5):
    rng = np.random.default_rng(s); p = 6; n = 300
    X = rng.normal(size=(n + 2000, p)); w = rng.normal(size=p)
    y = np.sin(X[:, 0]) * 2 + X @ w * 0.5 + rng.normal(size=n + 2000) * 0.8
    yh = YHealthIndex().fit(X[:n], y[:n]); ss = yh.ss_
    lo, hi = ss.predict_interval(X[n:]) if hasattr(ss, "predict_interval") else (None, None)
    cov = float(np.mean((y[n:] >= lo) & (y[n:] <= hi))) if lo is not None else None
    r = {"seed": s, "kind": type(ss).__name__, "cp_available": bool(getattr(ss, "cp_available", False)), "oos_coverage": cov}
    print(r, flush=True); out.append(r)
json.dump(out, open(os.path.join(R, "r4_cp_insample.json"), "w"), indent=1)
