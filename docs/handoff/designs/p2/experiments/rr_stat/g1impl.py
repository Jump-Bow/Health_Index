"""紅隊（統計）獨立重寫的 G1 校準實作——依 design_final §3.3 文字規格，不 import 設計者的 g1_proto/g1_variants。

C8  : 常態分數；AR(1..3) AIC；沿 cov·1 方向推 1 SE（不平穩依序 0.75/0.5/0.25/0）；模擬 R 組（歷史 m、線上 H 各自平穩、獨立）；
      雙邊 CUSUM k=0.5、KS 滑窗 w=5 連續 2 窗；兩層各取 1−α/2 分位。
C8A : 另配 ARMA(1,1)（CSS，bounds ±0.98，三個起點，殘差自第 4 筆），AIC=n log s2 + 4 < 最佳 AR AIC 時採用；φ 推 1 SE（上限 0.98），θ 照配適。
tie : 'left'＝設計原文 #{g<v}；'mid'＝#{g<v}+0.5·#{g=v}（紅隊提議的平手修正）。
"""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import optimize, stats

K = 0.5
W = 5


def ns(gs, v, tie="left"):
    """gs 已排序歷史 (m,)；v 任意 → 常態分數。"""
    m = len(gs)
    lo = np.searchsorted(gs, v, "left")
    if tie == "mid":
        hi = np.searchsorted(gs, v, "right")
        c = lo + 0.5 * (hi - lo)
    else:
        c = lo
    return stats.norm.ppf((c + 0.5) / (m + 1))


def ar_fit(u, P=3):
    u = u - u.mean()
    n = len(u)
    Y = u[P:]
    best = None
    for p in range(1, P + 1):
        X = np.column_stack([u[P - i:n - i] for i in range(1, p + 1)])
        b, *_ = np.linalg.lstsq(X, Y, rcond=None)
        r = Y - X @ b
        s2 = float(r @ r / len(Y))
        aic = len(Y) * np.log(max(s2, 1e-300)) + 2 * p
        if best is None or aic < best[0]:
            best = (aic, b, s2 * np.linalg.pinv(X.T @ X))
    return best


def _stat(phi):
    p = len(phi)
    C = np.zeros((p, p))
    C[0] = phi
    if p > 1:
        C[1:, :-1] = np.eye(p - 1)
    return np.max(np.abs(np.linalg.eigvals(C))) < 0.98


def push(phi, cov):
    one = np.ones(len(phi))
    v = cov @ one
    st = v / np.sqrt(max(one @ v, 1e-12))
    for t in (1.0, 0.75, 0.5, 0.25, 0.0):
        if _stat(phi + t * st):
            return phi + t * st
    return phi


def arma_fit(u, skip=3):
    u = u - u.mean()
    n = len(u)

    def res(x):
        f, th = x
        e = np.zeros(n)
        for t in range(1, n):
            e[t] = u[t] - f * u[t - 1] - th * e[t - 1]
        return e[skip:]

    best = None
    for x0 in ((0.5, 0.0), (0.9, -0.5), (0.2, 0.2)):
        r = optimize.least_squares(res, x0, bounds=([-0.98, -0.98], [0.98, 0.98]))
        if best is None or r.cost < best.cost:
            best = r
    e = res(best.x)
    s2 = float(e @ e / len(e))
    cov = s2 * np.linalg.pinv(best.jac.T @ best.jac)
    return best.x[0], best.x[1], cov, len(e) * np.log(max(s2, 1e-300)) + 4


def sim(rng, phi, th, R, n, burn=300):
    p = len(phi)
    e = rng.normal(size=(R, n + burn))
    x = np.zeros_like(e)
    for t in range(n + burn):
        a = e[:, t].copy()
        if th and t:
            a += th * e[:, t - 1]
        for i in range(1, p + 1):
            if t - i >= 0:
                a += phi[i - 1] * x[:, t - i]
        x[:, t] = a
    return x[:, burn:]


def cusum_max(z):
    cp = np.zeros(z.shape[0]); cn = cp.copy(); mx = cp.copy()
    for t in range(z.shape[1]):
        cp = np.maximum(0, cp + z[:, t] - K)
        cn = np.maximum(0, cn - z[:, t] - K)
        mx = np.maximum(mx, np.maximum(cp, cn))
    return mx


def ks_series(Gfrac):
    """Gfrac (R,H)：每個線上點的 #{g<v}/m → (R,H-W+1) 滑窗 KS D。"""
    win = np.sort(sliding_window_view(Gfrac, W, axis=1), axis=-1)  # (R, H-W+1, W)
    i = np.arange(W + 1) / W
    R, T, _ = win.shape
    G0 = np.concatenate([np.zeros((R, T, 1)), win], axis=-1)
    G1 = np.concatenate([win, np.ones((R, T, 1))], axis=-1)
    return np.maximum(np.abs(i - G0), np.abs(i - G1)).max(axis=-1)


_SC: dict = {}


def calibrate(phi, th, m, H, alpha, R=1000, seed=20261010):
    key = (tuple(np.round(phi, 3)), round(th, 3), m, H, alpha, R)
    if key in _SC:
        return _SC[key]
    rng = np.random.default_rng(seed)
    s = float(sim(np.random.default_rng(seed + 1), phi, th, 200, 2000).std())
    g = np.sort(sim(rng, phi, th, R, m) / s, axis=1)
    y = sim(rng, phi, th, R, H) / s
    cnt = np.empty_like(y)
    for r in range(R):
        cnt[r] = np.searchsorted(g[r], y[r], "left")
    z = stats.norm.ppf((cnt + 0.5) / (m + 1))
    S = cusum_max(z)
    D = ks_series(cnt / m)
    M = np.max(np.fmin(D[:, 1:], D[:, :-1]), axis=1)
    out = (float(np.quantile(S, 1 - alpha / 2)), float(np.quantile(M, 1 - alpha / 2)))
    _SC[key] = out
    return out


class G1:
    def __init__(self, variant="C8A", alpha=0.10, H=200, tie="left", R=1000):
        self.variant, self.alpha, self.H, self.tie, self.R = variant, alpha, H, tie, R

    def fit(self, yg):
        yg = np.asarray(yg, float)
        yg = yg[np.isfinite(yg)]
        self.gs = np.sort(yg)
        m = len(yg)
        u = ns(self.gs, yg, self.tie)
        aic, phi, cov = ar_fit(u)
        phi = push(phi, cov)
        th = 0.0
        self.dep = "ar"
        if self.variant == "C8A":
            f, t_, c2, aa = arma_fit(u)
            if aa < aic:
                phi = np.array([min(0.98, f + np.sqrt(max(c2[0, 0], 1e-12)))])
                th = float(t_)
                self.dep = "arma"
        self.phi, self.th = phi, th
        self.h, self.d = calibrate(phi, th, min(m, 2000), self.H, self.alpha, self.R)
        return self

    def run(self, yo, reset_at=()):
        """回傳每點 g1_alarm 布林陣列（只對有限值）。"""
        yo = np.asarray(yo, float)
        m = len(self.gs)
        z = ns(self.gs, yo, self.tie)
        if self.tie == "mid":
            G = (np.searchsorted(self.gs, yo, "left") + np.searchsorted(self.gs, yo, "right")) / 2 / m
        else:
            G = np.searchsorted(self.gs, yo, "left") / m
        rs = set(reset_at)
        cp = cn = 0.0
        win: list = []
        prevD = None
        out = np.zeros(len(yo), bool)
        i = np.arange(W + 1) / W
        for t in range(len(yo)):
            if t in rs:
                cp = cn = 0.0; win = []; prevD = None
            cp = max(0.0, cp + z[t] - K)
            cn = max(0.0, cn - z[t] - K)
            a = cp > self.h or cn > self.h
            win.append(G[t])
            if len(win) > W:
                win.pop(0)
            if len(win) == W:
                s = np.sort(win)
                D = max(np.max(np.abs(i - np.r_[0, s])), np.max(np.abs(i - np.r_[s, 1])))
                if prevD is not None and min(D, prevD) > self.d:
                    a = True
                prevD = D
            out[t] = a
        return out

    def first_alarm(self, yo):
        a = self.run(yo)
        idx = np.flatnonzero(a)
        return int(idx[0]) if len(idx) else None
