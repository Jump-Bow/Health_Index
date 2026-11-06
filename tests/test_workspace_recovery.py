"""WHY: restart must expose complete evidence, never half a baseline switch.

Crash tests kill a separate Python process at storage boundaries; they do not
simulate a crash with a catchable exception. Backups here are quiesced copies,
not a claim that copying a live SQLite database is a supported backup method.

期望值擴充（D2）：資料夾匯入在資料檔封存後、寫紀錄之前／當中／之後被殺掉，都不得出現半套資料版本，重試要拿回同一個身分；
寫到一半磁碟滿或沒權限，也不得留下看得見的東西。原本的 WHY 不變。
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time

import pandas as pd
import pytest

from health_index.deploy.replay_workspace import ReplayWorkspace
from test_replay_workspace import ready, case, preview, apply
from test_candidate_workspace import APPROVAL


OPERATIONS = ['upload', 'snapshot', 'folder_snapshot', 'evaluate', 'candidate', 'binding_first', 'binding_replace']
SWITCH_APPROVAL = dict(actor='engineer', note='recovery test: offline replay only', confirmed=True)


def _payload(ready, operation):
    w, validation_inputs, root, inputs, candidate = ready
    report = w.report(inputs['report_id'])
    data = dict(operation=operation, root=str(root), workspace=str(w.root), inputs=inputs,
                snapshot=report['snapshot'], declaration=report['declaration'],
                candidate_plan=candidate['plan']['id'], approval=APPROVAL,
                switch_approval=SWITCH_APPROVAL)
    if operation == 'snapshot':
        data['snapshot']['mapping']['machine'] = 'M2'
    if operation == 'folder_snapshot':  # D2：把 ready 那份原檔依列切成 2 個檔（表頭相同），事先封存（之後 uploads 不會多列）
        rec = report['snapshot']
        lines = w._bytes(w._get('uploads', rec['upload_id'])).decode('utf-8-sig').splitlines()
        middle = 1 + (len(lines) - 1) // 2
        import_root = root / 'import'
        folder = import_root / 'f'
        folder.mkdir(parents=True, exist_ok=True)
        expect = []
        for name, body in (('wide_1.csv', lines[1:middle]), ('wide_2.csv', lines[middle:])):
            content = '\n'.join([lines[0], *body, '']).encode('utf-8-sig')
            (folder / name).write_bytes(content)
            w._upload_record(name, '.csv', content, [])
            expect.append(dict(name=name, size=len(content), sha256=hashlib.sha256(content).hexdigest()))
        data.update(import_root=str(import_root), folder=str(folder), expect=expect, mapping=rec['mapping'],
                    parse={k: rec['parse'][k] for k in ('header_row', 'encoding', 'delimiter')})
    if operation.startswith('binding'):
        validation = w.validate(validation_inputs, registry_path=root / 'registry.json', models_dir=root)
        plan = preview(w, validation, root)
        if operation == 'binding_replace':
            apply(w, plan, root, 'initial-binding')
            plan = preview(w, validation, root, role='reference')
        data['change_plan'] = plan['id']
    return data


def _operation(w, payload, request_id):
    op = payload['operation']; root = Path(payload['root'])
    if op == 'upload':
        return w.upload('recovery.csv', b'time,p\n2026-09-01T00:00:00Z,19\n')
    if op == 'snapshot':
        rec = payload['snapshot']
        return w.create_snapshot(rec['upload_id'], rec['mapping'], title='Recovery snapshot', **rec['parse'])
    if op == 'folder_snapshot':  # 子程序沒有 conftest，根目錄用 environ 傳
        return w.create_folder_snapshot(payload['folder'], 'wide_*.csv', payload['mapping'], expect=payload['expect'],
                                        title='Recovery folder snapshot',
                                        environ={'HEALTH_INDEX_IMPORT_ROOT': payload['import_root']}, **payload['parse'])
    if op == 'evaluate':
        return w.evaluate(payload['inputs']['snapshot_id'], root / 'registry.json', root, 'old',
                          payload['declaration'], request_id=request_id)
    if op == 'candidate':
        return w.build_candidate(payload['candidate_plan'], payload['inputs'], payload['approval'],
                                 request_id=request_id)
    return w.commit_change(payload['change_plan'], root / 'registry.json', root,
                           payload['switch_approval'], request_id=request_id)


def _visible(w):
    """Catalog visibility is the contract; unreferenced sealed files may remain."""
    with w._connect() as con:
        return {table: [tuple(r) for r in con.execute(f'SELECT * FROM {table} ORDER BY rowid')]
                for table in ['uploads', 'snapshots', 'reports', 'candidate_records', 'replay_heads']}


def _integrity(w):
    with w._connect() as con:
        assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    for rec in w.snapshots():
        w.read_snapshot(rec['id'])
    for rec in w.reports():
        w._bytes(w.report(rec['id'])['model'])
    with w._connect() as con:
        records = [dict(r) for r in con.execute('SELECT kind,id FROM candidate_records')]
    for rec in records:
        record = w._record(rec['kind'], rec['id'])
        for key in ['artifact', 'reference']:
            if key in record:
                w._bytes(record[key])
        for artifact in record.get('artifacts', {}).values():
            w._bytes(artifact)


CHILD = r'''
import json
import os
from pathlib import Path
import sys
import threading
from health_index.deploy import data_workspace as storage
from health_index.deploy.replay_workspace import ReplayWorkspace
from test_workspace_recovery import _operation

payload = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
phase, marker = sys.argv[2], Path(sys.argv[3])
w = ReplayWorkspace(payload['workspace'])
state = {'armed': False}

def pause():
    temporary = marker.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as out:
        json.dump({'phase': phase, 'pid': os.getpid()}, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(temporary, marker)
    threading.Event().wait(300)
    raise RuntimeError('parent failed to terminate child at checkpoint')

seal = w._seal
def sealed(content, suffix):
    result = seal(content, suffix)
    op = payload['operation']
    if op == 'upload' and suffix == '.csv':
        state['armed'] = True
    elif op in ('snapshot', 'folder_snapshot') and suffix == '.npz':  # D1（W1 §7）：資料版本的資料檔改成 .npz；WHY 不變（不得留下半套資料版本）
        state['armed'] = True
    elif suffix == '.json':
        record = json.loads(content)
        if ((op == 'snapshot' and 'columns' in record)
            or (op == 'evaluate' and record.get('request_id') == 'interrupted-request')
            or (op == 'candidate' and record.get('status') == 'candidate')
            or (op.startswith('binding') and record.get('action') == 'activate')):
            state['armed'] = True
    return result
w._seal = sealed

connect = storage.sqlite3.connect
class Connection:
    def __init__(self, raw, publishing):
        self.raw, self.publishing = raw, publishing
    @property
    def row_factory(self):
        return self.raw.row_factory
    @row_factory.setter
    def row_factory(self, value):
        self.raw.row_factory = value
    def __getattr__(self, name):
        return getattr(self.raw, name)
    def __enter__(self):
        self.raw.__enter__()
        return self
    def __exit__(self, *args):
        result = self.raw.__exit__(*args)
        if self.publishing and args[0] is None and phase == 'after':
            pause()
        return result
    def execute(self, sql, args=()):
        cursor = self.raw.execute(sql, args)
        op = payload['operation']
        target = ('INSERT OR REPLACE INTO replay_heads' if op.startswith('binding') else
                  'INSERT INTO candidate_records' if op == 'candidate' else
                  'INSERT INTO reports' if op == 'evaluate' else
                  'INSERT OR IGNORE INTO ' + ('uploads' if op == 'upload' else 'snapshots'))
        if self.publishing and phase == 'during' and sql.startswith(target):
            pause()
        return cursor

def hooked_connect(*args, **kwargs):
    publishing = state['armed']
    if publishing and phase == 'before':
        pause()
    state['armed'] = False
    return Connection(connect(*args, **kwargs), publishing)
storage.sqlite3.connect = hooked_connect
_operation(w, payload, 'interrupted-request')
raise RuntimeError('storage checkpoint was not reached')
'''


def _env():
    env = os.environ.copy()
    repo = Path(__file__).resolve().parents[1]
    env['PYTHONPATH'] = os.pathsep.join([str(repo / 'src'), str(repo), str(repo / 'tests'), env.get('PYTHONPATH', '')])
    return env


def _fresh_process_state(root):
    code = ('import json,sys; from pathlib import Path; '
            'from health_index.deploy.replay_workspace import ReplayWorkspace; '
            'from test_workspace_recovery import _integrity,_visible; '
            'r=Path(sys.argv[1]); w=ReplayWorkspace(r/"workspace"); _integrity(w); '
            'print(json.dumps(dict(visible=_visible(w),jobs=w.jobs(),'
            'current=w.current(r/"registry.json","P")),sort_keys=True))')
    completed = subprocess.run([sys.executable, '-c', code, str(root)], env=_env(),
                               capture_output=True, text=True, encoding='utf-8', timeout=60, check=True)
    return json.loads(completed.stdout)


def _kill_at_checkpoint(root, payload, phase):
    script = root / 'crash_worker.py'; script.write_text(CHILD, encoding='utf-8')
    config = root / 'crash_input.json'; config.write_text(json.dumps(payload), encoding='utf-8')
    marker = root / 'crash_checkpoint.json'
    process = subprocess.Popen([sys.executable, str(script), str(config), phase, str(marker)],
                               env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    def kill_tree():
        # Windows venv python.exe can be a launcher: the actual interpreter PID
        # differs, so kill its owned process tree rather than only the launcher.
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           capture_output=True, timeout=15, check=True)
        else:
            process.kill()
    try:
        deadline = time.monotonic() + 90
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        if not marker.exists():
            if process.poll() is None:
                kill_tree()
            out, err = process.communicate(timeout=15)
            pytest.fail(f'child did not reach {phase} checkpoint: {out!r}\n{err!r}')
        assert process.poll() is None, 'checkpoint must be held by a live process'
        checkpoint = json.loads(marker.read_text())
        assert checkpoint['phase'] == phase
        assert checkpoint['pid'] > 0
        kill_tree()
        process.communicate(timeout=15)
        assert process.returncode != 0, 'child must be terminated, not exit through cleanup'
    finally:
        if process.poll() is None:
            kill_tree(); process.communicate(timeout=15)


@pytest.mark.parametrize('phase', ['before', 'during', 'after'])
@pytest.mark.parametrize('operation', OPERATIONS)
def test_process_kill_never_publishes_partial_evidence_and_retry_is_explicit(ready, operation, phase):
    w, _, root, _, _ = ready
    payload = _payload(ready, operation)
    visible = _visible(w)
    old_head = w.head(root / 'registry.json', 'P')
    legacy = {p: p.read_bytes() for p in [root / 'registry.json', root / 'old.joblib']}
    _kill_at_checkpoint(root, payload, phase)
    fresh_state = _fresh_process_state(root)
    restarted = ReplayWorkspace(w.root)
    _integrity(restarted)
    assert fresh_state['visible'] == json.loads(json.dumps(_visible(restarted)))
    assert fresh_state['jobs'] == restarted.jobs()
    assert fresh_state['current'] == restarted.current(root / 'registry.json', 'P')
    jobs = {j['id']: j for j in restarted.jobs()}
    if phase != 'after':
        assert _visible(restarted) == visible
        assert restarted.head(root / 'registry.json', 'P') == old_head
        if operation not in ['upload', 'snapshot', 'folder_snapshot']:
            assert jobs['interrupted-request']['status'] == 'running'
            assert jobs['interrupted-request']['result_id'] is None
            with pytest.raises(ValueError, match='請求'):
                _operation(restarted, payload, 'interrupted-request')
        result = _operation(restarted, payload, 'fresh-retry')
        assert result['id']
    else:
        committed = _visible(restarted)
        result = _operation(restarted, payload, 'interrupted-request')
        assert _visible(restarted) == committed
        if operation not in ['upload', 'snapshot', 'folder_snapshot']:
            assert jobs['interrupted-request']['status'] == 'complete'
            assert jobs['interrupted-request']['result_id'] == result['id']
    if operation.startswith('binding'):
        current = restarted.current(root / 'registry.json', 'P')
        assert current['binding']['id'] == result['id']
        assert current['binding']['revision'] == (2 if old_head else 1)
        assert len(restarted.history(root / 'registry.json', 'P')) == (3 if old_head else 2)
    assert {p: p.read_bytes() for p in legacy} == legacy
    _integrity(restarted)


@pytest.mark.parametrize('operation', ['upload', 'snapshot', 'folder_snapshot', 'evaluate', 'candidate', 'binding_replace'])
@pytest.mark.parametrize('failure', [errno.ENOSPC, errno.EACCES], ids=['ENOSPC', 'PermissionError'])
@pytest.mark.parametrize('boundary', ['write', 'fsync', 'replace'])
def test_storage_error_has_no_partial_visibility_and_retry_recovers(ready, monkeypatch, operation, failure, boundary):
    w, _, root, _, _ = ready
    payload = _payload(ready, operation)
    visible = _visible(w); old_head = w.head(root / 'registry.json', 'P')
    legacy = {p: p.read_bytes() for p in [root / 'registry.json', root / 'old.joblib']}
    hits = []
    error_type = PermissionError if failure == errno.EACCES else OSError

    def fail(path):
        hits.append(str(path))
        raise error_type(failure, 'deterministic storage fault', str(path))

    real_open, real_replace, real_fsync, real_rename = Path.open, os.replace, os.fsync, os.rename
    class PartialWrite:
        def __init__(self, stream, path):
            self.stream, self.path = stream, path
        def __enter__(self):
            self.stream.__enter__(); return self
        def __exit__(self, *args):
            return self.stream.__exit__(*args)
        def write(self, data):
            self.stream.write(data[:max(1, len(data) // 2)])
            self.stream.flush()
            fail(self.path)

    def opening(path, *args, **kwargs):
        stream = real_open(path, *args, **kwargs)
        if boundary == 'write' and path.parent == w.root / 'artifacts' and path.suffix == '.tmp':
            return PartialWrite(stream, path)
        return stream

    def replacing(src, dst):
        if boundary == 'replace' and Path(src).parent == w.root / 'artifacts':
            fail(src)
        return real_replace(src, dst)

    def renaming(src, dst):
        # 2026-10-31 起 _seal 用 os.rename 把暫存檔換成正式檔名（不覆寫已封存的同名檔，修 Windows 並發匯入的競態），
        # 「最後一步失敗不留一半、不留暫存檔、重試能恢復」要在這一步照樣檢查，所以 replace 這一組的故障也放到 rename。
        if boundary == 'replace' and Path(src).parent == w.root / 'artifacts':
            fail(src)
        return real_rename(src, dst)

    def syncing(fd):
        if boundary == 'fsync':
            fail('artifact fsync')
        return real_fsync(fd)

    with monkeypatch.context() as patched:
        patched.setattr(Path, 'open', opening)
        patched.setattr(os, 'replace', replacing)
        patched.setattr(os, 'rename', renaming)
        patched.setattr(os, 'fsync', syncing)
        with pytest.raises(error_type) as caught:
            _operation(w, payload, 'storage-failure')
        assert caught.value.errno == failure
    assert hits, 'fault must occur at a real storage boundary'
    restarted = ReplayWorkspace(w.root)
    assert _visible(restarted) == visible
    assert restarted.head(root / 'registry.json', 'P') == old_head
    assert not list((w.root / 'artifacts').glob('*.tmp'))
    if operation not in ['upload', 'snapshot', 'folder_snapshot']:
        failed = next(j for j in restarted.jobs() if j['id'] == 'storage-failure')
        assert failed['status'] == 'failed' and failed['result_id'] is None
        assert 'deterministic storage fault' in failed['error']
    assert _operation(restarted, payload, 'fresh-after-storage-error')['id']
    assert {p: p.read_bytes() for p in legacy} == legacy
    _integrity(restarted)


def test_quiesced_full_backup_restores_every_evidence_kind_at_original_namespace(ready):
    w, validation_inputs, root, inputs, candidate = ready
    comparison = w.compare(candidate['id'])
    validation = w.validate(validation_inputs, registry_path=root / 'registry.json', models_dir=root)
    binding = apply(w, preview(w, validation, root), root)
    incidents = root / 'incidents.json'; incidents.write_text('[]', encoding='utf-8')
    expected = dict(visible=_visible(w), jobs=w.jobs(), report=w.report(inputs['report_id']),
                    candidate=w.candidate(candidate['id']), comparison=comparison, validation=validation,
                    current=w.current(root / 'registry.json', 'P'), history=w.history(root / 'registry.json', 'P'))
    snapshot, frame = w.read_snapshot(inputs['snapshot_id'])
    backup = root / 'quiesced_backup'; backup.mkdir()
    shutil.copytree(w.root, backup / 'workspace')
    for name in ['registry.json', 'old.joblib', 'incidents.json']:
        shutil.copy2(root / name, backup / name)
    artifacts = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (w.root / 'artifacts').iterdir()}
    # Move only files created by this pytest fixture; restoration happens to keep the
    # original registry path. Since 2026-10 P0-2 the path is only recorded: process
    # identity is process id + created_at, so a restore elsewhere also keeps the head.
    w.root.rename(root / 'displaced_workspace')
    for name in ['registry.json', 'old.joblib', 'incidents.json']:
        (root / name).rename(root / ('displaced_' + name))
    shutil.copytree(backup / 'workspace', w.root)
    for name in ['registry.json', 'old.joblib', 'incidents.json']:
        shutil.copy2(backup / name, root / name)
    restored = ReplayWorkspace(w.root)
    assert _visible(restored) == expected['visible']
    assert restored.jobs() == expected['jobs']
    assert restored.report(inputs['report_id']) == expected['report']
    assert restored.candidate(candidate['id']) == expected['candidate']
    assert restored.comparison(comparison['id']) == expected['comparison']
    assert restored.validation(validation['id']) == expected['validation']
    assert restored.current(root / 'registry.json', 'P') == expected['current']
    assert restored.history(root / 'registry.json', 'P') == expected['history']
    rec, recovered_frame = restored.read_snapshot(inputs['snapshot_id'])
    assert rec == snapshot
    pd.testing.assert_frame_equal(recovered_frame, frame)
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (w.root / 'artifacts').iterdir()} == artifacts
    assert incidents.read_bytes() == b'[]'
    _integrity(restored)
    # A fresh interpreter must independently reopen the same namespace and head.
    assert _fresh_process_state(root)['current'] == expected['current']
    # The restored head supports the same append-only rollback, without refitting.
    initial = restored.history(root / 'registry.json', 'P')[-1]
    rollback = restored.prepare_change(root / 'registry.json', root, rollback_id=initial['id'])
    # 2026-10 P0-10（期望值改變）：r0 的資料只到 2026-08-01、目前版本到 2026-09-01，回退會讓首頁資料時間倒退，
    # 必須明確勾選確認才能套用；這裡驗證的是還原後仍可回退，所以帶上確認。
    assert rollback['time_regression']['comparable'] is True
    back = restored.commit_change(rollback['id'], root / 'registry.json', root,
        dict(actor='engineer', note='offline evaluation only', confirmed=True, ack_time_regression=True))
    assert back['revision'] == binding['revision'] + 1
    assert restored.current(root / 'registry.json', 'P')['result']['points'][0]['health_index'] == .91


@pytest.mark.skipif(os.name != 'nt', reason='Windows read-only file attribute is a platform-specific storage check')
def test_actual_windows_readonly_catalog_fails_then_recovers_in_owned_temp_directory(ready):
    w, _, root, inputs, _ = ready
    before = _visible(w)
    original_mode = w.db.stat().st_mode
    try:
        os.chmod(w.db, stat.S_IREAD)
        with pytest.raises(Exception, match='readonly|read-only'):
            w.upload('readonly.csv', b'time,p\n2026-09-01T00:00:00Z,281\n')
    finally:
        os.chmod(w.db, original_mode)
    assert _visible(w) == before
    assert w.upload('readonly.csv', b'time,p\n2026-09-01T00:00:00Z,281\n')['id']
    assert w.read_snapshot(inputs['snapshot_id'])[0]['id'] == inputs['snapshot_id']
    _integrity(w)
