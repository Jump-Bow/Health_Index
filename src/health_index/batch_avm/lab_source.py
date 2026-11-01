"""以化驗切批的資料來源（2026-10 AF2；施工圖 docs/handoff/specs/W3a.md §4.2、§5.4）。

把「讀資料版本、讀示範資料」放在這裡，``lab_batches.py`` 保持純函式（只吃 DataFrame 與設定）。
- 自家資料（``ws-<資料版本>-m<機台>``）：製程列＝``workspace_datasets.build``、中繼資料＝``snapshot_info``、化驗紀錄＝
  ``workspace_datasets.lab_samples``（與 ``build`` 同一份快取）。取值方式沒有記錄時照「時間加權平均、標在區間起點」取
  （W3a Q6），``stamp_recorded=False``，``lab_batches`` 的 warnings 會寫明。
- 示範資料（``tep_tp``、``tep``、``tep_fleet``）：``registry.build``；時間沒有時區 → **當成 UTC**（示範資料的慣例，例行時刻
  照 UTC 算，和台灣時間無關）；沒有 ``mode`` 欄 → 全部 steady；化驗＝``y_value`` 有限的列（取樣時間＝``y_timestamp``）。
- 讀不到資料版本時照 ``workspace_datasets`` 原本的例外（``WorkspaceDataUnavailable``、``LabUnavailable``）往上拋，不改寫。

方向是「批次 → 共用」（設計 §2.11）：本模組只 import ``..deploy.workspace_datasets``、``..deploy.data_workspace``
（``value_kind_of``）、``..adapters.registry``、``..interface``（欄名常數）、``.lab_batches``；主路徑不得 import 本模組
（隔離測試鎖）。確定性、無 LLM。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..adapters import registry
from ..deploy import workspace_datasets as wsd
from ..deploy.data_workspace import value_kind_of
from ..interface import GRADE_LABEL, MACHINE_ID, MODE, TIMESTAMP, Y_TIMESTAMP, Y_VALUE
from .lab_batches import LabSource

DEMO = ('tep_tp', 'tep', 'tep_fleet')  # 以化驗切批支援的示範資料（化驗每 20 分鐘一筆，設計 §4.1）


def lab_source(name: str, item: str | None = None, *, machine: str | None = None) -> LabSource:
    """資料集名稱 → ``LabSource``（W3a §4.2）。

    Args:
        name: ``ws-<資料版本>-m<機台>`` 或示範資料名（``DEMO``）。
        item: 化驗項目名稱；None＝資料版本只宣告一個化驗項目時用它（示範資料一律 'Y'）。
        machine: 多機台的示範資料（``tep_fleet``）必填；自家資料不用（名稱已含機台）。

    Raises:
        LabUnavailable: v1 資料版本（reason='legacy_version'）；沒有宣告化驗值欄或沒有這個化驗項目（reason='not_declared'）。
        WorkspaceDataUnavailable: 找不到資料版本或摘要不符。
        ValueError: 資料版本有兩個以上化驗項目而沒選；不支援的示範資料；多機台示範資料沒選機台或沒有這個機台。
    """
    if wsd.is_own(name):
        return _workspace(name, item)
    if str(name).startswith(wsd.STREAM_PREFIX):
        raise ValueError('即時資料流沒有化驗表，不能以化驗切批；請選資料管理保存的資料版本。')
    if name not in DEMO:
        raise ValueError('這份示範資料不支援以化驗切批。')
    return _demo(name, machine)


def _workspace(name: str, item: str | None) -> LabSource:
    ds, _gt = wsd.build(name)
    info = wsd.snapshot_info(name) or {}
    mapping = info.get('mapping') or {}
    declared = (info.get('summary') or {}).get('lab') or {}
    if item is None:
        items = list(declared)
        if len(items) > 1:
            raise ValueError(f"這份資料版本有幾個化驗項目：{'、'.join(items)}；請選一個。")
        if len(items) == 1:
            item = items[0]
    # item 仍是 None＝沒有宣告任何化驗項目：交給 lab_samples 分出 v1（legacy_version）與 v2（not_declared），訊息同 W3a §5.2
    samples = wsd.lab_samples(name, '' if item is None else item, include_invalid=True)
    assert item is not None
    vk = value_kind_of(mapping)
    if vk is None:
        stamp, recorded, kind, confirmed = 'start', False, None, None
    else:
        stamp = 'instant' if vk['stamp'] is None else str(vk['stamp'])
        recorded, kind, confirmed = True, str(vk['kind']), bool(vk['confirmed'])
    lab = declared[item]
    return LabSource(kind='workspace', name=name, machine=str(info.get('machine')), item=str(item), unit=lab.get('unit'),
                     frame=ds.frame, x_columns=tuple(ds.x_columns), samples=samples,
                     sample_seconds=float(mapping['sample_seconds']), timezone=mapping.get('timezone'), stamp=stamp,
                     stamp_recorded=recorded, value_kind=kind, value_kind_confirmed=confirmed,
                     time_source=str(lab.get('time_source') or 'row'), has_mode_column=bool(mapping.get('mode_column')),
                     units=dict(mapping.get('units') or {}), descriptions=dict(mapping.get('descriptions') or {}),
                     snapshot_id=info.get('snapshot_id'), data_sha256=info.get('data_sha256'), title=info.get('title'))


def _demo(name: str, machine: str | None) -> LabSource:
    ds, _gt = registry.build(name)
    fr = ds.frame
    avail = sorted(fr[MACHINE_ID].astype(str).unique()) if MACHINE_ID in fr.columns else ['M0']
    if machine is None:
        if len(avail) > 1:
            raise ValueError(f"多機台的示範資料要選機台（可用：{'、'.join(avail)}）。")
        machine = avail[0]
    if str(machine) not in avail:
        raise ValueError(f"示範資料沒有機台「{machine}」（可用：{'、'.join(avail)}）。")
    sub = fr[fr[MACHINE_ID].astype(str) == str(machine)] if MACHINE_ID in fr.columns else fr
    sub = sub.sort_values(TIMESTAMP, kind='mergesort').reset_index(drop=True)
    ts = pd.DatetimeIndex(sub[TIMESTAMP])
    ts = ts.tz_localize('UTC') if ts.tz is None else ts.tz_convert('UTC')  # 示範資料的時間沒有時區 → 當成 UTC
    n = len(sub)
    frame = pd.DataFrame({'timestamp': ts,
                          'grade_label': sub[GRADE_LABEL].astype(str).to_numpy() if GRADE_LABEL in sub.columns
                          else np.full(n, '-', dtype=object),
                          'mode': sub[MODE].astype(str).to_numpy() if MODE in sub.columns
                          else np.full(n, 'steady', dtype=object)})
    for c in ds.x_columns:
        frame[c] = sub[c].to_numpy(dtype=float)
    y = sub[Y_VALUE].to_numpy(dtype=float)
    pos = np.flatnonzero(np.isfinite(y))
    when = pd.DatetimeIndex(sub[Y_TIMESTAMP] if Y_TIMESTAMP in sub.columns else sub[TIMESTAMP])[pos]
    if when.isna().any():
        raise ValueError('示範資料有化驗值卻沒有取樣時間（程式錯誤）。')
    when = when.tz_localize('UTC') if when.tz is None else when.tz_convert('UTC')
    samples = pd.DataFrame({'sample_time': when, 'value': y[pos], 'status': np.full(pos.size, 'valid', dtype=object),
                            'source_file': np.zeros(pos.size, dtype=np.int64), 'source_row': pos.astype(np.int64)})
    seconds = float(np.median(np.diff(ts.asi8)) / 1e9) if n > 1 else 0.0
    return LabSource(kind='demo', name=name, machine=str(machine), item='Y', unit=None, frame=frame,
                     x_columns=tuple(ds.x_columns), samples=samples, sample_seconds=seconds, timezone='UTC',
                     stamp='instant', stamp_recorded=True, value_kind=None, value_kind_confirmed=None, time_source='exact',
                     has_mode_column=MODE in sub.columns, units={}, descriptions={}, snapshot_id=None, data_sha256=None,
                     title=None)
