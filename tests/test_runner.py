"""G2 線上評分 runner + 資料源 WHY 測試（Rule 9）。

marquee WHY：線上模擬重放公開資料集，模型 fit 於 golden A，時間線必須體現三條 DoD——golden 段健康
不告警、換產品/殘留飄移段告警、且**乾淨回歸 A 與殘留飄移 A 可區分**。當 runner 退化成「全告警」或
「全不告警」時，下列測試失敗。resume-safe（重啟接續）與 persistence_k（濾單窗毛刺）為線上必需性質。
"""

import numpy as np
import pytest

from health_index.adapters import registry
from health_index.deploy.bundle import build_bundle
from health_index.deploy.runner import (
    RunnerState,
    load_state,
    poll_once,
    run_replay,
    save_state,
)
from health_index.deploy.sources import FrameSource, PISource, replay_from_dataset
from health_index.health import HealthIndex


def _model_and_source(seed=5, ds_strength=1.2):
    ds, gt = registry.build("synthetic", seed=seed, drift_strength=ds_strength)
    cols = list(gt.x_columns)
    Xg = ds.frame.loc[np.asarray(gt.golden_mask), cols].to_numpy()
    bundle = build_bundle("A", HealthIndex().fit(Xg), cols, golden=Xg, created_at="t")
    src = FrameSource(ds.frame, cols)
    return bundle, src, gt


def test_replay_timeline_reflects_dod():
    """marquee：重放整段——golden 窗健康不告警、換產品/殘留飄移窗告警（隱性飄移被抓）。"""
    bundle, src, gt = _model_and_source()
    scores = run_replay(bundle, src, window=60, compute_fwer=False)
    gm, dm = np.asarray(gt.golden_mask), np.asarray(gt.drift_mask)
    golden_w = [s for s in scores if gm[s.start : s.end].all()]
    drift_w = [s for s in scores if dm[s.start : s.end].any()]
    assert golden_w and drift_w
    assert all(s.health_index > 0.8 and not s.raw_alarm for s in golden_w)  # golden 健康
    assert all(s.health_index < 0.6 and s.raw_alarm for s in drift_w)  # 殘留飄移被抓


def test_clean_reentry_distinguished_from_drift_reentry():
    """marquee（DoD#3）：乾淨回歸 A（換產品後的同 grade A、非 drift）健康，而殘留飄移 A 告警——
    這是本系統存在的理由。當兩者無法區分時失敗。"""
    bundle, src, gt = _model_and_source()
    scores = run_replay(bundle, src, window=60, compute_fwer=False)
    gm, dm = np.asarray(gt.golden_mask), np.asarray(gt.drift_mask)
    grade = src.frame["grade_label"].to_numpy()
    # 乾淨回歸 A：grade==A、非 golden、非 drift
    clean = [s for s in scores if grade[s.start] == "A" and not gm[s.start : s.end].all() and not dm[s.start : s.end].any()]
    drift = [s for s in scores if dm[s.start : s.end].any()]
    assert clean and drift
    assert all(s.health_index > 0.8 and not s.raw_alarm for s in clean)  # 乾淨回歸不誤報
    assert all(s.raw_alarm for s in drift)  # 殘留飄移告警
    assert min(s.health_index for s in clean) - max(s.health_index for s in drift) > 0.3  # 明確分離


def test_poll_once_resume_safe():
    """WHY（重啟安全）：把整段拆成兩次 poll，游標續推、不重複處理、連續告警數跨 poll 保留——
    結果與一次跑完逐窗相同。"""
    bundle, src, _ = _model_and_source()
    full = run_replay(bundle, src, window=60, compute_fwer=False)
    # 兩段 poll：先處理一半資料量（用較短 source 模擬「資料尚未到齊」）
    half = FrameSource(src.frame.iloc[:600], src.x_columns)
    s1, st1 = poll_once(bundle, half, RunnerState(), window=60, compute_fwer=False)
    s2, st2 = poll_once(bundle, src, st1, window=60, compute_fwer=False)  # 餘下資料到齊
    merged = s1 + s2
    assert len(merged) == len(full)
    assert [w.start for w in merged] == [w.start for w in full]  # 無重疊無遺漏
    assert all(np.isclose(a.health_index, b.health_index) for a, b in zip(merged, full))
    # 連續告警數跨 poll 邊界保留（st1 的計數被 s2 接續）
    assert all(m.consecutive == f.consecutive for m, f in zip(merged, full))


def test_persistence_k_filters_single_window_blips():
    """WHY：連續 k 窗告警才 persisted（濾單窗毛刺）。第一個告警窗 consecutive=1 不 persisted；
    連續第 k 窗才 persisted。"""
    bundle, src, _ = _model_and_source()
    scores = run_replay(bundle, src, window=60, persistence_k=2, compute_fwer=False)
    first_alarm = next(s for s in scores if s.raw_alarm)
    assert first_alarm.consecutive == 1 and first_alarm.persisted_alarm is False
    # 其後連續第二個告警窗 → persisted
    idx = scores.index(first_alarm)
    assert scores[idx + 1].raw_alarm and scores[idx + 1].consecutive == 2 and scores[idx + 1].persisted_alarm is True


def test_state_json_roundtrip(tmp_path):
    """WHY：狀態存檔/載入逐欄保留（重啟接續）；檔不存在回初始狀態（首次啟動）。"""
    st = RunnerState(cursor=720, consecutive_alarm=3)
    p = save_state(st, str(tmp_path / "state.json"))
    st2 = load_state(p)
    assert st2.cursor == 720 and st2.consecutive_alarm == 3
    assert load_state(str(tmp_path / "missing.json")) == RunnerState()  # 首次啟動


def test_framesource_mismatch_fails_loud():
    """WHY：x_columns 不存在於 frame → fail-loud（線上接錯 tag 不靜默跑出垃圾）。"""
    _, src, _ = _model_and_source()
    with pytest.raises(ValueError, match="x_columns"):
        FrameSource(src.frame, ["no_such_col"])


def test_replay_from_dataset_and_delayed_y():
    """WHY：replay_from_dataset 便利建源；延遲 Y 語義——只回游標前已觀測的 Y（被動分析）。"""
    src, gt = replay_from_dataset("synthetic", seed=1)
    assert len(src) > 0 and src.x_columns == gt.x_columns
    early = src.y_arrivals_until(100)
    late = src.y_arrivals_until(len(src))
    assert len(late) >= len(early)  # 游標推進→更多 Y「到達」


def test_pisource_is_honest_stub():
    """WHY（Rule 12）：PISource 為 stub，建構即 NotImplementedError 並指向 checklist，不假裝可用。"""
    with pytest.raises(NotImplementedError, match="NOT VERIFIED|stub|現場"):
        PISource()


# ---------- 2026-10 P0-8：換產品、停機後連續告警計數歸零（segments）----------

def _always_alarm_bundle(calls=None):
    """每窗都超標的假模型：只用來鎖住 runner 的計數機制，不涉偵測數學。"""
    from types import SimpleNamespace

    def score(x, **kw):
        if calls is not None:
            calls.append(len(x))
        return {"alarm": True, "health_index": .2, "subscores": {}, "hard_gates": {}, "pvalues": None}
    return SimpleNamespace(config=SimpleNamespace(drift_window=4, drift_persistence_k=2), window=4,
                           compute_fwer=False, x_columns=("a", "b"), product="A", created_at="v1",
                           health=SimpleNamespace(score=score))


def _zeros(n):
    import pandas as pd
    return FrameSource(pd.DataFrame(np.zeros((n, 2)), columns=["a", "b"]), ["a", "b"])


def test_segments_reset_count_and_skip_cross_segment_windows():
    """WHY：回到 A 的第一窗 consecutive=6～7 的根因（t9、FX7 v1[E]）——前段 A 與 B 的計數被帶過來。
    B 的窗不評分（not_applicable、raw_alarm=None、不算持續告警）；回到 A 第一窗 consecutive 必須是 1。"""
    b = _always_alarm_bundle()
    seg = np.array([0] * 8 + [-1] * 8 + [0] * 8)
    scores, _ = poll_once(b, _zeros(24), RunnerState(), segments=seg)
    assert [s.status for s in scores] == ["pending", "alarm",
                                          "not_applicable", "not_applicable", "pending", "alarm"]
    na = scores[2]
    assert na.raw_alarm is None and na.persisted_alarm is False and na.reasons == ["different_product"]
    assert scores[4].consecutive == 1 and scores[4].persisted_alarm is False
    # 窗起點偏 2：摻到 B 的窗，原因是 different_product
    scores, _ = poll_once(b, _zeros(24), RunnerState(cursor=2), segments=seg)
    assert scores[1].status == "not_applicable" and scores[1].reasons == ["different_product"]
    # 兩個都適用的段之間（另一適用產品或停機）跨段的窗：segment_boundary
    seg2 = np.array([0] * 6 + [1] * 10)
    scores, _ = poll_once(b, _zeros(16), RunnerState(), segments=seg2)
    assert scores[1].status == "not_applicable" and scores[1].reasons == ["segment_boundary"]
    assert scores[2].consecutive == 1


def test_segments_count_survives_poll_boundary_and_identity_unchanged_without_segments():
    """WHY：排程每次都是新呼叫、重啟後也要正確歸零；不傳 segments 時 identity 不變，既有狀態檔不失效。"""
    b = _always_alarm_bundle()
    seg = np.array([0] * 8 + [-1] * 8 + [0] * 8)
    whole, _ = poll_once(b, _zeros(24), RunnerState(), segments=seg)
    for split in (4, 16):  # 游標停在 A 段中間；或剛好停在 B→A 邊界
        first, st = poll_once(b, _zeros(split), RunnerState(), segments=seg[:split])
        rest, _ = poll_once(b, _zeros(24), st, segments=seg)
        assert [(s.start, s.consecutive, s.status) for s in first + rest] == \
               [(s.start, s.consecutive, s.status) for s in whole]
    plain, st_plain = poll_once(b, _zeros(8), RunnerState())
    _, st_seg = poll_once(b, _zeros(8), RunnerState(), segments=np.zeros(8, int))
    assert st_plain.identity != st_seg.identity
    with pytest.raises(ValueError, match="identity"):
        poll_once(b, _zeros(12), st_plain, segments=np.zeros(12, int))
    with pytest.raises(ValueError, match="segments"):
        poll_once(b, _zeros(8), RunnerState(), segments=np.zeros(5, int))


def test_poll_warns_when_every_window_not_applicable():
    """WHY：排程整次 poll 一窗都沒評分卻回 0 告警，就是無聲失效；要發出警告讓 log 看得到。"""
    import warnings
    b = _always_alarm_bundle()
    with pytest.warns(RuntimeWarning, match="全部未評分"):
        poll_once(b, _zeros(8), RunnerState(), segments=np.full(8, -1))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        poll_once(b, _zeros(8), RunnerState())


def test_new_segment_first_window_on_grid_does_not_inherit_count():
    """WHY（P0-8 核心）：停機或換到另一個適用產品，邊界剛好落在窗的格線上時，沒有任何「跨段窗」或「其他產品窗」
    會順手把計數歸零；只剩「新段第一窗計數先歸零」這條規則。拿掉它，停機前的告警會被帶過停機，
    回到 A 的第一窗就直接成為持續告警（consecutive=3）——正是本修正要擋的「回歸段第一窗繼承前段計數」。"""
    b = _always_alarm_bundle()
    seg = np.array([0] * 8 + [1] * 8)  # 兩段都適用此模型；邊界在第 8 列＝第 2 窗的起點（w=4）
    scores, _ = poll_once(b, _zeros(16), RunnerState(), segments=seg)
    assert all(s.status != "not_applicable" for s in scores)  # 邊界對齊格線：沒有跨段窗
    assert [(s.start, s.consecutive, s.persisted_alarm) for s in scores] == \
           [(0, 1, False), (4, 2, True), (8, 1, False), (12, 2, True)]


def test_new_segment_count_reset_survives_poll_split_at_boundary():
    """WHY：排程在段尾停下，下一次 poll 從新段開始時，state.consecutive_alarm 由上一次帶進來（=2）。
    新段第一窗必須從 1 重新算；否則排程（每次都是新呼叫）會把停機前的計數帶過停機。"""
    b = _always_alarm_bundle()
    seg = np.array([0] * 8 + [1] * 8)
    first, st = poll_once(b, _zeros(8), RunnerState(), segments=seg[:8])
    assert st.consecutive_alarm == 2 and first[-1].persisted_alarm is True
    rest, _ = poll_once(b, _zeros(16), st, segments=seg)
    assert (rest[0].start, rest[0].consecutive, rest[0].persisted_alarm) == (8, 1, False)


def test_stop_gap_on_grid_with_real_timestamps_resets_count():
    """WHY：用真實時間戳走完整條路（segment_ids → poll_once）：60 秒一筆、第 8 列前停機 3 小時（≥ 預設 30 分鐘），
    停機剛好落在 j*w 列。停機後第一窗必須 consecutive=1、不是持續告警；停機前的告警不能跨過停機。"""
    import pandas as pd
    from health_index.deploy.sources import SEG_STOP, segment_ids, segment_starts
    ts = pd.date_range("2026-01-01", periods=16, freq="60s")
    ts = ts.where(np.arange(16) < 8, ts + pd.Timedelta(hours=3))
    frame = pd.DataFrame({"timestamp": ts, "grade_label": "A", "a": 0.0, "b": 0.0})
    assert segment_starts(frame, stop_gap_minutes=30)[8] == SEG_STOP
    seg = segment_ids(frame, stop_gap_minutes=30)
    scores, _ = poll_once(_always_alarm_bundle(), FrameSource(frame, ["a", "b"]), RunnerState(), segments=seg)
    assert [(s.start, s.consecutive, s.persisted_alarm) for s in scores] == \
           [(0, 1, False), (4, 2, True), (8, 1, False), (12, 2, True)]
