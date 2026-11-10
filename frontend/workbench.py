"""Task-oriented presentation helpers; detector decisions stay in health_index."""
import json
from urllib.parse import parse_qs, urlencode

from dash import Output, ctx, dcc, html
from dash.exceptions import MissingCallbackContextException
from health_index.deploy import catalog, policy, validity
from health_index.deploy.activation import (ACTIVATE_UNVERIFIED, CAN_ACTIVATE_UNVERIFIED, EVIDENCE_FLAG,
                                            EVIDENCE_UNVERIFIED, PERFORMANCE_UNVERIFIED, UNVERIFIED_ACK_TEXT,
                                            UNVERIFIED_TAG, is_unverified)
from health_index.deploy.events import SEVERITY_ZH, IncidentStore, closed_by_text, history_lines

BLUE = "#2457a7"
RED = "#b42332"
GREEN = "#23734d"
AMBER = "#946200"
GRAY = "#637080"
# 2026-11 AF7b：限制網路內資料不得離開公司網路（試用指南第 0 章、C03 只連本機）。plotly.js v4 每張圖的工具列預設有
# 「Share chart」（showSendToCloud 預設開），按下去會把整張圖的資料送到外部網站；每一個 dcc.Graph 都用這組設定，
# 原本有別的設定就寫成 {**GRAPH_CONFIG, ...}（tests/test_network_safety.py 掃描 frontend/ 每一個 dcc.Graph）。
GRAPH_CONFIG = {"displaylogo": False, "showSendToCloud": False, "showEditInChartStudio": False}
NAV = [("nav-home", "home", "日常工作", "製程監控"),
       ("nav-events", "events", "日常工作", "告警待辦"),
       ("nav-settings", "settings", "工程工具", "監控設定"),
       ("nav-data", "data", "工程工具", "資料管理"),
       ("nav-analysis", "analysis", "工程工具", "歷史分析")]
PARENTS = {"fleet": "home", "results": "home", "wizard": "settings", "history": "settings",
           "batchwiz": "analysis", "batchquick": "analysis", "segview": "analysis",
           "batchaudit": "analysis"}  # 2026-11 AF7：審查頁（畫面叫「驗證」）
# 畫面流程定稿 L2（§2.6）：產線頁三個分頁共用的副標
LINE_PAGE_SUBTITLE = ("這條產線的趨勢、待辦與模型版本分成三個分頁；網址帶著產線與分頁，可以存成書籤或傳給同事"
                      "（對方要自己填目前使用者）。")
TITLES = {"home": ("製程監控", "日常工作 / 狀態與下一步"),
          "events": ("告警待辦", "日常工作 / 查看證據、認領、留下處置紀錄"),
          "settings": ("監控設定", "工程工具 / 製程名冊與連續監控基準"),
          "analysis": ("歷史分析", "工程工具 / 離線分析與已保存的報告"),
          "data": ("資料管理", "加入資料、檢查或建立候選，再驗證並選擇首頁使用的版本。"),
          # 畫面流程定稿 L1（§2.1）：原「產線明細」與「異常證據」合成同一頁（產線頁）
          "fleet": ("製程監控 / 產線頁", LINE_PAGE_SUBTITLE),
          "batchwiz": ("歷史分析 / 訓練批次品質模型", "逐步設定：自行挑選基準批次、調整特徵，再驗證品質預測。"),
          'batchquick': ('歷史分析 / 訓練批次品質模型', '簡易設定：先選資料、確認合格基準，再建立模型與驗證。'),
          # 2026-11 AF7（施工圖 W3c §3.8）：審查頁，畫面上叫「驗證」
          "batchaudit": ("歷史分析 / 用已存模型驗證其他資料",
                         "選一個已保存的品質模型，驗證建模時沒用到的資料（同一條線的別段時間，或別條線）。"),
          "wizard": ("監控設定 / 建立連續監控基準", "完成後登錄此製程的模型版本，供製程監控與歷史回播使用。"),
          "results": ("製程監控 / 產線頁", LINE_PAGE_SUBTITLE),  # 舊名，只供相容（L1）
          "history": ("監控設定 / 模型版本紀錄", "追溯目前版本、驗收結果及歷史變更。"),
          "segview": ("歷史分析 / 時段差異比較", "比較參數曲線與統計差異；不建立監控模型或告警。")}


# 畫面流程定稿 L1（§2.3）：產線頁（合併後）的畫面名；"results" 是舊的「異常證據」頁名，只為相容既有呼叫保留
LINE_SCREENS = ("fleet", "results")
_RUN_KEY_FIELDS = ("process_id", "bundle_path", "dataset", "model_id", "offline_binding")


def run_key(bundle):
    """產線頁完整趨勢的身分（L1 §2.3）：同一條線、同一個模型（含套用版本）算出的結果才算同一份。只取這幾個欄位、
    排序後的 JSON（顯示名稱等不影響計算的欄位不算）；沒有 bundle（沒有現役模型）也是一個固定的鍵。"""
    b = bundle if isinstance(bundle, dict) else {}
    return json.dumps({k: b.get(k) for k in _RUN_KEY_FIELDS}, sort_keys=True, ensure_ascii=False, default=str)


# ---------------- 畫面流程定稿 L2（§2.6）：網址與分頁 ----------------
# 網址鍵與值一旦發出去（書籤、傳給同事）就不能改名：line／tab／page；tab 的值 events／versions（trend 省略）；page 的值就是
# 畫面名（URL_PAGES）。T-U1 用固定字串鎖住。
LINE_TABS = (("trend", "趨勢與異常"), ("events", "待辦"), ("versions", "模型與版本"))
TAB_SCREENS = {"trend": "fleet", "events": "events", "versions": "history"}
URL_PAGES = ("events", "settings", "data", "analysis", "wizard", "segview", "batchquick", "batchwiz",
             "batchaudit")  # 2026-11 AF7：審查頁（W3c §4.3：網址值一旦發出去不能改）


def _home_state():
    return {"page": "home", "line": None, "tab": None}


def page_state(screen, *, line=None, evt_line=None, hist_line=None):
    """目前畫面 → 網址要表達的狀態 ``{"page", "line", "tab"}``（L2 §2.6；純函式）。產線頁三個分頁——fleet／results＋
    fleet-line、events＋evt-product、history＋hist-proc——是 ``page="line"``；不帶線的告警待辦是 ``page="events"``；不帶線的
    版本頁歸監控設定；URL_PAGES 裡的畫面照名字；其餘（home、沒有線的 fleet、None、未知）是首頁。"""
    if screen in LINE_SCREENS and line:
        return {"page": "line", "line": str(line), "tab": "trend"}
    if screen == "events" and evt_line:
        return {"page": "line", "line": str(evt_line), "tab": "events"}
    if screen == "history":
        if hist_line:
            return {"page": "line", "line": str(hist_line), "tab": "versions"}
        return {"page": "settings", "line": None, "tab": None}
    if screen in URL_PAGES:
        return {"page": screen, "line": None, "tab": None}
    return _home_state()


def url_search(state):
    """狀態 → 標準網址查詢字串（每個狀態只有一種寫法；首頁＝""）。產線代號一律 urlencode（中文、空白、&、+、% 都安全）；
    參數順序固定 line、tab；tab=trend 省略。"""
    state = state if isinstance(state, dict) else {}
    page = state.get("page")
    if page == "line" and state.get("line"):
        pairs = [("line", str(state["line"]))]
        if state.get("tab") in ("events", "versions"):
            pairs.append(("tab", state["tab"]))
        return "?" + urlencode(pairs)
    if page in URL_PAGES:
        return "?" + urlencode([("page", page)])
    return ""


def parse_search(search):
    """網址查詢字串 → 狀態（容錯、不拋例外；None、空字串、亂碼都可以）。有 line 就是產線頁（同時有 page 時以 line 為準；
    重複的鍵取第一個）；tab 不是 events／versions 一律當趨勢；page 不在 URL_PAGES（含空的、亂打的、home）→ 首頁。
    不查登錄：找不到的產線、沒有進度的精靈由 demo_app._url_target 處理。"""
    q = parse_qs(str(search or "").lstrip("?"))
    line = (q.get("line") or [""])[0]
    if line:
        tab = (q.get("tab") or ["trend"])[0]
        return {"page": "line", "line": line, "tab": tab if tab in ("events", "versions") else "trend"}
    page = (q.get("page") or [""])[0]
    if page in URL_PAGES:
        return {"page": page, "line": None, "tab": None}
    return _home_state()


def line_tabs(pid, name, status, n_todo, active, *, pending=False, removed=False):
    """產線頁的分頁列（L2 §2.6）：「產線：名稱」＋燈號（基本燈號字與首頁相同 STATUS_LABELS；首頁另有的「○ 待啟用（vN）」
    「停機門檻需設定」不帶；status=None＝不顯示：沒有這條線已算好的燈號，或不在趨勢分頁）＋三個分頁按鈕（順序固定：
    趨勢、待辦、版本；目前分頁帶 aria-current="page"）。按鈕 id 沿用既有路由（不新增路由 callback）：趨勢 {"type":"line-tab","pid"}
    （_open_line）、待辦 {"type":"ui-events","pid","source":"tab"}（_events_for_line）、版本
    {"type":"ui-history","pid","source":"tab"}（_enter_history）——source="tab" 讓它們和首頁列的同類按鈕不同 id。
    待辦數 n_todo=None＝讀不到，寫「件數讀不到」不寫 0。已移除的線只留「模型與版本」（還原入口在那裡）。
    分頁只換頁，不得用 danger 樣式（T-D2 反向規則）。"""
    head = [html.Strong(f"產線：{name}")]
    if removed:
        head += [html.Span("已移除", className="pg-status unknown"), html.Small("可在「模型與版本」查看紀錄與還原")]
    elif status is not None:
        head.append(html.Span(STATUS_LABELS.get(status, "未知"), className=f"pg-status {status}"))
        if pending:
            head.append(html.Small("待確認：最後一段單次超標"))
    ids = {"trend": {"type": "line-tab", "pid": pid}, "events": {"type": "ui-events", "pid": pid, "source": "tab"},
           "versions": {"type": "ui-history", "pid": pid, "source": "tab"}}
    labels = dict(LINE_TABS)
    labels["events"] = "待辦（件數讀不到）" if n_todo is None else f"待辦（{n_todo}）"
    tabs = [html.Button(labels[key], id=ids[key], n_clicks=0,
                        className="pg-line-tab active" if key == active else "pg-line-tab",
                        **({"aria-current": "page"} if key == active else {}))
            for key, _ in LINE_TABS if not removed or key == "versions"]
    return html.Div([html.Div(head, className="pg-line-tabs-head"),
                     html.Nav(tabs, className="pg-line-tabs-row", **{"aria-label": "這條產線的分頁"})],
                    className="pg-line-tabs")


# 畫面流程定稿 L4（§2.7）：「模型與版本」分頁的版本時間軸與步驟條。只重排既有紀錄（登錄的模型版本 v、工作區版本 rN），
# 不新增資料、不重算；用語一律「工作區版本 rN」（§1.5 #28：「工作區 rN」的字面被 version_cells 與已存待辦比對，不改名）。
CURRENT_MARK = "← 目前使用"


def _time_key(value):
    """排序用：紀錄時間換成同一個時區比（字串排序會把 +08:00 與 UTC 混著排錯）；沒有或讀不懂的排最後。"""
    import pandas as pd
    try:
        t = pd.Timestamp(value) if value else None
    except (TypeError, ValueError):
        t = None
    if t is None or pd.isna(t):
        return (1, 0.0)
    if t.tzinfo is None:  # 系統寫的紀錄時間都帶時區；萬一沒有，當成台灣時間比（只影響排序，畫面照 shown_time 標「未標時區」）
        t = t.tz_localize("Asia/Taipei")
    return (0, t.timestamp())


def version_golden_cell(m):
    """版本表「golden」格（A7）：自家資料寫建模時選的正常基準段（TF-2 存的 provenance.baseline_span，列號與精靈
    第②關「進階：自選連續區間」同一套），訓練用的列不同時括號附上；示範資料與沒有 baseline_span 的舊紀錄只有
    golden_range（＝訓練用的列，前後各半時只有前半），照實標「訓練用的列」，不猜當時選的段。"""
    span = ((m.get("provenance") or {}).get("baseline_span") or {}).get("rows")
    g = m.get("golden_range")
    if span:
        s, e = int(span[0]), int(span[1])
        extra = f"（訓練用 [{int(g[0])}, {int(g[1])}]）" if g and [int(g[0]), int(g[1])] != [s, e] else ""
        return f"選段 [{s}:{e}]{extra}"
    return f"訓練用的列 [{int(g[0])}, {int(g[1])}]" if g else "讀不到"


def version_params_cell(columns):
    """版本表「監控參數」欄（A7）：依模型的參數順序；6 個以內直接列，多於 6 個收合（摘要列前 3 個）；None＝讀不到。"""
    if columns is None:
        return "讀不到"
    cols = [str(c) for c in columns]
    if len(cols) <= 6:
        return f"{len(cols)} 個：" + "、".join(cols)
    return html.Details([html.Summary(f"{len(cols)} 個：{'、'.join(cols[:3])}…（展開）"), html.Div("、".join(cols))])


def version_window_cell(window):
    """版本表「每窗資料筆數」欄（A7；與精靈第③關的標籤同名，等料第 2 步照填）；None＝讀不到。"""
    return "讀不到" if window is None else f"{int(window)} 筆"


def version_timeline(models, bindings, *, current_model_id, head_binding_id, audit=()):
    """模型版本 v 與工作區版本 rN 排成一條（依實際時間；同時間 v 在 r 前，r 依版本號）。回傳列：
    ``{at, when, kind（model／binding）, text, who, detail, current}``。

    - 模型：建立（舊紀錄沒有分開啟用 → 「舊紀錄：建立即為現役」；有 ``pending_activation``／``activated_at`` → 存成待啟用）、
      啟用（``activated_at``；效能未驗證加標示）、刪除（時間取稽核 ``delete_model``，沒有就排最後並寫未記錄）。
    - 工作區版本（``ReplayWorkspace.history``）：``initial`` → 封存原登錄版本的快照 r0；``activate`` → 套用；``rollback`` →
      回退（目標版本讀不到時不猜版本號）。執行人與理由取 ``approval``。
    - ``bindings=None``＝工作區紀錄讀不到：只列 v（畫面由 ``version_timeline_view`` 寫明讀不到，不當成沒有）。
    - 目前使用：有 ``head_binding_id`` → 那一筆 r；否則 ``current_model_id`` 的啟用列（沒有啟用時間就是它的建立列）；兩者
      都沒有（例如使用版本無法判斷）→ 一列都不標。
    - A7：退回（稽核 ``rollback_model``）寫成一列「退回 vX 為現役（刪除 vY）」，那次刪除不另寫「已刪除」；退回後的現役標在
      最後一次退回到它的那一列。
    """
    from health_index.deploy.replay_workspace import evidence_label
    rows = []

    def add(at, kind, text, who="", detail="", key=None, order=0):
        rows.append({"at": at, "when": _record_time(at), "kind": kind, "text": text, "who": str(who or ""),
                     "detail": str(detail or ""), "key": key, "order": order, "current": False})

    deleted_at = {}
    rolled = {}
    for a in audit or ():
        if a.get("action") == "delete_model" and a.get("model_id"):
            deleted_at[a["model_id"]] = a.get("at")
        elif a.get("action") == "rollback_model" and a.get("model_id"):  # A7
            rolled[a["model_id"]] = a
            deleted_at[a["model_id"]] = a.get("at")
    versions = {m.get("id"): m.get("version") for m in models or []}
    for m in models or []:
        n = m.get("version")
        if m.get("pending_activation") or m.get("activated_at"):
            how = "存成待啟用版本"
        else:
            how = "舊紀錄：建立即為現役"
        add(m.get("created_at"), "model", f"建立 v{n}（{how}）", m.get("created_by"), m.get("note"),
            key=("created", m.get("id")))
        if m.get("activated_at"):
            tag = UNVERIFIED_TAG if is_unverified(m) else ""
            note = m.get("activation_note")
            add(m["activated_at"], "model", f"啟用 v{n} 為現役{tag}", m.get("activated_by"),
                f"理由：{note}" if note else "", key=("activated", m.get("id")), order=1)
        if m.get("deleted") and m.get("id") in rolled:  # A7：退回刪的寫成一列「退回 vX 為現役（刪除 vY）」
            r = rolled[m["id"]]
            to_ver = versions.get(r.get("to_model_id"))
            text = (f"退回 v{to_ver} 為現役（刪除 v{n}）" if to_ver is not None else f"退回上一個版本為現役（刪除 v{n}）")
            add(r.get("at"), "model", text, r.get("actor"), f"理由：{r['reason']}" if r.get("reason") else "",
                key=("rollback_to", r.get("to_model_id")), order=2)
        elif m.get("deleted"):
            add(deleted_at.get(m.get("id")), "model", f"v{n} 已刪除", order=2)
    revisions = {b.get("id"): b.get("revision") for b in bindings or []}
    for b in bindings or []:
        r, action = b.get("revision"), b.get("action")
        approval = b.get("approval") or {}
        note = approval.get("note")
        reason = f"理由：{note}" if note else ""
        if action == "initial":
            text = f"封存原登錄版本的快照，記為工作區版本 r{r}"
        elif action == "rollback":
            target = revisions.get(b.get("rollback_id"))
            text = (f"回退：改用工作區版本 r{target} 的內容，記為工作區版本 r{r}" if target is not None
                    else f"回退到較早的版本（讀不到是哪一版），記為工作區版本 r{r}")
        else:
            text = f"套用工作區版本 r{r}（{evidence_label(b.get('evidence'), None)}）"
            if b.get("title"):
                reason = "　".join(x for x in (f"報告：{b['title']}", reason) if x)
        add(b.get("created_at"), "binding", text, approval.get("actor"), reason, key=("binding", b.get("id")),
            order=10 + int(r or 0))
    rows.sort(key=lambda x: (_time_key(x["at"]), x["order"]))
    if head_binding_id:
        want = [("binding", head_binding_id)]
    elif current_model_id:
        want = [("rollback_to", current_model_id), ("activated", current_model_id), ("created", current_model_id)]
    else:
        want = []
    for key in want:  # 退回列取時間最晚的那一列（rows 已依時間排序，從後往前找）
        hit = next((x for x in (reversed(rows) if key[0] == "rollback_to" else rows) if x["key"] == key), None)
        if hit is not None:
            hit["current"] = True
            break
    return rows


def _unreadable_file(exc):
    """例外（含 ``raise … from`` 的原因鏈）裡讀不到的檔案路徑；沒有就回 None。"""
    seen = set()
    while isinstance(exc, BaseException) and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, OSError) and exc.filename:
            return str(exc.filename)
        exc = exc.__cause__ or exc.__context__
    return None


def version_timeline_view(rows, *, bindings_error=None, head_unresolved=False):
    """版本時間軸的畫面（標題、表格、目前使用的那一列加「← 目前使用」）。工作區紀錄讀不到或使用版本無法判斷時明講。
    讀不到時寫白話，不照抄例外原文（L4 驗證回報：「[Errno 2] No such file or directory: …」現場看不懂）；讀得出是哪個
    檔案時另列一行路徑。"""
    notes = []
    if bindings_error:
        path = _unreadable_file(bindings_error)
        notes.append(notice("工作區版本紀錄讀不到",
                            ["工作區版本紀錄的檔案找不到或讀不了。下面只列模型版本 v；這不代表沒有套用過工作區版本。",
                             html.Div(f"讀不到的檔案：{path}", style={"fontSize": "12px"}) if path else None],
                            "unknown"))
    if head_unresolved:
        notes.append(html.P("目前使用的工作區版本無法判斷，所以時間軸不標「目前使用」。", className="pg-help"))
    body = [html.Tr([html.Td(r["when"]), html.Td([r["text"], html.Strong(f"　{CURRENT_MARK}") if r["current"] else None]),
                     html.Td(r["who"] or "—"), html.Td(r["detail"], style={"color": "#51607a"})],
                    className="pg-current-row" if r["current"] else None) for r in rows]
    table = html.Table([html.Thead(html.Tr([html.Th(x) for x in ("時間", "做了什麼", "誰", "理由與說明")])),
                        html.Tbody(body)],
                       style={"width": "100%", "fontSize": "13px", "borderCollapse": "collapse", "marginTop": "6px"})
    return html.Div([html.Div("版本時間軸（監控設定的模型版本 v 與資料管理的工作區版本 r 排在一起）",
                              style={"fontWeight": 500, "marginTop": "12px"}), *notes,
                     table if rows else html.P("還沒有任何版本紀錄。", className="pg-help")])


def lifecycle_steps(pid, *, models, current_model_id, head, activatable=None, revert=None):
    """步驟條「這條線的模型怎麼更新」（L4，§2.7；第一版不算次數）：五步，每顆按鈕 id ``{"type":"ui-step","pid","step"}``
    （demo_app._open_step 帶這條線過去）。另外只寫從紀錄判斷得出的兩種狀態：有待啟用版本 vN（比現役新、未刪除）、目前使用
    工作區版本 rN。head：None＝沒有工作區使用版本；``{"unresolved": 原因}``＝無法判斷（寫無法判斷，不寫成沒有）。
    activatable：``{模型 id: 能不能啟用}``，取自版本表「啟用」欄的同一個判斷（demo_app 讀版本表算好的結果，這裡不另算
    規則）；「⑤」的按鈕依它寫「去啟用 vN」或「看 vN 為什麼還不能啟用」，沒給（判斷不到）寫中性的「看待啟用的 vN」。
    沒有現役模型、也沒有工作區使用版本的線沒有原模型或報告可以驗證：「④」不給按鈕、寫原因。
    revert（A7）：``{"to": 版本號}``＝版本表上方有「退回上一個啟用過的版本」（demo_app 用退回區同一個判斷傳進來，這裡
    不另算；None＝不提供）→「⑤」加「去退回 vN」（只捲到退回區、不塗紅）。
    回傳 ``{"states": [...], "steps": [{key, label, buttons: [{text, id}], note}]}``。"""
    def btn(text, step):
        return {"text": text, "id": {"type": "ui-step", "pid": pid, "step": step}}
    live = [m for m in models or [] if not m.get("deleted")]
    cur = next((m for m in live if m.get("id") == current_model_id), None)
    floor = int(cur["version"]) if cur is not None else -1
    pending = [m for m in live if m.get("pending_activation") and int(m.get("version") or 0) > floor]
    unresolved = isinstance(head, dict) and "unresolved" in head
    bound = isinstance(head, dict) and not unresolved
    states = []
    if pending:
        states.append(f"有待啟用版本 v{max(int(m['version']) for m in pending)}")
    if bound:
        states.append(f"目前使用工作區版本 r{head.get('revision')}")
    elif unresolved:
        states.append("目前使用的工作區版本無法判斷（請到「④ 驗證」處理）")
    has_model = current_model_id is not None
    steps = [
        {"key": "check", "label": "① 檢查新資料",
         "buttons": [btn("去檢查", "check")] if has_model else [],
         "note": (f"到資料管理「用原模型檢查」，會帶入{'原登錄版本' if (bound or unresolved) else '現役'} v{cur['version']}"
                  f"（沒帶入時請在「已保存的連續模型版本」選 v{cur['version']}）。" if cur is not None else
                  "到資料管理「用原模型檢查」。") if has_model else "目前沒有現役模型可以拿來檢查（待啟用版本要先啟用）。"},
        {"key": "candidate", "label": "② 建新模型（候選）",
         "buttons": [btn("去建候選", "candidate") if (live or bound or unresolved) else btn("去建第一個模型", "build")],
         "note": "到資料管理「建立候選並比較」。" if (live or bound or unresolved) else "這條線還沒有模型，進建模精靈建第一個。"},
        {"key": "compare", "label": "③ 和現役比較",
         "buttons": [btn("去比較", "compare")] if (has_model or bound) else [],
         "note": "候選建好後在同一處和現役比較。" if (has_model or bound) else "還沒有現役模型可以比較。"},
        {"key": "validate", "label": "④ 驗證",
         "buttons": [btn("去驗證", "validate")] if (has_model or bound or unresolved) else [],
         "note": "到資料管理「驗證與使用版本」，已選好這條線（沒帶入時請在「監控製程」選這條線）。"
         if (has_model or bound or unresolved) else
         ("這條線還沒有現役模型，沒有原模型或報告可以驗證（待啟用版本要先啟用）。" if live else
          "這條線還沒有模型，建好第一個模型後才有東西可以驗證。")},
    ]
    finish = []
    if pending:
        top = max(pending, key=lambda m: int(m["version"]))
        ok = (activatable or {}).get(top.get("id"))
        n = int(top["version"])
        finish.append(btn(f"去啟用 v{n}" if ok else (f"看 v{n} 為什麼還不能啟用" if ok is False else f"看待啟用的 v{n}"),
                          "activate"))
    if revert:
        finish.append(btn(f"去退回 v{revert['to']}", "revert"))
    if bound or unresolved:
        finish.append(btn("去回退", "rollback"))
    revert_note = (f"要改回上一個啟用過的 v{revert['to']}，用版本表上方的「退回上一個啟用過的版本」（紅框，要填姓名與理由）。"
                   if revert else "")
    if pending and (bound or unresolved):
        note = "啟用在下方版本表（能不能啟用、原因寫在那一列）；這條線首頁用的是工作區版本，回退在資料管理「驗證與使用版本」。"
    elif pending:
        note = "啟用在下方版本表（能不能啟用、原因寫在那一列）。" + revert_note
    elif revert:
        note = revert_note
    elif finish:
        note = "回退在資料管理「驗證與使用版本」。"
    else:
        note = "目前沒有待啟用的版本，也沒有可以回退的工作區版本或更早啟用過的版本。"
    steps.append({"key": "finish", "label": "⑤ 啟用或回退", "buttons": finish, "note": note})
    return {"states": states, "steps": steps}


def lifecycle_bar(info):
    """步驟條的畫面：五步各一格（步驟名、按鈕、一句說明），上方一行目前狀態。按鈕只換頁，不用 danger 樣式（T-D2）。"""
    cells = [html.Div([html.Div(s["label"], style={"fontWeight": 500}),
                       html.Div([button(b["text"], b["id"]) for b in s["buttons"]], className="pg-toolbar"),
                       html.Small(s["note"], className="pg-help")],
                      className="pg-step", style={"flex": "1 1 160px", "minWidth": "150px"})
             for s in info["steps"]]
    states = info["states"]
    return html.Div([html.Div("這條線的模型怎麼更新", style={"fontWeight": 500}),
                     html.Div("　·　".join(states), style={"color": AMBER, "fontSize": "13px"}) if states else None,
                     html.Div(cells, style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "marginTop": "6px"})],
                    className="pg-panel", style={"marginTop": "12px"})


def button(label, id, *, primary=False):
    return html.Button(label, id=id, n_clicks=0, className="pg-button primary" if primary else "pg-button")


def notice(title, text, tone="info"):
    return html.Div([html.Strong(title), html.Div(text)], className=f"pg-notice {tone}", role="status")


# A8（b1，設計 §3.5-H）：儀表例外與故障紀錄讀不到時，首頁、產線頁、證據區同一句
FAULTS_TITLE = "儀表例外與故障紀錄讀不到"


def faults_text(error):
    """``instrument_faults.FaultsUnreadable`` 的訊息（含路徑與原因）＋出路。"""
    return f"{error}，請從備份還原；修好之前自動監控不評分，也不能新增或解除。"


def shown_time(value, *, seconds=False):
    """畫面上的資料／紀錄時間（P0 收尾，最終驗收：多處直接顯示 UTC 或去掉時區的字串，看錯 8 小時）。

    有時區 → 換成台灣時間並標「（台灣時間）」；沒有時區 → 原樣（到分或秒）加「（資料未標時區）」，不猜；
    None 或空字串 → None；讀不懂 → 原樣字串。"""
    if value is None or str(value).strip() == "":
        return None
    import pandas as pd
    fmt = "%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M"
    try:
        t = pd.Timestamp(value)
    except (TypeError, ValueError):
        return str(value)
    if pd.isna(t):
        return str(value)
    if t.tzinfo is None:
        return t.strftime(fmt) + "（資料未標時區）"
    return t.tz_convert("Asia/Taipei").strftime(fmt) + "（台灣時間）"


# ---------- S1：一格一格的慢慢變化（階梯，不算卡值）——產線頁、檢查報告、驗證報告共用（字句全在 validity）----------

def stair_howto():
    """「是什麼問題、資料要怎麼處理」收合區（預設打開：有這種紀錄時人員要先看到怎麼確認）。"""
    return html.Details([html.Summary(validity.STAIR_HOWTO_TITLE), html.P(validity.STAIR_WHAT, className="pg-help"),
                         html.Ol([html.Li(t) for t in validity.STAIR_STEPS])], open=True, className="pg-optional-tools")


def stair_report(result):
    """檢查報告／驗證報告的提醒框＋收合區；``result['stair_inputs']`` 沒有 → ``[]``（舊報告、乾淨資料不變）。"""
    st = (result or {}).get("stair_inputs")
    if not st:
        return []
    names = list(st)
    shown = "、".join(f"{c}（首次 {shown_time(st[c].get('first_ts'))}、最後到 {shown_time(st[c].get('last_ts'))}，"
                     f"共 {st[c].get('windows')} 個時段）" for c in names[:5]) + (f" 等 {len(names)} 支" if len(names) > 5 else "")
    text = [html.P(shown + "：同一個值重複後只往同一個方向一格一格變，多半是匯出時把缺資料的時段用直線補起來又四捨五入，也可能是"
                   "製程很慢地往同一個方向變。這幾支的值照常用來評分（同一時段若有別支儀表卡值，那個時段仍無法判讀）。")]
    m = validity.stuck_beside_stair((result or {}).get("points") or [])
    if m:  # D8：卡值完全落在補值時段裡的那幾支也點名
        text.append(html.P(validity.stuck_near_stair_note(max(m.values()), columns=sorted(m))))
    return [notice("有儀表一格一格慢慢變（這幾支不算卡值，照常用來評分）", text, "info"), stair_howto()]


def rule_hint(result, *, kind):
    """已存的報告是用舊版卡值規則算的 → 提醒重新檢查／驗證（報告不重算；S1 D7）。"""
    old = (((result or {}).get("settings") or {}).get("validity") or {}).get("rule")
    if not old or old == validity.RULE:
        return []
    now = f"{validity.RULE}（{validity.RULE_NOTES.get(validity.RULE, '')}）"
    if kind == "snapshot":
        text = (f"這份報告是用卡值規則 {old} 算的；目前是 {now}。要用新規則，請用「用原模型檢查」重新檢查這份資料"
                "（舊報告保留不變）。")
    else:
        text = (f"這份驗證報告是用卡值規則 {old} 算的；目前是 {now}。按過「套用」的線會一直沿用這份報告的判斷；要用新規則，"
                "請到資料管理「驗證與使用版本」重新驗證（舊報告保留不變）。")
    return [notice("這份報告用舊版卡值規則算的", text, "warning")]


def incident_time(item, value, *, seconds=False):
    """待辦上的資料時間（P1-M3，批次 2 留下的 (b)）：期間是沒有時差的資料（``naive_time``）時，存檔的 UTC 換回原本
    的寫法、標「資料未標時區」——與首頁一致，不得標成台灣時間（P0 收尾 shown_time 規則：不猜）。"""
    from health_index.deploy.episodes import is_naive, local_text
    if value is None or str(value).strip() == "":
        return None
    if (item.get("episode") or {}).get("naive_time") and not is_naive(value):
        value = local_text(value)
    return shown_time(value, seconds=seconds)


def _record_time(value):
    """紀錄時間（系統時鐘：建立、修改、啟用、稽核）的畫面寫法（畫面流程定稿 G2 V3）：一律 ``shown_time``，不印原始 ISO
    字串（「…T01:00:00+00:00」會看錯 8 小時）；空值寫「未記錄」，讀不懂的字串原樣顯示。"""
    return shown_time(value) or "未記錄"


def _duration_text(seconds):
    s = float(seconds or 0)
    if s >= 86400:
        return f"{s / 86400:.1f} 天"
    if s >= 3600:
        return f"{s / 3600:.1f} 小時"
    return f"{max(1, round(s / 60))} 分鐘"


def hi3(value):
    """健康度一律取 3 位小數（P0 收尾：明細頁曾顯示 0.453816016835226）；沒有值回「—」。"""
    try:
        return f"{float(value):.3f}" if value is not None else "—"
    except (TypeError, ValueError):
        return str(value)


def pending_reason(pv, *, prefix="未通過："):
    """待啟用版本未通過的原因（首頁、產線明細、監控設定清單共用）：第一個原因，其餘寫「另有 N 項」，
    不能只顯示第一個把較嚴重的藏起來（P0 收尾，畫面走查：調高最少時段數後只剩「時段不夠」，「抓不到偏移」被藏起）。"""
    if not pv.get("first_reason"):
        return None
    more = int(pv.get("more_reasons") or 0)
    tail = f"（另有 {more} 項未通過，請到「版本與驗收紀錄」查看全部原因）" if more else ""
    return prefix + str(pv["first_reason"]).rstrip("。") + "。" + tail


def channel_status(result):
    if not result or "unavailable" in result or result.get("alarm") is None or result.get("n_measured") == 0:
        return "資料不足", "unknown", "補足有效量測後重新判讀"
    if result["alarm"]:
        return "需確認", "alarm", "查看偏移證據並確認量測與製程紀錄"
    return "未觸發", "healthy", "目前可判讀範圍內未觸發告警"


BUSY_OPERATIONS = ("build", "fwer_preview", "window", "event", "load", "cut", "dqi", "fit", "score", 'quick', 'save_batch', 'data_check', 'candidate_fit', 'candidate_compare', 'validation', 'version_preview', 'version_change', 'monitor_check',
                   # 畫面流程定稿 G1（§1.1）：補進鎖定的長計算，每個用自己的 op（短的不能解鎖長的）
                   "auto_golden", "upload", "parse", "save_snapshot", "source_bind", "bw_convert",
                   "segview", "api_test", "api_pull", "wiz_api_pull", "dataset_preview",
                   "line_evidence",  # L3（§3.2）：產線頁告警列「看這個參數的趨勢」（使用者按的短計算）
                   "report_window",  # 13a UI-G4b：檢查報告選一個時段算參數排行（使用者按的短計算）
                   "bw_select",  # 2026-11 AF5a：批次精靈第⑦關「計算關係表與成績」「重新評分」（只鎖按下那一下，背景計算照進度）
                   "audit", "save_audit",  # 2026-11 AF7：審查頁「驗證這段資料」「保存這次驗證」（使用者按的短計算，各自一把鎖）
                   "folder_scan", "folder_save", "folder_compare")  # 2026-11 D2：資料管理的資料夾匯入；folder_compare 是「比對重疊的內容」
# 2026-11 AF4：批次精靈第⑥關改版，舊的 bw-quality-param、bw-review-batch 拿掉，換成排除清單 bw-gold-excluded
# 2026-11 AF7：審查頁的下拉計算中一起停用（同 batch-history）
COMPOSITE_CONTROLS = ("bw-dataset", "bw-trim", "bw-stable", "bw-qualified", "bw-inspect", "golden-range", "hi-thr", "bw-gold-excluded", 'bq-source', 'bq-machine', 'bq-param', 'batch-history',
                      "ba-model", "ba-dataset", "ba-item", "ba-inspect")

# 計算中提示（畫面流程定稿 §1.1）：{op: (動作名稱, 通常要多久的白話或 None, page_lock)}。鍵集合＝BUSY_OPERATIONS。
# 規則一句話：你自己按下去的短計算才鎖整頁（page_lock＝True）；超過 1 分鐘的計算與一開程式就跑的計算只鎖自己的工具
# （page_lock＝False，頂端仍寫在算什麼、已等幾秒）。通常時間只寫有實測出處的（附在該行註解），其餘 None，只顯示已等
# 秒數，不編數字（Rule 12）。產線頁的完整趨勢（原 replay）在 L1 改成不鎖整頁、只在那一塊轉圈（換頁、換線自動觸發的
# 計算不鎖，§1.1），所以 replay 已從清單移除。
BUSY_LABELS = {
    "build": ("建立模型並驗收", None, True),
    "fwer_preview": ("試算加強檢查會不會開", None, True),
    "window": ("計算這個時段的詳細指標", None, True),
    "event": ("載入這件待辦的異常證據", None, True),
    "load": ("載入批次資料", None, True),
    "cut": ("切分批次", None, True),
    "dqi": ("檢查資料品質", None, True),
    "fit": ("建立批次模型", None, True),
    "score": ("用驗證用的批驗證模型", None, True),  # 2026-11 AF6：批次精靈第⑧關「驗證」（op 名不變，_bw_validate 接手）
    "quick": ("建立批次品質模型", None, True),
    # 九關更新 §3.4（檢視 D11）：精靈每按一次「下一步」都會觸發這個動作（真的保存只在第⑨關），字要換關與保存都說得通。
    # 修正回合 1（V3-S4）：簡易設定按「保存分析並完成」也是這個動作、而且真的在保存（簡易設定沒有第⑨關），字不提第⑨關
    "save_batch": ("處理（精靈換關不會保存，按保存鈕時才保存）", None, True),
    "data_check": ("檢查這份資料", "2.8 萬～10 萬列的檔約 2～4 分鐘", False),  # 出處：檢查點 1 實測 114～216 秒（checkpoints/A4_result.md §6）；A4b D9：超過 1 分鐘只鎖自己的工具
    "candidate_fit": ("建立候選模型", None, True),
    "candidate_compare": ("比較候選與原模型", None, True),
    "validation": ("執行工程驗證", None, True),
    "version_preview": ("預覽使用版本的變更", None, True),
    "version_change": ("套用使用版本的變更", None, True),
    "monitor_check": ("立即檢查這條線", None, True),
    "auto_golden": ("重新自動挑選正常基準段", "通常約 15 秒", True),  # 出處：14.7 秒（ux_issues T3；畫面流程定稿 §1.1）
    "upload": ("讀取上傳的檔案", "10 萬列約 15–20 秒", True),  # 出處：Excel 10 萬列 15–20 秒（審查報告 §3.2）
    "parse": ("讀取檔案內容與欄位", "10 萬列約 15–20 秒", True),  # 出處：同 upload（審查報告 §3.2）
    "save_snapshot": ("保存資料版本", "10 萬列約 15–20 秒", True),  # 出處：同 upload（審查報告 §3.2）
    "source_bind": ("設定這條線的資料來源", None, True),
    "bw_convert": ("開始轉換計算", None, True),
    "segview": ("比較歷史時段", "小波法約 6 分鐘、穩態偵測約 12 秒", False),  # 出處：小波 351.6 秒、穩態 11.9 秒（p2_ux_critic U10）
    # API 的等待時間不寫固定上限（定稿 §1.1 表中「最壞約 120 秒」是「立即檢查」monitor_check 的最壞情況，不適用這三項）。
    "api_test": ("向 API 試抓資料", "只發一次請求、不重試，約 10 秒沒有回應就停止", False),  # 出處：ingest.test_spec（timeout_s=10、retries=0）
    "api_pull": ("向 API 抓資料並存成資料版本", "每 24 小時的資料發一次請求，範圍越長越久", False),  # 出處：ingest.pull_history（每段 24 小時）
    "wiz_api_pull": ("向 API 抓一段歷史資料", "每 24 小時的資料發一次請求，範圍越長越久", False),  # 出處：同 api_pull
    "dataset_preview": ("載入資料預覽", None, False),
    "line_evidence": ("載入這個參數的趨勢與證據", None, True),
    "report_window": ("計算這個時段是哪些參數偏了", "通常 1 秒內", True),  # 出處：G4b 設計 §7 實測（冷約 0.5 秒以內、暖 0.1–0.2 秒）
    "bw_select": ("開始計算關係表與成績", None, True),
    "audit": ("用已存模型驗證這段資料", None, True),   # 2026-11 AF7（W3c §3.8）；時間沒量過，不寫（T-K2）
    "save_audit": ("保存驗證紀錄", None, True),
    # 2026-11 D2（W1b §3.7）：三個都不鎖整頁（使用者選擇 #3；到上限時列出約 45～47 秒、合併保存約 2.5 分鐘，現場約慢 2～3 倍），匯入那一區在計算中停用；時間沒實測，不寫（T-K2）
    "folder_scan": ("讀取資料夾裡的檔", None, False),
    "folder_save": ("合併並保存成一個資料版本", None, False),
    "folder_compare": ("比對重疊的內容", None, False),
}


def busy_controls(operation):
    """Freeze interaction while a request owns the current configuration."""
    # Separate owners prevent a short callback from unlocking an unfinished long one.
    return [(Output(f"ui-busy-{operation}", "data"), True, False)]


# ---------------- 畫面流程定稿 G1 §1.2：目前使用者（姓名只輸入一次） ----------------
# 姓名來源集中在這一處（使用者裁決 Q1）：所有 callback 一律用 ``State(*CURRENT_USER)``／``Input(*CURRENT_USER)`` 讀，
# 不各自去找頁首欄位。11 月改接 Windows AD 時，只要把 ``current_user_box`` 換成由伺服器帶入的元件、改這個常數
# （例如 ("current-user", "data")），其他地方不用動。
CURRENT_USER = ("current-user", "value")
USER_IDLE_MINUTES = 30  # 使用者裁決 Q1：30 分鐘沒有操作，連同帶入的欄位一起清除
# 會帶入目前使用者的姓名欄（理由、說明、門檻值、勾選框一律不帶入）。靜態＝版面一開始就有的 id；pattern＝動態產生的
# 表單（type 名稱）。T-N3 以 id 規則掃版面與動態畫面核對這兩份名單，漏一欄就紅。
PREFILL_STATIC = ("event-actor", "dm-actor", "cw-actor", "rv-v-actor", "rv-actor", "wiz-sg-actor", "wiz-confirm-actor",
                  "wiz-api-by", "dm-api-by",
                  "bw-confirm-by",  # 2026-11 AF4：批次精靈第⑥關「確認人」
                  "bw-save-by",  # 2026-11 AF6：批次精靈第⑨關「保存人」
                  "ba-save-by")  # 2026-11 AF7：審查頁「保存人」
PREFILL_PATTERN = ("activate-actor", "policy-actor", "policy-line-actor", "src-actor", "src-rebase-actor",
                   "del-proc-actor", "restore-proc-actor", "rollback-actor", "exempt-actor")


def current_user_box():
    """頁首「目前使用者」：自己填的名字（不是登入），只記在這個瀏覽器分頁（Dash 內建 persistence＝session）。"""
    return html.Div([
        html.Label("目前使用者", htmlFor=CURRENT_USER[0]),
        dcc.Input(id=CURRENT_USER[0], type="text", debounce=True, persistence=True, persistence_type="session",
                  placeholder="姓名或工號"),
        html.Small(f"自己填的名字，不是登入；只記在這個分頁（用新分頁打開要重填；瀏覽器「複製分頁」會一起帶過去），"
                   f"{USER_IDLE_MINUTES} 分鐘沒有操作會自動清除"),
        html.Div(id="current-user-note", role="status"),
    ], className="pg-current-user")


def prefill_value(current, previous, field):
    """一個姓名欄要不要換成目前使用者（§1.2）：欄位空白，或欄位值等於「上一位目前使用者」（代表沒人改過）→ 換成目前
    使用者（目前使用者被清空時一起清空）；有人刻意改成別的名字 → 不動。"""
    field = "" if field is None else str(field)
    if field.strip() == "" or (previous is not None and field == str(previous)):
        return "" if current is None else str(current)
    return field


# ---------------- 畫面流程定稿 G1 §1.3：危險動作 ----------------
def danger_label(actor, action):
    """危險動作最終鈕的文字：「以 王小明 的名義移除「1號反應器」」；姓名空白 →「請先填姓名，再移除…」（按鈕同時停用）。"""
    actor = str(actor or "").strip()
    return f"以 {actor} 的名義{action}" if actor else f"請先填姓名，再{action}"


def danger_button(action, id, actor, *, disabled=False):
    """紅色最終鈕（會執行寫入）。姓名空白時停用；名字由 demo_app 的 clientside callback 跟著姓名欄即時更新（只改文字）。"""
    return html.Button(danger_label(actor, action), id=id, n_clicks=0, className="pg-button danger",
                       disabled=bool(disabled) or not str(actor or "").strip())


def danger_action(summary, consequence, body):
    """兩步危險動作（§1.3）：平常只看到「〔動作〕…」；按下展開紅框（預設收起），寫後果（白話、照實）、姓名等欄位與紅色
    最終鈕。用 html.Details 展開，不另寫 callback（Rule 2）。"""
    return html.Details([html.Summary(summary),
                         html.Div([html.P(consequence, className="pg-danger-consequence"), *body],
                                  className="pg-danger-box")], className="pg-danger")


# ---------------- 畫面流程定稿 G1 §1.4：做完一步自動捲到結果（沿用 event-focus 的做法） ----------------
# 結果區名單（T-S1 的期望值）。判斷規則的「已儲存」訊息不列：它就貼在剛按的儲存鈕下方（P0 收尾），本來就在視窗內；
# 產線頁的 line-evidence（告警列「看這個參數的趨勢」的面板）在 L3 加入。
# G4：資料管理「下一步」捲到目的區塊最上方（區塊標題之前）的「接續上一步」提示（data_workspace.next_step 寫）。
AUTOSCROLL_TARGETS = ("build-result", "fwer-preview-result", "golden-readout",
                      "dm-upload-message", "dm-parse-message", "dm-save-message", "dm-eval-message",
                      "cw-fit-message", "cw-compare-message", "rv-report-body", "rv-preview", "rv-commit-message",
                      "wizard-activate-feedback", "history-activate-feedback", "segview-status", "np-status",
                      "window-detail", "event-evidence", "line-evidence", "dm-check-next", "cw-next", "rv-next",
                      "dm-window-body",  # 13a UI-G4b：檢查報告選時段後的參數排行
                      # A8 b1：例外表單在「儀表問題紀錄」最下面、回饋區在產線頁上方（行為驗證實測相距約 1,100 px），
                      # 沒填理由時面板不變、不捲就看不到結果（偏離施工圖 A7 附錄 A.5「不加進名單」，待主代理裁定）
                      "fleet-exempt-feedback")


def autoscroll_js(target):
    """結果區內容變了之後捲過去（clientside 函式字串）。三個條件：所屬畫面可見、不在整頁鎖定中、容器頂端不在視窗內。

    內容在整頁鎖定中更新時先記下「待捲」，等解鎖（pg-controls 的 className 變回 'pg-controls'）再捲；其他結果區不會
    因為別人解鎖而捲（只捲自己內容變過的）。自動刷新不會改這些容器，所以不會亂捲。實際行為只能在瀏覽器驗證。"""
    return ("""function(children, controlClass) {
    var id = %s;
    var w = window, cc = w.dash_clientside.callback_context || {};
    var pending = w._pgScrollPending = w._pgScrollPending || {};
    var byChildren = (cc.triggered || []).some(function(t) { return t && t.prop_id === id + '.children'; });
    if (byChildren) pending[id] = !!children && !(Array.isArray(children) && !children.length);
    // 條件二：不在整頁鎖定中（鎖定中先記下，解鎖再捲）
    if (!pending[id] || controlClass !== 'pg-controls') return w.dash_clientside.no_update;
    pending[id] = false;
    requestAnimationFrame(function() {
        var el = document.getElementById(id);
        // 條件一：所屬畫面可見（隱藏畫面裡的元素沒有 client rect）
        if (!el || !el.getClientRects().length) return;
        // 條件三：容器頂端不在視窗內才捲（本來看得到就不動）
        var top = el.getBoundingClientRect().top;
        if (top >= 0 && top < w.innerHeight) return;
        el.scrollIntoView({block: 'start'});
        if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '-1');
        el.focus({preventScroll: true});
    });
    return w.dash_clientside.no_update;
}""" % json.dumps(target))


# ---------------- 畫面流程定稿 G4 §6 B5-5：資料管理結果訊息內的「下一步」 ----------------
# 鍵＝產生結果的動作（按鈕 id 的 from）；值＝((要切到的 dm-action, 按鈕文字), …)。
NEXT_STEPS = {
    "save": (("check", "下一步：用原模型檢查這份資料"),),
    "check": (("candidate", "下一步：用這份資料建立候選（新基準）"),
              ("validate", "下一步：保留原模型，驗證並換首頁使用的資料")),
    "compare": (("validate", "下一步：驗證這個候選並選擇首頁使用版本"),),
}


def next_buttons(source, *, ref, snapshot):
    """結果訊息內的「下一步」按鈕列（§6 B5-5）。按下由 data_workspace.next_step 切換「接下來要做什麼？」、帶入剛產生的
    物件（ref＝資料版本／檢查報告／候選的 id，snapshot＝它所屬的資料版本 id）並捲到那一步。id 帶 from：同一頁上檢查結果
    與比較結果都有「驗證」按鈕，不能撞 id。"""
    return html.Div([button(label, {"type": "dm-next", "action": action, "from": source, "ref": ref, "snapshot": snapshot},
                            primary=True) for action, label in NEXT_STEPS[source]], className="pg-actions")


def triggered_props():
    """這次 callback 是被哪些輸入觸發的（{'dm-last-report.data', …}）。不在 callback 裡（測試或其他程式直接呼叫，例如
    test_storage_ui 呼叫 replay_workspace.catalog）回空集合、不拋例外。"""
    try:
        return set(ctx.triggered_prop_ids)
    except MissingCallbackContextException:
        return set()


# 畫面流程定稿 §5 V5（L3）：時段明細原本寫「並前往告警待辦」卻沒有按鈕；待辦就在同一頁上方的分頁
WINDOW_TODO_HINT = "到這一頁上方的「待辦」分頁處理。"
# TF-1：點到製程參數沒觸發的段，一般檢視不列參數排行（比照 13a 檢查報告；沒觸發的段排出來的「主因」「關係改變」會把健康
# 講成有問題）。主詞寫「製程參數」：化驗值已觸發、製程參數沒觸發的段，同一張卡上方寫「品質量測需要確認」，不能說整段沒觸發。
WINDOW_NOT_TRIGGERED = "這一段的製程參數沒有觸發，不列參數排行；要看是哪些參數偏了，請點時間線上黃色或紅色的點（有觸發的時段）。"


def window_guidance(detail):
    ss = detail.get("soft_sensor") or {}
    if ss.get("y_flagged"):
        return "品質量測需要確認", "alarm", "核對實際量測、預測差異與當時操作紀錄，" + WINDOW_TODO_HINT
    if detail.get("alarm"):
        return "製程參數需要確認", "alarm", "核對偏移參數、資料有效性與當時操作紀錄，" + WINDOW_TODO_HINT
    if not ss.get("available") or ss.get("y_flagged") is None:
        return "X 未觸發；品質尚無法判斷", "unknown", "補足有效品質量測後重新判讀；先追蹤製程趨勢。"
    return "本窗未觸發告警", "info", "持續追蹤趨勢，並確認是否仍有待結事件。"


def quality_evidence(ss):
    if not ss.get("available"):
        return notice("品質尚無法判斷", "此模型沒有可用的品質軟量測。", "unknown")
    count = ss.get("n_y_obs", 0)
    values = [("有效 Y 筆數", count), ("實際 Y", ss.get("y_actual_mean")),
              ("預測 Ŷ", ss.get("yhat_mean")), ("可信帶半寬", ss.get("band_half_mean")),
              ("X→Y 映射健康度", ss.get("map_health"))]
    return html.Div([
        notice("品質量測與預測證據", "實際量測不足，尚無法確認 X→Y 關係；請核對原事件與檢驗紀錄。"
               if not count or ss.get("map_health") is None else
               "殘差已觸發品質旗標，請核對量測與製程紀錄。" if ss.get("y_flagged") else
               "本窗重算未觸發殘差旗標；仍須核對原事件的持續告警與預測水準偏移。",
               "unknown" if not count or ss.get("map_health") is None else "warning"),
        html.Table([html.Tr([html.Th(k), html.Td(str(v) if v is not None else "無法判斷")]) for k, v in values],
                   className="pg-evidence-table"),
        html.P("帶寬來源：" + ("conformal 校準帶" if ss.get("cp_available") else "模型標準差近似；不是 conformal 校準帶"), className="pg-help"),
    ])


# ---------------- 畫面流程定稿 L3（§3.2–§3.4）：從待辦到參數 ----------------
# 只讀待辦已存的 top_cause／direction／top_contributors（開案時用與證據頁同一算法算好），不重算。描述用的數字，不是另一個
# 告警判斷（Rule 5）。單位在畫面顯示時依資料版本查（workspace_datasets.declared_unit），不存進待辦。
OLD_RECORD_NOTE = "這件是較早開立的待辦，沒有保存原單位的數字"
TREND_NOTE = "顯示最嚴重那一段的前後各 10 段。曲線在範圍內不代表沒事：系統看的是幾個參數之間的關係。"
QUALITY_CARD_TEXT = "這件是品質量測偏移，不是單一參數偏移；請看下方品質證據。"
RELATION_TEXT = "異常在於它和其他參數的關係改變——每個參數都還在正常範圍內也可能發生，這正是本系統要抓的情況。"


def _with_unit(value, unit, sd=None):
    """原單位數字＋單位；sd＝正常波動（位數依它決定，與 episodes.direction_text 同一個寫法）。"""
    from health_index.deploy.episodes import number_text
    u = str(unit or "").strip()
    return number_text(value, sd) + (f" {u}" if u else "")


def direction_line(direction, unit=None):
    """告警列與待辦卡片的一行偏高偏低（L3）：有原單位數字就依目前查到的單位重寫（``episodes.direction_text``）；舊紀錄
    照存的那一句（沒有就用 z 重寫）。direction 為 None 或沒有 z → None（不寫偏高偏低）。"""
    from health_index.deploy.episodes import direction_text, has_values
    if not direction:
        return None
    if has_values(direction):
        return direction_text(direction, unit=unit)
    return direction.get("text") or direction_text(direction)


def direction_detail(direction, unit=None):
    """主因卡的「偏多少」（§3.4）：偏高／偏低寫這段平均、正常約多少、差多少與幾個正常波動；|z| < 1（隱性偏移）寫「數值本身
    沒有明顯偏高或偏低…關係改變」；舊紀錄只有 z → 照實寫沒有保存原單位的數字（不替舊紀錄編數字，Rule 12）。
    unit：None＝沒查（不寫單位）；""＝資料沒有宣告單位（句尾寫「未宣告單位」）。"""
    from health_index.deploy.episodes import NEAR_CONSTANT_TEXT, has_values, near_constant
    if not direction or direction.get("z") is None:
        return None
    z = float(direction["z"])
    if not has_values(direction):
        if abs(z) >= 1:
            return f"偏{'高' if z > 0 else '低'}約 {abs(z):.1f} 個正常波動（{OLD_RECORD_NOTE}）"
        return f"數值本身沒有明顯偏高或偏低（約 {abs(z):.1f} 個正常波動；{OLD_RECORD_NOTE}）。" + RELATION_TEXT
    v, m, sd = float(direction["value"]), float(direction["normal_mean"]), direction.get("normal_sd")
    tail = "；未宣告單位" if unit is not None and not str(unit).strip() else ""
    # TF-1：正常期間幾乎不變動 → 不寫「約 N 個正常波動」（N 是除以偵測器下限的結果，會寫成約 10 億）
    count = NEAR_CONSTANT_TEXT if near_constant(direction) else f"約 {abs(z):.1f} 個正常波動"
    if abs(z) >= 1:
        word = "高" if z > 0 else "低"  # 「高了多少」用存下的兩個數直接相減再依正常波動定位數（不是兩個已捨入的字串相減）
        return (f"偏{word}：這段平均 {_with_unit(v, unit, sd)}，正常約 {_with_unit(m, unit, sd)}，{word}了 "
                f"{_with_unit(abs(v - m), unit, sd)}（{count}{tail}）")
    return (f"數值本身沒有明顯偏高或偏低（這段平均 {_with_unit(v, unit, sd)}，正常約 {_with_unit(m, unit, sd)}，"
            f"{count}{tail}）。" + RELATION_TEXT)


def instrument_card(item, *, unit=None, tag_hint=True):
    """主因卡（§3.2）：主因參數（有位號對照時附資料欄名）、偏高或偏低、偏多少。資料取待辦**已存的** top_cause／direction。
    品質種類不是單一參數偏移，照實說並指向下方品質證據。
    tag_hint=False（13a UI-G4b，資料管理檢查報告）：不加「可請工程師設定位號對照」——那個畫面不套位號表，設了也不會變。"""
    direction = item.get("direction") or {}
    if item.get("kind") == "quality":
        return html.Div([html.Strong(f"主因：{item.get('top_cause') or '品質量測偏移'}"),
                         html.P(QUALITY_CARD_TEXT, className="pg-help")], className="pg-instrument-card")
    name = direction.get("variable") or item.get("top_cause") or "待查"
    col = direction.get("data_column") or direction.get("column")
    head = [html.Strong(f"主因參數：{name}" + (f"（資料欄 {col}）" if col and col != name else ""))]
    if tag_hint and col and col == name:  # 有存欄名、而且和顯示名稱相同＝沒有位號對照
        head.append(html.Small("　可請工程師設定位號對照"))
    text = direction_detail(direction, unit)
    return html.Div([html.Div(head), html.P(text, className="pg-help") if text else None],
                    className="pg-instrument-card")


def contributor_shares(contributors, n=5):
    """一起偏的參數前 n 名與「在前 n 名中的占比」（%）；原始分數沒有正規化、現場看不懂，不顯示。總和不是正數 → 占比 None。"""
    rows = [(str(c), float(v)) for c, v in list(contributors or [])[:n]]
    total = sum(max(0.0, v) for _c, v in rows)
    return [(c, (max(0.0, v) / total * 100.0) if total > 0 else None) for c, v in rows]


def contributor_table(contributors, n=5):
    rows = contributor_shares(contributors, n)
    if not rows:
        return html.P("開案時沒有保存一起偏的參數排行。", className="pg-help")
    return html.Table([html.Thead(html.Tr([html.Th(f"一起偏的參數（前 {len(rows)} 名）"),
                                           html.Th(f"在前 {len(rows)} 名中的占比")]))] +
                      [html.Tr([html.Td(c), html.Td(f"{p:.0f}%" if p is not None else "—")]) for c, p in rows],
                      className="pg-evidence-table")


def incident_data_name(item, evidence=None):
    """這件待辦的數字是從哪一份資料算的（查單位用）：static＝證據的資料集；stream＝那條資料流；workspace（資料管理報告）
    與沒有證據的舊紀錄 → None（不查單位）。evidence＝已挑好的最嚴重證據（沒給就挑列號與待辦相同的最後一筆）。"""
    if evidence is None:
        w = list(item.get("window") or [])
        evs = item.get("evidence") or []
        hits = [e for e in evs if [(e.get("worst") or {}).get("start"), (e.get("worst") or {}).get("end")] == w]
        evidence = (hits or evs or [None])[-1]
    if not evidence:
        return None
    mode = evidence.get("source_mode")
    if mode == "static":
        return evidence.get("dataset")
    if mode == "stream" and evidence.get("stream_id"):
        from health_index.deploy.workspace_datasets import stream_dataset_name
        try:
            return stream_dataset_name(evidence["stream_id"])
        except ValueError:
            return None
    return None


def declared_unit(name, column):
    """畫面用的單位查詢（workspace_datasets.declared_unit；讀不到就當沒查，不讓整個畫面失敗）。"""
    from health_index.deploy.workspace_datasets import declared_unit as _declared
    try:
        return _declared(name, column)
    except Exception:  # noqa: BLE001 —— 單位只是附加說明
        return None


def incident_unit(item, evidence=None):
    """待辦主因參數的單位（依開案資料查；查不到 None）。"""
    direction = item.get("direction") or {}
    return declared_unit(incident_data_name(item, evidence), direction.get("data_column"))


def data_span(start_ts, end_ts):
    """時段的資料時間（§3.2、T-I13：列號對值班沒有意義）：「2026-01-01 09:00～10:00（台灣時間）」；同一天只寫一次日期，
    時區標示依 shown_time（沒有時差的資料標「資料未標時區」）。沒有時間 → None。"""
    a, b = shown_time(start_ts), shown_time(end_ts)
    if not a:
        return None
    if not b or a == b:
        return a
    da, sa = a.split("（", 1) if "（" in a else (a, "")
    db, sb = b.split("（", 1) if "（" in b else (b, "")
    if sa == sb and da[:10] == db[:10] and len(db) > 11:
        return f"{da}～{db[11:]}" + (f"（{sa}" if sa else "")
    return f"{a}～{b}"


# TF-2 (a)：自動建議收到後端「結果不可信」的警告（adapters/dataframe.py：變點太密只能先用最前面 N 筆等）
AUTO_UNTRUSTED_TITLE = "自動建議的結果不可信"
AUTO_UNTRUSTED_TEXT = ("系統的自動建議沒有把握，只能先給上面這一段；用它建出來的模型可能通不過驗收、不能啟用。"
                       "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。")


# A4b N1：自動建議的計算本身失敗（記憶體不足等）。內文用後端的白話訊息（結尾是 workspace_datasets.MANUAL_RANGE_HINT）
AUTO_FAILED_TITLE = "自動建議算不出來"


def baseline_period_text(span):
    """正常基準段的期間一句（TF-2 (c)；第②關讀數與模型資訊共用）：「2026-09-01 00:00～05:59（台灣時間），列 [0:360]，
    產品 A」。時間依 data_span（沒有時差的資料標「資料未標時區」）；列號寫成 [起:迄]，與精靈拉桿、讀數第一句同一套
    （含起、不含迄）。"""
    s, e = span["rows"]
    return f"{data_span(span['start'], span['end'])}，列 [{s}:{e}]，產品 {'、'.join(span['products'])}"


def ordered_incidents(items, status="active"):
    selected = [i for i in items if (status == "all" or i["status"] == status
                or status == "active" and i["status"] in ("open", "ack"))]
    return sorted(selected, key=lambda i: (i["status"] == "closed",
                  {"critical": 0, "warning": 1, "info": 2}.get(i.get("severity"), 3),
                  i["status"] != "open", i.get("detected_at", "")))


def act_on_incident(path, incident_id, action, actor, *, note="", reason="real", expected_status_rev=None):
    """待辦的人為動作（認領／關案／重開）。``expected_status_rev``＝畫面上看到的版本：別人已先改過 → ``IncidentChanged``。"""
    actor = (actor or "").strip()
    if not actor:
        raise ValueError("請先填寫姓名／工號，再認領、關閉或重開事件。")
    store = IncidentStore(path)
    if action == "ack":
        return store.ack(incident_id, by=actor, expected_status_rev=expected_status_rev)
    if action == "reopen":
        if not (reason or "").strip():
            raise ValueError("請填寫重開理由（例如：關案之後又出現異常）。")
        return store.reopen(incident_id, by=actor, reason=reason.strip(), expected_status_rev=expected_status_rev)
    if action != "close":
        raise ValueError("未知的事件動作")
    if not (note or "").strip():
        raise ValueError("請填寫本案處置紀錄，說明確認結果與採取的動作。")
    return store.close(incident_id, by=actor, note=note.strip(), reason=reason, expected_status_rev=expected_status_rev)


def legacy_next(step, bundle, features):
    if step == 1 and len(features or []) < 2:
        return step, "請至少選擇兩個監控參數。"
    if step >= 4 and not (bundle or {}).get("bundle_path"):
        return 4, "請先按「建立模型」，完成驗收後才能查看結果。"
    return min(5, step + 1), ""


def shell(old_layout):
    screens = [c for c in old_layout.children if str(getattr(c, "id", "")).startswith("scr-")]
    stores = [c for c in old_layout.children if getattr(c, "id", None) and c not in screens]
    extra = [dcc.Store(id="current-user-prev")]  # G1 §1.2：上一位目前使用者（判斷欄位是不是沒人改過的帶入值）
    extra += [dcc.Store(id=f"pg-scroll-{t}") for t in AUTOSCROLL_TARGETS if t != "event-evidence"]  # §1.4 捲動的輸出
    return html.Div(stores + extra + [dcc.Store(id=f"ui-busy-{op}", data=False) for op in BUSY_OPERATIONS] + [
        html.Div(id="ui-busy-message", role="status", **{"aria-live": "polite"}), html.Div([
        html.A("跳至主要內容", href="#pg-main", className="pg-skip"),
        html.Aside([
            html.Div([html.Span("P", className="pg-mark"), html.Div([html.Strong("ProcessGuard"),
                html.Small("製程健康與虛擬量測")])], className="pg-brand"),
            html.Nav([html.Div([html.Div(group, className="pg-nav-label"),
                *[html.Button(label, id=id, n_clicks=0, className="pg-nav-item", title=label)
                  for id, _, section, label in NAV if section == group]], className="pg-nav-group")
                for group in ("日常工作", "工程工具")], **{"aria-label": "主要導覽"}),
            html.Div([
                html.A("操作手順 ↗", href="/operator-manual", target="_blank", className="pg-manual-link"),
                # G2 V6：P1-M3 起有自動監控、P1-M5／M7 可接檔案與 API 資料來源，不再是「尚未連接現場資料」；不做動態判斷（Rule 2）
                html.Div([html.Strong("資料來源依產線而定"),
                          html.Small("綁了資料來源的線由自動監控持續收資料；\n其他線是歷史資料回播。")],
                         className="pg-mode")], className="pg-sidebar-bottom"),
        ], className="pg-sidebar"),
        html.Main([
            html.Header([html.Div(id="pg-page-title"),
                         html.Div([current_user_box(), html.Span("資料來源依產線而定", className="pg-mode-tag",
                                                             title="綁了資料來源的線由自動監控持續收資料；其他線是歷史資料回播")],
                                  className="pg-topbar-right")], className="pg-topbar"),
            html.Div(id="pg-page-subtitle", className="pg-page-subtitle"),
            html.Div(id="url-notice"),  # L2 §2.6：網址打不開指定畫面時的說明（只由 _sync_url 寫；內層 wb.notice 已是 role=status）
            html.Div(id="line-tabs"),  # L2 §2.6：產線頁分頁列（只由 _line_tabs 寫；不是產線頁時是空的）
            *screens,
            html.Footer("ProcessGuard · 虛擬量測提供判讀證據，處置由工程師依現場程序確認。", className="pg-footer"),
        ], id="pg-main", className="pg-main"),
    ], id="pg-controls", className="pg-controls")], className="pg-app")


def dataset_title(name):
    """畫面顯示資料源一律用標題（2026-10 P1-7，監控設計 §5.1）：自家資料＝資料版本標題·機台，不印內部名稱
    （ws-…）；示範資料＝目錄標題。讀不到時退回名稱，不拋錯。"""
    try:
        return str(catalog.describe(name)["title"] or name)
    except Exception:  # noqa: BLE001 - 只影響顯示文字
        return str(name)


def own_data_notes(acc, provenance=None):
    """自家資料（沒有標準答案）第④關驗收卡要醒目寫出的限制（2026-10 P1-7，監控設計 §5.2 第④關、T-W14）。

    依實際的驗收紀錄寫：誤報只量了基準段後半（同一期間，偏樂觀）；段外未量測；加強檢查依 D1 的實際判定（沒開時
    直說隱性偏移多半抓不到）；偵測力未驗證；品質（Y）未評估；基準段由誰依什麼確認（provenance）。回傳文字清單。"""
    acc = acc or {}
    plan = acc.get("fit_plan") or {}
    outside = (acc.get("groups") or {}).get("outside") or {}
    lines = []
    if plan.get("mode") != "full":
        lines.append("正常時段會不會亂報：只量了「你確認正常的基準段後半」——這段和建模資料是同一期間，量到的誤報偏樂觀。")
    if outside.get("source") == "unavailable" or plan.get("reason_code") == "no_truth":
        lines.append("基準段外的正常資料：未量測（自家資料沒有標記其他已確認正常的期間），所以建模固定用前後各半。")
    rule = acc.get("fwer_rule") or {}
    if rule.get("enabled"):
        lines.append("加強檢查：已開（" + _FWER_OWN_REASON.get(rule.get("reason_code"), "依加強檢查規則判定") + "）。")
    else:
        why = _FWER_OWN_REASON.get(rule.get("reason_code"), "依加強檢查規則判定")
        lines.append(f"加強檢查：這次沒有開（{why}）。本系統最主要的用途——抓「每支儀表都在規格內、但彼此關係變了」的"
                     "隱性偏移——在這個模型上多半用不上；要用它，需要一段更長的已確認正常資料。")
    if acc.get("drift_recall") is None:
        lines.append("抓不抓得到偏移：未驗證（沒有已知偏移的期間）。")
    lines.append("品質（Y）：這一版只用製程參數，未評估。")
    confirmed = (provenance or {}).get("confirmation") or {}
    if confirmed.get("actor"):
        lines.append(f"基準段由 {confirmed['actor']} 確認（依據：{confirmed.get('note') or '未填'}）。")
    return lines


_FWER_OWN_REASON = {"block_short": "基準段只用前半，太短", "block_enough": "資料前後相依，比較樣本達到門檻",
                    "iid_fast": "資料前後不相依，計算時間在上限內", "iid_slow": "資料前後不相依，但計算時間超過上限",
                    "no_split": "訓練資料太短，切不出比較樣本"}

OWN_DATA_ACTIVATION = ("這個版本建好時存成待啟用（啟用與否以上方標題為準）。這份資料沒有已知偏移的時段，無法驗證抓不抓得到偏移；這是自家資料本身的限制，不是操作錯誤，"
                       f"換選段也不會改變。依專案決定，這一條可以由負責人勾選「{UNVERIFIED_ACK_TEXT}」並填寫姓名與"
                       f"理由後{ACTIVATE_UNVERIFIED}，這是正式設為現役、沒有期限：首頁、產線頁與每件待辦都會標"
                       f"「{PERFORMANCE_UNVERIFIED}」，自動監控會用它評分並開待辦。誤報檢查等其他"
                       "條件照常把關，沒通過就不能啟用（見下方啟用區）。還沒啟用時沒有現役模型，自動監控不會評分這條線、也不會開待辦。")
# P1-M4b：待啟用版本只剩可豁免的「偵測力未驗證」時，首頁、監控設定、產線明細的提示（同一句）
UNVERIFIED_PENDING_TEXT = f"{CAN_ACTIVATE_UNVERIFIED}：到版本與驗收紀錄勾選「我了解」、填姓名與理由後啟用為現役"
# P1-M4b 收尾 (2)：已啟用為現役（效能未驗證）時，第④關卡片標題與啟用區的說明（與第⑤關、首頁、版本表一致）
UNVERIFIED_ACTIVE_NOTE = (f"標「{PERFORMANCE_UNVERIFIED}」：這個模型抓不抓得到偏移沒有驗證過（資料沒有已知偏移的時段）。"
                          "分數照常計算、會開待辦，但沒有告警不代表沒有偏移。")


def own_data_notice(acc, provenance=None):
    """第④關「這個模型好不好（自家資料）」醒目框：own_data_notes 加上目前不能啟用的原因。"""
    lines = own_data_notes(acc, provenance)
    return html.Div([html.Strong("這個模型好不好（自家資料，沒有標準答案）"),
                     html.Ul([html.Li(t) for t in lines], style={"margin": "4px 0"}),
                     html.Div(OWN_DATA_ACTIVATION, style={"fontWeight": 500})],
                    className="pg-notice warning", role="status", style={"marginTop": "6px", "fontSize": "13px"})


def storage_notices(state):
    """資料不見／損壞的頁首說明（P0-3）：第一層給主管看，第二層「工程師處理方式」寫路徑與可直接貼上的指令。"""
    if state is None:
        return []
    issues = getattr(state, "issues", state)  # 判定結果，或其中幾則 Issue
    return [html.Div([html.Strong(i.title),
                      html.Details([html.Summary("工程師處理方式"), html.Div(i.detail, style={"whiteSpace": "pre-wrap"})])],
                     className=f"pg-notice {'warning' if i.level == 'block' else 'unknown'}", role="status")
            for i in issues]


def storage_blocked(data):
    state = (data or {}).get("storage")
    return bool(state is not None and state.blocking)


def status_summary(data):
    all_assets = data["assets"]
    unknown = sum(a["status"] == "data_unavailable" for a in all_assets)
    unbuilt = sum(a["status"] == "placeholder" for a in all_assets)
    pending = "無法確認" if data.get("incidents_error") else sum(a.get("active_incidents") or 0 for a in all_assets)
    counts = [("製程告警", data["n_alarm"], "alarm"), ("未結事件", pending, "warning"),
              ("資料待確認", unknown, "unknown"), ("待建模／待啟用", unbuilt, "neutral")]
    return html.Div([html.Div([html.Small(label), html.Strong(str(n))], className=f"pg-metric {tone}")
                    for label, n, tone in counts], className="pg-metrics")


SOURCE_ZH = {"line": "本線設定", "global": "全系統預設"}  # 停機門檻的來源（P1-0）
# 停機門檻不大於取樣間隔（無法評分，但不是資料源問題）時的狀態文字與下一步（P1-0 收尾：首頁、產線卡片共用）
STOP_GAP_STATUS = "停機門檻需設定"
STOP_GAP_NEXT_STEP = "設定這條線的停機門檻（原因見下方）"


def stop_gap_label(value, source):
    """「240 分鐘（本線設定）」；來源未知（舊結果）時只寫數值。"""
    where = SOURCE_ZH.get(source)
    return f"{value:g} 分鐘（{where}）" if where else f"{value:g} 分鐘"


def alarm_rule_note(window=None, k=2, *, home=False, stop_gap_minutes=None, stop_gap_source=None, n_line=0,
                    unbound=False):
    """告警口徑的白話說明（2026-10 P0-9）：首頁、產線明細、異常證據三處共用同一段文字，不各寫一套。

    P1-0：停機門檻每條線可分開設定。產線明細／異常證據寫這條線用的值與來源（本線設定／全系統預設；沒有綁產線時
    寫「未綁產線，用全系統預設」）；首頁寫全系統預設，另有 n_line 條線有本線設定時明講「見各線明細」。"""
    per = f"每段 {window} 筆，依模型設定" if window else "每段筆數依各模型設定"
    if not stop_gap_minutes:
        stop = "或停機（資料中斷達停機門檻，見監控設定的判斷規則設定）"
    elif home and n_line:
        stop = (f"或停機（資料中斷達該線的停機門檻：全系統預設 {stop_gap_minutes:g} 分鐘；"
                f"{n_line} 條線另有設定，見各線明細）")
    elif unbound:
        stop = f"或停機（資料中斷達 {stop_gap_minutes:g} 分鐘以上；未綁產線，用全系統預設）"
    elif SOURCE_ZH.get(stop_gap_source):
        stop = f"或停機（資料中斷達 {stop_gap_minutes:g} 分鐘以上；{SOURCE_ZH[stop_gap_source]}）"
    else:
        stop = f"或停機（資料中斷達 {stop_gap_minutes:g} 分鐘以上）"
    text = (f"「需要確認」＝同一產品、連續 {k} 段（{per}）都超出正常範圍，也就是會變成待辦的持續告警；"
            f"只超標一段標「待確認」，還不算告警。換產品，{stop}就重新計算，不會把前一段的次數帶過來；"
            "其他產品的時段不評分。首頁與產線頁用的是同一套規則。")
    if home:
        text += ("首頁只把已確認的持續告警列為「需要確認」；最後一段只超標一次的線，會在狀態旁標「待確認」，"
                 "細節請到產線頁查看。驗收報告的誤報口徑即使改成「單次」，首頁仍用這個持續口徑。")
    return html.P(text, className="pg-help")


def timeline_notes(tl, *, disclosures=False):
    """時間線的口徑說明＋模型適用產品（＋未評分、掉筆、短回歸段揭露）。新欄位一律 .get，相容舊結果。"""
    from health_index.deploy.demo import timeline_disclosures
    notes = [alarm_rule_note(tl.get("window"), tl.get("persistence_k") or 2, stop_gap_minutes=tl.get("stop_gap_minutes"),
                             stop_gap_source=tl.get("stop_gap_source"), unbound=bool(tl.get("stop_gap_unbound")))]
    if "model_grades" in tl:
        grades = tl.get("model_grades")
        notes.append(html.P("此模型適用產品：" + "、".join(map(str, grades)) if grades else
                            "此模型未記錄訓練產品，無法排除其他產品的時段。", className="pg-help"))
    if disclosures:
        extra = [x for x in timeline_disclosures(tl) if "未記錄訓練產品" not in x]
        if extra:
            notes.append(html.P("本次：" + "；".join(extra), className="pg-help"))
    return notes


# ---------- 換線回來的那一段（2026-10 P1-6 批次 A2；設計 p1/reentry/design_final3.md §4.3、§8）----------
# 產線明細與異常證據共用，不各寫一套。判定與每一筆的中文只由 deploy.reentry 產生（verdict_text／cause_text／start_text）；
# 這裡只排版，外加區塊層級的說明、提醒與註腳（畫面文字）。證據等級一律讀 tl["reentry_evidence"]，不自己重分級。

REENTRY_TITLE = "換線回來的那一段"
REENTRY_WORKSPACE_NOTE = ("這條線是資料管理套用的離線回播，暫時不判定換線回來的段落（封存報告沒有記錄換產品或停機的原因）。"
                          "要判定，請在資料管理用這份資料建立基準模型、啟用後由自動監控評分，再到這裡看。")
REENTRY_NO_DATA = "這份時間線沒有換線回來的判定資料。"
REENTRY_NO_TRAINING = ("這個模型沒有記錄訓練資料的位置與適用產品，無法判斷哪一段是換回原產品，也無法排除建模用的那一段，"
                       "所以不判定換線回來的段落。")
REENTRY_PRE_FEATURE = "另有 {n} 段開始時沒有記錄換線原因（這個功能上線前就已開始，或當時記錄失敗），不判定、也不回填。"
REENTRY_TRUNCATED = "另有 {n} 段換線回來的段落開始於顯示範圍（最近 {days} 天）之前，這裡不判定。"
REENTRY_ERROR = "換線回來的判定暫時無法計算（{err}）；分數與待辦照常。"
REENTRY_WORKSPACE_LIVE_NOTE = ("這條線是資料管理套用的版本：封存的檢查報告不判定換線回來的段落（報告沒有記錄換產品或停機的原因）；"
                               "下方用這個版本即時評分的資料流會判定。")
REENTRY_NOTE_ERROR = "換線回來的加註無法顯示（資料格式不符）。"
_REENTRY_LOW = "（時段太少，把握低）"
_REENTRY_BUCKETS = ("乾淨回來了", "沒看到持續偏移", "還留著偏移", "回來時有偏移、告警已解除", "較晚才確認偏移",
                    "較晚才確認、告警已解除", "無法判定")
_REENTRY_SHADE = "rgba(100,116,139,0.14)"  # 回歸期的淡中性灰底（判定靠表格文字，不靠底色）
_UNVERIFIED_ORANGE = "#c2410c"  # 與首頁、待辦「效能未驗證」同一個顏色


def point_colors(pts):
    """時間線點的顏色＝告警結果（綠未超標、黃單次超標、紅持續告警、灰無法判讀）；產線明細與異常證據共用（P1-6 A2）。
    只看 persisted_alarm／raw_alarm／status，不看任何真值或換線標記；缺欄位一律 .get（舊格式、假資料）。"""
    return [RED if p.get("persisted_alarm") else AMBER if p.get("raw_alarm") else
            GRAY if p.get("status") == "unavailable" else GREEN for p in pts]


def reentry_marks(fig, pts, *, x_of, x_end_of=None):
    """在圖上標回歸段（§8.2）：起點一條實線＋「由 B 換回 A 17:00」，只有回歸期（start＋period 的窗）畫淡灰底。
    只讀 point 自己的 ``reentry_mark``／``reentry_mark_text``（門檻 slider 只拿點重畫時也保留）；起點窗不在 pts 裡的
    回歸段不畫。x_of(i)＝起點線與底色左緣的 x；x_end_of(i)＝第 i 點底色右緣（預設同 x_of）。回傳畫了起點線的點序號。"""
    x_end_of = x_end_of or x_of
    drawn = []
    for i, p in enumerate(pts):
        if p.get("reentry_mark") != "start":
            continue
        x = x_of(i)
        j = i
        while j + 1 < len(pts) and pts[j + 1].get("reentry_mark") == "period":
            j += 1
        fig.add_vrect(x0=x, x1=x_end_of(j), fillcolor=_REENTRY_SHADE, line_width=0, layer="below")
        fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, yref="paper", line={"color": "#475569", "width": 1.5})
        fig.add_annotation(x=x, y=1, yref="paper", yanchor="bottom", xanchor="left", showarrow=False,
                           text=p.get("reentry_mark_text") or "換線回來", font={"size": 11, "color": "#475569"})
        drawn.append(i)
    return drawn


def reentry_model_flags(model, criteria=None):
    """模型紀錄 → ``reentry_block`` 的 fwer_on（加強檢查開了沒）與 fpr_high（正常期誤報有證據偏高，與啟用關卡同一個
    判斷 ``activation.fpr_exceeds``）。只讀驗收紀錄；查不到或舊格式＝None（不顯示這兩句，不猜）。"""
    acc = model.get("acceptance") if isinstance(model, dict) else None
    if not isinstance(acc, dict) or acc.get("schema") != 2:
        return {"fwer_on": None, "fpr_high": None}
    from health_index.deploy import activation as act
    rule = acc.get("fwer_rule")
    alarm_count = int((criteria or {}).get("alarm_count", 2))
    groups = acc.get("groups") or {}
    return {"fwer_on": bool(rule.get("enabled")) if isinstance(rule, dict) else None,
            "fpr_high": any(act.fpr_exceeds(act.fpr_view(groups.get(g), alarm_count)) for g in ("outside", "inside"))}


def _reentry_bucket(it):
    v, rec = it.get("verdict"), bool(it.get("recovered"))
    if v == "clean":
        return "乾淨回來了" if it.get("grade") == "clean_verified" and not it.get("clean_blockers") else "沒看到持續偏移"
    if v == "residual":
        return "回來時有偏移、告警已解除" if rec else "還留著偏移"
    if v == "drift_later":
        return "較晚才確認、告警已解除" if rec else "較晚才確認偏移"
    return "無法判定"


def _reentry_older(items, ev):
    """依「不是目前模型」的證據判定的列數（P1-6 B 驗證者回報）：即時線每一列用該段第一個可判讀時段所屬 epoch 的模型
    判定（D-5），頂端提醒卻依目前的模型。兩種情況都算：
    - 列帶著判定時用的證據（``evidence``，即時線 ``reentry.reentries_from_scores``）、與目前的不同——含文字不依證據的
      「還留著偏移」「較晚才確認」（主代理裁定，收尾第 3 點：目前模型誤報偏高時，「還留著偏移可能是誤報」不能套到
      不是它判的段）；
    - 用目前的證據重產該列**完整**文字（``reentry.verdict_text``，唯一來源）與存的文字不同（短標籤可能相同、理由不同）。
    兩者都沒有的列（靜態線、舊格式、假資料）不計。"""
    from health_index.deploy import reentry as _re
    return sum(1 for it in items
               if (it.get("evidence") is not None and it.get("evidence") != ev)
               or (it.get("label") is not None and _re.verdict_text(it, ev) != it.get("label")))


def _reentry_warnings(ev, *, fwer_on, fpr_high, older=0):
    """依模型狀況的橘字提醒（§8.1；條件成立才出現，依驗收失敗項目各寫一句）。

    older＞0（表格有幾列依換模型或改設定之前的模型判定，``_reentry_older``）時，提醒限定為「目前的模型」與「用它評的
    段落」，並先寫一句說明（下面沒有任何提醒時不寫「下面的提醒說的是目前的模型」，收尾第 2 點）；older＝0 時句子與原本
    一字不改（P1-6 B 驗證者回報：避免頂端與表格自相矛盾，Rule 12）。"""
    import math
    from health_index.deploy.activation import PERFORMANCE_UNVERIFIED, UNVERIFIED_MODE
    out = []
    who = "目前的模型" if older else "這個模型"
    here = "用它評的段落" if older else "這裡"
    level, reason = ev.get("level"), ev.get("reason")
    if level == "missed":
        out.append(f"{who}驗收時漏抓已知偏移，{'用它評的段落' if older else ''}「沒看到持續偏移」不代表乾淨。")
    elif level == "not_hidden":
        out.append(f"{'目前的模型' if older else ''}驗收用的偏移單一儀表就看得出來，沒驗證到隱性偏移。")
    elif level == "verified":
        mw, s, h, lower = ev.get("min_windows"), ev.get("scored"), ev.get("hits"), ev.get("recall_lower")
        if (mw is None or mw > 2) and s and lower is not None:
            got = f"{h} 個都抓到" if h == s else f"抓到 {h} 個"
            head = (f"{who}驗收時，已知偏移那段只量了 {s} 個時段（{got}）。量的時段少，保守地說偵測率只能確定在 "
                    f"{int(math.floor(float(lower) * 100))}% 以上，")
            out.append(head + (f"所以{'用它評的段落' if older else ''}回來後要至少 {mw} 個時段都沒有持續告警，才會寫"
                               f"「乾淨回來了」；不到 {mw} 段時寫「沒看到持續偏移」。" if mw is not None else
                               "回來後再多時段也不會寫「乾淨回來了」，要重新驗收、量更多時段。"))
    elif reason == "legacy_schema":
        out.append(f"{who}是舊版驗收，沒有記錄偵測率是用幾個時段量得，視同未驗證，所以{here}只會說「沒看到持續偏移」。"
                   "重新驗收後才可能寫「乾淨回來了」。")
    else:
        out.append(f"{who}沒有用已知偏移驗證過抓偏移的能力（例如用自家資料建模），所以{here}只會說「沒看到持續偏移」，"
                   "不會說「乾淨」。")
    if fpr_high:
        out.append(f"{who}在正常期的誤報有證據偏高，「還留著偏移」可能是誤報。")
    if fwer_on is False:
        out.append(f"{who}的加強檢查沒有開，「每支儀表都正常、只有儀表之間關係走樣」的偏移多半抓不到。")
    if older:
        out.insert(0, f"表格中有 {older} 段依換模型或改設定之前的模型判定（那幾段「根據」裡的「這個模型」指當時評分的模型）"
                      + ("；下面的提醒說的是目前的模型。" if out else "。"))
    nodes = [html.P(t, style={"color": AMBER, "margin": "2px 0"}) for t in out]
    if reason == UNVERIFIED_MODE:  # Q-M1：與首頁同款「效能未驗證」標示
        nodes.insert(0, html.Span(PERFORMANCE_UNVERIFIED, style={"color": _UNVERIFIED_ORANGE, "fontWeight": 600}))
    return nodes


def _reentry_basis(it):
    """表格「根據」欄：verdict_text 去掉開頭的標籤；「時段太少，把握低」橘字（段數界線只在 reentry.basis_text，
    這裡不另判，Q-R1）；被無法判讀打斷的整句橘字（§8.1）。"""
    text, short = it.get("label") or "", it.get("label_short") or ""
    if text.startswith(short + "。"):
        text = text[len(short) + 1:]
    if it.get("reason") == "interrupted":
        return [html.Span(text, style={"color": AMBER})]
    parts = text.split(_REENTRY_LOW)
    out = [parts[0]]
    for rest in parts[1:]:
        out += [html.Span(_REENTRY_LOW, style={"color": AMBER, "fontWeight": 600}), rest]
    return out


def _reentry_color(it):
    v = it.get("verdict")
    if v == "clean":
        return GREEN if it.get("grade") == "clean_verified" and not it.get("clean_blockers") else GRAY
    if v in ("residual", "drift_later"):
        return AMBER if it.get("recovered") else RED
    return GRAY


def _reentry_todo(it, incidents, line, monitor_status):
    """「待辦」欄（§5.1；批次 A3）：用這條線的監控狀態（``monitor.line_key`` 取，不自己拼線鍵）與 deploy 層的
    ``reentry.todo_case``／``todo_text``（中文只在那裡產生）。"""
    from health_index.deploy import monitor as _monitor, reentry as _re
    body = None
    if monitor_status and line.get("created_at"):
        body = (monitor_status.get("lines") or {}).get(_monitor.line_key(line))
    return _re.todo_text(it, _re.todo_case(it, incidents, line=line), status=monitor_status, line_body=body)


def reentry_block(tl, *, fwer_on=None, fpr_high=None, incidents=None, monitor_status=None, stream=False, max_rows=20,
                  line=None):
    """產線明細與異常證據共用的「換線回來的那一段」區塊（§8.1）：開頭說明、依模型狀況的橘字提醒、統計列（依標籤分開
    計數）、逐筆表格（新到舊、最多 max_rows 筆；原因**只有停機**且回來後不到 2 個時段的段收成括號計數，Q-R2＋主代理
    裁定）、判定規則註腳（三個未驗證的假設，Q-R7）與名詞說明。

    缺 ``reentries`` 鍵（舊格式、假資料、還沒有判定資料的即時線）→ 只寫「沒有判定資料」，**不寫 0 次**（Rule 12）；
    停機門檻衝突 → 不顯示（沿用門檻衝突的訊息與按鈕）；沒有訓練列 → 寫原因、不顯示統計與表格。即時線的判定自 P1-6 B
    起由 ``monitor.line_view`` 提供（``reentries``／``reentry_unknown``／``reentry_truncated``／``reentry_error``）；
    stream=True 時不寫「建模用的正常基準段不判定。」（資料流不含建模資料，D-7）。

    P1-6 A3（§5.1）：incidents（這條線的待辦清單）與 line（線身分 ``policy.line_ref``）都有給時，表格多一欄「待辦」：
    查真正的待辦（與自動監控併案同一個判斷），查不到照實寫「尚未開待辦（自動監控上次執行：…）」；monitor_status＝
    ``monitor.status`` 的結果（None＝呼叫端沒給）。沒給（A2 的呼叫、沒綁產線、待辦紀錄讀不到）→ 沒有這一欄，不猜。"""
    from health_index.deploy import reentry as _re
    title = html.Div(REENTRY_TITLE, style={"fontWeight": 600, "fontSize": "15px", "margin": "10px 0 4px"})
    box = {"fontSize": "13px", "fontWeight": 400, "color": "#0f172a", "margin": "8px 0"}
    if tl.get("reentry_error"):
        return html.Div([title, html.P(REENTRY_ERROR.format(err=tl["reentry_error"]), className="pg-help",
                                       style={"color": AMBER})], style=box)
    if "reentries" not in tl:
        return html.Div([title, html.P(REENTRY_NO_DATA, className="pg-help")], style=box)
    unavailable = tl.get("reentry_unavailable")
    if unavailable == "stop_gap_conflict":
        return html.Div()
    if unavailable == "no_training_rows":
        return html.Div([title, html.P(REENTRY_NO_TRAINING, className="pg-help")], style=box)
    k = int(tl.get("persistence_k") or 2)
    m = max(k, 2)
    w = tl.get("window")
    intro = html.P("同一條線改做別的產品、或停機之後，再回來做之前做過的產品的那一段，最容易藏著「每支儀表都在規格內、"
                   f"但儀表之間關係變了」的偏移。系統自動找出這些段落，並只用告警的同一套規則看回來後前 {m} 個時段與整段的"
                   "結果。判定只看計算結果，不看產品代號，也不看示範資料的標準答案。", className="pg-help")
    items = list(tl.get("reentries") or [])
    extra = []  # P1-6 B：不判定的段要計數並寫出來（D-4、Rule 12）
    if tl.get("reentry_unknown"):
        extra.append(html.P(REENTRY_PRE_FEATURE.format(n=int(tl["reentry_unknown"])), className="pg-help"))
    if tl.get("reentry_truncated"):
        extra.append(html.P(REENTRY_TRUNCATED.format(n=int(tl["reentry_truncated"]), days=tl.get("days") or 30),
                            className="pg-help"))
    if not items:
        return html.Div([title, intro, *(extra or [html.P("這段資料沒有換線回來的段落。", className="pg-help")])],
                        style=box)
    ev = tl.get("reentry_evidence") or {}
    collapsed = [it for it in items if it.get("verdict") == "insufficient" and it.get("reason") == "too_short"
                 and list(it.get("causes") or []) == ["stop"]]
    counts = {b: 0 for b in _REENTRY_BUCKETS}
    for it in items:
        counts[_reentry_bucket(it)] += 1
    stats = (f"共 {len(items)} 次換線回來：" + "、".join(f"{b} {counts[b]}" for b in _REENTRY_BUCKETS)
             + (f"（其中 {len(collapsed)} 次只因停機、回來後不到 {m} 個時段就又中斷，未逐筆列出）" if collapsed else "") + "。")
    listed = [it for it in reversed(items) if not any(it is c for c in collapsed)]  # 新到舊
    shown = listed[:max_rows]
    todo = incidents is not None and bool(line)
    head = html.Tr([html.Th(h) for h in ("回來的時間", "之前發生什麼", "判定", "根據", *(("待辦",) if todo else ()))])
    rows = [html.Tr([html.Td(_re.start_text(it)), html.Td(_re.cause_text(it) or "—"),
                     html.Td(html.Span(it.get("label_short") or "", style={"color": _reentry_color(it), "fontWeight": 600})),
                     html.Td(_reentry_basis(it)),
                     *((html.Td(_reentry_todo(it, incidents, line, monitor_status)),) if todo else ())]) for it in shown]
    table = html.Table([html.Thead(head), html.Tbody(rows)], className="pg-table",
                       style={"width": "100%", "fontSize": "13px"}) if rows else None
    more = (html.P(f"另有 {len(listed) - len(shown)} 筆較早的紀錄，請匯出 CSV 查看。", className="pg-help")
            if len(listed) > len(shown) else None)
    per = f"每段 {w} 筆（依模型設定）" if w else "每段筆數依模型設定"
    foot = html.Div([
        html.P(f"判定用的就是告警規則：{per}，連續 {k} 段超出正常範圍才算持續告警；換產品或停機就重新計算。回來後前 {m} 段"
               "內有任何超標、或整段單次超標比參考值預期的多，就不會說「乾淨」。"),
        html.P("「乾淨回來了」只在兩個條件都成立時才出現：模型驗收時證明抓得到「單一儀表看不出來」的偏移；而且回來後沒有持續"
               "告警的時段夠多。「夠多」是這樣算的：先看驗收時已知偏移那段量了幾個時段、抓到幾個，取保守的估計（95% 信心下"
               "偵測率至少多少），再估算「如果回來後其實還留著跟驗收時一樣強的偏移，這麼多時段都看起來正常的機率」，要在 5% "
               "以下。"),
        html.P("這個估算用了三個還沒驗證的假設：① 各時段彼此獨立——實際上連續生產的時段常互相牽連，真正漏看的機率可能更高；"
               "② 如果真的留有偏移，強度和驗收時用的已知偏移差不多——現場的殘留可能更弱、更難抓；③ 偵測率只用驗收時那幾個"
               "時段量得——已經改用保守的估計，但量的時段少、而且彼此相連，保守估計本身也可能偏樂觀。"),
        html.P("所以「乾淨回來了」說的是這段資料在這個模型下的結果，不保證之後不會偏；寫「沒看到持續偏移」也不代表有問題，"
               "只代表證據還不夠說乾淨。"),
    ], className="pg-help", style={"color": GRAY})
    names = html.Details([html.Summary("名詞說明"), html.Div([
        html.P("換線回來的那一段：換做別的產品、或停機、維修之後，再回來做之前做過的產品的那一段。"),
        html.P("隱性偏移：每支儀表單獨看都還在規格內，但儀表之間的關係已經變了；單一儀表的管制圖看不出來。"),
        html.P(f"持續告警：連續 {k} 段超出正常範圍；會變成待辦。只超標 1 段叫「單次超標」，還不算告警。"),
        html.P("告警已解除：持續告警之後出現一段沒有超標（和待辦的「異常已解除」同一條規則）。只代表告警停了，偏移不一定"
               "已經消失，仍要人確認。"),
        html.P("偵測率的保守估計：驗收時量的時段越少，偵測率越不確定；系統用「95% 信心下至少多少」來算，所以驗收量的時段少"
               "的模型，回來後要更多時段才會說「乾淨回來了」。"),
    ], className="pg-help")], className="pg-optional-tools")
    return html.Div([title, intro, *_reentry_warnings(ev, fwer_on=fwer_on, fpr_high=fpr_high,
                                                      older=_reentry_older(items, ev)),
                     html.P(stats, style={"fontWeight": 600, "margin": "6px 0 2px"}),
                     *([] if stream else [html.P("建模用的正常基準段不判定。", className="pg-help")]), *extra,
                     table, more, foot, names], style=box)


def segment_rule_note(result, *, line_name=None):
    """資料管理報告的分段規則（2026-10 使用者裁決 3）：舊報告封存不變，註明當時規則；新報告寫出停機門檻。

    P1-0：寫出這個門檻是哪條線的設定（line_name＝報告所屬模型的產線）與來源；建立於分線設定之前的報告
    （沒有 stop_gap_source）寫「當時為全系統設定，還沒有分線設定」（事實，不是推測）。"""
    settings = (result or {}).get("settings") or {}
    if settings.get("segment_rule") != "stop_gap_v1":
        return html.P("分段規則：此報告建立於規則調整前（2026-10），當時資料時間只要差一筆就切段。已保存的報告不會改變；"
                      "重新檢查會改用目前的停機門檻（監控設定 → 判斷規則設定）。", className="pg-help")
    src = settings.get("stop_gap_source")
    if src in SOURCE_ZH:
        whose = f"依「{line_name}」的設定：" if line_name else ""
        why = f"停機，{whose}{SOURCE_ZH[src]}"
    else:
        why = "停機；當時為全系統設定，還沒有分線設定"
    return html.P(f"分段規則：換產品、模式或生產段，或資料中斷達 {settings['stop_gap_minutes']:g} 分鐘以上（{why}）才切段，"
                  f"連續告警次數重新計算。本次停機 {result.get('stop_gaps', 0)} 處；"
                  f"短於門檻的掉筆 {result.get('short_gaps', 0)} 處未切段。", className="pg-help")


LINE_FEEDBACK_KEY = "stop_gap_minutes@line"  # 各產線子區塊「已儲存」的位置（policy-saved 的 key）


def _audit_value(v, unit):
    return "全系統預設" if v is None else f"{v:g} {unit}"


def _audit_line(a):
    """修改紀錄一行（P1-0：分線修改寫「停機門檻〔CCPP 電廠〕：全系統預設 → 240 分鐘」，不顯示 None）。"""
    spec = policy.SETTINGS.get(a.get("key"))
    label, unit = (spec.label, spec.unit) if spec else (a.get("key"), "")
    line = a.get("line")
    if line:
        where = f"〔{line.get('display_name') or line.get('id')}〕"
        old, new = _audit_value(a.get("old"), unit), _audit_value(a.get("new"), unit)
    else:  # P1-0 收尾：全系統項目也帶單位（與分線項目一致；不把 8 段讀成 8 分鐘）
        where = "〔全系統預設〕" if a.get("key") in policy.LINE_KEYS else ""
        old, new = (f"{v:g} {unit}" if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                    for v in (a.get("old"), a.get("new")))
    extra = ""
    if a.get("replaced_stale"):
        rs = a["replaced_stale"]
        extra = f"（取代了已不存在的舊線（建立於 {_record_time(rs.get('created_at'))}）的設定 {rs.get('value')} {unit}）"
    return f"{_record_time(a['at'])} · {a['by']} · {label}{where}：{old} → {new}{extra} · 理由：{a['reason']}"


def _line_rule_block(state, lines, saved, actor=None):
    """「各產線的停機門檻」子區塊（P1-0 §4.1）。lines＝``demo_app._policy_panel`` 準備的資料：
    {options, focus, focus_info, overview, n_default, registry_error}。actor＝目前使用者（G1 §1.2：修改人欄帶入）。

    G1 §1.3：「這條線改回用全系統預設」與「清除」是危險動作——先展開紅框看後果，紅色最終鈕寫明以誰的名義；姓名與理由
    沿用上方表單的修改人與理由欄。"""
    key = "stop_gap_minutes"
    g = state["values"][key]["value"]
    parts = [html.Strong("各產線的停機門檻")]
    if lines.get("registry_error"):
        parts.append(notice("製程登錄無法讀取",
                            "暫時不能列出或修改各產線的設定；全系統預設仍可修改。" + str(lines["registry_error"]), "warning"))
        return html.Div(parts, id="policy-stopgap-lines", className="pg-policy-lines")
    view = lines.get("overview") or {}
    in_use = view.get("in_use") or []
    if in_use:
        rows = []
        for item in in_use:
            v = item["values"][key]
            rows.append(html.Tr([html.Td(item.get("display_name") or item["id"]),
                                 html.Td(f"{v['value']:g} 分鐘（本線設定）"),
                                 html.Td(f"{v.get('updated_by')}，{shown_time(v.get('updated_at')) or v.get('updated_at')}，"
                                         f"理由：{v.get('reason')}")]))
        parts.append(html.Table([html.Thead(html.Tr([html.Th(x) for x in ("產線", "目前使用", "上次修改")])),
                                 html.Tbody(rows)], className="pg-asset-table"))
    # P1-0 收尾：「其他」只在上面確實列出另設門檻的線時才成立；沒有任何線另設時寫「共 N 條」（不讓人以為還有別的線）
    parts.append(html.Small(f"{'其他' if in_use else '共'} {lines.get('n_default', 0)} 條產線用全系統預設（目前 {g:g} 分鐘）。"))
    parts.append(html.Div([
        dcc.Dropdown(id={"type": "policy-line-select", "key": key}, options=lines.get("options") or [],
                     value=lines.get("focus"), placeholder="選擇產線（含還沒建模的線）", clearable=True,
                     style={"width": "260px"}),
        dcc.Input(id={"type": "policy-line-value", "key": key}, type="number", value=None,
                  min=policy.SETTINGS[key].minimum, max=policy.SETTINGS[key].maximum, placeholder="停機門檻（分鐘）",
                  style={"width": "140px"}),  # 不預填建議值（避免直接按儲存；設計 §4.1）
        dcc.Input(id={"type": "policy-line-actor", "key": key}, type="text", placeholder="修改人姓名／工號",
                  value=actor or ""),
        dcc.Input(id={"type": "policy-line-reason", "key": key}, type="text", placeholder="修改理由（必填）",
                  style={"width": "240px"}),
        button("儲存這條線的設定", {"type": "policy-line-save", "key": key}, primary=True)], className="pg-toolbar"))
    focus = next((o["label"] for o in lines.get("options") or [] if o.get("value") == lines.get("focus")), None)
    parts.append(danger_action(
        "這條線改回用全系統預設…",
        f"選定的線不再用自己的停機門檻，改用全系統預設（目前 {g:g} 分鐘）：這條線的告警、待辦與停機判斷立即依新值計算，"
        "已建模型的驗收數字不重算。姓名與理由用上方的修改人與理由欄。",
        [html.Div(danger_button(_line_reset_action(focus), {"type": "policy-line-reset", "key": key}, actor),
                  className="pg-toolbar")]))
    parts.append(html.Div(lines.get("focus_info"), id={"type": "policy-line-current", "key": key}, className="pg-help"))
    parts.append(html.Div(notice("已儲存", saved["text"]) if (saved or {}).get("key") == LINE_FEEDBACK_KEY else None,
                          id={"type": "policy-line-feedback", "key": key}, role="status"))
    stale = view.get("stale") or []
    if stale:
        srows = [html.Tr([html.Td(f"{it.get('display_name') or it['id']}（{it['id']}，{shown_time(it['created_at']) or it['created_at']}）"),
                          html.Td(f"{it['values'][key]['value']:g} 分鐘" if key in it["values"] else "—"),
                          html.Td(it["why"]),
                          html.Td(_stale_clear(it, actor))]) for it in stale]
        parts.append(html.Div([html.Strong("沒有產線在使用的設定"),
                               html.Small("清除需填姓名與理由（用上方表單的修改人與理由欄）。"),
                               html.Table([html.Thead(html.Tr([html.Th(x) for x in
                                                               ("產線（代號、建立時間）", "設定", "為什麼沒在用", "")])),
                                           html.Tbody(srows)], className="pg-asset-table")]))
    for it in view.get("ambiguous") or []:
        parts.append(html.Small(f"{it['id']}：{it['why']}", style={"color": AMBER}))
    return html.Div(parts, id="policy-stopgap-lines", className="pg-policy-lines")


def _line_reset_action(name):
    """「改回全系統預設」最終鈕的動作文字（名字由 clientside 依下拉選的線即時更新，見 demo_app）。"""
    return f"把「{name}」改回全系統預設" if name else "把這條線改回全系統預設"


def _stale_clear(it, actor):
    """殘留設定的「清除」（G1 §1.3 兩步紅框）：只刪這筆沒有產線在用的設定，產線本身與待辦不受影響。"""
    name = it.get("display_name") or it["id"]
    return danger_action("清除…", f"刪除「{name}」這筆沒有產線在使用的停機門檻設定（會留修改紀錄）；之後若還原同一條線，"
                                 "它會改用全系統預設。姓名與理由用上方的修改人與理由欄。",
                         [dcc.Store(id={"type": "policy-line-clear-label", "pid": it["id"]}, data={"name": name}),
                          danger_button(f"清除「{name}」的停機門檻設定", {"type": "policy-line-clear", "pid": it["id"]},
                                        actor)])


def _global_scope_note(lines):
    """G1 §1.3 末：全系統預設儲存前，按鈕上方寫會影響幾條線（另設門檻的線不受影響）。不是危險動作，不塗紅。"""
    if lines.get("registry_error"):
        return None
    n_own = len((lines.get("overview") or {}).get("in_use") or [])
    return html.Div(f"儲存全系統預設會影響 {lines.get('n_default', 0)} 條線"
                    f"（另有 {n_own} 條線用自己的設定，不受影響）。", className="pg-help")


def policy_panel(state, *, error=None, saved=None, lines=None, actor=None):
    """「判斷規則設定」區塊（監控設定頁）：每條規則的白話說明、預設值、目前值與修改紀錄；修改需填姓名與理由。

    saved＝剛儲存成功的 {key, text}：重畫時把「已儲存」放回那一項的按鈕下方（P0 收尾）。
    lines（P1-0）＝各產線停機門檻子區塊的資料（見 ``_line_rule_block``）；None＝不顯示子區塊（例如單元測試的舊呼叫）。
    actor（G1 §1.2）＝目前使用者：修改人欄產生時就帶入（理由不帶入）。"""
    head = [html.H3("判斷規則設定"),
            html.P("這些數值會直接改變告警判斷。修改後，首頁、產線頁與之後的資料管理檢查都會改用新值；"
                   "已保存的報告不變（封存），重新檢查時才用新值。修改需填姓名與理由，系統會留下修改紀錄。"
                   "停機門檻可以每條產線分開設定；其他規則全系統共用。",
                   className="pg-help")]
    if error:
        return html.Div(head + [notice("判斷規則設定檔無法讀取", error, "warning")], className="pg-policy")
    rows = []
    for key, item in state["values"].items():
        unit = item["unit"]
        last = (f"上次修改：{item['updated_by']}，{_record_time(item['updated_at'])}，理由：{item['reason']}" if not item["is_default"]
                else "尚未修改（使用預設值）")
        label = item["label"]  # 標題已有括號（加強檢查門檻（比較樣本段數））時把單位併進去，不疊兩組括號
        title = f"{label[:-1]}，單位：{unit}）" if label.endswith("）") else f"{label}（{unit}）"
        per_line = key in policy.LINE_KEYS
        rows.append(html.Div([
            html.Strong(title), html.P(item["help"], className="pg-help"),
            html.Div(f"預設 {item['default']:g} {unit}；目前 {item['value']:g} {unit}" + ("（全系統預設）" if per_line else "")),
            html.Small(last),
            _global_scope_note(lines) if per_line and lines is not None else None,
            html.Div([dcc.Input(id={"type": "policy-value", "key": key}, type="number", value=item["value"],
                                min=item["minimum"], max=item["maximum"], debounce=True, style={"width": "120px"}),
                      dcc.Input(id={"type": "policy-actor", "key": key}, type="text", placeholder="修改人姓名／工號",
                                value=actor or ""),
                      dcc.Input(id={"type": "policy-reason", "key": key}, type="text", placeholder="修改理由（必填）",
                                style={"width": "280px"}),
                      button("儲存全系統預設" if per_line else "儲存", {"type": "policy-save", "key": key}, primary=True)],
                     className="pg-toolbar"),
            # P0 收尾：儲存結果貼在這一項的按鈕下方（原本在整個區塊最後，按了看不到）
            html.Div(notice("已儲存", saved["text"]) if (saved or {}).get("key") == key else None,
                     id={"type": "policy-item-feedback", "key": key}, role="status"),
            _line_rule_block(state, lines, saved, actor) if per_line and lines is not None else None,
        ], className="pg-policy-item"))
    audit = state.get("audit") or []
    history = html.Details([html.Summary(f"修改紀錄（{len(audit)} 筆）"), html.Ul([
        html.Li(_audit_line(a)) for a in reversed(audit[-20:])])],
        className="pg-optional-tools") if audit else html.Small("尚無修改紀錄。")
    scope_note = html.P("加強檢查的兩項設定只影響之後建立的模型；已建立的模型保留建立當時的值，畫面會標示。"
                        "驗收最少時段數與誤報計法在每次「啟用」與資料管理驗證時，都用目前的值判斷。"
                        "停機門檻立即影響線上（每條線用自己的設定，沒設的用全系統預設），但不會重算已建模型的驗收數字。"
                        "自動監控間隔不影響任何判斷，只決定首頁何時提醒「可能已停擺」與每輪的時間預算；要和工作排程器一致。"
                        "已保存的報告不會改變。", className="pg-help")
    return html.Div(head + rows + [scope_note, history, html.Small(f"設定檔：{state['path']}", className="pg-help")],
                    className="pg-policy")


# ---------------- 2026-10 第三步 3a：驗收卡（新口徑）與驗收快照摘要 ----------------

def _pct(x):
    return "—" if x is None else f"{x:.0%}"


def _row_runs_text(runs):
    if not runs:
        return ""
    return "第 " + "、".join(f"{a}–{b}" for a, b in runs) + " 列"


def acceptance_criteria_text(criteria):
    """「依目前設定（最少 0 段、持續告警）」的共用措辭。"""
    from health_index.deploy.activation import basis_label
    return f"最少 {criteria.get('min_windows', 0)} 段、{basis_label(criteria.get('alarm_count', 2))}"


def _acceptance_basis_note(acc, alarm_count):
    w, k = acc.get("window"), acc.get("persistence_k") or 2
    snap = acc.get("policy") or {}
    gap = (snap.get("values") or {}).get("stop_gap_minutes")
    src = (snap.get("sources") or {}).get("stop_gap_minutes")  # P1-0：本線設定／全系統預設；舊快照沒有＝當時只有全系統值
    where = SOURCE_ZH.get(src) or "全系統設定"
    stop = f"停機 {gap:g} 分鐘以上（{where}）" if gap else "停機（達停機門檻）"
    if int(alarm_count) == 1:
        return (f"依目前設定，計法＝單次超標：任何一段（每段 {w} 筆）超標就算一次（較嚴）；"
                f"換產品或{stop}的時段不評分。")
    return (f"依目前設定，計法＝持續告警：同一產品連續 {k} 段（每段 {w} 筆）都超標才算，會變成待辦；"
            f"換產品或{stop}就重新計數。")


_FEW_EVIDENCE = 16  # 可判定段數少於這個數時，無法分辨誤報率 2% 和 20% 的模型（第三步 §0.3 操作特性表）


def fit_plan_lines(plan, *, where="card", picked_batches=True):
    """建模方式的白話說明（2026-10 第三步 3e；第②關預告與第④關驗收卡共用同一段文字）。

    使用者特別關心「建模跟以前不一樣」：一律寫出這次用「整段建模、段外驗收」還是「前後各半」、為什麼、代價。
    plan＝驗收紀錄或 ``demo.fit_plan_preview`` 的 ``fit_plan``；None＝3e 以前的紀錄（當時一律前後各半）。
    picked_batches：第②關使用者是否用「勾選批次」選段；False（連續區間、自動建議）時不附「勾選的正常批次越多…」
    （與使用者的操作無關）。驗收卡不知道當初的選段方式，沿用預設 True。
    回傳 {mode, head, why, cost, evidence, few}（沒有的項目為 None）。
    """
    from health_index.deploy.activation import MIN_BLOCKABLE_WINDOWS as need
    if not plan:
        return {"mode": "half", "head": "建模方式：前後各半", "few": None, "evidence": None,
                "why": "為什麼：這個版本建於整段建模規則上線前，當時一律用基準段前半訓練、後半檢查誤報。",
                "cost": "代價：訓練資料只有一半；同一段資料的後半檢查誤報可能偏樂觀。"}
    e_out, e_in = plan.get("outside_decidable"), plan.get("inside_decidable_if_half")
    look = "請看驗收卡上的 95% 上限" if where == "preview" else "請看下面的 95% 上限"
    if plan.get("mode") == "full":
        few = (f"誤報證據只有 {e_out} 段；這麼少的段數無法分辨誤報率 2% 和 20% 的模型，{look}。"
               if e_out is not None and e_out < _FEW_EVIDENCE else None)
        evidence = (f"誤報證據：整段建模只在基準段外 {e_out} 段上量；若用前後各半，還會多基準段後半 {e_in} 段"
                    "（同一段資料，可能偏樂觀）。" if e_out is not None and e_in is not None and e_out < e_in else None)
        return {"mode": "full",
                "head": f"建模方式：整段建模、段外驗收（所選基準段 {plan.get('selection_rows', 0):,} 筆全部用來訓練）",
                "why": (f"為什麼：基準段外有 {e_out} 段已確認正常的資料可以驗收（至少 {need} 段才可能顯示誤報超標），"
                        "所以用整段資料建模、誤報改在這些基準段外的資料上檢查，不必把基準段切一半。"
                        "訓練資料多一倍，加強檢查也較容易開啟。"),
                "cost": ("代價：整段建模沒有「基準段前半和後半是否一致」的檢查，基準段本身的問題只能從"
                         + ("下面的「偵測力」" if where == "card" else "驗收卡的「偵測力」") + "看出來。"),
                "evidence": evidence, "few": few}
    fit, hold = plan.get("fit_rows", 0), plan.get("holdout_rows", 0)
    code = plan.get("reason_code")
    if code in ("outside_too_short", "no_outside_rows"):
        why = (f"為什麼：基準段外可驗收的已確認正常資料不足 {need} 段（可判定 {e_out or 0} 段；至少要 {need} 段才可能"
               "顯示誤報超標），所以沿用前後各半。"
               + ("勾選的正常批次越多，基準段外可檢查誤報的資料越少。" if picked_batches else ""))
    elif code == "selection_mixed_products":
        prods = plan.get("selection_products") or {}
        main = max(prods, key=lambda g: prods[g]) if prods else ""
        others = "、".join(g for g in prods if g != main)
        listing = "、".join(f"{g} {n:,} 筆" for g, n in prods.items())
        why = (f"為什麼：所選基準段含 {len(prods)} 種產品（{listing}）；整段建模會把 {others} 也當成適用產品、"
               f"在 {others} 的資料上檢查誤報，所以改用前後各半。請確認是否要把 {others} 的資料選進來。")
    elif code == "no_truth":
        why = "為什麼：這份資料沒有「已確認正常」的標記，只能用基準段前半訓練、後半檢查誤報。"
    else:  # forced_half（測試／研究用）
        why = "為什麼：這次由測試／研究設定指定前後各半。"
    return {"mode": "half", "head": f"建模方式：前後各半（前半 {fit:,} 筆訓練、後半 {hold:,} 筆檢查誤報）",
            "why": why, "cost": "代價：訓練資料只有一半；同一段資料的後半檢查誤報可能偏樂觀。",
            "evidence": None, "few": None}


def fit_plan_preview_text(plan, *, picked_batches=False):
    """第②關選段讀數後面的「建模方式」一段（與建模同一個 plan_fit；不擬合）。picked_batches＝選法是「勾選批次」。"""
    lines = fit_plan_lines(plan, where="preview", picked_batches=picked_batches)
    body = " ".join(x for x in (lines["why"], lines["cost"], lines["few"]) if x)
    return html.Div([html.Strong(lines["head"]), html.Span("。" + body)],
                    className="pg-fit-plan", style={"fontSize": "12px", "marginTop": "4px"})


def _fit_plan_block(acc):
    lines = fit_plan_lines(acc.get("fit_plan"))
    rows = [html.Div(html.Strong(lines["head"]))]
    rows += [html.Div(lines[key]) for key in ("why", "cost", "evidence", "few") if lines[key]]
    return html.Div(rows, className="pg-fit-plan", style={"fontSize": "13px", "marginBottom": "8px"})


def _full_fit_cost_notice(acc):
    """整段建模但加強檢查因 block_short／iid_slow 沒開時的代價提示（設計 step3e §4.2）；其餘回 None。"""
    from health_index.deploy import activation as act, fwer_rule as fr
    rule = acc.get("fwer_rule") or {}
    if act.fit_mode(acc) != "full" or rule.get("enabled") is not False:
        return None
    if rule.get("reason_code") == "block_short":  # 需要的長度用 fwer_rule 的算式（單一來源，同 fwer_note）
        need = fr.need_fit(int(rule.get("window") or acc.get("window") or 0),
                           int(rule.get("threshold_m") or fr.DEFAULT_MIN_CAL_WINDOWS))
        return notice("整段建模，但加強檢查沒有開：", (
            f"這條線的資料前後相依，比較樣本只有 {rule.get('m')} 段（門檻 {rule.get('threshold_m')} 段；建模用的正常基準段"
            f"約 {need:,} 筆以上才會開）。這時偵測只靠一般檢查；在模擬資料上，這種情況下整段建模的偵測力可能比前後各半差"
            "（例：0/5 對 5/5）。請看下面的偵測力：持續告警段數若明顯少於單次超標段數，代表偏移要拖比較久才會變成待辦。"),
            "warning")
    if rule.get("reason_code") == "iid_slow":
        secs, cap = rule.get("seconds_per_window"), rule.get("max_seconds")
        secs_text = "—" if secs is None else f"{float(secs):.2f}"
        cap_text = "—" if cap is None else f"{float(cap):g}"
        return notice("整段建模，加強檢查因計算時間沒有開：", (
            f"整段建模的訓練資料是前後各半的兩倍，建模時這台電腦上加強檢查每段要 {secs_text} 秒，超過上限 {cap_text} 秒"
            "（模擬資料上，訓練筆數加倍時計算時間約變 4 倍；秒數會隨電腦與當下負載不同）。偵測只靠一般檢查。"
            "有權限的人可以在「判斷規則設定」調高上限，但時間線、首頁與排程都會變慢。"), "warning")
    return None


def _has_cjk(text):
    """A4b N7：字串裡有沒有中日韓統一表意文字（系統自己寫給人看的訊息都是中文；計算套件的警告是英文）。"""
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(text))


def acceptance_card(acc, criteria):
    """第④關驗收卡（設計 §8.3）：段外／段內誤報、可判定時段數、誤報事件、醒目的 95% 上限、偵測力、啟用條件。

    criteria＝啟用當下的判斷規則（最少時段數、計法）；判斷一律即時呼叫 activation，不讀紀錄裡的 fpr_ok。
    """
    from health_index.deploy import activation as act
    alarm_count = int(criteria.get("alarm_count", 2))
    groups = acc.get("groups") or {}
    outside, inside = groups.get("outside") or {}, groups.get("inside") or {}
    blockers = act.activation_blockers(acc, criteria)
    codes = {b["code"] for b in blockers}
    persistent = alarm_count != 1
    full = act.fit_mode(acc) == "full"
    small_font = {"fontSize": "12px", "color": GRAY}
    title = [html.Strong("誤報：正常時會不會亂報")]
    if "fpr_unverified" in codes:
        title.append(html.Span("誤報未驗證", className="pg-status alarm", style={"marginLeft": "8px"}))
    parts = [_fit_plan_block(acc), html.Div(title), html.Div(_acceptance_basis_note(acc, alarm_count), style=small_font)]

    def cells(name, group):
        view = act.fpr_view(group, alarm_count)
        if name == "inside" and full:  # 3e：整段建模時基準段全部用於訓練，段內不適用（不是「無資料」）
            return [html.Td("—"), html.Td("—"), html.Td("—"), html.Td("—"), html.Td("不適用", style={"color": GRAY})]
        if not view["available"]:
            return [html.Td("—"), html.Td("—"), html.Td("—"), html.Td("—"), html.Td("無資料", style={"color": GRAY})]
        denom, up = view["denom"], view["upper95"]
        if not denom:
            result = html.Span("未量測", style={"color": GRAY})
        elif act.fpr_exceeds(view):
            result = html.Span("✗ 超標", style={"color": RED, "fontWeight": 600})
        elif view["small"]:
            result = html.Span("✓ 樣本少", style={"color": GRAY})
        else:
            result = html.Span("✓", style={"color": GREEN})
        alarms = "—" if not denom else (f"{view['alarms']} 段（{_pct(view['rate'])}）" if view["alarms"]
                                        else "0 段")
        upper = html.Span(_pct(up), style={"fontSize": "20px", "fontWeight": 700,
                                           "color": AMBER if (up is not None and up > 0.2) else "inherit"})
        return [html.Td(f"{group.get('windows', 0)}（{denom}）"), html.Td(alarms),
                html.Td(f"{group.get('events', 0)} 次" if persistent and denom else "—"), html.Td(upper),
                html.Td(result)]

    out_label = [html.Div("基準段外的已確認正常資料")]
    if outside.get("source") == "unavailable":
        out_label.append(html.Small("這份資料沒有真值，段外不可得", style=small_font))
    else:
        where = _row_runs_text(outside.get("row_runs"))
        if outside.get("includes_clean_reentry"):
            where += "，含換產品之後的已確認正常資料"  # P1-6 A2：與換線回來判定的「乾淨回來了」區分（真值正常資料）
        out_label += [html.Small(where, style=small_font),
                      html.Small("段外資料隨所選基準段不同而不同，不同選段的數字不能直接比較", style=small_font)]
        out_dec = act.fpr_view(outside, 2)["denom"]
        if not full and acc.get("primary_group") == "inside" and out_dec:  # 3e：段外不足以顯示超標，以段內為準
            out_label.append(html.Small(f"段外只有 {out_dec} 段可判定，不足以顯示誤報超標，誤報以基準段後半為準",
                                        style=small_font))
    if full:
        in_label = [html.Div("基準段後半：不適用（整段建模，基準段全部用於訓練）")]
    else:
        in_label = [html.Div("基準段後半"),
                    html.Small("只用同一段正常資料的後半檢查，可能偏樂觀"
                               + ("；" + _row_runs_text(inside.get("row_runs")) if inside.get("row_runs") else ""),
                               style=small_font)]
    head = ["驗收資料", "時段數（可判定的）", f"誤報（{act.basis_label(alarm_count)}）", "誤報事件",
            html.Span(["95% 上限", html.Br(), html.Small("真實誤報率很可能不超過這個數字（95% 信心）",
                                                         style={"fontWeight": 400})]), "結果"]
    table = html.Table([html.Thead(html.Tr([html.Th(h) for h in head])), html.Tbody([
        html.Tr([html.Td(out_label)] + cells("outside", outside)),
        html.Tr([html.Td(in_label)] + cells("inside", inside))])],
        className="pg-asset-table", style={"marginTop": "6px"})
    parts.append(html.Div(table, className="pg-table-wrap"))
    other = [(n, g) for n, g in (("段外", outside), ("段內", inside)) if g.get("scored") is not None]
    if persistent and other:
        parts.append(html.Div("單次超標（供參考）：" + "、".join(f"{n} {g.get('single')} 段" for n, g in other),
                              style=small_font))
    elif other:
        parts.append(html.Div("持續告警（供參考）：" + "、".join(f"{n} {g.get('persistent')} 段" for n, g in other),
                              style=small_font))
    in_view = act.fpr_view(inside, alarm_count)
    if not full and not in_view["denom"] and acc.get("primary_group") == "outside":
        parts.append(html.Div(f"基準段後半未量測：只有 {inside.get('rows', 0)} 筆、可判定的時段 0 段，"
                              "只用段外資料判斷。", style=small_font))
    tech = []  # A4b N7：計算套件的英文警告（不含中文字）收進最下方「技術細節」，不放主畫面；系統自己的中文提醒照舊
    for note in acc.get("warnings") or []:
        if _has_cjk(note):
            parts.append(html.Div(note, style=small_font))
        else:
            tech.append(str(note))
    contamination = acc.get("selection_contamination") or {}
    if contamination.get("drift_rows"):
        used = ("但整段建模時全部用於訓練" if full else "但訓練用到的前半仍包含它們")
        parts.append(html.Div(f"所選基準段含已知偏移 {contamination['drift_rows']} 列（已從驗收排除，{used}）。",
                              style={"fontSize": "12px", "color": AMBER}))
    products = contamination.get("products") or {}
    if len(products) > 1:
        parts.append(html.Div("所選基準段含 {} 種產品（{}）。".format(
            len(products), "、".join(f"{g} {n:,} 列" for g, n in products.items())),
            style={"fontSize": "12px", "color": AMBER}))
    if outside.get("source") == "unavailable":
        parts.append(notice("這份資料沒有已確認正常的對照資料。",
                            "誤報率只能用基準段後半檢查（同一段正常資料，可能偏樂觀）；上線後請用確認正常的時段再驗證。",
                            "warning"))
    primary = groups.get(acc.get("primary_group") or "inside") or {}
    pview = act.fpr_view(primary, alarm_count)
    if pview["denom"] and pview["small"] and not act.fpr_exceeds(pview):  # 通過但樣本少：提醒上限，別只看 ✓
        label = act.GROUP_LABEL.get(acc.get("primary_group") or "inside", "")
        parts.append(notice("樣本有限：", (
            f"{label}只測了 {pview['denom']} 段可判定的時段。{pview['alarms']} 段誤報只表示真實誤報率"
            f"「很可能不超過 {_pct(pview['upper95'])}」；要證明不超過 5%，需要 59 段都不誤報。"
            "這個上限假設每段互相獨立；連續製程前後相依時，實際不確定性更大。"
            + ("整段建模時誤報證據只來自基準段外；這些時段多是同一段連續資料，彼此相關，實際的不確定性比上限顯示的更大。"
               if full else "")), "warning"))
    cost = _full_fit_cost_notice(acc)
    if cost is not None:
        parts.append(cost)
    y_where = "基準段外" if acc.get("y_fpr_group") == "outside" else "基準段後半"
    if acc.get("y_holdout_fpr") is not None:
        parts.append(html.Div(f"品質（Y）側誤報（{y_where}）：{_pct(acc.get('y_holdout_fpr'))}"
                              + ("" if acc.get("y_fpr_ok") is not False else "，超過 5%"), style=small_font))
    elif acc.get("has_y_health"):  # 有品質模型但量不到：明講未量測（使用者裁決 Q-3e-2），不能什麼都不說
        parts.append(html.Div("品質（Y）側誤報：未量測（每段的品質量測少於 5 筆，無法評估）。", style=small_font))
    unverified = next((b for b in blockers if b["code"] == "fpr_unverified"), None)
    if unverified:
        parts.append(html.Div(unverified["reason"] + "依規定不能啟用為現役。", style={"color": RED, "fontSize": "13px"}))
    if not persistent:
        parts.append(html.Div("目前驗收計法是「單次超標」（較嚴）。首頁燈號仍用持續告警。", style=small_font))

    parts.append(html.Div([html.Strong("偵測力：抓不抓得到已知偏移"), html.Small("（以單次超標計）", style=small_font)],
                          style={"marginTop": "10px"}))
    drift = acc.get("drift") or {}
    if acc.get("drift_recall") is None:  # P1-M4b 收尾 (7)：有標準答案時是選段沒讓已知偏移落在段外，不是資料沒有偏移
        parts.append(notice("偵測力未驗證", "這份資料沒有已知偏移的時段。" if act.truth_none(acc) else
                            "所選基準段之外沒有可評分的已知偏移時段（已知偏移可能被選進基準段，或落在不評分的時段）；"
                            "改選基準段讓已知偏移落在段外，才量得到偵測力。", "warning"))
    else:
        scored, single = drift.get("scored"), drift.get("single")
        if acc.get("recall_ok") is False:
            parts.append(html.Div(f"✗ 已知偏移 {scored} 段只有 {single} 段超標——這個模型可能抓不到真正的偏移",
                                  style={"color": RED, "fontSize": "13px"}))
        else:
            first = drift.get("first_persistent_window")
            extra = (f"；持續告警 {drift.get('persistent')} 段，第 {first} 段起持續告警" if first else "；沒有持續告警")
            parts.append(html.Div(f"✓ 已知偏移 {scored} 段中有 {single} 段超標（{_pct(acc.get('drift_recall'))}）{extra}",
                                  style={"color": GREEN, "fontSize": "13px"}))
    if acc.get("spc_blind") is not None:  # 3e：註明 SPC 管制線的基準（整段建模時以訓練用的整段基準訂）
        base = ("以訓練用的基準段（整段）訂管制線" if acc.get("spc_ref_group") == "training"
                else "以基準段後半訂管制線")
        parts.append(html.Div(f"單變數 SPC 對照（{base}）：" + (
            "逐參數管制圖對這些已知偏移幾乎看不出來（隱性偏移，正是多變量檢查要抓的）" if acc.get("spc_blind")
            else "逐參數管制圖也看得出這些已知偏移（不是隱性偏移）"), style=small_font))
    if full:  # A10 選擇偏誤揭露：整段建模時改成一般字級（結果隨選段長度不單調，設計 step3e §4.2）
        parts.append(html.Div("同一份資料換不同選段，結果不一定隨長度變好；反覆換選段直到通過，會讓驗收數字偏樂觀。"
                              "每次建模都會留下一個待啟用版本。", style={"fontSize": "13px", "marginTop": "6px"}))

    # 主代理（P1-M4b 收尾複驗）：只剩可豁免的「偵測力未驗證」時，不能寫紅色「不符合啟用條件」——正下方啟用區寫的是
    # 「可啟用（效能未驗證）」，兩句互相矛盾。
    only_waived = bool(blockers) and not act.hard_blockers(blockers)
    verdict = ("符合啟用條件" if not blockers else
               f"{act.CAN_ACTIVATE_UNVERIFIED}（偵測力未驗證這一條可由負責人勾選豁免）" if only_waived else "不符合啟用條件")
    verdict_head = (f"依新驗收規則（建模當下的設定：{acceptance_criteria_text(criteria)}；之後改了設定，"
                    "請看下方啟用區、版本紀錄或產線頁的最新判定）：" + verdict)
    reasons = [html.Li([b["reason"], html.Span(" → " + b["remedy"], style={"color": GRAY})]) for b in blockers]
    tone = "healthy" if not blockers else "warning" if only_waived else "alarm"
    parts.append(html.Div([html.Span(verdict_head, className="pg-status " + tone),
                           html.Ul(reasons, style={"fontSize": "13px"}) if reasons else html.Span()],
                          style={"marginTop": "10px"}))
    pol = acc.get("policy") or {}
    parts.append(html.Details([
        html.Summary("技術細節", style={"fontSize": "12px", "color": "#888", "cursor": "pointer"}),
        html.Div(f"{acc.get('verdict', '')}｜判斷規則 v{pol.get('version', '?')}（建模時讀取：{pol.get('taken_at', '')}）",
                 style={"fontSize": "12px", "color": "#888"}),
        *([html.Div(f"計算套件的英文警告 {len(tech)} 則（原文，回報問題時可附上；上面的數字照常算完）：",
                    style={"fontSize": "12px", "color": "#888", "marginTop": "4px"})]
          + [html.Div(t, style={"fontSize": "12px", "color": "#888"}) for t in tech] if tech else [])]))  # A4b N7
    return html.Div(parts, className="pg-acceptance")


def acceptance_brief(acc, criteria=None):
    """驗收快照一行摘要（版本紀錄、產線明細）：新舊格式都能顯示，舊紀錄不因缺新欄位而整頁失效（設計 §8.7）。"""
    if not acc:
        return "（無驗收快照）"
    if acc.get("schema") != 2:
        fpr, recall = acc.get("holdout_golden_fpr"), acc.get("drift_recall")
        rtxt = _pct(recall) if isinstance(recall, (int, float)) else "未驗證"
        return (f"舊版驗收（只看基準段後半，單次超標）：誤報 {fpr}、抓到已知偏移 {rtxt}。"
                "此版本建立時沒有量基準段外的正常資料，也沒有統計上限。")
    from health_index.deploy import activation as act
    if criteria is None:
        criteria = act.criteria_from_values((acc.get("policy") or {}).get("values") or {})
    alarm_count = int(criteria.get("alarm_count", 2))
    groups = acc.get("groups") or {}
    full = act.fit_mode(acc) == "full"
    bits = []
    for name, label in (("outside", "段外"), ("inside", "段內")):
        view = act.fpr_view(groups.get(name), alarm_count)
        if name == "inside" and full:
            bits.append("段內不適用")
        elif not view["available"]:
            bits.append(f"{label}不可得")
        elif not view["denom"]:
            bits.append(f"{label}未量測")
        else:
            bits.append(f"{label} {view['alarms']}/{view['denom']} 段（95% 上限 {_pct(view['upper95'])}）")
    drift = acc.get("drift") or {}
    dtxt = (f"已知偏移 {drift.get('single')}/{drift.get('scored')} 段超標" if acc.get("drift_recall") is not None
            else "偵測力未驗證")
    blockers = act.activation_blockers(acc, criteria)
    ok = not act.hard_blockers(blockers)
    verdict = (CAN_ACTIVATE_UNVERIFIED if ok and act.waived_blockers(blockers)  # P1-M4b：不寫成「符合」
               else f"{'符合' if ok else '不符合'}啟用條件")
    return (f"驗收（{'整段建模' if full else '前後各半'}，{act.basis_label(alarm_count)}）："
            + "；".join(bits) + f"；{dtxt}"
            + f"（依 {acceptance_criteria_text(criteria)}：{verdict}）")


# ---------------- 2026-10 第三步 3b：加強檢查說明（D1）與設定差異提示 ----------------

# 在模擬資料（tep_tp 保時序、每段 60 筆、持續告警口徑）上，比較樣本只有 m 段的模型開啟加強檢查後，正常時段持續告警
# 平均多出的百分點（D1 實驗表，scratchpad d1/result.json）；查不到的 m 寫「約 4–16」。
_FWER_EXTRA_PP = {1: "約 6", 2: "約 16", 3: "約 4–16", 4: "約 16", 5: "約 14", 6: "約 8", 7: "約 4"}


def _fwer_extra_text(m):
    if m == 0:
        return "幾乎沒有差別，因為不開時本身就已經大量亮燈（約 95%）"
    return f"平均多出{_FWER_EXTRA_PP.get(m, '約 4–16')} 個百分點"


def fwer_cap_lowered(rule, policy_snapshot=None):
    """Q3（使用者裁決）：加強檢查因「每段計算上限」被調低（低於預設）而關閉時，回傳要用橘色標示的一句話；否則 None。
    不擋啟用（修改有稽核），只醒目標示。只有「照預設上限本來會開」（量到的秒數不超過預設）才歸因到調低；
    秒數本來就超過預設時，不論上限多少都會關，寫成「被調低造成」是不實的（Rule 12）。"""
    if not rule or rule.get("reason_code") != "iid_slow":
        return None
    cap, secs = rule.get("max_seconds"), rule.get("seconds_per_window")
    default = float(policy.SETTINGS["fwer_max_seconds_per_window"].default)
    if cap is None or secs is None or float(cap) >= default or float(secs) > default:
        return None
    change = ((policy_snapshot or {}).get("changes") or {}).get("fwer_max_seconds_per_window") or {}
    who = f"（{change.get('by') or '修改人未記錄'} 於 {_record_time(change.get('at')) if change.get('at') else '時間未記錄'} 修改）"
    return f"加強檢查是因為「判斷規則設定」的計算上限被調低（{float(cap):g} 秒，預設 {float(default):g} 秒）而關閉{who}。"


def fwer_note(rule, *, acc=None, alarm_count=2, blocked=False, window=None, half=True, legacy_enabled=None,
              policy_snapshot=None):
    """加強檢查說明（設計 §8.4）：開了沒、為什麼；精靈第④關、版本紀錄、產線明細、M2 候選、比較／驗證報告共用。

    rule＝模型保存的 D1 判定（``bundle.fwer_rule``／其快取）；None＝規則上線前的舊模型。acc 給了時，「已開啟」先引用
    這個模型自己的段外驗收數字。blocked（建模被擋或不符合啟用條件）時不顯示「要開啟需要的長度」，避免和擋下原因
    並排被讀成補救方式（開了加強檢查不代表能通過驗收）。half：舊精靈前後各半（True）／M2 候選整段訓練（False）。
    """
    from health_index.deploy import activation as act, fwer_rule as fr
    small = {"fontSize": "12px", "color": GRAY}
    if not rule:
        state = {True: "已開", False: "未開"}.get(legacy_enabled, "是否開啟")
        return html.Div([html.Strong("加強檢查："), html.Span(
            f"這個模型建於加強檢查規則上線前，加強檢查{state}是當時的固定設定，沒有依長度判斷的紀錄。"
            + ("（精靈建的模型當時一律未開。）" if legacy_enabled is None else ""), style=small)], className="pg-fwer-note")
    on, code = bool(rule.get("enabled")), rule.get("reason_code")
    m, m_min = rule.get("m"), int(rule.get("threshold_m") or fr.DEFAULT_MIN_CAL_WINDOWS)
    W = int(window or rule.get("window") or 60)
    t, cap = rule.get("seconds_per_window"), float(rule.get("max_seconds") or fr.DEFAULT_MAX_SECONDS)
    secs = "—" if t is None else f"{float(t):.2f}"
    short = {"block_short": f"資料前後相依，比較樣本只有 {m} 段，門檻 {m_min} 段",
             "block_enough": f"比較樣本 {m} 段，達到門檻 {m_min} 段",
             "iid_fast": f"資料前後不相依，每段約 {secs} 秒，未超過上限 {cap:g} 秒",
             "iid_slow": f"每段約 {secs} 秒，超過上限 {cap:g} 秒",
             "no_split": "訓練資料太短，切不出比較樣本"}.get(code, "")
    summary = html.Div([html.Strong("加強檢查：" + ("已開啟" if on else "未開啟")),
                        html.Span(f"（{short}）" if short else "", style=small)])
    body = []
    cost = ("代價：每個儀表都還在規格內、但儀表之間的關係慢慢走樣的隱性偏移，這個模型可能較晚發現，甚至抓不到。")
    same = f"驗收報告和上線監控用的是同一個設定（都{'已開' if on else '沒開'}），兩邊的告警數字口徑一致。"
    own = ""
    if acc and on:
        view = act.fpr_view((acc.get("groups") or {}).get("outside"), alarm_count)
        if view["available"] and view["denom"]:
            own = (f"這個模型自己的驗收：段外 {view['alarms']}/{view['denom']} 段誤報"
                   f"（上限 {_pct(view['upper95'])}）。")
    if code == "block_short":
        body += [html.P("這個模型的「加強檢查」沒有開，是系統依正常基準段長度自動判斷的，不是故障。"),
                 html.P(f"原因：這條線的資料前後相依（連續製程常見）。加強檢查要從訓練資料的最後三分之一，切出至少 {m_min} 段"
                        f"完整時段（每段 {W} 筆）當比較樣本。這次只切得出 {m} 段（訓練資料 {rule.get('n_fit')} 筆，其中最後 "
                        f"{rule.get('n_cal')} 筆可用）。樣本這麼少就開，正常生產時也會常亮燈：在模擬資料上，比較樣本只有 "
                        f"{m} 段的模型開啟後，正常時段的持續告警{_fwer_extra_text(m)}。"),
                 html.P(cost)]
        if not blocked:
            full_fit = bool(acc) and act.fit_mode(acc) == "full"  # 3e：整段建模時整段都用來訓練
            need = fr.forecast(0, W, half=half and not full_fit, min_cal_windows=m_min)
            if full_fit:
                need_text = f"要開啟需要的長度：建模用的正常基準段約 {need['need_fit']:,} 筆以上（整段建模，整段都用來訓練）。"
            elif half:
                need_text = (f"要開啟需要的長度：建模用的正常基準段約 {need['need_sel']:,} 筆以上"
                             f"（其中前半 {need['need_fit']:,} 筆用來訓練）。")
            else:
                need_text = f"要開啟需要的長度：候選的訓練段約 {need['need_fit']:,} 筆以上。"
            body.append(html.P(need_text + "加強檢查開啟不代表能通過驗收。"))
        body.append(html.P(same))
    elif code == "block_enough":
        body += [html.P("這個模型的「加強檢查」已開啟：除了一般檢查，還會比對儀表之間的關係有沒有慢慢走樣，"
                        "用來抓「每個儀表都在規格內」的隱性偏移。"),
                 html.P(f"依據：正常基準段夠長，訓練資料最後三分之一切得出 {m} 段完整時段，達到 {m_min} 段的門檻。"),
                 html.P(own + "（模擬資料上，達門檻的模型開啟後正常時段持續告警平均只多約 2 個百分點。）"),
                 html.P(f"每段加強檢查約需 {secs} 秒；出現告警的時段約 2 倍。" + same)]
    elif code == "iid_fast":
        body += [html.P("這個模型的「加強檢查」已開啟：除了一般檢查，還會比對儀表之間的關係有沒有慢慢走樣。"),
                 html.P(f"依據：這條線的資料前後不相依，加強檢查的統計比較不受基準段長度影響。建模時用正常時段試算每段約 "
                        f"{secs} 秒，未超過上限 {cap:g} 秒；出現告警的時段約 2 倍。"),
                 html.P(own + "（在 TEP 模擬資料上，開啟後換線後真值正常的時段持續告警平均約多 4 個百分點。）"),
                 html.P(same)]
    elif code == "iid_slow":
        body += [html.P("這個模型的「加強檢查」沒有開，是系統依建模時的計算時間自動判斷的，不是故障。"),
                 html.P(f"原因：建模時試算每段加強檢查要 {secs} 秒，超過設定上限 {cap:g} 秒。這是為了避免回播、首頁刷新與"
                        "排程卡住。基準段長度本身不是問題；計算量主要隨訓練筆數增加。"),
                 html.P(cost), html.P(same)]
    else:  # no_split
        body += [html.P("這個模型的「加強檢查」沒有開，是系統自動判斷的，不是故障。"),
                 html.P("原因：訓練資料太短，切不出獨立的比較樣本；開啟後誤報無法控制。"), html.P(cost), html.P(same)]
    if int(alarm_count) == 1:
        body.append(html.P("目前驗收計法是「單次超標」，但加強檢查門檻是用持續告警標定的；在模擬資料上，"
                           "達門檻的模型單次誤報約多 6 個百分點。"))
    for w in rule.get("warnings") or []:
        body.append(html.P("計算提示：" + str(w), style=small))
    foot = html.Small(f"門檻（{m_min} 段）與上限（{cap:g} 秒）是暫定值。門檻是用模擬資料（TEP 保時序、每段 60 筆）在「持續告警」"
                      "口徑下實測的；其他窗長、真實產線尚未驗證，上線後請持續觀察誤報。計算秒數會因電腦與負載不同而不同。"
                      "可在「監控設定 → 判斷規則設定」調整。", style=small)
    parts = [summary]
    lowered = fwer_cap_lowered(rule, policy_snapshot if policy_snapshot is not None else (acc or {}).get("policy"))
    if lowered:
        parts.append(html.Div(lowered, style={"color": "#c2410c", "fontWeight": 600, "fontSize": "13px"}))
    parts.append(html.Details([html.Summary("加強檢查說明", style={"fontSize": "12px", "cursor": "pointer"}),
                               html.Div(body + [foot], style={"fontSize": "13px"})]))
    return html.Div(parts, className="pg-fwer-note")


def policy_diff_notes(diffs):
    """設定差異提示（設計 §2.3、§8.6）：依作用範圍寫不同的話。
    model（隨模型凍結）＝「此模型建立時是…（目前…）」；live（即時）＝「驗收時…，線上目前用…」；
    decision（啟用當下判斷）＝不寫「舊設定」（一律依目前設定判斷），只加小字「建模當時：…」。"""
    from health_index.deploy.activation import basis_label
    out = []
    for d in diffs or []:
        then, now, unit = d["then"], d["now"], d["unit"]
        if d["scope"] == "model":
            name = d["label"].split("（")[0]
            out.append(html.Div(f"此模型建立時的{name}是 {then:g} {unit}（目前 {now:g} {unit}）。"
                                "舊模型不會自動改變；要套用新設定，請重新建模。", style={"fontSize": "12px", "color": AMBER}))
        elif d.get("kind") == "line_mismatch":  # P1-0 addendum ①：不自行挑一邊比
            other = d.get("snapshot_line") or {}
            out.append(html.Div(f"建模快照屬於另一條線（{other.get('display_name') or other.get('id')}，"
                                f"建立於 {_record_time(other.get('created_at'))}），無法和這條線目前的停機門檻比較；"
                                "要一致，請為這條線重新建模。", style={"fontSize": "12px", "color": AMBER}))
        elif d["scope"] == "live" and d["key"] == "stuck_multiplier":  # A7：不能被說成停機門檻（Rule 12）
            out.append(html.Div(f"驗收時卡值倍數是 {then:g} 倍，線上目前用 {now:g} 倍；驗收的無法判讀段數可能和線上不同。"
                                "要一致，請重新建模。", style={"fontSize": "12px", "color": AMBER}))
        elif d["scope"] == "live" and d["key"] != "stop_gap_minutes":
            out.append(html.Div(f"驗收時{d['label']}是 {then:g}{unit}，線上目前用 {now:g}{unit}。",
                                style={"fontSize": "12px", "color": AMBER}))
        elif d["scope"] == "live":
            when = SOURCE_ZH.get(d.get("then_source")) or "當時為全系統設定"
            now_where = f"（{SOURCE_ZH[d['now_source']]}）" if d.get("now_source") in SOURCE_ZH else ""
            out.append(html.Div(f"驗收時停機門檻是 {then:g} 分鐘（{when}），線上目前用 {now:g} 分鐘{now_where}；"
                                "驗收的持續告警數可能和線上不同。要一致，請重新建模。",
                                style={"fontSize": "12px", "color": AMBER}))
        elif d["key"] == "acceptance_alarm_count":
            out.append(html.Small(f"建模當時：{basis_label(then)}", style={"color": GRAY}))
        else:
            out.append(html.Small(f"建模當時：最少 {then:g} {unit}", style={"color": GRAY}))
    return out


def fwer_settings_diff_notice(settings_diff):
    """M2 比較／驗證報告（設計 §8.4 末）：兩版加強檢查設定不同時，放在報告最上方的醒目黃框；相同時回 None。"""
    flags = (settings_diff or {}).get("compute_fwer")
    if not flags:
        return None
    state = {k: "已開" if v else "未開" for k, v in flags.items()}
    return notice("兩版加強檢查設定不同",
                  f"原模型「{state.get('reference', '—')}」、候選「{state.get('candidate', '—')}」"
                  "（候選依自己的訓練段長度判斷）。兩邊的觸發數不同，可能是加強檢查造成的，不一定代表基準改變；請分開解讀。",
                  "warning")


def save_policy(data_dir, key, value, actor, reason, version):
    """畫面「儲存」：一律走 policy.update（必填姓名與理由、稽核、原子寫入、擋同時修改）。不合法時拋 ValueError。"""
    state = policy.update(data_dir, key, value, by=actor, reason=reason, expected_version=version)
    item = state["values"][key]
    if key in policy.LINE_KEYS:  # P1-0 收尾：可分線設定的規則要寫明改的是全系統預設，不會被讀成某一條線
        return (f"已儲存：{item['label']}的全系統預設改為 {item['value']:g} {item['unit']}（修改人 {item['updated_by']}）。"
                "沒有另外設定的產線都改用這個值；另有本線設定的產線不變。")
    return f"已儲存：{item['label']}改為 {item['value']:g} {item['unit']}（修改人 {item['updated_by']}）。"


def stop_gap_button_source(where):
    """「設定這條線的停機門檻」按鈕的 id source：一律以 stopgap 開頭（_open_settings 據此預選這條線），後面接位置。
    demo_app 把所有畫面同時掛在頁面上（只用 display:none 隱藏），同一條線在首頁、清單、明細、證據、資料管理、
    候選建議的按鈕若共用同一個 id，Dash 會讓按鈕失效（P1-0 程式審查實測），所以每個位置要不同。"""
    return f"stopgap-{where}"


def stop_gap_button(pid, where, *, primary=False):
    """一鍵到這條線的停機門檻設定處（P1-0 §4.4）；where＝按鈕所在位置（home／detail／results／data／candidate）。"""
    return button("設定這條線的停機門檻", {"type": "ui-config", "pid": pid, "source": stop_gap_button_source(where)},
                  primary=primary)


def stop_gap_fix_button(exc, where):
    """錯誤是「停機門檻不大於取樣間隔」且知道是哪條線時，在訊息下方放一顆按鈕直接到那條線的設定處（P1-0 §3.5）。"""
    from health_index.deploy.sources import StopGapConflict
    if isinstance(exc, StopGapConflict) and exc.pid:
        return stop_gap_button(exc.pid, where)
    return None


def save_line_policy(registry_path, data_dir, pid, value, actor, reason, version, *, bound=False):
    """畫面「儲存這條線的設定」／「這條線改回用全系統預設」（value=None）：一律走 ``demo.set_line_policy``
    （登錄查得到、未刪除、有建立時間才寫；必填姓名與理由、稽核、擋同時修改）。不合法時拋 ValueError。

    bound＝這條線已在資料管理套用工作區版本：首頁顯示的是當時驗證報告的結果，成功訊息本身要講明（設計 §4.1）。"""
    from health_index.deploy import demo
    if version is None:
        raise ValueError("畫面還沒載入判斷規則設定的版本，請重新整理後再試。")
    state = demo.set_line_policy(registry_path, data_dir, pid, "stop_gap_minutes", value, by=actor, reason=reason,
                                 expected_version=int(version))
    last = state["audit"][-1]
    name = (last.get("line") or {}).get("display_name") or pid
    if value is None:
        now = policy.effective(state, "stop_gap_minutes", None)["value"]
        text = (f"已儲存：「{name}」改回用全系統預設（目前 {now:g} 分鐘）"
                f"（修改人 {last['by']}）。")
    else:
        text = f"已儲存：「{name}」的停機門檻改為 {last['new']:g} 分鐘（修改人 {last['by']}）。"
    text += "只影響這條線，其他產線不變。已保存的報告不變；重新檢查時才用新值。"
    if bound:
        text += "這條線目前在首頁顯示的是當時驗證報告的結果（當時的停機門檻）；要到資料管理重新驗證，首頁才會改用新值。"
    return text


def clear_line_policy(data_dir, line, actor, reason, version):
    """清除「沒有產線在使用的設定」（殘留紀錄）：line＝殘留紀錄自己的身分；同樣要姓名、理由與版本。"""
    if version is None:
        raise ValueError("畫面還沒載入判斷規則設定的版本，請重新整理後再試。")
    policy.update_line(data_dir, "stop_gap_minutes", line, None, by=actor, reason=reason, expected_version=int(version))
    return (f"已清除：{line.get('display_name') or line['id']}（{line['id']}，建立於 {_record_time(line['created_at'])}）的停機門檻設定"
            "（這筆設定原本就沒有產線在使用）。")


def _pending_next_step(pv):
    """首頁「建議下一步」（只有待啟用版本的線）：查看驗收原因，並附第一個原因（設計 §6.3）。"""
    if pv.get("first_reason"):
        why = pending_reason(pv)
    elif pv.get("allowed") and pv.get("unverified"):
        why = UNVERIFIED_PENDING_TEXT
    elif pv.get("allowed"):
        why = "符合啟用條件，請到版本與驗收紀錄啟用"
    else:
        why = "判斷規則設定讀不到，無法判斷能否啟用"
    return html.Div(["查看待啟用版本的驗收原因", html.Small(why, style={"color": AMBER})])


def activation_panel(m, *, current=None, criteria=None, policy_error=None, bound=False, where="history",
                     actor=None):
    """啟用區（2026-10 第三步 3c；設計 §8.5）：精靈第④關與版本紀錄頁共用。

    一律依**目前**判斷規則（criteria）即時重算 ``activation.describe``，不讀建模當時的卡片或紀錄裡的 fpr_ok／passed；
    不能啟用時按鈕停用、逐條寫原因與做得到的補救；全部原因都是資料限制時加結語。確認勾選框、輸入框與按鈕一律四個
    一起出現（啟用 callback 用 ALL 依序對應）。m＝registry 模型紀錄；current＝目前現役紀錄（或 None）。
    P1-M4b（使用者裁決 Q-M1 (b)）：只剩可豁免的「偵測力未驗證」時寫「可以啟用（效能未驗證）」，顯示勾選框
    「我了解這個模型抓偏移的能力沒有驗證過」、理由改必填；勾選與理由由 registry 把關（畫面不是唯一關卡）。
    P1-M4b 收尾：按鈕在勾選之前停用（``demo_app._ack_gate`` 依勾選切換；registry 仍拒絕，雙重把關）；不能啟用時，可豁免的
    「偵測力未驗證」與真正擋住的原因分開寫（「不能啟用」清單＝registry ``ActivationBlocked`` 列的原因）；已啟用的
    效能未驗證現役也標「效能未驗證」。
    G1（§1.2、§1.3）：啟用人欄帶入目前使用者 actor（原本是這台瀏覽器記住的上一次啟用人，退場）；啟用鈕紅色、文字寫
    版本與姓名（「以 王小明 的名義把 v4 設為現役」），姓名空白時停用；已有姓名、理由與勾選關卡，不再包一層紅框，
    後果寫在按鈕正上方。``activate-meta`` 記可不可以啟用，給 ``demo_app._ack_gate`` 與按鈕文字的 clientside 用。
    """
    from health_index.deploy import activation as act
    mid = m["id"]
    key = {"mid": mid, "where": where}
    if m.get("deleted"):
        return html.Div(f"v{m['version']} 已刪除，不能啟用。", className="pg-help")
    if not m.get("pending_activation"):
        if current is not None and current["id"] == mid:
            who = (f"（{m['activated_by']} 於 {_record_time(m.get('activated_at'))} 啟用）" if m.get("activated_by")
                   else "（舊版，建立即啟用）")
            if is_unverified(m):  # P1-M4b 收尾 (2)：與第⑤關、首頁、版本表同一個標示
                return html.Div([html.Span(f"✅ 已啟用為現役：v{m['version']}{UNVERIFIED_TAG}{who}",
                                           className="pg-status pending"),
                                 html.Div(UNVERIFIED_ACTIVE_NOTE, style={"color": "#c2410c", "fontWeight": 500,
                                                                         "fontSize": "13px", "marginTop": "4px"})])
            return html.Div(html.Span(f"✅ 已啟用為現役：v{m['version']}{who}", className="pg-status healthy"))
        return html.Div(f"v{m['version']} 不是待啟用版本。", className="pg-help")
    acc = m.get("acceptance") or {}
    newer = current is not None and int(current["version"]) > int(m["version"])
    parts, allowed, unverified = [], False, False
    if bound:
        parts.append(html.Div("此製程已有工作區使用版本，啟用不會改變首頁；請從「資料管理 → 驗證與使用版本」更換。",
                              style={"color": RED}))
    elif newer:
        parts.append(html.Div(f"較新的 v{current['version']} 已是現役，這個版本不能再啟用。", style={"color": RED}))
    elif policy_error or criteria is None:
        parts.append(notice("判斷規則設定檔無法讀取，不能判斷啟用條件", policy_error or "", "warning"))
    else:
        view = act.describe(acc, criteria)
        allowed = view["allowed"]
        unverified = bool(allowed and view.get("unverified"))
        rule = acceptance_criteria_text(criteria)
        if unverified:  # P1-M4b（使用者裁決 Q-M1 (b)）：只剩可豁免的「偵測力未驗證」→ 勾確認＋理由後啟用為現役（效能未驗證）
            after = (f"目前的 v{current['version']} 保留為歷史版本。" if current is not None else "這條線目前沒有現役版本。")
            parts.append(html.Div([html.Span(f"可以啟用（{act.PERFORMANCE_UNVERIFIED}）", className="pg-status pending",
                                             style={"marginRight": "8px"}),
                                   html.Strong(f"誤報等其他檢查都符合啟用條件（依目前設定：{rule}），但抓不抓得到偏移沒有驗證過：")]))
            parts.append(html.Ul([html.Li([html.Span(b["reason"], style={"color": AMBER}),
                                           html.Span(" → " + b["remedy"], style={"color": GRAY})])
                                  for b in act.waived_blockers(view["blockers"])], style={"fontSize": "13px"}))
            if view["data_limited_note"]:
                parts.append(html.Div(view["data_limited_note"], style={"fontSize": "13px"}))
            parts.append(html.Div(
                f"依專案決定，這一條可以由負責人確認後{ACTIVATE_UNVERIFIED}：勾選下面的確認、填寫啟用人與理由（勾選之前按鈕"
                f"不能按）。這是正式設為現役、沒有期限，只是各處標「{act.PERFORMANCE_UNVERIFIED}」。啟用後，首頁與產線頁"
                f"改用 v{m['version']}，自動監控會用它評分並開待辦；首頁、產線頁與每件待辦都標「"
                f"{act.PERFORMANCE_UNVERIFIED}」，沒有告警不代表沒有偏移。{after}"
                "其他關卡（誤報有證據顯示超標、沒有可判定的時段、未達驗收最少時段數）不豁免。",
                style={"fontSize": "13px", "color": "#c2410c", "fontWeight": 500}))
        elif allowed:
            after = (f"目前的 v{current['version']} 保留為歷史版本。" if current is not None else "這條線目前沒有現役版本。")
            parts.append(html.Div([html.Span("可以啟用", className="pg-status healthy", style={"marginRight": "8px"}),
                                   f"這個待啟用版本符合啟用條件（依目前設定：{rule}）。啟用後，首頁與產線頁"
                                   f"改用 v{m['version']}；{after}"]))
        else:
            parts.append(html.Div([html.Span("不能啟用", className="pg-status alarm", style={"marginRight": "8px"}),
                                   html.Strong("不能啟用為現役（依目前設定判斷），原因：")]))
            # P1-M4b 收尾 (5)：「不能啟用」清單只列真正擋住的原因（＝registry ActivationBlocked 列的）；可豁免的
            # 「偵測力未驗證」另外寫，並講清楚勾「我了解」只能豁免那一條
            parts.append(html.Ul([html.Li([html.Span(b["reason"], style={"color": RED}),
                                           html.Span(" → " + b["remedy"], style={"color": GRAY})])
                                  for b in act.hard_blockers(view["blockers"])], style={"fontSize": "13px"}))
            waived = act.waived_blockers(view["blockers"])
            if waived:
                parts.append(html.Div(
                    [html.Div("另有可豁免的一條（目前仍不能啟用，因為上面的原因還在）：", style={"fontWeight": 500}),
                     *[html.Div([html.Span(b["reason"], style={"color": AMBER}),
                                 html.Span("（可豁免）", style={"color": AMBER})]) for b in waived],
                     html.Div(act.WAIVE_ONLY_NOTE, style={"color": "#c2410c", "fontWeight": 500})],
                    style={"fontSize": "13px", "marginTop": "4px"}))
            if view["data_limited_note"]:
                parts.append(html.Div(view["data_limited_note"], style={"fontSize": "13px"}))
            parts.append(html.Div(f"這個版本已保存（依目前設定：{rule}判斷）" +
                                  ("，可在「版本與驗收紀錄」查看。" if where != "history" else "。"), className="pg-help"))
    lowered = fwer_cap_lowered(acc.get("fwer_rule"), acc.get("policy"))  # 第三步 Q3：不擋，但橘色標示
    if lowered:
        parts.append(html.Div(lowered, style={"color": "#c2410c", "fontWeight": 600, "fontSize": "13px"}))
    skipped = int(((acc.get("groups") or {}).get("outside") or {}).get("unavailable") or 0)
    if skipped:  # 第四步 Q2：無法判讀的時段另計、不進誤報率分母
        parts.append(html.Div(f"段外有 {skipped} 段無法判讀，已另計、不進誤報率分母。",
                              style={"color": "#c2410c", "fontWeight": 600, "fontSize": "13px"}))
    # P1-M4b：勾選框一律跟輸入框、按鈕一起出現（_activate 用 ALL 依序對應）；不是效能未驗證啟用時隱藏、不勾
    ack = dcc.Checklist(id={"type": "activate-ack", **key}, options=[{"label": act.UNVERIFIED_ACK_TEXT, "value": "yes"}],
                        value=[], style={} if unverified else {"display": "none"})
    action = f"把 v{m['version']} " + (ACTIVATE_UNVERIFIED if unverified else "設為現役")
    if allowed:  # G1 §1.3：後果寫在按鈕正上方
        parts.append(html.Div(f"按下後，首頁、產線頁與自動監控改用 v{m['version']}"
                              + (f"，各處標「{act.PERFORMANCE_UNVERIFIED}」" if unverified else "")
                              + (f"；之後要改回 v{current['version']}，到產線頁「模型與版本」分頁按「退回上一個啟用過的版本」"
                                 f"（v{m['version']} 會被標成已刪除）。" if current is not None else "。"),
                              className="pg-danger-consequence"))
    parts.append(html.Div([
        ack,
        dcc.Input(id={"type": "activate-actor", **key}, type="text", value=actor or "", disabled=not allowed,
                  placeholder="啟用人姓名／工號（必填）", style={"width": "200px"}),
        dcc.Input(id={"type": "activate-note", **key}, type="text", disabled=not allowed,
                  placeholder="理由（必填：為什麼在偵測力沒驗證時啟用）" if unverified else "理由（選填）",
                  style={"width": "320px" if unverified else "240px"}),
        dcc.Store(id={"type": "activate-meta", **key}, data={"allowed": allowed, "unverified": unverified,
                                                            "action": action}),
        # P1-M4b 收尾 (6)：效能未驗證時，勾「我了解」之前按鈕停用（demo_app._ack_gate 依勾選與姓名切換）
        danger_button(action, {"type": "activate-model", **key}, actor, disabled=not allowed or unverified)],
        className="pg-actions"))
    return html.Div(parts, className="pg-activation")


def rollback_panel(info, *, actor=None):
    """「退回上一個啟用過的版本」兩步紅框（A7；UI-G1 §1.3：沒有其他關卡 → danger_action）。info 由 demo_app
    ``_rollback_info`` 算好：{pid, from: {id, version}, to: {id, version, n_params, window, unverified}, live, gate,
    newer_pending: [版本號…]}；這裡只組字，不讀登錄。後果與按鈕只用 info 的值：按下去刪的、退到的必須是畫面寫的那兩個
    （callback 不得重新查「最新的上一版」換掉）。"""
    pid, frm, to = info["pid"], info["from"], info["to"]
    n, w = to.get("n_params"), to.get("window")
    how = PERFORMANCE_UNVERIFIED if to.get("unverified") else "一般啟用"
    spec = (f"監控 {n} 個參數、每窗 {w} 筆、{how}" if n is not None and w is not None
            else f"監控參數與每窗資料筆數讀不到、{how}")
    parts = [f"按下後，現役 v{frm['version']} 會被標成已刪除（模型檔與紀錄保留、歷史看得到，但不能再啟用；之後要再用只能"
             f"重建），首頁、產線頁與自動監控改用 v{to['version']}（{spec}）。"]
    if info.get("live"):
        parts.append(f"自動監控下一輪起，之後的新資料用 v{to['version']} 評分，已評過的時段不重算、維持原判。")
    else:
        parts.append(f"自動監控下一輪起用 v{to['version']} 把這份資料整份重新評分，之前評過分的時段維持原待辦。")
    if info.get("gate"):
        parts.append(str(info["gate"]))
    newer = info.get("newer_pending") or []
    if newer:
        parts.append(f"退回後，待啟用的 {'、'.join(f'v{x}' for x in newer)} 比 v{to['version']} 新，可以按啟用"
                     "（仍要通過啟用條件）。")
    parts.append("中間若還啟用過別的版本，要一版一版退。")
    parts.append("被排除的儀表如果還卡著，這條線會馬上又整條變灰。")  # A7 a（規格 §3.17-6）
    action = f"退回 v{to['version']}"
    body = [dcc.Input(id={"type": "rollback-actor", "pid": pid}, type="text", value=actor or "",
                      placeholder="姓名／工號（必填）"),
            dcc.Input(id={"type": "rollback-reason", "pid": pid}, type="text",
                      placeholder="理由（必填，例如：PI310 已修好，值恢復變動）", style={"width": "320px"}),
            dcc.Store(id={"type": "rollback-label", "pid": pid},
                      data={"action": action, "from_id": frm["id"], "to_id": to["id"]}),
            danger_button(action, {"type": "rollback-model", "pid": pid}, actor)]
    return html.Div(danger_action(f"退回上一個啟用過的版本（v{to['version']}）…", "".join(parts), body),
                    id="hist-revert", className="pg-row-menu")


def stuck_build_note(info):
    """建模結果的卡值提醒（A7，設計 §3.5-I；只加字、不擋）：info＝``build_model_for_process`` 回傳 build 的 ``validity``
    ＝{thresholds, n_train, sample_seconds}。正常資料裡停很久（最長停留超過訓練列的一成）的參數、完全沒有變過（不檢查）
    的參數各一句；都沒有 → None。"""
    if not info:
        return None
    cols = (info.get("thresholds") or {}).get("columns") or {}
    n = int(info.get("n_train") or 0)
    every = info.get("sample_seconds")
    long = [(c, t) for c, t in cols.items() if not t.get("not_applicable") and t.get("longest") is not None
            and t["longest"] > 0.1 * n]
    flat = [c for c, t in cols.items() if t.get("not_applicable")]
    if not long and not flat:
        return None
    lines = []
    if long:
        each = "；".join(f"{c} 最長停 {t['longest']} 筆"
                        + (f"（{validity.duration_text(t['longest'] * float(every))}）" if every else "")
                        + f"，卡值門檻是 {t['k']} 筆" for c, t in long)
        lines.append(html.Div(f"這幾個參數在建模用的正常資料裡停很久：{each}。若那段期間其實是儀表卡住，請換一段正常基準段重建。"))
    if flat:
        lines.append(html.Div(f"{'、'.join(flat)} 在建模用的正常資料裡完全沒有變過，不檢查卡值。"))
    return html.Div(lines, className="pg-help")


def version_cells(a):
    """首頁「建議下一步」欄的版本標示。資料管理套用的線（「工作區 rN · 離線回播・效能未驗證」）把後半用橘色
    單獨標出（2026-10 P0-10，第三步 Q2 裁決）：套用不是現役模型，也沒有通過上線驗收。P1-M4b：啟用為現役（效能未驗證）的模型
    （「模型 vN · 效能未驗證」，使用者裁決 Q-M1 (b)）用同一套橘字標示。"""
    label = a.get('version_label') or (f"模型 v{a['version']}" if a.get("version") else "無現役模型")
    if (label.startswith("工作區") or PERFORMANCE_UNVERIFIED in label) and "·" in label:
        head, _, tail = label.partition("·")
        return [html.Small(head.strip()), html.Small(tail.strip(), style={"color": "#c2410c", "fontWeight": 600})]
    return [html.Small(label)]


def monitor_row(state, *, backfill_open=0):
    """首頁頂端「自動監控」列（監控設計 §9.1）：從未執行、正常、執行中（太久）、上次中斷、可能停擺、無法開始；
    資料夾不同另起一行黃字。Q-M2：第一次接手補評的待辦還沒處理完時，附一行摘要提示（不逐件洗版）。"""
    if not state:
        return None
    tone = {"ok": "info", "warning": "warning", "alarm": "alarm", "unknown": "unknown"}.get(state.get("tone"), "unknown")
    title = {"never": "自動監控還沒有執行過", "ok": "自動監控", "running": "自動監控正在執行",
             "long_running": "自動監控執行太久", "interrupted": "自動監控上次中斷", "stalled": "自動監控可能已停擺",
             "failed": "自動監控上一次無法開始"}.get(state.get("state"), "自動監控")
    parts = [notice(title, state.get("text") or "", tone)]
    if state.get("warning"):
        parts.append(notice("自動監控的資料夾和本畫面不同", state["warning"], "warning"))
    if backfill_open:
        parts.append(notice("補評歷史資料", f"自動監控第一次接手時補評了之前沒人看過的資料，還有 {backfill_open} 件"
                            "這樣開出的待辦未關案（卡片標「補評歷史資料」，發現時資料已經過了一段時間）。", "unknown"))
    return html.Div(parts, className="pg-monitor-row")


def epoch_threshold_note(body):
    """這條線最近一次因停機門檻改變而重新評分時，時間線上要寫明（lifecycle §6.3.1-4）：「此前的待辦依當時門檻判定，
    本圖依目前門檻重算」。沒有監控紀錄、或最近一次換 epoch 不是改門檻 → None。"""
    epoch = (body or {}).get("epoch") or {}
    if not any(ch.get("item") == "stop_gap_minutes" for ch in epoch.get("changes") or []):
        return None
    if (body or {}).get("mode") == "stream":  # P1-M6：即時評分不重算已評的段，每段依當時的門檻（圖上有標註）
        return f"{epoch.get('note') or '本線停機門檻已改變'}。圖上每一段依當時的門檻評分（改門檻處有標註）。"
    return f"{epoch.get('note') or '本線停機門檻已改變'}。此前的待辦依當時門檻判定，本圖依目前門檻重算。"


def monitor_line_notes(body):
    """首頁每條線燈號旁的小字（§9.1、B 原稿 §7.2）：本輪失敗（紅）、被無法判讀打斷（橘）、換模型／改門檻（藍）、
    其他提醒（橘）。沒有監控紀錄 → 空。"""
    if not body:
        return []
    out = []
    last = body.get("last") or {}
    if last and not last.get("ok", True):
        out.append(html.Small(f"自動監控：{last.get('message')}", style={"color": RED, "display": "block"}))
    source = body.get("source") or {}
    if source:  # P1-M5（§9.1、§9.5）：收資料與評分分開寫；只收資料的線要讓人看出「沒有在評分」
        if source.get("ok"):
            from health_index.deploy.ingest import collect_text
            got = collect_text(source.get("new_rows") or 0, source.get("pending"))
            out.append(html.Small(f"收資料：已收到 {shown_time(source.get('watermark')) or '（尚無資料）'}（上次 "
                                  f"{shown_time(source.get('at')) or ''}，{got}）", style={"color": GRAY, "display": "block"}))
        scoring = body.get("scoring") or {}
        if scoring.get("text"):
            out.append(html.Small("評分：" + scoring["text"],
                                  style={"color": GRAY if scoring.get("state") == "no_active_model" else BLUE,
                                         "display": "block", "fontWeight": 600 if scoring.get("state") == "no_active_model"
                                         else 400}))
        for text in source.get("notices") or []:
            out.append(html.Small(text, style={"color": AMBER, "display": "block"}))
    if body.get("deferred"):
        out.append(html.Small(body["deferred"].get("message"), style={"color": AMBER, "display": "block"}))
    n = int(body.get("interrupted_alarms") or 0)
    if n:
        out.append(html.Small(f"有 {n} 段超標被無法判讀的時段打斷，連續計數歸零，可能其實持續存在（請查看儀表資料）。",
                              style={"color": AMBER, "display": "block"}))
    note = (body.get("epoch") or {}).get("note")
    if note:
        out.append(html.Small(note, style={"color": BLUE, "display": "block"}))
    for text in body.get("notices") or []:
        out.append(html.Small(text, style={"color": AMBER, "display": "block"}))
    return out


def reentry_watch_note(a):
    """首頁燈號旁的「換線回來觀察中」灰色小字（2026-10 P1-6 C1；設計 §5.2）。文字由 deploy 層 ``reentry.watch_text``
    產生（畫面不自己組）；算不出來時只寫「暫時無法計算」，燈號照常。沒有提示 → None。"""
    w = a.get("reentry_watch")
    if w and w.get("text"):
        return html.Small(w["text"], style={"color": GRAY, "display": "block"})
    if a.get("reentry_watch_error"):
        return html.Small("（換線回來觀察提示暫時無法計算）", style={"color": GRAY, "display": "block"})
    return None


# 畫面流程定稿 G3（§4.1）：首頁、產線卡、「下一條需要確認」共用的排序
_PRIORITY_SEVERITY = {"critical": 0, "warning": 1, "info": 2}
PRIORITY_NOTE = ("排序：需要確認 → 無法判斷 → 待確認 → 有未結待辦 → 待建模 → 其餘；"
                 "同類先看沒人接的，再看嚴重度與件數")


def line_priority(a):
    """一條線在首頁的排序鍵（小的在前；畫面流程定稿 G3 §4.1，首頁、產線卡、「下一條需要確認」共用）。

    分組：需要確認（紅燈）→ 無法判斷／過期（含未知狀態）→ 待確認（最後一段單次超標）→ 綠燈但有未結待辦 → 待建模／
    待啟用 → 綠燈且沒有未結待辦。同組內：待辦數讀不到（``active_incidents is None``）排最前（不知道，不當成 0）→
    有待認領（沒人接）的在只有處理中的前面 → 未結待辦最高嚴重度 → 未結件數多的 → 健康度低的（沒有分數的排在有分數
    之後）→ 名稱 → 代號。綠燈而待辦數讀不到的線歸「有未結待辦」組（可能有，不藏到最後）。"""
    status, n = a.get("status"), a.get("active_incidents")
    unknown = n is None
    if status == "alarm":
        group = 0
    elif status == "placeholder":
        group = 4
    elif status == "healthy":
        group = 2 if a.get("pending") else (3 if unknown or n else 5)
    else:  # data_unavailable、stale 與其他未知狀態：監控失效、不知道好壞
        group = 1
    health = a.get("health")
    return (group, 0 if unknown else 1, 0 if (a.get("active_open") or 0) > 0 else 1,
            _PRIORITY_SEVERITY.get(a.get("active_severity"), 3), -(n or 0),
            (0, float(health)) if health is not None else (1, 0.0),
            str(a.get("display_name") or ""), str(a.get("process_id") or ""))


def incident_notes(a):
    """首頁每列「處理事件」旁的小字（G3 §4.1）：看得出這條線為什麼排在前面；讀不到就照實寫。"""
    if a.get("active_incidents") is None:
        return [html.Small("待辦數讀不到", style={"color": AMBER})]
    if not a.get("active_incidents"):
        return []
    out = []
    if a.get("active_severity"):
        out.append(html.Small(f"最高嚴重度：{SEVERITY_ZH.get(a['active_severity'], a['active_severity'])}"))
    if a.get("active_open"):
        out.append(html.Small(f"{a['active_open']} 件沒人接", style={"color": AMBER}))
    return out


# 首頁「狀態」欄與產線頁分頁列共用的燈號文字（L2 從 overview 的區域變數提出來，內容一字不改）
STATUS_LABELS = {"alarm": "需要確認", "healthy": "未觸發告警", "placeholder": "待建模", "data_unavailable": "無法判斷",
                 "stale": "過期（自動監控未更新）"}


def overview(data, search="", status="all", *, summary=True):
    all_assets = data["assets"]
    head = storage_notices(data.get("storage")) + ([status_summary(data)] if summary else [])
    row = monitor_row(data.get("monitor"), backfill_open=data.get("backfill_open") or 0)
    if row is not None:
        head.append(row)
    if data.get("policy_error"):  # 判斷規則設定檔損壞：明講，相關的線不評分（不改用預設值）
        head.append(notice("判斷規則設定檔無法讀取", data["policy_error"], "warning"))
    if data.get("faults_error"):  # A8（b1）：儀表例外紀錄損壞——不能假裝沒有例外，自動監控不評分、表單停用
        head.append(notice(FAULTS_TITLE, faults_text(data["faults_error"]), "warning"))
    if not all_assets and storage_blocked(data):  # 資料不見或損壞：不顯示空狀態與新增引導（P0-3）
        return html.Div(head)
    if not all_assets:
        return html.Div(head + [html.Div([html.H3("還沒有可監看的製程"),
            html.P("先到監控設定新增一條製程，建立正常基準。完成後，這裡會顯示該製程的狀態與待辦。"),
            button("前往監控設定", {"type": "ui-config", "pid": "", "source": "empty"}, primary=True)], className="pg-empty")])
    search = (search or "").strip().lower()
    assets = [a for a in all_assets if (not search or search in (a["display_name"] + a["dataset"] + dataset_title(a["dataset"])
                                                                 + (a.get("area") or "")).lower())
              and (status == "all" or a["status"] == status or status == "attention" and
                   (a["status"] != "healthy" or a.get("active_incidents", 0)))]
    assets.sort(key=line_priority)  # G3 §4.1：與產線卡、「下一條需要確認」同一個排序鍵
    rows = []
    # P1-M6（C2）：stale＝即時線的自動監控超過停擺門檻沒有更新（灰色「過期」，不顯示最後一次的綠燈）
    labels = STATUS_LABELS
    next_steps = {"alarm": "查看異常時間與偏移參數", "healthy": "追蹤趨勢與待結事件", "placeholder": "建立並驗收監控基準",
                  "data_unavailable": "先查資料來源與模型載入紀錄", "stale": "確認自動監控是否在執行（見上方自動監控列）"}
    from health_index.deploy import monitor as _monitor
    for a in assets:
        pid, state = a["process_id"], a["status"]
        pv = a.get("pending_version") if state == "placeholder" else None  # 3c：沒有現役、只有待啟用版本
        outage = a.get("data_outage")  # GAP-R1.1.2.3：即時線資料停送中（停送前的燈號不沿用）
        if state in ("alarm", "healthy"):
            primary = button("查看製程與異常" if state == "alarm" else "查看製程", {"type": "ui-line", "pid": pid}, primary=True)
        elif pv:
            primary = button("查看版本與驗收紀錄", {"type": "ui-history", "pid": pid, "source": "home"}, primary=True)
        elif state == "placeholder":
            primary = button("完成監控設定", {"type": "ui-config", "pid": pid, "source": "home"}, primary=True)
        elif a.get("stop_gap_conflict"):  # P1-0 收尾複驗：要做的事是改這條線的門檻，主按鈕就是它，不再推去查資料
            primary = stop_gap_button(pid, "home", primary=True)
        elif state == "stale" or outage or a.get("data_quality"):
            # P1-M6：看產線頁最後的分數與收資料狀態；停送：產線頁最上面就寫停送原因；A7：卡值、資料來源凍結 → 產線頁
            # 「儀表問題紀錄」（不是監控設定：要找的是儀電或資料來源，不是模型）
            primary = button("查看製程", {"type": "ui-line", "pid": pid}, primary=True)
        else:
            primary = button("檢查資料與模型", {"type": "ui-config", "pid": pid, "source": "home"}, primary=True)
        actions = [primary]
        if a.get("stop_gap_conflict") and state != "data_unavailable":  # P1-0：從「無法評分」一步到這條線的停機門檻設定處
            actions.append(stop_gap_button(pid, "home"))
        if a.get("active_incidents"):
            actions.append(button(f"處理事件 ({a['active_incidents']})", {"type": "ui-events", "pid": pid, "source": "home"}))
        actions.extend(incident_notes(a))  # G3：最高嚴重度、幾件沒人接；讀不到寫「待辦數讀不到」
        if state not in ("alarm", "healthy") and primary.id != {"type": "ui-line", "pid": pid} and (
                str(a.get("dataset") or "").startswith("ws-") or (a.get("monitor_line") or {}).get("source")):
            # P1-M5：還沒有現役模型的自家資料線也要能到產線頁綁資料來源、看收資料的情形（§9.5）
            # GAP-R1.1.2.3-a：主按鈕已到產線頁（過期、停送）就不再放——同一個 id 兩顆，Dash 只追蹤一顆，主按鈕按了沒反應
            actions.append(button("資料來源", {"type": "ui-line", "pid": pid}))
        conflict = state == "data_unavailable" and a.get("stop_gap_conflict")  # P1-0 收尾：不說成資料源問題
        status_cell = html.Span(f"○ 待啟用（v{pv['version']}）" if pv else
                                STOP_GAP_STATUS if conflict else labels.get(state, "未知"),
                                className=f"pg-status {state}")
        if a.get("pending"):  # 最後一段只超標一次：還不算告警，但不能只顯示綠色（使用者裁決 2）
            status_cell = html.Div([status_cell, html.Small("待確認：最後一段單次超標")])
        if outage and outage.get("before") == "alarm":  # 告警中的線斷線：不能被灰色蓋過（不是沿用上一筆結果當目前狀態）
            status_cell = html.Div([status_cell, html.Small("停送前：持續告警", style={"color": RED})])
        watch = None if outage else reentry_watch_note(a)  # 「換線回來觀察中」在說明燈號；停送中沒有燈號
        if watch is not None:  # P1-6 C1：剛換線回來，燈號可能仍是換線前的結果
            status_cell = html.Div([status_cell, watch])
        cells = [html.Div([html.Strong(a["display_name"]),
                           html.Small(f"{a.get('area') or '未分區'} · {dataset_title(a['dataset'])}")]),
                 status_cell,
                 hi3(a["health"]) if a.get("health") is not None else "尚無有效分數",
                 html.Div([_pending_next_step(pv) if pv else STOP_GAP_NEXT_STEP if conflict
                           else _monitor.outage_text(outage, kind="next_step") if outage
                           else validity.quality_text(a["data_quality"], kind="next_step") if a.get("data_quality")
                           else next_steps.get(state, "確認資料"), *version_cells(a),
                           html.Small(f"資料末窗 {shown_time(a.get('evidence_time')) or '未提供時間戳'}")
                           if a.get('workspace_revision') is not None or a.get('evidence_time') else None,
                           html.Small(a['workspace_error']) if a.get('workspace_error') else None,
                           html.Small(_monitor.outage_text(outage, kind="reason", fmt=shown_time)) if outage else
                           html.Small(validity.quality_text(a["data_quality"], kind="reason", fmt=shown_time))
                           if a.get("data_quality") else
                           html.Small(a['unavailable_reason']) if a.get('unavailable_reason') else None,
                           html.Small(f"停機門檻 {stop_gap_label(a['stop_gap_minutes'], 'line')}")
                           if a.get("stop_gap_source") == "line" else None, *monitor_line_notes(a.get("monitor_line"))]),
                 html.Div(actions, className="pg-actions")]
        rows.append(html.Tr([html.Td(c, **{"data-label": label}) for c, label in zip(cells,
                            ["產線／製程", "狀態", "健康度", "建議下一步", "動作"])]))
    body = html.Table([html.Thead(html.Tr([html.Th(s) for s in ["產線／製程", "狀態", "健康度", "建議下一步", "動作"]])),
                       html.Tbody(rows)], className="pg-asset-table") if rows else notice("沒有符合條件的製程", "清除搜尋或切回「全部製程」。")
    return html.Div(head + [html.Div([html.H3("製程狀態"), html.Small(f"{PRIORITY_NOTE} · 健康度越接近 1 越健康")], className="pg-section-head"),
                     alarm_rule_note(home=True, stop_gap_minutes=data.get("stop_gap_minutes"),
                                     n_line=data.get("n_line_stop_gap") or 0),
                     html.Div(body, className="pg-table-wrap")])


def settings_list(items, search="", selected=None, *, actor=None, open_counts=None):
    """Registry management owns its action IDs; monitoring only links here.

    G1 §1.3：「移除此製程」是危險動作——先按「移除…」展開紅框（後果、姓名必填且已帶入目前使用者 actor、理由選填），紅色
    最終鈕寫明以誰的名義移除哪條線。open_counts＝{產線代號: 未結待辦件數}；None＝讀不到（後果照實寫讀不到件數）。"""
    search = (search or "").strip().lower()
    rows, removed = [], []
    for p, model in items:
        if selected and p["id"] != selected:
            continue
        if search and search not in (p["display_name"] + p["dataset"] + dataset_title(p["dataset"])
                                     + (p.get("area") or "")).lower():
            continue
        pid = p["id"]
        if p.get("deleted"):
            removed.append(html.Div([html.Strong(p["display_name"]),
                # G3 §4.2：建模沒有完成、系統收回的線直接寫原因（不另列一行）
                html.Small(p["removed_reason"], style={"color": GRAY}) if p.get("removed_reason") else None,
                button("查看紀錄與還原", {"type": "hist-cta", "pid": pid})], className="pg-removed-row"))
            continue
        version = f"目前使用 v{model['version']}" if model else "待建立基準"
        acceptance = (model or {}).get("acceptance") or {}
        state = "驗收有不足項目，請查看版本紀錄" if model and not acceptance.get("passed") else "可回播歷史資料" if model else "完成建模後才會有監控分數"
        if is_unverified(model):  # P1-M4b：啟用為現役（效能未驗證）（Q-M1 (b)）
            version += UNVERIFIED_TAG
            state = f"{PERFORMANCE_UNVERIFIED}：抓不抓得到偏移沒有驗證過，請查看版本紀錄"
        pv = p.get("pending_version")  # 2026-10 第三步 3c：另有待啟用版本
        pending_note = None
        if pv:
            why = (pending_reason(pv) if pv.get("first_reason") else
                   UNVERIFIED_PENDING_TEXT if pv.get("allowed") and pv.get("unverified") else
                   "可啟用，請到版本與驗收紀錄啟用" if pv.get("allowed") else "能否啟用：判斷規則設定讀不到")
            if model:
                pending_note = f"另有待啟用 v{pv['version']}（{why}）"
            else:
                version, state = f"待啟用 v{pv['version']}", why
        actions = [button("重建基準" if model else "建立監控基準", {"type": "build-cta", "pid": pid}, primary=True),
                   button("版本與驗收紀錄", {"type": "hist-cta", "pid": pid}),
                   _remove_box(p, actor, open_counts)]
        binding = p.get('workspace_binding')
        if binding:
            version = binding['version_label']
            state = '固定回播結果 · 現場效能待驗證' if not binding.get('workspace_error') else binding['workspace_error']
            actions[0] = button('驗證／更換／回退', {'type': 'ui-validation', 'pid': pid}, primary=True)
        else:
            actions.insert(1, button('換資料／驗證版本', {'type': 'ui-validation', 'pid': pid}))
        gap = p.get("stop_gap")  # P1-0：這條線用的停機門檻（設定檔讀不到時不顯示，判斷規則區塊已明講）
        gap_note = (html.Small([f"停機門檻 {stop_gap_label(gap['value'], gap['source'])} ",
                                html.Button("改", id={"type": "ui-config", "pid": pid, "source": stop_gap_button_source("list")}, n_clicks=0,
                                            className="pg-button", style={"fontSize": "12px", "padding": "1px 8px"})])
                    if gap else None)
        rows.append(html.Tr([html.Td([html.Strong(p["display_name"]),
                                      html.Small(f"{p.get('area') or '未分區'} · {dataset_title(p['dataset'])}")]),
                            html.Td([html.Strong(version), html.Small(state),
                                     html.Small(pending_note, style={"color": AMBER}) if pending_note else None,
                                     gap_note]),
                            html.Td(html.Div(actions, className="pg-actions"))]))
    active = html.Div(html.Table([html.Thead(html.Tr([html.Th("監控對象"), html.Th("基準狀態"), html.Th("設定與維護")])),
                     html.Tbody(rows)], className="pg-asset-table pg-settings-table"), className="pg-table-wrap") if rows else (
        notice("沒有符合條件的使用中製程", "可清除篩選，或按「新增監控製程」開始設定。"))
    return html.Div([active, html.Details([html.Summary(f"已移除的製程 ({len(removed)}) · 查看紀錄可還原"),
        *removed], open=bool(selected), className="pg-optional-tools") if removed else html.Div()])


def _remove_box(p, actor, open_counts):
    """移除產線的兩步紅框（G1 §1.3）。後果照 ``AssetStore.soft_delete_process``：從首頁隱藏、未結待辦關案（原因：產線
    移除）；還原產線不會把這些待辦重開（``restore_process`` 只改回未刪除）。"""
    pid = p["id"]
    n = (open_counts or {}).get(pid, 0) if open_counts is not None else None
    todo = (f"未結的 {n} 件待辦會被關閉（關案原因：產線移除）" if n is not None else
            "未結的待辦會被關閉（關案原因：產線移除；目前讀不到件數，請先到告警待辦確認）")
    consequence = (f"「{p['display_name']}」會從首頁隱藏，{todo}，之後還原產線這些待辦不會自動重開。"
                   "請先確認處置紀錄。")
    return html.Div(danger_action("移除…", consequence, [
        dcc.Input(id={"type": "del-proc-actor", "pid": pid}, type="text", value=actor or "",
                  placeholder="姓名／工號（必填）"),
        dcc.Input(id={"type": "del-proc-reason", "pid": pid}, type="text", placeholder="理由（選填）"),
        dcc.Store(id={"type": "del-proc-label", "pid": pid}, data={"name": p["display_name"]}),
        danger_button(f"移除「{p['display_name']}」", {"type": "del-proc", "pid": pid}, actor),
        html.Div(id={"type": "del-proc-feedback", "pid": pid}, role="status")]), className="pg-row-menu")


def unverified_task_label(item):
    """待辦的「效能未驗證」標示（P1-M4b；卡片、產線頁告警紀錄共用）：開案前綴含「效能未驗證」→ 前綴本身；開案時不是、
    之後併入了效能未驗證模型的證據（證據帶 ``activation.EVIDENCE_FLAG``）→「含效能未驗證模型的證據」；其餘 None。
    （收尾 (4)：前綴只在開案時寫，併案不改前綴，只看前綴會漏標。）"""
    prefix = item.get("title_prefix") or ""
    if PERFORMANCE_UNVERIFIED in prefix:
        return prefix
    if any(ev.get(EVIDENCE_FLAG) for ev in item.get("evidence") or []):
        return EVIDENCE_UNVERIFIED
    return None


def unverified_task_note(item):
    """待辦卡片的「效能未驗證」橘字（P1-M4b，使用者裁決 Q-M1 (b)）：開這件待辦的模型抓偏移的能力沒有驗證過——啟用為
    現役（效能未驗證）的模型（前綴「效能未驗證」）與資料管理套用的版本（「離線回播・效能未驗證」）同一句話；開案後才併入
    效能未驗證模型證據的待辦另一句話（收尾 (4)）；其餘回 None。"""
    label = unverified_task_label(item)
    if label is None:
        return None
    style = {"color": "#c2410c", "fontWeight": 600, "fontSize": "13px"}
    if label == EVIDENCE_UNVERIFIED:
        return html.P(f"{label}：這件待辦併入了{PERFORMANCE_UNVERIFIED}的模型判出的異常（那個模型抓不抓得到偏移沒有驗證過），"
                      "請對照現場紀錄判斷是否真的有偏移。", style=style)
    return html.P(f"{label}：開這件待辦的模型抓不抓得到偏移沒有驗證過，請對照現場紀錄判斷是否真的有偏移。", style=style)


def episode_notes(item):
    """待辦卡片的異常期間說明（P1-2，監控設計 §7.2-5、§7.3、§9.4）；舊紀錄沒有這些欄位時回空清單。

    - 偏高偏低（direction）的白話；
    - 異常期間（資料時間）；訊號已解除但未關案 →「異常已解除，請確認後結案」（不自動關案）；
    - 已關案、且**關案之後**的資料仍有超標（after_close.count > 0）→ 紅框提醒考慮重開（重看同一段歷史不會出現）。"""
    out = []
    if item.get("backfill"):  # 使用者裁決 Q-M2：第一次接手補評的舊資料照開，每件標示
        late = item.get("late_detection_s")
        out.append(html.P("補評歷史資料：這件是自動監控第一次接手這條線、補評之前沒人看過的資料時發現的"
                          + (f"（發現時資料已經過了 {_duration_text(late)}）" if late else "") + "，不是剛發生的。",
                          className="pg-help", style={"color": AMBER}))
    if isinstance(item.get("reentry"), dict):  # P1-6 B（設計 §5.3、§8.3）：開案時寫入的換線回來加註；中文由 deploy 層產生
        from health_index.deploy import reentry as _re
        try:
            note_text = _re.episode_note_text(item["reentry"])
        except Exception:  # noqa: BLE001 —— 加註只是附加資訊；欄位不全不得讓整個待辦清單壞掉（D-10）
            note_text = None
        out.append(html.P(note_text, className="pg-help") if note_text
                   else html.P(REENTRY_NOTE_ERROR, className="pg-help", style={"color": GRAY}))
    for ev in reversed(item.get("evidence") or []):  # D4（stopgap §8.1-4）：依報告當時的門檻，與這條線目前的設定不同
        if ev.get("source_mode") == "workspace":
            a, b = ev.get("report_stop_gap_minutes"), ev.get("line_stop_gap_minutes")
            if a is not None and b is not None and float(a) != float(b):
                out.append(html.P(f"此待辦依驗證報告（停機門檻 {float(a):g} 分鐘）；這條線目前設定 {float(b):g} 分鐘。"
                                  "要用目前設定，請到資料管理重新驗證。", className="pg-help", style={"color": AMBER}))
            break
    text = direction_line(item.get("direction"), incident_unit(item))  # L3：有原單位數字時附單位
    if text:
        out.append(html.P(f"偏高偏低：{text}", className="pg-help"))
    ep = item.get("episode") or {}
    if ep.get("start_ts"):
        until = incident_time(item, ep.get("last_seen_ts")) or "未記錄"
        span = f"異常期間（資料時間）：{incident_time(item, ep['start_ts'])} 起，最後一次超標 {until}"
        if ep.get("end_reason") == "segment_end":
            span += "；之後換產品或停機，這段資料到此為止（不代表已解除）"
        out.append(html.P(span, className="pg-help"))
    if item.get("status") != "closed" and item.get("signal") == "cleared":
        out.append(html.P(f"異常已解除（資料時間 {incident_time(item, ep.get('cleared_ts')) or '未記錄'}），請確認後結案。",
                          className="pg-help", style={"color": AMBER}))
    after = item.get("after_close") or {}
    if item.get("status") == "closed" and int(after.get("count") or 0) > 0:
        last = incident_time(item, after.get("last_ts"))
        out.append(html.Div(
            f"這件已於 {shown_time(item.get('closed_at')) or '未記錄'} 由 {closed_by_text(item)} 關案，但關案之後的資料仍有 "
            f"{after['count']} 段異常" + (f"（最後 {last}）" if last else "") + "。若問題沒有解決，請填理由後按「重開此待辦」。",
            className="pg-notice warning", role="status", style={"border": f"2px solid {RED}"}))
    return out


def event_list(overview, names, status="active", product=None, query=""):
    items = ordered_incidents(overview["incidents"], status)
    query = (query or "").strip().lower()
    items = [i for i in items if (not product or i["product"] == product) and (not query or query in
             (i["id"] + names.get(i["product"], i["product"]) + i.get("top_cause", "")).lower())]
    cards = []
    for item in items:
        iid, state = item["id"], item["status"]
        actions = [button("查看異常證據", {"type": "ui-evidence", "id": iid})]
        if state == "open":
            actions.append(button("認領此事件", {"type": "ack-inc", "id": iid}, primary=True))
        elif state == "ack":  # G2 V7：交班換人（store 已支援 ack→ack 換人並留歷程；沿用同一個認領 callback）
            actions.append(button("改由我負責", {"type": "ack-inc", "id": iid}))
        if state in ("open", "ack"):
            actions += [dcc.Input(id={"type": "note-inc", "id": iid}, placeholder="本案確認結果與採取的動作",
                                  type="text", persistence=True, persistence_type="session", style={"width": "280px"}),
                        dcc.Dropdown(id={"type": "reason-inc", "id": iid}, clearable=False, value="real",
                                     options=[{"label": "完成處置", "value": "real"}, {"label": "確認誤報", "value": "false_alarm"},
                                              {"label": "已知情境，註記忽略", "value": "ignore"}], style={"width": "180px"}),
                        button("記錄並關案", {"type": "close-inc", "id": iid}, primary=state == "ack")]
        else:  # P1-3：關錯了可以重開（必填姓名與理由）
            actions += [dcc.Input(id={"type": "reopen-reason", "id": iid}, placeholder="重開理由（例如：關案之後又出現異常）",
                                  type="text", style={"width": "280px"}),
                        button("重開此待辦", {"type": "reopen-inc", "id": iid})]
        who = f"負責人：{item.get('ack_by') or '尚未認領'}" if state != "open" else (
            f"負責人：尚未認領（前次認領：{item['ack_by']}）" if item.get("ack_by") else "負責人：尚未認領")
        closer = f"　·　關案人：{closed_by_text(item)}" if state == "closed" else ""
        reopened = f"　·　已重開 {item['reopen_count']} 次" if item.get("reopen_count") else ""
        hist = history_lines(item, when=shown_time, data_when=lambda v, it=item: incident_time(it, v))
        history = (html.Details([html.Summary(f"處理歷程（{len(hist)} 筆）"), html.Ul([html.Li(x) for x in hist])],
                                className="pg-help") if hist else
                   html.P("處理歷程：這是本版之前開立的舊紀錄，沒有逐筆歷程；以上欄位為當時的紀錄。", className="pg-help"))
        cards.append(html.Article([
            dcc.Store(id={"type": "rev-inc", "id": iid}, data=int(item.get("status_rev", 0) or 0)),  # 畫面看到的版本
            html.Div([html.Div([html.Strong(names.get(item["product"], item["product"])),
                                 html.Small(f"　{iid} · {'品質量測偏移' if item.get('kind') == 'quality' else '製程參數異常'}"
                                            + (f" · {item['title_prefix']}" if item.get("title_prefix") else "")
                                            + (f" · {EVIDENCE_UNVERIFIED}"  # 收尾 (4)：開案後才併入的證據
                                               if unverified_task_label(item) == EVIDENCE_UNVERIFIED else "")
                                            + (" · 補評歷史資料" if item.get("backfill") else ""))]),
                      html.Span({"open": "待認領", "ack": "處理中", "closed": "已關案"}[state],
                                className="pg-status pending" if state != "closed" else "pg-status")], className="pg-event-head"),
            html.H4(item.get("top_cause") or "待確認偏移參數", style={"marginTop": "12px"}),
            unverified_task_note(item),
            *episode_notes(item),
            html.Div(f"嚴重度：{SEVERITY_ZH.get(item['severity'], item['severity'])}"
                     f"　·　{who}{closer}{reopened}　·　資料時間：{incident_time(item, item['detected_at']) or item['detected_at']}"
                     f"　·　開案：{shown_time(item.get('opened_at')) or '未記錄'}", className="pg-event-meta"),
            html.P("下一步：對照異常時間的製程參數、量測與操作紀錄，確認後留下處置結果。" if state != "closed"
                   else f"處置紀錄：{item.get('close_note') or '未記錄'}", className="pg-help"),
            html.Div(actions, className="pg-actions"),
            history,
        ], className=f"pg-event {item['severity']}", id=f"evt-card-{iid}"))  # L3：證據面板的「回到卡片」捲到這裡
    head = notice("按優先序處理待辦", f"目前符合條件 {len(items)} 件。先填姓名／工號，再認領；關案必須附處置紀錄；"
                  "已關案的若問題沒有解決，可填理由後按「重開此待辦」。")
    if not cards:
        cards = [notice("目前沒有符合條件的事件", "可切換篩選查看歷史。持續告警待辦由自動監控開立（沒人開網頁也會開）；"
                        "自動監控有沒有在跑，請看「製程監控」頂端的「自動監控」列。", "unknown")]
    return html.Div([head, *cards])
