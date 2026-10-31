"""精靈第⑦⑧關的評分零件（設計 docs/handoff/designs/analyst_flow/design_v1.md §2.6、§2.7）。

AF1 先做兩個基準（``baselines``）；關係表、依時間 5 塊評分、交錯與依月份對照等（AF5a）、PCA／逐步迴歸
（AF5b）之後加在本檔。依時間的折一律用 ``validation/time_folds.py``（不寫第三套切法）。

兩個最簡單的猜法，模型要贏過才算有預測力（設計 §2.7，K5）：
- **前一批化驗值**：每一批猜「依時間的上一批」的實測值。第⑦關（依時間 5 塊）上一批可以在別的塊；
  第⑧關驗證期第一批的上一批是最後一個建模批。最早那一批沒有上一批 → NaN，呼叫端模型與基準都不算它。
- **全期平均**：只用指定的批（第⑦關＝其他 4 塊；第⑧關＝建模批）的平均；不得含要猜的批（含了＝看到答案）。
為何兩個都要比：化驗值前後批相關 ρ₁ < 0.5 時，「前一批」的均方誤差 2(1−ρ₁)σ² 比全期平均的 σ² 還大，
只贏它不代表模型有用；ρ₁ 大時反過來（審查 A 複驗 A2-S-Ŷ）。

確定性（Rule 5）：純 numpy、無亂數。隔離：本模組屬 batch_avm 套件——主告警路徑不得 import。
"""

from __future__ import annotations

import numpy as np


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
