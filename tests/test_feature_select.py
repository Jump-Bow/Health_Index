"""精靈第⑦⑧關的兩個基準（`batch_avm/feature_select.py::baselines`）WHY 測試（Rule 9；設計 design_v1.md §2.6、§2.7）。

marquee WHY：「模型有沒有預測力」是拿模型和兩個最簡單的猜法比——前一批化驗值、全期平均。基準本身算錯，
結論就跟著錯：「前一批」錯拿到這一批自己（差一格）時基準完美、任何模型都輸；全期平均含了要猜的批時，
基準偷看到答案。兩個都要比，因為化驗值前後批相關 ρ₁ < 0.5 時「前一批」反而比全期平均差
（均方誤差 2(1−ρ₁)σ² 對 σ²），只贏它不算數；ρ₁ 大時反過來（設計 §2.7，審查 A 複驗 A2-S-Ŷ）。
（AF5a 的關係表、依時間 5 塊評分等之後加在同一個檔。）
"""

import numpy as np
import pytest

from health_index.batch_avm.feature_select import baselines


def test_last_value_is_previous_batch_across_split_and_mean_uses_only_given_batches():
    # WHY：第⑧關驗證期第一批的「上一批」是最後一個建模批；第⑦關的上一批可以在別的塊；最早那一批沒有
    # 上一批（NaN，呼叫端模型與基準都不算它）。全期平均只用指定的批（第⑧關＝建模批、第⑦關＝其他 4 塊）。
    y = np.array([1.0, 2.0, 4.0, 8.0, 16.0, 32.0])
    valid = baselines(y, eval_idx=[4, 5], mean_idx=[0, 1, 2, 3])     # 前 4 批建模、後 2 批驗證
    assert valid["last_value"].tolist() == [8.0, 16.0]                # 驗證第一批的上一批＝最後一個建模批
    assert valid["mean"].tolist() == [3.75, 3.75]                     # 只用建模批
    block = baselines(y, eval_idx=[0, 1, 2], mean_idx=[3, 4, 5])     # 第一塊當考題、其他塊算平均
    assert np.isnan(block["last_value"][0]) and block["last_value"][1:].tolist() == [1.0, 2.0]
    assert block["mean"].tolist() == pytest.approx([56.0 / 3] * 3)
    later = baselines(y, eval_idx=[2, 3], mean_idx=[0, 1, 4, 5])     # 中間一塊：上一批在前一塊
    assert later["last_value"].tolist() == [2.0, 4.0]


@pytest.mark.parametrize("y,kw", [
    (np.arange(6.0), dict(eval_idx=[4, 5], mean_idx=[3, 4])),        # 平均含了要猜的批（偷看答案）
    (np.arange(6.0), dict(eval_idx=[4, 5], mean_idx=[])),            # 沒有批可算平均
    (np.arange(6.0), dict(eval_idx=[6], mean_idx=[0, 1])),           # 索引越界
    (np.arange(6.0), dict(eval_idx=[-1], mean_idx=[0, 1])),          # 負索引會被 numpy 當成從尾端算
    (np.array([1.0, np.nan, 3.0]), dict(eval_idx=[2], mean_idx=[0])),  # 沒量到的化驗值不能當基準
])
def test_baselines_fail_loud_on_leaky_or_invalid_input(y, kw):
    # WHY（Rule 12）：這些情況算出來的基準都不是「最簡單的猜法」，而是偷看答案或拿錯批；
    # 靜默給一個數字，第⑧關的「贏／沒贏」就會跟著錯。
    with pytest.raises(ValueError):
        baselines(y, **kw)


@pytest.mark.parametrize("kw,msg", [
    (dict(eval_idx=[False, False, False, False, True, True], mean_idx=[2, 3]), "布林遮罩"),   # 遮罩當考題
    (dict(eval_idx=[4, 5], mean_idx=[True, True, True, True, False, False]), "布林遮罩"),     # 遮罩當平均
    (dict(eval_idx=[4.0, 5.0], mean_idx=[0, 1]), "整數位置"),                                 # 浮點數位置
])
def test_baselines_reject_boolean_masks_and_non_integer_indices(kw, msg):
    # WHY（Rule 12；AF1 驗證後補）：呼叫端很容易把「哪幾批是考題」的布林遮罩直接傳進來；轉成整數時
    # True/False 會變成位置 1／0，基準就靜默拿第 0、1 批去猜（這幾例舊寫法都不報錯，回一組錯的數字）。
    # 浮點數位置也會被截斷成別的批。一律要求整數位置，fail loud；遮罩要明講是遮罩，呼叫端才知道怎麼改。
    with pytest.raises(ValueError, match=msg):
        baselines(np.arange(6, dtype=float), **kw)
