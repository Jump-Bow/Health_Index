"""2026-10 第三步 3b（P0-7）WHY 測試：加強檢查（FWER 腿）依 D1 規則在建模當下決定。

WHY：加強檢查（比對儀表之間的關係有沒有慢慢走樣）是抓「每個儀表都在規格內」隱性偏移的主力；但基準段太短時，
它的比較樣本太少，開了正常生產也會常亮燈。使用者裁決（D1）：
- 資料前後相依（block 路徑）：訓練資料最後三分之一切得出 m 段完整時段，m ≥ 門檻（預設 8，可設定）才開；
- 資料前後不相依（iid 路徑）：開，但建模時量每段計算時間，超過上限（預設 2 秒，可設定）就不開；
- 切不出獨立比較樣本（``_fwer_split_`` False）→ 關；
- 驗收與上線用同一個 ``bundle.compute_fwer``，判定與量到的秒數、機器資訊一併保存；
- 畫面說明開／未開與原因，百分點依 m 查表，註明以持續告警標定、是模擬資料的暫定值。
這些測試在規則的 m 與 health.py 實際切的校準段脫鉤、判定沒有被保存、或畫面又引導改用自動選段時必須失敗（Rule 9）。
"""
import copy
import warnings

import numpy as np
import pytest

from health_index.adapters import registry
from health_index.deploy import fwer_rule
from health_index.health import HealthIndex

_AT = "2026-10-07T10:00:00+08:00"


@pytest.fixture(scope="module")
def tep_tp():
    ds, gt = registry.build("tep_tp")
    return ds.frame[list(gt.x_columns)].to_numpy(dtype=float), gt


@pytest.fixture(scope="module")
def syn_hi():
    ds, gt = registry.build("synthetic")
    return HealthIndex().fit(ds.frame[list(gt.x_columns)].to_numpy(dtype=float)[:300])


def test_block_threshold_boundary_matches_calibration_split(tep_tp):
    """T7-1 WHY：規則的 m 必須就是 health.py 實際切出的校準段（最後三分之一）能切的完整時段數，同一個真相；
    1438 列 → m=8 開、1437 列 → m=7 關（門檻 8），而且門檻是設定值（調成 7 時 1437 列就開）。"""
    X, _ = tep_tp
    for n, m, on in ((1438, 8, True), (1437, 7, False)):
        hi = HealthIndex().fit(X[:n])
        rule, out = fwer_rule.decide(hi, 60)
        probe = copy.deepcopy(hi)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            probe._fit_fwer_calibration()
        assert rule["path"] == "block" and rule["block_len"] > 1 and rule["n_fit"] == n == len(hi._golden_)
        assert rule["m"] == m == len(probe._fwer_cal_) // 60 == (n - (2 * n) // 3) // 60
        assert rule["n_cal"] == len(probe._fwer_cal_) and rule["threshold_m"] == 8
        assert rule["enabled"] is on and rule["reason_code"] == ("block_enough" if on else "block_short")
        assert (out is not hi) is on  # 開＝回傳已校準的複本；關＝原本的模型
    assert fwer_rule.decide(HealthIndex().fit(X[:1437]), 60, min_cal_windows=7)[0]["enabled"] is True
    assert fwer_rule.forecast(1437, 60, half=False, min_cal_windows=8) == dict(
        need_fit=1438, need_sel=1438, m_if_block=7, short=True, threshold_m=8, window=60)
    assert fwer_rule.forecast(2876, 60, half=True, min_cal_windows=8)["need_sel"] == 2876
    assert fwer_rule.forecast(2875, 60, half=True, min_cal_windows=8)["short"] is True


def _fake_clock(durations):
    """每次量測前後各呼叫一次；回傳累加時間，讓量到的秒數等於 durations。"""
    ticks = [0.0]
    for d in durations:
        ticks += [ticks[-1], ticks[-1] + d]
    it = iter(ticks[1:])
    return lambda: next(it)


def test_iid_time_cap_decides_and_is_recorded(syn_hi):
    """T7-2 WHY（裁決）：資料前後不相依時依每段計算時間決定；判定與量到的秒數、機器資訊都要保存，
    否則事後無法追溯「為什麼這個模型沒開」。第一次就超過上限 2 倍時立刻停（避免建模卡住），否則取 3 次中位數。"""
    off, out = fwer_rule.decide(syn_hi, 60, max_seconds=1e-6)
    assert off["path"] == "iid" and off["block_len"] <= 1
    assert off["enabled"] is False and off["reason_code"] == "iid_slow" and out is syn_hi
    assert len(off["seconds_samples"]) == 1 and off["seconds_per_window"] > 1e-6
    assert off["machine"]["platform"] and off["machine"]["cpu_count"] and off["max_seconds"] == 1e-6
    assert off["rule_version"] == fwer_rule.RULE_VERSION and off["calibrated_basis"] == "persistent"
    on, out = fwer_rule.decide(syn_hi, 60, max_seconds=60)
    assert on["enabled"] is True and on["reason_code"] == "iid_fast" and len(on["seconds_samples"]) == 3
    assert out is not syn_hi and out._fwer_ready_
    mid, _ = fwer_rule.decide(syn_hi, 60, max_seconds=2.0, clock=_fake_clock([1.0, 3.0, 1.5]))
    assert mid["seconds_samples"] == [1.0, 3.0, 1.5] and mid["seconds_per_window"] == 1.5 and mid["enabled"] is True
    slow, _ = fwer_rule.decide(syn_hi, 60, max_seconds=2.0, clock=_fake_clock([5.0]))
    assert slow["seconds_samples"] == [5.0] and slow["enabled"] is False and slow["reason_code"] == "iid_slow"
    edge, _ = fwer_rule.decide(syn_hi, 60, max_seconds=2.0, clock=_fake_clock([3.0, 2.5, 2.1]))
    assert edge["enabled"] is False  # 中位數 2.5 > 2：沒有立刻停，但仍超過上限


def test_no_split_turns_off():
    """T7-3 WHY：切不出獨立比較樣本時，FWER 只能用訓練資料自己校準（in-sample），誤報率不受控（實證可達 0.44）；
    這時一律不開，原因寫明，並把「FWER split 停用」的警告轉交出去。"""
    ds, gt = registry.build("synthetic")
    X = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)[:24, :3]
    hi = HealthIndex().fit(X)
    rule, out = fwer_rule.decide(hi, 8)
    assert rule["enabled"] is False and rule["reason_code"] == "no_split" and rule["path"] == "no_split"
    assert out is hi and not hasattr(hi, "_fwer_cal_")
    assert any("split" in w for w in rule["warnings"])


def test_decide_forwards_split_warnings(syn_hi, monkeypatch, tmp_path):
    """T7-12 WHY：decide 在複本上校準時用 catch_warnings 收警告；若沒有轉交，「FWER 校準退回訓練內」這類揭露就被吞掉。
    規則本身與 M2 候選的 calibration.warnings 都要看得到。"""
    real = HealthIndex._fit_fwer_calibration

    def noisy(self):
        warnings.warn("FWER split 測試警告：校準樣本偏少", RuntimeWarning)
        return real(self)
    monkeypatch.setattr(HealthIndex, "_fit_fwer_calibration", noisy)
    rule, _ = fwer_rule.decide(syn_hi, 60, max_seconds=60)
    assert "FWER split 測試警告：校準樣本偏少" in rule["warnings"]

    from test_candidate_workspace import APPROVAL
    w, _, imported = _candidate_case(tmp_path)
    inputs = imported()
    c = w.build_candidate(w.prepare(inputs)["id"], inputs, APPROVAL)
    assert "FWER split 測試警告：校準樣本偏少" in c["calibration"]["warnings"]
    assert c["calibration"]["fwer_rule"]["warnings"] == ["FWER split 測試警告：校準樣本偏少"]


def _candidate_case(root):
    """與 test_candidate_workspace 的 case 夾具相同的最小設置（iid、每段 20 筆、加速用的少量重抽）。"""
    import json
    from dataclasses import replace

    import pandas as pd

    from health_index.config import DEFAULT
    from health_index.deploy.bundle import build_bundle, save
    from health_index.deploy.candidate_workspace import CandidateWorkspace
    w = CandidateWorkspace(root / "workspace")
    x = np.random.default_rng(231).normal(size=(240, 3))
    config = replace(DEFAULT, drift_window=20, perm_B=9, w_null_reps=5, fwer_n_boot=9)
    model = build_bundle("A", HealthIndex(config).fit(x[:100]), ["p", "t", "f"], golden=x[:100],
                         created_at="fixture", window=20, compute_fwer=False)
    save(model, str(root / "old.joblib"))
    registry_path = root / "registry.json"
    registry_path.write_text(json.dumps(dict(processes=[dict(id="P", display_name="Line", current_model_id="old")],
                                             models=[dict(id="old", process_id="P", version=1, path="old.joblib")])),
                             encoding="utf-8")
    frame = pd.DataFrame(x, columns=["p", "t", "f"])
    frame["time"] = pd.date_range("2026-09-01", periods=len(x), freq="min", tz="UTC")
    frame["mode"] = "steady"; frame["product"] = "A"; frame["campaign"] = "A1"
    spec = dict(timestamp="time", features=["p", "t", "f"], timezone="UTC", machine="M1", product_column="product",
                mode_column="mode", campaign_column="campaign", units={c: "unitless" for c in ["p", "t", "f"]},
                sample_seconds=60)

    def imported():
        upload = w.upload("new.csv", frame.to_csv(index=False).encode())
        snap = w.create_snapshot(upload["id"], spec, title="New data")
        d = dict(machine="M1", product="A", feature_map={c: c for c in ["p", "t", "f"]}, model_units=spec["units"],
                 sample_seconds=60, anchor=frame.time.iloc[0].isoformat(), confirmed=True, actor="engineer",
                 note="fixture contract")
        report = w.evaluate(snap["id"], registry_path, root, "old", d)
        return dict(report_id=report["id"], snapshot_id=snap["id"], train_start=frame.time.iloc[0].isoformat(),
                    train_end=frame.time.iloc[119].isoformat(), compare_start=frame.time.iloc[140].isoformat(),
                    compare_end=frame.time.iloc[-1].isoformat())
    return w, frame, imported


def test_decide_off_does_not_store_calibration(tep_tp, syn_hi, tmp_path):
    """T7-13 WHY：判定關時若把校準子模型（再 fit 一次的 L1/L2/L4）寫進模型檔，檔案無故變大約 1.8 倍，備份與封存
    跟著變大；判定關就必須回傳原本、沒有校準屬性的模型，存檔大小與舊行為相同。判定開時校準要已經在模型裡
    （與上線第一次延遲建立的是同一份，數學不變）。"""
    from health_index.deploy.bundle import build_bundle, save
    X, _ = tep_tp
    hi = HealthIndex().fit(X[510:877])  # tep_tp 穩定優先的前半：block、m=2 → 關
    rule, out = fwer_rule.decide(hi, 60)
    assert rule["enabled"] is False and out is hi
    for attr in ("_fwer_cal_", "_fwer_ready_", "_fwer_dqi_", "_fwer_mspc_", "_fwer_drift_"):
        assert not hasattr(out, attr), attr
    plain = HealthIndex().fit(X[510:877])
    a, b = tmp_path / "decided.joblib", tmp_path / "plain.joblib"
    save(build_bundle("A", out, list(range(X.shape[1])), golden=X[510:877], created_at=_AT), str(a))
    save(build_bundle("A", plain, list(range(X.shape[1])), golden=X[510:877], created_at=_AT), str(b))
    assert abs(a.stat().st_size - b.stat().st_size) < 1024
    on_rule, on = fwer_rule.decide(syn_hi, 60, max_seconds=60)
    assert on_rule["enabled"] is True and on._fwer_ready_ and hasattr(on, "_fwer_cal_")
    assert not hasattr(syn_hi, "_fwer_cal_")  # 校準只在複本上做，原模型不被改動
    lazy = copy.deepcopy(syn_hi)
    x = syn_hi._golden_[-60:]
    assert lazy.fwer_pvalues(x) == on.fwer_pvalues(x)  # 與上線延遲建立的校準結果相同


def test_long_baseline_rule_recovers_covert_drift(tep_tp):
    """T7-11 WHY（DoD#2 守門）：tep_tp 用整段 [0,3000) 當基準時（m=16），隱性偏移只有加強檢查抓得到（融合分數
    在自相關資料上對它惰性）。規則判錯（該開沒開）就會無聲失去 DoD#2：開時偏移段至少出現一次持續告警，
    強制關時為 0。"""
    from health_index.deploy.acceptance import _frame_source
    from health_index.deploy.bundle import build_bundle
    from health_index.deploy.runner import RunnerState, poll_once
    X, gt = tep_tp
    hi = HealthIndex().fit(X[:3000])
    rule, hi = fwer_rule.decide(hi, 60)
    assert rule["enabled"] is True and rule["m"] == 16
    drift = np.flatnonzero(np.asarray(gt.drift_mask))
    cols = list(range(X.shape[1]))
    counts = {}
    for on in (True, False):
        b = build_bundle("A", hi, cols, golden=X[:3000], created_at=_AT, window=60, compute_fwer=on)
        scores, _ = poll_once(b, _frame_source(X[drift[0]:drift[-1] + 1], cols), RunnerState(), window=60)
        counts[on] = sum(bool(s.persisted_alarm) for s in scores)
    assert counts[True] >= 1 and counts[False] == 0


def test_page_text_lookup_and_no_misleading_remedy():
    """T7-9 WHY：D1 驗證者指出草稿的「約 8–16 個百分點」和實測不符，要依 m 查表（查不到寫「約 4–16」）；
    每則都要註明門檻以「持續告警」口徑標定、是暫定值。流程紅隊 M3：說明不能再引導改用自動選段（長度優先）。"""
    from frontend import workbench as wb
    base = dict(rule_version=fwer_rule.RULE_VERSION, path="block", block_len=7, n_fit=367, n_cal=123,
                threshold_m=8, seconds_per_window=0.14, seconds_samples=[0.14], max_seconds=2.0,
                calibrated_basis="persistent", machine={}, warnings=[])
    m2 = str(wb.fwer_note({**base, "enabled": False, "reason_code": "block_short", "m": 2}, window=60))
    assert "約 16" in m2 and "8–16" not in m2 and "2,876" in m2
    m3 = str(wb.fwer_note({**base, "enabled": False, "reason_code": "block_short", "m": 3}, window=60))
    assert "約 4–16" in m3
    notes = [m2, m3,
             str(wb.fwer_note({**base, "enabled": True, "reason_code": "block_enough", "m": 8, "n_fit": 1438,
                               "n_cal": 480}, window=60)),
             str(wb.fwer_note({**base, "path": "iid", "enabled": True, "reason_code": "iid_fast", "m": None},
                              window=60)),
             str(wb.fwer_note({**base, "path": "iid", "enabled": False, "reason_code": "iid_slow", "m": None,
                               "seconds_per_window": 3.1}, window=60)),
             str(wb.fwer_note({**base, "path": "no_split", "enabled": False, "reason_code": "no_split", "m": None},
                              window=60))]
    for text in notes:
        assert "持續告警" in text and "暫定" in text and "長度優先" not in text and "自動建議" not in text
    blocked = str(wb.fwer_note({**base, "enabled": False, "reason_code": "block_short", "m": 2}, window=60,
                               blocked=True))
    assert "要開啟需要的長度" not in blocked and "想開啟" not in blocked
    assert "要開啟需要的長度" in m2
    single = str(wb.fwer_note({**base, "enabled": False, "reason_code": "block_short", "m": 2}, window=60,
                              alarm_count=1))
    assert "單次超標" in single and "6 個百分點" in single
    legacy = str(wb.fwer_note(None))
    assert "加強檢查規則上線前" in legacy


def test_cap_lowered_label_only_when_default_would_have_enabled(tmp_path):
    """Q3（使用者裁決）WHY：有人把「每段計算上限」調低、導致加強檢查關閉時，不擋啟用，但要在說明外面（不收在
    「加強檢查說明」裡）用橘色寫出「因計算上限被調低而關閉」與修改人、時間——這是可稽核的人為決定，不能被讀成
    系統自動判斷。反過來，若每段秒數在預設上限下本來就會關（例如 3 秒 > 預設 2 秒），歸因到「調低」是不實的
    （Rule 12），不能出現；上限等於預設值時也不能出現。這條測試在橘色標示消失、或歸因條件只看上限時必須失敗。"""
    from dash import html
    from frontend import workbench as wb
    from health_index.deploy import policy
    data = tmp_path / "workspace"
    policy.update(data, "fwer_max_seconds_per_window", 0.5, by="王工程師", reason="測試：排程太慢",
                  at="2026-10-01T08:00:00+00:00")
    snap = policy.snapshot(data, at=_AT, line=None)  # P1-0：快照必須指明線（這裡沒有線）
    change = snap["changes"]["fwer_max_seconds_per_window"]
    assert change["by"] == "王工程師" and change["at"] == "2026-10-01T08:00:00+00:00"
    assert "stop_gap_minutes" not in snap["changes"]  # 只記改過的項目
    base = dict(rule_version=fwer_rule.RULE_VERSION, path="iid", enabled=False, reason_code="iid_slow", block_len=1,
                n_fit=1438, n_cal=480, m=None, threshold_m=8, seconds_samples=[0.6, 0.6, 0.6], max_seconds=0.5,
                calibrated_basis="persistent", machine={}, warnings=[])

    def orange(note):
        return [c for c in note.children if isinstance(c, html.Div) and (getattr(c, "style", None) or {}).get("color") == "#c2410c"]

    note = wb.fwer_note({**base, "seconds_per_window": 0.6}, window=60, policy_snapshot=snap)
    top = orange(note)  # 直接掛在說明外層（Details 之外），收合時也看得到
    assert len(top) == 1
    text = str(top[0].children)
    # 期望值改變的 WHY（P1-UI-G2 V3：紀錄時間一律用畫面寫法）：原本斷言原始字串「2026-10-01T08:00:00+00:00」，
    # 那會被看成 08:00（其實是台灣時間 16:00）；修改人與修改時間仍必須出現，只是改成台灣時間的寫法。
    assert "計算上限被調低" in text and "王工程師" in text and "2026-10-01 16:00" in text
    assert "T08:00:00" not in text
    assert "修改人未記錄" not in text
    # 驗收快照（acc["policy"]）也能當來源
    assert orange(wb.fwer_note({**base, "seconds_per_window": 0.6}, window=60, acc={"policy": snap}))
    # 3.0 秒：預設 2 秒下本來就會關 → 不是「調低」造成的
    slow = wb.fwer_note({**base, "seconds_per_window": 3.0, "seconds_samples": [3.0]}, window=60,
                        policy_snapshot=snap)
    assert not orange(slow) and "計算上限被調低" not in str(slow)
    # 上限等於預設：沒有調低
    same = wb.fwer_note({**base, "seconds_per_window": 3.0, "seconds_samples": [3.0], "max_seconds": 2.0},
                        window=60, policy_snapshot=policy.snapshot(tmp_path / "fresh", at=_AT, line=None))
    assert not orange(same) and "計算上限被調低" not in str(same)
    assert wb.fwer_cap_lowered({**base, "seconds_per_window": 3.0}, snap) is None
    assert wb.fwer_cap_lowered({**base, "seconds_per_window": 2.0}, snap) is not None  # 剛好等於預設＝預設下會開


def test_build_blocked_hides_how_to_enable(tmp_path, monkeypatch):
    """T7-9 後半 WHY（流程紅隊 M3）：被擋下時，若加強檢查說明和擋下原因並排出現「要開啟需要多長」，會被讀成補救方式
    （選更長的段），但開了加強檢查不代表能通過驗收。被擋時這一段不能出現在第④關的輸出。"""
    from test_assets_demo import _ui
    from health_index.deploy import demo
    ui = _ui(monkeypatch, tmp_path)
    rule = dict(rule_version=fwer_rule.RULE_VERSION, enabled=False, path="block", reason_code="block_short",
                block_len=7, n_fit=367, n_cal=123, m=2, threshold_m=8, seconds_per_window=0.14,
                seconds_samples=[0.14], max_seconds=2.0, calibrated_basis="persistent", machine={}, warnings=[])
    acc = {"available": True, "schema": 2, "window": 60, "persistence_k": 2, "holdout_golden_fpr": None,
           "groups": {"inside": {"source": "holdout_in_selection", "rows": 30, "windows": 0, "scored": 0,
                                 "eligible": 0, "single": 0, "persistent": 0, "events": 0, "not_applicable": 0,
                                 "unavailable": 0},
                      "outside": {"source": "unavailable"}},
           "primary_group": "inside", "drift": None, "drift_recall": None, "recall_ok": None, "y_fpr_ok": None,
           "fwer_rule": rule, "policy": {"version": 0, "taken_at": _AT, "values": {}}, "warnings": []}
    monkeypatch.setattr(demo, "build_model_for_process", lambda *a, **k: {
        "saved": False, "acceptance": acc, "block_reason": "fpr_unmeasured",
        "block_message": {"reason": "基準段後半只有 30 筆，不足一段", "remedy": "請選更長的正常基準段"}})
    out = ui._build(1, {"mode": "new"}, "被擋線", "synthetic", {"range": [0, 60]}, [0, 60], 60, [], [])
    text = str(out[1])
    assert "加強檢查" in text and "要開啟需要的長度" not in text and "想開啟" not in text


def test_bundle_is_single_source_and_caches_match(tmp_path):
    """T7-4 WHY：加強檢查的判定存在四處（模型檔 compute_fwer、模型檔 fwer_rule、registry 驗收快取、設定快照）；
    任何兩處不同，驗收與上線就再度脫鉤。以模型檔為準，其餘必須同值；驗收當時的評分要能用存下的模型、
    不傳 compute_fwer（與線上預設相同）原樣重現。"""
    from health_index.deploy import acceptance as acc_mod, demo
    from health_index.deploy.bundle import load
    reg, md = str(tmp_path / "registry.json"), str(tmp_path)
    p = demo.create_process(reg, display_name="tep", dataset="tep", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden="auto", window=60, at=_AT)
    assert r["saved"] is True
    b = load(f"{md}/{r['model']['path']}")
    acc = demo.model_history(reg, p["id"])["models"][0]["acceptance"]  # 從 registry 檔讀回（JSON 來回）
    assert b.fwer_rule is not None and b.fwer_rule["path"] == "iid"
    assert b.compute_fwer is b.fwer_rule["enabled"] is acc["fwer_rule"]["enabled"] is True
    assert acc["fwer_rule"] == b.fwer_rule and b.policy_snapshot == acc["policy"]
    ds, gt = registry.build("tep")
    fr = ds.frame
    seg = demo._timeline_scope(b, fr, 60, 30)["segments"]
    x_all = fr[list(b.x_columns)].to_numpy(dtype=float)
    out = acc["groups"]["outside"]
    rows = np.concatenate([np.arange(a, z) for a, z in out["evaluated_runs"]])
    runs, *_ = acc_mod._score_group(b, x_all, rows, 60, seg)
    again = acc_mod._group_stats(runs, 2)
    assert {k: again[k] for k in ("scored", "single", "persistent")} == {
        k: out[k] for k in ("scored", "single", "persistent")}


def test_settings_diff_by_scope(tmp_path):
    """T7-5 WHY（§2.3）：加強檢查兩項隨模型凍結——改了設定，舊模型不會跟著變，畫面要寫「建立時是 8 段（目前 7 段）」；
    停機門檻是即時設定，寫成「舊設定」是不實的一致性宣稱，要寫「驗收時 30 分鐘、線上目前 45 分鐘」；
    最少時段數是啟用當下判斷，不得出現「舊設定」字樣。"""
    from frontend import fleet
    from health_index.deploy import demo, policy
    data = tmp_path / "workspace"
    reg, md, inc = str(tmp_path / "registry.json"), str(tmp_path), str(tmp_path / "inc.json")
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT,
                                     policy=policy.snapshot(data, at=_AT, line=policy.line_ref(p)))  # P1-0：快照指明線
    assert r["saved"] is True and r["acceptance"]["fwer_rule"]["threshold_m"] == 8
    policy.update(data, "fwer_min_cal_windows", 7, by="王工程師", reason="測試")
    policy.update(data, "stop_gap_minutes", 45, by="王工程師", reason="測試")
    policy.update(data, "acceptance_min_windows", 30, by="王工程師", reason="測試")
    diffs = {d["key"]: d for d in policy.diff(r["acceptance"]["policy"], policy.read(data), line=policy.line_ref(p))}
    assert set(diffs) == {"fwer_min_cal_windows", "stop_gap_minutes", "acceptance_min_windows"}
    assert (diffs["fwer_min_cal_windows"]["then"], diffs["fwer_min_cal_windows"]["now"]) == (8, 7)
    assert diffs["stop_gap_minutes"]["scope"] == "live" and diffs["acceptance_min_windows"]["scope"] == "decision"
    d = fleet.line_detail_data(reg, md, inc, p["id"], window=60, workspace_dir=str(data))
    text = str(fleet._model_info_view(d["model_info"]))
    assert "建立時的加強檢查門檻是 8 段" in text and "目前 7 段" in text
    assert "線上目前用 45 分鐘" in text and "驗收時停機門檻是 30 分鐘" in text
    assert "舊設定" not in text


def _lowered_rule_and_snapshot(tmp_path):
    from health_index.deploy import policy
    data = tmp_path / "workspace"
    policy.update(data, "fwer_max_seconds_per_window", 0.5, by="王工程師", reason="測試：排程太慢",
                  at="2026-10-01T08:00:00+00:00")
    snap = policy.snapshot(data, at=_AT, line=None)
    rule = dict(rule_version=fwer_rule.RULE_VERSION, path="iid", enabled=False, reason_code="iid_slow", block_len=1,
                n_fit=600, n_cal=200, m=None, threshold_m=8, seconds_per_window=0.6, seconds_samples=[0.6, 0.6, 0.6],
                max_seconds=0.5, calibrated_basis="persistent", machine={}, warnings=[])
    return data, snap, rule


def test_wizard_preview_shows_cap_lowered_label(tmp_path, monkeypatch):
    """Q3 WHY（驗證者 M23 變異存活）：第②關「試算加強檢查會不會開」若因計算上限被人調低而顯示「不會開」，
    畫面必須用橘色寫出是「計算上限被調低」與修改人——否則工程師會以為是資料本身不適合，而去改選段。"""
    from types import SimpleNamespace
    from frontend import demo_app
    data, snap, rule = _lowered_rule_and_snapshot(tmp_path)
    monkeypatch.setattr(demo_app, "_DATA_DIR", str(data))
    monkeypatch.setattr(demo_app, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview", triggered=[{"value": 1}]))
    monkeypatch.setattr(demo_app.demo, "fwer_preview", lambda *a, **k: rule)
    out = demo_app._fwer_try(1, "tep", "auto", 60, None, [])
    text = str(out)
    assert "不會開" in text and "計算上限被調低" in text and "王工程師" in text and "#c2410c" in text


def test_candidate_info_shows_who_lowered_the_cap(tmp_path, monkeypatch):
    """Q3 WHY（驗證者 M22 變異存活）：資料管理的候選建立紀錄也要寫出「因計算上限被調低而關閉」與修改人、時間；
    若畫面沒把建模當下的設定快照傳給說明，只會顯示「修改人未記錄」，稽核鏈就斷了。"""
    from dash import Dash
    from frontend import candidate_workspace as view
    from health_index.deploy import candidate_workspace as cw
    data, snap, rule = _lowered_rule_and_snapshot(tmp_path)
    fake = dict(id="c1", snapshot_id="s1", title="候選一",
                calibration=dict(enabled=False, split=False, warnings=[], fwer_rule=rule, policy=snap),
                plan=dict(comparison=dict(start="2026-01-01T00:00:00+00:00", end="2026-01-02T00:00:00+00:00")))
    monkeypatch.setattr(cw.CandidateWorkspace, "candidate", lambda self, cid: fake)
    app = Dash(__name__)
    view.register(app, data_dir=tmp_path / "ws")
    calls = {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values()}
    out, disabled = calls["candidate_info"]("c1", "s1")
    text = str(out)
    assert disabled is False
    assert "計算上限被調低" in text and "王工程師" in text and "修改人未記錄" not in text
