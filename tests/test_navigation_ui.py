"""WHY: the workspace must separate monitoring actions from offline analysis outcomes."""
import json
from types import SimpleNamespace

from dash import no_update
from dash.development.base_component import Component

from frontend import demo_app as ui, workbench as wb


def ids(node):
    found = []
    if isinstance(node, Component):
        value = getattr(node, 'id', None)
        if value is not None:
            found.append(json.dumps(value, sort_keys=True) if isinstance(value, dict) else value)
        found += ids(getattr(node, 'children', None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            found += ids(child)
    return found


def trigger(monkeypatch, target, value=1):
    monkeypatch.setattr(ui, 'ctx', SimpleNamespace(triggered_id=target, triggered=[{'value': value}]))


def test_monitoring_home_never_routes_new_users_into_offline_training():
    home = ids(ui._home_view())
    assert not {'home-build-batch', 'btn-new', 'btn-newproc', 'batch-history'} & set(home)
    assert 'home-setup' in home
    empty = str(wb.overview(dict(assets=[], n_alarm=0)))
    assert '批次' not in empty
    assert '監控設定' in empty


def test_setup_and_analysis_have_distinct_inputs_and_result_destinations():
    assert {'btn-new', 'btn-newproc', 'settings-metrics'} <= set(ids(ui._settings_view()))
    assert {'home-build-batch', 'nav-segview', 'batch-history'} <= set(ids(ui._analysis_view()))
    assert 'batch-history' not in ids(ui._settings_view())


def test_each_screen_has_one_visible_panel_and_one_parent_workspace():
    for screen in wb.TITLES:
        assert sum(s['display'] == 'block' for s in ui._show_screen(screen)) == 1
        state = ui._shell_state(screen)
        assert list(state[2:]).count('pg-nav-item active') == 1
    assert ui._shell_state('batchquick')[2:] == ui._shell_state('analysis')[2:]
    assert ui._shell_state('fleet')[2:] == ui._shell_state('home')[2:]
    assert ui._shell_state('wizard')[2:] == ui._shell_state('settings')[2:]


def test_live_layout_keeps_progress_stores_and_has_no_duplicate_ids():
    mounted = ids(ui.app.layout)
    assert len(mounted) == len(set(mounted))
    assert {'scr-settings', 'scr-analysis', 'bq-result', 'bw-model', 'bw-step'} <= set(mounted)


def test_line_selection_opens_that_line_without_retraining(monkeypatch):
    # 期望值改變（畫面流程定稿 L1 §2.3、§8.11）：_open_line 多一個輸出 bundle-store（產線頁下方完整趨勢用這條線的
    # bundle；與目前相同就不寫，回到同一條線不重算）。P2 不在登錄裡→沒有現役模型→bundle 是 None，與目前（None）相同→
    # no_update。意圖不變：選線只換到那條線的產線頁、不重新建模；重新掛載的按鈕（值 0）三個輸出都不動。
    trigger(monkeypatch, {'type': 'ui-line', 'pid': 'P2'})
    assert ui._open_line([1]) == ('fleet', 'P2', no_update)
    trigger(monkeypatch, {'type': 'ui-line', 'pid': 'P3'}, 0)
    assert ui._open_line([1, 0]) == (no_update,) * 3


def test_setup_context_is_scoped_and_global_navigation_clears_scope(monkeypatch):
    # 期望值改變（P1-0）：多了第 4 個輸出 policy-line-focus（「設定這條線的停機門檻」要預選的線）。
    # 一般的「完成監控設定」與全域導覽都不得帶入（None），只有 source 以 'stopgap' 開頭（stopgap-<位置>）才帶；範圍與清除的意思不變。
    trigger(monkeypatch, {'type': 'ui-config', 'pid': 'P2', 'source': 'home'})
    assert ui._open_settings(0, 0, [1], 0) == ('settings', 'P2', '', None)
    trigger(monkeypatch, 'nav-settings')
    assert ui._open_settings(1, 0, [1], 0) == ('settings', None, '', None)


def test_global_events_do_not_keep_an_old_line_or_search(monkeypatch):
    trigger(monkeypatch, 'nav-events')
    assert ui._events_for_line([], 0, 1) == ('events', None, '全部製程', 'active', '')


def test_remounted_management_controls_never_remove_or_restore_another_process(monkeypatch):
    monkeypatch.setattr(ui.demo, 'delete_process', lambda *a, **k: (_ for _ in ()).throw(AssertionError('unexpected deletion')))
    monkeypatch.setattr(ui.demo, 'restore_process', lambda *a, **k: (_ for _ in ()).throw(AssertionError('unexpected restore')))
    trigger(monkeypatch, {'type': 'del-proc', 'pid': 'P2'}, 0)
    # 期望值改變（畫面流程定稿 G1 §1.3）：_del_proc 多一個輸出（這條線紅框裡的回饋 del-proc-feedback，沒填姓名時說明），
    # 回傳變成 (registry-refresh, [回饋…])；意圖不變——重新掛載的按鈕不是新的點擊，兩個輸出都不得更新、不得移除。
    assert ui._del_proc([1, 0], 'engineer') == (no_update, [no_update, no_update])
    trigger(monkeypatch, {'type': 'restore-proc', 'pid': 'P2'}, 0)
    assert ui._restore_proc([1, 0], 'engineer') is no_update


def test_resuming_training_cannot_use_the_last_viewed_other_process_model(monkeypatch):
    # A's draft and B's evidence must never share the completion gate or result owner.
    callbacks = {c['callback'].__name__: c for c in ui.app.callback_map.values() if c.get('callback')}
    assert {'id': 'wizard-bundle', 'property': 'data'} in callbacks['_wstep']['state']
    assert {'id': 'wizard-bundle', 'property': 'data'} in callbacks['_legacy_result_ready']['inputs']
    assert {'id': 'bundle-store', 'property': 'data'} not in callbacks['_legacy_result_ready']['inputs']
    monkeypatch.setattr(ui, 'AssetStore', lambda *a: SimpleNamespace(get_process=lambda pid: {'deleted': False}))
    built_for_a = {'bundle_path': 'A.joblib', 'process_id': 'A'}
    # 期望值改變（L1 §2.2、§8.11）：「異常證據」整頁併入產線頁——精靈「查看健康指標」到 A 的產線頁（screen=fleet，
    # 多一個輸出 fleet-line＝A）。意圖不變：結果的擁有者仍是精靈建的 A，不借用上次看的別條線。
    assert ui._built_results(1, built_for_a) == (built_for_a, 'fleet', 'A')
    assert ui._built_results(1, None) == (no_update,) * 3


def test_new_placeholder_becomes_visible_even_when_settings_was_scoped(monkeypatch):
    monkeypatch.setattr(ui.demo, 'create_process', lambda *a, **k: {'id': 'new', 'display_name': 'new process'})
    result = ui._np_create(1, 'new process', 'synthetic', '')
    assert result[-2:] == ('new', '')


def test_removed_process_still_has_a_reachable_history_for_restore():
    process = dict(id='removed', display_name='removed process', dataset='synthetic', area=None, deleted=True)
    view = wb.settings_list([(process, None)])
    assert '已移除' in str(view)
    assert json.dumps({'type': 'hist-cta', 'pid': 'removed'}, sort_keys=True) in ids(view)
    assert json.dumps({'type': 'build-cta', 'pid': 'removed'}, sort_keys=True) not in ids(view)


def test_removed_wizard_process_cannot_resume_into_new_orphan_events(monkeypatch):
    bundle = {'bundle_path': 'A.joblib', 'process_id': 'A', 'dataset': 'synthetic'}
    monkeypatch.setattr(ui, 'AssetStore', lambda *a: SimpleNamespace(get_process=lambda pid: {'deleted': True}))
    monkeypatch.setattr(ui.demo, 'score_timeline', lambda *a, **k: (_ for _ in ()).throw(AssertionError('removed process replayed')))
    # 期望值改變（L1 §8.11）：_built_results 多一個輸出 fleet-line，no_update 數 2→3；意圖不變——已移除的線不能回到結果頁
    assert ui._built_results(1, bundle) == (no_update,) * 3
    assert ui._legacy_result_ready(bundle, 1) is True
    result = ui._run('results', bundle, 'synthetic', 60)
    assert '移除' in str(result[0]) and result[3] == []


def test_dynamic_management_and_monitoring_actions_do_not_share_ids():
    from frontend import fleet
    p = dict(id='A', display_name='process A', dataset='synthetic', area=None, deleted=False)
    asset = dict(process_id='A', display_name='process A', dataset='synthetic', status='alarm', health=.2,
                 version=1, active_incidents=1)
    detail = dict(model_info=dict(process=p, models=[], incidents=[], audit=[]), alarms=[],
                  realtime=dict(points=[], current_status='alarm', current_health=.2, n_alarms=0, has_y_mapping=False))
    mounted = ids(wb.overview(dict(assets=[asset], n_alarm=1)))
    mounted += ids(wb.settings_list([(p, {'version': 1})])) + ids(fleet.detail_panel(detail))
    assert len(mounted) == len(set(mounted))


def test_process_detail_discloses_data_time_without_requiring_chart_hover():
    from frontend import fleet
    rt = dict(current_status='healthy', current_health=.9, n_alarms=0, has_y_mapping=False,
              points=[dict(ts='2026-01-01T00:00:00', start=0, health_index=.9, persisted_alarm=False, region='golden')])
    view = str(fleet._realtime_view(rt))
    assert '圖示資料時間' in view and '2026-01-01T00:00:00' in view
