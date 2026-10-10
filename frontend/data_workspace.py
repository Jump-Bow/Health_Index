"""External-data workbench. Presentation only; scoring and persistence live in deploy."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
import pytz
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dash_table, dcc, html, no_update

from health_index.deploy.data_workspace import (DataWorkspace, MAX_BYTES, RangeConfirmationRequired, _zone, clock_preview,
                                                excursion_warning, fixed_zone_text, local_span, number_text,
                                                read_model_catalog, split_codes, suspected_columns, zone_display, zone_trap)
from health_index.deploy.replay_workspace import reason_text
from health_index.deploy.bundle import load

try:
    from frontend import workbench as wb
    from frontend import candidate_workspace as cw
    from frontend import replay_workspace as rw
    from frontend import api_sources as api
except ImportError:
    import workbench as wb
    import candidate_workspace as cw
    import replay_workspace as rw
    import api_sources as api  # type: ignore[no-redef]


def _field(label, component, help_text=None):
    return html.Div([html.Label(label, htmlFor=component.id), component,
                     html.Small(help_text, className='pg-help') if help_text else None], className='dm-field')


def _select(id, options=None, **kwargs):
    return dcc.Dropdown(id=id, options=options or [], **kwargs)


def _table(id, columns, **kwargs):
    return dash_table.DataTable(id=id, columns=columns, data=[], page_size=12,
        style_table={'overflowX': 'auto', 'width': '100%'}, style_cell={'textAlign': 'left', 'fontFamily': 'inherit',
        'fontSize': '14px', 'padding': '10px', 'minWidth': '110px', 'whiteSpace': 'normal', 'height': 'auto'},
        style_header={'fontWeight': 600, 'backgroundColor': '#f2f5f9'},
        style_data_conditional=[{'if': {'state': state}, 'backgroundColor': '#edf4ff', 'border': '1px solid #2457a7'}
                                for state in ('active', 'selected')], **kwargs)


# ---------- 2026-10 P0-11：時區下拉（使用者裁決 Q6）與逐參數無效值宣告（Q1）----------
DEFAULT_CODES_TEXT = '-9999、-99999、99999'  # 預先帶入（不含 9999）；是否套用由匯入者決定，可逐參數刪改
ORANGE = '#c2410c'  # 與驗證畫面 warn 同一個橘色
# 常用時區排最前面：(名稱, 中文說明, 搜尋別名)
COMMON_ZONES = [
    ('Asia/Taipei', '台灣', 'UTC+8 GMT+8 CST 台北 台灣 Taipei'),
    ('UTC', '國際標準時間', 'GMT Z 格林威治 國際標準時間'),
    ('Asia/Shanghai', '中國', 'UTC+8 GMT+8 北京 Beijing 上海 中國'),
    ('Asia/Hong_Kong', '香港', 'UTC+8 GMT+8 香港'),
    ('Asia/Tokyo', '日本', 'UTC+9 GMT+9 東京 日本'),
    ('Asia/Seoul', '韓國', 'UTC+9 GMT+9 首爾 韓國'),
    ('Asia/Singapore', '新加坡', 'UTC+8 GMT+8 新加坡'),
    ('Asia/Ho_Chi_Minh', '越南', 'UTC+7 GMT+7 胡志明市 越南'),
    ('Asia/Bangkok', '泰國', 'UTC+7 GMT+7 曼谷 泰國'),
    ('Asia/Kolkata', '印度', '印度 孟買'),
    ('Europe/Berlin', '德國', '柏林 德國 歐洲中部'),
    ('America/Chicago', '美國中部', '芝加哥 美國中部 德州'),
    ('America/Los_Angeles', '美國太平洋', '洛杉磯 美國西岸 加州'),
    ('America/New_York', '美國東部', '紐約 美國東部'),
]
_LEGACY_PREFIX = ('Etc/', 'US/', 'Canada/', 'Brazil/', 'Chile/', 'Mexico/')
_TIMEZONE_OPTIONS: list | None = None


def _offset_texts(zone, year):
    """當年 1 月與 7 月的時差 →（'UTC+08:00' 顯示用，'UTC+8' 搜尋用）；有日光節約時寫兩個。"""
    tz = pytz.timezone(zone)
    minutes = sorted({int(tz.utcoffset(dt.datetime(year, m, 1)).total_seconds() // 60) for m in (1, 7)})
    label = '／'.join(fixed_zone_text(m) for m in minutes)
    short = ' '.join(f"UTC{'+' if m >= 0 else '-'}{abs(m) // 60}" + (f':{abs(m) % 60:02d}' if abs(m) % 60 else '')
                     for m in minutes)
    return label, short


def timezone_options():
    """時區下拉選項（模組層只算一次）：常用時區在前（台北第一）→ 固定時差（不含日光節約）→ 其餘「區域/城市」依字母排。

    母集是 pytz.common_timezones，只留含「/」而且不是 Etc/、US/ 等舊別名開頭的名稱，再加 UTC；不含 Etc/GMT±N（正負號
    相反）、EST、CST6CDT、Factory、ROC、PRC。固定時差的值用直覺的「UTC+08:00」寫法（後端換成正確的固定時差）。
    """
    global _TIMEZONE_OPTIONS
    if _TIMEZONE_OPTIONS is not None:
        return _TIMEZONE_OPTIONS
    year = dt.date.today().year
    options, seen = [], set()
    for zone, name, alias in COMMON_ZONES:
        label, short = _offset_texts(zone, year)
        options.append(dict(label=f'{zone}（{name}，{label}）', value=zone, search=f'{alias} {short}'))
        seen.add(zone)
    for minutes in range(-12 * 60, 14 * 60 + 1, 60):
        if minutes == 0:
            continue
        h, sign = abs(minutes) // 60, '+' if minutes > 0 else '-'
        options.append(dict(label=f'固定 {fixed_zone_text(minutes)}（不含日光節約）', value=fixed_zone_text(minutes, display=False),
                            search=f'UTC{sign}{h} GMT{sign}{h} 固定時差 不含日光節約'))
    for zone in pytz.common_timezones:
        if zone in seen or '/' not in zone or zone.startswith(_LEGACY_PREFIX):
            continue
        label, short = _offset_texts(zone, year)
        options.append(dict(label=f'{zone}（{label}）', value=zone, search=short))
    _TIMEZONE_OPTIONS = options
    return options


def declaration_fields(unit_rows):
    """單位表 → 後端宣告（純函式）：invalid_codes={參數: [代碼字串…]}、valid_ranges={參數: [下限|None, 上限|None]}。
    代碼可用「、」、逗號（含全形）、分號或空白分隔；−、－ 視為負號。完全沒填回 {}（＝沒宣告）。數字驗證交給後端，只有一套口徑。"""
    codes, ranges = {}, {}
    for row in unit_rows or []:
        items = split_codes(row.get('codes'))
        if items:
            codes[row['source']] = items
        low, high = (None if row.get(k) is None or not str(row.get(k)).strip() else str(row.get(k)).strip()
                     for k in ('low', 'high'))
        if low is not None or high is not None:
            ranges[row['source']] = [low, high]
    out = {}
    if codes:
        out['invalid_codes'] = codes
    if ranges:
        out['valid_ranges'] = ranges
    return out


def declared_text(mapping):
    """快照的宣告 → 白話（報告核對紀錄、0 命中的保存訊息共用）。"""
    codes, ranges = (mapping or {}).get('invalid_codes') or {}, (mapping or {}).get('valid_ranges') or {}
    if not codes and not ranges:
        return '未宣告無效值代碼與量測極限'
    parts = []
    if codes:
        parts.append('代碼 ' + '；'.join(f"{c}：{'、'.join(f'「{v}」' if isinstance(v, str) else number_text(v) for v in vals)}"
                                          for c, vals in codes.items()))  # P1-M5：文字型代碼加「」（Q-M3）
    if ranges:
        units = (mapping or {}).get('units') or {}
        parts.append('量測極限 ' + '；'.join(
            f"{c} {'不限' if lo is None else number_text(lo)}～{'不限' if hi is None else number_text(hi)} {units.get(c, '')}".rstrip()
            for c, (lo, hi) in ranges.items()))
    return '，'.join(parts)


def _cell_text(value):
    try:
        if isinstance(value, (dt.datetime, dt.date, pd.Timestamp)):
            return pd.Timestamp(value).isoformat(sep=' ')
        return '' if value is None else str(value)
    except Exception:
        return str(value)


def preview_extras(frame, header_row, n=3):
    """預覽時多算兩樣（一次 to_numpy，不逐欄 frame[c]）：edges＝每欄頭尾各 n 筆原值字串與原檔列（時間換算核對用）；
    raw_range＝每欄原檔最小值（列）／最大值（列），只看能讀成有限數字的格子。任何失敗都不得讓預覽失敗。"""
    rows = np.asarray(frame.attrs.get('source_rows', np.arange(len(frame)) + int(header_row) + 1))
    arr = frame.to_numpy(dtype=object)
    edges, extremes = None, {}
    try:
        keep = sorted(set(range(min(n, len(frame)))) | set(range(max(0, len(frame) - n), len(frame))))
        edges = dict(rows=[int(rows[i]) for i in keep],
                     values={c: [_cell_text(arr[i, j]) for i in keep] for j, c in enumerate(frame.columns)})
    except Exception:
        edges = None
    for j, column in enumerate(frame.columns):
        try:
            values = pd.to_numeric(pd.Series(arr[:, j]).astype(str).str.strip(), errors='coerce').to_numpy(dtype=float)
            values[~np.isfinite(values)] = np.nan
            if np.isnan(values).all():
                continue
            lo, hi = int(np.nanargmin(values)), int(np.nanargmax(values))
            extremes[column] = [float(values[lo]), int(rows[lo]), float(values[hi]), int(rows[hi])]
        except Exception:
            continue
    return edges, extremes


def clock_view(parsed, time_col, zone):
    """時間換算核對表（只用預覽時存下的頭尾各 3 筆，不重讀檔；換算規則和保存相同）。"""
    edges = (parsed or {}).get('edges') or {}
    values = (edges.get('values') or {}).get(time_col) if time_col else None
    if not values:
        return ''
    try:
        p = clock_preview(values, edges['rows'], zone)
    except ValueError as exc:
        return wb.notice('時間換算核對：目前的設定無法保存', str(exc), 'warning')
    head = ['原檔列', '原始時間', f"系統假設的當地時間（{p['zone']}）", '系統保存的國際標準時間（UTC）', '台灣時間（工廠時鐘）']
    body = [html.Tr([html.Td(str(r['row'])), html.Td(r['raw']), html.Td(r['local'] or '—'),
                     html.Td(pd.Timestamp(r['utc']).strftime('%Y-%m-%d %H:%M:%S')), html.Td(r['taipei'])]) for r in p['rows']]
    out = [html.Strong('時間換算核對（保存前請看一眼）'), html.P(p['assumption']),
           html.Div(html.Table([html.Thead(html.Tr([html.Th(h, scope='col') for h in head])), html.Tbody(body)],
                               className='cw-result-table'), className='cw-table-wrap'),
           html.P(f"這份資料第一筆是台灣時間 {p['rows'][0]['taipei'][:16]}、最後一筆是 {p['rows'][-1]['taipei'][:16]}。"
                  '請對照你在 PI 輸入的匯出起訖時間；對不上就代表時區選錯了。', className='pg-help')]
    if p['dst_changes']:
        out.append(wb.notice('注意：期間內切換了日光節約時間',
                             f"這份資料的期間內，{p['zone']} 在 {'、'.join(p['dst_changes'])} 切換了日光節約時間。請確認原始時間有沒有"
                             '跟著切換（DCS 若全年都用標準時間，請改選清單中的「固定 UTC±hh:00（不含日光節約）」，否則會有一段差 1 小時）。',
                             'warning'))
    return html.Div(out, id='dm-clock-table')


UNDECLARED_TITLE = '注意：有沒宣告的文字，已當成無效值'


def undeclared_text_note(summary, zone):
    """API 抓歷史資料遇到沒宣告的文字（使用者裁決 Q-M3：當無效值、醒目指出位置）→ 白話說明；沒有 → ''。
    逐參數寫文字、格數與前幾格的資料時間（依資料版本的時區）與抓回表格的列號；手動匯入擋下，不會有這一項。"""
    undeclared = (summary or {}).get('undeclared_text') or {}
    parts = []
    for col, item in undeclared.items():
        texts = '、'.join(f'「{t}」{n} 格' for t, n in item['texts'].items())
        where = '、'.join(f"{_local_clock(f['time'], zone) if f.get('time') else '時間不明'}（第 {f['row']} 列）"
                         for f in item['first'][:3])
        more = '等' if item['cells'] > len(item['first'][:3]) else ''
        parts.append(f'{col} {texts}，在 {where}{more}')
    if not parts:
        return ''
    return ('API 抓回的資料有沒宣告的文字。API 沒有原檔可以修，所以只把那幾格當成無效值（不猜數值），資料照常存：' + '；'.join(parts)
            + f'（時間是 {zone_display(zone)}；列號＝抓回後轉成的表格第幾列，第 1 列是欄名）。含這些格的評分時段會顯示'
            '「無法判讀」。如果這是儀表的狀態文字，請在資料來源設定該參數的無效值代碼加上它（例如 -9999、Bad Input），'
            '再重新抓一份（在資料管理「沿用已存的 API 設定」時，欄位對應、單位與無效值代碼不會帶入，試抓後要重新填）；'
            '如果不是，請向資料來源的負責人確認。')


def save_message(rec):
    """保存成功的訊息（2026-10 P0-11）：逐參數列出各代碼命中筆數、處數與最長連續長度；0 命中也講明是新版本；
    超過一半被標為無效、或量測極限疑似填成規格界限時，醒目提醒。P1-M7：API 抓回的資料有沒宣告的文字（Q-M3 當無效值）
    → 另加醒目提醒，寫出參數、文字與位置。"""
    summary, mapping = rec['summary'], rec['mapping']
    note = undeclared_text_note(summary, mapping.get('timezone'))
    if note:
        return html.Div([_save_message(rec), wb.notice(UNDECLARED_TITLE, note, 'warning')])
    return _save_message(rec)


def _save_message(rec):
    summary, mapping = rec['summary'], rec['mapping']
    declared = summary.get('declared_invalid')
    if declared is None:
        return wb.notice('資料版本已保存', '可往下查看時間曲線，再選既有模型檢查。再次匯入相同內容與設定會沿用同一版本。'
                         '這次未宣告儀表無效值代碼與量測極限。')
    parts = []
    for col, d in declared.items():
        kinds = [f'代碼 {code} {n} 筆' for code, n in d['codes'].items()]
        if d['out_of_range']:
            lo, hi = d['out_of_range_values']
            kinds.append(f"超出量測極限 {d['out_of_range']} 筆（值 {number_text(lo)}～{number_text(hi)}）")
        parts.append(f"{col} {d['code'] + d['out_of_range']} 筆（{'、'.join(kinds)}；{d['runs']} 處連續，最長 {d['longest_run']} 列）")
    if parts:
        body = ('依你的宣告標為無效：' + '、'.join(parts) + '。每一處無效值都會讓「包含它的整個評分時段」顯示「無法判讀」：'
                '不算健康也不算告警，也不能拿來建立新的正常基準。原始檔保留原值，隨時可以查。')
    else:
        body = (f'因為多了無效值宣告，這是一個新的資料版本（和沒宣告的版本不同）。已記錄你宣告的{declared_text(mapping)}；'
                '這份資料裡沒有符合的數值。')
    items = [wb.notice('資料版本已保存', body)]
    rows = max(1, int(summary.get('rows') or 1))
    for col, d in declared.items():
        share = (d['code'] + d['out_of_range']) / rows
        if share > .5:
            items.append(html.P(f'注意：{col} 有 {share:.0%} 的數值被標為無效，請確認代碼或量測極限有沒有填錯。',
                                style={'color': ORANGE, 'fontWeight': 600}))
    if suspected_columns(summary):
        items.append(wb.notice('注意：量測極限可能填成了規格界限', excursion_warning(summary, mapping), 'warning'))
    return html.Div(items)


def _local_clock(value, zone):
    try:
        return pd.Timestamp(value).tz_convert(_zone(zone)).strftime('%Y-%m-%d %H:%M')
    except Exception:
        return str(value)


def invalid_view(result, zone):
    """報告裡無法判讀的時段依儀表列出（2026-10 P0-11）；沒有 invalid_inputs 的舊報告照舊一句。"""
    invalid = result.get('invalid_inputs')
    if not invalid:
        return [html.P(f"另有 {result['unavailable_windows']} 個完整視窗因資料無效而無法判讀。", className='pg-help')]
    summary = '；'.join(f"{i['source']} {i['windows']} 個時段、共 {i['rows']} 筆無效值" for i in invalid.values())
    points = [p for p in result['points'] if p.get('invalid_inputs')]
    shown = [html.Li(f"{_local_clock(p['timestamp'], zone)}–{_local_clock(p['end_timestamp'], zone)[11:]}"
                     f"（{zone_display(zone) or 'UTC'}）：{reason_text(p)}") for p in points[:10]]
    if len(points) > 10:
        shown.append(html.Li(f'…另有 {len(points) - 10} 個'))
    return [html.P(f"有 {result['unavailable_windows']} 個時段無法判讀（不算健康也不算告警）：{summary}。",
                   style={'color': ORANGE, 'fontWeight': 600}), html.Ul(shown, className='pg-help')]


def interrupted_notice(result):
    """持續告警被無法判讀時段打斷時醒目揭露（第四步 Q3；計數規則不改）。"""
    n = result.get('interrupted_by_unavailable')
    if not n:
        return None
    return wb.notice('有超標被無法判讀的時段打斷', f'有 {n} 個超標時段緊鄰「無法判讀」的時段。無法判讀的時段會把連續告警的計數歸零，'
                     '所以這些超標是否其實持續存在，系統無法判斷；請查看曲線，必要時處理儀表後重新匯入。', 'warning')


def layout():
    return html.Div([
        dcc.Store(id='dm-upload-id'), dcc.Store(id='dm-parsed'), dcc.Store(id='dm-refresh'),
        dcc.Store(id='dm-model-info'), dcc.Download(id='dm-download'),
        wb.notice('換資料：檢查 → 視需要建立候選 → 驗證與選擇使用版本', '匯入與檢查不會重訓或自動啟用。完成工程驗證並預覽確認後，才會切換首頁的離線回播資料與模型。'),
        html.P('支援連續 X 模型的資料檢查、候選建模、工程驗證與回退。真實製程效能、Y 品質與批次模型不在此流程中。', className='pg-help'),
        html.Div(id='dm-catalog-message', role='status'),
        html.Details([html.Summary('① 加入另一份資料'),
            html.Fieldset([
                # 2026-10 P1-M7（監控設計 §5.3）：資料從哪裡來——上傳檔案，或從 API 取得（抓回後走同一套確認與保存）
                dcc.RadioItems(id='dm-source-kind', value='file', inline=True, className='cw-action-choice', options=[
                    dict(label='上傳檔案（Excel／CSV）', value='file'), dict(label='從 API 取得', value='api')]),
                html.Div([
                    dcc.Upload(id='dm-upload', children=html.Div(['拖曳 CSV／XLSX 到此，或 ', html.Strong('選擇檔案')]),
                               multiple=False, max_size=MAX_BYTES, accept='.csv,.xlsx', className='dm-upload'),
                    dcc.Loading(html.Div(id='dm-upload-message', role='status')),
                    html.Div([
                        _field('Excel 工作表', _select('dm-sheet', placeholder='Excel 請先選工作表')),
                        _field('表頭所在列', dcc.Input(id='dm-header', type='number', value=1, min=1, max=50, step=1)),
                        _field('CSV 編碼', _select('dm-encoding', ['utf-8-sig', 'big5', 'cp950'], value='utf-8-sig', clearable=False)),
                        _field('CSV 分隔符', _select('dm-delimiter', [{'label': '逗號', 'value': ','}, {'label': '分號', 'value': ';'},
                            {'label': 'Tab', 'value': '\t'}], value=',', clearable=False)),
                    ], className='dm-grid'),
                    wb.button('讀取欄位與預覽', 'dm-parse', primary=True),
                ], id='dm-file-box'),
                api.layout(),
                html.Div(id='dm-parse-message', role='status'),
                html.Div(id='dm-preview'),
                html.H3('確認資料的意義'),
                html.Div([
                    _field('資料版本名稱', dcc.Input(id='dm-title', type='text', placeholder='例如：A 線 9 月資料')),
                    _field('時間欄位', _select('dm-time', placeholder='必選真實採樣時間'),
                           '使用 YYYY-MM-DD HH:mm:ss，例如 2026-09-01 08:30:00；Excel 原生日期時間也可。'),
                    _field('原始時間的時區', dcc.Dropdown(id='dm-timezone', options=timezone_options(), value='Asia/Taipei',
                                                       clearable=False, searchable=True, search_order='original',
                                                       placeholder='可搜尋城市或時差，例如 Taipei、台北、UTC+8'),
                           '可搜尋城市或時差，例如 Taipei、台北、UTC+8。只用在「沒有寫時差」的時間（例如 2026-09-01 08:00）。從 PI '
                           '匯出的時間如果沒寫時差，通常是 PI 伺服器的當地時間；不確定的話，請看下方的「時間換算核對」。時間本身已經'
                           '寫了 +08:00 這類時差時，系統直接採用。DCS 全年用固定時差（不跟日光節約）時，請選「固定 UTC±hh:00」。'),
                    _field('預期取樣間隔（秒）', dcc.Input(id='dm-cadence', type='number', min=.001, value=60)),
                    _field('機台欄位（有多台時必選）', _select('dm-machine-col', placeholder='沒有欄位時填右方固定值')),
                    _field('整份資料的固定機台', dcc.Input(id='dm-machine-fixed', placeholder='例如：LINE-01')),
                    _field('產品欄位（有換產品時必選）', _select('dm-product-col', placeholder='沒有欄位時填右方固定值')),
                    _field('整份資料的固定產品', dcc.Input(id='dm-product-fixed', placeholder='例如：產品 A')),
                    _field('操作模式欄位', _select('dm-mode-col', placeholder='steady / transition / maintenance')),
                    _field('無模式欄位時，這份資料的模式', _select('dm-mode-fixed', [
                        {'label': '已確認是穩定生產', 'value': 'steady'}, {'label': '轉換期間', 'value': 'transition'},
                        {'label': '停機／維修', 'value': 'maintenance'}], placeholder='請確認，無預設值')),
                ], className='dm-grid'),
                html.Div(id='dm-clock-check', role='status'),
                html.Details([html.Summary('生產段與檢驗欄位（選填）'), html.Div([
                    _field('生產段／campaign 欄位', _select('dm-campaign-col', placeholder='未提供時仍依產品與缺口切段')),
                    _field('品質量測 Y 欄位（只保留原檔，不評分）', _select('dm-y-col', placeholder='選出以避免誤當成 X')),
                ], className='dm-grid')]),
                _field('製程參數 X', _select('dm-features', multi=True, placeholder='選擇要保存的製程參數'),
                       '不要選時間、識別碼或實驗室品質 Y；缺值會保留並標示無法判讀。'),
                html.P('填寫各參數的實際單位。只有無因次資料才填 unitless。', className='pg-help'),
                html.H4('儀表無效值（選填）'),
                html.P('儀表斷線或通訊中斷時，系統常寫入固定數字。「儀表無效值代碼」逐參數填，可一次填多個，用「、」或逗號分開；'
                       f'預設已帶入 {DEFAULT_CODES_TEXT}（不含 9999），某參數的這些數字若是合法值，請把它刪掉。等於代碼的格子會標成'
                       '「無效」：不補值、也不刪列，評分時該時段顯示「無法判讀」。不知道代碼是什麼，請先問儀控或 PI 管理者，不要猜；'
                       '旁邊的「原檔最小／最大」可以幫你看出檔案裡有沒有這類數字。PI／DCS 寫的是狀態文字時（例如 Bad Input、'
                       'I/O Timeout），也可以把那段文字填進這個參數的代碼（要寫完整）；沒填的文字，匯入時會擋下並給原檔列號。',
                       className='pg-help'),
                html.P(['「量測下限／上限」', html.Strong('只填儀表物理上量不到的值'), '，例如壓力計量程 0–25 bar；超出這個範圍代表'
                        '儀表故障或斷線，不是製程超規。', html.Strong('不要填規格界限、管制界限或操作範圍'),
                        '：超規的真實數值必須留著，系統才能告警。剛好等於上下限的數值仍算有效。不填就不檢查。'], className='pg-help'),
                _table('dm-units', [{'name': '原始參數欄', 'id': 'source', 'editable': False},
                                    {'name': '資料單位（點選儲存格填寫）', 'id': 'unit', 'editable': True},
                                    {'name': '儀表無效值代碼（可填多個，用「、」分開）', 'id': 'codes', 'editable': True},
                                    {'name': '原檔最小（列）', 'id': 'raw_min', 'editable': False},
                                    {'name': '原檔最大（列）', 'id': 'raw_max', 'editable': False},
                                    {'name': '量測下限（儀表量程）', 'id': 'low', 'editable': True},
                                    {'name': '量測上限（儀表量程）', 'id': 'high', 'editable': True}], editable=True),
                html.Div([dcc.Checklist(id='dm-range-confirm', options=[{'label': '我確認這是儀表量程，不是規格界限',
                                                                         'value': 'confirmed'}], value=[])],
                         id='dm-range-confirm-box', style={'display': 'none'}),
                wb.button('保存資料版本', 'dm-save', primary=True),
                wb.button('存 API 設定並抓成資料版本', 'dm-api-save', primary=True),
                html.Div(id='dm-save-message', role='status'),
            ], id='dm-import-fields', className='dm-fieldset')], id='dm-import-section', open=True, className='dm-section'),
        html.Section([
            html.H2('② 查看已保存的資料'),
            _field('選擇資料版本', _select('dm-snapshot', placeholder='保存後會自動選取，也可重開歷史版本')),
            html.Div(id='dm-snapshot-info'),
            # 2026-10 P1-7（監控設計 §5.3）：還沒有模型的新產線，直接用這份資料走建模精靈（預先選好這份資料版本）
            # P1-M4 收尾：還沒選資料版本時按鈕停用並明講（原本按了沒反應）；選了才能按（build_first_state）
            html.Div([html.Button('用這份資料建第一個基準', id='dm-build-first', n_clicks=0, className='pg-button',
                                  disabled=True),
                      html.Span('請先選擇資料版本（上方「選擇資料版本」）。', id='dm-build-first-hint',
                                className='pg-help', style={'marginLeft': '8px'}),
                      html.P('還沒有模型的新產線，用這份資料選一段正常期間建立第一個模型。已經有模型的產線，請用'
                             '「用原模型檢查」或「建立候選」。自家資料沒有標準答案：建好的模型會存成待啟用，抓不抓得到偏移'
                             '目前無法驗證。', className='pg-help')], style={'margin': '6px 0'}),
            _field('要看的參數', _select('dm-curve-param', placeholder='選擇曲線')),
            html.P('曲線依資料時間顯示；長序列僅圖形降採樣，評分使用全部資料。', className='pg-help'),
            dcc.Graph(id='dm-curve', figure=go.Figure(), responsive=True, config={'displaylogo': False}),
        ], className='dm-section', id='dm-source-preview'),
        html.Section([
            html.H2('接下來要做什麼？'),
            dcc.RadioItems(id='dm-action', options=[
                dict(label='用原模型檢查｜看這份資料是否有偏移', value='check'),
                dict(label='建立候選並比較｜用這份資料建立新基準（候選）', value='candidate'),
                dict(label='驗證與使用版本｜換資料、啟用或回退首頁版本', value='validate')],
                value='check', className='cw-action-choice'),
        ], className='dm-section'),
        html.Section([
            html.H2('③ 用既有模型檢查'),
            html.Fieldset([
                _field('已保存的連續模型版本', _select('dm-model', placeholder='先選擇模型，包含可用歷史版本')),
                html.Div(id='dm-model-message', role='status'),
                html.Div([
                    _field('本次檢查機台', _select('dm-eval-machine')),
                    _field('本次檢查產品', _select('dm-eval-product')),
                    _field('模型訓練時的取樣間隔（秒）', dcc.Input(id='dm-model-cadence', type='number', min=.001)),
                    _field('視窗起算時間（含時區）', dcc.Input(id='dm-anchor', type='text'), '核對後請固定使用同一起點，避免換檔改變切窗。'),
                ], className='dm-grid'),
                _table('dm-feature-map', [{'name': '模型參數', 'id': 'model', 'editable': False},
                    {'name': '來源資料欄', 'id': 'source', 'presentation': 'dropdown', 'editable': True},
                    {'name': '模型訓練時的單位', 'id': 'unit', 'editable': True}], editable=True),
                html.P('舊模型未保存完整單位與取樣契約。以下核對是工程師聲明；本版不自動換算單位或重取樣。', className='pg-help'),
                html.Div([
                    _field('核對人姓名／工號', dcc.Input(id='dm-actor', type='text')),
                    _field('核對依據', dcc.Textarea(id='dm-note', placeholder='例如：依模型建置紀錄核對位號、量項、單位、產品與採樣周期。')),
                ], className='dm-grid'),
                dcc.Checklist(id='dm-confirm', options=[{'label': '已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點', 'value': 'confirmed'}], value=[]),
                wb.button('用所選模型檢查', 'dm-evaluate', primary=True),
                html.Div(id='dm-eval-message', role='status'),
            ], id='dm-eval-fields', className='dm-fieldset'),
        ], className='dm-section', id='dm-existing'),
        html.Section([
            html.H2('已保存的檢查報告'),
            _field('選擇報告', _select('dm-report', placeholder='檢查完成後自動保存；重新開啟不會重算')),
            dcc.Loading(html.Div(id='dm-report-body')),
            wb.button('下載這份報告（JSON）', 'dm-export'),
            html.Div(id='dm-export-message', role='status'),
        ], className='dm-section', id='dm-existing-reports'),
        cw.layout(),
        rw.layout(),
        # 2026-10 P1-M7（監控設計 §5.3）：資料來源設定清單（檔案與 API；每條資料流的大小與最近一次收資料）
        html.Details([html.Summary('資料來源設定（自動監控收資料用）'), html.Div(id='dm-sources-list')], className='dm-section'),
        html.Details([html.Summary('最近的執行紀錄與保存位置'), html.Div(id='dm-jobs'), html.Code(id='dm-storage'),
            html.P('中斷工作保留「未完成」紀錄；本版不自動續跑，重新執行會建立新請求。', className='pg-help')], className='dm-section'),
    ], className='dm-workspace')


def validate_preview(parsed, upload_id, parse):
    if not parsed or parsed.get('upload_id') != upload_id or parsed.get('parse') != parse:
        raise ValueError('檔案或解析設定已變更，請重新讀取預覽後再保存。')


def validate_model_selection(info, model_id, snapshot_id):
    if not info or info.get('id') != model_id or info.get('snapshot_id') != snapshot_id:
        raise ValueError('資料或模型選取已變更，請等對應欄位載入後重新核對。')


def snapshot_choices(records):
    return [dict(label=f"{s['title']} · {s['summary']['rows']:,} 列 · {s['id'][:8]}", value=s['id']) for s in records]


def report_choices(records):
    return [dict(label=f"{r['title']} · {r['model_id']} · {wb.shown_time(r['created_at'], seconds=True)}", value=r['id'])
            for r in records]


def report_view(report):
    result, rec, model = report['result'], report['snapshot'], report['model']
    labels = {'unavailable': ('無法判斷', 'unknown'), 'attention': ('X 需要確認', 'warning'),
              'partial': ('部分資料未評；有效窗未觸發', 'warning'), 'not_triggered': ('X 本次未觸發', 'info')}
    title, tone = labels[result['status']]
    figure = go.Figure()
    grouped = {}
    for point in result['points']:
        grouped.setdefault(point['segment'], []).append(point)
    for i, points in enumerate(grouped.values()):
        figure.add_trace(go.Scatter(x=[p['timestamp'] for p in points], y=[p['health_index'] for p in points], mode='lines+markers',
            name='X 健康度', legendgroup='x', showlegend=i == 0, connectgaps=False, line={'color': '#2457a7'},
            marker={'color': ['#b42332' if p['raw_alarm'] else '#2457a7' for p in points]},
            customdata=[[p['status'] + (f'：{reason_text(p)}' if p['raw_alarm'] is None and p['reasons'] else ''),
                         p['source_rows'][0], p['source_rows'][-1]] for p in points],
            hovertemplate='%{x}<br>健康度 %{y:.3f}<br>%{customdata[0]}<br>原列 %{customdata[1]}–%{customdata[2]}<extra></extra>'))
    figure.update_layout(template='plotly_white', height=330, margin=dict(l=45, r=20, t=20, b=45),
                         yaxis=dict(title='X 健康度（1＝較健康）', range=[0, 1.02]), xaxis_title=cw.axis_time_title(p['timestamp'] for p in result['points']))
    d = report['declaration']
    zone = (rec.get('mapping') or {}).get('timezone')
    return html.Div([
        html.H3(report['title']), wb.notice(title, report['limitations'], tone),
        html.P(f"{model['display_name']} · 模型 {model['id']}（v{model['version']}） · {d['machine']}／{d['product']}"),
        html.P(f"資料 {rec['id']} · {local_span(rec['summary'], zone)}", className='pg-help'),
        html.Div([html.Div([html.Small(label), html.Strong(str(value))], className='pg-metric') for label, value in (
            ('可評時間窗', result['valid_windows']), ('X 觸發窗', result['raw_alarm_windows']),
            ('持續觸發窗', result['persisted_alarm_windows']), ('未納入列數', result['excluded_rows']))], className='pg-metrics'),
        wb.notice('品質未判定', '這份報告只檢查 X；Y、Ŷ、G1／G2／G3 尚未評估。零觸發不代表產品合格。', 'unknown'),
        *invalid_view(result, zone), interrupted_notice(result),
        wb.segment_rule_note(result, line_name=model.get('display_name')),
        dcc.Graph(figure=figure, responsive=True, config={'displaylogo': False}),
        html.Details([html.Summary('核對紀錄與分段原因'),
            html.P(f"核對人：{d['actor']}；依據：{d['note']}"),
            html.P(f"無效值宣告：{declared_text(rec.get('mapping'))}（隨此資料版本保存）"),
            html.P('語意相容性：工程師聲明，非系統自動認證。', className='pg-help'),
            html.Pre(json.dumps(dict(settings=result['settings'], segments=result['segments'], model_sha256=model['sha256']),
                                ensure_ascii=False, indent=2), className='dm-evidence')]),
    ])


def model_options(catalog):
    """原模型下拉選項。待啟用版本（2026-10 第三步 3c）列出但不能選：還沒通過啟用關卡，不能當原模型（D2）。"""
    def label(m):
        if m.get('superseded_by'):  # 較新的已是現役：永遠不能啟用，不寫「請先啟用」（3c 驗證者）
            return f"{m['display_name']} · v{m['version']}（待啟用；較新的 v{m['superseded_by']} 已是現役，這個版本不能再啟用）"
        if m.get('is_pending'):
            return f"{m['display_name']} · v{m['version']}（待啟用，請先在監控設定啟用）"
        return f"{m['display_name']} · v{m['version']}" + ('（原登錄版本）' if m['is_current'] else '（歷史版本）')
    return [dict(label=label(m), value=m['id'], disabled=bool(m.get('is_pending'))) for m in catalog]


def register(app, *, data_dir, registry_path, models_dir):
    cw.register(app, data_dir=data_dir)
    rw.register(app, data_dir=data_dir, registry_path=registry_path, models_dir=models_dir)
    api.register(app, data_dir=data_dir)  # 2026-10 P1-M7：「從 API 取得」與資料來源設定清單
    def store():
        return DataWorkspace(data_dir)

    @app.callback(Output('dm-existing', 'style'), Output('dm-existing-reports', 'style'), Output('cw-panel', 'style'),
                  Input('dm-action', 'value'))
    def choose_action(action):
        hidden = {'display': 'none'}
        if action == 'validate': return hidden, hidden, hidden
        return (hidden, hidden, {}) if action == 'candidate' else ({}, {}, hidden)

    @app.callback(Output('dm-upload-id', 'data'), Output('dm-sheet', 'options'), Output('dm-sheet', 'value'),
                  Output('dm-upload-message', 'children'), Input('dm-upload', 'contents'), State('dm-upload', 'filename'),
                  prevent_initial_call=True, running=wb.busy_controls('upload') + [  # G1 §1.1：10 萬列 15–20 秒
                      (Output('dm-parse', 'disabled'), True, False),
                      (Output('dm-parse', 'children'), '正在接收檔案…', '讀取欄位與預覽')])
    def receive(contents, filename):
        if not contents:
            return no_update, no_update, no_update, no_update
        try:
            if len(contents) > MAX_BYTES * 4 // 3 + 1024:
                raise ValueError('檔案超過 10 MB，請分批匯入。')
            payload = base64.b64decode(contents.split(',', 1)[1], validate=True)
            rec = store().upload(filename, payload)
            return rec['id'], rec['sheets'], None, wb.notice('檔案已接收，尚未成為可評資料', f"{rec['filename']}；請確認解析設定後按「讀取欄位與預覽」。")
        except Exception as exc:
            return None, [], None, wb.notice('檔案無法讀取', str(exc), 'warning')

    @app.callback(Output('dm-parsed', 'data'), Output('dm-preview', 'children'), Output('dm-parse-message', 'children'),
                  Input('dm-parse', 'n_clicks'), State('dm-upload-id', 'data'), State('dm-sheet', 'value'),
                  State('dm-header', 'value'), State('dm-encoding', 'value'), State('dm-delimiter', 'value'), prevent_initial_call=True,
                  running=wb.busy_controls('parse'))
    def parse_file(n, upload_id, sheet, header, encoding, delimiter):
        if not n:
            return (no_update,) * 3
        try:
            if not upload_id:
                raise ValueError('請先選擇檔案，等「檔案已接收」出現後再讀取預覽。')
            options = dict(sheet=sheet, header_row=header, encoding=encoding, delimiter=delimiter)
            frame = store().read_upload(upload_id, **options)
            columns = list(frame.columns)
            preview = dash_table.DataTable(data=frame.head(8).fillna('').astype(str).to_dict('records'),
                columns=[dict(name=c, id=c) for c in columns], style_table={'overflowX': 'auto'},
                style_cell={'textAlign': 'left', 'padding': '8px', 'fontSize': '13px', 'maxWidth': '200px', 'overflow': 'hidden'})
            numeric = [c for c in columns if pd.api.types.is_numeric_dtype(frame[c])]
            edges, raw_range = preview_extras(frame, header or 1)  # 2026-10 P0-11：時間核對、原檔最小／最大
            return dict(upload_id=upload_id, parse=options, columns=columns, numeric=numeric, edges=edges, raw_range=raw_range), \
                preview, wb.notice('預覽已就緒', f'{len(frame):,} 列、{len(columns)} 欄；以下顯示前 8 列，請繼續確認資料意義。')
        except Exception as exc:
            return None, '', wb.notice('解析失敗', str(exc), 'warning')

    role_ids = ['dm-time', 'dm-machine-col', 'dm-product-col', 'dm-mode-col', 'dm-campaign-col', 'dm-y-col', 'dm-features']
    @app.callback([Output(id, 'options') for id in role_ids] + [Output('dm-time', 'value'), Output('dm-machine-col', 'value'),
        Output('dm-product-col', 'value'), Output('dm-features', 'value')], Input('dm-parsed', 'data'))
    def columns(parsed):
        names = (parsed or {}).get('columns', [])
        pick = lambda choices: next((c for c in names if c.lower() in choices), None)
        return [names] * len(role_ids) + [pick(['time', 'timestamp', '時間']), pick(['machine', 'machine_id']),
               pick(['product', 'grade_label']), []]

    @app.callback(Output('dm-clock-check', 'children'), Input('dm-parsed', 'data'), Input('dm-time', 'value'),
                  Input('dm-timezone', 'value'))
    def clock_check(parsed, time_col, zone):
        return clock_view(parsed, time_col, zone)

    @app.callback(Output('dm-units', 'data'), Input('dm-features', 'value'), State('dm-units', 'data'), State('dm-parsed', 'data'))
    def units(features, old, parsed=None):
        previous = {r['source']: r for r in old or []}
        extremes = (parsed or {}).get('raw_range') or {}

        def extreme(column, k):
            v = extremes.get(column)
            return f'{number_text(v[k])}（第 {v[k + 1]} 列）' if v else '—'
        return [dict(source=c, unit=previous.get(c, {}).get('unit', ''), codes=previous.get(c, {}).get('codes', DEFAULT_CODES_TEXT),
                     raw_min=extreme(c, 0), raw_max=extreme(c, 2), low=previous.get(c, {}).get('low', ''),
                     high=previous.get(c, {}).get('high', '')) for c in features or []]

    @app.callback(Output('dm-range-confirm', 'value'), Input('dm-units', 'data'), prevent_initial_call=True)
    def reset_range_confirmation(rows):
        return []  # 代碼或量測極限改了，上一次的確認不算數

    @app.callback(Output('dm-save-message', 'children'), Output('dm-snapshot', 'value'), Output('dm-refresh', 'data'),
        Output('dm-snapshot', 'options', allow_duplicate=True), Output('dm-range-confirm-box', 'style'),
        Output('dm-range-confirm', 'value', allow_duplicate=True),
        Input('dm-save', 'n_clicks'), State('dm-parsed', 'data'), State('dm-upload-id', 'data'),
        *[State(id, prop) for id, prop in [('dm-sheet','value'),('dm-header','value'),('dm-encoding','value'),('dm-delimiter','value'),
          ('dm-title','value'),('dm-time','value'),('dm-timezone','value'),('dm-cadence','value'),('dm-machine-col','value'),
          ('dm-machine-fixed','value'),('dm-product-col','value'),('dm-product-fixed','value'),('dm-mode-col','value'),
          ('dm-mode-fixed','value'),('dm-campaign-col','value'),('dm-y-col','value'),('dm-features','value'),('dm-units','data'),
          ('dm-range-confirm','value')]],
        prevent_initial_call=True, running=wb.busy_controls('save_snapshot') + [(Output('dm-import-fields', 'disabled'), True, False)])
    def save_snapshot(n, parsed, upload_id, sheet, header, encoding, delimiter, title, time, zone, cadence, machine_col,
                      machine, product_col, product, mode_col, mode, campaign_col, y_col, features, unit_rows, range_confirm=None):
        if not n:
            return (no_update,) * 6
        try:
            parse = dict(sheet=sheet, header_row=header, encoding=encoding, delimiter=delimiter)
            validate_preview(parsed, upload_id, parse)
            spec = dict(timestamp=time, timezone=zone, sample_seconds=cadence, machine_column=machine_col, machine=machine,
                        product_column=product_col, product=product, mode_column=mode_col, mode=mode,
                        campaign_column=campaign_col, y_column=y_col, features=features,
                        units={r['source']: str(r.get('unit') or '').strip() for r in unit_rows or []},
                        **declaration_fields(unit_rows))  # 2026-10 P0-11：逐參數無效值代碼與量測極限
            rec = store().create_snapshot(upload_id, spec, title=title, range_confirmed='confirmed' in (range_confirm or []), **parse)
            # 保存後收起勾選框並清掉確認：下一次保存要重新確認
            return save_message(rec), rec['id'], uuid4().hex, snapshot_choices(store().snapshots()), {'display': 'none'}, []
        except RangeConfirmationRequired as exc:  # 使用者裁決 Q5：醒目提醒＋顯示勾選框，沒勾不保存
            return wb.notice('尚未保存：量測極限可能填成了規格界限', str(exc), 'warning'), no_update, no_update, no_update, {}, no_update
        except Exception as exc:
            return wb.notice('尚未保存', str(exc), 'warning'), no_update, no_update, no_update, no_update, no_update

    @app.callback(Output('dm-snapshot', 'options'), Output('dm-model', 'options'), Output('dm-report', 'options'),
        Output('dm-catalog-message', 'children'), Output('dm-jobs', 'children'), Output('dm-storage', 'children'),
        Input('screen', 'data'), Input('dm-refresh', 'data'), Input('registry-refresh', 'data'))
    def catalogs(screen, refresh, registry_refresh):
        if screen != 'data':
            return (no_update,) * 6
        try:
            workspace = store()
            sources = snapshot_choices(workspace.snapshots())
            reports = report_choices(workspace.reports())
            try:
                models = model_options(read_model_catalog(registry_path, models_dir))
                message = '' if models else wb.notice('目前沒有可選的連續模型', '資料仍可匯入與看曲線。候選建模須先有連續模型檢查報告以沿用設定；不能把批次報告直接當連續模型。', 'unknown')
            except Exception as exc:
                models, message = [], wb.notice('模型名冊需要確認', str(exc), 'warning')
            labels = {'running': '未完成／執行中', 'failed': '失敗', 'complete': '完成'}
            # P0 收尾：紀錄時間是 UTC，換成台灣時間並標明（原本 [:19] 去掉時區，比台灣時間慢 8 小時又沒標）
            jobs = html.Ul([html.Li(f"{wb.shown_time(j['created_at'], seconds=True)} · {labels[j['status']]} · "
                                    f"{j['error'] or j['result_id'] or j['id']}") for j in workspace.jobs()])
            return sources, models, reports, message, jobs, str(Path(data_dir).resolve())
        except Exception as exc:
            return [], [], [], wb.notice('資料工作區無法讀取', str(exc), 'warning'), '', str(data_dir)

    @app.callback(Output('dm-snapshot-info', 'children'), Output('dm-curve-param', 'options'), Output('dm-curve-param', 'value'),
                  Output('dm-eval-machine', 'options'), Output('dm-eval-machine', 'value'),
                  Output('dm-eval-product', 'options'), Output('dm-eval-product', 'value'), Input('dm-snapshot', 'value'))
    def selected_snapshot(snapshot_id):
        if not snapshot_id:
            return '', [], None, [], None, [], None
        try:
            rec, _ = store().read_snapshot(snapshot_id); summary = rec['summary']; features = rec['mapping']['features']
            zone = rec['mapping'].get('timezone')
            total = sum(summary['invalid_x'].values())
            declared = summary.get('declared_invalid')
            detail = ''
            if declared:  # 2026-10 P0-11：逐欄列出依宣告標為無效的筆數
                marked = {c: d['code'] + d['out_of_range'] for c, d in declared.items()}
                detail = '（依宣告標為無效：' + '、'.join(f'{c} {n}' for c, n in marked.items()) + (
                    '；其餘為原檔空白或 nan/inf 文字' if total > sum(marked.values()) else '') + '）'
            info = wb.notice(rec['title'], f"{summary['rows']:,} 列 · 資料時間 {local_span(summary, zone)} · "
                f"取樣間隔 {summary['sample_seconds']:g} 秒 · 時間間隔不連續 {summary['cadence_breaks']} 處"
                "（中斷達停機門檻才切段，較短的掉筆不切段） · "
                f"無效 X 儲存格 {total} 個{detail}。原始檔保留；尚未判定品質。")
            note = undeclared_text_note(summary, zone)
            if note:  # P1-M7（Q-M3）：API 抓回時當成無效值的文字，點選這份資料版本時也要看得到
                info = html.Div([info, wb.notice(UNDECLARED_TITLE, note, 'warning')])
            trap = zone_trap(zone)
            if trap:  # 舊快照用了陷阱時區：明講可能差了幾小時
                info = html.Div([info, wb.notice('注意：這份資料保存時選的時區可能讓時間差了幾小時',
                    f'保存時選的時區是 {zone}。{trap} 如果原始時間沒有寫時差，所有時間可能都差了幾小時；'
                    '請改選正確的時區重新保存一份。', 'warning')])
            return info, features, features[0], summary['machines'], summary['machines'][0], summary['products'], summary['products'][0]
        except Exception as exc:
            return wb.notice('資料版本無法讀取', str(exc), 'warning'), [], None, [], None, [], None

    @app.callback(Output('dm-build-first', 'disabled'), Output('dm-build-first-hint', 'children'),
                  Input('dm-snapshot', 'value'))
    def build_first_state(snapshot_id):
        """「用這份資料建第一個基準」只在選了資料版本時可以按（P1-M4 收尾：沒選時按了沒反應，使用者以為壞了）。"""
        if not snapshot_id:
            return True, '請先選擇資料版本（上方「選擇資料版本」）。'
        return False, ''

    @app.callback(Output('dm-curve', 'figure'), Input('dm-snapshot', 'value'), Input('dm-curve-param', 'value'))
    def curve(snapshot_id, param):
        figure = go.Figure(); axis_title = '資料時間'
        if snapshot_id and param:
            try:
                rec, frame = store().read_snapshot(snapshot_id)
                axis_title = cw.axis_time_title(frame.timestamp)  # P0 收尾：沒有時區的資料不宣稱 UTC
                if param not in rec['mapping']['features']:
                    return figure
                for machine, group in frame.groupby('machine_id', sort=False):
                    # Plot only; scoring still consumes every complete input window.
                    stride = max(1, len(group) // 2500)
                    sampled = group.iloc[::stride]
                    figure.add_trace(go.Scatter(x=sampled.timestamp, y=sampled[param], name=machine, mode='lines'))
                figure.update_layout(yaxis_title=f"{param} ({rec['mapping']['units'][param]})")
            except Exception as exc:
                figure.add_annotation(text=str(exc), showarrow=False)
        figure.update_layout(template='plotly_white', height=300, margin=dict(l=45, r=20, t=45, b=45),
                             xaxis=dict(title=axis_title, rangeslider=dict(visible=True, thickness=.12)))
        return figure

    @app.callback(Output('dm-model-info', 'data'), Output('dm-model-message', 'children'), Output('dm-feature-map', 'data'),
                  Output('dm-feature-map', 'dropdown'), Output('dm-model-cadence', 'value'), Output('dm-anchor', 'value'),
                  Output('dm-confirm', 'value'), Input('dm-model', 'value'), Input('dm-snapshot', 'value'))
    def model_mapping(model_id, snapshot_id):
        empty = (None, '', [], {}, None, '', [])
        if not model_id or not snapshot_id:
            return empty
        try:
            workspace = store(); rec, _ = workspace.read_snapshot(snapshot_id)
            entry = next(m for m in read_model_catalog(registry_path, models_dir) if m['id'] == model_id)
            raw = Path(entry['artifact_path']).read_bytes()
            bundle = load(entry['artifact_path'])
            if hashlib.sha256(Path(entry['artifact_path']).read_bytes()).digest() != hashlib.sha256(raw).digest():
                raise ValueError('模型在讀取時改變，請重新選擇。')
            digest = hashlib.sha256(raw).hexdigest()
            previous = None
            for saved in workspace.reports():
                if saved['model_id'] == model_id:
                    report = workspace.report(saved['id'])
                    if report['model']['sha256'] == digest:
                        previous = report['declaration']; break
            previous = previous or {}
            features = rec['mapping']['features']
            rows = [dict(model=c, source=previous.get('feature_map', {}).get(c, c if c in features else None),
                         unit=previous.get('model_units', {}).get(c, '')) for c in bundle.x_columns]
            for row in rows:
                if row['source'] not in features: row['source'] = None
            message = f"固定 {getattr(bundle, 'window', None) or bundle.config.drift_window} 筆為一個視窗；只使用已保存模型，不重新訓練。"
            if previous: message += ' 已帶入此模型上次核對設定，請確認本次仍適用。'
            return dict(id=model_id, snapshot_id=snapshot_id, sha256=digest), wb.notice('請核對資料與模型的對應', message), rows, \
                {'source': {'options': [dict(label=f"{c} ({rec['mapping']['units'][c]})", value=c) for c in features]}}, \
                previous.get('sample_seconds'), previous.get('anchor', rec['summary']['start']), []
        except Exception as exc:
            return None, wb.notice('模型無法使用', str(exc), 'warning'), [], {}, None, '', []

    @app.callback(Output('dm-confirm', 'value', allow_duplicate=True),
                  Input('dm-feature-map', 'data'), Input('dm-eval-machine', 'value'), Input('dm-eval-product', 'value'),
                  Input('dm-model-cadence', 'value'), Input('dm-anchor', 'value'), prevent_initial_call=True)
    def reset_confirmation(*changed):
        return []

    @app.callback(Output('dm-eval-message', 'children'), Output('dm-report', 'value'), Output('dm-refresh', 'data', allow_duplicate=True),
        Output('dm-report', 'options', allow_duplicate=True),
        Input('dm-evaluate', 'n_clicks'), *[State(id, prop) for id, prop in [('dm-snapshot','value'),('dm-model','value'),
        ('dm-model-info','data'),('dm-feature-map','data'),('dm-eval-machine','value'),('dm-eval-product','value'),
        ('dm-model-cadence','value'),('dm-anchor','value'),('dm-actor','value'),('dm-note','value'),('dm-confirm','value')]],
        prevent_initial_call=True, running=wb.busy_controls('data_check'))
    def evaluate(n, snapshot_id, model_id, info, rows, machine, product, cadence, anchor, actor, note, confirmed):
        if not n:
            return (no_update,) * 4
        try:
            validate_model_selection(info, model_id, snapshot_id)
            review = dict(machine=machine, product=product, feature_map={r['model']: r.get('source') for r in rows or []},
                          model_units={r['model']: str(r.get('unit') or '').strip() for r in rows or []},
                          sample_seconds=cadence, anchor=anchor, actor=actor, note=note,
                          confirmed='confirmed' in (confirmed or []), expected_model_sha256=info['sha256'])
            report = store().evaluate(snapshot_id, registry_path, models_dir, model_id, review, request_id=uuid4().hex)
            return wb.notice('檢查完成並已保存報告', '下方報告固定使用本次資料及模型。首頁、現役模型與正式告警均未改動。'), report['id'], uuid4().hex, report_choices(store().reports())
        except Exception as exc:  # P1-0：停機門檻衝突時附「設定這條線的停機門檻」按鈕
            return (html.Div([wb.notice('檢查未完成', str(exc), 'warning'), wb.stop_gap_fix_button(exc, 'data')]), no_update,
                    uuid4().hex, no_update)

    @app.callback(Output('dm-report-body', 'children'), Input('dm-report', 'value'))
    def display_report(report_id):
        if not report_id:
            return wb.notice('還未選擇報告', '完成上方檢查，或選擇已保存報告；讀取報告不會重算。')
        try:
            return report_view(store().report(report_id))
        except Exception as exc:
            return wb.notice('報告無法讀取', str(exc), 'warning')

    @app.callback(Output('dm-download', 'data'), Output('dm-export-message', 'children'), Input('dm-export', 'n_clicks'),
                  State('dm-report', 'value'), prevent_initial_call=True)
    def download(n, report_id):
        if not n:
            return no_update, no_update
        try:
            report = store().report(report_id)
            return dcc.send_string(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), f'evaluation-{report_id}.json'), ''
        except Exception as exc:
            return no_update, wb.notice('無法下載', str(exc), 'warning')
