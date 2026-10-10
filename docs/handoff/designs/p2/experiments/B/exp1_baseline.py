"""exp1: reproduce current repo behaviour (HEAD of fix/p0-2026-10) on IndPenSim through the wizard's own pure functions.

Golden = batches 1-20 (all confirmed), test = 21-30 / 31-60 / 61-90 / 91-100, all params x (mean,std), trim 5 %.
"""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np, pandas as pd
sys.path.insert(0, HERE)
import pen_bridge as pb
from health_index.adapters import registry
from health_index.adapters.base import GroundTruth, Segment
from health_index.interface import ProcessDataset
from frontend import batch_wizard as bw

FR, XC, INFO = pb.frame(slot=True)

def builder(**kw):
    fr = FR.drop(columns=["_fault", "_k"])
    return ProcessDataset(frame=fr, x_columns=XC, name="pen_b"), GroundTruth(
        x_columns=XC, golden_mask=(FR["_k"] <= 20).to_numpy(), segments=(), drift_mask=FR["_fault"].to_numpy())

registry.register("pen_b", builder, overwrite=True)
slot = lambda k: (pb.BASE + pd.Timedelta(hours=pb.SLOT_H * (k - 1))).isoformat()
t0 = time.perf_counter()
cut = bw.do_cut("pen_b", "PEN-1", slot(1), slot(21), pb.SLOT_H * 60)
c = bw._CUT[cut]
assert len(c["spans"]) == 20, len(c["spans"])
params = list(XC); stats = ["mean", "std"]; trim = 5.0
out = bw.convert_cells(cut, params, stats, trim)
job = next(bw._token); bw._JOBS[job] = {**out, "done": True, "error": None}
golden = list(range(20))
m = bw.fit_from_job(job, cut, golden, stable_batches=golden, qualified_batches=golden, review_note="exp1 scratch")
model = bw._MODELS[m][0]
res = {"n_x": len(XC), "x_columns": list(XC), "mapping": model.mapping_kind, "reduced": model.reduced_, "r": model.r_,
       "n_feat": len(bw._MODELS[m][1])}
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    st = bw.score_test_interval("pen_b", "PEN-1", slot(a), slot(b + 1), pb.SLOT_H * 60, m, params, stats, trim)
    r = bw._SCORES[st]
    B = r["batches"]
    flagged = [bool(x["anomaly"] or x["g3_ad_alarm"]) for x in B]
    res[name] = dict(n=len(B), flagged=int(sum(flagged)), t2spe=int(sum(x["anomaly"] for x in B)),
                     g3=int(sum(bool(x["g3_ad_alarm"]) for x in B)),
                     g3_lev_only=int(sum(x["g3_ad_reason"] == "leverage" for x in B)),
                     g3_yrange=int(sum("Ŷ範圍" in (x["g3_ad_reason"] or "") for x in B)),
                     leverage=[round(x["leverage"], 3) for x in B], yhat=[round(x["yhat"], 2) for x in B],
                     y=[None if v is None else round(v, 2) for v in r["y"]],
                     g3_top=[x["g3_ad_top"] for x in B],
                     g1=(r["y_monitor"]["g1"] or {}).get("alarm") if isinstance(r["y_monitor"]["g1"], dict) else None,
                     lev_limit=r["summary"]["applicability"]["lev_limit"],
                     lev_informative=r["summary"]["applicability"]["leverage_informative"])
res["elapsed_s"] = round(time.perf_counter() - t0, 2)
json.dump(res, open(os.path.join(HERE, "exp1_baseline.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for k, v in res.items():
    if isinstance(v, dict):
        print(k, {kk: v[kk] for kk in ("n", "flagged", "t2spe", "g3", "g3_lev_only", "g3_yrange", "lev_limit")})
print("mapping", res["mapping"], "reduced", res["reduced"], "r", res["r"], "n_feat", res["n_feat"], "nx", res["n_x"], "s", res["elapsed_s"])
