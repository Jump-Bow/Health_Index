"""P0-11 畫面：時區下拉、時間換算核對、逐參數無效值代碼與量測極限、保存訊息、報告指名儀表。

WHY：後端規則再正確，畫面上看不到、找不到、看不懂，現場就等於沒有：-9999 只在預覽前 8 列之外出現時工程師不知道
要宣告；選錯時區時沒有核對表就看不出差 8 小時；報告只寫「無效」不寫哪支儀表就無從處理。
"""
import datetime as dt
import json

import pandas as pd
import pytest
from dash import Dash, dcc

from frontend import data_workspace as view
from health_index.deploy.data_workspace import DataWorkspace, _zone
from p011_fixtures import FEATURES, UNITS, declaration, declared, fx3_frame, fx3_model, spec


def _calls(root, registry='registry.json', models=None):
    app = Dash(__name__)
    view.register(app, data_dir=root, registry_path=root / registry, models_dir=models or root)
    return {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values()}


def _find(node, wanted):
    if getattr(node, 'id', None) == wanted:
        return node
    children = getattr(node, 'children', None)
    for child in children if isinstance(children, (list, tuple)) else [children]:
        hit = _find(child, wanted) if child is not None else None
        if hit is not None:
            return hit
    return None


def _nodes(node):
    yield node
    children = getattr(node, 'children', None)
    for child in children if isinstance(children, (list, tuple)) else [children]:
        if child is not None and not isinstance(child, str):
            yield from _nodes(child)


def _shown(node):
    """畫面上直接看得到的字（摺起來的 Details 不算）。"""
    if isinstance(node, str):
        return node
    if type(node).__name__ == 'Details':
        return ''
    children = getattr(node, 'children', None)
    return ' '.join(_shown(c) for c in (children if isinstance(children, (list, tuple)) else [children]) if c is not None)


def test_timezone_dropdown_is_curated_and_searchable():
    """WHY：選單裡不能有選了一定報錯、或意思相反的名稱；搜尋台北、UTC+8 要找得到；固定時差選項用直覺的 UTC+08:00 寫法。"""
    zone = _find(view.layout(), 'dm-timezone')
    assert isinstance(zone, dcc.Dropdown) and zone.value == 'Asia/Taipei' and zone.searchable is True
    assert zone.search_order == 'original' and zone.clearable is False
    options = zone.options
    assert options[0]['value'] == 'Asia/Taipei' and '台灣' in options[0]['label']
    assert 'UTC+8' in options[0]['search'] and '台北' in options[0]['search']
    values = [o['value'] for o in options]
    assert len(values) == len(set(values)) and len(values) > 400
    for bad in ('Etc/', 'US/', 'CST6CDT', 'EST', 'Factory', 'ROC', 'PRC', 'GMT+'):
        assert not any(v == bad or v.startswith(bad) for v in values), bad
    fixed = next(o for o in options if o['value'] == 'UTC+08:00')
    assert fixed['label'] == '固定 UTC+08:00（不含日光節約）' and 'UTC+8' in fixed['search']
    assert next(o for o in options if o['value'] == 'UTC-05:00')['label'] == '固定 UTC−05:00（不含日光節約）'
    for value in values:
        tz = _zone(value)
        pd.Timestamp('2026-07-01 08:00').tz_localize(tz)


def test_clock_check_callback_shows_assumption_and_taipei_column(tmp_path):
    calls = _calls(tmp_path)
    parsed = dict(edges=dict(rows=[2, 3, 4, 299, 300, 301],
                             values={'時間': ['2026-09-01 08:00:00', '2026-09-01 08:01:00', '2026-09-01 08:02:00',
                                             '2026-09-01 12:57:00', '2026-09-01 12:58:00', '2026-09-01 12:59:00']}))
    out = str(calls['clock_check'](parsed, '時間', 'UTC'))
    assert '時間換算核對' in out and '台灣時間' in out and '原檔列' in out and 'UTC' in out
    assert '2026-09-01 16:00' in out  # 選 UTC 時，台灣時間欄比原始時間多 8 小時，一眼看得出
    assert '第 2 列' in out
    bad = str(calls['clock_check'](parsed, '時間', 'Etc/GMT+8'))
    assert 'UTC−8' in bad and 'Traceback' not in bad
    assert calls['clock_check'](None, '時間', 'UTC') == ''


def test_parse_file_edges_never_break_preview(tmp_path):
    """WHY：Excel 只有時間的儲存格（datetime.time）、日期、空白不能讓整個預覽壞掉；值一律轉成字串。"""
    from openpyxl import Workbook
    import io
    wb = Workbook(); ws = wb.active; ws.title = 'D'
    ws.append(['time', 'P', 'Q'])
    rows = [dt.time(8, 0), dt.date(2026, 9, 1), None, 3.5, dt.datetime(2026, 9, 1, 8, 0), '2026-09-01 08:05:00', 'x']
    for i, r in enumerate(rows):
        ws.append([r, float(i) if i != 2 else -9999.0, 'Bad Input' if i == 6 else 1.0])
    buf = io.BytesIO(); wb.save(buf)
    w = DataWorkspace(tmp_path); u = w.upload('e.xlsx', buf.getvalue())
    parsed, _, message = _calls(tmp_path)['parse_file'](1, u['id'], 'D', 1, 'utf-8-sig', ',')
    assert '預覽已就緒' in str(message)
    edges = parsed['edges']
    assert edges['rows'] == [2, 3, 4, 6, 7, 8]
    assert all(isinstance(v, str) for v in edges['values']['time'])
    assert edges['values']['time'][0] == '08:00:00' and edges['values']['time'][-2:] == ['2026-09-01 08:05:00', 'x']
    assert parsed['raw_range']['P'] == [-9999.0, 4, 6.0, 8]
    assert parsed['raw_range']['Q'] == [1.0, 2, 1.0, 2]


def test_declaration_fields_per_parameter_and_fullwidth():
    """WHY（使用者裁決 Q1）：代碼逐參數填，一格可以填多個，用「、」或逗號（含全形）分開；完全沒填就是沒宣告。"""
    assert view.declaration_fields([dict(source='P', unit='bar', codes='', low='', high=' ')]) == {}
    assert view.declaration_fields([dict(source='P', unit='bar')]) == {}
    got = view.declaration_fields([dict(source='P', codes='−9999，99999', low='0', high=''),
                                   dict(source='T', codes='-9999、-99999、99999', low=None, high='200'),
                                   dict(source='F', codes=' ', low='', high='')])
    assert got == dict(invalid_codes={'P': ['-9999', '99999'], 'T': ['-9999', '-99999', '99999']},
                       valid_ranges={'P': ['0', None], 'T': [None, '200']})


def test_units_table_prefills_default_codes_keeps_inputs_and_shows_raw_extremes(tmp_path):
    """WHY：預覽只有 8 列；看不到 -9999 時工程師根本不知道要宣告。預設帶入 -9999、-99999、99999（使用者裁決 Q1，
    不含 9999），增刪參數時已填的單位、代碼、上下限都要保留。

    期望值改變（D1）：單位表多一欄點位描述；增刪參數時已填的描述也要保留（與單位、代碼同一條 WHY）。"""
    calls = _calls(tmp_path)
    parsed = dict(raw_range={'PRES': [-9999.0, 232, 5.9, 40], 'TEMP': [47.1, 10, 99999.0, 264]})
    rows = calls['units'](['PRES'], [], parsed)
    assert rows == [dict(source='PRES', unit='', codes=view.DEFAULT_CODES_TEXT, raw_min='-9999（第 232 列）',
                         raw_max='5.9（第 40 列）', low='', high='', description='')]
    assert view.DEFAULT_CODES_TEXT == '-9999、-99999、99999'
    rows[0].update(unit='bar', codes='-9999', low='0', high='25', description='反應器出口壓力')
    again = calls['units'](['TEMP', 'PRES'], rows, parsed)
    assert again[1] == dict(source='PRES', unit='bar', codes='-9999', raw_min='-9999（第 232 列）',
                            raw_max='5.9（第 40 列）', low='0', high='25', description='反應器出口壓力')
    assert again[0]['raw_max'] == '99999（第 264 列）'
    assert again[0]['description'] == ''  # 新加的參數描述是空的，不沿用別欄
    layout = str(view.layout())
    assert '量測下限' in layout and '量測上限' in layout and '不要填規格界限' in layout and '儀表無效值' in layout


def _save(calls, parsed, upload_id, unit_rows, confirm=None, zone='Asia/Taipei'):
    return calls['save_snapshot'](1, parsed, upload_id, None, 1, 'utf-8-sig', ',', 'FX3', '時間', zone, 60, '機台', None,
                                  '產品', None, None, 'steady', None, None, list(FEATURES), unit_rows, confirm)


def _parsed(upload_id):
    return dict(upload_id=upload_id, parse=dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','))


def _rows(**override):
    rows = [dict(source=c, unit=UNITS[c], codes=view.DEFAULT_CODES_TEXT, low='', high='') for c in FEATURES]
    for row in rows:
        row.update(override.get(row['source'], {}))
    return rows


def test_save_message_lists_per_column_hits_runs_and_new_version(tmp_path):
    """WHY：撞號（例如合法值剛好等於代碼）只有逐參數列出筆數才看得出來；宣告了但 0 命中時要講清楚沒有任何一筆被標為無效；
    第一次保存時沒有『沒宣告的版本』，不提（TF-2 (e)，取代 P0-11 審查 F-S8）。"""
    w = DataWorkspace(tmp_path); calls = _calls(tmp_path)
    u = w.upload('fx3.csv', fx3_frame().to_csv(index=False).encode())
    message_view = _save(calls, _parsed(u['id']), u['id'], _rows())[0]
    message = str(message_view)
    assert '資料版本已保存' in message
    assert 'PRES 5 筆' in message and '-9999 5 筆' in message and '1 處連續' in message and '最長 5 列' in message
    assert 'TEMP 1 筆' in message and '99999 1 筆' in message
    assert '整個評分時段' in message and '無法判讀' in message
    clean = fx3_frame(); clean.loc[230:234, 'PRES'] = 3.0; clean.loc[262, 'TEMP'] = 50.0
    u2 = w.upload('clean.csv', clean.to_csv(index=False).encode())
    zero_view = _save(calls, _parsed(u2['id']), u2['id'], _rows())[0]
    zero = str(zero_view)
    # TF-2 (e)：第一次保存時並沒有「沒宣告的版本」，不再說「新的資料版本（和沒宣告的版本不同）」
    assert '新的資料版本' not in zero and '沒宣告的版本' not in zero
    assert '沒有符合' in zero and '沒有任何一筆被標為無效' in zero and '-9999' in zero
    # 九關更新 §3.4（檢視 D1）WHY：沒有命中時那一長串「已記錄你宣告的代碼…」逐個參數列（60 個參數時約 722 像素高、佔滿一個畫面），
    # 把上面的「下一步」與下面的按鈕推出畫面；收進「展開看每個參數的代碼」，主畫面只留一句。有命中的那一支照舊攤開（上面的 message）。
    details = [d for d in _nodes(zero_view) if type(d).__name__ == 'Details']
    assert len(details) == 1 and str(details[0].children[0].children) == '展開看每個參數的代碼', details
    assert '-9999' in str(details[0]) and '-9999' not in _shown(zero_view) and '沒有任何一筆被標為無效' in _shown(zero_view)
    assert not [d for d in _nodes(message_view) if type(d).__name__ == 'Details']


def test_suspected_excursion_needs_checkbox_before_save(tmp_path):
    """WHY（使用者裁決 Q5）：量測極限被填成接近規格的值、數值逐步越界時，同時醒目提醒，且必須勾選
    「我確認這是儀表量程，不是規格界限」才能保存；沒勾不保存。"""
    import numpy as np
    from p011_fixtures import fx3_clean
    v = fx3_clean(); v[:, 2] = np.linspace(3, 14, len(v)) + np.random.default_rng(3).normal(0, .05, len(v))
    w = DataWorkspace(tmp_path); calls = _calls(tmp_path)
    u = w.upload('drift.csv', fx3_frame(v).to_csv(index=False).encode())
    rows = _rows(PRES=dict(low='0', high='10'))
    blocked = _save(calls, _parsed(u['id']), u['id'], rows, [])
    assert '尚未保存' in str(blocked[0]) and '看起來像真實的製程偏移' in str(blocked[0])
    assert w.snapshots() == []
    assert blocked[4] == {}  # 勾選框出現
    saved = _save(calls, _parsed(u['id']), u['id'], rows, ['confirmed'])
    assert '資料版本已保存' in str(saved[0]) and '看起來像真實的製程偏移' in str(saved[0])
    assert len(w.snapshots()) == 1
    # WHY：保存成功後勾選必須清掉、勾選框收起；否則同一份檔案只改時區或標題再保存時，會悄悄沿用上一次的確認，
    # Q5「每次都必須勾選才能保存」的關卡就被繞過。
    assert saved[4] == {'display': 'none'} and saved[5] == []


def test_editing_units_table_clears_range_confirmation(tmp_path):
    """WHY（使用者裁決 Q5）：代碼或量測極限一改，上一次「我確認這是儀表量程」的勾選就不算數，必須重新確認；
    若改表後勾選被沿用，新填的、可能是規格界限的數字就不必再確認即可保存。"""
    calls = _calls(tmp_path)
    assert calls['reset_range_confirmation'](_rows(PRES=dict(low='0', high='10'))) == []
    assert calls['reset_range_confirmation']([]) == []


def test_report_view_lists_unknown_windows_by_instrument(tmp_path):
    """WHY：報告只寫「無效」不寫哪支儀表就無從處理；也不能露出英文代碼 nonfinite_input。舊報告照常顯示。"""
    _, registry = fx3_model(tmp_path)
    w = DataWorkspace(tmp_path / 'ws')
    rec = w.create_snapshot(w.upload('fx3.csv', fx3_frame().to_csv(index=False).encode())['id'], declared(), title='FX3')
    report = w.evaluate(rec['id'], registry, tmp_path, 'v1', declaration())
    text = str(view.report_view(report))
    assert '有 2 個時段無法判讀' in text and 'PRES 1 個時段、共 5 筆無效值' in text
    assert '原檔列 232–236' in text and '11:40' in text
    assert '-9999' in text and '無效值宣告' in text
    assert 'nonfinite_input' not in text


def test_report_view_discloses_interrupted_persistence():
    report = dict(id='r', created_at='now', title='T', limitations='X only',
        snapshot=dict(id='s1', mapping=dict(timezone='Asia/Taipei'), summary=dict(start='2026-01-01T00:00:00+00:00', end='2026-01-02T00:00:00+00:00')),
        model=dict(id='m', version=1, display_name='L', sha256='h'),
        declaration=dict(machine='M1', product='A', actor='e', note='n'),
        result=dict(points=[], segments=[], status='partial', valid_windows=3, raw_alarm_windows=2,
                    persisted_alarm_windows=0, excluded_rows=0, unavailable_windows=1, settings=dict(window=4),
                    interrupted_by_unavailable=2))
    text = str(view.report_view(report))
    assert '有 2 個超標時段緊鄰「無法判讀」的時段' in text and '系統無法判斷' in text and 'pg-notice warning' in text


def test_snapshot_info_local_time_and_legacy_trap_warning(tmp_path):
    """WHY：資料起訖要能用當地時間核對；舊快照若用了 Etc/GMT+8、EST 這類名稱，要明講可能差了幾小時。"""
    w = DataWorkspace(tmp_path); calls = _calls(tmp_path)
    rec = w.create_snapshot(w.upload('fx3.csv', fx3_frame().to_csv(index=False).encode())['id'], declared(), title='FX3')
    info = str(calls['selected_snapshot'](rec['id'])[0])
    assert '2026-09-01 08:00' in info and 'Asia/Taipei' in info and 'UTC' in info and '00:00' in info
    assert '依宣告標為無效：PRES 5、TEMP 1' in info
    assert view.local_span(rec['summary'], 'UTC+08:00').startswith('2026-09-01 08:00')
    legacy = w.create_snapshot(w.upload('t.csv', fx3_frame().assign(時間=lambda f: f['時間'] + '+08:00').to_csv(index=False).encode())['id'],
                               spec(timezone='Etc/GMT+8'), title='legacy')
    assert legacy['mapping']['timezone'] == 'Etc/GMT+8'  # 時間已寫時差：時區不影響換算，所以可以保存
    warn = str(calls['selected_snapshot'](legacy['id'])[0])
    assert 'UTC−8' in warn and '相反' in warn
