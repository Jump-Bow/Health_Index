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


UNIT_UNDECLARED = ""  # direction_text 的 unit：查過、資料沒有宣告單位（示範資料）→ 寫「未宣告單位」；None＝沒查（不寫）


def _sd_decimals(sd, extra: int, value=None) -> int | None:
    """依正常波動決定小數位數：寫到 ``sd / 10**extra`` 那一位（sd 不是正數 → None）。

    上限（L3 收尾）：最多寫到小數第 ``extra + 2`` 位（畫面 4 位、存檔 5 位）；``value`` 本身很小、這樣寫不出 ``extra + 2``
    位有效數字時，改為最多 ``extra + 2`` 位有效數字。理由：正常時完全不變的參數，mspc 存的 ``std_`` 只剩避免除以 0 的
    1e-9，依它定位數會寫出十幾位小數（畫面一長串 0，待辦檔也存進 1e-9 量級的位數），那些位數沒有資訊；只設小數上限又會
    把很小的數（例如偏移量 0.00003）寫成 0.0000，變成「高了 0.0000（約 1.5 個正常波動）」各說各話——所以很小的數看它自己
    的有效位數（與沒有正常波動時的 4 位有效數字同一個口徑）。示範資料與 TEP 會變動的參數幾乎不受影響：TEP 正常波動最小的
    xmeas01（約 0.004）原本寫到第 5 位，上限後第 4 位，仍細到正常波動的約 1/40。"""
    import math
    try:
        sd = float(sd)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(sd) or sd <= 0:
        return None
    cap = extra + 2
    try:
        size = abs(float(value)) if value is not None else 0.0
    except (TypeError, ValueError):
        size = 0.0
    if math.isfinite(size) and size > 0:
        cap = max(cap, extra + 1 - math.floor(math.log10(size)))
    return min(extra - math.floor(math.log10(sd)), cap)


def number_text(value, sd=None) -> str:
    """原單位數字的畫面寫法（畫面流程定稿 L3 §3.4）。有正常波動 ``sd`` 時寫到 sd 的百分之一那一位（L3 第一輪紅隊：TEP
    有平均是波動上萬倍的參數，固定 4 位有效數字會把「這段平均」與「正常約」寫成同一個數、「高了 0」卻「約 3.9 個正常
    波動」），但最多 4 位小數（數值本身很小時最多 4 位有效數字；見 _sd_decimals）；沒有 sd 時 4 位有效數字、一萬以上寫到
    整數（不出現 1.523e+05）。"""
    v = float(value)
    dec = _sd_decimals(sd, 2, v)
    if dec is not None:
        return f"{v:.{max(0, dec)}f}"
    return f"{v:.0f}" if abs(v) >= 1e4 else f"{v:.4g}"


def has_values(direction: dict | None) -> bool:
    """這筆偏高偏低有沒有保存原單位的數字（L3 起開立的待辦才有；舊紀錄只有 variable／z）。"""
    if not direction:
        return False
    return direction.get("value") is not None and direction.get("normal_mean") is not None


# TF-1：正常期間幾乎不變動的參數。偵測器（mspc）為了不除以 0，在正常波動上加 1e-9；正常期間完全不動時，存下的正常波動
# 只剩這個下限加上浮點捨入誤差（實測最多約為數值大小的 2.3e-12 倍：10 萬列），z＝差值 ÷ 它，畫面會寫成「約 10 億個波動」。
NEAR_CONSTANT_TEXT = "正常期間幾乎不變動，無法換算成幾個正常波動"
_NEAR_CONSTANT_RATIO = 1e-8  # 正常波動不到數值大小的一億分之一（數值小於 1 時以 1 計）：下限 1e-9 的 10 倍、捨入誤差的 4000 倍以上


def near_constant(direction: dict | None) -> bool:
    """這筆偏高偏低的正常波動是不是只剩偵測器的下限（TF-1）：``normal_sd < 1e-8 × max(1, |normal_mean|)``。
    是 → 「幾個正常波動」沒有意義，畫面改寫 ``NEAR_CONSTANT_TEXT``。只看有保存原單位數字的紀錄（``has_values``）；
    舊紀錄沒有 normal_sd、或欄位不是數字 → False（照舊顯示，不猜）。只改說法，不改 z 與偵測（Rule 5）。"""
    import math
    if direction is None or not has_values(direction):  # direction is None：讓型別檢查知道下面不是 None（行為同 has_values）
        return False
    try:
        sd, mean = float(direction["normal_sd"]), float(direction["normal_mean"])
    except (KeyError, TypeError, ValueError):
        return False
    return math.isfinite(sd) and math.isfinite(mean) and 0 < sd < _NEAR_CONSTANT_RATIO * max(1.0, abs(mean))


def _unit_part(unit) -> tuple[str, str]:
    """(數字後面接的單位, 句尾的說明)。unit＝None 沒查 → 都不寫；""（UNIT_UNDECLARED）→ 句尾「未宣告單位」。"""
    if unit is None:
        return "", ""
    unit = str(unit).strip()
    return (f" {unit}", "") if unit else ("", "，未宣告單位")


def direction_text(direction: dict | None, *, unit: str | None = None) -> str | None:
    """主因參數偏高／偏低的白話（§7.3；描述，不是另一個告警判斷）。

    ``|z| ≥ 1``：「約高於（低於）正常 3.2 個波動」；``|z| < 1``：數值本身沒有明顯偏高偏低，異常在於它和其他參數的
    關係改變（隱性多變量偏移常見，排名第一的參數本身常常不偏）。

    畫面流程定稿 L3（§3.1）：有保存原單位數字（``value``／``normal_mean``）時接「（這段平均 152.3 kg/h，正常約
    120.1 kg/h）」；開頭的寫法不變（既有待辦、通知與測試都比對這幾個字）。``unit``：資料宣告的單位；
    ``UNIT_UNDECLARED``（""）＝查過但沒有宣告（示範資料）→ 括號內寫「未宣告單位」；None＝沒查，不寫單位也不寫說明
    （開案時存進待辦的那一句就是這種：開案當下不查單位，畫面顯示時才依資料版本查）。"""
    if not direction or direction.get("z") is None:
        return None
    z = float(direction["z"])
    name = direction.get("variable") or "這個參數"
    nums = ""
    if has_values(direction):
        u, tail = _unit_part(unit)
        sd = direction.get("normal_sd")
        nums = (f"這段平均 {number_text(direction['value'], sd)}{u}，正常約 {number_text(direction['normal_mean'], sd)}{u}"
                f"{tail}")
    if near_constant(direction):  # TF-1：正常期間幾乎不變動，z 是除以下限的結果，不寫「約 N 個波動」
        if abs(z) >= 1:
            return f"{name} {'高' if z > 0 else '低'}於正常（{nums}；{NEAR_CONSTANT_TEXT}）"
        return f"{name} 的數值本身沒有明顯偏高或偏低（{nums}，{NEAR_CONSTANT_TEXT}），異常在於它和其他參數的關係改變"
    if abs(z) >= 1:
        return f"{name} 約{'高' if z > 0 else '低'}於正常 {abs(z):.1f} 個波動" + (f"（{nums}）" if nums else "")
    return (f"{name} 的數值本身沒有明顯偏高或偏低（{nums + '，' if nums else ''}約 {abs(z):.1f} 個正常波動），"
            "異常在於它和其他參數的關係改變")


def _sig4(value: float) -> float | None:
    import math
    return float(f"{value:.4g}") if math.isfinite(value) else None


def _to_sd(value: float, sd: float) -> float | None:
    """存檔用：寫到正常波動的千分之一那一位（比畫面多一位，畫面上的差與 z 才對得起來）；沒有正常波動 → 4 位有效數字。
    上限也比畫面多一位：最多 5 位小數（數值本身很小時最多 5 位有效數字；見 _sd_decimals），不把 1e-9 量級的位數寫進待辦檔。"""
    import math
    if not math.isfinite(value):
        return None
    dec = _sd_decimals(sd, 3, value)
    return _sig4(value) if dec is None else round(float(value), dec)


def direction_of(mean, std, X, column: int, *, variable: str, column_name: str | None = None,
                 data_column: str | None = None) -> dict:
    """主因參數的偏離方向：``z = (該窗平均 − 正常基準平均) / 正常基準標準差``（§7.3；只讀模型保存的統計量）。

    畫面流程定稿 L3（§3.1，資料格式的加法變更）：另存 ``column``（模型欄名）、``data_column``（資料裡的欄名；資料管理
    套用版本、資料流的欄位對應可能不同名，預設同 column）、``value``（這段有效值平均）、``normal_mean``、``normal_sd``
    （模型保存的 ``mspc_.mean_``／``std_``，原單位）。value／normal_mean 寫到 normal_sd 的千分之一那一位（最多 5 位小數）、
    normal_sd 存 4 位有效數字（偏離設計的「一律 4 位有效數字」：L3 第一輪紅隊在 TEP 量級重現平均與正常約被捨成同一個數，
    見 _to_sd）。
    z 的算法不變；value 與 z 出自同一次計算，畫面上
    「偏多少」與「幾個正常波動」不會各說各話。舊紀錄沒有這些鍵，畫面照舊顯示（不替舊紀錄編數字）。"""
    import numpy as np
    col = np.asarray(X, dtype=float)[:, column]
    finite = col[np.isfinite(col)]
    sd = float(std[column])
    # P1-M2 驗證：窗內有缺值（但這一窗沒被判為無法判讀）時 np.mean 會是 nan，畫面變成「約 nan 個正常波動」；
    # 只用有效值；全部缺值或基準標準差為 0 時不給方向（不猜）。
    value = float(finite.mean()) if finite.size else float("nan")
    z = (value - float(mean[column])) / sd if finite.size and np.isfinite(sd) and sd > 0 else float("nan")
    out: dict = {"variable": variable, "z": round(z, 2) if np.isfinite(z) else None,
                 "column": column_name, "data_column": data_column if data_column is not None else column_name,
                 "value": _to_sd(value, sd), "normal_mean": _to_sd(float(mean[column]), sd), "normal_sd": _sig4(sd)}
    out["text"] = direction_text(out)
    return out
