"""由每窗分數推出「持續異常期間」（監控設計 §7.1；P1-2：一段持續異常＝一件待辦）。

純函式、確定性（Rule 5），不讀寫檔案。開案／併案在 ``events.IncidentStore.upsert_episode``（§7.2）。

期間規則（依資料順序）：
- ``new_segment=True`` 或 ``status=not_applicable``（換產品、停機、不適用列）→ 進行中的期間結束（``end_reason=
  "segment_end"``，**不代表已解除**）。
- ``status=unavailable``（無法判讀）→ 期間**不結束**，``interrupted_windows += 1``；但它是計數重置事件。
- 超標（raw）：有進行中的期間 → 延長 ``last_seen``，健康度更低就換 ``worst``；沒有 → 若該窗已達持續告警
  （persisted）就開始新期間：``start``＝最近一次計數重置事件之後第一個超標窗的開始，``confirmed``＝本窗結束。
  計數重置事件＝正常窗、無法判讀、不評分、新段（與 ``runner.poll_once`` 的連續計數一致）。
- 正常（raw=False）→ 進行中的期間解除（``cleared``、``end_reason="cleared"``）。

與 ``runner.alarm_episodes`` 口徑不同：那邊遇到無法判讀（unavailable）就結束期間（``replay_to_file`` 在用，不改）；
這裡一格壞值不把一件拆成兩件（設計 D-20、P1-4）。

epoch（換模型、改停機門檻）邊界不結束期間、也不另算重置：依主代理裁定，新設定會從游標往前 k−1 窗重算連續計數
（與首頁 ``_current_window`` 同算法），輸入分數的 ``persisted_alarm`` 已反映這件事，本函式只看資料本身。

品質（quality）種類的「窗內沒有實際 Y」（P1-M3 釐清，批次 2 留下的 (e)）：X→Y 殘差超界只能用實際量測的 Y 確認；
窗內沒有足夠 Y 可算殘差（``y_map_health`` 為 None）、預測品質 Ŷ 水準也沒有偏時，這一窗**不知道**殘差是否已恢復——
進行中的品質期間若曾有殘差超界（``y_flagged``）的證據，這一窗比照無法判讀：期間不結束、``interrupted_windows += 1``、
計數重置（與 ``score_timeline`` 的品質持續計數一致：非超標就歸零）。期間只有 Ŷ 水準偏移的證據時，Ŷ 回到正常就是
解除（Ŷ 每窗都評得出來）。避免 Y 抽樣稀疏時一段品質異常被拆成很多件、卡片寫「已解除」其實只是沒有量測。

時間：輸入沒有時差的資料時間（示範資料）依既有規則視為本機時區再換 UTC 比較；期間另記 ``naive_time=True``，畫面
顯示時換回原本的寫法並標「資料未標時區」（P0 收尾 shown_time 規則：不猜時區、不標成台灣時間；批次 2 留下的 (b)）。
"""

from __future__ import annotations

from datetime import datetime, timezone

_FIELDS = {"process": ("raw_alarm", "persisted_alarm"), "quality": ("y_quality_raw", "y_quality_persisted")}
_MISSING = ("", "NaT", "nat", "nan", "None")


def to_utc(value) -> datetime | None:
    """時間統一成 UTC aware（§7.1）：帶時差的照換；不帶時差的依 ``events._parse_aware`` 既有規則視為**本機時區**。

    None、空字串、``NaT`` → None。讀不懂的字串 → ValueError（不猜）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip()
        if s in _MISSING:
            return None
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:  # pandas 的奈秒、"Z" 結尾等 fromisoformat（3.10）讀不了的寫法
            import pandas as pd
            ts = pd.Timestamp(s)
            if pd.isna(ts):
                return None
            dt = ts.to_pydatetime()
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt.astimezone(timezone.utc)


def is_naive(value) -> bool:
    """這個時間值本身沒有時差（示範資料、舊案的 detected_at）；None、讀不懂 → False。"""
    if value is None:
        return False
    if isinstance(value, datetime):
        return value.tzinfo is None
    s = str(value).strip()
    if s in _MISSING:
        return False
    try:
        return datetime.fromisoformat(s).tzinfo is None
    except ValueError:
        import pandas as pd
        try:
            ts = pd.Timestamp(s)
        except (TypeError, ValueError):
            return False
        return not pd.isna(ts) and ts.tzinfo is None


def local_text(value) -> str | None:
    """UTC 存檔時間 → 本機時區、不帶時差的寫法（``naive_time`` 的期間顯示用：還原成原始資料的寫法）。"""
    dt = to_utc(value)
    return None if dt is None else dt.astimezone().replace(tzinfo=None).isoformat()


def utc_text(value) -> str | None:
    """``to_utc`` 的 ISO 字串（存檔用）；None → None。"""
    dt = to_utc(value)
    return None if dt is None else dt.isoformat()


def timeline_points(tl: dict) -> list[dict]:
    """``demo.score_timeline`` 的結果 → ``incident_episodes`` 的輸入（依列號排序）。

    評分窗（``all_points``）的 ``start_ts``＝窗起點時間、``end_ts``＝窗最後一列時間；``excluded_windows``（其他產品／
    跨換線／停機，不評分）補成 ``status=not_applicable``；段號與前一個已評分窗不同 → ``new_segment``（停機缺口剛好
    落在窗邊界時沒有不評分的窗，只看得到段號改變）。"""
    rows = [{**p, "start_ts": p.get("ts"), "end_ts": p.get("evaluated_at")}
            for p in (tl.get("all_points", tl.get("points")) or [])]
    for e in tl.get("excluded_windows") or []:
        rows.append({"start": e["start"], "end": e["end"], "start_ts": e.get("ts"), "end_ts": e.get("end_ts"),
                     "status": "not_applicable", "raw_alarm": None, "persisted_alarm": False,
                     "reasons": [e.get("reason")]})
    rows.sort(key=lambda r: r["start"])
    prev = None
    for r in rows:
        seg = r.get("segment")
        r["new_segment"] = bool(prev is not None and seg is not None and seg != prev)
        if seg is not None:
            prev = seg
    return rows


def data_until(points: list[dict]) -> tuple[str | None, int | None]:
    """這次評分已讀到並判斷過的資料到哪裡為止（含不評分、無法判讀的窗）：``(最後的 end_ts（UTC ISO）, 最後的列號)``。

    存進證據（``data_until_ts``／``data_until_row``），關案時記下當時的值；``after_close`` 只算晚於它的超標窗——
    換模型重評**同一段已評過的歷史**（多判一窗、解除得晚一點）不是「關案之後才出現的新證據」（§7.2 修訂）。"""
    times = [t for t in (to_utc(p.get("end_ts")) for p in points) if t is not None]
    rows = [int(p["end"]) for p in points if p.get("end") is not None]
    return (max(times).isoformat() if times else None), (max(rows) if rows else None)


def _severity_key(kind: str, p: dict) -> float:
    """越小越嚴重：製程看健康度；品質看 X→Y 映射健康度（沒有實際 Y → 1.0，與既有品質事件選窗同規則）。"""
    if kind == "quality":
        v = p.get("y_map_health")
        return 1.0 if v is None else float(v)
    v = p.get("health_index")
    return float("inf") if v is None else float(v)


def evidence_id_of(p: dict, kind: str) -> str | None:
    """這一窗在這種待辦裡的證據編號：品質待辦用 ``quality_evidence_id``（與舊版開品質案時存的口徑相同，P1-M2 驗證），
    沒有才退回製程的 ``evidence_id``；製程待辦用 ``evidence_id``。"""
    if kind == "quality":
        return p.get("quality_evidence_id") or p.get("evidence_id")
    return p.get("evidence_id")


def incident_episodes(points: list[dict], kind: str = "process") -> list[dict]:
    """依 §7.1 規則由每窗分數推出持續異常期間（見模組說明）。

    Args:
        points: 依資料順序的每窗分數；每窗需 ``start``／``end``（列號）、``start_ts``／``end_ts``（可為 None）、
            ``status``、``new_segment``，以及種類對應的超標欄（製程 ``raw_alarm``／``persisted_alarm``；品質
            ``y_quality_raw``／``y_quality_persisted``）。
        kind: ``"process"`` 或 ``"quality"``。

    Returns:
        每個期間一筆：``start_ts``、``confirmed_ts``、``last_seen_ts``、``cleared_ts``（UTC ISO；沒有時間戳的資料為 None）
        與對應列號 ``*_row``；``end_reason``（None＝仍在進行／``cleared``／``segment_end``）、``signal``（active／cleared／
        ended）、``interrupted_windows``、``n_alarm_windows``、``segment_start_ts``、``data_product``；``worst``（最嚴重
        的超標窗原始資料）、``alarms``（每個超標窗的結束時間與列號，給 after_close 用）、``evidence_ids``。
    """
    if kind not in _FIELDS:
        raise ValueError(f"未知的待辦種類：{kind}")
    raw_key, per_key = _FIELDS[kind]
    naive = bool(points) and (is_naive(points[0].get("start_ts")) or is_naive(points[0].get("end_ts")))
    out: list[dict] = []
    cur: dict | None = None
    pending: list[dict] = []  # 最近一次計數重置之後的連續超標窗

    def end(reason: str, p: dict | None = None) -> None:
        assert cur is not None
        cur["end_reason"] = reason
        cur["signal"] = "cleared" if reason == "cleared" else "ended"
        if reason == "cleared" and p is not None:
            cur["cleared_ts"], cur["cleared_row"] = utc_text(p.get("end_ts")), p.get("end")

    def add(p: dict) -> None:
        assert cur is not None
        cur["last_seen_ts"], cur["last_seen_row"] = utc_text(p.get("end_ts")), p.get("end")
        if kind == "quality" and p.get("y_flagged"):
            cur["y_evidence"] = True
        cur["n_alarm_windows"] += 1
        cur["alarms"].append({"end_ts": utc_text(p.get("end_ts")), "end": p.get("end")})
        eid = evidence_id_of(p, kind)
        if eid and eid not in cur["evidence_ids"]:
            cur["evidence_ids"].append(eid)
        if _severity_key(kind, p) < _severity_key(kind, cur["worst"]):
            cur["worst"] = p

    for p in points:
        status = p.get("status")
        if p.get("new_segment") or status == "not_applicable":
            if cur is not None:
                end("segment_end")
                cur = None
            pending = []
            if status == "not_applicable":
                continue
        if status == "unavailable" or (kind == "quality" and not p.get(raw_key) and _quality_unknown(p, cur)):
            if cur is not None:
                cur["interrupted_windows"] += 1
            pending = []
            continue
        if p.get(raw_key):
            pending.append(p)
            if cur is not None:
                add(p)
            elif p.get(per_key):
                first = pending[0]
                cur = {"kind": kind, "start_ts": utc_text(first.get("start_ts")), "start_row": first.get("start"),
                       "confirmed_ts": utc_text(p.get("end_ts")), "confirmed_row": p.get("end"),
                       "last_seen_ts": None, "last_seen_row": None, "cleared_ts": None, "cleared_row": None,
                       "end_reason": None, "signal": "active", "interrupted_windows": 0, "n_alarm_windows": 0,
                       "segment_start_ts": utc_text(first.get("segment_start_ts")),
                       "data_product": first.get("data_product"), "worst": first, "alarms": [], "evidence_ids": []}
                if naive:
                    cur["naive_time"] = True
                if kind == "quality":
                    cur["y_evidence"] = False
                out.append(cur)
                for q in pending:
                    add(q)
        else:
            if cur is not None:
                end("cleared", p)
                cur = None
            pending = []
    return out


def _quality_unknown(p: dict, cur: dict | None) -> bool:
    """品質窗沒有實際 Y 可算殘差、而進行中的期間有殘差超界的證據 → 這一窗不知道是否已恢復（見模組說明）。"""
    return cur is not None and bool(cur.get("y_evidence")) and p.get("y_map_health") is None


def direction_text(direction: dict | None) -> str | None:
    """主因參數偏高／偏低的白話（§7.3；描述，不是另一個告警判斷）。

    ``|z| ≥ 1``：「約高於（低於）正常 3.2 個波動」；``|z| < 1``：數值本身沒有明顯偏高偏低，異常在於它和其他參數的
    關係改變（隱性多變量偏移常見，排名第一的參數本身常常不偏）。"""
    if not direction or direction.get("z") is None:
        return None
    z = float(direction["z"])
    name = direction.get("variable") or "這個參數"
    if abs(z) >= 1:
        return f"{name} 約{'高' if z > 0 else '低'}於正常 {abs(z):.1f} 個波動"
    return (f"{name} 的數值本身沒有明顯偏高或偏低（約 {abs(z):.1f} 個正常波動），"
            "異常在於它和其他參數的關係改變")


def direction_of(mean, std, X, column: int, *, variable: str) -> dict:
    """主因參數的偏離方向：``z = (該窗平均 − 正常基準平均) / 正常基準標準差``（§7.3；只讀模型保存的統計量）。"""
    import numpy as np
    col = np.asarray(X, dtype=float)[:, column]
    finite = col[np.isfinite(col)]
    sd = float(std[column])
    # P1-M2 驗證：窗內有缺值（但這一窗沒被判為無法判讀）時 np.mean 會是 nan，畫面變成「約 nan 個正常波動」；
    # 只用有效值；全部缺值或基準標準差為 0 時不給方向（不猜）。
    z = (float(finite.mean()) - float(mean[column])) / sd if finite.size and np.isfinite(sd) and sd > 0 else float("nan")
    out: dict = {"variable": variable, "z": round(z, 2) if np.isfinite(z) else None}
    out["text"] = direction_text(out)
    return out
