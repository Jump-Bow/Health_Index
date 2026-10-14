"""T7 probe 2: own data (ws-) through segment_view at HEAD; costs; NaN behaviour; Holm with more reps."""
import os, sys, time, warnings, json, dataclasses
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(S, "ws2")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(S, "models")
import health_index, builtins, functools
print = functools.partial(builtins.print, flush=True)
REPO = os.path.normcase(os.path.abspath(os.path.join(S, "repo")))
assert os.path.normcase(os.path.abspath(health_index.__file__)).startswith(REPO), health_index.__file__
import numpy as np, pandas as pd
from health_index.deploy.data_workspace import DataWorkspace
from health_index.deploy import workspace_datasets as wsd, demo
from health_index.adapters import registry
from health_index.config import DEFAULT
from health_index.preprocess.features import detect_steady_segments, segment_drift_view
assert os.path.normcase(os.path.abspath(str(wsd.data_dir()))).startswith(os.path.normcase(os.path.abspath(S)))
P = 22; N = 43200
feats = [f"T{i:02d}" for i in range(P)]
rng = np.random.default_rng(3)
z = rng.normal(size=(N, P))
z = 0.6 * z + 0.4 * np.roll(z, 1, axis=1)  # some correlation
v = 50 + 5 * z
prod = np.array(["A"] * N, dtype=object); prod[14400:21600] = "B"
v[14400:21600] += 8  # product B different level
# re-entry A from 21600 with a covert-ish shift in 3 params after return
v[21600:, 3] += 1.5; v[21600:, 7] -= 1.5
mode = np.array(["steady"] * N, dtype=object); mode[21600:21660] = "transition"
v[30000:30010, 5] = -9999  # invalid code -> NaN
t = pd.date_range("2026-08-01 00:00", periods=N, freq="min")
df = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"), **{f: np.round(v[:, i], 3) for i, f in enumerate(feats)},
                   "產品": prod, "機台": "L1", "模式": mode, "批次": np.where(np.arange(N) < 14400, "C1", np.where(np.arange(N) < 21600, "C2", "C3"))})
raw = df.to_csv(index=False).encode("utf-8")
print("csv MB", round(len(raw) / 2**20, 2))
store = DataWorkspace(os.path.join(S, "ws2"))
up = store.upload("own.csv", raw)
mapping = dict(timestamp="時間", features=feats, timezone="Asia/Taipei", machine_column="機台", product_column="產品", machine=None,
               product=None, mode_column="模式", campaign_column="批次", mode=None, y_column=None, units={f: "C" for f in feats},
               sample_seconds=60, invalid_codes={f: [-9999, -99999, 99999] for f in feats})
rec = store.create_snapshot(up["id"], mapping, title="T7 探針")
name = wsd.dataset_name(rec["id"], 1)
res = {"name": name}
wsd.clear_cache()
t0 = time.time(); ds, gt = registry.build(name); res["build_cold_s"] = round(time.time() - t0, 3)
t0 = time.time(); ds, gt = registry.build(name); res["build_warm_s"] = round(time.time() - t0, 3)
res["segments"] = [(s.start, s.end, s.label) for s in gt.segments]
res["nan_rows"] = int(ds.frame[feats].isna().any(axis=1).sum())
# HEAD behaviour with no golden / no query
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    t0 = time.time()
    try:
        vv = demo.segment_view(name)
        res["head_default"] = dict(sec=round(time.time() - t0, 2), golden_n=vv["golden"]["n"], query=[vv["query"]["start"], vv["query"]["end"]],
                                   m=vv["drift"]["n_comparisons"], n_sig=vv["drift"]["n_significant"],
                                   n_none=sum(c["z"] is None for c in vv["drift"]["cells"]), n_cells=len(vv["drift"]["cells"]))
    except Exception as e:
        res["head_default"] = f"{type(e).__name__}: {e}"
    res["head_default_warnings"] = [str(x.message)[:120] for x in w][:5]
# explicit periods: reference = first A [100, 6100) (6000 rows), query = re-entry A first 3000 rows [21660, 24660)
for meth, gold, qry in (("trim", (100, 6100), (21660, 24660)), ("ssd", (100, 1600), (21660, 22410))):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t0 = time.time()
        vv = demo.segment_view(name, method=meth, golden=gold, query=qry)
        d = vv["drift"]
        print("own", meth, round(time.time()-t0,2))
        res[f"own_{meth}"] = dict(sec=round(time.time() - t0, 2), m=d["n_comparisons"], n_sig=d["n_significant"],
                                  top=[(c["param"], c["stat"], c["z"], c["p_raw"]) for c in d["cells"][:4]],
                                  n_gt_band=sum(1 for c in d["cells"] if c["z"] is not None and abs(c["z"]) > d["chance_band_z"]))
# query longer than reference -> all NaN?
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    vv = demo.segment_view(name, method="trim", golden=(100, 3100), query=(21660, 31660))
    res["query_longer"] = dict(n_none=sum(c["z"] is None for c in vv["drift"]["cells"]), n_cells=len(vv["drift"]["cells"]), m=vv["drift"]["n_comparisons"])
# query containing NaN rows (30000..30010 in T05)
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    vv = demo.segment_view(name, method="trim", golden=(100, 6100), query=(29000, 31000), features=["T05", "T06"], stats=["mean"])
    res["query_nan"] = [(c["param"], c["stat"], c["z"], c["p_raw"], c["significant_holm"]) for c in vv["drift"]["cells"]]
    res["query_nan_nsig"] = vv["drift"]["n_significant"]
# cross product: golden A vs query B
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    vv = demo.segment_view(name, method="trim", golden=(100, 6100), query=(15000, 18000), features=feats[:4], stats=["mean"])
    res["cross_product_top"] = [(c["param"], c["z"]) for c in vv["drift"]["cells"][:4]]
Xs = ds.frame[feats].to_numpy(dtype=float)
for nrow in (500, 1000, 2000):
    t0 = time.time(); detect_steady_segments(Xs[100:100+nrow], method="ssd"); res[f"ssd_{nrow}_s"] = round(time.time()-t0, 2); print("ssd", nrow, res[f"ssd_{nrow}_s"])
# Holm attainability with more reps (direct features call; same data selection as own_trim)
X = ds.frame[feats].to_numpy(dtype=float)
g = X[100:6100]; q = X[21660:24660]
for reps in (50, 2640):
    cfg = dataclasses.replace(DEFAULT, w_null_reps=reps)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t0 = time.time()
        qsegs = detect_steady_segments(q, method="trim", config=cfg)
        view = segment_drift_view(g, q, qsegs, feats, config=cfg)
        sec = time.time() - t0
    sig = sum(c["significant_holm"] for c in view["cells"])
    sigp = sorted({c["param"] for c in view["cells"] if c["significant_holm"]})
    print("reps", reps, round(sec,2))
    res[f"reps{reps}"] = dict(sec=round(sec, 2), m=view["n_comparisons"], n_sig=sig, sig_params=sigp)
# same for demo tep (strong drift) with reps 2640
tds, tgt = registry.build("tep")
TX = tds.frame[list(tgt.x_columns)].to_numpy(dtype=float)
gm = np.asarray(tgt.golden_mask); dm = np.flatnonzero(np.asarray(tgt.drift_mask))
for reps in (50, 2640):
    cfg = dataclasses.replace(DEFAULT, w_null_reps=reps)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t0 = time.time()
        q = TX[dm.min():dm.max() + 1]
        view = segment_drift_view(TX[gm], q, detect_steady_segments(q, method="trim", config=cfg), list(tgt.x_columns), config=cfg)
    res[f"tep_reps{reps}"] = dict(sec=round(time.time() - t0, 2), m=view["n_comparisons"], n_sig=sum(c["significant_holm"] for c in view["cells"]))
res["has_ts_tep"] = "timestamp" in tds.frame.columns, str(tds.frame["timestamp"].iloc[0]) if "timestamp" in tds.frame.columns else None
print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
json.dump(res, open(os.path.join(S, "out", "p2.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
