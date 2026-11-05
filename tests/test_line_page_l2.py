"""畫面流程定稿 L2：網址與分頁——WHY 測試（Rule 9）。

WHY：原本網址永遠是首頁，瀏覽器「上一頁」會直接離開系統、重新整理回首頁，看到的產線也沒辦法存書籤或傳給同事；
產線的「待辦」「模型與版本」各在別的頁、側欄跟著跳。L2 之後：

- 網址帶著頁面、產線與分頁（`/?line=<pid>&tab=events` 等），每一種畫面只有一種寫法；
- 每次導覽瀏覽器歷史剛好多 1 筆，上一頁依序回到前一個畫面，下方完整趨勢用的是畫面上那條線的模型；
- 只有 `_sync_url` 寫網址；從網址回到畫面時不再推歷史（不會出現按上一頁又被推回來的陷阱）；
- 壞網址（找不到的產線、沒有進度的精靈、亂打的頁名）不拋例外、說明原因；
- 產線頁三個分頁（趨勢與異常／待辦／模型與版本）的分頁列：燈號只取已算好的 asset，不另評全廠；側欄固定亮「製程監控」。

這些測試在下列任一情況回來時必須失敗：別的 callback 也寫網址；網址↔畫面的比對用字串；網址分支推歷史；回到上一條線
沒有換回那條線的模型；壞網址拋例外或沒有說明；說明在離開它說明的畫面後還留著；分頁列另跑 assets_overview 或在待辦／版本
分頁顯示舊燈號；側欄在待辦分頁亮「告警待辦」；網址鍵改名；callback 的接線（Input／State／Output 順序、running=）被改掉；
新增的導覽 callback 沒有放進 T-U3。

設計：docs/handoff/designs/p1/uiflow_design_final.md §2.6、§8.6；uiflow_design_A.md §2.2、§3.1、§6.2；規格 specs/P1-UI-L2.md。
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from dash import dcc, html, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui, batch_wizard as bw, fleet, replay_workspace as rw, workbench as wb
from health_index.deploy import demo
from health_index.deploy.events import IncidentStore

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；這裡再確認一次（本檔會 import demo_app）
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))


# ---------------------------------------------------------------- 共用工具（同 test_line_page_l1）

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
    """取出 register() 內的閉包（同 test_line_page_l1 的做法）。"""

    def __init__(self):
        self.fns = {}

    def callback(self, *args, **kwargs):
        def deco(fn):
            self.fns[fn.__name__] = fn
            return fn
        return deco

    def clientside_callback(self, *args, **kwargs):
        return None


def _boom(*_a, **_k):
    raise AssertionError("導覽與分頁列不得評分或評全廠")


# 假登錄：A、B 有現役模型；N 沒有模型；Gone 已移除；中文代號測編碼。導覽只讀登錄，不碰真資料夾。
_NAMES = {"A": "A 線", "B": "B 線", "N": "沒有模型的線", "Gone": "已移除的線", "反應器 1號&2號": "中文線"}


class _Store:
    def __init__(self, *_a):
        pass

    def get_process(self, pid):
        if pid not in _NAMES:
            raise KeyError(f"找不到製程 '{pid}'")
        return {"id": pid, "display_name": _NAMES[pid], "deleted": pid == "Gone", "dataset": "synthetic"}


def _bundle(_reg, _md, _ws, pid):
    if pid in ("N", "Gone"):
        return None
    return {"process_id": pid, "bundle_path": f"{pid}.joblib", "model_id": f"m-{pid}"}


_NAV_KEYS = ("screen", "fleet-line", "evt-product", "hist-proc")
_SYNC_OUT = ("url", "screen", "fleet-line", "evt-product", "evt-scope", "evt-filter", "evt-query", "hist-proc",
             "bundle-store", "url-notice")
# 各導覽 callback 的輸出＝實際註冊的 Outputs 順序（模擬器照這個順序套用；T-U7b 對 app._callback_list 核對）
_OUTS = {"_open_line": ("screen", "fleet-line", "bundle-store"),
         "_events_for_line": ("screen", "evt-product", "evt-scope", "evt-filter", "evt-query"),
         "_enter_history": ("hist-proc", "screen"),
         "_open_settings": ("screen", "settings-focus", "settings-search", "policy-line-focus"),
         "_enter_wizard": ("wiz-proc", "screen", "wstep"),
         # rv-process 兩次＝產線選項與值同一次送出（L4 驗證回報：只送值時第一次進資料管理「監控製程」是空的）
         "navigate": ("screen", "dm-action", "rv-process", "rv-process"),
         "_route": ("screen",),
         "_fleet_select": ("fleet-line", "bundle-store"),
         "_built_results": ("bundle-store", "screen", "fleet-line"),
         # L4 步驟條：rv-process、dm-model 各兩次＝選項與值同一次送出（Dash 4 的下拉選單在選項還沒到時會把值清掉）
         "_open_step": ("screen", "dm-action", "rv-process", "rv-process", "dm-model", "dm-model", "wiz-proc",
                        "wstep"),
         # AF3：資料管理「建品質模型（用化驗值）」→ 批次精靈第①關；bw-dataset 兩次＝選項與值同一次送出
         "_bw_open_from_data": ("screen", "bw-dataset", "bw-dataset", "bw-step"),
         "_sync_url": _SYNC_OUT}


class _Browser:
    """瀏覽器＋Dash 的最小模擬（設計 A §6.1）：s＝導覽相關的元件值；history＝瀏覽器歷史（_sync_url 輸出網址＝pushState
    一筆）。導覽 callback 一次回應的輸出一起套用，再觸發 _sync_url 一次（Dash 同一次回應改到的 Input 只觸發一次）；
    上一頁／下一頁＝改 url 後以 triggered="url" 呼叫 _sync_url。"""

    def __init__(self, monkeypatch, search="", *, wiz=None):
        self.mp = monkeypatch
        self.s = {"screen": "home", "fleet-line": None, "evt-product": None, "hist-proc": None, "bundle-store": None,
                  "evt-scope": None, "evt-filter": "active", "evt-query": "", "wiz-proc": wiz, "url-notice": None,
                  "url": search}
        self.history, self.pos = [search], 0
        app = _FakeApp()
        fleet.register(app, registry_path=ui._REGISTRY, models_dir=ui._MODELS_DIR, incidents_path=ui._INCIDENTS,
                       workspace_dir=ui._DATA_DIR)
        rw.register(app, data_dir=ui._DATA_DIR, registry_path=ui._REGISTRY, models_dir=ui._MODELS_DIR)
        self.fns = app.fns
        self.sync(None)  # 初次載入（prevent_initial_call="initial_duplicate"）

    def _trigger(self, target, value=1):
        fake = SimpleNamespace(triggered_id=target, triggered=[{"value": value}])
        for mod in (ui, fleet, rw, bw):
            self.mp.setattr(mod, "ctx", fake)

    def sync(self, target):
        self._trigger(target)
        s = self.s
        out = ui._sync_url(s["url"], s["screen"], s["fleet-line"], s["evt-product"], s["hist-proc"], s["wiz-proc"],
                           s["bundle-store"])
        assert len(out) == len(_SYNC_OUT)
        for key, value in zip(_SYNC_OUT, out):
            if value is no_update:
                continue
            if key == "url":  # pushState：丟掉「下一頁」的紀錄，加一筆
                del self.history[self.pos + 1:]
                self.history.append(value)
                self.pos += 1
            s[key] = value
        return out

    def click(self, fn, target, args, value=1):
        self._trigger(target, value)
        outputs = _OUTS[fn.__name__]
        out = fn(*args)
        out = out if isinstance(out, tuple) else (out,)
        assert len(out) == len(outputs), (fn.__name__, out)
        nav = [k for k, v in zip(outputs, out) if v is not no_update and k in _NAV_KEYS]
        for key, value in zip(outputs, out):
            if value is not no_update:
                self.s[key] = value
        if nav:
            self.sync(nav[0])

    def back(self):
        self.pos -= 1
        self.s["url"] = self.history[self.pos]
        return self.sync("url")

    def forward(self):
        self.pos += 1
        self.s["url"] = self.history[self.pos]
        return self.sync("url")

    def view(self):
        s = self.s
        return wb.page_state(s["screen"], line=s["fleet-line"], evt_line=s["evt-product"], hist_line=s["hist-proc"])

    # ---- 各導覽 callback（參數順序＝Dash 的 Inputs 再 States；輸出名稱＝callback 的 Outputs 順序）
    def open_line(self, pid):
        self.click(ui._open_line, {"type": "ui-line", "pid": pid}, ([1], None, self.s["bundle-store"]))

    def tab_trend(self, pid):
        self.click(ui._open_line, {"type": "line-tab", "pid": pid}, ([], [1], self.s["bundle-store"]))

    def tab_events(self, pid, source="tab"):
        self.click(ui._events_for_line, {"type": "ui-events", "pid": pid, "source": source},
                   ([1], 0, 0, self.s["screen"]))

    def nav_events(self):
        self.click(ui._events_for_line, "nav-events", ([], 0, 1, self.s["screen"]))

    def evt_clear(self):
        self.click(ui._events_for_line, "evt-clear", ([], 1, 0, self.s["screen"]))

    def tab_versions(self, pid):
        self.click(ui._enter_history, {"type": "ui-history", "pid": pid, "source": "tab"}, ([], [1]))

    def hist_cta(self, pid):
        self.click(ui._enter_history, {"type": "hist-cta", "pid": pid}, ([1], []))

    def nav_settings(self):
        self.click(ui._open_settings, "nav-settings", (1, 0, [], 0))

    def new_wizard(self):
        self.click(ui._enter_wizard, "btn-new", (1, []))

    def to_data(self, pid):
        self.click(self.fns["navigate"], {"type": "ui-validation", "pid": pid}, ([1],))

    def route(self, target):
        self.click(ui._route, target, ())

    def fleet_open(self, pid, kind="fleet-open"):
        self.click(self.fns["_fleet_select"], {"type": kind, "pid": pid}, ([1], [1], self.s["bundle-store"]))

    def built(self, bundle):
        self.click(ui._built_results, "go-results", (1, bundle))

    def step(self, pid, step):
        self.click(ui._open_step, {"type": "ui-step", "pid": pid, "step": step}, ([1],))

    def quality_wizard(self, snapshot_id):
        opener = next(c["callback"].__wrapped__ for c in ui.app.callback_map.values()
                      if c.get("callback") and c["callback"].__name__ == "_bw_open_from_data")
        self.click(opener, "dm-build-quality", (1, snapshot_id))


@pytest.fixture
def nav(monkeypatch, tmp_path):
    """假登錄、假 line_bundle、自己的待辦檔；導覽途中任何評分（score_timeline、assets_overview）都算錯。"""
    monkeypatch.setattr(ui, "AssetStore", _Store)
    monkeypatch.setattr(fleet, "line_bundle", _bundle)
    monkeypatch.setattr(ui, "_INCIDENTS", str(tmp_path / "incidents.json"))
    monkeypatch.setattr(demo, "assets_overview", _boom)
    monkeypatch.setattr(demo, "score_timeline", _boom)
    return lambda search="", **kw: _Browser(monkeypatch, search, **kw)


def _out_parts(c):
    """app._callback_list 的一筆 → 輸出 ["id.prop", ...]（多輸出存成 "..a.b...c.d.."；allow_duplicate 帶 "@雜湊" 後綴）。"""
    o = c["output"]
    parts = o[2:-2].split("...") if o.startswith("..") else [o]
    return [p.split("@")[0] for p in parts]


def _cb(name):
    """函式名 → app._callback_list 的那一筆（running= 只存在 _callback_list，callback_map 沒有：test_line_page_l1 T-U17）。"""
    hits = [c for c in ui.app._callback_list
            if getattr(ui.app.callback_map.get(c["output"], {}).get("callback"), "__name__", None) == name]
    assert len(hits) == 1, (name, len(hits))
    return hits[0]


def _deps(items):
    """Inputs／States → [(id, prop)]；pattern id（Dash 存成 JSON 字串）還原成 dict。"""
    return [(json.loads(i["id"]) if str(i["id"]).startswith("{") else i["id"], i["property"]) for i in items]


# ---------------------------------------------------------------- T-U1：網址往返

# 期望值改變（AF7，施工圖 W3c §6 第 4 條）：新網址值 batchaudit（審查頁，畫面叫「驗證」）一旦發出去就不能改名，加進契約
_PAGES = ("events", "settings", "data", "analysis", "wizard", "segview", "batchquick", "batchwiz",
          "batchaudit")  # 網址 page 值（契約）
_STATES = ([{"page": "home", "line": None, "tab": None}]
           + [{"page": p, "line": None, "tab": None} for p in _PAGES]
           + [{"page": "line", "line": pid, "tab": tab} for pid in ("A", "1-tep", "反應器 1號&2號", "a+b", "x%y", "q=1?")
              for tab in ("trend", "events", "versions")])


def test_tu1_url_round_trip_is_exact_and_keys_never_change():
    """T-U1 WHY：同一個畫面若有兩種網址寫法，會推兩筆歷史、上一頁要按兩次或卡住；貼給同事的連結必須還原同一個畫面
    （產線代號含中文、空白、&、+、%、= 都一樣）。網址鍵與值（line／tab／page 與各頁名）一旦發出去（書籤、傳給同事）
    就不能改名，所以用固定字串鎖住。"""
    assert wb.URL_PAGES == _PAGES
    for s in _STATES:
        q = wb.url_search(s)
        assert wb.parse_search(q) == s, (s, q)
        assert wb.url_search(wb.parse_search(q)) == q
    assert wb.url_search({"page": "home", "line": None, "tab": None}) == ""
    assert wb.url_search({"page": "line", "line": "1-tep", "tab": "trend"}) == "?line=1-tep"
    assert wb.url_search({"page": "line", "line": "1-tep", "tab": "events"}) == "?line=1-tep&tab=events"
    assert wb.url_search({"page": "line", "line": "1-tep", "tab": "versions"}) == "?line=1-tep&tab=versions"
    assert [wb.url_search({"page": p, "line": None, "tab": None}) for p in _PAGES] == ["?page=" + p for p in _PAGES]
    for screen, kw, want in (("fleet", {"line": "A"}, "?line=A"), ("results", {"line": "A"}, "?line=A"),
                             ("events", {"evt_line": "A"}, "?line=A&tab=events"), ("events", {}, "?page=events"),
                             ("history", {"hist_line": "A"}, "?line=A&tab=versions"), ("history", {}, "?page=settings"),
                             ("home", {}, ""), ("fleet", {}, ""), (None, {}, "")):
        assert wb.url_search(wb.page_state(screen, **kw)) == want, (screen, kw)


# ---------------------------------------------------------------- T-U3：每個導覽 callback

_CASES = [
    ("ui-line", "", None, lambda b: b.open_line("A"), "?line=A"),
    ("line-tab", "?line=A&tab=versions", None, lambda b: b.tab_trend("A"), "?line=A"),
    ("ui-events-home", "", None, lambda b: b.tab_events("A", "home"), "?line=A&tab=events"),
    ("ui-events-tab", "?line=A", None, lambda b: b.tab_events("A"), "?line=A&tab=events"),
    ("nav-events", "?line=A&tab=events", None, lambda b: b.nav_events(), "?page=events"),
    ("ui-history-tab", "?line=A", None, lambda b: b.tab_versions("A"), "?line=A&tab=versions"),
    ("hist-cta", "?page=settings", None, lambda b: b.hist_cta("A"), "?line=A&tab=versions"),
    ("nav-settings", "?line=A", None, lambda b: b.nav_settings(), "?page=settings"),
    ("btn-new", "?page=settings", None, lambda b: b.new_wizard(), "?page=wizard"),
    ("ui-validation", "?line=A", None, lambda b: b.to_data("A"), "?page=data"),
    ("nav-home", "?line=A", None, lambda b: b.route("nav-home"), ""),
    ("btn-fleet-home", "?line=A", None, lambda b: b.route("btn-fleet-home"), ""),
    ("nav-analysis", "", None, lambda b: b.route("nav-analysis"), "?page=analysis"),
    ("fleet-open", "?line=A", None, lambda b: b.fleet_open("B"), "?line=B"),
    ("fleet-next", "?line=A", None, lambda b: b.fleet_open("B", "fleet-next"), "?line=B"),
    ("go-results", "?page=wizard", {"mode": "new"},
     lambda b: b.built({"bundle_path": "A-v2.joblib", "process_id": "A", "model_id": "m-A-v2"}), "?line=A"),
    ("btn-events-home", "?line=A&tab=events", None, lambda b: b.route("btn-events-home"), ""),
    # L4：版本頁的「← 監控設定」（btn-hist-home，L2 過渡期）拿掉，原本這裡的一例改成步驟條各步（_open_step）
    ("ui-step-check", "?line=A&tab=versions", None, lambda b: b.step("A", "check"), "?page=data"),
    ("ui-step-candidate", "?line=A&tab=versions", None, lambda b: b.step("A", "candidate"), "?page=data"),
    ("ui-step-validate", "?line=A&tab=versions", None, lambda b: b.step("A", "validate"), "?page=data"),
    ("ui-step-build", "?line=N&tab=versions", None, lambda b: b.step("N", "build"), "?page=wizard"),
    ("evt-clear", "?line=A&tab=events", None, lambda b: b.evt_clear(), "?page=events"),
    ("settings-resume", "?page=settings", {"mode": "new"}, lambda b: b.route("settings-resume"), "?page=wizard"),
    ("nav-data", "?line=A", None, lambda b: b.route("nav-data"), "?page=data"),
    # 期望值改變（AF3）：資料管理新增「建品質模型（用化驗值）」，會換到批次精靈；照本表的規矩加一例
    ("dm-build-quality", "?page=data", None, lambda b: b.quality_wizard("a" * 32), "?page=batchwiz"),
    # 期望值改變（AF7，施工圖 W3c §6 第 4 條）：「歷史分析」新增「用已存模型驗證其他資料」，會換到審查頁；照本表的規矩加一例
    ("nav-batchaudit", "?page=analysis", None, lambda b: b.route("nav-batchaudit"), "?page=batchaudit"),
]

# 寫導覽 Store（screen／fleet-line／evt-product／hist-proc）的 callback → 它在 _CASES 的例子。之後任何批次新增這種 callback
# （例：L4 的步驟條 _open_step，已加入），同一批要把它加進 _CASES 與這張表（規格 §9；test_tu3_every_callback_that_navigates_has_a_case）。
_NAV_WRITERS = {
    # 期望值改變（L4）：btn-hist-home 拿掉——分頁列與瀏覽器上一頁取代它（定稿 §2.7）；_route 不再有這個輸入
    # 期望值改變（AF7）：_route 多一個輸入 nav-batchaudit（審查頁）
    "_route": ("nav-home", "btn-fleet-home", "nav-analysis", "btn-events-home", "settings-resume", "nav-data",
               "nav-batchaudit"),
    "_open_line": ("ui-line", "line-tab"),
    "_events_for_line": ("ui-events-home", "ui-events-tab", "nav-events", "evt-clear"),
    "_enter_history": ("ui-history-tab", "hist-cta"),
    "_open_settings": ("nav-settings",),
    "_enter_wizard": ("btn-new",),
    "navigate": ("ui-validation",),
    "_fleet_select": ("fleet-open", "fleet-next"),
    "_built_results": ("go-results",),
    # L4 步驟條；「去啟用」（step=activate）留在本頁只捲畫面、不導覽，所以不在 _CASES（tests/test_line_page_l4.py 鎖住它不換頁）
    "_open_step": ("ui-step-check", "ui-step-candidate", "ui-step-validate", "ui-step-build"),
    "_batch_finish": (),  # 要先建批次模型，不放進 _CASES（規格 §0.1 D6）；走同一個「畫面→網址」分支，T-U7 鎖住沒有迴圈
    "_bw_open_from_data": ("dm-build-quality",),  # AF3：資料管理 → 批次精靈第①關
    "_sync_url": (),      # 被測者本身
}


@pytest.mark.parametrize("name,start,wiz,act,want", _CASES, ids=[c[0] for c in _CASES])
def test_tu3_every_navigation_pushes_exactly_one_entry_and_back_returns(nav, name, start, wiz, act, want):
    """T-U3 WHY（對所有導覽 callback 參數化）：每按一次導覽，瀏覽器歷史剛好多 1 筆、網址就是新畫面的標準寫法（不會先推
    一個中間狀態）；按上一頁回到原畫面、歷史筆數不變（網址分支不推歷史）；回到產線頁時下方完整趨勢的模型是畫面上那條線的
    （報告 U6-f「畫面停在上一條線」）；下一頁再回來。ui-step（L4 步驟條）已加進這張表與 _NAV_WRITERS。"""
    b = nav(start, wiz=wiz)
    before, n = b.view(), len(b.history)
    act(b)
    assert len(b.history) == n + 1 and b.history[-1] == want, (name, b.history)
    assert wb.parse_search(want) == b.view()
    b.back()
    assert len(b.history) == n + 1 and b.s["url"] == start
    assert b.view() == before, name
    if before["tab"] == "trend":
        assert b.s["bundle-store"]["process_id"] == before["line"]
    b.forward()
    assert wb.parse_search(want) == b.view() and len(b.history) == n + 1


def test_tu3_every_callback_that_navigates_has_a_case():
    """T-U3 WHY（設計 §8.6「對所有導覽 callback 參數化」；架構審查 should）：之後的批次新增會換頁或換線的 callback 卻沒有
    放進 T-U3，它推不推歷史、上一頁回不回得去就沒有人守。從實際註冊的 callback 找出所有寫導覽 Store 的函式，必須剛好是
    _NAV_WRITERS 的鍵；表上每一例都要在 _CASES 裡，_CASES 每一例都屬於表上某個函式。"""
    nav = {"screen.data", "fleet-line.data", "evt-product.data", "hist-proc.data"}
    found = {getattr(ui.app.callback_map.get(c["output"], {}).get("callback"), "__name__", None)
             for c in ui.app._callback_list if nav & set(_out_parts(c))}
    assert found == set(_NAV_WRITERS)
    listed = [case for cases in _NAV_WRITERS.values() for case in cases]
    assert sorted(listed) == sorted(c[0] for c in _CASES)


def test_tu3_back_walks_b_a_home_with_the_evidence_of_the_line_on_screen(nav):
    """T-U3 WHY（報告驗收「上一頁回到上一個畫面」）：首頁 → A → 同頁換 B → B 的待辦分頁，連按三次上一頁依序回到 B、A、
    首頁；每次回到產線頁，bundle-store（下方完整趨勢用的模型）都是畫面上那條線的；再按下一頁回到 A。
    回到同一條線時 fleet-line、bundle-store、hist-proc 與目前相同就不寫（架構審查 should）：重寫 fleet-line 會重畫摘要
    （評這條線約 0.55 秒），重寫 bundle-store 會觸發 _clear_model_evidence → _detail 的 0.3 秒整頁鎖（L1 已知限制）。"""
    b = nav("")
    b.open_line("A")
    b.fleet_open("B")
    b.tab_events("B")
    assert b.history == ["", "?line=A", "?line=B", "?line=B&tab=events"]
    out = b.back()
    assert b.view() == {"page": "line", "line": "B", "tab": "trend"} and b.s["bundle-store"]["process_id"] == "B"
    assert out[1] == "fleet" and out[2] is no_update and out[8] is no_update   # 同一條線：只換畫面
    b.back()
    assert b.view() == {"page": "line", "line": "A", "tab": "trend"} and b.s["bundle-store"]["process_id"] == "A"
    b.back()
    assert b.view()["page"] == "home"
    assert len(b.history) == 4
    b.forward()
    assert b.view() == {"page": "line", "line": "A", "tab": "trend"} and b.s["bundle-store"]["process_id"] == "A"
    b = nav("?line=A&tab=versions")
    b.tab_events("A")
    out = b.back()
    assert b.view() == {"page": "line", "line": "A", "tab": "versions"} and out[7] is no_update


def test_tu3_back_to_the_events_tab_resets_filter_and_query_like_the_tab_does(nav):
    """T-U3 WHY（工程紅隊 should：網址回到待辦未重設篩選）：從網址回到某條線的待辦時，篩選與搜尋要和按「待辦」分頁一樣
    （待處理、清空搜尋、目前篩選寫這條線），不能留著上一次打的搜尋字，讓人以為這條線沒有待辦。"""
    b = nav("?line=A")
    b.tab_versions("A")
    b.tab_events("A")
    assert b.s["evt-filter"] == "all"           # 從「模型與版本」切過來看全部紀錄
    b.s["evt-query"] = "x1"                      # 使用者打了搜尋字（不是導覽）
    b.tab_trend("A")
    b.back()
    assert b.view() == {"page": "line", "line": "A", "tab": "events"}
    assert (b.s["evt-filter"], b.s["evt-query"], b.s["evt-scope"]) == ("active", "", "目前篩選：A 線")


# ---------------------------------------------------------------- T-U4：直接開網址

def test_tu4_shared_links_open_that_line_and_tab(nav):
    """T-U4 WHY：書籤與貼給同事的連結要直接開到那條線那個分頁（初次載入走網址分支），而且不多推一筆歷史。"""
    b = nav("?line=A&tab=events")
    assert (b.s["screen"], b.s["evt-product"], b.s["evt-scope"], b.s["evt-filter"], b.s["evt-query"]) == \
        ("events", "A", "目前篩選：A 線", "active", "")
    assert b.history == ["?line=A&tab=events"]
    b = nav("?line=A")
    assert (b.s["screen"], b.s["fleet-line"], b.s["bundle-store"]) == ("fleet", "A", _bundle(0, 0, 0, "A"))
    b = nav("?line=A&tab=versions")
    assert (b.s["screen"], b.s["hist-proc"]) == ("history", "A")
    b = nav("?page=data")
    assert b.s["screen"] == "data"
    b = nav("?line=%E5%8F%8D%E6%87%89%E5%99%A8+1%E8%99%9F%262%E8%99%9F")
    assert b.s["fleet-line"] == "反應器 1號&2號"


# ---------------------------------------------------------------- T-U5：壞網址

_BAD = [
    ("?line=不存在", "home", None, "找不到這條產線：不存在"),
    ("?line=%zz", "home", None, "找不到這條產線：%zz"),
    ("?line=" + "x" * 3000, "home", None, "找不到這條產線"),
    ("?page=wizard", "settings", None, "建模精靈"),
    ("?page=亂打", "home", None, None),
    ("??&&=&line=", "home", None, None),
    ("?tab=events", "home", None, None),
    ("?page=line", "home", None, None),
    ("?line=A&tab=亂打", "fleet", "fleet-line", None),
    ("?line=A&line=B", "fleet", "fleet-line", None),
    ("?line=Gone", "history", "hist-proc", "已移除的線"),
    ("?line=Gone&tab=events", "history", "hist-proc", "已移除的線"),
    ("?line=Gone&tab=versions", "history", "hist-proc", None),
    (None, "home", None, None),
]


@pytest.mark.parametrize("search,screen,line_key,notice", _BAD, ids=[f"bad{i}" for i in range(len(_BAD))])
def test_tu5_bad_links_never_raise_and_say_what_happened(nav, search, screen, line_key, notice):
    """T-U5 WHY：壞連結不能整頁錯誤，也不能開一個沒有對象的精靈；找不到的產線回首頁並說明原因（不默默回首頁）；已移除的
    產線只開它的「模型與版本」（還原入口在那裡）；網址分支不推歷史（壞網址留在網址列，按上一頁不會被推回來）。"""
    b = nav(search)
    assert b.s["screen"] == screen
    if line_key:
        assert b.s[line_key] in ("A", "Gone")
    text = _text(b.s["url-notice"])
    if notice:
        assert notice in text
    else:
        assert not text
    assert b.history == [search]


def test_tu5_unreadable_registry_still_opens_the_line_and_lets_the_page_say_why(nav, monkeypatch):
    """T-U5 WHY（Rule 12）：登錄檔讀不到不是「找不到這條產線」——照網址開那條線，由產線頁各區塊寫出讀不到的原因，不在
    這裡猜成打錯網址。"""
    class _Broken(_Store):
        def get_process(self, pid):
            raise ValueError("登錄檔損壞")
    monkeypatch.setattr(ui, "AssetStore", _Broken)
    b = nav("?line=A")
    assert b.s["screen"] == "fleet" and b.s["fleet-line"] == "A" and not _text(b.s["url-notice"])


def test_tu5_notice_goes_away_when_the_page_it_explained_is_left(nav):
    """T-U5 WHY（架構審查 must，Rule 12）：說明只對它說明的那一刻成立。開 ?page=wizard（沒有進行中的精靈）落在監控設定，
    寫「建模精靈沒有進行中的進度…已改開監控設定，請從這裡重新開始」；照說明按「新增監控製程」進到精靈後，網址本來就是
    ?page=wizard（不推歷史），說明卻必須消失——否則畫面已在精靈，上面還寫著「已改開監控設定」。找不到產線的說明：離開時
    消失，上一頁回到壞網址時再出現，下一頁又消失。"""
    b = nav("?page=wizard")
    assert b.s["screen"] == "settings" and "建模精靈" in _text(b.s["url-notice"])
    b.new_wizard()
    assert b.s["screen"] == "wizard" and not _text(b.s["url-notice"])
    assert b.history == ["?page=wizard"]
    b = nav("?line=不存在")
    b.route("nav-home")
    assert b.history == ["?line=不存在", ""] and not _text(b.s["url-notice"])
    b.back()
    assert "找不到這條產線" in _text(b.s["url-notice"])
    b.forward()
    assert not _text(b.s["url-notice"])


# ---------------------------------------------------------------- T-U6：狀態沒變不推歷史

def test_tu6_same_state_never_pushes_history(nav):
    """T-U6 WHY：狀態沒變（再按一次同一個分頁、同一條線、已在首頁再按首頁；網址參數順序不同但同一個畫面）就不能推歷史，
    否則上一頁要按很多次才離開同一個畫面。比的是「解析後的畫面」，不是網址字串。狀態沒變時只清掉說明（url-notice），
    其他一律不動。"""
    b = nav("?tab=events&line=A")
    n = len(b.history)
    b.tab_events("A")
    assert len(b.history) == n
    b = nav("?line=A")
    b.open_line("A")
    b.tab_trend("A")
    assert b.history == ["?line=A"]
    b = nav("")
    b.route("nav-home")
    assert b.history == [""]
    b._trigger("screen")
    assert ui._sync_url("?line=A", "fleet", "A", None, None, None, None) == (no_update,) * 9 + ("",)  # 只清說明


# ---------------------------------------------------------------- T-U7：只有一個地方寫網址、沒有跨 callback 迴圈

def _graph():
    """app._callback_list → [(callback, 輸入節點, 輸出節點)]；節點＝"id.prop"（pattern id 是 Dash 給的 JSON 字串，
    ALL／MATCH 不展開——導覽相關的 Store 都是字串 id）。"""
    return [(c, [f"{i['id']}.{i['property']}" for i in c["inputs"]], _out_parts(c)) for c in ui.app._callback_list]


def _reaches(sync, others):
    s_outs = set(sync[2])
    seen, frontier = set(), [o for _c, ins, outs in others if s_outs & set(ins) for o in outs]
    while frontier:
        node = frontier.pop()
        if node in seen:
            continue
        seen.add(node)
        frontier += [o for _c, ins, outs in others if node in ins for o in outs]
    return seen


def test_tu7_only_the_sync_callback_writes_the_url_and_no_cross_callback_loop():
    """T-U7 WHY：網址↔畫面若有第二個寫入者或跨 callback 的迴圈，兩邊會互相再觸發，順序依賴瀏覽器端排程（探針在 Dash
    4.4.1 沒出錯，但不把正確性押在排程上）。鎖住：只有 _sync_url 輸出 url.search；它的輸出經過「別的」callback 走不回
    它的任何輸入（照 dash-renderer 的作法：同一個 callback 自己輸出又輸入的屬性不算迴圈）；初次載入會跑（直接開網址）。
    換 Dash 版本要重跑本條與瀏覽器走查。"""
    cbs = _graph()
    writers = [x for x in cbs if "url.search" in x[2]]
    assert len(writers) == 1
    sync = writers[0]
    assert "url.search" in sync[1] and sync[0]["prevent_initial_call"] is False
    others = [x for x in cbs if x is not sync]
    assert not (set(sync[1]) & _reaches(sync, others))
    # 檢查本身會抓：加一個「url-notice → screen」的假 callback，就形成跨 callback 迴圈
    fake = ({"output": "screen.data"}, ["url-notice.children"], ["screen.data"])
    assert set(sync[1]) & _reaches(sync, others + [fake])


_ALL = ["ALL"]


def test_tu7b_callback_wiring_is_the_contract():
    """T-U7b WHY（架構審查 must）：其他測試直接呼叫函式，不讀實際註冊的 callback；裝飾器改錯時它們照樣綠，正式畫面卻會壞：
    _open_line 少了 line-tab 輸入＝「趨勢與異常」分頁按了沒反應；_shell_state 的 evt-product／hist-proc 改成 State＝上一頁
    從某條線的待辦回到全廠待辦時側欄與標題不更新；_events_for_line 少了 State(screen)＝從版本分頁切到待辦不再列全部紀錄；
    _sync_url 兩個輸出對調＝篩選值寫進搜尋欄；_sync_url 或 _line_tabs 加 running=＝每次導覽整頁鎖（設計 §1.1）。
    模擬器（_Browser）照 _OUTS 的順序套用輸出，這裡也核對它與實際註冊的一致。"""
    sync = _cb("_sync_url")
    assert _out_parts(sync) == ["url.search", "screen.data", "fleet-line.data", "evt-product.data", "evt-scope.children",
                                "evt-filter.value", "evt-query.value", "hist-proc.data", "bundle-store.data",
                                "url-notice.children"]
    assert _deps(sync["inputs"]) == [("url", "search"), ("screen", "data"), ("fleet-line", "data"),
                                     ("evt-product", "data"), ("hist-proc", "data")]
    assert _deps(sync["state"]) == [("wiz-proc", "data"), ("bundle-store", "data")]
    assert sync["prevent_initial_call"] is False and not sync.get("running")
    tabs = _cb("_line_tabs")
    assert _out_parts(tabs) == ["line-tabs.children"]
    assert _deps(tabs["inputs"]) == [("screen", "data"), ("fleet-line", "data"), ("evt-product", "data"),
                                     ("hist-proc", "data"), ("line-asset", "data"), ("registry-refresh", "data"),
                                     ("events-refresh", "data")]
    assert _deps(tabs["state"]) == [] and tabs["prevent_initial_call"] is True and not tabs.get("running")
    line = _cb("_open_line")
    assert _deps(line["inputs"]) == [({"pid": _ALL, "type": "ui-line"}, "n_clicks"),
                                     ({"pid": _ALL, "type": "line-tab"}, "n_clicks")]
    assert _deps(line["state"]) == [("bundle-store", "data")]
    events = _cb("_events_for_line")
    assert _deps(events["inputs"]) == [({"pid": _ALL, "source": _ALL, "type": "ui-events"}, "n_clicks"),
                                       ("evt-clear", "n_clicks"), ("nav-events", "n_clicks")]
    assert _deps(events["state"]) == [("screen", "data")]
    shell = _cb("_shell_state")
    assert _deps(shell["inputs"]) == [("screen", "data"), ("evt-product", "data"), ("hist-proc", "data")]
    assert _out_parts(shell)[:2] == ["pg-page-title.children", "pg-page-subtitle.children"]
    assert _out_parts(_cb("_fleet_detail")) == ["fleet-detail.children", "line-asset.data"]
    for name, outs in _OUTS.items():
        assert [p.split(".")[0] for p in _out_parts(_cb(name))] == list(outs), name


# ---------------------------------------------------------------- T-U8：分頁列掛上後 id 不重複

def test_tu8_tabs_mount_with_unique_ids():
    """T-U8 WHY：Dash 對重複 id 直接整頁錯誤；首頁內容一直掛著（只是隱藏），分頁按鈕與首頁列、產線頁的按鈕同時掛著也不能撞
    id（分頁的 ui-events／ui-history 帶 source="tab"）。分頁是導覽，不得塗紅（T-D2 的反向規則）。網址元件 refresh=False
    （True 會每次導覽整頁重新載入、記憶體裡的狀態全丟）。說明區外層不加 role（內層 wb.notice 已有）。
    （規格附錄 A 另有「分頁列重畫時新掛上的按鈕 n_clicks=0 不導覽」的三例；依 2026-10-14 測試規則不重寫：
    test_workbench_ui::test_remounted_action_button_does_not_route_from_an_old_click 已鎖住 _open_line／_events_for_line／
    _enter_history 的同一個防護——它只看 ctx.triggered 的值、與按鈕 id 無關，分頁按鈕走的是同一行；但 _open_line 本批新增的
    line-tab 分支不是同一行，另由 test_tu8b 守。）"""
    mounted = _ids(ui.app.layout)
    for i in ("url", "url-notice", "line-tabs", "line-asset"):
        assert mounted.count(i) == 1, i
    [loc] = _find(ui.app.layout, dcc.Location)
    assert loc.refresh is False
    [note] = [d for d in _find(ui.app.layout, html.Div) if getattr(d, "id", None) == "url-notice"]
    assert getattr(note, "role", None) is None   # 裡面的 wb.notice 已是 role="status"；外層再加＝巢狀即時區域、讀屏念兩次
    asset = dict(process_id="A", display_name="A 線", dataset="synthetic", status="alarm", health=.2, version=1,
                 active_incidents=1)
    p = dict(id="A", display_name="A 線", dataset="synthetic", area=None, deleted=False)
    detail = dict(model_info=dict(process=p, models=[], incidents=[], audit=[]), alarms=[],
                  realtime=dict(points=[], current_status="alarm", current_health=.2, n_alarms=0, has_y_mapping=False))
    tabs = wb.line_tabs("A", "A 線", "alarm", 1, "trend")
    every = mounted + _ids(tabs) + _ids(wb.overview(dict(assets=[asset], n_alarm=1))) + _ids(fleet.detail_panel(detail))
    dup = {i for i in every if every.count(i) > 1}
    assert not dup, dup
    for btn in _find(tabs, html.Button):
        assert "danger" not in (btn.className or "")


def test_tu8b_remounted_trend_tab_does_not_navigate(monkeypatch):
    """WHY：分頁列每次重畫都會重新掛上「趨勢與異常」按鈕（n_clicks=0），這時 Dash 會觸發 _open_line；把它當成點擊就會在
    使用者沒按的情況下跳回趨勢分頁、甚至重算。_open_line 的 line-tab 分支（看 tabs 而不是首頁的 clicks）是本批新增的路徑：
    test_workbench_ui::test_remounted_action_button_does_not_route_from_an_old_click 只用首頁的 ui-line 觸發，守不到這條
    （主代理收尾補：程式審查者的變異「只讓 line-tab 跳過兩道防護」存活）。對照：真的按下時要進這條線。"""
    monkeypatch.setattr(ui._fleet, "line_bundle", lambda *a, **k: None)
    tab = {"type": "line-tab", "pid": "A"}
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=tab, triggered=[{"value": 0}]))
    assert ui._open_line([], [0], None) == (no_update,) * 3
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=tab, triggered=[{"value": 1}]))
    assert ui._open_line([], [1], None)[:2] == ("fleet", "A")


# ---------------------------------------------------------------- T-U9：分頁列

def test_tu9_tab_bar_shows_on_line_pages_only_and_never_scores(nav, monkeypatch, tmp_path):
    """T-U9 WHY：分頁列只在產線頁（三個分頁）出現，全廠待辦掛著某條線的分頁會讓人以為只看那條線；目前分頁標示正確；
    待辦數直接數這條線未結（待認領＋處理中）的待辦，讀不到寫明「件數讀不到」不寫 0；燈號只取 _fleet_detail 已算好、
    而且是同一條線的 asset（不得為了分頁列另跑 assets_overview——每次導覽評全廠 0.55 秒 × 線數），而且只在趨勢分頁顯示：
    line-asset 只在趨勢分頁更新，帶到待辦／版本分頁會是舊的（例：寫「未觸發告警」，下面卻列著新開的待辦），直接開網址時
    根本沒有（§0.1 D10）；已移除的線只留「模型與版本」。分頁順序固定（趨勢、待辦、版本），目前分頁有 aria-current。"""
    nav("")  # 套用假登錄與 assets_overview／score_timeline 拋例外
    inc = str(tmp_path / "incidents.json")
    monkeypatch.setattr(ui, "_INCIDENTS", inc)
    store = IncidentStore(inc)
    c = store.open_incident(product="A", window=[0, 60], health=.3, confidence=.9, top_cause="x0")
    store.close(c.id, by="王小明", note="已處理")                      # 已關案：不算
    a = store.open_incident(product="A", window=[60, 120], health=.3, confidence=.9, top_cause="x1")
    store.ack(a.id, by="王小明")                                       # 處理中：算
    store.open_incident(product="A", window=[60, 120], health=.3, confidence=.9, top_cause="y1", kind="quality")
    store.open_incident(product="B", window=[0, 60], health=.3, confidence=.9, top_cause="y")  # 別條線：不算
    lamp = {"pid": "A", "status": "alarm", "pending": False}

    def active(view):
        return [b.id for b in _find(view, html.Button) if "active" in (b.className or "")]
    for screen, args, want in (("fleet", ("A", None, None), {"type": "line-tab", "pid": "A"}),
                               ("results", ("A", None, None), {"type": "line-tab", "pid": "A"}),
                               ("events", (None, "A", None), {"type": "ui-events", "pid": "A", "source": "tab"}),
                               ("history", (None, None, "A"), {"type": "ui-history", "pid": "A", "source": "tab"})):
        view = ui._line_tabs(screen, *args, lamp, 0, 0)
        assert active(view) == [want], screen
        assert "產線：A 線" in _text(view) and "待辦（2）" in _text(view)
        assert ("需要確認" in _text(view)) == (screen in ("fleet", "results")), screen   # 燈號只在趨勢分頁
        buttons = _find(view, html.Button)
        assert [btn.id["type"] for btn in buttons] == ["line-tab", "ui-events", "ui-history"]
        assert [getattr(btn, "aria-current", None) for btn in buttons] == [
            "page" if btn.id == want else None for btn in buttons], screen
    for screen, args in (("events", (None, None, None)), ("history", (None, None, None)), ("home", ("A", "A", "A")),
                         ("settings", ("A", None, None))):
        assert ui._line_tabs(screen, *args, lamp, 0, 0) is None, screen
    assert "需要確認" not in _text(ui._line_tabs("fleet", "B", None, None, lamp, 0, 0))   # 別條線的燈號不借用
    pending = {"pid": "A", "status": "healthy", "pending": True}
    assert "待確認：最後一段單次超標" in _text(ui._line_tabs("fleet", "A", None, None, pending, 0, 0))
    assert "待確認" not in _text(ui._line_tabs("events", None, "A", None, pending, 0, 0))
    gone = ui._line_tabs("history", None, None, "Gone", None, 0, 0)
    assert "已移除" in _text(gone) and [b.id["type"] for b in _find(gone, html.Button)] == ["ui-history"]
    Path(inc).write_text("{壞", encoding="utf-8")
    assert "待辦（件數讀不到）" in _text(ui._line_tabs("fleet", "A", None, None, lamp, 0, 0))
    # 登錄讀不到（損壞、被鎖）時分頁列照樣出現、用代號：分頁列只是導覽，整條消失＝產線頁三個分頁都沒有入口
    # （主代理收尾補：程式審查者的變異「只接 KeyError」存活——原本沒有測試走到這條例外路徑）
    def unreadable(self, pid):
        raise ValueError("登錄讀不到")
    monkeypatch.setattr(ui.AssetStore, "get_process", unreadable)
    view = ui._line_tabs("fleet", "A", None, None, lamp, 0, 0)
    assert "產線：A" in _text(view)
    assert [b.id["type"] for b in _find(view, html.Button)] == ["line-tab", "ui-events", "ui-history"]


def test_tu9_detail_publishes_the_lamp_it_already_computed(monkeypatch):
    """T-U9 WHY：分頁列的燈號唯一來源是 _fleet_detail 已經算好的 asset（line-asset：{pid, status, pending}）；不在產線頁
    時兩個輸出都不動；載入失敗時燈號寫 None（不顯示），不沿用上一條線的。"""
    calls = []
    monkeypatch.setattr(fleet, "line_detail_data", lambda *a, **k: calls.append(k) or
                        {"asset": {"status": "healthy", "pending": True, "health": .9}})
    monkeypatch.setattr(fleet, "detail_panel", lambda d, **k: html.Div("摘要"))
    app = _FakeApp()
    fleet.register(app, registry_path="r", models_dir="m", incidents_path="i", workspace_dir="w")
    out = app.fns["_fleet_detail"]("A", 0, "sig", "fleet", 0, None, "王小明")
    assert out[1] == {"pid": "A", "status": "healthy", "pending": True}
    assert calls[0]["with_timeline"] is False
    assert app.fns["_fleet_detail"]("A", 0, "sig", "events", 0, None, None) == (no_update, no_update)
    monkeypatch.setattr(fleet, "line_detail_data", lambda *a, **k: (_ for _ in ()).throw(OSError("壞")))
    assert app.fns["_fleet_detail"]("A", 0, "sig", "fleet", 0, None, None)[1] == {"pid": "A", "status": None,
                                                                                   "pending": False}


def test_home_and_tab_bar_share_one_set_of_lamp_words(monkeypatch):
    """D9 WHY：首頁狀態欄與分頁列的基本燈號字是同一份（wb.STATUS_LABELS）；各留一份字典時，用語批次（G5a／G5b）只改到
    一邊，同一條線首頁寫一個字、分頁列寫另一個字。（首頁另有的「○ 待啟用（vN）」「停機門檻需設定」分頁列刻意不帶，§0.1 D9。）"""
    monkeypatch.setitem(wb.STATUS_LABELS, "alarm", "請先確認這條線")
    asset = dict(process_id="A", display_name="A 線", dataset="synthetic", status="alarm", health=.2, version=1,
                 active_incidents=0)
    assert "請先確認這條線" in _text(wb.overview(dict(assets=[asset], n_alarm=1)))
    assert "請先確認這條線" in _text(wb.line_tabs("A", "A 線", "alarm", 0, "trend"))


# ---------------------------------------------------------------- T-U22：側欄

def test_tu22_sidebar_stays_on_monitoring_across_the_three_tabs():
    """T-U22 WHY（工程紅隊 should：側欄亮燈與標題跳動）：同一條線切換分頁時，側欄固定亮「製程監控」、頁首標題固定是產線頁；
    不帶線的全廠待辦仍亮「告警待辦」，不帶線的版本頁仍歸「監控設定」。"""
    home = ui._shell_state("home")[2:]
    # 不帶 ("fleet",)：它的側欄＝首頁已由 test_navigation_ui::test_each_screen_has_one_visible_panel_and_one_parent_workspace
    # 鎖住（2026-10-14 測試規則：不寫重複）；這裡只測 L2 新增的待辦／版本分頁與舊名 results。
    for args in (("events", "A", None), ("history", None, "A"), ("results",)):
        out = ui._shell_state(*args)
        assert out[2:] == home, args
        assert tuple(out[:2]) == tuple(wb.TITLES["fleet"]), args
    assert ui._shell_state("events")[2:] != home
    assert ui._shell_state("history")[2:] == ui._shell_state("settings")[2:]


# ---------------------------------------------------------------- 待辦分頁的篩選與 inc: 來源、文字指向分頁

def test_events_tab_from_versions_lists_all_records_and_inc_source_targets_one_case(nav, monkeypatch):
    """WHY（§2.6、取代 B5-1 的按鈕）：從「模型與版本」切到「待辦」的人多半在查歷史（主管看處理過的件），篩選設「全部紀錄」；
    從其他地方進來仍是「待處理」。inc:<編號> 來源（L3 的「到待辦處理 INC-xxxx」按鈕）要直接篩到那一件、含已關案。"""
    nav("")

    def trig(t):
        monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=t, triggered=[{"value": 1}]))
    trig({"type": "ui-events", "pid": "A", "source": "tab"})
    assert ui._events_for_line([1], 0, 0, "history") == ("events", "A", "目前篩選：A 線", "all", "")
    assert ui._events_for_line([1], 0, 0, "fleet") == ("events", "A", "目前篩選：A 線", "active", "")
    trig({"type": "ui-events", "pid": "A", "source": "home"})
    assert ui._events_for_line([1], 0, 0, "history")[3] == "active"
    trig({"type": "ui-events", "pid": "A", "source": "inc:INC-0007"})
    assert ui._events_for_line([1], 0, 0, "fleet") == ("events", "A", "目前篩選：A 線", "all", "INC-0007")


def test_no_model_line_and_titles_point_to_the_tabs():
    """WHY（L1 留下）：L1 時還沒有分頁，沒有現役模型的線只能指到「版本紀錄」；分頁有了以後要指到上方「模型與版本」分頁，
    不能指向舊的入口。頁首副標寫明網址可以存書籤、傳給同事。"""
    status = _text(ui._run("fleet", None, None, 60)[0])
    assert "「模型與版本」分頁" in status and "版本紀錄啟用" not in status
    assert "網址" in wb.TITLES["fleet"][1] and "分頁" in wb.TITLES["fleet"][1]
    assert wb.TITLES["results"] == wb.TITLES["fleet"]
