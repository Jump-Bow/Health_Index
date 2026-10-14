"""R2.2.4 設計量測（唯讀複本；隔離 HEALTH_INDEX_*）。"""
import json
import os
import statistics
import sys
import time

SP = os.environ["P3GAP_SP"]
COPY = os.path.join(SP, "head")
RUN = os.path.join(SP, "run")
assert os.path.abspath(os.environ["HEALTH_INDEX_DATA_DIR"]).startswith(os.path.abspath(RUN)), "DATA_DIR 未隔離"
assert os.path.abspath(os.environ["HEALTH_INDEX_MODELS_DIR"]).startswith(os.path.abspath(RUN)), "MODELS_DIR 未隔離"
assert os.path.abspath(os.getcwd()) == os.path.abspath(COPY), "cwd 必須是複本根目錄"

import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(COPY)), health_index.__file__
print("health_index:", health_index.__file__)

out = {}

# 1) 草稿寫入成本：鎖＋原子寫入一份約 3 KB 的 JSON
from health_index.deploy.filelock import file_lock  # noqa: E402
from health_index.deploy.runner import atomic_json_write  # noqa: E402

draft_dir = os.path.join(RUN, "data", "wizard_drafts_probe")
os.makedirs(draft_dir, exist_ok=True)
path = os.path.join(draft_dir, "wd-probe.json")
doc = {"schema_version": 1, "id": "wd-probe", "status": "open", "mode": "new", "step": 3,
       "settings": {"dataset": "ws-0123456789abcdef-1", "features": [f"TAG_{i:03d}" for i in range(60)],
                    "golden_mode": "auto_long", "golden_range": [0, 3000], "golden_segs": [],
                    "auto_runs": {"runs": [[i * 100, i * 100 + 80] for i in range(20)], "mode": "auto_long", "window": 60},
                    "window": 60, "stop_gap": {"value": 240, "reason": "依 9 月停機紀錄"}},
       "history": [{"at": "2026-10-14T15:20:00+08:00", "by": "王小明", "what": "建立"}] * 5}
size = len(json.dumps(doc, ensure_ascii=False).encode("utf-8"))
ts = []
for i in range(200):
    doc["rev"] = i
    t0 = time.perf_counter()
    with file_lock(path):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                json.load(f)
        atomic_json_write(doc, path)
    ts.append(time.perf_counter() - t0)
ts.sort()
out["draft_write"] = {"bytes": size, "n": len(ts), "median_ms": round(statistics.median(ts) * 1000, 2),
                      "p95_ms": round(ts[int(0.95 * len(ts))] * 1000, 2), "max_ms": round(ts[-1] * 1000, 2)}

# 2) 接著做時要重跑的資料載入（與今天在第①關選資料相同）
from health_index.deploy import demo  # noqa: E402


def timed(fn, *a, **k):
    t0 = time.perf_counter()
    r = fn(*a, **k)
    return r, round(time.perf_counter() - t0, 3)


_, out["overview_tep_tp_s_first"] = timed(demo.dataset_overview, "tep_tp")
_, out["preview_tep_tp_s_first"] = timed(demo.dataset_preview, "tep_tp")
_, out["overview_tep_tp_s_again"] = timed(demo.dataset_overview, "tep_tp")
_, out["preview_tep_tp_s_again"] = timed(demo.dataset_preview, "tep_tp")
for mode in ("auto", "auto_long"):
    r, s = timed(demo.resolve_golden_runs, "tep_tp", mode, window=60)
    out[f"resolve_golden_runs_{mode}_s"] = s
    out[f"resolve_golden_runs_{mode}_runs"] = len(r.get("runs") or [])
    _, out[f"resolve_golden_runs_{mode}_s_again"] = timed(demo.resolve_golden_runs, "tep_tp", mode, window=60)

# 3) 精靈 callback 的連鎖：哪些 callback 以 wiz-proc／dataset／golden-spec 等為 Input
t0 = time.perf_counter()
from frontend import demo_app as ui  # noqa: E402
out["import_demo_app_s"] = round(time.perf_counter() - t0, 2)
assert os.path.abspath(ui.__file__).startswith(os.path.abspath(COPY)), ui.__file__
watch = ("wiz-proc", "dataset", "feature-sel", "golden-spec", "window", "wiz-name", "golden-mode", "golden-range",
         "auto-runs", "preview-store", "wiz-created", "wstep", "wizard-pending")
fan = {w: [] for w in watch}
for key, cb in ui.app.callback_map.items():
    name = getattr(cb.get("callback"), "__name__", "?")
    for i in cb.get("inputs", []):
        if i.get("id") in fan:
            fan[i["id"]].append(f"{name}({i.get('property')})")
out["inputs_fanout"] = {k: sorted(set(v)) for k, v in fan.items()}
writers = {w: [] for w in watch}
for key, cb in ui.app.callback_map.items():
    name = getattr(cb.get("callback"), "__name__", "?")
    for part in key.strip(".").split("..."):
        part = part.strip(".")
        for w in watch:
            if part.startswith(w + ".") or part == w:
                writers[w].append(name)
out["writers"] = {k: sorted(set(v)) for k, v in writers.items()}

json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
print()
