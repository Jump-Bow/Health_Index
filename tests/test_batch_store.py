"""AF6（施工圖 docs/handoff/specs/W3b.md 第 2.1 版 §3.4、§4.4、§5.1）品質模型的保存模組 batch_avm.store WHY 測試（Rule 9）。

WHY 總述（設計 design_v1.md §2.8）：存下來的模型是之後審查與即時「照同一套做法算」的依據。版本號要依線別、產品別、料號別、
化驗項目各自數，兩個人同時保存不能拿到同一個版本號；存過的檔不覆蓋；被改過或前後不一致的檔不讀、也不寫出去；身分靠
model_id，不靠版本號；Windows 上剛換名的檔被別人讀時會短暫丟 PermissionError，不能因此跳過它、算出重複的版本號。

新模組在測試裡才取（``importlib``），未改的程式上每條紅在 ``ModuleNotFoundError``（W3b §3.0）。既有測試沒有覆蓋（新模組）；
v1 檔能讀回由既有 tests/test_batch_onboarding.py::test_quick_demo_result_can_be_saved_and_reopened_without_caches 測。
"""
import hashlib
import importlib
import io
import json
import struct
import threading
import time
import zipfile

import joblib
import pytest

import lab_fixtures as fx

TZ = 'Asia/Taipei'


def _st():
    return importlib.import_module('health_index.batch_avm.store')


def _rc():
    return importlib.import_module('health_index.batch_avm.recipe')


def _lb():
    return importlib.import_module('health_index.batch_avm.lab_batches')


def _m(day, hhmm='04:00'):
    h, m = hhmm.split(':')
    return int(day) * 1440 + int(h) * 60 + int(m)


_BASES: dict = {}


def _base(item='純度'):
    """一份切批與每批特徵的配方（已填 split、routine_used、統計量與採用的指標；W3b §3.3 第 5 點：存成模型的配方要有這些）。"""
    if item not in _BASES:
        rc, lb = _rc(), _lb()
        grid = fx.process_grid(days=8, start='2024-12-31')
        src = fx.source_from_grid(grid, fx.samples_at([_m(d) for d in range(1, 8)], start='2024-12-31'),
                                  value_kind='time_weighted_average', item=item,
                                  units={p: fx.UNITS[p] for p in fx.PARAMS})
        cut = rc.build_recipe(src, lb.LabRule(timezone=TZ), fx.PARAMS, ())
        res = rc.apply_recipe(src, cut)
        feat = rc.with_features(cut, ['mean'], ['P01__mean', 'P02__mean'])
        _BASES[item] = rc.with_outputs(feat, res, lb.time_split(res))
    return _BASES[item]


def _report(version, model_id, *, line='L1', product='A', part='P-1', item='純度', name='模型',
            created_at='2025-02-01T00:00:00+00:00'):
    """一份合法的 v2 報告（W3b §4.1 的形狀；配方的五段照 §3.3 第 5 點）。"""
    rc, st = _rc(), _st()
    base = _base(item)
    seen = {'id': 'a' * 32, 'at': created_at, 'by': '王小明', 'fingerprint': 'f' * 64, 'parts': {}, 'status': 'skill',
            'n_valid': 23, 'min_r2': 0.5, 'model': {}, 'last_value': {}, 'mean': {}}
    validation = {'fingerprint': 'f' * 64, 'parts': {}, 'log': {'key': ['ws-x-m1', 'L1', item], 'entry_id': 'a' * 32},
                  'first_seen': seen, 'current': seen, 'changes_after_validation': [], 'n_changes': 0,
                  'n_changes_at_validation': 0, 'n_settings': 1, 'n_validations': 1, 'coverage': {},
                  'valid_flagged': {}, 'g1_flagged': {'n': 0, 'uncalibrated': True}, 'manual_excluded': {},
                  'unused_after_modeling': {'m': 0, 'end_local': None}, 'interleaved': {}, 'skipped_nonfinite': []}
    labels = dict(line=line, product=product, part=part, item=item, name=name, version=version, model_id=model_id,
                  created_at=created_at, created_by='王小明')
    recipe = rc.recipe_to_dict(rc.with_record(
        base, selection={'selected': list(base.features['selected']), 'scores': None},
        gold={'ids': ['g1'], 'excluded': {}, 'basis': '化驗紀錄', 'by': '王小明'},
        model={'mapping_kind': 'gpr', 'cv_fold_mode': 'time_block', 'cv_folds': 5, 'alpha': 0.1, 'n_train': 20,
               'n_features': 2, 'reduced': False, 'algorithm': rc.MODEL_ALGORITHM},
        labels=labels, validation=validation))
    return dict(schema_version=2, kind='batch_model', id=model_id, model_id=model_id, title=name,
                status='historical_analysis', published=False, limitations='測試', created_at=created_at,
                version=version, label_key=st.label_key(line, product, part, item), labels=labels, recipe=recipe,
                validation=validation, metadata={}, results={})


def _payload(tag='model') -> bytes:
    buf = io.BytesIO()
    joblib.dump({'model': tag}, buf)
    return buf.getvalue()


def _save(folder, *, line='L1', product='A', part='P-1', item='純度', sleep=0.0, payload=None):
    st = _st()
    key = st.label_key(line, product, part, item)
    model_id = __import__('uuid').uuid4().hex

    def build(v):
        if sleep:
            time.sleep(sleep)
        return _report(v, model_id, line=line, product=product, part=part, item=item)
    return st.save_model(folder, key=key, model_id=model_id, payload=payload or _payload(model_id), build=build)


def _write_zip(path, members: dict):
    with zipfile.ZipFile(path, 'w') as z:
        for name, data in members.items():
            z.writestr(name, data)


def _members(path) -> dict:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_versions_count_per_normalised_label_key_and_skip_other_files(tmp_path):
    """T-W3b-6 WHY（設計 §2.8）：版本號依「線別＋產品別＋料號別＋化驗項目」各自數；全形、大小寫、空白不同的同一條線若數成兩條，
    版本號就分岔。新安裝第一次保存就是 v2，資料夾還不存在（file_lock 不會建它；審查 A 必修 2）。v1 舊檔、壞檔、不是 dict 的報告，
    以及同一個資料夾裡 AF7 的審查報告（schema 2、同一組標籤、kind 不同）都不能被算成模型的版本（審查 A 必修 7 (d)）。鎖檔在資料夾
    旁邊：storage 會數資料夾裡的每個檔（W3b §1.3 第 17 點）。"""
    st = _st()
    folder = tmp_path / 'batch_analyses'
    assert not folder.exists()
    assert st.label_key(' L1 ', 'Ａ', 'P-1', '純度') == st.label_key('l1', 'a', 'p-1', '純度')
    assert st.label_key('L1', 'A', 'P-1', '純度') != st.label_key('L1', 'A', 'P-1', '黏度')
    assert st.label_key('L 1', 'A', 'P-1', '純度') == st.label_key('L  1', 'A', 'P-1', '純度')  # 連續空白收成一個
    # 修正回合 F7（V1 S-4；W3b §4.7「不得改」）：鍵與紀錄檔名一改，存過的模型版本號就接不上、找不到原本的紀錄（新舊程式也不再
    # 互斥）。檔名是實作者照 §4.7 的算法另外算的（只用 hashlib 與 json 的腳本，不經 store），不是照抄 store 的輸出
    assert st.label_key('L1', 'A', 'P-1', '純度') == 'l1\x1fa\x1fp-1\x1f純度'
    assert st.log_path(tmp_path, ['ws-' + 'a' * 32 + '-m1', 'M1', '純度']).name == '66267bf23a35e83f02eca9147c78a3a6.json'
    first = _save(folder)
    assert folder.is_dir() and first['version'] == 1 and first['id'] == first['model_id']
    assert _save(folder, line=' l1 ', product='Ａ')['version'] == 2       # 同一組標籤（正規化後）：v2
    assert _save(folder, item='黏度')['version'] == 1                    # 化驗項目不同：另一組
    _write_zip(folder / ('1' * 32 + '.zip'), {'report.json': json.dumps({'schema_version': 1, 'id': '1' * 32})})
    (folder / ('2' * 32 + '.zip')).write_text('不是壓縮檔', encoding='utf-8')
    _write_zip(folder / ('3' * 32 + '.zip'), {'report.json': json.dumps([1, 2, 3])})
    audit = {'schema_version': 2, 'kind': 'batch_audit', 'label_key': st.label_key('L1', 'A', 'P-1', '純度'),
             'version': 9}
    _write_zip(folder / ('4' * 32 + '.zip'), {'report.json': json.dumps(audit)})
    assert _save(folder)['version'] == 3                                 # 不是 v10：審查報告不算
    assert (tmp_path / 'batch_analyses.lock').exists()
    assert {p.suffix for p in folder.iterdir()} == {'.zip'}              # 資料夾裡沒有 .lock、.tmp


def test_two_threads_saving_the_same_labels_get_different_versions(tmp_path):
    """T-W3b-7 WHY（設計 §2.8 審查 A 複驗 A2-S-lock、§4.2「保存的並發」列）：掃描最大版本與寫入不在同一個鎖裡時，兩人同時保存
    會拿到同一個版本號。取號到寫檔之間故意拉長 0.2 秒。既有測試沒有覆蓋（新模組）。"""
    st = _st()
    folder = tmp_path / 'batch_analyses'
    gate = threading.Barrier(2)
    out: list = []

    def worker():
        gate.wait()
        out.append(_save(folder, sleep=0.2))
    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(o['version'] for o in out) == [1, 2]
    for o in out:
        assert st.read_json(folder, o['id'])['version'] == o['version']
    assert not list(folder.glob('*.tmp'))


def test_tampered_or_inconsistent_model_files_are_refused_and_never_overwritten(tmp_path):
    """T-W3b-8 WHY（設計 §2.8「載入前核對 sha256」、§4.2「保存」列）：不核對摘要就載入，等於信任被改過的檔；load_analysis 對 v2 傳
    None 摘要的錯法只有從它進去才抓得到（審查 A 必修 7 (a)）。存過的檔被覆蓋，審查紀錄會指到不同的模型。前後不一致的檔不能讀、也
    不能寫出去（審查 A 必修 7 (b)、建議 5、6、17）；較新版、不認得種類的檔要說清楚，不說成「前後不一致」。v1 舊檔沒有摘要照常讀；
    Q2 (a) 之後新存的 v1 有摘要就核對。既有 test_quick_demo_result_can_be_saved_and_reopened_without_caches 只測 v1 能讀回。"""
    st = _st()
    from frontend import batch_analysis as archive
    folder = tmp_path / 'batch_analyses'
    saved = _save(folder)
    path = st.archive_path(folder, saved['id'])
    original = _members(path)
    report = json.loads(original['report.json'])
    assert archive.load_analysis(folder, saved['id']) == {'model': saved['id']}
    _write_zip(path, {'report.json': original['report.json'], 'model.joblib': _payload('別的模型')})      # (a)
    with pytest.raises(ValueError, match='摘要不符'):
        archive.load_analysis(folder, saved['id'])
    edits = [lambda r: r['labels'].__setitem__('name', '改過'),                                         # (b)
             lambda r: r.__setitem__('id', 'c' * 32),
             lambda r: r.__setitem__('title', '別的名稱'),
             lambda r: r.__setitem__('created_at', '2030-01-01T00:00:00+00:00'),
             # 修正回合 F8（V1 S-5：V21、V22）：頂層的 validation 和配方裡那份不同、label_key 和四個標籤對不上，都要擋下
             lambda r: r['validation'].__setitem__('n_validations', 7),
             lambda r: r.__setitem__('label_key', st.label_key('L2', 'A', 'P-1', '純度'))]
    for edit in edits:
        bad = json.loads(original['report.json'])
        edit(bad)
        _write_zip(path, {'report.json': json.dumps(bad, ensure_ascii=False), 'model.joblib': original['model.joblib']})
        with pytest.raises(ValueError, match='前後不一致'):
            archive.read_report(folder, saved['id'])
    # 期望值改變（AF7，施工圖 W3c §6 第 1 條）：AF7 起 batch_audit（審查報告）是認得的 kind（依 kind 分支去讀，不是不認得）；
    # 這一條守的是「別的 kind 寫不認得、不讀錯」，所以改用一個這一版沒有的 kind（batch_report）
    for change, words in ((dict(schema_version=3), r'較新版的程式存的（格式 3）'),
                          (dict(kind='batch_report'), r'不認得這種分析檔（batch_report）')):
        _write_zip(path, {'report.json': json.dumps({**report, **change}, ensure_ascii=False),
                          'model.joblib': original['model.joblib']})
        with pytest.raises(ValueError, match=words):
            archive.read_report(folder, saved['id'])
    _write_zip(path, original)
    before = path.read_bytes()                                                                         # (c)
    with pytest.raises(ValueError, match='不覆蓋'):
        st.write_archive(path, report, b'x', overwrite=False)
    assert path.read_bytes() == before
    old_id = 'd' * 32                                                                                  # (d)
    v1 = {'schema_version': 1, 'id': old_id, 'title': '舊檔', 'created_at': '2025-01-01T00:00:00+00:00'}
    _write_zip(folder / f'{old_id}.zip', {'report.json': json.dumps(v1), 'model.joblib': _payload('舊模型')})
    assert archive.load_analysis(folder, old_id) == {'model': '舊模型'}
    signed = {**v1, 'model_sha256': hashlib.sha256(b'other').hexdigest()}
    _write_zip(folder / f'{old_id}.zip', {'report.json': json.dumps(signed), 'model.joblib': _payload('舊模型')})
    with pytest.raises(ValueError, match='摘要不符'):
        archive.load_analysis(folder, old_id)
    names = sorted(p.name for p in folder.iterdir())                                                   # (e)
    model_id = __import__('uuid').uuid4().hex

    def inconsistent(v):
        r = _report(v, model_id)
        r['labels'] = {**r['labels'], 'name': '和配方不同'}
        return r
    with pytest.raises(ValueError):
        st.save_model(folder, key=st.label_key('L1', 'A', 'P-1', '純度'), model_id=model_id, payload=_payload(),
                      build=inconsistent)
    assert sorted(p.name for p in folder.iterdir()) == names


def test_model_id_not_version_identifies_a_model(tmp_path):
    """T-W3b-9 WHY（設計 §2.8「身分」、§4.2「審查報告以 model_id 引用」）：審查報告與即時綁定以 model_id 引用；版本號可能重複
    （手動刪檔、從較舊的備份還原），拿版本號當身分會指錯模型。既有測試沒有覆蓋（新模組）。"""
    st = _st()
    folder = tmp_path / 'batch_analyses'
    v1, v2 = _save(folder), _save(folder)
    assert (v1['version'], v2['version']) == (1, 2)
    st.archive_path(folder, v2['id']).unlink()
    again = _save(folder)
    assert again['version'] == 2
    assert len({v1['model_id'], v2['model_id'], again['model_id']}) == 3
    assert st.read_json(folder, v1['id'])['model_id'] == v1['model_id']
    assert st.read_json(folder, again['id'])['model_id'] == again['model_id']


def test_versions_do_not_skip_a_file_that_is_briefly_unreadable(tmp_path, monkeypatch):
    """T-W3b-16 WHY（devlog 2026-10-31 `_seal`；審查 A 必修 3、第 2.1 版複核）：Windows 上剛換名的檔被別人讀時會短暫丟
    PermissionError；跳過這種檔會算出重複的版本號，正是鎖要防的事；存完馬上回歷史分析時清單也會讀不到剛存的檔。只重試
    PermissionError：其他 OSError 多等也沒用，直接丟出、也不跳過。掃描到讀取之間檔被刪掉（FileNotFoundError）不是「暫時的」，
    跳過。既有測試沒有覆蓋（新模組）。"""
    st = _st()
    folder = tmp_path / 'batch_analyses'
    saved = _save(folder)
    target = st.archive_path(folder, saved['id'])
    real = st._open
    sleeps: list = []
    monkeypatch.setattr(st.time, 'sleep', sleeps.append)

    def flaky(times, error):
        state = {'n': 0}

        def opener(path, *a, **k):
            if str(path) == str(target) and state['n'] < times:
                state['n'] += 1
                raise error
            return real(path, *a, **k)
        return opener
    monkeypatch.setattr(st, '_open', flaky(1, PermissionError(13, '別人正在讀', str(target))))
    assert st.next_version(folder, st.label_key('L1', 'A', 'P-1', '純度')) == 2      # 沒有跳過那個檔
    assert sleeps and sleeps[0] == pytest.approx(0.02)
    monkeypatch.setattr(st, '_open', flaky(1, PermissionError(13, '別人正在讀', str(target))))
    assert st.read_json(folder, saved['id'])['version'] == 1                           # 讀報告也重試
    monkeypatch.setattr(st, '_open', flaky(99, PermissionError(13, '一直讀不到', str(target))))
    with pytest.raises(PermissionError):
        st.next_version(folder, st.label_key('L1', 'A', 'P-1', '純度'))               # 不回 1
    sleeps.clear()
    monkeypatch.setattr(st, '_open', flaky(99, OSError(5, '其他錯誤', str(target))))
    with pytest.raises(OSError) as e:
        st.next_version(folder, st.label_key('L1', 'A', 'P-1', '純度'))
    assert not isinstance(e.value, PermissionError) and sleeps == []                   # 第一次就丟、不等
    monkeypatch.setattr(st, '_open', flaky(99, FileNotFoundError(2, '被刪掉了', str(target))))
    assert st.next_version(folder, st.label_key('L1', 'A', 'P-1', '純度')) == 1      # 檔真的不在：跳過


def _deflated(path, members: dict):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)


def _entry_offsets(path, member: str) -> tuple:
    """(本地檔頭的位置, 壓縮資料開始的位置, 中央目錄裡這一筆的位置)。"""
    raw = path.read_bytes()
    with zipfile.ZipFile(path) as z:
        info = z.getinfo(member)
    name_len, extra_len = struct.unpack_from('<HH', raw, info.header_offset + 26)
    at = raw.find(b'PK\x01\x02')
    while at >= 0:
        n, = struct.unpack_from('<H', raw, at + 28)
        if raw[at + 46:at + 46 + n].decode('utf-8') == member:
            return info.header_offset, info.header_offset + 30 + name_len + extra_len, at
        at = raw.find(b'PK\x01\x02', at + 4)
    raise AssertionError(f'找不到 {member} 的中央目錄')


def _flip_data(path, member='report.json'):
    """把壓縮資料改壞（zipfile 讀時丟 zlib.error，不是 BadZipFile）。"""
    _local, start, _central = _entry_offsets(path, member)
    b = bytearray(path.read_bytes())
    for k in range(start + 5, start + 40):
        b[k] ^= 0xA5
    path.write_bytes(bytes(b))


def _set_encrypted(path, member='report.json'):
    """設加密旗標（zipfile 讀時丟 RuntimeError）。"""
    local, _start, central = _entry_offsets(path, member)
    b = bytearray(path.read_bytes())
    struct.pack_into('<H', b, local + 6, 0x1)
    struct.pack_into('<H', b, central + 8, 0x1)
    path.write_bytes(bytes(b))


def _set_unknown_method(path, member='report.json'):
    """壓縮法代碼改成不認得的 99（zipfile 讀時丟 NotImplementedError）。"""
    local, _start, central = _entry_offsets(path, member)
    b = bytearray(path.read_bytes())
    struct.pack_into('<H', b, local + 8, 99)
    struct.pack_into('<H', b, central + 10, 99)
    path.write_bytes(bytes(b))


def _set_bzip2_method(path, member='report.json'):
    """修正回合 2 R2-1：壓縮法欄位改成 12（bzip2），內容其實是 deflate 資料（bz2 丟 OSError: Invalid data stream，errno 是 None）。"""
    local, _start, central = _entry_offsets(path, member)
    b = bytearray(path.read_bytes())
    struct.pack_into('<H', b, local + 8, 12)
    struct.pack_into('<H', b, central + 10, 12)
    path.write_bytes(bytes(b))


def _wipe_central(path, member='report.json'):
    """修正回合 2 R2-1：中央目錄第一筆的第 +4～+39 位元組蓋成 0xFF（快閃記憶體抹除後的樣子）。UTF-8 旗標因此變成 1、檔名長度變成
    65535，zipfile.ZipFile 一開檔就把中央目錄裡後面那一筆的二進位欄位也當成檔名、用 UTF-8 解，丟 UnicodeDecodeError（所以檔裡要有
    第二個成員；只有一個成員時，剩下的位元組剛好解得開，開檔會改丟 NotImplementedError，同樣是開檔時的錯）。"""
    _local, _start, central = _entry_offsets(path, member)
    b = bytearray(path.read_bytes())
    b[central + 4:central + 40] = b'\xff' * 36
    path.write_bytes(bytes(b))


def test_a_damaged_archive_of_another_model_does_not_block_saving(tmp_path):
    """修正回合 F1（V1 必修 M-1；W3b §3.4 next_version「跳過壞 zip」）WHY：備份手動解壓不完整、磁碟錯誤、外部程式改檔時，資料夾
    裡一個壞掉的壓縮檔（別條線、別人的也算）不能讓之後每一次、每一條線的保存都失敗，畫面也不能只有一句英文、沒有檔名。壓縮資料
    壞掉時 zipfile 丟 zlib.error、設了加密旗標丟 RuntimeError、壓縮法代碼不認得丟 NotImplementedError，都不是 BadZipFile，原本
    next_version 不跳過。V1 寫的 test_zz_v1_f2.py（前兩種）併進來，另加第三種、讀報告、讀模型檔與歷史分析清單的斷言。既有的
    T-W3b-6 只放了「不是壓縮檔」的檔（BadZipFile），抓不到。修正回合 2 R2-1（V1 M-1′）另加兩種：壓縮法改成 bzip2（OSError、
    errno 是 None）、中央目錄被 0xFF 蓋掉（開檔就丟 UnicodeDecodeError，原本在 _read_member 的 try 外面）。"""
    st = _st()
    from frontend import batch_analysis as archive
    folder = tmp_path / 'batch_analyses'
    assert _save(folder)['version'] == 1
    body = json.dumps({'pad': 'x' * 4000, 'n': list(range(500))}).encode()
    # 修正回合 2 R2-1（V1 必修 M-1′）：另加兩種——壓縮法改成 bzip2（OSError、errno 是 None）、中央目錄被 0xFF 蓋掉（開檔就丟
    # UnicodeDecodeError，原本在 _read_member 的 try 外面）
    bad = {'e' * 32: _flip_data, 'f' * 32: _set_encrypted, 'd' * 32: _set_unknown_method, 'b' * 32: _set_bzip2_method,
           'a' * 32: _wipe_central}
    for name, damage in bad.items():
        two = {'model.joblib': _payload(list(range(3000)))} if damage is _wipe_central else {}
        _deflated(folder / f'{name}.zip', {'report.json': body, **two})
        damage(folder / f'{name}.zip')
    assert st.next_version(folder, st.label_key('L1', 'A', 'P-1', '純度')) == 2
    assert _save(folder)['version'] == 2
    for name in bad:
        with pytest.raises(zipfile.BadZipFile, match=f'壓縮檔損壞（{name}.zip）'):
            archive.read_report(folder, name)
    errors: list = []
    reports = archive.list_reports(folder, errors=errors)            # 歷史分析清單：其他檔照列、壞檔寫檔名
    assert sorted(r['version'] for r in reports) == [1, 2]
    assert sorted(e.split('：', 1)[0] for e in errors) == sorted(f'{name}.zip' for name in bad), errors
    other = tmp_path / 'other'                                        # 模型檔那個成員壞掉：載入時同一種錯
    other.mkdir()
    _deflated(other / ('c' * 32 + '.zip'), {'report.json': b'{}', 'model.joblib': _payload(list(range(3000)))})
    _flip_data(other / ('c' * 32 + '.zip'), 'model.joblib')
    with pytest.raises(zipfile.BadZipFile, match='壓縮檔損壞'):
        st.load_trusted(other, 'c' * 32, None)
