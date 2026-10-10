"""exp5: L5 DTW cost (Rule 6) and detection numbers on IndPenSim with the repo's BatchDTW (config defaults:
dtw_resample_len=100, dtw_band=0.15, k=2). Uses the repo adapter indpensim.load() (25 X incl. online P) exactly as
tests/test_indpensim.py does, and a 22-X variant without the online product P / off-line lab columns.
"""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import numpy as np
sys.path.insert(0, HERE)
import pen_bridge as pb
from health_index.adapters import indpensim as ip
from health_index.detectors.batch_dtw import BatchDTW

os.chdir(r"D:/奇美/PIMS資料分析")  # adapter default path is relative (data/indpensim); read-only
ds = ip.load()
out = {}
for label, cols in (("adapter_25x", None), ("online_22x", "22")):
    if cols is None:
        batches = ds.batches
    else:
        names = pb.x_columns(list(pb.raw().columns))
        keep = [i for i, c in enumerate(ds.x_columns) if c in set(names)]
        batches = [b[:, keep] for b in ds.batches]
    t0 = time.perf_counter()
    det = BatchDTW().fit([batches[i] for i in range(20)])
    t_fit = time.perf_counter() - t0
    t1 = time.perf_counter()
    scores = [det.score(batches[i]) for i in range(20, 100)]
    t_score = (time.perf_counter() - t1) / 80
    flags = np.array(scores) > det.threshold_
    out[label] = dict(n_x=int(batches[0].shape[1]), fit_s=round(t_fit, 3), score_per_batch_s=round(t_score, 4),
                      normal_21_30=int(flags[0:10].sum()), operator_31_60=int(flags[10:40].sum()),
                      apc_61_90=int(flags[40:70].sum()), fault_91_100=int(flags[70:80].sum()),
                      fault_flags=[int(x) for x in flags[70:80]])
    # cost model: one banded DTW pair
    a, b = det.ref_[0], det.ref_[1]
    t2 = time.perf_counter()
    for _ in range(50):
        det._dtw(a, b)
    out[label]["one_pair_ms"] = round((time.perf_counter() - t2) / 50 * 1000, 2)
out["raw_len_range"] = [int(min(len(b) for b in ds.batches)), int(max(len(b) for b in ds.batches))]
json.dump(out, open(os.path.join(HERE, "exp5_dtw_cost.json"), "w"), indent=1)
print(json.dumps(out, indent=1))
