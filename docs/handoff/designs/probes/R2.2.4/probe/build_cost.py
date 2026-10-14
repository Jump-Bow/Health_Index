"""量測：精靈建模（synthetic）一次要多久、模型檔多大、登錄紀錄有哪些欄位（設計 §7、§6 的故障注入測試成本）。"""
import json
import os
import sys
import time

SP = os.environ["P3GAP_SP"]
COPY = os.path.join(SP, "head")
RUN = os.path.join(SP, "run2")
os.makedirs(os.path.join(RUN, "data"), exist_ok=True)
os.makedirs(os.path.join(RUN, "models"), exist_ok=True)
assert os.path.abspath(os.environ["HEALTH_INDEX_DATA_DIR"]).startswith(os.path.abspath(RUN))
assert os.path.abspath(os.environ["HEALTH_INDEX_MODELS_DIR"]).startswith(os.path.abspath(RUN))
assert os.path.abspath(os.getcwd()) == os.path.abspath(COPY)
import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(COPY)), health_index.__file__

from health_index.deploy import demo, policy  # noqa: E402
from health_index.deploy.assets import AssetStore  # noqa: E402

data_dir, models_dir = os.environ["HEALTH_INDEX_DATA_DIR"], os.environ["HEALTH_INDEX_MODELS_DIR"]
reg = os.path.join(models_dir, "registry.json")
at = "2026-10-14T16:00:00+08:00"
out = {}
for ds, golden in (("synthetic", {"range": [0, 300]}), ("tep_tp", "auto")):
    t0 = time.perf_counter()
    p = demo.create_process(reg, display_name=f"量測-{ds}", dataset=ds, at=at, by="量測", reserved=set())
    snap = policy.snapshot(data_dir, at=at, line=policy.line_ref(AssetStore(reg).get_process(p["id"])))
    r = demo.build_model_for_process(reg, models_dir, p["id"], golden=golden, window=60, at=at, features=None,
                                     policy=snap, confirmation=None, by="量測")
    dt = time.perf_counter() - t0
    rec = r.get("model") or {}
    path = os.path.join(models_dir, rec.get("path", "")) if rec else None
    out[ds] = {"saved": r.get("saved"), "seconds": round(dt, 2),
               "joblib_kb": round(os.path.getsize(path) / 1024, 1) if path and os.path.exists(path) else None,
               "record_keys": sorted(rec.keys()), "acceptance_keys": sorted((rec.get("acceptance") or {}).keys())[:40]}
    t1 = time.perf_counter()
    AssetStore(reg).list_models(p["id"], include_deleted=True)
    out[ds]["registry_list_ms"] = round((time.perf_counter() - t1) * 1000, 2)
json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
print()
