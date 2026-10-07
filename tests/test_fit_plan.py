"""2026-10 第三步 3e WHY 測試：有已確認正常的基準段外資料時，舊建模精靈改用整段基準擬合、只用基準段外資料驗收。

WHY（使用者裁決 Q1 (e)）：前後各半切分讓長基準段只有一半拿來訓練，加強檢查開不起來，隱性偏移抓不到
（tep_tp [0,3000) 前後各半時偏移 0/5）；資料本身已有「已確認正常、不在所選基準段內」的資料時，誤報可以直接在
那裡量，不必把基準段切一半。但這個切換有三個陷阱，這些測試逐一鎖住（Rule 9）：
- 段外只有 0–1 段可判定時，整段擬合會讓誤報關卡 (c) 擋不下（1/1 的 95% 下限剛好等於 5%），還丟掉基準段後半的
  證據 → 切換門檻是「(c) 擋得下的最小段數」＝2，主要群組規則也用同一個門檻（``activation.choose_primary``）。
- 整段擬合沒有段內：SPC 盲對照、品質（Y）側誤報若仍只看段內，會無聲消失 → SPC 改以訓練列訂管制線、Y 改量段外。
- 畫面要讓使用者知道這次用哪一種做法、為什麼、少了哪個檢查（使用者特別關心「建模跟以前不一樣」）。

資料性質（Rule 12，只揭露、不改程式）：
- tep 的 iid adapter 從有限池子放回抽樣（``adapters/tep.py``），1,800 列只有約 1,647 種不同的列；整段擬合 [0,600) 時
  乾淨回歸段 300 列中約 49 列與訓練列完全相同（期望約 18%）。這讓 tep 的驗收在兩種做法下都略偏樂觀，整段約加倍。
- tep_tp 的乾淨回歸段 [3300,3600) 是同一段 Mode-1 模擬接續下去的資料，只比基準段 [0,3000) 晚約 200 筆；設計階段
  紅隊用從未進入資料集的遠端正常資料（原始池 [4200,6000)，29 段）核對過，鄰近效應沒有讓整段擬合看起來比較好
  （整段 0/29，前後各半的自動選段 5/29）。
"""
import copy
import dataclasses
import json

import numpy as np
import pandas as pd
import pytest

from health_index.adapters import registry
from health_index.config import DEFAULT
from health_index.deploy import acceptance as acc_mod
from health_index.deploy import activation, demo, fwer_rule, policy
from health_index.deploy.acceptance import acceptance_from_dataset, plan_fit

SNAP = policy.snapshot(None)
NOW = {"min_windows": 0, "alarm_count": 2}
COLS = ["p1", "p2", "p3", "p4"]
_AT = "2026-10-07T10:00:00+08:00"


def _no_fwer():
    """只為加快與加強檢查無關的測試：把每段計算上限設成極小值，D1 依規則關閉加強檢查（iid_slow）。"""
    snap = copy.deepcopy(SNAP)
    snap["values"]["fwer_max_seconds_per_window"] = 1e-9
    return snap


def _acc(name, **kw):
    kw.setdefault("window", 60)
    kw.setdefault("policy", SNAP)
    report, bundle = acceptance_from_dataset(name, return_bundle=True, **kw)
    return demo._acceptance_dict(report), bundle, report


def _codes(acc, criteria=NOW):
    return [b["code"] for b in activation.activation_blockers(acc, criteria)]


def _mask(n, *runs):
    m = np.zeros(n, dtype=bool)
    for a, b in runs:
        m[a:b] = True
    return m


def _plan(name, *runs, mode="auto", window=60):
    ds, gt = registry.build(name)
    sel = _mask(len(ds.frame), *runs)
    return plan_fit(sel, gt.drift_mask, ds.frame, window=window, stop_gap_minutes=30.0,
                    k=DEFAULT.drift_persistence_k, mode=mode)


def _frame(parts, seed=0, stamps=None, y=None):
    rng = np.random.default_rng(seed)
    grades, shifts = [], []
    for g, n, s in parts:
        grades += [g] * n
        shifts += [s] * n
    n = len(grades)
    f = pd.DataFrame(rng.normal(size=(n, len(COLS))) + np.asarray(shifts, dtype=float)[:, None], columns=COLS)
    f["timestamp"] = pd.date_range("2026-01-01", periods=n, freq="min") if stamps is None else stamps
    f["grade_label"] = grades
    if y is not None:
        f["yq"] = y(f)
    return f


def _walk(c):
    yield c
    kids = getattr(c, "children", None)
    for k in (kids if isinstance(kids, (list, tuple)) else [kids] if kids is not None else []):
        if hasattr(k, "to_plotly_json"):
            yield from _walk(k)


def _use(monkeypatch, frame, golden, drift=None, y=False):
    from health_index.adapters.dataframe import from_frame

    def build(name, **kw):
        ds, gt = from_frame(frame, x_columns=COLS, timestamp="timestamp", grade="grade_label", golden=golden,
                            y_value="yq" if y else None, name="custom")
        if drift is not None:
            gt = dataclasses.replace(gt, drift_mask=np.asarray(drift, dtype=bool))
        return ds, gt
    monkeypatch.setattr(registry, "build", build)


@pytest.fixture(scope="module")
def tp3000():
    """tep_tp 選 [0,3000)（＝勾選 campaign 0、＝長度優先推論）在預設（整段擬合）下的驗收。"""
    return _acc("tep_tp", golden=(0, 3000))


# ---------------- T3e-1：可判定時段數（評分前預估）與評分後一致 ----------------

def test_decidable_windows_match_scored_eligible(monkeypatch):
    """T3e-1 WHY：切換門檻在建模前用「可判定持續告警的時段數」決定；它若和實際驗收的格線、累計規則不同，
    就會選了整段擬合卻量不到任何一段。前提「沒有無法評分的時段、段外沒有被 100 段上限截斷」下，評分前的預估
    必須等於評分後的 eligible；換產品與停機要讓累計歸零（同一套 helper）。"""
    p = _plan("tep_tp", (510, 1245))
    assert p["mode"] == "full" and p["outside_decidable"] == 39
    assert _plan("tep", (0, 600))["outside_decidable"] == 4
    assert _plan("synthetic", (0, 200))["outside_decidable"] == 4

    # 自家資料：A 120（基準）→ A 120 → 停機 2 小時 → A 120；每段 20 筆、持續 k=2。
    # 段外 [120,360) 是一段連續列號，但 240 起是停機後的新段：可判定 5＋5＝10（不跨段歸零就會是 11）。
    t = list(pd.date_range("2026-01-01", periods=240, freq="min"))
    t += list(pd.date_range(t[-1] + pd.Timedelta(minutes=121), periods=120, freq="min"))
    f = _frame([("A", 360, 0)], stamps=pd.DatetimeIndex(t))
    _use(monkeypatch, f, (0, 120), drift=np.zeros(len(f), dtype=bool))
    ds, gt = registry.build("custom")
    plan = plan_fit(_mask(360, (0, 120)), gt.drift_mask, ds.frame, window=20, stop_gap_minutes=30.0, k=2)
    assert plan["outside_decidable"] == 10
    acc, _, _ = _acc("custom", window=20)
    assert acc["fit_plan"]["outside_decidable"] == acc["groups"]["outside"]["eligible"] == 10
    assert acc["groups"]["outside"]["unavailable"] == 0 and acc["groups"]["outside"]["capped"] is False

    # 停機不落在格線上（250 列後停機）：跨停機的那一段 [240,260) 不適用、累計歸零 → 5＋4＝9（照算會是 10）
    t = list(pd.date_range("2026-01-01", periods=250, freq="min"))
    t += list(pd.date_range(t[-1] + pd.Timedelta(minutes=121), periods=120, freq="min"))
    f = _frame([("A", 370, 0)], stamps=pd.DatetimeIndex(t))
    _use(monkeypatch, f, (0, 120), drift=np.zeros(len(f), dtype=bool))
    acc, _, _ = _acc("custom", window=20)
    assert acc["fit_plan"]["outside_decidable"] == acc["groups"]["outside"]["eligible"] == 9
    assert acc["groups"]["outside"]["not_applicable"] == 1


def test_switch_threshold_is_the_smallest_blockable_count():
    """T3e-1b WHY：(c) 關卡只在 95% 下限 > 5% 才擋；1/1 的下限是浮點的 0.05，剛好等於 5%，擋不下。段外只有 1 段
    可判定時若改用整段擬合，誤報關卡永遠擋不下，基準段後半的 24 段證據也被丟掉；所以門檻＝(c) 能擋下的最小段數＝2。
    浮點剛好相等的比較要明訂（等於不算超標），不能靠運氣。"""
    def view(k, n):
        return activation.fpr_view({"source": "truth_normal", "scored": n, "single": k, "eligible": n,
                                    "persistent": k}, 2)
    assert activation.fpr_exceeds(view(1, 1)) is False
    assert activation.fpr_exceeds(view(2, 2)) is True
    smallest = next(n for n in range(1, 10) if activation.fpr_exceeds(view(n, n)))
    assert activation.MIN_BLOCKABLE_WINDOWS == smallest == 2

    p = _plan("tep", (0, 600), (900, 1080))
    assert (p["mode"], p["reason_code"]) == ("half", "outside_too_short")
    assert p["outside_decidable"] == 1 and p["inside_decidable_if_half"] == 4
    p = _plan("tep_tp", (0, 3000), (3300, 3480))
    assert (p["mode"], p["reason_code"]) == ("half", "outside_too_short") and p["inside_decidable_if_half"] == 24


def test_primary_group_shares_the_switch_rule():
    """T3e-1c WHY：切換條件和主要群組規則若不是同一個判斷，「段外不足、退回前後各半（至少段內還量得到）」的理由
    會和關卡結果矛盾：段外只有 1 段時主要群組仍是段外，段內量到的 4 段被當次要、關卡擋不下。"""
    cp = activation.choose_primary
    assert cp("full", 0, None, True) == "outside"
    assert cp("half", 4, 24, True) == "outside"
    assert cp("half", 1, 24, True) == "inside"
    assert cp("half", 0, 24, True) == "inside"
    assert cp("half", 1, 0, True) == "outside"
    assert cp("half", 1, 1, True) == "outside"  # 同數且 > 0：用段外（較不樂觀；設計 step3e §2.2）
    assert cp("half", 0, 0, True) == "inside"
    assert cp("half", 5, 5, False) == "inside"

    acc, _, _ = _acc("tep", golden=_mask(1800, (0, 600), (900, 1080)))
    assert acc["fit_plan"]["mode"] == "half" and acc["primary_group"] == "inside"
    assert acc["groups"]["outside"]["eligible"] == 1 and acc["groups"]["inside"]["eligible"] == 4
    for count in (1, 2):
        assert "fpr_unmeasured" not in _codes(acc, {"min_windows": 0, "alarm_count": count})
    # 畫面（揭露 E）：段外那一列要說明為什麼它不是主要群組，否則使用者看到段外 0/1 卻被段內的數字擋下／放行會困惑
    from frontend import workbench as wb
    assert "段外只有 1 段可判定，不足以顯示誤報超標，誤報以基準段後半為準" in str(wb.acceptance_card(acc, NOW))


def test_outside_cap_does_not_break_full_fit(monkeypatch):
    """T3e-1d WHY：長歷史資料的段外超過 100 段上限時，評分前的預估一定比評分後多；若建模時拿兩者比對拋錯，
    自家資料每次建模都會失敗。要照常建模，並把兩個數字分開記錄（畫面以評分後為準）。"""
    f = _frame([("A", 400, 0), ("A", 2400, 0)])
    _use(monkeypatch, f, (0, 400), drift=np.zeros(len(f), dtype=bool))
    acc, _, _ = _acc("custom", window=20, policy=_no_fwer())
    out = acc["groups"]["outside"]
    assert acc["fit_plan"]["mode"] == "full" and out["capped"] is True
    assert acc["fit_plan"]["outside_decidable"] > out["eligible"]


# ---------------- T3e-2：整段擬合、只用段外（DoD#2 守門） ----------------

def test_full_fit_uses_whole_selection_and_only_outside(tp3000):
    """T3e-2 WHY（DoD#2）：長基準段下前後各半讓加強檢查開不起來、隱性偏移抓不到（tep_tp [0,3000) 前後各半 0/5）。
    整段擬合要：用整段選段訓練、段內不適用、誤報只在段外量，段外驗收列與訓練列不重疊（驗收混到訓練列會低估誤報），
    加強檢查開、偏移抓得到、可以啟用；SPC 盲對照不能因為沒有段內而無聲消失（改以訓練列訂管制線）。
    突變：同一選段強制前後各半時，偏移 0/5、被 drift_low 擋下——這正是 3e 要補的缺口。
    tep_tp 的段外回歸段是同一段模擬晚約 200 筆的資料（見模組說明）。"""
    acc, bundle, report = tp3000
    plan = acc["fit_plan"]
    assert (plan["mode"], plan["reason_code"]) == ("full", "outside_available")
    assert plan["fit_rows"] == 3000 and plan["holdout_rows"] == 0 and plan["selection_products"] == {"A": 3000}
    assert bundle.training_rows == list(range(3000)) and len(bundle.health._golden_) == 3000
    inside = acc["groups"]["inside"]
    assert inside["source"] == "full_fit" and inside["rows"] == 0 and inside["scored"] is None
    assert acc["primary_group"] == "outside"
    train = set(bundle.training_rows)
    for a, b in acc["groups"]["outside"]["row_runs"]:
        assert not train & set(range(a, b))
    rule = acc["fwer_rule"]
    assert rule["enabled"] is True and rule["m"] >= 8 and rule["n_fit"] == 3000
    assert (acc["drift"]["single"], acc["drift"]["scored"]) == (5, 5)
    assert _codes(acc) == []
    assert acc["spc_blind"] is not None and acc["spc_ref_group"] == "training"
    assert acc["holdout_golden_fpr"] is None and report.n_golden_holdout == 0

    half, hb, _ = _acc("tep_tp", golden=(0, 3000), _fit_mode="half")
    assert half["fit_plan"]["mode"] == "half" and hb.training_rows == list(range(1500))
    assert half["drift"]["single"] == 0 and "drift_low" in _codes(half)
    assert half["spc_ref_group"] == "inside"


def test_full_fit_record_is_json_safe(tp3000):
    """T3e-9 WHY：整段擬合沒有段內，段內誤報率與最低分數是 NaN；NaN 進 registry 會讓 JSON 存檔失敗或被讀成 0。
    新欄位（建模方式、SPC 基準、Y 量在哪一組）要隨紀錄保存，事後才能追溯這個版本是怎麼建、怎麼驗的。"""
    acc, _, report = tp3000
    assert acc["holdout_golden_fpr"] is None and report.n_golden_holdout == 0
    for key in ("fit_plan", "spc_ref_group", "y_fpr_group"):
        assert key in acc, key
    assert acc["y_fpr_group"] == "outside" and acc["fit_plan"]["version"] == acc_mod.FIT_PLAN_VERSION
    json.dumps(acc, allow_nan=False)


def test_selection_disclosure_follows_fit_mode(tp3000):
    """WHY（3e 驗證者 minor；Rule 12）：存進紀錄的判定字串附 A10 選擇偏誤揭露。舊字串寫「FPR 在使用者圈選的 golden 段上
    量測…保證範圍僅限此段」——整段建模時誤報完全不在所選基準段上量（基準段全部用於訓練），這句話與事實相反。
    整段建模要寫「誤報只在基準段外量、證據幾段」；前後各半維持原意（後半就在所選段內）。選擇偏誤的警告兩種都要留。"""
    acc, _, report = tp3000
    out = acc["groups"]["outside"]
    for text in (report.selection_disclosure, acc["verdict"]):
        assert "使用者圈選的 golden 段上量測" not in text and "保證範圍僅限此段" not in text
        assert "基準段外" in text and f"{out['scored']} 段" in text and f"可判定持續告警 {out['eligible']} 段" in text
        assert "選擇偏誤" in text and "全部用於訓練" in text
    half, _, half_report = _acc("synthetic", golden=(0, 300), _fit_mode="half", policy=_no_fwer())
    assert half_report.selection_disclosure == acc_mod._DISCLOSURE and acc_mod._DISCLOSURE in half["verdict"]


# ---------------- T3e-3：退回前後各半並說明原因 ----------------

def test_falls_back_to_half_and_says_why(monkeypatch, tmp_path):
    """T3e-3 WHY：(a) 沒有真值就沒有段外，若仍整段擬合就完全沒有誤報驗收；(b) 在第②關勾選模型產品所有正常批次
    （畫面引導出來的操作）時段外 0 列，只能前後各半；(c) 選段混到其他產品時，整段擬合會把另一個產品整個 campaign
    當成「適用的段外」，切換條件由別的產品觸發。不說原因，使用者無法理解兩次建模為何不同。"""
    from frontend import workbench as wb
    # (b) tep 經精靈路徑勾選生產批次 {0,2}
    reg, md = str(tmp_path / "registry.json"), str(tmp_path / "models")
    p = demo.create_process(reg, display_name="tep 勾選", dataset="tep", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden={"segments": [0, 2]}, window=60, at=_AT)
    acc = r["acceptance"]
    assert (acc["fit_plan"]["mode"], acc["fit_plan"]["reason_code"]) == ("half", "no_outside_rows")
    assert acc["fit_plan"]["fit_rows"] == 450 and r["build"]["n_golden"] == 450
    assert acc["primary_group"] == "inside" and acc["groups"]["inside"]["eligible"] > 0
    card = str(wb.acceptance_card(acc, NOW))
    plan_b = demo.fit_plan_preview("tep", {"segments": [0, 2]}, 60)
    preview = str(wb.fit_plan_preview_text(plan_b, picked_batches=True))
    for text in (card, preview):
        assert "前後各半" in text and "勾選的正常批次越多" in text and "不足 2 段" in text
    # 第②關用連續區間選段時，「勾選的正常批次越多…」與使用者的操作無關，不顯示（原因本身照寫）
    ranged = str(wb.fit_plan_preview_text(plan_b, picked_batches=False))
    assert "不足 2 段" in ranged and "勾選的正常批次越多" not in ranged

    # (c) tep [0,610)：A 600 筆＋B 10 筆
    plan = _plan("tep", (0, 610))
    assert (plan["mode"], plan["reason_code"]) == ("half", "selection_mixed_products")
    assert plan["selection_products"] == {"A": 600, "B": 10}
    assert "2 種產品" in str(wb.fit_plan_preview_text(plan))
    # 揭露 R：第④關驗收卡也要列出選段含哪些產品各幾列（不只第②關預告），使用者才知道為什麼沒用整段建模
    mixed, _, _ = _acc("tep", golden=(0, 610), policy=_no_fwer())
    assert mixed["fit_plan"]["reason_code"] == "selection_mixed_products"
    assert "所選基準段含 2 種產品（A 600 列、B 10 列）" in str(wb.acceptance_card(mixed, NOW))

    # (a) 沒有真值
    _use(monkeypatch, _frame([("A", 400, 0)]), (0, 400))
    acc, _, _ = _acc("custom", window=20)
    assert (acc["fit_plan"]["mode"], acc["fit_plan"]["reason_code"]) == ("half", "no_truth")
    assert acc["has_y_health"] is False  # 沒有品質（Y）資料：建模流程要如實寫入（不是 None），卡片才不會寫「未量測」
    text = str(wb.acceptance_card(acc, NOW))
    assert "前後各半" in text and "沒有「已確認正常」的標記" in text


def test_fit_mode_is_private_and_single_source():
    """T3e-10 WHY：建模方式只能有一個來源（plan_fit）；舊路徑不走 plan，同時接受指定值就是兩個真相。
    強制前後各半只供測試／研究，也要在紀錄留下「是被指定的」。"""
    with pytest.raises(ValueError):
        acceptance_from_dataset("synthetic", golden=(0, 300), window=60, compute_fwer=False, _fit_mode="half")
    with pytest.raises(ValueError):
        acceptance_from_dataset("synthetic", golden=(0, 300), window=60, policy=SNAP, _fit_mode="full")
    acc, bundle, _ = _acc("synthetic", golden=(0, 300), _fit_mode="half")
    assert acc["fit_plan"]["reason_code"] == "forced_half" and bundle.training_rows == list(range(150))


# ---------------- T3e-5／T3e-6：畫面與擋下原因 ----------------

def test_scorecard_states_mode_reason_and_cost(tp3000):
    """T3e-5 WHY（使用者特別關心「建模跟以前不一樣」）：驗收卡要讓使用者知道這次用哪一種做法、為什麼、少了哪個
    檢查、誤報證據比前後各半少了多少；3a–3c 期間建的 schema 2 紀錄（沒有 fit_plan）不能因新欄位整頁失效。"""
    from frontend import workbench as wb
    acc = tp3000[0]
    text = str(wb.acceptance_card(acc, NOW))
    for token in ("整段建模", "段外驗收", "基準段外有 4 段已確認正常的資料可以驗收", "沒有「基準段前半和後半是否一致」的檢查",
                  "若用前後各半，還會多基準段後半 24 段", "無法分辨", "不適用（整段建模，基準段全部用於訓練）",
                  "以訓練用的基準段（整段）訂管制線",
                  # 揭露 G：段外 4 段、通過但樣本少 → 「樣本有限」框要加註整段建模的證據彼此相關
                  "樣本有限", "整段建模時誤報證據只來自基準段外", "彼此相關"):
        assert token in text, token
    assert "基準段後半未量測" not in text
    # 揭露 F：整段建模時 A10 選擇偏誤揭露用一般字級（13px、不是灰色小字），不能藏進小字
    bias = [c for c in _walk(wb.acceptance_card(acc, NOW))
            if isinstance(getattr(c, "children", None), str) and c.children.startswith("同一份資料換不同選段")]
    assert len(bias) == 1 and "結果不一定隨長度變好" in bias[0].children and "反覆換選段直到通過" in bias[0].children
    assert bias[0].style.get("fontSize") == "13px" and "color" not in bias[0].style
    brief = str(wb.acceptance_brief(acc))
    assert "整段建模" in brief and "段內不適用" in brief

    old = copy.deepcopy(acc)
    old.pop("fit_plan")
    old["verdict"] = f"PASS：可部署（{acc_mod._DISCLOSURE}）"  # 3e 以前的紀錄存的是舊揭露字串（判定字串隨紀錄保存）
    old["groups"]["inside"] = {"source": "holdout_in_selection", "rows": 1500, "row_runs": [[1500, 3000]],
                               "windows": 25, "scored": 25, "eligible": 24, "single": 3, "persistent": 2, "events": 1,
                               "not_applicable": 0, "unavailable": 0}
    t_old = str(wb.acceptance_card(old, NOW))
    assert "前後各半" in t_old and "整段建模" not in t_old.replace("整段建模規則上線前", "")
    assert "前後各半" in str(wb.acceptance_brief(old))


def _dict_acc(mode, *, rule=None, y_group=None):
    g = dict(source="truth_normal", rows=300, windows=5, not_applicable=0, unavailable=0, scored=5, eligible=4,
             single=0, persistent=0, events=0)
    acc = {"available": True, "schema": 2, "window": 60, "persistence_k": 2,
           "groups": {"inside": dict(g, source="holdout_in_selection"), "outside": g},
           "primary_group": "outside", "drift": dict(windows=5, scored=5, single=0), "drift_recall": 0.0,
           "recall_ok": False, "y_fpr_ok": False, "y_holdout_fpr": 0.4,
           "fwer_rule": rule or {"enabled": False, "reason_code": "block_short", "m": 5, "threshold_m": 8, "window": 60,
                                 "n_fit": 1000}}
    if mode is not None:
        acc["fit_plan"] = {"mode": mode, "reason_code": "outside_available" if mode == "full" else "outside_too_short",
                           "fit_rows": 1000}
    if y_group:
        acc["y_fpr_group"] = y_group
    return acc


def test_blocker_texts_follow_fit_mode():
    """T3e-6 WHY：補救必須是真的、做得到的。整段建模時「目前精靈用基準段前半訓練」是錯的；加強檢查因長度沒開時
    要給出實際需要的長度（1,438＝3·8·60−2），而不是沒有證據的因果（「狀態一致」）；段外切不出可判定時段時，
    「選更長的基準段」也沒用。文字改了但判斷不能跟著變：blocker code 集合在各情況相同。"""
    def blockers(acc):
        return {b["code"]: b for b in activation.activation_blockers(acc, NOW)}
    half, missing = blockers(_dict_acc("half", y_group="inside")), blockers(_dict_acc(None))
    full_short = blockers(_dict_acc("full", y_group="outside"))
    full_on = blockers(_dict_acc("full", rule={"enabled": True, "reason_code": "block_enough", "m": 16,
                                               "threshold_m": 8, "window": 60, "n_fit": 3000}, y_group="outside"))
    full_slow = blockers(_dict_acc("full", rule={"enabled": False, "reason_code": "iid_slow", "window": 60,
                                                 "seconds_per_window": 2.24, "max_seconds": 2.0, "n_fit": 800}))
    assert set(half) == set(missing) == set(full_short) == set(full_on) == set(full_slow)
    assert "前半訓練" in half["drift_low"]["remedy"] and "前半訓練" in missing["drift_low"]["remedy"]
    assert "1,438" in full_short["drift_low"]["remedy"] and "狀態一致" not in full_short["drift_low"]["remedy"]
    assert "前半訓練" not in full_short["drift_low"]["remedy"]
    assert "不一定較好" in full_on["drift_low"]["remedy"] and "調高" in full_slow["drift_low"]["remedy"]
    assert "基準段後半" in half["y_fpr_high"]["reason"]
    assert "基準段外" in full_short["y_fpr_high"]["reason"] and "基準段後半" not in full_short["y_fpr_high"]["reason"]

    acc = _dict_acc("full")  # 整段建模、段外沒有可判定時段
    acc["groups"]["inside"] = {"source": "full_fit", "rows": 0, "row_runs": [], "scored": None}
    acc["groups"]["outside"].update(windows=3, scored=1, eligible=0, unavailable=2)
    b = blockers(acc)["fpr_unmeasured"]
    assert "選更長" not in b["remedy"] and "改用單次計法可以量到 1 段" in b["remedy"] and "2 段無法評分" in b["reason"]


def test_full_fit_length_texts_share_one_formula(monkeypatch):
    """WHY（3e 驗證者 minor：單一來源；揭露 H）：「加強檢查要開需要多長」在擋下補救（activation）、代價提示
    （workbench._full_fit_cost_notice）與加強檢查說明（fwer_note）三處出現。算式各寫一份，門檻或窗長改了就會三處
    各說各話。workbench 必須直接用 fwer_rule（偵測器側的唯一真相）；activation 為了不 import 偵測器保留同一條算式，
    由這條測試確認兩者在各種門檻／窗長下一致。fwer_note 在整段建模時要寫整段長度，不能寫成前後各半的兩倍。"""
    from frontend import workbench as wb
    for m_min, W in ((8, 60), (6, 50), (12, 30)):
        acc = _dict_acc("full", rule={"enabled": False, "reason_code": "block_short", "m": 3, "threshold_m": m_min,
                                      "window": W, "n_fit": 500})
        need = f"{fwer_rule.need_fit(W, m_min):,}"
        remedy = next(b for b in activation.activation_blockers(acc, NOW) if b["code"] == "drift_low")["remedy"]
        assert f"約 {need} 筆以上" in remedy, (m_min, W)
        assert f"約 {need} 筆以上" in str(wb._full_fit_cost_notice(acc)), (m_min, W)
    acc = _dict_acc("full")
    monkeypatch.setattr(fwer_rule, "need_fit", lambda window, min_cal_windows=8: 12345)
    assert "12,345" in str(wb._full_fit_cost_notice(acc))  # 代價提示的數字來自 fwer_rule，不是自己的算式
    monkeypatch.undo()

    note = str(wb.fwer_note(acc["fwer_rule"], acc=acc, blocked=False, window=60))
    assert "建模用的正常基準段約 1,438 筆以上（整段建模，整段都用來訓練）" in note and "前半" not in note
    half_note = str(wb.fwer_note(acc["fwer_rule"], acc=_dict_acc("half"), blocked=False, window=60))
    assert "約 2,876 筆以上（其中前半 1,438 筆用來訓練）" in half_note


# ---------------- T3e-7：品質（Y）側在整段擬合時改量段外 ----------------

def _y_frame(bias):
    def y(f):
        base = f[COLS].to_numpy() @ np.array([1.0, 0.5, -0.3, 0.2])
        out = base + np.random.default_rng(1).normal(0, 0.05, len(f))
        out[400:] += bias
        return out
    return _frame([("A", 1000, 0)], y=y)


def test_y_gate_survives_full_fit(monkeypatch):
    """T3e-7 WHY（使用者裁決 Q-3e-2）：整段擬合沒有段內；品質（Y）側若仍只量段內，Y 關卡會無聲消失，
    品質預測在正常段也亂報的模型照樣能啟用。改在段外的已確認正常資料上量；量不到時畫面寫「未量測」。"""
    from frontend import workbench as wb
    _use(monkeypatch, _y_frame(3.0), (0, 400), drift=np.zeros(1000, dtype=bool), y=True)
    acc, bundle, _ = _acc("custom", window=20, policy=_no_fwer())
    assert acc["fit_plan"]["mode"] == "full" and bundle.y_health is not None
    # 建模流程本身要寫入「有品質模型」（不能靠下方 sparse 的手動塞值）：它不在，「未量測」那一行就會無聲消失
    assert acc["has_y_health"] is True
    assert acc["y_fpr_group"] == "outside" and acc["y_fpr_ok"] is False and "y_fpr_high" in _codes(acc)
    _use(monkeypatch, _y_frame(0.0), (0, 400), drift=np.zeros(1000, dtype=bool), y=True)
    acc, _, _ = _acc("custom", window=20, policy=_no_fwer())
    assert acc["y_fpr_ok"] is True and "y_fpr_high" not in _codes(acc)
    assert "品質（Y）側誤報（基準段外）" in str(wb.acceptance_card(acc, NOW))

    sparse = copy.deepcopy(acc)  # y_health 存在但每段品質量測少於 5 筆：要寫「未量測」，不能什麼都不說
    sparse.update(y_holdout_fpr=None, y_fpr_ok=None)  # has_y_health 沿用建模流程寫入的值
    assert "品質（Y）側誤報：未量測" in str(wb.acceptance_card(sparse, NOW))


def test_full_fit_spc_reference_excludes_known_drift_in_selection(monkeypatch):
    """T3e-7b WHY（DoD#2 的對照組）：整段建模時 SPC 盲對照改以訓練列訂管制線，但所選基準段內的已知偏移列必須排除
    （設計 step3e §3.5）。偏移列混進管制線基準會把逐參數的 3σ 撐寬，明明單變數 SPC 抓得到的偏移被判成「SPC 盲」，
    驗收就會把一個 SPC 本來就看得出的事件當成「只有多變量檢查抓得到的隱性偏移」——誇大本 index 的價值。
    資料：A 1000 列，選段 [0,400) 內含已知偏移 [300,400)；段外偏移 [700,800)；兩段偏移都是 p1 +6σ（單變數明顯）。"""
    def shifted(f):
        f.loc[300:399, "p1"] += 6.0
        f.loc[700:799, "p1"] += 6.0
        return f
    frame = shifted(_frame([("A", 1000, 0)]))
    drift = _mask(1000, (300, 400), (700, 800))
    _use(monkeypatch, frame, (0, 400), drift=drift)
    acc, bundle, report = _acc("custom", window=20, policy=_no_fwer())
    assert acc["fit_plan"]["mode"] == "full" and bundle.training_rows == list(range(400))  # 偏移列照樣進訓練（只揭露）
    assert acc["selection_contamination"]["drift_rows"] == 100 and acc["spc_ref_group"] == "training"
    # 管制線只用訓練列中的正常列 [0,300)：p1 +6σ 的段外偏移幾乎每列越界 → SPC 看得出（不是隱性）
    ref = frame[COLS].to_numpy()[:300]
    gmean, gstd = ref.mean(axis=0), ref.std(axis=0) + 1e-9
    def exc(a):
        return float((np.abs(a - gmean) > 3 * gstd).any(axis=1).mean())
    want = exc(frame[COLS].to_numpy()[700:800]) - exc(ref)
    assert report.spc_exceedance_excess == pytest.approx(round(want, 4)) and want > 0.5
    assert acc["spc_blind"] is False


# ---------------- T3e-8：整段擬合的偵測力損失要被抓到並揭露 ----------------

def test_full_fit_detection_loss_is_caught_and_disclosed():
    """T3e-8 WHY：加強檢查在整段擬合後仍不開時，訓練資料加倍讓管制界限變寬：誤報少了，偏移也可能抓不到
    （tep_tp [0,1000) 偏移 0/5）。若有人以為整段擬合一定較好而拿掉偵測力檢查或代價提示，這條要失敗。"""
    from frontend import workbench as wb
    acc, _, _ = _acc("tep_tp", golden=(0, 1000))
    assert acc["fit_plan"]["mode"] == "full" and acc["fwer_rule"]["reason_code"] == "block_short"
    assert "drift_low" in _codes(acc)
    remedy = next(b for b in activation.activation_blockers(acc, NOW) if b["code"] == "drift_low")["remedy"]
    assert "1,438" in remedy and "狀態一致" not in remedy
    card = str(wb.acceptance_card(acc, NOW))
    assert "整段建模，但加強檢查沒有開" in card

    auto, _, _ = _acc("tep_tp", golden="auto")
    assert auto["fit_plan"]["mode"] == "full" and auto["fwer_rule"]["reason_code"] == "block_short"
    card = str(wb.acceptance_card(auto, NOW))
    assert "整段建模，但加強檢查沒有開" in card
    d = auto["drift"]
    assert f"已知偏移 {d['scored']} 段中有 {d['single']} 段超標" in card and f"持續告警 {d['persistent']} 段" in card
    assert "fpr_high_outside" in _codes(auto)


# ---------------- T3e-12：iid 計時翻轉（確定性計時） ----------------

def test_full_fit_iid_timing_flip_is_disclosed(monkeypatch):
    """T3e-12 WHY（使用者裁決 Q-3e-3）：整段擬合讓 iid 路徑的計算量約變 4 倍，加強檢查可能因每段計算上限而關閉。
    第②關的試算若沿用前半模型的秒數，或畫面不說明，使用者看不到這個代價。計時用確定性替身（秒數＝c·n_fit²），
    不靠真實計時（避免測試隨負載不穩）。"""
    from frontend import workbench as wb
    monkeypatch.setattr(fwer_rule, "_time_once", lambda hi, X, clock: 1e-5 * len(hi._golden_) ** 2)
    half, _, _ = _acc("tep", golden=(0, 600), _fit_mode="half")
    assert half["fwer_rule"]["reason_code"] == "iid_fast"  # 300² × 1e-5 ＝ 0.9 秒
    full, _, _ = _acc("tep", golden=(0, 600))
    assert full["fit_plan"]["mode"] == "full" and full["fwer_rule"]["reason_code"] == "iid_slow"  # 3.6 秒
    card = str(wb.acceptance_card(full, NOW))
    assert "整段建模，加強檢查因計算時間沒有開" in card and "3.60 秒" in card
    preview = demo.fwer_preview("tep", [0, 600], 60, policy=SNAP)
    assert preview["reason_code"] == "iid_slow" and preview["n_fit"] == 600
