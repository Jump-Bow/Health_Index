"""2026-10 第三步 3a（P0-5）WHY 測試：驗收改在「基準段外的已確認正常資料」上量誤報。

WHY：舊驗收只看使用者所選基準段的後半（同一段正常資料、單次口徑），自動選出的平穩短段在這裡 0 誤報就過關；
但同一條線在真值標為正常的其他時段，持續告警（會變成待辦的那種）卻大量出現（報告 FX1／FX2）。新口徑要：
- 用與時間線、首頁同一個分段 helper（換產品、停機歸零，其他產品不評分），驗收與上線同一套計數規則；
- 兩種計法（單次／持續）的計數都存下，啟用當下依目前設定判斷，不必重算；
- 小樣本一律給 95% 上限；設了最少時段數而不足者標「誤報未驗證」；
- 舊鍵 ``holdout_golden_fpr`` 原意不變（段內單次超標率），0 時段寫 null 而不是 NaN。
這些測試在驗收退回「只看段內」或計數規則與時間線脫鉤時必須失敗（Rule 9）。
"""
import dataclasses
import json

import numpy as np
import pandas as pd
import pytest

from health_index.adapters import registry
from health_index.deploy import acceptance as acceptance_mod
from health_index.deploy import activation, demo, policy
from health_index.deploy.acceptance import acceptance_from_dataset

SNAP = policy.snapshot(None)  # 判斷規則的預設值快照（沒有工作區）
NOW = {"min_windows": 0, "alarm_count": 2}  # 啟用當下的預設設定
COLS = ["p1", "p2", "p3", "p4"]


def _acc(name, **kw):
    kw.setdefault("window", 60)
    kw.setdefault("policy", SNAP)
    report, bundle = acceptance_from_dataset(name, return_bundle=True, **kw)
    return demo._acceptance_dict(report), bundle


def _codes(acc, criteria=NOW):
    return [b["code"] for b in activation.activation_blockers(acc, criteria)]


def _frame(parts, seed=0, stamps=None):
    """parts: [(產品, 列數, 偏移量)]；每分鐘一筆（stamps 可自訂）。"""
    rng = np.random.default_rng(seed)
    grades, shifts = [], []
    for g, n, s in parts:
        grades += [g] * n
        shifts += [s] * n
    n = len(grades)
    f = pd.DataFrame(rng.normal(size=(n, len(COLS))) + np.asarray(shifts, dtype=float)[:, None], columns=COLS)
    f["timestamp"] = pd.date_range("2026-01-01", periods=n, freq="min") if stamps is None else stamps
    f["grade_label"] = grades
    return f


def _use(monkeypatch, frame, golden, drift=None):
    """把 registry.build 換成自家資料（from_frame 沒有逐列真值；drift 給了就補上真值）。"""
    from health_index.adapters.dataframe import from_frame

    def build(name, **kw):
        ds, gt = from_frame(frame, x_columns=COLS, timestamp="timestamp", grade="grade_label", golden=golden,
                            name="custom")
        if drift is not None:
            gt = dataclasses.replace(gt, drift_mask=np.asarray(drift, dtype=bool))
        return ds, gt
    monkeypatch.setattr(registry, "build", build)


@pytest.fixture(scope="module")
def tep_acc():
    return _acc("tep", golden=(0, 600))[0]


def test_outside_baseline_normal_exposes_auto_segment_false_alarms():
    """T5-2 WHY（FX1／FX2）：tep_tp 自動選段（穩定優先）只看段內 0 誤報、舊驗收 PASS；但真值正常的段外時段
    持續告警大量出現。新口徑必須把它揭露出來並成為擋下原因，舊路徑（明確關掉加強檢查）維持原結果不變。

    期望值改變（2026-10 第三步 3e，使用者裁決 Q1 (e)）：tep_tp 自動選段的基準段外有 39 段已確認正常的資料可判定，
    精靈預設改用整段建模（段內不適用），段外持續告警由 24 變 15（訓練資料加倍、管制界限較寬）。原本的示範（段內 0、
    段外 24）用私有參數 ``_fit_mode="half"`` 保留；預設（整段建模）下段外仍有證據超標、仍擋下——3e 不能讓它過關。"""
    acc, _ = _acc("tep_tp", golden="auto", _fit_mode="half")
    out = acc["groups"]["outside"]
    assert acc["schema"] == 2 and acc["primary_group"] == "outside" and out["source"] == "truth_normal"
    assert out["windows"] == 42 and out["includes_clean_reentry"] is True
    assert out["persistent"] == 24 and out["events"] == 5
    assert "fpr_high_outside" in _codes(acc)
    assert acc["fpr_ok"] is False and acc["passed"] is False
    assert acc["holdout_golden_fpr"] == 0.0  # 只看段內的話仍是 0：舊口徑會讓它過關
    old = acceptance_from_dataset("tep_tp", golden="auto", window=60, compute_fwer=False)
    assert old.holdout_golden_fpr == 0.0 and old.fpr_ok is True
    full, _ = _acc("tep_tp", golden="auto")
    assert full["fit_plan"]["mode"] == "full" and full["primary_group"] == "outside"
    assert full["groups"]["outside"]["persistent"] == 15 and full["groups"]["outside"]["eligible"] == 39
    assert "fpr_high_outside" in _codes(full) and full["fpr_ok"] is False


def test_no_ground_truth_falls_back_to_inside_and_says_so(monkeypatch):
    """T5-3 WHY：自家資料沒有真值時，若默默只量段內，就回到舊的偏樂觀口徑；必須標明段外不可得、主要群組是段內，
    畫面要說「只用同一段正常資料的後半檢查」。"""
    from frontend import workbench as wb
    _use(monkeypatch, _frame([("A", 400, 0)]), (0, 400))
    acc, _ = _acc("custom", window=20)
    assert acc["groups"]["outside"]["source"] == "unavailable" and acc["primary_group"] == "inside"
    assert acc["groups"]["inside"]["windows"] == 10
    assert "drift_unmeasured" in _codes(acc) and "fpr_unmeasured" not in _codes(acc)
    text = str(wb.acceptance_card(acc, NOW))
    assert "只用同一段正常資料的後半檢查" in text and "沒有已確認正常的對照資料" in text


def test_both_counts_stored_and_basis_switch_needs_no_rescore(tep_acc, monkeypatch):
    """T5-4 WHY：使用者可以在啟用當下把計法從持續改成單次（或改回來）；只存一種會逼得重算、或讓兩種口徑混用。"""
    out = tep_acc["groups"]["outside"]
    for key in ("windows", "scored", "eligible", "single", "persistent", "events"):
        assert isinstance(out[key], int), key
    assert out["eligible"] < out["scored"]  # 持續口徑的分母扣掉結構上不可能的時段
    monkeypatch.setattr(acceptance_mod, "poll_once", lambda *a, **k: pytest.fail("不得重算"))
    v1, v2 = activation.fpr_view(out, 1), activation.fpr_view(out, 2)
    assert (v1["alarms"], v1["denom"]) == (out["single"], out["scored"])
    assert (v2["alarms"], v2["denom"]) == (out["persistent"], out["eligible"])
    _codes(tep_acc, {"min_windows": 0, "alarm_count": 1})
    _codes(tep_acc, {"min_windows": 0, "alarm_count": 2})


def test_min_windows_from_current_settings_marks_unverified(tep_acc):
    """T5-5 WHY（使用者裁決 D2）：設了最少時段數之後，未達者標「誤報未驗證」、不能設為現役；判斷用啟用當下的設定
    （建模時是 0），而不是建模時的快照。設 0 時沒有這個原因，但上限照列。"""
    assert tep_acc["policy"]["values"]["acceptance_min_windows"] == 0
    b30 = activation.activation_blockers(tep_acc, {"min_windows": 30, "alarm_count": 2})
    unverified = [b for b in b30 if b["code"] == "fpr_unverified"]
    assert unverified and "依目前設定" in unverified[0]["reason"] and "誤報未驗證" in unverified[0]["reason"]
    assert "fpr_unverified" not in _codes(tep_acc)
    assert activation.fpr_view(tep_acc["groups"]["outside"], 2)["upper95"] is not None


def _stop_frame():
    """A 240 → B 60（偏移）→ A 240；第 420 列前停機 2 小時（落在每段 20 筆的格線上）；380 列起偏移。"""
    t = list(pd.date_range("2026-01-01", periods=420, freq="min"))
    t += list(pd.date_range(t[-1] + pd.Timedelta(minutes=121), periods=120, freq="min"))
    return _frame([("A", 240, 0), ("B", 60, 8), ("A", 80, 0), ("A", 160, 6)], stamps=pd.DatetimeIndex(t))


def test_acceptance_persisted_count_matches_timeline_across_product_change_and_stop(tmp_path, monkeypatch):
    """T5-6 WHY（第二步 §7 契約）：驗收報告的持續告警數必須和時間線（上線）完全相同：同一個分段 helper、
    換產品與停機歸零、其他產品不評分。兩個突變（不傳分段、分段不帶適用產品）都必須讓數字不再相同。"""
    from health_index.deploy.bundle import save
    f = _stop_frame()
    _use(monkeypatch, f, (0, 240), drift=np.zeros(len(f), dtype=bool))
    acc, bundle = _acc("custom", window=20)
    path = str(tmp_path / "m.joblib")
    save(bundle, path)
    tl = demo.score_timeline(path, "custom", stop_gap_minutes=30)
    online = sum(p["persisted_alarm"] for p in tl["all_points"] if p["start"] >= 300)
    assert acc["groups"]["outside"]["persistent"] == online and online > 0

    real_poll = acceptance_mod.poll_once
    monkeypatch.setattr(acceptance_mod, "poll_once", lambda *a, segments=None, **k: real_poll(*a, **k))
    assert _acc("custom", window=20)[0]["groups"]["outside"]["persistent"] != online  # 突變一：不傳分段
    monkeypatch.setattr(acceptance_mod, "poll_once", real_poll)

    import types
    real_scope = demo._timeline_scope
    monkeypatch.setattr(demo, "_timeline_scope",
                        lambda b, fr, w, g: real_scope(types.SimpleNamespace(training_rows=None), fr, w, g))
    assert _acc("custom", window=20)[0]["groups"]["outside"]["persistent"] != online  # 突變二：不帶適用產品


def test_selection_with_known_drift_is_excluded_and_disclosed(monkeypatch):
    """T5-13 WHY（統計紅隊 should）：所選基準段混到已知偏移時，段內若照算會灌高段內誤報；偏移群組若含選段列，
    就是在訓練列上量偵測力。兩者都要排除，並揭露污染列數。"""
    real = registry.build

    def build(name, **kw):
        ds, gt = real("synthetic", **kw)
        dm = np.asarray(gt.drift_mask).copy()
        dm[280:300] = True
        return ds, dataclasses.replace(gt, drift_mask=dm)
    monkeypatch.setattr(registry, "build", build)
    from frontend import workbench as wb
    # 期望值改變（2026-10 第三步 3e）：synthetic (0,300) 段外有 4 段可判定 → 預設整段建模，段內不適用；原本的段內
    # 排除檢查改用私有參數 _fit_mode="half" 保留。兩種做法下偏移群組都不得含選段列、污染列數都要揭露；揭露文字依
    # 建模方式不同：前後各半時「訓練用到的前半仍包含它們」，整段建模時這些列「全部用於訓練」（寫錯會讓人低估污染）。
    acc, _ = _acc("synthetic", golden=(0, 300), _fit_mode="half")
    assert acc["groups"]["inside"]["rows"] == 130 and acc["groups"]["inside"]["row_runs"] == [[150, 280]]
    assert acc["selection_contamination"]["drift_rows"] == 20
    assert acc["drift"]["rows"] == 300 and acc["drift"]["windows"] == 5  # 只剩 [1200,1500)
    assert "訓練用到的前半仍包含它們" in str(wb.acceptance_card(acc, NOW))
    full, _ = _acc("synthetic", golden=(0, 300))
    assert full["fit_plan"]["mode"] == "full" and full["groups"]["inside"]["source"] == "full_fit"
    assert full["selection_contamination"]["drift_rows"] == 20
    assert full["drift"]["rows"] == 300 and full["drift"]["windows"] == 5
    text = str(wb.acceptance_card(full, NOW))
    assert "整段建模時全部用於訓練" in text and "訓練用到的前半" not in text


def _nan_at(monkeypatch, row):
    real = registry.build

    def build(name, **kw):
        ds, gt = real("synthetic", **kw)
        ds.frame.iloc[row, ds.frame.columns.get_loc(gt.x_columns[0])] = np.nan
        return ds, gt
    monkeypatch.setattr(registry, "build", build)


def test_outside_unavailable_windows_excluded_not_raised(monkeypatch):
    """T5-14 WHY：段外常是整段歷史，一段壞資料不能讓整個驗收失敗，也不能被當成「沒告警」算進分母；
    段內是使用者自己選的資料，出現無法評分的時段仍要明講失敗、請修正後重來。"""
    _nan_at(monkeypatch, 700)  # 段外 [600,900) 的第 2 段
    acc, _ = _acc("synthetic", golden=(0, 300))
    out = acc["groups"]["outside"]
    assert out["unavailable"] == 1 and out["windows"] == 5 and out["scored"] == 4
    assert any("無法評分" in w for w in acc["warnings"])
    _nan_at(monkeypatch, 200)  # 段內（基準段後半 [150,300)）
    with pytest.raises(ValueError):
        _acc("synthetic", golden=(0, 300))


def test_outside_cap_keeps_whole_runs(monkeypatch):
    """T5-15 WHY（Rule 6）：acceptance_from_dataset 是通用 API，段外可能是好幾年的歷史；要有成本上界。
    截斷時只取完整的連續區段（拆開會破壞持續計數），並揭露總段數與實際評了幾段。"""
    from frontend import workbench as wb
    f = _frame([("A", 400, 0), ("B", 40, 0), ("A", 1200, 0), ("B", 40, 0), ("A", 1200, 0)])
    _use(monkeypatch, f, (0, 400), drift=np.zeros(len(f), dtype=bool))
    acc, _ = _acc("custom", window=20)
    out = acc["groups"]["outside"]
    assert acceptance_mod.OUTSIDE_MAX_WINDOWS == 100
    assert out["capped"] is True and out["windows"] == 60 and out["windows_total"] == 120
    assert out["row_runs"] == [[440, 1640], [1680, 2880]] and out["evaluated_runs"] == [[440, 1640]]
    assert "只評了前 60 段" in str(wb.acceptance_card(acc, NOW))


def test_holdout_golden_fpr_keeps_legacy_meaning_and_json_safe(tep_acc):
    """T5-16 WHY：舊鍵 holdout_golden_fpr 被很多沒經過新畫面的地方讀（歷史頁、匯出、舊存檔關卡）；
    同一個鍵若改成段外或持續口徑，就會被無聲混用。它維持「段內單次超標率」；0 時段時寫 null（不是 NaN，
    NaN 會讓 JSON 存檔失敗或被當成 0）。

    期望值改變（2026-10 第三步 3e）：tep (0,600) 與 synthetic (0,110) 的段外都有 ≥ 2 段可判定 → 預設整段建模，
    沒有段內，舊鍵依原意是 null（不是 0、不是段外的數字）。「段內單次超標率」的原意改用前後各半的建模驗證。"""
    assert tep_acc["fit_plan"]["mode"] == "full" and tep_acc["holdout_golden_fpr"] is None
    half, _ = _acc("synthetic", golden=(0, 300), _fit_mode="half")
    inside = half["groups"]["inside"]
    assert inside["scored"] and half["holdout_golden_fpr"] == round(inside["single"] / inside["scored"], 4)
    short, _ = _acc("synthetic", golden=(0, 110), _fit_mode="half")
    assert short["groups"]["inside"]["windows"] == 0 and short["holdout_golden_fpr"] is None
    json.dumps(short, allow_nan=False)
    json.dumps(tep_acc, allow_nan=False)


def test_fpr_gate_needs_evidence_of_excess_not_point_estimate(tep_acc):
    """使用者裁決 Q1 (c) WHY：誤報關卡只在「95% 下限 > 5%」（有證據顯示超標）時才算 fpr_high_*。
    若改回 (a) 點估計 > 5%，小樣本只要碰到 1 次誤報（例如段外持續 1/4＝25%）就會擋下其實正常的模型；
    (c) 放行它，但醒目顯示 95% 上限（約 75%）、結果標「✓ 樣本少」，交給最少時段數設定把關。
    真的有證據超標（持續 3/4、單次 2/5，下限都 > 5%）時仍要擋，原因文字寫出 95% 下限。
    這條在 FPR_GATE_RULE 被改成點估計、或改成看上限時必須失敗（Rule 9）。"""
    import copy

    from frontend import workbench as wb
    acc = copy.deepcopy(tep_acc)
    assert acc["primary_group"] == "outside"
    out = acc["groups"]["outside"]
    out.update(windows=5, scored=5, eligible=4, single=1, persistent=1, events=1)
    view = activation.fpr_view(out, 2)
    assert view["rate"] > activation.TARGET_FPR >= view["lower95"]  # 點估計 25% 超標，但下限約 1.3%
    assert not [c for c in _codes(acc) if c.startswith("fpr_high")]
    card = str(wb.acceptance_card(acc, NOW))
    assert f"{view['upper95']:.0%}" == "75%" and "75%" in card
    assert "✓ 樣本少" in card and "✗ 超標" not in card and "很可能不超過 75%" in card

    out.update(single=3, persistent=3, events=1)
    high = [b for b in activation.activation_blockers(acc, NOW) if b["code"] == "fpr_high_outside"]
    assert high and "95% 下限" in high[0]["reason"] and "有證據顯示超標" in high[0]["reason"]
    assert "✗ 超標" in str(wb.acceptance_card(acc, NOW))

    out.update(single=1, persistent=0, events=0)  # 單次口徑 1/5：點估計 20% 超標，但下限約 1%，放行
    assert "fpr_high_outside" not in _codes(acc, {"min_windows": 0, "alarm_count": 1})
    out.update(single=2)  # 單次口徑 2/5：下限約 7.6% > 5%，有證據超標
    assert "fpr_high_outside" in _codes(acc, {"min_windows": 0, "alarm_count": 1})


def test_policy_path_rejects_explicit_compute_fwer_and_uses_effective_window(monkeypatch):
    """T7-14 WHY：新路徑的加強檢查只由 D1 規則決定；同時接受呼叫端給的 compute_fwer 就是兩個真相。D1 的 m 要用
    評分實際用的窗長：呼叫端沒給窗長（None）時，decide 必須收到 config 的預設窗長，而不是 None 或 0。
    驗收用的模型就是規則判定後的那一個（compute_fwer 與 fwer_rule 一致，判定與設定快照都跟著模型保存）。"""
    from health_index.config import DEFAULT
    from health_index.deploy import fwer_rule
    with pytest.raises(ValueError, match="D1"):
        acceptance_from_dataset("synthetic", golden=(0, 300), policy=SNAP, compute_fwer=True)
    seen = []
    real = fwer_rule.decide

    def spy(hi, window, **kw):
        seen.append((window, kw))
        return real(hi, window, **kw)
    monkeypatch.setattr(fwer_rule, "decide", spy)
    report, bundle = acceptance_from_dataset("synthetic", golden=(0, 300), window=None, policy=SNAP,
                                             return_bundle=True)
    assert seen and seen[0][0] == DEFAULT.drift_window
    assert seen[0][1] == {"min_cal_windows": 8, "max_seconds": 2.0}
    assert bundle.compute_fwer is bundle.fwer_rule["enabled"] and report.fwer_rule == bundle.fwer_rule
    assert bundle.policy_snapshot == SNAP
