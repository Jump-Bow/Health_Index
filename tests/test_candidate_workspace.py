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
    # 期望值改變（2026-10-07 P0 收尾）：比較報告的校準說明改成白話「加強檢查」，不再出現「沿用設定：未啟用 FWER」等
    # 舊字（最終驗收：與上方「候選依自己的訓練段長度判斷」矛盾）。後端計算提示（warnings）的原文不在本批範圍，照舊顯示。
    # 要守的意思不變：原模型的「訓練內校準、非獨立」不能被候選蓋掉。
    assert '原模型：加強檢查用訓練資料本身校準，不是獨立的比較樣本' in rendered
    assert '候選模型：加強檢查用訓練資料內保留的比較樣本校準' in rendered
    assert '沿用設定' not in rendered and 'FWER 使用' not in rendered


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
    # 期望值改變（P1-0）：訊息改成指名這條線與來源（「Line」目前用全系統預設的停機門檻 1 分鐘…）並附建議值，
    # 引導改「這條線」；「原因要講對：門檻不大於取樣間隔，不是資料太短」的斷言保留。
    with pytest.raises(ValueError, match=r'「Line」目前用全系統預設的停機門檻 1 分鐘，不大於這份資料的取樣間隔（1 分鐘）') as err:
        w.suggest(inputs['report_id'], inputs['snapshot_id'])
    assert '沒有足夠長' not in str(err.value)


def _autocorrelated_case(tmp_path, *, rows=700, train_end=479, compare_start=500):
    """前後相依（AR(1) φ=0.9）的資料：原模型用前 100 列、不開加強檢查；候選訓練段 480 列（每段 20 筆 → m=8）。"""
    w = CandidateWorkspace(tmp_path / 'workspace')
    rng = np.random.default_rng(7)
    x = np.zeros((rows, 3))
    for i in range(1, rows):
        x[i] = 0.9 * x[i - 1] + rng.normal(size=3)
    config = replace(DEFAULT, drift_window=20, perm_B=9, w_null_reps=5, fwer_n_boot=9)
    model = build_bundle('A', HealthIndex(config).fit(x[:100]), ['p', 't', 'f'],
                         golden=x[:100], created_at='fixture', window=20, compute_fwer=False)
    save(model, str(tmp_path / 'old.joblib'))
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='Line', current_model_id='old')],
        models=[dict(id='old', process_id='P', version=1, path='old.joblib')])), encoding='utf-8')
    frame = pd.DataFrame(x, columns=['p', 't', 'f'])
    frame['time'] = pd.date_range('2026-09-01', periods=rows, freq='min', tz='UTC')
    frame['mode'] = 'steady'; frame['product'] = 'A'; frame['campaign'] = 'A1'
    spec = dict(timestamp='time', features=['p', 't', 'f'], timezone='UTC', machine='M1',
        product_column='product', mode_column='mode', campaign_column='campaign',
        units={c: 'unitless' for c in ['p', 't', 'f']}, sample_seconds=60)
    upload = w.upload('ar.csv', frame.to_csv(index=False).encode())
    snap = w.create_snapshot(upload['id'], spec, title='AR data')
    d = dict(machine='M1', product='A', feature_map={c: c for c in ['p', 't', 'f']}, model_units=spec['units'],
             sample_seconds=60, anchor=frame.time.iloc[0].isoformat(), confirmed=True, actor='engineer', note='ar')
    report = w.evaluate(snap['id'], registry, tmp_path, 'old', d)
    inputs = dict(report_id=report['id'], snapshot_id=snap['id'], train_start=frame.time.iloc[0].isoformat(),
                  train_end=frame.time.iloc[train_end].isoformat(),
                  compare_start=frame.time.iloc[compare_start].isoformat(), compare_end=frame.time.iloc[-1].isoformat())
    return w, inputs


def test_candidate_fwer_uses_its_own_training_length(tmp_path):
    """T7-6 WHY（使用者裁決：M2 候選依自己的訓練段長度套 D1；與 codex §10.2「沿用原模型」衝突，依裁決擇此）：
    原模型沒開加強檢查，但候選的訓練段夠長（前後相依、m ≥ 8）時候選要開；若沿用原模型的設定，長段候選
    就會漏抓隱性偏移。plan 仍記原模型的設定（只供顯示），候選的判定與設定快照存在 calibration。
    訓練段不夠長（m < 8）時不開，預覽就要先說「加強檢查不會開」。"""
    w, inputs = _autocorrelated_case(tmp_path)
    plan = w.prepare(inputs)
    assert plan['settings']['compute_fwer'] is False
    assert plan['fwer_forecast']['m_if_block'] == 8 and plan['fwer_forecast']['short'] is False
    c = w.build_candidate(plan['id'], inputs, APPROVAL)
    rule = c['calibration']['fwer_rule']
    assert rule['path'] == 'block' and rule['m'] >= 8 and rule['enabled'] is True
    assert c['calibration']['enabled'] is True and c['plan']['settings']['compute_fwer'] is False
    assert c['calibration']['policy']['values']['fwer_min_cal_windows'] == 8
    model = load(str(w.root / c['artifact']['path']))
    assert model.compute_fwer is True and model.fwer_rule == rule
    short_w, short = _autocorrelated_case(tmp_path / 'short', train_end=419, compare_start=440)
    short_plan = short_w.prepare(short)
    assert short_plan['fwer_forecast']['short'] is True and short_plan['fwer_forecast']['need_fit'] == 478
    sc = short_w.build_candidate(short_plan['id'], short, APPROVAL)
    assert sc['calibration']['fwer_rule']['enabled'] is False and sc['calibration']['fwer_rule']['m'] == 7
    from frontend.candidate_workspace import plan_message
    assert '加強檢查不會開' in str(plan_message(short_plan)) and '478' in str(plan_message(short_plan))
    assert '加強檢查不會開' not in str(plan_message(plan))


def test_compare_and_validate_accept_different_fwer_and_flag_it(case, monkeypatch):
    """T7-7 WHY（裁決）：候選依自己的長度決定加強檢查，所以兩版設定可能不同；不能因此拒絕比較，但報告要醒目標示
    「兩版加強檢查設定不同」，否則觸發數差異會被誤讀成基準改變。窗長等其他設定不同時，窗無法逐一配對，
    合併結果是錯的，仍要拒絕。"""
    import health_index.deploy.candidate_workspace as service
    from frontend.candidate_workspace import comparison_view
    w, _, imported, _ = case
    inputs = imported(); c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    assert c['calibration']['fwer_rule']['enabled'] is True  # iid 候選、計算快 → 開；原模型沒開
    report = w.compare(c['id'])
    assert report['settings_diff'] == {'compute_fwer': {'reference': False, 'candidate': True}}
    text = str(comparison_view(report))
    assert '兩版加強檢查設定不同' in text and '候選依自己的訓練段長度判斷' in text
    real = service.score_snapshot

    def other_window(bundle, *a, **k):
        result = real(bundle, *a, **k)
        if bundle.model_id == load(str(w.root / c['artifact']['path'])).model_id:
            result['settings'] = {**result['settings'], 'window': 30}
        return result
    monkeypatch.setattr(service, 'score_snapshot', other_window)
    with pytest.raises(ValueError, match='設定不同.*window'):
        w.compare(c['id'])


def test_compare_report_names_who_lowered_fwer_cap(case, monkeypatch):
    """Q3（使用者裁決）WHY：候選的加強檢查若是因有人把計算上限調低而關閉，比較報告要寫出是誰、何時改的。
    候選的設定快照（含修改紀錄）隨模型保存；報告若沒把它帶到畫面，會寫成「修改人未記錄」——紀錄明明存在，
    卻讓人以為無從追溯。這條測試在比較報告沒有傳入候選的設定快照時必須失敗。"""
    from health_index.deploy import fwer_rule, policy
    from frontend.candidate_workspace import comparison_view
    w, _, imported, _ = case
    policy.update(w.root, 'fwer_max_seconds_per_window', 0.5, by='李工程師', reason='測試：排程太慢',
                  at='2026-10-02T09:00:00+00:00')
    monkeypatch.setattr(fwer_rule, '_time_once', lambda *a, **k: 0.6)  # 預設 2 秒下會開、0.5 秒下不開
    inputs = imported(); c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    assert c['calibration']['fwer_rule']['reason_code'] == 'iid_slow'
    report = w.compare(c['id'])
    assert report['calibration']['candidate']['policy']['changes']['fwer_max_seconds_per_window']['by'] == '李工程師'
    text = str(comparison_view(report))
    assert '計算上限被調低' in text and '李工程師' in text and '2026-10-02T09:00:00+00:00' in text
    assert '修改人未記錄' not in text

