import os, sys
S = sys.argv[1]
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(S) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(S)
sys.path[:0] = [S + "/copy/src", S + "/copy"]
os.chdir(S + "/copy")
import frontend.demo_app as ui
assert ui.__file__.replace("\\","/").startswith(S), ui.__file__
targets = ("policy-refresh.data", "dataset.value", "feature-sel.value", "window.value", "wiz-name.value", "golden-mode.value",
           "golden-range.value", "golden-segs.value", "wstep.data", "wizard-pending.data", "wiz-created.data", "wiz-sg-value.value", "wiz-source.value")
w = {t: [] for t in targets}
for key, cb in ui.app.callback_map.items():
    fn = cb.get("callback"); fname = getattr(getattr(fn, "__wrapped__", fn), "__name__", "?")
    for o in key.strip(".").split("..."):
        base = o.split("@")[0]
        if base in w: w[base].append(fname)
for t, v in w.items(): print(t, v)
