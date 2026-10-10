"""exp7: synthetic fixture for the proposed unit tests (must be red on HEAD, green after the fix).

Latent-factor X* (wide, small n like IndPenSim: n_golden=20, p=44), y linear in the latents.
Exchangeable normal test batches -> flag rate (current vs P1). Shifted batches -> must still be flagged.
Also: SPE degenerate check (k == dim of MSPC input) -> spe_over on normal batches is pure float noise.
"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
import warnings; warnings.simplefilter("ignore")
import numpy as np
sys.path.insert(0, HERE)
from health_index.batch_avm.mapping import fit_batch_model, score_batches
import exp4_candidates as e4  # noqa (runs exp4 once; reuse packages())


def gen(n, p=44, seed=0, L=None, w=None, shift=0.0):
    rng = np.random.default_rng(seed)
    if L is None:
        L = np.random.default_rng(99).normal(size=(4, p))
        w = np.random.default_rng(98).normal(size=4)
    Z = rng.normal(size=(n, 4))
    X = Z @ L + 0.3 * rng.normal(size=(n, p))
    X[:, :4] += shift
    y = Z @ w + 0.2 * rng.normal(size=n)
    return X, y


out = {}
for seed in range(5):
    Xg, yg = gen(20, seed=seed)
    m = fit_batch_model(Xg, yg, columns=[f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(44)])
    Xt, _ = gen(200, seed=100 + seed)
    Xf, _ = gen(20, seed=200 + seed, shift=4.0)
    cn, dn = e4.packages(m, Xg, Xt)
    cf, df = e4.packages(m, Xg, Xf)
    B = score_batches(m, Xt)["batches"]
    out[seed] = dict(reduced=cn["meta"]["reduced"], k=cn["meta"]["k"], Zdim=cn["meta"]["Zdim"],
                     normal_200={k: cn[k] for k in ("P0", "P1", "P2")},
                     normal_g3_current=int(sum(bool(b["g3_ad_alarm"]) for b in B)),
                     normal_spe_over_current=int(sum(b["spe_over"] for b in B)),
                     shifted_20={k: cf[k] for k in ("P0", "P1", "P2")})
json.dump(out, open(os.path.join(HERE, "exp7_synthetic.json"), "w"), indent=1)
print("EXP7", json.dumps(out, indent=1))
