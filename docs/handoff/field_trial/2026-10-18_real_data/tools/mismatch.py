# -*- coding: utf-8 -*-
"""同一個模型（用 10 分鐘平均值訓練）分別評「平均值」與「當時值」兩份同期間資料，量資料型態不一致的影響。
用法：set HI_PROJECT=...；python mismatch.py <run_root>（run_e2e 跑過且有 --check-csv 的資料夾）"""
import json
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
ws_dir, md_dir = root / "hi_data" / "workspace", root / "hi_data" / "models"
os.environ["HEALTH_INDEX_DATA_DIR"], os.environ["HEALTH_INDEX_MODELS_DIR"] = str(ws_dir), str(md_dir)
PROJECT = Path(os.environ["HI_PROJECT"])
sys.path[:0] = [str(PROJECT / "src"), str(PROJECT)]

import numpy as np  # noqa: E402
from health_index.deploy import demo, policy, validity_context  # noqa: E402
from health_index.deploy import workspace_datasets as wsd  # noqa: E402
from health_index.deploy.assets import AssetStore  # noqa: E402
from health_index.deploy.data_workspace import DataWorkspace  # noqa: E402

reg = str(md_dir / "registry.json")
store = AssetStore(reg)
model = json.load(open(reg, encoding="utf-8"))["models"][0]
proc = store.get_process(model["process_id"])
line_ref = policy.line_ref(proc)
stop = policy.resolve(ws_dir, "stop_gap_minutes", line_ref)
names = [wsd.dataset_name(s["id"], 1) for s in DataWorkspace(ws_dir).snapshots()]
bpath = str(md_dir / model["path"])
for name in names:
    tl = demo.score_timeline(bpath, name, window=None, max_windows=60, stop_gap_minutes=stop["value"],
                             stop_gap_source=stop["source"], line_name="L1", acceptance=model.get("acceptance"),
                             activation_mode=None, validity=validity_context.context(ws_dir, line_ref))
    pts = tl["all_points"]
    ev = [p for p in pts if p["status"] != "unavailable"]
    hi = [p["health_index"] for p in ev if p.get("health_index") is not None]
    print(f"{'訓練用（平均值）' if name == model['dataset'] else '檢查用（當時值）'}: 段數 {len(pts)}，可判讀 {len(ev)}，"
          f"持續告警 {sum(1 for p in pts if p.get('persisted_alarm'))}，健康度中位數 {np.median(hi):.3f}，"
          f"P25 {np.percentile(hi, 25):.3f}")
