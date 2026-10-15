"""H7b 自動建議開始計算前先估算記憶體（使用者 2026-10-16 裁決「H7b  依照這邊說明建議，先估算」；規格 docs/handoff/specs/H7b.md）——WHY 測試（Rule 9）。

WHY 總述：A4b 只在變點計算真的報錯時改成中文並指路；但記憶體夠大的電腦（開發機 31 GB）選 7.5 萬、10 萬列的檔時不報錯，
而是要了 23～39 GB 開始換頁，中文說明出不來、畫面停在建模第①關（選資料那一下就開始算）。使用者裁決：開始算之前依筆數
估算（約 20×筆數² 位元組），超過這台電腦實體記憶體的 60% 就不算，直接中文說明並指路「進階：自選連續區間」；算得動時
結果與現在逐位相同（H7「自動選段先不改」仍成立）。測試用 monkeypatch 假的記憶體大小與小筆數，不真的配置大陣列。
偵測器數學、自動選段的算法都不改（Rule 5）。
"""
import ctypes
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from frontend import workbench as wb
from health_index.adapters import dataframe as _df
from health_index.deploy import demo
from health_index.deploy import workspace_datasets as wsd
from test_tf2_first_import_and_build import _OPTS, _steady_own, _text
from test_workspace_datasets import FEATURES, W, _wizard

# 600 筆：估算峰值＝20×600²＝7,200,000 位元組；60% 門檻的邊界＝實體記憶體 12,000,000 位元組（剛好等於時算得動）
_EST_600 = 7_200_000


def _spy(seen, cut=300):
    def change_points(X, config=None):
        seen.append(len(X))
        return [cut]
    return change_points


def test_th7b_1_too_long_for_this_computer_is_refused_before_computing_and_points_to_a_manual_range(tmp_path, monkeypatch):
    """T-H7b-1 WHY：開發機選大檔時沒有報錯、而是換頁停住，A4b 的「失敗才說明」出不來。要：變點計算**開始之前**依筆數估算，
    超過這台電腦實體記憶體的 60% 就不呼叫變點計算（不配置任何大陣列），直接拋 AutoSuggestFailed（白話：筆數、估計要多少
    記憶體、這台電腦有多少、所以沒有開始算；結尾＝指路句），第②關照 A4b 的黃框顯示（第①關選資料就會走到這裡，三條路
    都經 auto_golden）。門檻是使用者照建議同意的數字：剛好等於 60% 算得動、少 1 位元組就不算——比例或係數寫錯都會紅。
    反向（算得動時結果逐位不變）：邊界上照舊整段送進變點計算、選段照變點切；乾淨資料不夠切兩段時本來就不算變點，
    記憶體再小也照舊整段建議，不能被擋。"""
    o = _steady_own(tmp_path, monkeypatch)
    ui = _wizard(o, monkeypatch)
    seen: list = []
    monkeypatch.setattr(_df, "detect_change_points", _spy(seen))
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 11_999_999)
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    err = info.value
    assert seen == []  # 沒有開始算（拿掉預判 → 變點計算被呼叫，這裡紅）
    assert isinstance(err, ValueError) and err.memory is True and err.rows == 600
    text = str(err)
    assert "600 筆" in text and "記憶體" in text and "沒有開始計算" in text and f"{wsd.MEMORY_PERCENT}%" in text, text
    assert text.endswith(wsd.MANUAL_RANGE_HINT) and "Unable" not in text, text
    assert err.detail.startswith("事先估算") and f"{_EST_600:,}" in err.detail and "11,999,999" in err.detail, err.detail
    # 第②關（第①關選資料時就會算這一支）：A4b 的黃框＋指路，系統訊息小字是估算，不是英文
    pv = demo.dataset_preview(o["name"])
    for mode in ("auto", "auto_long"):
        out = _text(ui._golden_preview(mode, [0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
        main, _sep, sysmsg = out.partition("系統訊息（回報問題時可附上）：")
        assert wb.AUTO_FAILED_TITLE in main and "自選連續區間" in main and "600 筆" in main, out
        assert sysmsg.startswith("事先估算"), out
    assert seen == []
    # 邊界：剛好 60% → 算得動，結果與現在逐位相同
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 12_000_000)
    assert np.flatnonzero(wsd.auto_golden(o["name"], "stable", window=W)).tolist() == list(range(300))
    assert seen == [600]
    # 乾淨資料切不出兩段（200 筆 < 2×120）：本來就不算變點，記憶體再小也照舊整段建議
    short = _steady_own(tmp_path, monkeypatch, n=200, sub="short")
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 1)
    assert np.flatnonzero(wsd.auto_golden(short["name"], "stable", window=W)).tolist() == list(range(200))
    assert seen == [600]


def test_th7b_2_unreadable_memory_assumes_8_gib_instead_of_skipping_the_estimate(tmp_path, monkeypatch):
    """T-H7b-2 WHY：讀不到這台電腦的記憶體大小時，若當成「不估算」就回到換頁停住的老問題；若當成「一律不算」又會讓
    小資料也沒有建議。擇定：當成 8 GiB 估算（算得動的最長約 16,052 筆），訊息照實寫「讀不到」。"""
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: None)
    assert wsd._memory_too_small(16_052) is None
    assert wsd._memory_too_small(16_053) == (20 * 16_053 ** 2, None)
    o = _steady_own(tmp_path, monkeypatch)
    seen: list = []
    monkeypatch.setattr(_df, "detect_change_points", _spy(seen))
    assert np.flatnonzero(wsd.auto_golden(o["name"], "stable", window=W)).tolist() == list(range(300))
    assert seen == [600]  # 讀不到不等於一律不算
    monkeypatch.setattr(wsd, "FALLBACK_PHYSICAL_BYTES", 11_999_999)
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    assert seen == [600]
    assert "讀不到" in str(info.value) and str(info.value).endswith(wsd.MANUAL_RANGE_HINT), str(info.value)
    assert "讀不到" in info.value.detail, info.value.detail


def test_th7b_3_this_computer_memory_is_actually_read():
    """T-H7b-3 WHY：讀法寫錯（例如 Windows 結構少一欄、沒填長度）時會靜靜回 None、每台電腦都被當成 8 GiB——開發機
    31 GB 上今天算得出來的 2.9 萬列（S60）會變成沒有建議，結果被改掉卻沒人發現。執行測試的這台電腦一定讀得到。"""
    total = wsd._physical_memory_bytes()
    assert total is not None and 2 ** 30 <= total < 2 ** 50, total


def test_th7b_4_estimate_counts_the_rows_sent_to_the_calculation_not_the_whole_file(tmp_path, monkeypatch):
    """T-H7b-4 WHY：真實工廠的檔案開頭常有開機或無效值，最早一段乾淨資料比整份檔短很多；變點計算只算那一段，估算也只能
    看那一段。拿整份檔的筆數估算，會把其實算得動的資料擋掉、結果被改——其他測試的乾淨段就是整份檔，抓不到這種錯。"""
    o = _steady_own(tmp_path, monkeypatch)
    seen: list = []
    monkeypatch.setattr(_df, "detect_change_points", _spy(seen))
    monkeypatch.setattr(wsd, "clean_runs", lambda fr, cols, cadence: [(100, 600)])
    # 60%＝6,000,000：送進計算的 500 筆估 5,000,000（算得動）；整份 600 筆估 7,200,000（會被擋）
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 10_000_000)
    wsd.auto_golden(o["name"], "stable", window=W)
    assert seen == [500]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 的讀法（GlobalMemoryStatusEx）")
def test_th7b_5_compares_total_physical_memory_not_what_is_free_right_now(monkeypatch):
    """T-H7b-5 WHY：比的是實體記憶體總量（規格 §11 D6），同一台電腦每次結果相同、回報可重現。誤讀成「當下可用量」
    或分頁檔時，開發機忙的時候今天算得出來的 S60 會被靜靜擋掉、結果被改，T-H7b-3（只看數字合不合理）抓不到。
    假的 kernel32 讓三個欄位各給不同的值，只有讀總量才對；沒填結構長度（Windows 會讀取失敗）也在這裡紅。"""
    def fake(ref):
        st = ref._obj
        assert st.dwLength == ctypes.sizeof(st), st.dwLength
        st.ullTotalPhys, st.ullAvailPhys, st.ullTotalPageFile = 111 * 2**30, 7 * 2**30, 222 * 2**30
        return 1

    monkeypatch.setattr(ctypes.windll, "kernel32", SimpleNamespace(GlobalMemoryStatusEx=fake))
    assert wsd._physical_memory_bytes() == 111 * 2**30
