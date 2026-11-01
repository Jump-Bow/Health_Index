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
    """期望值改變（AF3，設計 §2.0、§4.2 第 2.0 列；主代理 2026-11-01 擇定 (1)）：原本用簡易設定的模型配上精靈第①～④關的元件值，
    走精靈第⑨關那一支保存。AF3 起精靈第①～④關改成以化驗切批，舊的「起訖」「每批分鐘數」元件拿掉了，而第⑧關這一版不能驗證
    以化驗切批建的模型（AF6 改成自動用依時間最後 2 成驗證），所以「精靈第⑨關也能保存」移到 AF6 測。這裡改測三件事：
    (a) 兩邊共用的 _batch_finish 在元件拿掉之後，簡易設定那一支照舊真的存得進去、回到歷史分析；
    (b) 保存失敗時不換頁、結果還在、訊息白話（原本鎖的是同一件事，改走簡易設定那一支）；
    (c) 精靈第⑨關那一支遇到以化驗切批建的模型白話擋下、不丟例外、不存。
    （「_batch_finish 用到的元件全都還在畫面上」由既有的 tests/test_workbench_ui.py::
    test_initial_layout_has_the_machine_selector_required_by_callbacks 鎖：它查每個 callback 的 Input／State 都在畫面上。）"""
    from types import SimpleNamespace
    from dash import no_update
    model, score = quick.run_demo()
    panel = callback('_bw_panels')(9, model, score)
    assert panel[-3] is False and panel[-2] == '保存分析並完成'
    assert callback('_bw_panels')(9, model, None)[-3] is True
    original_save = archive.save_analysis
    monkeypatch.setattr(archive, 'save_analysis', lambda folder, *args: original_save(tmp_path, *args))
    finish = callback('_batch_finish')
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bq-save'))
    result = dict(model=model, score=score, settings=['tep_fleet', 'A', 20], demo=True, confirmed=[], note='')
    wizard_values = [None] * len(quick._ADVANCED_STATES)
    args = [1, 0, result, '簡易完成', 'tep_fleet', 'A', 20, [], '', 1, None, None, '', *wizard_values]
    saved = finish(*args)
    assert saved[0] == 'analysis'  # Offline output must return to its own reports, not the monitored assets.
    assert archive.read_report(tmp_path, saved[1])['title'] == '簡易完成'
    monkeypatch.setattr(archive, 'save_analysis', lambda *a: (_ for _ in ()).throw(OSError('disk full')))
    failed = finish(*args)
    assert failed[0] is no_update and failed[1] is no_update
    assert 'disk full' in failed[2] and '重試' in failed[2]
    assert score in bw._SCORES
    q1 = bw.load_source('tep_tp', 'M0', 'Y')
    tok = bw.do_lab_cut(q1, bw.settings_defaults(q1), {'modeling': [], 'excluded': []}, ['xmeas01', 'xmeas02'])
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, ['xmeas01', 'xmeas02'], ['mean'], 0), 'done': True, 'error': None}
    # 期望值改變（AF4，設計 §2.5、§2.7）：以化驗切批的模型只能用精靈第⑥關確認的、分割點以前的合格批建，不經確認會擋下；
    # 這裡要的只是「一個以化驗切批建的模型」，照第⑥關的做法確認。意圖不變：第⑨關精靈那一支白話擋下、不存。
    gold = bw.confirm_gold(tok, [], {}, '示範', '王小明', bw.data_check(tok, ['mean'])['reviewed'])
    lab_model = bw.fit_from_job(job, tok, [], gold=gold)
    monkeypatch.setattr(archive, 'save_analysis', lambda *a: (_ for _ in ()).throw(AssertionError('不得保存')))
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bw-next'))
    refused = finish(0, 1, None, '', 'tep_fleet', 'A', 20, [], '', 9, lab_model, score, '九步', *wizard_values)
    assert refused[:3] == (no_update,) * 3 and refused[3] == bw.LAB_SAVE_TEXT
    assert '之後的版本會改成自動用依時間最後 2 成的批驗證' in bw.LAB_SAVE_TEXT


def test_quick_setup_released_results_point_back_to_its_own_buttons(monkeypatch, tmp_path):
    """WHY（AF3）：AF3 起精靈的快取有上限（設計 §2.11），簡易設定共用同一份快取，同時開了太多份分析時，它準備好的切批、
    轉換、模型也會被擠掉。快取的白話訊息是寫給精靈的（「請回第④關重新切批」「請回第⑤關…」「請回第⑦關…」），簡易設定
    畫面沒有這些關，照字面做不到；保存時原本那句「結果仍保留在此頁」在結果被擠掉時也不對。簡易設定要指回自己的按鈕；
    參數下拉與曲線也不得因此丟例外（丟了畫面只會停住，沒有任何說明）。"""
    from types import SimpleNamespace
    from dash import no_update
    act, finish = callback('_bq_action'), callback('_batch_finish')
    wizard_steps = ('第④關', '第⑤關', '第⑦關', '第⑧關')
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bq-run'))
    for cache, key in ((bw._CUT, 'cut'), (bw._JOBS, 'job')):
        tok = quick.prepare('tep_fleet', 'A', 20)
        cache.pop(quick._PROPOSALS[tok][key])  # 模擬被擠掉
        msg = act(0, 0, 1, 'tep_fleet', 'A', 20, tok, ['stable', 'quality'], 'reviewed')[4]
        assert '準備基準與時間預覽' in msg and not any(s in msg for s in wizard_steps)
    tok = quick.prepare('tep_fleet', 'A', 20)
    bw._CUT.pop(quick._PROPOSALS[tok]['cut'])
    assert callback('_bq_params')(tok) == ([], None)
    assert not callback('_bq_curve')(tok, 'xmeas01').data
    model, score = quick.run_demo()
    bw._MODELS.pop(model)
    original_save = archive.save_analysis
    monkeypatch.setattr(archive, 'save_analysis', lambda folder, *args: original_save(tmp_path, *args))
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bq-save'))
    result = dict(model=model, score=score, settings=['tep_fleet', 'A', 20], demo=True, confirmed=[], note='')
    saved = finish(1, 0, result, '簡易完成', 'tep_fleet', 'A', 20, [], '', 1, None, None, '',
                   *[None] * len(quick._ADVANCED_STATES))
    assert saved[0] is no_update and '用示範資料體驗訓練' in saved[2]
    assert '仍保留' not in saved[2] and not any(s in saved[2] for s in wizard_steps)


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
    before = set(bw._CUT)
    tok = quick.prepare('tep_fleet', 'A', 60)
    p = quick._PROPOSALS[tok]
    assert '同段' in p['scope']
    # AF3 修正回合 F14：同段保留較晚批次時會切兩次，第一次那份沒人用；快取有上限（4 份）之後，它白占一格會把別的分析擠掉
    assert set(bw._CUT) - before == {p['cut']}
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
