"""G1 校準變體（實驗用，不是 production code）。

C8  ＝AR(1..3) AIC + 往持續性方向推 1 個標準誤（設計 A 採用；與 A\\g1_proto.G1Calibrated(ns,aic,conservative,z_se=1) 同）
C8P ＝AR 最高階數 min(10, m//10)（至少 1），其餘同 C8
C8A ＝候選 AR(1..3) 加 ARMA(1,1)（條件平方和配適），AIC 選；選到 ARMA 時 φ 推 1 個標準誤、θ 照配適值
其餘（常態分數、雙邊 CUSUM、KS 連續 2 窗、兩層各 α/2）與 g1_proto 相同。ns=False 改用 (y−median)/MADσ。
"""
import numpy as np
from scipy import optimize

import g1_proto as gp


def arma11_css(u, skip=3):
    u = np.asarray(u, float) - float(np.mean(u))
    n = len(u)

    def resid(prm):
        f, th = prm
        e = np.zeros(n)
        for t in range(1, n):
            e[t] = u[t] - f * u[t - 1] - th * e[t - 1]
        return e[skip:]

    best = None
    for x0 in ((0.5, 0.0), (0.9, -0.5), (0.2, 0.2)):
        r = optimize.least_squares(resid, x0, bounds=([-0.98, -0.98], [0.98, 0.98]))
        if best is None or r.cost < best.cost:
            best = r
    res = resid(best.x)
    s2 = float(np.mean(res ** 2))
    J = best.jac
    cov = s2 * np.linalg.pinv(J.T @ J)
    aic = len(res) * np.log(max(s2, 1e-300)) + 2 * 2
    return float(best.x[0]), float(best.x[1]), cov, aic


def ar_aic(u, max_order):
    u = np.asarray(u, float) - float(np.mean(u))
    n = len(u)
    best = None
    for p in range(1, max_order + 1):
        Y = u[max_order:]
        Xd = np.column_stack([u[max_order - i:n - i] for i in range(1, p + 1)])
        phi, *_ = np.linalg.lstsq(Xd, Y, rcond=None)
        r = Y - Xd @ phi
        s2 = float(np.mean(r ** 2))
        aic = len(Y) * np.log(max(s2, 1e-300)) + 2 * p
        if best is None or aic < best[0]:
            best = (aic, phi, s2 * np.linalg.pinv(Xd.T @ Xd))
    return best


def sim_arma(rng, phi, theta, R, n, burn=300):
    p = len(phi)
    e = rng.normal(size=(R, n + burn))
    x = np.zeros_like(e)
    for t in range(n + burn):
        acc = e[:, t].copy()
        if theta and t >= 1:
            acc += theta * e[:, t - 1]
        for i in range(1, p + 1):
            if t - i >= 0:
                acc += phi[i - 1] * x[:, t - i]
        x[:, t] = acc
    return x[:, burn:]


def calibrate(phi, theta, m, H, *, alpha, k=0.5, w=5, R=1000, seed=20261010, ns=True):
    rng = np.random.default_rng(seed)
    s = float(sim_arma(np.random.default_rng(seed + 1), phi, theta, 200, 2000).std()) if (len(phi) or theta) else 1.0
    g = sim_arma(rng, phi, theta, R, m) / s
    y = sim_arma(rng, phi, theta, R, H) / s
    if ns:
        S = gp.cusum_max(gp.ns_transform(np.sort(g, axis=1), y), k)
    else:
        med = np.median(g, axis=1, keepdims=True)
        mad = 1.4826 * np.median(np.abs(g - med), axis=1, keepdims=True) + 1e-12
        S = gp.cusum_max((y - med) / mad, k)
    D = gp.ks_D_series(np.sort(g, axis=1), y, w)
    M = np.nanmax(np.fmin(D[:, 1:], D[:, :-1]), axis=1)
    return float(np.quantile(S, 1 - alpha / 2)), float(np.quantile(M, 1 - alpha / 2))


class G1V(gp.G1Calibrated):
    def __init__(self, variant="C8", alpha=0.095, H=200, ns=True, cache=None):
        super().__init__(alpha=alpha, H=H, ns=ns, conservative=True, aic=True, z_se=1.0, cache=cache)
        self.variant = variant

    def fit(self, yg):
        yg = np.asarray(yg, float)
        yg = yg[np.isfinite(yg)]
        self.g = yg
        self.med = float(np.median(yg))
        self.mad = 1.4826 * float(np.median(np.abs(yg - self.med))) + 1e-12
        u = gp.normal_scores(yg)
        m = len(yg)
        theta = 0.0
        if self.variant == "C8P":
            P = max(1, min(10, m // 10))
            _, phi, cov = ar_aic(u, P)
            phi = gp.inflate(phi, cov, 1.0)
        else:
            aic_ar, phi, cov = ar_aic(u, 3)
            phi = gp.inflate(phi, cov, 1.0)
            if self.variant in ("C8A", "C8G"):
                f, th, c2, aic_arma = arma11_css(u)
                # C8G：ARMA 只在 AIC 至少好 2 且 φ+θ 不近抵銷（|φ+θ| ≥ 0.2）時採用，避免獨立資料選到 φ≈−θ 的退化解
                ok = (aic_arma < aic_ar) if self.variant == "C8A" else (aic_ar - aic_arma >= 2.0 and abs(f + th) >= 0.2)
                if ok:
                    se = float(np.sqrt(max(c2[0, 0], 1e-12)))
                    phi = np.array([min(0.98, f + se)])
                    theta = th
        self.phi, self.theta = phi, theta
        key = (self.variant, tuple(np.round(phi, 2)), round(theta, 2), m, self.H, round(self.alpha, 4), self.ns)
        if key not in self.cache:
            self.cache[key] = calibrate(phi, theta, m, self.H, alpha=self.alpha, ns=self.ns)
        self.h, self.d = self.cache[key]
        self.gs0 = np.sort(yg)
        self.gw = yg
        self.gmed, self.gmad = self.med, self.mad
        return self
