"""P2-1 原型：G1 誤報校準（實驗用，不是 production code；設計 design_A.md §P2-1 的參考實作）。

方法（以模擬校準門檻，取代「歷史 Y 自跑 CUSUM 最大值 ×1.5」的經驗下限與固定 KS α）：
1. fit：median/MADσ（同現行）；把歷史 Y 轉成常態分數 u（秩→Φ⁻¹），以 Ljung-Box 檢定自相關，顯著才用 AIC
   選 AR(p≤3) 配適 φ（同 batch_avm/whiten.py 的做法，只是用在 u 上）。
2. 在「配適出的 AR 模型」下模擬 R 組（歷史段 m 筆 + 線上段 H 筆，兩段獨立），每組重新估 median/MADσ，
   跑與正式程式相同的 CUSUM 與 KS（窗 w、連續 2 窗）：
   - CUSUM 層：每組取 max_t max(C+,C−) → h＝第 (1−α/2) 分位
   - KS 層：每組取 max_t min(D_t, D_{t−1}) → d＝第 (1−α/2) 分位（KS 只看名次，與邊際分布形狀無關）
   → 線上 H 筆內「任一層誤報」的機率 ≈ α（兩層各 α/2，聯集 ≤ α）。
3. score：與現行相同的 CUSUM/KS 流程，只是門檻換成 h、d（D > d 即顯著）。

確定性：模擬用固定種子（config.random_state 派生），同輸入同輸出（Rule 5；NFR-1 鎖種子）。
"""
from __future__ import annotations

import numpy as np
from scipy import stats

from health_index.batch_avm.whiten import fit_whitener  # 實驗沿用；正式設計在 y_history 內自帶等價小函式


def normal_scores(y):
    r = stats.rankdata(y)
    return stats.norm.ppf((r - 0.5) / len(y))


def fit_ar_aic(u, max_order=3, min_order=1):
    """不經 Ljung-Box 閘：AIC 在共同樣本上選 AR 階數（min_order..max_order），回傳 (φ, 係數共變異)。"""
    u = np.asarray(u, float) - float(np.mean(u))
    n = len(u)
    best = None
    for p in range(min_order, max_order + 1):
        Y = u[max_order:]
        Xd = np.column_stack([u[max_order - i:n - i] for i in range(1, p + 1)])
        phi, *_ = np.linalg.lstsq(Xd, Y, rcond=None)
        r = Y - Xd @ phi
        s2 = float(np.mean(r ** 2))
        aic = len(Y) * np.log(max(s2, 1e-300)) + 2 * p
        if best is None or aic < best[0]:
            cov = s2 * np.linalg.pinv(Xd.T @ Xd)
            best = (aic, phi, cov)
    return np.asarray(best[1], float), best[2]


def stationary(phi, lim=0.98):
    if len(phi) == 0:
        return True
    C = np.zeros((len(phi), len(phi)))
    C[0, :] = phi
    if len(phi) > 1:
        C[1:, :-1] = np.eye(len(phi) - 1)
    return float(np.max(np.abs(np.linalg.eigvals(C)))) < lim


def inflate(phi, cov, c):
    """沿「讓係數和（長期持續性）增加最多」的方向推 c 個標準誤；超出平穩範圍就往回縮。"""
    one = np.ones(len(phi))
    v = cov @ one
    se_sum = float(np.sqrt(max(one @ v, 1e-12)))
    step = c * v / se_sum
    for t in (1.0, 0.75, 0.5, 0.25, 0.0):
        cand = phi + t * step
        if stationary(cand):
            return cand
    return phi


def fit_ar(u, max_order=3, alpha=0.05):
    try:
        w = fit_whitener(u, max_order=max_order, alpha=alpha)
    except ValueError:
        return np.zeros(0)
    return np.asarray(w.phi, float) if w.applied else np.zeros(0)


def sim_ar(rng, phi, R, n, burn=200):
    p = len(phi)
    e = rng.normal(size=(R, n + burn))
    if p == 0:
        x = e
    else:
        x = np.zeros_like(e)
        for t in range(n + burn):
            acc = e[:, t].copy()
            for i in range(1, p + 1):
                if t - i >= 0:
                    acc += phi[i - 1] * x[:, t - i]
            x[:, t] = acc
    x = x[:, burn:]
    return x


def unit_scale(phi, rng):
    """AR(p) 的邊際標準差（長模擬估計，確定性）。"""
    if len(phi) == 0:
        return 1.0
    x = sim_ar(rng, phi, 200, 2000)
    return float(x.std())


def cusum_max(z, k):
    """z: (R, H) → 每組 max_t max(C+,C−)。"""
    R, H = z.shape
    cp = np.zeros(R)
    cn = np.zeros(R)
    mx = np.zeros(R)
    for t in range(H):
        cp = np.maximum(0.0, cp + z[:, t] - k)
        cn = np.maximum(0.0, cn - z[:, t] - k)
        mx = np.maximum(mx, np.maximum(cp, cn))
    return mx


def ks_D_series(g_sorted, y, w):
    """g_sorted: (R, m) 已排序歷史；y: (R, H) 線上 → (R, H) 每個時點的滑窗 KS D（前 w−1 點 NaN）。"""
    R, m = g_sorted.shape
    H = y.shape[1]
    D = np.full((R, H), np.nan)
    i = np.arange(w + 1)[None, :] / w  # 0..w / w
    for t in range(w - 1, H):
        win = np.sort(y[:, t - w + 1:t + 1], axis=1)  # (R, w)
        G = (g_sorted[:, None, :] < win[:, :, None]).sum(axis=2) / m  # (R, w)  F_g(win_i^-)
        G0 = np.concatenate([np.zeros((R, 1)), G], axis=1)   # G_0..G_w  (G_0=0)
        G1 = np.concatenate([G, np.ones((R, 1))], axis=1)    # G_1..G_{w+1} (G_{w+1}=1)
        D[:, t] = np.maximum(np.abs(i - G0), np.abs(i - G1)).max(axis=1)
    return D


def ns_transform(g_sorted, y):
    """常態分數轉換：z = Φ⁻¹((#歷史<y + 0.5)/(m+1))（只看名次；歷史範圍外飽和於 ±Φ⁻¹((m+0.5)/(m+1))）。
    g_sorted: (R, m)；y: (R, H)。"""
    R, m = g_sorted.shape
    out = np.empty_like(y)
    for a in range(0, y.shape[1], 25):
        b = min(y.shape[1], a + 25)
        cnt = (g_sorted[:, None, :] < y[:, a:b, None]).sum(axis=2)
        out[:, a:b] = stats.norm.ppf((cnt + 0.5) / (m + 1))
    return out


def calibrate(phi, m, H, *, alpha, k, w, R=1000, seed=20261010, ns=False):
    rng = np.random.default_rng(seed)
    s = unit_scale(phi, np.random.default_rng(seed + 1))
    g = sim_ar(rng, phi, R, m) / s
    y = sim_ar(rng, phi, R, H) / s
    if ns:
        S = cusum_max(ns_transform(np.sort(g, axis=1), y), k)
    else:
        med = np.median(g, axis=1, keepdims=True)
        mad = 1.4826 * np.median(np.abs(g - med), axis=1, keepdims=True) + 1e-12
        S = cusum_max((y - med) / mad, k)
    D = ks_D_series(np.sort(g, axis=1), y, w)
    Dp = np.fmin(D[:, 1:], D[:, :-1])  # 連續 2 窗都顯著 ⇔ min(D_t, D_{t−1}) > d
    M = np.nanmax(Dp, axis=1)
    h = float(np.quantile(S, 1 - alpha / 2))
    d = float(np.quantile(M, 1 - alpha / 2))
    return h, d


class G1Calibrated:
    def __init__(self, alpha=0.10, H=200, k=0.5, w=5, R=1000, prewhiten=False, cache=None, ns=False, conservative=False, ar1=False, z_se=1.0, aic=False):
        self.alpha, self.H, self.k, self.w, self.R, self.prewhiten, self.ns = alpha, H, k, w, R, prewhiten, ns
        self.conservative, self.ar1, self.z_se, self.aic = conservative, ar1, z_se, aic
        self.cache = cache if cache is not None else {}

    def fit(self, yg):
        yg = np.asarray(yg, float)
        yg = yg[np.isfinite(yg)]
        self.g = yg
        self.med = float(np.median(yg))
        self.mad = 1.4826 * float(np.median(np.abs(yg - self.med))) + 1e-12
        u = normal_scores(yg)
        if self.aic:  # AIC 選 AR(1..3)（不經閘）＋（可選）沿持續性方向推 z_se 個標準誤
            phi, cov = fit_ar_aic(u)
            self.phi = inflate(phi, cov, self.z_se) if self.conservative else phi
        elif self.ar1:  # 一律 AR(1)（不經 Ljung-Box 閘）：lag-1 自相關係數（Yule-Walker）
            uc = u - u.mean()
            self.phi = np.array([float(np.dot(uc[1:], uc[:-1]) / np.dot(uc, uc))])
        else:
            self.phi = fit_ar(u)
        if self.conservative and len(self.phi) == 1 and not self.aic:  # AR(1)：估計偏誤修正（≈(1+3φ)/m）＋ 1 個標準誤，保守
            f, m_ = float(self.phi[0]), len(yg)
            self.phi = np.array([float(np.clip(f + (1 + 3 * f) / m_ + self.z_se * np.sqrt(max(1e-9, 1 - f * f) / m_), 0.0, 0.98))])
        key = (tuple(np.round(self.phi, 2)), len(yg), self.H, self.alpha, self.k, self.w, self.prewhiten, self.ns, self.conservative, self.ar1, self.z_se, self.aic)
        if key not in self.cache:
            phi_cal = np.zeros(0) if self.prewhiten else self.phi
            self.cache[key] = calibrate(phi_cal, len(yg), self.H, alpha=self.alpha, k=self.k, w=self.w, R=self.R,
                                        ns=self.ns and not (self.prewhiten and len(self.phi)))
        self.h, self.d = self.cache[key]
        self.gs0 = np.sort(yg)
        if self.prewhiten and len(self.phi):
            self.gw = self._whiten(yg)
        else:
            self.gw = yg
        self.gmed = float(np.median(self.gw))
        self.gmad = 1.4826 * float(np.median(np.abs(self.gw - self.gmed))) + 1e-12
        return self

    def _z(self, y):
        if self.ns:
            m = len(self.gs0)
            return stats.norm.ppf((np.searchsorted(self.gs0, y, side="left") + 0.5) / (m + 1))
        return (y - self.med) / self.mad

    def _whiten(self, y):
        p = len(self.phi)
        z = self._z(y)
        out = np.full(len(z), np.nan)
        for t in range(p, len(z)):
            out[t] = z[t] - float(np.dot(self.phi, z[t - p:t][::-1]))
        return out[np.isfinite(out)]

    def first_alarm(self, yo):
        yo = np.asarray(yo, float)
        yo = yo[np.isfinite(yo)]
        if self.prewhiten and len(self.phi):
            z_all = self._whiten(np.concatenate([self.g[-len(self.phi):], yo]))
            vals = z_all
            gref = self.gw
            med, mad = self.gmed, self.gmad
        else:
            vals = yo
            gref = self.g
            med, mad = self.med, self.mad
        cp = cn = 0.0
        gs = np.sort(gref)
        prev = None
        zs = self._z(vals) if (self.ns and not (self.prewhiten and len(self.phi))) else (vals - med) / mad
        for t, v in enumerate(vals):
            z = float(zs[t])
            cp = max(0.0, cp + z - self.k)
            cn = max(0.0, cn - z - self.k)
            if cp > self.h or cn > self.h:
                return t
            if t >= self.w - 1:
                win = np.sort(vals[t - self.w + 1:t + 1])
                G = np.searchsorted(gs, win, side="left") / len(gs)
                i = np.arange(self.w + 1) / self.w
                G0 = np.concatenate([[0.0], G])
                G1 = np.concatenate([G, [1.0]])
                D = float(np.maximum(np.abs(i - G0), np.abs(i - G1)).max())
                if prev is not None and min(D, prev) > self.d:
                    return t
                prev = D
        return None
