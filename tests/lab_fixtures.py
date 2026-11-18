"""AF2（施工圖 W3a §6.1）以化驗切批的測試夾具（不是測試模組；W3a Q8）。

設計 docs/handoff/designs/analyst_flow/design_v1.md §4.1 的「排程與製程」部分：例行與加測的排程（``lab_schedule``、
``samples_at``）、10 分鐘製程格點（``process_grid``）、把化驗放進格點（``place_lab``，T0 的寫法）、建資料版本
（``own_snapshot``）與直接建資料來源（``direct_source``、``source_from_grid``）。

- 確定性：亂數一律 ``np.random.default_rng(seed)``；``lab_schedule`` 的呼叫順序照 W3a §6.1 逐行寫（第 3.5 節每種子的參考數字
  靠它，改了順序參考值就對不上）。
- 不 import ``frontend.demo_app``；新模組（``health_index.batch_avm.lab_batches``）只在函式裡取，未改的程式上收集不會失敗。
- 「可預測」「像這條線」「兩條線」「X→Y 斷裂」的化驗值模型由第一個用到的批（AF5a、AF6、AF7）加在本檔（W3a Q8）。AF5a 加了
  前兩個的批層級版（``predictable_batches``、``line_like_batches``，檔尾）；10 分鐘格點版由要走精靈的測試自己組。
- 只在 pytest 裡用（batch_protocol §2）：本檔在 ``tests/`` 底下，pytest 以外不得 import。
"""
from __future__ import annotations

import importlib

import numpy as np
import pandas as pd

PARAMS = ('P01', 'P02', 'P03', 'P04')
UNITS = {'P01': 't/h', 'P02': '°C', 'P03': 'bar', 'P04': 'm3/h'}
_ROLES = ('時間', '模式', '產品', '機台')


def _minutes(hhmm: str) -> int:
    h, m = str(hhmm).split(':')
    return int(h) * 60 + int(m)


def _utc(naive, tz: str) -> pd.DatetimeIndex:
    """當地牆鐘（沒寫時差）→ UTC；日光節約的情境只用 04:00，碰不到模稜兩可的時刻（W3a §6.1）。"""
    return pd.DatetimeIndex(naive).tz_localize(tz, ambiguous=False, nonexistent='shift_forward').tz_convert('UTC')


def _table(minutes, truth, *, start, tz, status=None, values=None, day=None) -> pd.DataFrame:
    """（當地分鐘, 真值）→ 化驗紀錄（依 UTC 時間穩定排序；source_row＝排序後的序號＋2）。``values`` 預設 100、101、…
    （輸入順序；無效值代碼是 NaN）；``day`` 預設＝當地分鐘 // 1440。"""
    m = np.asarray(minutes, dtype=np.int64)
    naive = pd.Timestamp(start) + pd.to_timedelta(m, unit='min')
    utc = _utc(naive, tz)
    order = np.argsort(utc.asi8, kind='stable')
    n = int(m.size)
    st = np.asarray(['valid'] * n if status is None else list(status), dtype=object)[order]
    val = (100.0 + np.arange(n, dtype=float)) if values is None else np.asarray(values, dtype=float)
    val = np.where(st == 'invalid_code', np.nan, val[order])
    out = pd.DataFrame({'sample_time': utc[order], 'value': val, 'status': st,
                        'source_file': np.zeros(n, dtype=np.int64), 'source_row': np.arange(n, dtype=np.int64) + 2})
    if truth is not None:
        out['truth'] = np.asarray(list(truth), dtype=object)[order]
    out['day'] = (m // 1440 if day is None else np.asarray(day, dtype=np.int64))[order]
    return out


def lab_schedule(seed, *, days=300, start='2025-01-01', tz='Asia/Taipei', hhmm='08:00', jitter_minutes=60,
                 extras_per_week=2.0, missing_frac=0.05, change_day=None, change_minutes=0, second_hhmm=None,
                 shutdowns=(), shutdown_sample_frac=0.0, remeasure=None, extra_hours=(0, 24)) -> pd.DataFrame:
    """合成排程（W3a §6.1 第 1 項；亂數呼叫順序照寫，第 3.5 節的數字靠它）。

    每天（停機日只在 ``rng.random() < shutdown_sample_frac`` 時取樣，否則 ``missing_frac`` 的機率缺例行）在
    ``hhmm``（第 ``change_day`` 天起加 ``change_minutes``；``second_hhmm`` 是第二個例行時刻）± ``jitter_minutes`` 取一筆例行；
    ``remeasure=(機率, 最少分鐘, 最多分鐘)``：非停機日以這個機率在例行後（可以是負的＝之前）加 1～2 筆重量；另有平均每週
    ``extras_per_week`` 筆落在 ``extra_hours`` 時段的加測（停機日的不要）。化驗值 ``rng.normal``（排序後抽）。

    Returns:
        DataFrame：sample_time（UTC）、value、status（'valid'）、source_file（0）、source_row（排序後的序號＋2）、
        truth（'routine'／'extra'）、day（第幾天）。
    """
    rng = np.random.default_rng(seed)
    down = np.zeros(days, dtype=bool)
    for a, b in shutdowns:
        down[a:b] = True
    minutes: list[int] = []
    truth: list[str] = []
    gen_day: list[int] = []  # 生成的那一天（重量跨過午夜仍算它的例行那一天；第 3.5 節「改點後 21 天內」照它數）
    for d in range(days):
        base = _minutes(hhmm) + (change_minutes if change_day is not None and d >= change_day else 0)
        for sm in [base] + ([_minutes(second_hhmm)] if second_hhmm else []):
            if down[d]:
                if rng.random() >= shutdown_sample_frac:
                    continue
            elif rng.random() < missing_frac:
                continue
            off = int(round(rng.uniform(-jitter_minutes, jitter_minutes)))
            at = d * 1440 + sm + off
            minutes.append(at)
            truth.append('routine')
            gen_day.append(d)
            if remeasure is not None and not down[d]:
                if rng.random() < remeasure[0]:
                    for _ in range(1 + int(rng.integers(0, 2))):
                        minutes.append(at + int(rng.integers(remeasure[1], remeasure[2] + 1)))
                        truth.append('extra')
                        gen_day.append(d)
    for _ in range(rng.poisson(extras_per_week * days / 7.0)):
        d = int(rng.integers(0, days))
        if down[d]:
            continue
        minutes.append(d * 1440 + int(rng.integers(extra_hours[0] * 60, extra_hours[1] * 60)))
        truth.append('extra')
        gen_day.append(d)
    out = _table(minutes, truth, start=start, tz=tz, day=gen_day)
    out['value'] = rng.normal(size=len(out))  # 排序後抽（時間的亂數序列已經抽完，不受影響）
    return out


def samples_at(local_minutes, *, start='2025-01-01', tz='Asia/Taipei', status=None, values=None,
               truth=None) -> pd.DataFrame:
    """手排的固定情境（D-x）：當地分鐘（以 ``start`` 當地 00:00 起算）→ 化驗紀錄，欄同 ``lab_schedule``。
    ``status``＝每筆的 'valid'／'invalid_code'（預設全 valid）；``values`` 預設 100、101、…（無效值代碼是 NaN）。"""
    return _table(local_minutes, truth, start=start, tz=tz, status=status, values=values)


def grid_times(*, days, start='2025-01-01', tz='Asia/Taipei', sample_seconds=600) -> pd.DatetimeIndex:
    """製程格點的 UTC 時間：從當地 ``start`` 00:00 起、每 ``sample_seconds`` 秒一列（實際經過的時間）、共 ``days`` 天。"""
    n = int(round(days * 86400 / sample_seconds))
    t0 = _utc([pd.Timestamp(start)], tz)[0]
    return pd.DatetimeIndex(t0 + pd.to_timedelta(np.arange(n, dtype=np.int64) * int(sample_seconds), unit='s'))


def row_of(local, *, start='2025-01-01', tz='Asia/Taipei', sample_seconds=600) -> int:
    """當地時間（字串或 Timestamp，沒寫時差）在 ``process_grid(start=…)`` 裡是第幾列（拿掉列之前的列號）。"""
    t0 = _utc([pd.Timestamp(start)], tz)[0]
    t = _utc([pd.Timestamp(local)], tz)[0]
    return int((t - t0) // pd.Timedelta(seconds=int(sample_seconds)))


def process_grid(*, days, start='2025-01-01', tz='Asia/Taipei', sample_seconds=600, params=PARAMS, seed=0,
                 machine='L1', mode_runs=(), product_runs=(), holes=(), drop_rows=()) -> pd.DataFrame:
    """製程格點（W3a §6.1 第 3 項）：欄 ``時間``（當地、沒寫時差的字串）、各參數（``rng.normal`` ＋ 每參數不同的常數；
    ``P04`` 是逐列遞增的斜坡 0、1、2…，給 T-W3a-21 的修剪檢查）、``模式``（預設 steady；``mode_runs``＝[(起列, 迄列, 模式)]）、
    ``產品``（預設 A；``product_runs``＝[(起列, 產品)]，那一列起換）、``機台``。``holes``＝[(參數, 起列, 迄列)] 填 NaN；
    ``drop_rows``＝[(起列, 迄列)] 或列號，整列拿掉（造缺口）。列號都是拿掉之前的。"""
    t = grid_times(days=days, start=start, tz=tz, sample_seconds=sample_seconds)
    n = len(t)
    rng = np.random.default_rng(seed)
    z = rng.normal(size=(n, len(params)))
    frame = pd.DataFrame({'時間': t.tz_convert(tz).strftime('%Y-%m-%d %H:%M:%S')})
    for j, p in enumerate(params):
        frame[p] = np.arange(n, dtype=float) if p == 'P04' else z[:, j] + 10.0 * (j + 1)
    mode = np.full(n, 'steady', dtype=object)
    for r0, r1, m in mode_runs:
        mode[int(r0):int(r1)] = m
    product = np.full(n, 'A', dtype=object)
    for r0, prod in sorted(product_runs, key=lambda x: x[0]):
        product[int(r0):] = prod
    for p, r0, r1 in holes:
        frame.loc[frame.index[int(r0):int(r1)], p] = np.nan
    frame['模式'] = mode
    frame['產品'] = product
    frame['機台'] = machine
    drop = np.zeros(n, dtype=bool)
    for item in drop_rows:
        if isinstance(item, (tuple, list)):
            drop[int(item[0]):int(item[1])] = True
        else:
            drop[int(item)] = True
    return frame[~drop].reset_index(drop=True)


def place_lab(grid, samples, *, column='Y1', tz='Asia/Taipei', sample_seconds=600) -> tuple[pd.DataFrame, list]:
    """照 T0 的寫法把每筆化驗放進「取樣時刻所在格點的那一列」（區間起點）；``invalid_code`` 寫 ``-9999``；同一格多筆只放
    最早那筆，其餘（與落在格點外或被拿掉的列的）回在清單裡（T0 的撞格規則，設計 §3.2 T0）；其他列空字串。"""
    out = grid.copy()
    g = _utc(pd.to_datetime(out['時間']), tz).asi8
    cells = [''] * len(out)
    left = []
    step = int(sample_seconds) * 10**9
    s = samples.sort_values(['sample_time', 'source_file', 'source_row'], kind='mergesort')
    for rec in s.itertuples(index=False):
        x = pd.Timestamp(rec.sample_time).value
        i = int(np.searchsorted(g, x, side='right')) - 1
        if i < 0 or x - g[i] >= step or cells[i] != '':
            left.append(rec)
            continue
        cells[i] = '-9999' if rec.status == 'invalid_code' else repr(float(rec.value))
    out[column] = cells
    return out, left


def snapshot_mapping(frame, *, lab, value_kind=None, time_stamp_at='start', confirmed=True, mode_column='模式',
                     descriptions=None) -> dict:
    """``own_snapshot`` 用的欄位對應（W3a §6.1 第 5 項）：時間、參數（``frame`` 裡角色欄與化驗值欄以外的欄）、台灣時區、
    機台、產品、模式欄（``mode_column=None`` 時 ``mode='steady'``）、每個參數一個單位、取樣間隔 600 秒、化驗值欄 ``lab``、
    取值方式三鍵（``value_kind=None`` 時三個都不放；只有時間加權平均才放時間標記）。"""
    params = [c for c in frame.columns if c not in _ROLES and c not in lab]
    mapping = dict(timestamp='時間', features=params, timezone='Asia/Taipei', machine_column='機台',
                   product_column='產品', machine=None, product=None, mode_column=mode_column,
                   mode=None if mode_column else 'steady', campaign_column=None, y_column=None,
                   units={p: UNITS.get(p, 'unitless') for p in params}, sample_seconds=600, lab=dict(lab))
    if value_kind is not None:
        mapping.update(value_kind=value_kind, value_kind_confirmed=confirmed)
        if value_kind == 'time_weighted_average':
            mapping['time_stamp_at'] = time_stamp_at
    if descriptions:
        mapping['descriptions'] = dict(descriptions)
    return mapping


def own_snapshot(root, frame, *, lab=None, value_kind='time_weighted_average', time_stamp_at='start', confirmed=True,
                 mode_column='模式', descriptions=None, title='lab') -> tuple:
    """建 ``DataWorkspace(root)``、上傳 CSV、``create_snapshot``（W3a §6.1 第 5 項；欄位對應見 ``snapshot_mapping``；
    ``mode_column=None`` 時不上傳模式欄）。化驗值欄預設 Y1→純度、單位 %、無效值代碼 -9999。
    回 ``(store, rec, {機台: 'ws-<id>-m<k>'})``。"""
    from health_index.deploy import workspace_datasets as wsd
    from health_index.deploy.data_workspace import DataWorkspace
    lab = {'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'}} if lab is None else lab
    csv_frame = frame if mode_column else frame.drop(columns=['模式'], errors='ignore')
    mapping = snapshot_mapping(csv_frame, lab=lab, value_kind=value_kind, time_stamp_at=time_stamp_at,
                               confirmed=confirmed, mode_column=mode_column, descriptions=descriptions)
    store = DataWorkspace(root)
    up = store.upload(f'{title}.csv', csv_frame.to_csv(index=False).encode('utf-8'))
    rec = store.create_snapshot(up['id'], mapping, title=title)
    names = {m: wsd.dataset_name(rec['id'], k) for k, m in enumerate(rec['summary']['machines'], 1)}
    return store, rec, names


def direct_source(grid_utc, X, *, params, samples, mode=None, product=None, sample_seconds=600, stamp='start',
                  time_source='row', timezone='Asia/Taipei', item='純度', has_mode_column=None, units=None,
                  value_kind=None, stamp_recorded=True):
    """不經 D1、直接建 ``LabSource``（W3a §6.1 第 6 項；函式裡才 import ``lab_batches``），給時窗、檢查與配方相容的單元測試。
    ``value_kind``（D1 的代碼）給了時 ``value_kind_confirmed=True``，沒給時 None；``stamp_recorded=False`` 時 ``stamp`` 一定要是
    ``'start'``（W3a Q6）；``units=None``＝{}；``mode``／``product`` 沒給＝全部 steady／A。"""
    lb = importlib.import_module('health_index.batch_avm.lab_batches')
    if not stamp_recorded and stamp != 'start':
        raise ValueError('沒記取值方式時一律照區間起點取（W3a Q6）')
    t = pd.DatetimeIndex(grid_utc)
    n = len(t)
    frame = pd.DataFrame({'timestamp': t.tz_convert('UTC'),
                          'grade_label': np.full(n, 'A', dtype=object) if product is None else np.asarray(product, object),
                          'mode': np.full(n, 'steady', dtype=object) if mode is None else np.asarray(mode, object)})
    Xa = np.asarray(X, dtype=float).reshape(n, len(params))
    for j, p in enumerate(params):
        frame[p] = Xa[:, j]
    cols = ['sample_time', 'value', 'status', 'source_file', 'source_row']
    return lb.LabSource(kind='workspace', name='ws-direct', machine='L1', item=item, unit='%', frame=frame,
                        x_columns=tuple(params), samples=samples[cols].reset_index(drop=True),
                        sample_seconds=float(sample_seconds), timezone=timezone, stamp=stamp,
                        stamp_recorded=bool(stamp_recorded), value_kind=value_kind,
                        value_kind_confirmed=True if value_kind else None, time_source=time_source,
                        has_mode_column=(mode is not None) if has_mode_column is None else bool(has_mode_column),
                        units=dict(units or {}), descriptions={}, snapshot_id=None, data_sha256=None, title='direct')


def source_from_grid(grid, samples, *, tz='Asia/Taipei', params=PARAMS, mode_column=True, **kw):
    """``process_grid`` 的輸出（當地時間字串）→ ``direct_source``：模式、產品照格點的欄；``mode_column=False`` 時不傳模式
    （常數 steady、``has_mode_column=False``）。其餘參數原樣傳給 ``direct_source``。"""
    t = _utc(pd.to_datetime(grid['時間']), tz)
    return direct_source(t, grid[list(params)].to_numpy(dtype=float), params=params, samples=samples,
                         mode=grid['模式'].to_numpy(dtype=object) if mode_column else None,
                         product=grid['產品'].to_numpy(dtype=object), **kw)


# ---------------------------------------------------------------- AF5a：化驗值模型（設計 §4.1）的批層級版
# 第⑦關的計算只吃「建模用的批」的每批指標（X*）與化驗值（y），統計性質（「穩定」判法、依時間與交錯的成績）用批層級直接
# 生成就能測，不必每次都從 10 分鐘格點切批（50 個種子時太慢）。格點版留給要走精靈的測試。

def ar1(rng, n, phi, size=()) -> np.ndarray:
    """前後批相關 ``phi`` 的 AR(1)（邊際變異數 1）：第一批 N(0, 1)，之後 phi × 上一批 ＋ √(1−phi²) × N(0, 1)。
    ``size``＝每批幾欄（各欄獨立）。"""
    shape = (int(n),) + tuple(size)
    e = rng.normal(size=shape) * np.sqrt(1.0 - phi ** 2)
    out = np.empty(shape)
    out[0] = rng.normal(size=tuple(size))
    for i in range(1, int(n)):
        out[i] = phi * out[i - 1] + e[i]
    return out


def line_like_batches(seed, *, n=300, p=60, n_segments=6, phi=0.66, phi_x=0.66, seg_x=1.0, seg_y=1.5):
    """「像這條線」（設計 §4.1；試用回報 report.md:65、:463、:466）的批層級版：製程指標與化驗值都跟著一個慢慢換段的操作點走
    （``n_segments`` 段、各段等長），兩邊的段水準各自獨立抽——**化驗值和每個製程指標都完全無關**，模型只能靠「認得是哪一段」
    猜得準。段內化驗值與每個指標各自是前後批相關 ``phi``／``phi_x`` 的 AR(1)（段內 Y 前後批相關約 0.66，對齊 report.md:463）。
    ``seg_y``＝化驗值段水準的標準差（段內變動的標準差是 1）：1.5 時約 7 成變異在段與段之間，交錯切的 R² 在 0.3 以上（本批量測，
    10 個種子 0.38～0.81；設計 §4.2「夾具要調到交錯切時 R² > 0.3，證明陷阱存在」）。

    Returns:
        (X (n, p), y (n,), segments (n,)：每批屬於第幾段，0 起算)。
    """
    rng = np.random.default_rng(seed)
    segments = np.minimum(np.arange(n) * n_segments // n, n_segments - 1)
    level_x = rng.normal(scale=seg_x, size=(n_segments, p))
    level_y = rng.normal(scale=seg_y, size=n_segments)
    X = level_x[segments] + ar1(rng, n, phi_x, (p,))
    y = level_y[segments] + ar1(rng, n, phi)
    return X, y, segments


def predictable_batches(seed, *, n=300, p=30, coef=(1.0, 0.8, 0.6), noise=0.7):
    """「可預測」（設計 §4.1）的批層級版：``p`` 個指標彼此獨立、批與批之間也獨立；化驗值＝前 ``len(coef)`` 個指標的線性組合
    ＋雜訊（標準差 ``noise``），所以化驗值前後批幾乎不相關。真正有關的指標是第 0、1、2 欄。

    Returns:
        (X (n, p), y (n,), segments (n,)：全部 0，只有一段)。
    """
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, p))
    y = X[:, :len(coef)] @ np.asarray(coef, dtype=float) + rng.normal(scale=noise, size=n)
    return X, y, np.zeros(n, dtype=int)


def low_variance_signal_batches(seed, *, n=120, blocks=3, per_block=12, n_sig=3, noise_x=0.1, sig_sd=0.2, noise_y=0.5):
    """報告 R-30 驗收「y 與少數低變異點位線性相關」的批層級版（F2）：前 blocks × per_block 欄＝blocks 個主要相關群（每群 per_block 個點位
    跟著同一個共同因子走、彼此相關約 0.99，原單位乘 1～5 倍）；最後 n_sig 欄＝彼此獨立、不屬於任何相關群的點位（原單位標準差 sig_sd）。
    化驗值＝最後 n_sig 欄**乘上 1/sig_sd 之前的訊號 S** 的線性組合（係數 1、0.8、0.6；等於最後 3 欄原值乘 5、4、3）＋雜訊 noise_y。
    「低變異」指的是標準化之後：那 3 個點位各自只占全部指標變化的 1/39，3 個主要相關群合起來約 9 成——PCA 代表參數保留到累積變異
    90% 就只挑 3 個群的代表，挑不到那 3 個點位（原單位的大小不是原因，前處理後每個指標都先標準化）。n_sig 要是 3（係數寫死 3 個）。
    Returns: (X (n, blocks × per_block + n_sig), y (n,))。"""
    rng = np.random.default_rng(seed)
    F = rng.normal(size=(n, blocks))
    scale = rng.uniform(1.0, 5.0, size=blocks * per_block)
    Xb = (np.repeat(F, per_block, axis=1) + noise_x * rng.normal(size=(n, blocks * per_block))) * scale
    S = rng.normal(size=(n, n_sig))
    X = np.c_[Xb, sig_sd * S]
    y = S @ np.array([1.0, 0.8, 0.6]) + noise_y * rng.normal(size=n)
    return X, y
