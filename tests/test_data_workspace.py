"""WHY: a new file is new evidence, never an implicit new baseline or live incident."""
import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256

import numpy as np
import pandas as pd
import pytest

from health_index.deploy.data_workspace import DataWorkspace, normalize_frame, score_snapshot, read_model_catalog
from health_index.deploy.bundle import build_bundle, save
from health_index.deploy.runner import RunnerState, poll_once
from health_index.deploy.sources import FrameSource
from health_index.health import HealthIndex


def frame(n=12):
    return pd.DataFrame({'time': pd.date_range('2026-01-01', periods=n, freq='min').astype(str),
                         'pressure': np.arange(n, dtype=float), 'temp': np.arange(n, dtype=float) / 3,
                         'product': ['A'] * n, 'machine': ['M1'] * n})


def mapping(**changes):
    return dict(timestamp='time', features=['pressure', 'temp'], timezone='Asia/Taipei',
                machine_column='machine', product_column='product', machine='M1', product='A',
                mode_column=None, campaign_column=None, mode='steady', y_column=None,
                units={'pressure': 'bar', 'temp': 'C'}, sample_seconds=60, **changes)


def snapshot(store, f=None, spec=None):
    u = store.upload('data.csv', (frame() if f is None else f).to_csv(index=False).encode())
    return store.create_snapshot(u['id'], spec or mapping(), title='January')


def test_reimport_identity_is_content_and_interpretation_not_filename(tmp_path):
    w = DataWorkspace(tmp_path)
    first = snapshot(w)
    raw = frame().to_csv(index=False).encode()
    renamed = w.upload('different.csv', raw)
    same = w.create_snapshot(renamed['id'], mapping(), title='renamed')
    assert same['id'] == first['id']
    changed = frame(); changed.loc[11, 'pressure'] = 99
    assert snapshot(w, changed)['id'] != first['id']
    spec = mapping(); spec['units']['pressure'] = 'kPa'
    assert snapshot(w, spec=spec)['id'] != first['id']
    reopened = DataWorkspace(tmp_path)
    meta, data = reopened.read_snapshot(first['id'])
    assert data['pressure'].tolist() == list(range(12))
    assert meta['mapping']['units']['pressure'] == 'bar'


def test_concurrent_import_has_one_visible_snapshot(tmp_path):
    w = DataWorkspace(tmp_path)
    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(lambda _: snapshot(w)['id'], range(2)))
    assert ids[0] == ids[1]
    assert len(w.snapshots()) == 1


def _pretend_not_yet_sealed(monkeypatch, path):
    """讓 _seal 檢查「存在嗎」的那一刻看不到 path（模擬另一個寫入者剛好在這一刻之後才封存好）。"""
    real_exists = type(path).exists
    monkeypatch.setattr(type(path), 'exists', lambda self, **kw: False if self == path else real_exists(self, **kw))


def _spy_rename(monkeypatch):
    calls = []
    real_rename = os.rename

    def spying(src, dst):
        calls.append((str(src), str(dst)))
        return real_rename(src, dst)

    monkeypatch.setattr(os, 'rename', spying)
    return calls


def test_seal_does_not_overwrite_an_artifact_another_writer_just_sealed(tmp_path, monkeypatch):
    """WHY：兩個執行緒（或程序）同時保存同一份內容時，後到的寫入者不得去覆寫先到者剛封存、可能正被讀的檔。
    Windows 上覆寫一個正被開著的檔會丟 PermissionError，那次匯入就失敗——上面那條並發測試在 Windows 偶發失敗就是這個原因
    （同一情境 300 次約 12～39 次，視機器忙碌程度；2026-10-31 量到）。這裡把競態固定下來：檔已經封存、而且正被開著讀，
    這一個寫入者在檢查「存在嗎」的那一刻還沒看到它。同一個摘要就是同一份內容，不必覆寫：核對摘要後沿用原檔。
    監看 os.rename：要真的走到「換檔名」那一步（不能靠別的寫法剛好躲過）。舊寫法（os.replace）在 Windows 上會紅；
    POSIX 的 rename 可以換掉開著的檔，在那裡本來就不會紅。"""
    w = DataWorkspace(tmp_path)
    content = b'time,pressure\n2026-01-01 00:00,1\n'
    rel, digest = w._seal(content, '.csv')
    path = tmp_path / rel
    _pretend_not_yet_sealed(monkeypatch, path)
    renames = _spy_rename(monkeypatch)
    with path.open('rb'):  # 另一邊正在讀
        assert w._seal(content, '.csv') == (rel, digest)
    assert len(renames) == 1 and renames[0][1] == str(path)
    assert path.read_bytes() == content
    assert not list((tmp_path / 'artifacts').glob('*.tmp'))  # 暫存檔不能留下


@pytest.mark.skipif(os.name != 'nt', reason='POSIX 的 rename 會直接換掉同名檔，走不到「別人先封存了」那條路')
def test_seal_refuses_to_reuse_a_corrupted_artifact_another_writer_left(tmp_path, monkeypatch):
    """WHY：「別人剛封存了同一個檔名」那條路，和「檔案已存在」那條路一樣要核對摘要：檔名相同但內容被改壞時，
    不能默默沿用壞檔（之後建的資料版本會讀到錯的資料），也不能覆寫它（原檔是證據），要大聲說摘要不符。"""
    w = DataWorkspace(tmp_path)
    content = b'time,pressure\n2026-01-01 00:00,1\n'
    rel, digest = w._seal(content, '.csv')
    path = tmp_path / rel
    path.write_bytes(b'tampered')
    _pretend_not_yet_sealed(monkeypatch, path)
    renames = _spy_rename(monkeypatch)
    with pytest.raises(ValueError, match='已保存檔案摘要不符'):
        w._seal(content, '.csv')
    assert len(renames) == 1
    assert path.read_bytes() == b'tampered'
    assert not list((tmp_path / 'artifacts').glob('*.tmp'))


@pytest.mark.parametrize('branch', [
    'already_sealed',
    pytest.param('sealed_by_other', marks=pytest.mark.skipif(
        os.name != 'nt', reason='POSIX 的 rename 會直接換掉同名檔，走不到「別人先封存了」那條路')),
])
def test_seal_waits_out_a_brief_read_lock_on_a_just_sealed_file(tmp_path, monkeypatch, branch):
    """WHY：別的執行緒剛把同一份內容封存到這個檔名、或防毒軟體正在掃新檔時，Windows 會短暫拒絕讀它（PermissionError），
    _seal 核對已存在的檔就會失敗——修掉覆寫之後，並發匯入 300 次仍有數次（視機器忙碌程度）是這一種，兩條路都量到過
（哪一條多，隨量測情境不同：不重讀時多在「別人先封存了」，有重讀時記到的重試多在「檔已經在了」）
    （2026-10-31 量到）。兩條路都要先等一下再讀（0.02、0.04…秒，最多約 0.6 秒），不能讓那次匯入失敗；
    一直鎖住才照原樣丟出 PermissionError（呼叫端原本怎麼處理儲存錯誤就照舊，見 test_workspace_recovery）。"""
    w = DataWorkspace(tmp_path)
    content = b'time,pressure\n2026-01-01 00:00,1\n'
    rel, digest = w._seal(content, '.csv')
    path = tmp_path / rel
    if branch == 'sealed_by_other':
        _pretend_not_yet_sealed(monkeypatch, path)
    renames = _spy_rename(monkeypatch)
    real_read = type(path).read_bytes
    locked = {'left': 2}

    def flaky(self):
        if self == path and locked['left'] > 0:
            locked['left'] -= 1
            raise PermissionError(13, 'Permission denied')
        return real_read(self)

    sleeps = []
    monkeypatch.setattr(type(path), 'read_bytes', flaky)
    monkeypatch.setattr('time.sleep', sleeps.append)  # 不真的等，只記下要等多久
    assert w._seal(content, '.csv') == (rel, digest)
    assert locked['left'] == 0 and sleeps == [0.02, 0.04]  # 真的等過、重試過兩次
    assert len(renames) == (1 if branch == 'sealed_by_other' else 0)  # 真的走到了要測的那條路
    locked['left'] = 10 ** 6  # 一直鎖住
    sleeps.clear()
    with pytest.raises(PermissionError):
        w._seal(content, '.csv')
    assert 0.5 <= sum(sleeps) <= 0.7  # 有上限，不會無限等
    assert not list((tmp_path / 'artifacts').glob('*.tmp'))


def test_snapshot_preserves_small_signals_and_full_float_precision(tmp_path):
    # A tiny valid sensor signal must not become zero before the frozen detector sees it.
    f = frame(4)
    f['pressure'] = [1.234567890123456, 2.3e-12, -1.234567890123456e-19, 4.12e11]
    w = DataWorkspace(tmp_path); rec = snapshot(w, f)
    _, restored = w.read_snapshot(rec['id'])
    np.testing.assert_array_equal(restored.pressure.to_numpy(), f.pressure.to_numpy())


@pytest.mark.parametrize('suffix', ['csv', 'xlsx'])
def test_identity_codes_preserve_leading_zero_and_literal_na(tmp_path, suffix):
    f = frame(4); f['machine'] = ['001', '001', '1', '1']; f['product'] = ['NA'] * 4
    if suffix == 'csv':
        raw = f.to_csv(index=False).encode()
    else:
        buf = io.BytesIO(); f.to_excel(buf, index=False, sheet_name='Data', engine='openpyxl'); raw = buf.getvalue()
    w = DataWorkspace(tmp_path); upload = w.upload('data.' + suffix, raw)
    rec = w.create_snapshot(upload['id'], mapping(), sheet='Data' if suffix == 'xlsx' else None)
    _, restored = w.read_snapshot(rec['id'])
    assert restored.machine_id.tolist() == ['001', '001', '1', '1']
    assert restored.grade_label.tolist() == ['NA'] * 4


@pytest.mark.parametrize('times', [['00:00', '00:01'], ['01/02/2026 00:00', '01/02/2026 00:01']])
def test_missing_date_or_ambiguous_date_is_not_invented(times):
    f = frame(2); f['time'] = times
    with pytest.raises(ValueError, match='時間|日期'):
        normalize_frame(f, mapping())


def test_blank_csv_record_is_not_silently_removed_or_renumbered(tmp_path):
    f = frame(2).to_csv(index=False).splitlines()
    raw = '\n'.join([f[0], f[1], '', f[2]]).encode()
    w = DataWorkspace(tmp_path); uploaded = w.upload('data.csv', raw)
    with pytest.raises(ValueError, match='時間|空白'):
        w.create_snapshot(uploaded['id'], mapping())


@pytest.mark.parametrize('kind', ['missing', 'duplicate', 'reverse', 'mixed_clock'])
def test_time_is_real_unique_ordered_within_machine(kind):
    f = frame()
    if kind == 'missing': f.loc[2, 'time'] = None
    if kind == 'duplicate': f.loc[2, 'time'] = f.loc[1, 'time']
    if kind == 'reverse': f = f.iloc[::-1]
    if kind == 'mixed_clock': f.loc[0, 'time'] += '+08:00'
    with pytest.raises(ValueError, match='時間|time|timestamp'):
        normalize_frame(f, mapping())


def test_two_machines_can_share_timestamps_without_mixing():
    a, b = frame(4), frame(4)
    b['machine'] = 'M2'
    normalized, summary = normalize_frame(pd.concat([a, b], ignore_index=True), mapping())
    assert summary['machines'] == ['M1', 'M2']
    assert normalized['source_row'].tolist() == list(range(2, 10))


def test_roles_and_unknown_units_cannot_become_x():
    f = frame()
    spec = mapping(); spec['features'] = ['pressure', 'product']
    with pytest.raises(ValueError, match='角色|欄'):
        normalize_frame(f, spec)
    spec = mapping(); spec['units']['pressure'] = ''
    with pytest.raises(ValueError, match='單位'):
        normalize_frame(f, spec)


@pytest.mark.parametrize('column', ['run_id', 'is_golden_a', 'y_delay'])
def test_interface_identity_and_baseline_fields_never_become_sensor_x(column):
    f = frame(); f[column] = 1
    spec = mapping(); spec['features'].append(column); spec['units'][column] = 'unitless'
    with pytest.raises(ValueError, match='保留角色'):
        normalize_frame(f, spec)


def fake_bundle():
    from types import SimpleNamespace
    def score(x, **kw):
        return dict(alarm=True, health_index=.2, subscores={}, hard_gates={}, pvalues=None)
    return SimpleNamespace(config=SimpleNamespace(drift_window=4, drift_persistence_k=2), window=4,
                           compute_fwer=False, x_columns=('p', 't'), product='A', created_at='v1',
                           health=SimpleNamespace(score=score))


def declaration():
    return dict(machine='M1', product='A', feature_map={'p': 'pressure', 't': 'temp'},
                model_units={'p': 'bar', 't': 'C'},
                sample_seconds=60, anchor='2026-01-01T00:00:00+08:00',
                confirmed=True, actor='engineer', note='Checked tag definitions, units and sampling against training.')


def test_product_switch_cannot_be_filtered_out_to_make_a_window():
    f = frame(7); f['product'] = ['A'] * 3 + ['B'] + ['A'] * 3
    normalized, _ = normalize_frame(f, mapping())
    result = score_snapshot(fake_bundle(), normalized, mapping(), declaration(), stop_gap_minutes=30)
    assert result['points'] == []
    assert result['status'] == 'unavailable'
    assert result['excluded_rows'] == 7


@pytest.mark.parametrize('boundary', ['product', 'gap', 'campaign', 'mode'])
def test_persistence_never_bridges_a_production_boundary(boundary):
    f = frame(12); spec = mapping()
    if boundary == 'product': f.loc[4:7, 'product'] = 'B'
    if boundary == 'gap': f.loc[4:, 'time'] = pd.date_range('2026-01-01 01:00', periods=8, freq='min').astype(str)
    if boundary == 'campaign':
        f['campaign'] = ['one'] * 4 + ['two'] * 8; spec['campaign_column'] = 'campaign'
    if boundary == 'mode':
        f['state'] = ['steady'] * 4 + ['maintenance'] * 4 + ['steady'] * 4; spec['mode_column'] = 'state'
    normalized, _ = normalize_frame(f, spec)
    result = score_snapshot(fake_bundle(), normalized, spec, declaration(), stop_gap_minutes=30)
    assert result['points'][1]['consecutive'] == 1
    assert not result['points'][1]['persisted_alarm']


def test_missing_values_are_unknown_and_do_not_refit_or_fill():
    f = frame(); f.loc[4, 'pressure'] = np.nan
    data, summary = normalize_frame(f, mapping())
    assert summary['invalid_x']['pressure'] == 1
    result = score_snapshot(fake_bundle(), data, mapping(), declaration(), stop_gap_minutes=30)
    assert result['points'][1]['raw_alarm'] is None
    assert result['points'][2]['consecutive'] == 1
    assert result['capabilities']['quality_y'] == 'not_evaluated'
    assert 'recall' not in result and 'fpr' not in result


def test_fixed_anchor_makes_partial_file_report_partial_windows():
    f = frame(9).iloc[1:].reset_index(drop=True)
    data, _ = normalize_frame(f, mapping())
    result = score_snapshot(fake_bundle(), data, mapping(), declaration(), stop_gap_minutes=30)
    assert len(result['points']) == 1
    assert result['points'][0]['timestamp'] == '2025-12-31T16:04:00+00:00'
    assert result['excluded_rows'] == 4


def test_operator_contract_confirmation_is_required_for_legacy_model():
    data, _ = normalize_frame(frame(), mapping())
    review = declaration(); review['confirmed'] = False
    with pytest.raises(ValueError, match='核對'):
        score_snapshot(fake_bundle(), data, mapping(), review, stop_gap_minutes=30)
    review = declaration(); review['sample_seconds'] = 300
    with pytest.raises(ValueError, match='取樣'):
        score_snapshot(fake_bundle(), data, mapping(), review, stop_gap_minutes=30)
    review = declaration(); review['model_units']['p'] = 'kPa'
    with pytest.raises(ValueError, match='單位'):
        score_snapshot(fake_bundle(), data, mapping(), review, stop_gap_minutes=30)


def test_corruption_does_not_become_an_empty_catalog_or_valid_snapshot(tmp_path):
    registry = tmp_path / 'registry.json'; registry.write_text('{bad', encoding='utf-8')
    with pytest.raises(ValueError, match='名冊|registry'):
        read_model_catalog(registry, tmp_path)
    w = DataWorkspace(tmp_path / 'workspace'); rec = snapshot(w)
    (w.root / rec['data_path']).write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='摘要|完整性'):
        w.read_snapshot(rec['id'])


def test_xlsx_sheet_is_explicit_and_uncached_formula_is_not_zero(tmp_path):
    pytest.importorskip('openpyxl')
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = 'Process'
    ws.append(['time', 'pressure']); ws.append(['2026-01-01', '=1+2'])
    stream = io.BytesIO(); wb.save(stream)
    w = DataWorkspace(tmp_path); rec = w.upload('data.xlsx', stream.getvalue())
    with pytest.raises(ValueError, match='工作表'):
        w.read_upload(rec['id'])
    with pytest.raises(ValueError, match='公式'):
        w.read_upload(rec['id'], sheet='Process')


def test_real_model_evaluates_new_data_without_mutating_any_live_artifact(tmp_path, monkeypatch):
    rng = np.random.default_rng(31)
    x = rng.normal(size=(150, 3)); x[:, 2] = x[:, 0] + rng.normal(0, .08, 150)
    hi = HealthIndex().fit(x)
    bundle = build_bundle('A', hi, ['p', 't', 'r'], golden=x, created_at='v1', window=20, compute_fwer=False)
    save(bundle, str(tmp_path / 'model.joblib'))
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='P', deleted=False)],
        models=[dict(id='v1', process_id='P', version=1, path='model.joblib', deleted=False)])), encoding='utf-8')
    incidents = tmp_path / 'incidents.json'; incidents.write_text('[]', encoding='utf-8')
    before = {p: sha256(p.read_bytes()).hexdigest() for p in (registry, incidents, tmp_path / 'model.joblib')}
    f = frame(80); values = x[:80].copy(); values[40:, 2] = -values[40:, 0]
    f['pressure'], f['temp'], f['third'] = values.T
    spec = mapping(); spec['features'].append('third'); spec['units']['third'] = 'unitless'
    w = DataWorkspace(tmp_path / 'workspace'); rec = snapshot(w, f, spec)
    review = declaration(); review['feature_map']['r'] = 'third'; review['model_units']['r'] = 'unitless'
    monkeypatch.setattr(HealthIndex, 'fit', lambda *a, **k: (_ for _ in ()).throw(AssertionError('unexpected fit')))
    report = w.evaluate(rec['id'], registry, tmp_path, 'v1', review, request_id='request-1')
    direct, _ = poll_once(bundle, FrameSource(pd.DataFrame(values, columns=bundle.x_columns), bundle.x_columns), RunnerState())
    assert [p['health_index'] for p in report['result']['points']] == pytest.approx([p.health_index for p in direct])
    assert np.mean([p['health_index'] for p in report['result']['points'][:2]]) > np.mean([p['health_index'] for p in report['result']['points'][2:]])
    assert before == {p: sha256(p.read_bytes()).hexdigest() for p in before}
    assert w.evaluate(rec['id'], registry, tmp_path, 'v1', review, request_id='request-1')['id'] == report['id']
    assert DataWorkspace(w.root).report(report['id']) == report
    assert len(w.reports()) == 1
    assert w.jobs()[0]['status'] == 'complete'
    assert report['model']['sha256'] == before[tmp_path / 'model.joblib']


# ---------- 2026-10 P0-8：資料管理改用與時間線／排程相同的停機規則（使用者裁決 3）----------

def test_unified_stop_rule_short_dropout_no_longer_splits():
    """WHY（規則改變的預期結果，不是回歸）：以前少一筆就切段，切段處不足一窗的資料不評、計數歸零；
    現場偶爾掉筆就會把偏移切碎而無聲漏報。統一規則後：短於停機門檻（預設 30 分鐘）的掉筆不切段，
    只計數揭露；評分當下的停機門檻記在 settings 裡（可追溯）。"""
    f = frame(13).drop(index=5).reset_index(drop=True)  # 00:05 那一筆掉了
    data, _ = normalize_frame(f, mapping())
    result = score_snapshot(fake_bundle(), data, mapping(), declaration(), stop_gap_minutes=30)
    assert len(result['segments']) == 1 and result['segments'][0]['short_gaps'] == 1
    assert result['short_gaps'] == 1 and result['stop_gaps'] == 0
    assert [p['consecutive'] for p in result['points']] == [1, 2, 3]
    assert result['settings']['stop_gap_minutes'] == 30 and result['settings']['segment_rule'] == 'stop_gap_v1'


def test_stop_gap_threshold_comes_from_the_shared_setting():
    """WHY：同一個 45 分鐘缺口，停機門檻 30 分鐘時要切段歸零，60 分鐘時不切；資料管理與時間線吃同一個設定值。"""
    f = frame(12)
    f.loc[4:, 'time'] = pd.date_range('2026-01-01 00:48', periods=8, freq='min').astype(str)  # 00:03 → 00:48
    data, _ = normalize_frame(f, mapping())
    split = score_snapshot(fake_bundle(), data, mapping(), declaration(), stop_gap_minutes=30)
    joined = score_snapshot(fake_bundle(), data, mapping(), declaration(), stop_gap_minutes=60)
    assert split['stop_gaps'] == 1 and split['points'][1]['consecutive'] == 1
    assert joined['stop_gaps'] == 0 and joined['short_gaps'] == 1 and joined['points'][1]['consecutive'] == 2
    assert joined['settings']['stop_gap_minutes'] == 60


def test_workspace_evaluation_reads_policy_from_data_dir(tmp_path):
    """WHY：資料管理的檢查要用「判斷規則設定」頁存的停機門檻（DATA_DIR/policy.json），不是程式內寫死的值。"""
    from health_index.deploy import policy
    x = np.random.default_rng(3).normal(size=(60, 2))
    bundle = build_bundle('A', HealthIndex().fit(x), ['p', 't'], golden=x, created_at='v1', window=4, compute_fwer=False)
    save(bundle, str(tmp_path / 'model.joblib'))
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='P', deleted=False)],
        models=[dict(id='v1', process_id='P', version=1, path='model.joblib', deleted=False)])), encoding='utf-8')
    w = DataWorkspace(tmp_path / 'workspace'); rec = snapshot(w)
    policy.update(w.root, 'stop_gap_minutes', 90, by='engineer', reason='現場清洗 80 分鐘')
    report = w.evaluate(rec['id'], registry, tmp_path, 'v1', declaration())
    assert report['result']['settings']['stop_gap_minutes'] == 90


def test_hourly_data_with_default_stop_gap_fails_loud_with_the_real_reason():
    """WHY（驗證者 8142 回報）：每小時一筆、宣告取樣間隔 3600 秒的現場 CSV，在預設 30 分鐘停機門檻下每一筆都會被
    判成停機（使用者裁決 1 的規則不改），整份資料一窗都評不了。以前會產生一份「停機 23 處、0 個有效視窗」的報告，
    把原因說成停機；這是錯的原因（Rule 12）。改成直接拒絕並講明「門檻不大於取樣間隔，請調高」；調高後可正常評分。"""
    f = frame(24); f['time'] = pd.date_range('2026-01-01', periods=24, freq='h').astype(str)
    spec = {**mapping(), 'sample_seconds': 3600}; d = {**declaration(), 'sample_seconds': 3600}
    data, _ = normalize_frame(f, spec)
    with pytest.raises(ValueError, match=r'停機門檻（30 分鐘）不大於這份資料的取樣間隔（60 分鐘）'):
        score_snapshot(fake_bundle(), data, spec, d, stop_gap_minutes=30)
    ok = score_snapshot(fake_bundle(), data, spec, d, stop_gap_minutes=90)
    assert ok['valid_windows'] == 6 and ok['stop_gaps'] == 0


def test_pending_version_cannot_be_reference_model(tmp_path):
    """T6-8 WHY（使用者裁決 D2）：待啟用版本還沒通過啟用關卡；若資料管理能把它選成「原模型」做檢查、建候選、
    再套用上首頁，就繞過了 D2。evaluate 要拒絕、下拉選單要列成不能選的項目；切換前快照（_capture_legacy）
    遇到「沒有現役、只有待啟用版本」時，錯誤訊息要說真正原因（請先啟用），不能只說「原版本模型不可用」。"""
    from frontend.data_workspace import model_options
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.replay_workspace import ReplayWorkspace
    reg = tmp_path / 'registry.json'
    s = AssetStore(str(reg))
    p = s.create_process(display_name='Line A', dataset='synthetic', at='2026-10-07T10:00:00+08:00')
    m = s.record_build(p['id'], path='A__v1.joblib', dataset='synthetic', golden_range=[0, 1], fingerprint_hi=.9,
                       activate=False)
    catalog = read_model_catalog(reg, tmp_path)
    assert catalog[0]['is_pending'] is True and catalog[0]['is_current'] is False
    opts = model_options(catalog)
    assert opts[0]['disabled'] is True and '待啟用' in opts[0]['label']
    w = DataWorkspace(tmp_path / 'workspace'); rec = snapshot(w)
    with pytest.raises(ValueError, match='尚未啟用.*請先在監控設定啟用'):
        w.evaluate(rec['id'], reg, tmp_path, m['id'], declaration())
    assert w.jobs() == []  # 擋在建立任務之前，不留下失敗紀錄
    with pytest.raises(ValueError, match=r'還沒有啟用的現役模型（另有待啟用 v1），請先在監控設定啟用'):
        ReplayWorkspace(tmp_path / 'workspace')._capture_legacy(reg, tmp_path, p['id'])


def test_older_pending_version_refusal_says_it_can_never_be_activated(tmp_path):
    """WHY（3c 行為驗證者）：較新的 v2 已是現役時，待啟用的 v1 永遠不能啟用（registry 拒絕比現役舊的版本）。
    資料管理若仍說「請先在監控設定啟用」，使用者照做只會被拒絕；要講真正原因並指向現役版本。"""
    from frontend.data_workspace import model_options
    from health_index.deploy.assets import AssetStore
    reg = tmp_path / 'registry.json'
    s = AssetStore(str(reg))
    p = s.create_process(display_name='Line A', dataset='synthetic', at='2026-10-07T10:00:00+08:00')
    old = s.record_build(p['id'], path='A__v1.joblib', dataset='synthetic', golden_range=[0, 1], fingerprint_hi=.9,
                         activate=False)
    s.record_build(p['id'], path='A__v2.joblib', dataset='synthetic', golden_range=[0, 1], fingerprint_hi=.9)
    opts = {o['value']: o for o in model_options(read_model_catalog(reg, tmp_path))}
    assert opts[old['id']]['disabled'] is True and '請先在監控設定啟用' not in opts[old['id']]['label']
    assert '較新的 v2 已是現役，這個版本不能再啟用' in opts[old['id']]['label']
    w = DataWorkspace(tmp_path / 'workspace'); rec = snapshot(w)
    with pytest.raises(ValueError, match='較新的 v2 已是現役，這個版本不能再啟用') as exc:
        w.evaluate(rec['id'], reg, tmp_path, old['id'], declaration())
    assert '請先在監控設定啟用' not in str(exc.value) and w.jobs() == []
