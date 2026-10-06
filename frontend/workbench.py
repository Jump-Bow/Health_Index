"""Task-oriented presentation helpers; detector decisions stay in health_index."""
from dash import dcc, html, Output
from health_index.deploy.events import IncidentStore

BLUE = "#2457a7"
RED = "#b42332"
GREEN = "#23734d"
AMBER = "#946200"
GRAY = "#637080"
NAV = [("nav-home", "home", "日常工作", "製程監控"),
       ("nav-events", "events", "日常工作", "告警待辦"),
       ("nav-settings", "settings", "工程工具", "監控設定"),
       ("nav-data", "data", "工程工具", "資料管理"),
       ("nav-analysis", "analysis", "工程工具", "歷史分析")]
PARENTS = {"fleet": "home", "results": "home", "wizard": "settings", "history": "settings",
           "batchwiz": "analysis", "batchquick": "analysis", "segview": "analysis"}
TITLES = {"home": ("製程監控", "日常工作 / 狀態與下一步"),
          "events": ("告警待辦", "日常工作 / 查看證據、認領、留下處置紀錄"),
          "settings": ("監控設定", "工程工具 / 製程名冊與連續監控基準"),
          "analysis": ("歷史分析", "工程工具 / 離線分析與已保存的報告"),
          "data": ("資料管理", "加入資料、檢查或建立候選，再驗證並選擇首頁使用的版本。"),
          "fleet": ("製程監控 / 製程明細", "趨勢、待辦與模型資訊，都屬於下方選定的製程。"),
          "batchwiz": ("歷史分析 / 訓練批次品質模型", "逐步設定：自行挑選基準批次、調整特徵，再驗證品質預測。"),
          'batchquick': ('歷史分析 / 訓練批次品質模型', '簡易設定：先選資料、確認合格基準，再建立模型與驗證。'),
          "wizard": ("監控設定 / 建立連續監控基準", "完成後登錄此製程的模型版本，供製程監控與歷史回播使用。"),
          "results": ("製程監控 / 異常證據", "先核對資料時間，再點選時間窗查看參數與品質量測。"),
          "history": ("監控設定 / 模型版本紀錄", "追溯目前版本、驗收結果及歷史變更。"),
          "segview": ("歷史分析 / 時段差異比較", "比較參數曲線與統計差異；不建立監控模型或告警。")}


def button(label, id, *, primary=False):
    return html.Button(label, id=id, n_clicks=0, className="pg-button primary" if primary else "pg-button")


def notice(title, text, tone="info"):
    return html.Div([html.Strong(title), html.Div(text)], className=f"pg-notice {tone}", role="status")


def channel_status(result):
    if not result or "unavailable" in result or result.get("alarm") is None or result.get("n_measured") == 0:
        return "資料不足", "unknown", "補足有效量測後重新判讀"
    if result["alarm"]:
        return "需確認", "alarm", "查看偏移證據並確認量測與製程紀錄"
    return "未觸發", "healthy", "目前可判讀範圍內未觸發告警"


BUSY_OPERATIONS = ("build", "replay", "window", "event", "load", "cut", "dqi", "fit", "score", 'quick', 'save_batch', 'data_check', 'candidate_fit', 'candidate_compare', 'validation', 'version_preview', 'version_change')
COMPOSITE_CONTROLS = ("bw-dataset", "bw-trim", "bw-stable", "bw-qualified", "bw-inspect", "golden-range", "hi-thr", "bw-quality-param", "bw-review-batch", 'bq-source', 'bq-machine', 'bq-param', 'batch-history')


def busy_controls(operation):
    """Freeze interaction while a request owns the current configuration."""
    # Separate owners prevent a short callback from unlocking an unfinished long one.
    return [(Output(f"ui-busy-{operation}", "data"), True, False)]


def window_guidance(detail):
    ss = detail.get("soft_sensor") or {}
    if ss.get("y_flagged"):
        return "品質量測需要確認", "alarm", "核對實際量測、預測差異與當時操作紀錄，並前往告警待辦。"
    if detail.get("alarm"):
        return "製程參數需要確認", "alarm", "核對偏移參數、資料有效性與當時操作紀錄，並前往告警待辦。"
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


def ordered_incidents(items, status="active"):
    selected = [i for i in items if (status == "all" or i["status"] == status
                or status == "active" and i["status"] in ("open", "ack"))]
    return sorted(selected, key=lambda i: (i["status"] == "closed",
                  {"critical": 0, "warning": 1, "info": 2}.get(i.get("severity"), 3),
                  i["status"] != "open", i.get("detected_at", "")))


def act_on_incident(path, incident_id, action, actor, *, note="", reason="real"):
    actor = (actor or "").strip()
    if not actor:
        raise ValueError("請先填寫姓名／工號，再認領或關閉事件。")
    store = IncidentStore(path)
    if action == "ack":
        return store.ack(incident_id, by=actor)
    if action != "close":
        raise ValueError("未知的事件動作")
    if not (note or "").strip():
        raise ValueError("請填寫本案處置紀錄，說明確認結果與採取的動作。")
    return store.close(incident_id, by=actor, note=note.strip(), reason=reason)


def legacy_next(step, bundle, features):
    if step == 1 and len(features or []) < 2:
        return step, "請至少選擇兩個監控參數。"
    if step >= 4 and not (bundle or {}).get("bundle_path"):
        return 4, "請先按「建立模型」，完成驗收後才能查看結果。"
    return min(5, step + 1), ""


def shell(old_layout):
    screens = [c for c in old_layout.children if str(getattr(c, "id", "")).startswith("scr-")]
    stores = [c for c in old_layout.children if getattr(c, "id", None) and c not in screens]
    return html.Div(stores + [dcc.Store(id=f"ui-busy-{op}", data=False) for op in BUSY_OPERATIONS] + [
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
                html.Div([html.Strong("歷史資料／模擬模式"), html.Small("尚未連接現場資料。\n畫面刷新不代表持續採集。")],
                         className="pg-mode")], className="pg-sidebar-bottom"),
        ], className="pg-sidebar"),
        html.Main([
            html.Header([html.Div(id="pg-page-title"),
                         html.Span("歷史資料／模擬", className="pg-mode-tag")], className="pg-topbar"),
            html.Div(id="pg-page-subtitle", className="pg-page-subtitle"),
            *screens,
            html.Footer("ProcessGuard · 虛擬量測提供判讀證據，處置由工程師依現場程序確認。", className="pg-footer"),
        ], id="pg-main", className="pg-main"),
    ], id="pg-controls", className="pg-controls")], className="pg-app")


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
              ("資料待確認", unknown, "unknown"), ("待建立模型", unbuilt, "neutral")]
    return html.Div([html.Div([html.Small(label), html.Strong(str(n))], className=f"pg-metric {tone}")
                    for label, n, tone in counts], className="pg-metrics")


def overview(data, search="", status="all", *, summary=True):
    all_assets = data["assets"]
    head = storage_notices(data.get("storage")) + ([status_summary(data)] if summary else [])
    if not all_assets and storage_blocked(data):  # 資料不見或損壞：不顯示空狀態與新增引導（P0-3）
        return html.Div(head)
    if not all_assets:
        return html.Div(head + [html.Div([html.H3("還沒有可監看的製程"),
            html.P("先到監控設定新增一條製程，建立正常基準。完成後，這裡會顯示該製程的狀態與待辦。"),
            button("前往監控設定", {"type": "ui-config", "pid": "", "source": "empty"}, primary=True)], className="pg-empty")])
    search = (search or "").strip().lower()
    assets = [a for a in all_assets if (not search or search in (a["display_name"] + a["dataset"] + (a.get("area") or "")).lower())
              and (status == "all" or a["status"] == status or status == "attention" and
                   (a["status"] != "healthy" or a.get("active_incidents", 0)))]
    assets.sort(key=lambda a: ({"alarm": 0, "data_unavailable": 1, "placeholder": 2}.get(a["status"], 3), a["display_name"]))
    rows = []
    labels = {"alarm": "需要確認", "healthy": "未觸發告警", "placeholder": "待建模", "data_unavailable": "無法判斷"}
    next_steps = {"alarm": "查看異常時間與偏移參數", "healthy": "追蹤趨勢與待結事件", "placeholder": "建立並驗收監控基準",
                  "data_unavailable": "先查資料來源與模型載入紀錄"}
    for a in assets:
        pid, state = a["process_id"], a["status"]
        if state in ("alarm", "healthy"):
            primary = button("查看製程與異常" if state == "alarm" else "查看製程", {"type": "ui-line", "pid": pid}, primary=True)
        elif state == "placeholder":
            primary = button("完成監控設定", {"type": "ui-config", "pid": pid, "source": "home"}, primary=True)
        else:
            primary = button("檢查資料與模型", {"type": "ui-config", "pid": pid, "source": "home"}, primary=True)
        actions = [primary]
        if a.get("active_incidents"):
            actions.append(button(f"處理事件 ({a['active_incidents']})", {"type": "ui-events", "pid": pid, "source": "home"}))
        cells = [html.Div([html.Strong(a["display_name"]), html.Small(f"{a.get('area') or '未分區'} · {a['dataset']}")]),
                 html.Span(labels.get(state, "未知"), className=f"pg-status {state}"),
                 f"{a['health']:.3f}" if a.get("health") is not None else "尚無有效分數",
                 html.Div([next_steps.get(state, "確認資料"), html.Small(a.get('version_label') or (f"模型 v{a['version']}" if a.get("version") else "無現役模型")),
                           html.Small(f"資料末窗 {a.get('evidence_time') or '未提供時間戳'}") if a.get('workspace_revision') is not None else None,
                           html.Small(a['workspace_error']) if a.get('workspace_error') else None]),
                 html.Div(actions, className="pg-actions")]
        rows.append(html.Tr([html.Td(c, **{"data-label": label}) for c, label in zip(cells,
                            ["產線／製程", "狀態", "健康度", "建議下一步", "動作"])]))
    body = html.Table([html.Thead(html.Tr([html.Th(s) for s in ["產線／製程", "狀態", "健康度", "建議下一步", "動作"]])),
                       html.Tbody(rows)], className="pg-asset-table") if rows else notice("沒有符合條件的製程", "清除搜尋或切回「全部製程」。")
    return html.Div(head + [html.Div([html.H3("製程狀態"), html.Small("異常優先顯示 · 健康度越接近 1 越健康")], className="pg-section-head"),
                     html.Div(body, className="pg-table-wrap")])


def settings_list(items, search="", selected=None):
    """Registry management owns its action IDs; monitoring only links here."""
    search = (search or "").strip().lower()
    rows, removed = [], []
    for p, model in items:
        if selected and p["id"] != selected:
            continue
        if search and search not in (p["display_name"] + p["dataset"] + (p.get("area") or "")).lower():
            continue
        pid = p["id"]
        if p.get("deleted"):
            removed.append(html.Div([html.Strong(p["display_name"]),
                button("查看紀錄與還原", {"type": "hist-cta", "pid": pid})], className="pg-removed-row"))
            continue
        version = f"目前使用 v{model['version']}" if model else "待建立基準"
        acceptance = (model or {}).get("acceptance") or {}
        state = "驗收有不足項目，請查看版本紀錄" if model and not acceptance.get("passed") else "可回播歷史資料" if model else "完成建模後才會有監控分數"
        actions = [button("重建基準" if model else "建立監控基準", {"type": "build-cta", "pid": pid}, primary=True),
                   button("版本與驗收紀錄", {"type": "hist-cta", "pid": pid}),
                   html.Details([html.Summary("移除…"), html.P("移除會隱藏製程並關閉其未結事件。請先確認處置紀錄。"),
                       button("移除此製程", {"type": "del-proc", "pid": pid})], className="pg-row-menu")]
        binding = p.get('workspace_binding')
        if binding:
            version = binding['version_label']
            state = '固定回播結果 · 現場效能待驗證' if not binding.get('workspace_error') else binding['workspace_error']
            actions[0] = button('驗證／更換／回退', {'type': 'ui-validation', 'pid': pid}, primary=True)
        else:
            actions.insert(1, button('換資料／驗證版本', {'type': 'ui-validation', 'pid': pid}))
        rows.append(html.Tr([html.Td([html.Strong(p["display_name"]), html.Small(f"{p.get('area') or '未分區'} · {p['dataset']}")]),
                            html.Td([html.Strong(version), html.Small(state)]), html.Td(html.Div(actions, className="pg-actions"))]))
    active = html.Div(html.Table([html.Thead(html.Tr([html.Th("監控對象"), html.Th("基準狀態"), html.Th("設定與維護")])),
                     html.Tbody(rows)], className="pg-asset-table pg-settings-table"), className="pg-table-wrap") if rows else (
        notice("沒有符合條件的使用中製程", "可清除篩選，或按「新增監控製程」開始設定。"))
    return html.Div([active, html.Details([html.Summary(f"已移除的製程 ({len(removed)}) · 查看紀錄可還原"),
        *removed], open=bool(selected), className="pg-optional-tools") if removed else html.Div()])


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
        if state in ("open", "ack"):
            actions += [dcc.Input(id={"type": "note-inc", "id": iid}, placeholder="本案確認結果與採取的動作",
                                  type="text", persistence=True, persistence_type="session", style={"width": "280px"}),
                        dcc.Dropdown(id={"type": "reason-inc", "id": iid}, clearable=False, value="real",
                                     options=[{"label": "完成處置", "value": "real"}, {"label": "確認誤報", "value": "false_alarm"},
                                              {"label": "已知情境，註記忽略", "value": "ignore"}], style={"width": "180px"}),
                        button("記錄並關案", {"type": "close-inc", "id": iid}, primary=state == "ack")]
        cards.append(html.Article([
            html.Div([html.Div([html.Strong(names.get(item["product"], item["product"])),
                                 html.Small(f"　{iid} · {'品質量測偏移' if item.get('kind') == 'quality' else '製程參數異常'}")]),
                      html.Span({"open": "待認領", "ack": "處理中", "closed": "已關案"}[state],
                                className="pg-status pending" if state != "closed" else "pg-status")], className="pg-event-head"),
            html.H4(item.get("top_cause") or "待確認偏移參數", style={"marginTop": "12px"}),
            html.Div(f"嚴重度：{ {'critical': '高', 'warning': '中', 'info': '提示'}.get(item['severity'], item['severity'])}"
                     f"　·　負責人：{item.get('ack_by') or '尚未認領'}　·　資料時間：{item['detected_at']}"
                     f"　·　開案：{item.get('opened_at') or '未記錄'}", className="pg-event-meta"),
            html.P("下一步：對照異常時間的製程參數、量測與操作紀錄，確認後留下處置結果。" if state != "closed"
                   else f"處置紀錄：{item.get('close_note') or '未記錄'}", className="pg-help"),
            html.Div(actions, className="pg-actions"),
        ], className=f"pg-event {item['severity']}"))
    head = notice("按優先序處理待辦", f"目前符合條件 {len(items)} 件。先填姓名／工號，再認領；關案必須附處置紀錄。")
    if not cards:
        cards = [notice("目前沒有符合條件的事件", "可切換篩選查看歷史。請從「製程監控」選定製程並查看異常證據，完成回播後才會記錄持續告警待辦。", "unknown")]
    return html.Div([head, *cards])
