"""AF3：建模精靈第①～④關改成以化驗切批（設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版 §0.2、§2.0～§2.3；
施工圖 docs/handoff/specs/W3a.md §1.2 AF3 列、§2.3、§4.9、§10；主代理 2026-11-01 對第⑧、⑨關的擇定 (1)）。

WHY 總述（Rule 9）：每一筆例行化驗值配它之前一段製程資料當一批，是分析師的做法（需求檔第 8 節）。畫面若讓人選到沒有化驗值的
資料版本、用錯時區解讀框選的時間、看不出哪些化驗沒用與為什麼、或把「同一天另有加測」說成例行那筆有錯，分析師就會拿錯的批
建模；第⑤～⑦關要能接著用新的切批結果；舊的第⑧關會用固定時長重切測試區間（示範資料直接出錯、自家資料的測試批一筆化驗值
都沒有），這一版要白話擋下，不能默默算出錯的驗證。

新模組（frontend.batch_overview）與新函式只在測試裡取，未改的程式上每條各自紅在「沒有這個函式／callback」。
callback 照 tests/test_batch_onboarding.py 的寫法從 demo_app 取本體直接呼叫。畫面互動與外觀另標 NOT VERIFIED-visual。
"""
import importlib
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import dash_table, no_update
from dash.development.base_component import Component

import lab_fixtures as fx
from frontend import batch_wizard as bw

TZ = 'Asia/Taipei'
SKIP = (8, 12, 24, 25, 26)  # 第 8 天的例行是無效值代碼；第 12、24、25、26 天沒有例行（24～26 天只有 14:00 的加測）
ROUTINE_DAYS = [d for d in range(30) if d not in SKIP]
EMPTY = {'modeling': [], 'excluded': []}


def callback(name):
    from frontend.demo_app import app
    return next(c['callback'].__wrapped__ for c in app.callback_map.values()
                if c.get('callback') and c['callback'].__name__ == name)


def _bo():
    return importlib.import_module('frontend.batch_overview')


def _lb():
    return importlib.import_module('health_index.batch_avm.lab_batches')


def _m(day, hhmm='04:00'):
    h, m = hhmm.split(':')
    return int(day) * 1440 + int(h) * 60 + int(m)


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, 'children', None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    if isinstance(node, str):
        return node
    return ' '.join(str(c.children) for c in _walk(node) if isinstance(getattr(c, 'children', None), str))


def _table(node):
    hits = [c for c in _walk(node) if isinstance(c, dash_table.DataTable)]
    assert len(hits) == 1
    return hits[0]


def _settings(q1, **changes):
    s = dict(bw.settings_defaults(q1))
    s.update(changes)
    return s


def _draft(q1, settings, intervals=EMPTY, trend=('P01',)):
    return callback('_bw_draft')(q1, settings['cadence'], settings['extent'], settings['window'], settings['delay'],
                                 settings['tol'], settings['perparam'], intervals, list(trend))


def _cut(q1, settings, params, intervals=EMPTY):
    return callback('_bw_cut')(1, q1, settings['cadence'], settings['extent'], settings['window'], settings['delay'],
                               settings['tol'], settings['perparam'], intervals, list(params))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """一份 2025-01-01 起 30 天、10 分鐘格點的自家資料版本（台灣時區、有運轉狀態欄）：每天 04:00 例行；01-06 04:30 重量
    （同一天另有加測）；01-04 02:30 另有一筆（那天的例行之前 2 小時內還有化驗，△）；01-09 的例行是無效值代碼；01-13 缺例行；
    01-25～01-27 只有 14:00 的加測（連續 3 天缺例行）；01-21 06:00～12:00 停機（01-22 那一批含停機）；01-16 08:00～12:00 的
    P02 是空格（01-17 那一批 P02 不完整）。有效化驗 30 筆（例行 25、加測 5）、無效值代碼 1 筆。另一份沒有化驗值的資料版本。
    環境變數指到這次測試的資料夾（W3a §6.0）。"""
    from health_index.deploy import workspace_datasets as wsd
    root = tmp_path / 'ws'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()
    grid = fx.process_grid(days=30, start='2025-01-01',
                           mode_runs=[(fx.row_of('2025-01-21 06:00'), fx.row_of('2025-01-21 12:00'), 'maintenance')],
                           holes=[('P02', fx.row_of('2025-01-16 08:00'), fx.row_of('2025-01-16 12:00'))])
    minutes = ([_m(d) for d in ROUTINE_DAYS] + [_m(5, '04:30'), _m(8)] + [_m(d, '14:00') for d in (24, 25, 26)]
               + [_m(3, '02:30')])
    status = ['valid'] * len(ROUTINE_DAYS) + ['valid', 'invalid_code', 'valid', 'valid', 'valid', 'valid']
    grid, left = fx.place_lab(grid, fx.samples_at(minutes, status=status))
    assert left == []
    _s, rec, names = fx.own_snapshot(root, grid, descriptions={'P01': '主進料流量'}, title='A 線 1 月')
    _s2, plain, _n2 = fx.own_snapshot(root, fx.process_grid(days=30, start='2025-01-01'), lab={}, title='沒有化驗')
    yield dict(root=root, rec=rec, plain=plain, name=names['L1'], source=f"ws:{rec['id']}")
    wsd.clear_cache()


def _q1(ws):
    return bw.load_source(ws['source'], 'L1', '純度')


def _no_zone_version(root):
    """原檔時間寫了時差、匯入時沒選時區的資料版本（D1 只在有沒寫時差的時間時才要時區）。"""
    from health_index.deploy.data_workspace import DataWorkspace
    grid = fx.process_grid(days=8, start='2025-01-01')
    grid, _ = fx.place_lab(grid, fx.samples_at([_m(d) for d in range(8)]))
    grid['時間'] = grid['時間'] + '+08:00'
    mapping = fx.snapshot_mapping(grid, lab={'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'}})
    mapping['timezone'] = None
    store = DataWorkspace(root)
    up = store.upload('nozone.csv', grid.to_csv(index=False).encode('utf-8'))
    return store.create_snapshot(up['id'], mapping, title='沒記時區')


def _stage_values(output_id):
    """「改了要清掉」那幾個 callback 裡，有寫 output_id 的那一個：{元件: 清成什麼}。"""
    from frontend.demo_app import app
    for c in app.callback_map.values():
        if c.get('callback') and c['callback'].__name__ == 'clear_stage':
            outs = [o.component_id for o in c['output']]
            if output_id in outs:
                return dict(zip(outs, c['callback'].__wrapped__(*([None] * len(c['inputs'])))))
    raise AssertionError(output_id)


# ---------------------------------------------------------------- 第①關
def test_step1_lists_versions_with_lab_values_and_explains_which_clock_routine_times_use(ws, monkeypatch):
    """WHY（設計 §2.1、W3a §1.2 (1)、§10 風險 8、10a）：選到沒有化驗值的資料版本就切不出任何批——下拉裡要看得出來、選不了、
    說明怎麼補；例行時刻用資料版本記錄的時區算（那是原檔時間沒寫時差時用的時區，不一定是工廠的時鐘），畫面不寫，分析師
    對不上「每天幾點取樣」；示範資料不分時區（當成 UTC），不寫會被當成台灣時間。既有測試沒有覆蓋第①關的新選單。
    修正回合：沒記時區的資料版本判斷不出每天幾點取樣，下拉裡就不能選、說明寫白話（原本寫「例行時刻用 None 算」）；化驗值欄
    整欄空白的版本也不能選；現場沒有示範資料時不預選示範資料，有可選的資料版本就預選第一份（照連續監控精靈的做法，否則一打開
    就是「TEP 資料未就緒…請下載」）；沒選資料來源時不出錯。"""
    nozone = _no_zone_version(ws['root'])
    empty = fx.own_snapshot(ws['root'], fx.process_grid(days=8, start='2025-01-01').assign(Y1=''), title='化驗欄全空')[1]
    options = {o['value']: o for o in bw.source_options()}
    assert {'tep_tp', 'tep_fleet'} <= set(options)
    good, plain = options[ws['source']], options[f"ws:{ws['plain']['id']}"]
    assert not good.get('disabled') and 'A 線 1 月' in good['label'] and '純度' in good['label']
    assert plain['disabled'] is True and '沒有化驗值，請到資料管理重新匯入並宣告化驗欄' in plain['label']
    assert options[f"ws:{empty['id']}"]['disabled'] is True and '沒有任何有效的化驗值' in options[f"ws:{empty['id']}"]['label']
    zone = options[f"ws:{nozone['id']}"]
    assert zone['disabled'] is True and '沒有記錄時區' in zone['label'] and '原始時間的時區' in zone['label']
    zone_note = _text(callback('_bw_source_choices')(f"ws:{nozone['id']}")[4])
    assert 'None' not in zone_note and '沒有記錄時區' in zone_note
    with pytest.raises(ValueError, match='沒有記錄時區'):
        bw.load_source(f"ws:{nozone['id']}", 'L1', '純度')
    machines, machine, items, item, note = callback('_bw_source_choices')(ws['source'])
    assert [o['value'] for o in machines] == ['L1'] and machine == 'L1'
    assert [o['value'] for o in items] == ['純度'] and item == '純度'
    assert '30 筆' in items[0]['label'] and '%' in items[0]['label'] and '沒有規格上下限' in items[0]['label']
    assert '例行時刻用 Asia/Taipei 算' in _text(note) and '原始時間的時區' in _text(note)
    # 時區照資料管理的寫法顯示（固定時差寫明不含日光節約；修正回合 F15）
    assert '例行時刻用 固定 UTC+08:00（不含日光節約） 算' in bw.zone_note('UTC+08:00', demo=False)
    machines, machine, items, item, note = callback('_bw_source_choices')('tep_fleet')
    assert [o['value'] for o in machines] == ['A', 'B'] and [o['value'] for o in items] == ['Y']
    assert '示範資料每 20 分鐘一筆化驗，已依此帶入；自家資料預設 24 小時。' in _text(note)
    assert '示範資料不分時區' in _text(note)
    unset = callback('_bw_source_choices')(None)
    assert unset[:4] == ([], None, [], None) and '請先選資料來源' in _text(unset[4])  # 還沒選：不出錯、不說「找不到」
    from health_index.deploy import demo as demo_mod
    sources = callback('_bw_sources')
    # 第三輪（程式複驗者 S1）：有示範資料時，示範選項照舊能選（只有這台電腦沒有示範資料時才停用）
    monkeypatch.setattr(demo_mod, 'demo_data_ready', lambda: True)
    ready_opts = [o for o in bw.source_options() if o['value'] in ('tep_tp', 'tep_fleet')]
    assert len(ready_opts) == 2 and not any(o.get('disabled') or '這台電腦沒有示範資料' in o['label'] for o in ready_opts)
    # 值還可以選時不送值：Dash 不比較新舊值，送回同一個值也會清掉已載入的資料與之後每一關（回到精靈時不能清）
    assert sources('batchwiz', 'tep_tp')[1] is no_update and sources('home', 'tep_tp') == (no_update, no_update)
    monkeypatch.setattr(demo_mod, 'demo_data_ready', lambda: False)
    assert bw.initial_source() is None
    # 第三輪（畫面複驗者 R1）：這台電腦沒有示範資料時，示範選項照列（比照連續監控精靈）但不能選、寫明原因；能選的話，
    # 一點就是給開發者看的「TEP 資料未就緒…請自 GitHub 下載」
    demo_opts = [o for o in bw.source_options() if o['value'] in ('tep_tp', 'tep_fleet')]
    assert len(demo_opts) == 2 and all(o.get('disabled') is True and '這台電腦沒有示範資料' in o['label'] for o in demo_opts)
    opts, value = sources('batchwiz', 'tep_tp')
    assert value == ws['source'] and {'tep_tp', 'tep_fleet'} <= {o['value'] for o in opts}  # 示範選項照列（比照連續監控）
    from health_index.deploy import workspace_datasets as wsd
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(ws['root'] / 'empty'))
    wsd.clear_cache()
    assert sources('batchwiz', 'tep_tp')[1] is None  # 沒有示範資料、也沒有可選的資料版本：不預選


def test_step1_labels_are_required_and_the_data_sets_the_step2_defaults(ws, monkeypatch):
    """WHY（設計 §2.1、§2.2、K2；AF3 擇定 c）：線別、產品別、料號別之後是模型名稱，空的或太長就不能往下走，但它們不篩資料、
    不重切；第②關的預設要照資料帶入——自家資料例行間隔與每批長度 24 小時、延遲 0、前後 4 小時、90%，示範資料 20 分鐘：
    示範資料若用 24 小時的批，一批會跨 72 筆化驗。點位描述要跟著參數名出現在第③關。既有測試沒有覆蓋。"""
    out = callback('_bw_load')(1, ws['source'], 'L1', '純度')
    q1, msg, popts, pvals = out[:4]
    assert q1['name'] == ws['name'] and q1['item'] == '純度' and q1['timezone'] == TZ and q1['unit'] == '小時'
    assert pvals == list(fx.PARAMS) and popts[0]['label'].strip().startswith('P01（主進料流量')
    assert out[6:12] == (24.0, 'fixed', 24.0, 0.0, 4.0, 90.0)
    assert out[13] == EMPTY
    assert '小時' in _text(out[12]) and '暫定' in _text(out[12])
    assert '例行時刻用 Asia/Taipei 算' in _text(out[12]) and '示範資料不分時區' not in _text(out[12])
    assert '當地時間' in msg and '相鄰兩筆化驗相隔時間的常見值' in msg
    demo = callback('_bw_load')(1, 'tep_tp', 'M0', 'Y')
    assert demo[0]['unit'] == '分鐘' and demo[6:12] == (20.0, 'fixed', 20.0, 0.0, 3.333, 90.0)
    assert '示範資料不分時區' in _text(demo[12]) and '當地時間' not in demo[1]  # 示範資料不分時區，不寫當地時間
    wrong = callback('_bw_load')(1, ws['source'], 'L1', '濁度')[1]  # 沒有這個化驗項目：後端的句子結尾已有「。」
    assert '濁度' in wrong and '。。' not in wrong
    grid, _ = fx.place_lab(fx.process_grid(days=8, start='2025-01-01'), fx.samples_at([_m(3)]))
    one = fx.own_snapshot(ws['root'], grid, title='只有一筆化驗')[1]
    few = callback('_bw_load')(1, f"ws:{one['id']}", 'L1', '純度')[1]
    assert '化驗太少，算不出建議的例行間隔' in few and '預設' in few and '常見值' not in few
    line = callback('_bw_line_default')
    assert line('L1', '', None) == ('L1', 'L1')
    assert line('L1', 'M0', 'M0') == ('L1', 'L1')  # 換了資料來源：上一次自動帶的機台名換成新的（畫面走查發現）
    assert line('L1', '我自己打的', 'M0') == (no_update, no_update)
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next', triggered=[{'value': 1}]))
    nav = callback('_bw_nav')
    base = [1, 0, 0, 1, q1, 'L1', [], None, None, None, None, [], [], '', None, []]
    step, message = nav(*base, '', 'A', 'P-1', None)
    assert step == 1 and '線別' in message
    step, message = nav(*base, 'L1', 'A' * 41, 'P-1', None)
    assert step == 1 and '40' in message
    assert nav(*base, 'L1', 'A', 'P-1', None)[0] == 2
    assert nav(*[*base[:4], None, *base[5:]], 'L1', 'A', 'P-1', None)[0] == 1  # 還沒載入
    assert bw.labels_ok('L1', 'A', 'P-1') and not bw.labels_ok('L1', ' ', 'P-1')


# ---------------------------------------------------------------- 第②關
def test_step2_counts_follow_the_settings_and_the_boxes_and_say_what_a_box_covers(ws, monkeypatch):
    """WHY（設計 §2.2 S3、§0.2；W3a §1.2 (2)(4)(5)）：分析師一改設定、一框區間，就要看到每段有幾批、例行與加測各幾筆，不然
    要到第④關才發現框錯；「含停機或開機穩定期」的批數一定要看得到（轉檔工具標成轉換的開機期會讓不少批不能用）；框的是時窗、
    不是化驗點；延遲旁要寫「可能差 4～8 小時（待確認）」；設定算不出批時要白話說明、第②關不能往下走。畫面上的數字要等於
    後端算的數字。既有測試沒有覆蓋第②關。"""
    q1 = _q1(ws)
    s = _settings(q1)
    draft, fig, hist, summary, listing = _draft(q1, s)
    assert draft['ok'] is True
    lb = _lb()
    res = bw.draft_result(q1, s, EMPTY)
    by = res['summary']['by_reason']
    text = _text(summary)
    assert f"例行化驗 {res['summary']['n_routine']} 筆" in text and f"可用 {by['usable']}" in text
    assert f"含停機或開機穩定期 {by.get('not_steady', 0)}" in text and f"加測 {res['summary']['n_extra']} 筆" in text
    assert f"缺例行 {res['summary']['n_missing_slots']} 天" in text
    assert by.get('not_steady', 0) >= 1  # 第 22 天那一批含停機
    assert '第④關會逐個參數檢查' in text  # 第②關 params=()：資料不完整只看列數
    # 修正回合：缺例行寫「例行時刻 ±4 小時」，畫面要寫系統估的例行時刻是幾點（後端 summary.phase）
    assert '系統估的例行時刻：每天約 04:00' in text
    # 第三輪（程式審查者的 N12）：04:00 例行、容許 4 小時時時段分界剛好是 00:00，從分界起算和照牆鐘算得到同一個數，抓不到
    # 算錯；另用每天 08:00 例行的一份資料（分界 04:00）
    grid8, _left = fx.place_lab(fx.process_grid(days=12, start='2025-01-01'), fx.samples_at([_m(d, '08:00') for d in range(12)]))
    rec8 = fx.own_snapshot(ws['root'], grid8, title='八點例行')[1]
    q8 = bw.load_source(f"ws:{rec8['id']}", 'L1', '純度')
    assert '系統估的例行時刻：每天約 08:00' in _text(_draft(q8, _settings(q8))[3])
    from frontend.batch_wizard import layout
    page = _text(layout())
    assert '可能差 4～8 小時（待確認），可在這裡調整' in page and '框選框的是每一批的時窗' in page
    assert '只畫前 4 個' in page and '每個參數至少要有多少有效資料（%' in page  # 設計 §2.2：走勢 1～4 個參數
    utc = _bo().to_utc_iso
    box = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-01-16 00:00', TZ)]], 'excluded': []}
    d2, _f, _h, summary2, listing2 = _draft(q1, s, box)
    res2 = bw.draft_result(q1, s, box)
    per = res2['summary']['per_interval'][0]
    assert per['usable'] < by['usable'] and f"可用 {per['usable']} 批" in _text(listing2)
    assert '建模區間 1：2025-01-01 00:00 ～ 2025-01-16 00:00' in _text(listing2)
    assert f"不在建模區間 {res2['summary']['by_reason']['outside_intervals']}" in _text(summary2)
    exc = {'modeling': [], 'excluded': [[utc('2025-01-10 00:00', TZ), utc('2025-01-11 00:00', TZ)]]}
    res3 = bw.draft_result(q1, s, exc)
    assert res3['summary']['by_reason']['in_excluded'] == 2  # 那天取樣的、和隔天時窗涵蓋那天的
    assert '碰到排除區間 2' in _text(_draft(q1, s, exc)[3])
    bad, _f, _h, why, _l = _draft(q1, _settings(q1, tol=12.0))
    assert bad['ok'] is False and '例行間隔的一半' in _text(why)
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next', triggered=[{'value': 1}]))
    step, message = callback('_bw_nav')(1, 0, 0, 2, q1, 'L1', [], None, None, None, None, [], [], '', None, [],
                                        'L1', 'A', 'P-1', bad)
    assert step == 2 and message
    assert callback('_bw_nav')(1, 0, 0, 2, q1, 'L1', [], None, None, None, None, [], [], '', None, [],
                               'L1', 'A', 'P-1', draft)[0] == 3
    other = {**draft, 'name': 'ws-' + 'b' * 32 + '-m1'}  # 試算是別份資料的（剛換了資料、還沒重算完）：不放行
    assert callback('_bw_nav')(1, 0, 0, 2, q1, 'L1', [], None, None, None, None, [], [], '', None, [],
                               'L1', 'A', 'P-1', other)[0] == 2
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    demo_text = _text(_draft(demo, _settings(demo), trend=('xmeas01',))[3])
    assert '停機的時段也算在缺例行裡' in demo_text and '停機的日子' not in demo_text  # 例行間隔 20 分鐘：不是「日子」
    assert '系統估的例行時刻：每個例行間隔（20 分鐘）裡約第' in demo_text
    # 沒有運轉狀態欄時：停機的日子也算在缺例行裡（W3a §4.5）
    from health_index.deploy import workspace_datasets as wsd
    grid = fx.process_grid(days=10, start='2025-01-01')
    grid, _ = fx.place_lab(grid, fx.samples_at([_m(d) for d in range(10)]))
    _st, rec, names = fx.own_snapshot(ws['root'] / 'nomode', grid, mode_column=None, title='沒有模式欄')
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(ws['root'] / 'nomode'))
    wsd.clear_cache()
    q2 = bw.load_source(f"ws:{rec['id']}", 'L1', '純度')
    nomode = _text(_draft(q2, _settings(q2))[3])
    assert '停機的日子也算在缺例行裡' in nomode and '含停機或開機穩定期 0' in nomode  # 0 也要寫出來（W3a §1.2 (4)）


def test_step2_boxes_are_read_as_local_time_stored_as_utc_and_deleted_only_by_a_click(ws, monkeypatch):
    """WHY（設計 §2.2）：分析師看的是當地時間（PI 匯出就是），框選與手打的起訖要照這份資料的時區換成 UTC 存；照 UTC 存會讓每段
    整整差 8 小時，邊上的批換邊；起不早於迄、打錯格式要白話擋下、不改既有的區間；重新掛上的刪除鈕（值 0）不是點擊。"""
    q1 = _q1(ws)
    start, end = callback('_bw_box')({'range': {'x2': ['2025-01-10 03:25:41.12', '2025-01-12 00:00']}})
    assert (start, end) == ('2025-01-10 03:25', '2025-01-12 00:00')
    assert callback('_bw_box')(None) == (no_update, no_update)
    edit = callback('_bw_intervals')
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-add-model', triggered=[{'value': 1}]))
    store, msg = edit(1, 0, [], '2025-01-10 00:00', '2025-01-20 00:00', EMPTY, q1)
    assert store['modeling'] == [['2025-01-09T16:00:00+00:00', '2025-01-19T16:00:00+00:00']] and store['excluded'] == []
    # 成功的訊息不能是紅字（紅字只給錯誤）；第②關這一格本身不用紅字的樣式
    red = 'pg-inline-feedback'
    box = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bw-interval-msg')
    assert box.className != red and red not in str(msg)
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-add-exclude', triggered=[{'value': 1}]))
    store, _msg = edit(1, 1, [], '2025-01-12 00:00', '2025-01-13 00:00', store, q1)
    assert store['excluded'] == [['2025-01-11T16:00:00+00:00', '2025-01-12T16:00:00+00:00']]
    for a, b, word in (('2025-01-13 00:00', '2025-01-12 00:00', '早於'), ('明天', '2025-01-12 00:00', '看不懂')):
        same, why = edit(1, 2, [], a, b, store, q1)
        assert same is no_update and word in _text(why) and red in str(why)  # 錯誤才是紅字
    # 手打寫了時差的時間照它的時差，不再當成當地時間
    aware, _msg = edit(1, 3, [], '2025-01-10 00:00+00:00', '2025-01-11 00:00+00:00', EMPTY, q1)
    assert aware['excluded'] == [['2025-01-10T00:00:00+00:00', '2025-01-11T00:00:00+00:00']]
    delete = {'type': 'bw-iv-del', 'kind': 'modeling', 'index': 0}
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id=delete, triggered=[{'value': 0}]))
    assert edit(1, 1, [0, 0], '', '', store, q1)[0] is no_update
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id=delete, triggered=[{'value': 1}]))
    kept, _msg = edit(1, 1, [1, 0], '', '', store, q1)
    assert kept == {'modeling': [], 'excluded': store['excluded']}
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-add-model', triggered=[{'value': 1}]))
    assert edit(1, 0, [], '2026-01-01 01:00', '2026-01-01 05:00', EMPTY, demo)[0]['modeling'] == [
        ['2026-01-01T01:00:00+00:00', '2026-01-01T05:00:00+00:00']]  # 示範資料不分時區（當成 UTC）


def test_step2_picture_uses_local_time_and_shows_each_kind_of_lab_sample(ws):
    """WHY（設計 §2.2、K3）：分析師看著整段走勢框期間，圖的時間軸要是當地時間（化驗點要落在約 04:00）；化驗點依例行可用、
    例行未用、停機中取樣、加測、無效值分色，才看得出哪幾天的化驗沒用；停機那段不連線、灰底，才不會把停機的讀值看成製程；
    兩張直方圖看得出例行時刻與相隔時間；拖曳是左右框時間（框選），不是放大。"""
    q1 = _q1(ws)
    box = {'modeling': [[_bo().to_utc_iso('2025-01-05 00:00', TZ), _bo().to_utc_iso('2025-01-20 00:00', TZ)]], 'excluded': []}
    _d, fig, hist, _s, _l = _draft(q1, _settings(q1), box, trend=('P01', 'P02'))
    names = {t.name for t in fig.data}
    assert {'例行（可用）', '例行（未使用）', '加測（未使用）', '無效值代碼（未使用）'} <= names
    first = next(t for t in fig.data if t.name == '例行（可用）')
    assert all(str(x)[11:16] == '04:00' for x in first.x)
    assert fig.layout.dragmode == 'select' and fig.layout.selectdirection == 'h'
    p01 = fig.data[0]
    when = [str(x).replace('T', ' ')[:16] for x in p01.x]
    stop = [y for x, y in zip(when, p01.y) if '2025-01-21 06:00' <= x < '2025-01-21 12:00']
    assert len(stop) == 36 and all(y is None for y in stop)  # 停機那段（36 列）不連線
    assert all(y is not None for x, y in zip(when, p01.y) if '2025-01-21 12:00' <= x < '2025-01-22 00:00')
    gray = [s for s in fig.layout.shapes if s.fillcolor == _bo().SHUTDOWN_GRAY]
    # 修正回合（F1）：每段停機一個橫跨所有走勢格的灰底（不是每格各畫一個）
    assert len(gray) == 1 and str(gray[0].x0).replace('T', ' ')[:16] == '2025-01-21 06:00'
    green = [s for s in fig.layout.shapes if s.fillcolor == '#16a34a']
    assert len(green) == 1 and str(green[0].x0).replace('T', ' ')[:16] == '2025-01-05 00:00'  # 框選的底色也是當地時間
    assert '%{fullData.name}' in p01.hovertemplate and 'P01' not in p01.hovertemplate  # 參數名不拼進提示的樣板
    # 各格的標題不能壓到上一格（標題約 16 像素高），兩張直方圖的標題每行不能太長（1280 寬時會互相重疊）
    lay = fig.layout.to_plotly_json()
    doms = [lay[k]['domain'] for k in sorted((k for k in lay if k.startswith('yaxis')), key=lambda k: int(k[5:] or 1))]
    assert all((upper[0] - lower[1]) * fig.layout.height >= 30 for upper, lower in zip(doms, doms[1:]))
    assert max(len(line) for a in hist.layout.annotations for line in a.text.split('<br>')) <= 28
    assert sum(hist.data[1].y) == 30 and int(np.argmax(hist.data[1].y)) == 4  # 有效化驗 30 筆，最多的是 04 點那一格
    assert '例行時刻用 Asia/Taipei 算' in str(hist.layout.annotations)
    fixed = _bo().histogram_figure(bw.draft_result(q1, _settings(q1), box)['overview'], 1440.0, 'UTC+08:00',
                                   unit_minutes=60, unit='小時', demo=False)
    assert '例行時刻用 固定 UTC+08:00（不含日光節約） 算' in str(fixed.layout.annotations)


def test_step2_picture_with_hundreds_of_stops_draws_in_seconds(monkeypatch):
    """WHY（Rule 6；修正回合 F1）：第②關一改設定就重畫總覽圖。原本每段停機、每格參數各呼叫一次 add_vrect，畫圖時間隨段數
    平方成長：驗證者實測 690 天、400 段停機時第②關一次要 647 秒。停機段要一次加進圖裡，每段一個橫跨所有走勢格的灰底；
    停機段照全部資料找（不能只看降採樣後的點，短停機會漏）；段數超過上限時圖上要寫明只畫了幾段（不默默少畫，Rule 12）。
    產品色帶的顏色照產品名排序固定，同一份資料每次畫出來顏色相同。時間預算給得很寬（新寫法約 1 秒內），只要退回舊寫法就會
    超過。"""
    import time
    import plotly.graph_objects as go
    lb = _lb()
    rc = importlib.import_module('health_index.batch_avm.recipe')
    days = 60
    runs = [(26 * k + 13, 26 * k + 19, 'maintenance') for k in range(330)]  # 330 段、每段 1 小時
    grid = fx.process_grid(days=days, start='2025-01-01', mode_runs=runs, product_runs=[(days * 72, 'B')])
    src = fx.source_from_grid(grid, fx.samples_at([_m(d) for d in range(days)]))
    res = rc.apply_recipe(src, rc.build_recipe(src, lb.default_rule(src), ()))
    one_by_one = []  # 一段一段加（add_shape／add_vrect 每呼叫一次就把整串形狀重驗一次）：段數一多就慢，時限抓不到時這裡抓
    for name in ('add_shape', 'add_vrect'):
        original = getattr(go.Figure, name)
        monkeypatch.setattr(go.Figure, name, lambda self, *a, _f=original, _n=name, **k: one_by_one.append(_n) or _f(self, *a, **k))
    t = time.perf_counter()
    fig = _bo().overview_figure(src, res, ['P01', 'P02'], EMPTY)
    took = time.perf_counter() - t
    gray = [s for s in fig.layout.shapes if s.fillcolor == _bo().SHUTDOWN_GRAY]
    assert len(gray) == 330 and took < 20 and not one_by_one, (len(gray), took, len(one_by_one))
    coarse = _bo().overview_figure(src, res, ['P01'], EMPTY, max_points=100)  # 每 86 列畫一點，比每段停機（6 列）粗
    assert len([s for s in coarse.layout.shapes if s.fillcolor == _bo().SHUTDOWN_GRAY]) == 330
    monkeypatch.setattr(_bo(), 'MAX_SHADES', 100)
    capped = _bo().overview_figure(src, res, ['P01'], EMPTY)
    assert len([s for s in capped.layout.shapes if s.fillcolor == _bo().SHUTDOWN_GRAY]) == 100
    assert '停機 330 段，灰底只畫前 100 段' in capped.layout.annotations[0].text
    colors = {t.name: t.marker.color for t in fig.data if str(t.name).startswith('產品')}
    assert colors == {'產品 A': _bo().PRODUCT_COLORS[0], '產品 B': _bo().PRODUCT_COLORS[1]}


# ---------------------------------------------------------------- 第④關
def test_step4_lists_every_sample_with_backend_reasons_and_markers(ws):
    """WHY（設計 §2.3；W3a §1.2 (3)(6)；AF2 留給 AF3 的事）：每一筆化驗都要列出用或不用、為什麼——原因白話一律用 reason_text()，
    不自己組；「同一天另有加測」的說明一律用後端的 EXTRA_TEXT 句子（帶記號不代表例行那筆有錯）；缺例行的時段也要列；每個參數
    的有效筆數／應有筆數看得出哪一批不完整；連續 3 天缺例行要提醒；拿掉「基準候選」勾選與前 60% 預選，可用批全部帶到第⑥關；
    化驗批沒有「丟棄不完整尾批」，不能沿用舊句子。"""
    q1 = _q1(ws)
    s = _settings(q1)
    tok, msg, bopts, bvals, ovopts, ovval, table = _cut(q1, s, ['P01', 'P02'])
    c = bw._CUT[tok]
    br = c['batch_rows']
    assert bvals == list(range(len(c['spans']))) and len(bopts) == len(c['spans'])
    assert [o['value'] for o in ovopts] == ['P01', 'P02'] and ovval == 'P01'
    assert '丟棄不完整尾批' not in _text(msg)
    assert '連續 3 天沒有落在例行時刻' in _text(msg)  # routine_gap_with_samples（第 24～26 天）
    rows = _table(table).data
    assert len(rows) == len(br) + int(c['slots']['missing'].sum())
    rule = _lb().LabRule.from_dict(c['rule'])
    by_time = {r['time']: r for r in rows}
    for _i, b in br[br['kind'] == 'routine'].iterrows():
        assert by_time[b['local_time']]['reason'].startswith(_lb().reason_text(b['reason'], rule, rows=int(b['rows'])))
    day5 = by_time['2025-01-06 04:00']
    assert day5['marker'].startswith('◆ ') and br.loc[br['local_time'] == '2025-01-06 04:00', 'extra_text'].iloc[0] in day5['marker']
    assert '帶記號不代表例行那筆有錯' in day5['marker']
    assert by_time['2025-01-06 04:30']['reason'] == '加測，未使用'
    assert by_time['2025-01-09 04:00']['reason'] == '化驗值是無效值代碼，未使用'
    day17 = by_time['2025-01-17 04:00']
    assert day17['used'] == '否' and '製程資料不完整' in day17['reason'] and 'P02' in day17['reason']
    assert 'P02 120/144' in day17['counts'] and 'P01 144/144' in day17['counts']
    assert by_time['2025-01-22 04:00']['reason'].startswith('批內含停機或開機穩定期') and by_time['2025-01-22 04:00']['steady'] == '75%'
    missing = [r for r in rows if r['kind'] == '缺例行']
    assert len(missing) == int(c['slots']['missing'].sum()) and missing[0]['time'].startswith('2025-01-09')
    assert missing[0]['reason'] == '這一天沒有落在例行時刻 ±4 小時內的化驗。'  # 修正回合 F3（原本寫「這個天」、多一個空格）
    assert '△ 這筆例行之前 2 小時內還有別筆化驗' in by_time['2025-01-04 04:00']['marker']  # 01-04 02:30 那一筆
    assert '另有：' in by_time['2025-01-01 04:00']['reason']  # 次要原因也要列（第一批：時窗大半在資料開始之前）
    usable = [r for r in rows if r['used'] == '是']
    assert len(usable) == len(c['spans']) and all(r['reason'] == '可用' for r in usable)
    assert usable[0]['window'] == '2025-01-01 04:00 ～ 2025-01-02 04:00'  # 時窗也是當地時間
    assert f"切出 {len(c['spans'])} 個可用的批" in _text(msg) and _text(msg).startswith('✓')
    # 修正回合 F9：表頭下的英文篩選列拿掉；原因與記號欄要夠寬（1280 寬時原本每欄只有 74～87 像素，折成 4～6 行）
    dt = _table(table)
    assert getattr(dt, 'filter_action', None) != 'native'
    widths = {s['if']['column_id']: s for s in dt.style_cell_conditional}
    assert int(widths['reason']['minWidth'].rstrip('px')) >= 240 and int(widths['marker']['minWidth'].rstrip('px')) >= 240
    # 修正回合 F2：第②關框的建模區間與排除區間、第②關填的延遲，都要真的送進第④關的切批
    utc = _bo().to_utc_iso
    boxes = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-01-16 00:00', TZ)]],
             'excluded': [[utc('2025-01-10 00:00', TZ), utc('2025-01-11 00:00', TZ)]]}
    got = bw._CUT[_cut(q1, s, ['P01'], boxes)[0]]['summary']['by_reason']
    want = bw.draft_result(q1, s, boxes)['summary']['by_reason']
    keys = ('usable', 'outside_intervals', 'in_excluded')
    assert {k: got.get(k) for k in keys} == {k: want.get(k) for k in keys} and got['in_excluded'] == 2
    assert got['outside_intervals'] >= 10
    shifted_tok, _m6, *_r6, shifted = _cut(q1, _settings(q1, delay=6.0), ['P01'])
    assert bw._CUT[shifted_tok]['rule']['delay_minutes'] == 360.0
    assert {r['time']: r for r in _table(shifted).data}['2025-01-03 04:00']['window'] == '2025-01-01 22:00 ～ 2025-01-02 22:00'
    assert _stage_values('bw-msg4')['bw-msg4'] == '請按「切批」。'  # 還沒切過批時不寫「設定已更新」（F15）
    # 修正回合 F13：切出 0 個可用的批時不打勾，和守門一樣叫人回第②關
    everything = {'modeling': [], 'excluded': [[utc('2024-12-01 00:00', TZ), utc('2025-03-01 00:00', TZ)]]}
    zero = _text(_cut(q1, s, ['P01'], everything)[1])
    assert zero.startswith('⚠') and '切出 0 個可用的批' in zero and '請回第②關' in zero


def test_step4_between_routines_marks_the_segment_after_a_flagged_routine(ws):
    """WHY（AF2 留給 AF3：「兩次例行化驗之間」例行換錯時下一段也標出來）：上一筆例行選錯時，下一段的起點也跟著錯幾十分鐘，
    但後端只在那一筆例行上帶記號；畫面不標，分析師在 Gold 只會排除帶記號的那一批。"""
    q1 = _q1(ws)
    tok, msg, *_rest, table = _cut(q1, _settings(q1, extent='between'), ['P01'])
    rows = {r['time']: r for r in _table(table).data}
    assert rows['2025-01-07 04:00']['marker'].startswith('◇ ') and '2025-01-06 04:00' in rows['2025-01-07 04:00']['marker']
    assert '◇' not in rows['2025-01-06 04:00']['marker'] and rows['2025-01-06 04:00']['marker'].startswith('◆ ')
    assert rows['2025-01-01 04:00']['reason'].startswith('兩次化驗之間：這是第一筆例行化驗')
    assert rows['2025-01-10 04:00']['reason'].startswith('兩次化驗之間：和上一筆例行化驗相隔 48 小時')  # 01-09 是無效值
    # 修正回合 F15：摘要裡這兩項和其他項目同樣的寫法（「名稱 數字」、不加括號）
    assert '前面沒有例行 1' in _text(msg) and '和上一筆例行相隔太久' in _text(msg) and '（前面沒有例行' not in _text(msg)
    # 記號的名稱照後端的規則：例行間隔不是一天（示範資料 20 分鐘）時叫「同一時段另有加測」，沒有記號列時也一樣
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    legend = _text(_cut(demo, bw.settings_defaults(demo), ['xmeas01'])[6])
    assert '「同一時段另有加測」' in legend and '「同一天另有加測」' not in legend


# ---------------------------------------------------------------- 第⑤～⑧關接上切批結果
def test_lab_cut_feeds_steps_5_to_7_and_step_8_refuses_instead_of_recutting(ws, monkeypatch):
    """WHY（W3a §2.3；主代理擇定 (1)）：第⑤～⑦關讀 _CUT 的鍵，以化驗切批的結果要能直接接著轉換、資料檢查、建模；第⑥關手打的
    起訖沒寫時差時要照這份資料的時區解讀（照 UTC 解讀會差 8 小時、丟 TypeError 出英文）；第⑧關原本用固定時長重切測試區間
    ——示範資料出錯、自家資料的測試批一筆化驗值都沒有——這一版改成白話擋下、不重切、不丟例外。"""
    q1 = _q1(ws)
    params = ['P01', 'P03']
    assert bw._CUT[bw.do_lab_cut(q1, _settings(q1), EMPTY, ['P03', 'P01'])]['params'] == params  # 勾選先後不影響配方
    tok = bw.do_lab_cut(q1, _settings(q1), EMPTY, params)
    c = bw._CUT[tok]
    out = bw.convert_cells(tok, params, ['mean', 'std'], 0)
    assert out['transform']['batch_minutes'] is None and len(out['cells']) == 4
    job = next(bw._token)
    bw._JOBS[job] = {**out, 'done': True, 'error': None}
    n = len(c['spans'])
    golden = list(range(n))
    assert bw.quality_view_for(tok, golden, ['mean', 'std'], 0, params=params)['summary']['n_batches'] == n
    rows = bw.batch_review_rows(tok, 0)
    local = [pd.Timestamp(r['start']).tz_convert(TZ).strftime('%Y-%m-%d %H:%M') for r in rows]
    local_end = [pd.Timestamp(r['end']).tz_convert(TZ).strftime('%Y-%m-%d %H:%M') for r in rows]
    typed = bw.stable_batches_in_time(tok, golden, local[2], local_end[4])
    assert typed == bw.stable_batches_in_time(tok, golden, rows[2]['start'], rows[4]['end']) == [2, 3, 4]
    model = bw.fit_from_job(job, tok, golden, stable_batches=golden, qualified_batches=golden, review_note='合成夾具')
    assert bw.is_lab_model(model)
    trim = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bw-trim')
    assert trim.value == 0  # 第⑤⑥關照舊讀這個值：化驗批不修剪頭尾（LabRule.trim_frac＝0），否則特徵和配方算的不同
    monkeypatch.setattr(bw, 'do_cut', lambda *a, **k: (_ for _ in ()).throw(AssertionError('第⑧關不得用固定時長重切')))
    # 修正回合 F8：這種模型在第⑧關只留 LAB_TEST_TEXT、「評分」鈕停用；「下一步」也寫同一句；不出現「請按「評分」」
    value, help_text, score_off = callback('_test_start')(model)
    assert value is None and help_text == bw.LAB_TEST_TEXT and score_off is True
    assert callback('_bw_msg8_reset')(model, None, None) == ''
    fixed = next(bw._token)
    bw._MODEL_META[fixed] = {'transform': {'batch_minutes': 20}}  # 固定時長切批的模型：照舊提示
    assert callback('_bw_msg8_reset')(fixed, None, None) == '測試設定已更新，請按「評分」。'
    assert '之後的版本會改成自動用依時間最後 2 成的批驗證' in bw.LAB_TEST_TEXT and '下一批' not in bw.LAB_TEST_TEXT
    stok, message, summary, fig = callback('_bw_score')(1, q1, 'L1', rows[-1]['start'], None, model, params,
                                                        ['mean', 'std'], 0)
    assert stok is None and bw.LAB_TEST_TEXT in message and len(fig.data) == 0
    with pytest.raises(ValueError, match='最後 2 成'):
        bw.score_test_interval(q1['name'], 'L1', None, None, None, model, params, ['mean', 'std'], 0)
    nav = callback('_bw_nav')
    args = [q1, 'L1', params, tok, job, model, None, golden, golden, '合成夾具', None, golden, 'L1', 'A', 'P-1', None]
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next', triggered=[{'value': 1}]))
    assert nav(1, 0, 0, 8, *args) == (8, bw.LAB_TEST_TEXT)
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-back-golden', triggered=[{'value': 1}]))
    back_step, back_msg = nav(0, 0, 1, 8, *args)
    assert back_step == 4 and '基準候選' not in back_msg and back_msg
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    dtok = bw.do_lab_cut(demo, bw.settings_defaults(demo), EMPTY, ['xmeas01'])
    djob = next(bw._token)
    bw._JOBS[djob] = {**bw.convert_cells(dtok, ['xmeas01'], ['mean'], 0), 'done': True, 'error': None}
    dg = list(range(10))
    dmodel = bw.fit_from_job(djob, dtok, dg, stable_batches=dg, qualified_batches=dg, review_note='示範')
    assert callback('_test_start')(dmodel) == (None, bw.LAB_TEST_TEXT, True)  # 舊程式在這裡丟 TypeError（時區）
    # 修正回合 F15：第⑥關的說明不再提已拿掉的「基準候選」「第四步」
    sixth = _text(next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bwp6'))
    assert '基準候選' not in sixth and '第四步' not in sixth


# ---------------------------------------------------------------- 資料管理的兩顆按鈕
def test_data_management_names_both_builds_and_the_quality_one_opens_step1(ws, monkeypatch, tmp_path):
    """WHY（設計 §2.1 審查 B N2）：同一份資料可以建兩種完全不同的模型（連續監控只看製程參數；品質模型用化驗值），一顆「建第一個
    基準」分不出來；品質模型那顆要帶到精靈第①關、選好這份資料版本；沒有化驗值的資料版本按了也建不了，要先停用並說明；重新
    掛上的按鈕（值 0）不是點擊。"""
    from dash import Dash
    from frontend import data_workspace as view
    page = {c.id: c for c in _walk(view.layout()) if isinstance(getattr(c, 'id', None), str)}
    assert page['dm-build-first'].children == '建連續監控的第一個基準（只看製程參數）'
    assert page['dm-build-quality'].children == '建品質模型（用化驗值）' and page['dm-build-quality'].disabled is True
    app = Dash(__name__)
    view.register(app, data_dir=ws['root'], registry_path=tmp_path / 'registry.json', models_dir=tmp_path)
    state = next(v['callback'].__wrapped__ for v in app.callback_map.values()
                 if v.get('callback') and v['callback'].__name__ == 'build_quality_state')
    assert state(None)[0] is True and '請先選擇資料版本' in state(None)[1]
    assert state(ws['rec']['id']) == (False, '')
    off, why = state(ws['plain']['id'])
    assert off is True and '沒有化驗值' in why
    opener = callback('_bw_open_from_data')
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='dm-build-quality', triggered=[{'value': 1}]))
    screen, options, value, step = opener(1, ws['rec']['id'])
    assert (screen, value, step) == ('batchwiz', ws['source'], 1) and ws['source'] in [o['value'] for o in options]
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='dm-build-quality', triggered=[{'value': 0}]))
    assert opener(0, ws['rec']['id']) == (no_update,) * 4
    # 第三輪（兩位複驗者都提）：沒記時區的資料版本在精靈裡不能選；資料管理的鈕若照樣能按，進精靈後值會被換成別份資料
    # （有示範資料時換成示範，現場沒有時換成另一份資料版本），使用者以為用 X 建模、實際是 Y。鈕要停用、寫同一個原因；
    # 精靈也不得默默換掉使用者指定的資料版本（舊頁面或被刪掉的版本），留著讓第①關說明為什麼不能用。
    nozone = _no_zone_version(ws['root'])
    off, why = state(nozone['id'])
    assert off is True and '沒有記錄時區' in why and '原始時間的時區' in why
    from health_index.deploy import demo as demo_mod
    sources = callback('_bw_sources')
    for ready in (True, False):
        monkeypatch.setattr(demo_mod, 'demo_data_ready', lambda ready=ready: ready)
        for kept in (f"ws:{nozone['id']}", f"ws:{ws['plain']['id']}", 'ws:no-such-version'):
            assert sources('batchwiz', kept)[1] is no_update, (ready, kept)
