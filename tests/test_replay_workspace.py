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
    """WHY（2026-10 P0-10，期望值改變）：原本拿候選的訓練段驗證只會得到一份標「training_overlap」的報告，之後照樣能
    套用到首頁（FX3：用訓練資料驗證自己也能啟用）。新規則在評分之前就擋下，而且不留下任何驗證報告。"""
    w, inputs, root, original, _ = ready
    with pytest.raises(ValueError, match='重疊'):
        w.validate({**inputs, 'start': original['train_start'], 'end': original['train_end']},
                   registry_path=root / 'registry.json', models_dir=root)
    assert not w.validations()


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
    # 2026-10 P0-10（期望值改變）：r0 的資料只到 2026-08-01，r1 到 2026-09-01；回退會讓首頁資料時間倒退，
    # 必須明確勾選確認才能套用（不勾時拋錯，見 test_time_regression_needs_explicit_ack）。
    assert rp['time_regression']['seconds'] > 0
    back = w.commit_change(rp['id'], root / 'registry.json', root,
        dict(actor='engineer', note='offline evaluation only', confirmed=True, ack_time_regression=True))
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


def _later_snapshot(w, values, start='2026-10-01'):
    """另一份資料（新檔名、較晚的時間、新列號）；欄名改成 new_*，回傳 (snapshot, raw)。"""
    raw = pd.DataFrame({f'new_{col}': values[:, i] for i, col in enumerate(['p', 't', 'f'])})
    raw['time'] = pd.date_range(start, periods=len(raw), freq='min', tz='UTC')
    spec = dict(timestamp='time', timezone='UTC', machine='M1', product='A', mode='steady',
        features=['new_p', 'new_t', 'new_f'], units={f'new_{s}': 'unitless' for s in ['p', 't', 'f']}, sample_seconds=60)
    up = w.upload('later.csv', raw.to_csv(index=False).encode())
    return w.create_snapshot(up['id'], spec), raw


def _later_inputs(inputs, snap, raw):
    return {**inputs, 'snapshot_id': snap['id'], 'start': raw.time.iloc[0].isoformat(), 'end': raw.time.iloc[-1].isoformat(),
            'feature_map': {s: f'new_{s}' for s in ['p', 't', 'f']}}


def test_another_snapshot_and_renamed_training_values_keep_honest_provenance(ready):
    """WHY（2026-10 P0-10，期望值改變）：原本另一份檔案、較晚時鐘、但 X 是候選訓練段 120 列原封不動的複本，只在報告
    記 identical_training_rows=120，之後照樣能套用。連續 120 列（≥ 一段 20 列）完全相同，幾乎只可能是同一批資料重新
    匯入，新規則直接擋下；零散相同列不擋的情況見 test_validation_overlapping_training_is_blocked。"""
    w, inputs, root, _, c = ready
    rec, frame = w.read_snapshot(inputs['snapshot_id'])
    # A new file, later clocks and new row IDs do not make copied X independent.
    snap, raw = _later_snapshot(w, frame[['p', 't', 'f']].iloc[:120].to_numpy())
    with pytest.raises(ValueError, match='同一批'):
        w.validate(_later_inputs(inputs, snap, raw), registry_path=root / 'registry.json', models_dir=root)


def test_unavailable_windows_are_excluded_and_disclosed_not_blocking(ready, monkeypatch):
    """WHY（使用者裁決 2026-10-07 第四步 Q2「放寬」，期望值改變；原名 test_unavailable_windows_block_use_and_preserve_report）：
    原本只要有一段無法判讀（儀表斷線、空白等），整份驗證就不能套用；長期歷史資料幾乎必有零星斷線，等於「誠實的資料
    永遠過不了」。新規則：無法判讀的時段另外計算、不進比較分母，畫面用橘色寫出排除了幾段與原因；可判讀的共同時段
    仍須 ≥ max(1, 目前驗收最少時段數)。這條測試在「有一段無法判讀就整份擋下」或「排除了卻沒有揭露」時都必須失敗。"""
    import health_index.deploy.replay_workspace as service
    from health_index.deploy import policy
    from frontend.replay_workspace import report_view
    w, inputs, root, _, _ = ready
    score = service.score_snapshot
    def unavailable(*args, **kwargs):  # 2026-10：score_snapshot 多了關鍵字參數 stop_gap_minutes（判斷規則設定），照樣轉交
        r = score(*args, **kwargs)
        r['points'][0].update(raw_alarm=None, persisted_alarm=False, health_index=None, status='unavailable',
                              reasons=['nonfinite_input'])
        r['unavailable_windows'] += 1
        return r
    monkeypatch.setattr(service, 'score_snapshot', unavailable)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r['summary']['common_valid_windows'] == 4 and r['summary']['unavailable_or_degraded_windows'] == 1
    assert r['technical_ready'] is True
    excluded = next(c for c in r['checks'] if c['code'] == 'unreadable_excluded')
    assert excluded['ok'] is True and excluded['warn'] is True and excluded['count'] == 1
    assert '排除 1 段' in excluded['text'] and '資料有空白或無效值' in excluded['text']
    view = str(report_view(r))
    assert '排除 1 段' in view and '#c2410c' in view  # 橘色標出
    preview(w, r, root)  # 可以套用
    assert w.validation(r['id'])['performance']['status'] == 'unknown'
    # 可判讀的共同時段不足目前設定 → 不能套用，錯誤訊息列出未通過的檢查（不是通用句）
    policy.update(w.root, 'acceptance_min_windows', 5, by='王工程師', reason='測試：至少 5 段')
    r2 = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r2['technical_ready'] is False
    with pytest.raises(ValueError, match='至少要 5 段.*只有 4 段'):
        preview(w, r2, root)


def test_all_windows_unreadable_cannot_be_used(ready, monkeypatch):
    """WHY（Q2 放寬的下界）：放寬只排除無法判讀的時段；一段都判讀不了時沒有任何證據，仍不能套用。"""
    import health_index.deploy.replay_workspace as service
    w, inputs, root, _, _ = ready
    score = service.score_snapshot
    def unavailable(*args, **kwargs):
        r = score(*args, **kwargs)
        for p in r['points']:
            p.update(raw_alarm=None, persisted_alarm=False, health_index=None, status='unavailable', reasons=['nonfinite_input'])
        return r
    monkeypatch.setattr(service, 'score_snapshot', unavailable)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r['technical_ready'] is False and r['summary']['common_valid_windows'] == 0
    with pytest.raises(ValueError, match='可判讀的共同時段'):
        preview(w, r, root)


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
    """WHY（2026-10 P0-8）：段號被覆寫成 0 時，工作區圖會把被拿掉的產品 B 前後的 A 連成一條線。
    T-R6c WHY（P1-6 A1，設計 §4.7、§8.6）：時間線的每個點從 A1 起帶「換線回來」的判定（reentry*）；原樣封存會讓不可改
    的封存報告帶上判定，與「D6 套用線不判定（封存報告沒有記錄換產品或停機的原因）」矛盾 → 封存前剔除。"""
    w, _, root, _, _ = ready
    marks = (('residual', '還留著偏移', 'start', '由 B 換回 A 00:20'), ('residual', '還留著偏移', 'period', None),
             (None, None, None, None))
    pts = [dict(health_index=.9, raw_alarm=False, persisted_alarm=False, status='healthy', reasons=[], start=s, end=s + 20,
                ts=f'2026-08-01T00:{s // 20:02d}:00Z', evaluated_at='2026-08-01T00:19:00Z', segment=seg,
                **dict(zip(('reentry', 'reentry_zh', 'reentry_mark', 'reentry_mark_text'), mk)))
           for (s, seg), mk in zip(((0, 0), (20, 0), (60, 2)), marks)]
    monkeypatch.setattr('health_index.deploy.demo.score_timeline', lambda *a, **kw: dict(all_points=pts, window=20))
    ref = w._capture_legacy(root / 'registry.json', root, 'P')
    sealed = w._record('baseline', ref['id'])['results']['reference']['points']
    assert [p['segment'] for p in sealed] == [0, 0, 2]
    assert not [k for p in sealed for k in p if k.startswith('reentry')]
    assert {p['region'] for p in sealed} == {'unknown'}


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



# ---------------- 2026-10 3d（P0-10）資料管理驗證 ----------------

def test_validation_overlapping_training_is_blocked(ready):
    """T10-1 WHY（FX3）：拿候選的訓練段驗證自己，照樣能啟用。時間重疊、或另一份資料連續 ≥ 一段與訓練數值完全相同
    （同一批資料重新匯入）都要在評分前擋下；但量化或卡值的感測器在長期資料中偶然出現零散相同列很常見，用總數擋會
    誤擋，所以零散相同列（最長連續 < 一段）只標註、不擋。"""
    w, inputs, root, original, c = ready
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    # ① 時間重疊（只重疊 1 列也擋），訊息寫出重疊列數與可以改從哪裡開始
    with pytest.raises(ValueError, match=r'時間上重疊 1 列.*請把開始時間設在') as err:
        w.validate({**inputs, 'start': frame.timestamp.iloc[119].isoformat()}, registry_path=root / 'registry.json', models_dir=root)
    assert '不能拿訓練資料驗證自己' in str(err.value)
    # ② 另一份資料：連續 20 列（＝一段）與訓練相同 → 擋
    rng = np.random.default_rng(7)
    copied = rng.normal(size=(100, 3)); copied[30:50] = frame[['p', 't', 'f']].iloc[10:30].to_numpy()
    snap, raw = _later_snapshot(w, copied)
    with pytest.raises(ValueError, match=r'連續 20 列.*同一批'):
        w.validate(_later_inputs(inputs, snap, raw), registry_path=root / 'registry.json', models_dir=root)
    # ③ 零散相同列共 40 列（≥ 一段）但最長連續只有 1 列 → 不擋、標註
    scattered = rng.normal(size=(100, 3)); scattered[0:80:2] = frame[['p', 't', 'f']].iloc[:40].to_numpy()
    snap, raw = _later_snapshot(w, scattered, start='2026-10-02')
    r = w.validate(_later_inputs(inputs, snap, raw), registry_path=root / 'registry.json', models_dir=root)
    assert r['independence']['identical_training_rows'] == 40
    assert r['independence']['identical_training_run_max'] == 1
    assert r['independence']['time_overlap_rows'] == 0
    note = next(c for c in r['checks'] if c['code'] == 'training_identical_rows')
    assert note['ok'] is True and note['warn'] is True and '40 列' in note['text']
    assert r['technical_ready'] is True
    preview(w, r, root)


def test_validation_requires_current_min_windows(ready):
    """T10-2 WHY（FX3_verify）：只有 1 窗的驗證也能套用到首頁。資料管理驗證要求可判讀的共同時段 ≥ max(1, 目前
    「驗收最少時段數」)；這個設定是「啟用當下判斷」（第三步 §2.3），所以套用前要用目前的值重查，不用報告當時的值。"""
    from health_index.deploy import policy
    from frontend.replay_workspace import report_view
    w, inputs, root, _, _ = ready
    policy.update(w.root, 'acceptance_min_windows', 10, by='王工程師', reason='測試：至少 10 段')
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert r['summary']['common_valid_windows'] == 5 and r['min_windows'] == 10
    assert r['technical_ready'] is False
    check = next(c for c in r['checks'] if c['code'] == 'min_windows')
    assert check['ok'] is False and '至少要 10 段' in check['text'] and '只有 5 段' in check['text']
    assert '至少要 10 段' in str(report_view(r))
    with pytest.raises(ValueError, match='至少要 10 段'):
        preview(w, r, root)
    policy.update(w.root, 'acceptance_min_windows', 5, by='王工程師', reason='測試：改回 5 段')
    preview(w, r, root)  # 依目前設定（5 段）判斷，同一份報告可以套用


def _end_of(report, role='candidate'):
    return report['results'][role]['points'][-1]['end_timestamp']


def test_time_regression_needs_explicit_ack(ready):
    """T10-5 WHY：套用較早的資料會讓首頁資料時間倒退，較晚時段已出現的告警（偏移）會從首頁消失、卻沒有人注意到。
    倒退時預覽要列出前後時間，沒有明確勾選確認就不能套用（回退同樣適用）。"""
    w, inputs, root, _, _ = ready
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    full = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    p1 = preview(w, full, root)
    assert p1['time_regression'] is None  # 原登錄版本只到 2026-08-01 → 往後，不是倒退
    apply(w, p1, root)
    short = w.validate({**inputs, 'end': frame.timestamp.iloc[199].isoformat()}, registry_path=root / 'registry.json', models_dir=root)
    p2 = preview(w, short, root)
    tr = p2['time_regression']
    assert tr['comparable'] is True and tr['current_end'] == _end_of(full) and tr['new_end'] == _end_of(short)
    assert tr['seconds'] == 40 * 60
    with pytest.raises(ValueError, match='倒退'):
        apply(w, p2, root)
    assert w.head(root / 'registry.json', 'P')['revision'] == 1
    b = w.commit_change(p2['id'], root / 'registry.json', root,
        dict(actor='engineer', note='use the earlier range', confirmed=True, ack_time_regression=True))
    assert b['revision'] == 2 and b['approval']['ack_time_regression'] is True
    # 回退到 r1（較晚）不是倒退；回退到 r0（2026-08-01）是倒退
    history = w.history(root / 'registry.json', 'P')
    assert w.prepare_change(root / 'registry.json', root, rollback_id=history[1]['id'])['time_regression'] is None
    back = w.prepare_change(root / 'registry.json', root, rollback_id=history[-1]['id'])
    assert back['time_regression']['seconds'] > 0
    with pytest.raises(ValueError, match='倒退'):
        apply(w, back, root)


def test_time_regression_without_timezone_is_only_disclosed(ready, monkeypatch):
    """WHY：其中一邊的資料時間沒有時區時無法比較；不能硬比（會誤判），只在預覽請人自行核對。

    期望值改變（2026-10-07 P0 收尾，使用者裁決「時間倒退須確認，回退同樣適用」）：原本無法比較時「只提示、不擋」，
    最終驗收實測從 2 月資料回退到沒有時區的原始快照（1 月）時倒退了一個月卻沒被攔下。無法判斷會不會倒退時，
    改為必須由人自行核對、明確勾選（approval['ack_time_regression']）才能套用；仍然不硬比、不判定為倒退。"""
    w, inputs, root, _, _ = ready
    monkeypatch.setattr('health_index.deploy.demo.score_timeline', lambda *a, **kw: dict(
        all_points=[dict(health_index=.91, raw_alarm=False, persisted_alarm=False, status='ok', reasons=[], start=0, end=20,
                         ts='2026-12-01 00:00:00', evaluated_at='2026-12-01 00:19:00')], window=20))
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    p = preview(w, r, root)
    assert p['time_regression']['comparable'] is False
    with pytest.raises(ValueError, match='自行核對'):
        apply(w, p, root)  # 沒勾「我已自行核對時間」：不切換
    assert w.head(root / 'registry.json', 'P') is None
    b = w.commit_change(p['id'], root / 'registry.json', root,
                        dict(actor='engineer', note='checked both ends', confirmed=True, ack_time_regression=True))
    assert b['revision'] == 1


def test_prepare_change_rechecks_old_reports(ready):
    """T10-7 WHY（相容 M4）：新規則之前保存的驗證報告（沒有 checks）不能繞過新關卡：與訓練重疊、或可判讀時段低於
    目前設定的舊報告，套用前要擋下並請人重新驗證；回退不受影響；封存的報告一個位元組都不能改。"""
    from uuid import uuid4
    from health_index.deploy import policy
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    apply(w, preview(w, r, root), root)
    legacy = {k: v for k, v in r.items() if k not in ('checks', 'min_windows')}

    def old_report(**independence):
        record = {**legacy, 'id': uuid4().hex, 'independence': {**r['independence'], **independence}}
        record['independence'].pop('identical_training_run_max', None)
        return w._publish('validation', record)
    overlapped = old_report(status='training_overlap', time_overlap_rows=0, identical_training_rows=120)
    timed = old_report(status='training_overlap', time_overlap_rows=120, identical_training_rows=0)
    clean = old_report(status='unconfirmed', time_overlap_rows=0, identical_training_rows=0)
    sealed = {i['id']: (w.root / i['path']).read_bytes() for i in w._records('validation')}
    with pytest.raises(ValueError, match='新規則前.*重新驗證'):
        preview(w, overlapped, root)
    with pytest.raises(ValueError, match='重疊'):
        preview(w, timed, root)
    preview(w, clean, root)
    policy.update(w.root, 'acceptance_min_windows', 10, by='王工程師', reason='測試：至少 10 段')
    with pytest.raises(ValueError, match='至少要 10 段.*重新驗證'):
        preview(w, clean, root)
    history = w.history(root / 'registry.json', 'P')
    w.prepare_change(root / 'registry.json', root, rollback_id=history[-1]['id'])  # 回退不受影響
    assert {i['id']: (w.root / i['path']).read_bytes() for i in w._records('validation')} == sealed


def test_alarms_interrupted_by_unreadable_windows_are_disclosed(ready, monkeypatch):
    """WHY（使用者裁決 2026-10-07 第四步 Q3）：無法判讀的時段會把連續告警計數歸零；持續偏移中夾著斷線時，持續告警
    可能永遠出不來。計數規則不改，但驗證報告要醒目寫出「有 N 次超標被無法判讀的時段打斷，可能其實持續存在」。"""
    import health_index.deploy.replay_workspace as service
    from frontend.replay_workspace import report_view
    w, inputs, root, _, _ = ready
    score = service.score_snapshot

    def interrupted(*args, **kwargs):
        r = score(*args, **kwargs)
        pts = r['points']
        for i in (0, 2):
            pts[i].update(raw_alarm=True, persisted_alarm=False)
        pts[1].update(raw_alarm=None, persisted_alarm=False, health_index=None, status='unavailable', reasons=['nonfinite_input'])
        pts[3].update(raw_alarm=False, persisted_alarm=False)
        return r
    monkeypatch.setattr(service, 'score_snapshot', interrupted)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    check = next(c for c in r['checks'] if c['code'] == 'interrupted_by_unreadable')
    assert check['ok'] is True and check['warn'] is True
    assert check['counts'] == {'reference': 2, 'candidate': 2}
    # 2026-10 3d 修飾（驗證者）：算的是「緊鄰無法判讀時段的超標時段數」，不是被打斷的次數；文字要與計算一致
    assert '有 2 個超標時段緊鄰無法判讀的時段，持續告警可能被打斷、其實可能持續存在' in check['text']
    assert '原模型 2 段、候選 2 段' in check['text'] and '次超標' not in check['text']
    view = str(report_view(r))
    assert '其實可能持續存在' in view and 'pg-notice warning' in view


def test_interrupted_alarms_ignore_neighbours_in_another_segment():
    """WHY（驗證者變異 M12）：換產品／停機切段時連續計數本來就歸零；段尾的超標緊鄰「下一段」開頭的無法判讀時段，
    並不是持續告警被無法判讀時段打斷。只看同一段號，否則會多報「可能其實持續存在」。"""
    from health_index.deploy.replay_workspace import interrupted_alarms

    def pts(*spec):
        return [dict(raw_alarm=a, segment=s) for a, s in spec]
    assert interrupted_alarms(pts((True, 0), (None, 1))) == 0
    assert interrupted_alarms(pts((None, 0), (True, 1), (False, 1))) == 0
    assert interrupted_alarms(pts((True, 0), (None, 0))) == 1
    assert interrupted_alarms(pts((True, 0), (None, 0), (True, 0), (True, 1))) == 2


def test_excluded_reasons_are_plain_language_and_count_windows(ready, monkeypatch):
    """WHY（驗證者探針）：降級時段（有判定、但加強檢查算不出結果）的 reasons 裡同時有硬閘代碼（例如 'spe'），原本被
    當成排除原因列出，畫面出現看不懂的「spe 1 段」，各原因加總還大於排除段數。原因明細只能是白話原因；降級時段只算
    「加強檢查算不出結果」；每段只算一次（同一段在兩個模型有不同原因時合併成一項），所以加總等於排除段數。"""
    import health_index.deploy.replay_workspace as service
    w, inputs, root, _, _ = ready
    score = service.score_snapshot
    calls = []

    def degraded(*args, **kwargs):
        r = score(*args, **kwargs); pts = r['points']
        calls.append(1)
        if len(calls) == 1:  # 原模型：第 1 段無效值、第 2 段降級（硬閘 spe 也有觸發）
            pts[0].update(raw_alarm=None, persisted_alarm=False, health_index=None, status='unavailable',
                          reasons=['nonfinite_input'])
            pts[1].update(raw_alarm=True, persisted_alarm=False, reasons=['spe', 'fwer_unavailable'])
        else:  # 候選：兩段都降級
            for p in pts[:2]:
                p.update(raw_alarm=True, persisted_alarm=False, reasons=['t2', 'fwer_unavailable'])
        return r
    monkeypatch.setattr(service, 'score_snapshot', degraded)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    excluded = next(c for c in r['checks'] if c['code'] == 'unreadable_excluded')
    assert excluded['count'] == r['summary']['unavailable_or_degraded_windows'] == 2
    assert sum(excluded['reasons'].values()) == excluded['count']
    assert excluded['reasons'] == {'資料有空白或無效值＋加強檢查算不出結果': 1, '加強檢查算不出結果': 1}
    assert 'spe' not in excluded['text'] and 't2' not in excluded['text']
    assert '每段只算一次' in excluded['text']


def test_old_report_blocked_by_unreadable_windows_asks_to_revalidate(ready):
    """WHY（驗證者）：新規則前保存、因有無法判讀時段而不就緒的舊報告，套用時原本只說「尚有無法判讀…不能啟用」；
    依第四步 Q2，無法判讀的時段現在另外計算，重新驗證就可能過關——訊息要講出這條路，而不是讓人以為永遠不能用。
    不是因為無法判讀（例如時段無法配對）的舊報告，不能誤導成重新驗證就會過。"""
    from uuid import uuid4
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    legacy = {k: v for k, v in r.items() if k not in ('checks', 'min_windows')}
    unreadable = w._publish('validation', {**legacy, 'id': uuid4().hex, 'technical_ready': False,
                                           'summary': {**r['summary'], 'unavailable_or_degraded_windows': 1}})
    with pytest.raises(ValueError, match='新規則前.*請重新驗證.*無法判讀的時段現在會另外計算.*可能就能套用'):
        preview(w, unreadable, root)
    unmatched = w._publish('validation', {**legacy, 'id': uuid4().hex, 'technical_ready': False,
                                          'summary': {**r['summary'], 'unmatched_windows': 1}})
    with pytest.raises(ValueError, match='不可比較') as err:
        preview(w, unmatched, root)
    assert '可能就能套用' not in str(err.value)


def test_overlap_message_suggests_the_same_start_as_the_screen(ready):
    """WHY（兩位驗證者）：重疊被擋時，訊息原本建議「訓練段結束時間之後」而且寫 UTC，但畫面預設是從訓練段結束後
    (W+1) 個取樣間隔開始、時間一律顯示台灣時間；照訊息改也可能又撞上關卡，兩種寫法也讓人對不起來。建議時間要與
    畫面預設驗證範圍的起點相同，並用同一種時間寫法。"""
    from frontend.replay_workspace import default_range
    from health_index.deploy.replay_workspace import local_time
    w, inputs, root, _, c = ready
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    start, _, _ = default_range(frame[frame.machine_id == 'M1'], c)
    with pytest.raises(ValueError, match='時間上重疊') as err:
        w.validate({**inputs, 'start': frame.timestamp.iloc[119].isoformat()}, registry_path=root / 'registry.json', models_dir=root)
    message = str(err.value)
    assert start == frame.timestamp.iloc[140].isoformat()
    assert f'請把開始時間設在 {local_time(start)}或更晚' in message
    assert '台灣時間' in message and '+00:00' not in message
    # 這份資料在訓練段之後沒有新資料：明講，不給一個不存在的時間
    snap, raw = _later_snapshot(w, np.random.default_rng(5).normal(size=(131, 3)), start='2026-09-01')
    with pytest.raises(ValueError, match='時間上重疊') as err:
        w.validate(_later_inputs(inputs, snap, raw), registry_path=root / 'registry.json', models_dir=root)
    assert '沒有訓練段之後的新資料' in str(err.value)


def test_report_wording_matches_what_was_checked(ready):
    """WHY（驗證者）：只用原模型的報告沒有第二個模型，卻寫「兩個模型的時段可以逐一配對」；時間重疊現在在驗證時就擋下，
    報告卻還寫「時間或 X 數值與候選訓練相同」。報告文字要說實際檢查了什麼，否則人會誤讀證據。"""
    from frontend.replay_workspace import report_view
    w, inputs, root, original, _ = ready
    only = w.validate({**inputs, 'source': 'report:' + original['report_id']}, registry_path=root / 'registry.json', models_dir=root)
    assert '兩個模型' not in str(only['checks']) and '兩個模型' not in str(report_view(only))
    rng = np.random.default_rng(11)
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    scattered = rng.normal(size=(100, 3)); scattered[0:20:2] = frame[['p', 't', 'f']].iloc[:10].to_numpy()
    snap, raw = _later_snapshot(w, scattered, start='2026-10-03')
    r = w.validate(_later_inputs(inputs, snap, raw), registry_path=root / 'registry.json', models_dir=root)
    assert r['independence']['status'] == 'training_overlap'
    view = str(report_view(r))
    assert '零散' in view and '時間或' not in view
    # 新規則前的舊報告（沒有最長連續長度）可能是整批複本：不能說成「零散」
    old = {**{k: v for k, v in r.items() if k not in ('checks', 'min_windows')},
           'independence': {k: v for k, v in r['independence'].items() if k != 'identical_training_run_max'}}
    assert '新規則前' in str(report_view(old)) and '零散' not in str(report_view(old))


def test_checks_are_an_extensible_list_and_readiness_follows_them(ready, monkeypatch):
    """WHY（使用者裁決 3：checks 要做成可擴充結構，P0-11 會追加項目）：就緒與否只由 checks 推導；後續批次追加一項
    未通過的檢查時，報告就不能套用，而且 prepare_change 的錯誤訊息要列出它的文字（不是通用句）。"""
    import health_index.deploy.replay_workspace as service
    w, inputs, root, _, _ = ready
    real = service.validation_checks

    def extra(**kw):
        return real(**kw) + [service.check('later_batch', False, '後續批次追加的檢查：儀表 PRES 5 筆無效值')]
    monkeypatch.setattr(service, 'validation_checks', extra)
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    assert all({'code', 'ok', 'text'} <= set(c) for c in r['checks'])
    assert r['technical_ready'] is False
    with pytest.raises(ValueError, match='儀表 PRES 5 筆無效值'):
        preview(w, r, root)


def test_unreadable_current_evidence_does_not_block_rollback_preview(ready):
    """WHY：目前版本的證據損壞時，正是最需要回退的時候；時間倒退檢查讀不到目前證據，只能當成「無法判斷」提示，
    不能讓回退預覽整個失敗。"""
    w, inputs, root, _, c = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    apply(w, preview(w, r, root), root)
    (w.root / c['artifact']['path']).write_bytes(b'broken')
    back = w.prepare_change(root / 'registry.json', root, rollback_id=w.history(root / 'registry.json', 'P')[-1]['id'])
    assert back['time_regression']['comparable'] is False


def test_tv1_switching_to_identical_content_does_not_add_a_version(ready):
    """T-V1 WHY（畫面流程定稿 §5 V1；devlog 10-07 收尾）：原本只擋「回退目標就是目前那一筆」。目前那一筆若本身就是「回退到 r0」
    產生的 r2，再回退到 r0 會照樣產生 r3——內容完全相同，只多一個版本號，讓人以為換了東西、稽核也多一筆假變更。啟用與目前
    相同的報告＋模型角色同樣只是多一個版本號。比對證據（種類、編號、模型角色）相同就擋下並講是哪一版、怎麼來的。"""
    w, inputs, root, _, _ = ready
    registry = root / 'registry.json'
    r = w.validate(inputs, registry_path=registry, models_dir=root)
    apply(w, preview(w, r, root), root)                                    # r1：啟用這份報告的候選
    with pytest.raises(ValueError, match=r'內容和目前使用中的 r1 相同.*啟用同一份報告'):
        preview(w, r, root)                                                # 同一份報告＋同一個角色
    preview(w, r, root, role='reference')                                  # 同一份報告換角色：內容不同，照常預覽
    r0 = w.history(registry, 'P')[-1]
    back = w.prepare_change(registry, root, rollback_id=r0['id'])
    w.commit_change(back['id'], registry, root, dict(actor='engineer', note='back', confirmed=True, ack_time_regression=True))
    assert w.head(registry, 'P')['revision'] == 2                           # r2＝回退到 r0
    with pytest.raises(ValueError, match=r'內容和目前使用中的 r2 相同.*回退到 r0'):
        w.prepare_change(registry, root, rollback_id=r0['id'])
    assert len(w.history(registry, 'P')) == 3 and w.head(registry, 'P')['revision'] == 2  # 沒有多出 r3
    r1 = next(b for b in w.history(registry, 'P') if b['revision'] == 1)
    assert w.prepare_change(registry, root, rollback_id=r1['id'])['action'] == 'rollback'  # 內容不同的版本照常
    assert preview(w, r, root)['action'] == 'activate'                     # r2（原登錄快照）→ 這份報告：內容不同
