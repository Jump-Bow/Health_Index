import _env, time, numpy as np
from g1_variants import G1V
rng = np.random.default_rng(0)
for v in ("C8", "C8P", "C8A"):
    t = time.time()
    g = G1V(v).fit(10 + rng.normal(size=200))
    print(v, np.round(g.phi, 3), round(g.theta, 3), round(g.h, 2), round(g.d, 3), round(time.time() - t, 2))
