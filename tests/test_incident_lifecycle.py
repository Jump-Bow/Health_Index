"""P1-3 待辦存放與人的動作（監控設計批次 1）WHY 測試（Rule 9）。

WHY：待辦是現場工程師與主管唯一的處置紀錄。審查報告實測兩個程式同時寫，68 件只存下 56 件（都回報成功）；
舊 ``close()`` 會把關案人寫進 ``ack_by``（甲認領、乙關案 → 查不到是乙關的）；關錯了不能重開；兩個人看同一個
舊畫面都按關案，第二個人會無聲蓋掉第一個人的紀錄。這些測試在上述任一情況回來時必須失敗。
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from health_index.deploy.events import IncidentChanged, IncidentStore

_T0 = "2026-10-08T09:00:00+08:00"
_T1 = "2026-10-08T09:20:00+08:00"
_T2 = "2026-10-08T10:05:00+08:00"
_T3 = "2026-10-08T11:00:00+08:00"
_T4 = "2026-10-08T12:00:00+08:00"
_SRC = str(Path(__file__).resolve().parents[1] / "src")


def _store(tmp_path, name="incidents.json"):
    return IncidentStore(str(tmp_path / name))


def _open(s, product="A", **kw):
    return s.open_incident(product=product, window=[0, 60], health=0.4, confidence=0.9, top_cause="T1",
                           detected_at=_T0, opened_at=_T0, **kw)


def _get(s, iid):
    return next(it for it in s.list() if it["id"] == iid)


# ---------------- I6／I7／I8：人的動作 ----------------

def test_i6_ack_and_close_by_different_people_keeps_both_names(tmp_path):
    """I6 WHY：P1-3 驗收「誰認領、誰關案」；舊 close 把乙寫進 ack_by（或在已有 ack_by 時把乙丟掉），查不到是誰關的。"""
    s = _store(tmp_path)
    inc = _open(s)
    s.ack(inc.id, by="甲", at=_T1, expected_status_rev=0)
    closed = s.close(inc.id, note="更換 TIC-205 感測器", by="乙", at=_T2, expected_status_rev=1)
    rec = _get(s, inc.id)
    assert closed.ack_by == "甲" and closed.closed_by == "乙"
    assert rec["ack_by"] == "甲" and rec["closed_by"] == "乙"
    human = [h for h in rec["history"] if h["action"] in ("ack", "close")]
    assert [(h["action"], h["by"]) for h in human] == [("ack", "甲"), ("close", "乙")]
    assert rec["status_rev"] == 2


def test_i6b_close_without_ack_does_not_make_the_closer_the_assignee(tmp_path):
    """I6b WHY（P1-M1 程式審查：把 close 改回舊寫法 ack_by = ack_by or by，22 條測試仍全過）：沒人認領就直接關案時，
    關案人只能記在 closed_by；寫進 ack_by 會讓畫面把關案人顯示成「負責人」，又回到「查不到是誰關的」。"""
    s = _store(tmp_path)
    inc = _open(s)
    s.close(inc.id, note="現場確認無異常", by="乙", at=_T1, expected_status_rev=0)
    rec = _get(s, inc.id)
    assert rec["ack_by"] is None and rec["closed_by"] == "乙"


def test_i7_reopen_requires_name_and_reason_and_keeps_both_closes(tmp_path):
    """I7 WHY：關錯了要能重開，而且歷程不能丟；重開後再關，MTTR 以最後一次關案計（不是第一次）。"""
    s = _store(tmp_path)
    inc = _open(s)
    s.close(inc.id, note="以為是誤報", by="乙", at=_T1, reason="false_alarm", expected_status_rev=0)
    with pytest.raises(ValueError, match="姓名"):
        s.reopen(inc.id, by="  ", reason="其實沒修好", expected_status_rev=1)
    with pytest.raises(ValueError, match="理由"):
        s.reopen(inc.id, by="丙", reason="", expected_status_rev=1)
    assert _get(s, inc.id)["status"] == "closed"                  # 擋下時不得改任何東西
    re = s.reopen(inc.id, by="丙", reason="關案之後 11:00 又超標", at=_T2, expected_status_rev=1)
    assert re.status == "open" and re.closed_at is None and re.mttr_sec is None and re.reopen_count == 1
    assert s.stats()["false_alarm"] == 0                           # 重開後不再算成誤報
    final = s.close(inc.id, note="更換感測器", by="乙", at=_T3, expected_status_rev=2)
    assert final.mttr_sec == 7200.0                                # 11:00 − 09:00，依最後一次關案
    rec = _get(s, inc.id)
    closes = [h for h in rec["history"] if h["action"] == "close"]
    assert len(closes) == 2 and closes[0]["reason"] == "false_alarm" and closes[1]["reason"] == "real"
    reopen = next(h for h in rec["history"] if h["action"] == "reopen")
    assert reopen["by"] == "丙" and reopen["note"] == "關案之後 11:00 又超標"
    assert reopen["previous"]["closed_at"] == _T1                  # 重開清掉的舊值留在歷程


def test_i8_second_close_on_stale_screen_is_refused_with_first_person(tmp_path):
    """I8 WHY：兩人看同一畫面都按關案，第二人不得無聲蓋掉第一人的紀錄；要告訴他是誰、何時改的。"""
    s = _store(tmp_path)
    inc = _open(s)
    seen = _get(s, inc.id)["status_rev"]                           # 兩個人看到的是同一版
    s.close(inc.id, note="調整 FV-101 開度", by="乙", at=_T2, expected_status_rev=seen)
    before = _get(s, inc.id)
    with pytest.raises(IncidentChanged) as err:
        s.close(inc.id, note="我也處理了", by="丁", at=_T3, expected_status_rev=seen)
    assert "乙" in str(err.value) and "10:05" in str(err.value) and "關案" in str(err.value)
    assert "台灣時間" in str(err.value)  # 與處理歷程面板同一個時區標示，兩處看起來不會差 8 小時
    assert _get(s, inc.id) == before                               # 第一人的紀錄一個字都沒變
    with pytest.raises(IncidentChanged):
        s.ack(inc.id, by="丁", expected_status_rev=seen)


def test_invalid_transitions_are_refused_with_reason(tmp_path):
    """WHY：已關案的待辦不能再認領或再關一次（會蓋掉關案人）；未關案的不能重開。"""
    s = _store(tmp_path)
    inc = _open(s)
    with pytest.raises(ValueError, match="未關案"):
        s.reopen(inc.id, by="丙", reason="r", expected_status_rev=0)
    s.close(inc.id, note="ok", by="乙", at=_T1, expected_status_rev=0)
    with pytest.raises(ValueError, match="已關案"):
        s.ack(inc.id, by="丁", expected_status_rev=1)
    with pytest.raises(ValueError, match="已關案"):
        s.close(inc.id, note="again", by="丁", expected_status_rev=1)
    assert _get(s, inc.id)["closed_by"] == "乙"


def test_i10_system_evidence_update_does_not_block_human_action(tmp_path):
    """I10 WHY：背景系統併入證據（record_evidence、同一案再觸發）不改 status_rev，否則人會一直按不下去。"""
    s = _store(tmp_path)
    inc = _open(s, evidence_id="e1")
    seen = _get(s, inc.id)["status_rev"]
    s.record_evidence(inc.id, ["e2", "e3"])
    _open(s, evidence_id="e4")                                     # 同產線未結案 → 併入既有案
    assert _get(s, inc.id)["status_rev"] == seen
    assert s.ack(inc.id, by="甲", expected_status_rev=seen).status == "ack"


# ---------------- I11：3470448 的舊檔 ----------------

_OLD_KEYS = ["id", "product", "detected_at", "window", "health", "confidence", "top_cause", "severity", "kind",
             "status", "opened_at", "ack_by", "ack_at", "closed_at", "close_note", "close_reason", "mttr_sec",
             "n_layers_consistent", "model_version", "evidence_id", "evidence_ids"]


def _old_file(path):
    """3470448 的 ``asdict(Incident)`` 只有 _OLD_KEYS；舊 close 把關案人寫進 ack_by。"""
    rows = [
        dict(id="INC-0001", product="a-line", detected_at="2026-01-05 08:00:00", window=[0, 60], health=0.41,
             confidence=0.9, top_cause="xmeas07", severity="critical", kind="process", status="closed",
             opened_at="2026-10-01T09:00:00+08:00", ack_by="乙", ack_at=None, closed_at="2026-10-01T10:00:00+08:00",
             close_note="舊處置", close_reason="real", mttr_sec=3600.0, n_layers_consistent=2, model_version="v1",
             evidence_id="ev-1", evidence_ids=["ev-1"]),
        dict(id="INC-0002", product="a-line", detected_at="2026-01-06 08:00:00", window=[60, 120], health=0.5,
             confidence=0.9, top_cause="xmeas09", severity="warning", kind="process", status="open",
             opened_at="2026-10-02T09:00:00+08:00", ack_by=None, ack_at=None, closed_at=None, close_note=None,
             close_reason=None, mttr_sec=None, n_layers_consistent=0, model_version="v1", evidence_id="ev-2",
             evidence_ids=["ev-2"]),
    ]
    assert all(list(r) == _OLD_KEYS for r in rows)
    Path(path).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def test_i11_old_incidents_file_lists_acks_and_closes_without_migration(tmp_path):
    """I11 WHY：不做遷移也要能用；舊案原有欄位一個都不能被改掉。"""
    path = tmp_path / "incidents.json"
    old = _old_file(path)
    s = IncidentStore(str(path))
    assert {it["id"] for it in s.list()} == {"INC-0001", "INC-0002"}
    s.ack("INC-0002", by="甲", at=_T1, expected_status_rev=0)       # 舊案沒有 status_rev → 視為 0
    s.close("INC-0002", note="處理完成", by="乙", at=_T2, expected_status_rev=1)
    items = {it["id"]: it for it in json.loads(path.read_text(encoding="utf-8"))}
    assert {k: items["INC-0001"][k] for k in _OLD_KEYS} == old[0]   # 沒動到的舊案逐欄不變
    assert items["INC-0002"]["ack_by"] == "甲" and items["INC-0002"]["closed_by"] == "乙"
    assert {k: items["INC-0002"][k] for k in ("detected_at", "window", "top_cause", "evidence_ids")} == \
        {k: old[1][k] for k in ("detected_at", "window", "top_cause", "evidence_ids")}
    s.reopen("INC-0001", by="丙", reason="舊案重看", at=_T3, expected_status_rev=0)
    assert _get(s, "INC-0001")["status"] == "open"


def test_i11_old_closed_record_says_closer_was_not_recorded(tmp_path):
    """I11 WHY：舊 close 把關案人寫進 ack_by；畫面與匯出不能把 ack_by 當成認領人或關案人蒙混過去。"""
    from frontend import workbench as wb
    from health_index.deploy import demo
    path = tmp_path / "incidents.json"
    _old_file(path)
    items = IncidentStore(str(path)).list()
    view = str(wb.event_list({"incidents": items}, {}, "all"))
    assert "舊紀錄未記錄關案人" in view and "負責人可能就是關案人" in view and "ack_by" not in view  # 畫面不出現欄位名
    csv_text = demo.incidents_to_csv(items)
    assert "舊紀錄未記錄關案人" in csv_text


# ---------------- I15：刪除產線強制關案 ----------------

def test_i15_delete_process_force_close_records_closer_and_history(tmp_path):
    """I15 WHY：刪除產線時系統代為關案，也不能有「沒人關的案」：要有 closed_by 與歷程。"""
    from health_index.deploy.assets import AssetStore
    store = _store(tmp_path, "inc.json")
    assets = AssetStore(str(tmp_path / "registry.json"))
    p = assets.create_process(display_name="A", dataset="synthetic")
    inc = store.open_incident(product=p["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x1")
    store.ack(inc.id, by="甲", expected_status_rev=0)
    assets.soft_delete_process(p["id"], reason="停用", by="主管王", incident_store=store)
    rec = _get(store, inc.id)
    assert rec["status"] == "closed" and rec["closed_by"] == "主管王" and rec["ack_by"] == "甲"
    last = rec["history"][-1]
    assert last["action"] == "close" and last["by"] == "主管王" and last["reason"] == "process_deleted"


def test_i15b_delete_process_finishes_when_someone_closed_a_case_meanwhile(tmp_path, monkeypatch):
    """I15b WHY（P1-M1 驗證者兩位都實測：刪除產線先列出未結案再逐件關，中間有人剛好關了其中一件，close 拒絕「已關案不能
    再關」，刪除停在一半——產線已標刪、刪除稽核沒寫、後面的未結案沒關，變成孤兒案）：刪除要走完；已被別人關的案保留
    原關案人，其餘照常由刪除者關案，稽核照寫。"""
    from health_index.deploy.assets import AssetStore
    store = _store(tmp_path, "inc.json")
    assets = AssetStore(str(tmp_path / "registry.json"))
    p = assets.create_process(display_name="A", dataset="synthetic")
    first = store.open_incident(product=p["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x1")
    second = store.open_incident(product=p["id"], window=[60, 120], health=0.4, confidence=0.9, top_cause="x2",
                                 kind="quality")
    stale = store.list(product=p["id"])                     # 刪除者看到的是「兩件都未結」
    store.close(first.id, note="乙先處理掉了", by="乙", expected_status_rev=0)
    real_list = IncidentStore.list
    monkeypatch.setattr(IncidentStore, "list",
                        lambda self, **kw: stale if kw.get("product") == p["id"] else real_list(self, **kw))
    assets.soft_delete_process(p["id"], reason="停用", by="主管王", incident_store=store)
    monkeypatch.setattr(IncidentStore, "list", real_list)
    assert _get(store, first.id)["closed_by"] == "乙"         # 不覆寫先關的人
    assert _get(store, second.id)["closed_by"] == "主管王"     # 後面的照常關掉，沒有孤兒案
    audit = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))["audit"]
    assert any(a["action"] == "delete_process" and a["process_id"] == p["id"] for a in audit)


# ---------------- I9／L1／L2／L3：並發 ----------------

_CHILD = r"""
import os, sys, time
sys.path.insert(0, sys.argv[5])
from health_index.deploy.events import IncidentStore
path, tag, ready, go = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
s = IncidentStore(path)
open(ready, "w").close()
while not os.path.exists(go):
    time.sleep(0.002)
for i in range(34):
    s.open_incident(product=f"{tag}-{i}", window=[0, 1], health=0.4, confidence=0.9, top_cause="T")
"""


def test_i9_two_processes_34_each_keep_all_68(tmp_path):
    """I9 WHY：報告實測兩個程式同時寫，68 件只剩 56 件、且都回報成功；加鎖後兩個程序各 34 件必須 68 件全在。"""
    path = str(tmp_path / "incidents.json")
    go = str(tmp_path / "go")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    procs, readies = [], []
    for tag in ("p1", "p2"):
        ready = str(tmp_path / f"ready-{tag}")
        readies.append(ready)
        procs.append(subprocess.Popen([sys.executable, "-c", _CHILD, path, tag, ready, go, _SRC], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    deadline = time.time() + 120
    while not all(os.path.exists(r) for r in readies):
        assert time.time() < deadline and all(p.poll() is None for p in procs), "子程序沒有就緒"
        time.sleep(0.01)
    open(go, "w").close()
    outs = [p.communicate(timeout=180) for p in procs]
    assert all(p.returncode == 0 for p in procs), [o[1].decode("utf-8", "replace")[-800:] for o in outs]
    items = IncidentStore(path).list()
    assert len(items) == 68 and len({it["id"] for it in items}) == 68


def test_i9_four_threads_17_each_keep_all_68(tmp_path):
    """I9 WHY：Dash callback 跑在多執行緒；同一程序 4 個執行緒各 17 件也必須 68 件、68 個不同編號。"""
    path = str(tmp_path / "incidents.json")
    barrier, errors = threading.Barrier(4), []

    def work(tag):
        s = IncidentStore(path)
        barrier.wait()
        try:
            for i in range(17):
                s.open_incident(product=f"{tag}-{i}", window=[0, 1], health=0.4, confidence=0.9, top_cause="T")
        except Exception as exc:  # 讓失敗原因出現在斷言裡
            errors.append(repr(exc))

    threads = [threading.Thread(target=work, args=(f"t{k}",)) for k in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not errors, errors
    items = IncidentStore(path).list()
    assert len(items) == 68 and len({it["id"] for it in items}) == 68


def test_l1_close_is_fast_even_inside_held_lock(tmp_path):
    """L1 WHY：鎖若不可重入，close→內部讀改寫會自己等自己 15 秒（或永遠卡住）；必須 1 秒內完成。"""
    from health_index.deploy.filelock import file_lock
    s = _store(tmp_path)
    inc = _open(s)
    done = {}

    def run():
        t = time.perf_counter()
        with file_lock(s.path):
            s.close(inc.id, note="ok", by="乙", expected_status_rev=0)
        done["s"] = time.perf_counter() - t

    th = threading.Thread(target=run)
    th.start()
    th.join(timeout=10)
    assert not th.is_alive() and done["s"] < 1.0


def test_l2_concurrent_ack_close_and_system_updates_all_take_effect(tmp_path):
    """L2 WHY：讀改寫要在同一把鎖內——認領、關案、系統併證據同時各 20 次，沒有任何一筆被別人蓋掉。"""
    s = _store(tmp_path)
    acks = [_open(s, product=f"a{i}").id for i in range(20)]
    closes = [_open(s, product=f"c{i}").id for i in range(20)]
    evid = [_open(s, product=f"e{i}").id for i in range(20)]
    barrier, errors = threading.Barrier(3), []

    def run(fn):
        barrier.wait()
        try:
            fn()
        except Exception as exc:
            errors.append(repr(exc))

    jobs = [lambda: [s.ack(i, by="甲", expected_status_rev=0) for i in acks],
            lambda: [s.close(i, note="ok", by="乙", expected_status_rev=0) for i in closes],
            lambda: [s.record_evidence(i, [f"x-{i}"]) for i in evid]]
    threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not errors, errors
    by_id = {it["id"]: it for it in s.list()}
    assert all(by_id[i]["status"] == "ack" and by_id[i]["ack_by"] == "甲" for i in acks)
    assert all(by_id[i]["status"] == "closed" and by_id[i]["closed_by"] == "乙" for i in closes)
    assert all(f"x-{i}" in by_id[i]["evidence_ids"] for i in evid)


def test_l3_inspect_while_holding_incident_lock_does_not_block(tmp_path):
    """L3 WHY：storage.inspect 會在待辦寫入的路徑中被呼叫；同一執行緒持鎖時再讀不得 LockBusy 或卡住。"""
    from health_index.deploy import storage
    from health_index.deploy.filelock import file_lock
    models, data = tmp_path / "models", tmp_path / "workspace"
    s = IncidentStore(str(models / "incidents.json"))
    _open(s)
    ctx = storage.context(models, data)
    out = {}

    def run():
        t = time.perf_counter()
        with file_lock(ctx.incidents_path):
            out["st"] = storage.inspect(ctx)
            out["snap"] = s.snapshot()
        out["s"] = time.perf_counter() - t

    th = threading.Thread(target=run)
    th.start()
    th.join(timeout=10)
    assert not th.is_alive() and out["s"] < 1.0
    assert out["st"].incidents == (1, 1) and len(out["snap"]) == 1


def test_inspect_reads_incidents_through_locked_snapshot(tmp_path, monkeypatch):
    """WHY：inspect 直接讀檔不拿鎖時，Windows 上會讓另一個程式的 os.replace 失敗；改用 snapshot()（加鎖讀）。"""
    from health_index.deploy import storage
    models = tmp_path / "models"
    _open(IncidentStore(str(models / "incidents.json")))
    calls = []
    real = IncidentStore.snapshot

    def spy(self):
        calls.append(self.path)
        return real(self)

    monkeypatch.setattr(IncidentStore, "snapshot", spy)
    st = storage.inspect(storage.context(models, tmp_path / "workspace"))
    assert calls and st.incidents == (1, 1)


def test_inspect_says_busy_in_plain_words_instead_of_blank_or_missing(tmp_path, monkeypatch):
    """WHY（P1-M1 行為驗證者實測：外部程式拿著事件檔的鎖 40 秒，待辦頁一片空白、沒有任何訊息，違反 Rule 12）：
    鎖逾時要明講「另一個程式正在寫入、請稍後重新整理」；不能整段畫面失敗，也不能當成「事件紀錄不見了」
    （上次記得有 1 件、這次讀到 0 件會被誤判成遺失），更不能把這次的結果記成新的基準。"""
    from health_index.deploy import storage
    from health_index.deploy.filelock import LockBusy
    models = tmp_path / "models"
    _open(IncidentStore(str(models / "incidents.json")))
    ctx = storage.context(models, tmp_path / "workspace")
    storage.remember(ctx, storage.inspect(ctx))                 # 上次看到 1 件

    def busy(self):
        raise LockBusy("另一個程式正在寫入，請稍後再試（測試）。")

    monkeypatch.setattr(IncidentStore, "snapshot", busy)
    st = storage.inspect(ctx)
    codes = set(st.codes)
    assert "incidents_busy" in codes and "incidents_missing" not in codes and "incidents_corrupt" not in codes
    issue = next(i for i in st.issues if i.code == "incidents_busy")
    assert "稍後重新整理" in issue.title and "open_incident" in issue.blocks
    assert any("正被另一個程式寫入" in line for line in storage._verify_dirs(
        models, tmp_path / "workspace", models / "registry.json", models / "incidents.json"))


def test_snapshot_distinguishes_missing_file_and_creates_nothing(tmp_path):
    """WHY：storage 要分辨「找不到檔案」與「空清單」（P0-3）；純讀不得建資料夾或鎖檔。"""
    folder = tmp_path / "none"
    assert IncidentStore(str(folder / "incidents.json")).snapshot() is None
    assert IncidentStore(str(folder / "incidents.json")).list() == []
    assert not folder.exists()


# ---------------- 檔案鎖 ----------------

_HOLDER = r"""
import sys, time
sys.path.insert(0, sys.argv[3])
from health_index.deploy.filelock import file_lock
with file_lock(sys.argv[1]):
    open(sys.argv[2], "w").close()
    time.sleep(60)
"""


def _hold_in_child(tmp_path, target):
    ready = str(tmp_path / "held")
    proc = subprocess.Popen([sys.executable, "-c", _HOLDER, target, ready, _SRC],
                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    deadline = time.time() + 60
    while not os.path.exists(ready):
        assert time.time() < deadline and proc.poll() is None
        time.sleep(0.01)
    return proc


def test_lock_held_by_other_program_times_out_with_plain_message_and_is_freed_on_kill(tmp_path):
    """WHY：別的程式正在寫 → 等到逾時明講「另一個程式正在寫入」，不無聲蓋掉；那個程式當掉（被關掉）時
    作業系統要自動放掉鎖，不能留下永久卡住的鎖檔。"""
    from health_index.deploy.filelock import LockBusy, file_lock
    target = str(tmp_path / "incidents.json")
    proc = _hold_in_child(tmp_path, target)
    try:
        t = time.perf_counter()
        with pytest.raises(LockBusy, match="另一個程式正在寫入"):
            with file_lock(target, timeout_s=0.5):
                pass
        assert time.perf_counter() - t < 5
        with pytest.raises(LockBusy):
            with file_lock(target, blocking=False):
                pass
    finally:
        proc.kill()
        proc.wait(timeout=30)
    with file_lock(target, timeout_s=10):
        pass


def test_lock_serialises_threads_without_busy_wait_failure(tmp_path):
    """WHY：不同執行緒要排隊拿同一把鎖（不是同一執行緒的重入）；持有者放掉後等待者拿得到。"""
    from health_index.deploy.filelock import LockBusy, file_lock
    target = str(tmp_path / "x.json")
    entered, release, result = threading.Event(), threading.Event(), {}

    def holder():
        with file_lock(target):
            entered.set()
            release.wait(10)

    th = threading.Thread(target=holder)
    th.start()
    entered.wait(10)
    with pytest.raises(LockBusy):
        with file_lock(target, timeout_s=0.2):
            pass

    def waiter():
        with file_lock(target, timeout_s=10):
            result["ok"] = True

    w = threading.Thread(target=waiter)
    w.start()
    time.sleep(0.1)
    release.set()
    th.join(10)
    w.join(10)
    assert result.get("ok") is True


def test_backup_does_not_pack_lock_files(tmp_path):
    """WHY（§8.1）：.lock 只是鎖、沒有資料；打包進備份會讓還原後多出無意義的檔，持鎖時還可能讀不到。"""
    import socket
    import zipfile
    from health_index.deploy import storage
    models, data = tmp_path / "models", tmp_path / "workspace"
    _open(IncidentStore(str(models / "incidents.json")))
    assert (models / "incidents.json.lock").exists()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    path = storage.backup(storage.context(models, data), tmp_path / "out", port=port)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    assert "models/incidents.json" in names and not any(n.endswith(".lock") for n in names)


# ---------------- 畫面與匯出 ----------------

def test_csv_has_closer_history_and_opens_in_excel(tmp_path):
    """WHY：匯出是稽核留痕；要有關案人與歷程，且開頭帶 BOM，Excel 直接開中文不亂碼。"""
    from health_index.deploy import demo
    s = _store(tmp_path)
    inc = _open(s)
    s.ack(inc.id, by="甲", at=_T1, expected_status_rev=0)
    s.close(inc.id, note="更換感測器", by="乙", at=_T2, expected_status_rev=1)
    text = demo.incidents_to_csv(s.list())
    assert text.startswith("﻿")
    header = text.lstrip("﻿").splitlines()[0].split(",")
    assert header[:16] == ["id", "product", "kind", "detected_at", "opened_at", "severity", "status", "health",
                           "confidence", "top_cause", "ack_by", "ack_at", "closed_at", "mttr_sec", "close_reason",
                           "close_note"]                                    # 舊欄位順序不變，新欄加在後面
    assert "closed_by" in header and "history" in header
    import csv as _csv
    import io
    row = next(_csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    assert row["ack_by"] == "甲" and row["closed_by"] == "乙" and "乙" in row["history"]


def test_event_cards_show_history_reopen_and_carry_seen_revision(tmp_path):
    """WHY：畫面要看得到處理歷程與關案人、已關案可重開；每張卡帶「看到的版本」，按鈕才能偵測舊畫面。"""
    from frontend import workbench as wb
    s = _store(tmp_path)
    a = _open(s, product="A")
    b = _open(s, product="B")
    s.ack(a.id, by="甲", at=_T1, expected_status_rev=0)
    s.close(b.id, note="更換感測器", by="乙", at=_T2, expected_status_rev=0)
    view = wb.event_list({"incidents": s.list()}, {"A": "A 線", "B": "B 線"}, "all")
    text = str(view)
    assert "'type': 'reopen-inc'" in text and "'type': 'reopen-reason'" in text
    assert "'type': 'rev-inc'" in text
    assert "處理歷程" in text and "關案人：乙" in text and "負責人：甲" in text
    assert "認領" in text and "關案（完成處置）" in text


def test_act_on_incident_reopen_and_stale_revision(tmp_path):
    """WHY：網頁動作一律帶畫面上看到的版本號；重開必填姓名與理由。"""
    from frontend.workbench import act_on_incident
    path = str(tmp_path / "events.json")
    s = IncidentStore(path)
    inc = _open(s)
    act_on_incident(path, inc.id, "close", "乙", note="ok", expected_status_rev=0)
    with pytest.raises(ValueError, match="理由"):
        act_on_incident(path, inc.id, "reopen", "丙", reason="", expected_status_rev=1)
    with pytest.raises(IncidentChanged):
        act_on_incident(path, inc.id, "close", "丁", note="also", expected_status_rev=0)
    assert act_on_incident(path, inc.id, "reopen", "丙", reason="又超標", expected_status_rev=1).status == "open"


def test_event_action_conflict_shows_yellow_box_and_refreshes(tmp_path, monkeypatch):
    """手動驗收的自動版 WHY：兩個分頁同時關同一件，第二個要看到黃框（誰、何時）且畫面重新整理，不是無聲失敗。"""
    from types import SimpleNamespace
    from frontend import demo_app as ui
    path = str(tmp_path / "events.json")
    monkeypatch.setattr(ui, "_INCIDENTS", path)
    s = IncidentStore(path)
    inc = _open(s)
    s.close(inc.id, note="已處理", by="乙", at=_T2, expected_status_rev=0)
    trig = {"type": "close-inc", "id": inc.id}
    states = [[{"id": {"type": "note-inc", "id": inc.id}, "value": "我也處理了"}],
              [{"id": {"type": "reason-inc", "id": inc.id}, "value": "real"}],
              [{"id": {"type": "rev-inc", "id": inc.id}, "value": 0}],
              []]
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=trig, triggered=[{"value": 1}], states_list=states))
    refresh, box = ui._event_action([1], [1], [], ["我也處理了"], ["real"], [0], [], "丁", 3)
    assert refresh == 4                                             # 畫面重新整理
    assert "pg-notice warning" in str(box) and "乙" in str(box) and "10:05" in str(box)
    assert _get(s, inc.id)["closed_by"] == "乙" and _get(s, inc.id)["close_note"] == "已處理"
