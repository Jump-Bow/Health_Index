import os, sys
S = sys.argv[1]
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(S) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(S)
sys.path[:0] = [S + "/copy/src", S + "/copy"]
os.chdir(S + "/copy")
import frontend.demo_app as ui, json
assert ui.__file__.replace("\\","/").startswith(S), ui.__file__
k, v = next(iter(ui.app.callback_map.items()))
print(list(v.keys()))
writers = {}; wp_inputs = []
for key, cb in ui.app.callback_map.items():
    fn = cb.get("callback")
    fname = getattr(getattr(fn, "__wrapped__", fn), "__name__", None)
    if fname is None:
        fname = str(cb.get("raw_fn") or cb.get("function") or key)[:60]
    outs = key.strip(".").split("...")
    for o in outs:
        base = o.split("@")[0]
        if base.startswith(("auto-runs.", "wiz-proc.", "wiz-name.", "wiz-settled", "golden-spec.")):
            writers.setdefault(base, []).append(fname)
    if any(i.get("id") == "wiz-proc" for i in cb["inputs"]):
        wp_inputs.append(fname)
print("writers:", json.dumps(writers, ensure_ascii=False))
print("wiz-proc inputs:", len(wp_inputs), sorted(wp_inputs))
