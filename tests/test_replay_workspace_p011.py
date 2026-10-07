"""P0-11b：工程驗證範圍含儀表無效值（第四步 Q2「放寬」＋指名儀表）。

WHY：3d 已讓無法判讀的時段另外計算、不進比較分母（不擋），但只寫「資料有空白或無效值 N 段」；工程師要知道是哪支
儀表、幾筆、在哪個時段，才能去處理儀表或判斷排除是否合理。逐窗表也不能露出英文代碼 nonfinite_input。
"""
from health_index.deploy.replay_workspace import ReplayWorkspace, reason_text
from p011_fixtures import FEATURES, declaration, declared, fast_config, fx3_frame, fx3_model, utc


def _validated(tmp_path):
    _, registry = fx3_model(tmp_path, fast_config())
    w = ReplayWorkspace(tmp_path / 'ws')
    rec = w.create_snapshot(w.upload('fx3.csv', fx3_frame().to_csv(index=False).encode())['id'], declared(), title='FX3')
    report = w.evaluate(rec['id'], registry, tmp_path, 'v1', declaration())
    inputs = dict(report_id=report['id'], snapshot_id=rec['id'], train_start=utc(0), train_end=utc(149),
                  compare_start=utc(171), compare_end=utc(299))
    candidate = w.build_candidate(w.prepare(inputs)['id'], inputs,
                                  dict(actor='engineer', stable=True, qualified=True, note='依操作紀錄與品檢'))
    v = dict(source='candidate:' + candidate['id'], snapshot_id=rec['id'], start=utc(171), end=utc(299),
             feature_map={c: c for c in FEATURES}, actor='engineer', note='對應已核對', confirmed=True)
    return w, w.validate(v, registry_path=registry, models_dir=tmp_path)


def test_validation_with_invalid_window_names_instrument_and_is_not_blocked(tmp_path):
    """WHY（使用者裁決 Q2 放寬＋指名儀表）：含宣告無效值的時段另計、不擋；檢查清單用橘色（warn）指名儀表、筆數與台灣時間。"""
    w, r = _validated(tmp_path)
    assert r['summary']['unavailable_or_degraded_windows'] == 2 and r['summary']['common_valid_windows'] == 4
    assert r['technical_ready'] is True
    item = next(c for c in r['checks'] if c['code'] == 'invalid_inputs')
    assert item['ok'] is True and item['warn'] is True
    text = item['text']
    assert 'PRES 1 段、共 5 筆' in text and 'TEMP 1 段、共 1 筆' in text
    assert '2026-09-01 11:40～11:59（台灣時間）' in text and '原檔列 232–236' in text
    assert 'nonfinite_input' not in text
    w._recheck(r)  # 可以套用（不因無法判讀而擋）


def test_replay_window_rows_show_chinese_reasons(tmp_path):
    from frontend.replay_workspace import window_rows, report_view
    _, r = _validated(tmp_path)
    rows = window_rows(r)
    assert not any('nonfinite_input' in row['reasons'] for row in rows)
    assert any(row['reasons'] == 'PRES 5 筆無效值（原檔列 232–236）' for row in rows)
    view = str(report_view(r))
    assert 'PRES 1 段、共 5 筆' in view and 'nonfinite_input' not in view


def test_reason_text_keeps_old_reports_readable():
    """WHY：舊報告的時段沒有 invalid_inputs，仍要顯示白話中文；其他代碼照 3d 的對照表。"""
    assert reason_text(dict(reasons=['nonfinite_input'])) == '資料有空白或無效值'
    assert reason_text(dict(reasons=['fwer_unavailable'])) == '加強檢查算不出結果'
    assert reason_text(dict(reasons=['nonfinite_input'], invalid_inputs={
        'p': dict(source='PRES', rows=7, source_rows=[10, 11, 12, 13, 14], last_row=20),
        't': dict(source='TEMP', rows=1, source_rows=[30], last_row=30)})) == \
        'PRES 7 筆無效值（原檔列 10–20 之間）；TEMP 1 筆無效值（原檔列 30）'
    assert reason_text(dict(reasons=[])) == ''
