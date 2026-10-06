"""WHY: new evidence must not silently become the live baseline or its own validation."""
import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from health_index.config import DEFAULT
from health_index.health import HealthIndex
from health_index.deploy.bundle import build_bundle, save, load
from health_index.deploy.candidate_workspace import CandidateWorkspace


@pytest.fixture
def case(tmp_path):
    w = CandidateWorkspace(tmp_path / 'workspace')
    x = np.random.default_rng(231).normal(size=(240, 3))
    config = replace(DEFAULT, drift_window=20, perm_B=9, w_null_reps=5, fwer_n_boot=9)
    model = build_bundle('A', HealthIndex(config).fit(x[:100]), ['p', 't', 'f'],
                         golden=x[:100], created_at='fixture', window=20, compute_fwer=False)
    save(model, str(tmp_path / 'old.joblib'))
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='Line', current_model_id='old')],
        models=[dict(id='old', process_id='P', version=1, path='old.joblib')])), encoding='utf-8')
    frame = pd.DataFrame(x, columns=['p', 't', 'f'])
    frame['time'] = pd.date_range('2026-09-01', periods=len(x), freq='min', tz='UTC')
    frame['mode'] = 'steady'; frame['product'] = 'A'; frame['campaign'] = 'A1'
    spec = dict(timestamp='time', features=['p', 't', 'f'], timezone='UTC', machine='M1',
        product_column='product', mode_column='mode', campaign_column='campaign',
        units={c: 'unitless' for c in ['p', 't', 'f']}, sample_seconds=60)

    def imported(f=frame):
        upload = w.upload('new.csv', f.to_csv(index=False).encode())
        snap = w.create_snapshot(upload['id'], spec, title='New data')
        d = dict(machine='M1', product='A', feature_map={c: c for c in ['p', 't', 'f']},
            model_units=spec['units'], sample_seconds=60, anchor=frame.time.iloc[0].isoformat(),
            confirmed=True, actor='engineer', note='fixture contract')
        report = w.evaluate(snap['id'], registry, tmp_path, 'old', d)
        inputs = dict(report_id=report['id'], snapshot_id=snap['id'],
            train_start=frame.time.iloc[0].isoformat(), train_end=frame.time.iloc[119].isoformat(),
            compare_start=frame.time.iloc[140].isoformat(), compare_end=frame.time.iloc[-1].isoformat())
        return inputs

    return w, frame, imported, tmp_path


APPROVAL = dict(actor='engineer', stable=True, qualified=True, note='Checked operation log and lab acceptance records')


def test_candidate_is_frozen_and_never_publishes_to_live_registry(case, monkeypatch):
    w, _, imported, root = case
    original = {p: p.read_bytes() for p in [root / 'registry.json', root / 'old.joblib']}
    inputs = imported(); plan = w.prepare(inputs)
    candidate = w.build_candidate(plan['id'], inputs, APPROVAL, title='New baseline', request_id='fit-1')
    assert candidate['status'] == 'candidate'
    assert candidate['plan']['training']['source_rows'] == list(range(2, 122))
    assert w.build_candidate(plan['id'], inputs, APPROVAL, title='New baseline', request_id='fit-1')['id'] == candidate['id']
    with pytest.raises(ValueError, match='請求'):
        w.build_candidate(plan['id'], inputs, {**APPROVAL, 'note': 'changed'}, request_id='fit-1')
    assert all(p.read_bytes() == content for p, content in original.items())
    def forbidden(*args, **kwargs):
        raise AssertionError('comparison cannot train')
    monkeypatch.setattr(HealthIndex, 'fit', forbidden)
    report = w.compare(candidate['id'], request_id='compare-1')
    assert report['summary']['common_valid_windows'] == 5
    assert report['summary']['unmatched_windows'] == 0
    assert report['ground_truth'] == 'unknown'
    assert report['independence'] == 'unconfirmed_legacy_training_unknown'
    assert all(p.read_bytes() == content for p, content in original.items())
    assert w.compare(candidate['id'], request_id='compare-1')['id'] == report['id']
    (root / 'old.joblib').unlink(); (root / 'registry.json').unlink()
    assert CandidateWorkspace(w.root).comparison(report['id']) == report
    assert w.compare(candidate['id'])['summary'] == report['summary']


@pytest.mark.parametrize('problem', ['other_product', 'mode', 'campaign', 'gap', 'missing', 'constant'])
def test_training_cannot_join_unqualified_or_discontinuous_rows(case, problem):
    w, frame, imported, _ = case
    f = frame.copy()
    if problem == 'other_product': f.loc[50, 'product'] = 'B'
    if problem == 'mode': f.loc[50, 'mode'] = 'maintenance'
    if problem == 'campaign': f.loc[50, 'campaign'] = 'A2'
    if problem == 'gap': f = f.drop(index=50)
    if problem == 'missing': f.loc[50, 'p'] = np.nan
    if problem == 'constant': f.loc[:119, 'p'] = 7
    with pytest.raises(ValueError, match='訓練|連續|缺值|變異'):
        w.prepare(imported(f))
    assert not w.candidates()


def test_explicit_qualification_and_review_binding_are_required(case):
    w, _, imported, _ = case
    inputs = imported(); plan = w.prepare(inputs)
    with pytest.raises(ValueError, match='合格|穩態'):
        w.build_candidate(plan['id'], inputs, {**APPROVAL, 'qualified': False})
    with pytest.raises(ValueError, match='重新|預覽'):
        w.build_candidate(plan['id'], {**inputs, 'compare_start': inputs['train_start']}, APPROVAL)
    with pytest.raises(ValueError, match='間隔|較晚'):
        w.prepare({**inputs, 'compare_start': inputs['train_end']})
    with pytest.raises(ValueError, match='同一|資料版本'):
        w.prepare({**inputs, 'snapshot_id': 'different'})
    with pytest.raises(ValueError, match='至少|不足'):
        w.prepare({**inputs, 'train_end': '2026-09-01T00:20:00+00:00'})


def test_comparison_values_never_enter_training_or_calibration(case, monkeypatch):
    w, frame, imported, _ = case
    first = imported()
    changed = frame.copy(); changed.loc[140:, ['p', 't', 'f']] += 100
    second = imported(changed)
    original_fit = HealthIndex.fit
    seen = []
    def observed(self, x):
        seen.append(np.array(x).copy())
        return original_fit(self, x)
    monkeypatch.setattr(HealthIndex, 'fit', observed)
    candidates = [w.build_candidate(w.prepare(i)['id'], i, APPROVAL) for i in [first, second]]
    assert len(seen) == 2
    np.testing.assert_array_equal(seen[0], seen[1])
    models = [load(str(w.root / c['artifact']['path'])) for c in candidates]
    for m in models: np.testing.assert_allclose(m.health._golden_, frame[['p', 't', 'f']].iloc[:120])
    assert models[0].fingerprint_hi == models[1].fingerprint_hi
    assert models[0].fingerprint_sub == models[1].fingerprint_sub


def test_failed_model_reload_is_not_published_as_candidate(case, monkeypatch):
    import health_index.deploy.candidate_workspace as service
    w, _, imported, _ = case
    inputs = imported(); plan = w.prepare(inputs)
    original = service.load
    calls = []
    def broken(path, **kwargs):
        calls.append(path)
        if len(calls) > 1: raise ValueError('reload rejected')
        return original(path, **kwargs)
    monkeypatch.setattr(service, 'load', broken)
    with pytest.raises(ValueError, match='reload rejected'):
        w.build_candidate(plan['id'], inputs, APPROVAL, request_id='broken')
    assert not w.candidates()
    assert next(j for j in w.jobs() if j['id'] == 'broken')['status'] == 'failed'


def test_corrupt_saved_model_and_comparison_fail_loud(case):
    w, _, imported, _ = case
    inputs = imported(); candidate = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    report = w.compare(candidate['id'])
    index = w.comparisons()[0]
    (w.root / index['path']).write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='摘要|完整性'):
        w.comparison(report['id'])
    (w.root / candidate['artifact']['path']).write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='摘要|完整性'):
        w.compare(candidate['id'])


def test_reference_calibration_fallback_is_saved_not_hidden_by_good_candidate(case):
    w, frame, imported, root = case
    old = load(str(root / 'old.joblib'))
    x = frame[['p', 't', 'f']].iloc[:20].to_numpy()
    old = build_bundle('A', HealthIndex(old.config).fit(x), ['p', 't', 'f'], golden=x,
                       created_at='small reference', window=20, compute_fwer=True)
    save(old, str(root / 'old.joblib'))
    with pytest.warns(RuntimeWarning):
        inputs = imported()
    c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    assert c['calibration']['split'] is True
    report = w.compare(c['id'])
    assert report['calibration']['reference']['split'] is False
    assert report['calibration']['reference']['warnings']
    assert report['calibration']['candidate']['split'] is True
    assert w.comparison(report['id'])['calibration'] == report['calibration']
    from frontend.candidate_workspace import comparison_view
    rendered = str(comparison_view(report))
    assert '原模型：FWER 使用訓練內校準' in rendered
    assert '候選模型：FWER 使用訓練資料內的保留樣本校準' in rendered


def test_fwer_calibration_is_independent_of_comparison_values(case):
    w, frame, imported, root = case
    old = load(str(root / 'old.joblib')); old.compute_fwer = True
    save(old, str(root / 'old.joblib'))
    changed = frame.copy(); changed.loc[140:, ['p', 't', 'f']] += 100
    models = []
    for f in [frame, changed]:
        inputs = imported(f); c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
        assert c['calibration']['split'] is True
        models.append(load(str(w.root / c['artifact']['path'])))
    np.testing.assert_array_equal(models[0].health._golden_, models[1].health._golden_)
    np.testing.assert_array_equal(models[0].health._fwer_cal_, models[1].health._fwer_cal_)


def test_publish_transaction_failure_does_not_leave_visible_candidate(case):
    w, _, imported, _ = case
    inputs = imported(); plan = w.prepare(inputs)
    with w._connect() as con:
        con.execute("CREATE TRIGGER reject_complete BEFORE UPDATE ON jobs WHEN NEW.status='complete' "
                    "BEGIN SELECT RAISE(ABORT, 'injected commit failure'); END")
    with pytest.raises(Exception, match='injected commit failure'):
        w.build_candidate(plan['id'], inputs, APPROVAL, request_id='commit-fail')
    assert not w.candidates()
    assert next(j for j in w.jobs() if j['id'] == 'commit-fail')['status'] == 'failed'


def test_suggestion_survives_short_dropout_and_training_stays_contiguous(case):
    """WHY（2026-10 規則統一的預期結果）：建議時間改用同一套停機規則，掉一筆不再把整段切掉；
    但訓練資料本身仍須是固定取樣間隔的連續資料（prepare 照舊把關），所以建議的訓練範圍不得跨過掉筆處。"""
    w, frame, imported, _ = case
    f = frame.drop(index=30).reset_index(drop=True)
    inputs = imported(f)
    s = w.suggest(inputs['report_id'], inputs['snapshot_id'])
    train_start = pd.Timestamp(s['train_start'])
    assert train_start > frame.time.iloc[30]  # 訓練從掉筆之後的連續段開始
    plan = w.prepare(dict(report_id=s['report_id'], snapshot_id=s['snapshot_id'], train_start=s['train_start'],
                          train_end=s['train_end'], compare_start=s['compare_start'], compare_end=s['compare_end']))
    assert plan['training']['rows'] >= 60


def test_suggestion_names_stop_gap_conflict_instead_of_no_long_segment(case):
    """WHY（驗證者 8142 回報）：停機門檻被調到不大於資料取樣間隔時，每一筆都被當成停機、沒有任何段夠長。
    不能只回「沒有足夠長的連續穩態段」——那會讓人以為是資料問題；要講明是門檻設定與取樣間隔衝突。"""
    from health_index.deploy import policy
    w, _, imported, _ = case
    inputs = imported()
    policy.update(w.root, 'stop_gap_minutes', 1, by='engineer', reason='測試：門檻調得比取樣間隔還短')
    with pytest.raises(ValueError, match=r'停機門檻（1 分鐘）不大於這份資料的取樣間隔（1 分鐘）'):
        w.suggest(inputs['report_id'], inputs['snapshot_id'])
