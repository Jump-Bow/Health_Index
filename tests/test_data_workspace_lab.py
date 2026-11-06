"""D1（施工圖 W1 第二版）：資料版本 v2——化驗表、點位描述、取值方式（後端）。

WHY 總述（Rule 9）：分析師的品質建模流程第一步是「每筆例行化驗（Y）綁前 24 小時製程資料（X）為一批」；在這一批之前，
畫面上選的「品質量測 Y 欄位」只檢查欄位存在、數值從來沒有保存，之後的切批、配對、建模全都沒有東西可用。這一批把化驗值存成
資料版本裡的化驗表（每筆一列，空白不算一筆、不內插不補值），資料檔改成 schema 2（npz，製程表＋化驗表放同一個檔）。
這些測試在下列任一情況回來時必須失敗：化驗值被補值或內插、配錯時間／機台／項目名稱、無效值代碼被當真值、PI 平均或保持值
被當成一筆一筆的化驗而默默存下、舊的資料版本讀不到或讀成不同的數字、同一份資料因為時鐘或寫法分裂成多個版本、被改過的資料檔
讀出別種例外（整頁壞掉）或被反序列化、資料來源設定帶著化驗值或取值方式（改到資料流身分）。

畫面與訊息的字照 W1 原文（化驗值、化驗項目…；使用者 2026-10-31 裁決）。程式識別字與存檔的鍵（lab、invalid_code…）照 W1。
新名稱（read_lab、LabConfirmationRequired…）一律在測試裡才取（``dw.xxx``），未改的程式上各自紅，不會收集失敗。
"""
import hashlib
import io
import json
import socket
import sqlite3
import struct
import time
import warnings
import zipfile
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest

import health_index.deploy.data_workspace as dw
from health_index.deploy import workspace_datasets as wsd
from p011_fixtures import FEATURES, UNITS, fx3_clean, fx3_frame, spec

PARSE = dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=',')
# D1 之前（b01db3a 起）tests/test_data_workspace_invalid.py 的 _base_frame()/_base_mapping() 實際保存的 v1 值（寫死）
V1_DATA = 'eaf4ab30715b03a9774a036f59eb6329500a288e44798ccd06ffacc94e7893b2'
V1_IDENTITY = '19228d77c7cd3e2d5cc2e28bb731facd3f3d4748c6512f10aa5a8f883a970820'


def _decl(item='', unit='%', spec_low=None, spec_high=None, invalid_codes='-9999、-99999、99999', description=''):
    return dict(item=item, unit=unit, spec_low=spec_low, spec_high=spec_high, invalid_codes=invalid_codes,
                description=description)


def _frame(n, **lab_cells):
    """fx3 的前 n 列（台灣時間、沒寫時差、每分鐘一筆、機台 R-101）＋化驗值欄（{欄: {列位置: 文字}}，其餘空白）。"""
    f = fx3_frame(fx3_clean()[:n])
    for col, cells in lab_cells.items():
        values = [''] * n
        for i, text in cells.items():
            values[i] = text
        f[col] = values
    return f


def _save(w, f, mapping, name='lab.csv', **kw):
    u = w.upload(name, f.to_csv(index=False).encode())
    return w.create_snapshot(u['id'], mapping, **kw)


def _data(w, rec):
    return (w.root / rec['data_path']).read_bytes()


def _members(p):
    """W1 §4.1 的成員清單（含順序），p＝製程參數個數；寫死在測試裡，不取程式的常數。"""
    names = ['manifest.npy', 'process__timestamp.npy', 'process__source_file.npy', 'process__source_row.npy']
    names += [f'process__{c}__{k}.npy' for c in ('machine_id', 'grade_label', 'mode', 'campaign_id')
              for k in ('values', 'codes')]
    names += [f'process__x__{j:04d}.npy' for j in range(p)]
    return names + ['lab__item__values.npy', 'lab__item__codes.npy', 'lab__machine_id__values.npy',
                    'lab__machine_id__codes.npy', 'lab__sample_time.npy', 'lab__value.npy', 'lab__status.npy',
                    'lab__source_file.npy', 'lab__source_row.npy']


def _v1_record(w, upload_id, mapping, title='January'):
    """照 D1 之前 create_snapshot 的 JSON 寫法（原樣照抄）封存一份 v1 資料版本，紀錄直接寫進 catalog（沒有 schema_version、
    sources；比照 test_ui_next_step_g4::test_tw2d 直接寫 catalog）。回 (紀錄, 資料檔位元組)。"""
    raw = w.read_upload(upload_id, **PARSE)
    spec_ = dw.canonical_mapping({**mapping, 'header_row': 1})
    frame, summary = dw.normalize_frame(raw, spec_)
    columns = {c: [None if pd.isna(v) else v.isoformat() if isinstance(v, pd.Timestamp)
                   else v.item() if isinstance(v, np.generic) else v for v in frame[c]] for c in frame}
    data = dw._json(dict(schema_version=1, columns=columns)).encode()
    path, digest = w._seal(data, '.json')
    identity = dw._digest(dw._json(dict(upload=upload_id, mapping=spec_, parse=dict(PARSE), data_digest=digest)).encode())
    rec = dict(id=uuid4().hex, identity=identity, created_at=dw._now(), title=title, upload_id=upload_id, mapping=spec_,
               parse=dict(PARSE), summary=summary, data_path=path, data_sha256=digest, header=list(raw.columns))
    con = sqlite3.connect(w.db)
    try:
        con.execute('INSERT INTO snapshots VALUES (?,?,?)', (rec['id'], identity, dw._json(rec)))
        con.commit()
    finally:
        con.close()
    return rec, data


def _body(w, snapshot_id):
    con = sqlite3.connect(w.db)
    try:
        return con.execute('SELECT body FROM snapshots WHERE id=?', (snapshot_id,)).fetchone()[0]
    finally:
        con.close()


# ---------------- T-W1-1 ----------------
def test_lab_cells_become_samples_at_their_row_without_fill(tmp_path):
    """T-W1-1 WHY：化驗值被內插或補值，就不是實際量到的品質（設計 :623）；配錯時間、機台或項目名稱，之後切批就會配到別的
    製程資料或別的項目。既有測試沒有覆蓋這一點（化驗值從來沒保存過）。"""
    n = 120
    f = fx3_frame(fx3_clean()[:n])
    f['時間'] = list(pd.date_range('2026-09-01 08:00', periods=60, freq='min').strftime('%Y-%m-%d %H:%M')) * 2  # 沒寫時差
    f['機台'] = [' L1 '] * 60 + ['L2'] * 60  # 前後空白：製程表會去掉，化驗表要用同一個值
    y1, y2 = [''] * n, [''] * n
    y1[3], y1[50], y1[51] = '98.25', '97.31', '0.1'
    y2[50], y2[90] = '1234.5', '1230.0625'
    f['Y1'], f['Y2'] = y1, y2
    w = dw.DataWorkspace(tmp_path / 'ws')
    rec = _save(w, f, spec(lab={'Y1': _decl(item='純度'), 'Y2': _decl(item='黏度', unit='cP')}), title='9 月')
    lab = dw.read_lab(rec, _data(w, rec))
    assert list(lab.columns) == ['item', 'machine_id', 'sample_time', 'value', 'status', 'source_file', 'source_row']
    assert lab['item'].tolist() == ['純度', '純度', '純度', '黏度', '黏度']  # 宣告的項目名稱，不是原檔欄名
    assert lab['machine_id'].tolist() == ['L1', 'L1', 'L1', 'L1', 'L2']
    assert str(lab['sample_time'].dtype) == 'datetime64[ns, UTC]'
    assert [t.isoformat() for t in lab['sample_time']] == [
        '2026-09-01T00:03:00+00:00', '2026-09-01T00:50:00+00:00', '2026-09-01T00:51:00+00:00',
        '2026-09-01T00:50:00+00:00', '2026-09-01T00:30:00+00:00']  # 那一列的台灣時間換成 UTC
    assert lab['value'].tolist() == [98.25, 97.31, 0.1, 1234.5, 1230.0625]  # 逐位相同（float('97.31') 照原樣）
    assert lab['status'].tolist() == ['valid'] * 5
    assert lab['source_file'].tolist() == [0] * 5 and lab['source_row'].tolist() == [5, 52, 53, 52, 92]
    s = rec['summary']['lab']
    assert (s['純度']['samples'], s['純度']['blank'], s['黏度']['samples']) == (3, 117, 2)
    assert s['純度']['column'] == 'Y1' and s['純度']['time_source'] == 'row'
    _, process = w.read_snapshot(rec['id'])
    assert 'Y1' not in process and 'Y2' not in process and set(process['machine_id']) == {'L1', 'L2'}
    plain = _save(w, f.drop(columns=['Y1', 'Y2']), spec(), name='plain.csv', title='沒有化驗值欄')
    pd.testing.assert_frame_equal(process, w.read_snapshot(plain['id'])[1], check_exact=True)


# ---------------- T-W1-2 ----------------
def test_lab_invalid_codes_blank_and_text_follow_the_declaration(tmp_path):
    """T-W1-2 WHY：化驗系統斷線寫的 -9999 被當真值，模型會學到假的品質；規格外的真值被當無效，偏移就看不到；不認得的文字
    不猜（擋下並給原檔列號）。與既有 P0-11 測試（test_data_workspace_invalid.py）的差別：那些只涵蓋製程參數，化驗值欄是
    新的分支。"""
    f = _frame(20, Y1={2: '-9999', 5: 'Bad  Input', 8: 'nan', 11: '  ', 14: '30', 17: '12.5'})
    decl = {'Y1': _decl(item='純度', spec_high='20', invalid_codes='-9999、Bad Input')}
    w = dw.DataWorkspace(tmp_path / 'ws')
    rec = _save(w, f, spec(lab=decl))
    lab = dw.read_lab(rec, _data(w, rec))
    assert lab['source_row'].tolist() == [4, 7, 16, 19]  # nan 與空白不是一筆
    assert lab['status'].tolist() == ['invalid_code', 'invalid_code', 'valid', 'valid']
    assert np.isnan(lab['value'].to_numpy()[:2]).all() and lab['value'].tolist()[2:] == [30.0, 12.5]  # 30 超出規格照樣是 valid
    s = rec['summary']['lab']['純度']
    assert s['codes'] == {'-9999': 1, 'Bad Input': 1} and (s['invalid'], s['samples']) == (2, 2)
    assert (s['nonfinite_text'], s['blank']) == (1, 15)
    other = _frame(20, Y1={6: 'OVER', 9: 'OVER', 12: '11.5'})
    with pytest.raises(ValueError) as e:
        _save(w, other, spec(lab=decl), name='other.csv')
    text = str(e.value)
    assert 'Y1' in text and '[8, 11]' in text and '「OVER」' in text and '無效值代碼' in text
    # 沒有英文字母的符號（<0.01、-、*）不能宣告成文字代碼（_text_code 不收）：提示不能叫人「加進無效值代碼」（走不通），
    # 改叫人在原檔改成空白或數字（D1 修正回合，主代理擇定：只改提示、不放寬代碼規則）
    for symbol in ('<0.01', '-', '*'):
        with pytest.raises(ValueError) as e:
            _save(w, _frame(20, Y1={4: symbol, 9: '12.5'}), spec(lab=decl), name=f'symbol{ord(symbol[0])}.csv')
        text = str(e.value)
        assert f'「{symbol}」' in text and '改成空白' in text and '低於偵測極限' in text, text
        assert '加進這一欄的無效值代碼' not in text, text
        # 使用者 2026-11-01 定案（低於偵測極限的值很少出現，照建議）：改成空白＝那一筆當成沒有化驗、那一批不拿來建模；
        # 提示要講清楚改成空白的後果，不能再說「之後再定怎麼處理」（已經定了，照舊寫會讓人以為還要等）
        assert '當成沒有化驗' in text and '再定' not in text, text
        # 第三輪（兩位複驗者都提）：同一天例行時刻附近若還有別筆化驗（例如重量），那一筆會被當成例行、那一批照樣用；
        # 提示不能說「那一批一定不用」
        assert '別筆化驗可以當例行' in text and '建模時那一批不用' not in text, text
    assert len(w.snapshots()) == 1


# ---------------- T-W1-3 ----------------
def test_lab_declaration_is_validated_and_never_doubles_as_x(tmp_path):
    """T-W1-3 WHY：化驗值混進 X，模型就拿答案預測答案；項目名稱重複或含分隔符號，之後批的識別碼會撞；宣告的欄不在檔案裡還
    照存，化驗表就默默是空的。與既有 test_roles_and_unknown_units_cannot_become_x 的差別：那條只管 X 與既有角色，化驗值欄
    是新角色。"""
    f = _frame(20, Y1={3: '98.5'}, Y2={5: '1.5'})
    w = dw.DataWorkspace(tmp_path / 'ws')
    cases = [
        (spec(features=FEATURES + ['Y1'], units={**UNITS, 'Y1': '%'}, lab={'Y1': _decl()}), 'Y1', '已選成製程參數 X'),
        (spec(lab={'機台': _decl()}), '機台', '已是時間、機台、產品、模式、生產段欄'),
        (spec(lab={'Y1': _decl(unit=' ')}), 'Y1', '要註明單位'),
        (spec(lab={'Y1': _decl(item='純度@1')}), 'Y1', '不能含「@」「#」'),
        (spec(lab={'Y1': _decl(), 'Y2': _decl(item='y1')}), 'Y1', '重複（不分大小寫算同一個）'),
        (spec(lab={'Y1': _decl(spec_low='20', spec_high='20')}), 'Y1', '規格下限要小於上限'),
        (spec(lab={'y_value': _decl()}), 'y_value', '系統保留的欄名'),
        (spec(lab=['Y1']), '', '逐欄填寫'),
        (spec(lab={'Y1': {'unit': '%', 'units': 'g/L'}}), 'Y1', '設定有不認得的項目：units'),  # 打錯鍵不能默默忽略
        (spec(lab={'Y9': _decl()}), '', '缺少已指定的時間或資料欄位'),  # normalize_frame 的訊息（只有這一條抓得到 M7）
    ]
    for mapping, column, words in cases:
        with pytest.raises(ValueError) as e:
            _save(w, f, mapping)
        assert words in str(e.value) and column in str(e.value), (words, str(e.value))
    assert w.snapshots() == []


# ---------------- T-W1-4 ----------------
def test_dense_held_or_placeholder_lab_column_needs_confirmation_at_the_boundaries(tmp_path, monkeypatch):
    """T-W1-4 WHY：PI 對化驗點位做平均或保持上一筆的值時，看起來像資料、其實不是一筆一筆的化驗（審查 A S10），照存會把同一筆
    化驗算成很多筆；沒化驗的列填代碼，總覽圖會畫出一大片無效值；門檻差一列就是另一個結果，所以邊界要鎖住。確認只是「有人
    看過」，不能改變資料版本的身分。既有測試沒有覆蓋這一點。"""
    decl = {'Y1': _decl(item='Y1', invalid_codes='-9999')}
    w = dw.DataWorkspace(tmp_path / 'ws')

    def distinct(k, start=0):
        return {i: f'{10 + i / 8:.4f}' for i in range(start, start + k)}
    assert _save(w, _frame(100, Y1=distinct(50)), spec(lab=decl), name='50.csv')  # 50／100 不算「超過一半」
    with pytest.raises(dw.LabConfirmationRequired) as e:
        _save(w, _frame(100, Y1=distinct(51)), spec(lab=decl), name='51.csv')
    text = str(e.value)
    assert e.value.columns == ['Y1'] and '51／100' in text and '暫定' in text and '最長連續' not in text
    assert _save(w, _frame(100, Y1={i: '12.5' for i in range(10, 15)}), spec(lab=decl), name='run5.csv')
    with pytest.raises(dw.LabConfirmationRequired) as e:
        _save(w, _frame(100, Y1={i: '12.5' for i in range(10, 16)}), spec(lab=decl), name='run6.csv')
    assert '最長連續 6 列是同一個值' in str(e.value) and e.value.columns == ['Y1']
    held = {**{i: '-9999' for i in range(30, 90)}, **distinct(10)}
    with pytest.raises(dw.LabConfirmationRequired) as e:
        _save(w, _frame(100, Y1=held), spec(lab=decl), name='codes.csv')
    assert '不要填成代碼' in str(e.value) and 'PI 對化驗點位做了平均' not in str(e.value)
    two = _frame(100, Y1={**distinct(26), 60: '9.5', 70: '9.75'})  # L1 26／50（52%），L2 2／50；兩台合起來只有 28%
    two['機台'] = ['L1'] * 50 + ['L2'] * 50
    two['時間'] = list(pd.date_range('2026-09-01 08:00', periods=50, freq='min').strftime('%Y-%m-%d %H:%M:%S')) * 2
    with pytest.raises(dw.LabConfirmationRequired) as e:
        _save(w, two, spec(lab=decl), name='two.csv')
    assert '在機台 L1：26／50' in str(e.value) and 'L2' not in str(e.value)
    # 兩台都填代碼（L1 60／100 觸發、L2 30／100 沒觸發）：句子的筆數是那一台的，括號只列代碼、不列整欄合計的筆數
    coded = _frame(200, Y1={**{i: '-9999' for i in range(60)}, **{i: '-9999' for i in range(100, 130)}})
    coded['機台'] = ['L1'] * 100 + ['L2'] * 100
    coded['時間'] = list(pd.date_range('2026-09-01 08:00', periods=100, freq='min').strftime('%Y-%m-%d %H:%M:%S')) * 2
    with pytest.raises(dw.LabConfirmationRequired) as e:
        _save(w, coded, spec(lab=decl), name='coded.csv')
    text = str(e.value)
    assert '在機台 L1：60／100 列是無效值代碼（代碼 -9999）' in text and '90 筆' not in text and 'L2' not in text, text
    assert len(w.snapshots()) == 2  # 沒勾的都沒存
    dense = _frame(100, Y1=distinct(51))
    confirmed = _save(w, dense, spec(lab=decl), name='51.csv', lab_confirmed=True)
    assert confirmed['lab_confirmation'] == {'confirmed': True, 'columns': ['Y1']}
    assert confirmed['summary']['lab']['Y1']['suspect'] == ['dense'] and len(w.snapshots()) == 3
    monkeypatch.setattr(dw, 'LAB_DENSE_SHARE', 1.0)  # 另一個工作區：門檻調到不可能觸發，不勾直接存
    plain = _save(dw.DataWorkspace(tmp_path / 'other'), dense, spec(lab=decl), name='51.csv')
    assert 'lab_confirmation' not in plain and plain['identity'] == confirmed['identity']


# ---------------- T-W1-5 ----------------
def test_v1_versions_still_read_identically_and_say_they_have_no_lab_table(tmp_path):
    """T-W1-5 WHY：已存的資料版本是報告、候選、使用中版本互相引用的根；新格式不能讓舊的讀不到或讀成不同的數字；升版只能
    多一個新版本，不能動到舊的。D1 之後所有既有測試都只建 v2，沒有任何一條讀 v1 檔。"""
    from test_data_workspace_invalid import _base_frame, _base_mapping
    w = dw.DataWorkspace(tmp_path / 'ws')
    u = w.upload('data.csv', _base_frame().to_csv(index=False).encode())
    old, v1 = _v1_record(w, u['id'], _base_mapping())
    assert hashlib.sha256(v1).hexdigest() == V1_DATA  # 重建的就是舊格式
    assert old['identity'] == V1_IDENTITY  # 舊身分重現（canonical_mapping 對舊 mapping 不多放任何鍵）
    body = _body(w, old['id'])
    rec1, frame1 = w.read_snapshot(old['id'])
    assert rec1 == old
    with pytest.raises(dw.LabUnavailable) as e:
        dw.read_lab(old, v1)
    assert e.value.reason == 'legacy_version' and '「January」' in str(e.value) and '化驗表功能之前存的' in str(e.value)
    new = w.create_snapshot(u['id'], _base_mapping(), title='January')
    assert new.get('schema_version') == 2 and new['id'] != old['id'] and new['identity'] != old['identity']
    pd.testing.assert_frame_equal(frame1, w.read_snapshot(new['id'])[1], check_exact=True)  # 含欄序、dtype
    assert _body(w, old['id']) == body and len(w.snapshots()) == 2  # 舊紀錄逐字不變
    assert w.read_snapshot(old['id'])[0] == old
    v2 = _data(w, new)
    for rec, data in ((old, v2), (new, v1)):
        with pytest.raises(ValueError, match='格式版本不一致'):
            dw.snapshot_frame(rec, data)


# ---------------- T-W1-6 ----------------
def test_v2_writer_layout_is_fixed_deterministic_and_guarded(tmp_path, monkeypatch):
    """T-W1-6 WHY：封存檔以內容定址、以摘要去重：寫法跟著時鐘或 Python 版本變，同一份資料會分裂成多個版本，現場 3.12 的
    釘值測試也會壞；時間單位錯一千倍、文字結尾被吃掉、多的欄被默默丟掉，都是「存了但存錯」。與既有 test_reimport_identity…、
    test_concurrent_import… 的差別：那兩條只在同一秒、同一程序內，抓不到跟著時鐘變；寫檔端的檢查是新行為。"""
    f = _frame(60, Y1={5: '12.5', 30: '13.25', 40: '-9999'})
    mapping = spec(lab={'Y1': _decl(item='純度')})
    w = dw.DataWorkspace(tmp_path / 'ws')
    u = w.upload('lab.csv', f.to_csv(index=False).encode())
    rec = w.create_snapshot(u['id'], mapping)
    blob = _data(w, rec)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        infos = zf.infolist()
    assert rec['data_path'].endswith('.npz') and [i.filename for i in infos] == _members(3)
    for info in infos:
        assert (info.compress_type, info.date_time, info.create_system) == (zipfile.ZIP_STORED, (1980, 1, 1, 0, 0, 0), 0)
        head = struct.unpack('<4sHHHHHIIIHH', blob[info.header_offset:info.header_offset + 30])
        assert head[0] == b'PK\x03\x04' and head[1] == 20 and head[10] == 0, info.filename  # 不用 zip64、沒有額外欄位
    raw = w.read_upload(u['id'], **PARSE)
    spec_ = dw.canonical_mapping({**mapping, 'header_row': 1})
    frame, _ = dw.normalize_frame(raw, spec_)
    lab, _ = dw.normalize_lab(raw, spec_, frame)
    real = time.localtime
    with monkeypatch.context() as m:  # 換一個系統時鐘再寫：位元組相同
        m.setattr(time, 'time', lambda: 1_900_000_000.0)
        m.setattr(time, 'localtime', lambda secs=None: real(1_900_000_000.0))
        assert dw._v2_bytes(frame, spec_['features'], lab) == blob
    us, lab_us = frame.copy(), lab.copy()
    us['timestamp'] = us['timestamp'].dt.as_unit('us')
    lab_us['sample_time'] = lab_us['sample_time'].dt.as_unit('us')
    assert str(us['timestamp'].dtype) == 'datetime64[us, UTC]'
    assert dw._v2_bytes(us, spec_['features'], lab_us) == blob  # 微秒的時間也照奈秒存
    nul = frame.copy()
    nul['machine_id'] = 'R-101\x00'
    with pytest.raises(ValueError, match='NUL'):
        dw._v2_bytes(nul, spec_['features'], lab)
    with pytest.raises(ValueError, match='多了：extra'):
        dw._v2_bytes(frame.assign(extra=1.0), spec_['features'], lab)
    u2 = w.upload('other.csv', _frame(60, Y1={7: '14.5'}).to_csv(index=False).encode())
    before = sorted(p.name for p in (w.root / 'artifacts').iterdir())
    monkeypatch.setattr(dw, 'V2_FILE_MAX', 1000)
    with pytest.raises(ValueError, match='這份資料太大'):
        w.create_snapshot(u2['id'], mapping)
    assert sorted(p.name for p in (w.root / 'artifacts').iterdir()) == before and len(w.snapshots()) == 1


# ---------------- T-W1-7 ----------------
def test_identity_follows_every_new_declaration_but_not_its_spelling(tmp_path):
    """T-W1-7 WHY：資料版本以身分互相引用：該分的不分，會拿到舊的宣告（例如舊的單位）；不該分的分了，同一份資料出現兩個版本。
    與既有 test_declaration_identity_is_canonical 的差別：那條只管 invalid_codes、valid_ranges，新鍵是新分支。"""
    f = _frame(40, Y1={3: '12.5', 20: '13'})
    w = dw.DataWorkspace(tmp_path / 'ws')
    u = w.upload('lab.csv', f.to_csv(index=False).encode())
    lab0 = dict(item='純度', unit='%', spec_low='', spec_high='20', invalid_codes='-9999、99999', description='出料純度')
    base = dict(descriptions={'FEED': '主進料流量'}, value_kind='time_weighted_average', time_stamp_at='start',
                value_kind_confirmed=True)

    def save(title='9 月', lab=None, **changes):
        return w.create_snapshot(u['id'], spec(**{**base, 'lab': {'Y1': {**lab0, **(lab or {})}}, **changes}), title=title)
    first = save()
    variants = [dict(lab=dict(unit='g/L')), dict(lab=dict(spec_high='21')), dict(lab=dict(spec_low='1')),
                dict(lab=dict(invalid_codes='-9999')), dict(lab=dict(item='純度二')), dict(lab=dict(description='純度')),
                dict(descriptions={'FEED': '進料'}), dict(value_kind='interpolated', time_stamp_at=None),
                dict(time_stamp_at='end'), dict(value_kind_confirmed=False)]
    identities = [first['identity']] + [save(**v)['identity'] for v in variants]
    assert len(set(identities)) == len(variants) + 1  # 每一項宣告都進身分
    for same in (dict(lab=dict(invalid_codes='99999、-9999')), dict(lab=dict(invalid_codes=['-9999.0', 99999])),
                 dict(lab=dict(description='  出料純度 ')), dict(lab=dict(spec_high=20.0, spec_low=None)),
                 dict(descriptions={'FEED': ' 主進料流量  ', 'TEMP': '  '}), dict(title='只改名稱')):
        assert save(**same)['id'] == first['id'], same
    interp = save(value_kind='interpolated', time_stamp_at='start')
    assert 'time_stamp_at' not in interp['mapping']  # 當時值沒有區間
    assert save(value_kind='interpolated', time_stamp_at=None)['id'] == interp['id']


# ---------------- T-W1-8 ----------------
def test_value_kind_declaration_is_checked_and_recorded_as_unconfirmed_by_default():
    """T-W1-8 WHY：建模與監控的取值方式不同會整條線誤報（R-18，試用實測 73 段裡 72 段告警，report.md:636）；「沒確認」與
    「沒記錄」要分得出來（審查 A N11）；`1`、'true' 不是使用者勾的（審查 A N-8）。既有測試沒有覆蓋這一點。"""
    base = spec()
    for changes, words in [(dict(value_kind='average'), '不認得'),
                           (dict(value_kind='time_weighted_average'), '起點或終點'),
                           (dict(value_kind='time_weighted_average', time_stamp_at='middle'), '起點或終點'),
                           (dict(time_stamp_at='start'), '沒有選取值方式'),
                           (dict(value_kind_confirmed=True), '沒有選取值方式'),
                           (dict(value_kind='interpolated', value_kind_confirmed=1), '有勾或沒勾'),
                           (dict(value_kind='interpolated', value_kind_confirmed='true'), '有勾或沒勾')]:
        with pytest.raises(ValueError, match=words):
            dw.canonical_mapping({**base, **changes})
    plain = dw.canonical_mapping({**base, 'value_kind': 'time_weighted_average', 'time_stamp_at': 'start'})
    assert (plain['value_kind'], plain['time_stamp_at'], plain['value_kind_confirmed']) == ('time_weighted_average', 'start',
                                                                                            False)
    assert dw.value_kind_of(plain) == {'kind': 'time_weighted_average', 'stamp': 'start', 'confirmed': False}
    yes = dw.canonical_mapping({**base, 'value_kind': 'interpolated', 'value_kind_confirmed': True})
    assert dw.value_kind_of(yes) == {'kind': 'interpolated', 'stamp': None, 'confirmed': True}
    none = dw.canonical_mapping(base)
    assert not {'value_kind', 'time_stamp_at', 'value_kind_confirmed'} & set(none) and dw.value_kind_of(none) is None
    assert dw.canonical_mapping({**base, 'value_kind_confirmed': False, 'time_stamp_at': ''}) == none


# ---------------- T-W1-9 ----------------
def test_old_and_new_versions_of_the_same_file_build_the_same_dataset(tmp_path, monkeypatch):
    """T-W1-9 WHY：連續監控與建模精靈讀資料版本都經 workspace_datasets（_resolve → snapshot_frame）；換了讀法，舊資料版本建的
    線（模型、時間線、綁資料來源的預設）不能變。與既有 test_workspace_datasets.py 的差別：那些都只建新存的資料版本，沒有一條
    讀 v1 檔。"""
    from health_index.deploy import ingest
    from test_data_workspace_invalid import _base_frame, _base_mapping
    root = tmp_path / 'ws'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()
    w = dw.DataWorkspace(root)
    u = w.upload('data.csv', _base_frame(40).to_csv(index=False).encode())
    old, _ = _v1_record(w, u['id'], _base_mapping())
    new = w.create_snapshot(u['id'], _base_mapping(), title='January')
    assert new.get('schema_version') == 2 and 'schema_version' not in old
    a, b = wsd.dataset_name(old['id'], 1), wsd.dataset_name(new['id'], 1)
    pd.testing.assert_frame_equal(wsd.build(a)[0].frame, wsd.build(b)[0].frame, check_exact=True)
    assert wsd.check(root, a) is None and wsd.check(root, b) is None
    assert ingest.snapshot_defaults(root, a)['mapping'] == {k: v for k, v in old['mapping'].items() if k != 'header_row'}


# ---------------- T-W1-10 ----------------
def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.mark.parametrize('files', [1, 3])
def test_backup_restore_to_another_folder_keeps_process_and_lab_tables(tmp_path, monkeypatch, files):
    """T-W1-10 WHY：搬家或從備份還原之後化驗表悄悄讀不到，或被改過的資料檔沒被發現，品質模型就建在錯的資料上（設計 :509、
    審查 B S19）。與既有 test_backup_then_restore_is_not_mistaken_for_missing_data 的差別：那條只驗登錄與使用版本，沒有驗資料
    版本內容；這條是 D2 T-O7 的單檔版本（W1 §3.6），D2 擴充它、不另寫平行的。改壞後讀取拋錯已由
    test_data_workspace.py::test_corruption_does_not_become_an_empty_catalog_or_valid_snapshot 涵蓋，不重寫。

    期望值擴充（D2，W1b §4.5；設計 T-O7，W1 §3.6 說擴充這一條、不另寫平行的）：多檔合併的資料版本，搬家或從備份還原之後，資料檔、
    化驗表與每個原檔都要讀得到、摘要相符；原檔壞了 storage 要點名，否則之後要追溯或重新合併時才發現少一份。"""
    from health_index.deploy import storage
    models, root = tmp_path / 'models', tmp_path / 'ws'
    models.mkdir()
    w = dw.DataWorkspace(root)
    frame = _frame(80, Y1={4: '98.5', 44: '-9999', 70: '97.125'})
    mapping = spec(lab={'Y1': _decl(item='純度')})
    if files == 1:
        rec = _save(w, frame, mapping)
    else:  # 匯入根目錄在 tmp_path 底下、資料工作區之外（根目錄裡的檔只是來源，不在備份裡）
        folder = tmp_path / 'import' / 'L1'
        folder.mkdir(parents=True)
        monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(tmp_path / 'import'))
        expect = []
        for name, part in (('a.csv', frame.iloc[:30]), ('b.csv', frame.iloc[30:60]), ('c.csv', frame.iloc[60:])):
            content = part.to_csv(index=False).encode('utf-8-sig')
            (folder / name).write_bytes(content)
            expect.append(dict(name=name, size=len(content), sha256=hashlib.sha256(content).hexdigest()))
        rec = w.create_folder_snapshot(str(folder), '*.csv', mapping, expect=expect)
    _, process = w.read_snapshot(rec['id'])
    lab = dw.read_lab(rec, _data(w, rec))
    ctx = storage.StorageContext(models_dir=str(models), data_dir=str(root), registry_path=str(models / 'registry.json'),
                                 incidents_path=str(models / 'incidents.json'), models_is_default=False, legacy_dirs=())
    archive = storage.backup(ctx, tmp_path / 'backups', port=_free_port())
    code, lines = storage.verify(ctx, archive)
    assert code == 0, lines
    moved = tmp_path / 'moved'  # 另一個資料夾（搬家）
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name.startswith('workspace/'):
                dest = moved / name.split('/', 1)[1]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(name))
    again = dw.DataWorkspace(moved)
    rec2, process2 = again.read_snapshot(rec['id'])
    assert rec2 == rec
    pd.testing.assert_frame_equal(process2, process, check_exact=True)
    pd.testing.assert_frame_equal(dw.read_lab(rec2, _data(again, rec2)), lab, check_exact=True)
    verify = lambda: storage._verify_dirs(models, moved, models / 'registry.json', models / 'incidents.json')  # noqa: E731
    assert '[正常] 封存檔都存在且摘要相符' in verify()
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(moved))
    wsd.clear_cache()
    name = wsd.dataset_name(rec['id'], 1)
    assert wsd.check(moved, name) is None and len(wsd.build(name)[0].frame) == len(process)
    if files == 3:  # _verify_dirs 不核對 sources 裡每個 id 都有紀錄，這裡補上；原檔壞了要點名那個原檔
        assert len(rec['sources']) == 3
        for up in rec['sources']:
            original, stored = w._get('uploads', up), again._get('uploads', up)
            assert stored == original and again._bytes(stored) == w._bytes(original)
        assert dw.read_lab(rec2, _data(again, rec2))['source_file'].tolist() == [0, 1, 2]
        second = again._get('uploads', rec['sources'][1])
        raw = moved / second['path']
        damaged = bytearray(raw.read_bytes())
        damaged[-1] ^= 0x01
        raw.write_bytes(bytes(damaged))
        lines = verify()
        assert any('摘要不符' in x and second['path'] in x for x in lines), lines
        raw.write_bytes(bytes(damaged[:-1]) + bytes([damaged[-1] ^ 0x01]))  # 改回去，下面照舊核資料檔
    target = moved / rec['data_path']
    broken = bytearray(target.read_bytes())
    broken[-1] ^= 0x01
    target.write_bytes(bytes(broken))
    lines = verify()
    assert any('摘要不符' in x and rec['data_path'] in x for x in lines), lines


# ---------------- T-W1-11 ----------------
def test_streams_and_api_specs_never_carry_lab_or_value_kind(tmp_path):
    """T-W1-11 WHY：資料流每輪都用資料來源設定的 mapping 正規化，帶著化驗值宣告會要求每個新檔都有化驗值欄、還會觸發只有匯入
    才有的確認關卡，自動監控就停掉；取值方式帶過去會改到資料流身分（stream_key 含整份 mapping），那是 D4 的事（主代理 Q2）。
    既有測試沒有覆蓋這一點。"""
    from health_index.deploy import ingest
    root = tmp_path / 'ws'
    w = dw.DataWorkspace(root)
    rec = _save(w, _frame(60, Y1={4: '98.5'}), spec(lab={'Y1': _decl(item='純度')}, descriptions={'FEED': '主進料流量'},
                                                    value_kind='time_weighted_average', time_stamp_at='start',
                                                    value_kind_confirmed=True))
    assert {'lab', 'descriptions', 'value_kind', 'time_stamp_at', 'value_kind_confirmed'} <= set(rec['mapping'])
    defaults = ingest.snapshot_defaults(root, wsd.dataset_name(rec['id'], 1))
    mapping = defaults['mapping']
    assert not {'lab', 'value_kind', 'time_stamp_at', 'value_kind_confirmed', 'header_row'} & set(mapping)
    assert mapping['descriptions'] == {'FEED': '主進料流量'}  # 點位描述只有製程參數，照樣帶
    cat = ingest.SourceCatalog(root)
    conn = {'folder': str(tmp_path / 'share'), 'pattern': 'L1*.csv', 'parse': defaults['parse'], 'settle_seconds': 0}
    saved = cat.save_spec({'kind': 'file', 'title': 'A 線匯出檔', 'connection': conn, 'mapping': mapping}, by='王小明',
                          reason='測試')
    assert saved['mapping']['descriptions'] == {'FEED': '主進料流量'}
    for lab in ({'Y1': _decl(item='純度')}, {'Y1': _decl(unit='')}):  # 寫錯的宣告也是這句，不是先報單位
        with pytest.raises(ingest.SourceError) as e:
            cat.save_spec({'kind': 'file', 'title': '帶化驗值', 'connection': conn, 'mapping': {**mapping, 'lab': lab}},
                          by='王小明', reason='測試')
        assert e.value.code == 'config' and '這一版不收化驗值' in str(e.value) and '單位' not in str(e.value)
    assert len(cat.specs()) == 1


# ---------------- T-W1-18 ----------------
_UNPICKLED = []


def _unpickled(*args):
    _UNPICKLED.append(args)


class _Evil:
    """反序列化時會呼叫 _unpickled（用來判定讀取端有沒有載入 pickle）。"""

    def __reduce__(self):
        return (_unpickled, ('loaded',))


def _npy(arr, allow_pickle=False):
    buf = io.BytesIO()
    np.lib.format.write_array(buf, arr, allow_pickle=allow_pickle)
    return buf.getvalue()


def _huge_npy(n):
    """表頭宣告 10**12 列、實際只有 n 列的 .npy（numpy 照表頭先配置記憶體：不先比對大小就會 MemoryError）。"""
    buf = io.BytesIO()
    np.lib.format.write_array_header_1_0(buf, {'descr': '<f8', 'fortran_order': False, 'shape': (10 ** 12,)})
    buf.write(np.zeros(n, dtype='<f8').tobytes())
    return buf.getvalue()


def _rezip(members, deflate=()):
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # 同名成員出現兩次時 zipfile 會警告
        with zipfile.ZipFile(buf, 'w') as zf:
            for name, data in members:
                zf.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data,
                            compress_type=zipfile.ZIP_DEFLATED if name in deflate else zipfile.ZIP_STORED)
    return buf.getvalue()


def _tamper(w, rec, blob, **changes):
    """把壞檔照實封存進 artifacts/，同步紀錄的 data_path、data_sha256（摘要對、內容壞）。"""
    path, digest = w._seal(blob, '.npz')
    con = sqlite3.connect(w.db)
    try:
        con.execute('UPDATE snapshots SET body=? WHERE id=?',
                    (dw._json({**rec, 'data_path': path, 'data_sha256': digest, **changes}), rec['id']))
        con.commit()
    finally:
        con.close()


def test_v2_reader_refuses_tampered_files_with_plain_value_errors(tmp_path):
    """T-W1-18 WHY：讀資料版本的呼叫端多半只接 ValueError，丟別種例外（BadZipFile、IndexError、KeyError、RecursionError，或照
    被改過的表頭配置記憶體而 MemoryError）整頁就壞；pickle 成員被載入等於執行任意程式；集合比對會放過重複的成員；codes 是 -1
    時 numpy 會默默取最後一個值；壓縮的成員、manifest 多出的鍵都不是 schema 2（新增成員或欄位＝schema 3）。與既有
    test_corruption_does_not_become_an_empty_catalog_or_valid_snapshot 的差別：那條只驗摘要不符；摘要對、內容壞的讀取是新行為。"""
    w = dw.DataWorkspace(tmp_path / 'ws')
    rec = _save(w, _frame(30, Y1={3: '98.5', 9: '-9999', 20: '97.25'}), spec(lab={'Y1': _decl(item='純度')}))
    blob = _data(w, rec)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        members = [(i.filename, zf.read(i)) for i in zf.infolist()]
    manifest = json.loads(np.lib.format.read_array(io.BytesIO(members[0][1])).tobytes())
    n, m = manifest['process']['rows'], manifest['lab']['rows']
    assert (n, m) == (30, 3)

    def replace(name, data):
        return [(k, data if k == name else v) for k, v in members]
    cases = {
        'extra member': members + [('extra.npy', _npy(np.zeros(3)))],
        'missing member': [x for x in members if x[0] != 'lab__value.npy'],
        'duplicate member': members + [members[-1]],
        'object array': replace('process__machine_id__values.npy', _npy(np.array([_Evil()], dtype=object), True)),
        'status 2': replace('lab__status.npy', _npy(np.full(m, 2, dtype=np.int8))),
        'status -1': replace('lab__status.npy', _npy(np.full(m, -1, dtype=np.int8))),
        'codes too large': replace('process__machine_id__codes.npy', _npy(np.full(n, 5, dtype=np.int32))),
        'codes -1': replace('process__machine_id__codes.npy', _npy(np.full(n, -1, dtype=np.int32))),
        # D1 修正回合：讀檔端另外加的幾道檢查各一個壞檔（拿掉檢查就會漏出 MemoryError、照讀壓縮成員或多出的鍵、RecursionError）
        'npy header says 10**12 rows': replace('process__x__0000.npy', _huge_npy(n)),
        'manifest has an extra key': replace('manifest.npy', _npy(np.frombuffer(dw._json({**manifest, 'extra': 1}).encode(),
                                                                                  dtype=np.uint8))),
        'manifest nested 100000 deep': replace('manifest.npy', _npy(np.frombuffer(('[' * 100000 + ']' * 100000).encode(),
                                                                                    dtype=np.uint8))),
    }
    bad = {label: _rezip(parts) for label, parts in cases.items()}
    bad['deflated member'] = _rezip(members, deflate=('lab__value.npy',))
    bad['truncated'] = blob[:len(blob) // 2]
    bad['zip magic then junk'] = b'PK\x03\x04' + b'\x00junk' * 40
    for label, data in bad.items():
        _tamper(w, rec, data)
        with pytest.raises(ValueError) as e:
            w.read_snapshot(rec['id'])
        text = str(e.value)
        assert text.startswith('資料檔內容與格式說明不符') and '請從備份還原，或用原檔重新保存' in text, (label, text)
    assert _UNPICKLED == []  # 物件陣列從來沒有被反序列化
    newer = _rezip(replace('manifest.npy', _npy(np.frombuffer(dw._json({**manifest, 'schema_version': 3}).encode(),
                                                               dtype=np.uint8))))
    for version in (2, 3):  # manifest 寫 3、紀錄寫 2；紀錄與 manifest 都寫 3
        _tamper(w, rec, newer, schema_version=version)
        with pytest.raises(ValueError) as e:
            w.read_snapshot(rec['id'])
        assert '較新版的程式存的（格式 3）' in str(e.value) and not str(e.value).startswith('資料檔內容與格式說明不符')
