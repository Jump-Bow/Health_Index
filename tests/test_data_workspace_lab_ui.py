"""D1（施工圖 W1 第二版）畫面：化驗值欄位與化驗值設定表、取值方式、點位描述、同表頭帶入、資訊與下拉標籤、API 不收化驗值。

WHY 總述（Rule 9）：後端存得下化驗值，畫面上找不到、看不懂、或存的時候沒送到後端，現場就等於沒有：化驗值欄藏在收起的
段落、勾選框不在保存按鈕附近、說明句還寫「Y 不在此流程」，使用者不會去選化驗值欄；重選欄位時已填的設定被清掉、讀了另一份
檔還沿用上一份的「我確認過」、帶入時連確認一起帶，等於系統替人宣告；下拉裡分不出哪一份有化驗值、哪一份取值方式沒確認，
就會拿錯的去建品質模型。

畫面字照 W1 原文（化驗值…；使用者 2026-10-31 裁決）。callback 照 tests/test_ui_next_step_g4.py:93-94（_calls_of）的寫法取本體
直接呼叫。
"""
import os

import pandas as pd
import pytest
from dash import Dash, dcc, html, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import api_sources
from frontend import data_workspace as view
import health_index.deploy.data_workspace as dw
from health_index.deploy.ingest import SourceCatalog
from p011_fixtures import FEATURES, UNITS, fx3_clean, fx3_frame, spec
from test_api_sources_ui import END, START, api_own  # noqa: F401  (pytest fixture)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；本檔 import demo_app，再確認一次不是專案的 data/（比照 test_ui_next_step_g4:36-39）
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, 'data'))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, 'data'))

PARSE = dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=',')
HIDDEN = {'display': 'none'}


def _calls_of(app):
    return {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values() if 'callback' in v}


def _calls(root):
    app = Dash(__name__)
    view.register(app, data_dir=root, registry_path=root / 'registry.json', models_dir=root)
    return _calls_of(app)


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, 'children', None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    return ' '.join(str(c.children) for c in _walk(node) if isinstance(getattr(c, 'children', None), str))


def _frame(n=300, **lab_cells):
    f = fx3_frame(fx3_clean()[:n])
    for col, cells in lab_cells.items():
        values = [''] * n
        for i, text in cells.items():
            values[i] = text
        f[col] = values
    return f


def _upload(w, f, name='lab.csv'):
    return w.upload(name, f.to_csv(index=False).encode())


def _registered(app, name):
    hits = [c for c in app._callback_list
            if getattr((app.callback_map.get(c['output']) or {}).get('callback'), '__name__', '') == name]
    assert len(hits) == 1, name
    return hits[0]


# ---------------- T-W1-12 ----------------
def test_import_screen_has_lab_value_kind_and_description_fields_in_plain_words(tmp_path):
    """T-W1-12 WHY：現場照畫面操作：欄位藏在收起的段落裡等於沒有；勾選框不在保存按鈕附近，訊息叫人去勾也找不到；說明句
    還寫「Y 不在此流程」，使用者不會去選化驗值欄。既有測試沒有覆蓋這一點。"""
    page = view.layout()
    nodes = list(_walk(page))
    by_id = {n.id: n for n in nodes if isinstance(getattr(n, 'id', None), str)}
    assert isinstance(by_id['dm-y-col'], dcc.Dropdown) and by_id['dm-y-col'].multi is True
    assert [c['id'] for c in by_id['dm-lab'].columns] == ['source', 'item', 'unit', 'spec_low', 'spec_high', 'codes', 'filled',
                                                         'raw_min', 'raw_max', 'description']
    assert {c['id'] for c in by_id['dm-lab'].columns if not c['editable']} == {'source', 'filled', 'raw_min', 'raw_max'}
    kind = by_id['dm-value-kind']
    assert [o['value'] for o in kind.options] == ['time_weighted_average', 'interpolated', 'snapshot']
    assert kind.value == 'time_weighted_average'
    assert by_id['dm-time-stamp-at'].value == 'start' and [o['value'] for o in by_id['dm-time-stamp-at'].options] == ['start',
                                                                                                                 'end']
    assert by_id['dm-value-kind-confirm'].value == []
    assert by_id['dm-units'].columns[-1]['id'] == 'description'
    details = [n for n in nodes if isinstance(n, html.Details) and isinstance(n.children, (list, tuple))
               and isinstance(n.children[0], html.Summary) and n.children[0].children == '生產段與檢驗欄位（選填）']
    assert len(details) == 1 and details[0].open is True  # 段落名不改（被 _CAMPAIGN_OPTIONAL 引用），改成預設打開
    order = [getattr(n, 'id', None) for n in nodes]
    assert order.index('dm-range-confirm-box') < order.index('dm-lab-confirm-box') < order.index('dm-prefill-box') \
        < order.index('dm-save')  # 化驗值的確認框在保存按鈕上方
    assert by_id['dm-lab-confirm-box'].style == HIDDEN
    assert by_id['dm-lab-confirm'].options[0]['label'] == view.LAB_CONFIRM_LABEL
    assert view.LAB_HELP.startswith('要建品質模型時，一定要在這裡選化驗值欄位')
    assert '製程參數' in view.VALUE_KIND_HELP and '--agg mean' in view.VALUE_KIND_HELP and '--agg interp' in view.VALUE_KIND_HELP
    # AF7 修正回合 1：這句講的「之後…用的資料」就是用已存模型驗證其他資料那一頁，畫面上那一頁叫「驗證」，不寫「審查」
    assert '之後監控、驗證用的資料' in view.VALUE_KIND_HELP and '審查' not in view.VALUE_KIND_HELP
    text = _text(page)
    assert 'Y 品質與批次模型不在此流程中' not in text and '只看製程參數' in text and '這一頁不拿化驗值評分' in text
    w = dw.DataWorkspace(tmp_path / 'ws')
    u = _upload(w, _frame(100, Y1={i: f'{10 + i / 8:.4f}' for i in range(60)}))
    with pytest.raises(dw.LabConfirmationRequired) as e:
        w.create_snapshot(u['id'], spec(lab={'Y1': dict(item='', unit='%')}))
    assert view.LAB_CONFIRM_LABEL in str(e.value) and '保存按鈕上方' in str(e.value)


# ---------------- T-W1-13 ----------------
def test_lab_table_prefills_defaults_and_keeps_edits(tmp_path):
    """T-W1-13 WHY：化驗值設定是逐欄宣告（單位、規格、無效值代碼）：重選欄位時已填的被清掉，使用者會在沒察覺下存成空單位而
    被擋，或把別欄的設定帶過來；看不到原檔最小值就不知道要宣告 -9999；看不到「有值的列」就看不出這欄其實是 PI 平均。比照
    既有 test_units_table_prefills_default_codes…（製程參數那張表）；化驗值設定表是另一張表、另一個 callback。"""
    lab_settings = _calls(tmp_path)['lab_settings']
    parsed = dict(raw_range={'Y1': [-9999.0, 40, 98.5, 7], 'Y2': [1.5, 3, 2.5, 9]}, raw_filled={'Y1': 3, 'Y2': 120},
                  raw_rows=120)
    rows = lab_settings(['Y1'], [], parsed)
    assert rows == [dict(source='Y1', item='Y1', unit='', spec_low='', spec_high='', codes=view.DEFAULT_CODES_TEXT,
                         filled='3／120', raw_min='-9999（第 40 列）', raw_max='98.5（第 7 列）', description='')]
    rows[0].update(item='純度', unit='%', spec_low='90', spec_high='99', codes='-9999', description='出料純度')
    again = lab_settings(['Y2', 'Y1'], rows, parsed)
    assert again[1] == rows[0]  # 已填的保留
    assert (again[0]['item'], again[0]['unit'], again[0]['codes'], again[0]['filled']) == ('Y2', '', view.DEFAULT_CODES_TEXT,
                                                                                         '120／120')
    other = dict(raw_range={'Y1': [90.0, 2, 99.5, 60]}, raw_filled={'Y1': 1500}, raw_rows=43200)
    moved = lab_settings(['Y1'], again, other)
    assert (moved[0]['filled'], moved[0]['raw_min'], moved[0]['raw_max']) == ('1,500／43,200', '90（第 2 列）', '99.5（第 60 列）')
    assert (moved[0]['item'], moved[0]['unit']) == ('純度', '%')
    api = lab_settings(['Y1'], [], dict(raw_range={}))  # API 試抓沒有「有值的列」
    assert (api[0]['filled'], api[0]['raw_min'], api[0]['raw_max']) == ('—', '—', '—')
    # parse_file 算「有值的列」的規則：空白（None、NaN、空字串、只有空白）不算，和保存時「空白不是一筆」相同
    cells = pd.DataFrame({'Y1': ['98.5', '', '  ', None, float('nan'), '0', 'x'], 'Y2': [''] * 7})
    assert view.filled_counts(cells) == {'Y1': 3, 'Y2': 0}


# ---------------- T-W1-14 ----------------
def _save(calls, parsed, upload_id, y_col, unit_rows, **kw):
    return calls['save_snapshot'](1, parsed, upload_id, None, 1, 'utf-8-sig', ',', 'FX3', '時間', 'Asia/Taipei', 60, '機台',
                                  None, '產品', None, None, 'steady', None, y_col, list(FEATURES), unit_rows, **kw)


def _lab_row(source, **changes):
    return {**dict(source=source, item='', unit='%', spec_low='', spec_high='', codes='-9999', filled='', raw_min='',
                   raw_max='', description=''), **changes}


def test_save_builds_lab_mapping_and_gates_on_confirmation(tmp_path):
    """T-W1-14 WHY：存了卻沒把化驗值宣告送到後端，畫面看起來成功、其實沒存；讀了另一份檔，上一份的「我確認過」不能被沿用
    （P0-11 Q5 同一個道理）；整欄空白的化驗值欄不提醒，使用者會以為存了化驗值。與既有存檔測試（test_data_workspace_ui_p011.py）
    的差別：那些只管製程參數與量測極限確認。"""
    w = dw.DataWorkspace(tmp_path)
    calls = _calls(tmp_path)
    u = _upload(w, _frame(60, Y1={4: '98.5', 30: '97.25'}, Y2={}))
    parsed = dict(upload_id=u['id'], parse=dict(PARSE))
    units = [dict(source=c, unit=UNITS[c], codes='', low='', high='', description='主進料流量' if c == 'FEED' else '')
             for c in FEATURES]
    twa = dict(value_kind='time_weighted_average', time_stamp_at='start')
    out = _save(calls, parsed, u['id'], ['Y1'], units, lab_rows=[_lab_row('Y1', unit='')], value_kind_confirm=[], **twa)
    assert len(out) == 8 and '尚未保存' in _text(out[0]) and '「Y1」' in _text(out[0]) and '單位' in _text(out[0])
    assert w.snapshots() == []
    out = _save(calls, parsed, u['id'], ['Y1'], units, lab_rows=[_lab_row('Y1', item='純度')], value_kind_confirm=['confirmed'],
                **twa)
    rec = w.snapshots()[0]
    assert rec['id'] == out[1] and (out[6], out[7]) == (HIDDEN, [])
    m = rec['mapping']
    assert m['lab'] == {'Y1': dict(item='純度', unit='%', spec_low=None, spec_high=None, invalid_codes=[-9999.0], description='')}
    assert m['descriptions'] == {'FEED': '主進料流量'} and 'y_column' not in m
    assert (m['value_kind'], m['time_stamp_at'], m['value_kind_confirmed']) == ('time_weighted_average', 'start', True)
    out = _save(calls, parsed, u['id'], 'Y1', units, lab_rows=[_lab_row('Y1', item='純度')], value_kind_confirm=[], **twa)
    rec = next(r for r in w.snapshots() if r['id'] == out[1])  # 舊瀏覽器狀態傳字串 'Y1'
    assert list(rec['mapping']['lab']) == ['Y1'] and rec['mapping']['value_kind_confirmed'] is False
    out = _save(calls, parsed, u['id'], ['Y1', 'Y2'], units,
                lab_rows=[_lab_row('Y1', item='純度'), _lab_row('Y2', item='黏度', unit='cP')], **twa)
    orange = [p for p in _walk(out[0]) if isinstance(p, html.P) and '整欄沒有任何有效的化驗值' in str(p.children)]
    assert len(orange) == 1 and '「Y2」' in orange[0].children and orange[0].style == {'color': view.ORANGE, 'fontWeight': 600}
    u2 = _upload(w, _frame(60, Y1={i: f'{10 + i / 8:.4f}' for i in range(40)}), 'dense.csv')
    parsed2 = dict(upload_id=u2['id'], parse=dict(PARSE))
    n = len(w.snapshots())
    out = _save(calls, parsed2, u2['id'], ['Y1'], units, lab_rows=[_lab_row('Y1')], lab_confirm=[], **twa)
    assert '尚未保存：化驗值欄看起來不是一筆一筆的化驗' in _text(out[0]) and out[6] == {} and out[7] is no_update
    assert all(v is no_update for v in out[1:6]) and len(w.snapshots()) == n
    out = _save(calls, parsed2, u2['id'], ['Y1'], units, lab_rows=[_lab_row('Y1')], lab_confirm=['confirmed'], **twa)
    assert '資料版本已保存' in _text(out[0]) and (out[6], out[7]) == (HIDDEN, []) and len(w.snapshots()) == n + 1
    wiring = _registered(ui.app, 'reset_value_kind_confirmation')
    assert 'dm-parsed.data' in [f"{i['id']}.{i['property']}" for i in wiring['inputs']]  # 讀了另一份檔，確認要清掉
    options, note = calls['time_stamp_options']('interpolated')
    assert [o.get('disabled') for o in options] == [True, True] and '沒有區間' in note


# ---------------- 九關更新 §3.4（檢視 A9、B8、B12、D1、F8） ----------------
def test_save_message_points_to_quality_modeling_and_warns_when_the_declared_cadence_is_wrong(tmp_path):
    """九關更新 §3.4 WHY（使用者 11/06 就卡在資料管理）：存好有化驗值的資料版本時，畫面唯一的大按鈕指去連續監控，使用者找不到
    「可以框選的整段資料圖」（在品質建模的第②關）：保存訊息最上面要先指路，而且只在「建品質模型（用化驗值）」按得下去時才寫
    （沒有化驗值、沒有記時區時指過去是死路）。原句「再選既有模型檢查」有測試鎖，只能加句子。另一個死路：「預期取樣間隔」留在預設
    60 秒、資料其實每 600 秒一列也存得進去，到精靈卻寫「可用 0 批、資料不完整」，照畫面怎麼調都沒用——保存當下就要寫實際每幾秒
    一列、要改成幾秒（資料比填的密時不是「不完整」，是應有筆數算錯，不能寫錯原因）。時間曲線那張圖不能框選，旁邊要說框選在哪裡。
    既有的保存測試（T-W1-14、P0-11）沒有覆蓋這幾點。"""
    w = dw.DataWorkspace(tmp_path)
    calls = _calls(tmp_path)
    units = [dict(source=c, unit=UNITS[c], codes='', low='', high='', description='') for c in FEATURES]
    twa = dict(value_kind='time_weighted_average', time_stamp_at='start', value_kind_confirm=['confirmed'])
    lab = [_lab_row('Y1', item='純度')]
    f = _frame(60, Y1={4: '98.5', 30: '97.25'})
    u = _upload(w, f)
    parsed = dict(upload_id=u['id'], parse=dict(PARSE))
    good = _save(calls, parsed, u['id'], ['Y1'], units, lab_rows=lab, **twa)
    text = _text(good[0])
    assert calls['build_quality_state'](good[1]) == (False, '')                     # 按鈕按得下去 → 指路
    assert text.startswith('下一步（建品質模型）：按下面「② 查看已保存的資料」的「建品質模型（用化驗值）」'), text
    assert '先填線別、產品別、料號別並按「載入這份資料」，再按「下一步」' in text and '第②關就是整段資料的圖' in text
    assert '框掉停機與例外' in text and '再選既有模型檢查' in text                    # 原句留著（tests/test_data_workspace_folder_ui.py:369）
    assert '預期取樣間隔' not in text                                                   # 填對時不出現
    plain = _save(calls, parsed, u['id'], [], units, **twa)                             # 沒有化驗值：按鈕不能按，不指過去
    assert calls['build_quality_state'](plain[1])[0] is True and '資料版本已保存' in _text(plain[0])
    assert '下一步（建品質模型）' not in _text(plain[0])
    rec = next(r for r in w.snapshots() if r['id'] == good[1])                          # 沒有記時區（舊版本）：同樣不指
    assert '下一步（建品質模型）' not in _text(view.save_message({**rec, 'mapping': {**rec['mapping'], 'timezone': None}}))

    def save_at(frame, cadence, name):
        up = _upload(w, frame, name)
        return calls['save_snapshot'](1, dict(upload_id=up['id'], parse=dict(PARSE)), up['id'], None, 1, 'utf-8-sig', ',', 'FX3',
                                      '時間', 'Asia/Taipei', cadence, '機台', None, '產品', None, None, 'steady', None, ['Y1'],
                                      list(FEATURES), units, lab_rows=lab, **twa)

    def orange(out):
        return [p for p in _walk(out[0]) if isinstance(p, html.P) and '預期取樣間隔' in str(p.children)]
    sparse = f.copy()
    sparse['時間'] = pd.date_range('2026-09-01 08:00', periods=len(sparse), freq='10min').strftime('%Y-%m-%d %H:%M:%S')
    sparse_out = save_at(sparse, 60, 'sparse.csv')
    [warn] = orange(sparse_out)                                                          # 填 60、實際 600
    assert warn.style == {'color': view.ORANGE, 'fontWeight': 600}
    assert warn.children == ('這份資料實際每 600 秒一列，但「預期取樣間隔」填的是 60 秒：品質建模會把每一批判成資料不完整。'
                             '請改成 600 後重新保存。'), warn.children
    # 修正回合 1（V3-S6 第 3 點）WHY：取樣間隔記錯時，橘字原本排在最後、最上面仍是粗體的「下一步（建品質模型）…」——照著走會到精靈
    # 的「可用 0 批」。橘字要排在指路那段的前面
    nodes = list(_walk(sparse_out[0]))
    at_warn = next(i for i, c in enumerate(nodes) if c is warn)
    at_next = next(i for i, c in enumerate(nodes) if isinstance(c, html.P) and str(c.children).startswith('下一步（建品質模型）'))
    assert at_warn < at_next, (at_warn, at_next)
    # 修正回合 2（R1-S2 (5)）WHY：橘字和「建品質模型」按不按得下去無關——沒有化驗值欄的資料版本照樣拿去做連續監控，取樣間隔記錯
    # 一樣會算錯應有筆數；不能因為沒有指路那段就連橘字一起拿掉
    up = _upload(w, sparse, 'sparse_nolab.csv')
    nolab = calls['save_snapshot'](1, dict(upload_id=up['id'], parse=dict(PARSE)), up['id'], None, 1, 'utf-8-sig', ',', 'FX3',
                                   '時間', 'Asia/Taipei', 60, '機台', None, '產品', None, None, 'steady', None, [],
                                   list(FEATURES), units, **twa)
    assert '下一步（建品質模型）' not in _text(nolab[0]) and calls['build_quality_state'](nolab[1])[0] is True  # 前提：按不下去
    [warn0] = orange(nolab)
    assert warn0.style == {'color': view.ORANGE, 'fontWeight': 600} and '實際每 600 秒一列' in warn0.children, warn0.children
    # 修正回合 1（V2-S2 (f)）WHY：同一個檔有兩台機台時，實際的取樣間隔要照同一台機台相鄰兩列算；照整份資料相鄰兩列算，兩台錯開 5 分鐘
    # 就會寫成每 300 秒一列、叫人改成錯的值
    later = sparse.assign(機台='R-102', 時間=pd.date_range('2026-09-01 08:05', periods=len(sparse), freq='10min')
                          .strftime('%Y-%m-%d %H:%M:%S'))
    both = pd.concat([sparse, later]).sort_values('時間', kind='stable').reset_index(drop=True)
    assert set(both['機台']) == {'R-101', 'R-102'}  # 前提
    [warn2] = orange(save_at(both, 60, 'two_machines.csv'))
    assert '實際每 600 秒一列' in warn2.children and '填的是 60 秒' in warn2.children and '請改成 600' in warn2.children, warn2.children
    [dense] = orange(save_at(f, 600, 'dense.csv'))                                      # 填 600、實際 60：比填的密
    assert '實際每 60 秒一列' in dense.children and '填的是 600 秒' in dense.children and '應有筆數會算錯' in dense.children
    assert '不完整' not in dense.children
    page = view.layout()
    assert '這張圖一次只看一個參數、不能框選；要框選請按上面的「建品質模型（用化驗值）」' in _text(page)
    [section] = [s for s in _walk(page) if isinstance(s, html.Section) and isinstance(s.children, (list, tuple))
                 and getattr(s.children[0], 'children', None) == '接下來要做什麼？']
    radio = next(i for i, c in enumerate(section.children) if isinstance(c, dcc.RadioItems))
    assert '建品質模型（用化驗值）' in _text(list(section.children[1:radio]))           # 選項上面先講品質建模在哪


# ---------------- T-W1-15 ----------------
def test_same_header_prefill_carries_lab_and_value_kind_but_not_confirmations(tmp_path):
    """T-W1-15 WHY：同一個 PI 範本每月的檔不必重填（G4 B5-3）；但「我確認過」是對這一份檔的聲明，帶過去等於系統替人確認
    （P0-11 Q1）；舊語意的品質欄沒有單位、規格，帶成化驗值欄等於替人宣告。與既有 test_tw2… 的差別：那些只涵蓋角色、參數、
    單位與代碼；新帶入的鍵與「確認不帶」是新分支。"""
    sep = _frame(Y1={10: '98.5'})
    oct_ = sep.copy()
    oct_['時間'] = pd.date_range('2026-10-01 08:00', periods=len(oct_), freq='min').strftime('%Y-%m-%d %H:%M:%S')
    w = dw.DataWorkspace(tmp_path / 'ws')
    lab = {'Y1': dict(item='純度', unit='%', spec_low='90', spec_high=None, invalid_codes='-9999、Bad Input',
                      description='出料純度')}
    first = w.create_snapshot(_upload(w, sep, 'sep.csv')['id'], spec(lab=lab, descriptions={'FEED': '主進料流量'},
                                                                      value_kind='interpolated', value_kind_confirmed=True),
                              title='9 月 FX3')
    assert first['mapping']['value_kind_confirmed'] is True
    calls = _calls(w.root)
    parsed = calls['parse_file'](1, _upload(w, oct_, 'oct.csv')['id'], None, 1, 'utf-8-sig', ',')[0]
    out = calls['columns'](parsed, *[None] * 7)
    values, prefill, confirm = out[7:14], out[14], out[17]
    assert values[5] == ['Y1'] and values[6] == list(FEATURES) and confirm == []
    assert set(prefill) == {'snapshot_id', 'title', 'units', 'codes', 'descriptions', 'lab', 'value_kind'}  # 沒有任何確認
    assert prefill['lab'] == {'Y1': dict(item='純度', unit='%', spec_low='90', spec_high='', codes='-9999、Bad Input',
                                         description='出料純度')}
    assert prefill['descriptions'] == {'FEED': '主進料流量'} and prefill['value_kind'] == 'interpolated'
    rows = calls['lab_settings'](['Y1'], [], parsed, prefill)
    assert {k: rows[0][k] for k in prefill['lab']['Y1']} == prefill['lab']['Y1']
    assert [r['description'] for r in calls['units'](list(FEATURES), [], parsed, prefill)] == ['主進料流量', '', '']
    assert tuple(calls['prefill_value_kind'](prefill)) == ('interpolated', 'start')
    w2 = dw.DataWorkspace(tmp_path / 'old_y')
    w2.create_snapshot(_upload(w2, sep, 'sep.csv')['id'], spec(y_column='Y1'), title='舊的品質欄')
    calls2 = _calls(w2.root)
    out2 = calls2['columns'](calls2['parse_file'](1, _upload(w2, oct_, 'oct.csv')['id'], None, 1, 'utf-8-sig', ',')[0],
                             *[None] * 7)
    assert out2[14] is not None and out2[7 + 5] is None and 'lab' not in out2[14]
    # 舊品質欄那句提醒只給 D1 之前的版本（D1 之後的來源有 schema_version；資訊行另會寫「只檢查了欄位存在」），範圍要鎖住
    assert 'legacy_y_column' not in out2[14]
    # D1 修正回合：來源是 D1 之前的版本、而且選過品質量測欄（y_column）時，帶入說明要講明它沒有帶成化驗值欄、要自己選
    from test_data_workspace_lab import _v1_record
    w3 = dw.DataWorkspace(tmp_path / 'v1_y')
    _v1_record(w3, _upload(w3, sep, 'sep.csv')['id'], spec(y_column='Y1'), title='D1 之前')
    calls3 = _calls(w3.root)
    out3 = calls3['columns'](calls3['parse_file'](1, _upload(w3, oct_, 'oct.csv')['id'], None, 1, 'utf-8-sig', ',')[0],
                             *[None] * 7)
    assert out3[14] is not None and out3[7 + 5] is None and 'lab' not in out3[14]
    assert '舊版本選的品質量測欄「Y1」沒有帶成化驗值欄；要用化驗值，請在「化驗值欄位」自己選。' in _text(out3[15])


# ---------------- T-W1-16 ----------------
def test_snapshot_info_and_dropdown_tell_lab_and_value_kind(tmp_path):
    """T-W1-16 WHY：升版時新舊版本同名並存（W1 §4.6），使用者要在下拉裡就分得出哪一份有化驗值、哪一份取值方式沒確認，才不會
    拿錯的去建品質模型。與既有 test_snapshot_info_local_time… 的差別：那條只管時間與時區陷阱；既有測試對下拉標籤只用子字串
    查標題（tests/test_api_sources_ui.py:77），加在後面不影響。"""
    from test_data_workspace_lab import _v1_record
    w = dw.DataWorkspace(tmp_path / 'ws')
    calls = _calls(w.root)
    u = _upload(w, _frame(Y1={10: '98.5', 50: '-9999', 90: '97.25'}, Y2={}))
    lab = {'Y1': dict(item='純度', unit='%', invalid_codes='-9999')}
    twa = dict(value_kind='time_weighted_average', time_stamp_at='start')
    a = w.create_snapshot(u['id'], spec(lab=lab, value_kind_confirmed=True, **twa), title='有化驗值')
    b = w.create_snapshot(u['id'], spec(), title='沒選化驗值')
    c = w.create_snapshot(u['id'], spec(**twa), title='沒勾確認')
    d = w.create_snapshot(u['id'], spec(y_column='Y1', value_kind='interpolated', value_kind_confirmed=True), title='舊品質欄')
    e = w.create_snapshot(u['id'], spec(lab={**lab, 'Y2': dict(item='黏度', unit='cP')}, value_kind_confirmed=True, **twa),
                          title='一欄整欄空白')
    old, _ = _v1_record(w, u['id'], spec(y_column='Y1'), title='D1 之前')

    def info(rec):
        return _text(calls['selected_snapshot'](rec['id'])[0])
    ta = info(a)
    assert '化驗值：純度（%）2 筆' in ta and '純度另有 1 筆是無效值代碼（-9999 1 筆）' in ta
    assert '取值方式：時間加權平均，時間標在區間起點（匯入者已確認）。' in ta
    assert '保存時沒有選化驗值欄位' in info(b) and '取值方式：未記錄' in info(b) and '只檢查了欄位存在' not in info(b)
    assert '之後勾確認再存，會成為另一個資料版本' in info(c)
    assert '只檢查了欄位存在' in info(d) and '取值方式：當時內插值（匯入者已確認）。' in info(d)
    to = info(old)
    assert '化驗表功能之前存的' in to and '保存時選的品質量測欄「Y1」只檢查了欄位存在' in to and '取值方式：未記錄' in to
    labels = {o['value']: o['label'] for o in view.snapshot_choices(w.snapshots())}
    assert labels[a['id']].endswith(' · 化驗值 純度') and labels[c['id']].endswith(' · 沒有化驗值 · 取值方式未確認')
    # D1 修正回合：沒記錄取值方式的（D1 之前的版本、D1 之後沒選的）也要標，和 D1 之後的同名版本才分得出來；
    # 0 筆的化驗項目標「（0 筆）」，才看得出那一欄其實沒有化驗
    assert labels[b['id']].endswith(' · 沒有化驗值 · 取值方式未記錄')
    assert labels[old['id']].endswith(' · 沒有化驗值 · 取值方式未記錄')
    assert labels[e['id']].endswith(' · 化驗值 純度、黏度（0 筆）')
    assert labels[a['id']].startswith('有化驗值 · 300 列 · ')


# ---------------- T-W1-17 ----------------
def test_api_pull_refuses_lab_and_hides_value_kind(api_own):  # noqa: F811
    """T-W1-17 WHY：API 這一版不收化驗值、不記取值方式（主代理 Q1）；默默丟掉使用者選的化驗值欄，會以為存了；API 模式還顯示
    取值方式，使用者會以為有記。與既有 API 存檔測試的差別：那些沒有化驗值欄；test_demo_app_wires_the_api_screens 只看接線。"""
    ws = api_own['ws']
    form = {**api_sources.DEFAULT_FORM, 'title': 'A 線 PI API', 'url': api_own['api'].url, 'token_env': 'PIMS_TOKEN',
            'retries': 0}
    parsed = {'api': True, 'digest': api_sources.draft_digest(api_sources.connection_from_form(form), START, END)}
    units = [{'source': c, 'unit': UNITS[c], 'codes': view.DEFAULT_CODES_TEXT, 'low': '', 'high': '',
              'description': '主進料流量' if c == 'FEED' else ''} for c in FEATURES]

    def save(lab_columns, loaded=None):
        values = ('A 線 9 月（API）', '時間', 'Asia/Taipei', 3600, '機台', None, '產品', None, '模式', None, '批次', lab_columns,
                  list(FEATURES), units, [])
        return api_sources.save_and_pull(ws, form, start=START, end=END, by='王小明', reason='依 IT 提供的 API 文件 v1',
                                         parsed=parsed, loaded=loaded, mapping_values=values,
                                         declaration_fields=view.declaration_fields)
    assert save(['Y1']) == {'kind': 'error', 'title': '尚未保存', 'text': api_sources.API_LAB_REFUSED}
    assert SourceCatalog(ws).specs() == [] and dw.DataWorkspace(ws).snapshots() == []
    first = save([])  # 沒選化驗值欄（[] 與 None）照舊放行
    assert first['kind'] == 'ok', first
    again = save(None, first['loaded'])
    assert again['kind'] == 'ok' and again['loaded'] == first['loaded'], again
    specs = SourceCatalog(ws).specs()
    assert len(specs) == 1 and not {'lab', 'y_column', 'value_kind', 'time_stamp_at', 'value_kind_confirmed'} & set(
        specs[0]['mapping'])
    # D1 修正回合：API 這一版也不存點位描述（畫面上填了也一樣），說明要照實講
    assert 'descriptions' not in specs[0]['mapping'] and 'descriptions' not in first['snapshot']['mapping']
    assert '不記錄取值方式與點位描述' in api_sources.API_VALUE_KIND_NOTE
    app = Dash(__name__)
    api_sources.register(app, data_dir=ws)
    choose = _calls_of(app)['choose_kind']
    assert choose('api')[4] == HIDDEN and choose('file')[4] == {}
    assert api_sources.API_VALUE_KIND_NOTE in _text(api_sources.layout())
