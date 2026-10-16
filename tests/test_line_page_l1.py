"""畫面流程定稿 L1：產線明細與異常證據合併成一頁（產線頁）——WHY 測試（Rule 9）。

WHY：原本一條產線的資料被拆成「產線明細」與「異常證據」兩整頁，各自從頭回播一次（每次約 10 秒）；進異常證據頁時整頁
鎖住 10 秒；每 60 秒自動刷新會讓產線明細整塊消失、展開的區塊被收起；精靈「查看健康指標」看的是待啟用版本卻沒寫清楚；
套用線（資料管理套用的版本）兩份相同的使用版本區塊、id 重複。合併後：

- 上方摘要只讀首頁同一份 asset（不重算時間線），下方完整趨勢只算一次、只有那一塊在轉圈，不鎖整頁；
- 5 分鐘內切回同一條線、同一個模型不重算；計算中點時間線不會對到上一條線的結果；
- 每 60 秒只讀「簽名」，資料沒變就不重畫；
- 四種線（靜態、即時、套用、套用＋來源）合併後全樹 id 不重複，使用版本區塊恰好一份；
- 換線回來的判定在正式畫面恰好出現一次（含待辦欄），摘要照樣顯示「換線回來觀察中」；
- 被移除的頁面與按鈕不再出現在畫面字串與操作手冊。

這些測試在下列任一情況回來時必須失敗：摘要又呼叫 score_timeline／live_realtime；只看一條線卻評全廠；進線就整頁鎖；
切回同一條線又重算；tick 仍是產線明細的 Input；使用版本區塊畫兩次或 id 重複；精靈預覽冒充現役；計算中下鑽到舊結果；
換線回來區塊消失或出現兩次；畫面或手冊又出現「產線明細」「查看異常證據與完整趨勢」等舊說法。

設計：scratchpad p1/uiflow/design_final.md §2.1–§2.5、§2.8、§8.5、§8.11（docs/handoff/designs/p1/uiflow_design_final.md）。
"""
import ast
import datetime as _dt
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import dcc, html, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui, fleet, workbench as wb
from health_index.deploy import demo, monitor, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore
from health_index.deploy.ingest import SourceCatalog
from test_candidate_workspace import case  # noqa: F401（pytest 夾具，ready 依賴它）
from test_replay_workspace import apply, preview, ready  # noqa: F401（pytest 夾具）

_ROOT = Path(__file__).resolve().parents[1]
_AT = "2026-07-06T10:00:00+08:00"
# conftest 已把資料夾指到暫存目錄；這裡再確認一次（本檔會 import demo_app、建工作區）
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))


# ---------------------------------------------------------------- 共用工具

def _ids(node):
    found = []
    if isinstance(node, Component):
        value = getattr(node, "id", None)
        if value is not None:
            found.append(json.dumps(value, sort_keys=True) if isinstance(value, dict) else value)
        found += _ids(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            found += _ids(child)
    return found


def _text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return "".join(_text(c) for c in node)
    return _text(getattr(node, "children", None))


def _find(node, kind) -> list:
    out = []
    if isinstance(node, (list, tuple)):
        for c in node:
            out += _find(c, kind)
        return out
    if isinstance(node, kind):
        out.append(node)
    children = getattr(node, "children", None)
    if children is not None and not isinstance(children, (str, int, float)):
        out += _find(children, kind)
    return out


class _FakeApp:
    def __init__(self):
        self.fns = {}

    def callback(self, *args, **kwargs):
        def deco(fn):
            self.fns[fn.__name__] = fn
            return fn
        return deco

    def clientside_callback(self, *args, **kwargs):
        return None


def _point_ui(monkeypatch, reg, md, inc, ws):
    for k, v in (("_MODELS_DIR", md), ("_REGISTRY", reg), ("_INCIDENTS", inc), ("_DATA_DIR", ws)):
        monkeypatch.setattr(ui, k, str(v))


def _fleet_app(reg, md, inc, ws):
    app = _FakeApp()
    fleet.register(app, registry_path=str(reg), models_dir=str(md), incidents_path=str(inc), workspace_dir=str(ws))
    return app


def _callbacks():
    return {c["callback"].__name__: c for c in ui.app.callback_map.values() if c.get("callback")}


def _boom(*_a, **_k):
    raise AssertionError("合併頁的摘要不得重算時間線")


@pytest.fixture(scope="module")
def line(tmp_path_factory):
    """synthetic 線（有兩次換產品回來），經使用者流程建模並啟用 v1。"""
    d = tmp_path_factory.mktemp("l1line")
    reg, md, inc, ws = str(d / "registry.json"), str(d), str(d / "incidents.json"), d / "ws"
    ws.mkdir()
    p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    demo.activate_model_for_process(reg, md, str(ws), r["model"]["id"], by="王工", at=_AT)
    rec = next(m for m in demo.model_history(reg, p["id"])["models"] if m["id"] == r["model"]["id"])
    return SimpleNamespace(reg=reg, md=md, inc=inc, ws=str(ws), pid=p["id"], rec=rec,
                           bundle_path=os.path.join(md, rec["path"]))


# ---------------------------------------------------------------- T-U10：延後摘要不重算

def test_tu10_deferred_detail_never_replays_and_has_no_second_page_buttons(line, monkeypatch):
    """T-U10 WHY：合併頁只算一次——上方摘要不得呼叫 score_timeline／live_realtime（原本兩頁各算 10 秒）；
    「查看異常證據與完整趨勢」（open-model）與「查看與處理此製程事件」都不該再出現（沒有另一頁可去，待辦由分頁取代）。"""
    monkeypatch.setattr(demo, "score_timeline", _boom)
    monkeypatch.setattr(fleet, "live_realtime", _boom)
    d = fleet.line_detail_data(line.reg, line.md, line.inc, line.pid, with_timeline=False, workspace_dir=line.ws)
    assert d["realtime"].get("deferred") is True
    panel = fleet.detail_panel(d)
    ids = _ids(panel)
    assert not [i for i in ids if "open-model" in str(i)]
    assert "查看與處理此製程事件" not in _text(panel) and "查看異常證據與完整趨勢" not in _text(panel)
    assert "下方" in _text(panel) and not _find(panel, dcc.Graph)  # 摘要不畫逐窗圖，指向下方完整趨勢
    # 相容路徑（with_timeline=True，T-R14 仍用）也不再放 open-model 按鈕
    p = dict(id="A", display_name="process A", dataset="synthetic", area=None, deleted=False)
    old = dict(model_info=dict(process=p, models=[], incidents=[], audit=[]), alarms=[],
               realtime=dict(points=[], current_status="alarm", current_health=.2, n_alarms=0, has_y_mapping=False))
    assert not [i for i in _ids(fleet.detail_panel(old)) if "open-model" in str(i)]
    assert "_open_model" not in _callbacks() and not hasattr(ui, "_open_model")


# ---------------------------------------------------------------- T-U11：三處一致

def test_tu11_summary_matches_home_asset_and_evidence_matches_summary(line, monkeypatch):
    """T-U11 WHY（P0-9 三處一致）：合併後不能退化成「摘要一套、證據一套」——摘要的燈號、健康度、待確認、資料時間就是
    首頁那一份 asset；下方完整時間線最後一段的持續告警與 asset 相同。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    ov = demo.assets_overview(line.reg, line.md, incidents_path=line.inc, workspace_dir=line.ws)
    asset = next(a for a in ov["assets"] if a["process_id"] == line.pid)
    rt = fleet.line_detail_data(line.reg, line.md, line.inc, line.pid, with_timeline=False,
                                workspace_dir=line.ws)["realtime"]
    assert (rt["current_status"], rt["current_health"], rt["pending"], rt["evidence_time"]) == \
        (asset["status"], asset["health"], asset["pending"], asset["evidence_time"])
    summary = _text(fleet._realtime_view(rt))
    assert wb.hi3(asset["health"]) in summary and fleet._STATUS[asset["status"]][0] in summary
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    pts = ui._run_view("fleet", bundle, None, 60, None)[3]
    assert pts and pts[-1]["persisted_alarm"] == asset["alarm"]


# ---------------------------------------------------------------- T-U12：60 秒刷新只讀簽名

def test_tu12_tick_only_redraws_when_the_line_signature_changes(line, tmp_path, monkeypatch):
    """T-U12 WHY（報告 U3）：每分鐘刷新原本整段重評、整塊消失 10–18 秒、展開的模型資訊被收起。改成 tick 只算簽名：
    沒變 → no_update（產線摘要根本不會被觸發）；新開一件待辦 → 簽名改變才重畫；簽名只讀、不評分；重畫時舊內容半透明
    留著（Loading 的 overlay 可見）。"""
    inc = str(tmp_path / "incidents.json")  # 自己的待辦檔：不動模組共用那條線的待辦
    app = _fleet_app(line.reg, line.md, inc, line.ws)
    tick = app.fns["_fleet_tick"]
    monkeypatch.setattr(demo, "score_timeline", _boom)
    monkeypatch.setattr(demo, "_score_current", _boom)
    sig = tick(1, line.pid, "fleet", None)
    assert isinstance(sig, str) and sig
    assert tick(2, line.pid, "fleet", sig) is no_update
    assert tick(3, line.pid, "events", sig) is no_update  # 不在產線頁不算
    it = IncidentStore(inc).open_incident(product=line.pid, window=[0, 60], health=.3, confidence=.9, top_cause="x1")
    new = tick(4, line.pid, "fleet", sig)
    assert isinstance(new, str) and new != sig
    IncidentStore(inc).ack(it.id, by="王小明")  # 有人認領（狀態改變）也要重畫
    assert tick(5, line.pid, "fleet", new) not in (no_update, new)
    cbs = _callbacks()
    inputs = {i["id"] for i in cbs["_fleet_detail"]["inputs"]}
    assert "tick" not in inputs and "fleet-detail-sig" in inputs
    assert {i["id"] for i in cbs["_fleet_tick"]["inputs"]} >= {"tick"}
    loading = [x for x in _find(fleet.layout(), dcc.Loading) if "fleet-detail" in _ids(x)]
    assert len(loading) == 1
    assert loading[0].overlay_style["visibility"] == "visible" and loading[0].delay_show >= 500


def test_tu12_monitor_rounds_without_new_data_keep_the_signature(tmp_path, monkeypatch):
    """T-U12 WHY（驗證者第 1 輪指出）：自動監控每一輪都會改寫這條線紀錄的執行時間與編號（updated_at、last.at、
    last.run_id、last.ingest_run_id）與本輪的收資料統計。簽名若連這些一起算，排程一開（預設 5 分鐘一輪），沒有任何新資料
    摘要也每輪重畫、展開的模型資訊每輪被收起——§2.5「資料沒變就不重畫」只在沒開自動監控時成立。
    簽名只算真的會改變畫面的內容：收到新資料（評到哪、資料到哪、段數）要變；開新待辦要變；自動監控停擺（燈號轉灰色
    「過期」）也要變；沒有新資料的一輪不變。"""
    import sqlite3
    from datetime import datetime, timedelta, timezone

    from test_monitor_stream import _csv, _env, _line, _run, _write
    env = _env(tmp_path, monkeypatch)
    ln = _line(env, "A 線")
    pid = ln.p["id"]

    def sig():
        return fleet.line_signature(env.reg, env.incidents, env.data, env.models, pid)

    _write(ln.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    first = sig()
    assert _run(env).exit_code == 0                      # 沒有新資料的一輪
    assert sig() == first
    _write(ln.folder, _csv(range(0, 90)))                # 收到新資料（正常）
    assert _run(env).exit_code == 0
    more = sig()
    assert more != first
    assert _run(env).exit_code == 0
    assert sig() == more
    assert not env.inc.list(product=pid)
    _write(ln.folder, _csv(range(0, 150), drift=range(90, 150)))  # 持續偏移 → 自動監控開新待辦
    assert _run(env).exit_code == 0
    assert env.inc.list(product=pid)
    alarmed = sig()
    assert alarmed != more
    assert _run(env).exit_code == 0
    assert sig() == alarmed

    def age(minutes):  # 把這條線紀錄的更新時間往前調：模擬自動監控之後再也沒有執行
        con = sqlite3.connect(os.path.join(env.data, "catalog.sqlite3"))
        try:
            at = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
            con.execute("UPDATE monitor_lines SET updated_at=? WHERE line_key=?", (at, ln.key))
            con.commit()
        finally:
            con.close()
    age(1)
    assert sig() == alarmed                              # 還沒停擺：更新時間不同也不重畫
    age(24 * 60)
    assert sig() != alarmed                              # 停擺 → 首頁燈號轉灰色「過期」，摘要要跟著重畫


def test_tu12_collect_only_line_signature_changes_only_when_new_data_arrives(tmp_path, monkeypatch):
    """T-U12 WHY（驗證者第 2 輪指出）：綁了資料來源、還沒有現役模型的線，自動監控只收資料（使用者累積資料、準備建第一個
    模型時的正常狀態）。這種線的紀錄沒有評到哪／資料到哪／段數，燈號與文字也固定是「只收資料」——會變的只有資料來源的
    「已收到 <時間>」。簽名若不算它，收了新資料產線頁也永遠不重畫，資料來源卡停在舊時間（比 L1 之前每 60 秒重畫還差），
    違反 §2.5「收了新資料就會變」。沒有新資料的一輪仍然不能變（否則排程每輪都重畫、展開的區塊被收起）。"""
    from test_monitor_stream import _csv, _env, _line, _run, _write
    env = _env(tmp_path, monkeypatch)
    ln = _line(env, "B 線", model=None)
    pid = ln.p["id"]

    def sig():
        return fleet.line_signature(env.reg, env.incidents, env.data, env.models, pid)

    _write(ln.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    first = sig()
    assert _run(env).exit_code == 0                      # 沒有新資料的一輪
    assert sig() == first
    _write(ln.folder, _csv(range(0, 120)))               # 收到新資料
    assert _run(env).exit_code == 0
    more = sig()
    assert more != first
    assert _run(env).exit_code == 0
    assert sig() == more

    # 收資料失敗的輪次（連不上、設定錯）與退避略過的輪次交替時，前者可能沒讀到「已收到哪裡」（None）、後者從資料流游標讀到——
    # 那段期間不可能收到新資料，簽名不能因此每次交替都變（成敗本身已由 last.ok 反映）。
    st = monitor.status(env.models, env.data)
    rec = st["lines"][ln.key]
    failed = {**rec, "last": {**rec["last"], "ok": False, "stage": "source"},
              "source": {**rec["source"], "watermark": None, "newest_data_ts": None}}
    skipped = {**failed, "source": dict(rec["source"])}
    assert (fleet._monitor_signature(failed, st.get("interval_minutes"))
            == fleet._monitor_signature(skipped, st.get("interval_minutes")))


# ---------------------------------------------------------------- T-U13：精靈預覽標版本

def test_tu13_wizard_preview_says_which_version_and_line_switch_returns_to_current(tmp_path, monkeypatch):
    """T-U13 WHY：精靈「查看健康指標」看的是待啟用 v2，上方摘要卻是現役 v1——同一頁兩個模型要講清楚；預覽不能一直冒充
    現役：同頁換線再換回，要回到現役版本。"""
    reg, md, inc, ws = str(tmp_path / "registry.json"), str(tmp_path), str(tmp_path / "incidents.json"), tmp_path / "ws"
    ws.mkdir()
    _point_ui(monkeypatch, reg, md, inc, ws)
    p = demo.create_process(reg, display_name="預覽線", dataset="synthetic", at=_AT)
    r1 = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    demo.activate_model_for_process(reg, md, str(ws), r1["model"]["id"], by="王工", at=_AT)
    r2 = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    other = demo.create_process(reg, display_name="另一條", dataset="synthetic", at=_AT)
    v2 = r2["model"]
    preview_bundle = {"bundle_path": os.path.join(md, v2["path"]), "dataset": "synthetic", "process_id": p["id"],
                      "display_name": "預覽線", "model_id": v2["id"]}
    assert ui._built_results(1, preview_bundle) == (preview_bundle, "fleet", p["id"])
    status = _text(ui._run_view("fleet", preview_bundle, None, 60, None)[0])
    assert "待啟用 v2" in status and "現役 v1" in status
    summary = _text(fleet.detail_panel(fleet.line_detail_data(reg, md, inc, p["id"], with_timeline=False,
                                                              workspace_dir=str(ws))))
    assert "現役 v1" in summary
    app = _fleet_app(reg, md, inc, ws)
    monkeypatch.setattr(fleet, "ctx", SimpleNamespace(triggered_id={"type": "fleet-open", "pid": other["id"]},
                                                      triggered=[{"value": 1}]))
    pid_b, bundle_b = app.fns["_fleet_select"]([1], [], preview_bundle)
    assert pid_b == other["id"] and bundle_b is None  # 另一條沒有現役模型
    monkeypatch.setattr(fleet, "ctx", SimpleNamespace(triggered_id={"type": "fleet-open", "pid": p["id"]},
                                                      triggered=[{"value": 1}]))
    pid_a, bundle_a = app.fns["_fleet_select"]([1], [], bundle_b)
    assert pid_a == p["id"] and bundle_a["model_id"] == r1["model"]["id"] and bundle_a != preview_bundle
    status = _text(ui._run_view("fleet", bundle_a, None, 60, None)[0])
    assert "待啟用" not in status and "現役 v1" in status


# ---------------------------------------------------------------- T-U16：四種線

def _page(app, pid, reg, md, ws, *, actor="王小明"):
    detail = app.fns["_fleet_detail"](pid, 0, "sig", "fleet", 0, None, actor)
    bundle = fleet.line_bundle(str(reg), str(md), str(ws), pid)
    status = ui._run_view("fleet", bundle, None, 60, None)[0]
    return detail, status


def _assert_one_page(detail, status):
    every = _ids(ui.app.layout) + _ids(detail) + _ids(status)
    dup = {i for i in every if every.count(i) > 1}
    assert not dup, dup
    return every


def test_tu16_static_line_merged_page_has_unique_ids(line, monkeypatch):
    """T-U16 WHY（靜態線）：合併後摘要與完整趨勢在同一頁，重複 id 會讓 Dash 報錯、ALL 輸入對不準。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    detail, status = _page(_fleet_app(line.reg, line.md, line.inc, line.ws), line.pid, line.reg, line.md, line.ws)
    every = _assert_one_page(detail, status)
    assert not [i for i in every if "rv-bound-export" in str(i)]


def test_tu16_live_line_merged_page_has_unique_ids(tmp_path, monkeypatch):
    """T-U16 WHY（即時線）：證據區讀自動監控已存的分數；合併後 id 仍不重複，摘要不呼叫 live_realtime。"""
    from test_monitor_stream import _csv, _env, _line, _run, _write
    env = _env(tmp_path, monkeypatch)
    ln = _line(env, "即時線")
    _write(ln.folder, _csv(range(0, 60), drift=range(40, 60)))
    assert _run(env).exit_code == 0
    _point_ui(monkeypatch, env.reg, env.models, env.incidents, env.data)
    monkeypatch.setattr(fleet, "live_realtime", _boom)
    app = _fleet_app(env.reg, env.models, env.incidents, env.data)
    detail, status = _page(app, ln.p["id"], env.reg, env.models, env.data)
    _assert_one_page(detail, status)
    assert "即時資料流" in _text(status)


def _workspace_line(ready, root_incident=True):
    w, v, root, _inputs, _c = ready
    r = w.validate(v, registry_path=root / "registry.json", models_dir=root)
    apply(w, preview(w, r, root), root)
    inc = root / "incidents.json"
    if root_incident:
        store = IncidentStore(str(inc))
        it = store.open_incident(product="P", window=[0, 20], health=.3, confidence=.9, top_cause="t")
        data = json.loads(inc.read_text(encoding="utf-8"))
        for item in data["incidents"] if isinstance(data, dict) else data:
            if item["id"] == it.id:
                item["direction"] = {"variable": "t", "z": 3.2, "text": "t 約高於正常 3.2 個波動"}
        inc.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return w, root, inc


def test_tu16_applied_line_draws_the_version_panel_once_and_lists_alarms(ready, monkeypatch):
    """T-U16 WHY（套用線）：原本產線明細與證據頁各畫一份使用版本區塊（id 重複），而且產線明細看不到這條線的待辦。
    合併後使用版本區塊恰好一份（在下方證據區），上方要有告警列、寫出主因與偏高或偏低。"""
    w, root, inc = _workspace_line(ready)
    reg = root / "registry.json"
    _point_ui(monkeypatch, reg, root, inc, w.root)
    detail, status = _page(_fleet_app(reg, root, inc, w.root), "P", reg, root, w.root)
    every = _assert_one_page(detail, status)
    assert len([i for i in every if "rv-bound-export" in str(i)]) == 1
    assert len([i for i in every if '"type": "ui-validation"' in str(i)]) == 1
    top = _text(detail)
    assert "t 約高於正常 3.2 個波動" in top and "t" in top and IncidentStore(str(inc)).list(product="P")[0]["id"] in top
    # 期望值改變（L4，devlog 2026-10-14 L3）：告警列下的指路原本暫寫「資料管理 → 驗證與使用版本」（要先離開這條線、再重選
    # 一次產線）；L4 有了「模型與版本」分頁與步驟條後改指那裡（按「去驗證」直接帶這條線過去）
    assert "「模型與版本」分頁" in top and "資料管理 → 驗證與使用版本" not in top


def test_tu16_applied_line_with_a_source_draws_the_version_panel_on_top(ready, monkeypatch):
    """T-U16 WHY（套用＋綁來源，D2b）：證據區走即時資料流、不畫使用版本區塊，所以上方要畫一份——仍然恰好一份。"""
    w, root, inc = _workspace_line(ready, root_incident=False)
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
    assert monitor.run_once(str(root), str(w.root)).exit_code == 0
    reg = root / "registry.json"
    _point_ui(monkeypatch, reg, root, inc, w.root)
    detail, status = _page(_fleet_app(reg, root, inc, w.root), "P", reg, root, w.root)
    every = _assert_one_page(detail, status)
    assert len([i for i in every if "rv-bound-export" in str(i)]) == 1
    assert [i for i in _ids(detail) if "rv-bound-export" in str(i)]  # 這一份在上方
    assert "即時資料流" in _text(status)
    top = _text(detail)
    assert IncidentStore(str(inc)).list(product="P")[0]["id"] in top  # 自動監控開的待辦列在上方


# ---------------------------------------------------------------- T-U17：不鎖整頁、切回不重算

def test_tu17_evidence_area_never_locks_the_page_and_is_not_recomputed_on_return(line, monkeypatch):
    """T-U17 WHY：進線、切分頁原本整頁鎖 10 秒；切回同一條線又重算 10 秒。合併後證據區沒有整頁鎖；同一條線、同一個
    模型 5 分鐘內再觸發只回 no_update（score_timeline 拋例外也沒關係）；回到同一條線不重寫 bundle-store。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    # 鎖整頁的設定（running=）只存在 app._callback_list；callback_map 的項目沒有 running 鍵（驗證者第 1 輪指出：讀
    # callback_map 永遠是空的，把 running=wb.busy_controls(...) 加回 _run_view 這條也照樣綠）。
    owners = [c for c in ui.app._callback_list if "run-key.data" in c["output"]]
    assert len(owners) == 1 and "timeline.figure" in owners[0]["output"]
    running = owners[0].get("running") or {}
    assert not [k for part in running.values() for k in (part or {}) if "ui-busy-" in k]
    assert not running  # 證據區沒有任何 running（整頁鎖、按鈕停用都不要）
    assert "replay" not in wb.BUSY_OPERATIONS
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    out = ui._run_view("fleet", bundle, None, 60, None)
    key = out[4]
    assert key["key"] == wb.run_key(bundle) and "算於" in _text(out[0])
    monkeypatch.setattr(demo, "score_timeline", _boom)
    assert ui._run_view("fleet", bundle, None, 60, key) == (no_update,) * 5      # 切回：不重算
    assert ui._run_view("events", bundle, None, 60, key) == (no_update,) * 5     # 不在產線頁：不清空、不算
    assert ui._run_view("events", {"process_id": "別條線"}, None, 60, None) == (no_update,) * 5  # 沒算過也不算
    stale = dict(key, at=time.time() - 301)
    monkeypatch.setattr(ui, "_run", lambda *a: ("重算了", None, None, [], ))
    assert ui._run_view("fleet", bundle, None, 60, stale)[0] is not no_update     # 超過 5 分鐘才重算
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id={"type": "ui-line", "pid": line.pid},
                                                   triggered=[{"value": 1}]))
    # 期望值改變（L2 §2.6）：_open_line 多一個 Input（分頁列「趨勢與異常」line-tab），Dash 依 Inputs 再 States 傳參數，
    # 第二個參數變成分頁按鈕的點擊數；意圖不變——回到同一條線不重寫 bundle-store、換線才寫。
    assert ui._open_line([1], None, bundle) == ("fleet", line.pid, no_update)
    assert ui._open_line([1], None, None)[2] == bundle


def test_tu17b_five_minute_reuse_counts_from_when_the_result_was_ready(monkeypatch):
    """A9 H2 WHY：「5 分鐘內回到這條線不重算」原本從**開始算**的那一刻起算。10 條大線時第一次算要 4～7 分鐘（檢查點 2：
    259～428 秒，其中 4 條超過 5 分鐘）；超過的那幾條畫出來時就已過了 5 分鐘，之後從首頁點回同一條線一定整頁重算
    （檢查點 2 實測 426 秒；同樣大的檔在第一次只算 3 分鐘時，點回只要 3 秒）。要從**算完**的那一刻起算：算了 7 分鐘的結果，算完 1 分鐘後點回不重算；畫面上的「算於」也寫算完的時間，和
    「5 分鐘內回到這條線不重算」對得上；算完超過 5 分鐘照舊重算（不是永遠不重算）。run-key 的時間改回從開始算時，
    這個測試必須失敗。用假時鐘，不真的等 5 分鐘。"""
    clock = {"now": _dt.datetime(2026, 10, 16, 10, 0)}

    class _Clock(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock["now"]

    def _slow_run(*_a):
        clock["now"] += _dt.timedelta(minutes=7)  # 第一次算超過 5 分鐘（S22a 實測 428 秒）
        return "第一次", None, None, []

    monkeypatch.setattr(ui, "_dt", SimpleNamespace(datetime=_Clock))
    monkeypatch.setattr(ui, "_run", _slow_run)
    out = ui._run_view("fleet", None, None, 60, None)
    assert "算於 10:07" in _text(out[0]), _text(out[0])
    clock["now"] += _dt.timedelta(minutes=1)  # 算完 1 分鐘後從首頁點回同一條線
    monkeypatch.setattr(ui, "_run", _boom)
    assert ui._run_view("fleet", None, None, 60, out[4]) == (no_update,) * 5
    clock["now"] += _dt.timedelta(minutes=5)  # 算完已超過 5 分鐘
    monkeypatch.setattr(ui, "_run", lambda *a: ("重算了", None, None, []))
    assert ui._run_view("fleet", None, None, 60, out[4])[0] is not no_update


# ---------------------------------------------------------------- T-U18：換線回來在正式畫面恰好一次

def test_tu18_reentry_block_appears_once_on_the_merged_page(line, monkeypatch):
    """T-U18 WHY：T-R14 只守相容路徑（with_timeline=True）；正式畫面上換線回來的判定若消失或出現兩次，要有測試會紅。
    判定與 score_timeline 的 reentries 相同、表格有「待辦」欄；摘要不放判定，但照樣顯示 C1 的「換線回來觀察中」。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    real = demo._reentry_watch_safe

    def watch(b, frame, w, stop, extra, **kw):
        real(b, frame, w, stop, extra, **kw)
        extra["reentry_watch"] = {"text": "換線回來觀察中：回來後還沒有完整時段（0 個）"}
    monkeypatch.setattr(demo, "_reentry_watch_safe", watch)
    detail, status = _page(_fleet_app(line.reg, line.md, line.inc, line.ws), line.pid, line.reg, line.md, line.ws)
    titles = [x for x in _find([detail, status], html.Div) if x.children == wb.REENTRY_TITLE]
    assert len(titles) == 1 and wb.REENTRY_TITLE not in _text(detail)  # 恰好一份，在下方證據區
    assert "換線回來觀察中：回來後還沒有完整時段（0 個）" in _text(detail)
    tl = demo.score_timeline(line.bundle_path, "synthetic", window=None, stop_gap_minutes=30,
                             acceptance=line.rec.get("acceptance"), activation_mode=line.rec.get("activation_mode"))
    assert tl["reentries"]
    tables = [t for t in _find(status, html.Table) if "回來的時間" in _text(t)]
    assert len(tables) == 1 and "待辦" in _text(tables[0].children[0])
    assert all(it["label_short"] in _text(tables[0]) for it in tl["reentries"])


# ---------------------------------------------------------------- T-U19：只評這一條線

def test_tu19_overview_for_one_line_scores_only_that_line(tmp_path, monkeypatch):
    """T-U19 WHY：延後摘要原本每次評全廠（0.55 秒 × 線數）；only=pid 只評這一條，結果與全廠版逐欄相同，而且不記錄
    身分集合（只看一條線時不能把其他線當成消失）。"""
    reg, md, inc, ws = str(tmp_path / "registry.json"), str(tmp_path), str(tmp_path / "incidents.json"), tmp_path / "ws"
    ws.mkdir()
    m = demo.build_and_save_model("synthetic", models_dir=md, created_at="t", window=60, product="l1")
    pids = []
    for name in ("甲", "乙", "丙"):
        p = demo.create_process(reg, display_name=name, dataset="synthetic", at=_AT)
        AssetStore(reg).record_build(p["id"], path="l1.joblib", dataset="synthetic", golden_range=[0, 300],
                                     fingerprint_hi=m["fingerprint_hi"], has_y_health=False, acceptance=None,
                                     by="t", at=_AT)
        pids.append(p["id"])
    full = demo.assets_overview(reg, md, incidents_path=inc, workspace_dir=str(ws))
    calls = []
    real = demo._score_current
    monkeypatch.setattr(demo, "_score_current", lambda *a, **k: calls.append(1) or real(*a, **k))
    from health_index.deploy import storage
    monkeypatch.setattr(storage, "remember", _boom)
    only = demo.assets_overview(reg, md, incidents_path=inc, workspace_dir=str(ws), only=pids[1])
    assert len(calls) == 1 and [a["process_id"] for a in only["assets"]] == [pids[1]]
    assert only["assets"][0] == next(a for a in full["assets"] if a["process_id"] == pids[1])


# ---------------------------------------------------------------- T-U20：計算中不下鑽舊結果

def test_tu20_clicking_while_the_new_line_is_computing_does_not_drill_into_the_old_result(line, monkeypatch):
    """T-U20 WHY：計算中舊圖還在（被半透明遮住），點到的是上一條線的點；這時下鑽會拿新線的 bundle 算舊線的列號。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    click = {"points": [{"x": "2026-01-01", "customdata": [None, None, None, None, 0, 60]}]}
    monkeypatch.setattr(demo, "window_detail", _boom)
    for run in (None, {"key": wb.run_key({"process_id": "其他線"}), "at": time.time()}):
        out = ui._detail(click, "operator", bundle, "synthetic", 60, [], run)
        assert "還在計算" in _text(out), run
    calls = []
    monkeypatch.setattr(demo, "window_detail", lambda *a, **k: calls.append(a) or {"status": "unavailable",
                                                                                     "verdict": {"reason": "測試"}})
    ui._detail(click, "operator", bundle, "synthetic", 60, [], {"key": wb.run_key(bundle), "at": time.time()})
    assert calls  # 同一個 key：照常下鑽


# ---------------------------------------------------------------- T-U21：被移除的頁面不再出現

_BANNED = ("產線明細", "製程明細", "異常證據頁", "查看異常證據與完整趨勢", "才會記錄持續告警待辦", "持續告警會建立事件",
           "不建立正式告警")


def _screen_strings(path):
    """原始碼裡的畫面字串（字串常數與 f-string 的常數部分）；docstring 不算。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docs]


def test_tu21_removed_pages_and_buttons_are_gone_from_screens_and_manual(tmp_path):
    """T-U21 WHY：手冊與畫面不能指向不存在的頁面與按鈕（產線明細、異常證據頁、查看異常證據與完整趨勢），也不能留著
    「看頁面就會開待辦」的舊說法。"""
    hits = []
    for path in sorted((_ROOT / "frontend").glob("*.py")):
        for s in _screen_strings(path):
            hits += [(path.name, w, s[:60]) for w in _BANNED if w in s]
    manual = (_ROOT / "docs" / "operator_manual.html").read_text(encoding="utf-8")
    hits += [("operator_manual.html", w, "") for w in _BANNED if w in manual]
    assert not hits, hits
    # 掃描本身要會抓：字串常數與 f-string 裡的舊說法要被找到；docstring（給工程師看的）不算
    probe = tmp_path / "probe.py"
    probe.write_text('"""產線明細"""\ndef f(n):\n    """異常證據頁"""\n    return [f"到{n}的產線明細", "查看異常證據與完整趨勢"]\n',
                     encoding="utf-8")
    found = " ".join(_screen_strings(probe))
    assert "產線明細" in found and "查看異常證據與完整趨勢" in found and "異常證據頁" not in found


# ---------------------------------------------------------------- T-V7：圖軸時區

def test_tv7_merged_page_axes_follow_the_data_time_zone(line, monkeypatch):
    """T-V7 WHY：同一頁說法要一致——合併頁的健康時間線與品質圖橫軸依資料標時區（synthetic 沒有時區 → 「資料未標
    時區」），不再有只寫「時間窗」的逐窗圖（摘要不畫圖）。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    _status, fig, ymap, pts = ui._run_view("fleet", bundle, None, 60, None)[:4]
    assert pts[0].get("ts") and pd.Timestamp(pts[0]["ts"]).tzinfo is None  # 前置：這份資料沒有時區
    assert fig.layout.xaxis.title.text == "時間（資料未標時區）"
    if ymap.data:
        assert ymap.layout.xaxis.title.text == "時間（資料未標時區）"
    detail = fleet.detail_panel(fleet.line_detail_data(line.reg, line.md, line.inc, line.pid, with_timeline=False,
                                                       workspace_dir=line.ws))
    assert not _find(detail, dcc.Graph)


# ---------------------------------------------------------------- 頁面合併、下一條需要確認

def test_results_screen_is_merged_into_the_line_page():
    """WHY：「異常證據」整頁移除——版面不再有 scr-results 與「← 製程監控」，舊名 results 一律顯示產線頁；證據區的元件
    （時間線、品質圖、點段下鑽）掛在產線頁裡。"""
    mounted = _ids(ui.app.layout)
    assert "scr-results" not in mounted and "btn-results-home" not in mounted
    assert {"run-status", "timeline", "ymap", "window-detail", "run-key", "fleet-detail-sig", "fleet-next"} <= set(mounted)
    fleet_ids = _ids(next(c for c in _find(ui.app.layout, html.Div) if getattr(c, "id", None) == "scr-fleet"))
    assert {"fleet-detail", "run-status", "timeline"} <= set(fleet_ids)
    shown = ui._show_screen("results")
    assert shown == ui._show_screen("fleet")


def _asset(pid, status, *, pending=False, n=0, health=.5):
    return dict(process_id=pid, display_name=pid, dataset="synthetic", area=None, status=status, health=health,
                version=1, pending=pending, active_incidents=n, active_open=n, active_severity="warning" if n else None)


def test_next_line_needing_attention_follows_the_home_order(monkeypatch):
    """WHY（T1 交接）：看完一條要去下一條需要確認的線，原本要展開「切換其他製程」再找；照首頁同一個排序（line_priority）
    找目前這條之後的下一條「需要確認或待確認」的線，繞回開頭；沒有別條就不畫。"""
    assets = [_asset("D", "healthy"), _asset("C", "healthy", pending=True), _asset("B", "alarm", health=.4),
              _asset("A", "alarm", n=2, health=.3)]
    ov = dict(assets=assets, plant_status="alarm", n_monitored=4, n_alarm=2, n_placeholder=0)
    monkeypatch.setattr(fleet, "fleet_overview", lambda *a, **k: ov)
    app = _fleet_app("r", "m", "i", "w")
    metrics = app.fns["_fleet_metrics"]

    def nxt(current):
        out = metrics("fleet", current, 0, 0, 0)[1]
        found = [i for i in _ids(out) if "fleet-next" in str(i)]
        return json.loads(found[0])["pid"] if found else None
    assert [a["process_id"] for a in sorted(assets, key=wb.line_priority)] == ["A", "B", "C", "D"]
    assert (nxt("A"), nxt("B"), nxt("C"), nxt("D")) == ("B", "C", "A", "A")
    assert "下一條需要確認的產線" in _text(metrics("fleet", "A", 0, 0, 0)[1])
    ov["assets"] = [_asset("A", "alarm"), _asset("D", "healthy")]
    assert nxt("A") is None
    monkeypatch.setattr(fleet, "ctx", SimpleNamespace(triggered_id={"type": "fleet-next", "pid": "B"},
                                                      triggered=[{"value": 1}]))
    monkeypatch.setattr(fleet, "line_bundle", lambda *a: {"process_id": "B"})
    assert app.fns["_fleet_select"]([], [1], None) == ("B", {"process_id": "B"})
