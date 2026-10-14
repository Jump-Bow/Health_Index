"""T7 probe 3: ssd/wavelet segmentation cost vs rows (HEAD copy)."""
import os, sys, time, warnings, json, functools, builtins
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(S, "ws2")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(S, "models")
print = functools.partial(builtins.print, flush=True)
import health_index
assert os.path.normcase(os.path.abspath(health_index.__file__)).startswith(os.path.normcase(os.path.abspath(os.path.join(S, "repo"))))
import numpy as np
from health_index.adapters import registry
from health_index.deploy import workspace_datasets as wsd
from health_index.preprocess.features import detect_steady_segments
name = json.load(open(os.path.join(S, "out", "p2.json"), encoding="utf-8"))["name"]
ds, gt = registry.build(name)
X = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)[100:]
res = {}
for meth, sizes in (("ssd", (1500,)), ("wavelet", (500, 1000, 1500))):
    for n in sizes:
        t0 = time.time()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            detect_steady_segments(X[:n], method=meth)
        res[f"{meth}_{n}"] = round(time.time() - t0, 2); print(meth, n, res[f"{meth}_{n}"])
tds, tgt = registry.build("tep_tp")
TX = tds.frame[list(tgt.x_columns)].to_numpy(dtype=float)
dm = np.flatnonzero(np.asarray(tgt.drift_mask)); q = TX[dm.min():dm.max() + 1]; g = TX[np.asarray(tgt.golden_mask)]
for meth in ("ssd", "wavelet"):
    t0 = time.time(); detect_steady_segments(q, method=meth); res[f"tep_tp_query_{meth}"] = round(time.time() - t0, 2); print("tep_tp query", meth, res[f"tep_tp_query_{meth}"], len(q))
t0 = time.time(); detect_steady_segments(g, method="ssd"); res["tep_tp_golden_ssd"] = round(time.time() - t0, 2); print("tep_tp golden ssd", res["tep_tp_golden_ssd"], len(g))
json.dump(res, open(os.path.join(S, "out", "p3.json"), "w"), indent=1)
