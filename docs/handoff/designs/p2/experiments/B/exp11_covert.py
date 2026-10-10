"""exp11: DoD#2-style covert change for the unit-test fixture: in test batches, mirror 4 features around their golden
mean (x' = 2*mu - x): every feature keeps its marginal distribution (each value stays within the golden spread), but
its relation to the other features flips. Fixture as exp8 (hetero noise). Counts over 5 seeds x 100 batches."""
import os, sys, io, json, contextlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import exp8_spe_xspace as e8
cols = [f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(44)]
agg, uni = {}, 0
for seed in range(5):
    Xg, yg = e8.gen(20, seed)
    m, lim = e8.spe_limits(Xg, yg, cols)
    Xt, _ = e8.gen(100, 300 + seed)
    mu, sd = Xg.mean(0), Xg.std(0, ddof=1)
    Xc = Xt.copy(); Xc[:, :4] = 2 * mu[:4] - Xt[:, :4]
    uni += int((np.abs((Xc - mu) / sd) <= 3).all(axis=1).sum())
    for k, v in e8.flags(m, lim, Xg, Xc).items():
        agg[k] = agg.get(k, 0) + v
res = {"covert_mirror(500)": agg, "univariate_all_within_3sd": uni}
json.dump(res, open(os.path.join(HERE, "exp11_covert.json"), "w"), indent=1)
print("EXP11", json.dumps(res, indent=1))
