"""GAP-R2.2.4 修訂者複核紅隊事實主張（隔離複本、隔離資料夾）。"""
import os, sys, time, json, tempfile
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = S + "/run/data"
os.environ["HEALTH_INDEX_MODELS_DIR"] = S + "/run/models"
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert "PIMS" not in os.path.abspath(os.environ[k]) or "Temp" in os.path.abspath(os.environ[k]), os.environ[k]
    assert not os.path.abspath(os.environ[k]).startswith("D:\\"), os.environ[k]
sys.path[:0] = [S + "/copy/src", S + "/copy"]
os.chdir(S + "/copy")
import health_index
assert os.path.abspath(health_index.__file__).replace("\\", "/").startswith(os.path.abspath(S + "/copy").replace("\\", "/")), health_index.__file__
print("health_index from", health_index.__file__)

# 1) atomic_json_write 在 Windows 的換行
from health_index.deploy import runner
p = os.path.join(S, "run", "crlf.json")
runner.atomic_json_write({"a": 1, "b": [1, 2]}, p)
raw = open(p, "rb").read()
print("atomic_json_write:", sys.platform, "CRLF" if b"\r\n" in raw else "LF")

# 2) Dash 元件：哪些輸入框有 debounce；callback_map 中誰寫 auto-runs、誰以 wiz-proc 為 Input
import frontend.demo_app as ui
def walk(c):
    yield c
    ch = getattr(c, "children", None)
    if isinstance(ch, (list, tuple)):
        for x in ch:
            yield from walk(x)
    elif ch is not None and hasattr(ch, "_prop_names"):
        yield from walk(ch)
want = {"wiz-name", "wiz-sg-reason", "wiz-sg-value", "window", "wiz-confirm-note"}
seen = {}
for c in walk(ui.app.layout):
    cid = getattr(c, "id", None)
    if cid in want:
        seen[cid] = (type(c).__name__, getattr(c, "debounce", None))
print("debounce:", seen)
writers = {}
wp_inputs = []
for key, cb in ui.app.callback_map.items():
    outs = key.strip(".").split("...")
    name = cb["callback"].__name__ if hasattr(cb["callback"], "__name__") else str(cb["callback"])
    fn = getattr(cb["callback"], "__wrapped__", cb["callback"])
    fname = getattr(fn, "__name__", "?")
    for o in outs:
        if o.startswith("auto-runs.") or o.startswith("wiz-proc.") or o.startswith("wiz-name.value"):
            writers.setdefault(o.split("@")[0], []).append(fname)
    if any(i.get("id") == "wiz-proc" for i in cb["inputs"]):
        wp_inputs.append(fname)
print("writers:", json.dumps(writers, ensure_ascii=False))
print("wiz-proc inputs:", len(wp_inputs), sorted(wp_inputs))

# 3) 接續連鎖成本（tep_tp、window=120、取消 2 個參數）
from health_index.deploy import demo
ov = demo.dataset_overview("tep_tp")
cols = list(ov["x_columns"])
subset = cols[:-2]
for mode in ("auto", "auto_long"):
    t = time.perf_counter(); r = demo.resolve_golden_runs("tep_tp", mode, window=120); a = time.perf_counter() - t
    t = time.perf_counter(); demo.fit_plan_preview("tep_tp", mode, 120, subset); b = time.perf_counter() - t
    print(f"{mode}: resolve_golden_runs {a:.2f}s; fit_plan_preview(subset) {b:.2f}s; sum {a+b:.2f}s; runs={len(r['runs'])}")
