"""畫面流程定稿 G4（§6 B5-3、B5-4、B5-5；§8.9 T-W1–W4）：重選與下一步的 WHY 測試（Rule 9）。

WHY 總述：工程師每月收到新 CSV、用舊模型檢查、必要時建新基準再驗證（報告 T4、T5）時——
- 每按一次「讀取欄位與預覽」（改表頭列、換工作表、讀錯重讀）22 個製程參數就被清空要重選；讀取失敗也清空。
- 每個月同一個 PI 匯出範本的檔，欄位角色、參數、單位、儀表無效值代碼都要從頭再填一次。
- 檢查完成後沒有任何下一步（死路）；檢查報告、候選、資料版本到下一步都要再選一次（T5 三次重選）。
使用者裁決 2026-10-10 Q2：這一輪自己負責的項目做到「不用重選、沒有死路」。P0-11 Q1：無效值代碼由匯入者宣告——
帶入的是別份資料版本的設定，一定要匯入者逐欄核對並勾選才能保存（兩個保存出口都一樣）。
使用者裁決 2026-10-14 G4-1 選 B：本批不做「逐段看是哪個參數」按鈕（另開 UI-G4b）；G4-2 選 A：舊資料版本不帶入。

與既有測試的關係（使用者 2026-10-14 測試規則）：
- 「增刪參數時已填的單位、代碼、上下限保留」已由 test_data_workspace_ui_p011::test_units_table_prefills_default_codes_
  keeps_inputs_and_shows_raw_extremes 守住；T-W1c 只測它沒走到的情況（換讀另一份檔、參數不變時原檔最小／最大跟著新檔）。
- 「每個自動捲動目標都在版面、恰好註冊一個 clientside callback」已由 test_ui_common_g1::test_ts1 的第二個迴圈對
  AUTOSCROLL_TARGETS 全部逐一檢查；T-W4c 不重複那一段，只測三個新目標在名單裡、位置在區塊標題之前。
"""
import json
import os
import sqlite3
from types import SimpleNamespace

import pandas as pd
from dash import Dash, html, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import api_sources, workbench as wb
from frontend import data_workspace as view
from frontend import candidate_workspace as cw
from frontend import replay_workspace as rw
from health_index.deploy.data_workspace import DataWorkspace, _digest, _json, canonical_mapping
from p011_fixtures import FEATURES, UNITS, fx3_frame, spec
from test_candidate_workspace import APPROVAL
from test_replay_workspace import ready, case  # noqa: F401  (pytest fixtures)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；本檔 import demo_app，再確認一次不是專案的 data/
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, "data"))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, "data"))

# 測試裡寫死（不 import view.ROLE_IDS）：還沒實作時紅的原因是斷言失敗，不是屬性錯誤
ROLES = ('dm-time', 'dm-machine-col', 'dm-product-col', 'dm-mode-col', 'dm-campaign-col', 'dm-y-col', 'dm-features')
HEADER = ['時間', 'FEED', 'TEMP', 'PRES', '產品', '機台']
HIDDEN = {'display': 'none'}
PARSE = dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=',')
NO_PREFILL = [None, '', HIDDEN, []]

WIRING = {
    'next_step': dict(
        outputs=['dm-action.value', 'dm-check-next.children', 'cw-next.children', 'rv-next.children',
                 'dm-existing.style', 'dm-existing-reports.style', 'cw-panel.style', 'rv-panel.style',
                 'dm-source-preview.style', 'dm-import-section.open', 'dm-snapshot.value', 'dm-last-report.data',
                 'rv-source.value', 'rv-snapshot.value'],
        inputs=None,  # pattern，(2) 另外檢查
        state=['dm-snapshot.value', 'rv-source.options', 'rv-snapshot.options', 'rv-source.value', 'rv-snapshot.value']),
    'columns': dict(
        outputs=[f'{i}.options' for i in ROLES] + [f'{i}.value' for i in ROLES]
                + ['dm-prefill.data', 'dm-prefill-note.children', 'dm-prefill-box.style', 'dm-prefill-confirm.value'],
        inputs=['dm-parsed.data'], state=[f'{i}.value' for i in ROLES] + ['dm-prefill.data']),
    'units': dict(outputs=['dm-units.data'], inputs=['dm-features.value'],
                  state=['dm-units.data', 'dm-parsed.data', 'dm-prefill.data']),
    'candidate_catalog': dict(  # 第 5 個輸出 placeholder：驗證者第 1 輪指出提示字與 cw-reference-info 對不起來（T-W3）
        outputs=['cw-reference.options', 'cw-candidate.options', 'cw-comparison.options', 'cw-reference.value',
                 'cw-reference.placeholder'],
        inputs=['dm-snapshot.value', 'dm-refresh.data', 'screen.data', 'dm-last-report.data'],
        state=['cw-reference.value']),
    'catalog': dict(
        outputs=['rv-source.options', 'rv-snapshot.options', 'rv-report.options', 'rv-process.options',
                 'rv-source.value', 'rv-snapshot.value'],
        inputs=['dm-refresh.data', 'registry-refresh.data', 'screen.data', 'dm-last-candidate.data'],
        state=['rv-source.value', 'rv-snapshot.value']),
    'evaluate': dict(
        outputs=['dm-eval-message.children', 'dm-report.value', 'dm-refresh.data', 'dm-report.options',
                 'dm-last-report.data'],
        inputs=['dm-evaluate.n_clicks'], state=None),  # state 原本 11 個，不改、不比
    'fit_candidate': dict(
        outputs=['cw-fit-message.children', 'cw-candidate.options', 'cw-candidate.value', 'dm-refresh.data',
                 'dm-last-candidate.data'],
        inputs=['cw-fit.n_clicks'], state=None),
    'compare_candidate': dict(
        outputs=['cw-compare-message.children', 'cw-comparison.options', 'cw-comparison.value', 'dm-refresh.data',
                 'dm-last-candidate.data'],
        inputs=['cw-compare.n_clicks'], state=['cw-candidate.value', 'dm-snapshot.value']),
}
# 用來在整個 app 找出各 callback 的「獨有輸出」（只有這個 callback 輸出它；_output_parts 去掉 @ 之後比）
UNIQUE_OUTPUT = {'next_step': 'dm-check-next.children', 'columns': 'dm-prefill-note.children',
                 'candidate_catalog': 'cw-reference.options', 'catalog': 'rv-snapshot.options',
                 'evaluate': 'dm-eval-message.children', 'fit_candidate': 'cw-fit-message.children',
                 'compare_candidate': 'cw-compare-message.children', 'units': 'dm-units.data'}
# D1（W1 §5.4 (c)）新增的 5 個 callback；依名稱找。reset_value_kind_confirmation 的 Input 不在這裡比（T-W1-14 鎖，不重複）
D1_WIRING = {
    'lab_settings': dict(outputs=['dm-lab.data'], inputs=['dm-y-col.value'],
                         state=['dm-lab.data', 'dm-parsed.data', 'dm-prefill.data'], prevent=False),
    'reset_lab_confirmation': dict(outputs=['dm-lab-confirm.value'], inputs=['dm-lab.data', 'dm-y-col.value', 'dm-parsed.data'], state=[],
                                   prevent=True),
    'prefill_value_kind': dict(outputs=['dm-value-kind.value', 'dm-time-stamp-at.value'], inputs=['dm-prefill.data'],
                               state=[], prevent=True),
    'time_stamp_options': dict(outputs=['dm-time-stamp-at.options', 'dm-time-stamp-note.children'],
                               inputs=['dm-value-kind.value'], state=[], prevent=False),
    'reset_value_kind_confirmation': dict(outputs=['dm-value-kind-confirm.value'], inputs=None, state=[], prevent=True),
}
# D2（W1b §3.5 (d)）：資料夾匯入的 callback（save_folder_snapshot 另外比，它的 State 有 pattern）
D2_WIRING = {
    'scan_folder': dict(outputs=['dm-parsed.data', 'dm-preview.children', 'dm-parse-message.children', 'dm-folder-choices.children'],
                        inputs=['dm-folder-scan.n_clicks'],
                        state=['dm-folder-path.value', 'dm-folder-pattern.value', 'dm-folder-header.value',
                               'dm-folder-encoding.value', 'dm-folder-delimiter.value']),
    'folder_files': dict(outputs=['dm-folder-files.children'],
                         inputs=['dm-parsed.data', 'dm-time.value', 'dm-timezone.value', 'dm-cadence.value', 'dm-machine-col.value'],
                         state=[]),
    'compare_overlaps': dict(outputs=['dm-folder-choices.children'], inputs=['dm-folder-compare.n_clicks'],
                             state=['dm-parsed.data', 'dm-time.value', 'dm-timezone.value', 'dm-machine-col.value',
                                    'dm-machine-fixed.value']),
    'folder_root': dict(outputs=['dm-folder-root.children', 'dm-folder-root.style'],
                        inputs=['dm-source-kind.value', 'dm-folder-scan.n_clicks'], state=[]),
    'reset_range_confirmation': dict(outputs=['dm-range-confirm.value'], inputs=['dm-units.data', 'dm-parsed.data'], state=[]),
}


# ---------------- helpers ----------------
def _calls_of(app):
    return {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values() if 'callback' in v}


def _dw_calls(root, registry=None, models=None):
    app = Dash(__name__)
    view.register(app, data_dir=root, registry_path=registry or root / 'registry.json', models_dir=models or root)
    return _calls_of(app)


def _rw_calls(w, root):
    app = Dash(__name__)
    rw.register(app, data_dir=w.root, registry_path=str(root / 'registry.json'), models_dir=str(root))
    return _calls_of(app)


def _cw_calls(root):
    app = Dash(__name__)
    cw.register(app, data_dir=root)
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


def _ids(node):
    out = []
    for c in _walk(node):
        i = getattr(c, 'id', None)
        if i is not None:
            out.append(tuple(sorted(i.items())) if isinstance(i, dict) else i)
    return out


def _next_ids(node):
    return [c.id for c in _walk(node) if isinstance(getattr(c, 'id', None), dict) and c.id.get('type') == 'dm-next']


def _next_labels(node):
    return [c.children for c in _walk(node) if isinstance(getattr(c, 'id', None), dict) and c.id.get('type') == 'dm-next']


def _split(out):
    out = list(out)
    return out[:7], out[7:14], out[14:18]


def _output_parts(c):
    return [p.split('@')[0] for p in c['output'].strip('.').split('...')]


def _sept_oct(base):
    w = DataWorkspace(base / 'ws')
    u1 = w.upload('sep.csv', fx3_frame().to_csv(index=False).encode())
    rec_sep = w.create_snapshot(u1['id'], spec(invalid_codes={'FEED': ['-9999'], 'TEMP': ['99999', 'Bad Input']}),
                                title='9 月 FX3')
    f = fx3_frame()
    f['時間'] = pd.date_range('2026-10-01 08:00', periods=len(f), freq='min').strftime('%Y-%m-%d %H:%M:%S')
    u_oct = w.upload('oct.csv', f.to_csv(index=False).encode())
    return w, rec_sep, u_oct


def _oct_parsed(calls, u_oct):
    return calls['parse_file'](1, u_oct['id'], None, 1, 'utf-8-sig', ',')[0]


def _save_oct(calls, parsed_oct, u_oct, rows, *tail):
    return calls['save_snapshot'](1, parsed_oct, u_oct['id'], None, 1, 'utf-8-sig', ',', '10 月 FX3', '時間', 'Asia/Taipei',
                                  60, '機台', None, '產品', None, None, 'steady', None, None, list(FEATURES), rows, *tail)


def _evaluated(base):
    """照 test_data_workspace_ui::test_save_and_evaluate_return_selectable_evidence_in_the_same_response 的前半（全部放 base）。"""
    import numpy as np
    from health_index.deploy.bundle import build_bundle, save
    from health_index.health import HealthIndex
    base.mkdir(parents=True, exist_ok=True)
    root = base / 'workspace'; workspace = DataWorkspace(root)
    x = np.random.default_rng(31).normal(size=(100, 3))
    bundle = build_bundle('A', HealthIndex().fit(x), ['p', 't', 'f'], golden=x, created_at='test', window=20,
                          compute_fwer=False)
    save(bundle, str(base / 'model.joblib'))
    registry = base / 'registry.json'
    registry.write_text(json.dumps(dict(processes=[dict(id='P', display_name='P')],
        models=[dict(id='v1', process_id='P', version=1, path='model.joblib')])), encoding='utf-8')
    frame = pd.DataFrame(x[:40], columns=['p', 't', 'f'])
    frame['time'] = pd.date_range('2026-09-01', periods=40, freq='min')
    upload = workspace.upload('test.csv', frame.to_csv(index=False).encode())
    calls = _dw_calls(root, registry=registry, models=base)
    parsed = dict(upload_id=upload['id'], parse=dict(PARSE))
    saved = calls['save_snapshot'](1, parsed, upload['id'], None, 1, 'utf-8-sig', ',', 'new file',
        'time', 'Asia/Taipei', 60, None, '001', None, 'A', None, 'steady', None, None,
        ['p', 't', 'f'], [dict(source=c, unit='unitless') for c in ['p', 't', 'f']])
    snapshot_id = saved[1]
    info, _, rows, _, _, anchor, _ = calls['model_mapping']('v1', snapshot_id)
    for row in rows:
        row['unit'] = 'unitless'
    completed = calls['evaluate'](1, snapshot_id, 'v1', info, rows, '001', 'A', 60, anchor, 'engineer',
                                  'fixture contract', ['confirmed'])
    calls['_eval_args'] = (snapshot_id, 'v1', info, rows, '001', 'A', 60, anchor)
    return calls, workspace, snapshot_id, completed


def _ok_api(rec, seen):
    def fake(*args, **kwargs):
        seen.append(1)
        return {'kind': 'ok', 'snapshot': rec, 'loaded': {'id': 'x', 'revision': 1}, 'text': '抓了 300 筆'}
    return fake


def _api_save(calls, *tail):
    return calls['save'](1, None, None, *([None] * (len(api_sources._FIELDS) + 4 + 15)), *tail)


def _candidate(case):
    """case fixture 建一個候選並比較：回 (calls, S, R1, fit 回傳, compare 回傳)。"""
    old, _, imported, _ = case
    inputs = imported()
    plan = old.prepare(inputs)
    calls = _cw_calls(old.root)
    S, R1 = inputs['snapshot_id'], inputs['report_id']
    out = calls['fit_candidate'](1, plan['id'], S, R1, inputs['train_start'], inputs['train_end'],
                                 inputs['compare_start'], inputs['compare_end'], '', 'engineer', APPROVAL['note'],
                                 ['stable', 'qualified'])
    compared = calls['compare_candidate'](1, out[2], S)
    return calls, S, R1, out, compared


# ---------------- B5-3 重讀欄位保留交集 ----------------
def test_tw1_rereading_columns_keeps_the_selection_that_still_exists(tmp_path):
    """T-W1 WHY：每月重讀欄位（改表頭列、換工作表）不能把 22 個參數清空要重選（報告 T4 重選）；只拿掉新檔沒有的欄。
    時間、機台、產品沒有可保留的值時照原本規則依欄名自動挑。

    期望值改變（D1）：化驗值欄位改成多選，值是清單；保留交集的規則與製程參數相同。"""
    columns = _dw_calls(tmp_path / 'nb')['columns']
    current = ['時間', '機台', '產品', '模式', None, ['Q'], ['FEED', 'TEMP', 'PRES']]
    names = ['時間', 'FEED', 'TEMP', '產品', '機台', '模式', 'Q', 'NEW']  # PRES 不見了
    options, values, carried = _split(columns(dict(upload_id='u2', parse=PARSE, columns=names), *current))
    assert options == [names] * 7
    assert values == ['時間', '機台', '產品', '模式', None, ['Q'], ['FEED', 'TEMP']]
    assert carried == NO_PREFILL
    renamed = ['Time', 'FEED', 'TEMP', '產品', '機台', '模式']  # 時間欄改名、品質欄不見
    _, values, _ = _split(columns(dict(upload_id='u3', parse=PARSE, columns=renamed), *current))
    assert values == ['Time', '機台', '產品', '模式', None, None, ['FEED', 'TEMP']]


def test_tw1b_failed_reread_keeps_everything_on_screen(tmp_path):
    """T-W1b WHY：讀取失敗（表頭列打錯、編碼錯）不能把畫面上的選擇清掉，否則修好再讀還要重選。"""
    columns = _dw_calls(tmp_path / 'nb')['columns']
    out = columns(None, '時間', '機台', '產品', '模式', None, 'Q', ['FEED', 'TEMP', 'PRES'])
    assert len(out) == 18 and all(v is no_update for v in out)


def test_tw1c_kept_parameters_refresh_raw_extremes_from_the_new_file(tmp_path):
    """T-W1c WHY：重讀保留參數時，「原檔最小／最大」要依這次讀的檔重算，否則看不出新檔有沒有 -9999。
    與既有 test_units_table_prefills_default_codes_keeps_inputs_and_shows_raw_extremes 的差別：那條兩次用同一份
    parsed；這裡舊列帶著上一份檔的極值、換成另一份檔的 parsed（G4 保留交集後才會發生）。"""
    units = _dw_calls(tmp_path / 'nb')['units']
    old = [dict(source='FEED', unit='t/h', codes='-9999', raw_min='1（第 2 列）', raw_max='2（第 3 列）', low='0', high=''),
           dict(source='TEMP', unit='C', codes='', raw_min='—', raw_max='—', low='', high='')]
    parsed_new = dict(raw_range={'FEED': [-9999.0, 40, 12.5, 7], 'TEMP': [47.1, 10, 99999.0, 264]})
    rows = units(['FEED', 'TEMP'], old, parsed_new)
    assert [(r['unit'], r['codes'], r['low']) for r in rows] == [('t/h', '-9999', '0'), ('C', '', '')]
    assert (rows[0]['raw_min'], rows[0]['raw_max']) == ('-9999（第 40 列）', '12.5（第 7 列）')
    assert rows[1]['raw_max'] == '99999（第 264 列）'


# ---------------- B5-3 同表頭帶入 ----------------
def test_tw2_same_header_prefills_roles_parameters_units_and_codes(tmp_path):
    """T-W2 WHY：同一個 PI 匯出範本每月的檔，不必重選欄位與單位（T4）；上次刻意不宣告代碼的參數，帶入後不能又被補上
    預設代碼（會把合法值標成無效）。量測上下限不帶（Q5 有自己的確認關卡）。"""
    w, rec_sep, u_oct = _sept_oct(tmp_path / 'sep')
    assert rec_sep['header'] == HEADER
    calls = _dw_calls(w.root)
    parsed_oct = _oct_parsed(calls, u_oct)
    _, values, (prefill, note, box, confirm) = _split(calls['columns'](parsed_oct, *[None] * 7))
    assert values == ['時間', '機台', '產品', None, None, None, ['FEED', 'TEMP', 'PRES']]
    assert prefill == {'snapshot_id': rec_sep['id'], 'title': '9 月 FX3', 'units': UNITS,
                       'codes': {'FEED': '-9999', 'TEMP': '99999、Bad Input', 'PRES': ''}}
    assert '已從「9 月 FX3」帶入欄位設定，請逐欄核對' in _text(note)
    assert note.children[0].style == {'color': '#c2410c', 'fontWeight': 600}
    assert box == {} and confirm == []
    rows = calls['units'](list(FEATURES), [], parsed_oct, prefill)
    assert [r['unit'] for r in rows] == [UNITS[c] for c in FEATURES]
    assert [r['codes'] for r in rows] == ['-9999', '99999、Bad Input', '']  # PRES 是空的，不是預設代碼
    assert all(r['low'] == '' and r['high'] == '' for r in rows)


def test_tw2b_prefilled_settings_need_the_check_before_save(tmp_path):
    """T-W2b WHY：帶入是別份資料的設定，要匯入者逐欄核對並明確勾選（P0-11 Q1「由匯入者宣告」）；沒勾就存等於讓系統
    替人宣告。勾了才保存，存下來的是帶入（核對過）的單位與代碼，並記下表頭供下次帶入。"""
    w, rec_sep, u_oct = _sept_oct(tmp_path / 'sep')
    calls = _dw_calls(w.root)
    parsed_oct = _oct_parsed(calls, u_oct)
    prefill = calls['columns'](parsed_oct, *[None] * 7)[14]
    rows = calls['units'](list(FEATURES), [], parsed_oct, prefill)
    blocked = _save_oct(calls, parsed_oct, u_oct, rows, None, prefill, [])
    assert '尚未保存' in _text(blocked[0]) and '逐欄核對' in _text(blocked[0])
    assert all(v is no_update for v in blocked[1:])
    assert len(w.snapshots()) == 1
    saved = _save_oct(calls, parsed_oct, u_oct, rows, None, prefill, ['confirmed'])
    assert '資料版本已保存' in _text(saved[0])
    assert len(w.snapshots()) == 2
    new = w.snapshots()[0]
    assert new['id'] == saved[1]
    assert new['mapping']['invalid_codes'] == {'FEED': [-9999.0], 'TEMP': [99999.0, 'Bad Input']}
    assert new['mapping']['units'] == UNITS and new['header'] == HEADER
    assert _next_ids(saved[0]) == [{'type': 'dm-next', 'action': 'check', 'from': 'save', 'ref': new['id'],
                                    'snapshot': new['id']}]


def test_tw2c_no_prefill_when_header_differs_selection_survives_or_api(tmp_path):
    """T-W2c WHY：「完全相同」（欄名與順序）才帶入——欄位錯位會把別欄當參數；正在編輯的選擇不能被蓋掉；API 試抓不帶入
    （那條路畫面寫明不帶）；舊版本沒有表頭不能亂比；多份相符取最新一份。"""
    w, rec_sep, u_oct = _sept_oct(tmp_path / 'sep')
    columns = _dw_calls(w.root)['columns']
    swapped = ['時間', 'TEMP', 'FEED', 'PRES', '產品', '機台']
    for names, current in ((swapped, [None] * 7), (HEADER + ['NEW'], [None] * 7)):
        assert _split(columns(dict(upload_id=u_oct['id'], parse=PARSE, columns=names), *current))[2] == NO_PREFILL
    _, values, carried = _split(columns(dict(upload_id=u_oct['id'], parse=PARSE, columns=HEADER), *[None] * 6, ['FEED']))
    assert values[6] == ['FEED'] and carried == NO_PREFILL
    _, values, carried = _split(columns(dict(upload_id=u_oct['id'], parse=PARSE, columns=HEADER),
                                        *[None] * 6, ['OLD_ONLY']))
    assert carried[0]['snapshot_id'] == rec_sep['id'] and values[6] == list(FEATURES)
    api = dict(api=True, upload_id=None, parse=None, columns=HEADER)
    assert _split(columns(api, *[None] * 7))[2] == NO_PREFILL
    # 防呆：即使 API 試抓的 dm-parsed 帶了 upload_id（目前不會），仍以 api 旗標為準不帶入
    assert _split(columns({**api, 'upload_id': u_oct['id']}, *[None] * 7))[2] == NO_PREFILL
    assert view.prefill_source([{'id': 'old', 'title': '舊', 'mapping': {}}], HEADER) is None
    newest, older = dict(id='B', header=list(HEADER)), dict(id='A', header=list(HEADER))
    assert view.prefill_source([newest, older], HEADER) is newest


def test_tw2d_header_is_not_part_of_the_version_identity(tmp_path):
    """T-W2d WHY：加記表頭不能改變資料版本身分：升級前存的舊紀錄（身分不含表頭）在升級後重存同一份檔、同一組設定，
    不能變成兩個版本。（例外：D1 把資料版本格式升到 schema 2，D1 之前存的版本在升級後重存，會一次性多一個新版本；見 W1
    §1.3 第 8 點、主代理擇定 Q5。這條測的『表頭不在身分』照舊。）"""
    w = DataWorkspace(tmp_path / 'id')
    u = w.upload('fx3.csv', fx3_frame().to_csv(index=False).encode())
    rec1 = w.create_snapshot(u['id'], spec())
    old = _digest(_json(dict(upload=u['id'], mapping=canonical_mapping({**spec(), 'header_row': 1}),
                             parse=dict(PARSE), data_digest=rec1['data_sha256'])).encode())
    assert rec1['header'] == HEADER
    assert rec1['identity'] == old
    legacy = {k: v for k, v in rec1.items() if k != 'header'}  # 模擬本批之前存的紀錄
    con = sqlite3.connect(w.db)
    con.execute('UPDATE snapshots SET body=?, identity=? WHERE id=?', (_json(legacy), old, rec1['id']))
    con.commit(); con.close()
    rec2 = w.create_snapshot(u['id'], spec())
    assert rec2['id'] == rec1['id'] and 'header' not in rec2
    assert len(w.snapshots()) == 1


def test_tw2e_reread_after_prefill_keeps_the_check_before_save(tmp_path, monkeypatch):
    """T-W2e WHY：帶入後再按一次「讀取欄位與預覽」（改表頭列、手滑雙擊）不能讓「要勾核對才能保存」消失——單位與無效值
    代碼仍是帶入的，沒勾就能存等於系統替人宣告（P0-11 Q1）；帶入的參數都不在了才收起；參數全部取消後重讀而重新帶入同一份，
    是新的帶入，勾選要清掉重新核對；API 存檔是同一份表單的另一個出口，關卡要一樣。"""
    w, rec_sep, u_oct = _sept_oct(tmp_path / 'sep')
    calls = _dw_calls(w.root)
    parsed_oct = _oct_parsed(calls, u_oct)
    first = calls['columns'](parsed_oct, *[None] * 7)
    values, p = list(first[7:14]), first[14]
    rows = calls['units'](values[6], [], parsed_oct, p)
    again = calls['columns'](parsed_oct, *values, p)
    assert list(again[7:14]) == values
    assert all(v is no_update for v in again[14:18])
    assert view.column_choices(parsed_oct, values, w.snapshots(), p)[1] is p
    # 把參數全部取消再讀同一份檔：表頭相同、沒有保留的參數 → 系統重新帶入同一份（內容與 p 相同，但是新的帶入）。
    # 參數取消時單位表那幾列已被拿掉，重新帶入後單位與代碼又是來源的值，之前勾的核對不涵蓋現在畫面上的設定，
    # 勾選要清掉重新核對（§3.4.5 判斷沿用用 is）；改用 == 會當成沿用、四個輸出不動，勾過的核對留著，沒核對就能存。
    redo = calls['columns'](parsed_oct, *values[:6], [], p)
    assert redo[13] == values[6]
    assert redo[14] == p and redo[14] is not p
    assert redo[16] == {} and redo[17] == []
    blocked = _save_oct(calls, parsed_oct, u_oct, rows, None, p, [])
    assert '尚未保存' in _text(blocked[0]) and '逐欄核對' in _text(blocked[0])
    assert len(w.snapshots()) == 1
    parsed_x = dict(upload_id='ux', parse=dict(PARSE), columns=['時間', 'A', 'B'])
    cleared = calls['columns'](parsed_x, *values, p)
    assert list(cleared[14:18]) == NO_PREFILL and cleared[13] == []
    seen = []
    monkeypatch.setattr(api_sources, 'save_and_pull', _ok_api(rec_sep, seen))
    held = _api_save(calls, p, [])
    assert '尚未保存' in _text(held[0]) and '逐欄核對' in _text(held[0]) and seen == []
    assert all(v is no_update for v in held[1:])
    done = _api_save(calls, p, ['confirmed'])
    assert seen == [1] and '已從 API 抓成資料版本' in _text(done[0])


# ---------------- B5-4 自動選取 ----------------
def test_tw3_check_report_just_finished_is_selected_for_the_candidate_step(case):
    """T-W3 WHY：T5 重選 (1)：剛做的檢查報告到候選步驟還要再選一次；但使用者手動選的不能被每次刷新蓋掉；多份時不能亂猜，
    要說明為什麼沒選；下拉的提示字要與旁邊的說明一致（已有報告時不能還叫人「先去完成一次檢查」）；切到別份資料時，
    上一份資料的報告不能還掛在選單上。"""
    old, frame, imported, _ = case
    calls = _cw_calls(old.root)
    catalog = calls['candidate_catalog']
    assert '先切換「用原模型檢查」，完成一次檢查' in catalog(None, None, 'data', None, None, triggered=set())[4]
    first = imported()
    S, R1 = first['snapshot_id'], first['report_id']
    only = catalog(S, None, 'data', None, None, triggered=set())
    assert len(only) == 5 and only[3] == R1
    second = imported()
    assert second['snapshot_id'] == S and second['report_id'] != R1
    R2 = second['report_id']
    last = {'id': R2, 'snapshot_id': S}
    assert catalog(S, 'x', 'data', last, R1, triggered={'dm-last-report.data', 'dm-refresh.data'})[3] == R2
    assert catalog(S, 'x', 'data', last, R1, triggered={'dm-refresh.data'})[3] is no_update
    unpicked = catalog(S, 'x', 'data', None, None, triggered={'dm-snapshot.value'})
    assert unpicked[3] is no_update
    elsewhere = {'id': R2, 'snapshot_id': 'OTHER'}
    assert catalog(S, 'x', 'data', elsewhere, None, triggered={'dm-last-report.data'})[3] is no_update
    assert catalog(S, 'x', 'data', elsewhere, R1, triggered={'dm-last-report.data'})[3] is no_update
    assert '這份資料有 2 份檢查報告，請選一份' in _text(calls['reference_info'](None, S)[0])
    assert unpicked[4] == '請選一份檢查報告'  # 與上一行說同一件事；不是「先切換…完成一次檢查」
    # 原本在另一份資料選了它的報告，切到這份（2 份報告、沒有剛完成的）→ 清成 None，旁邊說明才會是「請選一份」；
    # 留著別份資料的報告（不在這份的選項裡），說明會變成「報告無法使用：必須使用同一資料版本…」，帶入建議時間也會失敗。
    R3 = imported(frame.assign(p=frame['p'] + 0.5))['report_id']
    assert catalog(S, 'x', 'data', None, R3, triggered={'dm-snapshot.value'})[3] is None


def test_tw3b_validation_step_gets_the_new_candidate_and_its_data(ready):
    """T-W3b WHY：T5 重選 (2)(3)：剛建的候選與它用的資料版本到驗證步驟還要再選；但每次 dm-refresh 都帶入會蓋掉手動選擇
    並重設驗證範圍；選項外的值會被 Dropdown 清掉（畫面卻以為帶了）。"""
    w, _, root, inputs, c = ready
    catalog = _rw_calls(w, root)['catalog']
    S = inputs['snapshot_id']
    last = {'id': c['id'], 'snapshot_id': S}
    out = catalog(0, 0, 'data', last, None, None, triggered={'dm-last-candidate.data', 'dm-refresh.data'})
    assert len(out) == 6 and out[4] == 'candidate:' + c['id'] and out[5] == S
    sources, snapshots = [o['value'] for o in out[0]], [o['value'] for o in out[1]]
    assert out[4] in sources and out[5] in snapshots
    assert catalog(0, 0, 'data', last, None, None, triggered={'dm-refresh.data'})[4:] == (no_update, no_update)
    assert catalog(0, 0, 'data', last, 'candidate:' + c['id'], S,
                   triggered={'dm-last-candidate.data'})[4:] == (no_update, no_update)
    assert catalog(0, 0, 'data', {'id': 'nope', 'snapshot_id': S}, None, None,
                   triggered={'dm-last-candidate.data'})[4:] == (no_update, no_update)
    assert catalog(0, 0, 'data')[4:] == (no_update, no_update)  # 不在 callback 裡（test_storage_ui 的呼叫方式）
    assert rw.pick_source('report:' + inputs['report_id'], S, sources, snapshots) == ('report:' + inputs['report_id'], S)
    assert rw.pick_source('report:nope', S, sources, snapshots) == (no_update, no_update)


def test_tw3c_results_record_what_was_just_made(tmp_path, case):
    """T-W3c WHY：「剛產生的物件」要被記下來，自動選取才有依據；失敗不能記（會選到不存在或錯的東西）。"""
    calls_ev, _, snapshot_id, completed = _evaluated(tmp_path / 'ev')
    assert len(completed) == 5 and completed[4] == {'id': completed[1], 'snapshot_id': snapshot_id}
    s, m, info, rows, *rest = calls_ev['_eval_args']
    failed = calls_ev['evaluate'](1, s, m, None, rows, *rest, 'engineer', 'fixture contract', ['confirmed'])
    assert len(failed) == 5 and failed[4] is no_update
    calls, S, R1, out, compared = _candidate(case)
    assert out[4] == {'id': out[2], 'snapshot_id': S}
    assert calls['fit_candidate'](1, None, S, R1, '', '', '', '', '', 'engineer', 'n', [])[4] is no_update
    assert compared[4] == {'id': out[2], 'snapshot_id': S}
    assert calls['compare_candidate'](1, 'nope', S)[4] is no_update


# ---------------- B5-5 下一步 ----------------
def test_tw4_result_messages_carry_next_step_buttons_with_the_new_object(tmp_path, case, monkeypatch):
    """T-W4 WHY：T4、T5「檢查完沒有下一步」的死路；按鈕要指名是哪一份（id 帶 ref、snapshot），按了才帶得對。
    失敗的訊息不能有下一步（會帶到不存在的東西）。"""
    w, _, u_oct = _sept_oct(tmp_path / 'sep')
    calls = _dw_calls(w.root)
    parsed_oct = _oct_parsed(calls, u_oct)
    rows = [{**r, 'unit': UNITS[r['source']]} for r in calls['units'](list(FEATURES), [], parsed_oct)]  # 不帶入
    saved = _save_oct(calls, parsed_oct, u_oct, rows)
    rec = w.snapshots()[0]
    assert saved[1] == rec['id']
    save_ids = [{'type': 'dm-next', 'action': 'check', 'from': 'save', 'ref': rec['id'], 'snapshot': rec['id']}]
    assert _next_ids(saved[0]) == save_ids
    assert _next_labels(saved[0]) == ['下一步：用原模型檢查這份資料']
    monkeypatch.setattr(api_sources, 'save_and_pull', _ok_api(rec, []))
    assert _next_ids(_api_save(calls)[0]) == save_ids
    bad = calls['save_snapshot'](1, parsed_oct, 'wrong', None, 1, 'utf-8-sig', ',', 't', '時間', 'Asia/Taipei', 60, '機台',
                                 None, '產品', None, None, 'steady', None, None, list(FEATURES), [])
    assert '尚未保存' in _text(bad[0]) and _next_ids(bad[0]) == []

    calls_ev, _, snapshot_id, completed = _evaluated(tmp_path / 'ev')
    report_id = completed[1]
    assert _next_ids(completed[0]) == [
        {'type': 'dm-next', 'action': 'candidate', 'from': 'check', 'ref': report_id, 'snapshot': snapshot_id},
        {'type': 'dm-next', 'action': 'validate', 'from': 'check', 'ref': report_id, 'snapshot': snapshot_id}]
    assert _next_labels(completed[0]) == ['下一步：用這份資料建立候選（新基準）', '下一步：保留原模型，驗證並換首頁使用的資料']
    s, m, info, rows, *rest = calls_ev['_eval_args']
    failed = calls_ev['evaluate'](1, s, m, None, rows, *rest, 'engineer', 'fixture contract', ['confirmed'])
    assert '檢查未完成' in _text(failed[0]) and _next_ids(failed[0]) == []

    cw_calls, S, _, out, compared = _candidate(case)
    assert _next_ids(compared[0]) == [
        {'type': 'dm-next', 'action': 'validate', 'from': 'compare', 'ref': out[2], 'snapshot': S}]
    assert _next_labels(compared[0]) == ['下一步：驗證這個候選並選擇首頁使用版本']
    missing = cw_calls['compare_candidate'](1, 'nope', S)
    assert '比較未完成' in _text(missing[0]) and _next_ids(missing[0]) == []


def test_tw4b_next_step_switches_shows_scrolls_and_brings_the_object(tmp_path, monkeypatch):
    """T-W4b WHY：按了要真的帶到正確區塊、帶好那一份、捲過去；區塊要在同一次回應顯示，否則捲動那一刻區塊還隱藏、不會捲；
    驗證只帶驗證區、不碰候選區的報告；選項外的值不能寫（Dropdown 會清掉、提示卻說帶了）；重新掛載的舊按鈕不能自己跳頁。"""
    next_step = _dw_calls(tmp_path / 'nb')['next_step']
    SRC = [{'label': 'r', 'value': 'report:R'}, {'label': 'c', 'value': 'candidate:C'}]
    SNAP = [{'label': 's', 'value': 'S'}]

    def press(action, source, ref, *state, value=1):
        monkeypatch.setattr(view, 'ctx', SimpleNamespace(
            triggered_id={'type': 'dm-next', 'action': action, 'from': source, 'ref': ref, 'snapshot': 'S'},
            triggered=[{'value': value}]))
        return next_step([value], *state)

    out = press('candidate', 'check', 'R', 'OTHER', SRC, SNAP, None, None)
    assert len(out) == 14 and out[0] == 'candidate'
    assert out[1] == '' and out[3] == '' and '接續剛完成的檢查' in _text(out[2])
    assert tuple(out[4:7]) == view.section_styles('candidate')
    assert tuple(out[7:10]) == rw.panel_state('candidate')
    assert out[10] == 'S' and out[11] == {'id': 'R', 'snapshot_id': 'S'}
    assert out[12] is no_update and out[13] is no_update
    assert press('candidate', 'check', 'R', 'S', SRC, SNAP, None, None)[10] is no_update

    out = press('validate', 'compare', 'C', 'OTHER', SRC, SNAP, None, None)
    assert out[0] == 'validate' and '接續剛完成的比較' in _text(out[3]) and out[1] == '' and out[2] == ''
    assert out[10] is no_update and out[11] is no_update
    assert out[12] == 'candidate:C' and out[13] == 'S'
    assert tuple(out[4:10]) == (HIDDEN, HIDDEN, HIDDEN, {}, HIDDEN, False)

    out = press('check', 'save', 'S', 'OTHER', SRC, SNAP, None, None)
    assert out[0] == 'check' and '接續剛保存的資料' in _text(out[1]) and out[2] == '' and out[3] == ''
    assert out[10] == 'S' and out[11] is no_update and out[12] is no_update and out[13] is no_update

    out = press('check', 'save', 'S', 'OTHER', SRC, SNAP, None, None, value=0)
    assert len(out) == 14 and all(v is no_update for v in out)

    out = press('validate', 'check', 'R', 'OTHER', SRC, SNAP, None, None)
    assert out[0] == 'validate' and '接續剛完成的檢查' in _text(out[3])
    assert out[10] is no_update and out[11] is no_update
    assert out[12] == 'report:R' and out[13] == 'S'
    out = press('validate', 'check', 'R', 'OTHER', SRC[1:], SNAP, None, None)
    assert out[12] is no_update and out[13] is no_update and '接續剛完成的檢查' in _text(out[3])
    out = press('validate', 'check', 'R', 'OTHER', SRC, SNAP, 'report:R', 'S')
    assert out[12] is no_update and out[13] is no_update


def test_tw4c_hint_areas_sit_at_the_top_of_their_sections_and_autoscroll(tmp_path):
    """T-W4c WHY：捲動靠這三個提示區；放錯區塊會捲到看不到的地方，放在標題之後標題會被捲出視窗；下一步與手動切換要顯示
    同一組區塊——「哪個動作顯示哪些區塊」原本沒有任何測試守。（每個目標恰好註冊一個捲動 callback：test_ts1 已逐一檢查
    AUTOSCROLL_TARGETS 全部，不重複。）"""
    def node(tree, id_):
        return next(c for c in _walk(tree) if getattr(c, 'id', None) == id_)

    assert node(view.layout(), 'dm-existing').children[0].id == 'dm-check-next'
    for tree, panel, hint in ((cw.layout(), 'cw-panel', 'cw-next'), (rw.layout(), 'rv-panel', 'rv-next')):
        section = next(c for c in node(tree, panel).children if isinstance(c, html.Section))
        assert section.children[0].id == hint
        assert isinstance(section.children[1], html.H2)
    for target in ('dm-check-next', 'cw-next', 'rv-next'):
        assert target in wb.AUTOSCROLL_TARGETS, target
    assert view.section_styles('check') == ({}, {}, HIDDEN)
    assert view.section_styles('candidate') == (HIDDEN, HIDDEN, {})
    assert view.section_styles('validate') == (HIDDEN, HIDDEN, HIDDEN)
    assert rw.panel_state('validate') == ({}, HIDDEN, False)
    assert rw.panel_state('check') == rw.panel_state('candidate') == (HIDDEN, {}, True)
    calls = _dw_calls(tmp_path / 'nb')
    for a in ('check', 'candidate', 'validate'):
        assert tuple(calls['choose_action'](a)) == view.section_styles(a)
        assert tuple(calls['show'](a)) == rw.panel_state(a)


def test_tw4d_next_buttons_never_duplicate_ids_on_the_data_page():
    """T-W4d WHY：保存、檢查、比較的訊息同時掛在頁面上（不同區塊），id 撞了 Dash 會報錯、按鈕失靈；每顆按鈕都要有對應的
    提示與捲動目標。"""
    tree = html.Div([view.layout(), wb.next_buttons('save', ref='S', snapshot='S'),
                     wb.next_buttons('check', ref='R', snapshot='S'), wb.next_buttons('compare', ref='C', snapshot='S')])
    ids = _ids(tree)
    assert len(ids) == len(set(ids))
    assert set(wb.NEXT_STEPS) == {'save', 'check', 'compare'}
    for source, steps in wb.NEXT_STEPS.items():
        for action, _ in steps:
            assert action in view.NEXT_TARGETS and (action, source) in view.NEXT_HINTS


def test_tw4e_callback_wiring_matches_the_spec():
    """T-W4e WHY：直接呼叫函式的測試看不到接線：輸出宣告順序與回傳順序不一致、按鈕 id 的鍵和 pattern 對不上（瀏覽器裡
    按了沒反應）、漏設 prevent_initial_call、驗證區又接回 dm-last-report，其他測試全部仍會綠。

    期望值改變（D1）：保存多帶化驗值設定與取值方式，新 State 與輸出接在最後（既有測試用位置參數直接呼叫，不能插在中間）；
    新的 5 個 callback 的接線也在這裡鎖，直接呼叫函式的測試看不到接線。

    期望值擴充（D2）：直接呼叫函式的測試看不到 Dash 宣告的 State 順序。save_folder_snapshot 有 31 個參數（2.1 版多兩個重疊選擇），
    順序錯一格值就傳給別的參數，不會報錯——例如兩個確認框對調，勾了「儀表量程」就讓化驗值確認放行，lab_confirmation 照樣存進資料
    版本（W1b 審查 A 必修 2）。D1 新增 callback 時也是擴充這一條。

    期望值改變（D2 修正回合，V1 建議修 3）：化驗值、量測極限的確認也接在 dm-parsed 上，重新讀取或重新列出就不算數（比照既有的
    reset_value_kind_confirmation）：換資料夾後帶著舊勾選，新資料從沒被提醒就存下確認紀錄。"""
    found = {}
    for name, unique in UNIQUE_OUTPUT.items():
        hits = [c for c in ui.app._callback_list if unique in _output_parts(c)
                and (ui.app.callback_map.get(c['output']) or {}).get('callback')]
        assert len(hits) == 1, (name, unique)
        assert ui.app.callback_map[hits[0]['output']]['callback'].__name__ == name
        found[name] = hits[0]
    # D1：新的 5 個 callback 依名稱找（reset_lab_confirmation 唯一的輸出 dm-lab-confirm.value 也是 save_snapshot 的輸出，
    # UNIQUE_OUTPUT 找不到唯一的一個）
    for name in ('save_snapshot', 'save') + tuple(D1_WIRING):
        hits = [c for c in ui.app._callback_list
                if ((ui.app.callback_map.get(c['output']) or {}).get('callback') or SimpleNamespace(__name__=''))
                .__name__ == name]
        assert len(hits) == 1, name
        found[name] = hits[0]
    for name, want in WIRING.items():
        c = found[name]
        assert _output_parts(c) == want['outputs'], name
        if want['inputs'] is not None:
            assert [f"{i['id']}.{i['property']}" for i in c['inputs']] == want['inputs'], name
        if want['state'] is not None:
            assert [f"{i['id']}.{i['property']}" for i in c['state']] == want['state'], name
    nxt = found['next_step']
    assert len(nxt['inputs']) == 1 and nxt['inputs'][0]['property'] == 'n_clicks'
    pattern = json.loads(nxt['inputs'][0]['id'])
    assert pattern == {'type': 'dm-next', 'action': ['ALL'], 'from': ['ALL'], 'ref': ['ALL'], 'snapshot': ['ALL']}
    assert set(pattern) == set(_next_ids(wb.next_buttons('save', ref='S', snapshot='S'))[0])
    for name in ('next_step', 'evaluate', 'fit_candidate', 'compare_candidate'):
        assert '@' in found[name]['output'] and found[name]['prevent_initial_call'] is True, name
    assert 'running' not in nxt
    for name in ('columns', 'candidate_catalog', 'catalog'):
        assert found[name]['prevent_initial_call'] is False, name
    assert [f"{i['id']}.{i['property']}" for i in found['save']['state'][-3:]] == [  # API 的保存不變
        'dm-range-confirm.value', 'dm-prefill.data', 'dm-prefill-confirm.value']
    states = [f"{i['id']}.{i['property']}" for i in found['save_snapshot']['state']]
    assert states[states.index('dm-units.data') + 1:] == [
        'dm-range-confirm.value', 'dm-prefill.data', 'dm-prefill-confirm.value', 'dm-lab.data', 'dm-value-kind.value',
        'dm-time-stamp-at.value', 'dm-value-kind-confirm.value', 'dm-lab-confirm.value']
    assert _output_parts(found['save_snapshot']) == [
        'dm-save-message.children', 'dm-snapshot.value', 'dm-refresh.data', 'dm-snapshot.options', 'dm-range-confirm-box.style',
        'dm-range-confirm.value', 'dm-lab-confirm-box.style', 'dm-lab-confirm.value']
    for name, want in D1_WIRING.items():
        c = found[name]
        assert _output_parts(c) == want['outputs'], name
        if want['inputs'] is not None:  # reset_value_kind_confirmation 的 Input 由 test_data_workspace_lab_ui 的 T-W1-14 鎖
            assert [f"{i['id']}.{i['property']}" for i in c['inputs']] == want['inputs'], name
        assert [f"{i['id']}.{i['property']}" for i in c['state']] == want['state'], name
        assert c['prevent_initial_call'] is want['prevent'], name
    # D2（W1b）：資料夾匯入的 5 個 callback，依名稱找（各恰好一個）
    for name in (*D2_WIRING, 'save_folder_snapshot'):
        hits = [c for c in ui.app._callback_list
                if ((ui.app.callback_map.get(c['output']) or {}).get('callback') or SimpleNamespace(__name__=''))
                .__name__ == name]
        assert len(hits) == 1, name
        found[name] = hits[0]
    for name, want in D2_WIRING.items():
        c = found[name]
        assert _output_parts(c) == want['outputs'], name
        assert [f"{i['id']}.{i['property']}" for i in c['inputs']] == want['inputs'], name
        assert [f"{i['id']}.{i['property']}" for i in c['state']] == want['state'], name
        assert c['prevent_initial_call'] is True, name
    folder_save = found['save_folder_snapshot']
    assert _output_parts(folder_save) == _output_parts(found['save_snapshot'])
    assert [f"{i['id']}.{i['property']}" for i in folder_save['inputs']] == ['dm-folder-save.n_clicks']
    assert folder_save['prevent_initial_call'] is True and '@' in folder_save['output']
    folder_states = [f"{i['id']}.{i['property']}" for i in folder_save['state']]
    assert folder_states[:6] == ['dm-parsed.data', 'dm-folder-path.value', 'dm-folder-pattern.value', 'dm-folder-header.value',
                                 'dm-folder-encoding.value', 'dm-folder-delimiter.value']
    assert len(folder_states) == 30 and folder_states[6:28] == states[6:]  # 兩者都從 dm-title.value 起
    assert states[6] == 'dm-title.value'
    assert [json.loads(i['id']) for i in folder_save['state'][28:]] == [{'type': 'dm-overlap', 'key': ['ALL']}] * 2
    assert [i['property'] for i in folder_save['state'][28:]] == ['value', 'id']
    assert '@' in found['scan_folder']['output'] and '@' in found['compare_overlaps']['output']
