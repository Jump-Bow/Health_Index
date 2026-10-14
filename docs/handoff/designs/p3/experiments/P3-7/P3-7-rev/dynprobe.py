"""T-CC8b 原型：被快取的函式執行期間，除了 bundle.load 與 registry.build 之內，不得開檔、連資料庫。"""
import builtins, io, os, sys, sqlite3, pathlib
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "run", "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "run", "models")
assert "P3-7-rev" in os.environ["HEALTH_INDEX_DATA_DIR"] and "P3-7-rev" in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path[:0] = [os.path.join(HERE, "repo", "src"), os.path.join(HERE, "repo")]
os.chdir(os.path.join(HERE, "repo"))
from health_index.deploy import demo
assert os.path.realpath(demo.__file__).startswith(os.path.realpath(os.path.join(HERE, "repo")))
MODEL = os.path.join(os.environ["HEALTH_INDEX_MODELS_DIR"], "ccpp__v3.joblib")
depth = [0]; outside = []; inside = []
def wrap_allowed(f):
    def g(*a, **k):
        depth[0] += 1
        try: return f(*a, **k)
        finally: depth[0] -= 1
    return g
real_open, real_connect = builtins.open, sqlite3.connect
real_rt, real_rb, real_po = pathlib.Path.read_text, pathlib.Path.read_bytes, pathlib.Path.open
def rec(kind, target):
    (inside if depth[0] else outside).append((kind, str(target)))
def r_open(file, *a, **k): rec("open", file); return real_open(file, *a, **k)
def r_connect(db, *a, **k): rec("sqlite", db); return real_connect(db, *a, **k)
demo.load = wrap_allowed(demo.load); demo.registry.build = wrap_allowed(demo.registry.build)
builtins.open = io.open = r_open; sqlite3.connect = r_connect
pathlib.Path.read_text = lambda self, *a, **k: (rec("read_text", self), real_rt(self, *a, **k))[1]
pathlib.Path.read_bytes = lambda self, *a, **k: (rec("read_bytes", self), real_rb(self, *a, **k))[1]
try:
    tl = demo.score_timeline(MODEL, "ccpp", stop_gap_minutes=240)
    b = demo.load(MODEL); ds, _ = demo.registry.build("ccpp")
    s = demo._current_window(b, ds.frame, b.window, 240)
    d = demo.incident_detail(MODEL, "ccpp", 0, b.window)
finally:
    builtins.open = io.open = real_open; sqlite3.connect = real_connect
    pathlib.Path.read_text, pathlib.Path.read_bytes = real_rt, real_rb
print("windows:", len(tl["all_points"]), "lamp status:", s.status, "detail top:", d["top_cause"])
print("inside allowed leaves:", sorted(set(inside))[:10], "count", len(inside))
print("OUTSIDE:", sorted(set(outside)) or "none")
