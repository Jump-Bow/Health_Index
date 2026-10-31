"""P0-11：儀表無效值宣告（使用者裁決 2026-10-07 第四步 Q1、Q5）。

WHY：儀表斷線時 PI／DCS 常寫入 -9999、99999 這類固定數字；不宣告時系統把它們當真值評分，含斷線的時段甚至判成
「健康」。由匯入者逐參數宣告（不猜）後，這些格子標成無效（NaN，不補值不刪列），含它們的時段顯示「無法判讀」並指名
哪支儀表、幾筆、原檔哪幾列。沒宣告的既有快照，身分與內容逐位元不變。
"""
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from health_index.deploy.data_workspace import (DataWorkspace, RangeConfirmationRequired, canonical_mapping,
                                                normalize_frame, score_snapshot)
from p011_fixtures import DEFAULT_CODES, FEATURES, declaration, declared, fx3_clean, fx3_frame, fx3_model, spec


def _upload(w, f):
    return w.upload('fx3.csv', f.to_csv(index=False).encode())


def test_declared_sentinel_window_is_unknown_not_healthy(tmp_path):
    """WHY：儀表斷線不能被算成健康。沒宣告時照舊評分（不宣告就不動）；宣告後兩個時段改成無法判讀並指名儀表。"""
    bundle, _ = fx3_model(tmp_path)
    raw = fx3_frame()
    data, _ = normalize_frame(raw, spec())
    before = score_snapshot(bundle, data, spec(), declaration(), stop_gap_minutes=30)
    # 期望值改變（A7，GAP-R1.1.1.2-a 評分前的卡值檢查，預設開）：沒宣告時，PRES 連續 5 筆都是 -9999 → 現在被卡值檢查
    # 判成「卡值」而無法判讀（同一個值連續 5 筆，模型建模資料裡這一欄最長只停 1 筆）；這不是宣告的作用（宣告仍沒套用），
    # 所以種類寫卡值、不是無效值。TEMP 只有一筆 99999（不連續）卡值檢查抓不到、照舊被當真值評分——宣告仍然必要。
    assert before['points'][13]['raw_alarm'] is not None and 'invalid_inputs' not in before['points'][13]
    assert before['points'][11]['raw_alarm'] is None and before['points'][11]['invalid_inputs']['PRES']['kind'] == 'stuck'
    assert set(before['invalid_inputs']) == {'PRES'}

    data, summary = normalize_frame(raw, declared())
    assert summary['invalid_x'] == {'FEED': 0, 'TEMP': 1, 'PRES': 5}
    after = score_snapshot(bundle, data, declared(), declaration(), stop_gap_minutes=30)
    p11, p13 = after['points'][11], after['points'][13]
    assert p11['status'] == 'unavailable' and p11['raw_alarm'] is None and p11['reasons'] == ['nonfinite_input']
    assert p11['invalid_inputs'] == {'PRES': dict(source='PRES', rows=5, source_rows=[232, 233, 234, 235, 236], last_row=236)}
    assert p13['invalid_inputs'] == {'TEMP': dict(source='TEMP', rows=1, source_rows=[264], last_row=264)}
    assert after['invalid_inputs'] == {'PRES': dict(source='PRES', windows=1, rows=5), 'TEMP': dict(source='TEMP', windows=1, rows=1)}
    assert after['status'] == 'partial' and after['unavailable_windows'] == 2 and after['valid_windows'] == 13
    assert all('invalid_inputs' not in p for i, p in enumerate(after['points']) if i not in (11, 13))


def test_measurement_limits_keep_boundary_values_and_separate_blank_and_nan_text():
    """WHY：不能誤殺界線上的真值（等於上下限仍有效，與 dqi_x 物理界限同語意）；空白、nan/inf 文字、代碼、超出量測極限
    分開計數，追溯時才說得清楚哪些是原檔就沒有、哪些是依宣告標掉的。"""
    f = fx3_frame(fx3_clean()[:12]).astype({'PRES': object})
    f.loc[0, 'PRES'] = 0.0; f.loc[1, 'PRES'] = 10.0; f.loc[2, 'PRES'] = -9999
    f.loc[3, 'PRES'] = ''; f.loc[4, 'PRES'] = 'nan'; f.loc[5, 'PRES'] = 'inf'; f.loc[6, 'PRES'] = '1e400'
    f.loc[7, 'PRES'] = 10.5; f.loc[8, 'PRES'] = -0.25
    data, summary = normalize_frame(f, spec(valid_ranges={'PRES': [0, 10]}))
    pres = data['PRES'].to_numpy()
    assert pres[0] == 0.0 and pres[1] == 10.0
    assert np.isnan(pres[[2, 3, 4, 5, 6, 7, 8]]).all()
    d = summary['declared_invalid']['PRES']
    assert (d['code'], d['out_of_range'], d['blank'], d['nonfinite_text']) == (0, 3, 1, 3)
    assert d['out_of_range_values'] == [-9999.0, 10.5]
    assert summary['invalid_x']['PRES'] == 7


def test_declared_values_are_nan_not_dropped_and_no_hidden_side_channel(tmp_path):
    """WHY：不補值也不默默剔除；旗標不能藏在 frame.attrs 或資料檔的額外鍵裡（attrs 裡放 list 會讓每個時段多花
    約 100 ms；用結構斷言守住，不用計時以免 CI 抖動）。期望值改變（D1，W1 §4.1）：資料檔改成 schema 2（npz）：
    「旗標不能藏在資料檔的額外成員裡」——WHY 相同，檔案格式換了。"""
    raw = fx3_frame()
    plain, _ = normalize_frame(raw, spec())
    data, summary = normalize_frame(raw, declared())
    assert len(data) == len(plain) and data['source_row'].tolist() == plain['source_row'].tolist()
    mask = np.zeros((len(data), 3), bool); mask[230:235, 2] = True; mask[262, 1] = True
    got, ref = data[FEATURES].to_numpy(), plain[FEATURES].to_numpy()
    assert np.isnan(got[mask]).all()
    assert np.array_equal(got[~mask], ref[~mask])
    pres = summary['declared_invalid']['PRES']
    assert pres['code'] == 5 and pres['codes'] == {'-9999': 5} and pres['runs'] == 1 and pres['longest_run'] == 5
    assert pres['first_rows'] == [232, 233, 234, 235, 236] and pres['suspected_real_excursion'] == 0
    assert summary['declared_invalid']['TEMP']['codes'] == {'99999': 1}
    assert 'FEED' not in summary['declared_invalid']
    w = DataWorkspace(tmp_path / 'ws')
    big = fx3_frame(np.tile(fx3_clean(), (40, 1))[:10500])
    big.loc[:9999, 'PRES'] = -9999.0
    rec = w.create_snapshot(_upload(w, big)['id'], declared(), title='big')
    assert rec['summary']['declared_invalid']['PRES']['code'] == 10000
    with zipfile.ZipFile(w.root / rec['data_path']) as zf:  # 成員恰好是 W1 §4.1 的清單（3 個參數、0 筆化驗值）
        names = zf.namelist()
    text = ('machine_id', 'grade_label', 'mode', 'campaign_id')
    assert names == (['manifest.npy', 'process__timestamp.npy', 'process__source_file.npy', 'process__source_row.npy']
                     + [f'process__{c}__{k}.npy' for c in text for k in ('values', 'codes')]
                     + [f'process__x__{j:04d}.npy' for j in range(3)]
                     + [f'lab__{c}__{k}.npy' for c in ('item', 'machine_id') for k in ('values', 'codes')]
                     + [f'lab__{c}.npy' for c in ('sample_time', 'value', 'status', 'source_file', 'source_row')])
    _, frame = w.read_snapshot(rec['id'])
    assert frame.attrs == {}


# b01db3a（P0-11 改動前）用同一份 tests/test_data_workspace.py 的 frame()/mapping() 實際跑出的是 v1 的身分 19228d77…、
# 資料檔 eaf4ab30…（重現由 test_data_workspace_lab 的 T-W1-5 鎖住）。期望值改變（D1，W1 §4.1、§7）：資料檔改成 schema 2
# 後，用 D1 實作的 create_snapshot 對同一份輸入實際跑出的值，寫死（不在測試執行時算）。
BASELINE = dict(identity='495275fccb3afb579a5970b658efda4b259a05a9d496275a6132635ca3e534db',
                data_sha256='775d5e6c21da3a1cd6a038932931704575a4f81ea8389eba9701f41ce99deb52')


def _base_frame(n=12):
    return pd.DataFrame({'time': pd.date_range('2026-01-01', periods=n, freq='min').astype(str),
                         'pressure': np.arange(n, dtype=float), 'temp': np.arange(n, dtype=float) / 3,
                         'product': ['A'] * n, 'machine': ['M1'] * n})


def _base_mapping(**changes):
    return {**dict(timestamp='time', features=['pressure', 'temp'], timezone='Asia/Taipei',
                   machine_column='machine', product_column='product', machine='M1', product='A',
                   mode_column=None, campaign_column=None, mode='steady', y_column=None,
                   units={'pressure': 'bar', 'temp': 'C'}, sample_seconds=60), **changes}


@pytest.mark.parametrize('empty', [dict(), dict(invalid_codes=None), dict(invalid_codes={}),
                                   dict(invalid_codes={'pressure': []}), dict(invalid_codes={'pressure': ['', ' ']}),
                                   dict(valid_ranges={}), dict(valid_ranges={'pressure': [None, None]}),
                                   dict(valid_ranges={'pressure': ['', ' ']}),
                                   # D1：新的宣告是空的時，也等於沒宣告（W1 §4.5「不得替舊 mapping 補任何空鍵」）
                                   dict(lab=None), dict(lab={}), dict(descriptions={}), dict(descriptions={'pressure': ' '}),
                                   dict(value_kind=None, time_stamp_at='', value_kind_confirmed=False)])
def test_undeclared_snapshot_identity_and_data_are_byte_identical(tmp_path, empty):
    """WHY（使用者裁決 (8)）：報告、候選、使用中版本都靠快照 id 互相引用；沒宣告（或宣告是空的）時，身分與資料檔
    必須和改動前逐位元相同，也不能因為空宣告分裂出第二份快照。

    期望值改變（D1，W1 §4.1；主代理擇定 Q5）：資料版本格式升到 schema 2，同一份檔與設定的身分與資料檔**一次性**換新，
    在這裡重新釘住；舊紀錄不動、照讀，已引用舊 id 的報告、候選、模型不受影響（升版後重存＝新 id、舊的不變，由
    test_data_workspace_lab 的 T-W1-5 鎖）；舊值的重現（v1 摘要 eaf4ab30…、身分 19228d77…）也由 T-W1-5 鎖住。之後任何
    改動讓同一份輸入的身分或資料檔改變都會紅。空宣告等於沒宣告（使用者裁決 (8)）照舊。"""
    w = DataWorkspace(tmp_path)
    u = w.upload('data.csv', _base_frame().to_csv(index=False).encode())
    rec = w.create_snapshot(u['id'], _base_mapping(**empty), title='January')
    assert rec['identity'] == BASELINE['identity'] and rec['data_sha256'] == BASELINE['data_sha256']
    assert 'invalid_codes' not in rec['mapping'] and 'valid_ranges' not in rec['mapping']
    assert 'declared_invalid' not in rec['summary']
    again = w.create_snapshot(u['id'], _base_mapping(), title='January')
    assert again['id'] == rec['id'] and len(w.snapshots()) == 1


def test_declaration_identity_is_canonical(tmp_path):
    """WHY：同一個解讀不能因為輸入順序、字串或負零分裂成兩個版本；有宣告（即使 0 命中）就是新版本，宣告要留在 mapping。"""
    w = DataWorkspace(tmp_path)
    u = w.upload('data.csv', _base_frame().to_csv(index=False).encode())
    a = w.create_snapshot(u['id'], _base_mapping(invalid_codes={'pressure': [-9999, 99999]}))
    b = w.create_snapshot(u['id'], _base_mapping(invalid_codes={'pressure': ['99999', '-9999.0', -9999]}))
    assert a['id'] == b['id']
    assert a['mapping']['invalid_codes'] == {'pressure': [-9999.0, 99999.0]}
    z1 = w.create_snapshot(u['id'], _base_mapping(invalid_codes={'temp': [0.0]}))
    z2 = w.create_snapshot(u['id'], _base_mapping(invalid_codes={'temp': [-0.0]}))
    assert z1['id'] == z2['id']
    assert '"temp":[0.0]' in json.dumps(z2['mapping']['invalid_codes'], separators=(',', ':'))
    assert a['identity'] != BASELINE['identity']
    assert a['summary']['declared_invalid'] == {}  # 宣告了、沒找到
    r1 = w.create_snapshot(u['id'], _base_mapping(valid_ranges={'pressure': ['0', 20]}))
    r2 = w.create_snapshot(u['id'], _base_mapping(valid_ranges={'pressure': [0.0, '20.0'], 'temp': [None, '']}))
    assert r1['id'] == r2['id'] and r1['mapping']['valid_ranges'] == {'pressure': [0.0, 20.0]}
    assert canonical_mapping(_base_mapping(invalid_codes={'pressure': []})) == _base_mapping()


def test_per_parameter_codes_only_mark_their_own_column():
    """WHY（使用者裁決 Q1：每個參數各自一組）：某參數的 99999 可能是合法值；把它從那個參數的代碼刪掉後，那個參數的
    99999 不能再被標成無效，其他參數照舊。保存時逐參數列出各代碼命中筆數。"""
    v = fx3_values_with_shared_99999()
    codes = {c: list(DEFAULT_CODES) for c in FEATURES}
    codes['TEMP'] = [-9999, -99999]  # TEMP 的 99999 是合法值
    data, summary = normalize_frame(fx3_frame(v), spec(invalid_codes=codes))
    assert data['TEMP'].iloc[262] == 99999 and np.isnan(data['PRES'].iloc[100])
    assert summary['declared_invalid']['PRES']['codes'] == {'-9999': 5, '99999': 1}
    assert 'TEMP' not in summary['declared_invalid']


def fx3_values_with_shared_99999():
    v = fx3_clean(); v[230:235, 2] = -9999; v[262, 1] = 99999; v[100, 2] = 99999
    return v


@pytest.mark.parametrize('bad, words', [
    # 期望值改變（P1-M5，使用者裁決 Q-M3「每個參數可宣告文字型無效值代碼」）：原本用 'abc' 驗「不是數字」，現在
    # 'abc' 是合法的文字代碼（例如 Bad Input）。WHY 不變——看起來像手誤的數字（只多一個英文字母）仍要擋下並指名。
    (dict(invalid_codes={'PRES': ['9999O']}), ['PRES', '「9999O」', '不是數字']),
    (dict(invalid_codes={'PRES': ['nan']}), ['PRES', 'nan', '無限大']),
    (dict(invalid_codes={'PRES': [float('inf')]}), ['PRES', '無限大']),
    (dict(invalid_codes={'產品': [-9999]}), ['產品', '不是已選的製程參數']),
    (dict(valid_ranges={'PRES': [0, 'inf']}), ['PRES', '量測上限', '無限大']),
    (dict(valid_ranges={'PRES': ['nan', 10]}), ['PRES', '量測下限']),
    (dict(valid_ranges={'PRES': [10, 0]}), ['PRES', '量測下限要小於上限', '10', '0']),
    (dict(valid_ranges={'PRES': ['x', 10]}), ['PRES', '量測下限', '「x」', '不是數字']),
    (dict(valid_ranges={'產品': [0, 10]}), ['產品', '不是已選的製程參數']),
])
def test_invalid_declaration_errors_are_plain_chinese(bad, words):
    """WHY：看不懂的訊息等於沒擋；要指名欄位與值，且不能露出 Python 的英文例外。"""
    with pytest.raises(ValueError) as exc:
        normalize_frame(fx3_frame(), spec(**bad))
    text = str(exc.value)
    assert all(w in text for w in words), text
    assert not any(e in text for e in ('could not convert', 'Out of range float', 'invalid literal'))


def test_text_status_still_blocks_with_source_row():
    """WHY（使用者裁決 Q4：維持現狀）：PI／DCS 的文字狀態（I/O Timeout、Bad Input）不能被默默收成無效值，
    仍要擋下並給原檔列號，讓人回頭確認。"""
    f = fx3_frame().astype({'PRES': object}); f.loc[40, 'PRES'] = 'Bad Input'
    with pytest.raises(ValueError, match=r'PRES 含非數值，請修正原檔列 \[42\]'):
        normalize_frame(f, declared())


def test_report_names_instrument_and_keeps_declaration(tmp_path):
    """WHY（需求 (2)(4)）：報告要以模型參數名列出來源欄與筆數，並把宣告與分類隨報告封存，重開內容相同。"""
    _, registry = fx3_model(tmp_path)
    w = DataWorkspace(tmp_path / 'ws')
    rec = w.create_snapshot(_upload(w, fx3_frame())['id'], declared(), title='FX3')
    report = w.evaluate(rec['id'], registry, tmp_path, 'v1', declaration())
    assert report['result']['invalid_inputs']['PRES'] == dict(source='PRES', windows=1, rows=5)
    assert report['snapshot']['mapping']['invalid_codes']['PRES'] == [-99999.0, -9999.0, 99999.0]
    assert report['snapshot']['summary']['declared_invalid']['PRES']['code'] == 5
    assert DataWorkspace(w.root).report(report['id']) == report


def _drift_frame():
    """紅隊 rt2：PRES 從 3 漸漂到 14（真實製程偏移），中間有小雜訊。"""
    v = fx3_clean()
    v[:, 2] = np.linspace(3, 14, len(v)) + np.random.default_rng(3).normal(0, .05, len(v))
    return fx3_frame(v)


def test_range_declaration_does_not_silently_hide_real_excursion(tmp_path):
    """WHY（成功判準 2＋使用者裁決 Q5）：量測極限若被填成規格界限（PRES 0–10），會把最該抓的偏移變成「無法判讀」。
    偵測到「從範圍內逐步越過界線」時要醒目提醒，而且沒有勾選「我確認這是儀表量程，不是規格界限」不能保存；
    真的斷線（突然跳成 99999）不觸發。"""
    _, summary = normalize_frame(_drift_frame(), spec(valid_ranges={'PRES': [0, 10]}))
    assert summary['declared_invalid']['PRES']['suspected_real_excursion'] >= 1
    w = DataWorkspace(tmp_path)
    u = _upload(w, _drift_frame())
    with pytest.raises(RangeConfirmationRequired) as exc:
        w.create_snapshot(u['id'], spec(valid_ranges={'PRES': [0, 10]}))
    assert '看起來像真實的製程偏移' in str(exc.value) and '我確認這是儀表量程，不是規格界限' in str(exc.value)
    assert '量測上限 10' in str(exc.value)
    assert w.snapshots() == []
    rec = w.create_snapshot(u['id'], spec(valid_ranges={'PRES': [0, 10]}), range_confirmed=True)
    assert rec['range_confirmation'] == dict(confirmed=True, columns=['PRES'])
    v = fx3_clean(); v[150:160, 2] = 99999  # 對照：真的斷線
    _, control = normalize_frame(fx3_frame(v), spec(valid_ranges={'PRES': [0, 200]}))
    assert control['declared_invalid']['PRES']['out_of_range'] == 10
    assert control['declared_invalid']['PRES']['suspected_real_excursion'] == 0
    plain = w.create_snapshot(_upload(w, fx3_frame(v))['id'], spec(valid_ranges={'PRES': [0, 200]}))
    assert 'range_confirmation' not in plain


def test_intermittent_unavailable_breaking_persistence_is_disclosed(tmp_path):
    """WHY（使用者裁決 Q3）：持續偏移中每隔一段夾一筆斷線碼時，計數一直被歸零，紅燈永遠出不來（紅隊實測 14→0）。
    計數規則不改，但要算出「有幾個超標時段緊鄰無法判讀的時段」並揭露；乾淨資料不出現這個鍵。"""
    bundle, _ = fx3_model(tmp_path)
    v = fx3_clean()
    v[100:, 2] += 6.0  # 持續偏移
    for start in range(100, 300, 40):
        v[start + 5, 2] = -9999  # 每隔一段夾一筆斷線碼
    data, _ = normalize_frame(fx3_frame(v), declared())
    result = score_snapshot(bundle, data, declared(), declaration(), stop_gap_minutes=30)
    assert result['interrupted_by_unavailable'] > 0
    clean, _ = normalize_frame(fx3_frame(fx3_clean()), declared())
    assert 'interrupted_by_unavailable' not in score_snapshot(bundle, clean, declared(), declaration(), stop_gap_minutes=30)
