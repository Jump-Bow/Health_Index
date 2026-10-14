"""紅隊探針 2：T-DQ3 的變異目標在隱性偏移資料上是否真的會紅——在有真值偏移段的資料上，
比較 2x 規則、固定 k=5、k 改 1 三種規則在偏移列上的被標格數（被標＝會讓偏移段變無法判讀）。"""
import os, sys
SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src"))
os.chdir(os.path.join(SP, "run"))
import warnings; warnings.simplefilter("ignore")
import numpy as np
import health_index
assert os.path.abspath(health_index.__file__).startswith(SP)
from health_index.adapters import registry
exec(open(os.path.join(SP, "probe_rt.py"), encoding="utf-8").read().split("for name in")[0].split("from health_index.adapters import registry")[1])
for name in ["synthetic", "tep_tp", "ccpp_covert", "steel_covert"]:
    ds, gt = registry.build(name)
    if gt.drift_mask is None:
        print(name, "no drift_mask"); continue
    X = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)
    g = np.flatnonzero(np.asarray(gt.golden_mask)); d = np.flatnonzero(np.asarray(gt.drift_mask))
    L = longest(X[g])
    eq = int(sum((X[d][1:, j] == X[d][:-1, j]).sum() for j in range(X.shape[1])))
    def cnt(F): return int(F[d].sum()), windows_hit(d, F.any(axis=1))
    F2 = flags(X, L, len(g), k=5)
    Ffix = np.column_stack([run_lengths(X[:, j]) >= 5 for j in range(X.shape[1])])
    Fk1 = flags(X, L, len(g), k=1)
    Xr = np.round(X, 1)
    Fr = np.column_stack([run_lengths(Xr[:, j]) >= max(5, 2 * L[j]) for j in range(X.shape[1])])
    print(f"{name}: drift rows={len(d)} adjacent-equal cells in drift={eq}; L golden top={sorted(L)[-4:]}")
    print(f"   flagged cells/windows in drift: 2x(k=5)={cnt(F2)} fixed5={cnt(Ffix)} 2x(k=1)={cnt(Fk1)} round1dp+2x={cnt(Fr)}")
