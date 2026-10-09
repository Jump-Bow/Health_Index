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

本版只有檔案來源；API 來源在批次 7（``kind='api'`` 的設定會被拒絕並講明）。確定性、無 LLM（Rule 5）。
"""
from __future__ import annotations

import csv
import fnmatch
import hashlib
import io
import json
import os
import sqlite3
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import numpy as np
import pandas as pd

from . import policy
from .assets import AssetStore, RegistryUnreadable
from .data_workspace import (_clock, _zone, canonical_mapping, normalize_frame, read_table, suspected_columns,
                             zone_display)

STREAM_DIR = "streams"
SUPPORTED_SUFFIXES = (".csv", ".xlsx")
TRANSPORT_KEYS = {"file": ("settle_seconds",), "api": ("timeout_s", "retries", "backoff_s", "settle_seconds")}
COMPARE_ROWS = 2000        # 暫定（§4.4-3）：與資料流最後這麼多列逐筆對帳；更早的舊列只計數（Rule 6：比對成本有上限）
CHANGED_RATIO = 0.05       # 暫定（§4.4-5）：比對範圍內不同的格子超過這個比例＝疑似換成另一份資料，停住該線
MIN_COMPARED_ROWS = 20     # 比對的列太少時不判「換檔」（少數幾格修正不該停監控）
REL_TOL = 1e-9             # 同時間同欄的值相對誤差在這以內＝同一個值（浮點寫法不同不是修正；T-I20）
DEFAULT_MAX_ROWS = 100_000
DEFAULT_MAX_FILES = 50     # 暫定（§4.4-7）
DEFAULT_SETTLE_SECONDS = 60
SETTLE_MAX_WAITS = 2       # 暫定：同一個檔連續這麼多輪「還在寫」被延後、這輪仍在改寫 → 照讀並橘字寫明（不默默停住）
RAW_MAX_BYTES = 10 * 1024 * 1024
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
    pattern = str(conn.get("pattern") or "").strip()
    if not folder:
        raise SourceError("config", "請填資料夾（例如 \\\\plant-share\\exports\\L1）。")
    if not pattern or any(s in pattern for s in ("/", "\\")) or ".." in pattern:
        raise SourceError("config", "檔名規則只能是檔名（可用 * 與 ?，例如 L1_*.csv），不能含路徑或「..」。")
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
        版本），不符 → SourceError('changed')，不會蓋掉別人剛存的版本。本版只接受 kind='file'。"""
        by, reason = str(by or "").strip(), str(reason or "").strip()
        if not by or not reason:
            raise SourceError("config", "請填設定人與理由（會留紀錄）。")
        if (spec or {}).get("kind") != "file":
            raise SourceError("config", "本版只支援檔案資料來源（共用資料夾的匯出檔，或一直長大的檔）；API 資料來源在"
                                        "之後的版本提供。")
        title = str(spec.get("title") or "").strip()[:100]
        if not title:
            raise SourceError("config", "請幫這個資料來源取個名稱（例如「A 線 DCS 匯出檔」）。")
        body = {"kind": "file", "title": title, "connection": _check_file_connection(spec.get("connection")),
                "mapping": _check_mapping(spec.get("mapping"))}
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

    def ingest_once(self, stream_id: str, *, now: Any = None, fetch: Any = None, environ: Any = None,
                    max_rows: int = DEFAULT_MAX_ROWS, max_files: int = DEFAULT_MAX_FILES, timeout_s: float | None = None,
                    retries: int = 0, registry_path: Any = None) -> IngestResult:
        """收一次新資料（§4.3、§4.4）。不拋資料來源的錯誤：一律回 ``IngestResult``（有任何失敗一定 ok=False）；只有
        程式錯誤才拋。``registry_path``＝核對這條線仍存在、且是綁定時的那一條（刪掉重建 → config；登錄讀不到 →
        registry_unreadable）。``fetch``／``environ``／``timeout_s``／``retries`` 給 API 來源（批次 7），檔案來源不用。"""
        t0 = time.monotonic()
        at = _now_iso(now)
        res = IngestResult(ok=False, status="error", stream_id=str(stream_id), run_id=uuid4().hex, at=at)
        version: int | None = None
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
            if spec["kind"] != "file":
                raise SourceError("config", "本版只支援檔案資料來源。")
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
            plan = _FileRound(spec, binding, cursor, window, res, max_rows=max_rows, max_files=max_files).run()
            self._commit(stream_id, version, cursor, plan, res, at)
        except SourceError as exc:
            _clear_progress(res)
            res.error = {"code": exc.code, "message": str(exc), "retryable": exc.retryable, "detail": exc.detail}
            res.status = "busy" if exc.code == "busy" else "error"
            self._record_failure(stream_id, version, res, at, raw=getattr(exc, "raw", None))
        except RegistryUnreadable as exc:
            _clear_progress(res)
            res.error = {"code": "registry_unreadable", "message": f"產線登錄讀不到，這次沒有收資料：{exc}",
                         "retryable": False, "detail": None}
            res.ok, res.status = False, "error"
            self._record_failure(stream_id, version, res, at)
        except sqlite3.Error as exc:
            _clear_progress(res)
            res.error = {"code": "catalog_unreadable", "message": f"資料庫讀寫失敗，這次沒有收資料：{exc}",
                         "retryable": True, "detail": None}
            res.ok, res.status = False, "error"
        res.elapsed_s = round(time.monotonic() - t0, 3)
        return res

    def _commit(self, stream_id: str, version: int, cursor: dict, plan: "_Plan", res: IngestResult, at: str) -> None:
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
            body = {**cursor, "watermark": wm, "files": plan.files, "consecutive_failures": 0, "last_success_at": at,
                    "rows": res.stream_rows_after, "pending": res.pending, "last_error": None,
                    "settle_waits": plan.settle_waits}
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
                        raw: bytes | None = None) -> None:
        """失敗也留一筆抓取紀錄；游標只加連續失敗次數（水位、已讀檔紀錄不動）。資料流檔不存在或別人剛寫過 → 只回報。"""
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

    def notices_after_commit(self, res: IngestResult) -> None:
        for fn in self.after:
            fn(res)


class _FileRound:
    """一輪檔案收資料（§4.4）：掃資料夾 → 決定要讀的檔 → 依檔內第一筆時間排序 → 逐檔讀、分類、對帳 → 產生要寫入的
    新列、更正與游標。任何錯誤拋 SourceError（整批不收）。"""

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
            if blank.any():
                i = int(np.flatnonzero(blank.to_numpy())[0])
                raise SourceError("data_invalid", f"{name} 第 {int(rows[i])} 列的機台欄空白，無法判斷是哪一個機台。")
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
                    self.res.invalid_text.append({"file": name, "row": int(f["row"]), "column": col, "text": f["text"]})
            first = item["first"][0]
            more = f"等 {item['cells']} 格" if item["cells"] > 1 else ""
            self.res.notices.append(f"{name} 第 {first['row']} 列 {col} 是沒宣告的文字「{first['text']}」{more}：當成無效值"
                                    "（含這格的時段無法判讀，之後的資料照常收）。如果這是儀表的狀態文字，請在 "
                                    f"{col} 的無效值代碼加上它。")

    def _excursion_notice(self, res: IngestResult) -> None:
        if res.suspected_excursion and not any("逐步越過量測極限" in n for n in res.notices):
            res.notices.append(f"注意：{'、'.join(res.suspected_excursion)} 的數值逐步越過量測極限，被當成無效值照收；這可能"
                               "是真實的製程偏移，不是儀表故障。量測極限只能填儀表量程，請確認設定。")


def zipfile_errors() -> tuple[type[BaseException], ...]:
    import zipfile
    return (zipfile.BadZipFile, EOFError)


# ---------------------------------------------------------------- 畫面用

def snapshot_defaults(data_dir: Any, dataset: str) -> dict | None:
    """用資料管理資料版本建模的線（``ws-`` 資料集）綁檔案資料來源時的預設值：沿用那份資料版本的欄位對應（時間欄、
    參數、單位、時區、取樣間隔、無效值代碼、量測極限）與讀檔方式、機台，以及「只收這個時間之後」＝建模資料（該
    機台）的最後一筆（使用者裁決 Q-M2）。不是 ``ws-`` 資料集、或資料版本找不到 → None（不猜欄位）。"""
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
    mapping = {k: v for k, v in (rec.get("mapping") or {}).items() if k != "header_row"}
    parse = dict(rec.get("parse") or {})
    return {"mapping": mapping, "machine": machine, "title": rec.get("title"),
            "parse": {"encoding": parse.get("encoding") or "utf-8-sig", "delimiter": parse.get("delimiter") or ",",
                      "header_row": int(parse.get("header_row") or 1), "sheet": parse.get("sheet")},
            "start_after": pd.Timestamp(last).isoformat() if last is not None and not pd.isna(last) else None}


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
