"""AF3：建模精靈第①～④關改成以化驗切批（設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版 §0.2、§2.0～§2.3；
施工圖 docs/handoff/specs/W3a.md §1.2 AF3 列、§2.3、§4.9、§10；主代理 2026-11-01 對第⑧、⑨關的擇定 (1)）。

WHY 總述（Rule 9）：每一筆例行化驗值配它之前一段製程資料當一批，是分析師的做法（需求檔第 8 節）。畫面若讓人選到沒有化驗值的
資料版本、用錯時區解讀框選的時間、看不出哪些化驗沒用與為什麼、或把「同一天另有加測」說成例行那筆有錯，分析師就會拿錯的批
建模；第⑤～⑦關要能接著用新的切批結果；舊的第⑧關會用固定時長重切測試區間（示範資料直接出錯、自家資料的測試批一筆化驗值
都沒有），這一版要白話擋下，不能默默算出錯的驗證。

新模組（frontend.batch_overview）與新函式只在測試裡取，未改的程式上每條各自紅在「沒有這個函式／callback」。
callback 照 tests/test_batch_onboarding.py 的寫法從 demo_app 取本體直接呼叫。畫面互動與外觀另標 NOT VERIFIED-visual。
"""
import hashlib
import importlib
import json
import os
import re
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
    assert bw.NO_VERSION_NOTE not in _text(note)  # 有可選的資料版本時，選示範資料照舊只寫示範的兩句（修正回合 1，V3-S3）
    unset = callback('_bw_source_choices')(None)
    assert unset[:4] == ([], None, [], None) and '請先選資料來源' in _text(unset[4])  # 還沒選：不出錯、不說「找不到」
    assert '還沒有可以用的資料版本' not in _text(unset[4])  # 有可選的資料版本時照舊（九關更新 §3.4）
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
    # 九關更新 §3.4（檢視 B8）WHY：第一次用、還沒在資料管理存好資料版本的人，第①關的下拉是空的（或全灰），畫面只寫「請先選資料來源。」
    # ——選不了也不知道去哪裡補；要說去資料管理匯入、選化驗值欄位並保存
    empty_note = _text(callback('_bw_source_choices')(None)[4])
    assert '還沒有可以用的資料版本：請先到左側「資料管理」匯入資料、選化驗值欄位並保存。' in empty_note, empty_note
    assert '請先選資料來源' not in empty_note
    # 修正回合 1（V3-S3）WHY：這台電腦有示範資料時，全新的工作區進精靈，資料來源預設就選了示範資料，第①關只寫示範資料的兩句，
    # 上面那句要把下拉清空才看得到——從歷史分析「逐步設定批次品質模型」進來的新使用者正好是這樣，不知道自家資料要先去資料管理
    monkeypatch.setattr(demo_mod, 'demo_data_ready', lambda: True)
    demo_note = _text(callback('_bw_source_choices')('tep_tp')[4])
    assert '示範資料不分時區' in demo_note and '目前選的是示範資料。' + bw.NO_VERSION_NOTE in demo_note, demo_note
    # 修正回合 2（R1-S2 (2)）WHY：只匯入、還沒選化驗值欄位的新使用者正好最需要那句——資料管理裡有資料版本、但沒有一份能選（灰的），
    # 不能算成「有可以用的資料版本」
    only_plain = ws['root'] / 'only_plain'
    fx.own_snapshot(only_plain, fx.process_grid(days=8, start='2025-01-01'), lab={}, title='只有沒化驗的')
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(only_plain))
    wsd.clear_cache()
    mine = [o for o in bw.source_options() if str(o['value']).startswith('ws:')]
    assert len(mine) == 1 and mine[0]['disabled'] is True, mine  # 前提：有一份資料版本、但不能選
    assert '目前選的是示範資料。' + bw.NO_VERSION_NOTE in _text(callback('_bw_source_choices')('tep_tp')[4])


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
    # 九關更新 §3.4（檢視 B8、D1）WHY：使用者問「資料讀進去時有沒有一張可以框選的圖」——那張圖在第②關，載入成功那句沒叫人按下一步
    assert msg.endswith('。請按「下一步」到第②關看整段資料、框選要用的期間。'), msg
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
    # 呼叫方式改變（AF6，W3b §6 第 7 條）：「返回基準選取」鈕拿掉，_bw_nav 少第 3 個位置參數（切片跟著移一格）；期望不變
    base = [1, 0, 1, q1, 'L1', [], None, None, None, None, [], [], '', None, []]
    step, message = nav(*base, '', 'A', 'P-1', None)
    assert step == 1 and '線別' in message
    step, message = nav(*base, 'L1', 'A' * 41, 'P-1', None)
    assert step == 1 and '40' in message
    assert nav(*base, 'L1', 'A', 'P-1', None)[0] == 2
    assert nav(*[*base[:3], None, *base[4:]], 'L1', 'A', 'P-1', None)[0] == 1  # 還沒載入
    assert bw.labels_ok('L1', 'A', 'P-1') and not bw.labels_ok('L1', ' ', 'P-1')
    # AF4（AF3 留給 AF4）：換了資料來源、機台或化驗項目就要重新載入；舊的「已載入：…」要一起清掉，畫面不能還寫著已載入上一份
    assert _stage_values('bw-q1') == {'bw-q1': None, 'bw-msg1': ''}


def test_header_maps_the_nine_steps_to_the_analyst_flow_and_entry_texts_point_the_right_way():
    """九關更新 §3.4 WHY（使用者 2026-11-10 第一則問分析師那兩句「網頁上是否可以看到」；檢視 F9、C8、A10、C11、D11、F10）：每關的
    說明只在走到那一關才出現，第一次用的人看不到統計特徵（第⑤關）與 PCA、逐步迴歸、專家（第⑦關）在哪裡——頁首要有一張九關對照分析師
    9 步的表（收合，不把每一關往下推），表的關名要和步驟列同一組字；第⑦關、第⑨關開頭各一行對到分析師第 5、9 步（第⑨關「X 有沒有偏」
    在一張標題講預測的卡片裡，卡片標題不改）。另三處指錯路：頁首「改用簡易批次訓練」和歷史分析那張卡把人帶去只有示範資料的頁、小字
    還叫人「先用簡易設定」；每按一次「下一步」頂端都閃「正在保存批次分析…」，人會以為按錯或已經存了。新字不套括號、不寫「試用」。
    既有測試沒有覆蓋頁首與這幾句。
    期望值改變（F1，R-27 第 1 點；使用者 2026-11-13 同意）：頁首總覽第⑥關那一列改成「排除不正常的批（建模用的批也可以排除不合格的；
    驗證用的批不依化驗值排除）」——驗證用的批不再依化驗值排除，總覽不能還叫人「排除不合格或不正常的批」。"""
    from dash import html
    from frontend import demo_app as ui, workbench as wb
    page = bw.layout()
    nodes = list(_walk(page))
    [overview] = [d for d in nodes if isinstance(d, html.Details) and isinstance(d.children, (list, tuple))
                  and _text(d.children[0]) == '第一次用？先看九關各做什麼']
    assert overview.open is False                                                       # 預設收合
    assert '九關各做什麼（對照資料分析師的 9 步做法）' in _text(overview)
    rows = [[_text(td) for td in tr.children] for tr in _walk(overview) if isinstance(tr, html.Tr)
            and all(isinstance(td, html.Td) for td in tr.children)]
    assert [r[0] for r in rows] == list(bw._STEP_TITLES)                                # 關名＝步驟列
    steps = {r[0][0]: r for r in rows}
    assert '統計' in steps['⑤'][1] and all(w in steps['⑦'][1] for w in ('PCA', '逐步迴歸', '專家')), steps
    for mark, analyst in (('①', '第 2 步'), ('②', '第 1、2、3 步'), ('④', '第 1 步'), ('⑤', '第 4 步'), ('⑥', '第 3 步'),
                          ('⑦', '第 5、6 步'), ('⑧', '第 7～9 步')):
        assert steps[mark][2].startswith(analyst), (mark, steps[mark][2])
    assert '驗證用的批不依化驗值排除' in steps['⑥'][1] and '不合格或不正常' not in steps['⑥'][1], steps['⑥']   # F1（§6 第 10 條）
    assert '用已存模型驗證其他資料' in steps['⑧'][2]                                    # 第 7～9 步的另一條路：驗證頁
    quick = next(n for n in nodes if getattr(n, 'id', None) == 'bw-quick')
    assert _text(quick) == '簡易批次訓練（只有示範資料）'
    by_id = {n.id: n for n in nodes if isinstance(getattr(n, 'id', None), str)}
    p7 = _strings(by_id['bwp7'])
    assert p7[1].startswith('這一關就是資料分析師做法的第 5 步：系統用 PCA 或逐步迴歸自動挑指標') and '專家調整' in p7[1], p7[:3]
    assert '指標＝第⑤關算的每批特徵' in p7[1]
    p9 = [n for n in _walk(by_id['bwp9'])]
    line9 = next(i for i, n in enumerate(p9) if isinstance(getattr(n, 'children', None), str) and '對照資料分析師做法第 9 步' in n.children)
    assert line9 < next(i for i, n in enumerate(p9) if getattr(n, 'id', None) == 'bw-score-summary')  # 在三張卡上方
    assert '製程指標（X）有沒有偏移看第三張卡' in _text(p9[line9]) and bw.CARD_TITLES[2] == '預測能不能信'  # 卡片標題不改
    busy = wb.BUSY_LABELS['save_batch'][0]
    # 期望值改變（修正回合 1，V3-S4）：簡易設定頁按「保存分析並完成」也是這個動作，而那一下是真的在保存；簡易設定沒有第⑨關，寫
    # 「第⑨關按『保存模型』時才會保存」讀起來像沒存。換關不能讀成「正在保存」的意圖不變
    assert '第⑨關' not in busy and '保存' in busy and not busy.startswith('保存'), busy
    card = _text(ui._analysis_view())
    assert ('用自家資料建模：請到「資料管理」選資料版本後按「建品質模型（用化驗值）」，或按下一頁的「逐步設定批次品質模型」；'
            '簡易設定只有示範資料。') in card and '先用簡易設定' not in card
    new = [*_strings(overview), p7[1], _text(p9[line9]), _text(quick), busy]
    assert all(_paren_depth(s) <= 1 for s in new) and not [s for s in new if '試用' in s], new


def test_quality_quickstart_page_is_served_from_the_repo_or_says_it_is_not_in_this_version(monkeypatch, tmp_path):
    """修正回合 1（第 16 點）WHY：圖文手順（docs/guides/quality_quickstart.html，之後才寫）要從畫面連得到，比照既有的「操作手順」
    （/operator-manual）由程式自己送出——現場網路不連外，不能靠別的伺服器。這一版還沒有那個檔時，點進去要看到一句白話與 404，不能是
    一頁看不懂的錯誤（或 500）。既有測試沒有覆蓋（新路徑）。檔案在 repo 裡的位置不在這裡建，用暫存檔代替。"""
    from frontend import demo_app as ui
    repo = os.path.dirname(os.path.dirname(os.path.abspath(ui.__file__)))
    assert os.path.normcase(ui.QUICKSTART_PATH) == os.path.normcase(os.path.join(repo, 'docs', 'guides', 'quality_quickstart.html'))
    client = ui.app.server.test_client()
    page = tmp_path / 'quality_quickstart.html'
    page.write_text('<!doctype html><title>手順</title><p>九關怎麼走</p>', encoding='utf-8')
    monkeypatch.setattr(ui, 'QUICKSTART_PATH', str(page))  # 路徑在每次請求時才讀
    got = client.get('/guides/quality_quickstart.html')
    assert got.status_code == 200 and '九關怎麼走' in got.get_data(as_text=True) and 'text/html' in got.content_type
    got.close()
    monkeypatch.setattr(ui, 'QUICKSTART_PATH', str(tmp_path / 'missing.html'))
    gone = client.get('/guides/quality_quickstart.html')
    assert gone.status_code == 404 and gone.get_data(as_text=True) == '圖文手順還沒有放進這一版。', gone.get_data(as_text=True)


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
    # 呼叫方式改變（AF6，W3b §6 第 7 條）：_bw_nav 少第 3 個位置參數（「返回基準選取」鈕拿掉）；期望不變
    step, message = callback('_bw_nav')(1, 0, 2, q1, 'L1', [], None, None, None, None, [], [], '', None, [],
                                        'L1', 'A', 'P-1', bad)
    assert step == 2 and message
    assert callback('_bw_nav')(1, 0, 2, q1, 'L1', [], None, None, None, None, [], [], '', None, [],
                               'L1', 'A', 'P-1', draft)[0] == 3
    other = {**draft, 'name': 'ws-' + 'b' * 32 + '-m1'}  # 試算是別份資料的（剛換了資料、還沒重算完）：不放行
    assert callback('_bw_nav')(1, 0, 2, q1, 'L1', [], None, None, None, None, [], [], '', None, [],
                               'L1', 'A', 'P-1', other)[0] == 2
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    demo_text = _text(_draft(demo, _settings(demo), trend=('xmeas01',))[3])
    assert '停機的時段也算在缺例行裡' in demo_text and '停機的日子' not in demo_text  # 例行間隔 20 分鐘：不是「日子」
    assert '系統估的例行時刻：每個例行間隔（20 分鐘）裡約第' in demo_text
    # 沒有運轉狀態欄時：停機的日子也算在缺例行裡（W3a §4.5）
    from health_index.deploy import workspace_datasets as wsd
    grid = fx.process_grid(days=10, start='2025-01-01')
    # 修正回合 1（V2-S2 (c)）：第 4～6 天只有 14:00 的加測（連續 3 天缺例行、其間有別的化驗），多一則別的提醒——「怎麼補」只能接在
    # 「沒有運轉狀態欄」那一則
    grid, _ = fx.place_lab(grid, fx.samples_at([_m(d) for d in range(10) if d not in (4, 5, 6)]
                                               + [_m(d, '14:00') for d in (4, 5, 6)]))
    _st, rec, names = fx.own_snapshot(ws['root'] / 'nomode', grid, mode_column=None, title='沒有模式欄')
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(ws['root'] / 'nomode'))
    wsd.clear_cache()
    q2 = bw.load_source(f"ws:{rec['id']}", 'L1', '純度')
    nomode = _text(_draft(q2, _settings(q2))[3])
    # 期望值改變（九關更新 §3.3，檢視 F6 (2)）：沒有運轉狀態欄時系統認不出任何停機，寫「0」會被讀成「沒有含停機的批」；改寫「—」
    # 並說判斷不出（一定看得到這一項的意圖不變，W3a §1.2 (4)）。括號不套括號，裡面那層用〔〕（設計自己的寫法）
    assert '停機的日子也算在缺例行裡' in nomode and '含停機或開機穩定期 —〔沒有運轉狀態欄，判斷不出〕' in nomode
    assert '含停機或開機穩定期 0' not in nomode
    # 九關更新 §3.3：既有的「沒有運轉狀態欄」提醒後面寫怎麼補；沒有運轉狀態欄就沒有停機段那一句，解析度那句改說看走勢線
    assert bw.NO_MODE_FIX in nomode and '這份資料標了停機' not in nomode and '沒有運轉狀態欄：系統認不出停機' in nomode
    # 修正回合 1（V2-S2 (c)）WHY：「轉檔時填停機參數再重新匯入」只對「沒有運轉狀態欄」有用；接在缺例行之類的提醒後面，人會照著重新
    # 匯入、問題卻還在
    notes = [_text(n) for n in bw.warning_notes(bw.draft_result(q2, _settings(q2), EMPTY))]
    assert len(notes) >= 2 and any('連續 3 天' in n for n in notes), notes  # 前提：另有一則提醒
    assert [n for n in notes if '怎麼補' in n] == [n for n in notes if '沒有運轉狀態欄' in n] and nomode.count('怎麼補') == 1, notes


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
    # 修正回合 1（V3-S2）WHY：放大後時間刻度變兩行（例如「00:00」下一行「May 10, 2025」），圖例離圖底的距離照圖高的比例算時，只畫
    # 1 個參數（預設）的圖矮、圖例離得近，白底蓋住第二行的日期——放大正是第②關教的框法。距離要固定在約 2 行刻度字以下（≥36 像素）
    # 期望值改變（修正回合 2）WHY：名目 42 像素時，瀏覽器為了放圖例把下邊界撐大、圖區變矮，實際只剩 33.4 像素，1 個參數放大後刻度
    # 第二行離圖例只剩 2.7 像素（換一台電腦的字型就可能蓋到）。名目改成至少 48 像素，而且鎖「固定像素」：參數幾個都一樣（照圖高的
    # 比例算時，圖矮就又近了）
    # 修正回合 3（RV1-S1 (1)）WHY：圖例要從那個位置往下排（yanchor 不寫或 top）；寫成 bottom 時圖例整個往上移一個圖例高，又蓋回刻度
    # 第二行的日期，上面鎖的距離照樣對
    # 修正回合 3（RV2-S2）WHY：放大到約 3～5 天寬時 plotly 會自動把刻度字轉 30 度，第二行的日期往下伸進圖例、被圖例的白底蓋住（畫面
    # 複驗實測蓋到 23～30 像素），加大圖例距離救不了；每一條時間軸的刻度字都要固定水平（tickangle 0）
    assert _bo().LEGEND_GAP_PX >= 48, _bo().LEGEND_GAP_PX
    for trend in (('P01',), ('P01', 'P02'), ('P01', 'P02', 'P03', 'P04')):
        f = _draft(q1, _settings(q1), box, trend=trend)[1]
        plot_px = f.layout.height - f.layout.margin.t - f.layout.margin.b  # 圖區的高（legend.y 以它為 1）
        assert f.layout.legend.y < 0 and abs(f.layout.legend.y) * plot_px >= 36, (trend, f.layout.legend.y, plot_px)
        assert abs(f.layout.legend.y) * plot_px == pytest.approx(_bo().LEGEND_GAP_PX, abs=1e-6), (trend, f.layout.legend.y, plot_px)
        assert f.layout.legend.yanchor in (None, 'top'), f.layout.legend
        axes = list(f.select_xaxes())
        assert axes and all(ax.tickangle == 0 for ax in axes), (trend, [ax.tickangle for ax in axes])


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


# ---------------------------------------------------------------- 九關更新 §3.3：第②關「看得到、框得準」
def _year_source(days, *, mode=None, drop=None, holes=()):
    """``days`` 天、10 分鐘一列、每天 04:00 一筆例行化驗的 LabSource（只有 P01，約 100）與不選參數的切批結果。``mode``＝
    {(起列, 迄列): 模式}（沒給＝沒有運轉狀態欄）；``drop``＝那一列的 P01 掉到 0；``holes``＝[(起列, 迄列)] 整列拿掉（空檔）。"""
    lb = _lb()
    rc = importlib.import_module('health_index.batch_avm.recipe')
    t = fx.grid_times(days=days)
    X = 100.0 + np.random.default_rng(5).normal(size=(len(t), 1))
    if drop is not None:
        X[drop, 0] = 0.0
    m = None
    if mode is not None:
        m = np.full(len(t), 'steady', dtype=object)
        for (a, b), v in mode.items():
            m[a:b] = v
    kept = np.ones(len(t), dtype=bool)
    for a, b in holes:
        kept[a:b] = False
    src = fx.direct_source(t[kept], X[kept], params=('P01',), samples=fx.samples_at([_m(d) for d in range(days)]),
                           mode=None if m is None else m[kept])
    return src, rc.apply_recipe(src, rc.build_recipe(src, lb.default_rule(src), ()))


def _ys(trace):
    return np.asarray([np.nan if y is None else y for y in trace.y], dtype=float)


def test_step2_picture_keeps_short_drops_and_marks_every_stop_on_long_data(monkeypatch):
    """WHY（九關更新 §3.3；檢視 A3、B1、C17、D3、F5）：使用者要在第②關的整段圖上找出「不小心停機幾分鐘幾小時」再框掉。原本每條
    線每隔 N 列只取 1 點（1 年 10 分鐘一列時約每 3.5 小時一點）：沒有運轉狀態欄時，掉到 0 的那一列多半沒畫到；有運轉狀態欄時，
    「運轉狀態」那一格也只用取過的點，短停機常常一個記號都沒有、圖例也沒有「停機」，而且停機先畫、被運轉蓋住。現在每一格畫最低
    與最高兩點（放在真正發生的時間，停機列改成空之後才取），每一段停機、轉換至少一個記號（滑過寫起訖與多久），畫在運轉上面；
    資料短時和原本完全相同；點數不超過 2 倍上限。停機段清單用全部資料（超過上限只列最短的幾段並寫明）。驗證頁 ④ 用同一個函式。
    既有測試沒有覆蓋（未改的程式上紅在走勢線的最小值與停機記號）。"""
    bo = _bo()
    drop = 10_005  # 不是每 21 列（舊取法）或每 22 列（新的格頭）的倍數
    src, res = _year_source(365, drop=drop)
    line = _bo().overview_figure(src, res, ['P01'], EMPTY).data[0]
    ys, xs = _ys(line), pd.DatetimeIndex(line.x)
    assert np.nanmin(ys) == 0.0  # 掉到 0 的那一列畫得到
    when = bo.local_index(src.frame['timestamp'], TZ)
    assert xs[int(np.nanargmin(ys))] == when[drop]  # 在它真正發生的時間（滑過讀得到幾點）
    assert len(xs) <= 2 * bo.MAX_POINTS and xs.is_monotonic_increasing
    raw, heads = src.frame['P01'].to_numpy(dtype=float), np.arange(0, len(src.frame), bo.bin_rows(len(src.frame)))
    assert np.isin(np.minimum.reduceat(raw, heads), ys).all() and np.isin(np.maximum.reduceat(raw, heads), ys).all()  # 每一格
    assert np.nanmax(ys) == float(src.frame['P01'].max())
    assert '約每 3 小時 40 分鐘一格，每格只畫最高與最低兩點' in bo.resolution_line(src)
    assert '沒有運轉狀態欄：系統認不出停機' in bo.resolution_line(src) and bo.stop_summary(src) is None
    # 資料短（沒超過上限）時：每一列照畫、值不變（停機列照舊是空的＝不連線）
    short, sres = _year_source(10, mode={(300, 303): 'maintenance'})
    sline = bo.overview_figure(short, sres, ['P01'], EMPTY).data[0]
    raw = np.where(short.frame['mode'] == 'maintenance', np.nan, short.frame['P01'].to_numpy(dtype=float))
    assert pd.DatetimeIndex(sline.x).equals(bo.local_index(short.frame['timestamp'], TZ))
    assert np.array_equal(_ys(sline), raw, equal_nan=True)
    assert '這張圖每一列都有畫' in bo.resolution_line(short)
    # 有運轉狀態欄、只有 3 列的停機與 2 列的轉換（都不落在取樣的格頭上）
    stop, other, trans = (20_000, 20_003), (40_000, 40_006), (30_001, 30_003)
    msrc, mres = _year_source(365, mode={stop: 'maintenance', other: 'maintenance', trans: 'transition'}, drop=stop[0])
    fig = bo.overview_figure(msrc, mres, ['P01'], EMPTY)
    # 停機那一列掉到 0：停機列先改成空再取最低最高，不把停機讀值畫成製程，也不因為選到停機那列把整格斷開
    assert np.nanmin(_ys(fig.data[0])) > 90 and not np.isnan(_ys(fig.data[0])).any()
    names = [t.name for t in fig.data]
    assert names.index('運轉（穩態）') < names.index('轉換') < names.index('停機')  # 停機、轉換畫在運轉上面
    mwhen = bo.local_index(msrc.frame['timestamp'], TZ)

    def hover(name, rows, span):
        trace = next(t for t in fig.data if t.name == name)
        assert trace.showlegend is not False  # 圖例一定出現
        tx = pd.DatetimeIndex(trace.x)
        start, end = mwhen[rows[0]], mwhen[rows[1] - 1] + pd.Timedelta(minutes=10)
        inside = [str(c) for x, c in zip(tx, trace.customdata) if start <= x < end]
        want = f"{name} {start:%Y-%m-%d %H:%M}～{end:%Y-%m-%d %H:%M}（{span}）"
        assert inside and all(c == want for c in inside), (inside, want)
    hover('停機', stop, '30 分鐘')
    hover('停機', other, '1 小時')
    hover('轉換', trans, '20 分鐘')
    gray = [s for s in fig.layout.shapes if s.fillcolor == bo.SHUTDOWN_GRAY]
    assert len(gray) == 2  # 灰底照舊（顏色字串不變）
    s = bo.stop_summary(msrc)
    assert [(i['start'], i['end'], i['minutes']) for i in s['items']] == [
        (f'{mwhen[a]:%Y-%m-%d %H:%M}', f'{mwhen[b - 1] + pd.Timedelta(minutes=10):%Y-%m-%d %H:%M}', m)
        for (a, b), m in ((stop, 30), (other, 60))]
    line = bo.stop_line(s)
    assert line.startswith('這份資料標了停機 2 段（最短 30 分鐘、最長 1 小時；短於圖上一格〔約 3 小時 40 分鐘〕的 2 段）')
    assert '轉換（開機後還沒穩，或換線過渡）共 0.3 小時' in line
    assert '「運轉狀態」那一格的記號' in bo.resolution_line(msrc)
    monkeypatch.setattr(bo, 'STOP_LIST_MAX', 1)  # 段數超過上限：只列最短的幾段、寫明（不默默少列，Rule 12）
    few = bo.stop_summary(msrc)
    assert [i['minutes'] for i in few['items']] == [30] and few['k'] == 2 and few['truncated'] is True
    # 修正回合 1（V2-S2 (b)）WHY：記號放在「第幾格」的格頭；格頭的列號忘了乘回一格的列數，整條記號擠到最左邊、滑過的字也錯，上面
    # 只用比一格短的停機查不出來（那幾段的記號來自全部資料找的段頭）。加一段比一格（22 列）長的停機：三種記號的每一點都要落在模式
    # 相同的真實列上
    long_src, long_res = _year_source(365, mode={(30_000, 30_030): 'maintenance', (40_000, 40_002): 'transition'})
    long_fig = bo.overview_figure(long_src, long_res, ['P01'], EMPTY)
    mode_at = dict(zip(bo.local_index(long_src.frame['timestamp'], TZ), long_src.frame['mode'].astype(str)))
    kinds = {'運轉（穩態）': 'steady', '轉換': 'transition', '停機': 'maintenance'}
    marks = {t.name: pd.DatetimeIndex(t.x) for t in long_fig.data if t.name in kinds}
    assert set(marks) == set(kinds) and len(marks['停機']) >= 2, {k: len(v) for k, v in marks.items()}  # 前提：長停機有格頭
    for name, xs in marks.items():
        assert all(mode_at[x] == kinds[name] for x in xs), name
    # 修正回合 1（V3-S6 第 5 點）WHY：短停機的記號原本是 1 像素寬的灰線、壓在綠色上，要放大約 6 倍才看得到；滑鼠要對到 ±2 像素內，
    # 滑到附近出來的多半是「運轉」的字。停機、轉換的記號線寬至少 2；「運轉」那條不出滑過的字
    for t in long_fig.data:
        if t.name in ('停機', '轉換'):
            assert t.marker.line.width >= 2, t.name
            # 修正回合 2（R1-S2 (1)）WHY：滑過看起訖是短停機唯一的入口（圖上只有一個記號）；「運轉」那條不出字，停機、轉換照出
            assert t.hoverinfo != 'skip' and t.hovertemplate == '%{customdata}<extra></extra>', (t.name, t.hoverinfo)
        elif t.name == '運轉（穩態）':
            assert t.hoverinfo == 'skip' and not t.hovertemplate, t.hovertemplate


def test_step2_picture_does_not_draw_a_line_across_missing_data():
    """WHY（九關更新 §3.3 選做；檢視 B1 (c) 與查核）：從資料夾併檔（D2）的資料，檔與檔之間常有空檔；整段圖上一條直線把 15 天沒有
    資料的地方接起來，看起來像有資料，框建模區間時會框到空的那一段。相隔超過 2 個取樣間隔（而且比圖上一格長，短的缺列在整段圖
    上本來就看不出來，斷開反而像到處是洞）時不連線。走勢點照舊不超過 2 倍上限，斷點另計、最多上限的 1/10（最長的先斷）。
    既有測試沒有覆蓋。"""
    bo = _bo()
    big, small = (20_000, 20_000 + 15 * 144), (40_000, 40_003)  # 15 天的空檔、3 列（30 分鐘）的缺列
    src, res = _year_source(365, holes=(big, small))
    line = bo.overview_figure(src, res, ['P01'], EMPTY).data[0]
    ys, xs = _ys(line), pd.DatetimeIndex(line.x)
    when = bo.local_index(src.frame['timestamp'], TZ)
    after = when[big[0]]  # 拿掉 big 之後，第 big[0] 列就是空檔後的第一列
    k = int(np.searchsorted(xs, after))
    assert np.isnan(ys[k - 1]) and when[big[0] - 1] < xs[k - 1] < after  # 空檔裡有一個空值點：線在這裡斷開
    assert int(np.isnan(ys).sum()) == 1  # 3 列的缺列短於一格（這份約 3 小時 30 分鐘），不斷開
    assert len(xs) <= 2 * bo.MAX_POINTS and xs.is_monotonic_increasing
    short, sres = _year_source(10, holes=((300, 330),))  # 資料短時，相隔超過 2 個取樣間隔就斷開
    sline = bo.overview_figure(short, sres, ['P01'], EMPTY).data[0]
    assert int(np.isnan(_ys(sline)).sum()) == 1 and len(sline.x) == len(short.frame) + 1
    # 每天 10:00 起一段 5～6.5 小時的空檔（一天比一天長）、上限 50 格：走勢點剛好每一格都畫滿 2 點。斷點另計、最多上限的 1/10
    # （5 個），最長的先斷；不能因為 2 倍上限已經用完就一個都不斷
    many, mres = _year_source(10, holes=[(144 * d + 60, 144 * d + 90 + d) for d in range(10)])
    tight = bo.overview_figure(many, mres, ['P01'], EMPTY, max_points=50).data[0]
    gone = pd.DatetimeIndex(tight.x)[np.isnan(_ys(tight))]
    assert sorted(gone.day) == [6, 7, 8, 9, 10] and len(tight.x) <= 2 * 50 + 50 // bo.BREAK_SHARE


def test_step2_and_4_say_what_the_picture_cannot_show_and_what_is_held_out(ws):
    """WHY（九關更新 §3.3；檢視 B2、B4、B5、B12、D2、D5、F5、F6）：使用者進第②關第一眼要看到圖、框選的按鈕要貼著圖；圖下要說
    清楚：停機標了幾段（清單有每一段的起訖，照著打就能框掉）、圖的解析度、顏色代表什麼、怎麼放大再框；框進來的最後 2 成會被
    留去驗證（使用者以為框的全是訓練資料，那一段也要是正常生產）；批內有幾列停機或轉換、合計不到 1 成而照用的批有幾批、是哪幾批
    （統計量會被那幾列帶著走）——要數真的不是穩態的列，只缺列的批不算（用穩態比例小於 1 判斷會把它算進去）；資料版本記的取樣
    間隔和資料不同時，每一批都被判成資料不完整，畫面要指到真正的原因。既有測試沒有覆蓋。"""
    lb, bo = _lb(), _bo()
    grid = fx.process_grid(days=30, start='2025-01-01',
                           mode_runs=[(fx.row_of('2025-01-10 10:00'), fx.row_of('2025-01-10 10:30'), 'maintenance'),
                                      (fx.row_of('2025-01-14 15:00'), fx.row_of('2025-01-14 15:20'), 'transition')],
                           drop_rows=[(fx.row_of('2025-01-18 09:00'), fx.row_of('2025-01-18 09:30'))])
    grid, left = fx.place_lab(grid, fx.samples_at([_m(d) for d in range(30)]))
    assert left == []
    rec = fx.own_snapshot(ws['root'], grid, title='短停機')[1]
    loaded = callback('_bw_load')(1, f"ws:{rec['id']}", 'L1', '純度')
    q1 = loaded[0]
    assert '上面的圖與批數就重算' in _text(loaded[12])  # 設定移到圖下面，連動的字跟著改
    assert '預期取樣間隔' not in _text(loaded[1]) and callback('_bw_cadence_warn')(q1) == ''  # 記對時不出現
    s = _settings(q1)
    _d, fig, _h, summary, _l = _draft(q1, s)
    text = _text(summary)
    res = bw.draft_result(q1, s, EMPTY)
    sp = lb.time_split(res)
    assert sp['n_valid_side'] >= 1
    assert (f"照目前的設定與框選：可用約 {sp['n_candidates']} 批；依取樣時間最後 2 成（約 {sp['n_valid_side']} 批，"
            f"{bo.local_text(sp['split_time'], TZ)} 以後取樣的）會留著驗證、不拿來建模，所以這一段也要是正常生產。") in text
    usable_with = '可用的批裡，有 1 批的時窗含停機的列、1 批只含轉換的列（合計不到 1 成，所以照用）；這幾批的平均、最大、最小'
    assert usable_with in text
    br = res['batch_rows']
    only_missing = br[br['local_time'] == '2025-01-19 04:00'].iloc[0]
    assert bool(only_missing['usable']) and only_missing['steady_frac'] < 1  # 只缺列：照穩態比例判會被算成含停機
    found = bo.used_with_stops(bw.lab_source_for(q1), res)
    when = dict(zip(br['sample_id'].astype(str), br['local_time']))
    assert {when[k]: v for k, v in found.items()} == {'2025-01-11 04:00': (3, 0), '2025-01-15 04:00': (0, 2)}
    assert '這份資料標了停機 1 段（最短 30 分鐘、最長 30 分鐘；短於圖上一格〔約 20 分鐘〕的 0 段）' in text
    assert _table(summary).data == [{'start': '2025-01-10 10:00', 'end': '2025-01-10 10:30', 'span': '30 分鐘', 'minutes': 30}]
    assert '這張圖每條線最多畫 2,500 個時間格：這份資料約每 20 分鐘一格，每格只畫最高與最低兩點；計算一律用全部資料。' in text
    few = _text(_draft(q1, s, {'modeling': [[bo.to_utc_iso('2025-01-05 00:00', TZ), bo.to_utc_iso('2025-01-08 00:00', TZ)]],
                               'excluded': []})[3])
    assert '可用的批太少，留不出驗證批' in few and '會留著驗證' not in few
    # 第④關：同一句，表的記號欄標出是哪幾批、記號說明有 ▲
    _tok, msg, *_rest, table = _cut(q1, s, ['P01'])
    assert usable_with in _text(msg)
    by_time = {r['time']: r for r in _table(table).data}
    assert '▲ 批內有 3 列停機或轉換' in by_time['2025-01-11 04:00']['marker']
    assert '▲ 批內有 2 列停機或轉換' in by_time['2025-01-15 04:00']['marker']
    assert '▲' not in by_time['2025-01-19 04:00']['marker'] and '▲＝' in _text(table)
    # 版面：圖在六個設定前面；起訖兩格與兩顆鈕緊貼圖下；顏色說明、放大再框、看停機選哪個參數都在
    panel = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bwp2')
    nodes = list(_walk(panel))
    ids = [getattr(c, 'id', None) for c in nodes]
    assert ids.index('bw-overview') < ids.index('bw-box-start') < ids.index('bw-draft-summary') < ids.index('bw-cadence')
    assert ids.index('bw-cadence') < ids.index('bw-hist') and ids.index('bw-cadence-warn') < ids.index('bw-overview')
    kids = panel.children.children
    graph = next(k for k, c in enumerate(kids) if getattr(c, 'id', None) == 'bw-overview')
    assert 'bw-box-start' in [getattr(c, 'id', None) for c in _walk(kids[graph + 1])]
    # 期望值改變（修正回合 1，V3-S5 (a)）WHY：1280×900 與 1024×768 進第②關都要先捲動才看得到圖（圖頂在 876／898 像素，被頁尾按鈕列
    # 蓋住）；圖上面那兩段拖曳、放大的長說明把圖往下推約 125 像素。圖的正上方只留「上圖要看的製程參數」與一句短的，長說明移到起訖
    # 兩格與兩顆鈕下面：總覽圖 → 起訖兩格與兩顆鈕 → 說明 → 六個設定
    where = {c.children: i for i, c in enumerate(nodes) if isinstance(getattr(c, 'children', None), str)}
    assert ids.index('bw-trend-params') < where[bw.DRAG_SHORT] < ids.index('bw-overview')
    assert ids.index('bw-add-exclude') < where[bw.DRAG_NOTE] < where[bw.ZOOM_NOTE] < ids.index('bw-cadence')
    above = [c.children for c in nodes[:ids.index('bw-overview')] if isinstance(getattr(c, 'children', None), str)]
    assert bw.DRAG_SHORT == '在圖上左右拖曳，框出要拿來訓練的期間（怎麼放大再框，看圖下面的說明）。'
    assert bw.DRAG_NOTE not in above and bw.ZOOM_NOTE not in above and bw.OVERVIEW_COLORS not in above, above
    page = _text(panel)
    assert bw.OVERVIEW_COLORS in page and bw.ZOOM_NOTE in page and '要看停機，選主要進料流量' in page
    assert '切批設定（先用預設值就能往下走；批的範圍、延遲在這裡改）' in page
    # 修正回合 1（V3-S1）WHY：放大再框那句是暫定字，畫面驗證者用真滑鼠實測：工具列是滑鼠移到圖上才出現的英文按鈕；按「加入建模區間」
    # 「加入排除區間」或「刪除」後圖會跳回整段、也換回框選；框選時點兩下只取消圖上的框、不會回整段；「線不會變細」容易讀成線條
    # 粗細。照實測定稿，少一件都會讓人以為放大壞了
    zoom = bw.ZOOM_NOTE
    for words in ('滑鼠移到圖上', '英文', '放大鏡（Zoom）', '左右拖曳', '虛線方框（Box Select）', '換回框選', '最右邊的房子（Reset axes）',
                  '點兩下只會取消圖上的框、不會回到整段', '「加入建模區間」「加入排除區間」或「刪除」後，圖會回到整段、也換回框選',
                  '要再放大請重按放大鏡', '不會畫得更細', '每格最高、最低兩點', '停機段清單', '直接在上面兩格打起訖'):
        assert words in zoom, (words, zoom)
    assert '線不會變細' not in zoom
    # 兩段長說明移到起訖兩格下面了：「下面兩格」要跟著改成「上面兩格」（不然照字找不到那兩格）
    assert '下面兩格' not in bw.DRAG_NOTE + zoom and '起訖會填進上面兩格' in bw.DRAG_NOTE
    # 修正回合 1（V3-S6 第 4 點）WHY：有運轉狀態欄時停機的列先改成空才畫，選進料流量也看不到它掉下去；要說去看「運轉狀態」那一格
    assert bw.TREND_HELP == ('要看停機，選主要進料流量這類一停就掉下去的參數。資料有運轉狀態欄時，停機的列不畫在線上，請看「運轉狀態」'
                             '那一格的記號。')
    # 資料版本記 60 秒、資料實際每 600 秒一列（取樣間隔留在預設）：載入訊息與第②關都寫兩個數字和怎麼改
    from health_index.deploy.data_workspace import DataWorkspace
    g60, _left = fx.place_lab(fx.process_grid(days=8, start='2025-01-01'), fx.samples_at([_m(d) for d in range(8)]))
    mapping = fx.snapshot_mapping(g60, lab={'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'}},
                                  value_kind='time_weighted_average')
    mapping['sample_seconds'] = 60
    store = DataWorkspace(ws['root'])
    r60 = store.create_snapshot(store.upload('sixty.csv', g60.to_csv(index=False).encode('utf-8'))['id'], mapping,
                                title='記成 60 秒')
    wrong = callback('_bw_load')(1, f"ws:{r60['id']}", 'L1', '純度')
    note = ('這份資料版本記的取樣間隔是 60 秒，但資料實際每 600 秒一列：每一批都會被判成資料不完整。請到資料管理用原檔重新保存，'
            '把「預期取樣間隔」改成 600。')
    assert note in _text(wrong[1]) and note in _text(callback('_bw_cadence_warn')(wrong[0]))
    assert callback('_bw_cadence_warn')(None) == ''
    # 修正回合 1（V2-S2 (f)）：有橘框時，載入成功那句照樣在（只剩橘框時，人不知道到底載入了沒、下一步要做什麼）
    assert '已載入：記成 60 秒' in _text(wrong[1]) and bw.LOAD_NEXT in _text(wrong[1]), _text(wrong[1])
    # 修正回合 1（V2-S2 (a)）WHY：「照用但含停機的批」數的是時窗 [起列, 迄列) 裡不是穩態的列；少數第一列、或把不能用的批也算進去，
    # 那一句與第④關的 ▲ 就會漏掉或多出批（上面的夾具沒有落在時窗頭尾的列、也沒有因停機而不能用的批，查不出來）。轉換剛好在某一批
    # 時窗的第一列、停機剛好在另一批的最後一列，再加一段 4 小時的停機（超過 1 成，那一批不能用）
    r = fx.row_of
    edge_grid = fx.process_grid(days=10, start='2025-01-01',
                                mode_runs=[(r('2025-01-03 04:00'), r('2025-01-03 04:10'), 'transition'),
                                           (r('2025-01-05 03:50'), r('2025-01-05 04:00'), 'maintenance'),
                                           (r('2025-01-07 06:00'), r('2025-01-07 10:00'), 'maintenance')])
    edge_grid, _left = fx.place_lab(edge_grid, fx.samples_at([_m(d) for d in range(10)]))
    eq = bw.load_source(f"ws:{fx.own_snapshot(ws['root'], edge_grid, title='時窗頭尾')[1]['id']}", 'L1', '純度')
    ers = bw.draft_result(eq, _settings(eq), EMPTY)
    ebr = ers['batch_rows'].set_index('local_time')
    stamp = bo.local_index(bw.lab_source_for(eq).frame['timestamp'], TZ).strftime('%Y-%m-%d %H:%M')
    assert stamp[int(ebr.loc['2025-01-04 04:00', 'row_start'])] == '2025-01-03 04:00'      # 前提：轉換是那一批時窗的第一列
    assert stamp[int(ebr.loc['2025-01-05 04:00', 'row_end']) - 1] == '2025-01-05 03:50'    # 前提：停機是那一批時窗的最後一列
    assert bool(ebr.loc['2025-01-04 04:00', 'usable']) and bool(ebr.loc['2025-01-05 04:00', 'usable'])
    assert not bool(ebr.loc['2025-01-08 04:00', 'usable'])                                # 前提：4 小時停機那一批不能用
    efound = bo.used_with_stops(bw.lab_source_for(eq), ers)
    ewhen = dict(zip(ers['batch_rows']['sample_id'].astype(str), ers['batch_rows']['local_time']))
    assert {ewhen[k]: v for k, v in efound.items()} == {'2025-01-04 04:00': (0, 1), '2025-01-05 04:00': (1, 0)}, efound
    etable = {row['time']: row for row in _table(_cut(eq, _settings(eq), ['P01'])[-1]).data}
    assert '▲' not in etable['2025-01-08 04:00']['marker'] and etable['2025-01-08 04:00']['used'] == '否'
    assert '▲ 批內有 1 列停機或轉換' in etable['2025-01-04 04:00']['marker'] and '▲' in etable['2025-01-05 04:00']['marker']
    # 畫面字的規矩：括號不套括號、不得出現「試用」（新加的字都在這幾段裡）
    for shown in (text, _text(msg), _text(table), page, _text(wrong[1]), *[str(c) for t in fig.data if t.customdata is not None
                                                                           for c in t.customdata]):
        assert _paren_depth(shown) <= 1 and '試用' not in shown, shown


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


# ---------------------------------------------------------------- 九關更新 §3.2：60 個參數時的第③～⑤關
WIDE = tuple(f'L1-FIC-{1000 + k}.PV' for k in range(1, 61))  # 60 個參數，名稱和現場點位一樣長（14 個字）


@pytest.fixture
def wide_ws(tmp_path, monkeypatch):
    """60 個參數（WIDE）的自家資料版本（台灣時區、有運轉狀態欄）：2025-01-01 起 14 天、每天 04:00 例行（化驗值 100＋第幾天）；
    01-06 06:00～14:00 60 個參數全部空格（01-07 那一批 60 個參數都不足）。第 13 個參數有點位描述。可用 12 批（第 1～13 天扣掉
    01-07）→ 建模用 10、驗證用 2。回 {q1, source}。"""
    from health_index.deploy import workspace_datasets as wsd
    root = tmp_path / 'wide'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()
    holes = [(p, fx.row_of('2025-01-06 06:00'), fx.row_of('2025-01-06 14:00')) for p in WIDE]
    grid = fx.process_grid(days=14, start='2025-01-01', params=WIDE, holes=holes)
    grid, left = fx.place_lab(grid, fx.samples_at([_m(d) for d in range(14)], values=[100.0 + d for d in range(14)]))
    assert left == []
    rec = fx.own_snapshot(root, grid, descriptions={WIDE[12]: '第二反應器溫度'}, title='60 個參數')[1]
    source = f"ws:{rec['id']}"
    yield dict(q1=bw.load_source(source, 'L1', '純度'), source=source)
    wsd.clear_cache()


def test_step3_4_with_sixty_parameters_have_bulk_buttons_short_lists_and_sampling_times_on_hover(wide_ws, monkeypatch):
    """WHY（九關更新 §3.2；檢視 B13、D12、D10、B7、C12）：60 個參數時，第③關只想留幾個關鍵參數得一個一個點掉 50 幾個——要有
    「全選」「全不選」。第④關「不足：」後面把 60 個參數名全接上去，第一列高 1,045 像素、切完批第一眼像一大片空白——最多列 3 個、
    接「…等 N 個」（原因欄同樣），完整的留在滑過的提示框，不少資訊。疊圖滑過只寫「P7」對不到日期：看到某一批掉下去（多半是短暫
    停機），回不了第②關框掉那一天——以化驗切批時要寫當地取樣時間；固定時長切批（簡易設定）沒有取樣時間，照舊。既有測試沒有
    覆蓋（舊的第③關沒有這兩顆鈕；第④關的表只用 2 個參數測，不會截；疊圖的滑過字沒有測）。"""
    q1 = wide_ws['q1']
    page = {c.id: c for c in _walk(bw.layout()) if isinstance(getattr(c, 'id', None), str)}
    assert page['bw-params-all'].children == '全選' and page['bw-params-none'].children == '全不選'
    opts = callback('_bw_load')(1, wide_ws['source'], 'L1', '純度')[2]
    assert [o['value'] for o in opts] == list(WIDE)
    bulk = callback('_bw_params_bulk')
    _press(monkeypatch, 'bw-params-none')
    assert bulk(0, 1, opts) == []
    _press(monkeypatch, 'bw-params-all')
    assert bulk(1, 1, opts) == list(WIDE)  # 照勾選框的順序
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-params-all', triggered=[{'value': 0}]))
    assert bulk(0, 0, opts) is no_update  # 重新掛上的按鈕（值 0）不是點擊
    tok, _msg, *_r, table = _cut(q1, _settings(q1), list(WIDE))
    # 修正回合 1（第 15 點）WHY：疊圖的參數下拉原本只寫點位名，60 個參數時看不出哪個是第二反應器溫度；字和第③、⑤、⑦關同一種
    src = bw.lab_source_for(q1)
    ovopts, ovvalue = _r[2], _r[3]
    assert ovopts == [{'label': bw.bo.param_label(p, src.descriptions, src.units), 'value': p} for p in WIDE] and ovvalue == WIDE[0]
    assert '第二反應器溫度' in ovopts[12]['label']
    # 修正回合 2（R2 may_skip 2）WHY：選項換成「名稱（描述，單位）」後，323 像素寬的字在寫死 260 像素的下拉收合時被截成
    # 「L1-PI-1307.PV（P-101 進料…」；下拉要跟著格子放寬（有上限，不拉滿整列），至少約 360 像素放得下
    ov = page['bw-ovparam'].style
    assert '260px' not in ov.values() and ov.get('width') == '100%' and int(ov['maxWidth'].removesuffix('px')) >= 360, ov
    dt = _table(table)
    row = next(r for r in dt.data if r['time'] == '2025-01-07 04:00')
    assert row['used'] == '否' and len(row['counts']) <= 80, (len(row['counts']), row['counts'])
    assert row['counts'].endswith('…等 60 個') and sum(p in row['counts'] for p in WIDE) == 3, row['counts']
    assert '…等 60 個）' in row['reason'] and sum(p in row['reason'] for p in WIDE) == 3, row['reason']
    tip = dt.tooltip_data[dt.data.index(row)]  # 完整的參數名留在滑過的提示框
    assert all(p in tip['counts']['value'] for p in WIDE) and all(p in tip['reason']['value'] for p in WIDE), tip
    c = bw._CUT[tok]
    local = bw.gold_candidates(tok)['local']
    fig = bw.overlay_figure(tok, WIDE[0], 0)
    assert [t.hovertemplate for t in fig.data[:len(c['spans'])]] == [
        f'{t} 取樣的那一批（第 {i} 批）<extra></extra>' for i, t in enumerate(local, 1)]
    fixed = bw.do_cut('tep_fleet', 'A', None, None, 10)  # 固定時長切批：沒有取樣時間，照舊寫第幾批
    ffig = bw.overlay_figure(fixed, bw._CUT[fixed]['x_columns'][0], 0)
    assert ffig.data[0].hovertemplate == 'P1<extra></extra>' and ffig.data[1].hovertemplate == 'P2<extra></extra>'


# ---------------------------------------------------------------- 第⑤～⑧關接上切批結果
def test_lab_cut_feeds_steps_5_to_8_and_step_8_validates(ws, monkeypatch, val_logs):
    """WHY（W3a §2.3；主代理擇定 (1)）：第⑤～⑦關讀 _CUT 的鍵，以化驗切批的結果要能直接接著轉換、資料檢查、建模；第⑥關手打的
    起訖沒寫時差時要照這份資料的時區解讀（照 UTC 解讀會差 8 小時、丟 TypeError 出英文）。
    期望值改變（AF6，施工圖 W3b §6 第 4 條；設計 §2.7、F-65）：第⑧關從「白話擋下」變成「依時間驗證」——按「驗證」回驗證結果；
    固定分鐘數重切那條舊路遇到這種模型要白話擋下、叫人回第⑧關按「驗證」；還沒驗證時「下一步」停在第⑧關、驗證後才到第⑨關；
    示範資料的模型驗證也不丟例外（舊程式在時區丟 TypeError 的那一處）。「不重切」由 T-W3b-10 測（不重複）。改名：原名
    test_lab_cut_feeds_steps_5_to_7_and_step_8_refuses_instead_of_recutting。"""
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
    # 期望值改變（AF4，設計 §2.5、§2.7）：以化驗切批的模型只能用第⑥關確認的、分割點以前的合格批建；不經確認就擋下
    # （不默默用全部的批）。意圖不變：第⑤～⑦關接得上以化驗切批的結果。
    gold = bw.confirm_gold(tok, [], {}, '合成夾具', '王小明', bw.data_check(tok, ['mean', 'std'])['reviewed'])
    model = bw.fit_from_job(job, tok, golden, gold=gold)
    assert bw.is_lab_model(model)
    trim = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bw-trim')
    assert trim.value == 0  # 第⑤⑥關照舊讀這個值：化驗批不修剪頭尾（LabRule.trim_frac＝0），否則特徵和配方算的不同
    # 這條的模型直接由 fit_from_job 建（沒經過第⑦關的「建立模型」）：第⑦關交給第⑧關的介面（W3b §2.5）由測試自己給
    bw._MODEL_META[model]['feature_select'] = {'selected': list(bw._MODELS[model][1]), 'scores': None}
    _press(monkeypatch, 'bw-val-run')
    stok, shown = callback('_bw_validate')(1, model, tok, job, gold, '王小明')
    assert stok is not None and bw._SCORES[stok]['kind'] == 'lab_validation', _text(shown)
    with pytest.raises(ValueError, match='第⑧關按「驗證」'):  # 舊的固定分鐘數重切那條路：白話擋下
        bw.score_test_interval(q1['name'], 'L1', None, None, None, model, params, ['mean', 'std'], 0)
    nav = callback('_bw_nav')
    args = [q1, 'L1', params, tok, job, model, None, golden, golden, '合成夾具', None, golden, 'L1', 'A', 'P-1', None]
    _press(monkeypatch, 'bw-next')
    step, message = nav(1, 0, 8, *args)
    assert step == 8 and '請先按「驗證」' in message
    args[6] = stok
    assert nav(1, 0, 8, *args) == (9, '')
    # 修正回合 F12（V2 建議 6）：第⑨關的「下一步」就是「保存模型」，失敗訊息由保存那一支也寫進 bw-navmsg；換頁這一支同一下點擊
    # 不能把它清掉（兩個 callback 誰先回來不一定）
    assert nav(1, 0, 9, *args) == (no_update, no_update)
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    dtok = bw.do_lab_cut(demo, bw.settings_defaults(demo), EMPTY, ['xmeas01'])
    djob = next(bw._token)
    bw._JOBS[djob] = {**bw.convert_cells(dtok, ['xmeas01'], ['mean'], 0), 'done': True, 'error': None}
    dgold = bw.confirm_gold(dtok, [], {}, '示範', '王小明', bw.data_check(dtok, ['mean'])['reviewed'])  # AF4（同上）
    dmodel = bw.fit_from_job(djob, dtok, [], gold=dgold)
    bw._MODEL_META[dmodel]['feature_select'] = {'selected': list(bw._MODELS[dmodel][1]), 'scores': None}
    _press(monkeypatch, 'bw-val-run')
    dstok, dshown = callback('_bw_validate')(1, dmodel, dtok, djob, dgold, '王小明')  # 舊程式在時區丟 TypeError 的那一處
    assert dstok is not None and bw._SCORES[dstok]['kind'] == 'lab_validation', _text(dshown)
    # 修正回合 F15：第⑥關的說明不再提已拿掉的「基準候選」「第四步」
    sixth = _text(next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bwp6'))
    assert '基準候選' not in sixth and '第四步' not in sixth


# ---------------------------------------------------------------- 資料管理的兩顆按鈕
def test_data_management_names_both_builds_and_the_quality_one_opens_step1(ws, monkeypatch, tmp_path):
    """WHY（設計 §2.1 審查 B N2）：同一份資料可以建兩種完全不同的模型（連續監控只看製程參數；品質模型用化驗值），一顆「建第一個
    基準」分不出來；品質模型那顆要帶到精靈第①關、選好這份資料版本；沒有化驗值的資料版本按了也建不了，要先停用並說明；重新
    掛上的按鈕（值 0）不是點擊。修正回合 F11：精靈裡選好的資料版本被刪掉後，不能再拿記憶體裡的舊資料繼續做（已載入的資料
    一起清掉、守門擋在第①關），改選別份資料後灰色的「找不到…」選項不留在下拉裡。"""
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
        for kept in (f"ws:{nozone['id']}", f"ws:{ws['plain']['id']}"):
            assert sources('batchwiz', kept)[1] is no_update, (ready, kept)
        # 期望值改變（修正回合 F11）：資料管理裡已經沒有的版本照樣不換成別份，但同一個值要再送一次（見下）
        assert sources('batchwiz', 'ws:no-such-version')[1] == 'ws:no-such-version', ready
    # AF4（AF3 留給 AF4）：值留著還不夠——瀏覽器的下拉遇到不在選項裡的值會自己清掉，第一次回來只寫「請先選資料來源」、
    # 第二次就默默改選別份。被刪掉的資料版本要留成一個不能選、寫明「找不到」的選項，第①關才說得出為什麼不能用
    deleted = 'ws:' + 'f' * 32  # 格式正確、但資料管理裡已經沒有這份
    opts, value = sources('batchwiz', deleted)
    gone = [o for o in opts if o['value'] == deleted]
    # 期望值改變（修正回合 F11）：只留選項還不夠——值不變時第①關不會重跑，「已載入：…」、機台、化驗項目都還在，「下一步」照樣
    # 放行，第②關拿記憶體裡被刪版本的資料算批數。同一個值再送一次（Dash 不比較新舊值）：清掉已載入的資料與之後每一關
    # （_stage_values('bw-q1')，第①關的測試），機台與化驗項目清空、第①關寫「找不到…」，守門就擋在第①關（還沒載入）
    assert value == deleted and len(gone) == 1 and gone[0].get('disabled') is True
    assert '找不到這份資料版本' in gone[0]['label']
    machines, machine, items, item, note = callback('_bw_source_choices')(deleted)
    assert (machines, machine, items, item) == ([], None, [], None) and '找不到這份資料版本' in _text(note)
    assert deleted not in {o['value'] for o in sources('batchwiz', ws['source'])[0]}  # 只留目前選的那一份
    # 改選別份資料後，灰色的「找不到…」選項拿掉；還選著它時留著（第①關才寫得出原因）
    drop = callback('_bw_drop_gone')
    assert drop(deleted, opts) is no_update
    rest = drop(ws['source'], opts)
    assert deleted not in {o['value'] for o in rest} and len(rest) == len(opts) - 1


# ================================================================ AF4：第⑤關每批特徵、第⑥關合格基準與依時間分割
# 設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版 §0.2（為準：筆數放進勾選框、預設不勾、勾了就進模型）、§2.4、
# §2.5、§4.2 第 2.4、2.5 列；施工圖 W3a §4.8（time_split）。第⑤⑥關的新函式、新 callback 在未改的程式上不存在，各條紅在
# 「沒有這個函式／callback」或舊的英文字。
GOLD_DAYS = 60
SPLIT_DAY = 49   # 第 1～59 天各一批可用（第 0 天的時窗在資料開始之前）：59 批 → 驗證 floor(59 × 0.2)＝11 批，第 49 天起是驗證用


def _gold_value(d):
    """第 d 天例行化驗值：50 附近小幅變動（±1.5）；第 10 天（建模用）80、第 55 天（驗證用）20 明顯離群；第 30 天 56（不算離群，
    但在規格 45～55 之外）。"""
    return {10: 80.0, 30: 56.0, 55: 20.0}.get(d, 50.0 + 0.5 * ((d * 37) % 7 - 3))


@pytest.fixture
def gold_ws(tmp_path, monkeypatch):
    """第⑥關用的自家資料版本產生器（台灣時區、有運轉狀態欄、2025-01-01 起 60 天、每天 04:00 例行）：第 20 天 04:00 起 24 小時
    P01 加一段 0→10 的斜坡（第 21 天那一批曲線不平穩；自動平穩檢查對一格的階梯不夠敏感，用斜坡）；第 25 天 08:00～09:00 的
    P02 空 6 格（第 26 天那一批仍完整、可用，但有缺值，自動判斷不了平穩）。``make(title, values=None, spec=None, at=None,
    edit=None)``：化驗值、規格上下限、改某天的取樣時刻、再改製程格點（``edit(grid)``，AF5a 修正回合 F4）。"""
    from health_index.deploy import workspace_datasets as wsd
    root = tmp_path / 'gold'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()

    def make(title, values=None, *, spec=None, at=None, edit=None):
        grid = fx.process_grid(days=GOLD_DAYS, start='2025-01-01',
                               holes=[('P02', fx.row_of('2025-01-26 08:00'), fx.row_of('2025-01-26 09:00'))])
        ramp = grid.index[fx.row_of('2025-01-21 04:00'):fx.row_of('2025-01-22 04:00')]
        grid.loc[ramp, 'P01'] = grid.loc[ramp, 'P01'] + np.linspace(0.0, 10.0, len(ramp))
        if edit is not None:
            edit(grid)
        values = [_gold_value(d) for d in range(GOLD_DAYS)] if values is None else values
        minutes = [_m(d, (at or {}).get(d, '04:00')) for d in range(GOLD_DAYS)]
        grid, left = fx.place_lab(grid, fx.samples_at(minutes, values=values))
        assert left == []
        lab = {'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999', **(spec or {})}}
        rec = fx.own_snapshot(root, grid, lab=lab, descriptions={'P01': '主進料流量'}, title=title)[1]
        return bw.load_source(f"ws:{rec['id']}", 'L1', '純度')
    yield make
    wsd.clear_cache()


def _sid(day, hhmm='04:00'):
    """第 day 天 hh:mm（當地）那筆化驗的批號（W3a §4.4：{化驗項目}@{取樣時間 UTC ISO}#{序號}）。"""
    t = (pd.Timestamp('2025-01-01') + pd.Timedelta(minutes=_m(day, hhmm))).tz_localize(TZ).tz_convert('UTC')
    return f'純度@{t.isoformat()}#0'


def _local(day, hhmm='04:00'):
    return (pd.Timestamp('2025-01-01') + pd.Timedelta(minutes=_m(day, hhmm))).strftime('%Y-%m-%d %H:%M')


def _press(monkeypatch, button):
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id=button, triggered=[{'value': 1}]))


def _edit(monkeypatch, button, tok, q1, *, selected=None, excluded=(), why=None, reviewed=None):
    """第⑥關排除／加回／依化驗值篩選／排除不平穩的批：按 ``button``，回 (排除的批, 原因, 訊息, 框選)。"""
    _press(monkeypatch, button)
    # 呼叫方式改變（F1，施工圖 §6 第 4 條）：多一顆「排除框選的批（化驗錯誤）」，Input 接在 bw-apply-auto 後面；期望不變
    clicks = [int(button == b) for b in ('bw-gold-box-out', 'bw-gold-box-in', 'bw-gold-filter', 'bw-apply-auto',
                                         'bw-gold-lab-error')]
    return callback('_bw_gold_edit')(*clicks, tok, selected, list(excluded), dict(why or {}), reviewed, q1)


def _box(*sids):
    """圖上框選到的點（plotly selectedData；customdata 第一格是批號）。"""
    return {'points': [{'customdata': [s, '']} for s in sids]}


def _outputs(name):
    from frontend.demo_app import app
    hit = next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == name)
    return {f'{o.component_id}.{o.component_property}' for o in hit['output']}


def _named(name, values):
    """callback 的輸出照「元件.屬性」取（輸出很多時不靠位置）。"""
    from frontend.demo_app import app
    hit = next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == name)
    return dict(zip((f'{o.component_id}.{o.component_property}' for o in hit['output']), values))


def _wait_job(job):
    import time
    for _ in range(400):
        if bw._JOBS[job]['done']:
            return bw._JOBS[job]
        time.sleep(0.05)
    raise AssertionError('轉換計算沒有完成')


def _red(node):
    return 'pg-inline-feedback' in str(node)


def _cleared_by(field):
    """「改了要清掉」那幾個 callback 裡，輸入有 field 的：{元件: 清成什麼}（合併）。"""
    from frontend.demo_app import app
    out: dict = {}
    for c in app.callback_map.values():
        if c.get('callback') and c['callback'].__name__ == 'clear_stage' and field in [i['id'] for i in c['inputs']]:
            outs = [o.component_id for o in c['output']]
            out.update(zip(outs, c['callback'].__wrapped__(*([None] * len(c['inputs'])))))
    return out


def _reachable(start):
    """從 start＝(元件, 屬性) 出發，沿著每個 callback「輸入 → 輸出」走得到的 (元件, 屬性)（含 clientside；pattern 元件以 type 代表）。"""
    from frontend.demo_app import app

    def key(cid, prop):
        return ('pattern:' + str(cid.get('type')), prop) if isinstance(cid, dict) else (cid, prop)
    edges: dict = {}
    for c in app.callback_map.values():
        outs = c['output'] if isinstance(c['output'], (list, tuple)) else [c['output']]
        for i in c['inputs']:
            edges.setdefault(key(i['id'], i['property']), set()).update(key(o.component_id, o.component_property)
                                                                        for o in outs)
    seen: set = set()
    todo = [tuple(start)]
    while todo:
        k = todo.pop()
        if k not in seen:
            seen.add(k)
            todo.extend(edges.get(k, ()))
    return seen


def test_step5_stats_are_chinese_checkboxes_and_count_is_opt_in_with_a_note_that_follows_the_batch_extent(ws):
    """WHY（設計 §2.4、§0.2；AF3 留給 AF4）：分析師列的 8 種統計量要用中文勾（畫面原本是 mean、std 這類代碼）；內部代碼與配方
    存的鍵不改（改了存檔、配方與之後的審查就對不上）；預設只勾平均、標準差。「筆數」：化驗前固定 N 小時時只反映缺資料或停機，
    預設不勾、說明寫「不建議勾」；選「兩次例行化驗之間」時筆數代表兩次化驗隔多久，說明要跟著換；勾了就真的進模型特徵
    （§0.2 推翻 §2.4 的「筆數不當特徵」與 §4.2 第 2.4 列）。既有測試沒有覆蓋（舊的勾選框沒有說明，筆數也照樣進特徵）。"""
    page = {c.id: c for c in _walk(bw.layout()) if isinstance(getattr(c, 'id', None), str)}
    stats = page['bw-stats']
    assert [o['label'].strip() for o in stats.options] == ['平均', '最大', '最小', '中位數', '標準差', '全距', '變異係數', '筆數']
    assert sorted(o['value'] for o in stats.options) == sorted(bw._STATS_ALL) and stats.value == ['mean', 'std']
    assert bw._STATS_ALL == ('mean', 'std', 'min', 'max', 'range', 'median', 'count', 'cv')  # 內部代碼不改
    q1 = _q1(ws)
    tok = _cut(q1, _settings(q1), ['P01', 'P02'])[0]
    note = _text(callback('_bw_count_note')(tok))
    assert '化驗前固定 24 小時' in note and '只反映缺資料或停機' in note and '不建議勾' in note and '會當成模型的特徵' in note
    between = _cut(q1, _settings(q1, extent='between'), ['P01', 'P02'])[0]
    note2 = _text(callback('_bw_count_note')(between))
    assert '兩次例行化驗之間' in note2 and '代表兩次化驗隔多久' in note2 and '不建議勾' not in note2
    assert '化驗前固定' in _text(callback('_bw_count_note')(None)) and '兩次例行化驗之間' in _text(callback('_bw_count_note')(None))
    assert not [c for c in bw.convert_cells(tok, ['P01', 'P02'], ['mean', 'std'], 0)['xs_cols'] if c.endswith('__count')]
    assert {'P01__count', 'P02__count'} <= set(bw.convert_cells(tok, ['P01', 'P02'], ['mean', 'count'], 0)['xs_cols'])
    job, _off, opts, first = callback('_bw_convert')(1, tok, ['P01', 'P02'], ['mean', 'max', 'std', 'count'], 0)
    assert [o['label'] for o in opts] == ['平均', '最大', '標準差', '筆數'] and [o['value'] for o in opts] == [
        'mean', 'max', 'std', 'count'] and first == 'mean'
    _wait_job(job)
    _prog, _stop, grid = callback('_bw_poll')(1, 'mean', job, 'same')
    figs = [c.figure for c in _walk(grid) if hasattr(c, 'figure')]
    titles = [f.layout.title.text for f in figs]
    assert titles == ['P01 的平均（主進料流量）', 'P02 的平均'] and not any('__' in t or 'mean' in t for t in titles)
    assert 'param×stat' not in _text(grid) and 'mean' not in _text(grid)
    # 九關更新 §3.2（檢視 B10、A6、C8）：使用者拿分析師的原文（mean、std…、X Indicator）問「網頁上看不看得到」——勾選框的字不動
    # （上面鎖著），框下加一行中英對照；說明寫出這一關就是分析師做法的第 4 步、指標是什麼；統計量其實是對匯入的每一列（例如
    # 10 分鐘平均）算的，刻度說明不能寫成「原始讀值」。B13：一個統計量都沒勾就按「轉換計算」，原本畫面一點反應都沒有
    fifth = _text(page['bwp5'])
    assert bw.STAT_EN_NOTE in fifth and all(f'{bw.STAT_ZH[s]} {s}' in bw.STAT_EN_NOTE for s in bw.STAT_ORDER)
    assert '資料分析師做法的第 4 步' in fifth and 'X Indicator' in fifth and '第⑦關挑特徵的候選' in fifth
    assert '原始讀值' not in fifth and '匯入的每一列（例如 10 分鐘平均）' in bw.SCALE_HELP
    # 修正回合 2（R2 may_skip 4）WHY：畫面整句沒有外引號時用「」（AF5a F14；第⑦關那句已改成「一對一看」），同一個詞在第⑤關寫『』、
    # 第⑦關寫「」，看起來像兩樣東西
    for note in (bw.STEP5_ANALYST_NOTE, bw.CHART_SPLIT_NOTE, bw.CHART_X_ONLY_NOTE):
        assert '『' not in note and '』' not in note, note
    assert '一個「指標」' in bw.STEP5_ANALYST_NOTE and all('「一對一看」' in n for n in (bw.CHART_SPLIT_NOTE, bw.CHART_X_ONLY_NOTE))
    need = callback('_bw_need_stats')
    assert '請至少勾選一種統計量' in _text(need(1, [])) and _red(need(1, [])) and need(1, ['mean']) is no_update
    assert need(0, []) is no_update  # 重新掛上的按鈕（值 0）不是點擊


def test_step5_small_multiples_put_each_parameter_on_its_own_raw_scale_unless_asked_to_zoom(ws):
    """WHY（設計 §2.4「同一指標同一刻度」，出處試用回報 R-25 ①：每格 y 軸各自縮放時，批內很小的抖動看起來像大段差，使用端統一
    刻度後才看清楚；不同單位的參數不能放同一個刻度，R-25 ②）：同一個參數的平均、中位數、最大、最小都畫在這個參數原始讀值的
    範圍上（切換統計量時刻度不跳），標準差、全距從 0 畫到原始讀值的全距，筆數與變異係數從 0 起畫；要看細節時可以改成各自縮放
    （R-25 ①「可切換各自縮放」）。實作者擇定的讀法（待主代理確認）。既有測試沒有覆蓋（舊的每格一律自動縮放）。"""
    q1 = _q1(ws)
    tok = _cut(q1, _settings(q1), ['P01', 'P02'])[0]
    c = bw._CUT[tok]
    covered = np.zeros(len(c['X']), dtype=bool)
    for s, e in c['spans']:
        covered[s:e] = True
    raw = c['X'][covered, 0]
    lo, hi = float(np.nanmin(raw)), float(np.nanmax(raw))
    job = callback('_bw_convert')(1, tok, ['P01', 'P02'], ['mean', 'max', 'std', 'count'], 0)[0]
    _wait_job(job)

    def p01(stat, scale='same'):
        grid = callback('_bw_poll')(1, stat, job, scale)[2]
        return next(c.figure for c in _walk(grid) if hasattr(c, 'figure')).layout.yaxis

    mean, top = p01('mean'), p01('max')
    assert mean.range[0] <= lo < hi <= mean.range[1] and list(mean.range) == list(top.range)
    assert mean.range[1] - mean.range[0] <= 1.2 * (hi - lo)
    spread = p01('std')
    assert spread.range[0] == 0 and hi - lo <= spread.range[1] <= 1.2 * (hi - lo)
    assert p01('count').rangemode == 'tozero'
    assert p01('mean', 'own').range is None  # 各自縮放：交給圖自己縮放
    zoomed = callback('_bw_chart_scale')('own', 'mean', job)
    assert next(c.figure for c in _walk(zoomed) if hasattr(c, 'figure')).layout.yaxis.range is None
    page = {c.id: c for c in _walk(bw.layout()) if isinstance(getattr(c, 'id', None), str)}
    assert page['bw-chart-scale'].value == 'same'


def test_step5_charts_any_twelve_parameters_with_sampling_times_and_the_split_but_never_lab_values(wide_ws, monkeypatch):
    """WHY（九關更新 §3.2；檢視 A2、B6、B7、D7、E9、F4、C12）：60 個參數原本只畫得到前 12 個，其餘 48 個每批的統計量哪裡都看不到
    （使用者要「用選項的方式來提供顯示」）。要能選參數、一次最多 12 格；選超過時寫明只畫前 12 個、沒選時說要選，不能默默空白；
    「上一組／下一組 12 個」不用先刪 12 個再加 12 個。滑過只寫「第 137 批」對不到日期，看到異常回不了第②關——以化驗切批時寫當地
    取樣時間（記在轉換結果裡、不進存檔）。虛線標出右邊是留著驗證的批，才不會不自覺拿驗證期挑參數。這一關還沒確認合格基準：一畫
    化驗值就是先看答案，所以每一格只能有這個指標自己的一條線。不給參數（舊的呼叫方式）時畫的和以前相同；切批結果被擠掉、固定
    時長切批（簡易設定也用同一個函式）沒有分割點與取樣時間：照舊寫第幾批、不畫線、不報錯。新下拉跟著轉換結果一起被清（留著就是
    選舊的參數），不改「轉換計算」那個 callback 的輸出個數（既有測試照位置解包）。既有測試沒有覆蓋（舊的第⑤關沒有參數選項、
    滑過只有第幾批、沒有分割線）。"""
    q1 = wide_ws['q1']
    tok = _cut(q1, _settings(q1), list(WIDE))[0]
    job = callback('_bw_convert')(1, tok, list(WIDE), ['mean', 'std'], 0)[0]
    fill = callback('_bw_chart_params')
    opts, value = fill(job, tok, list(WIDE))
    src = bw.lab_source_for(q1)
    # 選項的字和第③關同一種（名稱（描述，單位））；預設＝前 12 個（＝原本的畫面）
    assert opts == [{'label': bw.bo.param_label(p, src.descriptions, src.units), 'value': p} for p in WIDE]
    assert value == list(WIDE[:12]) and fill(None, tok, list(WIDE)) == (no_update, no_update)
    lay = bw.layout()
    page = {c.id: c for c in _walk(lay) if isinstance(getattr(c, 'id', None), str)}
    drop = page['bw-chart-params']
    assert drop.multi is True and drop.labels == bw.CHART_DROPDOWN_LABELS
    assert not [v for v in drop.labels.values() if re.search('[A-Za-z]', v.replace('{num_selected}', ''))]  # 字是中文
    holder = next(c for c in _walk(lay) if getattr(c, 'children', None) is drop)
    assert holder.className == bw.NO_SELECT_ALL  # 藏起內建的「全選」：一按就選 60 個、只畫 12 個，會誤會
    assert page['bw-chart-prev'].children == '上一組 12 個' and page['bw-chart-next'].children == '下一組 12 個'
    _wait_job(job)
    poll = callback('_bw_poll')

    def figs(grid):
        return [c.figure for c in _walk(grid) if hasattr(c, 'figure')]
    later = [WIDE[12], WIDE[39]]
    grid = poll(1, 'mean', job, 'same', later)[2]
    assert [f.layout.title.text for f in figs(grid)] == [f'{WIDE[12]} 的平均（第二反應器溫度）', f'{WIDE[39]} 的平均']
    assert '共 120 個指標' in _text(grid) and '你選的 2 個參數' in _text(grid)
    zoomed = callback('_bw_chart_scale')('own', 'mean', job, later)  # 換刻度也照選的參數
    assert [f.layout.title.text for f in figs(zoomed)] == [f.layout.title.text for f in figs(grid)]
    old = poll(1, 'mean', job, 'same')[2]  # 不給參數：和以前相同，畫前 12 個
    assert [f.layout.title.text for f in figs(old)] == [f'{p} 的平均' for p in WIDE[:12]]
    over = poll(1, 'mean', job, 'same', list(WIDE[:13]))[2]
    assert len(figs(over)) == 12 and '你選了 13 個參數' in _text(over) and '只畫前 12 個' in _text(over)
    assert [f.layout.title.text for f in figs(over)] == [f'{p} 的平均' for p in WIDE[:12]]
    none = poll(1, 'mean', job, 'same', [])[2]
    assert not figs(none) and '請在上面選要看的參數' in _text(none)
    # 滑過寫當地取樣時間；虛線在建模側最後一批之後；每一格只有這個指標自己的一條線（沒有化驗值）
    g = bw.gold_candidates(tok)
    n_train = g['side'].count('train')
    assert 0 < n_train < len(g['ids']) == 12
    cells = {(c['param'], c['stat']): c['values'] for c in bw._JOBS[job]['cells']}
    # 期望值改變（修正回合 1，V3-M1）WHY：小圖只有 230 像素寬（1024 寬時 181），「2025-07-09 04:00 取樣的那一批（第 145 批）：43.05」
    # 一行約 310 像素，左右各被切掉一截，年份和數值都看不到（原本的「第 N 批：值」放得下）。拆成兩行，最長的樣本每一行也不超過約 22
    # 個半形字寬
    tmpl = bw.CHART_HOVER
    assert '<br>' in tmpl and '%{customdata}' in tmpl and '%{x}' in tmpl and '%{y:.4g}' in tmpl
    longest = (tmpl.replace('<extra></extra>', '').replace('%{customdata}', '2025-12-31 23:50').replace('%{x}', '999')
               .replace('%{y:.4g}', format(-0.0001234, '.4g')))
    assert all(sum(2 if ord(ch) > 0x2E7F else 1 for ch in line) <= 22 for line in longest.split('<br>')), longest
    for f, p in zip(figs(grid), later):
        assert len(f.data) == 1 and list(f.data[0].y) == cells[(p, 'mean')]
        assert list(f.data[0].customdata) == g['local'] and f.data[0].hovertemplate == bw.CHART_HOVER
        lines = [s for s in f.layout.shapes if s.type == 'line']
        assert len(lines) == 1 and lines[0].x0 == lines[0].x1 == n_train + 0.5 and lines[0].line.dash == 'dash', lines
    assert '虛線右邊是留著驗證的批' in _text(grid) and '一對一看' in _text(grid) and '不畫化驗值' in _text(grid)
    assert 'batch_local' not in bw._JOBS[job]['transform']  # 存檔（transform）不變
    # 上一組／下一組 12 個（照參數的順序換一組；到頭了不動；沒選時從第一組起）
    turn = callback('_bw_chart_page')
    _press(monkeypatch, 'bw-chart-next')
    assert turn(0, 1, list(WIDE[:12]), opts) == list(WIDE[12:24])
    assert turn(0, 1, list(WIDE[48:]), opts) is no_update and turn(0, 1, [], opts) == list(WIDE[:12])
    _press(monkeypatch, 'bw-chart-prev')
    assert turn(1, 0, list(WIDE[12:24]), opts) == list(WIDE[:12]) and turn(1, 0, list(WIDE[:12]), opts) is no_update
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-chart-next', triggered=[{'value': 0}]))
    assert turn(0, 0, list(WIDE[:12]), opts) is no_update  # 重新掛上的按鈕（值 0）不是點擊
    # 新下拉跟著轉換結果一起清；「轉換計算」那個 callback 的輸出個數不變
    from frontend.demo_app import app
    chain = next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == 'clear_stage'
                 and 'bw-job' in [o.component_id for o in c['output']])
    got = dict(zip((f'{o.component_id}.{o.component_property}' for o in chain['output']),
                   chain['callback'].__wrapped__(*([None] * len(chain['inputs'])))))
    assert got['bw-chart-params.options'] == [] and got['bw-chart-params.value'] is None, got
    assert 'bw-cut-token' in [i['id'] for i in chain['inputs']]
    assert len(_outputs('_bw_convert')) == 4 and not [o for o in _outputs('_bw_convert') if 'bw-chart-params' in o]
    # 切批結果被擠掉：照樣畫，只是不畫線、不報錯
    del bw._CUT[tok]
    gone = poll(1, 'mean', job, 'same', later)[2]
    assert len(figs(gone)) == 2 and not any(f.layout.shapes for f in figs(gone)) and '虛線' not in _text(gone)
    # 固定時長切批（簡易設定也用 convert_cells）：沒有取樣時間與分割點，照舊寫第幾批
    fixed = bw.do_cut('tep_fleet', 'A', None, None, 10)
    col = bw._CUT[fixed]['x_columns'][0]
    fjob = {**bw.convert_cells(fixed, [col], ['mean'], 0), 'done': True, 'error': None}
    assert 'batch_local' not in fjob
    fgrid = bw.run_charts(fjob, 'mean', 'same', [col])
    ffig = figs(fgrid)[0]
    assert ffig.data[0].hovertemplate == '第 %{x} 批：%{y:.4g}<extra></extra>' and ffig.data[0].customdata is None
    assert not ffig.layout.shapes and '虛線' not in _text(fgrid)
    # 修正回合 1（V2-S2 (d)）WHY：可用的批太少、留不出驗證批時，全部的批都是建模用的：還畫虛線、寫「虛線右邊是留著驗證的批」就是
    # 說謊。只框 4 批（第 1～4 天）
    few = {'modeling': [[_bo().to_utc_iso('2025-01-01 00:00', TZ), _bo().to_utc_iso('2025-01-05 04:00', TZ)]], 'excluded': []}
    ftok = _cut(q1, _settings(q1), [WIDE[0]], few)[0]
    assert bw.gold_candidates(ftok)['side'] == ['train'] * 4  # 前提：4 批、留不出驗證批
    fourth = bw.run_charts({**bw.convert_cells(ftok, [WIDE[0]], ['mean'], 0), 'done': True, 'error': None}, 'mean', 'same',
                           [WIDE[0]])
    assert len(figs(fourth)) == 1 and not figs(fourth)[0].layout.shapes
    assert bw.CHART_X_ONLY_NOTE in _text(fourth) and '虛線' not in _text(fourth)


def test_step6_split_is_fixed_before_gold_and_every_usable_batch_starts_as_gold(gold_ws):
    """WHY（設計 §2.5、W3a §4.8）：分割點要在確認合格基準之前就定好、只看取樣時間——先排除再分，就能把不好看的批推到驗證之外；
    第②關框選期間裡每一個可用批都先帶進來（畫面寫「依第②關框選的穩定期間帶入」，不再有「前 60% 預選」）；化驗值走勢圖要分得
    出建模用、驗證用（分割點畫一條直線）與合格／排除兩種顏色、時間是當地時間（原本第⑥關顯示 UTC，差 8 小時）；在第②關框掉
    驗證期一整天會少 2 批、分割點往前 1～2 批，說明要寫（AF2 留給 AF4）。既有測試沒有覆蓋（新畫面）。修正回合：建模用／驗證用
    照取樣時間判、和 time_split 同一個口徑（F8）；前面幾關改了而清空第⑥關時要說（F13）。"""
    lb = _lb()
    q1 = gold_ws('第⑥關')
    tok = _cut(q1, _settings(q1), ['P01', 'P02', 'P03'])[0]
    c = bw._CUT[tok]
    sp = lb.time_split(c)
    assert sp['split_time'] == pd.Timestamp(_local(SPLIT_DAY)).tz_localize(TZ).tz_convert('UTC').isoformat()
    options, value, why, split_note, filter_note, note, msg = callback('_bw_gold_reset')(tok, q1)
    assert value == [] and why == {} and note == '' and msg == ''
    assert [o['value'] for o in options] == c['batch_ids'] and len(options) == sp['n_candidates'] == 59
    assert _local(1) in options[0]['label'] and '建模用' in options[0]['label'] and '驗證用' in options[-1]['label']
    text = _text(split_note)
    assert '依第②關框選的穩定期間帶入' in text and _local(SPLIT_DAY) in text and '暫定' in text
    assert f"{sp['n_train_side']} 批" in text and f"{sp['n_valid_side']} 批" in text and '最後 2 成' in text
    # 修正回合 F5 X：建模用、驗證用各幾批不能寫反（只查兩個數字都有出現時，寫反也會過）
    assert re.search(r'(\d+) 批是「建模用」', text).group(1) == str(sp['n_train_side'])
    assert re.search(r'(\d+) 批是「驗證用」', text).group(1) == str(sp['n_valid_side'])
    assert '一整天' in text and '2 批' in text and '往前 1～2 批' in text
    assert '沒有規格上下限' in _text(filter_note) and '只用建模用的批' in _text(filter_note)
    fig, draft = callback('_bw_gold_view')(tok, [], {})
    gold = next(t for t in fig.data if t.name == '合格基準（Gold）')
    assert len(gold.x) == 59 and all(str(x)[11:16] == '04:00' for x in gold.x) and str(gold.x[0])[:10] == _local(1)[:10]
    assert not [t for t in fig.data if t.name == '排除' and len(t.x)]
    line = [s for s in fig.layout.shapes if s.type == 'line']
    assert len(line) == 1 and str(line[0].x0)[:16] == _local(SPLIT_DAY)
    words = ' '.join(a.text for a in fig.layout.annotations)
    assert '建模用' in words and '驗證用' in words and fig.layout.dragmode == 'select'
    assert '合格基準（Gold）59 批' in _text(draft) and '建模用 48 批' in _text(draft) and '驗證用 11 批' in _text(draft)
    fig2, draft2 = callback('_bw_gold_view')(tok, [_sid(10), _sid(55)], {_sid(10): 'manual', _sid(55): 'outlier'})
    out = next(t for t in fig2.data if t.name == '排除')
    assert len(out.x) == 2 and '化驗值明顯離群' in str(out.customdata) and '人工排除' in str(out.customdata)
    assert '排除 2 批（建模用 1、驗證用 1）' in _text(draft2)
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    dtok = bw.do_lab_cut(demo, bw.settings_defaults(demo), EMPTY, ['xmeas01'])
    assert '示範資料不分時區' in _text(callback('_bw_gold_reset')(dtok, demo)[3])
    assert callback('_bw_gold_reset')(None, q1)[1] == [] and '第④關' in _text(callback('_bw_gold_reset')(None, q1)[3])
    # 修正回合 F13：改了第①～④關的設定或重新切批，第⑥關的排除清單、原因與確認依據都清空——要寫一句，不能默默清掉；之後再切
    # 一次批時已經沒有東西可清，這句要留著（使用者通常切完批才回到這一關），直到在這一關做下一件事
    cleared = callback('_bw_gold_reset')(None, q1, [_sid(10)], None, '', '')[6]
    assert '已清除' in _text(cleared) and '請重新' in _text(cleared)
    assert '已清除' in _text(callback('_bw_gold_reset')(tok, q1, [], {'cut': tok}, '', '')[6])  # 只有確認也算
    assert '已清除' in _text(callback('_bw_gold_reset')(tok, q1, [], None, '化驗紀錄', '')[6])  # 只有確認依據也算
    assert callback('_bw_gold_reset')(tok, q1, [], None, '', cleared)[6] is no_update
    assert callback('_bw_gold_reset')(tok, q1, [], None, '', '已排除 2 批（框選）。')[6] == ''
    done = callback('_bw_gold_notice_done')  # 重新確認了就收起這句（不然確認後還寫著「請重新排除並確認」）
    assert done({'cut': tok}, cleared) == '' and done(None, cleared) is no_update and done({'cut': tok}, '已排除') is no_update
    # 修正回合 F8：建模用／驗證用照取樣時間判，和 time_split 同一個口徑。化驗值進 PI 的時間（y_available_at）之後可能比取樣晚：
    # 分割點前取樣、分割點後才進 PI 的批仍是建模用——照它判，兩邊就和 time_split 的清單對不上（建模批被當驗證批，或反過來
    # 讓驗證批的化驗值進界限）
    late = list(c['y_available_at'])
    k = sp['n_train_side'] - 1  # 最後一批建模用
    c['y_available_at'] = late[:k] + [(pd.Timestamp(sp['split_time']) + pd.Timedelta(hours=2)).isoformat()] + late[k + 1:]
    try:
        assert bw.gold_candidates(tok)['side'].count('train') == sp['n_train_side']
    finally:
        c['y_available_at'] = late


def test_step6_value_filter_uses_the_spec_or_outlier_limits_from_batches_before_the_split_and_only_proposes(gold_ws,
                                                                                                          monkeypatch):
    """WHY（設計 §2.5、§4.2 第 2.5 列「先定分割點」；審查 A S7）：驗證批的化驗值流進篩選界限，驗證就不公正——把驗證批的化驗值
    全部換成極端值、或整段水準平移（修正回合 F3），界限、建模用那邊被篩掉的批與資料檢查表建模用那幾列的離群旗標都不能變；
    有規格上下限時只留規格內的批（只有一邊的規格就只看那一邊），沒有規格時
    排除明顯離群的批（中位數 ± 5 倍 MAD，和資料檢查同一個界限，batch_avm/quality.py）；按了只是幫忙排除（加進排除清單、不刪掉
    原本排除的），人確認後才算——篩選不得自己寫入確認結果。既有測試沒有覆蓋（新功能）。
    期望值改變（F1，R-27 第 1 點；使用者 2026-11-13 同意）：驗證用的批不再依化驗值排除——第 55 天（驗證用、明顯離群、也在規格外）只標示；
    界限只用建模用的批、篩選只是提議，這兩件照舊。標示（flagged）也只用建模用的批的界限：驗證批壓低時加一批第 52 天 57.2，用全部的批算
    會把它標出（F1 審查 A 必修 4、B 必修 M1：原本的四份資料兩種界限標出的都一樣）。"""
    from health_index.batch_avm import quality
    import inspect
    q1 = gold_ws('沒有規格')
    tok = _cut(q1, _settings(q1), ['P01', 'P02', 'P03'])[0]
    value, why, msg, selected = _edit(monkeypatch, 'bw-gold-filter', tok, q1, excluded=[_sid(3)], why={_sid(3): 'manual'})
    assert set(value) == {_sid(3), _sid(10)} and why == {_sid(3): 'manual', _sid(10): 'outlier'}   # F1：第 55 天（驗證用）不排除
    assert '只用建模用的批' in _text(msg) and '確認合格基準' in _text(msg) and not _red(msg)
    assert 'bw-gold.data' not in _outputs('_bw_gold_edit')  # 篩選不會替人確認
    bounds = bw.value_filter(tok, None)['bounds']
    vals = [_gold_value(d) if d < SPLIT_DAY else 1e6 for d in range(GOLD_DAYS)]
    q2 = gold_ws('驗證批換成極端值', vals)
    tok2 = _cut(q2, _settings(q2), ['P01', 'P02', 'P03'])[0]
    assert bw._CUT[tok2]['batch_ids'] == bw._CUT[tok]['batch_ids']  # 批與分割點都一樣（分割點不看化驗值）
    extreme = bw.value_filter(tok2, None)
    assert extreme['bounds'] == bounds
    assert [s for s in extreme['excluded'] if s < _sid(SPLIT_DAY)] == [_sid(10)]
    assert bw.data_check(tok2, ['mean'])['bounds'] == bounds  # 資料檢查的化驗值離群也一樣：驗證批的化驗值不影響界限
    # 「沿用資料檢查的界限」：同一組化驗值時，和 batch_quality_view 的「化驗值界外」逐批相同
    c = bw._CUT[tok]
    flags = quality.batch_quality_view(c['X'], c['y'], c['spans'], c['x_columns'], stats=('mean',),
                                       trim_frac=0.0)['per_batch']
    med, thr = bw.y_outlier_bounds(c['y'])
    assert [abs(v - med) > thr for v in c['y']] == [b['y_out_of_bounds'] for b in flags]
    assert inspect.signature(quality.batch_quality_view).parameters['y_bound_k'].default == bw.Y_BOUND_K
    assert bw.y_outlier_bounds(c['y'][:4]) is None  # 少於 5 批算不出界限（比照資料檢查，不假評）
    # 修正回合 F3（程式審查必修）：中位數與 MAD 對少數極端值不敏感，上面「換成極端值」測不出資料檢查表的旗標有沒有用到驗證批。
    # 改成水準平移：驗證批整段壓到 48.5、第 30 天（建模用）設 57.3——全部批一起算時中位數變 49.5、第 30 天超出界限；只用建模用
    # 的批算時中位數 50、第 30 天在界限內。資料檢查表建模用那幾列的離群旗標、篩選建議的建模用批與界限都不能變
    shifted = {}
    flag_of = {}   # F1：驗證用的明顯離群批（只標示）另存，不放進 shifted（兩份資料的 flagged 本來就不同）
    for name, low in (('水準平移前', None), ('驗證批壓低', 48.5)):
        vals = [57.3 if d == 30 else _gold_value(d) for d in range(GOLD_DAYS)]
        vals = vals if low is None else [v if d < SPLIT_DAY else low for d, v in enumerate(vals)]
        if low is not None:  # F1：第 52 天（驗證用）57.2——只用建模用的批時不算離群、用全部的批時算
            vals = [57.2 if d == 52 else v for d, v in enumerate(vals)]
        qs = gold_ws(name, vals)
        toks = _cut(qs, _settings(qs), ['P01', 'P02', 'P03'])[0]
        sides = bw.gold_candidates(toks)['side']
        dq, vf = bw.data_check(toks, ['mean']), bw.value_filter(toks, None)
        shifted[name] = dict(flags={r['time']: r['y_outlier'] for r, side in zip(dq['rows'], sides) if side == 'train'},
                             proposed=[s for s in vf['excluded'] if s < _sid(SPLIT_DAY)], bounds=vf['bounds'],
                             dq_bounds=dq['bounds'])
        flag_of[name] = vf['flagged']
        if low is not None:  # 前提：連驗證批一起算的界限會把第 30 天判成離群（這份資料分得出兩種算法）
            med_all, thr_all = bw.y_outlier_bounds(bw._CUT[toks]['y'])
            assert abs(57.3 - med_all) > thr_all
            assert abs(57.2 - med_all) > thr_all   # F1：同一個界限也會把第 52 天標出
    assert shifted['水準平移前'] == shifted['驗證批壓低']
    assert flag_of['驗證批壓低'] == [] and flag_of['水準平移前'] == [_sid(55)]   # F1：標示的界限也只用建模用的批
    assert shifted['驗證批壓低']['flags'][_local(30)] == '✓' and shifted['驗證批壓低']['proposed'] == [_sid(10)]
    q3 = gold_ws('有規格', spec={'spec_low': 45.0, 'spec_high': 55.0})
    tok3 = _cut(q3, _settings(q3), ['P01', 'P02', 'P03'])[0]
    value3, why3, msg3, _s = _edit(monkeypatch, 'bw-gold-filter', tok3, q3)
    assert set(value3) == {_sid(10), _sid(30)} and set(why3.values()) == {'spec'}   # F1：第 55 天（驗證用、規格外）照樣拿來驗證
    assert '規格 45～55' in _text(msg3)
    assert '規格 45～55' in _text(callback('_bw_gold_reset')(tok3, q3)[4])
    q4 = gold_ws('只有上限', spec={'spec_high': 55.0})
    tok4 = _cut(q4, _settings(q4), ['P01', 'P02', 'P03'])[0]
    assert set(_edit(monkeypatch, 'bw-gold-filter', tok4, q4)[0]) == {_sid(10), _sid(30)}  # 沒有下限：20 不算規格外


def test_step6_box_selection_data_check_and_the_unstable_hint_only_exclude_what_the_analyst_asks(gold_ws, monkeypatch):
    """WHY（設計 §2.5）：化驗值走勢圖上可以框選要排除的批（也能加回）；資料檢查照舊（製程特徵、批長、化驗值離群與卡值），但化驗值
    離群的界限只用建模用的批算、製程特徵的基準也只用建模用的批；自動平穩檢查改成提示「以下 N 批曲線不平穩，要不要排除？」，
    按了才排除——檢查本身不得改排除清單；有缺值、自動判斷不了平穩的批不能被說成「不平穩」。成功的訊息不放紅字（AF3 留給 AF4），
    錯誤才紅。畫面不出現 DQI、golden、X*、量測這類字。既有測試沒有覆蓋（新畫面）。修正回合：化驗值卡值不跨過分割點（F1）；排除
    清單看得到原因、沒有英文、藏起等於「全部排除」的全選（F10）；被判不平穩的太多時改說自動判斷不適用（F12）。"""
    q1 = gold_ws('框選')
    tok = _cut(q1, _settings(q1), ['P01', 'P02', 'P03'])[0]
    value, why, msg, selected = _edit(monkeypatch, 'bw-gold-box-out', tok, q1, selected=_box(_sid(5), _sid(6)))
    assert value == [_sid(5), _sid(6)] and why == {_sid(5): 'box', _sid(6): 'box'} and selected is None
    assert '已排除 2 批' in _text(msg) and not _red(msg)
    back, why2, msg2, _s = _edit(monkeypatch, 'bw-gold-box-in', tok, q1, selected=_box(_sid(5)), excluded=value, why=why)
    assert back == [_sid(6)] and why2 == {_sid(6): 'box'} and '已加回 1 批' in _text(msg2)
    none, _w, msg3, _s = _edit(monkeypatch, 'bw-gold-box-out', tok, q1, selected=None, excluded=back, why=why2)
    assert none is no_update and _red(msg3) and '先在圖上框選' in _text(msg3)
    assert callback('_bw_gold_prune')([_sid(6)], {_sid(5): 'box', _sid(6): 'box'}) == {_sid(6): 'box'}
    # 修正回合 F10：排除清單的每一批要看得到排除原因（原本只有在圖上滑過才看得到）；從清單直接勾進來的批當下就記成「人工排除」
    labels = {o['value']: o['label'] for o in callback('_bw_gold_labels')(why, tok)}
    assert labels[_sid(5)].endswith('（框選）') and labels[_sid(6)].endswith('（框選）') and '（' not in labels[_sid(7)]
    assert callback('_bw_gold_prune')([_sid(6), _sid(7)], {_sid(6): 'box'}) == {_sid(6): 'box', _sid(7): 'manual'}
    # 下拉內建的英文字（「1 selected」「Search」「Select All」…）都換成中文；「全選」在這裡等於「全部排除」，太容易誤按：Dash 4
    # 沒有關掉它的參數，外層的樣式藏起那一排動作鈕（全部加回用右邊的 ×）
    lay = bw.layout()
    dd = next(c for c in _walk(lay) if getattr(c, 'id', None) == 'bw-gold-excluded')
    assert set(dd.labels) == {'select_all', 'deselect_all', 'selected_count', 'search', 'clear_search', 'clear_selection',
                              'no_options_found'}
    assert not [t for t in dd.labels.values() if re.search('[A-Za-z]', t.replace('{num_selected}', ''))]
    holder = next(c for c in _walk(lay) if getattr(c, 'children', None) is dd)
    from pathlib import Path
    css = (Path(bw.__file__).parent / 'assets' / 'workbench.css').read_text(encoding='utf-8')
    assert holder.className == bw.NO_SELECT_ALL and f'.{bw.NO_SELECT_ALL} .dash-dropdown-actions{{display:none}}' in css
    out, reviewed, hint, off = callback('_bw_dqi')(1, tok, ['mean', 'std'])
    assert reviewed['cut'] == tok and reviewed['unstable'] == [_sid(21)] and list(reviewed['unjudged']) == [_sid(26)]
    assert '以下 1 批曲線不平穩，要不要排除？' in _text(hint) and _local(21) in _text(hint) and off is False
    assert '1 批有缺值' in _text(hint) and _local(26) in _text(hint)
    assert {'bw-gold-excluded.value', 'bw-gold.data'}.isdisjoint(_outputs('_bw_dqi'))  # 檢查不會自己排除或確認
    words = _text(out)
    assert '只用建模用的批' in words and not any(w in words for w in ('DQI', 'golden', 'X*', '量測', 'Y 覆蓋'))
    table = _table(out)
    flagged = {r['time'] for r in table.data if r['y_outlier'] == '⚠'}
    assert flagged == {_local(10), _local(55)}
    assert {r['time']: r['side'] for r in table.data}[_local(SPLIT_DAY)] == '驗證用'
    # 資料檢查的化驗值離群和「依化驗值篩選」同一個界限（只用建模用的批）；製程特徵的基準也只給建模用的批
    seen = {}
    real_view = bw.batch_quality_view
    monkeypatch.setattr(bw, 'batch_quality_view', lambda *a, **k: seen.update(k) or real_view(*a, **k))
    dq = bw.data_check(tok, ['mean'])
    assert dq['bounds'] == bw.value_filter(tok, None)['bounds']
    assert list(seen['golden_batches']) == list(range(SPLIT_DAY - 1))  # 第 1～48 天＝前 48 個候選
    # 修正回合 F5 N：資料檢查要用第⑤關選的統計量、不修剪頭尾（W3a §10 風險 6：batch_quality_view 自己再算一次每批特徵，
    # 統計量或修剪不同時，製程特徵異常看的特徵就和模型用的不同）
    assert seen['stats'] == ('mean',) and seen['trim_frac'] == 0.0
    value4, why4, msg4, _s = _edit(monkeypatch, 'bw-apply-auto', tok, q1, reviewed=reviewed)
    assert value4 == [_sid(21)] and why4 == {_sid(21): 'unstable'} and not _red(msg4)
    stale = _edit(monkeypatch, 'bw-apply-auto', tok, q1, reviewed={**reviewed, 'cut': -1})
    assert stale[0] is no_update and _red(stale[2])
    steady = callback('_bw_dqi')(1, _cut(q1, _settings(q1), ['P02', 'P03'])[0], ['mean'])
    assert '沒有找到曲線不平穩的批' in _text(steady[2]) and steady[3] is True
    # 修正回合 F12：示範資料每批只有 20 筆製程資料，自動平穩檢查把大部分批判成不平穩（tep_tp 205 批裡 175 批）；照舊提示一鍵排除，
    # 按下去之後建模用的批不夠、確認被擋。判得出的批裡超過一半被判不平穩時，要寫自動判斷不適用、不給一鍵排除，表格也不寫
    # 「不平穩」（同一個方法判的「平穩」一樣不可靠）
    demo = bw.load_source('tep_tp', 'M0', 'Y')
    dout, drev, dhint, doff = callback('_bw_dqi')(1, bw.do_lab_cut(demo, bw.settings_defaults(demo), EMPTY, ['xmeas01']),
                                                  ['mean'])
    assert len(drev['unstable']) > len(drev['suggested']) and drev['auto_applicable'] is False  # 前提：一半以上被判不平穩
    assert '自動判斷不適用' in _text(dhint) and '要不要排除' not in _text(dhint) and doff is True
    assert {r['steady'] for r in _table(dout).data} == {'不適用'}
    assert reviewed['auto_applicable'] is True  # 上面那份（59 批裡 1 批不平穩）照舊提示
    # 修正回合 F1（程式審查必修）：化驗值卡值在分割點切開算——第 47、48 天（建模用）化驗值相同、第 49 天（第一個驗證批）也相同時，
    # 跨過分割點連成 3 批，會把建模用那兩批標成卡值；只改第 49 天的值，建模用的旗標就變了，等於驗證批的化驗值決定建模用哪些批
    # （設計 §2.5）。建模用、驗證用各自連續 3 批相同照樣標（第 2～4 天、第 52～54 天）
    from health_index.batch_avm import quality
    import inspect
    stuck = {}
    for name, v49 in (('卡值同', 50.0), ('卡值異', 48.5)):
        vals = [_gold_value(d) for d in range(GOLD_DAYS)]
        for d, v in {2: 49.0, 3: 49.0, 4: 49.0, 47: 50.0, 48: 50.0, 49: v49, 52: 51.0, 53: 51.0, 54: 51.0}.items():
            vals[d] = v
        qs = gold_ws(name, vals)
        rows_s = bw.data_check(_cut(qs, _settings(qs), ['P01', 'P02', 'P03'])[0], ['mean'])['rows']
        stuck[name] = {r['time'] for r in rows_s if r['y_stuck'] == '⚠'}
    assert stuck['卡值同'] == stuck['卡值異'] == {_local(d) for d in (2, 3, 4, 52, 53, 54)}
    assert inspect.signature(quality.batch_quality_view).parameters['y_stuck_run'].default == bw.Y_STUCK_RUN


def _confirm(monkeypatch, tok, excluded=(), why=None, note='化驗紀錄 2025-Q1 已核對', by='王小明', reviewed=None):
    reviewed = callback('_bw_dqi')(1, tok, ['mean'])[1] if reviewed is None else reviewed
    _press(monkeypatch, 'bw-confirm-quality')
    return callback('_bw_gold_confirm')(1, tok, list(excluded), dict(why or {}), note, by, reviewed)


def test_step6_confirmation_needs_basis_and_confirmer_and_reports_both_sides_and_every_manual_exclusion(gold_ws,
                                                                                                        monkeypatch):
    """WHY（設計 §2.5、W3a §4.8）：自動檢查不代替品質放行，確認依據與確認人都要填（缺一個就擋、紅字）；確認後要看得到 Gold N 批
    怎麼分成建模用、驗證用（各自的時間、當地時間）；驗證期排除的批會讓驗證成績變好，一定要寫「驗證期人工排除 N 批（框選 a 批、
    Gold b 批）」，a、b 就是 time_split 的兩份清單（框掉的那天不能寫 0）；和驗證批共用製程資料的建模批要標「未用於建模」；驗證批
    全部來自建模資料沒出現過的段時要加註那句；批數太少要提醒。指紋要和 Gold 確認一起留著（AF6 比對看過成績後改過幾次設定）。
    確認後再改排除、依據或重做資料檢查，確認就失效（不能拿舊的確認去建模）；確認人欄之後再變（例如頁首閒置清空、帶著清空）
    不讓確認失效（修正回合 F4，主代理擇定）。既有測試沒有覆蓋（新功能）。"""
    lb = _lb()
    utc = _bo().to_utc_iso
    q1 = gold_ws('確認', at={48: '03:50'})
    boxes = {'modeling': [], 'excluded': [[utc(_local(53, '12:00'), TZ), utc(_local(54, '00:00'), TZ)]]}
    tok = _cut(q1, _settings(q1), ['P01', 'P02', 'P03'], boxes)[0]
    c = bw._CUT[tok]
    gold_out = [_sid(10), _sid(57), _sid(58)]  # 建模用 1 批、驗證用 2 批（框選 1、Gold 2：兩個數不同，寫反了才抓得到）
    why = {_sid(10): 'outlier', _sid(57): 'box', _sid(58): 'manual'}
    store, msg = _confirm(monkeypatch, tok, gold_out, why, note='')
    assert store is no_update and _red(msg) and '確認依據' in _text(msg)
    store, msg = _confirm(monkeypatch, tok, gold_out, why, by=' ')
    assert store is no_update and _red(msg) and '確認人' in _text(msg)
    _press(monkeypatch, 'bw-confirm-quality')
    store, msg = callback('_bw_gold_confirm')(1, tok, gold_out, why, '依據', '王小明', None)
    assert store is no_update and '檢查資料' in _text(msg)
    # 修正回合 F5 D：要的是這次切批的資料檢查——別次切批的檢查結果（例如重新切批之前按的）不算
    store, msg = _confirm(monkeypatch, tok, gold_out, why, reviewed={**callback('_bw_dqi')(1, tok, ['mean'])[1], 'cut': -1})
    assert store is no_update and _red(msg) and '檢查資料' in _text(msg)
    store, msg = _confirm(monkeypatch, tok, gold_out, why)
    want = lb.time_split(c, gold=set(c['batch_ids']) - set(gold_out))
    assert store['cut'] == tok and store['fingerprint'] == want['fingerprint'] == lb.time_split(c)['fingerprint']
    assert store['split'] == want and store['by'] == '王小明' and store['basis'] == '化驗紀錄 2025-Q1 已核對'
    assert store['excluded'] == why and set(store['gold']) == set(c['batch_ids']) - set(gold_out)
    assert want['valid_side_box_excluded_ids'] == [_sid(54)] and want['valid_side_excluded_ids'] == [_sid(57), _sid(58)]
    assert want['train_dropped_shared_ids'] == [_sid(47)]
    text = _text(callback('_bw_gold_result')(store, tok))
    n_gold = len(store['gold'])
    assert f"Gold {n_gold} 批 → 建模用 {len(want['train_ids'])} 批" in text and f"驗證用 {len(want['valid_ids'])} 批" in text
    assert f"{_local(1)} ～ {_local(46)}" in text and f"{_local(48, '03:50')} ～ {_local(59)}" in text
    assert '驗證期人工排除 3 批（框選 1 批、Gold 2 批）' in text and _local(54) in text and _local(57) in text
    assert '與驗證批共用製程資料，未用於建模' in text and _local(47) in text
    assert '確認人 王小明' in text and '化驗紀錄 2025-Q1 已核對' in text
    assert '這一段的操作條件在建模資料裡沒出現過' not in text  # 沒有框建模區間：整份資料一段，驗證批的段建模資料裡有
    # 修正回合 F5 H：「與驗證批共用製程資料，未用於建模」要照確認時（帶 Gold）的分割算——Gold 排除了和第 47 天共用製程列的那一個
    # 驗證批（第 48 天 03:50）時，第 47 天照常建模，畫面不能還說它沒用於建模
    store_h = _confirm(monkeypatch, tok, [_sid(48, '03:50')], {_sid(48, '03:50'): 'manual'})[0]
    assert store_h['split']['train_dropped_shared_ids'] == [] and _sid(47) in store_h['split']['train_ids']
    assert '與驗證批共用製程資料' not in _text(callback('_bw_gold_result')(store_h, tok))
    # 驗證批全部來自建模資料沒有的段（第②關框兩段，接在分割點上）→ 加註
    two = {'modeling': [[utc('2025-01-01 00:00', TZ), utc(_local(SPLIT_DAY, '00:00'), TZ)],
                        [utc(_local(SPLIT_DAY, '00:00'), TZ), utc('2025-03-03 00:00', TZ)]], 'excluded': []}
    q2 = gold_ws('兩段')
    tok2 = _cut(q2, _settings(q2), ['P01', 'P02', 'P03'], two)[0]
    store2 = _confirm(monkeypatch, tok2)[0]
    assert store2['split']['valid_only_intervals'] == [1]
    text2 = _text(callback('_bw_gold_result')(store2, tok2))
    assert '這一段的操作條件在建模資料裡沒出現過' in text2 and '建模區間 2' in text2
    assert '驗證期人工排除 0 批（框選 0 批、Gold 0 批）' in text2  # 沒排除也要寫出來
    ended = _text(callback('_bw_gold_result')(_confirm(monkeypatch, tok2, note='化驗紀錄已核對。')[0], tok2))
    assert '確認依據：化驗紀錄已核對。' in ended and '。。' not in ended  # 依據自己以句號結尾時不重複（畫面走查發現）
    assert not any(w in text2 for w in ('至少 20 批', '驗證批太少', '至少 50 批'))
    # 只有一部分驗證批來自建模資料沒有的段：列出各段有沒有，但不加註「全部沒出現」那一句
    part = {'modeling': [[utc('2025-01-01 00:00', TZ), utc(_local(52, '00:00'), TZ)],
                         [utc(_local(52, '00:00'), TZ), utc('2025-03-03 00:00', TZ)]], 'excluded': []}
    tok4 = _cut(q2, _settings(q2), ['P01', 'P02', 'P03'], part)[0]
    text4 = _text(callback('_bw_gold_result')(_confirm(monkeypatch, tok4)[0], tok4))
    assert '建模區間 1（建模資料裡有）、建模區間 2（建模資料裡沒有）' in text4
    assert '這一段的操作條件在建模資料裡沒出現過' not in text4
    few = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-01-22 00:00', TZ)]], 'excluded': []}  # 第 1～20 天：20 批
    tok3 = _cut(q2, _settings(q2), ['P01', 'P02', 'P03'], few)[0]
    text3 = _text(callback('_bw_gold_result')(_confirm(monkeypatch, tok3)[0], tok3))
    assert '至少 20 批' in text3 and '驗證批太少' in text3 and '至少 50 批' in text3
    assert '還沒確認合格基準' in _text(callback('_bw_gold_result')(None, tok))
    # 守門：確認過才放行（確認的是別次切批就不算，由 test_batch_review_ui.py::test_navigation_uses_current_candidates_not_old_
    # confirmation 守；修正回合 F9 拿掉這裡重複的一條）；確認後再改排除、依據或重做資料檢查，確認一律清掉
    _press(monkeypatch, 'bw-next')
    nav = callback('_bw_nav')
    args = [q1, 'L1', ['P01'], tok, None, None, None, [], [], '', None, [], 'L1', 'A', 'P-1', None]
    # 呼叫方式改變（AF6，W3b §6 第 7 條）：_bw_nav 少第 3 個位置參數（「返回基準選取」鈕拿掉）；期望不變
    assert nav(1, 0, 6, *args, None)[0] == 6 and '確認合格基準' in nav(1, 0, 6, *args, None)[1]
    assert nav(1, 0, 6, *args, store) == (7, '')
    for field in ('bw-gold-excluded', 'bw-review-note', 'bw-reviewed'):
        assert _cleared_by(field).get('bw-gold', 'not cleared') is None, field
    assert _cleared_by('bw-gold').get('bw-model', 'not cleared') is None
    # 期望值改變（修正回合 F4，主代理擇定）：確認人欄照頁首的目前使用者帶入，閒置 30 分鐘時頁首清空、這一欄跟著清空；它若還在
    # 失效鏈裡，已確認的合格基準與建好的模型會被一起清掉，畫面也不說原因。確認結果本身已記下確認人（確認當下仍必填，見上），
    # 所以之後再改這一欄不讓確認失效：從頁首的目前使用者出發，沿著 callback 走得到確認人欄、走不到確認結果與模型
    from frontend import workbench as wb
    reach = _reachable(tuple(wb.CURRENT_USER))
    assert ('bw-confirm-by', 'value') in reach and not {('bw-gold', 'data'), ('bw-model', 'data')} & reach
    assert store['by'] == '王小明'  # 確認人記在確認結果裡（模型的設定也從這裡抄，見第⑦關的測試）


def test_step7_model_is_built_only_from_confirmed_gold_batches_before_the_split(gold_ws, monkeypatch):
    """WHY（設計 §2.5、§2.7：存下來的模型只用建模批建，Rule 7 擇一）：用全部 Gold（含驗證批）建模，之後驗證就是拿考過的題目
    再考一次；和驗證批共用製程資料的建模批也不能進來；勾了筆數就真的是模型特徵（§0.2）。沒有在第⑥關確認、或確認的是別次切批、
    或確認被改過時要白話擋下，不能默默用全部的批建模。簡易設定（固定時長切批）照舊呼叫，不受影響（既有 test_batch_onboarding）。
    既有測試沒有覆蓋（舊的 fit_from_job 用第④關勾的全部批）。修正回合：建模批由伺服器重算、不信瀏覽器送回的分割（F2）；確認依據
    或確認人被清空的確認結果不收（F5 C）；確認前的批數先扣掉和驗證批共用製程資料的批（F14）。"""
    q1 = gold_ws('建模', at={SPLIT_DAY: '03:50'})  # 第一批驗證批提早 10 分鐘取樣：時窗和最後一批建模批共用 1 列
    params = ['P01', 'P02', 'P03']
    tok = _cut(q1, _settings(q1), params)[0]
    c = bw._CUT[tok]
    store = _confirm(monkeypatch, tok, [_sid(10)], {_sid(10): 'outlier'})[0]
    assert store['split']['train_dropped_shared_ids'] == [_sid(SPLIT_DAY - 1)]
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, params, ['mean', 'count'], 0), 'done': True, 'error': None}
    with pytest.raises(ValueError, match='第⑥關'):
        bw.fit_from_job(job, tok, list(range(len(c['spans']))), stable_batches=[0, 1], qualified_batches=[0, 1],
                        review_note='沒經過第⑥關')
    with pytest.raises(ValueError, match='第⑥關'):
        bw.fit_from_job(job, tok, [], gold={**store, 'cut': -1})
    with pytest.raises(ValueError, match='第⑥關'):
        bw.fit_from_job(job, tok, [], gold={**store, 'fingerprint': '0' * 64})
    for blank in ({'basis': ''}, {'by': ' '}):  # 修正回合 F5 C：建模時也要再查確認依據與確認人（瀏覽器送回的確認結果可能被改過）
        with pytest.raises(ValueError, match='第⑥關'):
            bw.fit_from_job(job, tok, [], gold={**store, **blank})
    model = bw.fit_from_job(job, tok, [], gold=store)
    m, cols, gx, gy = bw._MODELS[model]
    train = store['split']['train_ids']
    rows = [c['batch_ids'].index(s) for s in train]
    assert m.n_golden_ == len(train) == len(gy) and np.array_equal(gy, c['y'][rows])
    assert _sid(SPLIT_DAY - 1) not in train and _sid(10) not in train and not set(store['split']['valid_ids']) & set(train)
    assert gx.shape == (len(train), len(cols)) and {'P01__count', 'P02__count', 'P03__count'} <= set(cols)
    # 修正回合 F2（程式審查必修）：伺服器從確認結果的 Gold 自己重算分割、不信瀏覽器送回來的 split——把驗證批塞進 train_ids 偽造
    # 一份，建模用的批數與化驗值都不能變（否則改了瀏覽器裡存的確認結果，就能拿驗證批建模）
    sp = store['split']
    forged = {**store, 'split': {**sp, 'train_ids': sp['train_ids'] + sp['valid_ids']}}
    m_forged, _cols_f, _gx_f, gy_forged = bw._MODELS[bw.fit_from_job(job, tok, [], gold=forged)]
    assert m_forged.n_golden_ == len(train) and np.array_equal(gy_forged, gy)
    # 修正回合 F14：確認前的批數就要算進「和驗證批共用製程資料」會拿掉的批，確認後建模用的批數才不會默默變少
    draft = bw.gold_draft_text(tok, [_sid(10)])
    assert f"實際建模用 {len(train)} 批" in draft and '共用製程資料' in draft
    meta = bw._MODEL_META[model]
    assert meta['gold']['by'] == '王小明' and meta['gold']['fingerprint'] == store['fingerprint']
    assert meta['review_note'] == store['basis'] and bw.is_lab_model(model)
    # AF6（W3b §6 第 5 條；交接 AF4）：以化驗切批的模型可信範圍改用依時間分塊（設計 §2.7）；selection 與 review 會寫進存檔，
    # 不能互相矛盾——建模用的批＝選了的批＝review 的 eligible，穩定與合格＝全部 Gold；驗證用的 Gold 只剩「沒選」一個原因
    assert m.cv_fold_mode_ == 'time_block'
    gold_idx = sorted(c['batch_ids'].index(s) for s in store['gold'])
    assert meta['selection']['selected'] == rows == meta['review']['eligible']
    assert set(meta['selection']['stable']) == set(gold_idx) == set(meta['selection']['qualified'])
    per = {r['batch']: r for r in meta['review']['per_batch']}
    for s in store['split']['valid_ids']:
        assert per[c['batch_ids'].index(s)]['reasons'] == ['not_selected'], s
    # 這裡只看完成訊息的批數是真的建模用批數（修正回合 F7：原本寫「golden N 批」）。期望值改變（AF5a，設計 §2.6；主代理擇定第⑦關
    # 的「建立模型」先留著、用第⑦關最後評分的那一組）：以化驗切批時，按「建立模型」之前要先按「計算關係表與成績」，建模用評分
    # 過的那一組指標；意圖不變——建模用的批是第⑥關確認的、分割點以前的那幾批
    stok = _select(monkeypatch, job, tok, store)[0]
    # AF5a 修正回合 F8：第⑦關自己也不能用和驗證批共用製程資料的那一批（只看模型的批數，抓不到「只有第⑦關的關係表與成績多用了它」）
    inp = bw.select_inputs(job, tok, store)
    assert _sid(SPLIT_DAY - 1) not in inp['ids'] and inp['ids'] == train
    assert bw._SELECT[stok]['relation']['n'] == len(train) == bw._SELECT[stok]['scores']['n_batches']
    fitted, message = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, bw._SELECT[stok]['kept'])
    assert fitted in bw._MODELS and bw._MODELS[fitted][0].n_golden_ == len(train)
    assert f"建模用 {len(train)} 批" in _text(message)
    failed, why = callback('_bw_fit')(1, job, tok, [], [], [], '', None, stok, bw._SELECT[stok]['kept'])
    assert failed is None and '第⑥關' in _text(why)


# ================================================================ AF5a：第⑦關挑特徵（最小版）
# 設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版 §2.6（最小版：關係表、成績表、專家調整；「計算」）、§4.2 第 2.5 列
# （先定分割點、5 塊交界）與「依時間驗證＋基準＋交錯並列」列；交接 README §2.2a「AF4 留給後面的批」的 AF5a 項（第⑦關其他的字）。
# 主代理擇定的範圍：第⑦關的「建立模型」先留著、用第⑦關最後評分的那一組；評分放背景執行緒加輪詢；驗證批的化驗值不得流進第⑦關。
# 第⑦關的新 callback、新函式在未改的程式上不存在，各條紅在「沒有這個 callback／函式」。


def test_step7_model_reads_the_batch_list_once_per_model(gold_ws, monkeypatch):
    """AF6 修正回合 F16（AF5b 留給 AF6：「建立模型」同步、整頁鎖住，508 批 × 420 個指標要 9～12 秒）WHY：fit_from_job 記 baseline
    時，每一批都重算一次整份 batch_review_rows（O(n²)）；兩年規模 564 批時光這一行就約 10.9 秒，fit_batch_model 本身只要 0.07～
    0.09 秒（P2-B1 施工圖撰寫者量的）。改成算一次、再取建模用的那幾列，記下來的內容逐值相同。不寫計時的斷言（會不穩），改數
    呼叫次數。簡易設定那一支（固定時長）用的是同一行，一起變快、內容不變。"""
    q = gold_ws('只算一次')
    params, stats = ['P01', 'P02', 'P03'], ['mean', 'std']
    tok = _cut(q, _settings(q), params)[0]
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, params, stats, 0), 'done': True, 'error': None}
    store = _confirm(monkeypatch, tok)[0]
    real = bw.batch_review_rows
    calls: list = []
    monkeypatch.setattr(bw, 'batch_review_rows', lambda *a: calls.append(a) or real(*a))
    model = bw.fit_from_job(job, tok, [], gold=store)
    rows = bw._MODEL_META[model]['gold']['train_rows']
    assert len(rows) > 1 and len(calls) == 1, (len(rows), len(calls))
    trim = bw._JOBS[job]['transform']['trim_pct']
    assert bw._MODEL_META[model]['baseline'] == [real(tok, trim)[i] for i in rows]   # 和改之前的算法逐值相同


def _wait_select(stok):
    import time
    for _ in range(1200):
        if bw._SELECT[stok]['done']:
            return bw._SELECT[stok]
        time.sleep(0.05)
    raise AssertionError('第⑦關的背景計算沒有完成')


def _select(monkeypatch, job, tok, gold, *, chosen=None, base=None):
    """按「計算關係表與成績」（給了 base 就是「重新評分」、勾 chosen）、等背景算完、輪詢一次：回 (bw-select, 輪詢的前 6 個輸出：
    狀態、停止輪詢、關係表、成績、勾選框的選項、勾選)。兩個 callback 的前幾個輸出照位置取（AF5a 修正回合 F5 在後面加了輸出）。"""
    rescore = base is not None
    _press(monkeypatch, 'bw-sel-rescore' if rescore else 'bw-sel-run')
    stok, off, msg = callback('_bw_sel_start')(int(not rescore), int(rescore), job, tok, gold, chosen, base)[:3]
    assert stok not in (None, no_update) and off is False, _text(msg)
    st = _wait_select(stok)
    assert st['error'] is None, st['error']
    return stok, callback('_bw_sel_poll')(1, stok)[:6]


def _ready(monkeypatch, q, *, params=('P01', 'P02', 'P03'), stats=('mean', 'std'), boxes=EMPTY):
    """切批、轉換（同步算好）、資料檢查並確認合格基準（不排除）：回 (切批, 轉換, 確認結果)。"""
    tok = _cut(q, _settings(q), list(params), boxes)[0]
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, list(params), list(stats), 0), 'done': True, 'error': None}
    return tok, job, _confirm(monkeypatch, tok)[0]


def _pair(stok, job, tok, gold, *, param=None, stat=None, mode=None):
    """第⑦關「一對一看」（九關更新 §3.1）：照畫面的順序叫三個 callback——算完關係表時填參數的選項與預設（輸入是只在算完新關係表時
    才換的小訊號，這裡給一份統計量選項）、換參數時填統計量、畫圖。param／stat／mode 給了就當成使用者改選。回 dict：options、param、
    stats、stat、mode、mode_style、view。"""
    signal = bw.stat_options(bw._SELECT[stok]) if stok in bw._SELECT else []
    opts, pval, mval, mstyle = callback('_bw_pair_options')(signal, stok, tok)
    param = pval if param is None else param
    sopts, sval = callback('_bw_pair_stats')(param, stok)
    stat = sval if stat is None else stat
    mode = mval if mode is None else mode
    view = callback('_bw_pair_view')(param, stat, mode, stok, job, tok, gold)
    return dict(options=opts, param=param, stats=sopts, stat=stat, mode=mode, mode_style=mstyle, view=view)


def _graphs(view):
    """畫面裡每一張圖的 figure（依出現順序）。"""
    from dash import dcc
    return [c.figure for c in _walk(view) if isinstance(c, dcc.Graph)]


def _pair_outputs(stok, job, tok, gold, train):
    """「一對一看」每一個指標、兩種看法（扣掉各段平均後、原值）的畫面：{(參數, 統計量, 看法): (字, 時間圖 JSON, 散佈圖 JSON,
    數字表)}。順便查每一張都只畫建模用的批：點數與表的列數＝建模用的批數、時間圖最右邊不晚於最後一個建模用的批、兩張圖的座標都
    沒有寫死範圍（用全部化驗值定範圍，就是讓驗證批漏進圖裡）。"""
    last = max(bw.gold_candidates(tok)['local_of'][s] for s in train)
    out = {}
    for o in _pair(stok, job, tok, gold)['options']:
        for so in callback('_bw_pair_stats')(o['value'], stok)[0]:
            for mode in ('demeaned', 'raw'):
                key = (o['value'], so['value'], mode)
                pv = callback('_bw_pair_view')(o['value'], so['value'], mode, stok, job, tok, gold)
                time_fig, scatter = _graphs(pv)
                assert len(_marks(scatter)) == len(_marks(time_fig, 'y')) == len(_marks(time_fig, 'y2')) == len(train), key
                assert len(_table(pv).data) == len(train) and f'只畫建模用的 {len(train)} 批' in _text(pv), key
                assert max(x for _n, x, _y in _marks(time_fig)) <= last, key
                for fig, axes in ((time_fig, ('xaxis', 'yaxis', 'yaxis2')), (scatter, ('xaxis', 'yaxis'))):
                    assert [getattr(fig.layout, a).range for a in axes] == [None] * len(axes), key
                out[key] = (_text(pv), time_fig.to_json(), scatter.to_json(), _table(pv).data)
    return out


def _marks(fig, axis=None):
    """圖上每一個點（mode 含 markers 的 trace；None 不算）：[(trace 名稱, x, y)]；axis 給了只取那一格（'y' 上格、'y2' 下格）。"""
    out = []
    for tr in fig.data:
        if 'markers' not in (tr.mode or '') or (axis is not None and (tr.yaxis or 'y') != axis):
            continue
        out += [(tr.name, x, y) for x, y in zip(tr.x, tr.y) if x is not None and y is not None]
    return out


def _spearman(points):
    from scipy.stats import spearmanr
    return float(spearmanr([x for _n, x, _y in points], [y for _n, _x, y in points])[0])


def _outside_details(node):
    """畫面上直接看得到的字（摺起來的「工程細節」不算）。"""
    from dash import html
    if isinstance(node, html.Details):
        return ''
    if isinstance(node, str):
        return node
    if isinstance(node, Component):
        kids = getattr(node, 'children', None)
        return kids if isinstance(kids, str) else _outside_details(kids)
    if isinstance(node, (list, tuple)):
        return ' '.join(_outside_details(c) for c in node)
    return ''


VALID_FROM = '2025-02-18 04:00'  # 第一個驗證批（第 49 天的例行化驗）的時窗起點：從這一列起的製程資料只屬於驗證批


def _p03_flat(grid):
    """P03 整段固定不變（30）。"""
    grid['P03'] = 30.0


def _validation_process_changed(grid):
    """P03 只在分割點以前固定不變（驗證期照常變動）；驗證期 P01 加 1000、P02 乘 −50。"""
    r = fx.row_of(VALID_FROM)
    grid.loc[grid.index[:r], 'P03'] = 30.0
    grid.loc[grid.index[r:], 'P01'] = grid.loc[grid.index[r:], 'P01'] + 1000.0
    grid.loc[grid.index[r:], 'P02'] = grid.loc[grid.index[r:], 'P02'] * -50.0


def test_step7_uses_only_modeling_batches_and_validation_lab_values_change_nothing(gold_ws, monkeypatch):
    """WHY（設計 §2.6：前處理、關係表、評分都只用建模用的批；§4.2 第 2.5 列「先定分割點」——把驗證批的 Y 換成極端值，關係表不變；
    主代理擇定的範圍：驗證批的化驗值不得流進關係表、評分、前處理的任何一步）：分析師在第⑦關看著成績挑參數；驗證批（分割點以後）
    的化驗值只要有一點流進來，之後的驗證就是拿考過的題目再考一次，成績會偏高。所以兩份資料只差在驗證批的化驗值（換成 ±1e6）時，
    第⑦關的每一個輸出——前處理、關係表的每個數與穩定、完全無關時的 M 與 m、成績表、可勾的指標、畫面上的字——以及建出來的模型
    都要一模一樣；用到的批正好是第⑥關確認的建模用的批（伺服器自己重算，不信瀏覽器）。既有測試沒有覆蓋（新功能）。
    AF5a 修正回合 F4：驗證批的**製程資料**也一樣不能進來——原本只換化驗值，前處理改成看全部可用的批（含驗證批）時照樣綠。所以
    第二份資料另把驗證期的 P01 加 1000、P02 乘 −50，P03 只在分割點以前固定不變（驗證期照常變動；第一份整段不變）：前處理只看
    建模用的批，兩份都要把 P03 的平均、標準差當成幾乎不變去掉，其他輸出也都要相同。"""
    # AF5b（設計 §2.6；主代理擇定的範圍：驗證批的化驗值與製程資料不得流進第⑦關的任何計算，包括 PCA、逐步迴歸、推薦）：系統另算的
    # 三組（全部、PCA 代表參數、逐步迴歸，含每一輪重挑的巢狀成績與穩定度）、推薦與理由、「採用哪一組」的選項與預設、從推薦的那一組
    # 建出來的模型，也要一模一樣
    seen = {}
    for name, changed in (('第⑦關', False), ('驗證批換掉', True)):
        vals = [_gold_value(d) for d in range(GOLD_DAYS)]
        if changed:
            vals = [v if d < SPLIT_DAY else (1e6 if d % 2 else -1e6) for d, v in enumerate(vals)]
        q = gold_ws(name, vals, edit=_validation_process_changed if changed else _p03_flat)
        tok, job, store = _ready(monkeypatch, q)
        stok, (prog, off, rel, sc, opts, value) = _select(monkeypatch, job, tok, store)
        st = bw._SELECT[stok]
        assert st['pre']['dropped'] == {'P03__mean': 'constant', 'P03__std': 'constant'}, name
        model = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, value)[0]
        m, cols, gx, gy = bw._MODELS[model]
        c = bw._CUT[tok]
        train = store['split']['train_ids']
        assert st['relation']['n'] == len(train) == st['scores']['n_batches'] == len(gy)
        assert gy.tolist() == [float(c['y'][c['batch_ids'].index(s)]) for s in train]
        assert max(abs(v) for v in gy) < 1e3  # 沒有驗證批
        polled = _named('_bw_sel_poll', callback('_bw_sel_poll')(2, stok))
        group = polled['bw-sel-group.value']
        assert group in {o['value'] for o in polled['bw-sel-group.options']}
        adopted = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, value, group)[0]
        am, acols, agx, _agy = bw._MODELS[adopted]
        assert acols == [col for col in cols if col in set(st['groups'][group]['features'])], (group, acols)
        # 九關更新 §3.1（使用者 2026-11-10：一對一的圖放第⑦關、驗證批不畫）：「一對一看」的兩張圖、圖旁的字與每批一列的數字表也要
        # 一模一樣。圖一畫到驗證批（或用驗證批決定座標、數字），第⑧關就不是沒看過的考題：點數與表的列數＝建模用的批數，時間圖最右邊
        # 不晚於最後一個建模用的批；下拉只列關係表裡有的指標（P03 兩個指標在建模用的批裡幾乎不變，不列）。既有測試沒有覆蓋（新功能）
        # 修正回合 1（V1-M1）：兩種看法都畫（只有一段時兩種相同）；座標範圍一律不寫死（_pair_outputs）
        pairs = _pair_outputs(stok, job, tok, store, train)
        assert {f'{p}__{s}' for p, s, _m in pairs} == set(st['kept']) and 'P03' not in {p for p, _s, _m in pairs}
        # F2（施工圖 specs/F2.md §6 第 6 條）：候選清單的五組也只能用建模用的批（報告：不得偷看驗證批）；系統的兩組（成分迴歸、
        # 係數縮小）已自動在下面 groups 的比對裡
        _press(monkeypatch, 'bw-sel-import')
        ctok = callback('_bw_sel_import')(1, job, tok, store, 'P01\nP02', stok)[0]
        cst = _wait_select(ctok)
        assert cst['error'] is None and cst['candidates']['names'] == ['P01', 'P02'], (name, cst['error'])
        cand = dict(groups={g: s for g, s in cst['groups'].items() if g.startswith('cand_')},
                    candidates=cst['candidates'], recommend=cst['recommend'], text=_text(bw.scores_view(cst)))
        seen[name] = dict(pre=st['pre'], relation=st['relation'], scores=st['scores'], text=(_text(rel), _text(sc)),
                          pair=pairs, cand=cand,
                          opts=opts, value=value, cols=cols, gx=gx.tolist(), gy=gy.tolist(),
                          pred=np.asarray(m.ss_.predict(gx), dtype=float).tolist(), train=train,
                          groups=st['groups'], recommend=st['recommend'], group=group,
                          group_opts=polled['bw-sel-group.options'], from_opts=polled['bw-sel-from.options'],
                          adopted=(acols, np.asarray(am.ss_.predict(agx), dtype=float).tolist()))
    assert seen['第⑦關'] == seen['驗證批換掉']
    # 修正回合 1（V1-M1）WHY：框兩段以上時「一對一看」走另一條路——扣各段平均的值、依段上色、「原值」切換、多的那一句；上面只有
    # 一段，這條路完全沒被「只改驗證批」比對到：只在兩段以上時用全部化驗值（含驗證批）定散佈圖的縱軸，上面照樣綠。現場一整年有中斷、
    # 換料，框兩段以上是常態。用兩段的框、兩份只差驗證側化驗值與製程資料的資料版本，每個指標、兩種看法的字、兩張圖與數字表都要相同
    utc = _bo().to_utc_iso
    two = {'modeling': [[utc('2025-01-01 00:00', TZ), utc(_local(SEG2_DAY - 1), TZ)],
                        [utc(_local(SEG2_DAY - 1), TZ), utc('2025-03-03 00:00', TZ)]], 'excluded': []}
    framed = {}
    for name, changed in (('兩段', False), ('兩段驗證批換掉', True)):
        vals = [(60.0 if d >= SEG2_DAY else 50.0) - _wiggle(d) for d in range(GOLD_DAYS)]
        if changed:
            vals = [v if d < SPLIT_DAY else (1e6 if d % 2 else -1e6) for d, v in enumerate(vals)]

        def edit(grid, changed=changed):
            _two_runs_p01(grid)
            (_validation_process_changed if changed else _p03_flat)(grid)
        q = gold_ws(name, vals, edit=edit)
        tok, job, store = _ready(monkeypatch, q, boxes=two)
        stok = _select(monkeypatch, job, tok, store)[0]
        rel = bw._SELECT[stok]['relation']
        assert rel['within'] and rel['available'] and rel['n_segments'] == 2, name  # 前提：走兩段的那條路
        assert _pair(stok, job, tok, store)['mode_style'] != {'display': 'none'}
        framed[name] = _pair_outputs(stok, job, tok, store, store['split']['train_ids'])
    assert framed['兩段'] == framed['兩段驗證批換掉']
    assert {m for _p, _s, m in framed['兩段']} == {'demeaned', 'raw'}


def test_step7_analyst_unchecks_indicators_rescores_and_the_model_uses_exactly_the_scored_set(gold_ws, monkeypatch):
    """WHY（設計 §2.6 第 3 點「專家調整」、「依時間 5 塊」與 §2.5「5 塊交界同理」、「依月份分組用資料版本的時區」；主代理擇定：
    第⑦關的「建立模型」用最後評分的那一組）：分析師從「全部」出發，取消勾選不要的指標、按「重新評分」，用同一套方法算——關係表
    跟著建模用的批走、不隨勾選變，重新評分也不能把勾選蓋回全部；模型要用看過成績的那一組：勾選改了還沒重新評分、沒評分、或第⑥關
    的確認換了，照舊建模就是拿沒看過成績的指標或別批資料建模，要白話擋下；全部取消、或送來清單外的指標也要擋。依時間 5 塊的交界
    要拿掉和考題塊共用製程資料的批（第 31 天提早 10 分鐘取樣，時窗和第 30 天共用 1 列，兩批剛好在第 3、4 塊的交界）；依月份分組
    用這份資料的時區（建模用的批是當地 1 月 2 日～2 月 18 日，2 個月）。既有測試沒有覆蓋（新功能）。
    AF5a 修正回合（畫面走查）：F13 指標很多時（60 個參數 × 7 種統計量＝420 個）一個一個點不完，要能全選、全不選、依統計量整批勾或
    取消；F14 建好模型之後又改勾選時要說「勾選和目前的模型不同」（模型不會跟著換）；F11 重新評分把模型清掉之後，建模區要寫「成績
    改了，請再按「建立模型」」，不能叫人再按「計算關係表與成績」。"""
    q = gold_ws('專家調整', at={31: '03:50'})
    tok, job, store = _ready(monkeypatch, q)
    stok, (prog, off, rel, sc, opts, value) = _select(monkeypatch, job, tok, store)
    st = bw._SELECT[stok]
    kept = st['kept']
    assert value == kept == st['scores']['features'] and [o['value'] for o in opts] == kept  # 預設全部勾
    assert 'P01 的平均（主進料流量）' in [o['label'].strip() for o in opts] and not any('__' in o['label'] for o in opts)
    assert st['scores']['time']['purged'] == 2 and st['scores']['month']['n_months'] == 2
    assert st['relation']['n_segments'] == 1  # 第②關沒有框建模區間：整份資料一段
    inp = bw.select_inputs(job, tok, store)  # 當地 2 月 1 日 03:50＝UTC 1 月 31 日 19:50：月份照當地算
    assert inp['months'][inp['ids'].index(_sid(31, '03:50'))] == '2025-02' and inp['ids'] == store['split']['train_ids']
    polled = _named('_bw_sel_poll', callback('_bw_sel_poll')(2, stok))  # 統計量的下拉寫中文、只列這次有的統計量
    assert polled['bw-sel-stat.options'] == [{'label': '平均', 'value': 'mean'}, {'label': '標準差', 'value': 'std'}]
    assert polled['bw-sel-stat.value'] == 'mean'
    # 九關更新 §3.1「一對一看」的兩個下拉（使用者 2026-11-10：用選項切換）：參數照它在關係表排最前面的那一列排、統計量照它們在關係表
    # 的先後；只列關係表裡有的；算完後預設＝關係表第一列（圖直接出來）、只有一段時不顯示「扣掉各段平均後／原值」的切換。下拉另排一套
    # 時，分析師對不起來表和圖（這張圖是拿來檢查表裡排前面的是不是真的）。期望從畫面上的表倒推，不用實作的排序函式。既有測試沒有
    # 覆蓋（新功能）
    zh = {v: k for k, v in bw.STAT_ZH.items()}
    table_order = [(r['name'].split(' 的')[0], zh[r['name'].split(' 的')[1]]) for r in _table(rel).data]
    first = _pair(stok, job, tok, store)
    want_params = list(dict.fromkeys(p for p, _s in table_order))
    assert [o['value'] for o in first['options']] == want_params and (first['param'], first['stat']) == table_order[0]
    assert first['options'][want_params.index('P01')]['label'].startswith('P01（主進料流量')
    for p in want_params:
        sopts, sval = callback('_bw_pair_stats')(p, stok)
        assert [o['value'] for o in sopts] == [s for q, s in table_order if q == p] and sval == sopts[0]['value'], p
        assert [o['label'] for o in sopts] == [bw.STAT_ZH[o['value']] for o in sopts]
    assert first['mode_style'] == {'display': 'none'} and len(_graphs(first['view'])) == 2
    bulk = callback('_bw_sel_bulk')
    means = [c for c in kept if c.endswith('__mean')]
    for button, stat, before, want in (('bw-sel-none', None, kept, []), ('bw-sel-all', None, [], kept),
                                       ('bw-sel-add', 'mean', [], means), ('bw-sel-add', 'std', means, kept),
                                       ('bw-sel-drop', 'std', kept, means)):
        _press(monkeypatch, button)
        clicks = [int(button == b) for b in ('bw-sel-all', 'bw-sel-none', 'bw-sel-add', 'bw-sel-drop')]
        assert bulk(*clicks, stat, before, opts) == want, (button, stat)
    _press(monkeypatch, 'bw-sel-drop')
    assert bulk(0, 0, 0, 1, None, kept, opts) is no_update  # 沒選統計量：不動
    chosen = bulk(0, 0, 0, 1, 'std', kept, opts)  # 只留平均
    assert chosen == means
    # 九關更新 §3.1（D9）：勾選清單上方寫目前勾了幾個指標、幾個參數（120～480 個框裡看不出勾了多少）。還沒算關係表時不寫
    count = callback('_bw_sel_count')
    assert count(chosen, opts) == '目前勾了 3 個指標（3 個參數）' and count(kept, opts) == f'目前勾了 {len(kept)} 個指標（3 個參數）'
    assert count([], []) == ''
    stok2, (prog2, off2, rel2, sc2, opts2, value2) = _select(monkeypatch, job, tok, store, chosen=chosen, base=stok)
    st2 = bw._SELECT[stok2]
    assert st2['scores']['features'] == chosen and st2['relation'] == st['relation'] and st2['kept'] == kept
    assert opts2 is no_update and value2 is no_update  # 重新評分不會把勾選改回全部
    # 九關更新 §3.1：重新評分也不重設「一對一看」選好的指標（同勾選框）——分析師正對著某個指標看，重新評分只換專家那一組的成績、
    # 關係表不變；換成同一張圖。重新評分時 bw-select 換了，填選項的 callback 會被叫到，要什麼都不動
    picked = want_params[-1]
    mine = _pair(stok, job, tok, store, param=picked)
    assert all(v is no_update for v in callback('_bw_pair_options')(bw.stat_options(st2), stok2, tok))
    kept_view = callback('_bw_pair_view')(picked, mine['stat'], mine['mode'], stok2, job, tok, store)
    assert _text(kept_view) == _text(mine['view'])
    assert [f.to_json() for f in _graphs(kept_view)] == [f.to_json() for f in _graphs(mine['view'])]
    assert '3 個指標' in _text(sc2) and _text(rel2) == _text(rel)
    fit = callback('_bw_fit')
    model, msg = fit(1, job, tok, [], [], [], '', store, stok2, list(reversed(chosen)))  # 勾選的先後不算改變
    m, cols, gx, gy = bw._MODELS[model]
    assert cols == chosen and list(m.columns_) == chosen and m.n_golden_ == len(store['split']['train_ids'])
    fsel = bw._MODEL_META[model]['feature_select']
    assert fsel['selected'] == chosen and fsel['removed'] == [c for c in kept if c not in chosen]
    # 評過的每一組成績都要記下（設計 §2.6「資料與存檔」：評過的組、成績都進配方，AF6 寫；AF5a 修正回合 F8）：先全部、再只留平均
    assert [e['features'] for e in fsel['evaluated']] == [kept, chosen] and fsel['scores'] == st2['scores']
    dirty = callback('_bw_sel_dirty')  # 建好模型之後又改勾選（F14）
    assert dirty(list(reversed(chosen)), model) == '' and dirty(kept, model) == bw.SELECT_MODEL_DIFF
    assert dirty(kept, None) == ''  # 還沒建模時不提示（按「建立模型」時另有 SELECT_DIRTY）
    for sel, chk, why in ((stok2, kept, '重新評分'), (None, chosen, '計算關係表與成績'),
                          (stok2, chosen + ['P09__mean'], '重新評分')):
        failed, text = fit(1, job, tok, [], [], [], '', store, sel, chk)
        assert failed is None and why in _text(text), (sel, chk)
    _press(monkeypatch, 'bw-sel-rescore')  # 重新評分：模型由 bw-select 的失效鏈清掉，建模區寫「成績改了」，失效鏈不能把它蓋回去（F11）
    again = _named('_bw_sel_start', callback('_bw_sel_start')(0, 1, job, tok, store, chosen, stok2))
    assert '成績改了' in again['bw-fit-out.children'] and '計算關係表與成績' not in again['bw-fit-out.children']
    assert 'bw-fit-out' not in _cleared_by('bw-select') and _cleared_by('bw-select').get('bw-model', 'not cleared') is None
    hint = callback('_bw_panels')(7, None, None, again['bw-select.data'])[-1]  # 頁尾「下一步」旁的提示也一樣
    assert '建立模型' in hint and '計算關係表與成績' not in hint
    assert '計算關係表與成績' in callback('_bw_panels')(7, None, None, None)[-1]  # 還沒算過時才叫人按
    _wait_select(again['bw-select.data'])
    store2 = _confirm(monkeypatch, tok, [_sid(5)], {_sid(5): 'manual'})[0]  # 第⑥關重新確認（多排除一批）
    failed, text = fit(1, job, tok, [], [], [], '', store2, stok2, chosen)
    assert failed is None and '計算關係表與成績' in _text(text)
    # 九關更新 §3.1：「一對一看」用的批也跟著第⑥關的確認走：確認換了、舊的關係表不適用時不畫，寫既有的白話（不丟例外）；快取被擠掉
    # 時也一樣寫既有的白話。畫了，圖上的批就和關係表算的批不一樣
    pair_view = callback('_bw_pair_view')
    ghost = next(bw._token)  # 從沒放進快取的編號（等於被擠掉）
    gone_cut = next(bw._token)
    orphan = next(bw._token)  # 轉換結果還在、它的切批結果被擠掉了
    bw._JOBS[orphan] = {**bw._JOBS[job], 'cut_tok': gone_cut}
    again_job = next(bw._token)  # 第⑤關重新轉換過（批數一樣、編號不同）：也不是這次關係表用的那一份
    bw._JOBS[again_job] = dict(bw._JOBS[job])
    for args, want in (((stok2, job, tok, store2), bw.SELECT_STALE), ((stok2, again_job, tok, store), bw.SELECT_STALE),
                       ((ghost, job, tok, store), bw.SELECT_MISSING),
                       ((stok2, ghost, tok, store), bw.JOB_MISSING), ((stok2, orphan, gone_cut, store), bw.CUT_MISSING),
                       ((stok2, job, tok, {**store, 'cut': ghost}), bw.GOLD_STALE), ((None, job, tok, store), bw.PAIR_PROMPT)):
        out = pair_view(picked, mine['stat'], 'demeaned', *args)
        assert want in _text(out) and not _graphs(out) and 'Error' not in _text(out), (want, _text(out))
    assert bw.PAIR_PROMPT in _text(pair_view(None, None, 'demeaned', stok2, job, tok, store))
    _press(monkeypatch, 'bw-sel-rescore')  # 用舊的關係表重新評分也不行：建模用的批換了，關係表要重算
    none, still, why = callback('_bw_sel_start')(0, 1, job, tok, store2, chosen, stok2)[:3]
    assert none is no_update and _red(why) and '計算關係表與成績' in _text(why)
    for chk, base in (([], stok2), (['P09__mean'], stok2), (chosen, None)):  # 沒勾、勾了清單外的、還沒算過關係表
        _press(monkeypatch, 'bw-sel-rescore')
        none, still, why = callback('_bw_sel_start')(0, 1, job, tok, store, chk, base)[:3]
        assert none is no_update and still is no_update and _red(why), chk
    # 第⑥關的確認一換（或清掉），第⑦關的關係表、成績與勾選都要清掉，模型也一起清掉（不能拿舊的成績建模）
    cleared = _cleared_by('bw-gold')
    assert cleared.get('bw-select', 'not cleared') is None and cleared.get('bw-model', 'not cleared') is None
    assert cleared.get('bw-sel-features') == [] and _cleared_by('bw-select').get('bw-model', 'not cleared') is None
    # 算到一半確認被改：輪詢跟著停，停用的兩顆鈕要由這裡恢復（F5）；整批勾選的統計量下拉也清掉（F13）
    assert cleared.get('bw-sel-run') is False and cleared.get('bw-sel-rescore') is False and cleared.get('bw-sel-stat') is None
    # 九關更新 §3.1：確認一改，「一對一看」的兩個下拉、切換與輸出區也清掉（留著就是畫舊的批）；反過來，這幾個元件只能被清，換一下
    # 下拉不能清掉模型、關係表、勾選或確認（不能當任何失效鏈的輸入）；填選項另開小 callback，不往輪詢那個多輸出的 callback 加
    from frontend.demo_app import app
    chain = next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == 'clear_stage'
                 and [i['id'] for i in c['inputs']] == ['bw-gold'])
    got = dict(zip((f'{o.component_id}.{o.component_property}' for o in chain['output']), chain['callback'].__wrapped__(None)))
    assert got['bw-pair-param.options'] == [] and got['bw-pair-param.value'] is None, got
    assert got['bw-pair-stat.options'] == [] and got['bw-pair-stat.value'] is None, got
    assert got['bw-pair-out.children'] == bw.PAIR_PROMPT and got['bw-pair-mode.style'] == {'display': 'none'}, got
    for start in (('bw-pair-param', 'value'), ('bw-pair-stat', 'value'), ('bw-pair-mode', 'value')):
        assert not {('bw-model', 'data'), ('bw-select', 'data'), ('bw-gold', 'data'),
                    ('bw-sel-features', 'value')} & _reachable(start), start
    assert not [i['id'] for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == 'clear_stage'
                for i in c['inputs'] if str(i['id']).startswith('bw-pair-')]
    assert not [o for o in _outputs('_bw_sel_poll') if o.startswith('bw-pair-')]
    # 九關更新 §3.1（E7）：看了散佈圖回第⑥關把「不合趨勢」的批排除，完全無關的參數也會被排成有關——關係表第一行後面寫出建模用的批裡
    # 有幾批是在第⑥關人工排除的（框選、手動；依化驗值篩選的與驗證用的不算），沒有時不寫
    store3 = _confirm(monkeypatch, tok, [_sid(5), _sid(10), _sid(54)],
                      {_sid(5): 'manual', _sid(10): 'outlier', _sid(54): 'box'})[0]
    rel3 = _select(monkeypatch, job, tok, store3)[1][2]
    assert '另有 1 批建模用的批在第⑥關被人工排除（框選、手動）。' in _text(rel3)
    assert '人工排除' not in _text(rel)


def _p03_copies_p01(grid):
    """P03 是 P01 換單位（2 × P01 ＋ 3）：P03 的平均、標準差和 P01 的相關都是 1，前處理要標「疑似重複」。"""
    grid['P03'] = 2.0 * grid['P01'] + 3.0


def test_step7_shows_four_groups_recommends_one_and_the_model_uses_the_adopted_group(gold_ws, monkeypatch):
    """WHY（設計 §2.6：AF5b 起成績表四組並列——全部、PCA 代表參數、逐步迴歸、專家；推薦規則 K4；「從任一組出發」調整；疑似重複
    標示、自動挑選只留欄序在前的；資料與存檔：評過的組、成績、推薦與理由、最後採用哪一組、專家改了哪些參數；交接 README §2.2a AF5b：
    重新評分後保留上一組成績）：分析師要能看到系統各組和自己那一組用同一套依時間的考法考出來的成績、推薦哪一組與為什麼，選一組
    建模；建出來的模型要正好是採用的那一組（不是勾選框裡剛好剩下的），模型的設定要記下採用哪一組、推薦什麼、專家從哪一組改了什麼
    （AF6 寫進配方）。疑似重複的指標要看得出來、自動的組不用它，但專家可以加回。既有測試沒有覆蓋（新功能）。
    實作者擇定（待主代理確認）：按「計算關係表與成績」後「採用哪一組建模」預設推薦的那一組；按「重新評分」後預設剛評的專家組（AF5b 修正
    回合 F6：專家組不列入推薦、又有推薦的組時，預設推薦的那一組）；勾選框預設「全部」那一組（AF5a：從全部出發）。"""
    q = gold_ws('四組', edit=_p03_copies_p01)
    tok, job, store = _ready(monkeypatch, q)
    stok, (prog, off, rel, sc, opts, value) = _select(monkeypatch, job, tok, store)
    st = bw._SELECT[stok]
    dup = st['pre']['duplicates']
    assert set(dup) == {'P03__mean', 'P03__std'} and dup['P03__mean']['of'] == 'P01__mean', dup
    groups = st['groups']
    # 期望值改變（F2，施工圖 specs/F2.md §6 第 1 條；試點回報 R-30 第 1 點）：第⑦關多兩組（成分迴歸、係數縮小）
    assert set(groups) == {'all', 'pca', 'stepwise', 'pls', 'ridge', 'expert'} and groups['expert'] is None
    assert groups['all']['features'] == [c for c in st['kept'] if c not in dup] == value  # 勾選框預設「全部」那一組
    assert 'P03__mean' in [o['value'] for o in opts]                                     # 專家可以加回
    label = next(o['label'] for o in opts if o['value'] == 'P03__mean')
    # 期望值改變（AF5b 修正回合 F17）：勾選框與關係表不寫「疑似重複」（會讓人以為是點位接重複了），改寫「和…幾乎一樣」「幾乎一模一樣的
    # 指標」；意圖不變——看得出是和哪一個幾乎一樣
    assert '和P01 的平均' in label and '幾乎一樣' in label and '疑似重複' not in label, label
    assert '幾乎一模一樣的指標' in _text(rel) and 'P01 的平均' in _text(rel) and '疑似重複' not in _text(rel)
    # AF5b 修正回合 1b 第 1 點：那一句說自動的組「每一對只用「和」後面那個」，順序要真的是這樣——P03 是 P01 的複本（自動的組拿掉它，
    # 見下面「全部」的指標），那一對寫成「P03 的平均和P01 的平均…」
    assert 'P03 的平均和P01 的平均（主進料流量）' in _text(rel)
    # F2：成分迴歸、係數縮小用的也是「全部」那一組的指標（拿掉幾乎一樣的），不是前處理留下的每一個（既有斷言沒有覆蓋（F2 驗證者 1 的
    # 變異 X29 存活））
    for g in ('pca', 'stepwise', 'pls', 'ridge'):
        assert not set(groups[g]['features']) & set(dup), g
    assert groups['pls']['features'] == groups['ridge']['features'] == groups['all']['features']
    rec = st['recommend']
    assert rec['reason'] and set(rec['checks']) <= {'all', 'pca', 'stepwise', 'pls', 'ridge'}  # F2：多兩組
    text = _text(sc)
    assert '全部' in text and 'PCA 代表參數' in text and '逐步迴歸' in text and rec['reason'][:12] in text
    polled = _named('_bw_sel_poll', callback('_bw_sel_poll')(2, stok))
    choices = [o['value'] for o in polled['bw-sel-group.options']]
    assert choices[0] == 'all' and 'pca' in choices and 'expert' not in choices         # 專家還沒評分：不能選
    assert polled['bw-sel-group.value'] == (rec['group'] or 'all')
    # AF5b 修正回合 1b 第 3 點：按「計算關係表與成績」後建模區那一句（FIT_AFTER_TABLE）要和實際的預設（default_group）一致：有推薦時是
    # 推薦的那一組，沒有推薦時是「全部」。算完時「全部」一定有指標（前處理後第一個指標一定是代表），預設不會是空的
    assert '（預設推薦的那一組；沒有推薦時是「全部」）' in bw.FIT_AFTER_TABLE
    assert bw.default_group({**st, 'recommend': {**rec, 'group': None, 'kind': 'none'}}) == 'all'
    # AF5b 修正回合 2 第 4 點：「採用哪一組建模」正上方那段固定說明也要一致（原本只寫「預設推薦的那一組」）
    assert '按「計算關係表與成績」後預設推薦的那一組（沒有推薦時是「全部」），按「重新評分」後' in _text(bw.layout())
    assert [o['value'] for o in polled['bw-sel-from.options']] == [g for g in ('all', 'pca', 'stepwise')
                                                                   if groups[g]['features']]
    # 從 PCA 那一組出發：勾選框換成 PCA 挑的指標，記下出發點；再加一個疑似重複的指標，重新評分
    _press(monkeypatch, 'bw-sel-from-btn')
    filled = _named('_bw_sel_from', callback('_bw_sel_from')(1, 'pca', stok))
    assert filled['bw-sel-features.value'] == groups['pca']['features'] and filled['bw-sel-start.data'] == 'pca'
    chosen = groups['pca']['features'] + ['P03__mean']
    _press(monkeypatch, 'bw-sel-rescore')
    s1 = callback('_bw_sel_start')(0, 1, job, tok, store, chosen, stok, 'pca')[0]
    st1 = _wait_select(s1)
    assert st1['groups']['expert']['features'] == [c for c in st['kept'] if c in set(chosen)]
    for g in ('all', 'pca', 'stepwise'):
        assert st1['groups'][g] == groups[g], g                                         # 系統的三組沿用、不重算
    assert st1['relation'] == st['relation'] and st1.get('prev_expert') is None
    assert 'expert' in st1['recommend']['checks'] or not st1['groups']['expert']['available']
    after = _named('_bw_sel_poll', callback('_bw_sel_poll')(3, s1))
    assert after['bw-sel-group.value'] == 'expert' and 'expert' in [o['value'] for o in after['bw-sel-group.options']]
    assert after['bw-sel-features.value'] is no_update                                   # 重新評分不動勾選
    # 再評一次（拿掉 PCA 挑的第一個、留著加回的 P03）：上一次的專家組成績保留，一起列出
    first_pca = groups['pca']['features'][0]
    second = [c for c in chosen if c != first_pca]
    _press(monkeypatch, 'bw-sel-rescore')
    s2 = callback('_bw_sel_start')(0, 1, job, tok, store, second, s1, 'pca')[0]
    st2 = _wait_select(s2)
    assert st2['prev_expert'] == st1['groups']['expert'] and '專家（上一次）' in _text(bw.scores_view(st2))
    # 採用 PCA 那一組建模：模型用的正好是 PCA 挑的指標（勾選框是專家那一組，不影響）；設定記下採用哪一組、推薦、各組成績、專家改了什麼
    fit = callback('_bw_fit')
    model, msg = fit(1, job, tok, [], [], [], '', store, s2, second, 'pca')
    assert model in bw._MODELS, _text(msg)
    m, cols, _gx, _gy = bw._MODELS[model]
    assert cols == [c for c in st['kept'] if c in set(groups['pca']['features'])]
    fsel = bw._MODEL_META[model]['feature_select']
    assert fsel['adopted'] == 'pca' and fsel['selected'] == cols and fsel['recommend'] == st2['recommend']
    assert set(fsel['groups']) == {'all', 'pca', 'stepwise', 'pls', 'ridge', 'expert'}  # F2：多兩組
    assert fsel['groups']['expert'] == st2['groups']['expert']
    assert fsel['expert_changes'] == {'start': 'pca', 'added': ['P03__mean'], 'removed': [first_pca]}
    dirty = callback('_bw_sel_dirty')
    assert dirty(['P01__mean'], model) == ''  # 模型不是用勾選框那一組建的：改勾選不提示
    # AF5b 修正回合 F8（畫面走查 v2 建議 1；batch_protocol §6：會讓人看錯）：建好模型後改選「採用哪一組建模」，模型不會跟著換——要說；
    # 選回原組時提示消失。期望值改變（AF5b 修正回合 2 第 5 點，畫面複驗）：這條原本和勾選那條寫在同一處（勾選清單下面，離「採用哪一組
    # 建模」約 240 像素，看選項時不一定注意到），改放在選項正下方自己的元件 bw-sel-group-dirty；勾選那條留在原處
    seventh = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bwp7').children.children
    at = next(i for i, c in enumerate(seventh) if any(getattr(k, 'id', None) == 'bw-sel-group' for k in _walk(c)))
    assert getattr(seventh[at + 1], 'id', None) == 'bw-sel-group-dirty'  # 緊接在選項下面
    from frontend.demo_app import app  # 只有一個輸出的 callback，callback_map 的鍵就是「元件.屬性」
    hint = app.callback_map['bw-sel-group-dirty.children']
    assert hint['callback'].__name__ == '_bw_sel_group_dirty'
    assert app.callback_map['bw-sel-dirty.children']['callback'].__name__ == '_bw_sel_dirty'  # 勾選那條照舊在勾選清單下面
    assert {'bw-sel-group', 'bw-model'} <= {i['id'] for i in hint['inputs']}  # 改選組、模型換了時都重算
    group_hint = callback('_bw_sel_group_dirty')
    moved = '目前的模型是用「PCA 代表參數（不看化驗值）」建的；改選組以後，要再按一次「建立模型」才會換。'
    assert group_hint('all', model) == moved and group_hint('pca', model) == '' and group_hint('all', None) == ''
    # 採用專家組：勾選要和評分的那一組相同；評分以後又改了勾選 → 白話擋下（同 AF5a）
    model2, _msg = fit(1, job, tok, [], [], [], '', store, s2, second, 'expert')
    assert bw._MODELS[model2][1] == st2['groups']['expert']['features']
    assert bw._MODEL_META[model2]['feature_select']['adopted'] == 'expert'
    extra = next(c for c in st['kept'] if c not in second)
    # 勾選框那條提示照舊（F8）。期望值改變（AF5b 修正回合 2 第 5 點）：原本兩條串在同一個元件；現在各在自己的元件，各自出現、各自
    # 消失，不互相蓋掉
    assert dirty(second + [extra], model2) == bw.SELECT_MODEL_DIFF and dirty(second, model2) == ''
    assert group_hint('pca', model2) == bw.SELECT_GROUP_DIFF.format(name='專家（你調的）') and group_hint('expert', model2) == ''
    failed, why = fit(1, job, tok, [], [], [], '', store, s2, second + [extra], 'expert')
    assert failed is None and '重新評分' in _text(why)
    # 沒有挑出任何指標的組不能採用：白話擋下
    empty = {**st2, 'groups': {**st2['groups'], 'stepwise': {**st2['groups']['stepwise'], 'features': [],
                                                             'available': False, 'reason': '沒有挑出任何指標。'}}}
    etok = next(bw._token)
    bw._SELECT[etok] = empty
    failed, why = fit(1, job, tok, [], [], [], '', store, etok, second, 'stepwise')
    assert failed is None and '沒有' in _text(why) and 'KeyError' not in _text(why)
    # 實作者擇定（待主代理確認；畫面走查找到的）：專家組從逐步迴歸挑的指標出發時，逐步迴歸挑的時候看過全部建模用批的化驗值，
    # 固定那一組考出來的成績會偏樂觀（走查：逐步迴歸每一輪重挑 R² −0.37，同一組指標固定考 0.51，還被推薦）——照樣列出、照樣能
    # 手動採用，但不列入推薦，畫面寫為什麼
    _press(monkeypatch, 'bw-sel-rescore')
    pressed3 = _named('_bw_sel_start', callback('_bw_sel_start')(0, 1, job, tok, store, second, s2, 'stepwise'))
    s3 = pressed3['bw-select.data']
    st3 = _wait_select(s3)
    assert st3['expert_start'] == 'stepwise' and st3['groups']['expert']['available']  # 前提
    assert st3['recommend']['skipped'] == ['expert'] and st3['recommend']['group'] != 'expert'
    view3 = _text(bw.scores_view(st3))
    assert bw.EXPERT_SKIPPED in view3 and '（不列入推薦）' in view3
    assert 'expert' in [o['value'] for o in bw.group_options(st3)]  # 照樣能手動採用
    # AF5b 修正回合 F11（畫面走查 v2 建議 4）：用同樣的勾選再評一次（這裡只換了出發點），「上一次」照留原來那組，不被一模一樣的這一次
    # 擠掉
    assert st3['groups']['expert']['features'] == st2['groups']['expert']['features']  # 前提：勾選相同
    assert st3['prev_expert'] == st2['prev_expert'] == st1['groups']['expert']
    # AF5b 修正回合 F6（畫面走查 v2 必修 1；主代理擇定，Rule 7）：系統說「不列入推薦」的這一組，「採用哪一組建模」不能預設勾它——排除
    # 規則就是用來擋「挑的時候看過全部化驗值、成績偏樂觀」的組，預設勾它等於把擋下來的又送回去。有推薦的組時預設推薦的那一組，那一句
    # 照舊寫「仍可以在…選它」
    rec3 = st3['recommend']['group']
    # F2（§6 第 1 條）：前提的意思是「有推薦的組、不是專家組」；多兩組，(d) 時推薦可能是成分迴歸
    assert rec3 in ('all', 'pca', 'stepwise', 'pls', 'ridge'), st3['recommend']  # 前提：這份資料有推薦的組
    assert bw.default_group(st3) == rec3
    assert _named('_bw_sel_poll', callback('_bw_sel_poll')(4, s3))['bw-sel-group.value'] == rec3
    assert '「採用哪一組建模」預設選的是它' not in view3
    # 跟著改的兩句（說明要照實）：建模區的下一步與「建立模型」上面的說明，不能再一律寫「重新評分後預設你剛評的那一組」
    for words in (_text(pressed3['bw-fit-out.children']), _text(bw.layout())):
        assert '它不列入推薦、又有推薦的組時，預設推薦的那一組' in words
    # 沒有推薦的組時照舊預設專家組，那一句的句尾改說「目前選的就是它」
    alone = {**st3, 'recommend': {**st3['recommend'], 'group': None, 'kind': 'none',
                                  'reason': '每一組的指標數都超過建模用批數的一半，…'}}
    assert bw.default_group(alone) == 'expert'
    lone = _text(bw.scores_view(alone))
    # 期望值改變（AF5b 修正回合 2 第 2 點）：這句只在算完時畫一次，使用者改選以後「目前」就不對了——寫「預設選的是它」
    assert '「採用哪一組建模」預設選的是它（要用它建模，請先看清楚上面的原因）' in lone
    assert '目前「採用哪一組建模」選的就是它' not in lone and '仍可以在「採用哪一組建模」選它' not in lone


def test_step7_suggests_framing_each_run_separately_when_one_box_has_a_long_gap(gold_ws, monkeypatch):
    """WHY（設計 §2.6「AF5b 擇定」第 3 點：第⑦關另加提示——只有一段，但建模用的批中間有相隔 7 天以上的空檔時（暫定），建議回第②關
    把每一段運轉期分開框；第②關的框選說明加一句怎麼框）：判法把一段建模區間當成一種操作條件（前提，Rule 1）；中間停過機、只用排除
    區間挖掉時前後仍算同一段，段與段的水準差會讓無關的參數也比較容易被判前後期同向。框了兩段以上、或空檔不到 7 天時不提示（提示太多
    會被忽略）。既有測試沒有覆蓋（新提示）。"""
    utc = _bo().to_utc_iso
    q = gold_ws('長空檔')
    # 排除 01-21 04:00～01-28 04:00：那天取樣的、時窗碰到的都不用 → 建模用的批 01-20 04:00 之後下一批是 01-29 04:00（相隔 9 天）
    hole = {'modeling': [], 'excluded': [[utc('2025-01-21 04:00', TZ), utc('2025-01-28 04:00', TZ)]]}
    tok, job, store = _ready(monkeypatch, q, boxes=hole)
    stok, (_p, _o, rel, _s, _opts, _v) = _select(monkeypatch, job, tok, store)
    gap = bw._SELECT[stok]['gap']
    assert gap and gap['days'] == pytest.approx(9.0) and '相隔 9 天' in _text(rel), gap
    assert '回第②關把每一段運轉期分開框' in _text(rel)
    # AF5b 修正回合 F13（畫面走查 v2 建議 6）：第②關完全沒框時，空檔提示不寫「只有一段建模區間」（使用者其實沒框）；框了一段時照舊
    assert '第②關沒有框建模區間（整份資料算一段），但建模用的批中間有相隔 9 天的空檔' in _text(rel)
    assert '只有一段建模區間' not in _text(rel) and gap.get('framed') is False
    one_box = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-03-02 00:00', TZ)]], 'excluded': hole['excluded']}
    tok5, job5, store5 = _ready(monkeypatch, q, boxes=one_box)
    framed = bw._long_gap(bw.select_inputs(job5, tok5, store5))
    assert framed and framed['days'] == pytest.approx(9.0) and framed.get('framed') is True, framed
    two = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-01-21 04:00', TZ)],
                        [utc('2025-01-28 04:00', TZ), utc('2025-03-02 00:00', TZ)]], 'excluded': []}
    tok2, job2, store2 = _ready(monkeypatch, q, boxes=two)
    stok2, (_p, _o, rel2, _s, _opts, _v) = _select(monkeypatch, job2, tok2, store2)
    assert bw._SELECT[stok2]['relation']['n_segments'] == 2 and bw._SELECT[stok2]['gap'] is None
    # 剛好兩段也各半自扣（只驗接線；既有測試沒有覆蓋（AF5b 驗證者 v1 的變異 Y04 存活））
    assert bw._SELECT[stok2]['relation']['within'] is True
    assert '分開框' not in _text(rel2)
    short = {'modeling': [], 'excluded': [[utc('2025-01-21 04:00', TZ), utc('2025-01-25 04:00', TZ)]]}  # 相隔 6 天
    tok3, job3, store3 = _ready(monkeypatch, q, boxes=short)
    stok3 = _select(monkeypatch, job3, tok3, store3)[0]
    assert bw._SELECT[stok3]['gap'] is None  # 空檔 6 天：不提示
    # 剛好相隔 7 天也要提示（「7 天以上」；既有測試沒有覆蓋（AF5b 驗證者 v1 的變異 X11 存活）：只有 9 天和 6 天，改成「超過 7 天才
    # 提示」時照樣綠）。排除 01-21 04:00～01-26 04:00 → 01-20 04:00 之後下一批是 01-27 04:00
    seven = {'modeling': [], 'excluded': [[utc('2025-01-21 04:00', TZ), utc('2025-01-26 04:00', TZ)]]}
    tok4, job4, store4 = _ready(monkeypatch, q, boxes=seven)
    edge = bw._long_gap(bw.select_inputs(job4, tok4, store4))
    assert edge is not None and edge['days'] == pytest.approx(7.0), edge
    page = _text(bw.layout())
    assert '每一段建模區間請框操作條件相同的期間' in page and '只用排除區間挖掉停機時，前後仍算同一段' in page


def test_step7_computes_in_the_background_with_progress_and_its_words_are_plain(gold_ws, monkeypatch):
    """WHY（設計 §2.6「成本」：背景計算、有進度，沿用第⑤關的背景執行緒＋輪詢；交接 README §2.2a「AF4 留給後面的批」的 AF5a 項：
    第⑦關其他的字——GPR、PLS、CV+ 不足那句的 golden、「請按下方「前往測試區間 →」」一起改白話）：5＋5 次建模與依月份分組在
    幾百批、幾百個指標時要好幾秒，算的時候畫面不能卡住、要看得到進度；使用者是現場工程師，畫面上直接看到的字不能有 GPR、PLS、
    golden、Ŷ 這種字（技術名稱只放在摺起來的工程細節）；以化驗切批建的模型要到第⑧關依時間驗證（AF6），第⑦關不能叫人「前往測試
    區間」，下一步的鈕也不能這樣寫；建模用的批不到 20 批、算不出可信範圍時，要說是建模用的批不夠。既有測試沒有覆蓋（舊的第⑦關
    只有「建立模型」）。
    AF5a 修正回合 F5（兩位驗證者在畫面上都遇到）：按下「重新評分」後 1～3 秒狀態列還寫著上一次的「✓ 完成」；這時再按一次，紅字叫人
    「請先按「計算關係表與成績」（第⑥關的確認或第⑤關的每批特徵改過時要重算）」——第⑤⑥關根本沒改，照做還會把手調的勾選蓋回全部；
    算完紅字也不消失。所以：按下當下就寫「計算中…」、兩顆鈕停用到算完；還在算時再按（例如連按兩下）只說「上一次的評分還在算」、
    不開新的計算；算完鈕恢復、紅字清掉。F8：還在算、或評分出錯時按「建立模型」要白話擋下（不能建出沒看過成績的模型，也不能出
    英文的錯誤字）。"""
    import threading
    q = gold_ws('背景計算')
    tok, job, store = _ready(monkeypatch, q)
    gate = threading.Event()
    real = bw.fs.score_feature_set
    monkeypatch.setattr(bw.fs, 'score_feature_set', lambda *a, **k: (gate.wait(30), real(*a, **k))[1])
    _press(monkeypatch, 'bw-sel-run')
    start = _named('_bw_sel_start', callback('_bw_sel_start')(1, 0, job, tok, store, [], None))
    stok = start['bw-select.data']
    assert start['bw-sel-poll.disabled'] is False and start['bw-sel-msg.children'] == ''
    # 150 毫秒內連按兩下（AF5a 已知限制，交接 README §2.2a「之後」）：第二下送出時瀏覽器還沒拿到第一下的結果（bw-select 還是舊的，
    # 這裡是 None），按鈕也還沒停用。伺服器要自己認得同一份資料（同一次轉換、切批、確認）的計算還在算，不開第二個（多算一次）；
    # 而且 dash 對同一個 callback 只採用最新那次請求的結果、上一下的回應會被丟掉，所以這一下要接手那一次的計算（回同一個 token、
    # 開輪詢、不寫紅字）——只寫紅字時，畫面停在舊的成績、紅字也不清（畫面走查實測）
    _press(monkeypatch, 'bw-sel-run')
    n_before = len(bw._SELECT)
    twice = _named('_bw_sel_start', callback('_bw_sel_start')(1, 0, job, tok, store, [], None))
    assert twice['bw-select.data'] == stok and len(bw._SELECT) == n_before  # 沒開第二個計算
    assert twice['bw-sel-poll.disabled'] is False and twice['bw-sel-msg.children'] == ''
    assert '計算中' in _text(twice['bw-sel-prog.children'])
    _press(monkeypatch, 'bw-sel-run')
    assert '計算中' in _text(start['bw-sel-prog.children'])
    assert start['bw-sel-run.disabled'] is True and start['bw-sel-rescore.disabled'] is True
    assert start['bw-fit-out.children'] == bw.FIT_AFTER_TABLE  # 建模區寫下一步（F11）
    for button, clicks in (('bw-sel-rescore', (0, 1)), ('bw-sel-run', (1, 0))):
        _press(monkeypatch, button)
        again = _named('_bw_sel_start', callback('_bw_sel_start')(*clicks, job, tok, store, ['P01__mean'], stok))
        why = _text(again['bw-sel-msg.children'])
        assert again['bw-select.data'] is no_update and _red(again['bw-sel-msg.children']), button
        assert '上一次的評分還在算' in why and '第⑥關' not in why and '第⑤關' not in why, (button, why)
    with pytest.raises(ValueError, match='上一次的評分還在算'):  # 不經畫面直接拿還在算的那一次重新評分也一樣
        bw.start_select_job(job, tok, store, ['P01__mean'], base=stok)
    model, text = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, [])
    assert model is None and bw.SELECT_RUNNING in _text(text)
    polled = _named('_bw_sel_poll', callback('_bw_sel_poll')(1, stok))
    assert '計算中' in _text(polled['bw-sel-prog.children']) and polled['bw-sel-poll.disabled'] is False
    assert polled['bw-sel-relation.children'] is no_update and polled['bw-sel-features.options'] is no_update
    # 修正回合 1（V1-S2 (e)）WHY：按「計算關係表與成績」開始算時，舊的關係表不再適用：「一對一看」的選項與切換要清掉（留著就是讓人
    # 對著上一次的批看圖）；填選項的 callback 只能拿「算完新關係表時才換」的小訊號與編號當輸入，拿整張關係表當輸入，每次重畫表都
    # 會把選好的指標重設（設計 §3.1）
    assert callback('_bw_pair_options')(bw.stat_options(bw._SELECT[stok]), stok, tok) == ([], None, 'demeaned', {'display': 'none'})
    from frontend.demo_app import app
    [pair_cb] = [c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == '_bw_pair_options']
    assert [f"{i['id']}.{i['property']}" for i in pair_cb['inputs']] == ['bw-sel-stat.options', 'bw-select.data']
    gate.set()
    _wait_select(stok)
    polled = _named('_bw_sel_poll', callback('_bw_sel_poll')(2, stok))
    prog, rel, sc, value = (polled[f'bw-sel-{k}'] for k in ('prog.children', 'relation.children', 'scores.children',
                                                            'features.value'))
    assert polled['bw-sel-poll.disabled'] is True and '計算中' not in _text(prog)
    assert polled['bw-sel-run.disabled'] is False and polled['bw-sel-rescore.disabled'] is False
    assert polled['bw-sel-msg.children'] == ''  # 剛才的紅字清掉
    # 評分出錯：輪詢寫「沒有算完」與原因、鈕恢復；這時按「建立模型」白話擋下（F8）
    monkeypatch.setattr(bw.fs, 'score_feature_set', lambda *a, **k: (_ for _ in ()).throw(ValueError('測試：評分失敗')))
    _press(monkeypatch, 'bw-sel-run')
    etok = callback('_bw_sel_start')(1, 0, job, tok, store, [], stok)[0]
    _wait_select(etok)
    failed = _named('_bw_sel_poll', callback('_bw_sel_poll')(3, etok))
    assert '沒有算完' in _text(failed['bw-sel-prog.children']) and '測試：評分失敗' in _text(failed['bw-sel-prog.children'])
    assert failed['bw-sel-run.disabled'] is False and failed['bw-sel-rescore.disabled'] is False
    emodel, etext = callback('_bw_fit')(1, job, tok, [], [], [], '', store, etok, value)
    assert emodel is None and '沒有完成' in _text(etext) and '測試：評分失敗' in _text(etext), _text(etext)
    assert not [w for w in ('NoneType', 'TypeError', 'KeyError', 'subscriptable') if w in _text(etext)], _text(etext)
    monkeypatch.setattr(bw.fs, 'score_feature_set', real)
    # 連關係表都沒算完（例如每個指標都幾乎不變）時，「重新評分」用不了：兩顆鈕都要叫人重按「計算關係表與成績」，不能叫人重新評分
    real_pre = bw.fs.preprocess
    monkeypatch.setattr(bw.fs, 'preprocess', lambda *a, **k: (_ for _ in ()).throw(ValueError(bw.NO_KEPT_TEXT)))
    _press(monkeypatch, 'bw-sel-run')
    ntok = callback('_bw_sel_start')(1, 0, job, tok, store, [], etok)[0]
    assert _wait_select(ntok).get('relation') is None
    _press(monkeypatch, 'bw-sel-rescore')
    why = _text(callback('_bw_sel_start')(0, 1, job, tok, store, value, ntok)[2])
    assert why == bw.SELECT_NO_TABLE, why
    nmodel, ntext = callback('_bw_fit')(1, job, tok, [], [], [], '', store, ntok, value)
    assert nmodel is None and '重新按「計算關係表與成績」' in _text(ntext) and '按「重新評分」' not in _text(ntext), _text(ntext)
    monkeypatch.setattr(bw.fs, 'preprocess', real_pre)
    bad_words = ('GPR', 'PLS', 'golden', 'Ŷ', 'X*', 'Spearman', '前往測試區間')
    shown = _outside_details(rel) + _outside_details(sc)
    assert not [w for w in bad_words + ('CV+',) if w in shown]
    # 九關更新 §3.1：「一對一看」主畫面上的字也照這條（技術名稱只放收合的說明），也不得出現「試用」；關係表上方指路到「一對一看」
    pair_shown = _outside_details(_pair(stok, job, tok, store)['view'])
    assert '只畫建模用的' in pair_shown and not [w for w in bad_words + ('CV+', '試用') if w in pair_shown], pair_shown
    assert bw.PAIR_HINT in _text(rel) and '一對一看' in bw.PAIR_HINT
    assert '「一對一看」' in bw.PAIR_HINT and '『' not in bw.PAIR_HINT  # 修正回合 1（第 15 點）：畫面整句沒有外引號，用「」
    # 期望值改變（AF5a 修正回合 F14）：設計原文整句外面有「」、裡面才用『』；畫面上整句沒有外引號，裡面那段改用「」
    assert '相關不等於因果，排行也不等於「調這個就能改品質」。' in _text(rel)
    model, message = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, value)
    head = _outside_details(message)
    assert '模型建立完成' in head and '建模用' in head and not [w for w in bad_words if w in head], head
    assert '第⑧關' in head  # 下一步是到第⑧關驗證，不叫人去選測試區間
    # 期望值改變（AF6，W3b §6 第 6 條；交接 AF5a；設計 §2.7 K6）：K 折 CV+ 的理論底線在時間相依的資料上不成立，不顯示；可信範圍
    # 改用依時間分塊，主畫面寫白話與「沒有理論保證」
    assert not [w for w in ('CV+', '誠實最壞覆蓋', '≥80%') if w in head], head
    assert '依時間分 5 塊' in head and '沒有理論保證' in head, head
    assert '上面的成績是只用建模用的批' in head
    panel = callback('_bw_panels')(7, model)
    assert panel[-3] is False and panel[-2] == '下一步 →'
    seventh = _text(next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bwp7'))
    assert not [w for w in bad_words + ('映射模型',) if w in seventh]
    assert '計算關係表與成績' in seventh and '重新評分' in seventh and '建立模型' in seventh
    assert '關係表' in bw._STEP_HELP[6] and '⑦' in bw._STEP_TITLES[6]
    # 九關更新 §3.1：「一對一看」在關係表正下方、成績上面（使用者 2026-11-10 點名放第⑦關）；還沒算時只有一句；再按「計算關係表與
    # 成績」會清掉勾選、專家那一列與模型，鈕旁要固定寫（C6）；「本步要完成什麼」提到一對一看
    kids = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bwp7').children.children
    where = {k.id: i for i, c in enumerate(kids) for k in _walk(c) if isinstance(getattr(k, 'id', None), str)}
    assert where['bw-sel-relation'] < where['bw-pair-param'] <= where['bw-pair-out'] < where['bw-sel-scores'], where
    # 修正回合 1（V3-S6 第 1 點）：1024 寬時「統計量：」留在第一列尾、它的下拉掉到第二列——標籤和下拉包成不換行的一組
    [holder] = [c for c in _walk(bw.layout()) if isinstance(getattr(c, 'children', None), (list, tuple))
                and any(getattr(k, 'id', None) == 'bw-pair-stat' for k in c.children)]
    assert _text(holder.children[0]) == '統計量：' and len(holder.children) == 2, holder
    assert holder.style.get('display') == 'inline-flex' and holder.style.get('flexWrap') == 'nowrap', holder.style
    assert bw.PAIR_TITLE in seventh and bw.PAIR_PROMPT in seventh and '一對一看' in bw._STEP_HELP[6]
    # 期望值改變（F2，施工圖 specs/F2.md §6 第 2 條）：再按一次也會清掉候選清單那幾列，原句少說了
    assert '已經算過時不用再按：再按一次會清掉你的勾選、專家與候選清單那幾列，以及已建的模型。' in seventh
    assert not [w for w in bad_words + ('試用',) if w in seventh]
    # 建模用的批不到 20 批：可信範圍算不出來，要說是建模用的批不夠（原本寫「golden 批的有效 Y 不足 CV+ 門檻——Ŷ 無可信帶」）
    few = {'modeling': [[_bo().to_utc_iso('2025-01-01 00:00', TZ), _bo().to_utc_iso('2025-01-22 00:00', TZ)]],
           'excluded': []}
    ftok, fjob, fstore = _ready(monkeypatch, q, boxes=few)
    assert 10 <= len(fstore['split']['train_ids']) < 20  # 前提
    fsel, (_p, _o, _r, _s, _opts, fvalue) = _select(monkeypatch, fjob, ftok, fstore)
    fmodel, fmessage = callback('_bw_fit')(1, fjob, ftok, [], [], [], '', fstore, fsel, fvalue)
    fhead = _outside_details(fmessage)
    assert not bw._MODELS[fmodel][0].cv_.available and '不到 20 批' in fhead and '可信範圍' in fhead
    assert not [w for w in bad_words if w in fhead], fhead
    # 建模用的批不到 10 批：算不出依時間的成績，建模完成那句不能說「上面的成績是…依時間 5 塊算的」（AF5a 修正回合 F11）
    tiny = {'modeling': [[_bo().to_utc_iso('2025-01-01 00:00', TZ), _bo().to_utc_iso('2025-01-12 00:00', TZ)]],
            'excluded': []}
    ttok, tjob, tstore = _ready(monkeypatch, q, boxes=tiny)
    assert 2 <= len(tstore['split']['train_ids']) < 10  # 前提
    tsel, (_p, _o, _r, tsc, _opts, tvalue) = _select(monkeypatch, tjob, ttok, tstore)
    assert '才算得出成績' in _text(tsc)
    # AF5a 留下的小字（交接 README §2.2a「之後」）：沒有成績時，建模區與頁尾的提示不能寫「看過成績後…」
    tpoll = _named('_bw_sel_poll', callback('_bw_sel_poll')(4, tsel))
    assert '看過成績後' not in _text(tpoll['bw-fit-out.children']) and '算不出成績' in _text(tpoll['bw-fit-out.children'])
    assert '看過成績後' not in callback('_bw_panels')(7, None, None, tsel)[-1]
    tmodel, tmessage = callback('_bw_fit')(1, tjob, ttok, [], [], [], '', tstore, tsel, tvalue)
    thead = _outside_details(tmessage)
    assert tmodel in bw._MODELS and '上面的成績' not in thead and '算不出依時間的成績' in thead, thead
    # 批相對指標太少、先壓維時，殘差檢查用不上是因為批不夠：不能說「這不是資料不夠」（F14；畫面走查：44 個指標、建模用 9 批）
    tm = bw._MODELS[tmodel][0]
    # 期望值改變（P2-B1，施工圖 §6 第 2 條）：這個夾具建模用 5 批以上，關係檢查改在原特徵空間、用留出界限，可以用了，不再寫『這一項
    # 不另外檢查』；批真的不夠（少於 5 批）時原因要寫對的意圖移到 T-D18 (d)。
    assert tm.reduced_ and tm.n_golden_ >= 5 and tm.spe_space_ == 'xstar' and tm.t2_space_ == 'pca_r', (
        tm.reduced_, tm.n_golden_)                                                     # 前提
    # 期望值改變（修正回合 F13，V2 建議 7）：以化驗切批的模型改用新的字——AF6 之後第⑨關沒有 SPE 一欄了，主畫面也不出現 SPE、T²
    # （術語放工程細節）；意思和 W3b §1.3 第 12 點一致（第⑧關不會因為這一項把批標出）。固定時長的舊路照舊（第⑨關還有 SPE 欄，
    # tests/test_batch_review_ui.py 那條不改）
    assert bw.LAB_SPE_ZERO_TITLE not in thead and '輪流留出' in thead and '不是資料不夠' not in thead, thead
    assert not [w for w in ('SPE', 'T²', '第⑨關') if w in thead], thead
    assert 'SPE' in _text(tmessage)                                                    # 術語在工程細節（SPE_TECH）
    # 修正回合 1 R3（V2 建議修 1）：先壓維的模型，三項檢查各在哪裡看照 P2-B1 的實際行為寫——「指標之間的關係」在原本的每個指標上看、
    # 第⑨關也寫得出參數，不能再說「看不出是哪個參數把那一批推出範圍」（原本的橘字和下一句互相矛盾）
    assert '看不出是哪個參數' not in thead and '在原本的每個指標上看' in thead and f'{tm.r_} 個綜合方向' in thead, thead
    assert tm.mapping_kind == 'gpr' and tm.ad_.lev_limit_ > 1                          # 前提：批數少，leverage 無效
    assert '「離建模資料太遠」在目前的批數與指標數下判斷不了' in thead, thead
    # 沒有先壓維、只是指標太少（只用 1 個指標）：照樣不是資料不夠；「指標之間的關係變了」由「指標整體離中心多遠」那一項照樣抓得到。
    # 期望值改變（修正回合 2 R2-3，V2 建議 1）：那一項的名稱照工程細節的 CHECK_NAMES（T² 那一項）寫；原本的「離建模範圍多遠」和
    # leverage 的「離建模資料太遠」只差兩個字，容易被讀成 leverage
    otok, ojob, ostore = _ready(monkeypatch, q, params=('P01',), stats=('mean',))
    osel, (_p, _o, _r, _s, _opts, ovalue) = _select(monkeypatch, ojob, otok, ostore)
    omodel, omessage = callback('_bw_fit')(1, ojob, otok, [], [], [], '', ostore, osel, ovalue)
    om = bw._MODELS[omodel][0]
    assert not om.reduced_ and bw.limit_is_zero(om.mspc_.spe_lim_)                      # 前提
    ohead = _outside_details(omessage)
    assert bw.LAB_SPE_ZERO_TITLE in ohead and '不是資料不夠' in ohead and '「指標整體離中心多遠」那一項' in ohead, ohead
    assert '離建模範圍多遠' not in ohead and '指標整體離中心多遠' in bw.CHECK_NAMES['t2'], ohead
    assert not [w for w in ('SPE', 'T²', '第⑨關') if w in ohead], ohead


def test_step7_views_pick_each_sentence_from_the_numbers():
    """WHY（設計 §2.6 第 1、2 點）：畫面上的結論、警告與提醒要照後端算出的數字換句子——穩定數超過完全無關時的最多個數才說「可能
    有關」，否則照 report.md:484 寫「沒有任何參數…」；前後兩半批數不夠時兩句都不能寫；交錯切高很多才寫「差很多」；建模批數不到
    指標數 2 倍才提醒降維；只有一個月時寫算不出依月份分組；批數不夠時寫原因、不畫成績表。模型和兩個基準的誤差比較要寫對方向
    （小幾 %、大幾 %）。只看一種情況的測試，在句子永遠寫同一句時也會綠。既有測試沒有覆蓋（新畫面）。
    AF5a 修正回合（畫面走查）：F10 批數不足、說明寫「下表只看全期的等級相關」時，表裡不能還列著前半、後半、扣段平均後與穩定，
    一致度與前 10 名重疊也不列；F12 k ≤ M 但表裡有標「是」的列時，要說這些在完全無關的資料上也常出現；前 10 名重疊旁寫純碰運氣
    會重疊幾個（10×10÷指標數：12 個指標時隨便排也約 8 個）。"""
    # 期望值改變（AF5b，設計 §2.6「AF5b 擇定」，主代理經統計、現場 2 位獨立審查擇定）：整體結論改看「最穩定的那個指標」有沒有高過
    # 完全無關時 19 次平移裡的最高值（T0）；個數 k、M、m 只當參考列出；「穩定」改叫「前後期同向」（同一個流程裡已有「穩定生產的
    # 期間」「曲線平穩」與 AF5b 的「穩定度」）。兩段以上時前後半兩欄標「扣各段平均後」、正負號照段內寫、和全期相反時標出來（照全期寫
    # 會把段內的負相關寫成正，report.md:445 記過這種錯）；結論句不誤導（沒有高過 T0 時一定接「這不代表參數都和品質無關」、表裡的
    # 「是」寫「不能只憑這張表就當成和化驗值有關」、只框一段而判「有」時提醒先分開框）。意圖不變：句子照後端的數字換。
    row = {'column': 'P01__mean', 'n': 30, 'rho': 0.5, 'rho_first': 0.4, 'rho_second': 0.45, 'rho_demeaned': 0.3,
           'stable': True, 'strength': 0.3}
    rel = {'rows': [row], 'n': 30, 'n_first': 15, 'n_second': 15, 'n_segments': 2, 'within': True, 'available': True,
           'k': 1, 'null': {'shifts': [1, 2], 'counts': [0, 0], 'max': 0, 'mean': 0.0, 'strengths': [0.1, 0.25],
                            't0': 0.25},
           'exceeds_null': True, 't0': 0.25, 'max_strength': 0.3, 'strong': ['P01__mean'], 'beats_t0': True,
           'agreement': None, 'top_n': 1, 'top_overlap': 1, 'min_abs_rho': 0.2}
    st = {'relation': rel, 'pre': {'kept': ['P01__mean'], 'dropped': {'P02__cv': 'nonfinite'}, 'duplicates': {}},
          'descriptions': {}}
    yes_view = bw.relation_view(st)
    yes = _text(yes_view)
    assert '可能和化驗值有關' in yes and 'P01 的平均' in yes and '0.25' in yes and '目前資料不足' not in yes
    assert '前後期同向 1 個指標（完全無關時最多約 0 個、平均約 0.0 個；只當參考）' in yes and 'P02 的變異係數' in yes
    assert '穩定' not in yes  # 改叫「前後期同向」
    assert '請先在第②關分開框' not in yes  # 兩段以上：不必提醒分開框
    shown = [c['name'] for c in _table(yes_view).columns]
    assert {'前半期（扣各段平均後）', '後半期（扣各段平均後）', '前後期同向', '同向強度'} <= set(shown), shown
    assert _table(yes_view).data[0]['stable'] == '是' and '正負號（段內）' in shown
    flip ={**row, 'column': 'P03__mean', 'rho': 0.6, 'rho_first': -0.4, 'rho_second': -0.5, 'rho_demeaned': -0.45,
            'strength': 0.4}
    # AF5b 修正回合 F12（畫面走查 v2 建議 5）：「（全期方向相反）」只標全期與段內（扣段平均後）的 |等級相關| 都至少 0.2 的列——很弱的
    # 兩個數字（走查的 P02 標準差：全期 0.051、段內 −0.048）正負號不同只是雜訊，標出來會被讀成「方向被段蓋掉」；正負號那一格照畫面的
    # 位數（3 位）四捨五入後是 0 時寫「—」（走查的 P08 標準差：段內 −0.0003 顯示成 0，卻寫「負」）
    faint = {**row, 'column': 'P02__std', 'rho': 0.051, 'rho_first': -0.05, 'rho_second': -0.06, 'rho_demeaned': -0.048,
             'stable': False, 'strength': 0.048}
    zero = {**row, 'column': 'P08__std', 'rho': 0.02, 'rho_first': 0.01, 'rho_second': -0.03, 'rho_demeaned': -0.0003,
            'stable': False, 'strength': 0.0}
    only_full = {**row, 'column': 'P04__mean', 'rho': 0.6, 'rho_demeaned': -0.05, 'stable': False, 'strength': 0.0}  # 只有全期夠強
    only_seg = {**row, 'column': 'P05__mean', 'rho': 0.05, 'rho_demeaned': -0.6, 'stable': False, 'strength': 0.0}  # 只有段內夠強
    opp_view = bw.relation_view({**st, 'relation': {**rel, 'rows': [row, flip, faint, zero, only_full, only_seg], 'k': 2,
                                                    'strong': ['P03__mean', 'P01__mean']}})
    signs = {r['name']: r['sign'] for r in _table(opp_view).data}
    assert signs['P03 的平均'] == '負（全期方向相反）' and '全期方向相反' in _text(opp_view) and '段內' in _text(opp_view)
    assert signs['P02 的標準差'] == '負' and signs['P08 的標準差'] == '—' and signs['P01 的平均'] == '正', signs
    assert signs['P04 的平均'] == '負' and signs['P05 的平均'] == '負', signs  # 兩邊都要至少 0.2 才標
    one = _text(bw.relation_view({**st, 'relation': {**rel, 'n_segments': 1, 'within': False}}))
    assert '請先在第②關分開框' in one and '前半期（扣各段平均後）' not in one          # 只框一段而判「有」：提醒
    # 期望值改變（AF5b 修正回合 F13，畫面走查 v2 建議 6：同一件事最多講一次、說明要照實）：結論已經接了「…請先在第②關分開框，再算
    # 一次（沒有分段時，無關的參數也比較容易被判前後期同向）」，下面「只有一段」那句不再重複後半句（原本這裡要它出現）；那一句也不寫
    # 「或只框了一段」——框了兩段以上、建模用的批卻全落在其中一段（其他段都在分割點以後）時也只有一段
    assert one.count('無關的參數也比較容易被判前後期同向') == 1
    assert '建模用的批只落在一段建模區間裡（第②關沒有框、只框了一段，或其他段都在分割點以後）' in one and '（或只框了一段）' not in one
    # 有空檔提示時，結論不接「請先在第②關分開框」：空檔提示已經講了要分開框，而且有日期；這時「只有一段」那句照舊寫後半句（只講一次）。
    # 第②關完全沒框時，空檔提示不寫「只有一段建模區間」（使用者其實沒框）
    gapped = {'days': 9.0, 'start': '2025-01-20 04:00', 'end': '2025-01-29 04:00', 'framed': False}
    one_gap = _text(bw.relation_view({**st, 'gap': gapped, 'relation': {**rel, 'n_segments': 1, 'within': False}}))
    assert '請先在第②關分開框' not in one_gap and '回第②關把每一段運轉期分開框' in one_gap and '可能和化驗值有關' in one_gap
    assert one_gap.count('沒有照操作期分段框時，無關的參數也比較容易被判前後期同向') == 1
    assert '第②關沒有框建模區間（整份資料算一段），但建模用的批中間有相隔 9 天的空檔' in one_gap and '只有一段建模區間' not in one_gap
    boxed = _text(bw.relation_view({**st, 'gap': {**gapped, 'framed': True},
                                    'relation': {**rel, 'n_segments': 1, 'within': False}}))
    # 期望值改變（AF5b 修正回合 1b 第 2 點）：有框的那一版也不寫「只有一段建模區間」——框了兩段以上、建模用的批卻只落在其中一段時不對；
    # 改寫「建模用的批只落在一段建模區間裡」（只框一段時也對）
    assert '建模用的批只落在一段建模區間裡，但中間有相隔 9 天的空檔' in boxed
    assert '只有一段建模區間' not in boxed and '第②關沒有框建模區間（整份' not in boxed
    # AF5b 修正回合 F4：這一例改成前後半不同號、同向強度 0，才是「沒有任何指標…高過」那一句。原本沿用上面那列（三個等級相關都同號
    # 而且至少 0.2、同向強度 0.3）卻標成不同向——實際不會出現這種組合（三個都同號而且至少 0.2 就是同向）；不是「高過 T0 卻不到 0.2」
    # 的情況（修正回合 2 第 3 點更正這段註解）
    no = _text(bw.relation_view({**st, 'relation': {**rel, 'k': 0, 'exceeds_null': False, 'strong': [], 'beats_t0': False,
                                                    'max_strength': 0.0,
                                                    'rows': [{**row, 'stable': False, 'rho_first': -0.4, 'strength': 0.0}]}}))
    assert no.count('目前資料不足以指出哪些參數決定品質') == 1 and '這不代表參數都和品質無關' in no
    assert '沒有任何指標前後期同向的程度，高過完全無關的資料裡最高的那一個（0.25）' in no
    assert '批數少' in no and '前後批相關' in no and '可能和化驗值有關' not in no
    assert '不能只憑這張表' not in no  # 表裡沒有標「是」的列
    # AF5b 修正回合 F4（程式與統計驗證者 v1 必修 4）：最強的同向強度高過 T0、卻不到 0.2（不算前後期同向）時，結論不能寫「沒有任何指標
    # …高過完全無關的資料裡最高的那一個」——上一行才寫「最強的同向強度 0.18；完全無關時…最高的是 0.15」，字面上互相矛盾（指標少、批多
    # 時 T0 常不到 0.2，v1 量到 1%～17.5% 的資料會這樣）。改寫那個指標為什麼還不算；後面照樣接「這不代表參數都和品質無關」
    weak_row = {**row, 'rho_first': 0.18, 'rho_second': 0.3, 'rho_demeaned': 0.25, 'stable': False, 'strength': 0.18}
    weak = _text(bw.relation_view({**st, 'relation': {**rel, 'k': 0, 'exceeds_null': False, 'strong': [], 'beats_t0': False,
                                                      'rows': [weak_row], 't0': 0.15, 'max_strength': 0.18,
                                                      'null': {**rel['null'], 'strengths': [0.1, 0.15], 't0': 0.15}}}))
    assert '最強的同向強度 0.18；完全無關時 2 次裡最高的是 0.15' in weak
    assert ('最強的那個指標雖然高過完全無關時的最高值（0.15），但前半、後半或全期扣段平均後，有一個等級相關不到 0.2（關係太弱），'
            '不算前後期同向') in weak
    assert '沒有任何指標前後期同向的程度，高過' not in weak and weak.count('目前資料不足以指出哪些參數決定品質') == 1
    assert '這不代表參數都和品質無關' in weak and '批數少' in weak and '可能和化驗值有關' not in weak
    # AF5b 修正回合 2 第 1 點（程式複驗找到；既有測試沒有覆蓋）：最強的和 T0 數學上相等、浮點只差最後一位時（重現資料：10 批、60 個
    # 指標，0.9 對 0.8999999999999999），後端不算高過，畫面也不能說它「雖然高過」——結論用 REL_NONE，不是 REL_NONE_WEAK（兩邊同一個
    # 容許 fs.RHO_TOL；驗證者的變異 N01「F4 的 > 改成 ≥」原本存活）
    rr = np.random.default_rng(383)
    Xr = fx.ar1(rr, 10, 0.66, (60,))
    yr = fx.ar1(rr, 10, 0.66) + 0.3 * Xr[:, 0]
    rep = bw.fs.univariate_table(Xr, yr, [f'P{j:02d}__mean' for j in range(60)])
    assert 0 < rep['max_strength'] - rep['t0'] < 1e-12 and rep['beats_t0'] is False, rep['t0']  # 前提：只差浮點誤差
    even = _text(bw.relation_view({**st, 'relation': rep}))
    assert '沒有任何指標前後期同向的程度，高過完全無關的資料裡最高的那一個（0.90）' in even
    assert '最強的那個指標雖然高過' not in even and '可能和化驗值有關' not in even
    # k=2 比平均 m 多、也比最多 M 多（參考的個數會說「有」），但最強的指標沒有高過 T0 → 結論照樣寫「目前資料不足…」，表裡標「是」的
    # 那 2 個要寫「不能只憑這張表就當成和化驗值有關」（現場審查：不寫「不能當成有關」）。AF5b 修正回合 F4：T0 改成 0.35（比這兩列的
    # 同向強度 0.3 高；原本 0.25 時這兩列其實高過 T0），才是「沒有指標高過 T0」
    mid = _text(bw.relation_view({**st, 'relation': {**rel, 'k': 2, 'exceeds_null': True, 'strong': [], 'beats_t0': False,
                                                     'rows': [row, {**row, 'column': 'P02__mean'}], 't0': 0.35,
                                                     'null': {**rel['null'], 'max': 1, 'mean': 0.5, 't0': 0.35}}}))
    assert '目前資料不足以指出哪些參數決定品質' in mid and '可能和化驗值有關' not in mid
    assert '沒有任何指標前後期同向的程度，高過完全無關的資料裡最高的那一個（0.35）' in mid
    assert '表裡標「是」的這 2 個，不能只憑這張表就當成和化驗值有關' in mid and '不能當成有關' not in mid
    twelve = [{**row, 'column': f'P{j:02d}__mean'} for j in range(12)]  # 12 個指標兩半都算得出：純碰運氣約 10×10÷12＝8.3 個
    ranked = _text(bw.relation_view({**st, 'relation': {**rel, 'rows': twelve, 'agreement': 0.23, 'top_n': 10,
                                                        'top_overlap': 8}}))
    assert '前 10 名重疊 8 個（純碰運氣約 8.3 個）' in ranked and '前後半排行（扣各段平均後）的一致度 0.23' in ranked
    few_view = bw.relation_view({**st, 'relation': {**rel, 'n': 8, 'available': False, 'k': 0, 'exceeds_null': None,
                                                    'null': {'shifts': [], 'counts': [], 'max': None, 'mean': None,
                                                             'strengths': [], 't0': None},
                                                    't0': None, 'strong': [], 'beats_t0': None, 'within': False,
                                                    'agreement': -0.15, 'top_n': 1, 'top_overlap': 1, 'n_segments': 1}})
    few = _text(few_view)
    assert '判不出前後期同向' in few and '目前資料不足' not in few and '可能和化驗值有關' not in few
    shown = [c['name'] for c in _table(few_view).columns]
    assert '全期等級相關' in shown and not {'前半期', '後半期', '扣各段平均後', '前後期同向', '同向強度'} & set(shown), shown
    assert not [k for r in _table(few_view).data for k in ('first', 'second', 'demeaned', 'stable', 'strength') if k in r]
    assert '一致度' not in few and '重疊' not in few and '扣各段平均後' not in few  # 「只有一段」那句也不寫（表裡沒有那一欄）
    assert '這一半' not in few  # AF5a 留下的小字：表裡沒有前後半時，空白格子的說明不寫「這一半期間」
    model = {'rmse': 1.0, 'r2': 0.10, 'n': 29}
    blocks = [{'n_eval': 5, 'model': 1.0, 'last_value': 2.0, 'mean': 0.8}] * 5
    s = {'features': ['P01__mean'], 'n_features': 1, 'n_params': 1, 'n_batches': 30, 'folds': 5, 'model_kind': 'gpr',
         'reduce_warn': False, 'available': True, 'reason': None,
         'time': {'model': model, 'last_value': {'rmse': 2.0, 'r2': -1.0, 'n': 29}, 'mean': {'rmse': 0.8, 'r2': 0.0, 'n': 29},
                  'n_eval': 29, 'purged': 0, 'folds': 5, 'blocks': blocks},
         'interleaved': {'model': {'rmse': 0.5, 'r2': 0.35, 'n': 29}, 'n_eval': 29},
         'month': {'model': {'rmse': 0.9, 'r2': 0.05, 'n': 29}, 'n_months': 2, 'n_groups': 2, 'n_eval': 29, 'purged': 0,
                   'unavailable': None},
         'gap': 0.25, 'gap_warn': True, 'stability': {'kind': 'fixed', 'wins': 0, 'blocks': 5}}
    pca = {**s, 'method': 'pca', 'features': ['P02__mean'], 'gap': 0.1, 'gap_warn': False,
           'detail': {'n_components': 1, 'explained': 0.93},
           'stability': {'kind': 'selected', 'overlap': 0.6, 'first': ['P02'], 'second': ['P02', 'P05'],
                         'counts': {'P02': 5, 'P05': 2}}}
    # 兩個原因照後端 AF5b 修正回合 F7、F9 改過的字寫（手組的輸入；只影響下面「不出現 p 值」那條）
    step = {'method': 'stepwise', 'features': [], 'order': [], 'n_features': 0, 'n_params': 0, 'n_batches': 30, 'folds': 5,
            'available': False, 'reason': '沒有一個指標明顯有幫助，逐步迴歸沒有挑出任何指標。',
            'detail': {'p_values': {}, 'cap': 3}, 'reduce_warn': False}
    rec = {'group': 'all', 'kind': 'fallback', 'checks': {'all': {'a': False, 'b': False, 'c': True}},
           'reason': ('依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「全期平均」）好 1 成以上，還不能當成有預測力；選這組是為了'
                      '讓製程指標偏移檢查和下鑽能用（建模用的批至少是指標數的 2 倍，不必降維）。')}
    state = {'groups': {'all': s, 'pca': pca, 'stepwise': step, 'expert': None}, 'scores': s, 'recommend': rec}
    warn = _text(bw.scores_view(state))
    assert '差很多：模型可能只認得是哪一段期間' in warn and '小 50%' in warn and '大 25%' in warn and '0.05' in warn
    # F1（R-26 第 3 點；獨立驗證者 1 補，S3）：推薦規則多一個門檻，要照設定填好（漏了 .format 會把「{floor:g}」原樣印在畫面上）；成績表
    # 多一欄「各塊自己比的 R²」，表頭和每一列的格數要一樣（少一格時後面每一欄都對錯表頭）；沒有這個數的舊狀態寫「—」，有就照印
    # 期望值改變（F2，施工圖 specs/F2.md §6 第 9 條；使用者 2026-11-18 裁決 (d)）：推薦規則多寫 10 倍那一道，也要照設定填（漏了會把
    # 「{ratio:g}」原樣印在畫面上）
    assert bw.RECOMMEND_RULE.format(floor=0.0, ratio=bw.DEFAULT.recommend_pls_default_max_ratio) in warn
    assert '{floor' not in warn and '{ratio' not in warn
    table = next(c for c in _walk(bw.scores_view(state)) if c.__class__.__name__ == 'Table')
    head = [_text(th) for th in _walk(table) if th.__class__.__name__ == 'Th']
    rows = [[_text(td) for td in tr.children] for tr in _walk(table)
            if tr.__class__.__name__ == 'Tr' and all(td.__class__.__name__ == 'Td' for td in tr.children)]
    at = head.index('各塊自己比的 R²')
    assert head == list(bw.SCORE_HEAD) and rows and all(len(r) == len(head) for r in rows), (head, rows)
    assert rows[0][at] == '—' and rows[0][at - 1] == '0.10'                              # 舊狀態沒有 r2_within
    within = {**state, 'groups': {**state['groups'], 'all': {**s, 'time': {**s['time'], 'r2_within': -1 / 56}}}}
    t_within = next(c for c in _walk(bw.scores_view(within)) if c.__class__.__name__ == 'Table')
    assert [_text(td) for td in next(tr for tr in _walk(t_within) if tr.__class__.__name__ == 'Tr'
                                     and all(td.__class__.__name__ == 'Td' for td in tr.children)).children][at] == '-0.02'
    assert '全部' in warn and 'PCA 代表參數' in warn and '逐步迴歸' in warn and '專家' in warn
    assert '沒有挑出任何指標' in warn                                                     # 算不出的組寫原因
    assert '推薦：全部' in warn and '為了讓製程指標偏移檢查和下鑽能用' in warn
    # 期望值改變（AF5b 修正回合 F7，畫面走查 v2 必修 2；主代理擇定）：主畫面不出現「p 值」（專門用語只放工程細節，使用者偏好）——逐步
    # 迴歸那句改白話；進出門檻與 p 值的白話放工程細節（原本這裡要「p 值假設批與批獨立，相鄰批相依時會偏樂觀」出現在主畫面）
    assert '不看化驗值' in warn and '明顯有幫助才加' in warn                                # 兩種挑法的白話
    assert '它判斷「明顯」的方法假設批與批互不相關，相鄰的批相關時會讓太多指標進來，所以只用依時間的成績裁判' in warn
    main = _outside_details(bw.scores_view(state))
    assert 'p 值' not in main, main
    assert '逐步迴歸：進入 p < 0.05、移出 p > 0.1（暫定）；p 值＝如果這個指標其實和化驗值無關，還會看到這麼大幫助的機會' in warn
    assert '前後半挑到的參數 60% 相同' in warn and 'P02 5 次' in warn and '5 塊裡 0 塊贏過' in warn  # 穩定度
    assert '每一輪只看其他 4 塊重挑' in warn
    assert '指標太多' not in warn and '算不出依時間' not in warn and '只當對照：不能直接採用' not in warn
    # AF5b 修正回合 F10（畫面走查 v2 建議 3）：「…挑了：…」那幾行在這句的上面，不能寫「下面列的指標」
    assert '各組那一行「…挑了：…」列的指標，是用全部建模用的批挑的' in warn and '下面列的指標' not in warn
    # AF5b 修正回合 F15（畫面走查 v2 建議 8）：逐步迴歸最多幾個只講一次（原本「最多 3 個（不超過 10 個，也不超過建模用批數的
    # 1/10）」）；建模用的批太少、一個都挑不了時不寫「最多 0 個」
    assert '最多 3 個（10 個與建模用批數的 1/10，取小的）' in warn and '不超過 10 個' not in warn
    no_cap = _text(bw.scores_view({**state, 'groups': {**state['groups'],
                                                       'stepwise': {**step, 'detail': {'p_values': {}, 'cap': 0}}}}))
    assert '建模用的批太少，逐步迴歸挑不了指標' in no_cap and '最多 0 個' not in no_cap
    # AF5b 修正回合 F16（畫面走查 v2 建議 9、10，v1「沒標暫定」）：PCA 用了幾個主成分要連規則一起寫（只寫「累積變異 81%」時，和
    # 「保留到 90%」對不上——是上限 15 個先到）；給使用者看的字不寫「欄序」
    assert '用了 1 個主成分（累積變異 93%；規則：保留到累積變異 90%、最多 15 個，先到先停，暫定）' in warn
    # 期望值改變（AF5b 修正回合 1b 第 1 點）：「全部」那句也不寫「表裡排在前面的那個」（關係表的排序和留下哪一個無關）
    assert '（幾乎一樣的每一對只留一個，見關係表）' in warn and '表裡排在前面' not in warn
    assert '欄序' not in warn and '疑似重複' not in warn
    # 走查（AF5b）：每一組一個「差很多」警告時一連三、四個；改成一個警告、列出各組的兩個 R²
    two = _text(bw.scores_view({**state, 'groups': {**state['groups'], 'pca': {**pca, 'gap': 0.4, 'gap_warn': True}}}))
    assert two.count('差很多') == 1 and '全部：交錯切 0.35、依時間 0.10' in two and 'PCA 代表參數（不看化驗值）：交錯切' in two
    # 疑似重複很多時（走查：60 個參數，變異係數常和標準差幾乎一樣），結論上面那一句只列前幾對，其餘看表裡那一欄
    many = {f'P{j:02d}__cv': {'of': f'P{j:02d}__std', 'r': 0.9995} for j in range(1, 9)}
    dup_view = bw.relation_view({**st, 'pre': {**st['pre'], 'duplicates': many}})
    dup_text = _text(dup_view)
    assert '等 8 個' in dup_text and 'P07 的變異係數' not in dup_text.split('等 8 個')[0]
    # 期望值改變（AF5b 修正回合 F17、F16；畫面走查 v2「不屬 AF5b」第 1 點）：「疑似重複」會讓人以為是點位接重複了（走查 big60：420 個
    # 指標裡 215 個被標，多半是不同參數的標準差、全距一起被批內短暫停機拉大）——改寫「幾乎一模一樣的指標」並說兩種可能；欄名改
    # 「幾乎一樣」（也避開 D6 的「疑似重複訊號」同名）；門檻標暫定；不寫「欄序」。門檻與規則不變
    assert '幾乎一模一樣的指標（兩兩相關至少 0.999，暫定）' in dup_text and '也可能是同一件事讓它們一起變' in dup_text
    # 期望值改變（AF5b 修正回合 1b 第 1 點）：不寫「表裡排在前面的那個」——關係表照同向、強度排序，兩個幾乎一樣的指標誰排上面不一定。
    # 每一對寫成「X和Y（±r）」：X 是自動挑的組拿掉的（表裡標「和Y幾乎一樣」的那一列）、Y 是留下的
    assert 'P01 的變異係數和P01 的標準差（+0.9995）' in dup_text  # 順序：拿掉的在「和」前面、留下的在後面
    assert '每一對只用「和」後面那個（表裡沒有標「幾乎一樣」的那個）' in dup_text and '（全部寫在表裡「幾乎一樣」那一欄）' in dup_text
    assert '表裡排在前面' not in dup_text and '疑似重複' not in dup_text and '欄序' not in dup_text
    names = [c['name'] for c in _table(dup_view).columns]
    assert '幾乎一樣' in names and '疑似重複' not in names, names
    calm = _text(bw.scores_view({**state, 'groups': {**state['groups'], 'all': {
        **s, 'gap': 0.15, 'gap_warn': False, 'reduce_warn': True,
        'month': {**s['month'], 'model': None, 'n_groups': 0, 'unavailable': '只有 1 個月的資料，至少要 2 個月才分得了組。'}}}}))
    assert '差很多' not in calm and '指標太多' in calm and '只有 1 個月' in calm
    short = bw.scores_view({**state, 'groups': {'all': {**s, 'available': False, 'reason': '建模用的批只有 9 批：…'},
                                                'pca': {**pca, 'available': False, 'reason': '建模用的批只有 9 批：…'},
                                                'stepwise': step, 'expert': None},
                            'recommend': {'group': None, 'kind': 'none', 'checks': {}, 'reason': '沒有一組算得出依時間的成績。'}})
    assert '只有 9 批' in _text(short) and not [c for c in _walk(short) if c.__class__.__name__ == 'Table']
    # 專家組評過以後一起列（四組並列）；再評一次時保留上一次的成績（交接 README §2.2a AF5b：重新評分後保留上一組成績）
    expert = {**s, 'features': ['P01__mean', 'P02__mean'], 'n_features': 2, 'n_params': 2, 'gap_warn': False}
    both = _text(bw.scores_view({**state, 'groups': {**state['groups'], 'expert': expert}, 'prev_expert': s}))
    assert '專家（你調的）' in both and '專家（上一次）' in both and '2 個指標（2 個參數）' in both
    assert '成績會偏樂觀' in both  # 專家照關係表或逐步迴歸挑的指標，挑的時候看過全部建模用批的化驗值
    # 九關更新 §3.1（E5；使用者 2026-11-10 要的一對一圖）：有了圖以後「看了才挑」會變成主要用法——提醒要提到一對一的圖，也要說照製程
    # 知識事先決定的不受影響（分析師做法第 5 步本來就要專家加意見）、準不準以第⑧關為準。推薦落在專家組時推薦句後面加一句（現有規則
    # 下推薦常落在這一組，會被當成系統背書）；推薦別組時不加
    assert '一對一的圖' in both and '照製程知識事先決定的不受影響' in both and '準不準以第⑧關為準' in both
    pick_me = _text(bw.scores_view({**state, 'groups': {**state['groups'], 'expert': expert},
                                    'recommend': {**rec, 'group': 'expert'}}))
    assert '推薦：專家（你調的）' in pick_me and bw.EXPERT_REC_NOTE in pick_me
    assert bw.EXPERT_REC_NOTE == '這一組是你調的，成績可能偏樂觀，請以第⑧關為準。'
    assert bw.EXPERT_REC_NOTE not in both and bw.EXPERT_REC_NOTE not in warn  # 推薦的是「全部」
    # AF5b 修正回合 F11（畫面走查 v2 建議 4）：「專家（上一次）」那一列看得到、卻不能採用（「推薦的三條」那格寫「—」）——要說為什麼、
    # 怎麼用它
    assert '專家（上一次）只當對照：不能直接採用、也不列入推薦；要用它，請把那些指標勾回來再按「重新評分」。' in both


SEG2_DAY = 25  # 「一對一看」兩段夾具：第②關框兩段、第 24 天 04:00 起是第 2 段（第 1～24 天的批在第 1 段、第 25 天起在第 2 段）


def _wiggle(d):
    """第 d 天那一批的小變動（−2.5～2.5，11 種）。"""
    return 0.5 * ((d * 37) % 11 - 5)


def _two_runs_p01(grid):
    """兩段夾具的製程：P01 在每一批的時窗（前一天 04:00 起 24 小時）是一個水準——第 1 段 10、第 2 段 40——加這一批的小變動（再加
    0.001 × d，兩批不同值）與一點雜訊。化驗值見測試：同一段裡 P01 高的批化驗值低（段內負相關），第 2 段整體高 10（全期正相關）。"""
    rng = np.random.default_rng(7)
    for d in range(1, GOLD_DAYS):
        rows = grid.index[fx.row_of(_local(d - 1)):fx.row_of(_local(d))]
        grid.loc[rows, 'P01'] = (40.0 if d >= SEG2_DAY else 10.0) + _wiggle(d) + 0.001 * d + 0.3 * rng.normal(size=len(rows))


def _g(v):
    """關係表那一格在畫面上的樣子（DataTable 照數字原樣顯示；−0 顯示成 0）。"""
    return '—' if v is None else format(0.0 if v == 0 else v, 'g')


def test_step7_pair_charts_tell_the_same_story_as_the_relation_table(gold_ws, monkeypatch):
    """WHY（九關更新 §3.1，E2、C3、F2；使用者 2026-11-10：一對一顯示化驗值和統計特徵）：圖和表對不上時人會信圖。關係表在框了兩段
    以上時是扣掉各段平均後算的；圖若只畫原值，段與段之間的高低差會讓圖和表的正負號相反（實算例：原值 +0.53、表 −0.89）。所以：只有
    一段時，散佈圖上全部的點、前半期那一色、後半期那一色各自重算等級相關，要等於表的全期、前半期、後半期；兩段以上、全期與段內方向
    相反的資料上，預設（扣掉各段平均後）全部的點重算要等於表的「全期扣各段平均後」，切到原值要等於「全期等級相關」、顏色換成第幾段
    並多一句「合起來的走向可能相反」；時間對照圖的上格一律畫原值、段與段之間與長空檔不連線；圖旁印的數字和表的那一列同一個來源、
    同樣位數。等級相關在這裡用 scipy 另算，不信實作。既有測試沒有覆蓋（新功能）。
    修正回合 2（R2-M1）WHY：時間圖上格的小標（完整的指標名）是 12 級字、約 15 像素高，貼在上格正上方；圖例要整個在它上面（圖例的
    底邊離上格頂端至少 18 像素，用像素算、不用圖高的比例），不然兩行字疊在一起（實測重疊 3～4.5 像素）。修正回合 3（RV2-S1）：圖例
    改成釘在整張圖的上緣，原因見 legend_above_title。"""
    q = gold_ws('一對一一段')
    tok, job, store = _ready(monkeypatch, q)
    stok = _select(monkeypatch, job, tok, store)[0]
    st = bw._SELECT[stok]
    rel = st['relation']
    assert rel['available'] and not rel['within'] and rel['n_segments'] == 1  # 前提
    rows = {r['column']: r for r in rel['rows']}
    table = {r['name']: r for r in _table(bw.relation_view(st)).data}
    seen = 0
    from dash import dcc

    def legend_above_title(fig):
        """修正回合 2（R2-M1）：圖例要整個在上格的小標（約 15 像素高、貼在上格頂端）上面。
        修正回合 3（RV2-S1）WHY：圖例改成釘在整張圖的上緣（yref container、y 1、yanchor top），上邊界放得下一列圖例（約 29 像素）
        加小標（約 15 像素）再留 8 像素。原本照圖區的高算位置（底邊在上格頂端之上 22 像素），視窗先縮到約 880 寬以下、圖例折成兩列，
        再拉寬變回一列時，plotly 仍用舊的上邊界放圖例，圖例整個壓在小標上、兩行字都讀不出來（畫面複驗實測重疊 16.2 像素，要換一次
        參數才恢復）。這個毛病要在瀏覽器改視窗大小才重現，單元測試重現不了，所以鎖寫法；原本鎖「(legend.y − 1) × 圖區的高 ≥ 18」的
        斷言跟著換掉——它鎖的正是會出這個毛病的寫法。"""
        lay = fig.layout
        assert lay.legend.yref == 'container' and lay.legend.y == 1 and lay.legend.yanchor == 'top', lay.legend
        assert lay.margin.t >= 29 + 15 + 8, lay.margin  # 一列圖例＋小標＋留白
    # 修正回合 1（V1-S2 (c)）WHY：下拉選項的字照第③、⑤關（名稱（描述，單位））、不在後面加任何標記——加「★可能有關」就是叫人照著
    # 化驗值挑指標（設計 §4 不做）
    src = bw.lab_source_for(q)
    options = _pair(stok, job, tok, store)['options']
    assert [o['label'] for o in options] == [bw.bo.param_label(o['value'], src.descriptions, src.units) for o in options]
    assert '主進料流量' in options[[o['value'] for o in options].index('P01')]['label']
    for o in options:
        for so in callback('_bw_pair_stats')(o['value'], stok)[0]:
            p = _pair(stok, job, tok, store, param=o['value'], stat=so['value'])
            col = f"{o['value']}__{so['value']}"
            row, cell = rows[col], table[bw._indicator_name(col)]
            assert p['mode_style'] == {'display': 'none'}, col
            time_fig, scatter = _graphs(p['view'])
            # 修正回合 1（V1-S2 (c)）WHY：設計明講不可以的三件事——工具列回來（框選、套索：這張圖不能被當成可以排除批的圖）、散佈圖
            # 多一條趨勢線（與直線的 R²）
            configs = [c.config for c in _walk(p['view']) if isinstance(c, dcc.Graph)]
            assert len(configs) == 2 and all(c['displayModeBar'] is False for c in configs), col
            assert scatter.data and all(tr.mode == 'markers' for tr in scatter.data), col
            # 修正回合 1（V3-S6 第 2 點）WHY：上格的縱軸標題用整個指標名時，那一格只有約 150 像素高，字往上凸出圖外、往下伸進下格；
            # 縱軸只寫「指標（單位）」，完整的名稱放上格的小標
            # 修正回合 2（R1-S2 (3)）：單位不能掉（_ready 的統計量是平均、標準差，都和原始讀值同單位；P01 的平均＝「指標（t/h）」）
            assert so['value'] in ('mean', 'std'), so  # 前提
            assert time_fig.layout.yaxis.title.text == f"指標（{src.units[o['value']]}）", time_fig.layout.yaxis.title.text
            assert [a.text for a in time_fig.layout.annotations] == [scatter.layout.xaxis.title.text], col  # 一段：散佈圖是原值
            legend_above_title(time_fig)
            pts = _marks(scatter)
            front = [m for m in pts if m[0].split('（')[0] == '前半期']
            back = [m for m in pts if m[0].split('（')[0] == '後半期']
            assert len(front) == rel['n_first'] and len(back) == rel['n_second'] == len(pts) - len(front), col
            assert _spearman(pts) == pytest.approx(row['rho'], abs=1e-9), col
            assert _spearman(front) == pytest.approx(row['rho_first'], abs=1e-9), col
            assert _spearman(back) == pytest.approx(row['rho_second'], abs=1e-9), col
            text = _text(p['view'])
            for label, key in (('全期等級相關', 'rho'), ('前半期', 'first'), ('後半期', 'second'), ('同向強度', 'strength')):
                assert f'{label} {_g(cell[key])}' in text, (col, label, text)
            assert f"前後期同向：{cell['stable']}" in text and '全期扣各段平均後' not in text, col
            # 修正回合 1（V1-S2 (d)）：圖旁第 3 行的提醒一定在；建模用的批不到 50 批（這裡 48 批）時第 1 行多一句（照整句比）
            assert rel['n'] < bw.GOLD_SUGGEST_MIN and f"只畫建模用的 {rel['n']} 批；驗證用的批不畫（留給第⑧關考試）。" + bw.PAIR_FEW in text
            assert bw.PAIR_WARN in text, col
            assert all(None not in tr.x for tr in time_fig.data if tr.mode == 'lines'), col  # 一段、沒有長空檔：一路連著
            seen += 1
    assert seen == len(rel['rows'])
    assert src.units['P01'] == 't/h' and 'P01__mean' in rows  # 前提：上面的迴圈比過 P01 的平均是「指標（t/h）」
    # 相隔 7 天以上（select_gap_days_warn）的兩批之間不連線：把後 2/3 的批往後挪 10 天
    data = bw.pair_data(stok, 'P01', 'mean', job, tok, store)
    t = pd.DatetimeIndex(data['times'])
    far = bw.pair_time_figure({**data, 'times': t.where(np.arange(len(t)) < len(t) // 3, t + pd.Timedelta(days=10))})
    assert [list(tr.x).count(None) for tr in far.data if tr.mode == 'lines'] == [1, 1]
    # 兩段、全期與段內方向相反
    utc = _bo().to_utc_iso
    two = {'modeling': [[utc('2025-01-01 00:00', TZ), utc(_local(SEG2_DAY - 1), TZ)],
                        [utc(_local(SEG2_DAY - 1), TZ), utc('2025-03-03 00:00', TZ)]], 'excluded': []}
    q2 = gold_ws('一對一兩段', [(60.0 if d >= SEG2_DAY else 50.0) - _wiggle(d) for d in range(GOLD_DAYS)], edit=_two_runs_p01)
    tok2, job2, store2 = _ready(monkeypatch, q2, boxes=two)
    stok2 = _select(monkeypatch, job2, tok2, store2)[0]
    st2 = bw._SELECT[stok2]
    rel2 = st2['relation']
    row = next(r for r in rel2['rows'] if r['column'] == 'P01__mean')
    assert rel2['within'] and rel2['available'] and row['rho'] > 0.3 and row['rho_demeaned'] < -0.3, row  # 前提：方向相反
    cell = next(r for r in _table(bw.relation_view(st2)).data if r['name'] == 'P01 的平均')
    p = _pair(stok2, job2, tok2, store2, param='P01', stat='mean')
    assert p['mode'] == 'demeaned' and p['mode_style'] != {'display': 'none'}  # 預設＝和關係表同一種看法
    time_fig, scatter = _graphs(p['view'])
    pts = _marks(scatter)
    assert _spearman(pts) == pytest.approx(row['rho_demeaned'], abs=1e-9)
    assert {n.split('（')[0] for n, _x, _y in pts} == {'前半期', '後半期'}
    assert '和這一段的平均差多少' in scatter.layout.xaxis.title.text and '和這一段的平均差多少' in scatter.layout.yaxis.title.text
    inp = bw.select_inputs(job2, tok2, store2)
    raw_x = inp['X'][:, inp['columns'].index('P01__mean')]
    assert sorted(y for _n, _x, y in _marks(time_fig, 'y')) == sorted(raw_x.tolist())  # 上格一律原值
    assert sorted(y for _n, _x, y in _marks(time_fig, 'y2')) == sorted(inp['y'].tolist())
    assert [list(tr.x).count(None) for tr in time_fig.data if tr.mode == 'lines'] == [1, 1]  # 兩段之間不連線
    # 修正回合 1（V1-S2 (a)(b)）WHY：每批一列的數字表與時間圖的點，是「一筆化驗值配它那一批的統計量」的另一種讀法；化驗值換成別的數、
    # 統計量整欄錯位、每個統計量都顯示同一欄、前後半標反、橫軸換成 UTC、點下面那條灰線畫錯值，畫面照樣「看起來對」，人就照錯的數字
    # 判斷。逐列對回第⑥關的取樣時間、夾具的化驗值、select_inputs 的每批統計量（只有建模用的批）
    vals2 = [(60.0 if d >= SEG2_DAY else 50.0) - _wiggle(d) for d in range(GOLD_DAYS)]
    day_of = {_local(d): d for d in range(GOLD_DAYS)}
    g2 = bw.gold_candidates(tok2)
    train2 = store2['split']['train_ids']
    stats = ('mean', 'std')  # _ready 的統計量
    assert {f'P01__{s}' for s in stats} <= {r['column'] for r in rel2['rows']}  # 前提：兩個都在關係表裡
    want = [{'time': g2['local_of'][sid], 'y': vals2[day_of[g2['local_of'][sid]]],
             'half': '前半期' if i < rel2['n_first'] else '後半期',
             'seg': '建模區間 1' if day_of[g2['local_of'][sid]] < SEG2_DAY else '建模區間 2',
             **{f's_{s}': float(inp['X'][i, inp['columns'].index(f'P01__{s}')]) for s in stats}}
            for i, sid in enumerate(train2)]
    shown = _table(p['view']).data
    assert len(shown) == len(want) == rel2['n'] and {w['seg'] for w in want} == {'建模區間 1', '建模區間 2'}
    for got, exp in zip(shown, want):
        assert set(got) == set(exp) and [got[k] for k in ('time', 'half', 'seg')] == [exp[k] for k in ('time', 'half', 'seg')], got
        assert [got[k] for k in ('y', 's_mean', 's_std')] == pytest.approx([exp[k] for k in ('y', 's_mean', 's_std')], rel=1e-5), got
    for axis, key in (('y', 's_mean'), ('y2', 'y')):
        assert sorted(x for _n, x, _y in _marks(time_fig, axis)) == [w['time'] for w in want], axis  # 當地取樣時間
        [line] = [tr for tr in time_fig.data if tr.mode == 'lines' and (tr.yaxis or 'y') == axis]
        drawn = [(x, y) for x, y in zip(line.x, line.y) if x is not None and y is not None]
        assert [x for x, _y in drawn] == [w['time'] for w in want], axis
        assert [y for _x, y in drawn] == pytest.approx([w[key] for w in want], rel=1e-9), axis  # 灰線＝同一批的值
    text = _text(p['view'])
    for label, key in (('全期等級相關', 'rho'), ('前半期（扣各段平均後）', 'first'), ('後半期（扣各段平均後）', 'second'),
                       ('全期扣各段平均後', 'demeaned'), ('同向強度', 'strength')):
        assert f'{label} {_g(cell[key])}' in text, (label, text)
    assert cell['sign'] == '負（全期方向相反）' and '全期方向相反' in text and '可能有關，還不是確定' in text
    assert bw.PAIR_MIXED not in text
    raw = _pair(stok2, job2, tok2, store2, param='P01', stat='mean', mode='raw')
    raw_time, raw_scatter = _graphs(raw['view'])
    rpts = _marks(raw_scatter)
    assert _spearman(rpts) == pytest.approx(row['rho'], abs=1e-9)
    assert {n.split('（')[0] for n, _x, _y in rpts} == {'建模區間 1', '建模區間 2'}  # 原值時顏色＝第幾段
    assert bw.PAIR_MIXED in _text(raw['view']) and raw_time.to_json() == time_fig.to_json()  # 時間圖不跟著切換
    # 修正回合 2（第一輪 V1 的 v32、v41、v42）WHY：滑過是使用者「看更多細項」的入口——看到哪一點怪，滑過去讀那一批的取樣時間、原值
    # 與在哪一段，再回第②關或第⑥關查。滑過的字寫成別一批的前後半與段、把「和這一段平均差」當成原值寫、把參數名拼進樣板（名稱裡的 %
    # 或大括號會被當成格式），圖照樣「看起來對」。樣板逐字比；照每批數字表的同一列核對第一批、中間一批、最後一批
    tmpl_top, tmpl_bot = '指標 %{y:.4g}｜%{customdata}<extra></extra>', '化驗值 %{y:.4g}<extra></extra>'
    tops = [tr for tr in time_fig.data if 'markers' in (tr.mode or '') and (tr.yaxis or 'y') == 'y']
    bots = [tr for tr in time_fig.data if 'markers' in (tr.mode or '') and tr.yaxis == 'y2']
    assert tops and bots and {tr.hovertemplate for tr in tops} == {tmpl_top}, [tr.hovertemplate for tr in tops]
    assert {tr.hovertemplate for tr in bots} == {tmpl_bot}, [tr.hovertemplate for tr in bots]
    tag_at = {x: c for tr in tops for x, c in zip(tr.x, tr.customdata)}
    picks = [want[0], want[len(want) // 2], want[-1]]
    assert len({(w['half'], w['seg']) for w in picks}) >= 2  # 前提：三批的前後半或段不全相同
    for w in picks:
        assert tag_at[w['time']] == f"{w['half']}｜{w['seg']}", (w, tag_at[w['time']])
    dev_tmpl = ('%{customdata[0]}<br>指標 %{customdata[1]:.4g}，和這一段平均差 %{customdata[2]:+.4g}<br>化驗值 %{customdata[3]:.4g}，'
                '和這一段平均差 %{customdata[4]:+.4g}<br>%{customdata[5]}<extra></extra>')
    raw_tmpl = '%{customdata[0]}<br>指標 %{customdata[1]:.4g}<br>化驗值 %{customdata[3]:.4g}<br>%{customdata[5]}<extra></extra>'
    for fig, tmpl in ((scatter, dev_tmpl), (raw_scatter, raw_tmpl)):
        assert fig.data and {tr.hovertemplate for tr in fig.data} == {tmpl}, [tr.hovertemplate for tr in fig.data]
        hover = {c[0]: c for tr in fig.data for c in tr.customdata}
        assert sorted(hover) == [w['time'] for w in want]  # 每一點滑過的第一行＝那一批的當地取樣時間
        # 修正回合 3（RV1-S1 (2)）WHY：滑過的數字要就是那一點畫的位置——預設（扣各段平均後）的點畫在「和這一段平均差」上，滑過的兩個差
        # 值是 customdata[2]、[4]；原值的點畫在原值上，是 [1]、[3]。兩個差值對調時，上面只核對原值的斷言照樣綠
        for tr in fig.data:
            for x, y, c in zip(tr.x, tr.y, tr.customdata):
                assert [x, y] == pytest.approx([c[2], c[4]] if fig is scatter else [c[1], c[3]]), c
        for w in picks:
            c = hover[w['time']]
            assert [c[1], c[3]] == pytest.approx([w['s_mean'], w['y']], rel=1e-5), (w, c)  # 指標與化驗值都是原值
            assert c[5] == f"{w['half']}｜{w['seg']}", (w, c)
    # 修正回合 1（V1-S3 第 1 點）WHY：收合說明原本在範圍後面寫「差約 N%」（全距除以平均）：平均接近 0 的指標印出「差約 15131%」，
    # 攝氏溫度這類零點是人定的單位時百分比也沒有意義。只寫原值的範圍
    centered = {**data, 'x': data['x'] - float(np.mean(data['x'])) + 1e-3}
    how = ' '.join(bw._pair_how(centered))
    lo, hi = float(np.min(centered['x'])), float(np.max(centered['x']))
    assert f'從 {lo:.4g} 到 {hi:.4g}' in how and '差約' not in how and '差不到' not in how and '%' not in how, how
    # 修正回合 1（V1-S1）WHY：建模用的批不到 10 批時判不出前後半，關係表只列「全期等級相關」（原值）、圖旁也只印這一個數；這時還
    # 顯示「扣掉各段平均後／原值」切換、預設畫扣平均後的值，圖和唯一印出來的數字對不上（實測：圖 0.429、圖旁 0.491），收合說明還講
    # 表裡沒有的「前半期、後半期各半自己扣平均」。框兩段、建模用 8 批：不顯示切換、散佈圖畫原值（全部的點重算＝全期等級相關）
    tiny2 = {'modeling': [[utc('2025-01-01 00:00', TZ), utc(_local(6), TZ)], [utc(_local(6), TZ), utc('2025-01-12 00:00', TZ)]],
             'excluded': []}
    ttok, tjob, tstore = _ready(monkeypatch, q, boxes=tiny2)
    tsel = _select(monkeypatch, tjob, ttok, tstore)[0]
    trel = bw._SELECT[tsel]['relation']
    assert trel['within'] and not trel['available'] and trel['n'] == 8, trel['n']  # 前提：兩段、判不出前後半
    tcells = {r['name']: r for r in _table(bw.relation_view(bw._SELECT[tsel])).data}
    for mode in (None, 'demeaned', 'raw'):  # None＝預設（填選項的 callback 給的）
        tp = _pair(tsel, tjob, ttok, tstore, mode=mode)
        trow = next(r for r in trel['rows'] if r['column'] == f"{tp['param']}__{tp['stat']}")
        assert tp['mode_style'] == {'display': 'none'}, mode
        ttime, tscatter = _graphs(tp['view'])
        # 修正回合 2（R2-M1）：不到 10 批時圖例只有「建模用（8 批）」一項，正好壓在小標正上方（實測重疊 4.5 像素）
        assert [t.name for t in ttime.data if t.showlegend] == ['建模用（8 批）'], mode
        legend_above_title(ttime)
        assert _spearman(_marks(tscatter)) == pytest.approx(trow['rho'], abs=1e-9), mode
        assert '和這一段的平均差多少' not in tscatter.layout.xaxis.title.text, mode
        ttext = _text(tp['view'])
        cell = tcells[bw._indicator_name(trow['column'])]
        assert f"關係表裡這一列：全期等級相關 {_g(cell['rho'])}。" in ttext and bw.PAIR_FEW_HALVES in ttext, ttext
        assert '各半自己扣平均' not in ttext and bw.PAIR_HOW_SEGS not in ttext and bw.PAIR_MIXED not in ttext, ttext


def test_step7_pair_reading_picks_one_of_six_sentences_from_the_table_row():
    """WHY（九關更新 §3.1 圖旁第 2 行；E1 查核者補的洞）：圖旁那一句判讀只讀關係表那一列、六種情況擇一，數字照表的位數。照只有四句的
    寫法，「前半期、後半期方向一樣，只是有一段太弱」的列（完全無關的資料裡約四成五）會被寫成「方向相反」，圖上兩種顏色卻是同一個
    方向——圖和字又對不上；判同向但沒有高過完全無關時的最高值的，不能寫成可能有關；批太少時只能印全期那個數。既有測試沒有覆蓋（新
    功能）。實作者擇定（偏離設計，見回報）：同向強度是 0、但前半期與後半期同號（是全期那一個方向不同）時，不寫「前半期和後半期的方向
    相反」，改寫實際的情況。"""
    base = {'column': 'P01__mean', 'n': 40, 'rho': 0.5, 'rho_first': 0.4, 'rho_second': 0.45, 'rho_demeaned': 0.3,
            'stable': True, 'strength': 0.3}
    rel = {'rows': [base], 'n': 40, 'n_first': 20, 'n_second': 20, 'n_segments': 1, 'within': False, 'available': True,
           'k': 1, 't0': 0.25, 'max_strength': 0.3, 'strong': ['P01__mean'], 'beats_t0': True, 'min_abs_rho': 0.2}
    words = {'strong': '可能有關，還不是確定', 'stable': '不能只憑這張圖當成有關', 'weak': '至少有一段的關係太弱',
             'opposite': '前半期和後半期的方向相反', 'missing': '有一段算不出等級相關', 'few': '判不出前後期是不是同向'}

    def said(row, r=rel, gap=None):
        text = bw.pair_verdict(row, r, gap)
        return [k for k, w in words.items() if w in text], text

    hits, text = said(base)
    assert hits == ['strong'] and '同向強度 0.3 高過完全無關時的最高值 0.25' in text and bw.REL_YES_ONE_SEG in text, text
    gap = {'days': 9.0, 'start': '2025-01-20 04:00', 'end': '2025-01-29 04:00', 'framed': False}
    assert bw.REL_YES_ONE_SEG not in said(base, gap=gap)[1]  # 有空檔提示時那句已經講了要分開框（同 relation_view）
    hits, text = said(base, {**rel, 'strong': [], 't0': 0.35})
    assert hits == ['stable'] and '同向強度 0.3 沒有高過完全無關時的最高值 0.35' in text and '可能有關' not in text, text
    weak = {**base, 'rho_first': 0.15, 'stable': False, 'strength': 0.15}
    hits, text = said(weak, {**rel, 'strong': []})
    assert hits == ['weak'] and '等級相關不到 0.2' in text and '相反' not in text, text  # 方向一樣但太弱≠方向相反
    hits, text = said({**base, 'rho_first': -0.4, 'stable': False, 'strength': 0.0}, {**rel, 'strong': []})
    assert hits == ['opposite'], text
    hits, text = said({**base, 'rho_demeaned': -0.3, 'stable': False, 'strength': 0.0}, {**rel, 'strong': []})
    assert hits == [] and '前半期、後半期方向一樣，但全期的方向和它們不同，不算前後期同向' in text, text
    # 修正回合 1（V1-S3 第 2 點）WHY：前半期或後半期的等級相關照畫面位數是 0 時，圖旁印「後半期 0」卻接「前半期和後半期的方向相反」
    # ——0 沒有方向，和同一行印的數字對不上（完全無關的亂數資料裡約 579／41,782 列，多半是同值多、批少的指標）
    zero = '前半期或後半期看不出方向（等級相關是 0），不算前後期同向。'
    for r2 in (0.0, 0.0004, -0.0004):
        hits, text = said({**base, 'rho_second': r2, 'stable': False, 'strength': 0.0}, {**rel, 'strong': []})
        assert hits == [] and zero in text and '相反' not in text and '方向一樣' not in text, (r2, text)
        assert '後半期 0、' in bw.pair_numbers({**base, 'rho_second': r2}, rel)  # 前提：畫面上印的就是 0
    hits, text = said({**base, 'rho_first': 0.0, 'rho_second': -0.45, 'stable': False, 'strength': 0.0}, {**rel, 'strong': []})
    assert hits == [] and zero in text, text
    # 修正回合 2（R1-S1＝R2-S1）WHY：畫面印的是 0，0 沒有方向。後端算出來的「0」常是浮點誤差的極小值（例如 1.7e-17），和另外兩個數
    # 同號時，後端的同向強度是極小的正數、不是 0——上面手填 strength 0 的列照不到這種列，畫面卻印「前半期 0」又接「前半期、後半期
    # 方向一樣，但…太弱」（後端關係表 279 列裡 75 列）。同向強度照後端的算式（fs._strength）算，不手填
    one_seg = {**rel, 'strong': []}
    three_seg = {**rel, 'strong': [], 'within': True, 'n_segments': 3}
    for r1, r2, rd, whole, r in ((1.7e-17, 0.552, 0.372, 0.372, one_seg), (-1e-17, -0.314, -0.182, -0.409, three_seg),
                                 (-0.0004, -0.314, -0.182, -0.409, three_seg)):
        strength = float(bw.fs._strength(np.array([r1]), np.array([r2]), np.array([rd]))[0])
        assert strength > 0 and not bw.fs._stable(np.array([r1]), np.array([r2]), np.array([rd]), 0.2)[0]  # 前提：後端給的列
        row = {**base, 'rho': whole, 'rho_first': r1, 'rho_second': r2, 'rho_demeaned': rd, 'stable': False, 'strength': strength}
        assert re.search('前半期(（扣各段平均後）)? 0、', bw.pair_numbers(row, r)), bw.pair_numbers(row, r)  # 前提：畫面印的是 0
        text = bw.pair_verdict(row, r)
        assert text == bw.PAIR_ZERO and '方向一樣' not in text and '相反' not in text, (r1, text)
    # 修正回合 3（RV1-S1 (3)(4)）WHY：「看不出方向」排在「太弱」「相反」前面，「什麼算 0」的邊界要緊：照畫面的位數（3 位）不是 0 的
    # （0.004、−0.004）照樣是太弱或相反，照 2 位判就會被說成「等級相關是 0」、和畫面印的 0.004 對不上；全期那個數是 0、前後半都有
    # 方向時，不能說「前半期或後半期看不出方向」
    for r1, expect in ((0.004, 'weak'), (-0.004, 'opposite')):
        strength = float(bw.fs._strength(np.array([r1]), np.array([0.3]), np.array([0.25]))[0])
        row = {**base, 'rho_first': r1, 'rho_second': 0.3, 'rho_demeaned': 0.25, 'stable': False, 'strength': strength}
        hits, text = said(row, one_seg)
        assert hits == [expect] and not text.startswith(bw.PAIR_ZERO), (r1, text)
    strength = float(bw.fs._strength(np.array([0.3]), np.array([0.25]), np.array([1e-17]))[0])
    row = {**base, 'rho_first': 0.3, 'rho_second': 0.25, 'rho_demeaned': 1e-17, 'stable': False, 'strength': strength}
    assert not bw.pair_verdict(row, three_seg).startswith(bw.PAIR_ZERO), bw.pair_verdict(row, three_seg)
    # 修正回合 1（V1-S2 (d)）：「可能有關」「沒高過」兩句與圖旁第 3 行的提醒照整句比（改一個字就可能把相關講成因果、或叫人隨意排除批）
    assert bw.PAIR_STRONG == '前後期同向，同向強度 {a} 高過完全無關時的最高值 {b}：可能有關，還不是確定，要和下面依時間的成績一起看。'
    assert bw.PAIR_STABLE == ('前後期同向，但同向強度 {a} 沒有高過完全無關時的最高值 {b}：完全無關的資料也常出現這麼像的圖，不能只憑'
                              '這張圖當成有關。')
    assert bw.PAIR_WARN == ('提醒：看圖挑出來的指標，這一關的成績會偏好看，準不準以第⑧關為準。離群的批請先查紀錄，查得到原因才回第⑥關'
                            '排除；只因為不合趨勢就排除，連無關的參數也會被排成有關。')
    assert bw.PAIR_FEW == '點少時巧合也會排成一條斜線，這張圖只能當參考。'
    hits, text = said({**base, 'rho_second': None, 'stable': False, 'strength': 0.0}, {**rel, 'strong': []})
    assert hits == ['missing'], text
    few = {**rel, 'available': False, 't0': None, 'strong': [], 'beats_t0': None}
    hits, text = said({**base, 'stable': False}, few)
    assert hits == ['few'] and '點少時巧合也會排成一條斜線' in text, text
    assert bw.pair_numbers(base, few) == '關係表裡這一列：全期等級相關 0.5。'
    assert bw.pair_numbers(base, rel) == ('關係表裡這一列：全期等級相關 0.5、前半期 0.4、後半期 0.45、前後期同向：是、同向強度 0.3，'
                                          '完全無關時最高 0.25。')
    # 兩段以上：數字照表的欄名、多「全期扣各段平均後」；表上那一列標「全期方向相反」時多一句同樣的白話
    flip = {**base, 'rho': 0.6, 'rho_first': -0.4, 'rho_second': -0.5, 'rho_demeaned': -0.45, 'strength': 0.4}
    within = {**rel, 'within': True, 'n_segments': 2}
    hits, text = said(flip, within)
    assert hits == ['strong'] and '全期方向相反' in text and bw.REL_YES_ONE_SEG not in text, text
    # 修正回合 1（第 15 點）：預設的散佈圖是扣各段平均後的，「只看全部的點」會被讀成那一張；寫明是原值的全部的點
    assert '只看原值的全部的點會把方向看反' in text and '只看全部的點' not in text, text
    assert '全期方向相反' not in said(base, within)[1]
    assert bw.pair_numbers(flip, within) == ('關係表裡這一列：全期等級相關 0.6、前半期（扣各段平均後） -0.4、後半期（扣各段平均後） -0.5、'
                                             '全期扣各段平均後 -0.45、前後期同向：是、同向強度 0.4，完全無關時最高 0.25。')
    assert bw.pair_numbers({**base, 'rho_demeaned': -0.0001}, within).count('全期扣各段平均後 0、') == 1  # 位數同表（3 位）


LINE_DAYS = 150   # 「像這條線」格點版：150 天、6 段操作點（每段 25 天）
LINE_SEG = 25
LINE_SEED = 0
LINE_PARAMS = ('P01', 'P02', 'P03', 'P05', 'P06', 'P07', 'P08', 'P09')  # 8 個參數（P04 在 process_grid 是斜坡，不用）


def _line_version(root, seed):
    """「像這條線」（設計 §4.1）的 10 分鐘格點版（自家資料版本，台灣時區）：8 個參數的水準（標準差 2）與化驗值的水準（標準差 1.5）
    每段（從當地 04:00 換段，和每批的時窗對齊）各自獨立抽——化驗值和參數完全無關；段內每天的參數偏移與化驗值各自是前後天相關
    0.66 的 AR(1)。每天 04:00 例行，第 d 天的化驗配第 d−1 天 04:00 起的那 24 小時。回 (q1, 第②關照 6 段操作期框的建模區間)。
    只有 3 個參數、水準標準差 1 時，模型認不太出是哪一段，交錯切的陷阱不明顯（本批用批層級模擬量 5 個種子，交錯 R² −0.01～0.39）；
    真實資料有 57 個參數（report.md:455），認得出段。"""
    rng = np.random.default_rng(seed)
    params = LINE_PARAMS
    grid = fx.process_grid(days=LINE_DAYS, start='2025-01-01', params=params, seed=seed)
    day = ((pd.to_datetime(grid['時間']) - pd.Timestamp('2025-01-01 04:00')) // pd.Timedelta(days=1)).clip(lower=0)
    day = day.to_numpy(dtype=int)
    n_seg = LINE_DAYS // LINE_SEG
    seg = np.minimum(day // LINE_SEG, n_seg - 1)
    level_x, level_y = rng.normal(scale=2.0, size=(n_seg, len(params))), rng.normal(scale=1.5, size=n_seg)
    daily_x, daily_y = fx.ar1(rng, LINE_DAYS, 0.66, (len(params),)), fx.ar1(rng, LINE_DAYS, 0.66)
    for j, p in enumerate(params):
        grid[p] = grid[p] + level_x[seg, j] + daily_x[day, j]
    days = list(range(1, LINE_DAYS))
    values = [float(level_y[min((d - 1) // LINE_SEG, n_seg - 1)] + daily_y[d - 1]) for d in days]
    grid, left = fx.place_lab(grid, fx.samples_at([_m(d) for d in days], values=values))
    assert left == []
    rec = fx.own_snapshot(root, grid, descriptions={'P01': '主進料流量'}, title='像這條線')[1]
    edges = [_bo().to_utc_iso((pd.Timestamp('2025-01-01 04:00') + pd.Timedelta(days=LINE_SEG * k)).strftime('%Y-%m-%d %H:%M'),
                              TZ) for k in range(n_seg + 1)]
    boxes = {'modeling': [[a, b] for a, b in zip(edges[:-1], edges[1:])], 'excluded': []}
    return bw.load_source(f"ws:{rec['id']}", 'L1', '純度'), boxes


def test_step7_on_line_like_data_warns_that_interleaved_scores_flatter_and_finds_no_stable_parameter(tmp_path,
                                                                                                     monkeypatch):
    """WHY（設計 §2.6、§4.2「依時間驗證＋基準＋交錯並列：這個功能存在的理由」；試用回報 report.md:457-484）：化驗值和參數都跟著
    操作點換段、彼此無關時（「像這條線」），交錯切看起來不錯、依時間 5 塊卻贏不了「前一批化驗值」——精靈第⑦關要把這件事寫在
    畫面上：「差很多：模型可能只認得是哪一段期間」；關係表要把第②關框的操作期當成「段」、扣掉各段平均再判穩定，結論寫「沒有任何
    參數比完全無關的資料更常被判穩定」；依月份分組用這份資料的時區分月。後端的統計性質由 tests/test_feature_select.py 的多種子
    測試負責（50 個種子）；這裡用一份格點資料確認精靈把段、月份接對，字也真的出現在畫面上。種子 0 是第一個試的種子、沒有挑：
    實作者量過種子 0～4 都通過（交錯切 R² 0.44～0.68、依時間 −0.28～0.19、依月份 −0.43～0.34、前一批化驗值 0.55～0.81；穩定
    0～1 個、完全無關時最多 1～3 個）。"""
    from health_index.deploy import workspace_datasets as wsd
    root = tmp_path / 'line'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()
    try:
        q, boxes = _line_version(root, LINE_SEED)
        tok, job, store = _ready(monkeypatch, q, params=LINE_PARAMS, boxes=boxes)
        stok, (prog, off, rel, sc, opts, value) = _select(monkeypatch, job, tok, store)
        st = bw._SELECT[stok]
        s, r = st['scores'], st['relation']
        n_train = len(store['split']['train_ids'])
        assert r['n'] == n_train and r['n_segments'] == len({int(k) for k in bw._CUT[tok]['batch_rows'].set_index(
            'sample_id').loc[store['split']['train_ids'], 'interval']})  # 段＝第②關框的建模區間
        assert r['n_segments'] >= 4 and s['month']['n_months'] >= 4  # 前提：建模用的批跨好幾段、好幾個月
        assert s['interleaved']['model']['r2'] > 0.3                                        # 交錯切看起來不錯
        assert s['time']['model']['rmse'] > 0.9 * s['time']['last_value']['rmse']          # 依時間：沒贏前一批化驗值 10%
        assert s['gap_warn'] is True and '差很多：模型可能只認得是哪一段期間' in _text(sc)
        # 期望值改變（AF5b，設計 §2.6「AF5b 擇定」第 2、3 點）：整體結論看最強的指標有沒有高過 T0；兩段以上時前後半各半自扣。結論句
        # 改成「目前資料不足以指出哪些參數決定品質」後一定接「這不代表參數都和品質無關」。系統另算的三組都預測不了，推薦的組照「都預測
        # 不了時」的規則選（K4），理由寫出來
        assert r['within'] is True and r['beats_t0'] is False and '目前資料不足以指出哪些參數決定品質' in _text(rel)
        assert '這不代表參數都和品質無關' in _text(rel)
        recd = st['recommend']
        # 期望值改變（F2，使用者 2026-11-18 裁決施工圖 specs/F2.md §12 第 1 題 (d)；§6 第 8 條）：都預測不了時預設改用成分迴歸，不再
        # 是 (c) 成立的組裡成績最好的；『讓下鑽能用』只在成分迴歸不能用時成立——原本的意思（都預測不了時照規則選、理由寫出來）改對
        # 「拿掉成分迴歸」的推薦守著。這份資料修訂者沒有算：成分迴歸算不出成績、或被 10 倍那一道擋下時這條會紅（不改成看情況的斷言）
        assert recd['group'] == 'pls' and recd['kind'] == 'pls_default' and bw.fs.PLS_DEFAULT_REASON in _text(sc), recd
        old = bw.fs.recommend({g: v for g, v in st['groups'].items() if g != 'pls'})
        assert old['kind'] == 'fallback' and '為了讓製程指標偏移檢查和下鑽能用' in old['reason'], old
        month = s['month']['model']['r2']
        assert f'{month:.2f}' in _text(sc)  # 依月份分組的成績寫在成績表上（只當對照）
    finally:
        wsd.clear_cache()


# ================================================================ AF6：第⑧關依時間驗證、第⑨關結果與保存模型（施工圖 W3b 第 2.1 版 §5）
# 設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版 §2.7、§2.8、§0.1 第 4 題；主代理擇定 Q1～Q7（W3b §1.4）。新 callback
# （_bw_validate、_bw_result_view、_bw_model_name）與新函式（validate_lab_model、process_flags、g2_status…）在未改的程式上不存在，
# 各條紅在「沒有這個 callback／函式」（StopIteration／AttributeError）；新模組 batch_avm.store 在測試裡用 importlib 取。
# 會按「驗證」的測試一律用 val_logs 把伺服器上的驗證紀錄換到 tmp_path/logs（W3b §5.0）。

@pytest.fixture
def val_logs(tmp_path, monkeypatch):
    """驗證紀錄隔離（W3b §5.0）：紀錄依資料累計、存在伺服器上；共用 conftest 的資料夾時，示範資料 tep_tp（名稱固定）的次數會跨
    測試累加。先載入 demo_app：它載入時 register 會把 VAL_LOG_DIR 設成 conftest 的資料夾，要在那之後才換（這條是第一個載入
    demo_app 的測試時，換了也會被蓋回去）。"""
    import frontend.demo_app  # noqa: F401
    folder = tmp_path / 'logs'
    monkeypatch.setattr(bw, 'VAL_LOG_DIR', str(folder))
    return folder


def _store():
    return importlib.import_module('health_index.batch_avm.store')


PRED_DAYS = 120


def _predictable_version(root, seed, *, related=True, tweak=None, tweak_lab=None, machine='L1', units=None, lab=None,
                         mode_column='模式'):
    """「可預測」（related=True）／「化驗值只跟自己前後相關」（related=False）的 10 分鐘格點版自家資料版本（台灣時區、每天 04:00
    例行，第 1～119 天各一筆）。參數 P01～P03（process_grid 的 params=('P01','P02','P03')）。P01 每個「化驗前 24 小時」（當地
    04:00 到隔天 04:00，day＝⌊(當地時間 − 04:00)／1 天⌋，照 _line_version）加一個 N(0, 1) 的偏移（rng.normal(size=PRED_DAYS)）。
    related=True：第 d 天的化驗值＝50 ＋ 2 ×（第 d−1 天 04:00 起那 24 小時 P01 的平均 − 10）＋ N(0, 0.5)；related=False：化驗值＝
    50 ＋ fx.ar1(rng, PRED_DAYS − 1, 0.9)（和參數無關）。回 (q1, rec)。撰寫者在 LabSource 層試過同一組式子 5 個種子（W3b §2.7）。

    AF7（施工圖 W3c §5.0、§6 第 7 條）加的可選參數，預設逐位不變：``tweak(grid)``＝化驗值算完、放化驗之前改格點（改名、某幾天某
    參數歸 0、某天起換產品、拿掉列；可以就地改、也可以回新的格點）；``tweak_lab(minutes, values)``＝改化驗的當地分鐘與數值（整體晚
    幾分鐘、四捨五入到幾位、只留前幾筆），回 (minutes, values)；``machine``＝機台（``fx.process_grid(machine=…)``）；``units``＝給了
    就照 ``fx.snapshot_mapping``＋``DataWorkspace`` 的三行自己建、把這幾欄的單位補上（``fx.UNITS`` 沒有 Q 開頭的鍵，不補是
    unitless）；``lab``＝化驗值欄的宣告（例如單位改 ppm）；``mode_column``＝None 時不上傳模式欄（``fx.own_snapshot`` 的同名參數）。"""
    rng = np.random.default_rng(seed)
    grid = fx.process_grid(days=PRED_DAYS, start='2025-01-01', params=('P01', 'P02', 'P03'), seed=seed, machine=machine)
    raw = ((pd.to_datetime(grid['時間']) - pd.Timestamp('2025-01-01 04:00')) // pd.Timedelta(days=1)).to_numpy(dtype=int)
    shift = rng.normal(size=PRED_DAYS)
    grid['P01'] = grid['P01'] + shift[np.clip(raw, 0, None)]
    days = list(range(1, PRED_DAYS))
    if related:
        p01 = grid['P01'].to_numpy(dtype=float)
        noise = rng.normal(scale=0.5, size=len(days))
        values = [50.0 + 2.0 * (float(p01[raw == d - 1].mean()) - 10.0) + float(e) for d, e in zip(days, noise)]
    else:
        values = [50.0 + float(v) for v in fx.ar1(rng, PRED_DAYS - 1, 0.9)]
    minutes = [_m(d) for d in days]
    if tweak is not None:
        changed = tweak(grid)
        grid = grid if changed is None else changed
    if tweak_lab is not None:
        minutes, values = tweak_lab(list(minutes), list(values))
    grid, left = fx.place_lab(grid, fx.samples_at(minutes, values=values))
    assert left == []
    title = f"{'可預測' if related else '只跟自己相關'} {seed}"
    descriptions = {k: v for k, v in {'P01': '主進料流量'}.items() if k in grid.columns}
    if units is None:
        rec = fx.own_snapshot(root, grid, lab=lab, descriptions=descriptions, title=title, mode_column=mode_column)[1]
    else:
        from health_index.deploy.data_workspace import DataWorkspace
        lab_decl = {'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'}} if lab is None else lab
        csv_frame = grid if mode_column else grid.drop(columns=['模式'], errors='ignore')
        mapping = fx.snapshot_mapping(csv_frame, lab=lab_decl, value_kind='time_weighted_average', mode_column=mode_column,
                                      descriptions=descriptions)
        mapping['units'] = {p: units.get(p, u) for p, u in mapping['units'].items()}
        workspace = DataWorkspace(root)
        up = workspace.upload(f'{title}.csv', csv_frame.to_csv(index=False).encode('utf-8'))
        rec = workspace.create_snapshot(up['id'], mapping, title=title)
    return bw.load_source(f"ws:{rec['id']}", machine, '純度'), rec


@pytest.fixture
def pred_root(tmp_path, monkeypatch):
    """「可預測」格點版用的資料夾（環境變數指到這次測試的資料夾，照 gold_ws）。"""
    from health_index.deploy import workspace_datasets as wsd
    root = tmp_path / 'pred'
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(root))
    wsd.clear_cache()
    yield root
    wsd.clear_cache()


def _modeled(monkeypatch, q, *, tok=None, params=('P01', 'P02', 'P03'), stats=('mean', 'std'), boxes=EMPTY,
             excluded=(), why=None):
    """照畫面走到第⑦關建好模型：切批（給了 tok 就沿用）、轉換、資料檢查並確認合格基準（排除 excluded）、「計算關係表與成績」、
    「建立模型」（勾選框評分過的那一組＝全部）。回 (切批, 轉換, 確認結果, 模型)。"""
    tok = _cut(q, _settings(q), list(params), boxes)[0] if tok is None else tok
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, list(params), list(stats), 0), 'done': True, 'error': None}
    store = _confirm(monkeypatch, tok, excluded, why)[0]
    stok, (_p, _o, _r, _s, _opts, value) = _select(monkeypatch, job, tok, store)
    model, msg = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, value)
    assert model in bw._MODELS, _text(msg)
    return tok, job, store, model


def _direct_model(monkeypatch, q, *, tok=None, params=('P01', 'P02', 'P03'), stats=('mean', 'std'), boxes=EMPTY,
                  excluded=(), why=None):
    """和 _modeled 一樣走到建好模型，只是第⑦關直接用 fit_from_job（第⑤關全部的指標）建、自己補上第⑦關交給第⑧關的介面
    （W3b §2.5 的 feature_select.selected／scores）：少等第⑦關的背景評分（T-W3b-12 要建 7 個模型）。"""
    tok = _cut(q, _settings(q), list(params), boxes)[0] if tok is None else tok
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, list(params), list(stats), 0), 'done': True, 'error': None}
    store = _confirm(monkeypatch, tok, excluded, why)[0]
    model = bw.fit_from_job(job, tok, [], gold=store)
    bw._MODEL_META[model]['feature_select'] = {'selected': list(bw._MODELS[model][1]), 'scores': None}
    return tok, job, store, model


def _validate(monkeypatch, model, tok, job, store, user='王小明'):
    """按第⑧關「驗證」（頁首目前使用者＝user）：回 (bw-score-token, 第⑧關的畫面)。"""
    _press(monkeypatch, 'bw-val-run')
    return callback('_bw_validate')(1, model, tok, job, store, user)


def _screen(q, tok, job, store, *, params=('P01', 'P02', 'P03'), stats=('mean', 'std'), boxes=EMPTY, line='L1',
            product='A', part='P-1', save_by='王小明', **changes):
    """第⑨關按「保存模型」時 _batch_finish 讀的元件值（照 batch_onboarding._ADVANCED 的順序；W3b §3.10）。"""
    from frontend import batch_onboarding as quick
    s = _settings(q)
    values = dict(dataset=q['source'], machine=q['machine'], item=q['item'], q1=q, cadence=s['cadence'],
                  extent=s['extent'], window=s['window'], delay=s['delay'], tol=s['tol'], perparam=s['perparam'],
                  intervals=boxes, params=list(params), stats=list(stats), cut=tok, job=job, gold=store, line=line,
                  product=product, part=part, save_by=save_by)
    values.update(changes)
    return [values[key] for key, _cid, _prop in quick._ADVANCED]


def _to_folder(monkeypatch, folder):
    """_batch_finish、_batch_history、_batch_open 綁的是 conftest 的暫存資料夾：照既有 save_analysis 的做法換成 folder。"""
    from frontend import batch_analysis as archive
    for name in ('save_lab_model', 'list_reports', 'read_report'):
        real = getattr(archive, name)
        monkeypatch.setattr(archive, name, lambda _folder, *a, _real=real, **k: _real(folder, *a, **k))


def _finish(monkeypatch, model, score, values, title=''):
    """頁尾「保存模型」（第⑨關，_batch_finish 精靈那一支）。"""
    from frontend import batch_onboarding as quick
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bw-next'))
    return callback('_batch_finish')(0, 1, None, '', 'tep_fleet', 'A', 20, [], '', 9, model, score, title, *values)


def _cards(view):
    """三張摘要卡（pg-channel）照順序。"""
    return [c for c in _walk(view) if str(getattr(c, 'className', '') or '').startswith('pg-channel ')]


def test_step8_validates_once_on_the_batches_after_the_split_without_recutting_or_refitting(gold_ws, monkeypatch,
                                                                                            val_logs):
    """T-W3b-10 WHY（設計 §2.5、§2.7「只考一次」）：第⑧關只能用分割點以後、建模完全沒用到的批考一次；拿瀏覽器送回的清單、重切
    （舊第⑧關配不到化驗值）、或驗證時重建模型，驗證批就可能混進建模、或考的不是存下來的那個模型。驗證期人工排除的批（框選 a 批、
    Gold b 批）要寫出來、寫占驗證期幾成。既有 test_lab_cut_feeds… 只測「接得上」；「不重切」只在這條測（W3b §6 第 4 條不重複）。"""
    lb, st = _lb(), _store()
    utc = _bo().to_utc_iso
    q = gold_ws('驗證一次')
    boxes = {'modeling': [], 'excluded': [[utc(_local(56, '00:00'), TZ), utc(_local(57, '00:00'), TZ)]]}
    tok, job, store, model = _modeled(monkeypatch, q, boxes=boxes, excluded=[_sid(55)], why={_sid(55): 'manual'})
    c = bw._CUT[tok]
    entry = bw._MODELS[model]
    n_golden = entry[0].n_golden_
    monkeypatch.setattr(bw, 'do_cut', lambda *a, **k: (_ for _ in ()).throw(AssertionError('第⑧關不得重切')))
    monkeypatch.setattr(bw, 'fit_batch_model',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('第⑧關不得重建模型')))
    vtok, res = bw.validate_lab_model(model, tok, job, store, by='王小明')
    assert res is bw._SCORES[vtok] and res['kind'] == 'lab_validation'
    logs = list(val_logs.glob('*.json'))                                     # 先記進伺服器上的驗證紀錄
    assert len(logs) == 1
    entries = json.loads(logs[0].read_text(encoding='utf-8'))['entries']
    assert len(entries) == 1 and entries[0]['by'] == '王小明' and entries[0]['id'] == res['_val_entry_id']
    split = lb.time_split(c, gold=store['gold'])                              # 伺服器重算的分割
    assert res['sample_ids'] == split['valid_ids'] and len(split['valid_ids']) == 10
    assert split['valid_side_box_excluded_ids'] == [_sid(56), _sid(57)] and split['valid_side_excluded_ids'] == [_sid(55)]
    forged = {**store, 'split': {**store['split'], 'valid_ids': store['split']['valid_ids'][:3]}}
    again = bw.validate_lab_model(model, tok, job, forged, by='王小明')[1]   # 瀏覽器送回的分割一律不讀
    assert again['sample_ids'] == res['sample_ids'] and again['holdout'] == res['holdout']
    m, cols, _gx, _gy = entry
    pos = [c['batch_ids'].index(s) for s in split['valid_ids']]
    X_valid = bw._JOBS[job]['xs'][cols].to_numpy(dtype=float)[pos]
    yhat = [b['yhat'] for b in bw.score_batches(m, X_valid)['batches']]
    assert [b['yhat'] for b in res['batches']] == yhat
    seq = bw.fs.holdout_sequence(c['batch_ids'], train_ids=split['train_ids'], dropped_ids=split['train_dropped_shared_ids'],
                                 valid_ids=split['valid_ids'], evaluated_ids=split['valid_ids'])
    y_seq = np.asarray(c['y'], dtype=float)[[c['batch_ids'].index(s) for s in seq['ids']]]
    assert res['holdout'] == bw.fs.holdout_skill(y_seq, seq['eval_idx'], seq['mean_idx'], yhat)
    assert _sid(55) not in seq['ids']                                         # Gold 排除的批不當基準
    assert bw._MODELS[model] is entry and entry[0].n_golden_ == n_golden      # 沒有重建模型
    vtok2, shown = _validate(monkeypatch, model, tok, job, store)
    assert vtok2 is not None, _text(shown)
    assert '驗證期人工排除 3 批（框選 2 批、Gold 1 批），占驗證期 13 批的 23%' in _text(shown)
    less = {**store, 'gold': [s for s in store['gold'] if s != split['valid_ids'][0]]}  # 確認結果少一個驗證批
    none_tok, stale = _validate(monkeypatch, model, tok, job, less)
    assert none_tok is None and _red(stale) and bw.MODEL_STALE_TEXT in _text(stale)
    none_tok, first = _validate(monkeypatch, None, tok, job, store)
    assert none_tok is None and bw.FIT_FIRST_TEXT in _text(first)
    assert len(st.read_validations(val_logs, res['log_key'])) == 3            # 擋下的兩次沒有記


def test_step8_call_site_keeps_the_boundary_batch_skips_batches_it_cannot_score_and_names_new_segments(gold_ws, monkeypatch,
                                                                                                   val_logs):
    """修正回合 F6 (a)(b)(e)（V1 S-3）WHY：第⑧關呼叫端的三條關鍵路徑原本只有函式的單元測試，精靈路徑上沒人測（V1 的變異 V39、V40、
    V19、V18 都存活）：
    (a) 每批 48 小時時，建模側最後一批和第一個驗證批共用製程列、沒拿去建模（W3b Q4 (a′)）。它要留在「前一批化驗值」的序列裡，
        否則第一個驗證批的「上一批」變成兩批前；全期平均只用建模用的批。原本所有精靈測試都是 24 小時批長，交界從來沒有被拿掉的批。
    (b) 驗證用的批有指標算不出來時（勾了「變異係數」、那一天 P03 整天是 0），跳過那一批、畫面寫出來，它的化驗值仍當下一批的「前一批
        化驗值」；不跳過時偵測器遇到空值會丟技術錯，整次驗證失敗（W3b §1.3 第 13 點）。
    (e) 框兩段、第二段的批全部是驗證用的批（建模資料裡沒有那一段）時，要寫出成績差是正常的（VALID_ONLY_TEXT）。"""
    lb = _lb()
    utc = _bo().to_utc_iso
    q = gold_ws('呼叫端')
    tok, job, store, model = _direct_model(monkeypatch, q, tok=_cut(q, _settings(q, window=48), ['P01', 'P02', 'P03'])[0])
    res = bw.validate_lab_model(model, tok, job, store, by='王小明')[1]       # (a)
    c = bw._CUT[tok]
    split = lb.time_split(c, gold=store['gold'])
    assert len(split['train_dropped_shared_ids']) == 1                        # 前提（V1 在可預測夾具上量過同樣是 1 批）
    shared = split['train_dropped_shared_ids'][0]
    order = res['holdout_ids']
    assert shared in order and order[order.index(shared) + 1] == split['valid_ids'][0]
    y_of = dict(zip(c['batch_ids'], np.asarray(c['y'], dtype=float)))
    mean_train = float(np.mean([y_of[s] for s in split['train_ids']]))
    assert y_of[shared] != pytest.approx(mean_train)                          # 前提：算進全期平均就抓得到
    assert res['holdout']['mean']['rmse'] == pytest.approx(float(np.sqrt(np.mean((np.array(res['y']) - mean_train) ** 2))))

    def p03_zero(grid):
        grid.loc[grid.index[fx.row_of(_local(51)):fx.row_of(_local(52))], 'P03'] = 0.0   # 第 52 天那一批的 24 小時
    q_cv = gold_ws('變異係數', edit=p03_zero)                                   # (b)
    tok_cv, job_cv, store_cv, model_cv = _direct_model(monkeypatch, q_cv, stats=('mean', 'cv'))
    vtok_cv, shown_cv = _validate(monkeypatch, model_cv, tok_cv, job_cv, store_cv)
    assert vtok_cv is not None, _text(shown_cv)
    res_cv = bw._SCORES[vtok_cv]
    assert res_cv['skipped_nonfinite'] == [_sid(52)] and _sid(52) not in res_cv['sample_ids']
    assert _sid(52) in res_cv['holdout_ids'] and '驗證用的批裡有 1 批的指標算不出來' in _text(shown_cv)
    two = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-02-11 00:00', TZ)],      # (e) 第 1～40 天
                        [utc('2025-02-19 00:00', TZ), utc('2025-03-02 00:00', TZ)]],     #     第 50～59 天
           'excluded': []}
    tok2, job2, store2, model2 = _direct_model(monkeypatch, q, boxes=two)
    split2 = lb.time_split(bw._CUT[tok2], gold=store2['gold'])
    assert split2['valid_only_intervals'] == [1] and len(split2['valid_ids']) == 10     # 前提：第二段全是驗證用的批
    vtok2, shown2 = _validate(monkeypatch, model2, tok2, job2, store2)
    assert vtok2 is not None and bw.VALID_ONLY_TEXT in _text(shown2), _text(shown2)


def test_step8_shows_predictions_only_when_both_baselines_are_beaten_and_keeps_g1_in_engineering_details(
        pred_root, monkeypatch, val_logs):
    """T-W3b-11 WHY（設計 §2.7、§0.1 第 4 題、§4.2「第⑧關主畫面不含 G1」列）：「兩件事分開判」是這一關存在的理由：預測不了還顯示
    預測值，現場會照著錯的數字判斷；G1 未校準時放主畫面，會把誤報講成模型或製程的問題；K 折 CV+ 的理論底線在時間相依時不成立，
    不能寫（K6）；正常的驗證批常被標出時，警語要說出已知原因，不讓分析師去找不存在的製程問題（審查 B 必修 1）。種子 0 是 W3b
    指定的種子（NOT VERIFIED 第 2 點：實作者先量了種子 0～4，見 devlog）。既有測試沒有覆蓋。"""
    utc = _bo().to_utc_iso
    q_rel, _r1 = _predictable_version(pred_root, 0)
    q_ar, _r2 = _predictable_version(pred_root, 0, related=False)
    short = {'modeling': [[utc('2025-01-01 00:00', TZ), utc('2025-02-15 00:00', TZ)]], 'excluded': []}
    views = {}
    for name, q, boxes in (('rel', q_rel, EMPTY), ('ar', q_ar, EMPTY), ('short', q_rel, short)):
        tok, job, store, model = _modeled(monkeypatch, q, boxes=boxes)
        vtok, shown = _validate(monkeypatch, model, tok, job, store)
        assert vtok is not None, (name, _text(shown))
        views[name] = (bw._SCORES[vtok], shown)
    rel, rel_view = views['rel']
    v = rel['holdout']['verdict']
    assert (v['status'], v['show_prediction'], v['do_g2']) == ('skill', True, True), rel['holdout']
    main = _outside_details(rel_view)
    # 期望值改變（AF7，施工圖 W3c §6 第 6 條）：畫面上審查頁叫「驗證」（設計 6c、B 建議修 12），指這一頁的字改寫「驗證其他資料」
    assert '結論：有預測力' in main and '之後驗證其他資料與即時會顯示預測值' in main and '可判斷' in main, main
    ar, ar_view = views['ar']
    assert ar['holdout']['verdict']['status'] in ('none', 'below_last') and not ar['holdout']['verdict']['show_prediction']
    assert '預測值：不顯示' in _outside_details(ar_view)
    sh, sh_view = views['short']
    assert sh['holdout']['verdict']['status'] == 'too_few' and sh['holdout']['n_valid'] == 8
    main_s = _outside_details(sh_view)
    assert '驗證批太少，不能判斷' in main_s and '不做——驗證批太少（可判斷 0／8 批）' in main_s, main_s
    for name, (res, view) in views.items():
        main = _outside_details(view)
        bad = [w for w in ('G1', 'Ŷ', 'GSI', 'leverage', 'CV+', 'T²', 'SPE', '誠實最壞覆蓋', '≥80%') if w in main]
        assert not bad, (name, bad)
        assert '時間前後相依時，這個範圍沒有理論保證' in main, name
        assert '化驗值本身有沒有偏（未校準，可能常誤報）' in _text(view), name
        # 實作者補（變異 M30 存活：G1 那一句整句搬到主畫面時，句子裡沒有「G1」兩個字，上面的詞表抓不到）：只在工程細節
        assert '化驗值本身有沒有偏' not in main, name
        vf = res['valid_flagged']
        assert vf['warn'] is (vf['frac'] > 0.2) and ('正常的驗證批也常被標出' in _text(view)) is vf['warn'], (name, vf)
    rec = bw.validation_record(rel, rel['_history'])
    calm = {**rel, 'valid_flagged': {**rel['valid_flagged'], 'frac': 0.1, 'warn': False}}
    assert '正常的驗證批也常被標出' not in _text(bw.validation_view(calm, rec))
    warned = {**rel, 'valid_flagged': {**rel['valid_flagged'], 'frac': 0.3, 'warn': True}}
    text = _text(bw.validation_view(warned, rec))
    # 期望值改變（P2-B1，施工圖 §6 第 3 條）：新算法兩項檢查的界限都改用留出，警語改寫成說出被標出的批大多來自哪一項與常見原因；
    # 意圖不變——警語要說出已知原因。歷史分析打開存好的模型時（saved=True）不寫「（第⑨關）」（FLAG_WARN_V2 的 {where}，審查 B 必修 2）
    assert '正常的驗證批也常被標出' in text and '輪流留出來算' in text and '只用建模用的批自己算' not in text
    assert '第⑨關' not in _text(bw.validation_view(warned, rec, saved=True))
    # 修正回合 F6 (c)、(d)（V1 S-3：V38、V20）：呼叫端的可信範圍寬度要除以「建模用的批」化驗值的標準差；第⑦關的兩個 R² 不能對調
    m, _cols, _gx, gy = bw._MODELS[rel['_model_tok']]
    width = float(np.mean([b['band_hi'] - b['band_lo'] for b in rel['batches']]))
    assert rel['coverage']['width_over_sd'] == pytest.approx(width / float(np.std(gy)))
    assert float(np.std(gy)) != pytest.approx(float(np.std(rel['y'])), rel=1e-3)       # 前提：兩個分母不同，換掉抓得到
    scores = bw._MODEL_META[rel['_model_tok']]['feature_select']['scores']
    assert rel['interleaved']['time_r2'] == scores['time']['model']['r2']
    assert rel['interleaved']['interleaved_r2'] == scores['interleaved']['model']['r2']
    assert scores['time']['model']['r2'] != scores['interleaved']['model']['r2']           # 前提：對調抓得到
    # 修正回合 F2（V2 必修 1）：這個模型 6 個指標、主成分留 5 個，殘差空間只剩 1 維，每個指標的 SPE 重建貢獻都一樣
    assert len(m.kept_idx_) - m.mspc_.k_ == 1                                                # 前提（V2 量過）
    spe_rows = [i for i, f in enumerate(rel['flags']) if f['spe']]
    assert spe_rows and all(bw.push_param(rel, i) == bw.PUSH_MULTI for i in spe_rows), spe_rows
    assert rel['rbc_clear'] == bw.rbc_clear(m, rel['_xstar']) == [False] * len(rel['sample_ids'])  # 第⑧關有算、有存


def test_step8_counts_settings_changed_after_seeing_validation_per_data_on_the_server(gold_ws, monkeypatch, val_logs,
                                                                                      tmp_path):
    """T-W3b-12 WHY（設計 §2.5、§2.8「驗證後改動」、§4.2 同名列；W3b Q6 (c)）：反覆看驗證結果再調設定，驗證就變成調參，成績會偏高；
    只看 time_split 的指紋會漏掉 Gold、統計量、指標的改動（W3a §4.8）；記在分頁或記憶體裡，開新分頁、程式重開就從 0 數，存進模型的
    紀錄會說得比它知道的多（審查 B 必修 5）；沒記到的驗證不能讓人看到成績；只記到保存那一刻的次數，審查頁會把它讀成「這個模型是改了
    4 次才得到的」，所以另記算到這次驗證為止的次數，試過幾組設定才是跟挑選偏差有關的數（審查 A、B 複核）。既有測試沒有覆蓋。"""
    st = _store()
    from frontend import batch_analysis as archive
    from health_index.deploy.filelock import LockBusy
    folder = tmp_path / 'batch_analyses'
    _to_folder(monkeypatch, folder)
    q = gold_ws('次數')

    def hist(vtok):
        return bw._SCORES[vtok]['_history']
    tok, job_a, gold_a, model_a = _direct_model(monkeypatch, q)                                  # A
    a_tok, a_view = _validate(monkeypatch, model_a, tok, job_a, gold_a, '王小明')
    a_id = bw._SCORES[a_tok]['_val_entry_id']
    assert hist(a_tok)['n_changes'] == 0 and hist(a_tok)['n_validations'] == 1
    assert '看過驗證成績後改設定：0 次（這份資料在這台伺服器上共驗證 1 次' in _text(a_view)
    _t, job_b, gold_b, model_b = _direct_model(monkeypatch, q, tok=tok, excluded=[_sid(10)],
                                               why={_sid(10): 'outlier'})                       # B：多排除一個建模用的批
    b_tok, _v = _validate(monkeypatch, model_b, tok, job_b, gold_b)
    assert hist(b_tok)['n_changes'] == 1 and hist(b_tok)['changes'][-1]['what'] == ['gold']
    _t, job_c, gold_c, model_c = _direct_model(monkeypatch, q, tok=tok, stats=('mean', 'std', 'max'))  # C：多勾「最大」
    c_tok, _v = _validate(monkeypatch, model_c, tok, job_c, gold_c)
    assert hist(c_tok)['n_changes'] == 2 and {'stats', 'features'} <= set(hist(c_tok)['changes'][-1]['what'])
    _t, job_d, gold_d, model_d = _direct_model(monkeypatch, q, tok=tok)                         # D：改回 A 的設定
    d_tok, _v = _validate(monkeypatch, model_d, tok, job_d, gold_d)
    assert hist(d_tok)['n_changes'] == 3
    e_tok, _v = _validate(monkeypatch, model_d, tok, job_d, gold_d, '李小華')                    # E：同一組設定再按一次
    assert hist(e_tok)['n_changes'] == 3 and hist(e_tok)['n_validations'] == 5
    e_id = bw._SCORES[e_tok]['_val_entry_id']
    _t, job_g, gold_g, model_g = _direct_model(monkeypatch, q, tok=tok, stats=('mean', 'std', 'max'))  # G：另一個分頁、C 的設定
    g_tok, _v = _validate(monkeypatch, model_g, tok, job_g, gold_g)
    assert hist(g_tok)['n_changes'] == 4
    saved = _finish(monkeypatch, model_d, e_tok, _screen(q, tok, job_d, gold_d))               # 用 E 的那次驗證保存
    assert saved[0] == 'analysis', saved
    val = archive.read_report(folder, saved[1])['validation']
    assert val['n_changes'] == 4 and val['n_changes_at_validation'] == 3 and val['n_settings'] == 3
    assert val['current']['id'] == e_id and val['current']['by'] == '李小華' and val['first_seen']['id'] == a_id
    assert val['n_validations'] == 6 and [c['what'] for c in val['changes_after_validation']][0] == ['gold']
    # 程式重開：記憶體裡的模型與驗證結果都不在了，紀錄在伺服器的磁碟上，接著數
    monkeypatch.setattr(bw, '_SCORES', bw._Lru(4, bw.SCORE_MISSING))
    monkeypatch.setattr(bw, '_MODEL_META', bw._Lru(20, bw.MODEL_MISSING))
    monkeypatch.setattr(bw, '_MODELS', bw._Lru(20, bw.MODEL_MISSING, on_evict=lambda key: bw._MODEL_META.pop(key, None)))
    _t, job_r, gold_r, model_r = _direct_model(monkeypatch, q, tok=tok)
    r_tok, r_view = _validate(monkeypatch, model_r, tok, job_r, gold_r)
    hr = hist(r_tok)
    assert (hr['n_changes'], hr['n_settings'], hr['n_validations']) == (5, 3, 7)
    text = _text(r_view)
    # 期望值改變（修正回合 2 R2-4，V2 建議 2）：這句拿掉外層括號、改成分句（原本括號裡又有「（Gold）」「（驗證 R² …）」「（台灣
    # 時間）」，套到兩三層）；意思不變
    assert ('看過驗證成績後改設定：5 次、試過 3 組不同設定。這份資料在這台伺服器上共驗證 7 次，誰驗證的都算；改了：'
            '第⑥關的合格基準（Gold）、第⑤關的統計量、第⑦關的指標；第一次看到的結論是「') in text, text
    assert '，王小明。看過成績再回頭改' in text and bw.LOG_SCOPE_DEMO not in text
    changes = next(s for s in _strings(r_view) if s.startswith('看過驗證成績後改設定：'))
    assert _paren_depth(changes) <= 1, changes
    # F：另一份資料版本（內容要不同：完全相同的檔與欄位設定，資料管理認得是同一個資料版本，次數接著數）
    q_f = gold_ws('另一份資料', values=[_gold_value(d) + 0.5 for d in range(GOLD_DAYS)])
    tok_f, job_f, gold_f, model_f = _direct_model(monkeypatch, q_f)
    f_tok, f_view = _validate(monkeypatch, model_f, tok_f, job_f, gold_f)
    assert hist(f_tok)['n_changes'] == 0 and '看過驗證成績後改設定：0 次（這份資料在這台伺服器上共驗證 1 次' in _text(f_view)
    entries = st.read_validations(val_logs, bw._SCORES[r_tok]['log_key'])
    assert len(entries) == 7 and all(e.get('by') for e in entries)                              # A 那一份仍是 7 筆
    assert len(list(val_logs.glob('*.json'))) == 2 and (tmp_path / 'logs.lock').exists()
    demo = bw.load_source('tep_tp', 'M0', 'Y')                                                  # 示範資料：名稱固定
    dtok = bw.do_lab_cut(demo, bw.settings_defaults(demo), EMPTY, ['xmeas01'])
    djob = next(bw._token)
    bw._JOBS[djob] = {**bw.convert_cells(dtok, ['xmeas01'], ['mean'], 0), 'done': True, 'error': None}
    dgold = bw.confirm_gold(dtok, [], {}, '示範', '王小明', bw.data_check(dtok, ['mean'])['reviewed'])
    dmodel = bw.fit_from_job(djob, dtok, [], gold=dgold)
    bw._MODEL_META[dmodel]['feature_select'] = {'selected': list(bw._MODELS[dmodel][1]), 'scores': None}
    d_tok2, d_view = _validate(monkeypatch, dmodel, dtok, djob, dgold)
    assert d_tok2 is not None and bw.LOG_SCOPE_DEMO in _text(d_view)
    assert bw.LOG_SCOPE_DEMO not in _outside_details(d_view)                                     # 只在工程細節
    keys = list(bw._SCORES)                                                                     # 紀錄寫不進去
    monkeypatch.setattr(st, 'append_validation', lambda *a, **k: (_ for _ in ()).throw(LockBusy('忙')))
    busy_tok, busy = _validate(monkeypatch, model_r, tok, job_r, gold_r)
    assert busy_tok is None and _red(busy) and '驗證紀錄寫不進去' in _text(busy) and list(bw._SCORES) == keys
    monkeypatch.setattr(bw, 'VAL_LOG_DIR', None)
    unset_tok, unset = _validate(monkeypatch, model_r, tok, job_r, gold_r)
    assert unset_tok is None and bw.VAL_LOG_UNSET_TEXT in _text(unset)


def test_step9_saves_a_versioned_model_that_recomputes_the_same_xstar_and_reopens(pred_root, monkeypatch, val_logs,
                                                                                  tmp_path):
    """T-W3b-13 WHY（設計 §4.2 第 2.0 列 AF3 更正「精靈第⑨關也能保存」、「照配方重算」列、§2.8 版本與身分）：配方漏記統計量、採用
    的指標或分割點，之後審查就算出不同的批或特徵；同一組標籤再存一次版本 +1、存過的不覆蓋；同一次驗證連按兩下不多一版，換了保存人
    才是新的一版（審查 A 建議 1）；簡易設定存的 v1 舊檔仍列得出來、標舊版（審查 A 必修 7 (c)）。既有測試沒有覆蓋（AF3 起精靈那一支
    一律擋下）。"""
    from frontend import batch_analysis as archive, batch_onboarding as quick
    rc = importlib.import_module('health_index.batch_avm.recipe')
    folder = tmp_path / 'batch_analyses'
    qm, qs = quick.run_demo()
    v1_id = archive.save_analysis(folder, qm, qs, '簡易設定那一份')                              # 資料夾裡先有一個 v1 檔
    _to_folder(monkeypatch, folder)
    q, _rec = _predictable_version(pred_root, 1)
    tok, job, store, model = _modeled(monkeypatch, q)
    vtok, shown = _validate(monkeypatch, model, tok, job, store)
    assert vtok is not None, _text(shown)
    res = bw._SCORES[vtok]
    name, auto = callback('_bw_model_name')(vtok, 'L1', 'A', 'P-1', '', None)
    assert name == auto and name.startswith('L1／A／P-1／純度／2025-01-02～'), name
    assert callback('_bw_model_name')(vtok, 'L1', 'A', 'P-2', '我自己取的名字', auto) == (no_update, no_update)
    values = _screen(q, tok, job, store)
    saved = _finish(monkeypatch, model, vtok, values, title=name)
    # 期望值改變（修正回合 F11、F12，V2 建議 5、6）：_batch_finish 多兩個輸出——存好時清掉歷史分析頁上一次的保存訊息（切過去時
    # 不先顯示上一次的），頁尾上方的 bw-navmsg 也清掉
    # 期望值改變（九關更新 §3.4，檢視 C10）：第⑨關的訊息（saved[3]，bw-finish-message）不再是空字串——再進精靈時落在第⑨關、「保存
    # 模型」還能按，不寫的話人不知道存過了沒、再按會不會多一版、要建新模型從哪裡開始；步驟不設回第①關（資料都還在）
    assert saved[0] == 'analysis' and saved[2] == '' and saved[4:] == ('', ''), saved
    # 期望值改變（修正回合 1，V2-M1）WHY：bw-finish-message 那一格的樣式固定是紅字（「保存未完成」靠它變紅）；存好的那句寫成純文字
    # 放進來，就是一行位置、顏色都和保存失敗一樣的紅字，人會以為沒存成功。成功那一句要帶自己的顏色，不能是純字串、不能套紅字
    assert not isinstance(saved[3], str) and not _red(saved[3]) and saved[3].style.get('color'), saved[3]
    assert 'red' not in str(saved[3].style.get('color')).lower(), saved[3].style
    # 修正回合 2（R1-S2 (4)）：上一行只擋得住寫成 red 的；換成紅色的色碼（例如 #b42332）也是紅字。照 workbench.css 的綠比
    assert saved[3].style == {'color': 'var(--green)'}, saved[3].style
    assert _text(saved[3]) == ('這次的結果已保存為模型 v1。再按一次不會多存；改了名稱或保存人再按，才會另存內容一樣的下一版。'
                               '要建新模型請回第①關重新選資料。'), saved[3]
    # 修正回合 1（V2-S1）WHY：「再按一次不會多存」是記在那一次驗證結果上的：回第⑧關再按一次「驗證」（模型沒換）就是新的驗證結果，
    # 這時再按「保存模型」會多存一版（下面 v3 那一段就是這樣）——驗證結果一換，這句要清掉，不能留著說反話
    assert _cleared_by('bw-score-token').get('bw-finish-message') == ''
    rid = saved[1]
    report = archive.read_report(folder, rid)
    assert (report['schema_version'], report['kind'], report['version']) == (2, 'batch_model', 1)
    assert {k: report['labels'][k] for k in ('line', 'product', 'part', 'item', 'name', 'created_by')} == dict(
        line='L1', product='A', part='P-1', item='純度', name=name, created_by='王小明')
    recipe = rc.recipe_from_dict(report['recipe'])
    c = bw._CUT[tok]
    split = _lb().time_split(c, gold=store['gold'])
    m, cols, gx, _gy = bw._MODELS[model]
    assert recipe.split == split and recipe.features['stats'] == ['mean', 'std'] and recipe.features['selected'] == cols
    assert recipe.gold['ids'] == store['gold'] and recipe.model['cv_fold_mode'] == 'time_block'
    assert recipe.model['alpha'] == m.config.cp_alpha and recipe.validation['n_changes'] == 0
    again = rc.apply_recipe(bw.lab_source_for(q), recipe)                                     # 照配方重算
    assert again['batch_ids'] == c['batch_ids']
    where = {s: i for i, s in enumerate(again['batch_ids'])}
    xs = again['xs'][recipe.features['selected']].to_numpy(dtype=float)
    np.testing.assert_array_equal(xs[[where[s] for s in split['train_ids']]], gx)
    restored = archive.load_analysis(folder, rid)
    np.testing.assert_array_equal(xs[[where[s] for s in res['sample_ids']]], restored['results']['_xstar'])
    rescored = bw.score_batches(restored['model'][0], restored['results']['_xstar'])
    assert [b['yhat'] for b in rescored['batches']] == [b['yhat'] for b in report['results']['batches']]
    again_saved = _finish(monkeypatch, model, vtok, values, title=name)
    assert again_saved[1] == rid and _text(again_saved[3]) == _text(saved[3])                # 連按兩下：同一份、訊息照舊寫 v1
    other = _finish(monkeypatch, model, vtok, _screen(q, tok, job, store, save_by='李小華'), title=name)
    assert other[1] != rid and archive.read_report(folder, other[1])['version'] == 2         # 換了保存人：新的一版
    assert _text(other[3]).startswith('這次的結果已保存為模型 v2。'), other[3]
    p2 = _finish(monkeypatch, model, vtok, _screen(q, tok, job, store, part='P-2'), title=name)
    assert p2[1] not in (rid, other[1]) and archive.read_report(folder, p2[1])['version'] == 1
    vtok2, _shown2 = _validate(monkeypatch, model, tok, job, store)
    v3 = _finish(monkeypatch, model, vtok2, values, title=name)
    assert archive.read_report(folder, v3[1])['version'] == 3
    options, value, message = callback('_batch_history')('analysis', v3[1], None)
    labels = {o['value']: o['label'] for o in options}
    # 期望值改變（AF7，施工圖 W3c §6 第 3、5 條）：清單與報告標題標計算方法（白話），模型版號寫「模型 v3」和「計算方法第 2 版」
    # 分開（「（v3）」容易和計算方法的版本混；主代理擇定 3）
    assert value == v3[1] and ' · 模型 v3 · ' in labels[v3[1]] and message.startswith(f'已保存模型 v3：{name}。'), message
    # 九關更新 §3.4（檢視 F10、C10）WHY：使用者要的是「訓練完接著測試資料」，存好之後這一頁沒有指到測試資料那一頁
    assert ('下一步：要拿這個模型測試別段時間或別條線的資料，按上面的「用已存模型驗證其他資料」，在 ① 確認選到的是這個模型。'
            in message), message
    assert labels[v1_id].endswith(' · ' + archive.LEGACY_TAG)
    view, error = callback('_batch_open')(v1_id)
    assert error == '' and archive.LEGACY_NOTE in _text(view)
    # 修正回合 F5（V1 S-2）＋F3（V2 必修 2）：從歷史分析打開存好的 v2 模型，要畫得出驗證結果；這一頁已經存好了，沒有「下一步」、
    # 也沒有第⑨關，不能叫人去第⑨關保存
    view3, error3 = callback('_batch_open')(v3[1])
    text3, main3 = _text(view3), _outside_details(view3)
    assert error3 == '' and '（模型 v3）' in text3 and '結論：' in main3 and '看過驗證成績後改設定' in main3, text3
    assert not [w for w in ('G1', 'Ŷ', 'GSI', 'leverage', 'CV+', 'T²', 'SPE') if w in main3], main3
    assert '下一步' not in text3 and '第⑨關' not in text3, text3
    # 九關更新 §3.4（檢視 A5、C9）WHY：配方記下了做法，但歷史分析只把整份配方印成 JSON、驗證頁 ① 只寫「製程參數 n 個」——指南 6.3 與
    # 試點清單 Q16 要使用者回答「那個參數在不在模型的指標裡」，只能翻 JSON 或回想第⑦關。兩處都要有一段白話「這個模型的做法」（只讀
    # 配方）；較早版本存的模型缺鍵時這一段不出現、其餘照舊打得開（不能因為多了這一段，舊模型就打不開）
    from frontend import batch_audit as bat
    rep3 = archive.read_report(folder, v3[1])
    rec3 = rep3['recipe']
    adopted = bw.GROUP_NAMES[rec3['selection']['adopted']]
    for view in (view3, bat.model_view(rep3)):
        shown = _outside_details(view)
        assert '這個模型的做法' in shown and '化驗前固定 24 小時' in shown and '統計量：平均、標準差' in shown, shown
        assert '例行間隔 24 小時，例行時刻前後 4 小時內算例行' in shown, shown  # 修正回合 1（V2-S2 (e)）：容許＝間隔的 1/6
        assert f'第⑦關採用「{adopted}」那一組，共 {len(cols)} 個指標：' in shown and bw._indicator_name(cols[0]) in shown, shown
        assert f"建模用 {rec3['model']['n_train']} 批、驗證用 {rec3['validation']['current']['n_valid']} 批" in shown, shown
        assert f"製程參數 {len(rec3['features']['params'])} 個" in shown
        method = [s for s in _strings(view) if s.startswith(('批的範圍：', '統計量：', '第⑦關採用', '建模區間'))]
        assert len(method) == 4 and all(_paren_depth(s) <= 1 for s in method), method
        assert not [w for w in ('G1', 'Ŷ', 'GSI', 'leverage', 'CV+', 'T²', 'SPE', '下一步', '第⑨關') if any(w in s for s in method)]
    old = json.loads(json.dumps(rep3))
    del old['recipe']['selection']['adopted']                                              # 較早版本存的：selection 沒有 adopted
    for view in (archive.model_report_view(old), bat.model_view(old)):
        assert '這個模型的做法' not in _text(view) and '化驗前固定' not in _text(view)
    assert '（模型 v3）' in _text(archive.model_report_view(old))                          # 其餘照舊
    many = json.loads(json.dumps(rec3))                                                    # 60 個參數時：只列前 10 個
    many['features']['selected'] = [f'P{i:02d}__mean' for i in range(60)]
    line = bw.method_lines(many)[2]
    assert 'P09 的平均' in line and 'P10 的平均' not in line and line.endswith('…等 60 個。'), line


def _rr(rmse, r2, n):
    return {'rmse': float(rmse), 'r2': r2, 'n': n}


def _entry(i, fp, *, status='skill', r2=0.9, by='王小明', r2_floor=None):
    # F1（施工圖 §6 第 8 條）：r2_floor 不是 None 時寫進那一筆（F1 之後存的驗證紀錄記著門檻）；預設逐位不變（＝F1 之前存的樣子）
    out = {'id': f'{i:032x}', 'at': f'2025-03-{i + 1:02d}T00:00:00+00:00', 'by': by, 'fingerprint': fp,
           'parts': {'split': 's', 'gold': [fp], 'stats': ['mean'], 'features': ['P01__mean']}, 'status': status,
           'n_valid': 6, 'min_r2': 0.5, 'model': _rr(0.3, r2, 6), 'last_value': _rr(1.0, -0.4, 6),
           'mean': _rr(1.5, -2.0, 6)}
    if r2_floor is not None:
        out['r2_floor'] = r2_floor
    return out


def _hand_res(n=6, *, status='skill', show=True, do_g2=True, few=False, residual=None, x_out=None, invalid=(),
              reduced=False, band=True, unused=0, entries=None, current=None, r2=0.9, r2_floor=None):
    """手組的第⑧關驗證結果（validate_lab_model 的鍵；W3b §3.6 的表）＋假的 _MODELS 項目（給偏離排行的建模用的批）。
    F1（施工圖 §6 第 8 條）加的可選參數，預設逐位不變：``r2``＝holdout.model.r2；``r2_floor``＝不是 None 時寫進 verdict（預設不寫＝
    F1 之前存的樣子）；status 是 level_only 時 beats_last＝beats_mean＝True（和結論的定義一致）；沒給 entries 時預設那一筆也用同一個
    r2、r2_floor（標題讀的驗證紀錄和結論用同一個 R² 與門檻）。"""
    ids = [f'純度@2025-03-{i + 1:02d}T20:00:00+00:00#0' for i in range(n)]
    local = [f'2025-03-{i + 2:02d} 04:00' for i in range(n)]
    y = [50.0 + i for i in range(n)]
    x_out = list(x_out or [False] * n)
    lev_bad, spe_bad = 'leverage' in invalid, 'spe' in invalid
    batches = [{'yhat': yi + 0.2, 'band_lo': yi - 1.0 if band else None, 'band_hi': yi + 1.0 if band else None,
                't2': 9.0 if xo else 1.0, 'spe': 0.5, 'gsi': 0.8, 't2_over': bool(xo), 'spe_over': False,
                'anomaly': bool(xo), 'yhat_reliable': not xo, 'rbc_top': None, 'leverage': 0.1, 'yhat_in_range': True,
                'g3_ad_alarm': False, 'g3_ad_top': None, 'g3_ad_reason': '域內'} for yi, xo in zip(y, x_out)]
    flags = [{'t2': bool(xo), 'spe': False, 'leverage': False, 'any': bool(xo), 'spe_valid': not spe_bad,
              'lev_valid': not lev_bad} for xo in x_out]
    lev_limit = 1.25 if lev_bad else 0.3
    both = status == 'level_only'
    verdict = {'status': status, 'show_prediction': show, 'do_g2': do_g2, 'beats_last': show or both,
               'beats_mean': do_g2 or both, 'few': few, 'margin': 0.1, 'min_r2': 0.5, 'valid_min': 10, 'valid_few': 20,
               'n_valid': n}
    if r2_floor is not None:
        verdict['r2_floor'] = r2_floor
    if residual is None:
        residual = ({'alarm': False, 'n_measured': n, 'n_off_domain': 0, 'null_kind': 'cv_oof'} if do_g2
                    else {'skipped': 'not_mean'})
    m = sum(x_out)
    g1 = {'alarm': False, 'n_measured': n, 'n_flagged': 0}
    res = {'kind': 'lab_validation', 'sample_ids': ids, 'sample_local': local, 'y': y, 'x_out': x_out,
           'y_out': [False] * n, 'flags': flags, 'batches': batches,
           'summary': {'t2_lim': 5.0, 'spe_lim': 1e-30 if spe_bad else 2.0, 'reduced': reduced,
                       'applicability': {'lev_limit': lev_limit, 'leverage_informative': not lev_bad}},
           'holdout': {'model': _rr(0.3, r2, n), 'last_value': _rr(1.0, -0.4, n), 'mean': _rr(1.5, -2.0, n),
                       'n_train': 40, 'n_valid': n, 'verdict': verdict},
           'coverage': {'available': band, 'k': n - 1 if band else None, 'n': n, 'frac': (n - 1) / n if band else None,
                        'mean_width': 2.0 if band else None, 'width_over_sd': 1.5 if band else None,
                        'reason': None if band else 'few'},
           'g1': g1, 'y_monitor': {'residual': residual, 'g1': g1}, 'holdout_ids': ids,
           'valid_flagged': {'n': m, 'n_valid': n, 'frac': m / n, 'ids': [s for s, xo in zip(ids, x_out) if xo],
                             'local': [t for t, xo in zip(local, x_out) if xo], 'warn': m / n > 0.2, 'warn_frac': 0.2,
                             'counted': [k for k in ('t2', 'spe', 'leverage') if k not in invalid],
                             'invalid': list(invalid), 'raw': {'t2': m, 'spe': 0, 'leverage': 0},
                             'leverage_informative': not lev_bad, 'lev_limit': lev_limit},
           'manual_excluded': {'box': [], 'gold': ['x'], 'n': 1, 'side': n + 1, 'frac': 1 / (n + 1)},
           'unused_after_modeling': {'m': unused, 'end_local': '2025-03-10 00:00' if unused else None},
           'interleaved': {'available': True, 'folds': 5, 'time_r2': 0.8, 'interleaved_r2': 0.85, 'gap_warn': False},
           'skipped_nonfinite': [], 'skipped_local': [], 'valid_only_all': False, 'fingerprint': 'f' * 64,
           'fingerprint_parts': {'split': 's', 'gold': ids, 'stats': ['mean'], 'features': ['P01__mean', 'P02__mean']},
           'log_key': ['ws-' + 'a' * 32 + '-m1', 'L1', '純度'], 'validated_at': '2025-03-20T00:00:00+00:00',
           'unit': '%', 'clock': '（當地時間）', 'tz': TZ, 'item': '純度', 'machine': 'L1', 'title': '手組',
           'train_span_local': ['2025-01-02', '2025-02-20'], 'n_train': 40,
           'model_info': {'mapping_kind': 'gpr', 'cv_fold_mode': 'time_block', 'cv_folds': 5 if band else None,
                          'reduced': reduced, 'n_features': 2, 'alpha': 0.1}}
    mt = next(bw._token)
    gx = np.array([[10.0 + 0.1 * i, 20.0 + 0.2 * (i % 3)] for i in range(40)])
    bw._MODELS[mt] = (None, ['P01__mean', 'P02__mean'], gx, np.arange(40.0))
    res.update(_model_tok=mt, _xstar=np.array([[10.0 + 3.0 * xo, 20.2] for xo in x_out]),
               _recipe={'features': {'descriptions': {}}}, rbc_clear=[False] * n)  # 修正回合 F2：預設都沒有明確的第一名
    entries = entries or [_entry(0, 'f' * 64, status=status, r2=r2, r2_floor=r2_floor)]
    current = current or entries[-1]['id']
    res['_val_entry_id'] = current
    res['_history'] = bw.validation_history(entries, current)
    return res


def test_step9_views_hide_what_the_validation_did_not_earn():
    """T-W3b-14 WHY（設計 §2.8、§2.9「收起與降級」；審查 B 必修 2、S16、建議、複核）：沒有證明能預測還顯示預測值、沒贏全期平均還做
    關係檢查、沒評到幾批還給綠燈，現場會被誤導；正常批少量被標出用紅色會讓人以為出事；技術詞要收進工程細節；印出的 R² 和「≥／<」
    要在同一側；化驗值前後相關時白化少判的批被說成「離建模資料」，會和卡 3 互相矛盾；主成分全保留時 T² 已經看得到指標之間的關係，
    卡上寫「這項檢查無效」等於把核心能力講反。既有 test_step7_views_pick_each_sentence_from_the_numbers 只測第⑦關。"""
    def card(res, k):
        return _cards(bw.lab_result_cards(res, bw.validation_record(res, res['_history'])))[k]
    hidden = _hand_res(status='none', show=False, do_g2=False)                                      # (a)
    assert '沒有預測力' in _text(card(hidden, 0)) and '預測值收起，這一半不看' in _text(card(hidden, 2))
    assert len(bw.lab_validation_figure(hidden).data) == 1
    shown = _hand_res()                                                                            # (b)
    names = {t.name for t in bw.lab_validation_figure(shown).data}
    assert '預測值' in names and '可信範圍' in names
    c2 = card(hidden, 1)                                                                           # (c)
    assert '不做' in _text(c2) and '可判斷 0／6 批' in _text(c2)
    cases = [({'alarm': False, 'n_measured': 0, 'n_off_domain': 6}, '資料不足', 'unknown', ['6 批的製程指標和建模資料差太多'],
              []),                                                                                 # (d)
             ({'alarm': False, 'n_measured': 3, 'n_off_domain': 0}, '資料不足', 'unknown', [], []),
             ({'alarm': True, 'n_measured': 3, 'n_off_domain': 0}, '資料不足', 'warning', ['已有偏移跡象'], []),
             ({'alarm': False, 'n_measured': 6, 'n_off_domain': 0}, '未觸發', 'healthy', ['可判斷 6／6 批'],
              ['其餘', '差太多', '前後相關'])]
    for residual, label, tone, have, lack in cases:
        k = card(_hand_res(residual={**residual, 'null_kind': 'cv_oof'}), 1)
        text = _text(k)
        assert label in text and k.className.split()[-1] == tone, (residual, text, k.className)
        assert all(w in text for w in have) and not any(w in text for w in lack), (residual, text)
        assert '離建模資料太遠' not in text and (tone != 'healthy' or residual['n_measured'] >= 5)
        small = _text(next(c for c in _walk(k) if type(c).__name__ == 'Small'))
        assert label not in small, (label, small)    # 修正回合 F14（V2 建議 8）：小字不再重寫一次大字的狀態
    assert '不做' not in _text(next(c for c in _walk(c2) if type(c).__name__ == 'Small'))
    # 修正回合 F3（V2 必修 2、建議 3）：「需確認」那句不叫人去第⑨關（第⑨關沒有逐批的殘差），改寫第一次告警在哪一批、化驗值比預測值
    # 偏高還是偏低。殘差監控收的是驗證用的批（同順序；離域的批是空值、留著位置），白化不位移，first_alarm_idx 就是第幾批
    up = card(_hand_res(residual={'alarm': True, 'n_measured': 6, 'n_off_domain': 0, 'first_alarm_idx': 2,
                                  'direction': 'up', 'null_kind': 'cv_oof'}), 1)
    assert '第一次告警在 2025-03-04 04:00 那批（化驗值比預測值偏高）' in _text(up) and '第⑨關' not in _text(up), _text(up)
    down = _hand_res(residual={'alarm': True, 'n_measured': 6, 'n_off_domain': 0, 'first_alarm_idx': 0,
                               'direction': 'down', 'null_kind': 'cv_oof'})
    assert '第一次告警在 2025-03-02 04:00 那批（化驗值比預測值偏低）' in bw.g2_status(down)['text']
    plain = bw.g2_status(_hand_res(residual={'alarm': True, 'n_measured': 6, 'n_off_domain': 0, 'null_kind': 'cv_oof'}))
    assert plain['label'] == '需確認' and '第一次告警' not in plain['text'] and '第⑨關' not in plain['text']
    # 修正回合 F4（V1 S-1，主代理擇定 (a)）：主成分全保留、SPE 的控制限是 0 時，殘差監控照它自己的域閘跳過「只有 SPE 超限」的批，
    # 卡 3 不算那一項；卡 2 要說這批是因為一項目前無效的檢查被跳過，不能說「製程指標和建模資料差太多」，兩卡的批數才兜得起來
    inv = _hand_res(invalid=('spe',), residual={'alarm': False, 'n_measured': 5, 'n_off_domain': 1, 'null_kind': 'cv_oof'})
    inv['batches'][2].update(spe_over=True, anomaly=True)
    k2, s2 = _text(card(inv, 1)), bw.g2_status(inv)
    assert '1 批只因一項目前無效的檢查被跳過，沒有判斷' in k2 and '製程指標和建模資料差太多' not in k2, k2
    assert 'SPE' not in k2 and 'T²' not in k2 and '可判斷 5／6 批' in k2
    assert s2['a'] + s2['off'] + s2['off_invalid'] + s2['other'] == s2['n'] == 6 and s2['off'] == 0
    assert '製程指標都在建模範圍內' in _text(card(inv, 2))                                      # 卡 3：0 批被標出
    # 修正回合 2 R2-2（V1 S-1：變異 N1）：SPE 的控制限大於 0（這項檢查有效）時，只有 SPE 超限、被殘差監控跳過的批，是製程指標真的
    # 和建模資料差太多，不是「只因一項目前無效的檢查」；拿掉 limit_is_zero 的判斷時兩種會混在一起
    real = _hand_res(residual={'alarm': False, 'n_measured': 5, 'n_off_domain': 1, 'null_kind': 'cv_oof'})
    real['batches'][2].update(spe_over=True, anomaly=True)
    k2r, s2r = _text(card(real, 1)), bw.g2_status(real)
    assert not bw.limit_is_zero(real['summary']['spe_lim'])                                    # 前提：SPE 那項有效
    assert '1 批的製程指標和建模資料差太多，殘差不可信' in k2r and '只因一項目前無效的檢查' not in k2r, k2r
    assert (s2r['off'], s2r['off_invalid']) == (1, 0)
    long = _hand_res(27, residual={'alarm': False, 'n_measured': 26, 'n_off_domain': 0, 'null_kind': 'cv_oof'})
    text = _text(card(long, 1))
    assert '1 批因為前後相關的修正要用到前一批，沒有判斷' in text and '製程指標和建模資料差太多' not in text
    assert '離建模資料太遠' not in text
    assert card(_hand_res(), 2).className.split()[-1] == 'healthy'                                 # (e)
    one = card(_hand_res(x_out=[True] + [False] * 5), 2)
    assert one.className.split()[-1] == 'warning'
    two = card(_hand_res(x_out=[True, True] + [False] * 4), 2)
    assert two.className.split()[-1] == 'alarm' and '超過 20%（暫定）' in _text(two)
    lev = _hand_res(invalid=('leverage',))                                                         # (f)
    c3 = card(lev, 2)
    assert '有效的檢查都在建模範圍內' in _text(c3) and c3.className.split()[-1] != 'healthy'
    assert '「離建模資料太遠」這項檢查無效，不算進批數' in _text(c3)
    lev_view = _text(bw.lab_result_cards(lev, bw.validation_record(lev, lev['_history'])))
    # 期望值改變（修正回合 F14，V2 建議 8）：工程細節不再括號套括號，原因改成分句；意思不變
    assert 'leverage（離建模資料太遠）這項檢查目前無效，不算進批數：界限 1.25 大於 1，指標數接近或超過建模用的批數。' in lev_view
    spe = _hand_res(invalid=('spe',))
    c3s = card(spe, 2)
    assert '製程指標都在建模範圍內' in _text(c3s) and c3s.className.split()[-1] == 'healthy'
    assert '指標之間的關係' not in _text(c3s) and '無效' not in _text(c3s)
    spe_view = bw.lab_result_cards(spe, bw.validation_record(spe, spe['_history']))
    assert '已含在 T² 那一項' in _text(spe_view)
    vf_all = {**spe['valid_flagged'], 'lev_limit': 1.25}                # 修正回合 F14：括號不套括號
    flag_tech = bw.FLAG_TECH.format(checks='、'.join(bw.CHECK_NAMES.values()), times='—')
    for line in (bw._invalid_line('spe', vf_all), bw._invalid_line('leverage', vf_all), flag_tech):
        assert _paren_depth(line) <= 1, line
    spe_tech = [s for s in _strings(bw.lab_batch_detail(spe, 0)) if s.startswith(('SPE ', 'leverage '))]
    assert len(spe_tech) == 2 and all(_paren_depth(s) <= 1 for s in spe_tech), spe_tech
    for res in (shown, hidden, lev, spe):
        main = _outside_details(bw.lab_result_cards(res, bw.validation_record(res, res['_history'])))
        main += _outside_details(bw.lab_batch_detail(res, 0))
        assert not [w for w in ('GSI', 'leverage', 'Ŷ', 'CP-band', 'T²', 'SPE') if w in main], main
    detail = bw.lab_batch_detail(hidden, 0)
    # 期望值改變（修正回合 F14，V2 建議 8）：「不顯示（兩個最簡單的猜法都沒有明顯贏過（贏＝…））」括號套括號，理由改用破折號接
    pred = next(s for s in _strings(detail) if s.startswith('不顯示'))
    assert pred == '不顯示——兩個最簡單的猜法都沒有明顯贏過（贏＝誤差至少小 10%，暫定）' and _paren_depth(pred) == 1, pred
    assert '沒有證明能預測，只供核對' in _text(detail)
    assert 'P01 的平均' in _text(detail) and '幾個標準差' in _text(detail)
    flagged = _hand_res(x_out=[False, True] + [False] * 4)                                         # (g)
    stok = next(bw._token)
    bw._SCORES[stok] = flagged
    options, first = callback('_inspection_choices')(stok)
    assert options[0]['label'] == '2025-03-02 04:00｜化驗值 50' and first == 1
    assert '需要確認' in options[1]['label'] and '需要確認' not in options[0]['label']
    old = bw.result_summary(dict(batches=[dict(anomaly=False, g3_ad_alarm=False, gsi=.9)],        # (h) Q1 (a)
                                 summary=dict(cv_available=False),
                                 y_monitor={'g1': {'alarm': True, 'n_measured': 5}, 'residual': None}))
    grid = next(c for c in _walk(old) if getattr(c, 'className', None) == 'pg-channel-grid')
    tech = next(c for c in _walk(old) if type(c).__name__ == 'Details')
    assert 'G1' not in _text(grid) and '未校準' in _text(tech) and '化驗值本身有沒有偏' in _text(tech)
    vt = bw.verdict_title                                                                          # (i)
    assert vt({'status': 'some_skill', 'model': {'r2': 0.4996}, 'min_r2': 0.5}).endswith('（驗證 R² 0.49，< 0.5）')
    assert vt({'status': 'skill', 'model': {'r2': 0.5}, 'min_r2': 0.5}).endswith('（驗證 R² 0.50，≥ 0.5）')
    assert vt({'status': 'some_skill', 'model': {'r2': 0.55}, 'min_r2': 0.6}).endswith('< 0.6）')
    assert vt({'status': 'below_last', 'model': {'r2': 0.2}, 'min_r2': 0.5}) == '預測沒有明顯贏過上一批化驗值'
    fps = ['1' * 64, '2' * 64, '3' * 64, '4' * 64, '5' * 64]                                       # (j)
    entries = [_entry(i, fp, status='below_mean', r2=0.2) for i, fp in enumerate(fps)]
    hist = _hand_res(status='below_mean', show=False, do_g2=False, few=True, unused=3, reduced=True, entries=entries,
                     current=entries[3]['id'])
    text = _text(bw.validation_view(hist, bw.validation_record(hist, hist['_history'])))
    assert '比上一批化驗值好，但沒有明顯贏過全期平均' in text and '批數少，結論只能當參考' in text and '通常是負的' in text
    assert bw.COVER_HIDDEN in text and '1.5 倍' in text and '占驗證期' in text
    assert '之後還有 3 筆例行化驗沒有用' in text and '這個模型驗證當下是 3 次；到保存時共 4 次' in text
    assert '試過 5 組不同設定' in text and 'SPE 只在保留下來的方向上算' in text
    # 修正回合 2 R2-4：「看過驗證成績後改設定」這句（接在後面的「驗證當下是 3 次…」也在同一句裡）全形括號最多一層
    changes = next(s for s in _strings(bw.validation_view(hist, bw.validation_record(hist, hist['_history'])))
                   if s.startswith('看過驗證成績後改設定：'))
    assert '這個模型驗證當下是 3 次' in changes and _paren_depth(changes) <= 1, changes
    # 修正回合 F3（V2 必修 2）：歷史分析打開存好的模型時（saved=True）這一頁沒有「下一步」也沒有第⑨關：不印 NEXT_TEXT，「先看是
    # 哪幾批」也不指第⑨關；第⑧關（saved=False）照舊
    warn = _hand_res(x_out=[True, True] + [False] * 4)
    rec_w = bw.validation_record(warn, warn['_history'])
    live, kept = _text(bw.validation_view(warn, rec_w)), _text(bw.validation_view(warn, rec_w, saved=True))
    assert bw.NEXT_TEXT in live and '先看是哪幾批（第⑨關）' in live
    assert '下一步' not in kept and '第⑨關' not in kept and '正常的驗證批也常被標出' in kept, kept


def _strings(node) -> list:
    """畫面上每一段字（每個元件自己的字；摺起來的也算）。"""
    return [c.children for c in _walk(node) if isinstance(getattr(c, 'children', None), str)]


def _paren_depth(text: str) -> int:
    """全形括號最多套幾層（修正回合 F14：括號不套括號）。"""
    depth = best = 0
    for ch in text:
        if ch == '（':
            depth += 1
            best = max(best, depth)
        elif ch == '）':
            depth -= 1
    return best


def test_step8_counts_only_valid_process_checks_not_g1_or_prediction_range(gold_ws, monkeypatch, val_logs):
    """T-W3b-15 WHY（審查 B 必修 1；設計 §2.9 第 6 點「無效時寫無效」）：「正常的驗證批被標出」把程式自己判定無效的檢查、未校準
    的 G1、預測值超出範圍也算進去時，現場規模下正常批 99%～100% 被標，分析師會去找不存在的製程問題。既有測試沒有覆蓋。"""
    pf = bw.process_flags
    base = {'t2_over': False, 'spe_over': False, 'leverage': 0.1, 'yhat_in_range': True, 'g3_ad_alarm': False}
    good = {'spe_lim': 3.0, 'applicability': {'lev_limit': 1.5, 'leverage_informative': True}}
    bad_lev = {'spe_lim': 3.0, 'applicability': {'lev_limit': 1.5, 'leverage_informative': False}}
    assert pf({**base, 'leverage': 1.6}, bad_lev)['any'] is False                                # (a)
    assert pf({**base, 'leverage': 1.6}, good)['any'] is True and pf({**base, 'leverage': 1.6}, good)['leverage'] is True
    zero = pf({**base, 'spe_over': True}, {**good, 'spe_lim': 1e-29})
    assert zero['spe'] is False and zero['spe_valid'] is False and zero['any'] is False
    assert pf({**base, 'spe_over': True}, good)['spe'] is True
    assert pf({**base, 't2_over': True}, bad_lev)['any'] is True
    assert pf({**base, 'yhat_in_range': False, 'g3_ad_alarm': True}, good)['any'] is False
    q = gold_ws('只算有效的檢查')                                                                 # (b)
    tok, job, store, model = _direct_model(monkeypatch, q)
    real = bw.score_batches

    def fixed(m, X):
        out = real(m, X)
        for i, b in enumerate(out['batches']):
            # 期望值不變（P2-B1，施工圖 §3.6 第 4 點）：原始旗標的 leverage 改數每批的 leverage_over（PLS 是兩個 leverage 的聯集，
            # 一個 leverage > lev_limit 表達不了）；夾具把當成超限的那幾批的 leverage_over 一起設成真（leverage 照舊 1.6）
            b.update(t2_over=i % 4 == 0, spe_over=False, anomaly=i % 4 == 0, leverage=1.6 if i % 4 == 1 else 0.1,
                     leverage_over=i % 4 == 1,
                     yhat_in_range=i % 4 != 2, g3_ad_alarm=i % 4 == 2, g3_ad_top='P01' if i % 4 == 2 else None,
                     rbc_top=None, band_lo=None, band_hi=None, yhat=0.0)
        out['summary'] = {**out['summary'], 'spe_lim': 1.0,
                          'applicability': {**(out['summary']['applicability'] or {}), 'lev_limit': 1.5,
                                            'leverage_informative': False}}
        return out

    class _AllG1:
        def __init__(self, *a, **k):
            pass

        def fit(self, y):
            return self

        def score(self, y):
            n = len(y)
            return {'points': [{'g1_alarm': True} for _ in range(n)], 'channel': 'G1',
                    'summary': {'alarm': True, 'n_measured': n, 'first_alarm_idx': 0, 'onset_idx': 0, 'direction': 'up',
                                'note': ''}}
    monkeypatch.setattr(bw, 'score_batches', fixed)
    monkeypatch.setattr(bw, 'YHistoryMonitor', _AllG1)
    _vtok, res = bw.validate_lab_model(model, tok, job, store, by='王小明')
    n = len(res['sample_ids'])
    want = [i % 4 == 0 for i in range(n)]
    vf = res['valid_flagged']
    assert n >= 8 and res['x_out'] == want and vf['n'] == sum(want)
    assert vf['invalid'] == ['leverage'] and vf['counted'] == ['t2', 'spe']
    assert vf['raw']['leverage'] == sum(i % 4 == 1 for i in range(n)) and vf['raw']['t2'] == sum(want)
    assert res['g1']['n_flagged'] == n                                                           # G1 照算，只是不算進批數


def test_save_failures_say_what_happened_and_what_to_do(gold_ws, monkeypatch, val_logs, tmp_path):
    """T-W3b-17 WHY（審查 A 建議 11、必修 3、第 2.1 版複核）：「有人在存」「剛好讀不到」「紀錄不見了」要做的事不同，訊息要分開說；
    一直讀不到的檔要附檔名，工程師才找得到；簡易設定改在資料夾鎖裡寫之後多了「等鎖」這條路（W3b §9 例外第 3 項），訊息不能變成
    「。。」。既有測試沒有覆蓋。"""
    st = _store()
    from frontend import batch_analysis as archive, batch_onboarding as quick
    from health_index.deploy.filelock import LockBusy
    folder = tmp_path / 'batch_analyses'
    _to_folder(monkeypatch, folder)
    q = gold_ws('保存失敗')
    tok, job, store, model = _direct_model(monkeypatch, q)
    vtok, _shown = _validate(monkeypatch, model, tok, job, store)
    values = _screen(q, tok, job, store)
    snap = quick.advanced_snapshot(values)
    real_save = st.save_model
    monkeypatch.setattr(st, 'save_model', lambda *a, **k: (_ for _ in ()).throw(LockBusy('忙')))         # (a)
    with pytest.raises(ValueError) as e:
        archive.save_lab_model(folder, model, vtok, snap, title='', log_dir=bw.VAL_LOG_DIR)
    assert str(e.value) == archive.SAVE_BUSY_TEXT
    busy = _finish(monkeypatch, model, vtok, values)
    assert busy[3] == '保存未完成：另一個人正在保存或驗證，請稍後再按一次保存。結果仍保留在此頁，可修正後重試。'
    # 修正回合 1（V2-M1）：保存失敗那一支照舊是純字串，靠 bw-finish-message 那一格的樣式變紅（成功那句才帶自己的顏色）
    finish_box = next(c for c in _walk(bw.layout()) if getattr(c, 'id', None) == 'bw-finish-message')
    assert isinstance(busy[3], str) and finish_box.className == 'pg-inline-feedback'
    # 修正回合 F12（V2 建議 6）：頁尾是固定的，捲到下面按「保存模型」時看不到上方的紅字，像按了沒反應；同一句也寫進頁尾上方的
    # bw-navmsg（不出現「。。」）；歷史分析頁的保存訊息不動
    assert busy[5] == busy[3] and busy[4] is no_update and busy[:3] == (no_update,) * 3
    monkeypatch.setattr(st, 'save_model', lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, '拒絕存取', 'x.zip')))
    failed = _finish(monkeypatch, model, vtok, values)                                                    # (b)
    msg = failed[3]
    assert '剛好讀不到已存的檔案（x.zip）' in msg and '請再按一次保存' in msg and '。。' not in msg, msg
    assert failed[5] == msg
    monkeypatch.setattr(st, 'save_model', real_save)
    for p in val_logs.glob('*.json'):                                                                     # (c)
        p.unlink()
    with pytest.raises(ValueError) as e:
        archive.save_lab_model(folder, model, vtok, snap, title='', log_dir=bw.VAL_LOG_DIR)
    assert str(e.value) == archive.VAL_LOG_STALE_TEXT
    assert archive.VAL_LOG_STALE_TEXT.rstrip('。') in _finish(monkeypatch, model, vtok, values)[3]
    assert not folder.exists() or not list(folder.glob('*.zip'))
    qm, qs = quick.run_demo()                                                                             # (d)
    monkeypatch.setattr(archive, 'file_lock', lambda *a, **k: (_ for _ in ()).throw(LockBusy('忙')))
    monkeypatch.setattr(quick, 'ctx', SimpleNamespace(triggered_id='bq-save'))
    result = dict(model=qm, score=qs, settings=['tep_fleet', 'A', 20], demo=True, confirmed=[], note='')
    out = callback('_batch_finish')(1, 0, result, '簡易', 'tep_fleet', 'A', 20, [], '', 1, None, None, '',
                                    *[None] * len(quick._ADVANCED_STATES))
    assert out[2] == ('保存未完成：另一個人正在保存或驗證，請稍後再按一次保存。結果仍保留在此頁，可修正後重試。'), out[2]
    assert out[4] is no_update and out[5] is no_update   # 修正回合 F11、F12 只改精靈那一支；簡易設定照舊（W3b §9）


def test_validation_and_saving_hold_one_lock_at_a_time_and_a_double_click_saves_once(gold_ws, monkeypatch, val_logs,
                                                                                     tmp_path):
    """修正回合 F9（V1 S-6；W3b §9 第 14 點、§4.6、§1.3 第 16 點）WHY：驗證紀錄的鎖和模型資料夾的鎖巢狀時，一個人在驗證、另一個人在
    保存，兩邊各拿一把等另一把，就會互等到逾時；紀錄不在鎖裡讀，Windows 上碰到別人正在換名的檔會讀到一半；「存過沒有」不在鎖裡
    查，連按兩下或兩個分頁同時按會多存一版。現在的程式是對的，這條把三件事從慣例變成測試（V1 的變異 V01、V13、V14 都存活）。"""
    import threading
    import time
    from contextlib import contextmanager
    st = _store()
    from frontend import batch_analysis as archive, batch_onboarding as quick
    folder = tmp_path / 'batch_analyses'
    q = gold_ws('鎖')
    tok, job, store, model = _direct_model(monkeypatch, q)
    real_lock = st.file_lock                       # store 與 batch_analysis 各自 import 了同一個 file_lock
    held: dict = {}
    seen: list = []

    @contextmanager
    def recording(path, *a, **k):
        mine = held.setdefault(threading.get_ident(), [])
        seen.append((str(path), frozenset(mine) | {str(path)}))   # 同一把鎖重入（可重入）不算兩把
        mine.append(str(path))
        try:
            with real_lock(path, *a, **k):
                yield
        finally:
            mine.remove(str(path))
    monkeypatch.setattr(st, 'file_lock', recording)
    monkeypatch.setattr(archive, 'file_lock', recording)
    vtok, shown = _validate(monkeypatch, model, tok, job, store)
    assert vtok is not None, _text(shown)
    logs_lock = str(val_logs)
    assert any(p == logs_lock for p, _b in seen)                                # 驗證：寫紀錄在紀錄的鎖裡
    seen.clear()
    snap = quick.advanced_snapshot(_screen(q, tok, job, store))
    first = archive.save_lab_model(folder, model, vtok, snap, title='', log_dir=bw.VAL_LOG_DIR)
    assert any(p == logs_lock for p, _b in seen)                                # 保存：讀紀錄也在紀錄的鎖裡（V13）
    assert any(p == str(folder) for p, _b in seen)
    assert all(len(both) == 1 for _p, both in seen), seen                       # 同一執行緒同時只拿一把（V01）
    real_save = st.save_model

    def slow_save(*a, **k):                        # 第一個人還在寫檔時，第二個人已經按下去
        time.sleep(0.3)
        return real_save(*a, **k)
    monkeypatch.setattr(st, 'save_model', slow_save)
    before = set(folder.glob('*.zip'))
    gate, ids = threading.Barrier(2), []
    again = {**snap, 'part': 'P-9'}                # 同一個驗證結果、同一組名稱與保存人，換一個還沒存過的料號別

    def worker():
        gate.wait()
        ids.append(archive.save_lab_model(folder, model, vtok, again, title='', log_dir=bw.VAL_LOG_DIR))
    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(ids) == 2 and ids[0] == ids[1] != first                          # 連按兩下：同一份（V14）
    assert len(set(folder.glob('*.zip')) - before) == 1
    assert all(len(both) == 1 for _p, both in seen), seen


def test_batch_detail_names_only_the_parameter_behind_a_check_that_really_tripped():
    """T-W3b-19 WHY（審查 B 必修 7、建議、複核；mapping.py「指錯參數比不指更糟」）：「哪個參數把這一批推出建模範圍」指到不相干的
    參數比不指更糟：預測值超出範圍時也會給 leverage 貢獻最大的參數、只有 T² 超限時沒降維也會給 SPE 的重建貢獻（實際的
    score_batches 就是這樣），兩個都不是那一批被標出的原因。每個指標都只偏一點時，正是單一參數看不到的隱性偏移（本專案要抓的），
    要寫出來。既有測試沒有覆蓋。"""
    res = _hand_res(5, x_out=[True, True, True, False, False])
    b, f = res['batches'], res['flags']
    b[0].update(t2_over=True, anomaly=True, g3_ad_top='P02', rbc_top='P04__mean')                      # (A) 只有 T² 超限
    f[0].update(t2=True, spe=False, leverage=False, any=True)
    b[1].update(t2_over=False, anomaly=False, g3_ad_top='P01', leverage=0.9)                           # (B) leverage 超限
    f[1].update(t2=False, spe=False, leverage=True, any=True)
    b[2].update(t2_over=False, spe_over=True, anomaly=True, rbc_top='P03__mean')                       # (C) SPE 超限
    f[2].update(t2=False, spe=True, leverage=False, any=True)
    res['rbc_clear'][2] = True                                                       # 修正回合 F2：第一名明確
    # 期望值改變（修正回合 F15，V2 建議 9）：只有 T² 超限、偏離表裡一個指標明顯主導時，「多個指標一起偏」講錯了
    assert bw.push_param(res, 0) == bw.PUSH_MULTI == '—（對不到單一參數，看下表）'
    assert bw.push_param(res, 1) == 'P01'
    assert bw.push_param(res, 2) == 'P03 的平均'
    tie = {**res, 'rbc_clear': [False] * 5}                                          # (C') 修正回合 F2：第一名不明確
    assert bw.push_param(tie, 2) == bw.PUSH_MULTI
    reduced = {**res, 'summary': {**res['summary'], 'reduced': True}}
    assert bw.push_param(reduced, 2) == bw.PUSH_MULTI                                                  # (D) 降維後的 SPE
    assert bw.push_param(res, 4) == '—'                                                                # (E) 沒被標出
    assert '指標之間的關係變了' in _text(bw.lab_batch_detail(res, 0))


def test_relation_check_names_a_parameter_only_when_one_indicator_clearly_leads():
    """修正回合 F2（V2 必修 1；W3b §1.3 第 25 點、mapping.py「指錯參數比不指更糟」）WHY：殘差空間只剩 1 維時（C̃＝uuᵀ），每個
    指標的 SPE 重建貢獻（RBC）都等於 (uᵀx)²，數學上完全相等，rbc_top 是浮點雜訊挑的，換個欄位順序就換人；下面 1 維的例子裡，
    相對差甚至有 4e-9（載重幾乎是 0 的指標，分母 C̃_jj 很小，誤差被放大），單靠「相對差 ≤ 1e-9」擋不住，所以 1 維一律不寫。
    殘差空間 2 維以上、真的有一個指標帶頭時要照寫，不能修成永遠不寫。既有 T-W3b-19 是手組的結果，沒有用到真的模型。"""
    from health_index.batch_avm.mapping import fit_batch_model, score_batches
    rng = np.random.default_rng(0)
    n = 96
    z = rng.normal(size=(n, 3))
    X = np.repeat(z, 3, axis=1) + 0.05 * rng.normal(size=(n, 9))                # 3 組、每組 3 個幾乎一起變的指標
    cols = [f'P{k + 1:02d}__mean' for k in range(9)]
    m = fit_batch_model(X, z @ np.array([1.0, 0.5, -0.5]) + 0.1 * rng.normal(size=n), columns=cols,
                        cv_fold_mode='time_block')
    assert not m.reduced_ and len(m.kept_idx_) - m.mspc_.k_ >= 2                 # 前提：殘差空間至少 2 維
    x = np.repeat(rng.normal(size=(1, 3)), 3, axis=1)
    x[0, 1] += 1.0                                                               # 只動 P02：和同組的 P01、P03 不再一起變
    out = score_batches(m, x)
    b = out['batches'][0]
    assert b['spe_over'] and not bw.limit_is_zero(out['summary']['spe_lim']) and b['rbc_top'] == 'P02__mean'  # 前提
    flag = {'t2': False, 'spe': True, 'leverage': False, 'any': True, 'spe_valid': True, 'lev_valid': True}
    res = {'flags': [flag], 'batches': [b], 'summary': out['summary'], 'rbc_clear': bw.rbc_clear(m, x),
           '_recipe': {'features': {'descriptions': {}}}}
    assert res['rbc_clear'] == [True] and bw.push_param(res, 0) == 'P02 的平均'
    w = rng.normal(size=(n, 4))                                                  # 殘差空間 1 維：4 個彼此無關的指標＋
    X1 = np.column_stack([w, w[:, 0] + 0.01 * rng.normal(size=n)])               # 1 個幾乎是第 1 個的複本
    m1 = fit_batch_model(X1, w[:, 0] + 0.1 * rng.normal(size=n), columns=[f'Q{k}__mean' for k in range(5)],
                         cv_fold_mode='time_block')
    assert not m1.reduced_ and len(m1.kept_idx_) - m1.mspc_.k_ == 1              # 前提
    x1 = X1[:3] + np.array([0.0, 0.0, 0.0, 0.0, 3.0])                            # 複本那一個和原本的不再一起變
    out1 = score_batches(m1, x1)
    # 期望值改變（P2-B1，施工圖 §6 第 5 條；審查 B 必修 6）：殘差只剩 1 維時 mapping 在源頭就不點名（rbc_top 是 None），和畫面層的
    # rbc_clear 同一條規則；spe_over 照樣是 True（留出界限下仍超限）。第 1 版 T-D26 (a) 併進這裡（specs/README 規則 6 不另寫一條）：
    # 欄位反過來建模，rbc_top 也是 None；summary 的 rbc_available 是 False
    assert all(bb['spe_over'] and bb['rbc_top'] is None for bb in out1['batches'])
    assert out1['summary']['rbc_available'] is False
    rev = list(range(5))[::-1]
    m1r = fit_batch_model(X1[:, rev], w[:, 0] + 0.1 * np.random.default_rng(1).normal(size=n),
                          columns=[f'Q{k}__mean' for k in rev], cv_fold_mode='time_block')
    out1r = score_batches(m1r, x1[:, rev])
    assert len(m1r.kept_idx_) - m1r.mspc_.k_ == 1 and all(bb['rbc_top'] is None for bb in out1r['batches'])
    assert bw.rbc_clear(m1, x1) == [False, False, False]
    res1 = {'flags': [flag] * 3, 'batches': out1['batches'], 'summary': out1['summary'], 'rbc_clear': bw.rbc_clear(m1, x1),
            '_recipe': {'features': {'descriptions': {}}}}
    assert [bw.push_param(res1, i) for i in range(3)] == [bw.PUSH_MULTI] * 3


def test_a_broken_validation_log_stops_validation_and_saving_without_rewriting_it(gold_ws, monkeypatch, val_logs,
                                                                                  tmp_path):
    """T-W3b-20 WHY（W3b §4.6；審查 A 複核 1、3）：紀錄檔壞了時「驗證與保存都停下、不覆寫、次數不歸零」是保護看過成績後改設定次數的
    那一道；「遇到壞檔就當成空的重來」這種錯法只有這條抓得到（T-W3b-12、T-W3b-17 只測了鎖忙、沒設資料夾、紀錄檔被刪掉）；檔案壞了，
    再按一次沒用，訊息不能叫人再按。既有測試沒有覆蓋。"""
    st = _store()
    from frontend import batch_analysis as archive, batch_onboarding as quick
    folder = tmp_path / 'batch_analyses'
    q = gold_ws('紀錄壞了')
    tok, job, store, model = _direct_model(monkeypatch, q)
    vtok, _shown = _validate(monkeypatch, model, tok, job, store)
    res = bw._SCORES[vtok]
    path = st.log_path(val_logs, res['log_key'])
    good = json.loads(path.read_text(encoding='utf-8'))
    snap = quick.advanced_snapshot(_screen(q, tok, job, store))
    broken = [b'\xff\xfe garbage \x80\x81',
              json.dumps({**good, 'key': ['ws-' + 'b' * 32 + '-m1', 'L9', '純度']}).encode('utf-8'),
              json.dumps({**good, 'schema_version': 2}).encode('utf-8'),
              # 修正回合 F8（V1 S-5：V23）：entries 不是清單，是 W3b §4.6 列的壞檔之一（當成空的，次數就歸零）
              json.dumps({**good, 'entries': {}}).encode('utf-8'),
              # 修正回合 F8（V1「可以不修」第 2 點，主代理擇定要修）：entries 是清單、裡面卻有不是一筆紀錄的項，或少了每筆該有的鍵；
              # 原本會被收下並重寫檔，之後丟 AttributeError、畫面沒反應
              json.dumps({**good, 'entries': [1]}).encode('utf-8'),
              json.dumps({**good, 'entries': [{k: v for k, v in good['entries'][0].items() if k != 'fingerprint'}]})
              .encode('utf-8')]
    for raw in broken:
        path.write_bytes(raw)
        keys = list(bw._SCORES)
        none_tok, view = _validate(monkeypatch, model, tok, job, store)
        text = _text(view)
        assert none_tok is None and _red(view) and path.name in text and '請工程師檢查，或從備份還原這個檔' in text, text
        assert '請再按一次' not in text
        assert path.read_bytes() == raw and list(bw._SCORES) == keys
        with pytest.raises(ValueError, match='請工程師檢查，或從備份還原這個檔'):
            archive.save_lab_model(folder, model, vtok, snap, title='', log_dir=bw.VAL_LOG_DIR)
        assert not folder.exists() or not list(folder.glob('*.zip'))


# ---------- P2-B1（施工圖 docs/handoff/specs/P2-B1.md 第 2.2 版 §5.1：T-D18、T-D19、T-D27、T-D34） ----------
# 夾具照施工圖 §5.0 抄（和 tests/test_batch_domain_fix.py 的同名式子相同；不 import 另一個測試檔）

def _hetero(n, seed, p=44):
    r = np.random.default_rng(seed)
    L = np.random.default_rng(99).normal(size=(4, p))
    w = np.random.default_rng(98).normal(size=4)
    Z = r.normal(size=(n, 4))
    X = Z @ L + np.geomspace(0.003, 1.0, p) * r.normal(size=(n, p))
    return X, Z @ w + 0.2 * r.normal(size=n)


def _hcols(p):
    return [f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(p)]


def _mine(n, seed, p=60):
    r = np.random.default_rng(seed)
    L = np.random.default_rng(7).normal(size=(5, p)) * (np.random.default_rng(8).random(size=(5, p)) < 0.5)
    sd = np.random.default_rng(9).uniform(0.1, 0.6, size=p)
    F = r.normal(size=(n, 5))
    return F @ L + sd * r.normal(size=(n, p)) + 50.0, F @ np.array([1.0, -0.5, 0.3, 0.0, 0.0]) + 0.3 * r.normal(size=n)


def _mine_top3(p=60):
    L = np.random.default_rng(7).normal(size=(5, p)) * (np.random.default_rng(8).random(size=(5, p)) < 0.5)
    sd = np.random.default_rng(9).uniform(0.1, 0.6, size=p)
    share = (L ** 2).sum(0) / ((L ** 2).sum(0) + sd ** 2)
    return [int(j) for j in np.argsort(-share)[:3]], L


def _decouple(Xt, mu, sd, idx, seed):
    r = np.random.default_rng(seed)
    Xc = Xt.copy()
    for j in idx:
        Xc[:, j] = mu[j] + sd[j] * r.normal(size=len(Xt))
    return Xc


def _xstar(n, p, seed=0):
    rng = np.random.default_rng(seed)
    Z = rng.normal(size=(n, 3))
    L = rng.normal(size=(3, p))
    return Z @ L + 0.1 * rng.normal(size=(n, p)), Z @ rng.normal(size=3) + 0.05 * rng.normal(size=n)


def _s1(seed, n=300, p=30):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, p))
    return X, X[:, :3] @ np.array([1.0, 0.8, 0.6]) + rng.normal(scale=0.7, size=n)


def _notices(node):
    """wb.notice 的 (語氣, 字)，照出現順序。"""
    return [(str(c.className).split()[-1], _text(c)) for c in _walk(node)
            if str(getattr(c, 'className', '') or '').startswith('pg-notice')]


def test_step7_relation_check_notes_say_the_real_reason():
    """T-D18 WHY（P2 設計 T-D18；審查 B 必修 1；AF6 F13）：第⑦關要說出兩項距離檢查真正的狀況——哪幾批沒拿來定界限、界限主要由
    哪一兩批撐起、離群批太多時界限不可靠、批不夠時為什麼不做、完全重複時哪一部分不檢查；以化驗切批時主畫面不得出現 SPE、T²、
    第⑨關，也不得寫「99% 分位」或印出 inf／nan。擋不住的情況至少要被看見。既有 test_step7_computes… 只測 AF6 的「這一項不另外
    檢查」那兩組字。
    修正回合 1：批不夠（少於 5 批）時另立標題、照實說「這次沒有檢查」（R6，V2 建議修 4：沿用「不另外檢查」像是有別的檢查代替）；
    一批照單數、兩批以上照複數寫，沒排除任何批時不寫「（排除離群批後）」（D，V2「可以不修」第 4 條）；建模批不到 20 批時寫實際
    分成的份數（併入 V1 的補測試，V1 變異 MV12：照設定寫 20 份就說錯了）；先壓維的模型，三項檢查各在哪裡看照實寫（R3 的純函式
    lab_reduced_note；PLS 的「離建模資料太遠」在模型用到的成分上看，關係檢查沒做時不能說它在哪裡看）。"""
    from health_index.batch_avm import mapping as mp
    from health_index.batch_avm.mapping import fit_batch_model
    lab_out: list = []

    def notes(m, labels):
        out = bw.spe_check_notes(m, labels, lab=True)
        lab_out.append(out)
        return out
    labels20 = [f'批{i}' for i in range(20)]
    Xg, yg = _hetero(20, 80000)
    Xo = Xg.copy()
    Xo[3, 0] += 40.0 * Xg[:, 0].std(ddof=1)
    na = _notices(notes(fit_batch_model(Xo, yg, columns=_hcols(44)), labels20))                    # (a) T-D10 的模型
    assert len(na) == 1 and na[0][0] == 'warning', na
    # 期望值改變（修正回合 1 D，V2「可以不修」第 4 條）：只排除一批時照單數寫（原本一批也寫「這幾批」「它們」）；意圖不變
    assert '批3和其他批' in na[0][1] and '兩項界限都沒有拿這一批來定（模型照樣用它）' in na[0][1] and '主要差在' in na[0][1], na
    assert '（排除離群批後）' in _text(lab_out[-1])                                                   # 有排除時才寫
    mc = fit_batch_model(Xg, yg, columns=_hcols(44))
    base = dict(mc.spe_limit_info_)
    mc.spe_limit_info_ = {**base, 'excluded': (3, 8)}                                                             # (a2) 兩批
    ta2 = _text(notes(mc, labels20))
    assert '批3、批8' in ta2 and '兩項界限都沒有拿這幾批來定（模型照樣用它們）' in ta2, ta2
    mc.spe_limit_info_ = {**base, 'warn': True, 'limit_batch': 2, 'limit_over_ref': 3.1, 'second_also': False}   # (b)
    tb = _text(notes(mc, labels20))
    assert '界限主要由批2撐起' in tb and '3.1 倍' in tb and '這一批' in tb, tb
    mc.spe_limit_info_ = {**mc.spe_limit_info_, 'second_also': True, 'second_batch': 5}                        # (b2)
    tb2 = _text(notes(mc, labels20))
    assert '批2、批5' in tb2 and '這兩批' in tb2, tb2
    mc.spe_limit_info_ = {**base, 'capped': True, 'n_candidates': 6, 'cap': 5}                                   # (c)
    alarms = [t for tone, t in _notices(notes(mc, labels20)) if tone == 'alarm']
    assert len(alarms) == 1 and '界限不可靠' in alarms[0], alarms
    X4, y4 = _hetero(4, 80003)                                                                                     # (d)
    m4 = fit_batch_model(X4, y4, columns=_hcols(44))
    assert m4.spe_reason_ == 'too_few'                                                                            # 前提
    td = _text(notes(m4, [f'批{i}' for i in range(4)]))
    # 期望值改變（修正回合 1 R6，V2 建議修 4）：批不夠時另立標題、照實說這次沒有檢查——原本沿用「這一項不另外檢查」，像是有別的
    # 檢查代替；意圖不變（原因要寫對）
    assert bw.LAB_SPE_TOO_FEW_TITLE.format(need=5) in td and bw.LAB_SPE_ZERO_TITLE not in td, td
    assert '少於 5 批' in td and '多一些建模用的批' in td, td
    assert '指標整體離中心多遠' in td and '不是資料不夠' not in td, td
    fixed4 = _text(bw.spe_check_notes(m4, [f'批{i}' for i in range(4)], lab=False))
    assert bw.SPE_TOO_FEW_TITLE.format(need=5) in fixed4 and bw.SPE_ZERO_TITLE not in fixed4, fixed4
    rng = np.random.default_rng(80005)                                                                             # (e)
    X5 = rng.normal(size=(40, 5))
    m5 = fit_batch_model(X5, X5[:, 0] + 0.1 * rng.normal(size=40))
    assert m5.spe_reason_ == 'full'                                                                               # 前提
    te = _text(notes(m5, [f'批{i}' for i in range(40)]))
    assert bw.LAB_SPE_ZERO_TITLE in te and bw.LAB_SPE_ZERO_TEXT in te, te
    mc.spe_limit_info_ = base                                                                                      # (f)
    tf = _text(notes(mc, labels20))
    assert '輪流留出' in tf and '交錯分成 20 份' in tf and '最大的那一批' in tf, tf
    assert not base['excluded'] and not mc.t2_limit_excluded_ and '排除離群批後' not in tf, tf                  # D
    r12 = np.random.default_rng(80991)                                                                             # (f2)
    F12 = r12.normal(size=(12, 3))
    m12 = fit_batch_model(F12 @ r12.normal(size=(3, 40)) + 0.3 * r12.normal(size=(12, 40)),
                          F12[:, 0] + 0.1 * r12.normal(size=12), columns=_hcols(40))
    assert m12.spe_space_ == 'xstar' and m12.spe_limit_info_['settings']['folds'] == 12
    assert '交錯分成 12 份' in _text(notes(m12, [f'批{i}' for i in range(12)]))
    X120, y120 = _hetero(120, 80002, p=80)
    m120 = fit_batch_model(X120, y120, columns=_hcols(80))
    assert m120.reduced_ and m120.spe_space_ == 'xstar'                                                           # 前提
    assert '第 2 大' in _text(notes(m120, [f'批{i}' for i in range(120)]))
    red = bw.lab_reduced_note(m120)                                                                                # R3
    assert m120.mapping_kind == 'pls' and m120.ad_.space_ == 'pls_scores'                                        # 前提
    assert ('在原本的每個指標上看' in red and '在模型用到的成分上看' in red and f'{m120.r_} 個綜合方向' in red
            and '看不出是哪個參數' not in red), red
    red4 = bw.lab_reduced_note(m4)
    assert m4.reduced_ and '在原本的每個指標上看' not in red4, red4                                              # 關係檢查沒做
    Xs1, ys1 = _s1(80900)
    ms1 = fit_batch_model(Xs1[:240], ys1[:240], cv_fold_mode='time_block')
    ts1 = _text(notes(ms1, [f'批{i}' for i in range(240)]))
    assert '依時間切成 20 段連續的批' in ts1 and '降維' not in ts1, ts1
    Xg2, yg2 = _hetero(240, 80010, p=30)                                                                           # (i)
    mu2, sd2 = Xg2.mean(axis=0), Xg2.std(axis=0, ddof=1)
    w2, V2 = np.linalg.eigh(np.cov((Xg2 - mu2) / sd2, rowvar=False))
    Xo2 = Xg2.copy()
    Xo2[3] = Xo2[3] + 40.0 * float(np.sqrt(w2.max())) * V2[:, np.argmax(w2)] * sd2
    m2 = fit_batch_model(Xo2, yg2, cv_fold_mode='time_block')
    assert 3 in m2.t2_limit_excluded_ and 3 not in m2.spe_limit_excluded_                                        # 前提
    t2_out = [bw.t2_check_notes(m2, [f'批{i}' for i in range(240)], lab=True)]
    n2 = _notices(t2_out[-1])
    assert len(n2) == 1 and n2[0][0] == 'warning', n2
    assert '批3在「指標整體離中心多遠」' in n2[0][1] and '沒有拿來定這一項的界限' in n2[0][1], n2
    rng = np.random.default_rng(80604)                                                                             # (j)
    X42 = rng.normal(size=(4, 2))
    m42 = fit_batch_model(X42, X42[:, 0] + 0.1 * rng.normal(size=4))
    assert m42.spe_reason_ == 'full' and m42.t2_reason_ == 'too_few'                                              # 前提
    t2_out.append(bw.t2_check_notes(m42, [f'批{i}' for i in range(4)], lab=True))
    tj = _text(t2_out[-1])
    assert '少於 5 批' in tj and '指標整體離中心多遠' in tj, tj
    rng = np.random.default_rng(80602)                                                                             # T-D2 (c) 的模型
    a = rng.normal(size=4)
    mcf = fit_batch_model(np.c_[a, a + 0.05 * rng.normal(size=4)], a + 0.1 * rng.normal(size=4))
    assert mcf.spe_reason_ == 'too_few' and bw.t2_check_notes(mcf, [f'批{i}' for i in range(4)], lab=True) == []
    assert bw.t2_check_notes(ms1, [f'批{i}' for i in range(240)], lab=True) == []                                 # (k)
    mc.t2_limit_info_ = {**mc.t2_limit_info_, 'capped': True, 'n_candidates': 6, 'cap': 5}                       # (l)
    t2_out.append(bw.t2_check_notes(mc, labels20, lab=True))
    assert [tone for tone, _t in _notices(t2_out[-1])].count('alarm') == 1
    shown = ' '.join(_text(o) for o in lab_out + t2_out) + red + red4                                             # (g)
    bad = [w for w in ('99%', '分位', 'inf', 'nan', 'GPR', 'PLS', 'golden', 'Ŷ', 'X*', 'SPE', 'T²', '第⑨關') if w in shown]
    assert not bad, bad
    assert bw.ZERO_LIMIT_TOL == mp.SPE_ZERO_TOL                                                                   # (h)


def test_step8_9_name_the_algorithm_and_reasons(pred_root, monkeypatch, val_logs):
    """T-D19 WHY（P2 設計 §10 第 788 列；審查 B 必修 2、7、建議修 9、10；第 2 輪建議修 3、4）：舊模型照舊算法、畫面要寫是哪一版算法；
    無效時寫無效、原因要對（批數不夠、完全重複、主成分全保留是三件不同的事）；說錯的警語讓人去找不存在的原因（新算法的界限已經是
    留出來的，不能再說「只用建模用的批自己算」；T² 只能自考自時，留出那一句不成立）；validate_lab_model 漏寫鍵時要紅（只用手組的
    結果測時，真的程式漏寫也照樣綠）。既有 T-W3b-11、T-W3b-14 只測 AF6 的字。
    修正回合 1：(a) valid_flagged 要有 lev_limit_full（AF7 讀它，施工圖 §4.5；V1 變異 MV6）；(e) 警語照主因分開寫（R2，V2 必修 2）——
    「離建模資料太遠」的界限是固定的經驗規則、不是留出來的，主因是它時不能說「界限都用輪流留出來算」（式子放工程細節）；主因照
    有效檢查裡批數最多的挑（V1 變異 MV18：一律寫 T² 時把人帶到錯的地方）；(d)、(f) 工程細節的小字照實寫（D：主成分全保留的新模型
    界限不是 0、一句不寫兩個冒號、SPE 不寫兩次、括號不相連、三位有效數字不吃掉尾端的 0）；(f) 沒降維的留出 T² 也寫「（留出界限）」
    （V1 變異 MV51）；(g) 2/(n+1) 小於 1% 時寫一位小數（R1，V2 必修 1：564 批時印成「0%」，意思反過來），第⑧關其他照批數算的比例
    （被標出、可信範圍蓋住、人工排除）也一樣（R1b：250 批裡 1 批印成「0%」，像是沒有）；(b) 算法說明不寫批次代號、括號裡不再套〔〕（D）。"""
    from frontend import batch_analysis as archive
    q, _r = _predictable_version(pred_root, 0)                                                                 # (a)
    tok, job, store, model = _modeled(monkeypatch, q)
    vtok, shown = _validate(monkeypatch, model, tok, job, store)
    assert vtok is not None, _text(shown)
    res = bw._SCORES[vtok]
    vf = res['valid_flagged']
    assert res['model_info']['algorithm'] == 'batch-avm-v2'
    assert (vf['spe_space'], vf['spe_reason'], vf['t2_space'], vf['lev_space']) == (
        'mspc_heldout', None, 'mspc_heldout', 'features'), vf
    assert 'lev_limit_full' in vf and vf['lev_limit_full'] is None, vf                                    # GPR：只有一份
    rec = bw.validation_record(res, res['_history'])
    view = bw.validation_view(res, rec)
    assert '計算方法版本：batch-avm-v2' in _text(view) and 'batch-avm' not in _outside_details(view)
    labels = dict(line='L1', product='A', part='P-1', item=res['item'], name='模型', version=1, model_id='a' * 32,
                  created_at='2026-11-05T00:00:00+00:00', created_by='王小明')
    validation = archive.json_safe(rec)
    assert bw.model_recipe(res, bw._MODEL_META[model], labels=labels, validation=validation).model['algorithm'] == 'batch-avm-v2'
    old = _hand_res(x_out=[True, True] + [False] * 4)                                                       # (b) AF6 存的舊結果
    old_rec = bw.validation_record(old, old['_history'])
    assert 'batch-avm-v1' in _text(bw.validation_view(old, old_rec))
    for alg in ('batch-avm-v1', 'batch-avm-v2'):
        assert not [w for w in ('P2-B1', '〔', '〕') if w in bw.algorithm_text(alg)], bw.algorithm_text(alg)
    v1 = {**res, 'model_info': {**res['model_info'], 'algorithm': 'batch-avm-v1'}}
    assert bw.model_recipe(v1, bw._MODEL_META[model], labels=labels, validation=validation).model['algorithm'] == 'batch-avm-v1'

    def card3(r):
        return _cards(bw.lab_result_cards(r, bw.validation_record(r, r['_history'])))[2]
    for reason, word in (('too_few', '「指標之間的關係」這項檢查無效'), ('no_residual', '完全重複')):              # (c)
        r = _hand_res(invalid=('spe',))
        r['valid_flagged']['spe_reason'] = reason
        c = card3(r)
        assert c.className.split()[-1] == 'unknown' and word in _text(c), (reason, _text(c))
    for reason in (None, 'full'):
        r = _hand_res(invalid=('spe',))
        if reason:
            r['valid_flagged']['spe_reason'] = reason
        c = card3(r)
        assert c.className.split()[-1] == 'healthy' and '無效' not in _text(c), (reason, _text(c))
    il = bw._invalid_line                                                                                       # (d)
    full_line = il('spe', {'spe_reason': 'full'})
    # 修正回合 1 D（V2「可以不修」第 3 條）：新模型主成分全保留時界限是 inf、不是 0——照原因寫；AF6 存的舊結果（沒有 spe_reason）照舊
    assert '已含在 T² 那一項' in full_line and '控制限是 0' not in full_line, full_line
    assert '控制限是 0' in il('spe', {})
    assert '少於 5 批' in il('spe', {'spe_reason': 'too_few'})
    assert '完全重複' in il('spe', {'spe_reason': 'no_residual'})
    old_red = il('spe', {}, reduced=True)
    assert bw.CHECK_WHY_SPE_REDUCED_OLD in old_red and '主成分全保留' not in old_red, old_red
    assert bw.CHECK_WHY_LEV_NONE in il('leverage', {'lev_space': 'none'})
    pls_line = il('leverage', {'lev_space': 'pls_scores', 'lev_limit': 1.6})
    assert '成分數' in pls_line and pls_line.count('：') == 1, pls_line                                    # D：一句一個冒號
    w2 = _hand_res(x_out=[True, True] + [False] * 4)                                                       # (e)
    w2['model_info'] = {**w2['model_info'], 'algorithm': 'batch-avm-v2'}
    rec2 = bw.validation_record(w2, w2['_history'])
    t = _text(bw.validation_view(w2, rec2))
    assert '輪流留出來算' in t and '大多是「' in t and '只用建模用的批自己算' not in t, t
    assert '第⑨關' not in _text(bw.validation_view(w2, rec2, saved=True))
    assert '這一版的界限只用建模用的批自己算' in _text(bw.validation_view(old, old_rec))
    for reason, word in (('too_few', '建模用的批太少'), ('no_spread', '幾乎完全一樣')):
        r = {**w2, 'summary': {**w2['summary'], 't2_reason': reason}}
        tt = _text(bw.validation_view(r, rec2))
        assert word in tt and '輪流留出來算' not in tt, (reason, tt)

    def warned(raw, counted=('t2', 'spe', 'leverage'), **summary):                # R2：主因照被標出的批數挑
        r = {**w2, 'valid_flagged': {**w2['valid_flagged'], 'raw': raw, 'counted': list(counted)},
             'summary': {**w2['summary'], **summary}}
        v = bw.validation_view(r, rec2)
        return _outside_details(v), _text(v)
    lev_main, lev_all = warned({'t2': 1, 'spe': 0, 'leverage': 2})
    assert '大多是「離建模資料太遠」這一項' in lev_main and '經驗規則' in lev_main and '輪流留出' not in lev_main, lev_main
    assert '3 ×（' not in lev_main and '3 ×（' in lev_all, lev_all                       # 式子只在工程細節
    lev_self, _a = warned({'t2': 1, 'spe': 0, 'leverage': 2}, t2_reason='too_few')
    assert '大多是「離建模資料太遠」這一項' in lev_self and '只能用建模用的批自己算' not in lev_self, lev_self
    spe_self, _a = warned({'t2': 1, 'spe': 3, 'leverage': 0}, t2_reason='no_spread')    # 自考自那一句只在主因是 T² 時
    assert '大多是「指標之間的關係」這一項' in spe_self and '只能用建模用的批自己算' not in spe_self, spe_self
    spe_main, _a = warned({'t2': 1, 'spe': 3, 'leverage': 0})
    assert '大多是「指標之間的關係」這一項' in spe_main and '輪流留出來算' in spe_main, spe_main
    tie, _a = warned({'t2': 2, 'spe': 2, 'leverage': 2})                                    # 同數照 T²、SPE、leverage
    assert '大多是「指標整體離中心多遠」這一項' in tie and '輪流留出來算' in tie, tie
    uncounted, _a = warned({'t2': 1, 'spe': 0, 'leverage': 5}, counted=('t2', 'spe'))     # 無效的檢查不當主因
    assert '大多是「指標整體離中心多遠」這一項' in uncounted, uncounted
    d = _hand_res()                                                                                             # (f)
    d['batches'][0].update(spe=float('nan'), spe_available=False, leverage=None)
    detail = bw.lab_batch_detail(d, 0)
    # 期望值改變（修正回合 1 D，V2「可以不修」第 4 條）：原本「SPE —。SPE（…）這項檢查目前無效…」把 SPE 寫兩次；不適用時那一行就是
    # 無效的那一句。意圖不變（不印 nan、原因要寫）
    spe_lines = [x for x in _strings(detail) if x.startswith('SPE')]
    assert spe_lines == [bw._invalid_line('spe', d['valid_flagged'])], spe_lines
    assert not [w for w in ('（不適用：', 'nan', 'inf') if w in _text(detail)], _text(detail)
    t2l = next(x for x in _strings(bw.lab_batch_detail({**d, 'summary': {**d['summary'], 't2_space': 'mspc',
                                                                         't2_reason': 'too_few'}}, 0)) if x.startswith('T² '))
    assert '自己算的界限' in t2l and '（留出界限）' not in t2l, t2l
    t2p = next(x for x in _strings(bw.lab_batch_detail({**d, 'summary': {**d['summary'], 't2_space': 'pca_r', 'r': 16}}, 0))
               if x.startswith('T² '))
    # 期望值改變（修正回合 1 D）：「（留出界限）（保留的全部 16 個方向）」兩個括號相連，改成一個括號、用頓號；意思不變
    assert '（留出界限、保留的全部 16 個方向）' in t2p, t2p
    t2h = next(x for x in _strings(bw.lab_batch_detail({**d, 'summary': {**d['summary'], 't2_space': 'mspc_heldout'}}, 0))
               if x.startswith('T² '))
    assert '（留出界限）' in t2h and '保留的全部' not in t2h, t2h                                 # 沒降維（V1 變異 MV51）
    sp = {**d, 'batches': [dict(b) for b in d['batches']],
          'summary': {**d['summary'], 'algorithm': 'batch-avm-v2', 'spe_space': 'xstar', 'spe_lim': 1.0045}}
    sp['batches'][0].update(spe=0.5, spe_available=True)
    spl = next(x for x in _strings(bw.lab_batch_detail(sp, 0)) if x.startswith('SPE '))
    assert spl.startswith('SPE 0.500／界限 1.00（留出界限、原特徵空間）'), spl                     # D：三位有效數字、一個括號
    both = {**d, 'batches': [dict(b) for b in d['batches']],
            'summary': {**d['summary'], 'applicability': {'lev_limit': 0.03, 'lev_limit_full': 0.64, 'leverage_space': 'both',
                                                          'leverage_informative': True}}}
    both['batches'][0].update(leverage=0.01, leverage_full=0.9, leverage_over=True)
    lines = [x for x in _strings(bw.lab_batch_detail(both, 0)) if x.startswith('leverage')]
    assert len(lines) == 2, lines
    lat = next(x for x in lines if '模型用到的成分' in x)
    full = next(x for x in lines if '全部指標' in x)
    assert '超限' in full and '超限' not in lat, lines
    assert '正常批也約有 5%' in _text(card3(_hand_res()))                                                       # (g)
    for n_train, want in ((564, '正常批也約有 0.4%'), (96, '正常批也約有 2%')):                                # R1
        r = _hand_res()
        r['n_train'] = n_train
        tg = _text(card3(r))
        assert want in tg and '約有 0%' not in tg, (n_train, tg)
    assert bw._pct_fine(2.0 / 4001) == '0.05%'                                     # 一位小數仍是 0.0 時寫一位有效數字
    # R1b（主代理擇定）：第⑧關其他照批數算的比例也一樣——驗證批 250、被標出 1 批時取整成「0%」，像是沒有；0 批照舊寫「0%」。
    # 可信範圍那句的「差 1 批就差幾個百分點」同一個問題（250 批時寫成「差 0 個百分點」），照同一條規則寫
    one = _hand_res()
    one['valid_flagged'] = {**one['valid_flagged'], 'n': 1, 'n_valid': 250, 'frac': 1 / 250, 'warn': False}
    one['coverage'] = {**one['coverage'], 'k': 1, 'n': 250, 'frac': 1 / 250}
    one['manual_excluded'] = {**one['manual_excluded'], 'side': 251, 'frac': 1 / 251}
    t1 = _text(bw.validation_view(one, bw.validation_record(one, one['_history'])))
    assert '其中 1 批（0.4%）' in t1 and '占驗證期 251 批的 0.4%' in t1, t1
    assert '有 1 批的化驗值落在範圍內（0.4%；250 批時差 1 批就差 0.4 個百分點）' in t1, t1
    zero = _hand_res()
    zero['valid_flagged'] = {**zero['valid_flagged'], 'n': 0, 'n_valid': 250, 'frac': 0.0, 'warn': False}
    zero['coverage'] = {**zero['coverage'], 'k': 0, 'n': 250, 'frac': 0.0}
    zero['manual_excluded'] = {'box': [], 'gold': [], 'n': 0, 'side': 251, 'frac': 0.0}
    t0 = _text(bw.validation_view(zero, bw.validation_record(zero, zero['_history'])))
    assert '其中 0 批（0%）' in t0 and '占驗證期 251 批的 0%' in t0 and '有 0 批的化驗值落在範圍內（0%；' in t0, t0


def test_card2_and_card3_count_the_same_batches(pred_root, monkeypatch, val_logs):
    """T-D27 WHY（P2 設計 §6.3 第 5 點；AF6 驗證者 v1；審查 B 建議修 13；2.1 版 PLS 的 leverage 聯集）：卡 2 說「n 批的製程指標和建模
    資料差太多」、卡 3 說「n 批的製程指標超出建模範圍」，兩個 n 要是同一組批——殘差監控的域閘、process_flags、score_batches 的
    anomaly 讀同一個定義（現況種子 1、2 不相等）。PLS 的 leverage 是全部指標與成分兩個量的聯集，用 leverage > lev_limit 數會漏掉只有
    全部指標超限的批（(d) 的拆開 600 批漏 569 批，M-B66、M-B67、M-B69）；結果被截掉了 leverage_over 時要停下明講（M-B74）。
    既有 T-W3b-14 用手組結果測卡 2 的字，不比對兩張卡的批數。"""
    from health_index.batch_avm import mapping as mp
    from health_index.batch_avm.mapping import fit_batch_model, score_batches
    from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
    ran = 0
    first = None
    for seed in (0, 1, 2):                                                                                      # (a)(b)
        q, _r = _predictable_version(pred_root, seed)
        tok, job, store, model = _modeled(monkeypatch, q)
        vtok, shown = _validate(monkeypatch, model, tok, job, store)
        assert vtok is not None, _text(shown)
        res = bw._SCORES[vtok]
        first = first or (tok, job, store, model, res)
        r = res['y_monitor']['residual']
        if 'n_off_domain' in r:
            ran += 1
            assert r['n_off_domain'] == res['valid_flagged']['n'], (seed, r, res['valid_flagged'])
            assert bw.g2_status(res)['off'] == res['valid_flagged']['n'], seed
        for b in res['batches']:
            assert bw.process_flags(b, res['summary'])['any'] == b['anomaly'], (seed, b)
    assert ran >= 1                                                                                             # 前提：殘差監控有跑
    X, y = _xstar(80, 12, seed=80003)                                                                          # (c)
    m = fit_batch_model(X, y, columns=[f'p{j}__mean' for j in range(12)])
    m.ad_.lev_limit_ = 0.0
    out = score_batches(m, X[:20])
    assert all(b['anomaly'] for b in out['batches'])
    assert m.ad_.space_ == 'features'                                                                          # 前提（leverage 不是 none）
    rm = fit_residual_monitor(m, X, y)
    assert score_residuals(rm, m, X[:20], y[:20])['summary']['n_off_domain'] == 20
    top3, L = _mine_top3()                                                                                     # (d)
    Xg, yg = _mine(240, 80040)
    mu, sd = Xg.mean(axis=0), Xg.std(axis=0, ddof=1)
    md = fit_batch_model(Xg, yg, columns=_hcols(60))
    assert md.ad_.space_ == 'both'                                                                             # 前提
    Xt = _mine(600, 80040 + 300)[0]
    out = score_batches(md, np.r_[_decouple(Xt, mu, sd, top3, 80040 + 500), Xt + 3.0 * L[0]])
    s = out['summary']
    ad = s['applicability']
    only_full = sum(bool(b['leverage_over'] and b['leverage'] <= ad['lev_limit']) for b in out['batches'])
    only_lat = sum(bool(b['leverage_over'] and b['leverage_full'] <= ad['lev_limit_full']) for b in out['batches'])
    assert only_full > 0 and only_lat > 0, (only_full, only_lat)                                              # 前提（原型 569、144）
    for b in out['batches']:
        f = bw.process_flags(b, s)
        assert f['leverage'] == b['leverage_over'] and f['any'] == b['anomaly']
    assert bw.lev_over({'leverage': 0.5}, {'lev_limit': 0.3}) is True                    # 沒有 leverage_over 的舊結果照舊式子
    assert bw.lev_over({'leverage': 0.1, 'leverage_over': True}, {'lev_limit': 0.3}) is True
    with pytest.raises(ValueError):                                                       # 聯集的模型缺鍵：停下明講（2.2 版）
        bw.lev_over({'leverage': 0.1}, {'leverage_space': 'both', 'lev_limit': 0.3})
    tok, job, store, model, res = first                                                                        # (e)
    base = res['valid_flagged']['raw']['leverage']
    real = mp.applicability_check

    def bumped(ad_obj, mdl, Xq):
        got = real(ad_obj, mdl, Xq)
        i = int(np.argmin([b['leverage'] for b in got['per_batch']]))
        got['per_batch'][i] = {**got['per_batch'][i], 'leverage_over': True}
        return got
    monkeypatch.setattr(mp, 'applicability_check', bumped)
    vtok2, shown2 = _validate(monkeypatch, model, tok, job, store)
    assert vtok2 is not None, _text(shown2)
    res2 = bw._SCORES[vtok2]
    i = int(np.argmin([b['leverage'] for b in res2['batches']]))
    assert res2['valid_flagged']['raw']['leverage'] == base + 1 and res2['x_out'][i] is True
    r2 = res2['y_monitor']['residual']
    if 'n_off_domain' in r2:
        assert r2['n_off_domain'] == res2['valid_flagged']['n']


def test_fit_row_labels_follow_the_rows_actually_used(pred_root, monkeypatch, val_logs, tmp_path):
    """T-D34 WHY（P2-B1 施工圖 §9 第 5 點；審查 B 第 1 輪必修 7、第 2 輪必修 1）：第⑦關點名「哪幾批沒拿來定界限」用的是模型建模列的
    位置，對到批名時要照建模真的用到的列（以化驗切批：train_rows 的順序；固定時長：eligible 裡化驗值有限的列）；沒套 ok 過濾時批名
    會差一位（M-B60），照錯的清單排時點名的就不是那一批（M-B73）。以化驗切批時 ok 過濾一列也不會濾掉（例行批的化驗值一定有限），
    所以「有沒有套過濾」改在固定時長那一支用手組資料測。既有測試沒有覆蓋（新函式）。(d) 修正回合 1 併入 V1 的補測試（V1 變異
    MV20）：切批結果和模型的建模列數對不上時，批名一律退回「建模用的第 i 批」，不硬對（硬對時每一批都可能差一位）。(e) 修正回合 1
    R4（V2 建議修 2）：保存後從歷史分析重開，工程細節點名的建模批要和第⑧關同一個名字（存檔的 split.train_ids 對回取樣的當地
    時間）——原本第⑧關寫「2025-… 那一批」、歷史分析寫「建模用的第 i 批」，同一批兩個名字；名字接在中文字後面時前面補一個空格（D）。"""
    q, _r = _predictable_version(pred_root, 0)                                                                 # (a)
    tok, job, store, model = _modeled(monkeypatch, q)
    m = bw._MODELS[model][0]
    labels = bw._fit_row_labels(model, tok)
    rows = bw._MODEL_META[model]['gold']['train_rows']
    c = bw._CUT[tok]
    br = c['batch_rows']
    local_of = {str(s): str(t) for s, t in zip(br['sample_id'], br['local_time'])}
    assert len(labels) == m.n_golden_ == len(rows)
    assert labels == [f"{local_of[str(c['batch_ids'][r])]} 那一批" for r in rows]
    ct, mt = next(bw._token), next(bw._token)                                                                 # (b)
    monkeypatch.setitem(bw._CUT, ct, {'y': np.array([1.0, np.nan, 2.0, 3.0])})
    monkeypatch.setitem(bw._MODEL_META, mt, {'transform': {'batch_minutes': 20}, 'review': {'eligible': [0, 1, 2, 3]}})
    monkeypatch.setitem(bw._MODELS, mt, (None, ['x'], np.zeros((3, 1)), np.array([1.0, 2.0, 3.0])))
    assert bw._fit_row_labels(mt, ct) == ['P1', 'P3', 'P4']
    assert bw._fit_row_labels(mt, next(bw._token)) == ['建模用的第 1 批', '建模用的第 2 批', '建模用的第 3 批']   # (c)
    monkeypatch.setitem(bw._CUT, ct, {'y': np.array([1.0, 2.0, 3.0, 4.0])})                                      # (d) 4 對 3
    assert bw._fit_row_labels(mt, ct) == ['建模用的第 1 批', '建模用的第 2 批', '建模用的第 3 批']
    vtok, shown = _validate(monkeypatch, model, tok, job, store)                                                 # (e)
    assert vtok is not None, _text(shown)
    live = bw._SCORES[vtok]

    def hints(view):
        return [s for s in _strings(view) if '留出測試的值最大的是' in s]
    h8 = hints(bw.validation_view(live, bw.validation_record(live, live['_history'])))
    _to_folder(monkeypatch, tmp_path / 'batch_analyses')
    saved = _finish(monkeypatch, model, vtok, _screen(q, tok, job, store), title='名字對照')
    view, error = callback('_batch_open')(saved[1])
    assert error == '' and len(h8) == 1 and hints(view) == h8, (h8, hints(view), error)
    assert re.search(r'最大的是 \d{4}-\d{2}-\d{2} \d{2}:\d{2} 那一批', h8[0]) and '建模用的第' not in h8[0], h8
    assert h8[0].startswith('「指標之間的關係」留出測試的值最大的是'), h8                       # R5：寫出是哪一項


# ================================================================ F1：判定加條件、驗證批不自動依化驗值排除、標出常數預測（試點回報
# R-26、R-27 第 1 點、R-30 第 2 點；施工圖 docs/handoff/specs/F1.md 第 5.2 版 §5.1 T-F1-6～-10）。新的常數、函式與按鈕在未改的程式上
# 不存在，各條紅在 AttributeError／KeyError，或紅在舊字、舊的排除結果。


def _f1_view(res, *, saved=False):
    return bw.validation_view(res, bw.validation_record(res, res['_history']), saved=saved)


def test_step8_level_only_hides_predictions_keeps_the_relation_check_and_explains_why():
    """T-F1-6 WHY（R-26 第 2 點；設計 §2.9「收起與降級」）：新的結論在第⑧⑨關的每一處都要收起預測值、白話說原因；寫成代碼或沿用「沒有
    預測力」的字都會讓分析師讀錯；關係檢查照做（F-67）。新的畫面字只有一層全形括號、Y 叫「化驗值」（不寫「實際」）；標題只寫一定成立的
    事（不寫「抓不到批與批之間的變化」「整體水準」：相關 0.99 的模型也會落在這裡）。既有 T-W3b-14 測的是舊的六種。"""
    lvl = _hand_res(status='level_only', show=False, do_g2=True, r2=-0.21,
                    entries=[_entry(0, 'f' * 64, status='level_only', r2=-0.21)])
    rec = bw.validation_record(lvl, lvl['_history'])
    title = bw.VERDICT_TITLE['level_only'] + '（驗證 R² -0.21，≤ 0）'
    view = bw.validation_view(lvl, rec)
    text = _text(view)
    assert '結論：' + title in text and '舊規則判' not in text, text
    assert bw.PRED_TEXT['level_only'].format(margin='10%', floor=0.0) in text
    assert bw.G2_HEAD + '未觸發——' in text                                                  # 照存的殘差結果：關係檢查有做
    cards_view = bw.lab_result_cards(lvl, rec)
    cards = _cards(cards_view)
    assert title in _text(cards[0]) and cards[0].className.split()[-1] == 'unknown'
    assert '不做' not in _text(cards[1]) and bw.CARD_G3_Y_OFF in _text(cards[2])
    assert '預測值' not in {t.name for t in bw.lab_validation_figure(lvl).data}
    detail = bw.lab_batch_detail(lvl, 0)
    pred = next(s for s in _strings(detail) if s.startswith('不顯示'))
    assert pred == '不顯示——兩個最簡單的猜法都贏 10% 以上，但驗證批的 R² 沒有大於 0（暫定），還不能算有預測力', pred
    line = bw.PRED_TEXT['level_only']
    assert line.count('：') == 1 and '還不如' not in line
    main = ' '.join(_outside_details(v) for v in (view, cards_view, detail))
    assert not [w for w in ('G1', 'Ŷ', 'GSI', 'leverage', 'CV+', 'T²', 'SPE') if w in main], main
    new = [bw.VERDICT_TITLE['level_only'], bw.LEVEL_ONLY_NO_R2, bw.OLD_RULE_TAG, bw.PRED_TEXT['show'], line, bw.R2_HELP,
           bw.CARD1_AUDIT_SHOW, bw.PRED_RATIO_TEXT, bw.PRED_CORR_TEXT, bw.PRED_CORR_CONST, bw.PRED_SPREAD_NA,
           *bw.PRED_SPREAD_WHY.values(), bw.PRED_SPREAD_FEW, bw.PRED_CONST_TEXT, bw.PRED_CONST_CORR, bw.LEVEL_DIR_TEXT,
           bw.LEVEL_SWING_TEXT, bw.LEVEL_FLAT_TEXT, bw.BACK_LEAD, bw.BACK_LEAD_SOME, bw.ALT_SCORE_TEXT, bw.BACK_NONFINITE,
           bw.BACK_NONE, bw.VALID_KEPT_8_TEXT, bw.KEPT_OUT_TEXT, bw.KEPT_OUT_SPREAD, bw.KEPT_OUT_CORR, bw.KEPT_OUT_CONST,
           bw.KEPT_OUT_NONE, bw.ALT_TECH, bw.OLD_RULE_TITLE, bw.OLD_RULE_SAVED_STATUS, bw.VALIDATE_INTRO,
           bw.GOLD_REASONS['lab_error'], bw.GOLD_TAGS['lab_error'], bw.VALID_OUTLIER_NAME, bw.VALID_OUTLIER_HOVER,
           bw.LAB_ERROR_DONE, bw.LAB_ERROR_RELABEL, bw.LAB_ERROR_BASIS, bw.FILTER_VALID_HEAD, bw.FILTER_VALID_SPEC,
           bw.FILTER_VALID_FLAG, bw.CONFIRM_VALID_BY_VALUE_TEXT, bw.DQ_VALID_OUTLIER, bw.VALID_KEPT_TEXT,
           bw.VALID_BOX_OUTLIER_TEXT, *bw.VALID_UNUSUAL_WHAT.values(), bw.GOLD_INTRO, bw.VALID_NOTE, bw.SCORE_HELP,
           bw.RECOMMEND_RULE, bw._STEP_HELP[5], bw.OVERVIEW_ROWS[5][0]]
    assert all(_paren_depth(s) <= 1 for s in new), [s for s in new if _paren_depth(s) > 1]
    assert not [s for s in new if '實際' in s]
    assert '抓不到' not in bw.VERDICT_TITLE['level_only'] and '整體水準' not in bw.VERDICT_TITLE['level_only']


def test_old_rule_conclusions_in_saved_models_are_shown_under_the_new_rule_and_left_untouched(monkeypatch):
    """T-F1-7 WHY（F1 §11 第 5 件）：歷史分析打開 F1 之前存的模型時，「有一點預測力」與「之後驗證其他資料與即時會顯示預測值」都已經
    不成立；要照現在的規則寫、說明保存時是舊規則，而且不能改到存的內容。門檻是暫定、可設定的：F1 之後存的結論照存的時候的門檻顯示，
    F1 之前存的照「同一頁決定收不收預測值的那一份」的門檻換算，標題、預測值那一句、收不收才會用同一個門檻。標題寫「驗證 R² 0.00」、
    下一行預測值那一句寫「R² 也大於 0」會讀成矛盾；結論旁的 R² 要和結論在門檻的同一側。既有測試沒有覆蓋。"""
    import copy
    import dataclasses
    base = bw.DEFAULT

    def at(floor):
        monkeypatch.setattr(bw, 'DEFAULT', dataclasses.replace(base, batch_skill_r2_floor=floor))
    old = _hand_res(status='some_skill', show=True, do_g2=True, r2=-0.21,
                    entries=[_entry(0, 'f' * 64, status='some_skill', r2=-0.21)])
    rec = bw.validation_record(old, old['_history'])
    kept = copy.deepcopy(old['holdout'])
    text = _text(bw.validation_view(old, rec, saved=True))
    tag = bw.OLD_RULE_TAG.format(old='有一點預測力')
    assert '結論：' + bw.VERDICT_TITLE['level_only'] + '（驗證 R² -0.21，≤ 0；' + tag + '）' in text, text
    assert bw.PRED_TEXT['level_only'].format(margin='10%', floor=0.0) in text
    assert '之後驗證其他資料與即時會顯示預測值' not in text
    assert bw.OLD_RULE_SAVED_STATUS.format(old='有一點預測力', floor=0.0) in text
    assert '未觸發——可判斷 6／6 批' in text                                                    # 其他數字是保存時算的
    assert old['holdout'] == kept and rec['current']['status'] == 'some_skill'               # 只換算、不改
    card = _cards(bw.lab_result_cards(old, rec))[0]
    assert card.className.split()[-1] == 'unknown' and '預測值' not in {t.name for t in bw.lab_validation_figure(old).data}
    below = _hand_res(status='below_last', show=False, do_g2=True, r2=-0.5,
                      entries=[_entry(0, 'f' * 64, status='below_last', r2=-0.5)])
    cur = bw.current_verdict(below['holdout'])
    assert cur['do_g2'] is True and cur['rule_changed'] is False
    below_text = _text(_f1_view(below, saved=True))
    assert bw.OLD_RULE_TITLE not in below_text and '舊規則判' not in below_text
    vt = bw.verdict_title
    assert vt({'status': 'some_skill', 'model': {'r2': 0.3}, 'min_r2': 0.5}) == '有一點預測力（驗證 R² 0.30，< 0.5）'
    assert vt({'status': 'skill', 'model': {}, 'min_r2': 0.5}) == '有預測力'                  # 沒有 r2 鍵不換算
    assert vt({'status': 'level_only', 'model': {'r2': None}, 'min_r2': 0.5}) == (
        bw.VERDICT_TITLE['level_only'] + '（' + bw.LEVEL_ONLY_NO_R2 + '）')
    before = {'status': 'some_skill', 'model': {'r2': 0.2}, 'min_r2': 0.5}                    # F1 之前存的（沒有 r2_floor）
    after = {**before, 'r2_floor': 0.0}                                                       # F1 之後存的
    at(0.3)                                                                                   # 門檻日後改了
    assert vt(before) == bw.VERDICT_TITLE['level_only'] + '（驗證 R² 0.20，≤ 0.3；' + tag + '）'
    assert vt(after) == '有一點預測力（驗證 R² 0.20，< 0.5）'                                   # 照存的
    at(0.1)
    assert vt({'status': 'level_only', 'model': {'r2': 0.2}, 'min_r2': 0.5, 'r2_floor': 0.3}) == (
        bw.VERDICT_TITLE['level_only'] + '（驗證 R² 0.20，≤ 0.3）')
    saved03 = _hand_res(status='level_only', show=False, do_g2=True, r2=0.2, r2_floor=0.3,
                        entries=[_entry(0, 'f' * 64, status='level_only', r2=0.2, r2_floor=0.3)])
    text03 = _text(_f1_view(saved03))
    assert bw.PRED_TEXT['level_only'].format(margin='10%', floor=0.3) in text03
    assert '沒有大於 0.1' not in text03 and bw.OLD_RULE_TITLE not in text03
    # 獨立驗證者 1 補（S4）：R² 的說明那一句寫的門檻也要是做出這個結論用的（存的 0.3），不是現在的設定（0.1）
    assert bw.R2_HELP.format(margin='10%', r2=0.5, floor=0.3) in text03
    at(0.3)                                                                                   # (i) current_verdict 也讀本模組的 DEFAULT
    ci = bw.current_verdict(_hand_res(status='some_skill', show=True, do_g2=True, r2=0.2)['holdout'])
    assert (ci['status'], ci['show_prediction'], ci['r2_floor'], ci['rule_changed']) == ('level_only', False, 0.3, True)
    at(0.0)                                                                                   # (ii) 換算用同一頁那一份結論的門檻
    assert vt(before, floor=0.3) == bw.VERDICT_TITLE['level_only'] + '（驗證 R² 0.20，≤ 0.3；' + tag + '）'
    assert vt(after, floor=0.3) == '有一點預測力（驗證 R² 0.20，< 0.5）'                       # F1 之後存的不看 floor
    at(0.3)
    assert vt(before, floor=0.0) == '有一點預測力（驗證 R² 0.20，< 0.5）'
    old2 = _hand_res(status='some_skill', show=True, do_g2=True, r2=0.2,                     # (iii) 歷史分析、現在 0.3
                     entries=[_entry(0, 'f' * 64, status='some_skill', r2=0.2)])
    rec2 = bw.validation_record(old2, old2['_history'])
    title2 = bw.VERDICT_TITLE['level_only'] + '（驗證 R² 0.20，≤ 0.3；' + tag + '）'
    text2 = _text(bw.validation_view(old2, rec2, saved=True))
    hidden2 = bw.PRED_TEXT['level_only'].format(margin='10%', floor=0.3)
    assert '結論：' + title2 in text2 and hidden2 in text2
    assert bw.OLD_RULE_SAVED_STATUS.format(old='有一點預測力', floor=0.3) in text2
    card2 = _text(_cards(bw.lab_result_cards(old2, rec2))[0])
    assert title2 in card2 and hidden2.replace('預測值：', '', 1) in card2
    at(0.0)                                                                                   # (iv) 剛過門檻的 R² 不印在門檻上
    assert vt({'status': 'some_skill', 'model': {'r2': 0.004}, 'min_r2': 0.5, 'r2_floor': 0.0}) == (
        '有一點預測力（驗證 R² 0.01，< 0.5）')
    assert vt({'status': 'some_skill', 'model': {'r2': 0.302}, 'min_r2': 0.5, 'r2_floor': 0.3}) == (
        '有一點預測力（驗證 R² 0.31，< 0.5）')
    assert vt({'status': 'some_skill', 'model': {'r2': 0.0099}, 'min_r2': 0.5}) == '有一點預測力（驗證 R² 0.01，< 0.5）'
    assert vt({'status': 'level_only', 'model': {'r2': -0.004}, 'min_r2': 0.5, 'r2_floor': 0.0}) == (
        bw.VERDICT_TITLE['level_only'] + '（驗證 R² -0.01，≤ 0）')


def test_step6_value_filter_never_excludes_validation_batches_and_lab_errors_need_a_person(gold_ws, monkeypatch):
    """T-F1-8 WHY（R-27 第 1 點）：驗證批依化驗值排除，可能等於把難猜的批拿掉、讓成績偏好看（模型追得到那幾批時也可能反過來）；上線後
    規格外的批也一樣要猜，規格外也不代表化驗值錯了。化驗錯誤要人查過紀錄、留下原因與確認人才排除；改了原因，舊的確認就不能再用。第⑥關
    最上面那一句也要說同一條規則，不能一面叫人「排除不合格的批」、一面在下面寫驗證用的批不依化驗值排除（頁首總覽那一列由既有的
    test_header_maps_… 鎖）。既有 test_step6_value_filter_uses_the_spec…（改期望值、加一份資料）測界限只用建模用的批、按篩選後的排除清單
    與原因；這條測驗證批的標示、訊息與新按鈕。"""
    q1 = gold_ws('驗證批只標示')
    tok = _cut(q1, _settings(q1), ['P01', 'P02', 'P03'])[0]
    vf = bw.value_filter(tok, None)                                                          # (a) 沒有規格
    assert vf['flagged'] == [_sid(55)] and vf['spec_kept'] == []
    _v, _w, msg, _s = _edit(monkeypatch, 'bw-gold-filter', tok, q1, excluded=[_sid(3)], why={_sid(3): 'manual'})
    assert '驗證用的批不排除——明顯離群的 1 批只在圖上標出（' in _text(msg) and _local(55) in _text(msg)
    assert '排除框選的批（化驗錯誤）' in _text(msg) and not _red(msg)
    qs = gold_ws('驗證批規格外', spec={'spec_low': 45.0, 'spec_high': 55.0})                 # (b) 規格 45～55
    toks = _cut(qs, _settings(qs), ['P01', 'P02', 'P03'])[0]
    assert bw.value_filter(toks, bw.spec_limits(qs))['spec_kept'] == [_sid(55)]
    said = _text(_edit(monkeypatch, 'bw-gold-filter', toks, qs)[2])
    assert '規格外的 1 批照樣拿來驗證（' + _local(55) + '）' in said, said
    assert '明顯離群的 1 批只在圖上標出（' + _local(55) in said                               # 同一批兩句列同一個日期
    done = _text(_edit(monkeypatch, 'bw-gold-filter', toks, qs, excluded=[_sid(55)], why={_sid(55): 'manual'})[2])
    assert '照樣拿來驗證' not in done and '只在圖上標出' not in done                         # 已排除的不再說
    fig, _d = callback('_bw_gold_view')(tok, [], {})                                         # (c) 圖上的橘色菱形
    flag = [t for t in fig.data if t.name == bw.VALID_OUTLIER_NAME]
    assert len(flag) == 1 and list(flag[0].x) == [_local(55)]
    assert len(next(t for t in fig.data if t.name == '合格基準（Gold）').x) == 59
    # 獨立驗證者 2（畫面）：多了「驗證用、化驗值明顯離群（只標示）」這一條，圖例變長，原本放在圖下（y −0.2）時在 1280 寬和橫軸標題
    # 「取樣時間（當地時間）」疊在一起。照第⑦關一對一圖的作法釘在整張圖的上緣（yref container、y 1、往下排），上邊界放得下一列圖例
    # （約 29 像素）再留 8 像素；折成兩列時 plotly 自己撐大上邊界。重疊要在瀏覽器量，單元測試量不到，所以鎖寫法
    lay = fig.layout
    assert lay.legend.yref == 'container' and lay.legend.y == 1 and lay.legend.yanchor == 'top', lay.legend
    assert lay.margin.t >= 29 + 8, lay.margin
    fig2, _d = callback('_bw_gold_view')(tok, [_sid(55)], {_sid(55): 'lab_error'})
    assert not [t for t in fig2.data if t.name == bw.VALID_OUTLIER_NAME]
    assert '化驗錯誤（人工確認）' in str(next(t for t in fig2.data if t.name == '排除').customdata)
    value, why, msg, selected = _edit(monkeypatch, 'bw-gold-lab-error', tok, q1, selected=_box(_sid(55)))   # (d)
    assert value == [_sid(55)] and why == {_sid(55): 'lab_error'} and selected is None
    assert '已排除 1 批（化驗錯誤）' in _text(msg) and '確認依據／紀錄編號' in _text(msg) and not _red(msg)
    value2, why2, msg2, _s = _edit(monkeypatch, 'bw-gold-lab-error', tok, q1, selected=_box(_sid(10)), excluded=[_sid(10)],
                                   why={_sid(10): 'outlier'})
    assert value2 == [_sid(10)] and why2 == {_sid(10): 'lab_error'} and '另 1 批改記成化驗錯誤' in _text(msg2)
    nothing = _edit(monkeypatch, 'bw-gold-lab-error', tok, q1, selected=None)
    assert nothing[0] is no_update and _red(nothing[2])
    labels = {o['value']: o['label'] for o in callback('_bw_gold_labels')(why, tok)}
    assert labels[_sid(55)].endswith('（化驗錯誤）')
    reviewed = callback('_bw_dqi')(1, tok, ['mean'])[1]                                      # (e) 確認時再擋一次
    for reason in ('outlier', 'spec'):
        store, err = _confirm(monkeypatch, tok, [_sid(55)], {_sid(55): reason}, reviewed=reviewed)
        assert store is no_update and _red(err), reason
        assert '驗證用的批不能只因為化驗值在規格外或明顯離群就排除' in _text(err) and _local(55) in _text(err)
    store_lab = _confirm(monkeypatch, tok, [_sid(55)], {_sid(55): 'lab_error'}, reviewed=reviewed)[0]
    assert store_lab['excluded'] == {_sid(55): 'lab_error'}
    assert _confirm(monkeypatch, tok, [_sid(10)], {_sid(10): 'outlier'}, reviewed=reviewed)[0]['excluded'] == {
        _sid(10): 'outlier'}                                                                  # 建模用的照舊可以
    assert bw.DQ_VALID_OUTLIER in _text(bw.data_check_view(bw.data_check(tok, ['mean'])))    # (f)
    assert bw._manual_out(tok, {'excluded': {_sid(10): 'lab_error', _sid(5): 'outlier'}}) == 1   # (g)
    store_all = _confirm(monkeypatch, tok, reviewed=reviewed)[0]                              # (h) 不排除第 55 天
    kept_text = _text(callback('_bw_gold_result')(store_all, tok))
    assert bw.VALID_KEPT_TEXT.format(k=1, times=_local(55)) in kept_text and '是用框選或人工排除排掉的' not in kept_text
    cleared = _cleared_by('bw-gold-why')                                                      # (i) 只改原因也讓確認失效
    assert 'bw-gold' in cleared and cleared['bw-gold'] is None
    store_box = _confirm(monkeypatch, tok, [_sid(55)], {_sid(55): 'box'}, reviewed=reviewed)[0]   # (j) 框選排除：不硬擋、提醒
    assert store_box['excluded'] == {_sid(55): 'box'}
    want = bw.VALID_BOX_OUTLIER_TEXT.format(k=1, what='明顯離群', times=_local(55))
    boxed_text = _text(callback('_bw_gold_result')(store_box, tok))
    assert want in boxed_text and (want, 'warning') in bw.gold_result(tok, store_box)
    # 獨立驗證者 1 補（S2）：排掉的批不能又被說成「沒有排除、當一般的驗證批算」（兩則提醒互相矛盾）；從下拉直接勾的人工排除也要提醒
    assert bw.VALID_KEPT_TEXT.format(k=1, times=_local(55)) not in boxed_text
    store_manual = _confirm(monkeypatch, tok, [_sid(55)], {_sid(55): 'manual'}, reviewed=reviewed)[0]
    assert (want, 'warning') in bw.gold_result(tok, store_manual)
    vals = [56.0 if d == 57 else _gold_value(d) for d in range(GOLD_DAYS)]                   # (k) 規格外的驗證批被框掉
    qk = gold_ws('規格外的驗證批', vals, spec={'spec_low': 45.0, 'spec_high': 55.0})
    tokk = _cut(qk, _settings(qk), ['P01', 'P02', 'P03'])[0]
    assert _sid(57) not in bw.valid_outliers(tokk)                                           # 前提：不算明顯離群
    assert _sid(57) in bw.value_filter(tokk, bw.spec_limits(qk))['spec_kept']                # 前提：在規格外
    store_k = _confirm(monkeypatch, tokk, [_sid(57)], {_sid(57): 'box'})[0]
    assert bw.VALID_BOX_OUTLIER_TEXT.format(k=1, what='在規格外或明顯離群', times=_local(57)) in _text(
        callback('_bw_gold_result')(store_k, tokk, qk))
    assert '是用框選或人工排除排掉的' not in _text(callback('_bw_gold_result')(store_k, tokk))
    assert '驗證用的批不依化驗值排除' in bw._STEP_HELP[5] and '不合格或不正常' not in bw._STEP_HELP[5]   # (l)


def _p03_zero(grid):
    """第 52 天那一批的 24 小時 P03 整天是 0（同 test_step8_call_site… (b) 的區域函式，F1 T-F1-9 (f) 照抄）。"""
    grid.loc[grid.index[fx.row_of(_local(51)):fx.row_of(_local(52))], 'P03'] = 0.0


def _recount(tok, job, model, valid_alt):
    """T-F1-9 的獨立重算：照時間把 valid_alt 放進「前一批化驗值」的序列（不在 valid_alt 的不在序列裡），模型與全期平均只用建模用的批。"""
    c = bw._CUT[tok]
    m, cols = bw._MODELS[model][:2]
    split = bw._MODEL_META[model]['gold']['split']
    where = {s: i for i, s in enumerate(c['batch_ids'])}
    X = bw._JOBS[job]['xs'][cols].to_numpy(dtype=float)[[where[s] for s in valid_alt]]
    ok = np.isfinite(X).all(axis=1)
    evaluated = [s for s, f in zip(valid_alt, ok) if f]
    seq = bw.fs.holdout_sequence(c['batch_ids'], train_ids=split['train_ids'], dropped_ids=split['train_dropped_shared_ids'],
                                 valid_ids=valid_alt, evaluated_ids=evaluated)
    yhat = [b['yhat'] for b in bw.score_batches(m, X[ok])['batches']]
    y_seq = np.asarray(c['y'], dtype=float)[[where[s] for s in seq['ids']]]
    return bw.fs.holdout_skill(y_seq, seq['eval_idx'], seq['mean_idx'], yhat), seq['ids']


def _same_scores(a, b):
    for key in ('model', 'last_value', 'mean'):
        assert a[key]['rmse'] == pytest.approx(b[key]['rmse'], rel=1e-12), key
    assert a['n_valid'] == b['n_valid']


def test_step8_lists_scores_with_excluded_batches_put_back_and_without_kept_outliers(gold_ws, monkeypatch, val_logs,
                                                                                    tmp_path):
    """T-F1-9 WHY（R-27 第 1 點「同時列出含與不含」；F1 §11 第 9 件）：看著化驗值把驗證期怪的批排掉，成績可能因此變好看；放回來一起算
    的成績要寫在旁邊，放回來的化驗值要當下一批的「前一批化驗值」（含＝當成真的化驗值），和建模用的批共用製程資料的不能放回來；明顯
    離群而沒排除的批，要看得到「不算它們」差多少。兩組都只是對照，正式結論照確認的合格基準。既有 T-W3b-2 測正式那一組的序列，這條測
    對照的兩組。"""
    from frontend import batch_analysis as archive
    q = gold_ws('放回來')                                                                     # (a)
    out = {_sid(10): 'lab_error', _sid(55): 'lab_error', _sid(58): 'manual'}   # 另排除建模用的第 10 天：放回來不能拿錯集合
    tok, job, store, model = _direct_model(monkeypatch, q, excluded=list(out), why=out)
    vtok, view = _validate(monkeypatch, model, tok, job, store)
    assert vtok is not None, _text(view)
    res = bw._SCORES[vtok]
    assert res['holdout']['n_valid'] == 9 and res['holdout']['verdict']['status'] == 'too_few'
    assert not {_sid(55), _sid(58)} & set(res['holdout_ids'])
    assert res['holdout']['verdict']['r2_floor'] == 0.0 and res['_history']['current']['r2_floor'] == 0.0
    back = res['valid_excluded_back']
    assert back['ids'] == [_sid(55), _sid(58)] and back['reasons'] == {_sid(55): 'lab_error', _sid(58): 'manual'}
    assert back['shared'] == [] and back['nonfinite'] == [] and back['holdout']['n_valid'] == 11
    split = bw._MODEL_META[model]['gold']['split']
    alt = [s for s in bw._CUT[tok]['batch_ids'] if s in set(split['valid_ids']) | {_sid(55), _sid(58)}]
    want, want_ids = _recount(tok, job, model, alt)
    _same_scores(back['holdout'], want)
    assert back['holdout_ids'] == want_ids
    assert res['valid_outliers_kept']['ids'] == []                                           # 第 55 天已排除：不重複拿掉
    text = _text(view)
    assert '把驗證期在第⑥關排除的 2 批（化驗錯誤 1 批、人工排除 1 批）放回來一起算（共 11 批）' in text, text
    assert '這只供對照，正式結論照上面' in text and bw.ALT_TECH in text and bw.ALT_TECH not in _outside_details(view)
    _to_folder(monkeypatch, tmp_path / 'batch_analyses')                                     # (d) 存檔格式相容
    saved = _finish(monkeypatch, model, vtok, _screen(q, tok, job, store))
    assert saved[0] == 'analysis', saved
    report = archive.read_report(tmp_path / 'batch_analyses', saved[1])
    assert report['results']['valid_excluded_back']['ids'] == [_sid(55), _sid(58)]
    qb = gold_ws('交界', at={SPLIT_DAY: '03:50'})                                             # (b) 交界
    edge = _sid(SPLIT_DAY, '03:50')
    tok1, job1, store1, model1 = _direct_model(monkeypatch, qb, excluded=[edge], why={edge: 'manual'})
    vtok1, view1 = _validate(monkeypatch, model1, tok1, job1, store1)
    b1 = bw._SCORES[vtok1]['valid_excluded_back']
    assert b1['ids'] == [] and b1['shared'] == [edge] and b1['holdout'] is None, b1
    assert bw.BACK_NONE.format(k=1) in _text(view1)
    two = {edge: 'manual', _sid(58): 'manual'}
    tok2, job2, store2, model2 = _direct_model(monkeypatch, qb, excluded=list(two), why=two)
    vtok2, view2 = _validate(monkeypatch, model2, tok2, job2, store2)
    res2 = bw._SCORES[vtok2]
    b2 = res2['valid_excluded_back']
    n2 = res2['holdout']['n_valid'] + 1
    assert b2['ids'] == [_sid(58)] and b2['shared'] == [edge] and b2['holdout']['n_valid'] == n2, b2
    assert bw.BACK_LEAD_SOME.format(k=2, why='人工排除 2 批', s=1, m=1, n=n2) in _text(view2)
    assert '把驗證期在第⑥關排除的 2 批' not in _text(view2)
    qc = gold_ws('不算明顯離群')                                                               # (c) 第 55 天沒排除
    tokc, jobc, storec, modelc = _direct_model(monkeypatch, qc)
    vtokc, viewc = _validate(monkeypatch, modelc, tokc, jobc, storec)
    resc = bw._SCORES[vtokc]
    kept = resc['valid_outliers_kept']
    assert kept['ids'] == [_sid(55)] and kept['local'] == [_local(55)]
    assert kept['holdout']['n_valid'] == 10 and kept['holdout']['pred']['n'] == 10
    splitc = bw._MODEL_META[modelc]['gold']['split']
    want_c, ids_c = _recount(tokc, jobc, modelc, [s for s in splitc['valid_ids'] if s != _sid(55)])
    _same_scores(kept['holdout'], want_c)
    assert _sid(55) not in ids_c                                                             # 也不當下一批的「前一批化驗值」
    p = kept['holdout']['pred']
    textc = _text(viewc)
    assert bw.VALID_KEPT_8_TEXT.format(k=1, times=_local(55)) in textc and '不算這 1 批時（共 10 批）' in textc
    assert bw.KEPT_OUT_SPREAD.format(ratio=bw._ratio_text(p['sd_ratio'], floor=p['constant'])) in textc
    assert resc['valid_excluded_back'] is None and '驗證期在第⑥關排除的' not in textc
    real_skill, real_fit = bw.fs.holdout_skill, bw.fit_residual_monitor                     # (e) 新結論照做關係檢查
    fits: list = []

    def level_only(*a, **k):
        h = real_skill(*a, **k)
        return {**h, 'verdict': {**h['verdict'], 'status': 'level_only', 'show_prediction': False, 'do_g2': True,
                                 'beats_last': True, 'beats_mean': True}}
    monkeypatch.setattr(bw.fs, 'holdout_skill', level_only)
    monkeypatch.setattr(bw, 'fit_residual_monitor', lambda *a, **k: fits.append(1) or real_fit(*a, **k))
    res_e = bw.validate_lab_model(modelc, tokc, jobc, storec, by='王小明')[1]
    assert fits and 'skipped' not in res_e['y_monitor']['residual'], res_e['y_monitor']
    monkeypatch.setattr(bw.fs, 'holdout_skill', real_skill)
    q_cv = gold_ws('放回來的指標算不出', edit=_p03_zero)                                       # (f) 放回來的批指標算不出
    cv = {_sid(52): 'manual'}
    tf, jf, sf, mf = _direct_model(monkeypatch, q_cv, stats=('mean', 'cv'), excluded=list(cv), why=cv)
    vf_tok, view_f = _validate(monkeypatch, mf, tf, jf, sf)
    rf = bw._SCORES[vf_tok]
    bf = rf['valid_excluded_back']
    assert rf['skipped_nonfinite'] == [] and bf['ids'] == [_sid(52)] and bf['nonfinite'] == [_sid(52)]
    assert _sid(52) in bf['holdout_ids'] and bf['holdout']['n_valid'] == rf['holdout']['n_valid']
    assert bw.BACK_NONFINITE.format(f=1) in _text(view_f)
    other = {_sid(57): 'manual'}
    tg, jg, sg, mg = _direct_model(monkeypatch, q_cv, stats=('mean', 'cv'), excluded=list(other), why=other)
    vg_tok, view_g = _validate(monkeypatch, mg, tg, jg, sg)
    rg = bw._SCORES[vg_tok]
    assert rg['skipped_nonfinite'] == [_sid(52)] and rg['valid_excluded_back']['ids'] == [_sid(57)]
    assert rg['valid_excluded_back']['nonfinite'] == [] and '放回來的批裡有' not in _text(view_g)   # 只數放回來的批


def test_step8_shows_prediction_spread_constant_warning_and_why_it_is_not_predictive():
    """T-F1-10 WHY（R-30 第 2 點；R-26 第 2 點那兩句）：常數預測、方向對但整體偏高或偏低、方向對但起伏太大、批與批之間猜到的很少，這幾種
    「為什麼還不能算」要讓分析師看得到，而且每一句只寫在它出現時一定成立的事——起伏和化驗值一樣大的模型不能被說成「高低幅度差很多」；
    起伏太大的模型不能被說成「偏差校正救不了」；預測幾乎是常數不能直接說成「沒有用到製程指標」，也可能是製程指標本來就變化不大或有
    離群的化驗值；「不到化驗值的 X%」的 X 要是判成常數時用的門檻，而且不能取整；起伏小的模型照樣印相關；印出來的相關不能和旁邊「相關
    不到 0.4」打架；相關接近 0 時不能印「-0.00」；相關只是稍微正的時候不能說「方向有抓到」；新結論而相關高時，不能說「猜到的很少」；
    常數那一則要寫成和化驗值比的相對說法（一批化驗值打錯也能讓幾乎全猜對的模型的起伏比掉到 5% 以下）；兩句原因句在驗證頁也出現，
    不能寫「驗證批自己的平均」；「不算這幾批」那一組判成常數時，它的相關也只能當參考；對照句裡同一個 R² 不能印兩種數。既有測試沒有
    覆蓋。"""
    def shown(pred, *, status='skill', r2=0.9, r2_floor=None, kept=None, drop_pred=False):
        show = status in ('skill', 'some_skill')
        res = _hand_res(status=status, show=show, do_g2=status not in ('too_few', 'none', 'below_mean'), r2=r2,
                        r2_floor=r2_floor)
        if not drop_pred:
            res['holdout']['pred'] = pred
        if kept is not None:
            res['valid_outliers_kept'] = kept
        return _text(_f1_view(res))
    a = shown({'n': 6, 'sd_ratio': 0.13, 'corr': -1e-17, 'constant': False, 'reason': None})                   # (a)
    assert bw.PRED_RATIO_TEXT.format(ratio='0.13') in a and bw.PRED_CORR_TEXT.format(corr='0.00') in a
    assert '-0.00' not in a
    lines = _text(bw.pred_spread_lines({**_hand_res()['holdout'],
                                        'pred': {'n': 6, 'sd_ratio': 0.13, 'corr': 0.2, 'constant': False, 'reason': None}}))
    assert lines and '實際' not in lines
    b = shown({'n': 6, 'sd_ratio': 0.0, 'corr': None, 'constant': True, 'reason': 'const'})                    # (b)
    assert bw.PRED_CORR_CONST in b and bw.PRED_CONST_TEXT.format(pct='5%') in b and bw.PRED_CONST_CORR not in b
    assert all(w in bw.PRED_CONST_TEXT for w in ('可能是', '也可能是', '明顯離群'))
    assert bw.PRED_CONST_TEXT.startswith('和化驗值的起伏比起來，模型預測幾乎是常數')
    b1 = shown({'n': 6, 'sd_ratio': 0.0499, 'corr': None, 'constant': True, 'reason': 'const'})
    assert '化驗值的 0.049 倍' in b1 and '0.050 倍' not in b1
    b2 = shown({'n': 27, 'sd_ratio': 0.07, 'corr': None, 'constant': True, 'reason': 'const', 'const_max': 0.1})   # (b2)
    assert bw.PRED_CONST_TEXT.format(pct='10%') in b2 and '不到化驗值的 5%' not in b2
    b2b = shown({'n': 27, 'sd_ratio': 0.022, 'corr': None, 'constant': True, 'reason': 'const', 'const_max': 0.025})
    assert bw.PRED_CONST_TEXT.format(pct='2.5%') in b2b and '不到化驗值的 2%' not in b2b
    b3 = shown({'n': 27, 'sd_ratio': 0.03, 'corr': 0.6, 'constant': True, 'reason': 'const', 'const_max': 0.05})    # (b3)
    assert bw.PRED_CORR_TEXT.format(corr='0.60') in b3 and bw.PRED_CONST_TEXT.format(pct='5%') + bw.PRED_CONST_CORR in b3
    assert bw.PRED_CORR_CONST not in b3
    DIR, SWING, FLAT = (s.format(dmin=0.4) for s in (bw.LEVEL_DIR_TEXT, bw.LEVEL_SWING_TEXT, bw.LEVEL_FLAT_TEXT))   # (c)
    for s in (DIR, SWING):
        assert '被評的這幾批自己的平均' in s and '驗證批自己的平均' not in s

    def reason(status, r2, q, r, **kw):
        return shown({'n': 27, 'sd_ratio': q, 'corr': r, 'constant': False, 'reason': None}, status=status, r2=r2, **kw)
    full = reason('none', -0.67, 0.38, 0.62)
    assert DIR in full and SWING not in full and FLAT not in full
    hi = reason('level_only', -0.35, 1.0, 0.99)
    assert DIR in hi and '猜到的很少' not in hi
    mid = reason('level_only', -0.30, 0.9, 0.6)
    assert DIR in mid and SWING not in mid
    noisy = reason('level_only', -0.12, 1.0, 0.45)
    assert SWING in noisy and '整體偏高或偏低' not in noisy and '校正偏差的做法' not in noisy
    assert '只把整段扣掉一個固定的偏差' in SWING and '這一版還沒有' in SWING and '救不了' not in SWING and '就算' not in SWING
    assert FLAT in reason('level_only', -0.21, 0.13, 0.0)
    for text in (reason('none', -0.5, 0.5, 0.35), reason('none', 0.1, 0.38, 0.62),
                 shown({'n': 27, 'sd_ratio': 0.01, 'corr': 0.0, 'constant': True, 'reason': 'const'}, status='level_only',
                       r2=-0.21),
                 reason('too_few', -0.21, 0.13, 0.0)):
        assert DIR not in text and SWING not in text and FLAT not in text
    title03 = bw.VERDICT_TITLE['level_only'] + '（驗證 R² 0.10，≤ 0.3）'                     # 門檻設成正的
    pos = reason('level_only', 0.1, 0.55, 0.6, r2_floor=0.3)
    assert DIR not in pos and SWING not in pos and FLAT not in pos and title03 in pos
    pos_flat = reason('level_only', 0.1, 0.3, 0.35, r2_floor=0.3)
    assert FLAT in pos_flat and title03 in pos_flat
    edge = reason('level_only', -0.21, 0.13, 0.3999)                                          # 相關印在 0.4 的交界
    assert FLAT in edge and bw.PRED_CORR_TEXT.format(corr='0.39') in edge and '相關 0.40' not in edge
    edge4 = reason('level_only', -0.21, 0.13, 0.4)
    assert DIR in edge4 and bw.PRED_CORR_TEXT.format(corr='0.40') in edge4
    d = shown({'n': 6, 'sd_ratio': None, 'corr': None, 'constant': False, 'reason': 'flat'})                   # (d)
    assert bw.PRED_SPREAD_NA.format(why='這幾批的化驗值都一樣') in d
    few = shown({'n': 2, 'sd_ratio': None, 'corr': None, 'constant': False, 'reason': 'few'}, status='too_few')
    assert bw.PRED_SPREAD_NA.format(why='能評的批不到 3 批') in few and bw.PRED_SPREAD_FEW not in few
    few2 = shown({'n': 8, 'sd_ratio': 0.5, 'corr': 0.71, 'constant': False, 'reason': None}, status='too_few')
    assert bw.PRED_SPREAD_FEW in few2
    e = shown(None, drop_pred=True)                                                           # (e) F1 之前存的
    assert '高低起伏' not in e and '不算這' not in e
    const11 = {'n': 11, 'sd_ratio': 0.04, 'corr': None, 'constant': True, 'reason': 'const'}  # (f) 正式那一組像常數

    def kept_with(pred, status='skill', r2=0.8):
        alt = _hand_res(status=status, show=True, do_g2=True, r2=r2, r2_floor=0.0)['holdout']
        alt['n_valid'] = 10
        if pred is not None:
            alt['pred'] = pred
        return {'ids': ['x'], 'local': ['2025-02-25 04:00'], 'holdout': alt}
    f1 = shown(const11, kept=kept_with({'n': 10, 'sd_ratio': 0.76, 'corr': 0.9, 'constant': False, 'reason': None}))
    assert bw.PRED_CONST_TEXT.format(pct='5%') in f1
    assert bw.KEPT_OUT_SPREAD.format(ratio='0.76') + bw.KEPT_OUT_CORR.format(corr='0.90') in f1 and bw.KEPT_OUT_CONST not in f1
    f2 = shown(const11, kept=kept_with({'n': 10, 'sd_ratio': 0.0499, 'corr': None, 'constant': True, 'reason': 'const'}))
    assert bw.KEPT_OUT_SPREAD.format(ratio='0.049') in f2 and '、相關' not in f2 and bw.KEPT_OUT_CONST not in f2
    f3 = shown(const11, kept=kept_with({'n': 10, 'sd_ratio': 0.0499, 'corr': 0.3, 'constant': True, 'reason': 'const'}))
    assert (bw.KEPT_OUT_SPREAD.format(ratio='0.049') + bw.KEPT_OUT_CORR.format(corr='0.30') + bw.KEPT_OUT_CONST) in f3
    f4 = shown(const11, kept=kept_with(None))
    assert '不算這 1 批時（共 10 批）' in f4 and f4.count('預測值的高低起伏是化驗值的') == 1
    g = shown(const11, kept=kept_with(None, status='some_skill', r2=0.4996))                 # (f2) 對照句的 R² 只印一種
    assert '不算這 1 批時（共 10 批）：模型 R² 0.49，' in g and '；結論會是「有一點預測力」。' in g
    assert '模型 R² 0.50' not in g and '有一點預測力（驗證 R² ' not in g
    assert '模型 R² 0.01，' in shown(const11, kept=kept_with(None, status='some_skill', r2=0.004))


# ================================================================ F2：第⑦關加成分迴歸、係數縮小，專家組可匯入候選清單（施工圖 specs/F2.md 2.2 版
# §5.1 T-F2-5～T-F2-9；試點回報 R-30 第 1、3 點；使用者 2026-11-18 裁決 §12 第 1 題 (d)）。新函式、新常數、新 callback 一律在測試
# 函式裡經 bw 取：未改的程式上各條紅在 AttributeError／StopIteration（callback 找不到），不是 import 錯誤。

F2_TECH = ('PLS', 'GPR', 'Ridge', '脊迴歸', '偏最小平方', 'λ')   # 主畫面不得出現（技術名稱只放工程細節）


def test_candidate_text_matches_parameter_names_line_by_line():
    """T-F2-5 WHY（試點回報 R-30 第 3 點）：現場的清單常從 Excel 複製（一欄或連描述兩欄、前後有空白、大小寫不一）；對不上的要照列、
    不能默默丟掉或猜成別的點位（不分大小寫對到兩個時不猜；全形英數不轉半形，照列出來）；重複貼的照參數名稱記一次。既有測試沒有覆蓋
    （新函式）。"""
    p = bw.parse_candidates('P01\n p02 \nP99\nP01\t真空\n\n　P03　', ['P01', 'P02', 'P03'])
    assert p['matched'] == ['P01', 'P02', 'P03'] and p['case_fixed'] == ['p02'] and p['unmatched'] == ['P99'], p
    assert p['repeated'] == ['P01'] and p['n_names'] == 5, p
    assert bw.parse_candidates('ab', ['Ab', 'AB'])['unmatched'] == ['ab']          # 不分大小寫對到兩個：不猜
    assert bw.parse_candidates('Ab', ['Ab', 'AB'])['matched'] == ['Ab']            # 完全相同優先
    empty = bw.parse_candidates('', ['P01'])
    assert (empty['matched'], empty['unmatched'], empty['case_fixed'], empty['repeated'], empty['n_names']) == ([], [], [], [], 0)
    assert bw.parse_candidates('Ｐ０１', ['P01'])['unmatched'] == ['Ｐ０１']          # 不正規化，照列出來
    twice = bw.parse_candidates('P01\np01', ['P01'])
    assert twice['matched'] == ['P01'] and twice['repeated'] == ['P01'] and twice['case_fixed'] == [], twice


def _f2_state():
    """照 test_step7_views_pick_each_sentence_from_the_numbers 手組的 state（s、pca、step、rec 原樣），加 F2 的兩組、候選清單的成分迴歸
    與候選清單（T-F2-6 (a)）。回 (state, s)。"""
    model = {'rmse': 1.0, 'r2': 0.10, 'n': 29}
    blocks = [{'n_eval': 5, 'model': 1.0, 'last_value': 2.0, 'mean': 0.8}] * 5
    s = {'features': ['P01__mean'], 'n_features': 1, 'n_params': 1, 'n_batches': 30, 'folds': 5, 'model_kind': 'gpr',
         'reduce_warn': False, 'available': True, 'reason': None,
         'time': {'model': model, 'last_value': {'rmse': 2.0, 'r2': -1.0, 'n': 29}, 'mean': {'rmse': 0.8, 'r2': 0.0, 'n': 29},
                  'n_eval': 29, 'purged': 0, 'folds': 5, 'blocks': blocks},
         'interleaved': {'model': {'rmse': 0.5, 'r2': 0.35, 'n': 29}, 'n_eval': 29},
         'month': {'model': {'rmse': 0.9, 'r2': 0.05, 'n': 29}, 'n_months': 2, 'n_groups': 2, 'n_eval': 29, 'purged': 0,
                   'unavailable': None},
         'gap': 0.25, 'gap_warn': True, 'stability': {'kind': 'fixed', 'wins': 0, 'blocks': 5}}
    pca = {**s, 'method': 'pca', 'features': ['P02__mean'], 'gap': 0.1, 'gap_warn': False,
           'detail': {'n_components': 1, 'explained': 0.93},
           'stability': {'kind': 'selected', 'overlap': 0.6, 'first': ['P02'], 'second': ['P02', 'P05'],
                         'counts': {'P02': 5, 'P05': 2}}}
    step = {'method': 'stepwise', 'features': [], 'order': [], 'n_features': 0, 'n_params': 0, 'n_batches': 30, 'folds': 5,
            'available': False, 'reason': '沒有一個指標明顯有幫助，逐步迴歸沒有挑出任何指標。',
            'detail': {'p_values': {}, 'cap': 3}, 'reduce_warn': False}
    rec = {'group': 'all', 'kind': 'fallback', 'checks': {'all': {'a': False, 'b': False, 'c': True}},
           'reason': ('依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「全期平均」）好 1 成以上，還不能當成有預測力；選這組是為了'
                      '讓製程指標偏移檢查和下鑽能用（建模用的批至少是指標數的 2 倍，不必降維）。')}
    pls = {**s, 'method': 'pls', 'model_kind': 'pls', 'gap_warn': False,
           'tuned': {'kind': 'pls', 'param': 'n_components', 'value': 3, 'grid': [1, 2, 3, 4, 5], 'cv_rmse': [1.0] * 5,
                     'n': 30, 'r_min': 1}}
    ridge = {**s, 'method': 'ridge', 'model_kind': 'ridge', 'gap_warn': False,
             'tuned': {'kind': 'ridge', 'param': 'penalty', 'value': 0.1, 'grid': sorted(bw.fs.RIDGE_GRID, reverse=True),
                       'cv_rmse': [1.0] * 13, 'n': 30, 'r_min': 1}}
    cand_pls = {**pls, 'features': ['P01__mean']}
    cands = {'names': ['P01'], 'unmatched': ['P99'], 'case_fixed': ['p01'], 'dropped': [], 'repeated': [],
             'features': ['P01__mean'], 'duplicates': {}, 'kept_checks': False, 'n_imports': 1}
    groups = {'all': s, 'pca': pca, 'stepwise': step, 'pls': pls, 'ridge': ridge, 'cand_pls': cand_pls, 'expert': None}
    return {'groups': groups, 'scores': s, 'recommend': rec, 'candidates': cands}, s


def _score_table(view):
    table = next(c for c in _walk(view) if c.__class__.__name__ == 'Table')
    head = [_text(th) for th in _walk(table) if th.__class__.__name__ == 'Th']
    rows = [[_text(td) for td in tr.children] for tr in _walk(table)
            if tr.__class__.__name__ == 'Tr' and all(td.__class__.__name__ == 'Td' for td in tr.children)]
    return head, rows


def _details_text(view):
    """摺起來的「工程細節」裡的字（每一段一行）。"""
    from dash import html
    return '\n'.join(s for d in _walk(view) if isinstance(d, html.Details) for s in _strings(d))


def _rec_notice(view):
    """推薦那一則（wb.notice）的 className 與字。"""
    hit = next(c for c in _walk(view) if 'pg-notice' in str(getattr(c, 'className', '') or '')
               and ('推薦：' in _text(c) or '不推薦任何一組' in _text(c)))
    return hit.className, _text(hit)


def test_step7_gains_two_plain_named_groups_and_every_new_sentence_holds_where_it_shows():
    """T-F2-6 WHY：主畫面不出現技術名稱是既有規則（test_step7_computes_in_the_background…的 bad_words、test_batch_audit.py 的 JARGON）；
    新組要看得懂（「成分迴歸（看化驗值）」「係數縮小（全部一起用）」）又找得到對應的技術名稱（工程細節）；組代碼一定要有名字，不然畫面
    印出代碼；每一句新字只在它成立的條件下出現（F1 的標準：1.0 版有好幾句在建模用的批不到 10 批、匯入失敗時不成立，審查 A 必修 4、
    B 必修 4、B 建議修 3）；(d) 的預設在推薦句、成績表、採用的選項與預設上要一致、是橘框，推薦規則要寫出 (d)（2.2 版、定稿附註第 9 點）。
    既有測試沒有覆蓋（新畫面字）。"""
    fs = bw.fs
    state, s = _f2_state()
    # (a) 新的兩組、候選清單的成分迴歸：列的順序、格數、白話名稱、各句的條件
    view = bw.scores_view(state)
    main, tech = _outside_details(view), _details_text(view)
    head, rows = _score_table(view)
    order = [g for g in bw.AUTO_GROUPS + bw.CAND_GROUPS + ('expert',) if (state['groups'].get(g) or {}).get('available')]
    assert [r[0].replace('（推薦）', '') for r in rows] == [bw.GROUP_NAMES[g] for g in order], rows
    assert head == list(bw.SCORE_HEAD) and all(len(r) == len(head) for r in rows), (head, rows)
    for words in ('成分迴歸（看化驗值）', '係數縮小（全部一起用）', '候選清單的成分迴歸'):
        assert words in main, words
    line_pls = bw.TUNED_LINE['pls'].format(name='成分迴歸（看化驗值）', v=3, hi=5)
    assert line_pls in main and '在 1～5 個裡挑' in line_pls
    assert bw.TUNED_LINE['ridge'].format(name='係數縮小（全部一起用）') in main and bw.TUNED_NESTED_HELP in main
    assert bw.CAND_ROWS_TEXT.format(k=1, m=1, names='P01') in main and bw.CAND_UNMATCHED_TEXT.format(names='P99') in main
    assert bw.CAND_CASE_TEXT.format(names='p01') in main and bw.CAND_NOTE in main
    assert not [w for w in F2_TECH if w in main], [w for w in F2_TECH if w in main]
    assert 'PLS（偏最小平方迴歸，3 個成分；成分數在 1～5 裡' in tech and 'Ridge（脊迴歸，' in tech, tech
    on_cand = bw.scores_view({**state, 'recommend': {**state['recommend'], 'group': 'cand_pls'}})
    assert bw.CAND_REC_NOTE in _rec_notice(on_cand)[1]
    assert bw.CAND_REC_NOTE not in _rec_notice(view)[1]                              # 推薦別組時不接
    expert = {**s, 'features': ['P01__mean', 'P02__mean'], 'n_features': 2, 'n_params': 2, 'gap_warn': False}
    skipped = {**state, 'groups': {**state['groups'], 'expert': expert}, 'expert_start': 'cand_stepwise',
               'recommend': {**state['recommend'], 'skipped': ['expert']}}
    sk = _text(bw.scores_view(skipped))
    assert bw.EXPERT_SKIPPED_CAND in sk and bw.EXPERT_SKIPPED not in sk
    # (b) 沒有新鍵的舊狀態：表與每列格數照舊、新句都不出現；推薦規則照新字、填好兩個格式欄
    old = {'groups': {k: state['groups'][k] for k in ('all', 'pca', 'stepwise', 'expert')}, 'scores': s,
           'recommend': state['recommend']}
    old_view = bw.scores_view(old)
    old_text = _text(old_view)
    oh, orows = _score_table(old_view)
    assert len(orows) == 2 and all(len(r) == len(oh) for r in orows), orows
    for words in (bw.TUNED_NESTED_HELP, '個成分（', '：縮多少', bw.CAND_NOTE, '候選清單是你匯入的', '挑到的是最大的縮小強度',
                  '只差第 (c) 條'):
        assert words not in old_text, words
    rule = bw.RECOMMEND_RULE.format(floor=bw.DEFAULT.batch_skill_r2_floor, ratio=bw.DEFAULT.recommend_pls_default_max_ratio)
    assert rule in old_text and bw.NESTED_HELP in old_text and '{ratio' not in old_text and '{floor' not in old_text
    assert '列入推薦的組裡沒有一組三條都符合時，預設用「成分迴歸（看化驗值）」' in rule and '的 10 倍時' in rule, rule
    assert '成分迴歸（看化驗值）＝' in old_text and '係數縮小（全部一起用）＝' in old_text           # GROUPS_HELP 的新字
    # (c) 組代碼都有名字；兩個 tuple 合起來就是推薦看的組
    assert all(g in bw.GROUP_NAMES for g in fs.GROUP_ORDER + ('prev',))
    assert set(bw.AUTO_GROUPS) | set(bw.CAND_GROUPS) | {'expert'} == set(fs.GROUP_ORDER)
    assert set(fs.TUNED_GROUPS) == {'pls', 'ridge', 'cand_pls', 'cand_ridge'}
    # (d) 新的畫面字：括號最多一層、不含「實際」（填好含括號的組名後也要過）
    names = [bw.GROUP_NAMES[g] for g in fs.GROUP_ORDER]
    texts = [bw.GROUPS_HELP, bw.TUNED_NESTED_HELP, rule, bw.SELECT_INTRO, bw.EXPERT_HELP, bw.REL_DUP, bw._STEP_HELP[6],
             bw.SELECT_RERUN_NOTE, bw.EXPERT_SKIPPED_CAND, bw.EXPERT_SKIPPED_CAND_ALONE, bw.EXPERT_SKIPPED_OLD_CAND,
             bw.EXPERT_SKIPPED_OLD_CAND_ALONE, bw.CAND_LABEL, bw.CAND_BUTTON,
             bw.CAND_HELP, bw.CAND_EMPTY, bw.CAND_NO_TABLE, bw.CAND_NONE, bw.CAND_NONE_KEPT, bw.CAND_STARTED,
             bw.CAND_ROWS_TEXT, bw.CAND_UNMATCHED_TEXT, bw.CAND_CASE_TEXT, bw.CAND_DROPPED_TEXT, bw.CAND_REPEATED_TEXT,
             bw.CAND_KEPT_CHECKS, bw.CAND_TRIES, bw.CAND_NOTE, bw.CAND_REC_NOTE, bw.FIT_CANDS, bw.TUNED_TEXT_ONE,
             bw.MODEL_KIND_TEXT['ridge'], bw.METHOD_MODEL, bw.FIT_TUNED_FAILED, fs.TUNED_FLAT_TEXT, fs.TUNED_FAILED_TEXT,
             fs.PLS_DEFAULT_REASON, fs.PLS_DEFAULT_SKIP_TEXT.format(ref='這一組', k=10.0),
             fs.PLS_DEFAULT_SKIP_TEXT.format(ref='「全部」', k=10.0), bw.CAND_DUP_TEXT.format(pairs='P02 的平均和P01 的平均'),
             bw.TUNED_TEXT['ridge']]
    for name in names:
        texts += [bw.TUNED_LINE['pls'].format(name=name, v=3, hi=5), bw.TUNED_LINE['ridge'].format(name=name),
                  bw.TUNED_LINE_ONE.format(name=name), bw.RIDGE_MAX_NOTE.format(name=name),
                  bw.ONLY_C_TEXT.format(names='」「'.join([name, bw.GROUP_NAMES['all']]), it='它們'),
                  bw.GROUP_UNSCORED.format(name=name), bw.TUNED_TEXT['pls'].format(v=3)]
    for t in texts:
        assert _paren_depth(t) <= 1 and '實際' not in t, t
    # (e) 算不出成績的兩組：不能採用、沒有「挑」的字；拿掉候選清單的成分迴歸時也沒有 TUNED_NESTED_HELP
    flat_pls = {**state['groups']['pls'], 'available': False, 'reason': fs.TUNED_FLAT_TEXT}
    few_ridge = {**state['groups']['ridge'], 'available': False, 'reason': fs._few_text(8, 5), 'n_batches': 8,
                 'tuned': {**state['groups']['ridge']['tuned'], 'cv_rmse': None, 'grid': [1000.0], 'value': 1000.0, 'n': 8}}
    bad_groups = {k: v for k, v in state['groups'].items() if k != 'cand_pls'}
    bad = {**state, 'groups': {**bad_groups, 'pls': flat_pls, 'ridge': few_ridge}}
    bview = bw.scores_view(bad)
    bmain, btech = _outside_details(bview), _details_text(bview)
    opts = [o['value'] for o in bw.group_options(bad)]
    assert 'pls' not in opts and 'ridge' not in opts and 'all' in opts, opts
    assert '個成分（' not in bmain and '：縮多少' not in bmain and bw.TUNED_NESTED_HELP not in bmain, bmain
    assert fs.TUNED_FLAT_TEXT in bmain and fs._few_text(8, 5) in bmain
    assert '（每一輪也只用那一輪建模用的批決定' not in btech and bw.TUNED_TECH_FEW['ridge'] in btech, btech
    back = {**bad, 'groups': {**bad['groups'], 'cand_pls': state['groups']['cand_pls']}}   # 反向（抓 M-F2-71）
    assert bw.TUNED_NESTED_HELP in _outside_details(bw.scores_view(back))
    # (e2) 計算時出錯的那一組（_tuned_failed，沒有 tuned）：主畫面只有白話原因、不能採用；工程細節那一行寫錯誤原文，不是「照建模用的批數
    #      與指標數選」那一句（那一句對這一組不成立；既有斷言沒有覆蓋（F2 驗證者 1 的變異 X16 存活））
    failed = {**state, 'groups': {**state['groups'], 'pls': fs._tuned_failed(
        ['P01__mean'], 30, 'pls', ValueError('SVD did not converge'), config=bw.DEFAULT)}}
    fview = bw.scores_view(failed)
    fmain = _outside_details(fview)
    fline = [p for p in _details_text(fview).split('\n') if p.startswith('成分迴歸（看化驗值）：')]
    assert fs.TUNED_FAILED_TEXT in fmain and 'SVD' not in fmain and 'ValueError' not in fmain, fmain
    assert len(fline) == 1 and '計算時的錯誤：ValueError: SVD did not converge' in fline[0], fline
    assert '照建模用的批數與指標數選' not in fline[0], fline
    assert 'pls' not in [o['value'] for o in bw.group_options(failed)]
    # (f) 縮到最大：寫明、成績表那一格標「（不列入推薦）」
    top = max(fs.RIDGE_GRID)
    shrunk = {**state, 'groups': {**state['groups'], 'ridge': {**state['groups']['ridge'], 'tuned': {
        **state['groups']['ridge']['tuned'], 'value': top}}},
        'recommend': {**state['recommend'], 'shrunk': ['ridge'],
                      'checks': {**state['recommend']['checks'], 'ridge': {'a': False, 'b': False, 'c': True}}}}
    sview = bw.scores_view(shrunk)
    assert bw.RIDGE_MAX_NOTE.format(name='係數縮小（全部一起用）') in _outside_details(sview)
    srow = next(r for r in _score_table(sview)[1] if r[0].startswith('係數縮小'))
    assert '（不列入推薦）' in srow[-1], srow
    # (g) 只差 (c)：寫出是哪幾組、怎麼選（一組「它」、多組「它們」）
    with_expert = {**state, 'groups': {**state['groups'], 'expert': expert}}
    two = _outside_details(bw.scores_view({**with_expert, 'recommend': {**state['recommend'], 'only_c': ['all', 'expert']}}))
    assert bw.ONLY_C_TEXT.format(names='全部」「專家（你調的）', it='它們') in two, two
    one = _outside_details(bw.scores_view({**with_expert, 'recommend': {**state['recommend'], 'only_c': ['all']}}))
    assert bw.ONLY_C_TEXT.format(names='全部', it='它') in one
    # (h) 成分數上限只有 1：不寫「在 1～1 個裡挑」
    one_pls = {**state['groups']['pls'], 'tuned': {**state['groups']['pls']['tuned'], 'grid': [1], 'value': 1, 'cv_rmse': [1.0]}}
    hmain = _outside_details(bw.scores_view({**state, 'groups': {**state['groups'], 'pls': one_pls}}))
    assert bw.TUNED_LINE_ONE.format(name='成分迴歸（看化驗值）') in hmain
    assert bw.TUNED_LINE['pls'].format(name='成分迴歸（看化驗值）', v=1, hi=1) not in hmain
    assert bw.model_kind_text('pls', {'kind': 'pls', 'value': 1, 'grid': [1]}) == bw.TUNED_TEXT_ONE
    assert bw.model_kind_tech('pls', {'kind': 'pls', 'value': 1, 'grid': [1]}) == bw.TUNED_TECH_ONE
    assert bw.model_kind_text('ridge', {'kind': 'ridge', 'value': 1000.0, 'grid': [1000.0]}) == bw.MODEL_KIND_TEXT['ridge']
    assert bw.model_kind_tech('ridge', {'kind': 'ridge', 'value': 1000.0, 'grid': [1000.0], 'cv_rmse': None}) == (
        bw.TUNED_TECH_FEW['ridge'])
    # (i) 候選清單的 PCA、逐步也有工程細節
    itech = _details_text(bw.scores_view({**state, 'groups': {**state['groups'], 'cand_pca': {**state['groups']['pca']}}}))
    cand_line = next(p for p in itech.split('\n') if p.startswith('候選清單的 PCA 代表參數：'))
    assert '用了 1 個主成分' in cand_line, itech
    # (j) 降維提醒：批數、指標數一樣的組合成一則，依序列出
    red = {**state, 'groups': {**state['groups'], **{k: {**state['groups'][k], 'reduce_warn': True}
                                                     for k in ('all', 'pls', 'ridge')}}}
    jmain = _outside_details(bw.scores_view(red))
    assert jmain.count('指標太多') == 1 and '全部、成分迴歸（看化驗值）、係數縮小（全部一起用）：指標太多' in jmain, jmain
    # (k) 候選清單那幾句的條件
    no_rows = _outside_details(bw.scores_view({**state, 'groups': bad_groups}))
    assert '候選清單是你匯入的' not in no_rows and bw.CAND_NOTE not in no_rows
    kept = _outside_details(bw.scores_view({**state, 'candidates': {**state['candidates'], 'kept_checks': True,
                                                                     'n_imports': 2}}))
    assert bw.CAND_KEPT_CHECKS in kept and bw.CAND_TRIES.format(n=2) in kept
    assert bw.CAND_KEPT_CHECKS not in main and '匯入的第 ' not in main
    dup = _outside_details(bw.scores_view({**state, 'candidates': {
        **state['candidates'], 'duplicates': {'P02__mean': {'of': 'P01__mean', 'r': 0.9995}}}}))
    assert bw.CAND_DUP_TEXT.format(pairs='P02 的平均和P01 的平均') in dup, dup
    # (l) (d) 的預設：推薦句、成績表、採用的選項、預設一致；橘框（定稿附註第 9 點）；「只差第 (c) 條」不列預設那一組
    both = {k: {**state['groups'][k], 'reduce_warn': True} for k in ('pls', 'ridge')}
    checks = {**state['recommend']['checks'], 'pls': {'a': True, 'b': True, 'c': False},
              'ridge': {'a': True, 'b': True, 'c': False}}
    dstate = {**state, 'groups': {**state['groups'], **both},
              'recommend': {**state['recommend'], 'group': 'pls', 'kind': 'pls_default', 'reason': fs.PLS_DEFAULT_REASON,
                            'shrunk': [], 'only_c': ['ridge'], 'checks': checks}}
    dview = bw.scores_view(dstate)
    dmain = _outside_details(dview)
    cls, rec_text = _rec_notice(dview)
    assert bw.RECOMMEND_TEXT.format(name='成分迴歸（看化驗值）', reason=fs.PLS_DEFAULT_REASON) in rec_text
    assert 'warning' in cls and 'info' not in cls, cls
    assert any(r[0] == '成分迴歸（看化驗值）（推薦）' for r in _score_table(dview)[1])
    assert bw.ONLY_C_TEXT.format(names='係數縮小（全部一起用）', it='它') in dmain
    assert '成分迴歸（看化驗值）」成績與穩定都符合' not in dmain
    assert any(o['value'] == 'pls' and '← 推薦' in o['label'] for o in bw.group_options(dstate))
    assert bw.default_group(dstate) == 'pls'
    # (m) F2 獨立驗證者 2（主代理裁決）：成分迴歸的模型「離建模資料太遠」那一項在成分上看、降維後照樣有效，只有它超限的批下鑽寫得出
    #     參數（push_param），所以這兩句只能說「常常指不出」，不能說一定指不出（舊句 REDUCE_TEXT 不在這一批改）
    for t in (fs.PLS_DEFAULT_REASON, bw.ONLY_C_TEXT):
        assert '下鑽時常常指不出是哪個參數' in t and '下鑽時指不出' not in t, t


def test_step7_model_kind_follows_the_adopted_group_through_saving_and_reopening(pred_root, monkeypatch, val_logs, tmp_path):
    """T-F2-7 WHY（試點回報 R-30 第 1 點：「採用時模型種類跟著組走」）：第⑧⑨關、歷史分析、驗證頁都是讀存下來的那個模型；存檔要記下
    是哪一種、挑到的值，打開時照存的寫，不能印成大小規則的那種說法（「指標多於 30 個時用」）；建不起來時主畫面不能出現技術名稱（1.0 版
    會印「…PLS 無法訓練軟測量」，審查 B 必修 3），原始錯誤只放工程細節（真的遇到時才有線索）；沒比過的值不能拿來建模（1.0 版 8 批時
    採用係數縮小等於每一批猜平均，審查 B 必修 4）。既有測試沒有覆蓋（新功能）。"""
    from frontend import batch_analysis as archive
    rc = importlib.import_module('health_index.batch_avm.recipe')
    folder = tmp_path / 'batch_analyses'
    _to_folder(monkeypatch, folder)
    q, _rec = _predictable_version(pred_root, 1)
    params, stats = ['P01', 'P02', 'P03'], ['mean', 'std']
    tok = _cut(q, _settings(q), params, EMPTY)[0]
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, params, stats, 0), 'done': True, 'error': None}
    store = _confirm(monkeypatch, tok)[0]
    stok, (_p, _o, _r, _sc, _opts, value) = _select(monkeypatch, job, tok, store)
    st = bw._SELECT[stok]
    g = st['groups']
    # (a) 兩組都在、用「全部」的指標、模型種類是自己、挑值用的是全部建模用的批、算得出成績
    for k in ('pls', 'ridge'):
        assert g[k]['features'] == g['all']['features'] and g[k]['model_kind'] == k and g[k]['available'], k
        assert g[k]['tuned']['n'] == st['scores']['n_batches'], k
    # (b) 分別採用成分迴歸、係數縮小、全部建模
    fit = callback('_bw_fit')
    built = {}
    for group, kind in (('pls', 'pls'), ('ridge', 'ridge'), ('all', 'gpr')):
        model, msg = fit(1, job, tok, [], [], [], '', store, stok, value, group)
        assert model in bw._MODELS, _text(msg)
        m = bw._MODELS[model][0]
        spec = bw._MODEL_META[model]['feature_select']['model']
        assert m.mapping_kind == kind, (group, m.mapping_kind)
        if group in ('pls', 'ridge'):
            t = g[group]['tuned']
            assert spec == {'kind': group, 'value': t['value'], 'grid': list(t['grid'])}, (group, spec)
        else:
            assert spec is None
        head = _outside_details(msg)
        assert bw.model_kind_text(m.mapping_kind, spec) in head and '指標多於 30 個' not in head, head
        assert not [w for w in F2_TECH + ('golden', 'Ŷ', 'X*') if w in head], head
        if group in ('pls', 'ridge'):
            assert '是第⑦關用依時間的成績挑的' in head, head                                      # 照存的值寫，不是大小規則的說法
            tech = _details_text(msg)
            assert '用第⑦關決定的值' in tech and bw.model_kind_tech(m.mapping_kind, spec) in tech, tech
        built[group] = (model, m, spec)
    assert built['pls'][1].ss_.n_components_ == g['pls']['tuned']['value']
    assert built['ridge'][1].ss_.penalty == g['ridge']['tuned']['value']
    assert 'PLS（偏最小平方迴歸，' in _details_text(fit(1, job, tok, [], [], [], '', store, stok, value, 'pls')[1])
    # (c) 係數縮小建的模型：驗證記下挑到的值；保存、讀回、打開都照存的寫
    rmodel, rm, rspec = built['ridge']
    vtok, shown = _validate(monkeypatch, rmodel, tok, job, store)
    assert vtok is not None, _text(shown)
    assert bw._SCORES[vtok]['model_info']['tuned'] == rspec
    saved = _finish(monkeypatch, rmodel, vtok, _screen(q, tok, job, store), title='係數縮小')
    assert saved[0] == 'analysis', saved
    rid = saved[1]
    report = archive.read_report(folder, rid)
    recipe = report['recipe']
    assert recipe['model']['mapping_kind'] == 'ridge' and recipe['selection']['model'] == rspec
    assert recipe['selection']['adopted'] == 'ridge'
    rc.recipe_from_dict(recipe)                                                              # 配方檢查認得 ridge
    restored = archive.load_analysis(folder, rid)
    xs = restored['results']['_xstar']
    assert [b['yhat'] for b in bw.score_batches(restored['model'][0], xs)['batches']] == [
        b['yhat'] for b in bw.score_batches(rm, xs)['batches']]
    view, error = callback('_batch_open')(rid)
    assert error == '', error
    assert bw.model_kind_tech('ridge', rspec) in _details_text(view)
    assert bw.method_lines(recipe)[-1] == bw.METHOD_MODEL.format(text=bw.model_kind_text('ridge', rspec))
    jargon = ('T²', 'SPE', 'leverage', 'PLS', 'GPR', 'golden', 'Ŷ', 'G1', 'G2', 'G3', 'GSI', 'CV+', 'CP-band', '誠實最壞覆蓋',
              '≥80%', 'batch-avm-v1', 'batch-avm-v2', 'P2-B1', 'Ridge', '脊迴歸')               # test_batch_audit.py:49 的 JARGON＋兩個
    main = _outside_details(view)
    assert not [w for w in jargon if w in main], [w for w in jargon if w in main]
    # (d) 建模時的保險：建不起來時主畫面只有白話，原始錯誤放工程細節；其他組照樣建得起來
    real_fit = bw.fit_batch_model

    def no_tuned(*a, **k):
        if k.get('make') is not None:
            raise ValueError('X 全為常數（無變異），PLS 無法訓練軟測量')
        return real_fit(*a, **k)
    monkeypatch.setattr(bw, 'fit_batch_model', no_tuned)
    failed, fmsg = fit(1, job, tok, [], [], [], '', store, stok, value, 'pls')
    assert failed is None and bw.FIT_TUNED_FAILED in _outside_details(fmsg) and 'PLS' not in _outside_details(fmsg)
    assert '建模時的錯誤：ValueError: X 全為常數' in _details_text(fmsg), _text(fmsg)
    assert fit(1, job, tok, [], [], [], '', store, stok, value, 'all')[0] in bw._MODELS
    monkeypatch.setattr(bw, 'fit_batch_model', real_fit)
    # (e) 算不出成績的組不能採用（畫面不列；過期的選擇也白話擋下）
    flat = {**st, 'groups': {**g, 'ridge': {**g['ridge'], 'available': False, 'reason': bw.fs.TUNED_FLAT_TEXT}}}
    etok = next(bw._token)
    bw._SELECT[etok] = flat
    assert 'ridge' not in [o['value'] for o in bw.group_options(flat)]
    efail, emsg = fit(1, job, tok, [], [], [], '', store, etok, value, 'ridge')
    assert efail is None and bw.GROUP_UNSCORED.format(name='係數縮小（全部一起用）') in _text(emsg), _text(emsg)
    assert 'KeyError' not in _text(emsg)


def test_step8_counts_switching_the_model_kind_after_seeing_validation(pred_root, monkeypatch, val_logs):
    """F2 獨立驗證者 2 必修 1 WHY（T-W3b-12 同一個意圖：看過成績再回頭改設定，驗證就變成挑設定）：F2 起「全部」「成分迴歸」「係數縮小」
    指標相同、模型不同。指紋只有切批、合格基準、統計量、指標四項時，看過成績後只換模型種類再驗證，次數不加、畫面還寫「設定都相同」。
    反過來，沒有挑過值的組（全部、PCA 代表參數、逐步迴歸、專家）與 F2 之前存的紀錄，指紋要和以前一字不差：多加一個空的鍵，舊資料下
    一次驗證就平白多算一次改設定。既有測試沒有覆蓋。"""
    q, _rec = _predictable_version(pred_root, 1)
    params, stats = ['P01', 'P02', 'P03'], ['mean', 'std']
    tok = _cut(q, _settings(q), params, EMPTY)[0]
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, params, stats, 0), 'done': True, 'error': None}
    store = _confirm(monkeypatch, tok)[0]
    stok, (_p, _o, _r, _sc, _opts, value) = _select(monkeypatch, job, tok, store)
    g = bw._SELECT[stok]['groups']
    assert g['pls']['available'] and g['ridge']['available'], (g['pls'].get('reason'), g['ridge'].get('reason'))  # 前提

    def run(group):
        model, msg = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok, value, group)
        assert model in bw._MODELS, _text(msg)
        vtok, view = _validate(monkeypatch, model, tok, job, store)
        assert vtok is not None, _text(view)
        return bw._SCORES[vtok], _text(view)

    def old_way(parts):   # F2 之前的算法（只有那四項）
        four = {k: parts[k] for k in ('split', 'gold', 'stats', 'features')}
        return hashlib.sha256(json.dumps(four, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    # (a) 成分迴歸：多一項模型種類（種類與挑到的值）
    pres, _t = run('pls')
    assert pres['fingerprint_parts']['model'] == {'kind': 'pls', 'value': g['pls']['tuned']['value']}
    assert pres['_history']['n_changes'] == 0
    # (b) 看過成績後改採係數縮小：指標一樣（前提），次數加 1，「改了：」列出模型種類這一項
    rres, rtext = run('ridge')
    assert rres['fingerprint_parts']['features'] == pres['fingerprint_parts']['features']
    assert rres['fingerprint_parts']['model'] == {'kind': 'ridge', 'value': g['ridge']['tuned']['value']}
    h = rres['_history']
    assert h['n_changes'] == 1 and h['changes'][-1]['what'] == ['model'] and h['n_settings'] == 2, h
    assert '看過驗證成績後改設定：1 次、試過 2 組不同設定。' in rtext and '設定都相同' not in rtext, rtext
    assert f'改了：{bw.PART_ZH["model"]}；' in rtext, rtext
    # (c) 再改回「全部」（沒有挑過值）：指紋只有四項、和 F2 之前的算法同一個值；和成分迴歸只差模型種類那一項
    ares, atext = run('all')
    assert set(ares['fingerprint_parts']) == {'split', 'gold', 'stats', 'features'}, ares['fingerprint_parts']
    assert ares['fingerprint'] == old_way(ares['fingerprint_parts']) == old_way(pres['fingerprint_parts'])
    assert ares['fingerprint'] != pres['fingerprint']
    assert ares['_history']['n_changes'] == 2 and ares['_history']['changes'][-1]['what'] == ['model']
    # (d) 沒有 model 這個鍵的模型（fit_from_job 直接建、F2 之前的狀態）：指紋也只有四項
    model = bw.fit_from_job(job, tok, [], gold=store)
    bw._MODEL_META[model]['feature_select'] = {'selected': list(bw._MODELS[model][1]), 'scores': None}
    vtok, _v = _validate(monkeypatch, model, tok, job, store)
    plain = bw._SCORES[vtok]
    assert set(plain['fingerprint_parts']) == {'split', 'gold', 'stats', 'features'}
    assert plain['fingerprint'] == old_way(plain['fingerprint_parts'])


def test_step7_imports_a_candidate_list_and_scores_the_automatic_groups_inside_it(gold_ws, monkeypatch):
    """T-F2-8 WHY（試點回報 R-30 第 3 點）：現場給的點位要能一次帶入，自動挑法要**只在清單裡**挑、和全部指標的組並列比；匯入不能改掉
    專家組、系統的組與關係表（不然前後比不了），也不能把已經評過的專家組弄成按不下去（勾選框是系統換的卻被當成改過）；對不上的點位要
    照列；換過清單後專家組的紀錄要照評分當時的起點；第 2 份清單算失敗時畫面不能印第 2 份的點位、組卻是第 1 份的。既有測試沒有覆蓋
    （新功能）。"""
    q = gold_ws('候選清單')
    tok, job, store = _ready(monkeypatch, q)
    stok, _first = _select(monkeypatch, job, tok, store)
    st = bw._SELECT[stok]
    imp = callback('_bw_sel_import')
    # (a) 匯入前與輸入不合：紅字、不開計算
    _press(monkeypatch, 'bw-sel-import')
    n0 = len(bw._SELECT)
    for sel, text, want in ((None, 'P01', bw.CAND_NO_TABLE), (stok, '', bw.CAND_EMPTY),
                            (stok, 'P99', bw.CAND_NONE.format(n=1, names='P99'))):
        out = _named('_bw_sel_import', imp(1, job, tok, store, text, sel))
        assert out['bw-select.data'] is no_update and _red(out['bw-sel-cands-msg.children']), (text, out)
        assert _text(out['bw-sel-cands-msg.children']) == want, _text(out['bw-sel-cands-msg.children'])
    assert len(bw._SELECT) == n0
    # (b) 匯入 P01、p02（大小寫不同）、P99（不存在）：只在 P01、P02 的指標裡另外算一次，系統的組與專家組不重算
    want_cols = [c for c in st['kept'] if c.rpartition('__')[0] in ('P01', 'P02')]
    calls: list = []
    real = bw.fs.score_groups

    def spy(X, y, columns, **kw):
        calls.append((list(columns), kw.get('spans')))
        return real(X, y, columns, **kw)
    monkeypatch.setattr(bw.fs, 'score_groups', spy)
    out = _named('_bw_sel_import', imp(1, job, tok, store, 'P01\np02\nP99', stok))
    stok2 = out['bw-select.data']
    st2 = _wait_select(stok2)
    monkeypatch.setattr(bw.fs, 'score_groups', real)
    assert st2['error'] is None, st2['error']
    assert out['bw-sel-cands-msg.children'] == bw.CAND_STARTED.format(k=2, m=len(st2['candidates']['features']))
    assert out['bw-fit-out.children'] == bw.FIT_CANDS
    assert len(calls) == 1 and calls[0][0] == want_cols, calls
    assert calls[0][1] == bw.select_inputs(job, tok, store)['spans']
    assert st2['kind'] == 'candidates'
    for c in bw.CAND_GROUPS:
        assert c in st2['groups'] and set(st2['groups'][c]['features']) <= set(want_cols), c
    for g in bw.AUTO_GROUPS + ('expert',):
        assert st2['groups'][g] is st['groups'][g], g                                       # 同一個物件：沒重算
    assert st2['relation'] == st['relation'] and st2['scores'] == st['scores']
    cands = st2['candidates']
    assert cands['names'] == ['P01', 'P02'] and cands['case_fixed'] == ['p02'] and cands['unmatched'] == ['P99'], cands
    assert cands['kept_checks'] is False and cands['n_imports'] == 1
    for c in bw.CAND_GROUPS:
        if st2['groups'][c].get('available'):
            assert c in st2['recommend']['checks'], c                                       # 候選清單的組也一起比推薦
    # (c) 輪詢一次：還沒評過專家組，勾選框換成候選清單的全部、出發點跟著換；「一對一看」不重設
    polled = _named('_bw_sel_poll', callback('_bw_sel_poll')(5, stok2))
    # 「採用哪一組建模」也列出候選清單的組（有指標的；成分迴歸、係數縮小另要算得出成績）（既有斷言沒有覆蓋（F2 驗證者 1 的變異 X37 存活））
    picks = [o['value'] for o in polled['bw-sel-group.options']]
    assert 'cand_all' in picks and all(c in picks for c in bw.CAND_GROUPS if st2['groups'][c].get('features') and (
        c not in bw.fs.TUNED_GROUPS or st2['groups'][c].get('available'))), picks
    assert polled['bw-sel-features.value'] == st2['groups']['cand_all']['features']
    starts = [o['value'] for o in polled['bw-sel-from.options']]
    assert 'cand_all' in starts and ('cand_pca' in starts) == bool(st2['groups']['cand_pca']['features']), starts
    assert polled['bw-sel-from.value'] == 'cand_all' and polled['bw-sel-start.data'] == 'cand_all'
    assert polled['bw-sel-cands-msg.children'] == '' and polled['bw-sel-features.options'] is no_update
    assert callback('_bw_pair_options')(bw.stat_options(st2), stok2, tok) == (no_update,) * 4
    text2 = _text(polled['bw-sel-scores.children'])
    for words in (bw.CAND_ROWS_TEXT.format(k=2, m=len(cands['features']), names='P01、P02'),
                  bw.CAND_UNMATCHED_TEXT.format(names='P99'), bw.CAND_CASE_TEXT.format(names='p02'), bw.CAND_NOTE):
        assert words in text2, words
    # (d) 從候選清單的逐步迴歸出發：不列入推薦，句子照實寫；候選清單照留
    _press(monkeypatch, 'bw-sel-rescore')
    sd = callback('_bw_sel_start')(0, 1, job, tok, store, st2['groups']['cand_all']['features'], stok2, 'cand_stepwise')[0]
    std = _wait_select(sd)
    assert std['groups']['expert']['available'] and std['recommend']['group'], std['recommend']           # 前提
    assert std['recommend']['skipped'] == ['expert'] and bw.EXPERT_SKIPPED_CAND in _text(bw.scores_view(std))
    assert bw.EXPERT_SKIPPED_OLD_CAND not in _text(bw.scores_view(std))
    assert all(std['groups'][c] is st2['groups'][c] for c in bw.CAND_GROUPS) and std['candidates'] == cands
    assert std['expert_base'] == list(st2['groups']['cand_stepwise']['features'])
    # 在這之後再匯入一份清單：專家組照樣不列入推薦（出發點沒變；既有斷言沒有覆蓋（F2 驗證者 1 的變異 X13 存活））
    _press(monkeypatch, 'bw-sel-import')
    sdi = _named('_bw_sel_import', imp(1, job, tok, store, 'P02\nP03', sd))['bw-select.data']
    stdi = _wait_select(sdi)
    assert stdi['error'] is None and stdi['recommend']['skipped'] == ['expert'], stdi['recommend']
    # F2 獨立驗證者 2 建議修：「候選清單的逐步迴歸」那一列換成第 2 份清單的了，句子不能再叫人去看那一列（專家組是從第 1 份的出發的）
    ti = _text(bw.scores_view(stdi))
    want = bw.EXPERT_SKIPPED_OLD_CAND if stdi['recommend'].get('group') else bw.EXPERT_SKIPPED_OLD_CAND_ALONE
    assert want in ti and bw.EXPERT_SKIPPED_CAND not in ti and bw.EXPERT_SKIPPED_CAND_ALONE not in ti, ti
    # (e) 已經評過專家組時再匯入：勾選框不換，專家組照樣建得起來；專家組的紀錄照評分當時的起點
    first = st2['groups']['cand_all']['features'][0]
    checked = [c for c in st2['groups']['cand_all']['features'] if c != first]
    _press(monkeypatch, 'bw-sel-rescore')
    se = callback('_bw_sel_start')(0, 1, job, tok, store, checked, stok2, 'cand_all')[0]
    ste = _wait_select(se)
    assert ste['expert_base'] == st2['groups']['cand_all']['features']
    _press(monkeypatch, 'bw-sel-import')
    s3 = _named('_bw_sel_import', imp(1, job, tok, store, 'P02\nP03', se))['bw-select.data']
    st3 = _wait_select(s3)
    assert st3['error'] is None and st3['candidates']['kept_checks'] is True and st3['candidates']['n_imports'] == 2
    p3 = _named('_bw_sel_poll', callback('_bw_sel_poll')(6, s3))
    assert p3['bw-sel-features.value'] is no_update and p3['bw-sel-from.value'] is no_update
    assert p3['bw-sel-start.data'] is no_update and p3['bw-sel-from.options'] is not no_update
    t3 = _text(p3['bw-sel-scores.children'])
    assert bw.CAND_KEPT_CHECKS in t3 and bw.CAND_TRIES.format(n=2) in t3
    emodel, emsg = callback('_bw_fit')(1, job, tok, [], [], [], '', store, s3, checked, 'expert')
    assert emodel in bw._MODELS and bw.SELECT_DIRTY not in _text(emsg), _text(emsg)
    assert bw.select_summary(st3, adopted='expert')['expert_changes'] == {'start': 'cand_all', 'added': [],
                                                                          'removed': [first]}
    # (f) 採用候選清單的成分迴歸：模型種類與指標跟著組；配方記下候選清單。再用同一份建「全部」：勾選框是匯入換的，不提示勾選不同
    cmodel, cmsg = callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok2, checked, 'cand_pls')
    assert cmodel in bw._MODELS, _text(cmsg)
    cm, ccols = bw._MODELS[cmodel][:2]
    assert cm.mapping_kind == 'pls' and ccols == [c for c in want_cols if c in set(st2['groups']['cand_pls']['features'])]
    cfs = bw._MODEL_META[cmodel]['feature_select']
    assert cfs['adopted'] == 'cand_pls' and cfs['candidates'] == cands and cfs['model']['kind'] == 'pls'
    # 記下與建出來的是候選清單那一組挑到的值，不是主表成分迴歸的（既有斷言沒有覆蓋（F2 驗證者 1 的變異 X22 存活））
    tc = st2['groups']['cand_pls']['tuned']
    assert tc['grid'] != st2['groups']['pls']['tuned']['grid'], tc                     # 前提：兩組挑的範圍不同，才分得出用的是哪一組的
    assert cfs['model'] == {'kind': 'pls', 'value': tc['value'], 'grid': list(tc['grid'])}, cfs['model']
    assert cm.ss_.n_components_ == tc['value']
    amodel =callback('_bw_fit')(1, job, tok, [], [], [], '', store, stok2, checked, 'all')[0]
    assert amodel in bw._MODELS
    assert callback('_bw_sel_dirty')(st2['groups']['cand_all']['features'], amodel) == ''
    # (h) 第 2 份清單在背景算失敗：候選清單與「候選清單的…」那幾組照留第 1 份（對得上）
    def broken(*a, **k):
        raise RuntimeError('測試')
    monkeypatch.setattr(bw.fs, 'score_groups', broken)
    _press(monkeypatch, 'bw-sel-import')
    sf = _named('_bw_sel_import', imp(1, job, tok, store, 'P03', stok2))['bw-select.data']
    stf = _wait_select(sf)
    monkeypatch.setattr(bw.fs, 'score_groups', real)
    assert stf['error'] and stf['candidates'] == cands and stf['groups']['cand_all'] is st2['groups']['cand_all']
    assert bw.CAND_ROWS_TEXT.format(k=2, m=len(cands['features']), names='P01、P02') in _text(bw.scores_view(stf))
    # 輪詢一次：紅字寫沒有算完；勾選框與出發點不換成（第 1 份的）候選清單，訊息清掉（既有斷言沒有覆蓋（F2 驗證者 1 的變異 X41 存活））
    pf = _named('_bw_sel_poll', callback('_bw_sel_poll')(7, sf))
    assert '沒有算完' in _text(pf['bw-sel-prog.children']), _text(pf['bw-sel-prog.children'])
    assert pf['bw-sel-features.value'] is no_update and pf['bw-sel-from.value'] is no_update, pf
    assert pf['bw-sel-start.data'] is no_update and pf['bw-sel-cands-msg.children'] == '', pf
    # (g) 再按一次「計算關係表與成績」：候選清單那幾組清掉；框裡的字不清
    sg, _sg = _select(monkeypatch, job, tok, store)
    stg = bw._SELECT[sg]
    assert not [c for c in stg['groups'] if c.startswith('cand_')] and not stg.get('candidates')
    assert 'expert_base' not in stg
    cleared = _cleared_by('bw-gold')
    assert cleared['bw-sel-cands-msg'] == '' and 'bw-sel-cands' not in cleared


def test_saved_models_without_the_new_keys_read_exactly_as_before(monkeypatch):
    """T-F2-9 WHY：舊存檔一個位元組都不改、打開時要和以前一樣（沒有 selection.model、model_info.tuned 時退回原本的字、「這個模型的做法」
    不多一句）；新存的照存的時候的值印——縮小強度的範圍印存的 grid，設定日後改了，舊模型照存的時候印（F1 §11 第 5 件同一個原則）。
    既有測試沒有覆蓋（新函式）。"""
    # (a) 沒有 spec、沒有 grid、種類對不上：退回原字
    assert bw.model_kind_text('pls') == bw.MODEL_KIND_TEXT['pls'] and bw.model_kind_text('gpr', None) == bw.MODEL_KIND_TEXT['gpr']
    assert bw.model_kind_tech('gpr', None) == bw.MODEL_KIND_TECH['gpr'] and bw.model_kind_tech('pls') == bw.MODEL_KIND_TECH['pls']
    assert bw.model_kind_tech('pls', {'kind': 'pls', 'value': 3}) == bw.MODEL_KIND_TECH['pls']
    assert bw.model_kind_text('gpr', {'kind': 'pls', 'value': 3, 'grid': [1, 2, 3]}) == bw.MODEL_KIND_TEXT['gpr']
    # (b) 舊的驗證結果與配方：工程細節照原句、「這個模型的做法」照舊 4 句
    res = _hand_res()
    assert 'tuned' not in res['model_info']
    tech = _details_text(_f1_view(res))
    assert bw.MODEL_TECH.format(kind=bw.MODEL_KIND_TECH['gpr'], k='5 塊') in tech, tech
    recipe_d = {'batch_rule': {'cadence_minutes': 1440, 'extent': 'fixed', 'window_minutes': 1440, 'delay_minutes': 0,
                               'tol_frac': 1 / 6, 'per_param_min': 0.9, 'min_steady': 0.9},
                'features': {'stats': ['mean'], 'selected': ['P01__mean'], 'params': ['P01']},
                'intervals': {'modeling': [], 'excluded': []}, 'selection': {'adopted': 'all'},
                'model': {'n_train': 40, 'mapping_kind': 'gpr'}, 'validation': {'current': {'n_valid': 6}}}
    lines = bw.method_lines(recipe_d)
    assert len(lines) == 4 and not [s for s in lines if s.startswith('模型：')], lines
    new = {**recipe_d, 'selection': {'adopted': 'ridge', 'model': {'kind': 'ridge', 'value': 0.1, 'grid': [1000.0, 0.001]}},
           'model': {'n_train': 40, 'mapping_kind': 'ridge'}}
    new_lines = bw.method_lines(new)                                                        # 新存的：第 5 句放最後，前 4 句的位置不變
    assert len(new_lines) == 5 and new_lines[:2] == lines[:2] and new_lines[3] == lines[3], new_lines
    assert new_lines[4] == bw.METHOD_MODEL.format(text=bw.model_kind_text('ridge', new['selection']['model']))
    # (c) 範圍印存的 grid，不印現在的設定
    spec = {'kind': 'ridge', 'value': 0.0316, 'grid': [1000.0, 31.6, 1.0, 0.0316, 0.001]}
    before = bw.model_kind_tech('ridge', spec)
    assert '在 0.001～1000 裡' in before and '0.0316' in before, before
    monkeypatch.setattr(bw.fs, 'RIDGE_GRID', (1.0, 2.0))
    assert bw.model_kind_tech('ridge', spec) == before
