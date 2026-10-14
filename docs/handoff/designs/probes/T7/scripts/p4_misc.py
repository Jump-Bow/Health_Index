"""T7 probe 4: segmentation listing cost on own data; tep_tp golden wavelet cost (HEAD copy)."""
import os, sys, time, warnings, json, functools, builtins
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(S, "ws2")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(S, "models")
print = functools.partial(builtins.print, flush=True)
import health_index
assert os.path.normcase(os.path.abspath(health_index.__file__)).startswith(os.path.normcase(os.path.abspath(os.path.join(S, "repo"))))
import numpy as np
from health_index.adapters import registry
from health_index.deploy.sources import segment_starts, segment_ids
from health_index.deploy.workspace_datasets import applicable_mask
from health_index.deploy import reentry
from health_index.preprocess.features import detect_steady_segments
name = json.load(open(os.path.join(S, "out", "p2.json"), encoding="utf-8"))["name"]
ds, gt = registry.build(name)
fr = ds.frame
res = {}
t0 = time.time()
app = applicable_mask(fr, ["A"])
codes = segment_starts(fr, stop_gap_minutes=30)
segs = segment_ids(fr, stop_gap_minutes=30, applicable=app, codes=codes)
res["segment_ids_s"] = round(time.time() - t0, 3)
t0 = time.time()
a = reentry._arrays(fr)
bounds = list(reentry._segment_bounds(a, np.asarray(segs), list(range(100, 6100)), 30.0))
res["segment_bounds_s"] = round(time.time() - t0, 3)
res["bounds"] = [(int(sid), int(r), int(e), list(c), bool(b)) for sid, r, e, j, c, b, between, cur in bounds]
print(json.dumps(res, ensure_ascii=False))
tds, tgt = registry.build("tep_tp")
TX = tds.frame[list(tgt.x_columns)].to_numpy(dtype=float)
g = TX[np.asarray(tgt.golden_mask)]
t0 = time.time()
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    detect_steady_segments(g, method="wavelet")
res["tep_tp_golden_wavelet_s"] = round(time.time() - t0, 2)
print("tep_tp golden wavelet", res["tep_tp_golden_wavelet_s"], len(g))
json.dump(res, open(os.path.join(S, "out", "p4.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
