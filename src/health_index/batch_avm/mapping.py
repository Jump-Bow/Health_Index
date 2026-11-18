"""INC-3 batch-AVM 映射模型 + X* MSPC（精靈第 7/9 關計算核心，advisory）。

- **映射**：`make_soft_sensor` 依規模路由（X* 高維共線 → PLS 主力；小 p → GPR），零新模型
  （模型分析裁決）。可信帶＝ **CV+/jackknife+**（批次尺度 n << cp_min_calibration=200，split-CP
  必不可用）；誠實最壞覆蓋底線依建模批數 n 與折數 K 計算（`coverage_floor`，Barber 等 Theorem 4：
  K=5、n=40 約 0.654；K=n 的 jackknife+ 才是 1−2α；AF1 更正，只改回報的數字）。CV+ 折法由
  `cv_fold_mode` 透傳（預設 interleaved＝既有呼叫端逐位元不變；新流程傳 time_block＝依時間連續塊，
  可信帶與 G2 殘差基準都跟著變；設計 design_v1.md §2.7），summary 回報用了哪一種。
- **X* MSPC**：**fresh** `MSPCModel`（不 route 過 live L2 物件）＋ **highdim PCA-score 預投影**
  （整合紅隊 must-fix #7：naive cov 在 n<p 奇異、λ floor 出垃圾限）。降維與否/維度/變異匱乏
  以 `reduced_/r_/degraded_` 誠實 surface（比照 `DQIxGate._fit_reduction`）。
- **RBC 歸因**：僅未降維時提供（降維 score 空間無法命名 [param×stat]；指錯參數比不指更糟
  ——風險稽核 G2/G3 歸因裁決），降維時誠實回 None。
- **P2-B1（施工圖 docs/handoff/specs/P2-B1.md 第 2.2 版）**：兩項距離檢查的界限一律用建模批輪流留出（以化驗切批時依時間的
  連續塊，其他交錯）——關係檢查（SPE）降維時在原特徵空間看降維丟掉的部分、沒降維時在 MSPC 自己的殘差空間；整體距離（T²）
  沒降維時是 MSPC 的 k 個方向、降維時是保留的全部 r 個主成分方向（Mahalanobis），兩者剛好分完整個空間；SPE 規則排除的批 T²
  也不拿來定界限；「這批是不是離開建模範圍」只有一個判法 ``BatchAvmModel.domain()``——新模型＝T² 超限、或有效的 SPE 超限、
  或有效的 leverage 超限（和 AF6 的「只算有效的檢查」同一組）；分不出是哪個指標時不點名；舊模型物件沒有新屬性 → 類別預設＝
  舊算法 ``batch-avm-v1``。
- 隔離：本模組屬 batch_avm 套件——主告警路徑不得 import（TDD-3 結構測試鎖）。
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from ..config import DEFAULT, Config
from ..detectors.conformal_cv import CVPlusConformal
from ..detectors.highdim import effective_rank, reduction_plan
from ..detectors.mspc import MSPCModel
from ..detectors.soft_sensor import make_soft_sensor
from ..validation.time_folds import time_block_folds
from .applicability import _param_of, applicability_check, fit_applicability
from .homogeneity import golden_homogeneity_gate

ALGORITHM_V1 = "batch-avm-v1"   # P2-B1 之前（AF6 存的品質模型、簡易設定的 v1 檔、沒有新屬性的模型物件）
ALGORITHM = "batch-avm-v2"      # P2-B1；和 recipe.MODEL_ALGORITHM 同值（T-D21 鎖；後端不 import recipe）
SPE_ZERO_TOL = 1e-9             # 和 frontend/batch_wizard.ZERO_LIMIT_TOL 同值（T-D18 鎖）：界限 ≤ 這個值＝只剩浮點誤差
RBC_TIE_TOL = 1e-9              # 重建貢獻前兩名的相對差 ≤ 這個值＝分不出是哪個指標；和 batch_wizard.RBC_TIE_REL 同值（T-D26 鎖）
EIG_FLOOR = 1e-12               # T² 的變異數下限（照 MSPCModel.fit 對特徵值的 clip）
RIDGE_CONST_STD = 1e-9  # 和 feature_select.NEAR_CONSTANT_STD 同值（T-F2-3 (h) 鎖）：建模批裡標準差小於它的指標，Ridge 的係數是 0


def _ridge_parts(X, y) -> tuple:
    """脊迴歸共用的前置（F2）：``X``（n×p）、``y``（n，有限）→ (mean, sd〔ddof 0〕, ok〔sd ≥ RIDGE_CONST_STD〕, y_mean, u, s, vt)；
    只在 ``ok`` 欄上標準化（``(X[:, ok] − mean[ok]) / (sd[ok] + 1e-9)``）後做 ``np.linalg.svd(…, full_matrices=False)``。``ok`` 全假時
    u、s、vt 是 None（每一批都猜 y_mean）。"""
    Xa = np.asarray(X, dtype=float)
    yv = np.asarray(y, dtype=float).ravel()
    mean = Xa.mean(axis=0)
    sd = Xa.std(axis=0)
    ok = sd >= RIDGE_CONST_STD
    y_mean = float(yv.mean())
    if not ok.any():
        return mean, sd, ok, y_mean, None, None, None
    Z = (Xa[:, ok] - mean[ok]) / (sd[ok] + 1e-9)
    u, s, vt = np.linalg.svd(Z, full_matrices=False)
    return mean, sd, ok, y_mean, u, s, vt


def _ridge_coef(parts: tuple, y, penalty: float) -> np.ndarray:
    """``ok`` 欄（標準化後）的係數：vt.T @ ((s / (s² + g × n)) * (u.T @ (y − y_mean)))。"""
    _mean, _sd, _ok, y_mean, u, s, vt = parts
    yc = np.asarray(y, dtype=float).ravel() - y_mean
    n = yc.size
    return vt.T @ ((s / (s ** 2 + float(penalty) * n)) * (u.T @ yc))


def ridge_predictions(X_train, y_train, X_new, penalties) -> np.ndarray:
    """F2（試點回報 R-30 第 1 點；第⑦關內層挑縮小強度用）：用 (X_train, y_train) 建脊迴歸、猜 X_new；回 (len(penalties), 新批數)，第 i 列
    ＝縮小強度 ``penalties[i]`` 時的預測。指標先用建模批的平均、標準差標準化（建模批裡幾乎不變的指標不用、係數 0），所以「縮小強度 ×
    建模批數」就是 λ：方向的相關矩陣特徵值 e 被縮成 e／(e＋g)；**一次 SVD 算全部強度**。和 ``RidgeSensor`` 同一組式子（共用
    ``_ridge_parts``），挑到的強度就是建出來的模型的。y_train 要全部有限（呼叫端負責）。"""
    parts = _ridge_parts(X_train, y_train)
    mean, sd, ok, y_mean = parts[:4]
    Xn = np.asarray(X_new, dtype=float)
    out = np.full((len(penalties), Xn.shape[0]), y_mean, dtype=float)
    if parts[4] is None:
        return out
    Zn = (Xn[:, ok] - mean[ok]) / (sd[ok] + 1e-9)
    for i, g in enumerate(penalties):
        out[i] = y_mean + Zn @ _ridge_coef(parts, y_train, g)
    return out


@dataclass
class RidgeSensor:
    """F2（試點回報 R-30 第 1 點）：脊迴歸軟測量，第⑦關「係數縮小（全部一起用）」那兩組採用時建的模型。和 detectors 的軟測量
    同介面的部分（fit、predict、x_mean_、x_std_、method）讓 fit_batch_model、score_batches、適用範圍、下鑽、殘差監控照用；可信範圍
    照舊由 CV+ 算（本類別沒有 calibrate_cp）。不放進 detectors/（偵測器數學不改；只有品質建模流程用）。確定性：SVD，無亂數。

    **類別名、模組路徑與屬性名（penalty、method、x_mean_、x_std_、y_mean_、coef_）一經存檔就不得改**：model.joblib 靠它們讀回。"""
    penalty: float          # 縮小強度 g：λ＝g × 建模批數（指標先標準化）
    method: str = "ridge"   # 和 PLSSoftSensor.method 同一個用法：fit_batch_model 照它記 mapping_kind

    def fit(self, X, y) -> "RidgeSensor":
        """只用化驗值有限的列（不到 2 列 → ValueError，和軟測量同一句）；x_std_＝標準差＋1e−9（和 PLSSoftSensor 同一個寫法，適用範圍
        與下鑽讀它）；coef_（長度 p，建模批裡幾乎不變的指標是 0）＝``ridge_predictions`` 同一組式子。"""
        Xa = np.asarray(X, dtype=float)
        ya = np.asarray(y, dtype=float).ravel()
        obs = np.isfinite(ya)
        if int(obs.sum()) < 2:
            raise ValueError("有效 (X, y) 觀測不足（< 2），無法訓練軟測量")
        Xo, yo = Xa[obs], ya[obs]
        parts = _ridge_parts(Xo, yo)
        mean, sd, ok, y_mean = parts[:4]
        self.x_mean_ = mean
        self.x_std_ = sd + 1e-9
        self.y_mean_ = float(y_mean)
        coef = np.zeros(Xo.shape[1], dtype=float)
        if parts[4] is not None:
            coef[ok] = _ridge_coef(parts, yo, self.penalty)
        self.coef_ = coef
        return self

    def predict(self, X) -> np.ndarray:
        """y_mean_ ＋ ((X − x_mean_) / x_std_) @ coef_（一維）。不收 return_std：批次流程沒有地方要（Rule 2）。"""
        if not hasattr(self, "coef_"):
            raise RuntimeError("須先呼叫 fit()")
        Xs = (np.asarray(X, dtype=float) - self.x_mean_) / self.x_std_
        return np.asarray(self.y_mean_ + Xs @ self.coef_, dtype=float).ravel()


@dataclass
class BatchAvmModel:
    """batch-AVM 已 fit 模型組（映射 + CV+ 可信帶 + X* MSPC）。以 `fit_batch_model` 建構。

    P2-B1 的新屬性（``algorithm_`` 起）都有預設值：舊 pickle 讀回來沒有這些屬性 → 拿到類別預設＝舊算法（``domain()`` 的 SPE、T²
    都走 ``"mspc"``＝MSPC 自己的值與自考自界限、不看 leverage）。新模型由 ``fit_batch_model`` 寫：``spe_space_`` 是
    ``"xstar"``（降維：原特徵空間）｜``"mspc_heldout"``（沒降維：MSPC 的殘差）｜``"none"``（``spe_reason_``＝``"too_few"``｜
    ``"full"``｜``"no_residual"``）；``t2_space_`` 是 ``"pca_r"``（降維：保留的全部 r 個方向）｜``"mspc_heldout"``（沒降維：
    MSPC 的 k 個方向）｜``"mspc"``（建模批 < 5 或 ``no_spread``：照舊自考自）；兩項的界限是留出值經 ``_robust_limit`` 定的
    （``spe_lim_x_``、``t2_lim_x_``），``spe_limit_info_``、``t2_limit_info_`` 記規則的輸出與建模時的設定 ``settings``。
    """

    config: Config = field(default=DEFAULT)
    columns_: tuple = ()          # fit 時的全部欄名
    kept_idx_: tuple = ()         # 保留欄 index（非有限欄剔除後）
    dropped_columns: list = field(default_factory=list)
    mapping_kind: str = "gpr"     # 'pls' | 'gpr' | 'ridge'（F2）
    reduced_: bool = False        # X* MSPC 是否啟動 PCA-score 預投影
    r_: int = 0
    degraded_: bool = False
    n_golden_: int = 0
    # fitted objects（fit_batch_model 填入）
    ss_: object = None            # 點預測 soft sensor（全資料）
    cv_: object = None            # CVPlusConformal（可信帶）
    mspc_: object = None          # fresh MSPCModel（X* 域監控）
    red_mean_: object = None      # 預投影用標準化（僅 reduced_ 時）
    red_std_: object = None
    reduce_V_: object = None      # (p_kept, r) 投影矩陣；None＝未降維
    homogeneity_: object = None   # 池化 Golden 同質性閘結果（fit 給 cells 時；設計 §8，WARN-only）
    ad_: object = None            # G3 正式適用域（leverage + Ŷ 範圍；fit 時建，None=y 範圍退化）
    cv_fold_mode_: str = "interleaved"  # CV+ 折法（AF1）；改動前存的模型檔沒有這個屬性 → 讀時當 interleaved
    algorithm_: str = ALGORITHM_V1         # fit_batch_model 寫 ALGORITHM
    # 關係檢查（SPE）
    spe_space_: str = "mspc"               # 新模型："xstar"｜"mspc_heldout"｜"none"；"mspc"＝MSPC 自己的 SPE 與自考自界限（只有舊模型）
    spe_reason_: str | None = None         # spe_space_="none" 時："too_few"｜"full"｜"no_residual"
    spe_lim_x_: float = float("inf")       # 留出界限（"xstar"、"mspc_heldout" 時 domain 用它）
    heldout_spe_: tuple = ()               # 建模批（依傳入順序）的留出 SPE，Python float
    spe_limit_info_: dict | None = None    # 新模型一律是 dict：{"settings": {...}} ＋ _robust_limit 的輸出（有算時）
    spe_limit_excluded_: tuple = ()        # 被排除在 SPE 界限外的建模批位置（0 起算；模型照樣用它們）
    golden_hint_: dict | None = None       # 留出 SPE 最大的那一批：{"batch", "ratio", "feature", "param", "excluded_from_limit"}；
                                           # spe_space_="none" 時是 None；殘差 1 維時 feature、param 是 None
    # 整體距離（T²；使用者 2026-11-04 Q3 (a)）
    t2_space_: str = "mspc"                # 新模型："pca_r"（降維，r 個方向全部）｜"mspc_heldout"（沒降維，MSPC 的 k 個）｜"mspc"（建模批 < 5，
                                           # 照舊）；舊模型＝"mspc"
    t2_reason_: str | None = None          # 新模型 t2_space_="mspc" 時："too_few"（或 "no_spread"）
    t2_lim_x_: float = float("inf")        # 留出界限（"pca_r"、"mspc_heldout" 時 domain 用它）
    t2_var_x_: object = None               # "pca_r"：r 個主成分分數在建模批的變異數（ndarray，ddof 1＝s_i²/(n−1)，下限 EIG_FLOOR）
    heldout_t2_: tuple = ()                # 建模批的留出 T²，Python float
    t2_limit_info_: dict | None = None     # 同 spe_limit_info_（含同一份 settings）
    t2_limit_excluded_: tuple = ()         # 被排除在 T² 界限外的建模批位置（⊇ spe_limit_excluded_）

    def _kept(self, Xstar: np.ndarray) -> np.ndarray:
        X = np.asarray(Xstar, dtype=float)
        return X[:, list(self.kept_idx_)]

    def _mspc_space(self, Xk: np.ndarray) -> np.ndarray:
        """映到 MSPC fit 時所用空間：未降維＝原 X* 保留欄；降維＝標準化後投影 score。"""
        if self.reduce_V_ is None:
            return Xk
        return ((Xk - self.red_mean_) / self.red_std_) @ self.reduce_V_

    def domain(self, Xstar) -> dict:
        """「這批是不是離開建模範圍」的**唯一判法**（結果表、歸因的可信度閘、歸因本身、殘差監控的域閘都讀它；P2-B1）。

        ``Xstar``＝和建模時同欄序的全部欄（這裡自己套 ``_kept``）。新模型的 ``anomaly``＝T² 超限、或有效的 SPE 超限（``spe_space_``
        不是 ``"none"``）、或有效的 leverage 超限（``leverage_informative`` 而且這一批的 ``leverage_over``；PLS 在批數夠時是全空間與
        潛在空間的聯集）——和 AF6 的 ``process_flags``「只算有效的檢查」逐條相同。舊模型（``algorithm_`` 是 v1）照舊：T² 或 MSPC
        自己的 SPE 超限，不看 leverage（和 ``mspc_.is_anomaly`` 逐值相同）。

        Returns:
            dict：Z、Xk、t2、t2_lim、spe（none 時 NaN）、t2_over、spe_over、spe_lim（none 時 inf）、spe_available、lev_over、
            lev_valid、ad_res（applicability_check 的輸出或 None）、anomaly。

        Raises:
            ValueError: 不認得的 ``spe_space_``／``t2_space_``（較新版的程式建的模型）；輸入含非有限值（MSPC 照舊 fail loud）。
        """
        X = np.asarray(Xstar, dtype=float)
        Xk = self._kept(X)
        Z = self._mspc_space(Xk)
        t2_k = self.mspc_.t2(Z)                     # 非有限輸入照舊在這裡 fail loud（MSPCModel._std）
        t2_space = getattr(self, "t2_space_", "mspc")
        if t2_space == "pca_r":
            t2, t2_lim = _t2_r(self, Xk), float(self.t2_lim_x_)
        elif t2_space == "mspc_heldout":
            t2, t2_lim = t2_k, float(self.t2_lim_x_)
        elif t2_space == "mspc":                    # 舊模型；新模型建模批 < 5
            t2, t2_lim = t2_k, float(self.mspc_.t2_lim_)
        else:
            raise ValueError(f"這一版程式不認得 T² 的算法「{t2_space}」（模型可能是較新版的程式建的）。")
        t2_over = t2 > t2_lim
        space = getattr(self, "spe_space_", "mspc")
        if space == "xstar":
            spe, lim = _spe_x(self, Xk), float(self.spe_lim_x_)
            spe_over = spe > lim
        elif space in ("mspc_heldout", "mspc"):    # MSPC 的殘差；"mspc"＝只有舊模型：MSPC 自己的界限（可能是雜訊）照舊
            spe = self.mspc_.spe(Z)
            lim = float(self.spe_lim_x_) if space == "mspc_heldout" else float(self.mspc_.spe_lim_)
            spe_over = spe > lim
        elif space == "none":
            spe, lim = np.full(len(Xk), np.nan), float("inf")
            spe_over = np.zeros(len(Xk), dtype=bool)
        else:
            raise ValueError(f"這一版程式不認得關係檢查的算法「{space}」（模型可能是較新版的程式建的）。")
        ad = getattr(self, "ad_", None)
        ad_res = applicability_check(ad, self, X) if ad is not None else None
        lev_valid = bool(ad_res is not None and ad_res["summary"]["leverage_informative"])
        lev_over = (np.array([bool(lev_valid and b["leverage_over"]) for b in ad_res["per_batch"]], dtype=bool)
                    if ad_res is not None else np.zeros(len(Xk), dtype=bool))   # 每批的 leverage_over（PLS both 時是聯集）
        legacy = getattr(self, "algorithm_", ALGORITHM_V1) == ALGORITHM_V1
        anomaly = (t2_over | spe_over) if legacy else (t2_over | spe_over | lev_over)
        return {"Z": Z, "Xk": Xk, "t2": t2, "t2_lim": t2_lim, "spe": spe, "t2_over": t2_over, "spe_over": spe_over,
                "spe_lim": lim, "spe_available": space != "none", "lev_over": lev_over, "lev_valid": lev_valid,
                "ad_res": ad_res, "anomaly": anomaly}


def _fold_ids(n: int, fold_mode: str, config: Config) -> np.ndarray:
    """留出的折（主代理照審查 A 建議修 2 擇定）：K＝min(n, config.batch_heldout_folds)。fold_mode＝"time_block"（以化驗切批的模型，
    列已依時間排序）→ validation.time_folds.time_block_folds(n, K)（np.array_split 的連續塊；CV+ 與第⑦關同一個切法，不寫第三套）；
    其他 → np.arange(n) % K。"""
    K = int(min(n, config.batch_heldout_folds))
    return time_block_folds(n, K) if fold_mode == "time_block" else np.arange(n) % K


def _spe_x(model, Xk) -> np.ndarray:
    """降維模型的關係檢查：標準化後的原特徵 xs 投影到建模時的 r 維主成分空間以外的部分 ‖xs − xs·V·Vᵀ‖²。"""
    xs = (np.asarray(Xk, dtype=float) - model.red_mean_) / model.red_std_
    V = model.reduce_V_
    return ((xs - (xs @ V) @ V.T) ** 2).sum(axis=1)


def _t2_r(model, Xk) -> np.ndarray:
    """降維模型的整體距離（1.1 版起）：保留的 r 個主成分方向全部的 Mahalanobis Σ_i (xs·v_i)² / t2_var_x_[i]。等於 MSPC 在 r 個方向
    全部算的 T²（原型核對：相對差 1e-14），和白化分數的旋轉無關。"""
    z = ((np.asarray(Xk, dtype=float) - model.red_mean_) / model.red_std_) @ model.reduce_V_
    return ((z ** 2) / model.t2_var_x_).sum(axis=1)


def _heldout_reduced(Xk, r: int, folds) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """降維模型：每折只用其他折的批重算平均、標準差（ddof 0，＋1e-9，和 fit_batch_model 同式）與 SVD，取前 min(r, 其他折批數 − 1)
    個方向；留出批的 SPE_x＝‖xs − xs·V·Vᵀ‖²、T²_r＝Σ (xs·v_i)² / max(s_i²/(n_f − 1), EIG_FLOOR)。回 (每批留出 SPE, 每批留出 T², 每批
    殘差平方最大的指標位置)。"""
    Xk = np.asarray(Xk, dtype=float)
    folds = np.asarray(folds)
    n = len(Xk)
    spe, t2 = np.empty(n), np.empty(n)
    top: np.ndarray = np.zeros(n, dtype=int)
    for f in np.unique(folds):
        te = folds == f
        tr = ~te
        nf = int(tr.sum())
        mu = Xk[tr].mean(axis=0)
        sd = Xk[tr].std(axis=0) + 1e-9
        _, sv, vt = np.linalg.svd((Xk[tr] - mu) / sd, full_matrices=False)
        rf = min(int(r), nf - 1)
        V = vt[:rf].T
        var = np.clip(sv[:rf] ** 2 / (nf - 1), EIG_FLOOR, None)
        xs = (Xk[te] - mu) / sd
        z = xs @ V
        e2 = (xs - z @ V.T) ** 2
        spe[te] = e2.sum(axis=1)
        top[te] = np.argmax(e2, axis=1)
        t2[te] = ((z ** 2) / var).sum(axis=1)
    return spe, t2, top


def _heldout_unreduced(Xk, k: int, folds) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """沒降維的模型：每折只用其他折的批算平均與標準差（ddof 0，＋1e-9，和 MSPCModel.fit 同式）、np.atleast_2d(np.cov(Xs,
    rowvar=False))、np.linalg.eigh，依特徵值由大到小、下限 1e-12，取前 k 個（k＝完整模型的 mspc_.k_，固定、不每折重選）；留出批的
    SPE＝‖xs − xs·P_k·P_kᵀ‖²、T²＝Σ (xs·p_j)²/λ_j。回同上。不呼叫 MSPCModel（要固定 k；也不動 detectors/）。"""
    Xk = np.asarray(Xk, dtype=float)
    folds = np.asarray(folds)
    n = len(Xk)
    spe, t2 = np.empty(n), np.empty(n)
    top: np.ndarray = np.zeros(n, dtype=int)
    for f in np.unique(folds):
        te = folds == f
        tr = ~te
        mu = Xk[tr].mean(axis=0)
        sd = Xk[tr].std(axis=0) + 1e-9
        Xs = (Xk[tr] - mu) / sd
        w, v = np.linalg.eigh(np.atleast_2d(np.cov(Xs, rowvar=False)))
        order = np.argsort(w)[::-1]
        lam = np.clip(w[order], EIG_FLOOR, None)[:int(k)]
        Pk = v[:, order][:, :int(k)]
        xs = (Xk[te] - mu) / sd
        t = xs @ Pk
        e2 = (xs - t @ Pk.T) ** 2
        spe[te] = e2.sum(axis=1)
        top[te] = np.argmax(e2, axis=1)
        t2[te] = ((t ** 2) / lam).sum(axis=1)
    return spe, t2, top


def _robust_limit(heldout, *, alpha: float, median_ratio: float, warn_gap: float, pre_excluded=()) -> dict:
    """留出界限（使用者 U9 (a)；SPE 與 T² 共用）：med＝全部留出值的中位數；med > SPE_ZERO_TOL 時，留出值 > median_ratio×med 的批是
    自己的候選（依值由大到小）；候選＝pre_excluded（T² 傳 SPE 已排除的批）在前、自己的候選在後（去重），最多取 floor(n/4) 批排除
    （一次判定、不反覆）；界限＝剩下的值的 np.quantile(·, 1−alpha, method="higher")。
    回 {"limit", "excluded"(tuple，位置由小到大), "own_candidates", "pre_excluded", "capped"(候選數 > floor(n/4)), "n_candidates",
    "cap", "median", "limit_over_median"(界限 ÷ 剩下的值的中位數；分母 ≤ SPE_ZERO_TOL → inf), "limit_over_ref"(剩下的值由大到小排
    〔同值照批的索引小的在前，`np.lexsort((idx, -v))`〕，界限在第 i0 位〔i0＝比界限大的個數，0 起算〕，ref＝第 i0+2 位的值〔同值照排序
    位置算，兩批相等的離群值也算兩個位置；不夠就取最後一個〕；limit_over_ref＝界限 ÷ ref；界限之後沒有值 → 1.0；ref ≤ SPE_ZERO_TOL
    而界限 > SPE_ZERO_TOL → inf), "limit_batch"(值等於界限的第一批), "second_batch"(排序第 i0+1 位的那一批；沒有 → None),
    "second_also"(第 i0+1 位不是 ref 本身、而且它的值 ÷ ref ≥ warn_gap：撐起界限的是兩批), "rank_from_top"(1＋剩下的值裡比界限大的
    個數), "warn"(limit_over_ref ≥ warn_gap), "n_used"}。全部是 Python 純量與 tuple。
    （ref ≤ SPE_ZERO_TOL 時 second_also 照「它的值 > SPE_ZERO_TOL」判，和 limit_over_ref 是 inf 的判法一致；實作者擇定。）"""
    v = np.asarray(heldout, dtype=float).ravel()
    n = len(v)
    med = float(np.median(v))
    order = np.argsort(-v, kind="stable")
    own = [int(i) for i in order if med > SPE_ZERO_TOL and v[i] > median_ratio * med]
    pre = [int(i) for i in pre_excluded]
    cap = n // 4
    cand: list = []
    for i in pre + own:
        if i not in cand:
            cand.append(i)
    excluded = tuple(sorted(cand[:cap]))
    keep = np.array([i for i in range(n) if i not in set(excluded)], dtype=int)
    rem = v[keep]
    limit = float(np.quantile(rem, 1.0 - alpha, method="higher"))
    med_rem = float(np.median(rem))
    lom = limit / med_rem if med_rem > SPE_ZERO_TOL else float("inf")
    srt_idx = keep[np.lexsort((keep, -rem))]
    srt = v[srt_idx]
    i0 = int((srt > limit).sum())
    j = min(i0 + 2, len(srt) - 1)
    if j <= i0:
        lor = 1.0
    else:
        ref = float(srt[j])
        lor = (float("inf") if limit > SPE_ZERO_TOL else 1.0) if ref <= SPE_ZERO_TOL else limit / ref
    second_batch = int(srt_idx[i0 + 1]) if i0 + 1 < len(srt) else None
    second_also = False
    if j == i0 + 2:
        v2, ref = float(srt[i0 + 1]), float(srt[j])
        second_also = bool(v2 / ref >= warn_gap) if ref > SPE_ZERO_TOL else bool(v2 > SPE_ZERO_TOL)
    return {"limit": limit, "excluded": excluded, "own_candidates": tuple(sorted(own)), "pre_excluded": tuple(sorted(pre)),
            "capped": bool(len(cand) > cap), "n_candidates": int(len(cand)), "cap": int(cap), "median": med,
            "limit_over_median": float(lom), "limit_over_ref": float(lor),
            "limit_batch": int(keep[int(np.flatnonzero(rem == limit)[0])]), "second_batch": second_batch,
            "second_also": second_also, "rank_from_top": 1 + int((rem > limit).sum()), "warn": bool(lor >= warn_gap),
            "n_used": int(len(rem))}


def _golden_hint(heldout, top, kept_cols: list, info: dict, resid_dim: int | None) -> dict:
    """留出 SPE 最大的那一批：batch＝位置、ratio＝它 ÷ 全部留出 SPE 的中位數（中位數 ≤ SPE_ZERO_TOL → None，畫面換一句不帶數字的話）、
    feature＝它殘差平方最大的指標（resid_dim 是 1——沒降維、殘差只剩 1 維——時 None：每一批殘差最大的都是載重最大的那個指標，和哪
    一批出事無關，審查 B 建議修 1）、param＝feature 的參數（applicability._param_of；feature 是 None 時 None）、
    excluded_from_limit＝batch 在 info["excluded"] 裡。只在 spe_space_ 是 "xstar"／"mspc_heldout" 時算；其他是 None。"""
    v = np.asarray(heldout, dtype=float)
    b = int(np.argmax(v))
    med = float(np.median(v))
    feature = None if resid_dim == 1 else str(kept_cols[int(np.asarray(top)[b])])
    return {"batch": b, "ratio": float(v[b] / med) if med > SPE_ZERO_TOL else None, "feature": feature,
            "param": _param_of(feature) if feature is not None else None,
            "excluded_from_limit": bool(b in set(info["excluded"]))}


def _settings(model) -> dict:
    """模型建模時記下的設定（spe_limit_info_["settings"]）；舊模型沒有就照預設組態（DEFAULT）寫。"""
    info = getattr(model, "spe_limit_info_", None) or {}
    if info.get("settings"):
        return info["settings"]
    c = DEFAULT
    return {"folds": int(c.batch_heldout_folds), "fold_mode": getattr(model, "cv_fold_mode_", "interleaved"),
            "min_golden": int(c.batch_heldout_min_golden), "median_ratio": float(c.batch_spe_outlier_median_ratio),
            "warn_gap": float(c.batch_limit_warn_gap), "alpha": float(c.mspc_alpha)}


def _way(settings: dict) -> str:
    K = settings["folds"]
    return f"依時間切成 {K} 段連續的批" if settings["fold_mode"] == "time_block" else f"交錯分成 {K} 份"


def _limit_tail(info: dict, *, c: float, m: int, spe: bool) -> str:
    """spe_note／t2_note 的後半：排除、上限、提示三句（m＝要寫的排除批數）。"""
    out = ""
    if m > 0:   # 修正回合 1（V2「可以不修」第 4 條）：一批照單數寫「它」
        out += (f"有 {m} 批和一般批差 {c:g} 倍以上，兩項界限都沒有拿{'它' if m == 1 else '它們'}來定。" if spe
                else f"另有 {m} 批在這一項和一般批差 {c:g} 倍以上，沒有拿來定這項界限。")
    if info.get("capped"):
        out += "離群的批太多，界限不可靠。"
    if info.get("warn"):
        out += "界限主要由兩批撐起，可能偏鬆。" if info.get("second_also") else "界限主要由一批撐起，可能偏鬆。"
    return out


def _spe_note(model) -> str | None:
    """summary 的 spe_note（白話；存檔、工程細節與審查頁用，主畫面另有字）。數字讀 model.spe_limit_info_["settings"]。"""
    space = getattr(model, "spe_space_", "mspc")
    if space == "mspc":
        return None
    st = _settings(model)
    if space == "none":
        reason = getattr(model, "spe_reason_", None)
        if reason == "too_few":
            return f"建模用的批只有 {int(model.n_golden_)} 批（少於 {st['min_golden']} 批）：沒辦法留批出來校準界限，這項檢查不做。"
        if reason == "full":
            return "主成分全保留：指標之間的關係已含在整體距離裡，沒有剩下的部分可以另外比。"
        return ("有完全重複、或可由其他指標算出的指標（或建模用的批的變化全部落在保留下來的方向上）：這一部分的關係不檢查。")
    head = ("降維模型：指標之間的關係在原本的指標上看降維時丟掉的部分；界限用建模用的批輪流留出算（{way}）。" if space == "xstar"
            else "指標之間的關係的界限用建模用的批輪流留出算（{way}）。").format(way=_way(st))
    info = model.spe_limit_info_ or {}
    return head + _limit_tail(info, c=st["median_ratio"], m=len(getattr(model, "spe_limit_excluded_", ())), spe=True)


def _t2_note(model) -> str | None:
    """summary 的 t2_note（1.1 版起；同上）。"""
    space = getattr(model, "t2_space_", "mspc")
    if getattr(model, "algorithm_", ALGORITHM_V1) == ALGORITHM_V1:
        return None
    st = _settings(model)
    if space == "mspc":
        if getattr(model, "t2_reason_", None) == "no_spread":
            return "建模用的批在這一項幾乎完全一樣：指標整體離中心多遠的界限只能用建模用的批自己算。"
        return (f"建模用的批少於 {st['min_golden']} 批：指標整體離中心多遠的界限只能用建模用的批自己算，正常的新批也常被標出。")
    head = (f"降維模型：指標整體離中心多遠看保留下來的全部 {int(model.r_)} 個方向；界限用建模用的批輪流留出算（{_way(st)}）。"
            if space == "pca_r" else f"指標整體離中心多遠的界限用建模用的批輪流留出算（{_way(st)}）。")
    only = set(getattr(model, "t2_limit_excluded_", ())) - set(getattr(model, "spe_limit_excluded_", ()))
    return head + _limit_tail(model.t2_limit_info_ or {}, c=st["median_ratio"], m=len(only), spe=False)


def _rbc_pick(row, resid_dim: int) -> int | None:
    """SPE 重建貢獻（RBC）點名哪個指標：resid_dim < 2 → None；否則最大值 r₁ ≤ 0、或前兩名相對差 (r₁ − r₂)/r₁ ≤ RBC_TIE_TOL → None；
    其餘回最大的位置。score_batches 與 attribution.domain_exit_attribution 共用。"""
    r = np.asarray(row, dtype=float).ravel()
    if int(resid_dim) < 2 or len(r) < 2:
        return None
    srt = np.sort(r)[::-1]
    if not srt[0] > 0 or (srt[0] - srt[1]) / srt[0] <= RBC_TIE_TOL:
        return None
    return int(np.argmax(r))


def _plain(value):
    """summary 用：tuple 轉 list、numpy 純量轉 Python（dict 照層複製）。"""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    return value


def fit_batch_model(Xstar, y, *, columns=None, cells=None, config: Config = DEFAULT,
                    cv_fold_mode: str = "interleaved", make: Callable[[], Any] | None = None) -> BatchAvmModel:
    """以 golden 批的 (X*, y) 建映射模型 + CV+ 可信帶 + fresh X* MSPC（全部凍結）。

    Args:
        Xstar: (n_batches, p) 每批 [param×stat] 特徵（`batch_indicator_matrix` 數值欄）。
        y: (n_batches,) 每批量測（未量測 NaN；映射/CV+ 只用有限列）。
        columns: 欄名（RBC 歸因命名用）；None → f0..f{p-1}。
        cells: (n_batches,) 每批的 cell 標籤（如 machine_id）——給了就於 **build 時**跑池化
            同質性閘（設計 §8，WARN-only，結果存 ``homogeneity_`` 並進 score summary）；
            None＝不評（誠實 None，不偽造）。
        config: 全域超參。
        cv_fold_mode: CV+ 折法，原樣傳給 ``CVPlusConformal.fold_mode``：``"interleaved"``（預設，既有呼叫端
            逐位元不變）或 ``"time_block"``（依時間連續塊；列須依時間排序，新流程用，設計 §2.7）。
            G2 殘差監控的歷史基準（CV+ out-of-fold 殘差，``residual.py``）也跟著這個折法。P2-B1：兩項距離檢查的留出折也照它
            （``"time_block"`` 用依時間的連續塊，其他交錯）。
        make: F2，第⑦關採用的組指定的模型（``feature_select.model_factory`` 給的無參數工廠，點預測與 CV+ 每一折都用它）；None＝照
            批數與指標數選 PLS 或 GPR（和原本逐位相同）。

    P2-B1 另寫 ``algorithm_``、``spe_*``、``t2_*``、``golden_hint_``（見 ``BatchAvmModel``）：建模批 ≥
    ``config.batch_heldout_min_golden`` 時把建模批分 min(n, ``batch_heldout_folds``) 份輪流留出，降維時在原特徵空間（SPE）與保留的
    全部 r 個方向（T²）、沒降維時在 MSPC 的殘差與 k 個方向（k 固定用完整模型的）算留出值，經 ``_robust_limit``（U9 (a) 的 20 倍
    規則，T² 先排除 SPE 排掉的批）定界限。``mspc_`` 照舊算、照舊存（新模型不拿它的界限判，T² 建模批 < 5 時例外）。

    Raises:
        ValueError: 有效 (X*, y) 觀測 < 2，或剔除非有限欄後無可用欄，或 cv_fold_mode 不是上述兩者。
    """
    X = np.asarray(Xstar, dtype=float)
    y = np.asarray(y, dtype=float)
    n, p = X.shape
    cols = tuple(columns) if columns is not None else tuple(f"f{i}" for i in range(p))
    finite_col = np.isfinite(X).all(axis=0)
    kept_idx = tuple(int(i) for i in np.where(finite_col)[0])
    dropped = [cols[i] for i in range(p) if not finite_col[i]]
    if not kept_idx:
        raise ValueError("X* 剔除非有限欄後無可用欄")
    Xk = X[:, list(kept_idx)]
    pk = Xk.shape[1]

    # 映射（點預測）＋ CV+ 可信帶（批次尺度小 n 唯一路徑；工廠每折 fresh 實例）
    # F2：make 給了就用採用的那一組的模型（點預測與 CV+ 每一折同一個工廠）；None＝照規模選（同一個 lambda，逐位不變）
    factory = make if make is not None else (lambda: make_soft_sensor(config, n_samples=n, n_features=pk))
    ss = factory().fit(Xk, y)
    cv = CVPlusConformal(config, fold_mode=cv_fold_mode).fit(factory, Xk, y)

    # X* MSPC：highdim 預投影決策（比照 DQIxGate._fit_reduction；SVD 恆良定義）
    mean = Xk.mean(axis=0)
    std = Xk.std(axis=0) + 1e-9
    Xs = (Xk - mean) / std
    _, sv, vt = np.linalg.svd(Xs, full_matrices=False)
    ev = sv**2
    rank = effective_rank(ev, rtol=config.hd_rank_rtol)
    cum = np.cumsum(ev) / (ev.sum() + 1e-300)
    var_components = int(np.searchsorted(cum, config.pca_var_explained) + 1)
    need_reduce, r, degraded = reduction_plan(
        n, pk,
        rank=rank,
        var_components=var_components,
        min_n_over_p=config.hd_min_n_over_p,
        max_frac=config.hd_reduce_max_frac,
    )
    if degraded:
        warnings.warn(
            f"batch-AVM X* 高維變異匱乏（degraded）：golden 批數 n={n} 僅容降維至 r={r}，"
            f"達 pca_var_explained={config.pca_var_explained} 需 {var_components} 成分——"
            f"X* MSPC 可信度下降，請增加 golden 批數（Rule 12 誠實 surface）。",
            RuntimeWarning,
            stacklevel=2,
        )
    V = vt[:r].T if need_reduce else None
    Z = Xs @ V if need_reduce else Xk
    mspc = MSPCModel(config).fit(Z)

    m = BatchAvmModel(
        config=config,
        columns_=cols,
        kept_idx_=kept_idx,
        dropped_columns=dropped,
        mapping_kind=getattr(ss, "method", "gpr"),
        reduced_=bool(need_reduce),
        r_=int(r),
        degraded_=bool(degraded),
        n_golden_=n,
        cv_fold_mode_=cv_fold_mode,
    )
    m.ss_ = ss
    m.cv_ = cv
    m.mspc_ = mspc
    m.red_mean_ = mean if need_reduce else None
    m.red_std_ = std if need_reduce else None
    m.reduce_V_ = V
    kept_cols = [cols[i] for i in kept_idx]
    if cells is not None:
        m.homogeneity_ = golden_homogeneity_gate(Xk, cells, columns=kept_cols, config=config)
    # P2-B1：兩項距離檢查的留出界限（只在建模時算一次、存在模型上；施工圖 §3.2 第 4 點）
    m.algorithm_ = ALGORITHM
    settings = {"folds": int(min(n, config.batch_heldout_folds)),
                "fold_mode": "time_block" if cv_fold_mode == "time_block" else "interleaved",
                "min_golden": int(config.batch_heldout_min_golden), "median_ratio": float(config.batch_spe_outlier_median_ratio),
                "warn_gap": float(config.batch_limit_warn_gap), "alpha": float(config.mspc_alpha)}
    lim_kw = dict(alpha=config.mspc_alpha, median_ratio=config.batch_spe_outlier_median_ratio,
                  warn_gap=config.batch_limit_warn_gap)
    held_s = held_t = top = None
    if n >= config.batch_heldout_min_golden:
        folds = _fold_ids(n, cv_fold_mode, config)
        held_s, held_t, top = (_heldout_reduced(Xk, r, folds) if need_reduce else _heldout_unreduced(Xk, mspc.k_, folds))
    # 關係檢查（SPE）
    info_s = None
    if not need_reduce and mspc.k_ >= pk:
        m.spe_space_, m.spe_reason_ = "none", "full"             # 主成分全保留：T² 已是全空間的距離（施工圖 §3.11 (i)）
    elif held_s is None:
        m.spe_space_, m.spe_reason_ = "none", "too_few"          # 沒辦法留出（降維、沒降維一樣）
    else:
        info_s = _robust_limit(held_s, **lim_kw)
        if info_s["limit"] <= SPE_ZERO_TOL:
            m.spe_space_, m.spe_reason_ = "none", "no_residual"  # 完全重複或可由其他指標算出（審查 A 建議修 3）
        else:
            m.spe_space_ = "xstar" if need_reduce else "mspc_heldout"
            m.spe_lim_x_ = float(info_s["limit"])
            m.heldout_spe_ = tuple(float(v) for v in held_s)
            m.spe_limit_excluded_ = tuple(info_s["excluded"])
            m.golden_hint_ = _golden_hint(held_s, top, kept_cols, info_s, None if need_reduce else pk - mspc.k_)
    m.spe_limit_info_ = {**(info_s or {}), "settings": settings}
    # 整體距離（T²；使用者 2026-11-04 Q3 (a)）
    if held_t is None:
        m.t2_space_, m.t2_reason_ = "mspc", "too_few"            # 照舊：mspc_.t2 對 mspc_.t2_lim_
        m.t2_limit_info_ = {"settings": settings}
    else:
        pre = m.spe_limit_excluded_ if m.spe_space_ in ("xstar", "mspc_heldout") else ()
        info_t = _robust_limit(held_t, pre_excluded=pre, **lim_kw)
        if info_t["limit"] <= SPE_ZERO_TOL:                      # 建模批完全一樣時才會發生（NOT VERIFIED，施工圖 §10）
            m.t2_space_, m.t2_reason_ = "mspc", "no_spread"
        else:
            m.t2_space_ = "pca_r" if need_reduce else "mspc_heldout"
            m.t2_lim_x_ = float(info_t["limit"])
            m.heldout_t2_ = tuple(float(v) for v in held_t)
            m.t2_limit_excluded_ = tuple(info_t["excluded"])
            if need_reduce:
                m.t2_var_x_ = np.clip(sv[:r] ** 2 / (n - 1), EIG_FLOOR, None)
        m.t2_limit_info_ = {**info_t, "settings": settings}
    try:
        m.ad_ = fit_applicability(m, X, y)  # G3 正式 AD（leverage + Ŷ 範圍）
    except ValueError:
        m.ad_ = None  # golden y 範圍退化 → 誠實不建（不假評）
    return m


def score_batches(model: BatchAvmModel, Xstar) -> dict:
    """對每批 X* 算 Ŷ + CV+ 可信帶 + T²/SPE/GSI + 域旗標 +（未降維時）RBC top 歸因。

    Returns:
        dict：batches（yhat/band_lo/band_hi/t2/spe/gsi/t2_over/spe_over/anomaly/yhat_reliable/
        rbc_top/spe_available/leverage/leverage_full/leverage_over/yhat_in_range/g3_ad_*）、summary（t2_lim/spe_lim/band_kind/
        coverage_floor/cv_available/cv_fold_mode/mapping_kind/reduced/r/degraded/dropped_columns/n_golden/homogeneity/
        applicability/algorithm/spe_space/spe_reason/spe_note/spe_limit_info/spe_limit_excluded/golden_hint/rbc_available/
        t2_space/t2_reason/t2_note/t2_limit_info/t2_limit_excluded）、is_advisory=True。
        ``coverage_floor``＝CV+ 依建模批數與折數算的理論最壞底線（CV+ 不可用時 None）。
        ``t2``、``spe``、``t2_over``、``spe_over``、``anomaly`` 一律來自 ``model.domain()``（P2-B1：新模型＝只算有效的檢查；降維的
        新模型 ``t2`` 是保留的 r 個方向全部、``spe`` 在原特徵空間；SPE 不適用時 ``spe`` 是 NaN、``spe_available`` 假）；summary 的
        ``t2_lim``、``spe_lim`` 是 ``domain()`` 實際用的界限（SPE 不適用時 inf，存檔變 null）。``yhat_reliable``＝not anomaly。
        ``rbc_top`` 只在沒降維、關係檢查有做（``spe_available``）、這批 T² 或 SPE 超限、殘差空間 ≥ 2 維、RBC 前兩名分得開時才有值
        （顯示規則，新舊模型都套；``rbc_available`` 同一組條件，少了「這批超限」與「分得開」）。
    """
    d = model.domain(Xstar)
    Xk, Z = d["Xk"], d["Z"]
    t2, spe, t2_over, spe_over, anomaly = d["t2"], d["spe"], d["t2_over"], d["spe_over"], d["anomaly"]
    gsi = model.mspc_.gsi(Z)
    yhat = np.asarray(model.ss_.predict(Xk), dtype=float).ravel()
    if model.cv_.available:
        lo, hi = model.cv_.predict_interval(Xk)
    else:
        lo = hi = None
    # 修正回合 1 R7（V1 建議；主代理擇定，與施工圖 §3.2 第 6 點不同：多「關係檢查有做」一個條件）：no_residual 而殘差仍 ≥ 2 維時
    # （例如兩組完全重複的指標），RBC 是浮點雜訊，會點名沒事的指標；這個值會存進 report.json
    rbc_all = model.mspc_.rbc_spe(Xk) if (model.reduce_V_ is None and d["spe_available"]) else None
    ms: Any = model.mspc_
    resid_dim = len(model.kept_idx_) - int(ms.k_) if model.reduce_V_ is None else 0   # 殘差空間的維度（RBC 分不分得開）
    kept_cols = [model.columns_[i] for i in model.kept_idx_]
    ad_res = d["ad_res"]  # G3 正式 AD（leverage + Ŷ 範圍；domain() 已算，不再呼叫一次）
    ad_batches = ad_res["per_batch"] if ad_res is not None else [None] * len(Xk)

    batches = []
    for i in range(len(Xk)):
        rbc_top = None
        if rbc_all is not None and bool(t2_over[i] or spe_over[i]):
            j = _rbc_pick(rbc_all[i], resid_dim)
            rbc_top = kept_cols[j] if j is not None else None
        adb = ad_batches[i] or {}
        batches.append({
            "yhat": float(yhat[i]),
            "band_lo": float(lo[i]) if lo is not None else None,
            "band_hi": float(hi[i]) if hi is not None else None,
            "t2": float(t2[i]),
            "spe": float(spe[i]),
            "spe_available": bool(d["spe_available"]),
            "gsi": float(gsi[i]),
            "t2_over": bool(t2_over[i]),
            "spe_over": bool(spe_over[i]),
            "anomaly": bool(anomaly[i]),
            "yhat_reliable": bool(not anomaly[i]),
            "rbc_top": rbc_top,
            # G3 正式 AD（leverage + Ŷ 範圍；ad_ 無則 None）。leverage_full、leverage_over：P2-B1 2.1 版（PLS both 時
            # leverage＝潛在空間、leverage_full＝全空間、leverage_over＝兩個任一超限）
            "leverage": adb.get("leverage"),
            "leverage_full": adb.get("leverage_full"),
            "leverage_over": adb.get("leverage_over"),
            "yhat_in_range": adb.get("yhat_in_range"),
            "g3_ad_alarm": adb.get("g3_alarm"),
            "g3_ad_top": adb.get("top_param"),
            "g3_ad_reason": adb.get("reason"),
        })
    hint = getattr(model, "golden_hint_", None)
    spe_info = getattr(model, "spe_limit_info_", None)
    t2_info = getattr(model, "t2_limit_info_", None)
    summary = {
        "t2_lim": float(d["t2_lim"]),
        "spe_lim": float(d["spe_lim"]),
        "band_kind": model.cv_.band_kind if model.cv_.available else None,
        "coverage_floor": float(model.cv_.coverage_floor) if model.cv_.available else None,
        "cv_available": bool(model.cv_.available),
        "cv_fold_mode": getattr(model, "cv_fold_mode_", "interleaved"),  # 舊模型檔沒有 → 原行為 interleaved
        "mapping_kind": model.mapping_kind,
        "reduced": bool(model.reduced_),
        "r": int(model.r_),
        "degraded": bool(model.degraded_),
        "dropped_columns": list(model.dropped_columns),
        "n_golden": int(model.n_golden_),
        "homogeneity": model.homogeneity_,  # 池化同質性閘（None＝fit 未給 cells，不評不偽造）
        "applicability": ad_res["summary"] if ad_res is not None else None,  # G3 正式 AD（None＝y 範圍退化）
        # P2-B1（施工圖 §3.2 第 6 點、§4.2；全部 Python 純量／list／dict）
        "algorithm": getattr(model, "algorithm_", ALGORITHM_V1),
        "spe_space": getattr(model, "spe_space_", "mspc"),
        "spe_reason": getattr(model, "spe_reason_", None),
        "spe_note": _spe_note(model),
        "spe_limit_info": _plain(spe_info) if spe_info is not None else None,
        "spe_limit_excluded": list(getattr(model, "spe_limit_excluded_", ())),
        "golden_hint": dict(hint) if hint is not None else None,
        "rbc_available": bool(model.reduce_V_ is None and d["spe_available"] and resid_dim >= 2),
        "t2_space": getattr(model, "t2_space_", "mspc"),
        "t2_reason": getattr(model, "t2_reason_", None),
        "t2_note": _t2_note(model),
        "t2_limit_info": _plain(t2_info) if t2_info is not None else None,
        "t2_limit_excluded": list(getattr(model, "t2_limit_excluded_", ())),
    }
    return {"batches": batches, "summary": summary, "is_advisory": True}
