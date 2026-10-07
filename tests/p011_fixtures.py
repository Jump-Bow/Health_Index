"""P0-11 共用情境（不是測試模組）：FX3 —— 3 個 X、台灣時間 08:00 起每分鐘一筆、300 列、視窗 20。

PRES 第 230–234 筆是 -9999（原檔列 232–236，落在第 12 個時段 11:40–11:59），TEMP 第 262 筆是 99999（原檔列 264，
落在第 14 個時段 12:20–12:39）。沒宣告時這兩個時段被當成真值評分（甚至判健康）；宣告後必須是「無法判讀」並指名儀表。
"""
import json

import numpy as np
import pandas as pd

from health_index.deploy.bundle import build_bundle, save
from health_index.health import HealthIndex

N = 300
DEFAULT_CODES = [-9999, -99999, 99999]  # 使用者裁決 Q1：預設帶入（不含 9999）
FEATURES = ['FEED', 'TEMP', 'PRES']
UNITS = {'FEED': 't/h', 'TEMP': 'C', 'PRES': 'bar'}


def fx3_clean():
    rng = np.random.default_rng(7)
    z = rng.normal(size=(N, 2))
    return np.c_[10 + z[:, 0], 50 + 0.97 * z[:, 0] + 0.25 * z[:, 1], 3 + z[:, 1]]


def fx3_values():
    v = fx3_clean()
    v[230:235, 2] = -9999
    v[262, 1] = 99999
    return v


def fx3_frame(values=None):
    values = fx3_values() if values is None else values
    return pd.DataFrame({'時間': pd.date_range('2026-09-01 08:00', periods=len(values), freq='min').strftime('%Y-%m-%d %H:%M:%S'),
                         'FEED': values[:, 0], 'TEMP': values[:, 1], 'PRES': values[:, 2], '產品': 'A', '機台': 'R-101'})


def spec(**changes):
    base = dict(timestamp='時間', features=list(FEATURES), timezone='Asia/Taipei',
                machine_column='機台', product_column='產品', machine=None, product=None,
                mode_column=None, campaign_column=None, mode='steady', y_column=None,
                units=dict(UNITS), sample_seconds=60)
    return {**base, **changes}


def declared(**changes):
    return spec(invalid_codes={c: list(DEFAULT_CODES) for c in FEATURES}, **changes)


def declaration(**changes):
    base = dict(machine='R-101', product='A', feature_map={c: c for c in FEATURES}, model_units=dict(UNITS),
                sample_seconds=60, anchor='2026-09-01T08:00:00+08:00', confirmed=True, actor='qa',
                note='依儀表位號與取樣設定核對')
    return {**base, **changes}


def fx3_model(root, config=None):
    """用乾淨的前 200 筆建立真的 HealthIndex 模型與 registry（不經 LLM、確定性）。config 可縮小校準次數加速。"""
    x = fx3_clean()
    hi = HealthIndex(config) if config is not None else HealthIndex()
    bundle = build_bundle('A', hi.fit(x[:200]), FEATURES, golden=x[:200], created_at='v1',
                          window=20, compute_fwer=False)
    save(bundle, str(root / 'model.joblib'))
    registry = root / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='R-101', created_at='fixture-process',
        deleted=False, dataset='fixture', area='test', current_model_id='v1')],
        models=[dict(id='v1', process_id='P', version=1, path='model.joblib')])), encoding='utf-8')
    return bundle, registry


def fast_config():
    from dataclasses import replace
    from health_index.config import DEFAULT
    return replace(DEFAULT, drift_window=20, perm_B=9, w_null_reps=5, fwer_n_boot=9)


def utc(index):
    """FX3 第 index 筆的 UTC 時間（台灣時間 08:00 起每分鐘一筆）。"""
    return (pd.Timestamp('2026-09-01 00:00', tz='UTC') + pd.Timedelta(minutes=int(index))).isoformat()
