"""自動監控（P1-1；監控設計 §6、§7.4，批次 3：static 與 workspace 模式）：沒人開網頁也會評分、開待辦。

由 Windows 工作排程器每隔幾分鐘叫一次 ``python -m health_index.deploy.monitor run-once``（或開一個視窗跑 ``loop``）。
每一輪：取單一實例鎖（拿不到＝另一個監控正在跑 → exit 3、不寫任何東西）→ 讀登錄與判斷規則（讀不到 → 整輪不評任何
線、exit 2，不改用預設值）→ 逐條線：決定 epoch → 評分（存進 ``catalog.sqlite3`` 的監控表）→ 同步待辦（冪等，
``IncidentStore.upsert_episode``）→ 寫線狀態。

模式（本批）：
- **static**：沒綁資料來源、有現役模型（目前的示範線）。每個 epoch 用 ``demo.score_timeline``（與異常證據頁同一函式、
  同一條線的停機門檻）評一次整份資料，之後同一 epoch 只讀已存分數。現役模型是「啟用為現役（效能未驗證）」
  （P1-M4b，使用者裁決 Q-M1 (b)）時照常評分、開待辦，每件待辦標「效能未驗證」。
- **workspace**：資料管理「套用」的線（D6）。讀封存的驗證報告結果（不重算），依報告開正式待辦，標
  「離線回播・效能未驗證」（回退到原登錄版本快照則標「原登錄版本快照・離線回播」）。
- **收資料**（批次 5，P1-4 檔案部分）：綁了資料來源的線，每輪先向來源收新資料（``ingest.SourceCatalog.ingest_once``，
  一律不在同一輪重試；失敗＝該線本輪失敗、結束碼 1，其他線照常）。沒有現役模型的線**只收資料**：線狀態寫明
  「不評分、不開待辦」、燈號灰色，不是綠燈也不是「正常」（M24）。有現役模型或套用版本的線照原本的方式評分；用
  現役模型評這些新資料（stream 模式）在批次 6。

epoch（§6.4）：評分設定（模式、模型、資料、停機門檻、使用版本）任何一項改變＝新 epoch。依主代理裁定與
lifecycle §6.3.1-4：改門檻／換模型後**已判過的資料維持原判、不回溯開案**——新 epoch 重新評分同一段資料時，持續異常
只併入既有待辦（新證據、嚴重度只升不降），沒有對應舊待辦的不開新案（線狀態寫明幾段）；第一次接手（first）時
補評的舊資料照開待辦，每件標「補評歷史資料」（使用者裁決 Q-M2）。static 模式每個 epoch 整段重算，所以「第一窗的
持續告警判定＝新設定整段重算的結果」自然成立（stream 模式的「從游標往前 k−1 窗重算計數」在批次 6）。

並發（§8）：``DATA_DIR/monitor.lock``（非阻塞）保證同一時間只有一個監控；監控表在 ``legacy_write_guard``／
``head_write_guard``（持有 catalog 的 ``BEGIN IMMEDIATE``）之外才寫；待辦寫入在事件檔鎖內。``run_once`` 不切換
工作目錄、不 import frontend（呼叫端行程不受污染）；``main()`` 才 chdir 到專案資料夾（TEP 用相對路徑）並設定
輪替紀錄檔 ``DATA_DIR/logs/monitor.log``（5 MB × 3）。

確定性、無 LLM（Rule 5）；不碰偵測數學。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import logging
import logging.handlers
import os
import socket
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from . import activation, demo, policy, storage
from .assets import AssetStore, RegistryUnreadable
from .data_workspace import interrupted_alarms
from .episodes import data_until, direction_of, incident_episodes, timeline_points, to_utc
from .events import IncidentStore, severity_of
from .filelock import LockBusy, file_lock
from .ingest import SourceCatalog, SourceError, collect_text
from .replay_workspace import ReplayWorkspace, evidence_label

LOCK_NAME = storage.MONITOR_LOCK  # file_lock 鎖的是 DATA_DIR/monitor.lock（備份等工具也試拿同一把）
LOG_FILE = os.path.join("logs", "monitor.log")
STALL_FACTOR = 3                 # 暫定：超過 3 倍監控間隔沒有完成一輪＝可能已停擺（§9.6）
LONG_RUN_FACTOR = 2              # 暫定：一輪跑超過 2 倍間隔＝執行太久（黃字）
LOOKBACK = timedelta(days=30)    # §7.1：回看範圍以資料時間計
KEEP_RUNS = 4032                 # 暫定：執行紀錄只留最近這麼多輪（每 5 分鐘一輪約 14 天；Rule 6，紀錄檔另有輪替）
SEGMENT_RULE = "stop_gap_v1"
EXIT_OK, EXIT_LINE_FAILED, EXIT_CANNOT_START, EXIT_BUSY = 0, 1, 2, 3
NO_CREATED_AT = "這條線的登錄紀錄缺少建立時間，無法安全記錄進度，自動監控略過它。"
NO_MODEL = "這條線還沒有現役模型（或只有待啟用版本），自動監控不評分、也不開待辦。"
COLLECT_ONLY = "這條線還沒有現役模型（或只有待啟用版本），自動監控只收資料：不評分、也不開待辦。"
NOT_SCORED_YET = ("這條線綁了即時資料來源，自動監控會收新資料；用現役模型評這些新資料（即時評分）在下一個版本提供，"
                  "目前燈號與待辦仍依原本的方式（{how}）。")
_FATAL_STORAGE = ("registry_corrupt", "registry_missing", "registry_replaced")
UNEXPECTED = "unexpected"        # 逐線隔離以外的程式錯誤：該輪記為失敗（不留成「執行中」），首頁紅字附紀錄檔
_MODE_ZH = {"static": "固定資料回播", "workspace": "資料管理套用的版本"}

log = logging.getLogger("health_index.monitor")

_DDL = """
CREATE TABLE IF NOT EXISTS monitor_lines (line_key TEXT PRIMARY KEY, version INTEGER NOT NULL, body TEXT NOT NULL,
                                          updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monitor_epochs(id TEXT PRIMARY KEY, line_key TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monitor_state (epoch_id TEXT PRIMARY KEY, version INTEGER NOT NULL, runner TEXT NOT NULL,
                                          carry TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monitor_scores(epoch_id TEXT NOT NULL, start_row INTEGER NOT NULL, body TEXT NOT NULL,
                                          PRIMARY KEY(epoch_id, start_row));
CREATE TABLE IF NOT EXISTS monitor_runs  (id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, ok INTEGER,
                                          body TEXT NOT NULL);
"""


class MonitorBusy(ValueError):
    """同一個 epoch 有另一個寫入者剛更新過（樂觀檢查不符）：這條線本輪略過，下一輪再算。"""


@dataclass
class RunReport:
    """一輪的結果。``exit_code``：0 全部成功；1 有線失敗；2 本輪無法開始；3 另一個監控正在執行。"""

    run_id: str | None
    exit_code: int
    status: str                       # done | failed | busy
    started_at: str | None = None
    finished_at: str | None = None
    fatal: dict | None = None         # {code, message}
    lines: dict = field(default_factory=dict)   # line_key（或缺建立時間時的代號）→ 這條線本輪摘要
    message: str = ""


# ---------------------------------------------------------------- 身分與小工具

def line_key(ref: dict | None) -> str:
    """監控表的線鍵（§3.1）：``代號@建立時間``。**只准由這裡產生**（S1 掃描）；缺建立時間 → ValueError（不退回只用代號，
    刪掉重建同名的線才不會接到舊進度）。"""
    if not ref or not ref.get("created_at"):
        raise ValueError(NO_CREATED_AT)
    return f"{ref['id']}@{ref['created_at']}"


def _ts(now: Any = None) -> str:
    if now is None:
        return datetime.now().astimezone().isoformat(timespec="seconds")
    if isinstance(now, datetime):
        return (now if now.tzinfo else now.astimezone()).isoformat(timespec="seconds")
    return str(now)


def _dt(value: Any) -> datetime | None:
    try:
        return to_utc(value)
    except (TypeError, ValueError):
        return None


def _short(value: Any) -> str:
    """畫面與歷程的牆鐘時間短寫法（本機時區）。"""
    dt = _dt(value)
    return dt.astimezone().strftime("%m/%d %H:%M") if dt is not None else str(value or "未記錄")


def _digest(parts: list) -> str:
    return hashlib.sha256(json.dumps(parts, default=str, ensure_ascii=False).encode()).hexdigest()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)


def _lock_path(data_dir: Any) -> str:
    return os.path.join(str(data_dir), LOCK_NAME)


def log_path(data_dir: Any) -> str:
    return os.path.join(str(data_dir), LOG_FILE)


@contextmanager
def _db(data_dir: Any) -> Iterator[sqlite3.Connection]:
    """可寫連線（建表）。只在持有 monitor.lock 時用；網頁讀狀態走 ``_ro``。"""
    con = sqlite3.connect(Path(data_dir) / "catalog.sqlite3", timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            con.executescript(_DDL)
        yield con
    finally:
        con.close()


@contextmanager
def _ro(data_dir: Any) -> Iterator[sqlite3.Connection | None]:
    """唯讀連線（不建檔、不建表）；資料庫或監控表不存在 → None。"""
    db = Path(data_dir) / "catalog.sqlite3"
    if not db.is_file():
        yield None
        return
    con = sqlite3.connect("file:" + quote(db.resolve().as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        found = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitor_runs'").fetchone()
        yield con if found else None
    finally:
        con.close()


# ---------------------------------------------------------------- 監控表讀寫

def _line_row(con, key: str) -> tuple[int, dict, str] | None:
    r = con.execute("SELECT version, body, updated_at FROM monitor_lines WHERE line_key=?", (key,)).fetchone()
    return None if r is None else (int(r["version"]), json.loads(r["body"]), r["updated_at"])


def _write_line(con, key: str, body: dict, at: str, *, touch: bool = True) -> None:
    """線狀態（覆寫）；touch=False＝保留上次處理時間（預算不夠沒輪到的線，下一輪仍優先；從沒處理過的記空字串）。"""
    old = _line_row(con, key)
    version = (old[0] + 1) if old else 1
    updated = at if touch else (old[2] if old else "")
    with con:
        con.execute("INSERT OR REPLACE INTO monitor_lines VALUES (?,?,?,?)", (key, version, _json(body), updated))


def _epochs(con, key: str) -> list[dict]:
    rows = con.execute("SELECT body FROM monitor_epochs WHERE line_key=?", (key,)).fetchall()
    return sorted((json.loads(r["body"]) for r in rows), key=lambda e: int(e.get("seq", 0)))


def _state(con, epoch_id: str) -> tuple[int, dict]:
    r = con.execute("SELECT version, carry FROM monitor_state WHERE epoch_id=?", (epoch_id,)).fetchone()
    return (0, {}) if r is None else (int(r["version"]), json.loads(r["carry"]))


def _put_state(con, epoch_id: str, version: int, carry: dict, scores: list[tuple[int, dict]] | None = None) -> int:
    """一筆交易寫入分數＋狀態；``version`` 必須等於讀到的值（樂觀檢查），不符 → MonitorBusy、什麼都不寫。"""
    with con:
        cur, _ = _state(con, epoch_id)
        if cur != version:
            raise MonitorBusy("另一個程式剛更新這條線的監控進度，本輪略過，下一輪再算。")
        for start_row, body in scores or []:
            con.execute("INSERT OR REPLACE INTO monitor_scores VALUES (?,?,?)", (epoch_id, int(start_row), _json(body)))
        con.execute("INSERT OR REPLACE INTO monitor_state VALUES (?,?,?,?)", (epoch_id, version + 1, "{}", _json(carry)))
    return version + 1


def _scores(con, epoch_id: str) -> list[dict]:
    rows = con.execute("SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row", (epoch_id,)).fetchall()
    return [json.loads(r["body"]) for r in rows]


# ---------------------------------------------------------------- epoch

_OPENED_TAIL = "：這段在變更前沒有對應的待辦，用新設定判出持續異常後開立此案"


def _epoch_note(reason: str, changes: list[dict], at: str, *, opening: bool = False) -> str | None:
    """新 epoch 的白話說明（寫進線狀態與之後開出／併入的待辦歷程；stopgap §8.1-3）。

    ``opening``＝寫在這個 epoch **新開**的待辦第一筆歷程（P1-M3 主代理修正，程式審查 minor）：新開的案本身就是改設定
    後才開的，不能寫「不回溯開新案／併入原待辦，不另開」——只說變了什麼，以及為什麼開這件。"""
    texts = []
    for ch in changes:
        if ch["item"] == "stop_gap_minutes":
            when = _short(ch.get("updated_at") or at)
            src = {"line": "本線設定", "global": "全系統預設"}.get(str(ch.get("to_source")), "")
            texts.append(f"本線停機門檻於 {when} 由 {float(ch['from']):g} 改為 {float(ch['to']):g} 分鐘"
                         + (f"（{src}）" if src else "")
                         + ("" if opening else "：已用新門檻重新評分；改門檻前已判過的時段維持原待辦，不回溯開新案"))
        elif ch["item"] == "model":
            texts.append(f"{_short(at)} 起改用 {ch['to']} 評分（原 {ch['from']}）"
                         + ("" if opening else "：同一段資料若仍異常，併入原待辦，不另開"))
        elif ch["item"] == "binding":
            texts.append(f"{_short(at)} 起改用資料管理的使用版本 r{ch['to']}（原 {ch['from']}）")
        elif ch["item"] == "mode":
            texts.append(f"{_short(at)} 起評分方式改為「{_MODE_ZH.get(ch['to'], ch['to'])}」")
        elif ch["item"] == "dataset":
            texts.append(f"{_short(at)} 起改評資料「{ch['to']}」（原「{ch['from']}」）")
    if reason == "first" or not texts:
        return None
    return "；".join(texts) + (_OPENED_TAIL if opening else "")


def _changes(old: dict, new: dict) -> list[dict]:
    out = []
    if old.get("mode") != new.get("mode"):
        out.append({"item": "mode", "from": old.get("mode"), "to": new.get("mode")})
    if (old.get("model") or {}).get("id") != (new.get("model") or {}).get("id") and new.get("model"):
        out.append({"item": "model", "from": (old.get("model") or {}).get("label") or "（無）",
                    "to": new["model"].get("label")})
    if old.get("dataset") != new.get("dataset") and new.get("dataset"):
        out.append({"item": "dataset", "from": old.get("dataset"), "to": new.get("dataset")})
    ow, nw = old.get("workspace") or {}, new.get("workspace") or {}
    if nw and ow.get("binding_id") != nw.get("binding_id"):
        out.append({"item": "binding", "from": f"r{ow['revision']}" if ow else "原登錄版本", "to": nw.get("revision")})
    os_, ns = old.get("settings") or {}, new.get("settings") or {}
    if new.get("mode") == "static" and old.get("mode") == "static" and \
            float(os_.get("stop_gap_minutes", 0)) != float(ns.get("stop_gap_minutes", 0)):
        out.append({"item": "stop_gap_minutes", "from": os_.get("stop_gap_minutes"), "to": ns.get("stop_gap_minutes"),
                    "from_source": os_.get("stop_gap_source"), "to_source": ns.get("stop_gap_source"),
                    "updated_at": ns.get("stop_gap_updated_at")})
    return out


def _reason(changes: list[dict]) -> str:
    items = {c["item"] for c in changes}
    for item, reason in (("mode", "mode_changed"), ("binding", "binding_changed"), ("model", "model_changed")):
        if item in items:
            return reason
    return "settings_changed"


def resolve_epoch(con, key: str, digest: str, body: dict, now: str) -> dict:
    """§6.4：digest 相同 → 沿用目前 epoch；不同或沒有 → 新 epoch（寫一次不改），記變了哪一項與白話說明。
    epoch 記這條線當時的停機門檻、來源與設定版本（``policy_version`` 只記錄、不進 digest）。"""
    epochs = _epochs(con, key)
    cur = epochs[-1] if epochs else None
    if cur is not None and cur.get("settings_digest") == digest:
        return cur
    changes = _changes(cur, body) if cur is not None else []
    reason = "first" if cur is None else _reason(changes)
    ep = {**body, "id": uuid4().hex, "line_key": key, "settings_digest": digest, "seq": len(epochs) + 1,
          "started_at": now, "reason": reason, "previous_epoch_id": (cur or {}).get("id"), "changes": changes,
          "start_row": 0}
    ep["note"] = _epoch_note(reason, changes, now)
    with con:
        con.execute("INSERT INTO monitor_epochs VALUES (?,?,?)", (ep["id"], key, _json(ep)))
    return ep


# ---------------------------------------------------------------- 一輪

@dataclass
class _Ctx:
    models_dir: str
    data_dir: str
    registry: str
    incidents: str
    now: str
    run_id: str
    pstate: dict
    st: Any
    ws: ReplayWorkspace
    store: AssetStore
    con: sqlite3.Connection
    interactive: bool = False
    sources: SourceCatalog | None = None


def run_once(models_dir: Any, data_dir: Any, *, now: Any = None, only: str | None = None,
             max_windows_per_line: int = 120, fetch: Any = None, environ: Any = None, budget_s: float | None = None,
             interactive: bool = False) -> RunReport:
    """跑一輪（全部依賴可注入；不 chdir、不 import frontend）。``only``＝只處理這條線（網頁「立即檢查這條線」）。

    ``max_windows_per_line``／``fetch``／``environ`` 給 stream 模式（批次 5–7）；本批的 static 與 workspace 模式不用。
    ``budget_s``＝本輪時間預算（None＝監控間隔 × 0.5；interactive 不設預算）：超過後其餘的線本輪不處理，下一輪優先。"""
    models_dir, data_dir = str(models_dir), str(data_dir)
    lock = file_lock(_lock_path(data_dir), blocking=False)
    try:
        lock.__enter__()
    except LockBusy:
        return RunReport(None, EXIT_BUSY, "busy", message="另一個自動監控正在執行，這次沒有做任何事（等它跑完即可）。")
    try:
        return _run_locked(models_dir, data_dir, now=now, only=only, budget_s=budget_s, interactive=interactive)
    finally:
        lock.__exit__(None, None, None)


def _run_locked(models_dir: str, data_dir: str, *, now: Any, only: str | None, budget_s: float | None,
                interactive: bool) -> RunReport:
    t0 = time.monotonic()
    started = _ts(now)
    run_id = uuid4().hex
    ws = ReplayWorkspace(data_dir)  # 建立工作區標準表（與網頁同一份 catalog.sqlite3）
    with _db(data_dir) as con:
        for r in con.execute("SELECT id, body FROM monitor_runs WHERE ok IS NULL AND finished_at IS NULL").fetchall():
            body = json.loads(r["body"])  # 上一輪仍是 running：程式被關掉或當機（作業系統已釋放鎖）
            body["status"] = "interrupted"
            with con:
                con.execute("UPDATE monitor_runs SET ok=0, finished_at=?, body=? WHERE id=?",
                            (body.get("started_at") or r["id"], _json(body), r["id"]))
        run = {"status": "running", "pid": os.getpid(), "host": socket.gethostname(), "started_at": started,
               "dirs": {"models": os.path.realpath(models_dir), "data": os.path.realpath(data_dir)},
               "only": only, "interactive": bool(interactive), "lines": {}, "fatal": None}
        with con:
            con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", (run_id, started, None, None, _json(run)))
        report = RunReport(run_id, EXIT_OK, "done", started_at=started)
        try:
            return _run_lines(con, report, run, t0, models_dir=models_dir, data_dir=data_dir, started=started,
                              run_id=run_id, ws=ws, only=only, budget_s=budget_s, interactive=interactive)
        except Exception as exc:  # noqa: BLE001 —— 逐線隔離以外的錯誤：這一輪記為失敗，不能留成「執行中」（Rule 12）
            log.exception("自動監控本輪意外中止")
            fatal = {"code": UNEXPECTED,
                     "message": f"程式發生沒有預期的錯誤（{type(exc).__name__}：{exc}），本輪中止。完整原因見紀錄檔："
                                f"{log_path(data_dir)}"}
            return _finish(con, report, run, t0, fatal=fatal)


def _run_lines(con, report: RunReport, run: dict, t0: float, *, models_dir: str, data_dir: str, started: str,
               run_id: str, ws: ReplayWorkspace, only: str | None, budget_s: float | None,
               interactive: bool) -> RunReport:
    """已寫入「執行中」紀錄之後的一輪本體（讀登錄與設定 → 逐線處理）；任何未預期的錯誤由呼叫端記為失敗。"""
    registry = os.path.join(models_dir, "registry.json")
    fatal = None
    try:
        store = AssetStore(registry)
        processes = store.list_processes()
        pstate = policy.read(data_dir)
        st = storage.inspect(storage.context(models_dir, data_dir))
        bad = [i for i in st.issues if i.code in _FATAL_STORAGE]
        if bad:
            fatal = {"code": bad[0].code, "message": f"{bad[0].title}（{bad[0].detail}）"}
    except RegistryUnreadable as exc:
        fatal = {"code": "registry_unreadable", "message": str(exc)}
    except policy.PolicyUnreadable as exc:
        fatal = {"code": "policy_unreadable", "message": str(exc)}
    if fatal is not None:
        log.error("自動監控本輪無法開始：%s", fatal["message"])
        return _finish(con, report, run, t0, fatal=fatal)
    interval = float(pstate["values"]["monitor_interval_minutes"]["value"])
    budget = budget_s if budget_s is not None else (None if interactive else interval * 60 * 0.5)
    c = _Ctx(models_dir, data_dir, registry, os.path.join(models_dir, "incidents.json"), started, run_id, pstate,
             st, ws, store, con, interactive, SourceCatalog(data_dir))
    todo = [p for p in processes if only is None or p["id"] == only]
    if only is not None and not todo:
        report.lines[only] = {"ok": False, "failed": True, "message": f"找不到這條線（{only}），可能已刪除。"}
    order = []
    for p in todo:
        ref = policy.line_ref(p)
        row = _line_row(con, line_key(ref)) if ref and ref.get("created_at") else None
        order.append((row[2] if row else "", p))
    order.sort(key=lambda x: x[0])  # 上次處理最早的先做（新線最先）：不會每輪都是第一條線吃掉預算
    done_any = False
    for _, p in order:
        if budget is not None and done_any and time.monotonic() - t0 > budget:
            _defer(c, p, report)
            continue
        done_any = True
        _process_line_safe(c, p, report)
    return _finish(con, report, run, t0)


def _finish(con, report: RunReport, run: dict, t0: float, *, fatal: dict | None = None) -> RunReport:
    report.finished_at = _ts()
    failed = fatal is not None or any(v.get("failed") for v in report.lines.values())
    report.exit_code = EXIT_CANNOT_START if fatal else (EXIT_LINE_FAILED if failed else EXIT_OK)
    report.status = "failed" if fatal else "done"
    report.fatal = fatal
    run.update(status=report.status, fatal=fatal, lines=report.lines, finished_at=report.finished_at,
               elapsed_s=round(time.monotonic() - t0, 2), exit_code=report.exit_code)
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?, ok=?, body=? WHERE id=?",
                    (report.finished_at, 0 if failed else 1, _json(run), report.run_id))
        # 執行紀錄有上限（Rule 6）：每 5 分鐘一輪、一年約 10 萬筆，不能讓 catalog.sqlite3 與備份越跑越大
        con.execute("DELETE FROM monitor_runs WHERE rowid NOT IN "
                    "(SELECT rowid FROM monitor_runs ORDER BY rowid DESC LIMIT ?)", (int(KEEP_RUNS),))
    return report


def _defer(c: _Ctx, p: dict, report: RunReport) -> None:
    ref = policy.line_ref(p)
    if not ref or not ref.get("created_at"):
        return
    key = line_key(ref)
    row = _line_row(c.con, key)
    body: dict[str, Any] = dict(row[1]) if row else {"line": ref, "line_key": key}
    body["deferred"] = {"at": c.now, "message": "這次沒輪到（本輪時間預算已用完），下一輪優先處理。"}
    _write_line(c.con, key, body, c.now, touch=False)
    report.lines[key] = {"ok": True, "failed": False, "deferred": True, "message": body["deferred"]["message"]}


def _process_line_safe(c: _Ctx, p: dict, report: RunReport) -> None:
    """一條線的錯誤不影響其他線（記下原因、exit 1）；``runner identity changed`` 之類的程式錯誤也只停這條線。"""
    t0 = time.monotonic()
    ref = policy.line_ref(p)
    if not ref or not ref.get("created_at"):
        report.lines[str(p["id"])] = {"ok": True, "failed": False, "mode": None, "message": NO_CREATED_AT}
        return
    key = line_key(ref)
    try:
        summary = _process_line(c, p)
    except MonitorBusy as exc:
        summary = {"ok": True, "failed": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 —— 逐線隔離；完整原因寫進紀錄檔
        log.exception("自動監控處理 %s 失敗", key)
        message = f"這條線本輪處理失敗：{exc}"
        row = _line_row(c.con, key)
        body = dict(row[1]) if row else {"line": ref, "line_key": key}
        body["last"] = {"at": c.now, "run_id": c.run_id, "ok": False, "stage": "error", "message": message}
        body.pop("deferred", None)
        _write_line(c.con, key, body, c.now)
        summary = {"ok": False, "failed": True, "message": message}
    summary["elapsed_s"] = round(time.monotonic() - t0, 2)
    report.lines[key] = summary


def _process_line(c: _Ctx, p: dict) -> dict:
    ref = policy.line_ref(p)
    assert ref is not None
    key = line_key(ref)
    eff = policy.effective(c.pstate, "stop_gap_minutes", ref)  # 這條線的停機門檻（本輪只讀一次設定）
    if p["id"] in c.st.lines:  # P0-3：上次的使用版本在目前資料工作區找不到 → 不退回原登錄模型評分、開案
        return _line_error(c, key, ref, "config", f"這條線上次使用的版本找不到，自動監控本輪不評分：{c.st.lines[p['id']]}")
    try:
        head = c.ws.head(c.registry, p["id"])
    except ValueError as exc:  # 分岔、登錄或紀錄讀不到：不猜，不退回原登錄版本
        return _line_error(c, key, ref, "config", f"這條線的使用版本無法判斷：{exc}")
    try:
        binding = c.sources.binding_for(ref) if c.sources is not None else None
    except SourceError as exc:  # 資料來源紀錄讀不到：明講，不當成「沒綁」
        return _line_error(c, key, ref, "source", f"這條線的資料來源設定讀不到：{exc}")
    source = _collect(c, binding) if binding else None
    if head:
        out = _workspace_line(c, p, ref, key, eff, head)
        return _attach_source(c, key, source, out, how="依資料管理的檢查報告") if source else out
    model = c.store.current_model(p["id"])
    if model is None:
        if source is not None:
            return _collect_only_line(c, ref, key, source)
        body = {"line": ref, "line_key": key, "mode": "idle",
                "last": {"at": c.now, "run_id": c.run_id, "ok": True, "stage": "idle", "message": NO_MODEL}}
        _write_line(c.con, key, body, c.now)
        return {"ok": True, "failed": False, "mode": "idle", "message": NO_MODEL}
    out = _static_line(c, p, ref, key, eff, model)
    return _attach_source(c, key, source, out, how="回播建模資料") if source else out


# ---------------------------------------------------------------- 收資料（批次 5，P1-4 檔案部分）

def _collect(c: _Ctx, binding: dict) -> dict:
    """向這條線綁定的資料來源收一次新資料（§6.5-1）。自動監控一律不在同一輪重試（下一輪就是重試；§4.6）。
    回傳寫進線狀態的摘要（抓取細節只在資料流的抓取紀錄，線狀態存它的 ``ingest_run_id`` 參照；§4.2）。"""
    assert c.sources is not None
    res = c.sources.ingest_once(binding["stream_id"], now=c.now, registry_path=c.registry, retries=0, timeout_s=30)
    if res.ok:
        got = collect_text(res.new_rows, res.pending)  # 有檔還在寫或沒讀完時不寫「沒有新資料」（第二輪驗證）
        message = f"收資料：{got}；已收到 {_short(res.watermark_after) if res.watermark_after else '（尚無資料）'}"
    else:
        message = f"收資料失敗（{'暫時' if (res.error or {}).get('retryable') else '需要處理'}）：{(res.error or {}).get('message')}"
    return {"ok": res.ok, "status": res.status, "ingest_run_id": res.run_id, "at": c.now,
            "stream_id": binding["stream_id"], "binding_id": binding["id"], "binding_revision": binding["revision"],
            "spec": binding.get("spec"), "machine": binding.get("machine"), "new_rows": res.new_rows,
            "watermark": res.watermark_after, "newest_data_ts": res.newest_data_ts, "message": message,
            "error": res.error, "notices": list(res.notices), "removed_head": res.removed_head,
            "truncated": res.truncated, "corrections": {k: v for k, v in res.corrections.items() if k != "examples"},
            "late_rows": res.late_rows, "suspected_excursion": list(res.suspected_excursion),
            "invalid_text": list(res.invalid_text), "pending": res.pending, "elapsed_s": res.elapsed_s}


def _collect_only_line(c: _Ctx, ref: dict, key: str, source: dict) -> dict:
    """綁了資料來源、沒有現役模型的線（M24）：只收資料。燈號灰色、文字寫明「不評分、不開待辦」——不能看起來像在監控。"""
    ok = bool(source["ok"])
    message = COLLECT_ONLY + (f"（{source['message']}）" if ok else f"這一輪{source['message']}")
    body = {"line": ref, "line_key": key, "mode": "stream", "source": source,
            "scoring": {"state": "no_active_model", "text": "未進行——這條線還沒有現役模型，自動監控只收資料、不評分、不開待辦。"},
            "light": {"tone": "gray", "state": "collect_only", "text": "只收資料（不評分）"},
            "last": {"at": c.now, "run_id": c.run_id, "ok": ok, "stage": "collect" if ok else "source",
                     "message": message, "ingest_run_id": source["ingest_run_id"]}}
    _write_line(c.con, key, body, c.now)
    return {"ok": ok, "failed": not ok, "mode": "stream", "collect_only": True, "new_rows": source["new_rows"],
            "message": message}


def _attach_source(c: _Ctx, key: str, source: dict, out: dict, *, how: str) -> dict:
    """有現役模型或套用版本、又綁了資料來源的線：評分照原本的方式（批次 6 才用現役模型評新資料），線狀態另記收資料
    的結果；收資料失敗＝這條線本輪失敗（結束碼 1），評分結果照存。"""
    row = _line_row(c.con, key)
    if row is None:
        return out
    body = dict(row[1])
    body["source"] = source
    body["scoring"] = {"state": "not_stream_yet", "text": NOT_SCORED_YET.format(how=how)}
    last = dict(body.get("last") or {})
    last["ingest_run_id"] = source["ingest_run_id"]
    if not source["ok"]:
        last.update(ok=False, stage="source", message=f"這一輪{source['message']}" + (
            f"；評分：{last.get('message')}" if last.get("message") else ""))
    body["last"] = last
    _write_line(c.con, key, body, c.now)
    out = dict(out)
    if not source["ok"]:
        out.update(ok=False, failed=True, message=last["message"])
    out["source_ok"] = bool(source["ok"])
    return out


def _line_error(c: _Ctx, key: str, ref: dict, stage: str, message: str) -> dict:
    row = _line_row(c.con, key)
    body = dict(row[1]) if row else {"line": ref, "line_key": key}
    body["last"] = {"at": c.now, "run_id": c.run_id, "ok": False, "stage": stage, "message": message}
    body.pop("deferred", None)
    _write_line(c.con, key, body, c.now)
    return {"ok": False, "failed": True, "message": message}


def _settings(eff: dict, pstate: dict) -> dict:
    return {"stop_gap_minutes": eff["value"], "stop_gap_source": eff["source"],
            "stop_gap_updated_at": eff.get("updated_at"), "policy_version": int(pstate.get("version", 0)),
            "segment_rule": SEGMENT_RULE}


# ---------------------------------------------------------------- static 模式

def _static_line(c: _Ctx, p: dict, ref: dict, key: str, eff: dict, model: dict) -> dict:
    dataset = p["dataset"]
    path = os.path.join(c.models_dir, model["path"])
    label = f"v{model['version']}"
    digest = _digest(["static", model["id"], dataset, float(eff["value"]), SEGMENT_RULE])
    epoch = resolve_epoch(c.con, key, digest, {
        "line": ref, "mode": "static", "dataset": dataset,
        "model": {"id": model["id"], "version": model["version"], "label": label, "path": model["path"],
                  "created_at": model.get("created_at")},
        "settings": _settings(eff, c.pstate), "policy_version": int(c.pstate.get("version", 0))}, c.now)
    version, carry = _state(c.con, epoch["id"])
    new_scores = 0
    if not carry.get("scored"):
        tl = demo.score_timeline(path, dataset, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"],
                                 line_name=p.get("display_name"))
        pts = timeline_points(tl)
        tag_map = demo.tag_map_for(c.models_dir, dataset)
        for ep in incident_episodes(pts, "process"):  # 只對每個期間的最嚴重窗下鑽一次（Rule 6）；worst 是 pts 裡的同一個 dict
            w = ep["worst"]
            w["detail"] = demo.incident_detail(path, dataset, w["start"], w["end"], tag_map=tag_map)
        until_ts, until_row = data_until(pts + [{"end": tl.get("data_until_row"), "end_ts": tl.get("data_until_ts")}])
        first = next((t for t in (_dt(x.get("start_ts")) for x in pts) if t is not None), None)
        conflict = (tl.get("stop_gap_conflict") or {}).get("message")
        carry = {"scored": True, "data_until_ts": until_ts, "data_until_row": until_row,
                 "judged": {"from_ts": first.isoformat() if first else None, "until_ts": until_ts, "from_row": 0,
                            "until_row": until_row, "data_key": f"static|{dataset}",
                            "windows": _scored_windows(pts, rows=True)},
                 "window": tl.get("window"), "persistence_k": tl.get("persistence_k"),
                 "model_version": tl.get("model_version"), "stop_gap_conflict": conflict, "n_windows": len(pts)}
        version = _put_state(c.con, epoch["id"], version, carry, [(int(x["start"]), x) for x in pts])
        new_scores = len(pts)
    points = _scores(c.con, epoch["id"])
    base = {"source_mode": "static", "model_key": model["id"], "model_label": label,
            "model_version": carry.get("model_version"), "dataset": dataset, "epoch_id": epoch["id"],
            "stop_gap_minutes": eff["value"]}
    # P1-M4b（使用者裁決 Q-M1 (b)）：效能未驗證啟用的模型照常評分、開待辦，每件標「效能未驗證」；證據也記一筆
    # （一般啟用的證據內容不變，既有待辦不會因本批被當成「有變」）
    unverified = activation.is_unverified(model)
    if unverified:
        base[activation.EVIDENCE_FLAG] = True
    result = sync_incidents(c, p=p, ref=ref, key=key, epoch=epoch, points=points, carry=carry, version=version,
                            evidence=base, title_prefix=activation.PERFORMANCE_UNVERIFIED if unverified else None, eff=eff,
                            detail=lambda w: w.get("detail") or {"top_cause": "(見窗下鑽)", "top_contributors": [],
                                                                  "n_layers_consistent": 0, "direction": None})
    notices = []
    if unverified:
        notices.append(f"這條線的現役模型 {label} 是以「{activation.PERFORMANCE_UNVERIFIED}」啟用的現役模型"
                       f"（抓不抓得到偏移沒有驗證過；{model.get('activated_by') or '未記錄'} 啟用）：照常評分、開待辦，每件待辦標「"
                       f"{activation.PERFORMANCE_UNVERIFIED}」；沒有告警不代表沒有偏移。")
    if carry.get("stop_gap_conflict"):
        notices.append(carry["stop_gap_conflict"])
    return _finish_line(c, key, ref, epoch, eff, points, carry, result, mode="static", new_scores=new_scores,
                        extra={"notices": notices})


# ---------------------------------------------------------------- workspace 模式（D6）

def _workspace_detail(c: _Ctx, view: dict, pt: dict) -> dict:
    """套用線最嚴重窗的主因（§6.6）：載入該報告的模型與資料版本，跑 ``build_alarm_event``（與證據頁同一算法）；
    載入失敗 →「（見資料管理報告 …）」、嚴重度只依健康度且上限「注意」（不猜）。"""
    from .alarms import build_alarm_event
    from .runner import WindowScore
    report, binding = view["report"], view["binding"]
    role = (binding.get("evidence") or {}).get("role") or "reference"
    health = float(pt.get("health_index") or 0.0)
    fallback = {"top_cause": f"（見資料管理報告 {report.get('title') or report.get('id')}）", "top_contributors": [],
                "n_layers_consistent": 0, "direction": None, "severity": "warning" if health < 0.6 else "info"}
    try:
        artifact = report["artifacts"][role]
        model_path = str(c.ws.root / artifact["path"])
        if report.get("source_dataset"):  # 原登錄版本快照（r0）：列號是原登錄資料集的列號
            d = demo.incident_detail(model_path, report["source_dataset"], int(pt["start"]), int(pt["end"]),
                                     tag_map=demo.tag_map_for(c.models_dir, report["source_dataset"]))
            if d["top_cause"] == "(見窗下鑽)":
                return fallback
            conf = float(pt.get("confidence") or 0.0)
            return {**d, "confidence": conf, "severity": severity_of(health, conf, int(d["n_layers_consistent"]))}
        bundle = c.ws._model(artifact)
        _rec, frame = c.ws.read_snapshot(report["snapshot_id"])
        fmap = report["declaration"]["feature_map"]
        rows = frame.set_index("source_row").loc[list(pt["source_rows"])]
        cols = list(bundle.x_columns)
        X = rows[[fmap[col] for col in cols]].to_numpy(dtype=float)
        score = WindowScore(start=int(pt["start"]), end=int(pt["end"]), health_index=pt.get("health_index"),
                            subscores=pt.get("subscores") or {}, hard_gates=pt.get("hard_gates") or {},
                            raw_alarm=pt.get("raw_alarm"), persisted_alarm=bool(pt.get("persisted_alarm")),
                            consecutive=int(pt.get("consecutive") or 0), status=pt.get("status") or "evaluated",
                            reasons=list(pt.get("reasons") or []))
        ev = build_alarm_event(bundle, score, X)
        rbc = ev.top_contributors
        if not rbc:
            return fallback
        top = rbc[0][0]
        m = bundle.health.mspc_
        conf = round(float(bundle.health.confidence(X)), 4)
        layers = sum(1 for v in ev.layer_unhealthy.values() if v)
        return {"top_cause": str(top), "top_contributors": [[str(v), round(float(s), 4)] for v, s in rbc[:5]],
                "n_layers_consistent": layers, "direction": direction_of(m.mean_, m.std_, X, cols.index(top), variable=top),
                "confidence": conf, "severity": severity_of(health, conf, layers)}
    except Exception:  # noqa: BLE001 —— 主因只是附加資訊；拿不到就照實寫「見報告」
        return fallback


def _workspace_line(c: _Ctx, p: dict, ref: dict, key: str, eff: dict, head: dict) -> dict:
    try:
        view = c.ws.current(c.registry, p["id"])
    except (ValueError, OSError, KeyError) as exc:
        return _line_error(c, key, ref, "config", f"資料管理套用的版本無法讀取：{exc}")
    binding, report, result = view["binding"], view["report"], view["result"]
    baseline = (binding.get("evidence") or {}).get("kind") == "baseline"
    prefix = evidence_label(binding.get("evidence"), report)  # 與 ReplayWorkspace.asset 的標示同一個來源（P1-M4b）
    role = (binding.get("evidence") or {}).get("role") or "reference"
    label = f"工作區 r{binding['revision']}（{'候選模型' if role == 'candidate' else '原模型'}）"
    digest = _digest(["workspace", binding["id"]])
    epoch = resolve_epoch(c.con, key, digest, {
        "line": ref, "mode": "workspace",
        "workspace": {"binding_id": binding["id"], "revision": binding["revision"], "report_id": report.get("id"),
                      "report_title": report.get("title"), "baseline": baseline, "role": role},
        "settings": _settings(eff, c.pstate), "policy_version": int(c.pstate.get("version", 0))}, c.now)
    version, carry = _state(c.con, epoch["id"])
    report_gap = (result.get("settings") or {}).get("stop_gap_minutes")
    new_scores = 0
    if not carry.get("scored"):
        pts, prev = [], None
        for i, pt in enumerate(result.get("points") or []):
            seg = pt.get("segment", 0)
            pts.append({**pt, "seq": i, "start_ts": pt.get("timestamp"), "end_ts": pt.get("end_timestamp"),
                        "new_segment": bool(prev is not None and seg != prev)})  # 換段只看得到段號（§6.6）
            prev = seg
        for ep in incident_episodes(pts, "process"):
            ep["worst"]["detail"] = _workspace_detail(c, view, ep["worst"])
        ends = [s.get("end") for s in result.get("segments") or []] + [x.get("end_ts") for x in pts]
        until = max((t for t in (_dt(v) for v in ends) if t is not None), default=None)
        first = next((t for t in (_dt(x.get("start_ts")) for x in pts) if t is not None), None)
        # 證據的 data_until＝封存報告讀到的資料範圍（含不評分的段，主代理裁定）；報告不分列號，只用時間
        carry = {"scored": True, "data_until_ts": until.isoformat() if until else None, "data_until_row": None,
                 "judged": {"from_ts": first.isoformat() if first else None,
                            "until_ts": until.isoformat() if until else None,
                            "from_row": None, "until_row": None, "data_key": f"workspace|{binding['id']}",
                            "windows": _scored_windows(pts, rows=False)},
                 "report_stop_gap_minutes": report_gap, "n_windows": len(pts)}
        version = _put_state(c.con, epoch["id"], version, carry, [(int(x["seq"]), x) for x in pts])
        new_scores = len(pts)
    points = _scores(c.con, epoch["id"])
    base = {"source_mode": "workspace", "report_id": report.get("id"), "report_title": report.get("title"),
            "binding_id": binding["id"], "revision": binding["revision"], "model_label": label,
            "model_version": label, "epoch_id": epoch["id"], "report_stop_gap_minutes": report_gap,
            "line_stop_gap_minutes": eff["value"]}

    def detail(w):
        return w.get("detail") or {"top_cause": f"（見資料管理報告 {report.get('title')}）", "top_contributors": [],
                                   "n_layers_consistent": 0, "direction": None}
    result_sync = sync_incidents(c, p=p, ref=ref, key=key, epoch=epoch, points=points, carry=carry, version=version,
                                 evidence=base, title_prefix=prefix, eff=eff, detail=detail,
                                 binding_id=binding["id"])
    notices = [f"這條線使用資料管理套用的版本（{prefix}）：待辦依該份檢查報告開立；新資料不會即時評分。"]
    if report_gap is not None and float(report_gap) != float(eff["value"]):
        notices.append(f"此線的待辦依驗證報告（停機門檻 {float(report_gap):g} 分鐘）；這條線目前設定 "
                       f"{float(eff['value']):g} 分鐘。要用目前設定，請到資料管理重新驗證。")
    return _finish_line(c, key, ref, epoch, eff, points, carry, result_sync, mode="workspace", new_scores=new_scores,
                        extra={"notices": notices, "workspace": {"report_id": report.get("id"),
                                                                 "report_title": report.get("title"),
                                                                 "revision": binding["revision"], "prefix": prefix,
                                                                 "report_stop_gap_minutes": report_gap}})


# ---------------------------------------------------------------- 待辦同步（§7.4，冪等、無快取）

def _scored_windows(points: list[dict], *, rows: bool) -> list[dict]:
    """這個 epoch 真的評過分的窗連成的區間（``judged["windows"]``；lifecycle §6.3.1-4「已判過的**窗**維持原判」）。

    不評分（跨換線／停機）與無法判讀的窗**沒評過分、不算判過**：改門檻或換模型後新設定在這些窗判出的持續異常照開
    （Q-M2：仍是第一次接手的舊資料就標補評）。只記「第一窗到最後一窗」的整段，舊門檻下整份資料無法評分時，新門檻判出
    的持續異常會永遠不開（v-recheck-r2）。``points`` 已依列號（workspace：序號）排序；``rows=False`` 不記列號。"""
    out: list[dict] = []
    cur: dict | None = None
    for p in points:
        if p.get("status") in ("not_applicable", "unavailable"):
            cur = None
            continue
        lo, hi = _dt(p.get("start_ts")), _dt(p.get("end_ts"))
        if cur is None:
            cur = {"from_ts": None, "until_ts": None, "from_row": p.get("start") if rows else None, "until_row": None}
            out.append(cur)
        cur["from_ts"] = cur["from_ts"] or (lo.isoformat() if lo else None)
        cur["until_ts"] = hi.isoformat() if hi else cur["until_ts"]
        cur["until_row"] = p.get("end") if rows else None
    return out


def _in_range(value, rng: dict, mode: str) -> bool:
    if mode == "ts":
        lo, hi = _dt(rng.get("from_ts")), _dt(rng.get("until_ts"))
        return value is not None and lo is not None and hi is not None and lo <= value <= hi
    lo, hi = rng.get("from_row"), rng.get("until_row")
    return value is not None and lo is not None and hi is not None and int(lo) <= int(value) <= int(hi)


def _span(ep: dict) -> tuple | None:
    lo, hi = _dt(ep.get("start_ts")), _dt(ep.get("last_seen_ts"))
    if lo is not None and hi is not None:
        return ("ts", lo, hi)
    if ep.get("start_row") is not None and ep.get("last_seen_row") is not None:
        return ("row", int(ep["start_row"]), int(ep["last_seen_row"]))
    return None


def _overlap(a: tuple | None, b: tuple | None) -> bool:
    return a is not None and b is not None and a[0] == b[0] and a[1] <= b[2] and b[1] <= a[2]


def _span_json(kind: str, span: tuple) -> list:
    """``_span`` 的可存寫法（carry 的 ``opened_spans``）：[種類, ts|row, 起, 迄]。"""
    lo, hi = (span[1].isoformat(), span[2].isoformat()) if span[0] == "ts" else (int(span[1]), int(span[2]))
    return [kind, span[0], lo, hi]


def _span_from(item: list) -> tuple[str, tuple | None]:
    kind, mode, lo, hi = item
    if mode == "ts":
        a, b = _dt(lo), _dt(hi)
        return kind, (("ts", a, b) if a is not None and b is not None else None)
    return kind, ("row", int(lo), int(hi))


def _add_span(spans: list[list], kind: str, cur: tuple | None) -> None:
    """把一個開過／併入過的期間加進清單；與同種類的既有期間重疊就合併成聯集（清單長度＝互不重疊的期間數，
    同一段持續異常逐輪變長也不會越存越多）。"""
    if cur is None:
        return
    keep = []
    for old in spans:
        k, s = _span_from(old)
        if k == kind and s is not None and _overlap(cur, s):
            cur = (cur[0], min(cur[1], s[1]), max(cur[2], s[2]))
        else:
            keep.append(old)
    keep.append(_span_json(kind, cur))
    spans[:] = keep


def _create_rule(c: _Ctx, key: str, epoch: dict, judged: dict) -> tuple[Any, Any]:
    """回傳 ``(allowed(ep, kind) -> bool, backfill(ep) -> bool)``。

    allowed：已被之前的 epoch 判過的資料（確認點落在之前 epoch **真的評過分的窗**內——``judged["windows"]``，不評分與
    無法判讀的窗不算——且那個 epoch 至少完整同步過一次待辦）只准併入，除非之前那個 epoch 對同一段
    **真的開過或併入過待辦**（carry 的 ``opened_spans``；原判就該有一件，例如事件檔被還原成舊版而少了它 → 補開）。
    只看「之前判成持續異常」不夠：之前那個 epoch 自己也可能依本規則略過了它，下一次改設定就會把略過的全部開成新案
    （結果取決於改了幾次設定；v-behavior-r2）。
    backfill（使用者裁決 Q-M2）：這段資料是自動監控**第一次接手這條線**時就已存在的舊資料（目前就是第一個 epoch，或
    確認點落在第一個 epoch 讀到的整段資料範圍內——含當時不評分、無法判讀的窗）→ 標「補評歷史資料」。標示跟著資料走：
    同一段舊資料晚一點才補開（例如第一次接手時跨停機不評分、改門檻後才評到），仍標補評。不改成「第一個真的評到這段
    資料的 epoch」：之後才讀到的新資料（stream）也是第一次被評到，那樣會把即時告警全標成補評。"""
    prior = [e for e in _epochs(c.con, key) if e["id"] != epoch["id"]]
    ranges, first = [], []
    opened: dict[str, list[tuple[str, tuple | None]]] = {}
    for e in prior:
        _, carry = _state(c.con, e["id"])
        j = carry.get("judged")
        if j and e.get("reason") == "first":
            first.append((e, j))
        if j and carry.get("synced_all"):  # 評了分卻從沒寫成待辦（剛被切換版本、事件檔壞掉、當機）＝判決沒生效，不算判過
            ranges.append((e, j))
        opened[e["id"]] = [_span_from(x) for x in carry.get("opened_spans") or []]

    def judged_by(ep: dict, pairs: list, *, scored: bool) -> list[dict]:
        ts = _dt(ep.get("confirmed_ts"))
        hits = []
        for e, j in pairs:
            for rng in (j.get("windows") or []) if scored else [j]:
                if ts is not None and _in_range(ts, rng, "ts"):
                    hits.append(e)
                    break
                if (ts is None and j.get("data_key") == judged.get("data_key")
                        and _in_range(ep.get("confirmed_row"), rng, "row")):
                    hits.append(e)
                    break
        return hits

    def allowed(ep: dict, kind: str) -> bool:
        hits = judged_by(ep, ranges, scored=True)
        if not hits:
            return True
        span = _span(ep)
        return any(_overlap(span, s) for e in hits for k, s in opened.get(e["id"], []) if k == kind)

    def backfill(ep: dict) -> bool:
        return epoch.get("reason") == "first" or bool(judged_by(ep, first, scored=False))
    return allowed, backfill


def _lookback(points: list[dict], eps: list[dict]) -> datetime | None:
    """§7.1 回看範圍的起點（以資料時間計）：最新評分資料時間往回 30 天、與最早一個未結束期間的開始，取較早者。"""
    latest = max((t for t in (_dt(x.get("end_ts")) for x in points) if t is not None), default=None)
    if latest is None:
        return None
    start = latest - LOOKBACK
    open_starts = [t for t in (_dt(e.get("start_ts")) for e in eps if e.get("end_reason") is None) if t is not None]
    return min([start, *open_starts])


def sync_incidents(c: _Ctx, *, p: dict, ref: dict, key: str, epoch: dict, points: list[dict], carry: dict, version: int,
                   evidence: dict, title_prefix: str | None, eff: dict, detail: Any, binding_id: str | None = None) -> dict:
    """由這個 epoch 的已存分數推出持續異常期間，逐件 ``upsert_episode``（§7.4）。冪等：內容相同 → 不寫檔；
    不靠「已同步」快取——事件檔被還原成較舊的版本，下一輪照算就把缺的補回、不重複（D-19）。

    寫入在 ``legacy_write_guard``（static）／``head_write_guard``（workspace，使用版本必須仍是這次評分的那一份）
    之內，與資料管理「套用」互斥；監控表一律在 guard 之外寫（呼叫端）。回傳 {created, merged, unchanged, skipped,
    blocked, ok, message, ...}。"""
    out: dict[str, Any] = {"created": 0, "merged": 0, "unchanged": 0, "skipped": 0, "line_deleted": 0, "ok": True,
                           "message": None, "blocked": None}
    plans = demo.incident_plans(points, key=f"{epoch['mode']}|{epoch['id']}", evidence=evidence, detail=detail,
                                until_ts=carry.get("data_until_ts"), until_row=carry.get("data_until_row"))
    full = not carry.get("synced_all")
    if not plans:  # 沒有任何持續異常：判決照樣生效（之後的 epoch 依「已判過」處理）
        if full:
            _put_state(c.con, epoch["id"], version, {**carry, "synced_all": True})
        return out
    allowed, backfill = _create_rule(c, key, epoch, carry.get("judged") or {})
    cutoff = None if full else _lookback(points, [pl["episode"] for pl in plans])
    todo = [pl for pl in plans if cutoff is None or (_dt(pl["episode"].get("last_seen_ts")) or cutoff) >= cutoff]
    blocks = c.st.blocks("open_incident", p["id"])
    if blocks:
        out.update(ok=False, blocked=blocks[0].title, message=f"待辦這輪沒有寫入：{blocks[0].title}（分數已保存，下一輪補寫）")
        return out
    stop_gap = {"minutes": eff["value"], "source": eff["source"], "policy_version": int(c.pstate.get("version", 0))}
    spans: list[list] = [list(x) for x in carry.get("opened_spans") or []]
    before = copy.deepcopy(spans)
    inc = IncidentStore(c.incidents)
    created_at = ref.get("created_at")

    def alive() -> bool:
        try:
            cur = AssetStore(c.registry).get_process(p["id"])
        except (KeyError, ValueError, OSError):
            return False
        return not cur.get("deleted") and cur.get("created_at") == created_at
    guard = (c.ws.legacy_write_guard(c.registry, p["id"]) if binding_id is None
             else c.ws.head_write_guard(c.registry, p["id"]))
    with guard as state:
        may_write = bool(state) if binding_id is None else bool(state) and state.get("binding_id") == binding_id
        if not may_write:
            out.update(ok=True, message="這條線剛被切換使用版本，本輪不寫待辦；下一輪改用新的版本。", switched=True)
            return out
        for pl in todo:
            plan = dict(pl)
            kind = plan.pop("kind")
            ok_create = allowed(plan["episode"], kind)
            _rec, outcome = inc.upsert_episode(
                line=ref, kind=kind, source_mode=evidence["source_mode"], stop_gap=stop_gap, line_alive=alive,
                display_name=ref.get("display_name") or p.get("display_name"), title_prefix=title_prefix,
                now=c.now, create=ok_create, note=epoch.get("note"), backfill=backfill(plan["episode"]),
                open_note=_epoch_note(str(epoch.get("reason") or "first"), list(epoch.get("changes") or []),
                                      str(epoch.get("started_at") or c.now), opening=True),
                **plan)
            out[outcome] = out.get(outcome, 0) + 1
            if outcome == "line_deleted":
                break
            if outcome in ("created", "merged", "unchanged"):  # 這個 epoch 真的開過或併入過的期間：之後的 epoch 只有
                _add_span(spans, kind, _span(plan["episode"]))  # 這些可以補開（_create_rule）
    # 監控表在 guard 外寫：第一次完整同步成功後，之後每輪只看回看範圍內的期間（§7.1）；開過／併入過的期間只增不減
    if full or spans != before:
        _put_state(c.con, epoch["id"], version, {**carry, "synced_all": True if full else carry.get("synced_all"),
                                                 "opened_spans": spans})
    return out


def _finish_line(c: _Ctx, key: str, ref: dict, epoch: dict, eff: dict, points: list[dict], carry: dict, sync: dict, *,
                 mode: str, new_scores: int, extra: dict) -> dict:
    evaluated = [x for x in points if x.get("status") != "not_applicable"]
    n_interrupted = interrupted_alarms(evaluated)
    notices = list(extra.get("notices") or [])
    if sync.get("skipped"):
        notices.append(f"用新設定重新評分已判過的資料時，有 {sync['skipped']} 段持續異常沒有對應的舊待辦；依規則"
                       "（已判過的時段維持原判），沒有另開新案。")
    ok = bool(sync.get("ok", True))
    message = sync.get("message") or (f"共 {carry.get('n_windows', len(points))} 段（本輪新評 {new_scores} 段）；"
                                      f"待辦：新開 {sync['created']} 件、併入 {sync['merged']} 件")
    times = [t for t in (_dt(x.get("end_ts")) for x in evaluated) if t is not None]
    body = {"line": ref, "line_key": key, "mode": mode, "epoch_id": epoch["id"],
            "epoch": {"reason": epoch.get("reason"), "started_at": epoch.get("started_at"), "note": epoch.get("note"),
                      "changes": epoch.get("changes") or []},
            "last": {"at": c.now, "run_id": c.run_id, "ok": ok, "stage": "incidents" if not ok else "done",
                     "message": message},
            "stop_gap": {"minutes": eff["value"], "source": eff["source"], "policy_version": int(c.pstate.get("version", 0))},
            "scored_until_ts": max(times).isoformat() if times else None,
            "data_until_ts": carry.get("data_until_ts"), "n_windows": carry.get("n_windows", len(points)),
            "backlog_windows": 0, "interrupted_alarms": n_interrupted, "notices": notices,
            "incidents": {k: sync.get(k, 0) for k in ("created", "merged", "unchanged", "skipped")},
            **({"workspace": extra["workspace"]} if extra.get("workspace") else {})}
    _write_line(c.con, key, body, c.now)
    return {"ok": ok, "failed": not ok, "mode": mode, "new_scores": new_scores, "message": message,
            **{k: sync.get(k, 0) for k in ("created", "merged", "unchanged", "skipped")}}


# ---------------------------------------------------------------- 首頁與 CLI 讀狀態

def _lock_free(data_dir: str) -> bool:
    """網頁以非阻塞方式試拿 monitor.lock：拿得到＝程式其實已不在（立即放掉）。"""
    if not os.path.exists(_lock_path(data_dir) + ".lock"):
        return True
    try:
        with file_lock(_lock_path(data_dir), blocking=False):
            return True
    except LockBusy:
        return False


def _minutes(a: datetime, b: datetime) -> int:
    return max(0, int((b - a).total_seconds() // 60))


def _recent_runs(con) -> tuple[list[dict], list[dict]]:
    """最近幾輪的執行紀錄（由新到舊逐筆讀，夠用就停；Rule 6：首頁每次載入都讀，不能整張表讀完）。

    網頁「立即檢查這條線」的單線執行（interactive）不代表排程在跑：停擺判定與摘要只看排程（或監控視窗）的輪次，
    否則排程早就停了、有人按一次立即檢查，首頁就變回「正常」。回傳（排程的輪次，最近一次立即檢查）——前者至少
    讀到兩輪、其中一輪已結束為止。"""
    runs: list[dict] = []
    checks: list[dict] = []
    finished = False
    for r in con.execute("SELECT id, started_at, finished_at, ok, body FROM monitor_runs ORDER BY rowid DESC"):
        item = {**json.loads(r["body"]), "id": r["id"], "started_at": r["started_at"], "finished_at": r["finished_at"],
                "ok": r["ok"]}
        if item.get("interactive"):
            if not checks:
                checks.append(item)
            continue
        runs.append(item)
        finished = finished or item.get("status") in ("done", "failed")
        if len(runs) >= 2 and finished:
            break
    return runs, checks


def status(models_dir: Any, data_dir: Any, *, now: Any = None) -> dict:
    """首頁「自動監控」列（§9.1）與 ``monitor status``：最後一輪、可能停擺、各線狀態。唯讀（不建檔、不建表）。

    回傳 ``{state, tone, text, warning, log_path, interval_minutes, last_run, lines: {line_key: 線狀態}}``；
    state＝never｜ok｜running｜long_running｜interrupted｜stalled｜failed。"""
    models_dir, data_dir = str(models_dir), str(data_dir)
    now_dt = _dt(_ts(now)) or datetime.now(timezone.utc)
    out: dict = {"state": "never", "tone": "unknown", "text": "", "warning": None, "log_path": log_path(data_dir),
                 "interval_minutes": None, "last_run": None, "lines": {}, "policy_error": None}
    try:
        interval = float(policy.read(data_dir)["values"]["monitor_interval_minutes"]["value"])
        out["interval_minutes"] = interval
    except policy.PolicyUnreadable as exc:
        interval = None
        out["policy_error"] = str(exc)
    runs: list[dict] = []
    interactive: list[dict] = []
    with _ro(data_dir) as con:
        if con is not None:
            runs, interactive = _recent_runs(con)
            for r in con.execute("SELECT line_key, body, updated_at FROM monitor_lines").fetchall():
                out["lines"][r["line_key"]] = {**json.loads(r["body"]), "updated_at": r["updated_at"]}
    runs.sort(key=lambda x: (_dt(x["started_at"]) or now_dt))
    out["last_check"] = interactive[0] if interactive else None
    if not runs:
        out["text"] = ("自動監控還沒有執行過。現在沒有人開網頁時，不會評分、也不會開待辦。請依手冊「啟動自動監控」用 Windows "
                       "工作排程器設定定期執行，或手動執行「monitor loop」。若已經設定了排程，請確認排程用的 "
                       f"HEALTH_INDEX_DATA_DIR 和本畫面相同（本畫面：{os.path.realpath(data_dir)}）——兩邊不同時，本畫面"
                       "讀不到監控的紀錄。")
        return out
    last = runs[-1]
    out["last_run"] = last
    finished = [r for r in runs if r.get("status") in ("done", "failed")]
    stall = (interval or 5) * STALL_FACTOR
    mine = os.path.normcase(os.path.realpath(models_dir))
    theirs = (last.get("dirs") or {}).get("models")
    if theirs and os.path.normcase(str(theirs)) != mine:
        out["warning"] = (f"自動監控用的模型資料夾（{theirs}）和本畫面（{os.path.realpath(models_dir)}）不同，兩邊看到的產線"
                          "與待辦不會一致。請讓兩邊用同一組 HEALTH_INDEX_MODELS_DIR／HEALTH_INDEX_DATA_DIR。")
    started = _dt(last["started_at"]) or now_dt
    # 停擺一律從「最後一次完成」（done／failed）量起（§9.1：超過 3 倍間隔沒有完成一輪）。之後的排程輪若都沒完成
    # （被標成 interrupted，或仍寫「執行中」但鎖已放掉）＝中途中斷；從沒完成過 → 從這串中斷的第一輪量起。
    # P1-M3 主代理修正（第 3 輪程式審查 blocking）：原本只在「最後一輪寫執行中」時才這樣量；有人按「立即檢查」把
    # 被砍的排程輪標成 interrupted 後改走「最後一次完成」分支，從沒完成過也顯示綠字「最後一次 … 完成」，曾完成過時
    # 又寫「這次已重新執行」（其實最後一輪也被砍）；正在執行的那一輪也只量它自己跑了多久，紅綠來回跳。
    done = finished[-1] if finished else None
    after_done = runs[runs.index(done) + 1:] if done is not None else list(runs)
    running = last.get("status") == "running" and not _lock_free(data_dir)
    killed = [r for r in after_done if not (running and r is last)]
    since = (_dt(done.get("finished_at")) if done else None) or (_dt(killed[0]["started_at"]) if killed else None)
    since_mins = _minutes(since, now_dt) if since is not None else 0
    stalled = interval is not None and since is not None and since_mins > stall and (killed or not running)
    if done is not None:
        head = f"最後一次完成是 {_short(done.get('finished_at'))}（{since_mins} 分鐘前）"
        head += f"，之後 {len(killed)} 輪{'都' if len(killed) > 1 else ''}在中途中斷" if killed else ""
    else:
        head = (f"從 {_short(killed[0]['started_at'])} 起的 {len(killed)} 輪都在中途中斷、沒有完成過任何一輪"
                f"（{since_mins} 分鐘）") if killed else ""
    if running:
        mins = _minutes(started, now_dt)
        tone = "alarm" if mins > stall else ("warning" if mins > (interval or 5) * LONG_RUN_FACTOR else "ok")
        text = (f"自動監控正在執行（已 {mins} 分鐘，開始於 {_short(last['started_at'])}）。"
                + ("若一直沒有結束，可能卡住了；紀錄檔：" + out["log_path"] if tone != "ok" else ""))
        if stalled:  # 這一輪才剛開始，但已經很久沒有任何一輪完成：不能只因為「正在跑」就顯示綠字
            tone = "alarm"
            text += (f"但{head}；這段時間的新資料沒有評分、也沒有開待辦。若每一輪都在中途中斷，請檢查工作排程器"
                     f"是否設了執行時間上限，並查看紀錄檔：{out['log_path']}")
        out.update(state="long_running" if tone != "ok" else "running", tone=tone, text=text)
        return out
    if killed:  # 最後一輪（以及完成之後的每一輪）都在中途中斷
        if stalled:  # 中斷之後一直沒有完成：不能永遠承諾「下一輪會重新執行」
            out.update(state="stalled", tone="alarm",
                       text=f"自動監控可能已經停了：{head}（程式被關掉或當機；最近一次在 {_short(last['started_at'])} "
                       f"開始），設定是每 {interval:g} 分鐘一次。這段時間的新資料沒有評分、也沒有開待辦。請檢查工作"
                       f"排程器（是否設了執行時間上限）、監控視窗是否被關掉，並查看紀錄檔：{out['log_path']}")
        else:
            out.update(state="interrupted", tone="warning",
                       text=f"上次執行已中斷（{_short(last['started_at'])} 開始，程式被關掉或當機）"
                       + (f"，已連續 {len(killed)} 輪中斷" if len(killed) > 1 else "")
                       + (f"；{head.split('，之後')[0]}" if done is not None else "；還沒有完成過任何一輪")
                       + "；下一輪會重新執行。")
        if out["policy_error"]:
            out["text"] += "（判斷規則設定檔讀不到，無法判斷是否停擺。）"
        return out
    ref = done if done is not None else last
    done_at = _dt(ref.get("finished_at")) or started
    ago = _minutes(done_at, now_dt)
    if ref.get("status") == "failed" and (ref.get("fatal") or {}).get("code") == UNEXPECTED:
        out.update(state="failed", tone="alarm",
                   text=f"自動監控上一次（{_short(ref.get('finished_at'))}）意外中止，可能有線沒有評分、沒有開待辦："
                   f"{ref['fatal'].get('message')}")
    elif ref.get("status") == "failed" and ref.get("fatal"):
        out.update(state="failed", tone="alarm",
                   text=f"自動監控上一次（{_short(ref.get('finished_at'))}）沒有評分任何一條線：{ref['fatal'].get('message')}"
                   f"。請從備份還原，或執行 verify 查看。紀錄檔：{out['log_path']}")
    elif interval is not None and ago > stall:
        out.update(state="stalled", tone="alarm",
                   text=f"自動監控可能已經停了：最後一次完成是 {_short(ref.get('finished_at'))}（{ago} 分鐘前；設定是每 "
                   f"{interval:g} 分鐘一次）。這段時間的新資料沒有評分、也沒有開待辦。請檢查工作排程器，或監控視窗是否被"
                   f"關掉。紀錄檔：{out['log_path']}")
    else:
        lines = ref.get("lines") or {}
        created = sum(int(v.get("created") or 0) for v in lines.values())
        scored = sum(int(v.get("new_scores") or 0) for v in lines.values())
        failed = [k for k, v in lines.items() if v.get("failed")]
        tone = "warning" if failed else "ok"
        out.update(state="ok", tone=tone,
                   text=f"自動監控：最後一次 {_short(ref.get('finished_at'))} 完成（{ago} 分鐘前），檢查 {len(lines)} 條線，"
                   f"新評 {scored} 段，新開 {created} 件待辦。"
                   + (f"其中 {len(failed)} 條線處理失敗（見各線說明）。" if failed else ""))
        prev = runs[-2] if len(runs) > 1 else None
        if prev is not None and prev.get("status") == "interrupted":
            out["text"] += f"上一次自動監控沒有正常結束（{_short(prev['started_at'])} 開始）；這次已重新執行。"
    if out["policy_error"]:
        out["text"] += "（判斷規則設定檔讀不到，無法判斷是否停擺。）"
    return out


def line_view(data_dir: Any, line_ref: dict, *, since: Any = None) -> dict:
    """產線明細與證據頁讀這條線的監控紀錄（唯讀）：``{line: 線狀態或 None, epochs: [...], current: 目前 epoch}``。
    跨 epoch 的換模型、改門檻點給畫面標示（§9.2）；stream 線的逐段分數在批次 6 才由這裡供圖。"""
    key = line_key(line_ref)
    with _ro(data_dir) as con:
        if con is None:
            return {"line": None, "epochs": [], "current": None}
        row = con.execute("SELECT body FROM monitor_lines WHERE line_key=?", (key,)).fetchone()
        epochs = sorted((json.loads(r["body"]) for r in
                         con.execute("SELECT body FROM monitor_epochs WHERE line_key=?", (key,)).fetchall()),
                        key=lambda e: int(e.get("seq", 0)))
    if since is not None:
        lo = _dt(since)
        epochs = [e for e in epochs if lo is None or (_dt(e.get("started_at")) or lo) >= lo]
    return {"line": json.loads(row["body"]) if row else None, "epochs": epochs, "current": epochs[-1] if epochs else None}


# ---------------------------------------------------------------- 指令列

def _project_root() -> Path | None:
    root = Path(__file__).resolve().parents[3]
    return root if (root / "src" / "health_index").is_dir() else None


def _setup_log(data_dir: str) -> None:
    path = log_path(data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def _report_lines(rep: RunReport) -> list[str]:
    if rep.status == "busy":
        return [rep.message]
    head = ("意外中止" if (rep.fatal or {}).get("code") == UNEXPECTED else "無法開始") if rep.fatal else "完成"
    out = [f"自動監控 {rep.started_at}：{head}（結束碼 {rep.exit_code}）"]
    if rep.fatal:
        out.append(f"  原因：{rep.fatal.get('message')}")
    for k, v in rep.lines.items():
        out.append(f"  {k}：{'失敗' if v.get('failed') else '正常'}　{v.get('message') or ''}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m health_index.deploy.monitor",
                                     description="自動監控：沒人開網頁也評分、開待辦（由工作排程器定期執行）")
    parser.add_argument("cmd", choices=["run-once", "loop", "status"])
    parser.add_argument("--line", help="只處理這條線（製程代號）")
    parser.add_argument("--max-windows", type=int, default=120, help="每條線每輪最多評幾段（stream 模式用）")
    args = parser.parse_args(argv)
    root = _project_root()
    models_dir, data_dir, _ = storage.resolve_dirs(os.environ, root or Path.cwd())  # 與網頁同一個解析函式（M16）
    if root is not None:
        os.chdir(root)  # TEP 等內建資料用相對路徑（報告 A2）；只在指令列做，不污染網頁與測試行程
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:  # 現場主控台可能是 cp950
        try:
            reconfigure(errors="replace")
        except ValueError:
            pass
    if args.cmd == "status":
        s = status(models_dir, data_dir)
        print(s["text"])
        if s.get("warning"):
            print(s["warning"])
        for k, v in s["lines"].items():
            last = v.get("last") or {}
            print(f"  {k}：{'正常' if last.get('ok', True) else '失敗'}　{last.get('message') or ''}")
        return 0
    _setup_log(data_dir)
    try:
        while True:
            try:
                rep = run_once(models_dir, data_dir, only=args.line, max_windows_per_line=args.max_windows)
                code = rep.exit_code
                lines = _report_lines(rep)
            except Exception as exc:  # noqa: BLE001 —— 排程看不到視窗：原因一定要進紀錄檔，結束碼不能是 0
                log.exception("自動監控本輪意外中止")
                code = EXIT_CANNOT_START
                lines = [f"自動監控本輪意外中止（結束碼 {code}）：{exc}。完整原因見紀錄檔：{log_path(data_dir)}"]
            for line in lines:
                print(line, flush=True)
                log.info(line)
            if args.cmd == "run-once":
                return code
            try:
                interval = float(policy.read(data_dir)["values"]["monitor_interval_minutes"]["value"])
            except policy.PolicyUnreadable:
                interval = float(policy.SETTINGS["monitor_interval_minutes"].default)
            time.sleep(interval * 60)
    except KeyboardInterrupt:  # 監控視窗按 Ctrl+C：正常結束
        return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
