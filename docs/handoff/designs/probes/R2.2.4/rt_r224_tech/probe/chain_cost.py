import os, sys, time
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = S + "/run/data"
os.environ["HEALTH_INDEX_MODELS_DIR"] = S + "/run/models"
assert all(not os.path.abspath(os.environ[k]).startswith("D:\\") for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR")), "not isolated"
sys.path[:0] = [S + "/copy/src", S + "/copy"]
os.chdir(S + "/copy")
import health_index
assert os.path.abspath(health_index.__file__).replace("\\", "/").startswith(os.path.abspath(S + "/copy").replace("\\", "/")), health_index.__file__
print("health_index from", health_index.__file__)
from health_index.deploy import demo
ov = demo.dataset_overview("tep_tp")
cols = list(ov["x_columns"])
subset = cols[:-2]
for mode in ("auto", "auto_long"):
    t = time.perf_counter(); r = demo.resolve_golden_runs("tep_tp", mode, window=120); a = time.perf_counter() - t
    t = time.perf_counter(); demo.fit_plan_preview("tep_tp", mode, 120, subset); b = time.perf_counter() - t
    print(f"{mode}: resolve_golden_runs {a:.2f}s; fit_plan_preview(subset) {b:.2f}s; sum {a+b:.2f}s; runs={len(r['runs'])}")
