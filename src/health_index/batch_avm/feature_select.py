"""精靈第⑦⑧關的評分零件（設計 docs/handoff/designs/analyst_flow/design_v1.md §2.6、§2.7）。

AF1 先做兩個基準（``baselines``）。AF5a 加第⑦關最小版：前處理（``preprocess``）、參數與化驗值的關係表
（``univariate_table``、``stable_null``）、統一的 RMSE／R²（``rmse_r2``）、依時間 5 塊／交錯／依月份分組的成績
（``time_cv``、``interleaved_cv``、``month_group_cv``）與一組指標的成績表（``score_feature_set``）。AF5b 加完整版：
前處理標「疑似重複」、「前後期同向」判法改成框兩段以上時前後半各半自扣、整體結論看最強的指標有沒有高過完全無關時的
T0（設計 §2.6「AF5b 擇定」）；PCA 代表參數（``select_pca``）、逐步迴歸（``select_stepwise``）、每一輪只看其他塊重挑的
巢狀評分（``nested_time_cv``、``score_selection``、``score_groups``）、穩定度（``selection_stability``、``block_wins``）
與推薦（``recommend``）。依時間的折一律用 ``validation/time_folds.py``（不寫第三套切法）；兩批共不共用製程列用
``lab_batches.shares_rows``（和分割點同一個函式）。AF6 加第⑧關的判斷（施工圖 W3b §3.2）：結論（``skill_verdict``）、
「前一批化驗值」的序列（``holdout_sequence``）與驗證批上的成績（``holdout_skill``）、可信範圍實際蓋住幾成（``band_coverage``）、
每個指標偏離建模資料多少（``deviation_rank``）；第⑧關只把**驗證用的批**的預測值與化驗值交給這幾個函式，建模仍只用建模用的批。
F1（試點回報 R-26、R-30 第 2 點）：結論多一道 R² 門檻（``r2_passes``）與新結論 ``level_only``、F1 之前存的結論的換算
（``current_status``、``upgrade_verdict``）、預測值的高低起伏與相關（``prediction_spread``）；``time_cv`` 多回「各塊自己比的 R²」
（``r2_within``），第⑦關推薦 (a) 看它；和門檻比的 R² 的印法（``r2_side_text``）。
F2（試點回報 R-30 第 1 點；施工圖 specs/F2.md 2.2 版）：第⑦關多兩組——「成分迴歸（看化驗值）」（PLS）與「係數縮小（全部一起用）」
（Ridge），都用「全部」那一組的指標；成分數、縮小強度只用給的批、依時間 5 塊挑（``tune_model``），外層每一輪也只用那一輪建模用的批
重挑（``_Tuned``、``score_tuned``，巢狀）；建模時用同一個工廠（``model_factory``）。候選清單（R-30 第 3 點）在精靈做：清單裡的指標
照樣交給 ``score_groups``。推薦多三條規則：挑到最大縮小強度的係數縮小不列入推薦（``shrunk``）；列入推薦的組裡沒有一組三條都符合時
預設用主表的成分迴歸（使用者 2026-11-18 裁決 §12 第 1 題 (d)；``kind``＝"pls_default"），它算不出成績、或依時間的誤差超過照舊那一組
``config.recommend_pls_default_max_ratio`` 倍時照舊；``only_c``＝成績、穩定都符合、只差 (c)、不是這次推薦的組。

**呼叫端只能給「建模用的批」**（設計 §2.6：前處理、關係表、評分都只用建模用的批；驗證批的化驗值流進任何一步，第⑧關的
驗證就不公正）。本模組不知道哪些是驗證批，精靈（``frontend/batch_wizard.py``）負責只切出建模用的那幾列；列依取樣時間排序。

兩個最簡單的猜法，模型要贏過才算有預測力（設計 §2.7，K5）：
- **前一批化驗值**：每一批猜「依時間的上一批」的實測值。第⑦關（依時間 5 塊）上一批可以在別的塊；
  第⑧關驗證期第一批的上一批是最後一個建模批。最早那一批沒有上一批 → NaN，呼叫端模型與基準都不算它。
- **全期平均**：只用指定的批（第⑦關＝其他 4 塊；第⑧關＝建模批）的平均；不得含要猜的批（含了＝看到答案）。
為何兩個都要比：化驗值前後批相關 ρ₁ < 0.5 時，「前一批」的均方誤差 2(1−ρ₁)σ² 比全期平均的 σ² 還大，
只贏它不代表模型有用；ρ₁ 大時反過來（審查 A 複驗 A2-S-Ŷ）。

確定性（Rule 5）：numpy／scipy（等級、t 分布）與既有的軟測量，無亂數（「完全無關時」用循環平移，不抽樣；PCA 用 SVD、逐步
迴歸用最小平方，同分依 p 值再依欄序）。逐步迴歸的 p 值自己用 numpy／scipy 算（設計 §2.6：不引入額外的統計套件），假設批與批
獨立——相鄰批相依時會偏樂觀，所以只用依時間的成績裁判。隔離：本模組屬 batch_avm 套件——主告警路徑不得 import。
"""

from __future__ import annotations

import dataclasses
import math
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any, Callable

import numpy as np
from scipy.stats import rankdata
from scipy.stats import t as t_dist

from ..config import DEFAULT, Config
from ..detectors.soft_sensor import PLSSoftSensor, make_soft_sensor
from ..validation.time_folds import time_block_folds
from .applicability import _param_of
from .lab_batches import shares_rows
from .mapping import RidgeSensor, ridge_predictions

NEAR_CONSTANT_STD = 1e-9  # 前處理：標準差小於這個值的指標當成幾乎不變（設計 §2.6）
# 「穩定」的門檻比較容許的浮點誤差（AF5a 修正回合 F6）：批數少時等級相關常常剛好等於門檻（例如 5 批時 0.2），算出來卻是
# 0.19999999999999998；不容許就被判成不到。批數在幾千批以內時，等級相關相鄰兩個可能值的差遠大於 1e-12（沒有同值時約 6÷n³）
RHO_TOL = 1e-12
MIN_HALF = 5              # 關係表：前後兩半各至少幾批才判「穩定」（實作者擇定，待主代理確認：更少時等級相關幾乎是雜訊）
TOP_N = 10                # 前後半排行的「前 10 名重疊」（設計 §2.6）
K_FOLDS = 5               # 依時間 5 塊、交錯 5 折、依月份 5 組（設計 §2.6）
MIN_PER_FOLD = 2          # 每一塊至少幾批：依時間 5 塊時至少 10 批才算成績（實作者擇定，待主代理確認）
# 逐步迴歸：候選指標和已選的指標幾乎共線（扣掉已選的之後剩下的平方和不到原本的這個比例）就不能進來（係數算不準；AF5b 實作者擇定）
STEP_COLLINEAR = 1e-10
GROUP_ORDER = ("pca", "stepwise", "pls", "ridge", "cand_pca", "cand_stepwise", "cand_pls", "cand_ridge", "cand_all", "expert", "all")
# 推薦同分時的順序（設計 §2.6 K4：挑參數的組在前、全部在最後；F2：PLS、Ridge 排在挑參數的組後面，候選清單的同名組接著，固定組最後）
SELECTED_GROUPS = ("pca", "stepwise", "cand_pca", "cand_stepwise")   # 資料驅動挑指標的組（畫面列「…挑了：」）
TUNED_KINDS = ("pls", "ridge")      # F2：第⑦關挑過值的模型種類（成分迴歸、係數縮小）
TUNED_GROUPS = ("pls", "ridge", "cand_pls", "cand_ridge")            # F2：帶 tuned 的組（只有算得出成績時才能採用）
RIDGE_GRID = tuple(float(10.0 ** e) for e in np.arange(-3.0, 3.0 + 1e-9, 0.5))   # F2：縮小強度 g 的候選（13 個，1e−3～1e3，
                                                                                 # 半個 10 倍一格）；λ＝g × 建模批數（撰寫者擇定，§11 第 1 件）
TUNED_FLAT_TEXT = ("依時間 5 塊裡，拿掉其中一塊後，這些指標在剩下的批裡全都幾乎不變，找不到成分，所以這一組不算成績、不能用來建模。")
TUNED_FAILED_TEXT = "這一組這次算不出成績（計算時出錯；其他組不受影響）。"
# F2 驗證者 2（主代理裁決）：成分迴歸的「離建模資料太遠」在成分上看、降維後照樣有效，只有它超限的批下鑽寫得出參數，所以寫「常常指不出」
PLS_DEFAULT_REASON = ("列入推薦的組裡沒有一組三條都符合，預設先用成分迴歸：它用「全部」那一組的指標，找成分時會看化驗值。這不代表它"
                      "有預測力，準不準以第⑧關為準；它的指標比建模用批數的一半多時，製程指標偏移檢查會先降維，下鑽時常常指不出是哪個參數。")
PLS_DEFAULT_SKIP_TEXT = "成分迴歸這次依時間的誤差超過{ref}的 {k:g} 倍，所以預設不用它；"   # F2 (d)：擋下時接在照舊的理由前面

Factory = Callable[[], Any]  # 無參數 → 還沒 fit 的模型（有 fit(X, y)、predict(X)），每一折一個新的
Selector = Callable[[np.ndarray, np.ndarray], Any]  # (建模批的指標, 化驗值) → 挑到的欄位置（巢狀評分每一輪呼叫一次）


def _positions(name: str, idx, n: int) -> np.ndarray:
    """把索引轉成 0..n−1 的整數位置；布林遮罩、非整數型別、越界或負數一律 ValueError（不靜默轉型）。"""
    raw = np.asarray(idx)
    if raw.dtype == bool:
        raise ValueError(f"{name} 是布林遮罩：請給整數位置（布林轉成整數會變成位置 1／0，拿錯批）")
    if raw.size and not np.issubdtype(raw.dtype, np.integer):
        raise ValueError(f"{name} 必須是整數位置（收到 {raw.dtype}；硬轉成整數可能拿錯批，例如浮點數會被截斷）")
    pos = raw.astype(int).ravel()
    if pos.size and (int(pos.min()) < 0 or int(pos.max()) >= n):
        raise ValueError(f"{name} 超出範圍（應在 0～{n - 1}）")
    return pos


def baselines(y, eval_idx, mean_idx) -> dict[str, np.ndarray]:
    """兩個基準對 ``eval_idx`` 各批的預測值：前一批化驗值、全期平均。

    Args:
        y: (n,) 依時間排好的每批化驗值（建模與考題的批都在內；上一批＝陣列裡的前一個）。全部要有限。
        eval_idx: 要猜的批在 ``y`` 裡的位置。
        mean_idx: 「全期平均」用來算平均的批的位置（第⑦關＝其他 4 塊、第⑧關＝建模批）；不得與
            ``eval_idx`` 重疊。

    Returns:
        ``{"last_value": 每個要猜的批猜上一批的實測值（位置 0 沒有上一批 → NaN）,
        "mean": 每個要猜的批猜 mean_idx 那些批的平均}``，順序同 ``eval_idx``。

    Raises:
        ValueError: y 含非有限值（沒量到的化驗值不能當基準）；索引是布林遮罩或非整數型別（轉成整數時
            True/False 會變成位置 1／0、浮點數會被截斷，靜默拿錯批）；索引越界或為負（numpy 會把負索引當成
            從尾端算，拿到錯的批）；mean_idx 為空；mean_idx 含要猜的批（基準偷看到答案）。
    """
    yv = np.asarray(y, dtype=float).ravel()
    if not np.isfinite(yv).all():
        raise ValueError("化驗值含非有限值：基準只能用實際量到的值（先拿掉沒有化驗值的批）")
    n = len(yv)
    ev = _positions("eval_idx", eval_idx, n)
    mi = _positions("mean_idx", mean_idx, n)
    if mi.size == 0:
        raise ValueError("mean_idx 是空的：全期平均沒有批可算")
    if np.intersect1d(ev, mi).size:
        raise ValueError("mean_idx 含要猜的批：全期平均會看到答案")
    last = np.full(ev.shape, np.nan)
    has_prev = ev >= 1
    last[has_prev] = yv[ev[has_prev] - 1]
    return {"last_value": last, "mean": np.full(ev.shape, float(yv[mi].mean()))}


# ---------------------------------------------------------------- AF5a：輸入檢查


def _matrix(X, columns) -> np.ndarray:
    """X（批 × 指標）與欄名對得上；至少 1 批（不靜默接受空的或形狀不對的輸入）。"""
    Xa = np.asarray(X, dtype=float)
    cols = list(columns)
    if Xa.ndim != 2 or Xa.shape[1] != len(cols) or Xa.shape[0] < 1:
        raise ValueError(f"X 的形狀 {Xa.shape} 和 {len(cols)} 個欄名對不上（要 批數 × 指標數，至少 1 批）")
    if len(set(cols)) != len(cols):
        raise ValueError("欄名重複：同一個指標出現兩次")
    return Xa


def _labs(y, n: int) -> np.ndarray:
    """每批的化驗值：長度要等於批數、全部要有限（建模用的批都是有量到值的例行化驗；有缺就是呼叫端拿錯批）。"""
    yv = np.asarray(y, dtype=float).ravel()
    if yv.size != n:
        raise ValueError(f"化驗值有 {yv.size} 筆，批有 {n} 批：對不上")
    if not np.isfinite(yv).all():
        raise ValueError("化驗值含非有限值：建模用的批應該都有量到的化驗值")
    return yv


def _segment_index(segments, n: int) -> np.ndarray:
    """每批屬於哪一段 → 0..段數−1 的整數（None＝整份一段）。"""
    if segments is None:
        return np.zeros(n, dtype=int)
    seg = np.asarray(segments)
    if seg.shape != (n,):
        raise ValueError(f"段的標籤有 {seg.size} 個，批有 {n} 批：對不上")
    return np.unique(seg, return_inverse=True)[1].astype(int).ravel()


# ---------------------------------------------------------------- AF5a：前處理


def preprocess(X, columns, *, config: Config = DEFAULT) -> dict:
    """前處理（設計 §2.6「計算」第 1 點；只給建模用的批）：去掉含非有限值的指標（例如變異係數遇到平均接近 0）與幾乎不變的
    指標（標準差 < ``NEAR_CONSTANT_STD``）。兩者都算不出等級相關，也沒有資訊可以進模型（PLS 遇到全常數還會丟錯）。

    AF5b：留下的指標兩兩 |相關|（Pearson）≥ ``config.select_dup_min_abs_r``（0.999）的標「疑似重複」：依欄序，和前面**留下來
    當代表的**任一個指標相關到這麼高，就記成那一個的複本（反過來的複本、負相關也算：同一個訊號）。自動挑選（全部、PCA 代表參數、
    逐步迴歸）只用 ``auto``（欄序在前的代表）；疑似重複只標示、不刪，使用者可以在專家組加回（R-07 原則，設計 §2.6 第 3 點）。
    資料品質旗標的「疑似重複訊號」（原始點位層級）要等 D6，和這裡分開。

    Returns:
        ``{"kept": 留下的欄名（原順序）, "dropped": {欄名: "nonfinite" | "constant"}, "duplicates": {欄名: {"of": 代表的欄名,
        "r": 相關}}, "auto": kept 裡不是疑似重複的（原順序）}``。
    """
    Xa = _matrix(X, columns)
    cols = list(columns)
    finite = np.isfinite(Xa).all(axis=0)
    kept: list = []
    dropped: dict = {}
    for j, col in enumerate(cols):
        if not finite[j]:
            dropped[col] = "nonfinite"
        elif float(np.std(Xa[:, j])) < NEAR_CONSTANT_STD:
            dropped[col] = "constant"
        else:
            kept.append(col)
    duplicates: dict = {}
    if len(kept) > 1:
        pos = [cols.index(c) for c in kept]
        Z = Xa[:, pos] - Xa[:, pos].mean(axis=0)
        Z = Z / np.sqrt((Z * Z).sum(axis=0))
        C = np.clip(Z.T @ Z, -1.0, 1.0)
        thr = float(config.select_dup_min_abs_r)
        reps: list = []  # 留下來當代表的（在 kept 裡的位置）
        for j in range(len(kept)):
            hit = next((i for i in reps if abs(C[i, j]) >= thr), None)
            if hit is None:
                reps.append(j)
            else:
                duplicates[kept[j]] = {"of": kept[hit], "r": float(C[hit, j])}
    return {"kept": kept, "dropped": dropped, "duplicates": duplicates,
            "auto": [c for c in kept if c not in duplicates]}


# ---------------------------------------------------------------- AF5a：關係表（等級相關與「穩定」）


def _rank_unit(A: np.ndarray) -> np.ndarray:
    """每欄的平均等級（同值取平均）減去平均、除以長度：兩欄的內積就是等級相關（Spearman，同值照平均等級算，和
    ``scipy.stats.spearmanr`` 同義）。整欄同值（或只有 1 批）→ NaN。A：(n, p)。"""
    A = np.asarray(A, dtype=float)
    if A.shape[0] == 0:
        return np.full(A.shape, np.nan)
    R = rankdata(A, axis=0)
    R = R - R.mean(axis=0, keepdims=True)
    norm = np.sqrt((R * R).sum(axis=0))
    Z = np.full(R.shape, np.nan)
    ok = norm > 0
    Z[:, ok] = R[:, ok] / norm[ok]
    return Z


def _rho(Z: np.ndarray, y: np.ndarray) -> np.ndarray:
    """每個指標（Z 已轉成 ``_rank_unit``）和 y 的等級相關；y 整段同值時全部 NaN。"""
    return np.clip(Z.T @ _rank_unit(y[:, None])[:, 0], -1.0, 1.0)


def _demean(V: np.ndarray, seg: np.ndarray) -> np.ndarray:
    """各段減掉自己的平均（設計 §2.6「扣掉各段平均」）。"""
    out = np.array(V, dtype=float, copy=True)
    for s in np.unique(seg):
        m = seg == s
        out[m] = out[m] - out[m].mean(axis=0)
    return out


def _parts(X: np.ndarray, seg: np.ndarray) -> tuple:
    """「前後期同向」（AF5a 叫「穩定」）判法裡跟化驗值無關的部分先算好（平移化驗值時指標與段都不動）：前半、後半、扣各段平均後
    的指標等級。

    AF5b 擇定（設計 §2.6 第 1 點）：兩段以上時「各半自扣」——前半期只用前半期的批、每一段減掉它在前半期裡的平均（後半期同理）；
    段與段的水準差很大時，用原值算的前後半會被「是哪一段」主導，蓋掉段內真正的關係。不採「先扣全期段平均再切兩半」：中間那一段
    有漂移時，前半會用到後半的批（整段的平均），兩半不再是兩次獨立的檢查。只有一段（沒框或只框一段）時照 AF5a 用原值，**另寫
    分支、不靠減常數**：減常數在數學上不改等級，浮點數卻可能把相近的值變成同一個數。"""
    h = X.shape[0] // 2
    within = bool(seg.size) and int(seg.max()) >= 1
    if within:
        z1, z2 = _rank_unit(_demean(X[:h], seg[:h])), _rank_unit(_demean(X[h:], seg[h:]))
    else:
        z1, z2 = _rank_unit(X[:h]), _rank_unit(X[h:])
    return h, seg, within, z1, z2, _rank_unit(_demean(X, seg))


def _three(parts: tuple, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    h, seg, within, z1, z2, zd = parts
    if within:
        return _rho(z1, _demean(y[:h], seg[:h])), _rho(z2, _demean(y[h:], seg[h:])), _rho(zd, _demean(y, seg))
    return _rho(z1, y[:h]), _rho(z2, y[h:]), _rho(zd, _demean(y, seg))


def _stable(r1: np.ndarray, r2: np.ndarray, rd: np.ndarray, thr: float) -> np.ndarray:
    """「前後期同向」三條都要符合（設計 §2.6，審查 A S5）：前後半同號、兩半的 |等級相關| 都 ≥ thr、扣各段平均後仍同號而且 ≥ thr。
    算不出來的（NaN）一律不同向。剛好等於 thr 也算（容許 ``RHO_TOL`` 的浮點誤差）。"""
    s = np.sign(r1)
    ok = np.isfinite(r1) & np.isfinite(r2) & np.isfinite(rd) & (s != 0)
    lo = thr - RHO_TOL
    with np.errstate(invalid="ignore"):
        return ok & (np.sign(r2) == s) & (np.sign(rd) == s) & (np.abs(r1) >= lo) & (np.abs(r2) >= lo) & (np.abs(rd) >= lo)


def _strength(r1: np.ndarray, r2: np.ndarray, rd: np.ndarray) -> np.ndarray:
    """「同向強度」（設計 §2.6 AF5b 擇定第 2 點）：前半、後半、全期扣段平均後三個等級相關裡最小的絕對值；三個不同號（或有算不出、
    是 0 的）時算 0。"""
    s = np.sign(r1)
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(r1) & np.isfinite(r2) & np.isfinite(rd) & (s != 0) & (np.sign(r2) == s) & (np.sign(rd) == s)
        low = np.minimum(np.minimum(np.abs(r1), np.abs(r2)), np.abs(rd))
    return np.where(ok, low, 0.0)


def _num(v) -> float | None:
    return float(v) if np.isfinite(v) else None


def stable_null(X, y, *, segments=None, config: Config = DEFAULT) -> dict:
    """「完全無關時」的對照（設計 §2.6，審查 A 複驗 A2-S-null；AF5b 擇定第 2 點）：把化驗值的**原值**整串循環平移
    ``config.rank_null_shifts`` 次（第 j 次移 ⌊j × n ÷ (次數+1)⌋ 批；19 次時每次多移 n/20 批），每次照同一判法（兩段以上時
    同樣各半自扣）數一次判同向的個數，並記下所有指標（不只判同向的）裡最高的同向強度。平移保留化驗值前後批的相關、只打斷它和
    指標的對應；指標與段不動。平移用原值、不用扣段平均後的值：後者在段內有沒框到的換段時誤判會到 9.5%～33%。確定性、不用亂數。
    批數少時不重複、不為 0 的平移不到那麼多種，只用有的那幾種。

    Returns:
        ``{"shifts": 平移幾批, "counts": 每次判同向的個數, "max": M, "mean": m（個數只當參考）, "strengths": 每次最高的同向
        強度, "t0": T0＝其中最高的（整體結論看這個）}``；沒有平移時 max、mean、t0 為 None。
    """
    Xa = np.asarray(X, dtype=float)
    yv = _labs(y, Xa.shape[0])
    n = yv.size
    times = int(config.rank_null_shifts)
    shifts = sorted({(j * n) // (times + 1) for j in range(1, times + 1)} - {0})
    parts = _parts(Xa, _segment_index(segments, n))
    thr = float(config.rank_stable_min_abs_rho)
    counts: list = []
    tops: list = []
    for s in shifts:
        r = _three(parts, np.roll(yv, s))
        counts.append(int(_stable(*r, thr).sum()))
        tops.append(float(_strength(*r).max()) if Xa.shape[1] else 0.0)
    return {"shifts": shifts, "counts": counts, "max": max(counts) if counts else None,
            "mean": float(np.mean(counts)) if counts else None, "strengths": tops, "t0": max(tops) if tops else None}


def _agreement(r1: np.ndarray, r2: np.ndarray) -> tuple:
    """前後半排行的一致度（|等級相關| 的排名再取一次等級相關）與前 TOP_N 名重疊幾個（同分依欄序）；只看兩半都算得出的指標。"""
    idx = np.flatnonzero(np.isfinite(r1) & np.isfinite(r2))
    if idx.size == 0:
        return None, 0, None
    a1, a2 = np.abs(r1[idx]), np.abs(r2[idx])
    agree = None
    if idx.size >= 3:
        agree = _num(float(_rho(_rank_unit(a1[:, None]), a2)[0]))
    top = min(TOP_N, int(idx.size))
    t1 = set(idx[np.lexsort((idx, -a1))[:top]].tolist())
    t2 = set(idx[np.lexsort((idx, -a2))[:top]].tolist())
    return agree, top, len(t1 & t2)


def univariate_table(X, y, columns, *, segments=None, config: Config = DEFAULT) -> dict:
    """參數與化驗值的關係表（設計 §2.6 第 1 點；試用回報 R-22 的 1、2、5 項）：每個指標的等級相關（全期、前半、後半、扣各段
    平均後）、「前後期同向」（AF5a 叫「穩定」）與同向強度，加上「完全無關時」的對照（``stable_null``）與前後半排行的一致度、
    前 10 名重疊（兩段以上時用各半自扣後的前後半）。

    整體結論（AF5b 擇定第 2 點）：有指標判同向、而且同向強度**高過** T0（嚴格大於，容許 ``RHO_TOL`` 的浮點誤差：相等不算；AF5b
    修正回合 2）才算「有」（``beats_t0``），列出是哪幾個（``strong``，同向強度由大到小、同分依欄序）。「同向 k 個、完全無關時最多
    M 個」照樣回（``exceeds_null``＝k > M），只當參考。

    Args:
        X: (n, p) 建模用的批的指標（依取樣時間排序；先過 ``preprocess``）。
        y: (n,) 化驗值。
        columns: p 個欄名（``P12__mean`` 這種）。
        segments: (n,) 每批屬於哪一段（第②關的建模區間）；None＝整份一段（扣段平均就等於全期）。

    Returns:
        dict：rows（每個指標一列：column、n、rho、rho_first、rho_second、rho_demeaned〔算不出的為 None〕、stable、strength）、
        n、n_first、n_second、n_segments、within（兩段以上、前後半各半自扣）、available（前後兩半各至少 ``MIN_HALF`` 批才判）、
        k（同向幾個）、null（``stable_null``）、exceeds_null（k > M，參考；不判時 None）、t0、max_strength、strong、beats_t0
        （不判時 None）、agreement、top_n、top_overlap、min_abs_rho。
    """
    Xa = _matrix(X, columns)
    n = Xa.shape[0]
    yv = _labs(y, n)
    seg = _segment_index(segments, n)
    thr = float(config.rank_stable_min_abs_rho)
    full = _rho(_rank_unit(Xa), yv)
    parts = _parts(Xa, seg)
    r1, r2, rd = _three(parts, yv)
    h = parts[0]
    available = h >= MIN_HALF and n - h >= MIN_HALF
    stable = _stable(r1, r2, rd, thr) if available else np.zeros(Xa.shape[1], dtype=bool)
    strength = _strength(r1, r2, rd)
    rows = [{"column": str(c), "n": int(n), "rho": _num(full[j]), "rho_first": _num(r1[j]), "rho_second": _num(r2[j]),
             "rho_demeaned": _num(rd[j]), "stable": bool(stable[j]), "strength": float(strength[j])}
            for j, c in enumerate(columns)]
    null = (stable_null(Xa, yv, segments=seg, config=config) if available
            else {"shifts": [], "counts": [], "max": None, "mean": None, "strengths": [], "t0": None})
    k = int(stable.sum())
    t0 = null["t0"]
    strong: list = []
    if t0 is not None:
        order = np.lexsort((np.arange(Xa.shape[1]), -strength))
        # 「高過」容許 RHO_TOL（AF5b 修正回合 2，同 AF5a 修正回合 F6 的 0.2 門檻）：數學上相等的兩個數，浮點可能差最後一位（程式複驗：
        # 10 批、60 個指標時最強的 0.9、T0 0.8999999999999999），相等不算高過
        strong = [str(columns[j]) for j in order if stable[j] and strength[j] > t0 + RHO_TOL]
    agree, top, overlap = _agreement(r1, r2)
    return {"rows": rows, "n": int(n), "n_first": int(h), "n_second": int(n - h), "n_segments": int(seg.max()) + 1,
            "within": bool(parts[2]), "available": bool(available), "k": k, "null": null,
            "exceeds_null": None if null["max"] is None else bool(k > null["max"]),
            "t0": t0, "max_strength": float(strength.max()) if strength.size else None, "strong": strong,
            "beats_t0": None if t0 is None else bool(strong),
            "agreement": agree, "top_n": int(top), "top_overlap": overlap, "min_abs_rho": thr}


# ---------------------------------------------------------------- AF5a：成績（依時間 5 塊、交錯、依月份）


def rmse_r2(y_true, y_pred) -> dict:
    """RMSE（原單位）與 R²（設計 §2.6「R² 統一一種」K5）：R²＝1 − Σ(y−ŷ)² ÷ Σ(y−ȳ)²，ȳ＝這次被評估的批自己的平均；模型與兩個
    基準用同一組被評估的批，所以是同一個分母。被評估的化驗值全部一樣時分母是 0 → r2 為 None。第⑧關、審查頁也用這個函式。

    Raises:
        ValueError: 長度不同、空的、或含非有限值（沒有預測值的批不能默默略過）。
    """
    yt = np.asarray(y_true, dtype=float).ravel()
    yp = np.asarray(y_pred, dtype=float).ravel()
    if yt.shape != yp.shape or yt.size == 0:
        raise ValueError("實測與預測的筆數不同或是空的")
    if not (np.isfinite(yt).all() and np.isfinite(yp).all()):
        raise ValueError("實測或預測含非有限值")
    sse = float(((yt - yp) ** 2).sum())
    sst = float(((yt - yt.mean()) ** 2).sum())
    return {"rmse": float(np.sqrt(sse / yt.size)), "r2": None if sst <= 0 else 1.0 - sse / sst, "n": int(yt.size)}


def _default_make(config: Config, n: int, p: int) -> Factory:
    """和正式模型（``mapping.fit_batch_model``）同一個選法：照全部建模用的批數與指標數選 PLS 或 GPR，每一折都用這一種。"""
    return lambda: make_soft_sensor(config, n_samples=n, n_features=p)


def _checked(X, y, spans) -> tuple:
    Xa = np.asarray(X, dtype=float)
    if Xa.ndim != 2 or Xa.shape[0] < 1:
        raise ValueError(f"X 的形狀 {Xa.shape} 不對（要 批數 × 指標數）")
    if not np.isfinite(Xa).all():
        raise ValueError("指標含非有限值：先做前處理（preprocess）")
    yv = _labs(y, Xa.shape[0])
    if spans is not None and len(spans) != yv.size:
        raise ValueError(f"列範圍有 {len(spans)} 個，批有 {yv.size} 批：對不上")
    return Xa, yv


class _FoldTooSmall(ValueError):
    """有一折能用來建模的批不到 2 批（依月份分組時某個月幾乎包下全部的批，就會這樣）。"""


def _fold_predictions(X, y, folds, *, spans, make: Factory, on_fit, select: Selector | None = None,
                      picks: list | None = None) -> tuple:
    """每一折輪流當考題、用其他折建模猜它；給了 ``spans``（每批的製程列範圍 [起, 迄)）時，建模的批裡和考題共用製程列的拿掉
    （考題不動；設計 §2.5、§2.6 的交界規則，與 ``time_split`` 同一個 ``shares_rows``）。回 (每批的預測值, 拿掉幾批次)。

    ``select``（AF5b 巢狀評分）：每一折先用**那一折建模用的批**（其他折、拿掉共用製程列的之後）重挑一次指標，再只用挑到的指標建模
    猜考題；考題那一折（以及被拿掉的批）完全不參與挑參數。挑到的欄位置依折的順序附在 ``picks``。挑不出任何指標時，那一折猜建模批
    的平均（只有截距的模型：這個挑法在這一輪產生的就是它）。"""
    n = y.size
    pred = np.full(n, np.nan)
    purged = 0
    for f in np.unique(folds):
        test = np.flatnonzero(folds == f)
        train = np.flatnonzero(folds != f)
        if spans is not None:
            keep = [i for i in train if not any(shares_rows(spans[i], spans[t]) for t in test)]
            purged += int(train.size - len(keep))
            train = np.asarray(keep, dtype=int)
        if train.size < 2:
            raise _FoldTooSmall("有一折能用來建模的批不到 2 批")
        if select is None:
            model = make().fit(X[train], y[train])
            pred[test] = np.asarray(model.predict(X[test]), dtype=float).ravel()
        else:
            cols = [int(c) for c in select(X[train], y[train])]
            if picks is not None:
                picks.append(cols)
            if cols:
                model = make().fit(X[np.ix_(train, cols)], y[train])
                pred[test] = np.asarray(model.predict(X[np.ix_(test, cols)]), dtype=float).ravel()
            else:
                pred[test] = float(y[train].mean())
        if on_fit is not None:
            on_fit()
    return pred, purged


def _need(n: int, k: int) -> None:
    if n < MIN_PER_FOLD * k:
        raise ValueError(_few_text(n, k))


def _few_text(n: int, k: int) -> str:
    # 一句話一個冒號：畫面會在前面加「N 個指標（M 個參數）：」（AF5a 修正回合 F14）
    return (f"建模用的批只有 {n} 批，依時間分 {k} 塊時每一塊至少要 {MIN_PER_FOLD} 批（至少 {MIN_PER_FOLD * k} 批）"
            "才算得出成績。")


def time_cv(X, y, *, spans=None, k: int = K_FOLDS, make: Factory | None = None, config: Config = DEFAULT,
            on_fit=None, select: Selector | None = None) -> dict:
    """依時間 5 塊的成績與兩個基準（設計 §2.6「依時間 5 塊」「評分」）：切法用 ``time_block_folds``；每一塊輪流當考題，用其他
    4 塊建模（``spans`` 給了就拿掉其他塊裡和考題塊共用製程列的批）。同一組 5 塊上算兩個基準：前一批化驗值（上一批可以在前一
    塊）、全期平均（其他 4 塊的平均，照設計原文不扣共用製程列的批——對模型比較嚴）。最早那一批沒有上一批，模型與基準都不算它；
    三者用同一組被評估的批算 ``rmse_r2``。每一塊另回三者在那一塊的 RMSE（AF5b 固定組的穩定度：5 塊裡有幾塊贏過基準）。

    Args:
        make: 無參數工廠（每一折一個新模型）；None＝和正式模型同一種（``_default_make``）。
        on_fit: 每建完一個模型呼叫一次（給背景計算報進度）。
        select: AF5b 巢狀評分（見 ``nested_time_cv``）；None＝固定用全部的欄。

    Returns:
        ``{"model", "last_value", "mean"}``（各為 ``rmse_r2``）、n_eval、purged（各折拿掉的批次加總）、folds、blocks（每一塊
        ``{"n_eval", "model", "last_value", "mean"}`` 的 RMSE）；給了 ``select`` 時另有 picks（每一塊挑到的欄位置）。
        r2_within（F1）：各塊自己比的 R²＝1 − Σ各塊的 SSE ÷ Σ各塊「和那一塊自己的平均比」的平方和——和第⑧關的 R² 同一種比法（只有
        一塊時就是它），各塊之間整體水準的差不算進分母，所以一定不比 model.r2 高；每一塊被評的化驗值都一樣時 None。

    Raises:
        ValueError: 批數少於 ``MIN_PER_FOLD × k``；輸入不合（見 ``_checked``）。
    """
    Xa, yv = _checked(X, y, spans)
    n = yv.size
    _need(n, k)
    folds = time_block_folds(n, k)
    factory = make or _default_make(config, n, Xa.shape[1])
    picks: list = []
    pred, purged = _fold_predictions(Xa, yv, folds, spans=spans, make=factory, on_fit=on_fit, select=select,
                                     picks=picks)
    last = np.full(n, np.nan)
    mean = np.full(n, np.nan)
    blocks = []
    sse_w = sst_w = 0.0   # F1：各塊自己比的 R²（每一塊和那一塊自己的平均比，再合起來）
    for f in range(k):
        test = np.flatnonzero(folds == f)
        ev = test[test >= 1]
        if ev.size:
            b = baselines(yv, ev, np.flatnonzero(folds != f))
            last[ev], mean[ev] = b["last_value"], b["mean"]
            blocks.append({"n_eval": int(ev.size), "model": rmse_r2(yv[ev], pred[ev])["rmse"],
                           "last_value": rmse_r2(yv[ev], last[ev])["rmse"], "mean": rmse_r2(yv[ev], mean[ev])["rmse"]})
            sse_w += float(((yv[ev] - pred[ev]) ** 2).sum())
            sst_w += float(((yv[ev] - yv[ev].mean()) ** 2).sum())
    ev = np.arange(1, n)
    out = {"model": rmse_r2(yv[ev], pred[ev]), "last_value": rmse_r2(yv[ev], last[ev]),
           "mean": rmse_r2(yv[ev], mean[ev]), "n_eval": int(ev.size), "purged": int(purged), "folds": int(k),
           "blocks": blocks, "r2_within": None if sst_w <= 0 else 1.0 - sse_w / sst_w}
    if select is not None:
        out["picks"] = picks
    return out


def nested_time_cv(X, y, select: Selector, *, spans=None, k: int = K_FOLDS, make: Factory | None = None,
                   config: Config = DEFAULT, on_fit=None) -> dict:
    """資料驅動的挑法的依時間 5 塊成績（設計 §2.6「評分」：資料驅動的挑法在每一輪只看其他 4 塊重挑；§4.2「挑特徵：不洩漏」）：
    每一塊當考題時，``select(建模批的指標, 化驗值)`` 只拿到那一輪建模用的批——其他塊、而且拿掉和考題塊共用製程列的批（和建模
    同一組；實作者擇定）——挑出欄位置，再只用那幾欄建模猜考題。挑參數偷看到考題，是「看起來很準」的主要來源（需求檔 §6 第 2 點）。
    基準、被評估的批、回傳的格式都和 ``time_cv`` 相同，另有 picks。"""
    return time_cv(X, y, spans=spans, k=k, make=make, config=config, on_fit=on_fit, select=select)


def interleaved_cv(X, y, *, k: int = K_FOLDS, make: Factory | None = None, config: Config = DEFAULT, on_fit=None,
                   select: Selector | None = None) -> dict:
    """交錯切的成績（設計 §2.6「交錯切」K10）：第 i 批放第 i mod k 折，同一種模型再算一次，只當對照。不拿共用製程列的批：它就是
    要重現「隨機切」會看到的成績（試用回報：隨機切 0.47、依時間 −0.35～0.01，report.md:457-463）。被評估的批與依時間 5 塊相同
    （最早那一批不算）。``select``（AF5b）：資料驅動的組每一折也只看其他折重挑（實作者擇定：交錯切和依時間的差距才只來自折法，
    不是來自挑參數時看過考題）。

    Returns:
        ``{"model": rmse_r2, "n_eval"}``；給了 ``select`` 時另有 picks。
    """
    Xa, yv = _checked(X, y, None)
    n = yv.size
    _need(n, k)
    factory = make or _default_make(config, n, Xa.shape[1])
    picks: list = []
    pred, _ = _fold_predictions(Xa, yv, np.arange(n) % k, spans=None, make=factory, on_fit=on_fit, select=select,
                                picks=picks)
    ev = np.arange(1, n)
    out = {"model": rmse_r2(yv[ev], pred[ev]), "n_eval": int(ev.size)}
    if select is not None:
        out["picks"] = picks
    return out


def _month_groups(months, n: int, k: int) -> tuple:
    labels = list(months)
    if len(labels) != n:
        raise ValueError(f"月份有 {len(labels)} 個，批有 {n} 批：對不上")
    order: dict = {}
    for m in labels:
        order.setdefault(m, len(order))
    count = len(order)
    groups = min(k, count)
    return np.asarray([order[m] for m in labels], dtype=int) % max(groups, 1), count, groups


def month_group_cv(X, y, months, *, spans=None, k: int = K_FOLDS, make: Factory | None = None, config: Config = DEFAULT,
                   on_fit=None, select: Selector | None = None) -> dict:
    """依月份分組的成績（設計 §2.6「依月份分組」）：同一曆月的批放同一組（月份＝呼叫端用資料版本的時區算好的標籤，例如
    ``2025-03``），月份依時間（第一次出現的順序）輪流分到 k 組（第 j 個月放第 j mod k 組；月份少於 k 個時一個月一組），每組
    輪流當考題，只當對照。``spans`` 給了就照依時間 5 塊同一個規則拿掉共用製程列的批。只有一個月、或某一組輪到當考題時其他
    月份能用來建模的批不到 2 批時算不出來（回 unavailable，不丟錯：只是對照，不能讓主要成績跟著算不出來）。``select``（AF5b）：
    資料驅動的組每一組也只看其他月份重挑（同 ``interleaved_cv``）。

    Returns:
        ``{"model": rmse_r2 或 None, "n_months", "n_groups", "n_eval", "purged", "unavailable": 白話原因或 None}``；給了
        ``select`` 而且算得出來時另有 picks。
    """
    Xa, yv = _checked(X, y, spans)
    n = yv.size
    folds, count, groups = _month_groups(months, n, k)
    if count < 2:
        return {"model": None, "n_months": int(count), "n_groups": 0, "n_eval": 0, "purged": 0,
                "unavailable": f"只有 {count} 個月的資料，至少要 2 個月才分得了組。"}
    factory = make or _default_make(config, n, Xa.shape[1])
    picks: list = []
    try:
        pred, purged = _fold_predictions(Xa, yv, folds, spans=spans, make=factory, on_fit=on_fit, select=select,
                                         picks=picks)
    except _FoldTooSmall:  # 只是對照：算不出來就說，不能讓依時間 5 塊的主要成績跟著算不出來
        return {"model": None, "n_months": int(count), "n_groups": int(groups), "n_eval": 0, "purged": 0,
                "unavailable": "有一組月份輪到當考題時，其他月份能用來建模的批不到 2 批，算不出來。"}
    ev = np.arange(1, n)
    out = {"model": rmse_r2(yv[ev], pred[ev]), "n_months": int(count), "n_groups": int(groups), "n_eval": int(ev.size),
           "purged": int(purged), "unavailable": None}
    if select is not None:
        out["picks"] = picks
    return out


def score_feature_set(X, y, columns, *, spans=None, months=None, k: int = K_FOLDS, make: Factory | None = None,
                      config: Config = DEFAULT, progress=None) -> dict:
    """一組指標的成績表（設計 §2.6 第 2 點；最小版只有使用者自選那一組）：指標數與參數數、依時間 5 塊的成績與兩個基準、交錯切
    的 R²（比依時間高出 ``config.batch_interleave_gap_warn`` 以上、而且本身大於 0 才警告）、依月份分組的 R²、降維提醒（建模
    批數少於「指標數 × ``config.hd_min_n_over_p``」時，製程指標偏移檢查會先降維，和 ``fit_batch_model`` 同一條）。全部只用
    呼叫端給的批（建模用）。

    Args:
        X: (n, p) 這一組指標（建模用的批，依時間排序；不得含非有限值，先過 ``preprocess``）。
        spans: 每批的製程列範圍 [起, 迄)（依時間 5 塊與依月份分組拿掉共用製程列的批用）；None＝不拿。
        months: 每批的月份標籤（依月份分組用）；None＝不算依月份分組。
        progress: 每建完一個模型呼叫一次，參數是完成的比例（0～1；背景計算的進度）。

    Returns:
        dict：features、n_features、n_params、n_batches、folds、model_kind（'pls'／'gpr'，和正式模型同一種；自帶 ``make`` 時
        None（``score_tuned`` 會改記 'pls'／'ridge'））、reduce_warn、available、reason（算不出時的白話原因）；available 時另有 time（``time_cv``）、interleaved
        （``interleaved_cv``）、month（``month_group_cv``）、gap（交錯 R² − 依時間 R²，算不出為 None）、gap_warn、stability
        （AF5b 固定組：``{"kind": "fixed", "wins": 5 塊裡贏過兩個基準中較好者的塊數, "blocks"}``）。
    """
    Xa = _matrix(X, columns)
    n, p = Xa.shape
    yv = _labs(y, n)
    cols = [str(c) for c in columns]
    factory = make or _default_make(config, n, p)
    out: dict = {"features": cols, "n_features": int(p), "n_params": len({_param_of(c) for c in cols}),
                 "n_batches": int(n), "folds": int(k),
                 # 回報的是每一折實際用的那一種（同一個工廠），不另外再判一次
                 "model_kind": getattr(factory(), "method", "gpr") if make is None else None,
                 "reduce_warn": bool(n < config.hd_min_n_over_p * p)}
    if n < MIN_PER_FOLD * k:
        out.update(available=False, reason=_few_text(n, k))
        return out
    _checked(Xa, yv, spans)
    out.update(_scored(Xa, yv, spans=spans, months=months, k=k, factory=factory, config=config, progress=progress))
    out["stability"] = {"kind": "fixed", "wins": block_wins(out["time"]), "blocks": len(out["time"]["blocks"])}
    return out


def _fits(n: int, months, k: int) -> int:
    """一組指標要建幾個模型：依時間 k 塊＋交錯 k 折＋依月份分組（算得出時，組數）。背景計算的進度用。"""
    month_fits = 0
    if months is not None:
        _f, count, groups = _month_groups(months, n, k)
        month_fits = groups if count >= 2 else 0
    return 2 * k + month_fits


def _scored(Xa, yv, *, spans, months, k: int, factory: Factory, config: Config, progress,
            select: Selector | None = None) -> dict:
    """依時間 5 塊、交錯切、依月份分組三種考法與「差很多」警告（AF5a 的 ``score_feature_set`` 本體；AF5b 的巢狀評分給 ``select``）。"""
    total = _fits(yv.size, months, k)
    done = [0]

    def tick() -> None:
        done[0] += 1
        if progress is not None:
            progress(done[0] / total)
    t = time_cv(Xa, yv, spans=spans, k=k, make=factory, config=config, on_fit=tick, select=select)
    inter = interleaved_cv(Xa, yv, k=k, make=factory, config=config, on_fit=tick, select=select)
    month = (month_group_cv(Xa, yv, months, spans=spans, k=k, make=factory, config=config, on_fit=tick, select=select)
             if months is not None else {"model": None, "n_months": 0, "n_groups": 0, "n_eval": 0, "purged": 0,
                                         "unavailable": "沒有月份資料。"})
    r_t, r_i = t["model"]["r2"], inter["model"]["r2"]
    gap = None if r_t is None or r_i is None else float(r_i - r_t)
    # 「差很多：模型可能只認得是哪一段期間」只在交錯切自己猜得比平均好（R² > 0）時成立；交錯切也是負的時，它連混在一起的期間都
    # 猜不準，差再多也不是「只認得段」（AF5a 修正回合 F9）
    return {"available": True, "reason": None, "time": t, "interleaved": inter, "month": month, "gap": gap,
            "gap_warn": bool(gap is not None and gap > float(config.batch_interleave_gap_warn) and r_i is not None
                             and r_i > 0)}


# ---------------------------------------------------------------- AF5b：PCA 代表參數、逐步迴歸


def _standardize(Xa: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """每欄減平均、除以標準差；這幾批裡幾乎不變的欄（巢狀評分時某一輪的建模批裡可能整段同值）設成 0、標成不能挑。"""
    sd = Xa.std(axis=0)
    ok = sd >= NEAR_CONSTANT_STD
    Z = np.zeros_like(Xa, dtype=float)
    Z[:, ok] = (Xa[:, ok] - Xa[:, ok].mean(axis=0)) / sd[ok]
    return Z, ok


def select_pca(X, *, config: Config = DEFAULT) -> dict:
    """PCA 代表參數（設計 §2.6「AF5b 加的三組」；**不看化驗值**——沒有化驗值這個輸入）：標準化後做主成分，保留到累積變異
    ``config.pca_var_explained``（90%）、最多 ``config.select_pca_max``（15）個、也不超過有效方向數（批比指標少時最多 批數 − 1）；
    每個主成分依序挑「載荷絕對值最大、還沒被挑過」的指標（同分依欄序）。白話：「每個主要的變化方向挑一個最有代表性的參數」。
    它不看化驗值，所以比較不會挑出「看起來很準」的組合，可以當對照。確定性：SVD，不用亂數；主成分的正負號不影響（看絕對值）。

    Returns:
        ``{"picked": 挑到的欄位置（挑的順序）, "n_components": 用了幾個主成分, "explained": 這幾個的累積變異比例}``。
    """
    Xa = np.asarray(X, dtype=float)
    if Xa.ndim != 2 or Xa.shape[0] < 2 or Xa.shape[1] < 1 or not np.isfinite(Xa).all():
        raise ValueError("PCA 代表參數要至少 2 批、1 個有限值的指標")
    Z, ok = _standardize(Xa)
    if not ok.any():
        return {"picked": [], "n_components": 0, "explained": None}
    _u, s, vt = np.linalg.svd(Z, full_matrices=False)
    var = s ** 2
    frac = np.cumsum(var) / var.sum()
    rank = int((var > config.hd_rank_rtol * var[0]).sum())
    need = int(np.searchsorted(frac, float(config.pca_var_explained) - 1e-12)) + 1
    k = max(1, min(need, int(config.select_pca_max), rank))
    p = Xa.shape[1]
    taken = np.zeros(p, dtype=bool)
    picked: list = []
    for c in range(k):
        load = np.where(ok & ~taken, np.abs(vt[c]), -1.0)
        j = int(np.lexsort((np.arange(p), -load))[0])
        if load[j] < 0:
            break
        taken[j] = True
        picked.append(j)
    return {"picked": picked, "n_components": len(picked), "explained": float(frac[len(picked) - 1]) if picked else None}


def _entry(Z: np.ndarray, yc: np.ndarray, sel: list, ok: np.ndarray) -> tuple:
    """逐步迴歸往前一步：每個還沒選的指標「加進來後」它自己的係數的 t 值（和含截距、已選指標的普通最小平方相同；一次算全部候選：
    先把化驗值與候選指標都扣掉已選指標的部分）。回 (t 值陣列〔不能選的為 NaN〕, 自由度)。"""
    n = Z.shape[0]
    df = n - len(sel) - 2  # 截距＋已選＋這一個
    t = np.full(Z.shape[1], np.nan)
    if df < 1:
        return t, df
    if sel:
        Q, _r = np.linalg.qr(Z[:, sel])
        ry = yc - Q @ (Q.T @ yc)
        R = Z - Q @ (Q.T @ Z)
    else:
        ry, R = yc, Z
    sxx = (R * R).sum(axis=0)
    cand = ok.copy()
    cand[sel] = False
    cand &= sxx > STEP_COLLINEAR * n  # 標準化後原本的平方和是 n
    sxy = R.T @ ry
    syy = float(ry @ ry)
    with np.errstate(divide="ignore", invalid="ignore"):
        b = sxy / sxx
        sse = np.maximum(syy - sxy * b, 0.0)
        se = np.sqrt(sse / df / sxx)
        tt = np.where(se > 0, b / se, np.inf * np.sign(b))
    t[cand] = tt[cand]
    return t, df


def _model_t(Z: np.ndarray, yc: np.ndarray, sel: list) -> tuple:
    """已選指標的普通最小平方（含截距；Z 已置中，和截距正交）：每個係數的 t 值與自由度。"""
    A = Z[:, sel]
    n = A.shape[0]
    df = n - len(sel) - 1
    G = A.T @ A
    beta = np.linalg.solve(G, A.T @ yc)
    resid = yc - A @ beta
    s2 = float(resid @ resid) / df
    se = np.sqrt(np.maximum(s2 * np.diag(np.linalg.inv(G)), 0.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(se > 0, beta / se, np.inf * np.sign(beta))
    return t, df


def _p_of(t, df) -> np.ndarray:
    return 2.0 * t_dist.sf(np.abs(np.asarray(t, dtype=float)), df)


def select_stepwise(X, y, *, config: Config = DEFAULT) -> dict:
    """逐步迴歸（設計 §2.6「AF5b 加的三組」）：標準化、普通最小平方（含截距）；雙向逐步——每一步先加 p 值最小、而且 < 進入門檻
    （``config.select_step_enter_p``＝0.05）的指標，再把 p 值 > 移出門檻（``config.select_step_remove_p``＝0.10）的拿掉（一次一個、
    p 值最大的先）；最多 min(``config.select_step_max``, 批數 ÷ ``config.select_step_batches_per_feature``) 個。同一步裡每個候選的
    自由度相同，p 值越小＝|t| 越大，所以照 |t| 排（p 值很小時不會因為浮點下溢變成同分），同分依欄序（加的時候欄序在前的先加，
    拿的時候欄序在後的先拿）。和已選指標幾乎共線的不能進來。同一組指標第二次出現（來回打轉）就停在那裡。

    p 值用 numpy／scipy 算，假設批與批獨立：相鄰批相依時會偏樂觀、讓更多參數進來（設計 §2.6：畫面照實寫，所以只用依時間的成績
    裁判）。確定性。

    Returns:
        ``{"picked": 最後挑到的欄位置（進來的順序）, "p_values": 最後模型裡各自的 p 值（同順序）, "steps": [("add" | "drop",
        欄位置, 那一步的 p 值)], "cap": 最多幾個}``。
    """
    Xa = np.asarray(X, dtype=float)
    yv = np.asarray(y, dtype=float).ravel()
    if Xa.ndim != 2 or yv.size != Xa.shape[0] or not (np.isfinite(Xa).all() and np.isfinite(yv).all()):
        raise ValueError("逐步迴歸的指標與化驗值要對得上、全部是有限值")
    n, p = Xa.shape
    cap = min(int(config.select_step_max), n // int(config.select_step_batches_per_feature))
    out: dict = {"picked": [], "p_values": [], "steps": [], "cap": int(max(cap, 0))}
    if cap < 1 or p < 1:
        return out
    Z, ok = _standardize(Xa)
    yc = yv - yv.mean()
    enter, remove = float(config.select_step_enter_p), float(config.select_step_remove_p)
    sel: list = []
    seen: set = {frozenset()}
    for _ in range(4 * p + 10):  # 保險；正常在幾步內就停
        changed = False
        if len(sel) < cap:
            t, df = _entry(Z, yc, sel, ok)
            a = np.where(np.isfinite(t) | np.isinf(t), np.abs(t), -1.0)
            j = int(np.lexsort((np.arange(p), -a))[0])
            if a[j] >= 0:
                pj = float(_p_of(t[j], df))
                if pj < enter:
                    sel.append(j)
                    out["steps"].append(("add", j, pj))
                    changed = True
        while sel:
            t, df = _model_t(Z, yc, sel)
            a = np.abs(t)
            order = np.lexsort((-np.asarray(sel), a))  # |t| 最小（p 最大）的先；同分時欄序在後的先
            i = int(order[0])
            pj = float(_p_of(t[i], df))
            if pj <= remove:
                break
            out["steps"].append(("drop", sel[i], pj))
            del sel[i]
            changed = True
        key = frozenset(sel)
        if not changed or key in seen:
            break
        seen.add(key)
    if sel:
        t, df = _model_t(Z, yc, sel)
        out["p_values"] = [float(v) for v in _p_of(t, df)]
    out["picked"] = [int(j) for j in sel]
    return out


def _params(columns: list, idx) -> list:
    """欄位置 → 參數（去掉統計量，``applicability._param_of``），照第一次出現的順序、不重複。"""
    seen: dict = {}
    for j in idx:
        seen.setdefault(_param_of(str(columns[int(j)])), None)
    return list(seen)


def selection_stability(first, second, fold_picks, columns) -> dict:
    """資料驅動的組的穩定度（設計 §2.6「穩定度」，審查 A S6），在**參數層級**算（「P12 的平均」「P12 的標準差」都算 P12）：
    重疊度＝前一半和後一半各挑一次，挑到的參數交集 ÷ 聯集（兩次都沒挑出時算不出：None）；另列每個參數在依時間 5 輪裡被挑中幾次
    （同一輪挑到同一個參數的兩個指標只算一次）。

    Returns:
        ``{"first": 前一半挑到的參數, "second": 後一半, "overlap": 重疊度或 None, "counts": {參數: 被挑中幾輪}}``。
    """
    cols = list(columns)
    a, b = _params(cols, first), _params(cols, second)
    union = set(a) | set(b)
    counts: dict = {}
    for pick in fold_picks:
        for prm in _params(cols, pick):
            counts[prm] = counts.get(prm, 0) + 1
    return {"first": a, "second": b, "overlap": (len(set(a) & set(b)) / len(union)) if union else None,
            "counts": counts}


def block_wins(time_result: dict) -> int:
    """固定組的穩定度（設計 §2.6「穩定度」）：依時間 5 塊裡，模型的 RMSE 比兩個基準中較好（較小）的那個還小的塊數。"""
    return int(sum(1 for b in time_result.get("blocks") or []
                   if b["model"] < min(b["last_value"], b["mean"])))


def _selector(method: str, config: Config) -> Selector:
    if method == "pca":
        return lambda Xs, _ys: select_pca(Xs, config=config)["picked"]
    if method == "stepwise":
        return lambda Xs, ys: select_stepwise(Xs, ys, config=config)["picked"]
    raise ValueError(f"不認得的挑法：{method}")


def score_selection(X, y, columns, method: str, *, spans=None, months=None, k: int = K_FOLDS, make: Factory | None = None,
                    config: Config = DEFAULT, progress=None) -> dict:
    """資料驅動的一組（``method``＝"pca"／"stepwise"）的成績表（設計 §2.6）：先用全部建模用的批挑一次（這就是之後建模會用的那一組），
    依時間 5 塊、交錯切、依月份分組三種考法都**每一輪只看那一輪建模用的批重挑**（``nested_time_cv``），穩定度用前一半、後一半
    各挑一次的參數重疊度與 5 輪被挑中的次數（``selection_stability``）。模型種類照全部建模用的批數與全部批挑到的指標數選
    （和之後的正式模型同一種；每一輪都用這一種）。

    Returns:
        和 ``score_feature_set`` 相同的鍵（features 是全部批挑到的指標，照欄序），另有 method、order（挑的順序）、detail（挑法
        自己的資訊：PCA 的主成分數與累積變異、逐步迴歸的 p 值與最多幾個）、halves（前一半、後一半各挑到的指標）、stability
        （``{"kind": "selected", "overlap", "first", "second", "counts"}``）。全部批挑不出任何指標時 available＝False。
    """
    Xa = _matrix(X, columns)
    n, p = Xa.shape
    yv = _labs(y, n)
    cols = [str(c) for c in columns]
    pick = _selector(method, config)
    if method == "pca":
        info = select_pca(Xa, config=config)
        detail = {"n_components": info["n_components"], "explained": info["explained"]}
    else:
        info = select_stepwise(Xa, yv, config=config)
        detail = {"p_values": {cols[j]: pv for j, pv in zip(info["picked"], info["p_values"])}, "cap": info["cap"]}
    order = [cols[j] for j in info["picked"]]
    feats = [c for c in cols if c in set(order)]
    h = n // 2
    first = list(pick(Xa[:h], yv[:h])) if h >= MIN_HALF else []
    second = list(pick(Xa[h:], yv[h:])) if n - h >= MIN_HALF else []
    out: dict = {"method": method, "features": feats, "order": order, "detail": detail, "n_features": len(feats),
                 "n_params": len({_param_of(c) for c in feats}), "n_batches": int(n), "folds": int(k),
                 "model_kind": None, "reduce_warn": bool(n < config.hd_min_n_over_p * len(feats)),
                 "halves": {"first": [cols[j] for j in first], "second": [cols[j] for j in second]}}
    if not feats:
        # AF5b 修正回合 F7（主代理擇定：主畫面不出現「p 值」，進出門檻寫在工程細節）：這句直接顯示在成績表下面
        # AF5b 修正回合 1b 第 4 點：批數不夠挑任何一個時（最多 min(10, 批數 ÷ 10) 個是 0），和成績表下面那句（F15）同一個意思
        reason = ("沒有一個指標明顯有幫助，逐步迴歸沒有挑出任何指標。"
                  if method == "stepwise" and info["cap"] >= 1
                  else "建模用的批太少，逐步迴歸挑不了指標。" if method == "stepwise"
                  else "沒有能挑的指標。")
        out.update(available=False, reason=reason)
        if progress is not None:
            progress(1.0)
        return out
    if n < MIN_PER_FOLD * k:
        out.update(available=False, reason=_few_text(n, k))
        if progress is not None:
            progress(1.0)
        return out
    _checked(Xa, yv, spans)
    factory = make or _default_make(config, n, len(feats))
    if make is None:
        out["model_kind"] = getattr(factory(), "method", "gpr")
    out.update(_scored(Xa, yv, spans=spans, months=months, k=k, factory=factory, config=config, progress=progress,
                       select=pick))
    stab = selection_stability(first, second, out["time"]["picks"], cols)
    out["stability"] = {"kind": "selected", **stab}
    return out


# ---------------------------------------------------------------- F2：成分迴歸（PLS）、係數縮小（Ridge）（施工圖 specs/F2.md §3.4）


def _varying(X) -> int:
    """這幾批裡會變的指標有幾個（和前處理「幾乎不變」同一個門檻 ``NEAR_CONSTANT_STD``）。"""
    return int((np.asarray(X, dtype=float).std(axis=0) >= NEAR_CONSTANT_STD).sum())


def tune_model(kind: str, X, y, *, config: Config = DEFAULT) -> dict:
    """F2：在**給的批**裡挑成分迴歸的成分數（``kind``＝"pls"）或係數縮小的縮小強度（"ridge"）。依時間 ``K_FOLDS`` 塊
    （``time_block_folds``，和外層同一個切法；不拿共用製程列的批——每批的製程列範圍沒有傳進來，只影響挑哪個值，施工圖 §11 第 1 件），
    每一塊輪流當考題、其他塊建模猜它；每個候選的誤差＝所有考題批合起來的 RMSE，取最小的，差不到 1e−12（相對）時取比較簡單的（PLS
    成分少的、Ridge 縮得多的，就是 ``grid`` 的順序在前的）。

    - PLS：候選 1～kmax，kmax＝max(1, min(``config.select_pls_max``, 指標數, r_min, 內層最少的建模批數 − 1))——r_min＝給的批與每一塊
      拿掉後剩下的批裡「會變的指標數」的最小值（會變的指標比成分數少時 PLS 會丟錯）；每個候選用 ``PLSSoftSensor``（和之後建模同一個
      類別，經模組名稱取）。某一塊的建模批裡指標全都不變時，那一塊每個候選都猜建模批的平均（和 ``_fold_predictions`` 挑不出指標時
      同一個做法）。
    - Ridge：候選＝``RIDGE_GRID`` 由大到小，每一塊一次 ``ridge_predictions``（經模組名稱取；指標全都不變時它本來就猜平均）。
    - 保險：某個候選在某一塊 fit／predict 丟 ``ValueError``（numpy 的 ``LinAlgError`` 是它的子類）或算出非有限值，那個候選算「算不出
      來」（誤差記 None）；全部都算不出來時取 ``grid[0]``。
    - 批數 < ``MIN_PER_FOLD × K_FOLDS``（10）時不比：用最簡單的值（PLS 1、Ridge 最大的強度），``cv_rmse``＝None。

    **內層的 5 份建模批，正好是採用時 CV+ 每一折的建模批**（建模用的批 ≥ ``cv_plus_min_obs``、``cv_plus_folds``＝``K_FOLDS``＝5、
    ``fold_mode="time_block"`` 時；施工圖 §2.2），所以挑到的值在每一份都算得出來＝採用時 CV+ 每一折也算得出來；``cv_plus_folds``
    日後改成不是 5，這個保證就沒有了（``fit_from_job`` 另有一道白話的保險）。

    Returns:
        ``{"kind", "param": "n_components" | "penalty", "value", "grid": 照試的順序（簡單的在前）, "cv_rmse": 同順序（算不出來的是
        None）或 None（沒有比）, "n": 批數, "r_min": 會變的指標數的最小值}``，全部 Python 純量／list（會存進配方）；PLS 的 value 是
        int、Ridge 的是 float。

    Raises:
        ValueError: kind 不認得；X 不是 2 維、含非有限值；y 長度對不上或含非有限值（白話）。
    """
    if kind not in TUNED_KINDS:
        raise ValueError(f"不認得的模型種類：{kind}")
    Xa = np.asarray(X, dtype=float)
    if Xa.ndim != 2 or Xa.shape[0] < 1 or Xa.shape[1] < 1:
        raise ValueError(f"X 的形狀 {Xa.shape} 不對（要 批數 × 指標數）")
    if not np.isfinite(Xa).all():
        raise ValueError("指標含非有限值：先做前處理（preprocess）")
    yv = np.asarray(y, dtype=float).ravel()
    if yv.size != Xa.shape[0]:
        raise ValueError(f"化驗值有 {yv.size} 筆，批有 {Xa.shape[0]} 批：對不上")
    if not np.isfinite(yv).all():
        raise ValueError("化驗值含非有限值：建模用的批應該都有量到的化驗值")
    n, p = Xa.shape
    param = "n_components" if kind == "pls" else "penalty"
    if n < MIN_PER_FOLD * K_FOLDS:
        simple: Any = 1 if kind == "pls" else float(max(RIDGE_GRID))
        return {"kind": kind, "param": param, "value": simple, "grid": [simple], "cv_rmse": None, "n": int(n),
                "r_min": _varying(Xa)}
    folds = time_block_folds(n, K_FOLDS)
    splits = [(np.flatnonzero(folds != f), np.flatnonzero(folds == f)) for f in range(K_FOLDS)]
    r_min = min([_varying(Xa)] + [_varying(Xa[tr]) for tr, _te in splits])
    grid: list
    if kind == "pls":
        kmax = max(1, min(int(config.select_pls_max), p, r_min, min(tr.size for tr, _te in splits) - 1))
        grid = list(range(1, kmax + 1))
    else:
        grid = [float(v) for v in sorted(RIDGE_GRID, reverse=True)]
    pred = np.full((len(grid), n), np.nan)
    bad: np.ndarray = np.zeros(len(grid), dtype=bool)
    for tr, te in splits:
        if kind == "ridge":
            try:
                P = np.asarray(ridge_predictions(Xa[tr], yv[tr], Xa[te], grid), dtype=float)
            except ValueError:
                bad[:] = True
                continue
            for i in range(len(grid)):
                if np.isfinite(P[i]).all():
                    pred[i, te] = P[i]
                else:
                    bad[i] = True
        elif _varying(Xa[tr]) == 0:
            pred[:, te] = float(yv[tr].mean())
        else:
            for i, c in enumerate(grid):
                try:
                    model = PLSSoftSensor(dataclasses.replace(config, pls_components=int(c))).fit(Xa[tr], yv[tr])
                    got = np.asarray(model.predict(Xa[te]), dtype=float).ravel()
                except ValueError:
                    bad[i] = True
                    continue
                if np.isfinite(got).all():
                    pred[i, te] = got
                else:
                    bad[i] = True
    errs: list = [None if bad[i] else float(np.sqrt(np.mean((yv - pred[i]) ** 2))) for i in range(len(grid))]
    scored = [e for e in errs if e is not None]
    pick = 0
    if scored:
        best = min(scored)
        pick = next(i for i, e in enumerate(errs) if e is not None and e <= best * (1.0 + 1e-12))
    value: Any = int(grid[pick]) if kind == "pls" else float(grid[pick])
    return {"kind": kind, "param": param, "value": value, "grid": [int(v) if kind == "pls" else float(v) for v in grid],
            "cv_rmse": errs, "n": int(n), "r_min": int(r_min)}


def _tuned_usable(t: dict) -> bool:
    """挑到的值在依時間 5 塊的每一塊都算得出來（``cv_rmse`` 不是 None、挑到的那個值的誤差不是 None），而且（PLS 時）每一塊拿掉後
    剩下的批裡至少有 1 個會變的指標——否則採用時可信範圍那一折建不起來，這一組不算成績、不能採用（F2 2.0 版）。"""
    errs = t.get("cv_rmse")
    if errs is None:
        return False
    at = next((i for i, v in enumerate(t["grid"]) if v == t["value"]), None)
    if at is None or errs[at] is None:
        return False
    return not (t["kind"] == "pls" and int(t["r_min"]) < 1)


def model_factory(spec, *, config: Config = DEFAULT) -> Factory:
    """F2：``spec``＝``{"kind", "value", …}`` → 無參數工廠（每呼叫一次一個還沒 fit 的模型）。"pls" 而 value 是 ≥ 1 的整數（int／
    np.integer，不是 bool）→ ``PLSSoftSensor``（成分數＝value，經 ``dataclasses.replace(config, pls_components=…)``，不動偵測器）；
    "ridge" 而 value 是有限的正數（不是 bool）→ ``mapping.RidgeSensor(value)``。第⑦關評分（``_Tuned``）與建模（``fit_from_job`` →
    ``fit_batch_model(make=…)``）共用這一個，挑到的值和建的模型一定是同一個。

    Raises:
        ValueError: 其他（「不認得的模型設定：…（請回第⑦關重新評分）」）。
    """
    kind = spec.get("kind") if isinstance(spec, dict) else None
    value = spec.get("value") if isinstance(spec, dict) else None
    is_bool = isinstance(value, (bool, np.bool_))
    if kind == "pls" and not is_bool and isinstance(value, (int, np.integer)) and int(value) >= 1:
        cfg = dataclasses.replace(config, pls_components=int(value))
        return lambda: PLSSoftSensor(cfg)
    if (kind == "ridge" and not is_bool and isinstance(value, (int, float, np.integer, np.floating))
            and math.isfinite(float(value)) and float(value) > 0):
        penalty = float(value)
        return lambda: RidgeSensor(penalty)
    raise ValueError(f"不認得的模型設定：{spec!r}（請回第⑦關重新評分）")


class _Tuned:
    """F2：評分用（不存檔）的「挑值＋建模」模型。放進 ``time_cv`` 等的 ``make``：外層每一輪只拿到那一輪建模用的批（已拿掉共用製程列
    的），``fit`` 先在這些批裡挑值（``tune_model``，經模組名稱呼叫）、再用挑到的值建模——考題那一塊不參與挑值（巢狀，和
    ``score_selection`` 同一個意思）。某一輪建模用的批不到 10 批時，那一輪用最簡單的值（``tune_model`` 不比）；成分迴歸在那一輪的
    建模批指標全都不變時不建模型、每一批猜建模批的平均。"""

    def __init__(self, kind: str, config: Config) -> None:
        self.kind = kind
        self.config = config
        self.method = kind

    def fit(self, X, y) -> "_Tuned":
        Xa = np.asarray(X, dtype=float)
        yv = np.asarray(y, dtype=float).ravel()
        t = tune_model(self.kind, Xa, yv, config=self.config)
        self.value_ = t["value"]
        self.model_: Any = None
        self.const_ = float(yv.mean())
        if not (self.kind == "pls" and _varying(Xa) == 0):
            self.model_ = model_factory({"kind": self.kind, "value": t["value"]}, config=self.config)().fit(Xa, yv)
        return self

    def predict(self, X) -> np.ndarray:
        if self.model_ is None:
            return np.full(np.asarray(X).shape[0], self.const_, dtype=float)
        return np.asarray(self.model_.predict(X), dtype=float).ravel()


def score_tuned(X, y, columns, kind: str, *, spans=None, months=None, k: int = K_FOLDS, config: Config = DEFAULT,
                progress=None) -> dict:
    """F2：成分迴歸（``kind``＝"pls"）或係數縮小（"ridge"）那一組的成績表：先用 ``_Tuned`` 考（依時間 5 塊、交錯、依月份；每一輪只用
    那一輪建模用的批重挑），**最後才**用全部建模用的批挑一次（``tuned``：建模時用它的 value）。順序固定（T-F2-2 (c) 靠它）。

    Returns:
        和 ``score_feature_set`` 相同的鍵（``stability`` 是 ``{"kind": "fixed", …}``），另有 method、model_kind（"pls"／"ridge"）、
        tuned（``tune_model`` 的輸出）。算不出成績（批數不到 10）時 available False、reason 照 ``_few_text``，tuned 照樣有（cv_rmse None）；
        挑到的值不是每一塊都算得出來（或成分迴歸某一塊指標全都不變）時 available False、reason＝``TUNED_FLAT_TEXT``／
        ``TUNED_FAILED_TEXT``。available 是 False 的這兩組不能用來建模。
    """
    if kind not in TUNED_KINDS:
        raise ValueError(f"不認得的模型種類：{kind}")
    out = score_feature_set(X, y, columns, spans=spans, months=months, k=k, make=lambda: _Tuned(kind, config),
                            config=config, progress=progress)          # 先考（依時間 5 塊、交錯、依月份；每一輪重挑）
    Xa = _matrix(X, columns)
    yv = _labs(y, Xa.shape[0])
    t = tune_model(kind, Xa, yv, config=config)                           # 最後才用全部建模用的批挑一次
    out.update(method=kind, model_kind=kind, tuned=t)
    if out.get("available") and not _tuned_usable(t):                     # F2 2.0 版：挑到的值不是每一塊都算得出來
        out.update(available=False, reason=TUNED_FLAT_TEXT if kind == "pls" and t["r_min"] == 0 else TUNED_FAILED_TEXT)
    return out


def _tuned_failed(columns, n: int, kind: str, error: Exception, *, config: Config, k: int = K_FOLDS) -> dict:
    """``score_groups`` 接到成分迴歸／係數縮小那一組的 ``ValueError`` 時用的成績表：只那一組寫原因（``TUNED_FAILED_TEXT``，不帶技術字），
    錯誤原文放 ``error``（只給工程細節印）；其他組照算（審查 A 建議修 14）。"""
    cols = [str(c) for c in columns]
    p = len(cols)
    return {"features": cols, "n_features": int(p), "n_params": len({_param_of(c) for c in cols}), "n_batches": int(n),
            "folds": int(k), "method": kind, "model_kind": kind, "reduce_warn": bool(n < config.hd_min_n_over_p * p),
            "available": False, "reason": TUNED_FAILED_TEXT, "error": f"{type(error).__name__}: {error}"}


def score_groups(X, y, columns, *, auto=None, spans=None, months=None, k: int = K_FOLDS, config: Config = DEFAULT,
                 progress=None) -> dict:
    """第⑦關系統算的五組（設計 §2.6「AF5b 加的三組」；F2 加兩組）：「全部」（前處理後全部，疑似重複只留欄序在前的＝``auto``）、「PCA
    代表參數」、「逐步迴歸」（兩者只從 ``auto`` 裡挑）、「成分迴歸」「係數縮小」（F2：``score_tuned``，和「全部」同一份指標；兩組
    各自接 ``ValueError``，接到時只那一組換成 ``_tuned_failed``、其他組照算）。全部只用呼叫端給的批（建模用）。精靈的候選清單也呼叫
    這一個函式（清單裡的指標當 ``auto``）。``progress``：0～1，五組合計（依每組要建的模型數分配；逐步迴歸沒挑出指標時那一段直接跳過）。

    Returns:
        ``{"all": score_feature_set, "pca": score_selection, "stepwise": score_selection, "pls": score_tuned,
        "ridge": score_tuned}``。
    """
    Xa = _matrix(X, columns)
    n = Xa.shape[0]
    yv = _labs(y, n)
    cols = [str(c) for c in columns]
    use = [str(c) for c in (auto if auto is not None else cols)]
    if not use or not set(use) <= set(cols):
        raise ValueError("自動挑選用的指標是空的，或有不在清單裡的指標")
    Xu = Xa[:, [cols.index(c) for c in use]]
    each = _fits(n, months, k) if n >= MIN_PER_FOLD * k else 0
    weights = [float(each)] * 5 if each else [1.0] * 5
    total = sum(weights)
    base = [0.0]

    def part(i: int):
        def report(frac: float) -> None:
            if progress is not None:
                progress((base[0] + weights[i] * min(max(frac, 0.0), 1.0)) / total)
        return report
    groups: dict = {}
    for i, name in enumerate(("all", "pca", "stepwise", "pls", "ridge")):
        if name == "all":
            groups[name] = score_feature_set(Xu, yv, use, spans=spans, months=months, k=k, config=config,
                                             progress=part(i))
        elif name in TUNED_KINDS:
            try:   # F2：新的兩組用到第三方套件的數值計算，算不出來時只那一組寫原因（審查 A 建議修 14）
                groups[name] = score_tuned(Xu, yv, use, name, spans=spans, months=months, k=k, config=config,
                                           progress=part(i))
            except ValueError as e:
                groups[name] = _tuned_failed(use, n, name, e, config=config, k=k)
        else:
            groups[name] = score_selection(Xu, yv, use, name, spans=spans, months=months, k=k, config=config,
                                           progress=part(i))
        base[0] += weights[i]
        if progress is not None:
            progress(base[0] / total)
    return groups


def _stable_group(s: dict, config: Config) -> bool:
    st = s.get("stability") or {}
    if st.get("kind") == "selected":
        return st.get("overlap") is not None and float(st["overlap"]) >= float(config.recommend_overlap_min) - RHO_TOL
    return int(st.get("wins") or 0) >= int(config.recommend_block_wins_min)


def r2_side_text(v, floor) -> str:
    """和門檻比的 R² 印成兩位小數（F1；第⑦關成績表的「各塊自己比的 R²」與推薦理由共用）：照一般的四捨五入（"-0.00" 寫 "0.00"），
    和旁邊用 .2f 的「依時間 5 塊 R²」同一種印法（0.991 印 0.99、0.9101 印 0.91）；只有印出來會跑到門檻另一側時才往正確那一側取
    到小數 2 位：0.003 > 0 印 0.01；門檻 0.126 時 0.1259 印 0.12（一般四捨五入是 0.13）。None →「—」。最後一步：往上取到
    "-0.00" 時也寫 "0.00"（門檻設成負的才會遇到，例如門檻 −0.01 時 −0.007；4.0 版，審查 B 第 3 輪 S9）。"""
    if v is None:
        return "—"
    x, thr = float(v), float(floor)
    s = format(x, ".2f")
    if s == "-0.00":
        s = "0.00"
    if x > thr and float(s) <= thr:
        s = str(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_CEILING))
    elif x <= thr and float(s) > thr:
        s = str(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR))
    return "0.00" if s == "-0.00" else s


def _shrunk(s: dict) -> bool:
    """F2（主代理擇定）：係數縮小挑到的是**那一組存的** grid 的最大縮小強度（不讀現在的 ``RIDGE_GRID``）；沒有 tuned 的組一律 False。"""
    t = (s or {}).get("tuned")
    if not t or t.get("kind") != "ridge" or not t.get("grid"):
        return False
    return float(t["value"]) >= max(float(v) for v in t["grid"])


def _fallback(groups: dict, pool: dict, parts: dict, base: dict, config: Config, key) -> dict:
    """沒有一組三條都符合時「照舊的結果」（``8a9b324`` 的規則，判斷與字一字不改）：在 (c) 成立的組裡推薦依時間成績最好的
    （kind "fallback"）；沒有這種組時不推薦（kind "none"）。"""
    usable = [g for g, c in pool.items() if c["c"]]
    if not usable:
        return {**base, "group": None, "kind": "none",
                "reason": ("每一組的指標數都超過建模用批數的一半，製程指標偏移檢查都會先降維、下鑽指不出參數：請少勾一些指標"
                           "（例如只留每個參數的平均），或增加建模用的批。")}
    g = min(usable, key=key)
    c = pool[g]
    tail = "選這組是為了讓製程指標偏移檢查和下鑽能用（建模用的批至少是指標數的 2 倍，不必降維）。"
    if not c["a"] and not parts[g][0]:
        # AF5b 修正回合 F9：原本寫「這些參數預測不了化驗值」太重（畫面走查：R² 0.45、比全期平均好 34%，只是沒贏前一批化驗值 1 成）；
        # 寫出這次較好的是哪一個基準（那一組自己的兩個基準裡 RMSE 較小的，同分寫「前一批化驗值」）
        t = groups[g]["time"]
        better = "前一批化驗值" if float(t["last_value"]["rmse"]) <= float(t["mean"]["rmse"]) else "全期平均"
        reason = f"依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「{better}」）好 1 成以上，還不能當成有預測力；" + tail
    elif not c["a"]:
        # F1（R-26 第 3 點）：誤差那一半過了、只差在各塊自己比的 R²。各塊自己比的 R² 不高可能來自每一塊的整段偏差，也可能來自塊內的
        # 高低沒猜準，兩種都寫才一定成立（F1 §3.2 第 7 點，4.0 版）
        floor = float(config.batch_skill_r2_floor)
        r = groups[g]["time"].get("r2_within")
        if r is not None:
            reason = (f"依時間的誤差比兩個最簡單的猜法中較好的那個小 1 成以上，但各塊自己比的 R² 是 {r2_side_text(r, floor)}，"
                      f"沒有大於 {floor:g}，還不能當成有預測力：可能是各塊整段偏高或偏低，也可能是同一塊裡批與批之間的高低沒有"
                      "猜準；" + tail)
        else:
            reason = ("依時間的誤差比兩個最簡單的猜法中較好的那個小 1 成以上，但每一塊裡被評的批化驗值都一樣，算不出各塊自己比的 R²，"
                      "還不能當成有預測力；" + tail)
    else:
        reason = "這組依時間的成績比兩個最簡單的猜法好 1 成以上，但前後不穩定，還不能當成有預測力；" + tail
    return {**base, "group": g, "kind": "fallback", "reason": reason}


def recommend(groups: dict, *, config: Config = DEFAULT, skip=()) -> dict:
    """推薦哪一組（設計 §2.6「推薦規則」K4，暫定）。候選要同時符合三條：
    (a) 依時間的 RMSE ≤ 兩個基準中較好者的 ``config.recommend_rmse_frac``（0.9）倍，而且 time.r2_within（各塊自己比的 R²）大於
    ``batch_skill_r2_floor``（F1）；(b) 穩定（資料驅動的組參數層級重疊度
    ≥ ``config.recommend_overlap_min``（0.5）；固定組 5 塊至少 ``config.recommend_block_wins_min``（4）塊贏兩個基準中較好的那個）；
    (c) 建模批數 ≥ ``config.hd_min_n_over_p``（2）× 指標數（不必降維、下鑽指得出參數；注意 (c) 不保證 leverage 檢查有效）。
    符合的裡面取 RMSE 最小的，同分取參數少的，再依 ``GROUP_ORDER``（RMSE 照 12 位有效數字比）。都不符合時在符合 (c) 的組裡推薦依時間
    成績最好的，理由照那一組沒過的條件寫（沒過 (a)：「依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「…」）好 1 成以上，還不能
    當成有預測力；選這組是為了讓製程指標偏移檢查和下鑽能用」，AF5b 修正回合 F9）；
    「全部」只在它本身不需要降維時才推薦（就是 (c)）。沒有一組符合 (c) 時不推薦。算不出成績的組不列入。

    F2 的三條規則（施工圖 specs/F2.md 2.2 版 §3.4 第 12 點；定稿附註第 3、4 點）：
    - ``shrunk``：挑到最大縮小強度的係數縮小（``_shrunk``，讀那一組存的 grid）兩支都不列入推薦（主代理擇定；仍可以自己選）。
    - (d)（使用者 2026-11-18 裁決 §12 第 1 題）：列入推薦的組裡（被 skip 的專家組、縮到最大的係數縮小不算）沒有一組三條都符合時，預設
      用主表的成分迴歸（``"pls"``，不看候選清單的；kind "pls_default"）。它算不出成績（不在推薦的組裡、誤差不是有限值）時照舊；它依
      時間的誤差超過照舊那一組（照舊不推薦時「全部」）的 ``config.recommend_pls_default_max_ratio`` 倍時照舊，理由前面多一句
      ``PLS_DEFAULT_SKIP_TEXT``；照舊不推薦、又沒有算得出成績的「全部」時照舊回原結果（不 KeyError）。
    - ``only_c``：成績、穩定都符合、只差 (c)、不是這次回傳的組（每個 return 前扣掉回傳的組再算）。

    Args:
        groups: ``GROUP_ORDER`` 裡的組 → 成績表 或 None。
        skip: 照樣算三條、但不列入推薦的組（實作者擇定：專家組從逐步迴歸或候選清單的逐步迴歸挑的指標出發時，挑的時候看過全部建模用批的
            化驗值，固定那一組考出來的成績會偏樂觀，不能拿它和每一輪重挑的組比）。

    Returns:
        ``{"group": 推薦的組或 None, "kind": "predictive" | "fallback" | "pls_default" | "none", "checks": {組: {"a", "b", "c"}},
        "skipped": [...], "shrunk": [...], "only_c": [...], "reason": 白話}``。
    """
    checks: dict = {}
    parts: dict = {}   # F1：(a) 的兩半（誤差、各塊自己比的 R²），理由要分得出是哪一半沒過
    for g in GROUP_ORDER:
        s = groups.get(g)
        if not s or not s.get("available"):
            continue
        t = s["time"]
        best = min(float(t["last_value"]["rmse"]), float(t["mean"]["rmse"]))
        rmse_ok = float(t["model"]["rmse"]) <= float(config.recommend_rmse_frac) * best * (1 + 1e-12)
        r2_ok = r2_passes(t.get("r2_within"), config.batch_skill_r2_floor)
        checks[g] = {"a": bool(rmse_ok and r2_ok), "b": _stable_group(s, config), "c": not bool(s["reduce_warn"])}
        parts[g] = (bool(rmse_ok), bool(r2_ok))
    skipped = [g for g in GROUP_ORDER if g in set(skip) and g in checks]
    shrunk = [g for g in GROUP_ORDER if g in checks and g not in set(skip) and _shrunk(groups[g])]
    pool = {g: c for g, c in checks.items() if g not in set(skip) and g not in set(shrunk)}
    if "pls" in pool and not math.isfinite(float(groups["pls"]["time"]["model"]["rmse"])):
        del pool["pls"]   # 定稿附註第 4 點：成分迴歸的誤差不是有限值＝算不出成績，照舊的結果也不看它（不然照舊會推薦它）

    def key(g: str) -> tuple:
        s = groups[g]
        return (float(f"{float(s['time']['model']['rmse']):.12g}"), int(s["n_params"]), GROUP_ORDER.index(g))

    def done(out: dict) -> dict:   # 定稿附註第 3 點：only_c 在每個 return 前、扣掉這次回傳的組再算
        got = out.get("group")
        out["only_c"] = [g for g in GROUP_ORDER if g in pool and pool[g]["a"] and pool[g]["b"] and not pool[g]["c"]
                         and g != got]
        return out
    base = {"checks": checks, "skipped": skipped, "shrunk": shrunk}
    if not pool:
        # AF5b 修正回合 F14：句尾不寫「不推薦任何一組」——畫面前面已經加了「不推薦任何一組：」
        return done({**base, "group": None, "kind": "none",
                     "reason": "每一組都算不出依時間的成績（建模用的批太少，或沒有指標）。"})
    cands = [g for g, c in pool.items() if c["a"] and c["b"] and c["c"]]
    if cands:
        g = min(cands, key=key)
        floor = float(config.batch_skill_r2_floor)
        return done({**base, "group": g, "kind": "predictive",
                     "reason": (f"依時間的成績比兩個最簡單的猜法中較好的那個還好 1 成以上、各塊自己比的 R² 大於 {floor:g}、前後穩定、"
                                "建模用的批至少是指標數的 2 倍（不必降維，下鑽指得出參數）；都符合的組裡誤差最小。")})
    old = _fallback(groups, pool, parts, base, config, key)
    if "pls" not in pool:   # (d) 只看主表的成分迴歸；算不出成績的（含誤差不是有限值的）不在推薦的組裡
        return done(old)
    rp = float(groups["pls"]["time"]["model"]["rmse"])
    ref = old["group"] or "all"
    if ref not in checks:   # 定稿附註第 4 點：照舊不推薦、又沒有可用的「全部」時照舊
        return done(old)
    rr = float(groups[ref]["time"]["model"]["rmse"])
    k = float(config.recommend_pls_default_max_ratio)
    if not rp > k * rr:          # 沒有超過 k 倍：預設用成分迴歸
        return done({**base, "group": "pls", "kind": "pls_default", "reason": PLS_DEFAULT_REASON})
    return done({**old, "reason": PLS_DEFAULT_SKIP_TEXT.format(ref="這一組" if old["group"] else "「全部」", k=k) + old["reason"]})


# ---------------------------------------------------------------- AF6：第⑧關依時間驗證（施工圖 W3b §3.2）


def r2_passes(r2, floor) -> bool:
    """R² 有沒有過 F1 的門檻（R-26）：不是 None 而且 > floor（剛好等於不算過）。skill_verdict、current_status 與第⑦關 recommend
    傳 config.batch_skill_r2_floor；畫面的原因句（frontend reason_line）傳那一份結論記的 r2_floor。「大於」這個比較只寫在這裡。"""
    return r2 is not None and float(r2) > float(floor)


def skill_verdict(model: dict, last_value: dict, mean: dict, *, n_valid: int, config: Config = DEFAULT) -> dict:
    """第⑧關的結論（設計 §2.7 K5「兩件事分開判」）：輸入是三個 ``rmse_r2`` 的結果（同一組驗證批）。

    「贏」＝``base.rmse > 0 and model.rmse <= config.recommend_rmse_frac × base.rmse``（W3b §3.1：AF5b 的
    ``recommend_rmse_frac``＝0.9 就是「贏 10%」，一個判斷值只留一個欄位）；剛好 10% 算贏、不另加浮點容許（RMSE 的比值不像第⑦關的
    等級相關那樣常常剛好落在門檻上，加了容許反而讓「剛好 10%」的變異測不出來）。

    Returns:
        ``{"status", "show_prediction", "do_g2", "beats_last", "beats_mean", "few", "margin", "min_r2", "valid_min",
        "valid_few", "n_valid", "r2_floor"}``（先後：too_few 最先，R² 只在「兩個都贏」那一支看）：
        - n_valid < ``config.batch_valid_min`` → status ``"too_few"``，show_prediction＝do_g2＝False（beats_* 照算、只當紀錄）；
        - 兩個都贏而 R² 過門檻（``r2_passes(model.r2, config.batch_skill_r2_floor)``）→ ``"skill"``（R² ≥ ``batch_skill_min_r2``）
          或 ``"some_skill"``；show＝True、do_g2＝True；
        - 兩個都贏而 R² 沒過（含 None）→ ``"level_only"``（F1，R-26）；show＝False、do_g2＝True（F-67：贏全期平均就做關係檢查）；
        - 只贏全期平均 → ``"below_last"``；show＝False、do_g2＝True；
        - 只贏前一批化驗值 → ``"below_mean"``；show＝False、do_g2＝False；
        - 都沒贏 → ``"none"``；show＝False、do_g2＝False。
        ``few``＝status 不是 too_few 而且 n_valid < ``config.batch_valid_few``（畫面寫「批數少，只能當參考」）；
        ``margin``＝1 − recommend_rmse_frac（畫面印「贏 10%」用）；``r2_floor``＝做出這個結論用的 R² 門檻（F1）。
    """
    frac = float(config.recommend_rmse_frac)

    def beats(base: dict) -> bool:
        b = float(base["rmse"])
        return bool(b > 0 and float(model["rmse"]) <= frac * b)
    beats_last, beats_mean = beats(last_value), beats(mean)
    n = int(n_valid)
    min_r2 = float(config.batch_skill_min_r2)
    if n < int(config.batch_valid_min):
        status, show, g2 = "too_few", False, False
    elif beats_last and beats_mean:
        r2: Any = model.get("r2")   # 型別：r2_passes 過了就不是 None（mypy 看不出來）
        if not r2_passes(r2, config.batch_skill_r2_floor):   # F1（R-26）：誤差贏兩個基準，但 R² 沒過門檻
            status, show, g2 = "level_only", False, True    # 關係檢查照 F-67：贏全期平均就做（F1 §11 第 2 件）
        else:
            status, show, g2 = ("skill" if float(r2) >= min_r2 else "some_skill"), True, True
    elif beats_mean:
        status, show, g2 = "below_last", False, True
    elif beats_last:
        status, show, g2 = "below_mean", False, False
    else:
        status, show, g2 = "none", False, False
    return {"status": status, "show_prediction": show, "do_g2": g2, "beats_last": beats_last, "beats_mean": beats_mean,
            "few": bool(status != "too_few" and n < int(config.batch_valid_few)), "margin": 1.0 - frac,
            "min_r2": min_r2, "valid_min": int(config.batch_valid_min), "valid_few": int(config.batch_valid_few),
            "n_valid": n, "r2_floor": float(config.batch_skill_r2_floor)}


def current_status(record: dict, model, *, config: Config = DEFAULT, floor: float | None = None) -> str:
    """存的結論代碼照 F1 的規則讀（R-26；F1 §11 第 5 件）。record＝存的一份 skill_verdict 結果或驗證紀錄的一筆（要有 "status"）；
    model＝那一次的 rmse_r2 結果。只換算 F1 之前存的（record 沒有 "r2_floor"）skill／some_skill：model 的 R² 沒有大於門檻
    （含 None）→ "level_only"；門檻＝floor，沒給就用現在的 config.batch_skill_r2_floor。floor 給的是「同一頁上決定收不收預測值
    的那一份結論」記的門檻（4.0 版：驗證頁打開存下的驗證紀錄時，標題要和那一份用同一個門檻，F1 §3.6 第 4 點）。F1 之後存的帶著
    自己的門檻，一律原樣（floor 也不看）——和 margin、min_r2 一樣照存的時候的判斷值（門檻改了只影響之後的驗證）。model 不是 dict
    或沒有 "r2" 鍵（資料不完整）→ 原樣，不猜。"""
    status: Any = record.get("status")
    if "r2_floor" in record or status not in ("skill", "some_skill") or not isinstance(model, dict) or "r2" not in model:
        return status
    thr = config.batch_skill_r2_floor if floor is None else floor
    return status if r2_passes(model["r2"], thr) else "level_only"


def upgrade_verdict(verdict: dict, model, *, config: Config = DEFAULT) -> dict:
    """存的一份 skill_verdict 結果照 F1 的規則讀（不改輸入、回複本）。換到 level_only 時 show_prediction＝False、另記 old_status；
    do_g2 不動（F-67）。r2_floor：原本有就留著（做出這個結論時用的門檻）；沒有（F1 之前存的）才補現在的門檻——換算用的就是它，
    所以畫面印的門檻一定是做出結論用的那個（3.0 版 sims/w3：38,400 組 0 組不一致）。rule_changed＝這一次有沒有換算到東西（每次
    重算，不沿用輸入裡的值；對剛算的結果、已經換算過的結果都是 False）。剛照新規則算的結果傳進來，status、show、do_g2 都不變
    （2.0 版 sims/v5：2,560 格 0 格不一致）。"""
    v = dict(verdict)
    status = v.get("status")
    now = current_status(v, model, config=config)
    changed = now != status
    if changed:
        v.update(status=now, show_prediction=False, old_status=status)
    v.setdefault("r2_floor", float(config.batch_skill_r2_floor))
    v["rule_changed"] = changed
    return v


def _ids(name: str, ids) -> list:
    out = [str(s) for s in ids]
    if len(set(out)) != len(out):
        raise ValueError(f"{name} 有重複的批號")
    return out


def holdout_sequence(order, *, train_ids, dropped_ids, valid_ids, evaluated_ids) -> dict:
    """第⑧關「前一批化驗值」的序列（W3b Q4 (a′)，主代理 2026-11-03 擇定）：序列＝``order``（依取樣時間排好的批號，例如切批結果
    的 ``batch_ids``）裡屬於 ``train_ids``、``dropped_ids``（建模側與驗證批共用製程列、沒拿去建模的 Gold）或 ``valid_ids``（驗證側
    的 Gold，指標算不出的也在內）的批，順序照 ``order``。Gold 排除的批不在序列裡（化驗值可能是錯值，不能當下一批的基準）。

    Returns:
        ``{"ids": 序列的批號, "eval_idx": evaluated_ids 在序列裡的位置（照序列的順序）, "mean_idx": train_ids 在序列裡的位置}``。

    Raises:
        ValueError: 任一批號不在 ``order`` 裡或重複；``train_ids``、``dropped_ids``、``valid_ids`` 互相重疊；``evaluated_ids`` 不是
            ``valid_ids`` 的子集；``train_ids`` 或 ``evaluated_ids`` 是空的；序列的第一批是要評的批（沒有上一批）。
    """
    seq_order = _ids("order", order)
    known = set(seq_order)
    train, dropped, valid, evaluated = (_ids(n, v) for n, v in (("train_ids", train_ids), ("dropped_ids", dropped_ids),
                                                                 ("valid_ids", valid_ids), ("evaluated_ids", evaluated_ids)))
    for name, ids in (("train_ids", train), ("dropped_ids", dropped), ("valid_ids", valid), ("evaluated_ids", evaluated)):
        stray = [s for s in ids if s not in known]
        if stray:
            raise ValueError(f"{name} 有不在切批結果裡的批號：{stray[0]}")
    if set(train) & set(dropped) or set(train) & set(valid) or set(dropped) & set(valid):
        raise ValueError("建模用、因共用製程列沒拿去建模、驗證用的批互相重疊")
    if not set(evaluated) <= set(valid):
        raise ValueError("要評的批只能是驗證用的批")
    if not train:
        raise ValueError("沒有建模用的批：全期平均沒有批可算")
    if not evaluated:
        raise ValueError("沒有要評的驗證批")
    keep = set(train) | set(dropped) | set(valid)
    ids = [s for s in seq_order if s in keep]
    at = {s: i for i, s in enumerate(ids)}
    want, base = set(evaluated), set(train)
    eval_idx = [at[s] for s in ids if s in want]
    if eval_idx[0] == 0:
        raise ValueError("序列的第一批就是要評的批：沒有上一批可以當「前一批化驗值」")
    return {"ids": ids, "eval_idx": eval_idx, "mean_idx": [at[s] for s in ids if s in base]}


def prediction_spread(y_true, y_pred, *, config: Config = DEFAULT) -> dict:
    """R-30 第 2 點（F1）：被評的批上，預測值的高低起伏和化驗值比（標準差相比，兩邊都 ddof=0，和 band_coverage、deviation_rank
    一樣），與預測和化驗值的 Pearson 相關（和 R² 同一種線性關係：用預測值做最好的直線換算，R² 最多到相關的平方）。

    Returns:
        ``{"n", "sd_ratio"（float 或 None）, "corr"（float 或 None）, "constant"（bool）, "reason"（None｜"few"｜"flat"｜"const"）,
        "const_max"（float）}``：
        - const_max＝float(config.batch_const_pred_sd_ratio)，一律記（判 constant 用的門檻；畫面「不到化驗值的 X%」印它，不印現在的
          設定——門檻是暫定、可設定的，改過之後打開舊存檔也不能說錯；和 flag_summary 記 warn_frac 同一個作法）；
        - n < 3 → sd_ratio＝corr＝None、constant False、reason "few"；
        - 化驗值的標準差 < NEAR_CONSTANT_STD → None、None、False、"flat"（化驗值的起伏本身就極小時，比值沒有意義）；
        - sd_ratio＝std(ŷ) ÷ std(y)；constant＝sd_ratio < const_max（「常數」只是起伏比小於門檻，不是預測值不動）；
        - corr：std(ŷ) < NEAR_CONSTANT_STD → None（本模組「幾乎不變」的同一個判斷值；完全不變的預測算出的標準差只是捨入誤差，例如
          27 個 49.6 的標準差 7.1e−15，相關就是從它算的）；否則 mean((y−ȳ)(ŷ−ŷ̄)) ÷ (std(y)·std(ŷ))，夾在 [−1, 1]——constant 也照算
          （起伏比 0.03 而相關 0.6 的模型是「方向對、幅度被壓扁」，相關是畫面上看得出它方向對的唯一一個數；F1 §2.7 y1、y2）；
        - reason："const"（constant，或 corr 是 None）；其他 None。

    Raises:
        ValueError: 長度不同、空的、含非有限值（同 rmse_r2 的檢查與字）。
    """
    yt = np.asarray(y_true, dtype=float).ravel()
    yp = np.asarray(y_pred, dtype=float).ravel()
    if yt.shape != yp.shape or yt.size == 0:
        raise ValueError("實測與預測的筆數不同或是空的")
    if not (np.isfinite(yt).all() and np.isfinite(yp).all()):
        raise ValueError("實測或預測含非有限值")
    n = int(yt.size)
    const_max = float(config.batch_const_pred_sd_ratio)
    out: dict[str, Any] = {"n": n, "sd_ratio": None, "corr": None, "constant": False, "reason": None,
                           "const_max": const_max}
    if n < 3:
        out["reason"] = "few"
        return out
    sd_y = float(yt.std())
    if sd_y < NEAR_CONSTANT_STD:
        out["reason"] = "flat"
        return out
    sd_p = float(yp.std())
    ratio = sd_p / sd_y
    constant = bool(ratio < const_max)
    corr = None
    if sd_p >= NEAR_CONSTANT_STD:
        corr = float(np.clip(np.mean((yt - yt.mean()) * (yp - yp.mean())) / (sd_y * sd_p), -1.0, 1.0))
    out.update(sd_ratio=ratio, corr=corr, constant=constant, reason="const" if constant or corr is None else None)
    return out


def holdout_skill(y_seq, eval_idx, mean_idx, yhat, *, config: Config = DEFAULT) -> dict:
    """第⑧關的成績：驗證批上的模型與兩個基準（設計 §2.7「計算」；W3b Q4 (a′)）。``y_seq``＝``holdout_sequence`` 的序列的化驗值
    （全部要有限）；``yhat``＝``eval_idx`` 那些批的預測值（同順序）。基準＝``baselines(y_seq, eval_idx, mean_idx)``（前一批化驗值
    ＝序列裡的前一個；全期平均＝``mean_idx``〔建模用的批〕的平均）；三者用 ``rmse_r2``（R² 分母＝被評的驗證批自己的平均）。

    Returns:
        ``{"model", "last_value", "mean"（各為 rmse_r2）, "n_train"（＝len(mean_idx)）, "n_valid"（＝len(eval_idx)）,
        "verdict"（skill_verdict）, "pred"（prediction_spread，被評的那幾批、和 R² 同一組；F1）}``。

    Raises:
        ValueError: 照 ``baselines``、``rmse_r2``（含非有限值、長度不同、空的、索引越界或重疊）。
    """
    b = baselines(y_seq, eval_idx, mean_idx)
    ev = _positions("eval_idx", eval_idx, len(np.asarray(y_seq).ravel()))
    yv = np.asarray(y_seq, dtype=float).ravel()[ev]
    model = rmse_r2(yv, yhat)
    last = rmse_r2(yv, b["last_value"])
    mean = rmse_r2(yv, b["mean"])
    n_valid = int(ev.size)
    return {"model": model, "last_value": last, "mean": mean, "n_train": int(len(list(mean_idx))), "n_valid": n_valid,
            "verdict": skill_verdict(model, last, mean, n_valid=n_valid, config=config),
            "pred": prediction_spread(yv, yhat, config=config)}


def band_coverage(y, lo, hi, *, y_ref) -> dict:
    """驗證批上實際落在可信範圍內的比例（設計 §2.7 K6；兩端都算在內），以及範圍有多寬（審查 B 建議：沒有預測力的模型範圍寬到
    接近整個化驗值的分布，覆蓋照樣高）。``lo``／``hi`` 有任何 None（CV+ 不可用、沒有可信範圍）→ ``available`` False。寬度的
    分母用 ``y_ref``＝**建模用的批**的化驗值（第 2.1 版，審查 B 複核：驗證期只有幾十批，驗證期比較平穩時好模型的範圍會看起來很寬）。

    Returns:
        ``{"available", "k"（落在內的批數或 None）, "n", "frac"（或 None）, "mean_width"（hi − lo 的平均或 None）,
        "width_over_sd"（mean_width ÷ y_ref 的標準差〔ddof=0〕；標準差 < NEAR_CONSTANT_STD 或不可用 → None）}``。

    Raises:
        ValueError: y、lo、hi 長度不同；y_ref 是空的或含非有限值。
    """
    yv = np.asarray(y, dtype=float).ravel()
    lo_l, hi_l = list(lo), list(hi)
    n = int(yv.size)
    if len(lo_l) != n or len(hi_l) != n:
        raise ValueError("化驗值與可信範圍的批數不同")
    ref = np.asarray(y_ref, dtype=float).ravel()
    if ref.size == 0 or not np.isfinite(ref).all():
        raise ValueError("建模用的批的化驗值是空的或含非有限值：算不出範圍有多寬")
    if any(v is None for v in lo_l) or any(v is None for v in hi_l):
        return {"available": False, "k": None, "n": n, "frac": None, "mean_width": None, "width_over_sd": None}
    la, ha = np.asarray(lo_l, dtype=float), np.asarray(hi_l, dtype=float)
    k = int(((yv >= la) & (yv <= ha)).sum())
    width = float((ha - la).mean()) if n else None
    sd = float(ref.std())
    return {"available": True, "k": k, "n": n, "frac": (k / n) if n else None, "mean_width": width,
            "width_over_sd": (width / sd) if width is not None and sd >= NEAR_CONSTANT_STD else None}


def deviation_rank(x_row, X_train, columns, *, top: int = 10) -> list[dict]:
    """這一批每個指標偏離建模用的批多少（設計 §2.8「各 X 指標偏離建模資料多少」排行，試用回報 R-23 的呈現原則；不受降維影響）。
    平均、標準差（ddof=0）只用建模用的批。每個指標：``sigma``＝(x − 平均) ÷ 標準差（標準差 < ``NEAR_CONSTANT_STD`` → None）、
    ``diff``＝x − 平均（原單位）、``rel``＝diff ÷ 平均的絕對值（絕對值 < 1e−12 → None）。依 sigma 的絕對值由大到小（None 排最後，
    同分依欄序），回前 ``top`` 個：``{"column", "value", "mean", "diff", "sigma", "rel"}``。
    """
    x = np.asarray(x_row, dtype=float).ravel()
    Xt = np.asarray(X_train, dtype=float)
    cols = [str(c) for c in columns]
    if Xt.ndim != 2 or Xt.shape[1] != len(cols) or x.size != len(cols) or Xt.shape[0] < 1:
        raise ValueError("這一批的指標、建模用的批與欄名的個數對不上")
    mu, sd = Xt.mean(axis=0), Xt.std(axis=0)
    rows: list[dict[str, Any]] = []
    for j, col in enumerate(cols):
        diff = float(x[j] - mu[j])
        rows.append({"column": col, "value": float(x[j]), "mean": float(mu[j]), "diff": diff,
                     "sigma": (diff / float(sd[j])) if float(sd[j]) >= NEAR_CONSTANT_STD else None,
                     "rel": (diff / abs(float(mu[j]))) if abs(float(mu[j])) >= 1e-12 else None})
    order = sorted(range(len(rows)), key=lambda j: (rows[j]["sigma"] is None,
                                                    -abs(rows[j]["sigma"]) if rows[j]["sigma"] is not None else 0.0, j))
    return [rows[j] for j in order[:max(0, int(top))]]
