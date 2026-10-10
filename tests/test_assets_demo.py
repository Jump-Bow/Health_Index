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


def _activate(tmp_path, reg, md, model_id, *, by="王工程師"):
    """3c 起建模只存成待啟用版本；需要現役模型的測試，照使用者的實際流程再按一次「啟用為現役」。"""
    data = tmp_path / "ws"
    data.mkdir(exist_ok=True)
    return demo.activate_model_for_process(reg, md, str(data), model_id, by=by, at=_AT)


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


def test_subset_low_recall_saves_pending_but_cannot_activate(tmp_path):
    """增量9 → 2026-10 第三步 3c：監控子集丟掉帶訊號參數 → recall 低但 FPR 合格 → **存成待啟用、不能設為現役**。

    期望值改變（3c，使用者裁決 D2）：原本「recall 低只警告、允許上線」（舊名 test_subset_low_recall_warns_not_blocks）。
    使用者裁決 D2：證據不足（抓不到已知偏移）的模型**可存成候選，但不能設為現役**。所以 recall 低時仍存檔
    （存檔不再是硬閘），但啟用關卡要擋（drift_low），首頁不會用它；若這條仍斷言「允許上線」，就是違反 D2。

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
    assert r["saved"] is True and r["pending"] is True  # 存成待啟用（存檔不是硬閘）
    assert r["acceptance"]["fpr_ok"] is True and r["acceptance"]["recall_ok"] is False
    assert r["activation"]["allowed"] is False and "drift_low" in [b["code"] for b in r["activation"]["blockers"]]
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] is None  # D2：不能設為現役
    from health_index.deploy.bundle import load
    assert list(load(os.path.join(md, r["model"]["path"])).x_columns) == feats  # 子集確實落地


def test_create_build_overview_healthy(tmp_path):
    """期望值改變（3c，D2 建模與啟用分開）：原本建模後首頁立刻是 healthy/alarm v1；現在建模只存成待啟用版本，
    首頁維持 placeholder 並標出待啟用 v1（不得把沒啟用的模型當現役評分），按「啟用為現役」之後才有燈號。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="蒸餾A", dataset="synthetic", at=_AT, area="常壓")
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    assert r["saved"] is True and r["model"]["version"] == 1
    assert os.path.exists(os.path.join(md, f"{p['id']}__v1.joblib"))  # 版本化 bundle 落地
    a = demo.assets_overview(reg, md, window=60)["assets"][0]
    assert a["status"] == "placeholder" and a["version"] is None and a["pending_version"]["version"] == 1
    _activate(tmp_path, reg, md, r["model"]["id"])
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
    """更換模型＝重建基準：version 單調+1、舊版成歷史版本。

    期望值改變（3c，D2）：原本第二次建模後 current 立刻指 v2；現在 v2 是待啟用版本，首頁仍用 v1，
    啟用 v2 之後 current 才指 v2（現役只因明確的啟用動作改變）。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    r1 = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    _activate(tmp_path, reg, md, r1["model"]["id"])
    r2 = demo.build_model_for_process(reg, md, p["id"], golden=(0, 250), window=60, at=_AT)
    assert r2["saved"] and r2["model"]["version"] == 2
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] == r1["model"]["id"]
    _activate(tmp_path, reg, md, r2["model"]["id"])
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
    """歷史頁：版本清單(含 acceptance 快照) + audit log + 服役期 incidents（紅隊 RT-3）。

    期望值改變（3c，D2）：建模的稽核動作由 build_model 改成 build_pending（建模不再隱含啟用），
    啟用另留 activate_model（誰、何時、依什麼條件）；兩步都要在稽核看得到。"""
    reg, md, inc = _reg(tmp_path), str(tmp_path), str(tmp_path / "inc.json")
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    IncidentStore(inc).open_incident(product=p["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x1")
    h = demo.model_history(reg, p["id"], incidents_path=inc)
    assert len(h["models"]) == 1 and h["models"][0].get("acceptance") is not None
    assert any(a["action"] == "build_pending" for a in h["audit"]) and len(h["incidents"]) == 1
    _activate(tmp_path, reg, md, r["model"]["id"])
    h = demo.model_history(reg, p["id"], incidents_path=inc)
    assert any(a["action"] == "activate_model" and a["actor"] == "王工程師" for a in h["audit"])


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
    # 期望值改變（3c，D2）：量不到誤報不再擋存檔，而是存成待啟用、啟用關卡擋下（證據不足可存成候選、不能設為現役）
    assert r["saved"] is True and r["pending"] is True and r["activation"]["allowed"] is False
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] is None
    blockers = activation.activation_blockers(acc, {"min_windows": 0, "alarm_count": 2})
    first = next(b for b in blockers if b["code"] == "fpr_unmeasured")
    assert "不足一段" in first["reason"] and "120" in first["remedy"]
    ui = _ui(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "短基準線2", "synthetic", {"range": [0, 110]}, [0, 110], 60, [], [])
    text = str(out[1]) + str(ui._wizard_activation(out[3], 0, 0, None))
    assert "已存成待啟用版本" in text and "不足一段" in text
    assert "波動太大" not in text and "自動建議平穩候選段" not in text


def test_inside_unmeasured_but_outside_measured_is_one_truth(tmp_path):
    """T5-7b WHY（統計紅隊 M1）：段內 0 時段、段外量得到而且 0 次誤報時，關卡（blockers）與驗收紀錄（fpr_ok）
    若各算各的，就會一個說可以、一個說不行。只能有一個真相：fpr_ok 由 activation_blockers 推導；
    畫面寫明段內「未量測」、只用段外判斷。

    期望值改變（2026-10 第三步 3e）：synthetic (0,110) 的段外有 6 段可判定，精靈預設改用整段建模（段內不適用，
    不再有「段內 0 時段」）。這條要守的「一個真相」仍適用於前後各半，所以改用私有參數 ``_fit_mode="half"`` 建同一個
    情境；整段建模的版本由 tests/test_fit_plan.py（T3e-2、T3e-5）守。"""
    from frontend import workbench as wb
    from health_index.deploy import activation, policy
    from health_index.deploy.acceptance import acceptance_from_dataset
    acc = demo._acceptance_dict(acceptance_from_dataset("synthetic", golden=(0, 110), window=60,
                                                        policy=policy.snapshot(None), _fit_mode="half"))
    assert acc["fit_plan"]["reason_code"] == "forced_half" and acc["primary_group"] == "outside"
    assert acc["groups"]["inside"]["windows"] == 0 and acc["groups"]["outside"]["windows"] == 8
    criteria = {"min_windows": 0, "alarm_count": 2}
    fpr_codes = [b["code"] for b in activation.activation_blockers(acc, criteria) if b["code"].startswith("fpr_")]
    assert fpr_codes == [] and acc["fpr_ok"] is True
    assert "基準段後半未量測" in str(wb.acceptance_card(acc, criteria))


def test_build_never_activates_and_reports_blockers(tmp_path):
    """T6-5 WHY（D2 主線；取代 3a 的 test_save_gate_unchanged_until_3c，期望值改變）：3a／3b 期間存檔關卡仍用舊鍵，
    tep_tp 自動選段建模後直接成為現役，驗收卡卻寫「不符合啟用條件」。3c 起建模一律只存成待啟用版本：tep_tp
    穩定優先存檔、新製程沒有現役，回傳的啟用判定（依目前設定）含段外有證據超標（fpr_high_outside）；判斷規則
    快照仍隨紀錄保存。可以啟用的版本（synthetic (0,300)）也不會自動成為現役，要按啟用才會。"""
    from health_index.deploy import policy
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="保時序", dataset="tep_tp", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden="auto", window=60, at=_AT)
    assert r["saved"] is True and r["pending"] is True and r["model"]["pending_activation"] is True
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] is None
    assert r["activation"]["allowed"] is False
    assert [b["code"] for b in r["activation"]["blockers"]] == ["fpr_high_outside"]
    acc = r["model"]["acceptance"]
    assert acc["schema"] == 2 and set(acc["policy"]["values"]) == set(policy.SETTINGS)
    q = demo.create_process(reg, display_name="合成", dataset="synthetic", at=_AT)
    ok = demo.build_model_for_process(reg, md, q["id"], golden=(0, 300), window=60, at=_AT)
    # 期望值改變（P1-M4b，使用者裁決 Q-M1 (b)）：describe 多回 unverified（是否為「啟用為現役（效能未驗證）」）。
    # 有標準答案、全部通過的模型必須是 False——一般啟用不得被標成效能未驗證。
    assert ok["activation"] == {"allowed": True, "unverified": False, "blockers": [], "data_limited_note": None}
    assert AssetStore(reg).get_process(q["id"])["current_model_id"] is None
    _activate(tmp_path, reg, md, ok["model"]["id"])
    assert AssetStore(reg).get_process(q["id"])["current_model_id"] == ok["model"]["id"]


def test_corrupt_policy_blocks_building_instead_of_defaulting(tmp_path, monkeypatch):
    """WHY（設計 §2.4）：建模時要把判斷規則快照存進驗收紀錄；設定檔損壞時若改用預設值硬建，等於無聲改了規則。"""
    from health_index.deploy import policy
    ui = _ui(monkeypatch, tmp_path)
    (tmp_path / "workspace" / policy.POLICY_FILE).write_text("{bad", encoding="utf-8")
    out = ui._build(1, {"mode": "new"}, "壞設定線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])
    assert out[0] is None and "判斷規則設定檔無法讀取" in str(out[1])
    assert not list((tmp_path / "models").glob("*.joblib"))


def test_inside_single_rate_keeps_meaning_and_gate_follows_ruling_c(tmp_path):
    """T5-16 姊妹 WHY：tep_tp 選 [0,3000) 時段內後半 25 段有 3 段單次超標（12%）。舊鍵 holdout_golden_fpr 必須仍是
    段內單次率（single/scored），否則沒經過新畫面的讀取端會無聲混用口徑。

    期望值改變（3c；原名 test_save_gate_blocks_on_inside_single_rate_with_real_reason）：3a 的存檔關卡靠這個舊鍵擋
    存檔；3c 起存檔不再是關卡（D2：存成待啟用），啟用關卡依使用者裁決 Q1 (c) 只在「95% 下限 > 5%」才算誤報超標。
    段內持續 2/24 的下限約 1.5%，不是超標證據，所以不列 fpr_high_inside；這個版本被擋的真正原因是抓不到已知偏移
    （drift_low，前後各半切分的已知缺口）。若關卡退回「點估計 > 5%」或把段內誤報算成 0，這條都會失敗（Rule 9）。

    期望值改變（2026-10 第三步 3e，使用者裁決 Q1 (e)）：tep_tp (0,3000) 的段外有 4 段可判定，精靈預設改用整段建模，
    補上的正是這個「前後各半切分的已知缺口」（偏移 0/5 → 5/5，可以啟用；由 tests/test_fit_plan.py T3e-2 與
    test_demo_datasets_follow_user_ruling 守）。段內單次率的原意與 (c) 關卡的判斷仍要守，改用私有參數
    ``_fit_mode="half"`` 建同一個前後各半的情境，啟用關卡直接呼叫 activation（與登錄層同一個真相）。"""
    from health_index.deploy import activation, policy
    from health_index.deploy.acceptance import acceptance_from_dataset
    acc = demo._acceptance_dict(acceptance_from_dataset("tep_tp", golden=(0, 3000), window=60,
                                                        policy=policy.snapshot(None), _fit_mode="half"))
    inside = acc["groups"]["inside"]
    assert (inside["single"], inside["scored"]) == (3, 25) and (inside["persistent"], inside["eligible"]) == (2, 24)
    assert acc["holdout_golden_fpr"] == round(inside["single"] / inside["scored"], 4) == 0.12
    blockers = activation.activation_blockers(acc, {"min_windows": 0, "alarm_count": 2})
    assert [b["code"] for b in blockers] == ["drift_low"]
    text = "".join(b["reason"] + b["remedy"] for b in blockers)
    assert "波動太大" not in text and "自動建議" not in text and "長度優先" not in text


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
    # 期望值改變（3c，D2）：不再擋存檔（原本 saved False＋block_message），改存成待啟用、由啟用關卡擋；
    # 段外可量（主要群組是段外），所以原因是段外誤報有證據超標，補救要點出「所選基準段含已知偏移」，
    # 不能標成資料限制（不得寫「不是操作錯誤」），也不能叫人把段選長。
    assert r["saved"] is True and r["pending"] is True
    assert acc["groups"]["inside"]["rows"] == 0 and acc["selection_contamination"]["drift_rows"] == 200
    assert "150 筆中有 150 筆" in activation.holdout_exclusion(acc)["head"]
    msg = next(b for b in r["activation"]["blockers"] if b["code"] == "fpr_high_outside")
    assert "已知偏移 200 列" in msg["remedy"] and "不含已知偏移" in msg["remedy"] and "請選更長" not in msg["remedy"]
    assert r["activation"]["data_limited_note"] is None

    acc2 = copy.deepcopy(acc)  # 段外沒有可判定時段 → 主要群組退回段內，啟用關卡也要說同一個真正原因
    acc2["primary_group"] = "inside"
    acc2["groups"]["outside"].update(windows=0, scored=0, eligible=0, single=0, persistent=0, events=0)
    first = next(b for b in activation.activation_blockers(acc2, {"min_windows": 0, "alarm_count": 2})
                 if b["code"] == "fpr_unmeasured")
    assert "已知偏移" in first["reason"] and "不含已知偏移" in first["remedy"] and "請選更長" not in first["remedy"]


def test_holdout_inside_other_product_names_contamination_not_length(tmp_path):
    """驗證者回報 WHY：所選基準段的後半落在其他產品（tep_tp 選 [2700,3300)，產品 B 從 3000 起）時，後半 300 筆
    全部被排除出驗收。若訊息只說「後半不足、請選更長」，工程師會越選越長、混進更多 B；真正原因是混到其他產品，
    補救是改選同一產品的正常期間。這條鎖住「其他產品」那一半的排除說明（已知偏移那一半由上一條鎖住）。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="混到其他產品線", dataset="tep_tp", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(2700, 3300), window=60, at=_AT)
    # 期望值改變（3c，D2）：不再擋存檔，改存成待啟用；擋下原因由啟用關卡給（段外可量 → fpr_high_outside），
    # 補救同樣要點出混到其他產品、改選同一產品的期間，不叫人選更長。
    from health_index.deploy import activation
    assert r["saved"] is True and r["pending"] is True
    assert "300 筆中有 300 筆" in activation.holdout_exclusion(r["acceptance"])["head"]
    msg = next(b for b in r["activation"]["blockers"] if b["code"] == "fpr_high_outside")
    assert "其他產品 300 列" in msg["remedy"] and "同一產品" in msg["remedy"] and "請選更長" not in msg["remedy"]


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


# ---------------- 2026-10 第三步 3c：建模與啟用分開（D2）----------------

def test_home_shows_pending_not_unbuilt_after_blocked_build(tmp_path):
    """T6-11 WHY（流程紅隊 M4）：建模被啟用關卡擋下後，首頁若仍顯示「待建模」，使用者會以為建模失敗而一再重建
    （每次都多一個版本）。要顯示「待啟用（v1）」與第一個原因；但它沒有現役模型，不能進綠紅分母、不能評分。"""
    from frontend import workbench as wb
    from health_index.deploy import policy
    reg, md, data = _reg(tmp_path), str(tmp_path), tmp_path / "ws"
    data.mkdir()
    policy.update(data, "acceptance_min_windows", 30, by="王工程師", reason="試行")
    p = demo.create_process(reg, display_name="待啟用線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT,
                                     policy=policy.snapshot(data, at=_AT, line=policy.line_ref(p)))  # P1-0：快照指明線
    assert r["activation"]["allowed"] is False
    ov = demo.assets_overview(reg, md, window=60, workspace_dir=str(data))
    a = ov["assets"][0]
    assert a["status"] == "placeholder" and a["health"] is None and a["version"] is None
    assert a["pending_version"]["version"] == 1 and a["pending_version"]["allowed"] is False
    assert "至少要 30 段" in a["pending_version"]["first_reason"]
    assert ov["n_monitored"] == 0 and ov["n_alarm"] == 0 and ov["n_placeholder"] == 1
    # 期望值改變（畫面流程定稿 G3 §4.1）：首頁表頭多了排序說明（PRIORITY_NOTE），裡面列出各組名稱「…→ 待建模 →…」；
    # 那是規則說明、不是這條線的狀態，所以和「待建模／待啟用」一樣先從比對文字中拿掉，再確認這條線沒有被標成待建模。
    text = str(wb.overview(ov)).replace(wb.PRIORITY_NOTE, "")
    assert "待啟用（v1）" in text and "至少要 30 段" in text and "待建模" not in text.replace("待建模／待啟用", "")
    assert "待建模／待啟用" in str(wb.status_summary(ov))


def test_activation_refused_on_workspace_bound_line(tmp_path, monkeypatch):
    """T6-12 WHY：綁定工作區使用版本的線，首頁看的是工作區版本；這時啟用 registry 的待啟用版本不會反映到首頁，
    使用者會以為已生效。要拒絕並指向資料管理，registry 不得改變。"""
    from health_index.deploy.replay_workspace import ReplayWorkspace
    reg, md = _reg(tmp_path), str(tmp_path)
    p = demo.create_process(reg, display_name="綁定線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    monkeypatch.setattr(ReplayWorkspace, "head", lambda self, registry_path, pid: {"revision": 1})
    before = open(reg, "rb").read()
    import pytest
    with pytest.raises(ValueError, match="資料管理"):
        _activate(tmp_path, reg, md, r["model"]["id"])
    assert open(reg, "rb").read() == before


def test_demo_datasets_follow_user_ruling(tmp_path):
    """T6-13 WHY（相容紅隊 M6）：每批單元測試都綠，仍可能讓「建模 → 啟用 → 首頁」整條示範流程斷掉。依使用者裁決 Q1
    (c)：精靈預設選段（穩定優先）下，tep 可以啟用；tep_tp 段外 39 段中 24 段持續告警（95% 下限 47%）有證據超標，
    不能啟用，而且段外樣本少（< 59 段），畫面要明講這是驗收規則對這份資料的誠實結果。

    T3e-11（併入；期望值改變，2026-10 第三步 3e，使用者裁決 Q1 (c)+(e)）：用**目前畫面走得到的路徑**檢查整條示範流程。
    精靈清單上的單一產品、單一連續選段都改用整段建模、段外驗收：tep 穩定優先仍可啟用；tep_tp 穩定優先仍不能
    （段外持續告警由 24/39 變 15/39，下限仍 > 5%）；tep_tp「勾選生產批次 → campaign 0」與「自選連續區間 (0,3000)」
    原本因前後各半抓不到隱性偏移（0/5）而被擋，3e 下偏移 5/5、可以啟用。長度優先（3b）實際算出的區間是附加情境，
    不取代前兩者（它若和推論不同，主線仍有測試守門）。"""
    reg, md = _reg(tmp_path), str(tmp_path)
    assert set(demo.available_datasets()) == {"tep", "tep_tp"}
    cases = [("tep", "auto", True), ("tep_tp", "auto", False), ("tep_tp", {"segments": [0]}, True),
             ("tep_tp", (0, 3000), True), ("tep_tp", "auto_long", True)]
    for name, spec, allowed in cases:
        p = demo.create_process(reg, display_name=f"{name} {spec}", dataset=name, at=_AT)
        r = demo.build_model_for_process(reg, md, p["id"], golden=spec, window=60, at=_AT)
        assert r["saved"] is True and r["activation"]["allowed"] is allowed, (name, spec, r["activation"])
        assert r["acceptance"]["fit_plan"]["mode"] == "full", (name, spec)
        if allowed:
            _activate(tmp_path, reg, md, r["model"]["id"])
            a = next(x for x in demo.assets_overview(reg, md, window=60)["assets"] if x["process_id"] == p["id"])
            assert a["status"] in ("healthy", "alarm") and a["version"] == 1
        else:
            assert [b["code"] for b in r["activation"]["blockers"]] == ["fpr_high_outside"]
            assert "不是操作錯誤" in r["activation"]["data_limited_note"]


def test_activation_uses_current_settings(tmp_path):
    """T6-14 WHY（流程紅隊 M2；使用者裁決：設了最少時段後，未達者不能設為現役）：最少時段數是「啟用當下」判斷。
    建模時設定是 0，之後改成 30：設定頁寫 30，關卡卻用建模當時的 0 放行，就違反裁決。改回 0 後要能啟用。"""
    import pytest
    from health_index.deploy import policy
    from health_index.deploy.assets import ActivationBlocked
    reg, md, data = _reg(tmp_path), str(tmp_path), tmp_path / "ws"
    data.mkdir()
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT,
                                     policy=policy.snapshot(data, at=_AT, line=policy.line_ref(p)))  # P1-0：快照指明線
    assert r["activation"]["allowed"] is True
    policy.update(data, "acceptance_min_windows", 30, by="王工程師", reason="試行")
    with pytest.raises(ActivationBlocked) as exc:
        demo.activate_model_for_process(reg, md, str(data), r["model"]["id"], by="王工程師", at=_AT)
    assert [b["code"] for b in exc.value.blockers] == ["fpr_unverified"] and "依目前設定" in str(exc.value)
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] is None
    policy.update(data, "acceptance_min_windows", 0, by="王工程師", reason="回復")
    rec = demo.activate_model_for_process(reg, md, str(data), r["model"]["id"], by="王工程師", at=_AT, note="核可")
    assert rec["activation_criteria"] == {"min_windows": 0, "alarm_count": 2}
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] == r["model"]["id"]


def test_activation_fails_loud_when_policy_model_file_or_storage_is_not_trustworthy(tmp_path):
    """WHY（Rule 12 fail-loud；設計 §6.2）：啟用是把模型推上首頁的唯一動作，前提有一個不可信就不能寫 registry。
    (a) 判斷規則設定檔損壞：若改用預設值，設成「最少 30 段」的關卡會默默變成 0 而放行——要拒絕並講「無法讀取」。
    (b) 模型檔被換掉（指紋重放不符）或不見：啟用後首頁會拿一個不是當初驗收的模型評分——要拋錯、不啟用。
    (c) 資料不見或被舊備份蓋回（storage 擋寫入）：此時寫 registry 會讓狀態更亂——要擋下，不寫。
    三種情況 registry 檔案一個位元組都不變；排除問題後同一個版本可以正常啟用（關卡本身沒有誤擋）。"""
    import joblib
    import pytest
    from health_index.deploy import policy, storage
    from health_index.deploy.bundle import BundleIntegrityError, load
    reg, md, data = _reg(tmp_path), str(tmp_path), tmp_path / "ws"
    data.mkdir()
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    mid, model_path = r["model"]["id"], os.path.join(md, r["model"]["path"])

    def refused(exc_type, match):
        before = open(reg, "rb").read()
        with pytest.raises(exc_type, match=match):
            demo.activate_model_for_process(reg, md, str(data), mid, by="王工程師", at=_AT)
        assert open(reg, "rb").read() == before and AssetStore(reg).get_process(p["id"])["current_model_id"] is None

    policy.update(data, "acceptance_min_windows", 30, by="王工程師", reason="試行")
    good_policy = (data / policy.POLICY_FILE).read_bytes()
    (data / policy.POLICY_FILE).write_text("{壞掉", encoding="utf-8")
    refused(ValueError, "判斷規則設定檔無法讀取")
    (data / policy.POLICY_FILE).write_bytes(good_policy)
    policy.update(data, "acceptance_min_windows", 0, by="王工程師", reason="回復")

    original = open(model_path, "rb").read()
    b = load(model_path, verify=False)
    b.fingerprint_hi = float(b.fingerprint_hi) + 0.1
    joblib.dump(b, model_path)
    refused(BundleIntegrityError, "指紋重放不符")
    os.remove(model_path)
    refused(FileNotFoundError, None)
    open(model_path, "wb").write(original)

    demo.assets_overview(reg, md, window=60, workspace_dir=str(data))  # 記下目前看到的產線
    older = open(reg, "rb").read()
    demo.create_process(reg, display_name="B", dataset="synthetic", at=_AT)
    demo.assets_overview(reg, md, window=60, workspace_dir=str(data))
    open(reg, "wb").write(older)  # 被少一條線的舊備份蓋回
    refused(storage.StorageBlocked, "少了 1 條產線")
    ctx = storage.StorageContext(models_dir=md, data_dir=str(data), registry_path=reg,
                                 incidents_path=os.path.join(md, "incidents.json"))
    assert storage.acknowledge(ctx, yes=True)[0] == 0
    rec = demo.activate_model_for_process(reg, md, str(data), mid, by="王工程師", at=_AT)
    assert AssetStore(reg).get_process(p["id"])["current_model_id"] == rec["id"] == mid
