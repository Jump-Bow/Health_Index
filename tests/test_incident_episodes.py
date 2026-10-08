"""P1-2 異常期間與去重（監控設計批次 2，§7.1–§7.3）WHY 測試（Rule 9）。

WHY：待辦要對應「一段持續異常」。審查報告實測：舊做法同一條線同時只會有一件未結案、所有告警窗都塞進去
（7 段被正常資料隔開的持續異常只開 1 件，代表時間甚至落在中間換線的 B 段）；換模型重看就用新的 evidence_id
再開一件；關過的案只要重看就可能被當成「關案後仍異常」。這些測試在上述任一情況回來時必須失敗。
"""
import json
import threading
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

import pytest

from health_index.deploy import episodes
from health_index.deploy.events import IncidentStore

_T0 = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
_NOW = "2026-10-08T09:00:00+08:00"
_W = 4  # 每窗 4 列、每列 1 分鐘


def _ts(row):
    return (_T0 + timedelta(minutes=row)).isoformat()


def _timeline(pattern, *, k=2, health=None, model="v2", start_row=0, w=_W, n_rows=None):
    """依字元串造一份 score_timeline 形狀的結果（每字元一窗；與 poll_once 同樣的連續計數）。

    N＝正常、A＝超標、U＝無法判讀、X＝不評分（換產品／停機，進 excluded_windows）、|＝之後換新段號。
    ``w``＝窗長（列）；``n_rows``＝這份資料共有幾列（給了就像 score_timeline 一樣帶 ``data_until_ts／row``＝讀到的
    最後一列，尾端湊不滿一窗的列也算讀過）。"""
    pts, excluded, seg, cons, i = [], [], 0, 0, 0
    for ch in pattern.replace(" ", ""):
        if ch == "|":
            seg += 1
            cons = 0
            continue
        s = start_row + i * w
        i += 1
        base = dict(start=s, end=s + w, ts=_ts(s), evaluated_at=_ts(s + w - 1))
        if ch == "X":
            excluded.append(dict(start=s, end=s + w, reason="product_change", ts=_ts(s), end_ts=_ts(s + w - 1)))
            cons = 0
            seg += 1  # 換產品之後回來的 A 是新段
            continue
        if ch == "U":
            cons = 0
            pts.append(dict(base, health_index=None, confidence=None, raw_alarm=None, persisted_alarm=False,
                            consecutive=0, status="unavailable", segment=seg, region="other", evidence_id=f"{model}-{s}",
                            spe_mean=None, gsi_mean=None, data_product="A", segment_start_ts=_ts(0)))
            continue
        raw = ch == "A"
        cons = cons + 1 if raw else 0
        h = (health or {}).get(s, 0.3 if raw else 0.95)
        pts.append(dict(base, health_index=h, confidence=0.9, raw_alarm=raw, persisted_alarm=cons >= k,
                        consecutive=cons, status="alarm" if cons >= k else ("pending" if raw else "healthy"),
                        segment=seg, region="other", evidence_id=f"{model}-{s}", spe_mean=1.0, gsi_mean=0.5,
                        data_product="A", segment_start_ts=_ts(0)))
    tl = dict(product="A", model_version=model, points=pts, all_points=pts, excluded_windows=excluded,
              n_alarms=sum(p["persisted_alarm"] for p in pts), window=w)
    if n_rows is not None:
        assert n_rows >= start_row + i * w
        tl.update(data_until_ts=_ts(n_rows - 1), data_until_row=n_rows)
    return tl


def _eps(pattern, **kw):
    tl = _timeline(pattern, **kw)
    return episodes.incident_episodes(episodes.timeline_points(tl), "process")


# ---------------- §7.1 純函式 ----------------

def test_i1_seven_separated_runs_are_seven_episodes_with_full_lifecycle():
    """I1 WHY（P1-1 驗收）：7 段被正常資料隔開的持續異常＝7 件，每件要有開始、確認、最後超標、解除時間。
    舊做法同線只會有一件未結案，第 2～7 段全被塞進第 1 件。"""
    eps = _eps("N" + "AAAN" * 7)
    assert len(eps) == 7
    for n, ep in enumerate(eps):
        first = 1 + 4 * n  # 每段第一個 A 的窗序
        assert ep["start_ts"] == datetime.fromisoformat(_ts(first * _W)).astimezone(timezone.utc).isoformat()
        assert ep["confirmed_ts"] == datetime.fromisoformat(_ts((first + 1) * _W + _W - 1)).isoformat()
        assert ep["last_seen_ts"] == datetime.fromisoformat(_ts((first + 2) * _W + _W - 1)).isoformat()
        assert ep["cleared_ts"] == datetime.fromisoformat(_ts((first + 3) * _W + _W - 1)).isoformat()
        assert ep["end_reason"] == "cleared" and ep["signal"] == "cleared"


def test_i2_episode_ends_at_product_change_and_never_spans_b():
    """I2 WHY（報告 §3.3）：A（異常）→B→A（仍異常）要 2 件，且沒有一件的期間落在 B——舊做法的代表時間落在 B。
    換產品不是「已解除」，所以第一件的結束原因是分段而不是解除。"""
    tl = _timeline("NAAA XX AAAN")
    eps = episodes.incident_episodes(episodes.timeline_points(tl), "process")
    assert len(eps) == 2
    b0 = datetime.fromisoformat(tl["excluded_windows"][0]["ts"])
    b1 = datetime.fromisoformat(tl["excluded_windows"][-1]["end_ts"])
    for ep in eps:
        lo, hi = datetime.fromisoformat(ep["start_ts"]), datetime.fromisoformat(ep["last_seen_ts"])
        assert hi < b0 or lo > b1, ep
        assert not (b0 <= datetime.fromisoformat(ep["worst"]["ts"]) <= b1)
    assert eps[0]["end_reason"] == "segment_end" and eps[0]["cleared_ts"] is None
    assert eps[1]["end_reason"] == "cleared"


def test_segment_change_without_excluded_window_also_ends_episode():
    """WHY：停機缺口剛好落在窗邊界時沒有不評分的窗，只看得到段號改變；仍要結束期間，不能把停機前後接成一件。"""
    eps = _eps("NAAA|AAAN")
    assert len(eps) == 2 and eps[0]["end_reason"] == "segment_end"


def test_unavailable_window_does_not_split_an_episode():
    """WHY（D-20、P1-4）：一格壞值不能把一段持續異常拆成兩件；記下被打斷幾窗。runner.alarm_episodes 在這裡會結束
    （兩者口徑不同，docstring 互註）。"""
    eps = _eps("NAAAUAAAN")
    assert len(eps) == 1
    assert eps[0]["interrupted_windows"] == 1 and eps[0]["n_alarm_windows"] == 6


def test_single_alarms_broken_by_unavailable_never_open_an_episode():
    """WHY（第四步 Q3：計數規則不改）：「單次超標→無法判讀→單次超標」從未持續，不開案。"""
    assert _eps("NAUAUAN") == []


def test_episode_start_is_first_alarm_after_last_count_reset():
    """WHY：期間的開始＝最近一次計數重置之後第一個超標窗（與 poll_once 的連續計數一致），不是確認那一窗。"""
    ep = _eps("NNAAAN")[0]
    assert ep["start_row"] == 2 * _W and ep["confirmed_row"] == 4 * _W and ep["last_seen_row"] == 5 * _W


def test_episode_start_never_precedes_an_unavailable_reset():
    """WHY（§7.1：開始＝最近一次計數重置之後第一個超標窗）：無法判讀的窗是計數重置事件。「超標、無法判讀、超標、
    超標」的期間要從中斷之後那一窗開始；若不清掉中斷前的超標窗，開始時間會被拉到中斷之前，待辦寫的異常期間比
    系統實際確認的連續超標還早。"""
    [ep] = _eps("NAUAAN")
    assert ep["start_row"] == 3 * _W and ep["confirmed_row"] == 5 * _W
    assert ep["n_alarm_windows"] == 2


def test_direction_sign_matches_window_mean_above_or_below_baseline():
    """WHY（I19／§7.3）：卡片寫「偏高」或「偏低」會把現場導向要查的方向；正負號反了，工程師會去找相反的原因。
    z＝(該窗平均 − 正常基準平均)／正常基準標準差：窗平均高於基準 → 正、寫「高於」；低於 → 負、寫「低於」。"""
    import numpy as np
    mean, std = np.array([10.0, 0.0]), np.array([2.0, 1.0])
    up = episodes.direction_of(mean, std, np.array([[17.0, 0.0], [17.0, 0.0]]), 0, variable="TI101")
    down = episodes.direction_of(mean, std, np.array([[3.0, 0.0], [5.0, 0.0]]), 0, variable="TI101")
    assert up["z"] == 3.5 and "高於" in up["text"] and "3.5" in up["text"]
    assert down["z"] == -3.0 and "低於" in down["text"] and "3.0" in down["text"]


def test_i19_direction_text_says_relationship_changed_when_value_itself_is_normal():
    """I19 WHY：隱性多變量偏移時排名第一的參數常常本身不偏；|z|<1 時寫「偏高 0.2 個波動」會誤導現場去查錯方向。"""
    small = episodes.direction_text({"variable": "TI101", "z": 0.2})
    big = episodes.direction_text({"variable": "TI101", "z": -3.2})
    assert "關係改變" in small and "高於" not in small and "低於" not in small
    assert "低於" in big and "3.2" in big


def test_timezone_unification_naive_is_local_and_aware_is_converted():
    """WHY（§7.1）：示範資料與舊案時間不帶時差、資料流帶時差；比較前要統一成 UTC，否則同一時刻差 8 小時。"""
    naive = "2026-01-05 08:00:00"
    expect = datetime(2026, 1, 5, 8, 0).astimezone().astimezone(timezone.utc)
    assert episodes.to_utc(naive) == expect
    assert episodes.to_utc("2026-01-05T08:00:00+08:00") == datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
    assert episodes.to_utc(None) is None and episodes.to_utc("NaT") is None


# ---------------- §7.2 upsert_episode ----------------

_LINE = {"id": "a-line", "created_at": "2026-01-01T00:00:00+08:00", "display_name": "A 線"}


def _until(pattern, **kw):
    """這份時間線評到的最後資料時間（UTC ISO）＝證據的 data_until_ts（after_close 的基準）。"""
    n = len(pattern.replace(" ", "").replace("|", ""))
    return _ts(kw.get("start_row", 0) + n * _W - 1)  # 最後一窗的最後一列（與正式程式各自算，不互相抄）


def _upsert(store, ep, *, model="v2", health=None, severity="warning", top="TI101", layers=1, line=_LINE,
            now=_NOW, alive=None, kind="process", until=None, until_row=None):
    h = ep["worst"]["health_index"] if health is None else health
    ev = {"key": f"static|{model}|ds", "model_version": model, "worst": {"start": ep["worst"]["start"],
                                                                         "end": ep["worst"]["end"]}}
    if until is not None:
        ev["data_until_ts"] = until
    if until_row is not None:
        ev["data_until_row"] = until_row
    return store.upsert_episode(line=line, kind=kind, episode=ep, evidence=ev, severity=severity, health=h,
                                confidence=0.9, top_cause=top, top_contributors=[[top, 0.8]],
                                direction={"variable": top, "z": 2.0}, n_layers_consistent=layers,
                                data_product="A", source_mode="static", model_version=model, now=now,
                                display_name=line["display_name"], line_alive=alive,
                                stop_gap={"minutes": 30, "source": "global", "policy_version": 0})


def test_i1_upserting_seven_episodes_opens_seven_incidents(tmp_path):
    """I1 WHY：同一條線同時可以有多件未結案（以資料時間區分），不再「同線只有一件 open」。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    outcomes = [_upsert(s, ep)[1] for ep in _eps("N" + "AAAN" * 7)]
    assert outcomes == ["created"] * 7 and len(s.list()) == 7


def test_i13_opened_incident_has_fields_needed_for_notification_and_traceability(tmp_path):
    """I13 WHY：日後 SMTP 通知（P2-6）與停機門檻可追溯（stopgap §3.3 #6）都需要這些欄位，開案當下就要存。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, outcome = _upsert(s, _eps("NAAAN")[0])
    assert outcome == "created"
    assert rec["line"]["display_name"] == "A 線" and rec["line"]["created_at"] == _LINE["created_at"]
    assert rec["data_product"] == "A" and rec["direction"] == {"variable": "TI101", "z": 2.0}
    for key in ("start_ts", "segment_start_ts", "confirmed_ts", "last_seen_ts"):
        assert rec["episode"][key], key
    assert rec["stop_gap"] == {"minutes": 30, "source": "global", "policy_version": 0}
    assert rec["signal"] == "cleared" and rec["source_mode"] == "static"
    assert rec["late_detection_s"] > 0
    assert [h["action"] for h in rec["history"]] == ["system_open"]


def test_i3_new_model_rescoring_same_closed_period_merges_without_red_frame(tmp_path):
    """I3（改寫）WHY（P1-2）：v2 開案、關案後，v3 重評同一段歷史——件數不變、證據兩筆、歷程 system_merge，
    而且 after_close 不增加：重評同一段歷史不代表關案後問題仍在，紅框只給關案後的新資料。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, _ = _upsert(s, _eps("NAAAAN")[0], model="v2")
    s.close(rec["id"], note="已處置", by="乙", at=_NOW)
    rec2, outcome = _upsert(s, _eps("NAAAAN", model="v3")[0], model="v3", health=0.1, severity="critical",
                            top="FI202")
    assert outcome == "merged" and len(s.list()) == 1
    assert rec2["status"] == "closed" and len(rec2["evidence"]) == 2
    assert rec2["history"][-1]["action"] == "system_merge"
    assert rec2["after_close"]["count"] == 0
    assert rec2["severity"] == "warning" and rec2["top_cause"] == "TI101"  # 已關案不改嚴重度與主因
    assert rec2["status_rev"] == rec["status_rev"] + 1  # 只有人的關案動作 +1，系統併入不動


def test_i3b_later_data_in_same_period_after_close_raises_red_frame_but_does_not_reopen(tmp_path):
    """I3b WHY：關案之後同一段異常的更晚資料仍在超標，才要提醒「請考慮重開」；但不自動重開（人決定）。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, _ = _upsert(s, _eps("NAAA")[0])
    s.close(rec["id"], note="已處置", by="乙", at=_NOW)
    rec2, outcome = _upsert(s, _eps("NAAAAAA")[0])
    assert outcome == "merged" and rec2["status"] == "closed" and len(s.list()) == 1
    assert rec2["after_close"]["count"] == 3
    assert rec2["after_close"]["last_ts"] == rec2["episode"]["last_seen_ts"]
    again, outcome2 = _upsert(s, _eps("NAAAAAA")[0])  # 重看同一份資料：不重複加總
    assert outcome2 == "unchanged" and again["after_close"]["count"] == 3


@pytest.mark.parametrize("v3_pattern", ["NAAAAN", "NAAAAA"])
def test_i3_new_model_flagging_one_more_window_of_same_history_raises_no_red_frame(tmp_path, v3_pattern):
    """I3（驗證者實測反例）WHY：換模型重評**同一段固定歷史**，新模型多判一窗超標、或解除得晚一點（不同訓練段、
    窗長、門檻很常見）。這些資料在關案當時就已經評過了，不是「關案之後才出現的新證據」；若以關案時期間的
    最後超標時間當基準，這一窗會被算成關案後仍異常而出現紅框，每次換模型都會催重開已關的案。基準要是
    「關案當時已評到的資料時間」（evidence.data_until_ts）。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    v2 = "NAAANN"
    rec, _ = _upsert(s, _eps(v2)[0], until=_until(v2))
    s.close(rec["id"], note="已處置", by="乙", at=_NOW)
    assert _until(v3_pattern) == _until(v2)  # 同一份資料（資料沒有變長）
    rec2, outcome = _upsert(s, _eps(v3_pattern, model="v3")[0], model="v3", until=_until(v3_pattern, model="v3"))
    assert outcome == "merged" and len(rec2["evidence"]) == 2
    assert rec2["after_close"]["count"] == 0
    from frontend import workbench as wb
    assert "關案之後的資料仍有" not in str(wb.event_list({"incidents": [rec2]}, {}, status="all"))


def test_i3b_product_evidence_with_data_until_still_raises_red_frame_for_really_new_data(tmp_path):
    """I3b（產品路徑）WHY：產品寫入的證據一律帶 data_until（已評到的資料）；這個基準是為了擋「換模型重評同一段
    歷史」的假紅框，但不能連「關案之後資料真的變長、而且還在超標」也吞掉——那正是要提醒重開的情況。這裡用帶
    until 的證據走一遍：關案後同一模型看到更晚的 3 窗仍超標 → 紅框；重看同一份資料不重複加總。"""
    from frontend import workbench as wb
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, _ = _upsert(s, _eps("NAAA")[0], until=_until("NAAA"))
    s.close(rec["id"], note="已處置", by="乙", at=_NOW)
    assert s.list()[0]["closed_data_until_ts"] == _until("NAAA")
    # 資料先變長一次（多 1 窗），再變長一次（共多 3 窗）：紅框段數是「關案之後的超標窗總數」，不是每次併入的累加
    # （P1-M2 複驗：把 count 改成「舊值＋這次新增」的變異存活——只測一次變長抓不到）
    mid, _ = _upsert(s, _eps("NAAAA")[0], until=_until("NAAAA"))
    assert mid["after_close"]["count"] == 1
    later = _eps("NAAAAAA")[0]
    rec2, outcome = _upsert(s, later, until=_until("NAAAAAA"))
    assert outcome == "merged" and rec2["status"] == "closed" and len(s.list()) == 1
    assert rec2["after_close"]["count"] == 3
    assert rec2["after_close"]["last_ts"] == later["last_seen_ts"] == _until("NAAAAAA")
    assert "由 乙 關案，但關案之後的資料仍有 3 段異常" in str(wb.event_list({"incidents": [rec2]}, {}, status="all"))
    again, outcome2 = _upsert(s, later, until=_until("NAAAAAA"))
    assert outcome2 == "unchanged" and again["after_close"]["count"] == 3


def _legacy_closed_case(path, ep, *, rows=False):
    """本批之前（94430e2 以前）開案、用舊版關案的待辦：沒有 episode、沒有 closed_last_seen_ts／closed_data_until_*。"""
    w = ep["worst"]
    legacy = dict(id="INC-0001", product="a-line", detected_at=None if rows else w["ts"],
                  window=[w["start"], w["end"]], health=0.3, confidence=0.9, top_cause="TI101", severity="warning",
                  kind="process", status="closed", opened_at="2026-02-01T00:00:00+08:00",
                  closed_at="2026-02-02T00:00:00+08:00", mttr_sec=86400.0, ack_by="乙", close_note="已處置",
                  evidence_id="old", evidence_ids=["old"])
    path.write_text(json.dumps([legacy], ensure_ascii=False), encoding="utf-8")


def _eps_no_ts(pattern, **kw):
    """沒有時間戳的資料（列號模式）的期間。"""
    tl = _timeline(pattern, **kw)
    for p in tl["all_points"]:
        p.update(ts=None, evaluated_at=None, segment_start_ts=None)
    return episodes.incident_episodes(episodes.timeline_points(tl), "process")


def _until_kw(pattern, rows):
    """證據的 data_until：有時間戳 → 最後一列的時間；列號模式 → 讀到的列數（與 episodes.data_until 同口徑）。"""
    if rows:
        return {"until_row": len(pattern.replace(" ", "").replace("|", "")) * _W}
    return {"until": _until(pattern)}


@pytest.mark.parametrize("rows", [False, True], ids=["ts", "row"])
def test_legacy_closed_case_rescored_by_new_model_raises_no_red_frame(tmp_path, rows):
    """I3（舊案、向後相容 §12）WHY：升級前就關的案沒有任何關案基準；第一次被併入時要用「這次證據已評到的資料」
    建立基準。若只記期間的最後超標時間，之後換模型在**同一份資料**上多判一窗超標，就被當成關案後仍異常——
    升級前已經用過系統、關過案的使用者，第一次換模型就會看到假紅框。有時間戳與只有列號的資料都一樣。"""
    from frontend import workbench as wb
    path = tmp_path / "incidents.json"
    eps = _eps_no_ts if rows else _eps
    v2, v3 = "NAAANN", "NAAAAN"
    first = eps(v2)[0]
    _legacy_closed_case(path, first, rows=rows)
    s = IncidentStore(str(path))
    rec, outcome = _upsert(s, first, **_until_kw(v2, rows))
    assert outcome == "merged" and rec["id"] == "INC-0001" and rec["after_close"]["count"] == 0
    rec2, outcome2 = _upsert(s, eps(v3, model="v3")[0], model="v3", **_until_kw(v3, rows))
    assert outcome2 == "merged" and len(rec2["evidence"]) == 2 and len(s.list()) == 1
    assert rec2["after_close"]["count"] == 0
    assert "關案之後的資料仍有" not in str(wb.event_list({"incidents": [rec2]}, {}, status="all"))


@pytest.mark.parametrize("rows", [False, True], ids=["ts", "row"])
def test_legacy_closed_case_still_raises_red_frame_when_data_really_grows(tmp_path, rows):
    """I3b（舊案）WHY：舊案第一次併入建立基準之後，資料真的變長、而且還在超標 → 仍要紅框提醒重開；修假紅框的
    基準不能把舊案的真提醒也吞掉。"""
    path = tmp_path / "incidents.json"
    eps = _eps_no_ts if rows else _eps
    first = eps("NAAA")[0]
    _legacy_closed_case(path, first, rows=rows)
    s = IncidentStore(str(path))
    rec, _ = _upsert(s, first, **_until_kw("NAAA", rows))
    assert rec["after_close"]["count"] == 0
    rec2, outcome = _upsert(s, eps("NAAAAAA")[0], **_until_kw("NAAAAAA", rows))
    assert outcome == "merged" and rec2["status"] == "closed" and rec2["after_close"]["count"] == 3


def test_red_frame_on_closed_case_never_counts_windows_of_another_case(tmp_path):
    """WHY（驗證者 probe_bridge）：新模型把兩件之間那一窗也判成超標、兩段接成一段時，會併入較早那件（已關）；
    落在另一件（仍在處理）期間內的超標窗是那一件的證據，不是「已關那件在關案後仍異常」——紅框不能把別件的
    期間算進來。這裡資料真的有變長（第二件是關案後才出現的），只靠 data_until 基準擋不住，要排除別件的期間。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec1, _ = _upsert(s, _eps("NAAAN")[0], until=_until("NAAAN"))
    s.close(rec1["id"], note="已處置", by="乙", at=_NOW)
    second = _eps("NAAANAAA")[1]
    rec2, outcome = _upsert(s, second, until=_until("NAAANAAA"))
    assert outcome == "created" and rec2["id"] != rec1["id"]
    [bridge] = _eps("NAAAAAAA", model="v3")
    merged, outcome2 = _upsert(s, bridge, model="v3", until=_until("NAAAAAAA", model="v3"))
    assert outcome2 == "merged" and merged["id"] == rec1["id"] and merged["related"] == [rec2["id"]]
    assert merged["after_close"]["count"] == 0
    assert len(s.list()) == 2


def test_i5_more_severe_evidence_in_same_open_period_updates_severity_and_cause(tmp_path):
    """I5 WHY（P1-2）：同一期間後來出現更低健康度、三層一致 → 嚴重度升級、主因換成新的最嚴重窗，並留歷程；
    舊做法只沿用第一次開案的嚴重度與主因。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, _ = _upsert(s, _eps("NAAAN")[0], health=0.55, severity="warning", top="TI101", layers=1)
    ep2 = _eps("NAAAN", health={8: 0.2})[0]
    rec2, outcome = _upsert(s, ep2, health=0.2, severity="critical", top="FI202", layers=3)
    assert outcome == "merged" and len(s.list()) == 1
    assert (rec2["severity"], rec2["top_cause"], rec2["health"], rec2["n_layers_consistent"]) == \
        ("critical", "FI202", 0.2, 3)
    up = rec2["history"][-1]
    assert up["action"] == "severity_up" and up["from_severity"] == "warning" and up["to_severity"] == "critical"
    milder, outcome3 = _upsert(s, ep2, health=0.5, severity="warning", top="XX", layers=1)
    assert milder["severity"] == "critical" and milder["top_cause"] == "FI202"  # 不會被較輕的證據降級


def test_i4_replaying_same_data_leaves_file_bytes_unchanged(tmp_path):
    """I4 WHY（P1-2、D6）：同一段資料重播不得重開、也不得每次都改寫檔案（內容相同 → unchanged，不寫檔）。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    for ep in _eps("NAAANAAAN"):
        _upsert(s, ep)
    raw = (tmp_path / "incidents.json").read_bytes()
    outcomes = [_upsert(s, ep, now="2026-10-09T09:00:00+08:00")[1] for ep in _eps("NAAANAAAN")]
    assert outcomes == ["unchanged", "unchanged"]
    assert (tmp_path / "incidents.json").read_bytes() == raw


def test_i17_naive_local_legacy_record_and_utc_episode_at_same_instant_merge(tmp_path):
    """I17 WHY（混合時區）：示範資料與舊案 detected_at 不帶時差（本機時間）、新期間是 UTC；指同一時刻就要併入同一件，
    不統一時區就會重複開案（台灣差 8 小時）。"""
    path = tmp_path / "incidents.json"
    ep = _eps("NAAAN")[0]
    worst_local_naive = datetime.fromisoformat(ep["worst"]["ts"]).astimezone().replace(tzinfo=None).isoformat(sep=" ")
    legacy = dict(id="INC-0001", product="a-line", detected_at=worst_local_naive, window=[8, 12], health=0.3,
                  confidence=0.9, top_cause="TI101", severity="warning", kind="process", status="open",
                  opened_at="2026-02-01T00:00:00+08:00", evidence_id="old", evidence_ids=["old"])
    path.write_text(json.dumps([legacy]), encoding="utf-8")
    s = IncidentStore(str(path))
    rec, outcome = _upsert(s, ep)
    assert outcome == "merged" and len(s.list()) == 1 and rec["id"] == "INC-0001"
    assert rec["episode"]["start_ts"] == ep["start_ts"]


def test_legacy_record_opened_before_line_was_created_is_not_merged(tmp_path):
    """WHY（C4：只用代號記進度）：刪掉重建同代號的線，新線的異常不得併進舊線留下來的舊案。"""
    path = tmp_path / "incidents.json"
    ep = _eps("NAAAN")[0]
    legacy = dict(id="INC-0001", product="a-line", detected_at=ep["worst"]["ts"], window=[8, 12], health=0.3,
                  confidence=0.9, top_cause="TI101", severity="warning", kind="process", status="open",
                  opened_at="2025-12-01T00:00:00+08:00")
    path.write_text(json.dumps([legacy]), encoding="utf-8")
    s = IncidentStore(str(path))
    assert _upsert(s, ep)[1] == "created" and len(s.list()) == 2


def test_other_line_or_other_kind_never_merges(tmp_path):
    """WHY：去重鍵＝線身分＋種類＋資料時間重疊；同時間的別條線、或同線的品質待辦，都是另一件。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    ep = _eps("NAAAN")[0]
    _upsert(s, ep)
    other = {"id": "a-line", "created_at": "2026-03-01T00:00:00+08:00", "display_name": "A 線（重建）"}
    assert _upsert(s, ep, line=other)[1] == "created"
    assert _upsert(s, ep, kind="quality")[1] == "created"
    assert len(s.list()) == 3


def test_i18_deleted_line_writes_nothing(tmp_path):
    """I18 WHY（刪除競態）：鎖內重讀登錄、這條線已刪除 → 不寫任何東西（不能為已刪除的線開新待辦）。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, outcome = _upsert(s, _eps("NAAAN")[0], alive=lambda: False)
    assert outcome == "line_deleted" and not (tmp_path / "incidents.json").exists()


def test_i18_case_opened_just_before_delete_is_closed_by_the_delete(tmp_path):
    """I18 WHY：檢查通過之後才被標刪除 → 刪除流程之後的強制關案要把它關掉，最後沒有未結孤兒案。"""
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    reg = str(tmp_path / "registry.json")
    p = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    line = {"id": p["id"], "created_at": p["created_at"], "display_name": "A 線"}
    s = IncidentStore(str(tmp_path / "incidents.json"))
    alive = lambda: not AssetStore(reg).get_process(p["id"])["deleted"]  # noqa: E731
    _, outcome = _upsert(s, _eps("NAAAN")[0], line=line, alive=alive)
    assert outcome == "created"
    AssetStore(reg).soft_delete_process(p["id"], reason="停用", by="甲", incident_store=s)
    assert [it["status"] for it in s.list()] == ["closed"]
    _, outcome2 = _upsert(s, _eps("NAAAN")[0], line=line, alive=alive)
    assert outcome2 == "line_deleted" and len(s.list()) == 1


def test_l2b_concurrent_upserts_and_human_actions_all_take_effect(tmp_path):
    """L2（批次 2 起加入 upsert_episode）WHY：系統併案與人的認領同時進行，讀改寫在同一把鎖內，誰都不蓋掉誰。"""
    s = IncidentStore(str(tmp_path / "incidents.json"))
    eps = _eps("N" + "AAAN" * 20)
    first = [_upsert(s, ep)[0]["id"] for ep in eps]
    errors, barrier = [], threading.Barrier(2)

    def run(fn):
        barrier.wait()
        try:
            fn()
        except Exception as exc:
            errors.append(repr(exc))

    jobs = [lambda: [s.ack(i, by="甲", expected_status_rev=0) for i in first],
            lambda: [_upsert(s, ep, model="v3", health=0.1, severity="critical", top="FI202") for ep in eps]]
    threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not errors, errors
    items = s.list()
    assert len(items) == 20
    assert all(it["status"] == "ack" and it["ack_by"] == "甲" for it in items)
    assert all(len(it["evidence"]) == 2 and it["severity"] == "critical" for it in items)


# ---------------- 自動監控開案（P1-M3 起；原「異常證據頁 _run 開案」改由自動監控） ----------------
# 期望值改變（P1-M3，監控設計 D-24、lifecycle §6.3.1-5「事件只有一個寫入者」）：以下各測試原本由異常證據頁（_run）
# 觸發開案；批次 3 起頁面不再開案、改由自動監控（monitor.run_once）開。各測試的 WHY 與斷言不變，只把觸發者換成
# 自動監控；「換模型重看」改成在登錄裡建新的現役版本（自動監控只用現役模型、換模型＝新 epoch）。頁面不開案另見
# test_monitor_static.test_page_no_longer_opens_cases_and_says_who_does。

def _page(tmp_path, monkeypatch, tl, *, detail=None):
    from health_index.deploy import demo
    from health_index.deploy.assets import AssetStore
    models, ws = tmp_path / "models", tmp_path / "ws"
    models.mkdir(exist_ok=True)
    ws.mkdir(exist_ok=True)
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    AssetStore(reg).record_build(p["id"], path="a_v2.joblib", dataset="synthetic", golden_range=(0, 10),
                                 fingerprint_hi=1.0, at="2026-01-01T00:00:00+08:00")
    holder = {"tl": tl, "calls": 0}

    def fake_detail(*args, **kwargs):
        holder["calls"] += 1
        return detail or {"rbc_ranking": [["TI101", 0.8]], "layers": {"L1": {"unhealthy": True}},
                          "direction": {"variable": "TI101", "z": 2.5}}
    monkeypatch.setattr(demo, "score_timeline", lambda *a, **k: holder["tl"])
    monkeypatch.setattr(demo, "window_detail", fake_detail)

    def run(now=_NOW):
        from health_index.deploy import monitor
        rep = monitor.run_once(str(models), str(ws), now=now)
        assert rep.exit_code == 0, rep.lines
        return rep

    def new_model(tl2):
        AssetStore(reg).record_build(p["id"], path=f"a_v{len(AssetStore(reg).list_models(p['id'])) + 2}.joblib",
                                     dataset="synthetic", golden_range=(0, 10), fingerprint_hi=1.0,
                                     at="2026-02-01T00:00:00+08:00")
        holder["tl"] = tl2
    return SimpleNamespace(run=run, new_model=new_model, p=p), holder, IncidentStore(str(models / "incidents.json"))


def test_page_seven_runs_open_seven_and_rerun_reopens_nothing(tmp_path, monkeypatch):
    """I1＋I4（static 重播）WHY：自動監控跑一輪開 7 件；再跑一輪，件數不變、檔案一個位元組都不變，而且同一個
    epoch 不重算（每個期間的最嚴重窗只下鑽一次，重跑不再下鑽）。"""
    page, holder, store = _page(tmp_path, monkeypatch, _timeline("N" + "AAAN" * 7))
    page.run()
    items = store.list()
    assert len(items) == 7 and all(it["line"]["id"] == page.p["id"] for it in items)
    assert all(it["episode"]["start_ts"] and it["stop_gap"]["minutes"] == 30 for it in items)
    raw = (tmp_path / "models" / "incidents.json").read_bytes()
    calls = holder["calls"]
    assert calls == 7
    page.run()
    assert (tmp_path / "models" / "incidents.json").read_bytes() == raw
    assert holder["calls"] == calls


def test_page_product_change_between_runs_opens_two(tmp_path, monkeypatch):
    """I2 WHY：A（異常）→B→A（仍異常）也要開 2 件；舊做法同線只有一件、代表時間可能落在 B。"""
    tl = _timeline("NAAA XX AAAN")
    page, _, store = _page(tmp_path, monkeypatch, tl)
    page.run()
    items = sorted(store.list(), key=lambda it: it["episode"]["start_ts"])
    assert len(items) == 2
    b0 = datetime.fromisoformat(tl["excluded_windows"][0]["ts"])
    assert datetime.fromisoformat(items[0]["episode"]["last_seen_ts"]) < b0 < \
        datetime.fromisoformat(items[1]["episode"]["start_ts"])


def test_page_new_model_rescoring_does_not_reopen_closed_case(tmp_path, monkeypatch):
    """I3（改寫）WHY：舊做法換模型 evidence_id 就變、已關的案會被當成沒見過而重開一件。換 v3 重看同一段：
    件數不變、證據兩筆、沒有紅框。"""
    page, holder, store = _page(tmp_path, monkeypatch, _timeline("NAAAN"))
    page.run()
    iid = store.list()[0]["id"]
    store.close(iid, note="已處置", by="乙")
    page.new_model(_timeline("NAAAN", model="v3"))
    page.run()
    items = store.list()
    assert len(items) == 1 and items[0]["status"] == "closed"
    assert len(items[0]["evidence"]) == 2 and items[0]["after_close"]["count"] == 0


def test_page_new_model_flagging_one_more_window_does_not_red_frame_closed_case(tmp_path, monkeypatch):
    """I3（驗證者反例）WHY：示範線的資料永遠不會變長；換模型在同一份資料上多判一窗超標，不得讓已關的案出現
    「關案之後的資料仍有 N 段異常」。寫入的證據要帶「已評到的資料時間」才擋得住。"""
    page, holder, store = _page(tmp_path, monkeypatch, _timeline("NAAANN"))
    page.run()
    [it] = store.list()
    assert it["evidence"][0]["data_until_ts"] == _until("NAAANN")
    store.close(it["id"], note="已處置", by="乙")
    page.new_model(_timeline("NAAAAN", model="v3"))
    page.run()
    [after] = store.list()
    assert len(after["evidence"]) == 2 and after["after_close"]["count"] == 0


def test_page_new_model_with_different_window_on_same_data_raises_no_red_frame(tmp_path, monkeypatch):
    """I3（窗長不同；驗證者 probe_tail）WHY：時間線每窗不重疊、尾端湊不滿一窗的列不評分。同一份 22 列的資料：
    v2 窗長 4 只評到第 19 列，v3 窗長 3 評到第 20 列。異常延續到資料結尾時，v3 最後一窗結束得比 v2 晚——但那幾列在
    關案前就已經存在，不是關案後的新資料。基準若取「最後一個完整窗的結束」，換一個窗長就出現假紅框；要取「這次實際
    讀到的資料的最後一列」。"""
    from frontend import workbench as wb
    v2 = _timeline("NAAAA", n_rows=22)  # 窗長 4：評到第 0–19 列，第 20、21 列湊不滿一窗
    page, holder, store = _page(tmp_path, monkeypatch, v2)
    page.run()
    [it] = store.list()
    assert it["evidence"][0]["data_until_ts"] == _ts(21) and it["evidence"][0]["data_until_row"] == 22
    store.close(it["id"], note="已處置", by="乙")
    v3 = _timeline("NAAAAAA", model="v3", w=3, n_rows=22)  # 窗長 3：最後一窗 [18, 21) 結束在第 20 列
    assert v3["all_points"][-1]["evaluated_at"] > v2["all_points"][-1]["evaluated_at"]  # 反例的前提
    page.new_model(v3)
    page.run()
    [after] = store.list()
    assert len(after["evidence"]) == 2 and after["after_close"]["count"] == 0
    assert "關案之後的資料仍有" not in str(wb.event_list({"incidents": [after]}, {}, status="all"))


def test_page_closed_case_gets_red_frame_when_later_data_keeps_alarming(tmp_path, monkeypatch):
    """I3b WHY：寫入的證據都帶 data_until；關案後新的評分看到**更長**的資料、同一段異常仍在超標 → 卡片要出現紅框
    提醒重開（但不自動重開）。修假紅框的基準不能讓關案後真正的新資料被吞掉。（示範線的資料不會自己變長，這裡用
    換版本的新 epoch 讀到較長的資料來模擬。）"""
    from frontend import workbench as wb
    page, holder, store = _page(tmp_path, monkeypatch, _timeline("NAAA", n_rows=18))
    page.run()
    [it] = store.list()
    store.close(it["id"], note="已處置", by="乙")
    page.new_model(_timeline("NAAAAAA", n_rows=30))
    page.run()
    [after] = store.list()
    assert after["status"] == "closed" and after["after_close"]["count"] == 3
    assert "由 乙 關案，但關案之後的資料仍有 3 段異常" in str(wb.event_list({"incidents": [after]}, {}, status="all"))


def test_page_quality_episode_is_its_own_incident(tmp_path, monkeypatch):
    """WHY（增量8 分流）：品質飄移與製程異常各自一件；品質嚴重度沿用 quality_incident_decision（無實際 Y 不升 critical）。"""
    tl = _timeline("NAAAN")
    for p in tl["all_points"]:
        p.update(y_quality_raw=p["raw_alarm"], y_quality_persisted=p["persisted_alarm"], y_map_health=None,
                 yhat_drift_z=3.0)
    tl["has_y_mapping"] = True
    page, _, store = _page(tmp_path, monkeypatch, tl)
    page.run()
    kinds = sorted(it["kind"] for it in store.list())
    assert kinds == ["process", "quality"]
    q = next(it for it in store.list() if it["kind"] == "quality")
    assert q["severity"] != "critical" and q["episode"]["start_ts"]


def test_event_card_red_frame_only_for_new_data_after_close(tmp_path):
    """I3／I3b（畫面）WHY：已關的案只有在「關案之後」的資料仍異常才紅框提醒重開；換模型重看同一段歷史不得出現
    紅框（否則每次重看，所有已關的案都會被催重開）。未關但訊號已解除 → 提醒「請確認後結案」，不自動關案。"""
    from frontend import workbench as wb
    s = IncidentStore(str(tmp_path / "incidents.json"))
    rec, _ = _upsert(s, _eps("NAAA")[0])
    s.close(rec["id"], note="已處置", by="乙", at=_NOW)
    same, _ = _upsert(s, _eps("NAAA", model="v3")[0], model="v3")
    assert "關案之後的資料仍有" not in str(wb.event_list({"incidents": [same]}, {}, status="all"))
    later, _ = _upsert(s, _eps("NAAAAAA")[0])
    text = str(wb.event_list({"incidents": [later]}, {}, status="all"))
    assert "由 乙 關案，但關案之後的資料仍有 3 段異常" in text and "重開此待辦" in text
    s2 = IncidentStore(str(tmp_path / "other.json"))
    cleared, _ = _upsert(s2, _eps("NAAAN")[0])
    text2 = str(wb.event_list({"incidents": [cleared]}, {}, status="all"))
    assert "異常已解除" in text2 and "請確認後結案" in text2 and cleared["status"] == "open"
    assert "約高於正常 2.0 個波動" in text2


def test_real_timeline_page_opens_traceable_incident_and_replay_is_byte_identical(tmp_path, monkeypatch):
    """I4＋I13（真實資料、不換假時間線）WHY：score_timeline 要真的帶出段起點時間與資料產品、window_detail 要帶出
    偏高偏低，否則待辦的這些欄位在產品上永遠是空的；同一模型重看同一份資料，事件檔一個位元組都不變。
    期望值改變（P1-M3）：開案者由異常證據頁改為自動監控；頁面（不論從精靈或產線頁進入）一個位元組都不寫。"""
    from frontend import demo_app as ui
    from health_index.deploy import demo, monitor
    models, ws = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    ws.mkdir()
    reg = str(models / "registry.json")
    for k, v in (("_MODELS_DIR", str(models)), ("_REGISTRY", reg), ("_INCIDENTS", str(models / "incidents.json")),
                 ("_DATA_DIR", str(ws))):
        monkeypatch.setattr(ui, k, v)
    p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    r = demo.build_model_for_process(reg, str(models), p["id"], golden=(0, 300), window=60,
                                     at="2026-10-08T09:00:00+08:00")
    demo.activate_model_for_process(reg, str(models), str(ws), r["model"]["id"], by="王工", at="2026-10-08T09:01:00+08:00")
    bundle = {"bundle_path": str(models / r["model"]["path"]), "dataset": "synthetic", "process_id": p["id"],
              "display_name": "合成線", "model_id": r["model"]["id"]}
    ui._run("results", bundle, "synthetic", 60)
    ui._run("results", {k: v for k, v in bundle.items() if k != "model_id"}, "synthetic", 60)
    assert not (models / "incidents.json").exists()  # 頁面不開案
    assert monitor.run_once(str(models), str(ws), now=_NOW).exit_code == 0
    items = IncidentStore(ui._INCIDENTS).list()
    assert items, "合成資料有已知偏移，應該開出待辦"
    it = items[0]
    # WHY（驗證者 probe_tail）：data_until＝這次實際讀到的最後一列（不是最後一個完整窗的結束），換窗長重評才不會假紅框
    from health_index.adapters import registry
    from health_index.interface import TIMESTAMP
    frame = registry.build("synthetic")[0].frame
    assert it["evidence"][0]["data_until_row"] == len(frame)
    assert it["evidence"][0]["data_until_ts"] == episodes.to_utc(str(frame[TIMESTAMP].iloc[-1])).isoformat()
    tl70 = demo.score_timeline(bundle["bundle_path"], "synthetic", window=70, stop_gap_minutes=30)
    assert tl70["all_points"][-1]["end"] < len(frame) == tl70["data_until_row"]  # 1500 列不是 70 的倍數：尾端沒評分
    assert tl70["data_until_ts"] == str(frame[TIMESTAMP].iloc[-1])
    assert it["line"]["display_name"] == "合成線" and it["data_product"]
    assert it["episode"]["segment_start_ts"] and it["episode"]["confirmed_ts"]
    assert it["direction"] and it["direction"]["text"] and it["top_contributors"]
    assert it["stop_gap"]["minutes"] == 30 and it["stop_gap"]["policy_version"] is not None
    raw = (models / "incidents.json").read_bytes()
    assert monitor.run_once(str(models), str(ws), now="2026-10-08T09:30:00+08:00").exit_code == 0
    ui._run("results", {k: v for k, v in bundle.items() if k != "model_id"}, "synthetic", 60)
    assert (models / "incidents.json").read_bytes() == raw
    assert all(len(x["evidence"]) == 1 for x in IncidentStore(ui._INCIDENTS).list())


def test_direction_ignores_missing_values_and_never_shows_nan():
    """WHY（P1-M2 驗證：主因欄在最嚴重窗有缺值、但這一窗沒被判為無法判讀時，np.mean 得到 nan，卡片寫「約 nan 個正常
    波動」）：偏高偏低只用有效值算；全部缺值或基準標準差為 0 時不給方向，也不出現 nan 字樣。"""
    import numpy as np
    X = np.array([[np.nan, 1.0], [5.0, 1.0], [7.0, 1.0]])
    d = episodes.direction_of([1.0, 1.0], [2.0, 1.0], X, 0, variable="TI101")
    assert d["z"] == 2.5 and "高於正常 2.5" in d["text"]
    allnan = episodes.direction_of([1.0, 1.0], [2.0, 1.0], np.full((3, 2), np.nan), 0, variable="TI101")
    flat = episodes.direction_of([1.0, 1.0], [0.0, 1.0], X, 0, variable="TI101")
    for d in (allnan, flat):
        assert d["z"] is None and d["text"] is None and "nan" not in str(d)


def test_quality_episode_keeps_quality_evidence_ids():
    """WHY（P1-M2 驗證：品質待辦的證據編號存成製程的 evidence_id，和舊版開品質案時存 quality_evidence_id 的口徑不同，
    追溯時會對不上）：品質期間記品質證據編號；沒有品質編號的舊點才退回製程編號。"""
    pts = [dict(start=i * 10, end=i * 10 + 10, start_ts=None, end_ts=None, status="ok", new_segment=i == 0,
                y_quality_raw=True, y_quality_persisted=i >= 1, evidence_id=f"p{i}", quality_evidence_id=f"q{i}",
                health=0.5) for i in range(3)]
    ep = episodes.incident_episodes(pts, "quality")[0]
    assert ep["evidence_ids"] == ["q0", "q1", "q2"]
    assert episodes.evidence_id_of({"evidence_id": "p9"}, "quality") == "p9"
    assert episodes.evidence_id_of({"evidence_id": "p9", "quality_evidence_id": "q9"}, "process") == "p9"
