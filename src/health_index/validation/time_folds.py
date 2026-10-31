"""依時間分塊的折（共用切法；設計 docs/handoff/designs/analyst_flow/design_v1.md §2.6 K10、§2.7）。

為何存在：CV+ 的 ``fold_mode="time_block"``（``detectors/conformal_cv.py``）、CV harness
（``validation/cv_harness.py``）與之後精靈第⑦關的「依時間 5 塊」都用**同一個**切法，不寫第三套。
時間相依的資料（例如化驗值前後批相關）若用交錯折，相鄰的批同時出現在建模與考題裡，成績與可信帶都會
高估（試用回報 report.md:457-474 實測）；依時間連續塊讓每一折考的都是「沒看過的一整段時間」。

切法：照 ``np.array_split(np.arange(n), k)``——連續塊、依原順序，n 不能被 k 整除時**前面幾塊多 1 筆**
（例：n=10、k=4 → 3,3,2,2）。P2-Q3 的 blocked_cv 也是這個分法（``designs/p2/design_final.md:393-395``）。
第一版設計寫的 ``(i×k)//n`` 在不能整除時分法不同（n=10、k=4 → 3,2,3,2；設計 §7.2 實算），不採用。

前提：列已依時間排序（呼叫端負責；本函式只依位置切）。確定性、無亂數（Rule 5）。
只依賴 numpy：連續路徑引用本檔不會連帶載入 CV harness 或 CV+。
"""

from __future__ import annotations

import numpy as np


def time_block_folds(n: int, k: int) -> np.ndarray:
    """第 i 筆所屬的折號（0..k−1）：``np.array_split`` 的連續塊，前面幾塊多 1 筆。

    Args:
        n: 筆數（≥ 1），依時間排序。
        k: 折數（1 ≤ k ≤ n）。

    Returns:
        長度 n 的整數陣列（不遞減）；折 f 的成員＝``np.array_split(np.arange(n), k)[f]``。

    Raises:
        ValueError: n < 1、k < 1 或 k > n（會有空折＝那一折沒有考題，不成交叉驗證；fail loud）。
    """
    n, k = int(n), int(k)
    if n < 1 or k < 1 or k > n:
        raise ValueError(f"依時間分塊不成立：n={n}, k={k}（需 1 ≤ k ≤ n）")
    folds: np.ndarray = np.empty(n, dtype=int)
    for f, idx in enumerate(np.array_split(np.arange(n), k)):
        folds[idx] = f
    return folds
