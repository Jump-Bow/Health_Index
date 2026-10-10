"""停機門檻每條線分開設定（P1-0，使用者裁決 2026-10-08）WHY 測試（Rule 9）。

WHY：原本「停機門檻」整個系統只有一個值（預設 30 分鐘）。每小時一筆的產線在 30 分鐘門檻下每一筆都被當成停機、
整條線評不了分；要修就得改全系統，其他產線一起變。裁決：保留全系統預設，每條線可另外設定；沒設的線用全系統預設。
一條線的身分＝製程代號＋建立時間（與 P0-2 replay 的 _same 同一規則）：刪掉再建同名的線不得沿用舊設定。
所有「評某一條線」的地方都要用那條線的值；修改要有姓名、理由、稽核；檔案壞了要明講、不偷偷改用預設值。

設計：scratchpad/p1/stopgap/design_final.md（§7 測試清單 T1–T25）＋ addendum_main.md（使用者裁決與複核必改）。
"""
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import policy
from health_index.deploy.assets import AssetStore
from test_candidate_workspace import APPROVAL, case  # noqa: F401（pytest 夾具）
from test_replay_workspace import ready  # noqa: F401（pytest 夾具）

_AT = "2026-10-08T09:00:00+08:00"


def _registry(tmp_path, *names):
    """registry 裡建幾條線（display_name 'A line' → 代號 a-line），回傳 (路徑, {代號: 紀錄})。"""
    reg = str(tmp_path / "models" / "registry.json")
    store = AssetStore(reg)
    recs = {}
    for i, name in enumerate(names):
        p = store.create_process(display_name=name, dataset="synthetic", at=f"2026-10-0{i + 1}T09:00:00+08:00")
        recs[p["id"]] = p
    return reg, recs


def _ws(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    return ws


def _set_line(ws, rec, value, *, by="王小明", reason="每小時一筆"):
    state = policy.read(ws)
    return policy.update_line(ws, "stop_gap_minutes", policy.line_ref(rec), value, by=by, reason=reason,
                              expected_version=state["version"])


# ---------------------------------------------------------------- policy 層

def test_t1_one_line_setting_does_not_change_other_lines(tmp_path):
    """T1 WHY：裁決核心——設了 A 線不能影響 B 線；實作成「改一條就改全部」或「有任何分線設定就全部用它」都會紅。"""
    _, recs = _registry(tmp_path, "A line", "B line")
    ws = _ws(tmp_path)
    _set_line(ws, recs["a-line"], 120)
    state = policy.read(ws)
    a = policy.effective(state, "stop_gap_minutes", policy.line_ref(recs["a-line"]))
    b = policy.effective(state, "stop_gap_minutes", policy.line_ref(recs["b-line"]))
    assert (a["value"], a["source"]) == (120, "line") and a["updated_by"] == "王小明"
    assert (b["value"], b["source"]) == (30, "global")
    assert policy.resolve(ws, "stop_gap_minutes", policy.line_ref(recs["a-line"]))["value"] == 120
    assert policy.resolve(None, "stop_gap_minutes", policy.line_ref(recs["a-line"])) == dict(
        value=30, source="global", line=policy.line_ref(recs["a-line"]), updated_by=None, updated_at=None, reason=None)
    assert policy.effective(state, "stop_gap_minutes", None)["source"] == "global"


def test_t2_recreated_line_does_not_inherit_and_stale_is_listed(tmp_path):
    """T2 WHY：刪掉再建的同名線是另一條線，沿用舊設定會無聲改變新線的判斷（P0-4 同類問題）。
    代號剛好相同但建立時間不同（例如登錄被換掉）也一樣不採用，舊紀錄列為「沒有產線在使用」；新增產線要避開這些代號。"""
    from health_index.deploy import storage
    reg, recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    _set_line(ws, recs["a-line"], 240)
    store = AssetStore(reg)
    store.soft_delete_process("a-line", reason="停用", by="t", at=_AT)
    new = store.create_process(display_name="A line", dataset="synthetic", at="2026-10-09T09:00:00+08:00")
    assert new["id"] == "a-line-2"
    state = policy.read(ws)
    assert policy.effective(state, "stop_gap_minutes", policy.line_ref(new))["source"] == "global"
    imposter = {"id": "a-line", "created_at": "2026-10-09T10:00:00+08:00", "display_name": "A line"}
    assert policy.effective(state, "stop_gap_minutes", imposter)["source"] == "global"
    view = policy.line_overview(state, [imposter])  # 登錄被換掉：同代號、建立時間不同
    assert [s["id"] for s in view["stale"]] == ["a-line"] and "不會沿用" in view["stale"][0]["why"]
    deleted = policy.line_overview(state, store.list_processes(include_deleted=True))
    assert [s["id"] for s in deleted["stale"]] == ["a-line"] and "還原" in deleted["stale"][0]["why"]
    ctx = storage.StorageContext(str(tmp_path / "models"), str(ws), reg, str(tmp_path / "models" / "incidents.json"))
    assert "a-line" in storage.reserved_ids(ctx)


def test_t3_restored_line_gets_its_setting_back(tmp_path):
    """T3 WHY：刪除不寫 policy.json；還原的是同一條線（代號與建立時間不變），設定不能丟。"""
    reg, recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    _set_line(ws, recs["a-line"], 120)
    store = AssetStore(reg)
    store.soft_delete_process("a-line", reason="r", by="t", at=_AT)
    store.restore_process("a-line", by="t", at=_AT)
    eff = policy.effective(policy.read(ws), "stop_gap_minutes", policy.line_ref(store.get_process("a-line")))
    assert (eff["value"], eff["source"]) == (120, "line")


def _doc(lines, schema=2):
    return {"schema_version": schema, "version": 1, "values": {}, "audit": [], "lines": lines}


_GOOD = {"created_at": _AT, "display_name": "A", "values": {"stop_gap_minutes": {"value": 120}}}


@pytest.mark.parametrize("doc", [
    _doc({"a-line": {**_GOOD, "values": {"stop_gap_minutes": {"value": 0}}}}),
    _doc({"a-line": {**_GOOD, "values": {"stop_gap_minutes": {"value": 10081}}}}),
    _doc({"a-line": {**_GOOD, "values": {"stop_gap_minutes": {"value": "abc"}}}}),
    _doc({"a-line": {"display_name": "A", "values": {"stop_gap_minutes": {"value": 120}}}}),
    _doc({"a-line": {**_GOOD, "values": {"acceptance_min_windows": {"value": 3}}}}),
    _doc(["a-line"]),
    {"schema_version": 3, "version": 1, "values": {}, "audit": []},
    _doc({"a-line": _GOOD}, schema=1),
])
def test_t4_corrupt_line_settings_are_loud_and_never_overwritten(tmp_path, doc):
    """T4 WHY：壞檔改用預設值等於無聲改了判斷規則；v1 檔卻有 lines 會讓新舊程式對同一檔用不同的值。
    讀取、解析、快照都要停下並寫出位置；修改（全系統或分線）都不能把原檔蓋掉。"""
    ws = _ws(tmp_path)
    path = ws / policy.POLICY_FILE
    raw = json.dumps(doc, ensure_ascii=False)
    path.write_text(raw, encoding="utf-8")
    line = {"id": "a-line", "created_at": _AT, "display_name": "A"}
    for call in (lambda: policy.read(ws), lambda: policy.resolve(ws, "stop_gap_minutes", line),
                 lambda: policy.snapshot(ws, line=line),
                 lambda: policy.update(ws, "acceptance_min_windows", 3, by="a", reason="r"),
                 lambda: policy.update_line(ws, "stop_gap_minutes", line, 90, by="a", reason="r", expected_version=1)):
        with pytest.raises(policy.PolicyUnreadable, match="判斷規則設定檔"):
            call()
    assert path.read_text(encoding="utf-8") == raw


def test_t5_concurrent_edits_share_one_version_counter(tmp_path):
    """T5 WHY：全系統與分線共用版本號，任何一處被搶先改過都要擋；分線修改不准跳過檢查（expected_version 必填）。"""
    _, recs = _registry(tmp_path, "A line", "B line")
    ws = _ws(tmp_path)
    a, b = policy.line_ref(recs["a-line"]), policy.line_ref(recs["b-line"])
    policy.update_line(ws, "stop_gap_minutes", a, 120, by="甲", reason="r", expected_version=0)
    raw = (ws / policy.POLICY_FILE).read_bytes()
    with pytest.raises(ValueError, match="已被其他人修改"):
        policy.update_line(ws, "stop_gap_minutes", b, 90, by="乙", reason="r", expected_version=0)
    with pytest.raises(ValueError, match="已被其他人修改"):
        policy.update(ws, "stop_gap_minutes", 45, by="乙", reason="r", expected_version=0)
    assert (ws / policy.POLICY_FILE).read_bytes() == raw
    policy.update(ws, "stop_gap_minutes", 45, by="丙", reason="r", expected_version=1)
    with pytest.raises(ValueError, match="已被其他人修改"):
        policy.update_line(ws, "stop_gap_minutes", b, 90, by="乙", reason="r", expected_version=1)
    with pytest.raises(TypeError):
        policy.update_line(ws, "stop_gap_minutes", b, 90, by="乙", reason="r", expected_version=None)


def test_t6_line_change_requires_name_reason_and_is_audited(tmp_path):
    """T6 WHY：裁決要求修改可追溯到人與理由；改回預設也是一次修改，要留紀錄；原子寫入不留暫存檔。"""
    _, recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    a = policy.line_ref(recs["a-line"])
    for by, reason, match in (("", "r", "姓名"), ("甲", " ", "理由")):
        with pytest.raises(ValueError, match=match):
            policy.update_line(ws, "stop_gap_minutes", a, 120, by=by, reason=reason, expected_version=0)
    assert not (ws / policy.POLICY_FILE).exists()
    state = policy.update_line(ws, "stop_gap_minutes", a, 120, by="甲", reason="每 3 分鐘一筆",
                               at="2026-10-08T10:00:00+08:00", expected_version=0)
    last = state["audit"][-1]
    assert last["line"] == {"id": "a-line", "created_at": recs["a-line"]["created_at"], "display_name": "A line"}
    assert (last["key"], last["old"], last["new"], last["by"], last["reason"]) == (
        "stop_gap_minutes", None, 120, "甲", "每 3 分鐘一筆")
    with pytest.raises(ValueError, match="相同"):
        policy.update_line(ws, "stop_gap_minutes", a, 120, by="甲", reason="r", expected_version=1)
    state = policy.update_line(ws, "stop_gap_minutes", a, None, by="乙", reason="改回", expected_version=1)
    assert state["audit"][-1]["old"] == 120 and state["audit"][-1]["new"] is None and "a-line" not in state["lines"]
    with pytest.raises(ValueError, match="本來就用全系統預設"):
        policy.update_line(ws, "stop_gap_minutes", a, None, by="乙", reason="r", expected_version=2)
    with pytest.raises(ValueError, match="不能分開設定|只有"):
        policy.update_line(ws, "acceptance_min_windows", a, 3, by="乙", reason="r", expected_version=2)
    assert [p.name for p in ws.iterdir()] == [policy.POLICY_FILE]


def test_t7_backward_compatible_schema_versions(tmp_path):
    """T7 WHY：舊工作區不能因升級而壞；只有真的用到分線設定才升成 v2；升版後不能被改全系統值降回去。"""
    _, recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    policy.update(ws, "stop_gap_minutes", 45, by="甲", reason="r")  # 舊流程：只改全系統
    doc = json.loads((ws / policy.POLICY_FILE).read_text(encoding="utf-8"))
    assert doc["schema_version"] == 1 and "lines" not in doc
    assert policy.effective(policy.read(ws), "stop_gap_minutes", policy.line_ref(recs["a-line"]))["value"] == 45
    policy.update(ws, "acceptance_min_windows", 3, by="甲", reason="r")
    doc = json.loads((ws / policy.POLICY_FILE).read_text(encoding="utf-8"))
    assert doc["schema_version"] == 1 and "lines" not in doc
    _set_line(ws, recs["a-line"], 240)
    doc = json.loads((ws / policy.POLICY_FILE).read_text(encoding="utf-8"))
    assert doc["schema_version"] == 2 and doc["values"]["stop_gap_minutes"]["value"] == 45 and len(doc["audit"]) == 3
    policy.update(ws, "stop_gap_minutes", 50, by="甲", reason="r")
    doc = json.loads((ws / policy.POLICY_FILE).read_text(encoding="utf-8"))
    assert doc["schema_version"] == 2 and doc["lines"]["a-line"]["values"]["stop_gap_minutes"]["value"] == 240
    _set_line(ws, recs["a-line"], None)
    doc = json.loads((ws / policy.POLICY_FILE).read_text(encoding="utf-8"))
    assert doc["schema_version"] == 2 and doc["lines"] == {}  # 清到空仍是 v2
    assert policy.read(ws)["lines"] == {}


def test_t9_structural_guards_against_silent_global_value():
    """T9 WHY（addendum ③）：「不得有一處還在讀全系統值」靠結構保證，不靠自覺：
    - policy.value 不給停機門檻（要指明是哪條線）；snapshot／diff 沒給 line 直接 TypeError；
    - 評某一條線的四個函式的停機門檻是**無預設值的必填關鍵字**，傳 None 拋 TypeError（不再默默用 30 分鐘）；
    - 白名單以外的正式程式碼不得出現直接取預設值或全系統值的寫法。"""
    import inspect
    import pathlib
    import re
    from health_index.deploy import data_workspace, demo
    with pytest.raises(ValueError, match="resolve"):
        policy.value(None, "stop_gap_minutes")
    with pytest.raises(TypeError):
        policy.snapshot("unused-dir")
    with pytest.raises(TypeError):
        policy.diff({}, {})
    assert not hasattr(data_workspace.DataWorkspace, "stop_gap_minutes")
    # 期望值改變（P1-M3）：demo.ingest_incidents 已移除（舊開案路徑；正式待辦只由自動監控開，批次 2 留下的 (d)），
    # 從清單拿掉；自動監控本身取門檻的方式由 test_monitor_static 的 T26 與 S1 掃描把關。
    assert not hasattr(demo, "ingest_incidents")
    for fn in (demo.score_timeline, demo._score_current, data_workspace.score_snapshot):
        param = inspect.signature(fn).parameters["stop_gap_minutes"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is inspect.Parameter.empty, fn.__name__
    with pytest.raises(TypeError):
        demo._score_current("unused", {"path": "x", "dataset": "synthetic"}, 60, stop_gap_minutes=None)
    with pytest.raises(TypeError):
        data_workspace.score_snapshot(None, None, {}, {}, stop_gap_minutes=None)
    with pytest.raises(TypeError):
        demo.score_timeline("unused", "synthetic", stop_gap_minutes=None)
    root = pathlib.Path(__file__).resolve().parents[1]
    patterns = [re.compile(r"default_stop_gap_minutes\("), re.compile(r"SETTINGS\[[^\]]*stop_gap"),
                re.compile(r"\[[\"']values[\"']\]\s*\[[\"']stop_gap_minutes[\"']\]")]
    allowed = {("src/health_index/deploy/demo.py", "def default_stop_gap_minutes("),
               ("src/health_index/deploy/policy.py", None), ("src/health_index/deploy/acceptance.py", "SETTINGS[\"stop_gap_minutes\"].default")}
    hits = []
    for base in ("src", "frontend", "tools"):
        for path in (root / base).rglob("*.py"):
            rel = path.relative_to(root).as_posix()
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for pat in patterns:
                    if pat.search(line) and not any(rel == a and (s is None or s in line) for a, s in allowed):
                        hits.append(f"{rel}:{n}: {line.strip()}")
    assert not hits, hits
    probe = 'x = SETTINGS["stop_gap_minutes"].default\ny = demo.default_stop_gap_minutes()\nz = s["values"]["stop_gap_minutes"]'
    assert sum(bool(p.search(line)) for line in probe.splitlines() for p in patterns) == 3  # 掃描器自我測試：三種都抓得到


def test_t10_diff_uses_the_caller_line_and_flags_other_line_snapshots(tmp_path):
    """T10 WHY（addendum ①）：差異提示要針對「這條線」。拿全系統值比，會在設了本線值的線上出現假警報；
    快照記的線若是 None（舊路徑），也要用模型目前所屬的線比，否則 A 線設 240 後看不到「驗收 30、線上 240」。
    快照屬於另一條線時不得自行挑一邊比，要明講。"""
    _, recs = _registry(tmp_path, "A line", "B line")
    ws = _ws(tmp_path)
    a, b = policy.line_ref(recs["a-line"]), policy.line_ref(recs["b-line"])
    old_a = policy.snapshot(ws, line=None)  # 快照 line=None、值 30（全系統）
    old_legacy = {k: v for k, v in old_a.items() if k not in ("line", "sources")}  # 分線設定之前的舊格式快照
    _set_line(ws, recs["a-line"], 240)
    state = policy.read(ws)
    d = {x["key"]: x for x in policy.diff(old_a, state, line=a)}
    assert d["stop_gap_minutes"]["then"] == 30 and d["stop_gap_minutes"]["now"] == 240
    assert d["stop_gap_minutes"]["now_source"] == "line" and d["stop_gap_minutes"]["then_source"] == "global"
    d = {x["key"]: x for x in policy.diff(old_legacy, state, line=a)}
    assert d["stop_gap_minutes"]["then_source"] is None and d["stop_gap_minutes"]["now"] == 240
    assert policy.diff(old_legacy, state, line=b) == []  # B 線沒改：不得因 A 線改了而出現差異
    new_a = policy.snapshot(ws, line=a)
    assert policy.diff(new_a, state, line=a) == []
    assert policy.diff(new_a, state, line=None) == []  # 呼叫端沒給線：退用快照記的線，不退回全系統值
    mismatch = policy.diff(new_a, state, line=b)
    assert [x["key"] for x in mismatch] == ["stop_gap_minutes"] and mismatch[0]["kind"] == "line_mismatch"


def test_t11_snapshot_records_actual_value_source_and_line(tmp_path):
    """T11 WHY：驗收紀錄要能追溯當時實際用的值與來源（本線設定／全系統預設），以及是誰改的。"""
    _, recs = _registry(tmp_path, "A line", "B line")
    ws = _ws(tmp_path)
    _set_line(ws, recs["a-line"], 120, by="王小明", reason="每 3 分鐘一筆")
    a = policy.snapshot(ws, line=policy.line_ref(recs["a-line"]), at=_AT)
    assert a["values"]["stop_gap_minutes"] == 120 and a["sources"] == {"stop_gap_minutes": "line"}
    assert a["line"]["id"] == "a-line" and a["changes"]["stop_gap_minutes"]["by"] == "王小明"
    b = policy.snapshot(ws, line=policy.line_ref(recs["b-line"]))
    assert b["values"]["stop_gap_minutes"] == 30 and b["sources"] == {"stop_gap_minutes": "global"}
    assert "stop_gap_minutes" not in b["changes"]
    none = policy.snapshot(None)
    assert none["line"] is None and none["values"]["stop_gap_minutes"] == 30


def test_t12_line_without_created_at_cannot_be_set_separately(tmp_path):
    """T12 WHY：沒有建立時間就無法分辨重建的線，寧可不分線（用全系統預設）也不能錯配。"""
    ws = _ws(tmp_path)
    line = policy.line_ref({"id": "old-line", "display_name": "舊線"})
    assert line["created_at"] is None
    assert policy.effective(policy.read(ws), "stop_gap_minutes", line)["source"] == "global"
    with pytest.raises(ValueError, match="建立時間"):
        policy.update_line(ws, "stop_gap_minutes", line, 120, by="甲", reason="r", expected_version=0)
    assert not policy.same_line(line, line)


def test_t25_conflict_message_names_the_line_and_suggests_without_applying():
    """T25 WHY：訊息要引導改「這條線」（不是全系統），建議值只建議、不自動套用；短版要塞得進首頁窄欄。"""
    from health_index.deploy.sources import stop_gap_conflict_message, suggest_stop_gap_minutes
    assert suggest_stop_gap_minutes(3600) == 240 and suggest_stop_gap_minutes(60) == 4
    assert suggest_stop_gap_minutes(30 * 86400) == 10080
    full = stop_gap_conflict_message(3600, 30, source="global", line_name="B 線")
    for token in ("「B 線」", "全系統預設", "建議 240 分鐘", "不會自動套用", "其他產線不受影響", "不是真的停機"):
        assert token in full, token
    short = stop_gap_conflict_message(3600, 30, source="global", line_name="B 線", short=True)
    assert len(short) <= 90 and "B 線" in short and "240" in short and "不自動套用" in short
    own = stop_gap_conflict_message(3600, 45, source="line", line_name="B 線")
    assert "本線設定 45 分鐘" in own and "調大" in own


# ---------------------------------------------------------------- 評分路徑（可觀察差異：3 分鐘一筆＋60 分鐘缺口）

def _three_minute(gap_row, *, n=300, shift_from=200, freq="3min", gap=pd.Timedelta(minutes=60)):
    """每 3 分鐘一筆、同一產品；第 gap_row 列前資料中斷 60 分鐘；shift_from 之後偏移（超標）。
    A 線 120 分鐘：缺口只是掉筆（不切段、計 1 個短缺口）；B 線 30 分鐘：缺口是停機（切段、計數歸零）。"""
    rng = np.random.default_rng(5)
    x = rng.normal(size=(n, 4))
    x[shift_from:] += 6.0
    f = pd.DataFrame(x, columns=["p1", "p2", "p3", "p4"])
    ts = pd.Series(pd.date_range("2026-01-01", periods=n, freq=freq))
    if gap_row is not None:
        ts[gap_row:] += gap - (ts[1] - ts[0])
    f["timestamp"] = ts.to_numpy()
    f["grade_label"] = "A"
    return f


def _two_lines_on(tmp_path, monkeypatch, f, *, a_value=120, b_value=None, golden=(0, 200)):
    """registry 兩條線 A、B 都掛同一份資料（同一個模型檔）；A 另設停機門檻，B 用全系統預設。"""
    from health_index.adapters.dataframe import from_frame
    from health_index.deploy import demo
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: from_frame(
        f, x_columns=["p1", "p2", "p3", "p4"], timestamp="timestamp", grade="grade_label", golden=golden,
        name="custom"))
    reg, recs = _registry(tmp_path, "A line", "B line")
    md = str(tmp_path / "models")
    m = demo.build_and_save_model("custom", models_dir=md, created_at="t", window=20, product="shared")
    store = AssetStore(reg)
    for pid in recs:
        store.record_build(pid, path="shared.joblib", dataset="custom", golden_range=list(golden),
                           fingerprint_hi=m["fingerprint_hi"], has_y_health=False, acceptance=None, by="t", at=_AT)
    ws = _ws(tmp_path)
    if a_value is not None:
        _set_line(ws, recs["a-line"], a_value)
    if b_value is not None:
        _set_line(ws, recs["b-line"], b_value)
    return reg, md, ws, recs, m


def test_t13_home_light_uses_each_lines_own_threshold(tmp_path, monkeypatch):
    """T13 WHY：首頁燈號必須用該線的值。缺口前後都超標的資料：A（120 分鐘）跨缺口連續計數 → 持續告警；
    B（30 分鐘）缺口是停機、計數歸零 → 只有「待確認」。讀錯值（例如全系統值）這條會紅。"""
    from health_index.deploy import demo
    reg, md, ws, _, _ = _two_lines_on(tmp_path, monkeypatch, _three_minute(280))
    ov = demo.assets_overview(reg, md, workspace_dir=str(ws))
    a, b = (next(x for x in ov["assets"] if x["process_id"] == pid) for pid in ("a-line", "b-line"))
    assert (a["stop_gap_minutes"], a["stop_gap_source"]) == (120, "line")
    assert (b["stop_gap_minutes"], b["stop_gap_source"]) == (30, "global")
    assert a["status"] == "alarm" and not a["pending"]
    assert b["status"] == "healthy" and b["pending"] is True
    assert ov["stop_gap_minutes"] == 30 and ov["n_line_stop_gap"] == 1


def test_t14_hourly_line_scores_with_own_threshold_and_other_line_gets_a_way_to_fix(tmp_path, monkeypatch):
    """T14 WHY：使用者的原始問題——每小時一筆的線在 30 分鐘門檻下評不了分。A 設 240 → 可評分；B 用全系統 30 →
    「無法判斷」並講對原因（短版：線名、全系統預設、建議 240、不自動套用），且首頁有一顆按鈕直接到 B 的設定處；
    建議值不得被自動寫進設定檔。"""
    from frontend import workbench as wb
    from health_index.deploy import demo
    f = _three_minute(None, n=240, freq="h", shift_from=240)
    reg, md, ws, _, _ = _two_lines_on(tmp_path, monkeypatch, f, a_value=240, golden=(0, 120))
    raw = (ws / policy.POLICY_FILE).read_bytes()
    ov = demo.assets_overview(reg, md, workspace_dir=str(ws))
    a, b = (next(x for x in ov["assets"] if x["process_id"] == pid) for pid in ("a-line", "b-line"))
    assert a["status"] in ("healthy", "alarm") and a["stop_gap_source"] == "line"
    assert b["status"] == "data_unavailable" and b["stop_gap_conflict"]["suggest"] == 240
    for token in ("B line", "全系統預設", "建議 240 分鐘", "不自動套用"):
        assert token in b["unavailable_reason"], token
    text = str(wb.overview(ov))
    assert "{'type': 'ui-config', 'pid': 'b-line', 'source': 'stopgap-home'}" in text  # 期望值改變（程式審查）：每個位置的 source 不同（stopgap-<位置>），避免同頁 id 重複讓按鈕失效（見 T16e）
    assert "'pid': 'a-line', 'source': 'stopgap" not in text  # 前綴比對：任何位置的修正按鈕都不得出現在 A
    assert "停機門檻 240 分鐘（本線設定）" in text  # 有本線設定的線加小字；用預設的線不加
    assert (ws / policy.POLICY_FILE).read_bytes() == raw


def test_t15_line_detail_uses_the_lines_threshold_not_the_global_one(tmp_path, monkeypatch):
    """T15 WHY：產線明細原本拿 overview 的全系統值，明細和首頁會用不同門檻。缺口在窗中間：A 不切段（計 1 個短缺口、
    沒有因停機不評分的窗），B 切段（跨缺口的窗不評分）。"""
    from frontend import fleet
    reg, md, ws, _, _ = _two_lines_on(tmp_path, monkeypatch, _three_minute(290))
    inc = str(tmp_path / "models" / "incidents.json")
    a = fleet.line_detail_data(reg, md, inc, "a-line", workspace_dir=str(ws))["realtime"]
    b = fleet.line_detail_data(reg, md, inc, "b-line", workspace_dir=str(ws))["realtime"]
    assert a["stop_gap_minutes"] == 120 and a["n_short_gaps"] == 1 and a["n_excluded_by_reason"]["time_gap"] == 0
    assert b["stop_gap_minutes"] == 30 and b["n_excluded_by_reason"]["time_gap"] >= 1
    assert "本線設定" in str(fleet._realtime_view(a)) and "全系統預設" in str(fleet._realtime_view(b))


def _ui(monkeypatch, reg, md, ws):
    from frontend import demo_app
    monkeypatch.setattr(demo_app, "_REGISTRY", reg)
    monkeypatch.setattr(demo_app, "_MODELS_DIR", md)
    monkeypatch.setattr(demo_app, "_INCIDENTS", str(Path(md) / "incidents.json"))
    monkeypatch.setattr(demo_app, "_DATA_DIR", str(ws))
    return demo_app


def test_t16_evidence_page_and_csv_use_the_lines_threshold(tmp_path, monkeypatch):
    """T16 WHY：異常證據與匯出的 CSV 必須和畫面同一個門檻（這條線的值），每列寫出值與來源，事後可追溯。"""
    reg, md, ws, _, m = _two_lines_on(tmp_path, monkeypatch, _three_minute(290))
    ui = _ui(monkeypatch, reg, md, ws)
    rows = {}
    for pid in ("a-line", "b-line"):
        bundle = {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": pid}
        dl, note = ui._dl_timeline(1, bundle, None)
        rows[pid] = pd.read_csv(io.StringIO(dl["content"]))
        if pid == "a-line":
            assert "停機門檻 120 分鐘（本線設定）" in str(note)
    assert set(rows["a-line"]["stop_gap_minutes"]) == {120} and set(rows["a-line"]["stop_gap_source"]) == {"line"}
    assert set(rows["b-line"]["stop_gap_minutes"]) == {30} and set(rows["b-line"]["stop_gap_source"]) == {"global"}
    assert len(rows["a-line"]) > len(rows["b-line"])
    status = str(ui._run("results", {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": "a-line"},
                         "custom", 20)[0])
    assert "資料中斷達 120 分鐘以上；本線設定" in status


def test_t16b_bundle_without_line_keeps_global_value_and_says_so(tmp_path, monkeypatch):
    """T16b WHY：沒有 process_id 的 bundle（直接呼叫或舊狀態）維持既有行為：用全系統值評分，但要寫明「未綁產線」；
    不得拿資料集名稱當產線代號去查而報「找不到這條線」。"""
    reg, md, ws, _, m = _two_lines_on(tmp_path, monkeypatch, _three_minute(290))
    ui = _ui(monkeypatch, reg, md, ws)
    bundle = {"bundle_path": m["bundle_path"], "dataset": "custom"}
    dl, note = ui._dl_timeline(1, bundle, None)
    assert set(pd.read_csv(io.StringIO(dl["content"]))["stop_gap_source"]) == {"global"}
    assert "未綁產線" in str(note)
    status = str(ui._run("results", bundle, "custom", 20)[0])
    assert "未綁產線，用全系統預設" in status and "找不到" not in status


def test_t16c_unknown_line_is_not_scored_with_the_global_value(tmp_path, monkeypatch):
    """T16c WHY：bundle 指名的產線在登錄裡找不到時，不能猜成全系統值匯出（那可能是另一條線的門檻）；要明講、不匯出。"""
    from dash import no_update
    reg, md, ws, _, m = _two_lines_on(tmp_path, monkeypatch, _three_minute(290))
    ui = _ui(monkeypatch, reg, md, ws)
    dl, note = ui._dl_timeline(1, {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": "ghost"}, None)
    assert dl is no_update and "找不到這條線" in str(note)


def _ws_registry(tmp_path, bundle_path_name="model.joblib"):
    """資料管理用的登錄：兩條線（有建立時間）各有一個現役版本，共用同一個模型檔。"""
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps(dict(
        processes=[dict(id="a-line", display_name="A line", deleted=False, created_at="2026-10-01T09:00:00+08:00",
                        current_model_id="a1"),
                   dict(id="b-line", display_name="B line", deleted=False, created_at="2026-10-02T09:00:00+08:00",
                        current_model_id="b1")],
        models=[dict(id="a1", process_id="a-line", version=1, path=bundle_path_name, deleted=False),
                dict(id="b1", process_id="b-line", version=1, path=bundle_path_name, deleted=False)])),
        encoding="utf-8")
    return reg


def _gap_csv(n=24, gap_after=11, cadence="3min", gap_minutes=60):
    t = pd.Series(pd.date_range("2026-01-01", periods=n, freq=cadence))
    t[gap_after + 1:] += pd.Timedelta(minutes=gap_minutes) - (t[1] - t[0])
    rng = np.random.default_rng(3)
    return pd.DataFrame({"time": t.dt.strftime("%Y-%m-%d %H:%M:%S"), "pressure": rng.normal(size=n),
                         "temp": rng.normal(size=n), "product": "A", "machine": "M1"})


def _ws_mapping(sample_seconds):
    return dict(timestamp="time", features=["pressure", "temp"], timezone="Asia/Taipei", machine_column="machine",
                product_column="product", machine="M1", product="A", mode_column=None, campaign_column=None,
                mode="steady", y_column=None, units={"pressure": "bar", "temp": "C"}, sample_seconds=sample_seconds)


def _ws_declaration(sample_seconds):
    return dict(machine="M1", product="A", feature_map={"p": "pressure", "t": "temp"}, model_units={"p": "bar", "t": "C"},
                sample_seconds=sample_seconds, anchor="2026-01-01T00:00:00+08:00", confirmed=True, actor="engineer",
                note="Checked tag definitions, units and sampling against training.")


def test_t17_data_check_uses_the_selected_models_line(tmp_path):
    """T17 WHY：資料管理評的資料還沒綁線，要用所選模型所屬那條線的值（之後建候選、驗證、套用的目標都是那條線），
    報告記下值與來源；衝突時指名那條線、帶建議值，並揭露「改這條線也會改它在首頁的判斷」的連帶影響。"""
    from health_index.deploy.bundle import build_bundle, save
    from health_index.deploy.data_workspace import DataWorkspace
    from health_index.deploy.sources import StopGapConflict
    from health_index.health import HealthIndex
    x = np.random.default_rng(3).normal(size=(60, 2))
    save(build_bundle("A", HealthIndex().fit(x), ["p", "t"], golden=x, created_at="v1", window=4, compute_fwer=False),
         str(tmp_path / "model.joblib"))
    reg = _ws_registry(tmp_path)
    w = DataWorkspace(tmp_path / "workspace")
    _set_line(w.root, {"id": "a-line", "created_at": "2026-10-01T09:00:00+08:00", "display_name": "A line"}, 120)
    up = w.upload("d.csv", _gap_csv().to_csv(index=False).encode())
    snap = w.create_snapshot(up["id"], _ws_mapping(180), title="3 分鐘一筆")
    ra = w.evaluate(snap["id"], reg, tmp_path, "a1", _ws_declaration(180))["result"]
    rb = w.evaluate(snap["id"], reg, tmp_path, "b1", _ws_declaration(180))["result"]
    assert (ra["settings"]["stop_gap_minutes"], ra["settings"]["stop_gap_source"], ra["stop_gaps"]) == (120, "line", 0)
    assert (rb["settings"]["stop_gap_minutes"], rb["settings"]["stop_gap_source"], rb["stop_gaps"]) == (30, "global", 1)
    hourly = w.create_snapshot(w.upload("h.csv", _gap_csv(cadence="h", gap_minutes=60).to_csv(index=False).encode())["id"],
                               _ws_mapping(3600), title="每小時一筆")
    with pytest.raises(StopGapConflict, match="也會改變這條線在首頁") as err:
        w.evaluate(hourly["id"], reg, tmp_path, "b1", _ws_declaration(3600))
    assert err.value.pid == "b-line" and err.value.suggest == 240 and "B line" in str(err.value)


def test_t18_candidate_suggest_and_compare_use_the_reference_line(case):
    """T18 WHY：候選建議與新舊比較用錯值，候選訓練段或比較口徑會和上線不一致。兩個模型用原模型所屬那條線的值，
    結果記下來源；那條線的門檻被調到不大於取樣間隔時，建議要指名那條線（不是「資料太短」）。"""
    from health_index.deploy.sources import StopGapConflict
    w, _, imported, root = case
    reg = root / "registry.json"
    content = json.loads(reg.read_text(encoding="utf-8"))
    content["processes"][0]["created_at"] = "2026-10-01T09:00:00+08:00"
    reg.write_text(json.dumps(content), encoding="utf-8")
    line = {"id": "P", "created_at": "2026-10-01T09:00:00+08:00", "display_name": "Line"}
    _set_line(w.root, line, 45)
    inputs = imported()
    assert w.report(inputs["report_id"])["result"]["settings"]["stop_gap_source"] == "line"
    assert w.suggest(inputs["report_id"], inputs["snapshot_id"])["train_start"]
    plan = w.prepare(inputs)
    cand = w.build_candidate(plan["id"], inputs, APPROVAL)
    assert cand["calibration"]["policy"]["values"]["stop_gap_minutes"] == 45
    assert cand["calibration"]["policy"]["sources"] == {"stop_gap_minutes": "line"}
    cmp_ = w.compare(cand["id"])
    for r in (cmp_["reference_result"], cmp_["candidate_result"]):
        assert (r["settings"]["stop_gap_minutes"], r["settings"]["stop_gap_source"]) == (45, "line")
    _set_line(w.root, line, 1)
    with pytest.raises(StopGapConflict, match="本線設定 1 分鐘") as err:
        w.suggest(inputs["report_id"], inputs["snapshot_id"])
    assert err.value.pid == "P" and "Line" in str(err.value)


def test_t19_validation_and_pre_switch_snapshot_record_the_lines_value(ready, monkeypatch):
    """T19 WHY：套用到首頁的封存證據（工程驗證、首次切換前快照）必須用這條線的規則，並記下值與來源。"""
    from health_index.deploy import demo
    w, inputs, root, _, _ = ready
    line = {"id": "P", "created_at": "fixture-process", "display_name": "Line"}
    _set_line(w.root, line, 45)
    r = w.validate(inputs, registry_path=root / "registry.json", models_dir=root)
    for res in r["results"].values():
        assert (res["settings"]["stop_gap_minutes"], res["settings"]["stop_gap_source"]) == (45, "line")
    seen = {}

    def fake(*a, **kw):
        seen.update(kw)
        return dict(all_points=[dict(health_index=.91, raw_alarm=False, persisted_alarm=False, status="ok", reasons=[],
                                     start=0, end=20, ts="2026-08-01T00:00:00Z", evaluated_at="2026-08-01T00:19:00Z")],
                    window=20, stop_gap_minutes=kw["stop_gap_minutes"])
    monkeypatch.setattr(demo, "score_timeline", fake)
    ref = w._capture_legacy(root / "registry.json", root, "P")
    assert (seen["stop_gap_minutes"], seen["stop_gap_source"], seen["line_name"]) == (45, "line", "Line")
    rec = w._record(ref["kind"], ref["id"])
    assert rec["results"]["reference"]["settings"] == dict(window=20, stop_gap_minutes=45, stop_gap_source="line")


def test_t21_settings_diff_compares_values_not_sources():
    """T21 WHY：比較口徑看數值：新增的來源欄不能誤拒（同值不同來源），也不能放過真正不同的門檻。"""
    from health_index.deploy.candidate_workspace import settings_diff
    base = dict(window=4, stop_gap_minutes=30, compute_fwer=False)
    same = {"reference": dict(settings={**base, "stop_gap_source": "global"}),
            "candidate": dict(settings={**base, "stop_gap_source": "line"})}
    assert settings_diff(same, message="m") == {}
    other = {"reference": dict(settings={**base, "stop_gap_source": "line"}),
             "candidate": dict(settings={**base, "stop_gap_minutes": 45, "stop_gap_source": "line"})}
    with pytest.raises(ValueError, match="停機門檻"):
        settings_diff(other, message="m")


# ---------------------------------------------------------------- 建模精靈

def _wizard_env(tmp_path, monkeypatch):
    from frontend import demo_app as ui
    md = tmp_path / "models"
    md.mkdir(exist_ok=True)
    reg = str(md / "registry.json")
    ws = _ws(tmp_path)
    monkeypatch.setattr(ui, "_MODELS_DIR", str(md))
    monkeypatch.setattr(ui, "_REGISTRY", reg)
    monkeypatch.setattr(ui, "_INCIDENTS", str(md / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(ws))
    return ui, reg, str(md), ws


def _acc_of(reg, pid):
    models = AssetStore(reg).list_models(pid)
    return models[-1]["acceptance"]


def test_t20_wizard_preview_build_and_acceptance_use_one_lines_value(tmp_path, monkeypatch):
    """T20 WHY：預告、建模、驗收必須同一個值；為既有線建模要用那條線的值並記在驗收紀錄，建模卡不得出現
    「驗收 45、線上 30」的假差異（用全系統值比會在設了本線值的線上出現假警報）；全新線用全系統預設、記下新代號；
    拿別條線（或同代號舊線）的快照建模要拒絕。"""
    from health_index.deploy import demo
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    a = AssetStore(reg).create_process(display_name="A line", dataset="synthetic", at=_AT)
    b = AssetStore(reg).create_process(display_name="B line", dataset="synthetic", at="2026-10-08T10:00:00+08:00")
    _set_line(ws, a, 45)
    wp = {"mode": "build", "process_id": "a-line", "dataset": "synthetic", "display_name": "A line"}
    hint = str(ui._fit_plan_hint("synthetic", {"range": [0, 300]}, 60, None, wp=wp)[0])
    assert "建模方式" in hint and "不大於" not in hint
    out = ui._build(1, wp, "", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    snap = _acc_of(reg, "a-line")["policy"]
    assert snap["values"]["stop_gap_minutes"] == 45 and snap["sources"] == {"stop_gap_minutes": "line"}
    assert snap["line"]["id"] == "a-line" and snap["line"]["created_at"] == a["created_at"]
    assert "驗收時停機門檻" not in str(out[1])
    fresh = ui._build(1, {"mode": "new"}, "新線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    pid = fresh[4]["process_id"]
    snap = _acc_of(reg, pid)["policy"]
    assert snap["values"]["stop_gap_minutes"] == 30 and snap["sources"] == {"stop_gap_minutes": "global"}
    assert snap["line"]["id"] == pid and snap["line"]["created_at"]
    again = ui._build(2, {"mode": "new"}, "新線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], fresh[4])
    assert _acc_of(reg, pid)["policy"]["line"]["created_at"] == snap["line"]["created_at"] and again[4] is not None
    b_snap = policy.snapshot(ws, line=policy.line_ref(b))
    with pytest.raises(ValueError, match="另一條線"):
        demo.build_model_for_process(reg, md, "a-line", golden=(0, 300), window=60, at=_AT, policy=b_snap)
    old_a = {**policy.snapshot(ws, line=policy.line_ref(a)), "line": {**policy.line_ref(a), "created_at": "2020-01-01"}}
    with pytest.raises(ValueError, match="另一條線"):
        demo.build_model_for_process(reg, md, "a-line", golden=(0, 300), window=60, at=_AT, policy=old_a)


def test_t20b_wizard_names_the_stop_gap_conflict_and_leaves_no_empty_line(tmp_path, monkeypatch):
    """T20b WHY（紅隊實測：不檢查時會被說成「段外太短」）：門檻不大於取樣間隔時，第②關預告與試算要講真正原因、
    不寫「段外太短」「前後各半」；按建模要在建立產線之前擋下（不留下空線），並告訴使用者在同一頁填這條線的門檻。"""
    from types import SimpleNamespace
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試：調到不大於取樣間隔")
    hint = str(ui._fit_plan_hint("synthetic", {"range": [0, 300]}, 60, None)[0])
    for bad in ("段外太短", "前後各半"):
        assert bad not in hint, bad
    assert "不大於這份資料的取樣間隔" in hint and "這條線的停機門檻" in hint and "建議 4 分鐘" in hint
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview", triggered=[{"value": 1}]))
    tried = str(ui._fwer_try(1, "synthetic", {"range": [0, 300]}, 60, [], []))
    assert "不大於這份資料的取樣間隔" in tried and "段外" not in tried
    out = ui._build(1, {"mode": "new"}, "新線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    assert "不大於這份資料的取樣間隔" in str(out[1]) and "沒有建立產線" in str(out[1])
    assert AssetStore(reg).list_processes(include_deleted=True) == []
    a = AssetStore(reg).create_process(display_name="A line", dataset="synthetic", at=_AT)
    _set_line(ws, a, 1)
    wp = {"mode": "build", "process_id": "a-line", "dataset": "synthetic", "display_name": "A line"}
    out = ui._build(1, wp, "", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    assert "「A line」的停機門檻（本線設定 1 分鐘）" in str(out[1]) and AssetStore(reg).list_models("a-line") == []
    box_style, box_text = ui._wiz_stopgap_box("synthetic", wp, None)
    assert box_style["display"] == "block" and "A line" in str(box_text)
    assert ui._wiz_stopgap_box("synthetic", {"mode": "new"}, None)[0]["display"] == "block"
    policy.update(ws, "stop_gap_minutes", 30, by="王", reason="改回")
    assert ui._wiz_stopgap_box("synthetic", {"mode": "new"}, None)[0] == {"display": "none"}  # 沒衝突不出現


def test_t20c_wizard_writes_the_new_lines_threshold_then_builds(tmp_path, monkeypatch):
    """T20c WHY（使用者裁決 Q2 (a)）：衝突時在精靈同一頁填「這條線的停機門檻」（附姓名、理由），建線時一起寫入該線
    設定（留稽核）再建模，驗收用的就是這個值；填的值仍不大於取樣間隔、或缺姓名理由時，不得先建出空產線。"""
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試：調到不大於取樣間隔")
    args = (1, {"mode": "new"}, "新線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None)
    out = ui._build(*args, 1, "李工程師", "每分鐘一筆")
    assert "仍不大於" in str(out[1]) and AssetStore(reg).list_processes(include_deleted=True) == []
    out = ui._build(*args, 5, "", "每分鐘一筆")
    assert "修改人" in str(out[1]) and AssetStore(reg).list_processes(include_deleted=True) == []
    hint = str(ui._fit_plan_hint("synthetic", {"range": [0, 300]}, 60, None, pending=5)[0])
    assert "依第①關填的這條線停機門檻 5 分鐘預告" in hint and "建模方式" in hint
    out = ui._build(*args, 5, "李工程師", "每分鐘一筆，依停機紀錄")
    pid = out[4]["process_id"]
    state = policy.read(ws)
    assert state["lines"][pid]["values"]["stop_gap_minutes"]["value"] == 5
    last = state["audit"][-1]
    assert last["line"]["id"] == pid and last["by"] == "李工程師" and last["old"] is None and last["new"] == 5
    snap = _acc_of(reg, pid)["policy"]
    assert snap["values"]["stop_gap_minutes"] == 5 and snap["sources"] == {"stop_gap_minutes": "line"}
    assert "已寫入「新線」的停機門檻 5 分鐘" in str(out[1])
    assert policy.read(ws)["values"]["stop_gap_minutes"]["value"] == 1  # 全系統預設沒被改


# ---------------------------------------------------------------- 畫面與封存

def test_t22_settings_block_lists_each_lines_threshold_and_stale_settings(tmp_path, monkeypatch):
    """T22 WHY：使用者要看得出每條線用多少、為什麼、誰改的；還沒建模的線也要能先設（下拉要列出）；
    殘留設定要有白話原因；登錄讀不到時不得把現役線誤列為殘留；修改紀錄不得出現「None」。"""
    from frontend import workbench as wb
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    store = AssetStore(reg)
    a = store.create_process(display_name="A line", dataset="synthetic", at=_AT)
    store.create_process(display_name="B line", dataset="synthetic", at="2026-10-08T10:00:00+08:00")
    gone = store.create_process(display_name="Old line", dataset="synthetic", at="2026-10-08T11:00:00+08:00")
    _set_line(ws, a, 120, reason="每 3 分鐘一筆")
    _set_line(ws, gone, 240)
    store.soft_delete_process("old-line", reason="停用", by="t", at=_AT)
    panel, version = ui._policy_panel("settings", 0, None, None)
    text = str(panel)
    assert version == 2
    for token in ("各產線的停機門檻", "A line", "120 分鐘（本線設定）", "每 3 分鐘一筆", "其他 1 條產線用全系統預設（目前 30 分鐘）",
                  "沒有產線在使用的設定", "已刪除，還原後會恢復使用", "停機門檻〔A line〕：全系統預設 → 120 分鐘",
                  "建議至少取樣間隔的 4 倍", "儲存全系統預設"):
        assert token in text, token
    assert "無法各自設定" not in text and "→ None" not in text and "None →" not in text
    assert "'value': 'b-line'" in text and "'value': 'old-line'" not in text  # 下拉：使用中的線（含未建模），不含已刪除
    (Path(reg)).write_text("{bad", encoding="utf-8")
    broken = str(ui._policy_panel("settings", 0, None, None)[0])
    assert "製程登錄無法讀取" in broken and "沒有產線在使用的設定" not in broken
    items = [(dict(p, stop_gap={"value": 120, "source": "line"}), None) for p in [a]]
    listing = str(wb.settings_list(items))
    assert "停機門檻 120 分鐘（本線設定）" in listing and "'source': 'stopgap-list'" in listing  # 期望值改變（程式審查）：每個位置的 source 不同（stopgap-<位置>），避免同頁 id 重複讓按鈕失效（見 T16e）


def test_t22b_fix_button_lands_on_this_lines_form(tmp_path, monkeypatch):
    """T22b WHY：從「無法評分」到修改處要一步到位：預選這條線、顯示目前值與（衝突時才有的）建議值；
    建議不預填進輸入框，避免被直接按儲存。"""
    import dash
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    store = AssetStore(reg)
    store.create_process(display_name="B line", dataset="synthetic", at=_AT)
    out = ui._open_settings(0, 0, [1], 0, triggered={"type": "ui-config", "pid": "b-line", "source": "stopgap-home"})
    # 期望值改變（程式審查）：source 改成 stopgap-<位置>，仍要預選這條線（各位置逐一驗證見 T16e）
    assert out == ("settings", "b-line", "", "b-line")
    assert ui._open_settings(0, 0, [1], 0, triggered={"type": "ui-config", "pid": "b-line", "source": "home"})[3] is None
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試")  # synthetic 每分鐘一筆 → B 衝突
    panel = ui._policy_panel("settings", 0, "b-line", None)[0]
    text = str(panel)
    assert "「B line」目前 1 分鐘（全系統預設）" in text and "建議 4 分鐘" in text
    found = {}

    def walk(node):
        if isinstance(node, dash.development.base_component.Component):
            cid = getattr(node, "id", None)
            if isinstance(cid, dict) and cid.get("type") in ("policy-line-select", "policy-line-value"):
                found[cid["type"]] = node.value
            kids = getattr(node, "children", None)
            for child in (kids if isinstance(kids, list) else [kids]):
                walk(child)
    walk(panel)
    assert found == {"policy-line-select": "b-line", "policy-line-value": None}


def test_t23_save_flows_require_name_reason_and_the_loaded_version(tmp_path, monkeypatch):
    """T23 WHY：畫面是唯一的修改入口，規則要在畫面層也成立：缺姓名理由不寫、畫面載入後別人改過就擋、
    改回預設後回到全系統值；已套用工作區版本的線，成功訊息本身要講要重新驗證。"""
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    a = AssetStore(reg).create_process(display_name="A line", dataset="synthetic", at=_AT)
    trig = {"type": "policy-line-save", "key": "stop_gap_minutes"}
    _, fb = ui._policy_line_save([1], [0], ["a-line"], [120], [""], ["r"], 0, triggered=trig)
    assert "未儲存" in str(fb) and "姓名" in str(fb) and not (ws / policy.POLICY_FILE).exists()
    saved, fb = ui._policy_line_save([1], [0], ["a-line"], [120], ["王"], ["每 3 分鐘一筆"], 0, triggered=trig)
    assert "已儲存：「A line」的停機門檻改為 120 分鐘" in str(fb) and saved["text"]
    _, fb = ui._policy_line_save([1], [0], ["a-line"], [90], ["李"], ["r"], 0, triggered=trig)  # 畫面版本已過期
    assert "已被其他人修改" in str(fb)
    _, fb = ui._policy_line_save([1], [0], ["a-line"], [90], ["李"], ["r"], None, triggered=trig)
    assert "未儲存" in str(fb) and policy.read(ws)["version"] == 1
    _, fb = ui._policy_line_save([1], [1], ["a-line"], [None], ["李"], ["改回"], 1,
                                 triggered={"type": "policy-line-reset", "key": "stop_gap_minutes"})
    assert "改回用全系統預設" in str(fb)
    assert policy.effective(policy.read(ws), "stop_gap_minutes", policy.line_ref(a))["source"] == "global"
    monkeypatch.setattr(ui, "_workspace_head", lambda ctx: {"revision": 1})
    _, fb = ui._policy_line_save([1], [0], ["a-line"], [120], ["王"], ["r"], 2, triggered=trig)
    assert "要到資料管理重新驗證，首頁才會改用新值" in str(fb)
    gone = AssetStore(reg).create_process(display_name="Old line", dataset="synthetic", at="2026-10-08T11:00:00+08:00")
    _set_line(ws, gone, 240)
    AssetStore(reg).soft_delete_process("old-line", reason="停用", by="t", at=_AT)
    _, fb = ui._policy_line_clear([1], [""], ["r"], 4, triggered={"type": "policy-line-clear", "pid": "old-line"})
    assert "未清除" in str(fb) and "old-line" in policy.read(ws)["lines"]
    _, fb = ui._policy_line_clear([1], ["王"], ["已停用的線"], 4, triggered={"type": "policy-line-clear", "pid": "old-line"})
    assert "已清除" in str(fb) and "old-line" not in policy.read(ws)["lines"]


def test_t24_saved_reports_keep_the_value_used_then(tmp_path):
    """T24 WHY：已保存的報告不可改（封存）：A 線改了停機門檻後重新讀出，位元組與當時的值都不變；
    畫面註明「當時為全系統設定」。"""
    from frontend import workbench as wb
    from health_index.deploy.bundle import build_bundle, save
    from health_index.deploy.data_workspace import DataWorkspace
    from health_index.health import HealthIndex
    x = np.random.default_rng(3).normal(size=(60, 2))
    save(build_bundle("A", HealthIndex().fit(x), ["p", "t"], golden=x, created_at="v1", window=4, compute_fwer=False),
         str(tmp_path / "model.joblib"))
    reg = _ws_registry(tmp_path)
    w = DataWorkspace(tmp_path / "workspace")
    snap = w.create_snapshot(w.upload("d.csv", _gap_csv().to_csv(index=False).encode())["id"], _ws_mapping(180))
    report = w.evaluate(snap["id"], reg, tmp_path, "a1", _ws_declaration(180))
    index = next(r for r in w.reports() if r["id"] == report["id"])
    before = (w.root / index["path"]).read_bytes()
    _set_line(w.root, {"id": "a-line", "created_at": "2026-10-01T09:00:00+08:00", "display_name": "A line"}, 120)
    again = w.report(report["id"])
    assert (w.root / index["path"]).read_bytes() == before and again["result"]["settings"]["stop_gap_minutes"] == 30
    legacy = {k: v for k, v in again["result"]["settings"].items() if k != "stop_gap_source"}  # 分線設定之前的報告
    assert "當時為全系統設定" in str(wb.segment_rule_note(dict(again["result"], settings=legacy)))
    assert "依「A line」的設定：全系統預設" in str(wb.segment_rule_note(again["result"], line_name="A line"))


# ---------------------------------------------------------------- 接手補齊（P1-0 第二位實作者）

def test_t16d_evidence_page_and_line_detail_offer_the_fix_button(tmp_path, monkeypatch):
    """T16d WHY（設計 §4.4「完整版（證據頁…）下方按鈕：設定這條線的停機門檻」、§0「從無法評分畫面一鍵到這條線的
    設定表單」）：每小時一筆的 B 線在全系統 30 分鐘下評不了分，異常證據頁與產線明細都要能一鍵到 B 的設定處；
    已能評分的 A 線、以及沒綁產線的 bundle（不知道是哪條線）不得出現這顆按鈕。"""
    from frontend import fleet
    f = _three_minute(None, n=240, freq="h", shift_from=240)
    reg, md, ws, _, m = _two_lines_on(tmp_path, monkeypatch, f, a_value=240, golden=(0, 120))
    ui = _ui(monkeypatch, reg, md, ws)
    # 期望值改變（程式審查）：證據頁 source=stopgap-results、明細 source=stopgap-detail（同頁 id 不可重複，見 T16e）；
    # 「不得出現」改用前綴 'stopgap 比對，否則換了後綴這些否定斷言會變成永遠成立。
    fix_b = "{'type': 'ui-config', 'pid': 'b-line', 'source': 'stopgap-results'}"
    status_b = str(ui._run("results", {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": "b-line"},
                           "custom", 20)[0])
    assert "不大於這份資料的取樣間隔" in status_b and fix_b in status_b
    status_a = str(ui._run("results", {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": "a-line"},
                           "custom", 20)[0])
    assert "'source': 'stopgap" not in status_a
    unbound = str(ui._run("results", {"bundle_path": m["bundle_path"], "dataset": "custom"}, "custom", 20)[0])
    assert "'source': 'stopgap" not in unbound
    inc = str(tmp_path / "models" / "incidents.json")
    detail_b = fleet.line_detail_data(reg, md, inc, "b-line", workspace_dir=str(ws))
    view_b = str(fleet._realtime_view(detail_b["realtime"]))
    assert "建議 240 分鐘" in view_b and fix_b.replace("stopgap-results", "stopgap-detail") in view_b
    detail_a = fleet.line_detail_data(reg, md, inc, "a-line", workspace_dir=str(ws))
    assert "'source': 'stopgap" not in str(fleet._realtime_view(detail_a["realtime"]))


def test_t20d_wizard_reports_the_written_line_setting_when_the_build_then_fails(tmp_path, monkeypatch):
    """T20d WHY（設計 §8.2 (a)「任一步失敗都明講，已建立的產線與設定照實列出」）：精靈先寫入這條線的停機門檻、
    之後建模失敗時，畫面不能只寫「建模失敗」——使用者會以為什麼都沒改，其實這條線的設定已經改了（有稽核紀錄）。"""
    from health_index.deploy import demo
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試：調到不大於取樣間隔")

    def boom(*a, **kw):
        raise RuntimeError("模擬建模失敗")
    monkeypatch.setattr(demo, "build_model_for_process", boom)
    out = ui._build(1, {"mode": "new"}, "新線", "synthetic", {"range": [0, 300]}, [0, 300], 60, [], [], None,
                    5, "李工程師", "每分鐘一筆")
    text = str(out[1])
    assert "模擬建模失敗" in text and "已寫入「新線」的停機門檻 5 分鐘" in text
    # 期望值改變（畫面流程定稿 G3 §4.2「建模失敗不留空殼」）：原本這條新線與它的停機門檻都留著（out[4] 帶著代號、
    # 本線設定仍是 5）；現在建模沒完成就收回這一下新建的產線，本線設定一併清除（不留「沒有產線在使用的設定」），
    # 畫面仍照實寫出「寫入過、又清除了」——本測試原本的意圖（不讓人以為什麼都沒改）不變，改成兩筆紀錄都說出來。
    assert "一併清除" in text and "設定已生效" not in text
    assert not (out[4] or {}).get("process_id")
    gone = AssetStore(reg).list_processes(include_deleted=True)
    assert len(gone) == 1 and gone[0]["deleted"] and gone[0]["id"] not in (policy.read(ws).get("lines") or {})
    assert [a["new"] for a in policy.read(ws)["audit"][-2:]] == [5, None]  # 寫入與清除都有修改紀錄


def _ui_config_ids(*trees):
    """收集元件樹裡所有 type='ui-config' 的 id（含 html.Button 直接給 id 的情形）。"""
    import dash
    found = []

    def walk(node):
        if isinstance(node, (list, tuple)):
            for child in node:
                walk(child)
            return
        if isinstance(node, dash.development.base_component.Component):
            cid = getattr(node, "id", None)
            if isinstance(cid, dict) and cid.get("type") == "ui-config":
                found.append(tuple(sorted(cid.items())))
            walk(getattr(node, "children", None))
    for tree in trees:
        walk(tree)
    return found


def test_t16e_fix_buttons_for_the_same_line_never_share_a_component_id(tmp_path, monkeypatch):
    """T16e WHY（程式審查實測：到過監控設定頁、回首頁再按「設定這條線的停機門檻」沒有反應）：demo_app 把所有畫面
    同時掛在頁面上、只用 display:none 隱藏，同一個 Dash id 出現兩次時按鈕會失效。同一條衝突中的線，首頁、監控設定清單
    的「改」、產線明細、異常證據、資料管理檢查、候選建議都會有這顆按鈕，每處的 id 必須不同；而且每一處都要仍會把
    policy-line-focus 設成這條線（換 id 不得換掉「預選這條線」）。"""
    from dash import Dash
    from frontend import candidate_workspace as cw_view
    from frontend import data_workspace as dw_view
    from frontend import fleet
    from frontend import workbench as wb
    from health_index.deploy import demo
    from health_index.deploy.sources import StopGapConflict
    f = _three_minute(None, n=240, freq="h", shift_from=240)
    reg, md, ws, _, m = _two_lines_on(tmp_path, monkeypatch, f, a_value=240, golden=(0, 120))
    ui = _ui(monkeypatch, reg, md, ws)
    ov = demo.assets_overview(reg, md, workspace_dir=str(ws))
    home = wb.overview(ov)
    b = AssetStore(reg).get_process("b-line")
    listing = wb.settings_list([(dict(b, stop_gap={"value": 30, "source": "global"}), None)])
    detail = fleet._realtime_view(fleet.line_detail_data(reg, md, str(Path(md) / "incidents.json"), "b-line",
                                                         workspace_dir=str(ws))["realtime"])
    results = ui._run("results", {"bundle_path": m["bundle_path"], "dataset": "custom", "process_id": "b-line"},
                      "custom", 20)[0]
    conflict = StopGapConflict("停機門檻不大於取樣間隔", sample_seconds=3600, stop_gap_minutes=30, source="global",
                               line_name="B line", pid="b-line")

    def boom(*a, **kw):
        raise conflict
    monkeypatch.setattr(dw_view, "validate_model_selection", boom)
    monkeypatch.setattr(cw_view.CandidateWorkspace, "suggest", boom)
    app = Dash(__name__)
    dw_view.register(app, data_dir=tmp_path / "dmws", registry_path=reg, models_dir=md)
    cw_view.register(app, data_dir=tmp_path / "dmws")
    calls = {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values()}
    data_msg = calls["evaluate"](1, "s", "v1", {}, [], "", "", 60, None, "王", "n", [])[0]
    cand_msg = calls["suggest_times"](1, "r", "s")[-1]
    places = {"home": home, "list": listing, "detail": detail, "results": results, "data": data_msg,
              "candidate": cand_msg}
    per_place = {k: [dict(i) for i in _ui_config_ids(v) if dict(i)["pid"] == "b-line"
                     and str(dict(i)["source"]).startswith("stopgap")] for k, v in places.items()}
    for where, ids in per_place.items():
        assert len(ids) == 1, (where, ids)  # 每一處都有這顆按鈕（衝突中的 B 線）
    every = _ui_config_ids(*places.values())
    assert len(every) == len(set(every)), sorted(every)
    for where, ids in per_place.items():
        out = ui._open_settings(0, 0, [1], 0, triggered=ids[0])
        assert out == ("settings", "b-line", "", "b-line"), (where, out)
    assert ui._open_settings(0, 0, [1], 0, triggered={"type": "ui-config", "pid": "b-line", "source": "home"})[3] is None
    assert ui._open_settings(0, 0, [1], 0, triggered={"type": "ui-config", "pid": "b-line", "source": "fleet"})[3] is None


def test_t20e_wizard_preview_and_try_receive_the_lines_value_in_build_mode(tmp_path, monkeypatch):
    """T20e WHY（程式審查變異：把預告／試算改回 line=None 時 T20 仍全過——synthetic 沒有缺口，45 與 30 分鐘算出的
    預告一樣）：「預告、建模、驗收必須同一個值」要直接驗證預告與試算收到的設定是 A 線自己的 45 分鐘（來源本線設定、
    線＝a-line），不是全系統的 30 分鐘；全新線則收到全系統預設。"""
    from types import SimpleNamespace
    ui, reg, md, ws = _wizard_env(tmp_path, monkeypatch)
    a = AssetStore(reg).create_process(display_name="A line", dataset="synthetic", at=_AT)
    _set_line(ws, a, 45)
    seen = {}

    def fake_plan(*a, policy=None, **kw):
        seen["plan"] = policy
        return {"mode": "outside", "n_fit": 1, "n_check": 1}

    def fake_fwer(*a, policy=None, **kw):
        seen["fwer"] = policy
        return {"enabled": False}
    monkeypatch.setattr(ui.demo, "fit_plan_preview", fake_plan)
    monkeypatch.setattr(ui.demo, "fwer_preview", fake_fwer)
    monkeypatch.setattr(ui.wb, "fit_plan_preview_text", lambda plan, **kw: "建模方式")
    monkeypatch.setattr(ui, "_fwer_try_reason", lambda rule: "測試")
    monkeypatch.setattr(ui.wb, "fwer_cap_lowered", lambda rule, snap: None)
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview", triggered=[{"value": 1}]))
    wp = {"mode": "build", "process_id": "a-line", "dataset": "synthetic", "display_name": "A line"}
    ui._fit_plan_hint("synthetic", {"range": [0, 300]}, 60, None, wp=wp)
    ui._fwer_try(1, "synthetic", {"range": [0, 300]}, 60, [], [], wp=wp)
    for key in ("plan", "fwer"):
        snap = seen.pop(key)
        assert snap["values"]["stop_gap_minutes"] == 45, key
        assert snap["sources"] == {"stop_gap_minutes": "line"}, key
        assert snap["line"]["id"] == "a-line" and snap["line"]["created_at"] == a["created_at"], key
    ui._fit_plan_hint("synthetic", {"range": [0, 300]}, 60, None, wp={"mode": "new"})
    ui._fwer_try(1, "synthetic", {"range": [0, 300]}, 60, [], [], wp={"mode": "new"})
    for key in ("plan", "fwer"):
        snap = seen.pop(key)
        assert snap["values"]["stop_gap_minutes"] == 30 and snap["sources"] == {"stop_gap_minutes": "global"}, key


# ---------------------------------------------------------------- 收尾（前一輪驗證者列為 minor、會讓人看錯或寫錯稽核）

def _cb_key(ui, output):
    """callback_map 裡輸出含 ``output``（'元件.屬性'）的那一個 callback 的鍵。"""
    hits = [k for k in ui.app.callback_map if output in k.strip(".").split("...")]
    assert len(hits) == 1, (output, hits)
    return hits[0]


def _cb_inputs(ui, output):
    return {(str(i["id"]), i["property"]) for i in ui.app.callback_map[_cb_key(ui, output)]["inputs"]}


def _cb_call(ui, output, *args):
    """直接呼叫輸出含 ``output`` 的 callback，回 {'元件.屬性': 值}（不依賴輸出順序）。"""
    key = _cb_key(ui, output)
    result = ui.app.callback_map[key]["callback"].__wrapped__(*args)
    outs = key.strip(".").split("...")
    return dict(zip(outs, result if len(outs) > 1 else [result]))


def test_t27_wizard_clears_the_line_threshold_name_and_reason_on_every_entry(tmp_path, monkeypatch):
    """T27 WHY（行為驗證者實測：上一次精靈填的 4 在下一次為別條線建模時仍在）：第①關「這條線的停機門檻」、修改人、
    理由是寫進**某一條線**稽核紀錄的內容。下一次進精靈（換線或新增）若沿用上一次的值，按「建立模型」就會把上一條線的
    姓名與理由寫進另一條線的稽核；設計也要求輸入框不預填。每次 wiz-proc 改變（進精靈）都要清空三個欄位。"""
    ui, _reg, _md, _ws = _wizard_env(tmp_path, monkeypatch)
    assert ("wiz-proc", "data") in _cb_inputs(ui, "wiz-sg-actor.value")
    for wp in ({"mode": "new"}, {"mode": "build", "process_id": "a-line", "dataset": "synthetic", "display_name": "A"}):
        out = _cb_call(ui, "wiz-sg-actor.value", wp)
        assert out["wiz-sg-value.value"] is None and out["wiz-sg-actor.value"] in (None, "")
        assert out["wiz-sg-reason.value"] in (None, "")


def test_t28_wizard_preview_recomputes_when_rules_or_the_line_threshold_change(tmp_path, monkeypatch):
    """T28 WHY（行為驗證者實測兩次：同一頁改了判斷規則後，第①關已出現／隱藏衝突欄位，第②關卻還寫「整段建模、段外 39 段」
    或「全系統 1 分鐘不大於…請在第①關下方填」——兩關互相矛盾）：第②關預告的觸發條件至少要涵蓋第①關衝突欄位的觸發條件
    （判斷規則、精靈目標線），再加上第①關填的這條線的門檻；試算結果在這些改變時也要作廢，不能拿舊門檻的試算當依據。"""
    from types import SimpleNamespace
    from health_index.deploy import demo
    ui, _reg, _md, ws = _wizard_env(tmp_path, monkeypatch)
    box = _cb_inputs(ui, "wiz-stopgap-box.style") - {("dataset", "value")}
    preview = _cb_inputs(ui, "golden-readout.children")
    assert box <= preview, box - preview  # 第①關會變的時候，第②關一定跟著重算
    assert ("wiz-sg-value", "value") in preview and ("policy-refresh", "data") in preview
    trial = _cb_inputs(ui, "fwer-preview-result.children")
    for dep in (("policy-refresh", "data"), ("wiz-sg-value", "value"), ("wiz-proc", "data")):
        assert dep in trial, dep
    # 重算時讀的是當下的設定：同一組選段，全系統 30 → 1 後預告改講衝突
    pv = demo.dataset_preview("synthetic")
    args = ("range", [0, 300], [], None, pv, 60, None, [], {"mode": "new"}, None, None)
    before = str(ui._golden_preview(*args)[1])
    assert "停機門檻衝突" not in before and "加強檢查不會開" in before  # 前置：300 筆太短，平常會有長度提示
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試：調到不大於取樣間隔")
    after = str(ui._golden_preview(*args)[1])
    assert "停機門檻衝突" in after and "不大於這份資料的取樣間隔" in after
    # 門檻未填、建模方式未定時，不得再接著推論「加強檢查不會開」（行為複驗：兩句互相矛盾）
    assert "加強檢查不會開" not in after
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="policy-refresh", triggered=[{"value": 1}]))
    cleared = str(ui._fwer_try(0, "synthetic", {"range": [0, 300]}, 60, [], [], "舊的試算結果"))
    assert "已清除" in cleared and "停機門檻" in cleared


def test_t28b_building_in_the_wizard_does_not_wipe_the_trial_with_a_false_changed_message(tmp_path, monkeypatch):
    """T28b WHY（程式審查複驗在瀏覽器重現：精靈新線模式按「建立模型」後，試算結果被清掉並顯示「資料源、選段…或停機門檻
    已改變」，但其實什麼都沒改）：建模只讓 wiz-created 改變（這條線剛建好，寫入的就是試算用的第①關的值）。預告可以重算
    說明，但不得重送 golden-spec——那會連帶觸發試算的清除與一句不實的「已改變」。改選段時仍要照常送出（否則建模拿到舊選段）。"""
    from types import SimpleNamespace
    from dash import no_update
    from health_index.deploy import demo
    ui, _reg, _md, _ws = _wizard_env(tmp_path, monkeypatch)
    pv = demo.dataset_preview("synthetic")
    args = ("range", [0, 300], [], None, pv, 60, None, [], {"mode": "new"}, {"id": "a-line"}, None)
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="wiz-created", triggered=[{"value": 1}]))
    assert ui._golden_preview(*args)[2] is no_update
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="golden-range", triggered=[{"value": 1}]))
    assert ui._golden_preview(*args)[2] == {"range": [0, 300]}


def test_t29_line_threshold_block_follows_lines_added_or_deleted(tmp_path, monkeypatch):
    """T29 WHY（行為驗證者實測：刪除產線後表格仍把它列為使用中，新增同名線後仍寫「其他 0 條」，要重新整理才對）：
    「各產線的停機門檻」的內容取自製程登錄；登錄一變（新增、刪除、還原）就要重畫，否則使用者會對已刪除的線改設定、
    或看不到新線。"""
    ui, reg, _md, ws = _wizard_env(tmp_path, monkeypatch)
    assert ("registry-refresh", "data") in _cb_inputs(ui, "policy-panel.children")
    a = AssetStore(reg).create_process(display_name="A line", dataset="synthetic", at=_AT)
    _set_line(ws, a, 240)
    assert "240 分鐘（本線設定）" in str(ui._policy_panel("settings", 0, None, None)[0])
    AssetStore(reg).soft_delete_process("a-line", reason="停用", by="t", at=_AT)
    text = str(ui._policy_panel("settings", 0, None, None)[0])
    assert "已刪除，還原後會恢復使用" in text and "240 分鐘（本線設定）" not in text


def test_t30_default_count_wording_is_not_other_when_no_line_has_its_own_setting(tmp_path, monkeypatch):
    """T30 WHY（行為驗證者：只有 2 條線、兩條都用全系統預設，畫面卻寫「其他 2 條產線用全系統預設」，讓人以為還有另外
    2 條）：「其他」只在上面確實列出了另設門檻的線時才成立；沒有任何線另設時要寫「共 N 條」。"""
    ui, reg, _md, ws = _wizard_env(tmp_path, monkeypatch)
    store = AssetStore(reg)
    a = store.create_process(display_name="A line", dataset="synthetic", at=_AT)
    store.create_process(display_name="B line", dataset="synthetic", at="2026-10-08T10:00:00+08:00")
    text = str(ui._policy_panel("settings", 0, "a-line", None)[0])
    assert "共 2 條產線用全系統預設（目前 30 分鐘）" in text and "其他 2 條" not in text
    _set_line(ws, a, 120)
    text = str(ui._policy_panel("settings", 0, None, None)[0])
    assert "其他 1 條產線用全系統預設（目前 30 分鐘）" in text and "共 1 條" not in text


def test_t31_stop_gap_conflict_has_its_own_status_not_data_source_unavailable(tmp_path, monkeypatch):
    """T31 WHY（行為驗證者：H 線門檻衝突時，產線明細「切換其他製程」卡片寫「○ 資料源不可得（資料源不可得）」、首頁寫
    「無法判斷／先查資料來源與模型載入紀錄」，把人引去查資料來源；真正要改的是這條線的停機門檻）：衝突要有自己的狀態
    文字；真的讀不到資料的線仍要寫資料源不可得（不能一律改名）。"""
    from frontend import fleet
    from frontend import workbench as wb
    from health_index.deploy import demo
    f = _three_minute(None, n=240, freq="h", shift_from=240)
    reg, md, ws, _, _ = _two_lines_on(tmp_path, monkeypatch, f, a_value=240, golden=(0, 120))
    ov = demo.assets_overview(reg, md, workspace_dir=str(ws))
    b = next(x for x in ov["assets"] if x["process_id"] == "b-line")
    assert b["status"] == "data_unavailable" and b["stop_gap_conflict"]
    home = str(wb.overview(ov))
    assert "停機門檻需設定" in home and "先查資料來源與模型載入紀錄" not in home
    # 主按鈕就是「設定這條線的停機門檻」，不再並列一顆把人推去查資料的「檢查資料與模型」（程式審查複驗）；也只出現一次
    assert "檢查資料與模型" not in home and home.count("stopgap-home") == 1
    assert "pg-button primary" in str(wb.stop_gap_button("b-line", "home", primary=True))
    card = str(fleet._line_card(b, False))
    assert "停機門檻需設定" in card and "資料源不可得" not in card
    banner = str(fleet.line_cards(ov, "a-line")[0])
    assert "停機門檻" in banner and "請檢查資料來源" not in banner
    lost = {**{k: v for k, v in b.items() if k != "stop_gap_conflict"}, "unavailable_reason": "資料檔讀不到"}
    ov_lost = {**ov, "assets": [lost if x["process_id"] == "b-line" else x for x in ov["assets"]]}
    assert "先查資料來源與模型載入紀錄" in str(wb.overview(ov_lost)) and "停機門檻需設定" not in str(wb.overview(ov_lost))
    assert "資料源不可得" in str(fleet._line_card(lost, False))
    assert "請檢查資料來源" in str(fleet.line_cards(ov_lost, "a-line")[0])
    # 混合情況（程式審查複驗：這一支沒有測試，改回只寫「請檢查資料來源」的變異會存活）：一條讀不到資料、一條門檻衝突，
    # 總覽列要同時講兩件事——只寫資料來源會漏掉衝突那條；只寫門檻會漏掉讀不到的那條。
    lost_c = {**lost, "process_id": "c-line", "display_name": "C line"}
    ov_mixed = {**ov, "assets": [*ov["assets"], lost_c]}
    mixed = str(fleet.line_cards(ov_mixed, "a-line")[0])
    assert "請檢查資料來源" in mixed and "其中 1 條是停機門檻需設定" in mixed


def test_t32_global_audit_and_save_message_name_the_default_and_the_unit(tmp_path):
    """T32 WHY（行為驗證者：修改紀錄寫「停機門檻〔全系統預設〕：30 → 1」沒有單位，分線項目卻寫「→ 240 分鐘」；全系統
    儲存訊息只寫「停機門檻改為 1 分鐘」，沒說是全系統預設）：有了分線設定後，「停機門檻改為 1 分鐘」會被讀成某條線；
    稽核與訊息要寫明是全系統預設、帶單位（其他規則也要帶單位，才不會把 8 段讀成 8 分鐘）。"""
    from frontend import workbench as wb
    ws = _ws(tmp_path)
    msg = wb.save_policy(ws, "stop_gap_minutes", 1, "王", "測試", 0)
    assert "全系統預設" in msg and "停機門檻" in msg and "1 分鐘" in msg
    wb.save_policy(ws, "fwer_min_cal_windows", 6, "王", "測試", 1)
    audit = policy.read(ws)["audit"]
    assert "停機門檻〔全系統預設〕：30 分鐘 → 1 分鐘" in wb._audit_line(audit[0])
    assert "加強檢查門檻（比較樣本段數）：8 段 → 6 段" in wb._audit_line(audit[1])
    assert "全系統預設" not in wb.save_policy(ws, "acceptance_min_windows", 5, "王", "測試", 2)  # 本來就只有全系統一種


def test_t33_set_line_policy_refuses_a_deleted_line(tmp_path):
    """T33 WHY（設計 §2.6；前一輪存活變異）：已刪除的線不評分，對它改設定沒有意義，還會讓還原後的線突然換門檻而沒人
    察覺；畫面的儲存走 demo.set_line_policy，必須拒絕且不寫檔。"""
    from health_index.deploy import demo
    reg, _recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    AssetStore(reg).soft_delete_process("a-line", reason="停用", by="t", at=_AT)
    with pytest.raises(ValueError, match="已刪除"):
        demo.set_line_policy(reg, ws, "a-line", "stop_gap_minutes", 240, by="王", reason="r", expected_version=0)
    assert not (ws / policy.POLICY_FILE).exists()


def test_t34_duplicate_ids_in_the_registry_are_ambiguous_not_in_use_or_stale(tmp_path):
    """T34 WHY（S11；前一輪存活變異）：登錄裡同一個代號有兩筆時，無法判斷設定屬於哪一條。當成使用中會讓其中一條默默
    套用；當成殘留還會提供「清除」，按了就刪掉可能仍在用的設定。必須列為「無法判斷」、不提供清除。"""
    from frontend import workbench as wb
    _reg, recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    state = _set_line(ws, recs["a-line"], 240)
    twin = {**recs["a-line"], "created_at": "2026-10-09T09:00:00+08:00"}
    view = policy.line_overview(state, [recs["a-line"], twin])
    assert [x["id"] for x in view["ambiguous"]] == ["a-line"] and "無法判斷" in view["ambiguous"][0]["why"]
    assert view["in_use"] == [] and view["stale"] == []
    text = str(wb.policy_panel(state, lines={"options": [], "focus": None, "n_default": 0, "overview": view}))
    assert "無法判斷" in text and "'type': 'policy-line-clear'" not in text


def test_t35_replacing_a_stale_setting_is_recorded_in_the_audit(tmp_path):
    """T35 WHY（設計 §2.5；前一輪存活變異）：新線剛好拿到舊線的代號時，新設定會蓋掉舊線留下的那筆。稽核若不記
    「取代了哪一筆（舊線建立時間、原值）」，舊設定就無聲消失、事後查不到。"""
    from frontend import workbench as wb
    _reg, recs = _registry(tmp_path, "A line")
    ws = _ws(tmp_path)
    _set_line(ws, recs["a-line"], 240)
    newer = {**recs["a-line"], "created_at": "2026-10-09T09:00:00+08:00"}
    last = _set_line(ws, newer, 60)["audit"][-1]
    assert last["replaced_stale"] == {"created_at": recs["a-line"]["created_at"], "value": 240}
    assert last["old"] is None and last["new"] == 60
    assert "取代了已不存在的舊線" in wb._audit_line(last) and "240 分鐘" in wb._audit_line(last)


def test_t36_focus_info_suggests_a_value_only_when_the_line_conflicts(tmp_path, monkeypatch):
    """T36 WHY（設計 §4.1、T22b；前一輪存活變異）：建議值是「這條線目前評不了分」時的提示；能評分的線也顯示建議值，
    使用者會以為現在的設定有問題而照建議改，反而改變了原本正常的判斷。"""
    ui, reg, _md, ws = _wizard_env(tmp_path, monkeypatch)
    b = AssetStore(reg).create_process(display_name="B line", dataset="synthetic", at=_AT)
    ok = ui._line_focus_info(policy.read(ws), b)
    assert "「B line」目前 30 分鐘（全系統預設）" in ok and "建議" not in ok
    policy.update(ws, "stop_gap_minutes", 1, by="王", reason="測試")
    bad = ui._line_focus_info(policy.read(ws), b)
    assert "建議 4 分鐘" in bad and "不會自動套用" in bad


def test_t37_settings_list_callback_shows_each_lines_own_threshold(tmp_path, monkeypatch):
    """T37 WHY（前一輪存活變異：把 _settings_metrics 改成用全系統值，T22 仍過——T22 用手組的資料測清單，沒測到
    callback 的接線）：監控設定的製程清單每列寫的停機門檻，必須是那條線實際用的值與來源。"""
    ui, reg, _md, ws = _wizard_env(tmp_path, monkeypatch)
    store = AssetStore(reg)
    a = store.create_process(display_name="A line", dataset="synthetic", at=_AT)
    store.create_process(display_name="B line", dataset="synthetic", at="2026-10-08T10:00:00+08:00")
    _set_line(ws, a, 120)
    text = str(ui._settings_metrics("settings", 0, "", None))
    assert "停機門檻 120 分鐘（本線設定）" in text and "停機門檻 30 分鐘（全系統預設）" in text


def test_t38_scroll_to_line_block_only_when_the_focus_is_set(tmp_path, monkeypatch):
    """T38 WHY（程式審查：focus 有值時，每次面板重畫——例如儲存、登錄更新——都會再捲回「各產線的停機門檻」，使用者
    正在看別處就被拉走）：只有按「設定這條線的停機門檻」／清單的「改」（policy-line-focus 被設定）時才捲一次。
    clientside 程式在瀏覽器執行，這裡鎖住它的觸發條件與判斷；實際捲動另以瀏覽器確認。"""
    ui, _reg, _md, _ws = _wizard_env(tmp_path, monkeypatch)
    assert ("policy-line-focus", "data") in _cb_inputs(ui, "policy-scroll.data")
    import re
    source = next(s for s in ui.app._inline_scripts if "policy-stopgap-lines" in s)
    # 「這一輪是不是 focus 觸發的」要由 triggered 判斷，而且這個判斷必須真的擋在捲動前面
    flag = re.search(r"var (\w+) = [^;]*triggered[^;]*'policy-line-focus\.data'", source)
    assert flag, source
    guard = re.search(r"if \(([^)]*)\) requestAnimationFrame", source)
    assert guard and flag.group(1) in guard.group(1), source
