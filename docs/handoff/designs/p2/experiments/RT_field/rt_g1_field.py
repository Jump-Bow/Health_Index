"""紅隊（現場落地）實驗：設計 A 的 C8 G1（g1_proto.G1Calibrated）
(1) 短歷史（批次常見 m=20、30）沒有偏移時的誤報；(2) 偏移消失後 CUSUM 要多久才退出告警（關案後紅框／重複通知風險）。
只用 numpy/scipy 與設計 A 的原型；不 import repo 的 frontend；HEALTH_INDEX_* 指到本暫存目錄並 assert。"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert "p2design" in os.environ[k] and "RT_field" in os.environ[k]
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "A"))
import numpy as np
from scipy import stats
import g1_proto as gp

def ar(rng, phi, n, burn=200):
    phi = np.atleast_1d(phi)
    e = rng.standard_normal(n + burn)
    x = np.zeros(n + burn)
    for t in range(len(phi), n + burn):
        x[t] = e[t] + np.dot(phi, x[t - len(phi):t][::-1])
    x = x[burn:]
    return x / np.sqrt(1.0 / (1 - phi[0] ** 2)) if len(phi) == 1 else x / x.std()

def mk():
    return gp.G1Calibrated(alpha=0.095, H=200, ns=True, aic=True, conservative=True, z_se=1.0)

cache = {}
def fitted(yg):
    g = mk(); g.cache = cache; return g.fit(yg)

def alarm_series(g, yo):
    """逐筆：CUSUM 層是否在告警（C+ 或 C− > h）。KS 層另計；這裡只看 CUSUM 的持續性。"""
    zs = g._z(yo)
    cp = cn = 0.0; out = []
    for z in zs:
        cp = max(0.0, cp + z - g.k); cn = max(0.0, cn - z - g.k)
        out.append(cp > g.h or cn > g.h)
    return np.array(out)

res = {"short_history_fa": {}, "persistence_after_fix": {}}
# (1) 短歷史誤報：線上 H=200（設計 A 的口徑）與 H=30（批次一年約幾十批）
for m in (20, 30):
    for phi in (0.0, 0.3, 0.6):
        for H in (200, 30):
            n_alarm = 0; S = 100
            for s in range(S):
                rng = np.random.default_rng(70000 + s)
                y = ar(rng, phi, m + H) + 10
                g = fitted(y[:m])
                n_alarm += g.first_alarm(y[m:]) is not None
            res["short_history_fa"][f"m{m}_phi{phi}_H{H}"] = n_alarm / S
            print("FA", m, phi, H, n_alarm / S, flush=True)
# (2) 偏移 +2σ 持續 L 筆後恢復，CUSUM 告警還會持續幾筆（m=200）
for phi in (0.0, 0.6):
    for L in (40, 100):
        tails = []
        for s in range(50):
            rng = np.random.default_rng(90000 + s)
            y = ar(rng, phi, 200 + 50 + L + 400) + 10
            y[250:250 + L] += 2.0
            g = fitted(y[:200])
            a = alarm_series(g, y[200:])
            post = a[50 + L:]
            # 恢復後仍在告警的筆數（直到第一次不告警）
            tail = int(np.argmax(~post)) if (~post).any() else len(post)
            tails.append(tail)
        res["persistence_after_fix"][f"phi{phi}_L{L}"] = {"median": float(np.median(tails)), "p90": float(np.percentile(tails, 90)), "max": int(max(tails))}
        print("TAIL", phi, L, res["persistence_after_fix"][f"phi{phi}_L{L}"], flush=True)
json.dump(res, open(os.path.join(HERE, "rt_g1_field.json"), "w"), indent=1)
