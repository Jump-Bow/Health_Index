"""External-data workbench. Presentation only; scoring and persistence live in deploy."""
from __future__ import annotations

import base64
from collections import Counter
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
import pytz
import plotly.graph_objects as go
from dash import ALL, Input, Output, State, ctx, dash_table, dcc, html, no_update

from health_index.deploy.data_workspace import (DataWorkspace, LabelProblem, MAX_BYTES, RangeConfirmationRequired, _zone,
                                                clock_preview, excursion_warning, fixed_zone_text, label_problem_advice,
                                                local_span, number_text, read_model_catalog, rows_text, split_codes,
                                                suspected_columns, zone_display, zone_trap)
from health_index.deploy.data_workspace import (LAB_CONFIRM_LABEL, LabConfirmationRequired, TIME_STAMP_AT, VALUE_KINDS,  # D1
                                                _blank, legacy_lab_text, value_kind_of)
from health_index.deploy import data_workspace as dw  # 2026-11 D2（W1b）：資料夾匯入的函式與常數
from health_index.deploy.replay_workspace import reason_text
from health_index.deploy.bundle import load
from health_index.deploy import demo
from health_index.config import DEFAULT  # 九關更新 §3.4：取樣間隔不符時判斷「不完整」用的有效資料門檻（同精靈）

try:
    from frontend import workbench as wb
    from frontend import candidate_workspace as cw
    from frontend import replay_workspace as rw
    from frontend import api_sources as api
    from frontend import fleet
except ImportError:
    import workbench as wb
    import candidate_workspace as cw
    import replay_workspace as rw
    import api_sources as api  # type: ignore[no-redef]
    import fleet  # type: ignore[no-redef]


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


# ---------- 2026-11 AF3：「② 查看已保存的資料」的兩顆建模按鈕（設計 §2.1 審查 B N2）----------
BUILD_FIRST_LABEL = '建連續監控的第一個基準（只看製程參數）'
BUILD_QUALITY_LABEL = '建品質模型（用化驗值）'
BUILD_QUALITY_NO_LAB = ('這份資料版本沒有化驗值，不能建品質模型；要用化驗值，請用原檔重新匯入，並在「化驗值欄位」選化驗值欄'
                        '（會成為新的資料版本，舊的不變）。')
# 原檔時間寫了時差時匯入可以不選時區，但例行時刻要照當地時鐘判斷；精靈第①關不能選這種版本（AF3 第三輪：鈕若能按，
# 進精靈後值會被換成別份資料）
BUILD_QUALITY_NO_ZONE = ('這份資料版本沒有記錄時區，判斷不出每天幾點取樣，不能建品質模型；請用原檔重新保存，並選「原始時間的時區」'
                         '（會成為新的資料版本，舊的不變）。')
# 九關更新 §3.4（檢視 A9、B8、D1、F8）：保存訊息最上面的指路（只在「建品質模型」按得下去時寫，條件同 quality_block）；
# 時間曲線旁、「接下來要做什麼？」各一句
QUALITY_NEXT = ('下一步（建品質模型）：按下面「② 查看已保存的資料」的「建品質模型（用化驗值）」。進去後先填線別、產品別、料號別並按'
                '「載入這份資料」，再按「下一步」——第②關就是整段資料的圖，可以在圖上框選要拿來訓練的期間、框掉停機與例外。')
CURVE_HINT = '這張圖一次只看一個參數、不能框選；要框選請按上面的「建品質模型（用化驗值）」。'
NEXT_QUALITY_LINE = '要建品質模型：按上面「② 查看已保存的資料」的「建品質模型（用化驗值）」。下面三項是連續監控用的。'
CODES_DETAIL = '展開看每個參數的代碼'
# 九關更新 §3.4（檢視 B12）：保存時「預期取樣間隔」和資料實際相隔明顯不符（時間間隔不連續的處數超過列數一半）時的橘字。資料比填的稀、
# 而且少到不足「每個參數至少要有多少有效資料」時每一批都會被判成資料不完整；其他情況是應有筆數算錯（同精靈第①關 cadence_warning）
CADENCE_WRONG = '這份資料實際每 {act} 秒一列，但「預期取樣間隔」填的是 {rec} 秒：{what}。請改成 {act} 後重新保存。'
CADENCE_TOL = 0.01  # 相差不到 1%（至少 1 秒）算相同（同精靈第①關）


def quality_block(rec) -> str:
    """「建品質模型（用化驗值）」為什麼不能按（能按時 ''）：沒有有效的化驗值、或沒有記時區（和精靈第①關同一個條件）。
    build_quality_state 與保存訊息的指路共用（九關更新 §3.4：指路只在按鈕按得下去時寫）。"""
    lab = ((rec or {}).get('summary') or {}).get('lab') or {}
    if not any(d.get('samples') for d in lab.values()):
        return BUILD_QUALITY_NO_LAB
    if not ((rec or {}).get('mapping') or {}).get('timezone'):  # 和精靈第①關同一個條件（batch_wizard.source_options）
        return BUILD_QUALITY_NO_ZONE
    return ''


def actual_seconds(workspace, rec):
    """保存後核對取樣間隔用（九關更新 §3.4，檢視 B12）：時間間隔不連續的處數超過列數一半時，讀回這份資料版本、算同一台機台相鄰兩列
    實際相隔的中位數（秒）；沒有明顯不符、讀不到或不到 2 列時 None。只在明顯不符時才讀整份資料。"""
    summary = (rec or {}).get('summary') or {}
    rows = int(summary.get('rows') or 0)
    if rows < 2 or int(summary.get('cadence_breaks') or 0) <= rows / 2:
        return None
    try:
        _rec, frame = workspace.read_snapshot(rec['id'])
        gaps = [np.diff(pd.DatetimeIndex(g['timestamp']).as_unit('ns').asi8) for _m, g in frame.groupby('machine_id', sort=False)]
        gaps = [d for d in gaps if len(d)]
        return float(np.median(np.concatenate(gaps))) / 1e9 if gaps else None
    except Exception:  # 只是提醒：讀不到時不寫，不擋保存結果
        return None


def cadence_note(rec, actual):
    """取樣間隔明顯不符時的橘字（一個 html.P）；``actual`` 是 None 或和填的差不到 1%（至少 1 秒）時 None。"""
    declared = ((rec or {}).get('summary') or {}).get('sample_seconds')
    if actual is None or not declared or not actual:
        return None
    rec_s, act = float(declared), float(actual)
    if abs(act - rec_s) <= max(1.0, CADENCE_TOL * rec_s):
        return None
    what = ('品質建模會把每一批判成資料不完整' if rec_s / act < float(DEFAULT.lab_per_param_min)
            else '品質建模算每一批的應有筆數會算錯')
    return html.P(CADENCE_WRONG.format(act=f'{round(act, 1):g}', rec=f'{round(rec_s, 1):g}', what=what),
                  style={'color': ORANGE, 'fontWeight': 600})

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
           # 2026-11 D2（W1b §3.5 (c)）：資料夾匯入時這張表只看第一個檔
           *([html.P(f"（{parsed['edges_file']} 的頭尾各 3 筆；每個檔的時間範圍見上方的檔案清單）", className='pg-help')]
             if parsed.get('edges_file') else []),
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


def save_message(rec, actual=None):
    """保存成功的訊息（2026-10 P0-11）：逐參數列出各代碼命中筆數、處數與最長連續長度；0 命中也講明是新版本；
    超過一半被標為無效、或量測極限疑似填成規格界限時，醒目提醒。P1-M7：API 抓回的資料有沒宣告的文字（Q-M3 當無效值）
    → 另加醒目提醒，寫出參數、文字與位置。
    九關更新 §3.4：「建品質模型」按得下去時（quality_block）最上面加指路 QUALITY_NEXT（原本的句子都留著）；``actual``（actual_seconds
    的結果，新參數接在最後、預設 None＝不核對）和填的取樣間隔明顯不符時加橘字 CADENCE_WRONG——修正回合 1（V3-S6 第 3 點）：排在最前面、
    指路那段之前（排在最後時，照最上面的指路走會到精靈的「可用 0 批」）。"""
    summary, mapping = rec['summary'], rec['mapping']
    head = [p for p in [cadence_note(rec, actual)] if p is not None]
    if not quality_block(rec):
        head.append(html.P(QUALITY_NEXT, style={'fontWeight': 600}))
    note = undeclared_text_note(summary, mapping.get('timezone'))
    if note:
        return html.Div([*head, _save_message(rec), wb.notice(UNDECLARED_TITLE, note, 'warning')])
    return html.Div([*head, _save_message(rec)]) if head else _save_message(rec)


def _save_message(rec):
    """2026-10 D1（W1 §5.4 (b)）：最後加化驗值與取值方式兩行（lab_lines）；某個化驗項目整欄沒有有效的化驗值時另加橘字。
    2026-11 D2（W1b §3.5 (c)）：這一版只能用在品質建模的資料版本不寫「再選既有模型檢查」（走不通）；上傳與 D1 的版本句子不變。"""
    summary, mapping = rec['summary'], rec['mapping']
    declared = summary.get('declared_invalid')
    if declared is None:
        next_text = '可往下查看時間曲線，或按「建品質模型（用化驗值）」。' if dw.quality_only(rec) else '可往下查看時間曲線，再選既有模型檢查。'
        return html.Div([wb.notice('資料版本已保存', next_text + '再次匯入相同內容與設定會沿用同一版本。'
                                   '這次未宣告儀表無效值代碼與量測極限。'), *lab_lines(rec), *empty_lab_notes(rec)])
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
    else:  # TF-2 (e)；九關更新 §3.4（檢視 D1）：逐個參數的代碼清單（60 個參數時佔滿一個畫面）收進「展開看每個參數的代碼」
        body = ['已記錄你的宣告；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。',
                html.Details([html.Summary(CODES_DETAIL), html.P(f'已記錄你宣告的{declared_text(mapping)}。')],
                             className='pg-help')]
    items = [wb.notice('資料版本已保存', body)]
    rows = max(1, int(summary.get('rows') or 1))
    for col, d in declared.items():
        share = (d['code'] + d['out_of_range']) / rows
        if share > .5:
            items.append(html.P(f'注意：{col} 有 {share:.0%} 的數值被標為無效，請確認代碼或量測極限有沒有填錯。',
                                style={'color': ORANGE, 'fontWeight': 600}))
    if suspected_columns(summary):
        items.append(wb.notice('注意：量測極限可能填成了規格界限', excursion_warning(summary, mapping), 'warning'))
    return html.Div(items + lab_lines(rec) + empty_lab_notes(rec))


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

    def each(i):  # A7：依種類（卡值、資料來源凍結）；純無效值照原字
        kinds = i.get('kinds') or {}
        if kinds.get('stuck'):
            return f"{i['source']} {i['windows']} 個時段（卡值 {kinds['stuck']} 筆）"
        if kinds.get('frozen_row'):
            return f"{i['source']} {i['windows']} 個時段（資料來源凍結）"
        return f"{i['source']} {i['windows']} 個時段、共 {i['rows']} 筆無效值"
    summary = '；'.join(each(i) for i in invalid.values())
    points = [p for p in result['points'] if p.get('invalid_inputs')]
    shown = [html.Li(f"{_local_clock(p['timestamp'], zone)}–{_local_clock(p['end_timestamp'], zone)[11:]}"
                     f"（{zone_display(zone) or 'UTC'}）：{reason_text(p)}") for p in points[:10]]
    if len(points) > 10:
        shown.append(html.Li(f'…另有 {len(points) - 10} 個'))
    out = [html.P(f"有 {result['unavailable_windows']} 個時段無法判讀（不算健康也不算告警）：{summary}。",
                  style={'color': ORANGE, 'fontWeight': 600}), html.Ul(shown, className='pg-help')]
    ratio = result.get('validity_ratio', 0) or 0
    if ratio > 0.2:  # A7：顯示門檻（不影響判斷）——匯出方式不同是試點最可能踩到的誤判
        from frontend import workbench as wb
        out.insert(0, wb.notice('大量時段因儀表卡值而無法判讀',
                                f'有 {ratio:.0%} 的時段因儀表卡值而無法判讀。卡值門檻來自模型建模用的正常資料；這份資料的取樣、'
                                '小數位數或壓縮方式和建模資料不同時，會大量誤判卡值。請確認兩者的匯出方式一樣，或到「監控設定 → '
                                '判斷規則設定」調大卡值倍數。', 'warning'))
    return out


def interrupted_notice(result):
    """持續告警被無法判讀時段打斷時醒目揭露（第四步 Q3；計數規則不改）。"""
    n = result.get('interrupted_by_unavailable')
    if not n:
        return None
    return wb.notice('有超標被無法判讀的時段打斷', f'有 {n} 個超標時段緊鄰「無法判讀」的時段。無法判讀的時段會把連續告警的計數歸零，'
                     '所以這些超標是否其實持續存在，系統無法判斷；請查看曲線，必要時處理儀表後重新匯入。', 'warning')


# ---------- 畫面流程定稿 G4（§6 B5-3、B5-5）：重讀欄位保留、同表頭帶入、下一步 ----------
ROLE_IDS = ('dm-time', 'dm-machine-col', 'dm-product-col', 'dm-mode-col', 'dm-campaign-col', 'dm-y-col', 'dm-features')
ROLE_KEYS = ('timestamp', 'machine_column', 'product_column', 'mode_column', 'campaign_column', 'lab', 'features')  # D1：第 6 格＝化驗值欄（多選）
PREFILL_CONFIRM_LABEL = '我已逐欄核對帶入的欄位角色、參數、單位與無效值代碼'
PREFILL_DETAIL = ('這份檔案的欄位名稱與順序，和這份已保存的資料版本完全相同，所以帶入了它的：時間、機台、產品、操作模式、'
                  '生產段欄位的選擇，化驗值欄位與各化驗值欄的設定（項目名稱、單位、規格上下限、無效值代碼、描述），選了哪些'
                  '製程參數，各參數的單位、儀表無效值代碼與點位描述，以及取值方式與時間標記。沒有帶入、請自己確認：資料版本'
                  '名稱、原始時間的時區、預期取樣間隔、整份資料的固定機台與產品、無模式欄位時的模式、量測下限與上限、取值方式的'
                  '確認勾選。逐欄核對後，勾選保存按鈕上方的「' + PREFILL_CONFIRM_LABEL + '」才能保存；再讀一次欄位時，只要帶入的'
                  '參數還在，這段提醒與勾選框都會留著。')
NEXT_TARGETS = {'check': 'dm-check-next', 'candidate': 'cw-next', 'validate': 'rv-next'}
NEXT_HINTS = {  # 按下時「已嘗試帶入」，不宣稱一定選上（之後使用者可能換掉，或選項裡找不到）——請使用者先核對
    ('check', 'save'): '接續剛保存的資料。按下時已把上方「選擇資料版本」設成剛保存的那份，請先核對選到的是不是它。'
                       '接著在下方選「已保存的連續模型版本」，核對參數對應、單位與取樣設定，填核對依據並勾選後按「用所選模型檢查」。',
    ('candidate', 'check'): '接續剛完成的檢查。按下時已把上方「選擇資料版本」設成剛檢查的資料，並讓下方「這份資料的原模型'
                            '檢查報告」選那份報告；請先核對兩處選到的是不是它們（報告欄空著時請自己選）。確認後按「帶入建議時間」。',
    ('validate', 'check'): '接續剛完成的檢查。按下時已把「要驗證的模型來源」設成那份檢查報告（保留原模型）、「本次驗證資料」'
                           '設成剛檢查的資料版本；選項裡找不到時不會更改，請先核對兩處選到的是不是它們。再確認時間範圍與參數'
                           '對應，填核對依據並勾選後按「執行工程驗證並保存」。',
    ('validate', 'compare'): '接續剛完成的比較。按下時已把「要驗證的模型來源」設成這個候選、「本次驗證資料」設成它建立時用的'
                             '資料版本；選項裡找不到時不會更改，請先核對兩處選到的是不是它們。再確認時間範圍與參數對應，'
                             '填核對依據並勾選後按「執行工程驗證並保存」。',
}


def codes_text(values):
    """已保存的無效值代碼（數字是 float、文字是 str）→ 單位表「儀表無效值代碼」那一格的寫法（與 split_codes 可以來回）。
    沒宣告 → ''（**不是**預設代碼：上次刻意刪掉預設代碼的參數，帶入後也要是空的）。"""
    return '、'.join(v if isinstance(v, str) else number_text(v) for v in values or [])


def prefill_source(records, header):
    """新檔表頭與哪一份已存資料版本**完全相同**（§6 B5-3）：欄名與順序都相同才算。records＝DataWorkspace.snapshots()
    （新的在前），回最新一份相符的紀錄；沒有 → None。本批之前保存的資料版本沒有記表頭（沒有 'header' 鍵），永遠不相符。"""
    header = list(header or [])
    if not header:
        return None
    return next((r for r in records or [] if r.get('header') == header), None)


def column_choices(parsed, current, records, previous=None):
    """讀完欄位後各角色選單要選什麼、帶入提醒怎麼處理（§6 B5-3；純函式，columns callback 的本體）。

    parsed＝dm-parsed（不可為 None）；current＝ROLE_IDS 各選單目前的值（同順序）；records＝DataWorkspace.snapshots()；
    previous＝畫面上現有的帶入（dm-prefill）。回 (values, prefill)：values 與 ROLE_IDS 同順序；prefill＝新的帶入來源
    （dict）、沿用的 previous（**同一個物件**；columns 據此讓四個帶入輸出不動）或 None（收起提醒）。
    1. 檔案上傳（有 upload_id、不是 API 試抓），而且目前選的製程參數在新欄位清單裡**一個都沒有**（含還沒選），
       而且有一份已存資料版本的表頭與這次完全相同 → 帶入最新那一份的欄位角色與製程參數；單位與代碼放在 prefill，
       由 units_table 帶入單位表。
    2. 其他情況 → 保留目前選擇中仍在新欄位清單裡的（交集，不再一律清空）；時間、機台、產品沒有可保留的值時，
       照原本規則依欄名自動挑。這時畫面上已有帶入（previous），而且保留下來的製程參數裡還有帶入的參數 → 沿用 previous
       （帶入的單位與代碼還在單位表裡，「要勾核對才能保存」不能因為重讀而消失）；帶入的參數一個都不在了 → None。
    2026-10 D1（W1 §5.4 (b)）：第 6 格（化驗值欄位）比照製程參數是清單：帶入時取來源 mapping 的 lab（來源的 y_column 不論
    新舊都**不帶**成化驗值欄：舊語意的品質欄沒有單位、規格）；不帶入時保留交集。prefill 只在來源有值時多 descriptions、
    lab、value_kind、time_stamp_at；來源是 D1 之前的版本（沒有 schema_version）而且有 y_column 時另多 legacy_y_column（只給
    prefill_note 的提醒句用）；**不帶**任何確認（取值方式與化驗值欄的確認要匯入者對這一份檔自己勾）。"""
    names = list(parsed.get('columns') or [])
    current = list(current) + [None] * (len(ROLE_IDS) - len(current))
    kept_features = [c for c in (current[6] or []) if c in names]
    source = None
    # 2026-11 D2（W1b §3.5 (c)）：資料夾匯入也能「表頭完全相同就帶入」（比對用參考表頭）
    if (parsed.get('upload_id') or parsed.get('folder')) and not parsed.get('api') and not kept_features:
        source = prefill_source(records, names)
    if source is not None:
        mapping = source.get('mapping') or {}
        features = [c for c in mapping.get('features') or [] if c in names]
        lab = {c: d for c, d in (mapping.get('lab') or {}).items() if c in names}
        values = [mapping.get(k) if mapping.get(k) in names else None for k in ROLE_KEYS[:5]] + [list(lab) or None, features]
        units, codes = mapping.get('units') or {}, mapping.get('invalid_codes') or {}
        prefill = dict(snapshot_id=source['id'], title=source.get('title') or '',
                       units={c: str(units.get(c) or '') for c in features},
                       codes={c: codes_text(codes.get(c)) for c in features})
        descriptions = {c: d for c, d in (mapping.get('descriptions') or {}).items() if c in features}
        if descriptions:
            prefill['descriptions'] = descriptions
        if lab:
            prefill['lab'] = {c: dict(item=d.get('item') or c, unit=d.get('unit') or '',
                                      spec_low='' if d.get('spec_low') is None else number_text(d['spec_low']),
                                      spec_high='' if d.get('spec_high') is None else number_text(d['spec_high']),
                                      codes=codes_text(d.get('invalid_codes')), description=d.get('description') or '')
                              for c, d in lab.items()}
        for key in ('value_kind', 'time_stamp_at'):
            if mapping.get(key):
                prefill[key] = mapping[key]
        if source.get('schema_version', 1) == 1 and mapping.get('y_column'):  # D1 修正回合：D1 之前的版本選過品質量測欄
            prefill['legacy_y_column'] = mapping['y_column']
        return values, prefill
    pick = lambda choices: next((c for c in names if c.lower() in choices), None)  # 與原本 columns 的規則相同
    auto = [pick(['time', 'timestamp', '時間']), pick(['machine', 'machine_id']), pick(['product', 'grade_label'])]
    kept_lab = [c for c in _columns_list(current[5]) if c in names] or None  # 舊瀏覽器狀態可能還是字串
    values = [current[i] if current[i] in names else (auto[i] if i < 3 else None) for i in range(5)] + [kept_lab, kept_features]
    carried = set((previous or {}).get('units') or {})
    return values, (previous if previous and carried & set(kept_features) else None)


def prefill_note(prefill):
    """帶入時的橘字提醒（§6 B5-3）；沒有帶入 → ''。D1 修正回合：來源是 D1 之前的版本、而且選過品質量測欄（y_column）時，
    多一句講明它沒有帶成化驗值欄（舊語意的品質欄沒有單位、規格），要用化驗值得自己選。"""
    if not prefill:
        return ''
    legacy = prefill.get('legacy_y_column')
    return html.Div([html.P(f"已從「{prefill['title']}」帶入欄位設定，請逐欄核對。", style={'color': ORANGE, 'fontWeight': 600}),
                     html.P(PREFILL_DETAIL, className='pg-help'),
                     html.P(f'舊版本選的品質量測欄「{legacy}」沒有帶成化驗值欄；要用化驗值，請在「化驗值欄位」自己選。',
                            className='pg-help') if legacy else None])


def prefill_unconfirmed(prefill, confirm, button='保存資料版本'):
    """帶入的設定還沒勾核對 → 擋下保存的說明文字；不必擋 → None（§6 B5-3，P0-11 Q1「由匯入者核對」）。
    「保存資料版本」（save_snapshot）與「存 API 設定並抓成資料版本」（api_sources 的 save）共用：兩個出口存的是同一份
    畫面上的欄位設定。button＝要再按的那顆按鈕的文字。"""
    if not prefill or 'confirmed' in (confirm or []):
        return None
    return (f"這次的欄位設定是從「{prefill.get('title') or '已保存的資料版本'}」帶入的。請逐欄核對欄位角色、製程參數、單位與"
            f"無效值代碼，勾選「{PREFILL_CONFIRM_LABEL}」後再按一次「{button}」。本次未保存。")


def _extreme_text(v, k):
    """原檔最小（k＝0）／最大（k＝2）的字。上傳 4 格；資料夾匯入 6 格，另寫是哪個檔（2026-11 D2，W1b §3.5 (c)）。"""
    if not v:
        return '—'
    return f'{number_text(v[k])}（{v[4 + k // 2]} 第 {v[k + 1]} 列）' if len(v) == 6 else f'{number_text(v[k])}（第 {v[k + 1]} 列）'


def units_table(features, old, parsed=None, prefill=None):
    """單位表（units callback 的本體；純函式）。同名參數保留已填的單位、代碼、上下限（原本行為）；沒填過、而且這次是
    帶入的參數 → 單位與代碼取帶入來源（上下限不帶）；其餘 → 單位空白、代碼預設 DEFAULT_CODES_TEXT（原本行為）。
    原檔最小／最大一律依這次的 parsed 重算。（名稱刻意不叫 unit_rows：save_snapshot 的參數已叫 unit_rows。）
    2026-10 D1：每列多「點位描述」description：已填的保留；沒填過而且是帶入的參數 → 帶入來源的描述；其餘空白。"""
    previous = {r['source']: r for r in old or []}
    extremes = (parsed or {}).get('raw_range') or {}
    carried = prefill or {}

    def extreme(column, k):
        return _extreme_text(extremes.get(column), k)
    rows = []
    for c in features or []:
        if c in previous:
            p = previous[c]
            unit, codes, low, high = p.get('unit', ''), p.get('codes', DEFAULT_CODES_TEXT), p.get('low', ''), p.get('high', '')
            description = p.get('description', '')
        elif c in (carried.get('units') or {}):
            unit, codes, low, high = carried['units'][c], (carried.get('codes') or {}).get(c, ''), '', ''
            description = (carried.get('descriptions') or {}).get(c, '')
        else:
            unit, codes, low, high, description = '', DEFAULT_CODES_TEXT, '', '', ''
        rows.append(dict(source=c, unit=unit, codes=codes, raw_min=extreme(c, 0), raw_max=extreme(c, 2), low=low, high=high,
                         description=description))
    return rows


# ---------- 2026-10 D1（施工圖 W1 §5.4）：化驗值欄位與化驗值設定表、取值方式、點位描述 ----------
# 畫面字照 W1 寫「化驗值」（使用者 2026-10-31 裁決）；程式識別字與存檔的鍵照 W1（lab…）。
# VALUE_KIND_HELP 與 W1 §5.4 (a) 2 差兩處：W1 的「試用實測」改成「真實資料實測」——畫面字串不得出現「試用」（主代理裁定，
# tests/test_unverified_activation.py::test_closeout_1_screens_never_say_trial_activation 鎖住）；數字出處 report.md:330、:636。
# 第二處（2026-11 AF7 修正回合 1，主代理採用）：「之後監控、審查用的資料」改成「之後監控、驗證用的資料」——指的是用已存模型驗證其他
# 資料那一頁，畫面上那一頁叫「驗證」（tests/test_data_workspace_lab_ui.py T-W1-12 鎖住）。
VALUE_KIND_HELP = ('這裡講的是製程參數每一列的數值怎麼從 PI 取出來（化驗值欄不受影響）。建模用的資料，和之後監控、驗證用的'
                   '資料，取值方式與時間標記必須一樣；不一樣時，同一段期間可能整段誤報（真實資料實測：同一個模型，評平均值時 73 段'
                   '裡 0 段告警，評當時值時 73 段裡 72 段告警）。用轉檔工具從密集的原始值轉的檔：預設的 --agg mean（區間平均、'
                   '標區間起點）選「時間加權平均」「區間起點」；--agg interp（格點當時的內插值）選「當時內插值」；來源本來就是'
                   '固定間隔的計算值時，--agg 不起作用，照 PI 匯出設定選。不確定請問 PI 管理者或看匯出設定。沒有勾確認也能保存，'
                   '但之後比對時會寫「未確認」。')
VALUE_KIND_OPTIONS = [{'label': '時間加權平均（PI「計算值」的平均；建議）', 'value': 'time_weighted_average'},
                      {'label': '當時內插值（PI「取樣值」）', 'value': 'interpolated'},
                      {'label': '前一筆值（每個時間點取當時最後一筆紀錄，不內插；也稱快照）', 'value': 'snapshot'}]
TIME_STAMP_OPTIONS = [{'label': '區間起點（例如 08:00 代表 08:00～08:10 的平均；建議）', 'value': 'start'},
                      {'label': '區間終點（08:10 代表 08:00～08:10 的平均）', 'value': 'end'}]
TIME_STAMP_NOTE = '當時值（內插值、前一筆值）沒有區間，不用選起點或終點。'
VALUE_KIND_CONFIRM_LABEL = '我已對照 PI 匯出設定，確認上面的取值方式與時間標記'
LAB_HELP = ('要建品質模型時，一定要在這裡選化驗值欄位。選出實驗室化驗值的欄位，例如 Y1、Y2，可以選多欄。系統把這一欄「有值的'
            '那一列」當成一筆化驗：化驗時間就是那一列的時間（精度只到每列的間隔，例如 10 分鐘），空白的列不算，不內插、也不補值。'
            '化驗值不會當成製程參數，也不會影響連續監控的燈號。從 API 取得的資料這一版不保存化驗值。')
LAB_TABLE_HELP = ('每個化驗值欄要填：化驗項目名稱（預設是欄名，之後建品質模型時用這個名字）、單位（必填，無因次填 unitless）、'
                  '規格上下限（選填；這是品質規格，不是儀表量程，超出規格的化驗值照樣保存）、無效值代碼（化驗系統或 PI 寫入的'
                  f'固定數字或文字，例如 -9999；預設帶入 {DEFAULT_CODES_TEXT}，不適用請刪掉；沒有化驗的列請留空白，不要填代碼）、'
                  '點位描述（選填）。「有值的列」是這一欄在這份檔裡不是空白的列數：一般化驗一天只有幾筆，遠多於這個數就要小心。')
LAB_COLUMNS = [{'name': '化驗值欄（原檔）', 'id': 'source', 'editable': False},
               {'name': '化驗項目名稱', 'id': 'item', 'editable': True},
               {'name': '單位（必填）', 'id': 'unit', 'editable': True},
               {'name': '規格下限（選填）', 'id': 'spec_low', 'editable': True},
               {'name': '規格上限（選填）', 'id': 'spec_high', 'editable': True},
               {'name': '無效值代碼（可填多個，用「、」分開）', 'id': 'codes', 'editable': True},
               {'name': '有值的列', 'id': 'filled', 'editable': False},
               {'name': '原檔最小（列）', 'id': 'raw_min', 'editable': False},
               {'name': '原檔最大（列）', 'id': 'raw_max', 'editable': False},
               {'name': '點位描述（選填）', 'id': 'description', 'editable': True}]


def _columns_list(columns):
    """選單的值 → 欄名清單（舊瀏覽器狀態可能還是單選的字串；None、空的 → []）。"""
    return [columns] if isinstance(columns, str) else list(columns or [])


def filled_counts(frame):
    """{欄: 不是空白的格數}（空白＝None、NaN、空字串、只有空白；與 normalize_lab 的空白規則相同）。parse_file 呼叫。"""
    arr = frame.to_numpy(dtype=object)
    return {c: int(sum(1 for v in arr[:, j] if not _blank(v))) for j, c in enumerate(frame.columns)}


def lab_table(columns, old, parsed=None, prefill=None):
    """化驗值設定表（lab_settings callback 的本體；純函式，比照 units_table）。同名欄保留已填的設定；沒填過、而且是帶入的欄
    → 取帶入來源的設定；其餘 → 項目名稱＝欄名、單位空白、代碼預設 DEFAULT_CODES_TEXT。「有值的列」與原檔最小／最大一律依
    這次的 parsed 重算（沒有，例如 API 試抓 → 「—」）。"""
    previous = {r['source']: r for r in old or []}
    carried = (prefill or {}).get('lab') or {}
    extremes = (parsed or {}).get('raw_range') or {}
    filled, total = (parsed or {}).get('raw_filled'), (parsed or {}).get('raw_rows')

    def extreme(column, k):
        return _extreme_text(extremes.get(column), k)
    rows = []
    for c in _columns_list(columns):
        base = previous.get(c) or carried.get(c) or dict(item=c, unit='', spec_low='', spec_high='', codes=DEFAULT_CODES_TEXT,
                                                         description='')
        n = (filled or {}).get(c)
        rows.append(dict(source=c, item=base.get('item', c), unit=base.get('unit', ''), spec_low=base.get('spec_low', ''),
                         spec_high=base.get('spec_high', ''), codes=base.get('codes', DEFAULT_CODES_TEXT),
                         filled=f'{int(n):,}／{int(total):,}' if n is not None and total is not None else '—',
                         raw_min=extreme(c, 0), raw_max=extreme(c, 2), description=base.get('description', '')))
    return rows


def lab_fields(columns, rows):
    """選的化驗值欄＋化驗值設定表 → 後端的 lab 宣告（純函式）。字串原樣交後端驗證（只有一套口徑）；沒選 → {}。"""
    columns = _columns_list(columns)
    if not columns:
        return {}
    by = {r.get('source'): r for r in rows or []}
    lab = {}
    for c in columns:
        r = by.get(c)
        if r is None:
            raise ValueError(f'化驗值欄「{c}」還沒有出現在下方的化驗值設定表，請等表格更新後再保存。')
        lab[c] = dict(item=r.get('item'), unit=r.get('unit'), spec_low=r.get('spec_low'), spec_high=r.get('spec_high'),
                      invalid_codes=split_codes(r.get('codes')), description=r.get('description'))
    return {'lab': lab}


def description_fields(unit_rows):
    """單位表的點位描述 → 後端的 descriptions（有填的才放；全空 → {}）。"""
    descriptions = {r['source']: r.get('description') for r in unit_rows or [] if str(r.get('description') or '').strip()}
    return {'descriptions': descriptions} if descriptions else {}


def value_kind_fields(kind, stamp, confirm):
    """取值方式三格 → 後端的 value_kind、time_stamp_at（只有時間加權平均才送）、value_kind_confirmed；沒選 → {}。"""
    if not kind:
        return {}
    return {'value_kind': kind, 'time_stamp_at': stamp if kind == 'time_weighted_average' else None,
            'value_kind_confirmed': 'confirmed' in (confirm or [])}


def lab_text(rec):
    """資料版本存了哪些化驗值（W1 §5.4 (b)；資訊行與保存訊息共用）。"""
    mapping, summary = rec.get('mapping') or {}, rec.get('summary') or {}
    lab = summary.get('lab') or {}
    if rec.get('schema_version', 1) == 1:  # D1 之前存的 v1
        text = legacy_lab_text(rec)
    elif not lab:
        text = '化驗值：這份資料版本保存時沒有選化驗值欄位。'
    else:
        invalid = [f"{item}另有 {d['invalid']:,} 筆是無效值代碼（{'、'.join(f'{c} {n:,} 筆' for c, n in d['codes'].items())}）"
                   for item, d in lab.items() if d['invalid']]
        text = ('化驗值：' + '、'.join(f"{item}（{d['unit']}）{d['samples']:,} 筆" for item, d in lab.items())
                + (('；' + '；'.join(invalid) + '，保存了時間、沒有數值') if invalid else '') + '。')
        every = summary.get('sample_seconds') or mapping.get('sample_seconds')
        text += f'化驗時間是那一列的時間，只精確到每列的間隔（{float(every):g} 秒）。'
        text += ''.join(f"{item}有 {d['nonfinite_text']:,} 格寫 nan／inf，當成沒有化驗。" for item, d in lab.items()
                        if d.get('nonfinite_text'))
        confirmed = (rec.get('lab_confirmation') or {}).get('columns')
        if confirmed:
            text += f"保存時 {'、'.join(confirmed)} 看起來不是一筆一筆的化驗，匯入者確認照存。"
    if mapping.get('y_column'):  # v1、v2 都可能有（舊的 API 或檔案資料來源設定帶過來的）
        text += f"保存時選的品質量測欄「{mapping['y_column']}」只檢查了欄位存在，數值沒有保存。"
    return text


def value_kind_text(mapping):
    """資料版本記的取值方式（W1 §5.4 (b)；資訊行與保存訊息共用）。"""
    kind = value_kind_of(mapping)
    if kind is None:
        return '取值方式：未記錄（這份資料版本保存時沒有記錄取值方式）。'
    name = VALUE_KINDS.get(kind['kind'], kind['kind'])
    if kind['stamp']:
        name += f"，時間標在{TIME_STAMP_AT.get(kind['stamp'], kind['stamp'])}"
    who = ('匯入者已確認' if kind['confirmed'] else
           '匯入者沒有勾確認，之後比對時會寫「未確認」；之後勾確認再存，會成為另一個資料版本')
    return f'取值方式：{name}（{who}）。'


def lab_lines(rec):
    """保存訊息與「② 查看已保存的資料」資訊最後加的兩行：存了哪些化驗值、取值方式。"""
    return [html.P(lab_text(rec)), html.P(value_kind_text(rec.get('mapping') or {}))]


def empty_lab_notes(rec):
    """保存訊息的橘字（審查 B #17）：某個化驗項目整欄沒有任何有效的化驗值（使用者會以為存了化驗值）。"""
    return [html.P(f"注意：化驗值欄「{d['column']}」整欄沒有任何有效的化驗值，這份資料版本沒有 {item} 的化驗。請確認選對了欄位，"
                   '或這段期間本來就沒有化驗。', style={'color': ORANGE, 'fontWeight': 600})
            for item, d in ((rec.get('summary') or {}).get('lab') or {}).items() if not d.get('samples')]


def section_styles(action):
    """「接下來要做什麼？」選了哪一項 →（③ 用既有模型檢查 dm-existing、已保存的檢查報告 dm-existing-reports、
    候選區 cw-panel）的 style。choose_action 與 next_step 共用同一份規則（下一步要在同一次回應裡讓區塊顯示，捲動才看得到）。"""
    hidden = {'display': 'none'}
    if action == 'validate':
        return hidden, hidden, hidden
    return (hidden, hidden, {}) if action == 'candidate' else ({}, {}, hidden)


# TF-2 (e)：dcc.Upload 超過 max_size 時瀏覽器端直接丟掉、不觸發 callback，畫面沒有任何反應；只能事先講
UPLOAD_LIMIT_NOTE = (f'檔案超過 {MAX_BYTES // (1024 * 1024)} MB 時不會有任何反應：請切成較短期間或加大取樣間隔；'
                     '.xlsx 約比 CSV 小三成。')

# A4b N15：「用所選模型檢查」的核對勾選框原文（沒勾時的提示引用同一句）
CONFIRM_LABEL = '已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點'
# A4b N6：檢查算的時候按鈕下方的提示（出處：檢查點 1 實測 114～216 秒，checkpoints/A4_result.md §6）
EVAL_BUSY_TEXT = '正在用所選模型檢查這份資料；2.8 萬～10 萬列的檔約要 2～4 分鐘，算完結果會出現在這裡。'


def confirm_missing_text(actor, note):
    """A4b N15：沒勾「已核對…」時的提示。改了機台、產品、參數對應或單位、取樣間隔、視窗起算時間（reset_confirmation），
    或換了模型／資料版本（model_mapping 輸出 dm-confirm＝[]），勾選會被清掉（刻意的）；原本只說「請填姓名與依據」，
    人會以為漏的是姓名。姓名或依據也沒填時一起講。欄位名照畫面標籤（「視窗起算時間（含時區）」等）。"""
    need = '請填核對人姓名／工號與核對依據，並勾選' if not str(actor or '').strip() or not str(note or '').strip() else '請勾選'
    return (f'{need}「{CONFIRM_LABEL}」，再按「用所選模型檢查」。改過機台、產品、參數對應或單位、取樣間隔、視窗起算時間，'
            '或換了模型／資料版本之後，這個勾選會自動清掉，要重新勾選。')


# ---------- 2026-11 D2（施工圖 W1b §3.5）：從本機資料夾匯入、同表頭多檔併成一個資料版本 ----------
FOLDER_HELP = ('從這台電腦的資料夾直接讀 CSV（不經瀏覽器上傳，所以沒有 10 MB 的限制）。資料夾裡符合「檔名規則」的檔會依時間接成一個資料版本：每個檔的'
               '欄名要相同（只差欄的順序時照欄名對齊），用同一組表頭列、編碼與分隔符；同一台機台兩個檔的時間重疊時，重疊那一段內容一模一樣的自動只留一份，'
               '不一樣的要你在檔案清單下面選用哪一份（系統不猜），檔與檔之間沒有資料的空檔照實寫出來、不補值。轉檔工具的寬表在 converted 資料夾，檔名規則用'
               '預設的 wide_*.csv。這一版只收 CSV，一次最多 200 個檔、合計 100 萬列；合併的資料版本這一版只能用來建品質模型與驗證（連續監控請用「上傳檔案」'
               '匯入單一檔）。原始檔會封存一份在資料工作區。按「列出檔案並讀取欄位」之後，下面「確認資料的意義」的下拉才有選項。')
OVERLAP_HELP = ('列出檔案之後，檔案清單如果寫「重疊」，先選好時間欄位、時區與機台，再按「比對重疊的內容」：內容相同的保存時自動只留一份；內容不同的，要在下面每一處'
                '選「重疊這段用哪一份」（沒有預設），選完才能保存。也可以直接按保存：系統會先比對，內容相同的不用選，內容不同又沒選時馬上擋下。')
# 使用者 2026-11-06 回報：下拉都是空的，「根本無法設定」。三種來源都會看到
READ_FIRST_HELP = ('下面的下拉（時間欄位、機台欄位、操作模式欄位、製程參數…）要先讀到資料才有選項：上傳檔案按「讀取欄位與預覽」；從本機資料夾匯入按「列出檔案並讀取'
                   '欄位」；從 API 取得按「試抓並讀取欄位」。還沒讀之前是空的，不是壞掉。')
QUALITY_ONLY_HINT = ('這份資料版本{why}，這一版只能建品質模型：請按下面的「建品質模型（用化驗值）」。連續監控請用「上傳檔案」匯入單一檔（10 MB、10 萬列以內）。')


def folder_root_text(workspace, environ=None):
    """畫面上「可以讀的資料夾」那一行 → (字, 橘字嗎)；字照 W1b §3.1 (c) 的表。不丟例外（Python 3.10 上 junction 迴圈的 resolve() 丟 RuntimeError）。"""
    try:
        root, is_default = dw.import_root_path(workspace, environ)
        return dw.root_text(root, is_default, raw=dw._given_root(environ))
    except (ValueError, OSError, RuntimeError) as exc:
        return str(exc), True


def layout():
    return html.Div([
        dcc.Store(id='dm-upload-id'), dcc.Store(id='dm-parsed'), dcc.Store(id='dm-refresh'),
        dcc.Store(id='dm-model-info'), dcc.Download(id='dm-download'),
        dcc.Store(id='dm-prefill'), dcc.Store(id='dm-last-report'), dcc.Store(id='dm-last-candidate'),  # G4 §6 B5-3／B5-4（只存在這個分頁的記憶體）
        wb.notice('換資料：檢查 → 視需要建立候選 → 驗證與選擇使用版本', '匯入與檢查不會重訓或自動啟用。完成工程驗證並預覽確認後，才會切換首頁的離線回播資料與模型。'),
        html.P('這一頁做連續監控用的資料檢查、候選建模、工程驗證與回退，只看製程參數。匯入時選的化驗值會一起保存成化驗表，'
               '給之後的「建品質模型」用；這一頁不拿化驗值評分，也不判定產品是否合格。', className='pg-help'),  # D1（W1 §5.4 (a)）
        html.Div(id='dm-catalog-message', role='status'),
        html.Details([html.Summary('① 加入另一份資料'),
            html.Fieldset([
                # 2026-10 P1-M7（監控設計 §5.3）：資料從哪裡來——上傳檔案，或從 API 取得（抓回後走同一套確認與保存）
                dcc.RadioItems(id='dm-source-kind', value='file', inline=True, className='cw-action-choice', options=[
                    dict(label='上傳檔案（Excel／CSV）', value='file'),
                    dict(label='從本機資料夾匯入（CSV，多個檔併成一份）', value='folder'),
                    dict(label='從 API 取得', value='api')]),
                html.Div([
                    dcc.Upload(id='dm-upload', children=html.Div(['拖曳 CSV／XLSX 到此，或 ', html.Strong('選擇檔案')]),
                               multiple=False, max_size=MAX_BYTES, accept='.csv,.xlsx', className='dm-upload'),
                    html.P(UPLOAD_LIMIT_NOTE, className='pg-help'),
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
                # 2026-11 D2（W1b §3.5 (a)）：從本機資料夾匯入（在 dm-import-fields 裡面，匯入那一區停用時一起停用）
                html.Div([
                    html.P(FOLDER_HELP, className='pg-help'),
                    html.P(id='dm-folder-root', className='pg-help'),  # 字由 folder_root callback 填：layout() 只在 import 時跑一次、也拿不到 data_dir
                    html.Div([
                        _field('資料夾（在上面那個資料夾底下）', dcc.Input(id='dm-folder-path', type='text',
                                                               placeholder='例如 D:\\HI_trial\\pi\\L1\\converted')),
                        _field('檔名規則', dcc.Input(id='dm-folder-pattern', type='text', value=dw.FOLDER_PATTERN),
                               '只能是檔名，可用 * 與 ?；預設 wide_*.csv＝轉檔工具的寬表（同一個資料夾的 tag_list.csv 不會被挑到）；'
                               '不能含路徑或「..」。'),
                        _field('表頭所在列', dcc.Input(id='dm-folder-header', type='number', value=1, min=1, max=50, step=1)),
                        _field('CSV 編碼', _select('dm-folder-encoding', ['utf-8-sig', 'big5', 'cp950'], value='utf-8-sig', clearable=False)),
                        _field('CSV 分隔符', _select('dm-folder-delimiter', [{'label': '逗號', 'value': ','}, {'label': '分號', 'value': ';'},
                                                                         {'label': 'Tab', 'value': '\t'}], value=',', clearable=False)),
                    ], className='dm-grid'),
                    wb.button('列出檔案並讀取欄位', 'dm-folder-scan', primary=True),
                    html.Div(id='dm-folder-files'),
                    # 重疊的比對與選擇；按鈕固定在這裡（不跟著清單重畫），選擇是動態產生的 RadioItems
                    html.P(OVERLAP_HELP, className='pg-help'),
                    wb.button('比對重疊的內容', 'dm-folder-compare'),
                    html.Div(id='dm-folder-choices'),
                ], id='dm-folder-box', style={'display': 'none'}),
                api.layout(),
                html.Div(id='dm-parse-message', role='status'),
                html.Div(id='dm-preview'),
                html.H3('確認資料的意義'),
                html.P(READ_FIRST_HELP, className='pg-help'),
                html.Div(id='dm-prefill-note', role='status'),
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
                # 2026-10 D1（W1 §5.4 (a)）：製程參數的取值方式（「從 API 取得」時收起，api_sources.choose_kind）
                html.Div([
                    html.H4('這份資料怎麼取值（看 PI 匯出設定）'),
                    html.P(VALUE_KIND_HELP, className='pg-help'),
                    _field('取值方式', dcc.RadioItems(id='dm-value-kind', value='time_weighted_average',
                                                   options=VALUE_KIND_OPTIONS)),
                    _field('時間標在哪裡', dcc.RadioItems(id='dm-time-stamp-at', value='start', options=TIME_STAMP_OPTIONS)),
                    html.Small(id='dm-time-stamp-note', className='pg-help'),
                    dcc.Checklist(id='dm-value-kind-confirm', options=[{'label': VALUE_KIND_CONFIRM_LABEL, 'value': 'confirmed'}],
                                  value=[]),
                ], id='dm-value-kind-box'),
                # 段落名不改（被 data_workspace._CAMPAIGN_OPTIONAL 的出路句引用）；D1 起預設打開
                html.Details([html.Summary('生產段與檢驗欄位（選填）'), html.Div([
                    _field('生產段／campaign 欄位', _select('dm-campaign-col', placeholder='未提供時仍依產品與缺口切段')),
                    _field('化驗值欄位（品質量測，可多選）', _select('dm-y-col', multi=True,
                                                             placeholder='例如 Y1、Y2；沒有化驗值就留空')),
                ], className='dm-grid'),
                    html.P(LAB_HELP, className='pg-help'),
                    html.P(LAB_TABLE_HELP, className='pg-help'),
                    _table('dm-lab', LAB_COLUMNS, editable=True)], open=True),
                _field('製程參數 X', _select('dm-features', multi=True, placeholder='選擇要保存的製程參數'),
                       '不要選時間、識別碼或化驗值；缺值會保留並標示無法判讀。'),
                html.P('填寫各參數的實際單位。只有無因次資料才填 unitless。點位描述選填，例如「反應器 R-101 出口溫度」；這一版先保存，'
                       '之後建品質模型的畫面會顯示在參數名旁邊。', className='pg-help'),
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
                                    {'name': '量測上限（儀表量程）', 'id': 'high', 'editable': True},
                                    {'name': '點位描述（選填）', 'id': 'description', 'editable': True}], editable=True),
                html.Div([dcc.Checklist(id='dm-range-confirm', options=[{'label': '我確認這是儀表量程，不是規格界限',
                                                                         'value': 'confirmed'}], value=[])],
                         id='dm-range-confirm-box', style={'display': 'none'}),
                # D1（W1 §5.4 (a) 5）：化驗值欄的確認框也在保存按鈕上方（擋下保存的訊息叫人勾「保存按鈕上方的…」）
                html.Div([dcc.Checklist(id='dm-lab-confirm', options=[{'label': LAB_CONFIRM_LABEL, 'value': 'confirmed'}],
                                        value=[])], id='dm-lab-confirm-box', style={'display': 'none'}),
                html.Div([dcc.Checklist(id='dm-prefill-confirm', options=[{'label': PREFILL_CONFIRM_LABEL, 'value': 'confirmed'}],
                                        value=[])], id='dm-prefill-box', style={'display': 'none'}),
                wb.button('保存資料版本', 'dm-save', primary=True),
                wb.button('存 API 設定並抓成資料版本', 'dm-api-save', primary=True),
                wb.button('合併並保存成一個資料版本', 'dm-folder-save', primary=True),  # 顯示與否由 api_sources.choose_kind 管
                html.Div(id='dm-save-message', role='status'),
            ], id='dm-import-fields', className='dm-fieldset')], id='dm-import-section', open=True, className='dm-section'),
        html.Section([
            html.H2('② 查看已保存的資料'),
            _field('選擇資料版本', _select('dm-snapshot', placeholder='保存後會自動選取，也可重開歷史版本')),
            html.Div(id='dm-snapshot-info'),
            # 2026-10 P1-7（監控設計 §5.3）：還沒有模型的新產線，直接用這份資料走建模精靈（預先選好這份資料版本）
            # P1-M4 收尾：還沒選資料版本時按鈕停用並明講（原本按了沒反應）；選了才能按（build_first_state）
            # 2026-11 AF3（設計 §2.1 審查 B N2）：兩顆按鈕寫清楚用途——連續監控只看製程參數；品質模型用化驗值
            html.Div([html.Button(BUILD_FIRST_LABEL, id='dm-build-first', n_clicks=0, className='pg-button',
                                  disabled=True),
                      html.Span('請先選擇資料版本（上方「選擇資料版本」）。', id='dm-build-first-hint',
                                className='pg-help', style={'marginLeft': '8px'}),
                      html.P('還沒有模型的新產線，用這份資料選一段正常期間建立第一個模型。已經有模型的產線，請用'
                             '「用原模型檢查」或「建立候選」。自家資料沒有標準答案：建好的模型會存成待啟用，抓不抓得到偏移'
                             '目前無法驗證。', className='pg-help')], style={'margin': '6px 0'}),
            html.Div([html.Button(BUILD_QUALITY_LABEL, id='dm-build-quality', n_clicks=0, className='pg-button',
                                  disabled=True),
                      html.Span('請先選擇資料版本（上方「選擇資料版本」）。', id='dm-build-quality-hint',
                                className='pg-help', style={'marginLeft': '8px'}),
                      html.P('用這份資料的化驗值與製程參數建品質預測模型：每一筆例行化驗值配它之前一段製程資料當一批。'
                             '按了會到「訓練批次品質模型 · 逐步設定」第①關，並選好這份資料版本。', className='pg-help')],
                     style={'margin': '6px 0'}),
            _field('要看的參數', _select('dm-curve-param', placeholder='選擇曲線')),
            html.P('曲線依資料時間顯示；長序列僅圖形降採樣，評分使用全部資料。', className='pg-help'),
            html.P(CURVE_HINT, className='pg-help'),  # 九關更新 §3.4（檢視 B8）
            dcc.Graph(id='dm-curve', figure=go.Figure(), responsive=True, config=wb.GRAPH_CONFIG),
        ], className='dm-section', id='dm-source-preview'),
        html.Section([
            html.H2('接下來要做什麼？'),
            html.P(NEXT_QUALITY_LINE, className='pg-help'),  # 九關更新 §3.4（檢視 D1）：下面三項都是連續監控
            dcc.RadioItems(id='dm-action', options=[
                dict(label='用原模型檢查｜看這份資料是否有偏移', value='check'),
                dict(label='建立候選並比較｜用這份資料建立新基準（候選）', value='candidate'),
                dict(label='驗證與使用版本｜換資料、啟用或回退首頁版本', value='validate')],
                value='check', className='cw-action-choice'),
        ], className='dm-section'),
        html.Section([
            html.Div(id='dm-check-next', role='status'),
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
                dcc.Checklist(id='dm-confirm', options=[{'label': CONFIRM_LABEL, 'value': 'confirmed'}], value=[]),
                wb.button('用所選模型檢查', 'dm-evaluate', primary=True),
                html.Div(EVAL_BUSY_TEXT, id='dm-eval-busy', className='pg-help', style={'display': 'none'}),  # A4b N6
                html.Div(id='dm-eval-message', role='status'),
            ], id='dm-eval-fields', className='dm-fieldset'),
        ], className='dm-section', id='dm-existing'),
        html.Section([
            html.H2('已保存的檢查報告'),
            _field('選擇報告', _select('dm-report', placeholder='檢查完成後自動保存；重新開啟不會重算')),
            dcc.Loading(html.Div(id='dm-report-body')),
            # 13a UI-G4b（§3.1）：點報告圖上的點或從這裡選一個時段，看這個時段是哪些參數偏了（只是查看，不改報告）
            _field(WINDOW_FIELD, _select('dm-window', placeholder=WINDOW_PLACEHOLDER), WINDOW_HELP),
            dcc.Loading(html.Div(id='dm-window-body', role='status')),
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
    # D2 修正回合（V2 建議修 6）：列完資料夾、切回上傳、沒上傳就按保存時，兩邊的 upload_id 都是 None，不擋就只得到「找不到保存資料」
    if not parsed or parsed.get('folder') or parsed.get('upload_id') != upload_id or parsed.get('parse') != parse:
        raise ValueError('檔案或解析設定已變更，請重新讀取預覽後再保存。')


def validate_model_selection(info, model_id, snapshot_id):
    if not info or info.get('id') != model_id or info.get('snapshot_id') != snapshot_id:
        raise ValueError('資料或模型選取已變更，請等對應欄位載入後重新核對。')


def validate_folder_preview(parsed, path_text, pattern, parse):
    """保存的要是核對過的那幾個檔：沒列出過、或資料夾、檔名規則、解析設定改過了就擋（比照上傳的 validate_preview）。"""
    if not parsed or not parsed.get('folder'):
        raise ValueError('還沒列出檔案：請先按「列出檔案並讀取欄位」，核對檔案清單後再保存。')
    folder = parsed['folder']
    if (folder.get('text') != str(path_text or '').strip() or folder.get('pattern') != str(pattern or '').strip()
            or parsed.get('parse') != parse):
        raise ValueError('資料夾、檔名規則或解析設定改過了，請重新按「列出檔案並讀取欄位」後再保存。')


def form_spec(time, zone, cadence, machine_col, machine, product_col, product, mode_col, mode, campaign_col, y_col, features,
              unit_rows, lab_rows=None, value_kind=None, time_stamp_at=None, value_kind_confirm=None):
    """「確認資料的意義」表單 → 後端的 mapping（上傳與資料夾匯入共用：兩條路存的設定要一模一樣，同一份檔才得到同一個資料版本）。"""
    return dict(timestamp=time, timezone=zone, sample_seconds=cadence, machine_column=machine_col, machine=machine,
                product_column=product_col, product=product, mode_column=mode_col, mode=mode,
                campaign_column=campaign_col, features=features,
                units={r['source']: str(r.get('unit') or '').strip() for r in unit_rows or []},
                **declaration_fields(unit_rows),  # 2026-10 P0-11：逐參數無效值代碼與量測極限
                **lab_fields(y_col, lab_rows), **description_fields(unit_rows),
                **value_kind_fields(value_kind, time_stamp_at, value_kind_confirm))


def folder_scan(path_text, pattern, header, encoding, delimiter, *, workspace, environ=None):
    """「列出檔案並讀取欄位」（W1b §3.5 (b)）→ (parsed, 第一個能讀的檔的前 8 列)；擋下 → 丟 FolderImportProblem（白話）。先擋（不讀整個檔）太大的；再
    逐檔完整讀（錯誤記在那個檔的 problem、繼續讀下一個，讓清單把每個檔的問題都列出來），每讀完一個檔就放掉表。彙總只算欄名相同、讀得出來的檔（欄照欄名對）。"""
    root = dw.import_root(workspace, environ)
    folder = dw.resolve_import_folder(path_text, root)
    files = dw.list_import_files(folder, pattern, root)
    header_row = int(header or 1)
    parse = dict(sheet=None, header_row=header_row, encoding=encoding, delimiter=delimiter)
    listing, headers = {}, {}
    rows, largest_read, total_bytes = 0, 0, 0
    for f in files:
        entry = dict(name=f['name'], size=f['size'], sha256=None, rows=None, header=None, problem=None, edges=None)
        listing[f['name']] = entry
        try:
            content = Path(f['path']).read_bytes()
        except OSError as exc:
            entry['problem'] = f'暫時讀不到（可能正被其他程式使用：{exc.strerror or exc}）'
            continue
        entry['sha256'] = hashlib.sha256(content).hexdigest()
        n = dw.folder_rows(content, header_row)
        rows += n
        total_bytes += len(content)
        try:
            headers[f['name']] = dw.folder_header(content, header_row=header_row, encoding=encoding, delimiter=delimiter)
            largest_read = max(largest_read, dw.folder_read_bytes(n * len(headers[f['name']]), len(content)))
        except (ValueError, csv.Error) as exc:
            entry['problem'] = dw.read_problem_text(exc, encoding)
    ref, info = dw.folder_headers(headers)
    too_big = dw.folder_size_problem(rows, None, largest_read, n_files=len(files), total_bytes=total_bytes)
    if too_big:
        raise dw.FolderImportProblem('too_big', too_big)
    raw_filled, raw_range, raw_rows, first = {}, {}, 0, None
    for f in files:
        entry = listing[f['name']]
        entry['header'] = info.get(f['name'])
        if entry['problem']:
            continue
        try:
            frame = dw.read_table(Path(f['path']).read_bytes(), '.csv', header_row=header_row, encoding=encoding, delimiter=delimiter,
                                  max_rows=None)
        except (ValueError, csv.Error, OSError) as exc:
            entry['problem'] = dw.read_problem_text(exc, encoding)
            continue
        edges, extremes = preview_extras(frame, header_row)
        entry.update(rows=len(frame), edges=edges)
        if entry['header']['state'] != 'different':
            raw_rows += len(frame)
            for column, count in filled_counts(frame).items():
                raw_filled[column] = raw_filled.get(column, 0) + count
            for column, (low, low_row, high, high_row) in extremes.items():
                now = raw_range.get(column)
                if now is None:
                    raw_range[column] = [low, low_row, high, high_row, f['name'], f['name']]
                    continue
                if low < now[0]:
                    now[0], now[1], now[4] = low, low_row, f['name']
                if high > now[2]:
                    now[2], now[3], now[5] = high, high_row, f['name']
            if first is None:
                first = (f['name'], edges, frame.head(8).fillna('').astype(str).to_dict('records'))
        del frame
    name, edges, preview = first if first else (None, None, [])
    parsed = dict(folder=dict(text=str(path_text).strip(), path=str(folder), pattern=str(pattern).strip(), files=list(listing.values()), header=ref),
                  upload_id=None, parse=parse, columns=ref, numeric=[], edges=edges, edges_file=name, raw_range=raw_range,
                  raw_filled=raw_filled, raw_rows=raw_rows)
    return parsed, preview


def _span_text(seconds):
    """秒數 →「3 天 4 小時」；不到 1 天寫「4 小時」；不到 1 小時寫「20 分鐘」。"""
    minutes = int(round(float(seconds) / 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, left = divmod(rest, 60)
    if days:
        return f'{days} 天 {hours} 小時'
    return f'{hours} 小時' if hours else f'{left} 分鐘'


def _file_step(values, zone):
    """用 edges 的頭 3 列與尾 3 列各自算相鄰兩列的間隔（不跨頭尾），取出現最多次的值＝檔內間隔；少於 2 列 → None。"""
    if len(values) < 2:
        return None
    runs = [values] if len(values) <= 6 else [values[:3], values[-3:]]
    gaps = []
    for run in runs:
        ns = dw._clock(run, zone).as_unit('ns').asi8
        gaps += [round(float(g) / 1e9, 6) for g in np.diff(ns)]
    return Counter(gaps).most_common(1)[0][0] if gaps else None


def folder_files_view(parsed, time_col, zone, cadence, machine_col=None):
    """檔案清單（W1b §3.5 (b)）：每個檔的大小、列數、時間範圍、和前一個檔接不接得上、表頭、讀不讀得出來。只是提醒，只看每個檔的頭尾、不比內容；保存時以後端
    為準。「前」＝前面所有檔裡最後一筆最晚的那一個（只和清單上的上一列比，長檔蓋到的下一期會被寫成假的空檔）。不是資料夾匯入 → ''。"""
    folder = (parsed or {}).get('folder')
    if not folder:
        return ''
    n_ref = len(folder.get('header') or [])
    timed, others, top = [], [], []
    for f in folder['files']:
        entry = dict(f, first=None, last=None, step=None, time_problem=None)
        values = ((f.get('edges') or {}).get('values') or {}).get(time_col) if time_col and zone else None
        if values:
            try:
                rows = (f['edges'].get('rows') or [None])
                ns = dw._clock([values[0], values[-1]], zone, [rows[0], rows[-1]]).as_unit('ns').asi8
                entry.update(first=int(ns[0]), last=int(ns[1]), step=_file_step(values, zone))
                timed.append(entry)
                continue
            except ValueError as exc:
                entry['time_problem'] = str(exc)
        others.append(entry)
    timed.sort(key=lambda e: (e['first'], -e['last'], dw._digest(((e['sha256'] or '') + '.csv').encode())))
    others.sort(key=lambda e: e['name'])
    if not (time_col and zone):
        top.append(html.P('選好「時間欄位」與「原始時間的時區」後，這裡會寫每個檔的時間範圍，和檔與檔之間接不接得上。', className='pg-help'))
    try:
        step = float(cadence)
        step = step if np.isfinite(step) and step > 0 else None
    except (TypeError, ValueError):
        step = None
    differ = sorted({e['step'] for e in timed if e['step'] is not None and step is not None and abs(e['step'] - step) > 1e-6})
    if differ:
        top.append(html.P(f"檔內每 {dw._listed([f'{s:g}' for s in differ], '種')} 秒一筆，和填的「預期取樣間隔」{step:g} 秒不同：請先改「預期取樣間隔」"
                          '（轉檔工具的寬表是 --step 的值，預設 600）。改好之前，「和前一個檔」這一欄不判斷。', style={'color': ORANGE, 'fontWeight': 600}))
    gaps, overlaps, seam, latest = 0, 0, {}, None
    for e in timed:
        if latest is None:
            seam[e['name']] = '—'
        elif differ:
            seam[e['name']] = '（先改預期取樣間隔）'
        elif step is None:
            seam[e['name']] = '（先填預期取樣間隔）'
        elif e['first'] <= latest['last']:
            kind = '開頭相同' if e['first'] == latest['first'] else '整個落在前一個檔裡' if e['last'] <= latest['last'] else '頭尾重疊'
            length = (min(latest['last'], e['last']) - e['first']) / 1e9 + step
            seam[e['name']] = html.Span(f'{kind} {_span_text(length)}', style={'color': ORANGE, 'fontWeight': 600})
            overlaps += 1
        elif (e['first'] - latest['last']) / 1e9 - step > 1e-6:
            seam[e['name']] = f"中間空 {_span_text((e['first'] - latest['last']) / 1e9 - step)}"
            gaps += 1
        else:
            seam[e['name']] = '接得上'
        if latest is None or e['last'] > latest['last']:
            latest = e
    title_zone = zone_display(zone) if zone else '時區未選'

    def clock(ns):
        return dw._stamp(ns, zone) if ns is not None else '—'

    def header_text(e):
        info = e.get('header') or {}
        state = info.get('state')
        if state == 'same':
            return '相同'
        if state == 'order':
            return '欄的順序和其他檔不同，已照欄名對齊'
        if state == 'different':
            return html.Span([html.Strong('不同'), '：' + dw.header_advice(e['name'], info, n_ref)])
        return '—'

    def read_text(e):
        if e.get('problem'):
            return html.Span([html.Strong('讀不出來'), f"：{e['problem']}"])
        return f"時間讀不出來：{e['time_problem']}" if e.get('time_problem') else '可以'

    head = ['檔名', '大小（MB）', '列數', f'第一筆（{title_zone}）', '最後一筆', '和前一個檔', '表頭', '用這組設定讀取']
    body = [html.Tr([html.Td(e['name']), html.Td(f"{e['size'] / 2**20:.2f}"), html.Td(f"{e['rows']:,}" if e.get('rows') is not None else '—'),
                     html.Td(clock(e['first'])), html.Td(clock(e['last'])), html.Td(seam.get(e['name'], '—')), html.Td(header_text(e)),
                     html.Td(read_text(e))]) for e in timed + others]
    out = top + [html.Div(html.Table([html.Thead(html.Tr([html.Th(h, scope='col') for h in head])), html.Tbody(body)],
                                     className='cw-result-table'), className='cw-table-wrap')]
    if timed:
        span = f"依時間：{clock(timed[0]['first'])}～{clock(max(e['last'] for e in timed))}（{title_zone}）"
        if differ or step is None:
            note = ''
        elif not gaps and not overlaps:
            note = '檔與檔之間都接得上。'
        else:
            note = (f'有 {gaps} 處空檔（照實保存、不補值）。' if gaps else '') + (
                f'有 {overlaps} 處重疊：請按下面的「比對重疊的內容」。內容一模一樣的保存時自動只留一份，不同的要選用哪一份。' if overlaps else '')
        extra = '有機台欄時，接不接得上、重不重疊在保存時依機台檢查；這張表只看每個檔的第一筆與最後一筆。' if machine_col else ''
        out.append(html.P(span + (f'；{note}' if note else '。') + extra, className='pg-help'))
    return html.Div(out)


def overlap_choice_view(items):
    """「比對重疊的內容」的結果（items＝DataWorkspace.folder_overlaps）：內容相同寫保存時只留一份；不衝突寫兩份都留；內容不同的每一處一個選擇，沒有預設
    （有預設的話人常常不看就按保存），每個選項標檔案時間（只有檔名時分不出哪一個是最後轉的）。"""
    if not items:
        return html.P('沒有重疊，不用選。')
    same = sum(1 for o in items if o['same'])
    conflict = sum(1 for o in items if o['conflict'])
    free = len(items) - same - conflict
    parts = (([f'{same} 處內容相同（保存時自動只留一份）'] if same else []) + ([f'{conflict} 處內容不同，要在下面每一處選一份'] if conflict else [])
             + ([f'{free} 處不衝突（兩份都留）'] if free else []))  # 0 的那段不寫：下面沒有東西可選時，不叫人選
    out = [html.P(f"{len(items)} 處重疊：{'；'.join(parts)}。")]
    for o in items:
        if o['same']:
            out.append(html.P(f"{o['fact']}：保存時只留一份（留 {o['a']}）。"))
        elif not o['conflict']:
            out.append(html.P(f"{o['fact']}：兩份都留，不用選。"))
        else:
            out += [html.P(o['fact']),
                    dcc.RadioItems(id={'type': 'dm-overlap', 'key': o['key']}, value=None,
                                   options=[{'label': f"{o['a']}（這段 {o['na']:,} 列；檔案時間 {o['a_time']}）", 'value': o['a_up']},
                                            {'label': f"{o['b']}（這段 {o['nb']:,} 列；檔案時間 {o['b_time']}）", 'value': o['b_up']}]),
                    html.P(o['help'], className='pg-help'),
                    html.P(f"兩份都不對時：{o['fix']}", className='pg-help')]
    return html.Div(out)


def source_lines(rec, names, upload_name):
    """多檔合併的資料版本由哪幾個檔合併；有重疊時每一處怎麼處理（一個來源也要寫，例如一個檔放了兩份、只留一份時）。不寫「時間間隔不連續」（資訊本來就有）。
    upload_name＝上傳 id → 檔名（overlaps 裡被整個拿掉的檔不在 sources，要另外找；不設預設值：忘了傳就會把上傳 id 顯示成檔名）。"""
    lines = []
    if len(rec.get('sources') or []) > 1:
        shown = '、'.join(names) if len(names) <= 12 else '、'.join(names[:10]) + f' 等 {len(names)} 個'
        lines.append(html.P(f'由 {len(names)} 個檔合併（依時間）：{shown}。原始檔都封存了一份在資料工作區（備份會包到），之後資料夾裡的檔搬走或刪掉都不影響這份資料版本。'))
    used = {u for o in rec.get('overlaps') or [] for u in (o['keep'], o['drop'])}
    known = {u: upload_name(u) for u in used}
    lines += [html.P(s) for s in dw.overlap_lines(rec, known, (rec.get('mapping') or {}).get('timezone'))]
    return lines


def snapshot_choices(records):
    """「選擇資料版本」下拉。D1（W1 §5.4 (b)）：標籤後面加「· 化驗值 項目、項目」或「· 沒有化驗值」，取值方式沒確認的再加
    「· 取值方式未確認」（升版後新舊版本同名並存，要在下拉裡就分得出來）。D1 修正回合：沒記錄取值方式的（D1 之前的版本）
    加「· 取值方式未記錄」；0 筆的化驗項目寫成「項目（0 筆）」。D2（W1b §3.5 (c)）：多檔合併的在化驗那段之前加「· n 個檔合併」。"""
    def label(s):
        lab = (s.get('summary') or {}).get('lab')
        kind = value_kind_of(s.get('mapping'))
        items = '、'.join(item if d.get('samples') else f'{item}（0 筆）' for item, d in (lab or {}).items())
        n_sources = len(s.get('sources') or [])
        return (f"{s['title']} · {s['summary']['rows']:,} 列 · {s['id'][:8]}"
                + (f' · {n_sources} 個檔合併' if n_sources > 1 else '')
                + (f' · 化驗值 {items}' if lab else ' · 沒有化驗值')
                + (' · 取值方式未記錄' if kind is None else '' if kind['confirmed'] else ' · 取值方式未確認'))
    return [dict(label=label(s), value=s['id']) for s in records]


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
    # TF-3 (c)：橫軸改台灣時間（與產線頁、單一時段趨勢圖同一個口徑；Plotly 照字串畫、會忽略時差，所以換成台灣時間的牆鐘）
    xs, xtitle = fleet._trend_x([p['timestamp'] for p in result['points']], 'time')
    for k, point in enumerate(result['points']):  # k＝全報告序號（跨生產段連續；G4b 點圖用，customdata 第 4 格）
        grouped.setdefault(point['segment'], []).append((k, point))
    for i, items in enumerate(grouped.values()):
        points = [p for _k, p in items]
        figure.add_trace(go.Scatter(x=[xs[k] for k, _p in items], y=[p['health_index'] for p in points], mode='lines+markers',
            name='X 健康度', legendgroup='x', showlegend=i == 0, connectgaps=False, line={'color': '#2457a7'},
            marker={'color': ['#b42332' if p['raw_alarm'] else '#2457a7' for p in points]},
            customdata=[[p['status'] + (f'：{reason_text(p)}' if p['raw_alarm'] is None and p['reasons'] else ''),
                         p['source_rows'][0], p['source_rows'][-1], k, _hover_time(p)] for k, p in items],
            hovertemplate='%{x}<br>健康度 %{y:.3f}<br>%{customdata[0]}<br>原列 %{customdata[1]}–%{customdata[2]}'
                          '<br>%{customdata[4]}<extra></extra>'))
    figure.update_layout(template='plotly_white', height=330, margin=dict(l=45, r=20, t=20, b=45),
                         yaxis=dict(title='X 健康度（1＝較健康）', range=[0, 1.02]), xaxis_title=xtitle)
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
        *invalid_view(result, zone), *wb.stair_report(result), *wb.rule_hint(result, kind='snapshot'),
        interrupted_notice(result),
        wb.segment_rule_note(result, line_name=model.get('display_name')),
        # 13a UI-G4b（§3.1）：有觸發才加指路句；圖加 pattern id（點圖帶入 dm-window）
        html.P(WINDOW_GUIDE.format(n=result['raw_alarm_windows'], m=result['persisted_alarm_windows']), className='pg-help')
        if result.get('raw_alarm_windows') else None,
        dcc.Graph(id={'type': 'dm-report-graph', 'report': report.get('id') or ''}, figure=figure, responsive=True,
                  config=wb.GRAPH_CONFIG),
        html.Details([html.Summary('核對紀錄與分段原因'),
            html.P(f"核對人：{d['actor']}；依據：{d['note']}"),
            html.P(f"無效值宣告：{declared_text(rec.get('mapping'))}（隨此資料版本保存）"),
            html.P('語意相容性：工程師聲明，非系統自動認證。', className='pg-help'),
            html.Pre(json.dumps(dict(settings=result['settings'], segments=result['segments'], model_sha256=model['sha256']),
                                ensure_ascii=False, indent=2), className='dm-evidence')]),
    ])


# ---------- 13a UI-G4b：檢查報告看單一時段的參數排行（設計 docs/handoff/designs/p1/uiflow_G4b_design.md §3）----------
# 用詞（§3.6）：時間窗一律叫「時段」；「段」在報告區另指生產段。不寫「告警」：檢查報告沒有發出告警。
WINDOW_FIELD = '看單一時段是哪些參數偏了'
WINDOW_PLACEHOLDER = '點上圖的紅點，或在這裡選一個時段（持續觸發的排在最前面）'
WINDOW_HELP = '點上圖的點，或在這裡選一個時段，看這個時段是哪些參數偏了。只是查看：不改報告、不開待辦。'
WINDOW_GUIDE = ('有 {n} 個時段觸發（其中 {m} 個持續觸發）。點圖上的紅點，或在圖下方「看單一時段是哪些參數偏了」選一個，'
                '看是哪些參數偏了。')
WINDOW_CLICK_HINT = '點一下看這個時段是哪些參數偏了'
WINDOW_STATES = ('持續觸發：請核對製程', '觸發（還沒達到持續觸發）', '沒有觸發', '無法判讀')
WINDOW_TREND_NOTE = '顯示這個時段前後各 10 個時段。曲線在範圍內不代表沒事：系統看的是幾個參數之間的關係。'
WINDOW_CHECK_NOTE = '先核對資料有效性，再對照當時操作與檢驗紀錄。參數排序提供查核線索，不直接指定調整方向。'
WINDOW_NEXT_NOTE = ('這個畫面不會開待辦，也不會通知任何人。核對後：如果是儀表或資料的問題，修正後重新匯入再檢查；如果是刻意的'
                    '製程調整、要用這份資料當新基準，就在上方「接下來要做什麼？」選「建立候選並比較」；如果確認是異常，請照現場的'
                    '通報流程處理。')
WINDOW_FAILED = '這個時段的參數排行算不出來'


def _hover_time(point):
    """報告圖 hover 新增的一行（§3.1，F-S3）：台灣時間；觸發的點再加「點一下看…」。橫軸與 %{x} 自 TF-3 起也是台灣時間。"""
    shown = wb.shown_time(point.get('timestamp')) or ''
    return f'{shown}｜{WINDOW_CLICK_HINT}' if point.get('raw_alarm') else shown


def window_value(index):
    """時段序號 → 下拉的值（字串，比照驗證區 rv-window；序號 0 在兩邊都不會被當成沒有值）。"""
    return str(int(index))


def window_index(value):
    """下拉的值 → 時段序號；只接受全是數字的字串或非 bool 的整數，其餘（None、''、'x'、True）→ None。'0' → 0。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, np.integer)):
        return int(value) if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def window_state(point):
    """時段的判定（四個字串之一；下拉選項與判定標題共用）。照報告存的 raw_alarm／persisted_alarm，不重算。"""
    if point.get('raw_alarm') is None:
        return WINDOW_STATES[3]
    if point.get('raw_alarm') and point.get('persisted_alarm'):
        return WINDOW_STATES[0]
    if point.get('raw_alarm'):
        return WINDOW_STATES[1]
    return WINDOW_STATES[2]


def _hi3(point):
    value = point.get('health_index')
    return '—' if point.get('raw_alarm') is None or value is None else f'{float(value):.3f}'


def window_options(result):
    """下拉選項：持續觸發 → 觸發還沒達到持續觸發 → 其他（沒觸發、無法判讀），同一組依報告順序（＝時間）。列出全部時段：
    點圖點到的值一定在選項裡（選項外的值會被 Dropdown 清掉，G4 T-W4b）。"""
    points = list((result or {}).get('points') or [])
    rank = {WINDOW_STATES[0]: 0, WINDOW_STATES[1]: 1}
    order = sorted(range(len(points)), key=lambda k: (rank.get(window_state(points[k]), 2), k))
    return [dict(label=f"{wb.shown_time(points[k].get('timestamp')) or '時間未記錄'} · {window_state(points[k])} · "
                       f"健康度 {_hi3(points[k])}", value=window_value(k)) for k in order]


def window_from_click(click):
    """報告圖的 clickData → 時段序號（customdata 第 4 格）；整數（或整數值的浮點數）才算，bool 與其他 → None；0 回 0。"""
    try:
        value = click['points'][0]['customdata'][3]
    except (TypeError, KeyError, IndexError):
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, np.integer)):
        return int(value) if value >= 0 else None
    if isinstance(value, (float, np.floating)) and float(value).is_integer() and value >= 0:
        return int(value)
    return None


def _window_name(column, feature_map):
    data = (feature_map or {}).get(column)
    return f'{column}（資料欄 {data}）' if data and data != column else str(column)


def _window_trend(dataset, direction, start, end, unit):
    """主因參數在這個時段前後各 10 個時段的數值（demo.variable_trend＋fleet.variable_trend_figure(picked=True)；不載模型）。
    讀不到只把這一格換成原因，其他照顯示（同 L3 的 demo_app._evidence_trend）。"""
    d = direction or {}
    column = d.get('data_column') or d.get('column')
    if not dataset or not column or start is None or end is None:
        return html.P('沒有可以畫趨勢的資料欄或時段，不畫趨勢。', className='pg-help')
    start, end = int(start), int(end)
    try:
        trend = demo.variable_trend(dataset, column, start, end, pad_rows=10 * max(1, end - start))
    except Exception as exc:  # noqa: BLE001 —— 趨勢只是輔助，讀不到照實說
        why = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc  # KeyError 轉字串會多一對英文引號
        return html.P(f'這個參數的趨勢讀不到：{why}', className='pg-help', style={'color': '#b26a00'})
    notes = [WINDOW_TREND_NOTE]
    if trend.get('downsampled'):
        notes.append(f"資料點多，每 {trend['step']} 筆畫成一點（平均）。")
    if trend.get('other_spans'):
        notes.append('灰底是其他產品的時段，正常範圍帶只適用於這個產品。')
    return html.Div([dcc.Graph(figure=fleet.variable_trend_figure(trend, direction, unit=unit, picked=True),
                               config={**wb.GRAPH_CONFIG, 'displayModeBar': False}),
                     html.P(''.join(notes), className='pg-help')])


def _tied(ranking):
    """排行第一名和第二名分數相同（含全部為 0；分數是 top_contributors 捨到小數第 4 位後的值，§8-1）。"""
    return len(ranking) >= 2 and float(ranking[0][1]) == float(ranking[1][1])


def _window_unit(info):
    """主因參數的單位：只在觸發、不同分、要畫主因卡時查（同 L3：wb.declared_unit，讀不到當沒查）。"""
    ranking, direction = info.get('ranking') or [], info.get('direction') or {}
    if not (info.get('point') or {}).get('raw_alarm') or not ranking or _tied(ranking) or not direction:
        return None
    return wb.declared_unit(info.get('dataset'), direction.get('data_column') or direction.get('column'))


def report_window_view(info, *, unit=None):
    """一個時段的結果（§3.2）：標題（台灣時間、原檔列）→ 判定（照報告存的）→ 觸發時：主因卡＋趨勢（同分時改同分提醒）、
    一起偏的參數、查核提醒與看完之後怎麼走。沒觸發與無法判讀只寫判定、不算排行。"""
    point, ranking = info['point'], list(info.get('ranking') or [])
    rows = [int(r) for r in point.get('source_rows') or []]
    span = wb.data_span(point.get('timestamp'), point.get('end_timestamp')) or '時間未記錄'
    where = f" · 原檔第 {rows_text(dict(rows=len(rows), source_rows=rows[:5], last_row=rows[-1]))} 列" if rows else ''
    body = [html.H4(f'這個時段：{span}{where}')]
    state = window_state(point)
    if point.get('raw_alarm') is None:
        why = reason_text(point)
        body.append(wb.notice(state, f"{why or '這個時段無法判讀'}。無法判讀的時段沒有參數排行。", 'unknown'))
        return html.Div(body)
    if not point.get('raw_alarm'):
        body.append(wb.notice(state, f'健康度 {_hi3(point)}（檢查當時的結果）。這個時段沒有觸發，不計算參數排行；要看是'
                                     '哪些參數偏了，請選觸發的時段（圖上的紅點）。', 'info'))
        return html.Div(body)
    body.append(wb.notice(state, f'健康度 {_hi3(point)}（檢查當時的結果）', 'warning'))
    if not ranking:  # 觸發的時段一定算得出排行；萬一沒有就照實說，不畫空的主因卡
        body.append(wb.notice(WINDOW_FAILED, '這個時段沒有算出參數排行。', 'warning'))
        return html.Div(body)
    fmap = info.get('feature_map') or {}
    if _tied(ranking):
        top = [c for c, s in ranking if float(s) == float(ranking[0][1])]
        names = '、'.join(_window_name(c, fmap) for c in top[:5]) + ('等' if len(top) > 5 else '')
        body.append(wb.notice('這幾個參數分數相同，分不出哪個是主因',
                              f'排行最前面的 {len(top)} 個參數（{names}）分數相同（四捨五入到小數第 4 位後），系統分不出'
                              '哪一個是主因，請一起核對；參數少的模型常會這樣。各參數的曲線可以在上方「② 查看已保存的資料」'
                              '選這份報告的資料版本與參數來看。', 'warning'))
    else:
        body.append(wb.instrument_card({'top_cause': ranking[0][0], 'direction': info.get('direction')}, unit=unit,
                                       tag_hint=False))
        body.append(_window_trend(info.get('dataset'), info.get('direction'), info.get('start'), info.get('end'), unit))
    body.append(wb.contributor_table(ranking))
    body.append(html.P(WINDOW_CHECK_NOTE + WINDOW_NEXT_NOTE, className='pg-help'))
    return html.Div(body)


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
        return section_styles(action)

    @app.callback(Output('dm-action', 'value', allow_duplicate=True),
                  *[Output(NEXT_TARGETS[a], 'children') for a in ('check', 'candidate', 'validate')],
                  Output('dm-existing', 'style', allow_duplicate=True), Output('dm-existing-reports', 'style', allow_duplicate=True),
                  Output('cw-panel', 'style', allow_duplicate=True), Output('rv-panel', 'style', allow_duplicate=True),
                  Output('dm-source-preview', 'style', allow_duplicate=True),
                  Output('dm-import-section', 'open', allow_duplicate=True),
                  Output('dm-snapshot', 'value', allow_duplicate=True), Output('dm-last-report', 'data', allow_duplicate=True),
                  Output('rv-source', 'value', allow_duplicate=True), Output('rv-snapshot', 'value', allow_duplicate=True),
                  Input({'type': 'dm-next', 'action': ALL, 'from': ALL, 'ref': ALL, 'snapshot': ALL}, 'n_clicks'),
                  State('dm-snapshot', 'value'), State('rv-source', 'options'), State('rv-snapshot', 'options'),
                  State('rv-source', 'value'), State('rv-snapshot', 'value'), prevent_initial_call=True)
    def next_step(clicks, current_snapshot=None, source_options=None, snapshot_options=None, current_source=None,
                  current_rv_snapshot=None):
        """結果訊息內的「下一步」（畫面流程定稿 G4 §6 B5-5）：切換「接下來要做什麼？」、在同一次回應裡讓目的區塊顯示
        （與 choose_action／replay_workspace.show 同一份規則），在目的區塊最上方寫「接續上一步」（§1.4 自動捲動的目標），
        並重新帶入剛產生的物件：建立候選＝資料版本＋檢查報告（dm-last-report，由 candidate_catalog 選上）；用原模型檢查＝
        資料版本；驗證＝直接寫驗證區的來源與資料版本（rw.pick_source：選項裡沒有就不動、與目前相同就不寫）。
        重新掛載的按鈕（n_clicks 0）不動作。"""
        t = ctx.triggered_id
        if not isinstance(t, dict) or not ctx.triggered[0].get('value'):
            return (no_update,) * 14
        action, source, ref, snapshot = t.get('action'), t.get('from'), t.get('ref'), t.get('snapshot')
        text = NEXT_HINTS.get((action, source))
        if text is None:
            return (no_update,) * 14
        hint = wb.notice('接續上一步', text)
        hints = [hint if a == action else '' for a in ('check', 'candidate', 'validate')]
        bring_snapshot = snapshot if action in ('check', 'candidate') and snapshot != current_snapshot else no_update
        last_report = dict(id=ref, snapshot_id=snapshot) if (action, source) == ('candidate', 'check') else no_update
        if action == 'validate':  # 檢查報告＝保留原模型；比較＝那個候選
            picked = rw.pick_source(('report:' if source == 'check' else 'candidate:') + str(ref), snapshot,
                                    [o['value'] for o in source_options or []], [o['value'] for o in snapshot_options or []],
                                    current_source, current_rv_snapshot)
        else:
            picked = (no_update, no_update)
        return (action, *hints, *section_styles(action), *rw.panel_state(action), bring_snapshot, last_report, *picked)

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
            return dict(upload_id=upload_id, parse=options, columns=columns, numeric=numeric, edges=edges, raw_range=raw_range,
                        raw_filled=filled_counts(frame), raw_rows=len(frame)), \
                preview, wb.notice('預覽已就緒', f'{len(frame):,} 列、{len(columns)} 欄；以下顯示前 8 列，請繼續確認資料意義。')
        except Exception as exc:
            return None, '', wb.notice('解析失敗', str(exc), 'warning')

    @app.callback([Output(i, 'options') for i in ROLE_IDS] + [Output(i, 'value') for i in ROLE_IDS]
                  + [Output('dm-prefill', 'data'), Output('dm-prefill-note', 'children'),
                     Output('dm-prefill-box', 'style'), Output('dm-prefill-confirm', 'value')],
                  Input('dm-parsed', 'data'), *[State(i, 'value') for i in ROLE_IDS], State('dm-prefill', 'data'))
    def columns(parsed, time=None, machine=None, product=None, mode=None, campaign=None, y=None, features=None,
                previous=None):
        """讀完欄位：重讀時保留交集、表頭與已存資料版本完全相同時帶入（畫面流程定稿 G4 §6 B5-3，規則見 column_choices）。
        讀取失敗或試抓沒有資料（dm-parsed＝None）→ 全部不動：保留畫面上的選擇，不清空。
        沿用畫面上的帶入（帶入的參數還在）→ 橘字、勾選框與勾選狀態都不動：重讀不能讓「要勾核對才能保存」消失。"""
        if not parsed:
            return [no_update] * (2 * len(ROLE_IDS) + 4)
        try:
            records = store().snapshots()
        except Exception:  # 資料工作區讀不到：不帶入，照交集規則（讀不到的原因由頁面頂端 dm-catalog-message 說明）
            records = []
        values, prefill = column_choices(parsed, (time, machine, product, mode, campaign, y, features), records, previous)
        names = list(parsed.get('columns') or [])
        if prefill is not None and prefill is previous:
            carried = [no_update] * 4
        else:  # 新的帶入（要重新核對）或收起提醒
            carried = [prefill, prefill_note(prefill), {} if prefill else {'display': 'none'}, []]
        return [names] * len(ROLE_IDS) + values + carried

    @app.callback(Output('dm-clock-check', 'children'), Input('dm-parsed', 'data'), Input('dm-time', 'value'),
                  Input('dm-timezone', 'value'))
    def clock_check(parsed, time_col, zone):
        return clock_view(parsed, time_col, zone)

    @app.callback(Output('dm-units', 'data'), Input('dm-features', 'value'), State('dm-units', 'data'), State('dm-parsed', 'data'),
                  State('dm-prefill', 'data'))
    def units(features, old, parsed=None, prefill=None):
        return units_table(features, old, parsed, prefill)

    @app.callback(Output('dm-range-confirm', 'value'), Input('dm-units', 'data'), Input('dm-parsed', 'data'), prevent_initial_call=True)
    def reset_range_confirmation(*changed):
        return []  # 代碼或量測極限改了、重新讀取或重新列出（換了資料，新的資料還沒被提醒過），上一次的確認都不算數

    # ---------- 2026-10 D1（W1 §5.4 (c)）：化驗值設定表、取值方式 ----------
    @app.callback(Output('dm-lab', 'data'), Input('dm-y-col', 'value'), State('dm-lab', 'data'), State('dm-parsed', 'data'),
                  State('dm-prefill', 'data'))
    def lab_settings(columns, old, parsed=None, prefill=None):
        """（名稱刻意不叫 lab_rows：save_snapshot 的參數已叫 lab_rows。）"""
        return lab_table(columns, old, parsed, prefill)

    @app.callback(Output('dm-lab-confirm', 'value'), Input('dm-lab', 'data'), Input('dm-y-col', 'value'), Input('dm-parsed', 'data'),
                  prevent_initial_call=True)
    def reset_lab_confirmation(*changed):
        return []  # 化驗值設定表或選的欄改了、重新讀取或重新列出，之前「我確認這幾欄是一筆一筆的化驗值」不算數

    @app.callback(Output('dm-value-kind', 'value'), Output('dm-time-stamp-at', 'value'), Input('dm-prefill', 'data'),
                  prevent_initial_call=True)
    def prefill_value_kind(prefill):
        """同表頭帶入：帶入來源記了取值方式就帶入兩個選項（確認不帶，要匯入者對這一份檔自己勾）。"""
        if not prefill or not prefill.get('value_kind'):
            return no_update, no_update
        return prefill['value_kind'], prefill.get('time_stamp_at') or 'start'

    @app.callback(Output('dm-time-stamp-at', 'options'), Output('dm-time-stamp-note', 'children'),
                  Input('dm-value-kind', 'value'))
    def time_stamp_options(kind):
        """當時值沒有區間：兩個時間標記選項都停用並說明（RadioItems 只能逐選項停用）。"""
        if kind == 'time_weighted_average':
            return [dict(o) for o in TIME_STAMP_OPTIONS], ''
        return [dict(o, disabled=True) for o in TIME_STAMP_OPTIONS], TIME_STAMP_NOTE

    @app.callback(Output('dm-value-kind-confirm', 'value'), Input('dm-value-kind', 'value'), Input('dm-time-stamp-at', 'value'),
                  Input('dm-parsed', 'data'), prevent_initial_call=True)
    def reset_value_kind_confirmation(*changed):
        return []  # 改了取值方式或時間標記、讀了另一份檔或試抓 API，之前的確認都不算數

    @app.callback(Output('dm-save-message', 'children'), Output('dm-snapshot', 'value'), Output('dm-refresh', 'data'),
        Output('dm-snapshot', 'options', allow_duplicate=True), Output('dm-range-confirm-box', 'style'),
        Output('dm-range-confirm', 'value', allow_duplicate=True), Output('dm-lab-confirm-box', 'style'),
        Output('dm-lab-confirm', 'value', allow_duplicate=True),
        Input('dm-save', 'n_clicks'), State('dm-parsed', 'data'), State('dm-upload-id', 'data'),
        *[State(id, prop) for id, prop in [('dm-sheet','value'),('dm-header','value'),('dm-encoding','value'),('dm-delimiter','value'),
          ('dm-title','value'),('dm-time','value'),('dm-timezone','value'),('dm-cadence','value'),('dm-machine-col','value'),
          ('dm-machine-fixed','value'),('dm-product-col','value'),('dm-product-fixed','value'),('dm-mode-col','value'),
          ('dm-mode-fixed','value'),('dm-campaign-col','value'),('dm-y-col','value'),('dm-features','value'),('dm-units','data'),
          ('dm-range-confirm','value'),('dm-prefill','data'),('dm-prefill-confirm','value'),
          ('dm-lab','data'),('dm-value-kind','value'),('dm-time-stamp-at','value'),('dm-value-kind-confirm','value'),
          ('dm-lab-confirm','value')]],
        prevent_initial_call=True, running=wb.busy_controls('save_snapshot') + [(Output('dm-import-fields', 'disabled'), True, False)])
    def save_snapshot(n, parsed, upload_id, sheet, header, encoding, delimiter, title, time, zone, cadence, machine_col,
                      machine, product_col, product, mode_col, mode, campaign_col, y_col, features, unit_rows, range_confirm=None,
                      prefill=None, prefill_confirm=None, lab_rows=None, value_kind=None, time_stamp_at=None,
                      value_kind_confirm=None, lab_confirm=None):
        """D1（W1 §5.4 (c)）：y_col 是化驗值欄位（多選；舊瀏覽器狀態可能是字串），不再送 y_column；另送化驗值設定、點位
        描述與取值方式。新參數接在最後、都有預設值（既有測試用位置參數直接呼叫）。"""
        if not n:
            return (no_update,) * 8
        try:
            parse = dict(sheet=sheet, header_row=header, encoding=encoding, delimiter=delimiter)
            validate_preview(parsed, upload_id, parse)
            blocked = prefill_unconfirmed(prefill, prefill_confirm)  # §6 B5-3：帶入的設定要匯入者逐欄核對並勾選
            if blocked:
                raise ValueError(blocked)
            spec = form_spec(time, zone, cadence, machine_col, machine, product_col, product, mode_col, mode, campaign_col, y_col, features,
                             unit_rows, lab_rows, value_kind, time_stamp_at, value_kind_confirm)
            rec = store().create_snapshot(upload_id, spec, title=title, range_confirmed='confirmed' in (range_confirm or []),
                                          lab_confirmed='confirmed' in (lab_confirm or []), **parse)
            # 保存後收起勾選框並清掉確認：下一次保存要重新確認（量測極限與化驗值欄都一樣）
            return (html.Div([save_message(rec, actual_seconds(store(), rec)), wb.next_buttons('save', ref=rec['id'], snapshot=rec['id'])]),
                    rec['id'], uuid4().hex,
                    snapshot_choices(store().snapshots()), {'display': 'none'}, [], {'display': 'none'}, [])
        except RangeConfirmationRequired as exc:  # 使用者裁決 Q5：醒目提醒＋顯示勾選框，沒勾不保存
            return (wb.notice('尚未保存：量測極限可能填成了規格界限', str(exc), 'warning'), no_update, no_update, no_update, {},
                    no_update, no_update, no_update)
        except LabConfirmationRequired as exc:  # D1：化驗值欄看起來不是一筆一筆的化驗 → 顯示保存按鈕上方的勾選框，沒勾不保存
            return (wb.notice('尚未保存：化驗值欄看起來不是一筆一筆的化驗', str(exc), 'warning'), no_update, no_update,
                    no_update, no_update, no_update, {}, no_update)
        except LabelProblem as exc:  # A6：標籤空白、模式值看不懂 → 事實句（哪幾列、什麼時間）＋怎麼補
            return (wb.notice('尚未保存', f'{exc}{label_problem_advice(exc, "upload")}', 'warning'), no_update, no_update,
                    no_update, no_update, no_update, no_update, no_update)
        except Exception as exc:
            return wb.notice('尚未保存', str(exc), 'warning'), no_update, no_update, no_update, no_update, no_update, no_update, \
                no_update

    # ---------- 2026-11 D2（W1b §3.5 (d)）：從本機資料夾匯入。接線由 test_tw4e 鎖 ----------
    @app.callback(Output('dm-parsed', 'data', allow_duplicate=True), Output('dm-preview', 'children', allow_duplicate=True),
                  Output('dm-parse-message', 'children', allow_duplicate=True), Output('dm-folder-choices', 'children', allow_duplicate=True),
                  Input('dm-folder-scan', 'n_clicks'), State('dm-folder-path', 'value'), State('dm-folder-pattern', 'value'),
                  State('dm-folder-header', 'value'), State('dm-folder-encoding', 'value'), State('dm-folder-delimiter', 'value'),
                  prevent_initial_call=True,
                  running=wb.busy_controls('folder_scan') + [(Output('dm-import-fields', 'disabled'), True, False),
                                                             (Output('dm-folder-scan', 'children'), '正在讀取資料夾裡的檔…', '列出檔案並讀取欄位')])
    def scan_folder(n, path_text, pattern, header, encoding, delimiter):
        """每次列出檔案都清掉舊的重疊選擇（第 4 個輸出）：選擇對的是上一次看到的檔。"""
        if not n:
            return (no_update,) * 4
        try:
            parsed, rows = folder_scan(path_text, pattern, header, encoding, delimiter, workspace=data_dir)
            columns = parsed['columns']
            preview = html.Div([html.P(f"第一個檔（{parsed['edges_file']}）的前 8 列：", className='pg-help'),
                                dash_table.DataTable(data=rows, columns=[dict(name=c, id=c) for c in columns], style_table={'overflowX': 'auto'},
                                                     style_cell={'textAlign': 'left', 'padding': '8px', 'fontSize': '13px', 'maxWidth': '200px',
                                                                 'overflow': 'hidden'})]) if parsed['edges_file'] else ''
            files = parsed['folder']['files']
            issues = [f['name'] for f in files if f['problem'] or (f['header'] or {}).get('state') == 'different']
            problem = f"有問題的檔：{dw._listed(issues)}（看檔案清單）。" if issues else ''
            if not parsed['raw_rows']:  # 一列都沒讀到時下拉其實是空的：不能寫「已就緒」「照填」（V2 建議修 4）
                return parsed, preview, wb.notice('這個資料夾的檔都讀不出來', f"{len(files)} 個檔都沒有讀到資料。請看上方檔案清單每一列的原因，改好再按一次「列出檔案並讀取欄位」。",
                                                  'warning'), ''
            return parsed, preview, wb.notice('檔案清單已就緒', f"{len(files)} 個檔、共 {parsed['raw_rows']:,} 列、{len(columns)} 欄；{problem}下方「確認資料的意義」照填；"
                                                               '選好時間欄位與時區後，上方的檔案清單會寫出每個檔的時間範圍與接不接得上。'), ''
        except Exception as exc:
            return None, '', wb.notice('無法列出檔案', f'{exc}修好再按一次，下拉才會有選項。', 'warning'), ''

    @app.callback(Output('dm-folder-root', 'children'), Output('dm-folder-root', 'style'), Input('dm-source-kind', 'value'),
                  Input('dm-folder-scan', 'n_clicks'), prevent_initial_call=True)
    def folder_root(kind, _clicks):
        """選到資料夾匯入、或每次按列出檔案都重算，所以 mkdir 之後字會更新，不用重開。"""
        if kind != 'folder':
            return no_update, no_update
        text, warn = folder_root_text(data_dir)
        return text, {'color': ORANGE, 'fontWeight': 600} if warn else {}

    @app.callback(Output('dm-folder-files', 'children'), Input('dm-parsed', 'data'), Input('dm-time', 'value'),
                  Input('dm-timezone', 'value'), Input('dm-cadence', 'value'), Input('dm-machine-col', 'value'), prevent_initial_call=True)
    def folder_files(parsed, time_col, zone, cadence, machine_col):
        return folder_files_view(parsed, time_col, zone, cadence, machine_col)

    @app.callback(Output('dm-folder-choices', 'children', allow_duplicate=True), Input('dm-folder-compare', 'n_clicks'),
                  State('dm-parsed', 'data'), State('dm-time', 'value'), State('dm-timezone', 'value'), State('dm-machine-col', 'value'),
                  State('dm-machine-fixed', 'value'), prevent_initial_call=True,
                  running=wb.busy_controls('folder_compare') + [(Output('dm-import-fields', 'disabled'), True, False)])
    def compare_overlaps(n, parsed, time_col, zone, machine_col, machine):
        if not n:
            return no_update
        if not (parsed or {}).get('folder'):
            return html.P('還沒列出檔案：請先按「列出檔案並讀取欄位」。')
        try:
            folder, parse = parsed['folder'], parsed['parse']
            items = store().folder_overlaps(folder['text'], folder['pattern'],
                                            dict(timestamp=time_col, timezone=zone, machine_column=machine_col, machine=machine),
                                            expect=[dict(name=f['name'], size=f['size'], sha256=f['sha256']) for f in folder['files']],
                                            header_row=parse['header_row'], encoding=parse['encoding'], delimiter=parse['delimiter'])
            return overlap_choice_view(items)
        except ValueError as exc:  # FolderImportProblem 是 ValueError 的子類
            return wb.notice('無法比對重疊', str(exc), 'warning')

    @app.callback(Output('dm-save-message', 'children', allow_duplicate=True), Output('dm-snapshot', 'value', allow_duplicate=True),
        Output('dm-refresh', 'data', allow_duplicate=True), Output('dm-snapshot', 'options', allow_duplicate=True),
        Output('dm-range-confirm-box', 'style', allow_duplicate=True), Output('dm-range-confirm', 'value', allow_duplicate=True),
        Output('dm-lab-confirm-box', 'style', allow_duplicate=True), Output('dm-lab-confirm', 'value', allow_duplicate=True),
        Input('dm-folder-save', 'n_clicks'), State('dm-parsed', 'data'), State('dm-folder-path', 'value'), State('dm-folder-pattern', 'value'),
        State('dm-folder-header', 'value'), State('dm-folder-encoding', 'value'), State('dm-folder-delimiter', 'value'),
        *[State(id, prop) for id, prop in [('dm-title','value'),('dm-time','value'),('dm-timezone','value'),('dm-cadence','value'),('dm-machine-col','value'),
          ('dm-machine-fixed','value'),('dm-product-col','value'),('dm-product-fixed','value'),('dm-mode-col','value'),
          ('dm-mode-fixed','value'),('dm-campaign-col','value'),('dm-y-col','value'),('dm-features','value'),('dm-units','data'),
          ('dm-range-confirm','value'),('dm-prefill','data'),('dm-prefill-confirm','value'),
          ('dm-lab','data'),('dm-value-kind','value'),('dm-time-stamp-at','value'),('dm-value-kind-confirm','value'),
          ('dm-lab-confirm','value')]],
        State({'type': 'dm-overlap', 'key': ALL}, 'value'), State({'type': 'dm-overlap', 'key': ALL}, 'id'),
        prevent_initial_call=True, running=wb.busy_controls('folder_save') + [(Output('dm-import-fields', 'disabled'), True, False)])
    def save_folder_snapshot(n, parsed, path_text, pattern, header, encoding, delimiter, title, time, zone, cadence, machine_col,
                             machine, product_col, product, mode_col, mode, campaign_col, y_col, features, unit_rows, range_confirm=None,
                             prefill=None, prefill_confirm=None, lab_rows=None, value_kind=None, time_stamp_at=None,
                             value_kind_confirm=None, lab_confirm=None, overlap_values=None, overlap_ids=None):
        """和 save_snapshot 同樣 8 個輸出、順序相同；最後兩個參數是重疊的選擇（dcc.RadioItems 的 value 與 id）。選擇本身在 dm-folder-choices，保存不重畫它。"""
        if not n:
            return (no_update,) * 8
        try:
            choices = {i['key']: v for i, v in zip(overlap_ids or [], overlap_values or []) if v}  # 沒選的不放
            header_row = int(header or 1)  # 和 folder_scan 同一個值：表頭所在列清空時列出照第 1 列讀，不一樣就永遠卡在「改過了」（V1 建議修 2）
            parse = dict(sheet=None, header_row=header_row, encoding=encoding, delimiter=delimiter)
            validate_folder_preview(parsed, path_text, pattern, parse)
            blocked = prefill_unconfirmed(prefill, prefill_confirm, button='合併並保存成一個資料版本')
            if blocked:
                raise ValueError(blocked)
            spec = form_spec(time, zone, cadence, machine_col, machine, product_col, product, mode_col, mode, campaign_col, y_col, features,
                             unit_rows, lab_rows, value_kind, time_stamp_at, value_kind_confirm)
            expect = [dict(name=f['name'], size=f['size'], sha256=f['sha256']) for f in parsed['folder']['files']]
            rec = store().create_folder_snapshot(path_text, pattern, spec, expect=expect, title=title, header_row=header_row, encoding=encoding,
                                                 delimiter=delimiter, range_confirmed='confirmed' in (range_confirm or []),
                                                 lab_confirmed='confirmed' in (lab_confirm or []), overlap_choices=choices)
            workspace = store()
            why = dw.quality_only(rec)
            after = html.P(why, className='pg-help') if why else wb.next_buttons('save', ref=rec['id'], snapshot=rec['id'])
            return (html.Div([save_message(rec, actual_seconds(workspace, rec)), *source_lines(rec, workspace.source_names(rec), workspace.upload_name),
                              after]), rec['id'], uuid4().hex,
                    snapshot_choices(workspace.snapshots()), {'display': 'none'}, [], {'display': 'none'}, [])
        except RangeConfirmationRequired as exc:
            return (wb.notice('尚未保存：量測極限可能填成了規格界限', str(exc), 'warning'), no_update, no_update, no_update, {},
                    no_update, no_update, no_update)
        except LabConfirmationRequired as exc:
            return (wb.notice('尚未保存：化驗值欄看起來不是一筆一筆的化驗', str(exc), 'warning'), no_update, no_update,
                    no_update, no_update, no_update, {}, no_update)
        except dw.FolderImportProblem as exc:  # overlap_choice、overlap_changed 也走這一支：訊息已寫出還有哪幾處沒選、或要重新比對
            advice = label_problem_advice(exc.__cause__, 'upload') if isinstance(exc.__cause__, LabelProblem) else ''
            return (wb.notice('尚未保存', str(exc) + advice, 'warning'), no_update, no_update, no_update, no_update, no_update, no_update,
                    no_update)
        except LabelProblem as exc:
            return (wb.notice('尚未保存', f'{exc}{label_problem_advice(exc, "upload")}', 'warning'), no_update, no_update,
                    no_update, no_update, no_update, no_update, no_update)
        except Exception as exc:
            return wb.notice('尚未保存', str(exc), 'warning'), no_update, no_update, no_update, no_update, no_update, no_update, \
                no_update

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
            info = html.Div([info, *lab_lines(rec)])  # D1（W1 §5.4 (c)）：存了哪些化驗值、取值方式
            # D2（W1b §3.5 (e)）：由幾個檔合併、每一處重疊怎麼處理；這一版只能用在品質建模時另寫一句（一般說明字：對試點不是問題）
            workspace, why = store(), dw.quality_only(rec)
            info = html.Div([info, *source_lines(rec, workspace.source_names(rec), workspace.upload_name),
                             *([html.P(why, className='pg-help')] if why else [])])
            return info, features, features[0], summary['machines'], summary['machines'][0], summary['products'], summary['products'][0]
        except Exception as exc:
            return wb.notice('資料版本無法讀取', str(exc), 'warning'), [], None, [], None, [], None

    @app.callback(Output('dm-build-first', 'disabled'), Output('dm-build-first-hint', 'children'),
                  Input('dm-snapshot', 'value'))
    def build_first_state(snapshot_id):
        """「建連續監控的第一個基準」只在選了資料版本時可以按（P1-M4 收尾：沒選時按了沒反應，使用者以為壞了）。
        D2（W1b §3.5 (e)）：合併的或超過 10 萬列的資料版本這一版只能建品質模型：停用並寫原因（伺服器端另由 demo_app._enter_wizard 擋）。"""
        if not snapshot_id:
            return True, '請先選擇資料版本（上方「選擇資料版本」）。'
        try:
            rec = next((r for r in store().snapshots() if r['id'] == snapshot_id), None)
        except Exception as exc:  # 目錄讀不到：照實寫、不能按
            return True, f'無法讀取這份資料版本：{exc}'
        if rec is None:
            return True, '找不到這份資料版本，請重新選擇。'
        why = dw.quality_only_case(rec)
        return (True, QUALITY_ONLY_HINT.format(why=why)) if why else (False, '')

    @app.callback(Output('dm-build-quality', 'disabled'), Output('dm-build-quality-hint', 'children'),
                  Input('dm-snapshot', 'value'))
    def build_quality_state(snapshot_id):
        """「建品質模型（用化驗值）」只在選了有化驗值的資料版本時可以按（AF3；只讀資料版本的紀錄，不讀整份資料）。"""
        if not snapshot_id:
            return True, '請先選擇資料版本（上方「選擇資料版本」）。'
        try:
            rec = next((r for r in store().snapshots() if r['id'] == snapshot_id), None)
        except Exception as exc:  # 目錄讀不到：照實寫、不能按
            return True, f'無法讀取這份資料版本：{exc}'
        why = quality_block(rec)  # 九關更新 §3.4：條件抽成 quality_block（保存訊息的指路共用），行為不變
        return (True, why) if why else (False, '')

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
        Output('dm-report', 'options', allow_duplicate=True), Output('dm-last-report', 'data'),
        Input('dm-evaluate', 'n_clicks'), *[State(id, prop) for id, prop in [('dm-snapshot','value'),('dm-model','value'),
        ('dm-model-info','data'),('dm-feature-map','data'),('dm-eval-machine','value'),('dm-eval-product','value'),
        ('dm-model-cadence','value'),('dm-anchor','value'),('dm-actor','value'),('dm-note','value'),('dm-confirm','value')]],
        prevent_initial_call=True,
        running=wb.busy_controls('data_check') + [  # A4b N6：藏起上一次的訊息、寫計算中；不鎖整頁（D9），只鎖這個工具
            (Output('dm-eval-fields', 'disabled'), True, False),
            (Output('dm-eval-fields', 'className'), 'dm-fieldset pg-tool-busy', 'dm-fieldset'),
            (Output('dm-snapshot', 'disabled'), True, False),
            (Output('dm-eval-message', 'style'), {'display': 'none'}, {}),
            (Output('dm-eval-busy', 'style'), {'display': 'block'}, {'display': 'none'})])
    def evaluate(n, snapshot_id, model_id, info, rows, machine, product, cadence, anchor, actor, note, confirmed):
        if not n:
            return (no_update,) * 5
        try:
            validate_model_selection(info, model_id, snapshot_id)
            if 'confirmed' not in (confirmed or []):  # A4b N15：沒勾就先講清楚（後端訊息只說姓名與依據），不送出
                raise ValueError(confirm_missing_text(actor, note))
            review = dict(machine=machine, product=product, feature_map={r['model']: r.get('source') for r in rows or []},
                          model_units={r['model']: str(r.get('unit') or '').strip() for r in rows or []},
                          sample_seconds=cadence, anchor=anchor, actor=actor, note=note,
                          confirmed='confirmed' in (confirmed or []), expected_model_sha256=info['sha256'])
            report = store().evaluate(snapshot_id, registry_path, models_dir, model_id, review, request_id=uuid4().hex)
            return (html.Div([wb.notice('檢查完成並已保存報告', '下方報告固定使用本次資料及模型。首頁、現役模型與正式告警均未改動。'),
                              wb.next_buttons('check', ref=report['id'], snapshot=snapshot_id)]),
                    report['id'], uuid4().hex, report_choices(store().reports()), dict(id=report['id'], snapshot_id=snapshot_id))
        except Exception as exc:  # P1-0：停機門檻衝突時附「設定這條線的停機門檻」按鈕
            return (html.Div([wb.notice('檢查未完成', str(exc), 'warning'), wb.stop_gap_fix_button(exc, 'data')]), no_update,
                    uuid4().hex, no_update, no_update)

    @app.callback(Output('dm-report-body', 'children'), Input('dm-report', 'value'))
    def display_report(report_id):
        if not report_id:
            return wb.notice('還未選擇報告', '完成上方檢查，或選擇已保存報告；讀取報告不會重算。')
        try:
            return report_view(store().report(report_id))
        except Exception as exc:
            return wb.notice('報告無法讀取', str(exc), 'warning')

    @app.callback(Output('dm-window', 'options'), Output('dm-window', 'value'), Input('dm-report', 'value'))
    def window_choices(report_id):
        """13a UI-G4b：換報告時重做選時段的選項並清掉選擇（同一次回應）；讀不到就空的（原因由 display_report 說明）。"""
        if not report_id:
            return [], None
        try:
            return window_options(store().report(report_id)['result']), None
        except Exception:  # noqa: BLE001 —— 報告讀不到時 display_report 已顯示原因
            return [], None

    @app.callback(Output('dm-window', 'value', allow_duplicate=True),
                  Input({'type': 'dm-report-graph', 'report': ALL}, 'clickData'), State('dm-report', 'value'),
                  prevent_initial_call=True)
    def pick_window(clicks, report_id):
        """13a UI-G4b：點報告圖上的點 → 帶入那個時段（比照 next_step 讀 pattern 輸入：Dash 傳進來的是 list）。點到的不是
        目前報告的圖（換報告載入中點到舊圖）、或重新掛載時 clickData 是 None → 不動作。"""
        t = ctx.triggered_id
        if not isinstance(t, dict) or t.get('report') != (report_id or ''):
            return no_update
        index = window_from_click(ctx.triggered[0].get('value'))
        return no_update if index is None else window_value(index)

    @app.callback(Output('dm-window-body', 'children'), Input('dm-window', 'value'), State('dm-report', 'value'),
                  prevent_initial_call=True, running=wb.busy_controls('report_window'))
    def show_window(value, report_id):
        """13a UI-G4b：選的時段的判定與參數排行（DataWorkspace.report_window；只讀、不改報告）。任何錯誤都照實說。"""
        index = window_index(value)
        if index is None or not report_id:
            return ''
        try:
            info = store().report_window(report_id, index)
            return report_window_view(info, unit=_window_unit(info))
        except Exception as exc:  # noqa: BLE001 —— 同 display_report：讀不到或算不出照實說，報告本身照常
            return wb.notice(WINDOW_FAILED, str(exc), 'warning')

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
