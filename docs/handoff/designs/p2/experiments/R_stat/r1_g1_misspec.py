"""紅隊（統計）：A 設計 C8 在模型誤設（AR(1)+量測雜訊＝ARMA(1,1)、φ=0.95）與長期（2000 筆）下的誤報。"""
import os, sys, json, math
R = os.path.dirname(os.path.abspath(__file__))
SCR = os.path.dirname(os.path.dirname(R))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(R, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(R, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.path.abspath(os.environ[k]).lower().startswith(SCR.lower())
sys.path[:0] = [r"D:\奇美\PIMS資料分析\src", os.path.join(os.path.dirname(R), "A")]
import numpy as np
from g1_proto import G1Calibrated
KW = {"ns": True, "aic": True, "conservative": True, "z_se": 1.0}
NS = int(sys.argv[1]) if len(sys.argv) > 1 else 100
def ar1(rng, n, phi, burn=300):
    e = rng.normal(size=n + burn) * math.sqrt(1 - phi ** 2); x = np.zeros_like(e)
    for i in range(1, len(e)): x[i] = phi * x[i - 1] + e[i]
    return x[burn:]
def gen(rng, n, kind):
    if kind == "arma_slow_plus_noise":  # 慢製程 AR(1) φ=0.95 + 同變異的化驗量測白雜訊（lag-1 ≈0.475）
        return (ar1(rng, n, 0.95) + rng.normal(size=n)) / math.sqrt(2)
    if kind == "ar1_095": return ar1(rng, n, 0.95)
    if kind == "ar1_06": return ar1(rng, n, 0.6)
    if kind == "iid": return rng.normal(size=n)
    raise ValueError
out = {}
for kind, m, H in (("arma_slow_plus_noise", 200, 200), ("ar1_095", 200, 200), ("iid", 200, 2000), ("ar1_06", 200, 2000), ("arma_slow_plus_noise", 200, 2000)):
    a = 1 - math.exp(-200 / 2000); cache = {}; fa = 0; fa_first200 = 0
    for s in range(NS):
        rng = np.random.default_rng(90_000 + s)
        yg = 10 + gen(rng, m, kind); yo = 10 + gen(rng, H, kind)  # 與 A 實驗同：線上段獨立
        f = G1Calibrated(alpha=a, cache=cache, **KW).fit(yg).first_alarm(yo)
        fa += f is not None; fa_first200 += (f is not None and f < 200)
    exp_long = 1 - math.exp(-H / 2000)
    out[f"{kind}_m{m}_H{H}"] = {"P_any_alarm": fa / NS, "P_alarm_in_first200": fa_first200 / NS, "claimed_if_every2000": round(exp_long, 3), "n": NS}
    print(kind, m, H, out[f"{kind}_m{m}_H{H}"], flush=True)
json.dump(out, open(os.path.join(R, "r1_g1_misspec.json"), "w"), indent=1)
