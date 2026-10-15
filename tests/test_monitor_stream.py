"""自動監控 stream 模式與三處一致（監控設計批次 6：§6.3、§6.4、§6.5、§4.6、§9.1–§9.3）WHY 測試（Rule 9）。

WHY：綁了資料來源、有現役模型（或資料管理套用版本）的線，自動監控要用模型評「收進來的新資料」，而且：
- 一次評一點（每輪只評新資料）的結果必須和整條資料流從頭回播**逐窗相同**——否則首頁、產線明細、異常證據三處各說各話
  （P0-9），停機、換產品後也可能沿用前段計數（P0-8）。尾段分段要從資料流真實的上一列（cursor−1）算起。
- 換模型、改停機門檻是新 epoch，但一段持續異常仍是**一件**待辦（P1-2；紅隊實測原稿在切換點拆成兩件）；主代理裁定：
  新設定從游標往前 k−1 窗重算連續計數（與首頁 ``_current_window`` 同算法），重算的窗不存、不開案。
- 監控停了，即時線燈號要變灰色「過期」，不能停在最後一次的綠燈（C2）；來源連不上要寫「暫時連不上（第 N 次）」，
  不能寫「沒有新資料」（P1-4）。
這些測試在下列任一情況回來時必須失敗：尾段從 cursor 而不是 cursor−1 算；停機後第一窗沿用前段計數；換模型或改門檻
就把進行中的異常拆成兩件；改門檻直接把計數歸零（與首頁不一致）；換模型時沿用舊 RunnerState 被吞掉；首頁對即時線
重算資料集而不是讀已存分數；證據頁下鑽回播建模快照。
"""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import bundle as bundle_mod, demo, monitor, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.bundle import build_bundle
from health_index.deploy.events import IncidentStore
from health_index.deploy.ingest import SourceCatalog
from health_index.deploy.runner import run_replay
from health_index.deploy.sources import FrameSource, segment_ids
from health_index.deploy.workspace_datasets import applicable_mask
from health_index.health import HealthIndex
from test_candidate_workspace import case  # noqa: F401（pytest 夾具）
from test_ingest_file import CONTRACT, MAPPING
from test_replay_workspace import ready  # noqa: F401（pytest 夾具）
from test_workspace_datasets import own  # noqa: F401（pytest 夾具）

FEATURES = ["TI101", "PI201"]
W = 10                                     # 模型窗長（每分鐘一筆 → 10 分鐘一段）
T0 = pd.Timestamp("2026-10-08 00:00")     # 資料時間（台北時間，MAPPING 宣告 Asia/Taipei）
# 固定亂數的正常資料（TI101 約 80±0.1、PI201 約 2±0.02）；模型用第 3000–3299 筆擬合，資料流用前面的列
_BASE = np.round(np.random.default_rng(7).normal(size=(4000, 2)) * [0.1, 0.02] + [80.0, 2.0], 6)
DRIFT = 1.5                                # TI101 偏高 1.5（約 15 個正常波動）：一定超標


def _local(minute) -> str:
    return (T0 + pd.Timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:00+08:00")


def _csv(minutes, *, drift=(), bad=None) -> str:
    """minutes＝分鐘序號（跳號＝資料中斷）；drift＝這些分鐘 TI101 偏高；bad＝{分鐘: PI201 的文字}。"""
    bad = bad or {}
    drift = set(drift)
    lines = ["time,TI101,PI201"]
    for i in minutes:
        ti, pi = _BASE[i]
        if i in drift:
            ti += DRIFT
        t = (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M")
        lines.append(f"{t},{ti:.6f},{bad.get(i, f'{pi:.6f}')}")
    return "\n".join(lines) + "\n"


def _write(folder, text, name="L1.csv"):
    (Path(folder) / name).write_bytes(text.encode("utf-8"))


def _save_model(models, name, columns=FEATURES, rows=slice(3000, 3300)):
    X = _BASE[rows]
    b = build_bundle("A", HealthIndex().fit(X), list(columns), golden=X, created_at=name, window=W, compute_fwer=False)
    bundle_mod.save(b, str(Path(models) / name))
    return b


def _env(tmp_path, monkeypatch):
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    data.mkdir()
    # 證據頁下鑽（st-<資料流>）依環境變數找資料管理資料夾（D-2）：與網頁同一個規則
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(data))
    monkeypatch.setenv("HEALTH_INDEX_MODELS_DIR", str(models))
    return SimpleNamespace(models=str(models), data=str(data), reg=str(models / "registry.json"), tmp=tmp_path,
                           inc=IncidentStore(str(models / "incidents.json")), incidents=str(models / "incidents.json"))


def _spec(env, folder, title):
    return SourceCatalog(env.data).save_spec({
        "kind": "file", "title": title,
        "connection": {"folder": str(folder), "pattern": "L1*.csv",
                       "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1, "sheet": None},
                       "settle_seconds": 0},
        "mapping": dict(MAPPING)}, by="王小明", reason="測試")


def _line(env, name, *, model="a_v1.joblib", folder=None, spec=None):
    """一條綁了檔案資料來源的線；model＝現役模型檔名（None＝沒有現役模型）。"""
    p = demo.create_process(env.reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    if model:
        b = _save_model(env.models, model)
        AssetStore(env.reg).record_build(p["id"], path=model, dataset="synthetic", golden_range=(3000, 3300),
                                         fingerprint_hi=b.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    folder = folder or (env.tmp / f"share_{p['id']}")
    folder.mkdir(exist_ok=True)
    spec = spec or _spec(env, folder, f"{name}匯出檔")
    bnd = SourceCatalog(env.data).bind_line(env.reg, p["id"], spec["id"], machine="L1", start_after=None,
                                            contract=CONTRACT, by="王小明", reason="開始自動監控")
    return SimpleNamespace(p=p, binding=bnd, folder=folder, spec=spec, key=monitor.line_key(policy.line_ref(p)))


def _run(env, now=None, **kw):
    return monitor.run_once(env.models, env.data, now=now, **kw)


def _rows(env, sql, *args):
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def _epochs(env, key):
    return sorted((json.loads(b) for (b,) in _rows(env, "SELECT body FROM monitor_epochs WHERE line_key=?", key)),
                  key=lambda e: e["seq"])


def _scores(env, epoch_id):
    return [json.loads(b) for (b,) in _rows(env, "SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row",
                                             epoch_id)]


def _body(env, key):
    (b,) = _rows(env, "SELECT body FROM monitor_lines WHERE line_key=?", key)[0]
    return json.loads(b)


def _set_gap(env, line, minutes):
    state = policy.read(env.data)
    policy.update_line(env.data, "stop_gap_minutes", policy.line_ref(line.p), minutes, by="王小明", reason="停機紀錄",
                       expected_version=state["version"])


def _new_version(env, line, name):
    b = _save_model(env.models, name)
    return AssetStore(env.reg).record_build(line.p["id"], path=name, dataset="synthetic", golden_range=(3000, 3300),
                                            fingerprint_hi=b.fingerprint_hi, at="2026-02-01T00:00:00+08:00")


def _replay(env, line, model="a_v1.joblib", stop_gap=30):
    """整條資料流從頭回播（與監控同一個模型、同一套分段規則）。"""
    frame = SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES).frame()
    segs = segment_ids(frame, stop_gap_minutes=stop_gap, sample_seconds=60, applicable=applicable_mask(frame, None))
    b = bundle_mod.load(str(Path(env.models) / model))
    return run_replay(b, FrameSource(frame, FEATURES), window=W, segments=segs)


def _same_windows(stored, replay):
    """逐窗比較（健康度取 4 位：已存分數與時間線同一個寫法）。"""
    got = [(s["start"], s["end"], s["status"], s["consecutive"], s["persisted_alarm"], s["raw_alarm"],
            s["health_index"]) for s in stored]
    want = [(s.start, s.end, s.status, s.consecutive, s.persisted_alarm, s.raw_alarm,
             None if s.health_index is None else round(s.health_index, 4)) for s in replay]
    return got, want


# ---------------------------------------------------------------- M1：增量＝回播

def test_m1_incremental_scoring_equals_full_replay(tmp_path, monkeypatch):
    """M1 WHY：資料分不規則大小長大（含停機、短缺口、一格壞值、跨輪的持續偏移），每輪只評新資料的結果必須和整條資料流
    從頭回播逐窗相同；其中一輪剛好停在停機缺口前（cursor 對齊缺口）、偏移跨好幾輪——尾段若從 cursor 而不是 cursor−1
    算，不是漏掉停機就是每輪都把計數歸零，這裡會紅。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    minutes = [m for m in range(0, 420) if not (100 <= m < 145) and m not in (210, 211)]
    drift = range(260, 340)
    bad = {230: "Bad Input"}
    for upto in (37, 99, 175, 263, 300, 350, 420):
        _write(line.folder, _csv([m for m in minutes if m <= upto], drift=drift, bad=bad))
        assert _run(env).exit_code == 0
    [ep] = _epochs(env, line.key)
    assert ep["mode"] == "stream" and ep["stream_id"] == line.binding["stream_id"]
    stored = _scores(env, ep["id"])
    got, want = _same_windows(stored, _replay(env, line))
    assert got == want and len(got) >= 35
    after_stop = next(s for s in stored if s["start"] == 100)
    assert after_stop["new_segment"] is True and after_stop["start_ts"].startswith("2026-10-07T18:25")
    assert any(s["status"] == "unavailable" for s in stored)
    assert any(s["persisted_alarm"] for s in stored)
    # 每段都帶資料時間與所屬段的開始時間（P1-6 回歸段判定、待辦通知用）
    assert all(s["start_ts"] and s["end_ts"] and s["segment_start_ts"] for s in stored)


# ---------------------------------------------------------------- M2／M3：停機與每線門檻

def test_m2_stop_between_rounds_restarts_the_count(tmp_path, monkeypatch):
    """M2 WHY（P0-8、主代理裁定）：停機前已持續告警，兩輪之間資料中斷 ≥ 停機門檻 → 停機後第一窗只是「待確認」
    （計數從 0 起算），而且是新段：進行中的異常在停機處結束、停機後再持續才開另一件。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), drift=range(30, 60)))
    assert _run(env).exit_code == 0
    _write(line.folder, _csv(list(range(0, 60)) + list(range(105, 135)), drift=list(range(30, 60)) + list(range(105, 135))))
    assert _run(env).exit_code == 0
    [ep] = _epochs(env, line.key)
    stored = {s["start"]: s for s in _scores(env, ep["id"])}
    assert stored[50]["status"] == "alarm"
    assert (stored[60]["status"], stored[60]["consecutive"], stored[60]["new_segment"]) == ("pending", 1, True)
    assert stored[70]["status"] == "alarm"
    items = sorted(env.inc.list(), key=lambda it: it["episode"]["start_ts"])
    assert len(items) == 2 and items[0]["episode"]["end_reason"] == "segment_end"
    # GAP-R1.1.2.3 驗收句 3 在資料流層的明確證據：停機缺口內不能多出補出來的列——資料流只有真的寫入的 90 列
    # （第 0–59、105–134 分鐘）；收資料時若補出缺口列，這裡與上面第 60 列的斷言都會紅。
    assert len(SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES)) == 90


def test_m3_same_data_two_lines_each_uses_its_own_stop_gap(tmp_path, monkeypatch):
    """M3 WHY（每線停機門檻）：兩條線收同一份「中間缺 60 分鐘、前後都超標」的資料；A 線設 120 分鐘（缺口不是停機，
    缺口後第一窗延續持續告警），B 線用全系統 30 分鐘（缺口是停機，缺口後只是待確認）。"""
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    _set_gap(env, a, 120)
    text = _csv(list(range(0, 40)) + list(range(100, 140)), drift=list(range(20, 40)) + list(range(100, 140)))
    _write(a.folder, text)
    _write(b.folder, text)
    assert _run(env).exit_code == 0
    sa = {s["start"]: s for s in _scores(env, _epochs(env, a.key)[-1]["id"])}
    sb = {s["start"]: s for s in _scores(env, _epochs(env, b.key)[-1]["id"])}
    assert sa[40]["status"] == "alarm" and sa[40]["consecutive"] == 3 and not sa[40]["new_segment"]
    assert sb[40]["status"] == "pending" and sb[40]["consecutive"] == 1 and sb[40]["new_segment"]
    assert _epochs(env, a.key)[-1]["settings"]["stop_gap_minutes"] == 120
    assert len(env.inc.list(product=a.p["id"])) == 1 and len(env.inc.list(product=b.p["id"])) == 2


# ---------------------------------------------------------------- M4／M5／T26：epoch

def test_m4_threshold_change_is_a_new_epoch_from_the_cursor_and_recounts_k_minus_1_windows(tmp_path, monkeypatch):
    """M4＋主代理裁定 WHY：改門檻＝新 epoch，從游標接續（舊分數不重算）；新設定從游標往前 k−1 窗**重算**連續計數
    （與首頁 _current_window 同算法）——直接歸零的話首頁會亮紅燈、排程卻還沒開案（獨立複核實測）。重算的窗不存進
    新 epoch、也不開案。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 70), drift=range(60, 70)))
    assert _run(env).exit_code == 0
    [e1] = _epochs(env, line.key)
    before = _scores(env, e1["id"])
    assert before[-1]["start"] == 60 and before[-1]["status"] == "pending"
    _set_gap(env, line, 120)
    _write(line.folder, _csv(range(0, 100), drift=range(60, 100)))
    assert _run(env).exit_code == 0
    _e1, e2 = _epochs(env, line.key)
    assert e2["reason"] == "settings_changed" and e2["start_row"] == 70
    assert _scores(env, e1["id"]) == before  # 舊 epoch 的分數不重算
    new = _scores(env, e2["id"])
    assert new[0]["start"] == 70 and all(s["start"] >= 70 for s in new)  # 重算窗（60–70）不存進新 epoch
    assert (new[0]["consecutive"], new[0]["status"]) == (2, "alarm")  # 歸零的話是 1／pending
    (_v, carry), = [(v, json.loads(c)) for v, c in _rows(env, "SELECT version, carry FROM monitor_state WHERE epoch_id=?",
                                                           e2["id"])]
    assert carry["warmup"] == {"from_row": 60, "windows": 1, "consecutive": 1}
    [it] = env.inc.list()
    assert it["episode"]["start_ts"] == before[-1]["start_ts"]  # 從重算前那一窗開始的同一段異常
    # 首頁讀同一份已存分數：紅燈
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    a = next(x for x in ov["assets"] if x["process_id"] == line.p["id"])
    assert a["status"] == "alarm"


def test_m5_model_change_is_a_new_epoch_and_reusing_the_old_runner_state_is_a_line_error(tmp_path, monkeypatch):
    """M5 WHY（C4「重建模型沿用舊連續告警數」）：換模型＝新 epoch（model_changed）；若程式錯把舊模型的 RunnerState
    交給新模型，poll_once 會拋 identity changed——這必須是這條線的錯誤（結束碼 1），不得被捕捉後沿用舊計數。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 40)))
    assert _run(env).exit_code == 0
    _new_version(env, line, "a_v2.joblib")
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    e1, e2 = _epochs(env, line.key)
    assert e2["reason"] == "model_changed" and e2["start_row"] == 40
    (old_runner,), = _rows(env, "SELECT runner FROM monitor_state WHERE epoch_id=?", e1["id"])
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    with con:
        con.execute("UPDATE monitor_state SET runner=? WHERE epoch_id=?",
                    (json.dumps({**json.loads(old_runner), "cursor": 60}), e2["id"]))
    con.close()
    n_before = len(_scores(env, e2["id"]))
    _write(line.folder, _csv(range(0, 80)))
    rep = _run(env)
    assert rep.exit_code == 1 and rep.lines[line.key]["failed"]
    assert "identity" in rep.lines[line.key]["message"]
    assert len(_scores(env, e2["id"])) == n_before


def test_t26_stream_threshold_change_is_disclosed_and_unreadable_policy_stops_the_round(tmp_path, monkeypatch):
    """T26（stream）WHY（stopgap §8.1-1/2/3）：兩輪之間改門檻 → 新 epoch（settings_changed），epoch 記值／來源／設定版本；
    之後併入的待辦歷程寫「本線停機門檻於 … 由 30 改為 120」。設定檔讀不到 → 整輪 exit 2，不改用 30 分鐘。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 50), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    _set_gap(env, line, 120)
    _write(line.folder, _csv(range(0, 70), drift=range(20, 70)))
    assert _run(env).exit_code == 0
    e1, e2 = _epochs(env, line.key)
    assert e1["settings"]["stop_gap_minutes"] == 30 and e2["reason"] == "settings_changed"
    assert (e2["settings"]["stop_gap_minutes"], e2["settings"]["stop_gap_source"]) == (120, "line")
    assert e2["settings"]["policy_version"] == policy.read(env.data)["version"]
    [it] = env.inc.list()
    assert any("由 30 改為 120" in (h.get("note") or "") for h in it["history"])
    assert "由 30 改為 120" in _body(env, line.key)["epoch"]["note"]
    (Path(env.data) / "policy.json").write_text("{壞掉", encoding="utf-8")
    n_scores = len(_rows(env, "SELECT 1 FROM monitor_scores"))
    _write(line.folder, _csv(range(0, 90), drift=range(20, 90)))
    rep = _run(env)
    assert rep.exit_code == 2 and rep.fatal["code"] == "policy_unreadable"
    assert len(_rows(env, "SELECT 1 FROM monitor_scores")) == n_scores


# ---------------------------------------------------------------- E1–E4：epoch 不拆案、尾段取樣間隔

def _sustained(env, line):
    _write(line.folder, _csv(range(0, 60), drift=range(30, 60)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    return it


def _still_one_case(env, line, first, epoch_reason):
    [it] = env.inc.list()
    assert it["id"] == first["id"] and it["episode"]["start_ts"] == first["episode"]["start_ts"]
    assert it["episode"].get("end_reason") is None
    eps = _epochs(env, line.key)
    assert eps[-1]["reason"] == epoch_reason
    first_new = _scores(env, eps[-1]["id"])[0]
    assert first_new["new_segment"] is False and first_new["status"] == "alarm"
    return it


def test_e1_new_model_during_a_sustained_alarm_keeps_one_case(tmp_path, monkeypatch):
    """E1 WHY（紅隊實測原稿在 3 個切換點都開出 2 件）：持續告警期間啟用新版本 → 仍是同一件待辦、期間沒有被結束、
    新 epoch 第一窗不是新段、開始時間不變；歷程記下換模型。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    first = _sustained(env, line)
    _new_version(env, line, "a_v3.joblib")
    _write(line.folder, _csv(range(0, 90), drift=range(30, 90)))
    assert _run(env).exit_code == 0
    it = _still_one_case(env, line, first, "model_changed")
    assert any("改用 v2" in (h.get("note") or "") for h in it["history"])


def test_e2_threshold_change_during_a_sustained_alarm_keeps_one_case(tmp_path, monkeypatch):
    """E2 WHY（P1-2、stopgap §8.1-3）：持續告警期間把門檻 30→120 → 同 E1，歷程記改門檻。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    first = _sustained(env, line)
    _set_gap(env, line, 120)
    _write(line.folder, _csv(range(0, 90), drift=range(30, 90)))
    assert _run(env).exit_code == 0
    it = _still_one_case(env, line, first, "settings_changed")
    assert any("由 30 改為 120" in (h.get("note") or "") for h in it["history"])


def test_e3_rebinding_to_another_folder_continues_and_keeps_one_case(tmp_path, monkeypatch):
    """E3 WHY（D-7）：改資料夾＝新資料流、從目前水位接續；正在持續告警時仍是同一件（新資料流第一列的「上一列」是前一條
    資料流的最後一列，carry 承接），不能因為換來源就把一段異常拆成兩件。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    first = _sustained(env, line)
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    spec2 = _spec(env, folder2, "A 線新匯出檔")
    nb = SourceCatalog(env.data).bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None,
                                           contract=CONTRACT, by="王小明", reason="改資料夾",
                                           expected_revision=line.binding["revision"])
    assert nb["stream_id"] != line.binding["stream_id"] and nb["continues_from_ts"]
    _write(folder2, _csv(range(0, 90), drift=range(30, 90)))
    assert _run(env).exit_code == 0
    it = _still_one_case(env, line, first, "stream_changed")
    eps = _epochs(env, line.key)
    assert eps[-1]["stream_id"] == nb["stream_id"] and eps[-1]["start_row"] == 0
    assert it["episode"]["last_seen_ts"] > first["episode"]["last_seen_ts"]


def test_e4_tail_uses_the_contract_sampling_interval_and_a_real_conflict_stops_scoring(tmp_path, monkeypatch):
    """E4 WHY：尾段只有停機前後兩列時，用尾段時間差的中位數當取樣間隔會把 45 分鐘停機誤當成取樣間隔、誤報「門檻不大於
    取樣間隔」；監控一律傳綁定契約的取樣間隔。門檻真的 ≤ 取樣間隔時：不評分、不開案，線狀態寫停機門檻短版說明，首頁有
    「設定這條線的停機門檻」按鈕。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    _write(line.folder, _csv(list(range(0, 60)) + [105]))
    assert _run(env).exit_code == 0
    body = _body(env, line.key)
    assert body["last"]["ok"] and (body.get("light") or {}).get("state") != "stop_gap_conflict"
    _set_gap(env, line, 1)
    _write(line.folder, _csv(list(range(0, 60)) + list(range(105, 140)), drift=range(105, 140)))
    n = len(_rows(env, "SELECT 1 FROM monitor_scores"))
    _run(env)
    assert len(_rows(env, "SELECT 1 FROM monitor_scores")) == n and not env.inc.list()
    body = _body(env, line.key)
    assert body["light"]["state"] == "stop_gap_conflict" and "停機門檻 1 分鐘" in body["last"]["message"]
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    a = next(x for x in ov["assets"] if x["process_id"] == line.p["id"])
    assert a["stop_gap_conflict"]["suggest"] == 4 and a["status"] == "data_unavailable"


# ---------------------------------------------------------------- M6／M12／M14／M20／M21

def test_m6_deleted_and_recreated_line_starts_from_nothing(tmp_path, monkeypatch):
    """M6 WHY（C4「只用產線代號記進度」）：刪掉重建同名的線是新的線身分——沒有 epoch、分數、綁定；舊待辦不併入新線。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _sustained(env, line)
    demo.delete_process(env.reg, line.p["id"], reason="重建", at="2026-03-01T00:00:00+08:00",
                        incidents_path=env.incidents)
    p2 = demo.create_process(env.reg, display_name="A 線", dataset="synthetic", at="2026-03-02T00:00:00+08:00")
    k2 = monitor.line_key(policy.line_ref(p2))
    assert k2 != line.key
    assert SourceCatalog(env.data).binding(env.reg, p2["id"]) is None
    _run(env)
    assert not _epochs(env, k2)
    assert not [it for it in env.inc.list() if policy.same_line(it.get("line"), policy.line_ref(p2))]
    assert env.inc.list() and all(it["status"] == "closed" for it in env.inc.list())


def test_m12_unreachable_folder_is_temporary_not_no_new_data_and_recovery_scores_the_same(tmp_path, monkeypatch):
    """M12 WHY（P1-4「暫時失敗不當成沒有新資料」）：共用資料夾連不上 → 線狀態寫「暫時連不上（第 N 次）」，不能寫「沒有新
    資料」；恢復後把缺的資料收齊，評分結果與一直正常的線逐窗相同（不跳窗、不重複）。"""
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    full = _csv(range(0, 120), drift=range(50, 80))
    _write(a.folder, _csv(range(0, 40)))
    _write(b.folder, _csv(range(0, 40)))
    assert _run(env).exit_code == 0
    stash = env.tmp / "stash"
    a.folder.rename(stash)
    _write(b.folder, _csv(range(0, 80), drift=range(50, 80)))
    rep = _run(env)
    assert rep.exit_code == 1 and rep.lines[a.key]["failed"] and not rep.lines[b.key]["failed"]
    body = _body(env, a.key)
    msg = body["last"]["message"]
    assert "暫時連不上（第 1 次）" in msg and "收資料：沒有新資料" not in msg and body["source"]["status"] == "error"
    _run(env)
    assert "暫時連不上（第 2 次）" in _body(env, a.key)["last"]["message"]
    stash.rename(a.folder)
    _write(a.folder, full)
    _write(b.folder, full)
    assert _run(env).exit_code == 0
    sa = _scores(env, _epochs(env, a.key)[-1]["id"])
    sb = _scores(env, _epochs(env, b.key)[-1]["id"])
    strip = [(s["start"], s["status"], s["consecutive"]) for s in sa]
    assert strip == [(s["start"], s["status"], s["consecutive"]) for s in sb] and len(strip) == 12


def test_m14_backlog_is_scored_over_several_rounds_without_skipping(tmp_path, monkeypatch):
    """M14 WHY（Rule 6、不跳窗）：第一次接手 50 段、每輪上限 12 段 → 本輪 12 段、寫「還有 38 段等下一輪評分」；
    幾輪之後與一次評完逐段相同。"""
    env = _env(tmp_path, monkeypatch)
    a, b = _line(env, "A 線"), _line(env, "B 線", model="b_v1.joblib")
    text = _csv(range(0, 500), drift=range(200, 260))
    _write(a.folder, text)
    _write(b.folder, text)
    monitor.run_once(env.models, env.data, only=b.p["id"], max_windows_per_line=1000)
    rep = monitor.run_once(env.models, env.data, only=a.p["id"], max_windows_per_line=12)
    assert rep.exit_code == 0
    body = _body(env, a.key)
    assert body["backlog_windows"] == 38 and "還有 38 段" in json.dumps(body, ensure_ascii=False)
    for _ in range(4):
        monitor.run_once(env.models, env.data, only=a.p["id"], max_windows_per_line=12)
    sa = _scores(env, _epochs(env, a.key)[-1]["id"])
    sb = _scores(env, _epochs(env, b.key)[-1]["id"])
    assert len(sa) == 50 and _body(env, a.key)["backlog_windows"] == 0
    assert [(s["start"], s["status"], s["consecutive"]) for s in sa] == \
        [(s["start"], s["status"], s["consecutive"]) for s in sb]
    assert len(env.inc.list(product=a.p["id"])) == len(env.inc.list(product=b.p["id"])) == 1


def test_m20_data_that_stopped_arriving_opens_a_stop_event_not_an_error(tmp_path, monkeypatch):
    """M20 WHY：資料超過「停機門檻＋監控間隔」沒有收到新資料（可能真的停機，或來源停止匯出），這一輪不是失敗。
    GAP-R1.1.2.3 改變的期望（原本斷言黃字「…沒有新資料」）：來源停了，首頁不能再沿用停送前的綠燈（R3.3.1「不得沿用上一筆
    結果」、R4.1.1「資料中斷的線主狀態不是健康」）——線狀態記下停送摘要（最後一筆資料的時間）、首頁燈號是「無法判斷」；
    舊黃字看的是資料時間、用詞說錯（資料一直有進來也會出現），改成延遲說明，而且停送中不顯示（停送的說明在燈號理由）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    rep = _run(env, now=_local(59 + 10))
    assert rep.exit_code == 0 and not any("沒有新資料" in n for n in _body(env, line.key)["notices"])
    rep = _run(env, now=_local(59 + 120))
    body = _body(env, line.key)
    assert rep.exit_code == 0 and body["last"]["ok"]
    assert not any("沒有新資料" in n or "燈號是那個資料時間的狀態" in n for n in body["notices"])
    outage = body["source"]["outage"]
    assert outage["open"] is True and outage["last_data_ts"] == "2026-10-07T16:59:00+00:00"
    a = monitor.stream_asset({**body, "updated_at": _local(59 + 120)}, interval=5, now=_local(59 + 120))
    assert a["status"] == "data_unavailable" and a["status"] != "stale" and a["health"] is None
    assert a["unavailable_reason"].startswith("資料停送：")


def test_m21_contract_mismatch_is_not_scored_and_says_why(tmp_path, monkeypatch):
    """M21 WHY（契約）：模型需要的參數資料流沒有（或單位不同）→ 不評分、白話指名參數；不能默默用錯的欄位評分。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線", model=None)
    X = np.c_[_BASE[3000:3300, 0], _BASE[3000:3300, 1] * 3]
    b = build_bundle("A", HealthIndex().fit(X), ["TI101", "FI301"], golden=X, created_at="m", window=W,
                     compute_fwer=False)
    bundle_mod.save(b, str(Path(env.models) / "fi.joblib"))
    AssetStore(env.reg).record_build(line.p["id"], path="fi.joblib", dataset="synthetic", golden_range=(0, 300),
                                     fingerprint_hi=b.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    _write(line.folder, _csv(range(0, 60)))
    rep = _run(env)
    assert rep.lines[line.key]["failed"] and not _rows(env, "SELECT 1 FROM monitor_scores")
    body = _body(env, line.key)
    assert body["light"]["state"] == "contract" and "FI301" in body["last"]["message"]


# ---------------------------------------------------------------- M11（Q-M3 在產品上可見）

def test_m11_bad_text_makes_that_window_unreadable_and_the_next_is_scored(tmp_path, monkeypatch):
    """M11 WHY（使用者裁決 Q-M3、P1-4）：一格沒宣告的文字只讓那一段「無法判讀」，下一段照常評分；線狀態要指名參數與
    原檔位置，產線頁看得到——不能讓一格壞值停住整條線，也不能默默略過。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 40), bad={15: "Bad Input"}))
    assert _run(env).exit_code == 0
    stored = {s["start"]: s for s in _scores(env, _epochs(env, line.key)[-1]["id"])}
    assert stored[10]["status"] == "unavailable" and stored[20]["status"] == "healthy"
    assert stored[10]["invalid_inputs"]["PI201"]["source_refs"] == ["L1.csv:17"]
    body = _body(env, line.key)
    text = " ".join(body["notices"])
    assert "無法判讀" in text and "PI201" in text and "L1.csv:17" in text and "之後的段照常評分" in text
    from frontend import workbench as wb
    notes = " ".join(str(n.children) for n in wb.monitor_line_notes(body))
    assert "L1.csv:17" in notes


# ---------------------------------------------------------------- 斷路與退避（§4.6）

def test_same_source_down_skips_the_other_lines_this_round(tmp_path, monkeypatch):
    """§4.6 WHY（Rule 6）：同一個資料來源本輪第一次連不上，其他共用它的線本輪直接略過（不再各等一次逾時），線狀態寫明；
    之前已收、還沒評的資料照評。"""
    env = _env(tmp_path, monkeypatch)
    a = _line(env, "A 線")
    b = _line(env, "B 線", model="b_v1.joblib", folder=a.folder, spec=a.spec)
    _write(a.folder, _csv(range(0, 30)))
    assert _run(env).exit_code == 0
    calls = []
    real = SourceCatalog.ingest_once

    def counted(self, stream_id, **kw):
        calls.append(stream_id)
        return real(self, stream_id, **kw)
    monkeypatch.setattr(SourceCatalog, "ingest_once", counted)
    a.folder.rename(env.tmp / "gone")
    rep = _run(env)
    assert len(calls) == 1 and rep.exit_code == 1
    skipped = b if calls[0] == a.binding["stream_id"] else a
    assert "同一個資料來源本輪已連不上，略過" in _body(env, skipped.key)["last"]["message"]


def test_repeated_failures_back_off_and_say_when_the_next_try_is(tmp_path, monkeypatch):
    """§4.6 WHY：連續失敗 3 次後，下次嘗試間隔加倍（監控間隔 × 2^(n−3)，上限 60 分鐘）；線狀態寫連續失敗次數、最後一次
    成功與下次嘗試時間。網頁「立即檢查」不受退避限制（人主動要求）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 30)))
    assert _run(env, now="2026-10-08T09:00:00+08:00").exit_code == 0
    line.folder.rename(env.tmp / "gone")
    for k in range(4):
        _run(env, now=f"2026-10-08T09:{5 * (k + 1):02d}:00+08:00")
    body = _body(env, line.key)
    assert body["source"]["consecutive_failures"] == 4 and body["source"]["next_try_at"]
    calls = []
    real = SourceCatalog.ingest_once
    monkeypatch.setattr(SourceCatalog, "ingest_once",
                        lambda self, sid, **kw: calls.append(sid) or real(self, sid, **kw))
    _run(env, now="2026-10-08T09:25:00+08:00")  # 4 次失敗 → 間隔 10 分鐘：09:20 失敗後要到 09:30 才再試
    assert not calls
    msg = _body(env, line.key)["last"]["message"]
    assert "連續失敗 4 次" in msg and "下次" in msg and "最後一次成功" in msg
    monitor.run_once(env.models, env.data, now="2026-10-08T09:26:00+08:00", only=line.p["id"], interactive=True)
    assert len(calls) == 1


# ---------------------------------------------------------------- M22／C1／C2：三處讀同一份已存分數

def test_m22_home_light_for_a_stream_line_comes_from_stored_scores(tmp_path, monkeypatch):
    """M22 WHY（P0-9）：即時線的首頁燈號＝最後一個可評分段（與 _current_window 同定義），讀已存分數，不重算資料集
    （_score_current 會回播建模資料，與即時資料是兩回事）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 50), drift=range(40, 50)))
    assert _run(env).exit_code == 0
    monkeypatch.setattr(demo, "_score_current", lambda *a, **k: pytest.fail("即時線不得重算資料集"))
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    a = next(x for x in ov["assets"] if x["process_id"] == line.p["id"])
    last = _scores(env, _epochs(env, line.key)[-1]["id"])[-1]
    assert (a["status"], a["pending"], a["health"]) == ("healthy", True, round(last["health_index"], 3))
    assert a["evidence_time"] == last["end_ts"] and ov["n_monitored"] == 1


def test_c1_home_line_detail_and_evidence_page_show_the_same_windows(tmp_path, monkeypatch):
    """C1 WHY（P0-9；紅隊指出證據頁原本回播建模快照）：同一個資料時間窗，在首頁、產線明細、異常證據三處的狀態與連續數
    相同；證據頁點窗下鑽用的是資料流本身（st-<資料流>），算出的指標與 StreamSource.frame(start, end) 相同。"""
    from frontend import demo_app as ui, fleet
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 80), drift=range(50, 80)))
    assert _run(env).exit_code == 0
    stored = [s for s in _scores(env, _epochs(env, line.key)[-1]["id"]) if s["status"] != "not_applicable"]
    for k, v in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                 ("_DATA_DIR", env.data)):
        monkeypatch.setattr(ui, k, v)
    monkeypatch.setattr(demo, "score_timeline", lambda *a, **k: pytest.fail("即時線不得回播建模資料"))
    detail = fleet.line_detail_data(env.reg, env.models, env.incidents, line.p["id"], workspace_dir=env.data)
    rt = detail["realtime"]
    assert [(p["start"], p["status"], p["consecutive"]) for p in rt["points"]] == \
        [(s["start"], s["status"], s["consecutive"]) for s in stored]
    assert (rt["current_status"], rt["current_health"]) == (detail["asset"]["status"], detail["asset"]["health"])
    m = AssetStore(env.reg).current_model(line.p["id"])
    bundle = {"bundle_path": str(Path(env.models) / m["path"]), "dataset": "synthetic", "process_id": line.p["id"],
              "display_name": "A 線", "model_id": m["id"]}
    status, _fig, _ymap, pts = ui._run("results", bundle, "synthetic", W)
    assert [(p["start"], p["status"], p["consecutive"]) for p in pts] == \
        [(s["start"], s["status"], s["consecutive"]) for s in stored]
    assert "即時資料流" in str(status)
    worst = next(p for p in pts if p["persisted_alarm"])
    click = {"points": [{"x": worst["ts"], "customdata": [worst["start"], worst["end"] - worst["start"]]}]}
    card = str(ui._detail(click, "engineer", bundle, "synthetic", W, pts))
    assert "詳細指標載入失敗" not in card and "不可下鑽" not in card
    d = demo.window_detail(bundle["bundle_path"], f"st-{line.binding['stream_id']}", worst["start"], worst["end"],
                           compute_fwer=False)
    X = SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES).frame(worst["start"], worst["end"])[FEATURES]
    b = bundle_mod.load(bundle["bundle_path"])
    assert d["mspc"]["T2_mean"] == round(float(b.health.mspc_.t2(X.to_numpy()).mean()), 4)


def test_c2_stalled_monitor_turns_the_stream_light_gray_stale(tmp_path, monkeypatch):
    """C2 WHY：自動監控超過停擺門檻（3 倍監控間隔）沒有更新這條線 → 即時線燈號改灰色「過期」，寫出最後結果的時間；
    不能一直顯示最後一次的綠燈（綠燈不能當放行依據）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 40)))
    assert _run(env, now="2026-10-08T09:00:00+08:00").exit_code == 0
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    with con:  # 監控最後一次更新這條線是很久以前
        con.execute("UPDATE monitor_lines SET updated_at=? WHERE line_key=?", ("2026-01-01T00:00:00+08:00", line.key))
    con.close()
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    a = next(x for x in ov["assets"] if x["process_id"] == line.p["id"])
    assert a["status"] == "stale" and a["status"] not in ("healthy", "alarm") and ov["n_monitored"] == 0
    assert "過期" in a["unavailable_reason"] and "健康" in a["unavailable_reason"]
    from frontend import workbench as wb
    tree = wb.overview(ov)
    assert "過期" in str(tree)
    # GAP-R1.1.2.3-a 瀏覽器驗證補（P1-M6 既有缺陷）WHY：「過期」列的主按鈕「查看製程」已到產線頁（ui-line）；次要鈕
    # 「資料來源」若再用同一個 id，Dash 只追蹤其中一顆，按主按鈕沒有反應（瀏覽器實測）。同一頁的按鈕 id 不得重複。
    def walk(c):
        yield c
        ch = getattr(c, "children", None)
        for x in ch if isinstance(ch, (list, tuple)) else [] if ch is None or isinstance(ch, (str, int, float)) else [ch]:
            yield from walk(x)
    ids = [json.dumps(c.id, sort_keys=True) for c in walk(tree) if type(c).__name__ == "Button"]
    assert json.dumps({"pid": line.p["id"], "type": "ui-line"}, sort_keys=True) in ids
    assert len(ids) == len(set(ids)), ids


# ---------------------------------------------------------------- 證據的 data_until、補評歷史資料、已結束期間不重寫

def test_stream_evidence_carries_data_until_of_rows_read_and_after_close_counts_only_later_data(tmp_path, monkeypatch):
    """主代理裁定（data_until）WHY：stream 的每筆證據都帶「這次實際讀到的資料」＝游標（已讀到的列，含尾端湊不滿一段的
    列）與它的時間；關案後只有關案之後才讀到的超標段才算紅框——缺了會退回舊基準，關案當下已看過的段也被算成新證據。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 65), drift=range(30, 65)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    ev = it["evidence"][-1]
    assert ev["data_until_row"] == 65 and ev["data_until_ts"].startswith("2026-10-07T17:04")
    env.inc.close(it["id"], note="已處理", by="乙", expected_status_rev=it["status_rev"])
    _run(env)  # 同樣的資料再跑一輪：沒有新證據，不能出紅框
    assert not (env.inc.list()[0].get("after_close") or {}).get("count")
    _write(line.folder, _csv(range(0, 90), drift=range(30, 90)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["status"] == "closed" and it["after_close"]["count"] >= 2


def test_qm2_backlog_found_at_first_takeover_is_backfill_but_later_live_cases_are_not(tmp_path, monkeypatch):
    """Q-M2 WHY（使用者裁決；主代理裁定「補評依第一次接手讀到的資料範圍」）：第一次接手時資料流裡已經有的資料一次補評，
    開出的待辦標「補評歷史資料」；之後即時收到的資料開的案不是補評（否則每件即時告警都被標成舊資料）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), drift=range(20, 40)))
    assert _run(env).exit_code == 0
    _write(line.folder, _csv(range(0, 120), drift=list(range(20, 40)) + list(range(90, 120))))
    assert _run(env).exit_code == 0
    old, new = sorted(env.inc.list(), key=lambda it: it["episode"]["start_ts"])
    assert old["backfill"] is True and new["backfill"] is False


def test_an_ended_period_is_not_rewritten_every_round(tmp_path, monkeypatch):
    """§7.2 WHY（證據內容須是確定性的）：已解除的異常之後不會再有新證據；資料流每輪長大時不能因為「已讀到的資料」變了就
    改寫回看範圍內每一件舊待辦——事件檔要一個位元組都不變。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 80), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    raw = Path(env.incidents).read_bytes()
    _write(line.folder, _csv(range(0, 120), drift=range(20, 50)))
    rep = _run(env)
    assert rep.exit_code == 0 and rep.lines[line.key]["merged"] == 0
    assert Path(env.incidents).read_bytes() == raw


# ---------------------------------------------------------------- T3：自家資料線從建模到自動監控

def test_t3_own_data_line_activated_as_unverified_and_bound_is_scored_by_the_monitor(own, monkeypatch):
    """P1-7／T3（使用者裁決 Q-M1 (b)）WHY：用自家檔案資料建模、以「效能未驗證」啟用、綁同一種匯出檔的資料夾之後，自動
    監控要真的評收進來的新資料並開待辦（每件標「效能未驗證」）；契約核對用模型記下的單位與取樣間隔（同一份資料版本的欄位
    對應），不能把自家資料的線卡在「只收資料」，也不能回播建模資料冒充即時評分。"""
    from health_index.deploy import ingest
    from test_workspace_datasets import _AT as AT, _build, _line_with_gap
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    demo.activate_model_for_process(own["reg"], str(own["md"]), own["ws"], r["model"]["id"], by="李主任", at=AT,
                                    note="先上線，每週對照品質報表", acknowledge_unverified=True)
    defaults = ingest.snapshot_defaults(own["ws"], own["name"])
    folder = own["md"].parent / "share"
    folder.mkdir()
    cat = SourceCatalog(own["ws"])
    spec = cat.save_spec({"kind": "file", "title": "A 線匯出檔",
                          "connection": {"folder": str(folder), "pattern": "L1*.csv", "parse": defaults["parse"],
                                         "settle_seconds": 0}, "mapping": defaults["mapping"]}, by="王小明", reason="測試")
    model = AssetStore(own["reg"]).current_model(p["id"])
    cat.bind_line(own["reg"], p["id"], spec["id"], machine=defaults["machine"], start_after=defaults["start_after"],
                  contract=ingest.contract_for(model, defaults["mapping"]), by="王小明", reason="開始自動監控")
    rng = np.random.default_rng(3)
    z = rng.normal(size=(80, 2))
    v = np.c_[10 + z[:, 0], 50 + 0.97 * z[:, 0] + 0.25 * z[:, 1], 3 + z[:, 1]]
    v[40:, 1] += 6.0  # 後 40 小時 TEMP 偏高
    t = pd.Timestamp(defaults["start_after"]).tz_convert("Asia/Taipei").tz_localize(None) + \
        pd.to_timedelta(np.arange(1, 81), unit="h")
    frame = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"), "FEED": v[:, 0], "TEMP": v[:, 1], "PRES": v[:, 2],
                          "產品": "A", "機台": "L1", "模式": "steady", "批次": "C2"})
    (folder / "L1.csv").write_bytes(frame.to_csv(index=False).encode("utf-8"))
    monkeypatch.setattr(demo, "score_timeline", lambda *a, **k: pytest.fail("綁了來源的線不回播建模資料"))
    rep = monitor.run_once(str(own["md"]), str(own["ws"]))
    key = monitor.line_key(policy.line_ref(p))
    assert rep.exit_code == 0 and rep.lines[key]["mode"] == "stream", rep.lines
    env = SimpleNamespace(data=str(own["ws"]))
    stored = _scores(env, _epochs(env, key)[-1]["id"])
    assert [s["status"] for s in stored if s["status"] != "not_applicable"][-1] == "alarm"
    items = IncidentStore(str(own["md"] / "incidents.json")).list()
    assert items and all(it["title_prefix"] == "效能未驗證" and it["source_mode"] == "stream" for it in items)


# ---------------------------------------------------------------- D2b：套用線綁來源時用工作區模型評新資料

def test_d2b_applied_line_with_a_source_scores_new_data_with_the_workspace_model(ready, monkeypatch):
    """D2b WHY（使用者裁決 Q-M1 (b)、stopgap §8.1-4）：資料管理套用的線綁了即時來源 → 用工作區模型評新資料，停機門檻用
    這條線**目前**的設定；開出的待辦標「效能未驗證」。依檢查報告開的待辦（D6）照舊。"""
    from test_replay_workspace import apply, preview
    w, v, root, _inputs, _c = ready
    r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
    apply(w, preview(w, r, root), root)
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(w.root))
    folder = root / "share"
    folder.mkdir()
    cat = SourceCatalog(w.root)
    mapping = {"timestamp": "time", "features": ["p", "t", "f"], "units": {c: "unitless" for c in "ptf"},
               "timezone": "UTC", "sample_seconds": 60, "machine": "M1", "product": "A", "mode": "steady"}
    spec = cat.save_spec({"kind": "file", "title": "P 線匯出檔",
                          "connection": {"folder": str(folder), "pattern": "L1*.csv",
                                         "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                   "sheet": None}, "settle_seconds": 0},
                          "mapping": mapping}, by="王小明", reason="測試")
    cat.bind_line(root / "registry.json", "P", spec["id"], machine="M1", start_after=None,
                  contract={"x_columns": ["p", "t", "f"], "units": {c: "unitless" for c in "ptf"}, "sample_seconds": 60,
                            "timezone": "UTC"}, by="王小明", reason="開始自動監控")
    x = np.random.default_rng(5).normal(size=(120, 3))
    x[60:, 1] += 6.0
    frame = pd.DataFrame(x, columns=["p", "t", "f"])
    frame.insert(0, "time", pd.date_range("2026-10-01", periods=len(x), freq="min").strftime("%Y-%m-%d %H:%M"))
    (folder / "L1.csv").write_bytes(frame.to_csv(index=False).encode())
    rep = monitor.run_once(str(root), str(w.root))  # 牆鐘＝現在（首頁才不會把剛跑完的結果判成過期）
    assert rep.exit_code == 0, rep.lines
    key = monitor.line_key(policy.line_ref(AssetStore(str(root / "registry.json")).get_process("P")))
    eps = _epochs(SimpleNamespace(data=str(w.root)), key)
    stream = [e for e in eps if e["mode"] == "stream"]
    assert stream and stream[-1]["model"]["kind"] == "workspace"
    assert stream[-1]["settings"]["stop_gap_minutes"] == policy.resolve(w.root, "stop_gap_minutes", None)["value"]
    items = IncidentStore(str(root / "incidents.json")).list()
    live = [it for it in items if it["source_mode"] == "stream"]
    assert live and all(it["title_prefix"] == "效能未驗證" for it in live)
    # 三處一致（C1）：首頁燈號、產線明細的即時評分、證據頁都讀同一份已存分數；首頁標示不是「離線回播」
    from frontend import demo_app as ui, fleet
    reg, inc = str(root / "registry.json"), str(root / "incidents.json")
    ov = demo.assets_overview(reg, str(root), incidents_path=inc, workspace_dir=str(w.root))
    a = next(x for x in ov["assets"] if x["process_id"] == "P")
    stored = [s for s in _scores(SimpleNamespace(data=str(w.root)), stream[-1]["id"]) if s["status"] != "not_applicable"]
    assert a["stream"] and a["status"] == "alarm" and a["health"] == round(stored[-1]["health_index"], 3)
    assert "效能未驗證" in a["version_label"] and "離線回播" not in a["version_label"]
    detail = fleet.line_detail_data(reg, str(root), inc, "P", workspace_dir=str(w.root))
    assert [p["start"] for p in detail["realtime"]["points"]] == [s["start"] for s in stored]
    assert "即時資料評分" in str(fleet.detail_panel(detail))
    for k, v in (("_MODELS_DIR", str(root)), ("_REGISTRY", reg), ("_INCIDENTS", inc), ("_DATA_DIR", str(w.root))):
        monkeypatch.setattr(ui, k, v)
    status, _fig, _ymap, pts = ui._run("results", {"process_id": "P", "offline_binding": True}, "fixture", 20)
    assert "即時資料流" in str(status) and [p["start"] for p in pts] == [s["start"] for s in stored]
    worst = next(p for p in pts if p["persisted_alarm"])
    click = {"points": [{"x": worst["ts_local"], "customdata": [worst["start"], worst["end"] - worst["start"]]}]}
    card = str(ui._detail(click, "engineer", {"process_id": "P", "offline_binding": True}, "fixture", 20, pts))
    assert "詳細指標載入失敗" not in card and "請使用固定驗證證據" not in card


# ---------------------------------------------------------------- 批次 6 第 2 輪（驗證者回報）：已評的不重評、證據範圍、下鑽

def _chain_starts(env, line):
    """整條資料流鏈各 epoch 已存的 (資料流, 列號)：同一窗只能被存一次。"""
    out = []
    for e in _epochs(env, line.key):
        out += [(s["stream_id"], s["start"]) for s in _scores(env, e["id"])]
    return out


def test_a_blocked_new_epoch_then_fixed_does_not_score_the_same_windows_again(tmp_path, monkeypatch):
    """§6.4「已評的不重評」、M1、C1 WHY（第 2 輪兩位驗證者都重現）：改門檻後新 epoch 第一輪就被擋下（門檻不大於取樣間隔），
    它的游標停在「重算起點」（游標往前 k−1 窗）；再改回來時新 epoch 不能把那個重算起點當成已評到的位置——否則已評過、已存
    過的窗被另一個 epoch 再存一次：產線明細與證據頁多出重複的段、待辦的超標段數被重複計算。整條鏈必須與一次回播逐窗相同。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 70), drift=range(60, 70)))
    assert _run(env).exit_code == 0
    _set_gap(env, line, 1)  # 誤設：門檻不大於取樣間隔 → 這一輪不評分
    _write(line.folder, _csv(range(0, 100), drift=range(60, 100)))
    _run(env)
    assert _body(env, line.key)["light"]["state"] == "stop_gap_conflict"
    _set_gap(env, line, 30)  # 改回來
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert [e["start_row"] for e in eps] == [0, 70, 70]
    starts = _chain_starts(env, line)
    assert len(starts) == len(set(starts)), "同一窗被兩個 epoch 各存一次"
    stored = [s for e in eps for s in _scores(env, e["id"])]
    got, want = _same_windows(stored, _replay(env, line))
    assert got == want
    [it] = env.inc.list()
    assert it["episode"]["n_alarm_windows"] == 4  # 60、70、80、90 各一次，不重複


def test_close_during_a_backlog_then_the_backlog_still_shows_the_alarm_after_close(tmp_path, monkeypatch):
    """主代理裁定（stream 的 data_until＝游標＝已讀到的列）WHY：第一次接手有積壓、每輪只評幾段時，證據的「已讀到」只能到
    這一輪真的評到的位置；寫成資料流總列數，有人在積壓還沒評完時關案，之後幾輪才評到的持續超標全被當成「關案前看過」——
    紅框永遠不出現（漏報）。積壓評完（尾端湊不滿一段）時才含尾端的列（原裁定）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 125), drift=range(30, 125)))
    monitor.run_once(env.models, env.data, max_windows_per_line=5)
    [it] = env.inc.list()
    ev = it["evidence"][-1]
    assert ev["data_until_row"] == 50 and ev["data_until_ts"].startswith("2026-10-07T16:49")
    assert _body(env, line.key)["backlog_windows"] == 7
    env.inc.close(it["id"], note="已處理", by="乙", expected_status_rev=it["status_rev"])
    for _ in range(3):
        monitor.run_once(env.models, env.data, max_windows_per_line=5)
    [it] = env.inc.list()
    assert it["status"] == "closed" and it["after_close"]["count"] == 7
    assert _body(env, line.key)["backlog_windows"] == 0
    assert it["evidence"][-1]["data_until_row"] == 125  # 積壓評完：含尾端湊不滿一段的 5 列


def _rebound(env, line, monkeypatch):
    """E3 情境：舊資料流 60 列（30 起偏移）後改資料夾，新資料流從第 0 列起 90 列（接在舊資料之後、全偏移）——兩條資料流
    的列號重疊。"""
    from frontend import demo_app as ui
    _write(line.folder, _csv(range(0, 60), drift=range(30, 60)))
    assert _run(env).exit_code == 0
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    spec2 = _spec(env, folder2, "A 線新匯出檔")
    nb = SourceCatalog(env.data).bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None,
                                           contract=CONTRACT, by="王小明", reason="改資料夾",
                                           expected_revision=line.binding["revision"])
    _write(folder2, _csv(range(60, 150), drift=range(60, 150)))
    assert _run(env).exit_code == 0
    for k, v in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                 ("_DATA_DIR", env.data)):
        monkeypatch.setattr(ui, k, v)
    m = AssetStore(env.reg).current_model(line.p["id"])
    bundle = {"bundle_path": str(Path(env.models) / m["path"]), "dataset": "synthetic", "process_id": line.p["id"],
              "display_name": "A 線", "model_id": m["id"]}
    return ui, nb, bundle


def test_c1_drilldown_on_an_older_stream_uses_that_stream_even_with_plotly_click_format(tmp_path, monkeypatch):
    """C1 下鑽一致性 WHY（第 2 輪驗證者在瀏覽器實測）：改資料夾後新資料流列號從 0 重來，同一條鏈有兩個點列號相同；
    Plotly 點擊送回的 x 是「2026-10-08 00:10」（空白分隔），不是存檔的「2026-10-08T00:10」。點舊資料流的窗必須用舊資料流
    的資料下鑽（customdata 帶資料流；沒帶時用解析後的時間比對）——否則畫面顯示的是新資料流同列號那一段的 X 與主因。"""
    from health_index.deploy.workspace_datasets import stream_dataset_name
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    ui, nb, bundle = _rebound(env, line, monkeypatch)
    _status, fig, _y, pts = ui._run("results", bundle, "synthetic", W)
    i = next(j for j, p in enumerate(pts) if p["stream_id"] == line.binding["stream_id"] and p["start"] == 40)
    assert any(p["stream_id"] == nb["stream_id"] and p["start"] == 40 for p in pts)  # 列號真的重疊
    x_plotly = pts[i]["ts_local"].replace("T", " ")
    want = stream_dataset_name(line.binding["stream_id"])
    seen = []
    real = demo.window_detail

    def spy(path, name, *a, **k):
        seen.append(name)
        return real(path, name, *a, **k)
    monkeypatch.setattr(demo, "window_detail", spy)
    for trace in fig.data[:2]:  # 健康指標、可信度兩條曲線都可點
        card = str(ui._detail({"points": [{"x": x_plotly, "customdata": list(trace.customdata[i])}]}, "engineer",
                              bundle, "synthetic", W, pts))
        assert "詳細指標載入失敗" not in card and seen[-1] == want
    alarm = next(t for t in fig.data if t.name == "告警")
    j = [k for k, p in enumerate(pts) if p["persisted_alarm"]].index(i)
    ui._detail({"points": [{"x": x_plotly, "customdata": list(alarm.customdata[j])}]}, "engineer", bundle, "synthetic",
               W, pts)
    assert seen[-1] == want
    # 只帶 [start, win] 的點擊：用解析後的時間比對，不能退回最後一個同列號的點
    assert ui._live_point(pts, 40, 50, x_plotly)["stream_id"] == line.binding["stream_id"]
    # customdata 帶的資料流是主鍵：x 的格式再怎麼變（或沒有），都不能點到另一條資料流
    assert ui._live_point(pts, 40, 50, None, line.binding["stream_id"])["stream_id"] == line.binding["stream_id"]
    assert ui._live_point(pts, 40, 50, None) is None  # 分不出來就不猜（_detail 明講，不退回建模資料）
    assert "不猜" in str(ui._detail({"points": [{"x": None, "customdata": [40, 10]}]}, "engineer", bundle, "synthetic",
                                    W, pts))


def test_p0_8_rebinding_across_a_stop_restarts_the_carried_count(tmp_path, monkeypatch):
    """P0-8 WHY（主代理裁定、§6.3 carry）：改資料夾接續資料流時，若新資料流第一列與舊資料流最後一列之間停機 ≥ 門檻，
    承接的連續計數必須歸零——新資料流第一窗只能是「待確認」（計數 1、新段）；沿用前段計數會讓停機回來的第一窗直接變成
    持續告警（P0-8 要擋的就是這個）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), drift=range(30, 60)))
    assert _run(env).exit_code == 0
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    spec2 = _spec(env, folder2, "A 線新匯出檔")
    SourceCatalog(env.data).bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None,
                                      contract=CONTRACT, by="王小明", reason="改資料夾",
                                      expected_revision=line.binding["revision"])
    _write(folder2, _csv(list(range(0, 60)) + list(range(120, 160)), drift=list(range(30, 60)) + list(range(120, 160))))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert eps[-1]["reason"] == "stream_changed"
    first_new = _scores(env, eps[-1]["id"])[0]
    assert (first_new["status"], first_new["consecutive"], first_new["new_segment"]) == ("pending", 1, True)


def test_ended_and_closed_case_is_not_rewritten_when_settings_or_model_change(tmp_path, monkeypatch):
    """「已結束期間不重寫」、證據來源標示 WHY（第 2 輪驗證者重現）：同一條資料流每換一次 epoch（改門檻、換模型），新 epoch
    不能把整條鏈早已結束（甚至已關案）的舊期間再併一次——否則每換一次設定就多一筆證據（停機門檻寫成新值，但那段其實是
    舊設定評的）、多一筆 system_merge 歷程，線狀態寫「併入 N 件」。事件檔要一個位元組都不變。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 80), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] == "cleared"
    env.inc.close(it["id"], note="已處理", by="乙", expected_status_rev=it["status_rev"])
    raw = Path(env.incidents).read_bytes()
    changes = (lambda: _set_gap(env, line, 120), lambda: _new_version(env, line, "a_v3.joblib"),
               lambda: _set_gap(env, line, 30))
    for i, change in enumerate(changes):
        change()
        _write(line.folder, _csv(range(0, 90 + 10 * i), drift=range(20, 50)))
        for _ in range(2):  # 新 epoch 的第一輪（完整同步）與之後的回看同步都不能改寫
            rep = _run(env)
            assert rep.exit_code == 0 and rep.lines[line.key]["merged"] == 0, rep.lines[line.key]
            assert Path(env.incidents).read_bytes() == raw
    assert len(_epochs(env, line.key)) == 4


def test_an_ended_case_missing_from_a_restored_incident_file_is_restored_after_a_settings_change(tmp_path, monkeypatch):
    """D-19 WHY（冪等、不靠快取）：上一題略過已結束期間只能因為「事件檔裡已有這件」；事件檔被還原成較舊的版本、少了它時，
    換設定後的下一輪仍要把它補回（一件、不重複）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 80), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    Path(env.incidents).write_text("[]", encoding="utf-8")  # 還原成還沒有這件的版本
    _set_gap(env, line, 120)
    _write(line.folder, _csv(range(0, 90), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [back] = env.inc.list()
    assert back["episode"]["start_ts"] == it["episode"]["start_ts"]


def test_a_case_that_ends_only_under_the_new_settings_is_still_updated(tmp_path, monkeypatch):
    """上一題的反面 WHY：只有「之前的 epoch 已寫好最終樣子」的已結束期間才能略過。持續異常在舊設定下還沒結束（中間夾一段
    無法判讀），改門檻後才因停機而結束——結束它的是新 epoch 的段，這件待辦必須改成已結束（換段），不能因為它的最後超標
    早於舊 epoch 已讀到的資料就被略過。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), drift=range(30, 60), bad={55: "Bad Input"}))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] is None and it["episode"]["interrupted_windows"] == 1
    _set_gap(env, line, 120)
    _write(line.folder, _csv(list(range(0, 60)) + list(range(300, 340)), drift=range(30, 60), bad={55: "Bad Input"}))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] == "segment_end"


def test_a_restored_in_progress_version_of_an_ended_case_is_brought_up_to_date_after_a_settings_change(tmp_path,
                                                                                                      monkeypatch):
    """D-19 WHY（冪等、不靠快取；第 2 輪程式審查重現）：略過已結束期間的條件不能只是「事件檔裡有一件時段重疊的待辦」，
    還要那一件已經寫成結束的樣子。維護時先停監控、把事件檔還原成「這件還在進行中」的舊版本、順手改門檻再啟動：新 epoch
    承接了已同步標記，之後每一輪都會承接；若只看有沒有重疊，這件待辦會永遠停在「進行中」、不再改成已解除。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 40), drift=range(20, 40)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] is None
    stale = Path(env.incidents).read_bytes()
    _write(line.folder, _csv(range(0, 80), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [done] = env.inc.list()
    assert done["episode"]["end_reason"] == "cleared"
    Path(env.incidents).write_bytes(stale)  # 從備份還原成這件還在進行中的版本
    _set_gap(env, line, 120)
    _write(line.folder, _csv(range(0, 90), drift=range(20, 50)))
    for _ in range(2):
        assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["id"] == done["id"]
    assert (it["episode"]["end_reason"], it["episode"]["last_seen_ts"]) == ("cleared", done["episode"]["last_seen_ts"])


def test_synced_mark_is_the_cursor_so_a_case_ending_inside_the_backlog_is_still_closed_out(tmp_path, monkeypatch):
    """已同步標記取游標（已讀到的列）WHY（第 2 輪程式審查變異 synced_newest 存活）：有積壓、每輪只評幾段時，若標記取資料流
    最新一列，換設定後結束這件的那一段其實還在積壓裡、沒被任何 epoch 寫過，卻會被當成「之前已寫好」而略過，這件待辦
    永遠不會改成已解除。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 125), drift=range(30, 60)))
    monitor.run_once(env.models, env.data, max_windows_per_line=5)
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] is None
    _set_gap(env, line, 120)
    for _ in range(3):
        monitor.run_once(env.models, env.data, max_windows_per_line=5)
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] == "cleared", it["episode"]
    starts = [(s["stream_id"], s["start"]) for e in _epochs(env, line.key) for s in _scores(env, e["id"])]
    assert len(starts) == len(set(starts))


def test_rebinding_to_another_folder_does_not_rewrite_an_ended_and_closed_case(tmp_path, monkeypatch):
    """接續的資料流也要承接已同步標記 WHY（第 2 輪程式審查變異 no_inherit 存活）：改資料夾（D-7，新資料流接續舊的）後，
    舊資料流上早已解除並關案的待辦不能再被併一次——否則多一筆證據與 system_merge 歷程，正是「已結束期間不重寫」在另一條
    路徑上重現。事件檔要一個位元組都不變。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 80), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] == "cleared"
    env.inc.close(it["id"], note="已處理", by="乙", expected_status_rev=it["status_rev"])
    raw = Path(env.incidents).read_bytes()
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    spec2 = _spec(env, folder2, "A 線新匯出檔")
    SourceCatalog(env.data).bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None,
                                      contract=CONTRACT, by="王小明", reason="改資料夾",
                                      expected_revision=line.binding["revision"])
    _write(folder2, _csv(range(80, 120)))
    for _ in range(2):
        rep = _run(env)
        assert rep.exit_code == 0 and rep.lines[line.key]["merged"] == 0, rep.lines[line.key]
    assert _epochs(env, line.key)[-1]["reason"] == "stream_changed"
    assert Path(env.incidents).read_bytes() == raw


def test_a_case_ended_by_a_stop_and_closed_is_not_rewritten_when_settings_or_model_change(tmp_path, monkeypatch):
    """「已結束期間不重寫」的換段版 WHY（第 2 輪行為驗證變異 segend 存活）：因停機而結束（segment_end，不是解除）並已關案的
    待辦，改門檻（新門檻下那次停機甚至不再算換段）或換模型後，也不能多一筆證據與 system_merge 歷程；只測已解除的案會讓
    換段這一支沒有保護。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    # 偏移 20–49，第 50 列之後停機 60 分鐘（≥ 30）再回來：期間因換段結束，不是解除
    _write(line.folder, _csv(list(range(0, 50)) + list(range(110, 150)), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] == "segment_end", it["episode"]
    env.inc.close(it["id"], note="已處理", by="乙", expected_status_rev=it["status_rev"])
    raw = Path(env.incidents).read_bytes()
    for i, change in enumerate((lambda: _set_gap(env, line, 120), lambda: _new_version(env, line, "a_v3.joblib"))):
        change()
        _write(line.folder, _csv(list(range(0, 50)) + list(range(110, 160 + 10 * i)), drift=range(20, 50)))
        for _ in range(2):
            rep = _run(env)
            assert rep.exit_code == 0 and rep.lines[line.key]["merged"] == 0, rep.lines[line.key]
            assert Path(env.incidents).read_bytes() == raw


def test_a_period_inside_the_backlog_is_written_even_when_an_ended_case_from_earlier_scoring_overlaps_it(tmp_path,
                                                                                                         monkeypatch):
    """已同步標記取游標 WHY（第 3 輪：略過條件改成「重疊的待辦都已結束」之後，上面那題不再能分辨游標與最新一列，另補
    這題）：同一段資料要不要寫進待辦，不能取決於換設定的時間點。積壓還沒評到的期間沒有任何 epoch 寫過；事件檔裡若已有
    一件與它重疊、已結束的待辦（例如這條線改成資料流評分以前、別的評分方式寫的），標記取資料流最新一列會讓換設定後的
    新 epoch 把它當成「之前已寫好」而略過，資料流的證據永遠不併入；取游標（已讀到的列）就照常併入。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 125), drift=range(30, 60)))
    monitor.run_once(env.models, env.data, max_windows_per_line=2)  # 只評到第 20 列，偏移那段還在積壓裡
    assert env.inc.list() == []
    ep = {"start_ts": _local(30), "start_row": 30, "confirmed_ts": _local(49), "confirmed_row": 50,
          "last_seen_ts": _local(59), "last_seen_row": 60, "cleared_ts": _local(79), "cleared_row": 80,
          "end_reason": "cleared", "signal": "cleared", "interrupted_windows": 0, "n_alarm_windows": 3,
          "worst": {"start": 40, "end": 50, "start_ts": _local(40)}}
    _rec, outcome = env.inc.upsert_episode(
        line=policy.line_ref(line.p), kind="process", episode=ep, severity="alarm", health=0.2, confidence=0.9,
        evidence={"key": "static|earlier", "source_mode": "static", "data_until_ts": _local(124)},
        top_cause="TI101", top_contributors=[], direction=None, n_layers_consistent=2, data_product="A",
        source_mode="static", model_version="a_v1.joblib")
    assert outcome == "created"
    _set_gap(env, line, 120)
    for _ in range(4):
        monitor.run_once(env.models, env.data, max_windows_per_line=5)
    [it] = env.inc.list()
    assert [e["source_mode"] for e in it["evidence"]] == ["static", "stream"]


def test_restored_version_without_the_stream_evidence_gets_it_back_after_a_settings_change(tmp_path, monkeypatch):
    """D-19 WHY（第 3 輪程式審查重現，主代理修正）：事件檔裡已有一件時段重疊、已結束、由別的評分方式寫的待辦（例如綁來源
    時資料夾涵蓋以前用 static 評過的時段），資料流的證據併進去之後，事件檔被還原成「資料流證據還沒併入」的版本，接著又
    改門檻——若略過條件只看「重疊的待辦都已結束」，資料流的證據永遠補不回來，期間範圍也停在舊值。要求至少一件重疊的
    待辦已有這條資料流鏈的證據，才算之前已寫好。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 125), drift=range(30, 60)))
    ep = {"start_ts": _local(30), "start_row": 30, "confirmed_ts": _local(49), "confirmed_row": 50,
          "last_seen_ts": _local(39), "last_seen_row": 40, "cleared_ts": _local(45), "cleared_row": 46,
          "end_reason": "cleared", "signal": "cleared", "interrupted_windows": 0, "n_alarm_windows": 1,
          "worst": {"start": 30, "end": 40, "start_ts": _local(30)}}
    _rec, outcome = env.inc.upsert_episode(
        line=policy.line_ref(line.p), kind="process", episode=ep, severity="alarm", health=0.2, confidence=0.9,
        evidence={"key": "static|earlier", "source_mode": "static", "data_until_ts": _local(124)},
        top_cause="TI101", top_contributors=[], direction=None, n_layers_consistent=2, data_product="A",
        source_mode="static", model_version="a_v1.joblib")
    assert outcome == "created"
    static_only = Path(env.incidents).read_bytes()
    assert _run(env).exit_code == 0
    [merged] = env.inc.list()
    assert [e["source_mode"] for e in merged["evidence"]] == ["static", "stream"]
    Path(env.incidents).write_bytes(static_only)  # 還原成資料流證據還沒併入的版本
    _set_gap(env, line, 120)
    _write(line.folder, _csv(range(0, 135), drift=range(30, 60)))
    for _ in range(2):
        assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert [e["source_mode"] for e in it["evidence"]] == ["static", "stream"], it["evidence"]
    assert it["episode"]["last_seen_ts"] == merged["episode"]["last_seen_ts"]


def test_a_case_cleared_in_the_last_window_read_is_not_rewritten_when_settings_change(tmp_path, monkeypatch):
    """邊界 WHY（第 3 輪行為複驗，變異 ended_lt_synced 存活）：解除這件的那一段剛好是上一輪讀到的最後一個完整窗（尾端沒有
    湊不滿一窗的列）時，解除時間＝已同步標記；判斷「之前已寫好」必須用 <=。用 < 時，已解除並關案的待辦一換門檻或模型
    就被再併一次（多一筆證據與 system_merge 歷程）——與「已結束期間不重寫」同一個症狀，只是落在邊界上，而且很容易遇到。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), drift=range(20, 50)))
    assert _run(env).exit_code == 0
    [it] = env.inc.list()
    assert it["episode"]["end_reason"] == "cleared"
    assert it["episode"]["cleared_ts"] == it["evidence"][-1]["data_until_ts"]  # 前置：解除段就是讀到的最後一段
    env.inc.close(it["id"], note="已處理", by="乙", expected_status_rev=it["status_rev"])
    raw = Path(env.incidents).read_bytes()
    for change in (lambda: _set_gap(env, line, 120), lambda: _new_version(env, line, "a_v3.joblib")):
        change()
        for _ in range(2):
            rep = _run(env)
            assert rep.exit_code == 0 and rep.lines[line.key]["merged"] == 0, rep.lines[line.key]
            assert Path(env.incidents).read_bytes() == raw


# ---------------------------------------------------------------- 畫面流程 F0：資料流待辦的證據面板

def test_i4_stream_case_evidence_shows_what_was_saved_and_never_recomputes_on_the_registered_dataset(tmp_path,
                                                                                                    monkeypatch):
    """T-I4 WHY（Rule 12、監控批次 6 三處一致；畫面流程定稿 §8.1）：資料流待辦的列號是**資料流本身**的列號；待辦頁的
    「查看異常證據」原本拿這條線登錄的資料集（建模資料）的同樣列號重算，指到別的資料、給出另一組主因與分數。證據面板
    要顯示開案時保存的主因、一起偏的參數、偏高偏低（自動監控評這一段時用資料流本身算好的），寫明不重算；重算的路
    （``demo.window_detail``、``registry.build``）一被走到就失敗。品質種類同樣不重算，照實說沒有保存逐段品質數字。"""
    import json as _json

    from frontend import demo_app as ui, workbench as wb
    from health_index.adapters import registry
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    it = _sustained(env, line)
    ev = it["evidence"][-1]
    assert it["source_mode"] == "stream" and ev["source_mode"] == "stream"  # 前置：真的是資料流開的案
    assert it["top_cause"] and len(it["top_contributors"]) == 2 and it["direction"]["text"]
    for k, v in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                 ("_DATA_DIR", env.data)):
        monkeypatch.setattr(ui, k, v)

    def recompute(*_a, **_k):
        raise AssertionError("資料流待辦的證據不得拿登錄資料集重算")
    monkeypatch.setattr(demo, "window_detail", recompute)
    monkeypatch.setattr(registry, "build", recompute)
    out = str(ui._event_evidence_view(it["id"]))
    assert "無法載入異常證據" not in out and "資料流待辦的證據不得" not in out, out
    assert "這件是即時資料流的待辦：顯示開案時保存的證據，不重算" in out
    assert f"主因參數：{it['top_cause']}" in out
    # 一起偏的參數＝待辦存的那一份、照存的順序（不是另一次計算）。L3（T-I8）起表格只寫「在前 5 名中的占比」、不寫原始分數
    # （沒有正規化，現場看不懂）——所以改核對名稱的順序與占比，原本比對 Td(分數) 的寫法換掉；意圖（顯示存的那一份）不變。
    shown = [out.index(f"Td('{name}'), Td('{'—' if p is None else f'{p:.0f}%'}')")
             for name, p in wb.contributor_shares(it["top_contributors"])]
    assert len(shown) == len(it["top_contributors"]) and shown == sorted(shown)
    # 偏高偏低：L3 起由主因卡寫「偏多少」（待辦存的同一筆 direction，不重算）；原本的「偏高偏低：<存的那句>」一行改成主因卡
    assert wb.direction_detail(it["direction"], wb.incident_unit(it)) in out
    assert f"st-{line.binding['stream_id']}" in out and ev["model_label"] in out
    # 品質種類（資料流也可能開）：同樣不重算；待辦沒有保存逐段的品質數字就照實說，不拿別的資料補
    rows = _json.loads(Path(env.incidents).read_text(encoding="utf-8"))
    rec = rows[0]
    rec.update(kind="quality", top_cause=demo.QUALITY_CAUSE_LEVEL, top_contributors=[], direction=None)
    for e in rec["evidence"]:
        e.update(top_cause=demo.QUALITY_CAUSE_LEVEL, top_contributors=[], direction=None)
    Path(env.incidents).write_text(_json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    out = str(ui._event_evidence_view(it["id"]))
    assert "這件是即時資料流的待辦：顯示開案時保存的證據，不重算" in out and demo.QUALITY_CAUSE_LEVEL in out
    assert "沒有保存逐段的品質數字" in out and "無法載入異常證據" not in out


def _evidence_panel(env, monkeypatch):
    from frontend import demo_app as ui
    for k, v in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                 ("_DATA_DIR", env.data)):
        monkeypatch.setattr(ui, k, v)
    [it] = env.inc.list()
    return ui, it, str(ui._event_evidence_view(it["id"]))


def test_i4_stream_evidence_names_the_model_that_scored_the_worst_window_not_the_last_epoch(tmp_path, monkeypatch):
    """T-I4（驗證者第 1 輪 E1）WHY（Rule 12）：持續告警中換模型，v1、v2 兩個 epoch 的證據最嚴重窗都是第 30–40 列；
    待辦的主因、一起偏的參數是 v1 評這一段時存的（待辦的 model_version＝v1）。面板寫的「模型」必須是 v1——取「最後一筆
    同列號的證據」會寫成 v2，把出處指到另一個模型。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _sustained(env, line)
    _new_version(env, line, "a_v3.joblib")
    _write(line.folder, _csv(range(0, 90), drift=range(30, 90)))
    assert _run(env).exit_code == 0
    ui, it, out = _evidence_panel(env, monkeypatch)
    labels = {e["model_label"]: e for e in it["evidence"] if e["worst"]["start"] == it["window"][0]}
    assert set(labels) == {"v1", "v2"} and it["model_version"] == labels["v1"]["model_version"]  # 前置：兩版同一窗
    assert ui._worst_evidence(it)["model_label"] == "v2"  # 前置：舊挑法（最後一筆）會挑到 v2
    assert "模型 v1" in out and "模型 v2" not in out, out
    assert f"資料流 st-{line.binding['stream_id']}）" in out
    # 讀不到資料流、無法核對列號時：只有一條資料流就照寫，但標明沒核對（不假裝核對過）
    monkeypatch.setattr(ui._wsd, "stream_rows", lambda *_a, **_k: (_ for _ in ()).throw(
        ui._wsd.WorkspaceDataUnavailable("找不到", name="x", data_dir=env.data)))
    out = str(ui._event_evidence_view(it["id"]))
    assert f"資料流 st-{line.binding['stream_id']}，讀不到這條資料流、未能核對列號）" in out, out


def test_i4_stream_evidence_after_rebinding_names_the_stream_that_holds_the_worst_window(tmp_path, monkeypatch):
    """T-I4（驗證者第 1 輪改資料夾）WHY（Rule 12、本批「不得指到別的資料」）：改資料夾後同一件待辦有舊、新兩條資料流的
    證據，最嚴重窗都記成第 30–40 列、資料時間 00:30；那一段在**舊**資料流（新資料流從 01:00 才開始，它的第 30 列是
    01:30）。面板寫的資料流與資料來源必須是舊的——工程師照名稱去新資料夾找 00:30 會找不到；之後的參數趨勢（L3）也會
    用這個資料流讀列，寫錯就重演「拿錯資料」。用資料流本身的列核對時間；核對不了、又有兩條以上可能時寫「無法確定」，
    不猜。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _ui, nb, _bundle = _rebound(env, line, monkeypatch)
    ui, it, out = _evidence_panel(env, monkeypatch)
    old, new = line.binding["stream_id"], nb["stream_id"]
    streams = {e["stream_id"] for e in it["evidence"] if e["worst"]["start"] == it["window"][0]}
    assert streams == {old, new} and ui._worst_evidence(it)["stream_id"] == new  # 前置：兩條同列號、舊挑法挑到新的
    assert f"資料流 st-{old}）" in out and f"st-{new}" not in out, out
    assert "資料來源「A 線匯出檔」" in out and "A 線新匯出檔" not in out
    # 兩條資料流都讀不到（無法核對）：不猜哪一條
    monkeypatch.setattr(ui._wsd, "stream_rows", lambda *_a, **_k: (_ for _ in ()).throw(
        ui._wsd.WorkspaceDataUnavailable("找不到", name="x", data_dir=env.data)))
    out = str(ui._event_evidence_view(it["id"]))
    assert f"st-{old}" not in out and f"st-{new}" not in out and "無法確定" in out, out
    assert "A 線匯出檔" not in out and "A 線新匯出檔" not in out
