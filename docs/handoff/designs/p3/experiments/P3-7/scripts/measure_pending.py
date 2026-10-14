"""沒能啟用的模型（ccpp）：直接量 _score_current 與 score_timeline（成本與是否啟用無關）。"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.adapters import registry
pid = sys.argv[1]
store = AssetStore(REG)
p = store.get_process(pid)
m = max(store.list_models(pid), key=lambda x: x["version"])
eff = policy.resolve(DATA, "stop_gap_minutes", policy.line_ref(p))
bp = os.path.join(MODELS, m["path"])
with T("registry.build"): ds, gt = registry.build(p["dataset"])
print("rows", len(ds.frame))
extra = {}
with T("_score_current"): r = demo._score_current(MODELS, m, 60, extra, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"])
print(r, {k: extra.get(k) for k in ("pending", "unavailable_reason")})
with T("score_timeline"):
    tl = demo.score_timeline(bp, p["dataset"], window=None, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"],
                             acceptance=m.get("acceptance"))
print("windows", tl["n_evaluated_windows"], "excluded", tl["n_excluded_windows"], "alarms", tl["n_alarms"], "by_reason", tl["n_excluded_by_reason"])
