"""精靈第⑦⑧關的評分零件（設計 docs/handoff/designs/analyst_flow/design_v1.md §2.6、§2.7）。

AF1 先做兩個基準（``baselines``）。AF5a 加第⑦關最小版：前處理（``preprocess``）、參數與化驗值的關係表
（``univariate_table``、``stable_null``）、統一的 RMSE／R²（``rmse_r2``）、依時間 5 塊／交錯／依月份分組的成績
（``time_cv``、``interleaved_cv``、``month_group_cv``）與一組指標的成績表（``score_feature_set``）。PCA／逐步迴歸
（AF5b）之後加在本檔。依時間的折一律用 ``validation/time_folds.py``（不寫第三套切法）；兩批共不共用製程列用
``lab_batches.shares_rows``（和分割點同一個函式）。

**呼叫端只能給「建模用的批」**（設計 §2.6：前處理、關係表、評分都只用建模用的批；驗證批的化驗值流進任何一步，第⑧關的
驗證就不公正）。本模組不知道哪些是驗證批，精靈（``frontend/batch_wizard.py``）負責只切出建模用的那幾列；列依取樣時間排序。

兩個最簡單的猜法，模型要贏過才算有預測力（設計 §2.7，K5）：
- **前一批化驗值**：每一批猜「依時間的上一批」的實測值。第⑦關（依時間 5 塊）上一批可以在別的塊；
  第⑧關驗證期第一批的上一批是最後一個建模批。最早那一批沒有上一批 → NaN，呼叫端模型與基準都不算它。
- **全期平均**：只用指定的批（第⑦關＝其他 4 塊；第⑧關＝建模批）的平均；不得含要猜的批（含了＝看到答案）。
為何兩個都要比：化驗值前後批相關 ρ₁ < 0.5 時，「前一批」的均方誤差 2(1−ρ₁)σ² 比全期平均的 σ² 還大，
只贏它不代表模型有用；ρ₁ 大時反過來（審查 A 複驗 A2-S-Ŷ）。

確定性（Rule 5）：numpy／scipy（等級）與既有的軟測量，無亂數（「完全無關時」用循環平移，不抽樣）。隔離：本模組屬 batch_avm
套件——主告警路徑不得 import。
"""

from __future__ import annotations

from typing import Any, Callable

import numpy as np
from scipy.stats import rankdata

from ..config import DEFAULT, Config
from ..detectors.soft_sensor import make_soft_sensor
from ..validation.time_folds import time_block_folds
from .applicability import _param_of
from .lab_batches import shares_rows

NEAR_CONSTANT_STD = 1e-9  # 前處理：標準差小於這個值的指標當成幾乎不變（設計 §2.6）
# 「穩定」的門檻比較容許的浮點誤差（AF5a 修正回合 F6）：批數少時等級相關常常剛好等於門檻（例如 5 批時 0.2），算出來卻是
# 0.19999999999999998；不容許就被判成不到。批數在幾千批以內時，等級相關相鄰兩個可能值的差遠大於 1e-12（沒有同值時約 6÷n³）
RHO_TOL = 1e-12
MIN_HALF = 5              # 關係表：前後兩半各至少幾批才判「穩定」（實作者擇定，待主代理確認：更少時等級相關幾乎是雜訊）
TOP_N = 10                # 前後半排行的「前 10 名重疊」（設計 §2.6）
K_FOLDS = 5               # 依時間 5 塊、交錯 5 折、依月份 5 組（設計 §2.6）
MIN_PER_FOLD = 2          # 每一塊至少幾批：依時間 5 塊時至少 10 批才算成績（實作者擇定，待主代理確認）

Factory = Callable[[], Any]  # 無參數 → 還沒 fit 的模型（有 fit(X, y)、predict(X)），每一折一個新的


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


def preprocess(X, columns) -> dict:
    """前處理（設計 §2.6「計算」第 1 點；只給建模用的批）：去掉含非有限值的指標（例如變異係數遇到平均接近 0）與幾乎不變的
    指標（標準差 < ``NEAR_CONSTANT_STD``）。兩者都算不出等級相關，也沒有資訊可以進模型（PLS 遇到全常數還會丟錯）。

    「兩兩相關 ≥ 0.999 標疑似重複、自動挑選時只留欄序在前的那個」只影響自動挑選，留給 AF5b（最小版沒有自動挑選；資料品質旗標
    的「疑似重複訊號」要等 D6，設計 §2.6 第 1 點）。

    Returns:
        ``{"kept": 留下的欄名（原順序）, "dropped": {欄名: "nonfinite" | "constant"}}``。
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
    return {"kept": kept, "dropped": dropped}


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
    """「穩定」判法裡跟化驗值無關的部分先算好（平移化驗值時指標與段都不動）：前半、後半、扣各段平均後的指標等級。"""
    h = X.shape[0] // 2
    return h, seg, _rank_unit(X[:h]), _rank_unit(X[h:]), _rank_unit(_demean(X, seg))


def _three(parts: tuple, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    h, seg, z1, z2, zd = parts
    return _rho(z1, y[:h]), _rho(z2, y[h:]), _rho(zd, _demean(y, seg))


def _stable(r1: np.ndarray, r2: np.ndarray, rd: np.ndarray, thr: float) -> np.ndarray:
    """「穩定」三條都要符合（設計 §2.6，審查 A S5）：前後半同號、兩半的 |等級相關| 都 ≥ thr、扣各段平均後仍同號而且 ≥ thr。
    算不出來的（NaN）一律不穩定。剛好等於 thr 也算（容許 ``RHO_TOL`` 的浮點誤差）。"""
    s = np.sign(r1)
    ok = np.isfinite(r1) & np.isfinite(r2) & np.isfinite(rd) & (s != 0)
    lo = thr - RHO_TOL
    with np.errstate(invalid="ignore"):
        return ok & (np.sign(r2) == s) & (np.sign(rd) == s) & (np.abs(r1) >= lo) & (np.abs(r2) >= lo) & (np.abs(rd) >= lo)


def _num(v) -> float | None:
    return float(v) if np.isfinite(v) else None


def stable_null(X, y, *, segments=None, config: Config = DEFAULT) -> dict:
    """「完全無關時」會有幾個指標被判穩定（設計 §2.6，審查 A 複驗 A2-S-null）：把化驗值整串循環平移
    ``config.rank_null_shifts`` 次（第 j 次移 ⌊j × n ÷ (次數+1)⌋ 批；19 次時每次多移 n/20 批），每次照同一判法數一次。
    平移保留化驗值前後批的相關、只打斷它和指標的對應；指標與段不動。確定性、不用亂數。批數少時不重複、不為 0 的平移
    不到那麼多種，只用有的那幾種。

    Returns:
        ``{"shifts": 平移幾批, "counts": 每次判穩定的個數, "max": M（判斷用這個）, "mean": m}``；沒有平移時 max、mean 為 None。
    """
    Xa = np.asarray(X, dtype=float)
    yv = _labs(y, Xa.shape[0])
    n = yv.size
    times = int(config.rank_null_shifts)
    shifts = sorted({(j * n) // (times + 1) for j in range(1, times + 1)} - {0})
    parts = _parts(Xa, _segment_index(segments, n))
    thr = float(config.rank_stable_min_abs_rho)
    counts = [int(_stable(*_three(parts, np.roll(yv, s)), thr).sum()) for s in shifts]
    return {"shifts": shifts, "counts": counts, "max": max(counts) if counts else None,
            "mean": float(np.mean(counts)) if counts else None}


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
    平均後）與「穩定」，加上「完全無關時」的虛無分布（``stable_null``）與前後半排行的一致度、前 10 名重疊。

    Args:
        X: (n, p) 建模用的批的指標（依取樣時間排序；先過 ``preprocess``）。
        y: (n,) 化驗值。
        columns: p 個欄名（``P12__mean`` 這種）。
        segments: (n,) 每批屬於哪一段（第②關的建模區間）；None＝整份一段（扣段平均就等於全期）。

    Returns:
        dict：rows（每個指標一列：column、n、rho、rho_first、rho_second、rho_demeaned〔算不出的為 None〕、stable）、n、
        n_first、n_second、n_segments、available（前後兩半各至少 ``MIN_HALF`` 批才判穩定）、k（穩定幾個）、null
        （``stable_null``）、exceeds_null（k > M；判斷用 M 不用 m；不判時 None）、agreement、top_n、top_overlap、min_abs_rho。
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
    rows = [{"column": str(c), "n": int(n), "rho": _num(full[j]), "rho_first": _num(r1[j]), "rho_second": _num(r2[j]),
             "rho_demeaned": _num(rd[j]), "stable": bool(stable[j])} for j, c in enumerate(columns)]
    null = (stable_null(Xa, yv, segments=seg, config=config) if available
            else {"shifts": [], "counts": [], "max": None, "mean": None})
    k = int(stable.sum())
    agree, top, overlap = _agreement(r1, r2)
    return {"rows": rows, "n": int(n), "n_first": int(h), "n_second": int(n - h), "n_segments": int(seg.max()) + 1,
            "available": bool(available), "k": k, "null": null,
            "exceeds_null": None if null["max"] is None else bool(k > null["max"]),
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


def _fold_predictions(X, y, folds, *, spans, make: Factory, on_fit) -> tuple:
    """每一折輪流當考題、用其他折建模猜它；給了 ``spans``（每批的製程列範圍 [起, 迄)）時，建模的批裡和考題共用製程列的拿掉
    （考題不動；設計 §2.5、§2.6 的交界規則，與 ``time_split`` 同一個 ``shares_rows``）。回 (每批的預測值, 拿掉幾批次)。"""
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
        model = make().fit(X[train], y[train])
        pred[test] = np.asarray(model.predict(X[test]), dtype=float).ravel()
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
            on_fit=None) -> dict:
    """依時間 5 塊的成績與兩個基準（設計 §2.6「依時間 5 塊」「評分」）：切法用 ``time_block_folds``；每一塊輪流當考題，用其他
    4 塊建模（``spans`` 給了就拿掉其他塊裡和考題塊共用製程列的批）。同一組 5 塊上算兩個基準：前一批化驗值（上一批可以在前一
    塊）、全期平均（其他 4 塊的平均，照設計原文不扣共用製程列的批——對模型比較嚴）。最早那一批沒有上一批，模型與基準都不算它；
    三者用同一組被評估的批算 ``rmse_r2``。

    Args:
        make: 無參數工廠（每一折一個新模型）；None＝和正式模型同一種（``_default_make``）。
        on_fit: 每建完一個模型呼叫一次（給背景計算報進度）。

    Returns:
        ``{"model", "last_value", "mean"}``（各為 ``rmse_r2``）、n_eval、purged（各折拿掉的批次加總）、folds。

    Raises:
        ValueError: 批數少於 ``MIN_PER_FOLD × k``；輸入不合（見 ``_checked``）。
    """
    Xa, yv = _checked(X, y, spans)
    n = yv.size
    _need(n, k)
    folds = time_block_folds(n, k)
    factory = make or _default_make(config, n, Xa.shape[1])
    pred, purged = _fold_predictions(Xa, yv, folds, spans=spans, make=factory, on_fit=on_fit)
    last = np.full(n, np.nan)
    mean = np.full(n, np.nan)
    for f in range(k):
        test = np.flatnonzero(folds == f)
        ev = test[test >= 1]
        if ev.size:
            b = baselines(yv, ev, np.flatnonzero(folds != f))
            last[ev], mean[ev] = b["last_value"], b["mean"]
    ev = np.arange(1, n)
    return {"model": rmse_r2(yv[ev], pred[ev]), "last_value": rmse_r2(yv[ev], last[ev]),
            "mean": rmse_r2(yv[ev], mean[ev]), "n_eval": int(ev.size), "purged": int(purged), "folds": int(k)}


def interleaved_cv(X, y, *, k: int = K_FOLDS, make: Factory | None = None, config: Config = DEFAULT, on_fit=None) -> dict:
    """交錯切的成績（設計 §2.6「交錯切」K10）：第 i 批放第 i mod k 折，同一種模型再算一次，只當對照。不拿共用製程列的批：它就是
    要重現「隨機切」會看到的成績（試用回報：隨機切 0.47、依時間 −0.35～0.01，report.md:457-463）。被評估的批與依時間 5 塊相同
    （最早那一批不算）。

    Returns:
        ``{"model": rmse_r2, "n_eval"}``。
    """
    Xa, yv = _checked(X, y, None)
    n = yv.size
    _need(n, k)
    factory = make or _default_make(config, n, Xa.shape[1])
    pred, _ = _fold_predictions(Xa, yv, np.arange(n) % k, spans=None, make=factory, on_fit=on_fit)
    ev = np.arange(1, n)
    return {"model": rmse_r2(yv[ev], pred[ev]), "n_eval": int(ev.size)}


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
                   on_fit=None) -> dict:
    """依月份分組的成績（設計 §2.6「依月份分組」）：同一曆月的批放同一組（月份＝呼叫端用資料版本的時區算好的標籤，例如
    ``2025-03``），月份依時間（第一次出現的順序）輪流分到 k 組（第 j 個月放第 j mod k 組；月份少於 k 個時一個月一組），每組
    輪流當考題，只當對照。``spans`` 給了就照依時間 5 塊同一個規則拿掉共用製程列的批。只有一個月、或某一組輪到當考題時其他
    月份能用來建模的批不到 2 批時算不出來（回 unavailable，不丟錯：只是對照，不能讓主要成績跟著算不出來）。

    Returns:
        ``{"model": rmse_r2 或 None, "n_months", "n_groups", "n_eval", "purged", "unavailable": 白話原因或 None}``。
    """
    Xa, yv = _checked(X, y, spans)
    n = yv.size
    folds, count, groups = _month_groups(months, n, k)
    if count < 2:
        return {"model": None, "n_months": int(count), "n_groups": 0, "n_eval": 0, "purged": 0,
                "unavailable": f"只有 {count} 個月的資料，至少要 2 個月才分得了組。"}
    factory = make or _default_make(config, n, Xa.shape[1])
    try:
        pred, purged = _fold_predictions(Xa, yv, folds, spans=spans, make=factory, on_fit=on_fit)
    except _FoldTooSmall:  # 只是對照：算不出來就說，不能讓依時間 5 塊的主要成績跟著算不出來
        return {"model": None, "n_months": int(count), "n_groups": int(groups), "n_eval": 0, "purged": 0,
                "unavailable": "有一組月份輪到當考題時，其他月份能用來建模的批不到 2 批，算不出來。"}
    ev = np.arange(1, n)
    return {"model": rmse_r2(yv[ev], pred[ev]), "n_months": int(count), "n_groups": int(groups), "n_eval": int(ev.size),
            "purged": int(purged), "unavailable": None}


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
        None）、reduce_warn、available、reason（算不出時的白話原因）；available 時另有 time（``time_cv``）、interleaved
        （``interleaved_cv``）、month（``month_group_cv``）、gap（交錯 R² − 依時間 R²，算不出為 None）、gap_warn。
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
    month_fits = 0
    if months is not None:
        _f, count, groups = _month_groups(months, n, k)
        month_fits = groups if count >= 2 else 0
    total = 2 * k + month_fits
    done = [0]

    def tick() -> None:
        done[0] += 1
        if progress is not None:
            progress(done[0] / total)
    t = time_cv(Xa, yv, spans=spans, k=k, make=factory, config=config, on_fit=tick)
    inter = interleaved_cv(Xa, yv, k=k, make=factory, config=config, on_fit=tick)
    month = (month_group_cv(Xa, yv, months, spans=spans, k=k, make=factory, config=config, on_fit=tick)
             if months is not None else {"model": None, "n_months": 0, "n_groups": 0, "n_eval": 0, "purged": 0,
                                         "unavailable": "沒有月份資料。"})
    r_t, r_i = t["model"]["r2"], inter["model"]["r2"]
    gap = None if r_t is None or r_i is None else float(r_i - r_t)
    # 「差很多：模型可能只認得是哪一段期間」只在交錯切自己猜得比平均好（R² > 0）時成立；交錯切也是負的時，它連混在一起的期間都
    # 猜不準，差再多也不是「只認得段」（AF5a 修正回合 F9）
    out.update(available=True, reason=None, time=t, interleaved=inter, month=month, gap=gap,
               gap_warn=bool(gap is not None and gap > float(config.batch_interleave_gap_warn) and r_i is not None
                             and r_i > 0))
    return out
