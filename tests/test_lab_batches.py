"""AF2（施工圖 docs/handoff/specs/W3a.md 第 2.1 版）以化驗切批：例行規則、時窗與延遲、逐參數完整度、分割點 WHY 測試（Rule 9）。

WHY 總述：分析師的品質建模流程要「每筆例行化驗（Y）綁取樣前一段製程資料（X）當一批」。例行與加測分錯，一筆化驗就配到
別的時段（試用回報 13 批中 3 批配錯，report.md:443）；時窗多取一格，就把取樣之後的製程算進來；只數列數，PI 格點資料
永遠「完整」；停機、跨產品的批混進建模，統計量不可比；分割點看了化驗值或 Gold，驗證就不公正。這些測試在下列任一情況回來時
必須失敗：同一筆化驗當兩批、重量把例行換掉而沒有記號、時窗碰到取樣之後、缺值或停機的批被當可用、框選只排掉一半、
分割點隨化驗值或 Gold 改變、共用製程列同時在建模與驗證兩邊、「兩次例行化驗之間」的段重疊或留縫。

新模組在未改的程式上不存在：本檔頂端只 import 既有模組與 ``lab_fixtures``；新模組在測試裡才取（``importlib``），收集不會失敗、
每條各自紅在 ``ModuleNotFoundError``；``workspace_datasets.lab_samples`` 紅在 ``AttributeError``（W3a §6.0）。既有測試
（test_batch_selection、test_batch_features、test_batch_wizard、test_batch_quality、test_workspace_datasets、
test_data_workspace_lab）都沒有以化驗切批、例行分類、逐參數完整度、分割點的測試（W3a §6.0 撰寫者查過，實作者再查一次）。
統計測試用固定種子 0～4；每種子的參考值是 W3a §3.5 表 3-2（第二版），實作結果不同時先查夾具與規則，不得直接放寬上限。
「第 d 天」＝以 2025-01-01 為第 0 天的當地（台灣）日；格點都從第一筆化驗的前一天開始，讓第一批的時窗完整。
"""
import importlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import lab_fixtures as fx

TZ = 'Asia/Taipei'
START = '2025-01-01'
MIN = 60 * 10**9
HOUR = 60 * MIN
# T-B：U1 縮成 365 天、2 次停機（W3a §3.5 表 3-2 的 T-B 欄，T-W3a-3、-8 共用）
TB = dict(days=365, hhmm='04:00', jitter_minutes=30, remeasure=(0.33, 20, 120), extras_per_week=0.3,
          extra_hours=(6, 20), missing_frac=0.03, shutdowns=((60, 120), (200, 245)), shutdown_sample_frac=0.12)
REVIEW_KEEP = ('usable', 'not_steady', 'cross_product')


def _lb():
    return importlib.import_module('health_index.batch_avm.lab_batches')


def _rc():
    return importlib.import_module('health_index.batch_avm.recipe')


def _ls():
    return importlib.import_module('health_index.batch_avm.lab_source')


def _rule(**kw):
    kw.setdefault('timezone', TZ)
    return _lb().LabRule(**kw)


def _m(day, hhmm='04:00'):
    """第 day 天 hh:mm 的當地分鐘（以 2025-01-01 00:00 起算）。"""
    h, m = hhmm.split(':')
    return int(day) * 1440 + int(h) * 60 + int(m)


def _local(day, hhmm='04:00'):
    return pd.Timestamp(START) + pd.Timedelta(minutes=_m(day, hhmm))


def _t(day, hhmm='04:00', tz=TZ):
    """第 day 天 hh:mm（當地）的 UTC 時刻。"""
    return _local(day, hhmm).tz_localize(tz).tz_convert('UTC')


def _grid(first_day, last_day, **kw):
    """第 first_day 天 00:00～第 last_day 天 23:50 的 10 分鐘格點 → (格點, 格點起日字串)。"""
    g0 = (pd.Timestamp(START) + pd.Timedelta(days=first_day)).strftime('%Y-%m-%d')
    return fx.process_grid(days=last_day - first_day + 1, start=g0, **kw), g0


def _r(g0, day, hhmm='04:00'):
    """第 day 天 hh:mm 是格點（起日 g0）的第幾列。"""
    return fx.row_of(_local(day, hhmm), start=g0)


def _classify(samples, tz=TZ, **kw):
    return _lb().classify_lab_samples(samples, _rule(timezone=tz, **kw), item='純度')


def _wrong(samples, res):
    """分類結果（例行／不是例行）和生成真值不同的每一列（W3a §3.5 的「錯」；一次換錯算 2 筆）。"""
    rows = res['rows']
    assert list(rows['sample_time']) == list(samples['sample_time'])  # 列的順序＝依（時間, 序號）
    return (rows['kind'] == 'routine').to_numpy() != (samples['truth'] == 'routine').to_numpy()


def _row(out, day, hhmm='04:00'):
    """batch_rows 裡取樣時間是第 day 天 hh:mm 的那一列。"""
    br = out['batch_rows']
    hit = br[br['sample_time'] == _t(day, hhmm)]
    assert len(hit) == 1, (day, hhmm, len(hit))
    return hit.iloc[0]


def _codes(warnings):
    return {w['code'] for w in warnings}


def _batches(grid, samples, rule=None, params=fx.PARAMS, *, src_kw=None, **kw):
    src = fx.source_from_grid(grid, samples, **(src_kw or {}))
    return _lb().lab_batches(src, rule or _rule(), params, **kw)


def _iso(ts):
    return pd.Timestamp(ts).tz_convert('UTC').isoformat()


# ---------------------------------------------------------------- 例行規則（W3a §3）

def test_routine_rule_error_rate_stays_low_on_the_design_schedule():
    """T-W3a-1 WHY：設計 §2.3 原本假設的排程（每天 08:00±1 小時例行、每週約 2 筆全天隨機加測、缺 5% 例行日）上，例行與加測
    分錯，就是一筆化驗配到別的時段的製程資料。第一版「與上一筆相隔 ≥ 20 小時」每種子錯 27～49 筆（W3a 表 3-2）；只驗「有分類
    輸出」的測試，全部判同一類也會綠。另鎖：同一筆化驗不得被兩個時段選中（08:00 台灣＝UTC 00:00，日界附近最容易重複）。
    既有測試沒有覆蓋（新功能）。"""
    errs = []
    for s in range(5):
        smp = fx.lab_schedule(s)
        res = _classify(smp)
        errs.append(int(_wrong(smp, res).sum()))
        assert res['slots']['sample_id'].dropna().is_unique
    assert max(errs) <= 20 and sum(errs) <= 60, errs  # 參考 [4, 9, 5, 12, 7] 合計 37（W3a 表 3-2 第二版）


def test_routine_rule_survives_a_first_extra_a_cold_start_and_a_long_gap():
    """T-W3a-2 WHY：「上一筆＋24 小時」的鏈式規則第一筆選錯就整段回不來（W3a 表 3-2 T-C 種子 1 錯 311 筆；D-6 鏈式 41 筆）；
    資料開頭（W3a Q3）與長停機後沒有足夠的前 30 天時，例行時刻不能亂跳（D-4′：拿掉「最近 10 筆」改用開頭 10 筆會錯 2 筆）；
    化驗太少時要照實說、不能整頁壞掉（不丟例外、全部列出、0 批）。既有測試沒有覆蓋（新功能）。"""
    # D-6：第 0 天 13:17、15:40、19:05 三筆加測，第 1～40 天每天 04:00
    ex = [_m(0, '13:17'), _m(0, '15:40'), _m(0, '19:05')]
    rt = [_m(d) for d in range(1, 41)]
    smp = fx.samples_at(ex + rt, truth=['extra'] * 3 + ['routine'] * 40)
    res = _classify(smp)
    assert int(_wrong(smp, res).sum()) == 0
    assert not (res['rows']['kind'] == 'unclassified').any()
    # D-4′：第 0～39 天 08:00、第 40～79 天 04:00、停 90 天、第 170～209 天 04:00，第 170 天 07:30 另一筆
    rt = [_m(d, '08:00') for d in range(40)] + [_m(d) for d in range(40, 80)] + [_m(d) for d in range(170, 210)]
    smp = fx.samples_at(rt + [_m(170, '07:30')], truth=['routine'] * len(rt) + ['extra'])
    assert int(_wrong(smp, _classify(smp)).sum()) == 0
    # 只有 3 天有化驗（3 筆）→ 不丟錯、3 筆都 unclassified、0 批、提醒 too_few_samples
    grid, _g0 = _grid(-1, 3)
    out = _batches(grid, fx.samples_at([_m(d) for d in range(3)]))
    assert list(out['batch_rows']['kind']) == ['unclassified'] * 3
    assert list(out['batch_rows']['reason']) == ['unclassified'] * 3
    assert out['spans'] == [] and out['batch_ids'] == [] and len(out['y']) == 0
    assert 'too_few_samples' in _codes(out['warnings'])
    assert out['summary']['n_unclassified'] == 3 and out['summary']['n_kept'] == 0
    text = next(w['text'] for w in out['warnings'] if w['code'] == 'too_few_samples')
    assert '只有 3 天有有效化驗值（少於 5 天）' in text
    assert _lb().reason_text('unclassified', _rule()) == '有化驗值的日子少於 5 天，判斷不出例行時刻，未使用'
    src3 = fx.source_from_grid(grid, fx.samples_at([_m(d) for d in range(3)]))  # 0 批時照配方算：表有這些欄、0 列
    res = _rc().apply_recipe(src3, _rc().build_recipe(src3, _rule(), fx.PARAMS, ('mean', 'count')))
    assert len(res['xs']) == 0 and list(res['xs'][res['xs_cols']].columns) == res['xs_cols'] and len(res['xs_cols']) == 8


def test_routine_rule_keeps_the_original_when_a_remeasure_follows():
    """T-W3a-3 WHY（W3a Q1）：這條線的加測多半是緊跟在原本那筆之後的重量（689 筆裡 187 筆與前一筆相隔不到 2 小時，
    report.md:442）；用全部化驗估例行時刻，重量會把時刻往後拉、把例行換掉（設計字面：D-9b 錯 24、T-B 合計 166）。換錯的那一天
    一定要讓分析師看得到：被當成例行的加測、而同一個時段裡有真例行時，那一批要帶「同一天另有加測」記號。
    既有測試沒有覆蓋（新功能）。"""
    jit = [-20, 10, -10, 20, 0]
    rt = [_m(d) + jit[d % 5] for d in range(120)]
    rm = [rt[d] + 40 for d in range(0, 120, 2)]
    smp = fx.samples_at(rt + rm, truth=['routine'] * 120 + ['extra'] * 60)
    assert int(_wrong(smp, _classify(smp)).sum()) == 0  # D-9b：設計字面錯 24
    errs, flagged = [], 0
    for s in range(5):
        smp = fx.lab_schedule(s, **TB)
        res = _classify(smp)
        errs.append(int(_wrong(smp, res).sum()))
        rows = res['rows']
        truth_routine = (smp['truth'] == 'routine').to_numpy()
        swapped = (rows['kind'] == 'routine').to_numpy() & ~truth_routine
        per = rows['period'].to_numpy(dtype='int64')
        for i in np.flatnonzero(swapped):
            if np.any((per == per[i]) & truth_routine):  # 當天有真例行（當天沒有時記號本來就抓不到，W3a §3.6 (c)）
                assert bool(rows['extra_same_period'].iloc[i]), (s, rows['sample_id'].iloc[i])
                flagged += 1
    assert max(errs) <= 25 and sum(errs) <= 100, errs  # 參考 [6, 18, 18, 20, 16] 合計 78
    assert flagged >= 20, flagged  # 參考 5 種子合計 39 列（全部帶記號）：斷言不能空轉


def test_routine_rule_recovers_within_three_weeks_after_the_time_moves():
    """T-W3a-4 WHY：例行時刻換了（例如改班）要跟得上，不能鎖死；鏈式規則改點 21 天後還錯 33～114 筆，用整份資料估一個固定
    時刻的寫法改點後全錯。既有測試沒有覆蓋（新功能）。"""
    for s in range(5):
        smp = fx.lab_schedule(s, change_day=150, change_minutes=360)
        wrong = _wrong(smp, _classify(smp))
        day = smp['day'].to_numpy()
        after = int(wrong[day >= 150].sum())
        within = int(wrong[(day >= 150) & (day <= 170)].sum())
        late = int(wrong[day >= 171].sum())
        # 參考（改點後全部, 21 天內, 171 天後）：(20, 18, 2)、(16, 14, 2)、(19, 13, 6)、(21, 19, 2)、(21, 18, 3)
        assert within >= 0.6 * after and late <= 8, (s, after, within, late)


def test_routine_targets_stay_one_cadence_apart_when_the_time_moves_across_the_period_boundary():
    """T-W3a-5 WHY（W3a Q2）：例行時刻移到時段分界附近時，每段的時刻落在「當段」會讓兩天的目標擠在一起或跳過一天——同一筆
    化驗被兩個時段搶、或有一天的例行沒有目標。B1 讓穩定的例行離分界 4 小時，所以用例行時刻在資料中途移到分界前的 T-M′
    （第 200 天起 08:00 → 03:50；不接續時 5 種子 [9, 2, 4, 13, 6] 處異常）；第一版的 T-M（23:55）只留錯誤上限。
    既有測試沒有覆蓋（新功能）。"""
    for s in range(5):
        res = _classify(fx.lab_schedule(s, hhmm='08:00', change_day=200, change_minutes=-250))
        gap_h = np.diff(pd.DatetimeIndex(res['slots']['target_time']).asi8) / HOUR
        bad = np.flatnonzero((gap_h < 12) | (gap_h > 36))
        assert bad.size == 0, (s, bad)
    errs = []
    for s in range(5):
        smp = fx.lab_schedule(s, hhmm='23:55')
        errs.append(int(_wrong(smp, _classify(smp)).sum()))
    assert max(errs) <= 20, errs  # 參考 [11, 7, 9, 9, 3]


def test_routine_time_is_local_wall_clock_including_dst():
    """T-W3a-6 WHY：現場的人照當地時鐘取樣；用 UTC 算，日光節約改點後要兩週才跟上，期間把重量當例行（D-2：10 筆）。台灣是
    固定時差，B1 的分界把 UTC 的固定 8 小時吸收，用 UTC 算分類完全一樣（W3a §6.3 表下 M3），所以這條用美東：例行一律
    當地 04:00、跨兩次日光節約的例行時刻都在 04:00±1 分鐘、顯示的時間與時段是當地日期。既有測試沒有覆蓋（新功能）。"""
    rt = [_m(d) for d in range(365)]
    rm = [_m(d, '05:30') for d in range(0, 365, 3)]
    smp = fx.samples_at(rt + rm, tz='US/Eastern', truth=['routine'] * len(rt) + ['extra'] * len(rm))
    res = _classify(smp, tz='US/Eastern')
    assert int(_wrong(smp, res).sum()) == 0
    rows = res['rows']
    r = rows[rows['kind'] == 'routine']
    assert list(r['local_time']) == [(pd.Timestamp(START) + pd.Timedelta(days=d)).strftime('%Y-%m-%d 04:00')
                                     for d in range(365)]
    per = r['period'].to_numpy(dtype='int64')
    assert list(per - per[0]) == list(range(365))
    ph = res['slots']['phase_minutes'].to_numpy(dtype=float)
    assert np.all(np.abs(ph - 240.0) <= 1.0), ph[np.abs(ph - 240.0) > 1.0]


def test_each_sample_is_routine_at_most_once_and_ties_go_to_the_earlier():
    """T-W3a-7 WHY：每筆化驗最多當一個時段的例行，否則同一筆化驗會變成兩批；同距離要有確定的決勝（取早的）；容許含端點；
    同時間兩筆時批號靠序號分開；無效值代碼沒有數值，當例行就是一批沒有 y；不環形的直方圖與中位數在午夜附近會偏（補 0 的
    錯版在 23:50×3、00:10×2、12:00×4 會給 12:00）。既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    tol = 30 * MIN
    assert lb.assign_routine(np.array([10 * MIN]), np.array([0, 20 * MIN]), tol).tolist() == [0]
    assert lb.assign_routine(np.array([5 * MIN, -5 * MIN]), np.array([0]), tol).tolist() == [-1, 0]
    assert lb.assign_routine(np.array([7 * MIN, 7 * MIN]), np.array([0]), tol).tolist() == [0, -1]
    assert lb.assign_routine(np.array([tol]), np.array([0]), tol).tolist() == [0]
    assert lb.assign_routine(np.array([tol + 1]), np.array([0]), tol).tolist() == [-1]
    # 同時間兩筆有效化驗（第 5 天 04:00）；第 6 天 04:00 是無效值代碼、04:30 另一筆有效的
    minutes = [_m(d) for d in range(10)] + [_m(5), _m(6, '04:30')]
    status = ['invalid_code' if d == 6 else 'valid' for d in range(10)] + ['valid', 'valid']
    rows = _classify(fx.samples_at(minutes, status=status))['rows']
    by_id = dict(zip(rows['sample_id'], rows['kind']))
    assert by_id['純度@2025-01-05T20:00:00+00:00#0'] == 'routine'
    assert by_id['純度@2025-01-05T20:00:00+00:00#1'] == 'extra'
    assert by_id['純度@2025-01-06T20:00:00+00:00#0'] == 'invalid'
    assert by_id['純度@2025-01-06T20:30:00+00:00#0'] == 'routine'
    assert int((rows['kind'] == 'routine').sum()) == 10
    day = 24 * HOUR

    def hm(h, m):
        return h * HOUR + m * MIN
    assert lb.routine_phase([hm(23, 50), hm(23, 55), hm(0, 5), hm(0, 10), hm(0, 15)], day) == hm(0, 5)
    assert lb.routine_phase([hm(23, 58), hm(0, 2)], day) == hm(23, 58)
    assert lb.routine_phase([hm(23, 50)] * 3 + [hm(0, 10)] * 2 + [hm(12, 0)] * 4, day) == hm(23, 50)
    assert lb.routine_phase([], day) is None


def test_overview_suggests_the_cadence_and_warns_on_two_routine_times():
    """T-W3a-8 WHY（W3a Q4）：例行間隔設錯，整份資料的例行都會錯；一天兩次例行時預設會把一半判成加測（設計 §2.2），要提醒；
    重量型不能誤報兩峰；成對統計（W3a §3.3）是 AF7b 決定要不要換規則的依據，前後弄反就會在不該換的線上換；例行時刻中途
    換過時，只用一個分界的規則會變差（§3.6 (i)），要讓人看得到。既有測試沒有覆蓋（新功能）。"""
    lb = _lb()

    def ov(smp, cadence=1440.0, tz=TZ):
        return lb.routine_overview(smp, cadence_minutes=cadence, timezone=tz)
    for s in range(5):
        assert ov(fx.lab_schedule(s))['suggested_cadence_minutes'] == 1440
        assert ov(fx.lab_schedule(s, jitter_minutes=120))['suggested_cadence_minutes'] == 1440
        o = ov(fx.lab_schedule(s, **TB))
        assert o['suggested_cadence_minutes'] == 1440
        assert o['two_peak']['warn'] is False and 'two_peaks' not in _codes(o['warnings'])
        # 沒有提醒時，只在提醒時才有意義的鍵一律是 None（重量那一小群不能被標成「同時出現」，AF3 會讀到）
        assert all(o['two_peak'][k] is None for k in ('pattern', 'together_frac', 'change_local', 'from_minutes',
                                                      'to_minutes')), o['two_peak']
        p = o['pairs']
        assert -30 <= p['first_median_minutes'] <= 30 and p['second_median_minutes'] >= 45, p  # 參考 +10～+17、+58～+77
        assert o['near_boundary_frac'] < 0.05 and 'near_period_boundary' not in _codes(o['warnings'])  # 參考 0
        p = ov(fx.lab_schedule(s, **{**TB, 'remeasure': (0.33, -120, -20)}))['pairs']  # 加測在例行之前 20～120 分鐘
        assert p['first_median_minutes'] <= -45 and -30 <= p['second_median_minutes'] <= 30, p  # 參考 −62～−82、−12～−17
    assert ov(fx.samples_at(range(0, 3 * 1440, 20), tz='UTC'), cadence=20.0, tz='UTC')['suggested_cadence_minutes'] == 20
    d5 = fx.samples_at([_m(d) for d in range(60)] + [_m(d, '16:00') for d in range(60)])
    assert ov(d5)['suggested_cadence_minutes'] == 720
    o = ov(d5)
    assert o['two_peak']['warn'] is True and o['two_peak']['s1'] == o['two_peak']['s2'] == 60
    assert o['two_peak']['pattern'] == 'together' and o['two_peak']['together_frac'] == 1.0
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'two_peaks')
    assert '這一版每天只認一個例行時刻' in text and '請把例行間隔改成 12 小時' in text
    assert ov(d5, cadence=720.0)['two_peak']['warn'] is False
    for k, warn in ((48, True), (47, False)):  # 0.8 的邊界：48／60 要提醒、47／60 不提醒（整數比較）
        smp = fx.samples_at([_m(d) for d in range(60)] + [_m(d, '16:00') for d in range(k)])
        assert ov(smp)['two_peak']['warn'] is warn, k
        assert ov(smp)['two_peak']['pattern'] == ('together' if warn else None), k
    # 兩峰是「同一天都有」（一天兩次例行）還是「先後出現」（中途換時間）：句子不同，換時間時不得建議改例行間隔
    o = ov(fx.samples_at([_m(d, '08:00') for d in range(60)] + [_m(d, '16:00') for d in range(60)]))
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'two_peaks')
    assert o['two_peak']['pattern'] == 'together' and '這一版每天只認一個例行時刻' in text
    assert '目前的規則無法同時用這兩個時刻' in text and '中途換過' not in text
    for later in ('08:00', '16:00'):  # 第 60 天（2025-03-02）起 04:00 → 08:00、04:00 → 16:00
        o = ov(fx.samples_at([_m(d) for d in range(60)] + [_m(d, later) for d in range(60, 120)]))
        text = next(w['text'] for w in o['warnings'] if w['code'] == 'two_peaks')
        assert o['two_peak']['pattern'] == 'sequential' and o['two_peak']['together_frac'] == 0.0, later
        assert '中途換過' in text and f'大約從 2025-03-02 起由約 04:00 改成約 {later}' in text, text
        assert '大約要 15～20 天才跟上' in text and 'Gold' in text  # 前 30 個時段：模擬量到 8～20 天（中位數 15～17）
        assert '請把例行間隔改成' not in text and '只認一個例行時刻' not in text, text
    moved = fx.samples_at([_m(d) for d in range(60)] + [_m(d, '08:00') for d in range(60, 120)])
    o = lb.routine_overview(moved, cadence_minutes=1440.0, timezone=TZ, trailing_periods=10)  # 跟上要幾天照「前幾個時段」寫
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'two_peaks')
    assert '系統用前 10 天每天最早的化驗估例行時刻' in text and '大約要 5～7 天才跟上' in text, text
    grid, _g0 = _grid(-1, 119)
    out = _batches(grid, moved, _rule(trailing_periods=10), params=('P01',))  # lab_batches 照規則的設定寫
    assert '系統用前 10 天每天最早的化驗估例行時刻' in next(w['text'] for w in out['warnings'] if w['code'] == 'two_peaks')
    o = lb.routine_overview(moved, cadence_minutes=1440.0, timezone=TZ, trailing_periods=1)  # 上下限相同時不寫「1～1 天」
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'two_peaks')
    assert '大約要 1 天才跟上' in text and '1～1' not in text, text
    # 例行間隔不是一天、先後出現（12 小時裡第 240 分鐘 → 第 360 分鐘）：長的位置寫法只寫一次，也不提「一天」
    half_moved = fx.samples_at([_m(d, h) for d in range(60) for h in ('04:00', '16:00')]
                               + [_m(d, h) for d in range(60, 120) for h in ('06:00', '18:00')])
    o = ov(half_moved, cadence=720.0)
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'two_peaks')
    assert o['two_peak']['pattern'] == 'sequential' and '由第 240 分鐘改成第 360 分鐘' in text, text
    assert text.count('每個例行間隔（12 小時）裡') == 1 and '一天' not in text, text
    assert '這不是每個例行間隔固定有兩個例行時刻' in text and '大約要 15～20 個時段才跟上' in text, text
    # D-11（例行時刻在資料中途慢慢往前移）：27／85 落在分界（04:00）前後 1 小時內 → 提醒
    o = ov(fx.samples_at(_d11()))
    assert o['near_boundary_frac'] == pytest.approx(27 / 85, abs=1e-12) and o['b0_minutes'] == 240.0
    assert 'near_period_boundary' in _codes(o['warnings'])
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'near_period_boundary')
    assert '分界（約 04:00）前後 1 小時內' in text and '「同一時段另有加測」的記號這時也可能漏' in text  # b0 離 00:00 遠
    # 例行間隔不是一天：分界寬度＝min(60 分, 例行間隔/24)，位置寫「每個例行間隔裡的第 N 分鐘」，不寫成像時鐘的時刻
    half = fx.samples_at([_m(d, h) for d in range(60) for h in ('04:00', '16:00')]
                         + [_m(d, h) for d in range(60, 90) for h in ('02:00', '14:00')])
    o = ov(half, cadence=720.0)
    assert o['b0_minutes'] == 120.0 and o['near_boundary_frac'] == pytest.approx(60 / 180, abs=1e-12)
    text = next(w['text'] for w in o['warnings'] if w['code'] == 'near_period_boundary')
    assert '分界（每個例行間隔（12 小時）裡的第 120 分鐘）前後 30 分鐘內' in text and '約 02:00' not in text, text
    assert '「同一時段另有加測」的記號這時也可能漏' in text


def _d11():
    """固定情境 D-11（W3a T-W3a-28b (2)）：第 0～39 天 08:00；第 40～64 天每天早 10 分鐘（07:50…03:50）；
    第 65～84 天偶數日 03:50、奇數日 04:10。"""
    return ([_m(d, '08:00') for d in range(40)] + [_m(d, '08:00') - 10 * (d - 39) for d in range(40, 65)]
            + [_m(d, '03:50' if d % 2 == 0 else '04:10') for d in range(65, 85)])


# ---------------------------------------------------------------- 時窗、取列（W3a §4.6）

def test_window_rows_follow_the_time_stamp_and_never_reach_past_the_sample():
    """T-W3a-9 WHY：時窗錯一格，化驗就配到別的時段（試用回報 13 批中 3 批配錯，report.md:443）；平均值多取一格，就把取樣之後
    的製程算進來。三種時間標記（起點、終點、當時值）、Q5 的終點標記 t − Δ、延遲（整段往前移）、日光節約（批長是實際經過
    的 24 小時）下，取到的每一列所代表的時間都要在 [a, b) 裡。直接呼叫 lab_windows（不經分類，W3a §6.0）。
    既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    grid = fx.grid_times(days=4, start=START)  # 台灣 2025-01-01 00:00～01-04 23:50，576 列
    assert len(grid) == 576
    local = grid.tz_convert(TZ).strftime('%m-%d %H:%M')
    t = pd.DatetimeIndex([_t(2)])  # 2025-01-03 04:00

    def win(stamp='start', time_source='row', delay=0.0, times=t, g=grid, tz=TZ):
        w = lb.lab_windows(times, g, rule=_rule(timezone=tz, delay_minutes=delay), sample_seconds=600.0, stamp=stamp,
                           time_source=time_source, slots=np.array([0]))
        s, e, a, b = int(w['row_start'][0]), int(w['row_end'][0]), int(w['a'][0]), int(w['b'][0])
        gi = pd.DatetimeIndex(g).asi8[s:e]
        lo, hi = {'start': (gi, gi + 10 * MIN), 'end': (gi - 10 * MIN, gi), 'instant': (gi, gi)}[stamp]
        assert np.all(lo >= a) and (np.all(hi <= b) if stamp != 'instant' else np.all(hi < b)), stamp  # 不碰 b 之後
        assert bool(w['formed'][0]) and w['expected_rows'][0] == 144.0
        return s, e, a, b
    s, e, a, b = win()
    assert e - s == 144 and local[s] == '01-02 04:00' and local[e - 1] == '01-03 03:50'
    s, e, a, b = win(delay=5.0)
    assert e - s == 143 and local[e - 1] == '01-03 03:40'
    s, e, a, b = win(stamp='end')  # 寬表：Q5 讓 end 與 start 取到同一批列（不含 04:00 那一列代表的 [03:50, 04:00)）
    assert e - s == 144 and local[s] == '01-02 04:00' and local[e - 1] == '01-03 03:50'
    s, e, a, b = win(stamp='end', time_source='exact')
    assert e - s == 144 and local[e - 1] == '01-03 04:00'
    s, e, a, b = win(stamp='instant', time_source='exact')
    assert e - s == 144 and local[e - 1] == '01-03 03:50'
    s, e, a, b = win(delay=360.0)
    assert (a, b) == (_local(0, '22:00').tz_localize(TZ).value, _local(1, '22:00').tz_localize(TZ).value)
    assert e - s == 144
    east = fx.grid_times(days=5, start='2025-03-07', tz='US/Eastern')  # 2025-03-09 開始日光節約
    te = pd.DatetimeIndex([pd.Timestamp('2025-03-10 04:00').tz_localize('US/Eastern').tz_convert('UTC')])
    s, e, a, b = win(times=te, g=east, tz='US/Eastern')
    assert te[0].value - a == 24 * HOUR and e - s == 144


# ---------------------------------------------------------------- 每批的檢查（W3a §4.7）

def test_completeness_counts_each_parameter_on_gridded_data():
    """T-W3a-10 WHY：只數列數時，PI 格點資料永遠「完整」（審查 A M2）：每列都在、某個參數卻缺了一截；門檻差一格就是另一個
    結果（144 列 × 0.9 → 130）。夾具只有 1 筆化驗，規則用 min_n=1、recent_n=1（W3a §6.0）。既有測試沒有覆蓋（新功能）。"""
    rule = _rule(min_n=1, recent_n=1)

    def one(params=fx.PARAMS, day=2, hhmm='04:00', **grid_kw):
        grid, g0 = _grid(0, 3, **grid_kw)
        out = _batches(grid, fx.samples_at([_m(day, hhmm)]), rule, params)
        return out, _row(out, day, hhmm)
    r0 = fx.row_of(_local(1, '05:00'), start=START)  # 時窗 [01-02 04:00, 01-03 04:00) 裡
    out, row = one(holes=[('P03', r0, r0 + 15)])
    assert row['reason'] == 'incomplete' and row['incomplete_params'] == ['P03']
    assert row['param_counts']['P03'] == 129 and row['param_counts']['P01'] == 144 and row['rows'] == 144
    out, row = one(holes=[('P03', r0, r0 + 14)])
    assert row['reason'] == 'usable' and row['param_counts']['P03'] == 130 and row['incomplete_params'] == []
    assert out['summary']['params_checked'] is True
    out, row = one(params=(), holes=[('P03', r0, r0 + 15)])
    assert row['reason'] == 'usable' and out['summary']['params_checked'] is False and out['X'].shape[1] == 0
    out, row = one(params=(), drop_rows=[(r0, r0 + 15)])
    assert row['reason'] == 'incomplete' and row['rows'] == 129
    out, row = one(day=0, hhmm='00:00')  # 化驗在資料開始的那一刻：時窗裡沒有任何製程列
    assert row['reason'] == 'incomplete' and row['rows'] == 0
    # 製程時間沒排好（倒過來、重複一列）或沒有時區：取列靠 searchsorted，不擋就會靜默取錯列（D1 與示範資料都保證，程式錯誤）
    import dataclasses
    grid, _g0 = _grid(0, 3)
    src = fx.source_from_grid(grid, fx.samples_at([_m(2)]))
    f = src.frame
    for bad in (f.iloc[::-1].reset_index(drop=True), pd.concat([f.iloc[:5], f.iloc[4:]], ignore_index=True),
                f.assign(timestamp=f['timestamp'].dt.tz_localize(None))):
        with pytest.raises(ValueError, match='製程資料的時間要有時區、而且依時間排好'):
            _lb().lab_batches(dataclasses.replace(src, frame=bad), rule, fx.PARAMS)
    # 參數清單要有固定順序（Rule 5）：字串組成的集合每次執行的順序隨雜湊種子變，X 的欄序就跟著變；白話擋下，不默默排序。
    # 其他可迭代的（tuple、pd.Index、numpy 陣列、generator）照收，結果和清單相同
    for bad in (set(fx.PARAMS), frozenset(fx.PARAMS)):
        with pytest.raises(ValueError, match='清單要有固定順序：請用清單或 tuple，不要用集合'):
            _lb().lab_batches(src, rule, bad)
    same = _lb().lab_batches(src, rule, list(fx.PARAMS))
    for ok in (pd.Index(fx.PARAMS), np.array(fx.PARAMS), (p for p in fx.PARAMS)):
        got = _lb().lab_batches(src, rule, ok)
        assert got['params'] == list(fx.PARAMS) and np.array_equal(got['X'], same['X'], equal_nan=True)


def test_shutdown_sampling_and_stops_in_the_window_are_not_used():
    """T-W3a-11 WHY：停機中取的樣和含停機的批，統計量不能和連續生產比（試用回報 7% 化驗在完全停機期間，report.md:442）；
    transition＝在運轉、還沒穩定，交給穩態比例（W3a Q11-2）；缺的列不算穩態（Q11-3）；時間標在終點時，取樣那一格是 t 那一列
    （代表 [t − Δ, t)），不是 t − Δ 那一列；審查時開機穩定期照算（設計 §2.9）。既有測試沒有覆蓋（新功能）。"""
    rule = _rule(min_n=1, recent_n=1)
    tr = fx.row_of(_local(2), start=START)  # 取樣那一列（01-03 04:00）

    def one(src_kw=None, keep=('usable',), **grid_kw):
        grid, g0 = _grid(0, 3, **grid_kw)
        out = _batches(grid, fx.samples_at([_m(2)]), rule, src_kw=src_kw, keep=keep)
        return out, _row(out, 2)
    out, row = one(mode_runs=[(tr, tr + 1, 'maintenance')])
    assert row['reason'] == 'sampled_in_shutdown' and row['sample_mode'] == 'maintenance'
    out, row = one(mode_runs=[(tr, tr + 1, 'transition')])
    assert row['reason'] == 'usable' and row['sample_mode'] == 'transition'
    out, row = one(mode_runs=[(tr - 40, tr - 25, 'transition')])
    assert row['reason'] == 'not_steady' and row['steady_frac'] == pytest.approx(129 / 144)
    out, row = one(mode_runs=[(tr - 40, tr - 26, 'transition')])
    assert row['reason'] == 'usable'
    out, row = one(drop_rows=[(tr - 40, tr - 25)])
    assert {'incomplete', 'not_steady'} <= set(row['reasons']) and row['reason'] == 'incomplete'
    out, row = one(src_kw={'stamp': 'end'}, mode_runs=[(tr, tr + 1, 'maintenance')])
    assert row['reason'] == 'sampled_in_shutdown' and row['rows'] == 144  # 前一列（03:50）與時窗全是穩態
    out, row = one(src_kw={'mode_column': False}, mode_runs=[(tr, tr + 1, 'maintenance')])
    assert row['reason'] == 'usable' and 'no_mode_column' in _codes(out['warnings'])
    out, row = one(keep=REVIEW_KEEP, mode_runs=[(tr - 40, tr - 25, 'transition')])
    assert row['reason'] == 'not_steady' and out['batch_ids'] == [row['sample_id']] and len(out['spans']) == 1
    assert out['spans'][0] == (int(row['row_start']), int(row['row_end'])) and int(row['batch']) == 0


def test_cross_product_windows_are_not_used_for_modeling_but_kept_for_audit():
    """T-W3a-12 WHY：換產品前後的資料混成一批，統計量不可比（設計 §2.3 第 4 點）；時窗全是 A、取樣時已是 B，是拿 B 的化驗配
    A 的製程（W3a Q11-6：看時窗終點 b 那一列）；設了延遲時，b 到 t 之間才換的產品不是那份樣品生產時的產品（審查 A）；
    終點標記時 b 那一列是 b＋Δ 那一列。審查要照算並標示；keep 不能收不完整的批。既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    rule = _rule(min_n=1, recent_n=1)
    g0 = START
    grid, _ = _grid(0, 4, product_runs=[(fx.row_of(_local(2, '00:00'), start=g0), 'B'),
                                        (fx.row_of(_local(3), start=g0), 'C')])
    smp = fx.samples_at([_m(2), _m(3)])
    out = _batches(grid, smp, rule)
    row = _row(out, 2)
    assert row['reason'] == 'cross_product' and row['products'] == ['A', 'B'] and row['product'] is None
    row = _row(out, 3)  # 時窗全是 B、時刻 b＝t 那一列已是 C
    assert row['reason'] == 'cross_product' and row['products'] == ['B', 'C']
    assert out['spans'] == []
    review = _batches(grid, smp, rule, keep=REVIEW_KEEP)
    assert len(review['spans']) == 2 and review['batch_ids'] == list(review['batch_rows']['sample_id'])
    one = fx.samples_at([_m(2)])
    d360 = _rule(min_n=1, recent_n=1, delay_minutes=360.0)  # b＝01-02 22:00
    grid, _ = _grid(0, 4, product_runs=[(fx.row_of(_local(2, '01:00'), start=g0), 'B')])  # b 與 t 之間才換
    out360 = _batches(grid, one, d360)
    row = _row(out360, 2)
    assert row['reason'] == 'usable' and row['products'] == ['A'] and row['product'] == 'A'
    # 設了延遲：化驗值何時可用仍是取樣時刻（不是時窗終點，否則之後即時判斷會洩漏）；時窗起點跟著往前移 6 小時
    assert out360['y_available_at'] == [_iso(_t(2))] and out360['batch_start_times'] == [_iso(_t(0, '22:00'))]
    grid, _ = _grid(0, 4, product_runs=[(fx.row_of(_local(1, '22:00'), start=g0), 'B')])  # 剛好在 b 換
    row = _row(_batches(grid, one, d360), 2)
    assert row['reason'] == 'cross_product' and row['products'] == ['A', 'B']
    grid, _ = _grid(0, 4, product_runs=[(fx.row_of(_local(2), start=g0), 'B')])  # 04:00 那一列（代表 [03:50, 04:00)）起是 B
    row = _row(_batches(grid, one, rule, src_kw={'stamp': 'end'}), 2)
    assert row['reason'] == 'cross_product' and row['products'] == ['A', 'B']
    with pytest.raises(ValueError, match='只能保留可用、含開機穩定期或跨產品的批'):
        _batches(grid, one, rule, keep=('incomplete',))
    with pytest.raises(ValueError, match='只能保留可用、含開機穩定期或跨產品的批'):
        _batches(grid, one, rule, keep=('usable', 'incomplete'))  # 含 usable 也不能收不完整的批（M40）
    with pytest.raises(ValueError):
        _batches(grid, one, rule, keep=('not_steady',))  # 一定要含 usable
    assert lb.KEEPABLE == REVIEW_KEEP


def test_modeling_and_excluded_intervals_select_whole_windows():
    """T-W3a-13 WHY：例外狀況只排掉一半等於沒排（設計 §4.2）：時窗只碰到排除區間一格、或時窗不相交但取樣時間在內，都要排；
    時窗沒有整段落在建模區間內也不能用（框的是時窗、不是化驗點）。第②關的「每段有幾批」要和使用者框的段一一對應（第二版
    B4），而接縫上的批不能因為框成兩段就丟掉（W3a Q10：只在判「在不在內」時合併）。原因的優先順序：範圍外的批不必再說資料
    問題（Q11-1）。既有測試沒有覆蓋（新功能）。"""
    g0 = (pd.Timestamp(START) - pd.Timedelta(days=1)).strftime('%Y-%m-%d')
    hole = fx.row_of(_local(-1, '05:00'), start=g0)
    grid, g0 = _grid(-1, 10, holes=[('P01', hole, hole + 15)])  # 第 0 天那批不完整
    modeling = [[_t(1, '05:00'), _t(6, '12:00')], [_t(6, '12:00'), _t(10, '00:00')]]
    excluded = [[_t(4, '03:50'), _t(4, '04:00')], [_t(5, '04:00'), _t(5, '04:30')]]
    out = _batches(grid, fx.samples_at([_m(d) for d in range(10)]), modeling=modeling, excluded=excluded)
    expect = {0: ('outside_intervals', None), 1: ('outside_intervals', None), 2: ('outside_intervals', 0),
              3: ('usable', 0), 4: ('in_excluded', 0), 5: ('in_excluded', 0), 6: ('in_excluded', 0),
              7: ('usable', 1), 8: ('usable', 1), 9: ('usable', 1)}
    for d, (reason, interval) in expect.items():
        row = _row(out, d)
        assert row['reason'] == reason, (d, row['reasons'])
        assert (None if pd.isna(row['interval']) else int(row['interval'])) == interval, d
    assert {'outside_intervals', 'incomplete'} <= set(_row(out, 0)['reasons'])
    assert _row(out, 5)['reasons'] == ['in_excluded']
    per = out['summary']['per_interval']
    assert [(p['routine'], p['usable']) for p in per] == [(5, 1), (3, 3)]
    assert [p['start'] for p in per] == [_iso(_t(1, '05:00')), _iso(_t(6, '12:00'))]
    assert out['intervals']['merged'] == [[_iso(_t(1, '05:00')), _iso(_t(10, '00:00'))]]
    assert out['intervals']['modeling'] == [[_iso(a), _iso(b)] for a, b in modeling]
    assert out['intervals']['excluded'] == [[_iso(a), _iso(b)] for a, b in excluded]
    lb = _lb()  # 原因的白話（REASON_TEXT 經 reason_text 填欄位）：框的是時窗，延遲 d 時是化驗前 d～d+N 小時
    assert lb.reason_text('outside_intervals', _rule()) == '時窗（化驗前 24 小時）沒有整段落在建模區間內，未使用'
    assert lb.reason_text('outside_intervals', _rule(delay_minutes=360.0)).startswith('時窗（化驗前 6～30 小時）')
    assert lb.reason_text('outside_intervals', _rule(delay_minutes=5.0)).startswith('時窗（化驗前 5 分鐘～24 小時 5 分鐘）')
    assert lb.reason_text('incomplete', _rule(), rows=0) == '時窗內沒有製程資料，未使用'
    # 歸段看時窗（錨點＝時窗最後一刻 b − 1 奈秒），不看取樣時刻：能不能用看時窗，每段批數才和框的段一一對應（B4）
    plain, _g = _grid(-1, 10)
    ten = fx.samples_at([_m(d) for d in range(10)])
    late = _batches(plain, ten, _rule(delay_minutes=360.0), modeling=[[_t(-1, '00:00'), _t(5, '00:00')]])
    assert late['summary']['by_reason']['usable'] == 5 and late['summary']['per_interval'][0]['usable'] == 5
    assert _row(late, 5)['reason'] == 'usable' and int(_row(late, 5)['interval']) == 0  # 取樣在框的迄之後 4 小時
    assert pd.isna(_row(late, 6)['interval']) and _row(late, 6)['reason'] == 'outside_intervals'
    edge = _batches(plain, ten, modeling=[[_t(-1, '00:00'), _t(5)]])  # 框剛好收在第 5 天的取樣時刻
    assert edge['summary']['by_reason']['usable'] == 6 and edge['summary']['per_interval'][0]['usable'] == 6
    # 框重疊時（B4、Q10）：兩段都含的批歸到依框的順序最小的那一段（不是起點最早的那段）；只在一段裡的歸那一段
    segs = [[_t(1, '05:00'), _t(6, '12:00')], [_t(3, '00:00'), _t(8, '00:00')]]
    for order in ((0, 1), (1, 0)):
        lap = _batches(plain, ten, modeling=[segs[i] for i in order])
        assert int(_row(lap, 4)['interval']) == 0, order  # 時窗最後一刻（第 4 天 04:00 前）兩段都含
        assert int(_row(lap, 7)['interval']) == order.index(1), order  # 只在 [第 3 天, 第 8 天) 裡
    with pytest.raises(ValueError, match='區間的起訖要有時區'):
        _batches(grid, fx.samples_at([_m(d) for d in range(10)]), modeling=[[_local(1), _local(2)]])
    with pytest.raises(ValueError, match='起要早於迄'):
        _batches(grid, fx.samples_at([_m(d) for d in range(10)]), excluded=[[_t(2), _t(1)]])


# ---------------------------------------------------------------- 「同一天另有加測」與提醒（W3a §3.4、§4.5）

def test_extra_same_day_flag_marks_routine_batches_that_have_other_samples():
    """T-W3a-14 WHY（W3a Q7）：使用者要在 Gold 那一關看得出「這天的例行可能有錯而重量過」（設計 §0.2），也要分得出 20 分鐘後
    的重量和 10 小時後的客戶樣品（B13）；無效值代碼不是加測；用 UTC 日界算，第 4 天的 23:50 會落到第 5 天；用午夜當分界，
    23:50 的例行和 00:20 的重量會被拆成兩天，記號就漏了（B1）。說明句一律用 EXTRA_TEXT，b0 離 00:00 遠的線不寫「同一天」。
    既有測試沒有覆蓋（新功能）。"""
    grid, g0 = _grid(-1, 10)
    minutes = [_m(d) for d in range(10)] + [_m(3, '05:10'), _m(4, '23:50'), _m(6, '00:10'), _m(7, '05:00'),
                                            _m(8, '02:30')]
    values = [50.0 + d for d in range(10)] + [98.5, 97.0, 99.25, 0.0, 96.5]
    status = ['valid'] * 10 + ['valid', 'valid', 'valid', 'invalid_code', 'valid']
    out = _batches(grid, fx.samples_at(minutes, values=values, status=status))
    br = out['batch_rows']
    expect = {3: ([_m(3, '05:10')], [70.0], [98.5]), 4: ([_m(4, '23:50')], [1190.0], [97.0]),
              6: ([_m(6, '00:10')], [-230.0], [99.25]), 8: ([_m(8, '02:30')], [-90.0], [96.5])}
    for d in range(10):
        row = _row(out, d)
        assert row['kind'] == 'routine'
        if d in expect:
            ids, offsets, vals = expect[d]
            assert row['extra_same_period'] is True or row['extra_same_period'] == True  # noqa: E712
            got_ids = [br.loc[br['sample_id'] == i, 'sample_time'].iloc[0] for i in row['extra_ids']]
            assert got_ids == [pd.Timestamp(START).tz_localize(TZ).tz_convert('UTC') + pd.Timedelta(minutes=m)
                               for m in ids]
            assert row['extra_offsets_minutes'] == offsets and row['extra_values'] == vals
        else:
            assert not row['extra_same_period'] and row['extra_ids'] == [] and row['extra_text'] == ''
        assert bool(row['earlier_close']) is (d == 8), d
    assert _row(out, 3)['extra_text'] == '同一天另有 1 筆化驗（例行後 70 分鐘，值 98.5）；帶記號不代表例行那筆有錯。'
    assert _row(out, 6)['extra_text'] == '同一天另有 1 筆化驗（例行前 230 分鐘，值 99.25）；帶記號不代表例行那筆有錯。'
    others = br[br['kind'] != 'routine']
    assert set(others['kind']) == {'extra', 'invalid'} and not others['extra_same_period'].any()
    assert all(len(v) == 0 for col in ('extra_ids', 'extra_offsets_minutes', 'extra_values') for v in others[col])
    s = out['summary']
    assert s['b0_minutes'] == 0.0 and s['n_extra_same_period'] == 4
    assert s['n_earlier_close'] == 1 and s['n_extra_near_routine'] == 2
    # 例行在 23:50：分界移到 19:50，第 4 天 00:20 的重量和第 3 天 23:50 的例行算同一個時段
    grid, g0 = _grid(-1, 10)
    out = _batches(grid, fx.samples_at([_m(d, '23:50') for d in range(10)] + [_m(4, '00:20')],
                                       values=[50.0 + d for d in range(10)] + [97.25]))
    assert out['summary']['b0_minutes'] == 1190.0
    row = _row(out, 3, '23:50')
    assert bool(row['extra_same_period']) and row['extra_offsets_minutes'] == [30.0]
    assert row['extra_text'] == ('同一時段（2025-01-04 19:50 起的 24 小時）另有 1 筆化驗（例行後 30 分鐘，值 97.25）；'
                                 '帶記號不代表例行那筆有錯。')
    # 加測在例行後 20 秒：四捨五入是 0 分鐘，寫「和例行同時」，不寫「例行後 0 分鐘」
    grid, g0 = _grid(-1, 6)
    smp = fx.samples_at([_m(d) for d in range(6)] + [_m(2)], values=[50.0 + d for d in range(6)] + [51.5])
    smp.loc[smp['value'] == 51.5, 'sample_time'] += pd.Timedelta(seconds=20)
    row = _row(_batches(grid, smp), 2)
    assert row['extra_offsets_minutes'] == [pytest.approx(1 / 3)]
    assert row['extra_text'] == '同一天另有 1 筆化驗（和例行同時，值 51.5）；帶記號不代表例行那筆有錯。'
    # 例行間隔 20 分鐘：「之前不久」與「加測離例行很近」的範圍是 min(120 分, 例行間隔/12)＝1.67 分鐘，
    # 不然每一批都「之前 2 小時內還有化驗」、隔壁的加測也都算「很近」，記號沒有意義
    grid, g0 = _grid(0, 1)
    every20 = fx.samples_at(list(range(0, 1440, 20)) + [65])  # 01:05 一筆加測（離 01:00 的例行 5 分鐘）
    out = _batches(grid, every20, _rule(cadence_minutes=20.0, window_minutes=20.0))
    br = out['batch_rows']
    assert (br['kind'] == 'extra').sum() == 1 and (br['kind'] == 'routine').sum() == 72
    assert not br['earlier_close'].any() and out['summary']['n_extra_near_routine'] == 0


def test_routine_gap_with_other_samples_raises_a_reminder():
    """T-W3a-15 WHY：例行時刻換了而規則還沒跟上時，人要知道（設計 §2.3 畫面）；長停機中的零星化驗不是換時刻，提醒會讓人白查
    （審查 B 現場第 3 點；B14：停機中的時段不算缺例行）；完全沒有化驗的日子也不提醒。既有測試沒有覆蓋（新功能）。"""
    minutes = [_m(d) for d in range(10)] + [_m(d, '13:00') for d in range(10, 14)] + [_m(d) for d in range(14, 20)]
    smp = fx.samples_at(minutes)
    grid, g0 = _grid(-1, 20)
    out = _batches(grid, smp)
    warn = [w for w in out['warnings'] if w['code'] == 'routine_gap_with_samples']
    assert len(warn) == 1 and '連續 4 天' in warn[0]['text'] and '有 4 筆其他時刻的化驗' in warn[0]['text']
    slots = out['slots']
    gap = slots[slots['period_start_local'].str[:10].isin([f'2025-01-{11 + k:02d}' for k in range(4)])]
    assert len(gap) == 4 and gap['missing'].all() and (gap['target_mode'] == 'steady').all()
    assert out['summary']['n_missing_slots'] == 4
    down = (fx.row_of(_local(10, '00:00'), start=g0), fx.row_of(_local(14, '00:00'), start=g0), 'maintenance')
    grid, g0 = _grid(-1, 20, mode_runs=[down])
    out = _batches(grid, smp)
    slots = out['slots']
    gap = slots[slots['period_start_local'].str[:10].isin([f'2025-01-{11 + k:02d}' for k in range(4)])]
    assert (gap['target_mode'] == 'maintenance').all() and not gap['missing'].any()
    assert out['summary']['n_missing_slots'] == 0 and 'routine_gap_with_samples' not in _codes(out['warnings'])
    grid, g0 = _grid(-1, 20)
    out = _batches(grid, fx.samples_at([_m(d) for d in range(10)] + [_m(d) for d in range(14, 20)]))
    assert 'routine_gap_with_samples' not in _codes(out['warnings']) and out['summary']['n_missing_slots'] == 4


# ---------------------------------------------------------------- 分割點（W3a §4.8）

def _split_fixture(days=60, *, incomplete=(5, 10, 15, 20, 25, 30, 35), not_steady=(40,), at=None, values=None,
                   extra_transition=()):
    """第 0～days−1 天每天 04:00（``at``＝{第幾天: 'HH:MM'} 改個別時刻）；``incomplete`` 那幾天那批 P01 15 格 NaN、
    ``not_steady``（與 ``extra_transition``）那幾天那批 15 列 transition。回 (格點, 化驗)。"""
    grid0, g0 = _grid(-1, days)
    holes = [('P01', fx.row_of(_local(d - 1, '10:00'), start=g0), fx.row_of(_local(d - 1, '10:00'), start=g0) + 15)
             for d in incomplete]
    modes = [(fx.row_of(_local(d - 1, '10:00'), start=g0), fx.row_of(_local(d - 1, '10:00'), start=g0) + 15,
              'transition') for d in tuple(not_steady) + tuple(extra_transition)]
    grid, g0 = _grid(-1, days, holes=holes, mode_runs=modes)
    at = at or {}
    smp = fx.samples_at([_m(d, at.get(d, '04:00')) for d in range(days)], values=values)
    return grid, smp


def test_split_point_is_fixed_before_gold_and_never_looks_at_lab_values():
    """T-W3a-16 WHY：驗證批的化驗值、Gold 的選擇或審查用的 keep 流進分割點，驗證就不公正、或建模與審查的分割對不上（設計
    §2.5、審查 A S7）；取整差一批就是另一個分割點（floor：52、53 批都是 10 批驗證，round 是 11）。回傳要能直接存進配方
    （JSON 安全）。既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    grid, smp = _split_fixture()
    out = _batches(grid, smp)
    sp = lb.time_split(out)
    assert sp['rule'] == 'global_last_20pct' and sp['n_candidates'] == 52 and sp['n_valid_side'] == 10
    assert sp['split_time'] == _iso(_t(50)) and len(sp['train_ids']) == 42 and len(sp['valid_ids']) == 10
    assert sp['n_train_side'] == 42 and sp['valid_frac'] == 0.2
    json.dumps(sp)
    assert all(type(v) is int for k, v in sp.items() if k.startswith('n_'))
    g53, s53 = _split_fixture(incomplete=(5, 10, 15, 20, 25, 30))
    sp53 = lb.time_split(_batches(g53, s53))
    assert sp53['n_candidates'] == 53 and sp53['n_valid_side'] == 10 and sp53['split_time'] == _iso(_t(50))
    assert sp53['fingerprint'] != sp['fingerprint']  # 候選變了、分割點與設定都沒變：指紋也要變（M65）
    vals = smp['value'].to_numpy().copy()
    vals[smp['sample_time'] >= _t(50)] = 1e6
    assert lb.time_split(_batches(grid, smp.assign(value=vals))) == sp
    train, valid = sp['train_ids'], sp['valid_ids']
    gold = set(train + valid) - {train[0], train[10], train[20]} - {valid[1], valid[5]}
    sg = lb.time_split(out, gold=gold)
    assert sg['split_time'] == sp['split_time'] and sg['fingerprint'] == sp['fingerprint']
    assert len(sg['train_ids']) == 39 and len(sg['valid_ids']) == 8
    assert sg['valid_side_excluded_ids'] == [valid[1], valid[5]]
    assert lb.time_split(_batches(grid, smp, keep=REVIEW_KEEP)) == sp
    with pytest.raises(ValueError, match='Gold 批只能從可用的例行批裡選'):
        lb.time_split(out, gold=set(train) | {_row(out, 40)['sample_id']})
    few = lb.time_split(_batches(grid, smp, modeling=[[_t(-1, '00:00'), _t(3, '12:00')]]))
    assert few['n_candidates'] == 4 and few['split_time'] is None and few['valid_ids'] == []
    assert len(few['train_ids']) == 4 and few['valid_side_box_excluded_ids'] == []
    json.dumps(few)


def test_split_discloses_box_exclusions_and_fingerprints_the_candidates():
    """T-W3a-16b WHY（設計 §2.5 d7c714e，第二版 A1、B6）：分析師看著整段化驗值框掉驗證期怪的那幾天，驗證成績會變好；
    「驗證期人工排除 N 批（框選 a 批、Gold b 批）」不能把框選寫成 0；指紋讓 AF4／AF6 數得出看過成績後改了幾次設定（候選、
    分割點、切批設定、參數任一變了都要變）；建模區間之後的批本來就不在選的期間，不算人工排除；正當框掉一段停機時，本來就
    不能用的批不能被寫成像在挑資料（只收「只因框選才不能用」的批，第 2.1 版）。既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    grid, smp = _split_fixture()
    base = lb.time_split(_batches(grid, smp))
    out = _batches(grid, smp, excluded=[[_t(55, '12:00'), _t(56, '00:00')]])
    s1 = lb.time_split(out)
    assert s1['n_candidates'] == 51 and s1['split_time'] == _iso(_t(49))
    assert s1['valid_side_box_excluded_ids'] == [_row(out, 56)['sample_id']] and s1['fingerprint'] != base['fingerprint']
    s2 = lb.time_split(_batches(grid, smp, excluded=[[_t(2, '12:00'), _t(2, '13:00')]]))
    assert s2['split_time'] == _iso(_t(50)) and s2['valid_side_box_excluded_ids'] == []
    assert s2['fingerprint'] != base['fingerprint']
    out = _batches(grid, smp, modeling=[[_t(-1, '00:00'), _t(52, '12:00')], [_t(54, '12:00'), _t(60, '00:00')]])
    s3 = lb.time_split(out)
    assert [_row(out, d)['reason'] for d in (53, 54, 55)] == ['outside_intervals'] * 3
    assert s3['n_candidates'] == 49 and s3['split_time'] == _iso(_t(48))
    assert s3['valid_side_box_excluded_ids'] == [_row(out, d)['sample_id'] for d in (53, 54, 55)]
    assert s3['valid_only_intervals'] == [1]
    out = _batches(grid, smp, modeling=[[_t(-1, '00:00'), _t(58, '12:00')]])
    s4 = lb.time_split(out)
    assert _row(out, 59)['reason'] == 'outside_intervals' and s4['valid_side_box_excluded_ids'] == []
    g5, smp5 = _split_fixture(extra_transition=(57,))
    out = _batches(g5, smp5, excluded=[[_t(56, '12:00'), _t(57, '00:00')]])
    s5 = lb.time_split(out)
    row = _row(out, 57)
    assert s5['n_candidates'] == 51 and s5['split_time'] == _iso(_t(49))
    assert row['reason'] == 'in_excluded' and 'not_steady' in row['reasons'] and s5['valid_side_box_excluded_ids'] == []
    s6 = lb.time_split(_batches(grid, smp, params=('P01', 'P02', 'P04')))
    assert s6['n_candidates'] == 52 and s6['split_time'] == base['split_time']
    assert s6['fingerprint'] != base['fingerprint']
    # (7) 延遲 6 小時、兩段相接（第 49 天 00:00）：第 49 天那批的時窗在第 0 段（取樣時刻在第 1 段），第 50 天起才在第 1 段；
    # 歸段看時窗，所以第 1 段只有驗證批（valid_only_intervals）、每段的可用批數也照時窗算
    out = _batches(grid, smp, _rule(delay_minutes=360.0),
                   modeling=[[_t(-1, '00:00'), _t(49, '00:00')], [_t(49, '00:00'), _t(60, '00:00')]])
    s7 = lb.time_split(out)
    assert s7['n_candidates'] == 51 and s7['split_time'] == _iso(_t(50))
    assert int(_row(out, 49)['interval']) == 0 and int(_row(out, 50)['interval']) == 1
    assert s7['valid_only_intervals'] == [1]
    assert [p['usable'] for p in out['summary']['per_interval']] == [41, 10]
    # (8) 延遲 6 小時、建模區間到第 50 天 00:00：第 50 天 04:00 取樣那一批的時窗 [第 48 天 22:00, 第 49 天 22:00) 在框內，
    # 框掉第 49 天 12:00～13:00 後只因框選不能用 → 要算進「框選 a 批」：比「在最後一個建模區間的迄之前」用時窗最後一刻
    # （和 F3 的歸段同一個錨點），不是取樣時刻（取樣時刻在迄之後 4 小時）
    out = _batches(grid, smp, _rule(delay_minutes=360.0), modeling=[[_t(-1, '00:00'), _t(50, '00:00')]],
                   excluded=[[_t(49, '12:00'), _t(49, '13:00')]])
    s8 = lb.time_split(out)
    row = _row(out, 50)
    assert row['reasons'] == ['in_excluded'] and s8['split_time'] == _iso(_t(42))
    assert s8['valid_side_box_excluded_ids'] == [row['sample_id']]
    # (9) 延遲 0、起點標記：最後一個建模區間的迄剛好是第 55 天的取樣時刻 04:00。時窗是半開 [a, b)，b 等於迄時整段仍在框內
    # （能不能用照 S ≤ a 且 b ≤ E）；框掉第 54 天 12:00～13:00 後，第 55 天那批只因框選不能用 → 要算進「框選 a 批」。
    # 比的是時窗最後一刻 b − 1 奈秒 < 迄：拿掉 −1 就把這種批漏掉；延遲 0 時和原本「取樣時刻 ≤ 迄」等價也是靠這個 −1
    out = _batches(grid, smp, modeling=[[_t(-1, '00:00'), _t(55)]], excluded=[[_t(54, '12:00'), _t(54, '13:00')]])
    s9 = lb.time_split(out)
    row = _row(out, 55)
    assert row['reasons'] == ['in_excluded'] and row['window_end'] == _t(55) and s9['split_time'] == _iso(_t(46))
    assert s9['valid_side_box_excluded_ids'] == [row['sample_id']]


def test_training_batches_sharing_process_rows_with_validation_are_dropped():
    """T-W3a-17 WHY（第二版 B5）：同一列資料同時在建模與驗證兩邊，成績會偏高（設計 §2.5、審查 A N2）；從建模側拿，最小版本來
    就不多的驗證批數不變（設計 §2.5 d7c714e）；只和 Gold 內的驗證批比；相接不是共用；「兩次例行化驗之間」不重疊、不會拿。
    既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    grid, smp = _split_fixture(50, incomplete=(), not_steady=(), at={40: '03:50'})
    out = _batches(grid, smp)
    sp = lb.time_split(out)
    d39, d40 = _row(out, 39)['sample_id'], _row(out, 40, '03:50')['sample_id']
    assert sp['n_candidates'] == 50 and sp['split_time'] == _iso(_t(40, '03:50'))
    assert sp['train_dropped_shared_ids'] == [d39] and d39 not in sp['train_ids'] and len(sp['train_ids']) == 39
    assert len(sp['valid_ids']) == 10
    sg = lb.time_split(out, gold=set(sp['train_ids']) | {d39} | (set(sp['valid_ids']) - {d40}))
    assert len(sg['valid_ids']) == 9 and sg['train_dropped_shared_ids'] == [] and len(sg['train_ids']) == 40
    g2, s2 = _split_fixture(50, incomplete=(), not_steady=())
    assert lb.time_split(_batches(g2, s2))['train_dropped_shared_ids'] == []
    between = lb.time_split(_batches(grid, smp, _rule(extent='between', window_minutes=None)))
    assert between['train_dropped_shared_ids'] == [] and between['n_candidates'] == 49


# ---------------------------------------------------------------- 示範資料與自家資料（W3a §4.2）

def test_lab_batches_on_the_tep_demo_feed_the_existing_batch_pipeline():
    """T-W3a-18 WHY：示範資料走得通是精靈與審查走通的前提（設計 §4.1：TEP 化驗每 20 分鐘一筆、全部判例行）；下游
    （batch_indicator_matrix、batch_quality_view、fit_batch_model、score_batches）不用改是設計 §2.3 第 6 點的承諾。每次換產品
    後的第一筆化驗，時窗是前一個產品（延遲 0 時時刻 b 就是取樣那一列，W3a Q11-6）。與既有
    test_batch_selection::test_e2e_selection_to_quality_and_mapping 的差別：那條走固定時長的 cut_batches，這條走化驗切批。"""
    from health_index.adapters import registry
    from health_index.batch_avm.mapping import fit_batch_model, score_batches
    from health_index.batch_avm.quality import batch_quality_view
    from health_index.preprocess.batch_features import batch_indicator_matrix
    lb = _lb()
    src = _ls().lab_source('tep_tp')
    rule = lb.default_rule(src)
    assert (rule.cadence_minutes, rule.window_minutes, rule.timezone, rule.delay_minutes) == (20.0, 20.0, 'UTC', 0.0)
    out = lb.lab_batches(src, rule, src.x_columns)
    s = out['summary']
    assert (s['n_lab'], s['n_routine'], s['n_extra'], s['n_kept']) == (210, 210, 0, 205)
    assert s['by_reason'] == {'usable': 205, 'incomplete': 1, 'cross_product': 4}
    br = out['batch_rows']
    assert br['reason'].iloc[0] == 'incomplete' and br['rows'].iloc[0] == 0
    ds, _ = registry.build('tep_tp')
    cross = br[br['reason'] == 'cross_product']
    pos = [int(np.flatnonzero(ds.frame['timestamp'].to_numpy() == t.tz_localize(None).to_datetime64())[0])
           for t in cross['sample_time']]
    assert pos == [3000, 3300, 3600, 3900]
    assert all(e - s_ == 20 for s_, e in out['spans'])
    rows = [int(np.flatnonzero(ds.frame['timestamp'].to_numpy() == pd.Timestamp(t).tz_localize(None).to_datetime64())[0])
            for t in out['y_available_at']]
    assert np.array_equal(out['y'], ds.frame['y_value'].to_numpy()[rows])
    assert out['batch_ids'][0] == 'Y@2026-01-01T00:20:00+00:00#0'
    assert out['batch_start_times'][0] == '2026-01-01T00:00:00+00:00'
    assert out['batch_start_times'] == [_iso(t) for t in br.loc[br['usable'], 'window_start']]
    assert 'no_mode_column' in _codes(out['warnings'])
    # 例行間隔 20 分鐘：分界寬度與「之前不久還有化驗」的範圍都隨例行間隔縮小（min(60 分, C/24)、min(120 分, C/12)），
    # 規律的示範資料不得提醒「例行時刻可能中途換過」，也不得每一批都亮 earlier_close
    assert 'near_period_boundary' not in _codes(out['warnings']) and s['near_boundary_frac'] == 0.0
    assert not br['earlier_close'].any() and out['overview']['pairs']['n_pairs'] == 0
    cols = list(src.x_columns)
    xs = batch_indicator_matrix(out['X'], out['spans'], cols, stats=('mean', 'std'), trim_frac=0.0)
    q = batch_quality_view(out['X'], out['y'], out['spans'], cols, stats=('mean', 'std'), trim_frac=0.0)
    assert q['summary']['n_batches'] == 205
    feat = [c for c in xs.columns if c not in ('batch', 'start', 'end', 'len')]
    m = fit_batch_model(xs[feat].to_numpy()[:150], out['y'][:150], columns=feat)
    assert len(score_batches(m, xs[feat].to_numpy()[150:])['batches']) == 55


def _two_items(tmp_path, monkeypatch, *, lab=True, **kw):
    """L1、L2 兩台、同時間；Y1→純度、Y2→黏度；L1 第 3 天的 Y1 是 -9999（W3a T-W3a-19）。回 (store, rec, names, frame)。"""
    from health_index.deploy import workspace_datasets as wsd
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(tmp_path / 'ws'))
    wsd.clear_cache()
    frames = []
    for k, machine in enumerate(('L1', 'L2')):
        grid = fx.process_grid(days=8, start='2024-12-31', machine=machine, seed=k)
        st = ['invalid_code' if (machine == 'L1' and d == 3) else 'valid' for d in range(7)]
        grid, left = fx.place_lab(grid, fx.samples_at([_m(d) for d in range(7)], status=st,
                                                      values=[10.0 * (k + 1) + d for d in range(7)]), column='Y1')
        assert left == []
        grid, left = fx.place_lab(grid, fx.samples_at([_m(d, '05:00') for d in range(7)],
                                                      values=[100.0 * (k + 1) + d for d in range(7)]), column='Y2')
        assert left == []
        frames.append(grid if lab else grid.drop(columns=['Y1', 'Y2']))
    frame = pd.concat(frames, ignore_index=True)
    decl = ({'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'},
             'Y2': {'item': '黏度', 'unit': 'cP', 'invalid_codes': '-9999'}} if lab else {})
    store, rec, names = fx.own_snapshot(tmp_path / 'ws', frame, lab=decl, **kw)
    return store, rec, names, frame


def test_lab_samples_reads_this_machine_and_item_from_the_shared_cache(tmp_path, monkeypatch):
    """T-W3a-19 WHY（W3a Q9）：化驗值讀錯機台或項目，切批就配到別的製程資料；每一關都重讀整個資料檔會讓精靈很慢（Rule 6，
    W1 §3.2：2 年約 54 MB、0.1 秒以上）——lab_samples 要和 build 共用同一份快取。讀不到時要分得出舊版本與沒有這個項目。
    與既有測試的差別：test_workspace_datasets.py 只讀製程表；T-W1-1 用 read_lab 讀整張化驗表，不分機台與項目、不經快取。"""
    from health_index.deploy import data_workspace as dw
    from health_index.deploy import workspace_datasets as wsd
    store, rec, names, frame = _two_items(tmp_path, monkeypatch)
    got = wsd.lab_samples(names['L1'], '純度')
    assert set(got['machine_id']) == {'L1'} and set(got['item']) == {'純度'} and set(got['status']) == {'valid'}
    assert len(got) == 6 and got['sample_time'].is_monotonic_increasing
    assert list(got['value']) == [10.0, 11.0, 12.0, 14.0, 15.0, 16.0]
    allv = wsd.lab_samples(names['L1'], '純度', include_invalid=True)
    assert len(allv) == 7 and list(allv['status']).count('invalid_code') == 1
    assert list(wsd.lab_samples(names['L2'], '純度')['value']) == [20.0 + d for d in range(7)]
    assert list(wsd.lab_samples(names['L2'], '黏度')['value']) == [200.0 + d for d in range(7)]
    assert set(wsd.lab_samples(names['L1'], '黏度')['machine_id']) == {'L1'}
    got.loc[0, 'value'] = -1.0  # 回的是副本：改了不影響快取
    assert wsd.lab_samples(names['L1'], '純度')['value'].iloc[0] == 10.0
    with pytest.raises(dw.LabUnavailable) as e:
        wsd.lab_samples(names['L1'], '濁度')
    assert e.value.reason == 'not_declared' and '純度' in str(e.value) and '黏度' in str(e.value)
    _s, _r, plain, _f = _two_items(tmp_path / 'b', monkeypatch, lab=False)
    with pytest.raises(dw.LabUnavailable) as e:
        wsd.lab_samples(plain['L1'], '純度')
    assert e.value.reason == 'not_declared' and '沒有選化驗值欄位' in str(e.value)
    v1 = _v1_name(tmp_path / 'c', monkeypatch)
    with pytest.raises(dw.LabUnavailable) as e:
        wsd.lab_samples(v1, '純度')
    assert e.value.reason == 'legacy_version'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(tmp_path / 'ws'))
    wsd.clear_cache()
    wsd.build(names['L1'])
    calls = []
    original = Path.read_bytes

    def counting(self):
        calls.append(self)
        return original(self)
    monkeypatch.setattr(Path, 'read_bytes', counting)
    wsd.lab_samples(names['L1'], '純度')
    assert calls == []
    wsd.clear_cache()
    wsd.lab_samples(names['L1'], '純度')
    assert len(calls) == 1


def _v1_name(root, monkeypatch):
    """D1 之前的 v1 資料版本（照 test_data_workspace_lab._v1_record 封存）→ 資料集名稱。"""
    from health_index.deploy import workspace_datasets as wsd
    from health_index.deploy.data_workspace import DataWorkspace
    from test_data_workspace_lab import _v1_record
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()
    grid = fx.process_grid(days=8, start='2024-12-31')
    store = DataWorkspace(root)
    up = store.upload('v1.csv', grid.to_csv(index=False).encode('utf-8'))
    mapping = fx.snapshot_mapping(grid, lab={})
    old, _ = _v1_record(store, up['id'], mapping)
    return wsd.dataset_name(old['id'], 1)


def test_lab_source_carries_what_the_window_needs(tmp_path, monkeypatch):
    """T-W3a-19b WHY（W3a Q6）：時窗的取法取決於取值方式與時間標記（W3a §4.6）；記錯就整份錯一格；沒記取值方式時照「時間加權
    平均、標在區間起點」取並提醒；讀不到時要說清楚是舊版本還是沒選化驗值欄。既有測試沒有覆蓋（新功能）。"""
    from health_index.deploy import data_workspace as dw
    ls, lb = _ls(), _lb()
    store, rec, names, frame = _two_items(tmp_path, monkeypatch)
    src = ls.lab_source(names['L1'], '純度')
    assert (src.kind, src.unit, src.sample_seconds, src.stamp, src.stamp_recorded) == ('workspace', '%', 600.0, 'start', True)
    assert (src.time_source, src.has_mode_column, src.timezone, src.item) == ('row', True, 'Asia/Taipei', '純度')
    assert (src.value_kind, src.value_kind_confirmed, src.machine) == ('time_weighted_average', True, 'L1')
    assert 'invalid_code' in set(src.samples['status']) and len(src.samples) == 7
    assert len(src.frame) == 8 * 144 and src.x_columns == fx.PARAMS and src.units['P01'] == 't/h'
    assert src.snapshot_id == rec['id'] and src.data_sha256 == rec['data_sha256'] and src.title == 'lab'
    with pytest.raises(ValueError, match='純度') as e:
        ls.lab_source(names['L1'])
    assert '黏度' in str(e.value) and '請選一個' in str(e.value)
    v1 = _v1_name(tmp_path / 'c', monkeypatch)
    with pytest.raises(dw.LabUnavailable) as e:
        ls.lab_source(v1)
    assert e.value.reason == 'legacy_version'
    _s, _r, plain, _f = _two_items(tmp_path / 'b', monkeypatch, lab=False)
    with pytest.raises(dw.LabUnavailable) as e:
        ls.lab_source(plain['L1'])
    assert e.value.reason == 'not_declared'
    one = {'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'}}
    frame1 = frame.drop(columns=['Y2'])
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(tmp_path / 'ws'))
    _s, _r, n_interp = fx.own_snapshot(tmp_path / 'ws', frame1, lab=one, value_kind='interpolated', title='interp')
    src = ls.lab_source(n_interp['L1'])
    assert src.item == '純度' and src.stamp == 'instant' and src.value_kind == 'interpolated'
    _s, _r, n_none = fx.own_snapshot(tmp_path / 'ws', frame1, lab=one, value_kind=None, title='none')
    src = ls.lab_source(n_none['L1'])
    assert src.stamp == 'start' and src.stamp_recorded is False and src.value_kind is None
    assert 'stamp_assumed' in _codes(lb.lab_batches(src, lb.default_rule(src), ('P01',))['warnings'])
    _s, _r, n_unc = fx.own_snapshot(tmp_path / 'ws', frame1, lab=one, confirmed=False, title='unconfirmed')
    src = ls.lab_source(n_unc['L1'])
    assert src.value_kind_confirmed is False
    assert 'value_kind_unconfirmed' in _codes(lb.lab_batches(src, lb.default_rule(src), ('P01',))['warnings'])
    _s, _r, n_nomode = fx.own_snapshot(tmp_path / 'ws', frame1, lab=one, mode_column=None, title='nomode')
    src = ls.lab_source(n_nomode['L1'])  # 沒有模式欄：常數 steady，切批要照實提醒
    assert src.has_mode_column is False and set(src.frame['mode']) == {'steady'}
    assert 'no_mode_column' in _codes(lb.lab_batches(src, lb.default_rule(src), ('P01',))['warnings'])
    with pytest.raises(ValueError, match='這份示範資料不支援以化驗切批'):
        ls.lab_source('synthetic')


# ---------------------------------------------------------------- 批的範圍 (b)：兩次例行化驗之間（W3a §4.6、Q12）

def test_between_routine_segments_are_one_to_one_contiguous_and_never_overlap():
    """T-W3a-27 WHY：使用者要「兩次化驗之間的製程資料對到後面那一筆，1:1」：段重疊就有一列算兩次，有空隙就漏資料；只減一端
    的延遲，段就會重疊或留縫；重量與加測不是段的邊界；筆數要真的代表兩次化驗隔多久（選這個範圍時「筆數」的用意）。
    既有測試沒有覆蓋（新功能）。"""
    lb, rc = _lb(), _rc()
    jit = [-20, 10, 0, 30, -10, -20, 10, 0, 30, -10]  # 第 1 天 03:40、第 2 天 04:10、…、第 10 天 03:50
    rt = [_m(d) + jit[d - 1] for d in range(1, 11)]
    smp = fx.samples_at(rt + [_m(4, '05:00'), _m(6, '14:00')])
    grid, g0 = _grid(0, 12)
    between = _rule(extent='between', window_minutes=None)
    src = fx.source_from_grid(grid, smp)
    out = lb.lab_batches(src, between, fx.PARAMS)
    br = out['batch_rows']
    r = br[br['kind'] == 'routine']
    t_rt = sorted(_t(0) + pd.Timedelta(minutes=m - _m(0)) for m in rt)
    assert list(r['sample_time']) == t_rt and r['reason'].iloc[0] == 'no_previous'
    assert list(r['reason'].iloc[1:]) == ['usable'] * 9 and len(out['spans']) == 9
    spans = out['spans']
    assert all(spans[k][1] == spans[k + 1][0] for k in range(len(spans) - 1))
    cover = np.zeros(len(grid), dtype=int)
    for s_, e_ in spans:
        cover[s_:e_] += 1
    first, last = fx.row_of(_local(1, '03:40'), start=g0), fx.row_of(_local(10, '03:50'), start=g0)
    assert cover.max() == 1 and np.all(cover[first:last] == 1) and cover[:first].sum() == 0 and cover[last:].sum() == 0
    kept = r.iloc[1:]
    assert list(kept['window_start']) == t_rt[:-1] and list(kept['window_end']) == t_rt[1:]
    assert list(kept['prev_sample_id']) == list(r['sample_id'].iloc[:-1])
    steps = [int((b - a) / pd.Timedelta(minutes=10)) for a, b in zip(t_rt[:-1], t_rt[1:])]
    assert list(kept['rows']) == steps and list(kept['expected_rows']) == [float(x) for x in steps]
    assert out['summary']['expected_rows'] is None
    recipe = rc.build_recipe(src, between, fx.PARAMS, ('count',))
    res = rc.apply_recipe(src, recipe)
    assert list(res['xs']['P01__count']) == [float(pc['P01']) for pc in kept['param_counts']]
    assert res['xs']['P01__count'].iloc[0] == 147.0 and res['xs']['P01__count'].iloc[3] == 140.0  # 24 h 30 分、23 h 20 分
    d60 = lb.lab_batches(src, _rule(extent='between', window_minutes=None, delay_minutes=60.0), fx.PARAMS)
    k60 = d60['batch_rows'][d60['batch_rows']['usable']]
    assert list(k60['window_start']) == [t - pd.Timedelta(minutes=60) for t in t_rt[:-1]]
    assert list(k60['window_end']) == [t - pd.Timedelta(minutes=60) for t in t_rt[1:]]
    assert all(d60['spans'][k][1] == d60['spans'][k + 1][0] for k in range(8))
    end = lb.lab_batches(fx.source_from_grid(grid, smp, stamp='end'), between, fx.PARAMS)
    k_end = end['batch_rows'][end['batch_rows']['usable']]
    assert list(k_end['window_start']) == [t - pd.Timedelta(minutes=10) for t in t_rt[:-1]]
    assert list(k_end['window_end']) == [t - pd.Timedelta(minutes=10) for t in t_rt[1:]]
    assert lb.time_split(out)['train_dropped_shared_ids'] == []


def test_between_routines_first_skipped_and_unusable_neighbours():
    """T-W3a-28 WHY（W3a Q12）：段比其他段長（缺一天 48 小時、停機好幾週）時，筆數、最大最小值和 24 小時的段不可比，不用、照實
    列出相隔幾小時；沒有上一筆的段沒有起點；上一筆在停機中取樣時，這一段開頭就在停機裡，要靠穩態檢查擋下；無效值代碼不是
    段的邊界。既有測試沒有覆蓋（新功能）。"""
    days = [d for d in range(1, 20) if d != 5] + list(range(41, 46))
    status = ['invalid_code' if d == 12 else 'valid' for d in days]
    smp = fx.samples_at([_m(d) for d in days], status=status)
    g0 = START
    modes = [(fx.row_of(_local(20, '00:00'), start=g0), fx.row_of(_local(41, '00:00'), start=g0), 'maintenance'),
             (fx.row_of(_local(9, '00:00'), start=g0), fx.row_of(_local(9, '07:00'), start=g0), 'maintenance')]
    grid, _ = _grid(0, 46, mode_runs=modes)
    between = _rule(extent='between', window_minutes=None)
    out = _batches(grid, smp, between)
    row = _row(out, 1)
    assert row['reason'] == 'no_previous' and pd.isna(row['window_start']) and pd.isna(row['window_end'])
    row = _row(out, 6)
    assert row['reason'] == 'gap_too_long' and row['gap_hours'] == 48.0 and row['reasons'] == ['gap_too_long']
    assert row['prev_sample_id'] == _row(out, 4)['sample_id'] and pd.isna(row['window_start'])
    row = _row(out, 7)
    assert row['reason'] == 'usable' and row['window_start'] == _t(6) and row['window_end'] == _t(7)
    assert row['rows'] == 144
    assert _row(out, 9)['reason'] == 'sampled_in_shutdown'
    row = _row(out, 10)
    assert row['window_start'] == _t(9) and row['reason'] == 'not_steady' and row['steady_frac'] == pytest.approx(126 / 144)
    row = _row(out, 13)
    assert row['reason'] == 'gap_too_long' and row['prev_sample_id'] == _row(out, 11)['sample_id']
    assert _row(out, 12)['kind'] == 'invalid'
    row = _row(out, 41)
    assert row['reason'] == 'gap_too_long' and row['gap_hours'] == 528.0
    assert _lb().reason_text('gap_too_long', between, gap_hours=row['gap_hours']).startswith(
        '兩次化驗之間：和上一筆例行化驗相隔 528 小時')
    assert _lb().reason_text('outside_intervals', between) == '時窗（兩次化驗之間那一段）沒有整段落在建模區間內，未使用'
    late = _batches(grid, smp, between, modeling=[[_t(7, '00:00'), _t(47, '00:00')]])
    assert _row(late, 6)['reason'] == 'gap_too_long'


def test_between_adjacency_follows_the_slot_that_chose_each_routine():
    """T-W3a-28b WHY（第二版，審查 A 小）：判相鄰要看「哪個時段選中它」：例行拖過午夜時日曆日差 2；例行時刻移到分界附近時
    period 差 0 或 2。照日曆或 period 判，好好的段會被當成「中間缺例行」而不用。既有測試沒有覆蓋（新功能）。"""
    between = _rule(extent='between', window_minutes=None)
    minutes = [_m(d, '23:50') for d in range(10) if d != 5] + [_m(6, '00:10')]
    grid, g0 = _grid(-1, 10)
    out = _batches(grid, fx.samples_at(minutes), between)
    row = _row(out, 6, '00:10')
    assert int(row['slot']) == int(_row(out, 0, '23:50')['slot']) + 5  # 第 5 天那個時段選中它（日曆日已是第 6 天）
    assert row['window_start'] == _t(4, '23:50') and row['window_end'] == _t(6, '00:10')
    assert row['rows'] == 146 and row['reason'] == 'usable'
    nxt = _row(out, 6, '23:50')
    assert nxt['window_start'] == _t(6, '00:10') and nxt['rows'] == 142 and nxt['reason'] == 'usable'
    assert 'gap_too_long' not in set(out['batch_rows']['reason'])
    grid, g0 = _grid(-1, 85)
    out = _batches(grid, fx.samples_at(_d11()), between)
    br = out['batch_rows']
    assert (br['kind'] == 'routine').all() and len(br) == 85 and out['summary']['b0_minutes'] == 240.0
    assert out['summary']['by_reason'].get('no_previous') == 1 and 'gap_too_long' not in out['summary']['by_reason']
    per = br['period'].to_numpy(dtype='int64')
    assert int((np.diff(per) != 1).sum()) >= 20  # 前提：照 period 判會有 ≥ 20 段被當成不相鄰（參考 21）
