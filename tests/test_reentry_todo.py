"""P1-6 批次 A3：「換線回來的那一段」表格的「待辦」欄＋換線回來時間的時區（WHY 測試，Rule 9）。

WHY（待辦欄，設計 §5.1、T-R18b）：換線回來「還留著偏移／較晚才確認偏移」的段一定伴隨持續告警，自動監控會為它開
**一件**待辦；使用者在表格上要看到「就是哪一件、現在處理到哪裡」，才能從換線回來的判定直接接到處理流程。這一欄
**必須查真的待辦**：
- 查不到就照實寫「尚未開待辦」並寫出自動監控上次何時執行（從沒執行過要明講）；絕不能寫「已開待辦」；
- 對應的是**這段第一個持續異常期間**（與待辦去重同一個判斷：同一條線、製程種類、資料期間有交集）。第一輪設計用
  「起點到段尾」，同一段第 20 窗另起的那件也會被對到，表格就可能顯示那一件（例如已結案）的狀態——使用者會以為
  換線回來的偏移已經處理完；
- 刪掉重建的同代號線、品質種類的待辦不得被對到。

WHY（時區，post_p2_plan 待補）：自家資料線的時間存成 UTC，A2 的表格、判定文字與圖上標註照字串原樣印，和首頁、
產線頁其他地方（shown_time：換成台灣時間）差 8 小時。換線回來的時間一律依 shown_time 規則：有時區換成台灣時間並
標明、沒有時區照原樣並標「資料未標時區」（不猜）。

這些測試在下列任一情況回來時必須失敗：沒查到卻說有待辦；對到同段後面另起的那一件；對到別條線或品質待辦；換線
回來的時間又照 UTC 原樣印、或沒標時區。

設計：docs/handoff/designs/p1/reentry_design_final3.md §5.1、§9 T-R18b、§10 批次 A3（addendum 優先）。
"""
import os
import re
from types import SimpleNamespace

import numpy as np
import pytest

from health_index.deploy import demo, episodes, events, monitor, reentry
from health_index.deploy.events import IncidentStore
from test_incident_episodes import _upsert
from test_reentry import _frame, _run_rows
from test_reentry_ui import _AT, _rows, _text

_LINE = {"id": "a-line", "created_at": "2026-01-01T00:00:00+08:00", "display_name": "A 線"}
_W = 10  # 每窗 10 列、每列 3 分鐘（test_reentry._frame）


def _timeline(pattern, *, tz=None):
    """A（60 列，建模用）→ B（30 列）→ A（回來，每字元一窗：'.' 未超標、'X' 超標），與 poll_once 同樣的連續計數。
    判定、段落與 point 標註一律由 ``reentry.reentries``／``annotate_points`` 產生（不在測試手寫）。"""
    spec = [dict(product="A", n=60), dict(product="B", n=30), dict(product="A", n=_W * len(pattern))]
    f = _frame(spec)
    if tz:
        f["timestamp"] = f["timestamp"].dt.tz_localize(tz)
    train = _run_rows(spec, 0)
    segs = np.asarray(demo._timeline_scope(SimpleNamespace(training_rows=train), f, _W, 30.0)["segments"])
    pts = []
    for seg, start, pat in ((0, 0, "......"), (int(segs[90]), 90, pattern)):
        cons = 0
        for i, c in enumerate(pat):
            s = start + i * _W
            raw = c == "X"
            cons = cons + 1 if raw else 0
            pts.append(dict(start=s, end=s + _W, ts=str(f["timestamp"].iloc[s]),
                            evaluated_at=str(f["timestamp"].iloc[s + _W - 1]), segment=seg, raw_alarm=raw,
                            persisted_alarm=cons >= 2, consecutive=cons,
                            status="alarm" if cons >= 2 else ("pending" if raw else "healthy"),
                            health_index=0.3 if raw else 0.95, confidence=0.9, evidence_id=f"v1-{s}",
                            data_product="A"))
    ev = reentry.evidence_of(None)
    items = reentry.reentries(pts, f, segs, k=2, stop_gap_minutes=30.0, stop_gap_source="line", training_rows=train,
                              evidence=ev)
    reentry.annotate_points(pts, items)
    return {"reentries": items, "reentry_unavailable": None, "reentry_evidence": ev, "window": _W,
            "persistence_k": 2, "points": pts, "all_points": pts, "excluded_windows": []}


def _episodes(tl):
    """自動監控開案用的同一組期間（``episodes.incident_episodes``；monitor 的 static 模式也是這樣算）。"""
    return episodes.incident_episodes(episodes.timeline_points(tl), "process")


def _block(tl, incidents, status=None, *, line=_LINE):
    from frontend import workbench as wb
    return wb.reentry_block(tl, incidents=incidents, monitor_status=status, line=line)


def _todo_cells(block):
    """表格每列最後一格（「待辦」欄）的文字，新到舊。"""
    return [_text(tr.children[-1]) for tr in _rows(block)]


def _never(tmp_path):
    """真的 ``monitor.status``：空的資料夾＝自動監控還沒有執行過（唯讀，不建檔）。"""
    md, ws = tmp_path / "m", tmp_path / "w"
    md.mkdir()
    ws.mkdir()
    s = monitor.status(str(md), str(ws))
    assert s["state"] == "never" and not os.listdir(ws), "前置：讀狀態不得建檔"
    return s


# ---------------------------------------------------------------- T-R18b 待辦欄


def test_tr18b_no_case_and_monitor_never_ran_says_so(tmp_path):
    """T-R18b WHY：還留著偏移的段，監控從未執行時一定沒有待辦——要寫「尚未開待辦（自動監控還沒有執行過）」，
    不得寫「已開待辦」（Rule 12：不宣稱不存在的待辦）。不傳 incidents（A2 的呼叫）時沒有「待辦」欄。"""
    tl = _timeline("XXX.....")
    assert [it["verdict"] for it in tl["reentries"]] == ["residual"], "前置：回來就持續超標＝還留著偏移"
    block = _block(tl, [], _never(tmp_path))
    assert "待辦" in _text(block.children) and _todo_cells(block) == ["尚未開待辦（自動監控還沒有執行過）"]
    assert "已開待辦" not in _text(block)
    from frontend import workbench as wb
    a2 = wb.reentry_block(tl)
    heads = [_text(th) for th in _find_th(a2)]
    assert heads and "待辦" not in heads, "前置：A2 的呼叫（不傳 incidents）維持四欄"
    assert len(heads) == 4 and len(_find_th(block)) == 5


def _find_th(block):
    from dash import html
    from test_reentry_ui import _find
    return _find(block, html.Th)


def test_tr18b_found_case_shows_number_and_live_status(tmp_path):
    """T-R18b WHY：查到對應的待辦就寫編號與目前狀態（待認領／處理中／已結案）；狀態跟著待辦走，不是開案當下的快照。
    較晚才確認偏移（drift_later）的段同樣要對到它自己的那一件。"""
    tl = _timeline("XXXX")
    assert tl["reentries"][0]["verdict"] == "residual"
    store = IncidentStore(str(tmp_path / "inc.json"))
    eps = _episodes(tl)
    assert len(eps) == 1 and eps[0]["end_reason"] is None, "前置：資料到此為止仍在持續告警"
    assert _upsert(store, eps[0], line=_LINE)[1] == "created"
    assert _todo_cells(_block(tl, store.list(), _never(tmp_path))) == ["待辦 #INC-0001（待認領）"]
    store.ack("INC-0001", by="王工", at="2026-10-08T09:00:00+08:00")
    assert _todo_cells(_block(tl, store.list())) == ["待辦 #INC-0001（處理中）"]
    store.close("INC-0001", note="已調整", by="王工", at="2026-10-08T10:05:00+08:00")
    closed = _todo_cells(_block(tl, store.list()))[0]
    assert closed.startswith("待辦 #INC-0001（") and "已於 10/08 10:05 結案" in closed and "台灣時間" in closed

    later = _timeline("....XX")
    assert later["reentries"][0]["verdict"] == "drift_later", "前置：回來後前 2 段沒有超標"
    s2 = IncidentStore(str(tmp_path / "inc2.json"))
    _upsert(s2, _episodes(later)[0], line=_LINE)
    assert _todo_cells(_block(later, s2.list())) == ["待辦 #INC-0001（待認領）"]


@pytest.mark.parametrize("later_first", [False, True])
def test_tr18b_first_episode_of_the_segment_not_the_one_at_window_20(tmp_path, later_first):
    """T-R18b WHY（第二輪 R2-S4）：同一段第 1 窗與第 20 窗各一段持續異常＝各一件待辦；第 20 窗那件已結案時，表格要
    顯示**第 1 件**的狀態（這裡第 1 件的異常已解除、還沒結案）。第一輪的「起點到段尾」會同時對到兩件——第 20 窗那件
    先開（編號較小）時就會顯示它的「已結案」，讓人以為換線回來的偏移已經處理完。"""
    tl = _timeline("XX." + "." * 16 + "XX" + "...")
    it = tl["reentries"][0]
    assert it["verdict"] == "residual" and it["recovered"], "前置：回來第 1 段起超標、之後解除"
    eps = _episodes(tl)
    assert len(eps) == 2 and eps[0]["start_row"] == 90 and eps[1]["start_row"] == 90 + 19 * _W
    store = IncidentStore(str(tmp_path / "inc.json"))
    order = [1, 0] if later_first else [0, 1]
    ids = {i: _upsert(store, eps[i], line=_LINE)[0]["id"] for i in order}
    store.close(ids[1], note="處理完", by="王工", at="2026-10-08T10:05:00+08:00")
    cell = _todo_cells(_block(tl, store.list()))[0]
    assert cell.startswith(f"待辦 #{ids[0]}（"), cell
    assert ids[1] not in cell and "結案" in cell and "已結案" not in cell and "已於" in cell and "解除" in cell
    # 只有第 20 窗那件（第 1 段異常沒有開案）→ 不得借用它的狀態
    only_later = [x for x in store.list() if x["id"] == ids[1]]
    assert _todo_cells(_block(tl, only_later))[0].startswith("尚未開待辦")


def test_tr18b_other_line_quality_kind_and_earliest_of_many(tmp_path):
    """T-R18b WHY：「同一條線」看線身分（代號＋建立時間；刪掉重建的同代號線不得接到舊線的待辦），種類只看製程（品質
    待辦另有自己的期間）；同一段對到多件時取最早那件（與自動監控「併入最早一件」一致）。"""
    tl = _timeline("XXX.....")
    ep = _episodes(tl)[0]
    store = IncidentStore(str(tmp_path / "inc.json"))
    rebuilt = dict(_LINE, created_at="2026-02-01T00:00:00+08:00")
    _upsert(store, ep, line=rebuilt)
    _upsert(store, ep, line=_LINE, kind="quality")
    assert len(store.list()) == 2, "前置：兩件都與這段期間重疊"
    assert _todo_cells(_block(tl, store.list()))[0].startswith("尚未開待辦")
    _upsert(store, ep, line=_LINE)
    mine = next(x for x in store.list() if x["kind"] == "process" and x["line"]["created_at"] == _LINE["created_at"])
    twin = dict(mine, id="INC-0009", status="ack")  # 同線同期間的另一件（人手併案前的舊資料）
    assert int(twin["id"][-4:]) > int(mine["id"][-4:]), "前置：另一件編號較晚"
    assert _todo_cells(_block(tl, [twin, *store.list()]))[0].startswith(f"待辦 #{mine['id']}（")


def test_tr18b_not_found_writes_when_monitor_last_ran_and_why_it_did_not_write():
    """T-R18b WHY：查不到時要讓人知道是「監控還沒跑到」還是「跑了但沒有寫入」：寫自動監控上次執行的時間（依 shown_time
    規則換成台灣時間並標明）；這條線上一輪沒寫入待辦（storage 擋寫等）時沿用監控線狀態的白話原因；狀態讀不到要明講。"""
    tl = _timeline("XXX.....")
    ran = {"state": "ok", "last_run": {"started_at": "2026-10-08T02:00:00+00:00",
                                       "finished_at": "2026-10-08T02:05:00+00:00"}, "lines": {}}
    assert _todo_cells(_block(tl, [], ran)) == ["尚未開待辦（自動監控上次執行：10/08 10:05，台灣時間）"]
    blocked = "待辦這輪沒有寫入：模型資料夾不見了（分數已保存，下一輪補寫）"
    body = {"last": {"at": "2026-10-08T03:00:00+00:00", "ok": False, "stage": "incidents", "message": blocked}}
    cell = _todo_cells(_block(tl, [], dict(ran, lines={monitor.line_key(_LINE): body})))[0]
    assert cell.startswith("尚未開待辦（自動監控上次執行：10/08 11:00，台灣時間") and blocked in cell
    unknown = {"state": "unknown", "tone": "unknown", "text": "自動監控狀態讀不到：x", "lines": {}}
    assert _todo_cells(_block(tl, [], unknown)) == ["尚未開待辦（自動監控狀態讀不到）"]
    assert all("已開待辦" not in _text(_block(tl, [], s)) for s in (ran, unknown, None))


def test_tr18b_only_residual_and_drift_later_rows_look_up_cases(tmp_path):
    """WHY：乾淨／無法判定的段沒有持續告警，不會有待辦；那幾列寫「—」，不寫「尚未開待辦」（不暗示應該要有）。"""
    tl = _timeline("....")
    assert tl["reentries"][0]["verdict"] == "clean"
    assert _todo_cells(_block(tl, [], _never(tmp_path))) == ["—"]


def test_episode_overlaps_is_the_same_judgement_as_upsert(tmp_path):
    """WHY（設計 §5.1：與 ``upsert_episode`` 的候選條件同一個判斷，抽成 ``events.episode_overlaps``）：待辦欄說「對到」
    的那一件，必須正是自動監控會併入的那一件；兩邊各寫一套會漂移。逐一比對：同線同種類重疊、別條線、品質種類、時間
    不重疊、舊案（沒有線身分）。"""
    base = _episodes(_timeline("XXX....." + "." * 10 + "XX"))
    ep, far = base[0], base[1]
    variants = [(_LINE, "process", ep), (dict(_LINE, created_at="2026-02-01T00:00:00+08:00"), "process", ep),
                (_LINE, "quality", ep), (_LINE, "process", far)]
    for i, (line, kind, opened) in enumerate(variants):
        store = IncidentStore(str(tmp_path / f"v{i}.json"))
        _upsert(store, opened, line=line, kind=kind)
        rec = store.list()[0]
        expect = events.episode_overlaps(rec, _LINE, "process", ep)
        _, outcome = store.upsert_episode(
            line=_LINE, kind="process", episode=ep, evidence={"key": "static|v9|ds"}, severity="warning", health=0.3,
            confidence=0.9, top_cause="p1", top_contributors=[], direction=None, n_layers_consistent=1,
            data_product="A", source_mode="static", model_version="v9", create=False)
        assert (outcome != "skipped") == expect, (i, outcome, expect)
    assert [events.episode_overlaps(IncidentStore(str(tmp_path / f"v{i}.json")).list()[0], _LINE, "process", ep)
            for i in range(4)] == [True, False, False, False]


# ---------------------------------------------------------------- 時區（A2 待補：自家資料線差 8 小時）


def test_reentry_times_follow_shown_time_rule_for_aware_and_naive_data():
    """WHY：同一份資料、同一個段落：時間有時區（自家資料存 UTC）→ 表格的回來時間、判定裡的時間、圖上標註都換成
    台灣時間並標明；沒有時區（示範資料）→ 照原樣並標「資料未標時區」。曾經照 UTC 原樣印，和首頁差 8 小時。"""
    aware, naive = _timeline("XX......", tz="UTC"), _timeline("XX......")
    a_it, n_it = aware["reentries"][0], naive["reentries"][0]
    assert a_it["start_ts"].endswith("+00:00") and n_it["start_ts"] == "2026-01-01 04:30:00", "前置：同一列的時間"
    a_row, n_row = _rows(_block(aware, None, line=None)), _rows(_block(naive, None, line=None))
    a_start, n_start = _text(a_row[0].children[0]), _text(n_row[0].children[0])
    assert "01/01 12:30" in a_start and "台灣時間" in a_start and "04:30" not in a_start
    assert "01/01 04:30" in n_start and "資料未標時區" in n_start and "台灣時間" not in n_start
    # 判定裡的時間（持續告警的起訖、資料最後一筆）
    assert "（01/01 12:30–01/01 13:27，台灣時間）" in a_it["label"] and "04:30" not in a_it["label"]
    assert "（截至資料最後一筆 01/01 16:27，台灣時間）" in a_it["label"]
    assert "（01/01 04:30–01/01 05:27，資料未標時區）" in n_it["label"]
    assert "（截至資料最後一筆 01/01 08:27，資料未標時區）" in n_it["label"] and "台灣時間" not in n_it["label"]
    tail = _timeline(".X", tz="UTC")["reentries"][0]
    assert tail["reason"] == "unconfirmed_tail" and "資料到此為止（截至 01/01 13:27，台灣時間）" in tail["label"]
    # 圖上的起點標註
    a_mark = next(p["reentry_mark_text"] for p in aware["points"] if p.get("reentry_mark") == "start")
    n_mark = next(p["reentry_mark_text"] for p in naive["points"] if p.get("reentry_mark") == "start")
    assert "12:30" in a_mark and "台灣時間" in a_mark and "04:30" not in a_mark
    assert "04:30" in n_mark and "資料未標時區" in n_mark


def test_first_complete_window_and_unscored_note_use_the_same_rule():
    """WHY（T-R18d 的時間）：回來後第一個完整時段的時間與回來時間同一條規則，不得一個換算、一個照原樣。"""
    it = {"start_ts": "2026-01-03 09:00:00+00:00", "first_window_ts": "2026-01-03 09:23:00+00:00",
          "unscored_minutes": 23.0}
    text = reentry.start_text(it)
    assert text.startswith("01/03 17:00 起（台灣時間") and "第一個完整時段 01/03 17:23 起" in text
    assert "09:" not in text
    naive = reentry.start_text({"start_ts": "2026-01-03 09:00:00", "first_window_ts": None})
    assert naive.startswith("01/03 09:00 起（資料未標時區") and "還沒有完整時段" in naive


def test_case_cleared_time_keeps_naive_data_as_is(tmp_path):
    """WHY（待辦欄新加的時間）：待辦存的是 UTC；資料本身沒有時區時要換回原本的寫法、標「資料未標時區」（與待辦卡片的
    ``incident_time`` 同規則），有時區的資料換成台灣時間。"""
    for tz, want, zone in ((None, "01/01 05:57", "資料未標時區"), ("UTC", "01/01 13:57", "台灣時間")):
        tl = _timeline("XX......", tz=tz)
        store = IncidentStore(str(tmp_path / f"inc-{tz}.json"))
        _upsert(store, _episodes(tl)[0], line=_LINE)
        cell = _todo_cells(_block(tl, store.list()))[0]
        assert f"異常已於 {want} 解除" in cell and zone in cell and "請確認後結案" in cell, (tz, cell)


def test_csv_reentry_text_carries_no_clock_time():
    """WHY：CSV 的 reentry_zh 與畫面短標籤同一份文字；它不含任何時刻（時間只在 ts／start 欄，原樣保留資料的寫法），
    所以不會有「換算了一半」的時間。之後若有人把時間加進短標籤，這條會紅、提醒要照 shown_time 規則。"""
    tl = _timeline("XX......", tz="UTC")
    csv_text = demo.timeline_to_csv(tl["all_points"])
    zh = [p["reentry_zh"] for p in tl["all_points"] if p.get("reentry_zh")]
    assert zh and all(z in csv_text for z in zh)
    assert not any(re.search(r"\d{1,2}:\d{2}", z) for z in zh)


# ---------------------------------------------------------------- 呼叫端：產線明細與異常證據


@pytest.fixture(scope="module")
def line(tmp_path_factory):
    d = tmp_path_factory.mktemp("line_a3")
    reg, md, inc, ws = str(d / "registry.json"), str(d), str(d / "inc.json"), d / "ws"
    ws.mkdir()
    p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    demo.activate_model_for_process(reg, md, str(ws), r["model"]["id"], by="王工", at=_AT)
    rec = next(m for m in demo.model_history(reg, p["id"])["models"] if m["id"] == r["model"]["id"])
    return SimpleNamespace(reg=reg, md=md, inc=inc, ws=str(ws), pid=p["id"], rec=rec,
                           bundle_path=os.path.join(md, rec["path"]))


def test_tr18b_line_page_and_evidence_page_pass_the_line_cases(line, monkeypatch):
    """T-R18b WHY（呼叫端）：產線明細與異常證據都要傳入這條線的待辦與自動監控狀態，兩頁的「待辦」欄一致：監控沒跑過時
    寫「尚未開待辦（自動監控還沒有執行過）」；自動監控為那段第一個持續異常開了待辦後，兩頁都寫同一個編號。"""
    from frontend import demo_app as ui, fleet as flt
    from health_index.deploy import policy
    from health_index.deploy.assets import AssetStore
    tl = demo.score_timeline(line.bundle_path, "synthetic", window=None, stop_gap_minutes=30,
                             stop_gap_source="global", acceptance=line.rec.get("acceptance"),
                             activation_mode=line.rec.get("activation_mode"))
    bad = [it for it in tl["reentries"] if it["verdict"] in ("residual", "drift_later")]
    assert bad, "前置：synthetic 有還留著偏移的回來段"
    for k, v in (("_MODELS_DIR", line.md), ("_REGISTRY", line.reg), ("_INCIDENTS", line.inc), ("_DATA_DIR", line.ws)):
        monkeypatch.setattr(ui, k, v)
    bundle = {"bundle_path": line.bundle_path, "dataset": "synthetic", "process_id": line.pid,
              "display_name": "合成線", "model_id": line.rec["id"]}

    def pages():
        d = flt.line_detail_data(line.reg, line.md, line.inc, line.pid, window=60, workspace_dir=line.ws)
        return _text(flt.detail_panel(d)), _text(ui._run("results", bundle, "synthetic", 60)[0])
    for page in pages():
        assert "尚未開待辦（自動監控還沒有執行過）" in page and "已開待辦" not in page
    ref = policy.line_ref(AssetStore(line.reg).get_process(line.pid))
    first = bad[0]
    ep = next(e for e in _episodes(tl) if e["start_row"] >= first["start_row"])
    _upsert(IncidentStore(line.inc), ep, line=ref)
    for page in pages():
        assert "待辦 #INC-0001（" in page, page[-400:]


def test_evidence_chart_axis_and_reentry_mark_use_the_same_clock():
    """WHY（A3 第一輪驗證者：異常證據圖差 8 小時）：起點標註改成台灣時間後，異常證據頁的圖若仍拿 UTC 原字串當 x 軸
    （Plotly 會忽略字串裡的時差、直接當牆鐘時間畫），標註寫「12:30（台灣時間）」卻畫在刻度 04:30 的位置，hover 也寫
    04:30——同一張圖兩種口徑，正是本批要消除的「差 8 小時」。有時區的資料：所有 x（曲線、告警 ✕、起點線、回歸期底色
    兩緣）都換成台灣時間的牆鐘寫法，橫軸標明「台灣時間」；沒有時區：照原樣，橫軸標「資料未標時區」，不猜。
    下鑽只用 customdata 的 [start, win]，不受 x 換算影響。"""
    import pandas as pd
    from frontend import demo_app as ui

    def clock(x):  # Plotly 畫的位置＝字串的牆鐘時間（忽略時差）
        return pd.Timestamp(str(x)).tz_localize(None) if pd.Timestamp(str(x)).tzinfo else pd.Timestamp(str(x))

    for tz, zone, mark_hm in (("UTC", "台灣時間", "12:30"), (None, "資料未標時區", "04:30")):
        tl = _timeline("XX......", tz=tz)
        pts = tl["points"]
        fig = ui._timeline_fig(pts, 0.6)
        i0 = next(i for i, p in enumerate(pts) if p.get("reentry_mark") == "start")
        note = next(a for a in fig.layout.annotations if a.text == pts[i0]["reentry_mark_text"])
        assert mark_hm in note.text and zone in note.text, "前置：標註依 shown_time 規則"
        x0 = clock(note.x)
        assert x0.strftime("%H:%M") == mark_hm, (tz, note.x, note.text)  # 標註畫在它寫的那個時刻
        assert clock(fig.data[0].x[i0]) == x0  # hover「時間 %{x}」與軸刻度同一個口徑
        line_x = [s.x0 for s in fig.layout.shapes if s.type == "line" and s.x0 == s.x1]
        rect = next(s for s in fig.layout.shapes if s.type == "rect")
        assert x0 in [clock(x) for x in line_x] and clock(rect.x0) == x0
        j = max(i for i, p in enumerate(pts) if p.get("reentry_mark") in ("start", "period"))
        want_end = pd.Timestamp(pts[j]["evaluated_at"])
        want_end = want_end.tz_convert("Asia/Taipei").tz_localize(None) if want_end.tzinfo else want_end
        assert clock(rect.x1) == want_end  # 底色右緣同口徑
        alarm = next(t for t in fig.data if t.name == "告警")
        al_pts = [p for p in pts if p["persisted_alarm"]]
        assert [clock(x) for x in alarm.x] == [clock(fig.data[0].x[pts.index(p)]) for p in al_pts]
        assert zone in fig.layout.xaxis.title.text
        assert list(fig.data[0].customdata[i0][-2:]) == [pts[i0]["start"], pts[i0]["end"] - pts[i0]["start"]]


@pytest.mark.parametrize("tz", ["UTC", None])
def test_evidence_page_ymap_uses_the_same_clock_as_the_timeline(line, monkeypatch, tz):
    """WHY（A3 第二輪驗證者：同頁兩種口徑）：健康時間線改用台灣時間畫之後，緊接在下方的 L3 軟測量圖（Ŷ 預測、
    conformal 帶、實際 Y、品質飄移 ✕）若仍拿 UTC 原字串當 x，同一個窗在上圖是 08:00、下圖是 00:00，上圖告警 ✕ 與
    下圖品質飄移 ✕ 差 8 小時——正是本批要消除的「差 8 小時」，而且是修正上圖時造成的。兩張圖同一窗的牆鐘時間必須
    相同、橫軸標題標明同一個口徑；沒有時區的資料兩張圖都照原樣、標「資料未標時區」。"""
    import pandas as pd
    from frontend import demo_app as ui
    for k, v in (("_MODELS_DIR", line.md), ("_REGISTRY", line.reg), ("_INCIDENTS", line.inc), ("_DATA_DIR", line.ws)):
        monkeypatch.setattr(ui, k, v)
    real = demo.score_timeline

    def with_clock_and_y(*a, **kw):  # 把資料時間寫成 UTC（或不帶時區）並給 Y 映射欄位；其餘照真的評分結果
        tl = real(*a, **kw)
        t0 = pd.Timestamp("2026-01-01 00:00:00", tz=tz)
        for i, p in enumerate(tl.get("all_points", tl["points"])):
            p["ts"] = str(t0 + pd.Timedelta(minutes=3 * i))
            p["evaluated_at"] = str(t0 + pd.Timedelta(minutes=3 * i + 2))
            p["yhat_mean"], p["yhat_band"] = 1.0 + 0.01 * i, 0.1
            p["y_actual_mean"] = 1.0 if i % 2 == 0 else None
            p["y_quality_persisted"] = i in (1, 2)
        tl["has_y_mapping"] = True
        return tl
    monkeypatch.setattr(demo, "score_timeline", with_clock_and_y)
    bundle = {"bundle_path": line.bundle_path, "dataset": "synthetic", "process_id": line.pid,
              "display_name": "合成線", "model_id": line.rec["id"]}
    _, fig, ymap, pts = ui._run("results", bundle, "synthetic", 60)
    assert pts and fig.data, "前置：異常證據頁有畫圖"
    top = list(fig.data[0].x)
    yhat = next(t for t in ymap.data if t.name == "Ŷ 軟測量預測")
    assert list(yhat.x) == top, (tz, top[:2], list(yhat.x)[:2])  # 同一窗、同一個牆鐘時間
    band = next(t for t in ymap.data if t.name.startswith("conformal"))
    assert list(band.x) == top + top[::-1]
    ya = next(t for t in ymap.data if t.name.startswith("實際 Y"))
    assert list(ya.x) == [top[i] for i, p in enumerate(pts) if p.get("y_actual_mean") is not None]
    qx = next(t for t in ymap.data if t.name == "品質飄移告警")
    assert list(qx.x) == [top[i] for i, p in enumerate(pts) if p.get("y_quality_persisted")]
    zone = "台灣時間" if tz else "資料未標時區"
    assert top[0] == ("2026-01-01 08:00:00" if tz else "2026-01-01 00:00:00")
    assert zone in fig.layout.xaxis.title.text and ymap.layout.xaxis.title.text == fig.layout.xaxis.title.text
