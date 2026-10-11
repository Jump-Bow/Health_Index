"""換線回來的那一段：自動標示＋依計算結果判定（2026-10 P1-6 批次 A1；設計 p1/reentry/design_final3.md＋addendum_main.md）。

問題（本專案存在的理由，DoD-3）：同一條線做 A，中間換做別的產品、停機或維修，之後回頭做**之前做過的**產品時，
回來的那一段有沒有隱性殘留偏移。舊 :8050 畫面用產品代號與標準答案貼「乾淨回歸」，這裡改成：

1. **找段落只看資料本身**（§1.2）：沿用 P0-8 的分段（``sources.segment_starts``／``segment_ids``＋``demo._timeline_scope``），
   對每個可評分段看「前一個可評分列 j 到這段起點 r 之間」發生了什麼。資料開頭、換機台、第一次做的產品、建模用的段
   不算；換產品（``product_change``）、停機（同機台相鄰列時間差 ≥ **這條線的**停機門檻，``stop``；Q-R2）、維修或
   過渡（``nonsteady``）才算。只換生產段（campaign_id）不算。
2. **判定只用告警原本的結果**（§2.2）：同一份 ``raw_alarm``／``persisted_alarm``，本模組不另定告警、不算分數。
   回歸期＝前 m＝max(k, 2) 個可判讀時段（Q-R1）。``recovered`` 的解除規則＝``episodes.incident_episodes``（正常段解除、
   無法判讀不結束期間），**不是** ``runner.alarm_episodes``（那邊遇無法判讀就結束）——擇前者，因為待辦卡片上的
   「異常已解除」用的是它（Rule 7；``runner.alarm_episodes`` 不改）。
3. **標籤依模型偵測力證據分級**（§2.4，Q-R7 保守措辭）：只有驗收時抓得到隱性偏移、而且用偵測率的**單側 95%
   Clopper–Pearson 下限**（``activation.fpr_lower95``；該函式名字有 fpr，這裡用於偵測率：k＝驗收偏移段命中時段數、
   n＝時段數）代入後，「跟驗收偏移一樣強的殘留被看成乾淨」的機率 ≤ 5%，**而且**回來後的可判讀時段數達到這個模型的
   最少段數 M（單調化：M 以後每個 n 都 ≤ 5%，主代理裁定保留）才寫「乾淨回來了」；否則寫「沒看到持續偏移」並說明。
   假設各時段獨立、殘留強度與驗收偏移相當、偵測率只用驗收那幾個時段量得——三者都未驗證（NOT VERIFIED），
   驗收偏移段的時段彼此相連時下限本身也偏樂觀；漏看估計的動態規劃假設段內沒有無法判讀的時段。

純函式：不讀檔、不讀設定、不看標準答案；中文文字只在這裡產生（畫面、CSV、待辦共用，與 ``demo.stop_gap_conflict_message``
同一慣例）。確定性、無 LLM（Rule 5）。暫定常數（無現場依據）：``EARLY_SINGLE_HORIZON``、``MAX_MISS_FOR_CLEAN``、
``FREQUENT_SINGLES_ALPHA``；``FREQUENT_SINGLES_P0`` 是**固定參考值**，驗收並沒有保證單窗超標率 ≤ 5%（驗收看持續告警口徑）。
"""
from __future__ import annotations

import functools
import math
from typing import Any

import numpy as np
import pandas as pd

from ..interface import GRADE_LABEL, MACHINE_ID, MODE, TIMESTAMP
from . import events
from .activation import UNVERIFIED_MODE, fpr_lower95
from .episodes import incident_episodes, is_naive, local_text
from .sources import stop_gap_conflict

VERDICTS = ("clean", "residual", "drift_later", "insufficient")
REENTRY_CAUSES = ("product_change", "stop", "nonsteady")
NOT_REENTRY = ("data_start", "machine_change", "first_run")  # baseline 由呼叫端依訓練列判斷（§1.2 第四列）
GRADES = ("clean_verified", "clean_low_power", "clean_unverified", "clean_missed", "clean_not_hidden")
POINT_KEYS = ("reentry", "reentry_zh", "reentry_mark", "reentry_mark_text")
LOW_EVIDENCE_WINDOWS = 5       # Q-R1：可判讀時段 < 5 → 橘字「時段太少，把握低」（顯示用常數，不是設定）
EARLY_SINGLE_HORIZON = 5       # 暫定：early_single 只在持續告警起點落在前 5 個可判讀時段內才成立
MAX_MISS_FOR_CLEAN = 0.05      # 暫定：「乾淨回來了」的保守漏看估計上限（Q-R7；與 TARGET_FPR 同為 5% 慣例，意義不同，不共用）
MIN_WINDOWS_CAP = 200          # min_windows_for_clean 的搜尋上限（超過＝None：不會寫「乾淨回來了」）
FREQUENT_SINGLES_P0 = 0.05     # 固定參考值（不是驗收保證的單窗超標率；§2.2-4），與 TARGET_FPR 同值、另設常數
FREQUENT_SINGLES_ALPHA = 0.01  # 暫定：單窗率 p0 時出現這麼多單次超標的機率 < 1% 就不說乾淨

CLEAN = "乾淨回來了"
NOT_SEEN = "沒看到持續偏移"
_ASSUMPTIONS = ("（估算假設：各時段彼此獨立、殘留的強度與驗收時的已知偏移相當、偵測率只用驗收時那幾個時段（{s} 個）"
                "量得，三者都未驗證，真正漏看的機率可能更高。）")
_SOURCE_ZH = {"line": "本線停機門檻", "global": "全系統預設停機門檻"}


# ---------------------------------------------------------------- 訓練列與資料欄

def training_rows_ok(training_rows, n_rows: int) -> bool:
    """模型有可用的訓練列（§1.2）：缺少、空、或列號超出資料範圍 → False。只看訓練列、**不看產品欄**（GAP-10：
    沒有產品欄時 ``_timeline_scope`` 同樣回 ``model_grades=None``，但那不是訓練列不合法）。"""
    if training_rows is None:
        return False
    rows = np.asarray(list(training_rows), dtype=np.int64)
    return bool(rows.size) and int(rows.min()) >= 0 and int(rows.max()) < int(n_rows)


def _arrays(frame: pd.DataFrame) -> dict:
    """一次取出判斷用的欄（避免每段重讀整份資料；Rule 6）。時間轉成 UTC 奈秒，只用來算相鄰時間差。"""
    n = len(frame)
    ns = None
    if TIMESTAMP in frame.columns and n:
        ts = pd.to_datetime(frame[TIMESTAMP], utc=True).dt.tz_localize(None)
        ns = ts.to_numpy(dtype="datetime64[ns]").astype(np.int64)
    col = lambda c: frame[c].astype(str).to_numpy() if c in frame.columns else None  # noqa: E731
    return {"n": n, "ns": ns, "product": col(GRADE_LABEL), "machine": col(MACHINE_ID), "mode": col(MODE),
            "ts_col": frame[TIMESTAMP] if TIMESTAMP in frame.columns else None}


def _at(arr, i):
    return None if arr is None else arr[i]


def _ts(a: dict, i) -> str | None:
    """第 i 列的時間字串，與 ``score_timeline`` 的 point ``ts`` 同一寫法（``str(值)``）。"""
    return None if a["ts_col"] is None or i is None else str(a["ts_col"].iloc[int(i)])


def _same_machine(a: dict, lo: int, hi: int, machine) -> np.ndarray:
    """[lo, hi] 中與 machine 同機台的列號（沒有機台欄＝全部同一台）。"""
    idx = np.arange(lo, hi + 1)
    if a["machine"] is None:
        return idx
    return idx[a["machine"][lo:hi + 1] == machine]


def _between(a: dict, j: int | None, r: int) -> dict:
    if j is None:
        return {"products": [], "modes": [], "max_gap_minutes": None, "max_gap_seconds": None}
    rows = _same_machine(a, j, r, _at(a["machine"], r))
    inner = rows[(rows > j) & (rows < r)]
    products = [] if a["product"] is None else list(dict.fromkeys(a["product"][inner].tolist()))
    modes = [] if a["mode"] is None else list(dict.fromkeys(a["mode"][inner].tolist()))
    gap_s = None
    if a["ns"] is not None and len(rows) > 1:
        gap_s = float(np.diff(a["ns"][rows]).max()) / 1e9
    return {"products": products, "modes": modes, "max_gap_seconds": gap_s,
            "max_gap_minutes": None if gap_s is None else gap_s / 60.0}


def between_summary(frame: pd.DataFrame, j: int | None, r: int) -> dict:
    """j（前一個可評分列，None＝不存在）到 r（段起點）之間、只看與 r 同機台的列（§1.2）：
    ``{'products': [...依出現順序去重], 'modes': [...], 'max_gap_minutes': float | None}``（另帶 ``max_gap_seconds``，
    與 ``segment_starts`` 用同一個單位比較門檻，避免換算的捨入誤差）。products／modes 只看 j+1…r−1；最大時間差看
    j…r 的相鄰列。沒有產品欄時 products 一律 []（GAP-10）。stream 之後用累加器得到同格式（批次 B）。"""
    return _between(_arrays(frame), j, r)


def boundary_causes(prev: dict | None, cur: dict, between: dict, *, seen_products: set,
                    stop_gap_minutes: float) -> list[str]:
    """§1.2 全表。prev／cur＝``{'ts', 'product', 'machine'}``（prev＝前一個可評分列，None＝不存在）。

    依序：沒有前一列 → ``['data_start']``；換機台 → ``['machine_change']``；這個產品在同機台之前的可評分列從未出現 →
    ``['first_run']``（這三種不算換線回來）；否則回傳「算」的原因（可多個，可為空＝只換生產段等，不算）：
    ``product_change``（前一列產品不同，或之間有其他產品）、``stop``（之間同機台相鄰列時間差 ≥ 門檻，與
    ``segment_starts`` 同一個不等號；看時間、不看分段碼）、``nonsteady``（之間有非穩態模式）。
    product 為 None（沒有產品欄）時 product_change、first_run 一律不成立。stop_gap_minutes 刻意沒有預設值
    （P1-0 addendum ③：呼叫端一律傳這條線的有效值）。建模段（baseline）由呼叫端看訓練列判斷。"""
    if prev is None:
        return ["data_start"]
    if prev.get("machine") != cur.get("machine"):
        return ["machine_change"]
    prod = cur.get("product")
    if prod is not None and prod not in seen_products:
        return ["first_run"]
    causes = []
    if prod is not None and (prev.get("product") != prod or any(p != prod for p in between.get("products") or [])):
        causes.append("product_change")
    gap_s = between.get("max_gap_seconds")
    if gap_s is None and between.get("max_gap_minutes") is not None:
        gap_s = float(between["max_gap_minutes"]) * 60.0
    if gap_s is not None and gap_s >= float(stop_gap_minutes) * 60.0:
        causes.append("stop")
    if any(m != "steady" for m in between.get("modes") or []):
        causes.append("nonsteady")
    return causes


# ---------------------------------------------------------------- 判定（§2.2）

def judge(points: list[dict], *, k: int) -> dict:
    """一個回歸段的判定（純函式）。points＝這段的已評分窗（依時間；``status``、``raw_alarm``、``persisted_alarm``）。

    可判讀時段＝status 不是 unavailable 的窗；回歸期＝前 m＝max(k, 2) 個可判讀時段；單次超標＝超標但不屬於任何
    持續告警那串（連續超標、無法判讀打斷；串裡有持續告警的窗）。規則依序：
    1. 有持續告警：第一串的起點（第 i 個可判讀時段）i < m → residual（onset_in_reentry）；回歸期有單次超標且 i < H →
       residual（early_single）；其餘 drift_later。附 ``recovered``＝最後一個持續告警窗之後出現過可判讀且未超標的時段。
    2. 可判讀時段 < m → insufficient（too_short）。
    3. 回歸期有超標：下一窗無法判讀 → interrupted；已是段尾 → unconfirmed_tail；其他 → single_in_reentry。
    4. 整段單次超標多於 ``max_singles(n)`` → insufficient（frequent_singles；不是新的告警，只是不說乾淨）。
    5. 其餘 clean；回歸期之後懸著的超標放進 notes 揭露。
    索引（onset_index 等）一律以「可判讀時段」計、0 起算。"""
    m = max(int(k), 2)
    pts = list(points)
    ok = [p.get("status") != "unavailable" for p in pts]
    ev = [i for i, good in enumerate(ok) if good]
    pos = {i: e for e, i in enumerate(ev)}
    raw = [bool(good and p.get("raw_alarm")) for p, good in zip(pts, ok)]
    pers = [bool(p.get("persisted_alarm")) for p in pts]
    in_run = [False] * len(pts)
    i = 0
    while i < len(pts):
        if not raw[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(pts) and raw[j + 1]:
            j += 1
        if any(pers[i:j + 1]):
            for t in range(i, j + 1):
                in_run[t] = True
        i = j + 1
    singles = [i for i in ev if raw[i] and not in_run[i]]
    out: dict[str, Any] = {
        "verdict": None, "reason": None, "n_windows": len(pts), "n_evaluable": len(ev),
        "n_unavailable": len(pts) - len(ev), "n_single": len(singles), "single_positions": [pos[i] for i in singles],
        "onset_index": None, "confirm_index": None, "onset_ts": None, "confirm_ts": None,
        "recovered": False, "cleared_index": None, "cleared_ts": None,
        "period_starts": [pts[i].get("start") for i in ev[:m]], "notes": [],
    }
    early = [i for i in ev[:m] if raw[i]]
    persisted = [i for i, v in enumerate(pers) if v]
    if persisted:
        fp, lp = persisted[0], persisted[-1]
        i0 = fp
        while i0 > 0 and raw[i0 - 1]:
            i0 -= 1
        onset = pos[i0]
        out.update(onset_index=onset, confirm_index=pos[fp], onset_ts=pts[i0].get("ts"),
                   confirm_ts=pts[fp].get("evaluated_at") or pts[fp].get("ts"))
        cleared = next((e for e in ev if e > lp and not raw[e]), None)
        if cleared is not None:
            out.update(recovered=True, cleared_index=pos[cleared], cleared_ts=pts[cleared].get("ts"))
            after = sum(1 for e in singles if e > cleared)
            if after:
                out["notes"].append({"code": "singles_after_clear", "count": after})
        if onset < m:
            return dict(out, verdict="residual", reason="onset_in_reentry")
        if early and onset < EARLY_SINGLE_HORIZON:
            return dict(out, verdict="residual", reason="early_single")
        return dict(out, verdict="drift_later")
    if len(ev) < m:
        return dict(out, verdict="insufficient", reason="too_short")
    for j in early:
        if j + 1 >= len(pts):
            return dict(out, verdict="insufficient", reason="unconfirmed_tail")
        if not ok[j + 1]:
            return dict(out, verdict="insufficient", reason="interrupted")
    if early:
        return dict(out, verdict="insufficient", reason="single_in_reentry")
    if len(singles) > max_singles(len(ev)):
        return dict(out, verdict="insufficient", reason="frequent_singles")
    later = [i for i in singles if pos[i] >= m]
    interrupted = sum(1 for i in later if i + 1 < len(pts) and not ok[i + 1])
    tail = bool(later and later[-1] == len(pts) - 1)
    other = len(later) - interrupted - int(tail)
    if other:
        out["notes"].append({"code": "singles_after", "count": other})
    if interrupted:
        out["notes"].append({"code": "interrupted_after", "count": interrupted})
    if tail:
        out["notes"].append({"code": "tail_unconfirmed", "count": 1})
    return dict(out, verdict="clean")


def prev_alarm_of(points_of_prev_segment: list[dict]) -> bool:
    """§5.4：前一個可評分段的最後一串持續告警到段結束都沒有解除（解除規則同 ``recovered``）。
    結尾 ``XXXU``、``XXX`` 成立，``XX.``、``XXX.X`` 不成立。"""
    pts = list(points_of_prev_segment)
    persisted = [i for i, p in enumerate(pts) if p.get("persisted_alarm")]
    if not persisted:
        return False
    return not any(p.get("status") != "unavailable" and not p.get("raw_alarm") for p in pts[persisted[-1] + 1:])


# ---------------------------------------------------------------- 漏看估計與最少時段（§2.4）

def _binom_sf(c: int, n: int) -> float:
    """P(Binomial(n, p0) ≥ c)。"""
    from scipy.stats import binom
    return 1.0 if c <= 0 else float(binom.sf(c - 1, n, FREQUENT_SINGLES_P0))


@functools.lru_cache(maxsize=4096)
def max_singles(n: int) -> int:
    """正常期（單窗超標率＝固定參考值 p0）時，n 個可判讀時段的單次超標次數仍「不算多」的最大值：
    最大的 c 使 P(Binomial(n, p0) ≥ c) ≥ α（§2.2-4）。查表：n＝2–3 → 1；4–9 → 2；10–17 → 3；50 → 7；200 → 18。"""
    lo, hi = 0, max(int(n), 0)
    while lo < hi:  # P(≥c) 隨 c 遞減：二分找最後一個 ≥ α 的 c
        mid = (lo + hi + 1) // 2
        if _binom_sf(mid, n) >= FREQUENT_SINGLES_ALPHA:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _clean_curve(p: float, k: int, n_max: int) -> np.ndarray:
    """curve[n]＝每窗獨立、以機率 p 超標、沒有無法判讀時段時，長度 n 的段依 §2.2 判成 clean 的機率（n < m 為 0）。

    動態規劃的狀態＝(目前連續超標數 < k, 已出現單次超標數 ≤ c_max)：回歸期內不得超標；之後超標只要不形成持續告警、
    次數不超過 ``max_singles(n)`` 都還是 clean。``max_singles`` 只在區塊邊界改變，所以每個區塊跑一次 DP 就得到區塊內
    每個 n 的值（不假設單調性，是逐 n 的精確值）。"""
    m = max(int(k), 2)
    k = max(int(k), 1)
    curve = np.zeros(n_max + 1)
    n = m
    while n <= n_max:
        cmax = max_singles(n)
        b = n
        while b + 1 <= n_max and max_singles(b + 1) == cmax:
            b += 1
        s = np.zeros((k, cmax + 1))
        s[0, 0] = 1.0
        for t in range(b):
            new = np.zeros_like(s)
            new[0, :] = (1.0 - p) * s.sum(axis=0)
            if t >= m and k > 1 and cmax > 0:
                new[1:, 1:] += p * s[:-1, :-1]
            s = new
            if t + 1 >= n:
                curve[t + 1] = s.sum()
        n = b + 1
    return curve


@functools.lru_cache(maxsize=1024)
def _clean_one(p: float, n: int, k: int) -> float:
    if n < max(k, 2):
        return 0.0
    return float(_clean_curve(p, k, n)[n])


def clean_miss(p: float, n: int, *, k: int) -> float:
    """漏看估計：偵測率（每窗超標機率）p、n 個可判讀時段時，殘留被判成 clean 的機率（§2.4；假設各時段獨立、
    沒有無法判讀的時段——有的話 U 會打斷計數，估計可能偏樂觀，NOT VERIFIED）。"""
    return _clean_one(float(p), int(n), int(k))


@functools.lru_cache(maxsize=1024)
def min_windows_for_clean(hits: int, scored: int, k: int) -> int | None:
    """寫「乾淨回來了」最少要幾個可判讀時段：最小的 n0，使 n0 ≤ n ≤ ``MIN_WINDOWS_CAP`` 的**每一個** n 都有
    ``clean_miss(下限, n) ≤ MAX_MISS_FOR_CLEAN``（單調化；漏看估計不隨 n 單調，例如驗收 8/10 時 9 段 4.9%、10 段 5.3%）。
    下限＝``activation.fpr_lower95(hits, scored)``（單側 95% Clopper–Pearson）。上限內做不到、或沒有偵測率資料 → None。
    逐 n 精確計算（``_clean_curve`` 每個 max_singles 區塊一次 DP），不依賴「區塊內單調」的假設。"""
    lower = fpr_lower95(int(hits), int(scored)) if scored else None
    if lower is None:
        return None
    m = max(int(k), 2)
    curve = _clean_curve(lower, int(k), MIN_WINDOWS_CAP)
    bad = [n for n in range(m, MIN_WINDOWS_CAP + 1) if curve[n] > MAX_MISS_FOR_CLEAN]
    if not bad:
        return m
    return None if bad[-1] >= MIN_WINDOWS_CAP else bad[-1] + 1


# ---------------------------------------------------------------- 證據分級（§2.4）

def evidence_of(acceptance: dict | None, *, activation_mode: str | None = None, k: int = 2) -> dict:
    """模型驗收紀錄 → 偵測力證據（只讀已存的 ``acceptance``，不重算）。

    回傳 ``level``（verified／unverified／missed／not_hidden）、``reason``（unverified 的細分：no_record、
    performance_unverified、legacy_schema、no_drift_record、no_truth、spc_unknown）、``hits``／``scored``（schema 2 的
    ``acceptance["drift"]["single"]／["scored"]``：驗收偏移段的「單窗超標比例（含連續超標的時段）」分子分母；沒有＝None）、
    ``drift_recall``（只供顯示）、``recall_lower``（單側 95% 下限）、``min_windows``、``normal_single``（主要群組的正常期
    單窗超標 ``[single, scored]``，口徑同上，含連續超標的時段，不是本模組的「單次超標」；只用於 frequent_singles 那句的揭露）、``k``。
    判斷順序：效能未驗證啟用／沒有紀錄／舊 schema／沒有偏移時段（→ unverified），再看 recall_ok、spc_blind
    （spc_blind=None＝沒有可比的 SPC 基準，沒驗證到「隱性」，算 unverified）。"""
    out: dict[str, Any] = {"level": "unverified", "reason": None, "hits": None, "scored": None, "drift_recall": None,
                           "recall_lower": None, "min_windows": None, "normal_single": None, "k": int(k)}
    acc = acceptance if isinstance(acceptance, dict) else None
    if acc is None or acc.get("available") is False:
        return dict(out, reason="no_record")
    out["drift_recall"] = acc.get("drift_recall")
    schema2 = acc.get("schema") == 2
    drift = acc.get("drift") if schema2 else None
    if isinstance(drift, dict):
        h, s = drift.get("single"), drift.get("scored")
        if isinstance(h, int) and isinstance(s, int) and s >= 1:
            out.update(hits=h, scored=s, recall_lower=fpr_lower95(h, s), min_windows=min_windows_for_clean(h, s, int(k)))
    if schema2:
        g = (acc.get("groups") or {}).get(acc.get("primary_group")) or {}
        gs, gn = g.get("single"), g.get("scored")
        if isinstance(gs, int) and isinstance(gn, int) and gn > 0:
            out["normal_single"] = [gs, gn]
    if activation_mode == UNVERIFIED_MODE:
        return dict(out, reason=UNVERIFIED_MODE)  # 模式代碼只引用 activation 的常數（收尾 (8)）
    if not schema2:
        return dict(out, reason="legacy_schema")
    if out["scored"] is None:
        return dict(out, reason="no_drift_record")
    if acc.get("recall_ok") is None:
        return dict(out, reason="no_truth")
    if acc.get("spc_blind") is None:
        return dict(out, reason="spc_unknown")
    if acc.get("recall_ok") is False:
        return dict(out, level="missed")
    if acc.get("spc_blind") is False:
        return dict(out, level="not_hidden")
    if acc.get("recall_ok") is True and acc.get("spc_blind") is True:
        return dict(out, level="verified")
    return dict(out, reason="no_truth")


def grade(item: dict, evidence: dict) -> str | None:
    """clean 的五級標籤（§2.4）；其他判定回 None（還留著／較晚／無法判定是告警事實，不分級）。"""
    if item.get("verdict") != "clean":
        return None
    level = evidence.get("level")
    if level == "verified":
        mw = evidence.get("min_windows")
        return "clean_verified" if mw is not None and int(item.get("n_evaluable") or 0) >= mw else "clean_low_power"
    return {"missed": "clean_missed", "not_hidden": "clean_not_hidden"}.get(str(level), "clean_unverified")


# ---------------------------------------------------------------- 中文（唯一來源）

def _pct(x: float) -> str:
    return "不到 1%" if x < 0.01 else f"約 {int(math.floor(x * 100 + 0.5))}%"


def _when(ts) -> str | None:
    """「01/03 23:59」：與 ``_when_shown`` 同一條規則（有時區換成台灣時間、沒有時區照原樣），只回時間文字；讀不到回 None。
    P1-6 A3（post_p2_plan 待補）：原本照字串原樣印，自家資料線（時間存 UTC）的換線回來時間差 8 小時；呼叫端要用
    ``_zone_of`` 在同一句標出時區寫法。"""
    return _when_shown(ts)[0]


def _zone_of(ts) -> str | None:
    """``_when`` 那個時間的時區寫法（「台灣時間」／「資料未標時區」；讀不到 None），標在同一句的括號裡。"""
    return _when_shown(ts)[1]


def _when_shown(ts) -> tuple[str | None, str | None]:
    """畫面上的資料時間（C1 驗證者：與同列「資料末窗」＝``workbench.shown_time`` 同規則，避免同一列差 8 小時）：
    有時區 → 換成台灣時間，回 (「01/01 20:00」, "台灣時間")；沒有時區 → 照原樣，回 (…, "資料未標時區")，不猜；
    None → (None, None)；讀不懂 → (原字串, None)。``watch_text``、產線頁表格與判定文字（``_when``，P1-6 A3）共用。"""
    if ts is None:
        return None, None
    try:
        t = pd.Timestamp(str(ts))
    except (ValueError, TypeError):
        return str(ts), None
    if pd.isna(t):
        return None, None
    if t.tzinfo is None:
        return t.strftime("%m/%d %H:%M"), "資料未標時區"
    return t.tz_convert("Asia/Taipei").strftime("%m/%d %H:%M"), "台灣時間"


def _duration(minutes: float) -> str:
    if minutes < 60:
        return f"{int(round(minutes))} 分鐘"
    if minutes < 48 * 60:
        return f"{round(minutes / 60, 1):g} 小時"
    return f"{round(minutes / 1440, 1):g} 天"


def _since(item: dict, ts) -> str | None:
    try:
        a, b = pd.Timestamp(str(item.get("start_ts"))), pd.Timestamp(str(ts))
        minutes = (b - a).total_seconds() / 60
    except (ValueError, TypeError):
        return None
    return None if pd.isna(minutes) or minutes < 0 else f"回來約 {_duration(minutes)}後"


def cause_text(item: dict, *, short: bool = False) -> str:
    """「之前發生什麼」：由 B、C 換回 A；資料中斷 3 小時（停機或資料沒收到；本線停機門檻 240 分鐘）；維修或過渡後回來。
    short=True＝圖上標註用（「由 B 換回 A」／「停機後回來」／「維修後回來」）。"""
    causes = item.get("causes") or []
    prods = item.get("prev_products") or []
    parts = []
    if "product_change" in causes and prods:
        parts.append(f"由 {'、'.join(map(str, prods))} 換回 {item.get('product')}")
    if "stop" in causes:
        if short:
            parts.append("停機後回來")
        else:
            gap = item.get("gap_minutes")
            src = _SOURCE_ZH.get(str(item.get("stop_gap_source")), "停機門檻")
            thr = item.get("stop_gap_minutes")
            parts.append(f"資料中斷{'' if gap is None else ' ' + _duration(float(gap))}（停機或資料沒收到；"
                         f"{src}{'' if thr is None else f' {float(thr):g} 分鐘'}）")
    if "nonsteady" in causes:
        parts.append("維修後回來" if short else "維修或過渡後回來")
    return ("；" if not short else "、").join(parts) or ("回來" if short else "")


def start_text(item: dict) -> str:
    """「回來的時間」（表格第一欄，P1-6 A2；§8.1）：「01/03 17:00 起」；回來後最前面不足一個時段、沒有評分的列要講
    （窗格線從資料第 0 列固定切，那段正是殘留最明顯的時候；§11-7、T-R18d）。
    P1-6 A3：時間依 shown_time 規則（有時區換成台灣時間、沒有時區照原樣），括號裡先寫時區寫法（同一段資料只有一種）。"""
    head = f"{_when(item.get('start_ts')) or '時間未記錄'} 起"
    zone = _zone_of(item.get("start_ts"))
    notes = [zone] if zone else []
    first = item.get("first_window_ts")
    gap = item.get("unscored_minutes")
    if not first:
        notes.append("回來後還沒有完整時段，未評分")
    elif gap is not None and float(gap) > 0:
        notes.append(f"第一個完整時段 {_when(first)} 起；之前約 {_duration(float(gap))}不足一個時段、未評分")
    return head + (f"（{'；'.join(notes)}）" if notes else "")


def _label(item: dict, evidence: dict) -> str:
    v = item.get("verdict")
    if v == "clean":
        return CLEAN if grade(item, evidence) == "clean_verified" else NOT_SEEN
    cleared = (f"，第 {int(item['cleared_index']) + 1} 段起告警已解除（偏移不一定已消失）"
               if item.get("recovered") and item.get("cleared_index") is not None else "")
    if v == "residual":
        return f"回來時有持續偏移{cleared}" if cleared else "還留著偏移"
    if v == "drift_later":
        return f"回來後較晚才確認偏移{cleared}"
    return "無法判定"


def basis_text(item: dict, *, k: int, window: int | None = None) -> str:
    """「根據」句（§8.1）：根據幾個時段（少於 5 段加「時段太少，把握低」，Q-R1）＋只寫事實的經過。
    window 保留給畫面寫「每段幾筆」（本函式目前不用）。"""
    m = max(int(k), 2)
    n = int(item.get("n_evaluable") or 0)
    low = "（時段太少，把握低）" if n < LOW_EVIDENCE_WINDOWS else ""
    head = f"根據 {n} 個時段{low}："
    v, reason = item.get("verdict"), item.get("reason")
    singles = [int(x) + 1 for x in item.get("single_positions") or []]
    first_single = singles[0] if singles else None
    on = None if item.get("onset_index") is None else int(item["onset_index"]) + 1
    cf = None if item.get("confirm_index") is None else int(item["confirm_index"]) + 1
    cl = None if item.get("cleared_index") is None else int(item["cleared_index"]) + 1
    prev_alarm = bool(item.get("prev_alarm")) and v in ("residual", "drift_later")
    if v == "clean":
        body = f"回來後前 {m} 段與整段都沒有持續告警"
    elif v == "residual":
        span = ""
        a, b = _when(item.get("onset_ts")), _when(item.get("confirm_ts"))
        if a and b:
            zone = _zone_of(item.get("onset_ts"))
            span = f"（{a}–{b}{'，' + zone if zone else ''}）"
        if reason == "early_single":
            body = f"回來第 {first_single} 段單次超標，第 {on} 段起連續超標、第 {cf} 段確認持續{span}"
        else:
            body = (f"回來後第 {on} 段就超標" if on == 1 else f"回來後第 {on} 段起超標") + f"，第 {cf} 段確認持續{span}"
        if cl:
            body += f"，第 {cl} 段起未再超標"
    elif v == "drift_later":
        since = _since(item, item.get("confirm_ts"))
        since = f"（{since}）" if since else ""
        early = first_single is not None and first_single <= m and (on or 0) > m
        if early:
            body = f"回來第 {first_single} 段單次超標；第 {cf} 段起才確認持續{since}，相隔較久，無法判斷是否與換線有關"
            if cl:
                body += f"；第 {cl} 段起未再超標"
        else:
            body = f"回來後前 {m} 段沒有超標，第 {on} 段起超標、第 {cf} 段確認持續{since}"
            body += f"，第 {cl} 段起未再超標；無法判斷是否與換線有關" if cl else "；無法判斷是否與換線有關"
        if not cl and not prev_alarm:
            body += "。換線復歸程序與當下設備都要查"
    elif reason == "too_short":
        u = int(item.get("n_unavailable") or 0)
        body = f"回來後只有 {n} 個可判讀時段（不到 {m} 段）{f'，另有 {u} 段無法判讀' if u else ''}，無法判定"
    elif reason == "single_in_reentry":
        body = f"回來後第 {first_single} 段單次超標，未連續，無法確認是否乾淨"
    elif reason == "unconfirmed_tail":
        if item.get("open"):
            body = f"回來第 {first_single} 段單次超標，待下一段確認"
        elif item.get("at_data_end"):
            end, zone = _when(item.get("data_end_ts")), _zone_of(item.get("data_end_ts"))
            end = f"（截至 {end}{'，' + zone if zone else ''}）" if end else ""
            body = f"回來第 {first_single} 段單次超標，資料到此為止{end}，未能確認是否持續"
        else:
            body = f"回來第 {first_single} 段超標後這段就結束了，未能確認是否持續"
    elif reason == "interrupted":
        body = "回來後的超標被無法判讀的時段打斷，可能其實持續存在"
    elif reason == "frequent_singles":
        body = (f"整段 {n} 個時段中有 {int(item.get('n_single') or 0)} 次單次超標（未連續），比參考值多"
                f"（若正常期單次超標率是 {FREQUENT_SINGLES_P0:.0%}，{n} 個時段通常不超過 {max_singles(n)} 次），不能說乾淨")
    else:
        body = "無法判定"
    return head + body + "。"


def _clean_sentence(item: dict, evidence: dict) -> str:
    g = grade(item, evidence)
    if g == "clean_unverified":
        if evidence.get("reason") == "legacy_schema":
            return ("這個模型是舊版驗收，沒有記錄偵測率用幾個時段量得，視同未驗證，所以不能據此說乾淨；"
                    "重新驗收後才可能寫「乾淨回來了」。")
        return "這個模型抓偏移的能力未驗證，不能據此說乾淨。"
    if g == "clean_missed":
        return "這個模型驗收時漏抓已知偏移，不能據此說乾淨。"
    if g == "clean_not_hidden":
        return "驗收用的偏移單一儀表就看得出來，沒驗證到隱性偏移，不能據此說乾淨。"
    h, s = evidence.get("hits"), evidence.get("scored")
    lower = float(evidence.get("recall_lower") or 0.0)  # verified 一定有下限（evidence_of 只在有 scored 時給 verified）
    n, k = int(item.get("n_evaluable") or 0), int(evidence.get("k") or 2)
    y = clean_miss(lower, n, k=k)
    # 「至少 L%」取無條件捨去（不把 54.9% 說成 55%）；漏看估計是「約」，四捨五入
    lead = (f"這個模型驗收時 {s} 個時段抓到 {h} 個，保守估計偵測率至少 {int(math.floor(lower * 100))}%；"
            "用這個數字估算，跟驗收偏移一樣強的殘留")
    looks = "看起來像這樣的機率"
    if g == "clean_verified":
        return lead + f"{looks}{_pct(y)}（不到 5%）。" + _ASSUMPTIONS.format(s=s)
    mw = evidence.get("min_windows")
    if mw is None:
        never = "這個模型的偵測力證據不足，回來後再多時段也不會寫「乾淨回來了」，要重新驗收、量更多時段。"
        if y <= MAX_MISS_FOR_CLEAN:
            tail = f"{looks}目前估計{_pct(y)}，但之後的時段估計會回升；{never}"
        else:
            tail = f"{_pct(y)}會看起來像這樣，所以不能說乾淨；{never}"
    elif y <= MAX_MISS_FOR_CLEAN:  # addendum 第 1 點：n < M 但當下估計已 ≤ 5%，不得用通用的「所以不能說乾淨」
        tail = (f"{looks}目前估計{_pct(y)}，但這個模型允許的單次超標數會在之後的時段跳階、估計會回升；"
                f"保守起見至少要 {mw} 個時段才寫『乾淨回來了』。")
    else:
        tail = f"{_pct(y)}會看起來像這樣，所以不能說乾淨；這個模型回來後要至少 {mw} 個時段才會寫「乾淨回來了」。"
    return lead + tail + _ASSUMPTIONS.format(s=s)


def _notes_text(item: dict) -> str:
    out = []
    for note in item.get("notes") or []:
        c, n = note.get("code"), int(note.get("count") or 0)
        if c == "singles_after":
            out.append(f"之後有 {n} 次單次超標（在參考值預期範圍內）。")
        elif c == "interrupted_after":
            out.append(f"這段之後還有 {n} 次超標被無法判讀的時段打斷。")
        elif c == "tail_unconfirmed":
            out.append("最後一段單次超標未能確認。")
        elif c == "singles_after_clear":
            out.append(f"解除後還有 {n} 次單次超標。")
    return "".join(out)


def verdict_text(item: dict, evidence: dict, *, short: bool = False) -> str:
    """判定的中文（統計列、表格、hover、CSV、待辦加註的唯一來源）。short=True＝短標籤（point 的 ``reentry_zh``）。

    「進行中／靜態資料到此為止」只讀 item 自己的 ``open``（只有 stream）／``at_data_end``＋``data_end_ts``（只有靜態），
    畫面層不得自己補字（GAP-9）。clean 的標籤依 ``grade``；其他判定只寫告警事實。"""
    label = _label(item, evidence)
    if short:
        return label
    k = int(item.get("k") or evidence.get("k") or 2)
    text = f"{label}。{basis_text(item, k=k)}"
    v = item.get("verdict")
    if v == "clean":
        text += _clean_sentence(item, evidence)
    elif v == "insufficient" and item.get("reason") == "frequent_singles" and evidence.get("normal_single"):
        s, n = evidence["normal_single"]
        rate = s / n
        text += (f"（這個模型驗收時在正常資料上的單窗超標比例（含連續超標的時段）是 {s}/{n}＝{_pct(rate).replace('約 ', '')}"
                 + ("，本來就偏高，這一條比較容易出現。）" if rate > FREQUENT_SINGLES_P0 else "。）"))
    text += _notes_text(item)
    if item.get("prev_alarm") and v in ("residual", "drift_later"):
        text += f"換線前做 {item.get('prev_product')} 時已經有持續異常，換線回來後仍在，不一定是換線造成的。"
    if item.get("open"):
        if v in ("clean", "insufficient") or item.get("recovered"):
            text += "（這段還在進行，之後可能改判）"
    elif item.get("at_data_end") and not (v == "insufficient" and item.get("reason") == "unconfirmed_tail"):
        end, zone = _when(item.get("data_end_ts")), _zone_of(item.get("data_end_ts"))
        text += f"（截至資料最後一筆{' ' + end if end else ''}{'，' + zone if end and zone else ''}）"
    return text


# ---------------------------------------------------------------- 段落（§1.2）與 point 標註（§4.5）

def _segment_bounds(a: dict, segs: np.ndarray, training_rows, stop_gap_minutes: float):
    """依時間順序逐一產生每個可評分段的 (段號, 起列 r, 末列, 前一可評分列 j, 原因, 是否建模段, between)。"""
    n = a["n"]
    train = np.zeros(n, dtype=bool)
    rows = [int(x) for x in (training_rows or []) if 0 <= int(x) < n]
    train[rows] = True
    ids, first = np.unique(segs, return_index=True)
    _, last_rev = np.unique(segs[::-1], return_index=True)
    last = n - 1 - last_rev
    order = sorted((int(f), int(s), int(e)) for s, f, e in zip(ids, first, last) if s >= 0)
    seen: dict[Any, set] = {}
    prev_end = None
    for r, sid, end in order:
        machine = _at(a["machine"], r)
        cur = {"ts": _ts(a, r), "product": _at(a["product"], r), "machine": machine}
        prev = None
        if prev_end is not None:
            prev = {"ts": _ts(a, prev_end), "product": _at(a["product"], prev_end),
                    "machine": _at(a["machine"], prev_end)}
        between = _between(a, prev_end, r)
        causes = boundary_causes(prev, cur, between, seen_products=seen.get(machine, set()),
                                 stop_gap_minutes=stop_gap_minutes)
        baseline = bool(train[r:end + 1].any())
        yield sid, r, end, prev_end, causes, baseline, between, cur
        if cur["product"] is not None:
            seen.setdefault(machine, set()).add(cur["product"])
        prev_end = end


def _prev_products(between: dict, prev_product, product) -> list:
    """之前做的產品（§1.2）：之間（同機台）依出現順序、去重、不等於回來的產品；沒有時取前一個可評分列的產品（若不同）。"""
    prods = [p for p in between["products"] if p != product]
    if not prods and prev_product is not None and prev_product != product:
        prods = [prev_product]
    return prods


def _is_reentry(causes: list[str], baseline: bool) -> bool:
    return bool(causes) and causes[0] not in NOT_REENTRY and not baseline


def reentries(points: list[dict], frame: pd.DataFrame, segs, *, k: int, stop_gap_minutes: float,
              stop_gap_source: str | None, training_rows, evidence: dict, stream: bool = False) -> list[dict]:
    """每個換線回來的段一筆（依時間）：segment, start_row, end_row（不含）, start_ts, first_window_ts,
    unscored_minutes（回來後第一個完整時段之前未評分的分鐘數）, causes, prev_products, product, prev_product,
    gap_minutes, prev_alarm, open（只有 stream）, at_data_end／data_end_ts（只有靜態）, stop_gap_minutes, stop_gap_source,
    k, ＋``judge`` 的輸出＋grade／label（``verdict_text``）／label_short；residual／drift_later 另帶 ``episode``
    （這段第一個持續異常期間，``first_episode``；其他判定為 None），供「待辦」欄找對應的待辦（批次 A3）。

    points＝時間線的已評分窗（``score_timeline`` 的 all_points；每窗帶 ``segment``）。segs＝每列段號（``_timeline_scope``）。
    training_rows_ok 為 False 時呼叫端不呼叫本函式（§1.2）。不讀標準答案。"""
    a = _arrays(frame)
    segs = np.asarray(segs, dtype=int)
    n = a["n"]
    if n == 0:
        return []
    by_seg: dict[int, list[dict]] = {}
    for p in points:
        if p.get("segment") is not None:
            by_seg.setdefault(int(p["segment"]), []).append(p)
    data_end_ts = _ts(a, n - 1)
    out = []
    for sid, r, end, j, causes, baseline, between, cur in _segment_bounds(a, segs, training_rows, stop_gap_minutes):
        if not _is_reentry(causes, baseline):
            continue
        pts = by_seg.get(sid, [])
        res = judge(pts, k=k)
        prev_pts = by_seg.get(int(segs[j]), []) if j is not None else []
        prev_product = _at(a["product"], j) if j is not None else None
        prods = _prev_products(between, prev_product, cur["product"])
        first_ts = pts[0].get("ts") if pts else None
        unscored = None
        if pts and a["ns"] is not None:
            unscored = float(a["ns"][int(pts[0]["start"])] - a["ns"][r]) / 6e10
        reaches_end = end == n - 1
        item = {
            "segment": sid, "start_row": r, "end_row": end + 1, "start_ts": cur["ts"], "first_window_ts": first_ts,
            "unscored_minutes": unscored, "causes": list(causes), "prev_products": prods if "product_change" in causes
            else [], "product": cur["product"], "prev_product": prev_product,
            "gap_minutes": between["max_gap_minutes"], "prev_alarm": prev_alarm_of(prev_pts),
            "open": bool(stream and reaches_end), "at_data_end": bool(not stream and reaches_end),
            "data_end_ts": data_end_ts if (not stream and reaches_end) else None,
            "stop_gap_minutes": float(stop_gap_minutes), "stop_gap_source": stop_gap_source, "k": int(k),
            **res,
        }
        item["episode"] = first_episode(pts) if item["verdict"] in ("residual", "drift_later") else None
        item["grade"] = grade(item, evidence)
        item["label_short"] = verdict_text(item, evidence, short=True)
        item["label"] = verdict_text(item, evidence)
        out.append(item)
    return out


def first_episode(points_of_segment: list[dict]) -> dict | None:
    """這段第一個持續異常期間的資料範圍 ``{start_ts, last_seen_ts, start_row, last_seen_row}``（設計 §5.1；批次 A3）：
    與自動監控開待辦用的期間同一套規則（``episodes.incident_episodes``：無法判讀不結束期間、正常窗解除；時間存 UTC），
    只取這段的第一個——不是「起點到段尾」，否則同一段後面另起的那件待辦也會被對到（第二輪 R2-S4）。沒有 → None。"""
    rows = [{**p, "start_ts": p.get("ts"), "end_ts": p.get("evaluated_at"), "new_segment": False}
            for p in points_of_segment]
    eps = incident_episodes(rows, "process")
    if not eps:
        return None
    return {k: eps[0].get(k) for k in ("start_ts", "last_seen_ts", "start_row", "last_seen_row")}


_CASE_STATE = {"open": "待認領", "ack": "處理中"}


def todo_case(item: dict, incidents: list[dict], *, line: dict) -> dict | None:
    """「待辦」欄對應的那件待辦（§5.1；批次 A3）：只看 residual／drift_later 的段；用這段第一個持續異常期間
    （``item['episode']``）在 incidents 裡找同一條線、製程種類、資料期間有交集的——與 ``IncidentStore.upsert_episode``
    併案同一個判斷（``events.first_overlapping``：多件取最早一件）。沒有期間或查不到 → None。"""
    ep = item.get("episode")
    if item.get("verdict") not in ("residual", "drift_later") or not isinstance(ep, dict):
        return None
    return events.first_overlapping(list(incidents or []), line=line, kind="process", episode=ep)


def _case_data_time(case: dict, value) -> tuple[str | None, str | None]:
    """待辦存的資料時間（UTC）：期間本身是沒有時區的資料（``naive_time``）→ 換回原本的寫法、標「資料未標時區」
    （與待辦卡片 ``workbench.incident_time`` 同規則，不標成台灣時間）。"""
    if value and (case.get("episode") or {}).get("naive_time") and not is_naive(value):
        value = local_text(value)
    return _when_shown(value)


def todo_text(item: dict, case: dict | None, *, status: dict | None = None, line_body: dict | None = None) -> str:
    """「待辦」欄的中文（§5.1；批次 A3）。case＝``todo_case`` 的結果；status＝``monitor.status``（None＝呼叫端沒給）；
    line_body＝這條線的監控狀態（``status['lines']`` 裡這條線的那筆，沒有＝None）。

    - 不是 residual／drift_later 的段：「—」（沒有持續告警就不會有待辦）。
    - 查到：「待辦 #INC-0012（待認領／處理中）」；已結案：「（已於 10/08 10:05 結案，台灣時間）」；訊號已解除、還沒結案：
      「（異常已於 … 解除，…；請確認後結案）」。
    - 查不到：「尚未開待辦（自動監控上次執行：…）」（這條線上一輪沒寫入時接監控線狀態的白話原因）；從未執行
      「（自動監控還沒有執行過）」；狀態讀不到「（自動監控狀態讀不到）」。**絕不寫「已開待辦」**，除非真的查到。
    時間依 shown_time 規則（``_when_shown``），時區寫法標在同一個括號裡。"""
    if item.get("verdict") not in ("residual", "drift_later"):
        return "—"
    if not isinstance(item.get("episode"), dict):
        return "（這筆沒有記錄異常期間，無法對應待辦）"
    if case is not None:
        head = f"待辦 #{case.get('id')}"
        if case.get("status") == "closed":
            t, z = _when_shown(case.get("closed_at"))
            return head + (f"（已於 {t} 結案{'，' + z if z else ''}）" if t else "（已結案）")
        if case.get("signal") == "cleared":
            t, z = _case_data_time(case, (case.get("episode") or {}).get("cleared_ts"))
            when = f"已於 {t} 解除{'，' + z if z else ''}" if t else "已解除"
            return head + f"（異常{when}；請確認後結案）"
        return head + f"（{_CASE_STATE.get(str(case.get('status')), '狀態未記錄')}）"
    if status is None:
        return "尚未開待辦"
    if status.get("state") == "unknown":
        return "尚未開待辦（自動監控狀態讀不到）"
    last = (line_body or {}).get("last") or {}
    at = last.get("at")
    if not at:
        run = status.get("last_run") or status.get("last_check") or {}
        at = run.get("finished_at") or run.get("started_at")
    if not at:
        return "尚未開待辦（自動監控還沒有執行過）"
    t, z = _when_shown(at)
    why = f"；{last['message']}" if last.get("at") and last.get("ok") is False and last.get("message") else ""
    return f"尚未開待辦（自動監控上次執行：{t}{'，' + z if z else ''}{why}）"


def annotate_points(points: list[dict], items: list[dict]) -> None:
    """把判定寫進每個 point（畫圖只靠 point 自己的欄位，門檻 slider 重畫也保留，§4.5）：``reentry``（代碼）、
    ``reentry_zh``（短標籤）、``reentry_mark``（'start'＝回歸段第一個已評分窗／'period'＝回歸期其餘的窗／None）、
    ``reentry_mark_text``（只在 start：「由 B 換回 A 17:00（台灣時間）」；時間依 shown_time 規則，P1-6 A3）。
    不是回歸段的窗四個欄位都是 None。"""
    by_seg: dict[int, list[dict]] = {}
    for p in points:
        for key in POINT_KEYS:
            p[key] = None
        if p.get("segment") is not None:
            by_seg.setdefault(int(p["segment"]), []).append(p)
    for it in items:
        pts = by_seg.get(int(it["segment"]), [])
        if not pts:
            continue
        m = max(int(it.get("k") or 2), 2)
        ev = [i for i, p in enumerate(pts) if p.get("status") != "unavailable"]
        last = ev[min(len(ev), m) - 1] if ev else len(pts) - 1
        for i, p in enumerate(pts):
            p["reentry"], p["reentry_zh"] = it["verdict"], it["label_short"]
            p["reentry_mark"] = "start" if i == 0 else ("period" if i <= last else None)
        when, zone = _when(it.get("start_ts")), _zone_of(it.get("start_ts"))
        hm = when.split(" ")[-1] + (f"（{zone}）" if zone else "") if when else ""
        pts[0]["reentry_mark_text"] = f"{cause_text(it, short=True)} {hm}".strip()


def watch(frame: pd.DataFrame, segs, *, k: int, window: int, stop_gap_minutes: float, training_rows) -> dict | None:
    """首頁「換線回來觀察中」（§5.2；批次 C1 接到 ``_score_current``）：**資料最後一列**所在段是換線回來的段，且這段的
    **完整窗數**（窗格從資料第 0 列起每 window 列一格，與 ``poll_once`` 相同；只用分段，不知道哪些窗會無法判讀）
    < m＝max(k, 2) 時回傳 ``{since_ts, causes, prev_products, product, gap_minutes, stop_gap_minutes, n_windows, m}``；
    否則 None。訓練列不合法（no_training_rows）或停機門檻衝突 → None（不出觀察提示）。燈號口徑不受影響。"""
    n = len(frame)
    if n == 0 or not training_rows_ok(training_rows, n):
        return None
    if stop_gap_conflict(frame, stop_gap_minutes=float(stop_gap_minutes)) is not None:
        return None
    segs = np.asarray(segs, dtype=int)
    if segs[-1] < 0:
        return None
    a = _arrays(frame)
    last = None
    for bound in _segment_bounds(a, segs, training_rows, stop_gap_minutes):
        last = bound
    if last is None:
        return None
    sid, r, end, j, causes, baseline, between, cur = last
    if end != n - 1 or not _is_reentry(causes, baseline):
        return None
    w = int(window)
    first = -(-r // w) * w
    n_windows = max(0, (n - first) // w)
    m = max(int(k), 2)
    if n_windows >= m:
        return None
    prods = _prev_products(between, _at(a["product"], j) if j is not None else None, cur["product"])
    return {"since_ts": cur["ts"], "causes": list(causes), "prev_products": prods if "product_change" in causes else [],
            "product": cur["product"], "gap_minutes": between["max_gap_minutes"],
            "stop_gap_minutes": float(stop_gap_minutes), "n_windows": int(n_windows), "m": m}


def watch_text(w: dict) -> str:
    """首頁「換線回來觀察中」那一行（§5.2；批次 C1）。w＝``watch`` 的回傳，另加 ``stop_gap_source``（'line'／'global'）
    與 ``lamp_ts``（燈號那一窗結束的資料時間）。只因停機回來的段用停機的句型（addendum 第 5 點、Q-R2）。

    0 個完整時段時燈號窗仍停在換線（停機）前，要寫明「燈號仍是換線前（時間）的結果」；1 個以上時燈號窗已經是回來後的
    時段，只寫已有幾個、至少幾段才能判定（不再說是換線前）。用「完整時段」不用「可判讀時段」：這裡只看分段，不知道哪些
    窗會無法判讀（完整時段已達 m 但其中有無法判讀的，提示消失、產線頁仍是「無法判定」——已知差異，§11）。
    時間照同列「資料末窗」（``workbench.shown_time``）的規則：有時區換成台灣時間、沒有時區照原樣，句尾寫明（``_when_shown``）。"""
    causes = list(w.get("causes") or [])
    since, since_zone = _when_shown(w.get("since_ts"))
    since = since or "時間未記錄"
    stop_only = causes == ["stop"]
    if stop_only:
        gap, thr = w.get("gap_minutes"), w.get("stop_gap_minutes")
        src = _SOURCE_ZH.get(str(w.get("stop_gap_source")), "停機門檻")
        head = (f"停機後回來觀察中：資料中斷{'' if gap is None else ' ' + _duration(float(gap))}"
                f"（{src}{'' if thr is None else f' {float(thr):g} 分鐘'}），{since} 起，")
    else:
        cause = cause_text(w) or "回來"
        head = f"換線回來觀察中：{cause}" + (f"，{since} 起，" if cause.endswith("）") else f"（{since} 起），")
    n, m = int(w.get("n_windows") or 0), int(w.get("m") or 2)
    if n > 0:
        return head + f"已有 {n} 個完整時段，至少 {m} 段才能判定。" + _zone_note(since_zone)
    lamp, lamp_zone = _when_shown(w.get("lamp_ts"))
    return (head + f"還沒有完整時段；燈號仍是{'停機' if stop_only else '換線'}前{f'（{lamp}）' if lamp else ''}的結果。"
            + _zone_note(*(z for z in (since_zone, lamp_zone) if z)))


def _zone_note(*zones: str | None) -> str:
    """提示句尾的時區說明（同一份資料的時間只有一種寫法，只寫一次）；兩個時間的寫法不同就分別寫出，不合併成一個。"""
    zs = list(dict.fromkeys(z for z in zones if z))
    if not zs:
        return ""
    if zs == ["台灣時間"]:
        return "（以上為台灣時間）"
    if zs == ["資料未標時區"]:
        return "（以上時間照資料原樣，資料未標時區）"
    return f"（回來時間：{zs[0]}；燈號時間：{zs[-1]}）"
