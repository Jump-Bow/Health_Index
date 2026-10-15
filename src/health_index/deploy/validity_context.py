"""卡值檢查的評分設定（會讀檔；由呼叫端在評分前算好，傳進評分函式的 ``validity=``，評分函式本身保持「輸入相同 →
結果相同」，P3-7 的快取鍵自然包含它）。a 批 exempt、faults 一律 []（A8 b1、b2 才讀 instrument_faults.json）。"""
from __future__ import annotations

from typing import Any

from . import policy, validity


def context(data_dir: Any, line: dict | None = None, *, pstate: dict | None = None) -> dict:
    """data_dir 與 pstate 都沒有（沒有工作區的舊路徑）→ validity.default_context()。pstate 給了就不再讀檔（自動監控、
    首頁已讀過一次）。判斷規則讀不到 → PolicyUnreadable 往外丟（呼叫端照既有規則處理，不改用預設值）。line 給 b1 用。"""
    if data_dir is None and pstate is None:
        return validity.default_context()
    state = pstate if pstate is not None else policy.read(data_dir)
    m = float(state["values"]["stuck_multiplier"]["value"])
    return {"rule": validity.RULE, "multiplier": m, "exempt": [], "faults": []}
