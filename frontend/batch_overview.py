"""以化驗切批：整段資料總覽圖、化驗取樣時刻的兩張直方圖、區間的當地時間與 UTC、切批摘要（2026-11 AF3）。

設計 docs/handoff/designs/analyst_flow/design_v1.md §2.2、§2.3；施工圖 docs/handoff/specs/W3a.md §1.2 的 AF3 列。精靈第②關
用，審查頁（AF7，畫面叫「驗證」）的 ④ 也用（``audit=True``；施工圖 W3c §3.4）。本檔只畫圖與組字：切批結果一律由呼叫端經
``recipe.apply_recipe`` 算好傳進來（W3a §4.9 不變式 3：以化驗切批的函式只能在 lab_batches.py、recipe.py 裡被呼叫）。

- 圖上與字裡的時間一律是**切批規則時區的當地時間**（``result['rule']['timezone']``：精靈＝資料的時區，分析師看的是 PI 匯出的
  時間；審查頁＝模型規則的時區，W3c §1.4 第 16 點）；存起來的區間一律 UTC ISO（``[起, 迄)``）。
- 長序列只在圖上降採樣，計算一律用全部資料（沿用資料管理的說法）。九關更新 §3.3（檢視 A3、B1、D3、F5）：降採樣改成每一格畫
  最低與最高兩點；停機段、轉換段與「照用但含停機的批」一律用全部資料找。
- 原因的白話用後端的 ``reason_text``；「同一天另有加測」的說明用後端的 ``extra_text``（EXTRA_TEXT），不另寫。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from health_index.batch_avm.lab_batches import PRECEDENCE, LabRule, _marker_name, _span_text, reason_text
from health_index.deploy.data_workspace import _zone, zone_display

MAX_POINTS = 2500  # 走勢圖每條線最多畫幾個時間格（九關更新 §3.3：每格最多 2 點；只影響圖，計算用全部資料）
BREAK_SHARE = 10   # 空檔的斷點每條線最多 MAX_POINTS ÷ 這個數個（九關更新 §3.3 選做；最長的空檔先斷）
MAX_SHADES = 2000  # 停機灰底最多畫幾段（超過時圖上寫明，其餘看下方的運轉狀態色帶；只影響圖）
GAP_PX = 36        # 總覽圖每一格上方留給那一格標題的高度（像素；標題約 16 像素，原本 0.035 的間距只剩約 15 像素、壓到上一格）
LEGEND_GAP_PX = 50  # 圖例離圖底多遠（像素；修正回合 1，V3-S2：放大後時間刻度是兩行，第二行是日期，約 36 像素以內會被圖例蓋住）
# 修正回合 2：上面是名目值；瀏覽器實際會小一些（為了放圖例把下邊界撐大、圖區變矮：名目 42 時實測只剩 33.4 像素），所以由 42 加到 50
SHUTDOWN_GRAY = '#94a3b8'
PRODUCT_COLORS = ('#7c3aed', '#0891b2', '#db2777', '#65a30d', '#ea580c', '#0f766e', '#a16207', '#4f46e5')  # 照產品名排序輪流用
# 摘要一行用的短標籤（設計 §2.3「例行 N 筆（可用 a、停機中 b…）」），照後端判定的先後（PRECEDENCE；後端多了代碼時這裡
# 一 import 就出錯，不會漏列）；每一筆的完整原因在第④關的表裡用 reason_text
_SHORT = {'no_previous': '前面沒有例行', 'gap_too_long': '和上一筆例行相隔太久', 'outside_intervals': '不在建模區間',
          'in_excluded': '碰到排除區間', 'sampled_in_shutdown': '停機中取樣', 'incomplete': '資料不完整',
          'not_steady': '含停機或開機穩定期', 'cross_product': '跨產品'}
SHORT_REASON = tuple((code, _SHORT[code]) for code in PRECEDENCE)
ALWAYS_SHOWN = ('not_steady',)  # W3a §1.2 (4)：第②關的摘要一定看得到「含停機或開機穩定期」的批數（0 也寫）
# 九關更新 §3.3（檢視 F6 (2)）：沒有運轉狀態欄時系統認不出任何停機，「含停機或開機穩定期 0」會被讀成「沒有」；寫判斷不出。
# 這一項在「例行化驗 N 筆（…）」的括號裡，裡面那層用〔〕（括號不套括號）
NO_MODE_UNKNOWN = '—〔沒有運轉狀態欄，判斷不出〕'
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
# 九關更新 §3.3：「運轉狀態」那一格的畫的先後（後畫的蓋在上面：停機、轉換畫在運轉上面）；不在這裡的值排在運轉後面。停機與轉換
# 每一段都至少畫一個記號（用全部資料找的段，不只取樣到的點），滑過寫那一段的起訖與多久
BAND_ORDER = ('steady', 'transition', 'maintenance')
SEGMENT_MODES = ('transition', 'maintenance')
STOP_LIST_MAX = 200  # 第②關的停機段清單最多列幾段（超過時只列最短的這麼多段，並寫明）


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


def bin_rows(n: int, max_points: int = MAX_POINTS) -> int:
    """走勢線一格幾列（九關更新 §3.3）：列數沒超過上限時 1（每一列照畫，和原本完全相同）；超過時 ceil(列數 ÷ 上限)，格數不超過
    上限、每格最多畫 2 點，所以點數不超過 2 倍上限。"""
    return max(1, -(-int(n) // max(1, int(max_points))))


def row_seconds(frame, fallback: float) -> float:
    """製程列實際相隔的中位數（秒；資料版本記的取樣間隔可能記錯，檢視 B12）；不到 2 列時用 ``fallback``。"""
    t = pd.DatetimeIndex(frame['timestamp']).as_unit('ns').asi8
    if len(t) < 2:
        return float(fallback)
    return float(np.median(np.diff(t))) / 1e9


def _envelope(values: np.ndarray, size: int) -> np.ndarray:
    """每一格（``size`` 列）最低與最高那兩列的位置，依時間先後（九關更新 §3.3，檢視 A3、B1：只隔幾列取 1 點，掉到 0 的那一列多半
    沒畫到）。整格都是空值時取這一格的頭尾兩列（值是空的＝不連線，停機那段照舊斷開）；``size``＝1 時就是每一列。"""
    n = len(values)
    if size <= 1:
        return np.arange(n)
    k = -(-n // size)
    flat = np.full(k * size, np.nan)
    flat[:n] = values
    grid = flat.reshape(k, size)
    finite = np.isfinite(grid)
    low = np.where(finite, grid, np.inf).argmin(axis=1)
    high = np.where(finite, grid, -np.inf).argmax(axis=1)
    base: np.ndarray = np.arange(k, dtype=np.int64) * size
    has = finite.any(axis=1)
    a = np.where(has, base + np.minimum(low, high), base)
    b = np.where(has, base + np.maximum(low, high), np.minimum(base + size - 1, n - 1))
    idx = np.column_stack([a, b]).ravel()
    return idx[np.r_[True, idx[1:] != idx[:-1]]]


def _gap_rows(frame, size: int, dt: float) -> tuple:
    """資料的空檔（九關更新 §3.3 選做，檢視 B1 (c)：從資料夾併檔時檔與檔之間常有空檔，一條直線接過去看起來像有資料）：相鄰兩列
    相隔超過 2 個取樣間隔、而且比圖上一格長（短的缺列在整段圖上看不出來，斷開反而像到處是洞）。取樣間隔用實際相隔的中位數。
    回 (空檔前一列的列位置, 空檔長度〔奈秒〕)。"""
    t = pd.DatetimeIndex(frame['timestamp']).as_unit('ns').asi8
    if len(t) < 2:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64)
    gaps = np.diff(t)
    rows = np.flatnonzero(gaps > max(2, int(size)) * float(dt) * 1e9)
    return rows, gaps[rows]


def _with_breaks(every, keep: np.ndarray, values: np.ndarray, gaps: tuple, dt: float, budget: int) -> tuple:
    """走勢線的點加上空檔的斷點（空檔前一列再過一個取樣間隔的地方放一個空值點＝不連線）。斷點另計、最多 ``budget`` 個（走勢點
    本身照舊不超過 2 倍上限；斷點若擠在那 2 倍裡，列數剛好讓每一格都畫滿 2 點時一個都放不下）：空檔比這多時只斷最長的那些。
    沒有空檔時和原本一樣。"""
    rows, lengths = gaps
    room = max(0, int(budget))
    if not len(rows) or not room:
        return every[keep], values[keep]
    if len(rows) > room:
        rows = rows[np.sort(np.argsort(-lengths, kind='stable')[:room])]
    pos = np.searchsorted(keep, rows, side='right')
    at = every.values[rows] + np.timedelta64(int(round(float(dt) * 1e9)), 'ns')
    return np.insert(every.values[keep], pos, at), np.insert(values[keep], pos, np.nan)


def _runs(modes: np.ndarray, value: str) -> tuple:
    """``value`` 這種運轉狀態的每一段（全部資料的列位置 [起, 迄)）。"""
    edges = np.flatnonzero(np.diff(np.r_[0, (modes == value).astype(np.int8), 0]))
    return edges[::2], edges[1::2]


def _run_spans(frame, starts, stops, dt: float) -> tuple:
    """每一段的起與迄（UTC 整數奈秒）：起＝第一列的時間，迄＝最後一列的時間再加一列（實際相隔的中位數）＝下一段的開頭，可以
    照抄進第②關的「迄（不含）」。"""
    t = pd.DatetimeIndex(frame['timestamp']).as_unit('ns').asi8
    step = int(round(float(dt) * 1e9))
    return t[starts], t[np.asarray(stops, dtype=np.int64) - 1] + step


def _local_ns(ns, timezone: str) -> list:
    return list(local_index(pd.to_datetime(np.asarray(ns, dtype=np.int64), utc=True), timezone).strftime('%Y-%m-%d %H:%M'))


def _minutes(ns_span) -> list:
    """長度（奈秒）→ 分鐘：整數分鐘寫整數（表格排序與顯示用）。"""
    out = []
    for v in np.asarray(ns_span, dtype=np.int64) / 6e10:
        m = round(float(v), 1)
        out.append(int(m) if m == int(m) else m)
    return out


def _band_hover(frame, modes: np.ndarray, value: str, dt: float, timezone: str, rows: np.ndarray) -> list:
    """「運轉狀態」那一格滑過的字：這一列所在那一段的「停機 起～迄（多久）」（九關更新 §3.3）。"""
    starts, stops = _runs(modes, value)
    a, b = _run_spans(frame, starts, stops, dt)
    texts = [f'{MODE_ZH.get(value, value)} {x}～{y}（{_span_text(m)}）'
             for x, y, m in zip(_local_ns(a, timezone), _local_ns(b, timezone), _minutes(b - a))]
    which = np.asarray(np.searchsorted(starts, rows, side='right'), dtype=np.int64) - 1
    return [texts[int(k)] for k in which]


def overview_figure(source, result: dict, trend_params, intervals: dict, *, max_points: int = MAX_POINTS,
                    audit: bool = False) -> go.Figure:
    """第②關的總覽圖（設計 §2.2）：上面 1～4 個參數的走勢（每個參數自己一格、自己的刻度；缺資料不連線），下面化驗點（只畫點、
    依分類分色），有運轉狀態欄時加運轉色帶、有兩種以上產品時加產品色帶（只顯示、不篩）；建模區間綠底、排除區間紅底。時間軸
    是當地時間；拖曳是左右框選時間（``dragmode='select'``）。AF7 審查頁（W3c §3.4）：``intervals`` 另可有 ``model_train``（藍底）、
    ``model_valid``（橘底）＝模型建模用與驗證用的批的期間；``audit=True`` 時化驗點的分類與滑過的字照審查頁的說法（lab_kind、
    AUDIT_HOVER）。預設行為不變。

    灰底與底色一次加進圖裡、每段一個（停機段橫跨所有走勢格，區間橫跨整張圖）：一段一段 ``add_vrect`` 的時間隨段數平方
    成長（修正回合 F1：690 天、400 段停機時要 10 分鐘；Rule 6）。使用者填的參數名與描述不拼進提示框的樣板。

    九關更新 §3.3（檢視 A3、B1、C17、D3、F5）：列數超過 ``max_points`` 時，走勢線每一格（``bin_rows`` 列）畫最低與最高兩點、放在
    真正發生的時間（停機列改成空之後才取）；「運轉狀態」那一格每一段停機、轉換至少一個記號（滑過寫起訖與多久），畫在運轉上面。
    有運轉狀態欄時，短暫停機看的是記號（停機列在線上是空的）；沒有時，看的是線往下掉的地方。"""
    tz = result['rule']['timezone']
    frame = source.frame
    size = bin_rows(len(frame), max_points)
    sub = frame.iloc[::size]  # 每一格的第一列（運轉狀態與產品色帶）
    x = local_index(sub['timestamp'], tz)
    every = local_index(frame['timestamp'], tz)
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
    # 停機與缺資料不連線、停機灰底（設計 §2.2；有運轉狀態欄時才知道哪裡停機）；資料的空檔也不連線（九關更新 §3.3 選做）
    dt = row_seconds(frame, source.sample_seconds)
    gaps = _gap_rows(frame, size, dt)
    for k, p in enumerate(params, 1):
        values = np.where(full_down, np.nan, frame[p].to_numpy(dtype=float))
        xs, ys = _with_breaks(every, _envelope(values, size), values, gaps, dt, max(1, int(max_points) // BREAK_SHARE))
        fig.add_trace(go.Scatter(x=xs, y=_finite(ys), mode='lines', name=p, showlegend=False,
                                 connectgaps=False, line={'width': 1, 'color': '#1d4ed8'},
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
        if column == 'mode':
            _mode_band(fig, frame, values, size, every, tz, dt, r)
        else:
            for value in sorted(set(values)):
                mask = values == value
                fig.add_trace(go.Scatter(x=x[mask], y=[0] * int(mask.sum()), mode='markers', name=f'產品 {value}',
                                         marker={'symbol': 'square', 'size': 9,
                                                 'color': PRODUCT_COLORS[products.index(value) % len(PRODUCT_COLORS)]},
                                         hovertemplate='%{fullData.name}<br>%{x}<extra></extra>'), row=r, col=1)
        fig.update_yaxes(visible=False, row=r, col=1)
    for key, color, opacity in (('modeling', '#16a34a', 0.10), ('excluded', '#dc2626', 0.14),
                                ('model_train', '#2563eb', 0.08), ('model_valid', '#f59e0b', 0.12)):
        for start, end in (intervals or {}).get(key) or []:
            shapes.append(dict(type='rect', xref='x', yref='paper', x0=local_text(start, tz), x1=local_text(end, tz),
                               y0=0, y1=1, fillcolor=color, opacity=opacity, line={'width': 0}))
    # 修正回合 1（V3-S2）：圖例離圖底固定 LEGEND_GAP_PX 像素（原本是圖區高的 6%：只畫 1 個參數時圖矮，放大後刻度第二行的日期被
    # 圖例蓋住）；legend.y 以圖區的高為 1，圖區的高就是 plot_px（height 扣掉上下邊界）
    fig.update_layout(height=plot_px + 70, margin={'l': 48, 'r': 12, 't': 40, 'b': 30}, shapes=shapes,
                      dragmode='select', selectdirection='h', legend={'orientation': 'h', 'y': -(LEGEND_GAP_PX / plot_px)},
                      uirevision=str(source.name))
    # 修正回合 3（RV2-S2）：時間刻度的字一律水平（tickangle 0，所有時間軸一起設）。放大到約 3～5 天寬時 plotly 會自動把刻度字轉 30 度，
    # 第二行的日期往下伸進圖例、被圖例的白底蓋住，加大 LEGEND_GAP_PX 救不了。代價：只在那一小段放大程度，最左邊兩個日期的字框左右
    # 會互碰（複驗在瀏覽器量到最多約 14 像素，日還讀得出來），比日期整行被蓋住好
    fig.update_xaxes(type='date', tickangle=0)
    return fig


def _mode_band(fig, frame, sampled: np.ndarray, size: int, every, tz: str, dt: float, row: int) -> None:
    """「運轉狀態」那一格（九關更新 §3.3；檢視 B1、D3、F5）：每一格的第一列照它的運轉狀態畫一個記號（``sampled``＝那些列的狀態）；
    停機、轉換另外在每一段的第一列加一個（用全部資料找的段：只看取樣到的列，短停機常常一個記號都沒有、圖例也沒有「停機」），
    滑過寫那一段的起訖與多久。畫的先後照 BAND_ORDER（停機最後畫、蓋在運轉上面）。"""
    modes = frame['mode'].astype(str).to_numpy()
    rank = {v: k for k, v in enumerate(BAND_ORDER)}
    for value in sorted(set(np.unique(modes).tolist()), key=lambda v: (rank.get(v, 0.5), v)):
        rows = np.flatnonzero(sampled == value) * size
        marker = {'symbol': 'line-ns-open', 'size': 9, 'color': BAND_COLORS.get(value)}
        # 修正回合 1（V3-S6 第 5 點）：「運轉」那條不出滑過的字（滑到短停機附近出來的才是停機或轉換的起訖）
        hover: dict = ({'hoverinfo': 'skip'} if value == 'steady'
                       else {'hovertemplate': '%{fullData.name}<br>%{x}<extra></extra>'})
        if value in SEGMENT_MODES:
            rows = np.union1d(rows, _runs(modes, value)[0])
            hover = {'customdata': _band_hover(frame, modes, value, dt, tz, rows),
                     'hovertemplate': '%{customdata}<extra></extra>'}
            marker['line'] = {'width': 2}  # 修正回合 1（V3-S6 第 5 點）：原本 1 像素寬、壓在綠色上，要放大約 6 倍才看得到
        if not len(rows):
            continue
        fig.add_trace(go.Scatter(x=every[rows], y=[0] * len(rows), mode='markers', name=MODE_ZH.get(value, value),
                                 marker=marker, **hover),
                      row=row, col=1)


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
    has_mode = bool(result['source'].get('has_mode_column'))
    parts = [f"可用 {int(by.get('usable', 0))}"]
    for code, label in SHORT_REASON:
        k = int(by.get(code, 0))
        if k or code in ALWAYS_SHOWN:
            parts.append(f'{label} {NO_MODE_UNKNOWN}' if code in ALWAYS_SHOWN and not has_mode else f'{label} {k}')
    head = f"例行化驗 {s['n_routine']} 筆（{'、'.join(parts)}）；加測 {s['n_extra']} 筆，一律不用"
    if s.get('n_invalid'):
        head += f"；無效值代碼 {s['n_invalid']} 筆"
    if s.get('n_unclassified'):
        head += f"；判斷不出例行時刻 {s['n_unclassified']} 筆"
    missing = f"缺例行 {s['n_missing_slots']} {per}"
    if not has_mode:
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


def used_with_stops(source, result: dict) -> dict:
    """可用的批裡，時窗含停機或轉換列的批（九關更新 §3.3；檢視 A4、B2、F5）：數時窗 [row_start, row_end) 裡模式不是穩態的列。
    **不用穩態比例小於 1 判斷**：穩態比例＝穩態列 ÷ 應有列數，只缺列、沒有停機也會小於 1。回 {批的 sample_id: (停機列數,
    其他不是穩態的列數)}，只列有的；沒有運轉狀態欄時是空的（系統認不出任何停機）。"""
    if not source.has_mode_column:
        return {}
    modes = source.frame['mode'].astype(str).to_numpy()
    down = np.r_[0, np.cumsum(modes == 'maintenance', dtype=np.int64)]
    other = np.r_[0, np.cumsum((modes != 'steady') & (modes != 'maintenance'), dtype=np.int64)]
    br = result['batch_rows']
    use = br[br['usable'].astype(bool)]
    out: dict = {}
    for sid, s, e in zip(use['sample_id'], use['row_start'], use['row_end']):
        if pd.isna(s) or pd.isna(e):
            continue
        a, b = int(down[int(e)] - down[int(s)]), int(other[int(e)] - other[int(s)])
        if a or b:
            out[str(sid)] = (a, b)
    return out


def used_with_stops_line(found: dict, result: dict) -> str | None:
    """第②④關批數那幾句的「照用但含停機的批」（九關更新 §3.3）；沒有這種批（或沒有運轉狀態欄）時 None。「不到 1 成」照這次規則
    的穩態門檻（至少 9 成在穩態）。"""
    if not found:
        return None
    a = sum(1 for down, _other in found.values() if down)
    tenths = f"{round((1.0 - float(result['rule']['min_steady'])) * 10, 3):g}"
    return (f'可用的批裡，有 {a} 批的時窗含停機的列、{len(found) - a} 批只含轉換的列（合計不到 {tenths} 成，所以照用）；這幾批的'
            '平均、最大、最小、全距、標準差會被那幾列帶著走。不想用，把那幾段時間框成排除區間。')


def stop_summary(source, timezone: str | None = None, *, max_points: int = MAX_POINTS) -> dict | None:
    """第②關圖下「這份資料標了停機 k 段…」與停機段清單的資料（九關更新 §3.3；檢視 D3、F5）：用全部資料找的停機段（和灰底同一種
    找法），不受灰底上限。沒有運轉狀態欄時 None。

    Returns:
        k（段數）、items（起、迄〔當地，迄＝下一列的開頭，不含〕、minutes、span〔白話長度〕；超過 STOP_LIST_MAX 段時只留最短的這麼多段，依起排）、
        truncated、shortest、longest（分鐘）、bin_minutes（圖上一格多久；每一列都畫時 None）、short_k（短於一格的段數）、
        transition_hours（轉換各段合計幾小時）。
    """
    if not source.has_mode_column:
        return None
    tz = str(timezone or source.timezone or 'UTC')
    frame = source.frame
    dt = row_seconds(frame, source.sample_seconds)
    modes = frame['mode'].astype(str).to_numpy()
    starts, stops = _runs(modes, 'maintenance')
    a, b = _run_spans(frame, starts, stops, dt)
    minutes = _minutes(b - a)
    t0, t1 = _runs(modes, 'transition')
    ta, tb = _run_spans(frame, t0, t1, dt)
    size = bin_rows(len(frame), max_points)
    bin_minutes = size * dt / 60.0 if size > 1 else None
    order = sorted(range(len(minutes)), key=lambda i: (minutes[i], i))[:STOP_LIST_MAX]
    keep = sorted(order)
    begin, end = _local_ns(a[keep], tz), _local_ns(b[keep], tz)
    return {'k': len(minutes),
            'items': [{'start': x, 'end': y, 'minutes': minutes[i], 'span': _span_text(minutes[i])}
                      for x, y, i in zip(begin, end, keep)],
            'truncated': len(minutes) > STOP_LIST_MAX, 'shortest': min(minutes) if minutes else None,
            'longest': max(minutes) if minutes else None, 'bin_minutes': bin_minutes,
            'short_k': 0 if bin_minutes is None else sum(1 for m in minutes if m < bin_minutes),
            'transition_hours': float(np.sum(tb - ta)) / 3.6e12}


def stop_line(summary: dict) -> str:
    """「這份資料標了停機 k 段（最短 …、最長 …；短於圖上一格〔約 X〕的 m 段），轉換（開機後還沒穩，或換線過渡）共 … 小時。」"""
    trans = f"轉換（開機後還沒穩，或換線過渡）共 {round(summary['transition_hours'], 1):g} 小時"
    if not summary['k']:
        return f'這份資料標了停機 0 段，{trans}。'
    detail = f"最短 {_span_text(summary['shortest'])}、最長 {_span_text(summary['longest'])}"
    if summary['bin_minutes'] is not None:
        detail += f"；短於圖上一格〔約 {_span_text(summary['bin_minutes'])}〕的 {summary['short_k']} 段"
    return f"這份資料標了停機 {summary['k']} 段（{detail}），{trans}。"


def resolution_line(source, *, max_points: int = MAX_POINTS) -> str:
    """第②關圖下的解析度一句（九關更新 §3.3；檢視 C17、F5 (d)）：一格多久用製程列實際相隔的中位數算。有運轉狀態欄時，短停機
    看的是記號（停機列在線上是空的）；沒有時，看的是線往下掉的地方（檢視 B1 查核：不要寫成「短暫掉下去也看得到」那麼滿）。"""
    frame = source.frame
    dt = row_seconds(frame, source.sample_seconds)
    size = bin_rows(len(frame), max_points)
    if size > 1:
        head = (f'這張圖每條線最多畫 {int(max_points):,} 個時間格：這份資料約每 {_span_text(size * dt / 60.0)}一格，每格只畫'
                '最高與最低兩點；計算一律用全部資料。')
    else:
        head = f'這張圖每一列都有畫（約每 {_span_text(dt / 60.0)}一列）；計算一律用全部資料。'
    if source.has_mode_column:
        return head + '短的停機看「運轉狀態」那一格的記號（滑過有起訖時間），或看下面的停機段清單。'
    return head + '這份資料沒有運轉狀態欄：系統認不出停機，短暫停機要看走勢線往下掉的地方（每一格的最低點都有畫）。'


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
