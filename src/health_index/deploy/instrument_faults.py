"""儀表例外與故障紀錄（GAP-R1.1.1.2-b1，A8）：``DATA_DIR/instrument_faults.json``。

b1 只有一種紀錄：「不檢查卡值」的例外（``stuck_exempt``）——儀電確認某條線的某支儀表本來就會長時間停在同一個值
（例如設定值、全開的閥）時標記，這條線之後的評分不對這一欄做逐支卡值檢查（整列的「資料來源凍結」照常判斷）。不限時間，
直到解除。b2 才開放「已宣告故障」（``known_fault``）；b1 寫不出、也讀不懂它（讀到＝不認得，當成損壞，不無聲忽略）。

存放規則（比照 ``policy.py``，設計 §3.3-5）：
- 檔案不存在＝沒有紀錄；讀取不建檔。
- 讀不出來、版本不認得、欄位不合法＝**損壞**：拋 ``FaultsUnreadable``（訊息含路徑），不當成沒有紀錄（P0-3：那等於
  無聲取消所有例外），也不允許寫入（避免蓋掉原紀錄）。
- 每筆紀錄帶線的身分（代號＋建立時間，``policy.same_line``）：刪掉重建同代號的線看不到舊線的紀錄。
- 只允許「新增」與「解除」（解除只填 ``until_ts``、``resolved_by``、``resolved_at``、``resolve_reason``）；不能刪、
  不能改。寫入前呼叫端先 ``storage.require_writable(ctx, "registry_write")``；這裡在 ``file_lock`` 內讀改寫＋原子寫入。

確定性、無 LLM（Rule 5）。不碰任何偵測數學。
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from . import policy
from .filelock import file_lock
from .runner import atomic_json_write

FILE = "instrument_faults.json"
SCHEMA_VERSION = 1
KIND_EXEMPT = "stuck_exempt"
KINDS = (KIND_EXEMPT,)  # b1 只認得這一種；b2 加 "known_fault"
_RESOLVE_KEYS = ("resolved_by", "resolved_at", "resolve_reason")


class FaultsUnreadable(ValueError):
    """宣告檔損壞：不當成沒有紀錄、不允許寫入；訊息即畫面第一層文字（含路徑）。"""


def path(data_dir: Any) -> Path:
    return Path(data_dir) / FILE


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _unreadable(p: Path, detail: str) -> FaultsUnreadable:
    return FaultsUnreadable(f"儀表例外與故障紀錄 {p} 讀不到（{detail}）")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check(p: Path, doc: Any) -> None:
    if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION:
        raise _unreadable(p, "格式或版本不符")
    records = doc.get("records")
    if not isinstance(records, list):
        raise _unreadable(p, "格式不符")
    seen: set[str] = set()
    open_keys: set[tuple[str, str, str, str]] = set()
    for i, r in enumerate(records, start=1):
        where = f"第 {i} 筆紀錄"
        if not isinstance(r, dict) or not _text(r.get("id")):
            raise _unreadable(p, f"{where}格式不符")
        if r["id"] in seen:
            raise _unreadable(p, f"{where}的編號重複")
        seen.add(r["id"])
        if r.get("kind") not in KINDS:
            raise _unreadable(p, f"{where}的種類「{r.get('kind')}」這一版不認得（可能是較新版本寫的）")
        line = r.get("line")
        if not isinstance(line, dict) or not _text(line.get("id")) or not _text(line.get("created_at")):
            raise _unreadable(p, f"{where}缺少產線代號或建立時間")
        for key in ("column", "declared_by", "declared_at", "reason"):
            if not _text(r.get(key)):
                raise _unreadable(p, f"{where}缺少 {key}")
        if r.get("from_ts") is not None or r.get("until_ts") is not None:  # 例外不限時間（b2 的故障才有資料時間）
            raise _unreadable(p, f"{where}的生效時間不合法")
        filled = [r.get(k) is not None for k in _RESOLVE_KEYS]
        if any(filled) and not all(_text(r.get(k)) for k in _RESOLVE_KEYS):
            raise _unreadable(p, f"{where}的解除欄位不完整")
        if not any(filled):
            ident = (str(line["id"]), str(line["created_at"]), str(r["kind"]), str(r["column"]))
            if ident in open_keys:
                raise _unreadable(p, f"{where}與另一筆未解除的紀錄重複")
            open_keys.add(ident)


def read(data_dir: Any) -> dict:
    """``{"schema_version": 1, "records": [...]}``（純讀，不建檔）；檔案不存在 → 空清單；損壞拋 ``FaultsUnreadable``。"""
    p = path(data_dir)
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {"schema_version": SCHEMA_VERSION, "records": []}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise _unreadable(p, str(exc)) from exc
    _check(p, doc)
    return doc


def _mine(r: dict, line: dict | None) -> bool:
    return policy.same_line(r.get("line"), line)


def for_line(doc: dict, line: dict | None) -> list[dict]:
    """這條線（代號＋建立時間）的全部紀錄（含已解除），新的在上（產線頁的表格）。"""
    rows = [r for r in doc.get("records") or [] if _mine(r, line)]
    return sorted(rows, key=lambda r: (str(r.get("declared_at")), str(r.get("id"))), reverse=True)


def active_exempt(doc: dict, line: dict | None) -> list[dict]:
    """這條線未解除的「不檢查卡值」例外，依欄名排序。"""
    rows = [r for r in doc.get("records") or [] if _mine(r, line) and r.get("kind") == KIND_EXEMPT
            and r.get("resolved_at") is None]
    return sorted(rows, key=lambda r: str(r["column"]))


def resolved_exempt(doc: dict, line: dict | None) -> list[dict]:
    """這條線已解除的「不檢查卡值」例外（自動監控寫「恢復檢查卡值（人：理由）」用）。"""
    return [r for r in doc.get("records") or [] if _mine(r, line) and r.get("kind") == KIND_EXEMPT
            and r.get("resolved_at") is not None]


def since_text(r: dict) -> str:
    """「{人} {日期} 起」（日期＝標記當下的電腦時間，YYYY-MM-DD）。"""
    return f"{r.get('declared_by')} {str(r.get('declared_at') or '')[:10]} 起"


def _who(by: Any, reason: Any) -> tuple[str, str]:
    by, reason = str(by or "").strip(), str(reason or "").strip()
    if not by:
        raise ValueError("請填寫姓名／工號（標記會讓這支儀表卡住時不被發現，要留下是誰做的）。")
    if not reason:
        raise ValueError("請填寫理由（例如：儀電確認閥門本來就全開）。")
    return by, reason


def _line_ok(line: dict | None) -> dict:
    ref = policy.line_ref(line) if line else None
    if not ref or not ref.get("created_at"):
        raise ValueError("這條線的登錄紀錄缺少建立時間，無法安全記錄是哪一條線，不能標記。")
    return ref


def add(data_dir: Any, line: dict | None, column: Any, *, kind: str = KIND_EXEMPT, by: Any, reason: Any,
        at: str | None = None) -> dict:
    """新增一筆「不檢查卡值」例外（不限時間）。拒絕時拋 ``ValueError``（損壞拋 ``FaultsUnreadable``），檔案不變。"""
    if kind != KIND_EXEMPT:
        raise ValueError("這一版只能標「不檢查卡值」。")
    by, reason = _who(by, reason)
    col = str(column or "").strip()
    if not col:
        raise ValueError("請先選儀表。")
    ref = _line_ok(line)
    p = path(data_dir)
    with file_lock(str(p)):
        doc = read(data_dir)
        for r in active_exempt(doc, ref):
            if r["column"] == col:
                raise ValueError(f"{col} 已經標了不檢查卡值（{since_text(r)}）。")
        rec = {"id": f"if-{uuid4().hex}", "kind": KIND_EXEMPT,
               "line": {"id": ref["id"], "created_at": ref["created_at"], "display_name": ref.get("display_name")},
               "column": col, "from_ts": None, "naive": False, "declared_by": by, "declared_at": at or _now(),
               "reason": reason, "until_ts": None, "resolved_by": None, "resolved_at": None, "resolve_reason": None}
        new = {"schema_version": SCHEMA_VERSION, "records": list(doc.get("records") or []) + [rec]}
        atomic_json_write(new, str(p))
    return rec


def resolve(data_dir: Any, record_id: Any, *, line: dict | None, by: Any, reason: Any, at: str | None = None) -> dict:
    """解除一筆例外（只填解除欄位，其他欄位不動）。找不到、已解除、不屬於這條線 → ``ValueError``，檔案不變。"""
    by, reason = _who(by, reason)
    ref = _line_ok(line)
    p = path(data_dir)
    with file_lock(str(p)):
        doc = read(data_dir)
        records = [dict(r) for r in doc.get("records") or []]
        hit = next((r for r in records if r.get("id") == record_id), None)
        if hit is None or hit.get("resolved_at") is not None or not _mine(hit, ref):
            raise ValueError("這筆例外找不到或已經解除，請重新整理。")
        hit.update(until_ts=None, resolved_by=by, resolved_at=at or _now(), resolve_reason=reason)
        atomic_json_write({"schema_version": SCHEMA_VERSION, "records": records}, str(p))
    return hit
