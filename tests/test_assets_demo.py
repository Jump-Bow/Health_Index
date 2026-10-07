"""增量7-B WHY 測試：registry orchestration（建製程→建模→總覽三態→更換→刪除→歷史）。

WHY：製程/模型解耦後，總覽必須能同時容納 placeholder 與已監控、且 placeholder 不污染全廠健康燈語意；
「更換模型」必須單調升版且 current 指新版；軟刪製程必須完全隱藏並關閉孤兒事件。
"""

import os

from health_index.adapters import registry
from health_index.deploy import catalog, demo
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore

_AT = "2026-06-17T10:00:00+08:00"


def _reg(tmp_path):
    return str(tmp_path / "registry.json")


def test_catalog_covers_every_registered_dataset():
    """item3：每個已註冊資料集都要有導引說明（title/blurb 非空、window>0）——否則使用者點到會無說明。"""
    for name in registry.available():
        d = catalog.describe(name)
        assert d["title"] and len(d["blurb"]) > 10 and d["default_window"] > 0, f"{name} 缺說明"


def test_dataset_preview_series_and_segments():
    """golden 選擇視覺化：preview 給降採樣偏離度時間線 + campaign 分段(含 id) + 真值建議。"""
    pv = demo.dataset_preview("synthetic", max_points=200)
    assert pv["n_rows"] > 0 and len(pv["series_x"]) == len(pv["series_v"]) and len(pv["series_x"]) <= 200
    assert pv["segments"] and all("id" in s and "start" in s for s in pv["segments"])
    assert pv["golden_suggested"] and pv["golden_suggested"][0] < pv["golden_suggested"][1]


def test_golden_arg_from_spec_forms():
    """spec → build 引數：auto/連續/勾選 三形式（勾選→正確 bool mask）。"""
    import numpy as np
    assert demo.golden_arg_from_spec("synthetic", "auto") == "auto"
    assert demo.golden_arg_from_spec("synthetic", {"range": [0, 300]}) == (0, 300)
    assert demo.golden_arg_from_spec("synthetic", [0, 300]) == (0, 300)
    mask = demo.golden_arg_from_spec("synthetic", {"segments": [0]})
    assert isinstance(mask, np.ndarray) and mask.dtype == bool and mask.any()


def test_resolve_golden_runs_segments_match_bounds():
    """勾選 campaign → runs 對齊該段邊界；auto → 非空（變點切段）。"""
    pv = demo.dataset_preview("synthetic")
    seg0 = pv["segments"][0]
    r = demo.resolve_golden_runs("synthetic", {"segments": [seg0["id"]]})
    assert r["runs"] and r["runs"][0] == [seg0["start"], seg0["end"]] and r["n_selected"] > 0
    assert demo.resolve_golden_runs("synthetic", "auto")["n_selected"] > 0


def test_build_model_accepts_segments_and_auto_spec(tmp_path):
    """更換模型可用勾選/自動 golden（接出 mask/auto）——建模成功且登錄版本。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    pv = demo.dataset_preview("synthetic")
    seg0 = pv["segments"][0]
    r = demo.build_model_for_process(reg, md, p["id"], golden={"segments": [seg0["id"]]}, window=60, at=_AT)
    assert r["saved"] is True and r["model"]["version"] == 1


def test_subset_low_recall_warns_not_blocks(tmp_path):
    """增量9（Rule 7）：監控子集丟掉帶訊號參數 → recall 低但 FPR 合格 → **允許上線 + 警告**，非硬擋。

    WHY：FPR 過高＝誤報→操作員警報疲勞→危險，硬擋；recall 低＝漏抓部分 drift，是使用者「少監控幾個參數」
    的知情靈敏度取捨，警告不擋。兩準則風險不同、不平均成一個硬閘（Rule 7）。

    期望值改變（2026-10 第三步 3b，D1 規則）：synthetic 資料前後不相依、每段計算快，D1 依規則會**開**加強檢查；
    加強檢查（比對儀表之間的關係）在丟掉 x08/x09 的 8 參數子集上仍抓得到這段隱性偏移，所以預設設定下 recall 不再低。
    這正是加強檢查存在的理由（下面先斷言它）。本測試要守的是「recall 低時只警告、不擋存檔」，因此另用一份把
    計算上限設成極小值的設定快照，讓 D1 依規則關掉加強檢查（iid_slow），重現原本「子集模型抓不到」的情境。
    """
    from health_index.deploy import policy
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="子集線", dataset="synthetic", at=_AT)
    feats = [f"x0{i}" for i in range(8)]  # 丟 x08/x09（synthetic drift 訊號所在）→ 只靠一般檢查時 recall 掉、FPR 仍 0
    on = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT, features=feats)
    assert on["acceptance"]["fwer_rule"]["enabled"] is True and on["acceptance"]["recall_ok"] is True
    snap = policy.snapshot(None, at=_AT)
    snap["values"]["fwer_max_seconds_per_window"] = 1e-9  # 只為重現「加強檢查沒開」：D1 依計算上限關閉
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT, features=feats,
                                     policy=snap)
    assert r["acceptance"]["fwer_rule"]["enabled"] is False
    assert r["saved"] is True                       # FPR 合格 → 仍存檔（非硬擋）
    assert r["acceptance"]["fpr_ok"] is True and r["acceptance"]["recall_ok"] is False  # recall 低 → 前端警告
    from health_index.deploy.bundle import load
    assert list(load(os.path.join(md, r["model"]["path"])).x_columns) == feats  # 子集確實落地


def test_create_build_overview_healthy(tmp_path):
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="蒸餾A", dataset="synthetic", at=_AT, area="常壓")
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    assert r["saved"] is True and r["model"]["version"] == 1
    assert os.path.exists(os.path.join(md, f"{p['id']}__v1.joblib"))  # 版本化 bundle 落地
    ov = demo.assets_overview(reg, md, window=60)
    a = next(x for x in ov["assets"] if x["process_id"] == p["id"])
    assert a["status"] in ("healthy", "alarm") and a["version"] == 1
    assert ov["configured"] is True and any(ar["area"] == "常壓" for ar in ov["areas"])


def test_placeholder_not_in_green_red_denominator(tmp_path):
    """placeholder（待建模）不進綠紅分母——不污染全廠健康語意（紅隊一致）。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    demo.create_process(reg, display_name="待建A", dataset="synthetic", at=_AT)
    ov = demo.assets_overview(reg, md, window=60)
    a = ov["assets"][0]
    assert a["status"] == "placeholder" and a["version"] is None
    assert ov["n_placeholder"] == 1 and ov["n_monitored"] == 0 and ov["plant_status"] == "empty"


def test_swap_model_bumps_version_and_current(tmp_path):
    """更換模型＝重建基準：version 單調+1、current 指新版、舊版成歷史版本。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    r2 = demo.build_model_for_process(reg, md, p["id"], golden=(0, 250), window=60, at=_AT)
    assert r2["saved"] and r2["model"]["version"] == 2
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] == r2["model"]["id"]


def test_delete_process_hidden_and_closes_orphan(tmp_path):
    """軟刪製程：總覽完全隱藏 + 孤兒 active 事件強制關閉（解 KPI 虛報）。"""
    reg, md, inc = _reg(tmp_path), str(tmp_path), str(tmp_path / "inc.json")
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    IncidentStore(inc).open_incident(product=p["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x1")
    demo.delete_process(reg, p["id"], reason="停用", at=_AT, incidents_path=inc)
    ov = demo.assets_overview(reg, md, incidents_path=inc, window=60)
    assert all(a["process_id"] != p["id"] for a in ov["assets"])  # 完全隱藏
    assert IncidentStore(inc).stats()["active"] == 0              # 孤兒已關


def test_model_history_merges_versions_acceptance_incidents(tmp_path):
    """歷史頁：版本清單(含 acceptance 快照) + audit log + 服役期 incidents（紅隊 RT-3）。"""
    reg, md, inc = _reg(tmp_path), str(tmp_path), str(tmp_path / "inc.json")
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    IncidentStore(inc).open_incident(product=p["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x1")
    h = demo.model_history(reg, p["id"], incidents_path=inc)
    assert len(h["models"]) == 1 and h["models"][0].get("acceptance") is not None
    assert any(a["action"] == "build_model" for a in h["audit"]) and len(h["incidents"]) == 1


# ---------------- 2026-10 第三步 3a：驗收口徑與擋下原因 ----------------

def _ui(monkeypatch, tmp_path):
    from frontend import demo_app as ui
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir(); data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    return ui


def test_no_measurable_window_names_the_real_reason(tmp_path, monkeypatch):
    """T5-7a WHY（報告 t8）：基準段後半不足一段、又沒有段外對照資料時，舊畫面說「這段基準資料波動太大」，
    還引導改走自動選段——兩者都不是真正原因。擋下時要說「不足一段」與做得到的補救（選更長的段），
    不能再出現「波動太大」與「自動建議平穩候選段」。"""
    import numpy as np
    import pandas as pd
    from health_index.adapters.dataframe import from_frame
    from health_index.deploy import activation
    rng = np.random.default_rng(3)
    f = pd.DataFrame(rng.normal(size=(400, 4)), columns=["p1", "p2", "p3", "p4"])
    f["timestamp"] = pd.date_range("2026-01-01", periods=400, freq="min"); f["grade_label"] = "A"
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: from_frame(
        f, x_columns=["p1", "p2", "p3", "p4"], timestamp="timestamp", grade="grade_label", golden=(0, 110)))
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="短基準線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 110), window=60, at=_AT)
    acc = r["acceptance"]
    assert r["saved"] is False and r["block_reason"] == "fpr_unmeasured"
    blockers = activation.activation_blockers(acc, {"min_windows": 0, "alarm_count": 2})
    first = next(b for b in blockers if b["code"] == "fpr_unmeasured")
    assert "不足一段" in first["reason"] and "120" in first["remedy"]
    ui = _ui(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "短基準線2", "synthetic", {"range": [0, 110]}, [0, 110], 60, [], [])
    text = str(out[1])
    assert out[0] is None and "不足一段" in text
    assert "波動太大" not in text and "自動建議平穩候選段" not in text


def test_inside_unmeasured_but_outside_measured_is_one_truth(tmp_path):
    """T5-7b WHY（統計紅隊 M1）：段內 0 時段、段外量得到而且 0 次誤報時，關卡（blockers）與驗收紀錄（fpr_ok）
    若各算各的，就會一個說可以、一個說不行。只能有一個真相：fpr_ok 由 activation_blockers 推導；
    畫面寫明段內「未量測」、只用段外判斷。"""
    from frontend import workbench as wb
    from health_index.deploy import activation
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    acc = demo.build_model_for_process(reg, md, p["id"], golden=(0, 110), window=60, at=_AT)["acceptance"]
    assert acc["groups"]["inside"]["windows"] == 0 and acc["groups"]["outside"]["windows"] == 8
    criteria = {"min_windows": 0, "alarm_count": 2}
    fpr_codes = [b["code"] for b in activation.activation_blockers(acc, criteria) if b["code"].startswith("fpr_")]
    assert fpr_codes == [] and acc["fpr_ok"] is True
    assert "基準段後半未量測" in str(wb.acceptance_card(acc, criteria))


def test_save_gate_unchanged_until_3c(tmp_path):
    """T5-17 WHY：3a 只換驗收口徑，存檔關卡仍用舊鍵（段內單次誤報 ≤ 5%）；每批綠燈 commit 都不能讓示範流程倒退
    （tep_tp 自動選段仍能建出現役模型）。但驗收紀錄已經是新口徑：段外持續告警的擋下原因要在裡面，
    建模當下的判斷規則快照也要隨紀錄保存（事後可追溯）。3c 起改成存成待啟用版本，屆時改這條的期望。"""
    from health_index.deploy import activation, policy
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="保時序", dataset="tep_tp", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden="auto", window=60, at=_AT)
    assert r["saved"] is True
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] == r["model"]["id"]
    acc = r["model"]["acceptance"]
    assert acc["schema"] == 2 and "fpr_high_outside" in [
        b["code"] for b in activation.activation_blockers(acc, {"min_windows": 0, "alarm_count": 2})]
    assert set(acc["policy"]["values"]) == set(policy.SETTINGS)


def test_corrupt_policy_blocks_building_instead_of_defaulting(tmp_path, monkeypatch):
    """WHY（設計 §2.4）：建模時要把判斷規則快照存進驗收紀錄；設定檔損壞時若改用預設值硬建，等於無聲改了規則。"""
    from health_index.deploy import policy
    ui = _ui(monkeypatch, tmp_path)
    (tmp_path / "workspace" / policy.POLICY_FILE).write_text("{bad", encoding="utf-8")
    out = ui._build(1, {"mode": "new"}, "壞設定線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])
    assert out[0] is None and "判斷規則設定檔無法讀取" in str(out[1])
    assert not list((tmp_path / "models").glob("*.joblib"))


def test_save_gate_blocks_on_inside_single_rate_with_real_reason(tmp_path):
    """T5-16／T5-17 姊妹 WHY：3a 的存檔關卡靠舊鍵 holdout_golden_fpr（段內單次超標率）決定擋不擋。
    tep 預設段段內 0 次誤報，「0 == 0」測不出這個鍵是否仍是段內單次率、也走不到 block_reason "fpr"。
    tep_tp 選 [0,3000) 時段內後半 25 段有 3 段單次超標（12%）：舊鍵必須等於 single/scored、存檔被擋、
    不成為現役，而且訊息寫真正原因（段內超標幾段、超過 5%），不是「波動太大」，也不引導改走自動選段。
    若舊鍵被改成段外／持續口徑，或新路徑把段內誤報算成 0（永遠不擋），這條必須失敗（Rule 9）。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="段內誤報線", dataset="tep_tp", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 3000), window=60, at=_AT)
    acc = r["acceptance"]
    inside = acc["groups"]["inside"]
    assert (inside["single"], inside["scored"]) == (3, 25)
    assert acc["holdout_golden_fpr"] == round(inside["single"] / inside["scored"], 4) == 0.12
    assert r["saved"] is False and r["block_reason"] == "fpr"
    text = r["block_message"]["reason"] + r["block_message"]["remedy"]
    assert "25 段中有 3 段超標" in text and "12%" in text and "超過 5%" in text
    assert "波動太大" not in text and "自動建議" not in text
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] is None
    assert not list(tmp_path.glob("*.joblib"))


def test_holdout_inside_known_drift_names_contamination_not_length(tmp_path):
    """驗證者回報 WHY：所選基準段的後半整段落在已知偏移裡時（tep 選 [1400,1700)，偏移從 1500 起），後半 150 筆
    全部被排除出驗收，段內 0 筆。舊訊息說「後半只有 0 筆、請選更長的段」——原因錯（不是太短），補救也錯
    （選更長只會混進更多偏移）。真正原因是「所選基準段混到已知偏移」，補救是改選不含已知偏移、同一產品的正常期間。
    啟用關卡（主要群組是段內時）的文字也要同一個說法。"""
    import copy

    from health_index.deploy import activation
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="混到偏移線", dataset="tep", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(1400, 1700), window=60, at=_AT)
    acc = r["acceptance"]
    assert r["saved"] is False and r["block_reason"] == "fpr_unmeasured"
    assert acc["groups"]["inside"]["rows"] == 0 and acc["selection_contamination"]["drift_rows"] == 200
    msg = r["block_message"]
    assert "已知偏移" in msg["reason"] and "150 筆中有 150 筆" in msg["reason"]
    assert "不含已知偏移" in msg["remedy"] and "請選更長" not in msg["remedy"]

    acc2 = copy.deepcopy(acc)  # 段外沒有可判定時段 → 主要群組退回段內，啟用關卡也要說同一個真正原因
    acc2["primary_group"] = "inside"
    acc2["groups"]["outside"].update(windows=0, scored=0, eligible=0, single=0, persistent=0, events=0)
    first = next(b for b in activation.activation_blockers(acc2, {"min_windows": 0, "alarm_count": 2})
                 if b["code"] == "fpr_unmeasured")
    assert "已知偏移" in first["reason"] and "不含已知偏移" in first["remedy"] and "請選更長" not in first["remedy"]
    assert not list(tmp_path.glob("*.joblib"))


def test_holdout_inside_other_product_names_contamination_not_length(tmp_path):
    """驗證者回報 WHY：所選基準段的後半落在其他產品（tep_tp 選 [2700,3300)，產品 B 從 3000 起）時，後半 300 筆
    全部被排除出驗收。若訊息只說「後半不足、請選更長」，工程師會越選越長、混進更多 B；真正原因是混到其他產品，
    補救是改選同一產品的正常期間。這條鎖住「其他產品」那一半的排除說明（已知偏移那一半由上一條鎖住）。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="混到其他產品線", dataset="tep_tp", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(2700, 3300), window=60, at=_AT)
    msg = r["block_message"]
    assert r["saved"] is False
    assert "其他產品" in msg["reason"] and "300 筆中有 300 筆" in msg["reason"]
    assert "同一產品" in msg["remedy"] and "請選更長" not in msg["remedy"]
    assert not list(tmp_path.glob("*.joblib"))


def test_auto_long_extends_earliest_clean_run_within_product():
    """T7-8 WHY（使用者裁決：保留「穩定優先」、另加「長度優先」，兩者都讓使用者選）：長度優先用同一組變點與同一套
    乾淨準則，把最早的相鄰、同產品、各自平穩的區段接起來，盡量讓加強檢查能開；但不能跨到其他產品（會把 B 當成
    A 的正常），也不能改變既有預設（穩定優先逐位不變）。tep_tp：穩定優先 [510,1245)、長度優先 [0,3000)
    （在 3000 被產品 B 切斷）；synthetic 兩者都是 [0,300)。"""
    import numpy as np
    from health_index.adapters.dataframe import _auto_select_golden
    from health_index.interface import GRADE_LABEL
    assert demo.resolve_golden_runs("tep_tp", "auto")["runs"] == [[510, 1245]]
    assert demo.resolve_golden_runs("tep_tp", "auto_long")["runs"] == [[0, 3000]]
    ds, gt = registry.build("tep_tp")
    mask = demo.golden_arg_from_spec("tep_tp", "auto_long")
    assert isinstance(mask, np.ndarray) and set(ds.frame.loc[mask, GRADE_LABEL]) == {"A"}
    X = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)
    assert np.array_equal(_auto_select_golden(X), _auto_select_golden(X, prefer="stable"))
    for name in ("synthetic",):
        assert demo.resolve_golden_runs(name, "auto")["runs"] == [[0, 300]]
        assert demo.resolve_golden_runs(name, "auto_long")["runs"] == [[0, 300]]
    # 不跨產品：把 tep_tp 第 1300 列起的產品標籤改成 B（變點不變），長度優先就只能延伸到 1300
    labels = ds.frame[GRADE_LABEL].to_numpy().copy()
    labels[1300:3000] = "B"
    m = _auto_select_golden(X, prefer="long", labels=labels)
    runs = np.flatnonzero(np.diff(np.r_[0, m.astype(int), 0]))
    assert runs.tolist() == [0, 1300]
