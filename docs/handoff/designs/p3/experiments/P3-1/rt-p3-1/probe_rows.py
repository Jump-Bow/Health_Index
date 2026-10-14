# red-team probe: in half mode (no truth), bundle.training_rows covers only the fit half;
# the holdout half (also user-selected as normal, SPC/FPR reference) is not in training_rows.
import os, sys, dataclasses
rt = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(rt, "data_dir")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(rt, "models_dir")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.environ[k].lower().startswith(rt.lower()) and "奇美" not in os.environ[k], os.environ[k]
root = os.path.join(rt, "head")
os.chdir(root)
sys.path.insert(0, os.path.join(root, "src"))
import numpy as np
import health_index
assert health_index.__file__.lower().startswith(root.lower()), health_index.__file__
from health_index.adapters import registry
from health_index.deploy import acceptance, policy, activation
def notruth(**kw):
    ds, gt = registry.build("tep_tp", **kw)
    return ds, dataclasses.replace(gt, drift_mask=None)
registry.register("_rt_notruth", notruth, overwrite=True)
ds, gt = registry.build("tep_tp", seed=0)
golden = np.asarray(gt.golden_mask, dtype=bool)
pol = policy.snapshot(None, line=None)
rep, b = acceptance.acceptance_from_dataset("_rt_notruth", seed=0, window=60, golden=golden, policy=pol,
                                            return_bundle=True, created_at="rt")
acc = rep.schema2_fields()
tr = b.training_rows
print("selected baseline rows", int(np.flatnonzero(golden)[0]), int(np.flatnonzero(golden)[-1]) + 1)
print("training_rows", tr[0], tr[-1] + 1, len(tr))
print("inside row_runs (holdout / SPC ref)", acc["groups"]["inside"]["row_runs"])
print("normal single on primary", acc["groups"][acc["primary_group"]].get("single"), acc["groups"][acc["primary_group"]].get("scored"),
      "persistent", acc["groups"][acc["primary_group"]].get("persistent"), acc["groups"][acc["primary_group"]].get("eligible"))
print("truth_none", activation.truth_none(acc))
