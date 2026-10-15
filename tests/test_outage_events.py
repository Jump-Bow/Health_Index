"""GAP-R1.1.2.3-a 資料停送記成事件（試用優先 A 第一段第 5 步）WHY 測試（Rule 9）。

WHY：綁了資料來源的產線，來源停了、不再送新資料時，改版前系統只加一行每輪重算的黃字，首頁燈號照樣停在停送前最後一次
的結果（探針：停送 2 小時仍是綠燈、健康度 0.99），恢復後什麼紀錄都沒留。上線標準 R1.1.2.3 要求：超過時限記一件事件、
寫下最後資料時間；恢復時自動記下恢復時間；不得用補值當觀測。R3.3.1／R4.1.1：無法判斷時不得沿用上一筆結果，資料停送的
線主狀態不是健康。

這些測試在下列任一情況回來時必須失敗：不記事件或每輪開新件；恢復不記時間或取錯第一筆新資料；補到／沒補到判斷改用固定值
或開事件時的門檻；時限改用全系統預設或漏加監控間隔；門檻衝突的線也開關事件；以資料時間（watermark）判斷停送；所有收資料
失敗都說成「連不上」；退避略過輪一律記「連不上」；停送排到「過期」或「本輪評分失敗」前面；告警線停送後還顯示紅燈或丟掉
「停送前」；舊資料庫說成「沒有停送」；停送文字帶每輪會變的內容（產線頁每 60 秒重畫）；首頁不分原因、按鈕繞路；產線頁上方
仍寫「最後一段：○ 資料源不可得」；改綁時把事件關掉或少了最後資料時間；產品程式出現常見的補值寫法。

時間基準（設計 §6 開頭）：首頁、產線頁與 60 秒簽名的呼叫端不傳 ``now``、用電腦真實的現在判斷「過期」——經過它們的測試
（T-OUT-11、13、14、15）一律用真實現在推出的注入時間，並斷言不是「過期」；直接呼叫 ``stream_asset`` 的測試傳 ``now``；
只讀資料庫或線狀態的測試照夾具用 ``_local``。
"""
import ast
import json
import re
import sqlite3
import textwrap
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from health_index.deploy import demo, monitor, policy
from health_index.deploy.ingest import SourceCatalog
from test_ingest_file import CONTRACT, MAPPING
from test_monitor_stream import W, _body, _csv, _env, _line, _local, _run, _set_gap, _spec, _write

_ROOT = Path(__file__).resolve().parents[1]
WM_0059 = "2026-10-07T16:59:00+00:00"     # 資料時間 2026-10-08 00:59（台北）＝資料流水位（UTC）


def _real(minutes: float = 0) -> str:
    """真實現在往前後推的注入時間（時間基準第 3 點）。"""
    return (datetime.now().astimezone() + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _events(env, key):
    """這條線的停送事件（寫入先後）：[(closed_at, body)]。"""
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    try:
        rows = con.execute("SELECT closed_at, body FROM monitor_outages WHERE line_key=? ORDER BY rowid", (key,)).fetchall()
    finally:
        con.close()
    return [(c, json.loads(b)) for c, b in rows]


def _stored(env, key):
    """線狀態加上自動監控寫入的更新時間（與 ``monitor.status`` 給首頁的同一份）。"""
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    try:
        (b, at), = con.execute("SELECT body, updated_at FROM monitor_lines WHERE line_key=?", (key,)).fetchall()
    finally:
        con.close()
    return {**json.loads(b), "updated_at": at}


def _stopped(env):
    """M20 情境：第 0–59 分鐘於 01:09 收到，之後檔案不變，02:59 再一輪（停送 110 分鐘＞35 分鐘）。"""
    rep = _run(env, now=_local(69))
    assert rep.exit_code == 0
    rep = _run(env, now=_local(179))
    assert rep.exit_code == 0
    return rep


def _asset(env, line):
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    return ov, next(x for x in ov["assets"] if x["process_id"] == line.p["id"])


def _walk(c):
    yield c
    ch = getattr(c, "children", None)
    if isinstance(ch, (list, tuple)):
        for x in ch:
            yield from _walk(x)
    elif ch is not None and not isinstance(ch, (str, int, float)):
        yield from _walk(ch)


def _row(tree, name):
    return next(c for c in _walk(tree) if type(c).__name__ == "Tr" and name in str(c))


def _buttons(tree):
    return [(b.children, b.id) for b in _walk(tree) if type(b).__name__ == "Button"]


# ---------------------------------------------------------------- 驗收句 1、2：開事件、記恢復

def test_t_out_1_a_stop_longer_than_the_limit_opens_exactly_one_event_with_the_last_data_time(tmp_path, monkeypatch):
    """T-OUT-1 WHY（驗收句 1；探針證實改版前什麼都不留）：停送超過「停機門檻＋監控間隔」記一件事件，寫下最後一次收到新
    資料的系統時間、最後一筆資料的資料時間、當時的設定值（含參數表版本，R0.5.1）與收資料紀錄編號；之後沒有新資料的輪不改
    事件、不開第二件；資料庫結構本身也擋下同一條線的第二件停送中。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    rep = _stopped(env)
    [(closed, ev)] = _events(env, line.key)
    body = _body(env, line.key)
    assert closed is None and re.fullmatch(r"[0-9a-f]{32}", ev["id"])
    assert (ev["since"], ev["since_kind"]) == (_local(69), "last_arrival")
    assert (ev["last_data_ts"], ev["last_data_kind"]) == (WM_0059, "stream")
    assert ev["detected_at"] == _local(179) and ev["detected_run_id"] == rep.run_id
    assert ev["detected_ingest_run_id"] and ev["detected_ingest_run_id"] == body["last"]["ingest_run_id"]
    th = ev["threshold"]
    assert (th["minutes"], th["stop_gap_minutes"], th["interval_minutes"], th["stop_gap_source"]) == (35, 30, 5, "global")
    assert th["policy_version"] == int(policy.read(env.data).get("version", 0))
    assert ev["causes"] == [{"kind": "no_new_data", "code": None, "at": _local(179)}]
    assert ev["recovered_at"] is None and ev["source"]["stream_id"] == line.binding["stream_id"]
    # 線狀態只放開事件時固定下來的值（產線頁 60 秒簽名不能每輪變）
    assert body["source"]["outage"] == {
        "open": True, "id": ev["id"], "since": _local(69), "since_kind": "last_arrival", "last_data_ts": WM_0059,
        "last_data_kind": "stream", "detected_at": _local(179), "cause": "no_new_data", "cause_code": None,
        "threshold_minutes": 35.0, "stop_gap_minutes": 30.0, "interval_minutes": 5.0}
    assert _run(env, now=_local(200)).exit_code == 0
    assert _events(env, line.key) == [(None, ev)]
    assert _body(env, line.key)["source"]["outage"]["id"] == ev["id"]   # 同一件，不是每輪重開（或寫入失敗）
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            with con:
                con.execute("INSERT INTO monitor_outages VALUES (?,?,?,?,?)", ("x" * 32, line.key, _local(201), None, "{}"))
    finally:
        con.close()


def test_t_out_2_recovery_records_when_and_the_first_new_data_and_that_the_gap_was_not_filled(tmp_path, monkeypatch):
    """T-OUT-2 WHY（驗收句 2）：收到新資料的那一輪自動記下恢復時間、恢復後第一筆資料的資料時間（本輪新列的第一列，不是
    最後一列）；資料本身的時間也斷了 121 分鐘（≥ 停機門檻）＝沒補到，要讓人知道那段當成停機、沒評分。自動監控兩輪之間
    超過停擺門檻時寫明恢復時間可能更早（恢復時間是「發現」時間）。之後再一輪不開新件。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    _stopped(env)
    _write(line.folder, _csv(list(range(0, 60)) + list(range(180, 240))))
    rep = _run(env, now=_local(249))
    assert rep.exit_code == 0
    [(closed, ev)] = _events(env, line.key)
    assert closed == ev["recovered_at"] == _local(249) and ev["recovered_run_id"] == rep.run_id
    assert ev["recovered_ingest_run_id"] and ev["recovered_ingest_run_id"] == _body(env, line.key)["last"]["ingest_run_id"]
    assert ev["recovered_stream_id"] == line.binding["stream_id"]
    assert ev["first_data_ts_after"] == "2026-10-07T19:00:00+00:00"  # 03:00（台北），本輪新列的第一列
    assert ev["data_gap_minutes"] == pytest.approx(121) and ev["recovery_stop_gap_minutes"] == 30
    assert ev["backfilled"] is False
    assert "實際恢復時間可能更早" in ev["recovery_note"]
    assert _body(env, line.key)["source"]["outage"] == {"open": False}
    assert _run(env, now=_local(255)).exit_code == 0
    assert len(_events(env, line.key)) == 1


def test_t_out_3_backfilled_uses_the_stop_gap_of_the_recovery_round(tmp_path, monkeypatch):
    """T-OUT-3 WHY：「停送了但資料後來補到」（照常評分）和「沒補到」（那段當成停機、不評分）對評分的意義不同；判斷要和
    時間線切段用同一個門檻——恢復那一輪這條線的門檻，不是開事件時的——否則紀錄和趨勢圖矛盾。"""
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    for line in (a, b):
        _write(line.folder, _csv(range(0, 60)))
    _stopped(env)
    _set_gap(env, b, 180)
    _write(a.folder, _csv(range(0, 240)))                                     # A：停送期間的資料後來補齊
    _write(b.folder, _csv(list(range(0, 60)) + list(range(180, 240))))        # B：資料時間斷 121 分鐘
    assert _run(env, now=_local(249)).exit_code == 0
    [(_c, ea)] = _events(env, a.key)
    [(_c, eb)] = _events(env, b.key)
    assert (ea["data_gap_minutes"], ea["backfilled"], ea["recovery_stop_gap_minutes"]) == (pytest.approx(1), True, 30)
    assert ea["first_data_ts_after"] == "2026-10-07T17:00:00+00:00"
    assert eb["threshold"]["stop_gap_minutes"] == 30                         # 開事件時是 30
    assert (eb["data_gap_minutes"], eb["recovery_stop_gap_minutes"], eb["backfilled"]) == (pytest.approx(121), 180, True)


# ---------------------------------------------------------------- 時限、門檻衝突、到達時間

def test_t_out_4_the_limit_is_this_lines_stop_gap_plus_the_interval_and_conflicting_lines_are_not_tracked(tmp_path,
                                                                                                         monkeypatch):
    """T-OUT-4 WHY（使用者裁決 Q1 (a)）：時限＝這條線目前的停機門檻＋自動監控間隔（本線設 120 → 125 分鐘；全系統 30 →
    35 分鐘）。停機門檻不大於宣告的取樣間隔的線（每小時一筆、門檻 30 分鐘），每兩筆之間都會開關一次，紀錄沒有意義：不記，
    摘要寫明「暫不記錄」的原因。"""
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    _set_gap(env, a, 120)
    p = demo.create_process(env.reg, display_name="C 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    folder_c = env.tmp / "share_c"
    folder_c.mkdir()
    spec_c = SourceCatalog(env.data).save_spec({
        "kind": "file", "title": "C 線每小時匯出檔",
        "connection": {"folder": str(folder_c), "pattern": "L1*.csv",
                       "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1, "sheet": None},
                       "settle_seconds": 0},
        "mapping": dict(MAPPING, sample_seconds=3600)}, by="王小明", reason="測試")
    SourceCatalog(env.data).bind_line(env.reg, p["id"], spec_c["id"], machine="L1", start_after=None,
                                      contract=dict(CONTRACT, sample_seconds=3600), by="王小明", reason="開始收資料")
    key_c = monitor.line_key(policy.line_ref(p))
    for folder in (a.folder, b.folder, folder_c):
        _write(folder, _csv(range(0, 60)))
    assert _run(env, now=_local(69)).exit_code == 0
    assert _run(env, now=_local(69 + 33)).exit_code == 0          # 33 分鐘：超過停機門檻、沒超過＋監控間隔 → 不開
    assert not _events(env, b.key)
    assert _run(env, now=_local(69 + 40)).exit_code == 0          # 40 分鐘：B（35）開；A（125）不開
    assert len(_events(env, b.key)) == 1 and not _events(env, a.key)
    assert _run(env, now=_local(69 + 110)).exit_code == 0
    assert not _events(env, a.key)
    assert _run(env, now=_local(69 + 130)).exit_code == 0
    [(_c, ea)] = _events(env, a.key)
    assert (ea["threshold"]["minutes"], ea["threshold"]["stop_gap_source"]) == (125, "line")
    assert not _events(env, key_c)
    assert _body(env, key_c)["source"]["outage"] == {"open": False, "not_tracked": "stop_gap_conflict",
                                                     "sample_seconds": 3600.0, "stop_gap_minutes": 30.0}


def test_t_out_5_data_that_keeps_arriving_but_lags_is_not_a_stop_and_the_delay_notice_says_so(tmp_path, monkeypatch):
    """T-OUT-5 WHY（原文「最後到達時間」；Rule 7 擇一）：每輪都有新列進來、只是資料時間落後本輪 3 小時（匯出延遲或時鐘
    時區設定）——那不是停送，不能開事件；以資料時間判斷就會誤開。舊黃字「沒有新資料」說錯了，改成延遲說明：燈號是那個
    資料時間的狀態。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    for i in range(5):
        _write(line.folder, _csv(range(0, 60 + 5 * i)))
        assert _run(env, now=_local(59 + 5 * i + 180)).exit_code == 0
    assert _run(env, now=_local(59 + 4 * 5 + 185)).exit_code == 0   # 這一輪沒有新列：上次收到是 5 分鐘前，不是 3 小時前
    assert not _events(env, line.key)
    notices = _body(env, line.key)["notices"]
    assert any("燈號是那個資料時間的狀態" in n and "落後自動監控這一輪超過 35 分鐘" in n
               and "停機門檻 30 分鐘＋監控間隔 5 分鐘" in n for n in notices)
    assert not any("沒有新資料" in n for n in notices)


def test_t_out_6_the_cause_follows_the_collect_error_code_and_backoff_rounds_keep_it(tmp_path, monkeypatch):
    """T-OUT-6 WHY（Rule 12：原因講錯會叫錯人）：連不上、設定或資料錯也都是沒收到新資料，都會開停送；但「本機資料檔時間
    倒退」不能說成「連不上資料來源」。連續失敗退避、被略過的輪依游標記的最後錯誤代碼分類（退避可能是資料錯造成的），原因
    沒變就不寫；原因改變才追加（保留歷程）；收到新資料就恢復。"""
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    for line in (a, b):
        _write(line.folder, _csv(range(0, 60)))
    assert _run(env, now=_local(69)).exit_code == 0
    stash = env.tmp / "stash"
    a.folder.rename(stash)                                         # A：資料夾連不上
    _write(b.folder, _csv(list(range(0, 60)) + [30]))              # B：檔尾多一列時間倒退 → data_invalid
    for m in (109, 114, 119, 121):                                 # 第 4 輪（121）兩條都在退避中、被略過
        _run(env, now=_local(m))
    assert _body(env, a.key)["source"]["status"] == "skipped" and _body(env, b.key)["source"]["status"] == "skipped"
    [(_c, ea)] = _events(env, a.key)
    [(_c, eb)] = _events(env, b.key)
    assert [(c["kind"], c["code"]) for c in ea["causes"]] == [("unreachable", "unavailable")]
    assert [(c["kind"], c["code"]) for c in eb["causes"]] == [("fetch_failed", "data_invalid")]
    ob = _body(env, b.key)["source"]["outage"]
    assert "收資料失敗" in monitor.outage_text(ob, kind="notice") and "連不上" not in monitor.outage_text(ob, kind="notice")
    reason_b = monitor.stream_asset(_stored(env, b.key), interval=5, now=_local(121))["unavailable_reason"]
    assert reason_b.startswith("資料停送：") and "收資料失敗" in reason_b and "連不上" not in reason_b
    stash.rename(a.folder)                                         # A：連得上了，但沒有新資料
    assert _run(env, now=_local(130)).lines[a.key]["ok"]
    [(_c, ea)] = _events(env, a.key)
    assert [(c["kind"], c["code"]) for c in ea["causes"]] == [("unreachable", "unavailable"), ("no_new_data", None)]
    _write(a.folder, _csv(range(0, 70)))
    _run(env, now=_local(135))
    [(closed, ea)] = _events(env, a.key)
    assert closed == _local(135) and len(ea["causes"]) == 2
    assert _events(env, b.key)[0][0] is None


# ---------------------------------------------------------------- 首頁燈號的判斷順序

def test_t_out_7_stream_asset_order_stale_then_failed_round_then_stop_then_the_rest(tmp_path, monkeypatch):
    """T-OUT-7 WHY（判斷順序寫死）：自動監控停了就不知道來源怎樣（過期優先）；本輪評分本身失敗要先修；契約不符、門檻
    衝突這種設定擋住的線，要做的是修設定（維持原訊息）；告警中的線停送，不能維持紅燈假裝知道現況，但要留下「停送前：持續
    告警」。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    _stopped(env)
    body = _stored(env, line.key)
    assert body["source"]["outage"]["open"] is True
    now = _local(179)
    # (1) 過期在最前
    assert monitor.stream_asset(body, interval=5, now=_local(179 + 16))["status"] == "stale"
    # (2) 本輪評分失敗
    failed = {**body, "last": {"ok": False, "stage": "config", "message": "使用版本讀不到"}}
    a = monitor.stream_asset(failed, interval=5, now=now)
    assert a["unavailable_reason"] == "這條線本輪沒有評分：使用版本讀不到" and "data_outage" not in a
    # (3) 設定擋住的線維持原訊息
    conflict = {"state": "stop_gap_conflict", "tone": "gray", "text": "停機門檻 1 分鐘不大於取樣間隔",
                "stop_gap_conflict": {"sample_seconds": 60, "suggest": 4}}
    a = monitor.stream_asset({**body, "light": conflict}, interval=5, now=now)
    assert a["unavailable_reason"] == conflict["text"] and a["stop_gap_conflict"]["suggest"] == 4
    assert "data_outage" not in a
    contract = {"state": "contract", "tone": "gray", "text": "契約不符，這條線不評分：FI301"}
    a = monitor.stream_asset({**body, "light": contract}, interval=5, now=now)
    assert a["unavailable_reason"] == contract["text"] and "data_outage" not in a
    # (4) 停送前是持續告警
    alarm = {**body["light"], "state": "alarm", "tone": "red", "health": 0.2}
    a = monitor.stream_asset({**body, "light": alarm}, interval=5, now=now)
    assert a["status"] == "data_unavailable" and a["alarm"] is None and a["health"] is None
    assert a["data_outage"]["before"] == "alarm" and "停送前最後一段：持續告警" in a["unavailable_reason"]
    assert a["evidence_time"] == body["light"]["evidence_time"]
    assert "reentry_watch" not in a and "stop_gap_conflict" not in a


# ---------------------------------------------------------------- 只收資料的線、不填補、舊資料庫

def test_t_out_8_a_collect_only_line_also_records_the_stop_and_says_it_in_small_print(tmp_path, monkeypatch):
    """T-OUT-8 WHY（原文「每個來源」）：還沒建模、只收資料的線，來源停了，累積就停了——也要記停送，並在首頁小字寫出
    時限的來由（停機門檻＋監控間隔）與原因；首頁狀態仍是待建模（不是即時燈號）。沒有停送時不放提醒。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線", model=None)
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env, now=_local(69)).exit_code == 0
    assert "notices" not in _body(env, line.key)
    assert _run(env, now=_local(179)).exit_code == 0
    assert len(_events(env, line.key)) == 1
    [text] = _body(env, line.key)["notices"]
    assert text.startswith("資料停送：") and "停機門檻 30 分鐘＋自動監控間隔 5 分鐘" in text
    assert "原因：連得上資料來源，但沒有新資料" in text and "不會即時評分" not in text
    assert _asset(env, line)[1]["status"] == "placeholder"


_FILL_CALLS = {"ffill", "bfill", "pad", "interpolate", "fillna", "asfreq", "resample", "interp", "nan_to_num",
               "merge_asof"}
_FILL_METHODS = {"ffill", "bfill", "pad", "nearest"}
_FILL_ALLOWED = {
    # 函式庫的明示選項：from_frame(impute=...) 預設不填、填時發警告；下面另外斷言產品程式沒有任何呼叫端傳 impute
    ("src/health_index/adapters/dataframe.py", "_impute_x"),
    # 批次疊圖把各批重取樣到共同進度格，只供顯示（display-only），不是健康指數或告警的輸入
    ("src/health_index/preprocess/batch_features.py", "batch_temporal_overlay"),
}


def _fill_scan(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def func_of(node):
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return None
    hits = []
    for node in ast.walk(tree):
        bad = None
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name in _FILL_CALLS and (isinstance(node.func, ast.Attribute) or name == "merge_asof"):
                bad = name
            for k in node.keywords:
                if k.arg == "method" and isinstance(k.value, ast.Constant) and k.value.value in _FILL_METHODS:
                    bad = f"method={k.value.value!r}"
        elif isinstance(node, ast.Import) and any(a.name.startswith("scipy.interpolate") for a in node.names):
            bad = "import scipy.interpolate"
        elif isinstance(node, ast.ImportFrom) and (str(node.module or "").startswith("scipy.interpolate") or (
                node.module == "scipy" and any(a.name == "interpolate" for a in node.names))):
            bad = "from scipy import interpolate"
        if bad and (rel, func_of(node)) not in _FILL_ALLOWED:
            hits.append(f"{rel}:{node.lineno}: {bad}")
    return hits


def _impute_callers(source: str, rel: str) -> list[str]:
    return [f"{rel}:{n.lineno}" for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.Call) and any(k.arg == "impute" for k in n.keywords)]


def test_t_out_9_no_common_fill_idiom_in_the_product_path_and_the_scanner_catches_each_one():
    """T-OUT-9 WHY（驗收句 3；first_principle：前值填補製造零變異，偏移會被補值遮住）：產品程式 ``src/health_index/`` 不得
    出現常見的補值寫法（白名單逐條寫理由）；``src/``、``frontend/``、``tools/`` 沒有任何呼叫端傳 ``impute``。
    這是**防止回退的警報線**，不是證明：手寫的補值算式（迴圈 x[i]=x[i-1]、np.where 帶前值、手寫內插）它抓不到。資料流層
    「沒有補出資料列」的正面證據是 ``test_monitor_stream`` 的 M2（列數斷言）與 M12。掃描器自我測試：每一種寫法都要被抓到，
    docstring 與註解裡的字不算。"""
    hits, callers = [], []
    for path in (_ROOT / "src" / "health_index").rglob("*.py"):
        rel = path.relative_to(_ROOT).as_posix()
        hits += _fill_scan(path.read_text(encoding="utf-8"), rel)
    for base in ("src", "frontend", "tools"):
        for path in (_ROOT / base).rglob("*.py"):
            callers += _impute_callers(path.read_text(encoding="utf-8"), path.relative_to(_ROOT).as_posix())
    assert not hits, hits
    assert not callers, callers
    bad = textwrap.dedent('''
        """說明裡寫 X 取 interpolated、.ffill() 不算。"""
        import scipy.interpolate
        from scipy import interpolate
        from scipy.interpolate import interp1d
        def f(df, np, pd, a, b):
            # df.ffill() 註解不算
            df.ffill()
            df.bfill()
            df.pad()
            df.interpolate()
            df.fillna(0)
            df.asfreq("1min")
            df.resample("1min")
            np.interp(1, a, b)
            np.nan_to_num(a)
            pd.merge_asof(a, b)
            merge_asof(a, b)
            df.reindex(b, method="ffill")
            df.reindex(b, method="nearest")
    ''')
    found = _fill_scan(bad, "src/health_index/deploy/x.py")
    assert len(found) == 16, found
    assert _impute_callers("from_frame(df, impute='ffill')", "x.py") == ["x.py:1"]


def test_t_out_10_an_old_database_is_not_called_no_stop_and_old_line_states_keep_their_light(tmp_path, monkeypatch):
    """T-OUT-10 WHY（Rule 12）：自動監控更新後還沒執行過（資料庫沒有停送表）時，「還沒開始記」不能說成「沒有停送」；
    舊線狀態沒有停送摘要時，燈號照舊。跑一輪之後表就在。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    ref = policy.line_ref(line.p)
    assert monitor.outages(env.data, ref) == {"tracked": False, "items": [], "error": None}
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env, now=_local(69)).exit_code == 0
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    with con:
        con.execute("DROP TABLE monitor_outages")
    con.close()
    assert monitor.outages(env.data, ref) == {"tracked": False, "items": [], "error": None}
    body = _stored(env, line.key)
    old = {**body, "source": {k: v for k, v in body["source"].items() if k != "outage"}}
    now = _local(70)
    assert monitor.stream_asset(old, interval=5, now=now) == monitor.stream_asset(body, interval=5, now=now)
    assert monitor.stream_asset(old, interval=5, now=now)["status"] == "healthy"
    assert _run(env, now=_local(179)).exit_code == 0
    got = monitor.outages(env.data, ref)
    assert got["tracked"] is True and got["error"] is None and [e["since"] for e in got["items"]] == [_local(69)]


# ---------------------------------------------------------------- 畫面：簽名、首頁、產線頁、改綁

def test_t_out_11_line_page_signature_changes_only_when_the_stop_opens_or_ends(tmp_path, monkeypatch):
    """T-OUT-11 WHY（L1 §2.5「沒變就不重畫」）：停送中每一輪的摘要與理由都一樣——不能帶「已經 N 分鐘」或連續失敗次數，
    否則產線頁每 60 秒重畫、展開的區塊被收起。開事件那一輪、恢復那一輪各變一次。"""
    from frontend import fleet
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))

    def sig():
        assert _asset(env, line)[1]["status"] != "stale"
        return fleet.line_signature(env.reg, env.incidents, env.data, env.models, line.p["id"])
    assert _run(env, now=_real(-30)).exit_code == 0      # 收到資料
    assert _run(env, now=_real(-5)).exit_code == 0       # 25 分鐘沒有新資料：還沒超過 35 分鐘
    s1 = sig()
    assert not _asset(env, line)[1].get("data_outage")
    assert _run(env, now=_real(10)).exit_code == 0       # 40 分鐘：開事件
    s2 = sig()
    assert _asset(env, line)[1].get("data_outage") and s2 != s1
    for m in (11, 12):
        assert _run(env, now=_real(m)).exit_code == 0
        assert sig() == s2
    _write(line.folder, _csv(range(0, 70)))
    assert _run(env, now=_real(13)).exit_code == 0
    assert sig() != s2 and not _asset(env, line)[1].get("data_outage")


def test_t_out_13_home_row_of_a_stopped_line_gray_red_note_cause_specific_next_step_and_the_line_page_button(
        tmp_path, monkeypatch):
    """T-OUT-13 WHY：停送中的線首頁是「無法判斷」，不沿用紅綠燈；停送前在告警的，狀態下方紅字「停送前：持續告警」（不能被
    灰色蓋過）；建議下一步依原因（沒有新資料 → 找負責匯出的人；連不上 → 確認連得到資料來源）；主按鈕和「過期」一樣到產線頁
    （產線頁最上面就寫停送原因），不是繞去監控設定；「換線回來觀察中」在說明燈號，停送中沒有燈號就不顯示。全廠數字：
    「製程告警」不算它、「資料待確認」算它（已告知使用者）。沒有停送的「無法判斷」線維持原本的按鈕。"""
    from frontend import workbench as wb
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    _write(a.folder, _csv(range(0, 60), drift=range(30, 60)))
    assert _run(env, now=_real(-30)).exit_code == 0
    assert _run(env, now=_real(-5)).exit_code == 0
    assert _asset(env, a)[1]["status"] == "alarm"           # 停送前：持續告警
    assert _run(env, now=_real(10)).exit_code == 0        # 40 分鐘沒有新資料：停送
    ov, asset = _asset(env, a)
    _ov, asset_b = _asset(env, b)
    assert asset["status"] == "data_unavailable" and asset_b["status"] == "data_unavailable"
    assert asset["data_outage"]["before"] == "alarm" and not asset_b.get("data_outage")
    assert ov["n_alarm"] == 0
    summary = wb.status_summary(ov)
    metric = next(c for c in _walk(summary) if type(c).__name__ == "Div" and "資料待確認" in str(c)
                  and getattr(c, "className", "") == "pg-metric unknown")
    assert "'2'" in str(metric)
    tree = wb.overview(ov)
    row_a, row_b = _row(tree, "A 線"), _row(tree, "B 線")
    text_a = str(row_a)
    assert "無法判斷" in text_a and "停送前：持續告警" in text_a
    red = next(c for c in _walk(row_a) if getattr(c, "children", None) == "停送前：持續告警")
    assert red.style["color"] == wb.RED
    assert "請負責資料匯出的人確認來源是否還在匯出" in text_a and "先查資料來源與模型載入紀錄" not in text_a
    reason = next(c.children for c in _walk(row_a) if isinstance(getattr(c, "children", None), str)
                  and c.children.startswith("資料停送："))
    assert "（台灣時間）" in reason and "停送前最後一段：持續告警" in reason
    assert asset["unavailable_reason"] not in text_a          # 不重複放 _short 寫法的同一句
    assert "換線回來" not in text_a
    pid_a = a.p["id"]
    assert _buttons(row_a)[0] == ("查看製程", {"type": "ui-line", "pid": pid_a})
    # 期望改變（瀏覽器驗證）WHY：原本照設計 §3.3 保留次要鈕「資料來源」，但它與主按鈕同一個 id（同去產線頁），Dash 只追蹤
    # 其中一顆，按「查看製程」沒有反應（瀏覽器實測）。主按鈕已到同一處，次要鈕不再放；同列按鈕 id 不得重複。
    ids = [json.dumps(i, sort_keys=True) for _t, i in _buttons(row_a)]
    assert "資料來源" not in [t for t, _i in _buttons(row_a)] and len(ids) == len(set(ids)), _buttons(row_a)
    assert _buttons(row_b)[0] == ("檢查資料與模型", {"type": "ui-config", "pid": b.p["id"], "source": "home"})
    a.folder.rename(env.tmp / "gone")
    _run(env, now=_real(11))
    ov, asset = _asset(env, a)
    assert asset["status"] != "stale" and asset["data_outage"]["cause"] == "unreachable"
    text_a = str(_row(wb.overview(ov), "A 線"))
    assert "請確認這台電腦連得到資料來源（共用資料夾或 API）" in text_a
    assert "請負責資料匯出的人確認" not in text_a


def test_t_out_14_line_page_headline_says_the_current_state_is_unknown_not_the_last_window(tmp_path, monkeypatch):
    """T-OUT-14 WHY：停送中「最後一段」其實判得出來，現在不知道的是「目前」——產線頁上方與「完整趨勢」的摘要句不能寫
    「最後一段：○ 資料源不可得」「最後一段 無法判斷」，要寫「資料停送，目前狀態未知（停送前最後一段：…）」，用「無法判斷」
    的灰色（使用者的用字是「變灰」）。"""
    from frontend import demo_app as ui, fleet
    from health_index.deploy.assets import AssetStore
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), drift=range(30, 60)))
    assert _run(env, now=_real(-120)).exit_code == 0
    assert _run(env, now=_real()).exit_code == 0
    detail = fleet.line_detail_data(env.reg, env.models, env.incidents, line.p["id"], workspace_dir=env.data,
                                    with_timeline=False)
    rt = detail["realtime"]
    assert rt["current_status"] == "data_unavailable" and rt["data_outage"]["before"] == "alarm"
    view = fleet._deferred_view(rt)
    first = view.children[0]
    assert first.children.startswith("資料停送，目前狀態未知（停送前最後一段：持續告警，資料時間 ")
    assert "（台灣時間）" in first.children and first.style["color"] == fleet._STATUS["data_unavailable"][1]
    text = str(view)
    assert "最後一段：○ 資料源不可得" not in text and "資料停送：" in text
    for k, v in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                 ("_DATA_DIR", env.data)):
        monkeypatch.setattr(ui, k, v)
    m = AssetStore(env.reg).current_model(line.p["id"])
    bundle = {"bundle_path": str(Path(env.models) / m["path"]), "dataset": "synthetic", "process_id": line.p["id"],
              "display_name": "A 線", "model_id": m["id"]}
    status = ui._run("results", bundle, "synthetic", W)[0]
    span = next(c for c in _walk(status) if type(c).__name__ == "Span"
                and str(c.children).startswith("A 線：資料停送，目前狀態未知"))
    assert "停送前最後一段：持續告警" in span.children and span.style["color"] == fleet._STATUS["data_unavailable"][1]
    assert "最後一段 無法判斷" not in str(status)
    assert any(str(getattr(c, "children", "")).startswith("資料停送：") for c in _walk(status))


def test_t_out_15_a_rebind_keeps_the_open_stop_until_the_new_stream_receives_data(tmp_path, monkeypatch):
    """T-OUT-15 (1) WHY：改綁會換資料流，一件停送可能跨兩條；改綁本身不是「收到新資料」，事件不能因此關掉——新資料流
    真的收到資料才恢復，並記下恢復時的資料流。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env, now=_real(-120)).exit_code == 0
    assert _run(env, now=_real()).exit_code == 0
    assert len(_events(env, line.key)) == 1
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    spec2 = _spec(env, folder2, "A 線新匯出檔")
    nb = SourceCatalog(env.data).bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None,
                                           contract=CONTRACT, by="王小明", reason="改資料夾",
                                           expected_revision=line.binding["revision"])
    assert _run(env, now=_real(1)).exit_code == 0
    [(closed, _ev)] = _events(env, line.key)
    assert closed is None and _body(env, line.key)["source"]["outage"]["open"] is True
    _write(folder2, _csv(range(60, 90)))
    t4 = _real(2)
    assert _run(env, now=t4).exit_code == 0
    [(closed, ev)] = _events(env, line.key)
    assert closed == t4 and ev["recovered_stream_id"] == nb["stream_id"]
    assert ev["source"]["stream_id"] == line.binding["stream_id"]
    assert ev["first_data_ts_after"] == "2026-10-07T17:00:00+00:00" and ev["backfilled"] is True


def test_t_out_15_after_a_rebind_without_data_the_stop_counts_from_the_rebind_and_keeps_the_last_data_time(
        tmp_path, monkeypatch):
    """T-OUT-15 (2) WHY（R4.1.1「最後資料 hh:mm」）：改綁之後新資料流一直沒資料，起算點是改綁時間（綁定紀錄的真實時間），
    最後資料時間取改綁前那條資料流的水位，標「改綁前最後一筆」——不能留空，也不能取 ``continues_from_ts``（舊資料流沒有
    資料時它會退成人設的開始時間，不是資料時間）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env, now=_real()).exit_code == 0
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    spec2 = _spec(env, folder2, "A 線新匯出檔")
    nb = SourceCatalog(env.data).bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None,
                                           contract=CONTRACT, by="王小明", reason="改資料夾",
                                           expected_revision=line.binding["revision"])
    assert _run(env, now=_real(40)).exit_code == 0
    [(closed, ev)] = _events(env, line.key)
    assert closed is None and (ev["since_kind"], ev["since"]) == ("bound_at", nb["at"])
    assert (ev["last_data_kind"], ev["last_data_ts"]) == ("before_rebind", WM_0059)
    assert ev["source"]["stream_id"] == nb["stream_id"]
    text = monitor.outage_text(_body(env, line.key)["source"]["outage"], kind="reason")
    assert "綁定（或改綁）資料來源之後一直沒有收到資料" in text and "改綁前最後一筆" in text
