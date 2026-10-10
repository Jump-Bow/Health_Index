"""exp9: same as exp8 for IndPenSim but golden = 1-20 without batch 7 (golden batch 7 has pH mean ~48 sd away from the
other 19 golden batches in leave-one-out -- what a 'golden outlier' warning would let the user act on)."""
import os, sys, io, json, contextlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import exp8_spe_xspace as e8
e4 = e8.e4
g = np.array([i for i in range(20) if i != 6])
m, lim = e8.spe_limits(e4.XS[g], e4.Y[g], e4.cols)
res = {"limits": lim}
for name, a, b in (("normal_21_30", 21, 30), ("operator_31_60", 31, 60), ("apc_61_90", 61, 90), ("fault_91_100", 91, 100)):
    res[name] = e8.flags(m, lim, e4.XS[g], e4.XS[a - 1:b])
json.dump(res, open(os.path.join(HERE, "exp9_golden7.json"), "w"), indent=1)
print("EXP9", json.dumps(res, indent=1))
