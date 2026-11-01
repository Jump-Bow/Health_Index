"""Immutable external data and frozen-X evaluations; never writes live model/incident stores.

The catalog owns uploads, snapshots, reports and request status only. Legacy model
registries are read strictly. Files are sealed before a short SQLite transaction
publishes their references. This is offline hindsight analysis, not PI ingestion.
"""
from __future__ import annotations

import csv
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import io
import json
import os
import re
from pathlib import Path
import sqlite3
import struct
import time
import unicodedata
from uuid import uuid4
import zipfile
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pytz

from ..preprocess.temporal import time_index
from ..interface import RESERVED as INTERFACE_RESERVED
from . import policy as _policy
from . import validity as validity_mod
from . import validity_context
from .bundle import load
from .runner import RunnerState, poll_once
from .sources import (SEG_SHORT_GAP, SEG_STOP, FrameSource, StopGapConflict, segment_starts, stop_gap_conflict,
                      stop_gap_conflict_message)

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100000
MAX_COLUMNS = 256
RESERVED = set(INTERFACE_RESERVED) | {'campaign_id', 'source_row', 'y_value', 'y_timestamp'}
ISO_CLOCK = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?$')


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _read_settled(path, attempts=6, first_wait=0.02):
    """讀剛封存好的檔。Windows 上別的執行緒剛把檔換到這個名字、還沒收尾時（防毒軟體掃新檔也可能，NOT VERIFIED），讀檔偶爾會短暫丟
    PermissionError（2026-10-31 量到：修掉覆寫之後，並發匯入 300 次仍有數次，次數視機器忙碌程度）；照 0.02、0.04…秒重試，
    最多約 0.6 秒，仍失敗就照原樣丟出。"""
    wait = first_wait
    for attempt in range(attempts):
        try:
            return path.read_bytes()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(wait)
            wait *= 2


def _now():
    return datetime.now(timezone.utc).isoformat()


def _positive(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{label}必須是正數。') from None
    if not np.isfinite(number) or number <= 0:
        raise ValueError(f'{label}必須是正數。')
    return number


# ---------- 2026-10 P0-11：時區（使用者裁決 Q6）----------
# 固定時差選項：顯示與保存都用「UTC+08:00」這種直覺寫法；內部換成 pytz 固定時差，不沿用 Etc/GMT-8（正負號相反）。
FIXED_ZONE = re.compile(r'^UTC([+-])(\d{2}):(\d{2})$')
_POSIX_RULES = {'EST5EDT': '美國東部時間', 'CST6CDT': '美國中部時間', 'MST7MDT': '美國山區時間', 'PST8PDT': '美國太平洋時間'}
_FIXED_ABBR = {'EST': 5, 'MST': 7, 'HST': 10}
TAIPEI = pytz.timezone('Asia/Taipei')


def fixed_zone_text(minutes, *, display=True):
    """固定時差（分鐘）→「UTC+08:00」；display=True 時負號用 −（U+2212），保存值一律用 ASCII 的 -。"""
    sign = '+' if minutes >= 0 else ('−' if display else '-')
    hours, rest = divmod(abs(int(minutes)), 60)
    return f'UTC{sign}{hours:02d}:{rest:02d}'


def zone_display(zone):
    """畫面上的時區名稱：固定時差寫成「固定 UTC+08:00（不含日光節約）」，其他照原名。"""
    text = str(zone or '').strip()
    m = FIXED_ZONE.fullmatch(text)
    if m:
        minutes = (int(m.group(2)) * 60 + int(m.group(3))) * (1 if m.group(1) == '+' else -1)
        return f'固定 {fixed_zone_text(minutes)}（不含日光節約）'
    return text


def zone_trap(zone):
    """合法、但換算會默默差 1～16 小時的時區名稱 → 白話說明；其他名稱回 None（不分大小寫，純函式）。

    Etc/GMT±N 的正負號和一般寫法相反；EST／MST／HST 是不含日光節約的固定時差；CST6CDT 這類是美國的時區規則
    （CST 常被誤認成台灣的 CST）；Factory 不是真實時區。舊快照的警告也用這個函式。
    """
    text = str(zone or '').strip()
    m = re.fullmatch(r'(?:etc/)?gmt([+-])(\d{1,2})', text, re.I)
    if m:
        n = int(m.group(2))
        if n == 0:
            return f'「{text}」是 UTC 的另一種寫法；為避免和 Etc/GMT±N 相反的正負號混淆，請直接選「UTC」。'
        actual, meant = ('−', '+') if m.group(1) == '+' else ('+', '−')
        return (f'時區「{text}」的正負號和一般寫法相反，實際代表 UTC{actual}{n}。如果你要的是 UTC{meant}{n}，請改選地區名稱'
                f'（台灣請選「Asia/Taipei（台灣）」），或清單中的「固定 UTC{meant}{n:02d}:00（不含日光節約）」。')
    if text.upper() in _FIXED_ABBR:
        h = _FIXED_ABBR[text.upper()]
        return (f'「{text}」是固定 UTC−{h} 的縮寫，不含日光節約，常被誤認成當地的一般時間。請改選地區名稱（例如 '
                f'America/New_York）；若確定 DCS 全年都用 UTC−{h}，請選清單中的「固定 UTC−{h:02d}:00（不含日光節約）」。')
    if re.fullmatch(r'[A-Z]{3}\d{1,2}[A-Z]{3}', text, re.I):
        name = _POSIX_RULES.get(text.upper(), '美國的時區規則')
        return (f'「{text}」是{name}（含美國的日光節約規則），不是台灣的 CST。請改選地區名稱，例如 Asia/Taipei 或 '
                'America/Chicago。')
    if text.lower() == 'factory':
        return f'「{text}」不是真實時區，請從清單選擇地區名稱，例如 Asia/Taipei。'
    return None


def _zone(zone):
    """時區名稱 → 換算用的 tzinfo（pytz；pandas 2.x 換算本來就用 pytz，所以「驗證通過」等於「換算得了」）。

    pytz 不分大小寫：以前能保存的 asia/taipei、ROC、US/Eastern 照常接受（身分不變，mapping 保存原字串）；只拒收
    zone_trap 列出的陷阱名稱。錯誤一律白話中文。
    """
    text = str(zone or '').strip()
    if not text:
        raise ValueError('這份資料的時間沒有寫時差，必須選「原始時間的時區」。')
    m = FIXED_ZONE.fullmatch(text)
    if m:
        hours, minutes = int(m.group(2)), int(m.group(3))
        if minutes >= 60 or hours * 60 + minutes > 14 * 60:
            raise ValueError(f'時區「{text}」的時差超出範圍（最多 ±14 小時、分鐘 00–59），請從清單選擇。')
        return pytz.FixedOffset((hours * 60 + minutes) * (1 if m.group(1) == '+' else -1))
    trap = zone_trap(text)
    if trap:
        raise ValueError(trap)
    try:
        return pytz.timezone(text)
    except Exception:
        raise ValueError(f'找不到時區「{text}」。請從清單選擇：台灣請選「Asia/Taipei（台灣）」；DCS 全年用固定時差時，'
                         '請選「固定 UTC+08:00（不含日光節約）」這類選項；不要手打 UTC+8 或 GMT+8。') from None


def _where(rows, i):
    return f'第 {rows[i]} 列' if rows is not None else f'第 {i + 1} 筆'


def _raw_text(value):
    if isinstance(value, (datetime, pd.Timestamp)):
        return pd.Timestamp(value).isoformat(sep=' ')
    return str(value).strip()


def _blank(value):
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _clock_problem(values, rows):
    """time_index 失敗時才跑：逐格找出第一個出錯的列，組成白話訊息。"""
    stamps = []
    for i, value in enumerate(values):
        try:
            stamp = pd.Timestamp(value)
        except Exception:
            return f'{_where(rows, i)}的時間「{_raw_text(value)}」不是存在的日期或時刻，請修正原檔。'
        if pd.isna(stamp):
            return f'{_where(rows, i)}的時間是空白。系統不會補時間，請在原檔補上後重新匯入。'
        stamps.append(stamp)
    aware = [s.tzinfo is not None for s in stamps]
    j = next((i for i, a in enumerate(aware) if a != aware[0]), None)
    if j is not None:
        first, other = ('有', '沒有') if aware[0] else ('沒有', '有')
        return (f'時間欄混用兩種寫法：{_where(rows, 0)}{first}寫時差（例如 +08:00），{_where(rows, j)}{other}。'
                '請統一後重新匯入。')
    return '時間欄無法換算，請確認每一列都是「2026-09-01 09:40」這種「年-月-日 時:分」的寫法。'


def _dst_problem(clock, tz, zone, values, rows):
    for i, stamp in enumerate(clock):
        try:
            stamp.tz_localize(tz, ambiguous='raise', nonexistent='raise')
        except Exception as exc:
            kind = '不存在' if 'NonExistent' in type(exc).__name__ else '出現兩次'
            return (f'{_where(rows, i)}的時間「{_raw_text(values[i])}」在 {zone_display(zone)} 剛好遇到日光節約時間切換，'
                    f'這個時刻{kind}，無法確定是哪一個。請用寫明時差的時間（例如 -05:00）或 UTC 重新匯出。')
    return f'時間無法依 {zone_display(zone)} 換算，請改用寫明時差的時間或 UTC 重新匯出。'


def _clock(values, zone, rows=None):
    """時間 → UTC。錯誤一律白話中文並指出原檔第幾列（rows＝原檔列號；沒給時寫第幾筆）。

    只有欄位裡真的有沒寫時差的時間才驗證時區（時間已寫時差時，選任何時區的既有行為都不變）。換算結果與改動前逐位元相同。
    """
    values = list(values)
    rows = None if rows is None else [int(r) for r in rows]
    for i, value in enumerate(values):
        if _blank(value):
            raise ValueError(f'{_where(rows, i)}的時間是空白。系統不會補時間，請在原檔補上後重新匯入。')
        if not isinstance(value, (datetime, pd.Timestamp, np.datetime64)) and (
            not isinstance(value, str) or not ISO_CLOCK.fullmatch(value.strip())
        ):
            raise ValueError(f'{_where(rows, i)}的時間「{_raw_text(value)}」格式無法確認，請改成「2026-09-01 09:40」這種'
                             '「年-月-日 時:分」的寫法；Excel 的日期儲存格也可以。不接受只有時間或月日不明的格式。')
    try:
        clock = time_index(values, name='timestamp')
    except Exception as exc:
        raise ValueError(_clock_problem(values, rows)) from exc
    if clock.hasnans:
        i = int(np.flatnonzero(clock.isna())[0])
        raise ValueError(f'{_where(rows, i)}的時間是空白。系統不會補時間，請在原檔補上後重新匯入。')
    if clock.tz is None:
        tz = _zone(zone)
        try:
            clock = clock.tz_localize(tz, ambiguous='raise', nonexistent='raise')
        except Exception as exc:
            raise ValueError(_dst_problem(clock, tz, zone, values, rows)) from exc
    return clock.tz_convert('UTC')


def clock_preview(values, rows, zone, n=3):
    """時間換算核對（純函式，前端核對表用；保存時不呼叫）：用和保存相同的 _clock 換算頭尾各 n 筆。

    回傳 rows=[{row, raw, local, utc, taipei}]、aware、assumption（系統的假設，白話）、dst_changes（第一筆到最後一筆
    之間所選時區 UTC 時差改變的日期）。錯誤沿用 _clock 的中文 ValueError。
    """
    values, rows = list(values), [int(r) for r in rows]
    keep = sorted(set(range(min(n, len(values)))) | set(range(max(0, len(values) - n), len(values))))
    sub, sub_rows = [values[i] for i in keep], [rows[i] for i in keep]
    utc = _clock(sub, zone, sub_rows)
    aware = pd.Timestamp(sub[0]).tzinfo is not None
    try:
        tz = _zone(zone)
    except ValueError:
        tz = None  # 只有時間已寫時差時會走到這裡（沒寫時差時 _clock 已經擋下）
    fmt = '%Y-%m-%d %H:%M:%S'
    out = [dict(row=r, raw=_raw_text(v), local=t.tz_convert(tz).strftime(fmt) if tz is not None else '',
                utc=t.isoformat(), taipei=t.tz_convert(TAIPEI).strftime(fmt)) for r, v, t in zip(sub_rows, sub, utc)]
    first = out[0]
    if aware:
        assumption = '這份檔案的時間已經寫明時差（例如 +08:00），系統直接採用，上方的時區選項不影響保存的時間。'
    else:
        assumption = (f"系統會把第 {first['row']} 列的「{first['raw']}」當成 {zone_display(zone)} 的 {first['local'][11:16]} 保存，"
                      f"也就是台灣時間 {first['taipei'][:16]}。")
        assumption += ('如果這份檔案其實是台灣當地時間，請改選 Asia/Taipei（台灣）。' if tz is pytz.utc else
                       '如果這份檔案是從 PI 以 UTC 匯出、時間沒寫時差，請改選 UTC。')
    changes = []
    if not aware and tz is not None:
        days = pd.date_range(utc.min().floor('D'), utc.max().floor('D') + pd.Timedelta(days=1), freq='D')
        offsets = [d.tz_convert(tz).utcoffset() for d in days]
        changes = [days[i].tz_convert(tz).strftime('%Y-%m-%d') for i in range(1, len(days)) if offsets[i] != offsets[i - 1]]
    return dict(rows=out, aware=aware, assumption=assumption, dst_changes=changes, zone=zone_display(zone))


def local_span(summary, zone):
    """資料起訖（UTC）→「2026-09-01 08:00 ～ 21:59（Asia/Taipei）＝ UTC 00:00 ～ 13:59」；時區無法辨識時只顯示 UTC。"""
    try:
        a, b = pd.Timestamp(summary['start']), pd.Timestamp(summary['end'])
        if a.tzinfo is None or b.tzinfo is None:
            raise ValueError('沒有時區')
    except (KeyError, TypeError, ValueError):
        return f"{summary.get('start')} ～ {summary.get('end')}"
    utc_text = f"{a.strftime('%Y-%m-%d %H:%M')} ～ {b.strftime('%Y-%m-%d %H:%M')}"
    try:
        tz = _zone(zone)
    except ValueError:
        return f'UTC {utc_text}'
    la, lb = a.tz_convert(tz), b.tz_convert(tz)
    return f"{la.strftime('%Y-%m-%d %H:%M')} ～ {lb.strftime('%Y-%m-%d %H:%M')}（{zone_display(zone)}）＝ UTC {utc_text}"


# ---------- 2026-10 P0-11：儀表無效值宣告（使用者裁決 Q1、Q5）----------
DEFAULT_INVALID_CODES = (-9999.0, -99999.0, 99999.0)  # 畫面預設帶入（不含 9999）；後端不自動套用，不猜
EXCURSION_STEPS = 10  # 逐步越界判定的倍數（暫定，NOT VERIFIED on real plant data；只用來提醒）


class RangeConfirmationRequired(ValueError):
    """量測極限疑似被填成規格界限（數值從範圍內逐步越界）：須勾選確認才能保存（使用者裁決 Q5）。
    ``columns``＝這次被提醒（疑似越界）的參數（P1-M7 收尾：確認時比對，參數變了要重新提醒）。"""

    def __init__(self, message, columns=()):
        super().__init__(message)
        self.columns = list(columns)


class TextOnlyColumns(ValueError):
    """API 抓歷史資料時，某參數整欄沒有任何數值、只有沒宣告的文字（P1-M7 收尾：多半是欄位對應錯了）→ 擋下。"""


# ---------- 2026-10 D1（施工圖 W1）：資料版本 schema 2（npz：製程表＋化驗表）、點位描述、取值方式 ----------
# 畫面與訊息照 W1 的字寫「化驗值」（使用者 2026-10-31 裁決）；程式識別字與存檔的鍵照 W1（lab…）。
SNAPSHOT_SCHEMA = 2
VALUE_KINDS = {'time_weighted_average': '時間加權平均', 'interpolated': '當時內插值', 'snapshot': '前一筆值（快照）'}
TIME_STAMP_AT = {'start': '區間起點', 'end': '區間終點'}
LAB_STATUS = ('valid', 'invalid_code')          # 索引＝資料檔裡的 int8 碼
LAB_DENSE_SHARE = 0.5                            # 暫定（審查 A S10）：超過一半的列有化驗值
LAB_SAME_RUN = 6                                 # 暫定：連續 6 列以上同值
LAB_PLACEHOLDER_SHARE = 0.5                      # 暫定（W1 第二版，審查 A S-4）：超過一半的列是無效值代碼
LAB_ITEM_MAX, DESCRIPTION_MAX = 40, 200
V2_MEMBER_MAX = 2_000_000_000                    # < ZIP64_LIMIT ÷ 1.05：成員不用 zip64（W1 §3.3 第 3 項）
V2_FILE_MAX = zipfile.ZIP64_LIMIT                # 2,147,483,647：整個檔不用 zip64
_V2_TEXT = ('machine_id', 'grade_label', 'mode', 'campaign_id')
_V2_DATE = (1980, 1, 1, 0, 0, 0)
_ZIP_MAGIC = b'PK\x03\x04'
# 化驗值欄的確認句：畫面的勾選框（frontend.data_workspace）與擋下保存的訊息（lab_warning）共用這一句
LAB_CONFIRM_LABEL = '我確認這幾欄是一筆一筆的化驗值（不是 PI 平均或保持上一筆的值）'


class LabConfirmationRequired(ValueError):
    """化驗值欄看起來是 PI 平均、保持的值，或沒化驗的列填了代碼（W1 §4.3）：要勾選確認才保存。
    ``columns``＝被點名的原檔欄名（排序）。"""

    def __init__(self, message, columns=()):
        super().__init__(message)
        self.columns = list(columns)


class LabUnavailable(ValueError):
    """這份資料版本沒有可用的化驗表。``reason``＝legacy_version（化驗表功能之前存的 v1；AF2 再加 not_declared）。
    是 ValueError：呼叫端照舊當成使用者看得懂的錯誤。"""

    def __init__(self, message, *, reason):
        super().__init__(message)
        self.reason = reason


# ---------- 2026-10 A6（GAP-R1.1.3.1 批 1＋動工前補遺）：標籤空白、模式值看不懂時的事實句 ----------
LABEL_MODES = ('steady', 'transition', 'maintenance')
_LABEL_ROLE_ZH = {'machine': '機台', 'product': '產品', 'mode': '模式', 'campaign': '生產段'}
_LABEL_RUNS = 3  # 事實句最多列出幾段連續列（其餘寫「另有 N 處沒有列出」）


def _label_place(run):
    """一段連續的違規列 → 「第 a～b 列（時間「t1」～「t2」）」；單列「第 a 列（時間「t」）」（原檔時間文字，比照 _order_problem）。"""
    if run['first_row'] == run['last_row']:
        return f"第 {run['first_row']} 列（時間「{run['first_text']}」）"
    return f"第 {run['first_row']}～{run['last_row']} 列（時間「{run['first_text']}」～「{run['last_text']}」）"


class LabelProblem(ValueError):
    """機台、產品、模式、生產段欄空白，或模式欄的值不是 steady／transition／maintenance → 擋下（使用者 R1.1.3.1-Q1 (a)：
    不改成「只標那幾筆、其餘照收」）。是 ValueError：既有的 ``except ValueError`` 路徑不改也照常運作，只是訊息變清楚。

    ``role``＝machine｜product｜mode｜campaign；``kind``＝blank｜mode_value；``count``＝違規列數；``runs``＝最多 3 段連續的
    原檔列（``{first_row, last_row, rows, first_text, last_text, first_ns, last_ns}``；連續＝原檔列號相差 1）；
    ``more_runs``＝沒列出的段數；``mode_column``＝這份欄位對應有沒有選模式欄（只影響出路句的「模式填 maintenance」；
    **沒有預設值**：呼叫端漏傳就 TypeError，不會默默寫錯句子）；``values``＝mode_value 的前 3 名 {文字: 列數}；
    ``last_ns``＝違規列裡最晚的資料時間（UTC 奈秒；自動監控出路句的「重新開始收」時間由它算）。
    ``str(exc)``＝事實句（不含出路；出路句由 ``label_problem_advice`` 依來源種類另接）。"""

    def __init__(self, role, column, kind, *, count, runs, mode_column, more_runs=0, values=None, last_ns=None):
        self.role, self.column, self.kind = role, column, kind
        self.count, self.runs, self.mode_column = int(count), list(runs), bool(mode_column)
        self.more_runs, self.values, self.last_ns = int(more_runs), dict(values or {}), last_ns
        super().__init__(self.describe())

    def describe(self, place=None):
        """事實句；``place(run) -> str`` 寫每一段的位置（None＝原檔列號與原檔時間文字；API 資料流另傳，寫資料時間）。"""
        where = '、'.join((place or _label_place)(run) for run in self.runs)
        more = f'；另有 {self.more_runs} 處沒有列出' if self.more_runs else ''
        if self.kind == 'blank':
            return (f'{self.column}（{_LABEL_ROLE_ZH[self.role]}欄）有 {self.count} 列空白：{where}{more}。'
                    '這一欄不能空白，系統不會猜。')
        examples = '、'.join(f'「{text}」{n} 列' for text, n in self.values.items())
        first = next(iter(self.values), '')
        return (f'{self.column}（模式欄）有 {self.count} 列不是 {"、".join(LABEL_MODES)}（例如{examples}）：{where}{more}。'
                f'模式欄只接受這三個全小寫的值，系統不會猜「{first}」是哪一種。')


def _label_problem(role, column, kind, bad, rows, raw_times, ns, *, mode_column, texts=None):
    """組 ``LabelProblem``（normalize_frame 與自動監控的機台欄檢查共用：列號合併、時間、最多 3 段的規則只有一份）。
    ``bad``＝布林遮罩，與 ``rows``（原檔列號）、``raw_times``（原始時間值）、``ns``（int64 UTC 奈秒）逐列對齊；
    ``texts``＝逐列文字（只有 mode_value 傳）：在違規列裡數每種文字的列數，依列數多到少、同數依先出現，取前 3 名。"""
    bad = np.asarray(bad, dtype=bool)
    rows = np.asarray(rows, dtype=np.int64)
    ns = np.asarray(ns, dtype=np.int64)
    raw_times = list(raw_times)
    idx = np.flatnonzero(bad)
    groups = np.split(idx, np.flatnonzero(np.diff(rows[idx]) != 1) + 1) if idx.size else []
    runs = [dict(first_row=int(rows[g[0]]), last_row=int(rows[g[-1]]), rows=int(g.size),
                 first_text=_raw_text(raw_times[g[0]]), last_text=_raw_text(raw_times[g[-1]]),
                 first_ns=int(ns[g[0]]), last_ns=int(ns[g[-1]])) for g in groups[:_LABEL_RUNS]]
    values = None
    if texts is not None:
        texts = list(texts)
        counts = {}
        for i in idx:
            text = str(texts[i])
            counts[text] = counts.get(text, 0) + 1
        values = dict(sorted(counts.items(), key=lambda kv: -kv[1])[:3])  # sorted 是穩定排序：同數維持先出現的順序
    return LabelProblem(role, column, kind, count=int(idx.size), runs=runs, mode_column=mode_column,
                        more_runs=max(0, len(groups) - _LABEL_RUNS), values=values,
                        last_ns=int(ns[idx].max()) if idx.size else None)


_CODE_ITEM_SPLIT = re.compile(r'[、,，;；\r\n]+')


def _is_number_text(text):
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def split_codes(text):
    """「-9999、99999」「−9999，99999」→ ['-9999', '99999']（頓號、半形／全形逗號、分號、空白都可分隔）。

    2026-10 P1-M5（使用者裁決 Q-M3：每個參數可宣告文字型無效值代碼）：以「、」、逗號、分號分開的每一段，全部是數字時
    （含舊寫法「-9999 99999」用空白分開）逐一拆開；全部不是數字時整段當一個文字代碼（「Bad Input」中間的空白保留
    成一格）；數字與文字混在同一段時原樣回傳那一段，交給後端說明「請用「、」分開」（不猜）。"""
    text = str(text or '').replace('−', '-').replace('－', '-')
    out = []
    for part in _CODE_ITEM_SPLIT.split(text):
        words = part.split()
        if not words:
            continue
        if all(_is_number_text(w) for w in words):
            out.extend(words)
        else:
            out.append(' '.join(words))
    return out


def _text_code(value, label):
    """宣告的一個代碼若是文字型無效值代碼 → 正規化後的文字（連續空白併成一格）；是數字或像手誤的數字 → None
    （交給 _decl_number 判斷／報錯）。

    文字代碼至少要有 2 個英文字母，或含中文等非英文字母（例如「Bad Input」「I/O Timeout」「壞值」）：只多一個英文
    字母的寫法（9999O、-9999l）多半是數字手誤，當成文字收下的話真正的 -9999 就不會被標成無效（不猜，照舊擋下）。
    同一格數字與文字混寫（「-9999 Bad Input」）→ 白話錯誤。"""
    if not isinstance(value, str):
        return None
    text = ' '.join(value.replace('−', '-').replace('－', '-').split())
    if not text or _is_number_text(text):
        return None
    words = text.split()
    if len(words) > 1 and any(_is_number_text(w) for w in words):
        raise ValueError(f'{label}「{value}」同時有數字與文字；多個代碼請用「、」分開，例如：-9999、Bad Input。')
    letters = sum(ch.isascii() and ch.isalpha() for ch in text)
    if letters >= 2 or any(ch.isalpha() and not ch.isascii() for ch in text):
        return text
    return None


def number_text(value):
    """數字的白話寫法：整數不帶 .0（-9999.0 → -9999），其他保留完整精度。"""
    value = float(value)
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


def _decl_blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _decl_number(value, label, *, kind):
    if isinstance(value, bool):
        raise ValueError(f'{label}「{value}」不是數字。')
    text = value.strip().replace('−', '-').replace('－', '-') if isinstance(value, str) else value
    try:
        number = float(text)
    except (TypeError, ValueError):
        hint = ('多個代碼請用「、」或逗號分開，例如：-9999、99999；儀表的狀態文字要寫完整（例如 Bad Input）。'
                if kind == 'code' else '')
        raise ValueError(f'{label}「{value}」不是數字。{hint}') from None
    if not np.isfinite(number):
        tail = '' if kind == 'code' else '；不限制請留空'
        raise ValueError(f'{label}不能是 nan 或無限大（目前填「{value}」）{tail}。')
    return number + 0.0  # 去掉負零


def _invalid_rule(mapping):
    """解析並驗證宣告 → (codes={欄: 排序去重的 float list}, ranges={欄: [下限|None, 上限|None]})；空宣告回 ({}, {})。

    invalid_codes 每個參數各自一組（使用者裁決 Q1）；valid_ranges 是**儀表量測極限**（物理量程），不是規格界限。
    '' 與空白字串、None 都等於沒填；nan、無限大、非數字、非已選 X 一律白話中文錯誤並指名欄位與值。
    2026-10 P1-M5（使用者裁決 Q-M3）：代碼也可以是儀表的狀態文字（``_text_code`` 的規則）；每組依「數字由小到大、
    再文字依字母順序」排列（沒有文字代碼時與改動前逐位元相同）。
    """
    features = set(mapping.get('features') or [])
    raw_codes, raw_ranges = mapping.get('invalid_codes') or {}, mapping.get('valid_ranges') or {}
    if not isinstance(raw_codes, dict) or not isinstance(raw_ranges, dict):
        raise ValueError('無效值代碼與量測極限要逐參數填寫（每個製程參數各自一組）。')
    codes = {}
    for col, items in raw_codes.items():
        items = split_codes(items) if isinstance(items, str) else ([] if items is None else
                                                                   items if isinstance(items, (list, tuple)) else [items])
        items = [v for v in items if not _decl_blank(v)]
        if not items:
            continue
        if col not in features:
            raise ValueError(f'{col} 不是已選的製程參數，不能設定無效值代碼。')
        label = f'{col} 的無效值代碼'
        texts = {t for t in (_text_code(v, label) for v in items) if t is not None}
        numbers = {_decl_number(v, label, kind='code') for v in items if _text_code(v, label) is None}
        codes[col] = sorted(numbers) + sorted(texts)
    ranges = {}
    for col, pair in raw_ranges.items():
        if pair is None:
            continue
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f'{col} 的量測極限要填「下限、上限」兩格（不限制請留空）。')
        low, high = (None if _decl_blank(v) else _decl_number(v, f'{col} 的{name}', kind='range')
                     for v, name in zip(pair, ('量測下限', '量測上限')))
        if low is None and high is None:
            continue
        if col not in features:
            raise ValueError(f'{col} 不是已選的製程參數，不能設定量測極限。')
        if low is not None and high is not None and not low < high:
            raise ValueError(f'{col} 的量測下限要小於上限（目前是 {number_text(low)} ～ {number_text(high)}）。')
        ranges[col] = [low, high]
    return codes, ranges


_LAB_KEYS = ('item', 'unit', 'spec_low', 'spec_high', 'invalid_codes', 'description')
_LAB_ROLES = ('timestamp', 'machine_column', 'product_column', 'mode_column', 'campaign_column', 'y_column')
_DECLARATIONS = ('invalid_codes', 'valid_ranges', 'lab', 'descriptions', 'value_kind', 'time_stamp_at', 'value_kind_confirmed')


def _has_control(text):
    return any(unicodedata.category(ch) == 'Cc' for ch in text)


def _check_description(column, text):
    if len(text) > DESCRIPTION_MAX:
        raise ValueError(f'{column} 的點位描述最多 {DESCRIPTION_MAX} 個字（目前 {len(text)} 個字）。')
    if _has_control(text):
        raise ValueError(f'{column} 的點位描述不能含換行、Tab 這類控制字元，請改成一行文字。')


def _lab_rule(mapping):
    """化驗值欄的宣告（D1，W1 §4.5）→ {原檔欄名: {item, unit, spec_low, spec_high, invalid_codes, description}}，沒宣告
    （None 或 {}）回 {}。化驗項目名稱空白＝用欄名；1～40 字、不含 @ # 與控制字元、不分大小寫不得重複（AF2 用
    「{化驗項目}@{取樣時間}#{序號}」當批的識別碼）；單位必填；規格上下限是品質規格（不是儀表量程），兩個都有時下限要小於
    上限；無效值代碼照製程參數的規則（_invalid_rule）。化驗值欄不得同時是製程參數、角色欄、舊設定的 y_column 或保留欄名。
    錯誤一律白話中文並點名欄位。"""
    raw = mapping.get('lab')
    if raw is None or (isinstance(raw, dict) and not raw):
        return {}
    if not isinstance(raw, dict) or not all(isinstance(c, str) and c.strip() and isinstance(d, dict) for c, d in raw.items()):
        raise ValueError('化驗值欄位的設定要逐欄填寫（每個化驗值欄一組）。')
    features = set(mapping.get('features') or [])
    roles = {mapping.get(k) for k in _LAB_ROLES} - {None, ''}
    lab, seen = {}, {}
    for col, decl in raw.items():
        if col in features:
            raise ValueError(f'{col} 已選成製程參數 X，不能同時當化驗值欄。')
        if col in roles:
            raise ValueError(f'{col} 已是時間、機台、產品、模式、生產段欄或舊設定的品質量測欄（y_column），不能同時當化驗值欄。')
        if col in RESERVED:
            raise ValueError(f'{col} 是系統保留的欄名，不能當化驗值欄。')
        unknown = sorted(str(k) for k in set(decl) - set(_LAB_KEYS))
        if unknown:
            raise ValueError(f"化驗值欄「{col}」的設定有不認得的項目：{'、'.join(unknown)}。")
        item = str(decl.get('item') or '').strip() or col
        if len(item) > LAB_ITEM_MAX or '@' in item or '#' in item or _has_control(item):
            raise ValueError(f'化驗值欄「{col}」的化驗項目名稱不能空白、最多 {LAB_ITEM_MAX} 個字，也不能含「@」「#」'
                             '（之後用來組批次代號）。')
        if item.casefold() in seen:
            raise ValueError(f'化驗項目名稱「{item}」和「{seen[item.casefold()]}」重複（不分大小寫算同一個），請改成不同的名稱。')
        seen[item.casefold()] = item
        unit = str(decl.get('unit') or '').strip()
        if not unit:
            raise ValueError(f'化驗值欄「{col}」要註明單位；無因次請填 unitless，不可猜測。')
        low, high = (None if _decl_blank(decl.get(k)) else _decl_number(decl.get(k), f'化驗值欄「{col}」的{name}', kind='range')
                     for k, name in (('spec_low', '規格下限'), ('spec_high', '規格上限')))
        if low is not None and high is not None and not low < high:
            raise ValueError(f'化驗值欄「{col}」的規格下限要小於上限（目前是 {number_text(low)} ～ {number_text(high)}）。')
        codes, _ranges = _invalid_rule({'features': [col], 'invalid_codes': {col: decl.get('invalid_codes')}})
        description = str(decl.get('description') or '').strip()
        _check_description(col, description)
        lab[col] = dict(item=item, unit=unit, spec_low=low, spec_high=high, invalid_codes=codes.get(col, []),
                        description=description)
    return {c: lab[c] for c in sorted(lab)}


def _descriptions_rule(mapping):
    """製程參數的點位描述（D1，W1 §4.5）→ {參數: 描述}：去頭尾空白、最多 200 字、不含控制字元，鍵必須是已選的製程參數；
    空白的不放，全部空白回 {}（化驗值欄的描述在 lab 裡）。"""
    raw = mapping.get('descriptions')
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('點位描述要逐參數填寫（每個製程參數一格）。')
    features = set(mapping.get('features') or [])
    out = {}
    for col, text in raw.items():
        text = '' if text is None else str(text).strip()
        if not text:
            continue
        if col not in features:
            raise ValueError(f'{col} 不是已選的製程參數，不能填點位描述（化驗值欄的描述填在化驗值設定表）。')
        _check_description(col, text)
        out[col] = text
    return {c: out[c] for c in sorted(out)}


def _value_kind_rule(mapping):
    """製程參數的取值方式（D1，W1 §4.5）→ {value_kind, value_kind_confirmed, time_stamp_at（只有時間加權平均才存：當時值
    沒有區間）}；沒有選取值方式回 {}（不補鍵）。value_kind_confirmed 只認 True（有勾）；False、None＝沒勾；其他值擋下。"""
    kind, stamp, confirmed = (mapping.get(k) for k in ('value_kind', 'time_stamp_at', 'value_kind_confirmed'))
    if not (confirmed is None or confirmed is True or confirmed is False):
        raise ValueError('取值方式的確認只能是有勾或沒勾。')
    if kind is None or kind == '':
        if (stamp is not None and stamp != '') or confirmed is True:
            raise ValueError('沒有選取值方式，不能只填時間標記或勾確認。')
        return {}
    if not isinstance(kind, str) or kind not in VALUE_KINDS:
        raise ValueError(f'取值方式「{kind}」不認得；只能是時間加權平均、當時內插值或前一筆值（快照）。')
    out = dict(value_kind=kind, value_kind_confirmed=confirmed is True)
    if kind == 'time_weighted_average':
        if not isinstance(stamp, str) or stamp not in TIME_STAMP_AT:
            raise ValueError('時間加權平均要選時間標在區間起點或終點。')
        out['time_stamp_at'] = stamp
    return out


def value_kind_of(mapping):
    """資料版本 mapping 記的取值方式（D1 畫面用；D4、AF7 之後共用）→ {kind, stamp（None＝當時值，沒有區間）, confirmed}；
    沒有記錄 → None（＝未記錄，不擋，設計 §3.3）。"""
    kind = (mapping or {}).get('value_kind')
    if not kind:
        return None
    return dict(kind=kind, stamp=mapping.get('time_stamp_at') if kind == 'time_weighted_average' else None,
                confirmed=mapping.get('value_kind_confirmed') is True)


def canonical_mapping(mapping):
    """宣告正規化後**只有非空時**才放回 mapping（排序去重、去負零）；空宣告等於沒宣告，身分與改動前逐位元相同。

    2026-10 D1（W1 §4.5）：化驗值欄（lab）、製程參數的點位描述（descriptions）與取值方式（value_kind、time_stamp_at、
    value_kind_confirmed）也在這裡正規化，同一個意思只有一種寫法；沒有這些鍵（或是空的）的 mapping，輸出和改動前逐位相同，
    不替舊 mapping 補任何空鍵。資料來源設定也走這裡（ingest._check_mapping 先擋下 lab）。"""
    spec = {k: v for k, v in mapping.items() if k not in _DECLARATIONS}
    codes, ranges = _invalid_rule(mapping)
    if codes:
        spec['invalid_codes'] = {c: codes[c] for c in sorted(codes)}
    if ranges:
        spec['valid_ranges'] = {c: ranges[c] for c in sorted(ranges)}
    lab = _lab_rule(mapping)
    if lab:
        spec['lab'] = lab
    descriptions = _descriptions_rule(mapping)
    if descriptions:
        spec['descriptions'] = descriptions
    spec.update(_value_kind_rule(mapping))
    return spec


def _runs(mask):
    """一維布林陣列中連續 True 的 (起, 迄) 區間（迄不含）。"""
    if not mask.any():
        return []
    edges = np.diff(np.r_[0, mask.astype(np.int8), 0])
    return list(zip(np.flatnonzero(edges == 1).tolist(), np.flatnonzero(edges == -1).tolist()))


def _declared_detail(values, code_hit, out_hit, finite, groups, source_rows, counts):
    """一欄的宣告命中明細（只用有限值，_json(allow_nan=False) 安全）。runs／longest_run 依同機台時間順序計算。

    suspected_real_excursion（暫定規則，只提醒）：同機台每段連續超出量測極限的格子，取段前最後一個有效值與段內第一個
    被遮蔽的值；兩者差距 ≤ EXCURSION_STEPS × 該欄有效值的典型步距（|diff| 中位數）→ 像「從範圍內逐步越過界線」
    （真實偏移），計 1 段。斷線代碼的跳動比典型步距大好幾個數量級，不會被計入。
    """
    masked = code_hit | out_hit
    lengths, suspected = [], 0
    for idx in groups:
        m, vals = masked[idx], values[idx]
        valid = finite[idx] & ~m
        lengths += [e - s for s, e in _runs(m)]
        good = vals[valid]
        typical = float(np.median(np.abs(np.diff(good)))) if good.size > 1 else 0.0
        for s, _ in _runs(out_hit[idx]):
            before = np.flatnonzero(valid[:s])
            if typical > 0 and before.size and abs(vals[s] - vals[before[-1]]) <= EXCURSION_STEPS * typical:
                suspected += 1
    hits = {}
    for code in counts['codes']:
        n = int((code_hit & (values == code)).sum())
        if n:
            hits[number_text(code)] = n
    hits.update(counts.get('text_hits') or {})  # 文字型代碼（Q-M3）：該格已是 NaN，命中筆數在讀格子時就數好
    outside = values[out_hit]
    return dict(code=int(code_hit.sum()), codes=hits, out_of_range=int(out_hit.sum()), blank=counts['blank'],
                nonfinite_text=counts['nonfinite_text'], runs=len(lengths), longest_run=max(lengths),
                first_rows=[int(r) for r in source_rows[masked][:5]],
                out_of_range_values=[float(outside.min()), float(outside.max())] if outside.size else None,
                suspected_real_excursion=suspected)


def suspected_columns(summary):
    return [c for c, d in (summary.get('declared_invalid') or {}).items() if d.get('suspected_real_excursion')]


def excursion_warning(summary, mapping):
    """量測極限疑似被填成規格界限時的醒目提醒（白話；保存訊息與擋下保存的訊息共用）。"""
    texts = []
    for col in suspected_columns(summary):
        d = summary['declared_invalid'][col]
        low, high = (mapping.get('valid_ranges') or {}).get(col, [None, None])
        lo, hi = d['out_of_range_values'] or [None, None]
        side, limit = ('上限', high) if high is not None and hi is not None and hi > high else ('下限', low)
        texts.append(f"注意：{col} 有 {d['suspected_real_excursion']} 段數值是從範圍內逐步越過量測{side} "
                     f"{number_text(limit)}（被標為無效的值是 {number_text(lo)}～{number_text(hi)}），看起來像真實的製程偏移，"
                     f"不像儀表故障。量測極限只能填儀表量程或物理極限；如果 {number_text(limit)} 是規格界限或操作範圍，"
                     '請清空後重新保存，否則這段偏移會被當成「無法判讀」而不會告警。')
    return ' '.join(texts)


def invalid_points(block_x, piece_rows, columns, sources):
    """一個時段內各模型參數的無效（NaN）筆數 → {參數: {source, rows, source_rows(≤5), last_row}}；沒有就 {}。
    直接數 NaN（不讀任何旗標）；score_snapshot 與 CandidateWorkspace.prepare 共用，兩邊口徑一致。"""
    bad = ~np.isfinite(np.asarray(block_x, dtype=float))
    piece_rows = np.asarray(piece_rows)
    found = {}
    for j, (column, source) in enumerate(zip(columns, sources)):
        rows = piece_rows[bad[:, j]]
        if rows.size:
            found[column] = dict(source=source, rows=int(rows.size), source_rows=[int(r) for r in rows[:5]],
                                 last_row=int(rows[-1]))
    return found


def rows_text(item):
    """{rows, source_rows, last_row} →「232–236」「30」「10、12」「10–20 之間」（白話的原檔列）。"""
    first, last, n = item['source_rows'][0], item.get('last_row', item['source_rows'][-1]), item['rows']
    if n == 1:
        return str(first)
    if last - first + 1 == n:
        return f'{first}–{last}'
    if n <= len(item['source_rows']):
        return '、'.join(str(r) for r in item['source_rows'])
    return f'{first}–{last} 之間'


def match_rows(column, rows):
    """報告一個時段的原檔列號 ``rows`` → 它在機台資料集裡的 ``(start, end)``（13a UI-G4b §3.4-7）。在 ``source_row`` 欄
    ``column`` 找 ``rows[0]``：**恰好一處**，而且從那裡連續 ``len(rows)`` 列的原檔列號與 ``rows`` 逐筆相同才算對上；否則
    None（不猜）。報告存的 start／end 是生產段內的位置，不能拿來對資料。"""
    col = np.asarray(column)
    want = np.asarray([int(r) for r in rows or []])
    if not want.size:
        return None
    hits = np.flatnonzero(col == want[0])
    if hits.size != 1:
        return None
    start = int(hits[0])
    end = start + int(want.size)
    if end > col.size or not np.array_equal(col[start:end], want):
        return None
    return start, end


def interrupted_alarms(points):
    """超標（raw_alarm）而且同一段號內緊鄰的前一個或後一個時段無法判讀的時段數（第四步 Q3）。算的是「時段數」，
    不是被打斷的次數（已形成持續告警的時段也算）；揭露文字照此寫。無法判讀的時段會把連續計數歸零，這些超標是否其實
    持續存在，系統無法判斷——只計數揭露，不改計數規則。（2026-10 P0-11 從 replay_workspace 移來，資料檢查報告共用。）"""
    n = 0
    for i, p in enumerate(points):
        if not p.get('raw_alarm'):
            continue
        near = [points[j] for j in (i - 1, i + 1) if 0 <= j < len(points)
                and points[j].get('segment', 0) == p.get('segment', 0)]
        n += any(q['raw_alarm'] is None for q in near)
    return n


def normalize_frame(frame, mapping, *, max_rows=MAX_ROWS, undeclared_text='block'):
    """Validate roles without fabricating time, product, quality or a golden baseline.

    2026-10 P1-M5（監控設計 §4.4-9、使用者裁決 Q-M3）：
    - ``max_rows``：列數上限（匯入預設 MAX_ROWS 不變）；自動監控收資料時傳 None——它每輪只正規化新列，上限由
      ``ingest_once(max_rows=…)`` 控制，不能因為檔案越長越大而撞上匯入上限、永久停擺。
    - 宣告過的文字型無效值代碼（例如「Bad Input」）照宣告標成無效（NaN），計入命中筆數。
    - ``undeclared_text``：沒宣告的文字。'block'（手動匯入，預設；第四步 Q4 維持）＝擋下並給原檔列號；'invalid'
      （自動監控、API 抓歷史資料）＝只把那一格當無效值，summary 另記 ``undeclared_text``＝{參數: {cells,
      texts: {文字: 筆數}, first: [{row, time, text}…最多 5 筆]}}（只有發生時才加這個鍵；time＝該列資料時間 UTC，
      給沒有原檔可查列號的 API 用）。'invalid_partial'（API 抓歷史資料；P1-M7 收尾）＝同 'invalid'，但某參數**整欄**
      沒有任何數值、只有沒宣告的文字（例如永遠寫 RUN 的狀態欄）時擋下（``TextOnlyColumns``，點名參數與文字範例）：
      那幾乎一定是欄位對應錯了，照存只會得到 100% 無效的參數。自動監控維持 'invalid'（一輪可能只有幾筆，不能因此停收）。
    """
    if frame.empty or (max_rows is not None and len(frame) > max_rows) or len(frame.columns) > MAX_COLUMNS:
        limit = f'1–{max_rows:,} 列' if max_rows is not None else '至少 1 列'
        raise ValueError(f'資料須有 {limit}、最多 {MAX_COLUMNS} 欄。')
    if undeclared_text not in ('block', 'invalid', 'invalid_partial'):
        raise ValueError(f'未知的文字處理方式：{undeclared_text!r}')
    features = list(mapping.get('features') or [])
    if not features or len(set(features)) != len(features):
        raise ValueError('請選擇不重複的製程參數欄位。')
    roles = {mapping.get(k) for k in ('timestamp', 'machine_column', 'product_column', 'mode_column', 'campaign_column', 'y_column')} - {None, ''}
    roles |= set(mapping.get('lab') or {})  # 2026-10 D1：化驗值欄要存在、不得當 X（數值不在這裡解析，見 normalize_lab）
    if not mapping.get('timestamp') or any(c not in frame for c in set(features) | roles):
        raise ValueError('缺少已指定的時間或資料欄位，請重新核對。')
    if set(features) & (roles | RESERVED):
        raise ValueError('X 欄位不可同時是時間、產品、機台、Y 或其他保留角色。')
    units = mapping.get('units') or {}
    if any(not str(units.get(c) or '').strip() for c in features):
        raise ValueError('每個製程參數都要註明單位；無因次請填 unitless，不可猜測。')
    cadence = _positive(mapping.get('sample_seconds'), '預期取樣間隔')
    codes, ranges = _invalid_rule(mapping)  # 2026-10 P0-11：先驗證宣告（錯誤訊息白話、指名欄位）
    source_rows = frame.attrs.get('source_rows', np.arange(len(frame)) + int(mapping.get('header_row', 1)) + 1)
    clock = _clock(frame[mapping['timestamp']], mapping.get('timezone'), source_rows)
    out = pd.DataFrame({'timestamp': clock, 'source_row': source_rows})
    raw_times = frame[mapping['timestamp']].reset_index(drop=True)
    mode_column = bool(mapping.get('mode_column'))
    for dest, role, fallback in (('machine_id', 'machine_column', 'machine'), ('grade_label', 'product_column', 'product'),
                                  ('mode', 'mode_column', 'mode'), ('campaign_id', 'campaign_column', None)):
        col = mapping.get(role)
        if col:
            vals = frame[col].reset_index(drop=True)
            blank = vals.isna() | vals.astype(str).str.strip().eq('')
            if blank.any():  # A6：事實句寫出列號範圍與原檔時間；行為不變（三種文字處理方式都擋下）
                raise _label_problem(role.removesuffix('_column'), col, 'blank', blank.to_numpy(), source_rows, raw_times,
                                     clock.asi8, mode_column=mode_column)
            out[dest] = vals.astype(str).str.strip()
        else:
            val = str(mapping.get(fallback) or '').strip() if fallback else 'not_provided'
            if not val:
                raise ValueError('請指定機台、產品與操作模式，不能自動假設。')
            out[dest] = val
    bad_mode = ~out['mode'].isin(LABEL_MODES)
    if bad_mode.any():
        if mode_column:  # A6：資料的列寫了看不懂的代碼 → 寫出是哪些字、幾列、在哪裡
            raise _label_problem('mode', mapping['mode_column'], 'mode_value', bad_mode.to_numpy(), source_rows, raw_times,
                                 clock.asi8, mode_column=True, texts=out['mode'])
        # 沒有模式欄時是表單或設定填的固定值錯了，不是資料的列、也沒有欄名可寫（補-2、獨立檢查 F6）：照舊的訊息
        raise ValueError('模式僅接受 steady、transition、maintenance；請先確認原始狀態定義。')
    gaps = 0
    for machine, group in out.groupby('machine_id', sort=False):
        try:  # 規則仍由 time_index 決定（不另立一套）；失敗時才定位列號、組白話訊息
            times = time_index(group['timestamp'], name='timestamp', ordered=True)
        except ValueError as exc:
            raise ValueError(_order_problem(machine, group, raw_times)) from exc
        gaps += int((np.abs(np.diff(times.asi8) / 1e9 - cadence) > 1e-6).sum())
    invalid, declared, undeclared, text_only = {}, {}, {}, []
    groups = [np.flatnonzero(out['machine_id'].to_numpy() == m) for m in out['machine_id'].unique()]
    rows_all = out['source_row'].to_numpy()
    for col in features:
        raw = frame[col].reset_index(drop=True)
        values, bad, text_rows = [], [], []
        number_codes = [c for c in codes.get(col, []) if not isinstance(c, str)]
        text_codes = {c for c in codes.get(col, []) if isinstance(c, str)}
        counts = dict(blank=0, nonfinite_text=0, codes=number_codes, text_hits={})
        numbers = 0
        for index, value in enumerate(raw):
            try:
                if pd.isna(value) or str(value).strip() == '':
                    counts['blank'] += 1
                    values.append(np.nan)
                    continue
                number = float(value)
                # 主代理（收尾驗證 minor）：宣告過的數值型無效值代碼（例如 -9999）不算「有數值」——狀態欄大多是 RUN、
                # 只夾幾格 -9999 時，仍是整欄沒有可用數值，要擋下而不是存成 100% 無效的參數
                numbers += bool(np.isfinite(number) and number not in number_codes)
                counts['nonfinite_text'] += not np.isfinite(number)
                values.append(number)
            except (ValueError, TypeError):
                values.append(np.nan)
                text = ' '.join(str(value).split())
                if text in text_codes:  # 宣告過的文字型無效值代碼（Q-M3）
                    counts['text_hits'][text] = counts['text_hits'].get(text, 0) + 1
                    text_rows.append(index)
                elif undeclared_text != 'block':  # 自動監控、API：只把這一格當無效值，位置記下來醒目指出（Q-M3）
                    item = undeclared.setdefault(col, dict(cells=0, texts={}, first=[]))
                    item['cells'] += 1
                    item['texts'][text] = item['texts'].get(text, 0) + 1
                    if len(item['first']) < 5:
                        item['first'].append(dict(row=int(rows_all[index]), time=pd.Timestamp(clock[index]).isoformat(), text=text))
                else:
                    bad.append(index)
        if bad:
            rows = out.iloc[bad[:5]]['source_row'].tolist()
            first = ' '.join(str(raw.iloc[bad[0]]).split())
            raise ValueError(f'{col} 含非數值，請修正原檔列 {rows}。（第一個是「{first}」；如果這是儀表的狀態文字，'
                             f'例如 Bad Input、I/O Timeout，可以把它加進 {col} 的無效值代碼，系統就會把它當成無效值。）')
        if undeclared_text == 'invalid_partial' and col in undeclared and not numbers:
            text_only.append(f"{col}（例如{'、'.join(f'「{t}」' for t in list(undeclared[col]['texts'])[:3])}）")
        values = np.asarray(values, dtype=float)
        if codes or ranges:  # 2026-10 P0-11：依宣告標為無效（NaN；不補值、不刪列）。只套用在 X。
            finite = np.isfinite(values)
            code_hit = np.isin(values, number_codes) if number_codes else np.zeros(len(values), bool)
            code_hit[text_rows] = True
            low, high = ranges.get(col, [None, None])
            outside = np.zeros(len(values), bool)
            if low is not None:
                outside |= values < low
            if high is not None:
                outside |= values > high  # 等於界線仍有效（與 dqi_x 物理界限同語意）
            out_hit = finite & ~code_hit & outside
            if code_hit.any() or out_hit.any():
                declared[col] = _declared_detail(values, code_hit, out_hit, finite, groups, rows_all, counts)
            values[code_hit | out_hit] = np.nan
        invalid[col] = int((~np.isfinite(values)).sum())
        values[~np.isfinite(values)] = np.nan
        out[col] = values
    if text_only:
        raise TextOnlyColumns(f"{'、'.join(text_only)} 整欄沒有任何可用的數值，只有文字（或無效值代碼）：多半是欄位對應錯了"
                              '（例如選到狀態或代號欄），請重新核對欄位對應；如果這段文字確實是儀表的無效值，請把它宣告成'
                              '該參數的無效值代碼後再抓。欄位對應與無效值代碼要到「資料管理 → 從 API 取得」修改這份設定'
                              '（沿用已存的設定時，欄位對應與無效值代碼要在試抓後重新填）；建模精靈裡改不了。')
    summary = dict(rows=len(out), start=clock.min().isoformat(), end=clock.max().isoformat(),
                   machines=sorted(out.machine_id.unique().tolist()), products=sorted(out.grade_label.unique().tolist()),
                   invalid_x=invalid, cadence_breaks=gaps, sample_seconds=cadence,
                   y_status='not_evaluated', event_context='provided' if mapping.get('campaign_column') else 'campaign_not_provided')
    if codes or ranges:  # 只有宣告時才加（沒宣告的 summary 與改動前相同）；{} 代表「宣告過、沒找到」
        summary['declared_invalid'] = declared
    if undeclared:  # 自動監控路徑才可能有（Q-M3）
        summary['undeclared_text'] = undeclared
    return out, summary


_LAB_TABLE = ('item', 'machine_id', 'sample_time', 'value', 'status', 'source_file', 'source_row')


def _lab_table(item, machine, sample_time, value, status, source_row):
    return pd.DataFrame({'item': np.asarray(item, dtype=object), 'machine_id': np.asarray(machine, dtype=object),
                         'sample_time': sample_time, 'value': np.asarray(value, dtype=np.float64),
                         'status': np.asarray(status, dtype=np.int8), 'source_file': np.zeros(len(status), dtype=np.int32),
                         'source_row': np.asarray(source_row, dtype=np.int64)})


def _same_run(valid, values):
    """依時間相鄰的列裡，連續都有 valid 而且數值完全相同的最長列數（沒有 valid 時 0）。"""
    if not valid.any():
        return 0
    same = valid[1:] & valid[:-1] & (values[1:] == values[:-1])
    return 1 + max((e - s for s, e in _runs(same)), default=0)


def _lab_triggers(m):
    """一個機台的化驗值欄觸發了哪幾條偵測（暫定門檻；m＝summary.lab.<項目>.by_machine.<機台>，用列數算、不用四捨五入過的
    比例）。偵測（normalize_lab）與警示（lab_warning）共用這一份規則：dense＝valid 超過一半的列（無效值代碼不算）；
    same_run＝連續 6 列以上 valid 而且同值；placeholder＝超過一半的列是無效值代碼。"""
    rows, found = max(1, int(m['rows'])), set()
    if m['valid'] / rows > LAB_DENSE_SHARE:
        found.add('dense')
    if m['longest_same_run'] >= LAB_SAME_RUN:
        found.add('same_run')
    if m['invalid'] / rows > LAB_PLACEHOLDER_SHARE:
        found.add('placeholder')
    return found


def normalize_lab(frame, spec, out):
    """寬表的化驗值欄 → (化驗表, {化驗項目: 摘要})（D1，W1 §4.3、§5.1 (e)）。frame＝read_table 的原始表；spec＝
    canonical_mapping 後的 mapping；out＝normalize_frame 的輸出（與 frame 逐列對齊：時間、原檔列號、機台都已驗證，機台已去
    空白；同機台時間嚴格遞增）。

    每一格：空白（None、NaN、空字串、只有空白）不是一筆；有限數字是一筆 valid（超出規格上下限照樣是 valid：規格是品質規格，
    不是儀表量程）；等於宣告的數字代碼或文字代碼（空白正規化後比對，規則同製程參數）是一筆 invalid_code（數值 NaN、時間
    保留）；nan、inf、1e400 這類文字不是一筆（計 nonfinite_text）；其他文字擋下並給原檔列號。不內插、不補值、不刪列；取樣
    時間＝那一列的時間（UTC），機台＝那一列去過空白的機台，項目＝宣告的化驗項目名稱。

    偵測（暫定門檻）每個化驗值欄、每個機台分開算：有 valid 的列超過一半＝dense；連續 6 列以上 valid 而且同值＝same_run；
    超過一半的列是無效值代碼＝placeholder（多半是匯出時把沒化驗的列填成 -9999 之類的代碼）。摘要的 first／last＝最早／
    最晚一筆 valid 的取樣時間（沒有 valid 時 None）。

    化驗表的欄：item、machine_id、sample_time（datetime64[ns, UTC]）、value、status（int8：0 valid、1 invalid_code）、
    source_file（int32，D1 全是 0）、source_row，依 item、machine_id、sample_time、source_file、source_row 排序；沒有宣告 →
    (空表, {})。成本：每格一次 Python 判斷，與製程參數同一種寫法。"""
    lab_spec = spec.get('lab') or {}
    if not lab_spec:
        return _lab_table([], [], pd.DatetimeIndex([], dtype='datetime64[ns, UTC]'), [], [], []), {}
    machines = out['machine_id'].to_numpy(dtype=object)
    times = pd.DatetimeIndex(out['timestamp'])
    rows = out['source_row'].to_numpy(dtype=np.int64)
    groups = [np.flatnonzero(machines == m) for m in out['machine_id'].unique()]
    parts, summary = [], {}
    for col in sorted(lab_spec):
        decl = lab_spec[col]
        number_codes = [c for c in decl['invalid_codes'] if not isinstance(c, str)]
        text_codes = {c for c in decl['invalid_codes'] if isinstance(c, str)}
        raw = frame[col].reset_index(drop=True)
        values = np.full(len(raw), np.nan)
        status = np.full(len(raw), -1, dtype=np.int8)  # -1＝不是一筆
        hits, bad, blank, nonfinite = {}, [], 0, 0
        for i, cell in enumerate(raw):
            if _blank(cell):
                blank += 1
                continue
            try:
                number = float(cell)
            except (TypeError, ValueError):
                text = ' '.join(str(cell).split())
                if text in text_codes:
                    status[i] = 1
                    hits[text] = hits.get(text, 0) + 1
                else:
                    bad.append(i)
                continue
            if not np.isfinite(number):
                nonfinite += 1
            elif number in number_codes:
                status[i] = 1
                hits[number_text(number)] = hits.get(number_text(number), 0) + 1
            else:
                status[i], values[i] = 0, number
        if bad:
            first = ' '.join(str(raw.iloc[bad[0]]).split())
            try:  # 代碼規則（_text_code）收得下的文字才叫人宣告成代碼；<0.01、-、* 這類符號宣告不了，改叫人在原檔改
                codable = _text_code(first, col) is not None
            except ValueError:
                codable = False
            hint = ('如果這是化驗系統或 PI 寫的狀態文字，可以把它加進這一欄的無效值代碼，系統就會把它當成無效的化驗。' if codable
                    else '請在原檔把這類符號改成空白（沒有化驗）或數字；「<0.01」這類低於偵測極限的值也改成空白，'
                         '那一筆就當成沒有化驗：那天如果沒有別筆化驗可以當例行，那一批就不用。')  # 使用者 2026-11-01 定案（很少出現，照建議）
            raise ValueError(f'{col}（化驗值欄）含非數值，請修正原檔列 {rows[bad[:5]].tolist()}。（第一個是「{first}」；{hint}）')
        by_machine, suspect = {}, set()
        for g in groups:
            valid, n_rows = status[g] == 0, int(g.size)
            n_valid, n_invalid = int(valid.sum()), int((status[g] == 1).sum())
            m = dict(rows=n_rows, valid=n_valid, invalid=n_invalid, fill_share=round(n_valid / n_rows, 4),
                     invalid_share=round(n_invalid / n_rows, 4), longest_same_run=_same_run(valid, values[g]))
            by_machine[str(machines[g[0]])] = m
            suspect |= _lab_triggers(m)
        ok = np.flatnonzero(status == 0)
        summary[decl['item']] = dict(
            column=col, unit=decl['unit'], samples=int(ok.size), invalid=int((status == 1).sum()), codes=hits, blank=blank,
            nonfinite_text=nonfinite, first=times[ok].min().isoformat() if ok.size else None,
            last=times[ok].max().isoformat() if ok.size else None, time_source='row', by_machine=by_machine,
            suspect=sorted(suspect))
        keep = np.flatnonzero(status >= 0)
        if keep.size:
            parts.append(_lab_table([decl['item']] * keep.size, machines[keep], times[keep], values[keep], status[keep],
                                    rows[keep]))
    if not parts:
        return _lab_table([], [], pd.DatetimeIndex([], dtype='datetime64[ns, UTC]'), [], [], []), summary
    lab = pd.concat(parts, ignore_index=True)
    return lab.sort_values(['item', 'machine_id', 'sample_time', 'source_file', 'source_row'], kind='mergesort',
                           ignore_index=True), summary


def lab_suspects(lab_summary):
    """被偵測點名（dense、same_run、placeholder 任一）的化驗值欄：原檔欄名，排序。"""
    return sorted({d['column'] for d in (lab_summary or {}).values() if d.get('suspect')})


def lab_warning(lab_summary):
    """化驗值欄看起來不是一筆一筆的化驗時的白話警示（W1 §5.1 (f)；暫定門檻）。觸發的每個（欄、機台）寫一句事實：PI 平均或
    保持值那一類共用一段建議，填代碼那一類各自一段；最後一句叫人勾保存按鈕上方的確認框。"""
    held, coded = [], []
    for item, d in (lab_summary or {}).items():
        codes = '、'.join(d.get('codes') or {})  # 只列代碼：摘要的筆數是整欄合計，放在逐機台的句子裡會對不上（D1 修正回合）
        for machine, m in (d.get('by_machine') or {}).items():
            found, rows = _lab_triggers(m), max(1, int(m['rows']))
            head = f"{d['column']}（化驗項目 {item}）在機台 {machine}："
            if found & {'dense', 'same_run'}:
                run = f"，最長連續 {m['longest_same_run']} 列是同一個值" if 'same_run' in found else ''
                held.append(f"{head}{m['valid']}／{m['rows']} 列有化驗值（{m['valid'] / rows:.0%}）{run}。")
            if 'placeholder' in found:
                coded.append(f"{head}{m['invalid']}／{m['rows']} 列是無效值代碼（代碼 {codes}）。沒有化驗的列請留空白，不要填成代碼："
                             '照這樣存，總覽圖會畫出一大片「無效值」，也分不出哪幾筆是真的化驗失敗。請把沒化驗的列清空後重新匯出。'
                             '（暫定門檻：超過一半的列是無效值代碼。）')
    parts = []
    if held:
        parts.append(''.join(held) + '一般化驗一天只有幾筆。這通常表示 PI 對化驗點位做了平均或保持上一筆的值，不是一筆一筆的'
                     '化驗；照這樣存，之後會把同一筆化驗算成很多筆。請先確認匯出方式（化驗點位要用原始值，只在有化驗的那一列'
                     '放值）。如果這一欄是線上分析儀、本來每一列都有值，它比較像製程參數，建議改選成製程參數 X。（暫定門檻：'
                     f'超過一半的列有化驗值，或連續 {LAB_SAME_RUN} 列以上同值。）')
    return ''.join(parts + coded) + f'確定照這樣存，請勾選保存按鈕上方的「{LAB_CONFIRM_LABEL}」後再保存。本次未保存。'


# 出路句引用的畫面字面（frontend/data_workspace.py、data_sources._rebase_box）；G5a／G5b 改這些字時要一起改（補-9）
_STOPPED = '這批不收，這條線先停住（其他產線不受影響）。'  # 沿用 ingest 既有兩句（時間倒退、像換了一份資料）的寫法
_NOTIFY = '請通知負責這條線資料來源的工程師'
_NO_FILE = 'API 沒有原檔可以補'
_CAMPAIGN_OPTIONAL = ('生產段欄是選填；這一欄常有空白時，可以不選它（在「生產段與檢驗欄位（選填）」裡；不選時仍依產品與缺口'
                      '切段）')


def _restart_clause(last_time):
    return (f'到產線頁「資料來源」按「從某個時間之後重新開始收」，時間填 {last_time} 或更晚（需填姓名與理由，會留紀錄；'
            '那個時間以前還沒收的資料都不會收）。')


def label_problem_advice(exc, where, *, last_time=None):
    """``LabelProblem`` 的出路句（唯一來源；接在事實句後面，不加空白）。``where``＝upload（手動匯入）｜api_pull（API 抓
    歷史資料）｜file_stream｜api_stream（自動監控）。``last_time``＝「重新開始收」要填的時間（含時差的完整寫法，可直接
    貼進那一格；由 ``ingest._FileRound._restart_at`` 算）。``where`` 不認得、或那一句要寫時間卻沒給 → ValueError（程式
    錯誤，大聲失敗；Rule 12）。只處理「空白」與「模式欄不是三個值」；產品欄寫 RUN／STOP（H8）不在這裡。"""
    if where not in ('upload', 'api_pull', 'file_stream', 'api_stream'):
        raise ValueError(f'未知的出路種類：{where!r}')
    role, mode = exc.role, exc.kind == 'mode_value'
    if where == 'upload':
        if mode:
            # A9 M1：不教「用取代把 RUN 整欄換成 steady」——開機後還沒穩定的那幾小時會被當成穩態評分而誤報（指南 4.1 第 5 條）。
            # 只是大小寫錯（Steady、STEADY）就照實說改全小寫；運轉狀態的例子只舉不是大小寫問題的值（A9 驗證者）
            case = [v for v in exc.values if str(v).lower() in LABEL_MODES]
            status = [v for v in exc.values if str(v).lower() not in LABEL_MODES]
            fix_case = ('只是大小寫不同的，改成全小寫即可：' + '、'.join(f'「{v}」改成 {str(v).lower()}' for v in case) + '。'
                        if case else '')
            fix_status = (f'模式欄寫的若是運轉狀態（例如「{status[0]}」），不要整欄一律換成 steady：停機的列寫 maintenance；'
                          '開機後還沒穩定的那幾小時（升溫、升壓）寫 transition，要標幾小時請問現場；其餘才寫 steady。開機那段寫成 '
                          'steady 會被當成穩定生產評分而誤報。逐列標的 Excel 做法見指南 4.1「從 PI／DCS 匯出：建議格式」第 5 條'
                          '（模式欄）。' if status else '')
            return ('請在原檔把它改成三個值之一：steady（穩定生產）、transition（轉換期間）、maintenance（停機／維修）。'
                    f'{fix_case}{fix_status}之後若要讓自動監控收這條線的匯出檔，匯出檔也要寫這三個值'
                    '（或放進資料夾前先同樣換過），否則每一輪都會被擋下。只有確定整份都是穩定生產時，才可以不選「操作模式欄位」、'
                    '改在「無模式欄位時，這份資料的模式」選「已確認是穩定生產」；有換線或維修時不要這樣選，那些時段會被當成正常'
                    '生產評分，可能誤報。')
        if role == 'product':
            also = '、模式填 maintenance' if exc.mode_column else ''
            return (f'請在原檔補上這幾列再重新匯入：停機或維修期間，產品填停機前在做的產品{also}；也可以直接刪掉停機那幾列'
                    '（停機超過這條線的停機門檻時，系統會自動當成停機、分段）。不要把「停機」「N/A」「---」這類字填進產品欄，'
                    '系統會把它當成另一種產品。')
        if role == 'mode':
            return ('請在原檔補上這幾列再重新匯入：停機或維修期間填 maintenance，換線或開停車過渡填 transition，穩定生產填 '
                    'steady；也可以直接刪掉停機那幾列。')
        if role == 'machine':
            return '請在原檔補上這幾列是哪一台機台，再重新匯入。'
        return f'{_CAMPAIGN_OPTIONAL}。要選它的話，請在原檔補上這幾列再重新匯入。'
    if where == 'api_pull':
        if mode:
            return ('請 API 的負責人把模式寫成 steady、transition、maintenance（系統目前沒有工廠代碼對照）；或縮短抓取時段'
                    '避開這段。只有確定這段時間都是穩定生產時，才可以在「從 API 取得」不選「操作模式欄位」、改選「已確認是'
                    '穩定生產」；之後若用這份設定接自動監控，收進來的每一筆都會當成穩定生產，換線或維修時段會被評分。')
        ask = f'{_NO_FILE}：請向 API 的負責人確認這段時間為什麼是空白；也可以縮短抓取時段避開這段（那段不會存進系統）。'
        return f'{_CAMPAIGN_OPTIONAL}，再重新抓。要選它的話，{ask}' if role == 'campaign' else ask
    if where == 'file_stream' and role == 'machine':  # 只會從讀檔時的機台欄檢查來：整個檔都檢查，重新開始收救不了
        return (f'{_STOPPED}{_NOTIFY}：修正這個檔，或把它移出資料夾。「從某個時間之後重新開始收」救不了這種情況'
                '（讀檔時會檢查整個檔的機台欄）。')
    if not last_time:
        raise ValueError('自動監控的出路句要寫「重新開始收」的時間，呼叫端沒有給。')
    restart = _restart_clause(last_time)
    if where == 'file_stream':
        if mode:
            return (f'{_STOPPED}這條線的欄位對應沿用建模用的資料版本，在產線頁不能改；建模那份資料的模式欄就是 steady、'
                    f'transition、maintenance 這三個值。{_NOTIFY}：請匯出端改寫成這三個值（建模前若是在 Excel 把代碼換掉的，'
                    f'放進資料夾的檔也要先同樣換過）。只是偶爾一兩筆時，也可以{restart}')
        if role == 'campaign':
            return f'{_STOPPED}{_NOTIFY}：請匯出端補上這幾列的生產段，再重新寫出這個檔；或{restart}'
        also = '、模式填 maintenance' if exc.mode_column else ''
        return (f'{_STOPPED}{_NOTIFY}：請匯出端補上這幾列（停機時產品照填停機前的產品{also}，或匯出時不要輸出停機那幾列），'
                f'再重新寫出這個檔；或{restart}')
    if mode:
        return (f'{_STOPPED}{_NOTIFY}：請 API 的負責人把模式寫成 steady、transition、maintenance（系統目前沒有工廠代碼對照）。'
                f'只是偶爾一兩筆時，也可以{restart}')
    if role == 'machine':
        return f'{_STOPPED}{_NOTIFY}，向 API 的負責人確認；或{restart}'
    return f'{_STOPPED}{_NO_FILE}：{_NOTIFY}，向 API 的負責人確認這段時間為什麼是空白；或{restart}'


def _order_problem(machine, group, raw_times):
    """同機台時間重複或倒序時，指出第一個違規的兩列（原檔列號與原始文字）。"""
    stamps = group['timestamp'].astype('int64').to_numpy()
    bad = np.flatnonzero(np.diff(stamps) <= 0)
    if not bad.size:
        return f'機台 {machine} 的時間要由早到晚、不能重複；系統不會自動排序或刪除。'
    k = int(bad[0]) + 1
    r1, r2 = int(group['source_row'].iloc[k - 1]), int(group['source_row'].iloc[k])
    t1, t2 = _raw_text(raw_times.iloc[group.index[k - 1]]), _raw_text(raw_times.iloc[group.index[k]])
    how = f'和上一筆（第 {r1} 列）重複' if stamps[k] == stamps[k - 1] else f'比上一筆（第 {r1} 列「{t1}」）早'
    return f'機台 {machine} 第 {r2} 列的時間「{t2}」{how}。同一機台的時間要由早到晚、不能重複；系統不會自動排序或刪除。'


def _superseded_by(model, current_version):
    """待啟用版本若已有較新的現役版本，回傳現役版本號；其餘 None（2026-10 第三步 3c）。"""
    if model.get('pending_activation') and current_version is not None and int(current_version) > int(model['version']):
        return int(current_version)
    return None


def read_model_catalog(registry_path, models_dir):
    """Do not inherit AssetStore's legacy corrupt-JSON-as-empty fallback."""
    path, root = Path(registry_path), Path(models_dir).resolve()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        processes = {p['id']: p for p in data['processes'] if not p.get('deleted')}
        versions = {m['id']: m['version'] for m in data['models']}
        result = []
        for model in data['models']:
            if model.get('deleted') or model['process_id'] not in processes:
                continue
            artifact = (root / model['path']).resolve()
            if not artifact.is_relative_to(root) or artifact.suffix != '.joblib':
                raise ValueError('模型路徑不在指定模型目錄。')
            process = processes[model['process_id']]
            result.append({**model, 'display_name': process['display_name'], 'artifact_path': str(artifact),
                           'process_identity': dict(namespace=str(path.resolve()).casefold(), id=process['id'],
                                                    created_at=process.get('created_at')),
                           'is_current': process.get('current_model_id') == model['id'],
                           # 2026-10 第三步 3c：待啟用版本（還沒通過啟用關卡）不能當原模型（D2）
                           'is_pending': bool(model.get('pending_activation')),
                           # 較新的版本已是現役：這個待啟用版本永遠不能啟用（registry 拒絕），提示不得寫「請先啟用」
                           'superseded_by': _superseded_by(model, versions.get(process.get('current_model_id')))})
        if len({m['id'] for m in result}) != len(result):
            raise ValueError('模型編號重複。')
        return result
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f'模型名冊 registry 無法讀取：{exc}；原檔未更動。') from exc


def _line_of(entry):
    """模型名冊／報告的 model 項目 → 所屬線的 line_ref（id＋建立時間＋名稱；P1-0）。"""
    identity = entry.get('process_identity') or {}
    return _policy.line_ref(dict(id=identity.get('id', entry.get('process_id')), created_at=identity.get('created_at'),
                                 display_name=entry.get('display_name')))


def score_snapshot(bundle, frame, mapping, declaration, *, stop_gap_minutes, stop_gap_source=None, line_name=None,
                   pid=None, validity=None, history=None):
    """Keep production boundaries before selecting a product; no fit and no Y inference.

    分段規則（2026-10 使用者裁決 3：與時間線、排程同一套，``sources.segment_starts``）：產品／模式／campaign 改變，
    或資料時間缺口 ≥ 停機門檻（``stop_gap_minutes``，**必填**＝所選模型所屬那條線的值，``DataWorkspace.stop_gap_for``；
    P1-0 起不接受 None）才分段、連續計數歸零；短於門檻的掉筆不切段，只計數（``short_gaps``）。評分當下的門檻與來源
    （``stop_gap_source``：line／global）記在 ``settings`` 裡供追溯。
    門檻不大於宣告的取樣間隔時（例如每小時一筆、門檻 30 分鐘），每一筆都會被當成停機：直接拋 ``StopGapConflict``
    （ValueError 的子類；帶 pid、線名、建議值）講明原因。已封存的舊報告不變（當時是「差一筆就切段」），重新檢查才用新規則。

    GAP-R1.1.1.2-a（A7）：``validity``＝卡值檢查的評分設定（``validity_context.context`` 由呼叫端算好；None＝預設）。
    評分前把卡值、資料來源凍結的格子換成 NaN（只改送去評分的複本，原始資料不改），含它們的時段無法判讀；明細另加種類與
    起點、報告記 ``settings.validity``、有卡值時段時加 ``validity_ratio``。連續筆數從 ``history``（同一機台、時間順序的
    整份資料，含 ``frame`` 的列、index 相同；None＝``frame`` 本身）算起：只評一段範圍時，範圍開頭不從 0 重算（與自動監控、
    時間線同一列判得一樣，P1-M6）。
    """
    if stop_gap_minutes is None:
        raise TypeError('stop_gap_minutes 必須明確給這條線的停機門檻（DataWorkspace.stop_gap_for），不接受 None')
    if declaration.get('confirmed') is not True or not str(declaration.get('actor') or '').strip() or not str(declaration.get('note') or '').strip():
        raise ValueError('請填姓名與依據，明確核對舊模型的對象、參數、單位及取樣設定。')
    cadence = _positive(declaration.get('sample_seconds'), '模型取樣間隔')
    if cadence != _positive(mapping.get('sample_seconds'), '資料取樣間隔'):
        raise ValueError('資料與模型取樣間隔不一致；本版不自動重取樣。')
    feature_map = declaration.get('feature_map') or {}
    if set(feature_map) != set(bundle.x_columns):
        raise ValueError('每個模型參數都必須指定一個來源欄位。')
    source_cols = [feature_map[c] for c in bundle.x_columns]
    if len(set(source_cols)) != len(source_cols) or any(c not in mapping['features'] for c in source_cols):
        raise ValueError('模型欄位必須對應不重複且已核對的 X 欄位。')
    expected_units = declaration.get('model_units') or {}
    if any(not str(expected_units.get(c) or '').strip() or str(expected_units[c]).strip() != str(mapping['units'][feature_map[c]]).strip()
           for c in bundle.x_columns):
        raise ValueError('請填寫模型訓練時的單位，且須與對應資料單位一致；本版不自動換算。')
    machine, product = str(declaration.get('machine') or ''), str(declaration.get('product') or '')
    if not machine or not product:
        raise ValueError('請選擇本次檢查的機台與產品。')
    try:
        anchor_text = str(declaration.get('anchor') or '')
        if not ISO_CLOCK.fullmatch(anchor_text):
            raise ValueError('需完整 ISO 日期與時間')
        anchor = pd.Timestamp(anchor_text)
        if pd.isna(anchor) or anchor.tzinfo is None:
            raise ValueError('需含時區')
        anchor = anchor.tz_convert('UTC')
    except Exception as exc:
        raise ValueError(f'視窗起算時間無效，請填含時區的日期時間：{exc}') from exc
    w = getattr(bundle, 'window', None) or bundle.config.drift_window
    if isinstance(w, bool) or not isinstance(w, (int, np.integer)) or w < 1:
        raise ValueError('模型視窗長度無效。')
    selected = frame[frame.machine_id == machine].copy()
    if selected.empty or product not in selected.grade_label.values:
        raise ValueError('資料沒有指定的機台／產品。')
    ctx = validity or validity_mod.default_context()
    hist = history[history.machine_id == machine] if history is not None else selected
    th = validity_mod.thresholds(bundle, ctx['multiplier'], columns=source_cols)
    vf = validity_mod.flags(hist[source_cols].to_numpy(dtype=float), columns=source_cols, thresholds=th, ctx=ctx,
                            timestamps=[t.isoformat() for t in hist.timestamp])
    flagged = vf.bad(0, len(hist))  # 每一格是否被標成卡值／資料來源凍結（hist 的位置）
    pos = pd.Series(np.arange(len(hist)), index=hist.index)
    stop_gap = stop_gap_minutes
    if stop_gap_conflict(selected, stop_gap_minutes=stop_gap, sample_seconds=cadence) is not None:
        # 每一筆都會被判成停機、一窗都評不了；原因是門檻設定，不是停機——直接講明，不產生「停機 N 處」的空報告
        raise StopGapConflict(stop_gap_conflict_message(cadence, stop_gap, source=stop_gap_source, line_name=line_name),
                              sample_seconds=cadence, stop_gap_minutes=stop_gap, source=stop_gap_source,
                              line_name=line_name, pid=pid)
    settings = dict(window=int(w), step=int(w), persistence_k=int(bundle.config.drift_persistence_k),
                    compute_fwer=bool(getattr(bundle, 'compute_fwer', True)), sample_seconds=cadence,
                    anchor=anchor.isoformat(), window_source='bundle' if getattr(bundle, 'window', None) else 'legacy_config',
                    stop_gap_minutes=stop_gap, segment_rule='stop_gap_v1',
                    validity=dict(rule=ctx['rule'], multiplier=float(ctx['multiplier']),
                                  exempt=sorted(ctx.get('exempt') or [])))
    if stop_gap_source is not None:  # P1-0：本線設定／全系統預設（舊報告沒有此鍵＝當時只有全系統值）
        settings['stop_gap_source'] = stop_gap_source
    codes = pd.Series(segment_starts(selected, stop_gap_minutes=stop_gap, sample_seconds=cadence), index=selected.index)
    breaks = codes.gt(0)
    points, segments = [], []
    excluded = len(frame) - len(selected)
    for segment_id, group in selected.groupby(breaks.cumsum(), sort=False):
        reason = 'different_product' if group.grade_label.iloc[0] != product else 'nonsteady' if group['mode'].iloc[0] != 'steady' else None
        descriptor = dict(start=group.timestamp.iloc[0].isoformat(), end=group.timestamp.iloc[-1].isoformat(),
                          rows=len(group), product=group.grade_label.iloc[0], mode=group['mode'].iloc[0],
                          campaign=group.campaign_id.iloc[0], source_rows=group.source_row.astype(int).tolist(),
                          short_gaps=int(codes.loc[group.index].eq(SEG_SHORT_GAP).sum()))
        if reason:
            excluded += len(group)
            segments.append({**descriptor, 'reason': reason, 'evaluated_rows': 0})
            continue
        offsets = (group.timestamp.astype('int64').to_numpy() - anchor.value) / (cadence * 1e9)
        if not np.allclose(offsets, np.rint(offsets), rtol=0, atol=1e-6):
            excluded += len(group)
            segments.append({**descriptor, 'reason': 'off_sampling_grid', 'evaluated_rows': 0})
            continue
        leading = int((-int(round(offsets[0]))) % w)
        count = max(0, (len(group) - leading) // w) * w
        excluded += len(group) - count
        segments.append({**descriptor, 'reason': 'complete_windows' if count else 'no_complete_window',
                         'evaluated_rows': count, 'partial_rows': len(group) - count})
        if not count:
            continue
        block = group.iloc[leading:leading + count]
        rows = pos.loc[block.index].to_numpy()
        xv = np.array(block[source_cols].to_numpy(dtype=float), copy=True)
        xv[flagged[rows]] = np.nan  # A7：被標的格子不評分（原始資料不改，只改送去評分的複本）
        x = pd.DataFrame(xv, columns=bundle.x_columns)
        scores, _ = poll_once(bundle, FrameSource(x, bundle.x_columns), RunnerState(), window=int(w), step=int(w))
        for score in scores:
            piece = block.iloc[score.start:score.end]
            point = {**asdict(score), 'segment': int(segment_id), 'timestamp': piece.timestamp.iloc[0].isoformat(),
                     'end_timestamp': piece.timestamp.iloc[-1].isoformat(),
                     'source_rows': piece.source_row.astype(int).tolist()}
            if score.status == 'unavailable' and 'nonfinite_input' in score.reasons:  # 2026-10 P0-11：指名儀表
                found = invalid_points(xv[score.start:score.end], point['source_rows'], bundle.x_columns, source_cols)
                wrows = rows[score.start:score.end]
                if found and len(wrows) and int(wrows[-1]) - int(wrows[0]) + 1 == len(wrows):
                    det = vf.detail(int(wrows[0]), int(wrows[-1]) + 1)
                    for model_col, source in zip(bundle.x_columns, source_cols):  # A7：卡值等種類與起點併進明細
                        item = det.get(source)
                        if item and item.get('kind') in validity_mod.QUALITY_KINDS and model_col in found:
                            found[model_col].update({k: item[k] for k in ('kind', 'kinds', 'since_ts', 'since_exact',
                                                                          'since_row', 'value')})
                if found:
                    point['invalid_inputs'] = found
            wrows = rows[score.start:score.end]  # S1：一格一格的階梯（不算卡值）；與明細同條件（列連續），兩種時段都寫
            if len(wrows) and int(wrows[-1]) - int(wrows[0]) + 1 == len(wrows):
                st = vf.stair_detail(int(wrows[0]), int(wrows[-1]) + 1)
                if st:
                    point['stair_inputs'] = st
            points.append(point)
    valid = [p for p in points if p['raw_alarm'] is not None]
    raw = sum(bool(p['raw_alarm']) for p in valid)
    status = 'unavailable' if not valid else 'attention' if raw else 'partial' if excluded or len(valid) != len(points) else 'not_triggered'
    result = dict(points=points, segments=segments, excluded_rows=excluded, unavailable_windows=len(points) - len(valid),
                  short_gaps=int(codes.eq(SEG_SHORT_GAP).sum()), stop_gaps=int(codes.eq(SEG_STOP).sum()),
                  valid_windows=len(valid), raw_alarm_windows=raw, persisted_alarm_windows=sum(p['persisted_alarm'] for p in points),
                  status=status, settings=settings, mode='historical_x_only', ground_truth='unknown',
                  capabilities=dict(process_x='evaluated' if valid else 'unavailable', quality_y='not_evaluated',
                                    prediction_yhat='not_evaluated', g1='not_evaluated', g2='not_evaluated', g3='not_evaluated'))
    # 2026-10 P0-11：依參數彙總無法判讀的時段；超標被無法判讀時段打斷的時段數（第四步 Q3，只揭露、不改計數）。
    # 兩個鍵都只在有內容時才加（舊報告、乾淨資料不變）。
    invalid = {}
    for p in points:
        for column, item in (p.get('invalid_inputs') or {}).items():
            agg = invalid.setdefault(column, dict(source=item['source'], windows=0, rows=0))
            agg['windows'] += 1
            agg['rows'] += item['rows']
            for kind, n in (item.get('kinds') or {}).items():  # A7：只有卡值等種類的明細才有 kinds（純無效值與 HEAD 相同）
                agg.setdefault('kinds', {})
                agg['kinds'][kind] = agg['kinds'].get(kind, 0) + int(n)
    if invalid:
        result['invalid_inputs'] = invalid
    stair = {}  # S1：依參數彙總一格一格的階梯（只在有內容時加；舊報告、乾淨資料不變）
    for p in points:
        for column, item in (p.get('stair_inputs') or {}).items():
            agg = stair.setdefault(column, dict(windows=0, rows=0, first_ts=p['timestamp'], last_ts=p['end_timestamp']))
            agg['windows'] += 1
            agg['rows'] += item['rows']
            agg['last_ts'] = p['end_timestamp']
    if stair:
        result['stair_inputs'] = stair
    n_quality = sum(1 for p in points if any((item or {}).get('kind') in validity_mod.QUALITY_KINDS
                                             for item in (p.get('invalid_inputs') or {}).values()))
    if n_quality:  # A7：卡值而無法判讀的時段比例（只在有時加；舊報告與乾淨資料的結果不變）
        result['validity_ratio'] = round(n_quality / max(1, len(points)), 4)
    interrupted = interrupted_alarms(points)
    if interrupted:
        result['interrupted_by_unavailable'] = interrupted
    return result


# ---------- 2026-10 D1（W1 §4.1）：schema 2 資料檔（npz）的寫法與讀法 ----------
_TEXT_ZH = {'machine_id': '機台', 'grade_label': '產品', 'mode': '模式', 'campaign_id': '生產段', 'item': '化驗項目'}
_MISMATCH = '資料版本紀錄與資料檔的格式版本不一致，完整性檢查未通過；請從備份還原，或用原檔重新保存。'
_V2_ERRORS = (zipfile.BadZipFile, zipfile.LargeZipFile, KeyError, EOFError, struct.error, IndexError, ValueError, TypeError,
              OverflowError, RecursionError)  # RecursionError：manifest 的 JSON 極深巢狀（D1 修正回合）


def _v2_names(p):
    """schema 2 資料檔的成員清單（含順序；W1 §4.1）；p＝製程參數個數。寫檔與讀檔共用。"""
    names = ['manifest.npy', 'process__timestamp.npy', 'process__source_file.npy', 'process__source_row.npy']
    names += [f'process__{c}__{k}.npy' for c in _V2_TEXT for k in ('values', 'codes')]
    names += [f'process__x__{j:04d}.npy' for j in range(p)]
    return names + ['lab__item__values.npy', 'lab__item__codes.npy', 'lab__machine_id__values.npy',
                    'lab__machine_id__codes.npy', 'lab__sample_time.npy', 'lab__value.npy', 'lab__status.npy',
                    'lab__source_file.npy', 'lab__source_row.npy']


def _npy(array):
    buf = io.BytesIO()
    np.lib.format.write_array(buf, np.ascontiguousarray(array), allow_pickle=False)
    return buf.getvalue()


def _ns(values, what):
    """UTC 時間欄 → int64 奈秒。**先轉 ns**：datetime64[us, UTC] 的 asi8 是微秒，當奈秒存就差 1,000 倍（W1 §3.3 第 8 項）。"""
    dtype = getattr(values, 'dtype', None)
    if not isinstance(dtype, pd.DatetimeTZDtype) or str(dtype.tz) != 'UTC':
        raise ValueError(f'{what}不是 UTC 時間（程式錯誤），未保存。')
    return pd.DatetimeIndex(values).as_unit('ns').asi8.astype('<i8')


def _dictionary(values, column):
    """文字欄 → (不重複值〔np.unique：依字碼排序〕, codes)。解回來和原值逐一比對：<U 會吃掉字串結尾的 NUL（'L1\\x00' 存回來
    變 'L1'），照原樣存不下就擋（W1 §4.1 寫法 3）。"""
    texts = list(values)
    if not all(isinstance(v, str) for v in texts):
        raise ValueError(f'「{column}」有不是文字的值（程式錯誤），未保存。')
    unique, codes = np.unique(np.asarray(texts, dtype=str), return_inverse=True)
    if unique[codes].tolist() != texts:
        raise ValueError(f'「{_TEXT_ZH.get(column, column)}」有值的結尾是看不見的 NUL 字元，無法照原樣保存；請修正原檔。')
    return unique, codes.astype('<i4')


def _integers(series, what):
    if not pd.api.types.is_integer_dtype(series):
        raise ValueError(f'{what}不是整數（程式錯誤），未保存。')
    return series.to_numpy()


def _v2_bytes(frame, features, lab):
    """製程表（normalize_frame 的輸出）＋化驗表（normalize_lab 的輸出）→ schema 2 資料檔的位元組（W1 §4.1「寫法」1～5）。

    一個 zip、成員全是 .npy（allow_pickle=False）、**不壓縮**、名稱與順序固定（_v2_names）；每個成員用固定的 ZipInfo
    （1980-01-01、MS-DOS、權限 0600）＋writestr 寫：同一份資料不論何時、哪個 Python（3.10、3.13 實測）寫出的位元組都相同
    （不用 zf.open(…, 'w')、force_zip64、np.savez：寫法會隨 Python 版本或時鐘變，W1 §3.3 第 3 項）。製程表的欄恰好是時間、
    原檔列號、四個文字欄加 features（多一欄、少一欄都擋，不默默丟掉）；型別先核對（時間是 UTC、文字欄都是 str）；文字欄
    解回來要和原值相同。不符 → ValueError（程式錯誤，大聲失敗）。單一成員 ≥ V2_MEMBER_MAX 或整個檔 > V2_FILE_MAX →
    ValueError（白話），不存（留在不用 zip64、測過的路上）。"""
    features = list(features)
    fixed = ('timestamp', 'source_row') + _V2_TEXT
    columns = [str(c) for c in frame.columns]
    if len(columns) != len(fixed) + len(features) or set(columns) != set(fixed) | set(features):
        extra = sorted(set(columns) - set(fixed) - set(features))
        missing = sorted((set(fixed) | set(features)) - set(columns))
        raise ValueError(f"資料版本的製程表欄位和格式說明不同（多了：{'、'.join(extra) or '無'}；少了：{'、'.join(missing) or '無'}；"
                         '或欄名重複），程式錯誤，未保存。')
    if [str(c) for c in lab.columns] != list(_LAB_TABLE):
        raise ValueError('資料版本的化驗表欄位和格式說明不同，程式錯誤，未保存。')
    status = _integers(lab['status'], '化驗表的狀態碼')
    if not np.isin(status, (0, 1)).all():
        raise ValueError('化驗表的狀態碼只能是 0（valid）或 1（invalid_code），程式錯誤，未保存。')
    arrays = [('process__timestamp.npy', _ns(frame['timestamp'], '製程表的時間')),
              ('process__source_file.npy', np.zeros(len(frame), dtype='<i4')),
              ('process__source_row.npy', _integers(frame['source_row'], '製程表的原檔列號').astype('<i8'))]
    for c in _V2_TEXT:
        unique, codes = _dictionary(frame[c].tolist(), c)
        arrays += [(f'process__{c}__values.npy', unique), (f'process__{c}__codes.npy', codes)]
    for j, c in enumerate(features):
        try:
            arrays.append((f'process__x__{j:04d}.npy', frame[c].to_numpy(dtype='<f8')))
        except (TypeError, ValueError) as exc:
            raise ValueError(f'製程參數 {c} 不能轉成數字（程式錯誤），未保存。') from exc
    for c in ('item', 'machine_id'):
        unique, codes = _dictionary(lab[c].tolist(), c)
        arrays += [(f'lab__{c}__values.npy', unique), (f'lab__{c}__codes.npy', codes)]
    arrays += [('lab__sample_time.npy', _ns(lab['sample_time'], '化驗值的取樣時間')),
               ('lab__value.npy', lab['value'].to_numpy(dtype='<f8')),
               ('lab__status.npy', status.astype('i1')),
               ('lab__source_file.npy', _integers(lab['source_file'], '化驗表的來源檔').astype('<i4')),
               ('lab__source_row.npy', _integers(lab['source_row'], '化驗表的原檔列號').astype('<i8'))]
    manifest = _json(dict(lab=dict(rows=len(lab)), lab_status=list(LAB_STATUS),
                          process=dict(features=features, rows=len(frame)), schema_version=SNAPSHOT_SCHEMA)).encode()
    members = [('manifest.npy', _npy(np.frombuffer(manifest, dtype=np.uint8)))] + [(n, _npy(a)) for n, a in arrays]

    def too_big(size):
        return ValueError(f'這份資料太大（約 {max(1, round(size / 1024 / 1024)):,} MB），這一版的資料版本放不下；'
                          '請縮短期間或減少參數。')
    if any(len(data) >= V2_MEMBER_MAX for _, data in members):
        raise too_big(sum(len(data) for _, data in members))
    buf = io.BytesIO()
    with ZipFile(buf, 'w') as zf:
        for name, data in members:
            info = zipfile.ZipInfo(name, date_time=_V2_DATE)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 0
            info.external_attr = 0o600 << 16
            zf.writestr(info, data)
    content = buf.getvalue()
    if len(content) > V2_FILE_MAX:
        raise too_big(len(content))
    return content


def _newer(version):
    return isinstance(version, int) and not isinstance(version, bool) and version > SNAPSHOT_SCHEMA


def _newer_text(version):
    return f'這份資料版本是較新版的程式存的（格式 {version}），這一版讀不懂；請更新程式，或用原檔在這一版重新保存。'


class _FormatProblem(ValueError):
    """讀 schema 2 資料檔時哪一項和格式說明不符（訊息＝哪一項；_v2_tables 加上開頭與結尾）。"""


class _NewerFormat(ValueError):
    """資料檔的 manifest 寫著較新的格式：用專屬白話，不套「資料檔內容與格式說明不符」的開頭。"""


def _data_format(rec, data):
    """資料檔是哪一種格式（1＝v1 JSON、2＝schema 2 npz；W1 §4.1 讀法 1）。紀錄寫著較新的格式 → 專屬白話；開頭是
    PK\\x03\\x04 才當 schema 2，紀錄也要寫 2；不是 → v1，紀錄不得有 schema_version 或必須是 1（舊紀錄沒有這個鍵，預設 1）。
    對不上 → ValueError（格式版本不一致）。"""
    version = rec.get('schema_version')
    if _newer(version):
        raise ValueError(_newer_text(version))
    if bytes(data[:4]) == _ZIP_MAGIC:
        if version != SNAPSHOT_SCHEMA or isinstance(version, bool):
            raise ValueError(_MISMATCH)
        return SNAPSHOT_SCHEMA
    if rec.get('schema_version', 1) != 1:
        raise ValueError(_MISMATCH)
    return 1


def _member(zf, info):
    """讀一個 .npy 成員（allow_pickle=False，不載入任何程式物件）。先看表頭：宣告的大小和實際的位元組對不上就拒讀，不照
    被改過的表頭配置記憶體。"""
    content = zf.read(info)
    fp = io.BytesIO(content)
    try:
        version = np.lib.format.read_magic(fp)
        if version not in ((1, 0), (2, 0)):
            raise ValueError(f'npy {version}')
        header = np.lib.format.read_array_header_1_0 if version == (1, 0) else np.lib.format.read_array_header_2_0
        shape, _fortran, dtype = header(fp)
        if not dtype.hasobject and int(np.prod(shape, dtype=object)) * dtype.itemsize != len(content) - fp.tell():
            raise ValueError('size')
        fp.seek(0)
        return np.lib.format.read_array(fp, allow_pickle=False)
    except (ValueError, EOFError, TypeError, OverflowError) as exc:
        raise _FormatProblem(f'成員「{info.filename}」不是可讀的 npy 陣列') from exc


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _manifest(array):
    if array.ndim != 1 or array.dtype != np.uint8:
        raise _FormatProblem('manifest.npy 不是一維的位元組陣列')
    try:
        manifest = json.loads(array.tobytes().decode('utf-8'))
    except ValueError as exc:
        raise _FormatProblem('manifest.npy 不是 UTF-8 的 JSON') from exc
    if not isinstance(manifest, dict):
        raise _FormatProblem('manifest 不是 JSON 物件')
    if _newer(manifest.get('schema_version')):
        raise _NewerFormat(_newer_text(manifest['schema_version']))
    process, lab = manifest.get('process'), manifest.get('lab')
    if (manifest.get('schema_version') != SNAPSHOT_SCHEMA or isinstance(manifest.get('schema_version'), bool)
            or set(manifest) != {'lab', 'lab_status', 'process', 'schema_version'}
            or manifest['lab_status'] != list(LAB_STATUS)
            or not isinstance(process, dict) or set(process) != {'features', 'rows'} or not _count(process['rows'])
            or not isinstance(process['features'], list) or not all(isinstance(c, str) for c in process['features'])
            or not isinstance(lab, dict) or set(lab) != {'rows'} or not _count(lab['rows'])):
        raise _FormatProblem('manifest 的格式版本、製程表或化驗表的說明不對')
    return manifest


def _array(arrays, name, dtype, length):
    a = arrays[name]
    ok = a.dtype.kind == 'U' if dtype == 'U' else a.dtype == np.dtype(dtype)
    if a.ndim != 1 or not ok or (length is not None and a.shape[0] != length):
        raise _FormatProblem(f'成員「{name}」的型別或長度不對')
    return a


def _decoded(arrays, prefix, length):
    values = _array(arrays, f'{prefix}__values.npy', 'U', None)
    codes = _array(arrays, f'{prefix}__codes.npy', '<i4', length)
    if codes.size and (codes.min() < 0 or codes.max() >= values.size):
        raise _FormatProblem(f'成員「{prefix}__codes.npy」的代碼超出範圍')
    return values[codes].astype(object)


def _source_files(arrays, name, length, sources):
    a = _array(arrays, name, '<i4', length)
    if a.size and (a.min() < 0 or a.max() >= sources):
        raise _FormatProblem(f'成員「{name}」指到紀錄裡沒有的來源檔')
    return a


def _v2_parse(rec, data):
    with ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        for info in infos:  # 不壓縮、不加密（壓縮或加密的成員讀取時會丟 zlib、RuntimeError 這類例外）
            if info.compress_type != zipfile.ZIP_STORED or info.flag_bits & 0x1:
                raise _FormatProblem(f'成員「{info.filename}」被壓縮或加密')
        if not infos or infos[0].filename != 'manifest.npy':
            raise _FormatProblem('第一個成員不是 manifest.npy')
        manifest = _manifest(_member(zf, infos[0]))
        features = manifest['process']['features']
        if features != list(rec['mapping']['features']):
            raise _FormatProblem('manifest 的製程參數和紀錄的欄位對應不同')
        names = [info.filename for info in infos]  # 整個清單（含順序）比對：多一個、少一個、重複、順序不同都拒讀
        if names != _v2_names(len(features)):
            raise _FormatProblem('成員清單和格式說明不同（多了、少了、重複或順序不同）')
        arrays = {info.filename: _member(zf, info) for info in infos[1:]}
    n, m = manifest['process']['rows'], manifest['lab']['rows']
    sources = len(rec.get('sources') or [])
    columns = {'timestamp': pd.to_datetime(_array(arrays, 'process__timestamp.npy', '<i8', n), unit='ns', utc=True),
               'source_row': _array(arrays, 'process__source_row.npy', '<i8', n)}
    _source_files(arrays, 'process__source_file.npy', n, sources)
    for c in _V2_TEXT:
        columns[c] = _decoded(arrays, f'process__{c}', n)
    for j, c in enumerate(features):
        columns[c] = _array(arrays, f'process__x__{j:04d}.npy', '<f8', n)
    process = pd.DataFrame({c: columns[c] for c in sorted(columns)})  # 欄序＝欄名排序（與 v1 的 _json 排序相同）
    status = _array(arrays, 'lab__status.npy', 'i1', m)
    if status.size and not np.isin(status, (0, 1)).all():
        raise _FormatProblem('成員「lab__status.npy」有不認得的狀態碼')
    lab = pd.DataFrame({'item': _decoded(arrays, 'lab__item', m), 'machine_id': _decoded(arrays, 'lab__machine_id', m),
                        'sample_time': pd.to_datetime(_array(arrays, 'lab__sample_time.npy', '<i8', m), unit='ns', utc=True),
                        'value': _array(arrays, 'lab__value.npy', '<f8', m),
                        'status': np.asarray(LAB_STATUS, dtype=object)[status],
                        'source_file': _source_files(arrays, 'lab__source_file.npy', m, sources).astype(np.int64),
                        'source_row': _array(arrays, 'lab__source_row.npy', '<i8', m)})
    return process, lab


def _v2_tables(rec, data):
    """schema 2 資料檔 → (製程表, 化驗表)（W1 §4.1「讀法」2～6）。讀取中的錯誤一律轉成 ValueError（呼叫端多半只接
    ValueError；BadZipFile、IndexError、KeyError 會讓整頁壞掉），訊息開頭「資料檔內容與格式說明不符：」＋哪一項（原例外
    保留在 __cause__）；manifest 寫著較新的格式時用專屬白話。"""
    try:
        return _v2_parse(rec, data)
    except _NewerFormat:
        raise
    except _V2_ERRORS as exc:
        what = str(exc).rstrip('。') if isinstance(exc, _FormatProblem) else 'zip 結構或成員內容讀不出來'
        raise ValueError(f'資料檔內容與格式說明不符：{what}。完整性檢查未通過；請從備份還原，或用原檔重新保存。') from exc


def snapshot_tables(rec, data):
    """資料版本的資料檔內容（已核對摘要）→ (製程表, 化驗表或 None)：讀資料檔唯一的入口（2026-10 D1，W1 §5.1 (h)）。
    schema 2 → (製程表, 化驗表〔W1 §4.3〕)；v1（D1 之前的 JSON；下面幾行與 D1 之前逐行相同）→ (製程表, None)。
    兩種的製程表逐位相同：欄依欄名排序、時間 datetime64[ns, UTC]、製程參數 float64、文字欄是 str。不寫任何檔。"""
    if _data_format(rec, data) == SNAPSHOT_SCHEMA:
        return _v2_tables(rec, data)
    payload = json.loads(data)
    if payload.get('schema_version') != 1:
        raise ValueError('資料快照格式不支援。')
    frame = pd.DataFrame(payload['columns'])
    for column in rec['mapping']['features']:
        frame[column] = pd.to_numeric(frame[column], errors='raise').astype(float)
    frame['timestamp'] = pd.to_datetime(frame['timestamp'], utc=True)
    return frame, None


def snapshot_frame(rec, data):
    """資料版本的資料檔內容（已核對摘要）→ DataFrame。``DataWorkspace.read_snapshot`` 與自家資料的資料集解析器
    （``workspace_datasets``，P1-7）共用同一段，兩邊讀出來的資料一定相同；不寫任何檔。2026-10 D1：v1 與 schema 2 都讀得到
    （``snapshot_tables`` 的製程表）。"""
    return snapshot_tables(rec, data)[0]


def legacy_lab_text(rec):
    """D1 之前存的資料版本沒有化驗表時的白話（W1 §4.8；read_lab 的 LabUnavailable 與畫面的資訊行共用）。"""
    return (f"這份資料版本「{rec.get('title') or rec.get('id')}」是化驗表功能之前存的，沒有保存化驗值。要用化驗值，"
            '請到資料管理重新上傳原檔、選化驗值欄位後再保存一次（會成為新的資料版本，舊的不變）。')


def read_lab(rec, data):
    """資料版本的化驗表（W1 §4.3；data＝已核對摘要的資料檔內容）。D1 之前存的 v1 → LabUnavailable
    （reason='legacy_version'，訊息說明要重新上傳原檔再存）；schema 2 沒有宣告化驗值欄 → 0 列（欄與型別相同）。不寫任何檔。"""
    if _data_format(rec, data) != SNAPSHOT_SCHEMA:
        raise LabUnavailable(legacy_lab_text(rec), reason='legacy_version')
    return _v2_tables(rec, data)[1]


def read_table(content, suffix, *, sheets=None, sheet=None, header_row=1, encoding='utf-8-sig', delimiter=',',
               max_rows=MAX_ROWS):
    """CSV／XLSX 位元組 → 原始表（全部是文字或 Excel 原值；``attrs['source_rows']``＝CSV 原檔實際列號）。
    ``DataWorkspace.read_upload``（手動匯入）與自動監控收資料（``ingest``）共用同一段讀檔規則。

    2026-10 P1-M5（監控設計 §4.4-3）：列數上限做成參數；匯入預設 MAX_ROWS 不變，自動監控傳 None（滾動或長大的檔
    超過 10 萬列也要讀得到，不能永久停擺）。``sheets``＝Excel 的工作表清單（匯入時用上傳紀錄存的；None＝開檔讀）。"""
    if isinstance(header_row, bool) or int(header_row) != header_row or not 1 <= int(header_row) <= 50:
        raise ValueError('表頭列須為 1–50 的整數。')
    header = int(header_row) - 1
    if suffix == '.csv':
        if encoding not in ('utf-8-sig', 'big5', 'cp950') or delimiter not in (',', ';', '\t'):
            raise ValueError('請選擇支援的 CSV 編碼與分隔符。')
        text = content.decode(encoding)
        # Header location and evidence rows refer to physical source lines.
        # Parse as text: automatic dtype/NA inference merges IDs such as 001/1.
        rows = csv.reader(io.StringIO(''.join(text.splitlines(keepends=True)[header:])), delimiter=delimiter, strict=True)
        names = next(rows, [])
        data, source_rows = [], []
        previous_line = rows.line_num
        for row in rows:
            source_line = header + previous_line + 1
            previous_line = rows.line_num
            if not row:
                raise ValueError(f'CSV 第 {source_line} 列空白；請修正，系統不會默默移除資料列。')
            if len(row) != len(names):
                raise ValueError(f'CSV 第 {source_line} 列欄數與表頭不一致。')
            data.append(row); source_rows.append(source_line)
            if max_rows is not None and len(data) > max_rows:
                break
        frame = pd.DataFrame(data)
        frame.attrs['source_rows'] = source_rows
    else:
        if sheets is None:
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            sheets = book.sheetnames; book.close()
        if not sheet or sheet not in sheets:
            raise ValueError('請明確選擇 Excel 工作表。')
        from openpyxl import load_workbook
        formulas = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
        values = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            ws = values[sheet]
            # TF-2 (e)：沒有尺寸資訊的 .xlsx（串流寫法）兩者是 None：照常讀，列數／欄數由讀完後的檢查把關
            rows_n, cols_n = ws.max_row, ws.max_column
            if ((max_rows is not None and rows_n is not None and rows_n > max_rows + header + 1)
                    or (cols_n is not None and cols_n > MAX_COLUMNS)):
                raise ValueError('Excel 表格超過列／欄限制，請縮小範圍。')
            pairs = zip(formulas[sheet].iter_rows(min_row=header + 1), ws.iter_rows(min_row=header + 1))
            for left, right in pairs:
                if any(a.data_type == 'f' and b.value is None for a, b in zip(left, right)):
                    raise ValueError('Excel 公式缺少可讀取的數值快取，請先在 Excel 重算並另存值。')
            names = [c.value for c in next(ws.iter_rows(min_row=header + 1, max_row=header + 1))]
        finally:
            formulas.close(); values.close()
        frame = pd.read_excel(io.BytesIO(content), sheet_name=sheet, header=header, engine='openpyxl',
                              dtype=object, keep_default_na=False)
    names = [str(n).strip() if n is not None else '' for n in names]
    if not names or any(not n for n in names) or len(set(names)) != len(names):
        raise ValueError('表頭不可空白或重複，請先修正欄位名称。')
    if (max_rows is not None and len(frame) > max_rows) or len(names) > MAX_COLUMNS or frame.empty:
        limit = f'1–{max_rows:,} 列' if max_rows is not None else '至少 1 列'
        raise ValueError(f'請提供 {limit}且不超過 {MAX_COLUMNS} 欄的資料。')
    frame.columns = names
    return frame


class DataWorkspace:
    """Small, independently persisted catalog; no legacy registry migration or dual write."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / 'catalog.sqlite3'
        with self._connect() as con:
            if con.execute('PRAGMA user_version').fetchone()[0] not in (0, 1):
                raise ValueError('資料工作區版本不支援，未更動原資料庫。')
            con.executescript('''
                CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, identity TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, input_digest TEXT NOT NULL, status TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, result_id TEXT, error TEXT, inputs TEXT NOT NULL);
                PRAGMA user_version=1;
            ''')

    @contextmanager
    def _connect(self):
        con = sqlite3.connect(self.db, timeout=15)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def _seal(self, content, suffix):
        digest = _digest(content)
        folder = self.root / 'artifacts'; folder.mkdir(exist_ok=True)
        path = folder / (digest + suffix)
        if path.exists():
            if _digest(_read_settled(path)) != digest:
                raise ValueError('已保存檔案摘要不符；請檢查完整性，未覆寫原檔。')
        else:
            temp = folder / (uuid4().hex + '.tmp')
            sealed_by_other = False
            try:
                with temp.open('wb') as out:
                    out.write(content); out.flush(); os.fsync(out.fileno())
                try:
                    # 不覆寫：檔名就是內容摘要，已經有人封存就不必換。Windows 的 rename 在目的地存在時丟 FileExistsError；
                    # os.replace 會覆寫，碰上另一個執行緒正在讀的同名檔就丟 PermissionError（並發匯入偶發失敗的原因）。
                    os.rename(temp, path)
                except FileExistsError:
                    sealed_by_other = True
            finally:
                temp.unlink(missing_ok=True)
            if sealed_by_other and _digest(_read_settled(path)) != digest:
                raise ValueError('已保存檔案摘要不符；請檢查完整性，未覆寫原檔。')
        return path.relative_to(self.root).as_posix(), digest

    def _bytes(self, record, path_key='path', digest_key='sha256'):
        path = (self.root / record[path_key]).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError('檔案路徑超出資料工作區。')
        content = path.read_bytes()
        if _digest(content) != record[digest_key]:
            raise ValueError('檔案摘要不符，完整性檢查未通過。')
        return content

    def _get(self, table, identity):
        if table not in ('uploads', 'snapshots', 'reports'):
            raise ValueError('Unknown catalog kind')
        with self._connect() as con:
            row = con.execute(f'SELECT body FROM {table} WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise ValueError('找不到保存資料，請重新選擇。')
        return json.loads(row['body'])

    def _list(self, table):
        if table not in ('snapshots', 'reports'):
            raise ValueError('Unknown catalog kind')
        with self._connect() as con:
            return sorted([json.loads(r['body']) for r in con.execute(f'SELECT body FROM {table}')],
                          key=lambda r: r['created_at'], reverse=True)

    def upload(self, filename, content):
        name = Path(str(filename).replace('\\', '/')).name
        suffix = Path(name).suffix.lower()
        if suffix not in ('.csv', '.xlsx') or not content or len(content) > MAX_BYTES:
            raise ValueError('請選擇非空白的 CSV 或 XLSX，大小上限 10 MB。')
        sheets = []
        if suffix == '.xlsx':
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(x.file_size for x in archive.infolist()) > 80 * 1024 * 1024:
                    raise ValueError('Excel 解壓後過大，請分成較小的資料表。')
            try:
                from openpyxl import load_workbook
            except ImportError as exc:
                raise ValueError('缺少 Excel 解析套件 openpyxl；請安裝專案 api 依賴，或改用 CSV。') from exc
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            sheets = workbook.sheetnames; workbook.close()
        path, digest = self._seal(content, suffix)
        identity = _digest((digest + suffix).encode())
        rec = dict(id=identity, filename=name, suffix=suffix, path=path, sha256=digest, sheets=sheets, created_at=_now())
        with self._connect() as con:
            con.execute('INSERT OR IGNORE INTO uploads VALUES (?,?)', (identity, _json(rec)))
        return self._get('uploads', identity)

    def read_upload(self, upload_id, *, sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','):
        rec = self._get('uploads', upload_id); content = self._bytes(rec)
        return read_table(content, rec['suffix'], sheets=rec['sheets'], sheet=sheet, header_row=header_row,
                          encoding=encoding, delimiter=delimiter)

    def create_snapshot(self, upload_id, mapping, *, title='', sheet=None, header_row=1, encoding='utf-8-sig', delimiter=',',
                        range_confirmed=False, undeclared_text='block', range_columns=None, lab_confirmed=False):
        """保存資料版本。2026-10 P0-11：宣告正規化（空宣告不寫入，身分與改動前逐位元相同）；量測極限疑似被填成規格界限
        （數值逐步越界）時，沒有 range_confirmed=True 不保存（RangeConfirmationRequired，使用者裁決 Q5）。

        ``undeclared_text``：沒宣告的文字。手動匯入維持 'block'（擋下並給原檔列號）；API 抓歷史資料傳 'invalid_partial'（使用者
        裁決 Q-M3：只把那一格當無效值，位置記在 summary['undeclared_text']；整欄都是文字則擋下）。

        ``range_columns``（P1-M7 收尾）：確認時看過的提醒點名了哪些參數。給了而這次疑似越界的參數不同（例如提醒之後資料
        變了）→ 不保存、重新提醒，確認不帶過沒被點名的參數。

        2026-10 畫面流程定稿 G4（§6 B5-3）：另記原檔表頭 ``header``（欄名清單，依原檔順序；不在身分裡，舊紀錄沒有這個鍵）供
        『表頭完全相同就帶入欄位設定』比對。

        2026-10 D1（W1）：資料檔改成 schema 2（npz，製程表＋化驗表放在同一個檔，``_v2_bytes``）；v1 不再寫，舊的 v1 照讀。
        mapping 的 ``lab``（化驗值欄的宣告）存成化驗表、摘要另記 ``summary['lab']``；化驗值欄看起來是 PI 平均、保持值或
        沒化驗的列填了代碼（暫定門檻，``normalize_lab``）時，沒有 ``lab_confirmed=True`` 不保存（LabConfirmationRequired），
        確認過的記在紀錄的 ``lab_confirmation``（不在身分裡）。紀錄另記 ``schema_version``＝2、``sources``＝[上傳 id]。身分公式
        不變；格式升版時同一份輸入一次性換身分（主代理擇定 Q5），之後不再變。"""
        parse = dict(sheet=sheet, header_row=header_row, encoding=encoding, delimiter=delimiter)
        raw = self.read_upload(upload_id, **parse)
        spec = canonical_mapping({**mapping, 'header_row': int(header_row)})
        frame, summary = normalize_frame(raw, spec, undeclared_text=undeclared_text)
        lab, lab_summary = normalize_lab(raw, spec, frame)  # 化驗值的資料錯誤和製程參數同一種擋法，先擋
        suspected = suspected_columns(summary)
        if suspected and range_confirmed is not True:
            raise RangeConfirmationRequired(excursion_warning(summary, spec) + ' 如果確定填的是儀表量程（不是規格界限），'
                                            '請勾選「我確認這是儀表量程，不是規格界限」後再保存。本次未保存。', suspected)
        if suspected and range_columns is not None and sorted(range_columns) != sorted(suspected):
            raise RangeConfirmationRequired(
                f"疑似越過量測極限的參數和剛才提醒時不同（剛才：{'、'.join(sorted(range_columns)) or '無'}；這次："
                f"{'、'.join(sorted(suspected))}），之前的確認不算數。" + excursion_warning(summary, spec)
                + ' 如果確定填的是儀表量程（不是規格界限），請再勾選「我確認這是儀表量程，不是規格界限」後保存。本次未保存。',
                suspected)
        lab_suspected = lab_suspects(lab_summary)
        if lab_suspected and lab_confirmed is not True:
            raise LabConfirmationRequired(lab_warning(lab_summary), lab_suspected)
        if lab_summary:  # 只有宣告化驗值欄時才加（沒宣告的 summary 與改動前相同）
            summary['lab'] = lab_summary
        data_path, digest = self._seal(_v2_bytes(frame, spec['features'], lab), '.npz')
        identity = _digest(_json(dict(upload=upload_id, mapping=spec, parse=parse, data_digest=digest)).encode())
        rec = dict(id=uuid4().hex, identity=identity, schema_version=SNAPSHOT_SCHEMA, created_at=_now(),
                   title=str(title or '匯入資料').strip()[:100], upload_id=upload_id, sources=[upload_id], mapping=spec,
                   parse=parse, summary=summary, data_path=data_path, data_sha256=digest, header=list(raw.columns))
        if suspected:  # 不在身分裡：只記錄保存時有人確認過（可追溯）
            rec['range_confirmation'] = dict(confirmed=True, columns=suspected)
        if lab_suspected:  # 同上（D1）：化驗值欄的確認不在身分裡；沒確認根本存不進去
            rec['lab_confirmation'] = dict(confirmed=True, columns=lab_suspected)
        with self._connect() as con:
            con.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?,?)', (rec['id'], identity, _json(rec)))
            row = con.execute('SELECT body FROM snapshots WHERE identity=?', (identity,)).fetchone()
        return json.loads(row['body'])

    def read_snapshot(self, snapshot_id):
        rec = self._get('snapshots', snapshot_id)
        data = self._bytes(rec, 'data_path', 'data_sha256')
        return rec, snapshot_frame(rec, data)

    def snapshots(self):
        return self._list('snapshots')

    def reports(self):
        return self._list('reports')

    def report(self, report_id):
        rec = self._get('reports', report_id)
        return json.loads(self._bytes(rec))

    def report_window(self, report_id, index):
        """檢查報告第 ``index`` 個時段的參數排行與主因（13a UI-G4b §3.3、§3.4；不寫任何檔、不改報告）。

        判定照報告存的、不重算；只有觸發的時段才讀資料、載模型：以報告存的分數重建 ``WindowScore`` →
        ``build_alarm_event(...).top_contributors``（＝產線頁 ``demo.window_detail`` 的 ``rbc_ranking``）＋``direction_of``
        （＝其 ``direction``），與 ``monitor._workspace_detail`` 同一種做法，不重新評分。列號用原檔列號 ``source_rows``
        逐筆對到 ``ws-<資料版本>-m<k>``；模型用報告封存的那一份（核對 sha256）。對不上、讀不到、被改過 → ValueError
        照實說原因，不算。

        Returns: ``dict(point, dataset, start, end, ranking, direction, feature_map)``；沒觸發或無法判讀時 dataset／start／
        end／direction 為 None、ranking 為 []。"""
        from . import workspace_datasets as wsd
        from .alarms import build_alarm_event
        from .bundle import BundleIntegrityError
        from .episodes import direction_of
        from .runner import WindowScore
        report = self.report(report_id)
        points = report['result']['points']
        if isinstance(index, bool) or not isinstance(index, (int, np.integer)) or not 0 <= int(index) < len(points):
            raise ValueError('找不到這個時段，請重新選擇。')
        point = points[int(index)]
        feature_map = dict(report['declaration'].get('feature_map') or {})
        if not point.get('raw_alarm'):  # 沒觸發或無法判讀：不讀資料、不載模型（§3.2）
            return dict(point=point, dataset=None, start=None, end=None, ranking=[], direction=None,
                        feature_map=feature_map)
        snap = report['snapshot']
        if self._get('snapshots', snap['id']) != snap:
            raise ValueError('資料版本與已保存報告不一致，無法對到這個時段的資料。')
        machines = list((snap.get('summary') or {}).get('machines') or [])
        machine = report['declaration'].get('machine')
        if machine not in machines:
            raise ValueError(f'報告記的機台「{machine}」不在這份資料版本裡，無法對到這個時段的資料。')
        dataset = wsd.dataset_name(snap['id'], machines.index(machine) + 1)
        try:
            frame = wsd.build(dataset)[0].frame
        except wsd.WorkspaceDataUnavailable as exc:  # 原訊息「找不到這條線的建模資料」在這裡指錯方向（§12 T-N8）
            raise ValueError(f"這份報告的資料版本「{snap.get('title') or snap['id']}」讀不到："
                             f"{str(exc.why or '').rstrip('。')}（資料管理資料夾：{exc.data_dir}）。請確認 HEALTH_INDEX_DATA_DIR "
                             '指到當初匯入資料的資料夾，系統不會改用別的資料。') from None
        rows = [int(r) for r in point['source_rows']]
        span = match_rows(frame['source_row'].to_numpy(), rows)
        if span is None:
            shown = rows_text(dict(rows=len(rows), source_rows=rows[:5], last_row=rows[-1]))
            raise ValueError(f'報告的這個時段（原檔第 {shown} 列）對不上資料版本裡的列，不顯示排行（不猜）。')
        start, end = span
        try:
            self._bytes(report['model'])
        except ValueError as exc:
            raise ValueError(f'這份報告封存的模型檔核對沒有通過（{exc}），不計算排行。') from None
        except OSError:
            raise ValueError('這份報告封存的模型檔不見了或讀不到，不計算排行。') from None
        try:
            bundle = load(str(self.root / report['model']['path']))
        except BundleIntegrityError:
            raise ValueError('這份報告封存的模型在目前的程式環境重算不出建模時的結果（可能是套件版本變了或檔案損毀），'
                             '不計算排行。') from None
        cols = list(bundle.x_columns)
        X = frame[[feature_map[c] for c in cols]].iloc[start:end].to_numpy(dtype=float)
        score = WindowScore(start=int(point['start']), end=int(point['end']), health_index=point.get('health_index'),
                            subscores=point.get('subscores') or {}, hard_gates=point.get('hard_gates') or {},
                            raw_alarm=point.get('raw_alarm'), persisted_alarm=bool(point.get('persisted_alarm')),
                            consecutive=int(point.get('consecutive') or 0), fwer=point.get('fwer'),
                            status=point.get('status') or 'evaluated', reasons=list(point.get('reasons') or []))
        ranking = [[str(c), float(s)] for c, s in build_alarm_event(bundle, score, X).top_contributors]
        direction = None
        if ranking:
            top = ranking[0][0]
            m = bundle.health.mspc_
            direction = direction_of(m.mean_, m.std_, X, cols.index(top), variable=top, column_name=top,
                                     data_column=feature_map[top])
        return dict(point=point, dataset=dataset, start=start, end=end, ranking=ranking, direction=direction,
                    feature_map=feature_map)

    def stop_gap_for(self, line):
        """這條線的停機門檻（P1-0）：``policy.resolve(DATA_DIR, 'stop_gap_minutes', line)`` →
        ``{value, source, line, …}``。line＝registry 製程紀錄、process_identity 或 line_ref（缺建立時間→全系統預設）。
        損壞時拋 PolicyUnreadable，不改用預設值。"""
        return _policy.resolve(self.root, 'stop_gap_minutes', _policy.line_ref(line))

    def jobs(self):
        with self._connect() as con:
            return [dict(r) for r in con.execute('SELECT * FROM jobs ORDER BY created_at DESC LIMIT 30')]

    def evaluate(self, snapshot_id, registry_path, models_dir, model_id, declaration, *, request_id=None):
        rec, frame = self.read_snapshot(snapshot_id)
        candidates = read_model_catalog(registry_path, models_dir)
        entry = next((r for r in candidates if r['id'] == model_id), None)
        if entry is None:
            raise ValueError('找不到可使用的模型版本，請重新選擇。')
        if entry.get('superseded_by'):  # 較新的已是現役：講真正原因，不叫人去啟用一個永遠不能啟用的版本
            raise ValueError(f"此版本 v{entry['version']} 尚未啟用，而較新的 v{entry['superseded_by']} 已是現役，"
                             f"這個版本不能再啟用，也不能作為原模型；請改選 v{entry['superseded_by']}。")
        if entry.get('is_pending'):  # D2：未通過啟用關卡的版本不能經資料管理繞道上首頁
            raise ValueError(f"此版本 v{entry['version']} 尚未啟用，不能作為原模型；請先在監控設定啟用。")
        # Pin the trusted local artifact before loading; later legacy overwrites cannot change this run.
        path, digest = self._seal(Path(entry['artifact_path']).read_bytes(), '.joblib')
        if declaration.get('expected_model_sha256') and declaration['expected_model_sha256'] != digest:
            raise ValueError('模型檔案在核對後已改變，請重新選擇模型並核對。')
        inputs = dict(snapshot_id=snapshot_id, model_id=model_id, artifact_sha256=digest, declaration=declaration)
        input_digest = _digest(_json(inputs).encode())
        request_id = request_id or uuid4().hex
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM jobs WHERE id=?', (request_id,)).fetchone()
            if row:
                if row['input_digest'] != input_digest:
                    raise ValueError('同一請求的資料或模型已改變，請重新執行。')
                if row['status'] == 'complete':
                    return self.report(row['result_id'])
                raise ValueError('此請求尚未完成或已失敗；請查看任務紀錄，重新執行會建立新請求。')
            con.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)',
                        (request_id, input_digest, 'running', _now(), _now(), None, None, _json(inputs)))
        try:
            bundle = load(str(self.root / path))
            # P1-0 §3.4：資料還沒綁線 → 用所選模型所屬那條線的停機門檻（之後建候選、驗證、套用的目標都是那條線）
            line = _line_of(entry)
            stop = self.stop_gap_for(line)
            try:
                result = score_snapshot(bundle, frame, rec['mapping'], declaration, stop_gap_minutes=stop['value'],
                                        stop_gap_source=stop['source'], line_name=entry['display_name'],
                                        pid=entry['process_id'], validity=validity_context.context(self.root, line))
            except StopGapConflict as exc:  # 連帶影響要講：改這條線的門檻也會改它在首頁等處的判斷
                raise StopGapConflict(
                    str(exc) + '改這條線的停機門檻，也會改變這條線在首頁與產線頁的判斷（若它還沒套用工作區版本）。',
                    sample_seconds=exc.sample_seconds, stop_gap_minutes=exc.stop_gap_minutes, source=exc.source,
                    line_name=exc.line_name, pid=exc.pid) from None
            report = dict(id=uuid4().hex, created_at=_now(), schema_version=1, title=rec['title'], request_id=request_id,
                          snapshot=rec, model=dict(id=model_id, bundle_id=getattr(bundle, 'model_id', None),
                              version=entry['version'], process_id=entry['process_id'], display_name=entry['display_name'],
                              process_identity=entry['process_identity'],
                              sha256=digest, path=path, x_columns=list(bundle.x_columns), versions=bundle.versions),
                          declaration=declaration, compatibility='operator_declared_legacy', result=result,
                          limitations='事後 X 製程參數檢查；未判定 Y 品質、Ŷ 或 G1/G2/G3，沒有真值驗收；未改動現役模型或正式告警。')
            report_path, report_hash = self._seal(_json(report).encode(), '.json')
            index = dict(id=report['id'], created_at=report['created_at'], title=rec['title'],
                         snapshot_id=snapshot_id, model_id=model_id, status=result['status'], path=report_path, sha256=report_hash)
            with self._connect() as con:
                con.execute('INSERT INTO reports VALUES (?,?)', (report['id'], _json(index)))
                con.execute('UPDATE jobs SET status=?,updated_at=?,result_id=? WHERE id=?', ('complete', _now(), report['id'], request_id))
            return report
        except Exception as exc:
            with self._connect() as con:
                con.execute('UPDATE jobs SET status=?,updated_at=?,error=? WHERE id=?', ('failed', _now(), str(exc), request_id))
            raise
