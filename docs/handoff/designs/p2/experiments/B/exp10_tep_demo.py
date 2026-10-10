"""exp10: the wizard's own TEP quick demo (batch_onboarding.run_demo: TEP fleet machine A, 20-min pseudo-batches,
golden = first product segment, test = later clean A segment; adapter truth drift_mask=0 on the test) under the
packages of exp4/exp8, plus timing of the leave-one-out step (Rule 6)."""
import os, sys, io, json, time, contextlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
import warnings; warnings.simplefilter("ignore")
import numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import exp8_spe_xspace as e8
from frontend import batch_wizard as bw, batch_onboarding as bo
mt, st = bo.run_demo()
m, feat, gx, gy = bw._MODELS[mt]
xt = bw._SCORES[st]["_xstar"]
t0 = time.perf_counter()
m2, lim = e8.spe_limits(gx, gy, list(feat))
t_loo = time.perf_counter() - t0
res = dict(n_golden=int(len(gx)), p=int(gx.shape[1]), n_test=int(len(xt)), limits=lim, loo_seconds_incl_full_refits=round(t_loo, 2),
           flags=e8.flags(m2, lim, gx, xt))
# cost of the LOO step alone (only standardization + SVD per held-out batch), n=20/p=44 and a bigger case
def loo_svd(X, r):
    out = []
    for i in range(len(X)):
        k = np.arange(len(X)) != i
        mu, sd = X[k].mean(0), X[k].std(0) + 1e-9
        _, _, vt = np.linalg.svd((X[k] - mu) / sd, full_matrices=False)
        V = vt[:r].T
        xs = (X[i] - mu) / sd
        out.append(float(((xs - xs @ V @ V.T) ** 2).sum()))
    return out
for n, p in ((20, 44), (100, 200), (300, 400)):
    X = np.random.default_rng(0).normal(size=(n, p))
    t1 = time.perf_counter(); loo_svd(X, max(1, int(0.4 * n))); res[f"loo_svd_only_n{n}_p{p}_s"] = round(time.perf_counter() - t1, 3)
json.dump(res, open(os.path.join(HERE, "exp10_tep_demo.json"), "w"), indent=1)
print("EXP10", json.dumps(res, indent=1))
