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
  「不評分、不開待辦」、燈號灰色，不是綠燈也不是「正常」（M24）。同一個資料來源本輪第一次連不上，其他共用它的線
  本輪略過；連續失敗 3 次後退避（監控間隔 × 2^(n−3)，上限 60 分鐘；§4.6）。
- **stream**（批次 6）：綁了資料來源、又有現役模型（或資料管理套用的版本，D2b）的線，用該模型評**收進來的新資料**
  （資料流列號＝``RunnerState.cursor``；每輪只評新列，與整條資料流從頭回播逐窗相同，M1）。尾段分段一律從資料流
  真實的上一列（cursor−1，或接續的前一條資料流的最後一列）算起（``tail_segments``）。首頁、產線明細、異常證據三處
  讀同一份已存分數（C1）。套用版本的線另外照舊依檢查報告開待辦（D6）。

epoch（§6.4）：評分設定（模式、模型、資料、停機門檻、使用版本）任何一項改變＝新 epoch。依主代理裁定與
lifecycle §6.3.1-4：改門檻／換模型後**已判過的資料維持原判、不回溯開案**——新 epoch 重新評分同一段資料時，持續異常
只併入既有待辦（新證據、嚴重度只升不降），沒有對應舊待辦的不開新案（線狀態寫明幾段）；第一次接手（first）時
補評的舊資料照開待辦，每件標「補評歷史資料」（使用者裁決 Q-M2）。static 模式每個 epoch 整段重算，所以「第一窗的
持續告警判定＝新設定整段重算的結果」自然成立。stream 模式（主代理裁定）：同一條資料流上換模型或改設定 → 新 epoch
從舊 epoch 的游標接續（已評的不重評），但新設定從游標往前 k−1 窗**重算**連續計數（與首頁 ``demo._current_window``
同算法）；重算的窗不存、不開案。換成接續的另一條資料流（改資料夾）而模型與設定不變 → 連續計數承接（同一套設定已
評過那些列）；兩輪之間資料中斷 ≥ 停機門檻 → 依資料本身的段號歸零（P0-8）。epoch 邊界不結束異常期間（D-14）。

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
from urllib.parse import quote, urlsplit
from uuid import uuid4

import numpy as np
import pandas as pd

from . import activation, demo, instrument_faults, policy, reentry, storage, validity, validity_context
from .assets import AssetStore, RegistryUnreadable
from .data_workspace import interrupted_alarms
from .episodes import data_until, direction_of, incident_episodes, timeline_points, to_utc
from .events import IncidentStore, severity_of
from .filelock import LockBusy, file_lock
from .ingest import SourceCatalog, SourceError, collect_text, env_names
from .replay_workspace import ReplayWorkspace, evidence_label
from .runner import RunnerState, poll_once, resolve_persistence_k
from .sources import SEGMENT_KEYS as _SEGMENT_KEYS
from .sources import segment_ids, stop_gap_conflict, stop_gap_conflict_message, suggest_stop_gap_minutes
from .workspace_datasets import applicable_mask, stream_dataset_name

LOCK_NAME = storage.MONITOR_LOCK  # file_lock 鎖的是 DATA_DIR/monitor.lock（備份等工具也試拿同一把）
LOG_FILE = os.path.join("logs", "monitor.log")
STALL_FACTOR = 3                 # 暫定：超過 3 倍監控間隔沒有完成一輪＝可能已停擺（§9.6）
LONG_RUN_FACTOR = 2              # 暫定：一輪跑超過 2 倍間隔＝執行太久（黃字）
LOOKBACK = timedelta(days=30)    # §7.1：回看範圍以資料時間計
KEEP_RUNS = 4032                 # 暫定：執行紀錄只留最近這麼多輪（每 5 分鐘一輪約 14 天；Rule 6，紀錄檔另有輪替）
SEGMENT_RULE = "stop_gap_v1"
# TF-3 (d)：資料管理套用、又綁了資料來源的線（D2b）只評檢查報告宣告的產品。規則標記進這種線的評分摘要（scoring_key）：
# 升級前就綁好的線，舊 epoch 的摘要沒有它 → 第一輪換新 epoch、重算適用產品；其他線的摘要不變（不換 epoch）。
APPLIED_GRADES_RULE = "declared_product_v1"
EXIT_OK, EXIT_LINE_FAILED, EXIT_CANNOT_START, EXIT_BUSY = 0, 1, 2, 3
NO_CREATED_AT = "這條線的登錄紀錄缺少建立時間，無法安全記錄進度，自動監控略過它。"
NO_MODEL = "這條線還沒有現役模型（或只有待啟用版本），自動監控不評分、也不開待辦。"
COLLECT_ONLY = "這條線還沒有現役模型（或只有待啟用版本），自動監控只收資料：不評分、也不開待辦。"
NOT_SCORED_YET = "自動監控還沒有評過這條線收進來的新資料（下一輪開始即時評分）。"
_FATAL_STORAGE = ("registry_corrupt", "registry_missing", "registry_replaced")
UNEXPECTED = "unexpected"        # 逐線隔離以外的程式錯誤：該輪記為失敗（不留成「執行中」），首頁紅字附紀錄檔
_MODE_ZH = {"static": "固定資料回播", "workspace": "資料管理套用的版本", "stream": "即時資料流"}
BACKOFF_AFTER = 3                # 暫定（§4.6）：連續失敗這麼多次後開始退避
BACKOFF_CAP_MINUTES = 60         # 暫定（§4.6）：退避的上限
MONITOR_TIMEOUT_S = 30           # §4.6：排程的自動監控收資料逾時（秒；不重試，下一輪就是重試）
INTERACTIVE_TIMEOUT_S = 10       # §4.6、§9.3：網頁「立即檢查這條線」逾時（秒；不重試，網頁不能被卡住）
STREAM_VIEW_DAYS = 30            # 產線明細／異常證據的即時時間線只顯示最近這麼多天的資料時間（Rule 6；與回看範圍相同）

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
CREATE TABLE IF NOT EXISTS monitor_outages(id TEXT PRIMARY KEY, line_key TEXT NOT NULL, opened_at TEXT NOT NULL,
                                           closed_at TEXT, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS monitor_outages_line ON monitor_outages(line_key, closed_at);
CREATE UNIQUE INDEX IF NOT EXISTS monitor_outages_open ON monitor_outages(line_key) WHERE closed_at IS NULL;
"""
# GAP-R1.1.2.3：monitor_outages＝資料停送事件（一條線同時最多一件停送中：只有持有 monitor.lock 的自動監控寫入，部分唯一
# 索引 monitor_outages_open 在結構上擋下第二件）。網頁只讀（``outages``）。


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


def _put_state(con, epoch_id: str, version: int, carry: dict, scores: list[tuple[int, dict]] | None = None,
               runner: RunnerState | None = None) -> int:
    """一筆交易寫入分數＋狀態（stream 模式另含 RunnerState）；``version`` 必須等於讀到的值（樂觀檢查），不符 →
    MonitorBusy、什麼都不寫。``runner=None``＝保留已存的 RunnerState（只更新承接值，例如同步待辦後）。"""
    with con:
        cur, _ = _state(con, epoch_id)
        if cur != version:
            raise MonitorBusy("另一個程式剛更新這條線的監控進度，本輪略過，下一輪再算。")
        for start_row, body in scores or []:
            con.execute("INSERT OR REPLACE INTO monitor_scores VALUES (?,?,?)", (epoch_id, int(start_row), _json(body)))
        old = con.execute("SELECT runner FROM monitor_state WHERE epoch_id=?", (epoch_id,)).fetchone()
        text = runner.to_json() if runner is not None else (old["runner"] if old is not None else "{}")
        con.execute("INSERT OR REPLACE INTO monitor_state VALUES (?,?,?,?)", (epoch_id, version + 1, text, _json(carry)))
    return version + 1


def _runner(con, epoch_id: str) -> RunnerState | None:
    """這個 epoch 已存的 RunnerState（stream 模式）；沒有 → None。"""
    r = con.execute("SELECT runner FROM monitor_state WHERE epoch_id=?", (epoch_id,)).fetchone()
    if r is None or not json.loads(r["runner"] or "{}"):
        return None
    return RunnerState.from_json(r["runner"])


def _scores(con, epoch_id: str) -> list[dict]:
    rows = con.execute("SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row", (epoch_id,)).fetchall()
    return [json.loads(r["body"]) for r in rows]


# ---------------------------------------------------------------- epoch

_OPENED_TAIL = "：這段在變更前沒有對應的待辦，用新設定判出持續異常後開立此案"


def _exempt_note(ch: dict) -> str:
    """A8（b1，設計 §3.5-G）：「{儀表} 標記不檢查卡值（{人}：{理由}）」／「{儀表} 恢復檢查卡值（{人}：{理由}）」。"""
    parts = [f"{r.get('column')} 標記不檢查卡值（{r.get('by')}：{r.get('reason')}）" for r in ch.get("added") or []]
    for r in ch.get("removed") or []:
        got = r.get("resolved")
        parts.append(f"{r.get('column')} 恢復檢查卡值" + (f"（{got.get('by')}：{got.get('reason')}）" if got
                                                         else "（解除紀錄讀不到）"))
    return "；".join(parts)


def exempt_notice(records: list[dict] | None) -> list[str]:
    """A8（b1）：例外生效中，首頁燈號旁的琥珀小字「{儀表} 標了不檢查卡值（{人} {日期} 起）。」（文字只在標或解除時變）。"""
    return [f"{r.get('column')} 標了不檢查卡值（{r.get('by')} {str(r.get('at') or '')[:10]} 起）。" for r in records or []]


def _epoch_note(reason: str, changes: list[dict], at: str, *, opening: bool = False,
                mode: str | None = None) -> str | None:
    """新 epoch 的白話說明（寫進線狀態與之後開出／併入的待辦歷程；stopgap §8.1-3）。

    ``opening``＝寫在這個 epoch **新開**的待辦第一筆歷程（P1-M3 主代理修正，程式審查 minor）：新開的案本身就是改設定
    後才開的，不能寫「不回溯開新案／併入原待辦，不另開」——只說變了什麼，以及為什麼開這件。
    ``mode="stream"``（批次 6）：即時評分不重評已評過的資料，只從之後的新資料起用新設定（主代理裁定：連續計數用新設定
    從前 k−1 段重算），說法與整段重算的 static 不同。
    A7：退回（``_changes`` 標 ``rollback``：登錄模型換到較舊的版本）寫「改回較舊的 vX」，不寫成「新版本」；也不寫
    「已刪除」（版本號變小也可能是登錄檔從備份還原，這裡查不到；刪除由版本時間軸交代，規格 §11 D1）。"""
    live = mode == "stream"
    texts = []
    for ch in changes:
        if ch["item"] == "stop_gap_minutes":
            when = _short(ch.get("updated_at") or at)
            src = {"line": "本線設定", "global": "全系統預設"}.get(str(ch.get("to_source")), "")
            tail = ("：從之後的新資料起用新門檻（連續超標次數用新門檻從前幾段重算）；之前已評的時段維持原判" if live else
                    "：已用新門檻重新評分；改門檻前已判過的時段維持原待辦，不回溯開新案")
            texts.append(f"本線停機門檻於 {when} 由 {float(ch['from']):g} 改為 {float(ch['to']):g} 分鐘"
                         + (f"（{src}）" if src else "") + ("" if opening else tail))
        elif ch["item"] == "validity" and (ch.get("from_rule"), ch.get("from")) == (ch.get("to_rule"), ch.get("to")):
            # A8（b1，設計 §3.5-G）：只有「不檢查卡值」例外變了（規則與倍數相同）
            texts.append(_exempt_note(ch) + ("" if opening else (
                "：之後的新資料用新設定判斷；之前已評過的段不重算" if live else
                "：已用新設定重新評分；之前評過分的時段維持原待辦；之前因卡值無法判讀、這次評得到的時段若持續異常，"
                "會補開待辦（標「補評歷史資料」）")))
        elif ch["item"] == "validity":  # A7（GAP-R1.1.1.2-a，設計 §3.5-G）：卡值檢查的規則或倍數改了
            to = float(ch.get("to") or 0)
            if ch.get("added") or ch.get("removed"):  # A8：同時改了例外（同一個 epoch 的說明一起寫）
                texts.append(_exempt_note(ch))
            if ch.get("from_rule") is None:  # 升級後第一次（升級前每個時段都評過分，沒有因卡值而沒評過的時段）
                head = f"系統更新：開始檢查儀表卡值（卡值倍數 {to:g}）"
                tail = ("。之前已評過的段不重算" if live else
                        "，已重新評分；之前已判過的時段維持原待辦，不回溯開新案")
            elif ch.get("from_rule") != ch.get("to_rule"):
                note = validity.RULE_NOTES.get(str(ch.get("to_rule")))  # S1：白話寫改了什麼（沒有說明的版本照原字）
                head = (f"系統更新：卡值檢查規則改版（{note}；{ch.get('from_rule')}→{ch.get('to_rule')}，卡值倍數 {to:g}）"
                        if note else
                        f"系統更新：卡值檢查規則改版（{ch.get('from_rule')}→{ch.get('to_rule')}，卡值倍數 {to:g}）")
                tail = ("。之前已評過的段不重算" if live else
                        "，已重新評分；之前評過分的時段維持原待辦；之前無法判讀、這次評得到的時段若持續異常，會補開待辦")
            else:
                # 靜態線：無法判讀的窗沒評過分、不算判過（_scored_windows），新倍數在原本灰的時段判出的持續異常照開、
                # 在第一次接手的範圍內標補評（Q-M2）——調大倍數正是誤判的出路，不能寫「不回溯開新案」（Rule 12）
                when = _short(ch.get("updated_at") or at)
                head = f"卡值倍數於 {when} 由 {float(ch.get('from') or 0):g} 改為 {to:g} 倍"
                tail = ("：之後的新資料用新倍數判斷；之前已評過的段不重算" if live else
                        "：已用新倍數重新評分；之前評過分的時段維持原待辦；之前因卡值無法判讀、這次評得到的時段若持續"
                        "異常，會補開待辦（標「補評歷史資料」）")
            texts.append(head + ("" if opening else tail))
        elif ch["item"] == "model" and ch.get("rollback"):
            head = f"{_short(at)} 起改回較舊的 {ch['to']} 評分（原 {ch['from']}）"
            tail = (f"：之後的新資料用 {ch['to']} 評分（連續超標次數用 {ch['to']} 從前幾段重算），已評過的時段不重算；"
                    "同一段異常併入原待辦，不另開" if live else
                    f"：已用 {ch['to']} 把這份資料整份重新評分；同一段資料若仍異常，併入原待辦，不另開")
            texts.append(head + ("" if opening else tail))
        elif ch["item"] == "model":
            tail = ("：之後的新資料用新版本評分（連續超標次數用新版本從前幾段重算）；同一段異常併入原待辦，不另開" if live else
                    "：同一段資料若仍異常，併入原待辦，不另開")
            texts.append(f"{_short(at)} 起改用 {ch['to']} 評分（原 {ch['from']}）" + ("" if opening else tail))
        elif ch["item"] == "stream":
            texts.append(f"{_short(at)} 起改收新的資料流（" + ("從指定的時間之後重新開始收" if ch.get("action") == "rebase"
                                                          else "改了資料來源設定，從已收到的時間之後接續") + "）")
        elif ch["item"] == "binding":
            texts.append(f"{_short(at)} 起改用資料管理的使用版本 r{ch['to']}（原 {ch['from']}）")
        elif ch["item"] == "mode":
            texts.append(f"{_short(at)} 起評分方式改為「{_MODE_ZH.get(ch['to'], ch['to'])}」")
        elif ch["item"] == "dataset":
            texts.append(f"{_short(at)} 起改評資料「{ch['to']}」（原「{ch['from']}」）")
        elif ch["item"] == "grades":
            texts.append(f"{_short(at)} 起只評資料管理宣告的產品 {'、'.join(ch.get('to') or [])}"
                         + ("" if opening else "；其他產品的時段不評分、不開待辦"))
    if reason == "first" or not texts:
        return None
    return "；".join(texts) + (_OPENED_TAIL if opening else "")


def _changes(old: dict, new: dict) -> list[dict]:
    out = []
    if old.get("mode") != new.get("mode"):
        out.append({"item": "mode", "from": old.get("mode"), "to": new.get("mode")})
    om, nm = old.get("model") or {}, new.get("model") or {}
    if om.get("id") != nm.get("id") and new.get("model"):
        item = {"item": "model", "from": om.get("label") or "（無）", "to": nm.get("label")}
        if (om.get("kind", "model") == nm.get("kind", "model") == "model" and om.get("version") is not None
                and nm.get("version") is not None and int(nm["version"]) < int(om["version"])):
            item["rollback"] = True  # A7：登錄模型換到較舊的版本（退回；或登錄檔從備份還原成較舊的狀態）
        out.append(item)
    if old.get("dataset") != new.get("dataset") and new.get("dataset"):
        out.append({"item": "dataset", "from": old.get("dataset"), "to": new.get("dataset")})
    ow, nw = old.get("workspace") or {}, new.get("workspace") or {}
    if nw and ow.get("binding_id") != nw.get("binding_id"):
        out.append({"item": "binding", "from": f"r{ow['revision']}" if ow else "原登錄版本", "to": nw.get("revision")})
    if new.get("mode") == "stream" and old.get("mode") == "stream" and old.get("stream_id") != new.get("stream_id"):
        out.append({"item": "stream", "from": old.get("stream_id"), "to": new.get("stream_id"),
                    "action": (new.get("binding") or {}).get("action")})
    os_, ns = old.get("settings") or {}, new.get("settings") or {}
    if new.get("mode") == old.get("mode") and new.get("mode") in ("static", "stream") and \
            float(os_.get("stop_gap_minutes", 0)) != float(ns.get("stop_gap_minutes", 0)):
        out.append({"item": "stop_gap_minutes", "from": os_.get("stop_gap_minutes"), "to": ns.get("stop_gap_minutes"),
                    "from_source": os_.get("stop_gap_source"), "to_source": ns.get("stop_gap_source"),
                    "updated_at": ns.get("stop_gap_updated_at")})
    # A8（b1）：「不檢查卡值」例外比欄的集合（舊 epoch 沒有這個鍵＝沒有例外，與 [] 相同、不產生項目）
    o_ex = {str(r.get("column")): r for r in os_.get("stuck_exempt") or []}
    n_ex = {str(r.get("column")): r for r in ns.get("stuck_exempt") or []}
    if new.get("mode") == old.get("mode") and new.get("mode") in ("static", "stream") and (
            (os_.get("validity_rule"), os_.get("stuck_multiplier")) != (ns.get("validity_rule"), ns.get("stuck_multiplier"))
            or set(o_ex) != set(n_ex)):
        resolved = {r.get("id"): r for r in ns.get("stuck_exempt_resolved") or []}
        out.append({"item": "validity", "from_rule": os_.get("validity_rule"), "to_rule": ns.get("validity_rule"),
                    "from": os_.get("stuck_multiplier"), "to": ns.get("stuck_multiplier"),
                    "updated_at": ns.get("stuck_multiplier_updated_at"),
                    "added": [n_ex[c] for c in sorted(set(n_ex) - set(o_ex))],
                    # 解除的人與理由：新 epoch 讀到的已解除紀錄（依編號對到）；對不到 → None（說明句寫讀不到）
                    "removed": [{"column": c, "id": o_ex[c].get("id"),
                                 "resolved": resolved.get(o_ex[c].get("id"))} for c in sorted(set(o_ex) - set(n_ex))]})
    if new.get("mode") == "stream" and ns.get("grades_rule") and (
            os_.get("grades_rule") != ns.get("grades_rule") or os_.get("grades") != ns.get("grades")):
        out.append({"item": "grades", "from": os_.get("grades"), "to": ns.get("grades")})
    return out


def _reason(changes: list[dict]) -> str:
    items = {c["item"] for c in changes}
    for item, reason in (("mode", "mode_changed"), ("binding", "binding_changed"), ("model", "model_changed"),
                         ("stream", "stream_changed")):
        if item in items:
            return reason
    return "settings_changed"


def _family(epoch: dict | None) -> str:
    """epoch 的評分系列：即時資料流（stream）一系；固定資料回播（static）與資料管理報告（workspace）一系。
    套用版本又綁了來源的線（D2b）兩系同時進行：各自比對「上一個同系 epoch」，不會每輪互相換 epoch。"""
    return "stream" if (epoch or {}).get("mode") == "stream" else "replay"


def resolve_epoch(con, key: str, digest: str, body: dict, now: str) -> dict:
    """§6.4：digest 相同 → 沿用目前 epoch；不同或沒有 → 新 epoch（寫一次不改），記變了哪一項與白話說明。
    epoch 記這條線當時的停機門檻、來源與設定版本（``policy_version`` 只記錄、不進 digest）。比對對象＝同一系
    （``_family``）的上一個 epoch；這一系第一次、但這條線之前用別的方式評過 → 記「評分方式改變」。
    ``body["start_row"]``＝新 epoch 從資料流哪一列開始（stream；其餘 0）。"""
    epochs = _epochs(con, key)
    mine = [e for e in epochs if _family(e) == _family(body)]
    cur = mine[-1] if mine else None
    if cur is not None and cur.get("settings_digest") == digest:
        return cur
    base = cur if cur is not None else (epochs[-1] if epochs else None)
    changes = _changes(base, body) if base is not None else []
    reason = "first" if base is None else _reason(changes)
    ep = {**body, "id": uuid4().hex, "line_key": key, "settings_digest": digest, "seq": len(epochs) + 1,
          "started_at": now, "reason": reason, "previous_epoch_id": (base or {}).get("id"), "changes": changes,
          "start_row": int(body.get("start_row") or 0)}
    ep["note"] = _epoch_note(reason, changes, now, mode=body.get("mode"))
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
    max_windows: int = 120
    down: dict = field(default_factory=dict)   # 本輪已連不上的資料來源（網址或資料夾 → 原因；§4.6 同來源斷路）
    fetch: Any = None                          # API 抓取函式（None＝ingest.http_fetch；測試注入）
    environ: Any = None                        # 讀 API 金鑰的環境變數（None＝本行程的 os.environ）


def run_once(models_dir: Any, data_dir: Any, *, now: Any = None, only: str | None = None,
             max_windows_per_line: int = 120, fetch: Any = None, environ: Any = None, budget_s: float | None = None,
             interactive: bool = False) -> RunReport:
    """跑一輪（全部依賴可注入；不 chdir、不 import frontend）。``only``＝只處理這條線（網頁「立即檢查這條線」）。

    ``max_windows_per_line``＝stream 模式每條線每輪最多評幾段（剩下的下一輪接著評，不跳窗；Rule 6）；``fetch``／
    ``environ`` 給 API 來源（批次 7；None＝urllib 與本行程的環境變數）。收資料一律不重試、逾時 ``MONITOR_TIMEOUT_S``
    （30 秒）；``interactive``＝網頁「立即檢查」：逾時 ``INTERACTIVE_TIMEOUT_S``（10 秒），不受收資料失敗的退避限制
    （人主動要求）。
    ``budget_s``＝本輪時間預算（None＝監控間隔 × 0.5；interactive 不設預算）：超過後其餘的線本輪不處理，下一輪優先。"""
    models_dir, data_dir = str(models_dir), str(data_dir)
    if isinstance(max_windows_per_line, bool) or not isinstance(max_windows_per_line, int) or max_windows_per_line < 1:
        raise ValueError("max_windows_per_line 必須是正整數")
    lock = file_lock(_lock_path(data_dir), blocking=False)
    try:
        lock.__enter__()
    except LockBusy:
        return RunReport(None, EXIT_BUSY, "busy", message="另一個自動監控正在執行，這次沒有做任何事（等它跑完即可）。")
    try:
        return _run_locked(models_dir, data_dir, now=now, only=only, budget_s=budget_s, interactive=interactive,
                           max_windows=max_windows_per_line, fetch=fetch, environ=environ)
    finally:
        lock.__exit__(None, None, None)


def _run_locked(models_dir: str, data_dir: str, *, now: Any, only: str | None, budget_s: float | None,
                interactive: bool, max_windows: int = 120, fetch: Any = None, environ: Any = None) -> RunReport:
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
                              run_id=run_id, ws=ws, only=only, budget_s=budget_s, interactive=interactive,
                              max_windows=max_windows, fetch=fetch, environ=environ)
        except Exception as exc:  # noqa: BLE001 —— 逐線隔離以外的錯誤：這一輪記為失敗，不能留成「執行中」（Rule 12）
            log.exception("自動監控本輪意外中止")
            fatal = {"code": UNEXPECTED,
                     "message": f"程式發生沒有預期的錯誤（{type(exc).__name__}：{exc}），本輪中止。完整原因見紀錄檔："
                                f"{log_path(data_dir)}"}
            return _finish(con, report, run, t0, fatal=fatal)


def _run_lines(con, report: RunReport, run: dict, t0: float, *, models_dir: str, data_dir: str, started: str,
               run_id: str, ws: ReplayWorkspace, only: str | None, budget_s: float | None,
               interactive: bool, max_windows: int = 120, fetch: Any = None, environ: Any = None) -> RunReport:
    """已寫入「執行中」紀錄之後的一輪本體（讀登錄與設定 → 逐線處理）；任何未預期的錯誤由呼叫端記為失敗。"""
    registry = os.path.join(models_dir, "registry.json")
    fatal = None
    try:
        store = AssetStore(registry)
        processes = store.list_processes()
        pstate = policy.read(data_dir)
        # A8（b1）：儀表例外紀錄讀不到 → 本輪不評分（不能假裝沒有例外，也不能拿掉例外照評；與判斷規則損壞同一類）
        instrument_faults.read(data_dir)
        st = storage.inspect(storage.context(models_dir, data_dir))
        bad = [i for i in st.issues if i.code in _FATAL_STORAGE]
        if bad:
            fatal = {"code": bad[0].code, "message": f"{bad[0].title}（{bad[0].detail}）"}
    except RegistryUnreadable as exc:
        fatal = {"code": "registry_unreadable", "message": str(exc)}
    except policy.PolicyUnreadable as exc:
        fatal = {"code": "policy_unreadable", "message": str(exc)}
    except instrument_faults.FaultsUnreadable as exc:
        fatal = {"code": "faults_unreadable", "message": str(exc)}
    if fatal is not None:
        log.error("自動監控本輪無法開始：%s", fatal["message"])
        return _finish(con, report, run, t0, fatal=fatal)
    interval = float(pstate["values"]["monitor_interval_minutes"]["value"])
    budget = budget_s if budget_s is not None else (None if interactive else interval * 60 * 0.5)
    c = _Ctx(models_dir, data_dir, registry, os.path.join(models_dir, "incidents.json"), started, run_id, pstate,
             st, ws, store, con, interactive, SourceCatalog(data_dir), max_windows, fetch=fetch, environ=environ)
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
    source = _collect(c, binding, key=key, ref=ref, eff=eff) if binding else None
    if head:
        out = _workspace_line(c, p, ref, key, eff, head)
        if binding is None or source is None:
            return out
        # D2b（使用者裁決 Q-M1 (b)、stopgap §8.1-4）：套用的線綁了即時來源 → 用工作區模型評新資料；依檢查報告開的
        # 待辦（D6）照舊（上面已同步）
        try:
            scorer = _workspace_scorer(c, p)
        except (ValueError, OSError, KeyError) as exc:
            return _line_error(c, key, ref, "config", f"資料管理套用的版本無法讀取，新資料這輪不評分：{exc}")
        return _stream_line(c, p, ref, key, eff, binding, source, scorer, report=out)
    model = c.store.current_model(p["id"])
    if model is None:
        if source is not None:
            return _collect_only_line(c, ref, key, source)
        body = {"line": ref, "line_key": key, "mode": "idle",
                "last": {"at": c.now, "run_id": c.run_id, "ok": True, "stage": "idle", "message": NO_MODEL}}
        _write_line(c.con, key, body, c.now)
        return {"ok": True, "failed": False, "mode": "idle", "message": NO_MODEL}
    if binding is not None and source is not None:  # 批次 6：有現役模型又綁了來源 → 用現役模型評收進來的新資料
        return _stream_line(c, p, ref, key, eff, binding, source, _model_scorer(c, model))
    return _static_line(c, p, ref, key, eff, model)


# ---------------------------------------------------------------- 收資料（批次 5，P1-4 檔案部分）

def _stream_progress(c: _Ctx, stream_id: str) -> dict:
    """資料流游標上的收資料進度（連續失敗次數、最後一次成功、最近一次錯誤）；讀不到 → 空 dict（由收資料本身報錯）。"""
    assert c.sources is not None
    try:
        return c.sources.stream_info(stream_id)
    except (SourceError, sqlite3.Error, OSError):
        return {}


def _next_try(c: _Ctx, info: dict) -> datetime | None:
    """§4.6 退避：連續失敗 n ≥ 3 次後，下次嘗試＝最近一次失敗 + 監控間隔 × 2^(n−3)（上限 60 分鐘，暫定）；否則 None。"""
    n = int(info.get("consecutive_failures") or 0)
    at = _dt((info.get("last_error") or {}).get("at"))
    if n < BACKOFF_AFTER or at is None:
        return None
    interval = float(c.pstate["values"]["monitor_interval_minutes"]["value"])
    return at + timedelta(minutes=min(BACKOFF_CAP_MINUTES, interval * 2 ** (n - BACKOFF_AFTER)))


def _source_key(c: _Ctx, binding: dict) -> str:
    """§4.6「同一個資料來源」：檔案來源＝同一個資料夾（不同的設定指到同一個共用資料夾也算）；API＝同一個網址（各線複製
    設定、只改參數時也算同一個）；讀不到設定＝同一份設定。"""
    assert c.sources is not None
    spec = binding.get("spec") or {}
    try:
        conn = c.sources.spec(spec["id"], spec.get("revision")).get("connection") or {}
    except (SourceError, KeyError, sqlite3.Error, OSError):
        conn = {}
    if conn.get("folder"):
        return f"folder:{os.path.normcase(os.path.normpath(str(conn['folder'])))}"
    if conn.get("url"):
        parts = urlsplit(str(conn["url"]))
        return f"url:{parts.scheme.lower()}://{parts.netloc.lower()}{parts.path}"
    return f"spec:{spec.get('id') or ''}"


def _collect(c: _Ctx, binding: dict, *, key: str, ref: dict, eff: dict) -> dict:
    """向這條線綁定的資料來源收一次新資料（§6.5-1）。自動監控一律不在同一輪重試（下一輪就是重試；§4.6）。
    回傳寫進線狀態的摘要（抓取細節只在資料流的抓取紀錄，線狀態存它的 ``ingest_run_id`` 參照；§4.2）。

    §4.6 斷路與退避：同一個資料來源設定本輪第一次「連不上」之後，其他共用它的線本輪略過（不再各等一次）；連續失敗
    3 次後依 ``_next_try`` 退避（網頁「立即檢查」不受限）。略過也是這條線本輪收資料失敗（ok=False），不是「沒有新資料」；
    之前已收、還沒評的資料照評（§6.5-1）。

    GAP-R1.1.2.3：兩個出口都把資料停送的摘要放進 ``out["outage"]``（``_track_outage``；略過的種類只當參數傳、不存）。"""
    assert c.sources is not None
    sid = binding["stream_id"]
    spec_id = _source_key(c, binding)
    base = {"stream_id": sid, "binding_id": binding["id"], "binding_revision": binding["revision"],
            "spec": binding.get("spec"), "machine": binding.get("machine"), "at": c.now}
    info = _stream_progress(c, sid)
    nxt = _next_try(c, info)
    skip, skip_kind = None, None
    if spec_id and spec_id in c.down:
        skip, skip_kind = f"收資料失敗（暫時）：同一個資料來源本輪已連不上，略過（{c.down[spec_id]}）", "down"
    elif nxt is not None and not c.interactive and (_dt(c.now) or nxt) < nxt:
        fails = int(info.get("consecutive_failures") or 0)
        ok_at = info.get("last_success_at")
        skip = (f"收資料失敗（暫時）：連續失敗 {fails} 次，下次 {_short(nxt.isoformat())} 再試；最後一次成功："
                f"{_short(ok_at) if ok_at else '從未成功'}")
        skip_kind = "backoff"
    if skip is not None:
        out = {**base, "ok": False, "status": "skipped", "ingest_run_id": None, "new_rows": 0,
               "watermark": info.get("watermark"), "newest_data_ts": info.get("watermark"), "message": skip,
               "error": {"code": "skipped", "message": skip, "retryable": True}, "notices": [], "removed_head": None,
               "truncated": None, "corrections": {}, "late_rows": 0, "suspected_excursion": [], "invalid_text": [],
               "pending": info.get("pending") or {}, "elapsed_s": 0.0,
               "consecutive_failures": int(info.get("consecutive_failures") or 0),
               "last_success_at": info.get("last_success_at"), "next_try_at": nxt.isoformat() if nxt else None}
        out["outage"] = _track_outage(c, key, ref, eff, binding, info, out, skip=skip_kind)
        return out
    res = c.sources.ingest_once(sid, now=c.now, registry_path=c.registry, retries=0, fetch=c.fetch, environ=c.environ,
                                timeout_s=INTERACTIVE_TIMEOUT_S if c.interactive else MONITOR_TIMEOUT_S,
                                reader="網頁（立即檢查）" if c.interactive else "自動監控")
    after = _stream_progress(c, sid) if not res.ok else {}
    fails = int(after.get("consecutive_failures") or 0)
    if res.ok:
        got = collect_text(res.new_rows, res.pending)  # 有檔還在寫或沒讀完時不寫「沒有新資料」（第二輪驗證）
        message = f"收資料：{got}；已收到 {_short(res.watermark_after) if res.watermark_after else '（尚無資料）'}"
    else:
        err = res.error or {}
        nth = f"（第 {fails} 次）" if fails else ""
        what = ("暫時連不上" if err.get("code") == "unavailable" else "暫時失敗" if err.get("retryable") else "需要處理") + nth
        message = f"收資料失敗：{what}：{err.get('message')}"
        if err.get("code") == "unavailable" and spec_id:
            c.down[spec_id] = err.get("message") or "連不上"
    nxt = _next_try(c, after) if not res.ok else None
    if nxt is not None:
        message += f"；連續失敗 {fails} 次，下次 {_short(nxt.isoformat())} 再試"
    out = {**base, "ok": res.ok, "status": res.status, "ingest_run_id": res.run_id, "new_rows": res.new_rows,
           "watermark": res.watermark_after, "newest_data_ts": res.newest_data_ts, "message": message,
           "error": res.error, "notices": list(res.notices), "removed_head": res.removed_head,
           "truncated": res.truncated, "corrections": {k: v for k, v in res.corrections.items() if k != "examples"},
           "late_rows": res.late_rows, "suspected_excursion": list(res.suspected_excursion),
           "invalid_text": list(res.invalid_text), "pending": res.pending, "elapsed_s": res.elapsed_s,
           "consecutive_failures": fails, "last_success_at": after.get("last_success_at") if after else c.now,
           "next_try_at": nxt.isoformat() if nxt else None}
    out["outage"] = _track_outage(c, key, ref, eff, binding, info, out, skip=None)
    return out


# ---------------------------------------------------------------- 資料停送事件（GAP-R1.1.2.3-a）

OUTAGE_NO_CURSOR = "這一輪讀不到資料流游標，停送無法判斷"
# 停送前最後一段（與「過期」那一句同一套字；R0.4.1-b 改狀態表用字時只改這一處，兩句一起換）
_VERDICT_ZH = {"alarm": "持續告警", "pending": "待確認（單次超標）", "healthy": "健康", "unavailable": "無法判讀"}
_OUTAGE_SUMMARY_KEYS = ("id", "since", "since_kind", "last_data_ts", "last_data_kind", "detected_at")


def _outage_summary(ev: dict) -> dict:
    """停送中的線狀態摘要（補-4 S1）：只放開事件時固定下來的值，不放經過時間或失敗次數（產線頁 60 秒簽名不能每輪變）。"""
    last = (ev.get("causes") or [{}])[-1]
    th = ev.get("threshold") or {}
    return {"open": True, **{k: ev.get(k) for k in _OUTAGE_SUMMARY_KEYS}, "cause": last.get("kind"),
            "cause_code": last.get("code"), "threshold_minutes": float(th.get("minutes") or 0),
            "stop_gap_minutes": float(th.get("stop_gap_minutes") or 0),
            "interval_minutes": float(th.get("interval_minutes") or 0)}


def _outage_cause(out: dict, info: dict, skip: str | None) -> tuple[str, str | None]:
    """這一輪沒收到新資料的原因（§3.1）：連得上但沒有新資料／連不上（或因此被略過）／其他收資料失敗（附錯誤代碼）。
    退避略過輪依游標記的最後錯誤代碼分類（退避可能是設定或資料錯誤造成的，不能一律說成連不上）。"""
    if skip == "down":  # c.down 只在 unavailable 時登記
        return "unreachable", "unavailable"
    if skip == "backoff":
        code = (info.get("last_error") or {}).get("code")
    elif out.get("ok"):
        return "no_new_data", None
    else:
        code = (out.get("error") or {}).get("code")
    return ("unreachable", "unavailable") if code == "unavailable" else ("fetch_failed", code)


def _outage_sample_seconds(c: _Ctx, binding: dict) -> float | None:
    """宣告的取樣間隔：綁定契約；沒有時用資料來源設定的欄位對應（建立資料來源時必填）。讀不到 → None（不猜）。"""
    contract = binding.get("contract") or {}
    if contract.get("sample_seconds"):
        return float(contract["sample_seconds"])
    assert c.sources is not None
    spec = binding.get("spec") or {}
    try:
        mapping = c.sources.spec(spec["id"], spec.get("revision")).get("mapping") or {}
    except (SourceError, KeyError, sqlite3.Error, OSError):
        return None
    return float(mapping["sample_seconds"]) if mapping.get("sample_seconds") else None


def _track_outage(c: _Ctx, key: str, ref: dict, eff: dict, binding: dict, info: dict, out: dict, *,
                  skip: str | None) -> dict:
    """GAP-R1.1.2.3-a §3.1：這一輪有沒有收到新資料（到達時間，不看資料時間）→ 開、追加原因或結束這條線的停送事件；
    回傳線狀態的停送摘要（補-4 的五種形狀）。``info``＝本輪收資料「之前」讀的資料流游標（讀不到＝{}）；``skip``＝本輪
    略過收資料的種類（``down``／``backoff``／None；只當參數，不存檔）。讀寫失敗（資料庫、資料流、檔案、格式）降級成
    ``{"open": None, "error": …}`` 並寫紀錄檔，不讓這條線本輪失敗；其他例外照舊由 ``_process_line_safe`` 記成失敗。"""
    try:
        return _track_outage_unsafe(c, key, ref, eff, binding, info, out, skip=skip)
    except (sqlite3.Error, SourceError, OSError, ValueError) as exc:
        log.warning("資料停送紀錄無法更新（%s）：%s", key, exc)
        return {"open": None, "error": f"{type(exc).__name__}: {exc}"}


def _track_outage_unsafe(c: _Ctx, key: str, ref: dict, eff: dict, binding: dict, info: dict, out: dict, *,
                         skip: str | None) -> dict:
    assert c.sources is not None
    sid = binding["stream_id"]
    arrived = bool(out.get("ok")) and int(out.get("new_rows") or 0) > 0
    row = c.con.execute("SELECT id, body FROM monitor_outages WHERE line_key=? AND closed_at IS NULL",
                        (key,)).fetchone()
    if row is not None:  # 有停送中：收到新資料就結束；沒收到就看原因有沒有變（只在改變時追加）
        ev = json.loads(row["body"])
        if arrived:
            _close_outage(c, key, eff, info, out, sid, ev)
            return {"open": False}
        kind, code = _outage_cause(out, info, skip)
        last = (ev.get("causes") or [{}])[-1]
        if (last.get("kind"), last.get("code")) != (kind, code):
            ev["causes"] = list(ev.get("causes") or []) + [{"kind": kind, "code": code, "at": c.now}]
            with c.con:
                c.con.execute("UPDATE monitor_outages SET body=? WHERE id=?", (_json(ev), ev["id"]))
        summary = _outage_summary(ev)
        if not info:
            summary["error"] = OUTAGE_NO_CURSOR
        return summary
    gap = float(eff["value"])
    every = _outage_sample_seconds(c, binding)
    if stop_gap_conflict(pd.DataFrame(), stop_gap_minutes=gap, sample_seconds=every) is not None:
        # 門檻不大於取樣間隔：每兩筆之間都會開關一次，紀錄沒有意義（與 sources.stop_gap_conflict 同一條規則）
        return {"open": False, "not_tracked": "stop_gap_conflict", "sample_seconds": float(every or 0),
                "stop_gap_minutes": gap}
    if arrived:
        return {"open": False}
    if not info:
        return {"open": False, "error": OUTAGE_NO_CURSOR}
    since, since_kind = info.get("last_new_data_at"), "last_arrival"
    if not since:  # 綁定（或改綁）之後一直沒收到：從綁定的時間起算（綁定紀錄是真實時間）
        since, since_kind = binding.get("at"), "bound_at"
    interval = float(c.pstate["values"]["monitor_interval_minutes"]["value"])
    now_dt, since_dt = _dt(c.now), _dt(since)
    if now_dt is None or since_dt is None or (now_dt - since_dt) <= timedelta(minutes=gap + interval):
        return {"open": False}
    last_ts, last_kind = info.get("watermark"), "stream"
    if not last_ts and binding.get("predecessor_stream_id"):  # 新資料流還沒有資料：取改綁前那條資料流的水位
        last_ts = _stream_progress(c, str(binding["predecessor_stream_id"])).get("watermark")
        last_kind = "before_rebind"
    kind, code = _outage_cause(out, info, skip)
    ev = {"schema": 1, "id": uuid4().hex, "line": ref, "line_key": key,
          "source": {"kind": "x_stream", "stream_id": sid, "binding_id": binding.get("id"),
                     "title": (binding.get("spec") or {}).get("title")},
          "since": since, "since_kind": since_kind, "last_data_ts": last_ts or None,
          "last_data_kind": last_kind if last_ts else None,
          "threshold": {"minutes": gap + interval, "stop_gap_minutes": gap, "stop_gap_source": eff.get("source"),
                        "stop_gap_updated_at": eff.get("updated_at"), "interval_minutes": interval,
                        "policy_version": int(c.pstate.get("version", 0))},
          "detected_at": c.now, "detected_run_id": c.run_id, "detected_ingest_run_id": out.get("ingest_run_id"),
          "causes": [{"kind": kind, "code": code, "at": c.now}],
          "recovered_at": None, "recovered_run_id": None, "recovered_ingest_run_id": None, "recovered_stream_id": None,
          "first_data_ts_after": None, "data_gap_minutes": None, "recovery_stop_gap_minutes": None, "backfilled": None,
          "recovery_note": None}
    with c.con:
        c.con.execute("INSERT INTO monitor_outages VALUES (?,?,?,?,?)", (ev["id"], key, c.now, None, _json(ev)))
    return _outage_summary(ev)


def _close_outage(c: _Ctx, key: str, eff: dict, info: dict, out: dict, sid: str, ev: dict) -> None:
    """恢復（§3.1）：記下發現收到新資料的那一輪、恢復後第一筆資料（本輪新列的第一列；資料流依資料時間遞增追加）、資料
    本身的時間斷了多久，並用**恢復那一輪**這條線的停機門檻（與切段同一個值）判斷停送期間的資料後來有沒有補到。"""
    assert c.sources is not None
    first_after: str | None = None
    gap_min: float | None = None
    backfilled: bool | None = None
    gap = float(eff["value"])
    if info.get("rows") is not None:  # 讀不到收資料前的游標時不猜哪一列是第一筆新資料
        r = int(info["rows"])
        frame = c.sources.stream(sid, ()).frame(r, r + 1)
        if len(frame):
            first_after = pd.Timestamp(frame["timestamp"].iloc[0]).isoformat()
    a, b = _dt(ev.get("last_data_ts")), _dt(first_after)
    if a is not None and b is not None:
        gap_min = round((b - a).total_seconds() / 60.0, 2)
        backfilled = gap_min < gap
    note = None
    prev = _line_row(c.con, key)
    upd, now_dt = _dt(prev[2] if prev else None), _dt(c.now)
    interval = float(c.pstate["values"]["monitor_interval_minutes"]["value"])
    if upd is not None and now_dt is not None and (now_dt - upd) > timedelta(minutes=interval * STALL_FACTOR):
        note = (f"自動監控在 {_short(upd.isoformat())} 到 {_short(now_dt.isoformat())} 之間沒有處理這條產線，"
                "實際恢復時間可能更早。")
    ev.update(recovered_at=c.now, recovered_run_id=c.run_id, recovered_ingest_run_id=out.get("ingest_run_id"),
              recovered_stream_id=sid, first_data_ts_after=first_after, data_gap_minutes=gap_min,
              recovery_stop_gap_minutes=gap if gap_min is not None else None, backfilled=backfilled,
              recovery_note=note)
    with c.con:
        c.con.execute("UPDATE monitor_outages SET closed_at=?, body=? WHERE id=?", (c.now, _json(ev), ev["id"]))


def outages(data_dir: Any, line_ref: dict, *, limit: int = 20) -> dict:
    """這條線的資料停送紀錄（唯讀）：停送中的排最前，其餘依寫入先後新到舊（不用 ISO 文字比時間：注入的時間可能時差寫法
    不同）。資料庫或停送表不存在 → ``tracked=False``（自動監控更新後還沒執行過；不是「沒有停送」）；讀不到 → ``error``。"""
    try:
        key = line_key(line_ref)
        with _ro(data_dir) as con:
            if con is None or con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitor_outages'"
                                          ).fetchone() is None:
                return {"tracked": False, "items": [], "error": None}
            rows = con.execute("SELECT body FROM monitor_outages WHERE line_key=? "
                               "ORDER BY (closed_at IS NULL) DESC, rowid DESC LIMIT ?", (key, int(limit))).fetchall()
        return {"tracked": True, "items": [json.loads(r["body"]) for r in rows], "error": None}
    except (sqlite3.Error, OSError, ValueError) as exc:
        return {"tracked": True, "items": [], "error": f"{type(exc).__name__}: {exc}"}


_OUTAGE_CAUSE_CLAUSE = {"no_new_data": "", "unreachable": "；連不上資料來源",
                        "fetch_failed": "；收資料失敗，原因見『收資料』那一行"}
_OUTAGE_CAUSE_NOTICE = {"no_new_data": "連得上資料來源，但沒有新資料（可能是停機，或來源停止匯出）",
                        "unreachable": "連不上資料來源（見「收資料」那一行）",
                        "fetch_failed": "收資料失敗（見「收資料」那一行）"}
_OUTAGE_NEXT_STEP = {"no_new_data": "請負責資料匯出的人確認來源是否還在匯出（計畫停機可以不處理）",
                     "unreachable": "請確認這台電腦連得到資料來源（共用資料夾或 API）；錯誤見產線頁「資料來源」的「收資料」"
                                    "那一行",
                     "fetch_failed": "收資料失敗：原因見產線頁「資料來源」的「收資料」那一行"}


def outage_text(summary: dict, *, kind: str, evidence_time: Any = None, fmt: Any = _short) -> str:
    """資料停送的所有畫面字句（GAP-R1.1.2.3 §3.4、補-6；畫面不自己組字）。``kind``：``reason``（首頁與產線頁的理由）、
    ``notice``（只收資料的線的小字）、``next_step``（首頁建議下一步）、``headline``（產線頁上方與「完整趨勢」的摘要）；
    其他值是程式錯誤（ValueError）。``fmt``＝時間寫法：monitor 層用 ``_short``，畫面層傳 ``workbench.shown_time``。停送前
    最後一段只從 ``summary["before"]`` 經 ``_VERDICT_ZH`` 取（呼叫端不能傳別的字進來）。只含開事件時固定的時間與設定值，
    不含經過時間。"""
    def t(value: Any) -> str:
        return fmt(value) or "未記錄"
    cause = str(summary.get("cause") or "no_new_data")
    verdict = _VERDICT_ZH.get(str(summary.get("before")))
    if kind == "next_step":
        return _OUTAGE_NEXT_STEP.get(cause, _OUTAGE_NEXT_STEP["fetch_failed"])
    if kind == "headline":
        if verdict is None:
            return "資料停送，目前狀態未知"
        return f"資料停送，目前狀態未知（停送前最後一段：{verdict}，資料時間 {t(evidence_time)}）"
    if kind not in ("reason", "notice"):
        raise ValueError(f"未知的資料停送字句種類：{kind}")
    last = summary.get("last_data_ts")
    if summary.get("since_kind") == "bound_at":
        label = "改綁前最後一筆" if summary.get("last_data_kind") == "before_rebind" else "最後一筆資料"
        head = (f"資料停送：{t(summary.get('since'))} 綁定（或改綁）資料來源之後一直沒有收到資料"
                + (f"（{label} {t(last)}）" if last else ""))
    else:
        head = f"資料停送：{t(summary.get('since'))} 起沒有收到新資料（最後一筆資料 {t(last)}"
    if kind == "notice":
        if summary.get("since_kind") != "bound_at":
            head += "）"
        return (f"{head}；超過這條產線的停機門檻 {float(summary.get('stop_gap_minutes') or 0):g} 分鐘＋自動監控間隔 "
                f"{float(summary.get('interval_minutes') or 0):g} 分鐘。原因："
                f"{_OUTAGE_CAUSE_NOTICE.get(cause, _OUTAGE_CAUSE_NOTICE['fetch_failed'])}。")
    clause = _OUTAGE_CAUSE_CLAUSE.get(cause, _OUTAGE_CAUSE_CLAUSE["fetch_failed"])
    if summary.get("since_kind") == "bound_at":
        return f"{head}{clause}。現在的狀態未知。"
    return f"{head}{clause}）。現在的狀態未知" + (f"；停送前最後一段：{verdict}。" if verdict else "。")


def _collect_only_line(c: _Ctx, ref: dict, key: str, source: dict) -> dict:
    """綁了資料來源、沒有現役模型的線（M24）：只收資料。燈號灰色、文字寫明「不評分、不開待辦」——不能看起來像在監控。"""
    ok = bool(source["ok"])
    message = COLLECT_ONLY + (f"（{source['message']}）" if ok else f"這一輪{source['message']}")
    body = {"line": ref, "line_key": key, "mode": "stream", "source": source,
            "scoring": {"state": "no_active_model", "text": "未進行——這條線還沒有現役模型，自動監控只收資料、不評分、不開待辦。"},
            "light": {"tone": "gray", "state": "collect_only", "text": "只收資料（不評分）"},
            "last": {"at": c.now, "run_id": c.run_id, "ok": ok, "stage": "collect" if ok else "source",
                     "message": message, "ingest_run_id": source["ingest_run_id"]}}
    outage = source.get("outage") or {}
    if outage.get("open") is True:  # GAP-R1.1.2.3 §3.4-B：只收資料的線首頁不是即時燈號，靠小字（只在停送中放）
        body["notices"] = [outage_text(outage, kind="notice")]
    _write_line(c.con, key, body, c.now)
    return {"ok": ok, "failed": not ok, "mode": "stream", "collect_only": True, "new_rows": source["new_rows"],
            "message": message}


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


def _validity_settings(vctx: dict, pstate: dict) -> dict:
    """A7：epoch settings 的卡值檢查設定（static、stream 才加；套用線依檢查報告，不加、不換 epoch）。"""
    return {"validity_rule": validity.RULE, "stuck_multiplier": float(vctx["multiplier"]),
            "stuck_multiplier_updated_at": ((pstate.get("values") or {}).get("stuck_multiplier") or {}).get("updated_at"),
            # A8（b1）：這個 epoch 生效的「不檢查卡值」例外（_changes 比欄的集合）與已解除的紀錄（說明句寫解除人與理由）
            "stuck_exempt": list(vctx.get("exempt_records") or []),
            "stuck_exempt_resolved": list(vctx.get("exempt_resolved") or [])}


def _exempt_key(vctx: dict) -> list:
    """A8（b1）：評分摘要最後加的例外項——**只在有例外時才加**（比照 TF-3 的 grades 規則標記）：沒有例外的線摘要與 A7
    相同，部署 b1 後不換 epoch（無條件加 [] 會讓每條線部署後第一輪都無聲換 epoch：靜態線整份重評、資料流倒回 k−1 段）。"""
    ex = sorted(str(c) for c in vctx.get("exempt") or [])
    return [ex] if ex else []


# ---------------------------------------------------------------- static 模式

def _static_line(c: _Ctx, p: dict, ref: dict, key: str, eff: dict, model: dict) -> dict:
    dataset = p["dataset"]
    path = os.path.join(c.models_dir, model["path"])
    label = f"v{model['version']}"
    vctx = validity_context.context(c.data_dir, ref, pstate=c.pstate)  # A7：卡值檢查（規則版本與倍數進摘要）
    digest = _digest(["static", model["id"], dataset, float(eff["value"]), SEGMENT_RULE, validity.RULE,
                      float(vctx["multiplier"]), *_exempt_key(vctx)])
    epoch = resolve_epoch(c.con, key, digest, {
        "line": ref, "mode": "static", "dataset": dataset,
        "model": {"id": model["id"], "version": model["version"], "label": label, "path": model["path"],
                  "created_at": model.get("created_at")},
        "settings": {**_settings(eff, c.pstate), **_validity_settings(vctx, c.pstate)},
        "policy_version": int(c.pstate.get("version", 0))}, c.now)
    version, carry = _state(c.con, epoch["id"])
    new_scores = 0
    if not carry.get("scored"):
        tl = demo.score_timeline(path, dataset, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"],
                                 line_name=p.get("display_name"), validity=vctx)
        pts = timeline_points(tl)
        _reentry_stamp_static(pts, tl)  # P1-6 B：回來段原因一起存（之後任何一輪開案都讀得到）
        tag_map = demo.tag_map_for(c.models_dir, dataset)
        for ep in incident_episodes(pts, "process"):  # 只對每個期間的最嚴重窗下鑽一次（Rule 6）；worst 是 pts 裡的同一個 dict
            w = ep["worst"]
            w["detail"] = demo.incident_detail(path, dataset, w["start"], w["end"], tag_map=tag_map, validity=vctx)
        until_ts, until_row = data_until(pts + [{"end": tl.get("data_until_row"), "end_ts": tl.get("data_until_ts")}])
        first = next((t for t in (_dt(x.get("start_ts")) for x in pts) if t is not None), None)
        conflict = (tl.get("stop_gap_conflict") or {}).get("message")
        carry = {"scored": True, "data_until_ts": until_ts, "data_until_row": until_row,
                 "judged": {"from_ts": first.isoformat() if first else None, "until_ts": until_ts, "from_row": 0,
                            "until_row": until_row, "data_key": f"static|{dataset}",
                            "windows": _scored_windows(pts, rows=True)},
                 "window": tl.get("window"), "persistence_k": tl.get("persistence_k"),
                 "model_version": tl.get("model_version"), "stop_gap_conflict": conflict, "n_windows": len(pts),
                 "validity": tl.get("validity")}  # A7：門檻與取樣間隔（儀表問題紀錄用；假時間線沒有 → None）
        version = _put_state(c.con, epoch["id"], version, carry, [(int(x["start"]), x) for x in pts])
        new_scores = len(pts)
    points = _scores(c.con, epoch["id"])
    items = _reentry_items(c, key, points, k=int(carry.get("persistence_k") or 2), stream=False)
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
                                                                  "n_layers_consistent": 0, "direction": None},
                            reentry_items=items)
    notices = []
    if unverified:
        notices.append(f"這條線的現役模型 {label} 是以「{activation.PERFORMANCE_UNVERIFIED}」啟用的現役模型"
                       f"（抓不抓得到偏移沒有驗證過；{model.get('activated_by') or '未記錄'} 啟用）：照常評分、開待辦，每件待辦標「"
                       f"{activation.PERFORMANCE_UNVERIFIED}」；沒有告警不代表沒有偏移。")
    if carry.get("stop_gap_conflict"):
        notices.append(carry["stop_gap_conflict"])
    notices += exempt_notice(vctx.get("exempt_records"))  # A8（b1，T-KF7）：例外生效中一直提醒
    # A7（§3.13(1)）：「儀表問題紀錄」＝這一輪的整份時間線點（新 epoch 整份重評：舊版本期間、目前模型沒有的欄照抄上一輪）
    prev = _line_row(c.con, key)
    vinfo = carry.get("validity") or {}
    th_s = vinfo.get("thresholds")
    cols_s = list((th_s or {}).get("columns") or {})
    quality = validity.quality_summary(
        points, thresholds=th_s, sample_seconds=vinfo.get("sample_seconds"), scope="static",
        previous=(prev[1] if prev else {}).get("quality"),
        monitored=(lambda _pt: set(cols_s)) if cols_s else None,
        current={"columns": cols_s, "label": label} if cols_s else None)
    return _finish_line(c, key, ref, epoch, eff, points, carry, result, mode="static", new_scores=new_scores,
                        extra={"notices": notices, "quality": quality})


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
                                     tag_map=demo.tag_map_for(c.models_dir, report["source_dataset"]),
                                     validity=validity_context.context(c.data_dir, binding.get("line"),
                                                                       pstate=c.pstate))
            if d["top_cause"] == "(見窗下鑽)":
                return fallback
            conf = float(pt.get("confidence") or 0.0)
            return {**d, "confidence": conf, "severity": severity_of(health, conf, int(d["n_layers_consistent"]))}
        bundle = c.ws._model(artifact)
        _rec, frame = c.ws.read_snapshot(report["snapshot_id"])
        fmap = report["declaration"]["feature_map"]
        rows = frame.set_index("source_row").loc[list(pt["source_rows"])]
        if len(rows) != len(pt["source_rows"]):  # W1b：多檔合併的資料版本原檔列號會重複（.loc 會把各檔同列號的列都取進來）；對不上就不猜
            raise ValueError("報告的原檔列號在這份資料版本裡對不到唯一的列")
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
                "n_layers_consistent": layers,
                # L3（§3.1）：資料欄名＝這份資料版本的欄位對應（報告的模型欄名與資料欄名可能不同）
                "direction": direction_of(m.mean_, m.std_, X, cols.index(top), variable=top, column_name=top,
                                          data_column=fmap[top]),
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
    # A8（b1）：套用的線也能標例外（資料管理重新檢查時生效），首頁同樣一直提醒（綁了來源時 _stream_line 濾掉這句、由
    # _finish_stream 寫，不重複）
    notices += exempt_notice(validity_context.context(c.data_dir, ref, pstate=c.pstate).get("exempt_records"))
    return _finish_line(c, key, ref, epoch, eff, points, carry, result_sync, mode="workspace", new_scores=new_scores,
                        extra={"notices": notices, "workspace": {"report_id": report.get("id"),
                                                                 "report_title": report.get("title"),
                                                                 "revision": binding["revision"], "prefix": prefix,
                                                                 "report_stop_gap_minutes": report_gap}})


# ---------------------------------------------------------------- stream 模式（批次 6；§6.3、§6.5）

@dataclass
class TailSeg:
    """``tail_segments`` 的結果（§6.3）。

    - ``seg``：長度 n、給 ``poll_once(segments=…)`` 的段號：c0（＝cursor−1）之前填 −2（poll_once 不會讀到）、不適用的列
      −1、其餘 ≥ 1。段號只在尾段內有意義（poll_once 只比「這一窗」與「上一列」是否同段）。
    - ``starts``：每列是否開始一個新段（停機、換產品／機台／模式／生產段、適用與否改變）；c0（上一列）本身記 False。
    - ``frame``：c0..n−1 的資料（原始列號在 ``row`` 欄，時間在 ``timestamp``，UTC）。
    - ``carry_start_ts``：c0 那一列所屬段的開始時間（上一輪承接；真正的第一列沒有上一列 → None）。"""

    seg: np.ndarray
    starts: np.ndarray
    frame: pd.DataFrame
    c0: int
    carry_start_ts: str | None

    def ts(self, row: int) -> str | None:
        """第 row 列的資料時間（UTC ISO）；不在尾段內 → None。"""
        i = int(row) - self.c0
        if i < 0 or i >= len(self.frame):
            return None
        return pd.Timestamp(self.frame["timestamp"].iloc[i]).isoformat()

    def segment_start_ts(self, row: int) -> str | None:
        """第 row 列所屬段的開始時間：尾段內最後一個 ≤ row 的段起點；尾段內沒有 → 沿用承接值。"""
        hits = np.flatnonzero(self.starts[self.c0:int(row) + 1])
        return self.ts(self.c0 + int(hits[-1])) if hits.size else self.carry_start_ts


def tail_segments(src: Any, *, cursor: int, n: int, stop_gap_minutes: float, sample_seconds: float | None, grades: Any,
                  steady_only: bool, carry: dict | None) -> TailSeg:
    """尾段分段（§6.3；Rule 6：只讀 cursor−1 之後的列，O(新列數)，不隨資料流長度變慢）。

    - **上一列**：cursor > 0 → 資料流真實的第 cursor−1 列（不受 epoch 起點限制：換模型、改門檻不會造出假的段起點）；
      cursor == 0 且 ``carry["last_row"]``（接續前一條資料流，D-7）→ 用它當虛擬上一列；否則沒有上一列（第一列＝段起點）。
    - 分段規則與時間線、首頁、資料管理同一套：``applicable_mask``（模型適用產品；有 mode 欄時只有穩態適用，D-10）＋
      ``segment_ids``（換產品等類別、停機缺口 ≥ 停機門檻）。**一律傳綁定契約的取樣間隔**：尾段只有幾列時（例如停機
      前後各一列），不傳就會用尾段時間差的中位數，把停機長度誤當成取樣間隔（E4）。
    - 段號只決定「相鄰兩列是否同段」，所以從 cursor−1 算與從頭算，在 cursor 之後的分段完全相同（M1）。"""
    cursor, n = int(cursor), int(n)
    c0 = cursor - 1 if cursor > 0 else 0
    frame = src.frame(c0, n).reset_index(drop=True)
    last = (carry or {}).get("last_row") if cursor == 0 else None
    work = frame
    if last and len(frame):
        head = pd.DataFrame({"row": [-1], "timestamp": pd.to_datetime([last["timestamp"]], utc=True),
                             **{k: [last.get(k)] for k in _SEGMENT_KEYS}})
        work = pd.concat([head, frame[["row", "timestamp", *_SEGMENT_KEYS]]], ignore_index=True)
    ids: np.ndarray = np.zeros(0, dtype=int)
    flag: np.ndarray = np.zeros(0, dtype=bool)
    if len(work):
        applicable = applicable_mask(work, grades, steady_only=steady_only)
        ids = segment_ids(work, stop_gap_minutes=stop_gap_minutes, sample_seconds=sample_seconds, applicable=applicable)
        flag = np.zeros(len(work), dtype=bool)
        flag[1:] = ids[1:] != ids[:-1]
    if last and len(frame):
        ids, flag = ids[1:], flag[1:]
    elif len(flag):
        flag[0] = cursor == 0  # 真正的第一列是段起點；c0＝上一列時它是不是段起點看承接值
    seg: np.ndarray = np.full(n, -2, dtype=int)
    seg[c0:] = np.where(ids >= 0, ids + 1, -1)
    starts: np.ndarray = np.zeros(n, dtype=bool)
    starts[c0:] = flag
    carry_ts = (carry or {}).get("segment_start_ts") if (cursor > 0 or last) else None
    return TailSeg(seg, starts, frame, c0, carry_ts)


class _View:
    """資料流的固定長度檢視（``poll_once`` 的 DataSource）：長度固定為本輪開始評分時的列數（評分途中資料流再長大也不影響
    本輪，``segments`` 的長度永遠對得上）；資料管理套用版本的模型欄名經欄位對應讀資料流的欄（D2b）。"""

    def __init__(self, src: Any, n: int, x_columns: Any):
        self._src, self._n = src, int(n)
        self.x_columns = tuple(x_columns)
        self.source_id = src.source_id

    def __len__(self) -> int:
        return self._n

    def x_slice(self, start: int, end: int) -> np.ndarray:
        return self._src.x_slice(int(start), min(int(end), self._n))

    def frame(self, start: int = 0, end: int | None = None) -> pd.DataFrame:
        return self._src.frame(int(start), self._n if end is None else min(int(end), self._n))


def _model_scorer(c: _Ctx, model: dict) -> dict:
    """現役模型（registry）當評分者。"""
    return {"kind": "model", "id": model["id"], "version": model.get("version"), "label": f"v{model['version']}",
            "path": model["path"], "abs": os.path.join(c.models_dir, model["path"]), "record": model,
            "feature_map": None, "unverified": activation.is_unverified(model), "binding_id": None}


def _workspace_scorer(c: _Ctx, p: dict) -> dict:
    """資料管理套用的版本當評分者（D2b）：該份檢查報告用的模型（候選或原模型）與欄位對應；一律「效能未驗證」。"""
    view = c.ws.current(c.registry, p["id"])
    binding, report = view["binding"], view["report"]
    role = (binding.get("evidence") or {}).get("role") or "reference"
    artifact = report["artifacts"][role]
    decl = report.get("declaration") or {}
    fmap = decl.get("feature_map") or None
    product = str(decl.get("product") or "").strip() or None
    # TF-3 (d)：驗證報告不知道宣告的產品就不知道該評哪些時段 → 這條線錯誤，不評（不退回評所有產品）。r0（原登錄版本
    # 快照，evidence kind＝baseline）的報告本來就沒有宣告 → product＝None，照舊用原登錄模型的口徑（審查 must）
    if product is None and (binding.get("evidence") or {}).get("kind") != "baseline":
        raise ValueError("檢查報告沒有宣告的產品")
    return {"kind": "workspace", "id": binding["id"], "version": binding["revision"],
            "label": f"工作區 r{binding['revision']}（{'候選模型' if role == 'candidate' else '原模型'}）",
            "path": artifact["path"], "abs": str(c.ws.root / artifact["path"]), "artifact": artifact, "record": None,
            "feature_map": dict(fmap) if fmap else None, "unverified": True, "binding_id": binding["id"],
            "prefix": evidence_label(binding.get("evidence"), report), "product": product}


def _load_scorer(c: _Ctx, scorer: dict) -> Any:
    """載入評分模型（指紋重放驗證；讀不到或不符 → 拋出＝這條線錯誤，不退回舊 epoch；§6.4）。"""
    if scorer["kind"] == "workspace":
        return c.ws._model(scorer["artifact"])
    from .bundle import load
    return load(scorer["abs"])


def _scorer_grades(bundle: Any, scorer: dict, window: int) -> list | None:
    """模型適用的產品（§6.4 grades）：資料管理套用的版本（``kind="workspace"``、有宣告的產品）一律回 ``[宣告的產品]``
    （TF-3 (d)；r0 沒有宣告，照舊）；有 ``applicable_products`` 就用；舊登錄模型用 ``_timeline_scope`` 同一規則（訓練列
    的產品）算一次（只在建新 epoch 時）；算不出來 → None（不排除任何產品，與時間線相同）。"""
    if scorer["kind"] == "workspace" and scorer.get("product"):  # TF-3 (d)：套用的線只評宣告的產品（和同一條線的
        return [str(scorer["product"])]                          # 檢查報告一致；模型自己的適用產品不用）；r0 照舊
    prods = getattr(bundle, "applicable_products", None)
    if prods:
        return sorted(str(x) for x in prods)
    record = scorer.get("record") or {}
    if scorer["kind"] != "model" or not getattr(bundle, "training_rows", None) or not record.get("dataset"):
        return None
    try:
        from ..adapters import registry
        ds, _gt = registry.build(record["dataset"])
        grades, _thin = demo.model_grades_of(bundle, ds.frame, window)
    except Exception:  # noqa: BLE001 —— 只是決定適用產品；算不出來就不排除（畫面照常揭露）
        return None
    return [str(g) for g in grades] if grades else None  # 資料流的產品欄存成文字：一律用文字比對（存檔前後一致）


def _last_row(c: _Ctx, stream_id: str) -> dict | None:
    assert c.sources is not None
    try:
        return c.sources.stream(stream_id, []).last_row_info()
    except (SourceError, sqlite3.Error, OSError, ValueError):
        return None


def _stream_plan(c: _Ctx, cur: dict | None, binding: dict, window: int, k: int, scoring_key: str) -> dict:
    """新的 stream epoch 從哪裡開始（§6.4）、承接什麼（§6.3），以及主代理裁定的重算起點。

    - 同一條資料流（換模型、改門檻）：從舊 epoch 的游標接續（已評的不重評）；新設定從游標往前 k−1 窗重算連續計數
      （與首頁 ``_current_window`` 同算法）——那幾窗只用來算計數，不存、不開案。
    - 接續的另一條資料流（改資料夾等，D-7）：從新資料流第 0 列開始，上一列＝舊資料流最後一列；模型與設定都沒變時連續計數
      承接（同一套設定已評過那些列），否則從 0 起算。
    - 第一次、或 ``rebase``（從指定時間重新開始收）：另起一條資料流鏈，從 0 開始。

    舊 epoch「已評到的位置」＝它的游標與它的起點取較大者：一輪都沒評過的 epoch（第一輪就被停機門檻衝突或契約不符擋下）
    游標還停在重算起點（起點往前 k−1 窗），拿它當接續點會把已評過、已存過的窗再存一次（第 2 輪驗證者）。
    承接 ``synced_until_ts``（之前的 epoch 已把哪個資料時間以前結束的期間寫成待辦；``sync_incidents`` 據此不再改寫）。"""
    sid = binding["stream_id"]
    continuing = bool(binding.get("continues_from_ts")) and binding.get("action") != "rebase"
    if cur is None:
        carry: dict = {}
        if continuing and binding.get("predecessor_stream_id"):
            last = _last_row(c, binding["predecessor_stream_id"])
            if last:
                carry["last_row"] = last
        return {"start_row": 0, "state": RunnerState(cursor=0), "carry": carry, "chain_id": uuid4().hex}
    _v, pcarry = _state(c.con, cur["id"])
    prun = _runner(c.con, cur["id"]) or RunnerState(cursor=int(cur.get("start_row") or 0))
    # A7：卡值的連續筆數（validity_runs）也在這裡承接；新 epoch 游標往前移時列號對不上 → _stream_line 改走回看
    keep = {x: pcarry[x] for x in ("segment_start_ts", "last_row", "reentry_acc", "validity_runs") if pcarry.get(x)}
    synced = _synced_until(pcarry)
    if synced:
        keep["inherited_synced_until_ts"] = synced
    reached = max(int(prun.cursor), int(cur.get("start_row") or 0))
    if cur.get("stream_id") == sid:
        old = reached
        m = min(max(int(k) - 1, 0), old // int(window))
        return {"start_row": old, "state": RunnerState(cursor=old - m * int(window)), "carry": keep,
                "chain_id": cur.get("chain_id") or uuid4().hex}
    if continuing and binding.get("predecessor_stream_id") == cur.get("stream_id"):
        carry = {"segment_start_ts": pcarry.get("segment_start_ts")}
        if pcarry.get("reentry_acc"):  # P1-6 B：換線原因累加器跨資料流承接（列號從 0 重來，_reentry_fold 處理）
            carry["reentry_acc"] = pcarry["reentry_acc"]
        if synced:
            carry["inherited_synced_until_ts"] = synced
        last = _last_row(c, cur["stream_id"])
        if last:
            carry["last_row"] = last
            behind = int(last["row"]) + 1 - reached
            if behind > 0:
                carry["unscored_previous_rows"] = behind
            runs = pcarry.get("validity_runs") or {}
            if behind == 0 and runs and all(int((v or {}).get("row", -2)) == int(last["row"]) for v in runs.values()):
                # A7：舊資料流評到最後一列 → 新資料流第 0 列接著算卡值（列號變 −1）；換了模型時整列的參數集合對不上，
                # _stream_line 改走回看（§3.9(6)）
                carry["validity_runs"] = validity.rebase_state(runs, int(last["row"]) + 1)
        count = int(prun.consecutive_alarm) if cur.get("scoring_key") == scoring_key else 0
        return {"start_row": 0, "state": RunnerState(cursor=0, consecutive_alarm=count),
                "carry": {**carry, "carried_count": count}, "chain_id": cur.get("chain_id") or uuid4().hex}
    return {"start_row": 0, "state": RunnerState(cursor=0), "carry": {}, "chain_id": uuid4().hex}


def _clean_score(s: Any) -> dict:
    """``asdict(WindowScore)``，把 numpy 的布林與數值換成 JSON 原生型別（否則存檔時會變成字串 "False"——非空字串為真）。
    健康度取 4 位、子分數取 3 位小數，與時間線（``score_timeline``）的點同一個寫法：待辦比較嚴重度時用的是存下來的值，
    位數不同會把同一段每輪都當成「更嚴重」而多記一筆歷程。"""
    body = asdict(s)
    body["health_index"] = None if s.health_index is None else round(float(s.health_index), 4)
    body["subscores"] = {k: round(float(v), 3) for k, v in (s.subscores or {}).items()}
    body["hard_gates"] = {k: bool(v) for k, v in (s.hard_gates or {}).items()}
    body["fwer"] = {k: float(v) for k, v in s.fwer.items()} if s.fwer else None
    body["raw_alarm"] = None if s.raw_alarm is None else bool(s.raw_alarm)
    body["persisted_alarm"] = bool(s.persisted_alarm)
    body["consecutive"] = int(s.consecutive)
    return body


def _window_body(bundle: Any, s: Any, tail: TailSeg, columns: list[str], *, stream_id: str, epoch: dict, scorer: dict,
                 tag_map: dict, stop_gap: float, vsrc: Any = None) -> dict:
    """每段分數（§6.7）：``asdict(WindowScore)``＋資料時間、新段旗標、所屬段開始時間、資料的產品；評過分的段另有
    SPE／T²／GSI 平均與可信度（與時間線同欄位），超標段另有層、RBC 排行前 5、主因偏高偏低（§6.5-5，與證據頁同一算法）；
    因儀表值無效而無法判讀的段指名參數與原檔位置（M11）。A7：卡值、資料來源凍結的欄另加種類與起點（``vsrc``＝本輪的
    ``validity.ValiditySource``）；純無效值的欄維持 ``{rows, source_refs}``（與 HEAD 逐位元相同）。"""
    from .alarms import build_alarm_event
    part = tail.frame.iloc[s.start - tail.c0:s.end - tail.c0]
    start_ts, end_ts = tail.ts(s.start), tail.ts(s.end - 1)
    body = _clean_score(s)
    body.update(stream_id=stream_id, epoch_id=epoch["id"], model_label=scorer["label"],
                model={"kind": scorer["kind"], "path": scorer["path"], "feature_map": scorer.get("feature_map")},
                stop_gap_minutes=stop_gap, start_ts=start_ts, end_ts=end_ts, ts=start_ts, evaluated_at=end_ts,
                new_segment=bool(tail.starts[s.start]), segment_start_ts=tail.segment_start_ts(s.start),
                data_product=str(part["grade_label"].iloc[0]) if len(part) else None)
    if s.status == "not_applicable":
        return body
    st = vsrc.stair_detail(s.start, s.end) if vsrc is not None else {}  # S1：階梯（不算卡值）；兩種段都寫，有內容才寫
    if st:
        body["stair_inputs"] = st
    X = part[columns].to_numpy(dtype=float)
    if s.status == "unavailable":
        if "nonfinite_input" in (s.reasons or []):
            bad = {}
            for j, col in enumerate(columns):
                rows = np.flatnonzero(~np.isfinite(X[:, j]))
                if rows.size:
                    bad[col] = {"rows": int(rows.size), "source_refs": [str(part["source_ref"].iloc[i]) for i in rows[:3]]}
            extra = vsrc.detail(s.start, s.end) if vsrc is not None else {}
            for col, item in extra.items():
                if item.get("kind") not in validity.QUALITY_KINDS:
                    continue
                refs = [str(part["source_ref"].iloc[r - s.start]) for r in vsrc.flagged_rows_of(col, s.start, s.end)[:3]]
                bad[col] = {"rows": item["rows"], "source_refs": refs,
                            **{k: item[k] for k in ("kind", "kinds", "since_ts", "since_exact", "since_row", "value")}}
            body["invalid_inputs"] = bad
        return body
    m = bundle.health.mspc_
    body.update(spe_mean=round(float(m.spe(X).mean()), 4), t2_mean=round(float(m.t2(X).mean()), 4),
                gsi_mean=round(float(m.gsi(X).mean()), 4), confidence=round(float(bundle.health.confidence(X)), 4))
    body["evidence_id"] = hashlib.sha256((str(getattr(bundle, "model_id", bundle.created_at)) + stream_dataset_name(stream_id)
                                          + str(s.start) + str(s.end) + str(start_ts)).encode()
                                         + np.ascontiguousarray(X).tobytes()).hexdigest()
    if s.raw_alarm:
        ev = build_alarm_event(bundle, s, X)
        cols = list(bundle.x_columns)
        body["top"] = [[str(tag_map.get(v, v)), round(float(sc), 4)] for v, sc in ev.top_contributors[:5]]
        body["layers"] = {k: bool(v) for k, v in ev.layer_unhealthy.items()}
        if ev.top_contributors:
            raw = ev.top_contributors[0][0]
            j = cols.index(raw)  # L3（§3.1）：資料欄名＝這一段實際讀的資料流欄（columns 與模型欄位同序）
            body["direction"] = direction_of(m.mean_, m.std_, X, j, variable=str(tag_map.get(raw, raw)), column_name=raw,
                                             data_column=columns[j])
    return body


def _stream_detail(w: dict) -> dict:
    """待辦主因（§7.3）：取這一段已存的 RBC 排行、層與偏高偏低（評分時已用與證據頁同一算法算好，不重算）。"""
    top = w.get("top") or []
    layers = w.get("layers") or {}
    return {"top_cause": str(top[0][0]) if top else "(見窗下鑽)",
            "top_contributors": [[str(v), float(sc)] for v, sc in top],
            "n_layers_consistent": sum(1 for k in ("L1", "L2", "L4") if layers.get(k)),
            "direction": w.get("direction"), "confidence": w.get("confidence")}


def _merge_judged(judged: dict | None, bodies: list[dict], stream_id: str) -> dict:
    """這個 epoch 真的評過分的窗（逐輪累加；與 ``_scored_windows`` 同口徑，相鄰的區間接起來）。"""
    out = dict(judged or {"from_ts": None, "until_ts": None, "from_row": None, "until_row": None,
                          "data_key": f"stream|{stream_id}", "windows": []})
    wins = [dict(x) for x in out.get("windows") or []]
    for rng in _scored_windows(bodies, rows=True):
        if wins and wins[-1].get("until_row") == rng["from_row"]:
            wins[-1].update(until_ts=rng["until_ts"], until_row=rng["until_row"])
        else:
            wins.append(rng)
    out["windows"] = wins
    if wins:
        out.update(from_ts=wins[0]["from_ts"], from_row=wins[0]["from_row"], until_ts=wins[-1]["until_ts"],
                   until_row=wins[-1]["until_row"])
    return out


def _chain_points(con, key: str, chain_id: str | None, *, since: datetime | None = None) -> list[dict]:
    """同一條資料流鏈（D-7 接續的前後資料流）所有 stream epoch 的已存分數，依資料時間串接（§7.1）。``since``＝只讀
    結束時間不早於它的段（回看範圍；Rule 6）。"""
    eps = [e for e in _epochs(con, key) if _family(e) == "stream" and e.get("chain_id") == chain_id]
    if not eps:
        return []
    seq = {e["id"]: int(e.get("seq", 0)) for e in eps}
    sql = "SELECT body FROM monitor_scores WHERE epoch_id IN (" + ",".join("?" * len(eps)) + ")"
    args: list = [e["id"] for e in eps]
    if since is not None:
        sql += " AND json_extract(body, '$.end_ts') >= ?"
        args.append(since.astimezone(timezone.utc).isoformat())
    out = [json.loads(r["body"]) for r in con.execute(sql, args).fetchall()]
    floor = datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=lambda x: (_dt(x.get("start_ts")) or floor, seq.get(x.get("epoch_id"), 0), int(x.get("start") or 0)))
    return out


def _stream_since(carry: dict, *, window: int, k: int, every: float | None) -> datetime | None:
    """同步待辦要讀的分數從哪裡開始（§7.1 回看範圍）：最新資料時間往回 30 天與最早一個未結束期間的開始取較早者，再往前
    留 k+1 段的餘裕（一段異常剛好跨過邊界時仍看得到它的開頭）。這個 epoch 還沒完整同步過 → None（整條鏈都讀）。"""
    if not carry.get("synced_all"):
        return None
    latest = _dt(carry.get("data_until_ts"))
    if latest is None:
        return None
    start = latest - LOOKBACK
    opened = _dt(carry.get("open_since_ts"))
    if opened is not None:
        start = min(start, opened)
    margin = timedelta(seconds=(k + 1) * window * every) if every else timedelta(days=1)
    return start - margin


def _reentry_fold(carry: dict, *, stream_id: str, cursor: int, start_row: int, tail: TailSeg, stored: list,
                  bodies: list[dict], upto: int, stop_gap_minutes: float, stop_gap_source: str | None) -> dict:
    """P1-6 B（設計 §4.6）：把這一輪評到的列折疊進換線原因累加器，並在每段分數寫 ``segment_reentry``（評分當下的原因與
    當時的停機門檻）。回傳新的累加器（存 carry["reentry_acc"]）。失敗 → 記 log、這一輪的段不寫原因、累加器重設為未知
    ——只少換線原因與加註，評分與開案照常（D-10）。

    ``cursor``＝評分前的游標；``start_row``＝epoch 的起點；``upto``＝評分後的游標（只折疊到真的評到的列：積壓時下一輪
    重算尾段不會重複累加）。新 epoch 的重算窗（``s.start < start_row``）不在 ``stored`` 裡、不折疊（舊 epoch 已處理過）。"""
    raw = carry.get("reentry_acc")
    if not isinstance(raw, dict) or raw.get("v") != reentry.ACC_VERSION:
        acc = reentry.new_acc(stream_id, next_row=max(int(cursor), int(start_row)),
                              known=int(cursor) == 0 and not carry.get("last_row"))
    elif raw.get("stream_id") != stream_id:  # 接續的資料流（D-7）：列號從 0 重來，前一條的累加照承接
        acc = {**copy.deepcopy(raw), "stream_id": stream_id, "next_row": 0}
    else:
        acc = copy.deepcopy(raw)
    if int(acc["next_row"]) < int(tail.c0):  # 防衛：累加器落後於尾段（不該發生）→ 未知，不猜
        acc = reentry.new_acc(stream_id, next_row=max(int(cursor), int(start_row)), known=False)
    try:
        for s, body in zip(stored, bodies):
            reentry.fold(acc, tail.frame, tail.seg, tail.starts, tail.c0, upto=s.end,
                         stop_gap_minutes=stop_gap_minutes, stop_gap_source=stop_gap_source)
            reentry.stamp(body, acc)
            reentry.fold_window(acc, s.status, s.raw_alarm, s.persisted_alarm)
        reentry.fold(acc, tail.frame, tail.seg, tail.starts, tail.c0, upto=upto,
                     stop_gap_minutes=stop_gap_minutes, stop_gap_source=stop_gap_source)
    except Exception:  # noqa: BLE001 —— 換線原因只是附加資訊
        log.exception("換線回來原因的累加失敗（這一輪的段不記錄換線原因，評分與待辦照常）：%s", stream_id)
        for body in bodies:
            body.pop(reentry.BOUNDARY_KEY, None)
        acc = reentry.new_acc(stream_id, next_row=int(upto), known=False)
    return acc


def _reentry_stamp_static(pts: list[dict], tl: dict) -> None:
    """static（設計 §4.6）：把 score_timeline 算好的回來段原因依段號寫進要存的分數（只有回來段有，其他段 None）。
    score_timeline 沒有判定（reentry_unavailable：沒有訓練列、停機門檻衝突）→ 不寫鍵（不知道，不是「不是回來段」；D-1）。
    失敗 → 記 log、不寫（之後的開案只少加註）。"""
    if tl.get("reentry_unavailable"):
        return
    try:
        reentry.stamp_segments(pts, tl.get("reentries") or [])
    except Exception:  # noqa: BLE001
        log.exception("換線回來原因寫入失敗（static）")
        for p in pts:
            p.pop(reentry.BOUNDARY_KEY, None)


def _reentry_meta(epochs: list[dict], models: dict | None = None) -> dict[str, dict]:
    """每個 stream epoch 的判定 k 與證據等級（設計 §2.5：用評分那個 epoch 的模型）。models＝登錄的模型紀錄
    ``{id: record}``（None＝不讀登錄、一律未驗證；開案加註只用判定代碼，用不到證據等級）。資料管理套用版本當評分者
    → 效能未驗證（D2b）。"""
    out: dict[str, dict] = {}
    for e in epochs:
        k = int((e.get("settings") or {}).get("persistence_k") or 2)
        mi = e.get("model") or {}
        if models is None:
            ev = reentry.evidence_of(None, k=k)
        elif mi.get("kind") == "workspace":
            ev = reentry.evidence_of(None, activation_mode=activation.UNVERIFIED_MODE, k=k)
        else:
            rec = models.get(str(mi.get("id"))) or {}
            ev = reentry.evidence_of(rec.get("acceptance"), activation_mode=rec.get("activation_mode"), k=k)
        out[str(e["id"])] = {"k": k, "evidence": ev}
    return out


def _reentry_items(c: _Ctx, key: str, points: list[dict], *, k: int, stream: bool,
                   since: datetime | None = None) -> list[dict] | None:
    """開案加註用的回來段（只要判定代碼）。失敗 → 記 log、回 None（不加註，開案照常）。"""
    try:
        # 以 epoch id 查表（每個已存分數帶自己的 epoch_id），不需限定同一條鏈；_stream_view 只收同鏈是因為它順便算目前 epoch
        meta = _reentry_meta([e for e in _epochs(c.con, key) if _family(e) == "stream"]) if stream else None
        return reentry.reentries_from_scores(points, k=int(k), evidence=reentry.evidence_of(None, k=int(k)),
                                             stream=stream, epochs=meta, complete_after=since)["items"]
    except Exception:  # noqa: BLE001
        log.exception("換線回來判定失敗（開案不加註）：%s", key)
        return None


def _stream_line(c: _Ctx, p: dict, ref: dict, key: str, eff: dict, binding: dict, source: dict, scorer: dict,
                 report: dict | None = None) -> dict:
    """§6.5：綁了資料來源、有評分模型的線——用模型評收進來的新資料，存分數、同步待辦、寫線狀態。

    ``report``＝套用版本的線（D2b）同一輪依檢查報告同步待辦的結果（D6；照舊），併進這條線的摘要。"""
    assert c.sources is not None
    sid = binding["stream_id"]
    if report is not None:  # 依檢查報告同步時寫的提醒（例如報告與目前停機門檻不同）要留在線狀態上
        row = _line_row(c.con, key)
        report = {**report, "notices": [n for n in ((row[1] if row else {}).get("notices") or [])
                                        if "不會即時評分" not in n and "標了不檢查卡值" not in n]}  # A8：例外由下面寫
    bundle = _load_scorer(c, scorer)
    w = int(getattr(bundle, "window", None) or bundle.config.drift_window)
    k = int(resolve_persistence_k(bundle))
    fwer = bool(getattr(bundle, "compute_fwer", True))
    fmap = scorer.get("feature_map") or {}
    columns = [str(fmap.get(col, col)) for col in bundle.x_columns]
    contract = binding.get("contract") or {}
    every = float(contract["sample_seconds"]) if contract.get("sample_seconds") else None
    gap = float(eff["value"])
    model_info = {"id": scorer["id"], "kind": scorer["kind"], "version": scorer.get("version"), "label": scorer["label"],
                  "path": scorer["path"], "bundle_model_id": getattr(bundle, "model_id", None),
                  "created_at": bundle.created_at, "feature_map": scorer.get("feature_map")}
    # TF-3 (d)：只有「套用、有宣告產品」的線加規則標記；其他線（含 r0）摘要不變、升級後不換 epoch
    rule = [APPLIED_GRADES_RULE] if scorer["kind"] == "workspace" and scorer.get("product") else []
    vctx = validity_context.context(c.data_dir, ref, pstate=c.pstate)  # A7：卡值檢查（規則版本與倍數進摘要）
    scoring_key = _digest([scorer["kind"], scorer["id"], model_info["bundle_model_id"], w, w, k, fwer, gap, True,
                           SEGMENT_RULE, every, columns, *rule, validity.RULE, float(vctx["multiplier"]),
                           *_exempt_key(vctx)])
    digest = _digest(["stream", sid, scoring_key])
    fam = [e for e in _epochs(c.con, key) if _family(e) == "stream"]
    cur = fam[-1] if fam else None
    plan = None
    if cur is not None and cur.get("settings_digest") == digest:
        grades = (cur.get("settings") or {}).get("grades")
    else:
        grades = _scorer_grades(bundle, scorer, w)
        plan = _stream_plan(c, cur, binding, w, k, scoring_key)
    settings = {**_settings(eff, c.pstate), "window": w, "step": w, "persistence_k": k, "compute_fwer": fwer,
                "grades": grades, "steady_only": True, "sample_seconds": every,
                **({"grades_rule": APPLIED_GRADES_RULE} if rule else {}), **_validity_settings(vctx, c.pstate)}
    epoch = resolve_epoch(c.con, key, digest, {
        "line": ref, "mode": "stream", "stream_id": sid, "model": model_info, "scoring_key": scoring_key,
        "binding": {"id": binding["id"], "revision": binding["revision"], "action": binding.get("action"),
                    "spec": binding.get("spec")},
        "chain_id": (plan or {}).get("chain_id") or (cur or {}).get("chain_id"),
        "start_row": (plan or {}).get("start_row", 0), "carry_from": (cur or {}).get("id"),
        # A7：這個 epoch 的模型監看的資料欄（儀表問題紀錄判斷「換成不含它的版本」用；_changes 不看它）
        "columns": columns,
        "settings": settings, "policy_version": int(c.pstate.get("version", 0))}, c.now)
    version, carry = _state(c.con, epoch["id"])
    state = _runner(c.con, epoch["id"])
    if state is None:
        if plan is not None and version == 0:  # 新 epoch：先存起點與承接值（之後每輪都從這裡接，重算起點不會遺失）
            state, carry = plan["state"], dict(plan["carry"])
        else:
            state = RunnerState(cursor=int(epoch.get("start_row") or 0))
        version = _put_state(c.con, epoch["id"], version, carry, runner=state)
    problems = c.sources.contract_problems(binding, bundle, scorer.get("record"), columns=columns)
    if problems:
        return _stream_blocked(c, p, ref, key, eff, epoch, source, scorer, report, state="contract", failed=True,
                               message="契約不符，這條線不評分：" + "；".join(problems))
    base_src = c.sources.stream(sid, columns)
    n = len(base_src)
    if n < state.cursor:  # 資料流只增不改：變短＝被換成較舊的檔（例如從備份還原），不能拿錯位的列號接著評
        raise ValueError(f"資料流只有 {n} 列，比上次已評到的第 {state.cursor} 列還少（可能從備份還原了較舊的資料流），"
                         "自動監控不評分；請確認 HEALTH_INDEX_DATA_DIR 與資料流檔。")
    src = _View(base_src, n, bundle.x_columns)
    tail = tail_segments(src, cursor=state.cursor, n=n, stop_gap_minutes=gap, sample_seconds=every, grades=grades,
                         steady_only=True, carry=carry)
    cadence = stop_gap_conflict(tail.frame, stop_gap_minutes=gap, sample_seconds=every)
    if cadence is not None:  # 門檻不大於取樣間隔：每一筆都會被當成停機——不評分、不開案，講對原因（stopgap §3.5）
        text = stop_gap_conflict_message(cadence, gap, source=eff["source"],
                                         line_name=ref.get("display_name") or p.get("display_name"), short=True)
        return _stream_blocked(c, p, ref, key, eff, epoch, source, scorer, report, state="stop_gap_conflict",
                               failed=False, message=text,
                               conflict={"sample_seconds": cadence, "suggest": suggest_stop_gap_minutes(cadence)})
    if state.cursor == 0 and state.consecutive_alarm and len(tail.starts) and (tail.starts[0] or tail.seg[0] < 0):
        state = RunnerState(cursor=0, consecutive_alarm=0)  # 接續的資料流第一列就是新段（中間停機）：承接的計數歸零
    start_row = int(epoch.get("start_row") or 0)
    warm_left = max(0, (start_row - state.cursor) // w)
    # A7（§3.13(3)）：評分前的卡值檢查。承接值（上一輪最後評到那一列的狀態）每欄與整列都對得上 → 只讀新列；否則往前
    # 回看 K−1 列（換 epoch、升級後第一輪、改收新資料流；起點可能變「至少從」）
    th = validity.thresholds(bundle, vctx["multiplier"], columns=columns)
    seed = carry.get("validity_runs") or {}
    base_row = state.cursor - 1
    carried = all(int((seed.get(x) or {}).get("row", -2)) == base_row for x in [*columns, validity.ROW]) and \
        list((seed.get(validity.ROW) or {}).get("columns") or []) == columns
    lo = state.cursor if carried else max(0, state.cursor - validity.lookback(th))
    part = src.frame(lo, n)
    vf = validity.flags(part[columns].to_numpy(dtype=float), columns=columns, thresholds=th, ctx=vctx, first_row=lo,
                        timestamps=[pd.Timestamp(t).isoformat() for t in part["timestamp"]], seed=seed)
    vsrc = validity.ValiditySource(src, vf)
    scores, new_state = poll_once(bundle, vsrc, state, window=w, step=w, persistence_k=k, compute_fwer=fwer,
                                  max_windows_per_poll=c.max_windows + warm_left, segments=tail.seg)
    warm = [s for s in scores if s.start < start_row]
    stored = [s for s in scores if s.start >= start_row]
    if warm:  # 主代理裁定：重算的窗只用來算連續計數，不存、不開案；記下來供說明與追溯
        carry["warmup"] = {"from_row": int(warm[0].start), "windows": len(warm), "consecutive": int(warm[-1].consecutive)}
    tag_map = demo.tag_map_for(c.models_dir, p["dataset"])
    bodies = [_window_body(bundle, s, tail, columns, stream_id=sid, epoch=epoch, scorer=scorer, tag_map=tag_map,
                           stop_gap=gap, vsrc=vsrc) for s in stored]
    # P1-6 B（§4.6）：這一輪評到的列折疊進換線原因累加器，每段分數記評分當下的原因與當時門檻
    carry["reentry_acc"] = _reentry_fold(carry, stream_id=sid, cursor=state.cursor, start_row=start_row, tail=tail,
                                         stored=stored, bodies=bodies, upto=new_state.cursor, stop_gap_minutes=gap,
                                         stop_gap_source=eff["source"])
    if new_state.cursor - 1 >= tail.c0:
        carry["segment_start_ts"] = tail.segment_start_ts(new_state.cursor - 1)
    data_ts = tail.ts(n - 1) if n else carry.get("newest_data_ts", carry.get("data_until_ts"))
    backlog = max(0, (n - new_state.cursor) // w)
    # 主代理裁定：證據的「已讀到」＝游標。積壓還沒評完時只到這一輪真的評到的列（還沒評的積壓不算已讀到，否則積壓期間
    # 關案、之後才評到的超標全被當成關案前看過，紅框不出現）；積壓評完時含尾端湊不滿一段的列（原裁定）。
    until_row = n if backlog == 0 else int(new_state.cursor)
    until_ts = data_ts if backlog == 0 else (tail.ts(until_row - 1) or carry.get("data_until_ts"))
    carry.update(data_until_ts=until_ts, data_until_row=until_row, newest_data_ts=data_ts, stream_id=sid,
                 judged=_merge_judged(carry.get("judged"), bodies, sid),
                 n_windows=int(carry.get("n_windows") or 0) + len(bodies))
    if new_state.cursor - 1 >= lo:  # A7：承接值＝本輪真的評到的最後一列（尾端湊不滿一段的列下一輪才評），與游標同一次存
        carry["validity_runs"] = vf.state_at(new_state.cursor - 1)
    first = min((e for e in _epochs(c.con, key) if _family(e) == "stream"), key=lambda e: int(e.get("seq", 0)))
    if first["id"] == epoch["id"] and not carry.get("takeover_until_ts") and data_ts:
        carry["takeover_until_ts"] = data_ts  # Q-M2：第一次接手時已經在資料流裡的資料＝補評歷史資料
    version = _put_state(c.con, epoch["id"], version, carry, [(int(s.start), b) for s, b in zip(stored, bodies)],
                         runner=new_state)
    since = _stream_since(carry, window=w, k=k, every=every)
    points = _chain_points(c.con, key, epoch.get("chain_id"), since=since)
    items = _reentry_items(c, key, points, k=k, stream=True, since=since)
    evidence = {"source_mode": "stream", "model_key": scorer["id"], "model_label": scorer["label"],
                "model_version": bundle.created_at, "stream_id": sid, "epoch_id": epoch["id"], "stop_gap_minutes": gap,
                "data_source": (binding.get("spec") or {}).get("title")}
    if scorer["unverified"]:
        evidence[activation.EVIDENCE_FLAG] = True
    _v, first_carry = _state(c.con, first["id"])
    sync = sync_incidents(c, p=p, ref=ref, key=key, epoch=epoch, points=points, carry=carry, version=version,
                          evidence=evidence, title_prefix=activation.PERFORMANCE_UNVERIFIED if scorer["unverified"] else None,
                          eff=eff, detail=_stream_detail, binding_id=scorer.get("binding_id"), stream=True,
                          takeover=_dt(first_carry.get("takeover_until_ts")), reentry_items=items)
    watch, watch_error = _reentry_watch_stream(carry["reentry_acc"], tail, n=n, cursor=new_state.cursor, window=w, k=k,
                                               stop_gap_minutes=gap, stop_gap_source=eff["source"], key=key)
    return _finish_stream(c, p, ref, key, eff, epoch, source, scorer, report, points=points, carry=carry, sync=sync,
                          new_scores=len(bodies), backlog=backlog, reentry_watch=watch, reentry_watch_error=watch_error,
                          quality_th=th, exempt=vctx.get("exempt_records"))


def _reentry_watch_stream(acc: dict, tail: TailSeg, *, n: int, cursor: int, window: int, k: int, stop_gap_minutes: float,
                          stop_gap_source: str | None, key: str) -> tuple[dict | None, str | None]:
    """P1-6 批次 C2（設計 §5.2）：即時線首頁「換線回來觀察中」的資料（``reentry.stream_watch``；只存代碼與數字，中文在
    ``stream_asset`` 讀出時產生）。自己接住所有例外：失敗只回錯誤字串（線狀態記 ``reentry_watch_error``，首頁小字「暫時
    無法計算」），這一輪的評分、開案與燈號照常（比照 C1 的 R2-M3、B 的 D-10）。"""
    try:
        return reentry.stream_watch(acc, tail.frame, tail.seg, tail.starts, tail.c0, n=n, cursor=cursor, window=window,
                                    k=k, stop_gap_minutes=stop_gap_minutes, stop_gap_source=stop_gap_source), None
    except Exception as exc:  # noqa: BLE001 —— 只少這行提示，不影響燈號
        log.exception("換線回來觀察提示計算失敗（評分與燈號照常）：%s", key)
        return None, f"{type(exc).__name__}: {exc}"


def _stream_body(c: _Ctx, ref: dict, key: str, eff: dict, epoch: dict, source: dict, scorer: dict) -> dict:
    return {"line": ref, "line_key": key, "mode": "stream", "epoch_id": epoch["id"],
            "epoch": {"reason": epoch.get("reason"), "started_at": epoch.get("started_at"), "note": epoch.get("note"),
                      "changes": epoch.get("changes") or []},
            "source": source, "stream_id": epoch.get("stream_id"),
            "scorer": {"kind": scorer["kind"], "label": scorer["label"], "unverified": scorer["unverified"],
                       "prefix": scorer.get("prefix")},
            "stop_gap": {"minutes": eff["value"], "source": eff["source"], "policy_version": int(c.pstate.get("version", 0))}}


def _stream_last(c: _Ctx, source: dict, ok: bool, stage: str, message: str) -> dict:
    if not source.get("ok"):
        message = f"這一輪{source['message']}；評分：{message}"
    return {"at": c.now, "run_id": c.run_id, "ok": bool(ok and source.get("ok")),
            "stage": stage if source.get("ok") else "source", "message": message,
            "ingest_run_id": source.get("ingest_run_id")}


def _with_report(body: dict, out: dict, report: dict | None) -> dict:
    """套用版本的線（D2b）：依檢查報告同步待辦（D6）的結果併進這條線的摘要；任一邊失敗＝這條線本輪失敗。"""
    if report is None:
        return out
    body["report"] = {k: report.get(k) for k in ("ok", "message", "created", "merged", "unchanged", "skipped")}
    body["notices"] = list(body.get("notices") or []) + list(report.get("notices") or [])
    out = dict(out)
    for k in ("created", "merged", "unchanged", "skipped"):
        out[k] = int(out.get(k) or 0) + int(report.get(k) or 0)
    if report.get("failed"):
        out.update(ok=False, failed=True, message=f"{out.get('message')}；檢查報告的待辦：{report.get('message')}")
    return out


def _stream_blocked(c: _Ctx, p: dict, ref: dict, key: str, eff: dict, epoch: dict, source: dict, scorer: dict,
                    report: dict | None, *, state: str, failed: bool, message: str,
                    conflict: dict | None = None) -> dict:
    """契約不符（M21）或停機門檻不大於取樣間隔（E4）：這輪不評分、不開案；燈號灰色並寫明原因（首頁據此放按鈕）。"""
    body = _stream_body(c, ref, key, eff, epoch, source, scorer)
    body.update(scoring={"state": state, "text": f"未進行——{message}"},
                light={"state": state, "tone": "gray", "text": message, **({"stop_gap_conflict": conflict} if conflict else {})},
                last=_stream_last(c, source, False, state, message), notices=[message], backlog_windows=None)
    out = {"ok": False, "failed": bool(failed or not source.get("ok")), "mode": "stream", "message": body["last"]["message"]}
    out = _with_report(body, out, report)
    _write_line(c.con, key, body, c.now)
    return out


def _finish_stream(c: _Ctx, p: dict, ref: dict, key: str, eff: dict, epoch: dict, source: dict, scorer: dict,
                   report: dict | None, *, points: list[dict], carry: dict, sync: dict, new_scores: int,
                   backlog: int, reentry_watch: dict | None = None, reentry_watch_error: str | None = None,
                   quality_th: dict | None = None, exempt: list[dict] | None = None) -> dict:
    """§6.5-6／7：線狀態（燈號＝最後一個可評分段，與 _current_window 同定義）、還有幾段等評分、資料停止更新提醒、無法判讀
    的位置（Q-M3）、換模型／改門檻的說明。P1-6 批次 C2：另記 ``reentry_watch``／``reentry_watch_error``（首頁「換線回來
    觀察中」；燈號不受影響）。A7：無法判讀的提醒依種類寫（卡值、資料來源凍結不寫「之後的段照常評分」）；線狀態另記
    ``quality``（儀表問題紀錄：本輪讀的最近 30 天分數）、``light.quality_since``（首頁原因句的起點每輪不跳）、
    ``light.n_columns``（模型參數個數）。A8（b1）：``exempt``＝生效中的「不檢查卡值」例外（琥珀小字一直提醒）。"""
    evaluated = [x for x in points if x.get("status") != "not_applicable"]
    n_cols = len(((quality_th or {}).get("columns")) or {})
    last = evaluated[-1] if evaluated else None
    gap = float(eff["value"])
    notices = []
    if scorer["kind"] == "workspace":
        notices.append(f"這條線使用資料管理套用的版本（{scorer.get('prefix')}）：收進來的新資料用這個版本即時評分（停機門檻用"
                       f"這條線目前的設定 {gap:g} 分鐘），每件待辦標「{activation.PERFORMANCE_UNVERIFIED}」；依檢查報告開的"
                       "待辦另外保留。")
    elif scorer["unverified"]:
        notices.append(f"這條線的現役模型 {scorer['label']} 是以「{activation.PERFORMANCE_UNVERIFIED}」啟用的現役模型（抓不抓得到"
                       f"偏移沒有驗證過）：照常評分、開待辦，每件待辦標「{activation.PERFORMANCE_UNVERIFIED}」；沒有告警不代表"
                       "沒有偏移。")
    if backlog:
        notices.append(f"還有 {backlog} 段資料等下一輪評分（每輪最多評 {c.max_windows} 段，不跳過）。")
    if carry.get("unscored_previous_rows") and epoch.get("reason") == "stream_changed":
        notices.append(f"改收新的資料流時，舊資料流還有 {carry['unscored_previous_rows']} 筆沒有評到，之後也不會再評。")
    bad = [x for x in evaluated if x.get("status") == "unavailable"]
    dq_last = validity.quality_of(bad[-1].get("invalid_inputs"), n_columns=n_cols) if bad else None
    if dq_last is not None:
        # 最後一個評過的段已評分（恢復變動、或換成不含它的版本）→ 不寫「恢復變動之前，之後的段也會無法判讀」（與燈號打架）
        notices.append(validity.quality_text(dq_last, kind="notice", fmt=_short, n_bad=len(bad),
                                             latest_ts=bad[-1].get("start_ts"), ongoing=last is bad[-1]))
    elif bad:
        where = "；".join(f"{col} 在 {'、'.join(v.get('source_refs') or [])}"
                         for col, v in (bad[-1].get("invalid_inputs") or {}).items())
        notices.append(f"有 {len(bad)} 段無法判讀（最近一段 {_short(bad[-1].get('start_ts'))}" + (f"：{where}" if where else "")
                       + "）；之後的段照常評分。")
    notices += exempt_notice(exempt)  # A8（b1，T-KF7）：例外生效中一直提醒
    newest, now = _dt(carry.get("newest_data_ts") or carry.get("data_until_ts")), _dt(c.now)
    interval = float(c.pstate["values"]["monitor_interval_minutes"]["value"])
    # GAP-R1.1.2.3 §3.4-G：看的是資料時間（延遲說明，不是「沒有新資料」）；停送中不顯示（停送的說明在燈號理由）
    stopped = (source.get("outage") or {}).get("open") is True
    if newest is not None and now is not None and (now - newest) > timedelta(minutes=gap + interval) and not stopped:
        notices.append(f"最新一筆資料的時間是 {_short(newest.isoformat())}，落後自動監控這一輪超過 {gap + interval:g} 分鐘"
                       f"（停機門檻 {gap:g} 分鐘＋監控間隔 {interval:g} 分鐘）：燈號是那個資料時間的狀態，不是現在。資料一直有"
                       "收到的話，可能是匯出端延遲，或匯出端與這台電腦的時鐘、時區設定不同。")
    if sync.get("skipped"):
        notices.append(f"有 {sync['skipped']} 段持續異常落在已判過的時段、沒有對應的舊待辦；依規則沒有另開新案。")
    ok = bool(sync.get("ok", True))
    # 主代理（第 3 輪複驗 minor）：n_windows 只算目前這組評分設定（epoch）之後評的段，改門檻或換模型後從 0 起算；
    # 寫「共 0 段」會讓人以為這條線沒有分數（之前的段仍在，見產線明細）。
    message = sync.get("message") or (f"目前的評分設定已評 {carry.get('n_windows', 0)} 段（本輪新評 {new_scores} 段）；"
                                      f"待辦：新開 {sync['created']} 件、併入 {sync['merged']} 件")
    scored_until = last.get("end_ts") if last else None
    prev = _line_row(c.con, key)
    cols_of = {e["id"]: e.get("columns") for e in _epochs(c.con, key) if _family(e) == "stream"}
    quality = validity.quality_summary(
        points, thresholds=quality_th, sample_seconds=(epoch.get("settings") or {}).get("sample_seconds"),
        scope="stream", days=STREAM_VIEW_DAYS, previous=(prev[1] if prev else {}).get("quality"),
        monitored=lambda pt: set(cols_of.get(pt.get("epoch_id")) or []) if cols_of.get(pt.get("epoch_id")) is not None
        else None)
    body = _stream_body(c, ref, key, eff, epoch, source, scorer)
    light: dict[str, Any]
    if last is None:
        light = {"state": "none", "tone": "gray", "text": "還沒有可評分的完整時段"}
    else:
        light = {"state": last.get("status"), "tone": {"alarm": "red", "pending": "amber", "healthy": "green"}.get(
                     str(last.get("status")), "gray"),
                 "health": last.get("health_index"), "consecutive": last.get("consecutive"),
                 "evidence_time": last.get("end_ts"), "window": [last.get("start"), last.get("end")],
                 "stream_id": last.get("stream_id"), "reasons": last.get("reasons") or [],
                 "invalid_inputs": last.get("invalid_inputs")}
    light.update(quality_since=validity.quality_since(quality), n_columns=n_cols)
    body.update(scoring={"state": "scored", "text": f"自動監控 {scorer['label']}｜已評到 "
                                                     f"{_short(scored_until) if scored_until else '（尚未評到任何一段）'}｜"
                                                     f"還有 {backlog} 段等評分"},
                light=light, last=_stream_last(c, source, ok, "done" if ok else "incidents", message),
                scored_until_ts=scored_until, data_until_ts=carry.get("data_until_ts"),
                newest_data_ts=carry.get("newest_data_ts") or carry.get("data_until_ts"),
                n_windows=carry.get("n_windows", 0), backlog_windows=backlog,
                interrupted_alarms=interrupted_alarms(evaluated), notices=notices,
                incidents={k: sync.get(k, 0) for k in ("created", "merged", "unchanged", "skipped")},
                reentry_watch=reentry_watch, reentry_watch_error=reentry_watch_error, quality=quality)
    out = {"ok": bool(ok and source.get("ok")), "failed": not (ok and source.get("ok")), "mode": "stream",
           "new_scores": new_scores, "message": body["last"]["message"],
           **{k: sync.get(k, 0) for k in ("created", "merged", "unchanged", "skipped")}}
    if sync.get("switched"):
        out["switched"] = True
    out = _with_report(body, out, report)
    _write_line(c.con, key, body, c.now)
    return out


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


def _create_rule(c: _Ctx, key: str, epoch: dict, judged: dict, *, stream: bool = False,
                 takeover: datetime | None = None) -> tuple[Any, Any]:
    """回傳 ``(allowed(ep, kind) -> bool, backfill(ep) -> bool)``。

    allowed：已被之前的 epoch 判過的資料（確認點落在之前 epoch **真的評過分的窗**內——``judged["windows"]``，不評分與
    無法判讀的窗不算——且那個 epoch 至少完整同步過一次待辦）只准併入，除非之前那個 epoch 對同一段
    **真的開過或併入過待辦**（carry 的 ``opened_spans``；原判就該有一件，例如事件檔被還原成舊版而少了它 → 補開）。
    只看「之前判成持續異常」不夠：之前那個 epoch 自己也可能依本規則略過了它，下一次改設定就會把略過的全部開成新案
    （結果取決於改了幾次設定；v-behavior-r2）。
    backfill（使用者裁決 Q-M2）：這段資料是自動監控**第一次接手這條線**時就已存在的舊資料（目前就是第一個 epoch，或
    確認點落在第一個 epoch 讀到的整段資料範圍內——含當時不評分、無法判讀的窗）→ 標「補評歷史資料」。標示跟著資料走：
    同一段舊資料晚一點才補開（例如第一次接手時跨停機不評分、改門檻後才評到），仍標補評。不改成「第一個真的評到這段
    資料的 epoch」：之後才讀到的新資料（stream）也是第一次被評到，那樣會把即時告警全標成補評。
    ``stream=True``（批次 6）：資料流一直長大，「第一次接手時就已存在的資料」＝第一個 stream epoch 第一次評分時資料流
    已有的資料（``takeover``＝當時最後一列的時間）；之後才收進來的是即時資料，不標補評。"""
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
        if stream:
            ts = _dt(ep.get("confirmed_ts"))
            return takeover is not None and ts is not None and ts <= takeover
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


def _freeze_ended(plans: list[dict], points: list[dict]) -> None:
    """stream（批次 6）：已結束的期間（解除、換段）之後不會再有新的超標窗併進來；它的證據「已讀到的資料」固定為結束它的
    那一段（解除段，或期間之後的第一段），不隨每輪新資料改變——否則每一輪都要改寫回看範圍內每一件舊待辦（證據內容須是
    確定性的；``upsert_episode`` 說明）。仍在進行的期間照主代理裁定帶這次實際讀到的資料範圍（after_close 的基準）。"""
    for pl in plans:
        ep = pl["episode"]
        if ep.get("end_reason") is None:
            continue
        if ep.get("cleared_ts"):
            until_ts, until_row = ep["cleared_ts"], ep.get("cleared_row")
        else:
            last = _dt(ep.get("last_seen_ts"))
            nxt = next((x for x in points if last is not None and (_dt(x.get("end_ts")) or last) > last), None)
            end = _dt(nxt.get("end_ts")) if nxt is not None else None
            until_ts = end.isoformat() if end is not None else ep.get("last_seen_ts")
            until_row = nxt.get("end") if nxt is not None and end is not None else ep.get("last_seen_row")
        pl["evidence"]["data_until_ts"], pl["evidence"]["data_until_row"] = until_ts, until_row


def _synced_until(carry: dict) -> str | None:
    """stream：這個 epoch（含承接自同一條資料流鏈之前的 epoch）已把哪個資料時間以前**結束**的期間完整寫成待辦。"""
    vals = [t for t in (_dt(carry.get("synced_until_ts")), _dt(carry.get("inherited_synced_until_ts"))) if t is not None]
    return max(vals).isoformat() if vals else None


def _ended_ts(ep: dict, points: list[dict]) -> datetime | None:
    """已結束期間是被哪一段結束的（那一段的結束時間）：解除＝解除段；換段＝最後超標之後第一個新段／不評分的段
    （``episodes.incident_episodes`` 的同一規則）。進行中或找不到 → None。"""
    if ep.get("end_reason") is None:
        return None
    if ep.get("end_reason") == "cleared":
        return _dt(ep.get("cleared_ts"))
    last = _dt(ep.get("last_seen_ts"))
    for x in points:
        end = _dt(x.get("end_ts"))
        if last is not None and end is not None and end > last and (x.get("new_segment")
                                                                    or x.get("status") == "not_applicable"):
            return end
    return None


def _drop_final(inc: IncidentStore, ref: dict, todo: list[dict], points: list[dict], synced: datetime) -> list[dict]:
    """stream 新 epoch（第 2 輪驗證者）：同一條資料流鏈之前的 epoch 已寫好的已結束期間（結束它的那一段不晚於它們最後一次
    成功同步時已讀到的資料）不再改寫——否則每換一次設定就多一筆掛新設定的證據（那段其實是舊設定評的）與一筆歷程，
    已關案的案也一樣。事件檔裡沒有它、它還停在進行中，或重疊的待辦裡還沒有這條資料流鏈的證據（被還原成較舊的版本）
    → 照常補回（D-19）。邊界用 ``<=``：結束這件的那一段剛好是上次同步讀到的最後一段時，它也已經寫好了。"""
    final = []
    for pl in todo:
        ended = _ended_ts(pl["episode"], points)
        if ended is not None and ended <= synced:
            final.append(pl)
    if not final:
        return todo
    # 這條資料流鏈自己寫過的證據鍵（與 incident_plans 的 key 同格式）：只有已併入它們的已結束待辦才算「已寫好」
    keys = {f"stream|{x['epoch_id']}" for x in points if x.get("epoch_id")}
    have = inc.has_ended_episodes(line=ref, pairs=[(pl["kind"], pl["episode"]) for pl in final], evidence_keys=keys)
    skip = {id(pl) for pl, h in zip(final, have) if h}
    return [pl for pl in todo if id(pl) not in skip]


def sync_incidents(c: _Ctx, *, p: dict, ref: dict, key: str, epoch: dict, points: list[dict], carry: dict, version: int,
                   evidence: dict, title_prefix: str | None, eff: dict, detail: Any, binding_id: str | None = None,
                   stream: bool = False, takeover: datetime | None = None,
                   reentry_items: list[dict] | None = None) -> dict:
    """由這個 epoch 的已存分數推出持續異常期間，逐件 ``upsert_episode``（§7.4）。冪等：內容相同 → 不寫檔；
    不靠「已同步」快取——事件檔被還原成較舊的版本，下一輪照算就把缺的補回、不重複（D-19）。

    寫入在 ``legacy_write_guard``（static）／``head_write_guard``（workspace，使用版本必須仍是這次評分的那一份）
    之內，與資料管理「套用」互斥；監控表一律在 guard 之外寫（呼叫端）。回傳 {created, merged, unchanged, skipped,
    blocked, ok, message, ...}。

    ``stream=True``（批次 6）：``points``＝同一條資料流鏈各 epoch 的分數（§7.1）；已結束期間的證據範圍固定
    （``_freeze_ended``）；補評歷史資料依 ``takeover``（``_create_rule``）；另記最早一個未結束期間的開始
    （``open_since_ts``，下一輪回看範圍用）。

    ``reentry_items``＝這次分數的回來段（``reentry.reentries_from_scores``）；開新案時對製程種類的期間寫換線回來加註
    （設計 §5.3）；None＝不加註（workspace 模式）。"""
    out: dict[str, Any] = {"created": 0, "merged": 0, "unchanged": 0, "skipped": 0, "line_deleted": 0, "ok": True,
                           "message": None, "blocked": None}
    plans = demo.incident_plans(points, key=f"{epoch['mode']}|{epoch['id']}", evidence=evidence, detail=detail,
                                until_ts=carry.get("data_until_ts"), until_row=carry.get("data_until_row"))
    full = not carry.get("synced_all")
    if stream:
        _freeze_ended(plans, points)
        opened = [t for t in (_dt(pl["episode"].get("start_ts")) for pl in plans
                              if pl["episode"].get("end_reason") is None) if t is not None]
        open_since = min(opened).isoformat() if opened else None
        if open_since != carry.get("open_since_ts"):
            carry = {**carry, "open_since_ts": open_since}
            version = _put_state(c.con, epoch["id"], version, carry)
    # stream：成功同步後記下這次已讀到的資料時間——之前結束的期間都已寫好，之後同一條鏈的新 epoch 不再改寫（_drop_final）
    synced_mark = {"synced_until_ts": carry.get("data_until_ts")} if stream and carry.get("data_until_ts") else {}
    if not plans:  # 沒有任何持續異常：判決照樣生效（之後的 epoch 依「已判過」處理）
        if full or any(carry.get(k) != v for k, v in synced_mark.items()):
            _put_state(c.con, epoch["id"], version, {**carry, "synced_all": True, **synced_mark})
        return out
    allowed, backfill = _create_rule(c, key, epoch, carry.get("judged") or {}, stream=stream, takeover=takeover)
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
    inherited = _dt(carry.get("inherited_synced_until_ts")) if stream else None
    if inherited is not None:
        todo = _drop_final(inc, ref, todo, points, inherited)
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
            note = (reentry.note_for_episode(reentry_items, plan["episode"]) if kind == "process" and reentry_items
                    else None)
            _rec, outcome = inc.upsert_episode(
                line=ref, kind=kind, source_mode=evidence["source_mode"], stop_gap=stop_gap, line_alive=alive,
                display_name=ref.get("display_name") or p.get("display_name"), title_prefix=title_prefix,
                now=c.now, create=ok_create, note=epoch.get("note"), backfill=backfill(plan["episode"]), reentry=note,
                open_note=_epoch_note(str(epoch.get("reason") or "first"), list(epoch.get("changes") or []),
                                      str(epoch.get("started_at") or c.now), opening=True, mode=epoch.get("mode")),
                **plan)
            out[outcome] = out.get(outcome, 0) + 1
            if outcome == "line_deleted":
                break
            if outcome in ("created", "merged", "unchanged"):  # 這個 epoch 真的開過或併入過的期間：之後的 epoch 只有
                _add_span(spans, kind, _span(plan["episode"]))  # 這些可以補開（_create_rule）
    if out.get("line_deleted"):
        synced_mark = {}
    # 監控表在 guard 外寫：第一次完整同步成功後，之後每輪只看回看範圍內的期間（§7.1）；開過／併入過的期間只增不減
    if full or spans != before or any(carry.get(k) != v for k, v in synced_mark.items()):
        _put_state(c.con, epoch["id"], version, {**carry, "synced_all": True if full else carry.get("synced_all"),
                                                 "opened_spans": spans, **synced_mark})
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
            **({"workspace": extra["workspace"]} if extra.get("workspace") else {}),
            **({"quality": extra["quality"]} if extra.get("quality") is not None else {})}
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


def _mark_text(epoch: dict) -> str:
    """產線明細／證據頁時間線上換 epoch 的標註（§9.2）：例「10/08 09:12 改用 v3」「10/08 10:00 停機門檻 30→120」。"""
    parts = []
    for ch in epoch.get("changes") or []:
        if ch["item"] == "model":
            parts.append(f"改用 {ch['to']}")
        elif ch["item"] == "stop_gap_minutes":
            parts.append(f"停機門檻 {float(ch['from']):g}→{float(ch['to']):g}")
        elif ch["item"] == "stream":
            parts.append("改收新的資料流")
        elif ch["item"] == "mode":
            parts.append("開始即時評分")
        elif ch["item"] == "grades":
            parts.append(f"只評產品 {'、'.join(ch.get('to') or [])}")
        elif ch["item"] == "validity":  # A7
            parts += [f"{r.get('column')} 不檢查卡值" for r in ch.get("added") or []]  # A8（b1）
            parts += [f"{r.get('column')} 恢復檢查卡值" for r in ch.get("removed") or []]
            if (ch.get("from_rule"), ch.get("from")) != (ch.get("to_rule"), ch.get("to")):
                parts.append("開始檢查儀表卡值" if ch.get("from_rule") is None else "卡值檢查規則改版"
                             if ch.get("from_rule") != ch.get("to_rule") else
                             f"卡值倍數 {float(ch.get('from') or 0):g}→{float(ch.get('to') or 0):g}")
    return f"{_short(epoch.get('started_at'))} " + ("、".join(parts) or "評分設定改變")


def _stream_view(con, key: str, epochs: list[dict], *, models: dict | None = None) -> dict | None:
    """即時線（目前用 stream 方式評分）的逐段分數（產線明細、證據頁與首頁同一份已存分數；C1）：同一條資料流鏈、最近
    ``STREAM_VIEW_DAYS`` 天的資料時間（Rule 6）；每段帶評分的模型版本與停機門檻；換 epoch 的點給圖上標示。

    P1-6 B：另回換線回來的判定（``reentries``、``reentry_evidence``＝目前 epoch 模型的證據、``reentry_unknown``、
    ``reentry_truncated``）並把判定標進 points；``models``＝登錄的模型紀錄 ``{id: record}``（證據等級用；None＝一律
    未驗證）。判定失敗只寫 ``reentry_error``，分數照常（D-10）。"""
    fam = [e for e in epochs if _family(e) == "stream"]
    if not fam:
        return None
    cur = fam[-1]
    _v, carry = _state(con, cur["id"])
    latest = _dt(carry.get("data_until_ts"))
    since = latest - timedelta(days=STREAM_VIEW_DAYS) if latest is not None else None
    pts = _chain_points(con, key, cur.get("chain_id"), since=since)
    marks = []
    chain = [e for e in fam if e.get("chain_id") == cur.get("chain_id")]
    for e in chain[1:]:
        first = next((x for x in pts if x.get("epoch_id") == e["id"]), None)
        if first is not None:
            marks.append({"ts": first.get("start_ts"), "start": first.get("start"), "text": _mark_text(e)})
    settings = cur.get("settings") or {}
    out = {"points": pts, "marks": marks, "stream_id": cur.get("stream_id"), "epoch": cur,
           "window": settings.get("window"), "persistence_k": settings.get("persistence_k"),
           "stop_gap_minutes": settings.get("stop_gap_minutes"), "stop_gap_source": settings.get("stop_gap_source"),
           "since": since.isoformat() if since is not None else None, "days": STREAM_VIEW_DAYS}
    try:
        meta = _reentry_meta(chain, models)
        cur_meta = meta.get(str(cur["id"])) or {"k": int(settings.get("persistence_k") or 2),
                                                "evidence": reentry.evidence_of(None)}
        res = reentry.reentries_from_scores(pts, k=cur_meta["k"], evidence=cur_meta["evidence"], stream=True,
                                            epochs=meta, complete_after=since,
                                            stop_gap_now=settings.get("stop_gap_minutes"))
        reentry.annotate_points(pts, res["items"], group_key="reentry_group")
        out.update(reentries=res["items"], reentry_evidence=cur_meta["evidence"], reentry_unavailable=None,
                   reentry_unknown=res["unknown_segments"], reentry_truncated=res["truncated_segments"])
    except Exception as exc:  # noqa: BLE001 —— 判定失敗不得讓這一頁的分數消失（D-10）
        log.exception("換線回來判定失敗（產線頁）：%s", key)
        out["reentry_error"] = f"{type(exc).__name__}: {exc}"
    return out


def line_view(data_dir: Any, line_ref: dict, *, since: Any = None, points: bool = False,
              registry_path: Any = None) -> dict:
    """產線明細與證據頁讀這條線的監控紀錄（唯讀）：``{line: 線狀態或 None, epochs: [...], current: 目前 epoch}``。
    跨 epoch 的換模型、改門檻點給畫面標示（§9.2）。``points=True``（批次 6）另回 ``stream``＝即時線的逐段分數
    （``_stream_view``；這條線沒有用 stream 方式評過分 → None）。``registry_path``（P1-6 B）＝讀這條線各版本模型的
    驗收紀錄，決定換線回來判定的證據等級；None＝一律未驗證。"""
    key = line_key(line_ref)
    models = None
    if points and registry_path is not None and line_ref:
        try:
            models = {str(m["id"]): m for m in AssetStore(str(registry_path)).list_models(str(line_ref["id"]),
                                                                                           include_deleted=True)}
        except (RegistryUnreadable, KeyError, ValueError, OSError):
            models = None
    with _ro(data_dir) as con:
        if con is None:
            return {"line": None, "epochs": [], "current": None, **({"stream": None} if points else {})}
        row = con.execute("SELECT body, updated_at FROM monitor_lines WHERE line_key=?", (key,)).fetchone()
        epochs = sorted((json.loads(r["body"]) for r in
                         con.execute("SELECT body FROM monitor_epochs WHERE line_key=?", (key,)).fetchall()),
                        key=lambda e: int(e.get("seq", 0)))
        stream = _stream_view(con, key, epochs, models=models) if points else None
    if since is not None:
        lo = _dt(since)
        epochs = [e for e in epochs if lo is None or (_dt(e.get("started_at")) or lo) >= lo]
    body = {**json.loads(row["body"]), "updated_at": row["updated_at"]} if row else None
    out = {"line": body, "epochs": epochs, "current": epochs[-1] if epochs else None}
    if points:
        out["stream"] = stream
    return out


def stream_asset(body: dict | None, *, interval: float | None, now: Any = None) -> dict:
    """首頁即時線的燈號（M22、C2；§9.1）：讀自動監控已存的線狀態（最後一個可評分段，與 ``demo._current_window`` 同
    定義），**不重算資料集**。回傳要併進首頁 asset 的欄位（status／health／alarm／pending／evidence_time／
    unavailable_reason／stop_gap_conflict）。

    自動監控超過停擺門檻（3 倍監控間隔）沒有更新這條線 → ``status="stale"``（灰色「過期」），附最後結果的時間——不能
    一直顯示最後一次的綠燈（綠燈不能當放行依據）。

    P1-6 批次 C2（設計 §5.2）：有燈號（告警／健康／待確認）時另回 ``reentry_watch``（剛換線回來、本段已評的完整時段不到
    m 個；自動監控每輪記在線狀態，這裡加 ``lamp_ts``＝燈號那一段結束的資料時間與 ``text``＝``reentry.watch_text``，與
    static 線同一句話）或 ``reentry_watch_error``；過期、無法判讀等沒有燈號的狀態不提示（不能說「燈號仍是換線前的結果」）。
    燈號欄位不受影響。

    GAP-R1.1.2.3-a：判斷順序寫死——過期 → 本輪評分失敗（error／config）→ **資料停送**（線狀態 ``source.outage.open``；
    燈號是評分結果時）→ 原本的燈號。停送回 ``status="data_unavailable"``、``data_outage``＝停送摘要＋``before``（停送前
    最後一段的燈號狀態），理由以「資料停送：」開頭。
    GAP-R1.1.1.2-a（A7）：最後一段因卡值或資料來源凍結而無法判讀 → 原因句指名儀表（或資料來源）與起點、另回
    ``data_quality``（首頁建議下一步與主按鈕據此改）；判斷順序不動（停送中先講停送）。純無效值照原字。"""
    base = {"stream": True, "health": None, "alarm": None, "pending": False, "evidence_time": None}
    light = (body or {}).get("light") if (body or {}).get("mode") == "stream" else None
    if not light:
        return {**base, "status": "data_unavailable",
                "unavailable_reason": "自動監控還沒有評過這條線收進來的新資料（綁了資料來源的線，燈號依即時評分）。"}
    state = str(light.get("state"))
    base["evidence_time"] = light.get("evidence_time")
    verdict = _VERDICT_ZH.get(state)
    upd, now_dt = _dt((body or {}).get("updated_at")), _dt(_ts(now))
    stall = (interval or float(policy.SETTINGS["monitor_interval_minutes"].default)) * STALL_FACTOR
    if upd is None or now_dt is None or (now_dt - upd) > timedelta(minutes=stall):
        last = f"最後結果：{_short(light.get('evidence_time'))} {verdict}" if verdict else "最後一次沒有可評分的結果"
        return {**base, "status": "stale",
                "unavailable_reason": f"過期：自動監控已超過 {stall:g} 分鐘沒有更新這條線（{last}；更新於 {_short(upd.isoformat()) if upd else '未記錄'}）。"
                                      "現在的狀態未知，請確認自動監控是否在執行。"}
    last_run = (body or {}).get("last") or {}
    if not last_run.get("ok", True) and last_run.get("stage") in ("error", "config"):
        # 這一輪評分本身失敗（模型讀不到、使用版本無法判斷…）：燈號不能停在上一次的結果
        return {**base, "status": "data_unavailable", "unavailable_reason": f"這條線本輪沒有評分：{last_run.get('message')}"}
    outage = ((body or {}).get("source") or {}).get("outage") or {}
    if outage.get("open") is True and state in ("alarm", "pending", "healthy", "unavailable", "none"):
        # GAP-R1.1.2.3（R3.3.1、R4.1.1）：來源停送 → 不沿用停送前的燈號；契約不符、門檻衝突（設定擋住）維持原訊息
        o = {**outage, "before": state if state != "none" else None}
        return {**base, "status": "data_unavailable", "unavailable_reason": outage_text(o, kind="reason"),
                "data_outage": o}
    health = light.get("health")
    if state == "alarm":
        return {**base, "status": "alarm", "alarm": True, "health": round(float(health), 3), **_watch_fields(body, light)}
    if state in ("pending", "healthy"):
        return {**base, "status": "healthy", "alarm": False, "pending": state == "pending", "health": round(float(health), 3),
                **_watch_fields(body, light)}
    if state == "stop_gap_conflict":
        return {**base, "status": "data_unavailable", "unavailable_reason": light.get("text"),
                "stop_gap_conflict": light.get("stop_gap_conflict")}
    if state == "unavailable":
        inv = light.get("invalid_inputs") or {}
        dq = validity.quality_of(inv, n_columns=int(light.get("n_columns") or len(inv)))
        if dq is not None:  # A7：卡值、資料來源凍結（起點沿用上一輪，每輪不變，設計 B-15）
            held = (light.get("quality_since") or {}).get(
                validity.ROW if dq["kind"] == "frozen_row" else (dq["columns"] or [None])[0])
            if held and held.get("kind") == dq["kind"]:
                dq = {**dq, "since_ts": held.get("ts"), "since_exact": bool(held.get("exact")), "since_row": held.get("row")}
            return {**base, "status": "data_unavailable",
                    "unavailable_reason": validity.quality_text(dq, kind="reason", fmt=_short), "data_quality": dq}
        where = "；".join(f"{col} 在 {'、'.join(v.get('source_refs') or [])}"
                         for col, v in (light.get("invalid_inputs") or {}).items())
        return {**base, "status": "data_unavailable",
                "unavailable_reason": "最後一段無法判讀" + (f"（{where}）" if where else "") + "；下一段照常評分。"}
    return {**base, "status": "data_unavailable", "unavailable_reason": light.get("text") or "還沒有可評分的完整時段。"}


def _watch_fields(body: dict | None, light: dict) -> dict:
    """``stream_asset`` 有燈號時的「換線回來觀察中」欄位（P1-6 批次 C2）：線狀態記的 ``reentry_watch`` 加 ``lamp_ts``
    與中文 ``text``（``reentry.watch_text``，時間照 shown_time 規則）；產生文字失敗也只回 ``reentry_watch_error``。"""
    b = body or {}
    if b.get("reentry_watch_error"):
        return {"reentry_watch": None, "reentry_watch_error": str(b["reentry_watch_error"])}
    w = b.get("reentry_watch")
    if not w:
        return {"reentry_watch": None, "reentry_watch_error": None}
    try:
        info = dict(w, lamp_ts=light.get("evidence_time"))
        info["text"] = reentry.watch_text(info)
    except Exception as exc:  # noqa: BLE001 —— 只少這行提示，燈號照常
        return {"reentry_watch": None, "reentry_watch_error": f"{type(exc).__name__}: {exc}"}
    return {"reentry_watch": info, "reentry_watch_error": None}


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


def _secret_status(data_dir: str, environ: Any = None) -> list[str]:
    """``status`` 指令：每份 API 資料來源設定要用的環境變數在**這個程式**讀不讀得到（只寫已設定／未設定，絕不印值；
    監控設計 §17 1-M9）。排程用的帳號與手動開的命令列視窗可能不同，要在排程的帳號下執行才準。"""
    env = os.environ if environ is None else environ
    out = []
    try:
        specs = [s for s in SourceCatalog(data_dir).specs() if s.get("kind") == "api"]
    except (SourceError, sqlite3.Error, OSError):
        return ["  （資料來源設定讀不到，無法檢查 API 金鑰的環境變數）"]
    for s in specs:
        names = env_names(s.get("connection"))
        if names:
            out.append(f"  API「{s['title']}」需要的環境變數（這個程式）："
                       + "、".join(f"{n}（{'已設定' if env.get(n) else '未設定'}）" for n in names))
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
        for line in _secret_status(data_dir):
            print(line)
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
