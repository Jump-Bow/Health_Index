"""TF-3 即時這一側不誤導（試用優先 A 第一段第 3 批）WHY 測試（Rule 9）。

WHY：(d) 資料管理「套用」的線綁了資料來源後，自動監控拿那份檢查報告的模型評所有產品——一換產品就被報成製程偏移、
叫錯人；同一條線的檢查報告本來就只評宣告的產品（其他產品標 different_product）。升級前就綁好的這種線，舊的評分區段
（epoch）沿用「不排除任何產品」的設定，也要在升級後第一輪改過來。(b) 綁了資料來源的線按「立即檢查這條線」後，同一分頁
下方 5 分鐘內不重算，畫面要叫人按 F5，不能讓人以為檢查沒有結果。
"""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import bundle as bundle_mod, monitor, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore
from health_index.deploy.ingest import SourceCatalog
from health_index.deploy.replay_workspace import ReplayWorkspace
from test_candidate_workspace import APPROVAL, case  # noqa: F401（pytest 夾具）
from test_monitor_stream import _csv, _env, _epochs, _line, _run, _scores, _write
from test_replay_workspace import apply, preview

D_SHIFT = 6.0   # 產品 D 的時段 t 偏高 6 個標準差：只要被評分就一定持續超標


def _applied(case, monkeypatch, role, products=None):
    """資料管理套用的線（D2b），宣告產品 A；role＝套用候選模型或原模型；products＝原模型檔自己記的適用產品（None＝沒記）。
    綁一個有產品欄的資料夾來源。同 test_replay_workspace 的 ready 夾具，多了「先改原模型的適用產品」。"""
    old, frame, imported, root = case
    if products is not None:
        b = bundle_mod.load(str(root / "old.joblib"))
        b.applicable_products = list(products)
        bundle_mod.save(b, str(root / "old.joblib"))
    inputs = imported()
    registry = root / "registry.json"
    content = json.loads(registry.read_text())
    content["processes"][0].update(created_at="fixture-process", deleted=False, dataset="fixture", area="test")
    registry.write_text(json.dumps(content))
    w = ReplayWorkspace(old.root)
    c = w.build_candidate(w.prepare(inputs)["id"], inputs, APPROVAL)
    v = dict(source="candidate:" + c["id"], snapshot_id=inputs["snapshot_id"], start=inputs["compare_start"],
             end=inputs["compare_end"], feature_map={s: s for s in ["p", "t", "f"]}, actor="engineer",
             note="mapping checked", confirmed=True)
    monkeypatch.setattr("health_index.deploy.demo.score_timeline", lambda *a, **kw: dict(
        all_points=[dict(health_index=.91, raw_alarm=False, persisted_alarm=False, status="ok", reasons=[], start=0,
                         end=20, ts="2026-08-01T00:00:00Z", evaluated_at="2026-08-01T00:19:00Z")], window=20))
    r = w.validate(v, registry_path=registry, models_dir=root)
    assert r["declaration"]["product"] == "A"
    apply(w, preview(w, r, root, role=role), root)
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(w.root))
    folder = root / "share"
    folder.mkdir()
    cat = SourceCatalog(w.root)
    mapping = {"timestamp": "time", "features": ["p", "t", "f"], "units": {c: "unitless" for c in "ptf"},
               "timezone": "UTC", "sample_seconds": 60, "machine": "M1", "product_column": "prod", "mode": "steady"}
    spec = cat.save_spec({"kind": "file", "title": "P 線匯出檔",
                          "connection": {"folder": str(folder), "pattern": "L1*.csv",
                                         "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                   "sheet": None}, "settle_seconds": 0},
                          "mapping": mapping}, by="王小明", reason="測試")
    cat.bind_line(registry, "P", spec["id"], machine="M1", start_after=None,
                  contract={"x_columns": ["p", "t", "f"], "units": {c: "unitless" for c in "ptf"}, "sample_seconds": 60,
                            "timezone": "UTC"}, by="王小明", reason="開始自動監控")
    key = monitor.line_key(policy.line_ref(AssetStore(str(registry)).get_process("P")))
    return SimpleNamespace(w=w, root=root, folder=folder, key=key, env=SimpleNamespace(data=str(w.root)),
                           inc=IncidentStore(str(root / "incidents.json")))


def _feed(folder, products, *, start=0, name="L1.csv", seed=5):
    """每分鐘一筆；products＝每列的產品；產品 D 的列 t 偏高 D_SHIFT。"""
    x = np.random.default_rng(seed).normal(size=(len(products), 3))
    prods = np.array(products)
    x[prods == "D", 1] += D_SHIFT
    frame = pd.DataFrame(x, columns=["p", "t", "f"])
    frame.insert(0, "time", pd.date_range("2026-10-01", periods=len(x) + start, freq="min")[start:]
                 .strftime("%Y-%m-%d %H:%M"))
    frame["prod"] = prods
    (folder / name).write_bytes(frame.to_csv(index=False).encode())


def _stored(a, epoch):
    return _scores(a.env, epoch["id"])


@pytest.mark.parametrize("role, products", [("candidate", None), ("reference", None), ("reference", ["A", "D"])],
                         ids=["candidate", "reference", "reference_model_says_A_and_D"])
def test_ttf3_1_applied_line_with_a_source_scores_only_the_declared_product(case, monkeypatch, role, products):
    """T-TF3-1 WHY（TF-3 (d)、R2.1.1-a）：套用的線綁了資料來源，資料流換成產品 D 時，D 的時段不評分、不開待辦——和同一條線
    的檢查報告（只評宣告的產品 A）一致。候選模型與原模型兩種套用線都要；原模型自己記的適用產品是 A、D 時，仍以宣告的
    A 為準（Rule 7 擇定：宣告的產品）。用模型自己的適用產品、或不排除任何產品，D 的大偏移就會開出待辦（叫錯人）。"""
    a = _applied(case, monkeypatch, role, products)
    _feed(a.folder, ["A"] * 60 + ["D"] * 60 + ["A"] * 40)
    rep = monitor.run_once(str(a.root), str(a.w.root))
    assert rep.exit_code == 0, rep.lines
    stream = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert stream and stream[-1]["model"]["kind"] == "workspace"
    assert stream[-1]["settings"]["grades"] == ["A"]
    scores = _stored(a, stream[-1])
    in_d = [s for s in scores if 60 <= s["start"] < 120]
    in_a = [s for s in scores if s["start"] < 60 or s["start"] >= 120]
    assert in_d and all(s["status"] == "not_applicable" for s in in_d), [(s["start"], s["status"]) for s in in_d]
    assert in_a and all(s["status"] != "not_applicable" for s in in_a)
    live = [it for it in a.inc.list() if it["source_mode"] == "stream"]
    assert live == [], [(it["id"], it.get("title")) for it in live]


def test_ttf3_2_applied_line_bound_before_the_upgrade_switches_to_the_declared_product_with_a_note(case, monkeypatch):
    """T-TF3-2 WHY（TF-3 (d)「升級前已綁定的套用線也要生效」、trial_first_plan §6 第 3 點）：自動監控在設定摘要沒變時沿用
    舊 epoch 存的適用產品；升級前綁好的套用線，舊 epoch 存的是「不排除任何產品」。升級後第一輪必須換新 epoch、改成只評
    宣告的產品，並寫一句換區段的說明；已評過的列不重評、舊 epoch 的分數不改寫、升級前開出的待辦不動也不多開（GAP-R2.1.1
    §3.5）。只改 _scorer_grades、不改評分摘要（或每輪重讀、不換 epoch）都會讓這條線繼續評 D、或畫面沒有說明。
    升級前的程式用「評分者沒有宣告的產品」模擬：評分摘要、settings 與真正升級前存下的 epoch 同形（沒有 grades_rule 鍵）。"""
    a = _applied(case, monkeypatch, "candidate")
    _feed(a.folder, ["A"] * 60 + ["D"] * 60, name="L1_1.csv")
    real = monitor._workspace_scorer
    with monkeypatch.context() as m:  # 升級前的程式：評分者沒有產品 → 不排除任何產品、評分摘要沒有規則標記
        m.setattr(monitor, "_workspace_scorer", lambda c, p: {**real(c, p), "product": None})
        assert monitor.run_once(str(a.root), str(a.w.root)).exit_code == 0
    [old] = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert old["settings"]["grades"] is None and "grades_rule" not in old["settings"]
    [before] = [it for it in a.inc.list() if it["source_mode"] == "stream"]  # 升級前拿 A 的模型評 D 開出的待辦
    old_d = [(s["start"], s["status"]) for s in _stored(a, old) if s["start"] >= 60]
    assert old_d and any(st != "not_applicable" for _, st in old_d)
    reached = max(s["end"] for s in _stored(a, old))
    _feed(a.folder, ["D"] * 60 + ["A"] * 40, start=120, name="L1_2.csv")
    rep = monitor.run_once(str(a.root), str(a.w.root))
    assert rep.exit_code == 0, rep.lines
    stream = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert len(stream) == 2 and stream[-1]["settings"]["grades"] == ["A"]
    new = stream[-1]
    assert int(new["start_row"]) == reached == 120  # 從上次評到的位置接著評，已評的不重評
    assert "只評資料管理宣告的產品 A" in (new.get("note") or "") and "不開待辦" in new["note"]
    opening = monitor._epoch_note(new["reason"], new["changes"], new["started_at"], opening=True, mode="stream")
    assert "只評資料管理宣告的產品 A" in opening and "不開待辦" not in opening  # 新開待辦的第一筆歷程不能說「不開待辦」
    assert "只評產品 A" in monitor._mark_text(new)  # 產線頁時間線換區段處的標註
    d_new = [s for s in _stored(a, new) if 120 <= s["start"] < 180]
    assert d_new and all(s["status"] == "not_applicable" for s in d_new), [(s["start"], s["status"]) for s in d_new]
    assert [(s["start"], s["status"]) for s in _stored(a, old) if s["start"] >= 60] == old_d  # 舊分數不改寫
    assert [it["id"] for it in a.inc.list() if it["source_mode"] == "stream"] == [before["id"]]  # 不重開、不多開


def test_ttf3_3_lines_scored_by_their_own_model_keep_their_epoch(tmp_path, monkeypatch):
    """T-TF3-3 WHY（TF-3 (d) 只對套用的線加規則標記）：建模精靈建的線（用自己的現役模型評）評分範圍沒有變，升級後不能
    因為多了標記而換 epoch（換 epoch 會從游標往前重算 k−1 段的連續計數、產線頁時間線多一個沒有內容的「評分設定改變」）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 120)))
    with monkeypatch.context() as m:
        m.setattr(monitor, "APPLIED_GRADES_RULE", "before_tf3", raising=False)
        assert _run(env).exit_code == 0
    _write(line.folder, _csv(range(0, 180)))
    assert _run(env).exit_code == 0
    stream = [e for e in _epochs(env, line.key) if e["mode"] == "stream"]
    assert len(stream) == 1 and "grades_rule" not in stream[0]["settings"]


def test_ttf3_4_check_now_on_a_bound_line_says_to_press_f5(case, monkeypatch):
    """T-TF3-4 WHY（TF-3 (b)、試用指南 1.3 第 16 條）：綁了資料來源的線按「立即檢查這條線」後，下方「完整趨勢與逐段證據」
    5 分鐘內不重算，同一分頁看到的還是舊的；回饋要叫人按 F5，不能只說「已檢查」讓人以為結果就在下面。"""
    from frontend import demo_app as ui
    a = _applied(case, monkeypatch, "candidate")
    _feed(a.folder, ["A"] * 60)
    reg, inc = str(a.root / "registry.json"), str(a.root / "incidents.json")
    for k, v in (("_MODELS_DIR", str(a.root)), ("_REGISTRY", reg), ("_INCIDENTS", inc), ("_DATA_DIR", str(a.w.root))):
        monkeypatch.setattr(ui, k, v)
    msg = str(ui._monitor_check_now(1, {"process_id": "P", "offline_binding": True}))
    assert "已檢查這條線" in msg and "5 分鐘內不重算" in msg and "按 F5 重新整理" in msg, msg


def test_ttf3_5_applied_version_without_a_declared_product_is_a_line_error_not_all_products():
    """T-TF3-5 WHY（Rule 12、TF-3 (d)）：讀不到宣告的產品就不知道該評哪些時段；不能退回「不排除任何產品」默默評下去
    （那正是要修的叫錯人）。這條線本輪記錯誤、不評分（_process_line 把 ValueError 轉成這條線的設定錯誤）。"""
    view = {"binding": {"id": "b1", "revision": 1, "evidence": None},
            "report": {"artifacts": {"reference": {"path": "m.joblib"}}, "declaration": {"feature_map": None}}}
    c = SimpleNamespace(ws=SimpleNamespace(current=lambda _reg, _pid: view, root=Path("ws")), registry="registry.json")
    with pytest.raises(ValueError, match="宣告的產品"):
        monitor._workspace_scorer(c, {"id": "P"})


def test_ttf3_6_bound_line_rolled_back_to_the_original_version_keeps_scoring(case, monkeypatch):
    """T-TF3-6 WHY（TF-3 (d) 不得造成退步）：回退到 r0（首次切換前的原登錄版本快照）的線，檢查報告是快照紀錄，本來就沒有
    宣告的產品。這種線又綁了資料來源時，照舊用原登錄模型評分（評分範圍＝原模型自己的適用產品，與本批之前相同），
    不能因為讀不到宣告就整條停評，也不加規則標記（升級後不換 epoch）。"""
    a = _applied(case, monkeypatch, "candidate")
    registry = a.root / "registry.json"
    r0 = a.w.history(registry, "P")[-1]
    assert r0["revision"] == 0 and r0["evidence"]["kind"] == "baseline"
    back = a.w.prepare_change(registry, a.root, rollback_id=r0["id"])
    a.w.commit_change(back["id"], registry, a.root, dict(actor="engineer", note="回退到原登錄版本", confirmed=True,
                                                         ack_time_regression=True))
    _feed(a.folder, ["A"] * 60)
    rep = monitor.run_once(str(a.root), str(a.w.root))
    assert rep.exit_code == 0, rep.lines
    stream = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert stream and stream[-1]["model"]["kind"] == "workspace" and "grades_rule" not in stream[-1]["settings"]
    scored = _stored(a, stream[-1])
    assert scored and all(s["status"] != "not_applicable" for s in scored), [(s["start"], s["status"]) for s in scored]
