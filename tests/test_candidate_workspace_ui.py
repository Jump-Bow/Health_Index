"""WHY: users need a reviewable time split and an explicit next action, not a silent publish."""
from dash import Dash
import pytest
from frontend import candidate_workspace as view


def test_candidate_ui_explains_scope_and_separates_review_build_compare():
    text = str(view.layout())
    for phrase in ['預覽訓練與比較範圍', '建立候選模型', '用較晚資料比較', '合格', '未啟用', 'cw-download']:
        assert phrase in text
    assert 'cw-plan' in text and 'cw-confirm' in text


def test_stale_review_inputs_cannot_build():
    a = view.plan_inputs('s1', 'r1', 'a', 'b', 'c', 'd')
    b = view.plan_inputs('s2', 'r1', 'a', 'b', 'c', 'd')
    assert a != b


def test_callbacks_register_without_duplicate_output_conflict(tmp_path):
    app = Dash(__name__)
    view.register(app, data_dir=tmp_path)
    calls = {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values()}
    assert calls['allow_build'](None, ['stable', 'qualified'], 'e', 'evidence') is True
    assert calls['allow_build']('plan', ['stable'], 'e', 'evidence') is True
    assert calls['allow_build']('plan', ['stable', 'qualified'], 'e', 'evidence') is False
    assert calls['invalidate_plan']('changed')[0] is None
    result = calls['fit_candidate'](1, None, 's', 'r', 'a', 'b', 'c', 'd', '', 'e', 'note', ['stable', 'qualified'])
    assert '未完成' in str(result[0])
    assert result[3]  # Failure also refreshes the shared execution history.


def test_comparison_no_common_windows_is_not_a_success_claim():
    report = dict(id='cmp', title='candidate', created_at='today', limitations='描述比較，非上線驗收',
        candidate=dict(id='candidate-id', plan=dict(snapshot_id='data-id', title='Data', reference=dict(id='old', sha256='oldhash'),
            training=dict(start='a', end='b', rows=100), comparison=dict(start='c', end='d', rows=20)),
            artifact=dict(sha256='newhash'), calibration=dict(enabled=False, warnings=[])),
        summary=dict(common_valid_windows=0, matched_windows=1, unmatched_windows=0, unavailable_or_degraded_windows=1,
            different_decisions=0, reference=dict(raw_alarm_windows=0, raw_alarm_rate=None, persisted_alarm_windows=0),
            candidate=dict(raw_alarm_windows=0, raw_alarm_rate=None, persisted_alarm_windows=0)),
        reference_result=dict(points=[], excluded_rows=0, unavailable_windows=1),
        candidate_result=dict(points=[], excluded_rows=0, unavailable_windows=1))
    text = str(view.comparison_view(report))
    assert '無法比較' in text and 'data-id' in text and 'candidate-id' in text
    assert '較好' in text and 'PASS' not in text
