import os, sys, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
pid, s, e = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
at = dt.datetime.now(dt.timezone.utc).isoformat()
snap = policy.snapshot(DATA, at=at, line=policy.line_ref(AssetStore(REG).get_process(pid)))
with T(f"build {pid} [{s},{e})"):
    r = demo.build_model_for_process(REG, MODELS, pid, golden=(s, e), window=60, at=at, policy=snap, by="p3-7量測")
print(pid, "saved", r.get("saved"), r.get("block_reason"), (r.get("acceptance") or {}).get("fwer_rule"), flush=True)
if r.get("saved"):
    rec = demo.activate_model_for_process(REG, MODELS, DATA, r["model"]["id"], by="p3-7量測", at=at, note="量測",
                                          acknowledge_unverified=True)
    print(pid, "activated v", rec["version"], rec.get("activation_mode"), flush=True)
