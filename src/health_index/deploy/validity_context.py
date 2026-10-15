"""卡值檢查的評分設定（會讀檔；由呼叫端在評分前算好，傳進評分函式的 ``validity=``，評分函式本身保持「輸入相同 →
結果相同」，P3-7 的快取鍵自然包含它）。A8（b1）起讀 ``instrument_faults.json``：這條線未解除的「不檢查卡值」例外；
faults（b2）仍一律 []。"""
from __future__ import annotations

from typing import Any

from . import instrument_faults, policy, validity


def _brief(r: dict, *, resolved: bool = False) -> dict:
    if resolved:
        return {"id": r["id"], "column": r["column"], "by": r.get("resolved_by"), "at": r.get("resolved_at"),
                "reason": r.get("resolve_reason")}
    return {"id": r["id"], "column": r["column"], "by": r.get("declared_by"), "at": r.get("declared_at"),
            "reason": r.get("reason")}


def context(data_dir: Any, line: dict | None = None, *, pstate: dict | None = None) -> dict:
    """data_dir 與 pstate 都沒有（沒有工作區的舊路徑）→ validity.default_context()。pstate 給了就不再讀判斷規則（自動
    監控、首頁已讀過一次）。判斷規則讀不到 → PolicyUnreadable 往外丟（呼叫端照既有規則處理，不改用預設值）。

    A8（b1）：data_dir 給了就讀宣告檔——``exempt``＝這條線（``policy.same_line``）未解除的例外的資料欄；另回
    ``exempt_records``（說明句用：id、欄、人、時間、理由）與 ``exempt_resolved``（已解除的，自動監控寫「恢復檢查卡值
    （人：理由）」用）。line 是 None（不知道是哪一條線）→ 沒有例外。宣告檔損壞 → ``FaultsUnreadable`` 往外丟（不當成沒有
    例外：那等於無聲把例外取消，反過來的錯也一樣）。"""
    if data_dir is None and pstate is None:
        return validity.default_context()
    state = pstate if pstate is not None else policy.read(data_dir)
    m = float(state["values"]["stuck_multiplier"]["value"])
    active: list[dict] = []
    resolved: list[dict] = []
    if data_dir is not None:
        doc = instrument_faults.read(data_dir)
        active = instrument_faults.active_exempt(doc, line)
        resolved = instrument_faults.resolved_exempt(doc, line)
    return {"rule": validity.RULE, "multiplier": m, "exempt": [r["column"] for r in active], "faults": [],
            "exempt_records": [_brief(r) for r in active],
            "exempt_resolved": [_brief(r, resolved=True) for r in resolved]}
