"""紅隊：A 設計預測力閘（連續 5 塊 CV R² ≥ 0.5、最少 20 筆）在 n=20/30/50 的誤判率。
產生器：p=10 的 X（AR(1) φ=0.8 時序相關）、Y = X·w + 雜訊，真實 R² ∈ {0.0, 0.3, 0.7, 0.9}。每格 40 種子。"""
import os, sys, json
R = os.path.dirname(os.path.abspath(__file__)); SCR = os.path.dirname(os.path.dirname(R))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(R, "data"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(R, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.path.abspath(os.environ[k]).lower().startswith(SCR.lower())
sys.path[:0] = [r"D:\奇美\PIMS資料分析\src"]
import warnings; warnings.filterwarnings("ignore")
import numpy as np
from health_index.config import DEFAULT
from health_index.detectors.soft_sensor import make_soft_sensor
def cv(X, y, K=5):
    n = len(y); pred = np.full(n, np.nan)
    for f in np.array_split(np.arange(n), K):
        tr = np.setdiff1d(np.arange(n), f)
        ss = make_soft_sensor(DEFAULT, n_samples=len(tr), n_features=X.shape[1]).fit(X[tr], y[tr]); pred[f] = ss.predict(X[f])
    return 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()
out = {}
for r2 in (0.0, 0.3, 0.7, 0.9):
    for n in (20, 30, 50):
        vals = []
        for s in range(40):
            rng = np.random.default_rng(1000 + s); p = 10
            e = rng.normal(size=(n + 50, p)); X = np.zeros_like(e)
            for t in range(1, n + 50): X[t] = 0.8 * X[t - 1] + e[t]
            X = X[50:]; w = rng.normal(size=p); sig = X @ w
            noise = rng.normal(size=n) * (sig.std() * np.sqrt((1 - r2) / r2) if r2 > 0 else 1.0)
            y = (sig if r2 > 0 else 0) + noise
            vals.append(cv(X, y))
        v = np.array(vals); out[f"R2={r2},n={n}"] = {"usable_frac": float((v >= 0.5).mean()), "median": float(np.median(v)), "p10": float(np.quantile(v, .1)), "p90": float(np.quantile(v, .9))}
        print(r2, n, out[f"R2={r2},n={n}"], flush=True)
json.dump(out, open(os.path.join(R, "r3_skill_gate.json"), "w"), indent=1)
