"""L3 小 n 可信度：CV+/jackknife+ conformal（Barber, Candès, Ramdas & Tibshirani,
"Predictive inference with the jackknife+", Ann. Statist. 49(1):486–507, 2021；
VERIFIED DOI 10.1214/20-AOS1965，見 docs/literature_crossref.md §1「Conformal 補登」）。

為何存在：split-CP 需**不相交** calibration（``cp_min_calibration``=200）；本專案 golden 為
單一 campaign（n 常 <200）→ split-CP 退回 GSI、Ŷ 失去可信區間。CV+/jackknife+ 以 K-fold
leave-fold-out 讓**每一點 both fit both 校準**，故小 n 仍可上線——**自有門檻 ``cv_plus_min_obs``，
獨立於 ``cp_min_calibration``**（紅隊 must-fix #1：兩者為不同估計器，不得共用 200 門檻，否則對
「正是要救的 n<200」失效）。

覆蓋（誠實口徑，紅隊 A11 / must-fix #2；AF1 更正，使用者 2026-10-31 同意「只改顯示，不改計算」）：
資料可交換時，jackknife+（K=n）為 worst-case **≥1−2α**（α=0.1→0.80，Theorem 1）；**K 折 CV+ 更低**
（arXiv:1905.02928 v3 §3.1 Theorem 4，各折等大 m=n/K）：≥ 1−2α−min{2(1−1/K)/(n/K+1), (1−K/n)/(K+1)}
≥ 1−2α−√(2/n)（例：K=5、α=0.1、n=40 約 0.654，不是 0.80）。``coverage_floor`` 依建模筆數 n 與折數 K
計算；``predict_interval`` 的算法不變。實務常近 1−α，但**不得**沿用 split-CP 的 ≥1−α 宣稱。亦非抗漂移：
re-entry 破 exchangeability 對 split-CP 與 CV+ 一視同仁；CV+ 只買「小 n 可用性」，不買「漂移下有效」。

折法（``fold_mode``；確定性、無 RNG，Rule 5）：預設 ``"interleaved"``＝第 i 筆放第 i mod K 折（既有呼叫端
逐位元不變）；``"time_block"``＝依時間連續塊（``validation/time_folds.py``，``np.array_split`` 分法；列須已
依時間排序），使用者 2026-10-31 同意改折法（試用回報 R-24 (a)；設計 design_v1.md §2.7）。依時間分塊
**不恢復**可交換的保證（時間相依的資料本來就不滿足前提），它讓 out-of-fold 殘差像「預測沒看過的期間」；
覆蓋一律實測（設計 §4.3 關卡：``docs/handoff/designs/analyst_flow/experiments/cvplus_fold_probe.py``）。
K≥n（jackknife+）時兩種折相同。
分工（Rule 3）：本模組為 batch-AVM / 小 n 路徑的**獨立**估計器，**不動** ``SoftSensor`` /
``PLSSoftSensor`` 的 split-CP（``calibrate_cp`` / ``cp_available`` / ``predict_interval``）與
``cp_min_calibration`` 契約。base estimator 由 ``make_estimator()`` 工廠提供（需具
``fit(X, y) -> self`` 與 ``predict(X)``，如 ``SoftSensor`` / ``PLSSoftSensor``）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from ..config import DEFAULT, Config
from ..validation.time_folds import time_block_folds

_FOLD_MODES = ("interleaved", "time_block")


def _theorem4_penalty(m: int, k: int) -> float:
    """Theorem 4 的 min{(a), (b)} 項，以每折筆數 m 表示（m＝n/K，所以 n/K＝m、K/n＝1/m）。"""
    return min(2.0 * (1.0 - 1.0 / k) / (m + 1.0), (1.0 - 1.0 / m) / (k + 1.0))


def _theorem4_floor(n: int, k: int, alpha: float) -> float:
    """K 折 CV+ 的最壞覆蓋底線（Barber 等 arXiv:1905.02928 v3 §3.1 Theorem 4；前提：資料可交換）。

    ``1 − 2α − min{2(1−1/K)/(n/K+1), (1−K/n)/(K+1)}``。K=n（jackknife+）時 m=1、第二項為 0 → 1−2α。
    定理假設每折一樣大（m＝n/K）。n 不能被 K 整除時（兩種折法各折都差最多 1 筆），把 m＝⌊n/K⌋ 與
    ⌈n/K⌉ 各代入、取較低的底線——**這是近似，定理沒直接涵蓋**（NOT VERIFIED）。只用 ⌊n/K⌋ 不一定比較
    保守：底線是兩項取較小者，對 m 不是單調（小 m 時 ⌈n/K⌉ 較低、大 m 時 ⌊n/K⌋ 較低）。
    **這個近似在 K=5、n<49 時不保證保守**：AF1 的統計驗證者推得 n=22～48 有 18 個不能整除的 n，本式的
    值高於他能證明的界，最多差約 9 個百分點（驗證者的結果，實作者未重算，NOT VERIFIED）。可證的替代式
    不在 AF1 做；畫面因此在近似時寫「約」（``coverage_floor_is_approx``）。
    """
    m_lo, m_hi = n // k, -(-n // k)
    return 1.0 - 2.0 * float(alpha) - max(_theorem4_penalty(m_lo, k), _theorem4_penalty(m_hi, k))


@dataclass
class CVPlusConformal:
    """CV+/jackknife+ 可信區間（小 n 路徑）。fit(make_estimator, X, y) → predict/predict_interval。

    Args:
        config: 全域超參（用 ``cp_alpha`` / ``cv_plus_folds`` / ``cv_plus_min_obs``）。
        n_folds: 折數 K；``None`` → ``config.cv_plus_folds``；``≥n`` → jackknife+（逐一 LOO，capped 至 n）。
        fold_mode: ``"interleaved"``（預設，第 i 筆放第 i mod K 折）或 ``"time_block"``（依時間連續塊，
            ``validation.time_folds.time_block_folds``；列須已依時間排序）。其他值在 fit 時 ValueError。

    不變式：資料可交換時，``predict_interval`` 的覆蓋 worst-case ≥ ``coverage_floor``（Theorem 4，依建模
    筆數 n 與折數 K；K=n 的 jackknife+ 才是 1−2α）。
    """

    config: Config = field(default=DEFAULT)
    n_folds: int | None = None
    band_kind: str = "CV+"
    fold_mode: str = "interleaved"

    @property
    def coverage_floor(self) -> float:
        """誠實最壞覆蓋底線：依這次建模的有效筆數 n 與實際折數 K 計算（Theorem 4；K=n 時 1−2α）。

        非 split-CP 的 1−α；K 折 CV+ 也不是 1−2α（例：n=40、K=5 約 0.654）。n 不能被 K 整除時取兩種折大小
        中較低的底線（近似，見 ``_theorem4_floor``）。只改回報的數字，``predict_interval`` 的算法不變。
        前提是資料可交換；``time_block`` 折法不恢復這個前提，時間相依時實際覆蓋要實測。

        Raises:
            RuntimeError: 尚未 fit，或 CV+ 不可用——沒有可信區間就沒有底線可報（比照 ``predict``／
                ``predict_interval`` fail loud，不回一個看起來像保證的數字）。
        """
        self._require_floor()
        return _theorem4_floor(self._n, self.n_folds_effective_, self.config.cp_alpha)

    @property
    def coverage_floor_is_approx(self) -> bool:
        """``coverage_floor`` 是不是近似值：n 不能被 K 整除（各折不等大，Theorem 4 沒直接涵蓋）時為 True。

        畫面據此寫「約」（舊精靈第⑦關）。Raises: 同 ``coverage_floor``（未 fit 或不可用時 RuntimeError）。
        """
        self._require_floor()
        return self._n % self.n_folds_effective_ != 0

    def _require_floor(self) -> None:
        """``coverage_floor``／``coverage_floor_is_approx`` 共用的 fail-loud 檢查。"""
        if not hasattr(self, "n_folds_effective_"):
            raise RuntimeError("須先呼叫 fit()")
        if not self.available:
            raise RuntimeError("CV+ 不可用（n < cv_plus_min_obs 或折不足）：沒有可信區間，也沒有覆蓋底線")

    def fit(self, make_estimator: Callable[[], object], X: np.ndarray, y: np.ndarray) -> "CVPlusConformal":
        """以 K-fold leave-fold-out 建立 CV+ 殘差與各折模型。

        Args:
            make_estimator: 無參工廠，回傳**未 fit** 的 base estimator（具 fit/predict）。
            X, y: golden (X, Y)；只用 y 有觀測（finite）的列。

        不可用（``available`` 為 False，上層改用 GSI）：有效觀測 < ``cv_plus_min_obs``、
        K<2、或上分位 k=⌈(1−α)(n+1)⌉ > n（有限區間無法達標）。

        Raises:
            ValueError: ``fold_mode`` 不是 ``"interleaved"`` / ``"time_block"``（打錯字不默默退回交錯）。
        """
        if self.fold_mode not in _FOLD_MODES:
            raise ValueError(f"未知的 fold_mode：{self.fold_mode!r}（可用：{_FOLD_MODES}）")
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        obs = np.isfinite(y)
        X, y = X[obs], y[obs]
        n = int(y.shape[0])
        K = int(self.n_folds) if self.n_folds is not None else int(self.config.cv_plus_folds)
        K = max(1, min(K, n))
        self.n_folds_effective_ = K
        alpha = float(self.config.cp_alpha)
        k_hi = int(np.ceil((1.0 - alpha) * (n + 1)))  # q^+_{1−α} 序位
        self._available = (n >= self.config.cv_plus_min_obs) and (K >= 2) and (k_hi <= n)
        if not self._available:
            self.cv_resid_ = None
            return self
        if self.fold_mode == "time_block":
            fold_of = time_block_folds(n, K)  # 依時間連續塊（validation/time_folds.py，共用切法）
        else:
            fold_of = np.arange(n) % K  # 確定性折分配（無 RNG，Rule 5）
        self.fold_of_ = fold_of
        self.models_: list = []
        resid = np.empty(n, dtype=float)
        resid_signed = np.empty(n, dtype=float)
        for k in range(K):
            te = np.where(fold_of == k)[0]
            trn = np.where(fold_of != k)[0]
            model = make_estimator().fit(X[trn], y[trn])
            self.models_.append(model)
            pred = np.asarray(model.predict(X[te]), dtype=float).ravel()
            resid_signed[te] = y[te] - pred
            resid[te] = np.abs(y[te] - pred)
        self.cv_resid_ = resid
        self.cv_resid_signed_ = resid_signed  # out-of-fold **有號**殘差（殘差漂移監控的誠實 null）
        self.full_model_ = make_estimator().fit(X, y)  # 點預測用全資料模型
        self._n = n
        return self

    @property
    def available(self) -> bool:
        """CV+ 是否已建立且觀測足量。"""
        return bool(getattr(self, "_available", False)) and getattr(self, "cv_resid_", None) is not None

    def predict(self, X: np.ndarray) -> np.ndarray:
        """點預測 Ŷ（全資料模型）。需先 fit()。"""
        if not hasattr(self, "full_model_"):
            raise RuntimeError("須先呼叫 fit()")
        return np.asarray(self.full_model_.predict(np.asarray(X, dtype=float)), dtype=float).ravel()

    def predict_interval(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """CV+ 預測區間 (lo, hi)：``[q^-_α{μ_{-k(i)}(x)−R_i}, q^+_{1−α}{μ_{-k(i)}(x)+R_i}]``。

        資料可交換時 worst-case 覆蓋 ≥ ``coverage_floor``（Theorem 4，依 n、K；K=n 時 1−2α；紅隊 A11 誠實
        口徑，非 ≥1−α）。本函式的算法不因 ``coverage_floor`` 更正而改（AF1：只改回報的數字）；``fold_mode``
        只改 fit 時的折分配，這裡的分位與區間公式兩種折法相同。

        Raises:
            RuntimeError: CV+ 不可用（n < ``cv_plus_min_obs`` 等）；上層改用 GSI 可信度。
        """
        if not self.available:
            raise RuntimeError("CV+ 不可用（n < cv_plus_min_obs 或折不足）；改用 GSI 可信度（紅隊 H1）")
        X = np.asarray(X, dtype=float)
        n = self._n
        alpha = float(self.config.cp_alpha)
        fold_pred = np.stack(  # (K, n_test)：各 leave-fold-out 模型在測試點的預測
            [np.asarray(m.predict(X), dtype=float).ravel() for m in self.models_], axis=0
        )
        mu_i = fold_pred[self.fold_of_, :]  # (n, n_test)：列 i 用其所屬 fold 的模型
        R = self.cv_resid_[:, None]         # (n, 1)
        lower_vals = mu_i - R                # {μ_{-k(i)}(x) − R_i}
        upper_vals = mu_i + R                # {μ_{-k(i)}(x) + R_i}
        k_hi = min(max(int(np.ceil((1.0 - alpha) * (n + 1))), 1), n)  # 第 k_hi 小
        k_lo = min(max(int(np.floor(alpha * (n + 1))), 1), n)         # 第 k_lo 小
        hi = np.sort(upper_vals, axis=0)[k_hi - 1, :]
        lo = np.sort(lower_vals, axis=0)[k_lo - 1, :]
        return lo, hi
