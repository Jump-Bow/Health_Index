"""以化驗切批（2026-10 AF2；施工圖 docs/handoff/specs/W3a.md 第 2.1 版；設計 docs/handoff/designs/analyst_flow/design_v1.md §2.3）。

用途：資料分析師的品質建模流程——每筆例行化驗（Y）配取樣前一段製程資料（X）當一批（精靈第②④關；畫面在 AF3）。
- **例行規則 ``lab-v1``**（W3a §3.2）：先用整份有效化驗的取樣時刻估一個例行時刻 φ0，時段的分界 b0＝φ0 − 容許；每個時段用
  「前 30 個時段每個時段最早的一筆」估例行時刻（不夠就用最近 10 筆、資料開頭用最早 10 筆），相鄰時段的例行時刻接著走；
  例行時刻前後容許內最接近的一筆是例行，其餘有效化驗是加測（一律不用、照列），無效值代碼另標 invalid。
- **批的範圍**（W3a §4.6）：``'fixed'``＝化驗前固定 N 小時；``'between'``＝兩次例行化驗之間（一筆化驗對一段、段與段不重疊、
  相鄰時段之間不漏）。製程到取樣的延遲 d 兩種都套（時窗整段往前移 d）。取到的每一列所代表的時間都在 [a, b) 裡。
- **每批檢查**（W3a §4.7）：在不在建模區間、碰不碰排除區間、是不是停機中取樣、每個參數的有效筆數、穩態比例、跨產品；
  主要原因照固定的優先順序，全部原因另列。
- **分割點**（W3a §4.8）：只看可用批的取樣時間（不看化驗值、不看 Gold），前 8 成建模、後 2 成驗證；和驗證批共用製程列的
  建模批從建模側拿掉；驗證期框選排除的批另外揭露；指紋讓之後的批數得出「看過驗證成績後改過幾次設定」。

確定性（Rule 5）：時段、格號、目標時刻一律整數奈秒，不用亂數；直方圖的環形用 ``np.roll``；取列與「找某時刻那一列」一律
``np.searchsorted``（不用任何補值寫法，``tests/test_outage_events.py`` 的掃描會擋）。``lab-v1`` 的定義以 W3a §3.2 為準。
隔離：本模組屬 batch_avm 套件——主告警路徑不得 import（隔離測試鎖）。只 import numpy、pandas、標準庫、``..config``；
時區解析與取值方式的白話在函式內取 ``..deploy.data_workspace``（方向是批次 → 共用）。
以化驗切批的函式（``lab_batches``、``lab_windows``、``classify_lab_samples``、``select_in_intervals``、``assign_routine``）
只能在本檔與 ``recipe.py`` 裡被呼叫；精靈、審查頁、即時一律經 ``recipe.apply_recipe``（W3a §4.9 不變式 3，T-W3a-24 鎖）。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import pandas as pd

from ..config import DEFAULT

# ---------------------------------------------------------------- 常數（W3a §4.10：代碼與字串不得改）
ALGORITHM = 'lab-v1'
PHASE_BINS = 24
NICE_CADENCES = (1, 2, 3, 5, 10, 15, 20, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 2880, 10080)  # 分鐘
CLOSE_MINUTES = 120        # earlier_close、n_extra_near_routine、成對統計用；只是診斷，不進配方、不影響切批（暫定）
#                            實際用 min(CLOSE_MINUTES, 例行間隔/12)（_close_ns；一天時不變）：例行間隔 20 分鐘時「之前 2 小時內
#                            還有化驗」每一批都成立，沒有意義（2026-11 AF2 修正回合 F1）
BOUNDARY_MINUTES = 60      # 分界附近比例的寬度（只是診斷，暫定）；實際用 min(BOUNDARY_MINUTES, 例行間隔/24)（_boundary_ns；
#                            一天時不變）：寫死 60 分鐘時，例行間隔 20 分～4 小時的規律資料 100% 被算成「在分界附近」（F1）
BOUNDARY_WARN_FRAC = 0.10  # 分界附近比例超過這個值就提醒 near_period_boundary（只是診斷，暫定）
TWO_PEAK_TOGETHER_FRAC = 0.5  # 兩峰提醒：有第二峰取樣的時段裡，至少這個比例也有第一峰的取樣 → 兩個時刻同時出現（一天兩次例行）；
#                               否則是先後出現（例行時刻中途換過）。只決定提醒的句子，不影響切批（暫定；F2）
EXTRA_DAY_MINUTES = 30     # b0 離 00:00 不超過這幾分鐘（環形距離）、例行間隔 24 小時時，記號寫「同一天」（W3a §3.4，暫定）
EXTRA_TEXT = {  # 「同一天另有加測」記號的說明句（W3a §3.4；AF3、AF7 用同一句，不另寫）
    'day': '同一天另有 {n} 筆化驗（{items}）；帶記號不代表例行那筆有錯。',
    'period': '同一時段（{start} 起的 {length}）另有 {n} 筆化驗（{items}）；帶記號不代表例行那筆有錯。',
    'after': '例行後 {m} 分鐘，值 {v}',
    'before': '例行前 {m} 分鐘，值 {v}',
    'same': '和例行同時，值 {v}',
}
KEEPABLE = ('usable', 'not_steady', 'cross_product')
PRECEDENCE = ('no_previous', 'gap_too_long', 'outside_intervals', 'in_excluded', 'sampled_in_shutdown', 'incomplete',
              'not_steady', 'cross_product')
REASON_TEXT = {  # 原因代碼與白話（W3a §4.4；代碼不得改，白話 AF3 可再潤）。{欄位} 用 reason_text() 填，不要自己組
    'usable': '可用',
    'extra': '加測，未使用',
    'invalid': '化驗值是無效值代碼，未使用',
    'unclassified': '有化驗值的{days}少於 {min_n} {unit}，判斷不出例行時刻，未使用',
    'no_previous': '兩次化驗之間：這是第一筆例行化驗，前面沒有例行化驗，算不出這一段，未使用',
    'gap_too_long': ('兩次化驗之間：和上一筆例行化驗相隔 {gap_hours:.0f} 小時（中間缺例行或停機），這一段比其他段長、'
                     '統計量不可比，未使用'),
    # {window}：化驗前 N 小時；設了延遲 d 時是化驗前 d～d+N 小時；選「兩次例行化驗之間」時是兩次化驗之間那一段
    'outside_intervals': '時窗（{window}）沒有整段落在建模區間內，未使用',
    'in_excluded': '時窗或取樣時間碰到排除區間，未使用',
    'sampled_in_shutdown': '停機中取樣，未使用',
    'incomplete': '製程資料不完整，未使用',
    'not_steady': '批內含停機或開機穩定期，未使用',
    'cross_product': '跨產品，未使用',
}
WARNING_CODES = ('two_peaks', 'routine_gap_with_samples', 'near_period_boundary', 'too_few_samples', 'stamp_assumed',
                 'value_kind_unconfirmed', 'no_mode_column')
EXTENTS = ('fixed', 'between')
STAMPS = ('start', 'end', 'instant')
_NS_PER_MIN = 60 * 10**9
_NS_PER_HOUR = 60 * _NS_PER_MIN
_BOX_ONLY = frozenset({'in_excluded', 'outside_intervals'})
_RULE_KEYS = ('kind', 'routine', 'timezone', 'cadence_minutes', 'extent', 'window_minutes', 'delay_minutes', 'tol_frac',
              'trailing_periods', 'min_n', 'recent_n', 'per_param_min', 'min_steady', 'trim_frac')


def _ns(minutes: float) -> int:
    """分鐘 → 整數奈秒（四捨五入；1440 分鐘＝86 400 000 000 000 奈秒，浮點表示是精確的）。"""
    return int(round(float(minutes) * _NS_PER_MIN))


def _real(name: str, what: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f'{what}（{name}）要是數字。')
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f'{what}（{name}）要是有限的數字。')
    return out


def _whole(name: str, what: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)) \
            or not float(value).is_integer():
        raise ValueError(f'{what}（{name}）要是整數。')
    return int(value)


# ---------------------------------------------------------------- 資料結構（W3a §4.1、§4.2）

@dataclass(frozen=True)
class LabRule:
    """以化驗切批的規則（設計 §2.3、§2.8；lab-v1）。全部確定性。畫面的「例行時刻前後幾小時」＝tol_frac × 例行間隔。"""
    timezone: str                      # 例行時刻用哪個時區算（資料版本 mapping['timezone']；示範資料 'UTC'）
    cadence_minutes: float = 1440.0    # 例行間隔
    extent: str = 'fixed'              # 批的範圍：'fixed'＝化驗前固定 N 小時；'between'＝兩次例行化驗之間（§4.6）
    window_minutes: float | None = 1440.0  # 'fixed' 的每批長度（預設＝例行間隔）；'between' 時一定是 None（不用）
    delay_minutes: float = 0.0         # 製程到取樣的延遲（§4.6；兩種範圍都套）
    tol_frac: float = 1 / 6            # 例行時刻 ± 例行間隔 × tol_frac 內才可能是例行（24 小時 → ±4 小時）
    trailing_periods: int = 30
    min_n: int = 5
    recent_n: int = 10
    per_param_min: float = 0.9         # 每個參數至少幾成有效
    min_steady: float = 0.9            # 至少幾成在穩態
    trim_frac: float = 0.0             # lab-v1 固定 0（化驗批不修剪頭尾，設計 §1.3 第 6 點）
    kind: str = 'lab'
    routine: str = 'phase_anchor'

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)
        if not isinstance(self.timezone, str) or not self.timezone.strip():
            raise ValueError('例行時刻要用哪個時區算沒有記錄，請選時區。')
        put('cadence_minutes', _real('cadence_minutes', '例行間隔', self.cadence_minutes))
        if self.cadence_minutes <= 0:
            raise ValueError('例行間隔（cadence_minutes）要大於 0 分鐘。')
        if self.extent not in EXTENTS:
            raise ValueError('批的範圍只能是化驗前固定 N 小時或兩次例行化驗之間。')
        if self.extent == 'between':
            if self.window_minutes is not None:
                raise ValueError('兩次例行化驗之間不用每批長度，請留空。')
        else:
            if self.window_minutes is None:
                raise ValueError('選「化驗前固定 N 小時」時要填每批長度（window_minutes，大於 0 分鐘）。')
            put('window_minutes', _real('window_minutes', '每批長度', self.window_minutes))
            if self.window_minutes is None or self.window_minutes <= 0:
                raise ValueError('選「化驗前固定 N 小時」時要填每批長度（window_minutes，大於 0 分鐘）。')
        put('delay_minutes', _real('delay_minutes', '製程到取樣的延遲', self.delay_minutes))
        if self.delay_minutes < 0:
            raise ValueError('製程到取樣的延遲不能是負的。')
        put('tol_frac', _real('tol_frac', '例行時刻前後的容許比例', self.tol_frac))
        if not 0 < self.tol_frac < 0.5:
            raise ValueError('例行時刻前後的容許比例（tol_frac）要大於 0、小於 0.5。')
        put('trailing_periods', _whole('trailing_periods', '估例行時刻用的時段數', self.trailing_periods))
        if self.trailing_periods < 1:
            raise ValueError('估例行時刻用的時段數（trailing_periods）至少 1 個。')
        put('min_n', _whole('min_n', '最少筆數', self.min_n))
        put('recent_n', _whole('recent_n', '最近幾筆', self.recent_n))
        if not 1 <= self.min_n <= self.recent_n:
            raise ValueError('估例行時刻的最少筆數（min_n）至少 1，而且不能多於最近幾筆（recent_n）。')
        put('per_param_min', _real('per_param_min', '每個參數至少幾成有效', self.per_param_min))
        if not 0 < self.per_param_min <= 1:
            raise ValueError('每個參數至少幾成有效（per_param_min）要大於 0、不超過 1。')
        put('min_steady', _real('min_steady', '至少幾成在穩態', self.min_steady))
        if not 0 < self.min_steady <= 1:
            raise ValueError('至少幾成在穩態（min_steady）要大於 0、不超過 1。')
        put('trim_frac', _real('trim_frac', '修剪頭尾的比例', self.trim_frac))
        if self.trim_frac != 0.0:
            raise ValueError('化驗批這一版不修剪頭尾。')
        if self.kind != 'lab' or self.routine != 'phase_anchor':
            raise ValueError("這一版的切批規則只認得 kind='lab'、routine='phase_anchor'。")

    def to_dict(self) -> dict:
        """JSON 安全（數字照 float／int；鍵的順序固定）。"""
        return {k: getattr(self, k) for k in _RULE_KEYS}

    @classmethod
    def from_dict(cls, d: dict) -> 'LabRule':
        """鍵不多不少；檢查同 ``__post_init__``。"""
        if not isinstance(d, dict):
            raise ValueError('切批規則要是一組設定。')
        extra = sorted(str(k) for k in set(d) - set(_RULE_KEYS))
        if extra:
            raise ValueError(f"切批規則有這一版不認得的項目：{'、'.join(extra)}。")
        missing = sorted(set(_RULE_KEYS) - set(d))
        if missing:
            raise ValueError(f"切批規則少了這些項目：{'、'.join(missing)}。")
        return cls(**d)


@dataclass(frozen=True, eq=False)     # eq=False：欄位有 DataFrame，預設的 == 會比 DataFrame 而出錯（審查 B）
class LabSource:
    """一台機台的製程列＋一個化驗項目的化驗紀錄＋切批要知道的中繼資料（只讀；建好後不要改 DataFrame）。"""
    kind: str                 # 'workspace' | 'demo'
    name: str                 # 'ws-<id>-m<k>' 或示範資料名
    machine: str
    item: str                 # 化驗項目名稱（資料版本宣告的 item；示範資料 'Y'）
    unit: str | None          # 化驗值單位（示範資料 None）
    frame: pd.DataFrame       # 這台機台的製程列，依時間嚴格遞增：timestamp（datetime64[ns, UTC]）、grade_label、mode、各參數
    x_columns: tuple          # 可用的製程參數
    samples: pd.DataFrame     # sample_time（UTC）、value、status（'valid'／'invalid_code'）、source_file、source_row
    sample_seconds: float     # 製程列的取樣間隔
    timezone: str | None      # 資料版本 mapping['timezone']（原字串）；示範資料 'UTC'
    stamp: str                # 'start' | 'end' | 'instant'（§4.6）
    stamp_recorded: bool      # False＝取值方式沒記錄、照 'start'（Q6）
    value_kind: str | None
    value_kind_confirmed: bool | None
    time_source: str          # 'row'（化驗時間＝那一列的時間）| 'exact'
    has_mode_column: bool
    units: dict               # 參數 → 單位（示範資料 {}）
    descriptions: dict        # 參數 → 點位描述
    snapshot_id: str | None
    data_sha256: str | None
    title: str | None


_SOURCE_META = ('kind', 'name', 'machine', 'item', 'unit', 'sample_seconds', 'timezone', 'stamp', 'stamp_recorded',
                'value_kind', 'value_kind_confirmed', 'time_source', 'has_mode_column', 'snapshot_id', 'data_sha256',
                'title')


# ---------------------------------------------------------------- 牆鐘、例行時刻、指派、找列（W3a §3.2、§4.6）

def wall_clock_ns(times_utc, timezone: str) -> np.ndarray:
    """有時區的時間 → ``timezone`` 的當地牆鐘（整數奈秒；W3a §3.2 第 2 步，先 ``as_unit('ns')``）。

    Raises:
        ValueError: 時間沒有時區（程式錯誤）；時區名稱不認得（``_zone`` 的白話）。
    """
    from ..deploy.data_workspace import _zone
    idx = pd.DatetimeIndex(times_utc)
    zone = _zone(timezone)
    if len(idx) == 0:
        return np.empty(0, dtype=np.int64)
    if idx.tz is None:
        raise ValueError('化驗的取樣時間要有時區（程式錯誤）。')
    return np.asarray(idx.as_unit('ns').tz_convert(zone).tz_localize(None).as_unit('ns').asi8, dtype=np.int64)


def _circular_score(bins: np.ndarray) -> np.ndarray:
    """24 格環形直方圖的分數＝本格＋左右兩格（``np.roll``：位置 k 放的是 counts[k−1]）。"""
    counts = np.bincount(bins, minlength=PHASE_BINS)
    return counts + np.roll(counts, 1) + np.roll(counts, -1)


def _median_near(ph: np.ndarray, bins: np.ndarray, k: int, c: int) -> int:
    """第 k 格前後 2 格內各樣本的環形下中位數（整數奈秒，[0, c)）。"""
    d: np.ndarray = (bins - k) % PHASE_BINS
    sel = ph[np.minimum(d, PHASE_BINS - d) <= 2]
    center = ((2 * k + 1) * c) // (2 * PHASE_BINS)
    dev = np.sort(((sel - center + c // 2) % c) - c // 2)
    return int((center + dev[(dev.size - 1) // 2]) % c)


def routine_phase(phases_ns, cadence_ns) -> int | None:
    """例行時刻（牆鐘在一個例行間隔裡的位置，整數奈秒）；24 格環形直方圖，分數＝本格＋左右兩格，同分取格號小的；
    再取那一格前後 2 格內各樣本的環形下中位數。沒有樣本回 None（W3a §3.2 的寫法）。"""
    ph = np.asarray(phases_ns, dtype=np.int64)
    if ph.size == 0:
        return None
    c = int(cadence_ns)
    bins = (ph * PHASE_BINS) // c
    k = int(np.argmax(_circular_score(bins)))  # 第一個最大值＝格號最小
    return _median_near(ph, bins, k, c)


def assign_routine(wall_ns, targets_ns, tol_ns) -> np.ndarray:
    """依目標時刻的順序，每個目標取一筆：還沒被用過、|w−τ| ≤ tol 的樣本裡最近的；同距離取 w 小的，再取輸入順序在前的。
    回每個樣本對到第幾個目標（沒對到 −1）。每筆最多對到一個目標。候選用 ``np.searchsorted`` 在依 w 穩定排序的陣列上找。"""
    w = np.asarray(wall_ns, dtype=np.int64)
    targets = np.asarray(targets_ns, dtype=np.int64)
    tol = int(tol_ns)
    order = np.argsort(w, kind='stable')
    ws = w[order]
    used = np.zeros(w.size, dtype=bool)   # 依排序後的位置
    out = np.full(w.size, -1, dtype=np.int64)
    for k, tau in enumerate(targets.tolist()):
        lo = int(np.searchsorted(ws, tau - tol, side='left'))
        hi = int(np.searchsorted(ws, tau + tol, side='right'))   # 含端點
        if lo >= hi:
            continue
        cand = np.arange(lo, hi)[~used[lo:hi]]
        if cand.size == 0:
            continue
        j = int(cand[np.lexsort((cand, ws[cand], np.abs(ws[cand] - tau)))[0]])
        used[j] = True
        out[order[j]] = k
    return out


def row_at(process_times_ns, x_ns, *, stamp: str, sample_seconds: float) -> np.ndarray:
    """代表時刻 x 的那一列（W3a §4.6；向量化，找不到的位置回 −1）。``start``、``instant``：g ≤ x 的最後一列（要 x − g ≤ 2Δ）；
    ``end``：g > x 的第一列（這一列代表 [g−Δ, g) 含 x；要 g − x ≤ 2Δ）。終點標記一定要分開寫（W3a §4.6）。"""
    g = np.asarray(process_times_ns, dtype=np.int64)
    x = np.asarray(x_ns, dtype=np.int64)
    if stamp not in STAMPS:
        raise ValueError(f'不認得的時間標記：{stamp!r}（程式錯誤）。')
    two = 2 * int(round(float(sample_seconds) * 1e9))
    n = g.size
    if n == 0:
        return np.full(x.shape, -1, dtype=np.int64)
    if stamp == 'end':
        i = np.searchsorted(g, x, side='right')
        ok = (i < n) & (g[np.minimum(i, n - 1)] - x <= two)
    else:
        i = np.searchsorted(g, x, side='right') - 1
        ok = (i >= 0) & (x - g[np.maximum(i, 0)] <= two)
    return np.where(ok, i, -1).astype(np.int64)


# ---------------------------------------------------------------- 文字小工具

def _hhmm(ns: int) -> str:
    """例行間隔裡的位置（奈秒）→ HH:MM。"""
    minutes = int(round(ns / _NS_PER_MIN))
    return f'{(minutes // 60) % 24:02d}:{minutes % 60:02d}'


def _length_text(minutes: float) -> str:
    """時間長度的白話：整小時寫「24 小時」，否則寫「20 分鐘」。"""
    if float(minutes) % 60 == 0:
        return f'{int(float(minutes) // 60)} 小時'
    return f'{round(float(minutes), 1):g} 分鐘'


def _per_text(cadence_minutes: float) -> str:
    """「天」或「個例行間隔」（例行間隔不是 24 小時時，W3a §4.3、§4.4、§4.5）。"""
    return '天' if float(cadence_minutes) == 1440.0 else '個例行間隔'


def _span_text(minutes: float) -> str:
    """時間長度的白話（四捨五入到分鐘）：整小時「6 小時」、不到 1 小時「5 分鐘」、其他「24 小時 5 分鐘」（F7）。"""
    m = int(math.floor(abs(float(minutes)) + 0.5))
    if m % 60 == 0:
        return f'{m // 60} 小時'
    if m < 60:
        return f'{m} 分鐘'
    return f'{m // 60} 小時 {m % 60} 分鐘'


def _close_ns(c: int) -> int:
    """「之前不久」的範圍：min(CLOSE_MINUTES, 例行間隔/12)（整數奈秒；一天時就是 120 分鐘；F1）。"""
    return min(CLOSE_MINUTES * _NS_PER_MIN, int(c) // 12)


def _boundary_ns(c: int) -> int:
    """分界附近的寬度：min(BOUNDARY_MINUTES, 例行間隔/24)（整數奈秒；一天時就是 60 分鐘；F1）。"""
    return min(BOUNDARY_MINUTES * _NS_PER_MIN, int(c) // PHASE_BINS)


def _position_text(ns: int, c: int) -> str:
    """例行間隔裡的位置的白話：例行間隔是一天時寫像時鐘的「約 04:00」；不是一天時寫「每個例行間隔（20 分鐘）裡的第
    16.7 分鐘」（設計 §2.3：示範資料是「在 20 分鐘裡的第幾分」；F1）。"""
    if int(c) == 1440 * _NS_PER_MIN:
        return f'約 {_hhmm(ns)}'
    return f'每個例行間隔（{_length_text(c / _NS_PER_MIN)}）裡的第 {round((int(ns) % int(c)) / _NS_PER_MIN, 1):g} 分鐘'


def _same_day(cadence_minutes: float, b0_minutes: float | None) -> bool:
    """記號叫「同一天」還是「同一時段」（W3a §3.4）：例行間隔一天、而且 b0 離 00:00 不超過 EXTRA_DAY_MINUTES 分鐘（環形）。"""
    return float(cadence_minutes) == 1440.0 and b0_minutes is not None \
        and min(b0_minutes % 1440.0, 1440.0 - b0_minutes % 1440.0) <= EXTRA_DAY_MINUTES


def _marker_name(cadence_minutes: float, b0_minutes: float | None) -> str:
    """「同一天另有加測」記號在這份資料上的名稱（與 EXTRA_TEXT 同一個規則，_same_day）。"""
    return '「同一天另有加測」' if _same_day(cadence_minutes, b0_minutes) else '「同一時段另有加測」'


def _value_text(v: float) -> str:
    return format(float(v), 'g')


def reason_text(code: str, rule: LabRule, *, gap_hours: float | None = None, rows: int | None = None) -> str:
    """原因代碼的白話（``REASON_TEXT`` 填好欄位；W3a §4.4）：例行間隔不是 24 小時時「天」改「個例行間隔」；
    ``outside_intervals`` 依批的範圍與延遲寫時窗；``incomplete`` 在 ``rows == 0`` 時寫「時窗內沒有製程資料」。"""
    day = float(rule.cadence_minutes) == 1440.0
    if code == 'unclassified':
        return REASON_TEXT[code].format(days='日子' if day else '例行間隔', min_n=rule.min_n, unit='天' if day else '個')
    if code == 'gap_too_long':
        return REASON_TEXT[code].format(gap_hours=float('nan') if gap_hours is None else float(gap_hours))
    if code == 'outside_intervals':
        if rule.extent == 'between':
            window = '兩次化驗之間那一段'
        elif rule.window_minutes is not None and rule.delay_minutes:
            lo, hi = rule.delay_minutes, rule.delay_minutes + rule.window_minutes
            whole = int(math.floor(lo + 0.5)) % 60 == 0 and int(math.floor(hi + 0.5)) % 60 == 0
            window = (f'化驗前 {int(math.floor(lo + 0.5)) // 60}～{int(math.floor(hi + 0.5)) // 60} 小時' if whole
                      else f'化驗前 {_span_text(lo)}～{_span_text(hi)}')
        else:
            window = f'化驗前 {_span_text(rule.window_minutes or 0.0)}'
        return REASON_TEXT[code].format(window=window)
    if code == 'incomplete' and rows == 0:
        return '時窗內沒有製程資料，未使用'
    return REASON_TEXT[code]


def _iso(ns: int) -> str:
    return pd.Timestamp(int(ns), tz='UTC').isoformat()


def _warning(code: str, text: str) -> dict:
    return {'code': code, 'text': text}


def _sort_warnings(items: list) -> list:
    rank = {c: i for i, c in enumerate(WARNING_CODES)}
    return sorted(items, key=lambda w: rank.get(w['code'], len(rank)))


def _valid_times(samples: pd.DataFrame) -> np.ndarray:
    """有效化驗的取樣時間（UTC 整數奈秒，依時間）。"""
    if samples is None or len(samples) == 0:
        return np.empty(0, dtype=np.int64)
    t = pd.DatetimeIndex(samples['sample_time'])
    if t.tz is None:
        raise ValueError('化驗的取樣時間要有時區（程式錯誤）。')
    ok = (samples['status'] == 'valid').to_numpy()
    return np.sort(np.asarray(t.as_unit('ns').asi8, dtype=np.int64)[ok], kind='stable')


# ---------------------------------------------------------------- 例行間隔的建議值與兩峰提醒（W3a §3.3）

def _suggest_cadence(gaps_minutes: np.ndarray) -> float | None:
    """相鄰化驗相隔時間去掉 0、去掉比中位數一半還短的，取中位數，再取最接近的常見間隔（log 距離，同距離取小的；Q4）。"""
    g = gaps_minutes[gaps_minutes > 0]
    if g.size == 0:
        return None
    m = float(np.median(g))
    x = float(np.median(g[g >= m / 2]))
    d = np.abs(np.log(np.asarray(NICE_CADENCES, dtype=float)) - math.log(x))
    return float(NICE_CADENCES[int(np.argmin(d))])


def _signed_offset(x_ns: np.ndarray, ref_ns: int, c: int) -> np.ndarray:
    """相對 ref 的環形偏移，落在 (−c/2, c/2]（整數奈秒）。"""
    y = (np.asarray(x_ns, dtype=np.int64) - int(ref_ns)) % c
    return np.where(y > c // 2, y - c, y)


def routine_overview(samples, *, cadence_minutes, timezone, tol_frac=None, two_peak_ratio=None, min_n=None,
                     trailing_periods=None) -> dict:
    """第②關的化驗取樣時刻總覽（W3a §3.3；只用有效化驗、只看取樣時刻，不看化驗值）。

    兩峰提醒分兩種句子（2026-11 AF2 修正回合 F2）：兩個常見時刻**同時出現**（有第二峰取樣的時段裡，至少
    ``TWO_PEAK_TOGETHER_FRAC`` 也有第一峰的取樣＝一天兩次例行）時照原句（剛好相隔半個例行間隔才建議改例行間隔）；**先後出現**
    （例行時刻中途換過）時改說大約從哪天起由哪個時刻改成哪個時刻、系統會用前 ``trailing_periods`` 個時段跟著換、這段期間可能
    選錯，**不建議改例行間隔**。分界附近的寬度與「之前不久」的範圍隨例行間隔縮放（``_boundary_ns``、``_close_ns``；F1）。

    Returns:
        dict：``suggested_cadence_minutes``（建議例行間隔，有效化驗少於 2 筆 None）、``gap_minutes``（相鄰兩筆相隔幾分鐘）、
        ``phase_counts``（24 個整數：取樣時刻在目前例行間隔的 24 格直方圖）、``bin_minutes``、``b0_minutes``（時段的分界，
        §3.2 第 3 步）、``two_peak``（warn、reason、peak1_minutes、peak2_minutes、s1、s2、ratio、pattern〔'together'／
        'sequential'／None〕、together_frac、change_local〔先後出現時大約從何時換，當地 YYYY-MM-DD HH:MM〕、from_minutes、
        to_minutes）、``pairs``（成對統計：n_pairs、n_single、ref_minutes、first_median_minutes、second_median_minutes）、
        ``near_boundary_frac``、``warnings``（two_peaks、near_period_boundary）。全部是 JSON 安全的 Python 型別。
    """
    tol_frac = DEFAULT.lab_routine_tol_frac if tol_frac is None else float(tol_frac)
    ratio = DEFAULT.lab_two_peak_ratio if two_peak_ratio is None else float(two_peak_ratio)
    min_n = DEFAULT.lab_phase_min_n if min_n is None else int(min_n)
    trailing = DEFAULT.lab_phase_trailing_periods if trailing_periods is None else int(trailing_periods)
    c = _ns(cadence_minutes)
    if c <= 0:
        raise ValueError('例行間隔要大於 0 分鐘。')
    tol = int(round(tol_frac * c))
    t = _valid_times(samples)
    w = wall_clock_ns(pd.to_datetime(t, utc=True), timezone) if t.size else np.empty(0, dtype=np.int64)
    gaps = np.diff(t) / _NS_PER_MIN
    ph: np.ndarray = w % c
    bins: np.ndarray = (ph * PHASE_BINS) // c
    counts = np.bincount(bins, minlength=PHASE_BINS)
    phi0 = routine_phase(ph, c)
    b0 = None if phi0 is None else (phi0 - tol) % c
    out: dict = {
        'suggested_cadence_minutes': _suggest_cadence(gaps),
        'gap_minutes': [float(x) for x in gaps],
        'phase_counts': [int(x) for x in counts],
        'bin_minutes': c / PHASE_BINS / _NS_PER_MIN,
        'b0_minutes': None if b0 is None else b0 / _NS_PER_MIN,
    }
    warns: list = []
    enough = t.size >= 2 * min_n
    peak: dict = {'warn': False, 'reason': None if enough else 'too_few', 'peak1_minutes': None,
                  'peak2_minutes': None, 's1': None, 's2': None, 'ratio': None, 'pattern': None, 'together_frac': None,
                  'change_local': None, 'from_minutes': None, 'to_minutes': None}
    if enough and b0 is not None:
        score = _circular_score(bins)
        k1 = int(np.argmax(score))
        dist = np.minimum((np.arange(PHASE_BINS) - k1) % PHASE_BINS, (k1 - np.arange(PHASE_BINS)) % PHASE_BINS)
        far = np.flatnonzero(dist >= 3)
        k2 = int(far[np.argmax(score[far])])
        s1, s2 = int(score[k1]), int(score[k2])
        warn = s2 > 0 and s2 >= math.ceil(ratio * s1 - 1e-9)
        p1 = _median_near(ph, bins, k1, c)
        p2 = _median_near(ph, bins, k2, c) if s2 > 0 else None
        peak.update(warn=bool(warn), peak1_minutes=p1 / _NS_PER_MIN,
                    peak2_minutes=None if p2 is None else p2 / _NS_PER_MIN, s1=s1, s2=s2,
                    ratio=(s2 / s1) if s1 else None)
        if warn and p2 is not None:  # 沒有提醒時 pattern 等只在提醒時才有意義的鍵留 None（G3：重量那一小群不能被標成同時出現）
            peak.update(_peak_pattern(w, bins, k1, k2, p1, p2, b0, c))
            if peak['pattern'] == 'together':
                warns.append(_warning('two_peaks', _two_peak_text(p1, p2, s2 / s1, c)))
            else:
                warns.append(_warning('two_peaks', _moved_text(peak, c, trailing)))
    out['two_peak'] = peak
    out['pairs'] = _pairs(t, w, phi0, b0, c)
    frac = None
    if enough and b0 is not None:
        y: np.ndarray = (w - b0) % c
        width = _boundary_ns(c)
        frac = float(np.mean(np.minimum(y, c - y) < width))
        if frac > BOUNDARY_WARN_FRAC:
            day = c == 1440 * _NS_PER_MIN
            hist = '「化驗在一天中的幾點取樣」' if day else '「化驗在每個例行間隔裡的哪個位置取樣」'
            warns.append(_warning('near_period_boundary', (
                f'有 {frac:.0%} 的化驗落在每個時段的分界（{_position_text(b0, c)}）前後 {_length_text(width / _NS_PER_MIN)}內：'
                '例行取樣時刻可能在資料中途換過。這一版整份資料只用一個分界，這種資料的例行判斷可能比較差，'
                f'{_marker_name(c / _NS_PER_MIN, b0 / _NS_PER_MIN)}的記號這時也可能漏（換錯的批不一定帶記號）；'
                f'請看{hist}直方圖，並多核對帶記號的批。')))
    out['near_boundary_frac'] = frac
    out['warnings'] = warns
    return out


def _peak_pattern(w: np.ndarray, bins: np.ndarray, k1: int, k2: int, p1: int, p2: int, b0: int, c: int) -> dict:
    """兩個常見時刻是同時出現還是先後出現（F2；只決定提醒的句子，不影響切批）。

    第一峰、第二峰的取樣＝格號離 k1、k2 不超過 1 格的有效化驗（和分數用的 3 格同寬；兩峰相隔 ≥ 3 格，所以不重疊）。
    有第二峰取樣的時段（§3.2 第 3 步的分界）裡，也有第一峰取樣的比例 ≥ ``TWO_PEAK_TOGETHER_FRAC`` → 'together'；否則
    'sequential'：取樣位置中位數較晚的那一峰是換過去的時刻，改點＝把兩峰的取樣依時間切成前後兩段、放錯邊的筆數最少的地方
    （同分取最早），``change_local``＝那一筆的當地時間。"""
    def near(k: int) -> np.ndarray:
        d: np.ndarray = (bins - k) % PHASE_BINS
        return np.minimum(d, PHASE_BINS - d) <= 1
    n1, n2 = near(k1), near(k2)
    per: np.ndarray = (w - b0) // c
    with2 = np.unique(per[n2])
    together = float(np.isin(with2, np.unique(per[n1])).mean()) if with2.size else 0.0
    out: dict = {'pattern': 'together' if together >= TWO_PEAK_TOGETHER_FRAC else 'sequential', 'together_frac': together,
                 'change_local': None, 'from_minutes': None, 'to_minutes': None}
    if out['pattern'] == 'together':
        return out
    idx = np.flatnonzero(n1 | n2)                      # 依時間（w 跟著取樣時間排好）
    is2 = n2[idx]
    second_later = float(np.median(np.flatnonzero(is2))) > float(np.median(np.flatnonzero(~is2)))
    is_to = is2 if second_later else ~is2
    to_before = np.r_[0, np.cumsum(is_to)]
    from_after = np.r_[np.cumsum((~is_to)[::-1])[::-1], 0]
    split = min(int(np.argmin(to_before + from_after)), idx.size - 1)
    out['change_local'] = pd.Timestamp(int(w[idx[split]])).strftime('%Y-%m-%d %H:%M')
    src, dst = (p1, p2) if second_later else (p2, p1)
    out['from_minutes'], out['to_minutes'] = src / _NS_PER_MIN, dst / _NS_PER_MIN
    return out


def _two_peak_text(p1: int, p2: int, r: float, c: int) -> str:
    """兩個常見時刻同時出現（一天兩次例行）時的提醒（W3a §3.3 的原句；例行間隔不是一天時寫成「第幾分鐘」）。"""
    cadence_min = c / _NS_PER_MIN
    sep = abs(int(_signed_offset(np.array([p2]), p1, c)[0]))
    half_apart = abs(sep - c // 2) <= c // PHASE_BINS
    half = _length_text(cadence_min / 2)
    if c == 1440 * _NS_PER_MIN:
        h1, h2 = _hhmm(p1), _hhmm(p2)
        text = (f'化驗在一天中的取樣時刻看起來有兩個常見時段（約 {h1} 與 {h2}，第二個的筆數是第一個的 {r:.0%}）。'
                f'這一版每天只認一個例行時刻：系統用約 {h1}，{h2} 附近的化驗會當加測、不用。')
        if half_apart:
            return text + f'如果兩個時刻都是例行、而且剛好相隔 {half}，請把例行間隔改成 {half}。'
        return text + '目前的規則無法同時用這兩個時刻。'
    m1, m2 = (f'第 {round(p / _NS_PER_MIN, 1):g} 分鐘' for p in (p1, p2))
    text = (f'化驗在每個例行間隔（{_length_text(cadence_min)}）裡的取樣位置看起來有兩個常見的地方（{m1}與{m2}，'
            f'第二個的筆數是第一個的 {r:.0%}）。這一版每個例行間隔只認一個例行時刻：系統用{m1}，{m2}附近的化驗會當加測、不用。')
    if half_apart:
        return text + f'如果兩個都是例行、而且剛好相隔 {half}，請把例行間隔改成 {half}。'
    return text + '目前的規則無法同時用這兩個位置。'


def _moved_text(peak: dict, c: int, trailing: int) -> str:
    """兩個常見時刻先後出現（例行時刻中途換過）時的提醒（F2）：不建議改例行間隔。「跟上要幾個時段」照模擬量的寫
    （W3a 修正回合：前 30 個時段時 8～20 天、中位數 15～17；前 10 個時段時中位數 5～6，約前幾個時段的一半到三分之二）。"""
    day = c == 1440 * _NS_PER_MIN
    a_ns, b_ns = _ns(peak['from_minutes']), _ns(peak['to_minutes'])
    lo, hi = math.ceil(trailing / 2), math.ceil(trailing * 2 / 3)
    span = f'{lo}' if lo == hi else f'{lo}～{hi}'  # 上下限相同時只寫一個數（G4：不寫「1～1 天」）
    if day:
        head = f'化驗的取樣時刻看起來有兩個常見時段（約 {_hhmm(a_ns)} 與 {_hhmm(b_ns)}），但很少在同一天都有'
        move = f'大約從 {str(peak["change_local"])[:10]} 起由約 {_hhmm(a_ns)} 改成約 {_hhmm(b_ns)}'
        basis, unit = f'前 {trailing} 天每天最早的化驗', '天'
        tail = '這不是一天兩次例行，不要因為這則提醒去改例行間隔。'
    else:  # 長的位置寫法（每個例行間隔（…）裡的）只寫一次，之後寫「第 N 分鐘」；不提「一天」（G4）
        m1, m2 = (f'第 {round((p % c) / _NS_PER_MIN, 1):g} 分鐘' for p in (a_ns, b_ns))
        head = (f'化驗在每個例行間隔（{_length_text(c / _NS_PER_MIN)}）裡的取樣位置看起來有兩個常見的地方（{m1}與{m2}），'
                '但很少在同一個例行間隔裡都有')
        move = f'大約從 {peak["change_local"]} 起由{m1}改成{m2}'
        basis, unit = f'前 {trailing} 個時段每個時段最早的化驗', '個時段'
        tail = '這不是每個例行間隔固定有兩個例行時刻，不要因為這則提醒去改例行間隔。'
    return (f'{head}：例行時刻可能在資料中途換過，{move}。系統用{basis}估例行時刻，會跟著換過去，'
            f'大約要 {span} {unit}才跟上；換的前後這段期間可能選錯例行（把加測當例行，或缺例行）。這一版不能手動改例行，'
            f'選錯的批可以在 Gold 那一關排除。{tail}')


def _pairs(t: np.ndarray, w: np.ndarray, phi0: int | None, b0: int | None, c: int) -> dict:
    """成對統計（W3a §3.3，第二版 B2）：只有一筆有效化驗的時段那幾筆的例行時刻當 ref（沒有時退回 φ0）；相鄰、相隔
    ≤ min(CLOSE_MINUTES, 例行間隔/12)（_close_ns，F1）的成對裡前一筆、後一筆相對 ref 的環形偏移（分鐘）各取中位數。
    只是診斷，不影響切批。"""
    out: dict = {'n_pairs': 0, 'n_single': 0, 'ref_minutes': None, 'first_median_minutes': None,
                 'second_median_minutes': None}
    if t.size == 0 or b0 is None or phi0 is None:
        return out
    per: np.ndarray = (w - b0) // c
    uniq, inv, cnt = np.unique(per, return_inverse=True, return_counts=True)
    single = cnt[inv] == 1
    ref = routine_phase(w[single] % c, c) if single.any() else phi0
    ref = phi0 if ref is None else ref
    k = np.flatnonzero(np.diff(t) <= _close_ns(c))
    out.update(n_pairs=int(k.size), n_single=int(single.sum()), ref_minutes=ref / _NS_PER_MIN)
    if k.size:
        out['first_median_minutes'] = float(np.median(_signed_offset(w[k] % c, ref, c))) / _NS_PER_MIN
        out['second_median_minutes'] = float(np.median(_signed_offset(w[k + 1] % c, ref, c))) / _NS_PER_MIN
    return out


# ---------------------------------------------------------------- 例行分類（W3a §3.2、§3.4）

_ROW_COLUMNS = ('sample_id', 'sample_time', 'local_time', 'value', 'status', 'kind', 'period', 'slot', 'target_time',
                'offset_minutes', 'extra_same_period', 'extra_ids', 'extra_offsets_minutes', 'extra_values',
                'earlier_close')
_SLOT_COLUMNS = ('slot', 'period_start_local', 'phase_minutes', 'phase_source', 'target_time', 'target_mode',
                 'sample_id', 'n_candidates', 'missing')


def _sorted_samples(samples: pd.DataFrame, item: str) -> pd.DataFrame:
    """§3.2 第 1 步：全部化驗紀錄依（sample_time, source_file, source_row）排序、同一個取樣時間依這個順序編 seq、組批號。"""
    need = ('sample_time', 'value', 'status', 'source_file', 'source_row')
    missing = [c for c in need if c not in samples.columns]
    if missing:
        raise ValueError(f"化驗紀錄少了欄位：{'、'.join(missing)}（程式錯誤）。")
    tab = samples[list(need)].copy()
    times = pd.DatetimeIndex(tab['sample_time'])
    if len(tab) and times.tz is None:
        raise ValueError('化驗的取樣時間要有時區（程式錯誤）。')
    tab['_t'] = np.asarray(times.as_unit('ns').asi8, dtype=np.int64) if len(tab) else np.empty(0, dtype=np.int64)
    tab = tab.sort_values(['_t', 'source_file', 'source_row'], kind='mergesort').reset_index(drop=True)
    status = tab['status'].astype(str)
    bad = sorted(set(status) - {'valid', 'invalid_code'})
    if bad:
        raise ValueError(f"化驗紀錄有不認得的狀態：{'、'.join(bad)}（程式錯誤）。")
    tab['status'] = status
    values = tab['value'].to_numpy(dtype=float)
    if not np.isfinite(values[(status == 'valid').to_numpy()]).all():
        raise ValueError('有效的化驗值不是有限的數字（程式錯誤）。')
    tt = tab['_t'].to_numpy(dtype=np.int64)
    pos = np.arange(len(tab))
    new = np.r_[True, tt[1:] != tt[:-1]] if len(tab) else np.zeros(0, dtype=bool)
    seq = pos - np.maximum.accumulate(np.where(new, pos, 0)) if len(tab) else pos
    tab['seq'] = seq
    tab['sample_id'] = [f'{item}@{_iso(x)}#{int(s)}' for x, s in zip(tt, seq)]
    return tab


def _too_few_text(k: int, rule: LabRule) -> str:
    unit = _per_text(rule.cadence_minutes)
    return (f'這個化驗項目在這台機台只有 {k} {unit}有有效化驗值（少於 {rule.min_n} {unit}），判斷不出例行時刻，沒有可用的批。')


def classify_lab_samples(samples, rule: LabRule, *, item: str, mode_at: Callable | None = None) -> dict:
    """例行／加測／無效值／未分類（W3a §3.2 全部步驟與 §3.4）。

    Args:
        samples: 化驗紀錄（sample_time〔UTC〕、value、status、source_file、source_row）。
        rule: 切批規則（例行間隔、容許、前幾個時段、最少與最近幾筆、時區）。
        item: 化驗項目名稱（組批號 ``{item}@{UTC ISO}#{seq}``）。
        mode_at: ``mode_at(UTC 奈秒陣列) -> list``：目標時刻的運轉狀態（由 ``lab_batches`` 用製程列查，§4.5）；沒給時
            ``target_mode`` 全是 None、停機中的時段照算缺例行。

    Returns:
        ``{'rows': 每筆化驗一列（依時間、序號）, 'slots': 每個時段一列, 'warnings': list, 'phase': dict（含 b0）}``。

    Raises:
        ValueError: 化驗紀錄少欄、時間沒有時區、狀態不認得、有效值不是有限數字（程式錯誤）；時區不認得（白話）。
    """
    tab = _sorted_samples(samples, item)
    n = len(tab)
    tt = tab['_t'].to_numpy(dtype=np.int64)
    valid = (tab['status'] == 'valid').to_numpy()
    vi = np.flatnonzero(valid)
    c = _ns(rule.cadence_minutes)
    tol = int(round(rule.tol_frac * c))
    w_all = wall_clock_ns(pd.to_datetime(tt, utc=True), rule.timezone) if n else np.empty(0, dtype=np.int64)
    wv = w_all[vi]
    phi0 = routine_phase(wv % c, c)
    b0 = None if phi0 is None else (phi0 - tol) % c
    kind = np.where(valid, 'extra', 'invalid').astype(object)
    period: np.ndarray = np.full(n, -1, dtype=np.int64) if b0 is None else (w_all - b0) // c
    slot_of: np.ndarray = np.full(n, -1, dtype=np.int64)
    target_of: np.ndarray = np.full(n, -1, dtype=np.int64)
    offset = np.full(n, np.nan)
    warnings: list = []
    phase: dict = {'b0_minutes': None if b0 is None else b0 / _NS_PER_MIN,
                   'phi0_minutes': None if phi0 is None else phi0 / _NS_PER_MIN,
                   'cadence_minutes': float(rule.cadence_minutes), 'median_minutes': None, 'min_minutes': None,
                   'max_minutes': None}
    slots = pd.DataFrame({k: pd.Series(dtype=object) for k in _SLOT_COLUMNS})
    rp = np.unique(period[vi]) if b0 is not None else np.empty(0, dtype=np.int64)
    if rp.size < rule.min_n:
        kind[vi] = 'unclassified'
        warnings.append(_warning('too_few_samples', _too_few_text(int(rp.size), rule)))
    else:
        assert b0 is not None
        wp: np.ndarray = w_all - b0                                   # w′（§3.2 第 3 步）
        pv = period[vi]
        _u, first = np.unique(pv, return_index=True)      # 每個時段最早的一筆（第 1 步的原序＝取樣時間）
        r_per = pv[first]
        r_phi = wp[vi][first] - r_per * c
        p_all: np.ndarray = np.arange(int(r_per[0]) - 1, int(r_per[-1]) + 2, dtype=np.int64)
        phases, sources = _slot_phases(p_all, r_per, r_phi, c, rule)
        tau = p_all * c + phases
        hit = assign_routine(wp[vi], tau, tol)
        picked = vi[hit >= 0]
        kind[picked] = 'routine'
        slot_of[picked] = p_all[hit[hit >= 0]]
        target_of[picked] = hit[hit >= 0]
        offset[picked] = (wp[picked] - tau[hit[hit >= 0]]) / _NS_PER_MIN
        slots = _slot_table(p_all, phases, sources, tau, b0, c, tol, rule, wp[vi], tt[vi], tab['sample_id'].to_numpy(),
                            vi, hit, mode_at)
        phase.update(_phase_summary(phases + b0, c))
        warnings += _gap_warnings(tab, kind, slot_of, slots, rule)
    rows = _row_table(tab, w_all, kind, period, slot_of, offset, slots, target_of, b0, _close_ns(c))
    return {'rows': rows, 'slots': slots, 'warnings': warnings, 'phase': phase}


def _slot_phases(p_all: np.ndarray, r_per: np.ndarray, r_phi: np.ndarray, c: int, rule: LabRule):
    """§3.2 第 5 步 a～f：每個時段的參考樣本（前 T 個時段 → 最近 recent_n 筆 → 整份最早 recent_n 筆）、例行時刻、接續。"""
    phases: np.ndarray = np.empty(p_all.size, dtype=np.int64)
    sources: list = []
    prev: int | None = None
    for i, p in enumerate(p_all.tolist()):
        lo = int(np.searchsorted(r_per, p - rule.trailing_periods, side='left'))
        hi = int(np.searchsorted(r_per, p - 1, side='right'))
        src = 'trailing'
        s = r_phi[lo:hi]
        if s.size < rule.min_n:
            k = int(np.searchsorted(r_per, p, side='left'))
            s, src = r_phi[max(0, k - rule.recent_n):k], 'recent'
            if s.size < rule.min_n:
                s, src = r_phi[:rule.recent_n], 'bootstrap'
        phi = routine_phase(s, c)
        assert phi is not None
        if prev is not None:
            last = prev
            phi = min((phi, phi - c, phi + c), key=lambda x: abs(x - last))  # 同距離取前面的
        prev = phi
        phases[i] = phi
        sources.append(src)
    return phases, sources


def _wall_to_utc(wall_ns: np.ndarray, timezone: str) -> pd.DatetimeIndex:
    """當地牆鐘 → UTC（只供顯示與查目標時刻的運轉狀態：``ambiguous=False, nonexistent='shift_forward'``）。"""
    from ..deploy.data_workspace import _zone
    naive = pd.DatetimeIndex(pd.to_datetime(np.asarray(wall_ns, dtype=np.int64)))
    return naive.tz_localize(_zone(timezone), ambiguous=False, nonexistent='shift_forward').tz_convert('UTC')


def _slot_table(p_all, phases, sources, tau, b0, c, tol, rule, wpv, tv, ids, vi, hit, mode_at) -> pd.DataFrame:
    """slots（W3a §4.5）：每個時段一列。"""
    target = _wall_to_utc(tau + b0, rule.timezone)
    target_ns = np.asarray(target.as_unit('ns').asi8, dtype=np.int64)
    modes = list(mode_at(target_ns)) if mode_at is not None else [None] * p_all.size
    ws = np.sort(wpv, kind='stable')
    n_cand: np.ndarray = (np.searchsorted(ws, tau + tol, side='right') - np.searchsorted(ws, tau - tol, side='left')).astype(np.int64)
    chosen = np.full(p_all.size, None, dtype=object)
    chosen[hit[hit >= 0]] = ids[vi[hit >= 0]]
    first_t, last_t = (int(tv.min()), int(tv.max())) if tv.size else (0, -1)
    inside = (target_ns >= first_t) & (target_ns <= last_t)
    missing = [bool(chosen[i] is None and inside[i] and modes[i] != 'maintenance') for i in range(p_all.size)]
    start_local = pd.DatetimeIndex(pd.to_datetime(p_all * c + b0)).strftime('%Y-%m-%d %H:%M')
    return pd.DataFrame({'slot': p_all.astype(np.int64), 'period_start_local': list(start_local),
                         'phase_minutes': (phases + b0) / _NS_PER_MIN, 'phase_source': sources,
                         'target_time': target, 'target_mode': modes, 'sample_id': list(chosen),
                         'n_candidates': n_cand, 'missing': missing})


def _phase_summary(phase_ns: np.ndarray, c: int) -> dict:
    """各時段例行時刻的環形中位數與範圍（例行間隔內的分鐘）。中心用 ``routine_phase``，偏移落在 (−c/2, c/2]。"""
    v = np.asarray(phase_ns, dtype=np.int64) % c
    if v.size == 0:
        return {}
    center = routine_phase(v, c)
    assert center is not None
    dev = _signed_offset(v, center, c)
    med = int(round(float(np.median(dev))))
    return {'median_minutes': ((center + med) % c) / _NS_PER_MIN, 'min_minutes': ((center + int(dev.min())) % c) / _NS_PER_MIN,
            'max_minutes': ((center + int(dev.max())) % c) / _NS_PER_MIN}


def _gap_warnings(tab: pd.DataFrame, kind: np.ndarray, slot_of: np.ndarray, slots: pd.DataFrame, rule: LabRule) -> list:
    """routine_gap_with_samples（W3a §4.5）：相鄰兩筆例行之間缺 ≥ 3 個時段（只數 missing 的，停機中的不算），而且這兩筆之間
    有加測。"""
    out: list = []
    rt = np.flatnonzero(kind == 'routine')
    if rt.size < 2:
        return out
    tt = tab['_t'].to_numpy(dtype=np.int64)
    ex_t = np.sort(tt[kind == 'extra'])
    slot_ids = slots['slot'].to_numpy(dtype=np.int64)
    miss = slots['missing'].to_numpy(dtype=bool)
    starts = slots['period_start_local'].to_numpy(dtype=object)
    order = rt[np.argsort(tt[rt], kind='stable')]
    unit = _per_text(rule.cadence_minutes)
    tol_text = _length_text(rule.tol_frac * rule.cadence_minutes)
    for a, b in zip(order[:-1], order[1:]):
        between = (slot_ids > slot_of[a]) & (slot_ids < slot_of[b]) & miss
        k = int(between.sum())
        if k < 3:
            continue
        m = int(np.searchsorted(ex_t, tt[b], side='left') - np.searchsorted(ex_t, tt[a], side='right'))
        if m == 0:
            continue
        gap_starts = starts[between]
        out.append(_warning('routine_gap_with_samples', (
            f'{str(gap_starts[0])[:10]}～{str(gap_starts[-1])[:10]} 連續 {k} {unit}沒有落在例行時刻 ±{tol_text}內的化驗，'
            f'但這段期間有 {m} 筆其他時刻的化驗：例行取樣時刻可能換了，或這段是停機期間的零星化驗。請看「化驗在一天中的'
            '幾點取樣」直方圖。這一版不能手動改成例行，這幾筆會當加測、不用。')))
    return out


def _row_table(tab, w_all, kind, period, slot_of, offset, slots, target_of, b0, close: int) -> pd.DataFrame:
    """rows（W3a §4.4 的分類欄與 §3.4 的記號欄；lab_batches 再加時窗與檢查的欄）。"""
    n = len(tab)
    tt = tab['_t'].to_numpy(dtype=np.int64)
    values = tab['value'].to_numpy(dtype=float)
    ids = tab['sample_id'].to_numpy(dtype=object)
    is_rt = kind == 'routine'
    is_ex = kind == 'extra'
    valid_t = np.sort(tt[(kind != 'invalid')])
    flag: np.ndarray = np.zeros(n, dtype=bool)
    e_ids: list = [[] for _ in range(n)]
    e_off: list = [[] for _ in range(n)]
    e_val: list = [[] for _ in range(n)]
    early: np.ndarray = np.zeros(n, dtype=bool)
    if is_rt.any():
        groups: dict = {}
        for j in np.flatnonzero(is_ex):
            groups.setdefault(int(period[j]), []).append(int(j))
        # earlier_close 的「之前不久」＝close＝min(CLOSE_MINUTES, 例行間隔/12)（_close_ns；F1）
        for r in np.flatnonzero(is_rt):
            mates = groups.get(int(period[r]), [])
            flag[r] = bool(mates)
            e_ids[r] = [str(ids[j]) for j in mates]
            e_off[r] = [float((tt[j] - tt[r]) / _NS_PER_MIN) for j in mates]
            e_val[r] = [float(values[j]) for j in mates]
            early[r] = bool(np.searchsorted(valid_t, tt[r], side='left')
                            - np.searchsorted(valid_t, tt[r] - close, side='left') > 0)
    target = pd.Series(pd.NaT, index=range(n), dtype='datetime64[ns, UTC]')
    if is_rt.any() and len(slots):
        tgt = pd.DatetimeIndex(slots['target_time'])
        target.iloc[np.flatnonzero(is_rt)] = tgt[target_of[is_rt]]
    local = pd.DatetimeIndex(pd.to_datetime(w_all)).strftime('%Y-%m-%d %H:%M') if n else []
    return pd.DataFrame({
        'sample_id': ids, 'sample_time': pd.to_datetime(tt, utc=True), 'local_time': list(local), 'value': values,
        'status': tab['status'].to_numpy(dtype=object), 'kind': kind,
        'period': pd.array(period if b0 is not None else [None] * n, dtype='Int64'),
        'slot': pd.array([int(s) if r else None for s, r in zip(slot_of, is_rt)], dtype='Int64'),
        'target_time': target.to_numpy(), 'offset_minutes': offset, 'extra_same_period': flag, 'extra_ids': e_ids,
        'extra_offsets_minutes': e_off, 'extra_values': e_val, 'earlier_close': early, 'seq': tab['seq'].to_numpy()})


# ---------------------------------------------------------------- 時窗與取列（W3a §4.6）

def _check_window(rule: LabRule, sample_seconds: float) -> None:
    if rule.extent == 'fixed' and rule.window_minutes is not None and rule.window_minutes * 60 < 2 * float(sample_seconds):
        raise ValueError(f'每批長度（{rule.window_minutes:g} 分鐘）至少要是取樣間隔（{float(sample_seconds):g} 秒）的 2 倍。')


def _utc_ns(times) -> np.ndarray:
    idx = pd.DatetimeIndex(times)
    if len(idx) == 0:
        return np.empty(0, dtype=np.int64)
    if idx.tz is None:
        raise ValueError('時間要有時區（程式錯誤）。')
    return np.asarray(idx.as_unit('ns').asi8, dtype=np.int64)


def lab_windows(sample_times_utc, process_times_utc, *, rule: LabRule, sample_seconds: float, stamp: str,
                time_source: str, slots) -> dict:
    """例行化驗（依時間）的時窗或段與取到的列（W3a §4.6）。

    - 有效取樣時間 ``t_eff``：``time_source=='row'`` 而且 ``stamp=='end'`` → t − Δ（Q5）；其他 → t。
    - ``'fixed'``：b＝t_eff − d、a＝b − L；``'between'``：上一筆例行在相鄰的時段（``slots`` 差 1）時 a＝t_eff(上一筆) − d、
      b＝t_eff − d，不相鄰 → ``gap_too_long``、第一筆 → ``no_previous``（段沒有成立、不取列）。
    - 取列：``start`` a ≤ g ≤ b − Δ；``end`` a + Δ ≤ g ≤ b；``instant`` a ≤ g < b（``np.searchsorted``），e＝max(e, s)。
    - 應有筆數 E＝(b − a) ÷ Δ；門檻 need＝ceil(per_param_min × E − 1e−9)、need_steady 同理。

    Returns:
        dict（每批一個）：formed、t_eff、a、b、row_start、row_end、expected_rows、need、need_steady、prev_index、
        gap_hours、reason（''／'no_previous'／'gap_too_long'）。

    Raises:
        ValueError: 'fixed' 的每批長度不到取樣間隔的 2 倍；時間標記不認得、時間沒有時區（程式錯誤）。
    """
    if stamp not in STAMPS:
        raise ValueError(f'不認得的時間標記：{stamp!r}（程式錯誤）。')
    _check_window(rule, sample_seconds)
    t = _utc_ns(sample_times_utc)
    g = _utc_ns(process_times_utc)
    m = t.size
    delta = int(round(float(sample_seconds) * 1e9))
    d = _ns(rule.delay_minutes)
    t_eff = t - delta if (time_source == 'row' and stamp == 'end') else t.copy()
    formed: np.ndarray = np.ones(m, dtype=bool)
    reason: np.ndarray = np.full(m, '', dtype=object)
    prev: np.ndarray = np.full(m, -1, dtype=np.int64)
    gap = np.full(m, np.nan)
    b: np.ndarray = t_eff - d
    a: np.ndarray
    if rule.extent == 'fixed':
        assert rule.window_minutes is not None
        a = b - _ns(rule.window_minutes)
    else:
        sl = np.asarray(slots, dtype=np.int64).reshape(-1)
        a = np.zeros(m, dtype=np.int64)
        if m:
            prev[1:] = np.arange(m - 1)
            gap[1:] = (t[1:] - t[:-1]) / _NS_PER_HOUR
            adjacent = np.r_[False, np.diff(sl) == 1]
            formed = adjacent
            reason = np.where(adjacent, '', 'gap_too_long').astype(object)
            reason[0] = 'no_previous'
            a[1:] = t_eff[:-1] - d
    if stamp == 'start':
        s = np.searchsorted(g, a, side='left')
        e = np.searchsorted(g, b - delta, side='right')
    elif stamp == 'end':
        s = np.searchsorted(g, a + delta, side='left')
        e = np.searchsorted(g, b, side='right')
    else:
        s = np.searchsorted(g, a, side='left')
        e = np.searchsorted(g, b, side='left')
    e = np.maximum(e, s)
    s = np.where(formed, s, 0).astype(np.int64)
    e = np.where(formed, e, 0).astype(np.int64)
    expected = np.where(formed, (b - a) / delta, np.nan)
    need = _need(rule.per_param_min, expected, formed)
    need_steady = _need(rule.min_steady, expected, formed)
    return {'formed': formed, 't_eff': t_eff, 'a': a, 'b': b, 'row_start': s, 'row_end': e, 'expected_rows': expected,
            'need': need, 'need_steady': need_steady, 'prev_index': prev, 'gap_hours': gap, 'reason': reason}


def _need(frac: float, expected: np.ndarray, formed: np.ndarray) -> np.ndarray:
    """門檻筆數 ceil(frac × E − 1e−9)（144 列 × 0.9 → 130）；段沒有成立的位置是 0。"""
    out: np.ndarray = np.zeros(expected.size, dtype=np.int64)
    if formed.any():
        out[formed] = np.ceil(frac * expected[formed] - 1e-9).astype(np.int64)
    return out


# ---------------------------------------------------------------- 建模與排除區間（W3a §4.7）

def _tz_ns(x: Any) -> int | None:
    if x is None or isinstance(x, bool):
        return None
    try:
        ts = pd.Timestamp(x)
    except (TypeError, ValueError):
        return None
    if ts is pd.NaT or ts.tz is None:
        return None
    return int(ts.tz_convert('UTC').value)


def _parse_intervals(intervals) -> list:
    """[[起, 迄], …]（有時區的時間或 ISO 字串）→ [(起, 迄)]（UTC 整數奈秒）。起 ≥ 迄或沒有時區 → ValueError。"""
    out: list = []
    for pair in intervals:
        try:
            start, end = pair
        except (TypeError, ValueError):
            raise ValueError(f'區間的起訖要有時區（UTC），而且起要早於迄：{pair}。') from None
        s, e = _tz_ns(start), _tz_ns(end)
        if s is None or e is None or s >= e:
            raise ValueError(f'區間的起訖要有時區（UTC），而且起要早於迄：{start}～{end}。')
        out.append((s, e))
    return out


def _merge(pairs: list) -> list:
    """重疊或相接的建模區間先合併成連續區間（Q10；只用來判「整段落在某個建模區間內」）。"""
    out: list = []
    for s, e in sorted(pairs):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(int(s), int(e)) for s, e in out]


def select_in_intervals(a_ns, b_ns, t_ns, *, modeling, excluded) -> dict:
    """§4.7 前兩條。``modeling``／``excluded``＝[(起, 迄)]（UTC 整數奈秒，``_parse_intervals`` 的輸出；modeling=None＝整份）。

    Returns:
        ``in_model``（時窗 [a, b) 整段落在某個合併後的建模區間 [S, E) 內：S ≤ a 且 b ≤ E）、``interval``（**時窗最後一刻**
        b − 1 奈秒落在使用者原本框的第幾段 [S, E)，依框的順序、重疊時取最小的；都不在 −1；modeling=None 時 0。2026-11 AF2
        修正回合 F3：照時窗歸段、不照取樣時刻——能不能用看時窗，歸段也看時窗，設了延遲 d 時框的迄之後 d 小時內取樣的可用批
        才數得到；相接的兩段也用這個錨點決定歸哪一段）、``in_excluded``（時窗和任一排除區間相交 a < 迄 且 起 < b，或取樣時刻
        t 落在排除區間 [起, 迄) 內）、``merged``（合併後的建模區間或 None）。
    """
    a = np.asarray(a_ns, dtype=np.int64)
    b = np.asarray(b_ns, dtype=np.int64)
    t = np.asarray(t_ns, dtype=np.int64)
    if modeling is None:
        in_model = np.ones(t.size, dtype=bool)
        interval = np.zeros(t.size, dtype=np.int64)
        merged = None
    else:
        merged = _merge(list(modeling))
        in_model = np.zeros(t.size, dtype=bool)
        for s, e in merged:
            in_model |= (s <= a) & (b <= e)
        anchor = b - 1                                  # 時窗最後一刻（F3）
        interval = np.full(t.size, -1, dtype=np.int64)
        for k, (s, e) in enumerate(modeling):
            hit = (s <= anchor) & (anchor < e) & (interval < 0)
            interval[hit] = k
    in_exc = np.zeros(t.size, dtype=bool)
    for s, e in excluded:
        in_exc |= ((a < e) & (s < b)) | ((s <= t) & (t < e))
    return {'in_model': in_model, 'interval': interval, 'in_excluded': in_exc, 'merged': merged}


# ---------------------------------------------------------------- 以化驗切批（W3a §4.3）

def _check_frame(frame: pd.DataFrame) -> np.ndarray:
    dtype = frame['timestamp'].dtype if 'timestamp' in frame.columns else None
    ok = isinstance(dtype, pd.DatetimeTZDtype) and str(dtype.tz) == 'UTC'
    g = np.asarray(pd.DatetimeIndex(frame['timestamp']).as_unit('ns').asi8, dtype=np.int64) if ok else None
    if not ok or g is None or (g.size > 1 and not np.all(np.diff(g) > 0)):
        raise ValueError('製程資料的時間要有時區、而且依時間排好（程式錯誤）。')
    return g


def _no_set(value: Any, what: str) -> None:
    """參數清單要有固定順序（Rule 5）：set、frozenset 的順序隨雜湊種子變（字串每次執行都不同），參數順序、X 的欄序與配方
    JSON 就跟著變；不默默排序，白話請呼叫端改用清單（2026-11 AF2 主代理擇定；``recipe.build_recipe`` 用同一道檢查）。"""
    if isinstance(value, (set, frozenset)):
        raise ValueError(f'{what}清單要有固定順序：請用清單或 tuple，不要用集合。')


def _check_params(source: LabSource, params: list) -> None:
    unknown = [p for p in params if p not in source.x_columns]
    if unknown:
        raise ValueError(f"這份資料沒有這些製程參數：{'、'.join(map(str, unknown))}。")
    dup = sorted({str(p) for p in params if params.count(p) > 1})
    if dup:
        raise ValueError(f"製程參數不能重複：{'、'.join(dup)}。")


def _check_keep(keep) -> tuple:
    k = tuple(keep)
    if not k or 'usable' not in k or not set(k) <= set(KEEPABLE):
        raise ValueError('只能保留可用、含開機穩定期或跨產品的批（審查用）。')
    return k


def _source_warnings(source: LabSource) -> list:
    from ..deploy.data_workspace import TIME_STAMP_AT, VALUE_KINDS
    out: list = []
    if not source.stamp_recorded:
        out.append(_warning('stamp_assumed', '這份資料版本沒有記錄取值方式；時窗照「時間加權平均、時間標在區間起點」取，不會'
                                             '把取樣之後的製程資料算進來。要確定，請用原檔重新保存並選取值方式。'))
    if source.value_kind_confirmed is False:
        kind = VALUE_KINDS.get(str(source.value_kind), str(source.value_kind))
        stamp = f'時間標在{TIME_STAMP_AT[source.stamp]}' if source.stamp in TIME_STAMP_AT else '當時值（沒有區間）'
        out.append(_warning('value_kind_unconfirmed', f'取值方式匯入時沒有勾確認（目前記錄：{kind}，{stamp}），時窗照這個記錄取。'))
    if not source.has_mode_column:
        out.append(_warning('no_mode_column', '這份資料沒有運轉狀態欄，無法確認每一批都在運轉；停機中的化驗與含停機的批要靠框選'
                                              '排除。'))
    return out


def _extra_text(offsets: list, values: list, *, day: bool, start: str, length: str) -> str:
    """記號的說明句（W3a §3.4 的 EXTRA_TEXT）；沒有加測時是空字串。"""
    if not offsets:
        return ''
    items = []
    for x, v in zip(offsets, values):
        m = int(math.floor(abs(float(x)) + 0.5))
        key = 'same' if m == 0 else ('after' if float(x) > 0 else 'before')  # 四捨五入後是 0 分鐘＝和例行同時（F8）
        items.append(EXTRA_TEXT[key].format(m=m, v=_value_text(v)))
    if day:
        return EXTRA_TEXT['day'].format(n=len(offsets), items='、'.join(items))
    return EXTRA_TEXT['period'].format(start=start, length=length, n=len(offsets), items='、'.join(items))


def lab_batches(source: LabSource, rule: LabRule, params=(), *, modeling=None, excluded=(), keep=('usable',)) -> dict:
    """以化驗切批（W3a §4.3）：例行分類 → 每筆例行化驗的時窗或段 → 每批檢查 → 留下 ``keep`` 裡的批。

    與 ``cut_batches`` 相同的鍵（machine、X、spans、y、y_available_at、batch_start_times、frame_positions；下游
    ``batch_indicator_matrix``、``batch_quality_view``、``fit_batch_model`` 不用改），另加 item、timestamps、x_columns、params、
    batch_ids、batch_rows（每筆化驗一列）、slots、summary、warnings、overview、rule、intervals、source（W3a §4.3 表）。

    Args:
        source: ``LabSource``（``lab_source.lab_source`` 建）。
        rule: ``LabRule``。
        params: 選定參數（依這個順序；``()``＝只看列數，第②關的即時批數用）。
        modeling: 建模區間 [[起, 迄], …]（有時區）或 None＝整份資料。
        excluded: 排除區間 [[起, 迄], …]。
        keep: 留下哪些主要原因的批（``('usable',)``；審查 AF7 傳 ``KEEPABLE``）。只影響 spans／y／batch_ids。

    Raises:
        ValueError: 參數不在這份資料或重複；製程資料的時間沒有時區或沒排好（程式錯誤）；'fixed' 的每批長度不到取樣間隔的
            2 倍；區間沒有時區或起 ≥ 迄；keep 不合規則。化驗太少時不丟錯（全部列出、0 批、warnings too_few_samples）。
    """
    _no_set(params, '製程參數')
    params = list(params)
    _check_params(source, params)
    g = _check_frame(source.frame)
    _check_window(rule, source.sample_seconds)
    keep = _check_keep(keep)
    mod = None if modeling is None else _parse_intervals(modeling)
    exc = _parse_intervals(excluded or ())
    frame = source.frame
    n = len(frame)
    modes = frame['mode'].astype(str).to_numpy(dtype=object)
    grades = frame['grade_label'].astype(str).to_numpy(dtype=object)
    X = frame[params].to_numpy(dtype=float) if params else np.empty((n, 0), dtype=float)

    def mode_at(x_ns) -> list:
        idx = row_at(g, x_ns, stamp=source.stamp, sample_seconds=source.sample_seconds)
        return [str(modes[i]) if i >= 0 else None for i in idx]
    cls = classify_lab_samples(source.samples, rule, item=source.item, mode_at=mode_at)
    rows = cls['rows']
    slots = cls['slots']
    b0_minutes = cls['phase']['b0_minutes']
    ri = np.flatnonzero((rows['kind'] == 'routine').to_numpy())
    t_rt = np.asarray(pd.DatetimeIndex(rows['sample_time']).as_unit('ns').asi8, dtype=np.int64)[ri] if len(rows) \
        else np.empty(0, dtype=np.int64)
    slot_rt = rows['slot'].to_numpy(dtype='float64', na_value=np.nan)[ri] if len(rows) else np.empty(0)
    win = lab_windows(pd.to_datetime(t_rt, utc=True), frame['timestamp'], rule=rule, sample_seconds=source.sample_seconds,
                      stamp=source.stamp, time_source=source.time_source,
                      slots=slot_rt.astype(np.int64) if slot_rt.size else np.empty(0, dtype=np.int64))
    s, e, formed = win['row_start'], win['row_end'], win['formed']
    fin = np.vstack([np.zeros((1, X.shape[1]), dtype=np.int64), np.cumsum(np.isfinite(X), axis=0, dtype=np.int64)])
    steady_cum = np.r_[0, np.cumsum(modes == 'steady', dtype=np.int64)]
    counts = fin[e] - fin[s]
    steady_rows = steady_cum[e] - steady_cum[s]
    i_t = row_at(g, win['t_eff'], stamp=source.stamp, sample_seconds=source.sample_seconds)
    i_b = row_at(g, win['b'], stamp=source.stamp, sample_seconds=source.sample_seconds)
    sel = select_in_intervals(win['a'], win['b'], t_rt, modeling=mod, excluded=exc)
    m_rt = ri.size
    reasons_rt: list = []
    main_rt: list = []
    products_rt: list = []
    for j in range(m_rt):
        if not formed[j]:
            rs = [str(win['reason'][j])]
            prods: list = []
        else:
            seg = set(grades[s[j]:e[j]].tolist())
            if i_b[j] >= 0:
                seg.add(str(grades[i_b[j]]))
            prods = sorted(seg)
            found = set()
            if mod is not None and not sel['in_model'][j]:
                found.add('outside_intervals')
            if sel['in_excluded'][j]:
                found.add('in_excluded')
            if i_t[j] >= 0 and modes[i_t[j]] == 'maintenance':
                found.add('sampled_in_shutdown')
            if e[j] - s[j] < win['need'][j] or (counts.shape[1] and np.any(counts[j] < win['need'][j])):
                found.add('incomplete')
            if steady_rows[j] < win['need_steady'][j]:
                found.add('not_steady')
            if len(prods) > 1:
                found.add('cross_product')
            rs = [r for r in PRECEDENCE if r in found]
        reasons_rt.append(rs)
        main_rt.append(rs[0] if rs else 'usable')
        products_rt.append(prods)
    kept = [j for j in range(m_rt) if main_rt[j] in keep]
    out_rows = _batch_rows(rows, ri, win, sel, counts, steady_rows, i_t, modes, products_rt, reasons_rt, main_rt, kept,
                           params, rule, b0_minutes)
    br_kind = rows['kind'].to_numpy(dtype=object)
    vals = rows['value'].to_numpy(dtype=float)
    spans = [(int(s[j]), int(e[j])) for j in kept]
    summary = _summary(out_rows, slots, rule, source, params, mod, cls, br_kind, kept, t_rt, rows)
    overview = routine_overview(source.samples, cadence_minutes=rule.cadence_minutes, timezone=rule.timezone,
                                tol_frac=rule.tol_frac, min_n=rule.min_n, trailing_periods=rule.trailing_periods)
    summary['near_boundary_frac'] = overview['near_boundary_frac']
    warnings = _sort_warnings(cls['warnings'] + overview['warnings'] + _source_warnings(source))
    return {
        'machine': str(source.machine), 'item': str(source.item), 'X': X, 'spans': spans,
        'y': np.asarray([vals[ri[j]] for j in kept], dtype=float),
        'y_available_at': [_iso(int(t_rt[j])) for j in kept],
        'batch_start_times': [_iso(int(win['a'][j])) for j in kept],
        'frame_positions': np.arange(n, dtype=np.int64), 'timestamps': frame['timestamp'],
        'x_columns': list(params), 'params': list(params),
        'batch_ids': [str(rows['sample_id'].iloc[ri[j]]) for j in kept],
        'batch_rows': out_rows, 'slots': slots, 'summary': summary, 'warnings': warnings, 'overview': overview,
        'rule': rule.to_dict(),
        'intervals': {'modeling': None if mod is None else [[_iso(a), _iso(b)] for a, b in mod],
                      'excluded': [[_iso(a), _iso(b)] for a, b in exc],
                      'merged': None if sel['merged'] is None else [[_iso(a), _iso(b)] for a, b in sel['merged']]},
        'source': {k: getattr(source, k) for k in _SOURCE_META},
    }


def _batch_rows(rows, ri, win, sel, counts, steady_rows, i_t, modes, products_rt, reasons_rt, main_rt, kept, params,
                rule, b0_minutes) -> pd.DataFrame:
    """batch_rows（W3a §4.4）：分類欄之外加時窗、檢查、原因、記號的說明句。"""
    n = len(rows)
    br = rows.drop(columns=['seq']).copy()
    kinds = br['kind'].to_numpy(dtype=object)
    prev_id: list[str | None] = [None] * n
    gap_h = np.full(n, np.nan)
    w_start = pd.Series(pd.NaT, index=range(n), dtype='datetime64[ns, UTC]')
    w_end = pd.Series(pd.NaT, index=range(n), dtype='datetime64[ns, UTC]')
    r_start: list = [None] * n
    r_end: list = [None] * n
    nrows: np.ndarray = np.zeros(n, dtype=np.int64)
    expected = np.full(n, np.nan)
    pcounts: list = [{} for _ in range(n)]
    incomplete: list = [[] for _ in range(n)]
    steady = np.full(n, np.nan)
    smode: list = [None] * n
    products: list = [[] for _ in range(n)]
    product: list = [None] * n
    interval: list = [None] * n
    reasons: list = [[str(k)] for k in kinds]
    reason: list = [str(k) for k in kinds]
    batch: list = [None] * n
    text = [''] * n
    ids = br['sample_id'].to_numpy(dtype=object)
    day = _same_day(rule.cadence_minutes, b0_minutes)
    c = _ns(rule.cadence_minutes)
    b0 = 0 if b0_minutes is None else _ns(b0_minutes)
    period = br['period'].to_numpy(dtype='float64', na_value=np.nan)
    for j, r in enumerate(ri.tolist()):
        if int(win['prev_index'][j]) >= 0:
            prev_id[r] = str(ids[ri[int(win['prev_index'][j])]])
            gap_h[r] = float(win['gap_hours'][j])
        if win['formed'][j]:
            w_start.iloc[r] = pd.Timestamp(int(win['a'][j]), tz='UTC')
            w_end.iloc[r] = pd.Timestamp(int(win['b'][j]), tz='UTC')
            r_start[r], r_end[r] = int(win['row_start'][j]), int(win['row_end'][j])
            nrows[r] = int(win['row_end'][j] - win['row_start'][j])
            expected[r] = float(win['expected_rows'][j])
            pcounts[r] = {p: int(counts[j, k]) for k, p in enumerate(params)}
            incomplete[r] = [p for k, p in enumerate(params) if counts[j, k] < win['need'][j]]
            steady[r] = float(steady_rows[j]) / float(win['expected_rows'][j])
        smode[r] = str(modes[i_t[j]]) if i_t[j] >= 0 else None
        products[r] = list(products_rt[j])
        product[r] = products_rt[j][0] if len(products_rt[j]) == 1 else None
        interval[r] = int(sel['interval'][j]) if sel['interval'][j] >= 0 else None
        reasons[r] = list(reasons_rt[j])
        reason[r] = main_rt[j]
        if br['extra_same_period'].iloc[r]:
            start = pd.Timestamp(int(period[r]) * c + b0).strftime('%Y-%m-%d %H:%M')
            text[r] = _extra_text(br['extra_offsets_minutes'].iloc[r], br['extra_values'].iloc[r], day=bool(day),
                                  start=start, length=_length_text(rule.cadence_minutes))
    for k, j in enumerate(kept):
        batch[ri[j]] = k
    br.insert(br.columns.get_loc('earlier_close'), 'extra_text', text)
    br['prev_sample_id'] = prev_id
    br['gap_hours'] = gap_h
    br['window_start'] = w_start.to_numpy()
    br['window_end'] = w_end.to_numpy()
    br['row_start'] = pd.array(r_start, dtype='Int64')
    br['row_end'] = pd.array(r_end, dtype='Int64')
    br['rows'] = nrows
    br['expected_rows'] = expected
    br['param_counts'] = pcounts
    br['incomplete_params'] = incomplete
    br['steady_frac'] = steady
    br['sample_mode'] = smode
    br['products'] = products
    br['product'] = product
    br['interval'] = pd.array(interval, dtype='Int64')
    br['reasons'] = reasons
    br['reason'] = reason
    br['usable'] = np.asarray([x == 'usable' for x in reason], dtype=bool)
    br['batch'] = pd.array(batch, dtype='Int64')
    return br


def _summary(br, slots, rule, source, params, mod, cls, kinds, kept, t_rt, rows) -> dict:
    """summary（W3a §4.5）。"""
    routine = br[br['kind'] == 'routine']
    by_reason: dict = {}
    for code in ('usable',) + PRECEDENCE:
        k = int((routine['reason'] == code).sum())
        if k:
            by_reason[code] = k
    tt = np.asarray(pd.DatetimeIndex(br['sample_time']).as_unit('ns').asi8, dtype=np.int64) if len(br) \
        else np.empty(0, dtype=np.int64)
    rt_sorted = np.sort(t_rt)
    near = 0
    close = _close_ns(_ns(rule.cadence_minutes))  # 和 earlier_close 同一個「之前不久」（F1）
    if rt_sorted.size:
        for x in tt[kinds == 'extra']:
            i = int(np.searchsorted(rt_sorted, x))
            gaps = [abs(int(x) - int(rt_sorted[k])) for k in (i - 1, i) if 0 <= k < rt_sorted.size]
            near += int(min(gaps) <= close)
    per_interval: list[dict]
    if mod is None:
        per_interval = [{'start': None, 'end': None, 'routine': int(len(routine)),
                         'usable': int(routine['usable'].sum())}]
    else:
        iv = routine['interval']
        per_interval = [{'start': _iso(a), 'end': _iso(b), 'routine': int((iv == k).sum()),
                         'usable': int(((iv == k) & routine['usable']).sum())} for k, (a, b) in enumerate(mod)]
    expected = None
    if rule.extent == 'fixed' and rule.window_minutes is not None:
        expected = float(rule.window_minutes) * 60.0 / float(source.sample_seconds)
    ph = cls['phase']
    return {
        'extent': rule.extent, 'b0_minutes': ph['b0_minutes'], 'n_lab': int(len(br)),
        'n_valid': int((br['status'] == 'valid').sum()), 'n_invalid': int((br['status'] == 'invalid_code').sum()),
        'n_routine': int((kinds == 'routine').sum()), 'n_extra': int((kinds == 'extra').sum()),
        'n_unclassified': int((kinds == 'unclassified').sum()),
        'n_missing_slots': int(slots['missing'].astype(bool).sum()) if len(slots) else 0,
        'by_reason': by_reason, 'n_kept': int(len(kept)),
        'n_extra_same_period': int(routine['extra_same_period'].astype(bool).sum()),
        'n_earlier_close': int(routine['earlier_close'].astype(bool).sum()), 'n_extra_near_routine': int(near),
        'near_boundary_frac': None, 'per_interval': per_interval,
        'phase': {'median_minutes': ph['median_minutes'], 'min_minutes': ph['min_minutes'],
                  'max_minutes': ph['max_minutes']},
        'expected_rows': expected, 'params_checked': bool(params), 'stamp': source.stamp,
        'stamp_recorded': bool(source.stamp_recorded),
    }


# ---------------------------------------------------------------- 分割點（W3a §4.8）

def shares_rows(a, b) -> bool:
    """兩個列範圍 [s, e) 相交（AF5a 的依時間 5 塊交界用同一個函式）。"""
    return bool(a[0] < b[1] and b[0] < a[1])


def time_split(result: dict, *, valid_frac=None, gold=None) -> dict:
    """依時間的分割點（W3a §4.8）：可用批（``batch_rows`` 裡 reason=='usable'，與 ``keep`` 無關）依取樣時間前
    1 − valid_frac 建模、後 valid_frac 驗證。分割點在 Gold 之前定、只看候選的取樣時間（不看化驗值、不看 Gold）。

    Args:
        result: ``lab_batches`` 的回傳。
        valid_frac: 驗證比例（None＝``DEFAULT.batch_valid_frac``＝0.2）；n_valid＝floor(n × valid_frac + 1e−9)。
        gold: Gold 批的 sample_id 集合（None＝全部候選）。

    Returns:
        JSON 安全的 dict：rule、valid_frac、n_candidates、n_train_side、n_valid_side、split_time（ISO 或 None）、
        train_ids、valid_ids、train_dropped_shared_ids、valid_side_excluded_ids、valid_side_box_excluded_ids、
        valid_only_intervals、fingerprint。

    Raises:
        ValueError: gold 含不是候選的批；valid_frac 不在 [0, 1)。
    """
    frac = DEFAULT.batch_valid_frac if valid_frac is None else valid_frac
    if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not 0 <= float(frac) < 1:
        raise ValueError('驗證比例要大於等於 0、小於 1。')
    frac = float(frac)
    br = result['batch_rows']
    cand = br[br['reason'] == 'usable']
    ids = [str(x) for x in cand['sample_id']]
    t = np.asarray(pd.DatetimeIndex(cand['sample_time']).as_unit('ns').asi8, dtype=np.int64) if len(cand) \
        else np.empty(0, dtype=np.int64)
    n = len(ids)
    n_valid = int(math.floor(n * frac + 1e-9))
    n_train = n - n_valid
    split_ns = int(t[n_train]) if n_valid >= 1 else None
    if gold is None:
        gold_set = set(ids)
    else:
        gold_set = {str(x) for x in gold}
        stray = sorted(gold_set - set(ids))
        if stray:
            raise ValueError(f"Gold 批只能從可用的例行批裡選：{'、'.join(stray[:3])}。")
    train_side = [i for i, x in zip(ids, t) if split_ns is None or x < split_ns]
    valid_side = [i for i, x in zip(ids, t) if split_ns is not None and x >= split_ns]
    train0 = [i for i in train_side if i in gold_set]
    valid_ids = [i for i in valid_side if i in gold_set]
    span = {str(sid): (int(a), int(b)) for sid, a, b in zip(cand['sample_id'], cand['row_start'], cand['row_end'])}
    dropped = [i for i in train0 if any(shares_rows(span[i], span[v]) for v in valid_ids)]
    train_ids = [i for i in train0 if i not in set(dropped)]
    box: list = []
    if split_ns is not None:
        merged = (result.get('intervals') or {}).get('merged')
        upper = None if not merged else _tz_ns(merged[-1][1])
        rt = br[br['kind'] == 'routine']
        rt_t = np.asarray(pd.DatetimeIndex(rt['sample_time']).as_unit('ns').asi8, dtype=np.int64) if len(rt) \
            else np.empty(0, dtype=np.int64)
        for sid, x, end, main, rs in zip(rt['sample_id'], rt_t, rt['window_end'], rt['reason'], rt['reasons']):
            # 「在最後一個建模區間的迄之前」比時窗最後一刻（window_end − 1 奈秒），和 interval 的歸段同一個錨點（F3）：
            # 設了延遲時，迄之後取樣、時窗在框內、只因框選不能用的批也要算進「框選 a 批」（2026-11 AF2 最後一輪 G1）
            last = None if pd.isna(end) else int(pd.Timestamp(end).value) - 1
            if x >= split_ns and last is not None and (upper is None or last < upper) and main != 'usable' \
                    and set(rs) <= _BOX_ONLY:
                box.append(str(sid))
    iv: dict[str, int | None] = {str(sid): (None if pd.isna(k) else int(k))
                                 for sid, k in zip(cand['sample_id'], cand['interval'])}
    train_iv = {k for k in (iv[i] for i in train_ids) if k is not None}
    valid_only = sorted({k for k in (iv[i] for i in valid_ids) if k is not None} - train_iv)
    intervals = result.get('intervals') or {}
    payload = {'candidates': ids, 'split_time': None if split_ns is None else _iso(split_ns), 'valid_frac': frac,
               'batch_rule': result['rule'], 'params': list(result['params']), 'modeling': intervals.get('modeling'),
               'excluded': intervals.get('excluded')}
    fingerprint = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                            separators=(',', ':')).encode('utf-8')).hexdigest()
    return {'rule': 'global_last_20pct', 'valid_frac': frac, 'n_candidates': int(n), 'n_train_side': int(len(train_side)),
            'n_valid_side': int(len(valid_side)), 'split_time': None if split_ns is None else _iso(split_ns),
            'train_ids': train_ids, 'valid_ids': valid_ids, 'train_dropped_shared_ids': dropped,
            'valid_side_excluded_ids': [i for i in valid_side if i not in gold_set],
            'valid_side_box_excluded_ids': box, 'valid_only_intervals': [int(k) for k in valid_only],
            'fingerprint': fingerprint}


def default_rule(source: LabSource, *, extent=None) -> LabRule:
    """預設規則（W3a §4.1）：例行間隔＝``routine_overview`` 的建議（沒有時 ``DEFAULT.lab_cadence_minutes``）；批的範圍＝
    參數或 ``DEFAULT.lab_extent``；'fixed' 的每批長度＝例行間隔、'between' 是 None；其餘取 ``config.DEFAULT`` 的 lab_*；
    時區＝``source.timezone``。示範資料（TEP）因此是例行間隔 20 分鐘、批長 20 分鐘、容許 ±3.33 分鐘、延遲 0、完整度 90%。

    Raises:
        ValueError: 這份資料沒有記錄時區。
    """
    if not source.timezone:
        raise ValueError('例行時刻要用哪個時區算沒有記錄，請選時區。')
    ext = DEFAULT.lab_extent if extent is None else extent
    ov = routine_overview(source.samples, cadence_minutes=DEFAULT.lab_cadence_minutes, timezone=source.timezone)
    cadence = ov['suggested_cadence_minutes'] or DEFAULT.lab_cadence_minutes
    return LabRule(timezone=source.timezone, cadence_minutes=cadence, extent=ext,
                   window_minutes=cadence if ext == 'fixed' else None, delay_minutes=DEFAULT.lab_delay_minutes,
                   tol_frac=DEFAULT.lab_routine_tol_frac, trailing_periods=DEFAULT.lab_phase_trailing_periods,
                   min_n=DEFAULT.lab_phase_min_n, recent_n=DEFAULT.lab_phase_recent_n,
                   per_param_min=DEFAULT.lab_per_param_min, min_steady=DEFAULT.lab_min_steady)
