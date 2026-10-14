"""TF-1 下鑽說法照實（docs/handoff/trial_first_plan.md §3.2 第 1 列；規格 docs/handoff/specs/TF-1.md）——WHY 測試（Rule 9）。

WHY 總述：「點一段看是哪個參數」是主要功能的最後一步（試用清單 C09、C10）。兩個說法會讓試用者在真實資料上被誤導：
- 產線頁點到**製程參數沒觸發**的段，一般檢視照樣寫「優先核對的製程參數」、偏高偏低一句（主因 |z| < 1 時是「關係改變」）、
  標「最嚴重的一段」「在異常前後」的趨勢圖——把健康的段講成有問題。13a 的探針：60 個時段有 53 個沒觸發，53 個都會
  這樣寫；synthetic 線 25 段裡 9 段沒觸發，9 段都是。改成比照 13a 檢查報告：沒觸發只寫判定與一句「不列參數排行」。
  觸發的段說法不動（T-I2 照舊鎖住「關係改變」與圖註）。
- 正常期間完全不動的參數（例如閥位在正常基準段前半固定），偵測器存的正常波動只剩避免除以 0 的下限 1e-9，之後一動
  就寫「約高於正常 300000000.0 個波動」（試用指南「約 10 億」）。改寫「正常期間幾乎不變動，無法換算成幾個正常波動」，
  偏高偏低、這段平均與正常約多少照寫；z 與偵測都不改（Rule 5）。

設計：docs/handoff/trial_first_plan.md §3.2、§6 第 7 點、§10；docs/handoff/designs/p1/uiflow_G4b_design.md §8-8 (b)；
docs/handoff/post_p2_plan.md「P1 留下、尚未排批的小問題」（UI-L3 收尾、13a 設計時發現 (1)）。
"""
import os
import re
import time
import warnings
from pathlib import Path

import numpy as np

from frontend import demo_app as ui
from frontend import fleet, workbench as wb
from health_index.deploy import demo, episodes
from health_index.detectors.mspc import MSPCModel
from test_line_page_l3 import _graphs, _point_ui, _text, line  # noqa: F401（line 是 pytest 夾具）

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；本檔會 import demo_app、建產線，再確認一次不是專案的 data/
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))

# 「約 3.2 個波動」「約 300000000.0 個正常波動」這種「數字＋個波動」；NEAR_CONSTANT_TEXT 的「幾個正常波動」不算
_COUNT = re.compile(r"\d\s*個(正常)?波動")
_NEAR = "正常期間幾乎不變動，無法換算成幾個正常波動"  # 畫面原文（規格 §3.2）


def test_ttf1_1_untriggered_window_on_the_line_page_is_not_described_as_a_problem(line, monkeypatch):
    """T-TF1-1 WHY：製程參數沒觸發的段排出來的第一名只是「這一段裡相對最大」，它本身幾乎都不偏（|z| < 1），照舊寫「優先
    核對的製程參數」「關係改變」「最嚴重的一段」「在異常前後」，值班會把健康的段當成要查的偏移。一般檢視只寫判定（未觸發）
    與一句「這一段的製程參數沒有觸發，不列參數排行、請點黃色或紅色的點」，不畫主因趨勢。禁字比照 13a 檢查報告的
    T-PR4(b)（異常在於、關係改變、主因參數、一起偏的參數）再加產線頁獨有的幾個。既有測試只點觸發的段（T-I2、T-I9），
    走不到這個分支。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    s, e = 0, 60  # synthetic 正常基準段裡的一段
    d = demo.window_detail(bundle["bundle_path"], "synthetic", s, e)
    assert not d["alarm"] and abs(d["direction"]["z"]) < 1, d["direction"]  # 前置：沒觸發；舊寫法會說「關係改變」
    pts = [{"start": s, "end": e, "ts": "2026-01-01 21:00:00", "evaluated_at": "2026-01-01 21:59:00"}]
    click = {"points": [{"x": "2026-01-01 21:00:00", "customdata": [None, None, None, None, s, e - s]}]}
    view = ui._detail(click, "operator", bundle, "synthetic", 60, pts, {"key": wb.run_key(bundle), "at": time.time()})
    text = _text(view)
    for word in ("優先核對", "偏高偏低", "異常在於", "關係改變", "主因", "最嚴重", "在異常前後", "一起偏的參數"):
        assert word not in text, (word, text)
    assert _graphs(view) == []
    assert "製程參數：未觸發" in text and wb.WINDOW_NOT_TRIGGERED in text, text
    assert wb.WINDOW_NOT_TRIGGERED == ("這一段的製程參數沒有觸發，不列參數排行；要看是哪些參數偏了，請點時間線上黃色或紅色的點"
                                       "（有觸發的時段）。")


def _fit_with_a_parameter_that_never_moved(level, rng):
    """3 個會動的參數＋1 個正常基準段完全不動的參數（例如閥位固定），用真的偵測器建模。"""
    X = np.column_stack([rng.normal(size=(5760, 3)), np.full(5760, level)])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # 常數欄讓基準段病態，偵測器照實警告；不是本測試要看的
        return MSPCModel().fit(X)


def test_ttf1_2_parameter_that_never_moved_in_the_normal_period_is_not_given_a_count_of_fluctuations():
    """T-TF1-2 WHY：正常基準段裡完全不動的參數，偵測器存的正常波動只剩避免除以 0 的下限（1e-9，加上浮點捨入誤差），之後
    一動就是「約高於正常 300000000.0 個波動」——看起來像系統壞了，現場也沒辦法拿它判斷。用真的偵測器（不是手填 1e-9）
    確認門檻蓋得到它實際存下的值：數值不是整數時有捨入誤差（150.6333 → 1.011e-9）、數值很大時更大（1.23e9 → 約 1.2e-4，z 約 8000）、
    正常平均＝0（閥全關）時正常波動就是下限本身（只用相對門檻會漏）。
    四個顯示處（待辦存的句子、告警列與待辦卡、主因卡的偏多少、主因卡）都不能寫數字＋「個波動」，偏高偏低與兩個數字照寫。
    反過來，正常波動小但真的在動的參數（0.00002；平均 101325、波動 0.05）照舊寫幾個正常波動——門檻放太寬會吃掉真的數字。
    與 T-I1（test_line_page_l3）的差別：T-I1 手填 1e-9 只鎖小數位數，句子裡的「約 N 個波動」它不檢查。"""
    rng = np.random.default_rng(5)
    for level in (2.5, 150.6333, 1.23e9 + 0.7, 0.0):
        m = _fit_with_a_parameter_that_never_moved(level, rng)
        win = np.column_stack([rng.normal(size=(60, 3)), np.full(60, level + 1.0)])
        assert int(np.argmax(m.rbc_spe(win).mean(axis=0))) == 3  # 前置：偵測器把它排第一（它真的動了）
        d = episodes.direction_of(m.mean_, m.std_, win, 3, variable="HV900", column_name="HV900")
        assert abs(d["z"]) > 1000, (level, d)  # 前置：z 是除以下限（＋捨入誤差）的結果
        shown = (d["text"], wb.direction_line(d, "%"), wb.direction_detail(d, "%"),
                 _text(wb.instrument_card({"direction": d}, unit="%")))
        for s in shown:
            assert not _COUNT.search(s) and _NEAR in s, (level, s)
        assert episodes.near_constant(d), (level, d)
        assert d["text"].startswith("HV900 高於正常（這段平均 ") and wb.direction_detail(d, "%").startswith("偏高：這段平均 ")
    # 文字原文（規格 §3 畫面文字）：沒動的那一段也照寫「沒有明顯偏高或偏低」
    up = episodes.direction_of(np.array([2.5]), np.array([1e-9]), np.array([[2.8]] * 2), 0, variable="HV900",
                               column_name="HV900")
    assert up["text"] == "HV900 高於正常（這段平均 2.8000，正常約 2.5000；正常期間幾乎不變動，無法換算成幾個正常波動）"
    assert wb.direction_detail(up, "%") == ("偏高：這段平均 2.8000 %，正常約 2.5000 %，高了 0.3000 %"
                                            "（正常期間幾乎不變動，無法換算成幾個正常波動）")
    same = episodes.direction_of(np.array([2.5]), np.array([1e-9]), np.array([[2.5]] * 2), 0, variable="HV900",
                                 column_name="HV900")
    assert same["text"] == ("HV900 的數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，正常期間幾乎不變動，"
                            "無法換算成幾個正常波動），異常在於它和其他參數的關係改變")
    assert wb.direction_detail(same, "").startswith("數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，"
                                                    "正常期間幾乎不變動，無法換算成幾個正常波動；未宣告單位）。")
    # 反向：小但真的在動 → 照舊寫幾個正常波動
    for mean, sd, x, count in ((0.95231, 2e-5, 0.95234, "1.5"), (101325.0, 0.05, 101325.1, "2.0")):
        d = episodes.direction_of(np.array([mean]), np.array([sd]), np.array([[x]] * 2), 0, variable="p", column_name="p")
        assert not episodes.near_constant(d), d
        assert d["text"].startswith(f"p 約高於正常 {count} 個波動") and f"（約 {count} 個正常波動" in wb.direction_detail(d, "")
        assert _NEAR not in d["text"] + wb.direction_detail(d, "")
    # 舊紀錄（L3 之前，沒有 normal_sd）：不猜，照舊
    assert not episodes.near_constant({"variable": "p", "z": 300000000.0, "text": "p 約高於正常 300000000.0 個波動"})
    assert episodes.NEAR_CONSTANT_TEXT == _NEAR
