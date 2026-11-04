"""WHY: users must see an actionable next step, never act on stale or unknown evidence."""
import pytest
from dash import html
from frontend import batch_wizard as bw, fleet
from health_index.deploy.events import IncidentStore


def test_unavailable_fleet_is_visible_and_never_green():
    view = fleet.line_cards(dict(assets=[], plant_status="data_unavailable", n_monitored=0, n_alarm=0, n_placeholder=1))
    assert "無法判斷" in str(view)
    assert "全部產線健康" not in str(view)


def test_actions_require_actor_and_disposition_before_changing_incident(tmp_path):
    from frontend.workbench import act_on_incident
    path = str(tmp_path / "events.json")
    store = IncidentStore(path)
    inc = store.open_incident(product="A", window=[0, 60], health=.2, confidence=.8, top_cause="T1")
    with pytest.raises(ValueError, match="姓名"):
        act_on_incident(path, inc.id, "ack", "")
    with pytest.raises(ValueError, match="處置"):
        act_on_incident(path, inc.id, "close", "測試工程師", note="")
    assert store.list()[0]["status"] == "open"
    act_on_incident(path, inc.id, "ack", "測試工程師")
    assert store.list()[0]["ack_by"] == "測試工程師"


def test_priority_list_keeps_pending_work_ahead_of_closed_history():
    from frontend.workbench import ordered_incidents
    events = [dict(id="old", status="closed", severity="critical"),
              dict(id="working", status="ack", severity="warning"),
              dict(id="urgent", status="open", severity="critical")]
    assert [r["id"] for r in ordered_incidents(events, "active")] == ["urgent", "working"]


def test_configuration_edits_invalidate_the_right_downstream_results():
    from frontend.demo_app import app
    stages = [c for c in app.callback_map.values() if c.get("callback") and c["callback"].__name__ == "clear_stage"]

    def cleared_after(field):
        changed, cleared = {field}, set()
        for _ in stages:
            for cb in stages:
                if any(i["id"] in changed for i in cb["inputs"]):
                    result = cb["callback"].__wrapped__(*([None] * len(cb["inputs"])))
                    for output, value in zip(cb["output"], result):
                        if output.component_property == "data" and value is None:
                            cleared.add(output.component_id)
            changed |= cleared
        return cleared

    assert "bw-model" in cleared_after("bw-batches")
    # 期望值改變（AF6，W3b §6 第 10 條）：第⑧關沒有測試區間的設定了（bw-tstart 拿掉）；意圖改成「模型一換，驗證結果就清掉；
    # 驗證結果換了，模型不清」
    assert "bw-score-token" in cleared_after("bw-model")
    assert "bw-model" not in cleared_after("bw-score-token")
    assert {"bw-q1", "bw-cut-token", "bw-job", "bw-reviewed", "bw-model", "bw-score-token"} <= cleared_after("bw-dataset")
    # 期望值改變（AF3，設計 §2.1、§2.2）：第①關多了機台與化驗項目、第②關的切批設定與框選的區間都會改變切出的批，改了就要
    # 清掉切批結果與之後的每一關；線別、產品別、料號別只是名稱、不篩資料，改了不能重切。
    for field in ("bw-machine-radio", "bw-item"):
        assert "bw-q1" in cleared_after(field) and "bw-model" in cleared_after(field)
    for field in ("bw-intervals", "bw-cadence", "bw-extent", "bw-window", "bw-delay", "bw-tol", "bw-perparam"):
        assert {"bw-cut-token", "bw-job", "bw-model", "bw-score-token"} <= cleared_after(field), field
    assert not cleared_after("bw-line") and not cleared_after("bw-product") and not cleared_after("bw-part")


def test_unavailable_quality_and_g3_only_alarm_are_actionable():
    from frontend.workbench import channel_status
    assert channel_status({"unavailable": "Y 太少"})[1] == "unknown"
    assert channel_status({})[1] == "unknown"
    assert channel_status({"alarm": False, "n_measured": 0})[1] == "unknown"
    view = bw.result_summary(dict(batches=[dict(anomaly=False, g3_ad_alarm=True, gsi=.9)],
                                  summary=dict(cv_available=False), y_monitor={}))
    assert "預測適用域" in str(view) and "1" in str(view)
    assert "補足" in str(view)


def test_legacy_completion_requires_current_built_model():
    from frontend.workbench import legacy_next
    assert legacy_next(4, None, ["a", "b"])[0] == 4
    assert legacy_next(1, None, ["a"])[0] == 1
    assert legacy_next(4, {"bundle_path": "model.joblib"}, ["a", "b"])[0] == 5


def test_quality_only_alarm_cannot_be_overruled_by_healthy_x():
    from frontend.workbench import window_guidance, quality_evidence
    detail = dict(alarm=False, soft_sensor=dict(available=True, y_flagged=True, n_y_obs=8,
                  y_actual_mean=12, yhat_mean=9, map_health=.2, band_half_mean=1, cp_available=True))
    label, tone, action = window_guidance(detail)
    assert tone == "alarm" and "品質" in label and "量測" in action
    evidence = str(quality_evidence(detail["soft_sensor"]))
    assert "實際 Y" in evidence and "12" in evidence and "預測 Ŷ" in evidence
    detail["soft_sensor"] = dict(available=True, y_flagged=None, n_y_obs=0)
    assert window_guidance(detail)[1] == "unknown"


def test_remounted_action_button_does_not_route_from_an_old_click(monkeypatch):
    from types import SimpleNamespace
    from dash import no_update
    from frontend import demo_app as ui
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id={"pid": "new", "type": "ui-events", "source": "fleet"},
                                                  triggered=[{"value": 0}]))
    assert ui._events_for_line([1, 0], 0) == (no_update,) * 5
    # 期望值改變（L1 §2.2、§8.11）：_open_model（「查看異常證據與完整趨勢」）已刪除——沒有另一頁可去；同樣的意圖（重新
    # 掛載的按鈕不能把人帶到別條線）由進產線頁的 _open_line 承接（三個輸出：畫面、產線、bundle）
    assert ui._open_line([1, 0]) == (no_update,) * 3
    assert ui._enter_history([1, 0]) == (no_update,) * 2
    assert ui._enter_wizard(0, [1, 0]) == (no_update,) * 3


def test_failed_replay_clears_old_timeline(monkeypatch):
    from frontend import demo_app as ui
    monkeypatch.setattr(ui.demo, "score_timeline", lambda *a, **k: (_ for _ in ()).throw(ValueError("test failure")))
    assert ui._run("results", {"bundle_path": "missing", "dataset": "tep"}, "tep", 60)[3] == []


def test_pending_model_operations_lock_controls_until_response():
    # WHY: a late response must not overwrite the results of an edit made while fitting.
    from frontend.demo_app import app
    from frontend.workbench import BUSY_OPERATIONS, COMPOSITE_CONTROLS
    owners_seen = set()
    # 期望值改變（畫面流程定稿 L1、§1.1）：tl-store.data 移出名單。產線頁的完整趨勢（_run_view）是換頁、換線自動觸發的
    # 計算，依定稿不鎖整頁（原本進線就整頁鎖 10 秒）。「晚到的回應蓋掉新結果」改由兩層擋：dash-renderer 對同一個 callback
    # 只採用最新那次請求的結果（讀碼查證，瀏覽器實測列 W 走查）；點段下鑽 _detail 比對 run-key 與目前的線，不同就不下鑽
    # （T-U20）。其餘使用者按下的計算仍要整頁鎖、各有自己的鎖。
    for output in ("bw-model.data", "bw-score-token.data", "wizard-bundle.data", "window-detail.children", "event-evidence.children"):
        owners = [c for c in app._callback_list if output in c["output"] and output + "@" not in c["output"]]
        assert owners
        for callback in owners:
            running = callback["running"]["running"]
            key = next(iter(running))
            assert key.startswith("ui-busy-") and running[key] is True
            assert callback["running"]["runningOff"][key] is False
            assert key not in owners_seen  # One callback cannot release another one's lock.
            owners_seen.add(key)
    aggregate = next(c for c in app._callback_list if "pg-controls.className" in c["output"])
    assert {i["id"] for i in aggregate["inputs"]} == {f"ui-busy-{op}" for op in BUSY_OPERATIONS}
    assert all(f"{id}.disabled" in aggregate["output"] for id in COMPOSITE_CONTROLS)


def test_initial_layout_has_the_machine_selector_required_by_callbacks():
    # WHY: missing dynamic inputs produce a client error before the user can load data.
    from frontend.demo_app import app
    from dash.development.base_component import Component
    ids = set()
    def visit(node):
        if isinstance(node, Component):
            if isinstance(getattr(node, "id", None), str):
                ids.add(node.id)
            visit(getattr(node, "children", None))
        elif isinstance(node, (list, tuple)):
            for child in node:
                visit(child)
    visit(app.layout)
    missing = {i["id"] for c in app._callback_list for i in c["inputs"] + c["state"]
               if not i["id"].startswith("{") and i["id"] not in ids}
    assert not missing
    # 期望值改變（AF4）：輸出也要在畫面上。AF4 拿掉批次精靈第⑥關的幾個元件（曲線對照圖、逐批下拉），忙碌鎖
    # （COMPOSITE_CONTROLS）若還輸出到它們，瀏覽器載入時就報錯；只查輸入與狀態抓不到。
    outputs = set()
    for c in app._callback_list:
        o = c["output"]
        for part in (o[2:-2].split("...") if o.startswith("..") else [o]):
            cid = part.split("@")[0].rsplit(".", 1)[0]
            if not cid.startswith("{"):
                outputs.add(cid)
    assert not outputs - ids, sorted(outputs - ids)


# ---------- 2026-10 P0-8／P0-9：三處畫面同一套告警定義，首頁待確認 ----------

def _asset(**kw):
    a = dict(process_id="P", display_name="一號線", dataset="synthetic", area=None, current_model_id="m", version=1,
             health=.81, alarm=False, status="healthy", bundle_path="x", active_incidents=0)
    a.update(kw)
    return a


def _overview(*assets):
    assets = list(assets)
    return dict(plant_status="healthy", n_assets=len(assets), n_monitored=len(assets),
                n_alarm=sum(a["status"] == "alarm" for a in assets), n_placeholder=0, configured=False,
                areas=[dict(area="未分區", assets=assets, n_alarm=0)], assets=assets)


def test_alarm_rule_note_on_three_pages(tmp_path, monkeypatch):
    """WHY：使用者裁決的告警口徑（連續 2 段、換產品或停機重新計算）必須寫在畫面上；
    首頁、產線明細、異常證據三處文字不同步，就是新的兩套說法。"""
    from frontend import workbench as wb, demo_app
    home = str(wb.overview(_overview(_asset())))
    for token in ("連續", "換產品", "停機", "同一套規則", "待確認"):
        assert token in home, token
    rt = dict(points=[], n_alarms=0, window=20, has_y_mapping=False, current_health=.8, current_status="healthy",
              n_excluded_by_reason={"different_product": 3}, unconfirmed_segments=[{"closed": True}],
              model_grades=["A"], stop_gap_minutes=30)
    detail = str(fleet._realtime_view(rt))
    for token in ("連續", "換產品", "同一套規則", "每段 20 筆", "其他產品 3 段", "未能確認", "此模型適用產品：A", "30 分鐘"):
        assert token in detail, token
    p = dict(start=0, end=4, health_index=.9, confidence=.8, persisted_alarm=False, raw_alarm=False,
             status="healthy", evidence_id="a", spe_mean=1., gsi_mean=.5, region="golden")
    tl = dict(points=[p], all_points=[p], n_alarms=0, model_version="v1", window=4, stop_gap_minutes=30)
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *a, **k: tl)
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(tmp_path / "events.json"))
    status = str(demo_app._run("results", {"bundle_path": "unused"}, "A", 4)[0])
    for token in ("連續", "換產品", "同一套規則", "每段 4 筆"):
        assert token in status, token


def test_home_shows_pending_when_last_window_single_exceedance(tmp_path, monkeypatch):
    """WHY（使用者裁決 2）：首頁改成持續口徑後，最後一段只超標一次的線不能只顯示綠色「未觸發告警」；
    要標「待確認：最後一段單次超標」並附資料時間；狀態、排序、告警計數不變（pending 是旗標不是狀態）。"""
    import numpy as np
    import pandas as pd
    from health_index.adapters.dataframe import from_frame
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    from frontend import workbench as wb
    rng = np.random.default_rng(1)
    x = rng.normal(size=(300, 4)); x[280:] += 6.0  # 只有最後一窗（20 筆）偏移
    f = pd.DataFrame(x, columns=["p1", "p2", "p3", "p4"])
    f["timestamp"] = pd.date_range("2026-01-01", periods=300, freq="min"); f["grade_label"] = "A"
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: from_frame(
        f, x_columns=["p1", "p2", "p3", "p4"], timestamp="timestamp", grade="grade_label", golden=(0, 200)))
    reg, md = str(tmp_path / "registry.json"), str(tmp_path)
    p = demo.create_process(reg, display_name="一號線", dataset="synthetic", at="2026-10-06T00:00:00+08:00")
    m = demo.build_and_save_model("synthetic", models_dir=md, created_at="t", window=20, product="line1")
    AssetStore(reg).record_build(p["id"], path="line1.joblib", dataset="synthetic", golden_range=[0, 200],
                                 fingerprint_hi=m["fingerprint_hi"], has_y_health=False, acceptance=None,
                                 by="t", at="2026-10-06T00:00:00+08:00")
    ov = demo.assets_overview(reg, md)
    a = ov["assets"][0]
    assert a["status"] == "healthy" and a["pending"] is True and ov["n_alarm"] == 0
    assert a["evidence_time"] == str(f["timestamp"].iloc[-1])
    text = str(wb.overview(ov))
    # 期望值改變（2026-10-07 P0 收尾）：首頁「資料末窗」不再顯示原始字串，一律標明時區（最終驗收：未標時區的時間會被
    # 看錯 8 小時）；這份資料的時間沒有時區 → 寫「（資料未標時區）」、到分。要守的意思不變：待確認要附資料時間。
    assert "待確認：最後一段單次超標" in text and "資料末窗 2026-01-01 04:59（資料未標時區）" in text
    assert "待確認：最後一段單次超標" in str(fleet._line_card(a, False))


def test_home_and_line_detail_name_stop_gap_conflict_instead_of_unknown_source(monkeypatch):
    """WHY（驗證者 8142 回報）：停機門檻不大於資料取樣間隔時，首頁只寫「無法判斷」、產線明細只寫「資料源不可得」，
    人員會去查資料來源，而真正要改的是判斷規則設定的停機門檻。原因必須寫在首頁與產線明細上。"""
    from frontend import workbench as wb
    why = "停機門檻（30 分鐘）不大於這份資料的取樣間隔（60 分鐘），每一筆都會被當成停機、無法評分"
    a = _asset(status="data_unavailable", health=None, alarm=None, unavailable_reason=why)
    assert why in str(wb.overview(_overview(a)))
    assert why in str(fleet._line_card(a, False))
    monkeypatch.setattr(fleet.demo, "model_history", lambda *a, **k: {"incidents": []})
    detail = fleet.line_detail_data("unused", "unused", "unused", "P", overview=_overview(a))
    assert detail["realtime"]["unavailable"] == why


# ---------------- 2026-10 第三步 3a：驗收卡新口徑、舊紀錄照常顯示 ----------------

_LEGACY_ACC = {"available": True, "holdout_golden_fpr": 0.0, "fpr_ok": True, "drift_recall": 1.0, "recall_ok": True,
               "spc_blind": True, "y_holdout_fpr": None, "y_fpr_ok": None, "passed": True, "verdict": "PASS：可部署"}


@pytest.fixture(scope="module")
def syn_acc():
    from health_index.deploy import demo, policy
    from health_index.deploy.acceptance import acceptance_from_dataset
    return demo._acceptance_dict(acceptance_from_dataset("synthetic", golden=(0, 300), window=60,
                                                         policy=policy.snapshot(None)))


def test_legacy_records_render_everywhere(tmp_path, monkeypatch):
    """T5-8 WHY：舊模型的驗收快照沒有 schema、段外群組與上限；版本紀錄頁與產線明細若直接讀新欄位，整頁會因
    KeyError 失效（舊資料仍在用）。舊快照要照常顯示，並明講「舊版驗收（只看基準段後半，單次超標）」。"""
    from frontend import demo_app as ui, workbench as wb
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    assert "舊版驗收" in str(wb.acceptance_brief(_LEGACY_ACC)) and "沒有統計上限" in str(wb.acceptance_brief(_LEGACY_ACC))
    assert "無驗收快照" in str(wb.acceptance_brief(None))
    models = tmp_path / "models"; models.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path / "workspace"))
    store = AssetStore(str(models / "registry.json"))
    p = store.create_process(display_name="舊線", dataset="synthetic")
    store.record_build(p["id"], path="old.joblib", dataset="synthetic", golden_range=[0, 300], fingerprint_hi=0.9,
                       acceptance=_LEGACY_ACC)
    assert "舊版驗收" in str(ui._history_body(p["id"], 0))
    assert "舊版驗收" in str(fleet._model_info_view(demo.model_history(str(models / "registry.json"), p["id"])))


def test_scorecard_shows_bounds_basis_and_small_sample(syn_acc):
    """T5-10 WHY（使用者裁決）：95% 上限一律醒目顯示（大字＋固定小字「很可能不超過」），誤報口徑要寫在畫面上；
    樣本少時通過不能只打一個 ✓（會讓人略過上限）；偵測力要寫明以單次超標計；設了最少時段而不足要標「誤報未驗證」；
    計法改成單次時要說首頁仍用持續告警。"""
    from frontend import workbench as wb
    text = str(wb.acceptance_card(syn_acc, {"min_windows": 0, "alarm_count": 2}))
    for token in ("95% 上限", "很可能不超過", "✓ 樣本少", "持續告警", "59 段", "以單次超標計", "20px",
                  "基準段外的已確認正常資料", "基準段後半", "段外資料隨所選基準段不同而不同"):
        assert token in text, token
    assert "誤報未驗證" not in text
    t30 = str(wb.acceptance_card(syn_acc, {"min_windows": 30, "alarm_count": 2}))
    assert "誤報未驗證" in t30 and "依目前設定" in t30
    t1 = str(wb.acceptance_card(syn_acc, {"min_windows": 0, "alarm_count": 1}))
    assert "單次超標" in t1 and "首頁燈號仍用持續告警" in t1
    brief = str(wb.acceptance_brief(syn_acc))
    assert "段外" in brief and "上限" in brief and "舊版驗收" not in brief


def _wizard_ui(monkeypatch, tmp_path):
    from frontend import demo_app as ui
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir(); data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    return ui


def test_golden_readout_warns_when_too_short_for_fwer(tmp_path, monkeypatch):
    """T7-10 WHY（使用者裁決）：所選基準段太短時，第②關要先提示「加強檢查不會開」與需要的長度（精確數字 2,876，
    與測試一致、不四捨五入），並指向「試算」按鈕確認實際判定；但不得把「改用長度優先」當補救（流程紅隊 M3）。
    長度足夠（長度優先 3000 筆）時不出現這個提示。兩種自動建議都要讓使用者選、說明差異。

    期望值改變（2026-10 第三步 3e）：tep_tp 穩定優先的基準段外有 39 段可判定，改用整段建模（整段都用來訓練），
    需要的長度變成 1,438 筆（＝3·8·60−2，原本前後各半要 2,876 筆）；讀數同時要寫出「建模方式：整段建模」與原因。
    沿用前後各半的情境（tep 勾選 campaign {0,2}：段外沒有已確認正常資料）仍要說 2,876 與「前後各半」。"""
    from health_index.deploy import demo
    ui = _wizard_ui(monkeypatch, tmp_path)
    pv = demo.dataset_preview("tep_tp")
    fig, readout, spec = ui._golden_preview("auto", [0, 600], [], None, pv, 60)
    text = str(readout)
    assert spec == "auto" and "735" in text and "不會開" in text and "1,438" in text and "試算" in text
    assert "整段建模" in text and "基準段外有 39 段已確認正常的資料可以驗收" in text and "2,876" not in text
    assert "長度優先" not in text
    tep = demo.dataset_preview("tep")
    half = str(ui._golden_preview("segments", [0, 600], [0, 2], None, tep, 60)[1])
    assert "900" in half and "2,876" in half and "前後各半" in half and "不足 2 段" in half
    fig, readout, spec = ui._golden_preview("auto_long", [0, 600], [], None, pv, 60)
    assert spec == "auto_long" and "3000" in str(readout) and "不會開" not in str(readout)
    options = {o["value"]: o["label"] for o in ui.app.layout["golden-mode"].options}
    assert "穩定優先" in str(options["auto"]) and "長度優先" in str(options["auto_long"])
    assert "推薦" not in str(options)
    page = str(ui.app.layout["wp2"])
    assert "加強檢查開了也不代表一定能通過驗收" in page and "對照操作紀錄" in page
    # 3e：建模方式跟以前不一樣，第②關事先講清楚兩種做法與整段建模少了哪個檢查
    assert "整段建模、段外驗收" in page and "前後各半" in page and "基準段前半和後半是否一致" in page


def test_fwer_preview_matches_build_decision(tmp_path, monkeypatch):
    """T7-15 WHY：第②關「試算加強檢查會不會開」若和建模後的實際判定不同，提示就是誤導（例如 iid 的 tep 只看長度會說
    「不會開」，實際上會開）。試算要走與建模相同的選段、切分與 D1 判定。

    期望值改變（2026-10 第三步 3e）：試算也要走同一個建模方式（plan_fit）。tep_tp 與 tep 的穩定優先都改用整段建模，
    試算必須在整段模型上判定與計時（n_fit＝整段選段長度：735、600），不能沿用前半模型（367、300）的結果；
    tep_tp 的比較樣本因此由 2 段變 4 段（仍未達門檻 8 段，仍不會開）。"""
    from health_index.deploy import acceptance, demo, policy
    snap = policy.snapshot(None)
    for name, spec, n_sel in (("tep_tp", "auto", 735), ("tep", "auto", 600)):
        preview = demo.fwer_preview(name, spec, 60, policy=snap)
        _, bundle = acceptance.acceptance_from_dataset(name, golden=demo.golden_arg_from_spec(name, spec), window=60,
                                                       policy=snap, return_bundle=True)
        assert (preview["enabled"], preview["reason_code"]) == (bundle.fwer_rule["enabled"],
                                                                 bundle.fwer_rule["reason_code"]), name
        assert preview["n_fit"] == bundle.fwer_rule["n_fit"] == len(bundle.health._golden_) == n_sel
    ui = _wizard_ui(monkeypatch, tmp_path)
    monkeypatch.setattr(ui, "ctx", type("C", (), {"triggered_id": "btn-fwer-preview"})())
    text = str(ui._fwer_try(1, "tep_tp", "auto", 60, [], []))
    assert "試算結果" in text and "不會開" in text and "4 段" in text and "門檻 8 段" in text


def test_preview_and_build_share_one_fit_plan():
    """T3e-4 WHY（2026-10 第三步 3e）：第②關預告的建模方式（整段建模或前後各半、原因、證據段數）若和實際建模不同，
    提示就是誤導；加強檢查試算若用另一種擬合（例如前半模型），判定與秒數也會和建模不同。預告、試算、建模必須走
    同一個 plan_fit 與同一種擬合。tep_tp 穩定優先（整段）與 tep 勾選 {0,2}（段外 0 列 → 前後各半）各驗一次。"""
    from health_index.deploy import acceptance, demo, policy
    snap = policy.snapshot(None)
    for name, spec in (("tep_tp", "auto"), ("tep", {"segments": [0, 2]})):
        plan = demo.fit_plan_preview(name, spec, 60, policy=snap)
        rule = demo.fwer_preview(name, spec, 60, policy=snap)
        report, bundle = acceptance.acceptance_from_dataset(name, golden=demo.golden_arg_from_spec(name, spec),
                                                            window=60, policy=snap, return_bundle=True)
        built = report.fit_plan
        for key in ("mode", "reason_code", "outside_decidable", "inside_decidable_if_half", "fit_rows"):
            assert plan[key] == built[key], (name, key)
        assert rule["n_fit"] == bundle.fwer_rule["n_fit"] == len(bundle.training_rows) == built["fit_rows"]
    assert demo.fit_plan_preview("tep_tp", "auto", 60, policy=snap)["mode"] == "full"
    assert demo.fit_plan_preview("tep", {"segments": [0, 2]}, 60, policy=snap)["mode"] == "half"


# ---------------- 2026-10 第三步 3c：建模與啟用分開（啟用區）----------------

def _ui3c(monkeypatch, tmp_path):
    from frontend import demo_app as ui
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir(); data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    return ui


def _walk(c):
    yield c
    kids = getattr(c, "children", None)
    for k in (kids if isinstance(kids, (list, tuple)) else [kids] if kids is not None else []):
        if hasattr(k, "to_plotly_json"):
            yield from _walk(k)


def _activate_buttons(view):
    return [c for c in _walk(view) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "activate-model"]


def test_blocked_message_is_the_real_reason_with_feasible_remedy(tmp_path, monkeypatch):
    """T6-6 WHY（R2.4.2；流程紅隊 M1／M3）：舊畫面擋下時一律說「這段基準資料波動太大」，還引導「改回自動建議平穩
    候選段」——tep_tp 本來就是自動建議選的段，照做只會原地打轉。3c 起建模存成待啟用版本，啟用區要寫真正原因
    （基準段外的正常資料有證據超標、幾次誤報事件）與做得到的補救；段外樣本少時明講這是資料本身的限制；
    不得出現「波動太大」「自動建議平穩候選段」「長度優先」；按鈕不能按。"""
    ui = _ui3c(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "保時序線", "tep_tp", "auto", [0, 600], 60, [], [])
    assert out[0]["model_id"] and out[3]["model_id"] == out[0]["model_id"]
    area = ui._wizard_activation(out[3], 0, 0, None)
    text = str(out[1]) + str(area)
    assert "已存成待啟用版本" in text and "不能啟用為現役（依目前設定判斷）" in text
    for token in ("基準段外", "誤報事件", "改選涵蓋更多正常操作狀態", "這是驗收規則對這份資料的誠實結果"):
        assert token in text, token
    for token in ("波動太大", "自動建議平穩候選段", "長度優先", "已設為現役"):
        assert token not in text, token
    buttons = _activate_buttons(area)
    assert len(buttons) == 1 and buttons[0].disabled is True


def test_wizard_activation_follows_current_settings_and_activates(tmp_path, monkeypatch):
    """WHY（使用者裁決：啟用判斷一律用「目前設定」；3a 驗證者：第④關的卡片是建模當下產生的，改設定後會過時）：
    啟用區必須每次依目前設定重算——設定改成最少 30 段，原本可啟用的版本要變成「不能啟用」並寫「依目前設定」；
    改回 0 後按「啟用為現役」，現役才改成這個版本，啟用區改寫成已啟用；沒填啟用人時不得啟用。"""
    from health_index.deploy import policy
    from health_index.deploy.assets import AssetStore
    ui = _ui3c(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "合成線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])
    pending = out[3]
    area = ui._wizard_activation(pending, 0, 0, "王工程師")
    assert "符合啟用條件（依目前設定：最少 0 段、持續告警）" in str(area)
    assert _activate_buttons(area)[0].disabled is False and "王工程師" in str(area)
    policy.update(ui._DATA_DIR, "acceptance_min_windows", 30, by="王工程師", reason="試行")
    blocked = str(ui._wizard_activation(pending, 0, 1, None))
    assert "不能啟用為現役（依目前設定判斷）" in blocked and "至少要 30 段" in blocked
    policy.update(ui._DATA_DIR, "acceptance_min_windows", 0, by="王工程師", reason="回復")
    trig = {"type": "activate-model", "mid": pending["model_id"], "where": "wizard"}
    res = ui._activate([1], [""], [""], triggered=trig)
    assert "啟用人" in str(res[1]) and AssetStore(ui._REGISTRY).get_process(pending["process_id"])["current_model_id"] is None
    res = ui._activate([1], ["王工程師"], ["主管核可"], triggered=trig)
    assert AssetStore(ui._REGISTRY).get_process(pending["process_id"])["current_model_id"] == pending["model_id"]
    # 期望改變 WHY（3c 第 2 輪複驗）：啟用結果改成先存進 activate-result（res[1]），再依目前顯示的版本／產線決定要不要
    # 顯示（見下一條測試），所以 _activate 少了兩個直接寫畫面的輸出，啟用人從 res[3] 移到 res[2]。
    # 期望值再改變（畫面流程定稿 G1 §1.2，使用者裁決 Q1）：不再把啟用人記在這台瀏覽器、下次預填（共用電腦會沿用上一班
    # 的名字）；啟用人改由頁首目前使用者帶入（_wizard_activation 第 4 個參數），所以 _activate 只回傳兩個值。
    assert len(res) == 2 and res[1]["ok"] is True
    assert "已啟用為現役" in str(ui._wizard_activation(pending, 1, 1, "王工程師"))


def _feedback_inputs(ui, target):
    """畫出某個回饋區的 callback 的所有 Input id（Dash callback_map）。"""
    return {str(i["id"]) for k, v in ui.app.callback_map.items()
            if f"{target}.children" in k.strip(".").split("...") for i in v["inputs"]}


def test_activation_message_never_shows_on_another_version_or_line(tmp_path, monkeypatch):
    """WHY（3c 第 2 輪複驗 blocking；D2 的狀態呈現）：「vN 已設為現役」只對那個版本、那條線、而且它仍是現役時成立。
    舊畫面只在按下啟用時寫入回饋，之後建別的版本、換產線或在別處啟用別的版本都不清掉，於是被擋下的 tep_tp v1 第④關
    下面寫著「v1 已設為現役」、已刪除的 v3 還被說成現役——和同一區塊「不能啟用」互相矛盾，讓人以為這版已是現役。
    回饋必須依目前顯示的版本（第④關）／產線（版本紀錄頁）與目前現役重新判斷；失敗訊息在登錄或設定改變後也不得殘留。"""
    from health_index.deploy import policy
    from health_index.deploy.assets import AssetStore
    ui = _ui3c(monkeypatch, tmp_path)
    # 接線：回饋區要跟著第④關顯示的版本／版本紀錄頁的產線重畫（舊畫面只接在啟用按鈕上）
    assert "wizard-pending" in _feedback_inputs(ui, "wizard-activate-feedback")
    assert "hist-proc" in _feedback_inputs(ui, "history-activate-feedback")
    pend_a = ui._build(1, {"mode": "new"}, "合成線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])[3]
    trig_a = {"type": "activate-model", "mid": pend_a["model_id"], "where": "wizard"}
    ok_a = ui._activate([1], ["驗證者丙"], [""], triggered=trig_a)[1]
    assert "v1 已設為現役" in str(ui._wizard_activate_feedback(ok_a, pend_a, 1, 1))
    # 換一條線建模（依目前設定被擋）：第④關不得出現上一條線的「已設為現役」
    policy.update(ui._DATA_DIR, "acceptance_min_windows", 30, by="王工程師", reason="試行")
    pend_b = ui._build(1, {"mode": "new"}, "合成線二", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])[3]
    assert "不能啟用為現役" in str(ui._wizard_activation(pend_b, 2, 2, None))
    assert "已設為現役" not in str(ui._wizard_activate_feedback(ok_a, pend_b, 2, 2))
    # 同一條線重建 v2、在版本紀錄頁啟用：只在這條線的紀錄頁顯示；切到別條線不得出現
    policy.update(ui._DATA_DIR, "acceptance_min_windows", 0, by="王工程師", reason="回復")
    pid_a = pend_a["process_id"]
    pend_a2 = ui._build(1, {"mode": "build", "process_id": pid_a, "dataset": "synthetic"}, "", "synthetic",
                        {"range": [0, 300]}, [0, 300], 60, [], [])[3]
    assert "已設為現役" not in str(ui._wizard_activate_feedback(ok_a, pend_a2, 3, 3))
    ok_a2 = ui._activate([1], ["驗證者R2"], [""], triggered={"type": "activate-model", "mid": pend_a2["model_id"],
                                                               "where": "history"})[1]
    assert AssetStore(ui._REGISTRY).get_process(pid_a)["current_model_id"] == pend_a2["model_id"]
    assert "v2 已設為現役" in str(ui._history_activate_feedback(ok_a2, pid_a, 4, 4))
    assert "已設為現役" not in str(ui._history_activate_feedback(ok_a2, pend_b["process_id"], 4, 4))
    # v1 已不是現役：回到 v1 的第④關，不得再寫「v1 已設為現役」
    assert "已設為現役" not in str(ui._wizard_activate_feedback(ok_a, pend_a, 4, 4))
    # 失敗訊息：當下顯示；之後登錄或設定改變（refresh 晚於訊息）就清掉，不殘留在已改變的啟用區下方
    err = ui._activate([1], [""], [""], triggered={"type": "activate-model", "mid": pend_b["model_id"],
                                                    "where": "wizard"})[1]
    assert "啟用人" in str(ui._wizard_activate_feedback(err, pend_b, 4, 4))
    assert "啟用人" not in str(ui._wizard_activate_feedback(err, pend_b, err["ts"] + 1, 4))
    assert "啟用人" not in str(ui._wizard_activate_feedback(err, pend_b, 4, err["ts"] + 1))


# ---- 3c 驗證者回報：啟用區、版本紀錄、設定清單、較舊待啟用版本的提示（補測試）----

_AT3C = "2026-10-07T10:00:00+08:00"
_CRIT3C = {"min_windows": 0, "alarm_count": 2}


def _acc3c(ok=True, unavailable=0, fwer_rule=None, policy_snapshot=None):
    """最小的新格式（schema 2）驗收紀錄：ok＝段外 4 段 0 次持續告警；否則段外 39 段 24 段持續告警（下限 47%）。"""
    out = dict(source="truth_normal", rows=300, windows=5 + unavailable, not_applicable=0, unavailable=unavailable,
               scored=5, eligible=4, single=0, persistent=0, events=0)
    if not ok:
        out.update(windows=42 + unavailable, scored=42, eligible=39, single=31, persistent=24, events=5)
    inside = dict(source="holdout_in_selection", rows=300, windows=5, not_applicable=0, unavailable=0, scored=5,
                  eligible=4, single=0, persistent=0, events=0)
    acc = {"available": True, "schema": 2, "window": 60, "persistence_k": 2, "holdout_golden_fpr": 0.0,
           "groups": {"inside": inside, "outside": out}, "primary_group": "outside",
           "drift": dict(windows=5, scored=5, single=5, eligible=4, persistent=4), "drift_recall": 1.0,
           "recall_ok": True, "y_fpr_ok": None}
    if fwer_rule is not None:
        acc["fwer_rule"] = fwer_rule
    if policy_snapshot is not None:
        acc["policy"] = policy_snapshot
    return acc


def _texts_with_style(view, token):
    """含 token 的元件（只看直接文字子節點）。"""
    return [c for c in _walk(view) if isinstance(getattr(c, "children", None), str) and token in c.children]


def test_activation_panel_flags_lowered_cap_and_unreadable_windows_without_blocking():
    """WHY（使用者裁決第三步 Q3、第四步 Q2）：計算上限被調低而讓加強檢查關閉 → 不擋啟用，但啟用區要用橘色標出
    「因計算上限被調低而關閉」（誰、何時改的），否則啟用人看不到這個版本的檢查比預設弱；段外有無法判讀的時段
    → 另計、不進誤報率分母，也要用橘色寫出排除了幾段，否則 0/4 的誤報率看起來比實際量到的更完整。
    兩者都只是標示：符合條件時按鈕仍可按（不能被當成擋下原因）。"""
    from frontend import workbench as wb
    rule = {"enabled": False, "reason_code": "iid_slow", "max_seconds": 0.5, "seconds_per_window": 1.2}
    snap = {"changes": {"fwer_max_seconds_per_window": {"by": "李主管", "at": "2026-10-06T09:00:00+08:00"}}}
    m = {"id": "A__v1", "version": 1, "pending_activation": True, "deleted": False,
         "acceptance": _acc3c(unavailable=3, fwer_rule=rule, policy_snapshot=snap)}
    # 期望值改變（畫面流程定稿 G1 §1.3）：啟用鈕在姓名空白時停用（最終鈕寫明以誰的名義），所以這裡帶入啟用人；
    # 意圖不變——標示只是標示，符合條件時按鈕仍可按。
    view = wb.activation_panel(m, current=None, criteria=_CRIT3C, actor="王工程師")
    lowered = _texts_with_style(view, "計算上限被調低")
    skipped = _texts_with_style(view, "段外有 3 段無法判讀，已另計、不進誤報率分母")
    assert lowered and "李主管" in lowered[0].children and lowered[0].style["color"] == "#c2410c"
    assert skipped and skipped[0].style["color"] == "#c2410c"
    assert "可以啟用" in str(view) and _activate_buttons(view)[0].disabled is False  # 不擋
    plain = wb.activation_panel({**m, "acceptance": _acc3c()}, current=None, criteria=_CRIT3C)
    assert "計算上限被調低" not in str(plain) and "無法判讀" not in str(plain)  # 沒有這些情況就不標


def _row(view, version):
    rows = [c for c in _walk(view) if isinstance(c, html.Tr)]
    return next(r for r in rows if isinstance(r.children[0].children, str)
                and r.children[0].children.startswith(f"v{version}"))


def test_history_rows_show_state_and_activation_by_current_rules(tmp_path, monkeypatch):
    """WHY（設計 §8.5；使用者裁決 (3)）：版本紀錄頁是待啟用版本關掉精靈後唯一的啟用入口。每個待啟用版本都要有
    狀態與啟用區，而且依**目前**設定即時判斷：比現役舊的寫「不能啟用」且按鈕停用（registry 會拒絕，按鈕不能讓人
    以為可以）；符合條件的寫「可啟用」、按鈕可按；不符合的寫「未通過」、按鈕停用。改了最少時段數後，同一個版本
    要立刻改寫成「未通過」。"""
    from health_index.deploy import policy
    from health_index.deploy.assets import AssetStore
    ui = _ui3c(monkeypatch, tmp_path)
    s = AssetStore(ui._REGISTRY)
    p = s.create_process(display_name="A", dataset="synthetic")
    kw = dict(dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9, by="建模者")
    s.record_build(p["id"], path="A__v1.joblib", acceptance=_acc3c(), activate=False, **kw)
    s.record_build(p["id"], path="A__v2.joblib", acceptance=_acc3c(), **kw)  # 現役
    s.record_build(p["id"], path="A__v3.joblib", acceptance=_acc3c(), activate=False, **kw)
    s.record_build(p["id"], path="A__v4.joblib", acceptance=_acc3c(ok=False), activate=False, **kw)
    # 期望值改變（畫面流程定稿 G1 §1.2–§1.3）：第 4 個參數由「這台瀏覽器記住的上一次啟用人」改成頁首目前使用者；
    # 姓名空白時啟用鈕停用，所以這裡帶入目前使用者，按鈕可不可按仍只由啟用條件決定（意圖不變）。
    view = ui._history_body(p["id"], 0, 0, "王工程師")
    expect = {1: ("待啟用（較新的版本已是現役，不能啟用）", True), 3: ("待啟用（可啟用）", False),
              4: ("待啟用（未通過）", True)}
    for v, (state, disabled) in expect.items():
        row = _row(view, v)
        assert row.children[1].children == state, v
        buttons = _activate_buttons(row)
        assert len(buttons) == 1 and buttons[0].disabled is disabled, v
    assert "較新的 v2 已是現役，這個版本不能再啟用" in str(_row(view, 1))
    assert _row(view, 2).children[1].children == "現役" and not _activate_buttons(_row(view, 2))
    # L4 收尾（驗證回報）：同一頁上方步驟條「⑤」的按鈕捲到這張表，文字沿用這張表「啟用」欄同一個判斷（不另算規則）——
    # 最新的待啟用 v4 未通過 → 「看 v4 為什麼還不能啟用」，不寫「去啟用 v4」（按了捲下來才發現按鈕不能按）；
    # v4 刪掉後最新的是可啟用的 v3 → 「去啟用 v3」；改了設定、v3 變成未通過 → 文字跟著變
    assert "看 v4 為什麼還不能啟用" in str(view) and "去啟用 v4" not in str(view)
    s.soft_delete_model(f"{p['id']}__v4", by="王工程師")
    assert "去啟用 v3" in str(ui._history_body(p["id"], 0, 0, "王工程師"))
    policy.update(ui._DATA_DIR, "acceptance_min_windows", 30, by="王工程師", reason="試行")
    view = ui._history_body(p["id"], 0, 1, None)
    row3 = _row(view, 3)
    assert row3.children[1].children == "待啟用（未通過）" and _activate_buttons(row3)[0].disabled is True
    assert "至少要 30 段" in str(row3)
    assert "看 v3 為什麼還不能啟用" in str(view) and "去啟用 v3" not in str(view)


def test_settings_list_tells_pending_version_and_its_state():
    """WHY（設計 §6.3）：監控設定是工程師管理產線的地方；有待啟用版本卻不提，使用者會以為建模沒成功而一再重建。
    有現役時加「另有待啟用 vN（…）」；沒有現役時「目前使用」改寫成「待啟用 vN」，並附能不能啟用或第一個原因。"""
    from frontend import workbench as wb
    p = {"id": "a", "display_name": "A", "dataset": "synthetic", "deleted": False,
         "pending_version": {"version": 3, "model_id": "a__v3", "allowed": True, "first_reason": None}}
    model = {"id": "a__v2", "version": 2, "acceptance": {"passed": True}}
    text = str(wb.settings_list([(p, model)]))
    assert "目前使用 v2" in text and "另有待啟用 v3（可啟用，請到版本與驗收紀錄啟用）" in text
    blocked = {**p, "pending_version": {**p["pending_version"], "allowed": False, "first_reason": "至少要 30 段"}}
    text = str(wb.settings_list([(blocked, None)]))
    assert "待啟用 v3" in text and "未通過：至少要 30 段" in text and "待建立基準" not in text


def test_older_pending_version_is_never_offered_once_newer_is_current(tmp_path, monkeypatch):
    """WHY（3c 行為驗證者；使用者裁決 (3)、§8.5）：v1 現役、建 v2、再建 v3 並啟用 v3 之後，v2 已經永遠不能啟用
    （registry 拒絕「比現役舊」）。版本紀錄頁寫得對，但監控設定清單、產線明細、資料管理下拉仍寫「可啟用」
    「查看與啟用」「請先在監控設定啟用」——幾處互相矛盾，使用者照著做只會被拒絕。所有提示都要依同一條規則：
    只提比現役新的待啟用版本；較舊的不寫任何「啟用」引導。另建 v4（比現役新）時提示要正常出現（不能用全拿掉來過關）。"""
    from frontend import fleet as flt
    from frontend.data_workspace import model_options
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.data_workspace import read_model_catalog
    ui = _ui3c(monkeypatch, tmp_path)
    s = AssetStore(ui._REGISTRY)
    p = s.create_process(display_name="A", dataset="synthetic")
    kw = dict(dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9, by="建模者")
    s.record_build(p["id"], path="A__v1.joblib", acceptance=_acc3c(), **kw)
    s.record_build(p["id"], path="A__v2.joblib", acceptance=_acc3c(), activate=False, **kw)
    m3 = s.record_build(p["id"], path="A__v3.joblib", acceptance=_acc3c(), activate=False, **kw)
    s.activate_model(m3["id"], by="王工", at=_AT3C, criteria=_CRIT3C)

    def views():
        settings = str(ui._settings_metrics("settings", 0, "", None))
        info = str(flt._model_info_view({**demo.model_history(ui._REGISTRY, p["id"]), "criteria": _CRIT3C}))
        opts = {o["value"]: o for o in model_options(read_model_catalog(ui._REGISTRY, ui._MODELS_DIR))}
        return settings, info, opts
    assert demo._pending_version(s.list_models(p["id"]), _CRIT3C) == {}
    settings, info, opts = views()
    assert "目前使用 v3" in settings and "另有待啟用" not in settings and "可啟用" not in settings
    assert "現役 v3" in info and "v2" not in info and "查看與啟用" not in info
    v2 = opts[f"{p['id']}__v2"]
    assert v2["disabled"] is True and "請先在監控設定啟用" not in v2["label"]
    assert "較新的 v3 已是現役，這個版本不能再啟用" in v2["label"]
    ov = demo.assets_overview(ui._REGISTRY, ui._MODELS_DIR, window=60, workspace_dir=ui._DATA_DIR)
    assert "pending_version" not in ov["assets"][0]
    s.record_build(p["id"], path="A__v4.joblib", acceptance=_acc3c(), activate=False, **kw)  # 正向對照
    settings, info, opts = views()
    assert "另有待啟用 v4（可啟用，請到版本與驗收紀錄啟用）" in settings and "v2" not in settings
    assert "另有 1 個待啟用版本（v4）" in info and "查看與啟用" in info
    assert "請先在監控設定啟用" in opts[f"{p['id']}__v4"]["label"]
    assert "請先在監控設定啟用" not in opts[f"{p['id']}__v2"]["label"]


def test_done_step_text_follows_activation_state(tmp_path, monkeypatch):
    """WHY（3e 行為驗證者 minor；D2 的狀態呈現）：第⑤關原本固定寫「待啟用版本已保存。啟用前，首頁顯示原本的現役版本…」，
    剛在第④關按了「啟用為現役」也照寫——使用者會以為啟用沒成功、或首頁還沒換版本。第⑤關文字要依這個版本目前的狀態：
    待啟用時說明啟用前的情況；已是現役時說已啟用、首頁改用這個版本、回播會建立事件。要接上登錄更新訊號才會即時改。"""
    ui = _ui3c(monkeypatch, tmp_path)
    entry = next(v for k, v in ui.app.callback_map.items() if "wp5-text.children" in k)
    assert {"wizard-pending", "registry-refresh"} <= {i["id"] for i in entry["inputs"]}
    pending = ui._build(1, {"mode": "new"}, "合成線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])[3]
    before = str(ui._wizard_done(pending, 0))
    assert "待啟用版本已保存" in before and "啟用前" in before and "已啟用為現役" not in before
    ui._activate([1], ["王工程師"], [""], triggered={"type": "activate-model", "mid": pending["model_id"],
                                                       "where": "wizard"})
    after = str(ui._wizard_done(pending, 1))
    assert "已啟用為現役" in after and "v1" in after and "首頁" in after
    for token in ("待啟用版本已保存", "啟用前", "回播待啟用版本不會建立事件"):
        assert token not in after, token


def test_stale_build_hint_is_cleared_once_model_is_built(tmp_path, monkeypatch):
    """WHY（3e 行為驗證者 minor）：在第④關建模完成前按「下一關」（建模約十幾秒，等的時候很容易按）會留下
    「請先按『建立模型』，完成驗收後才能查看結果。」；建模完成後這行字還在，用「繼續上次的基準設定」回到第④關時
    就和上方已顯示的驗收卡互相矛盾。模型建好（wizard-bundle 有模型）或回到精靈畫面時，過時的提示要清掉。"""
    ui = _ui3c(monkeypatch, tmp_path)
    monkeypatch.setattr(ui, "ctx", type("C", (), {"triggered_id": "btn-next"})())
    step, hint = ui._wstep(1, 0, 4, None, ["a", "b"])
    assert step == 4 and "請先按「建立模型」" in hint
    entry = next(v for k, v in ui.app.callback_map.items()
                 if "legacy-navmsg.children" in k and "wstep.data" not in k)
    assert {"wizard-bundle", "screen"} <= {i["id"] for i in entry["inputs"]}
    bundle = ui._build(1, {"mode": "new"}, "合成線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [])[0]
    assert ui._clear_build_hint(bundle, "wizard") == ""
    assert ui._clear_build_hint(None, "wizard") is ui.no_update  # 還沒有模型：提示仍成立，不清
    assert ui._wstep(1, 0, 4, bundle, ["a", "b"]) == (5, "")


def test_batch_hint_only_when_batches_were_picked(tmp_path, monkeypatch):
    """WHY（3e 兩位驗證者 minor）：第②關退回前後各半的原因後面固定附「勾選的正常批次越多，基準段外可檢查誤報的資料
    越少」。這句只對勾選批次的使用者有意義；用連續區間選段時與他的操作無關，反而讓人以為自己勾錯了東西。"""
    from health_index.deploy import demo
    ui = _wizard_ui(monkeypatch, tmp_path)
    plan = {"version": "3e-2026-10", "mode": "half", "reason_code": "outside_too_short", "selection_rows": 600,
            "fit_rows": 300, "holdout_rows": 300, "selection_products": {"A": 600}, "outside_decidable": 1,
            "inside_decidable_if_half": 4, "outside_decidable_if_half": 1, "min_blockable": 2, "window": 60, "k": 2}
    monkeypatch.setattr(demo, "fit_plan_preview", lambda *a, **k: plan)
    pv = demo.dataset_preview("tep")
    ranged = str(ui._golden_preview("range", [0, 600], [], None, pv, 60)[1])
    picked = str(ui._golden_preview("segments", [0, 600], [0], None, pv, 60)[1])
    assert "不足 2 段" in ranged and "勾選的正常批次越多" not in ranged
    assert "不足 2 段" in picked and "勾選的正常批次越多" in picked


def test_settings_list_refreshes_when_policy_changes():
    """驗證者回報 WHY：在監控設定頁把「驗收最少時段數」改成 30 之後，同一頁的製程清單仍寫「另有待啟用 v3（可啟用）」，
    要離開再回來才更新——工程師會依過時的「可啟用」去版本紀錄頁按啟用而被擋。清單必須接上判斷規則設定的更新訊號。"""
    from frontend import demo_app as ui
    entry = next(v for k, v in ui.app.callback_map.items() if "settings-metrics.children" in k)
    inputs = {(i["id"], i["property"]) for i in entry["inputs"]}
    assert ("policy-refresh", "data") in inputs
