"""G2 線上評分 runner：``poll_once()`` 純函式 + 狀態持久化 + persistence_k 接線。

D2 決策（docs/plans/deployment_plan.md §4）：純函式 + 外部排程器驅動（確定性可測；Windows 排程器/cron/服務皆可），
非常駐 daemon。狀態（游標、連續告警數）持久化 JSON → 重啟安全（resume-safe）。

線上語義：每次 poll 處理自上次游標以來「已到齊」的新完整窗（非重疊滑窗），更新連續告警計數；
連續 ``persistence_k`` 窗告警才升為 persisted_alarm（濾單窗毛刺，config.drift_persistence_k 接線）。
告警判決收口於 ``HealthIndex.alarm()``（is_alarm ∨ fwer_alarm 聯集；粗融合漏的由 AC-6 校準偵測器補）。
"""

from __future__ import annotations

import json
import hashlib
import os
import tempfile
import warnings
from dataclasses import asdict, dataclass, field

import numpy as np

from .bundle import ModelBundle
from .sources import DataSource


@dataclass
class RunnerState:
    """跨 poll 持久化的最小狀態（重啟安全）。"""

    cursor: int = 0  # 下一個尚未處理的列索引
    consecutive_alarm: int = 0  # 連續告警窗數（persistence 用）
    identity: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @staticmethod
    def from_json(s: str) -> "RunnerState":
        d = json.loads(s)
        return RunnerState(cursor=int(d.get("cursor", 0)), consecutive_alarm=int(d.get("consecutive_alarm", 0)),
                           identity=d.get("identity"))


@dataclass
class WindowScore:
    """單一評分窗的結果（時間線一格）。"""

    start: int
    end: int
    health_index: float | None
    subscores: dict[str, float]
    hard_gates: dict[str, bool]
    raw_alarm: bool | None  # None = unavailable, not healthy.
    persisted_alarm: bool  # 連續 persistence_k 窗皆 raw_alarm
    consecutive: int  # 截至本窗的連續告警數
    fwer: dict[str, float] | None = None  # 各層 p-value（compute_fwer 時）
    status: str = "evaluated"
    reasons: list[str] = field(default_factory=list)
    model_version: str | None = None


def poll_once(
    bundle: ModelBundle,
    source: DataSource,
    state: RunnerState,
    *,
    window: int | None = None,
    step: int | None = None,
    persistence_k: int | None = None,
    compute_fwer: bool | None = None,
    max_windows_per_poll: int | None = None,
    segments: np.ndarray | None = None,
) -> tuple[list[WindowScore], RunnerState]:
    """處理自 ``state.cursor`` 起所有已到齊的完整窗，回傳 (新窗結果, 新狀態)。

    Args:
        bundle: 已載入並驗證的模型 bundle。
        source: 資料源（只需 DataSource 協定）。
        window: 評分窗長（None→bundle.window，舊模型缺省才用 config.drift_window）。
        step: 窗推進步長（None→window，即非重疊）。
        persistence_k: 連續幾窗告警才 persisted（None→config.drift_persistence_k）。
        compute_fwer: 是否算 AC-6 FWER（None→模型保存的策略）。
        max_windows_per_poll: 單次最多評分幾窗；未處理窗保留給下次，不跳過。
        segments: 每列一個段號（``sources.segment_ids``；-1＝不適用此模型，例如其他產品）。2026-10 P0-8：
            窗跨段或含不適用列 → 不評分、標 ``not_applicable``、連續計數歸零；新段的第一窗計數先歸零
            （換產品、停機後不繼承前段計數）。None＝不分段（舊行為；identity 與改前相同）。

    Returns:
        (該次新增的 WindowScore 串, 更新後 RunnerState)。冪等於游標：重入只處理新窗。
    """
    cfg = bundle.config
    w = window if window is not None else (getattr(bundle, "window", None) or cfg.drift_window)
    st = step if step is not None else w
    pk = resolve_persistence_k(bundle, persistence_k)
    for key, value in (("window", w), ("step", st), ("persistence_k", pk)):
        if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value <= 0:
            raise ValueError(f"{key} must be a positive integer")
    if max_windows_per_poll is not None and (isinstance(max_windows_per_poll, bool)
            or not isinstance(max_windows_per_poll, int) or max_windows_per_poll < 1):
        raise ValueError("max_windows_per_poll must be a positive integer")
    if tuple(source.x_columns) != tuple(bundle.x_columns):
        raise ValueError("source x_columns must match model column names and order")
    if state.cursor < 0 or state.consecutive_alarm < 0:
        raise ValueError("runner state cursor/consecutive must be nonnegative")
    compute_fwer = getattr(bundle, "compute_fwer", True) if compute_fwer is None else compute_fwer
    seg = None
    if segments is not None:
        seg = np.asarray(segments)
        if seg.ndim != 1 or len(seg) < len(source):
            raise ValueError("segments must label every source row")
    parts = [bundle.product, bundle.created_at, bundle.x_columns,
             getattr(bundle, "model_id", None), vars(cfg), getattr(source, "source_id", None),
             getattr(bundle, "fingerprint_hi", None), w, st, pk, compute_fwer]
    if seg is not None:
        parts.append("segments-v1")  # 只在分段時加：不傳 segments 的既有狀態檔 identity 不變
    identity = hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()
    if state.identity is not None and state.identity != identity:
        raise ValueError("runner identity changed: model or scoring settings differ; start a new replay")
    hi = bundle.health
    n = len(source)
    cur = state.cursor
    cons = state.consecutive_alarm
    out: list[WindowScore] = []
    while cur + w <= n:
        if max_windows_per_poll is not None and len(out) >= max_windows_per_poll:
            break  # Bound each call without skipping a single complete window.
        X = source.x_slice(cur, cur + w)
        if X.shape != (w, len(bundle.x_columns)):
            raise ValueError("source returned an incomplete or malformed window")
        if st > w:
            cons = 0  # A sampled gap is not consecutive evidence.
        if seg is not None:
            ids = seg[cur:cur + w]
            if ids.min() < 0 or ids.min() != ids.max():
                cons = 0  # 跨換線／停機或摻到其他產品：不評分，也不算持續證據
                why = "different_product" if (ids < 0).any() else "segment_boundary"
                out.append(WindowScore(cur, cur + w, None, {}, {}, None, False, 0, status="not_applicable",
                                       reasons=[why], model_version=bundle.created_at))
                cur += st
                continue
            if cur > 0 and seg[cur - 1] != ids[0]:
                cons = 0  # 新段第一窗：不繼承前段計數
        # 單次掃描評分（hi.score）：一次算齊 subscores/health/hard_gates/alarm(+fwer)，避免逐窗 3–4× 重算
        # 昂貴 L4（高維資料集逐窗評分的主瓶頸；alarm 收口於 hi.score 內，等價 is_alarm ∨ fwer_alarm）。
        reason = None
        r = None
        if not np.isfinite(X).all():
            reason = "nonfinite_input"
        else:
            try:
                r = hi.score(X, compute_fwer=compute_fwer)
                if not np.isfinite(r["health_index"]) or not all(np.isfinite(v) for v in r["subscores"].values()):
                    reason = "nonfinite_score"
                elif compute_fwer and r["pvalues"] is None and not r["alarm"]:
                    reason = "fwer_unavailable"
            except (ValueError, RuntimeError, FloatingPointError) as exc:
                reason = f"scoring_error: {type(exc).__name__}: {exc}"
        if reason:
            cons = 0
            out.append(WindowScore(cur, cur + w, None, {}, {}, None, False, 0,
                                   status="unavailable", reasons=[reason], model_version=bundle.created_at))
            cur += st
            continue
        raw = bool(r["alarm"])
        cons = cons + 1 if raw else 0
        out.append(
            WindowScore(
                start=cur,
                end=cur + w,
                health_index=r["health_index"],
                subscores=r["subscores"],
                hard_gates=r["hard_gates"],
                raw_alarm=raw,
                persisted_alarm=cons >= pk,
                consecutive=cons,
                fwer=r["pvalues"],
                status="alarm" if cons >= pk else ("pending" if raw else "healthy"),
                reasons=([key for key, bad in r["hard_gates"].items() if bad]
                         + (["fwer_unavailable"] if compute_fwer and r["pvalues"] is None else [])),
                model_version=bundle.created_at,
            )
        )
        cur += st
    if seg is not None and out and all(s.status == "not_applicable" for s in out):
        warnings.warn(f"本次 {len(out)} 窗全部未評分（其他產品／跨換線／停機）；請確認資料與模型適用的產品。",
                      RuntimeWarning, stacklevel=2)
    # An empty initial source has no stable origin yet; bind only once evidence is consumed.
    return out, RunnerState(cursor=cur, consecutive_alarm=cons, identity=identity if out else state.identity)


def run_replay(
    bundle: ModelBundle,
    source: DataSource,
    *,
    window: int | None = None,
    step: int | None = None,
    persistence_k: int | None = None,
    compute_fwer: bool | None = None,
    segments: np.ndarray | None = None,
) -> list[WindowScore]:
    """便利：從頭重放整個 source 為一條健康指標時間線（demo「查看健康指標」用）。"""
    scores, _ = poll_once(
        bundle, source, RunnerState(),
        window=window, step=step, persistence_k=persistence_k, compute_fwer=compute_fwer, segments=segments,
    )
    return scores


def resolve_persistence_k(bundle: ModelBundle, persistence_k: int | None = None) -> int:
    """連續幾窗超標才算持續告警（poll_once 與首頁燈號共用，不另寫一套）。"""
    return persistence_k if persistence_k is not None else bundle.config.drift_persistence_k


def save_state(state: RunnerState, path: str) -> str:
    """狀態存檔（重啟安全）。"""
    atomic_json_write(json.loads(state.to_json()), path)
    return path


def load_state(path: str) -> RunnerState:
    """狀態載入；檔不存在回初始狀態（首次啟動）。"""
    try:
        with open(path, encoding="utf-8") as f:
            return RunnerState.from_json(f.read())
    except FileNotFoundError:
        return RunnerState()


def atomic_json_write(data, path: str) -> None:
    """Single-writer checkpoint: incomplete writes never replace the previous file."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def replay_to_file(bundle: ModelBundle, source: DataSource, path: str, **settings) -> dict:
    """Atomic score+cursor checkpoint for append-only historical replay (single writer).

    Rechecks consumed X before resuming; correction/replacement requires a new
    replay file. This is an offline O(N) integrity check, not a PI polling budget.
    """
    try:
        with open(path, encoding="utf-8") as stream:
            record = json.load(stream)
    except FileNotFoundError:
        record = {"state": asdict(RunnerState()), "scores": [], "source_prefix": None, "prefix_rows": 0}
    prefix_rows = record["prefix_rows"]
    def digest(end):
        block = np.ascontiguousarray(source.x_slice(0, end), dtype=float)
        # FrameSource metadata (times, Y arrival, etc.) also belongs to replay identity.
        if hasattr(source, "frame"):
            import pandas as pd
            raw = pd.util.hash_pandas_object(source.frame.iloc[:end], index=False).to_numpy().tobytes()
        else:
            raw = block.tobytes()
        return hashlib.sha256(raw).hexdigest()
    if len(source) < prefix_rows or (record["source_prefix"] is not None and digest(prefix_rows) != record["source_prefix"]):
        raise ValueError("replay source history changed; use a new replay file")
    state = RunnerState.from_json(json.dumps(record["state"]))
    scores, state = poll_once(bundle, source, state, **settings)
    record["scores"].extend(asdict(s) for s in scores)
    record["state"] = asdict(state)
    record["prefix_rows"] = max((s["end"] for s in record["scores"]), default=0)
    record["source_prefix"] = digest(record["prefix_rows"])
    record["model_version"] = bundle.created_at
    record["mode"] = "historical_replay"
    record["episodes"] = alarm_episodes(record["scores"])
    atomic_json_write(record, path)
    return record


def alarm_episodes(scores: list[dict]) -> list[dict]:
    """Signal lifecycle is separate from an engineer's ACK/closed incident state.

    口徑註明（P1-2，監控設計 §7.1）：本函式遇到無法判讀（unavailable）或不評分（not_applicable）的窗就結束期間
    （標 ``interrupted``），供 ``replay_to_file`` 的回播紀錄用，行為不改。待辦（開案、併案）用的是
    ``episodes.incident_episodes``：無法判讀的窗**不結束**期間（一格壞值不把一段持續異常拆成兩件），只有正常窗
    （解除）或真實的分段（換產品、停機、不適用列）才結束。兩者數字可能不同，比對時請留意。
    """
    episodes = []
    current = None
    candidate_start = None
    for score in scores:
        if score["raw_alarm"]:
            if candidate_start is None:
                candidate_start = score["start"]
            if score["persisted_alarm"] and current is None:
                current = {"start": candidate_start, "confirmed_at": score["end"],
                           "last_seen": score["end"], "cleared_at": None,
                           "status": "active", "model_version": score.get("model_version")}
                episodes.append(current)
            if current is not None:
                current["last_seen"] = score["end"]
        else:
            candidate_start = None
            if current is not None:
                # 資料無效或換產品／停機（not_applicable）都不等於異常已解除
                current["status"] = ("interrupted" if score.get("status") in ("unavailable", "not_applicable")
                                     else "cleared")
                if current["status"] == "cleared":
                    current["cleared_at"] = score["end"]
                current = None
    return episodes
