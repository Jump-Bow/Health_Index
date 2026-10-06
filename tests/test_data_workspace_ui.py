"""WHY: selecting new data must not make saved evidence change owners or imply live quality monitoring."""
import pytest
from frontend import data_workspace as view


def test_data_page_explains_next_action_and_limitations():
    text = str(view.layout())
    assert 'CSV' in text and 'XLSX' in text
    assert '保存資料版本' in text and '用所選模型檢查' in text
    assert '不會重訓' in text and '品質' in text
    assert 'dm-report' in text and 'dm-download' in text


def test_report_uses_its_own_snapshot_model_and_unknown_quality():
    report = dict(id='r', created_at='now', title='January', limitations='X only',
        snapshot=dict(id='s1', summary=dict(start='2026-01-01', end='2026-01-02')),
        model=dict(id='old-v1', version=1, display_name='Line A', sha256='hash'),
        declaration=dict(machine='M1', product='A', actor='engineer', note='checked'),
        compatibility='operator_declared_legacy',
        result=dict(points=[], segments=[], status='unavailable', valid_windows=0, raw_alarm_windows=0,
                    persisted_alarm_windows=0, excluded_rows=3, unavailable_windows=0, settings=dict(window=4)))
    rendered = str(view.report_view(report))
    assert 'January' in rendered and 'old-v1' in rendered and 's1' in rendered
    assert '無法判斷' in rendered and '品質未判定' in rendered
    assert '全部正常' not in rendered


def test_changing_parse_settings_requires_new_preview_before_save():
    parsed = dict(upload_id='old', parse=dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','))
    with pytest.raises(ValueError, match='預覽'):
        view.validate_preview(parsed, 'new', parsed['parse'])
    with pytest.raises(ValueError, match='預覽'):
        view.validate_preview(parsed, 'old', {**parsed['parse'], 'header_row': 2})


def test_stale_model_mapping_cannot_evaluate_a_different_snapshot():
    with pytest.raises(ValueError, match='核對'):
        view.validate_model_selection(dict(id='m1', snapshot_id='s1'), 'm1', 's2')


def test_save_and_evaluate_return_selectable_evidence_in_the_same_response(tmp_path):
    # Browser regression: a new value arriving before its options is cleared by
    # Dropdown. A success message must lead directly to the saved curve/report.
    import json
    import numpy as np
    import pandas as pd
    from dash import Dash
    from health_index.deploy.bundle import build_bundle, save
    from health_index.deploy.data_workspace import DataWorkspace
    from health_index.health import HealthIndex

    root = tmp_path / 'workspace'; workspace = DataWorkspace(root)
    x = np.random.default_rng(31).normal(size=(100, 3))
    bundle = build_bundle('A', HealthIndex().fit(x), ['p', 't', 'f'], golden=x,
                          created_at='test', window=20, compute_fwer=False)
    save(bundle, str(tmp_path / 'model.joblib'))
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='P')],
        models=[dict(id='v1', process_id='P', version=1, path='model.joblib')])), encoding='utf-8')
    frame = pd.DataFrame(x[:40], columns=['p', 't', 'f'])
    frame['time'] = pd.date_range('2026-09-01', periods=40, freq='min')
    upload = workspace.upload('test.csv', frame.to_csv(index=False).encode())
    app = Dash(__name__)
    view.register(app, data_dir=root, registry_path=registry, models_dir=tmp_path)
    calls = {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values()}
    parsed = dict(upload_id=upload['id'], parse=dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','))
    result = calls['save_snapshot'](1, parsed, upload['id'], None, 1, 'utf-8-sig', ',', 'new file',
        'time', 'Asia/Taipei', 60, None, '001', None, 'A', None, 'steady', None, None,
        ['p', 't', 'f'], [dict(source=c, unit='unitless') for c in ['p', 't', 'f']])
    selected = result[1]
    assert '資料版本已保存' in str(result[0])
    assert selected in [o['value'] for o in result[3]]
    info, _, rows, _, _, anchor, _ = calls['model_mapping']('v1', selected)
    for row in rows: row['unit'] = 'unitless'
    completed = calls['evaluate'](1, selected, 'v1', info, rows, '001', 'A', 60, anchor, 'engineer', 'fixture contract', ['confirmed'])
    report_id = completed[1]
    assert '檢查完成並已保存報告' in str(completed[0])
    assert report_id in [o['value'] for o in completed[3]]
    exported, _ = calls['download'](1, report_id)
    assert json.loads(exported['content']) == workspace.report(report_id)


def _report(settings, segments=()):
    return dict(id='r', created_at='now', title='January', limitations='X only',
        snapshot=dict(id='s1', summary=dict(start='2026-01-01', end='2026-01-02')),
        model=dict(id='old-v1', version=1, display_name='Line A', sha256='hash'),
        declaration=dict(machine='M1', product='A', actor='engineer', note='checked'),
        result=dict(points=[], segments=list(segments), status='unavailable', valid_windows=0, raw_alarm_windows=0,
                    persisted_alarm_windows=0, excluded_rows=3, unavailable_windows=0, settings=settings,
                    short_gaps=2, stop_gaps=1))


def test_saved_report_states_which_segment_rule_it_used():
    """WHY（使用者裁決 3）：已保存的報告封存不可改；舊報告用的是「差一筆就切段」，畫面要註明，
    並說明重新檢查才會用目前的停機門檻。新報告要寫出當時用的停機門檻與掉筆次數。"""
    old = str(view.report_view(_report(dict(window=4))))
    assert '規則調整前' in old and '重新檢查' in old
    new = str(view.report_view(_report(dict(window=4, stop_gap_minutes=30, segment_rule='stop_gap_v1'))))
    assert '30 分鐘' in new and '掉筆 2 處' in new and '停機 1 處' in new
