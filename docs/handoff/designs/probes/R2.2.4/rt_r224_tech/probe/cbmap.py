import os, sys
S = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = S + "/run/data"
os.environ["HEALTH_INDEX_MODELS_DIR"] = S + "/run/models"
assert all(not os.path.abspath(os.environ[k]).startswith("D:\\") for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"))
sys.path[:0] = [S + "/copy/src", S + "/copy"]
os.chdir(S + "/copy")
import dash, health_index
assert "rt_r224_tech" in health_index.__file__.replace("\\", "/")
from frontend import demo_app as ui
assert "rt_r224_tech" in ui.__file__.replace("\\", "/")
print("dash", dash.__version__)
def users(prop):
    out = []
    for c in ui.app.callback_map.values():
        if any(f"{i['id']}.{i['property']}" == prop for i in c.get("inputs", []) if isinstance(i.get("id"), str)):
            out.append(c["callback"].__name__)
    return sorted(out)
for p in ("wiz-proc.data", "dataset.value", "golden-spec.data", "wiz-name.value", "wiz-created.data", "wizard-pending.data"):
    print(p, len(users(p)), users(p))
writers = sorted(c["callback"].__name__ for k, c in ui.app.callback_map.items() if "wiz-name.value" in k or "auto-runs.data" in k or "golden-spec.data" in k)
print("writers of wiz-name/auto-runs/golden-spec:", writers)
