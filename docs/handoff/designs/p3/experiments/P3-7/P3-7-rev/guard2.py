"""T-CC8 修訂版原型：從被快取的函式出發，沿呼叫追到本套件內的函式（依模組 globals 解析名稱，不比對字串），
加上數學模組整檔；禁止「解析後」指到外部狀態模組／類別、開檔、讀環境變數、讀時鐘。registry.build、bundle.load 是允許的葉子
（兩者的結果以內容摘要入鍵）。只讀 HEAD 的 git archive 複本，不碰 repo。"""
import ast, builtins, inspect, io, json, os, sys, textwrap, types, datetime, time, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "run", "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "run", "models")
os.makedirs(os.environ["HEALTH_INDEX_DATA_DIR"], exist_ok=True)
os.makedirs(os.environ["HEALTH_INDEX_MODELS_DIR"], exist_ok=True)
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"] and "scratchpad" in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path.insert(0, os.path.join(HERE, "repo", "src"))
sys.path.insert(0, os.path.join(HERE, "repo"))

from health_index.deploy import demo  # noqa: E402
import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(os.path.join(HERE, "repo")), health_index.__file__

BAD_MODULES = {f"health_index.deploy.{m}" for m in
               ("policy", "storage", "monitor", "ingest", "known_events", "g1_resets", "events", "assets",
                "replay_workspace", "filelock")}
BAD_CLASSES = {"IncidentStore", "AssetStore", "ReplayWorkspace", "SourceCatalog"}
import pandas as pd, numpy as np, pickle
try:
    import joblib; _jl=[(joblib.load,"joblib.load")]
except ImportError:
    _jl=[]
EXTRA=[(getattr(pd,n),"pd."+n) for n in dir(pd) if n.startswith("read_")]+[(np.load,"np.load"),(np.loadtxt,"np.loadtxt"),(pickle.load,"pickle.load"),(pickle.loads,"pickle.loads")]+_jl
BAD_OBJS = {id(o): n for o, n in [(builtins.open, "open"), (io.open, "io.open"), (json.load, "json.load"),
                                   (os.getenv, "os.getenv"), (time.time, "time.time"), (time.monotonic, "time.monotonic"),
                                   (time.perf_counter, "time.perf_counter"), (sqlite3.connect, "sqlite3.connect")] + EXTRA}
BAD_ATTR_TEXT = {"read_text", "read_bytes", "environ", "now", "utcnow", "today"}
ALLOWED_LEAVES = {id(demo.registry.build), id(demo.load)}


def resolve(node, g):
    if isinstance(node, ast.Name):
        return g.get(node.id, getattr(builtins, node.id, None))
    if isinstance(node, ast.Attribute):
        base = resolve(node.value, g)
        if base is not None and isinstance(base, (types.ModuleType, type)):
            return getattr(base, node.attr, None)
    return None


def own(obj):
    return getattr(obj, "__module__", "") and str(getattr(obj, "__module__", "")).startswith("health_index")


def scan_fn(fn, where, queue, hits):
    try:
        src = textwrap.dedent(inspect.getsource(fn))
    except (OSError, TypeError):
        return
    g = fn.__globals__
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in n.names]
            mod = getattr(n, "module", None) or ""
            for nm in names + [mod]:
                if any(nm.endswith(b.rsplit(".", 1)[1]) for b in BAD_MODULES):
                    hits.append(f"{where}: import {mod} {names}")
        if isinstance(n, ast.Attribute) and n.attr in BAD_ATTR_TEXT:
            hits.append(f"{where}:+{n.lineno} .{n.attr}")
        if isinstance(n, (ast.Name, ast.Attribute)):
            obj = resolve(n, g)
            if obj is None:
                continue
            if isinstance(obj, types.ModuleType) and obj.__name__ in BAD_MODULES:
                hits.append(f"{where}:+{n.lineno} module {obj.__name__}")
            elif isinstance(obj, type) and obj.__name__ in BAD_CLASSES:
                hits.append(f"{where}:+{n.lineno} class {obj.__name__}")
            elif id(obj) in BAD_OBJS:
                hits.append(f"{where}:+{n.lineno} {BAD_OBJS[id(obj)]}")
            elif id(obj) in ALLOWED_LEAVES:
                continue
            elif isinstance(obj, types.FunctionType) and own(obj):
                queue.append(obj)
            elif isinstance(obj, type) and own(obj):
                for v in vars(obj).values():
                    f = v.__func__ if isinstance(v, (staticmethod, classmethod)) else v
                    if isinstance(f, types.FunctionType):
                        queue.append(f)


roots = [demo._current_window, demo.score_timeline, demo.window_detail, demo.incident_detail]
seen, hits, queue = set(), [], list(roots)
REACHED = []
while queue:
    f = queue.pop()
    if id(f) in seen or id(f) in ALLOWED_LEAVES:
        continue
    seen.add(id(f)); REACHED.append(f)
    scan_fn(f, f"{f.__module__}.{f.__qualname__}", queue, hits)

# 數學模組整檔（實例方法呼叫如 bundle.health.confidence 靜態追不到）
import health_index.health as H, health_index.y_health as YH  # noqa: E402
import pkgutil, importlib, health_index.detectors as D  # noqa: E402
mods = [H, YH] + [importlib.import_module(f"health_index.detectors.{m.name}") for m in pkgutil.iter_modules(D.__path__)]
for m in mods:
    for name, obj in vars(m).items():
        if isinstance(obj, types.FunctionType) and obj.__module__ == m.__name__:
            queue.append(obj)
        elif isinstance(obj, type) and obj.__module__ == m.__name__:
            for v in vars(obj).values():
                f = v.__func__ if isinstance(v, (staticmethod, classmethod)) else v
                if isinstance(f, types.FunctionType):
                    queue.append(f)
while queue:
    f = queue.pop()
    if id(f) in seen or id(f) in ALLOWED_LEAVES:
        continue
    seen.add(id(f)); REACHED.append(f)
    scan_fn(f, f"{f.__module__}.{f.__qualname__}", queue, hits)

reached = sorted({f"{m}" for m in []})
print("functions scanned:", len(seen))
from collections import Counter
print(Counter(f.__module__ for f in REACHED))
mods_reached = {}
for q in list(seen):
    pass
print("hits:", json.dumps(sorted(set(hits)), ensure_ascii=False, indent=1) if hits else "none")
