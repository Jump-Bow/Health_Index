"""P1/P2 告警事件閉環：偵測 → 認領(ack) → 關閉(處置) 的事件日誌 + MTTR/統計。

供**現場工程師**（告警清單 / ACK / 處置留痕）與**生產處長**（事件閉環 / MTTR / 稽核軌跡）。
檔案持久化（JSON），確定性、無 LLM（Rule 5）。事件時間 runtime 取真實時間；測試可注入 ``now`` 確定性驗證。

防重複卡榫（類比昂貴 API 防重）：同一 product 同時最多一個 **open/ack** 事件——偵測器持續告警時
``open_incident`` 回既有未結事件、不重複開案，直到關閉才會再開新案（一次告警事件＝一段 episode）。

P1-3（2026-10，監控設計批次 1）：
- **並發**：每個公開方法的整段讀改寫都在 ``filelock.file_lock(self.path)`` 內（可重入；讀也鎖，Windows 上另一個
  程式開著檔時 ``os.replace`` 會失敗）。``_load``／``_save``／``_update``／``_next_id`` 是內部函式，假設已持鎖。
  純讀而檔案不存在時不拿鎖（不建資料夾、不建鎖檔；storage 的檢查是純讀）。
- **人的動作**：open→ack（認領；ack→ack 換人認領）、open／ack→closed（關案，記 ``closed_by``，**不再改 ack_by**）、
  closed→open（重開，必填姓名與理由；清掉關案欄位，舊值留在歷程）。每次人的動作 ``status_rev`` +1、``history`` 加一筆；
  帶 ``expected_status_rev`` 與目前不符 → ``IncidentChanged``（不寫）。``None`` 只給系統動作（刪除產線強制關案）。
  系統更新（併證據）不改 ``status_rev``，不會擋住人的操作。
- **新欄位全部有預設值**：3470448 以前的舊 incidents.json 照讀、不遷移；第一次寫入時整檔重寫，沒動到的舊案原樣保留。
  舊 ``close()`` 會把關案人寫進 ``ack_by``，舊案關案人一律顯示 ``LEGACY_CLOSER_NOTE``。
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .episodes import evidence_id_of, to_utc
from .filelock import file_lock
from .policy import same_line
from .runner import atomic_json_write

OPEN, ACK, CLOSED = "open", "ack", "closed"
_ACTIVE = (OPEN, ACK)
SYSTEM_ACTOR = "系統"
LEGACY_CLOSER_NOTE = "（舊紀錄未記錄關案人；當時的負責人可能就是關案人）"
_ACTION_ZH = {"system_open": "開案", "ack": "認領", "close": "關案", "reopen": "重開",
              "system_merge": "併入新證據", "severity_up": "更新嚴重度與主因"}
_HUMAN_ACTIONS = ("ack", "close", "reopen")
_SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
SEVERITY_ZH = {"critical": "高", "warning": "中", "info": "提示"}  # 待辦卡片與歷程共用
_EPISODE_WORK_FIELDS = ("worst", "alarms", "evidence_ids", "y_evidence")  # incident_episodes 的工作欄位，不存進待辦
REASON_ZH = {"real": "完成處置", "false_alarm": "確認誤報", "ignore": "已知情境，註記忽略", "process_deleted": "產線已刪除"}


@dataclass
class Incident:
    """單一告警事件（偵測→處置 的生命週期）。"""

    id: str
    product: str
    detected_at: str          # 資料時間：最嚴重窗的資料時間戳（可能 naive，如真實 PIMS/歷史資料）
    window: list              # [start, end] 樣本索引
    health: float
    confidence: float
    top_cause: str            # RBC 首位肇因變數
    severity: str             # info / warning / critical
    kind: str = "process"     # 增量8：process（X 側製程異常）/ quality（Y 側品質飄移）——分流防重複、分開閉環
    status: str = OPEN
    opened_at: str | None = None  # 真實牆鐘：本案在系統開立的時刻（與 detected_at 的資料時間分離，MTTR 用此）
    ack_by: str | None = None
    ack_at: str | None = None
    closed_at: str | None = None
    close_note: str | None = None
    close_reason: str | None = None  # real（真實處置）/ false_alarm（誤報）/ ignore（已知狀況忽略）
    mttr_sec: float | None = None  # 關閉時 = closed_at − opened_at（真實處置歷時，秒）
    n_layers_consistent: int = 0  # 紅隊 A19：L1/L2/L4 同時異常層數（多層一致＝可信告警，納 severity 與事件卡顯示）
    model_version: str | None = None
    evidence_id: str | None = None
    evidence_ids: list[str] = field(default_factory=list)
    # ---- P1-3／監控設計 §7.6（B 原稿 §3.3）：以下全部有預設值，舊案缺欄照讀 ----
    status_rev: int = 0                 # 只有人的動作（認領／關案／重開）才 +1；系統併證據不動
    closed_by: str | None = None        # 關案人（舊案沒有：顯示 LEGACY_CLOSER_NOTE）
    reopen_count: int = 0
    history: list[dict] = field(default_factory=list)  # {at, by, action, from, to, note, reason, status_rev, ...}
    closed_last_seen_ts: str | None = None  # 關案當下期間的最後超標資料時間（批次 2 的 after_close 只算晚於它的證據）
    closed_data_until_ts: str | None = None  # 關案當下已評到的資料時間（各證據 data_until_ts 的最大值；after_close 基準）
    closed_data_until_row: int | None = None  # 同上，沒有時間戳的資料用列號
    line: dict | None = None            # 線身分 {id, created_at, display_name}（批次 2 起寫入）
    source_mode: str | None = None      # stream | static | workspace
    data_product: str | None = None
    episode: dict | None = None         # {start_ts, confirmed_ts, last_seen_ts, cleared_ts, end_reason, ...}
    signal: str | None = None           # active | cleared | ended（訊號生命週期，不等於人的處理狀態）
    direction: dict | None = None
    top_contributors: list = field(default_factory=list)
    late_detection_s: float | None = None
    evidence: list[dict] = field(default_factory=list)
    after_close: dict = field(default_factory=lambda: {"count": 0, "last_ts": None})
    related: list[str] = field(default_factory=list)
    title_prefix: str | None = None
    stop_gap: dict | None = None        # {minutes, source, policy_version}：開案時用的停機門檻（可追溯）
    backfill: bool = False              # 自動監控第一次接手時補評歷史資料開出的案（使用者裁決 Q-M2：照開、每件標示）
    reentry: dict | None = None  # P1-6 B：換線回來加註（開案時寫一次，之後不改；只存代碼，中文由 reentry.episode_note_text 產生）


def severity_of(health: float, confidence: float, n_layers_consistent: int = 0) -> str:
    """由健康度 + 可信度 + **層一致數**定嚴重度（確定性規則；紅隊 A19）。

    層一致數＝L1/L2/L4 同時異常的層數——多個獨立偵測器一致＝corroborated（可信、該優先處理），單層＝
    可能雜訊。規則：低可信(外推)→warning（存疑不升級）；health 很低(<0.45)→critical；**borderline
    (0.45≤health<0.6)：≥2 層一致才升 critical（可信告警），單層則 warning（存疑/邊緣）**——與 window_detail
    verdict 同邏輯，修正原「不看層一致→停車優先序失真」。

    向後相容：``n_layers_consistent`` 預設 0（呼叫端未提供）→ borderline 維持 warning，既有行為不變。
    """
    if confidence < 0.6:
        return "warning"        # 存疑（外推）→ 不升到 critical，避免假警拉高層級
    if health < 0.45:
        return "critical"
    if health < 0.6:
        return "critical" if n_layers_consistent >= 2 else "warning"  # A19：多層一致＝可信告警才升 critical
    return "info"


def _iso(now: str | None) -> str:
    return now if now is not None else datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_aware(s: str) -> datetime:
    """解析 ISO 時間；**naive 視為本機時區**轉為 aware → 避免 aware−naive 相減 TypeError（紅隊 blocker）。

    真實資料集（CCPP/TEP/Steel、未來 PIMS）的資料時間戳常為 naive，而 closed_at 走 ``_iso`` 為 aware；
    兩者直接相減會炸並被前端 except 靜默吞掉，使事件永遠關不掉。此處統一轉 aware 再相減。
    """
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo is not None else dt.astimezone()


def _actor(by) -> str:
    name = str(by or "").strip()
    if not name:
        raise ValueError("請先填寫姓名／工號，再操作待辦。")
    return name


def _short_time(at) -> str:
    """歷程時間的短寫法（月/日 時:分）；讀不懂就原樣。"""
    try:
        return datetime.fromisoformat(str(at)).strftime("%m/%d %H:%M")
    except (TypeError, ValueError):
        return str(at)


def _tz_label(at) -> str:
    """黃框訊息的時區標示（與處理歷程面板一致，不讓兩處看起來差 8 小時）：+08:00 寫「台灣時間」，其他寫 UTC±hh:mm。"""
    try:
        off = datetime.fromisoformat(str(at)).utcoffset()
    except (TypeError, ValueError):
        return "時區未記錄"
    if off is None:
        return "時區未記錄"
    minutes = int(off.total_seconds() // 60)
    if minutes == 480:
        return "台灣時間"
    sign = "+" if minutes >= 0 else "-"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def closed_by_text(item: dict) -> str | None:
    """畫面與匯出用的關案人：有 ``closed_by`` 就用它；舊紀錄（已關案卻沒記關案人）→ ``LEGACY_CLOSER_NOTE``；未關案 → None。

    舊 ``close()`` 會把關案人寫進 ``ack_by``，所以不能把 ack_by 當成關案人（也不能當成認領人）蒙混過去。"""
    if item.get("closed_by"):
        return str(item["closed_by"])
    if item.get("status") == CLOSED or item.get("closed_at"):
        return LEGACY_CLOSER_NOTE
    return None


def _system_detail(h: dict, data_when: Callable[[str], str | None]) -> str:
    """系統歷程的白話細節（P1-M3，批次 2 留下的 (c)）：嚴重度從哪一級到哪一級、主因從什麼換成什麼、用哪個模型、
    哪段資料時間；併入新證據寫資料時間範圍與關案後仍異常的段數。舊紀錄缺欄位時只寫有的部分。"""
    parts = []
    model = h.get("model_label") or h.get("model_version")
    if h.get("action") == "severity_up":
        a, b = str(h.get("from_severity") or ""), str(h.get("to_severity") or "")
        if a or b:
            parts.append(f"嚴重度 {SEVERITY_ZH.get(a, a or '未記錄')} → {SEVERITY_ZH.get(b, b or '未記錄')}")
        if h.get("from_cause") != h.get("to_cause") and (h.get("from_cause") or h.get("to_cause")):
            parts.append(f"主因 {h.get('from_cause') or '未記錄'} → {h.get('to_cause') or '未記錄'}")
        if h.get("window_ts"):
            parts.append(f"最嚴重時段（資料時間）{data_when(h['window_ts']) or h['window_ts']}")
    elif h.get("action") == "system_merge":
        lo, hi = h.get("data_from"), h.get("data_to")
        if lo or hi:
            parts.append(f"資料時間 {(data_when(str(lo)) if lo else None) or '未記錄'} 至 "
                         f"{(data_when(str(hi)) if hi else None) or '未記錄'}")
        if h.get("after_close_count"):
            parts.append(f"關案後的資料仍有 {h['after_close_count']} 段異常")
    if model and h.get("action") in ("severity_up", "system_merge", "system_open"):
        parts.append(f"模型 {model}")
    return "，".join(parts)


def history_lines(item: dict, *, when: Callable[[str], str | None] | None = None,
                  data_when: Callable[[str], str | None] | None = None) -> list[str]:
    """處理歷程白話（舊→新）：「時間　誰　動作（原因）：細節；說明」。``when`` 可換成畫面的時間格式；``data_when``
    是資料時間（沒有時差的資料要標「資料未標時區」，見 workbench）的格式，預設同 ``when``。"""
    out = []
    data_when = data_when or when or (lambda v: v)
    for h in item.get("history") or []:
        at = str(h.get("at") or "")
        verb = _ACTION_ZH.get(h.get("action"), str(h.get("action")))
        reason = REASON_ZH.get(h.get("reason"), h.get("reason")) if h.get("action") == "close" else None
        text = f"{(when(at) if when else at) or at}　{h.get('by') or '未記錄'}　{verb}"
        text += f"（{reason}）" if reason else ""
        detail = _system_detail(h, data_when) if h.get("by") == SYSTEM_ACTOR else ""
        notes = "；".join(x for x in (detail, h.get("note")) if x)
        text += f"：{notes}" if notes else ""
        out.append(text)
    return out


# ---------------- 持續異常期間的比對（P1-2，監控設計 §7.2；upsert_episode 用） ----------------

def _safe_utc(value):
    """``episodes.to_utc``；存檔裡讀不懂的時間當作沒有（不讓一筆壞舊案擋住其他線開案）。"""
    try:
        return to_utc(value)
    except (TypeError, ValueError):
        return None


def _iso_or_none(dt) -> str | None:
    return None if dt is None else dt.isoformat()


def _span(ep: dict | None) -> tuple | None:
    """期間的資料範圍：有時間戳 → ``("ts", UTC 開始, UTC 最後超標)``；沒有時間戳的資料 → ``("row", 開始列, 最後列)``。"""
    if not isinstance(ep, dict):
        return None
    lo, hi = _safe_utc(ep.get("start_ts")), _safe_utc(ep.get("last_seen_ts"))
    if lo is not None and hi is not None:
        return ("ts", lo, hi)
    if ep.get("start_row") is not None and ep.get("last_seen_row") is not None:
        return ("row", int(ep["start_row"]), int(ep["last_seen_row"]))
    return None


def _same_line_or_legacy(it: dict, line: dict) -> bool:
    """同一條線：都有建立時間 → ``policy.same_line``；舊案沒有 ``line`` → 代號相同且開案時間不早於這條線的建立時間
    （刪掉重建同代號的線不會接到舊線的案）；呼叫端不知道建立時間（未綁產線）→ 只比代號（既有行為）。"""
    if str(it.get("product")) != str(line.get("id")):
        return False
    created = line.get("created_at")
    if not created:
        return True
    it_line = it.get("line")
    if isinstance(it_line, dict) and it_line.get("created_at"):
        return same_line(it_line, line)
    opened, base = _safe_utc(it.get("opened_at") or it.get("detected_at")), _safe_utc(created)
    return opened is not None and base is not None and opened >= base


def _overlaps(it: dict, span: tuple) -> bool:
    """資料期間有交集；舊案沒有期間 → 它的 ``detected_at``（最嚴重窗的資料時間）落在新期間內（時區先統一，§7.1）；
    沒有時間戳的資料改看它的窗列號。"""
    other = _span(it.get("episode"))
    if other is not None:
        return other[0] == span[0] and other[1] <= span[2] and span[1] <= other[2]
    if span[0] == "ts":
        t = _safe_utc(it.get("detected_at"))
        return t is not None and span[1] <= t <= span[2]
    w = it.get("window") or []
    return len(w) == 2 and span[1] <= int(w[0]) < span[2]


def episode_overlaps(it: dict, line: dict, kind: str, episode: dict) -> bool:
    """``upsert_episode`` 的候選條件（同一條線、同一種類、資料期間有交集；P1-6 A3 抽成獨立函式，行為不變）：
    換線回來表格的「待辦」欄用同一個判斷找對應的待辦，與自動監控併案的那一件一致（設計 §5.1）。
    episode＝``episodes.incident_episodes`` 形狀的期間（``start_ts``／``last_seen_ts``，沒有時間戳時 ``*_row``）；
    兩者都沒有 → False。"""
    span = _span(episode)
    return (span is not None and it.get("kind", "process") == kind and _same_line_or_legacy(it, line)
            and _overlaps(it, span))


def first_overlapping(items: list[dict], *, line: dict, kind: str, episode: dict) -> dict | None:
    """符合 ``episode_overlaps`` 的待辦中最早那件（``upsert_episode`` 多件符合時併入的那件）；沒有 → None。"""
    cands = [it for it in items if episode_overlaps(it, line, kind, episode)]
    return min(cands, key=_id_order) if cands else None


def _union_episode(old: dict, new: dict) -> dict:
    """期間取聯集：較早的開始與確認、較晚的最後超標（含其解除／結束狀態）。範圍型態不同（舊的沒時間）→ 用新的。"""
    so, sn = _span(old), _span(new)
    if so is None or sn is None or so[0] != sn[0]:
        return dict(new)
    out = dict(old)
    if sn[1] < so[1]:
        out.update({k: new.get(k) for k in ("start_ts", "start_row", "segment_start_ts", "data_product")})
    co = _safe_utc(old.get("confirmed_ts")) if so[0] == "ts" else old.get("confirmed_row")
    cn = _safe_utc(new.get("confirmed_ts")) if sn[0] == "ts" else new.get("confirmed_row")
    if cn is not None and (co is None or cn < co):
        out.update(confirmed_ts=new.get("confirmed_ts"), confirmed_row=new.get("confirmed_row"))
    if sn[2] >= so[2]:
        out.update({k: new.get(k) for k in ("last_seen_ts", "last_seen_row", "cleared_ts", "cleared_row",
                                            "end_reason", "signal")})
    for k in ("n_alarm_windows", "interrupted_windows"):
        out[k] = max(int(old.get(k) or 0), int(new.get(k) or 0))
    if old.get("naive_time") or new.get("naive_time"):  # 沒有時差的資料：畫面照原寫法標「資料未標時區」
        out["naive_time"] = True
    return out


def _data_until(evidence: list | None) -> tuple[str | None, int | None]:
    """各證據「已評到的資料時間／列號」（``data_until_ts``／``data_until_row``）的最大值；舊證據沒有 → None。"""
    times = [t for t in (_safe_utc(e.get("data_until_ts")) for e in evidence or []) if t is not None]
    rows = [int(e["data_until_row"]) for e in evidence or [] if e.get("data_until_row") is not None]
    return _iso_or_none(max(times) if times else None), (max(rows) if rows else None)


def _after_close(rec: dict, old_ep: dict | None, episode: dict, mode: str, others: tuple = ()) -> bool:
    """已關案：只有**關案之後才出現的新證據**才算關案後仍異常（§7.2；驗證者反例後修訂）。

    基準＝``closed_last_seen_ts`` 與 ``closed_data_until_ts``（關案當時已評到的資料時間）較晚者：換模型重評同一段
    已評過的歷史（新模型多判一窗、解除得晚一點）不是新證據，不加紅框；只有資料時間晚於基準的超標窗才計入。
    落在其他候選件（``others``，這次一起比對到、記在 ``related`` 的案）期間內的超標窗是那一件的證據，也不計入。
    舊案關案時兩個基準都沒記 → 第一次併入時以這件案原本期間的最後超標時間、**以及這次證據已評到的資料**
    （``closed_data_until_ts／row``）建立基準，這次不計入；之後換模型重評同一份資料也不計入。``count`` 取
    「這次證據裡晚於基準的超標窗數」與舊值較大者（同一份資料重看不會重複加總）。回傳是否增加。"""
    ac = {"count": 0, "last_ts": None, **(rec.get("after_close") or {})}
    alarms = episode.get("alarms") or []
    spans = [o for o in others if o is not None and o[0] == mode]

    def elsewhere(v) -> bool:
        return any(o[1] <= v <= o[2] for o in spans)
    if mode == "ts":
        bases = [b for b in (_safe_utc(rec.get("closed_last_seen_ts")), _safe_utc(rec.get("closed_data_until_ts")))
                 if b is not None]
        if not bases:
            rec["closed_last_seen_ts"] = (old_ep or {}).get("last_seen_ts") or episode.get("last_seen_ts")
            rec["closed_data_until_ts"], rec["closed_data_until_row"] = _data_until(rec.get("evidence"))
            rec["after_close"] = ac
            return False
        base = max(bases)
        hits = [(t, a["end_ts"]) for a in alarms
                if (t := _safe_utc(a.get("end_ts"))) is not None and t > base and not elsewhere(t)]
        later = [text for _, text in hits]
        latest = max(hits)[1] if hits else None
    else:  # 沒有時間戳的資料（目前只有測試夾具）：基準記在列號
        base_rows = [int(b) for b in (ac.get("base_row"), rec.get("closed_data_until_row")) if b is not None]
        if not base_rows:
            prev = (old_ep or {}).get("last_seen_row")
            ac["base_row"] = prev if prev is not None else episode.get("last_seen_row")
            rec["closed_data_until_ts"], rec["closed_data_until_row"] = _data_until(rec.get("evidence"))
            rec["after_close"] = ac
            return False
        later = [a["end"] for a in alarms if a.get("end") is not None and int(a["end"]) > max(base_rows)
                 and not elsewhere(int(a["end"]))]
        latest = None
    grew = len(later) > int(ac.get("count") or 0)
    if grew:
        ac["count"] = len(later)
    if latest is not None and (ac.get("last_ts") is None
                               or (_safe_utc(latest) or base) > (_safe_utc(ac["last_ts"]) or base)):
        ac["last_ts"] = latest
    rec["after_close"] = ac
    return grew


def _more_severe(severity: str, health: float, old_severity, old_health) -> bool:
    """嚴重度高者優先、同級時健康度低者優先（嚴重度只升不降）。"""
    old_h = 1.0 if old_health is None else float(old_health)
    return (_SEVERITY_RANK.get(severity, 0), -float(health)) > (_SEVERITY_RANK.get(old_severity, 0), -old_h)


def _id_order(it: dict) -> int:
    try:
        return int(str(it.get("id", "")).split("-")[-1])
    except ValueError:
        return 1 << 30


def _system_entry(rec: dict, action: str, at: str, **extra) -> None:
    """系統歷程（不改 status_rev，不擋人的操作）。"""
    entry = {"at": at, "by": SYSTEM_ACTOR, "action": action, "from": rec.get("status"), "to": rec.get("status"),
             "note": None, "reason": None, "status_rev": int(rec.get("status_rev", 0) or 0), **extra}
    rec["history"] = [*(rec.get("history") or []), entry]


class IncidentsUnreadable(ValueError):
    """事件檔存在但讀不出來（損壞）。2026-10 P0-3：明講並拒絕寫入，不覆寫舊紀錄。``detail``＝讀檔錯誤本身（給 storage 用）。"""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail or message


class IncidentChanged(ValueError):
    """畫面上看到的版本（``status_rev``）已被別人改過：不寫，訊息說明是誰、何時、做了什麼（P1-3：不互相蓋掉）。"""


def _changed_text(rec: dict) -> str:
    last = next((h for h in reversed(rec.get("history") or []) if h.get("action") in _HUMAN_ACTIONS), None)
    if last is None:
        return "這件待辦剛被別人更新（你看到的是舊畫面）。畫面已更新，請確認後再操作。"
    return (f"這件待辦剛被 {last.get('by') or '未記錄'} 於 {_short_time(last.get('at'))}（{_tz_label(last.get('at'))}）"
            f"{_ACTION_ZH[last['action']]}（你看到的是舊畫面）。畫面已更新，請確認後再操作。")


class IncidentStore:
    """JSON 檔事件庫（append/更新）；重啟安全、可稽核；多程式／多執行緒同時寫不會互相蓋掉（P1-3 檔案鎖）。"""

    def __init__(self, path: str):
        self.path = path

    # ---------------- 鎖與內部讀寫（內部函式假設已持鎖） ----------------

    @contextmanager
    def _read_lock(self) -> Iterator[None]:
        """純讀：檔案不存在就不拿鎖（不建資料夾、不建鎖檔）；存在就拿同一把鎖（可重入）。"""
        if not os.path.exists(self.path):
            yield
            return
        with file_lock(self.path):
            yield

    def _read(self) -> list[dict] | None:
        try:
            with open(self.path, encoding="utf-8") as f:
                items = json.load(f)
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise IncidentsUnreadable(f"事件紀錄檔無法讀取（可能損壞），未做任何更動：{self.path}（{exc}）",
                                      str(exc)) from exc
        if not isinstance(items, list):
            raise IncidentsUnreadable(f"事件紀錄檔無法讀取（可能損壞），未做任何更動：{self.path}（內容不是清單）",
                                      "內容不是清單")
        return items

    def _load(self) -> list[dict]:
        items = self._read()
        return [] if items is None else items

    def _save(self, items: list[dict]) -> None:
        atomic_json_write(items, self.path)

    def _next_id(self, items: list[dict]) -> str:
        nums = [int(it["id"].split("-")[-1]) for it in items if str(it.get("id", "")).startswith("INC-")]
        return f"INC-{(max(nums) + 1) if nums else 1:04d}"

    @staticmethod
    def _find(items: list[dict], incident_id: str) -> dict:
        rec = next((it for it in items if it.get("id") == incident_id), None)
        if rec is None:
            raise KeyError(f"找不到事件 {incident_id}")
        return rec

    @staticmethod
    def _check_rev(rec: dict, expected_status_rev: int | None) -> None:
        if expected_status_rev is not None and int(rec.get("status_rev", 0) or 0) != int(expected_status_rev):
            raise IncidentChanged(_changed_text(rec))

    @staticmethod
    def _human(rec: dict, *, action: str, by: str, at: str, to: str, note: str | None = None,
               reason: str | None = None, extra: dict | None = None) -> None:
        """人的動作（含系統代為關案）：status_rev +1、歷程加一筆、狀態改成 ``to``。"""
        rev = int(rec.get("status_rev", 0) or 0) + 1
        entry = {"at": at, "by": by, "action": action, "from": rec.get("status", OPEN), "to": to,
                 "note": note, "reason": reason, "status_rev": rev, **(extra or {})}
        rec["status_rev"] = rev
        rec["history"] = [*(rec.get("history") or []), entry]
        rec["status"] = to

    # ---------------- 讀 ----------------

    def snapshot(self) -> list[dict] | None:
        """加鎖讀全部（給 ``storage.inspect`` 等檢查用）；檔案不存在回 None（與空清單不同），損壞拋 ``IncidentsUnreadable``。"""
        with self._read_lock():
            return self._read()

    def unseen_windows(self, product: str, windows: list[dict], *, kind: str = "process") -> list[dict]:
        seen = set()
        for item in self.list(product=product):
            if item.get("kind", "process") == kind:
                seen.update(item.get("evidence_ids", []))
                if item.get("evidence_id"):
                    seen.add(item["evidence_id"])
        key = "quality_evidence_id" if kind == "quality" else "evidence_id"
        return [window for window in windows if window.get(key, window.get("evidence_id")) not in seen]

    # ---------------- 系統寫入（不改 status_rev） ----------------

    def record_evidence(self, incident_id: str, evidence_ids: list[str]) -> None:
        with file_lock(self.path):
            items = self._load()
            for item in items:
                if item["id"] == incident_id:
                    item["evidence_ids"] = sorted(set(item.get("evidence_ids", [])) | set(evidence_ids))
                    self._save(items)
                    return
        raise KeyError(incident_id)

    def open_incident(
        self, *, product: str, window, health: float, confidence: float, top_cause: str,
        detected_at: str | None = None, opened_at: str | None = None, severity: str | None = None,
        kind: str = "process", n_layers_consistent: int = 0,
        model_version: str | None = None, evidence_id: str | None = None,
    ) -> Incident:
        """開案；同 (product, kind) 已有 active(open/ack) 事件則回該事件（防重複，不開新案）。

        detected_at＝資料時間（最嚴重窗時間戳）；opened_at＝真實開立牆鐘（None→當下），MTTR 用後者算處置歷時。
        kind 分流（增量8）：製程異常(process)與品質飄移(quality)各自一條 episode，不互相壓制——同一製程
        可同時有一個製程事件與一個品質事件。開新案時歷程記一筆 ``system_open``（系統動作，不改 status_rev）。
        """
        with file_lock(self.path):
            items = self._load()
            if evidence_id is not None:
                for it in items:
                    if (it["product"] == product and it.get("kind", "process") == kind
                            and (it.get("evidence_id") == evidence_id or evidence_id in it.get("evidence_ids", []))):
                        return Incident(**it)
            for it in items:
                if it["product"] == product and it.get("kind", "process") == kind and it["status"] in _ACTIVE:
                    if evidence_id is not None:
                        it.setdefault("evidence_ids", []).append(evidence_id)
                        self._save(items)
                    return Incident(**{**{"kind": "process"}, **it})  # 既有未結 episode，沿用（舊檔無 kind→process）
            opened = _iso(opened_at)
            inc = Incident(
                id=self._next_id(items), product=str(product), detected_at=_iso(detected_at),
                window=[int(window[0]), int(window[1])], health=round(float(health), 4),
                confidence=round(float(confidence), 4), top_cause=str(top_cause),
                severity=severity or severity_of(health, confidence, n_layers_consistent), kind=str(kind),
                opened_at=opened, n_layers_consistent=int(n_layers_consistent),
                model_version=model_version, evidence_id=evidence_id,
                evidence_ids=[evidence_id] if evidence_id else [],
                history=[{"at": opened, "by": SYSTEM_ACTOR, "action": "system_open", "from": None, "to": OPEN,
                          "note": None, "reason": None, "status_rev": 0}],
            )
            items.append(asdict(inc))
            self._save(items)
            return inc

    def upsert_episode(
        self, *, line: dict, kind: str, episode: dict, evidence: dict, severity: str, health: float,
        confidence: float, top_cause: str, top_contributors: list, direction: dict | None,
        n_layers_consistent: int, data_product: str | None, source_mode: str, model_version,
        now: str | None = None, display_name: str | None = None, title_prefix: str | None = None,
        stop_gap: dict | None = None, line_alive: Callable[[], bool] | None = None,
        create: bool = True, note: str | None = None, backfill: bool = False, open_note: str | None = None,
        reentry: dict | None = None,
    ) -> tuple[dict, str]:
        """一段持續異常＝一件待辦（P1-2，監控設計 §7.2）；冪等，可重複呼叫。回傳 ``(待辦, 結果)``，結果為
        ``created``／``merged``／``unchanged``／``line_deleted``／``skipped``。

        P1-M3（自動監控）：``create=False``＝只併入、不開新案——換門檻或換模型後重新評分**已判過的資料**時用
        （lifecycle §6.3.1-4「改門檻前已判過的窗維持原判、不回溯開案」、§9.2「暖機資料不重開歷史案件」）；
        沒有可併入的案 → ``skipped``、不寫。``note``＝寫進這次系統歷程的白話說明（例如「本線停機門檻由 30 改為
        120 分鐘」）；``backfill``＝開出的新案標「補評歷史資料」（使用者裁決 Q-M2）。

        - 鎖內先呼叫 ``line_alive()``（重讀登錄、這條線存在且未刪除）；False → ``line_deleted``、不寫。刪除流程先標刪除、
          後強制關案，所以檢查通過之後才被標刪除的案，會被刪除流程關掉（不留未結孤兒案）。
        - 去重鍵＝線身分＋種類＋**資料期間有交集**（不含模型）：換模型重看、同一段資料重播都併入原案，不重開。
          時間先統一成 UTC（§7.1）。多件符合 → 併入最早那件，其餘記在 ``related``（不自動合併人已處理的案）。
        - 併入：``evidence`` 依 ``key`` 更新或新增；期間取聯集、``signal`` 依新期間。**未關案**：新的最嚴重窗更嚴重
          → 更新嚴重度、主因等並記 ``severity_up``。**已關案**：不重開、不改嚴重度與主因（記 ``system_merge``），只有
          資料時間晚於「關案當時已評到的資料時間」（``closed_data_until_ts``；舊案退回 ``closed_last_seen_ts``）、且不在
          其他候選件期間內的超標窗才計入 ``after_close``（見 ``_after_close``）。系統更新不改 ``status_rev``。
        - 內容與上次相同 → ``unchanged``，**不寫檔**。訊號解除不自動關案（``signal="cleared"``，由人確認後結案）。

        ``episode``＝``episodes.incident_episodes`` 的一筆；``evidence``＝這次證據（須有 ``key``，內容要確定性、不含
        牆鐘，否則每次重看都會被當成有變；應帶 ``data_until_ts``／``data_until_row``＝這次已評到的資料，見
        ``episodes.data_until``）。``stop_gap``＝開案時用的停機門檻 ``{minutes, source, policy_version}``。
        ``reentry``＝換線回來加註（``reentry.episode_note``）；只在開新案時寫入，併案不改、不留歷程，不影響去重鍵與冪等
        （設計 §5.3）。
        """
        span = _span(episode)
        if span is None:
            raise ValueError("這段異常沒有資料時間也沒有列號，無法判斷是否為同一件待辦。")
        ident = {"id": str(line["id"]), "created_at": line.get("created_at") or None,
                 "display_name": display_name if display_name is not None else line.get("display_name")}
        stored = {k: v for k, v in episode.items() if k not in _EPISODE_WORK_FIELDS}
        worst = episode.get("worst") or {}
        worst_ts = worst.get("start_ts", worst.get("ts"))
        when = _iso(now)
        label = evidence.get("model_label")
        with file_lock(self.path):
            if line_alive is not None and not line_alive():
                return {}, "line_deleted"
            items = self._load()
            cands = [it for it in items if episode_overlaps(it, ident, kind, episode)]
            if not cands and not create:
                return {}, "skipped"
            if not cands:
                confirmed, opened = _safe_utc(episode.get("confirmed_ts")), _safe_utc(when)
                inc = Incident(
                    id=self._next_id(items), product=str(line["id"]), detected_at=str(worst_ts or when),
                    window=[int(worst["start"]), int(worst["end"])], health=round(float(health), 4),
                    confidence=round(float(confidence), 4), top_cause=str(top_cause), severity=str(severity),
                    kind=str(kind), opened_at=when, n_layers_consistent=int(n_layers_consistent),
                    model_version=model_version, evidence_id=evidence_id_of(worst, kind),
                    evidence_ids=sorted(set(episode.get("evidence_ids") or [])),
                    history=[{"at": when, "by": SYSTEM_ACTOR, "action": "system_open", "from": None, "to": OPEN,
                              "note": open_note if open_note is not None else note, "reason": None, "status_rev": 0,
                              **({"model_label": label} if label else {})}],
                    line=ident, source_mode=source_mode, data_product=data_product, episode=stored,
                    signal=stored.get("signal"), direction=direction, top_contributors=list(top_contributors or []),
                    late_detection_s=(round((opened - confirmed).total_seconds(), 1)
                                      if confirmed is not None and opened is not None else None),
                    evidence=[dict(evidence)], title_prefix=title_prefix, stop_gap=stop_gap, backfill=bool(backfill),
                    reentry=dict(reentry) if reentry else None,
                )
                items.append(asdict(inc))
                self._save(items)
                return asdict(inc), "created"
            rec = min(cands, key=_id_order)
            before = json.dumps(rec, sort_keys=True, ensure_ascii=False, default=str)
            old_ep = rec.get("episode") if isinstance(rec.get("episode"), dict) else None
            evs = list(rec.get("evidence") or [])
            idx = next((i for i, e in enumerate(evs) if e.get("key") == evidence.get("key")), None)
            new_key = idx is None
            if idx is None:
                evs.append(dict(evidence))
            else:
                evs[idx] = dict(evidence)
            rec["evidence"] = evs
            rec["episode"] = _union_episode(old_ep, stored) if old_ep else stored
            rec["signal"] = rec["episode"].get("signal")
            rec["evidence_ids"] = sorted(set(rec.get("evidence_ids") or []) | set(episode.get("evidence_ids") or []))
            others = {str(it["id"]) for it in cands if it is not rec}
            if others:
                rec["related"] = sorted(set(rec.get("related") or []) | others)
            rec["line"] = ident
            grew = False
            if rec.get("status") == CLOSED:
                grew = _after_close(rec, old_ep, episode, span[0],
                                    tuple(_span(it.get("episode")) for it in cands if it is not rec))
            if new_key or grew:
                ac = rec.get("after_close") or {}
                _system_entry(rec, "system_merge", when, evidence_key=evidence.get("key"), model_version=model_version,
                              data_from=stored.get("start_ts"), data_to=stored.get("last_seen_ts"),
                              after_close_count=ac.get("count") if rec.get("status") == CLOSED else None,
                              **({"note": note} if note else {}), **({"model_label": label} if label else {}))
            if rec.get("status") != CLOSED and _more_severe(severity, health, rec.get("severity"), rec.get("health")):
                prev = {"from_severity": rec.get("severity"), "from_health": rec.get("health"),
                        "from_cause": rec.get("top_cause")}
                rec.update(health=round(float(health), 4), confidence=round(float(confidence), 4),
                           severity=str(severity), top_cause=str(top_cause),
                           top_contributors=list(top_contributors or []), direction=direction,
                           n_layers_consistent=int(n_layers_consistent), window=[int(worst["start"]), int(worst["end"])],
                           model_version=model_version, evidence_id=evidence_id_of(worst, kind) or rec.get("evidence_id"))
                if worst_ts:
                    rec["detected_at"] = str(worst_ts)
                _system_entry(rec, "severity_up", when, **prev, to_severity=str(severity),
                              to_health=round(float(health), 4), to_cause=str(top_cause), model_version=model_version,
                              window_ts=_iso_or_none(_safe_utc(worst_ts)), **({"model_label": label} if label else {}))
            if json.dumps(rec, sort_keys=True, ensure_ascii=False, default=str) == before:
                return rec, "unchanged"
            self._save(items)
            return rec, "merged"

    def has_ended_episodes(self, *, line: dict, pairs: list[tuple[str, dict]],
                           evidence_keys: set[str] | None = None) -> list[bool]:
        """每個 ``(種類, 期間)`` 在事件檔裡是否已有待辦、而且已寫成結束的樣子（與 ``upsert_episode`` 同一個去重鍵：
        線身分＋種類＋資料期間有交集；所有重疊的待辦的期間都已結束）。給 ``evidence_keys`` 時，還要至少一件重疊的待辦
        已經有其中一個鍵的證據（主代理，第 3 輪程式審查：事件檔被還原成「只有別的評分方式寫的、已結束的重疊待辦」、
        這條資料流的證據還沒併進來的版本，又換了設定時，只看「都已結束」會讓資料流的證據永遠補不回來）。

        自動監控 stream 模式用：之前的 epoch 已寫好的已結束期間，新 epoch 不再改寫；事件檔被還原成較舊的版本、少了它
        或它還停在「進行中」時，仍照常補回（D-19）。不比對結束位置與超標窗數：新設定重算的期間範圍可能與舊設定不同
        （例如改門檻後那次停機不再算換段），那段是舊設定評的，不該被新設定改寫。"""
        ident = {"id": str(line["id"]), "created_at": line.get("created_at") or None}
        with file_lock(self.path):
            items = [it for it in self._load() if _same_line_or_legacy(it, ident)]
        out = []
        for kind, episode in pairs:
            span = _span(episode)
            hits = [it for it in items if span is not None and it.get("kind", "process") == kind and _overlaps(it, span)]
            done = bool(hits) and all(isinstance(it.get("episode"), dict)
                                      and it["episode"].get("end_reason") is not None for it in hits)
            if done and evidence_keys is not None:
                done = any(e.get("key") in evidence_keys for it in hits for e in (it.get("evidence") or []))
            out.append(done)
        return out

    def _update(self, incident_id: str, **changes) -> Incident:
        """內部：假設已持鎖（不自己取鎖）。"""
        items = self._load()
        for it in items:
            if it["id"] == incident_id:
                it.update(changes)
                self._save(items)
                return Incident(**it)
        raise KeyError(f"找不到事件 {incident_id}")

    # ---------------- 人的動作（status_rev +1、記歷程） ----------------

    def ack(self, incident_id: str, *, by: str, at: str | None = None,
            expected_status_rev: int | None = None) -> Incident:
        """現場工程師認領（open→ack；ack→ack＝換人認領，舊認領人留在歷程）。已關案不能認領（請先重開）。"""
        who = _actor(by)
        with file_lock(self.path):
            items = self._load()
            rec = self._find(items, incident_id)
            self._check_rev(rec, expected_status_rev)
            if rec["status"] == CLOSED:
                raise ValueError("這件待辦已關案，不能認領；若問題沒有解決，請先填理由按「重開」。")
            when = _iso(at)
            prev = rec.get("ack_by")
            self._human(rec, action="ack", by=who, at=when, to=ACK,
                        extra={"previous_ack_by": prev} if prev and prev != who else None)
            rec["ack_by"], rec["ack_at"] = who, when
            self._save(items)
            return Incident(**rec)

    def close(self, incident_id: str, *, note: str, by: str, at: str | None = None, reason: str = "real",
              expected_status_rev: int | None = None) -> Incident:
        """關閉並留處置記錄；MTTR＝closed_at − opened_at（真實處置歷時）。reason∈{real,false_alarm,ignore}（誤報不計 MTTR/ROI）。

        以 ``_parse_aware`` 統一 naive/aware 再相減（修紅隊 blocker：真實資料 naive ts vs aware now 相減 TypeError）；
        opened_at 缺（舊檔）則退回 detected_at。P1-3：記 ``closed_by``、``closed_last_seen_ts``，**不再改 ack_by**；
        P1-2：另記 ``closed_data_until_ts／row``＝當時各證據已評到的資料時間（after_close 只算晚於它的新證據）；
        重開後再關，MTTR 依最後一次關案重算（每次關案都留在歷程）。已關案不能再關一次（會蓋掉關案人）。
        """
        who = _actor(by)
        with file_lock(self.path):
            items = self._load()
            rec = self._find(items, incident_id)
            self._check_rev(rec, expected_status_rev)
            if rec["status"] == CLOSED:
                raise ValueError(f"這件待辦已關案（關案人：{closed_by_text(rec)}），不能再關一次。")
            closed_at = _iso(at)
            until_ts, until_row = _data_until(rec.get("evidence"))
            base = rec.get("opened_at") or rec["detected_at"]  # 真實開立時刻；舊檔退回資料時間
            mttr = (_parse_aware(closed_at) - _parse_aware(base)).total_seconds()
            self._human(rec, action="close", by=who, at=closed_at, to=CLOSED, note=str(note), reason=str(reason))
            rec.update(closed_at=closed_at, close_note=str(note), close_reason=str(reason), closed_by=who,
                       mttr_sec=round(float(mttr), 1),
                       closed_last_seen_ts=(rec.get("episode") or {}).get("last_seen_ts"),
                       closed_data_until_ts=until_ts, closed_data_until_row=until_row)
            self._save(items)
            return Incident(**rec)

    def reopen(self, incident_id: str, *, by: str, reason: str, at: str | None = None,
               expected_status_rev: int | None = None) -> Incident:
        """重開已關案的待辦（closed→open）：必填姓名與理由；清掉關案欄位（舊值記在這筆歷程的 ``previous``）。

        除設計列的 closed_at、mttr_sec、closed_last_seen_ts 外，也清 closed_by、close_note、close_reason 與 after_close：
        重開後的案不是「已關」，留著會被統計成誤報（stats 依 close_reason 計）、關案後紅框也不該再出現。
        """
        who = _actor(by)
        why = str(reason or "").strip()
        if not why:
            raise ValueError("請填寫重開理由（例如：關案之後又出現異常）。")
        with file_lock(self.path):
            items = self._load()
            rec = self._find(items, incident_id)
            self._check_rev(rec, expected_status_rev)
            if rec["status"] != CLOSED:
                raise ValueError("這件待辦還未關案，不需要重開。")
            when = _iso(at)
            cleared = ("closed_at", "closed_by", "close_note", "close_reason", "mttr_sec", "closed_last_seen_ts",
                       "closed_data_until_ts", "closed_data_until_row", "after_close")
            previous = {k: rec.get(k) for k in cleared}
            self._human(rec, action="reopen", by=who, at=when, to=OPEN, note=why, extra={"previous": previous})
            rec.update(closed_at=None, closed_by=None, close_note=None, close_reason=None, mttr_sec=None,
                       closed_last_seen_ts=None, closed_data_until_ts=None, closed_data_until_row=None,
                       after_close={"count": 0, "last_ts": None},
                       reopen_count=int(rec.get("reopen_count", 0) or 0) + 1)
            self._save(items)
            return Incident(**rec)

    # ---------------- 讀（放在最後：方法名 list 會遮蔽之後的 list[...] 型別註記） ----------------

    def list(self, *, status: str | None = None, product: str | None = None) -> list[dict]:
        """列出事件（可依 status/product 過濾），偵測時間新→舊。"""
        with self._read_lock():
            items = self._load()
        if status:
            items = [it for it in items if it["status"] == status]
        if product:
            items = [it for it in items if it["product"] == product]
        return sorted(items, key=lambda it: it["detected_at"], reverse=True)

    def stats(self) -> dict:
        """處長 KPI：各狀態計數 + 平均 MTTR（秒/小時，僅 closed）。"""
        with self._read_lock():
            items = self._load()
        closed = [it for it in items if it["status"] == CLOSED and it.get("mttr_sec") is not None]
        # MTTR 只計真實處置（誤報是「快速駁回」，計入會低估真實修復時間 → 排除，紅隊現場工程師）
        mttrs = [it["mttr_sec"] for it in closed if it.get("close_reason") != "false_alarm"]
        mean_mttr = (sum(mttrs) / len(mttrs)) if mttrs else None
        return {
            "total": len(items),
            "open": sum(1 for it in items if it["status"] == OPEN),
            "ack": sum(1 for it in items if it["status"] == ACK),
            "closed": len(closed),
            "false_alarm": sum(1 for it in items if it.get("close_reason") == "false_alarm"),
            "active": sum(1 for it in items if it["status"] in _ACTIVE),
            "mean_mttr_sec": None if mean_mttr is None else round(mean_mttr, 1),
            "mean_mttr_hr": None if mean_mttr is None else round(mean_mttr / 3600.0, 2),
        }
