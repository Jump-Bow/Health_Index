import os, sys
SP = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(SP, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(SP, "models")
REPO = os.path.join(SP, "repo"); sys.path[:0] = [os.path.join(REPO, "src"), REPO]
import numpy as np, health_index
assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(REPO))
from health_index.deploy import acceptance as A, policy
snap = policy.snapshot(None)
for g in ((600, 900), (0, 300)):
    rep = A.acceptance_from_dataset("synthetic", window=60, policy=snap, golden=g)
    o = rep.groups["outside"]
    print(g, rep.fit_plan["mode"], rep.primary_group, o["row_runs"], o["evaluated_runs"], o["windows"], o["eligible"], o["events"], o["time_span"])
