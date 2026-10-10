"""exp12: mutation check for test T-D1 -- Q1 but with the old pinv feature-space leverage kept (SPE fixed, T2 unchanged).
Synthetic hetero fixture of exp8: normal 1000 (5 seeds x 200), covert mirror 500 (exp11)."""
import os, sys, io, json, contextlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import exp8_spe_xspace as e8
from health_index.batch_avm.mapping import score_batches
cols = [f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(44)]
def q1_pinv(m, lim, Xg, Xt):
    _c, d = e8.e4.packages(m, Xg, Xt)
    B = score_batches(m, Xt)["batches"]
    t2i = np.array([x["t2_insample_over"] for x in d]); yr = np.array([x["yr_out"] for x in d])
    levp = np.array([bool(b["g3_ad_reason"] and "leverage" in b["g3_ad_reason"]) for b in B])
    sp = e8.spe_x(m, Xt) > lim["loo"]
    return int((t2i | sp | levp | yr).sum())
n_norm = n_cov = 0
for seed in range(5):
    Xg, yg = e8.gen(20, seed)
    m, lim = e8.spe_limits(Xg, yg, cols)
    n_norm += q1_pinv(m, lim, Xg, e8.gen(200, 100 + seed)[0])
    Xt, _ = e8.gen(100, 300 + seed); mu = Xg.mean(0); Xc = Xt.copy(); Xc[:, :4] = 2 * mu[:4] - Xt[:, :4]
    n_cov += q1_pinv(m, lim, Xg, Xc)
res = {"Q1_with_pinv_leverage_normal_1000": n_norm, "Q1_with_pinv_leverage_covert_500": n_cov}
json.dump(res, open(os.path.join(HERE, "exp12_mutation.json"), "w"), indent=1)
print("EXP12", res)
