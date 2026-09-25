"""WHY: beginners need a complete, reproducible analysis without implicit quality release."""
from copy import deepcopy

import numpy as np
import pytest

from frontend import batch_wizard as bw
from frontend import batch_onboarding as quick
from frontend import batch_analysis as archive


@pytest.fixture(scope='module')
def proposal():
    return quick.prepare('tep_fleet', 'A', 20)


def test_quick_reference_and_holdout_use_one_product_without_future_truth(proposal):
    p = quick._PROPOSALS[proposal]
    ds, gt = bw.load_dataset('tep_fleet')
    cut = bw._CUT[p['cut']]
    positions = cut['frame_positions']
    assert set(ds.frame.iloc[positions]['grade_label']) == {p['product']}
    assert np.asarray(gt.golden_mask)[positions].all()
    assert p['qualified'] == []  # A proposal cannot release product quality.
    assert p['test_start'] > cut['timestamps'].max().isoformat()
    ts = ds.frame['timestamp']
    holdout = ds.frame[(ds.frame['machine_id'] == 'A') &
                      (ts >= p['test_start']) & (ts < p['test_end'])]
    assert set(holdout['grade_label']) == {p['product']}
    assert not np.asarray(gt.golden_mask)[holdout.index].any()


def test_quick_requires_separate_stability_quality_and_evidence(proposal):
    for confirmed, note in [([], 'reviewed'), (['stable'], 'reviewed'),
                            (['quality'], 'reviewed'), (['stable', 'quality'], '')]:
        with pytest.raises(ValueError, match='確認|依據'):
            quick.run(proposal, confirmed, note, ('tep_fleet', 'A', 20))
    with pytest.raises(ValueError, match='設定'):
        quick.run(proposal, ['stable', 'quality'], 'reviewed', ('tep_fleet', 'A', 60))


def test_quick_demo_result_can_be_saved_and_reopened_without_caches(tmp_path):
    model, score = quick.run_demo()
    res = bw._SCORES[score]
    assert res['_model_tok'] == model
    assert bw._MODEL_META[model]['review_note'].startswith('示範資料既定基準')
    saved = archive.save_analysis(tmp_path, model, score, '我的第一份分析')
    assert archive.save_analysis(tmp_path, model, score, '我的第一份分析') == saved
    expected = [b['yhat'] for b in res['batches']]
    xstar = res['_xstar'].copy()
    m = bw._MODELS.pop(model)
    s = bw._SCORES.pop(score)
    meta = bw._MODEL_META.pop(model)
    try:
        report = archive.read_report(tmp_path, saved)
        assert report['status'] == 'historical_analysis'
        assert report['published'] is False
        assert report['metadata']['review_note'] == meta['review_note']
        assert report['results']['summary'] == archive.json_safe(s['summary'])
        assert '示範' in report['limitations']
        restored = archive.load_analysis(tmp_path, saved)
        actual = bw.score_batches(restored['model'][0], xstar)
        np.testing.assert_allclose([b['yhat'] for b in actual['batches']], expected)
        assert len(archive.list_reports(tmp_path)) == 1
    finally:
        bw._MODELS[model], bw._SCORES[score], bw._MODEL_META[model] = m, s, meta


def test_save_rejects_wrong_model_and_invalid_archive_id(tmp_path):
    model, score = quick.run_demo()
    with pytest.raises(ValueError, match='模型'):
        archive.save_analysis(tmp_path, -1, score, '錯誤')
    for bad_id in ('../registry', 'x', ''):
        with pytest.raises(ValueError):
            archive.read_report(tmp_path, bad_id)


def test_advanced_finish_rejects_configuration_changed_before_invalidation():
    model, score = quick.run_demo()
    current = archive.current_snapshot(model, score)
    archive.validate_current(model, score, current)
    for key, bad in [('trim_pct', 19), ('machine', 'B'), ('test_start', '2000-01-01'),
                     ('review_note', 'changed'), ('selected', [])]:
        changed = deepcopy(current)
        changed[key] = bad
        with pytest.raises(ValueError, match='設定|基準|評分'):
            archive.validate_current(model, score, changed)


def callback(name):
    from frontend.demo_app import app
    return next(c['callback'].__wrapped__ for c in app.callback_map.values()
                if c.get('callback') and c['callback'].__name__ == name)


def test_ninth_step_saves_before_returning_and_failure_keeps_results(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from dash import no_update
    model, score = quick.run_demo()
    snapshot = archive.current_snapshot(model, score)
    values = [snapshot[k] for k in ('dataset', 'params', 'stats', 'trim_pct', 'batch_minutes')]
    values += snapshot['source_window']
    values += [snapshot[k] for k in ('test_start', 'test_end', 'selected', 'stable', 'qualified', 'review_note', 'machine')]
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bw-next'))
    panel = callback('_bw_panels')(9, model, score)
    assert panel[-3] is False and panel[-2] == '保存分析並完成'
    assert callback('_bw_panels')(9, model, None)[-3] is True
    original_save = archive.save_analysis
    monkeypatch.setattr(archive, 'save_analysis', lambda folder, *args: original_save(tmp_path, *args))
    args = [0, 1, None, '', 'tep_fleet', 'A', 20, [], '', 9, model, score, '九步完成', *values]
    finish = callback('_batch_finish')
    result = finish(*args)
    assert result[0] == 'analysis'  # Offline output must return to its own reports, not the monitored assets.
    assert archive.read_report(tmp_path, result[1])['title'] == '九步完成'
    monkeypatch.setattr(archive, 'save_analysis', lambda *a: (_ for _ in ()).throw(OSError('disk full')))
    failed = finish(*args)
    assert failed[0] is no_update and failed[1] is no_update
    assert 'disk full' in failed[3] and '重試' in failed[3]
    assert score in bw._SCORES


def test_corrupt_file_does_not_hide_other_saved_analyses(tmp_path):
    model, score = quick.run_demo()
    saved = archive.save_analysis(tmp_path, model, score, '有效報告')
    (tmp_path / ('f' * 32 + '.zip')).write_text('incomplete archive')
    errors = []
    assert [r['id'] for r in archive.list_reports(tmp_path, errors=errors)] == [saved]
    assert errors and 'f' * 32 in errors[0]


def test_low_sample_report_stays_unavailable_after_save(tmp_path):
    p = quick.prepare('tep_fleet', 'A', 60)
    model, score = quick.run(p, ['stable', 'quality'], '示範人工確認', ('tep_fleet', 'A', 60))
    saved = archive.save_analysis(tmp_path, model, score, '少量批次')
    report = archive.read_report(tmp_path, saved)
    assert report['results']['summary']['cv_available'] is False
    assert 'unavailable' in report['results']['y_monitor']['g1']
    assert '資料不足' in str(archive.report_view(report))
    assert '點下方批次' not in str(archive.report_view(report))


def test_single_campaign_holdout_splits_at_whole_batch_boundary(monkeypatch):
    from types import SimpleNamespace
    ds, truth = bw.load_dataset('tep_fleet')
    frame = ds.frame.loc[(ds.frame['machine_id'] == 'A') & truth.golden_mask].copy()
    monkeypatch.setattr(bw, '_DS', {'tep_fleet': (SimpleNamespace(frame=frame, x_columns=ds.x_columns), truth)})
    tok = quick.prepare('tep_fleet', 'A', 60)
    p = quick._PROPOSALS[tok]
    assert '同段' in p['scope']
    baseline = bw._CUT[p['cut']]
    assert len(baseline['spans']) == 6
    assert baseline['timestamps'].max().isoformat() < p['test_start']
    model, score = quick.run(tok, ['stable', 'quality'], 'single campaign test', p['settings'])
    assert len(bw._SCORES[score]['batches']) == 4


def test_late_baseline_measurements_block_future_holdout(monkeypatch):
    from types import SimpleNamespace
    ds, truth = bw.load_dataset('tep_fleet')
    frame = ds.frame.copy()
    frame['y_available_at'] = frame['timestamp']
    frame.loc[truth.golden_mask, 'y_available_at'] = frame['timestamp'].max()
    monkeypatch.setattr(bw, '_DS', {'tep_fleet': (SimpleNamespace(frame=frame, x_columns=ds.x_columns), truth)})
    tok = quick.prepare('tep_fleet', 'A', 20)
    with pytest.raises(ValueError, match='晚於訓練'):
        quick.run(tok, ['stable', 'quality'], 'late lab data', ('tep_fleet', 'A', 20))


def test_quick_save_returns_to_analysis_and_selects_the_saved_report(monkeypatch):
    from types import SimpleNamespace
    from dash import no_update
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bq-save'))
    monkeypatch.setattr(archive, 'save_analysis', lambda *args: 'saved-new')
    result = dict(settings=['tep_fleet', 'A', 20], demo=True, model=1, score=2)
    finished = callback('_batch_finish')(1, 0, result, 'new report', 'tep_fleet', 'A', 20,
                                         [], '', 1, None, None, '')
    assert finished == ('analysis', 'saved-new', '', '')
    reports = [dict(id=id, title=id, created_at='2026-09-22', metadata=dict(transform=dict(machine='A')))
               for id in ('saved-old', 'saved-new')]
    monkeypatch.setattr(archive, 'list_reports', lambda *args, **kwargs: reports)
    history = callback('_batch_history')
    assert history('analysis', finished[1], 'saved-old')[1] == 'saved-new'
    assert history('home', finished[1], 'saved-old') == (no_update,) * 3
