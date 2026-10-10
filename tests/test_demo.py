"""線上模擬 demo orchestration WHY 測試（Rule 9）。

WHY：demo 四步（選資料→建模→確認→看健康指標）的邏輯核心須可獨立於 UI 驗證。marquee＝步驟4 時間線
在 demo 層仍體現三條 DoD（golden 健康/隱性飄移告警/乾淨回歸 vs 殘留飄移可分），且建模→存檔→重載→
評分的契約成立（指紋驗證）。當 demo 層接錯（region 標錯、bundle 路徑斷、golden 範圍錯）時失敗。
"""

import dataclasses

import numpy as np
import pytest

from health_index.adapters import registry
from health_index.deploy import demo
from truth import truth_label  # P1-6 A2：時間線不再帶 region，真值分組只留在測試


def test_available_datasets_curated_to_cstr():
    """demo 精靈只列 CSTR 相關（TEP 變體）以減少非專業使用者干擾；synthetic 等仍在 registry 供測試/驗證。"""
    from health_index.adapters import registry

    ds = demo.available_datasets()
    assert "tep_tp" in ds and "tep" in ds        # CSTR 相關保留
    assert "synthetic" not in ds                  # 非 CSTR/合成 → 從 demo UI 移除
    assert "synthetic" in registry.available()    # 但仍註冊（測試/驗證用），未真的刪除


def test_dataset_overview_shape_and_golden():
    ov = demo.dataset_overview("synthetic", seed=5, drift_strength=1.2)
    assert ov["n_rows"] == 1500 and ov["n_features"] == 10
    assert ov["golden_suggested"] == [0, 300]  # 第一個 A campaign
    assert len(ov["segments"]) == 5 and ov["has_labeled_drift"]


def test_build_save_load_model(tmp_path):
    m = demo.build_and_save_model(
        "synthetic", models_dir=str(tmp_path), created_at="2026-06-15T11:00+08:00", seed=5, drift_strength=1.2
    )
    assert m["golden_range"] == [0, 300] and m["n_golden"] == 300
    from health_index.deploy.bundle import load

    b = load(m["bundle_path"])  # verify=True 指紋通過
    assert b.product == "synthetic"


def test_build_with_auto_golden(tmp_path):
    """WHY：建模可用 golden='auto'（桶4b）——無 label 資料的挑選路徑經 demo 層接通。"""
    m = demo.build_and_save_model(
        "synthetic", golden="auto", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2
    )
    assert m["golden_range"] is not None and m["n_golden"] > 0


def test_dataset_overview_exposes_precise_x_columns():
    """增量9：dataset_overview 帶精確 X 欄名（前端說明卡 + 子集勾選用）。"""
    ov = demo.dataset_overview("synthetic", seed=5, drift_strength=1.2)
    assert ov["x_columns"] == [f"x0{i}" for i in range(10)]


def test_feature_subset_builds_and_scores(tmp_path):
    """增量9：只監控 10 取 7 的特徵子集——bundle.x_columns 即子集，且 score_timeline 維度對齊不崩。

    WHY：FrameSource 必須用 bundle.x_columns（子集）而非 gt.x_columns（全集），否則 mspc 維度不符。
    """
    feats = [f"x0{i}" for i in range(7)]  # 取前 7 個
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t",
                                  features=feats, seed=5, drift_strength=1.2)
    assert m["x_columns"] == feats
    from health_index.deploy.bundle import load
    assert list(load(m["bundle_path"]).x_columns) == feats  # bundle 存子集
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    assert tl["points"] and "health_index" in tl["points"][0]  # 子集模型評分不崩（維度對齊）


def test_feature_subset_rejects_under_two(tmp_path):
    """增量9：監控特徵 < 2 → fail loud（PCA 退化，不靜默建出爛模型）。"""
    with pytest.raises(ValueError):
        demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t",
                                  features=["x00"], seed=5, drift_strength=1.2)


def test_score_timeline_reports_subsample_coverage(tmp_path):
    """第二波（紅隊 A5）：降採樣時誠實回報覆蓋率——窗間空隙未評分（該段飄移可能漏抓），不假裝全程已評。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    sub = demo.score_timeline(m["bundle_path"], "synthetic", window=60, max_windows=5, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    full = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    # 2026-10 P0-8 期望值改變（規則改變的預期結果，不是回歸）：產品 B／C 的時段不再用 A 的模型評分，
    # synthetic 實際只評到 A 的 60% 列（原本 >= 0.9 是把 B/C 也算成「已評」）。本測試的 WHY 不變：
    # 圖表少畫點不能讓覆蓋率變低，也不能假裝全程評過——所以改成「降採樣前後相同」且等於實際評分窗數。
    assert sub["subsampled"] is True and sub["coverage_frac"] == full["coverage_frac"]  # Only the plot is reduced.
    assert full["subsampled"] is False
    assert full["coverage_frac"] == round(full["n_evaluated_windows"] * 60 / 1500, 3)
    assert full["n_evaluated_windows"] + full["n_excluded_windows"] == 25


def test_acceptance_reflects_user_golden():
    """增量9 根因修復：驗收吃使用者選的 golden（非固定真值段）——季節性/時序資料圈平穩段即可過 FPR gate。

    WHY：tep_tp 真值段 0:3000 含非平穩尾段 → 固定驗收恆 FPR-FAIL（不管使用者怎麼選）；改吃使用者 golden 後，
    圈平穩 0:1200 → FPR 過。讓「精靈選 golden」對 gate 終於有意義（先前對 gate 是裝飾）。
    """
    full = demo.acceptance_summary("tep_tp", window=60, golden=(0, 3000))
    stationary = demo.acceptance_summary("tep_tp", window=60, golden=(0, 1200))
    assert full["fpr_ok"] is False and stationary["fpr_ok"] is True  # 同資料集、僅 golden 段不同 → gate 結果不同


def test_score_timeline_reflects_dod(tmp_path):
    """marquee：demo 層時間線——golden 健康、drift 告警、乾淨回歸不誤報且與 drift 明確分離。"""
    m = demo.build_and_save_model(
        "synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2
    )
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    ds, gt = registry.build("synthetic", seed=5, drift_strength=1.2)  # 同一組 kwargs 取真值（P1-6 A2）
    by = {}
    for p in tl["points"]:
        by.setdefault(truth_label(gt, ds.frame, p["start"], p["end"]), []).append(p)
    assert {"golden", "drift", "clean_reentry"} <= set(by)
    assert all(p["health_index"] > 0.8 and not p["raw_alarm"] for p in by["golden"])
    assert all(p["raw_alarm"] for p in by["drift"])
    assert all(p["health_index"] > 0.8 and not p["raw_alarm"] for p in by["clean_reentry"])
    clean_min = min(p["health_index"] for p in by["clean_reentry"])
    drift_max = max(p["health_index"] for p in by["drift"])
    assert clean_min - drift_max > 0.3  # 乾淨回歸 vs 殘留飄移明確分離
    assert tl["n_alarms"] > 0


def test_score_timeline_carries_mspc_metrics(tmp_path):
    """C1 WHY：時間線每窗帶 X-only AVM 指標（GSI/T²/SPE 均值）——使 demo 能呈現「SPE 升起」等細節，
    非只有摺疊後的 health_index。drift 窗 SPE 均值須明顯高於 golden 窗（marquee）。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    ds, gt = registry.build("synthetic", seed=5, drift_strength=1.2)  # 同一組 kwargs 取真值（P1-6 A2）
    p0 = tl["points"][0]
    assert {"spe_mean", "t2_mean", "gsi_mean"} <= set(p0)
    by = {}
    for p in tl["points"]:
        by.setdefault(truth_label(gt, ds.frame, p["start"], p["end"]), []).append(p)
    golden_spe = max(p["spe_mean"] for p in by["golden"])
    drift_spe = min(p["spe_mean"] for p in by["drift"])
    assert drift_spe > golden_spe  # SPE 在 drift 窗升起（隱性飄移主訊號）


def test_window_detail_surfaces_gsi_rbc_pvalues(tmp_path):
    """C1 marquee：window_detail 攤開 subscores 摺疊掉的 AVM 細節——GSI/T²/SPE 原始與限、RBC 肇因排行、
    各層 p-value 與分層語義。drift 窗 SPE 越限比例高、RBC 排行非空。回應『看不到 GSI/RI 等詳細指標』。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    # 取一個 drift 窗（synthetic 最後一段 A_drift）
    from health_index.adapters import synthetic as syn

    _ds, gt = syn.generate(seed=5, drift_strength=1.2)
    didx = np.flatnonzero(np.asarray(gt.drift_mask))
    s0 = int(didx[0])
    d = demo.window_detail(m["bundle_path"], "synthetic", s0, s0 + 60, compute_fwer=True, seed=5, drift_strength=1.2)
    assert {"GSI_mean", "T2_mean", "T2_limit", "SPE_mean", "SPE_limit", "SPE_exceed_frac"} <= set(d["mspc"])
    assert d["mspc"]["SPE_exceed_frac"] > 0.3            # drift 窗 SPE 大幅越限
    assert len(d["rbc_ranking"]) == 10 and d["rbc_ranking"][0][1] >= d["rbc_ranking"][-1][1]  # 降序排行
    assert set(d["fwer_pvalues"]) == {"L1", "L2", "L4"}  # 各層 p-value 攤開
    assert all(d["layers"][k]["name"] for k in ("L1", "L2", "L4"))  # 分層語義
    assert d["alarm"] is True                            # drift 窗告警


def test_window_detail_compute_fwer_false_skips_pvalues(tmp_path):
    """WHY（成本旋鈕）：compute_fwer=False 時 p_value 全 None、仍給 GSI/T²/SPE/RBC（cheap 路徑）。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5)
    d = demo.window_detail(m["bundle_path"], "synthetic", 0, 60, compute_fwer=False, seed=5)
    assert d["fwer_pvalues"] is None
    assert d["mspc"]["GSI_mean"] >= 0 and len(d["rbc_ranking"]) > 0


def test_build_populates_y_health_when_y_present(tmp_path):
    """C2 WHY：建模偵測到軟量測 Y → 一併 fit YHealthIndex 存入 bundle（供顯示 Ŷ/可信度）。synthetic
    有稀疏 Y → y_health 應就位、has_y_health=True。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    assert m["has_y_health"] is True
    from health_index.deploy.bundle import load

    assert load(m["bundle_path"]).y_health is not None


def test_score_timeline_carries_confidence(tmp_path):
    """C2 WHY：時間線每窗帶 confidence（HI 判讀可信度＝GSI 域相似度）。golden 窗可信度高（在域內）。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    ds, gt = registry.build("synthetic", seed=5, drift_strength=1.2)  # 同一組 kwargs 取真值（P1-6 A2）
    assert "confidence" in tl["points"][0]
    by = {}
    for p in tl["points"]:
        by.setdefault(truth_label(gt, ds.frame, p["start"], p["end"]), []).append(p)
    assert all(0.0 <= p["confidence"] <= 1.0 for p in tl["points"])  # 極端外推可 underflow 至 0
    assert min(p["confidence"] for p in by["golden"]) > 0.7  # golden 在建模域內→高可信


def test_window_detail_has_confidence_and_soft_sensor(tmp_path):
    """C2：window_detail 帶 confidence + 軟測量區塊（available/n_y_obs；有 Y 觀測時 Ŷ）。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    d = demo.window_detail(m["bundle_path"], "synthetic", 0, 60, compute_fwer=False, seed=5, drift_strength=1.2)
    assert 0.0 < d["confidence"] <= 1.0
    assert d["soft_sensor"]["available"] is True
    assert "n_y_obs" in d["soft_sensor"]
    if d["soft_sensor"]["n_y_obs"] > 0:
        assert "yhat_mean" in d["soft_sensor"]  # 有 Y 觀測→給 Ŷ


def test_score_timeline_carries_yhat_vs_actual_y(tmp_path):
    """L3 映射呈現：有 Y 映射時，時間線每窗帶 Ŷ（yhat_mean）+ conformal 帶（yhat_band）；窗內有 Y 觀測
    則帶實際 Y（y_actual_mean）→ 前端可畫 Ŷ vs 實際 Y 對照子圖。has_y_mapping 旗標供前端判斷。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    assert tl["has_y_mapping"] is True
    p0 = tl["points"][0]
    assert "yhat_mean" in p0 and "yhat_band" in p0 and "y_actual_mean" in p0
    assert any(p["y_actual_mean"] is not None for p in tl["points"])  # 至少部分窗有實際 Y（稀疏軟量測）


def test_window_detail_no_y_health_when_y_insufficient(tmp_path):
    """C2 WHY（紅隊 RT2-g，誠實降級路徑）：Y 不足（synthetic_pgn golden Y 筆數 ≪ p=128，n≤p）→ bundle
    無 y_health → window_detail 軟測量區塊 available=False。鎖住「無 Y 時不假裝有軟測量」（非恆 available）。"""
    m = demo.build_and_save_model("synthetic_pgn", models_dir=str(tmp_path), created_at="t", seed=5)
    assert m["has_y_health"] is False
    d = demo.window_detail(m["bundle_path"], "synthetic_pgn", 0, 60, compute_fwer=False, seed=5)
    assert d["soft_sensor"]["available"] is False


def test_score_timeline_has_wall_clock_ts(tmp_path):
    """P0（作業員/現場工程師）：時間線每窗帶真實時間戳 ts（對齊 DCS/historian），非僅樣本索引。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    assert all(p.get("ts") for p in tl["points"])  # 每窗有非空時間戳


def test_window_detail_has_verdict(tmp_path):
    """P0（現場工程師）：下鑽帶『可信/存疑』一句話結論——把數字翻成判斷。golden 窗=正常、drift 窗=告警類。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    from health_index.adapters import synthetic as syn

    _ds, gt = syn.generate(seed=5, drift_strength=1.2)
    s0 = int(np.flatnonzero(np.asarray(gt.drift_mask))[0])
    dg = demo.window_detail(m["bundle_path"], "synthetic", 0, 60, compute_fwer=False, seed=5, drift_strength=1.2)
    dd = demo.window_detail(m["bundle_path"], "synthetic", s0, s0 + 60, compute_fwer=False, seed=5, drift_strength=1.2)
    assert dg["verdict"]["label"] == "正常"
    assert dd["verdict"]["label"] in {"可信告警", "存疑（外推）", "存疑（單層/邊緣）"}
    assert dd["verdict"]["reason"]


def test_acceptance_summary_wired(tmp_path):
    """P0（製程工程師，關鍵）：驗收摘要真的呼叫 acceptance（取代寫死『可上線』）——回 FPR/recall/裁決。"""
    r = demo.acceptance_summary("synthetic", window=40, seed=5, drift_strength=1.2)
    assert r["available"] is True
    assert "holdout_golden_fpr" in r and "passed" in r and r["verdict"]
    assert isinstance(r["fpr_ok"], bool)


def test_monitoring_overview_lists_current_health(tmp_path):
    """P0（作業員/處長）：總覽列各模型『當前健康紅綠燈』（評最後一窗），非僅檔名。"""
    demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    ov = demo.monitoring_overview(str(tmp_path), window=60)
    assert len(ov) == 1 and ov[0]["product"] == "synthetic"
    assert ov[0]["status"] in {"healthy", "alarm"} and isinstance(ov[0]["health"], float)


def test_score_timeline_subsamples_when_capped(tmp_path):
    """#2 修：max_windows 上限 → 加大 step 降採樣，窗數受限（高維/長資料集不卡 LOADING）。subsampled 旗標標示。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, max_windows=8, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    assert tl["subsampled"] is True and tl["n_windows"] <= 8
    # 降採樣後窗起點仍可下鑽（customdata 帶真實 start）
    assert all("ts" in p and "start" in p for p in tl["points"])


def test_tag_map_for_reads_config(tmp_path):
    """位號對照 config：讀 tags/{product}.json；無檔回 {}（識別映射）。"""
    import json as _json
    import os as _os

    _os.makedirs(str(tmp_path / "tags"))
    _json.dump({"x1": "FI-101"}, open(str(tmp_path / "tags" / "synthetic.json"), "w", encoding="utf-8"))
    assert demo.tag_map_for(str(tmp_path), "synthetic") == {"x1": "FI-101"}
    assert demo.tag_map_for(str(tmp_path), "nope") == {}


def test_window_detail_tag_map_remaps_rbc(tmp_path):
    """位號對照：tag_map 把 RBC 肇因欄名 → 現場 DCS 位號（現場工程師最後一哩）。無 config 維持欄名。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    d0 = demo.window_detail(m["bundle_path"], "synthetic", 0, 60, compute_fwer=False, seed=5, drift_strength=1.2)
    assert d0["tag_mapped"] is False
    top0 = d0["rbc_ranking"][0][0]
    d1 = demo.window_detail(m["bundle_path"], "synthetic", 0, 60, compute_fwer=False, tag_map={top0: "TIC-205"},
                            seed=5, drift_strength=1.2)
    assert d1["tag_mapped"] is True and d1["rbc_ranking"][0][0] == "TIC-205"


def test_score_timeline_rejects_corrupt_bundle(tmp_path):
    """WHY：步驟4 載入 bundle 走 verify——指紋不符（版本漂移/損毀）拒載，不靜默用壞模型評分。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5)
    # 竄改存檔 bundle 的指紋期望 → 重載 verify 失敗
    from health_index.deploy.bundle import BundleIntegrityError, load, save

    b = load(m["bundle_path"], verify=False)
    b.fingerprint_hi += 0.5
    save(b, m["bundle_path"])
    with pytest.raises(BundleIntegrityError):
        demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, stop_gap_minutes=30)


# ---------- 2026-10 P0-8／P0-9：換產品、停機後歸零；首頁、明細、事件同一套告警定義 ----------

def _synthetic_model(tmp_path, window=60):
    return demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", window=window,
                                     seed=5, drift_strength=1.2)


def _patch_build(monkeypatch, change=None):
    """讓 demo 讀到改過的 synthetic（模擬真實資料的掉筆、停機、換產品）；模型已用原資料建好。
    一律從未被改過的 registry.build 出發（多次呼叫不會疊加前一次的修改）。"""
    from health_index.adapters import registry
    original = getattr(registry.build, "_unpatched", registry.build)

    def build(name, **kw):
        ds, gt = original(name, seed=5, drift_strength=1.2)
        return change(ds, gt) if change else (ds, gt)
    build._unpatched = original
    monkeypatch.setattr(demo.registry, "build", build)


def test_timeline_excludes_other_product_and_rebuilds_persistence(tmp_path):
    """WHY（DoD#3 在使用者可見層）：乾淨換線不能因產品 B/C 開案；回到 A 的第一窗不得繼承前段計數；
    殘留飄移仍要抓到。"""
    m = _synthetic_model(tmp_path)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)
    ds, gt = registry.build("synthetic", seed=5, drift_strength=1.2)  # 同一組 kwargs 取真值（P1-6 A2）
    assert all(not (300 <= p["start"] < 600 or 900 <= p["start"] < 1200) for p in tl["all_points"])
    excluded = {(e["start"], e["reason"]) for e in tl["excluded_windows"]}
    assert excluded == {(s, "different_product") for s in list(range(300, 600, 60)) + list(range(900, 1200, 60))}
    assert tl["n_excluded_by_reason"] == {"different_product": 10, "product_change": 0, "time_gap": 0,
                                         "stop_gap_not_above_sampling": 0}
    first_back = next(p for p in tl["all_points"] if p["start"] == 1200)
    assert first_back["raw_alarm"] is True and first_back["consecutive"] == 1 and first_back["persisted_alarm"] is False
    by = {}
    for p in tl["all_points"]:
        by.setdefault(truth_label(gt, ds.frame, p["start"], p["end"]), []).append(p)
    assert sum(p["persisted_alarm"] for p in by["drift"]) >= 1
    assert not any(p["persisted_alarm"] for p in by["golden"] + by["clean_reentry"])
    assert tl["model_grades"] == ["A"] and tl["stop_gap_minutes"] == 30
    assert len({p["segment"] for p in tl["all_points"]}) == 3
    assert "其他產品 10 段" in demo.timeline_status(tl)


def test_timeline_model_scope_frozen_from_training_rows(tmp_path, monkeypatch):
    """WHY：適用範圍若跟著回播時的 ground-truth 標籤走，就等於讓標籤改寫模型判定；
    訓練列圈到少量 B 時，整段 B 會悄悄被評分，必須警告。"""
    from types import SimpleNamespace
    from health_index.adapters import registry
    m = _synthetic_model(tmp_path)
    base = demo.score_timeline(m["bundle_path"], "synthetic", window=60, seed=5, drift_strength=1.2, stop_gap_minutes=30)

    def relabel(ds, gt):
        mask = np.zeros(len(ds.frame), bool)
        mask[-300:] = True
        return ds, dataclasses.replace(gt, golden_mask=mask)
    _patch_build(monkeypatch, relabel)
    moved = demo.score_timeline(m["bundle_path"], "synthetic", window=60, stop_gap_minutes=30)
    assert moved["model_grades"] == base["model_grades"] == ["A"]
    assert moved["excluded_windows"] == base["excluded_windows"]
    monkeypatch.undo()
    ds, _ = registry.build("synthetic", seed=5, drift_strength=1.2)
    segs, grades, thin = demo._timeline_segments(SimpleNamespace(training_rows=None), ds.frame, 60, 30)
    assert grades is None and thin == [] and (segs >= 0).all()
    assert segs[600] != segs[299]  # 未記錄訓練產品：不排除，但換產品仍分段、歸零
    rows = list(range(0, 300)) + [300, 301, 302, 303, 304]
    segs, grades, thin = demo._timeline_segments(SimpleNamespace(training_rows=rows), ds.frame, 60, 30)
    assert grades == ["A", "B"] and thin == ["B"]
    status = demo.timeline_status({"points": [{"status": "healthy", "raw_alarm": False}], "n_alarms": 0,
                                   "thin_training_grades": ["B"], "model_grades": ["A", "B"]})
    assert "B" in status and "不足一窗" in status
    assert "未記錄訓練產品" in demo.timeline_status({"points": [], "n_alarms": 0, "model_grades": None,
                                                   "excluded_windows": []})


@pytest.mark.parametrize("window", [60, 70])
def test_home_light_equals_last_timeline_window(tmp_path, monkeypatch, window):
    """WHY（P0-9）：首頁原本是另一套規則（最後 w 列、單次超標），會和時間線、產線明細互相矛盾。
    首頁燈必須等於時間線最後一個可評分窗的持續告警；健康度也是同一窗的數值。"""
    m = _synthetic_model(tmp_path, window)
    rec = {"path": "synthetic.joblib", "dataset": "synthetic"}
    _patch_build(monkeypatch)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=None, stop_gap_minutes=30)
    last = tl["all_points"][-1]
    extra = {}
    health, alarm, status = demo._score_current(str(tmp_path), rec, 60, extra=extra, stop_gap_minutes=30)
    # 時間線點的健康度先四捨五入到 4 位、首頁到 3 位：同一窗的數值，只差顯示位數
    assert alarm == last["persisted_alarm"] and abs(health - last["health_index"]) <= 6e-4
    assert status == ("alarm" if last["persisted_alarm"] else "healthy")
    assert extra["pending"] == bool(last["raw_alarm"] and not last["persisted_alarm"])
    assert extra["evidence_time"] == last["evaluated_at"] and extra["window_start"] == last["start"]

    def tail_b(ds, gt):
        f = ds.frame.copy()
        f.loc[f.index[-100:], "grade_label"] = "B"
        ds = dataclasses.replace(ds, frame=f)
        return ds, gt
    _patch_build(monkeypatch, tail_b)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=None, stop_gap_minutes=30)
    last = tl["all_points"][-1]
    assert last["end"] <= 1400
    extra = {}
    health, alarm, _ = demo._score_current(str(tmp_path), rec, 60, extra=extra, stop_gap_minutes=30)
    assert (alarm, extra["evidence_time"]) == (last["persisted_alarm"], last["evaluated_at"])
    assert abs(health - last["health_index"]) <= 6e-4

    def nan_tail(ds, gt):
        f = ds.frame.copy()
        f.loc[f.index[(len(f) // window) * window - 1], m["x_columns"][0]] = np.nan  # 最後一個完整窗的最後一列
        ds = dataclasses.replace(ds, frame=f)
        return ds, gt
    _patch_build(monkeypatch, nan_tail)
    assert demo._score_current(str(tmp_path), rec, 60, stop_gap_minutes=30) == (None, None, "data_unavailable")


@pytest.mark.parametrize("k", [2, 3])
def test_home_fast_path_matches_full_replay_for_persistence_k(tmp_path, k):
    """WHY：首頁只評最後 1（或 1+k）窗的快速路徑，必須和整段回播（同一個 poll_once 計數）逐一相同。"""
    from health_index.adapters import registry
    from health_index.deploy.bundle import load
    from health_index.deploy.runner import run_replay
    from health_index.deploy.sources import FrameSource
    m = _synthetic_model(tmp_path)
    b = load(m["bundle_path"])
    b.config = dataclasses.replace(b.config, drift_persistence_k=k)
    ds, _ = registry.build("synthetic", seed=5, drift_strength=1.2)
    for end in (1500, 1290, 1260, 600):
        frame = ds.frame.iloc[:end].reset_index(drop=True)
        segs, _, _ = demo._timeline_segments(b, frame, 60, 30)
        full = [s for s in run_replay(b, FrameSource(frame, b.x_columns), segments=segs)
                if s.status != "not_applicable"]
        fast = demo._current_window(b, frame, 60, 30)
        assert (fast.start, fast.persisted_alarm, fast.raw_alarm, fast.health_index) == \
               (full[-1].start, full[-1].persisted_alarm, full[-1].raw_alarm, full[-1].health_index)


def _fake_line(calls, alarm_from=None):
    """計數用假模型與 3 窗資料（產品 A、每分鐘一筆）；第一欄 >= alarm_from 的窗一律超標。"""
    import pandas as pd
    from types import SimpleNamespace

    def score(x, **kw):
        calls.append(1)
        bad = alarm_from is not None and x[0, 0] >= alarm_from
        return {"alarm": bad, "health_index": .2 if bad else .9, "subscores": {}, "hard_gates": {}, "pvalues": None}
    b = SimpleNamespace(config=SimpleNamespace(drift_window=4, drift_persistence_k=2), window=4, compute_fwer=False,
                        x_columns=("a", "b"), product="A", created_at="v1", training_rows=[0, 1, 2, 3],
                        health=SimpleNamespace(score=score))
    frame = pd.DataFrame({"timestamp": pd.date_range("2026-01-01", periods=12, freq="min"), "grade_label": ["A"] * 12,
                          "a": np.arange(12, dtype=float), "b": np.zeros(12)})
    return b, frame


def test_home_light_fast_path_scores_one_window_when_quiet():
    """WHY（Rule 6）：首頁每 60 秒刷新，不能變成每次重算整段；健康的線只評 1 窗，超標的線評 1+k 窗。"""
    calls = []
    b, frame = _fake_line(calls)
    s = demo._current_window(b, frame, 4, 30)
    assert len(calls) == 1 and s.raw_alarm is False
    calls.clear()
    b, frame = _fake_line(calls, alarm_from=8)
    s = demo._current_window(b, frame, 4, 30)
    assert len(calls) == 1 + 2 and s.raw_alarm is True and s.persisted_alarm is False  # 只超標一段：待確認


def test_quality_persistence_does_not_bridge_excluded_product(tmp_path, monkeypatch):
    """WHY：拿掉 B 之後，品質（Y）持續告警最容易把 B 前、B 後的 A 接起來；換產品必須歸零。"""
    m = _synthetic_model(tmp_path)

    def shift_y(ds, gt):
        # X 不動、實際 Y 偏 +50（X→Y 關係斷）：B 前最後兩窗與 B 後第一窗每列都有化驗值，殘差必超界
        f = ds.frame.copy()
        rows = list(range(180, 300)) + list(range(600, 660))
        base = f["y_value"].interpolate().bfill()
        f.loc[rows, "y_value"] = base.loc[rows] + 50.0
        f.loc[rows, "y_timestamp"] = f.loc[rows, "timestamp"]
        ds = dataclasses.replace(ds, frame=f)
        return ds, gt
    _patch_build(monkeypatch, shift_y)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, stop_gap_minutes=30)
    pts = {p["start"]: p for p in tl["all_points"]}
    assert pts[240]["y_quality_raw"] and pts[600]["y_quality_raw"]
    assert pts[240]["y_quality_persisted"] is True and pts[600]["y_quality_persisted"] is False


def _custom(monkeypatch, frame, x_cols, golden):
    from health_index.adapters.dataframe import from_frame
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: from_frame(
        frame, x_columns=x_cols, timestamp="timestamp", grade="grade_label", golden=golden, name="custom"))


def _layout(parts, seed=0, stamps=None):
    """parts: [(產品, 列數, 偏移量)]，回傳逐列資料（每分鐘一筆；stamps 可自訂時間）。"""
    import pandas as pd
    rng = np.random.default_rng(seed)
    grades, shifts = [], []
    for g, n, s in parts:
        grades += [g] * n
        shifts += [s] * n
    n = len(grades)
    f = pd.DataFrame(rng.normal(size=(n, 4)) + np.asarray(shifts, dtype=float)[:, None],
                     columns=["p1", "p2", "p3", "p4"])
    f["timestamp"] = pd.date_range("2026-01-01", periods=n, freq="min") if stamps is None else stamps
    f["grade_label"] = grades
    return f


def test_short_reentry_segment_is_reported_unconfirmed(tmp_path, monkeypatch):
    """WHY（DoD#3 在使用者可見層）：回到 A 的段太短（不到 k 個完整窗）時結構上確認不了；
    只顯示 0 告警等於無聲漏報，必須明講「回到 A 後太短，未能確認」。同一偏移段夠長時要抓到。"""
    f = _layout([("A", 200, 0), ("B", 60, 0), ("A", 30, 6), ("B", 50, 0), ("A", 60, 6)])
    _custom(monkeypatch, f, ["p1", "p2", "p3", "p4"], (0, 200))
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", window=20)
    tl = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30)
    assert [(u["start"], u["closed"]) for u in tl["unconfirmed_segments"]] == [(260, True)]
    assert "未能確認" in demo.timeline_status(tl)
    late = [p for p in tl["all_points"] if p["start"] >= 340]
    assert late and any(p["persisted_alarm"] for p in late)


def test_timeline_warns_when_time_gaps_exclude_many_windows(tmp_path, monkeypatch):
    """WHY：停機（資料中斷 ≥ 門檻）造成大量窗不評分時，要明講，不能只顯示較少的點；
    評分當下用的停機門檻要記在結果裡（可追溯），改門檻結果就跟著改。"""
    import pandas as pd
    stamps, t = [], pd.Timestamp("2026-01-01")
    for i in range(400):
        if i > 200 and i % 30 == 0:
            t += pd.Timedelta(hours=2)  # 基準段之後每 30 列停機 2 小時
        stamps.append(t)
        t += pd.Timedelta(minutes=1)
    f = _layout([("A", 400, 0)], stamps=pd.DatetimeIndex(stamps))
    _custom(monkeypatch, f, ["p1", "p2", "p3", "p4"], (0, 200))
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", window=20)
    tl = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30)
    assert tl["n_excluded_by_reason"]["time_gap"] > 0.2 * tl["n_evaluated_windows"]
    assert tl["warnings"] and "資料中斷" in demo.timeline_status(tl)
    longer = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=180)
    assert longer["n_excluded_by_reason"]["time_gap"] == 0 and longer["stop_gap_minutes"] == 180


def test_random_dropout_does_not_silence_drift(tmp_path, monkeypatch):
    """WHY：紅隊實測舊門檻（1.5 倍取樣間隔就切段）下，掉筆 3% 時 10/10 漏報。
    掉筆（短於停機門檻）不能讓偵測無聲失效：偏移仍要抓到，掉筆次數要揭露，不算停機。"""
    m = _synthetic_model(tmp_path)

    def dropout(ds, gt):
        # 期望值未變（P1-6 A2）：亂數改在每次讀資料時重設——測試要再讀一次同一份資料取真值分組（truth_label），
        # 原本共用一個 rng 時第二次讀到的是另一組掉筆。第一次讀到的掉筆與原本相同（同一個種子、同一個呼叫序）。
        rng = np.random.default_rng(11)
        f = ds.frame
        drop = rng.choice(np.arange(300, len(f)), size=int(0.03 * len(f)), replace=False)  # 基準段之後整段隨機掉 3%
        keep = np.setdiff1d(np.arange(len(f)), drop)
        ds = dataclasses.replace(ds, frame=f.iloc[keep].reset_index(drop=True))
        segs = [dataclasses.replace(sg, start=int(np.searchsorted(keep, sg.start)), end=int(np.searchsorted(keep, sg.end)))
                for sg in gt.segments]
        return ds, dataclasses.replace(gt, golden_mask=np.asarray(gt.golden_mask)[keep],
                                       drift_mask=np.asarray(gt.drift_mask)[keep], segments=segs)
    _patch_build(monkeypatch, dropout)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, stop_gap_minutes=30)
    ds, gt = registry.build("synthetic")  # 同一個（掉筆後的）資料取真值分組
    assert sum(p["persisted_alarm"] for p in tl["all_points"]
               if truth_label(gt, ds.frame, p["start"], p["end"]) == "drift") >= 1
    assert tl["n_short_gaps"] > 0 and tl["n_excluded_by_reason"]["time_gap"] == 0
    assert "掉筆" in demo.timeline_status(tl)


def test_hourly_data_below_stop_gap_is_not_reported_as_shutdown(tmp_path, monkeypatch):
    """WHY（驗證者 8142 回報：ccpp 修正前評 398 窗，修正後 0 窗、狀態列寫「因資料中斷（停機） 398 段未評分」）：
    每小時一筆的資料在預設 30 分鐘門檻下，依使用者裁決 1 的規則全部被當成停機。規則不改，但原因必須講對：
    時間線、狀態列與首頁都要說「停機門檻不大於這份資料的取樣間隔」，不能說成停機；調高門檻後可以評分。"""
    import os
    import pandas as pd
    f = _layout([("A", 240, 0)], stamps=pd.date_range("2026-01-01", periods=240, freq="h"))
    _custom(monkeypatch, f, ["p1", "p2", "p3", "p4"], (0, 120))
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", window=20)
    tl = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30)
    assert tl["n_evaluated_windows"] == 0  # 規則不變：一窗都評不了
    assert tl["n_excluded_by_reason"]["time_gap"] == 0
    assert tl["n_excluded_by_reason"]["stop_gap_not_above_sampling"] == 12
    status = demo.timeline_status(tl)
    assert "因資料中斷（停機）" not in status
    assert "停機門檻（30 分鐘）不大於這份資料的取樣間隔（60 分鐘）" in status
    assert tl["stop_gap_conflict"]["sample_seconds"] == 3600
    extra: dict = {}
    rec = {"path": os.path.basename(m["bundle_path"]), "dataset": "custom"}
    assert demo._score_current(str(tmp_path), rec, 60, extra=extra, stop_gap_minutes=30)[2] == "data_unavailable"
    # 期望值改變（P1-0 設計 §4.4／T25）：首頁「建議下一步」窄欄改用短版訊息（≤ 90 字），句型由「不大於這份資料的
    # 取樣間隔」改成「不大於取樣間隔 60 分鐘…（不是停機）」並附建議值（4 倍＝240 分鐘，只建議）。要守的意思不變：
    # 原因講對（門檻不大於取樣間隔），且明說不是停機。
    reason = extra["unavailable_reason"]
    assert "不大於取樣間隔 60 分鐘" in reason and "不是停機" in reason and "建議 240 分鐘" in reason
    assert extra["stop_gap_conflict"] == {"sample_seconds": 3600, "suggest": 240}
    ok = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=90)
    assert ok["n_evaluated_windows"] == 12 and ok["stop_gap_conflict"] is None
    assert "不大於" not in demo.timeline_status(ok)


def test_timeline_export_uses_policy_stop_gap_and_records_it(tmp_path, monkeypatch):
    """WHY（驗證者 8142 第 2 輪回報）：匯出時間線 CSV 原本固定用預設 30 分鐘，人員把停機門檻改成 10 分鐘後，
    畫面已判為停機、不評分的窗在匯出檔裡卻被評了分，證據與畫面不一致，CSV 也看不出用了哪個門檻。
    使用者裁決 3／4：全系統同一個設定值，評分當下的門檻要記在結果裡。所以匯出的窗集合必須等於畫面時間線，
    且每列帶上評分當下的停機門檻；設定檔壞掉時明講、不匯出（不能默默退回預設值）。"""
    import io
    import pandas as pd
    from dash import no_update
    from frontend import demo_app
    from health_index.deploy import policy
    stamps, t = [], pd.Timestamp("2026-01-01")
    for i in range(400):
        if i > 200 and i % 30 == 0:
            t += pd.Timedelta(minutes=20)  # 基準段之後每 30 列中斷 20 分鐘：預設 30 分鐘門檻下只是掉筆，10 分鐘門檻下是停機
        stamps.append(t)
        t += pd.Timedelta(minutes=1)
    f = _layout([("A", 400, 0)], stamps=pd.DatetimeIndex(stamps))
    _custom(monkeypatch, f, ["p1", "p2", "p3", "p4"], (0, 200))
    m = demo.build_and_save_model("custom", models_dir=str(tmp_path), created_at="t", window=20)
    ws = tmp_path / "ws"; ws.mkdir()
    policy.update(ws, "stop_gap_minutes", 10, by="王工程師", reason="現場停機 15 分鐘就要切段")
    monkeypatch.setattr(demo_app, "_DATA_DIR", str(ws))
    shown = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=10)  # 畫面（異常證據）同一路徑的結果
    default = demo.score_timeline(m["bundle_path"], "custom", stop_gap_minutes=30)
    assert shown["n_excluded_by_reason"]["time_gap"] > 0 and default["n_excluded_by_reason"]["time_gap"] == 0  # 本資料能分辨兩個門檻
    # 期望值改變（P1-0）：停機門檻改成每條線分開設定，bundle 指名的產線必須在登錄裡查得到才取得到「這條線」的值
    # （查不到就明講、不匯出，不猜成全系統值；見 test_line_stop_gap T16c）。這裡把產線 P 登記進登錄，
    # 它沒有本線設定 → 用全系統的 10 分鐘；要守的意思不變：匯出的窗＝畫面時間線、每列記下評分當下的門檻。
    from health_index.deploy.assets import AssetStore
    reg = str(tmp_path / "registry.json")
    # 登錄只接受內建資料源名稱；評分用的是 bundle 的 dataset（custom），登錄的 dataset 不影響本測試
    pid = AssetStore(reg).create_process(display_name="P", dataset="synthetic", at="2026-10-01T09:00:00+08:00")["id"]
    monkeypatch.setattr(demo_app, "_REGISTRY", reg)
    bundle = {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": pid}
    dl, note = demo_app._dl_timeline(1, bundle, None)
    csv = pd.read_csv(io.StringIO(dl["content"]))
    assert list(csv["start"]) == [p["start"] for p in shown["all_points"]]
    assert len(csv) < len(default["all_points"])  # 用預設門檻會多評被判為停機的窗
    assert set(csv["stop_gap_minutes"].astype(float)) == {10.0}
    assert "10" in str(note)
    (ws / policy.POLICY_FILE).write_text("{bad", encoding="utf-8")
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *a, **k: pytest.fail("must not score with unreadable policy"))
    dl, note = demo_app._dl_timeline(1, bundle, None)
    assert dl is no_update and "判斷規則設定檔無法讀取" in str(note)
