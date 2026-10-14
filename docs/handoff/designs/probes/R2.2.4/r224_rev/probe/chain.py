import os, sys, time
S = sys.argv[1]
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(S) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(S)
sys.path[:0] = [S + "/copy/src", S + "/copy"]
os.chdir(S + "/copy")
import health_index
assert health_index.__file__.replace("\\","/").startswith(S), health_index.__file__
from health_index.deploy import demo
cols = list(demo.dataset_overview("tep_tp")["x_columns"]); subset = cols[:-2]
for mode in ("auto", "auto_long"):
    t = time.perf_counter(); r = demo.resolve_golden_runs("tep_tp", mode, window=120); a = time.perf_counter() - t
    t = time.perf_counter(); demo.fit_plan_preview("tep_tp", mode, 120, subset); b = time.perf_counter() - t
    t = time.perf_counter(); demo.fit_plan_preview("tep_tp", mode, 120, None); c = time.perf_counter() - t
    print(f"{mode}: resolve {a:.2f}s; fit_plan_preview(subset) {b:.2f}s; fit_plan_preview(all, spec str) {c:.2f}s; runs={len(r['runs'])}")
