"""依時間分塊的共用折（`validation/time_folds.py`）WHY 測試（Rule 9；設計 design_v1.md §2.6 K10、§7.2）。

marquee WHY：CV+ 的 ``fold_mode="time_block"``、CV harness 與之後第⑦關的「依時間 5 塊」都要用**同一個**
切法（``np.array_split``：連續塊、依原順序、n 不能被 K 整除時前面幾塊多 1 筆；P2-Q3 的 blocked_cv 也是
這個分法）。第一版設計寫的 ``(i×K)//n`` 在不能整除時分法不同（n=10、K=4：3,3,2,2 對 3,2,3,2）——
兩套切法並存，同一份資料在建模頁與驗證頁會切出不同的考題，成績對不上（就是「第三套」）。
"""

import numpy as np
import pytest

from health_index.validation.time_folds import time_block_folds


@pytest.mark.parametrize("n,k", [(10, 4), (23, 5), (380, 5), (149, 5), (7, 7), (5, 1)])
def test_time_block_folds_match_numpy_array_split_including_uneven(n, k):
    # WHY（K10）：每一折的成員要和 np.array_split 逐一相同，而且是依時間的連續塊（折號不遞減）。
    # (10, 4)、(23, 5) 是設計 §7.2 實算過「(i×K)//n 會切成別的樣子」的情形；拿那個式子或交錯 i mod K
    # 代替時，這兩例必紅。
    labels = time_block_folds(n, k)
    assert labels.shape == (n,)
    for f, block in enumerate(np.array_split(np.arange(n), k)):
        assert np.array_equal(np.flatnonzero(labels == f), block)
    assert np.all(np.diff(labels) >= 0)  # 連續塊：時間順序上一塊接一塊
    if (n, k) == (10, 4):
        assert [int(np.sum(labels == f)) for f in range(k)] == [3, 3, 2, 2]  # 前面幾塊多 1 筆


@pytest.mark.parametrize("n,k", [(5, 6), (5, 0), (0, 1), (3, -1)])
def test_time_block_folds_fail_loud_on_empty_or_invalid_folds(n, k):
    # WHY（Rule 12）：K > n 會有空折（那一折沒有考題），K < 1 或 n < 1 不成折；
    # 靜默回一個「看起來能用」的分割，交叉驗證就會少評或評空集合。
    with pytest.raises(ValueError):
        time_block_folds(n, k)
