"""量一條線：首頁燈（_score_current 拆解）、assets_overview(only)、line_detail_data(延後)、score_timeline（cProfile）、_run 的 incident_detail。"""
import os, sys, json, cProfile, pstats, io, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.adapters import registry
from health_index.deploy.bundle import load
ds_name = sys.argv[1]
prof = "--prof" in sys.argv
store = AssetStore(REG)
p = next(x for x in store.list_processes() if x["dataset"] == ds_name)
cur = store.current_model(p["id"])
assert cur is not None, "no current model"
eff = policy.resolve(DATA, "stop_gap_minutes", policy.line_ref(p))
bp = os.path.join(MODELS, cur["path"])
print("line", p["id"], "model", cur["id"], "stop_gap", eff)
with T("registry.build #1"): ds, gt = registry.build(ds_name)
with T("registry.build #2"): ds, gt = registry.build(ds_name)
print("rows", len(ds.frame), "cols", list(ds.frame.columns)[:12])
with T("bundle load"): b = load(bp)
print("window", b.window, "compute_fwer", getattr(b, "compute_fwer", None), "k", getattr(b.config, "drift_persistence_k", None),
      "x", len(b.x_columns), "y_health", b.y_health is not None)
with T("_timeline_segments"): segs = demo._timeline_segments(b, ds.frame, b.window, eff["value"])[0]
with T("_current_window"): s = demo._current_window(b, ds.frame, b.window, eff["value"])
print("current window", s.start, s.end, s.raw_alarm, s.persisted_alarm, s.health_index)
extra = {"evidence_time": None}
with T("_reentry_watch_safe"): demo._reentry_watch_safe(b, ds.frame, b.window, eff["value"], extra)
extra = {}
with T("_score_current total"):
    r = demo._score_current(MODELS, cur, 60, extra, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"])
print("score_current", r)
with T("assets_overview(only)"):
    ov = demo.assets_overview(REG, MODELS, incidents_path=INC, workspace_dir=DATA, only=p["id"])
with T("assets_overview(all)"):
    ov = demo.assets_overview(REG, MODELS, incidents_path=INC, workspace_dir=DATA)
print("n_assets", ov["n_assets"], [(a["process_id"], a["status"]) for a in ov["assets"]])
sys.path.insert(0, REPO)
from frontend import fleet
with T("line_detail_data(deferred)"):
    d = fleet.line_detail_data(REG, MODELS, INC, p["id"], workspace_dir=DATA, with_timeline=False)
if "--no-tl" in sys.argv:
    sys.exit(0)
rec = cur
pr = cProfile.Profile() if prof else None
t0 = time.perf_counter()
if pr: pr.enable()
tl = demo.score_timeline(bp, ds_name, window=None, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"],
                         line_name=p["display_name"], acceptance=rec.get("acceptance"), activation_mode=rec.get("activation_mode"))
if pr: pr.disable()
dt_tl = time.perf_counter() - t0
print(f"[time] score_timeline: {dt_tl:.2f}s  windows={tl['n_evaluated_windows']} excluded={tl['n_excluded_windows']} alarms={tl['n_alarms']} reentries={len(tl['reentries'])}")
if pr:
    s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(45); print(s.getvalue()[:9000])
    s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats("tottime").print_stats(25); print(s.getvalue()[:6000])
alarmed = [x for x in tl["all_points"] if x["persisted_alarm"]]
if alarmed:
    worst = min(alarmed, key=lambda x: x["health_index"])
    with T("incident_detail(worst)"):
        demo.incident_detail(bp, ds_name, worst["start"], worst["end"], tag_map={})
import pickle, copy
blob = pickle.dumps(tl, protocol=pickle.HIGHEST_PROTOCOL)
js = json.dumps(tl, ensure_ascii=False, default=str)
print("size pickle", len(blob), "json", len(js.encode()))
with T("deepcopy tl"): copy.deepcopy(tl)
with T("pickle.loads tl"): pickle.loads(blob)
with T("json.loads tl"): json.loads(js)
