"""自家資料當成資料集（2026-10 P1-7／D4，監控設計 §3.3、§5.1、D-2、D-9、D-10；批次 4）。

資料管理保存的「資料版本」（快照，不可變）的第 k 個機台，以名稱 ``ws-<快照 id 32 位小寫十六進位>-m<k>`` 當成資料集，
經 ``adapters.registry.build`` 走既有的建模精靈、驗收、時間線與首頁（13 個呼叫點不改）。名稱只含 ``[a-z0-9-]``：
純中文產線名時 ``assets._slug`` 會拿它當產線代號、再組模型檔名，不能含 ``:``、``@``。

- **不靠各程式先註冊**（D-2；附錄 A3 C2「換一個程式就失聯」）：解析器每次依環境變數自己找資料管理資料夾
  （``storage.resolve_dirs(os.environ, 專案根目錄)``；網頁、自動監控、storage 工具、測試都一樣）。
- **唯讀**：SQLite 以 ``mode=ro`` 開，資料檔核對 sha256；不建資料夾、不建表、不寫 PRAGMA（第二步曾因開
  DataWorkspace 動到使用者 catalog 的檔頭）。
- **沒有標準答案**：``golden_mask`` 全 False、``drift_mask=None``；``y_value``＝NaN、``y_timestamp``＝NaT（依
  ``adapters/dataframe.py`` 既有慣例，不在骨架契約上編造 Y 時鐘）。
- ``applicable_mask``（D-10）：有 ``mode`` 欄時非穩態（換線過渡、維修）的列不適用；時間線、首頁、驗收共用
  （``demo._timeline_scope`` 呼叫它）。沒有 ``mode`` 欄的資料（全部示範資料）行為逐位不變。
- ``auto_golden``（D-9）：自動建議只在「沒有無效值、穩態、取樣不中斷、同一產品、同一生產段、段內每個參數都有變化」
  且長度 ≥ 2×建模最少列數的**最早**一段內找；建議出來的段會通過與資料管理「建立候選」同一套正常基準段規則
  （``candidate_workspace.training_problems``，以全部參數判斷）。之後的建模、驗收仍可能因其他原因失敗（例如參數彼此
  幾乎完全相依），會照實說原因——不保證「一定建得成」（P1-M4 收尾，Rule 12）。
- **快取與成本（Rule 6，P1-M4 收尾）**：解析後的整份資料版本放在程序內快取（最多 ``_CACHE_MAX`` 份、最近最少用的先
  擠掉，加鎖供 Dash 多執行緒共用）；被擠掉的資料版本下次要用時重讀整個檔、算 sha256、解析，成本與檔案大小成正比。
  storage 檢查（``check``，幾乎每個頁面都會呼叫）不用這個快取：只在資料檔的大小或修改時間變了才重讀算 sha256，
  否則只看一次檔案資訊。
- **2026-10 AF2（施工圖 W3a §5.2）**：快取一份（紀錄, 整份製程表, 整份化驗表或 None〔v1〕），由 ``_tables`` 讀檔與查快取，
  ``_resolve`` 的輸入輸出不變；``lab_samples`` 給以化驗切批（``batch_avm/lab_source.py``）讀這台機台、這個化驗項目的化驗紀錄，
  與 ``build`` 同一份快取、不另讀檔。方向只能是批次 → 共用：本模組不得 import 批次模組（隔離測試 T-W3a-25 鎖）。

確定性、無 LLM（Rule 5）。不碰偵測器數學。
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
from typing import Any
from urllib.parse import quote
import warnings

import numpy as np
import pandas as pd

from ..adapters.base import GroundTruth, Segment
from ..config import DEFAULT
from ..interface import (CAMPAIGN_ID, GRADE_LABEL, MACHINE_ID, MODE, TIMESTAMP, Y_TIMESTAMP, Y_VALUE,
                         ProcessDataset)

PREFIX = "ws-"
_NAME = re.compile(r"^ws-([0-9a-f]{32})-m([1-9][0-9]*)$")
STREAM_PREFIX = "st-"  # 2026-10 P1-M5（監控設計 §3.3、§5.1）：整條資料流，只供異常證據頁逐窗下鑽
_STREAM_NAME = re.compile(r"^st-([0-9a-f]{32})$")
_MODE_ZH = {"steady": "穩態", "transition": "換線過渡", "maintenance": "維修"}
_CACHE: OrderedDict = OrderedDict()  # (DATA_DIR, 快照 id, 資料摘要) → (紀錄, 整份製程表, 整份化驗表或 None〔v1〕)；快照不可變所以安全
_CACHE_MAX = 4  # 每份是整個資料版本（全部機台）的 DataFrame：記憶體與份數成正比，所以不設大。實測（2026-10-09，本機）：
#   CSV 上傳上限 10 MB 附近（43,200 列×22 參數）每份約 19 MB；被擠掉後重讀＋sha256＋解析約 0.26 秒、快取命中約 0.03 秒。
#   XLSX 有壓縮，同樣 10 MB 可能多出數倍資料（未量測），所以不調大。同時在用的自家資料版本超過 4 份才會反覆重讀。
_VERIFIED: dict = {}  # (DATA_DIR, 快照 id, 資料摘要) → (檔案大小, 修改時間 ns)：storage 檢查已核對過摘要的檔案狀態
_LOCK = threading.Lock()  # Dash 用多執行緒處理 callback：快取的查、移、擠一律在鎖內（P1-M4 收尾；讀檔不在鎖內）


class WorkspaceDataUnavailable(ValueError):
    """找不到這條線的建模資料（資料版本不在目前的資料管理資料夾，或資料檔摘要不符）。訊息白話、附資料夾路徑。"""

    def __init__(self, message: str, *, name: str, data_dir: str, title: str | None = None, why: str = ""):
        super().__init__(message)
        self.name, self.data_dir, self.title, self.why = name, data_dir, title, why

    def text(self, fallback_title: str | None = None) -> str:
        """白話原因。資料版本紀錄整筆找不到時解析器手上沒有標題，訊息只能寫內部代號；呼叫端有模型紀錄
        （provenance）存的資料版本標題時傳進來，改用標題（P1-M4 收尾：首頁與 storage 檢查不顯示內部代號）。"""
        if self.title or not fallback_title:
            return str(self)
        return _message(self.name, self.data_dir, fallback_title, self.why)


def dataset_name(snapshot_id: str, machine_index: int) -> str:
    """資料版本 id＋機台序號（1 起算，依 ``summary.machines`` 排序）→ 資料集名稱。"""
    name = f"{PREFIX}{snapshot_id}-m{int(machine_index)}"
    if not _NAME.fullmatch(name):
        raise ValueError(f"資料版本代號格式不對：{snapshot_id!r}")
    return name


def parse_name(name: str) -> tuple[str, int] | None:
    """``ws-<id>-m<k>`` → (快照 id, k)；不是這種名稱回 None。"""
    m = _NAME.fullmatch(str(name))
    return (m.group(1), int(m.group(2))) if m else None


def is_own(name: Any) -> bool:
    """是不是自家資料的資料集名稱（只看前綴；格式錯的也算，讓呼叫端講清楚原因）。"""
    return isinstance(name, str) and name.startswith(PREFIX)


def data_dir() -> Path:
    """依環境變數找資料管理資料夾（與網頁、自動監控、storage 工具同一個規則；D-2）。"""
    from .storage import resolve_dirs
    return Path(resolve_dirs(os.environ, Path(__file__).resolve().parents[3])[1])


def _connect_ro(root: Path) -> sqlite3.Connection | None:
    db = root / "catalog.sqlite3"
    if not db.is_file():
        return None
    uri = "file:" + quote(db.resolve().as_posix(), safe="/:") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def _record(root: Path, snapshot_id: str) -> dict | None:
    """唯讀取資料版本的紀錄；資料夾、資料庫或這筆紀錄不存在回 None。"""
    try:
        con = _connect_ro(root)
    except sqlite3.Error:
        return None
    if con is None:
        return None
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone():
            return None
        row = con.execute("SELECT body FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return json.loads(row["body"]) if row else None


def _message(name: str, root: Any, title: str | None, why: str = "") -> str:
    shown = f"「{title}」" if title else f"（代號 {name}）"
    return (f"找不到這條線的建模資料：資料管理的資料版本{shown}（DATA_DIR：{root}）。{why}"
            "請確認 HEALTH_INDEX_DATA_DIR 指到當初匯入資料的資料夾（或從備份還原），系統不會改用別的資料。")


def _missing(name: str, root: Path, title: str | None, why: str = "") -> WorkspaceDataUnavailable:
    return WorkspaceDataUnavailable(_message(name, root, title, why), name=name, data_dir=str(root), title=title,
                                    why=why)


def _data_path(name: str, root: Path, rec: dict) -> Path:
    path = (root.resolve() / rec["data_path"]).resolve()
    if not path.is_relative_to(root.resolve()):
        raise _missing(name, root, rec.get("title"), "資料檔路徑超出資料夾。")
    return path


def _verified_bytes(name: str, root: Path, rec: dict, path: Path) -> bytes:
    """讀資料檔並核對保存時的 sha256；讀不到或不符拋 WorkspaceDataUnavailable。"""
    try:
        content = path.read_bytes()
    except OSError:
        raise _missing(name, root, rec.get("title"), "資料檔不見了。") from None
    if hashlib.sha256(content).hexdigest() != rec["data_sha256"]:
        raise _missing(name, root, rec.get("title"), "資料檔內容與保存時不同（摘要不符）。")
    return content


def _tables(name: str, root: Path | None = None) -> tuple[dict, str, pd.DataFrame, pd.DataFrame | None]:
    """(紀錄, 機台, 整份製程表, 整份化驗表或 None〔v1〕)；快取（_CACHE）與 _resolve 共用（2026-10 AF2，W3a §5.2）。
    找不到或摘要不符拋 WorkspaceDataUnavailable，名稱格式錯拋 KeyError（與 _resolve 原本相同）。"""
    parsed = parse_name(name)
    if parsed is None:
        raise KeyError(f"自家資料的資料集名稱格式不對：{name!r}（應為 ws-<資料版本代號>-m<機台序號>）")
    sid, k = parsed
    root = Path(root) if root is not None else data_dir()
    rec = _record(root, sid)
    if rec is None:
        raise _missing(name, root, None, "這個資料夾裡沒有這份資料版本。")
    machines = list((rec.get("summary") or {}).get("machines") or [])
    if k > len(machines):
        raise _missing(name, root, rec.get("title"), f"這份資料版本只有 {len(machines)} 個機台，沒有第 {k} 個。")
    key = (str(root.resolve()), sid, rec.get("data_sha256"))
    with _LOCK:  # 查與移在同一把鎖內：不會查到之後被別的執行緒擠掉（假的「找不到」）
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
    if hit is not None:
        frame, lab = hit[1], hit[2]
    else:  # 讀檔、算摘要、解析不在鎖內（大檔不卡住其他執行緒）；兩個執行緒同時讀同一份時各讀一次，結果相同
        from .data_workspace import snapshot_tables
        try:
            path = _data_path(name, root, rec)
        except OSError:
            raise _missing(name, root, rec.get("title"), "資料檔不見了。") from None
        frame, lab = snapshot_tables(rec, _verified_bytes(name, root, rec, path))
        with _LOCK:
            _CACHE[key] = (rec, frame, lab)
            _CACHE.move_to_end(key)
            while len(_CACHE) > _CACHE_MAX:
                _CACHE.popitem(last=False)
    return rec, machines[k - 1], frame, lab


def _resolve(name: str, root: Path | None = None) -> tuple[dict, str, pd.DataFrame]:
    """(資料版本紀錄, 機台, 該機台的列)；找不到或摘要不符拋 WorkspaceDataUnavailable，名稱格式錯拋 KeyError。
    （輸入輸出不變；2026-10 AF2 起讀檔與快取在 _tables。）"""
    rec, machine, frame, _lab = _tables(name, root)
    return rec, machine, frame[frame["machine_id"] == machine].reset_index(drop=True)


def lab_samples(name: str, item: str, *, include_invalid: bool = False) -> pd.DataFrame:
    """自家資料線（ws-…）這台機台、這個化驗項目的化驗紀錄（2026-10 AF2；W1 §4.10、W3a §5.2）。唯讀、與 build 同一份快取。

    欄同化驗表（item、machine_id、sample_time、value、status、source_file、source_row），依 sample_time、source_file、
    source_row 排序；預設只回 valid（``include_invalid=True`` 連無效值代碼一起回）。回的是副本：呼叫端改了不影響快取。

    Raises:
        LabUnavailable: v1（化驗表功能之前存的）→ reason='legacy_version'；這份資料版本沒有宣告化驗值欄、或沒有這個
            化驗項目 → reason='not_declared'（訊息列出有的化驗項目）。
        WorkspaceDataUnavailable: 找不到資料版本或摘要不符（照 _resolve）。
        KeyError: 名稱格式不對（照 _resolve）。
    """
    from .data_workspace import LabUnavailable, legacy_lab_text
    rec, machine, _frame, lab = _tables(name)
    if lab is None:
        raise LabUnavailable(legacy_lab_text(rec), reason="legacy_version")
    title = rec.get("title") or rec.get("id")
    declared = (rec.get("summary") or {}).get("lab") or {}
    if not declared:
        raise LabUnavailable(f"這份資料版本「{title}」保存時沒有選化驗值欄位，沒有化驗值可以切批。要用化驗值，請到資料管理用原檔"
                             "重新保存，並在「化驗值欄位」選化驗值欄（會成為新的資料版本，舊的不變）。", reason="not_declared")
    if item not in declared:
        raise LabUnavailable(f"這份資料版本「{title}」沒有化驗項目「{item}」；有的化驗項目：{'、'.join(declared)}。",
                             reason="not_declared")
    mask = (lab["item"] == item).to_numpy() & (lab["machine_id"] == machine).to_numpy()
    if not include_invalid:
        mask &= (lab["status"] == "valid").to_numpy()
    out = lab[mask].sort_values(["sample_time", "source_file", "source_row"], kind="mergesort")
    return out.reset_index(drop=True).copy()


def clear_cache() -> None:
    """清掉解析快取與 storage 檢查的核對紀錄（測試、或資料檔被搬動後重新讀）。"""
    with _LOCK:
        _CACHE.clear()
        _VERIFIED.clear()
        _STREAM_CACHE.clear()


def _segments(frame: pd.DataFrame) -> tuple[Segment, ...]:
    keys = frame[[GRADE_LABEL, CAMPAIGN_ID, MODE]].astype(str)
    starts = np.flatnonzero(np.r_[True, keys.ne(keys.shift()).any(axis=1).to_numpy()[1:]])
    ends = np.r_[starts[1:], len(frame)]
    out = []
    for i, (s, e) in enumerate(zip(starts, ends)):
        grade, mode = str(frame[GRADE_LABEL].iloc[s]), str(frame[MODE].iloc[s])
        label = grade if mode == "steady" else f"{grade}（{_MODE_ZH.get(mode, mode)}）"
        out.append(Segment(id=i, start=int(s), end=int(e), label=label))
    return tuple(out)


def stream_dataset_name(stream_id: str) -> str:
    """資料流代號 → 資料集名稱 ``st-<stream_id>``（P1-M5）。"""
    name = f"{STREAM_PREFIX}{stream_id}"
    if not _STREAM_NAME.fullmatch(name):
        raise ValueError(f"資料流代號格式不對：{stream_id!r}")
    return name


def parse_stream_name(name: Any) -> str | None:
    """``st-<id>`` → 資料流代號；不是這種名稱回 None。"""
    m = _STREAM_NAME.fullmatch(str(name))
    return m.group(1) if m else None


_STREAM_CACHE: OrderedDict = OrderedDict()  # (DATA_DIR, 資料流代號, 列數) → (說明, 整條資料流)；資料流只增不改，列數變了就重讀


def _stream_missing(name: str, root: Path, why: str) -> WorkspaceDataUnavailable:
    message = (f"找不到這條線的即時資料流（代號 {name}，DATA_DIR：{root}）。{why}請確認 HEALTH_INDEX_DATA_DIR 指到自動監控"
               "收資料的資料夾（或從備份還原），系統不會改用別的資料。")
    return WorkspaceDataUnavailable(message, name=name, data_dir=str(root), title=None, why=why)


def _resolve_stream(name: str, root: Path | None = None) -> tuple[dict, pd.DataFrame]:
    """(資料流說明, 整條資料流)。找不到拋 WorkspaceDataUnavailable，名稱格式錯拋 KeyError。快取鍵含目前列數（Rule 6：
    資料流長大後重讀；載入時間隨長度增加，批次 6 下鑽時量測）。"""
    sid = parse_stream_name(name)
    if sid is None:
        raise KeyError(f"資料流的資料集名稱格式不對：{name!r}（應為 st-<資料流代號>）")
    root = Path(root) if root is not None else data_dir()
    from .ingest import SourceCatalog, SourceError
    cat = SourceCatalog(root)
    try:
        meta = cat.stream_meta(sid)
        src = cat.stream(sid, meta["features"])
        n = len(src)
    except (SourceError, OSError) as exc:
        raise _stream_missing(name, root, "這個資料夾裡沒有這條資料流。" if "找不到" in str(exc) else f"{exc}。") from None
    key = (str(root.resolve()), sid, n)
    with _LOCK:
        hit = _STREAM_CACHE.get(key)
        if hit is not None:
            _STREAM_CACHE.move_to_end(key)
    if hit is not None:
        return hit
    frame = src.frame()
    with _LOCK:
        _STREAM_CACHE[key] = (meta, frame)
        _STREAM_CACHE.move_to_end(key)
        while len(_STREAM_CACHE) > _CACHE_MAX:
            _STREAM_CACHE.popitem(last=False)
    return meta, frame


def _stream_frame(meta: dict, part: pd.DataFrame) -> pd.DataFrame:
    """資料流的列 → 資料集的欄位格式（時間、原檔位置、分段欄、各參數；Y 一律沒有）。"""
    out = pd.DataFrame({TIMESTAMP: part["timestamp"], "source_row": part["row"].astype(int),
                        "source_ref": part["source_ref"].astype(str), MACHINE_ID: part["machine_id"].astype(str),
                        GRADE_LABEL: part["grade_label"].astype(str), MODE: part["mode"].astype(str),
                        CAMPAIGN_ID: part["campaign_id"].astype(str)})
    for c in list(meta["features"]):
        out[c] = part[c].astype(float).to_numpy()
    out[Y_VALUE] = np.nan
    out[Y_TIMESTAMP] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns, UTC]")
    return out.copy()


def stream_rows(name: str, start: int, end: int) -> pd.DataFrame:
    """``st-<資料流>`` 的第 [start, end) 列（欄位與 ``build`` 相同；第 0 列＝資料流第 start 列）。只讀這幾列，不整條載入
    （P1-M6：異常證據頁點窗下鑽；監控設計 §16 風險 6 的「改成只讀所需範圍」）。找不到 → WorkspaceDataUnavailable。"""
    sid = parse_stream_name(name)
    if sid is None:
        raise KeyError(f"資料流的資料集名稱格式不對：{name!r}（應為 st-<資料流代號>）")
    root = data_dir()
    from .ingest import SourceCatalog, SourceError
    cat = SourceCatalog(root)
    try:
        meta = cat.stream_meta(sid)
        part = cat.stream(sid, meta["features"]).frame(int(start), int(end))
    except (SourceError, OSError) as exc:
        raise _stream_missing(name, root, "這個資料夾裡沒有這條資料流。" if "找不到" in str(exc) else f"{exc}。") from None
    return _stream_frame(meta, part).reset_index(drop=True)


def _build_stream(name: str) -> tuple[ProcessDataset, GroundTruth]:
    meta, part = _resolve_stream(name)
    features = list(meta["features"])
    out = _stream_frame(meta, part)
    ds = ProcessDataset(frame=out, x_columns=tuple(features), name=name)
    gt = GroundTruth(x_columns=tuple(features), golden_mask=np.zeros(len(out), dtype=bool),
                     segments=_segments(out) if len(out) else (), drift_mask=None)
    return ds, gt


def build(name: str, **kwargs) -> tuple[ProcessDataset, GroundTruth]:
    """``registry.build`` 遇到 ``ws-`` 名稱時呼叫（D-2）。回傳該機台的 (ProcessDataset, GroundTruth)，沒有任何真值。
    ``st-<資料流>``（P1-M5）：整條資料流（每列一個時間點、原檔位置在 ``source_ref``），同樣沒有任何真值。"""
    if kwargs:
        raise TypeError(f"自家資料的資料集不接受建構參數：{sorted(kwargs)}")
    if str(name).startswith(STREAM_PREFIX):
        return _build_stream(name)
    rec, _machine, part = _resolve(name)
    features = list(rec["mapping"]["features"])
    out = pd.DataFrame({TIMESTAMP: part["timestamp"], "source_row": part["source_row"].astype(int),
                        MACHINE_ID: part["machine_id"].astype(str), GRADE_LABEL: part["grade_label"].astype(str),
                        MODE: part["mode"].astype(str), CAMPAIGN_ID: part["campaign_id"].astype(str)})
    for c in features:
        out[c] = part[c].astype(float).to_numpy()
    out[Y_VALUE] = np.nan
    out[Y_TIMESTAMP] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns, UTC]")
    out = out.copy()  # 去碎片化（逐欄加入）
    ds = ProcessDataset(frame=out, x_columns=tuple(features), name=name)
    gt = GroundTruth(x_columns=tuple(features), golden_mask=np.zeros(len(out), dtype=bool), segments=_segments(out),
                     drift_mask=None)
    return ds, gt


def exists(name: str) -> bool:
    """名稱格式正確、資料版本在目前的資料管理資料夾、機台序號在範圍內（只讀目錄，不讀整份資料）。
    ``st-<資料流>``：資料流檔在目前的資料管理資料夾。"""
    sid = parse_stream_name(name)
    if sid is not None:
        from .ingest import SourceCatalog, SourceError
        try:
            SourceCatalog(data_dir()).stream_meta(sid)
        except (SourceError, OSError):
            return False
        return True
    parsed = parse_name(name)
    if parsed is None:
        return False
    rec = _record(data_dir(), parsed[0])
    return rec is not None and parsed[1] <= len((rec.get("summary") or {}).get("machines") or [])


def quality_only_reason(snapshot_id: str, root: Any = None) -> str | None:
    """唯讀查紀錄（_record，不讀資料檔）：這份資料版本這一版只能用在品質建模時回 quality_only 的整句；找不到紀錄或可以進連續監控時回 None
    （2026-11 D2，W1b §3.4；給 frontend.demo_app._enter_wizard 用）。"""
    from .data_workspace import quality_only
    rec = _record(Path(root) if root is not None else data_dir(), snapshot_id)
    return quality_only(rec) if rec is not None else None


def snapshot_info(name: str, root: Any = None) -> dict | None:
    """畫面用：{title, machine, rows, sample_seconds, timezone, summary, mapping, snapshot_id}；找不到回 None（不拋錯）。"""
    parsed = parse_name(name)
    if parsed is None:
        return None
    rec = _record(Path(root) if root is not None else data_dir(), parsed[0])
    machines = list(((rec or {}).get("summary") or {}).get("machines") or [])
    if rec is None or parsed[1] > len(machines):
        return None
    return dict(snapshot_id=rec["id"], title=rec.get("title"), machine=machines[parsed[1] - 1],
                machines=machines, rows=(rec.get("summary") or {}).get("rows"), summary=rec.get("summary") or {},
                mapping=rec.get("mapping") or {}, sample_seconds=(rec.get("mapping") or {}).get("sample_seconds"),
                timezone=(rec.get("mapping") or {}).get("timezone"), data_sha256=rec.get("data_sha256"))


def declared_unit(name: Any, column: Any) -> str | None:
    """資料裡這個參數宣告的單位（畫面流程定稿 L3 §3.1、T-I12：「偏多少」只有數字現場讀不懂）。唯讀、不解析資料檔。

    - 自家資料版本 ``ws-…``：資料版本的欄位對應宣告的單位（匯入時每個參數都要填）；
    - 資料流 ``st-…``：開這條資料流的綁定紀錄宣告的契約單位（``SourceCatalog.stream_units``）；
    - 其他（示範資料）：沒有任何單位宣告 → ``""``（畫面寫「未宣告單位」）；
    - 名稱或欄名沒有、資料版本／資料流的紀錄讀不到 → None（畫面不寫單位也不寫「未宣告」，不猜）。"""
    if not name or not column:
        return None
    name, column = str(name), str(column)
    if parse_name(name) is not None:
        info = snapshot_info(name)
        if info is None:
            return None
        return str((info.get("mapping") or {}).get("units", {}).get(column) or "").strip()
    sid = parse_stream_name(name)
    if sid is not None:
        from .ingest import SourceCatalog
        units = SourceCatalog(data_dir()).stream_units(sid)
        return None if units is None else str(units.get(column) or "").strip()
    if name.startswith((PREFIX, STREAM_PREFIX)):  # 格式不對的自家資料／資料流名稱：不當成示範資料
        return None
    return ""


def describe(name: str) -> dict:
    """``catalog.describe`` 對 ``ws-`` 名稱的說明；畫面顯示資料源一律用標題（快照標題·機台），不印內部名稱。
    ``st-<資料流>``：資料來源標題（即時資料流）·機台。"""
    base = {"default_window": DEFAULT.drift_window, "y_label": None, "covert": False, "own_data": True}
    sid = parse_stream_name(name)
    if sid is not None:
        from .ingest import SourceCatalog, SourceError
        try:
            meta = SourceCatalog(data_dir()).stream_meta(sid)
        except (SourceError, OSError):
            return {**base, "title": "即時資料流（找不到）",
                    "blurb": "資料管理資料夾裡找不到這條資料流；請確認 HEALTH_INDEX_DATA_DIR 是否正確。"}
        return {**base, "title": f"{meta.get('title')}（即時資料流）·{meta.get('machine')}",
                "blurb": "自動監控從資料來源收進來的資料（只增不改）。沒有標準答案；品質（Y）這一版不評估。"}
    info = snapshot_info(name)
    if info is None:
        return {**base, "title": "自家資料（找不到資料版本）",
                "blurb": "資料管理裡找不到這份資料版本；請確認資料管理資料夾（HEALTH_INDEX_DATA_DIR）是否正確。"}
    every = info["sample_seconds"]
    every_text = f"每 {float(every) / 60:g} 分鐘一筆" if every else "取樣間隔未知"
    return {**base, "title": f"{info['title']}·{info['machine']}",
            "blurb": (f"資料管理匯入的自家資料（{every_text}）。沒有標準答案：只能檢查你確認正常的那段後半會不會亂報，"
                      "抓不抓得到偏移目前無法驗證；品質（Y）這一版不評估。")}


def _verify(name: str, root: Path) -> None:
    """storage 檢查（唯讀、不解析、不用資料快取）：資料版本紀錄、機台序號、資料檔都在且摘要相符；否則拋
    WorkspaceDataUnavailable（名稱格式錯拋 KeyError）。Rule 6（P1-M4 收尾）：資料檔的大小與修改時間和上次核對時
    相同就不重讀；變了（被換掉、改過）就重讀算 sha256——所以不會拿舊的核對結果掩蓋被換掉的檔案。"""
    parsed = parse_name(name)
    if parsed is None:
        raise KeyError(f"自家資料的資料集名稱格式不對：{name!r}（應為 ws-<資料版本代號>-m<機台序號>）")
    sid, k = parsed
    rec = _record(root, sid)
    if rec is None:
        raise _missing(name, root, None, "這個資料夾裡沒有這份資料版本。")
    machines = list((rec.get("summary") or {}).get("machines") or [])
    if k > len(machines):
        raise _missing(name, root, rec.get("title"), f"這份資料版本只有 {len(machines)} 個機台，沒有第 {k} 個。")
    try:
        path = _data_path(name, root, rec)
        st = path.stat()
    except OSError:
        raise _missing(name, root, rec.get("title"), "資料檔不見了。") from None
    key, sig = (str(root.resolve()), sid, rec.get("data_sha256")), (st.st_size, st.st_mtime_ns)
    with _LOCK:
        if _VERIFIED.get(key) == sig:
            return
    try:
        _verified_bytes(name, root, rec, path)
    except WorkspaceDataUnavailable:
        with _LOCK:
            _VERIFIED.pop(key, None)
        raise
    with _LOCK:
        _VERIFIED[key] = sig


def check(root: Any, name: str, title: str | None = None) -> str | None:
    """storage 檢查用（唯讀）：這個資料集在 root 找得到且摘要相符 → None；否則回白話原因。title＝模型紀錄
    （provenance）存的資料版本標題：資料版本紀錄整筆找不到時用它，不印內部代號（P1-M4 收尾）。"""
    try:
        _verify(name, Path(root))
    except WorkspaceDataUnavailable as exc:
        return exc.text(title)
    except KeyError as exc:
        return str(exc.args[0]) if exc.args else str(exc)
    return None


def options(root: Any = None) -> list[dict]:
    """精靈第①關「資料管理的資料版本」下拉選單：每份資料版本的每個機台一項（標題、資料時間、參數數、筆數）。

    2026-11 D2（W1b §3.4）：合併的或超過 10 萬列的資料版本標「這一版只能建品質模型」、disabled：連續監控建模精靈的下拉讀它，不能選；品質建模精靈只拿
    value 找紀錄，照樣列出、照樣能選。"""
    root = Path(root) if root is not None else data_dir()
    try:
        con = _connect_ro(root)
    except sqlite3.Error:
        return []
    if con is None:
        return []
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone():
            return []
        recs = [json.loads(r["body"]) for r in con.execute("SELECT body FROM snapshots")]
    finally:
        con.close()
    from .data_workspace import local_span, quality_only_case
    out: list[dict] = []
    for rec in sorted(recs, key=lambda r: r.get("created_at") or "", reverse=True):
        summary = rec.get("summary") or {}
        machines = list(summary.get("machines") or [])
        zone = (rec.get("mapping") or {}).get("timezone")
        why = quality_only_case(rec)
        for k, machine in enumerate(machines, 1):
            label = (f"{rec.get('title')}｜機台 {machine}｜{local_span(summary, zone)}｜"
                     f"{len((rec.get('mapping') or {}).get('features') or [])} 個參數｜整份 {summary.get('rows', 0):,} 筆")
            if why:
                out.append({"label": f"{label}｜這一版只能建品質模型（{why}）", "value": dataset_name(rec["id"], k), "disabled": True})
            else:
                out.append({"label": label, "value": dataset_name(rec["id"], k)})
    return out


# ---------------------------------------------------------------- D-10 非穩態不適用

def applicable_mask(frame: pd.DataFrame, grades, *, steady_only: bool = True) -> np.ndarray | None:
    """每列是否適用這個模型（D-10）：產品在 grades 內（grades=None 不看產品），且有 ``mode`` 欄時只有穩態適用。

    兩個條件都不適用（沒給產品、也沒有 mode 欄或 steady_only=False）回 None（＝全部適用，與改動前相同）。
    時間線、首頁燈號、驗收的分段共用（``demo._timeline_scope``），與資料管理 ``score_snapshot`` 的 nonsteady 一致。"""
    mask = None
    if grades is not None and GRADE_LABEL in frame.columns:
        mask = frame[GRADE_LABEL].isin(list(grades)).to_numpy()
    if steady_only and MODE in frame.columns:
        steady = frame[MODE].astype(str).eq("steady").to_numpy()
        mask = steady if mask is None else (mask & steady)
    return mask


# ---------------------------------------------------------------- D-9 自動建議

def minimum_rows(window: int, n_features: int, config=DEFAULT) -> int:
    """建模最少列數（與資料管理「建立候選」相同：max(3W, 每維最少樣本×p, 30)）。精靈前後各半，選段要它的 2 倍。"""
    return int(max(3 * int(window), int(config.min_samples_per_dim) * int(n_features), 30))


def clean_runs(frame: pd.DataFrame, columns, cadence: float) -> list[tuple[int, int]]:
    """同產品、穩態、同生產段、相鄰時間差＝取樣間隔、所有參數都有效的連續區段 [(起, 迄)]（迄不含）。"""
    n = len(frame)
    if n == 0:
        return []
    ok = np.isfinite(frame[list(columns)].to_numpy(dtype=float)).all(axis=1)
    if MODE in frame.columns:
        ok &= frame[MODE].astype(str).eq("steady").to_numpy()
    keys = [k for k in (GRADE_LABEL, CAMPAIGN_ID, MACHINE_ID) if k in frame.columns]
    brk: np.ndarray = np.zeros(n, dtype=bool)
    brk[0] = True
    if keys:
        block = frame[keys].astype(str)
        brk[1:] |= block.ne(block.shift()).any(axis=1).to_numpy()[1:]
    dt = frame[TIMESTAMP].diff().dt.total_seconds().to_numpy()
    brk[1:] |= np.abs(dt[1:] - float(cadence)) > 1e-6
    runs, start = [], None
    for i in range(n):
        if not ok[i]:
            if start is not None:
                runs.append((start, i))
            start = None
            continue
        if start is None:
            start = i
        elif brk[i]:
            runs.append((start, i))
            start = i
    if start is not None:
        runs.append((start, n))
    return runs


def _varies(x: np.ndarray) -> bool:
    """每個參數在這段裡都有變化（與 ``training_problems`` 的「訓練參數沒有變異」同一條件：ptp > 0）。"""
    return bool(x.size) and bool(np.all(np.ptp(x, axis=0) > 0))


def _flat_hint(fr: pd.DataFrame, cols: list, x_all: np.ndarray, long_runs: list) -> str:
    """TF-2 (f)：自動建議找不到段時，指出最早一段夠長的乾淨資料裡從頭到尾沒動的參數（自動建議挑最早符合的一段，
    取消勾選這幾個之後那一段就符合）。沒有夠長的乾淨資料、或那一段每個參數都有動 → ''（照舊只講條件）。"""
    if not long_runs:
        return ""
    s, e = long_runs[0]
    flat = [c for c, r in zip(cols, np.ptp(x_all[s:e], axis=0)) if r == 0]
    if not flat:
        return ""
    a, b = (fr[TIMESTAMP].iloc[i].tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M") for i in (s, e - 1))
    return (f"最早一段夠長的乾淨資料（台灣時間 {a}～{b}，列 [{s}:{e}]）裡，{'、'.join(flat)} 從頭到尾同一個值；"
            "這種參數若本來就不會動（例如設定值、開關狀態），請在第①關取消勾選後再自動建議。")


# A4b N1：自動建議沒有結果時的指路句（與 frontend/workbench.AUTO_UNTRUSTED_TEXT 的後半句同一句；T-A4b-1 鎖兩者一致）
MANUAL_RANGE_HINT = "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。"


class AutoSuggestFailed(ValueError):
    """A4b N1：自動建議的變點計算本身失敗（記憶體不足或其他錯誤）；H7b 起也包括「事先估算這台電腦算不動、沒有開始算」。
    訊息＝白話說明＋指路（第②關、試算、建模直接顯示）；``detail``＝原始錯誤文字（H7b 的事先估算放估算式；第②關放「系統
    訊息」小字，回報時附上）、``rows``＝送進計算的那段乾淨資料筆數、``memory``＝是不是記憶體不足。ValueError 的子類：
    呼叫端照舊當成使用者看得懂的錯誤。"""
    rows: int = 0
    memory: bool = False
    detail: str = ""


def _auto_failed(fr: pd.DataFrame, s: int, e: int, exc: Exception) -> AutoSuggestFailed:
    """A4b N1：變點計算的例外 → 白話＋指路（只改失敗時的說法；選段的算法與結果不動）。時間寫法同 ``_flat_hint``。
    記憶體：rbf 變點偵測要兩兩配對，約 20×筆數² 位元組（ruptures 1.1.10 實測，規格 A4b §10）。"""
    a, b = (fr[TIMESTAMP].iloc[i].tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M") for i in (s, e - 1))
    where, rows, memory = f"台灣時間 {a}～{b}，列 [{s}:{e}]", e - s, isinstance(exc, MemoryError)
    if memory:
        why = (f"最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；{where}）有 {rows:,} 筆，自動建議要在這一整段上"
               "計算，需要的記憶體超過這台電腦能用的（大約和筆數的平方成正比），所以這次沒有建議。")
    else:
        why = (f"自動建議在最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；{where}，{rows:,} 筆）上計算時出錯，"
               "所以這次沒有建議。")
    err = AutoSuggestFailed(why + MANUAL_RANGE_HINT)
    err.rows, err.memory, err.detail = rows, memory, str(exc) or type(exc).__name__
    return err


# H7b（使用者 2026-10-16「H7b  依照這邊說明建議，先估算」）：變點計算開始前依筆數估算記憶體，算不動就不算
# rbf 變點偵測的記憶體峰值＝20×筆數² 位元組（ruptures 1.1.10、numpy 2.2.6、scipy 1.15.3 的原始碼推導＋實測，與參數
# 個數無關；升級這三個套件時要重量；規格 H7b §10-1）
CPD_BYTES_PER_ROW2 = 20
MEMORY_PERCENT = 60  # 估算峰值超過實體記憶體總量的這個百分比就不算（規格 H7b §11 D2）
FALLBACK_PHYSICAL_BYTES = 8 * 2**30  # 讀不到實體記憶體總量時當成 8 GiB（規格 H7b §11 D1）


def _physical_memory_bytes() -> int | None:
    """H7b：這台電腦的實體記憶體總量（位元組）；讀不到回 None。Windows 用 ``GlobalMemoryStatusEx``，其他系統用
    ``os.sysconf``（專案沒有 psutil，不加套件）。每次重讀（微秒級，不快取）。"""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            total = int(status.ullTotalPhys)
        else:
            total = int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, ImportError, OSError, ValueError):
        return None
    return total if total > 0 else None


def _memory_too_small(rows: int) -> tuple[int, int | None] | None:
    """H7b：變點計算 rows 筆的估算峰值（``CPD_BYTES_PER_ROW2``×rows²）超過實體記憶體的 ``MEMORY_PERCENT``% →
    (估算位元組, 實體記憶體位元組；讀不到為 None，以 ``FALLBACK_PHYSICAL_BYTES`` 比較)；算得動 → None。整數比較。"""
    total = _physical_memory_bytes()
    est = CPD_BYTES_PER_ROW2 * rows * rows
    if est * 100 <= MEMORY_PERCENT * (FALLBACK_PHYSICAL_BYTES if total is None else total):
        return None
    return est, total


def _auto_refused(fr: pd.DataFrame, s: int, e: int, est: int, total: int | None) -> AutoSuggestFailed:
    """H7b：事先估算算不動 → 白話＋指路（沒有開始計算）。段落寫法同 ``_auto_failed``；GB＝1024³ 位元組（與 Windows
    「設定 → 系統 → 關於」括號裡的「可用」數字一致；工作管理員右上角是安裝量，會大一點）。"""
    a, b = (fr[TIMESTAMP].iloc[i].tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M") for i in (s, e - 1))
    rows = e - s
    if total is None:
        fb = f"{FALLBACK_PHYSICAL_BYTES / 2**30:,.0f} GB"
        machine = f"這台電腦的記憶體大小讀不到，先當成 {fb} 估算，超過 {fb} 的 {MEMORY_PERCENT}%"
        have = f"實體記憶體讀不到（以 {FALLBACK_PHYSICAL_BYTES:,} 位元組估算）"
    else:
        machine = f"超過這台電腦記憶體（{total / 2**30:,.1f} GB）的 {MEMORY_PERCENT}%"
        have = f"實體記憶體 {total:,} 位元組"
    why = (f"最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；台灣時間 {a}～{b}，列 [{s}:{e}]）有 {rows:,} 筆，"
           f"自動建議要在這一整段上計算，估計要用約 {est / 2**30:,.1f} GB 記憶體（大約和筆數的平方成正比），{machine}；"
           "算下去電腦可能變得很慢或停住，所以沒有開始計算。")
    err = AutoSuggestFailed(why + MANUAL_RANGE_HINT)
    err.rows, err.memory = rows, True
    err.detail = (f"事先估算（沒有開始計算）：{CPD_BYTES_PER_ROW2} × {rows:,}² ＝ {est:,} 位元組；{have}；"
                  f"上限 {MEMORY_PERCENT}%")
    return err


def auto_golden(name: str, prefer: str, *, window: int | None = None, features=None) -> np.ndarray:
    """自家資料的自動建議（第②關；D-9）：在**最早**一段長度 ≥ 2×建模最少列數、段內每個參數都有變化的乾淨區段內，呼叫
    既有的 ``_auto_select_golden``（穩定優先／長度優先），最少段長＝2×建模最少列數；這段乾淨資料不夠切出兩段時整段
    建議；挑出來的子段若有參數沒有變化（或不夠長），改建議整段乾淨資料（P1-M4 收尾：與建模同一條件，不建議一定會被
    擋下的段）。回傳 bool mask。沒有符合的區段 → ValueError（白話，請改用自選連續區間或匯入更長的資料）。
    TF-2：features＝第①關勾選的參數（None＝全部），「段內每個參數都有變化」只看這些；退化警告只在最後採用的不是整段
    乾淨資料時轉發（§3.4(3)）。
    A4b：變點計算本身失敗（記憶體不足等）拋 ``AutoSuggestFailed``（白話＋指路，原文在 ``detail``）；算得出來時結果不變。
    H7b：變點計算開始前依筆數估算記憶體（約 20×筆數² 位元組），超過這台電腦實體記憶體的 60% 就不算、拋
    ``AutoSuggestFailed``（``detail`` 寫估算）；算得動時結果逐位不變。"""
    from ..adapters.dataframe import _auto_select_golden
    if prefer not in ("stable", "long"):
        raise ValueError(f"未知的自動選段方式 {prefer!r}（stable｜long）")
    rec = _resolve(name)[0]
    ds, _gt = build(name)
    fr = ds.frame
    cols = [c for c in rec["mapping"]["features"] if not features or c in features]
    w = int(window or DEFAULT.drift_window)
    need = 2 * minimum_rows(w, len(cols))
    cadence = float(rec["mapping"]["sample_seconds"])
    x_all = fr[cols].to_numpy(dtype=float)
    long_runs = [(s, e) for s, e in clean_runs(fr, cols, cadence) if e - s >= need]
    run = next(((s, e) for s, e in long_runs if _varies(x_all[s:e])), None)
    if run is None:
        raise ValueError(f"沒有夠長的乾淨資料可以自動建議：需要一段連續 {need:,} 筆以上（每段 {w} 筆、{len(cols)} 個參數，"
                         "前後各半）、同一產品與生產段、穩態、取樣不中斷、沒有無效值、段內每個參數都有變化的資料。"
                         "請改用「自選連續區間」，或匯入更長的資料。" + _flat_hint(fr, cols, x_all, long_runs))
    s, e = run
    mask: np.ndarray = np.zeros(len(fr), dtype=bool)
    if e - s < 2 * need:  # 這段乾淨資料切不出兩段夠長的區間：整段建議（不再細分，也不發「結果不可信」的退化警告）
        mask[s:e] = True
        return mask
    big = _memory_too_small(e - s)  # H7b：開始算之前估算；算不動 → 不配置任何大陣列，白話＋指路（算得動時以下照舊）
    if big is not None:
        raise _auto_refused(fr, s, e, *big)
    x = fr.iloc[s:e][cols].to_numpy(dtype=float)
    labels = fr[GRADE_LABEL].iloc[s:e].to_numpy()
    # 退化警告先收下，看最後採用哪一段再決定要不要轉發（TF-2 (a)）；結果一律落在這段乾淨資料內、長度 ≥ need
    try:  # A4b N1：變點計算本身失敗（大段資料記憶體不足等）→ 白話＋指路；算得出來時結果一筆不變
        with warnings.catch_warnings(record=True) as caught:  # TF-2 (a)：先收下，看最後採用哪一段再決定要不要轉發
            warnings.simplefilter("always")
            mask[s:e] = np.asarray(_auto_select_golden(x, config=DEFAULT, min_frac=(need + 0.5) / (e - s), stacklevel=3,
                                                       prefer=prefer, labels=labels), dtype=bool)
    except Exception as exc:  # noqa: BLE001 - 原文放 AutoSuggestFailed.detail，不吞掉
        raise _auto_failed(fr, s, e, exc) from exc
    if int(mask.sum()) < need or not _varies(x_all[mask]):  # 挑出來的子段會被基準段規則擋下：改建議整段（整段符合）
        mask[:] = False
        mask[s:e] = True
    if not mask[s:e].all():  # TF-2 (a)：最後採用的不是整段乾淨資料 → 退化警告照原樣轉發（字面不動，畫面照實顯示）
        for c in caught:
            warnings.warn(c.message, stacklevel=2)
    return mask


def selection_span(name: str, start: int, end: int) -> dict | None:
    """第②關讀數與模型資訊的期間（TF-2 (c)）：第 start～end 列（不含 end；與精靈拉桿同一套列號）的第一筆與最後一筆
    資料時間（UTC ISO 字串）與依出現順序的產品。範圍空或超出這個機台的資料 → None（不猜）。只讀快取的整份資料
    （``_resolve``），不另讀檔（Rule 6）。"""
    _rec, _machine, part = _resolve(name)
    s, e = int(start), int(end)
    if not 0 <= s < e <= len(part):
        return None
    ts = part["timestamp"]
    return {"rows": [s, e], "start": ts.iloc[s].isoformat(), "end": ts.iloc[e - 1].isoformat(),
            "products": list(dict.fromkeys(str(g) for g in part["grade_label"].iloc[s:e]))}
