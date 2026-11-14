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
    # 期望值改變（AF4，試用回報 R-20 (a)）：「控制限為零」改成容許浮點誤差（實際值約 1e-29，不會剛好是 0）
    # 期望值改變（P2-B1）：關係檢查不適用時 summary 的 spe_lim 寫 inf，舊條件永遠不成立；n < 5 的模型沒辦法留批出來校準界限（P2 設計
    # T-D4），T² 照舊用建模批自己的界限。
    s = res['summary']
    if s['spe_space'] == 'none':
        assert all(v is None for v in fig.data[1].y)
        assert 'SPE' in str(fig.layout.annotations) and '無法' in str(fig.layout.annotations)
        # P2-B1 修正回合 1 併入 V1 的補測試（V1 變異 MV28）：註記要寫模型自己的原因（批不夠、主成分全保留是兩件事），不能只叫人去看原始
        # 統計量
        assert s['spe_note'] and s['spe_note'] in str(fig.layout.annotations)
    if p == 44:
        assert s['spe_reason'] == 'too_few' and s['t2_reason'] == 'too_few'
    else:
        assert s['spe_reason'] == 'full' and s['t2_space'] == 'mspc_heldout'


def test_zero_spe_limit_is_recognised_despite_floating_point_noise():
    """WHY（試用回報 R-20 (a)，report.md:657、:660；設計 §2.5）：參數之間沒有可檢查的關係（主成分保留到全部、殘差空間 0 維）時，
    SPE 控制限在數學上是 0，算出來卻是 1e-29 這種浮點誤差。用「== 0」「> 0」判斷時，第⑦關的「SPE 控制限為零」提示從不出現，
    第⑨關的圖把 SPE ÷ 1e-29 畫成天文數字的比值，看起來像嚴重超限。判斷改成容許浮點誤差（只是畫面判斷，不改偵測器數學）；
    真正的控制限（例如 0.01，或兩個特徵相關 0.9999、0.999999 時算出的約 3e-4、5e-6）照常畫。既有測試只在剛好等於 0 時檢查，
    抓不到。"""
    rng = np.random.default_rng(3)
    tok = bw.do_cut('tep_fleet', 'A', None, None, 20)
    n = min(len(bw._CUT[tok]['spans']), 40)
    cols = [f'f{k}' for k in range(5)]  # 5 個彼此無關的特徵：主成分要全部留下才到 90%，殘差空間 0 維
    xs = pd.DataFrame(rng.normal(size=(len(bw._CUT[tok]['spans']), 5)), columns=cols)
    job = next(bw._token)
    bw._JOBS[job] = {'done': True, 'error': None, 'cut_tok': tok, 'xs': xs, 'xs_cols': cols,
                     'transform': {'version': 1, 'params': cols, 'stats': ['mean'], 'trim_pct': 0.0, 'batch_minutes': 20,
                                   'dataset': 'tep_fleet', 'machine': 'A'}}
    golden = list(range(n))
    model, message = callback('_bw_fit')(1, job, tok, golden, golden, golden, 'Synthetic fixture review')
    m = bw._MODELS[model][0]
    assert 0 < m.mspc_.spe_lim_ < 1e-20 and not m.reduced_  # 前提：控制限只剩浮點誤差（不是剛好 0）
    # 期望值改變（AF5a 修正回合 F14）：提示改白話、原因寫對（原本「SPE 控制限為零…請增加基準資料及確認特徵變異」：只用 1 個指標、
    # 或像這裡 5 個彼此無關的特徵時就會出現，是指標本身的結構、不是批不夠）；意圖不變——控制限只剩浮點誤差時要提示
    assert bw.SPE_ZERO_TITLE in str(message) and '不是資料不夠' in str(message)
    res = bw.score_batches(m, xs.to_numpy()[:10] + 3)
    fig = bw.score_figure(res)
    assert all(v is None for v in fig.data[1].y) and 'SPE' in str(fig.layout.annotations)
    assert any(v is not None for v in fig.data[0].y)  # T² 照常畫
    real = dict(res, summary={**res['summary'], 'spe_lim': 0.01})
    assert all(v is not None for v in bw.score_figure(real).data[1].y)  # 真正的小控制限不能被當成 0
    # 修正回合 F5 J：容許值不能大到吃掉真正的小控制限——兩個特徵相關 0.9999、0.999999 時，殘差方向的變異約 1e-4、1e-6，SPE 控制限
    # 本機實測約 3e-4、5e-6（這裡的亂數），都是真的控制限（只釘 1e-31 與 0.01 時，容許值放大到 1e-3 也抓不到）
    for rho in (0.9999, 0.999999):
        z, e = rng.normal(size=(2, 40))
        lim = bw.fit_batch_model(np.column_stack([z, rho * z + np.sqrt(1 - rho ** 2) * e]), z).mspc_.spe_lim_
        assert 1e-7 < lim < 1e-2 and not bw.limit_is_zero(lim), (rho, lim)


def test_auto_apply_does_not_release_quality_and_manual_release_requires_evidence(monkeypatch):
    # 期望值改變（AF4，設計 §2.5）：第⑥關改版——不再分「穩態」「品質合格」兩次勾選，改成一次確認合格基準（Gold）；自動平穩
    # 檢查改成提示「以下 N 批曲線不平穩，要不要排除？」，按了才排除。意圖不變：自動檢查只建議排除、不代替品質放行（不會
    # 替人確認）；人工確認一定要有依據（確認依據與確認人都要填）。以化驗切批才有第⑥關，所以改用示範資料以化驗切批。
    from types import SimpleNamespace
    from dash import no_update
    q1 = bw.load_source('tep_tp', 'M0', 'Y')
    tok = bw.do_lab_cut(q1, bw.settings_defaults(q1), {'modeling': [], 'excluded': []}, ['xmeas01'])
    ids = bw._CUT[tok]['batch_ids']
    reviewed = {**bw.data_check(tok, ['mean'])['reviewed'], 'unstable': [ids[0]]}
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-apply-auto', triggered=[{'value': 1}]))
    # 呼叫方式改變（F1，施工圖 §6 第 6 條）：多一顆「排除框選的批（化驗錯誤）」（Input 在 bw-apply-auto 後面）；期望不變
    value, why, _msg, _box = callback('_bw_gold_edit')(0, 0, 0, 1, 0, tok, None, [], {}, reviewed, q1)
    assert value == [ids[0]] and why == {ids[0]: 'unstable'}
    from frontend.demo_app import app
    edit = next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == '_bw_gold_edit')
    assert 'bw-gold' not in {o.component_id for o in edit['output']}  # 自動建議不會替人確認
    confirm = callback('_bw_gold_confirm')
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-confirm-quality', triggered=[{'value': 1}]))
    assert confirm(1, tok, value, why, '', '王小明', reviewed)[0] is no_update
    assert confirm(1, tok, value, why, 'Synthetic browser fixture reviewed', '', reviewed)[0] is no_update
    store = confirm(1, tok, value, why, 'Synthetic browser fixture reviewed, not actual plant release', '王小明', reviewed)[0]
    assert ids[0] not in store['gold'] and set(store['gold']) == set(ids[1:]) and store['by'] == '王小明'


def test_navigation_uses_current_candidates_not_old_confirmation(review_cut, monkeypatch):
    # 期望值改變（AF3）：_bw_nav 多讀線別、產品別、料號別與第②關的切批試算（守門第①、②關），參數多 4 個、接在最後；
    # 意圖不變——第⑥關看的是目前的候選批，不是舊的確認。
    from types import SimpleNamespace
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next'))
    # 呼叫方式改變（AF6，W3b §6 第 7 條）：「返回基準選取」鈕拿掉，_bw_nav 少第 3 個位置參數；期望不變
    step, msg = callback('_bw_nav')(1, 0, 6, {}, 'A', ['a'], review_cut,
        None, None, None, [0, 1], [0, 1], 'reviewed', {'cut': review_cut}, [2], 'L1', 'A', 'P-1', {'ok': True})
    assert step == 6 and msg
    # 期望值改變（AF4）：第⑥關改成確認合格基準（Gold），_bw_nav 多讀確認結果、接在最後；別次切批的確認不算（意圖同上）
    step, msg = callback('_bw_nav')(1, 0, 6, {}, 'A', ['a'], review_cut,
        None, None, None, [0, 1], [0, 1], 'reviewed', {'cut': review_cut}, [2], 'L1', 'A', 'P-1', {'ok': True},
        {'cut': review_cut + 1, 'gold': ['x'], 'basis': '依據', 'by': '王小明'})
    assert step == 6 and '確認合格基準' in msg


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
    # AF6（W3b §6 第 9 條）：以化驗切批那支改依時間分塊（time_block）時，固定時長／簡易設定這支要逐位不變（Rule 3）
    assert m.cv_fold_mode_ == 'interleaved'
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
