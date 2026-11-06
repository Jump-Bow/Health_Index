"""資料來源與資料流（P1-4 檔案部分；監控設計 §4.1–§4.4、§4.6、§4.7，批次 5）。

自動監控要從「會一直長大的資料來源」收資料：共用資料夾每天多一個匯出檔，或同一個檔一直往後寫、只保留最近幾天
（滾動）。本模組把收到的資料寫進**每條資料流一個 SQLite 檔**（``DATA_DIR/streams/<stream_id>.sqlite3``；列號只增
不改，可直接當 ``RunnerState.cursor``），供之後的評分（批次 6）與異常證據頁下鑽（``st-<stream_id>``）讀。

- **資料來源設定（SourceSpec）**、**線與來源的綁定（SourceBinding）**存在 ``catalog.sqlite3``（``source_records``、
  ``line_sources``；``CREATE TABLE IF NOT EXISTS``，``user_version`` 維持 1）。改版＝新 revision，舊版保留；以
  ``expected_revision`` 擋兩人同時改。綁定的鍵＝線身分（代號＋建立時間，``monitor.line_key``）：刪掉重建同名的線
  查不到舊綁定（C4）。
- **資料流身分與綁定版本分開**（D-7）：只改傳輸設定（等檔案寫完的秒數等）→ 綁定新版本、同一條資料流；改資料夾、
  檔名規則、解析方式、欄位對應、機台 → 新資料流，從目前水位之後接續；``rebase`` → 新資料流，從指定時間重收。
- **以時間為準的對帳**（D-4、D-5、§4.4）：大小與修改時間沒變的檔不讀；CSV 只是變長 → 只讀新增的完整列；其他變化
  （滾動、重寫、Excel）→ 不設列數上限讀原始表，再依時間分成新列（照收）、比對範圍內的舊列（逐筆對帳）、更早的舊列
  （只計數）。滾動、變短、數值被修正都照常收並寫明；只有「看起來像換成另一份資料」（比對範圍內 > 5% 的格子不同）
  才停住該線（``history_changed``，這批不收、游標不動）。資料流保留第一次收到的值，新值另存更正紀錄。
- **正規化＝資料管理的 ``normalize_frame``**：同一組時區、單位、無效值代碼與量測極限規則。使用者裁決 Q-M3：沒宣告
  的文字（Bad Input、I/O Timeout）只把那一格當無效值、醒目指出位置，之後的資料照常收（手動匯入仍擋下）。
- ``ingest_once`` 不拋資料來源的錯誤：一律回 ``IngestResult``，**有任何失敗一定 ok=False**（C4「失敗但回報成功」）。
  兩個程式同時收同一條資料流 → 以游標版本號判斷，後到的 ``busy``，不重複追加、不遺失。

**API 來源**（批次 7；§4.1、§4.5、§4.6）：真實規格待 IT 回覆（使用者裁決 Q-M4），第一版只做最小契約——寬表（每筆
一個時間點、各參數各一欄；JSON 記錄或 CSV）＋ Basic／Bearer（或 header 引用環境變數）、GET、時間參數（ISO UTC 或
epoch 秒）。不做分頁接續、長表、品質旗標、POST、OAuth／Kerberos。
- **金鑰只放在執行程式的 Windows 帳號環境變數**，設定裡只存變數名稱；網址不得含帳密或查詢字串（參數一律放
  ``params``，值是文字或 ``{"env": 變數名}``）；header 值只能引用環境變數。讀不到 → ``auth``，訊息只寫變數名稱與「哪個
  程式讀不到」。**所有存檔文字**（抓取紀錄、原始回傳、錯誤訊息、監控線狀態與執行紀錄、指令列輸出、紀錄檔）在寫出前把
  本次從環境變數取得的每個值（含網址編碼、Basic 的 base64）逐字遮成 ``***``。不跟隨轉址（避免把金鑰送到別的網址）。
- 抓回的資料先轉成與匯出檔同一種表格（CSV 文字），再走同一條讀檔與正規化（T-I1）：抓歷史資料（``pull_history``）＝
  ``DataWorkspace.upload`` → ``create_snapshot``，與手動匯入同一條路（D-3；量測極限確認照舊；沒宣告的文字依使用者
  裁決 Q-M3 當無效值並記下位置——手動匯入檔案才擋下）；自動監控（``ingest_once``）＝依時間增量請求 ``(上次請求到的時間, now − settle_seconds]``，單次最多 24 小時、
  自動分段，與檔案來源同一套對帳（重複、更正、晚到）。
- 重試：網頁的「試抓」「抓歷史資料」照設定重試暫時錯誤（429／5xx／連不上），認證錯誤不重試；自動監控一律
  ``retries=0``（下一輪就是重試；§4.6）。

確定性、無 LLM（Rule 5）。
"""
from __future__ import annotations

import base64
import csv
import fnmatch
import hashlib
import io
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, quote_plus, urlencode, urlsplit
from uuid import uuid4

import numpy as np
import pandas as pd

from . import policy
from .assets import AssetStore, RegistryUnreadable
from .data_workspace import (FILE_PATTERN_RULE, MAX_BYTES, MAX_ROWS, DataWorkspace, LabelProblem, RangeConfirmationRequired,
                             TextOnlyColumns, _clock, _label_problem, _zone, canonical_mapping, check_file_pattern,
                             label_problem_advice, normalize_frame, read_table, suspected_columns, zone_display)

STREAM_DIR = "streams"
SUPPORTED_SUFFIXES = (".csv", ".xlsx")
# 只影響「怎麼抓」、不影響資料語意的設定（D-7：只改這些 → 同一條資料流）。API 的認證（auth、headers）也是：換金鑰的
# 環境變數名稱不會讓同一份資料變成另一條資料流。
TRANSPORT_KEYS = {"file": ("settle_seconds",),
                  "api": ("timeout_s", "retries", "backoff_s", "settle_seconds", "auth", "headers")}
COMPARE_ROWS = 2000        # 暫定（§4.4-3）：與資料流最後這麼多列逐筆對帳；更早的舊列只計數（Rule 6：比對成本有上限）
CHANGED_RATIO = 0.05       # 暫定（§4.4-5）：比對範圍內不同的格子超過這個比例＝疑似換成另一份資料，停住該線
MIN_COMPARED_ROWS = 20     # 比對的列太少時不判「換檔」（少數幾格修正不該停監控）
REL_TOL = 1e-9             # 同時間同欄的值相對誤差在這以內＝同一個值（浮點寫法不同不是修正；T-I20）
DEFAULT_MAX_ROWS = 100_000
DEFAULT_MAX_FILES = 50     # 暫定（§4.4-7）
DEFAULT_SETTLE_SECONDS = 60
SETTLE_MAX_WAITS = 2       # 暫定：同一個檔連續這麼多輪「還在寫」被延後、這輪仍在改寫 → 照讀並橘字寫明（不默默停住）
RAW_MAX_BYTES = 10 * 1024 * 1024
API_SPAN_NS = 24 * 3600 * 10**9   # §4.1：單次請求最多涵蓋 24 小時（內部常數，不是設定欄），超過自動分段
API_MAX_REQUESTS = 12      # 暫定（Rule 6）：自動監控每輪每條資料流最多送幾次請求；落後很多時分幾輪補齊（不跳過）
API_TIME_FORMATS = ("iso_utc", "epoch_s")
API_DEFAULTS = {"timeout_s": 30.0, "retries": 2, "backoff_s": 5.0, "settle_seconds": 120.0}
API_PREVIEW_ROWS = 8
MASK = "***"
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
FetchFn = Callable[[str, dict, dict, float], "tuple[int, str, bytes]"]
_SPEC_TABLES = """
CREATE TABLE IF NOT EXISTS source_records(kind TEXT NOT NULL, id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS line_sources(line_key TEXT PRIMARY KEY, revision INTEGER NOT NULL, binding_id TEXT NOT NULL);
"""
_STREAM_TABLES = """
CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rows(row INTEGER PRIMARY KEY, ts TEXT NOT NULL, machine_id TEXT, grade_label TEXT, mode TEXT,
                                campaign_id TEXT, source_ref TEXT, x BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS rows_ts ON rows(ts);
CREATE TABLE IF NOT EXISTS cursor(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS corrections(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, col TEXT NOT NULL,
                                       kind TEXT NOT NULL, first REAL, later REAL, source_ref TEXT, run_id TEXT,
                                       found_at TEXT);
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, at TEXT NOT NULL, ok INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS raw(run_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body BLOB NOT NULL);
"""
CHANGED_EXIT = ("請修正來源檔，或到產線頁按「從某個時間之後重新開始收」（需填姓名與理由，會留紀錄）。其他產線不受影響。")


class SourceError(ValueError):
    """資料來源的錯誤（白話）。``code``：unavailable｜busy｜auth｜config｜format｜data_invalid｜history_changed｜
    too_large｜registry_unreadable｜catalog_unreadable｜changed（設定剛被別人改過）。設定、綁定的函式直接拋；
    ``ingest_once`` 不拋，改放進 ``IngestResult.error``。"""

    def __init__(self, code: str, message: str, *, retryable: bool = False, detail: Any = None):
        super().__init__(message)
        self.code, self.retryable, self.detail = code, bool(retryable), detail


@dataclass
class IngestResult:
    """一次收資料的結果（§4.3）。``ok`` 有任何失敗一定 False（絕不「失敗但回報成功」）。"""

    ok: bool
    status: str                      # new_rows | no_new_data | error | busy
    stream_id: str
    run_id: str
    new_rows: int = 0
    duplicate_rows: int = 0
    late_rows: int = 0
    skipped_before_start: int = 0
    other_machine_rows: int = 0
    unchecked_old_rows: int = 0      # 比對範圍以前的舊列：只計數、不比對（Rule 6）
    corrections: dict = field(default_factory=lambda: {"late_fill": 0, "changed": 0, "later_missing": 0,
                                                       "examples": []})
    removed_head: dict | None = None  # 滾動：{"file", "until_ts"}
    truncated: dict | None = None     # 變短：{"file", "last_ts_now", "watermark"}
    pending: dict = field(default_factory=lambda: {"files": [], "rows": 0, "settle": [], "no_header": []})
    # files＝這輪沒讀完、下一輪接著讀的全部檔；settle＝其中「還在寫」被延後的；no_header＝還沒有完整表頭列的；
    # 其餘是被每輪上限（max_files／max_rows）留到下一輪的
    watermark_before: str | None = None
    watermark_after: str | None = None
    newest_data_ts: str | None = None
    stream_rows_before: int = 0
    stream_rows_after: int = 0       # 新列的列號範圍 [before, after)
    notices: list = field(default_factory=list)       # 白話
    suspected_excursion: list = field(default_factory=list)
    invalid_counts: dict = field(default_factory=dict)
    invalid_text: list = field(default_factory=list)  # Q-M3：[{file, row, column, text}]（最多 20 筆）
    files_read: list = field(default_factory=list)
    error: dict | None = None        # {"code", "message", "retryable", "detail"}
    elapsed_s: float = 0.0
    at: str | None = None


# ---------------------------------------------------------------- 小工具

def _now_iso(now: Any = None) -> str:
    if now is None:
        return datetime.now().astimezone().isoformat(timespec="seconds")
    if isinstance(now, datetime):
        return (now if now.tzinfo else now.astimezone()).isoformat(timespec="seconds")
    return str(now)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _ts_text(ns: int) -> str:
    """資料流的時間欄（UTC、固定寫法，字典序＝時間序）。"""
    return pd.Timestamp(int(ns), tz="UTC").isoformat()


def _ns(text: Any) -> int | None:
    if text is None or str(text).strip() == "":
        return None
    t = pd.Timestamp(text)
    if t.tzinfo is None:
        raise ValueError(f"時間「{text}」沒有時差，無法換算（請寫成含時差的時間）。")
    return int(t.tz_convert("UTC").value)


def _read_bytes(path: Any) -> bytes:
    """讀整個檔（測試以此確認大小與修改時間沒變的檔不會被讀；T-I23）。"""
    with open(path, "rb") as f:
        return f.read()


def _read_cursor(con: sqlite3.Connection) -> tuple[int, dict]:
    r = con.execute("SELECT version, body FROM cursor WHERE id=1").fetchone()
    return (0, {}) if r is None else (int(r[0]), json.loads(r[1]))


def _same_value(a: float, b: float) -> bool:
    return a == b or abs(a - b) <= REL_TOL * max(abs(a), abs(b))


def _ro_uri(path: Path) -> str:
    return "file:" + quote(path.resolve().as_posix(), safe="/:") + "?mode=ro"


def line_key_of(ref: dict | None) -> str:
    """綁定的鍵＝監控表同一個線鍵（``monitor.line_key``，唯一的產生處；§3.1）。"""
    from .monitor import line_key
    return line_key(ref)


# ---------------------------------------------------------------- 設定檢查

def _check_mapping(mapping: Any) -> dict:
    if not isinstance(mapping, dict):
        raise SourceError("config", "資料來源要有欄位對應（時間欄、製程參數、單位、時區、取樣間隔）。")
    if mapping.get("lab"):  # 2026-10 D1（W1 §5.3）：先擋下（寫錯的化驗值宣告也是這句），資料流收化驗值是 AF9b
        raise SourceError("config", "自動監控與「從 API 取得」的資料來源這一版不收化驗值（化驗值欄位）；化驗值請放在檔案裡，"
                                    "用資料管理的「上傳檔案」匯入成資料版本。")
    try:
        spec = canonical_mapping(mapping)
    except ValueError as exc:
        raise SourceError("config", f"欄位對應有誤：{exc}") from None
    features = list(spec.get("features") or [])
    if not spec.get("timestamp") or not features or len(set(features)) != len(features):
        raise SourceError("config", "欄位對應要指定時間欄與不重複的製程參數欄。")
    units = spec.get("units") or {}
    missing = [c for c in features if not str(units.get(c) or "").strip()]
    if missing:
        raise SourceError("config", f"每個製程參數都要註明單位（無因次請填 unitless）：{missing}")
    try:
        every = float(spec.get("sample_seconds"))
    except (TypeError, ValueError):
        every = float("nan")
    if not np.isfinite(every) or every <= 0:
        raise SourceError("config", "欄位對應要填預期取樣間隔（秒，正數）。")
    if spec.get("timezone"):
        try:
            _zone(spec["timezone"])
        except ValueError as exc:
            raise SourceError("config", str(exc)) from None
    if not spec.get("machine_column") and not str(spec.get("machine") or "").strip():
        raise SourceError("config", "請指定機台欄，或這份資料固定的機台名稱。")
    return spec


def _check_file_connection(conn: Any) -> dict:
    if not isinstance(conn, dict):
        raise SourceError("config", "檔案資料來源要填資料夾與檔名規則。")
    folder = str(conn.get("folder") or "").strip()
    if not folder:
        raise SourceError("config", "請填資料夾（例如 \\\\plant-share\\exports\\L1）。")
    try:  # D2（W1b §3.2）：規則與那句話搬到 data_workspace 共用，字與條件不變
        pattern = check_file_pattern(conn.get("pattern"))
    except ValueError:
        raise SourceError("config", FILE_PATTERN_RULE) from None
    parse = dict(conn.get("parse") or {})
    encoding = parse.get("encoding") or "utf-8-sig"
    delimiter = parse.get("delimiter") or ","
    header_row = parse.get("header_row", 1)
    if encoding not in ("utf-8-sig", "big5", "cp950") or delimiter not in (",", ";", "\t"):
        raise SourceError("config", "請選擇支援的 CSV 編碼（utf-8-sig、big5、cp950）與分隔符（逗號、分號、Tab）。")
    if isinstance(header_row, bool) or not isinstance(header_row, int) or not 1 <= header_row <= 50:
        raise SourceError("config", "表頭列須為 1–50 的整數。")
    sheet = parse.get("sheet")
    settle = conn.get("settle_seconds", DEFAULT_SETTLE_SECONDS)
    try:
        settle = float(settle)
    except (TypeError, ValueError):
        settle = float("nan")
    if not np.isfinite(settle) or settle < 0:
        raise SourceError("config", "等檔案寫完的秒數要是 0 以上的數字。")
    return {"folder": folder, "pattern": pattern,
            "parse": {"encoding": encoding, "delimiter": delimiter, "header_row": int(header_row),
                      "sheet": str(sheet) if sheet else None},
            "settle_seconds": settle}


# ---------------------------------------------------------------- API 設定（批次 7；§4.1 最小契約）

_ENV_ONLY = ("只能引用環境變數（寫成 {\"env\": \"變數名\"}；金鑰放在執行網頁與自動監控的 Windows 帳號的使用者環境變數），"
             "不得寫明文。")


def _env_name(value: Any, what: str, *, prefix: bool = False) -> str:
    """``{"env": 變數名}``（header 可另有 ``prefix``）→ 變數名；明文或其他寫法 → config。"""
    allowed = {"env", "prefix"} if prefix else {"env"}
    if isinstance(value, dict) and set(value) <= allowed and isinstance(value.get("env"), str) \
            and _ENV_NAME.fullmatch(value["env"].strip()) \
            and (not prefix or isinstance(value.get("prefix", ""), str)):
        return value["env"].strip()
    raise SourceError("config", f"{what}{_ENV_ONLY}")


def _api_number(conn: dict, key: str, lo: float, hi: float, label: str, *, integer: bool = False) -> float:
    value = conn.get(key, API_DEFAULTS[key])
    try:
        if isinstance(value, bool):
            raise TypeError
        number = float(value)
    except (TypeError, ValueError):
        number = float("nan")
    if not np.isfinite(number) or not lo <= number <= hi or (integer and number != int(number)):
        kind = "整數" if integer else "數字"
        raise SourceError("config", f"{label}要是 {lo:g}–{hi:g} 的{kind}（目前是「{value}」）。")
    return int(number) if integer else number


def _check_api_connection(conn: Any) -> dict:
    """API 連線設定（§4.1 最小契約）→ 正規化後的 dict；不合規 → config（白話、講怎麼改）。

    從設定面擋住明文憑證（T-I3）：網址不得含「帳號:密碼@」或查詢字串（參數一律放 ``params``）；``params`` 的值是文字或
    ``{"env": 變數名}``；``headers`` 的值只能引用環境變數；``auth`` 只能是 Bearer（一個變數）或 Basic（帳號、密碼兩個
    變數）。"""
    if not isinstance(conn, dict):
        raise SourceError("config", "API 資料來源要填網址、時間參數與回傳格式。")
    url = str(conn.get("url") or "").strip()
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        raise SourceError("config", f"網址看不懂：「{url}」。請寫成 https://主機/路徑 。") from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise SourceError("config", "網址要以 http:// 或 https:// 開頭，並寫出主機名稱（例如 https://pims.example/api/history）。")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise SourceError("config", "網址不得含「帳號:密碼@」：帳號與密碼請放在執行程式的 Windows 帳號環境變數，認證方式選 "
                                    "Basic 並填兩個變數名稱。")
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise SourceError("config", "網址不得含查詢字串（? 之後的部分）：參數請逐一填在「參數」欄；金鑰請用環境變數，建議放在"
                                    " header（放在參數會出現在網址裡，可能被代理伺服器或對方的紀錄記下）。")
    tp = conn.get("time_params")
    if not isinstance(tp, dict):
        raise SourceError("config", "請填時間參數：開始、結束的參數名稱與時間格式（ISO UTC 或 epoch 秒）。")
    start_name, end_name = str(tp.get("start") or "").strip(), str(tp.get("end") or "").strip()
    fmt = tp.get("format") or "iso_utc"
    if not start_name or not end_name or start_name == end_name:
        raise SourceError("config", "時間參數要填開始、結束兩個不同的參數名稱（例如 start、end）。")
    if fmt not in API_TIME_FORMATS:
        raise SourceError("config", "時間格式只支援 iso_utc（例如 2026-10-08T01:00:00Z）或 epoch_s（1970 年起算的秒數）。")
    raw_params = conn.get("params") or {}
    if not isinstance(raw_params, dict):
        raise SourceError("config", "參數要逐一填「名稱＝值」。")
    params: dict[str, Any] = {}
    for name, value in raw_params.items():
        name = str(name or "").strip()
        if not name:
            raise SourceError("config", "參數名稱不能空白。")
        if name in (start_name, end_name):
            raise SourceError("config", f"參數「{name}」和時間參數同名；時間由系統依每次要抓的時段填入。")
        if isinstance(value, dict):
            params[name] = {"env": _env_name(value, f"參數「{name}」的值若是金鑰，")}
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            params[name] = str(value)
        else:
            raise SourceError("config", f"參數「{name}」的值只能是文字，或引用環境變數（{{\"env\": \"變數名\"}}）。")
    raw_headers = conn.get("headers") or {}
    if not isinstance(raw_headers, dict):
        raise SourceError("config", f"header 要逐一填名稱，值{_ENV_ONLY}")
    headers: dict[str, dict] = {}
    for name, value in raw_headers.items():
        name = str(name or "").strip()
        if not _HEADER_NAME.fullmatch(name) or name.lower() in ("host", "content-length"):
            raise SourceError("config", f"header 名稱「{name}」不能使用。")
        env = _env_name(value, f"header「{name}」的值", prefix=True)
        headers[name] = {"env": env, "prefix": str(value.get("prefix") or "")}
    auth = conn.get("auth")
    if auth in (None, {}, {"type": "none"}):
        auth = None
    elif isinstance(auth, dict) and auth.get("type") == "bearer" and set(auth) <= {"type", "env"}:
        auth = {"type": "bearer", "env": _env_name({"env": auth.get("env")}, "Bearer 金鑰")}
    elif isinstance(auth, dict) and auth.get("type") == "basic" and set(auth) <= {"type", "user_env", "password_env"}:
        auth = {"type": "basic", "user_env": _env_name({"env": auth.get("user_env")}, "Basic 帳號"),
                "password_env": _env_name({"env": auth.get("password_env")}, "Basic 密碼")}
    else:
        raise SourceError("config", "認證方式只支援 Bearer（填存放金鑰的環境變數名稱）或 Basic（填存放帳號、密碼的兩個環境變數"
                                    f"名稱）；認證資料{_ENV_ONLY}")
    if auth is not None and any(h.lower() == "authorization" for h in headers):
        raise SourceError("config", "已經選了認證方式，header 不能再另填 Authorization。")
    resp = conn.get("response") or {}
    if not isinstance(resp, dict):
        resp = {}
    if resp.get("format", "json_records") == "json_records":
        path = str(resp.get("records_path") or "").strip()
        if any(not p for p in path.split(".")) and path:
            raise SourceError("config", "records_path 要寫成以點分隔的欄位名稱（例如 data.items）；回傳本身就是清單時留空。")
        response: dict[str, Any] = {"format": "json_records", "records_path": path}
    elif resp.get("format") == "csv":
        encoding, delimiter = resp.get("encoding") or "utf-8-sig", resp.get("delimiter") or ","
        if encoding not in ("utf-8-sig", "big5", "cp950") or delimiter not in (",", ";", "\t"):
            raise SourceError("config", "請選擇支援的 CSV 編碼（utf-8-sig、big5、cp950）與分隔符（逗號、分號、Tab）。")
        response = {"format": "csv", "encoding": encoding, "delimiter": delimiter}
    else:
        raise SourceError("config", "回傳格式只支援 JSON 記錄清單（json_records）或 CSV；本版只支援寬表（每筆一個時間點、"
                                    "各參數各一欄）。")
    return {"url": url, "params": params, "time_params": {"start": start_name, "end": end_name, "format": fmt},
            "headers": headers, "auth": auth, "response": response,
            "timeout_s": _api_number(conn, "timeout_s", 1, 300, "逾時秒數"),
            "retries": _api_number(conn, "retries", 0, 5, "網頁抓取的重試次數", integer=True),
            "backoff_s": _api_number(conn, "backoff_s", 0, 300, "重試間隔秒數"),
            "settle_seconds": _api_number(conn, "settle_seconds", 0, 86400, "不抓最近幾秒（資料還沒到齊）")}


def check_api_connection(conn: Any) -> dict:
    """畫面用（公開名稱）：檢查並正規化 API 連線設定；不合規 → SourceError('config')。"""
    return _check_api_connection(conn)


def check_mapping(mapping: Any) -> dict:
    """畫面用（公開名稱）：檢查並正規化欄位對應；不合規 → SourceError('config')。"""
    return _check_mapping(mapping)


def env_names(conn: dict | None) -> list[str]:
    """這份 API 設定用到的環境變數名稱（畫面與指令列只顯示名稱與「已設定／未設定」，不顯示值）。"""
    conn = conn or {}
    out = [v["env"] for v in (conn.get("params") or {}).values() if isinstance(v, dict)]
    out += [v["env"] for v in (conn.get("headers") or {}).values()]
    auth = conn.get("auth") or {}
    out += [auth[k] for k in ("env", "user_env", "password_env") if auth.get(k)]
    return list(dict.fromkeys(out))


def _mask_text(text: str, secrets: list[str]) -> str:
    for s in sorted(set(secrets), key=len, reverse=True):
        if s:
            text = text.replace(s, MASK)
    return text


def _mask_obj(value: Any, secrets: list[str]) -> Any:
    """把本次從環境變數取得的每個值逐字遮成 ***（遞迴；所有要存檔或顯示的文字都經過這裡）。"""
    if not secrets:
        return value
    if isinstance(value, str):
        return _mask_text(value, secrets)
    if isinstance(value, dict):
        return {_mask_obj(k, secrets): _mask_obj(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_obj(v, secrets) for v in value]
    if isinstance(value, tuple):
        return tuple(_mask_obj(v, secrets) for v in value)
    return value


def _mask_bytes(content: bytes, secrets: list[str]) -> bytes:
    for s in sorted(set(secrets), key=len, reverse=True):
        if s:
            content = content.replace(s.encode("utf-8"), MASK.encode())
    return content


def _mask_result(res: "IngestResult", secrets: list[str]) -> None:
    if not secrets:
        return
    for name in res.__dataclass_fields__:
        setattr(res, name, _mask_obj(getattr(res, name), secrets))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """不跟隨轉址：urllib 預設會把 Authorization 一起送到轉址後的網址（可能是另一台主機）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def http_fetch(url: str, params: dict, headers: dict, timeout_s: float) -> tuple[int, str, bytes]:
    """預設的抓取函式（urllib；``FetchFn``）：GET ``url?params``，回 (HTTP 狀態, Content-Type, 內容)。HTTP 錯誤也回狀態
    （由呼叫端分類）；連不上、逾時則拋 OSError 類例外。內容最多讀 10 MB＋1 位元組（呼叫端據此判斷過大）。"""
    full = url + ("?" + urlencode(params) if params else "")
    req = urllib.request.Request(full, headers=dict(headers or {}), method="GET")
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=float(timeout_s)) as resp:
            return int(resp.status), str(resp.headers.get("Content-Type") or ""), resp.read(RAW_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(65536) or b""
        except Exception:  # noqa: BLE001 —— 錯誤內容只是附帶說明
            body = b""
        ctype = str(exc.headers.get("Content-Type") or "") if exc.headers is not None else ""
        return int(exc.code), ctype, body


def _time_param(ns: int, fmt: str) -> str:
    if fmt == "epoch_s":
        return str(int(ns // 10**9))
    return pd.Timestamp(int(ns), tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_range(start: Any, end: Any) -> tuple[int, int]:
    """畫面填的開始、結束時間（含時差）→ (UTC 奈秒, UTC 奈秒)；沒填、沒時差、結束不晚於開始 → config。"""
    try:
        lo, hi = _ns(start), _ns(end)
    except (ValueError, TypeError) as exc:
        raise SourceError("config", f"時間無法辨識：{exc}") from None
    if lo is None or hi is None:
        raise SourceError("config", "請填開始與結束時間（含時差，例如 2026-10-08T09:00:00+08:00）。")
    if hi <= lo:
        raise SourceError("config", "結束時間要晚於開始時間。")
    return lo, hi


def _timed_out(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError)


# 暫時連不上時的下一步（P1-M7 收尾）：自動監控下一輪真的會再試；網頁的試抓、抓歷史資料是人按的按鈕，沒有「下一輪」。
AGAIN_MONITOR = "下一輪會再試；這不是「沒有新資料」。"
AGAIN_WEB = "請稍後再按一次；若一直失敗，請把這則訊息（含網址；有回應摘要時一併）交給 IT。"
_JSON_U = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")


def _unescape_u(text: str) -> str:
    """回應裡 JSON 的反斜線 u 加四碼跳脫 → 原字（含代理對）；還原不了的（例如落單的代理碼）原樣保留。"""
    def one(m: re.Match) -> str:
        try:
            out = json.loads('"' + m.group(0) + '"')
            out.encode("utf-8")
        except (ValueError, UnicodeEncodeError):
            return m.group(0)
        return out
    return _JSON_U.sub(one, text)


class _ApiClient:
    """一次收資料（或試抓、抓歷史）用的 API 呼叫者：讀環境變數（記下每個值供遮蔽）、送請求、分類錯誤、重試。

    ``secrets``＝呼叫端傳入的清單，本物件把讀到的每個值（含網址編碼、JSON 跳脫、Basic 的 base64）加進去；讀不到的
    變數 → ``auth``（訊息只有變數名稱與哪個程式讀不到）。所有錯誤訊息在這裡就已遮過金鑰。"""

    def __init__(self, conn: dict, *, environ: Any, reader: str, fetch: FetchFn | None, timeout_s: float,
                 retries: int, secrets: list[str], backoff_s: float = 0.0, sleep: Callable[[float], None] = time.sleep,
                 again: str = AGAIN_MONITOR):
        self.conn, self.reader, self.again = conn, reader, again
        self.fetch: FetchFn = fetch or http_fetch
        self.timeout_s, self.retries, self.backoff_s, self.sleep = float(timeout_s), int(retries), float(backoff_s), sleep
        self.secrets = secrets
        self.calls: list[dict] = []
        env = os.environ if environ is None else environ
        missing: list[str] = []

        def read(name: str) -> str:
            value = env.get(name)
            if value is None or str(value) == "":
                missing.append(name)
                return ""
            self._secret(str(value))
            return str(value)
        self.params = {k: read(v["env"]) if isinstance(v, dict) else v for k, v in conn["params"].items()}
        self.headers = {k: v["prefix"] + read(v["env"]) for k, v in conn["headers"].items()}
        auth = conn.get("auth")
        if auth and auth["type"] == "bearer":
            self.headers["Authorization"] = "Bearer " + read(auth["env"])
        elif auth and auth["type"] == "basic":
            user, password = read(auth["user_env"]), read(auth["password_env"])
            token = base64.b64encode(f"{user}:{password}".encode()).decode()
            self._secret(f"{user}:{password}")
            self._secret(token)
            self.headers["Authorization"] = "Basic " + token
        if missing:
            names = "、".join(dict.fromkeys(missing))
            raise SourceError("auth", f"讀不到環境變數 {names}（{reader}讀不到）。金鑰要設在執行{reader}的 Windows 帳號的使用者"
                                      f"環境變數裡，這裡只填變數名稱；設定或修改環境變數後，{reader}要重新啟動才讀得到。")

    def _secret(self, value: str) -> None:
        for v in (value, quote_plus(value), quote(value, safe=""), json.dumps(value)[1:-1]):
            if v and v not in self.secrets:
                self.secrets.append(v)

    def mask(self, value: Any) -> Any:
        return _mask_obj(value, self.secrets)

    def params_for(self, lo: int, hi: int) -> dict:
        tp = self.conn["time_params"]
        return {**self.params, tp["start"]: _time_param(lo, tp["format"]), tp["end"]: _time_param(hi, tp["format"])}

    def display(self, lo: int, hi: int) -> str:
        """請求網址（含參數）——金鑰已遮成 ***；錯誤訊息附上它，讓 IT 查得到是哪一個請求。"""
        return self.mask(self.conn["url"] + "?" + urlencode(self.params_for(lo, hi)))

    def _status_error(self, status: int, body: bytes, where: str) -> SourceError:
        # 回應摘要：先把 JSON 的反斜線 u 跳脫還原成可讀的字、遮金鑰，再截 300 字（遮完再截：金鑰跨在截斷點也不留前半段）
        snippet = " ".join(self.mask(_unescape_u(body[:4000].decode("utf-8", errors="replace"))).split())[:300]
        tail = f"網址：{where}" + (f"；回應：{snippet}" if snippet else "")
        names = "、".join(env_names(self.conn)) or "（這份設定沒有用到金鑰）"
        if status in (401, 403):
            return SourceError("auth", self.mask(f"API 拒絕認證（HTTP {status}）：請確認環境變數 {names} 的金鑰是否正確、是否過期"
                                                 f"（認證錯誤不會自動重試）。{tail}"))
        if 300 <= status < 400:
            return SourceError("config", self.mask(f"API 回應轉址（HTTP {status}）；系統不跟隨轉址（避免把金鑰送到別的網址），"
                                                   f"請改填最終的網址。{tail}"))
        if status == 429:
            return SourceError("unavailable", self.mask(f"API 暫時連不上（HTTP 429 限流：請求太頻繁）。{self.again}{tail}"),
                               retryable=True)
        if status >= 500:
            return SourceError("unavailable", self.mask(f"API 暫時連不上（HTTP {status}：服務暫時無法回應）。{self.again}{tail}"),
                               retryable=True)
        if status == 404:
            return SourceError("config", self.mask(f"找不到這個 API 網址（HTTP 404）：請確認網址。{tail}"))
        return SourceError("config", self.mask(f"API 不接受這個請求（HTTP {status}）：請確認參數名稱與時間格式設定。{tail}"))

    def get(self, lo: int, hi: int) -> bytes:
        """要 (lo, hi] 這段時間的資料（回原始內容）；暫時錯誤依 ``retries`` 重試，認證與設定錯誤不重試。"""
        params = self.params_for(lo, hi)
        where = self.display(lo, hi)
        attempt = 0
        while True:
            attempt += 1
            t0 = time.monotonic()
            try:
                status, _ctype, body = self.fetch(self.conn["url"], params, dict(self.headers), self.timeout_s)
            except Exception as exc:  # noqa: BLE001 —— 抓取函式邊界：網路例外一律轉成白話、已遮金鑰的錯誤
                why = (f"等了 {self.timeout_s:g} 秒沒有回應，逾時" if _timed_out(exc) else
                       f"{type(exc).__name__}：{exc}")
                err = SourceError("unavailable", self.mask(f"API 暫時連不上（{why}）。{self.again}網址：{where}"),
                                  retryable=True)
            else:
                if len(body) > RAW_MAX_BYTES:
                    raise SourceError("too_large", self.mask(f"API 一次回傳超過 {RAW_MAX_BYTES // 1024 // 1024} MB：請縮短時間"
                                                             f"範圍或請 IT 提供分頁。網址：{where}"))
                if 200 <= int(status) < 300:
                    self.calls.append({"start": _ts_text(lo), "end": _ts_text(hi), "status": int(status),
                                       "attempts": attempt, "bytes": len(body),
                                       "sha256": hashlib.sha256(body).hexdigest(),
                                       "elapsed_s": round(time.monotonic() - t0, 3)})
                    return body
                err = self._status_error(int(status), body, where)
            if not err.retryable or attempt > self.retries:
                raise err
            if self.backoff_s > 0:
                self.sleep(self.backoff_s)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _table_bytes(columns: list[str], rows: Any) -> bytes:
    """寬表 → CSV 位元組（與匯出檔同一種表格；之後走同一個 ``read_table``）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def _parse_response(body: bytes, response: dict, label: str) -> pd.DataFrame | None:
    """API 回傳 → 原始表（全部是文字，與 CSV 匯出檔經 ``read_table`` 讀出來的一樣；T-I1）；沒有資料 → None。
    JSON 記錄每筆的欄位要相同、不能是巢狀（本版只支援寬表），否則 ``format``。"""
    if response["format"] == "csv":
        try:
            text = body.decode(response["encoding"])
        except UnicodeDecodeError:
            raise SourceError("format", f"{label}：回傳的文字編碼不是設定的 {response['encoding']}。") from None
        if sum(1 for line in text.splitlines() if line.strip()) <= 1:
            return None
        try:
            return read_table(body, ".csv", header_row=1, encoding=response["encoding"],
                              delimiter=response["delimiter"], max_rows=None)
        except ValueError as exc:
            raise SourceError("format", f"{label}：回傳的 CSV 讀不懂：{exc}") from None
    try:
        obj = json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        head = " ".join(body[:120].decode("utf-8", errors="replace").split())
        raise SourceError("format", f"{label}：回傳的內容不是 JSON（開頭是「{head}」）。請確認網址與回傳格式設定。") from None
    path = response.get("records_path") or ""
    for key in [k for k in path.split(".") if k]:
        if not isinstance(obj, dict) or key not in obj:
            have = "、".join(list(obj)[:10]) if isinstance(obj, dict) else type(obj).__name__
            raise SourceError("format", f"{label}：回傳內容找不到 records_path「{path}」（在「{key}」這一層，有的是：{have}）。")
        obj = obj[key]
    if not isinstance(obj, list):
        raise SourceError("format", f"{label}：records_path「{path or '（回傳本身）'}」不是一串記錄（清單）。")
    if not obj:
        return None
    keys: list[str] | None = None
    rows = []
    for n, rec in enumerate(obj, 1):
        if not isinstance(rec, dict):
            raise SourceError("format", f"{label}：第 {n} 筆不是一筆記錄（本版只支援每筆一個時間點、各參數各一欄的寬表）。")
        if keys is None:
            keys = [str(k) for k in rec]
        elif set(rec) != set(keys):
            more, less = sorted(set(rec) - set(keys)), sorted(set(keys) - set(rec))
            raise SourceError("format", f"{label}：第 {n} 筆的欄位和第 1 筆不同（多了 {more or '無'}、少了 {less or '無'}）。各筆欄位"
                                        "要一致；這批不收。")
        nested = [k for k, v in rec.items() if isinstance(v, (dict, list))]
        if nested:
            raise SourceError("format", f"{label}：第 {n} 筆的 {nested[0]} 是巢狀資料。本版只支援寬表（每筆一個時間點、各參數"
                                        "各一欄）；長表或巢狀格式要等 IT 提供規格後再加。")
        rows.append([_cell(rec[k]) for k in keys])
    assert keys is not None
    try:
        return read_table(_table_bytes(keys, rows), ".csv", header_row=1, max_rows=None)
    except ValueError as exc:
        raise SourceError("format", f"{label}：{exc}") from None


def _api_window(raw: pd.DataFrame, mapping: dict, label: str, lo: int, hi: int, *, first: bool,
                columns: list[str] | None = None) -> tuple[pd.DataFrame, np.ndarray, int]:
    """一段 API 回傳 → 只留請求時段內的列（``first``＝第一段含開始時間本身）。回傳時間必須由早到晚（§4.5），否則
    ``format``；``columns``＝前幾段的欄名，各段要一致。回 (留下的原始列, 每列的回傳筆號, 時段外略過的筆數)。"""
    names = list(raw.columns)
    if columns is not None and names != columns:
        raise SourceError("format", f"{label}：這一段回傳的欄位（{names}）和前一段（{columns}）不同；這批不收。")
    needed = [mapping["timestamp"], *mapping["features"]] + [mapping[k] for k in (
        "machine_column", "product_column", "mode_column", "campaign_column") if mapping.get(k)]
    missing = [c for c in needed if c not in names]
    if missing:
        raise SourceError("format", f"{label}：回傳少了欄位 {missing}（欄位改名或少欄）。這批不收；請確認 API 參數，或修改資料來源"
                                    "設定的欄位對應。")
    number = np.asarray(raw.attrs.get("source_rows") or np.arange(2, len(raw) + 2), dtype=int) - 1
    try:
        t = _clock(raw[mapping["timestamp"]], mapping.get("timezone"), number).asi8
    except ValueError as exc:
        raise SourceError("data_invalid", f"{label}：{exc}（這裡的第幾列＝回傳的第幾筆）") from None
    back = np.flatnonzero(np.diff(t) < 0)
    if back.size:
        k = int(back[0]) + 1
        col = raw[mapping["timestamp"]]
        raise SourceError("format", f"{label}：回傳的時間不是由早到晚：第 {int(number[k])} 筆「{col.iloc[k]}」比上一筆「"
                                    f"{col.iloc[k - 1]}」早。本版要求回傳依時間由早到晚排列；這批不收。")
    keep = ((t >= lo) if first else (t > lo)) & (t <= hi)
    sub = raw.iloc[np.flatnonzero(keep)].reset_index(drop=True)
    return sub, number[keep], int((~keep).sum())


def contract_mismatch(contract: dict, spec: dict) -> list[str]:
    """綁定契約（模型的參數、單位、取樣間隔）與資料來源設定不符之處（白話；T-I17）。本版不自動換算、不重取樣。"""
    mapping = spec.get("mapping") or {}
    features, units = list(mapping.get("features") or []), mapping.get("units") or {}
    out = []
    for col in contract.get("x_columns") or []:
        if col not in features:
            out.append(f"{col}：資料來源設定沒有這個參數")
            continue
        want, got = str((contract.get("units") or {}).get(col) or "").strip(), str(units.get(col) or "").strip()
        if want != got:
            out.append(f"{col} 單位：模型 {want or '（未填）'}、資料來源 {got or '（未填）'}（本版不自動換算）")
    a, b = contract.get("sample_seconds"), mapping.get("sample_seconds")
    if a is not None and b is not None and float(a) != float(b):
        out.append(f"取樣間隔：模型 {float(a):g} 秒、資料來源 {float(b):g} 秒（本版不自動重取樣）")
    if not contract.get("x_columns"):
        out.append("契約沒有列出模型的製程參數")
    return out


def stream_key(spec: dict, machine: str) -> str:
    """決定「同一條資料流」的部分（D-7）：連線設定去掉傳輸設定、欄位對應、機台。"""
    kind = spec["kind"]
    conn = {k: v for k, v in (spec.get("connection") or {}).items() if k not in TRANSPORT_KEYS.get(kind, ())}
    return _digest([kind, conn, spec.get("mapping"), str(machine)])


# ---------------------------------------------------------------- 資料流（讀）

class StreamSource:
    """一條資料流（滿足 ``sources.DataSource`` 協定：runner 唯一依賴）。依列號範圍查詢，不整條載入。
    ``source_id``＝stream_id（``poll_once`` 的 identity 納入它 → 換資料流一定要新的 RunnerState）。"""

    def __init__(self, path: Path, stream_id: str, features: list[str], x_columns):
        self.path, self.source_id = Path(path), str(stream_id)
        self.features = list(features)
        self.x_columns = tuple(x_columns)
        missing = [c for c in self.x_columns if c not in self.features]
        if missing:
            raise ValueError(f"資料流沒有這些參數：{missing}（資料流參數：{self.features}）")
        self._idx = [self.features.index(c) for c in self.x_columns]

    @contextmanager
    def _con(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(_ro_uri(self.path), uri=True, timeout=15)
        try:
            yield con
        finally:
            con.close()

    def __len__(self) -> int:
        with self._con() as con:
            r = con.execute("SELECT MAX(row) FROM rows").fetchone()
        return 0 if r[0] is None else int(r[0]) + 1

    def _x(self, blobs: list[bytes], cols: list[int]) -> np.ndarray:
        if not blobs:
            return np.empty((0, len(cols)), dtype=float)
        return np.vstack([np.frombuffer(b, dtype="<f8") for b in blobs])[:, cols]

    def x_slice(self, start: int, end: int) -> np.ndarray:
        with self._con() as con:
            blobs = [r[0] for r in con.execute("SELECT x FROM rows WHERE row>=? AND row<? ORDER BY row",
                                               (int(start), int(end)))]
        return self._x(blobs, self._idx)

    def frame(self, start: int = 0, end: int | None = None) -> pd.DataFrame:
        """timestamp（UTC）、machine_id、grade_label、mode、campaign_id、source_ref、各參數（資料流的全部參數）。"""
        sql = "SELECT row, ts, machine_id, grade_label, mode, campaign_id, source_ref, x FROM rows WHERE row>=?"
        args: list = [int(start)]
        if end is not None:
            sql += " AND row<?"
            args.append(int(end))
        with self._con() as con:
            rows = con.execute(sql + " ORDER BY row", args).fetchall()
        out = pd.DataFrame({"row": [r[0] for r in rows],
                            "timestamp": pd.to_datetime([r[1] for r in rows], utc=True),
                            "machine_id": [r[2] for r in rows], "grade_label": [r[3] for r in rows],
                            "mode": [r[4] for r in rows], "campaign_id": [r[5] for r in rows],
                            "source_ref": [r[6] for r in rows]})
        x = self._x([r[7] for r in rows], list(range(len(self.features))))
        for j, col in enumerate(self.features):
            out[col] = x[:, j] if len(rows) else np.empty(0)
        return out

    def last_row_info(self) -> dict | None:
        """最後一列的時間與分段欄（給下一條接續的資料流當「上一列」；§6.3）。"""
        with self._con() as con:
            r = con.execute("SELECT row, ts, machine_id, grade_label, mode, campaign_id FROM rows "
                            "ORDER BY row DESC LIMIT 1").fetchone()
        if r is None:
            return None
        return {"row": int(r[0]), "timestamp": r[1], "machine_id": r[2], "grade_label": r[3], "mode": r[4],
                "campaign_id": r[5]}


# ---------------------------------------------------------------- 設定與綁定

class SourceCatalog:
    """資料來源設定、線的綁定與資料流（建在 DATA_DIR）。讀取一律唯讀（不建檔、不建表）；寫入才建表。"""

    def __init__(self, data_dir: Any):
        self.root = Path(data_dir)
        self.db = self.root / "catalog.sqlite3"

    # ---------- catalog.sqlite3
    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.root.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.db, timeout=15)
        con.row_factory = sqlite3.Row
        try:
            with con:
                con.executescript(_SPEC_TABLES)
            yield con
        finally:
            con.close()

    @contextmanager
    def _ro(self) -> Iterator[sqlite3.Connection | None]:
        if not self.db.is_file():
            yield None
            return
        try:
            con = sqlite3.connect(_ro_uri(self.db), uri=True, timeout=15)
        except sqlite3.Error as exc:
            raise SourceError("catalog_unreadable", f"資料管理資料庫讀不到：{self.db}（{exc}）") from None
        con.row_factory = sqlite3.Row
        try:
            found = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='line_sources'").fetchone()
            yield con if found else None
        finally:
            con.close()

    def _records(self, con, kind: str) -> list[dict]:
        return [json.loads(r["body"]) for r in con.execute("SELECT body FROM source_records WHERE kind=?", (kind,))]

    # ---------- 設定
    def save_spec(self, spec: dict, *, by: str, reason: str, expected_revision: int | None = None) -> dict:
        """新增或改版一份資料來源設定（封存、不可改；舊版保留）。改既有設定要帶 ``expected_revision``（畫面上看到的
        版本），不符 → SourceError('changed')，不會蓋掉別人剛存的版本。kind＝'file'（共用資料夾的匯出檔）或 'api'
        （§4.1 最小契約；金鑰只能引用環境變數，見 ``_check_api_connection``）。"""
        by, reason = str(by or "").strip(), str(reason or "").strip()
        if not by or not reason:
            raise SourceError("config", "請填設定人與理由（會留紀錄）。")
        kind = (spec or {}).get("kind")
        if kind not in ("file", "api"):
            raise SourceError("config", "資料來源只支援檔案（共用資料夾的匯出檔，或一直長大的檔）或 API。")
        title = str(spec.get("title") or "").strip()[:100]
        if not title:
            raise SourceError("config", "請幫這個資料來源取個名稱（例如「A 線 DCS 匯出檔」）。")
        conn = _check_file_connection(spec.get("connection")) if kind == "file" else \
            _check_api_connection(spec.get("connection"))
        body = {"kind": kind, "title": title, "connection": conn, "mapping": _check_mapping(spec.get("mapping"))}
        with self._db() as con:
            con.execute("BEGIN IMMEDIATE")
            sid = spec.get("id")
            if sid:
                old = self._latest_spec(con, sid)
                if old is None:
                    raise SourceError("config", "找不到這份資料來源設定，請重新選擇。")
                if expected_revision is None or int(expected_revision) != int(old["revision"]):
                    raise SourceError("changed", f"這份資料來源設定剛被 {old.get('created_by')} 改成第 {old['revision']} 版"
                                                 f"（{old.get('created_at')}），請重新整理後再改。")
                rev = int(old["revision"]) + 1
            else:
                sid, rev = uuid4().hex, 1
            rec = {**body, "id": sid, "revision": rev, "created_by": by, "created_at": _now_iso(), "reason": reason}
            con.execute("INSERT INTO source_records VALUES (?,?,?)", ("spec", f"{sid}:{rev}", _json(rec)))
            con.commit()
        return rec

    def _latest_spec(self, con, spec_id: str, revision: int | None = None) -> dict | None:
        found = [s for s in self._records(con, "spec") if s["id"] == spec_id
                 and (revision is None or int(s["revision"]) == int(revision))]
        return max(found, key=lambda s: int(s["revision"])) if found else None

    def spec(self, spec_id: str, revision: int | None = None) -> dict:
        with self._ro() as con:
            found = self._latest_spec(con, spec_id, revision) if con is not None else None
        if found is None:
            raise SourceError("config", "找不到這份資料來源設定（或這個版本），請重新選擇。")
        return found

    def specs(self) -> list[dict]:
        """每份設定的最新版本（新到舊）。"""
        with self._ro() as con:
            recs = self._records(con, "spec") if con is not None else []
        latest: dict[str, dict] = {}
        for s in recs:
            if s["id"] not in latest or int(s["revision"]) > int(latest[s["id"]]["revision"]):
                latest[s["id"]] = s
        return sorted(latest.values(), key=lambda s: s.get("created_at") or "", reverse=True)

    # ---------- 綁定
    def _process(self, registry_path: Any, process_id: str) -> tuple[dict, dict, str]:
        try:
            proc = AssetStore(str(registry_path)).get_process(process_id)
        except KeyError:
            raise SourceError("config", f"找不到這條線（{process_id}），可能已刪除。") from None
        if proc.get("deleted"):
            raise SourceError("config", f"這條線（{proc.get('display_name') or process_id}）已刪除，不能綁資料來源。")
        ref = policy.line_ref(proc)
        try:
            key = line_key_of(ref)
        except ValueError as exc:
            raise SourceError("config", str(exc)) from None
        assert ref is not None
        return proc, ref, key

    def _current(self, con, key: str) -> tuple[int, dict] | None:
        r = con.execute("SELECT revision, binding_id FROM line_sources WHERE line_key=?", (key,)).fetchone()
        if r is None:
            return None
        b = con.execute("SELECT body FROM source_records WHERE kind='binding' AND id=?", (r["binding_id"],)).fetchone()
        if b is None:
            raise SourceError("catalog_unreadable", "這條線的資料來源綁定紀錄不見了（資料管理資料庫不完整）。")
        return int(r["revision"]), json.loads(b["body"])

    def binding_for(self, ref: dict | None) -> dict | None:
        """這條線（line_ref）目前的綁定；沒有綁、或線身分不符（刪掉重建）→ None。不讀 registry（呼叫端已讀）。"""
        if not ref or not ref.get("created_at"):
            return None
        key = line_key_of(ref)
        with self._ro() as con:
            if con is None:
                return None
            cur = self._current(con, key)
        if cur is None or not policy.same_line(cur[1].get("line"), ref):
            return None
        return cur[1]

    def binding(self, registry_path: Any, process_id: str) -> dict | None:
        """這條線目前的綁定；沒綁、線已刪除或刪掉重建（建立時間不同）→ None。registry 讀不到 → RegistryUnreadable
        （不回 None：C4「清單損毀仍回報成功」）。"""
        try:
            proc = AssetStore(str(registry_path)).get_process(process_id)
        except KeyError:
            return None
        if proc.get("deleted"):
            return None
        return self.binding_for(policy.line_ref(proc))

    def bind_line(self, registry_path: Any, process_id: str, spec_id: str, *, machine: str, start_after: Any,
                  contract: dict, by: str, reason: str, expected_revision: int | None = None,
                  spec_revision: int | None = None) -> dict:
        """把一條線綁到某份資料來源設定（預設最新版本）。改綁要帶 ``expected_revision``（畫面上看到的綁定版本）。

        資料流（D-7）：與目前綁定的「資料語意」相同（只改傳輸設定）→ 同一條資料流；不同 → 新資料流，從目前水位之後
        接續（``continues_from_ts``）。``start_after``＝只收這個時間之後的資料（含時差；None＝不限），只對新資料流
        有效。契約與設定不符（單位、取樣間隔、少參數）→ SourceError('config')，指名參數與兩個值（T-I17）。"""
        return self._bind(registry_path, process_id, spec_id, machine=machine, start_after=start_after,
                          contract=contract, by=by, reason=reason, expected_revision=expected_revision,
                          spec_revision=spec_revision, rebase=False)

    def rebase(self, registry_path: Any, process_id: str, *, start_after: Any, by: str, reason: str,
               expected_revision: int | None = None) -> dict:
        """從指定時間之後重新開始收（新資料流；舊資料流保留不改；有稽核）。用在來源被整個換掉等疑似換檔的情況。"""
        _proc, ref, key = self._process(registry_path, process_id)
        with self._ro() as con:
            cur = self._current(con, key) if con is not None else None
        if cur is None or not policy.same_line(cur[1].get("line"), ref):
            raise SourceError("config", "這條線還沒有綁資料來源。")
        b = cur[1]
        if start_after is None or str(start_after).strip() == "":
            raise SourceError("config", "請填要從哪個時間之後重新開始收（含時差）。")
        return self._bind(registry_path, process_id, b["spec"]["id"], machine=b["machine"], start_after=start_after,
                          contract=b["contract"], by=by, reason=reason,
                          expected_revision=cur[0] if expected_revision is None else expected_revision,
                          spec_revision=b["spec"]["revision"], rebase=True)

    def _bind(self, registry_path, process_id, spec_id, *, machine, start_after, contract, by, reason,
              expected_revision, spec_revision, rebase: bool) -> dict:
        by, reason = str(by or "").strip(), str(reason or "").strip()
        if not by or not reason:
            raise SourceError("config", "請填設定人與理由（會留紀錄）。")
        _proc, ref, key = self._process(registry_path, process_id)
        spec = self.spec(spec_id, spec_revision)
        machine = str(machine or "").strip()
        mapping = spec["mapping"]
        if not machine:
            raise SourceError("config", "請選擇這條線對應的機台（一條線＝一個機台）。")
        if not mapping.get("machine_column") and machine != str(mapping.get("machine") or "").strip():
            raise SourceError("config", f"這份資料來源的機台固定是「{mapping.get('machine')}」，不是「{machine}」。")
        contract = dict(contract or {})
        bad = contract_mismatch(contract, spec)
        if bad:
            raise SourceError("config", "資料來源設定和這條線的模型對不上，沒有綁定：" + "；".join(bad))
        try:
            start_ns = _ns(start_after)
        except (ValueError, TypeError) as exc:
            raise SourceError("config", f"開始收的時間無法辨識：{exc}") from None
        contract = {"x_columns": list(contract["x_columns"]), "units": {c: contract["units"][c]
                                                                       for c in contract["x_columns"]},
                    "sample_seconds": float(contract.get("sample_seconds") or mapping["sample_seconds"]),
                    "timezone": contract.get("timezone") or mapping.get("timezone"),
                    "mapping_sha256": _digest(mapping)}
        skey = stream_key(spec, machine)
        with self._db() as con:
            con.execute("BEGIN IMMEDIATE")
            cur = self._current(con, key)
            prev = cur[1] if cur is not None and policy.same_line(cur[1].get("line"), ref) else None
            rev_now = cur[0] if cur is not None else 0
            if (expected_revision or 0) != rev_now:
                who = f"{prev.get('by')} 於 {prev.get('at')} " if prev else ""
                raise SourceError("changed", f"這條線的資料來源綁定剛被{who}改成第 {rev_now} 版，請重新整理後再改"
                                             f"（畫面上看到的是第 {expected_revision or 0} 版）。")
            if prev is not None and not rebase and prev.get("stream_key") == skey:
                stream_id = prev["stream_id"]
                pred, cont, start_text = prev.get("predecessor_stream_id"), prev.get("continues_from_ts"), prev.get(
                    "start_after")
                new_stream = False
            else:
                stream_id, new_stream = uuid4().hex, True
                pred = prev["stream_id"] if prev else None
                cont = None
                if prev is not None and not rebase:  # 換來源：從目前水位之後接續，不重收已收過的時段
                    wm = self._watermark(prev["stream_id"])
                    cont = wm or prev.get("continues_from_ts") or prev.get("start_after")
                    cont_ns = _ns(cont)
                    if cont_ns is not None and (start_ns is None or start_ns < cont_ns):
                        start_ns = cont_ns
                start_text = _ts_text(start_ns) if start_ns is not None else None
            if spec["kind"] == "api" and start_text is None:
                raise SourceError("config", "API 資料來源要填開始收的時間（「只收這個時間之後」，含時差）：API 只能依時間要資料，"
                                            "沒有開始時間就不知道從哪裡要起（不會預設抓全部歷史）。")
            binding = {"id": uuid4().hex, "revision": rev_now + 1, "previous_id": prev["id"] if prev else None,
                       "line": ref, "spec": {"id": spec["id"], "revision": int(spec["revision"]),
                                             "title": spec["title"]},
                       "stream_id": stream_id, "stream_key": skey, "predecessor_stream_id": pred,
                       "continues_from_ts": cont, "machine": machine, "start_after": start_text,
                       "contract": contract, "by": by, "reason": reason, "at": _now_iso(),
                       "action": "rebase" if rebase else ("bind" if prev is None else "rebind"),
                       "new_stream": new_stream}
            if new_stream:
                self._create_stream(stream_id, binding, spec)
            con.execute("INSERT INTO source_records VALUES (?,?,?)", ("binding", binding["id"], _json(binding)))
            con.execute("INSERT OR REPLACE INTO line_sources VALUES (?,?,?)", (key, binding["revision"], binding["id"]))
            con.commit()
        return binding

    def current_bindings(self) -> list[dict]:
        """每條線目前的綁定（資料來源設定清單用；唯讀）。"""
        with self._ro() as con:
            if con is None:
                return []
            ids = [r["binding_id"] for r in con.execute("SELECT binding_id FROM line_sources")]
            out = []
            for bid in ids:
                b = con.execute("SELECT body FROM source_records WHERE kind='binding' AND id=?", (bid,)).fetchone()
                if b is not None:
                    out.append(json.loads(b["body"]))
        return out

    def bindings_history(self, ref: dict | None) -> list[dict]:
        """這條線的綁定歷程（舊到新；稽核用）。"""
        if not ref or not ref.get("created_at"):
            return []
        with self._ro() as con:
            recs = self._records(con, "binding") if con is not None else []
        return sorted((b for b in recs if policy.same_line(b.get("line"), ref)), key=lambda b: int(b["revision"]))

    # ---------- 資料流檔
    def stream_path(self, stream_id: str) -> Path:
        if not isinstance(stream_id, str) or len(stream_id) != 32 or any(c not in "0123456789abcdef" for c in stream_id):
            raise SourceError("config", f"資料流代號格式不對：{stream_id!r}")
        return self.root / STREAM_DIR / f"{stream_id}.sqlite3"

    def _create_stream(self, stream_id: str, binding: dict, spec: dict) -> None:
        path = self.stream_path(stream_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path, timeout=15)
        try:
            with con:
                con.executescript(_STREAM_TABLES)
                meta = {"stream_id": stream_id, "features": list(spec["mapping"]["features"]),
                        "machine": binding["machine"], "title": spec["title"], "line": binding["line"],
                        "start_after": binding["start_after"], "predecessor_stream_id": binding["predecessor_stream_id"],
                        "continues_from_ts": binding["continues_from_ts"], "created_at": binding["at"],
                        "timezone": spec["mapping"].get("timezone"), "sample_seconds": spec["mapping"]["sample_seconds"]}
                con.execute("INSERT OR IGNORE INTO meta VALUES (1, ?)", (_json(meta),))
                con.execute("INSERT OR IGNORE INTO cursor VALUES (1, 0, ?)",
                            (_json({"watermark": None, "files": {}, "consecutive_failures": 0, "rows": 0}),))
        finally:
            con.close()

    @contextmanager
    def _stream_ro(self, stream_id: str) -> Iterator[sqlite3.Connection]:
        path = self.stream_path(stream_id)
        if not path.is_file():
            raise SourceError("catalog_unreadable", f"找不到資料流檔：{path}（請確認 HEALTH_INDEX_DATA_DIR，或從備份還原）。")
        con = sqlite3.connect(_ro_uri(path), uri=True, timeout=15)
        try:
            yield con
        finally:
            con.close()

    def stream_meta(self, stream_id: str) -> dict:
        with self._stream_ro(stream_id) as con:
            r = con.execute("SELECT body FROM meta WHERE id=1").fetchone()
        if r is None:
            raise SourceError("catalog_unreadable", "資料流檔不完整（缺少說明）。")
        return json.loads(r[0])

    def _watermark(self, stream_id: str) -> str | None:
        try:
            with self._stream_ro(stream_id) as con:
                return _read_cursor(con)[1].get("watermark")
        except SourceError:
            return None

    def stream_units(self, stream_id: str) -> dict | None:
        """這條資料流的參數單位（畫面流程定稿 L3 §3.1：「偏多少」附單位）：取開這條資料流的綁定紀錄（新到舊第一筆
        stream_id 相同的）宣告的契約單位，鍵＝資料流欄名。找不到綁定紀錄或資料庫讀不到 → None（不猜）。唯讀。"""
        try:
            with self._ro() as con:
                recs = self._records(con, "binding") if con is not None else []
        except (SourceError, sqlite3.Error):
            return None
        mine = [b for b in recs if b.get("stream_id") == stream_id]
        if not mine:
            return None
        latest = max(mine, key=lambda b: (str(b.get("at") or ""), int(b.get("revision") or 0)))
        return dict((latest.get("contract") or {}).get("units") or {})

    def stream(self, stream_id: str, x_columns) -> StreamSource:
        meta = self.stream_meta(stream_id)
        return StreamSource(self.stream_path(stream_id), stream_id, meta["features"], x_columns)

    def contract_problems(self, binding: dict, bundle: Any, model_record: dict | None, *,
                          columns: list[str] | None = None) -> list[str]:
        """評分前核對契約（§4.3、§6.5-3、M21）：模型要的參數資料流有沒有、單位與取樣間隔和綁定契約是否一致（白話；
        有任何一條 → 自動監控不評分）。本版不自動換算單位、不重取樣。

        ``columns``＝資料流裡對應模型各參數的欄名（資料管理套用版本的欄位對應；None＝與模型同名）。單位與取樣間隔只在
        模型有記下時比對（自家資料模型的 ``provenance``；示範資料模型沒有記單位，無從比對，不猜）。"""
        cols = list(getattr(bundle, "x_columns", ()) or ())
        mapped = list(columns) if columns is not None else cols
        out = []
        try:
            features = list(self.stream_meta(binding["stream_id"])["features"])
        except SourceError as exc:
            return [str(exc)]
        contract = binding.get("contract") or {}
        bound = list(contract.get("x_columns") or [])
        for col, src in zip(cols, mapped):
            name = col if src == col else f"{col}（資料流欄位 {src}）"
            if src not in features:
                out.append(f"{name}：資料流沒有這個參數（資料流參數：{'、'.join(features)}）")
            elif bound and src not in bound:
                out.append(f"{name}：這條線綁定資料來源時沒有列入這個參數")
        prov = (model_record or {}).get("provenance") or getattr(bundle, "provenance", None) or {}
        units, have = prov.get("units") or {}, contract.get("units") or {}
        for col, src in zip(cols, mapped):
            want, got = str(units.get(col) or "").strip(), str(have.get(src) or "").strip()
            if want and got and want != got:
                out.append(f"{col} 單位：模型 {want}、資料來源 {got}（本版不自動換算）")
        a, b = prov.get("sample_seconds"), contract.get("sample_seconds")
        if a is not None and b is not None and float(a) != float(b):
            out.append(f"取樣間隔：模型 {float(a):g} 秒、資料來源 {float(b):g} 秒（本版不自動重取樣）")
        return out

    def stream_info(self, stream_id: str) -> dict:
        """畫面用：資料流大小、列數、水位、最近一次成功、連續失敗次數。"""
        path = self.stream_path(stream_id)
        with self._stream_ro(stream_id) as con:
            version, cur = _read_cursor(con)
            n = con.execute("SELECT MAX(row) FROM rows").fetchone()[0]
        return {"stream_id": stream_id, "bytes": path.stat().st_size, "rows": 0 if n is None else int(n) + 1,
                "watermark": cur.get("watermark"), "last_success_at": cur.get("last_success_at"),
                "last_new_data_at": cur.get("last_new_data_at"), "consecutive_failures": cur.get("consecutive_failures", 0),
                "last_error": cur.get("last_error"), "pending": cur.get("pending") or {}, "version": version}

    def runs(self, stream_id: str, limit: int = 50) -> list[dict]:
        """最近的抓取紀錄（新到舊；唯一的抓取紀錄，監控的線狀態只存它的 run_id）。"""
        with self._stream_ro(stream_id) as con:
            rows = con.execute("SELECT body FROM runs ORDER BY rowid DESC LIMIT ?", (int(limit),)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def corrections(self, stream_id: str, limit: int = 200) -> list[dict]:
        with self._stream_ro(stream_id) as con:
            rows = con.execute("SELECT ts, col, kind, first, later, source_ref, run_id, found_at FROM corrections "
                               "ORDER BY id LIMIT ?", (int(limit),)).fetchall()
        return [dict(zip(("ts", "col", "kind", "first", "later", "source_ref", "run_id", "found_at"), r)) for r in rows]

    # ---------- API：試抓、抓歷史資料（批次 7）
    def test_spec(self, spec: dict, *, start: Any, end: Any, fetch: FetchFn | None = None, environ: Any = None,
                  timeout_s: float = 10, reader: str = "網頁") -> dict:
        """試抓（§4.3）：用一份 API 設定（可以是還沒存的草稿，``mapping`` 可省略）要 ``(start, end]`` 的第一段（最多 24
        小時）資料，回傳欄位、筆數、前幾筆（文字原樣）與遮過金鑰的請求網址。**不封存、不建資料版本、不寫任何檔**；不重試
        （人在等，結果直接顯示）。有欄位對應時另外試一次正規化，把問題（缺欄、時間格式、沒宣告的文字…）列在
        ``problems``。不拋 SourceError：錯誤放在 ``error``（已遮金鑰）。``frame``＝原始表（畫面預覽用）。"""
        t0 = time.monotonic()
        out: dict = {"ok": False, "columns": [], "rows": [], "n_records": 0, "url": None, "message": "",
                     "problems": [], "normalized": None, "error": None, "elapsed_s": 0.0, "frame": None}
        secrets: list[str] = []
        try:
            if (spec or {}).get("kind") != "api":
                raise SourceError("config", "試抓只用在 API 資料來源（檔案來源請直接看資料夾裡的檔）。")
            conn = _check_api_connection(spec.get("connection"))
            mapping = _check_mapping(spec["mapping"]) if spec.get("mapping") else None
            lo, hi = _time_range(start, end)
            hi = min(hi, lo + API_SPAN_NS)
            client = _ApiClient(conn, environ=environ, reader=reader, fetch=fetch, secrets=secrets,
                                timeout_s=timeout_s, retries=0, again=AGAIN_WEB)
            out["url"] = client.display(lo, hi)
            body = client.get(lo, hi)
            raw = _parse_response(body, conn["response"], "試抓")
            if raw is None:
                out.update(ok=True, message="這段時間 API 沒有回傳任何資料（請確認時間範圍與參數）。")
            else:
                out.update(ok=True, columns=list(raw.columns), n_records=len(raw), frame=raw,
                           rows=raw.head(API_PREVIEW_ROWS).to_dict("records"),
                           message=f"API 回傳 {len(raw):,} 筆、{len(raw.columns)} 欄。")
                if mapping is not None:
                    try:
                        sub, number, _skipped = _api_window(raw, mapping, "試抓", lo, hi, first=True)
                        sub.attrs["source_rows"] = [int(r) for r in number]
                        frame, summary = normalize_frame(sub, mapping, max_rows=None, undeclared_text="invalid")
                        out["normalized"] = {"rows": int(len(frame)), "invalid_x": summary.get("invalid_x"),
                                             "undeclared_text": summary.get("undeclared_text")}
                    except (SourceError, ValueError) as exc:
                        out["problems"].append(str(exc))
        except SourceError as exc:
            out["error"] = {"code": exc.code, "message": str(exc), "retryable": exc.retryable}
        out["elapsed_s"] = round(time.monotonic() - t0, 3)
        frame = out.pop("frame")
        out = _mask_obj(out, secrets)
        out["frame"] = frame
        return out

    def pull_history(self, spec_id: str, start: Any, end: Any, *, title: str, by: str, fetch: FetchFn | None = None,
                     environ: Any = None, range_confirmed: bool = False, revision: int | None = None,
                     reader: str = "網頁", sleep: Callable[[float], None] = time.sleep,
                     range_columns: list[str] | None = None) -> dict:
        """從 API 抓一段歷史資料存成資料版本（精靈第①關第三選項、資料管理「從 API 取得」；§4.3、D-3）。

        依設定逐段（每段最多 24 小時）請求 ``[start, end]``，暫時錯誤照設定重試（認證錯誤不重試）；各段只留請求時段內的
        列（兩端都包含的 API，邊界那一筆不會重複），回傳時間要由早到晚、各段欄位一致，否則 ``format``。全部轉成一份
        CSV 後走**手動匯入同一條路**：``DataWorkspace.upload`` → ``create_snapshot``——時區、單位、無效值代碼、量測
        極限同一套；唯一不同是沒宣告的文字（使用者裁決 Q-M3「自動監控／API 遇到沒宣告的文字當無效值；手動匯入檔案維持
        擋下」）：只把那一格當無效值，參數、文字、格數與位置（抓回表格的列號與資料時間）記在資料版本的
        ``summary['undeclared_text']``，畫面醒目列出；但某參數**整欄**沒有任何數值、只有沒宣告的文字 → ``data_invalid``
        （點名參數與文字範例；多半是欄位對應錯了，P1-M7 收尾）。量測極限疑似填成規格界限 → 原樣拋
        ``RangeConfirmationRequired``（P0-11 Q5；``range_columns``＝確認時看過的提醒點名的參數，參數變了就重新提醒）。超過 10 萬列或 10 MB → ``too_large``。成功時留一筆抓取紀錄
        （``source_records`` kind='pull'：設定版本、時段、每次請求的摘要與遮過金鑰的網址）。回傳資料版本紀錄。"""
        title, by = str(title or "").strip(), str(by or "").strip()
        if not title or not by:
            raise SourceError("config", "請填資料版本名稱與抓取人（會留紀錄）。")
        spec = self.spec(spec_id, revision)
        if spec["kind"] != "api":
            raise SourceError("config", "這份資料來源設定不是 API。")
        conn, mapping = spec["connection"], spec["mapping"]
        lo, hi = _time_range(start, end)
        secrets: list[str] = []
        t0 = time.monotonic()
        try:
            client = _ApiClient(conn, environ=environ, reader=reader, fetch=fetch, secrets=secrets,
                                timeout_s=conn["timeout_s"], retries=conn["retries"], backoff_s=conn["backoff_s"],
                                sleep=sleep, again=AGAIN_WEB)
            frames, columns, total, size, outside = [], None, 0, 0, 0
            cur, first = lo, True
            while cur < hi:
                nxt = min(cur + API_SPAN_NS, hi)
                label = "API " + pd.Timestamp(cur, tz="UTC").strftime("%Y-%m-%dT%H:%MZ") + " 起"
                body = client.get(cur, nxt)
                size += len(body)
                raw = _parse_response(body, conn["response"], label)
                if raw is not None:
                    sub, _number, skipped = _api_window(raw, mapping, label, cur, nxt, first=first, columns=columns)
                    columns, outside = list(raw.columns), outside + skipped
                    frames.append(sub)
                    total += len(sub)
                if total > MAX_ROWS or size > RAW_MAX_BYTES:
                    raise SourceError("too_large", f"這段時間的資料超過 {MAX_ROWS:,} 列或 {RAW_MAX_BYTES // 1024 // 1024} MB（"
                                                   "與手動匯入同一個上限）：請縮短時間範圍，分幾次抓。")
                cur, first = nxt, False
            if not total:
                raise SourceError("no_data", "這段時間 API 沒有回傳任何資料，沒有建立資料版本。請確認時間範圍與參數。")
            merged = pd.concat(frames, ignore_index=True)
            assert columns is not None
            content = _table_bytes(columns, merged.astype(str).itertuples(index=False, name=None))
            if len(content) > MAX_BYTES:
                raise SourceError("too_large", "抓回的資料轉成表格後超過 10 MB（與手動匯入同一個上限）：請縮短時間範圍，分幾次抓。")
            store = DataWorkspace(self.root)
            stamp = pd.Timestamp(lo, tz="UTC").strftime("%Y%m%dT%H%MZ")
            upload = store.upload(f"api_{spec['id'][:8]}_r{spec['revision']}_{stamp}.csv", content)
            try:
                rec = store.create_snapshot(upload["id"], mapping, title=title, header_row=1, encoding="utf-8-sig",
                                            delimiter=",", range_confirmed=range_confirmed,
                                            undeclared_text="invalid_partial", range_columns=range_columns)
            except RangeConfirmationRequired:
                raise
            except TextOnlyColumns as exc:
                raise SourceError("data_invalid", f"API 抓回的資料沒有存成資料版本：{exc}") from None
            except LabelProblem as exc:  # A6：標籤空白、模式值看不懂 → 事實句後接 API 抓歷史資料的出路句
                raise SourceError("data_invalid", f"API 抓回的資料沒有存成資料版本：{exc}（這裡的第幾列＝抓回後轉成的表格第幾列，"
                                                  "第 1 列是欄名）。" + label_problem_advice(exc, "api_pull")) from None
            except ValueError as exc:
                raise SourceError("data_invalid", f"API 抓回的資料沒有存成資料版本：{exc}（這裡的第幾列＝抓回後轉成的表格第幾列，"
                                                  "第 1 列是欄名）。") from None
        except SourceError as exc:
            raise SourceError(exc.code, _mask_text(str(exc), secrets), retryable=exc.retryable,
                              detail=_mask_obj(exc.detail, secrets)) from None
        pull = {"id": uuid4().hex, "spec": {"id": spec["id"], "revision": int(spec["revision"]), "title": spec["title"]},
                "start": _ts_text(lo), "end": _ts_text(hi), "by": by, "at": _now_iso(), "title": title,
                "snapshot_id": rec["id"], "upload_id": upload["id"], "rows": int(total), "outside_rows": int(outside),
                "requests": list(client.calls), "url": client.display(lo, min(hi, lo + API_SPAN_NS)),
                "elapsed_s": round(time.monotonic() - t0, 3)}
        with self._db() as con:
            con.execute("INSERT INTO source_records VALUES (?,?,?)", ("pull", pull["id"], _json(_mask_obj(pull, secrets))))
            con.commit()
        return rec

    def pulls(self) -> list[dict]:
        """抓歷史資料的紀錄（新到舊）。"""
        with self._ro() as con:
            recs = self._records(con, "pull") if con is not None else []
        return sorted(recs, key=lambda r: r.get("at") or "", reverse=True)

    def pull_for_snapshot(self, snapshot_id: str) -> dict | None:
        """這份資料版本是不是從 API 抓的（最近一筆抓取紀錄；不是 → None）。綁資料來源時據此預設用同一份 API 設定。"""
        return next((p for p in self.pulls() if p.get("snapshot_id") == snapshot_id), None)

    # ---------- 收資料
    def _binding_of_stream(self, stream_id: str) -> tuple[dict, dict]:
        with self._ro() as con:
            if con is None:
                raise SourceError("config", "這條資料流沒有任何綁定（資料管理資料庫沒有資料來源紀錄）。")
            current = [r["binding_id"] for r in con.execute("SELECT binding_id FROM line_sources")]
            for bid in current:
                b = con.execute("SELECT body FROM source_records WHERE kind='binding' AND id=?", (bid,)).fetchone()
                body = json.loads(b["body"]) if b else None
                if body is not None and body.get("stream_id") == stream_id:
                    spec = self._latest_spec(con, body["spec"]["id"], body["spec"]["revision"])
                    if spec is None:
                        raise SourceError("catalog_unreadable", "綁定指到的資料來源設定不見了（資料管理資料庫不完整）。")
                    return body, spec
        raise SourceError("config", "這條資料流已被改綁或重新開始收的新資料流取代，不再收資料。")

    def ingest_once(self, stream_id: str, *, now: Any = None, fetch: FetchFn | None = None, environ: Any = None,
                    max_rows: int = DEFAULT_MAX_ROWS, max_files: int = DEFAULT_MAX_FILES, timeout_s: float | None = None,
                    retries: int = 0, registry_path: Any = None, reader: str = "自動監控") -> IngestResult:
        """收一次新資料（§4.3、§4.4、§4.5）。不拋資料來源的錯誤：一律回 ``IngestResult``（有任何失敗一定 ok=False）；只有
        程式錯誤才拋。``registry_path``＝核對這條線仍存在、且是綁定時的那一條（刪掉重建 → config；登錄讀不到 →
        registry_unreadable）。

        API 來源（批次 7）：``fetch``＝抓取函式（None＝``http_fetch``）、``environ``＝讀金鑰的環境變數（None＝本行程的
        os.environ）、``timeout_s``（None＝設定值）、``retries``（自動監控一律 0：下一輪就是重試；§4.6）、``reader``＝
        讀不到金鑰時訊息寫「哪個程式讀不到」。所有寫進資料流檔的文字與回傳的結果都已把金鑰遮成 ***。"""
        t0 = time.monotonic()
        at = _now_iso(now)
        res = IngestResult(ok=False, status="error", stream_id=str(stream_id), run_id=uuid4().hex, at=at)
        version: int | None = None
        secrets: list[str] = []
        try:
            binding, spec = self._binding_of_stream(stream_id)
            if registry_path is not None:
                try:
                    proc = AssetStore(str(registry_path)).get_process(binding["line"]["id"])
                except KeyError:
                    proc = None
                if proc is None or proc.get("deleted") or not policy.same_line(policy.line_ref(proc), binding["line"]):
                    raise SourceError("config", "綁定這條資料流的產線已刪除或重建（建立時間不同），不再收資料；請到產線頁"
                                                "重新綁定資料來源。")
            if spec["kind"] not in ("file", "api"):
                raise SourceError("config", "資料來源只支援檔案或 API。")
            path = self.stream_path(stream_id)
            if not path.is_file():
                raise SourceError("catalog_unreadable", f"找不到資料流檔：{path}（請確認 HEALTH_INDEX_DATA_DIR，或從備份"
                                                        "還原）。")
            rcon = sqlite3.connect(_ro_uri(path), uri=True, timeout=15)
            try:
                version, cursor = _read_cursor(rcon)
                window = rcon.execute("SELECT row, ts, source_ref, x FROM rows ORDER BY row DESC LIMIT ?",
                                      (COMPARE_ROWS,)).fetchall()
                n_rows = rcon.execute("SELECT MAX(row) FROM rows").fetchone()[0]
            finally:
                rcon.close()
            res.stream_rows_before = res.stream_rows_after = 0 if n_rows is None else int(n_rows) + 1
            res.watermark_before = res.watermark_after = res.newest_data_ts = cursor.get("watermark")
            if spec["kind"] == "api":
                conn = spec["connection"]
                client = _ApiClient(conn, environ=environ, reader=reader, fetch=fetch, secrets=secrets,
                                    timeout_s=conn["timeout_s"] if timeout_s is None else timeout_s, retries=retries)
                now_ns = _ns(at)
                assert now_ns is not None
                plan = _ApiRound(spec, binding, cursor, window, res, max_rows=max_rows, client=client,
                                 now_ns=now_ns).run()
            else:
                plan = _FileRound(spec, binding, cursor, window, res, max_rows=max_rows, max_files=max_files).run()
            self._commit(stream_id, version, cursor, plan, res, at, secrets)
        except SourceError as exc:
            _clear_progress(res)
            res.error = {"code": exc.code, "message": str(exc), "retryable": exc.retryable, "detail": exc.detail}
            res.status = "busy" if exc.code == "busy" else "error"
            self._record_failure(stream_id, version, res, at, raw=getattr(exc, "raw", None), secrets=secrets)
        except RegistryUnreadable as exc:
            _clear_progress(res)
            res.error = {"code": "registry_unreadable", "message": f"產線登錄讀不到，這次沒有收資料：{exc}",
                         "retryable": False, "detail": None}
            res.ok, res.status = False, "error"
            self._record_failure(stream_id, version, res, at, secrets=secrets)
        except sqlite3.Error as exc:
            _clear_progress(res)
            res.error = {"code": "catalog_unreadable", "message": f"資料庫讀寫失敗，這次沒有收資料：{exc}",
                         "retryable": True, "detail": None}
            res.ok, res.status = False, "error"
        _mask_result(res, secrets)
        res.elapsed_s = round(time.monotonic() - t0, 3)
        return res

    def _commit(self, stream_id: str, version: int, cursor: dict, plan: "_Plan", res: IngestResult, at: str,
                secrets: list[str] | None = None) -> None:
        path = self.stream_path(stream_id)
        con = sqlite3.connect(path, timeout=15)
        try:
            con.execute("BEGIN IMMEDIATE")
            cur_version = con.execute("SELECT version FROM cursor WHERE id=1").fetchone()[0]
            if int(cur_version) != int(version):
                con.rollback()
                raise SourceError("busy", "另一個程式剛收過這條資料流的資料，這次略過（不重複收）。", retryable=True)
            n = con.execute("SELECT MAX(row) FROM rows").fetchone()[0]
            start = 0 if n is None else int(n) + 1
            con.executemany("INSERT INTO rows VALUES (?,?,?,?,?,?,?,?)",
                            [(start + i, _ts_text(r["ts"]), r["machine_id"], r["grade_label"], r["mode"],
                              r["campaign_id"], r["source_ref"], np.asarray(r["x"], dtype="<f8").tobytes())
                             for i, r in enumerate(plan.rows)])
            fresh = 0
            for c in plan.corrections:
                dup = con.execute("SELECT 1 FROM corrections WHERE ts=? AND col=? AND kind=? AND later IS ?",
                                  (c["ts"], c["col"], c["kind"], c["later"])).fetchone()
                if dup is None:
                    con.execute("INSERT INTO corrections(ts, col, kind, first, later, source_ref, run_id, found_at) "
                                "VALUES (?,?,?,?,?,?,?,?)", (c["ts"], c["col"], c["kind"], c["first"], c["later"],
                                                             c["source_ref"], res.run_id, at))
                    fresh += 1
                    res.corrections[c["kind"]] += 1
                    if len(res.corrections["examples"]) < 5:
                        res.corrections["examples"].append({k: c[k] for k in ("ts", "col", "kind", "first", "later",
                                                                               "source_ref")})
            res.new_rows = len(plan.rows)
            res.stream_rows_after = start + len(plan.rows)
            wm = plan.watermark
            res.watermark_after = res.newest_data_ts = wm
            res.status = "new_rows" if plan.rows else "no_new_data"
            res.ok = True
            plan.notices_after_commit(res)
            _mask_result(res, secrets or [])
            body = {**cursor, "watermark": wm, "files": plan.files, "consecutive_failures": 0, "last_success_at": at,
                    "rows": res.stream_rows_after, "pending": res.pending, "last_error": None,
                    "settle_waits": plan.settle_waits, **plan.extra}
            if plan.rows:
                body["last_new_data_at"] = at
            con.execute("UPDATE cursor SET version=?, body=? WHERE id=1", (int(version) + 1, _json(body)))
            con.execute("INSERT INTO runs VALUES (?,?,?,?)", (res.run_id, at, 1, _json(_run_body(res))))
            if plan.raw is not None and fresh:  # 有更正的批次才存原始內容（§4.2；一般批次只記摘要）
                name, content = plan.raw
                con.execute("INSERT OR REPLACE INTO raw VALUES (?,?,?)",
                            (res.run_id, hashlib.sha256(content).hexdigest(), zlib.compress(content)))
            con.commit()
        except BaseException:
            if con.in_transaction:
                con.rollback()
            raise
        finally:
            con.close()

    def _record_failure(self, stream_id: str, version: int | None, res: IngestResult, at: str, *,
                        raw: bytes | None = None, secrets: list[str] | None = None) -> None:
        """失敗也留一筆抓取紀錄；游標只加連續失敗次數（水位、已讀檔紀錄不動）。資料流檔不存在或別人剛寫過 → 只回報。
        寫入前先遮金鑰（錯誤訊息、原始回傳）。"""
        _mask_result(res, secrets or [])
        if raw is not None and secrets:
            raw = _mask_bytes(raw, secrets)
        try:
            path = self.stream_path(stream_id)
        except SourceError:
            return
        if not path.is_file():
            return
        con = sqlite3.connect(path, timeout=15)
        try:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT version, body FROM cursor WHERE id=1").fetchone()
            if row is not None and res.status != "busy" and (version is None or int(row[0]) == int(version)):
                body = json.loads(row[1])
                body["consecutive_failures"] = int(body.get("consecutive_failures") or 0) + 1
                body["last_error"] = {"at": at, **(res.error or {})}
                con.execute("UPDATE cursor SET version=?, body=? WHERE id=1", (int(row[0]) + 1, _json(body)))
            con.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?)", (res.run_id, at, 0, _json(_run_body(res))))
            if raw is not None:
                con.execute("INSERT OR REPLACE INTO raw VALUES (?,?,?)",
                            (res.run_id, hashlib.sha256(raw).hexdigest(), zlib.compress(raw)))
            con.commit()
        except sqlite3.Error:
            if con.in_transaction:
                con.rollback()
        finally:
            con.close()


def _run_body(res: IngestResult) -> dict:
    return asdict(res)


def _clear_progress(res: IngestResult) -> None:
    """失敗＝這批一列都沒收：把處理到一半算出的計數、提醒清掉，不讓畫面寫出「新增 N 筆」「重複 N 列」之類沒發生的事。"""
    blank = IngestResult(ok=False, status="error", stream_id=res.stream_id, run_id=res.run_id, at=res.at)
    for f in ("new_rows", "duplicate_rows", "late_rows", "skipped_before_start", "other_machine_rows",
              "unchecked_old_rows", "corrections", "removed_head", "truncated", "pending", "notices",
              "suspected_excursion", "invalid_counts", "invalid_text"):
        setattr(res, f, getattr(blank, f))
    res.ok = False
    res.stream_rows_after = res.stream_rows_before
    res.watermark_after = res.newest_data_ts = res.watermark_before


def collect_text(new_rows: int, pending: dict | None) -> str:
    """「收資料」那一行的結果（白話；監控線狀態、產線頁資料來源卡、首頁小字共用）。沒有新列但有檔還在寫或還沒讀完時，
    不能寫「沒有新資料」（那會讓一直被改寫而讀不到的檔看起來像正常；第二輪驗證）。"""
    pending = pending or {}
    settle = list(pending.get("settle") or [])
    waiting = [f for f in pending.get("files") or [] if f not in settle]
    parts = []
    if settle:
        parts.append(f"有 {len(settle)} 個檔還在寫（修改時間在等待秒數內），等下一輪讀")
    if waiting:
        parts.append(f"還有 {len(waiting)} 個檔等下一輪讀")
    if new_rows:
        return f"新增 {int(new_rows)} 筆" + (f"（{'；'.join(parts)}）" if parts else "")
    return ("沒有讀到新資料：" + "；".join(parts)) if parts else "沒有新資料"


# ---------------------------------------------------------------- 一輪檔案處理（運算在交易外）

@dataclass
class _Plan:
    rows: list
    corrections: list
    files: dict
    watermark: str | None
    raw: tuple[str, bytes] | None
    after: list
    settle_waits: dict
    extra: dict = field(default_factory=dict)   # 另外寫進游標的欄位（API：上次請求到的時間 api_until）

    def notices_after_commit(self, res: IngestResult) -> None:
        for fn in self.after:
            fn(res)


class _FileRound:
    """一輪檔案收資料（§4.4）：掃資料夾 → 決定要讀的檔 → 依檔內第一筆時間排序 → 逐檔讀、分類、對帳 → 產生要寫入的
    新列、更正與游標。任何錯誤拋 SourceError（整批不收）。"""

    _LABEL_WHERE = "file_stream"  # 標籤空白、模式值看不懂時出路句的種類（A6；_ApiRound 改成 api_stream）

    def __init__(self, spec: dict, binding: dict, cursor: dict, window: list, res: IngestResult, *, max_rows: int,
                 max_files: int):
        self.spec, self.binding, self.res = spec, binding, res
        self.conn, self.mapping = spec["connection"], spec["mapping"]
        self.features = list(self.mapping["features"])
        self.machine = binding["machine"]
        self.max_rows, self.max_files = int(max_rows), int(max_files)
        self.files = {k: dict(v) for k, v in (cursor.get("files") or {}).items()}
        self.first_round = not self.files  # 這條資料流還沒讀過任何檔：資料夾裡本來就有的舊檔不提醒
        self.waits_prev = {k: dict(v) for k, v in (cursor.get("settle_waits") or {}).items()}
        self.waits_next: dict[str, dict] = {}
        self.settle = float(self.conn.get("settle_seconds", DEFAULT_SETTLE_SECONDS))
        self._file_first: float | None = None
        self._file_last: dict | None = None
        self.wm = _ns(cursor.get("watermark"))
        self.start_after = _ns(binding.get("start_after"))
        self.known: dict[int, tuple[np.ndarray, str]] = {}
        self.by_file: dict[str, list[int]] = {}
        for _row, ts, ref, x in window:
            ns = _ns(ts)
            assert ns is not None
            self.known[ns] = (np.frombuffer(x, dtype="<f8"), ref)
            self.by_file.setdefault(str(ref).rsplit(":", 1)[0], []).append(ns)
        self.compare_lo = min(self.known) if self.known else None
        self.whole = len(window) < COMPARE_ROWS  # 比對範圍涵蓋整條資料流：比它更早又找不到的列一定是晚到的較早資料
        self.rows: list[dict] = []
        self.corrections: list[dict] = []
        self.raw: tuple[str, bytes] | None = None
        self.after: list = []
        try:
            self.tz = _zone(self.mapping["timezone"]) if self.mapping.get("timezone") else None
        except ValueError:
            self.tz = None

    # ---------- 顯示
    def _local(self, ns: int | None) -> str:
        if ns is None:
            return "（無）"
        t = pd.Timestamp(int(ns), tz="UTC")
        if self.tz is not None:
            return t.tz_convert(self.tz).strftime("%m/%d %H:%M") + f"（{zone_display(self.mapping.get('timezone'))}）"
        return t.strftime("%m/%d %H:%M") + "（UTC）"

    def _restart_at(self, ns: int, *, strict: bool) -> str:
        """標籤問題的出路句裡「重新開始收」要填的時間（A6 補-4）：含時差的完整寫法（例如 2026-10-20T14:05:00+08:00），
        可以直接貼進「重新開始收」那一格（沒寫時差會被擋；``_local`` 的「10/20 14:05（…）」貼不進去）。

        - 起點＝max(違規列裡最晚那一列, 已存的水位)。已存的水位用這一輪開始前從游標讀的 ``res.watermark_before``，**不用
          self.wm**：它會被同一輪前面讀過的檔往前推，但這一輪失敗時那些列不會存，用它會把沒收過的列也跳過。不早於水位：
          已收過的舊列被改成空白時（整份重寫的檔會再檢查比對範圍內的舊列），給更早的時間會在新資料流重收已收過的時段。
        - 一般情況就給起點本身：開始收的時間「本身」那一列在分類時就被 ``t > start_after`` 篩掉，產品、模式、生產段只檢查
          篩過的列；再晚（例如下一整秒）每秒一筆的資料會少收空白後第一筆好資料。
        - ``strict``（只有 API 的機台空白）：起點之後的下一整秒。機台欄在那道篩選之前就檢查，而 API 的請求含開始時間本身
          （``_api_window(first=True)``），給壞列本身的時間會再擋一次。每秒一筆或更密時會少收起點到下一整秒之間的列，
          出路句「那個時間以前還沒收的資料都不會收」已涵蓋。"""
        stored = _ns(self.res.watermark_before)
        at = int(ns) if stored is None else max(int(ns), stored)
        if strict:
            at = (at // 10**9 + 1) * 10**9
        t = pd.Timestamp(at, tz="UTC")
        return (t.tz_convert(self.tz) if self.tz is not None else t).isoformat()

    def _label_fact(self, name: str, exc: LabelProblem) -> str:
        """標籤問題的事實句：檔案來源＝原檔列號與原檔時間文字（人可以打開原檔找）。"""
        return f"{name}：{exc}"

    def _label_error(self, name: str, exc: LabelProblem) -> SourceError:
        """標籤空白、模式值看不懂 → data_invalid（這批不收、這條線停住）：事實句＋依來源種類的出路句（該通知誰、從哪個
        時間重新開始收）。機台空白只會從 ``_classify`` 來（讀檔時先檢查），所以 ``strict`` 看 role 就夠。"""
        when = self._restart_at(exc.last_ns, strict=exc.role == "machine")
        return SourceError("data_invalid", self._label_fact(name, exc) + label_problem_advice(exc, self._LABEL_WHERE,
                                                                                             last_time=when),
                           detail={"file": name})

    # ---------- 主流程
    def run(self) -> _Plan:
        folder, pattern = self.conn["folder"], self.conn["pattern"]
        try:
            entries = list(os.scandir(folder))
        except OSError as exc:
            raise SourceError("unavailable", f"共用資料夾暫時連不到：{folder}（{exc.strerror or exc}）。下一輪會再試；"
                                             "這不是「沒有新資料」。", retryable=True) from None
        seen: dict[str, tuple[int, int, Path]] = {}
        for e in entries:
            try:
                if not e.is_file() or not fnmatch.fnmatch(e.name, pattern) or \
                        Path(e.name).suffix.lower() not in SUPPORTED_SUFFIXES:
                    continue
                st = e.stat()
            except OSError:
                continue
            seen[e.name] = (int(st.st_size), int(st.st_mtime_ns), Path(e.path))
        for name in sorted(set(self.files) - set(seen)):  # §4.4-6：只保留最近幾天的匯出排程很常見
            self.files.pop(name)
            self.res.notices.append(f"{name} 已不在資料夾（只保留最近幾天的匯出很常見），已收的資料不受影響。")
        wall = time.time()
        todo = []
        for name, (size, mtime, path) in seen.items():
            rec = self.files.get(name)
            if rec and rec.get("size") == size and rec.get("mtime_ns") == mtime and rec.get("complete", True):
                continue  # §4.4-1：大小與修改時間都沒變 → 不讀內容（T-I23）
            young = wall - mtime / 1e9 < self.settle
            if young and path.suffix.lower() == ".xlsx" and self._defer(name, size, mtime):
                continue  # Excel 不能只讀一部分：還在寫就等下一輪（連續延後有上限，見 _defer）
            todo.append((self._first_ts(name, path, rec), name, size, mtime, path, young))
        todo.sort(key=lambda x: (x[0], x[1]))
        for k, (_first, name, size, mtime, path, young) in enumerate(todo):
            if k >= self.max_files or len(self.rows) >= self.max_rows:
                self.res.pending["files"].extend(n for _f, n, *_ in todo[k:])
                break
            self._one_file(name, path, size, mtime, young)
        pend = self.res.pending
        pend["settle"], pend["no_header"] = sorted(set(pend["settle"])), sorted(set(pend["no_header"]))
        pend["files"] = sorted(set(pend["files"]) | set(pend["settle"]) | set(pend["no_header"]))
        capped = [f for f in pend["files"] if f not in pend["settle"] and f not in pend["no_header"]]
        if capped:
            self.res.notices.append(f"還有 {len(capped)} 個檔等下一輪讀（每輪最多 {self.max_files} 個檔、"
                                    f"{self.max_rows:,} 列；不會跳過）。")
        for name in pend["no_header"]:
            self.res.notices.append(f"{name} 還沒有完整的表頭列（剛建立、還在寫，或是空檔），這輪沒有讀；下一輪會再看。")
        wm = _ts_text(self.wm) if self.wm is not None else None
        return _Plan(self.rows, self.corrections, self.files, wm, self.raw, self.after, self.waits_next)

    def _defer(self, name: str, size: int, mtime: int) -> bool:
        """修改時間在等待秒數內、而且不是單純往後寫的檔：這輪要不要先不讀（§4.4-1）。不只看牆鐘——
        - 上一輪延後時記下的大小與修改時間這輪都沒變 → 已經寫完，照讀；
        - 同一個檔已連續延後 ``SETTLE_MAX_WAITS`` 輪、這輪仍在改寫 → 照讀並橘字寫明（每次都整檔重寫的滾動匯出，
          改寫間隔比等待秒數短時，只看牆鐘會永遠讀不到，卻顯示「沒有新資料」＝默默停住；第二輪驗證）。之後只要它每輪
          都還在改寫就每輪照讀（每輪橘字）；哪一輪檢查時它已超過等待秒數沒再改、或大小與修改時間沒變，計數才歸零。
        延後的檔記進 ``pending['settle']``，收資料那一行寫「還在寫、等下一輪」，不是「沒有新資料」。"""
        prev = self.waits_prev.get(name)
        if prev and prev.get("size") == size and prev.get("mtime_ns") == mtime:
            return False
        n = int((prev or {}).get("waits") or 0) + 1
        if n > SETTLE_MAX_WAITS:  # 已知一直被改寫：之後只要仍在改寫就每輪照讀（再等也等不到），直到它停下來才歸零
            self.waits_next[name] = {"size": size, "mtime_ns": mtime, "waits": SETTLE_MAX_WAITS}
            self.res.notices.append(
                f"{name} 一直在被改寫（每輪檢查時修改時間都在等待秒數 {self.settle:g} 秒內），已照讀；如果剛好讀到寫一半的"
                "內容，會出現「變短」提醒，下一輪會補收。若這是正常的匯出排程，請把等待秒數調得比改寫間隔短。")
            return False
        self.waits_next[name] = {"size": size, "mtime_ns": mtime, "waits": n}
        self.res.pending["settle"].append(name)
        if n == SETTLE_MAX_WAITS:
            self.res.notices.append(f"{name} 已連續 {n} 輪在等待秒數 {self.settle:g} 秒內被改寫，這輪仍先不讀；下一輪如果還在"
                                    "改寫就照讀。")
        return True

    def _first_ts(self, name: str, path: Path, rec: dict | None) -> float:
        """排序用：檔內第一筆的時間（不依檔名猜）。已讀過的檔用上次記下的；CSV 只讀開頭幾 KB；讀不出來排最後
        （處理時才報真正的原因）。"""
        if rec and rec.get("first_ts") is not None:
            return float(rec["first_ts"])
        if path.suffix.lower() != ".csv":
            return float("inf")
        try:
            with open(path, "rb") as f:
                head = f.read(65536)
            parse = self.conn["parse"]
            lines = head.decode(parse["encoding"], errors="replace").splitlines()
            hr = parse["header_row"]
            names = next(csv.reader([lines[hr - 1]], delimiter=parse["delimiter"]))
            first = next(csv.reader([lines[hr]], delimiter=parse["delimiter"]))
            value = first[[n.strip() for n in names].index(self.mapping["timestamp"])]
            return float(_clock([value], self.mapping.get("timezone")).asi8[0])
        except Exception:  # noqa: BLE001 —— 只是排序用；真正讀檔時會報出原因
            return float("inf")

    def _one_file(self, name: str, path: Path, size: int, mtime: int, young: bool) -> None:
        try:
            content = _read_bytes(path)
        except OSError as exc:
            raise SourceError("unavailable", f"{name} 暫時讀不到（可能正被其他程式使用：{exc.strerror or exc}）。下一輪"
                                             "會再試。", retryable=True) from None
        try:
            self._one_content(name, path, size, mtime, young, content)
        except SourceError as exc:  # 格式或資料問題：原始內容存一份（§4.2「有問題的批次」），事後可核對
            if exc.code in ("format", "data_invalid", "history_changed") and len(content) <= RAW_MAX_BYTES:
                exc.raw = content  # type: ignore[attr-defined]
            raise

    def _one_content(self, name: str, path: Path, size: int, mtime: int, young: bool, content: bytes) -> None:
        parse = self.conn["parse"]
        rec = self.files.get(name)
        suffix = path.suffix.lower()
        hr = int(parse["header_row"])
        fast = False
        if suffix == ".csv":
            complete = content.rfind(b"\n") + 1  # §4.4-1：最後一行沒有換行字元＝還在寫，這次不讀
            ends = np.flatnonzero(np.frombuffer(content[:complete], dtype=np.uint8) == 10) if complete else np.empty(0)
            if len(ends) <= hr - 1:
                self.res.pending["no_header"].append(name)
                return
            header_len = int(ends[hr - 1]) + 1
            prev: dict = rec if rec is not None else {}
            consumed = int(prev.get("consumed") or 0)
            fast = bool(prev) and consumed >= header_len and consumed <= complete and \
                prev.get("header_len") == header_len and \
                hashlib.sha256(content[:consumed]).hexdigest() == prev.get("prefix_sha256")
            if not fast and young and rec and self._defer(name, size, mtime):
                return  # 不是單純往後寫（被重寫）且還在變：等寫完再讀，免得讀到一半當成「變短」（連續延後有上限）
            base_line = int(prev.get("lines") or 0) if fast else 0
            text = content[:header_len] + content[consumed:complete] if fast else content[:complete]
            if fast and consumed == complete:
                prev.update(size=size, mtime_ns=mtime, complete=True)
                return
            if not fast and complete == header_len:  # 只有表頭（剛建立的檔）：記下來，之後往後寫的列走「只讀新增」
                self.files[name] = {"size": size, "mtime_ns": mtime, "complete": True, "consumed": header_len,
                                    "lines": hr, "header_len": header_len, "first_ts": None,
                                    "prefix_sha256": hashlib.sha256(content[:header_len]).hexdigest()}
                return
            raw = self._read(name, text, ".csv")
            rows = np.asarray(raw.attrs.get("source_rows") or [], dtype=int)
            if fast:
                rows = rows - hr + base_line
        else:
            complete, ends, header_len = len(content), np.empty(0), 0
            raw = self._read(name, content, ".xlsx")
            rows = np.arange(len(raw)) + hr + 1
        self.res.files_read.append(name)
        cut_line = self._classify(name, raw, rows, content, full=not fast, prev=rec if fast else None,
                                  first_seen=rec is None)
        new_rec: dict = {"size": size, "mtime_ns": mtime, "complete": cut_line is None}
        if suffix == ".csv":
            last_line = int(cut_line) if cut_line is not None else len(ends)
            consumed_new = int(ends[last_line - 1]) + 1 if last_line >= 1 else header_len
            new_rec.update(consumed=consumed_new, lines=last_line, header_len=header_len,
                           prefix_sha256=hashlib.sha256(content[:consumed_new]).hexdigest())
        elif cut_line is not None:  # Excel 被每輪列數上限截斷：不記成已讀，下一輪整檔重讀（已收的列會被當成重複）
            new_rec = dict(rec or {}, complete=False)
        first = (rec or {}).get("first_ts") if fast else self._file_first
        new_rec["first_ts"] = first
        last = self._file_last or ({k: (rec or {}).get(k) for k in ("last_ts", "last_row", "last_text")} if fast else None)
        if last and suffix == ".csv":  # 只讀新增時拿新列和「上次真正收進來的最後一列」比時間（與整檔讀同一套規則）
            new_rec.update(last)
        self.files[name] = new_rec

    def _read(self, name: str, content: bytes, suffix: str) -> pd.DataFrame:
        parse = self.conn["parse"]
        sheet = parse.get("sheet")
        try:
            if suffix == ".xlsx" and not sheet:
                from openpyxl import load_workbook
                book = load_workbook(io.BytesIO(content), read_only=True)
                names = book.sheetnames
                book.close()
                if len(names) != 1:
                    raise SourceError("format", f"{name} 有 {len(names)} 個工作表，資料來源設定沒有指定要讀哪一個。")
                sheet = names[0]
            raw = read_table(content, suffix, sheet=sheet, header_row=parse["header_row"], encoding=parse["encoding"],
                             delimiter=parse["delimiter"], max_rows=None)
        except SourceError:
            raise
        except zipfile_errors() as exc:
            raise SourceError("unavailable", f"{name} 看起來還在寫入（Excel 檔不完整：{exc}），下一輪會再試。",
                              retryable=True) from None
        except UnicodeDecodeError:
            raise SourceError("format", f"{name} 的文字編碼不是設定的 {parse['encoding']}，請確認匯出設定。") from None
        except ValueError as exc:
            raise SourceError("format", f"{name}：{exc}") from None
        needed = [self.mapping["timestamp"], *self.features] + [self.mapping[k] for k in (
            "machine_column", "product_column", "mode_column", "campaign_column") if self.mapping.get(k)]
        missing = [c for c in needed if c not in raw.columns]
        if missing:
            raise SourceError("format", f"{name} 少了欄位 {missing}（欄位改名或少欄）。這批不收；請修正匯出設定，或改資料來源"
                                        "設定的欄位對應。")
        return raw

    # ---------- 分類與對帳
    def _classify(self, name: str, raw: pd.DataFrame, rows: np.ndarray, content: bytes, *, full: bool,
                  prev: dict | None = None, first_seen: bool = False) -> int | None:
        """回傳被每輪列數上限截斷時最後收進來的那一列的原檔列號（CSV 實際行號）；沒截斷 → None。``prev``＝只讀新增時
        這個檔上次的紀錄（拿新列和上次最後一列比時間）；``first_seen``＝這條資料流第一次看到這個檔。"""
        self._file_first = None
        self._file_last = None
        try:
            clock = _clock(raw[self.mapping["timestamp"]], self.mapping.get("timezone"), rows)
        except ValueError as exc:
            raise SourceError("data_invalid", f"{name}：{exc}", detail={"file": name}) from None
        mcol = self.mapping.get("machine_column")
        if mcol:
            machines = raw[mcol].reset_index(drop=True)
            blank = machines.isna() | machines.astype(str).str.strip().eq("")
            if blank.any():  # A6：事實句與 normalize_frame 同一套（列出全部空白的段與時間），出路依來源種類
                raise self._label_error(name, _label_problem(
                    "machine", mcol, "blank", blank.to_numpy(), rows, raw[self.mapping["timestamp"]].reset_index(drop=True),
                    clock.asi8, mode_column=bool(self.mapping.get("mode_column"))))
            mine = machines.astype(str).str.strip().eq(self.machine).to_numpy()
        else:
            mine = np.ones(len(raw), dtype=bool)
        self.res.other_machine_rows += int((~mine).sum())
        pos = np.flatnonzero(mine)
        t = clock.asi8[pos]
        keep = np.ones(len(t), dtype=bool) if self.start_after is None else t > self.start_after
        self._check_order(name, raw, rows, pos, t, keep, prev)
        self._file_first = float(t[0]) if len(t) else None
        self.res.skipped_before_start += int((~keep).sum())
        if len(t) and not keep.any() and (prev is not None or (first_seen and (self.wm is not None or not self.first_round))):
            # 第 2 輪程式審查：整段都早於開始收的時間時不能只在看不到的計數加一（時鐘重設會默默停住）。只讀新增的新列、
            # 或這條線已經在收資料時才出現的新檔才提醒；第一次收時資料夾裡本來就有的舊檔是正常的，不提醒。
            what = f"新增的 {len(t)} 列" if prev is not None else f"整個檔的 {len(t)} 列"
            self.res.notices.append(f"{name} {what}時間都在開始收的時間（{self._local(self.start_after)}）以前，沒有收。"
                                    "如果匯出端的時鐘被調過、或時間格式／時區改了，請先修正匯出設定；如果本來就是較早的"
                                    "資料，可以不理會。")
        is_new = keep & (t > self.wm) if self.wm is not None else keep.copy()
        if len(t) and keep.any() and not is_new.any() and self.wm is not None and full:
            # 主代理（批次 5 第 3 輪驗證 blocking）：這條線已在收資料時，新出現的檔（或被整份重寫的檔）有資料、卻沒有
            # 任何一列晚於已收到的時間——不論那些列落在比對範圍以內或以前——都要醒目提醒，不能只在看不到的計數加一。
            # 匯出端每天一個新檔、時鐘被往回調幾天時，新檔整份早於已收到的時間，原本每輪都只顯示「沒有新資料」。
            what = f"整個檔的 {len(t)} 列" if first_seen else f"重新寫入後的 {len(t)} 列"
            self.res.notices.append(f"{name} {what}時間都不晚於已收到的資料（{self._local(self.wm)}），沒有收新資料。"
                                    "如果匯出端的時鐘被調過、或時間格式／時區改了，請先修正匯出設定；如果本來就是補送的舊"
                                    "資料、或匯出端暫時沒有新資料，可以不理會。")
        is_old = keep & ~is_new
        in_range = is_old if self.whole or self.compare_lo is None else is_old & (t >= self.compare_lo)
        self.res.unchecked_old_rows += int((is_old & ~in_range).sum())
        new_pos = np.flatnonzero(is_new)
        cap = max(0, self.max_rows - len(self.rows))
        cut_line = None
        if len(new_pos) > cap:
            cut_line = int(rows[pos[new_pos[cap - 1]]]) if cap else int(rows[pos[new_pos[0]]]) - 1
            self.res.pending["rows"] = int(self.res.pending.get("rows") or 0) + int(len(new_pos) - cap)
            self.res.pending["files"].append(name)
            new_pos = new_pos[:cap]
        upto = np.flatnonzero(rows[pos] <= cut_line) if cut_line is not None else np.arange(len(pos))
        if len(upto):  # 這輪真正讀過（記成已讀）的最後一列：下一輪「只讀新增」拿它比時間
            i = int(pos[upto[-1]])
            self._file_last = {"last_ts": int(t[upto[-1]]), "last_row": int(rows[i]),
                               "last_text": str(raw[self.mapping["timestamp"]].iloc[i]).strip()}
        changed_cells, compared = self._reconcile(name, raw, rows, pos[np.flatnonzero(in_range)], content)
        missing = self._missing_rows(name, t) if full else 0
        n = len(self.features)
        expected = compared + missing
        if expected >= MIN_COMPARED_ROWS and (changed_cells + missing * n) / (expected * n) > CHANGED_RATIO:
            raise SourceError("history_changed",
                              f"{name} 和已收的資料差很多（比對 {expected} 列，{changed_cells} 格數值不同、{missing} 列不見了，超過 "
                              f"{CHANGED_RATIO:.0%}），看起來像換成了另一份資料。這批不收，這條線先停住；" + CHANGED_EXIT,
                              detail={"file": name, "compared_rows": expected, "changed_cells": changed_cells,
                                      "missing_rows": missing})
        if len(new_pos):
            self._take_new(name, raw, rows, pos[new_pos])
        return cut_line

    def _check_order(self, name: str, raw: pd.DataFrame, rows: np.ndarray, pos: np.ndarray, t: np.ndarray,
                     keep: np.ndarray, prev: dict | None) -> None:
        """§4.4-9：同一機台的時間要由早到晚、不能重複，否則整批不收（data_invalid）並指名原檔列與出路。
        - 只有檔案開頭那段早於開始收的時間的列可以跳過；從第一個要收的列（``keep``）開始，之後每一列都要檢查——
          「從某個時間之後重新開始收」選在壞列之後就真的能救回來，但倒退到開始收的時間以前的列不會被默默丟掉
          （第 2 輪程式審查：只檢查要收的列時，匯出端時鐘被重設會每輪顯示「沒有新資料」、默默停住）。
        - 只讀新增時，新列先和這個檔上次最後一列比（``prev``）：同一份檔案不論只讀新增或整檔讀，判定都一樣
          （第二輪驗證：只讀新增曾把倒退的列當成更正收下、整檔讀卻擋下）。上次最後一列已在開始收的時間之後時，新增的
          整段都要檢查。"""
        col = self.mapping["timestamp"]
        head = None
        prev_ts = int(prev["last_ts"]) if prev and prev.get("last_ts") is not None else None
        if prev and prev_ts is not None and (self.start_after is None or prev_ts > self.start_after):
            head = (int(prev["last_row"]), str(prev.get("last_text") or ""))
        if head is not None:
            idx = np.arange(len(t))
        else:
            first = np.flatnonzero(keep)
            idx = np.arange(int(first[0]), len(t)) if first.size else first
        seq = t[idx]
        if head is not None:
            seq = np.concatenate([[prev_ts], seq])
        if len(seq) < 2:
            return
        bad = np.flatnonzero(np.diff(seq) <= 0)
        if not bad.size:
            return
        k = int(bad[0]) + 1
        off = 1 if head is not None else 0

        def at(j: int) -> tuple[int, str]:
            if head is not None and j == 0:
                return head
            i = int(pos[idx[j - off]])
            return int(rows[i]), str(raw[col].iloc[i]).strip()
        (r1, v1), (r2, v2) = at(k - 1), at(k)
        how = f"和上一筆（第 {r1} 列）重複" if seq[k] == seq[k - 1] else f"比上一筆（第 {r1} 列「{v1}」）早"
        raise SourceError("data_invalid", f"{name} 機台 {self.machine} 第 {r2} 列的時間「{v2}」{how}。同一機台的時間要由早到"
                                          "晚、不能重複；系統不會自動排序或刪除。這批不收，這條線先停住（其他產線不受影響）。"
                                          "出路：修正這個檔或把它移走（移出資料夾）；或到產線頁按「從某個時間之後重新開始收」，時間填 "
                                          f"{self._local(int(seq[k - 1]))} 或更晚（需填姓名與理由，會留紀錄；這個時間以前的資料"
                                          "不會收）。", detail={"file": name, "row": r2})

    def _normalize(self, name: str, raw: pd.DataFrame, rows: np.ndarray, pos: np.ndarray) -> tuple[pd.DataFrame, dict]:
        sub = raw.iloc[pos].reset_index(drop=True)
        sub.attrs["source_rows"] = [int(r) for r in rows[pos]]
        try:
            return normalize_frame(sub, self.mapping, max_rows=None, undeclared_text="invalid")
        except LabelProblem as exc:
            raise self._label_error(name, exc) from None
        except ValueError as exc:
            raise SourceError("data_invalid", f"{name}：{exc}", detail={"file": name}) from None

    def _reconcile(self, name: str, raw: pd.DataFrame, rows: np.ndarray, pos: np.ndarray,
                   content: bytes) -> tuple[int, int]:
        """§4.4-4：比對範圍內的舊列逐筆對帳。回傳（真正不同的格數, 比對到的列數）。"""
        if not len(pos):
            return 0, 0
        frame, _summary = self._normalize(name, raw, rows, pos)
        xs = frame[self.features].to_numpy(dtype=float)
        ts = pd.DatetimeIndex(frame["timestamp"]).asi8
        changed_cells = compared = 0
        found = False
        for j in range(len(frame)):
            hit = self.known.get(int(ts[j]))
            ref = f"{name}:{int(frame['source_row'].iloc[j])}"
            if hit is None:
                self.res.late_rows += 1
                continue
            compared += 1
            first, b = hit[0], xs[j]
            same = True
            for k, col in enumerate(self.features):
                a, v = float(first[k]), float(b[k])
                if np.isnan(a) and np.isnan(v):
                    continue
                if np.isnan(a):
                    kind = "late_fill"
                elif np.isnan(v):
                    kind = "later_missing"
                elif _same_value(a, v):
                    continue
                else:
                    kind = "changed"
                    changed_cells += 1
                same = False
                found = True
                self.corrections.append({"ts": _ts_text(int(ts[j])), "col": col, "kind": kind,
                                         "first": None if np.isnan(a) else a, "later": None if np.isnan(v) else v,
                                         "source_ref": ref})
            if same:
                self.res.duplicate_rows += 1
        if found and self.raw is None and len(content) <= RAW_MAX_BYTES:
            self.raw = (name, content)
            self.after.append(self._correction_notice)
        if self.res.late_rows:
            self.after.append(self._late_notice)
        return changed_cells, compared

    def _correction_notice(self, res: IngestResult) -> None:
        c = res.corrections
        if not (c["changed"] or c["late_fill"] or c["later_missing"]):
            return
        ex = next((e for e in c["examples"] if e["kind"] == "changed"), c["examples"][0] if c["examples"] else None)
        parts = []
        if c["changed"]:
            parts.append(f"有 {c['changed']} 個數值和第一次收到的不同")
        if c["late_fill"]:
            parts.append(f"{c['late_fill']} 個原本空白的值後來補上了（晚到補值）")
        if c["later_missing"]:
            parts.append(f"{c['later_missing']} 個原本有值、檔案現在變成空白")
        example = ""
        if ex is not None:
            first = "空白" if ex["first"] is None else f"{ex['first']:g}"
            later = "空白" if ex["later"] is None else f"{ex['later']:g}"
            file, line = str(ex["source_ref"]).rsplit(":", 1)
            example = (f"（例：{self._local(_ns(ex['ts']))} {ex['col']} 原本 {first}、檔案現在 {later}，{file} 第 {line} 列）")
        res.notices.append("、".join(parts) + example + "。系統沿用第一次收到的值（已存成更正紀錄可查）；已評分的結果不變。")

    def _late_notice(self, res: IngestResult) -> None:
        if res.late_rows and not any("晚到" in n and "較早" in n for n in res.notices):
            res.notices.append(f"有 {res.late_rows} 列是晚到的較早資料（資料流裡沒有、時間比已收到的還早），不插回過去"
                               "（已評分的時段才不會錯位）；可另做事後檢查。")

    def _missing_rows(self, name: str, t: np.ndarray) -> int:
        """§4.4-3：這個檔以前收過、在比對範圍內的列，現在在檔案裡的哪裡不見了 → 滾動（頭）、變短（尾）、中段遺失。"""
        mine = sorted(self.by_file.get(name) or [])
        if not mine:
            return 0
        present = set(int(x) for x in t)
        lo, hi = (int(t.min()), int(t.max())) if len(t) else (None, None)
        head = [s for s in mine if lo is not None and s < lo]
        tail = [s for s in mine if hi is None or s > hi]
        mid = [s for s in mine if lo is not None and hi is not None and lo <= s <= hi and s not in present]
        if head:
            self.res.removed_head = {"file": name, "until_ts": _ts_text(max(head))}
            self.res.notices.append(f"{name} 只保留最近的資料：{self._local(max(head))} 以前的舊資料已從檔案移除（正常），"
                                    "已收的資料不受影響，新資料照常收。")
        if tail:
            self.res.truncated = {"file": name, "last_ts_now": _ts_text(hi) if hi is not None else None,
                                  "watermark": _ts_text(self.wm) if self.wm is not None else None}
            self.res.notices.append(f"{name} 變短了：原本收到 {self._local(max(tail))}，檔案現在只到 {self._local(hi)}。已收的"
                                    "資料不會刪，之後的新資料照常收。")
        return len(mid)

    def _take_new(self, name: str, raw: pd.DataFrame, rows: np.ndarray, pos: np.ndarray) -> None:
        frame, summary = self._normalize(name, raw, rows, pos)
        xs = frame[self.features].to_numpy(dtype=float)
        ts = pd.DatetimeIndex(frame["timestamp"]).asi8
        for j in range(len(frame)):
            ns = int(ts[j])
            ref = f"{name}:{int(frame['source_row'].iloc[j])}"
            self.rows.append({"ts": ns, "machine_id": str(frame["machine_id"].iloc[j]),
                              "grade_label": str(frame["grade_label"].iloc[j]), "mode": str(frame["mode"].iloc[j]),
                              "campaign_id": str(frame["campaign_id"].iloc[j]), "source_ref": ref, "x": xs[j]})
            self.known[ns] = (xs[j], ref)
        self.wm = int(ts[-1])
        for col in suspected_columns(summary):
            if col not in self.res.suspected_excursion:
                self.res.suspected_excursion.append(col)
        if self.res.suspected_excursion and not any("逐步越過量測極限" in n for n in self.res.notices):
            self.after.append(self._excursion_notice)
        declared = summary.get("declared_invalid") or {}
        undeclared = summary.get("undeclared_text") or {}
        for col in self.features:
            n = int((declared.get(col) or {}).get("code", 0)) + int((declared.get(col) or {}).get("out_of_range", 0)) + \
                int((undeclared.get(col) or {}).get("cells", 0))
            if n:
                self.res.invalid_counts[col] = self.res.invalid_counts.get(col, 0) + n
        for col, item in undeclared.items():
            for f in item["first"]:
                if len(self.res.invalid_text) < 20:
                    self.res.invalid_text.append(self._text_entry(name, col, f))
            first = item["first"][0]
            more = f"等 {item['cells']} 格" if item["cells"] > 1 else ""
            self.res.notices.append(f"{self._text_place(name, first)} {col} 是沒宣告的文字「{first['text']}」{more}：當成無效值"
                                    "（含這格的時段無法判讀，之後的資料照常收）。如果這是儀表的狀態文字，請在 "
                                    f"{col} 的無效值代碼加上它。")

    def _text_entry(self, name: str, col: str, f: dict) -> dict:
        return {"file": name, "row": int(f["row"]), "column": col, "text": f["text"]}

    def _text_place(self, name: str, f: dict) -> str:
        """沒宣告的文字在哪裡：檔案來源＝原檔列號（人可以打開原檔找）。"""
        return f"{name} 第 {f['row']} 列"

    def _excursion_notice(self, res: IngestResult) -> None:
        if res.suspected_excursion and not any("逐步越過量測極限" in n for n in res.notices):
            res.notices.append(f"注意：{'、'.join(res.suspected_excursion)} 的數值逐步越過量測極限，被當成無效值照收；這可能"
                               "是真實的製程偏移，不是儀表故障。量測極限只能填儀表量程，請確認設定。")


class _ApiRound(_FileRound):
    """一輪 API 收資料（§4.5）：請求 ``(上次請求到的時間, now − settle_seconds]``，超過 24 小時自動分段、每輪最多
    ``API_MAX_REQUESTS`` 次請求（落後很多時分幾輪補齊，不跳過）。每段回傳轉成與匯出檔同一種原始表後，用檔案來源同一套
    分類與對帳（新列照收；已收時段的重複、更正、晚到照 §4.4-4 處理）。任何錯誤拋 SourceError（整批不收、游標不動）。

    「上次請求到的時間」（游標 ``api_until``）和水位分開記：某段時間 API 沒有資料（停機）時水位不動，但同一段時間不能
    每輪重抓（否則永遠卡在那一天）。API 不會回頭重抓已請求過的時段——settle 之後才被修正的值看不到（已知限制）。"""

    _LABEL_WHERE = "api_stream"

    def __init__(self, spec: dict, binding: dict, cursor: dict, window: list, res: IngestResult, *, max_rows: int,
                 client: _ApiClient, now_ns: int):
        super().__init__(spec, binding, cursor, window, res, max_rows=max_rows, max_files=0)
        self.client, self.now_ns = client, int(now_ns)
        self.api_until = _ns(cursor.get("api_until"))

    def _text_entry(self, name: str, col: str, f: dict) -> dict:
        return {**super()._text_entry(name, col, f), "time": f.get("time")}

    def _text_place(self, name: str, f: dict) -> str:
        """API 沒有原檔：「第幾列」只是那次請求回傳的第幾筆，另外寫出資料時間（與抓歷史資料一致；P1-M7 收尾）。"""
        when = f"（資料時間 {self._local(_ns(f['time']))}）" if f.get("time") else ""
        return f"{name} 第 {f['row']} 列{when}"

    def _label_fact(self, name: str, exc: LabelProblem) -> str:
        """API 沒有原檔：位置寫「第 r 列（資料時間 …）」（「列」＝那次請求回傳的第幾筆），比照 ``_text_place``；
        不寫原檔時間文字。"""
        def place(run: dict) -> str:
            if run["first_row"] == run["last_row"]:
                return f"第 {run['first_row']} 列（資料時間 {self._local(run['first_ns'])}）"
            return (f"第 {run['first_row']}～{run['last_row']} 列（資料時間 {self._local(run['first_ns'])}～"
                    f"{self._local(run['last_ns'])}）")
        return f"{name}：" + exc.describe(place=place)

    def run(self) -> _Plan:
        end_all = self.now_ns - int(round(self.settle * 1e9))
        starts = [x for x in (self.api_until, self.wm) if x is not None]
        lo = max(starts) if starts else self.start_after
        if lo is None:
            raise SourceError("config", "這條 API 資料流沒有「只收這個時間之後」，不知道從哪裡開始要資料；請重新綁定並填開始收的"
                                        "時間。")
        requests, columns, outside = 0, None, 0
        while lo < end_all and requests < API_MAX_REQUESTS and len(self.rows) < self.max_rows:
            hi = min(lo + API_SPAN_NS, end_all)
            label = "API@" + pd.Timestamp(lo, tz="UTC").strftime("%Y%m%dT%H%M%SZ")
            body = self.client.get(lo, hi)
            requests += 1
            stored = _mask_bytes(body, self.client.secrets)
            until = hi
            try:
                raw = _parse_response(body, self.conn["response"], label)
                if raw is not None:
                    sub, number, skipped = _api_window(raw, self.mapping, label, lo, hi, first=True, columns=columns)
                    columns, outside = list(raw.columns), outside + skipped
                    if len(sub):
                        cut = self._classify(label, sub, number, stored, full=False)
                        if cut is not None:  # 每輪列數上限：下一輪從最後收進來的那一筆之後接著要
                            until = int(self.wm) if self.wm is not None else lo
            except SourceError as exc:  # 格式或資料問題：原始回傳（已遮金鑰）存一份備查（§4.2「有問題的批次」）
                if exc.code in ("format", "data_invalid", "history_changed") and len(stored) <= RAW_MAX_BYTES:
                    exc.raw = stored  # type: ignore[attr-defined]
                raise
            self.api_until = lo = until
            if until < hi:
                break
        self.res.files_read.extend(c["start"] + "～" + c["end"] for c in self.client.calls)
        if lo < end_all:
            left = (end_all - lo) / 3.6e12
            self.res.pending["api"] = {"from": _ts_text(lo), "hours": round(left, 1)}
            self.res.notices.append(f"還有約 {left:.1f} 小時的資料（{self._local(lo)} 之後）等下一輪抓（每輪最多 "
                                    f"{API_MAX_REQUESTS} 次請求、每次最多 24 小時、{self.max_rows:,} 列；不會跳過）。")
        if outside:
            self.res.notices.append(f"API 回傳了 {outside} 筆不在請求時段內的資料，這次沒有收（時段之後的會在下一輪請求時收）。")
        wm = _ts_text(self.wm) if self.wm is not None else None
        extra = {"api_until": _ts_text(self.api_until) if self.api_until is not None else None,
                 "api_requests": list(self.client.calls)}
        return _Plan(self.rows, self.corrections, {}, wm, self.raw, self.after, {}, extra)


def zipfile_errors() -> tuple[type[BaseException], ...]:
    import zipfile
    return (zipfile.BadZipFile, EOFError)


# ---------------------------------------------------------------- 畫面用

def snapshot_defaults(data_dir: Any, dataset: str) -> dict | None:
    """用資料管理資料版本建模的線（``ws-`` 資料集）綁檔案資料來源時的預設值：沿用那份資料版本的欄位對應（時間欄、
    參數、單位、時區、取樣間隔、無效值代碼、量測極限）與讀檔方式、機台，以及「只收這個時間之後」＝建模資料（該
    機台）的最後一筆（使用者裁決 Q-M2）。不是 ``ws-`` 資料集、或資料版本找不到 → None（不猜欄位）。

    P1-M7：資料版本是從 API 抓的（有抓取紀錄）→ 另有 ``api``＝{spec_id, revision（抓取時）, latest（最新版本）, title,
    url, env}：綁資料來源時預設用同一份 API 設定（最新版本），讓自動監控定期向同一個 API 要新資料。

    2026-10 D1（W1 §5.3）：不帶化驗值欄的宣告（``lab``：資料流這一版不收化驗值，帶著會被 ``_check_mapping`` 擋下）與取值方式
    三個鍵（``value_kind``、``time_stamp_at``、``value_kind_confirmed``：資料流的身分 ``stream_key`` 含整份 mapping，資料
    來源的取值方式留給 D4，主代理擇定 Q2）；製程參數的點位描述（``descriptions``）照樣帶。"""
    from . import workspace_datasets as _wsd
    parsed = _wsd.parse_name(dataset)
    if parsed is None:
        return None
    root = Path(data_dir)
    rec = _wsd._record(root, parsed[0])
    if rec is None:
        return None
    try:
        _rec, machine, part = _wsd._resolve(dataset, root)
    except (ValueError, KeyError, OSError):
        return None
    last = part["timestamp"].max() if len(part) else None
    mapping = {k: v for k, v in (rec.get("mapping") or {}).items()
               if k not in ("header_row", "lab", "value_kind", "time_stamp_at", "value_kind_confirmed")}
    parse = dict(rec.get("parse") or {})
    api = None
    try:
        cat = SourceCatalog(root)
        pull = cat.pull_for_snapshot(parsed[0])
        if pull is not None:
            latest = cat.spec(pull["spec"]["id"])
            api = {"spec_id": latest["id"], "revision": int(pull["spec"]["revision"]), "latest": int(latest["revision"]),
                   "title": latest["title"], "url": latest["connection"].get("url"),
                   "env": env_names(latest["connection"])}
    except (SourceError, sqlite3.Error, OSError, KeyError):
        api = None
    return {"mapping": mapping, "machine": machine, "title": rec.get("title"),
            "parse": {"encoding": parse.get("encoding") or "utf-8-sig", "delimiter": parse.get("delimiter") or ",",
                      "header_row": int(parse.get("header_row") or 1), "sheet": parse.get("sheet")},
            "start_after": pd.Timestamp(last).isoformat() if last is not None and not pd.isna(last) else None,
            "api": api}


def contract_for(model: dict | None, mapping: dict) -> dict:
    """綁定契約：有模型（現役或待啟用）就用模型建立時記下的參數、單位、取樣、時區（``provenance``）；還沒有模型就用
    資料版本的欄位對應（全部參數）。"""
    prov = (model or {}).get("provenance") or {}
    if prov.get("features"):
        return {"x_columns": list(prov["features"]), "units": dict(prov.get("units") or {}),
                "sample_seconds": prov.get("sample_seconds") or mapping.get("sample_seconds"),
                "timezone": prov.get("timezone") or mapping.get("timezone")}
    feats = list(mapping.get("features") or [])
    return {"x_columns": feats, "units": {c: (mapping.get("units") or {}).get(c) for c in feats},
            "sample_seconds": mapping.get("sample_seconds"), "timezone": mapping.get("timezone")}


def source_status(data_dir: Any, ref: dict | None) -> dict:
    """產線頁「資料來源」卡（§9.5）用：{bound, binding, spec, stream, runs, error}。唯讀；讀不到只寫原因，不拋。"""
    cat = SourceCatalog(data_dir)
    out: dict = {"bound": False, "binding": None, "spec": None, "stream": None, "runs": [], "error": None}
    try:
        b = cat.binding_for(ref)
        if b is None:
            return out
        out.update(bound=True, binding=b)
        out["spec"] = cat.spec(b["spec"]["id"], b["spec"]["revision"])
        out["stream"] = cat.stream_info(b["stream_id"])
        out["runs"] = cat.runs(b["stream_id"], limit=20)
    except (SourceError, sqlite3.Error, OSError, ValueError) as exc:
        out["error"] = str(exc)
    return out
