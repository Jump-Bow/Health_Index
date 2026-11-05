"""以化驗切批：整段資料總覽圖、化驗取樣時刻的兩張直方圖、區間的當地時間與 UTC、切批摘要（2026-11 AF3）。

設計 docs/handoff/designs/analyst_flow/design_v1.md §2.2、§2.3；施工圖 docs/handoff/specs/W3a.md §1.2 的 AF3 列。精靈第②關
用，審查頁（AF7，畫面叫「驗證」）的 ④ 也用（``audit=True``；施工圖 W3c §3.4）。本檔只畫圖與組字：切批結果一律由呼叫端經
``recipe.apply_recipe`` 算好傳進來（W3a §4.9 不變式 3：以化驗切批的函式只能在 lab_batches.py、recipe.py 裡被呼叫）。

- 圖上與字裡的時間一律是**切批規則時區的當地時間**（``result['rule']['timezone']``：精靈＝資料的時區，分析師看的是 PI 匯出的
  時間；審查頁＝模型規則的時區，W3c §1.4 第 16 點）；存起來的區間一律 UTC ISO（``[起, 迄)``）。
- 長序列只在圖上降採樣，計算一律用全部資料（沿用資料管理的說法）。
- 原因的白話用後端的 ``reason_text``；「同一天另有加測」的說明用後端的 ``extra_text``（EXTRA_TEXT），不另寫。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from health_index.batch_avm.lab_batches import PRECEDENCE, LabRule, _marker_name, reason_text
from health_index.deploy.data_workspace import _zone, zone_display

MAX_POINTS = 2500  # 走勢圖每條線最多畫幾點（只影響圖，計算用全部資料）
MAX_SHADES = 2000  # 停機灰底最多畫幾段（超過時圖上寫明，其餘看下方的運轉狀態色帶；只影響圖）
GAP_PX = 36        # 總覽圖每一格上方留給那一格標題的高度（像素；標題約 16 像素，原本 0.035 的間距只剩約 15 像素、壓到上一格）
SHUTDOWN_GRAY = '#94a3b8'
PRODUCT_COLORS = ('#7c3aed', '#0891b2', '#db2777', '#65a30d', '#ea580c', '#0f766e', '#a16207', '#4f46e5')  # 照產品名排序輪流用
# 摘要一行用的短標籤（設計 §2.3「例行 N 筆（可用 a、停機中 b…）」），照後端判定的先後（PRECEDENCE；後端多了代碼時這裡
# 一 import 就出錯，不會漏列）；每一筆的完整原因在第④關的表裡用 reason_text
_SHORT = {'no_previous': '前面沒有例行', 'gap_too_long': '和上一筆例行相隔太久', 'outside_intervals': '不在建模區間',
          'in_excluded': '碰到排除區間', 'sampled_in_shutdown': '停機中取樣', 'incomplete': '資料不完整',
          'not_steady': '含停機或開機穩定期', 'cross_product': '跨產品'}
SHORT_REASON = tuple((code, _SHORT[code]) for code in PRECEDENCE)
ALWAYS_SHOWN = ('not_steady',)  # W3a §1.2 (4)：第②關的摘要一定看得到「含停機或開機穩定期」的批數（0 也寫）
NO_MODE_MISSING = {'day': '沒有運轉狀態欄，停機的日子也算在缺例行裡', 'period': '沒有運轉狀態欄，停機的時段也算在缺例行裡'}
LAB_STYLES = {  # 化驗點的分類 → (顏色, 形狀)；設計 §2.2 下圖（「人工改過」移到之後，§0.2）
    '例行（可用）': ('#16a34a', 'circle'),
    '例行（在時段內）': ('#16a34a', 'circle'),   # AF7 審查頁（audit=True）：照算的批（拿不拿來驗證按「驗證這段資料」才確定）
    '例行（未使用）': ('#d97706', 'circle-open'),
    '停機中取樣（未使用）': ('#475569', 'square'),
    '加測（未使用）': ('#94a3b8', 'diamond'),
    '無效值代碼（未使用）': ('#dc2626', 'x'),
    '判斷不出例行時刻（未使用）': ('#64748b', 'circle-open'),
}
# AF7（施工圖 W3c §3.4；B 建議修 4）：審查頁的總覽圖滑過化驗點的字（照算的批不寫「未使用」、時段不叫「建模區間」）；其他原因照舊
# reason_text。審查頁照算的三種（usable、not_steady、cross_product）都歸「例行（在時段內）」
AUDIT_HOVER = {'usable': '時窗在選的時段內（拿不拿來驗證，按「驗證這段資料」才確定）',
               'not_steady': '批內含停機或開機穩定期：照算，結果僅供參考', 'cross_product': '跨產品：照算，結果僅供參考',
               'outside_intervals': '時窗沒有整段落在選的時段內，未使用', 'in_excluded': '時窗或取樣時間碰到排除區間，未使用'}
_AUDIT_KEPT = ('usable', 'not_steady', 'cross_product')
BAND_COLORS = {'steady': '#16a34a', 'transition': '#f59e0b', 'maintenance': '#64748b'}
MODE_ZH = {'steady': '運轉（穩態）', 'transition': '轉換', 'maintenance': '停機'}


def local_index(times, timezone: str) -> pd.DatetimeIndex:
    """時間（有時區；沒有時區的當成 UTC）→ ``timezone`` 的當地時間（不帶時區，畫圖用）。"""
    idx = pd.DatetimeIndex(times)
    if idx.tz is None:
        idx = idx.tz_localize('UTC')
    return idx.tz_convert(_zone(timezone)).tz_localize(None)


def local_text(value, timezone: str) -> str:
    """一個時間（ISO 字串或 Timestamp；沒有時區的當成 UTC）→ 當地 ``YYYY-MM-DD HH:MM``；空的回「—」。"""
    if value is None:
        return '—'
    ts = pd.Timestamp(value)
    if ts is pd.NaT or pd.isna(ts):
        return '—'
    if ts.tz is None:
        ts = ts.tz_localize('UTC')
    return ts.tz_convert(_zone(timezone)).strftime('%Y-%m-%d %H:%M')


def to_utc_iso(text, timezone: str) -> str:
    """畫面上打的時間 → UTC ISO。沒寫時差的照這份資料的時區（當地時間）解讀；寫了時差的照它的時差。

    Raises:
        ValueError: 空白或看不懂（白話）。
    """
    raw = str(text or '').strip()
    if not raw:
        raise ValueError('請填起訖時間（當地時間，例如 2025-01-31 08:00）。')
    try:
        ts = pd.Timestamp(raw)
    except (TypeError, ValueError):
        ts = pd.NaT
    if ts is pd.NaT or pd.isna(ts):
        raise ValueError(f'時間格式看不懂：「{raw}」；請寫成 2025-01-31 08:00（當地時間）。')
    if ts.tz is None:
        ts = ts.tz_localize(_zone(timezone), ambiguous=False, nonexistent='shift_forward')
    return ts.tz_convert('UTC').isoformat()


def lab_kind(row, *, audit: bool = False) -> str:
    """batch_rows 的一列 → 化驗點的分類（圖例名稱）。``audit``（AF7 審查頁）：reason 是 usable、not_steady、cross_product 的例行化驗
    歸「例行（在時段內）」（審查頁照算這三種，不是「未使用」）。"""
    kind = row['kind']
    if kind == 'routine':
        if audit and row['reason'] in _AUDIT_KEPT:
            return '例行（在時段內）'
        if bool(row['usable']):
            return '例行（可用）'
        return '停機中取樣（未使用）' if row['reason'] == 'sampled_in_shutdown' else '例行（未使用）'
    return {'extra': '加測（未使用）', 'invalid': '無效值代碼（未使用）'}.get(str(kind), '判斷不出例行時刻（未使用）')


def _rule(result: dict) -> LabRule:
    return LabRule.from_dict(result['rule'])


def _finite(values) -> list:
    return [None if v is None or not np.isfinite(v) else float(v) for v in np.asarray(values, dtype=float)]


def param_label(param: str, descriptions: dict, units: dict) -> str:
    """「P01（主進料流量，t/h）」；沒有描述與單位就只寫參數名。"""
    extra = [str(x) for x in (descriptions.get(param), units.get(param)) if x]
    return f"{param}（{'，'.join(extra)}）" if extra else str(param)


def no_mode_note(cadence_minutes) -> str:
    """沒有運轉狀態欄時，缺例行的加註（W3a §1.2 (5)、§4.5）；例行間隔不是一天時寫「時段」。"""
    return NO_MODE_MISSING['day' if float(cadence_minutes) == 1440.0 else 'period']


def _shutdown_runs(frame, has_mode_column: bool) -> tuple:
    """停機段（全部資料的列位置 [起, 迄)；不是降採樣後的點，短停機才不會漏）。"""
    down = (frame['mode'].astype(str).to_numpy() == 'maintenance') if has_mode_column else np.zeros(len(frame), bool)
    edges = np.flatnonzero(np.diff(np.r_[0, down.astype(np.int8), 0]))
    return down, edges[::2], edges[1::2]


def overview_figure(source, result: dict, trend_params, intervals: dict, *, max_points: int = MAX_POINTS,
                    audit: bool = False) -> go.Figure:
    """第②關的總覽圖（設計 §2.2）：上面 1～4 個參數的走勢（每個參數自己一格、自己的刻度；缺資料不連線），下面化驗點（只畫點、
    依分類分色），有運轉狀態欄時加運轉色帶、有兩種以上產品時加產品色帶（只顯示、不篩）；建模區間綠底、排除區間紅底。時間軸
    是當地時間；拖曳是左右框選時間（``dragmode='select'``）。AF7 審查頁（W3c §3.4）：``intervals`` 另可有 ``model_train``（藍底）、
    ``model_valid``（橘底）＝模型建模用與驗證用的批的期間；``audit=True`` 時化驗點的分類與滑過的字照審查頁的說法（lab_kind、
    AUDIT_HOVER）。預設行為不變。

    灰底與底色一次加進圖裡、每段一個（停機段橫跨所有走勢格，區間橫跨整張圖）：一段一段 ``add_vrect`` 的時間隨段數平方
    成長（修正回合 F1：690 天、400 段停機時要 10 分鐘；Rule 6）。使用者填的參數名與描述不拼進提示框的樣板。"""
    tz = result['rule']['timezone']
    frame = source.frame
    stride = max(1, len(frame) // max(1, int(max_points)))
    sub = frame.iloc[::stride]
    x = local_index(sub['timestamp'], tz)
    params = [p for p in (trend_params or []) if p in source.x_columns][:4] or list(source.x_columns[:1])
    full_down, starts, stops = _shutdown_runs(frame, source.has_mode_column)
    products = sorted(set(frame['grade_label'].astype(str)))
    bands = []
    if source.has_mode_column:
        bands.append(('運轉狀態', 'mode'))
    if len(products) > 1:
        bands.append(('產品', 'grade_label'))
    titles = [param_label(p, source.descriptions, source.units) for p in params] + ['化驗值'] + [b[0] for b in bands]
    if len(starts) > MAX_SHADES:
        titles[0] += f'（停機 {len(starts)} 段，灰底只畫前 {MAX_SHADES} 段；其餘看下方的運轉狀態色帶）'
    rows = len(titles)
    heights = [150] * len(params) + [165] + [33] * len(bands)  # 每一格的像素高度
    plot_px = sum(heights) + GAP_PX * (rows - 1)
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=GAP_PX / plot_px, row_heights=heights,
                        subplot_titles=titles)
    # 停機與缺資料不連線、停機灰底（設計 §2.2；有運轉狀態欄時才知道哪裡停機）
    down = full_down[::stride]
    for k, p in enumerate(params, 1):
        values = np.where(down, np.nan, sub[p].to_numpy(dtype=float))
        fig.add_trace(go.Scatter(x=x, y=_finite(values), mode='lines', name=p, showlegend=False, connectgaps=False,
                                 line={'width': 1, 'color': '#1d4ed8'},
                                 hovertemplate='%{fullData.name}<br>%{x}<br>%{y:.4g}<extra></extra>'), row=k, col=1)
    top = fig.get_subplot(1, 1).yaxis.domain[1]
    bottom = fig.get_subplot(len(params), 1).yaxis.domain[0]
    n_shade = min(len(starts), MAX_SHADES)
    shapes = []
    if n_shade:
        times = frame['timestamp']
        x0s = local_index(times.iloc[starts[:n_shade]], tz).strftime('%Y-%m-%d %H:%M:%S')
        x1s = local_index(times.iloc[np.minimum(stops[:n_shade], len(frame) - 1)], tz).strftime('%Y-%m-%d %H:%M:%S')
        shapes = [dict(type='rect', xref='x', yref='paper', x0=a, x1=b, y0=bottom, y1=top, fillcolor=SHUTDOWN_GRAY,
                       opacity=0.25, line={'width': 0}) for a, b in zip(x0s, x1s)]
    lab_row = len(params) + 1
    br = result['batch_rows']
    rule = _rule(result)
    if len(br):
        valid = br['value'].to_numpy(dtype=float)
        floor = float(np.nanmin(valid)) if np.isfinite(valid).any() else 0.0
        kinds = [lab_kind(r, audit=audit) for _, r in br.iterrows()]
        for name, (color, symbol) in LAB_STYLES.items():
            pick = [i for i, k in enumerate(kinds) if k == name]
            if not pick:
                continue
            part = br.iloc[pick]
            ys = [floor if not np.isfinite(v) else float(v) for v in part['value'].to_numpy(dtype=float)]
            why = [AUDIT_HOVER[str(r['reason'])] if audit and str(r['reason']) in AUDIT_HOVER
                   else reason_text(str(r['reason']), rule, gap_hours=_hours(r.get('gap_hours')), rows=int(r['rows']))
                   for _, r in part.iterrows()]
            values = ['無效值代碼（沒有數值）' if not np.isfinite(v) else format(float(v), 'g')
                      for v in part['value'].to_numpy(dtype=float)]
            fig.add_trace(go.Scatter(x=list(part['local_time']), y=ys, mode='markers', name=name,
                                     marker={'color': color, 'symbol': symbol, 'size': 8},
                                     customdata=np.column_stack([values, why]),
                                     hovertemplate='%{x}<br>化驗值 %{customdata[0]}<br>%{customdata[1]}'
                                                   '<extra>%{fullData.name}</extra>'), row=lab_row, col=1)
    for j, (_title, column) in enumerate(bands):
        r = lab_row + 1 + j
        values = sub[column].astype(str).to_numpy()
        for value in sorted(set(values)):
            mask = values == value
            label = MODE_ZH.get(value, value) if column == 'mode' else f'產品 {value}'
            band_color = (BAND_COLORS.get(value) if column == 'mode'
                          else PRODUCT_COLORS[products.index(value) % len(PRODUCT_COLORS)])
            fig.add_trace(go.Scatter(x=x[mask], y=[0] * int(mask.sum()), mode='markers', name=label,
                                     marker={'symbol': 'line-ns-open' if column == 'mode' else 'square', 'size': 9,
                                             'color': band_color},
                                     hovertemplate='%{fullData.name}<br>%{x}<extra></extra>'), row=r, col=1)
        fig.update_yaxes(visible=False, row=r, col=1)
    for key, color, opacity in (('modeling', '#16a34a', 0.10), ('excluded', '#dc2626', 0.14),
                                ('model_train', '#2563eb', 0.08), ('model_valid', '#f59e0b', 0.12)):
        for start, end in (intervals or {}).get(key) or []:
            shapes.append(dict(type='rect', xref='x', yref='paper', x0=local_text(start, tz), x1=local_text(end, tz),
                               y0=0, y1=1, fillcolor=color, opacity=opacity, line={'width': 0}))
    fig.update_layout(height=plot_px + 70, margin={'l': 48, 'r': 12, 't': 40, 'b': 30}, shapes=shapes,
                      dragmode='select', selectdirection='h', legend={'orientation': 'h', 'y': -0.06},
                      uirevision=str(source.name))
    fig.update_xaxes(type='date')
    return fig


def _hours(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def histogram_figure(overview: dict, cadence_minutes: float, timezone: str, *, unit_minutes: float, unit: str,
                     demo: bool) -> go.Figure:
    """兩張小直方圖（設計 §2.2、K3）：相鄰兩筆化驗相隔多久、化驗在一天中的幾點（例行間隔不是一天時：在每個例行間隔裡的哪個
    位置）取樣。直方圖照目前的例行間隔分 24 格（routine_overview 的 ``phase_counts``），只看有效化驗的取樣時刻。"""
    cadence = float(cadence_minutes)
    gaps = np.asarray(overview.get('gap_minutes') or [], dtype=float) / float(unit_minutes)
    cap = 3.0 * cadence / float(unit_minutes)
    # 標題分行（每行 28 字以內）：1280 寬的視窗兩張圖的標題原本互相壓到、被切掉（修正回合 F10）
    zone_note = ('示範資料不分時區，時間當成 UTC' if demo else f'例行時刻用 {zone_display(timezone)} 算')
    if cadence == 1440.0:
        phase_title = f'化驗在一天中的幾點取樣（23 點和 0 點相鄰）<br>{zone_note}'
        phase_x = [f'{k:02d}' for k in range(24)]
    else:
        phase_title = f'化驗在每個例行間隔（{cadence:g} 分鐘）裡<br>的哪個位置取樣（第幾分鐘）<br>{zone_note}'
        phase_x = [f"{k * float(overview.get('bin_minutes') or cadence / 24):g}" for k in range(24)]
    fig = make_subplots(rows=1, cols=2, subplot_titles=(f'相鄰兩筆化驗相隔多久（{unit}）<br>超過 {cap:g} {unit}的放在最右邊',
                                                        phase_title))
    fig.add_trace(go.Histogram(x=np.minimum(gaps, cap), nbinsx=72, marker={'color': '#64748b'}, showlegend=False,
                               hovertemplate=f'相隔約 %{{x}} {unit}：%{{y}} 次<extra></extra>'), row=1, col=1)
    fig.add_trace(go.Bar(x=phase_x, y=[int(v) for v in overview.get('phase_counts') or [0] * 24],
                         marker={'color': '#2563eb'}, showlegend=False,
                         hovertemplate='%{x}：%{y} 筆<extra></extra>'), row=1, col=2)
    fig.update_layout(height=300, margin={'l': 40, 'r': 12, 't': 70, 'b': 30})
    fig.update_annotations(font_size=12)
    return fig


def marker_name(result: dict) -> str:
    """這份資料上「同一天另有加測」記號的名稱：照後端的規則（例行間隔一天、時段的分界在午夜附近才叫「同一天」），沒有記號列
    時也一樣。"""
    return _marker_name(float(result['rule']['cadence_minutes']), result['summary'].get('b0_minutes'))


def routine_time_line(result: dict, *, demo: bool) -> str | None:
    """系統估的例行時刻（後端 summary.phase 的中位數，例行間隔內的當地牆鐘分鐘；修正回合 F11）；估不出來時 None。"""
    median = (result['summary'].get('phase') or {}).get('median_minutes')
    if median is None:
        return None
    cadence = float(result['rule']['cadence_minutes'])
    zone = '（示範資料不分時區，時間當成 UTC）' if demo else '（當地時間）'
    if cadence == 1440.0:
        total = int(round(float(median))) % 1440
        return f'系統估的例行時刻：每天約 {total // 60:02d}:{total % 60:02d}{zone}。'
    return f'系統估的例行時刻：每個例行間隔（{cadence:g} 分鐘）裡約第 {float(round(float(median))) % cadence:g} 分鐘{zone}。'


def counts_lines(result: dict) -> list:
    """第②④關的摘要（設計 §2.3「例行 N 筆（可用 a、停機中 b…）；加測 M 筆未使用；缺例行 K 天」）：每個數字都是後端算的。"""
    s = result['summary']
    by = s.get('by_reason') or {}
    cadence = float(result['rule']['cadence_minutes'])
    per = '天' if cadence == 1440.0 else '個例行間隔'
    parts = [f"可用 {int(by.get('usable', 0))}"]
    for code, label in SHORT_REASON:
        k = int(by.get(code, 0))
        if k or code in ALWAYS_SHOWN:
            parts.append(f'{label} {k}')
    head = f"例行化驗 {s['n_routine']} 筆（{'、'.join(parts)}）；加測 {s['n_extra']} 筆，一律不用"
    if s.get('n_invalid'):
        head += f"；無效值代碼 {s['n_invalid']} 筆"
    if s.get('n_unclassified'):
        head += f"；判斷不出例行時刻 {s['n_unclassified']} 筆"
    missing = f"缺例行 {s['n_missing_slots']} {per}"
    if not result['source'].get('has_mode_column'):
        missing += f'（{no_mode_note(cadence)}）'
    lines = [f'{head}；{missing}。']
    routine = routine_time_line(result, demo=result['source'].get('kind') == 'demo')
    if routine:
        lines.append(routine)
    if s.get('n_extra_same_period'):
        lines.append(f"帶{marker_name(result)}記號的例行批 {s['n_extra_same_period']} 批（說明見第④關每一列）。")
    if not s.get('params_checked'):
        lines.append('這裡還沒選製程參數：「資料不完整」只看每一批的列數；第④關會逐個參數檢查。')
    return lines


def interval_items(intervals: dict, result: dict | None, timezone: str, *, modeling_name: str = '建模區間') -> list:
    """區間清單（設計 §2.2：起、迄、內含可用批數）：建模區間附例行筆數與可用批數（後端照時窗歸段），排除區間只列起訖。
    ``modeling_name``：審查頁（AF7，W3c §3.4）傳「要驗證的時段」。"""
    per = None
    if result is not None and (result.get('intervals') or {}).get('modeling'):
        per = result['summary'].get('per_interval')
    out = []
    for k, (start, end) in enumerate((intervals or {}).get('modeling') or []):
        text = f'{modeling_name} {k + 1}：{local_text(start, timezone)} ～ {local_text(end, timezone)}'
        if per and k < len(per):
            text += f"（例行 {per[k]['routine']} 筆、可用 {per[k]['usable']} 批）"
        out.append({'kind': 'modeling', 'index': k, 'text': text})
    for k, (start, end) in enumerate((intervals or {}).get('excluded') or []):
        out.append({'kind': 'excluded', 'index': k,
                    'text': f'排除區間 {k + 1}：{local_text(start, timezone)} ～ {local_text(end, timezone)}'})
    return out
