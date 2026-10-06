"""2026-10 P0-8：換產品、停機時切段的共用規則（sources.segment_starts／segment_ids）WHY 測試（Rule 9）。

WHY：連續告警次數只能在「同一段」裡累加。換產品、停機之後回到 A 的第一窗，如果繼承了前段的計數，
就會把 B 的時段或停機前的狀態當成 A 的持續證據（回歸段第一窗 consecutive=6～7 的根因）。
反過來，偶爾掉一兩筆、取樣時間抖幾毫秒就切段，會把資料切碎、讓偏移永遠湊不到連續 2 段而無聲漏報。
使用者裁決（2026-10-06）：資料時間缺口 ≥ 停機門檻（預設 30 分鐘，可在畫面修改）才算停機；
短於門檻的掉筆不切段，只計數揭露。時間線、排程、資料管理用同一套規則。
"""
import numpy as np
import pandas as pd
import pytest

from health_index.deploy.sources import (SEG_CONTINUE, SEG_SHORT_GAP, SEG_START, SEG_STOP, segment_ids,
                                         segment_starts)


def _frame(times, **cols):
    data = {"timestamp": pd.DatetimeIndex(times)}
    data.update(cols)
    return pd.DataFrame(data)


def _minutes(n, start="2026-01-01"):
    return pd.date_range(start, periods=n, freq="min")


def test_category_rule_matches_the_former_data_workspace_rule():
    """WHY：產品／模式／campaign／機台換了就分段，這條規則全系統只有一套。
    這裡用資料管理原本的兩行公式（沒有時間缺口時）逐列對照，產品類規則不得因統一而改變。"""
    n = 24
    f = _frame(_minutes(n, "2026-01-01T00:00:00+00:00"), machine_id=["M1"] * n,
               grade_label=["A"] * 6 + ["B"] * 6 + ["A"] * 12,
               mode=["steady"] * 15 + ["maintenance"] * 3 + ["steady"] * 6,
               campaign_id=["c1"] * 20 + ["c2"] * 4)
    keys = ["grade_label", "mode", "campaign_id"]
    former = (f[keys].ne(f[keys].shift()).any(axis=1)
              | (f.timestamp.diff().dt.total_seconds() - 60).abs().gt(1e-6)).to_numpy()
    codes = segment_starts(f, stop_gap_minutes=30, sample_seconds=60)
    np.testing.assert_array_equal(codes > 0, former)
    assert codes[0] == SEG_START and codes[6] == SEG_START and codes[12] == SEG_START and codes[13] == SEG_CONTINUE


def test_stop_gap_splits_but_dropout_and_jitter_do_not():
    """WHY：停機 3 天的計數若照樣累加，停機前的狀態會被當成回來後的證據（FX7 a3）；
    掉一筆或毫秒抖動若切段，偏移會無聲漏報（紅隊 E4：1.5 倍取樣間隔當門檻時，掉筆 1% 就有 6/10 完全漏報）。"""
    t = list(_minutes(10))
    stop = t[:5] + [x + pd.Timedelta(days=3) for x in t[5:]]
    codes = segment_starts(_frame(stop), stop_gap_minutes=30, sample_seconds=60)
    assert codes[5] == SEG_STOP and (codes[1:5] == SEG_CONTINUE).all()
    dropout = t[:5] + t[6:]  # 少一筆：相鄰差 120 秒
    codes = segment_starts(_frame(dropout), stop_gap_minutes=30, sample_seconds=60)
    assert codes[5] == SEG_SHORT_GAP and (codes[1:] <= 0).all()
    # 29 分鐘還不算停機；剛好 30 分鐘算（≥ 門檻）
    g29 = t[:5] + [x + pd.Timedelta(minutes=28) for x in t[5:]]
    g30 = t[:5] + [x + pd.Timedelta(minutes=29) for x in t[5:]]
    assert segment_starts(_frame(g29), stop_gap_minutes=30, sample_seconds=60)[5] == SEG_SHORT_GAP
    assert segment_starts(_frame(g30), stop_gap_minutes=30, sample_seconds=60)[5] == SEG_STOP
    jitter = [x + pd.Timedelta(milliseconds=5 * (-1) ** i) for i, x in enumerate(t)]
    codes = segment_starts(_frame(jitter), stop_gap_minutes=30, sample_seconds=60)
    assert codes[0] == SEG_START and (codes[1:] == SEG_CONTINUE).all()
    with pytest.raises(ValueError, match="時間"):
        segment_starts(_frame(t[:5] + [t[2]] + t[6:]), stop_gap_minutes=30, sample_seconds=60)


def test_stop_threshold_is_the_policy_value_not_a_fixed_constant():
    """WHY：停機門檻由人員在「判斷規則設定」修改；同一個 45 分鐘缺口，門檻 30 分鐘要切、60 分鐘不切。"""
    t = list(_minutes(10))
    gap45 = t[:5] + [x + pd.Timedelta(minutes=44) for x in t[5:]]
    assert segment_starts(_frame(gap45), stop_gap_minutes=30, sample_seconds=60)[5] == SEG_STOP
    assert segment_starts(_frame(gap45), stop_gap_minutes=60, sample_seconds=60)[5] == SEG_SHORT_GAP
    with pytest.raises(ValueError):
        segment_starts(_frame(gap45), stop_gap_minutes=0, sample_seconds=60)


def test_undeclared_interval_uses_median_and_machine_change_may_restart_clock():
    """WHY：內建資料沒宣告取樣間隔時以中位數估計；多機台資料換機台時時間可能回到較早，
    那是換機台（分段），不是時間倒退錯誤。"""
    t = list(_minutes(6))
    f = _frame(t[:3] + t[:3], machine_id=["M1"] * 3 + ["M2"] * 3)
    codes = segment_starts(f, stop_gap_minutes=30)
    assert list(codes) == [SEG_START, SEG_CONTINUE, SEG_CONTINUE, SEG_START, SEG_CONTINUE, SEG_CONTINUE]
    no_time = pd.DataFrame({"grade_label": ["A", "A", "B"]})
    assert list(segment_starts(no_time, stop_gap_minutes=30)) == [SEG_START, SEG_CONTINUE, SEG_START]


def test_segment_ids_mark_inapplicable_rows_and_split_on_scope_change():
    """WHY：不適用此模型的列（其他產品）段號為 -1，前後的 A 不能是同一段。"""
    f = _frame(_minutes(9), grade_label=["A"] * 3 + ["B"] * 3 + ["A"] * 3)
    ids = segment_ids(f, stop_gap_minutes=30, applicable=(f.grade_label == "A").to_numpy())
    assert list(ids[:3]) == [0, 0, 0] and list(ids[3:6]) == [-1, -1, -1]
    assert len(set(ids[6:])) == 1 and ids[6] not in (0, -1)


def test_sampling_interval_not_shorter_than_stop_gap_is_named_not_called_shutdown():
    """WHY（驗證者 8142 回報；Rule 7／12）：每小時一筆的資料（ccpp、uci 等）在預設 30 分鐘停機門檻下，
    依使用者裁決 1 的規則，每一筆的時間差都 ≥ 門檻、全部被判成停機，一窗都評不了。規則本身不改（使用者裁決），
    但原因不能說成「因資料中斷（停機）」——真正的原因是「門檻不大於這份資料的取樣間隔」。
    stop_gap_conflict 回傳取樣間隔（秒），呼叫端據此明講並請人員到判斷規則設定調高門檻。"""
    from health_index.deploy.sources import stop_gap_conflict, stop_gap_conflict_message
    hourly = _frame(pd.date_range("2026-01-01", periods=24, freq="h"))
    assert (segment_starts(hourly, stop_gap_minutes=30)[1:] == SEG_STOP).all()  # 規則不變（使用者裁決 1）
    assert stop_gap_conflict(hourly, stop_gap_minutes=30) == 3600            # 沒宣告：用相鄰時間差中位數
    assert stop_gap_conflict(hourly, stop_gap_minutes=60) == 3600            # 剛好等於門檻也全部是停機
    assert stop_gap_conflict(hourly, stop_gap_minutes=90) is None
    assert stop_gap_conflict(_frame(_minutes(24)), stop_gap_minutes=30) is None
    assert stop_gap_conflict(_frame(_minutes(24)), stop_gap_minutes=1) == 60   # 門檻被調得比取樣間隔還短
    assert stop_gap_conflict(_frame(_minutes(24)), stop_gap_minutes=30, sample_seconds=3600) == 3600  # 有宣告用宣告值
    assert stop_gap_conflict(pd.DataFrame({"grade_label": ["A"] * 3}), stop_gap_minutes=30) is None  # 沒有時間欄
    msg = stop_gap_conflict_message(3600, 30)
    assert "停機門檻（30 分鐘）" in msg and "取樣間隔（60 分鐘）" in msg and "判斷規則設定" in msg
    assert "資料中斷（停機）" not in msg
