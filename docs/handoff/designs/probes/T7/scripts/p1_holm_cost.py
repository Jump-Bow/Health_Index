"""T7 probe 1: Holm attainability + segment_view cost on demo data (HEAD copy)."""
import os, sys, time, warnings, json
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(S, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(S, "models")
import health_index
assert os.path.normcase(os.path.abspath(health_index.__file__)).startswith(os.path.normcase(os.path.abspath(os.path.join(S, "repo")))), health_index.__file__
assert os.path.normcase(os.path.abspath(os.getcwd())) == os.path.normcase(os.path.abspath(os.path.join(S, "repo")))
from health_index.deploy import demo
from health_index.config import DEFAULT
print("w_null_reps", DEFAULT.w_null_reps, "min p", 1/(DEFAULT.w_null_reps+1), "alpha", DEFAULT.fwer_alpha)
out = {}
for name in ("tep_tp", "tep"):
    for meth in ("trim", "ssd"):
        t = time.time()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            v = demo.segment_view(name, method=meth)
        dt = time.time() - t
        d = v["drift"]
        ps = [c["p_raw"] for c in d["cells"] if c["p_raw"] is not None]
        zs = [abs(c["z"]) for c in d["cells"] if c["z"] is not None]
        rec = dict(sec=round(dt, 2), m=d["n_comparisons"], n_sig=d["n_significant"], min_p=min(ps) if ps else None,
                   max_absz=max(zs) if zs else None, n_absz_gt_band=sum(z > d["chance_band_z"] for z in zs),
                   band=d["chance_band_z"], golden=v["golden"], query=[v["query"]["start"], v["query"]["end"]],
                   nseg=v["query"]["n_segments"], params=len(v["params"]))
        print(name, meth, json.dumps(rec, ensure_ascii=False))
        out[f"{name}/{meth}"] = rec
# small m: 1 param x 2 stats
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    v = demo.segment_view("tep_tp", method="trim", features=["xmeas01"], stats=["mean", "std"])
print("tep_tp 1x2", v["drift"]["n_comparisons"], v["drift"]["n_significant"], [(c["param"], c["stat"], c["z"], c["p_raw"]) for c in v["drift"]["cells"]])
json.dump(out, open(os.path.join(S, "out", "p1.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
