"""WHY: changing the displayed baseline must not rewrite evidence or certify unknown performance."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import numpy as np
import pandas as pd

from test_candidate_workspace import case, APPROVAL
from health_index.health import HealthIndex
from health_index.deploy.replay_workspace import ReplayWorkspace


@pytest.fixture
def ready(case, monkeypatch):
    old, frame, imported, root = case
    inputs = imported()
    registry = root / 'registry.json'
    content = json.loads(registry.read_text())
    content['processes'][0].update(created_at='fixture-process', deleted=False, dataset='fixture', area='test')
    registry.write_text(json.dumps(content))
    w = ReplayWorkspace(old.root)
    c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    v = dict(source='candidate:' + c['id'], snapshot_id=inputs['snapshot_id'],
        start=inputs['compare_start'], end=inputs['compare_end'], feature_map={s: s for s in ['p', 't', 'f']},
        actor='engineer', note='mapping checked', confirmed=True)
    monkeypatch.setattr('health_index.deploy.demo.score_timeline', lambda *a, **kw: dict(
        all_points=[dict(health_index=.91, raw_alarm=False, persisted_alarm=False, status='ok',
            reasons=[], start=0, end=20, ts='2026-08-01T00:00:00Z', evaluated_at='2026-08-01T00:19:00Z')], window=20))
    return w, v, root, inputs, c


def preview(w, report, root, role='candidate'):
    return w.prepare_change(root / 'registry.json', root, validation_id=report['id'], role=role)


def apply(w, p, root, key=None):
    return w.commit_change(p['id'], root / 'registry.json', root,
        dict(actor='engineer', note='offline evaluation only', confirmed=True), request_id=key)


def test_validate_and_reopen_do_not_fit_or_claim_real_acceptance(ready, monkeypatch):
    w, inputs, root, _, _ = ready
    monkeypatch.setattr(HealthIndex, 'fit', lambda *a, **kw: pytest.fail('validation must not fit'))
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r['summary']['common_valid_windows'] == 5
    assert r['technical_ready'] is True
    assert r['performance'] == dict(status='unknown', fpr=None, recall=None, early_warning=None, reentry=None)
    assert r['independence']['status'] == 'unconfirmed'
    assert ReplayWorkspace(w.root).validation(r['id']) == r
    b = apply(w, preview(w, r, root), root)
    assert b['revision'] == 1
    assert w.current(root / 'registry.json', 'P')['result'] == r['results']['candidate']


def test_renamed_copy_of_training_is_not_independent(ready):
    w, inputs, root, original, _ = ready
    r = w.validate({**inputs, 'start': original['train_start'], 'end': original['train_end']}, registry_path=root / 'registry.json', models_dir=root)
    assert r['independence']['time_overlap_rows'] == 120
    assert r['independence']['identical_training_rows'] == 120
    assert r['independence']['status'] == 'training_overlap'
    assert r['performance']['status'] == 'unknown'


def test_activation_rollback_are_atomic_idempotent_and_do_not_modify_legacy(ready):
    w, inputs, root, _, _ = ready
    before = {p: p.read_bytes() for p in [root / 'registry.json', root / 'old.joblib']}
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root); p = preview(w, r, root)
    b = apply(w, p, root, 'activate-once')
    assert apply(w, p, root, 'activate-once') == b
    with pytest.raises(ValueError, match='版本|重新'):
        apply(w, p, root)
    original = w.history(root / 'registry.json', 'P')[-1]
    assert original['revision'] == 0
    rp = w.prepare_change(root / 'registry.json', root, rollback_id=original['id'])
    back = apply(w, rp, root)
    assert back['revision'] == 2 and back['action'] == 'rollback'
    assert w.current(root / 'registry.json', 'P')['result']['points'][0]['health_index'] == .91
    assert all(p.read_bytes() == data for p, data in before.items())


def test_source_only_change_and_concurrent_commit_have_one_winner(ready):
    w, inputs, root, original, _ = ready
    r = w.validate({**inputs, 'source': 'report:' + original['report_id']}, registry_path=root / 'registry.json', models_dir=root)
    assert set(r['results']) == {'reference'}
    p = preview(w, r, root, role='reference')
    def run(i):
        try: return apply(ReplayWorkspace(w.root), p, root, 'race-' + str(i))['revision']
        except ValueError: return 'stale'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(map(str, pool.map(run, range(2)))) == ['1', 'stale']


def test_corruption_cannot_fall_back_to_old_green_result(ready):
    w, inputs, root, _, c = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root); p = preview(w, r, root)
    apply(w, p, root)
    (w.root / c['artifact']['path']).write_bytes(b'broken')
    with pytest.raises(ValueError, match='完整性|摘要'):
        w.current(root / 'registry.json', 'P')
    assert w.head(root / 'registry.json', 'P')['revision'] == 1


def test_registry_reuse_and_missing_files_do_not_rebind(ready):
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root); apply(w, preview(w, r, root), root)
    path = root / 'registry.json'; content = json.loads(path.read_text())
    content['processes'][0]['created_at'] = 'different-process'
    path.write_text(json.dumps(content))
    with pytest.raises(ValueError, match='身分|重建'):
        w.current(path, 'P')
    path.write_text('broken')
    with pytest.raises(ValueError, match='登錄'):
        w.current(path, 'P')


def test_failed_commit_keeps_previous_head(ready, monkeypatch):
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root); apply(w, preview(w, r, root), root)
    p = preview(w, r, root, role='reference')
    monkeypatch.setattr(w, '_seal', lambda *a, **kw: (_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(OSError, match='disk full'): apply(w, p, root)
    assert w.head(root / 'registry.json', 'P')['revision'] == 1


def test_first_activation_rejects_recreated_process_or_another_registry(ready):
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    other = root / 'other.json'; other.write_bytes((root / 'registry.json').read_bytes())
    # 2026-10 P0-2（待使用者裁決 Q3）：身分＝製程代號＋建立時間，不看路徑；系統無法區分「搬家」與「複製」，
    # 所以同一份登錄的位元組複本可沿用同一份驗證報告（原斷言為「另一路徑的複本被拒」）。
    w.prepare_change(other, root, validation_id=r['id'])
    content = json.loads((root / 'registry.json').read_text())
    content['processes'][0]['created_at'] = 'new-incarnation'
    (root / 'registry.json').write_text(json.dumps(content))
    with pytest.raises(ValueError, match='身分'):
        preview(w, r, root)
    assert w.head(root / 'registry.json', 'P') is None


def test_equal_window_values_with_different_provenance_are_comparable(ready, monkeypatch):
    w, inputs, root, _, c = ready
    original = w._model
    def legacy(artifact):
        model = original(artifact)
        if artifact['sha256'] == c['plan']['reference']['sha256']: model.window = None
        return model
    monkeypatch.setattr(w, '_model', legacy)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r['technical_ready'] and r['summary']['common_valid_windows'] == 5


def test_another_snapshot_and_renamed_training_values_keep_honest_provenance(ready):
    w, inputs, root, _, c = ready
    rec, frame = w.read_snapshot(inputs['snapshot_id'])
    # A new file, later clocks and new row IDs do not make copied X independent.
    raw = pd.DataFrame({f'new_{col}': frame[col].iloc[:120].to_numpy() for col in ['p', 't', 'f']})
    raw['time'] = pd.date_range('2026-10-01', periods=120, freq='min', tz='UTC')
    spec = dict(timestamp='time', timezone='UTC', machine='M1', product='A', mode='steady',
        features=['new_p', 'new_t', 'new_f'], units={f'new_{s}': 'unitless' for s in ['p', 't', 'f']}, sample_seconds=60)
    up = w.upload('later.csv', raw.to_csv(index=False).encode()); snap = w.create_snapshot(up['id'], spec)
    report = w.validate({**inputs, 'snapshot_id': snap['id'], 'start': raw.time.iloc[0].isoformat(),
        'end': raw.time.iloc[-1].isoformat(), 'feature_map': {s: f'new_{s}' for s in ['p', 't', 'f']}},
        registry_path=root / 'registry.json', models_dir=root)
    assert report['independence']['time_overlap_rows'] == 0
    assert report['independence']['identical_training_rows'] == 120
    assert report['performance']['fpr'] is None


def test_unavailable_windows_block_use_and_preserve_report(ready, monkeypatch):
    import health_index.deploy.replay_workspace as service
    w, inputs, root, _, _ = ready
    score = service.score_snapshot
    def unavailable(*args, **kwargs):  # 2026-10：score_snapshot 多了關鍵字參數 stop_gap_minutes（判斷規則設定），照樣轉交
        r = score(*args, **kwargs); r['points'][0]['raw_alarm'] = None; r['unavailable_windows'] += 1
        return r
    monkeypatch.setattr(service, 'score_snapshot', unavailable)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert not r['technical_ready']
    with pytest.raises(ValueError, match='工程檢查'):
        preview(w, r, root)
    assert w.validation(r['id'])['performance']['status'] == 'unknown'


def test_home_fleet_exports_and_stale_legacy_routes_share_frozen_evidence(ready, monkeypatch):
    from health_index.deploy import demo
    from frontend import fleet, demo_app as ui
    from frontend.replay_workspace import csv_report
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    b = apply(w, preview(w, r, root), root)
    incidents = root / 'incidents.json'; incidents.write_text('[]')
    before = incidents.read_bytes()
    def forbidden(*a, **kw): pytest.fail('a bound view must not read/replay the legacy adapter')
    monkeypatch.setattr(demo, 'score_timeline', forbidden)
    monkeypatch.setattr(demo, '_score_current', forbidden)
    monkeypatch.setattr(ui, '_REGISTRY', str(root / 'registry.json'))
    monkeypatch.setattr(ui, '_MODELS_DIR', str(root))
    monkeypatch.setattr(ui, '_DATA_DIR', str(w.root))
    monkeypatch.setattr(ui, '_INCIDENTS', str(incidents))
    overview = demo.assets_overview(str(root / 'registry.json'), str(root), workspace_dir=w.root)
    assert overview['assets'][0]['workspace_report_id'] == r['id']
    assert overview['assets'][0]['health'] == r['results']['candidate']['points'][-1]['health_index']
    detail = fleet.line_detail_data(str(root / 'registry.json'), str(root), str(incidents), 'P', workspace_dir=w.root)
    assert detail['workspace_view']['result'] == r['results']['candidate']
    context = dict(process_id='P', dataset='no-longer-used', bundle_path='not-used')
    displayed = ui._run('results', context, 'ignored', 100)
    assert r['id'] in str(displayed[0])
    apply(w, preview(w, r, root, role='reference'), root)
    assert ui._dl_timeline(1, context, displayed[3])[0]['content'] == csv_report({**r, 'results': dict(candidate=r['results']['candidate'])})
    assert incidents.read_bytes() == before
    assert w.head(root / 'registry.json', 'P')['binding_id'] != b['id']


def test_activation_during_legacy_detail_prevents_late_incident(ready, monkeypatch):
    from frontend import demo_app as ui
    from health_index.deploy import demo
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    plan = preview(w, r, root)
    monkeypatch.setattr(ui, '_REGISTRY', str(root / 'registry.json'))
    monkeypatch.setattr(ui, '_DATA_DIR', str(w.root))
    monkeypatch.setattr(ui, '_INCIDENTS', str(root / 'incidents.json'))
    point = dict(start=0, end=20, health_index=.1, confidence=.2, raw_alarm=True, persisted_alarm=True, evidence_id='old')
    monkeypatch.setattr(demo, 'score_timeline', lambda *a, **kw: dict(points=[point], all_points=[point]))
    def detail(*a, **kw):
        apply(w, plan, root)
        return dict(rbc_ranking=[], layers={})
    monkeypatch.setattr(demo, 'window_detail', detail)
    monkeypatch.setattr(demo, 'tag_map_for', lambda *a: {})
    result = ui._run('results', dict(process_id='P', dataset='fixture', bundle_path='ignored'), 'ignored', 20)
    assert result[3]['binding_id'] == w.head(root / 'registry.json', 'P')['binding_id']
    assert not (root / 'incidents.json').exists()


def test_capture_legacy_keeps_timeline_segments(ready, monkeypatch):
    """WHY（2026-10 P0-8）：段號被覆寫成 0 時，工作區圖會把被拿掉的產品 B 前後的 A 連成一條線。"""
    w, _, root, _, _ = ready
    pts = [dict(health_index=.9, raw_alarm=False, persisted_alarm=False, status='healthy', reasons=[], start=s, end=s + 20,
                ts=f'2026-08-01T00:{s // 20:02d}:00Z', evaluated_at='2026-08-01T00:19:00Z', segment=seg)
           for s, seg in ((0, 0), (20, 0), (60, 2))]
    monkeypatch.setattr('health_index.deploy.demo.score_timeline', lambda *a, **kw: dict(all_points=pts, window=20))
    ref = w._capture_legacy(root / 'registry.json', root, 'P')
    sealed = w._record('baseline', ref['id'])['results']['reference']['points']
    assert [p['segment'] for p in sealed] == [0, 0, 2]


def test_bound_line_carries_pending_flag(tmp_path, monkeypatch):
    """WHY（使用者裁決 2）：工作區綁定線的首頁燈同樣是持續口徑；最後一段單次超標要帶 pending，不能只顯示綠燈。"""
    w = ReplayWorkspace(tmp_path / 'ws')
    last = dict(health_index=.4, raw_alarm=True, persisted_alarm=False, reasons=[], end_timestamp='2026-08-01T01:00:00Z')
    monkeypatch.setattr(w, 'head', lambda registry, pid: dict(binding_id='b', revision=1))
    monkeypatch.setattr(w, 'current', lambda registry, pid: dict(report=dict(title='t', id='r'), result=dict(points=[last])))
    a = w.asset('reg', 'P')
    assert a['status'] == 'healthy' and a['pending'] is True and a['evidence_time'] == '2026-08-01T01:00:00Z'


def test_capture_legacy_names_stop_gap_conflict(ready, monkeypatch):
    """WHY（驗證者 8142 回報）：停機門檻不大於資料取樣間隔時，原版本一窗都評不了；不能只說「沒有可封存的評分結果」，
    要講明真正原因（門檻設定），人員才知道去判斷規則設定調高門檻。"""
    w, _, root, _, _ = ready
    why = '停機門檻（30 分鐘）不大於這份資料的取樣間隔（60 分鐘）'
    monkeypatch.setattr('health_index.deploy.demo.score_timeline', lambda *a, **kw: dict(
        all_points=[], window=20, stop_gap_conflict=dict(sample_seconds=3600, message=why)))
    with pytest.raises(ValueError, match=r'停機門檻（30 分鐘）不大於'):
        w._capture_legacy(root / 'registry.json', root, 'P')


def test_validate_accepts_different_fwer_and_flags_it(ready, monkeypatch):
    """T7-7（驗證那一半）WHY：工程驗證同樣不能因兩版加強檢查設定不同就拒絕，但報告要醒目標示；窗長不同仍拒絕。"""
    import health_index.deploy.replay_workspace as service
    from frontend.replay_workspace import report_view
    w, inputs, root, _, c = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r['settings_diff'] == {'compute_fwer': {'reference': False, 'candidate': True}}
    assert '兩版加強檢查設定不同' in str(report_view(r))
    assert r['calibration']['candidate']['fwer_rule']['enabled'] is True
    real = service.score_snapshot

    def other_window(bundle, *a, **k):
        result = real(bundle, *a, **k)
        if bundle.compute_fwer:
            result['settings'] = {**result['settings'], 'window': 30}
        return result
    monkeypatch.setattr(service, 'score_snapshot', other_window)
    with pytest.raises(ValueError, match='設定不同.*window'):
        w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)


def test_validation_report_names_who_lowered_fwer_cap(ready, monkeypatch):
    """Q3（使用者裁決）WHY：工程驗證報告同樣要寫出「因計算上限被調低而關閉」的修改人與時間（取自候選模型保存的
    設定快照），不能寫成「修改人未記錄」。這條測試在驗證報告沒有傳入設定快照時必須失敗。"""
    from health_index.deploy import fwer_rule, policy
    from frontend.replay_workspace import report_view
    w, v, root, inputs, _ = ready
    policy.update(w.root, 'fwer_max_seconds_per_window', 0.5, by='李工程師', reason='測試：排程太慢',
                  at='2026-10-02T09:00:00+00:00')
    monkeypatch.setattr(fwer_rule, '_time_once', lambda *a, **k: 0.6)
    c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    assert c['calibration']['fwer_rule']['reason_code'] == 'iid_slow'
    r = w.validate({**v, 'source': 'candidate:' + c['id']}, registry_path=root / 'registry.json', models_dir=root)
    text = str(report_view(r))
    assert '計算上限被調低' in text and '李工程師' in text and '2026-10-02T09:00:00+00:00' in text
    assert '修改人未記錄' not in text

