"""P1-1 自動監控入口：static 與 workspace 模式（監控設計批次 3，§6、§7.4、§9.1；D6）WHY 測試（Rule 9）。

WHY：審查報告 P1-1——正式待辦原本只在「有人打開異常證據頁」時才開；沒人開網頁，持續異常就沒有人知道。使用者裁決
D3「現在就做」、D6「資料管理套用的線也開正式待辦」、Q-M2「第一次接手補評的舊資料照開、每件標示」。這些測試在下列
任一情況回來時必須失敗：沒人開網頁就不開案；重跑、換模型、重播同一段資料重複開案；登錄或設定檔壞了卻回報成功或
改用預設值；當機後少開或多開；首頁看不出監控有沒有在跑；改停機門檻後計數口徑與首頁不一致或沒有揭露。
"""
import copy
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from health_index.deploy import demo, episodes, monitor, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore
from health_index.deploy.filelock import file_lock
from test_candidate_workspace import case  # noqa: F401（pytest 夾具）
from test_incident_episodes import _timeline, _ts
from test_line_stop_gap import _three_minute, _two_lines_on
from test_replay_workspace import apply, preview, ready  # noqa: F401（pytest 夾具）

_NOW = "2026-10-08T09:00:00+08:00"
_LATER = "2026-10-08T09:05:00+08:00"
_ROOT = Path(__file__).resolve().parents[1]


def _setup(tmp_path, monkeypatch, tl, *, name="A 線"):
    """一條示範線（假的現役模型＋假時間線，不讀模型檔）；回傳路徑、線、呼叫計數。"""
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir(exist_ok=True)
    data.mkdir(exist_ok=True)
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    m = AssetStore(reg).record_build(p["id"], path="a_v1.joblib", dataset="synthetic", golden_range=(0, 10),
                                     fingerprint_hi=1.0, at="2026-01-01T00:00:00+08:00")
    h = {"tl": tl, "calls": 0, "details": 0, "kw": None}

    def fake_tl(bundle_path, name, **kw):
        h["calls"] += 1
        h["kw"] = kw
        return copy.deepcopy(h["tl"])

    def fake_detail(*a, **k):
        h["details"] += 1
        return {"rbc_ranking": [["TI101", 0.8]], "layers": {"L1": {"unhealthy": True}},
                "direction": {"variable": "TI101", "z": 2.5}}
    monkeypatch.setattr(demo, "score_timeline", fake_tl)
    monkeypatch.setattr(demo, "window_detail", fake_detail)
    return SimpleNamespace(models=str(models), data=str(data), reg=reg, p=p, m=m, h=h,
                           inc=IncidentStore(str(models / "incidents.json")), path=models / "incidents.json",
                           key=monitor.line_key(policy.line_ref(p)))


def _run(s, now=_NOW, **kw):
    return monitor.run_once(s.models, s.data, now=now, **kw)


def _rows(data, sql, *args):
    con = sqlite3.connect(Path(data) / "catalog.sqlite3")
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def _epochs(data, key):
    return sorted((json.loads(b) for (b,) in _rows(data, "SELECT body FROM monitor_epochs WHERE line_key=?", key)),
                  key=lambda e: e["seq"])


def _new_model(s, version_path="a_v2.joblib"):
    return AssetStore(s.reg).record_build(s.p["id"], path=version_path, dataset="synthetic", golden_range=(0, 10),
                                          fingerprint_hi=1.0, at="2026-02-01T00:00:00+08:00")


# ---------------------------------------------------------------- M18／M23／I4：沒人開網頁也開案、重跑不重複

def test_m18_no_web_page_needed_and_rerun_changes_nothing(tmp_path, monkeypatch):
    """M18 WHY（P1-1）：示範線沒人開網頁，跑一輪就要有待辦；再跑一輪不得多開、事件檔一個位元組都不變，而且固定資料
    同一個 epoch 不重算（score_timeline 只呼叫一次）。"""
    s = _setup(tmp_path, monkeypatch, _timeline("N" + "AAAN" * 7))
    rep = _run(s)
    assert rep.exit_code == 0 and rep.status == "done"
    items = s.inc.list()
    assert len(items) == 7 and all(it["line"]["id"] == s.p["id"] and it["source_mode"] == "static" for it in items)
    raw = s.path.read_bytes()
    rep2 = _run(s, now=_LATER)
    assert rep2.exit_code == 0 and s.path.read_bytes() == raw and s.h["calls"] == 1
    assert rep2.lines[s.key]["created"] == 0 and rep2.lines[s.key]["unchanged"] == 7


def test_m23_lookback_uses_data_time_not_wall_clock(tmp_path, monkeypatch):
    """M23 WHY：示範資料是 2026-01，監控在 2026-10-08 跑。回看範圍若用牆鐘的「最近 30 天」，會靜默一件都不開
    （C4 同類：看起來有在跑、其實沒有）。回看要以資料時間計。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    assert _ts(0).startswith("2026-01")
    _run(s, now="2026-10-08T09:00:00+08:00")
    assert len(s.inc.list()) == 1
    # 第二輪起只看回看範圍：把事件檔還原成空的（例如從備份還原）也要補回——回看以資料時間計，不是牆鐘
    s.path.unlink()
    _run(s, now="2026-12-31T09:00:00+08:00")
    assert len(s.inc.list()) == 1


def test_m23_lookback_keeps_an_unfinished_period_that_started_long_ago(tmp_path, monkeypatch):
    """§7.1 WHY：回看範圍＝最新資料往回 30 天「與最早一個未結束期間的開始」取較早者。一段異常之後儀表斷線很久
    （無法判讀不結束期間），它的最後超標早於 30 天前、但期間還沒結束；只看 30 天，事件檔被還原成舊備份後這件永遠
    補不回來，而它其實還在進行中。"""
    day = 60 * 24
    s = _setup(tmp_path, monkeypatch, _timeline("NAAA" + "U" * 8, w=5 * day))
    _run(s)
    [it] = s.inc.list()
    assert it["episode"]["end_reason"] is None
    s.path.unlink()
    _run(s, now=_LATER)
    assert len(s.inc.list()) == 1


def test_every_evidence_written_by_the_monitor_carries_data_until(tmp_path, monkeypatch):
    """驗收條件（主代理裁定）：監控寫入的每筆證據都要帶「已讀到的資料範圍」data_until，否則關案後的紅框會退回舊基準、
    換模型重看同一段歷史又出現假紅框。static＝這次實際讀到的最後一列（含尾端湊不滿一窗的列）。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN", n_rows=22))
    _run(s)
    [it] = s.inc.list()
    ev = it["evidence"][0]
    assert ev["data_until_ts"] == episodes.utc_text(_ts(21)) and ev["data_until_row"] == 22
    assert ev["key"].startswith("static|") and ev["model_key"] == s.m["id"]


def test_page_no_longer_opens_cases_and_says_who_does(tmp_path, monkeypatch):
    """D-24 WHY：事件只能有一個寫入者（lifecycle §6.3.1-5）。異常證據頁看一眼就開案，會和自動監控各開各的；頁面改成
    只顯示評分、明講「待辦由自動監控開立」，並提供「立即檢查這條線」。"""
    from frontend import demo_app as ui
    s = _setup(tmp_path, monkeypatch, _timeline("N" + "AAAN" * 3))
    for k, v in (("_MODELS_DIR", s.models), ("_REGISTRY", s.reg), ("_INCIDENTS", str(s.path)), ("_DATA_DIR", s.data)):
        monkeypatch.setattr(ui, k, v)
    bundle = {"bundle_path": "unused", "dataset": "synthetic", "process_id": s.p["id"], "display_name": "A 線",
              "model_id": s.m["id"]}
    status = str(ui._run("results", bundle, "synthetic", 4)[0])
    assert not s.path.exists()
    assert "不會開待辦" in status and "自動監控" in status and "還沒有執行過" in status
    msg = str(ui._monitor_check_now(1, bundle))
    assert "新開 3 件" in msg and len(s.inc.list()) == 3
    assert "按 F5" not in msg  # TF-3 (b)：提示只給綁了資料來源的線；沒綁的線下方完整趨勢算的是同一份固定資料，立即檢查不會改變它
    status2 = str(ui._run("results", bundle, "synthetic", 4)[0])
    assert "上次" in status2 and len(s.inc.list()) == 3
    # 拿不到 monitor.lock（排程正在跑）→ 明講，不等也不重複
    ready_evt, done = threading.Event(), threading.Event()

    def hold():
        with file_lock(os.path.join(s.data, monitor.LOCK_NAME), blocking=False):
            ready_evt.set()
            done.wait(10)
    t = threading.Thread(target=hold)
    t.start()
    ready_evt.wait(5)
    try:
        assert "自動監控正在執行" in str(ui._monitor_check_now(2, bundle))
    finally:
        done.set()
        t.join()


def test_m18_real_demo_model_opens_cases_and_rerun_is_byte_identical(tmp_path):
    """M18（真實資料，不換假時間線）WHY：score_timeline 與待辦欄位要真的接得起來——合成資料有已知偏移，跑一輪就要開出
    帶段起點、資料產品、偏高偏低、停機門檻的待辦；再跑一輪事件檔不變。"""
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    data.mkdir()
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    r = demo.build_model_for_process(reg, str(models), p["id"], golden=(0, 300), window=60, at="2026-10-08T09:00:00+08:00")
    demo.activate_model_for_process(reg, str(models), str(data), r["model"]["id"], by="王工", at="2026-10-08T09:01:00+08:00")
    rep = monitor.run_once(str(models), str(data), now=_NOW)
    assert rep.exit_code == 0
    items = IncidentStore(str(models / "incidents.json")).list()
    assert items, "合成資料有已知偏移，應該開出待辦"
    it = items[0]
    assert it["episode"]["segment_start_ts"] and it["episode"]["confirmed_ts"] and it["data_product"]
    assert it["direction"] and it["top_contributors"] and it["stop_gap"]["minutes"] == 30
    assert it["episode"].get("naive_time") is True  # 合成資料沒有時區：畫面要標「資料未標時區」
    raw = (models / "incidents.json").read_bytes()
    assert monitor.run_once(str(models), str(data), now=_LATER).exit_code == 0
    assert (models / "incidents.json").read_bytes() == raw


# ---------------------------------------------------------------- M7／M8：設定讀不到 → exit 2、什麼都不寫

def test_m7_corrupt_registry_exits_2_and_writes_nothing(tmp_path, monkeypatch):
    """M7 WHY（C4「清單損毀仍回報成功」）：登錄檔壞了，監控不能回報「本輪成功、0 條線」；要 exit 2、本輪 failed、
    原因寫白話與路徑，而且不寫任何分數或待辦。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    Path(s.reg).write_text("{壞掉", encoding="utf-8")
    rep = _run(s)
    assert rep.exit_code == 2 and rep.status == "failed"
    assert "registry.json" in rep.fatal["message"] and "無法讀取" in rep.fatal["message"]
    assert not s.path.exists() and not _rows(s.data, "SELECT * FROM monitor_scores")
    st = monitor.status(s.models, s.data, now=_LATER)
    assert st["state"] == "failed" and "沒有評分任何一條線" in st["text"] and "registry.json" in st["text"]


def test_m7b_missing_registry_after_it_existed_is_not_an_empty_plant(tmp_path, monkeypatch):
    """M7（登錄不見）WHY（P0-3、C4）：上次看過有產線的登錄檔不見了，不能當成「0 條線、本輪成功」——要 exit 2，
    原因寫「找不到原本的模型資料」。"""
    from health_index.deploy import storage
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    ctx = storage.context(s.models, s.data)
    storage.remember(ctx, storage.inspect(ctx))
    os.remove(s.reg)
    rep = _run(s)
    assert rep.exit_code == 2 and "找不到原本的模型資料" in rep.fatal["message"]


def test_m8_corrupt_policy_exits_2_and_never_falls_back_to_30_minutes(tmp_path, monkeypatch):
    """M8 WHY（fail loud，stopgap §8.1-1）：判斷規則設定檔壞了，不能默默改用 30 分鐘去評分開案。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    (Path(s.data) / "policy.json").write_text("not json", encoding="utf-8")
    rep = _run(s)
    assert rep.exit_code == 2 and "判斷規則設定檔無法讀取" in rep.fatal["message"]
    assert s.h["calls"] == 0 and not s.path.exists()


# ---------------------------------------------------------------- M13：單一實例、當機後鎖自動釋放

def test_m13_second_instance_exits_3_and_killed_run_is_marked_interrupted(tmp_path, monkeypatch):
    """M13 WHY：工作排程器重疊或兩個監控視窗同時開時，第二個要 exit 3、不寫任何東西；第一個被關掉（當機）後，作業系統
    釋放鎖，下一輪照常跑，並把上一輪留下的「執行中」標成「已中斷」。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    script = tmp_path / "hold.py"
    script.write_text(textwrap.dedent(f"""
        import sys, time
        sys.path[:0] = [{str(_ROOT / 'src')!r}, {str(_ROOT)!r}]
        from health_index.deploy import monitor
        monitor._process_line = lambda *a, **k: time.sleep(120)
        monitor.run_once({s.models!r}, {s.data!r})
    """), encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(script)])
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            if (Path(s.data) / "catalog.sqlite3").exists():
                try:
                    if _rows(s.data, "SELECT id FROM monitor_runs WHERE finished_at IS NULL"):
                        break
                except sqlite3.OperationalError:
                    pass
            time.sleep(0.2)
        else:
            pytest.fail("子程序沒有開始執行")
        before = _rows(s.data, "SELECT id, body FROM monitor_runs")
        rep = _run(s)
        assert rep.exit_code == 3 and rep.status == "busy" and rep.run_id is None
        assert _rows(s.data, "SELECT id, body FROM monitor_runs") == before and not s.path.exists()
        st = monitor.status(s.models, s.data, now=_NOW)
        assert st["state"] in ("running", "long_running")
    finally:
        if os.name == "nt":  # venv 的 python.exe 是啟動器、真正的直譯器是它的子程序：整棵樹一起砍才等於「當機」
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.kill()
        proc.wait(30)
    st = monitor.status(s.models, s.data, now=_NOW)
    assert st["state"] == "interrupted" and "上次執行已中斷" in st["text"]
    rep2 = _run(s, now=_LATER)
    assert rep2.exit_code == 0 and len(s.inc.list()) == 1
    statuses = sorted(json.loads(b)["status"] for (b,) in _rows(s.data, "SELECT body FROM monitor_runs"))
    assert statuses == ["done", "interrupted"]


def test_m17_run_once_does_not_pollute_the_calling_process(tmp_path):
    """M17 WHY（報告 A2）：監控在網頁程式裡也會被呼叫（立即檢查）；run_once 不得切換工作目錄、不得 import 網頁模組，
    也不得碰專案預設的 data/workspace。用全新子程序驗證（本測試程序可能早已 import 過 frontend）。"""
    default_db = _ROOT / "data" / "workspace" / "catalog.sqlite3"
    before = default_db.stat().st_mtime_ns if default_db.exists() else None
    script = tmp_path / "probe.py"
    models, data = tmp_path / "m", tmp_path / "d"
    script.write_text(textwrap.dedent(f"""
        import os, sys
        sys.path[:0] = [{str(_ROOT / 'src')!r}, {str(_ROOT)!r}]
        os.chdir({str(tmp_path)!r})
        from health_index.deploy import demo, monitor
        reg = os.path.join({str(models)!r}, "registry.json")
        p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
        r = demo.build_model_for_process(reg, {str(models)!r}, p["id"], golden=(0, 300), window=60,
                                         at="2026-10-08T09:00:00+08:00")
        demo.activate_model_for_process(reg, {str(models)!r}, {str(data)!r}, r["model"]["id"], by="王",
                                        at="2026-10-08T09:01:00+08:00")
        rep = monitor.run_once({str(models)!r}, {str(data)!r})
        print("EXIT", rep.exit_code)
        print("FRONTEND", any(m == "frontend" or m.startswith("frontend.") for m in sys.modules))
        print("CWD", os.getcwd() == {str(tmp_path)!r})
    """), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEALTH_INDEX_")}
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", env=env, timeout=600)
    assert "EXIT 0" in out.stdout, out.stdout + out.stderr
    assert "FRONTEND False" in out.stdout and "CWD True" in out.stdout
    after = default_db.stat().st_mtime_ns if default_db.exists() else None
    assert after == before


# ---------------------------------------------------------------- M15／I12：當機、事件檔壞掉都要能補

def test_m15_crash_between_scores_and_incidents_reopens_exactly_once(tmp_path, monkeypatch):
    """M15 WHY（冪等、不靠會和事實脫節的快取）：分數存了、待辦還沒寫時程式出錯 → 下一輪補開恰好 1 件；再跑一輪事件檔
    不變。把事件檔還原成較舊的備份 → 缺的補開、不重複。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN NAAAN"))
    real = monitor.sync_incidents
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise RuntimeError("模擬當機")
    monkeypatch.setattr(monitor, "sync_incidents", boom)
    rep = _run(s)
    assert rep.exit_code == 1 and rep.lines[s.key]["failed"] and not s.path.exists()
    assert _rows(s.data, "SELECT count(*) FROM monitor_scores")[0][0] > 0
    monkeypatch.setattr(monitor, "sync_incidents", real)
    assert _run(s, now=_LATER).exit_code == 0 and len(s.inc.list()) == 2
    raw = s.path.read_bytes()
    _run(s, now=_LATER)
    assert s.path.read_bytes() == raw
    older = json.loads(raw)[:1]  # 只有第一件的舊備份
    s.path.write_text(json.dumps(older, ensure_ascii=False), encoding="utf-8")
    _run(s, now=_LATER)
    assert sorted(it["id"] for it in s.inc.list()) == ["INC-0001", "INC-0002"]


def test_i12_corrupt_incidents_keeps_scores_reports_failure_and_backfills_after_restore(tmp_path, monkeypatch):
    """I12 WHY（P0-3＋冪等）：事件檔壞了不能覆寫、也不能回報成功；分數照存。還原之後下一輪把該開的補開。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    s.path.write_text("[壞", encoding="utf-8")
    rep = _run(s)
    assert rep.exit_code == 1 and rep.lines[s.key]["failed"]
    assert s.path.read_text(encoding="utf-8") == "[壞"
    assert _rows(s.data, "SELECT count(*) FROM monitor_scores")[0][0] > 0
    body = monitor.status(s.models, s.data, now=_LATER)["lines"][s.key]
    assert body["last"]["ok"] is False and "沒有寫入" in body["last"]["message"]
    s.path.write_text("[]", encoding="utf-8")
    assert _run(s, now=_LATER).exit_code == 0 and len(s.inc.list()) == 1


# ---------------------------------------------------------------- M16／M19：首頁看得到監控有沒有在跑

def test_m16_folder_mismatch_and_never_run_name_the_paths(tmp_path, monkeypatch):
    """M16 WHY：網頁與排程用不同資料夾是最常見的設錯——MODELS_DIR 不同要警告；DATA_DIR 不同時網頁讀不到紀錄，只能
    在「從未執行」裡寫出本畫面的 DATA_DIR，讓人對得出來。兩邊都用 storage.resolve_dirs 解析。"""
    import inspect
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s)
    other = tmp_path / "other_models"
    st = monitor.status(str(other), s.data, now=_LATER)
    assert st["warning"] and os.path.realpath(s.models) in st["warning"] and str(other) in st["warning"]
    empty = tmp_path / "empty_ws"
    never = monitor.status(s.models, str(empty), now=_LATER)
    assert never["state"] == "never" and os.path.realpath(str(empty)) in never["text"]
    assert not empty.exists()  # 唯讀：不建資料夾
    assert "storage.resolve_dirs(os.environ" in inspect.getsource(monitor.main)


def test_m19_status_shows_ok_stalled_long_running_and_interrupted(tmp_path, monkeypatch):
    """M19 WHY：使用者要看得到監控有沒有在跑——最後一次完成時間；超過 3 倍間隔沒完成＝可能停擺（附紀錄檔路徑）；
    執行中太久要提醒；「執行中」但鎖拿得到＝其實已中斷。立即檢查的單線執行不能讓停擺的排程看起來正常。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(s.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?", ("2026-10-08T09:00:30+08:00",))
    ok = monitor.status(s.models, s.data, now="2026-10-08T09:05:00+08:00")
    assert ok["state"] == "ok" and "最後一次" in ok["text"] and "新開 1 件待辦" in ok["text"]
    stalled = monitor.status(s.models, s.data, now="2026-10-08T09:40:00+08:00")
    assert stalled["state"] == "stalled" and stalled["tone"] == "alarm" and "可能已經停了" in stalled["text"]
    assert monitor.log_path(s.data) in stalled["text"]
    # 立即檢查（interactive）不算排程在跑
    monitor.run_once(s.models, s.data, now="2026-10-08T09:39:00+08:00", only=s.p["id"], interactive=True)
    assert monitor.status(s.models, s.data, now="2026-10-08T09:40:00+08:00")["state"] == "stalled"
    # 執行中（鎖由另一個執行緒持有）→ 太久黃字、更久紅字
    with con:
        con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", ("r-run", "2026-10-08T09:41:00+08:00", None, None,
                    json.dumps({"status": "running", "started_at": "2026-10-08T09:41:00+08:00", "lines": {}})))
    con.close()
    hold, done = threading.Event(), threading.Event()

    def holder():
        with file_lock(os.path.join(s.data, monitor.LOCK_NAME), blocking=False):
            hold.set()
            done.wait(10)
    t = threading.Thread(target=holder)
    t.start()
    hold.wait(5)
    try:
        long = monitor.status(s.models, s.data, now="2026-10-08T09:53:00+08:00")
        assert long["state"] == "long_running" and long["tone"] == "warning" and "已 12 分鐘" in long["text"]
        assert monitor.status(s.models, s.data, now="2026-10-08T10:30:00+08:00")["tone"] == "alarm"
    finally:
        done.set()
        t.join()
    # 鎖放掉了＝這一輪其實已中斷。期望值改變的 WHY（v-code-r2 第 2 輪 blocking）：原本只量「這一輪開始多久」（12 分鐘）
    # 而寫黃字「下一輪會重新執行」；但最後一次完成的排程輪是 09:00:30（52 分鐘前、超過 3 倍間隔），09:39 的立即檢查
    # 不算——停擺要從最後一次完成量起，所以是紅字。3 倍間隔內的黃字「上次中斷」見下一條測試。
    gone = monitor.status(s.models, s.data, now="2026-10-08T09:53:00+08:00")
    assert gone["state"] == "stalled" and gone["tone"] == "alarm" and "下一輪會重新執行" not in gone["text"]
    assert "之後 1 輪在中途中斷" in gone["text"]


def test_m19_killed_run_with_nothing_after_it_turns_red_stalled(tmp_path, monkeypatch):
    """M19 WHY（Rule 12、§9.1「可能停擺（紅）」；v-code-r2 blocking）：監控在一輪中途被關掉（關掉 loop 視窗、當機），
    之後排程也沒再跑——首頁不能永遠停在黃字「上次中斷、下一輪會重新執行」：那是在承諾一件沒發生的事。中斷後超過
    3 倍間隔沒有再執行，要和「最後一次完成太久」一樣變成紅字「可能已經停了」並附紀錄檔路徑。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(s.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?", ("2026-10-08T09:00:30+08:00",))
        con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", ("r-killed", "2026-10-08T09:05:00+08:00", None, None,
                    json.dumps({"status": "running", "started_at": "2026-10-08T09:05:00+08:00", "lines": {}})))
    con.close()
    soon = monitor.status(s.models, s.data, now="2026-10-08T09:12:00+08:00")  # 中斷後 7 分鐘：下一輪還沒到該跑的時間
    assert soon["state"] == "interrupted" and soon["tone"] == "warning"
    for later in ("2026-10-08T09:21:00+08:00", "2026-10-09T09:06:00+08:00", "2026-10-15T09:06:00+08:00"):
        st = monitor.status(s.models, s.data, now=later)
        assert st["state"] == "stalled" and st["tone"] == "alarm", later
        assert "可能已經停了" in st["text"] and monitor.log_path(s.data) in st["text"]
        assert "下一輪會重新執行" not in st["text"]


def _killed_runs(data, starts, *, running):
    """照 ``_run_locked`` 的寫法造執行紀錄：``starts`` 每輪都在中途被砍（下一輪開始時標成 interrupted、finished_at＝
    開始時間）；``running``＝最後一輪仍是「執行中」、鎖已被作業系統放掉（程式被關掉或當機）。"""
    con = sqlite3.connect(Path(data) / "catalog.sqlite3")
    with con:
        for i, at in enumerate(starts):
            con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", (f"r-killed-{i}", at, at, 0,
                        json.dumps({"status": "interrupted", "started_at": at, "lines": {}})))
        con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", ("r-last", running, None, None,
                    json.dumps({"status": "running", "started_at": running, "lines": {}})))
    con.close()


def test_m19_every_round_killed_midway_still_turns_red_after_three_intervals(tmp_path, monkeypatch):
    """M19 WHY（§9.1、手冊 §2.3a「超過 3 倍間隔沒有完成一輪＝可能停擺，包括中斷之後一直沒再執行」；v-code-r2 第 2 輪
    blocking）：每一輪都在中途被砍或當機（工作排程器「執行超過…就停止」比第一次整段評分短、每輪載入同一個壞模型檔
    造成原生程式崩潰、每次都在執行中關機）時，最後一輪永遠是「剛開始」——只量最後一輪開始多久，首頁會永遠是黃字
    「下一輪會重新執行」、永遠不變紅，實際上已經一個多小時沒有任何一輪完成、新資料沒評分也沒開待辦。停擺要從
    「最後一次完成」量起（從沒完成過＝從這串中斷的第一輪量起），並寫出之後中斷了幾輪。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(s.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?", ("2026-10-08T09:00:30+08:00",))
    con.close()
    starts = [f"2026-10-08T09:{m:02d}:00+08:00" for m in range(5, 60, 5)]  # 09:05–09:55 共 11 輪，每輪都被砍
    _killed_runs(s.data, starts, running="2026-10-08T10:00:00+08:00")
    st = monitor.status(s.models, s.data, now="2026-10-08T10:02:00+08:00")
    assert st["state"] == "stalled" and st["tone"] == "alarm"
    assert "可能已經停了" in st["text"] and monitor.log_path(s.data) in st["text"]
    assert "下一輪會重新執行" not in st["text"]
    assert "最後一次完成是" in st["text"] and "之後 12 輪都在中途中斷" in st["text"]
    # 3 倍間隔內：連續中斷仍是黃字（下一輪可能就好了），但要寫出已連續中斷幾輪
    (tmp_path / "b").mkdir()
    b = _setup(tmp_path / "b", monkeypatch, _timeline("NAAAN"))
    _run(b, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(b.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?", ("2026-10-08T09:00:30+08:00",))
    con.close()
    _killed_runs(b.data, ["2026-10-08T09:05:00+08:00"], running="2026-10-08T09:10:00+08:00")
    soon = monitor.status(b.models, b.data, now="2026-10-08T09:12:00+08:00")
    assert soon["state"] == "interrupted" and soon["tone"] == "warning" and "已連續 2 輪中斷" in soon["text"]
    # 從來沒有完成過任何一輪：從這串中斷的第一輪量起
    (tmp_path / "c").mkdir()
    c = _setup(tmp_path / "c", monkeypatch, _timeline("NAAAN"))
    _run(c, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(c.data) / "catalog.sqlite3")
    with con:
        con.execute("DELETE FROM monitor_runs")
    con.close()
    _killed_runs(c.data, [f"2026-10-08T09:{m:02d}:00+08:00" for m in (5, 10, 15)], running="2026-10-08T09:20:00+08:00")
    never = monitor.status(c.models, c.data, now="2026-10-08T09:22:00+08:00")
    assert never["state"] == "stalled" and never["tone"] == "alarm" and "下一輪會重新執行" not in never["text"]
    assert "沒有完成過任何一輪" in never["text"] and monitor.log_path(c.data) in never["text"]


def _interrupted_only(data, starts):
    """每輪都被砍、而且最後一輪也已被標成 interrupted（例如有人按「立即檢查」時把仍寫『執行中』的排程輪標掉）。"""
    con = sqlite3.connect(Path(data) / "catalog.sqlite3")
    with con:
        for i, at in enumerate(starts):
            con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", (f"r-int-{i}", at, at, 0,
                        json.dumps({"status": "interrupted", "started_at": at, "lines": {}})))
    con.close()


def test_m19_rounds_marked_interrupted_never_read_as_completed(tmp_path, monkeypatch):
    """M19 WHY（P1-M3 第 3 輪程式審查 blocking，主代理修正）：「立即檢查」會把被砍、仍寫『執行中』的排程輪標成
    interrupted；之後首頁不能把這種中斷的輪當成「完成」——(a) 從沒完成過任何一輪時顯示綠字「最後一次 09:15 完成」是誤報，
    超過 3 倍間隔後的紅字也不能寫「最後一次完成是 09:15」；(b) 09:00 完成、09:05 與 09:10 都被砍時，不能寫
    「這次已重新執行」（最後一輪也被砍了）。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(s.data) / "catalog.sqlite3")
    with con:
        con.execute("DELETE FROM monitor_runs")
    con.close()
    _interrupted_only(s.data, [f"2026-10-08T09:{m:02d}:00+08:00" for m in (5, 10, 15)])
    early = monitor.status(s.models, s.data, now="2026-10-08T09:19:00+08:00")
    assert early["state"] == "interrupted" and early["tone"] == "warning", early
    assert "還沒有完成過任何一輪" in early["text"] and "完成（" not in early["text"]
    late = monitor.status(s.models, s.data, now="2026-10-08T09:40:00+08:00")
    assert late["state"] == "stalled" and late["tone"] == "alarm"
    assert "沒有完成過任何一輪" in late["text"] and "最後一次完成是" not in late["text"]
    (tmp_path / "b").mkdir()
    b = _setup(tmp_path / "b", monkeypatch, _timeline("NAAAN"))
    _run(b, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(b.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?", ("2026-10-08T09:00:30+08:00",))
    con.close()
    _interrupted_only(b.data, ["2026-10-08T09:05:00+08:00", "2026-10-08T09:10:00+08:00"])
    mid = monitor.status(b.models, b.data, now="2026-10-08T09:12:00+08:00")
    assert mid["state"] == "interrupted" and "這次已重新執行" not in mid["text"]
    assert "已連續 2 輪中斷" in mid["text"] and "最後一次完成是 " in mid["text"]


def test_m19_running_round_does_not_hide_that_nothing_completed_for_an_hour(tmp_path, monkeypatch):
    """M19 WHY（P1-M3 第 3 輪程式審查 minor，主代理修正）：每輪都在中途被砍時，新一輪剛開始、拿著鎖的那幾分鐘原本
    只量「這一輪跑了 2 分鐘」而顯示綠字，首頁在紅綠之間來回跳；已經超過 3 倍間隔沒有任何一輪完成，就要一直是紅字。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s, now="2026-10-08T09:00:00+08:00")
    con = sqlite3.connect(Path(s.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_runs SET finished_at=?", ("2026-10-08T09:00:30+08:00",))
    con.close()
    _killed_runs(s.data, [f"2026-10-08T09:{m:02d}:00+08:00" for m in range(5, 60, 5)], running="2026-10-08T10:00:00+08:00")
    hold, done = threading.Event(), threading.Event()

    def holder():
        with file_lock(os.path.join(s.data, monitor.LOCK_NAME), blocking=False):
            hold.set()
            done.wait(10)
    t = threading.Thread(target=holder)
    t.start()
    hold.wait(5)
    try:
        st = monitor.status(s.models, s.data, now="2026-10-08T10:02:00+08:00")
    finally:
        done.set()
        t.join()
    assert st["tone"] == "alarm" and "正在執行" in st["text"]
    assert "最後一次完成是" in st["text"] and "11 輪都在中途中斷" in st["text"]


def test_m19_unexpected_crash_is_recorded_as_failed_red_with_the_log_path(tmp_path, monkeypatch):
    """§6.1／§9.1 WHY（Rule 12；v-code-r2 blocking）：逐線隔離以外的地方出錯（例如檢查資料夾、排序時讀到壞資料），
    那一輪不能留成「執行中」——否則首頁只會說「上次中斷、下一輪會重新執行」，一直當機也不會變紅、看不到原因。
    要寫成失敗（結束碼 2）、記下白話原因，首頁紅字「意外中止」並附紀錄檔路徑；之後每輪都一樣當機，仍是紅字。"""
    from health_index.deploy import storage
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))

    def broken(ctx):
        raise RuntimeError("模擬檢查資料夾時出錯")
    monkeypatch.setattr(storage, "inspect", broken)
    for now in ("2026-10-08T09:00:00+08:00", "2026-10-08T09:05:00+08:00"):
        rep = _run(s, now=now)
        assert rep.exit_code == monitor.EXIT_CANNOT_START and rep.status == "failed"
        assert rep.fatal["code"] == "unexpected" and "模擬檢查資料夾時出錯" in rep.fatal["message"]
        assert monitor.log_path(s.data) in rep.fatal["message"]
    runs = [json.loads(b) for (b,) in _rows(s.data, "SELECT body FROM monitor_runs ORDER BY rowid")]
    assert [r["status"] for r in runs] == ["failed", "failed"]  # 沒有任何一輪留成「執行中」或被當成「中斷」
    assert not _rows(s.data, "SELECT id FROM monitor_runs WHERE finished_at IS NULL")
    for now in ("2026-10-08T09:06:00+08:00", "2026-10-15T09:06:00+08:00"):
        st = monitor.status(s.models, s.data, now=now)
        assert st["state"] == "failed" and st["tone"] == "alarm", now
        assert "意外中止" in st["text"] and monitor.log_path(s.data) in st["text"]
        assert "下一輪會重新執行" not in st["text"] and "請從備份還原" not in st["text"]
    assert any("意外中止" in line for line in monitor._report_lines(rep))


def test_home_shows_monitor_row_and_per_line_notes(tmp_path, monkeypatch):
    """§9.1 WHY：首頁頂端要有「自動監控」列；從未執行時明講「沒人開網頁時不會評分、不會開待辦」。"""
    from frontend import workbench as wb
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    monkeypatch.setattr(demo, "_score_current", lambda *a, **k: (0.9, False, "healthy"))
    ov = demo.assets_overview(s.reg, s.models, incidents_path=str(s.path), workspace_dir=s.data)
    text = str(wb.overview(ov))
    assert "自動監控還沒有執行過" in text
    _run(s)
    ov = demo.assets_overview(s.reg, s.models, incidents_path=str(s.path), workspace_dir=s.data)
    assert ov["monitor"]["state"] in ("ok", "stalled")
    text = str(wb.overview(ov))
    assert "自動監控" in text and "補評歷史資料" in text  # Q-M2：第一次接手補評的待辦，首頁提示一次（一行摘要）


# ---------------------------------------------------------------- I14：超標被無法判讀打斷

def test_i14_alarms_broken_by_unreadable_windows_open_nothing_but_are_disclosed(tmp_path, monkeypatch):
    """I14 WHY（第四步 Q3：計數規則不改）：「超標→無法判讀→超標」從未持續，不開案；但要在線狀態與首頁醒目寫出
    「有 N 段超標被無法判讀的時段打斷，可能其實持續存在」，否則儀表斷線會把真偏移藏起來。"""
    from frontend import workbench as wb
    s = _setup(tmp_path, monkeypatch, _timeline("NAUAUAN"))
    _run(s)
    assert not s.path.exists() or s.inc.list() == []
    body = monitor.status(s.models, s.data, now=_LATER)["lines"][s.key]
    assert body["interrupted_alarms"] == 3
    monkeypatch.setattr(demo, "_score_current", lambda *a, **k: (0.9, False, "healthy"))
    ov = demo.assets_overview(s.reg, s.models, incidents_path=str(s.path), workspace_dir=s.data)
    assert "被無法判讀的時段打斷" in str(wb.overview(ov))


# ---------------------------------------------------------------- M27／T26：epoch

def test_m27_new_model_is_a_new_epoch_that_merges_into_the_same_case(tmp_path, monkeypatch):
    """M27 WHY（P1-2）：換模型＝新 epoch，只用自己的分數推期間；與舊 epoch 同一段異常 → 件數不變、證據兩筆、歷程寫
    換用哪個模型。多個 epoch 重評同一批資料若交錯排列，會錯誤地解除或延長期間。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAAN"))
    _run(s)
    [it] = s.inc.list()
    m2 = _new_model(s)
    s.h["tl"] = _timeline("NAAAAN", model="v2-bundle", health={8: 0.2})
    _run(s, now=_LATER)
    eps = _epochs(s.data, s.key)
    assert [e["reason"] for e in eps] == ["first", "model_changed"] and eps[1]["model"]["id"] == m2["id"]
    [after] = s.inc.list()
    assert after["id"] == it["id"] and len(after["evidence"]) == 2
    assert any("改用 v2" in (h.get("note") or "") for h in after["history"])
    assert s.h["calls"] == 2


def test_rejudged_data_does_not_open_new_cases_after_a_model_change(tmp_path, monkeypatch):
    """WHY（主代理裁定；lifecycle §6.3.1-4「改門檻前已判過的窗維持原判、不回溯開案」、§9.2「暖機資料不重開歷史
    案件」）：換模型後重新評分同一份已判過的資料，新模型多判出來的一段持續異常不回溯開新案（線狀態寫明幾段），
    與舊案重疊的照常併入。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN NNNN"))
    _run(s)
    assert len(s.inc.list()) == 1
    _new_model(s)
    s.h["tl"] = _timeline("NAAAN NAAN", model="v2-bundle")
    rep = _run(s, now=_LATER)
    assert len(s.inc.list()) == 1 and rep.lines[s.key]["skipped"] == 1 and rep.lines[s.key]["merged"] == 1
    body = monitor.status(s.models, s.data, now=_LATER)["lines"][s.key]
    assert any("沒有另開新案" in n for n in body["notices"])
    # 原判就該有的案（事件檔被還原成沒有它的舊版本）→ 新 epoch 仍會補開，不因「已判過」而永遠消失；它仍是第一次接手
    # 時補評的那段舊資料，照樣標「補評歷史資料」（Q-M2：標示跟著資料，不因補開的時機而變）
    s.path.write_text("[]", encoding="utf-8")
    _run(s, now=_LATER)
    [restored] = s.inc.list()
    assert restored["backfill"] is True


def test_a_period_skipped_by_one_change_stays_skipped_after_another_change(tmp_path, monkeypatch):
    """WHY（主代理裁定「已判過的時段維持原判、不回溯開案」；v-behavior-r2 blocking）：改一次門檻時依規則略過的持續
    異常，再改一次門檻（甚至實質沒差的 240→250）就全部開成新案——結果取決於改了幾次設定，而且新案的歷程寫「不回溯
    開新案」，與實際相反。「之前的設定判成持續異常」不等於「之前的設定有權開案」：只有之前真的開過或併入過的期間，
    才算原判就該有一件（事件檔被還原成舊版時才補回）。
    情境：第一次開 1 件（A 段）→ 改門檻：A 併入、B 略過 → 再改門檻：B 仍略過、不開；事件檔被清空 → 只補回 A。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN NNNN"))
    _run(s)
    [first] = s.inc.list()
    ref = policy.line_ref(s.p)
    s.h["tl"] = _timeline("NAAAN NAAN")
    for minutes, now in ((240, _LATER), (250, "2026-10-08T09:10:00+08:00")):
        state = policy.read(s.data)
        policy.update_line(s.data, "stop_gap_minutes", ref, minutes, by="王小明", reason="停機紀錄",
                           expected_version=state["version"])
        rep = _run(s, now=now)
        line = rep.lines[s.key]
        assert (line["created"], line["skipped"]) == (0, 1), minutes
        assert [it["id"] for it in s.inc.list()] == [first["id"]]
    assert [e["reason"] for e in _epochs(s.data, s.key)] == ["first", "settings_changed", "settings_changed"]
    s.path.write_text("[]", encoding="utf-8")
    rep = _run(s, now="2026-10-08T09:15:00+08:00")
    assert rep.lines[s.key]["created"] == 1 and rep.lines[s.key]["skipped"] == 1
    [restored] = s.inc.list()
    assert restored["episode"]["start_ts"] == first["episode"]["start_ts"]


def test_only_a_judgement_that_took_effect_counts_as_already_judged(tmp_path, monkeypatch):
    """WHY（「已判過」的界線；與上一條同一個修法）：
    - 之前的設定判成全部正常（沒有待辦可寫）也是判過：改門檻後新設定多判出的持續異常不回溯開案。
    - 之前的設定評了分、卻一次也沒寫成待辦（事件檔壞掉被擋下、或剛被切換版本）＝判決沒有生效：不能因此把新設定判出
      的持續異常永遠藏起來，要照開。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NNNNN NNNN"))
    _run(s)
    ref = policy.line_ref(s.p)
    s.h["tl"] = _timeline("NAAAN NAAN")
    policy.update_line(s.data, "stop_gap_minutes", ref, 240, by="王小明", reason="停機紀錄",
                       expected_version=policy.read(s.data)["version"])
    rep = _run(s, now=_LATER)
    assert (rep.lines[s.key]["created"], rep.lines[s.key]["skipped"]) == (0, 2)
    # 另一條線：第一次評分時事件檔壞了（待辦一件都沒寫成），修好事件檔、同時改了門檻
    (tmp_path / "t").mkdir()
    t = _setup(tmp_path / "t", monkeypatch, _timeline("NAAAN NNNN"))
    t.path.write_text("[壞", encoding="utf-8")
    assert _run(t).lines[t.key]["failed"]
    t.path.write_text("[]", encoding="utf-8")
    t.h["tl"] = _timeline("NAAAN NAAN")
    policy.update_line(t.data, "stop_gap_minutes", policy.line_ref(t.p), 240, by="王小明", reason="停機紀錄",
                       expected_version=policy.read(t.data)["version"])
    rep = _run(t, now=_LATER)
    assert (rep.lines[t.key]["created"], rep.lines[t.key]["skipped"]) == (2, 0)


def _gap(s, minutes):
    policy.update_line(s.data, "stop_gap_minutes", policy.line_ref(s.p), minutes, by="王小明", reason="停機紀錄",
                       expected_version=policy.read(s.data)["version"])


def test_windows_never_scored_before_a_threshold_change_are_not_already_judged(tmp_path, monkeypatch):
    """WHY（lifecycle §6.3.1-4「改門檻前已判過的**窗**維持原判」、使用者裁決 Q-M2「第一次接手補評的舊資料照開待辦、
    每件標補評」；v-recheck-r2 blocking）：舊門檻下跨停機（不評分）或無法判讀的窗**從沒評過分**，不是「已判過」。
    把「已判過」記成第一窗到最後一窗的整段時間，改門檻後新門檻在這些窗判出的持續異常會永遠不開待辦，線狀態還寫
    「依規則（已判過的時段維持原判）」——與事實不符。最可能撞到的是第一次部署真實資料：預設 30 分鐘和取樣間隔衝突、
    整份資料無法評分，使用者改成 240 分鐘後判出的持續異常一件都不開。"""
    # 中段在 30 分鐘下跨停機（不評分）；改成 240 後中段可評分且是持續異常 → 要開、標補評、不寫「沒有另開新案」
    s = _setup(tmp_path, monkeypatch, _timeline("NNNN XXXX NNNN"))
    _run(s)
    assert not s.inc.list()
    s.h["tl"] = _timeline("NNNN AAAA NNNN")
    _gap(s, 240)
    rep = _run(s, now=_LATER)
    assert (rep.lines[s.key]["created"], rep.lines[s.key]["skipped"]) == (1, 0)
    [it] = s.inc.list()
    assert it["backfill"] is True  # 第一次接手時就已存在的舊資料（只是當時不能評分）
    body = monitor.status(s.models, s.data, now=_LATER)["lines"][s.key]
    assert not any("沒有另開新案" in n for n in body["notices"])
    # 這件是改門檻後才開的：第一筆歷程要說它為什麼開，不能寫「不回溯開新案」（主代理修正，程式審查 minor）
    opened = it["history"][0]
    assert opened["action"] == "system_open" and "不回溯開新案" not in (opened["note"] or "")
    assert "停機門檻" in opened["note"] and "開立此案" in opened["note"]
    # 再改一次門檻：剛開的那件只併入、不重開（重播去重仍成立）
    _gap(s, 250)
    rep = _run(s, now="2026-10-08T09:10:00+08:00")
    assert (rep.lines[s.key]["created"], rep.lines[s.key]["skipped"]) == (0, 0)
    assert [x["id"] for x in s.inc.list()] == [it["id"]]
    # 第一次接手時整份資料都無法評分（門檻與取樣間隔衝突）→ 改門檻後判出的每段持續異常都開、都標補評
    (tmp_path / "t").mkdir()
    t = _setup(tmp_path / "t", monkeypatch, _timeline("XXXXXXXXXXXX"))
    _run(t)
    t.h["tl"] = _timeline("NAAAN NAAN NNN")
    _gap(t, 240)
    rep = _run(t, now=_LATER)
    assert (rep.lines[t.key]["created"], rep.lines[t.key]["skipped"]) == (2, 0)
    assert [x["backfill"] for x in t.inc.list()] == [True, True]
    # 無法判讀（U）的窗同樣沒評過分；之前有評分的窗（前後的 N、A）照舊維持原判
    (tmp_path / "u").mkdir()
    u = _setup(tmp_path / "u", monkeypatch, _timeline("NAAAN UUUU NNNN"))
    _run(u)
    assert len(u.inc.list()) == 1
    _new_model(u)
    u.h["tl"] = _timeline("NAAAN AAAA NAAN", model="v2-bundle")
    rep = _run(u, now=_LATER)
    line = rep.lines[u.key]
    assert (line["created"], line["skipped"]) == (1, 1) and len(u.inc.list()) == 2


def test_t26_static_threshold_change_is_a_new_epoch_scored_with_the_new_threshold_and_disclosed(tmp_path, monkeypatch):
    """T26（static）WHY（stopgap §8.1-2/3、主代理裁定）：兩輪之間把 A 線停機門檻 30→120 → 新 epoch
    （reason=settings_changed），epoch 記值／來源／設定版本；新 epoch 每一窗的持續告警判定＝用新門檻整段重算的結果
    （與首頁 _current_window 同一套）；之後併入的待辦歷程寫「本線停機門檻於 … 由 30 改為 120」。"""
    from health_index.deploy import demo as d
    reg, md, ws, recs, m = _two_lines_on(tmp_path, monkeypatch, _three_minute(280), a_value=None)
    rep = monitor.run_once(md, str(ws), now=_NOW, only="a-line")
    assert rep.exit_code == 0
    a = recs["a-line"]
    key = monitor.line_key(policy.line_ref(a))
    state = policy.read(ws)
    policy.update_line(ws, "stop_gap_minutes", policy.line_ref(a), 120, by="王小明", reason="停機紀錄",
                       expected_version=state["version"])
    rep2 = monitor.run_once(md, str(ws), now=_LATER, only="a-line")
    assert rep2.exit_code == 0
    e1, e2 = _epochs(str(ws), key)
    assert e2["reason"] == "settings_changed" and e1["settings"]["stop_gap_minutes"] == 30
    assert (e2["settings"]["stop_gap_minutes"], e2["settings"]["stop_gap_source"]) == (120, "line")
    assert e2["settings"]["policy_version"] == policy.read(ws)["version"]
    stored = [json.loads(b) for (b,) in _rows(str(ws), "SELECT body FROM monitor_scores WHERE epoch_id=? "
                                                         "ORDER BY start_row", e2["id"])]
    fresh = d.score_timeline(str(Path(md) / "shared.joblib"), "custom", stop_gap_minutes=120)
    want = {p["start"]: p["persisted_alarm"] for p in fresh["all_points"]}
    got = {p["start"]: p["persisted_alarm"] for p in stored if p.get("status") != "not_applicable"}
    assert got == want and got[280] is True  # 120 分鐘：缺口不是停機，缺口後第一窗延續持續告警
    items = IncidentStore(str(Path(md) / "incidents.json")).list(product="a-line")
    assert items and any("本線停機門檻於" in (h.get("note") or "") and "由 30 改為 120" in h["note"]
                         for it in items for h in it["history"])
    body = monitor.status(md, str(ws), now=_LATER)["lines"][key]
    assert "由 30 改為 120" in (body["epoch"]["note"] or "")
    # 第 4 點：改門檻前已判過的時段維持原判、不回溯開案——說明裡要寫出來，否則使用者會以為新門檻多判出的段被漏開
    assert "不回溯開新案" in body["epoch"]["note"]
    # lifecycle §6.3.1-4：產線明細與證據頁的時間線依目前門檻重算，要寫明之前的待辦是依當時門檻判定的
    from frontend import fleet, workbench as wb
    assert "此前的待辦依當時門檻判定，本圖依目前門檻重算" in wb.epoch_threshold_note(body)
    assert "本圖依目前門檻重算" in str(fleet._threshold_note({"monitor_line": body}))


# ---------------------------------------------------------------- Q-M2：補評歷史資料

def test_qm2_first_takeover_cases_are_marked_backfill(tmp_path, monkeypatch):
    """Q-M2 WHY（使用者裁決：照開、每件標「補評歷史資料」）：第一次接手時把沒人看過的舊資料一次評完，開出的待辦要標
    出來（發現時資料已經過了多久），不能讓人以為是剛發生的；之後新 epoch 開出的案不是補評。"""
    from frontend import workbench as wb
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s)
    [it] = s.inc.list()
    assert it["backfill"] is True and it["late_detection_s"] > 0
    text = str(wb.event_list({"incidents": [it]}, {}, status="all"))
    assert "補評歷史資料" in text and "發現時資料已經過了" in text


# ---------------------------------------------------------------- 預算

def test_budget_defers_remaining_lines_and_they_go_first_next_round(tmp_path, monkeypatch):
    """§6.2-3.6 WHY（Rule 6）：一輪用完預算後，其餘的線本輪不處理、寫明「這次沒輪到」，下一輪優先——不能每次都是
    第一條線吃掉預算、後面的線永遠輪不到。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    p2 = demo.create_process(s.reg, display_name="B 線", dataset="synthetic", at="2026-01-02T00:00:00+08:00")
    AssetStore(s.reg).record_build(p2["id"], path="b.joblib", dataset="synthetic", golden_range=(0, 10),
                                   fingerprint_hi=1.0, at="2026-01-02T00:00:00+08:00")
    rep = _run(s, budget_s=0.0)
    deferred = [k for k, v in rep.lines.items() if v.get("deferred")]
    assert len(deferred) == 1 and "沒輪到" in rep.lines[deferred[0]]["message"]
    rep2 = _run(s, now=_LATER, budget_s=0.0)
    assert not rep2.lines[deferred[0]].get("deferred")


# ---------------------------------------------------------------- D6：workspace 模式

def _crafted(view, pattern, *, segments=None):
    """把真的使用版本的結果換成指定的超標樣式（沿用真的時間與列號，主因下鑽仍可對到資料）。"""
    real = view["result"]["points"]
    out, cons = [], 0
    for i, ch in enumerate(pattern):
        base = dict(real[i % len(real)])
        seg = (segments or [0] * len(pattern))[i]
        if i and seg != (segments or [0] * len(pattern))[i - 1]:
            cons = 0
        raw = ch == "A"
        cons = cons + 1 if raw else 0
        base.update(raw_alarm=raw, persisted_alarm=cons >= 2, consecutive=cons, health_index=0.3 if raw else 0.95,
                    status="evaluated", segment=seg, reasons=[],
                    timestamp=f"2026-09-01T{i:02d}:00:00+00:00", end_timestamp=f"2026-09-01T{i:02d}:19:00+00:00")
        out.append(base)
    return {**view, "result": {**view["result"], "points": out}}


def _workspace_line(ready, monkeypatch, pattern, *, segments=None, baseline=False):
    from health_index.deploy.replay_workspace import ReplayWorkspace
    w, v, root, _inputs, _c = ready
    r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
    apply(w, preview(w, r, root), root)
    if baseline:
        original = w.history(root / "registry.json", "P")[-1]
        rp = w.prepare_change(root / "registry.json", root, rollback_id=original["id"])
        w.commit_change(rp["id"], root / "registry.json", root,
                        dict(actor="engineer", note="回退", confirmed=True, ack_time_regression=True))
    real_current = ReplayWorkspace.current
    monkeypatch.setattr(ReplayWorkspace, "current",
                        lambda self, reg, pid: _crafted(real_current(self, reg, pid), pattern, segments=segments))
    return w, root


def test_d1_applied_line_opens_one_case_per_sustained_period_with_offline_prefix(ready, monkeypatch):
    """D1 WHY（使用者裁決 D6）：資料管理套用的線也開正式待辦——封存結果有 2 段持續異常 → 2 件，source_mode=workspace、
    標題前綴「離線回播・效能未驗證」；證據帶封存報告的資料範圍（data_until）。再跑一輪不重複開案。"""
    w, root = _workspace_line(ready, monkeypatch, "NAAANNAAAN")
    rep = monitor.run_once(str(root), str(w.root), now=_NOW)
    assert rep.exit_code == 0, rep.lines
    items = IncidentStore(str(root / "incidents.json")).list()
    assert len(items) == 2 and all(it["source_mode"] == "workspace" for it in items)
    assert all(it["title_prefix"] == "離線回播・效能未驗證" for it in items)
    assert all(it["evidence"][0]["data_until_ts"] for it in items)
    raw = (root / "incidents.json").read_bytes()
    monitor.run_once(str(root), str(w.root), now=_LATER)
    assert (root / "incidents.json").read_bytes() == raw


def test_d1_evidence_data_until_is_the_reports_data_range_not_the_last_window(ready, monkeypatch):
    """主代理裁定（data_until）WHY：workspace 證據的「已讀到的資料範圍」＝封存報告的資料範圍（含尾端湊不滿一窗、
    不評分的段）。只取最後一窗的結束，之後換一份同資料的報告重看，最後幾列會被當成「關案後的新資料」出假紅框。"""
    from health_index.deploy.replay_workspace import ReplayWorkspace
    w, v, root, _inputs, _c = ready
    r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
    apply(w, preview(w, r, root), root)
    real_current = ReplayWorkspace.current

    def longer(self, reg, pid):
        view = _crafted(real_current(self, reg, pid), "NAAAN")
        segs = [{**seg, "end": "2026-09-02T00:00:00+00:00"} for seg in view["result"].get("segments") or [{}]]
        return {**view, "result": {**view["result"], "segments": segs}}
    monkeypatch.setattr(ReplayWorkspace, "current", longer)
    monitor.run_once(str(root), str(w.root), now=_NOW)
    [it] = IncidentStore(str(root / "incidents.json")).list()
    assert it["evidence"][0]["data_until_ts"] == "2026-09-02T00:00:00+00:00"


def test_d1_applied_line_cause_comes_from_the_reports_model_and_data_or_says_see_report(ready, monkeypatch):
    """§6.6 WHY：套用線的主因要用**該份報告的模型與資料版本**下鑽（與證據頁同一算法），不能拿登錄資料集重算（列號
    是報告內的列號，會對到別的資料）；模型讀不到時照實寫「見資料管理報告」、嚴重度只依健康度且不超過「中」——不能
    因為拿不到主因就當成沒事，也不能猜一個主因或給最高級。"""
    w, root = _workspace_line(ready, monkeypatch, "NAAAN")
    monitor.run_once(str(root), str(w.root), now=_NOW)
    [it] = IncidentStore(str(root / "incidents.json")).list()
    assert it["top_cause"] in {"p", "t", "f"} and it["top_contributors"] and it["direction"]
    from health_index.deploy.replay_workspace import ReplayWorkspace
    (root / "incidents.json").unlink()
    con = sqlite3.connect(Path(w.root) / "catalog.sqlite3")
    with con:  # 重新評一次（同一 epoch 的狀態清掉），讓主因重新下鑽
        con.execute("DELETE FROM monitor_state")
        con.execute("DELETE FROM monitor_scores")
    con.close()

    def unreadable(self, artifact):
        raise OSError("模型檔讀不到")
    monkeypatch.setattr(ReplayWorkspace, "_model", unreadable)
    monitor.run_once(str(root), str(w.root), now=_LATER)
    [it2] = IncidentStore(str(root / "incidents.json")).list()
    assert "見資料管理報告" in it2["top_cause"] and it2["severity"] in ("warning", "info")


def test_d1_rollback_to_the_original_snapshot_uses_the_baseline_prefix(ready, monkeypatch):
    """D1（r0）WHY：回退到「原登錄版本快照」不是一份沒驗證過的新資料；待辦前綴要與首頁標示一致：
    「原登錄版本快照・離線回播」。"""
    w, root = _workspace_line(ready, monkeypatch, "NAAAN", baseline=True)
    monitor.run_once(str(root), str(w.root), now=_NOW)
    [it] = IncidentStore(str(root / "incidents.json")).list()
    assert it["title_prefix"] == "原登錄版本快照・離線回播"


def test_d3_segment_change_without_an_unscored_window_ends_the_period(ready, monkeypatch):
    """D3 WHY：資料管理的結果不輸出不評分的窗，換段只看得到段號改變；兩段之間沒有不評分窗時，期間仍要在換段處結束，
    不能把停機前後接成一件。"""
    w, root = _workspace_line(ready, monkeypatch, "AAAAAA", segments=[0, 0, 0, 1, 1, 1])
    monitor.run_once(str(root), str(w.root), now=_NOW)
    items = IncidentStore(str(root / "incidents.json")).list()
    assert len(items) == 2
    assert any(it["episode"]["end_reason"] == "segment_end" for it in items)


def test_d4_report_threshold_differs_from_the_lines_current_threshold_is_disclosed(ready, monkeypatch):
    """D4 WHY（stopgap §8.1-4）：待辦依的是驗證報告當時的停機門檻；這條線之後改了門檻，要寫明兩個值，不能讓人以為
    待辦是用目前設定判的。"""
    from frontend import workbench as wb
    w, root = _workspace_line(ready, monkeypatch, "NAAAN")
    reg = root / "registry.json"
    rec = AssetStore(str(reg)).get_process("P")
    state = policy.read(w.root)
    policy.update_line(w.root, "stop_gap_minutes", policy.line_ref(rec), 120, by="王", reason="停機紀錄",
                       expected_version=state["version"])
    monitor.run_once(str(root), str(w.root), now=_NOW)
    [it] = IncidentStore(str(root / "incidents.json")).list()
    text = str(wb.event_list({"incidents": [it]}, {}, status="all"))
    assert "驗證報告（停機門檻 30 分鐘）" in text and "這條線目前設定 120 分鐘" in text
    key = monitor.line_key(policy.line_ref(rec))
    notices = " ".join(monitor.status(str(root), str(w.root), now=_LATER)["lines"][key]["notices"])
    assert "停機門檻 30 分鐘" in notices and "目前設定 120 分鐘" in notices  # 首頁該線也要寫明


def test_i16_switch_to_workspace_before_sync_writes_nothing_then_uses_workspace_mode(ready, monkeypatch):
    """I16 WHY：評分完、寫待辦前這條線剛被切到資料管理的版本 → 本輪不寫（不得用舊版本的結果開案），下一輪改用
    workspace 模式；同步待辦時持有 catalog 的寫鎖，監控表必須在鎖外寫（否則自己擋住自己：database is locked）。"""
    from health_index.deploy.replay_workspace import ReplayWorkspace
    w, v, root, _inputs, _c = ready
    monkeypatch.setattr(demo, "score_timeline", lambda *a, **k: _timeline("NAAAN"))
    monkeypatch.setattr(demo, "window_detail", lambda *a, **k: {"rbc_ranking": [["p", 1.0]], "layers": {}})
    real = monitor.sync_incidents

    def switch_then_sync(c, **kw):
        r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
        apply(w, preview(w, r, root), root)
        return real(c, **kw)
    monkeypatch.setattr(monitor, "sync_incidents", switch_then_sync)
    t0 = time.monotonic()
    rep = monitor.run_once(str(root), str(w.root), now=_NOW)
    assert time.monotonic() - t0 < 10  # 沒有卡在 database is locked 的 15 秒逾時
    assert rep.exit_code == 0 and not (root / "incidents.json").exists()
    monkeypatch.setattr(monitor, "sync_incidents", real)
    real_current = ReplayWorkspace.current
    monkeypatch.setattr(ReplayWorkspace, "current",
                        lambda self, reg, pid: _crafted(real_current(self, reg, pid), "NAAAN"))
    monitor.run_once(str(root), str(w.root), now=_LATER)
    key = monitor.line_key(policy.line_ref(AssetStore(str(root / "registry.json")).get_process("P")))
    assert [e["mode"] for e in _epochs(str(w.root), key)] == ["static", "workspace"]
    [it] = IncidentStore(str(root / "incidents.json")).list()
    assert it["source_mode"] == "workspace"
    # Q-M2：「補評歷史資料」只標第一次接手時補評的那段資料；之後改依報告開出的案（不同的資料時間）不標，
    # 標題前綴已寫「離線回播・效能未驗證」
    assert it["backfill"] is False


# ---------------------------------------------------------------- 備份互斥、設定、套用確認框

def test_backup_import_and_acknowledge_refuse_while_the_monitor_runs(tmp_path, monkeypatch):
    """§8.3 WHY：備份、匯入、確認放棄追蹤與自動監控同時跑，會拿到寫到一半的資料；先試拿 monitor.lock，拿不到就明講
    「自動監控正在執行，請先停用工作排程或關掉監控視窗」。"""
    from health_index.deploy import storage
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    (Path(s.models) / "a_v1.joblib").write_bytes(b"model")  # 備份自我檢查要求登錄的模型檔存在
    ctx = storage.context(s.models, s.data)
    hold, done = threading.Event(), threading.Event()

    def holder():
        with file_lock(os.path.join(s.data, monitor.LOCK_NAME), blocking=False):
            hold.set()
            done.wait(10)
    t = threading.Thread(target=holder)
    t.start()
    hold.wait(5)
    try:
        with pytest.raises(storage.StorageToolError, match="自動監控正在執行"):
            storage.backup(ctx, tmp_path / "bk", port=1)
        code, lines = storage.acknowledge(ctx, yes=True)
        assert code == 1 and "自動監控正在執行" in "".join(lines)
        code, lines = storage.import_legacy(ctx, tmp_path / "old")
        assert code == 1 and "自動監控正在執行" in "".join(lines)
    finally:
        done.set()
        t.join()
    _run(s)
    out = storage.backup(ctx, tmp_path / "bk", port=1)
    import zipfile
    names = zipfile.ZipFile(out).namelist()
    assert not any(n.endswith(".lock") for n in names)


def test_monitor_interval_is_an_audited_setting_that_never_shows_as_a_model_diff(tmp_path):
    """§9.6 WHY：「自動監控間隔」決定首頁何時說「可能已停擺」與每輪預算，人員可改（要姓名、理由、稽核）；但它不影響
    任何評分，不能出現在驗收卡「建模當時 vs 目前」的差異（那段話是寫給停機門檻的，套上去會變成錯的話）。"""
    spec = policy.SETTINGS["monitor_interval_minutes"]
    assert (spec.default, spec.minimum, spec.maximum, spec.unit) == (5, 1, 1440, "分鐘")
    snap = policy.snapshot(tmp_path, line=None)
    policy.update(tmp_path, "monitor_interval_minutes", 10, by="王", reason="排程改成每 10 分鐘")
    assert policy.read(tmp_path)["audit"][-1]["key"] == "monitor_interval_minutes"
    assert policy.diff(snap, policy.read(tmp_path), line=None) == []
    with pytest.raises(ValueError, match="1–1440"):
        policy.update(tmp_path, "monitor_interval_minutes", 0, by="王", reason="r")


def test_apply_preview_says_the_monitor_will_open_cases_from_the_report(ready):
    """§6.6 WHY（D6）：套用之後，自動監控改成依這份檢查報告開正式待辦、新資料不再即時評分；確認框要寫明，否則使用者
    以為套用只是換首頁的圖。

    期望值改變（P1-M6，D2b；Rule 9 註明）：使用者裁決 Q-M1 (b) 後，**綁了即時資料來源**的線套用之後，收進來的新資料
    改用這個套用版本即時評分（標「效能未驗證」）；「新資料不再即時評分」只對沒綁資料來源的線成立，確認框要分開寫清楚，
    否則綁了來源的線使用者會以為套用後新資料就沒人看了。"""
    from frontend import replay_workspace as frw
    w, v, root, _inputs, _c = ready
    r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
    text = str(frw.preview_view(preview(w, r, root)))
    assert "自動監控會改成依這份檢查報告開待辦" in text and "沒有綁資料來源的線，新資料不再即時評分" in text
    assert "綁了即時資料來源的線，收進來的新資料改用這個套用版本即時評分" in text and "效能未驗證" in text


# ---------------------------------------------------------------- 批次 2 留下的 (a)–(e)

def test_a_evidence_drill_follows_the_window_and_model_of_the_cases_worst_evidence(tmp_path, monkeypatch):
    """(a) WHY：期間併入新證據後，卡片的「資料時間」與「查看異常證據」要指向這件案目前的最嚴重窗與產生它的模型；
    用模型建立時間去猜模型，換模型後會對不到或對錯；套用線的列號是報告內的段內列號，拿登錄資料集重算會指錯地方。"""
    from frontend import demo_app as ui
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAAN"))
    for k, v in (("_MODELS_DIR", s.models), ("_REGISTRY", s.reg), ("_INCIDENTS", str(s.path)), ("_DATA_DIR", s.data)):
        monkeypatch.setattr(ui, k, v)
    _run(s)
    m2 = _new_model(s)
    s.h["tl"] = _timeline("NAAAAN", model="v2-bundle", health={8: 0.1})
    monkeypatch.setattr(demo, "window_detail", lambda *a, **k: {
        "rbc_ranking": [["FI202", 0.9]], "layers": {"L1": {"unhealthy": True}, "L2": {"unhealthy": True}},
        "direction": {"variable": "FI202", "z": 3.0}})
    _run(s, now=_LATER)
    [it] = s.inc.list()
    assert it["window"] == [8, 12] and it["top_cause"] == "FI202"
    seen = {}

    def fake_wd(path, dataset, start, end, **kw):
        seen.update(path=path, start=start, end=end)
        return {"rbc_ranking": [["FI202", 0.9]], "status": "ok"}
    monkeypatch.setattr(demo, "window_detail", fake_wd)
    out = str(ui._event_evidence_view(it["id"]))
    assert seen["path"].endswith(m2["path"]) and (seen["start"], seen["end"]) == (8, 12) and "v2" in out


def test_b_naive_data_times_are_labelled_unknown_timezone_on_the_card(tmp_path):
    """(b) WHY（P0 收尾 shown_time 規則：不猜）：沒有時差的資料時間在卡片上要與首頁一致標「資料未標時區」，不得被
    當成 UTC 再換成「台灣時間」——那會讓卡片和首頁差 8 小時。"""
    from frontend import workbench as wb
    tl = _timeline("NAAAN")
    for p in tl["all_points"]:
        p.update(ts=p["ts"][:19], evaluated_at=p["evaluated_at"][:19])
    eps = episodes.incident_episodes(episodes.timeline_points(tl), "process")
    assert eps[0]["naive_time"] is True
    s = IncidentStore(str(tmp_path / "i.json"))
    rec, _ = s.upsert_episode(line={"id": "a", "created_at": "2026-01-01T00:00:00+08:00", "display_name": "A"},
                              kind="process", episode=eps[0], evidence={"key": "k", "data_until_ts": None},
                              severity="warning", health=0.3, confidence=0.9, top_cause="TI101", top_contributors=[],
                              direction=None, n_layers_consistent=1, data_product="A", source_mode="static",
                              model_version="v1", now=_NOW)
    text = str(wb.event_list({"incidents": [rec]}, {}, status="all"))
    raw_start = tl["all_points"][1]["ts"].replace("T", " ")[:16]
    assert f"異常期間（資料時間）：{raw_start}（資料未標時區） 起" in text and "（台灣時間） 起" not in text


def test_c_history_says_from_which_level_to_which_and_which_cause(tmp_path):
    """(c) WHY：歷程只寫「更新嚴重度與主因」，看不出從哪一級到哪一級、主因換成什麼，事後追不回當時發生了什麼。"""
    from health_index.deploy.events import history_lines
    from test_incident_episodes import _eps, _upsert
    s = IncidentStore(str(tmp_path / "i.json"))
    _upsert(s, _eps("NAAAN")[0], health=0.55, severity="warning", top="TI101")
    rec, _ = _upsert(s, _eps("NAAAN", health={8: 0.2})[0], model="v3", health=0.2, severity="critical", top="FI202",
                     layers=3)
    text = "\n".join(history_lines(rec))
    assert "嚴重度 中 → 高" in text and "主因 TI101 → FI202" in text
    assert "併入新證據" in text and "資料時間" in text


def test_d_old_page_open_path_is_gone():
    """(d) WHY：demo.ingest_incidents 用舊的 open_incident／unseen_windows（同線只有一件、換模型就重開）；正式待辦
    只能有一個寫入者（自動監控，lifecycle §6.3.1-5），舊路徑移除，不能被誰又接回來。"""
    assert not hasattr(demo, "ingest_incidents")
    src = (_ROOT / "src" / "health_index" / "deploy" / "demo.py").read_text(encoding="utf-8")
    assert "open_incident(" not in src and "unseen_windows(" not in src


def test_e_quality_window_without_actual_y_does_not_end_a_residual_period():
    """(e) WHY：X→Y 殘差超界要靠實際量測的 Y 才看得到；Y 抽樣稀疏時，窗內沒有 Y 不代表已恢復——不能把一段品質異常
    拆成好幾件、卡片寫「已解除」。只有 Ŷ 水準偏移的期間，Ŷ 回到正常就是解除（Ŷ 每窗都評得出來）。"""
    def pts(spec):
        out, cons = [], 0
        for i, (raw, has_y, flag) in enumerate(spec):
            cons = cons + 1 if raw else 0
            out.append(dict(start=i * 4, end=i * 4 + 4, start_ts=_ts(i * 4), end_ts=_ts(i * 4 + 3), status="ok",
                            new_segment=False, y_quality_raw=raw, y_quality_persisted=cons >= 2,
                            y_map_health=(0.3 if flag else 0.9) if has_y else None, y_flagged=flag if has_y else None,
                            health_index=0.9, evidence_id=f"e{i}"))
        return out
    residual = pts([(True, True, True), (True, True, True), (False, False, None), (True, True, True), (False, True, False)])
    [ep] = episodes.incident_episodes(residual, "quality")
    assert ep["interrupted_windows"] == 1 and ep["end_reason"] == "cleared"
    level = pts([(True, False, None), (True, False, None), (False, False, None), (True, False, None),
                 (True, False, None)])
    assert len(episodes.incident_episodes(level, "quality")) == 2


# ---------------------------------------------------------------- S1：結構掃描

def test_s1_structural_scan_and_its_self_test():
    """S1 WHY（C4 不重犯，靠結構不靠自覺）：
    - 每個 ``poll_once(`` 都要帶 ``segments=``（停機、換產品才會歸零）；既有不需要分段的呼叫處逐一列在白名單並寫理由；
    - ``segment_ids``／``segment_starts``／``stop_gap_conflict``／``tail_segments`` 的停機門檻一律明確給、不得是字面 None；
    - 監控表的線鍵只准由 ``monitor.line_key`` 產生（不得自行拼「代號@建立時間」）。
    掃描器自我測試：刻意寫錯的原始碼要報出每一種。"""
    import ast
    allowed_poll = {
        # 單一連續區塊（已先依段切開、或本身就是一窗／一段），分段無意義；不屬於線上連續計數
        ("src/health_index/deploy/acceptance.py", "score_runs"),       # 驗收：已依 runs 切成連續段分別評
        ("src/health_index/deploy/data_workspace.py", "score_snapshot"),  # 資料管理：已依停機門檻切段後逐段評
        ("src/health_index/deploy/demo.py", "window_detail"),          # 單一窗下鑽
        ("src/health_index/deploy/demo.py", "monitoring_overview"),    # 舊總覽：只評最後一窗
        ("src/health_index/deploy/lifecycle.py", "assess_model_currency"),  # 近期確認正常資料的一段時效檢查
        ("src/health_index/deploy/runner.py", "replay_to_file"),       # 舊可續跑回播檔（工具用；設定由呼叫端給）
    }

    def scan(source: str, rel: str) -> list[str]:
        tree = ast.parse(source)
        hits = []
        parents: dict = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node

        def func_of(node):
            while node in parents:
                node = parents[node]
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    return node.name
            return None
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
                kws = {k.arg: k.value for k in node.keywords}
                if name == "poll_once" and "segments" not in kws and (rel, func_of(node)) not in allowed_poll:
                    hits.append(f"{rel}:{node.lineno}: poll_once 沒帶 segments=")
                if name in ("segment_ids", "segment_starts", "stop_gap_conflict", "tail_segments"):
                    v = kws.get("stop_gap_minutes")
                    if v is None or (isinstance(v, ast.Constant) and v.value is None):
                        hits.append(f"{rel}:{node.lineno}: {name} 的 stop_gap_minutes 沒有明確給")
            if isinstance(node, ast.JoinedStr) and func_of(node) != "line_key" and "monitor" in rel:
                text = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
                fmt = [v for v in node.values if isinstance(v, ast.FormattedValue)]
                if "@" in text and len(fmt) >= 2:
                    hits.append(f"{rel}:{node.lineno}: 自行拼接線鍵（請用 line_key）")
        return hits
    hits = []
    for base in ("src", "frontend"):
        for path in (_ROOT / base).rglob("*.py"):
            rel = path.relative_to(_ROOT).as_posix()
            hits += scan(path.read_text(encoding="utf-8"), rel)
    assert not hits, hits
    bad = textwrap.dedent("""
        def f(b, src, st, frame, ref):
            poll_once(b, src, st, window=4)
            segment_ids(frame, stop_gap_minutes=None)
            stop_gap_conflict(frame)
            key = f"{ref['id']}@{ref['created_at']}"
    """)
    found = scan(bad, "src/health_index/deploy/monitor.py")
    assert len(found) == 4 and any("poll_once" in h for h in found) and any("line_key" in h for h in found)


# ---------------------------------------------------------------- 接手補完（impl-r1b）

def test_i4_applied_line_revalidated_with_another_model_and_rolled_back_opens_nothing_new(ready, monkeypatch):
    """I4（D6 部分）WHY（P1-2、D6）：資料管理同一份快照換模型重新驗證、套用，再回退——每一次都是新的評分設定
    （新 epoch），但都是同一段資料：件數不變、只併入新證據；最後再跑一輪事件檔一個位元組都不變。"""
    from health_index.deploy.replay_workspace import ReplayWorkspace
    w, v, root, _inputs, _c = ready
    reg = root / "registry.json"
    real_current = ReplayWorkspace.current
    monkeypatch.setattr(ReplayWorkspace, "current",
                        lambda self, r, pid: _crafted(real_current(self, r, pid), "NAAANNAAAN"))
    report = w.validate(v, registry_path=reg, models_dir=root)
    apply(w, preview(w, report, root), root)                       # r1：候選模型
    assert monitor.run_once(str(root), str(w.root), now=_NOW).exit_code == 0
    store = IncidentStore(str(root / "incidents.json"))
    first = sorted(it["id"] for it in store.list())
    assert len(first) == 2
    apply(w, preview(w, report, root, role="reference"), root)    # r2：同一份快照、換成原模型
    assert monitor.run_once(str(root), str(w.root), now=_LATER).exit_code == 0
    r1 = next(h for h in w.history(reg, "P") if h["revision"] == 1)
    rp = w.prepare_change(reg, root, rollback_id=r1["id"])         # r3：回退到 r1
    w.commit_change(rp["id"], reg, root, dict(actor="engineer", note="回退", confirmed=True,
                                              ack_time_regression=True))
    assert monitor.run_once(str(root), str(w.root), now=_LATER).exit_code == 0
    assert sorted(it["id"] for it in store.list()) == first
    assert all(len(it["evidence"]) == 3 and it["source_mode"] == "workspace" for it in store.list())
    # 歷程寫明改用哪一個使用版本（之後追得回「這筆證據是哪一版判的」）
    assert all(any("使用版本 r2" in (h.get("note") or "") for h in it["history"]) for it in store.list())
    key = monitor.line_key(policy.line_ref(AssetStore(str(reg)).get_process("P")))
    assert [e["reason"] for e in _epochs(str(w.root), key)] == ["first", "binding_changed", "binding_changed"]
    raw = (root / "incidents.json").read_bytes()
    monitor.run_once(str(root), str(w.root), now=_LATER)
    assert (root / "incidents.json").read_bytes() == raw


def test_status_reads_only_recent_runs_and_old_run_records_are_pruned(tmp_path, monkeypatch):
    """Rule 6 WHY：首頁每次載入都讀監控狀態；每 5 分鐘一輪、一年約 10 萬筆執行紀錄。狀態只該讀最近幾輪（舊紀錄
    即使內容讀不懂也不影響首頁），執行紀錄也要有上限，不能讓 catalog.sqlite3 與備份越跑越大。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    monkeypatch.setattr(monitor, "KEEP_RUNS", 5)
    _run(s)
    con = sqlite3.connect(Path(s.data) / "catalog.sqlite3")
    with con:  # 很久以前的一筆紀錄內容壞了：首頁不應該去讀它
        con.execute("INSERT INTO monitor_runs VALUES (?,?,?,?,?)", ("old-bad", "2025-01-01T00:00:00+08:00",
                    "2025-01-01T00:00:10+08:00", 1, "not json"))
        con.execute("UPDATE monitor_runs SET rowid = 0 WHERE id='old-bad'")
    con.close()
    for i in range(3):
        _run(s, now=f"2026-10-08T09:{10 + i:02d}:00+08:00")
    st = monitor.status(s.models, s.data, now="2026-10-08T09:14:00+08:00")
    assert st["state"] == "ok" and st["last_run"]["started_at"].startswith("2026-10-08T09:12")
    for i in range(8):
        _run(s, now=f"2026-10-08T10:{i:02d}:00+08:00")
    assert _rows(s.data, "SELECT count(*) FROM monitor_runs")[0][0] == 5
    assert not _rows(s.data, "SELECT id FROM monitor_runs WHERE id='old-bad'")


def test_stalled_and_failed_monitor_rows_are_red_on_home():
    """§9.1 WHY：「可能已停擺」「上一次無法開始」要紅字（與燈號同等級的警示），不能和「執行太久」一樣只是黃字，
    否則監控停了沒人注意。"""
    from frontend import workbench as wb
    for state in ("stalled", "failed"):
        assert "pg-notice alarm" in str(wb.monitor_row({"state": state, "tone": "alarm", "text": "x"}))
    assert "pg-notice warning" in str(wb.monitor_row({"state": "long_running", "tone": "warning", "text": "x"}))


def test_line_without_created_at_is_skipped_loudly_on_home(tmp_path, monkeypatch):
    """§6.2-3.1 WHY（C4「只用產線代號記進度」）：登錄紀錄缺建立時間的線不能被監控（刪掉重建同名會接到舊進度）；
    但不能默默略過——首頁那條線要寫明「自動監控略過它」。"""
    from frontend import workbench as wb
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    d = json.loads(Path(s.reg).read_text(encoding="utf-8"))
    d["processes"][0].pop("created_at")
    Path(s.reg).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    rep = _run(s)
    assert monitor.NO_CREATED_AT in rep.lines[s.p["id"]]["message"] and s.h["calls"] == 0
    monkeypatch.setattr(demo, "_score_current", lambda *a, **k: (0.9, False, "healthy"))
    ov = demo.assets_overview(s.reg, s.models, incidents_path=str(s.path), workspace_dir=s.data)
    assert monitor.NO_CREATED_AT in str(wb.overview(ov))


def test_line_whose_applied_version_is_missing_is_not_scored_with_the_old_model(tmp_path, monkeypatch):
    """P0-3 WHY：資料工作區被換掉（環境變數指錯）時，這條線上次用的使用版本找不到；異常證據頁不顯示舊模型的結果，
    自動監控也不能退回原登錄模型評分、開案——要停這條線並寫明原因，其他線照常。"""
    from health_index.deploy import storage
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    real = storage.inspect

    def moved(ctx):
        st = real(ctx)
        st.lines[s.p["id"]] = "這條線上次使用工作區版本 r2（在 D:\\old），目前的資料工作區找不到。"
        return st
    monkeypatch.setattr(storage, "inspect", moved)
    rep = _run(s)
    assert rep.exit_code == 1 and rep.lines[s.key]["failed"] and "找不到" in rep.lines[s.key]["message"]
    assert s.h["calls"] == 0 and not s.path.exists() and not _rows(s.data, "SELECT * FROM monitor_scores")


def test_cli_unexpected_error_is_logged_exits_2_and_loop_keeps_going(tmp_path, monkeypatch, capsys):
    """§6.1 WHY（fail loud）：排程用 pythonw 執行、看不到視窗；程式意外出錯時原因要留在紀錄檔、結束碼不能是 0，
    loop 也不能因一輪出錯就整個停掉（首頁會在 3 倍間隔後顯示可能停擺，但原因要查得到）。"""
    import logging
    models, data = tmp_path / "m", tmp_path / "d"
    monkeypatch.setenv("HEALTH_INDEX_MODELS_DIR", str(models))
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(data))
    monkeypatch.chdir(tmp_path)
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise RuntimeError("模擬意外錯誤")

    def stop(_seconds):
        raise KeyboardInterrupt
    monkeypatch.setattr(monitor, "run_once", boom)
    monkeypatch.setattr(monitor.time, "sleep", stop)
    try:
        assert monitor.main(["run-once"]) == monitor.EXIT_CANNOT_START
        assert monitor.main(["loop"]) == monitor.EXIT_OK and calls["n"] == 2
    finally:
        for h in list(monitor.log.handlers):
            if isinstance(h, logging.FileHandler):
                h.close()
                monitor.log.removeHandler(h)
    text = Path(monitor.log_path(str(data))).read_text(encoding="utf-8")
    assert "模擬意外錯誤" in text and "Traceback" in text
    assert "紀錄檔" in capsys.readouterr().out


def test_page_switched_to_applied_version_while_computing_shows_the_new_version(tmp_path, monkeypatch):
    """WHY（P0-2／D6）：異常證據頁算主因較慢；計算期間這條線剛被資料管理切到工作區版本時，頁面要改顯示新版本，
    不能把舊模型的結果當成這條線目前的狀態（原本靠開案時的 legacy_write_guard 擋，頁面不開案後要另外再確認一次）。"""
    from frontend import demo_app as ui
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    for k, v in (("_MODELS_DIR", s.models), ("_REGISTRY", s.reg), ("_INCIDENTS", str(s.path)), ("_DATA_DIR", s.data)):
        monkeypatch.setattr(ui, k, v)
    heads = iter([None, None, {"binding_id": "b", "revision": 1}])
    monkeypatch.setattr(ui, "_workspace_head", lambda ctx: next(heads))
    monkeypatch.setattr(ui, "_workspace_result", lambda ctx: ("新版本", None, None, {}))
    bundle = {"bundle_path": "unused", "dataset": "synthetic", "process_id": s.p["id"], "display_name": "A 線",
              "model_id": s.m["id"]}
    assert ui._run("results", bundle, "synthetic", 4)[0] == "新版本"


def test_two_writers_on_the_same_epoch_the_later_one_writes_nothing(tmp_path, monkeypatch):
    """§8.3 WHY：網頁「立即檢查」與排程不會同時跑（monitor.lock），但同一個 epoch 的進度仍以版本號樂觀檢查——拿著
    舊版本號的寫入者不得蓋掉別人剛寫的分數與進度（一筆交易，不符就什麼都不寫，下一輪再算）。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    _run(s)
    [ep] = _epochs(s.data, s.key)
    before = _rows(s.data, "SELECT * FROM monitor_scores ORDER BY start_row")
    with monitor._db(s.data) as con:
        version, carry = monitor._state(con, ep["id"])
        with pytest.raises(monitor.MonitorBusy):
            monitor._put_state(con, ep["id"], version - 1, {"scored": False}, [(999, {"bogus": True})])
        assert monitor._state(con, ep["id"]) == (version, carry)
    assert _rows(s.data, "SELECT * FROM monitor_scores ORDER BY start_row") == before


def test_each_round_only_rechecks_periods_in_the_lookback_after_the_first_full_sync(tmp_path, monkeypatch):
    """§7.1 WHY（Rule 6）：每 5 分鐘一輪，不能每輪把整份歷史的每一件都重新核對一次；第一次完整同步之後，只核對回看範圍
    （最新資料往回 30 天、與最早未結束期間取較早者）內的期間。"""
    from health_index.deploy.events import IncidentStore as Store
    day = 60 * 24
    s = _setup(tmp_path, monkeypatch, _timeline("NAAN" + "N" * 8 + "NAAN", w=5 * day))
    calls = []
    real = Store.upsert_episode

    def counted(self, **kw):
        calls.append(kw["episode"]["start_ts"])
        return real(self, **kw)
    monkeypatch.setattr(Store, "upsert_episode", counted)
    _run(s)
    assert len(calls) == 2 and len(s.inc.list()) == 2
    calls.clear()
    _run(s, now=_LATER)
    assert len(calls) == 1  # 60 天前已解除的那一件不再每輪核對


def test_line_deleted_during_the_round_gets_no_new_case(tmp_path, monkeypatch):
    """I18（監控端）WHY：一輪之中這條線剛被刪除——開案前（事件檔鎖內）要重讀登錄確認這條線還在，否則會留下一件沒有
    產線、也不會被刪除流程關掉的孤兒待辦。刪掉後重建同名的線（建立時間不同）也不算同一條。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NAAAN"))
    real = monitor.sync_incidents

    def delete_then_sync(c, **kw):
        AssetStore(s.reg).soft_delete_process(s.p["id"], reason="停用", by="王")
        return real(c, **kw)
    monkeypatch.setattr(monitor, "sync_incidents", delete_then_sync)
    rep = _run(s)
    assert rep.lines[s.key].get("created", 0) == 0
    assert not s.path.exists() or s.inc.list() == []


def test_applied_line_switched_to_another_version_during_sync_writes_nothing(ready, monkeypatch):
    """I16（workspace→workspace）WHY：依報告 r1 評分完、寫待辦前，這條線剛被換成 r2——不得用 r1 的結果開案（使用版本
    必須仍是這次評分的那一份），下一輪改用 r2。"""
    w, root = _workspace_line(ready, monkeypatch, "NAAAN")
    v = ready[1]
    real = monitor.sync_incidents
    done = {"n": 0}

    def switch_then_sync(c, **kw):
        if not done["n"]:
            done["n"] += 1
            r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
            apply(w, preview(w, r, root, role="reference"), root)
        return real(c, **kw)
    monkeypatch.setattr(monitor, "sync_incidents", switch_then_sync)
    rep = monitor.run_once(str(root), str(w.root), now=_NOW)
    assert rep.exit_code == 0 and not (root / "incidents.json").exists()
    monitor.run_once(str(root), str(w.root), now=_LATER)
    [it] = IncidentStore(str(root / "incidents.json")).list()
    assert it["evidence"][0]["revision"] == 2
