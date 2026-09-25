"""WHY: baseline choices must be explainable in time and never imply product release."""
import numpy as np
import pandas as pd
import pytest

from frontend import batch_wizard as bw


def callback(name):
    from frontend.demo_app import app
    return next(c['callback'].__wrapped__ for c in app.callback_map.values()
                if c.get('callback') and c['callback'].__name__ == name)


@pytest.fixture
def review_cut():
    # Whole batches: stable noise, ramp, frozen sensor, and a missing-input batch.
    rng = np.random.default_rng(7)
    n = 80
    X = np.concatenate([rng.normal(size=(n, 2)),
                        np.column_stack([np.arange(n), np.arange(n)]),
                        np.ones((n, 2)), rng.normal(size=(n, 2))])
    X[250, 0] = np.nan
    tok = next(bw._token)
    bw._CUT[tok] = dict(X=X, y=np.array([1., 2., 3., np.nan]), x_columns=['a', 'b'],
                        spans=[(i*n, (i+1)*n) for i in range(4)],
                        timestamps=pd.Series(pd.date_range('2026-04-02 06:00', periods=320, freq='min')))
    yield tok
    bw._CUT.pop(tok, None)


def test_review_times_and_curve_use_exact_trimmed_training_rows(review_cut):
    rows = bw.batch_review_rows(review_cut, 5)
    assert rows[0]['start'] == '2026-04-02T06:00:00'
    assert rows[0]['end'] == '2026-04-02T07:19:00'
    assert rows[0]['x_start'] == '2026-04-02T06:04:00'
    assert rows[0]['x_end'] == '2026-04-02T07:15:00'
    fig = bw.quality_timeline_figure(review_cut, 'a', 5, [0, 1], [0], [1])
    assert fig.layout.xaxis.type == 'date'
    stable = next(t for t in fig.data if t.name == '已確認穩態')
    assert list(stable.x[:72]) == bw._CUT[review_cut]['timestamps'].iloc[84:156].astype(str).tolist()
    assert all(v is None or np.isfinite(v) for t in fig.data for v in t.y)


def test_auto_candidates_reject_ramp_frozen_missing_and_leave_quality_unconfirmed(review_cut):
    out = bw.suggest_stable_batches(review_cut, [0, 1, 2, 3], ['a', 'b'], 5)
    assert out['suggested'] == [0]
    assert {1, 2, 3} <= set(out['excluded'])
    assert 'qualified' not in out
    assert bw.golden_eligibility([0], out['suggested'], [], bw._CUT[review_cut]['y'])['eligible'] == []


def test_auto_candidates_never_use_unselected_future_batches(review_cut):
    before = bw.suggest_stable_batches(review_cut, [0], ['a', 'b'], 5)
    bw._CUT[review_cut]['X'][80:] = 1e10
    assert bw.suggest_stable_batches(review_cut, [0], ['a', 'b'], 5) == before
    assert bw.suggest_stable_batches(review_cut, [], ['a', 'b'], 5)['suggested'] == []


def test_time_selection_only_selects_whole_candidate_batches(review_cut):
    assert bw.stable_batches_in_time(review_cut, [0, 1, 2], '2026-04-02 06:01', '2026-04-02 08:39') == [1]
    with pytest.raises(ValueError, match='起'):
        bw.stable_batches_in_time(review_cut, [0], '2026-04-03', '2026-04-02')


def test_no_auto_fallback_when_batches_are_short_or_only_partly_stable(review_cut, monkeypatch):
    monkeypatch.setattr(bw, 'detect_steady_segments', lambda X, **kw: [(1, len(X))])
    assert bw.suggest_stable_batches(review_cut, [0], ['a'], 5)['suggested'] == []
    monkeypatch.setattr(bw, 'detect_steady_segments', lambda X, **kw: [])
    assert bw.suggest_stable_batches(review_cut, [0], ['a'], 5)['suggested'] == []


@pytest.mark.parametrize('n,p', [(2, 44), (3, 44), (4, 44), (6, 1)])
def test_small_baseline_can_build_score_and_render_without_zero_limit_failure(n, p):
    rng = np.random.default_rng(12)
    X = rng.normal(size=(n, p))
    y = np.arange(n, dtype=float)
    model = bw.fit_batch_model(X, y)
    res = bw.score_batches(model, X + 4)
    assert any(b['t2_over'] for b in res['batches'])
    fig = bw.score_figure(res)
    assert len(fig.data) == 2
    for trace in fig.data:
        assert all(v is None or np.isfinite(v) for v in trace.y)
    if res['summary']['spe_lim'] == 0:
        assert all(v is None for v in fig.data[1].y)
        assert 'SPE' in str(fig.layout.annotations) and '無法' in str(fig.layout.annotations)


def test_auto_apply_does_not_release_quality_and_manual_release_requires_evidence(review_cut, monkeypatch):
    from types import SimpleNamespace
    from dash import no_update
    apply = callback('_bw_apply_review')
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-apply-auto', triggered=[{'value': 1}]))
    args = [1, 0, 0, review_cut, [0, 1], {'cut': review_cut, 'suggested': [0]}, None, None, [], '']
    result = apply(*args)
    assert result[0] == [0] and result[1] is no_update
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-confirm-quality', triggered=[{'value': 1}]))
    args[-2] = [0]
    assert apply(*args)[1] is no_update
    args[-1] = 'Synthetic browser fixture reviewed, not actual plant release'
    assert apply(*args)[1] == [0]


def test_navigation_uses_current_candidates_not_old_confirmation(review_cut, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next'))
    step, msg = callback('_bw_nav')(1, 0, 0, 6, {}, 'A', ['a'], review_cut,
        None, None, None, [0, 1], [0, 1], 'reviewed', {'cut': review_cut}, [2])
    assert step == 6 and msg


def test_two_batch_fit_callback_enables_testing_and_reports_failed_rebuild():
    tok = bw.do_cut('tep_fleet', 'A', None, None, 60)
    params = bw._CUT[tok]['x_columns']
    job = next(bw._token)
    bw._JOBS[job] = dict(bw.convert_cells(tok, params, ['mean', 'std'], 5), done=True, error=None)
    model, message = callback('_bw_fit')(1, job, tok, [0, 1], [0, 1], [0, 1], 'Synthetic fixture review')
    assert model in bw._MODELS and '模型建立完成' in str(message)
    panel = callback('_bw_panels')(7, model)
    assert panel[-3] is False and panel[-2] == '前往測試區間 →'
    failed, message = callback('_bw_fit')(2, job, tok, [0, 1], [], [], '')
    assert failed is None and '建模未完成' in str(message)
    assert callback('_bw_panels')(7, failed)[-3] is True
