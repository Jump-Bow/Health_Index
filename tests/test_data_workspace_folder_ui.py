"""D2（施工圖 W1b 第 2.3 版）：從本機資料夾匯入的畫面與下鑽。

WHY 總述（Rule 9）：後端併得起來，畫面看不懂或存的時候沒送到後端，現場就等於沒有：選項與按鈕找不到、下拉是空的卻沒說要先按哪一顆
（使用者 2026-11-06 回報「根本無法設定」）、檔案清單看不出少一個檔或重一段、合併的版本還出現走不通的下一步；連續監控的下鑽在合併版本
上會默默取到別的檔的列。callback 照 tests/test_ui_next_step_g4.py 的 _calls_of 取本體直接呼叫；接線由擴充的 T-W4e 鎖。
"""
from datetime import datetime
import os
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import Dash, dcc, html, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import data_workspace as view
from frontend import replay_workspace as rw
import health_index.deploy.data_workspace as dw
from health_index.deploy import monitor, workspace_datasets as wsd
from health_index.deploy.replay_workspace import ReplayWorkspace
from p011_fixtures import FEATURES, UNITS, fx3_clean, fx3_frame, spec

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# conftest 已把模型與資料夾指到暫存目錄；本檔 import demo_app，再確認一次不是專案的 data/（比照 test_ui_next_step_g4:36-39）
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, 'data'))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, 'data'))

HIDDEN = {'display': 'none'}
ZONE = 'Asia/Taipei'


# ---------------- helpers ----------------
def _calls_of(app):
    return {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values() if 'callback' in v}


def _dw_app(ws):
    app = Dash(__name__)
    view.register(app, data_dir=ws, registry_path=ws.parent / 'registry.json', models_dir=ws.parent)
    return app


def _dw_calls(ws):
    return _calls_of(_dw_app(ws))


def _confirm_after_listing(ws, confirm_id, current):
    """照 Dash 的接線：dm-parsed 一變（重新列出、重新讀取、重新試抓），接在它上面、輸出這個勾選框的 callback 都會跑；回勾選框的新值。沒有這種 callback 時
    勾選原封不動留著（直接呼叫函式的測試看不到這一點）。"""
    value = current
    for key, v in _dw_app(ws).callback_map.items():
        outputs = [part.split('@')[0] for part in key.strip('.').split('...')]
        if f'{confirm_id}.value' in outputs and any(i['id'] == 'dm-parsed' for i in v['inputs']):
            out = v['callback'].__wrapped__(*[None] * len(v['inputs']))
            value = out[outputs.index(f'{confirm_id}.value')] if len(outputs) > 1 else out
    return value


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, 'children', None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, Component):
        yield from _strings(getattr(node, 'children', None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _strings(child)


def _text(node):
    return ' '.join(_strings(node))


def _frame(n=300, **lab_cells):
    values = np.vstack([fx3_clean(), fx3_clean()])[:n]
    f = fx3_frame(values)
    for col, cells in lab_cells.items():
        texts = [''] * n
        for i, text in cells.items():
            texts[i] = text
        f[col] = texts
    return f


def _put(folder, name, frame):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(frame.to_csv(index=False).encode('utf-8-sig'))
    return path


def _box(tmp_path, monkeypatch, tag='w'):
    base = tmp_path / tag
    root = base / 'import'
    root.mkdir(parents=True)
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(root))
    ws = base / 'hi_data' / 'workspace'
    return dw.DataWorkspace(ws), ws, root


def _scan(ws, folder, pattern='*.csv'):
    return view.folder_scan(str(folder), pattern, 1, 'utf-8-sig', ',', workspace=ws)[0]


def _expect(folder, pattern='*.csv'):
    return [dict(name=p.name, size=p.stat().st_size, sha256=dw._digest(p.read_bytes())) for p in sorted(folder.glob(pattern))]


def _row(table, name):
    """檔案清單裡第一格是這個檔名的那一列 → 文字。"""
    for tr in _walk(table):
        if isinstance(tr, html.Tr) and tr.children and _text(tr.children[0]) == name:
            return ' | '.join(_text(cell) for cell in tr.children)
    raise AssertionError(f'清單裡沒有 {name}：{_text(table)}')


def _first_cells(table):
    return [_text(tr.children[0]) for tr in _walk(table) if isinstance(tr, html.Tr) and isinstance(tr.children[0], html.Td)]


UNIT_ROWS = [dict(source=c, unit=UNITS[c], codes='', low='', high='', description='') for c in FEATURES]
LAB_ROWS = [dict(source='Y1', item='Y1', unit='%', spec_low='', spec_high='', codes='-9999', filled='', raw_min='', raw_max='',
                 description='')]


def _form(y_col=None, lab_rows=None, *, machine_col='機台', confirm=('confirmed',), units=None, range_confirm=None):
    """save_snapshot 與 save_folder_snapshot 共用的那一段（dm-title.value 起）。"""
    return ['FX3', '時間', ZONE, 60, machine_col, None, '產品', None, None, 'steady', None, y_col, list(FEATURES), list(units or UNIT_ROWS),
            range_confirm, None, None, lab_rows, 'time_weighted_average', 'start', list(confirm)]


def _folder_save(calls, parsed, folder, pattern='*.csv', *, y_col=None, lab_rows=None, lab_confirm=None, machine_col='機台',
                 values=None, ids=None, header=1, units=None, range_confirm=None):
    return calls['save_folder_snapshot'](1, parsed, str(folder), pattern, header, 'utf-8-sig', ',',
                                         *_form(y_col, lab_rows, machine_col=machine_col, units=units, range_confirm=range_confirm),
                                         lab_confirm, values, ids)


# ---------------- T-W1b-12 ----------------
def test_import_screen_offers_folder_import_in_plain_words(tmp_path, monkeypatch):
    """T-W1b-12 WHY：現場照畫面操作：選項或說明看不懂就不會用；「上傳」「從 API」時不能出現資料夾那一段，反之亦然；沒設時要寫現在讀哪裡、
    沒建時怎麼建（不用重開）；下拉要先讀到資料才有選項，沒說的話使用者會以為壞了（使用者 2026-11-06 回報「根本無法設定」）；預設規則要
    挑得到寬表、挑不到 tag_list.csv。既有 T-W1-12、T-W1-17 只管上傳與 API 的版面；計算中提示由 T-K1、T-K4 管，這裡不重複。"""
    page = view.layout()
    nodes = list(_walk(page))
    by_id = {n.id: n for n in nodes if isinstance(getattr(n, 'id', None), str)}
    kind = by_id['dm-source-kind']
    assert [o['value'] for o in kind.options] == ['file', 'folder', 'api']
    assert kind.options[1]['label'] == '從本機資料夾匯入（CSV，多個檔併成一份）'
    assert by_id['dm-folder-box'].style == HIDDEN
    for name in ('dm-folder-path', 'dm-folder-pattern', 'dm-folder-header', 'dm-folder-encoding', 'dm-folder-delimiter',
                 'dm-folder-scan', 'dm-folder-files', 'dm-folder-save', 'dm-folder-compare', 'dm-folder-choices'):
        assert name in by_id, name
    assert by_id['dm-folder-pattern'].value == 'wide_*.csv'
    for piece in ('比對重疊的內容', '自動只留一份', '沒有預設'):
        assert piece in view.OVERLAP_HELP, piece
    assert view.OVERLAP_HELP.startswith('列出檔案之後')
    for piece in ('不經瀏覽器上傳', '10 MB', '欄名要相同', '順序', '重疊', 'wide_*.csv', '只能用來建品質模型', '下拉才有選項'):
        assert piece in view.FOLDER_HELP, piece
    assert by_id['dm-folder-root'].children is None  # 字由 callback 填（layout() 只在 import 時跑一次，也拿不到 data_dir）
    # 「確認資料的意義」下面那句（使用者回報）
    children = list(by_id['dm-import-fields'].children)
    at = next(i for i, c in enumerate(children) if isinstance(c, html.H3) and c.children == '確認資料的意義')
    below = _text(children[at + 1])
    for piece in ('讀取欄位與預覽', '列出檔案並讀取欄位', '試抓並讀取欄位', '不是壞掉'):
        assert piece in below, piece

    # folder_root_text 的六種情況
    ws = tmp_path / 'hi_data' / 'workspace'
    monkeypatch.delenv('HEALTH_INDEX_IMPORT_ROOT', raising=False)
    pi = tmp_path / 'pi'
    text, warn = view.folder_root_text(ws)  # 沒設、不存在
    assert warn is True and str(pi) in text and 'mkdir "' in text and '不用重開' in text and '視窗' not in text
    assert not pi.exists()
    pi.mkdir()
    text, warn = view.folder_root_text(ws)  # 沒設、存在
    assert warn is False and str(pi) in text and '往上兩層' in text and '請先建' not in text
    given = tmp_path / 'given'
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(given))
    text, warn = view.folder_root_text(ws)  # 有設、不存在
    assert warn is True and '請先建' in text and '視窗' in text
    given.mkdir()
    text, warn = view.folder_root_text(ws)  # 有設、存在
    assert warn is False and str(given) in text and 'HEALTH_INDEX_IMPORT_ROOT' in text and '往上兩層' not in text
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', 'relative\\pi')
    text, warn = view.folder_root_text(ws)  # 不是完整路徑（不丟例外）
    assert warn is True and '完整路徑' in text and '請先建' not in text
    monkeypatch.setenv('HEALTH_INDEX_IMPORT_ROOT', str(ws / 'in'))
    text, warn = view.folder_root_text(ws)  # 落在工作區裡面（不丟例外）
    assert warn is True and '資料工作區' in text
    monkeypatch.delenv('HEALTH_INDEX_IMPORT_ROOT')
    anchor = tmp_path.anchor
    assert view.folder_root_text(os.path.join(anchor, 'x', 'workspace'))[0]  # 靠近磁碟根目錄：不丟例外（只算路徑）

    # choose_kind：既有 5 個的位置不動，新的 2 個接在最後
    calls = _dw_calls(ws)
    assert calls['choose_kind']('folder') == (HIDDEN, HIDDEN, HIDDEN, HIDDEN, {}, {}, {})
    assert calls['choose_kind']('file')[:5] == ({}, HIDDEN, {}, HIDDEN, {}) and calls['choose_kind']('file')[5:] == (HIDDEN, HIDDEN)
    assert calls['choose_kind']('api')[:5] == (HIDDEN, {}, HIDDEN, {}, HIDDEN) and calls['choose_kind']('api')[5:] == (HIDDEN, HIDDEN)

    # folder_root 本體（接線由 T-W4e 鎖）
    other = tmp_path / 'second' / 'hi_data' / 'workspace'
    root_calls = _dw_calls(other)
    assert root_calls['folder_root']('file', 0) == (no_update, no_update)
    text, style = root_calls['folder_root']('folder', 0)
    assert str(tmp_path / 'second' / 'pi') in text and style == {'color': view.ORANGE, 'fontWeight': 600}
    (tmp_path / 'second' / 'pi').mkdir()
    text, style = root_calls['folder_root']('folder', 1)
    assert str(tmp_path / 'second' / 'pi') in text and style == {}


# ---------------- T-W1b-13 ----------------
def test_folder_scan_and_file_list_show_rows_times_headers_and_problems(tmp_path, monkeypatch):
    """T-W1b-13 WHY：合併前要讓人看得到每個檔有幾列、哪段時間、接不接得上、哪個檔表頭不同或讀不出來——2 年 6 個檔裡少一個或重一段，光看合併後
    的總列數看不出來；參考表頭用多數，tag_list.csv 才不會把寬表都標成「不同」；取樣間隔還是預設 60 秒時，每個接縫都會被寫成「中間空 9 分鐘」；
    大小要和轉檔工具視窗寫的同一個數；清單依檔名排、開頭相同時短的會排在前，第二版就是在這裡給出 --end "短檔自己的開頭"；清單只看每個檔的
    頭尾、不比內容，所以不能寫「不能合併」或「內容相同」；只和上一列比，長檔蓋到的下一期會被寫成假的空檔；選項只寫檔名時，現場分不出哪一個
    是最後轉的。既有 preview_extras 的測試只管單一檔；「沒設」「還沒建」由 T-W1b-7、-12 管，這裡不重複。"""
    f = _frame(400)
    f.loc[150, 'FEED'], f.loc[350, 'FEED'] = -5.0, 99.0  # 全部檔的最小在 wide_b.csv、最大在 wide_order.csv（各是那個檔的第 52 列）
    _, ws, root = _box(tmp_path, monkeypatch, 'list')
    folder = root / 'x'
    _put(folder, 'wide_c.csv', f.iloc[:100])  # 寬表都叫 wide_…：tag_list.csv 依檔名排在它們前面，參考表頭取第一個檔就會全部標成「不同」
    _put(folder, 'wide_b.csv', f.iloc[100:200])
    _put(folder, 'wide_a.csv', f.iloc[200:300])
    _put(folder, 'wide_order.csv', f.iloc[300:400][['時間', 'TEMP', 'FEED', 'PRES', '產品', '機台']])
    _put(folder, 'tag_list.csv', pd.DataFrame({'欄名': ['FEED'], '點位': ['x'], '說明': ['y']}))
    (folder / 'cp950.csv').write_bytes(f.iloc[:5].to_csv(index=False).encode('cp950'))
    parsed = _scan(ws, folder)
    files = {x['name']: x for x in parsed['folder']['files']}
    assert len(files) == 6 and files['wide_order.csv']['header']['state'] == 'order' and files['tag_list.csv']['header']['state'] == 'different'
    assert '編碼' in files['cp950.csv']['problem']
    assert parsed['raw_rows'] == 400 and parsed['upload_id'] is None and parsed['columns'] == list(f.columns)
    assert parsed['raw_range']['FEED'] == [-5.0, 52, 99.0, 52, 'wide_b.csv', 'wide_order.csv']
    assert parsed['raw_filled']['FEED'] == 400
    units = view.units_table(['FEED'], [], parsed)
    assert units[0]['raw_min'] == '-5（wide_b.csv 第 52 列）' and units[0]['raw_max'] == '99（wide_order.csv 第 52 列）'
    table = view.folder_files_view(parsed, '時間', ZONE, 60)
    order = _first_cells(table)
    assert order.index('wide_c.csv') < order.index('wide_b.csv') < order.index('wide_a.csv') < order.index('wide_order.csv')
    row = _row(table, 'wide_c.csv')
    assert '100' in row and '2026-09-01 08:00' in row and f"{files['wide_c.csv']['size'] / 2**20:.2f}" in row
    assert '接得上' in _row(table, 'wide_b.csv') and '相同' in _row(table, 'wide_b.csv') and '可以' in _row(table, 'wide_b.csv')
    assert '欄的順序和其他檔不同，已照欄名對齊' in _row(table, 'wide_order.csv')
    assert '看起來不是同一種表' in _row(table, 'tag_list.csv')
    assert '讀不出來' in _row(table, 'cp950.csv')
    # 時間欄沒選：先請人選
    assert '選好「時間欄位」' in _text(view.folder_files_view(parsed, None, ZONE, 60))
    # 填 600（檔是每分鐘一筆）：先請人改，不判斷接不接得上
    text = _text(view.folder_files_view(parsed, '時間', ZONE, 600))
    assert '檔內每 60 秒一筆，和填的「預期取樣間隔」600 秒不同' in text and '（先改預期取樣間隔）' in text
    assert '接得上' not in text and '中間空' not in text
    assert text.split('依時間：')[1].endswith('）。')  # 後面沒有接句子時用句號收尾，不留一個懸空的「；」（預設間隔 60，每個人第一次列出寬表都會碰到）
    # 上限：列出檔案就擋
    with monkeypatch.context() as m:
        m.setattr(dw, 'FOLDER_MAX_ROWS', 250)
        with pytest.raises(dw.FolderImportProblem) as caught:
            _scan(ws, folder)
        assert caught.value.kind == 'too_big'

    def view_of(tag, *parts):
        _, ws2, root2 = _box(tmp_path, monkeypatch, tag)
        for name, part in parts:
            _put(root2 / 'x', name, part)
        return view.folder_files_view(_scan(ws2, root2 / 'x'), '時間', ZONE, 60)

    table = view_of('gap', ('a.csv', f.iloc[:100]), ('b.csv', f.iloc[150:250]))
    assert '中間空' in _row(table, 'b.csv')
    table = view_of('tail', ('a.csv', f.iloc[:120]), ('b.csv', f.iloc[100:220]))
    text = _text(table)
    assert '頭尾重疊' in _row(table, 'b.csv') and '請按下面的「比對重疊的內容」' in text and '）；有 1 處重疊' in text
    assert '不能合併' not in text and '內容相同' not in text
    # 開頭相同：檔名以結束時間結尾，短的排前面 → 清單依時間把長的排前；重疊的長度＝短檔自己的長度；不給 --end
    table = view_of('head', ('wide_0901_short.csv', f.iloc[:60]), ('wide_0901_zlong.csv', f.iloc[:120]))
    order = _first_cells(table)
    assert order == ['wide_0901_zlong.csv', 'wide_0901_short.csv']
    assert '開頭相同' in _row(table, 'wide_0901_short.csv') and '1 小時' in _row(table, 'wide_0901_short.csv')
    assert '--end' not in _text(table)
    table = view_of('in', ('a.csv', f.iloc[:300]), ('b.csv', f.iloc[100:150]))
    assert '整個落在前一個檔裡' in _row(table, 'b.csv')
    table = view_of('next', ('a.csv', f.iloc[:120]), ('b.csv', f.iloc[:60]), ('c.csv', f.iloc[120:300]))
    assert '接得上' in _row(table, 'c.csv') and '中間空' not in _row(table, 'c.csv')

    # 選項標籤：每個選項標自己的檔案時間，沒有預設
    w, ws3, root3 = _box(tmp_path, monkeypatch, 'label')
    a = _put(root3 / 'x', 'a.csv', f.iloc[:120])
    b = _put(root3 / 'x', 'b.csv', f.iloc[100:220].assign(FEED=f.iloc[100:220]['FEED'] + 1))
    os.utime(a, (1_700_000_000, 1_700_000_000))
    os.utime(b, (1_710_000_000, 1_710_000_000))
    items = w.folder_overlaps(str(root3 / 'x'), '*.csv', spec(), expect=_expect(root3 / 'x'))
    choice = view.overlap_choice_view(items)
    [radio] = [n for n in _walk(choice) if isinstance(n, dcc.RadioItems)]
    assert radio.value is None and radio.id['type'] == 'dm-overlap'
    labels = [o['label'] for o in radio.options]
    assert datetime.fromtimestamp(1_700_000_000).strftime('%Y-%m-%d %H:%M') in labels[0] and 'a.csv' in labels[0]
    assert datetime.fromtimestamp(1_710_000_000).strftime('%Y-%m-%d %H:%M') in labels[1] and 'b.csv' in labels[1]


# ---------------- T-W1b-14 ----------------
def test_folder_save_uses_the_same_settings_and_confirmations_as_upload(tmp_path, monkeypatch):
    """T-W1b-14 WHY：資料夾匯入和上傳存的設定要一模一樣（同一份檔要得到同一個資料版本）；預覽之後改了資料夾或規則，保存的就不是核對過的那幾個
    檔；化驗值的確認不能因為走資料夾就跳過；合併的版本不能出現「用原模型檢查」「再選既有模型檢查」這種走不通的下一步；同一件事不寫兩行；重疊
    的選擇從畫面一路傳到存檔要對得上：比對與保存若用不同的算法算時間（例如一邊沒套時區），使用者每次選完都會被擋下；key 含機台，沒填機台就比，
    兩台機台的列會被當同一台，算出假的重疊，之後保存一定被擋。既有 T-W1-14 只管上傳的保存；接線由擴充的 T-W4e 管。"""
    f = _frame(300, Y1={10: '91', 150: '92', 250: '93'})
    w, ws, root = _box(tmp_path, monkeypatch, 'save')
    calls = _dw_calls(ws)
    folder = root / 'x'
    _put(folder, 'c.csv', f.iloc[:100])
    _put(folder, 'a.csv', f.iloc[100:200])
    _put(folder, 'b.csv', f.iloc[200:])
    parsed = _scan(ws, folder)

    # 還沒列出、改過了
    out = _folder_save(calls, None, folder, y_col=['Y1'], lab_rows=LAB_ROWS)
    assert len(out) == 8 and '還沒列出檔案' in _text(out[0]) and w.snapshots() == []
    out = _folder_save(calls, parsed, folder, 'wide_*.csv', y_col=['Y1'], lab_rows=LAB_ROWS)
    assert '改過了，請重新按「列出檔案並讀取欄位」' in _text(out[0]) and w.snapshots() == []
    out = _folder_save(calls, parsed, root / 'other', y_col=['Y1'], lab_rows=LAB_ROWS)  # 改了資料夾沒重列（現在綠，守的是之後改壞）
    assert '改過了，請重新按「列出檔案並讀取欄位」' in _text(out[0]) and w.snapshots() == []
    # 列完資料夾、切回上傳、沒上傳就按保存：要叫人重新讀取，不是「找不到保存資料」（V2 建議修 6）
    out = calls['save_snapshot'](1, parsed, None, None, 1, 'utf-8-sig', ',', *_form(['Y1'], LAB_ROWS), None)
    assert '檔案或解析設定已變更' in _text(out[0]) and '找不到保存資料' not in _text(out[0])
    # 單位沒填（60 個參數都要填，這條路最容易碰到的失敗）：檔沒有問題，不能說成「讀不出來」、同一句不能每個檔印一次；叫人重新列出是錯的指示，
    # 照做會清掉「取值方式」確認與重疊選擇（V1 必修 1）
    out = _folder_save(calls, parsed, folder, y_col=['Y1'], lab_rows=LAB_ROWS, units=[dict(r, unit='') for r in UNIT_ROWS])
    text = _text(out[0])
    assert text.count('每個製程參數都要註明單位') == 1 and '這是上面的設定要改，改好再按一次保存，不用重新列出檔案' in text
    assert '讀不出來' not in text and '重新按' not in text and w.snapshots() == []

    # 成功：和整份上傳的 mapping 相同（共用 form_spec）；訊息寫合併，沒有走不通的下一步
    out = _folder_save(calls, parsed, folder, y_col=['Y1'], lab_rows=LAB_ROWS)
    rec = w._get('snapshots', out[1])
    text = _text(out[0])
    assert '由 3 個檔合併（依時間）' in text and 'c.csv、a.csv、b.csv' in text and dw.quality_only(rec) in text
    assert '時間間隔不連續' not in text and '再選既有模型檢查' not in text
    assert not [n for n in _walk(out[0]) if isinstance(getattr(n, 'id', None), dict) and n.id.get('type') == 'dm-next']
    assert out[3] and (out[4], out[5], out[6], out[7]) == (HIDDEN, [], HIDDEN, [])
    u = w.upload('whole.csv', f.to_csv(index=False).encode())
    upload_parsed = calls['parse_file'](1, u['id'], None, 1, 'utf-8-sig', ',')[0]
    upload_out = calls['save_snapshot'](1, upload_parsed, u['id'], None, 1, 'utf-8-sig', ',', *_form(['Y1'], LAB_ROWS), None)
    assert w._get('snapshots', upload_out[1])['mapping'] == rec['mapping']
    # 另一個資料夾表頭完全相同：照樣帶入（現在綠，守的是之後改壞：只認上傳的話，每一期都要重填 60 個單位）
    values, prefill = view.column_choices(parsed, (None,) * 7, w.snapshots(), None)
    assert prefill['snapshot_id'] in {rec['id'], upload_out[1]} and values[6] == list(FEATURES)

    # 只有一個小檔：和上傳一樣有下一步
    w2, ws2, root2 = _box(tmp_path, monkeypatch, 'single')
    calls2 = _dw_calls(ws2)
    _put(root2 / 'x', 'one.csv', f.iloc[:100])
    parsed2 = _scan(ws2, root2 / 'x')
    # 只有一個檔時，一樣的句子不算證據：可能是表單沒填完，也可能是檔本身第幾列有問題。不說讀不出來，也不斷定是設定；兩條路都寫
    out = _folder_save(calls2, parsed2, root2 / 'x', y_col=['Y1'], lab_rows=LAB_ROWS, units=[dict(r, unit='') for r in UNIT_ROWS])
    text = _text(out[0])
    assert 'one.csv' in text and text.count('每個製程參數都要註明單位') == 1 and '讀不出來' not in text and w2.snapshots() == []
    assert '改的是上面的設定就直接再按一次保存；改的是檔案本身，要重新按「列出檔案並讀取欄位」' in text
    out = _folder_save(calls2, parsed2, root2 / 'x', y_col=['Y1'], lab_rows=LAB_ROWS)
    text = _text(out[0])
    assert '再選既有模型檢查' in text and '個檔合併' not in text
    buttons = [n for n in _walk(out[0]) if isinstance(getattr(n, 'id', None), dict) and n.id.get('type') == 'dm-next']
    assert any('下一步：用原模型檢查這份資料' in _text(b) for b in buttons)

    # 第 2 個檔 Y1 像 PI 平均：要勾確認（第 7 個輸出顯示勾選框），勾了才存
    w3, ws3, root3 = _box(tmp_path, monkeypatch, 'dense')
    calls3 = _dw_calls(ws3)
    dense = _frame(200, Y1={**{i: f'{90 + i / 7:.3f}' for i in range(100, 160)}, 10: '91'})
    _put(root3 / 'x', 'p.csv', dense.iloc[:100])
    _put(root3 / 'x', 'q.csv', dense.iloc[100:])
    parsed3 = _scan(ws3, root3 / 'x')
    out = _folder_save(calls3, parsed3, root3 / 'x', y_col=['Y1'], lab_rows=LAB_ROWS)
    assert '尚未保存：化驗值欄看起來不是一筆一筆的化驗' in _text(out[0]) and out[6] == {} and w3.snapshots() == []
    out = _folder_save(calls3, parsed3, root3 / 'x', y_col=['Y1'], lab_rows=LAB_ROWS, lab_confirm=['confirmed'])
    assert w3.snapshots() and (out[6], out[7]) == (HIDDEN, [])

    # 第 3 個檔的 TEMP 逐步越過量測上限：要勾確認（第 5 個輸出顯示勾選框），勾了才存（現在綠，守的是之後改壞：框不出現或勾了沒傳給後端，使用者就卡住）
    ramped = fx3_clean()
    ramped[200:, 1] = 59 + 0.05 * np.arange(100)
    ramped[240:, 1] = 59 + 0.05 * (np.arange(60) % 10)
    ramped = fx3_frame(ramped)
    limits = [dict(r, high='60') if r['source'] == 'TEMP' else r for r in UNIT_ROWS]
    w8, ws8, root8 = _box(tmp_path, monkeypatch, 'limits')
    calls8 = _dw_calls(ws8)
    for name, part in (('a.csv', ramped.iloc[:100]), ('b.csv', ramped.iloc[100:200]), ('c.csv', ramped.iloc[200:])):
        _put(root8 / 'x', name, part)
    parsed8 = _scan(ws8, root8 / 'x')
    out = _folder_save(calls8, parsed8, root8 / 'x', units=limits)
    assert '尚未保存：量測極限可能填成了規格界限' in _text(out[0]) and out[4] == {} and w8.snapshots() == []
    out = _folder_save(calls8, parsed8, root8 / 'x', units=limits, range_confirm=['confirmed'])
    assert w8._get('snapshots', out[1])['range_confirmation'] == {'confirmed': True, 'columns': ['TEMP']}

    # 換資料夾重新列出：資料夾 A 被提醒、勾了確認但沒存；B 從沒被提醒，不能帶著 A 的勾選存下確認紀錄（V1 建議修 3；和 T-V10 同一類：沒看到新提醒就沿用舊確認）
    w9, ws9, root9 = _box(tmp_path, monkeypatch, 'relist')
    calls9 = _dw_calls(ws9)
    _put(root9 / 'A', 'p.csv', dense.iloc[:100])
    _put(root9 / 'A', 'q.csv', dense.iloc[100:])
    _put(root9 / 'B', 'p.csv', dense.iloc[:100].assign(FEED=dense.iloc[:100]['FEED'] + 1))
    _put(root9 / 'B', 'q.csv', dense.iloc[100:].assign(FEED=dense.iloc[100:]['FEED'] + 1))
    listed = calls9['scan_folder'](1, str(root9 / 'A'), '*.csv', 1, 'utf-8-sig', ',')[0]
    assert '化驗值欄看起來不是' in _text(_folder_save(calls9, listed, root9 / 'A', y_col=['Y1'], lab_rows=LAB_ROWS)[0])
    listed = calls9['scan_folder'](1, str(root9 / 'B'), '*.csv', 1, 'utf-8-sig', ',')[0]
    kept = _confirm_after_listing(ws9, 'dm-lab-confirm', ['confirmed'])
    out = _folder_save(calls9, listed, root9 / 'B', y_col=['Y1'], lab_rows=LAB_ROWS, lab_confirm=kept)
    assert kept == [] and '化驗值欄看起來不是' in _text(out[0]) and w9.snapshots() == []
    _put(root9 / 'C', 'a.csv', ramped.iloc[:100])
    _put(root9 / 'C', 'b.csv', ramped.iloc[100:200])
    _put(root9 / 'C', 'c.csv', ramped.iloc[200:])
    listed = calls9['scan_folder'](1, str(root9 / 'C'), '*.csv', 1, 'utf-8-sig', ',')[0]
    kept = _confirm_after_listing(ws9, 'dm-range-confirm', ['confirmed'])
    out = _folder_save(calls9, listed, root9 / 'C', units=limits, range_confirm=kept)
    assert kept == [] and '量測極限可能填成了規格界限' in _text(out[0]) and w9.snapshots() == []

    # 表頭所在列清空：列出照第 1 列讀，保存要用同一個值；不然永遠卡在「改過了」（V1 建議修 2）
    w10, ws10, root10 = _box(tmp_path, monkeypatch, 'blank_header')
    calls10 = _dw_calls(ws10)
    _put(root10 / 'x', 'a.csv', f.iloc[:100])
    _put(root10 / 'x', 'b.csv', f.iloc[100:])
    listed = calls10['scan_folder'](1, str(root10 / 'x'), '*.csv', None, 'utf-8-sig', ',')[0]
    out = _folder_save(calls10, listed, root10 / 'x', y_col=['Y1'], lab_rows=LAB_ROWS, header=None)
    assert '改過了' not in _text(out[0]) and w10._get('snapshots', out[1])['parse']['header_row'] == 1

    # 重疊、內容不同：比對 → 選擇（沒有預設）→ 沒選保存擋下 → 選了照 Dash 傳 State 的樣子傳 → 存好；比對與保存的 key 相同
    w4, ws4, root4 = _box(tmp_path, monkeypatch, 'choose')
    calls4 = _dw_calls(ws4)
    plain = _frame()
    a = _put(root4 / 'x', 'a.csv', plain.iloc[:120])
    b = _put(root4 / 'x', 'b.csv', plain.iloc[100:].assign(FEED=plain.iloc[100:]['FEED'] + 1))
    parsed4 = _scan(ws4, root4 / 'x')
    shown = calls4['compare_overlaps'](1, parsed4, '時間', ZONE, '機台', None)
    [radio] = [n for n in _walk(shown) if isinstance(n, dcc.RadioItems)]
    assert radio.value is None and radio.id['type'] == 'dm-overlap'
    up_a, up_b = (dw._digest((dw._digest(p.read_bytes()) + '.csv').encode()) for p in (a, b))
    assert {o['value'] for o in radio.options} == {up_a, up_b} and '不同的欄：FEED（20 列）' in _text(shown)
    # 真路徑上的建議句與「兩份都不對時」（現在綠，守的是之後改壞：只直接餵純函式時，compare_overlaps 少傳欄數、間隔或這兩句都不會紅）：只有 1 欄不同，
    # 不能寫成很多欄；比對沒有填的間隔（表單的取樣間隔不傳來），--start 要用檔內的間隔
    text = _text(shown)
    assert '兩期匯出時頭尾多拉了一段' in text and '很多欄的數值都不一樣' not in text
    assert '兩份都不對時' in text and '--end "2026-09-01 09:40"' in text and '--start "2026-09-01 10:00"' in text
    assert '0 處' not in text  # 這句只寫有的（「0 處內容相同」讀起來像比對出了問題；V2 建議修 7）
    out = _folder_save(calls4, parsed4, root4 / 'x', values=[None], ids=[radio.id])
    assert '尚未保存' in _text(out[0]) and '還沒選' in _text(out[0]) and w4.snapshots() == []
    out = _folder_save(calls4, parsed4, root4 / 'x', values=[up_b], ids=[radio.id])
    assert '這段用了你選的 b.csv' in _text(out[0]) and w4.snapshots()
    # 不按比對直接保存：內容不同馬上「還沒選」
    w5, ws5, root5 = _box(tmp_path, monkeypatch, 'direct')
    calls5 = _dw_calls(ws5)
    _put(root5 / 'x', 'a.csv', plain.iloc[:120])
    _put(root5 / 'x', 'b.csv', plain.iloc[100:].assign(FEED=plain.iloc[100:]['FEED'] + 1))
    out = _folder_save(calls5, _scan(ws5, root5 / 'x'), root5 / 'x')
    assert '還沒選' in _text(out[0]) and w5.snapshots() == []
    # 內容相同：比對寫「保存時只留一份」、沒有選擇，不按比對也存得下
    w6, ws6, root6 = _box(tmp_path, monkeypatch, 'same')
    calls6 = _dw_calls(ws6)
    _put(root6 / 'x', 'a.csv', plain.iloc[:120])
    _put(root6 / 'x', 'b.csv', plain.iloc[100:])
    parsed6 = _scan(ws6, root6 / 'x')
    shown = calls6['compare_overlaps'](1, parsed6, '時間', ZONE, '機台', None)
    assert '保存時只留一份' in _text(shown) and not [n for n in _walk(shown) if isinstance(n, dcc.RadioItems)]
    assert '0 處' not in _text(shown) and '要在下面每一處選一份' not in _text(shown)  # 沒有東西可選時不叫人選（V2 建議修 7）
    out = _folder_save(calls6, parsed6, root6 / 'x')
    assert '內容相同，只留一份' in _text(out[0]) and w6.snapshots()
    # ② 查看已保存的資料：重疊那句寫檔名，不是上傳 id（現在綠，守的是之後改壞）
    assert '內容相同，只留一份（留 a.csv）' in _text(calls6['selected_snapshot'](out[1])[0])
    # 機台欄與固定機台都沒填：比對擋下、寫機台
    shown = calls6['compare_overlaps'](1, parsed6, '時間', ZONE, None, None)
    assert '無法比對重疊' in _text(shown) and '整份資料的固定機台' in _text(shown)
    assert '還沒列出檔案' in _text(calls6['compare_overlaps'](1, None, '時間', ZONE, '機台', None))
    # a 在交集 0 列：兩份都留，沒有選擇
    w7, ws7, root7 = _box(tmp_path, monkeypatch, 'hole')
    calls7 = _dw_calls(ws7)
    _put(root7 / 'x', 'f1.csv', pd.concat([plain.iloc[:100], plain.iloc[150:]], ignore_index=True))
    _put(root7 / 'x', 'f2.csv', plain.iloc[100:150])
    shown = calls7['compare_overlaps'](1, _scan(ws7, root7 / 'x'), '時間', ZONE, '機台', None)
    assert '兩份都留' in _text(shown) and not [n for n in _walk(shown) if isinstance(n, dcc.RadioItems)]
    assert '0 處' not in _text(shown)
    # 列出失敗：提示修好再按一次，下拉才有選項；每次列出都清掉舊的重疊選擇
    out = calls7['scan_folder'](1, str(root7 / 'missing'), '*.csv', 1, 'utf-8-sig', ',')
    assert out[0] is None and '無法列出檔案' in _text(out[2]) and '修好再按一次，下拉才會有選項' in _text(out[2]) and out[3] == ''
    out = calls7['scan_folder'](1, str(root7 / 'x'), '*.csv', 1, 'utf-8-sig', ',')
    assert out[0]['folder']['pattern'] == '*.csv' and '檔案清單已就緒' in _text(out[2]) and out[3] == ''
    assert calls7['scan_folder'](None, '', '', 1, 'utf-8-sig', ',') == (no_update,) * 4
    # 全部讀不出來：下拉其實是空的，不能寫「已就緒」「照填」，要叫人看清單每一列的原因（V2 建議修 4）；清單要留著，原因寫在那裡
    (root7 / 'big5').mkdir()
    (root7 / 'big5' / 'p.csv').write_bytes(plain.iloc[:10].to_csv(index=False).encode('cp950'))
    (root7 / 'big5' / 'q.csv').write_bytes(plain.iloc[10:20].to_csv(index=False).encode('cp950'))
    out = calls7['scan_folder'](1, str(root7 / 'big5'), '*.csv', 1, 'utf-8-sig', ',')
    text = _text(out[2])
    assert out[2].className == 'pg-notice warning' and '這個資料夾的檔都讀不出來' in text and '檔案清單每一列的原因' in text and '改好再按' in text
    assert '已就緒' not in text and '照填' not in text and len(out[0]['folder']['files']) == 2 and out[3] == ''


# ---------------- T-W1b-15 ----------------
def test_saved_folder_versions_are_labelled_and_entries_follow_quality_only(tmp_path, monkeypatch):
    """T-W1b-15 WHY：新舊版本同名並存，下拉裡要分得出哪一份是合併的；不能按的按鈕要停用並說明（P1-M4 收尾：按了沒反應，使用者以為壞了）；按鈕
    在瀏覽器停用之前那一下按得到，伺服器要自己擋；精靈不能預設選一個不能用的資料。既有 T-W1-16 只管化驗值與取值方式的標示；既有
    test_wizard_source_lists_snapshots… 只有單檔。"""
    f = _frame(300, Y1={10: '91', 150: '92', 250: '93'})
    w, ws, root = _box(tmp_path, monkeypatch)
    calls = _dw_calls(ws)
    mapping = spec(lab={'Y1': dict(item='', unit='%')})
    single = w.create_snapshot(w.upload('one.csv', f.iloc[:100].to_csv(index=False).encode())['id'], mapping, title='單檔')
    _put(root / 'x', 'a.csv', f.iloc[:100])
    _put(root / 'x', 'b.csv', f.iloc[100:200])
    _put(root / 'x', 'c.csv', f.iloc[200:])
    merged = w.create_folder_snapshot(str(root / 'x'), '*.csv', mapping, expect=_expect(root / 'x'), title='合併')
    label = next(o['label'] for o in view.snapshot_choices([merged]))
    assert ' · 3 個檔合併 · 化驗值' in label and label.endswith('取值方式未記錄')
    assert '個檔合併' not in view.snapshot_choices([single])[0]['label']
    info = _text(calls['selected_snapshot'](merged['id'])[0])
    assert 'a.csv、b.csv、c.csv' in info and dw.quality_only(merged) in info and info.count('時間間隔不連續') == 1
    disabled, hint = calls['build_first_state'](merged['id'])
    assert disabled is True and '由 3 個檔合併' in hint and '建品質模型（用化驗值）' in hint
    assert calls['build_quality_state'](merged['id']) == (False, '')
    assert calls['build_first_state'](single['id']) == (False, '')
    assert calls['build_first_state']('no-such') == (True, '找不到這份資料版本，請重新選擇。')

    # 連續監控精靈：合併版是第一個選項（新的在前）時，預設值不是它；伺服器端也擋
    monkeypatch.setattr(ui, '_DATA_DIR', str(w.root))
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(w.root))
    wsd.clear_cache()
    options, value = ui._wiz_source('workspace', {'mode': 'new'}, None)
    assert options[0]['value'] == wsd.dataset_name(merged['id'], 1) and options[0]['disabled'] is True
    assert value == wsd.dataset_name(single['id'], 1)
    monkeypatch.setattr(ui, 'ctx', SimpleNamespace(triggered_id='dm-build-first', triggered=[{'value': 1}]))
    assert ui._enter_wizard(None, [], 1, merged['id']) == (no_update, no_update, no_update)
    wp, screen, step = ui._enter_wizard(None, [], 1, single['id'])
    assert wp == {'mode': 'new', 'preset': wsd.dataset_name(single['id'], 1)} and screen == 'wizard' and step == 1
    wsd.clear_cache()


# ---------------- T-W1b-16 ----------------
def test_drilldowns_on_merged_versions_show_the_right_rows_or_say_they_cannot(tmp_path, monkeypatch):
    """T-W1b-16 WHY：合併版的原檔列號在各檔重複：不核對時，套用線的主因會算在 180 列（別的檔的列）上、視窗圖會畫出 3 段不同時間的資料，都不會
    報錯（W1b §2.6 R2）；入口守門擋不住退版期間舊程式做的報告，所以下鑽自己要核對；先篩機台，不同機台的檔原檔列號相同時照樣畫得出來。既有
    T-I1、T-V3 只用原檔列號不重複的資料。"""
    from health_index.deploy import alarms
    f = _frame()
    w, ws, root = _box(tmp_path, monkeypatch)
    _put(root / 'M', 'a.csv', f.iloc[:100])
    _put(root / 'M', 'b.csv', f.iloc[100:200])
    _put(root / 'M', 'c.csv', f.iloc[200:])
    merged = w.create_folder_snapshot(str(root / 'M'), '*.csv', spec(), expect=_expect(root / 'M'), title='M')
    _put(root / 'T', 'l1.csv', f.iloc[:100].assign(機台='L1'))
    _put(root / 'T', 'l2.csv', f.iloc[:100].assign(機台='L2', FEED=f.iloc[:100]['FEED'] + 1))
    two = w.create_folder_snapshot(str(root / 'T'), '*.csv', spec(), expect=_expect(root / 'T'), title='T')
    single = w.create_snapshot(w.upload('s.csv', f.iloc[:100].to_csv(index=False).encode())['id'], spec(), title='S')
    rows = list(range(2, 62))

    # (1) 套用線主因
    seen = []

    def stand_in(_bundle, _score, X):
        seen.append(len(X))
        raise RuntimeError('只要記下列數')
    monkeypatch.setattr(alarms, 'build_alarm_event', stand_in)
    bundle = SimpleNamespace(x_columns=list(FEATURES))

    def detail(rec):
        frame = w.read_snapshot(rec['id'])[1]
        c = SimpleNamespace(ws=SimpleNamespace(root=tmp_path, _model=lambda _a: bundle, read_snapshot=lambda _sid: ({}, frame)),
                            models_dir=str(tmp_path / 'm'))
        report_view = {'report': {'id': 'r1', 'title': '報告', 'artifacts': {'reference': {'path': 'x'}}, 'snapshot_id': rec['id'],
                                  'declaration': {'feature_map': {c2: c2 for c2 in FEATURES}}}, 'binding': {}}
        return monitor._workspace_detail(c, report_view, dict(start=0, end=60, source_rows=rows, health_index=0.2, raw_alarm=True,
                                                              persisted_alarm=True, consecutive=2, confidence=0.9))
    assert '見資料管理報告' in detail(merged)['top_cause'] and seen == []  # 不會算在錯的列上
    detail(single)
    assert seen == [60]

    # (2) ④ 查看單一視窗的參數
    app = Dash(__name__)
    rw.register(app, data_dir=w.root, registry_path=str(tmp_path / 'r.json'), models_dir=str(tmp_path))
    window_detail = _calls_of(app)['window_detail']

    def window(rec, machine):
        report = {'snapshot_id': rec['id'],
                  'results': {'reference': {'points': [dict(source_rows=rows, persisted_alarm=False, raw_alarm=False, health_index=0.9,
                                                            timestamp=None, end_timestamp=None)]}},
                  'declaration': {'machine': machine, 'feature_map': {c: c for c in FEATURES}, 'model_units': dict(UNITS)}}
        monkeypatch.setattr(ReplayWorkspace, 'validation', lambda self, i: report)
        return window_detail('reference:0', 'v')

    out = window(merged, 'R-101')
    assert '無法顯示視窗' in _text(out) and '對不到唯一的列' in _text(out) and not [n for n in _walk(out) if hasattr(n, 'figure')]
    out = window(two, 'L1')
    graph = next(n for n in _walk(out) if hasattr(n, 'figure'))
    assert len(graph.figure.data[0].x) == 60
    assert list(graph.figure.data[0].y) == pytest.approx(f.iloc[:60]['FEED'].tolist())  # L1 那個檔的值（L2 加過 1）
    out = window(single, 'R-101')
    assert len(next(n for n in _walk(out) if hasattr(n, 'figure')).figure.data[0].x) == 60
