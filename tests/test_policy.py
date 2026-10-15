"""2026-10 判斷規則設定（deploy/policy.py）WHY 測試（Rule 9）。

WHY：停機門檻等「人員可修改的判斷規則」會直接改變告警結果。它們必須集中在一處（DATA_DIR/policy.json），
每次修改都留下誰、何時、為什麼；檔案壞掉時必須明講，不能悄悄改回預設值（那等於無聲改了判斷規則），
也不能被下一次儲存覆寫掉（比照第一步 storage 對損壞檔的處理）。評分結果要記下當時用的門檻，事後可追溯。
"""
import json

import pytest

from health_index.deploy import policy


# 期望值改變（P1-0，停機門檻每條線分開設定）：policy.value 不再給停機門檻（要指明是哪條線，結構上杜絕「某處還在讀
# 全系統值」），本檔改用 policy.resolve(…, line=None)["value"]＝全系統預設。要守的意思不變：讀到的是設定檔的值、
# 壞檔要明講。
def _global_gap(data_dir):
    return policy.resolve(data_dir, "stop_gap_minutes", None)["value"]


def test_absent_file_means_documented_defaults_and_creates_nothing(tmp_path):
    """WHY：第一次啟動沒有設定檔是正常狀態，用預設值；但讀取不得建檔（唯讀檢查不改使用者資料）。"""
    state = policy.read(tmp_path)
    item = state["values"]["stop_gap_minutes"]
    assert item["value"] == 30 and item["default"] == 30 and item["is_default"] is True
    assert item["updated_by"] is None and state["version"] == 0 and state["exists"] is False
    assert _global_gap(tmp_path) == 30
    assert not list(tmp_path.iterdir())


def test_update_records_actor_reason_time_and_audit(tmp_path):
    """WHY：修改判斷規則要可稽核：目前值、修改人、修改時間、理由、修改前後都要留下。"""
    state = policy.update(tmp_path, "stop_gap_minutes", "45", by="王工程師", reason="現場確認換線清洗約 40 分鐘",
                          at="2026-10-06T10:00:00+08:00", expected_version=0)
    item = state["values"]["stop_gap_minutes"]
    assert item["value"] == 45 and item["is_default"] is False
    assert item["updated_by"] == "王工程師" and item["updated_at"] == "2026-10-06T10:00:00+08:00"
    assert item["reason"] == "現場確認換線清洗約 40 分鐘"
    assert state["version"] == 1
    audit = state["audit"][-1]
    assert (audit["key"], audit["old"], audit["new"], audit["by"]) == ("stop_gap_minutes", 30, 45, "王工程師")
    assert policy.read(tmp_path)["values"]["stop_gap_minutes"]["value"] == 45
    raw = (tmp_path / policy.POLICY_FILE).read_bytes()
    assert json.loads(raw)["schema_version"] == 1
    assert [p.name for p in tmp_path.iterdir()] == [policy.POLICY_FILE]  # 原子寫入：不留暫存檔


@pytest.mark.parametrize("kwargs, match", [
    (dict(value="45", by="", reason="r"), "姓名"),
    (dict(value="45", by="a", reason="  "), "理由"),
    (dict(value="abc", by="a", reason="r"), "數字"),
    (dict(value="0", by="a", reason="r"), "介於"),
    (dict(value="nan", by="a", reason="r"), "數字"),
    (dict(value="30", by="a", reason="r"), "相同"),
])
def test_invalid_or_unattributed_change_is_refused_and_file_untouched(tmp_path, kwargs, match):
    """WHY：沒有姓名或理由的修改無法稽核；非數字、超出範圍的值會讓切段規則失去意義。被拒時檔案不得產生或改變。"""
    with pytest.raises(ValueError, match=match):
        policy.update(tmp_path, "stop_gap_minutes", kwargs["value"], by=kwargs["by"], reason=kwargs["reason"])
    assert not (tmp_path / policy.POLICY_FILE).exists()


def test_unknown_key_and_concurrent_edit_are_refused(tmp_path):
    """WHY：只能改登記過的規則；兩人同時開著畫面修改時，後送出的人不得無聲蓋掉先送出的人。"""
    with pytest.raises(ValueError, match="未知"):
        policy.update(tmp_path, "made_up", "1", by="a", reason="r")
    policy.update(tmp_path, "stop_gap_minutes", "40", by="甲", reason="r1", expected_version=0)
    with pytest.raises(ValueError, match="已被"):
        policy.update(tmp_path, "stop_gap_minutes", "50", by="乙", reason="r2", expected_version=0)
    assert _global_gap(tmp_path) == 40


@pytest.mark.parametrize("content", ["{broken", "[]", json.dumps({"schema_version": 1, "values": {"stop_gap_minutes": {"value": -5}}}),
                                     json.dumps({"schema_version": 99, "values": {}})])
def test_corrupt_policy_is_loud_never_defaults_and_never_overwritten(tmp_path, content):
    """WHY：設定檔損壞時若當成預設值，停機門檻會被無聲改回 30 分鐘；若允許儲存，會把原紀錄蓋掉。"""
    path = tmp_path / policy.POLICY_FILE
    path.write_text(content, encoding="utf-8")
    with pytest.raises(policy.PolicyUnreadable, match="判斷規則設定檔") as err:
        policy.read(tmp_path)
    assert str(path) in str(err.value) and "不會" in str(err.value)
    with pytest.raises(policy.PolicyUnreadable):
        _global_gap(tmp_path)
    with pytest.raises(policy.PolicyUnreadable):
        policy.update(tmp_path, "stop_gap_minutes", "45", by="a", reason="r")
    assert path.read_text(encoding="utf-8") == content


def test_registry_is_extensible_for_step3_settings():
    """WHY：第三步要加入加強檢查門檻 m、每段計算時間上限、驗收最少時段數、驗收誤報口徑；
    結構必須是「登記一筆設定」就能出現在畫面與稽核中，不必另寫一套存放。"""
    spec = policy.SETTINGS["stop_gap_minutes"]
    assert spec.unit == "分鐘" and spec.default == 30 and "停機" in spec.label
    assert "連續" in spec.help and "掉筆" in spec.help
    # 期望值改變（第三步 3a）：原斷言「只有停機門檻」是第二步當時的範圍；使用者裁決第三步加入四項，
    # 仍要求「只有這五項」，多出未經裁決的規則或漏掉任何一項都應該紅。
    # 期望值改變（P1-M3，監控設計 §9.6）：加入「自動監控間隔」（決定首頁何時提醒停擺與每輪預算，不影響判斷）。
    # 期望值改變（GAP-R1.1.1.2-a，A7 T-DQ9，使用者 10/14 Q2：卡值倍數放判斷規則設定、只能調大）：加入「卡值倍數」，
    # 即時生效（改了自動監控從下一輪起用新值）、預設 2、2～20（調小會讓本來就常停住的儀表被誤判，不開放）。
    assert set(policy.SETTINGS) == {"stop_gap_minutes", "fwer_min_cal_windows", "fwer_max_seconds_per_window",
                                    "acceptance_min_windows", "acceptance_alarm_count", "monitor_interval_minutes",
                                    "stuck_multiplier"}
    spec = policy.SETTINGS["stuck_multiplier"]
    assert (spec.scope, spec.default, spec.minimum, spec.maximum) == ("live", 2, 2, 20)
    assert "暫定" in spec.help and "正常資料" in spec.help


def test_settings_page_panel_explains_each_rule_and_requires_name_and_reason(tmp_path):
    """WHY：使用者要能在「監控設定」頁看懂每條規則的意思與預設值，修改時必須填姓名與理由。"""
    from frontend import workbench as wb
    policy.update(tmp_path, "stop_gap_minutes", "45", by="王工程師", reason="清洗時間", at="2026-10-06T10:00:00+08:00")
    text = str(wb.policy_panel(policy.read(tmp_path)))
    for token in ("判斷規則設定", "停機門檻", "預設 30 分鐘", "目前 45 分鐘", "王工程師", "清洗時間", "姓名", "理由",
                  "已保存的報告", "重新"):
        assert token in text, token
    broken = tmp_path / "x"; broken.mkdir(); (broken / policy.POLICY_FILE).write_text("{bad", encoding="utf-8")
    try:
        policy.read(broken)
    except policy.PolicyUnreadable as exc:
        shown = str(wb.policy_panel(None, error=str(exc)))
    assert "判斷規則設定檔無法讀取" in shown and "policy-save" not in shown  # 損壞時不給儲存按鈕


def test_save_policy_helper_routes_through_audited_update(tmp_path):
    """WHY：畫面上的儲存必須走同一個有稽核的 update，不得另寫檔。"""
    from frontend import workbench as wb
    msg = wb.save_policy(tmp_path, "stop_gap_minutes", 40, "李主任", "改為 40 分鐘", 0)
    assert "已儲存" in msg and _global_gap(tmp_path) == 40
    with pytest.raises(ValueError, match="姓名"):
        wb.save_policy(tmp_path, "stop_gap_minutes", 41, " ", "r", 1)


def test_settings_page_hosts_policy_block_and_save_callback(tmp_path, monkeypatch):
    """WHY：「判斷規則設定」區塊要出現在監控設定頁；儲存走畫面上的姓名與理由，結果寫進 DATA_DIR。"""
    from frontend import demo_app
    assert "policy-panel" in str(demo_app._settings_view())
    monkeypatch.setattr(demo_app, "_DATA_DIR", str(tmp_path))
    refresh, feedback = demo_app._policy_save([1], [45], ["王工程師"], ["清洗 40 分鐘"], 0,
                                              triggered={"type": "policy-save", "key": "stop_gap_minutes"})
    assert "已儲存" in str(feedback) and _global_gap(tmp_path) == 45
    refresh, feedback = demo_app._policy_save([1], [50], [""], ["r"], 1,
                                              triggered={"type": "policy-save", "key": "stop_gap_minutes"})
    assert "姓名" in str(feedback) and _global_gap(tmp_path) == 45


def test_corrupt_policy_stops_scoring_on_home_and_results_instead_of_defaulting(tmp_path, monkeypatch):
    """WHY：設定檔壞掉時，首頁與異常證據若默默改用 30 分鐘，等於無聲改了判斷規則；必須明講並暫停評分。"""
    from frontend import demo_app, workbench as wb
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    ws = tmp_path / "ws"; ws.mkdir()
    (ws / policy.POLICY_FILE).write_text("{bad", encoding="utf-8")
    reg, md = str(tmp_path / "models" / "registry.json"), str(tmp_path / "models")
    p = demo.create_process(reg, display_name="一號線", dataset="synthetic", at="2026-10-06T00:00:00+08:00")
    AssetStore(reg).record_build(p["id"], path="x.joblib", dataset="synthetic", golden_range=[0, 300],
                                 fingerprint_hi=1.0, has_y_health=False, acceptance=None, by="t",
                                 at="2026-10-06T00:00:00+08:00")
    monkeypatch.setattr(demo, "_score_current", lambda *a, **k: pytest.fail("must not score with unreadable policy"))
    ov = demo.assets_overview(reg, md, workspace_dir=str(ws))
    a = ov["assets"][0]
    assert a["status"] == "data_unavailable" and a["policy_error"] and "判斷規則設定檔" in ov["policy_error"]
    assert "判斷規則設定檔無法讀取" in str(wb.overview(ov))
    assert "30 分鐘" not in str(wb.overview(ov))  # 讀不到設定時，口徑說明不得假裝仍是預設 30 分鐘
    monkeypatch.setattr(demo_app, "_DATA_DIR", str(ws))
    monkeypatch.setattr(demo_app.demo, "score_timeline", lambda *a, **k: pytest.fail("must not score"))
    status = demo_app._run("results", {"bundle_path": "unused"}, "A", 4)[0]
    assert "判斷規則設定檔無法讀取" in str(status)
    assert (ws / policy.POLICY_FILE).read_text(encoding="utf-8") == "{bad"


def test_step3_settings_defaults_ranges_scope(tmp_path):
    """T5-9 WHY：這四個值直接改變判定（加強檢查開不開、誤報怎麼算、樣本夠不夠）。存成無意義的值會無聲改規則：
    計法只能是 1（單次）或 2（持續），不能是 3 或 1.5；每項要標明作用範圍（隨模型凍結／啟用當下判斷／即時），
    畫面才寫得出「建立時的值」或「依目前設定」。修改照樣要有稽核。"""
    from frontend import workbench as wb
    s = policy.SETTINGS
    assert (s["fwer_min_cal_windows"].default, s["fwer_max_seconds_per_window"].default,
            s["acceptance_min_windows"].default, s["acceptance_alarm_count"].default) == (8, 2.0, 0, 2)
    # 期望值改變（P1-M3）：新增「自動監控間隔」，即時生效（live）；它不影響判斷，見 policy.OPS_KEYS。
    # 期望值改變（A7，GAP-R1.1.1.2-a）：新增「卡值倍數」，即時生效（live；自動監控從下一輪起用新值），而且會影響評分結果
    # （不在 OPS_KEYS：要列進「建模當時 vs 目前」的差異）。
    assert {k: v.scope for k, v in s.items()} == {
        "stop_gap_minutes": "live", "fwer_min_cal_windows": "model", "fwer_max_seconds_per_window": "model",
        "acceptance_min_windows": "decision", "acceptance_alarm_count": "decision", "monitor_interval_minutes": "live",
        "stuck_multiplier": "live"}
    assert "stuck_multiplier" not in policy.OPS_KEYS
    for bad, match in (("3", "介於"), ("1.5", "整數")):
        with pytest.raises(ValueError, match=match):
            policy.update(tmp_path, "acceptance_alarm_count", bad, by="a", reason="r")
        assert not (tmp_path / policy.POLICY_FILE).exists()
    with pytest.raises(ValueError, match="整數"):
        policy.update(tmp_path, "fwer_min_cal_windows", "7.5", by="a", reason="r")
    state = policy.update(tmp_path, "acceptance_alarm_count", "1", by="王工程師", reason="改用單次口徑",
                          at="2026-10-06T10:00:00+08:00")
    assert state["values"]["acceptance_alarm_count"]["value"] == 1
    assert state["audit"][-1]["key"] == "acceptance_alarm_count" and state["audit"][-1]["by"] == "王工程師"
    assert policy.update(tmp_path, "fwer_max_seconds_per_window", "0.5", by="a", reason="r")[
        "values"]["fwer_max_seconds_per_window"]["value"] == 0.5
    snap = policy.snapshot(tmp_path, at="2026-10-06T11:00:00+08:00", line=None)  # P1-0：必須指明線（這裡沒有線）
    assert snap["version"] == 2 and snap["taken_at"] == "2026-10-06T11:00:00+08:00"
    assert snap["values"]["acceptance_alarm_count"] == 1 and set(snap["values"]) == set(s)
    text = str(wb.policy_panel(policy.read(tmp_path)))
    for token in ("加強檢查門檻", "驗收最少時段數", "驗收誤報計法", "持續告警", "單次超標",
                  "加強檢查的兩項設定只影響之後建立的模型", "不會重算已建模型的驗收數字"):
        assert token in text, token
