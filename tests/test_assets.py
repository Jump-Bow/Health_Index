"""增量7 模型 registry WHY 測試（Rule 9）：製程/模型解耦的不變式與生命週期。

編碼紅隊揪出的不變式——這些測試在 registry 退回「檔名綁死/版本碰撞/孤兒事件/軟刪除刪檔」時必須失敗。
"""

import json

import pytest

from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore


def _store(tmp_path):
    return AssetStore(str(tmp_path / "registry.json"))


def test_create_process_is_placeholder(tmp_path):
    """建立製程＝placeholder：無現役模型、未刪、版本計數從 1 起。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="合成製程 A", dataset="synthetic", by="王工")
    assert p["current_model_id"] is None and p["deleted"] is False and p["next_version"] == 1
    assert p["dataset"] == "synthetic" and p["display_name"] == "合成製程 A"
    assert s.list_processes() and s.list_processes()[0]["id"] == p["id"]
    # log 存取：建製程入稽核
    assert any(a["action"] == "create_process" and a["actor"] == "王工" for a in s.audit_log())


def test_dataset_must_be_registered(tmp_path):
    """dataset 必須 ∈ registry.available()（否則總覽會默默全紅）——不存在即 fail loud。"""
    s = _store(tmp_path)
    with pytest.raises(ValueError):
        s.create_process(display_name="X", dataset="不存在的資料集_xyz")


def test_build_sets_current_and_versions_monotonic(tmp_path):
    """record_build：首版 current 指它(build_model)；第二版 current 指新版(swap_model)；版本單調。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 600], fingerprint_hi=0.9)
    assert m1["version"] == 1 and s.get_process(p["id"])["current_model_id"] == m1["id"]
    assert s.current_model(p["id"])["id"] == m1["id"]
    m2 = s.record_build(p["id"], path="A__v2.joblib", dataset="synthetic", golden_range=[0, 700], fingerprint_hi=0.92)
    assert m2["version"] == 2 and s.get_process(p["id"])["current_model_id"] == m2["id"]
    acts = [a["action"] for a in s.audit_log(p["id"])]
    assert "build_model" in acts and "swap_model" in acts  # v1=build, v2=swap


def test_version_counter_no_collision_after_delete(tmp_path):
    """刪最高版後再建：version 由單調計數器給，不重用→不碰撞 id/path（紅隊 RT-1#2）。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    m2 = s.record_build(p["id"], path="A__v2.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    s.soft_delete_model(m2["id"])
    m3 = s.record_build(p["id"], path="A__v3.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    assert m3["version"] == 3 and m3["id"] != m2["id"] and m3["path"] != m2["path"]


def test_soft_delete_current_model_falls_back(tmp_path):
    """軟刪現役模型→current 退回同製程最高版未刪；無則 null。current 永不指向已刪（不變式）。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    m2 = s.record_build(p["id"], path="A__v2.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    s.soft_delete_model(m2["id"], reason="過擬合")
    cur = s.get_process(p["id"])["current_model_id"]
    assert cur == m1["id"]  # 退回 v1
    s.soft_delete_model(m1["id"])
    assert s.get_process(p["id"])["current_model_id"] is None  # 全刪→無現役
    assert any(a["action"] == "delete_model" for a in s.audit_log(p["id"]))


def test_soft_delete_never_touches_bundle_file(tmp_path):
    """軟刪除絕不刪 .joblib（歷史頁要能重放；紅隊 RT-1#8）——store 只翻旗標，不碰檔案系統。"""
    bundle = tmp_path / "A__v1.joblib"
    bundle.write_text("dummy")
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    s.soft_delete_model(m1["id"])
    assert bundle.exists()  # 檔仍在


def test_deleted_hidden_but_in_history(tmp_path):
    """軟刪除製程：list_processes 預設不列（完全隱藏），但 history/include_deleted 仍可見（log存取）。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    s.soft_delete_process(p["id"], reason="停用")
    assert all(x["id"] != p["id"] for x in s.list_processes())            # 總覽隱藏
    assert any(x["id"] == p["id"] for x in s.list_processes(include_deleted=True))
    hist = s.history(p["id"])
    assert hist["process"]["deleted"] is True and len(hist["models"]) == 1
    assert any(a["action"] == "delete_process" for a in hist["audit"])


def test_delete_process_closes_orphan_incidents(tmp_path):
    """軟刪製程強制關閉其 active incidents（解孤兒：否則虛報 open/MTTR/ROI；紅隊一致）。"""
    inc_path = str(tmp_path / "inc.json")
    store = IncidentStore(inc_path)
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    store.open_incident(product=p["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x1")
    assert store.stats()["active"] == 1
    s.soft_delete_process(p["id"], reason="停用", incident_store=store)
    assert store.stats()["active"] == 0  # 孤兒已關
    closed = store.list(product=p["id"])[0]
    assert closed["status"] == "closed" and closed["close_reason"] == "process_deleted"


def test_restore_process(tmp_path):
    """還原製程（入口在歷史頁，呼應『完全隱藏只在歷史可見』）。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    s.soft_delete_process(p["id"], reason="誤刪")
    s.restore_process(p["id"])
    assert any(x["id"] == p["id"] for x in s.list_processes())
    assert any(a["action"] == "restore_process" for a in s.audit_log(p["id"]))


def test_id_slug_from_chinese_name_and_dedup(tmp_path):
    """id 由 display_name slug（中文落空→退回 dataset）+ 衝突去重；中文名不入路徑（紅隊 RT-1#9）。"""
    s = _store(tmp_path)
    p1 = s.create_process(display_name="反應器", dataset="synthetic")
    p2 = s.create_process(display_name="反應器", dataset="synthetic")  # 同名
    assert p1["id"] != p2["id"]  # 去重
    assert all(c.isalnum() or c in "-_" for c in p1["id"])  # ascii-safe（可入路徑）


def test_persists_across_instances(tmp_path):
    """持久化：新 AssetStore 實例讀同檔得同狀態（原子寫入後可重啟）。"""
    path = str(tmp_path / "registry.json")
    s1 = AssetStore(path)
    p = s1.create_process(display_name="A", dataset="synthetic")
    s1.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    s2 = AssetStore(path)
    assert s2.get_process(p["id"])["current_model_id"] is not None
    assert json.load(open(path, encoding="utf-8"))["schema_version"] == 1


def test_acceptance_snapshot_in_history(tmp_path):
    """歷史頁每版含 acceptance 快照（工程師判 rollback 依據；紅隊 RT-3）。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    acc = {"passed": True, "holdout_golden_fpr": 0.02, "drift_recall": 0.8, "verdict": "通過"}
    s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1],
                   fingerprint_hi=0.9, acceptance=acc)
    m = s.history(p["id"])["models"][0]
    assert m["acceptance"]["passed"] is True and m["acceptance"]["holdout_golden_fpr"] == 0.02


def test_truncated_registry_or_events_fail_loud_and_keep_bytes(tmp_path):
    """T30 WHY（P0-3 底線）：原本 registry 損壞＝空名冊，新增一條線就把所有產線紀錄蓋掉；
    事件檔損壞同理。損壞時必須拋錯、未做任何更動，整個 P0-3 設計以此為前提。"""
    from health_index.deploy.assets import RegistryUnreadable
    from health_index.deploy.events import IncidentsUnreadable
    s = _store(tmp_path)
    s.create_process(display_name="Line A", dataset="synthetic")
    reg = tmp_path / "registry.json"
    reg.write_bytes(reg.read_bytes()[:30])
    raw = reg.read_bytes()
    with pytest.raises(RegistryUnreadable, match="未做任何更動"):
        s.create_process(display_name="Line B", dataset="synthetic")
    assert reg.read_bytes() == raw
    inc = IncidentStore(str(tmp_path / "incidents.json"))
    inc.open_incident(product="a", window=[0, 1], health=0.2, confidence=0.9, top_cause="x")
    path = tmp_path / "incidents.json"
    path.write_bytes(path.read_bytes()[:20])
    raw = path.read_bytes()
    with pytest.raises(IncidentsUnreadable, match="未做任何更動"):
        inc.open_incident(product="b", window=[0, 1], health=0.2, confidence=0.9, top_cause="x")
    assert path.read_bytes() == raw


# ---------------- 2026-10 第三步 3c：建模與啟用分開（D2；設計 step3 §6.1）----------------

def _acc(ok=True):
    """最小的新格式（schema 2）驗收紀錄：ok＝段外 4 段 0 次持續告警；否則段外 39 段 24 段持續告警（下限 47%）。"""
    out = dict(source="truth_normal", rows=300, windows=5, not_applicable=0, unavailable=0, scored=5, eligible=4,
               single=0, persistent=0, events=0)
    if not ok:
        out.update(windows=42, scored=42, eligible=39, single=31, persistent=24, events=5)
    inside = dict(source="holdout_in_selection", rows=300, windows=5, not_applicable=0, unavailable=0, scored=5,
                  eligible=4, single=0, persistent=0, events=0)
    return {"available": True, "schema": 2, "window": 60, "persistence_k": 2, "holdout_golden_fpr": 0.0,
            "groups": {"inside": inside, "outside": out}, "primary_group": "outside",
            "drift": dict(windows=5, scored=5, single=5, eligible=4, persistent=4), "drift_recall": 1.0,
            "recall_ok": True, "y_fpr_ok": None}


_CRIT = {"min_windows": 0, "alarm_count": 2}


def _pending(s, pid, v, ok=True):
    return s.record_build(pid, path=f"A__v{v}.joblib", dataset="synthetic", golden_range=[0, 1],
                          fingerprint_hi=0.9, acceptance=_acc(ok), activate=False, by="建模者")


def test_pending_build_does_not_change_current(tmp_path):
    """T6-1 WHY（使用者裁決 D2）：證據不足的模型可以存成候選，但不能設為現役；建模若仍隱含「設為現役」，
    首頁、產線明細與異常證據就會用一個沒通過啟用關卡的模型。待啟用版本必須不動 current、留下 build_pending 稽核。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    m2 = _pending(s, p["id"], 2)
    assert m2["pending_activation"] is True and m2["version"] == 2
    assert s.get_process(p["id"])["current_model_id"] == m1["id"]
    q = s.create_process(display_name="B", dataset="synthetic")
    _pending(s, q["id"], 1)
    assert s.current_model(q["id"]) is None  # 新製程只有待啟用版本：沒有現役
    audit = [a for a in s.audit_log(p["id"]) if a["model_id"] == m2["id"]]
    assert [a["action"] for a in audit] == ["build_pending"] and "待啟用" in audit[0]["detail"]


def test_recompute_never_selects_pending(tmp_path):
    """T6-2 WHY（新不變式）：current 永遠不指向待啟用版本。刪掉現役 v1 時，舊的「取最高版未刪」會把待啟用 v2
    悄悄推上現役——等於繞過啟用關卡。還原製程也一樣不能選到它。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    _pending(s, p["id"], 2)
    s.soft_delete_model(m1["id"])
    assert s.get_process(p["id"])["current_model_id"] is None
    s.soft_delete_process(p["id"])
    s.restore_process(p["id"])
    assert s.get_process(p["id"])["current_model_id"] is None


def test_legacy_registry_without_pending_field(tmp_path):
    """T6-3 WHY：舊 registry 沒有 pending_activation 欄位，舊模型都是「建好就設為現役」；讀進來現役不能變，
    也不能被當成待啟用版本再啟用一次（重複寫入啟用紀錄、亂改現役）。"""
    path = tmp_path / "registry.json"
    s = AssetStore(str(path))
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    d = json.loads(path.read_text(encoding="utf-8"))
    for m in d["models"]:
        m.pop("pending_activation", None)
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    s2 = AssetStore(str(path))
    assert s2.current_model(p["id"])["id"] == m1["id"]
    with pytest.raises(ValueError, match="只有待啟用的版本可以啟用"):
        s2.activate_model(m1["id"], by="王工", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)


def test_activate_is_gated_in_registry_layer(tmp_path):
    """T6-4 WHY：關卡若只放在畫面（按鈕停用），任何其他呼叫端（工具、舊畫面、腳本）都能把不合格的版本設為現役。
    關卡在 registry 層：有原因 → ActivationBlocked、檔案一個位元組都不變；沒填啟用人 → 拒絕；
    criteria 必填（沒有預設值，呼叫端不能默默用寬鬆條件）；通過 → current 改變，稽核記下啟用人、理由與條件。"""
    from health_index.deploy.assets import ActivationBlocked
    path = tmp_path / "registry.json"
    s = AssetStore(str(path))
    p = s.create_process(display_name="A", dataset="synthetic")
    bad = _pending(s, p["id"], 1, ok=False)
    before = path.read_bytes()
    with pytest.raises(ActivationBlocked) as exc:
        s.activate_model(bad["id"], by="王工", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)
    assert [b["code"] for b in exc.value.blockers] == ["fpr_high_outside"] and "基準段外" in str(exc.value)
    assert isinstance(exc.value, ValueError) and path.read_bytes() == before
    good = _pending(s, p["id"], 2)
    with pytest.raises(ValueError, match="啟用人"):
        s.activate_model(good["id"], by="  ", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)
    with pytest.raises(TypeError):
        s.activate_model(good["id"], by="王工", at="2026-10-07T10:00:00+08:00")  # criteria 必填
    with pytest.raises(ActivationBlocked):  # 依目前設定的最少時段數判斷，不是建模當時的
        s.activate_model(good["id"], by="王工", at="2026-10-07T10:00:00+08:00",
                         criteria={"min_windows": 30, "alarm_count": 2})
    rec = s.activate_model(good["id"], by="王工", at="2026-10-07T10:00:00+08:00", note="主管核可", criteria=_CRIT)
    assert rec["pending_activation"] is False and rec["activated_by"] == "王工"
    assert rec["activation_criteria"] == _CRIT and rec["activation_note"] == "主管核可"
    assert s.get_process(p["id"])["current_model_id"] == good["id"]
    act = next(a for a in s.audit_log(p["id"]) if a["action"] == "activate_model")
    assert act["actor"] == "王工" and "主管核可" in act["detail"] and "最少 0 段" in act["detail"]
    assert "持續告警" in act["detail"]


def test_current_is_highest_activated_and_never_silently_changes(tmp_path):
    """T6-9 WHY（相容紅隊 M1）：現役＝同製程「最高版、已啟用、未刪除」。若允許在 v3 已是現役時啟用較舊的 v2，
    之後刪一個不相干的版本，重算就會把現役從 v2 悄悄換回 v3。所以較舊的待啟用版本不能啟用；
    啟用 v3 後刪 v1，現役仍是 v3（現役只因明確動作改變）。"""
    s = _store(tmp_path)
    p = s.create_process(display_name="A", dataset="synthetic")
    m1 = s.record_build(p["id"], path="A__v1.joblib", dataset="synthetic", golden_range=[0, 1], fingerprint_hi=0.9)
    m2 = _pending(s, p["id"], 2)
    m3 = _pending(s, p["id"], 3)
    s.activate_model(m3["id"], by="王工", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)
    with pytest.raises(ValueError, match="較新的 v3 已是現役"):
        s.activate_model(m2["id"], by="王工", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)
    s.soft_delete_model(m1["id"])
    assert s.get_process(p["id"])["current_model_id"] == m3["id"]
    s.soft_delete_model(m3["id"])  # 刪掉現役：退回最高版「已啟用」未刪（v1 已刪、v2 待啟用）→ 無現役
    assert s.get_process(p["id"])["current_model_id"] is None


def test_activate_refuses_deleted_version_or_deleted_process(tmp_path):
    """WHY（設計 §6.1；新不變式「current 永不指向已刪除」）：已刪除的版本或已刪除製程的待啟用版本若能啟用，
    current_model_id 會指向一個已刪除的東西——首頁、產線明細拿它評分，刪除就形同沒刪。要在 registry 層拒絕，
    檔案一個位元組都不變（任何呼叫端都繞不過）。"""
    path = tmp_path / "registry.json"
    s = AssetStore(str(path))
    p = s.create_process(display_name="A", dataset="synthetic")
    gone = _pending(s, p["id"], 1)
    s.soft_delete_model(gone["id"])
    before = path.read_bytes()
    with pytest.raises(ValueError, match="v1 已刪除，不能啟用"):
        s.activate_model(gone["id"], by="王工", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)
    assert path.read_bytes() == before
    q = s.create_process(display_name="B", dataset="synthetic")
    orphan = _pending(s, q["id"], 1)
    s.soft_delete_process(q["id"])
    before = path.read_bytes()
    with pytest.raises(ValueError, match="已刪除，不能啟用（請先還原）"):
        s.activate_model(orphan["id"], by="王工", at="2026-10-07T10:00:00+08:00", criteria=_CRIT)
    assert path.read_bytes() == before and s.get_process(q["id"])["current_model_id"] is None
