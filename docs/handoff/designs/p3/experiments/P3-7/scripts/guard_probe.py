"""隱含輸入守門原型：快取的函式與其下游模組不得讀判斷規則、環境變數、時鐘（AST，忽略註解與字串）。"""
import ast, os, sys
REPO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "repo")
SRC = os.path.join(REPO, "src", "health_index")
FUNCS = {"deploy/demo.py": {"score_timeline", "_score_current", "_current_window", "_reentry_watch_safe", "_timeline_scope",
                            "_timeline_segments", "model_grades_of", "window_detail", "incident_detail"}}
MODULES = ["deploy/reentry.py", "deploy/runner.py", "deploy/sources.py", "health.py", "y_health.py", "deploy/alarms.py",
           "deploy/episodes.py"] + ["detectors/" + f for f in os.listdir(os.path.join(SRC, "detectors")) if f.endswith(".py")]
BAD_NAMES = {"policy", "_policy", "known_events", "g1_resets", "storage", "monitor", "_monitor", "AssetStore", "IncidentStore", "ReplayWorkspace", "SourceCatalog"}
BAD_ATTRS = {("os", "environ"), ("datetime", "now"), ("datetime", "utcnow"), ("date", "today"), ("time", "time"),
             ("time", "monotonic"), ("time", "perf_counter"), ("os", "getenv")}
def scan(node, where):
    hits = []
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and n.id in BAD_NAMES:
            hits.append(f"{where}:{n.lineno} {n.id}")
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and (n.value.id, n.attr) in BAD_ATTRS:
            hits.append(f"{where}:{n.lineno} {n.value.id}.{n.attr}")
        if isinstance(n, ast.Attribute) and n.attr in ("now", "utcnow", "today") and isinstance(n.value, ast.Attribute):
            hits.append(f"{where}:{n.lineno} ...{n.value.attr}.{n.attr}")
    return hits
hits = []
for rel, names in FUNCS.items():
    tree = ast.parse(open(os.path.join(SRC, rel), encoding="utf-8").read())
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in names:
            hits += scan(fn, f"{rel}::{fn.name}")
for rel in MODULES:
    hits += scan(ast.parse(open(os.path.join(SRC, rel), encoding="utf-8").read()), rel)
print("hits:", hits or "none")
