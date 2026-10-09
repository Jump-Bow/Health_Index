"""P1-6 批次 A1：換線回來的那一段——自動標示＋依計算結果判定（判定核心）WHY 測試（Rule 9）。

WHY：本專案要回答的就是「A → 換做 B/C 或停機 → 回頭做 A 時，A 有沒有隱性殘留偏移」（DoD-3）。舊的 :8050 畫面
用「產品代號＝A、又不是建模段、又不在已知偏移段」貼「乾淨回歸」（鋼廠 584 窗標了 351 個，資料根本沒換過線），
而且那是**標準答案**，不是計算結果。新規則只看資料本身找出「真的換過線（或停機、維修）之後回來」的段落，
再只用告警的同一套結果（連續 2 段超標＝持續告警）判定，並依模型**驗收時量到的偵測力**決定能不能說「乾淨」。

這些測試在下列任一情況回來時必須失敗：
- 沒看到告警就說乾淨（回歸期或整段超標過多、時段不夠、偵測力沒驗證過、偵測率只量了幾個時段卻用點估計）；
- 斷續的殘留被歸成「較晚」、很久以後的獨立偏移被歸成「殘留」、告警已解除還寫「還留著」；
- 用產品代號或標準答案貼標籤（不分機台、不看停機門檻、資料開頭或第一次做的產品被當成「換回來」）；
- 沒有訓練列的模型照樣判定（會把 B 段判成「由 A 換回 B」）；
- D6 封存報告帶上判定。

設計：scratchpad p1/reentry/design_final3.md §1–§4、§9 批次 A1；addendum_main.md（主代理裁定，優先）。
使用者裁決：Q-R1（最少 2 段、少於 5 段橘字）、Q-R2（停機後回來也算、用每線停機門檻）、Q-R7（保守措辭）。
"""
import dataclasses
import itertools
import os
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.adapters import registry
from health_index.adapters.base import GroundTruth
from health_index.deploy import activation, demo, reentry
from health_index.deploy.bundle import load, save
from health_index.deploy.episodes import incident_episodes
from health_index.interface import ProcessDataset

_TEP_DATA = os.path.join("data", "tep", "m1d00.mat")
_needs_tep = pytest.mark.skipif(not os.path.exists(_TEP_DATA), reason="TEP .mat 未下載（data/tep/）")
_T0 = pd.Timestamp("2026-01-01 00:00")


def _pts(pattern, *, k=2, w=10, ts0=_T0):
    """依字元串造一段的每窗分數（'.' 未超標、'X' 超標、'U' 無法判讀）；連續計數與 runner.poll_once 相同（U 歸零）。"""
    out, cons = [], 0
    for i, c in enumerate(pattern):
        base = dict(start=i * w, end=(i + 1) * w, ts=str(ts0 + pd.Timedelta(minutes=i * w)),
                    evaluated_at=str(ts0 + pd.Timedelta(minutes=(i + 1) * w - 1)), segment=0)
        if c == "U":
            cons = 0
            out.append(dict(base, status="unavailable", raw_alarm=None, persisted_alarm=False))
            continue
        raw = c == "X"
        cons = cons + 1 if raw else 0
        out.append(dict(base, raw_alarm=raw, persisted_alarm=cons >= k,
                        status="alarm" if cons >= k else ("pending" if raw else "healthy")))
    return out


def _claims_clean(text):
    """文字是否**宣稱**乾淨（「乾淨回來了」在引號裡只是說明「要幾段才會寫」，不算宣稱）。"""
    for q in ("「乾淨回來了」", "『乾淨回來了』"):
        text = text.replace(q, "")
    return "乾淨回來了" in text


# ---------------------------------------------------------------- T-R1 judge 邊界表

_TABLE = [
    # (型態, verdict, reason, recovered, cleared_index)
    ("", "insufficient", "too_short", False, None),
    (".", "insufficient", "too_short", False, None),
    ("X", "insufficient", "too_short", False, None),
    ("U", "insufficient", "too_short", False, None),
    ("UX", "insufficient", "too_short", False, None),
    ("..", "clean", None, False, None),
    (".....", "clean", None, False, None),
    ("UU..", "clean", None, False, None),
    ("X.", "insufficient", "single_in_reentry", False, None),
    ("X....", "insufficient", "single_in_reentry", False, None),
    (".X.X.", "insufficient", "single_in_reentry", False, None),
    (".X...", "insufficient", "single_in_reentry", False, None),
    (".X", "insufficient", "unconfirmed_tail", False, None),
    ("XU.", "insufficient", "interrupted", False, None),
    ("XUX..", "insufficient", "interrupted", False, None),
    ("XX", "residual", "onset_in_reentry", False, None),
    ("XXXXX", "residual", "onset_in_reentry", False, None),
    ("XX.XX", "residual", "onset_in_reentry", False, None),
    ("XXU", "residual", "onset_in_reentry", False, None),
    (".XX..", "residual", "onset_in_reentry", True, 3),
    ("XX......", "residual", "onset_in_reentry", True, 2),
    ("XXU.", "residual", "onset_in_reentry", True, 2),
    ("X.XXX", "residual", "early_single", False, None),
    (".X.XX", "residual", "early_single", False, None),
    ("X...XX", "residual", "early_single", False, None),
    ("X.XX..", "residual", "early_single", True, 4),
    ("..XX", "drift_later", None, False, None),
    ("...XX", "drift_later", None, False, None),
    ("X....XX", "drift_later", None, False, None),
    ("..XX..", "drift_later", None, True, 4),
    ("...XX.", "drift_later", None, True, 5),
    ("....X", "clean", None, False, None),
    ("..X.X", "clean", None, False, None),
    ("..XU..", "clean", None, False, None),
    ("..X.X.X", "insufficient", "frequent_singles", False, None),
    ("..X.X.X.X.X", "insufficient", "frequent_singles", False, None),
    ("..XUXUXU", "insufficient", "frequent_singles", False, None),
]


@pytest.mark.parametrize("pattern,verdict,reason,recovered,cleared", _TABLE)
def test_tr1_judge_boundary_table(pattern, verdict, reason, recovered, cleared):
    """T-R1 WHY：「沒看到告警就判乾淨」「回歸期或整段超標過多卻判乾淨」「斷續的殘留被歸成較晚」「很久以後的
    獨立偏移被歸成殘留（H＝5）」「已解除的寫成還留著」任一回歸都會讓這張表某一格失敗（設計 §2.3）。"""
    r = reentry.judge(_pts(pattern), k=2)
    assert (r["verdict"], r["reason"]) == (verdict, reason), pattern
    assert r["recovered"] is recovered and r["cleared_index"] == cleared, pattern
    assert r["n_windows"] == len(pattern) and r["n_evaluable"] == len(pattern.replace("U", ""))


def test_tr1_k1_still_needs_two_windows():
    """T-R1 WHY（Q-R1：最少 2 段＝m＝max(k, 2)）：k＝1 時若回歸期跟著變成 1 段，1 窗就能判乾淨。"""
    assert reentry.judge(_pts(".", k=1), k=1)["reason"] == "too_short"
    assert reentry.judge(_pts("..", k=1), k=1)["verdict"] == "clean"


def test_tr1_onset_confirm_and_singles_are_reported():
    """判定附帶的位置（畫面「根據」句與待辦加註要用）：起點、確認點、單次超標位置都以「可判讀時段」計（U 不算）。"""
    r = reentry.judge(_pts("X...XX"), k=2)
    assert (r["onset_index"], r["confirm_index"]) == (4, 5) and r["single_positions"] == [0]
    r = reentry.judge(_pts("U..X.X."), k=2)
    assert r["verdict"] == "clean" and r["single_positions"] == [2, 4] and r["n_unavailable"] == 1


def test_tr1_recovered_uses_the_same_rule_as_incident_cleared():
    """WHY（設計 §2.2、§13-3：recovered 要與待辦的「異常已解除」同一條規則，不是 runner.alarm_episodes）：
    使用者在待辦卡片上看到「異常已解除」用的是 ``episodes.incident_episodes``；兩邊對同一份分數說法不同時，
    產線頁會寫「告警已解除」而待辦仍在進行（或相反）。窮舉長度 ≤ 7 的所有型態逐一比對。"""
    checked = 0
    for n in range(1, 8):
        for combo in itertools.product(".XU", repeat=n):
            pts = _pts("".join(combo))
            r = reentry.judge(pts, k=2)
            eps = incident_episodes([dict(p, start_ts=p["ts"], end_ts=p["evaluated_at"]) for p in pts], "process")
            if not eps:
                assert r["recovered"] is False
                continue
            checked += 1
            last = eps[-1]
            assert r["recovered"] is (last["signal"] == "cleared"), combo
            if r["recovered"]:
                ev = [p for p in pts if p["status"] != "unavailable"]
                assert ev[r["cleared_index"]]["end"] == last["cleared_row"], combo
    assert checked > 500  # 前置：真的比對到有持續異常的型態


# ---------------------------------------------------------------- T-R1b 漏看估計、信賴下限、最少時段

def test_tr1b_max_singles_table():
    """T-R1b WHY：frequent_singles 的參考值（p0＝5%、α＝1%）查表（設計 §2.2-4）。"""
    expect = {2: 1, 3: 1, 4: 2, 9: 2, 10: 3, 17: 3, 18: 4, 26: 4, 27: 5, 30: 5, 50: 7, 100: 11, 200: 18}
    assert {n: reentry.max_singles(n) for n in expect} == expect


def test_tr1b_clean_miss_lower_bound_and_min_windows():
    """T-R1b WHY（Q-R7）：「乾淨回來了」要用驗收偵測率的**單側 95% 信賴下限**代入漏看估計，並採單調化的最少時段數
    （設計 §2.4 查表）。改回點估計 → min_windows(5,5) 變 2；改成逐 n 判 → 8/10 時 9 段就會寫乾淨。"""
    lo = activation.fpr_lower95
    assert reentry.clean_miss(1.0, 2, k=2) == 0
    for (p, n), v in {(0.52, 5): 0.1382, (0.6, 7): 0.0360, (0.52, 10): 0.0388}.items():
        assert reentry.clean_miss(p, n, k=2) == pytest.approx(v, abs=1e-3)
    for (h, s), v in {(5, 5): 0.5493, (4, 5): 0.3426, (10, 10): 0.7411, (8, 10): 0.4931}.items():
        assert lo(h, s) == pytest.approx(v, abs=1e-3)
    for (h, s, n), v in {(5, 5, 2): 0.2031, (5, 5, 5): 0.1142, (5, 5, 7): 0.0605, (5, 5, 8): 0.0395,
                         (4, 5, 10): 0.2066, (10, 10, 3): 0.0670, (10, 10, 4): 0.0302,
                         (8, 10, 9): 0.0486, (8, 10, 10): 0.0527}.items():
        assert reentry.clean_miss(lo(h, s), n, k=2) == pytest.approx(v, abs=1e-3)
    expect = {(5, 5): 8, (4, 5): 21, (3, 5): 63, (10, 10): 4, (9, 10): 7, (8, 10): 11, (20, 20): 2, (1, 1): None,
              (2, 2): 44, (3, 3): 19, (7, 10): 15, (15, 20): 8}
    assert {hs: reentry.min_windows_for_clean(*hs, 2) for hs in expect} == expect


def test_tr1b_min_windows_is_the_definition_not_an_approximation():
    """WHY（設計 §2.4、§13-7：區塊掃描只在網格上核對過單調性，NOT VERIFIED 為一般證明）：最少時段數的**定義**是
    「n0 ≤ n ≤ 200 的每一個 n 漏看估計都 ≤ 5%」。這裡用逐 n 的直接定義重算，與實作逐值比對。"""
    for hits, scored in [(5, 5), (8, 10), (9, 10), (4, 5), (6, 10), (2, 3), (15, 20)]:
        p = activation.fpr_lower95(hits, scored)
        bad = [n for n in range(2, reentry.MIN_WINDOWS_CAP + 1) if reentry.clean_miss(p, n, k=2) > reentry.MAX_MISS_FOR_CLEAN]
        naive = (2 if not bad else (None if bad[-1] == reentry.MIN_WINDOWS_CAP else bad[-1] + 1))
        assert reentry.min_windows_for_clean(hits, scored, 2) == naive, (hits, scored)


def test_tr1b_clean_miss_matches_the_judge_rule_by_enumeration():
    """WHY（§13-1：漏看估計的動態規劃要與 §2.2 判定規則一致）：每窗獨立、以機率 p 超標時，把長度 n 的所有
    「.／X」型態丟進 ``judge``、加總判成 clean 的機率，必須等於 ``clean_miss``。規則改了而 DP 沒跟著改會在這裡失敗。"""
    for n in (2, 3, 5, 8, 11):
        for p in (0.2, 0.55):
            total = 0.0
            for combo in itertools.product(".X", repeat=n):
                if reentry.judge(_pts("".join(combo)), k=2)["verdict"] == "clean":
                    x = combo.count("X")
                    total += p ** x * (1 - p) ** (n - x)
            assert reentry.clean_miss(p, n, k=2) == pytest.approx(total, abs=1e-12), (n, p)


# ---------------------------------------------------------------- T-R8a 證據分級（純單元）

def _acc(hits=5, scored=5, *, recall_ok=True, spc_blind=True, schema=2, primary=None):
    acc = {"available": True, "schema": schema, "recall_ok": recall_ok, "spc_blind": spc_blind,
           "drift_recall": None if not scored else round(hits / scored, 4)}
    if schema == 2:
        acc["drift"] = None if scored is None else {"scored": scored, "single": hits, "windows": scored}
        acc["groups"] = {"outside": {"scored": 30, "single": 3}, "inside": {"scored": None, "single": None}}
        acc["primary_group"] = primary or "outside"
    return acc


def _clean_item(n, **kw):
    return dict(reentry.judge(_pts("." * n), k=2), k=2, **kw)


def test_tr8a_evidence_levels():
    """T-R8a WHY：判定可信度＝模型可信度。沒有可比的 SPC 基準（spc_blind=None）沒驗證到「隱性」；效能未驗證啟用、
    舊版驗收（schema 1 沒有記錄偵測率用幾個時段量得）、schema 2 但沒有偏移時段，都不能當驗證過（S2-M1、Q-R7）。"""
    ev = reentry.evidence_of
    assert ev(_acc())["level"] == "verified"
    assert ev(_acc(spc_blind=None))["level"] == "unverified"
    assert ev(_acc(recall_ok=False))["level"] == "missed"
    assert ev(_acc(spc_blind=False))["level"] == "not_hidden"
    assert ev(_acc(), activation_mode=activation.UNVERIFIED_MODE)["level"] == "unverified"
    legacy = {"available": True, "recall_ok": True, "spc_blind": True, "drift_recall": 1.0}
    assert (ev(legacy)["level"], ev(legacy)["reason"]) == ("unverified", "legacy_schema")
    assert ev(_acc(scored=None))["level"] == "unverified"
    assert ev(_acc(hits=0, scored=0))["level"] == "unverified"
    assert ev(None)["level"] == "unverified" and ev({"available": False})["level"] == "unverified"
    e = ev(_acc(5, 5))
    assert (e["hits"], e["scored"], e["min_windows"]) == (5, 5, 8) and e["recall_lower"] == pytest.approx(0.5493, abs=1e-3)
    assert e["normal_single"] == [3, 30]


@pytest.mark.parametrize("hits,scored,n,clean,needles", [
    (5, 5, 5, False, ["沒看到持續偏移", "約 11%", "至少 8 個時段"]),
    (5, 5, 7, False, ["沒看到持續偏移", "至少 8 個時段"]),
    (5, 5, 8, True, []),
    (4, 5, 10, False, ["約 21%", "至少 21 個時段"]),
    (8, 10, 9, False, ["目前估計約 5%", "跳階", "保守起見至少要 11 個時段才寫『乾淨回來了』"]),
    (8, 10, 11, True, []),
    (10, 10, 3, False, ["至少 4 個時段"]),
    (10, 10, 4, True, ["時段太少，把握低"]),
    (20, 20, 2, True, ["時段太少，把握低"]),
    (1, 1, 10, False, ["再多時段也不會寫"]),
])
def test_tr8a_clean_label_follows_the_conservative_estimate(hits, scored, n, clean, needles):
    """T-R8a WHY（Q-R7＋addendum 第 1 點）：只有用偵測率保守下限估算、跟驗收偏移一樣強的殘留看起來乾淨的機率
    ≤ 5%，**而且**回來後的時段數達到這個模型的最少段數，才寫「乾淨回來了」。拿掉信賴下限（點估計）→ 5/5、n＝5
    會寫乾淨；拿掉單調化 → 8/10、n＝9（逐 n 估計 4.9%）會寫乾淨；而 n＜M 但當下估計已 ≤ 5% 時要用 addendum 的句型，
    不得用通用的「所以不能說乾淨」（否則與註腳「5% 以下」矛盾）。"""
    e = reentry.evidence_of(_acc(hits, scored))
    item = _clean_item(n)
    text = reentry.verdict_text(item, e)
    short = reentry.verdict_text(item, e, short=True)
    assert reentry.grade(item, e) == ("clean_verified" if clean else "clean_low_power")
    assert (short == "乾淨回來了") is clean and _claims_clean(text) is clean, text
    if not clean:
        assert short == "沒看到持續偏移" and "沒看到持續偏移" in text
    for s in needles:
        assert s in text, (s, text)
    if (hits, scored, n) == (8, 10, 9):
        assert "所以不能說乾淨" not in text
    if n >= reentry.LOW_EVIDENCE_WINDOWS:
        assert "時段太少" not in text


def test_tr8a_each_grade_has_only_its_own_sentence():
    """T-R8a WHY：每一級只出現自己那一句（漏抓、單一儀表看得出來、能力未驗證、舊版驗收），不得混用。"""
    item = _clean_item(10)
    own = {"clean_unverified": "能力未驗證", "clean_missed": "漏抓已知偏移", "clean_not_hidden": "單一儀表就看得出來",
           "legacy": "舊版驗收"}
    cases = {"clean_unverified": reentry.evidence_of(_acc(recall_ok=None, scored=None)),
             "clean_missed": reentry.evidence_of(_acc(recall_ok=False)),
             "clean_not_hidden": reentry.evidence_of(_acc(spc_blind=False)),
             "legacy": reentry.evidence_of({"available": True, "recall_ok": True, "spc_blind": True, "drift_recall": 1.0})}
    for name, e in cases.items():
        text = reentry.verdict_text(item, e)
        assert not _claims_clean(text) and text.startswith("沒看到持續偏移"), (name, text)
        assert own[name] in text, (name, text)
        assert [k for k, s in own.items() if s in text] == [name], (name, text)
    assert reentry.grade(item, cases["legacy"]) == "clean_unverified"


def test_tr8a_texts_for_other_verdicts_say_only_facts():
    """WHY（設計 §2.2、§8.1）：還留著／較晚才確認／無法判定只寫告警事實，標籤不依偵測力分級；「較晚」不給原因。"""
    e = reentry.evidence_of(_acc())
    say = lambda pat, **kw: reentry.verdict_text(dict(reentry.judge(_pts(pat), k=2), k=2, **kw), e)  # noqa: E731
    assert say("XXXXX").startswith("還留著偏移") and "第 1 段就超標" in say("XXXXX")
    assert "告警已解除" in say("XX......") and "偏移不一定已消失" in say("XX......")
    later = say("..XX..")
    assert later.startswith("回來後較晚才確認偏移") and "告警已解除" in later
    assert "比較像" not in later and "多半不是換線" not in later
    assert say("X.XXX").startswith("還留著偏移") and "單次超標" in say("X.XXX")
    assert say(".X.X.").startswith("無法判定") and not _claims_clean(say(".X.X."))
    freq = say("..X.X.X.X.X")
    assert "5 次單次超標" in freq and "11 個時段" in freq and "3/30" in freq and "本來就偏高" in freq
    # WHY（addendum 第 3 點）：驗收的 single 算的是所有超標窗（含持續告警的窗），和本模組「不屬於持續告警」的
    # 單次超標口徑不同；同一句裡不得用同一個詞指兩種數，揭露那半句必須寫「單窗超標比例（含連續超標的時段）」。
    assert "單窗超標比例（含連續超標的時段）是 3/30" in freq and "單次超標比例" not in freq
    assert "時段太少，把握低" in say("..") and "時段太少" not in say(".....")


def test_tr8a_tail_and_data_end_wording_comes_from_the_item():
    """WHY（GAP-9）：「進行中／資料到此為止／段落已結束」由 item 自己帶（open／at_data_end），畫面層不得自己補字。"""
    e = reentry.evidence_of(None)
    base = dict(reentry.judge(_pts(".X"), k=2), k=2)
    ended = reentry.verdict_text(dict(base, open=False, at_data_end=False), e)
    at_end = reentry.verdict_text(dict(base, open=False, at_data_end=True, data_end_ts="2026-01-03 23:59:00"), e)
    live = reentry.verdict_text(dict(base, open=True, at_data_end=False), e)
    assert "這段就結束了" in ended and "資料到此為止" in at_end and "01/03 23:59" in at_end
    assert "待下一段確認" in live and "結束" not in live and "可能改判" in live
    clean = dict(reentry.judge(_pts("...."), k=2), k=2)
    assert "截至資料最後一筆 01/03 23:59" in reentry.verdict_text(
        dict(clean, open=False, at_data_end=True, data_end_ts="2026-01-03 23:59:00"), e)
    assert "可能改判" not in reentry.verdict_text(dict(clean, at_data_end=True, data_end_ts=None), e)


# ---------------------------------------------------------------- T-R3 開頭原因（手造資料）

def _frame(runs, *, every=3, seed=0):
    """runs：[dict(product, n, gap＝與上一列的時間差（分鐘，預設 every）, at＝絕對起點, machine, campaign, mode)]。"""
    rng = np.random.default_rng(seed)
    rows, t = [], None
    for run in runs:
        for i in range(run["n"]):
            if i == 0 and run.get("at") is not None:
                t = pd.Timestamp(run["at"])
            elif t is None:
                t = _T0
            else:
                t = t + pd.Timedelta(minutes=(run.get("gap", every) if i == 0 else every))
            row = {"timestamp": t, "grade_label": run.get("product", "A")}
            for key, col in (("machine", "machine_id"), ("campaign", "campaign_id"), ("mode", "mode")):
                if any(key in r for r in runs):
                    row[col] = run.get(key, {"machine": "m1", "campaign": "c1", "mode": "steady"}[key])
            rows.append(row)
    f = pd.DataFrame(rows)
    x = rng.normal(size=(len(f), 4))
    for j in range(4):
        f[f"p{j + 1}"] = x[:, j]
    f["y_value"] = np.nan
    f["y_timestamp"] = pd.NaT
    return f


def _run_rows(spec, idx):
    start = sum(r["n"] for r in spec[:idx])
    return list(range(start, start + spec[idx]["n"]))


def _items(spec, train_runs, *, gap=30.0, w=10):
    f = _frame(spec)
    train = sorted(sum((_run_rows(spec, i) for i in train_runs), []))
    scope = demo._timeline_scope(SimpleNamespace(training_rows=train), f, w, gap)
    return reentry.reentries([], f, scope["segments"], k=2, stop_gap_minutes=gap, stop_gap_source="line",
                             training_rows=train, evidence=reentry.evidence_of(None))


def _summary(items):
    return [(it["product"], it["causes"], it["prev_products"]) for it in items]


def test_tr3_product_change_and_prev_products():
    """T-R3 WHY（§1.2）：A→B→A 寫「由 B 換回 A」，A→B→C→A 寫「由 B、C 換回 A」；與訓練列重疊的段不判定。"""
    aba = [dict(product="A", n=30), dict(product="B", n=10), dict(product="A", n=30)]
    assert _summary(_items(aba, [0])) == [("A", ["product_change"], ["B"])]
    abca = [dict(product="A", n=30), dict(product="B", n=10), dict(product="C", n=10), dict(product="A", n=30)]
    assert _summary(_items(abca, [0])) == [("A", ["product_change"], ["B", "C"])]
    ababa = aba + [dict(product="B", n=10), dict(product="A", n=30)]
    assert [it["start_row"] for it in _items(ababa, [0])] == [40, 80]
    assert [it["start_row"] for it in _items(ababa, [0, 2])] == [80]  # 建模用的段不判定


def test_tr3_stop_uses_time_not_segment_codes_and_campaign_alone_is_not_a_reentry():
    """T-R3 WHY：停機看相鄰列時間差 ≥ 本線門檻（與連續計數歸零同一個不等號）。改回看 ``SEG_STOP`` 時，
    同產品「班次 1 → 停機 → 班次 2」（班次與停機同時改，分段碼是 SEG_START）會被漏判。只換班次不算換線。"""
    stop = [dict(product="A", n=30), dict(product="A", n=30, gap=60)]
    items = _items(stop, [0])
    assert _summary(items) == [("A", ["stop"], [])] and items[0]["gap_minutes"] == 60
    assert _items([dict(product="A", n=30), dict(product="A", n=30, gap=20)], [0]) == []
    shift_stop = [dict(product="A", n=30, campaign="c1"), dict(product="A", n=30, gap=60, campaign="c2")]
    assert _summary(_items(shift_stop, [0])) == [("A", ["stop"], [])]
    shift_only = [dict(product="A", n=30, campaign="c1"), dict(product="A", n=30, campaign="c2")]
    f = _frame(shift_only)
    assert len(set(demo._timeline_scope(SimpleNamespace(training_rows=list(range(30))), f, 10, 30.0)["segments"])) == 2
    assert _items(shift_only, [0]) == []  # 前置：確實有兩段，只是沒有換線


def test_tr3_not_reentries_data_start_machine_change_first_run():
    """T-R3 WHY：資料開頭（含先做 B 再做 A）、換機台、第一次做的產品都不是「回頭跑」。拿掉其中任一條，
    對應的段會被寫成「由 X 換回 Y」。"""
    bab = [dict(product="B", n=10), dict(product="A", n=30), dict(product="B", n=10), dict(product="A", n=30)]
    assert [it["start_row"] for it in _items(bab, [1])] == [50]  # 前置：第一段 A 是建模段時第二段 A 算
    assert _items(bab, [3]) == []  # 第一段 A 前面只有 B（data_start），不是「由 B 換回 A」
    machines = [dict(product="A", n=30, machine="m1"), dict(product="A", n=30, machine="m2")]
    assert _items(machines, [0]) == []
    multi = [dict(product="A", n=30), dict(product="C", n=30), dict(product="A", n=30), dict(product="C", n=30),
             dict(product="B", n=10), dict(product="C", n=30)]
    assert _summary(_items(multi, [0, 5])) == [("A", ["product_change"], ["C"]), ("C", ["product_change"], ["A"])]
    cur = {"ts": None, "product": "A", "machine": None}
    empty = {"products": [], "modes": [], "max_gap_minutes": None}
    assert reentry.boundary_causes(None, cur, empty, seen_products=set(), stop_gap_minutes=30) == ["data_start"]
    assert reentry.boundary_causes({**cur, "machine": "m2"}, cur, empty, seen_products={"A"},
                                   stop_gap_minutes=30) == ["machine_change"]
    assert reentry.boundary_causes({**cur, "product": "A"}, {**cur, "product": "C"}, empty, seen_products={"A"},
                                   stop_gap_minutes=30) == ["first_run"]


def test_tr3_interleaved_machines_only_look_at_the_same_machine():
    """T-R3 WHY（紅隊 gapcheck：A@m1 → B@m2（時間早 30 天）→ A@m1）：不分機台時相鄰時間差最大 43,203 分鐘，
    會被誤判停機並寫「資料中斷 720 小時」。之間只看與回來那一列同機台的列。"""
    spec = [dict(product="A", n=30, machine="m1"),
            dict(product="B", n=10, machine="m2", at=_T0 - pd.Timedelta(days=30)),
            dict(product="A", n=30, machine="m1", at=_T0 + pd.Timedelta(minutes=30 * 3))]
    assert _items(spec, [0]) == []
    f = _frame(spec)
    assert reentry.between_summary(f, 29, 40)["max_gap_minutes"] == 3
    whole = pd.to_datetime(f["timestamp"]).diff().dt.total_seconds().abs().max() / 60
    assert whole > 40000  # 前置：不分機台時確實會看到超大缺口


def test_tr3_nonsteady_between_is_a_maintenance_return():
    """T-R3 WHY：之間有非穩態（維修、過渡）的列 → 維修型回歸（nonsteady）。"""
    cur = {"ts": None, "product": "A", "machine": None}
    between = {"products": ["A"], "modes": ["maintenance"], "max_gap_minutes": 3.0}
    assert reentry.boundary_causes(dict(cur), cur, between, seen_products={"A"}, stop_gap_minutes=30) == ["nonsteady"]
    spec = [dict(product="A", n=30, mode="steady"), dict(product="A", n=10, mode="maintenance"),
            dict(product="A", n=30, mode="steady")]
    assert _summary(_items(spec, [0])) == [("A", ["nonsteady"], [])]


# ---------------------------------------------------------------- 經 score_timeline 的手造資料（T-R4、T-R4b）

def _use(monkeypatch, frame, golden_rows, *, drop_product=False):
    def build(name, **kw):
        f = frame.copy()
        ds = ProcessDataset(frame=f, x_columns=("p1", "p2", "p3", "p4"), name="custom")
        if drop_product:
            ds.frame.drop(columns=["grade_label"], inplace=True)  # 契約要求產品欄；這裡刻意走「沒有產品欄」的防禦路徑
        gm = np.zeros(len(f), dtype=bool)
        gm[golden_rows] = True
        return ds, GroundTruth(x_columns=("p1", "p2", "p3", "p4"), golden_mask=gm, segments=(), drift_mask=None)
    monkeypatch.setattr(demo.registry, "build", build)


def _gap_frame(campaign_change=False):
    spec = [dict(product="A", n=300, campaign="c1"), dict(product="A", n=300, gap=60,
                                                          campaign="c2" if campaign_change else "c1")]
    return _frame(spec)


@pytest.mark.parametrize("campaign_change", [False, True])
def test_tr4_reentry_uses_this_lines_stop_gap(tmp_path, monkeypatch, campaign_change):
    """T-R4 WHY（2026-10-08 裁決：每條線可以有自己的停機門檻；Q-R2 停機後回來也算）：同一份「中間缺 60 分鐘」
    的資料，門檻 30 → 停機回來；門檻 120 → 不是。寫死 30 或看分段碼（缺口那列同時換班次）都會讓其中一格失敗。"""
    _use(monkeypatch, _gap_frame(campaign_change), list(range(300)))
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", golden=(0, 300), window=30)
    at30 = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30, compute_fwer=False)
    at120 = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=120, compute_fwer=False)
    assert [(it["causes"], it["stop_gap_minutes"]) for it in at30["reentries"]] == [(["stop"], 30.0)]
    assert at30["reentries"][0]["n_windows"] == 10 and at30["reentry_unavailable"] is None
    assert at120["reentries"] == [] and at120["reentry_unavailable"] is None


def test_tr4b_no_training_rows_does_not_judge(tmp_path, monkeypatch):
    """T-R4b(1) WHY：模型沒有記錄訓練列時 ``_timeline_scope`` 不排除任何產品，B 列也會被評分；照做會把 B 段判成
    「由 A 換回 B」，也無法排除建模段 → 不判定（``no_training_rows``），首頁也不出觀察提示。"""
    spec = [dict(product="A", n=300), dict(product="B", n=100), dict(product="A", n=300)]
    f = _frame(spec)
    _use(monkeypatch, f, list(range(300)))
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", golden=(0, 300), window=30)
    ok = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30, compute_fwer=False)
    assert [(it["product"], it["prev_products"]) for it in ok["reentries"]] == [("A", ["B"])]  # 前置
    b = load(m["bundle_path"])
    b.training_rows = None
    bad_path = str(tmp_path / "no_rows.joblib")
    save(b, bad_path)
    tl = demo.score_timeline(bad_path, "custom", stop_gap_minutes=30, compute_fwer=False)
    assert tl["reentry_unavailable"] == "no_training_rows" and tl["reentries"] == []
    assert tl["all_points"] and all(p["reentry"] is None for p in tl["all_points"])
    segs = demo._timeline_scope(b, f, 30, 30.0)["segments"]
    assert reentry.watch(f.iloc[:420], segs[:420], k=2, window=30, stop_gap_minutes=30, training_rows=None) is None
    good = list(range(300))
    assert reentry.watch(f.iloc[:420], demo._timeline_scope(SimpleNamespace(training_rows=good), f.iloc[:420], 30,
                                                            30.0)["segments"],
                         k=2, window=30, stop_gap_minutes=30, training_rows=good) is not None  # 前置


def test_tr4b_no_product_column_still_finds_stop_reentries(tmp_path, monkeypatch):
    """T-R4b(2) WHY（GAP-10）：沒有產品欄時 ``_timeline_scope`` 同樣回 ``model_grades=None``，但訓練列是合法的；
    照字面沿用那個判斷會誤歸 no_training_rows，Q-R2 要算的停機回來段全部不判定，還寫錯「沒有記錄訓練資料的位置」。
    （資料契約要求產品欄，現有資料路徑都有；這條鎖住防禦路徑。）"""
    _use(monkeypatch, _gap_frame(), list(range(300)), drop_product=True)
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", golden=(0, 300), window=30)
    ds, _ = demo.registry.build("custom")
    assert "grade_label" not in ds.frame.columns
    assert demo._timeline_scope(load(m["bundle_path"]), ds.frame, 30, 30.0)["model_grades"] is None  # 前置：走的是那條路徑
    tl = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30, compute_fwer=False)
    assert tl["reentry_unavailable"] is None
    assert [(it["causes"], it["prev_products"], it["product"]) for it in tl["reentries"]] == [(["stop"], [], None)]


def test_watch_counts_complete_windows_of_the_last_segment():
    """WHY（設計 §5.2，addendum 第 2 點：watch 函式本體在 A1）：剛換回來、還沒有 2 個完整時段時首頁要提示「燈號仍是
    換線前的結果」；完整時段 ≥ 2、最後一段不是回歸段、或最後一列在做別的產品時不提示。"""
    spec = [dict(product="A", n=300), dict(product="B", n=100), dict(product="A", n=95)]
    f = _frame(spec)
    good = list(range(300))

    def w(rows):
        sub = f.iloc[:rows]
        segs = demo._timeline_scope(SimpleNamespace(training_rows=good), sub, 30, 30.0)["segments"]
        return reentry.watch(sub, segs, k=2, window=30, stop_gap_minutes=30, training_rows=good)
    assert w(410)["n_windows"] == 0 and w(410)["prev_products"] == ["B"] and w(410)["causes"] == ["product_change"]
    assert w(450)["n_windows"] == 1 and w(450)["m"] == 2
    assert w(480) is None and w(350) is None and w(300) is None


# ---------------------------------------------------------------- T-R5 tep_tp（整段建模、每段 5 窗）

@pytest.fixture(scope="module")
def tp_full(tmp_path_factory):
    from health_index.deploy import policy
    from health_index.deploy.acceptance import acceptance_from_dataset
    report, bundle = acceptance_from_dataset("tep_tp", golden=(0, 3000), window=60, policy=policy.snapshot(None),
                                             return_bundle=True)
    acc = demo._acceptance_dict(report)  # 與建模時存進登錄紀錄的是同一份
    path = str(tmp_path_factory.mktemp("tp_full") / "tp.joblib")
    save(bundle, path)
    tl = demo.score_timeline(path, "tep_tp", stop_gap_minutes=30, acceptance=acc)
    return acc, tl, registry.build("tep_tp")


def _truth(items, gt):
    dm = np.asarray(gt.drift_mask)
    return {("drift" if dm[it["start_row"]:it["end_row"]].any() else "clean"): it for it in items}


@_needs_tep
def test_tr5_tep_tp_full_fit_consistency(tp_full):
    """T-R5 WHY：這是「判定與驗收紀錄一致」的**一致性檢查**——驗收的段外正常資料就是這個乾淨回歸段、偏移就是這個
    殘留段，不是獨立的 DoD-3 證據；但偵測器停止抓隱性偏移時殘留段會變 clean 而失敗。★ Q-R7 的預期結果一併鎖住：
    驗收偏移段只量了 5 個時段，5 段的回歸段不說乾淨（改回點估計就會寫「乾淨回來了」而失敗）。"""
    acc, tl, (_ds, gt) = tp_full
    assert acc["schema"] == 2 and acc["drift"]["scored"] == 5 and acc["drift"]["single"] == 5, \
        "上游驗收紀錄改變了（偏移段時段數／命中數），請先確認上游再改這條測試"
    items = tl["reentries"]
    assert len(items) == 2 and all(it["causes"] == ["product_change"] for it in items)
    by = _truth(items, gt)
    assert by["clean"]["verdict"] == "clean" and by["drift"]["verdict"] == "residual"
    ev = tl["reentry_evidence"]
    assert ev == reentry.evidence_of(acc, k=tl["persistence_k"])
    assert ev["level"] == "verified" and ev["min_windows"] == 8
    clean = by["clean"]
    assert clean["grade"] == "clean_low_power" and clean["n_evaluable"] == 5
    text = reentry.verdict_text(clean, ev)
    assert not _claims_clean(text) and "沒看到持續偏移" in text and "約 11%" in text and "至少 8 個時段" in text
    assert clean["label_short"] == "沒看到持續偏移" and clean["label"] == text


@_needs_tep
def test_tr6b_points_carry_the_judgement(tp_full):
    """T-R6b WHY（§4.5）：畫圖與門檻 slider 重畫只靠 point 自己的欄位；每個點的判定要與所屬段相同，起點恰在每個
    回歸段第一個已評分窗、回歸期只標前 m 個可判讀時段，非回歸段四欄皆 None。"""
    _acc, tl, _ = tp_full
    _check_points(tl)


def _check_points(tl):
    items = {it["segment"]: it for it in tl["reentries"]}
    assert items  # 前置
    by_seg = {}
    for p in tl["all_points"]:
        by_seg.setdefault(p["segment"], []).append(p)
    for seg, pts in by_seg.items():
        it = items.get(seg)
        if it is None:
            assert all(p["reentry"] is None and p["reentry_zh"] is None and p["reentry_mark"] is None
                       and p["reentry_mark_text"] is None for p in pts)
            continue
        assert {p["reentry"] for p in pts} == {it["verdict"]} and {p["reentry_zh"] for p in pts} == {it["label_short"]}
        assert pts[0]["reentry_mark"] == "start" and it["product"] in pts[0]["reentry_mark_text"]
        ev = [i for i, p in enumerate(pts) if p["status"] != "unavailable"]
        if not ev:
            continue
        last = ev[min(len(ev), max(tl["persistence_k"], 2)) - 1]
        assert [p["reentry_mark"] for p in pts[1:last + 1]] == ["period"] * last
        assert all(p["reentry_mark"] is None for p in pts[last + 1:])


@_needs_tep
def test_tr5b_no_truth_half_split_never_says_clean(tmp_path):
    """T-R5b WHY：沒有標準答案（自家資料、前後各半 no_truth）的模型沒有偵測力證據；所有 clean 段只能寫「沒看到持續
    偏移（能力未驗證）」，把 unverified 當 verified 就會失敗。"""
    from health_index.deploy import policy
    from health_index.deploy.acceptance import acceptance_from_dataset

    def builder(**kw):
        kw.setdefault("seed", 0)
        ds, gt = registry.build("tep_tp", **kw)
        return ds, dataclasses.replace(gt, drift_mask=None)
    registry.register("_tr5b_notruth", builder, overwrite=True)
    try:
        report, bundle = acceptance_from_dataset("_tr5b_notruth", golden=(0, 3000), window=60,
                                                 policy=policy.snapshot(None), return_bundle=True)
        acc = demo._acceptance_dict(report)
        path = str(tmp_path / "nt.joblib")
        save(bundle, path)
        tl = demo.score_timeline(path, "_tr5b_notruth", stop_gap_minutes=30, acceptance=acc)
    finally:
        registry._BUILDERS.pop("_tr5b_notruth", None)
    assert acc["fit_plan"]["reason_code"] == "no_truth" and acc["drift"] is None and "drift" in acc
    clean = [it for it in tl["reentries"] if it["verdict"] == "clean"]
    assert clean, "前置：至少一段 clean"
    assert tl["reentry_evidence"]["level"] == "unverified"
    for it in clean:
        text = reentry.verdict_text(it, tl["reentry_evidence"])
        assert not _claims_clean(text) and "能力未驗證" in text and it["grade"] == "clean_unverified"


@_needs_tep
def test_tr7_ten_windows_per_segment_can_say_clean(tmp_path):
    """T-R7 WHY：回歸段夠長、驗收也量了夠多時段（10/10）時兩種錯誤都不該發生，而且**要真的寫得出**「乾淨回來了」
    ——防止 Q-R7 被改成永遠不說乾淨；min_windows 算錯變大也會讓這條失敗。"""
    from health_index.deploy import policy
    from health_index.deploy.acceptance import acceptance_from_dataset
    registry.register("tp_n600", lambda **kw: registry.build("tep_tp", n_per_campaign=600, **kw), overwrite=True)
    try:
        report, bundle = acceptance_from_dataset("tp_n600", golden=(0, 3000), window=60, policy=policy.snapshot(None),
                                                 return_bundle=True)
        acc = demo._acceptance_dict(report)
        path = str(tmp_path / "n600.joblib")
        save(bundle, path)
        tl = demo.score_timeline(path, "tp_n600", stop_gap_minutes=30, acceptance=acc)
        _ds, gt = registry.build("tp_n600")
    finally:
        registry._BUILDERS.pop("tp_n600", None)
    assert acc["drift"]["scored"] == 10 and acc["drift"]["single"] == 10, "上游驗收紀錄改變了，請先確認上游"
    by = _truth(tl["reentries"], gt)
    assert by["clean"]["verdict"] == "clean" and by["drift"]["verdict"] == "residual"
    assert by["clean"]["n_evaluable"] == 10
    ev = tl["reentry_evidence"]
    assert ev["min_windows"] == 4 and by["clean"]["grade"] == "clean_verified"
    text = reentry.verdict_text(by["clean"], ev)
    assert text.startswith("乾淨回來了") and "時段太少" not in text


# ---------------------------------------------------------------- T-R5s、T-R6、T-R6b（synthetic；不需外部檔）

@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    d = tmp_path_factory.mktemp("syn")
    out = {}
    for seed in (0, 1):
        m = demo.build_and_save_model("synthetic", models_dir=str(d), created_at="t", product=f"syn{seed}", seed=seed)
        out[seed] = (m, demo.score_timeline(m["bundle_path"], "synthetic", stop_gap_minutes=30, seed=seed))
    return out


def _pattern(tl, seg):
    return "".join("U" if p["status"] == "unavailable" else ("X" if p["raw_alarm"] else ".")
                   for p in tl["all_points"] if p["segment"] == seg)


def test_tr5s_synthetic_codes(syn):
    """T-R5s WHY：TEP 檔不在時仍有 DoD-3 的判定代碼檢查（殘留段 residual、乾淨段 clean）。舊路徑沒有驗收紀錄，
    標籤分級不在這裡測（由 T-R8a）。種子 0 乾淨段的 `X....` 是偶然出現的型態，先前置斷言再鎖 single_in_reentry。"""
    _gt = registry.build("synthetic", seed=0)[1]
    for seed in (0, 1):
        _m, tl = syn[seed]
        items = tl["reentries"]
        assert [it["causes"] for it in items] == [["product_change"], ["product_change"]]
        by = _truth(items, registry.build("synthetic", seed=seed)[1])
        assert by["drift"]["verdict"] == "residual"
        assert tl["reentry_evidence"]["level"] == "unverified"
    clean1 = _truth(syn[1][1]["reentries"], _gt)["clean"]
    assert clean1["verdict"] == "clean" and clean1["grade"] == "clean_unverified"
    clean0 = _truth(syn[0][1]["reentries"], _gt)["clean"]
    assert _pattern(syn[0][1], clean0["segment"]) == "X....", "種子 0 乾淨段的型態改變了，請先確認上游數值"
    assert (clean0["verdict"], clean0["reason"]) == ("insufficient", "single_in_reentry")


def test_tr6_judgement_does_not_use_ground_truth(syn, monkeypatch):
    """T-R6 WHY：畫面判定不得用真值。把 golden／drift 標記全部換成 False 後重算，判定逐位相同（種子 1：乾淨段 `.....`
    判 clean，種子 0 的乾淨段判 insufficient、前置會失敗，GAP-12）。"""
    m, tl = syn[1]
    kinds = {it["verdict"] for it in tl["reentries"]}
    assert {"clean", "residual"} <= kinds  # 前置
    ds, gt = registry.build("synthetic", seed=1)
    blank = dataclasses.replace(gt, golden_mask=np.zeros(len(ds.frame), bool), drift_mask=np.zeros(len(ds.frame), bool))
    registry.register("_tr6_notruth", lambda **kw: (registry.build("synthetic", **kw)[0], blank), overwrite=True)
    try:
        tl2 = demo.score_timeline(m["bundle_path"], "_tr6_notruth", stop_gap_minutes=30, seed=1)
    finally:
        registry._BUILDERS.pop("_tr6_notruth", None)
    assert tl2["reentries"] == tl["reentries"]
    keys = ("reentry", "reentry_zh", "reentry_mark", "reentry_mark_text")
    assert [[p[k] for k in keys] for p in tl2["all_points"]] == [[p[k] for k in keys] for p in tl["all_points"]]


def test_tr6b_synthetic_points(syn):
    """T-R6b WHY：同 tep 版（不需外部檔也會跑）。"""
    _check_points(syn[1][1])
    _check_points(syn[0][1])


def test_score_timeline_without_acceptance_is_conservative(syn):
    """WHY（§4.2：acceptance 沒給＝unverified）：呼叫端沒傳驗收紀錄時保守，不會寫「乾淨回來了」；回傳三個新鍵。"""
    _m, tl = syn[1]
    assert tl["reentry_unavailable"] is None and tl["reentry_evidence"]["level"] == "unverified"
    assert all(not _claims_clean(it["label"]) for it in tl["reentries"])
    import json
    json.dumps({k: tl[k] for k in ("reentries", "reentry_evidence", "reentry_unavailable")})  # 存進 dcc.Store 要能序列化


# ---------------------------------------------------------------- addendum 第 7 點：建模路徑的 "drift" 鍵

@_needs_tep
def test_addendum7_drift_key_exists_in_every_build_path(tmp_path):
    """WHY（addendum 第 7 點、§13-7）：判定用 ``acceptance["drift"]`` 的 single／scored 算偵測率下限；若某條建模路徑
    沒有這個鍵，所有模型都會被無聲當成未驗證（或反過來讀錯）。實測整段建模、前後各半（有標準答案）兩條登錄路徑；
    自家資料（沒有標準答案）見下一條。"""
    reg = str(tmp_path / "registry.json")
    at = "2026-10-10T09:00:00+08:00"
    full = demo.build_model_for_process(reg, str(tmp_path), demo.create_process(reg, display_name="整段", dataset="tep_tp",
                                                                                 at=at)["id"],
                                        golden=(0, 3000), window=60, at=at)["acceptance"]
    half = demo.build_model_for_process(reg, str(tmp_path), demo.create_process(reg, display_name="勾選", dataset="tep",
                                                                                 at=at)["id"],
                                        golden={"segments": [0, 2]}, window=60, at=at)["acceptance"]
    assert full["fit_plan"]["mode"] == "full" and half["fit_plan"]["mode"] == "half"  # 前置：兩條路徑都走到
    for acc in (full, half):
        assert acc["schema"] == 2 and isinstance(acc["drift"]["scored"], int) and isinstance(acc["drift"]["single"], int)
        assert reentry.evidence_of(acc)["scored"] == acc["drift"]["scored"]


from test_workspace_datasets import own, _line_with_gap, _build  # noqa: E402,F401  自家資料夾具（環境變數已隔離）


def test_addendum7_own_data_path_has_drift_key_and_finds_stop_and_maintenance(own):
    """WHY（addendum 第 7 點；Q-R2）：自家資料（API 來源也是同一條路：資料管理資料版本）沒有標準答案，``drift`` 鍵
    存在但為 None → 一律未驗證；真實匯入的資料有時區、模式欄、生產段欄：維修後回來（nonsteady）、停機 10 小時後
    回來（本線門檻 240 分鐘 → stop）要找到，只換生產段（C1→C2）不算，換做 B 的列不評分。"""
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    acc = r["acceptance"]
    assert acc["schema"] == 2 and "drift" in acc and acc["drift"] is None
    tl = demo.score_timeline(r["build"]["bundle_path"], own["name"], stop_gap_minutes=240, stop_gap_source="line",
                             acceptance=acc)
    assert tl["reentry_evidence"]["level"] == "unverified"
    got = [(it["start_row"], it["causes"]) for it in tl["reentries"]]
    assert got == [(230, ["nonsteady"]), (360, ["stop"])]
    stop = tl["reentries"][1]
    assert stop["gap_minutes"] == pytest.approx(660.0) and stop["stop_gap_source"] == "line"
    assert stop["n_windows"] == 4 and not _claims_clean(stop["label"])


# ---------------------------------------------------------------- T-R9–T-R13 真實／多機台資料（沒有檔案就 skip）

def _no_marks(tl):
    return tl["all_points"] and all(p["reentry"] is None and p["reentry_mark"] is None for p in tl["all_points"])


def _real_structure(name, gap, w=60):
    """只看段落（不評分）：真實資料逐窗評分太慢（steel 每次約 1 分鐘、ccpp_covert 超過 15 分鐘），而「是不是換線回來」
    只由分段、訓練列與資料欄決定（``reentries`` 的 points 只影響判定，不影響找不找得到段）。訓練列＝資料集自己的真值
    正常段（與 ``build_and_save_model`` 不給 golden 時相同）；分段＝時間線同一個 ``demo._timeline_scope``。"""
    try:
        ds, gt = registry.build(name)
    except FileNotFoundError:
        pytest.skip(f"{name} 資料未下載")
    train = np.flatnonzero(np.asarray(gt.golden_mask)).tolist()
    segs = demo._timeline_scope(SimpleNamespace(training_rows=train), ds.frame, w, float(gap))["segments"]
    assert (np.asarray(segs) >= 0).any()  # 前置：真的有可評分的段
    return reentry.reentries([], ds.frame, segs, k=2, stop_gap_minutes=gap, stop_gap_source=None, training_rows=train,
                             evidence=reentry.evidence_of(None))


@pytest.mark.parametrize("gap", [30, 240])
def test_tr9_steel_never_switched_has_no_reentries(gap):
    """T-R9 WHY：舊 region 規則在只做 A、沒有中斷的鋼廠資料上把 584 窗中的 351 窗標成「乾淨回歸」；新規則看資料本身
    要找到 0 段。（steel 結構上沒有回歸段，不能當停機路徑正確的證據；那由 T-R3、T-R4 負責。）"""
    assert _real_structure("steel", gap) == []


def test_tr10_ccpp_conflict_is_not_every_row_a_reentry(tmp_path):
    """T-R10 WHY：每小時一筆的資料在 30 分鐘門檻下每一列都被切成一段（門檻衝突）；不得把每一筆當成「停機後回來」。
    前置：拿掉 ``score_timeline`` 的衝突分支（直接找段）時確實會出現大量「停機回來」——這條分支是必要的。"""
    assert len(_real_structure("ccpp", 30)) > 100
    m = demo.build_and_save_model("ccpp", models_dir=str(tmp_path), created_at="t", product="ccpp")
    tl = demo.score_timeline(m["bundle_path"], "ccpp", stop_gap_minutes=30, compute_fwer=False)  # 衝突：一窗都不評，很快
    assert tl["reentry_unavailable"] == "stop_gap_conflict" and tl["reentries"] == []
    assert _real_structure("ccpp", 240) == []


@pytest.mark.parametrize("name,gap", [("steel_covert", 30), ("ccpp_covert", 240)])
def test_tr11_drift_inside_one_segment_is_not_a_reentry(name, gap):
    """T-R11 WHY：偏移發生在同一段內（沒有換線、停機）時由一般告警處理，不是「換線回來」。"""
    assert _real_structure(name, gap) == []


def _real_timeline(tmp_path, name, gaps, **kw):
    """用資料集自己的真值正常段建模（舊路徑，沒有驗收紀錄），依各停機門檻重算時間線（不開加強檢查）。"""
    try:
        m = demo.build_and_save_model(name, models_dir=str(tmp_path), created_at="t", product=name, **kw)
    except FileNotFoundError:
        pytest.skip(f"{name} 資料未下載")
    return {g: demo.score_timeline(m["bundle_path"], name, stop_gap_minutes=g, compute_fwer=False, **kw) for g in gaps}


def test_tr12_uci_short_returns_are_never_clean(tmp_path):
    """T-R12 WHY（Q-R5）：UCI 照系統規則（產品欄＝氣體種類，換氣體即換產品），會有大量回來不到 2 個時段的段；
    沒有計算依據就不說乾淨。拿掉 too_short 會讓 0 個可判讀時段的段被判 clean。"""
    tl = _real_timeline(tmp_path, "uci_gas_drift", (240,))[240]
    items = tl["reentries"]
    assert items  # 前置
    short = [it for it in items if it["n_evaluable"] < 2]
    assert short and all((it["verdict"], it["reason"]) == ("insufficient", "too_short") for it in short)
    assert not any(it["verdict"] == "clean" and it["n_evaluable"] == 0 for it in items)


@_needs_tep
def test_tr13_tep_fleet_machine_change_is_not_a_reentry(tmp_path):
    """T-R13 WHY：兩台機台各做 A→B→A→C→A；第二台機台的第一段 A 是換機台、不是同一條線回來。"""
    tl = _real_timeline(tmp_path, "tep_fleet", (30,))[30]
    ds, _gt = registry.build("tep_fleet")
    machines = ds.frame["machine_id"].to_numpy()
    per = {}
    for it in tl["reentries"]:
        per.setdefault(machines[it["start_row"]], []).append(it)
    assert sorted(len(v) for v in per.values()) == [2, 2] and len(per) == 2
    assert all(it["causes"] == ["product_change"] for v in per.values() for it in v)
    first_m2 = int(np.flatnonzero(machines != machines[0])[0])
    assert first_m2 not in {it["start_row"] for it in tl["reentries"]}
