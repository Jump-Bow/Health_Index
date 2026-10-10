"""測試專用：每窗的**真值分組**（2026-10 P1-6 批次 A2；設計 p1/reentry/design_final3.md §6.2，GAP-11）。

畫面與 CSV 已不再帶 ``region``（舊規則照產品代號與標準答案貼「乾淨回歸」，鋼廠 584 窗標了 351 個，資料根本沒換過線），
改用計算出的換線回來判定（``reentry``）。但不少測試仍要用標準答案把窗分組，驗證偵測器在已知正常／已知偏移的窗上
表現不同（DoD-1／DoD-2／DoD-3）——這是測試的權利，不是畫面的。所以把舊 ``score_timeline`` 內 ``region()`` 的四分組
邏輯**原樣搬到這裡**，只給測試用。
"""
import numpy as np

from health_index.interface import GRADE_LABEL


def truth_label(gt, frame, start, end):
    """窗 [start, end) 的真值分組（原樣搬自 HEAD 3470448 ``demo.score_timeline`` 的 ``region()``）：

    全在真值正常段 → ``golden``；含真值偏移 → ``drift``；窗起點的產品＝第一個 golden 列的產品 → ``clean_reentry``；
    否則 ``other``。沒有 drift_mask 視為全 False（與舊程式相同）。

    ``clean_reentry`` 在這裡是**測試用的真值分組**（同產品、非 golden、非偏移），不是畫面上的換線回來判定，
    也不檢查有沒有真的換過線。"""
    gm = np.asarray(gt.golden_mask, dtype=bool)
    dm = np.asarray(gt.drift_mask, dtype=bool) if gt.drift_mask is not None else np.zeros(len(frame), bool)
    grade = frame[GRADE_LABEL].to_numpy() if GRADE_LABEL in frame.columns else None
    golden_label = grade[np.flatnonzero(gm)[0]] if (grade is not None and gm.any()) else None
    s, e = int(start), int(end)
    if gm[s:e].all():
        return "golden"
    if dm[s:e].any():
        return "drift"
    if grade is not None and golden_label is not None and grade[s] == golden_label:
        return "clean_reentry"
    return "other"
