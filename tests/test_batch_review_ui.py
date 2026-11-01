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
    # 期望值改變（AF3）：_bw_nav 多讀線別、產品別、料號別與第②關的切批試算（守門第①、②關），參數多 4 個、接在最後；
    # 意圖不變——第⑥關看的是目前的候選批，不是舊的確認。
    from types import SimpleNamespace
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next'))
    step, msg = callback('_bw_nav')(1, 0, 0, 6, {}, 'A', ['a'], review_cut,
        None, None, None, [0, 1], [0, 1], 'reviewed', {'cut': review_cut}, [2], 'L1', 'A', 'P-1', {'ok': True})
    assert step == 6 and msg


@pytest.mark.parametrize('n_golden,expect,forbidden', [
    (60, ('誠實最壞覆蓋 ≥67%',), ('覆蓋約', '≥68%', '≥80%', '近似值')),   # 60 能被 5 整除：Theorem 4 原式
    (47, ('誠實最壞覆蓋約 ≥65%', '這是近似值，批數少時真正的底線可能更低'), ('≥80%', '偏高')),   # 47：近似值
])
def test_fit_callback_shows_computed_cvplus_floor_not_fixed_80(n_golden, expect, forbidden):
    # WHY（AF1；使用者 2026-10-31 第 5 題「可以改」，只改顯示、不改計算）：舊精靈第⑦關原本寫死
    # 「誠實最壞覆蓋 ≥80%」，但 K 折 CV+ 的理論底線依建模批數 n 與折數 K 而變（Barber 等 Theorem 4；
    # 60 批、5 折約 67.69%）——寫 80% 是把保證講大了。畫面要顯示算出的值，而且無條件捨去到整數百分比：
    # 67.69% 要寫 67%，四捨五入成 68% 也是把底線講大。批數不能被折數整除時（47 批：各折 9 或 10 批）
    # 定理沒直接涵蓋、算出的是近似，畫面要寫「約」；只寫「約」會被讀成只差一點點，但統計驗證者推得
    # K=5、n=22～48 時最多可能高約 9 個百分點（NOT VERIFIED），所以要明講「批數少時真正的底線可能更低」
    # （寫「可能偏高」會被讀成覆蓋更高的好消息，意思正好相反）。
    # 兩種情況都要寫前提：理論值只在批與批可交換時成立，化驗值前後批相關（工廠常態）或製程有變化時
    # 實際可能更低。
    tok = bw.do_cut('tep_fleet', 'A', None, None, 20)
    params = bw._CUT[tok]['x_columns']
    job = next(bw._token)
    bw._JOBS[job] = dict(bw.convert_cells(tok, params, ['mean', 'std'], 5), done=True, error=None)
    golden = list(range(n_golden))
    model, message = callback('_bw_fit')(1, job, tok, golden, golden, golden, 'Synthetic fixture review')
    m = bw._MODELS[model][0]
    assert m.cv_.available and m.cv_.n_folds_effective_ == 5 and m.n_golden_ == n_golden
    text = str(message)
    for need in expect:
        assert need in text
    assert '（批與批可交換時的理論值；前後批相關或製程有變化時，實際可能更低）' in text
    for bad in forbidden:
        assert bad not in text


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
