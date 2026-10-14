"""P1 17a 補測試與小修（docs/handoff/post_p2_plan.md「P1 留下、尚未排批的小問題」）——WHY 測試（Rule 9）。

WHY 總述：
- 只補測試的六項（程式目前是對的）：P1-6 A2 的產線頁證據區與 CSV 匯出要用「這個模型自己的驗收紀錄」判定換線回來；
  `wb.reentry_model_flags`（加強檢查沒開、誤報偏高兩句提醒，誤報計法跟著目前判斷規則）；即時資料流線的證據區「沒有判定資料」區塊；UI-G1 試抓
  等待文字「只發一次請求、不重試、約 10 秒」；UI-G2 沒有時差的待辦「開案」仍寫台灣時間、`_same_evidence` 舊紀錄防護。
  這些在 P1 各批的變異測試中「拿掉功能也不會紅」，等於沒有保護：改壞時使用者會看到「乾淨回來了」被說成「沒看到持續
  偏移」（或反過來）、提醒消失、即時線寫成「共 0 次」、等待提示失真、開案時間差 8 小時、舊版本無法回退。
- 兩個已確認的錯誤（先寫會紅的測試再修）：精靈只勾 1 個參數按「建立模型」時 `_build` 只回 4 個值、callback 有 5 個輸出，
  Dash 報錯、使用者看不到「監控參數至少需選 2 個」；頁首沒填目前使用者時，「模型檔已存在」「沒存檔」兩個失敗出口不提示
  紀錄寫成「未具名」（建模拋例外的出口有提示），同一件事三個出口說法不一。提示的條件也用測試釘住：這一下沒有寫任何
  紀錄（建立產線之前就失敗）時不提示；沿用這次精靈以「未具名」建立的產線再失敗時，照 G3 原條件提示。

設計：docs/handoff/post_p2_plan.md（P1 留下、尚未排批的小問題）；規格 docs/handoff/specs/P1-17a.md。
"""
import ast
import copy
import csv
import io
import os
from pathlib import Path

import pytest
from dash import html, no_update

from frontend import demo_app as ui
from frontend import replay_workspace as rw
from frontend import workbench as wb
from health_index.deploy import activation, demo, monitor, policy
from health_index.deploy.assets import AssetStore
from test_line_page_l1 import _fleet_app, _page, _point_ui
from test_monitor_stream import _csv, _env, _line, _write
from test_monitor_stream import _run as _monitor_run
from test_reentry import _claims_clean
from test_reentry_ui import _find, _text, line  # noqa: F401（line 是 pytest 夾具）
from test_ui_priority_shell_g3 import _fail_with, _new, _wizard_env
from test_ui_residue_g2 import _SHOWN, _UTC, _incident

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；本檔會 import demo_app、建產線與工作區，再確認一次不是專案的 data/
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))

_SCREEN = wb.LINE_SCREENS[0]  # 產線頁（L1 起為 "fleet"）


def _bundle(line):
    return {"bundle_path": line.bundle_path, "dataset": "synthetic", "process_id": line.pid,
            "display_name": "合成線", "model_id": line.rec["id"]}


def _strong(rec):
    """同一份驗收紀錄，只把已知偏移那段改成「量了 20 個時段、20 個都抓到」：偵測率下限夠高，乾淨的回歸段才會寫
    「乾淨回來了」（synthetic 原本 5/5 只會寫「沒看到持續偏移」，有沒有傳驗收紀錄畫面看起來一樣，測不出來）。"""
    acc = copy.deepcopy(rec["acceptance"])
    acc["drift"] = dict(acc["drift"], single=20, scored=20)
    return acc


def _reentry_table(status):
    tables = [t for t in _find(status, html.Table) if "回來的時間" in _text(t)]
    assert len(tables) == 1, len(tables)
    return tables[0]


# ---------------------------------------------------------------- 1. P1-6 A2：證據區與 CSV 用這個模型的驗收紀錄

def test_t17a_1a_evidence_area_judges_with_the_models_own_acceptance(line, monkeypatch):
    """T-17a-1a WHY（devlog 2026-10-10 P1-6 A2 待補）：產線頁下方證據區（_run）若不再把模型紀錄的驗收證據與啟用方式
    傳給 score_timeline，判定會一律降成「未驗證」——驗收夠強的模型永遠寫不出「乾淨回來了」，效能未驗證啟用的模型又可能
    寫出不該有的「乾淨回來了」。三種紀錄各看一次：實際紀錄（5/5，寫偵測率下限、不寫「沒有用已知偏移驗證過」）、
    偏移段 20/20（表格宣稱乾淨）、同一份 20/20 但啟用方式是效能未驗證（不宣稱乾淨、寫沒有驗證過）。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    page = _text(ui._run(_SCREEN, _bundle(line), "synthetic", 60)[0])
    assert "偵測率只能確定在" in page and "沒有用已知偏移驗證過" not in page
    assert "加強檢查沒有開" not in page and "誤報有證據偏高" not in page  # 前置：實際紀錄兩句提醒都不成立
    strong = _strong(line.rec)
    monkeypatch.setattr(ui, "_bundle_model", lambda b: dict(line.rec, acceptance=strong))
    assert _claims_clean(_text(_reentry_table(ui._run(_SCREEN, _bundle(line), "synthetic", 60)[0])))
    monkeypatch.setattr(ui, "_bundle_model",
                        lambda b: dict(line.rec, acceptance=strong, activation_mode=activation.UNVERIFIED_MODE))
    status = ui._run(_SCREEN, _bundle(line), "synthetic", 60)[0]
    assert not _claims_clean(_text(_reentry_table(status))) and "沒有用已知偏移驗證過" in _text(status)


def test_t17a_1b_csv_export_uses_the_same_acceptance_as_the_page(line, monkeypatch):
    """T-17a-1b WHY（同上）：匯出 CSV（_dl_timeline）的 reentry_zh 要和畫面同一句；若匯出不傳驗收紀錄或啟用方式，CSV 會
    跟畫面說不同的話（畫面「乾淨回來了」、CSV「沒看到持續偏移」，或效能未驗證的模型在 CSV 宣稱乾淨）。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    strong = _strong(line.rec)
    for fake, clean in ((dict(line.rec, acceptance=strong), True),
                        (dict(line.rec, acceptance=strong, activation_mode=activation.UNVERIFIED_MODE), False)):
        monkeypatch.setattr(ui, "_bundle_model", lambda b, f=fake: f)
        data, _msg = ui._dl_timeline(1, _bundle(line))
        rows = list(csv.DictReader(io.StringIO(data["content"])))
        assert any(_claims_clean(r["reentry_zh"]) for r in rows) is clean, (clean, {r["reentry_zh"] for r in rows})


# ---------------------------------------------------------------- 2. wb.reentry_model_flags

def _acc2(fwer=True, outside=None, inside=None):
    """schema 2 驗收紀錄的最小形狀（只放 reentry_model_flags 會讀的欄位）。"""
    acc = {"schema": 2, "groups": {
        "outside": outside or {"source": "truth_normal", "scored": 60, "single": 0, "eligible": 59, "persistent": 0},
        "inside": inside or {"source": "full_fit", "scored": None, "single": None, "eligible": None, "persistent": None}}}
    if fwer is not None:
        acc["fwer_rule"] = {"enabled": fwer}
    return acc


_HIGH = {"source": "truth_normal", "scored": 60, "single": 30, "eligible": 59, "persistent": 20}
_SINGLE_ONLY = {"source": "truth_normal", "scored": 60, "single": 30, "eligible": 59, "persistent": 0}
_ONE_OF_ONE = {"source": "truth_normal", "scored": 1, "single": 1, "eligible": 1, "persistent": 1}
_NONE = {"fwer_on": None, "fpr_high": None}


def test_t17a_2a_reentry_model_flags_reads_only_the_acceptance_record():
    """T-17a-2a WHY（devlog 2026-10-10 P1-6 A2 待補：改成永遠回傳「沒開、偏高」也不會紅）：換線回來區塊的兩句提醒
    只能依模型的驗收紀錄——查不到或舊格式就不說（None，不猜）；加強檢查照紀錄的 fwer_rule.enabled；誤報偏高與啟用
    關卡同一個判斷（activation.fpr_exceeds：95% 下限超過 5% 才算，1/1 不算），兩組（段外、段內）任一組超標就算，
    計法跟著判斷規則的連續幾段才告警（alarm_count=1 看單窗，預設 2 看持續）。"""
    f = wb.reentry_model_flags
    assert f(None) == f({}) == f({"acceptance": None}) == _NONE
    assert f({"acceptance": {"schema": 1, "fwer_rule": {"enabled": False}, "groups": {"outside": _HIGH}}}) == _NONE
    assert f({"acceptance": _acc2()}) == {"fwer_on": True, "fpr_high": False}
    assert f({"acceptance": _acc2(fwer=False)})["fwer_on"] is False
    assert f({"acceptance": _acc2(fwer=None)})["fwer_on"] is None
    assert f({"acceptance": _acc2(outside=_HIGH)})["fpr_high"] is True
    assert f({"acceptance": _acc2(inside=_HIGH)})["fpr_high"] is True
    single = {"acceptance": _acc2(outside=_SINGLE_ONLY)}
    assert f(single)["fpr_high"] is False and f(single, {"alarm_count": 2})["fpr_high"] is False
    assert f(single, {"alarm_count": 1})["fpr_high"] is True
    assert f({"acceptance": _acc2(outside=_ONE_OF_ONE)})["fpr_high"] is False


def test_t17a_2b_evidence_area_shows_the_model_warnings_from_flags(line, monkeypatch):
    """T-17a-2b WHY：證據區要把這兩句提醒真的帶到畫面（_run 傳 reentry_model_flags 的結果給 reentry_block）；
    模型紀錄寫加強檢查沒開、段外持續告警 59/59 時，兩句都要出現（實際紀錄兩句都不出現，見 T-17a-1a 前置）。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    acc = copy.deepcopy(line.rec["acceptance"])
    acc["fwer_rule"] = dict(acc["fwer_rule"], enabled=False)
    acc["groups"]["outside"] = dict(acc["groups"]["outside"], scored=60, single=60, eligible=59, persistent=59)
    monkeypatch.setattr(ui, "_bundle_model", lambda b: dict(line.rec, acceptance=acc))
    page = _text(ui._run(_SCREEN, _bundle(line), "synthetic", 60)[0])
    assert "加強檢查沒有開" in page and "誤報有證據偏高" in page


def test_t17a_2c_evidence_area_follows_the_current_false_alarm_basis(line, tmp_path, monkeypatch):
    """T-17a-2c WHY：「誤報有證據偏高」要跟啟用關卡用同一個計法——目前判斷規則的「連續幾段才告警」（_run 把
    _current_criteria 的結果傳給 reentry_model_flags）。若改成不傳（一律預設 2 段），判斷規則改成 1 段就告警時，
    啟用關卡說誤報偏高、證據區卻不說，兩處說法不一。段外只有單窗告警高（30/60）、持續告警 0 時才分得出來。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path))  # 乾淨的判斷規則；不改 module 共用夾具的工作區
    acc = copy.deepcopy(line.rec["acceptance"])
    acc["groups"]["outside"] = dict(acc["groups"]["outside"], scored=60, single=30, eligible=59, persistent=0)
    monkeypatch.setattr(ui, "_bundle_model", lambda b: dict(line.rec, acceptance=acc))
    assert "誤報有證據偏高" not in _text(ui._run(_SCREEN, _bundle(line), "synthetic", 60)[0])  # 預設 2 段：看持續
    policy.update(str(tmp_path), "acceptance_alarm_count", 1, by="王小明", reason="17a 測試：一段就告警")
    assert "誤報有證據偏高" in _text(ui._run(_SCREEN, _bundle(line), "synthetic", 60)[0])  # 改成 1 段：看單窗


# ---------------------------------------------------------------- 3. 即時資料流線的「沒有判定資料」

def _stream_page(tmp_path, monkeypatch, *, strip=False):
    """一條綁了檔案資料來源的即時線，自動監控評過一輪；回傳合併產線頁 (摘要, 證據區)。strip=True：讓 monitor.line_view
    回傳的內容不帶任何換線回來判定欄位（鍵名以 reentr 開頭者），模擬「這份時間線沒有判定資料」（P1-6 B 之前的即時線、
    或 B 之後讀不到判定的情況）。"""
    env = _env(tmp_path, monkeypatch)
    ln = _line(env, "即時線")
    _write(ln.folder, _csv(range(0, 60), drift=range(40, 60)))
    assert _monitor_run(env).exit_code == 0
    _point_ui(monkeypatch, env.reg, env.models, env.incidents, env.data)
    if strip:
        real = monitor.line_view

        def no_judgement(*a, **k):
            view = real(*a, **k)
            for part in (view, view.get("stream") or {}, view.get("line") or {}):
                for key in [x for x in part if str(x).startswith("reentr")]:
                    del part[key]
            return view
        monkeypatch.setattr(monitor, "line_view", no_judgement)
    return _page(_fleet_app(env.reg, env.models, env.incidents, env.data), ln.p["id"], env.reg, env.models, env.data)


def test_t17a_3a_stream_line_page_has_exactly_one_reentry_block(tmp_path, monkeypatch):
    """T-17a-3a WHY（devlog 2026-10-10 P1-6 A2 待補）：即時線的合併產線頁（摘要＋證據區）合起來**恰好一份**「換線回來的
    那一段」區塊——重複兩份會讓人以為有兩次判定、或兩份數字不同時不知道信哪一份。
    （與既有測試的差別：「即時線證據區有這個區塊」在 P1-6 B 之後已由 test_reentry_monitor::
    test_b_line_page_shows_stream_reentries_todo_and_marks 守住（拿掉 _live_result 的 reentry_block 它也會紅）；
    test_line_page_l1::test_tu18 的「恰好一份」只走靜態線。本條新增的保護是即時線的「恰好一份」。）"""
    detail, status = _stream_page(tmp_path, monkeypatch)
    assert "即時資料流" in _text(status)  # 前置：證據區走的是即時線（_live_result）
    titles = [x for x in _find([detail, status], html.Div) if x.children == wb.REENTRY_TITLE]
    assert len(titles) == 1


def test_t17a_3b_stream_evidence_without_judgement_data_says_so_not_zero(tmp_path, monkeypatch):
    """T-17a-3b WHY（Rule 12；reentry 設計 §4.3 R2-M5）：即時線沒有判定資料時，只能寫「這份時間線沒有換線回來的判定資料」，
    不能寫成「共 0 次換線回來」或「這段資料沒有換線回來的段落」——那是在沒有資料時下結論。
    （與既有測試的差別：test_reentry_ui::test_tr18f 只直接呼叫 wb.reentry_block／fleet._realtime_view；這條經
    demo_app._live_result 組 rt 的那一步——rt 只能收 line_view 真的有的判定欄位，不能補成空的。）"""
    _detail, status = _stream_page(tmp_path, monkeypatch, strip=True)
    text = _text(status)
    assert wb.REENTRY_NO_DATA in text
    assert "次換線回來" not in text and "這段資料沒有換線回來的段落" not in text


# ---------------------------------------------------------------- 4. UI-G1 試抓「不重試」

def test_t17a_4_trial_fetch_sends_one_request_with_its_own_timeout_as_the_wait_text_says(tmp_path):
    """T-17a-4 WHY（devlog 2026-10-10 UI-G1 已知限制：只綁了逾時預設值、沒鎖「不重試」）：等待提示寫「只發一次請求、
    不重試，約 10 秒沒有回應就停止」。試抓遇到會被重試的暫時錯誤（503）、而且設定寫了重試 3 次、逾時 5 秒時，實際也
    必須只發 1 次、用 10 秒逾時；網頁的試抓呼叫不另給逾時。日後若讓試抓重試或改逾時，這條會紅，提醒同步改提示。
    （提示文字含「不重試」「10 秒」與 test_spec 逾時預設值 10 已由 test_ui_common_g1::test_tk2b_* 鎖住，這裡不重複；
    這條只補「只發一次請求」的字與實際行為。）"""
    from health_index.deploy.ingest import SourceCatalog
    from test_ingest_api import ENV, _conn
    calls = []

    def busy(url, params, headers, timeout):
        calls.append(timeout)
        return 503, "application/json", b'{"error": "busy"}'
    draft = {"kind": "api", "title": "草稿",
             "connection": _conn("https://pims.example/api/history", retries=3, timeout_s=5)}
    r = SourceCatalog(tmp_path / "ws").test_spec(draft, start="2026-10-08T00:00:00+08:00",
                                                 end="2026-10-08T00:29:00+08:00", environ=ENV, fetch=busy)
    assert not r["ok"] and r["error"]["retryable"]  # 前提：是「會被重試」的暫時錯誤
    assert calls == [10]
    assert "只發一次請求" in (wb.BUSY_LABELS["api_test"][1] or "")
    seen = 0
    for name in sorted(os.listdir(_ROOT / "frontend")):
        if not name.endswith(".py"):
            continue
        tree = ast.parse((_ROOT / "frontend" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "test_spec":
                seen += 1
                keys = [k.arg for k in node.keywords]
                assert None not in keys, name  # None＝用 ** 展開帶參數，看不出有沒有帶逾時
                assert not set(keys) & {"timeout_s", "fetch"}, name
    assert seen >= 1  # 前置：網頁端確實有試抓呼叫（撰寫時只有 api_sources.py 一處）


# ---------------------------------------------------------------- 5. UI-G2：開案時間、_same_evidence 舊紀錄

def test_t17a_5a_opened_time_of_a_timezone_less_incident_is_still_taiwan_time():
    """T-17a-5a WHY（devlog 2026-10-10 UI-G2 補充：T-V8 沒鎖住）：資料沒有時差（naive_time）只影響「資料時間」的寫法；
    「開案」是系統時鐘、有時區，一律寫台灣時間。若開案也套用資料時間的規則，會寫成「資料未標時區」（或差 8 小時）。
    （與既有測試的差別：test_ui_residue_g2::test_tv8_event_card_opened_time_* 只用有時差的待辦；test_tv8_data_time_* 用
    沒有時差的待辦，但把開案那一格排除在檢查之外。）"""
    from health_index.deploy.episodes import utc_text
    naive = _incident(detected_at=utc_text("2026-10-09 11:00:00"), opened_at=_UTC, episode={"naive_time": True})
    card = _text(wb.event_list({"incidents": [naive]}, {"P": "A 線"}, "active"))
    assert f"開案：{_SHOWN}" in card, card
    assert "資料時間：2026-10-09 11:00（資料未標時區）" in card, card


def test_t17a_5b_old_evidence_records_missing_fields_are_never_the_same_content():
    """T-17a-5b WHY（devlog 2026-10-10 UI-G2 補充：舊紀錄的 None 防護沒有測試）：「內容相同」會擋下切換、停用回退選項。
    證據缺種類、編號或模型角色的舊紀錄無法證明相同，不能被當成相同——否則兩筆缺 role 的舊版本互相「相同」，使用者
    回退不了。內容完全相同時照樣判相同（G2 V1 的原意）。"""
    from health_index.deploy.replay_workspace import _same_evidence
    full = {"kind": "validation", "id": "r1", "role": "candidate"}
    assert _same_evidence(full, dict(full))
    assert not _same_evidence(full, dict(full, role="reference"))
    old = {"kind": "validation", "id": "r1"}
    assert not _same_evidence(old, dict(old))
    blank = {"kind": None, "id": None, "role": None}
    assert not _same_evidence(blank, dict(blank))
    assert not _same_evidence(None, None) and not _same_evidence(full, None)
    at = "2026-10-01T00:00:00+00:00"
    history = [{"id": "b0", "revision": 0, "title": "舊報告", "created_at": at, "evidence": dict(old)},
               {"id": "b1", "revision": 1, "title": "舊報告", "created_at": at, "evidence": dict(old)}]
    opts = rw.history_options(history, "b1")
    assert [o["disabled"] for o in opts] == [False, True]
    assert "內容與目前使用中相同" not in opts[0]["label"]


# ---------------------------------------------------------------- 6. _build 少選參數的提早返回

def _build_outputs():
    # 讀 Dash 註冊的輸出（Dash 4.4.1 實測：callback_map 每筆的 "output" 是 Output 物件清單）；升級 Dash 後取不到時見規格 §10-8
    cb = next(c for c in ui.app.callback_map.values() if getattr(c.get("callback"), "__name__", None) == "_build")
    return [(o.component_id, o.component_property) for o in cb["output"]]


def test_t17a_6a_too_few_parameters_returns_one_value_per_output_and_says_why(tmp_path, monkeypatch):
    """T-17a-6a WHY（2026-10-11 UI-G3 實作者發現、主代理確認）：只勾 1 個參數按「建立模型」時，_build 提早返回只回 4 個值，
    callback 有 5 個輸出，Dash 拋錯（伺服器 500）——畫面沒有任何提示。回傳個數必須等於輸出個數、寫明
    「監控參數至少需選 2 個」；這一下沒建線，wiz-created 不能被改（帶著上次建立的線的話，清掉會讓下一次多開一條同名線）。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    before = {"process_id": "反應器甲線-1", "dataset": "synthetic", "display_name": "反應器甲線", "attempts": 1}
    out = ui._build(1, {"mode": "new"}, "反應器甲線", "synthetic", {"range": [0, 300]}, [0, 300], 60, ["x1"],
                    [{"label": "x1", "value": "x1"}, {"label": "x2", "value": "x2"}], before, current_user="王小明")
    outs = _build_outputs()
    assert len(out) == len(outs)
    assert "監控參數至少需選 2 個" in _text(out[outs.index(("build-result", "children"))])
    assert out[outs.index(("wiz-created", "data"))] is no_update
    assert out[outs.index(("registry-refresh", "data"))] is no_update
    assert out[outs.index(("wizard-bundle", "data"))] is None and out[outs.index(("wizard-pending", "data"))] is None
    assert AssetStore(reg).list_processes(include_deleted=True) == []  # 沒有建任何線


def test_t17a_6b_every_return_in_build_matches_the_callback_outputs():
    """T-17a-6b WHY：同一類錯誤（某個出口少回一個值）不能從別的出口回來；_build 每個 return 都必須是 tuple、個數等於
    callback 的輸出個數（日後加輸出時，漏改的出口會紅）。"""
    tree = ast.parse(Path(ui.__file__).read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_build")
    returns = [n for n in ast.walk(fn) if isinstance(n, ast.Return)]
    n = len(_build_outputs())
    assert len(returns) >= 5  # 前置：提早返回、拋例外、模型檔已存在、沒存檔、成功
    bad = [r.lineno for r in returns if not (isinstance(r.value, ast.Tuple) and len(r.value.elts) == n)]
    assert not bad, bad


# ---------------------------------------------------------------- 7. 三個失敗出口都提示「未具名」

_FAILS = {
    "exception": dict(exc=RuntimeError("模擬建模失敗")),
    "artifact_exists": dict(result={"saved": False, "acceptance": {"available": False},
                                    "block_reason": "artifact_exists", "message": "模型檔已存在（模擬），不覆寫。"}),
    "not_saved": dict(result={"saved": False, "acceptance": {"available": False, "error": "資料不足"},
                              "block_reason": "acceptance_unavailable",
                              "block_message": {"reason": "驗收跑不起來（模擬）。", "remedy": "請選更長的正常基準段。"}}),
}


@pytest.mark.parametrize("exit_kind", sorted(_FAILS))
def test_t17a_7_every_failure_exit_says_the_records_were_written_as_unnamed(tmp_path, monkeypatch, exit_kind):
    """T-17a-7 WHY（devlog 2026-10-11 UI-G3 已知限制）：頁首沒填目前使用者時，精靈新建的產線與收回都記成「未具名」。
    原本只有「建模拋例外」的出口提示，「模型檔已存在」「沒存檔」不提示——同樣寫了「未具名」的紀錄，使用者只在其中一種
    失敗看得到。三個出口都要提示恰好一次，而且提示是真的（稽核全是「未具名」）；有填姓名時不提示。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, **_FAILS[exit_kind])
    out = _new(user="")
    text = _text(out[1])
    assert "寫成「未具名」" in text and text.count("頁首沒有填目前使用者") == 1, text
    assert text.endswith("寫成「未具名」。"), text  # 提示是最後一句（§3.2：接在失敗訊息與收回說明之後）
    gone = AssetStore(reg).list_processes(include_deleted=True)
    assert len(gone) == 1 and gone[0]["deleted"]  # 前置：這一下建立過產線、已收回
    assert {a["actor"] for a in AssetStore(reg).audit_log(gone[0]["id"])} == {"未具名"}
    named = _new(user="王小明")
    assert "頁首沒有填目前使用者" not in _text(named[1])


def test_t17a_7b_no_unnamed_note_when_nothing_was_written(tmp_path, monkeypatch):
    """T-17a-7b WHY（Rule 12）：失敗發生在建立產線之前（例：第①關沒選資料；停機門檻衝突、自家資料被擋同理）時，
    這一下沒有任何紀錄寫成「未具名」，就不能說「這次的紀錄寫成未具名」——那是誤報。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    out = ui._build(1, {"mode": "new"}, "反應器甲線", "", {"range": [0, 300]}, [0, 300], 60, [], [], None,
                    current_user="")
    text = _text(out[1])
    assert "請先在第①關選擇資料" in text, text  # 前置：在建立產線之前就擋下
    assert "頁首沒有填目前使用者" not in text, text
    assert AssetStore(reg).list_processes(include_deleted=True) == []


def test_t17a_7c_retry_on_the_line_this_wizard_kept_still_reminds_unnamed(tmp_path, monkeypatch):
    """T-17a-7c WHY（§10-5 的選擇用測試釘住）：收回失敗時 wiz-created 仍帶著這次精靈以「未具名」建立的產線；下一次按
    「建立模型」沿用它再失敗，提示照 G3 原條件仍要出現一次（這條線本身就是「未具名」建的）。日後要收窄或放寬這個條件，
    這條會紅，必須連同規格與手冊一起改，不能悄悄改。"""
    reg, _ = _wizard_env(monkeypatch, tmp_path)
    _fail_with(monkeypatch, exc=RuntimeError("模擬建模失敗"))

    def refuse(*a, **k):
        raise ValueError("模擬收回失敗")
    monkeypatch.setattr(demo, "discard_new_process", refuse)
    first = _new(user="")
    assert (first[4] or {}).get("process_id")  # 前置：收回失敗，wiz-created 仍帶著這條線
    second = _new(first[4], user="")
    assert _text(second[1]).count("頁首沒有填目前使用者") == 1, _text(second[1])
    assert len(AssetStore(reg).list_processes()) == 1  # 沿用同一條線，沒有多開
