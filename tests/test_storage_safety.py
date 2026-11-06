"""P0-1～P0-4 WHY 測試：資料存放位置、使用版本身分、資料不見／損壞、代號撞號。

每一條都對應一個「真的會發生、而且原本沒有任何測試會紅」的現場失敗：
%TEMP% 被清後看到空系統、搬資料夾後產線靜默退回 v1、registry 損壞被當空名冊而被新增蓋掉、
純中文名稱的新線拿到別條線的代號而被套上舊狀態。這些測試在上述行為回來時必須失敗（Rule 9）。
"""
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import pytest

from test_replay_workspace import ready, case, preview, apply  # noqa: F401  (pytest fixtures)
from health_index.deploy.replay_workspace import ReplayWorkspace
from health_index.deploy import demo

PROJECT = Path(__file__).resolve().parents[1]


def _ctx(models, data, *, registry=None, incidents=None, default=False, legacy=()):
    from health_index.deploy import storage
    models = Path(models)
    return storage.StorageContext(models_dir=str(models), data_dir=str(data),
                                  registry_path=str(registry or models / 'registry.json'),
                                  incidents_path=str(incidents or models / 'incidents.json'),
                                  models_is_default=default, legacy_dirs=tuple(str(p) for p in legacy))


def _overview(models, data, **kw):
    models = Path(models)
    return demo.assets_overview(str(models / 'registry.json'), str(models),
                                incidents_path=str(models / 'incidents.json'), workspace_dir=str(data), **kw)


def _registry(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _add_process(root, pid, *, created_at, model=False, deleted=False):
    reg = _registry(root / 'registry.json')
    reg['processes'].append(dict(id=pid, display_name=f'Line {pid}', dataset='fixture', area='test',
                                 created_at=created_at, deleted=deleted,
                                 current_model_id=f'{pid}__v1' if model else None))
    if model:
        reg['models'].append(dict(id=f'{pid}__v1', process_id=pid, version=1, path='old.joblib',
                                  dataset='fixture', deleted=False))
    (root / 'registry.json').write_text(json.dumps(reg), encoding='utf-8')


@pytest.fixture
def bound(ready, monkeypatch):
    """P 已套用工作區 r1；MODELS_DIR＝root（registry、old.joblib、incidents），DATA_DIR＝w.root。"""
    w, v, root, inputs, c = ready
    r = w.validate(v, registry_path=root / 'registry.json', models_dir=root)
    b = apply(w, preview(w, r, root), root)
    (root / 'incidents.json').write_text('[]', encoding='utf-8')
    monkeypatch.setattr(demo, '_score_current', lambda *a, **k: (0.95, False, 'healthy'))
    return w, root, r, b, c


# ---------------- T1 / T2：預設位置與測試隔離 ----------------

def test_default_models_dir_is_project_data_not_temp():
    """T1 WHY：預設跟著 %TEMP% 走時，系統清理（F3 已發生）或換帳號就會看到空系統。"""
    from health_index.deploy import storage
    for env in ({}, {'TEMP': r'X:\elsewhere', 'TMP': r'X:\elsewhere'}, {'HEALTH_INDEX_MODELS_DIR': ''}):
        models, data, is_default = storage.resolve_dirs(env, PROJECT)
        assert Path(models) == PROJECT / 'data' / 'models' and is_default
        assert Path(data) == PROJECT / 'data' / 'workspace'
    models, data, is_default = storage.resolve_dirs(
        {'HEALTH_INDEX_MODELS_DIR': r'Y:\m', 'HEALTH_INDEX_DATA_DIR': r'Y:\d'}, PROJECT)
    assert (models, data, is_default) == (r'Y:\m', r'Y:\d', False)


def test_pytest_never_points_ui_at_real_or_legacy_storage():
    """T2 WHY：隔離失效時，跑測試就會改寫真實資料，而且沒有任何測試會紅。
    期望值擴充（D2）：隔離失效時，跑測試就會讀到真的 PI 匯出資料夾，而且沒有任何測試會紅（原本的 T2 WHY）。"""
    import conftest
    from frontend import demo_app as ui
    from health_index.deploy import storage
    root = os.path.normcase(os.path.realpath(conftest.PYTEST_STORAGE_ROOT))
    for path in (ui._MODELS_DIR, ui._DATA_DIR):
        real = os.path.normcase(os.path.realpath(path))
        assert real.startswith(root)
        for forbidden in [PROJECT / 'data' / 'models', PROJECT / 'data' / 'workspace', *storage.default_legacy_dirs()]:
            assert real != os.path.normcase(os.path.realpath(forbidden))
    assert ui._MODELS_IS_DEFAULT is False
    assert os.path.normcase(os.path.realpath(os.environ['HEALTH_INDEX_IMPORT_ROOT'])).startswith(root)


# ---------------- T3–T7：使用版本身分＝代號＋建立時間 ----------------

def test_moving_only_models_dir_keeps_workspace_revision(bound):
    """T3 WHY：綁定若仍依路徑，搬資料夾後甲線會靜默退回 v1，燈號由綠變紅，看起來像真的異常。"""
    w, root, r, b, _ = bound
    moved = root / 'moved_models'; moved.mkdir()
    for name in ('registry.json', 'old.joblib', 'incidents.json'):
        shutil.copy2(root / name, moved / name)
    reg = moved / 'registry.json'
    head = w.head(reg, 'P')
    assert head is not None and head['revision'] == 1 and head['binding_id'] == b['id']
    assert w.current(reg, 'P')['binding']['id'] == b['id']
    assert [h['revision'] for h in w.history(reg, 'P')] == [1, 0]
    ov = _overview(moved, w.root)
    assert ov['assets'][0]['workspace_revision'] == 1 and ov['assets'][0]['version_label'].startswith('工作區 r1')
    w.prepare_change(reg, moved, rollback_id=w.history(reg, 'P')[-1]['id'])  # 回退預覽可做
    started = time.monotonic()
    b2 = w.commit_change(w.prepare_change(reg, moved, validation_id=r['id'], role='reference')['id'], reg, moved,
                         dict(actor='engineer', note='after move', confirmed=True))
    assert time.monotonic() - started < 5
    assert b2['revision'] == 2 and b2['previous_id'] == b['id']
    with sqlite3.connect(w.db) as con:
        rows = con.execute('SELECT namespace, revision FROM replay_heads WHERE process_id=?', ('P',)).fetchall()
    assert len(rows) == 1 and rows[0][1] == 2  # 寫回原本那一列，不在新路徑另開一列


def test_moving_models_and_workspace_together_is_ok(bound, tmp_path):
    """T4 WHY：整組搬家（換電腦）是實際用途；搬完不得退版、不得誤報資料不見。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _overview(root, w.root)  # 記住上次看過的狀態
    target = tmp_path.parent / (tmp_path.name + '_moved')
    shutil.copytree(root, target)
    moved_ws = ReplayWorkspace(target / 'workspace')
    assert moved_ws.head(target / 'registry.json', 'P')['revision'] == 1
    ov = _overview(target, target / 'workspace')
    assert ov['storage'].codes == ['ok']
    assert ov['assets'][0]['workspace_revision'] == 1
    manifest = json.loads((target / 'workspace' / storage.MANIFEST).read_text(encoding='utf-8'))
    assert os.path.normcase(manifest['registry']['models_dir']) == storage._norm(target)
    shutil.rmtree(target)


def test_restoring_registry_bytes_keeps_revision_and_older_backup_is_reported(bound):
    """T5 WHY：「照文件從備份還原」若反而退版或永遠被擋，就破壞了唯一安全的路。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    before = (root / 'registry.json').read_bytes()
    _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00')
    _overview(root, w.root)
    (root / 'registry.json').write_bytes(before)  # 少一條線的舊備份
    ctx = _ctx(root, w.root)
    st = storage.inspect(ctx)
    assert 'registry_replaced' in st.codes
    assert any('少了 1 條產線' in i.title for i in st.issues)
    assert w.head(root / 'registry.json', 'P')['revision'] == 1  # 同一次建立 → 仍是 r1
    with pytest.raises(storage.StorageBlocked):
        storage.require_writable(ctx, 'registry_write')
    code, _ = storage.acknowledge(ctx, yes=True)
    assert code == 0 and storage.inspect(ctx).codes == ['ok']


def _forge_fork(w, root):
    """模擬舊版程式在另一路徑重新啟用留下的分岔：同一身分、兩個 namespace、兩條互不相連的鏈。"""
    from health_index.deploy.data_workspace import _json
    head = w.head(root / 'registry.json', 'P')
    first = w.binding(head['binding_id'])
    fake = {**first, 'id': uuid4().hex, 'previous_id': None, 'created_at': '2026-10-01T00:00:00+00:00'}
    path, digest = w._seal(_json(fake).encode(), '.json')
    index = dict(id=fake['id'], title=fake['title'], created_at=fake['created_at'], snapshot_id=fake['snapshot_id'],
                 path=path, sha256=digest, namespace='d:\\elsewhere\\registry.json', process_id='P')
    with w._connect() as con:
        con.execute('INSERT INTO candidate_records VALUES (?,?,?)', ('binding', fake['id'], _json(index)))
        con.execute('INSERT INTO replay_heads VALUES (?,?,?,?)', ('d:\\elsewhere\\registry.json', 'P', 1, fake['id']))
    return head, fake


def test_forked_heads_are_unresolved_not_v1_and_have_a_way_out(bound):
    """T6 WHY：舊資料分岔時不能靠時鐘猜，也不能退回 v1；但必須有出路。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    from health_index.deploy.replay_workspace import HeadForked
    original, fake = _forge_fork(w, root)
    with pytest.raises(HeadForked) as err:
        w.head(root / 'registry.json', 'P')
    assert 'elsewhere' in str(err.value) and '無法判斷' in str(err.value)
    asset = w.asset(root / 'registry.json', 'P')
    assert asset['status'] == 'data_unavailable' and asset['version'] is None and 'elsewhere' in asset['workspace_error']
    ov = _overview(root, w.root)
    assert ov['assets'][0]['status'] == 'data_unavailable'
    with pytest.raises(ValueError):
        w.prepare_change(root / 'registry.json', root, validation_id=r['id'], role='reference')
    with w.legacy_write_guard(root / 'registry.json', 'P') as may_write:
        assert may_write is False
    code, _ = storage.acknowledge(_ctx(root, w.root), release_heads=['d:\\elsewhere\\registry.json|P'], yes=True)
    assert code == 0
    assert w.head(root / 'registry.json', 'P')['binding_id'] == original['binding_id']
    with sqlite3.connect(w.db) as con:
        assert con.execute('SELECT COUNT(*) FROM replay_heads WHERE process_id=?', ('P',)).fetchone()[0] == 2


def test_recreated_process_is_clean_but_registry_copy_keeps_identity(bound):
    """T7 WHY：重建的線不得借用舊證據；搬家（＝複本）必須沿用。"""
    w, root, r, b, _ = bound
    other = root / 'copy'; other.mkdir()
    shutil.copy2(root / 'registry.json', other / 'registry.json'); shutil.copy2(root / 'old.joblib', other / 'old.joblib')
    assert w.current(other / 'registry.json', 'P')['binding']['id'] == b['id']
    w.prepare_change(other / 'registry.json', other, validation_id=r['id'], role='reference')  # Q3：複本可沿用
    reg = _registry(root / 'registry.json')
    reg['processes'][0].update(created_at='new-incarnation', current_model_id=None)
    (root / 'registry.json').write_text(json.dumps(reg), encoding='utf-8')
    with pytest.raises(ValueError, match='身分'):
        w.prepare_change(root / 'registry.json', root, validation_id=r['id'], role='reference')
    assert w.head(root / 'registry.json', 'P') is None
    assert _overview(root, w.root)['assets'][0]['status'] == 'placeholder'


# ---------------- T8–T15：資料不見／損壞 ----------------

def test_missing_models_dir_is_reported_not_an_empty_system(bound):
    """T8 WHY：B_1 原本整頁打不開，照指示新增還會走進死路。"""
    w, root, r, b, _ = bound
    from frontend import workbench as wb
    from health_index.deploy import storage
    _overview(root, w.root)
    for name in ('registry.json', 'old.joblib', 'incidents.json'):
        (root / name).unlink()
    ov = _overview(root, w.root)
    st = ov['storage']
    assert 'registry_missing' in st.codes
    issue = next(i for i in st.issues if i.code == 'registry_missing')
    assert storage._norm(root) in os.path.normcase(issue.detail) and 'P' in issue.detail
    page = str(wb.overview(ov))
    assert '還沒有可監看的製程' not in page and '找不到原本的模型資料' in page
    with pytest.raises(storage.StorageBlocked):
        storage.require_writable(_ctx(root, w.root), 'registry_write')
    assert not (root / 'registry.json').exists()


def test_missing_registry_and_events_do_not_look_like_first_install(tmp_path, monkeypatch):
    """T9 WHY：U_1 外觀和首次安裝一樣，未結事件無聲歸零。"""
    models, data = tmp_path / 'models', tmp_path / 'workspace'
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.events import IncidentStore
    AssetStore(str(models / 'registry.json')).create_process(display_name='Line A', dataset='synthetic')
    IncidentStore(str(models / 'incidents.json')).open_incident(product='synthetic', window=[0, 1], health=.2,
                                                                 confidence=.9, top_cause='x')
    monkeypatch.setattr(demo, '_score_current', lambda *a, **k: (None, None, 'data_unavailable'))
    _overview(models, data)
    (models / 'registry.json').unlink(); (models / 'incidents.json').unlink()
    from health_index.deploy import storage
    assert {'registry_missing', 'incidents_missing'} <= set(storage.inspect(_ctx(models, data)).codes)
    ui = _patch_ui(monkeypatch, models, data)
    body = str(ui._events_body('events', 0, 'all'))  # G2 V11：效益估算輸入（原第 3 個參數）已拿掉，只改呼叫、意圖不變
    assert '找不到原本的事件紀錄' in body and '目前沒有符合條件的事件' not in body


def test_fresh_paths_are_not_blocked_and_inspect_creates_nothing(tmp_path):
    """T10 WHY：檢查動作若會建出空工作區，打錯路徑時就會在錯的位置留下東西，之後的判定也會失真。"""
    from health_index.deploy import storage
    models, data = tmp_path / 'm', tmp_path / 'd'
    ctx = _ctx(models, data)
    assert storage.inspect(ctx).codes == ['fresh']
    storage.require_writable(ctx, 'registry_write')
    storage.require_writable(ctx, 'open_incident', process_id='x')
    assert not models.exists() and not data.exists()


def test_corrupt_registry_blocks_writes_and_keeps_bytes(bound, monkeypatch):
    """T11 WHY：原本損壞＝空名冊，照指示新增會把所有產線紀錄蓋掉。"""
    w, root, r, b, _ = bound
    from frontend import workbench as wb
    from health_index.deploy.assets import AssetStore, RegistryUnreadable
    _overview(root, w.root)
    full = (root / 'registry.json').read_bytes()
    raw = full[:40]
    (root / 'registry.json').write_bytes(raw)
    ov = _overview(root, w.root)
    assert 'registry_corrupt' in ov['storage'].codes and ov['assets'] == []
    page = str(wb.overview(ov))
    assert '模型資料檔損壞' in page and '工程師處理方式' in page and '還沒有可監看的製程' not in page
    with pytest.raises(RegistryUnreadable):
        AssetStore(str(root / 'registry.json')).create_process(display_name='new line', dataset='synthetic')
    ui = _patch_ui(monkeypatch, root, w.root)
    assert '模型資料檔損壞' in str(ui._np_create(1, 'new line', 'synthetic', ''))
    assert '模型資料檔損壞' in str(ui._settings_metrics('settings', 0, '', None))
    style, status = ui._toggle_newproc(1, {'display': 'none'})
    assert style['display'] == 'none' and '模型資料檔損壞' in str(status)  # 不打開表單，但要說為什麼（不能沒反應）
    assert (root / 'registry.json').read_bytes() == raw
    (root / 'registry.json').write_bytes(full)  # 修好之後再按一次：表單打開，舊的擋下原因要清掉（不能殘留誤導）
    style, status = ui._toggle_newproc(2, {'display': 'none'})
    assert style['display'] == 'block' and status == ''


def _tl(pid):
    point = dict(start=0, end=20, ts='2026-08-01T00:00:00', evaluated_at='2026-08-01T00:19:00', health_index=.3,
                 confidence=.9, raw_alarm=True, persisted_alarm=True, status='ok', reasons=[], spe_mean=1.0,
                 gsi_mean=1.0, region='drift', evidence_id='ev-' + pid)
    return dict(points=[point], all_points=[point], n_alarms=1, window=20, has_y_mapping=False,
                model_version='m', product=pid)


def _patch_ui(monkeypatch, models, data):
    from frontend import demo_app as ui
    models = Path(models)
    monkeypatch.setattr(ui, '_MODELS_DIR', str(models))
    monkeypatch.setattr(ui, '_REGISTRY', str(models / 'registry.json'))
    monkeypatch.setattr(ui, '_INCIDENTS', str(models / 'incidents.json'))
    monkeypatch.setattr(ui, '_DATA_DIR', str(data))
    return ui


def test_corrupt_events_do_not_take_down_home_or_scoring(bound, monkeypatch):
    """T12 WHY：原本一個事件檔壞掉就整個首頁打不開；擋板若放在讀事件之後，評分畫面仍會壞。"""
    w, root, r, b, _ = bound
    from frontend import workbench as wb
    from health_index.deploy.events import IncidentStore, IncidentsUnreadable
    _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00', model=True)
    (root / 'incidents.json').write_text(json.dumps([dict(id='INC-0001', product='Q', status='open',
        detected_at='2026-08-01T00:00:00', window=[0, 1], health=.2, confidence=.9, top_cause='x', severity='info')]))
    _overview(root, w.root)
    raw = (root / 'incidents.json').read_bytes()[:30]
    (root / 'incidents.json').write_bytes(raw)
    ov = _overview(root, w.root)
    assert len(ov['assets']) == 2 and ov['incidents_error']
    assert '無法確認' in str(wb.status_summary(ov))
    with pytest.raises(IncidentsUnreadable):
        IncidentStore(str(root / 'incidents.json')).open_incident(product='Q', window=[0, 1], health=.1,
                                                                  confidence=.9, top_cause='x')
    ui = _patch_ui(monkeypatch, root, w.root)
    body = str(ui._events_body('events', 0, 'all'))  # G2 V11：效益估算輸入（原第 3 個參數）已拿掉，只改呼叫、意圖不變
    assert '事件紀錄檔損壞' in body and '目前沒有符合條件的事件' not in body
    monkeypatch.setattr(demo, 'score_timeline', lambda *a, **k: _tl('Q'))
    monkeypatch.setattr(demo, 'window_detail', lambda *a, **k: dict(rbc_ranking=[('x1', .5)], layers={}))
    monkeypatch.setattr(demo, 'tag_map_for', lambda *a, **k: {})
    out = ui._run('results', dict(process_id='Q', dataset='fixture', bundle_path='ignored'), 'fixture', 20)
    assert out[3] and '事件紀錄檔損壞' in str(out[0])
    assert (root / 'incidents.json').read_bytes() == raw


def test_one_broken_line_does_not_hide_the_others(bound):
    """T13 WHY：原本任何一條綁定線出事，所有產線都看不到。"""
    w, root, r, b, c = bound
    _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00')
    _add_process(root, 'R', created_at='2026-09-03T00:00:00+08:00', model=True)
    with w._connect() as con:
        con.execute('INSERT INTO replay_heads VALUES (?,?,?,?)', ('x', 'Q', 1, 'no-such-binding'))
    (w.root / c['artifact']['path']).write_bytes(b'broken')
    ov = _overview(root, w.root)
    by = {a['process_id']: a for a in ov['assets']}
    assert by['P']['status'] == 'data_unavailable' and by['P'].get('workspace_error')
    assert by['Q']['status'] == 'data_unavailable' and '使用版本紀錄無法讀取' in by['Q']['workspace_error']
    assert by['R']['status'] == 'healthy' and by['R']['health'] == 0.95


def test_new_empty_workspace_does_not_silently_fall_back_to_v1(bound, tmp_path, monkeypatch):
    """T14 WHY：B_5b 設定沒跟著改，就會靜默退回 v1。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00', model=True)
    _overview(root, w.root)
    empty = tmp_path / 'new_workspace'
    ov = _overview(root, empty)
    by = {a['process_id']: a for a in ov['assets']}
    assert by['P']['status'] == 'data_unavailable' and 'r1' in by['P']['workspace_error']
    assert storage._norm(w.root) in os.path.normcase(by['P']['workspace_error']) and by['P']['health'] is None
    assert by['Q']['status'] == 'healthy'
    ctx = _ctx(root, empty)
    for action in ('commit_binding', 'open_incident'):
        with pytest.raises(storage.StorageBlocked):
            storage.require_writable(ctx, action, process_id='P')
    storage.require_writable(ctx, 'open_incident', process_id='Q')
    ui = _patch_ui(monkeypatch, root, empty)
    monkeypatch.setattr(demo, 'score_timeline', lambda *a, **k: _tl('P'))
    out = ui._run('results', dict(process_id='P', dataset='fixture', bundle_path='ignored'), 'fixture', 20)
    assert out[3] == [] and '暫不顯示分數' in str(out[0])


def test_models_dir_pointing_elsewhere_is_missing_not_fresh(bound, tmp_path):
    """T15 WHY：升級當天或環境變數打錯時最容易發生——空資料夾不得被當成首次安裝。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _overview(root, w.root)
    elsewhere = tmp_path / 'M2'
    st = storage.inspect(_ctx(elsewhere, w.root))
    assert 'registry_missing' in st.codes and 'fresh' not in st.codes
    assert storage._norm(root) in os.path.normcase(next(i for i in st.issues if i.code == 'registry_missing').detail)
    with pytest.raises(storage.StorageBlocked):
        storage.require_writable(_ctx(elsewhere, w.root), 'registry_write')


# ---------------- T16–T17：代號撞號與不覆寫模型檔 ----------------

def test_chinese_name_never_reuses_a_bound_deleted_or_event_id(tmp_path, monkeypatch):
    """T16 WHY：原本新線拿到被綁定的代號，被套上別條線的狀態。"""
    from health_index.deploy import storage
    from health_index.deploy.assets import AssetStore
    models, data = tmp_path / 'models', tmp_path / 'workspace'
    store = AssetStore(str(models / 'registry.json'))
    old = store.create_process(display_name='舊線', dataset='tep')
    assert old['id'] == 'tep'
    store.soft_delete_process('tep')
    (models / 'incidents.json').write_text(json.dumps([dict(id='INC-0001', product='tep-9', status='closed',
        detected_at='2026-08-01T00:00:00', window=[0, 1], health=.2, confidence=.9, top_cause='x', severity='info')]))
    ws = ReplayWorkspace(data)
    with ws._connect() as con:
        con.execute('INSERT INTO replay_heads VALUES (?,?,?,?)', ('elsewhere', 'tep-2', 1, 'b'))
    (models / 'tep-3__v1.joblib').write_bytes(b'orphan')
    ctx = _ctx(models, data)
    assert {'tep', 'tep-9', 'tep-2', 'tep-3'} <= storage.reserved_ids(ctx) | {'tep'}
    ui = _patch_ui(monkeypatch, models, data)
    ui._np_create(1, '驗證 丙線', 'tep', '')
    created = [p for p in store.list_processes() if p['display_name'] == '驗證 丙線']
    assert [p['id'] for p in created] == ['tep-4']
    assert ws.head(models / 'registry.json', 'tep-4') is None
    monkeypatch.setattr(demo, '_score_current', lambda *a, **k: pytest.fail('placeholder must not score'))
    assert next(a for a in _overview(models, data)['assets'] if a['process_id'] == 'tep-4')['status'] == 'placeholder'


def test_building_never_overwrites_an_existing_model_file(tmp_path, monkeypatch):
    """T17 WHY：舊模型被蓋掉後，從備份還原 registry 指到的會是別的模型。"""
    from health_index.deploy.assets import AssetStore
    reg = tmp_path / 'registry.json'
    p = AssetStore(str(reg)).create_process(display_name='A', dataset='synthetic')
    orphan = tmp_path / f"{p['id']}__v1.joblib"; orphan.write_bytes(b'someone else model')
    before = reg.read_bytes()
    monkeypatch.setattr(demo, 'acceptance_from_dataset', lambda *a, **k: pytest.fail('should stop before fitting'))
    out = demo.build_model_for_process(str(reg), str(tmp_path), p['id'], golden=[0, 600], window=60, at='2026-10-06T00:00:00+08:00')
    assert out['saved'] is False and out['block_reason'] == 'artifact_exists'
    assert '已存在' in out['message'] and 'verify' in out['message']
    assert orphan.read_bytes() == b'someone else model' and reg.read_bytes() == before


# ---------------- T23–T27：舊位置、acknowledge、manifest 不自我粉飾 ----------------

def _legacy(tmp_path, *, registry=True, batch=False):
    legacy = tmp_path / 'legacy'; legacy.mkdir()
    if registry:
        (legacy / 'registry.json').write_text(json.dumps(dict(processes=[dict(id='tep', created_at='t')],
                                                              models=[], audit=[])), encoding='utf-8')
    if batch:
        (legacy / 'batch_analyses').mkdir(); (legacy / 'batch_analyses' / 'a.json').write_text('{}')
    return legacy


@pytest.mark.parametrize('kind', ['registry', 'batch_only'])
def test_legacy_location_with_data_pauses_new_lines_until_handled(tmp_path, kind):
    """T23 WHY：不提醒＝使用者以為舊資料消失而重建；自動搬＝違反裁決。"""
    from health_index.deploy import storage
    legacy = _legacy(tmp_path, registry=kind == 'registry', batch=kind == 'batch_only')
    models, data = tmp_path / 'models', tmp_path / 'workspace'
    ctx = _ctx(models, data, default=True, legacy=[legacy])
    st = storage.inspect(ctx)
    assert 'legacy_pending' in st.codes
    with pytest.raises(storage.StorageBlocked):
        storage.require_writable(ctx, 'registry_write')
    assert not models.exists()
    assert 'legacy_pending' not in storage.inspect(_ctx(models, data, default=False, legacy=[legacy])).codes
    code, _ = storage.acknowledge(ctx, ignore_legacy=True, yes=True)
    assert code == 0 and 'legacy_pending' not in storage.inspect(ctx).codes
    (legacy / 'batch_analyses').mkdir(exist_ok=True); (legacy / 'batch_analyses' / 'new.json').write_text('{"x":1}')
    assert 'legacy_pending' in storage.inspect(ctx).codes  # 內容改變後會再提醒


def test_acknowledge_needs_yes_and_never_deletes(bound):
    """T24 WHY：B_1s 原本在程式內無路可修；但出路若一鍵就消掉警告，又會把資料不見蓋過去。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _overview(root, w.root)
    for name in ('registry.json', 'old.joblib', 'incidents.json'):
        (root / name).unlink()
    ctx = _ctx(root, w.root)
    manifest = w.root / storage.MANIFEST
    snapshot = manifest.read_bytes()
    with sqlite3.connect(w.db) as con:
        rows = con.execute('SELECT * FROM replay_heads').fetchall()
    code, lines = storage.acknowledge(ctx, yes=False)
    assert manifest.read_bytes() == snapshot and 'registry_missing' in storage.inspect(ctx).codes
    code, lines = storage.acknowledge(ctx, yes=True)
    assert code == 0
    assert storage.inspect(ctx).codes in (['ok'], ['fresh'])
    storage.require_writable(ctx, 'registry_write')
    with sqlite3.connect(w.db) as con:
        assert con.execute('SELECT * FROM replay_heads').fetchall() == rows
        released = con.execute('SELECT namespace, process_id, binding_id, reason FROM replay_head_released').fetchall()
    assert [(x[1], x[2], x[3]) for x in released] == [('P', b['id'], 'acknowledge')]
    assert json.loads(manifest.read_text(encoding='utf-8'))['acknowledged'][0]['previous']['processes']


def test_acknowledge_refuses_when_models_dir_is_not_the_last_one(bound, tmp_path):
    """WHY：環境變數打錯（MODELS_DIR 指到空資料夾）時，畫面會叫工程師執行 acknowledge --yes；
    若照做，正式工作區的使用版本全部被當成孤兒釋放、manifest 也改記錯的資料夾，正式產線就靜默退版。
    資料夾與上次不同時必須停止（一個檔都不改），只有明確的覆寫旗標才放行；預覽就要先說。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _overview(root, w.root)
    elsewhere = tmp_path / 'M2'
    ctx = _ctx(elsewhere, w.root)
    manifest = w.root / storage.MANIFEST
    snapshot = manifest.read_bytes()
    code, lines = storage.acknowledge(ctx)
    text = '\n'.join(lines)
    assert '不是上次使用的那一個' in text and '--i-know-models-dir-changed' in text and storage._display(root) in text
    code, lines = storage.acknowledge(ctx, yes=True)
    assert code == 1 and any('已停止' in line for line in lines), lines
    assert manifest.read_bytes() == snapshot and not elsewhere.exists()
    with sqlite3.connect(w.db) as con:
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='replay_head_released'").fetchone()
    assert 'registry_missing' in storage.inspect(ctx).codes
    assert storage.main(['acknowledge', '--yes', '--models-dir', str(elsewhere), '--data-dir', str(w.root)]) == 1
    assert manifest.read_bytes() == snapshot
    code, lines = storage.acknowledge(ctx, yes=True, models_dir_changed=True)
    assert code == 0
    with sqlite3.connect(w.db) as con:
        assert con.execute('SELECT process_id FROM replay_head_released').fetchall() == [('P',)]


def test_acknowledge_preview_warns_when_nothing_to_compare(tmp_path):
    """WHY：沒有上次紀錄可比對時無法判斷資料夾是否指錯；不擋（首次安裝也會這樣），但預覽要提醒先核對路徑。"""
    from health_index.deploy import storage
    ctx = _ctx(tmp_path / 'models', tmp_path / 'workspace')
    code, lines = storage.acknowledge(ctx)
    assert code == 0 and any('沒有上次模型資料夾的紀錄' in line for line in lines), lines


def test_reading_in_missing_state_never_rewrites_manifests(bound):
    """T25 WHY：若讀取時把 manifest 改成目前的空集合，下一次刷新警告就消失了。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _overview(root, w.root)
    for name in ('registry.json', 'incidents.json'):
        (root / name).unlink()
    files = [w.root / storage.MANIFEST, root / storage.MANIFEST]
    before = [p.read_bytes() for p in files]
    for _ in range(3):
        assert 'registry_missing' in _overview(root, w.root)['storage'].codes
    assert [p.read_bytes() for p in files] == before


def test_normal_operations_do_not_raise_false_alarms(bound, tmp_path, monkeypatch):
    """T26 WHY：誤報會讓使用者養成按 acknowledge 的習慣，保護就失效了。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    from health_index.deploy.assets import AssetStore
    _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00')
    _overview(root, w.root)
    AssetStore(str(root / 'registry.json')).soft_delete_process('Q')
    assert _overview(root, w.root)['storage'].codes == ['ok']
    # 從未有事件、沒有 incidents.json
    models, data = tmp_path / 'fresh_models', tmp_path / 'fresh_ws'
    AssetStore(str(models / 'registry.json')).create_process(display_name='Line A', dataset='synthetic')
    assert _overview(models, data)['storage'].codes == ['ok']
    # remember 寫完 DATA_DIR manifest 後被中斷
    models2, data2 = tmp_path / 'm2', tmp_path / 'd2'
    AssetStore(str(models2 / 'registry.json')).create_process(display_name='Line B', dataset='synthetic')
    real = storage._write_json
    calls = []
    def flaky(path, value):
        calls.append(path)
        if len(calls) == 2: raise OSError('interrupted')
        real(path, value)
    monkeypatch.setattr(storage, '_write_json', flaky)
    with pytest.raises(OSError):
        storage.remember(_ctx(models2, data2), storage.inspect(_ctx(models2, data2)))
    monkeypatch.setattr(storage, '_write_json', real)
    assert storage.inspect(_ctx(models2, data2)).codes == ['ok']
    # 新增產線成功後立即清空 MODELS_DIR → 已被記住
    models3, data3 = tmp_path / 'm3', tmp_path / 'd3'
    ui = _patch_ui(monkeypatch, models3, data3)
    ui._np_create(1, 'brand new', 'synthetic', '')
    shutil.rmtree(models3)
    assert 'registry_missing' in storage.inspect(_ctx(models3, data3)).codes


def test_soft_deleting_one_bound_line_keeps_the_other(bound):
    """T27 WHY：軟刪是 registry 寫入，不得拖累其他線的使用版本。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.data_workspace import _json
    _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00')
    rec = {**w.binding(b['id']), 'id': uuid4().hex, 'process': dict(namespace='n', id='Q', created_at='2026-09-02T00:00:00+08:00')}
    path, digest = w._seal(_json(rec).encode(), '.json')
    index = dict(id=rec['id'], title=rec['title'], created_at=rec['created_at'], snapshot_id=rec['snapshot_id'],
                 path=path, sha256=digest, namespace='n', process_id='Q')
    with w._connect() as con:
        con.execute('INSERT INTO candidate_records VALUES (?,?,?)', ('binding', rec['id'], _json(index)))
        con.execute('INSERT INTO replay_heads VALUES (?,?,?,?)', ('n', 'Q', rec['revision'], rec['id']))
    _overview(root, w.root)
    AssetStore(str(root / 'registry.json')).soft_delete_process('Q')
    assert w.head(root / 'registry.json', 'P')['revision'] == 1
    assert _overview(root, w.root)['storage'].codes == ['ok']


# ---------------- T30–T32：驗證者回報（歷史頁、精靈與切版擋板） ----------------

def _break_binding(w, root, kind):
    """kind='fork'：舊版程式留下的分岔；kind='sealed_missing'：封存的使用版本檔被刪。兩者都讓 head() 拋 ValueError。"""
    if kind == 'fork':
        _forge_fork(w, root)
        return 'elsewhere'
    head = w.head(root / 'registry.json', 'P')
    with sqlite3.connect(w.db) as con:
        body = json.loads(con.execute("SELECT body FROM candidate_records WHERE kind='binding' AND id=?",
                                      (head['binding_id'],)).fetchone()[0])
    (w.root / body['path']).unlink()
    return None


@pytest.mark.parametrize('kind', ['fork', 'sealed_missing'])
def test_history_page_says_version_unknown_instead_of_crashing(bound, monkeypatch, kind):
    """T30 WHY：使用版本無法判斷時，_workspace_head 回 {'unresolved'}；歷史頁若照常取 revision 會整頁 KeyError
    （P0-3 不得整頁錯誤），也不能顯示「目前顯示工作區 rN」假裝知道使用哪一版。"""
    w, root, r, b, _ = bound
    reg = _registry(root / 'registry.json')  # 補上 AssetStore 正常會寫的欄位（fixture 是最小登錄）；不動身分欄位
    reg['models'][0].update(created_at='2026-09-01T00:00:00+08:00', deleted=False)
    reg.setdefault('audit', [])
    (root / 'registry.json').write_text(json.dumps(reg), encoding='utf-8')
    hint = _break_binding(w, root, kind)
    ui = _patch_ui(monkeypatch, root, w.root)
    text = str(ui._history_body('P', 0))
    assert '使用版本無法判斷' in text and '目前顯示工作區 r' not in text
    assert hint is None or hint in text
    assert '查看工作區使用版本' in text  # 出路：到「驗證與使用版本」處理
    assert '← 現役' not in text  # 已綁定（只是讀不到）的線，原登錄版本不得被標成現役
    assert '。。' not in text  # 錯誤訊息本身以「。」結尾，接句子時不得出現雙句號
    assert '。。' not in str(ui._workspace_result({'process_id': 'P'})[0])


def _wizard_build_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(demo, 'build_model_for_process', lambda *a, **k: calls.append('build') or {})
    real_create = demo.create_process
    monkeypatch.setattr(demo, 'create_process', lambda *a, **k: calls.append('create') or real_create(*a, **k))
    return calls


@pytest.mark.parametrize('state', ['registry_missing', 'registry_corrupt'])
def test_wizard_new_line_is_blocked_when_models_are_missing_or_corrupt(bound, monkeypatch, state):
    """T31 WHY：B_1「照指示新增就走進死路／蓋掉舊紀錄」最常從建模精靈的「全新製程」發生（它會順便建製程）。
    擋板拿掉時：missing 會建出一份新的空 registry（看起來像首次安裝），corrupt 會走到建模；兩者都必須紅。"""
    w, root, r, b, _ = bound
    from health_index.deploy.storage import MANIFEST
    _overview(root, w.root)
    if state == 'registry_missing':
        (root / 'registry.json').unlink()
        title = '找不到原本的模型資料'
    else:
        (root / 'registry.json').write_bytes((root / 'registry.json').read_bytes()[:40])
        title = '模型資料檔損壞'
    before = _bytes_of(root, w.root, MANIFEST)
    ui = _patch_ui(monkeypatch, root, w.root)
    calls = _wizard_build_calls(monkeypatch)
    out = ui._build(1, {'mode': 'new'}, 'new line', 'synthetic', None, [0, 600], 60, [], [])
    assert out[0] is None and title in str(out[1])
    assert calls == []
    assert _bytes_of(root, w.root, MANIFEST) == before  # registry 仍不存在／位元組不變，manifest 也沒被改寫


@pytest.mark.parametrize('state', ['ok', 'registry_missing', 'registry_corrupt'])
def test_wizard_says_writes_are_paused_on_step_one(bound, monkeypatch, state):
    """WHY：擋板只在第 4 關「建立」才生效時，使用者會先選資料、挑正常段、設參數，走完三關才被告知不能建；
    第 1 關就要說「系統已暫停新增與建模」與原因。資料正常時不得出現這句（否則使用者會學會忽略它）。"""
    w, root, r, b, _ = bound
    _overview(root, w.root)
    title = {'registry_missing': '找不到原本的模型資料', 'registry_corrupt': '模型資料檔損壞'}.get(state)
    if state == 'registry_missing':
        (root / 'registry.json').unlink()
    elif state == 'registry_corrupt':
        (root / 'registry.json').write_bytes((root / 'registry.json').read_bytes()[:40])
    ui = _patch_ui(monkeypatch, root, w.root)
    for wp in ({'mode': 'new'}, {'mode': 'build', 'process_id': 'P', 'dataset': 'fixture', 'display_name': 'Line P'}):
        info = str(ui._wiz_bind(wp)[3])
        if title:
            assert '系統已暫停新增與建模' in info and title in info, info
        else:
            assert '系統已暫停' not in info


def test_blocked_message_joins_reasons_without_double_punctuation(tmp_path, monkeypatch):
    """WHY：多個原因各自以「。」結尾，直接用「；」串接會變成「。；」，畫面讀起來像漏字或亂碼。"""
    from health_index.deploy import storage
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.events import IncidentStore
    models, data = tmp_path / 'models', tmp_path / 'workspace'
    AssetStore(str(models / 'registry.json')).create_process(display_name='Line A', dataset='synthetic')
    IncidentStore(str(models / 'incidents.json')).open_incident(product='synthetic', window=[0, 1], health=.2,
                                                                 confidence=.9, top_cause='x')
    monkeypatch.setattr(demo, '_score_current', lambda *a, **k: (None, None, 'data_unavailable'))
    _overview(models, data)
    (models / 'registry.json').unlink(); (models / 'incidents.json').unlink()
    with pytest.raises(storage.StorageBlocked) as err:
        storage.require_writable(_ctx(models, data), 'open_incident')
    message = str(err.value)
    assert '找不到原本的模型資料' in message and '找不到原本的事件紀錄' in message
    assert '。；' not in message and '。。' not in message and message.endswith('。')


def test_version_panel_error_has_no_double_period(bound, monkeypatch):
    """WHY：使用版本讀取錯誤（2026-10 新增的訊息都以「。」結尾）接上「可選可用的歷史版本…」時不得出現雙句號。"""
    w, root, r, b, _ = bound
    from frontend import replay_workspace as rw
    from test_storage_ui import _FakeApp
    monkeypatch.setattr(ReplayWorkspace, 'current', lambda self, *a, **k: (_ for _ in ()).throw(ValueError('封存檔讀不到。')))
    app = _FakeApp()
    rw.register(app, data_dir=str(w.root), registry_path=str(root / 'registry.json'), models_dir=str(root))
    text = str(app.fns['current']('P', 0)[0])
    assert '封存檔讀不到' in text and '。。' not in text


def _bytes_of(root, ws_root, manifest):
    return {str(p): (p.read_bytes() if p.exists() else None)
            for p in (root / 'registry.json', root / manifest, ws_root / manifest)}


def _commit_closure(w, root):
    from frontend import replay_workspace as rw
    from test_storage_ui import _FakeApp
    app = _FakeApp()
    rw.register(app, data_dir=str(w.root), registry_path=str(root / 'registry.json'), models_dir=str(root))
    return app.fns['commit']


def _heads(w):
    with sqlite3.connect(w.db) as con:
        return sorted(con.execute('SELECT * FROM replay_heads').fetchall())


@pytest.mark.parametrize('state', ['registry_replaced', 'workspace_older_copy'])
def test_version_switch_button_is_blocked_by_storage_state(bound, tmp_path, state):
    """T32 WHY：回播頁「套用」是唯一會改使用版本的按鈕。登錄被換成舊備份，或目前工作區是比上次舊的複本（L2）時，
    store 本身仍能成功切版——只有頁面擋板會停下來；拿掉擋板就會在錯的資料上前進一版，這條必須紅。"""
    w, root, r, b, _ = bound
    if state == 'registry_replaced':
        old = (root / 'registry.json').read_bytes()
        _add_process(root, 'Q', created_at='2026-09-02T00:00:00+08:00')
        _overview(root, w.root)
        (root / 'registry.json').write_bytes(old)
        target = w
        title = '可能是還原到較舊的備份'
    else:
        copy_root = tmp_path / 'older_workspace_copy'
        shutil.copytree(w.root, copy_root)  # 停在 r1 的複本
        w.commit_change(w.prepare_change(root / 'registry.json', root, validation_id=r['id'], role='reference')['id'],
                        root / 'registry.json', root, dict(actor='engineer', note='r2', confirmed=True))
        _overview(root, w.root)  # 記住：P 在原工作區是 r2
        target = ReplayWorkspace(copy_root)
        title = '找不到上次使用的版本紀錄'
    plan = target.prepare_change(root / 'registry.json', root, validation_id=r['id'], role='reference')
    from frontend import replay_workspace as rw
    token = dict(id=plan['id'], selection=rw.selection(r['id'], 'reference', 'P', None))
    before = _heads(target)
    out = _commit_closure(target, root)(1, token, r['id'], 'reference', 'P', None, ['yes'], 'engineer', 'probe')
    assert '未切換版本' in str(out[0]) and title in str(out[0])
    assert _heads(target) == before
