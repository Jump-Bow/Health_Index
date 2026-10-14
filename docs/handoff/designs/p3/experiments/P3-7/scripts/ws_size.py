"""燈號那一段的 WindowScore pickle 大小（LAMPS 單筆）與 pickle 往返是否相同。"""
import os, sys, pickle
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.bundle import load
from health_index.adapters import registry
store = AssetStore(REG)
for ds_name in ("ccpp", "steel"):
    p = next(x for x in store.list_processes() if x["dataset"] == ds_name)
    cur = store.current_model(p["id"]); eff = policy.resolve(DATA, "stop_gap_minutes", policy.line_ref(p))
    b = load(os.path.join(MODELS, cur["path"])); ds, _ = registry.build(ds_name)
    s = demo._current_window(b, ds.frame, b.window, eff["value"])
    blob = pickle.dumps(s, protocol=pickle.HIGHEST_PROTOCOL)
    print(ds_name, "WindowScore pickled bytes", len(blob), "roundtrip equal", pickle.loads(blob) == s, "fwer", bool(s.fwer))
