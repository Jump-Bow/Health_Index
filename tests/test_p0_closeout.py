"""P0 收尾（2026-10-07 最終驗收找到的「會誤導使用者」問題）。

每條測試編碼的是「畫面說的話必須和系統實際做的事一致」：最終驗收（修正前後對照、畫面走查、完整性批判）實測到
同一個精靈重建會多開一條同名產線、第②關預告不隨每段筆數重算、比較報告留著與上方矛盾的舊字、時間未標時區差 8 小時、
回退到沒有時區的快照時不要求確認、可以「回退」到目前正在用的版本、待啟用原因只列第一個、啟用後卡片仍寫「還不是現役」。
"""
import pytest
from dash import no_update

from health_index.deploy import demo
from health_index.deploy.assets import AssetStore

from test_replay_workspace import ready, case, preview, apply  # noqa: F401  (pytest fixtures)


def _wizard_ui(monkeypatch, tmp_path):
    from frontend import demo_app as ui
    models, data = tmp_path / "models", tmp_path / "workspace"
    models.mkdir(); data.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(data))
    return ui


def _callback(app, name):
    return next(c for c in app.callback_map.values() if c.get("callback") and c["callback"].__name__ == name)


# ---------------- (1) 同一個精靈重建：沿用剛建立的製程，不另開同名產線 ----------------
def test_rebuild_in_same_wizard_adds_version_not_a_second_line(tmp_path, monkeypatch):
    """WHY（畫面走查 NOT_FIXED）：P0 的文案「每次建模都會留下一個待啟用版本」「請改回全參數…」都在引導使用者回到精靈
    重建；但 mode=new 每按一次「建立模型」就 create_process 一次，實測多出 tep_tp-2，名稱同樣是「反應器甲線」，
    首頁與下拉都分不出是哪一條。同一個精靈內第一次建立製程後，之後的建立要在**同一條**製程新增版本。"""
    ui = _wizard_ui(monkeypatch, tmp_path)
    first = ui._build(1, {"mode": "new"}, "反應器甲線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    created = first[4]
    assert created and created["process_id"] and created["dataset"] == "synthetic"
    # 回到第③關改每段筆數後再按一次建立模型（精靈仍是同一次：wiz-proc 沒變，created 帶著剛建的製程）
    second = ui._build(2, {"mode": "new"}, "反應器甲線", "synthetic", {"range": [0, 300]}, [0, 300], 30, [], [], created)
    store = AssetStore(str(tmp_path / "models" / "registry.json"))
    procs = store.list_processes()
    assert [p["id"] for p in procs] == [created["process_id"]], procs
    versions = sorted(m["version"] for m in store.list_models(created["process_id"]))
    assert versions == [1, 2]
    assert second[3]["process_id"] == created["process_id"] and second[4] == created


def test_rebuild_after_created_line_was_deleted_creates_a_new_one(tmp_path, monkeypatch):
    """WHY：剛建的那條若已被刪除，沿用會把版本加到已刪除的製程上；這時才另建一條（使用者明確刪掉了）。"""
    ui = _wizard_ui(monkeypatch, tmp_path)
    first = ui._build(1, {"mode": "new"}, "甲線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    created = first[4]
    reg = str(tmp_path / "models" / "registry.json")
    demo.delete_process(reg, created["process_id"], by="王工程師", at="2026-10-07T10:00:00+08:00")
    again = ui._build(2, {"mode": "new"}, "甲線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], created)
    assert again[4]["process_id"] != created["process_id"]


def test_wizard_says_which_line_it_will_add_to_and_locks_source(monkeypatch):
    """WHY：使用者要在畫面上知道「再按建立模型會在哪一條加版本」；資料源也要鎖定，否則改了資料源再建，
    同一個精靈又會開出第二條線。新精靈（按「新增製程」或為既有製程建模）時要清掉，不能沿用上一次精靈的製程。"""
    from frontend import demo_app as ui
    created = {"process_id": "tep_tp", "dataset": "tep_tp", "display_name": "反應器甲線"}
    # P1-7 期望改變的 WHY：_wiz_bind 多了兩個輸出（第①關「資料從哪裡來？」的選擇與它的外框）。這條線已建立、資料源已鎖定時，
    # 來源選擇也要藏起來（否則可改選資料版本、再建出第二條線），選擇值不動。原本四個輸出的期望不變。
    value, disabled, name_style, info, source, source_box = ui._wiz_bind({"mode": "new"}, created)
    assert value is no_update and disabled is True and name_style == {"display": "none"}
    assert source is no_update and source_box == {"display": "none"}
    assert "反應器甲線" in str(info) and "新增版本" in str(info) and "不會另開" in str(info)
    assert ui._wiz_bind({"mode": "new"}, None)[1] is False
    cb = _callback(ui.app, "_reset_wiz_created")
    assert {"id": "wiz-proc", "property": "data"} in cb["inputs"]
    assert ui._reset_wiz_created({"mode": "new"}) is None
    assert {"id": "wiz-created", "property": "data"} in _callback(ui.app, "_build")["state"]


def test_rebuild_with_another_source_in_same_wizard_is_refused(tmp_path, monkeypatch):
    """WHY：畫面鎖定了資料源，但後端不能只靠畫面；同一個精靈換了資料源再建，不能默默開第二條同名線。"""
    ui = _wizard_ui(monkeypatch, tmp_path)
    created = ui._build(1, {"mode": "new"}, "甲線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)[4]
    out = ui._build(2, {"mode": "new"}, "甲線", "tep", {"range": [0, 300]}, [0, 300], 60, [], [], created)
    assert out[0] is None and "新增製程" in str(out[1])
    assert len(AssetStore(str(tmp_path / "models" / "registry.json")).list_processes()) == 1


# ---------------- (2) 第②關預告與試算：每段筆數或參數一改就重算／清除 ----------------
def test_fit_plan_preview_recomputes_when_window_or_features_change():
    """WHY（畫面走查 PARTLY）：第②關寫「整段建模、段外 4 段」，第③關把每段筆數改成 200 後文字不變，實際建模卻是
    「前後各半、段外 0 段」。預告必須在每段筆數或參數勾選改變時重算（接成 Input，不是 State）。"""
    from frontend import demo_app as ui
    cb = _callback(ui.app, "_golden_preview")
    for prop in ({"id": "window", "property": "value"}, {"id": "feature-sel", "property": "value"}):
        assert prop in cb["inputs"] and prop not in cb.get("state", [])


def test_fwer_try_says_result_was_cleared(monkeypatch):
    """WHY：試算結果在選段、每段筆數或參數改變後若只是悄悄消失，使用者分不出「還沒試算」與「舊結果已作廢」；
    清除時要明講請重新試算（之前沒有結果時維持空白）。"""
    from types import SimpleNamespace
    from frontend import demo_app as ui
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="window", triggered=[{"value": 200}]))
    assert "重新" in str(ui._fwer_try(None, "tep", "auto", 200, None, [], "試算結果：加強檢查會開"))
    assert ui._fwer_try(None, "tep", "auto", 200, None, [], "") == ""


# ---------------- (3) 比較報告不再出現與上方矛盾的舊字 ----------------
def test_comparison_report_has_no_stale_fwer_wording(case):
    """WHY（批判 overclaim）：比較報告上方寫「候選依自己的訓練段長度判斷，不沿用原模型的設定」，下方卻還是
    「候選模型：沿用設定：未啟用 FWER。」，直接矛盾，還留著英文 FWER。"""
    from frontend.candidate_workspace import comparison_view
    from health_index.deploy.candidate_workspace import CandidateWorkspace
    from test_candidate_workspace import APPROVAL
    old, frame, imported, root = case
    inputs = imported()
    w = CandidateWorkspace(old.root)
    c = w.build_candidate(w.prepare(inputs)['id'], inputs, APPROVAL)
    rendered = str(comparison_view(w.compare(c['id'])))
    assert "沿用設定" not in rendered and "未啟用 FWER" not in rendered and "FWER 使用" not in rendered
    assert "加強檢查" in rendered


# ---------------- (4) 時間一律換成台灣時間並標明，或明確標 UTC ----------------
def test_shown_time_labels_timezone():
    """WHY（畫面走查 PARTLY）：匯入頁講台灣時間，後面卻直接顯示 UTC 原值或去掉時區的字串（執行紀錄 12:57:57 比台灣時間
    慢 8 小時、首頁資料末窗 +00:00），現場很容易看錯 8 小時。有時區 → 換成台灣時間並標明；沒有時區 → 標「未標時區」。"""
    from frontend import workbench as wb
    assert wb.shown_time("2026-02-03T13:59:00+00:00") == "2026-02-03 21:59（台灣時間）"
    assert wb.shown_time("2026-10-07T12:57:57.123+00:00", seconds=True) == "2026-10-07 20:57:57（台灣時間）"
    assert wb.shown_time("2026-01-03 21:59:00") == "2026-01-03 21:59（資料未標時區）"
    assert wb.shown_time(None) is None


def test_home_jobs_and_candidate_times_are_labelled(tmp_path):
    """WHY：首頁「資料末窗」、資料管理執行紀錄、候選的時間輸入框與圖表橫軸都要標明時區；不得出現未標時區又差 8 小時。"""
    from frontend import workbench as wb, candidate_workspace as cw, fleet
    asset = dict(process_id="P", status="healthy", display_name="甲線", dataset="d", area=None, health=0.4538160168,
                 evidence_time="2026-02-03T13:59:00+00:00", workspace_revision=1,
                 version_label="工作區 r1 · 離線回播・效能未驗證")
    home = str(wb.overview(dict(assets=[asset], n_alarm=0), summary=False))
    assert "資料末窗 2026-02-03 21:59（台灣時間）" in home and "+00:00" not in home
    assert "0.454" in home and "0.4538" not in home
    text = str(cw.time_readout("2026-02-02T03:42:00+00:00", "2026-02-02T05:00:00+00:00", None, ""))
    assert "11:42（台灣時間）" in text and "UTC" in text
    assert "台灣時間" in cw.AXIS_TIME_TITLE and "UTC" in cw.AXIS_TIME_TITLE
    rt = dict(current_status="healthy", current_health=0.453816016835226, points=[], n_alarms=0, has_y_mapping=False,
              pending=True, evidence_time="2026-02-03T13:59:00+00:00")
    detail = str(fleet._realtime_view(rt))
    assert "0.454" in detail and "0.4538" not in detail and "21:59（台灣時間）" in detail


def test_job_log_shows_taiwan_time(tmp_path, monkeypatch):
    """WHY：資料管理「最近的執行紀錄」原本顯示 created_at[:19]（UTC 去掉時區），比台灣時間慢 8 小時又沒標。"""
    from dash import Dash
    from frontend import data_workspace as view
    from health_index.deploy.data_workspace import DataWorkspace
    data = tmp_path / "ws"
    monkeypatch.setattr(DataWorkspace, "jobs", lambda self: [dict(
        created_at="2026-10-07T12:57:57.5+00:00", status="complete", error=None, result_id="r1", id="j1")])
    app = Dash(__name__)
    view.register(app, data_dir=str(data), registry_path=str(tmp_path / "registry.json"), models_dir=str(tmp_path))
    catalogs = next(v["callback"].__wrapped__ for v in app.callback_map.values() if v["callback"].__name__ == "catalogs")
    jobs = str(catalogs("data", 0, 0)[4])
    assert "2026-10-07 20:57:57（台灣時間）" in jobs and "12:57:57" not in jobs


# ---------------- (5)(6) 回退：時間無法比較也要確認；不能回退到目前版本；r0 措辭 ----------------
def test_unknown_time_regression_needs_self_check_ack(ready, monkeypatch):
    """WHY（使用者裁決：時間倒退須確認，回退同樣適用；畫面走查實測回退到沒有時區的原始快照倒退了一個月卻沒被攔下）：
    無法比較時間時，系統不知道會不會倒退，就必須由人自行核對並勾選「我已自行核對時間」才能套用。"""
    from frontend import replay_workspace as ui
    w, inputs, root, _, _ = ready
    monkeypatch.setattr('health_index.deploy.demo.score_timeline', lambda *a, **kw: dict(
        all_points=[dict(health_index=.91, raw_alarm=False, persisted_alarm=False, status='ok', reasons=[], start=0, end=20,
                         ts='2026-12-01 00:00:00', evaluated_at='2026-12-01 00:19:00')], window=20))
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    p = preview(w, r, root)
    assert p['time_regression']['comparable'] is False
    with pytest.raises(ValueError, match='自行核對'):
        apply(w, p, root)
    token = ui.plan_token(p, ui.selection(r['id'], 'candidate', 'P', None))
    assert token['time_regression'] is True
    assert '我已自行核對時間' in str(ui.ack_options(p))
    b = w.commit_change(p['id'], root / 'registry.json', root,
                        dict(actor='engineer', note='checked', confirmed=True, ack_time_regression=True))
    assert b['revision'] == 1


def test_cannot_roll_back_to_the_version_in_use(ready):
    """WHY（畫面走查）：可以預覽「回退」到目前正在用的 r1，畫面寫「r1 → … 這是回退」，等於一個沒有變化的變更，
    卻要人填理由、留紀錄，誤導成真的換了版本。"""
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    apply(w, preview(w, r, root), root)
    history = w.history(root / 'registry.json', 'P')
    with pytest.raises(ValueError, match='目前正在使用'):
        w.prepare_change(root / 'registry.json', root, rollback_id=history[0]['id'])


def test_rollback_to_r0_is_labelled_as_original_snapshot(ready):
    """WHY（畫面走查）：回退到 r0（首次切換前封存的原登錄版本）後，首頁標「離線回播・效能未驗證」，看起來像一份沒驗證
    過的新資料；它其實是原登錄模型的封存評分結果。要標「原登錄版本快照・離線回播」，回退選單不能選目前使用中的版本。"""
    from dash import Dash
    from frontend import replay_workspace as ui
    w, inputs, root, _, _ = ready
    r = w.validate(inputs, registry_path=root / 'registry.json', models_dir=root)
    apply(w, preview(w, r, root), root)
    history = w.history(root / 'registry.json', 'P')
    app = Dash(__name__)
    ui.register(app, data_dir=w.root, registry_path=str(root / 'registry.json'), models_dir=str(root))
    current = next(v['callback'].__wrapped__ for v in app.callback_map.values() if v['callback'].__name__ == 'current')
    options = current('P', 0)[1]
    head = next(o for o in options if o['value'] == history[0]['id'])
    assert head.get('disabled') is True and '目前使用中' in head['label']
    r0 = next(o for o in options if o['value'] == history[-1]['id'])
    assert '原登錄版本快照' in r0['label']
    back = w.prepare_change(root / 'registry.json', root, rollback_id=history[-1]['id'])
    assert '原登錄版本快照' in str(ui.preview_view(back))
    w.commit_change(back['id'], root / 'registry.json', root,
                    dict(actor='engineer', note='back', confirmed=True, ack_time_regression=True))
    label = w.asset(root / 'registry.json', 'P')['version_label']
    assert label.startswith('工作區 r2') and '原登錄版本快照・離線回播' in label and '效能未驗證' not in label


# ---------------- (7) 待啟用原因：不得只顯示第一個 ----------------
def test_pending_reasons_are_not_hidden_behind_the_first(monkeypatch):
    """WHY（畫面走查）：把「驗收最少時段數」調高到 10 後，監控設定清單與首頁只寫「時段不夠」，較嚴重的「抓不到偏移」
    被藏起來；版本頁卻同時列出兩個。清單與首頁要附「另有 N 項」。"""
    from frontend import workbench as wb, fleet
    blockers = [dict(code="min_windows", reason="至少要 10 段，這次只有 6 段（誤報未驗證）。", remedy="", data_limited=False),
                dict(code="drift_low", reason="已知偏移的 1 段只抓到 0 段。", remedy="", data_limited=False)]
    monkeypatch.setattr(demo.activation, "activation_blockers", lambda acc, criteria: blockers)
    models = [dict(id="m1", version=1, pending_activation=True, deleted=False, acceptance={})]
    pv = demo._pending_version(models, {"min_windows": 10, "alarm_count": 2})["pending_version"]
    assert pv["more_reasons"] == 1
    for text in (str(wb._pending_next_step(pv)),
                 fleet._pending_text(dict(status="placeholder", pending_version=pv)),
                 str(wb.settings_list([(dict(id="P", display_name="甲線", dataset="d", pending_version=pv), None)]))):
        assert "至少要 10 段" in text and "另有 1 項" in text, text


# ---------------- (8) 啟用成功後，第④關建模結果卡上方不再寫「還不是現役」 ----------------
def test_build_card_head_follows_activation(tmp_path, monkeypatch):
    """WHY（畫面走查）：按「啟用為現役」成功後，同一張卡上方仍寫「已存成待啟用版本…還不是現役」，下方卻寫「已啟用為
    現役」，前後矛盾。卡片標題要依這個版本目前的狀態重畫。"""
    ui = _wizard_ui(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "合成線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    pending = out[3]
    key = {"type": "wizard-build-head", "pid": pending["process_id"], "mid": pending["model_id"]}
    assert "還不是現役" in str(out[1]) and "wizard-build-head" in str(out[1])
    before = str(ui._wizard_build_head(0, None, [key]))
    assert "還不是現役" in before
    demo.activate_model_for_process(ui._REGISTRY, ui._MODELS_DIR, ui._DATA_DIR, pending["model_id"], by="王工程師",
                                    at="2026-10-07T10:00:00+08:00")
    after = str(ui._wizard_build_head(1, None, [key]))
    assert "已啟用為現役" in after and "還不是現役" not in after and "已存成待啟用版本" not in after


# ---------------- (9) 措辭小事 ----------------
def test_policy_messages_sit_by_the_button_and_name_the_range(tmp_path, monkeypatch):
    """WHY（畫面走查）：(1)「未儲存」訊息在第一個儲存鈕下方約 1,800 像素，按了看不到；(2) 輸入 0（數字輸入框超出最小值
    時回傳空值）卻說「必須是數字」，0 本身是數字；(3) 標題「加強檢查門檻（比較樣本段數）（段）」括號重複。"""
    from frontend import demo_app, workbench as wb
    from health_index.deploy import policy
    with pytest.raises(ValueError, match="需介於 1–10080 分鐘"):
        policy.update(tmp_path, "stop_gap_minutes", None, by="王", reason="r")
    with pytest.raises(ValueError, match="需介於 1–10080 分鐘"):
        policy.update(tmp_path, "stop_gap_minutes", 0, by="王", reason="r")
    panel = str(wb.policy_panel(policy.read(tmp_path)))
    assert "（比較樣本段數）（段）" not in panel and "policy-item-feedback" in panel
    monkeypatch.setattr(demo_app, "_DATA_DIR", str(tmp_path))
    keys = list(policy.SETTINGS)
    n = len(keys)
    out = demo_app._policy_save([1] * n, [None] * n, ["王"] * n, ["r"] * n, 0,
                                triggered={"type": "policy-save", "key": "stop_gap_minutes"})
    feedback = out[1]
    assert isinstance(feedback, list) and len(feedback) == n
    assert "未儲存" in str(feedback[0]) and all(f == "" for f in feedback[1:])
    # 面板重畫時按鈕重新掛載（不是新的點擊）：wildcard 輸出必須回 list，回單一 no_update 會讓 Dash 回 500（自測實際發生）
    from types import SimpleNamespace
    monkeypatch.setattr(demo_app, "ctx", SimpleNamespace(triggered_id={"type": "policy-save", "key": "stop_gap_minutes"},
                                                          triggered=[{"value": None}]))
    saved, items = demo_app._policy_save([None] * n, [30] * n, [""] * n, [""] * n, 0)
    assert saved is no_update and items == [no_update] * n


def test_min_windows_wording_matches_setting():
    """WHY（畫面走查）：設定是 0（不設下限）時，報告卻寫「達到目前設定的最少 1 段」，與設定頁對不上。"""
    from health_index.deploy.replay_workspace import _min_windows_check
    ok = _min_windows_check(5, 0)
    assert ok["ok"] and "目前設定不設下限，至少需 1 段可比較" in ok["text"] and "最少 1 段" not in ok["text"]
    bad = _min_windows_check(0, 0)
    assert not bad["ok"] and "目前設定不設下限" in bad["text"]
    assert "達到目前設定的最少 3 段" in _min_windows_check(5, 3)["text"]


def test_wizard_back_and_next_disabled_at_the_ends():
    """WHY（畫面走查）：第 1 關的「上一關」與第 5 關的「下一關」按了沒反應，看起來像壞掉；兩端要停用。"""
    from frontend import demo_app as ui
    assert ui._nav_disabled(1) == (True, False)
    assert ui._nav_disabled(3) == (False, False)
    assert ui._nav_disabled(5) == (False, True)


def test_time_axis_does_not_claim_utc_for_timezone_less_data():
    """WHY（驗證者實測回歸）：回退到 r0 後，內建 TEP 原始快照的時間沒有時區（'2026-01-03 20:00:00'），同一頁的資料末窗
    寫「（資料未標時區）」，圖表橫軸卻寫「UTC；台灣時間＝UTC＋8 小時」，等於叫人對沒有時區的資料自己加 8 小時——正是
    本批要消除的「差 8 小時」誤會。橫軸標題要依資料本身決定：有時區才寫 UTC 與換算，沒有時區就標「資料未標時區」。"""
    import pandas as pd
    from frontend import replay_workspace as rw, candidate_workspace as cw

    def result(ts):
        return dict(points=[dict(timestamp=t, health_index=.9, raw_alarm=False, persisted_alarm=False) for t in ts])

    naive = rw.figure(dict(reference=result(["2026-01-03 20:00:00", "2026-01-03 21:00:00"])))
    title = naive.layout.xaxis.title.text
    assert "UTC" not in title and "8 小時" not in title and "資料未標時區" in title and "視窗序號" in title
    aware = rw.figure(dict(reference=result(["2026-02-03T13:00:00+00:00", "2026-02-03T14:00:00+00:00"])))
    assert "UTC" in aware.layout.xaxis.title.text and "台灣時間" in aware.layout.xaxis.title.text
    # 視窗明細圖與候選圖直接畫快照的 timestamp 欄（pandas 時間欄），同樣不能對沒有時區的欄位宣稱 UTC
    assert "UTC" not in cw.axis_time_title(pd.Series(pd.to_datetime(["2026-01-03 20:00:00"])))
    assert cw.axis_time_title(pd.Series(pd.to_datetime(["2026-01-03 20:00:00"]).tz_localize("UTC"))) == cw.AXIS_TIME_TITLE
    # 全部缺時間戳（只有視窗序號）時也不能宣稱 UTC
    assert "UTC" not in rw.figure(dict(reference=result([None, None]))).layout.xaxis.title.text


def test_data_management_report_axis_follows_data_timezone():
    """WHY：資料管理的檢查報告圖同樣是本批新加的「UTC」橫軸；資料版本可能沒有時區（local_span 對此另有處理），
    沒有時區時不能叫人加 8 小時；有時區（匯入時宣告、存成 UTC）時才標 UTC 與換算。
    期望值改變（TF-3 (c)）：有時區時橫軸直接畫台灣時間、標「台灣時間」（與產線頁、單一時段趨勢圖同口徑）——C10 要拿報告
    對照現場紀錄，差 8 小時會對錯時段。"""
    from frontend import data_workspace as view

    def report(ts, segments=None):
        points = [dict(timestamp=t, end_timestamp=t, health_index=.9, raw_alarm=False, persisted_alarm=False, status="ok",
                       reasons=[], segment=(segments or [0] * len(ts))[i], source_rows=[0, 1]) for i, t in enumerate(ts)]
        result = dict(status="not_triggered", points=points, valid_windows=2, raw_alarm_windows=0, persisted_alarm_windows=0,
                      excluded_rows=0, unavailable_windows=0, settings={}, segments=[])
        return dict(result=result, snapshot=dict(id="s", summary=dict(start=ts[0], end=ts[-1]), mapping={}),
                    model=dict(display_name="甲線", id="m", version=1, sha256="x"), title="報告", limitations="",
                    declaration=dict(machine="M", product="A", actor="王", note="n"))

    def fig(rendered):
        return next(c.figure for c in rendered.children if getattr(c, "figure", None) is not None)

    naive = fig(view.report_view(report(["2026-01-03 20:00:00", "2026-01-03 21:00:00"])))
    assert "UTC" not in naive.layout.xaxis.title.text and "資料未標時區" in naive.layout.xaxis.title.text
    assert list(naive.data[0].x) == ["2026-01-03 20:00:00", "2026-01-03 21:00:00"]  # 沒有時區：照原樣，不猜
    aware = fig(view.report_view(report(["2026-02-03T13:00:00+00:00", "2026-02-03T14:00:00+00:00"], segments=[0, 1])))
    assert aware.layout.xaxis.title.text == "時間（台灣時間）" and "UTC" not in aware.layout.xaxis.title.text
    assert [list(t.x) for t in aware.data] == [["2026-02-03 21:00:00"], ["2026-02-03 22:00:00"]]  # 兩個生產段各畫各的
