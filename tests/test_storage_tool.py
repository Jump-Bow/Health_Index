"""P0-4 WHY 測試：`python -m health_index.deploy.storage` 的 verify／backup／import-legacy／acknowledge。

工具碰的是使用者唯一的一份資料：驗不出損壞的備份要到真正需要時才會發現不能用；
匯入若會覆寫或刪除來源，就可能毀掉唯一副本。這些測試在工具「看起來成功、實際上不安全」時必須失敗。
"""
import hashlib
import json
import shutil
import socket
import zipfile
from pathlib import Path

import pytest

from test_replay_workspace import ready, case, preview, apply  # noqa: F401  (pytest fixtures)
from test_storage_safety import bound, _ctx, _overview  # noqa: F401
from health_index.deploy.replay_workspace import ReplayWorkspace


def _free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
    return port


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _tree(root):
    return {str(p.relative_to(root)): _sha(p) for p in Path(root).rglob('*') if p.is_file()}


def test_cli_verify_on_missing_paths_creates_nothing(tmp_path, capsys):
    """T10 WHY：打錯路徑時檢查指令不得在錯的位置建出空工作區。"""
    from health_index.deploy import storage
    m, d = tmp_path / 'no_models', tmp_path / 'no_workspace'
    code = storage.main(['verify', '--models-dir', str(m), '--data-dir', str(d)])
    out = capsys.readouterr().out
    assert code in (0, 1) and '[' in out
    assert not m.exists() and not d.exists()


def test_backup_then_restore_is_not_mistaken_for_missing_data(bound, tmp_path):
    """T18 WHY：新邏輯不得讓「照文件還原」被誤判成資料不見。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    _overview(root, w.root)
    ctx = _ctx(root, w.root)
    expected_history = w.history(root / 'registry.json', 'P')
    incidents = (root / 'incidents.json').read_bytes()
    out = tmp_path / 'backups'
    path = storage.backup(ctx, out, port=_free_port())
    assert path.exists() and path.parent == out and not list(out.glob('*.tmp'))
    shutil.rmtree(w.root)
    for p in list(root.iterdir()):
        if p.is_file(): p.unlink()
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name == 'backup_manifest.json': continue
            top, rel = name.split('/', 1)
            dest = (root if top == 'models' else w.root) / rel
            dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(z.read(name))
    restored = ReplayWorkspace(w.root)
    assert restored.head(root / 'registry.json', 'P')['revision'] == 1
    assert restored.history(root / 'registry.json', 'P') == expected_history
    restored.prepare_change(root / 'registry.json', root, rollback_id=expected_history[-1]['id'])
    assert (root / 'incidents.json').read_bytes() == incidents
    assert storage.inspect(ctx).codes == ['ok']


def _rewrite(src, dst, *, change=None, drop=None, add=None, raw_name=None):
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, 'w') as out:
        for name in z.namelist():
            if name == drop: continue
            data = z.read(name)
            if name == change: data = data + b' '
            out.writestr(name, data)
        if add: out.writestr(add, b'extra')
        if raw_name: out.writestr(raw_name, b'escape')


def test_verify_detects_tampering_and_zip_slip(bound, tmp_path):
    """T19 WHY：驗不出損壞的備份要到真正需要時才會發現不能用；惡意路徑不得寫出工作目錄。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    good = storage.backup(_ctx(root, w.root), tmp_path / 'bk', port=_free_port())
    code, lines = storage.verify(_ctx(tmp_path / 'x', tmp_path / 'y'), good)
    assert code == 0, lines
    for kw, culprit in [(dict(change='models/registry.json'), 'models/registry.json'),
                        (dict(drop='models/old.joblib'), 'models/old.joblib'),
                        (dict(add='models/extra.bin'), 'models/extra.bin')]:
        bad = tmp_path / f'bad_{culprit.replace("/", "_")}.zip'
        _rewrite(good, bad, **kw)
        code, lines = storage.verify(_ctx(tmp_path / 'x', tmp_path / 'y'), bad)
        assert code == 1 and any(culprit in line and line.startswith('[問題]') for line in lines), lines
    evil = tmp_path / 'evil' / 'evil.zip'; evil.parent.mkdir()
    _rewrite(good, evil, raw_name='../x')
    code, lines = storage.verify(_ctx(tmp_path / 'x', tmp_path / 'y'), evil)
    assert code == 1 and any('拒絕' in line for line in lines)
    assert not (tmp_path / 'x').exists() and not (tmp_path / 'evil' / 'x').exists()


def test_backup_refuses_running_app_and_aborts_on_change(bound, tmp_path, monkeypatch):
    """T20 WHY：程式執行中備份可能拿到半套資料；中止時不得留下半個 zip。"""
    w, root, r, b, _ = bound
    from health_index.deploy import storage
    ctx = _ctx(root, w.root)
    out = tmp_path / 'bk'
    listener = socket.socket(); listener.bind(('127.0.0.1', 0)); listener.listen(1)
    try:
        with pytest.raises(storage.StorageToolError, match='仍在執行'):
            storage.backup(ctx, out, port=listener.getsockname()[1])
    finally:
        listener.close()
    original = storage._zip_add
    def changing(zf, src, arcname):
        original(zf, src, arcname)
        if arcname == 'models/registry.json':
            (root / 'registry.json').write_text((root / 'registry.json').read_text(encoding='utf-8') + ' ', encoding='utf-8')
    monkeypatch.setattr(storage, '_zip_add', changing)
    with pytest.raises(storage.StorageToolError, match='變動'):
        storage.backup(ctx, out, port=_free_port())
    assert not out.exists() or not list(out.iterdir())


def _legacy_dir(tmp_path):
    src = tmp_path / 'old_models'; (src / 'batch_analyses').mkdir(parents=True)
    (src / 'registry.json').write_text(json.dumps(dict(processes=[dict(id='a', created_at='t', deleted=False)],
        models=[dict(id='a__v1', process_id='a', version=1, path='a__v1.joblib', deleted=False),
                dict(id='a__v2', process_id='a', version=2, path='a__v2.joblib', deleted=True)], audit=[])), encoding='utf-8')
    (src / 'a__v1.joblib').write_bytes(b'model-1')
    (src / 'b__v2.joblib').write_bytes(b'orphan')
    (src / 'incidents.json').write_text('[]', encoding='utf-8')
    (src / 'batch_analyses' / 'r.json').write_text('{"k":1}', encoding='utf-8')
    (src / 'storage_manifest.json').write_text('{}', encoding='utf-8')
    return src


def test_import_legacy_never_overwrites_or_changes_source(tmp_path, monkeypatch):
    """T21 WHY：使用者的唯一副本可能被毀；重跑要安全、衝突要停。"""
    from health_index.deploy import storage
    src = _legacy_dir(tmp_path)
    before = _tree(src)
    target = tmp_path / 'data_models'
    ctx = _ctx(target, tmp_path / 'ws')
    code, lines = storage.import_legacy(ctx, src)
    assert _tree(src) == before
    assert (target / 'a__v1.joblib').read_bytes() == b'model-1' and (target / 'batch_analyses' / 'r.json').exists()
    assert not (target / 'storage_manifest.json').exists() and (target / 'IMPORTED_FROM.json').exists()
    code, lines = storage.import_legacy(ctx, src)
    assert any('沒有複製任何檔案' in line for line in lines)
    (target / 'incidents.json').write_text('[{"changed": 1}]', encoding='utf-8')
    code, lines = storage.import_legacy(ctx, src)
    assert code == 1 and (target / 'incidents.json').read_text(encoding='utf-8') == '[{"changed": 1}]'
    other = tmp_path / 'other_target'; other.mkdir()
    (other / 'registry.json').write_text('{"processes": [], "models": [], "audit": []}', encoding='utf-8')
    code, lines = storage.import_legacy(_ctx(other, tmp_path / 'ws2'), src)
    assert code == 1 and sorted(p.name for p in other.iterdir()) == ['registry.json']
    batch_only = tmp_path / 'batch_only'; (batch_only / 'batch_analyses').mkdir(parents=True)
    (batch_only / 'batch_analyses' / 'z.json').write_text('{}', encoding='utf-8')
    t2 = tmp_path / 't2'
    storage.import_legacy(_ctx(t2, tmp_path / 'ws3'), batch_only)
    assert (t2 / 'batch_analyses' / 'z.json').exists()
    t3 = tmp_path / 't3'
    real = storage._copy_new
    def racing(source, dest):
        if dest.name == 'a__v1.joblib':
            dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(b'appeared later')
        return real(source, dest)
    monkeypatch.setattr(storage, '_copy_new', racing)
    code, lines = storage.import_legacy(_ctx(t3, tmp_path / 'ws4'), src)
    assert code == 1 and (t3 / 'a__v1.joblib').read_bytes() == b'appeared later'
    assert _tree(src) == before


def test_import_legacy_conflict_copies_nothing_so_registry_never_points_at_other_models(tmp_path, monkeypatch):
    """WHY：目標沒有 registry.json、但有同名內容不同的模型檔時，若先複製 registry 再回報衝突，
    目標的登錄就會指向「別人的」模型（看起來匯入成功、實際上評分用錯模型）。任何衝突必須一個檔都不複製；
    執行中才出現的衝突（競態）也不得落地 registry.json。"""
    from health_index.deploy import storage
    src = _legacy_dir(tmp_path)
    before = _tree(src)
    target = tmp_path / 'target'; target.mkdir()
    (target / 'a__v1.joblib').write_bytes(b'someone else model')
    code, lines = storage.import_legacy(_ctx(target, tmp_path / 'ws'), src, dry_run=True)
    assert code == 1 and any('不會複製任何檔案' in line for line in lines), lines
    assert any('將複製 0 個' in line for line in lines), lines  # 試算摘要不得與「不會複製」自相矛盾
    code, lines = storage.import_legacy(_ctx(target, tmp_path / 'ws'), src)
    assert code == 1
    assert any(line.startswith('[問題]') and 'a__v1.joblib' in line for line in lines), lines
    assert _tree(target) == {'a__v1.joblib': _sha(target / 'a__v1.joblib')}  # 只剩原本那個檔，內容不變
    assert (target / 'a__v1.joblib').read_bytes() == b'someone else model'
    assert _tree(src) == before
    t2 = tmp_path / 't2'
    real = storage._copy_new
    def racing(source, dest):
        if dest.name == 'a__v1.joblib':
            dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(b'appeared later')
        return real(source, dest)
    monkeypatch.setattr(storage, '_copy_new', racing)
    code, lines = storage.import_legacy(_ctx(t2, tmp_path / 'ws2'), src)
    assert code == 1 and not (t2 / 'registry.json').exists()
    assert not (t2 / 'IMPORTED_FROM.json').exists()


def test_missing_and_orphan_model_files_are_listed_not_fabricated(tmp_path):
    """T22 WHY（Rule 12）：默默略過會讓使用者以為資料完整；也不得補造假檔。"""
    from health_index.deploy import storage
    src = _legacy_dir(tmp_path)
    code, lines = storage.verify(_ctx(src, tmp_path / 'ws'))
    text = '\n'.join(lines)
    assert 'a__v2.joblib' in text and 'b__v2.joblib' in text
    assert not (src / 'a__v2.joblib').exists()
    target = tmp_path / 'target'
    code, lines = storage.import_legacy(_ctx(target, tmp_path / 'ws2'), src)
    text = '\n'.join(lines)
    assert 'a__v2.joblib' in text and 'b__v2.joblib' in text
    assert not (target / 'a__v2.joblib').exists()
