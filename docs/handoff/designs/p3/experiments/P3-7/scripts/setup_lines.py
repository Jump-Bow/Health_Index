import os, sys, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
os.makedirs(DATA, exist_ok=True); os.makedirs(MODELS, exist_ok=True)
at = dt.datetime.now(dt.timezone.utc).isoformat()
which = sys.argv[1:] or ["tep", "ccpp", "steel"]
for ds in which:
    p = demo.create_process(REG, display_name=f"{ds} 示範線", dataset=ds, at=at, by="p3-7量測")
    snap = policy.snapshot(DATA, at=at, line=policy.line_ref(AssetStore(REG).get_process(p["id"])))
    with T(f"build {ds}"):
        r = demo.build_model_for_process(REG, MODELS, p["id"], golden="auto", window=60, at=at, policy=snap, by="p3-7量測")
    print(ds, "saved", r.get("saved"), r.get("block_reason"), json.dumps(r.get("activation"), ensure_ascii=False, default=str)[:400])
    if r.get("saved"):
        try:
            rec = demo.activate_model_for_process(REG, MODELS, DATA, r["model"]["id"], by="p3-7量測", at=at,
                                                  note="量測", acknowledge_unverified=True)
            print(ds, "activated v", rec["version"], rec.get("activation_mode"))
        except Exception as exc:
            print(ds, "activate failed", exc)
