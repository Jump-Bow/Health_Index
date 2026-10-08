"""G2 資料源：``DataSource`` 協定 + 可測實作（FrameSource/ReplaySource）+ PISource stub。

D2 決策（docs/plans/deployment_plan.md §4）：runner 只依賴 ``DataSource`` 協定，PI 被隔離在協定後 →
本機以公開資料集（FrameSource/ReplaySource）完整測試評分/告警邏輯，PI 那一哩（PISource）標
**NOT VERIFIED**、現場填實再實測（誠實邊界，Rule 12）。

瓶子優先：先用公開時序資料集做線上模擬（重放），之後把 PISource 換成真酒。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable
import hashlib
import math

import numpy as np
import pandas as pd

from ..preprocess.temporal import same_clock, time_index


@runtime_checkable
class DataSource(Protocol):
    """線上評分資料源的最小協定：依索引取時序窗（runner 唯一依賴此介面）。

    軟量測延遲到達（passive Y）由 ``y_arrivals_until`` 表達：只回傳結果可得時間 ≤ 當前游標的 Y，
    模擬「收到軟量測後才被動分析」（PI backfill 也走同一語義——回看 lookback 窗重查）。
    """

    x_columns: tuple[str, ...]

    def __len__(self) -> int: ...

    def x_slice(self, start: int, end: int) -> np.ndarray:
        """回傳 [start,end) 列的 X 陣列（欄序＝x_columns）。"""
        ...


class FrameSource:
    """以任意 DataFrame（公開資料集）為時序源——重放/檔案投放的共用實作（完整可測）。

    Args:
        frame: 時序表（列＝時間序）。
        x_columns: X 欄名序（須存在於 frame）。
        y_value: 軟量測 Y 欄名（None＝無 Y）。
        y_timestamp: Y 採樣時間欄名；對應 X 列保持原位置。
        y_available_at: 結果可得時間欄；缺省自動找 y_available_at，仍無則明示同步採樣假設。
    """

    def __init__(self, frame: pd.DataFrame, x_columns, *, y_value: str | None = None,
                 y_timestamp: str | None = None, y_available_at: str | None = None,
                 source_id: str | None = None):
        self.frame = frame.reset_index(drop=True).copy()
        self.x_columns = tuple(x_columns)
        missing = [c for c in self.x_columns if c not in self.frame.columns]
        if missing:
            raise ValueError(f"FrameSource: x_columns 不存在於 frame: {missing}")
        self._y_value = y_value
        self._y_timestamp = y_timestamp
        self._clock = time_index(self.frame["timestamp"], name="timestamp", ordered=True) if "timestamp" in self.frame else None
        origin = self.frame.iloc[:1].to_json(date_format="iso", orient="split")
        self.source_id = source_id or hashlib.sha256(origin.encode()).hexdigest()
        self._available = None
        arrival = y_available_at or ("y_available_at" if "y_available_at" in self.frame else None)
        self.availability_assumption = "explicit" if arrival else "synchronous_sample"
        for col in (y_value, y_timestamp, arrival):
            if col is not None and col not in self.frame:
                raise ValueError(f"FrameSource: column not found: {col}")
        if arrival or y_timestamp:
            if self._clock is None:
                raise ValueError("timestamp required when Y times are supplied")
            sample = time_index(self.frame[y_timestamp], name=y_timestamp) if y_timestamp else self._clock
            available = time_index(self.frame[arrival], name=arrival) if arrival else sample
            same_clock(self._clock, sample)
            same_clock(self._clock, available)
            present = np.isfinite(self.frame[y_value].to_numpy(dtype=float)) if y_value else np.zeros(len(frame), bool)
            if (present & (sample.isna() | available.isna())).any():
                raise ValueError("observed Y requires sample and availability timestamps")
            if present.any() and (available[present] < sample[present]).any():
                raise ValueError("Y availability precedes sample time")
            self._available = available

    def __len__(self) -> int:
        return len(self.frame)

    def x_slice(self, start: int, end: int) -> np.ndarray:
        return self.frame.iloc[start:end][list(self.x_columns)].to_numpy(dtype=float)

    def y_arrivals_until(self, cursor: int, *, as_of=None) -> list[tuple[int, float]]:
        """As-of snapshot; idx remains the sample's original X row, not its arrival row.

        Without availability metadata, synchronous sampling is an explicit legacy
        assumption (availability_assumption); this cannot validate real lab delays.
        """
        if self._y_value is None or self._y_value not in self.frame.columns:
            return []
        yv = self.frame[self._y_value].to_numpy(dtype=float)
        out = []
        limit = max(0, min(cursor, len(yv)))
        cutoff = self._clock[limit - 1] if self._clock is not None and limit else None
        if as_of is not None:
            if self._clock is None:
                raise ValueError("timestamp is required for an explicit as_of time")
            clock = time_index([as_of], name="as_of", ordered=True)
            same_clock(self._clock, clock)
            if cutoff is not None and clock[0] < cutoff:
                raise ValueError("as_of cannot precede the requested process window")
            cutoff = clock[0]
        for i in range(limit):
            visible = self._available is None or self._available[i] <= cutoff
            if np.isfinite(yv[i]) and visible:
                out.append((i, float(yv[i])))
        return out

    def y_values_asof(self, cursor: int, *, as_of=None) -> np.ndarray:
        values = np.full(len(self.frame), np.nan)
        for i, y in self.y_arrivals_until(cursor, as_of=as_of):
            values[i] = y
        return values


# ---- 2026-10 P0-8：換產品、停機時切段（時間線、首頁燈號、排程、資料管理共用同一套規則）----
SEGMENT_KEYS = ("machine_id", "grade_label", "mode", "campaign_id")
SHORT_GAP_FACTOR = 1.5  # 只用來「計數揭露」短缺口（Δt > 1.5 倍取樣間隔），不分段

# segment_starts 的回傳碼（int8）；碼 > 0 表示「這一列開始一個新段」
SEG_CONTINUE, SEG_START, SEG_STOP, SEG_SHORT_GAP = 0, 1, 2, -1


def segment_starts(frame: pd.DataFrame, *, stop_gap_minutes: float,
                   sample_seconds: float | None = None) -> np.ndarray:
    """每列的分段碼（使用者裁決 2026-10-06：資料時間缺口 ≥ 停機門檻才算停機）。

    - SEG_START（1）：第一列，或 ``SEGMENT_KEYS`` 中資料裡有的欄和上一列不同（沒有的欄不參與判斷）。
    - SEG_STOP（2）：同一產品類別下，與上一列的時間差 ≥ ``stop_gap_minutes`` 分鐘（停機），分段。
    - SEG_SHORT_GAP（-1）：時間差 > ``SHORT_GAP_FACTOR`` × 取樣間隔，但還不到停機門檻；不分段，只計數揭露。
    - SEG_CONTINUE（0）：其餘。毫秒級抖動與掉一兩筆都不切段（避免把資料切碎而無聲漏報）。

    取樣間隔：有宣告用宣告值；沒宣告用整份資料（同類別相鄰列）時間差的中位數。只影響短缺口的計數，不影響停機判斷。
    同一類別內時間倒退或重複：raise ValueError（fail loud）。換機台等類別改變處不檢查時間先後。
    沒有 timestamp 欄：只看類別欄。停機門檻是「判斷規則設定」的值（``policy.stop_gap_minutes``），由呼叫端傳入。
    """
    gap = float(stop_gap_minutes)
    if not np.isfinite(gap) or gap <= 0:
        raise ValueError("stop_gap_minutes must be a positive number")
    n = len(frame)
    codes: np.ndarray = np.zeros(n, dtype=np.int8)
    if n == 0:
        return codes
    keys = [k for k in SEGMENT_KEYS if k in frame.columns]
    category: np.ndarray = np.zeros(n, dtype=bool)
    category[0] = True
    if keys:
        block = frame[keys].reset_index(drop=True)
        category |= block.ne(block.shift()).any(axis=1).to_numpy()
        category[0] = True
    codes[category] = SEG_START
    if "timestamp" in frame.columns:
        ts = pd.to_datetime(frame["timestamp"]).reset_index(drop=True)
        if ts.isna().any():
            raise ValueError("segment_starts: 時間欄有空值，無法判斷停機")
        dt = ts.diff().dt.total_seconds().to_numpy()
        same = ~category
        if (dt[same] <= 0).any():
            raise ValueError("segment_starts: 同一產品段內時間倒退或重複，請先修正資料時間")
        stop = same & (dt >= gap * 60.0)
        codes[stop] = SEG_STOP
        steps = dt[same]
        cadence = float(sample_seconds) if sample_seconds else (float(np.median(steps)) if steps.size else None)
        if cadence:
            codes[same & ~stop & (dt > SHORT_GAP_FACTOR * cadence)] = SEG_SHORT_GAP
    return codes


def stop_gap_conflict(frame: pd.DataFrame, *, stop_gap_minutes: float,
                      sample_seconds: float | None = None) -> float | None:
    """停機門檻不大於資料取樣間隔時，回傳取樣間隔（秒）；否則 None。

    這種資料依 ``segment_starts`` 的規則（使用者裁決 1，不改）每一筆的時間差都 ≥ 門檻，全部被判成停機、一窗都評不了；
    但真正的原因是「門檻設得比取樣間隔還短（或相等）」，不是停機。呼叫端據此改用 ``stop_gap_conflict_message``
    明講，不得說成「因資料中斷（停機）」（Rule 12）。取樣間隔：有宣告用宣告值；沒宣告用同一產品類別相鄰列時間差的
    中位數（與 ``segment_starts`` 相同）。沒有 timestamp 欄、或資料不足兩列時回 None。
    """
    gap = float(stop_gap_minutes)
    if sample_seconds:
        cadence: float | None = float(sample_seconds)
    elif "timestamp" in frame.columns and len(frame) > 1:
        keys = [k for k in SEGMENT_KEYS if k in frame.columns]
        same: np.ndarray = np.ones(len(frame), dtype=bool)
        same[0] = False
        if keys:
            block = frame[keys].reset_index(drop=True)
            same &= ~block.ne(block.shift()).any(axis=1).to_numpy()
        dt = pd.to_datetime(frame["timestamp"]).reset_index(drop=True).diff().dt.total_seconds().to_numpy()
        steps = dt[same]
        cadence = float(np.median(steps)) if steps.size else None
    else:
        cadence = None
    return cadence if cadence is not None and cadence >= gap * 60.0 else None


def suggest_stop_gap_minutes(sample_seconds: float) -> int:
    """停機門檻的建議值（P1-0，使用者裁決 Q3）：取樣間隔的 4 倍（分鐘、無條件進位），封頂 10080。

    理由：與 ``segment_starts`` 的「掉一兩筆都不切段」一致——4 倍時，缺 1–2 筆（中斷 2–3 倍間隔）不切段，
    連續缺 3 筆（中斷 4 倍間隔）才算停機。**暫定**，沒有現場停機紀錄佐證；畫面一律寫「只是建議、不自動套用」。"""
    return int(min(10080, math.ceil(4.0 * float(sample_seconds) / 60.0 - 1e-9)))


class StopGapConflict(ValueError):
    """停機門檻不大於取樣間隔（P1-0 設計 §3.5）。``str(e)``＝白話訊息；另帶 pid、line_name、source、
    sample_seconds、suggest、stop_gap_minutes，畫面據此在訊息下方放「設定這條線的停機門檻」按鈕。
    繼承 ValueError，既有 ``except ValueError`` 的呼叫端照舊運作。"""

    def __init__(self, message: str, *, sample_seconds: float, stop_gap_minutes: float, source: str | None = None,
                 line_name: str | None = None, pid: str | None = None):
        super().__init__(message)
        self.sample_seconds, self.stop_gap_minutes = float(sample_seconds), float(stop_gap_minutes)
        self.source, self.line_name, self.pid = source, line_name, pid
        self.suggest = suggest_stop_gap_minutes(sample_seconds)


_SOURCE_ZH = {"line": "本線設定", "global": "全系統預設"}


def stop_gap_conflict_message(sample_seconds: float, stop_gap_minutes: float, *, source: str | None = None,
                              line_name: str | None = None, short: bool = False) -> str:
    """「停機門檻不大於取樣間隔」的白話說明（時間線、首頁、資料管理、候選建議共用；P1-0 §4.4）。

    source＝'line'（本線設定）／'global'（全系統預設）／None（呼叫端沒有線的資訊）；line_name＝產線名稱。
    short=True＝首頁「建議下一步」窄欄的短版。建議值見 ``suggest_stop_gap_minutes``，只建議、不自動套用。"""
    gap, every = float(stop_gap_minutes), float(sample_seconds) / 60
    suggest = suggest_stop_gap_minutes(sample_seconds)
    name = f"「{line_name}」" if line_name else "這條線"
    where = _SOURCE_ZH.get(str(source))
    if short:
        return (f"{name}停機門檻 {gap:g} 分鐘（{where or '目前設定'}）不大於取樣間隔 {every:g} 分鐘，無法評分（不是停機）。"
                f"請改這條線的停機門檻，建議 {suggest} 分鐘（只建議、不自動套用）。")
    if source == "line":
        head = (f"{name}的停機門檻（本線設定 {gap:g} 分鐘）不大於這份資料的取樣間隔（{every:g} 分鐘），"
                "每一筆都會被當成停機、無法評分（並不是真的停機）。請把這條線的停機門檻調大")
    elif source == "global":
        head = (f"{name}目前用全系統預設的停機門檻 {gap:g} 分鐘，不大於這份資料的取樣間隔（{every:g} 分鐘）："
                "每一筆都會被當成停機、無法評分（並不是真的停機）。請為這條線另外設定停機門檻")
    else:
        head = (f"停機門檻（{gap:g} 分鐘）不大於這份資料的取樣間隔（{every:g} 分鐘），"
                "每一筆都會被當成停機、無法評分（並不是真的停機）。請到「監控設定 → 判斷規則設定 → 各產線的停機門檻」"
                "為這條線設定停機門檻")
    return (head + f"，建議 {suggest} 分鐘（取樣間隔的 4 倍）。這只是建議，系統不會自動套用，請依現場停機紀錄決定。"
            "只會改這條線，其他產線不受影響。")


def segment_ids(frame: pd.DataFrame, *, stop_gap_minutes: float, sample_seconds: float | None = None,
                applicable: np.ndarray | None = None, codes: np.ndarray | None = None) -> np.ndarray:
    """每列的段號（int；0,1,2…）。``applicable``（bool）為 False 的列設為 -1（不適用此模型，例如其他產品）。

    ``applicable`` 從 True 變 False、或從 False 變 True 的位置，也是分段點。``codes`` 可傳入已算好的 segment_starts。
    """
    if codes is None:
        codes = segment_starts(frame, stop_gap_minutes=stop_gap_minutes, sample_seconds=sample_seconds)
    starts = np.asarray(codes) > 0
    if applicable is not None:
        ok = np.asarray(applicable, dtype=bool)
        if ok.shape != starts.shape:
            raise ValueError("applicable must label every row")
        starts = starts.copy()
        starts[1:] |= ok[1:] != ok[:-1]
    ids = np.cumsum(starts) - 1
    if applicable is not None:
        ids[~ok] = -1
    return ids.astype(int)


def replay_from_dataset(name: str, **build_kwargs) -> tuple[FrameSource, "GroundTruth"]:  # noqa: F821
    """便利：用 registry 建公開資料集 → FrameSource（線上模擬重放源）+ 其 GroundTruth（demo 標記用）。

    回傳 GroundTruth 供 UI 標示「哪段是 golden、哪段是已知 drift」以對照健康指標時間線。
    """
    from ..adapters import registry
    from ..interface import Y_VALUE, Y_TIMESTAMP

    ds, gt = registry.build(name, **build_kwargs)
    has_y = Y_VALUE in ds.frame.columns
    src = FrameSource(
        ds.frame,
        gt.x_columns,
        y_value=Y_VALUE if has_y else None,
        y_timestamp=Y_TIMESTAMP if Y_TIMESTAMP in ds.frame.columns else None,
    )
    return src, gt


class PISource:
    """PI Historian 資料源（**stub，NOT VERIFIED**）——現場填實並實測（docs/plans/deployment_plan.md §4 D2）。

    本環境無 PI Server/SDK/憑證/真實 tag，無法執行或測試。協定隔離使未驗證表面僅限本類。
    現場整合 checklist（須逐項填實＋實測）：
      - SDK 選型：PI Web API（REST）vs AF SDK（.NET）。
      - X 取 **interpolated**（固定網格對齊偵測器等間隔假設）；Y 取 **recorded/actual**（真實 lab 值，不內插）。
      - 延遲 Y / backfill：被動 Y 鏈須回看 lookback 窗重查新落地的 Y，用 Y_TIMESTAMP 對齊對應 X 時刻。
      - 時區/UTC 一致；PI point quality/substituted 旗標 → 映射 L1 資料效度閘（非正常值不可餵入）。
      - tag→x_column 映射（per-product 設定檔）；認證（Kerberos/basic）；取樣率與 takt/10 節拍一致。
    """

    def __init__(self, *args, **kwargs):  # pragma: no cover - stub
        raise NotImplementedError(
            "PISource 為 stub（NOT VERIFIED）：請依 docstring checklist 在現場填實 PI 介接並實測；"
            "本機線上模擬請改用 FrameSource/replay_from_dataset（公開資料集）。"
        )
