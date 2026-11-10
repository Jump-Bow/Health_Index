"""製程健康監控 — 產品 UI（總覽 → 新建精靈 → 結果下鑽）。

依 docs/design/frontend_design_guide.md（design-advisor）：三屏對應 Shneiderman overview→zoom→details。
瓶子優先：公開資料集線上模擬，PI 為 stub。本檔為**呈現殼**——所有邏輯在已單元測試的
``health_index.deploy.demo``；UI 不含演算法。直接展示系統前端（無銷售頁，使用者 2026-06-16 定）。

啟動：``PYTHONPATH=src python frontend/demo_app.py``，開 http://127.0.0.1:8051
2026-09-16 已完成瀏覽器流程與桌面／窄螢幕檢查；範圍見 docs/devlog/2026-09-16.md。
"""

from __future__ import annotations

import datetime as _dt
import glob
import json
import os
import sqlite3
import sys

# Direct script execution puts frontend/, not the project root, on sys.path.
# Keep package imports (including callbacks loaded later) available for this entry point.
if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import plotly.graph_objects as go
from dash import ALL, MATCH, Dash, Input, Output, State, ctx, dcc, html, no_update
from dash.exceptions import MissingCallbackContextException
from flask import send_file

from health_index.deploy import catalog, demo, policy, storage, validity
from health_index.deploy import workspace_datasets as _wsd
from health_index.deploy.assets import AssetStore, RollbackStale, rollback_target
from health_index.deploy.episodes import has_values
from health_index.deploy.events import IncidentChanged, IncidentStore
from health_index.deploy.filelock import LockBusy
from health_index.deploy.instrument_faults import FaultsUnreadable

try:  # 支援套件匯入（tests）與 script 直跑（python frontend/demo_app.py）兩種啟動方式
    from frontend import batch_wizard as _bw
    from frontend import fleet as _fleet
    from frontend import workbench as wb
    from frontend import batch_onboarding as _bq, batch_analysis as _ba
    from frontend import batch_audit as _bat  # 2026-11 AF7：審查頁（畫面叫「驗證」）
    from frontend import data_workspace as _dw
    from frontend import data_sources as _ds
    from frontend import api_sources as _api
except ImportError:
    import batch_wizard as _bw
    import fleet as _fleet
    import workbench as wb
    import batch_onboarding as _bq
    import batch_analysis as _ba
    import batch_audit as _bat  # type: ignore[no-redef]  # 與上一段同一種寫法（script 直跑）；只為不新增型別關卡錯誤
    import data_workspace as _dw
    import data_sources as _ds  # type: ignore[no-redef]  # 與上一行同一種寫法（script 直跑）；只為不新增型別關卡錯誤
    import api_sources as _api  # type: ignore[no-redef]

# 2026-10 P0-1：模型預設改存專案 data/models（不再放系統暫存，避免被清理）；環境變數覆寫不變。
_MODELS_DIR, _DATA_DIR, _MODELS_IS_DEFAULT = storage.resolve_dirs(
    os.environ, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
_INCIDENTS = os.path.join(_MODELS_DIR, "incidents.json")  # 事件閉環持久化
_REGISTRY = os.path.join(_MODELS_DIR, "registry.json")  # 增量7 製程/模型 registry
_LEGACY_DIRS = tuple(storage.default_legacy_dirs()) if _MODELS_IS_DEFAULT else ()


def _storage_ctx():
    """每次呼叫時才組（測試可 monkeypatch 路徑）；舊位置檢查只在使用預設模型資料夾時開啟。"""
    return storage.StorageContext(_MODELS_DIR, _DATA_DIR, _REGISTRY, _INCIDENTS, _MODELS_IS_DEFAULT, _LEGACY_DIRS)


def _remember():
    try:
        ctx = _storage_ctx()
        storage.remember(ctx, storage.inspect(ctx))
    except OSError:
        pass  # 記錄失敗不影響操作；下一次刷新首頁會再記
_ACCENT = "#2457a7"
_OK, _BAD, _CONF = "#16a34a", "#dc2626", "#1565c0"  # 語義狀態色：綠健康/紅告警/藍可信度

app = Dash(__name__, title="ProcessGuard 製程健康監控", assets_folder=os.path.join(os.path.dirname(__file__), "assets"))


@app.server.route("/operator-manual")
def operator_manual():
    return send_file(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs", "operator_manual.html")))


# 九關更新修正回合 1（第 16 點）：品質建模的圖文手順（之後才寫進 repo）。比照 /operator-manual 由這個程式送出（現場網路不連外）；
# 這一版還沒有那個檔時回 404 與一句白話。路徑在每次請求時才讀（測試換成暫存檔）
QUICKSTART_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs", "guides", "quality_quickstart.html"))
QUICKSTART_MISSING = "圖文手順還沒有放進這一版。"


@app.server.route("/guides/quality_quickstart.html")
def quality_quickstart():
    if not os.path.isfile(QUICKSTART_PATH):
        return QUICKSTART_MISSING, 404, {"Content-Type": "text/plain; charset=utf-8"}
    return send_file(QUICKSTART_PATH)


app.index_string = """<!DOCTYPE html>
<html><head>{%metas%}<meta name="viewport" content="width=device-width, initial-scale=1">{%favicon%}{%css%}
<style>@media (max-width:640px){.pg-grid{grid-template-columns:1fr !important}}
@keyframes pgflash{0%,100%{background:#fef2f2}50%{background:#fde0e0}}
.pg-flash{animation:pgflash 1.2s ease-in-out infinite}</style>
<title>{%title%}</title></head>
<body>{%app_entry%}<footer>{%config%}{%scripts%}{%renderer%}</footer></body></html>"""


def _card(children, style=None):
    base = {"border": "1px solid #e3e8ef", "borderRadius": "12px", "padding": "16px 18px", "background": "#fff"}
    return html.Div(children, style={**base, **(style or {})})


def _btn(label, bid, primary=False, **kw):
    st = {"padding": "9px 18px", "borderRadius": "9px", "border": f"1px solid {_ACCENT}", "cursor": "pointer",
          "background": _ACCENT if primary else "#fff", "color": "#fff" if primary else _ACCENT, "fontWeight": 500}
    return html.Button(label, id=bid, n_clicks=0, style={**st, **kw.pop("style", {})}, **kw)


_LEGEND = html.Div([
    html.Span("圖例：", style={"color": "#51607a"}),
    # P1-6（A2）：點的顏色只看告警結果（不再用標準答案的「資料情境」上色）；換線回來的段落另畫直線與淡灰底
    html.Span("● 綠＝未超標、黃＝單次超標、紅＝持續告警、灰＝無法判讀；直線＝換線回來的起點、淡灰底＝回來後前 2 個時段"
              "（判定看上方表格）", style={"color": "#51607a", "marginRight": "12px"}),
    html.Span("× 持續告警", style={"color": _BAD, "marginRight": "12px"}),
    html.Span("┈ 可信度", style={"color": _CONF}),
], style={"fontSize": "13px", "margin": "6px 0"})

app.layout = html.Div(
    style={"maxWidth": "1040px", "margin": "0 auto", "fontFamily": "-apple-system,'Segoe UI',Inter,system-ui,sans-serif",
           "padding": "20px", "color": "#0f172a"},
    children=[
        dcc.Store(id="screen", data="home"),
        dcc.Store(id="wstep", data=1),
        dcc.Store(id="bundle-store"),
        dcc.Store(id="wizard-bundle"),  # The in-progress wizard never borrows a model viewed on another process.
        dcc.Store(id="wizard-pending"),  # 2026-10 第三步 3c：第④關剛建好的待啟用版本 {process_id, model_id}
        dcc.Store(id="activate-result"),  # 3c：最近一次按「啟用為現役」的結果；依目前顯示的版本／產線決定要不要顯示
        dcc.Store(id="src-result"),  # P1-M5：最近一次綁定／重新開始收資料來源的結果（資料來源卡依線與位置顯示）
        dcc.Store(id="nrows", data=1500),
        dcc.Store(id="events-refresh", data=0),
        dcc.Store(id="registry-refresh", data=0),  # 建製程/建模/刪除後刷新總覽
        dcc.Store(id="wiz-proc"),                   # 精靈綁定：{process_id?, dataset?, display_name?, mode:new|swap}
        dcc.Store(id="wiz-created"),  # P0 收尾：本次精靈（mode=new）第一次建模時建立的製程；之後重建沿用它，不另開同名線
        dcc.Store(id="hist-proc"),                  # 歷史頁要顯示哪個製程
        dcc.Store(id="preview-store"),              # golden 選擇預覽資料（dataset_preview）
        dcc.Store(id="golden-spec", data="auto"),   # 目前 golden 規格（預設 auto＝推薦；連續/勾選/自動）供建模
        dcc.Store(id="auto-runs"),                  # 自動挑選的 golden 區間（疊圖用）
        dcc.Store(id="tl-store"),  # 時間線 points（供門檻 slider 重繪，不重新評分）
        dcc.Store(id="run-key"),  # L1 §2.3：產線頁完整趨勢是哪一份（{key, at}）；5 分鐘內同一條線同一個模型不重算
        dcc.Location(id="url", refresh=False),  # L2 §2.6：網址（只由 _sync_url 寫；refresh=False＝改網址不重新載入整頁）
        dcc.Interval(id="tick", interval=60000, n_intervals=0),  # 自動刷新（60s）——盤面不需手動戳
        html.Div(id="scr-home"),
        html.Div(id="scr-settings", style={"display": "none"}),
        html.Div(id="scr-analysis", style={"display": "none"}),
        html.Div(_dw.layout(), id="scr-data", style={"display": "none"}),
        html.Div(id="scr-wizard", style={"display": "none"}),
        html.Div(id="scr-events", style={"display": "none"}),
        html.Div(id="scr-history", style={"display": "none"}),
        html.Div(id="scr-segview", style={"display": "none"}),
        html.Div(id="scr-fleet", style={"display": "none"}),  # L1：產線頁＝摘要（fleet.layout）＋完整趨勢（_results_view）
        html.Div(_bw.layout(), id="scr-batchwiz", style={"display": "none"}),
        html.Div(_bq.layout(), id="scr-batchquick", style={"display": "none"}),
        html.Div(_bat.layout(), id="scr-batchaudit", style={"display": "none"}),  # 2026-11 AF7：審查頁（畫面叫「驗證」）
        dcc.Download(id="dl-incidents"),
        dcc.Download(id="dl-timeline"),
    ],
)


# ---------- Home（監控總覽）----------
def _home_view():
    return [
        html.Div([html.Div([html.H2("先確認需要處理的製程"),
            html.P("選一條製程，查看趨勢、異常證據與待辦。", className="pg-help")]),
            wb.button("設定監控製程", "home-setup")], className="pg-page-heading"),
        html.Div(id="home-summary"),
        html.Div([dcc.Input(id="home-search", type="text", placeholder="搜尋製程、區域或資料來源", debounce=True),
                  dcc.Dropdown(id="home-filter", value="all", clearable=False, options=[
                      {"label": "全部製程", "value": "all"}, {"label": "需要處理", "value": "attention"},
                      {"label": "製程告警", "value": "alarm"}, {"label": "資料無法判斷", "value": "data_unavailable"},
                      {"label": "待建模／待啟用", "value": "placeholder"}])], className="pg-toolbar"),
        dcc.Loading(html.Div(id="home-metrics")),
        html.P("這裡顯示資料末窗的判斷；未結事件是另外需要處理的紀錄。實際資料時間請進入製程核對。", className="pg-help"),
    ]


def _settings_view():
    return [dcc.Store(id="settings-focus"),
        html.Div([html.H2("建立與維護製程監控"),
            html.P("每條製程建立一份正常基準，供日常判斷偏移；已有製程請從下方原列設定。", className="pg-help")]),
        html.Section([html.Div([html.H3("加入一條要監看的製程"),
            html.P("選資料與製程參數 → 確認正常資料 → 建立並驗收基準 → 回到製程監控。"),
            html.Small("完成後會新增製程名冊及模型版本。目前使用歷史資料回播。")]),
            wb.button("新增監控製程", "btn-new", primary=True)], className="pg-setup-start"),
        html.Div([html.Button("繼續上次的基準設定", id="settings-resume", n_clicks=0, disabled=True, className="pg-button"),
            wb.button("只登記製程，稍後建模", "btn-newproc")], className="pg-toolbar"),
        html.Div(id="newproc-form", style={"display": "none", "margin": "12px 0"}, children=[_card([
            html.H3("先建立製程名冊"),
            html.P("只登記名稱與資料來源，暫時不建立模型。稍後從下方該列按「建立監控基準」。", className="pg-help"),
            html.Div(style={"display": "flex", "gap": "8px", "flexWrap": "wrap", "alignItems": "center"}, children=[
                dcc.Input(id="np-name", type="text", placeholder="製程名稱（如 1號常壓蒸餾塔）", style={"width": "240px"}),
                dcc.Dropdown(id="np-dataset", clearable=False, value="tep_tp",
                             options=[{"label": catalog.describe(d)["title"], "value": d} for d in demo.available_datasets()],
                             style={"width": "260px"}),
                dcc.Input(id="np-area", type="text", placeholder="區域（選填，如 常壓蒸餾）", style={"width": "180px"}),
                _btn("登記製程", "btn-np-create", primary=True, style={"padding": "6px 14px"}),
            ]),
        ])]),
        html.Div(id="np-status", role="status"),
        html.Div([html.H3("已登記的製程"), html.Small("同一製程的重建與版本查核，都從原列繼續。")], className="pg-section-head"),
        html.Div([dcc.Input(id="settings-search", placeholder="搜尋要設定的製程", debounce=True),
                  wb.button("顯示全部製程", "settings-clear")], className="pg-toolbar"),
        dcc.Loading(html.Div(id="settings-metrics")),
        # 2026-10：判斷規則設定（停機門檻等人員可修改的數值；存在 DATA_DIR/policy.json，修改留紀錄）
        dcc.Store(id="policy-version"), dcc.Store(id="policy-refresh", data=0),
        # P1-0：從「設定這條線的停機門檻」按鈕進來時要預選的產線；policy-scroll 只是捲動 callback 的輸出
        dcc.Store(id="policy-line-focus"), dcc.Store(id="policy-scroll"),
        dcc.Store(id="policy-saved"),  # P0 收尾：剛儲存成功的 {at, key, text}；重畫時把「已儲存」放回那一項的按鈕下方
        html.Section([html.Div(id="policy-panel")], className="pg-policy-section"),
    ]


def _analysis_view():
    return [html.H2("先選你要回答的問題"),
        html.P("這裡是歷史資料的分析工具。結果供工程判斷，不會自動更新監控基準或建立告警待辦。", className="pg-help"),
        html.Div([
            html.Section([html.Span("批次模型訓練", className="pg-tool-label"), html.H3("製程參數能預測這一批的品質嗎？"),
                html.P("用每批或固定時段的參數與量測，建立品質模型，再用較晚資料驗證。"),
                html.Div([html.Small("你會得到"), html.Strong("批次模型與可回看的驗證報告")], className="pg-tool-output"),
                wb.button("訓練批次品質模型", "home-build-batch", primary=True),
                # 九關更新 §3.4（檢視 A9、C11、D13）：這顆鈕先到簡易設定（只有示範資料），只改字、不改導頁
                html.Small("用自家資料建模：請到「資料管理」選資料版本後按「建品質模型（用化驗值）」，或按下一頁的「逐步設定批次品質模型」；"
                           "簡易設定只有示範資料。")], className="pg-analysis-tool"),
            # 2026-11 AF7（施工圖 W3c §3.8）：審查頁（畫面叫「驗證」）
            html.Section([html.Span("品質模型驗證", className="pg-tool-label"), html.H3("已存的品質模型在別段時間、別條線準不準？"),
                html.P("拿已保存的品質模型，驗證建模時沒用到的資料：製程指標有沒有超出建模範圍、預測準不準。"),
                html.Div([html.Small("你會得到"), html.Strong("這段資料上的成績與可回看的驗證紀錄")], className="pg-tool-output"),
                wb.button("用已存模型驗證其他資料", "nav-batchaudit"),
                html.Small("不會改模型，也不會產生告警。")], className="pg-analysis-tool"),
            html.Section([html.Span("歷史差異", className="pg-tool-label"), html.H3("這段資料與基準差在哪裡？"),
                html.P("比較資料源預設時段的參數曲線、平均與波動，找出值得調查的差異。"),
                html.Div([html.Small("你會得到"), html.Strong("時段曲線與參數差異排序")], className="pg-tool-output"),
                wb.button("開始時段差異比較", "nav-segview"),
                html.Small("獨立比較，不使用現役模型，也不產生告警。")], className="pg-analysis-tool"),
        ], className="pg-analysis-tools"),
        _ba.history_layout(),
    ]


@app.callback(Output("home-summary", "children"), Output("home-metrics", "children"), Input("screen", "data"), Input("events-refresh", "data"),
              Input("registry-refresh", "data"), Input("tick", "n_intervals"),
              Input("home-search", "value"), Input("home-filter", "value"))
def _home_metrics(screen, _r, _rr, _t, search=None, status="all"):
    if screen != "home":
        return no_update, no_update
    try:
        overview = demo.assets_overview(_REGISTRY, _MODELS_DIR, incidents_path=_INCIDENTS, workspace_dir=_DATA_DIR,
                                        storage_ctx=_storage_ctx())
        return wb.status_summary(overview), wb.overview(overview, search, status, summary=False)
    except Exception as exc:
        return "", wb.notice("目前無法載入監控資料", f"請檢查資料與模型路徑後重試。{exc}", "unknown")


@app.callback(Output("settings-metrics", "children"), Input("screen", "data"), Input("registry-refresh", "data"),
              Input("settings-search", "value"), Input("settings-focus", "data"),
              Input("policy-refresh", "data"),  # 改判斷規則設定後，待啟用提示（可啟用／未通過）要立即依新設定更新
              State(*wb.CURRENT_USER))
def _settings_metrics(screen, _refresh, search, selected, _policy_refresh=None, actor=None):
    """G1：移除產線的紅框帶入目前使用者（actor），後果寫這條線有幾件未結待辦（讀不到時照實寫讀不到）。"""
    if screen != "settings":
        return no_update
    st = storage.inspect(_storage_ctx())
    notices = wb.storage_notices(st)
    try:
        store = AssetStore(_REGISTRY)
        items = [(p, store.current_model(p["id"])) for p in store.list_processes(include_deleted=True)]
        if not items and st.blocking:  # 資料不見：不顯示「可按新增」的空狀態引導
            return html.Div(notices)
        from health_index.deploy.replay_workspace import ReplayWorkspace
        workspace = ReplayWorkspace(_DATA_DIR)
        criteria, err = _current_criteria()
        discarded = demo.discarded_reasons(_REGISTRY)  # G3 §4.2：系統收回的線，已移除清單直接寫原因
        try:  # P1-0：每列附這條線用的停機門檻；設定檔讀不到時不顯示（判斷規則區塊已明講錯誤）
            pstate = policy.read(_DATA_DIR)
        except policy.PolicyUnreadable:
            pstate = None
        for p, _model in items:
            p['workspace_binding'] = workspace.asset(_REGISTRY, p['id'])
            if p.get('deleted') and p['id'] in discarded:
                p['removed_reason'] = discarded[p['id']]
            if pstate is not None and not p.get('deleted'):
                eff = policy.effective(pstate, 'stop_gap_minutes', policy.line_ref(p))
                p['stop_gap'] = {'value': eff['value'], 'source': eff['source']}
            # 2026-10 第三步 3c：另有待啟用版本時，「基準狀態」加一行（依目前設定判斷；設定讀不到時只給版本號）
            try:  # 附加資訊：缺欄位的舊登錄紀錄照舊顯示，不讓整頁載入失敗
                p.update(demo._pending_version(store.list_models(p['id']), None if err else criteria))
            except (KeyError, TypeError):
                pass
        listing = wb.settings_list(items, search, selected, actor=actor, open_counts=_open_counts())
        return html.Div([*notices, listing]) if notices else listing
    except Exception as exc:
        return html.Div(notices) if notices else wb.notice("無法載入製程設定", str(exc), "unknown")


def _open_counts():
    """每條線的未結待辦件數（認領中也算未結）；事件檔讀不到 → None（移除產線的後果照實寫讀不到件數，不當成 0）。"""
    try:
        counts: dict = {}
        for it in IncidentStore(_INCIDENTS).list():
            if it.get("status") in ("open", "ack"):
                counts[it.get("product")] = counts.get(it.get("product"), 0) + 1
        return counts
    except Exception:  # noqa: BLE001 - 只影響說明文字
        return None


def _line_focus_info(state, p):
    """所選產線目前用的停機門檻（與來源）；這條線目前衝突時才附建議值（只是建議，不預填）。"""
    if p is None:
        return None
    eff = policy.effective(state, "stop_gap_minutes", policy.line_ref(p))
    parts = [f"「{p['display_name']}」目前 {wb.stop_gap_label(eff['value'], eff['source'])}。"]
    try:
        conflict = demo.stop_gap_precheck(p["dataset"], eff, line_name=p["display_name"], pid=p["id"])
    except Exception:  # 資料讀不到：只是附加建議，不影響設定
        conflict = None
    if conflict:
        parts.append(f"這條線目前無法評分（停機門檻不大於取樣間隔 {conflict['sample_seconds'] / 60:g} 分鐘）。"
                     f"建議 {conflict['suggest']} 分鐘（取樣間隔的 4 倍，只是建議，不會自動套用）。")
    return " ".join(parts)


def _policy_lines(state, focus):
    """「各產線的停機門檻」子區塊要的資料（P1-0 §4.1）；登錄讀不到時只回 registry_error（不把現役線誤列為殘留）。"""
    from health_index.deploy.assets import RegistryUnreadable
    try:
        procs = AssetStore(_REGISTRY).list_processes(include_deleted=True)
    except (RegistryUnreadable, OSError) as exc:
        return {"registry_error": str(exc)}
    active = [p for p in procs if not p.get("deleted")]
    options = [{"label": p["display_name"] + ("" if p.get("created_at") else "（登錄缺建立時間，不能分開設定）"),
                "value": p["id"], "disabled": not p.get("created_at")} for p in active]
    n_default = sum(1 for p in active
                    if policy.effective(state, "stop_gap_minutes", policy.line_ref(p))["source"] == "global")
    target = next((p for p in active if p["id"] == focus), None) if focus else None
    return {"options": options, "focus": target["id"] if target else None, "n_default": n_default,
            "overview": policy.line_overview(state, procs), "focus_info": _line_focus_info(state, target)}


@app.callback(Output("policy-panel", "children"), Output("policy-version", "data"),
              Input("screen", "data"), Input("policy-refresh", "data"), Input("policy-line-focus", "data"),
              State("policy-saved", "data"), Input("registry-refresh", "data"), State(*wb.CURRENT_USER))
def _policy_panel(screen, _refresh=0, focus=None, saved=None, _registry_refresh=0, actor=None):
    """P1-0 收尾：「各產線的停機門檻」取自製程登錄，新增／刪除／還原產線（registry-refresh）後也要重畫。
    G1：修改人欄帶入目前使用者（actor）。"""
    if screen != "settings":
        return no_update, no_update
    try:
        state = policy.read(_DATA_DIR)
    except policy.PolicyUnreadable as exc:  # 損壞：明講，不顯示儲存按鈕（不覆寫原檔）
        return wb.policy_panel(None, error=str(exc)), None
    # 剛儲存成功（這次重畫正是因為儲存）時，把「已儲存」放回那一項的按鈕下方；之後換頁再回來就不再顯示
    try:
        by_save = ctx.triggered_id == "policy-refresh"
    except Exception:  # 不在 callback 內（直接呼叫）：視為一般重畫
        by_save = False
    fresh = saved if by_save and _refresh_ts(_refresh) == _refresh_ts((saved or {}).get("at")) else None
    return wb.policy_panel(state, saved=fresh, lines=_policy_lines(state, focus), actor=actor), state["version"]


@app.callback(Output({"type": "policy-line-current", "key": ALL}, "children"),
              Input({"type": "policy-line-select", "key": ALL}, "value"), prevent_initial_call=True)
def _policy_line_info(pids):
    """改選產線時，顯示那條線目前用的停機門檻（與衝突時的建議值）。"""
    out = []
    for pid in pids or []:
        try:
            state = policy.read(_DATA_DIR)
            p = AssetStore(_REGISTRY).get_process(pid) if pid else None
            out.append(_line_focus_info(state, p))
        except Exception as exc:  # 設定檔或登錄讀不到：明講，不猜
            out.append(f"無法讀取這條線目前的設定：{exc}")
    return out


@app.callback(Output("policy-saved", "data", allow_duplicate=True),
              Output({"type": "policy-line-feedback", "key": ALL}, "children"),
              Input({"type": "policy-line-save", "key": ALL}, "n_clicks"),
              Input({"type": "policy-line-reset", "key": ALL}, "n_clicks"),
              State({"type": "policy-line-select", "key": ALL}, "value"),
              State({"type": "policy-line-value", "key": ALL}, "value"),
              State({"type": "policy-line-actor", "key": ALL}, "value"),
              State({"type": "policy-line-reason", "key": ALL}, "value"), State("policy-version", "data"),
              prevent_initial_call=True)
def _policy_line_save(_saves, _resets, pids, values, actors, reasons, version, triggered=None):
    """儲存／改回某一條線的停機門檻（P1-0）：一律帶畫面載入時的版本號（不是 None），必填姓名與理由。"""
    t = triggered or ctx.triggered_id
    if triggered is None and (not isinstance(t, dict) or not ctx.triggered[0].get("value")):
        return no_update, [no_update] * len(pids or [])
    n = len(pids or [])
    feedback: list = [""] * n
    pid = (pids or [None])[0]
    if not pid:
        feedback[:1] = [wb.notice("未儲存", "請先選擇產線。", "warning")]
        return no_update, feedback
    value = None if t.get("type") == "policy-line-reset" else (values or [None])[0]
    if value is None and t.get("type") == "policy-line-save":
        feedback[:1] = [wb.notice("未儲存", "請填這條線的停機門檻（分鐘）；要改回全系統預設請按「這條線改回用全系統預設」。",
                                  "warning")]
        return no_update, feedback
    head = _workspace_head({"process_id": pid})
    try:
        text = wb.save_line_policy(_REGISTRY, _DATA_DIR, pid, value, (actors or [None])[0], (reasons or [None])[0],
                                   version, bound=bool(head) and "unresolved" not in head)
    except ValueError as exc:
        feedback[:1] = [wb.notice("未儲存", str(exc), "warning")]
        return no_update, feedback
    feedback[:1] = [wb.notice("已儲存", text)]
    return {"at": _dt.datetime.now().timestamp(), "key": wb.LINE_FEEDBACK_KEY, "text": text}, feedback


@app.callback(Output("policy-saved", "data", allow_duplicate=True),
              Output({"type": "policy-line-feedback", "key": ALL}, "children", allow_duplicate=True),
              Input({"type": "policy-line-clear", "pid": ALL}, "n_clicks"),
              State({"type": "policy-line-actor", "key": ALL}, "value"),
              State({"type": "policy-line-reason", "key": ALL}, "value"), State("policy-version", "data"),
              prevent_initial_call=True)
def _policy_line_clear(_clicks, actors, reasons, version, triggered=None):
    """清除「沒有產線在使用的設定」：用殘留紀錄自己的身分（代號＋建立時間），同樣要姓名、理由與版本。"""
    t = triggered or ctx.triggered_id
    n = len(actors or [])
    if triggered is None and (not isinstance(t, dict) or not ctx.triggered[0].get("value")):
        return no_update, [no_update] * n
    feedback: list = [""] * n
    try:
        entry = policy.read(_DATA_DIR)["lines"].get(t["pid"])
        if entry is None:
            raise ValueError("這筆設定已不存在，請重新整理。")
        line = {"id": t["pid"], "created_at": entry["created_at"], "display_name": entry.get("display_name")}
        text = wb.clear_line_policy(_DATA_DIR, line, (actors or [None])[0], (reasons or [None])[0], version)
    except ValueError as exc:
        feedback[:1] = [wb.notice("未清除", str(exc), "warning")]
        return no_update, feedback
    feedback[:1] = [wb.notice("已儲存", text)]
    return {"at": _dt.datetime.now().timestamp(), "key": wb.LINE_FEEDBACK_KEY, "text": text}, feedback


# P1-0 收尾：只在 policy-line-focus 被設定（按「設定這條線的停機門檻」／清單的「改」）時捲一次；之後面板因儲存或
# 登錄更新而重畫時不再捲動（原本 focus 有值就每次重畫都捲回來）。focus 與面板同一輪更新時，Dash 會等面板重畫完才
# 執行這裡（面板是本 callback 的輸入），triggered 同時含兩者，所以捲動時子區塊已在畫面上。
app.clientside_callback("""function(children, focus) {
    var cc = window.dash_clientside.callback_context || {};
    var byFocus = (cc.triggered || []).some(function(t) { return t && t.prop_id === 'policy-line-focus.data'; });
    if (children && focus && byFocus) requestAnimationFrame(function() {
        var el = document.getElementById('policy-stopgap-lines');
        if (el) el.scrollIntoView({block: 'start'});
    });
    return window.dash_clientside.no_update;
}""", Output("policy-scroll", "data"), Input("policy-panel", "children"), Input("policy-line-focus", "data"),
    prevent_initial_call=True)


@app.callback(Output("policy-saved", "data"), Output({"type": "policy-item-feedback", "key": ALL}, "children"),
              Input({"type": "policy-save", "key": ALL}, "n_clicks"),
              State({"type": "policy-value", "key": ALL}, "value"), State({"type": "policy-actor", "key": ALL}, "value"),
              State({"type": "policy-reason", "key": ALL}, "value"), State("policy-version", "data"),
              prevent_initial_call=True)
def _policy_save(_clicks, values, actors, reasons, version, triggered=None):
    """儲存一條判斷規則（必填姓名與理由；以畫面載入時的版本擋兩人同時修改）。

    P0 收尾（畫面走查：「未儲存」訊息在第一個儲存鈕下方約 1,800 像素，按了看不到）：結果寫在那一項的按鈕下方。
    成功時寫進 policy-saved，由 ``_policy_saved_refresh`` 觸發重畫（重畫後依 policy-saved 把「已儲存」放回原位）。"""
    t = triggered or ctx.triggered_id
    if triggered is None and (not isinstance(t, dict) or not ctx.triggered[0].get("value")):
        return no_update, [no_update] * len(values or [])  # 重新掛載的按鈕不是新的點擊（wildcard 輸出要回 list）
    keys = list(policy.SETTINGS)  # 畫面依 SETTINGS 順序產生，ALL 的順序相同
    i = keys.index(t["key"])
    feedback = [""] * len(values)
    try:
        msg = wb.save_policy(_DATA_DIR, t["key"], values[i], actors[i], reasons[i], version)
    except ValueError as exc:
        feedback[i] = wb.notice("未儲存", str(exc), "warning")
        return no_update, feedback
    text = msg + "已保存的報告不變；重新檢查時才用新值。"
    feedback[i] = wb.notice("已儲存", text)
    return {"at": _dt.datetime.now().timestamp(), "key": t["key"], "text": text}, feedback


@app.callback(Output("policy-refresh", "data"), Input("policy-saved", "data"), prevent_initial_call=True)
def _policy_saved_refresh(saved):
    """儲存成功 → 通知其他畫面（首頁、啟用區、清單）依新設定重算；時間戳與 policy-saved 相同，供重畫時對應。"""
    return (saved or {}).get("at") or no_update


# ---------- Wizard（新建精靈）----------
_STEPS = ["選製程資料", "確認正常基準", "設定評分窗長", "建立與驗收", "完成"]


_DONE_PENDING_TEXT = ("待啟用版本已保存。啟用前，首頁顯示原本的現役版本；沒有現役時顯示「待啟用」。"
                      "下一步可以回播歷史資料看它的表現；回播待啟用版本不會建立事件。"
                      "每次建模都會留下一個版本，可在「版本與驗收紀錄」查看。此動作不代表已接入現場。")


# 2026-10 P1-7（監控設計 §5.2）：第①關資料來源三選一。P1-M7（批次 7）：「從 API 抓一段歷史資料」可以選——抓完先存成
# 資料管理的資料版本（與匯入同一套檢查），下拉選單改選它，之後的選段、建模、驗收與自家資料完全相同。
_OWN_NOTE = ("自家資料沒有「標準答案」：系統不知道哪段真的正常、哪段真的偏移。這次能檢查的是「你確認正常的那段資料，"
             "後半段會不會亂報」；抓不抓得到偏移，目前沒有辦法驗證，畫面會標「偵測力未驗證」。品質（Y）這一版不評估。")
_OWN_RULE = ("自家資料的正常基準段必須是同一產品、同一生產段、穩態、連續不中斷、沒有無效值的一段（和資料管理「建立候選」"
             "同一套規則），不提供勾選生產批次。自動建議只會在「沒有無效值、穩態、取樣不中斷、段內勾選的每個參數都有變化」的最早一段"
             "夠長的資料裡找；建議段符合這些規則，但建模仍可能因其他原因失敗，畫面會照實說原因。")


_METHOD_NOTE_SHOWN = {"marginTop": "4px"}  # 第②關「建模方式」通用說明顯示時的樣式（G2 V9）


def _source_options():
    return [{"label": " 示範資料（TEP 化工模擬，有標準答案，可以驗證抓不抓得到偏移）", "value": "demo"},
            {"label": " 資料管理裡的資料版本（從 Excel／CSV 匯入的自家資料）", "value": "workspace"},
            {"label": " 從 API 抓一段歷史資料（抓完先存成資料版本）", "value": "api"}]


def _initial_dataset():
    """A4b N5（TF-2 (d) 殘留）：第①關資料下拉的初始值。沒有示範資料時不預選 tep_tp——否則一開程式 _on_dataset 就去讀
    TEP，第①關先閃出紅字「無法載入資料集：…請下載」，進精靈後 _wiz_bind 改選自家資料才消失。有示範資料時照舊。"""
    return "tep_tp" if demo.demo_data_ready() else None


def _wizard_view():
    return [
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.H2("建立連續監控基準", style={"margin": 0, "fontWeight": 500}),
            html.Span(id="wstep-left", style={"background": "#eef2ff", "color": _ACCENT, "padding": "4px 12px",
                      "borderRadius": "999px", "fontSize": "13px"}),
        ]),
        html.Div(id="stepper", style={"display": "flex", "alignItems": "center", "gap": "6px", "margin": "14px 0"}),
        _card([
            html.Div(id="wp1", children=[
                html.Div("① 選擇資料源並命名製程", style={"fontWeight": 500, "marginBottom": "8px"}),
                html.Div(id="wiz-bind-info", style={"fontSize": "13px", "marginBottom": "8px", "color": _ACCENT}),
                dcc.Input(id="wiz-name", type="text", placeholder="製程名稱（選填，預設用資料源標題）",
                          style={"width": "320px", "marginBottom": "8px", "display": "block"}),
                html.Div(id="wiz-source-box", children=[
                    html.Div("資料從哪裡來？", style={"fontSize": "13px", "color": "#51607a", "marginBottom": "2px"}),
                    dcc.RadioItems(id="wiz-source", value="demo", options=_source_options(),
                                   labelStyle={"display": "block", "margin": "2px 0"},
                                   style={"fontSize": "13px", "marginBottom": "8px"}),
                    # P1-M7（監控設計 §5.2）：從 API 抓一段歷史資料 → 存成資料版本 → 下拉選單改選它
                    dcc.Store(id="wiz-pulled"),
                    html.Div(id="wiz-api-box", style={"display": "none"}, children=[
                        html.Div(id="wiz-api-hint", style={"fontSize": "12.5px", "color": "#51607a", "marginBottom": "4px"}),
                        dcc.Dropdown(id="wiz-api-spec", options=[], placeholder="選擇 API 資料來源設定",
                                     style={"width": "560px", "maxWidth": "100%", "marginBottom": "6px"}),
                        html.Div([dcc.Input(id="wiz-api-from", type="text", placeholder="抓取開始（含時差，例如 2026-09-01T00:00:00+08:00）",
                                            style={"width": "300px"}),
                                  dcc.Input(id="wiz-api-to", type="text", placeholder="抓取結束（含時差）", style={"width": "220px"})],
                                 className="pg-toolbar"),
                        html.Div([dcc.Input(id="wiz-api-title", type="text", placeholder="資料版本名稱（例如 A 線 9 月 API）",
                                            style={"width": "260px"}),
                                  dcc.Input(id="wiz-api-by", type="text", placeholder="抓取人姓名／工號（必填）")],
                                 className="pg-toolbar"),
                        # P0-11 Q5：勾選框預設隱藏，抓到疑似越過量測極限時才連同提醒出現（照資料管理的做法）
                        dcc.Store(id="wiz-api-range-asked"),
                        html.Div(id="wiz-api-range-box", style={"display": "none"}, children=[
                            dcc.Checklist(id="wiz-api-range", value=[], style={"fontSize": "13px"},
                                          options=[{"label": " 我確認這是儀表量程，不是規格界限", "value": "confirmed"}])]),
                        _btn("抓取並存成資料版本", "wiz-api-pull", style={"marginTop": "6px", "padding": "6px 14px"}),
                        dcc.Loading(html.Div(id="wiz-api-result", role="status", style={"fontSize": "13px", "marginTop": "6px"})),
                    ])]),
                dcc.Dropdown(id="dataset", clearable=False, value=_initial_dataset(), style={"width": "560px", "maxWidth": "100%"},
                             options=[{"label": catalog.describe(d)["title"], "value": d} for d in demo.available_datasets()]),
                html.Div(id="overview", style={"marginTop": "10px", "fontSize": "14px", "color": "#51607a"}),
                # P1-0（使用者裁決 Q2 (a)）：停機門檻不大於這份資料的取樣間隔時，才出現「這條線的停機門檻」欄位；
                # 按「建立模型」時先寫入這條線的設定（留修改紀錄）再建模。沒有衝突時不出現、不使用。
                html.Div(id="wiz-stopgap-box", style={"display": "none"}, children=[
                    html.Div(id="wiz-stopgap-text", style={"fontSize": "13px", "color": "#946200", "margin": "8px 0 4px"}),
                    html.Div([dcc.Input(id="wiz-sg-value", type="number", min=1, max=10080, debounce=True,
                                        placeholder="這條線的停機門檻（分鐘）", style={"width": "190px"}),
                              dcc.Input(id="wiz-sg-actor", type="text", placeholder="修改人姓名／工號（必填）"),
                              dcc.Input(id="wiz-sg-reason", type="text", placeholder="理由（必填，例如依哪份停機紀錄）",
                                        style={"width": "260px"})], className="pg-toolbar")]),
                html.Div("監控的製程參數（預設全選；可只勾要監控的，例如 10 取 7；至少 2 個）：",
                         style={"fontWeight": 500, "marginTop": "12px", "marginBottom": "4px", "fontSize": "14px"}),
                dcc.Checklist(id="feature-sel", options=[], value=[], style={"fontSize": "13px"},
                              labelStyle={"display": "inline-block", "marginRight": "14px", "marginBottom": "2px"}),
                html.Div(id="feature-readout", style={"fontSize": "12px", "color": "#51607a", "marginTop": "4px"}),
            ]),
            html.Div(id="wp2", style={"display": "none"}, children=[
                html.Div("② 挑一段「正常」的資料當健康樣板", style={"fontWeight": 500, "marginBottom": "4px"}),
                html.Div("系統要先看過一段「設備一切正常」的歷史資料，才能學會「正常長怎樣」，之後才抓得出異常。"
                         "不確定就用自動建議——系統會提出統計上較平穩的候選段，仍須核對製程與品質紀錄。",
                         style={"fontSize": "12.5px", "color": "#51607a", "marginBottom": "8px"}),
                dcc.RadioItems(id="golden-mode", value="auto", inline=True,
                               options=[{"label": " 自動建議：穩定優先（預設）", "value": "auto"},
                                        {"label": " 自動建議：長度優先", "value": "auto_long"},
                                        {"label": " 進階：自選連續區間", "value": "range"},
                                        {"label": " 進階：勾選生產批次", "value": "segments"}],
                               style={"marginBottom": "8px", "fontSize": "13px"}),
                # 2026-10 第三步 3b（使用者裁決）：兩種自動建議都讓使用者選，說明差異；不寫「推薦」
                html.Div([
                    html.Div([html.Strong("自動建議：穩定優先（預設）："),
                              "從資料最前面找第一段「沒有漸變、儀表正常」的平穩區間。段落較短，但通常最乾淨。"]),
                    html.Div([html.Strong("自動建議：長度優先："),
                              "從同一個起點開始，把後面相鄰、同產品、同樣平穩的區間接起來，盡量拉長。基準段較長，能涵蓋更多"
                              "正常操作狀態，也較容易達到加強檢查需要的長度；但可能包含好幾種操作狀態，請對照操作紀錄確認整段"
                              "都是正常生產。"]),
                    html.Div("兩者都只是統計建議，不等於品質放行；加強檢查開了也不代表一定能通過驗收。"),
                    # 2026-10 第三步 3e（使用者裁決）：建模方式跟以前不一樣，事先講清楚兩種做法與差別
                    html.Div([html.Strong("建模方式（依資料自動決定，選段後下方會寫出這次用哪一種、為什麼）："),
                              "所選基準段外若有至少 2 段已確認正常的資料可以驗收，就用整段基準建模、誤報改在這些段外資料上"
                              "檢查（整段建模、段外驗收；沒有「基準段前半和後半是否一致」的檢查）；不足 2 段時沿用前後各半"
                              "（前半訓練、後半檢查誤報）。"], id="wiz-method-note",  # G2 V9：自家資料由 _on_dataset 隱藏
                             style=_METHOD_NOTE_SHOWN),
                ], style={"fontSize": "12px", "color": "#51607a", "marginBottom": "8px"}),
                # 2026-10 P1-7（監控設計 §5.2 第②關）：自家資料沒有標準答案，正常基準段要人工確認並留下核對人與依據
                html.Div(id="wiz-confirm-box", style={"display": "none"}, children=[
                    html.Div(_OWN_RULE, style={"fontSize": "12px", "color": "#51607a", "marginBottom": "6px"}),
                    dcc.Checklist(id="wiz-confirm", value=[], style={"fontSize": "13px"},
                                  labelStyle={"display": "block", "margin": "2px 0"},
                                  options=[{"label": " 我確認這段期間是穩態正常生產", "value": "stable"},
                                           {"label": " 我確認這段期間的產品合格（有品質紀錄可查）", "value": "qualified"}]),
                    html.Div([dcc.Input(id="wiz-confirm-actor", type="text", placeholder="核對人姓名／工號（必填）"),
                              dcc.Input(id="wiz-confirm-note", type="text", style={"width": "360px"},
                                        placeholder="依據（必填，例如：9 月品質月報、操作日誌第 12 頁）")],
                             className="pg-toolbar"),
                    # P1-M4 收尾：確認的是「這一段」，改選段會清空（_reset_wiz_confirm）——先講，免得到第④關才發現
                    html.Div("改選段（換選段方式、拉滑桿、重新自動建議；用自動建議時改第③關的每段筆數）會清空這裡的確認，"
                             "請對照新的那一段再確認。", style={"fontSize": "12px", "color": "#51607a", "marginTop": "4px"}),
                ]),
                html.Div(id="gm-range", children=[
                    dcc.RangeSlider(id="golden-range", min=0, max=1500, value=[0, 600], allowCross=False,
                                    tooltip={"placement": "bottom", "always_visible": True}),
                ]),
                html.Div(id="gm-segments", style={"display": "none"}, children=[
                    html.Div("勾選代表「A 正常」的 campaign（可多選/非連續）：",
                             style={"fontSize": "13px", "color": "#51607a", "marginBottom": "4px"}),
                    dcc.Checklist(id="golden-segs", options=[], value=[],
                                  style={"fontSize": "13px"}, labelStyle={"display": "block", "margin": "2px 0"}),
                ]),
                html.Div(id="gm-auto", children=[
                    # A4b N8：不論有沒有建議都成立的說明（原「系統已提出平穩候選段」綠字，算不出來時互相矛盾）
                    html.Div("自動建議的結果寫在下方（自家資料另寫期間與產品；算不出來時寫原因與改用的方法）。請先核對操作與"
                             "品質紀錄；本流程的自動選段不等於品質放行。", style={"fontSize": "13px", "color": "#51607a"}),
                    _btn("重新自動挑選", "btn-auto-golden", style={"marginTop": "6px", "padding": "6px 14px"}),
                ]),
                html.Div(id="golden-readout", style={"fontSize": "13px", "color": _OK, "marginTop": "8px"}),
                html.Div([_btn("試算加強檢查會不會開", "btn-fwer-preview", style={"marginTop": "6px", "padding": "6px 14px"}),
                          dcc.Loading(html.Div(id="fwer-preview-result", style={"fontSize": "13px", "marginTop": "4px"}))]),
                html.Div("下圖：標準化偏離度（越高＝越偏離全域平均，用來看資料長相）；色帶＝campaign；綠框＝已選 golden。",
                         style={"fontSize": "12px", "color": "#94a3b8", "marginTop": "8px"}),
                dcc.Loading(dcc.Graph(id="golden-preview", config={**wb.GRAPH_CONFIG, "displayModeBar": False})),
            ]),
            html.Div(id="wp3", style={"display": "none"}, children=[
                html.Div("③ 設定評分窗長", style={"fontWeight": 500, "marginBottom": "10px"}),
                html.Div("結果會重播資料源全程，包含基準與後續資料。窗長以資料筆數計，不是分鐘；此頁沒有獨立的測試起訖設定。",
                         style={"fontSize": "13px", "color": "#51607a", "marginBottom": "10px"}),
                html.Label("每窗資料筆數：", style={"marginRight": "8px"}),
                dcc.Input(id="window", type="number", value=60, min=10, step=10, style={"width": "100px"}),
                html.Span(id="window-time", style={"marginLeft": "8px", "fontSize": "13px", "color": "#51607a"}),
            ]),
            html.Div(id="wp4", style={"display": "none"}, children=[
                html.Div("④ 建立模型並自動驗收", style={"fontWeight": 500, "marginBottom": "10px"}),
                _btn("建立模型", "btn-build", primary=True),
                dcc.Loading(html.Div(id="build-result", style={"marginTop": "12px", "fontSize": "14px"})),
                # 2026-10 第三步 3c：啟用區（依目前設定即時重算；設定或登錄改變時重畫）
                html.Div(id="wizard-activate", style={"marginTop": "12px", "fontSize": "14px"}),
                html.Div(id="wizard-activate-feedback", role="status"),
            ]),
            html.Div(id="wp5", style={"display": "none"}, children=[
                html.Div("⑤ 完成", style={"fontWeight": 500, "marginBottom": "8px"}),
                # 3e 驗證者：文字依這個版本目前的狀態（待啟用／已啟用為現役）由 _wizard_done 重畫
                html.Div(_DONE_PENDING_TEXT, id="wp5-text",
                         style={"fontSize": "14px", "color": "#51607a", "marginBottom": "12px"}),
                # P1-M5（監控設計 §9.5）：之後的新資料從哪裡來——資料來源卡（收資料與評分分兩行）
                html.Div(id="wizard-source", style={"marginBottom": "12px"}),
                _btn("查看健康指標 →", "go-results", primary=True),
            ]),
        ], style={"minHeight": "180px", "margin": "12px 0"}),
        html.Div(id="legacy-navmsg", className="pg-inline-feedback", role="status"),
        html.Div(style={"display": "flex", "justifyContent": "space-between"}, children=[
            _btn("← 上一關", "btn-back"), _btn("下一關 →", "btn-next"),
        ]),
    ]


def _results_view():
    """產線頁下方的「完整趨勢與逐段證據」（畫面流程定稿 L1：原「異常證據」整頁的元件合併進產線頁，「← 製程監控」移除；
    回上一層用產線頁上方的「← 全部製程」）。"""
    return [
        html.Div([html.H3("完整趨勢與逐段證據", style={"margin": "0 0 4px", "fontWeight": 500}),
                  html.Div("核對資料時間與量測，再點時間線上的點，看那一段的參數與品質量測。", className="pg-help")],
                 style={"borderTop": "1px solid #e3e8ef", "marginTop": "16px", "paddingTop": "12px"}),
        _LEGEND,
        dcc.Loading(html.Div(id="run-status", style={"margin": "8px 0", "fontSize": "18px", "fontWeight": 500})),
        html.Div([_btn("立即檢查這條線", "monitor-check"), html.Div(id="monitor-check-result", role="status")],
                 className="pg-actions"),
        html.Details([html.Summary("判讀顯示與門檻試算（選用）"),
            dcc.RadioItems(id="role-sel", value="operator", inline=True, options=[
                {"label": " 操作指引", "value": "operator"}, {"label": " 工程師指標", "value": "engineer"}]),
            html.P("只切換下方點選時間窗的詳情。門檻試算不會改變模型告警或待辦。", className="pg-help"),
        html.Div(style={"display": "flex", "alignItems": "center", "gap": "10px", "margin": "4px 0"}, children=[
            html.Span("告警門檻試算：", style={"fontSize": "13px", "color": "#51607a", "whiteSpace": "nowrap"}),
            html.Div(style={"flex": "1"}, children=[
                dcc.Slider(id="hi-thr", min=0.3, max=0.9, step=0.05, value=0.6,
                           marks={0.3: "0.3", 0.6: "0.6", 0.9: "0.9"}, tooltip={"placement": "bottom"},
                           updatemode="mouseup")]),
        ]),
        html.Div(id="thr-readout", style={"fontSize": "13px", "color": "#51607a", "marginBottom": "4px"}),
        ], className="pg-optional-tools"),
        dcc.Loading(dcc.Graph(id="timeline", config=wb.GRAPH_CONFIG)),
        dcc.Loading(dcc.Graph(id="ymap", config=wb.GRAPH_CONFIG)),
        html.P("點選時間線上的點，查看該時段的偏移參數、預測品質與實際量測。參數排行是查核線索，不能直接當成調整設備的指令。",
               style={"color": "#51607a", "fontSize": "13px"}),
        _btn("匯出時間線 CSV", "btn-export-timeline"),
        html.Div(id="export-timeline-status", className="pg-help"),
        dcc.Loading(html.Div(id="window-detail")),
    ]


def _events_view():
    return [
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.Div([html.H2("待辦與處置紀錄", style={"margin": "0 0 4px", "fontWeight": 500}),
                      html.Div("優先處理高嚴重度與未認領事件，保留每次確認結果。",
                               style={"color": "#51607a", "fontSize": "14px"})]),
            html.Div([_btn("匯出事件 CSV", "btn-export-incidents", style={"marginRight": "8px"}),
                      _btn("← 製程監控", "btn-events-home")]),
        ]),
        html.Div(style={"margin": "10px 0"}, children=[
            html.Label("操作者（記入稽核軌跡）：", style={"fontSize": "13px", "color": "#51607a"}),
            dcc.Input(id="event-actor", type="text", placeholder="姓名 / 工號",
                      style={"width": "200px", "marginLeft": "8px"}),
            html.Span("　處置記錄與原因填在各事件卡上，再按「記錄並關案」；已關案的可填理由後按「重開此待辦」。", className="pg-help"),
        ]),
        # G2 V11：「效益估算設定」輸入框改了畫面沒有任何變化（死路，報告 ux T8、U8(d)）→ 先拿掉，P2-5 接回數字時再放回
        html.Div(style={"margin": "10px 0"}, children=[
            html.Label("篩選狀態：", style={"fontSize": "13px", "color": "#51607a"}),
            dcc.Dropdown(id="evt-filter", value="active", clearable=False,
                         options=[{"label": "待處理（含認領中）", "value": "active"}, {"label": "全部紀錄", "value": "all"},
                                  {"label": "待認領", "value": "open"}, {"label": "處理中", "value": "ack"}, {"label": "已關閉", "value": "closed"}],
                         style={"width": "160px", "display": "inline-block", "marginLeft": "8px", "verticalAlign": "middle"}),
        ]),
        dcc.Store(id="evt-product"),
        html.Div([dcc.Input(id="evt-query", type="text", placeholder="搜尋事件編號、產線或偏移參數", debounce=True),
                  html.Div(id="evt-scope"), wb.button("顯示全部產線", "evt-clear")], className="pg-toolbar"),
        html.Div(id="event-feedback", role="status", **{"aria-live": "polite"}),
        dcc.Store(id="event-focus"),
        dcc.Store(id="evt-card-scroll"),  # L3：「回到卡片」clientside callback 的輸出（只捲畫面）
        dcc.Loading(html.Div(id="event-evidence", role="region", tabIndex=-1, **{"aria-label": "事件異常證據"})),
        dcc.Loading(html.Div(id="events-body")),
    ]


def _history_view():
    return [
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.Div([html.H2("製程歷史 / 稽核", style={"margin": "0 0 4px", "fontWeight": 500}),
                      html.Div("模型版本、驗收快照、稽核 log、服役期事件（已軟刪除製程可在此還原）",
                               style={"color": "#51607a", "fontSize": "14px"})]),
            # L4（§2.7）：「← 監控設定」（btn-hist-home）拿掉——分頁列與瀏覽器上一頁取代它（L2 過渡期到此為止）
        ]),
        html.Div(id="history-activate-feedback", role="status"),
        html.Div(id="history-rollback-feedback", role="status"),  # A7：退回上一個啟用過的版本的結果
        dcc.Store(id="hist-step-scroll"),  # L4：步驟條「去啟用」clientside callback 的輸出（只捲畫面）
        dcc.Loading(html.Div(id="history-body", style={"marginTop": "12px"})),
    ]


_SEG_STATS = ["mean", "std", "min", "max", "range", "median"]


def _segview_view():
    """段分析（可解釋視圖）：兩 step——① 段定義（method）② [參數×統計] 偏離視覺化。非告警（is_advisory）。"""
    return [
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.Div([html.H2("比較歷史時段的差異", style={"margin": "0 0 4px", "fontWeight": 500}),
                      html.Div("選資料與比較方法，再看參數曲線及差異排序。",
                               style={"color": "#51607a", "fontSize": "14px"})]),
            _btn("← 歷史分析", "btn-segview-home"),
        ]),
        html.Div("⚠ 此頁為可解釋視圖、非告警。逐參數段統計對「保邊際、破相關」型隱性飄移天生鈍——主訊號仍看健康指標(L2 "
                 "SPE)。偏離排序已做 Holm 多重比較校正；落在雜訊帶內＝統計上與 golden 無異，勿當告警依據。",
                 style={"background": "#fff7ed", "color": "#9a3412", "border": "1px solid #fed7aa",
                        "borderRadius": "10px", "padding": "10px 14px", "fontSize": "13px", "margin": "12px 0"}),
        html.Div(_card([
            html.Div("① 段定義", style={"fontWeight": 500, "marginBottom": "8px"}),
            html.Div(style={"display": "flex", "gap": "20px", "flexWrap": "wrap", "alignItems": "center"}, children=[
                html.Div([html.Label("資料源：", style={"fontSize": "13px", "marginRight": "6px"}),
                          dcc.Dropdown(id="seg-dataset", clearable=False, value="tep_tp", style={"width": "240px",
                                       "display": "inline-block", "verticalAlign": "middle"},
                                       options=[{"label": catalog.describe(d)["title"], "value": d}
                                                for d in demo.available_datasets()])]),
                html.Div([html.Label("分段法：", style={"fontSize": "13px", "marginRight": "6px"}),
                          dcc.RadioItems(id="seg-method", value="trim", inline=True,
                                         options=[{"label": " 去頭尾取中間 (trim)", "value": "trim"},
                                                  {"label": " 穩態偵測 (ssd)", "value": "ssd"},
                                                  {"label": " 小波高頻 (wavelet)", "value": "wavelet"}],
                                         style={"display": "inline-block", "fontSize": "13px"})]),
            ]),
            html.Div("② 選 [參數 × 統計]（比較 golden vs 比較區／drift 段）",
                     style={"fontWeight": 500, "margin": "14px 0 8px"}),
            html.Div("監控參數（預設全選）：", style={"fontSize": "13px", "color": "#51607a", "marginBottom": "4px"}),
            dcc.Checklist(id="seg-params", options=[], value=[], style={"fontSize": "13px"},
                          labelStyle={"display": "inline-block", "marginRight": "14px"}),
            html.Div("統計量（min/max/range 於段長接近 golden 時樣本不足→標 NaN，屬誠實邊界）：",
                     style={"fontSize": "13px", "color": "#51607a", "margin": "8px 0 4px"}),
            dcc.Checklist(id="seg-stats", value=_SEG_STATS,
                          options=[{"label": " " + s, "value": s} for s in _SEG_STATS],
                          style={"fontSize": "13px"}, labelStyle={"display": "inline-block", "marginRight": "14px"}),
            _btn("分析", "btn-segview-run", primary=True, style={"marginTop": "12px"}),
        ], style={"margin": "12px 0"}), id="segview-form"),
        dcc.Loading(html.Div(id="segview-status", style={"fontSize": "13px", "color": "#51607a", "margin": "8px 0"})),
        dcc.Loading(dcc.Graph(id="segview-fig", config={**wb.GRAPH_CONFIG, "displayModeBar": False})),
        dcc.Loading(html.Div(id="segview-table", style={"marginTop": "8px"})),
    ]


# 初始填入各屏內容（依 id 對應，避免索引脆弱）
_VIEWS = {"scr-home": _home_view, "scr-wizard": _wizard_view, "scr-fleet": lambda: _fleet.layout() + _results_view(),
          "scr-events": _events_view, "scr-history": _history_view, "scr-segview": _segview_view,
          "scr-settings": _settings_view, "scr-analysis": _analysis_view}
for _child in app.layout.children:
    if getattr(_child, "id", None) in _VIEWS:
        _child.children = _VIEWS[_child.id]()


# ---------- 路由與步進 ----------
@app.callback(Output("screen", "data"),
              Input("nav-home", "n_clicks"),
              Input("btn-events-home", "n_clicks"), Input("nav-analysis", "n_clicks"),
              Input('nav-data', 'n_clicks'),
              Input("nav-segview", "n_clicks"), Input("btn-segview-home", "n_clicks"),
              Input("home-build-batch", "n_clicks"), Input("settings-resume", "n_clicks"),
              Input('bq-advanced', 'n_clicks'), Input('bw-quick', 'n_clicks'),
              Input("btn-fleet-home", "n_clicks"),
              Input("nav-batchaudit", "n_clicks"),  # 2026-11 AF7：「歷史分析」→ 審查頁（畫面叫「驗證」）
              prevent_initial_call=True)
def _route(*_):
    t = ctx.triggered_id
    return {"nav-home": "home",
            "nav-analysis": "analysis", "btn-events-home": "home",
            'nav-data': 'data',
            "nav-segview": "segview", "btn-segview-home": "analysis", "home-build-batch": "batchquick",
            "settings-resume": "wizard",
            'bq-advanced': 'batchwiz', 'bw-quick': 'batchquick',
            "btn-fleet-home": "home", "nav-batchaudit": "batchaudit"}.get(t, no_update)


@app.callback(Output("screen", "data", allow_duplicate=True), Output("fleet-line", "data", allow_duplicate=True),
              Output("bundle-store", "data", allow_duplicate=True),
              Input({"type": "ui-line", "pid": ALL}, "n_clicks"), Input({"type": "line-tab", "pid": ALL}, "n_clicks"),
              State("bundle-store", "data"), prevent_initial_call=True)
def _open_line(clicks, tabs=None, bundle=None):
    """首頁 → 產線頁（L1：一併帶這條線下方完整趨勢的 bundle；與目前相同就不寫 bundle-store，回到同一條線不重算）。
    L2：產線頁分頁列的「趨勢與異常」（line-tab）也走這裡。重新掛載的按鈕（值 0）不是點擊。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value"):
        return no_update, no_update, no_update
    if not any((tabs if t.get("type") == "line-tab" else clicks) or []):
        return no_update, no_update, no_update
    new = _fleet.line_bundle(_REGISTRY, _MODELS_DIR, _DATA_DIR, t["pid"])
    return "fleet", t["pid"], (no_update if new == bundle else new)


@app.callback(Output("screen", "data", allow_duplicate=True), Output("settings-focus", "data"),
              Output("settings-search", "value"), Output("policy-line-focus", "data"),
              Input("nav-settings", "n_clicks"), Input("home-setup", "n_clicks"),
              Input({"type": "ui-config", "pid": ALL, "source": ALL}, "n_clicks"), Input("settings-clear", "n_clicks"),
              prevent_initial_call=True)
def _open_settings(_nav, _home, clicks, _clear, triggered=None):
    """P1-0：source 以 'stopgap' 開頭（「設定這條線的停機門檻」按鈕、清單的「改」；每個位置後綴不同，見
    wb.stop_gap_button_source）另把 policy-line-focus 設成這條線，判斷規則區塊預選它並捲動到「各產線的停機門檻」。
    triggered 供單元測試直接呼叫。"""
    t = triggered or ctx.triggered_id
    if triggered is None and (not ctx.triggered or not ctx.triggered[0].get("value")):
        return (no_update,) * 4
    pid = (t.get("pid") or None) if isinstance(t, dict) else None
    focus = pid if isinstance(t, dict) and str(t.get("source") or "").startswith("stopgap") else None
    return "settings", pid, "", focus


def _registered_process_active(context):
    pid = (context or {}).get("process_id")
    if not pid:
        return True
    try:
        return not AssetStore(_REGISTRY).get_process(pid)["deleted"]
    except (KeyError, OSError, ValueError):
        return False


def _workspace_head(context):
    from health_index.deploy.replay_workspace import ReplayWorkspace
    pid = (context or {}).get('process_id')
    try:
        return ReplayWorkspace(_DATA_DIR).head(_REGISTRY, pid) if pid else None
    except ValueError as exc:  # 使用版本無法判斷：一律走「已綁定」路徑明講，不退回舊模型、不開事件
        return {'unresolved': str(exc)}


def _workspace_result(context):
    from health_index.deploy.replay_workspace import ReplayWorkspace
    from frontend.replay_workspace import bound_panel
    pid = context['process_id']
    try:
        view = ReplayWorkspace(_DATA_DIR).current(_REGISTRY, pid)
        note = html.P(wb.REENTRY_WORKSPACE_NOTE, className='pg-help')  # P1-6（A2，§8.6）：封存證據不判定換線回來
        return html.Div([bound_panel(view, pid), note]), go.Figure(), go.Figure(), {'binding_id': view['binding']['id']}
    except Exception as exc:
        return wb.notice('使用版本無法讀取', f'{str(exc).rstrip("。")}。請到資料管理的「驗證與使用版本」檢查或回退。', 'unknown'), go.Figure(), go.Figure(), []


def _live_view(context):
    """異常證據頁的即時線（P1-M6，監控設計 §9.3）：這條線綁了資料來源、有現役模型或套用版本 → 回傳
    ``{process, view（monitor.line_view(points=True)）}``；其餘（含已刪除、讀不到）→ None（走原本的頁面）。"""
    from health_index.deploy import monitor
    pid = (context or {}).get("process_id")
    if not pid:
        return None
    try:
        store = AssetStore(_REGISTRY)
        p = store.get_process(pid)
        if p.get("deleted") or not p.get("created_at"):
            return None
        if store.current_model(pid) is None and not _workspace_head(context):
            return None
        if not demo._bound_to_source(_DATA_DIR, p):
            return None
        return {"process": p, "view": monitor.line_view(_DATA_DIR, policy.line_ref(p), points=True,
                                                        registry_path=_REGISTRY)}
    except (KeyError, ValueError, OSError):
        return None


def _live_result(bundle, live):
    """即時線的證據頁（§9.3）：時間線＝自動監控已存的分數（最近 30 天的資料時間）；頁首註明資料來源是即時資料流；點窗
    下鑽用資料流本身（``st-<資料流>``）。這一頁不開待辦（D-24）。"""
    p, view = live["process"], live["view"]
    stream, body = view.get("stream"), view.get("line") or {}
    title = bundle.get("display_name") or p.get("display_name") or p["id"]
    src = ((body.get("source") or {}).get("spec") or {}).get("title") or "綁定的資料來源"
    head = wb.notice("資料來源：" + f"{src}（即時資料流）",
                     "首頁與產線頁讀同一份自動監控已存的分數；點時間線上的點，用資料流本身的資料下鑽。", "info")
    if not stream or not stream["points"]:
        why = [html.Div(n, style={"color": "#b26a00", "fontSize": "13px"}) for n in body.get("notices") or []]
        return (html.Div([head, wb.notice("即時資料還沒有評分", f"{title} 綁了資料來源，這一頁顯示自動監控對收進來的新資料的"
                                         "評分；自動監控還沒有評過這條線（原因見下方）。", "unknown"), *why,
                          _monitor_notice(p["id"])]),
                go.Figure(), go.Figure(), [])
    marks = {(m.get("start"), m.get("ts")): m.get("text") for m in stream.get("marks") or []}
    pts = []
    for x in stream["points"]:
        if x.get("status") == "not_applicable":
            continue
        q = {**x, "ts_local": _chart_time(x.get("start_ts"))}  # P1-6 B：固定台灣時間牆鐘（與起點標註同口徑）
        if (x.get("start"), x.get("ts")) in marks:
            q["epoch_mark"] = marks[(x.get("start"), x.get("ts"))]
        pts.append(q)
    last = pts[-1] if pts else None
    from health_index.deploy import monitor
    try:
        interval = float(policy.read(_DATA_DIR)["values"]["monitor_interval_minutes"]["value"])
    except policy.PolicyUnreadable:
        interval = None
    asset = monitor.stream_asset(body, interval=interval)  # 與首頁燈號同一個判斷（含「過期」）
    verdict = {"alarm": "需要確認（持續告警）", "healthy": "未觸發告警", "stale": "過期（自動監控未更新）"}.get(
        asset["status"], "無法判斷")
    if asset.get("pending"):
        verdict = "待確認：最後一段單次超標"
    msg = f"{title}：最後一段 {verdict}（資料時間 {wb.shown_time(last.get('end_ts')) if last else '未提供'}）"
    color = _BAD if asset["status"] == "alarm" else (_OK if asset["status"] == "healthy" and not asset.get("pending")
                                                    else "#b26a00")
    outage = asset.get("data_outage")  # GAP-R1.1.2.3：停送中現在的狀態未知（灰，與產線頁上方同一句、同一色）
    if outage:
        msg = f"{title}：" + monitor.outage_text(outage, kind="headline", evidence_time=asset.get("evidence_time"),
                                                fmt=wb.shown_time)
        color = _fleet._STATUS["data_unavailable"][1]
    reason = (monitor.outage_text(outage, kind="reason", fmt=wb.shown_time) if outage
              else asset.get("unavailable_reason"))
    alarmed = [x for x in pts if x.get("persisted_alarm")]
    worst = min(alarmed, key=lambda x: x["health_index"]) if alarmed else None
    worst_line = html.Div(f"② 最嚴重：{wb.shown_time(worst.get('start_ts'))} 起的一段　主因 "
                          f"{(worst.get('top') or [['(見窗下鑽)']])[0][0]}　健康 {wb.hi3(worst['health_index'])}　可信 "
                          f"{worst.get('confidence')}（點下方時間線該紅點看完整肇因與製程參數）",
                          style={"color": _BAD, "fontSize": "13px", "marginTop": "4px"}) if worst else None
    rt = {"window": stream.get("window"), "persistence_k": stream.get("persistence_k"),
          "stop_gap_minutes": stream.get("stop_gap_minutes"), "stop_gap_source": stream.get("stop_gap_source"),
          "days": stream.get("days"),
          **{k: stream[k] for k in ("reentries", "reentry_evidence", "reentry_unavailable", "reentry_unknown",
                                    "reentry_truncated", "reentry_error") if k in stream}}
    rec = _bundle_model(bundle) or {}
    status = html.Div([
        head,
        html.Div("① 健康指標（即時資料流）", style={"color": "#94a3b8", "fontSize": "12px"}),
        html.Span(msg, style={"color": color}),
        html.Div(f"顯示最近 {stream.get('days')} 天的資料，共 {len(pts)} 段（其中 {len(alarmed)} 段持續告警）；"
                 "每段由當時的模型版本與停機門檻評分，換模型／改門檻處有標註。"
                 + (f"另有 {len(stream['points']) - len(pts)} 段跨換線／停機或屬於模型不適用的產品、非穩態，未評分。"
                    if len(stream["points"]) > len(pts) else ""), className="pg-help"),
        html.Div(reason, style={"color": "#b26a00", "fontSize": "13px"}) if reason else None,
        # 自動監控這條線的提醒（無法判讀的位置、還有幾段等評分、資料停止更新…；Q-M3「下一段照常評分」要看得到）
        *[html.Div(n, style={"color": "#b26a00", "fontSize": "13px"}) for n in body.get("notices") or []],
        _unverified_notice(bundle),
        _monitor_notice(p["id"]),
        *wb.timeline_notes(rt),
        worst_line,
        # P1-6 B：即時線的換線回來判定（自動監控評分時記下的原因；待辦欄同靜態線）
        wb.reentry_block(rt, stream=True, **wb.reentry_model_flags(rec, _current_criteria(rec.get("acceptance"))[0]),
                         **_reentry_todo_args({"line": policy.line_ref(p), "unbound": False})),
        # L1：「前往此製程的告警待辦」移除（產線頁的「待辦」分頁取代）
    ])
    return status, _timeline_fig(pts, 0.6), go.Figure(), pts


@app.callback(Output("settings-resume", "disabled"), Input("wiz-proc", "data"),
              Input("registry-refresh", "data"), Input("wizard-bundle", "data"))
def _resume_ready(process, _refresh=0, bundle=None):
    return not bool(process) or not _registered_process_active(process) or not _registered_process_active(bundle)


@app.callback(Output("bundle-store", "data", allow_duplicate=True), Output("screen", "data", allow_duplicate=True),
              Output("fleet-line", "data", allow_duplicate=True),
              Input("go-results", "n_clicks"), State("wizard-bundle", "data"), prevent_initial_call=True)
def _built_results(clicks, bundle):
    """精靈第⑤關「查看健康指標」（L1 §2.2）：到這條線的產線頁，下方完整趨勢用剛建好的版本試算（證據區標題寫「待啟用
    vN 的試算」）；上方摘要仍是現役。同頁換線再換回就回到現役（_fleet_select 依登錄重算 bundle）。"""
    if not clicks or not (bundle or {}).get("bundle_path") or not _registered_process_active(bundle):
        return no_update, no_update, no_update
    return bundle, "fleet", bundle.get("process_id")
# L1：原 _open_model（「查看異常證據與完整趨勢」）移除——沒有另一頁可去；它的本體搬到 fleet.line_bundle


@app.callback(Output("wiz-proc", "data"), Output("screen", "data", allow_duplicate=True),
              Output("wstep", "data", allow_duplicate=True),
              Input("btn-new", "n_clicks"), Input({"type": "build-cta", "pid": ALL}, "n_clicks"),
              Input("dm-build-first", "n_clicks"), State("dm-snapshot", "value"),
              prevent_initial_call=True)
def _enter_wizard(_new, _cta, _first=None, snapshot_id=None):
    """進精靈：btn-new＝全新製程（可命名/選源）；build-cta＝為既有製程建模/更換（資料源鎖定）；
    dm-build-first（2026-10 P1-7）＝資料管理「建連續監控的第一個基準（只看製程參數）」（AF3 前叫「用這份資料建第一個基準」）：全新製程、第①關預先選好這份資料版本（第 1 個機台，
    有多個機台時可在下拉選單改選）。
    2026-11 D2（W1b §3.8）：合併的或超過 10 萬列的資料版本這一版只能建品質模型，伺服器端也擋（按鈕在瀏覽器停用之前那一下按得到；_wiz_source 的 bound
    分支不管選項有沒有標 disabled 都會選上）。"""
    t = ctx.triggered_id
    if not ctx.triggered or not ctx.triggered[0].get("value"):
        return no_update, no_update, no_update
    if t == "btn-new":
        return {"mode": "new"}, "wizard", 1
    if t == "dm-build-first":
        if not snapshot_id:
            return no_update, no_update, no_update
        if _wsd.quality_only_reason(snapshot_id, _DATA_DIR):
            return no_update, no_update, no_update
        return {"mode": "new", "preset": _wsd.dataset_name(snapshot_id, 1)}, "wizard", 1
    if not isinstance(t, dict) or not any(c for c in (_cta or []) if c):
        return no_update, no_update, no_update
    return _build_entry(t["pid"])


def _build_entry(pid):
    """為既有製程建模／更換（build-cta；L4 步驟條「去建第一個模型」共用）→ (wiz-proc, screen, wstep)。"""
    try:
        p = AssetStore(_REGISTRY).get_process(pid)
    except ValueError:  # 登錄讀不到：競態下的保底
        return no_update, no_update, no_update
    if _workspace_head({'process_id': pid}):
        return no_update, 'data', no_update
    return ({"mode": "build", "process_id": pid, "dataset": p["dataset"], "display_name": p["display_name"]},
            "wizard", 1)


@app.callback(Output("screen", "data", allow_duplicate=True), Output("dm-action", "value", allow_duplicate=True),
              Output("rv-process", "options", allow_duplicate=True), Output("rv-process", "value", allow_duplicate=True),
              Output("dm-model", "options", allow_duplicate=True),
              Output("dm-model", "value", allow_duplicate=True), Output("wiz-proc", "data", allow_duplicate=True),
              Output("wstep", "data", allow_duplicate=True),
              Input({"type": "ui-step", "pid": ALL, "step": ALL}, "n_clicks"), prevent_initial_call=True)
def _open_step(clicks):
    """「模型與版本」分頁的步驟條（畫面流程定稿 L4 §2.7）：每一步帶著這條線過去，不用重選。
    檢查 → 資料管理「用原模型檢查」並預選現役模型（選項與值同一次送出：Dash 4 的下拉選單在選項還沒到時會把值清掉；
    讀不到模型名冊或現役不在選項裡就只切模式）；建候選、比較 → 「建立候選並比較」；驗證、回退 → 「驗證與使用版本」並選好
    這條線（同 ui-validation：產線選項與值同一次送出；登錄讀不到就只切模式）；去建第一個模型 → 建模精靈（同 build-cta）；
    去啟用（不能啟用時按鈕寫「看 vN 為什麼還不能啟用」）→ 不換頁（clientside 捲到版本表）；去退回 vN（A7）→ 不換頁
    （clientside 捲到退回區）。重新掛載的按鈕（值 0）不是點擊。"""
    t = ctx.triggered_id
    none = (no_update,) * 8
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not any(c for c in (clicks or []) if c):
        return none
    pid, step = t["pid"], t.get("step")
    if step == "check":
        options = value = no_update
        try:
            cur = AssetStore(_REGISTRY).get_process(pid).get("current_model_id")
            from health_index.deploy.data_workspace import read_model_catalog
            choices = _dw.model_options(read_model_catalog(_REGISTRY, _MODELS_DIR))
            if cur and any(o["value"] == cur and not o.get("disabled") for o in choices):
                options, value = choices, cur
        except (OSError, KeyError, TypeError, ValueError):
            pass
        return "data", "check", no_update, no_update, options, value, no_update, no_update
    if step in ("candidate", "compare"):
        return "data", "candidate", no_update, no_update, no_update, no_update, no_update, no_update
    if step in ("validate", "rollback"):
        from frontend.replay_workspace import process_options
        try:
            procs, proc = process_options(_REGISTRY), pid
        except (OSError, ValueError):
            procs = proc = no_update
        return "data", "validate", procs, proc, no_update, no_update, no_update, no_update
    if step == "build":
        wiz, screen, wstep = _build_entry(pid)
        return screen, no_update, no_update, no_update, no_update, no_update, wiz, wstep
    return none


# L4：步驟條「去啟用 vN」——啟用就在這一頁下方的版本表，只捲過去（不換頁、不推歷史）；輸出寫到一個沒有人讀的 Store。
# A7：「去退回 vN」同樣只捲到版本表上方的退回區（hist-revert）。
app.clientside_callback("""function(clicks) {
    var cc = (window.dash_clientside || {}).callback_context || {};
    var t = (cc.triggered || [])[0];
    if (!t || !t.value) return window.dash_clientside.no_update;
    var id = JSON.parse(t.prop_id.slice(0, t.prop_id.lastIndexOf('.')));
    if (id.step !== 'activate' && id.step !== 'revert') return window.dash_clientside.no_update;
    var el = document.getElementById(id.step === 'revert' ? 'hist-revert' : 'hist-versions');
    if (el) { el.scrollIntoView({block: 'start'}); }
    return window.dash_clientside.no_update;
}""", Output("hist-step-scroll", "data"), Input({"type": "ui-step", "pid": ALL, "step": ALL}, "n_clicks"),
                        prevent_initial_call=True)


@app.callback(Output("hist-proc", "data"), Output("screen", "data", allow_duplicate=True),
              Input({"type": "hist-cta", "pid": ALL}, "n_clicks"),
              Input({"type": "ui-history", "pid": ALL, "source": ALL}, "n_clicks"), prevent_initial_call=True)
def _enter_history(clicks, _home=None):
    """點製程卡「歷史」→ 進歷史/稽核頁（含已軟刪除製程的還原入口）。首頁只有待啟用版本的線（3c）也從這裡進。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not (any(clicks or []) or any(_home or [])):
        return no_update, no_update
    return t["pid"], "history"


@app.callback(Output("wstep", "data"), Output("legacy-navmsg", "children"),
              Input("btn-next", "n_clicks"), Input("btn-back", "n_clicks"),
              State("wstep", "data"), State("wizard-bundle", "data"), State("feature-sel", "value"),
              prevent_initial_call=True)
def _wstep(_nx, _bk, cur, bundle=None, features=None):
    if ctx.triggered_id == "btn-next":
        return wb.legacy_next(cur or 1, bundle, features)
    return max(1, (cur or 1) - 1), ""


@app.callback(Output("dataset", "value"), Output("dataset", "disabled"), Output("wiz-name", "style"),
              Output("wiz-bind-info", "children"), Output("wiz-source", "value"), Output("wiz-source-box", "style"),
              Input("wiz-proc", "data"), Input("wiz-created", "data"),
              prevent_initial_call=True)
def _wiz_bind(wp, created=None, triggered=None):
    """精靈綁定：全新製程→可命名/自選源；為既有製程建模/更換→資料源鎖定、隱藏命名（重建基準語意）。

    P0 收尾：全新製程在這次精靈裡已經建立過（wiz-created）時，同樣鎖定資料源、隱藏命名，並寫明再按「建立模型」會在
    這條製程新增版本（不另開同名產線）。資料源只改 disabled、不重設值（重設會觸發重新載入、清掉已選的基準段）。

    P1-7：資料源一律顯示標題（自家資料不印內部名稱）；資料來源選擇（示範／資料管理的資料版本）只在全新製程時出現，
    從資料管理「建連續監控的第一個基準（只看製程參數）」進來時預先選「資料管理的資料版本」。

    畫面流程定稿 G3（§4.2 收回後；第 1 輪驗證者）：建模失敗、產線被收回時 wiz-created 變成只記嘗試次數（沒有
    process_id）。這不是「剛進精靈」：只解除鎖定、顯示命名欄；資料源與資料來源都不重設（重設成同一個值，Dash 照樣連鎖
    重跑 _on_dataset 等，會清掉第②、③關的選擇與人工確認、蓋掉失敗原因——違反裁決 Q2「不用重選」）。"""
    if triggered is None:
        try:
            triggered = ctx.triggered_id
        except MissingCallbackContextException:  # 不在 callback 裡（直接呼叫）：沒有觸發者，依 wiz-created 內容判斷
            triggered = None
    taken_back = (bool(created) and not created.get("process_id") and "attempts" in created
                  and triggered != "wiz-proc")
    name_show = {"width": "320px", "marginBottom": "8px", "display": "block"}
    shown, hidden = {"display": "block"}, {"display": "none"}
    hits = storage.inspect(_storage_ctx()).blocks("registry_write")  # P0-3：第 1 關就說，不要走到第 4 關才失敗
    paused = html.Div("⛔ 系統已暫停新增與建模：" + "；".join(dict.fromkeys(i.title.rstrip("。") for i in hits)) + "。",
                      style={"color": _BAD, "fontWeight": 500, "marginBottom": "4px"}) if hits else None
    if (not wp or wp.get("mode") == "new") and (created or {}).get("process_id"):
        info = (f"這次精靈已建立製程「{created['display_name']}」（資料源 {wb.dataset_title(created['dataset'])}，已鎖定）。"
                "再按「建立模型」會在這條製程新增版本，不會另開一條；要建立另一條產線，請回首頁按「新增製程」。")
        return no_update, True, {"display": "none"}, [paused, info] if paused else info, no_update, hidden
    if not wp or wp.get("mode") == "new":
        info = "新製程：命名並選擇資料來源，建立後加入製程監控，可回播歷史資料。"
        # TF-2 (d)：試用包沒有示範資料時，預設改選「資料管理裡的資料版本」（收回時照舊不重設，G3）
        own_first = _wsd.is_own((wp or {}).get("preset")) or not demo.demo_data_ready()
        source = "workspace" if own_first and not taken_back else no_update
        return no_update, False, name_show, [paused, info] if paused else info, source, shown
    info = (f"為製程「{wp['display_name']}」建立／更換模型 · 資料源 {wb.dataset_title(wp['dataset'])}（鎖定）。"
            "更換＝以新黃金段建立新的待啟用版本；啟用為現役之前，首頁仍用目前的版本，啟用後舊版轉為歷史版本。")
    source = "workspace" if _wsd.is_own(wp["dataset"]) else "demo"
    return wp["dataset"], True, {"display": "none"}, [paused, info] if paused else info, source, hidden


@app.callback(Output("dataset", "options"), Output("dataset", "value", allow_duplicate=True),
              Input("wiz-source", "value"), Input("wiz-proc", "data"), State("dataset", "value"),
              Input("wiz-pulled", "data"), prevent_initial_call=True)
def _wiz_source(source, wp=None, current=None, pulled=None, triggered=None):
    """第①關資料來源（P1-7，監控設計 §5.2）：示範資料＝目錄裡的示範資料集；資料管理的資料版本＝每份資料版本的每個機台
    （標題、資料時間、參數數、筆數；不印內部名稱）。從 API 抓（P1-M7）＝抓完存成資料版本，所以清單同資料管理的資料版本，
    剛抓好的那一份（wiz-pulled）會被選上。

    選中的值：剛從 API 抓好的（只在這次是「剛抓好」觸發時——wiz-pulled 留在記憶體裡，之後切換來源或從資料管理帶別份
    資料進來都不能再被它蓋掉，P1-M7 第 2 輪）；從資料管理進來時（wiz-proc 的 preset）或為既有製程建模時用那份資料；原本
    選的仍在清單裡就不變；否則選第一項（資料管理還沒有資料版本時清空，第①關會說明先去匯入）。

    畫面流程定稿 G2 V8：從「新增產線」進來（wiz-proc 觸發、沒有指定資料版本）一律清空，不沿用上一次選的資料；清單照常
    列出，第①關請人自己選。

    2026-11 D2（W1b §3.8）：第一項可能就是標成不能選的資料版本（合併的或超過 10 萬列的，新的排前面），預設選第一個能選的。"""
    if triggered is None:
        try:
            triggered = ctx.triggered_id
        except MissingCallbackContextException:  # 不在 callback 裡（直接呼叫）：沒有觸發者
            triggered = None
        if "wiz-proc.data" in wb.triggered_props():  # TF-2 (d)：沒有示範資料時 _wiz_bind 也改寫 wiz-source，兩個輸入
            triggered = "wiz-proc"  # 同一次觸發；以「新增產線」為準（G2 V8），不靠 Dash 排的順序
    wp = wp or {}
    own = source in ("workspace", "api")
    bound = wp.get("dataset") if wp.get("mode") == "build" else wp.get("preset")
    if own:
        options = _wsd.options(_DATA_DIR)
    else:
        options = [{"label": catalog.describe(d)["title"], "value": d} for d in demo.available_datasets()]
    values = [o["value"] for o in options]
    if bound and bound not in values and _wsd.is_own(bound) == own:
        options = [{"label": wb.dataset_title(bound), "value": bound}] + options  # 綁定的資料版本找不到時仍顯示（標題寫明）
        values = [bound] + values
    if triggered == "wiz-pulled" and own and pulled in values and wp.get("mode") != "build":
        return options, pulled
    if bound in values:
        return options, bound
    if triggered == "wiz-proc" and wp.get("mode") != "build":  # G2 V8：從「新增產線」進來（沒有指定資料版本）一律清空，
        return options, None  # 不沿用上一次選的資料（會把新產線建到上一條線的資料上）；要人自己選
    enabled = [o["value"] for o in options if not o.get("disabled")]
    if current in enabled:
        return options, current
    return options, (enabled[0] if enabled else None)


@app.callback(Output("wiz-api-box", "style"), Output("wiz-api-spec", "options"), Output("wiz-api-hint", "children"),
              Input("wiz-source", "value"), Input("registry-refresh", "data"))
def _wiz_api_box(source, _refresh=None):
    """第①關「從 API 抓一段歷史資料」（P1-M7）：選了才出現；列出資料管理裡已存的 API 資料來源設定。"""
    if source != "api":
        return {"display": "none"}, no_update, ""
    options = _api.spec_options(_DATA_DIR)
    if not options:
        hint = ("還沒有 API 資料來源設定：請先到「資料管理 → ① 加入另一份資料 → 從 API 取得」填網址、時間參數、金鑰的環境變數名稱"
                "與欄位對應（真實 API 規格待 IT 提供；第一版只支援寬表＋Basic／Bearer）。")
    else:
        hint = ("選一份 API 設定和時段，按「抓取並存成資料版本」：抓回的資料和匯入檔案走同一套檢查（時區、單位、無效值代碼、量測極限），"
                "存好後下方會改選這份資料。金鑰從執行網頁的 Windows 帳號環境變數讀。")
    return {"display": "block", "border": "1px solid #c7d7f5", "borderRadius": "8px", "padding": "8px 12px",
            "margin": "0 0 8px", "background": "#f8fbff"}, options, hint


@app.callback(Output("wiz-api-result", "children"), Output("wiz-pulled", "data"),
              Output("wiz-api-range-box", "style"), Output("wiz-api-range", "value"), Output("wiz-api-range-asked", "data"),
              Input("wiz-api-pull", "n_clicks"),
              State("wiz-api-spec", "value"), State("wiz-api-from", "value"), State("wiz-api-to", "value"),
              State("wiz-api-title", "value"), State("wiz-api-by", "value"), State("wiz-api-range", "value"),
              State("wiz-api-range-asked", "data"),
              prevent_initial_call=True,
              running=wb.busy_controls("wiz_api_pull") + [(Output("wiz-api-pull", "disabled"), True, False)])
def _wiz_api_pull(n, spec_id, start, end, title, by, confirmed, asked=None):
    """抓一段歷史資料存成資料版本（P1-M7；``api_sources.pull_for_wizard`` → ``SourceCatalog.pull_history``）。成功後
    wiz-pulled＝新資料版本的資料集名稱，``_wiz_source`` 依它改選。

    量測極限（P0-11 Q5「醒目提醒且必須勾選」；照資料管理的做法）：勾選框預設隱藏；疑似填成規格界限時顯示提醒（指名
    參數）與勾選框，並清掉勾選、記下這次提醒的是哪份設定（含版本）、時段與點名的參數（wiz-api-range-asked）。只有對
    同一份設定、同一時段看過提醒之後的勾選才算數——事先勾好或沿用前一次的勾選都不算；確認時疑似越界的參數和提醒時不同
    （例如資料在這之間變了）→ 重新提醒（P1-M7 收尾）。抓成功後清空勾選、收起、清掉提醒紀錄。"""
    hidden = {"display": "none"}
    if not n:
        return no_update, no_update, no_update, no_update, no_update
    seen = bool(asked) and asked.get("spec") == spec_id and asked.get("start") == start and asked.get("end") == end
    ok_to_confirm = seen and "confirmed" in (confirmed or [])
    out = _api.pull_for_wizard(_DATA_DIR, spec_id, start, end, title=title, by=by, range_confirmed=ok_to_confirm,
                               revision=asked.get("revision") if ok_to_confirm else None,
                               range_columns=asked.get("columns") if ok_to_confirm else None)
    if out.get("range"):
        return (wb.notice("尚未保存：量測極限可能填成了規格界限", out["text"], "warning"), no_update, {"display": "block"}, [],
                {"spec": spec_id, "start": start, "end": end, "revision": out.get("revision"),
                 "columns": out.get("columns") or []})
    if not out["ok"]:
        return wb.notice("沒有抓成資料版本", out["text"], "warning"), no_update, no_update, no_update, no_update
    msg = wb.notice("已抓成資料版本", out["text"])
    if out.get("warn"):  # 使用者裁決 Q-M3：沒宣告的文字當成無效值，醒目指出參數、文字與位置
        msg = html.Div([msg, wb.notice(_dw.UNDECLARED_TITLE, out["warn"], "warning")])
    return msg, out["dataset"], hidden, [], None


@app.callback(Output("wiz-api-range", "value", allow_duplicate=True),
              Output("wiz-api-range-box", "style", allow_duplicate=True),
              Output("wiz-api-range-asked", "data", allow_duplicate=True),
              Input("wiz-api-spec", "value"), Input("wiz-api-from", "value"), Input("wiz-api-to", "value"),
              Input("wiz-source", "value"), Input("wiz-proc", "data"), prevent_initial_call=True)
def _wiz_api_range_reset(_spec, _start, _end, _source, _wp):
    """換了設定、時段、資料來源選項或重新進精靈：之前的量測極限提醒與勾選都不算數（P0-11 Q5；不沿用到下一次抓取）。"""
    return [], {"display": "none"}, None


@app.callback(Output("wiz-created", "data", allow_duplicate=True), Input("wiz-proc", "data"), prevent_initial_call=True)
def _reset_wiz_created(_wp):
    """每次進精靈（新增製程，或為既有製程建模）都是新的一次：不沿用上一次精靈建立的製程（P0 收尾）。"""
    return None


@app.callback(Output("wiz-sg-value", "value"), Output("wiz-sg-actor", "value"), Output("wiz-sg-reason", "value"),
              Input("wiz-proc", "data"), State(*wb.CURRENT_USER), prevent_initial_call=True)
def _reset_wiz_stopgap(_wp, current_user=None):
    """P1-0 收尾：每次進精靈，第①關「這條線的停機門檻」、修改人、理由一律清空——它們會寫進某一條線的稽核紀錄，
    沿用上一次的值會把上一條線的姓名與理由寫到另一條線（輸入框也不預填，同設計 §4.1）。

    畫面流程定稿 G1（§1.2，工程紅隊 must 8；使用者裁決 Q1 已告知）：修改人改填「目前使用者」——T27 防的是上一條線
    的殘值，這裡帶的是現在操作的人；門檻值與理由照舊清空。"""
    return None, str(current_user or "").strip(), ""


@app.callback(Output("scr-home", "style"), Output("scr-wizard", "style"),
              Output("scr-events", "style"), Output("scr-history", "style"), Output("scr-segview", "style"),
              Output("scr-fleet", "style"), Output("scr-batchwiz", "style"),
              Output('scr-batchquick', 'style'),
              Output('scr-settings', 'style'), Output('scr-analysis', 'style'),
              Output('scr-data', 'style'), Output('scr-batchaudit', 'style'),
              Input("screen", "data"))
def _show_screen(screen):
    vis, hid = {"display": "block"}, {"display": "none"}
    return (vis if screen == "home" else hid, vis if screen == "wizard" else hid,
            vis if screen == "events" else hid,
            vis if screen == "history" else hid, vis if screen == "segview" else hid,
            vis if screen in wb.LINE_SCREENS else hid, vis if screen == "batchwiz" else hid,  # L1：舊名 results＝產線頁
            vis if screen == 'batchquick' else hid, vis if screen == 'settings' else hid,
            vis if screen == 'analysis' else hid, vis if screen == 'data' else hid,
            vis if screen == 'batchaudit' else hid)  # 2026-11 AF7：審查頁


@app.callback(Output("stepper", "children"), Output("wstep-left", "children"),
              Output("wp1", "style"), Output("wp2", "style"), Output("wp3", "style"),
              Output("wp4", "style"), Output("wp5", "style"), Input("wstep", "data"))
def _render_steps(step):
    step = step or 1
    dots = []
    for i, name in enumerate(_STEPS, 1):
        done, cur = i < step, i == step
        col = _OK if done else (_ACCENT if cur else "#b4b2a9")
        n = html.Span("✓" if done else str(i), style={"display": "inline-flex", "width": "22px", "height": "22px",
            "borderRadius": "50%", "alignItems": "center", "justifyContent": "center", "fontSize": "12px",
            "border": f"1px solid {col}", "color": "#fff" if (done or cur) else col,
            "background": col if (done or cur) else "#fff", "marginRight": "5px"})
        dots.append(html.Span([n, html.Span(name, style={"color": "#0f172a" if cur else "#51607a"})],
                              style={"fontSize": "13px", "display": "inline-flex", "alignItems": "center"}))
        if i < len(_STEPS):
            dots.append(html.Span(style={"flex": 1, "height": "1px", "background": "#e3e8ef", "minWidth": "8px"}))
    left = f"第 {step} 關／共 {len(_STEPS)} 關，還剩 {len(_STEPS) - step} 關"
    sty = [{"display": "block"} if i == step else {"display": "none"} for i in range(1, 6)]
    return dots, left, *sty


@app.callback(Output("btn-back", "disabled"), Output("btn-next", "disabled"), Input("wstep", "data"))
def _nav_disabled(step):
    """第 1 關沒有上一關、第 5 關沒有下一關：兩端停用，不讓按了沒反應看起來像壞掉（P0 收尾，畫面走查）。"""
    step = step or 1
    return step <= 1, step >= len(_STEPS)


# ---------- 資料源 → 時間軸 ----------
@app.callback(Output("overview", "children"), Output("golden-range", "max"), Output("golden-range", "value"),
              Output("golden-range", "marks"), Output("nrows", "data"), Output("window", "value"),
              Output("preview-store", "data"), Output("golden-segs", "options"), Output("golden-segs", "value"),
              Output("feature-sel", "options"), Output("feature-sel", "value"),
              Output("wiz-method-note", "style"),
              Input("dataset", "value"), State("dataset", "options"),
              # 畫面流程定稿 G1 §1.1：一開程式就會跑（沒有 prevent_initial_call），整頁鎖會讓程式一開就鎖住——只停用第①、②關
              # 自己的區塊（className；不碰 dataset.disabled，那是 _wiz_bind 鎖定資料源用的）
              running=wb.busy_controls("dataset_preview") + [(Output("wp1", "className"), "pg-tool-busy", ""),
                                                             (Output("wp2", "className"), "pg-tool-busy", "")])
def _on_dataset(name, options=None):
    """第①關選了資料 → 摘要、時間軸、參數清單。G2 V9：第②關「建模方式」通用說明（段外已確認正常就整段建模）只對有標準
    答案的示範資料成立；自家資料沒有標準答案、一律前後各半，隱藏那段說明（自家資料的做法寫在第②關的人工確認區與下方
    「建模方式」一行）。"""
    if not name:
        if options:  # G2 V8：新增產線清空了資料（不沿用上一次）：清單有資料，請人選，不說成「還沒有資料版本」
            return (html.Span("請在上方下拉選單選擇這條新產線要用的資料（新增產線不沿用上一次選的資料）。",
                              style={"color": "#946200"}),
                    1500, [0, 600], {}, 1500, 60, None, [], [], [], [], _METHOD_NOTE_SHOWN)
        # P1-7：資料管理還沒有任何資料版本
        return (html.Span("資料管理裡還沒有資料版本：請先到「資料管理 → ① 加入另一份資料」匯入 Excel／CSV 並保存資料版本"
                          "（或在上方從 API 抓一段歷史資料），或改選示範資料。", style={"color": "#946200"}),
                1500, [0, 600], {}, 1500, 60, None, [], [], [], [], _METHOD_NOTE_SHOWN)
    cat = catalog.describe(name)  # item3：人話說明 + 推薦窗長（讓使用者點下一關就看到對應結果）
    try:
        ov = demo.dataset_overview(name)
        pv = demo.dataset_preview(name)  # golden 選擇視覺化資料
    except Exception as e:
        return (html.Span(f"無法載入資料集：{e}", style={"color": _BAD}), 1500, [0, 600], {}, 1500, 60, None, [], [], [], [],
                {"display": "none"} if _wsd.is_own(name) else _METHOD_NOTE_SHOWN)
    n = ov["n_rows"]
    g = ov["golden_suggested"] or [0, int(0.4 * n)]
    marks = {0: "0", n: str(n), n // 2: str(n // 2)}
    desc = html.Div([
        html.Div(cat["title"], style={"fontWeight": 500, "color": "#0f172a"}),
        html.Div(cat["blurb"], style={"margin": "2px 0 6px"}),
        html.Div(f"列數 {n}，變數 {ov['n_features']} 維，建議基準段 {ov['golden_suggested']}"
                 + (f"　·　軟量測標的：{cat['y_label']}" if cat["y_label"] else "　·　無 Y 軟量測"),
                 style={"color": "#51607a"}),
        html.Div("分段：" + "、".join(f"{s['label']}[{s['start']}:{s['end']}]" for s in ov["segments"]),
                 style={"color": "#94a3b8", "fontSize": "12px"}),
    ], style={"background": "#f6f7f9", "borderRadius": "8px", "padding": "10px 12px"})
    if _wsd.is_own(name):  # P1-7：自家資料的摘要（產品、取樣、時區、無效值）＋沒有標準答案的說明（藍框）
        desc = _own_overview(name, cat, ov)
    seg_opts = [{"label": f"{s['label']} [{s['start']}:{s['end']}]", "value": s["id"]} for s in pv["segments"]]
    gs, ge = g[0], g[1]  # 預設勾選與建議 golden 重疊的 campaign
    seg_val = [s["id"] for s in pv["segments"] if s["start"] < ge and s["end"] > gs]
    feat_opts = [{"label": c, "value": c} for c in ov["x_columns"]]  # 精確 X 欄名（可勾選監控子集）
    feat_val = list(ov["x_columns"])  # 預設全選
    try:  # P1-M4 收尾：第③關把每段筆數換算成時間用（讀不到就不換算）
        pv = {**pv, "sample_seconds": demo.sample_seconds(name)}
    except Exception:  # noqa: BLE001 - 只影響說明文字
        pv = {**pv, "sample_seconds": None}
    method_note = {"display": "none"} if _wsd.is_own(name) else _METHOD_NOTE_SHOWN
    return desc, n, g, marks, n, cat["default_window"], pv, seg_opts, seg_val, feat_opts, feat_val, method_note


def _own_overview(name, cat, ov):
    """第①關選了資料管理的資料版本時的摘要（P1-7，監控設計 §5.2；文字沿用 A 原稿 §6.1）。"""
    from health_index.deploy.data_workspace import local_span
    info = _wsd.snapshot_info(name, _DATA_DIR) or {}
    summary, mapping = info.get("summary") or {}, info.get("mapping") or {}
    zone = mapping.get("timezone")
    every = (info.get("sample_seconds") or 0) / 60
    declared = summary.get("declared_invalid") or {}
    invalid = [f"{c} 有 {d.get('code', 0) + d.get('out_of_range', 0)} 筆無效值"
               for c, d in declared.items() if d.get('code', 0) + d.get('out_of_range', 0)]
    lines = [html.Div(cat["title"], style={"fontWeight": 500, "color": "#0f172a"}),
             html.Div(f"資料時間 {local_span(summary, zone)}（時區 {zone or '未標'}，可在資料管理核對）｜這個機台 "
                      f"{ov['n_rows']:,} 筆｜{ov['n_features']} 個參數｜取樣間隔 {every:g} 分鐘｜產品："
                      + "、".join(summary.get("products") or []), style={"color": "#51607a"})]
    if invalid:
        lines.append(html.Div("🟧 " + "；".join(invalid) + "（整份資料版本）。這些時段不會評分，也不能選進正常基準段。",
                              style={"color": "#946200"}))
    lines.append(html.Div(_OWN_NOTE, style={"background": "#eef4ff", "border": "1px solid #c7d7f5", "borderRadius": "8px",
                                            "padding": "8px 10px", "marginTop": "6px", "color": "#1e3a6e"}))
    return html.Div(lines, style={"background": "#f6f7f9", "borderRadius": "8px", "padding": "10px 12px"})


@app.callback(Output("golden-mode", "options"), Output("golden-mode", "value", allow_duplicate=True),
              Output("wiz-confirm-box", "style"), Input("dataset", "value"), State("golden-mode", "value"),
              prevent_initial_call=True)
def _golden_modes(name, mode=None):
    """第②關選段方式（P1-7，監控設計 §5.2）：自家資料不提供「勾選生產批次」（正常基準段必須連續），並顯示人工確認欄。"""
    base = [{"label": " 自動建議：穩定優先（預設）", "value": "auto"},
            {"label": " 自動建議：長度優先", "value": "auto_long"},
            {"label": " 進階：自選連續區間", "value": "range"}]
    if _wsd.is_own(name):
        return base, ("auto" if mode == "segments" else no_update), {"display": "block", "border": "1px solid #c7d7f5",
                                                                      "borderRadius": "8px", "padding": "8px 12px",
                                                                      "margin": "0 0 8px", "background": "#f8fbff"}
    return base + [{"label": " 進階：勾選生產批次", "value": "segments"}], no_update, {"display": "none"}


@app.callback(Output("wiz-confirm", "value"), Output("wiz-confirm-actor", "value"), Output("wiz-confirm-note", "value"),
              Input("wiz-proc", "data"), Input("dataset", "value"), Input("golden-mode", "value"),
              Input("golden-range", "value"), Input("auto-runs", "data"), Input("window", "value"),
              Input("feature-sel", "value"), State(*wb.CURRENT_USER), prevent_initial_call=True)
def _reset_wiz_confirm(_wp, _name, mode=None, _rng=None, _auto=None, _window=None, _feats=None, current_user=None):
    """第②關的人工確認確認的是「這份資料的這一段」：進精靈、換資料、改選段時一律清空，不能沿用到另一段。

    P1-M4 收尾：改選段包含換選段方式、自選區間時拉滑桿、重新自動建議、自動建議時改每段筆數（自家資料的建議段長度
    依每段筆數，建議段會變）。與選段無關的觸發不清空：自動建議時被隱藏的滑桿被設值、自選區間時改每段筆數。

    畫面流程定稿 G1（§1.2，工程紅隊 must 8）：清空時核對人＝目前使用者（不是抹掉）；依據與核對勾選照舊清空、永不預勾。"""
    try:
        fired = {str(t.get("prop_id", "")).split(".")[0] for t in (ctx.triggered or [])}
    except Exception:  # noqa: BLE001 - 直接呼叫（沒有 callback context）：一律清空（偏安全）
        fired = set()
    auto = mode in ("auto", "auto_long")
    # 這些觸發不改變選到的段（TF-2 (f)：自動建議依勾選的參數，改勾選會改變建議段；自選區間不會）
    keep = {"golden-range"} if auto else {"window", "feature-sel"}
    if fired and fired <= keep:
        return no_update, no_update, no_update
    return [], str(current_user or "").strip(), ""


def _duration_text(seconds: float) -> str:
    """秒數 → 白話時間（秒／分鐘／小時／天；最多一位小數）。"""
    if seconds < 60:
        return f"{round(seconds, 1):g} 秒"
    minutes = seconds / 60.0
    if minutes < 60:
        return f"{round(minutes, 1):g} 分鐘"
    hours = minutes / 60.0
    if hours < 72:
        return f"{round(hours, 1):g} 小時"
    return f"{round(hours / 24.0, 1):g} 天（{round(hours, 1):g} 小時）"


@app.callback(Output("window-time", "children"), Input("window", "value"), Input("preview-store", "data"))
def _window_time(window, pv):
    """第③關每段筆數旁的時間換算（P1-M4 收尾）：依這份資料的取樣間隔（自家資料＝匯入時宣告；示範資料＝時間欄），
    例如每小時一筆時 60 筆＝60 小時。窗長以筆數計，停機或掉筆時一段實際涵蓋的時間會更長。"""
    every = (pv or {}).get("sample_seconds")
    try:
        n = int(window)
    except (TypeError, ValueError):
        return ""
    if not every or n <= 0:
        return ""
    unit = _duration_text(float(every))
    every_text = unit[2:] if unit.startswith("1 ") else unit  # 「每 1 小時一筆」→「每小時一筆」
    return (f"＝約 {_duration_text(n * float(every))}（這份資料每{'' if every_text != unit else ' '}{every_text}一筆；"
            "中間有停機或掉筆時，一段涵蓋的時間會更長）")


@app.callback(Output("feature-readout", "children"), Input("feature-sel", "value"), State("feature-sel", "options"))
def _feature_readout(val, opts):
    n, mtot = len(val or []), len(opts or [])
    warn = "" if n >= 2 else "　⚠ 至少需 2 個監控參數"
    return f"已選 {n}/{mtot} 個參數監控{warn}"


def _golden_fig(pv, runs):
    """golden 選擇預覽圖：偏離度時間線 + campaign 色帶 + 已選 golden 綠框。"""
    xs, vs = pv["series_x"], pv["series_v"]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xs, y=vs, mode="lines", line={"color": "#64748b", "width": 1},
                  hovertemplate="列 %{x}<br>偏離度 %{y} σ<extra></extra>"))
    band = ["rgba(99,102,241,0.06)", "rgba(234,88,12,0.06)"]
    for i, s in enumerate(pv["segments"]):  # campaign 色帶
        fig.add_vrect(x0=s["start"], x1=s["end"], fillcolor=band[i % 2], line_width=0,
                      annotation_text=s["label"], annotation_position="top left", annotation_font_size=10)
    for r in (runs or []):  # 已選 golden（綠框）
        fig.add_vrect(x0=r[0], x1=r[1], fillcolor="rgba(22,163,74,0.18)", line_width=1, line_color=_OK)
    ymax = (max(vs) * 1.1) if vs else 1
    fig.update_layout(height=240, margin={"l": 44, "r": 10, "t": 16, "b": 32}, showlegend=False,
                      xaxis={"title": "資料列索引"}, yaxis={"title": "偏離度 (σ)", "range": [0, ymax]})
    _golden_time_axis(fig, pv)
    return fig


GOLDEN_AXIS_TIME = "時間（台灣時間；停機沒有資料的期間不佔寬度）"


def _golden_time_axis(fig, pv):
    """TF-2 (c)：預覽圖橫軸刻度改寫台灣時間。座標仍是列號（綠框、色帶、拉桿同一套），只換刻度文字與滑鼠提示。
    只在每個預覽點的時間都有時差時才換（自家資料一律存 UTC）；示範資料的時間沒有時差（合成的日期），照舊「資料列索引」
    （shown_time 規則：不猜時區）。"""
    import pandas as pd
    xs, ts = pv.get("series_x") or [], pv.get("series_t") or []
    if not xs or len(ts) != len(xs):
        return
    if any(pd.isna(pd.Timestamp(t)) or pd.Timestamp(t).tzinfo is None for t in ts):
        return
    shown = [_chart_time(t)[:16] for t in ts]
    k = min(6, len(xs))  # 6 個刻度，取在預覽點上（每個預覽點的時間就是那一列的資料時間）
    picks = sorted({round(i * (len(xs) - 1) / max(k - 1, 1)) for i in range(k)})
    fig.data[0].update(customdata=shown,
                       hovertemplate="%{customdata}（台灣時間）<br>列 %{x}<br>偏離度 %{y} σ<extra></extra>")
    fig.update_xaxes(title=GOLDEN_AXIS_TIME, tickmode="array", tickvals=[xs[i] for i in picks],
                     ticktext=[shown[i] for i in picks])


@app.callback(Output("gm-range", "style"), Output("gm-segments", "style"), Output("gm-auto", "style"),
              Input("golden-mode", "value"))
def _show_golden_mode(mode):
    vis, hid = {"display": "block"}, {"display": "none"}
    return (vis if mode == "range" else hid, vis if mode == "segments" else hid,
            vis if mode in ("auto", "auto_long") else hid)


def _fwer_min_cal_windows():
    """目前的加強檢查門檻（判斷規則設定；讀不到時用預設值，只影響第②關的被動提示）。"""
    try:
        return int(policy.read(_DATA_DIR)["values"]["fwer_min_cal_windows"]["value"])
    except Exception:
        return int(policy.SETTINGS["fwer_min_cal_windows"].default)


def _fwer_length_hint(n_sel, window, *, half=True):
    """第②關被動提示（設計 §5.3、§8.2）：只在長度不足時出現，條件句；實際判定請按「試算」。不引導改用任何選段方式。
    half：這次的建模方式（3e：整段建模時整段都用來訓練，需要的長度是前後各半的一半）。"""
    from health_index.deploy import fwer_rule
    w = int(window or 60)
    f = fwer_rule.forecast(int(n_sel or 0), w, half=half, min_cal_windows=_fwer_min_cal_windows())
    if not n_sel or not f["short"]:
        return None
    need = (f"建模用的正常基準段約需 {f['need_sel']:,} 筆以上（前後各半，其中前半用來訓練）" if half
            else f"建模用的正常基準段約需 {f['need_fit']:,} 筆以上（整段建模，整段都用來訓練）")
    return html.Div(f"依目前長度（{n_sel} 筆、每段 {w} 筆），若這條線的資料前後相依（連續製程常見），加強檢查不會開："
                    f"{need}。按「試算加強檢查會不會開」可確認這條線實際的判定。",
                    style={"fontSize": "12px", "color": "#946200", "marginTop": "4px"})


def _wizard_line(wp, created):
    """精靈的目標線（P1-0 §3.3 #11）：為既有製程建模＝那條線；同一次精靈重建＝剛建立的線；全新線＝None。
    一律回完整的 registry 紀錄（含建立時間），不用 wiz-created 那種只有 process_id 的 dict 組身分。"""
    wp = wp or {}
    if wp.get("mode") == "build" and wp.get("process_id"):
        try:
            return AssetStore(_REGISTRY).get_process(wp["process_id"])
        except (KeyError, OSError, ValueError):
            return None
    return _created_process(created)


def _wizard_gap(name, wp, created):
    """精靈這次建模要用的停機門檻與衝突檢查（P1-0 §3.4）：回 (目標線紀錄或 None, line_ref, 有效值, 衝突或 None)。
    設定檔損壞 → PolicyUnreadable 原樣拋出（呼叫端明講，不改用預設值）。"""
    p = _wizard_line(wp, created)
    line = policy.line_ref(p)
    eff = policy.resolve(_DATA_DIR, "stop_gap_minutes", line)
    conflict = demo.stop_gap_precheck(name, eff, line_name=p["display_name"] if p else None,
                                      pid=p["id"] if p else None) if name else None
    return p, line, eff, conflict


def _wizard_gap_text(conflict, p):
    """精靈的衝突說明（使用者裁決 Q2 (a)：同一頁直接填這條線的停機門檻；不說成「段外太短」）。"""
    every, suggest = conflict["sample_seconds"] / 60, conflict["suggest"]
    if p is None:
        return (f"全系統預設的停機門檻（{conflict['stop_gap_minutes']:g} 分鐘）不大於這份資料的取樣間隔（{every:g} 分鐘）："
                "用這份資料建模，每一筆都會被當成停機、無法驗收（並不是真的停機）。"
                f"請在第①關下方填「這條線的停機門檻」（建議 {suggest} 分鐘，取樣間隔的 4 倍；只是建議，系統不會自動套用，"
                "請依現場停機紀錄決定）以及修改人、理由。按「建立模型」時會先建立產線、寫入這條線的設定（留修改紀錄），"
                "再建模；只影響這條線。也可以改全系統預設，但會影響所有沒有另外設定的產線。")
    return (conflict["message"] + "也可以直接在第①關下方填「這條線的停機門檻」以及修改人、理由；按「建立模型」時會先寫入"
            "這條線的設定（與判斷規則設定頁同樣留修改紀錄），再建模。")


def _wizard_pending_value(conflict, raw):
    """第①關填的「這條線的停機門檻」：沒填回 None；不合法或仍不大於取樣間隔 → ValueError（訊息給人看）。"""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value = policy.check_value("stop_gap_minutes", raw)
    if value * 60.0 <= conflict["sample_seconds"]:
        raise ValueError(f"這條線的停機門檻 {value:g} 分鐘仍不大於這份資料的取樣間隔（{conflict['sample_seconds'] / 60:g} 分鐘），"
                         f"一樣會每一筆都被當成停機；建議 {conflict['suggest']} 分鐘（只是建議）。")
    return value


def _with_pending_gap(snap, value):
    """預告／試算用：把快照的停機門檻換成第①關填的值（還沒寫入設定檔；建模時才寫）。"""
    return {**snap, "values": {**snap["values"], "stop_gap_minutes": value},
            "sources": {**(snap.get("sources") or {}), "stop_gap_minutes": "line"}}


def _wizard_conflict_note(conflict, p):
    return html.Div("停機門檻衝突：" + _wizard_gap_text(conflict, p) + "建模方式與加強檢查要等停機門檻填好才能預告。",
                    style={"fontSize": "12px", "color": "#946200", "marginTop": "4px"})


def _fit_plan_hint(name, spec, window, features, *, picked_batches=False, wp=None, created=None, pending=None):
    """第②關「建模方式」一行（3e；與建模同一個 plan_fit，不擬合）。回 (html 或 None, 是否前後各半；停機門檻衝突未填時為 None)。
    picked_batches：選法是「勾選批次」（只有這時才附「勾選的正常批次越多…」）。

    P1-0：用精靈目標線的停機門檻（wp／created；全新線＝全系統預設）。門檻不大於取樣間隔時先講這件事（紅隊實測：不檢查
    會被說成「段外太短」），第①關有填這條線的停機門檻就依它預告。"""
    note = None
    try:
        p, line, _eff, conflict = _wizard_gap(name, wp, created)
        snap = policy.snapshot(_DATA_DIR, line=line)
        if conflict:
            value = _wizard_pending_value(conflict, pending)
            if value is None:  # 建模方式未定：回 None，讓第②關不再接著推論加強檢查開不開（P1-0 收尾複驗：兩句互相矛盾）
                return _wizard_conflict_note(conflict, p), None
            snap = _with_pending_gap(snap, value)
            note = html.Div(f"以下依第①關填的這條線停機門檻 {value:g} 分鐘預告（按「建立模型」時才寫入設定）。",
                            style={"fontSize": "12px", "color": "#946200", "marginTop": "4px"})
        plan = demo.fit_plan_preview(name, spec, int(window or 60), features, policy=snap)
    except Exception as exc:  # 選段無效或設定檔讀不到：明講預告不了，建模時會再判斷一次（Rule 12）
        return html.Div(f"建模方式：目前無法預告（{exc}）；建模時會依同一套規則判斷。",
                        style={"fontSize": "12px", "color": "#946200", "marginTop": "4px"}), True
    text = wb.fit_plan_preview_text(plan, picked_batches=picked_batches)
    return (html.Div([note, text]) if note is not None else text), plan["mode"] == "half"


@app.callback(Output("wiz-stopgap-box", "style"), Output("wiz-stopgap-text", "children"),
              Input("dataset", "value"), Input("wiz-proc", "data"), Input("wiz-created", "data"),
              Input("policy-refresh", "data"), prevent_initial_call=True)
def _wiz_stopgap_box(name, wp, created, _refresh=0):
    """第①關：停機門檻不大於這份資料的取樣間隔時，才顯示「這條線的停機門檻」欄位（使用者裁決 Q2 (a)）。"""
    hidden = {"display": "none"}
    try:
        p, _line, _eff, conflict = _wizard_gap(name, wp, created)
    except Exception:  # 設定檔讀不到等：建模時會明講並擋下，這裡不猜
        return hidden, None
    if not conflict:
        return hidden, None
    return {"display": "block", "border": "1px solid #f0d58a", "borderRadius": "8px", "padding": "8px 12px",
            "background": "#fffaf0", "margin": "10px 0"}, _wizard_gap_text(conflict, p)


@app.callback(Output("golden-preview", "figure"), Output("golden-readout", "children"), Output("golden-spec", "data"),
              Input("golden-mode", "value"), Input("golden-range", "value"), Input("golden-segs", "value"),
              Input("auto-runs", "data"), Input("preview-store", "data"), Input("window", "value"),
              Input("feature-sel", "value"), State("feature-sel", "options"),
              Input("wiz-proc", "data"), Input("wiz-created", "data"), Input("wiz-sg-value", "value"),
              Input("policy-refresh", "data"), prevent_initial_call=True)
def _golden_preview(mode, rng, segs, auto_runs, pv, window=60, feats=None, feat_opts=None, wp=None, created=None,
                    sg_value=None, _policy_refresh=0):
    """依選法重繪預覽 + 算選取摘要 + 產生 build 用 golden 規格（連續/勾選/自動：穩定優先或長度優先）。
    讀數後附「建模方式」一行（3e：整段建模、段外驗收／前後各半與原因；與建模同一個 plan_fit）與加強檢查的被動提示
    （長度不足時；需要的長度依建模方式）。

    P0 收尾（最終驗收：第③關把每段筆數改成 200 後，這裡仍寫「整段建模、段外 4 段」，實際建模卻是前後各半）：
    每段筆數與參數勾選改成 Input，一改就依新的值重算預告，不再停在舊的判斷。

    P1-0 收尾（行為驗證者：同一頁改判斷規則後，第①關已出現／隱藏衝突欄位，這裡卻還是舊的說法）：觸發條件涵蓋第①關
    衝突欄位（_wiz_stopgap_box）的全部觸發條件——判斷規則（policy-refresh）、精靈目標線（wiz-proc／wiz-created）——
    再加第①關填的這條線的門檻，兩關不會互相矛盾。"""
    if not pv:
        return no_update, no_update, no_update
    seg_by = {s["id"]: s for s in pv["segments"]}
    note = None
    untrusted = None  # TF-2 (a)：後端「結果不可信」警告原文
    failed = None  # A4b N1：自動建議的計算本身失敗 → (白話訊息, 原文)；只存字串，不存例外物件（§9）
    all_feats = [o["value"] for o in (feat_opts or [])]
    features = None if (not feats or set(feats) == set(all_feats)) else feats
    fkey = sorted(features) if features else None  # TF-2 (f)：自家資料的自動建議依第①關勾選的參數
    if mode == "segments":
        runs = sorted([[seg_by[i]["start"], seg_by[i]["end"]] for i in (segs or []) if i in seg_by])
        spec = {"segments": list(segs or [])}
        n_sel = sum(e - s for s, e in runs)
        readout = f"已勾選 {len(runs)} 段 campaign，共 {n_sel} 筆作為 golden" if runs else "⚠ 尚未勾選 campaign"
    elif mode in ("auto", "auto_long"):
        stored = auto_runs or {}
        own = _wsd.is_own(pv["name"])  # P1-7：自家資料的自動建議需要的長度依窗長；改了窗長就重算
        same = (stored.get("mode", "auto") == mode and stored.get("name") == pv["name"]  # TF-2：換資料不沿用
                and (not own or (stored.get("window") == int(window or 60) and stored.get("features") == fkey)))
        runs = stored.get("runs", []) if same else []
        untrusted = stored.get("untrusted") if same and runs else None
        if not runs:  # 資料一載入就自動挑段並顯示綠框，不必等使用者按按鈕
            import warnings as _w
            try:
                with _w.catch_warnings(record=True) as caught:
                    _w.simplefilter("always")
                    runs = demo.resolve_golden_runs(pv["name"], mode, window=int(window or 60),
                                                    features=features)["runs"]
                if mode == "auto_long" and any("沒有可延長" in str(c.message) for c in caught):
                    note = "沒有可延長的平穩段，已退回穩定優先的結果。"
                untrusted = _untrusted_message(caught)
            except _wsd.AutoSuggestFailed as exc:  # A4b N1：白話說明＋指路放黃框；英文原文只放「系統訊息」小字
                runs, failed = [], (str(exc), exc.detail)  # 只存字串：存例外物件會經 traceback 留住變點計算配置的大陣列
            except Exception as exc:  # 自家資料找不到夠長的乾淨資料：講原因（Rule 12），不默默空白
                runs = []
                if own:
                    note = f"無法自動建議：{exc}"
        spec, n_sel = mode, sum(e - s for s, e in runs)
        kind = "長度優先" if mode == "auto_long" else "穩定優先"
        readout = (f"已建議訓練候選段（{kind}）：{len(runs)} 段、共 {n_sel} 筆（請對照紀錄確認）" if runs
                   else (html.Span("目前沒有自動建議的段（原因見下方）", style={"color": "#946200"})  # A4b N8：不用綠字
                         if own and (note or failed) else "系統會建議平穩訓練候選段"))
    else:  # range
        s, e = (rng or [0, 0])
        runs, spec = [[s, e]], {"range": [s, e]}
        n_sel = e - s
        readout = f"已選連續區間 [{s}:{e}]　約 {e - s} 筆"
    plan_line, half = None, True
    if n_sel:
        plan_spec = spec
        if mode in ("auto", "auto_long") and features is None and runs and pv.get("n_rows"):
            # 自動建議的選段剛算過（與建模同一套、全參數）：直接用，不再跑一次自動選段（tep_tp 約 7 秒；Rule 6）。
            # 有取消勾選參數時，建模的自動選段依子集重算，預告也照建模的方式重算，才會和建模一致。
            import numpy as _np
            plan_spec = _np.zeros(int(pv["n_rows"]), dtype=bool)
            for a, b in runs:
                plan_spec[int(a):int(b)] = True
        plan_line, half = _fit_plan_hint(pv["name"], plan_spec, window, features, picked_batches=mode == "segments",
                                         wp=wp, created=created, pending=sg_value)
    length_hint = _fwer_length_hint(n_sel, window, half=half) if half is not None else None
    period = _period_line(pv["name"], runs) if mode in ("auto", "auto_long", "range") else None  # TF-2 (c)
    warn = (html.Div([wb.notice(wb.AUTO_UNTRUSTED_TITLE, wb.AUTO_UNTRUSTED_TEXT, "warning"),
                      html.Small(f"系統訊息（回報問題時可附上）：{untrusted}", className="pg-help")])
            if untrusted and runs else None)  # TF-2 (a)
    fail = (html.Div([wb.notice(wb.AUTO_FAILED_TITLE, failed[0], "warning"),
                      html.Small(f"系統訊息（回報問題時可附上）：{failed[1]}", className="pg-help")])
            if failed is not None else None)  # A4b N1
    extra = [x for x in (period, warn, fail,
                         html.Div(note, style={"fontSize": "12px", "color": "#946200"}) if note else None,
                         plan_line, length_hint) if x is not None]
    # P1-0 收尾複驗：同一次精靈「建立模型」後 wiz-created 改變，只是這條線剛建好（寫入的就是第①關的值），選段沒變；
    # 若照樣輸出 golden-spec，會連帶觸發 _fwer_try 把試算清掉並誤稱「設定已改變」。這種觸發只重算說明，不重送選段。
    try:
        by_created = ctx.triggered_id == "wiz-created"
    except Exception:  # 直接呼叫（測試）沒有 callback context
        by_created = False
    return _golden_fig(pv, runs), (html.Div([readout, *extra]) if extra else readout), (no_update if by_created else spec)


def _untrusted_message(caught):
    """TF-2 (a)：自動選段的警告裡第一則「結果不可信」的原文（adapters/dataframe.py 的退化警告）；沒有回 None。"""
    return next((str(c.message) for c in caught if "結果不可信" in str(c.message)), None)


def _period_line(name, runs):
    """TF-2 (c)：第②關讀數下方的期間一行（自家資料、恰好一段時）；讀不到回 None（讀數只寫原本那一句，不猜）。"""
    if not _wsd.is_own(name) or len(runs or []) != 1:
        return None
    try:
        span = _wsd.selection_span(name, int(runs[0][0]), int(runs[0][1]))
    except Exception:  # noqa: BLE001 - 只影響說明文字
        return None
    return html.Div("期間：" + wb.baseline_period_text(span)) if span else None


@app.callback(Output("auto-runs", "data"), Output("golden-mode", "value"),
              Input("btn-auto-golden", "n_clicks"), State("dataset", "value"), State("golden-mode", "value"),
              State("window", "value"), State("feature-sel", "value"), State("feature-sel", "options"),
              prevent_initial_call=True, running=wb.busy_controls("auto_golden"))
def _auto_golden(_n, name, mode="auto", window=None, feats=None, feat_opts=None):
    """一鍵重新自動挑段（接後端變點切段；依目前選的穩定優先／長度優先）→ 疊圖 + 留在自動模式。
    window：自家資料的自動建議需要的長度依窗長（P1-7；示範資料不看）。"""
    import warnings as _w
    mode = mode if mode in ("auto", "auto_long") else "auto"
    all_feats = [o["value"] for o in (feat_opts or [])]
    features = None if (not feats or set(feats) == set(all_feats)) else feats
    caught: list = []
    try:
        with _w.catch_warnings(record=True) as caught:  # TF-2 (a)：警告存進 auto-runs，第②關照實顯示
            _w.simplefilter("always")
            r = demo.resolve_golden_runs(name, mode, window=int(window or 60), features=features)
    except Exception:
        r = {"runs": [], "n_selected": 0}
    return {**r, "name": name, "mode": mode, "window": int(window or 60),
            "features": sorted(features) if features else None, "untrusted": _untrusted_message(caught)}, mode


@app.callback(Output("fwer-preview-result", "children"),
              Input("btn-fwer-preview", "n_clicks"), Input("dataset", "value"), Input("golden-spec", "data"),
              Input("window", "value"), Input("feature-sel", "value"), State("feature-sel", "options"),
              State("fwer-preview-result", "children"),
              Input("wiz-proc", "data"), State("wiz-created", "data"), Input("wiz-sg-value", "value"),
              Input("policy-refresh", "data"), prevent_initial_call=True, running=wb.busy_controls("fwer_preview"))
def _fwer_try(_n, name, gspec, window, feats, feat_opts, prev=None, wp=None, created=None, sg_value=None,
              _policy_refresh=0):
    """第②關「試算加強檢查會不會開」（設計 §5.3）：與建模相同的選段、切分、擬合與 D1 判定（demo.fwer_preview）。
    選段、窗長或參數一改，舊的試算結果就清掉（避免拿舊結果當依據）；P0 收尾：清掉時明講「請重新試算」，
    讓使用者分得出「還沒試算」與「舊結果已作廢」（之前沒有結果時維持空白）。

    P1-0 收尾：判斷規則、第①關填的這條線的門檻、或換一次精靈（wiz-proc）也會讓舊試算作廢。wiz-created 維持 State：
    同一次精靈建模後，這條線寫入的值就是試算時用的第①關的值，結果仍成立。"""
    if ctx.triggered_id != "btn-fwer-preview":
        return (html.Small("資料源、選段、每段筆數、參數或停機門檻（判斷規則、第①關填的這條線的值）已改變，"
                           "之前的試算結果已清除；需要時請重新按「試算加強檢查會不會開」。",
                           style={"color": "#637080"}) if prev else "")
    all_feats = [o["value"] for o in (feat_opts or [])]
    features = None if (not feats or set(feats) == set(all_feats)) else feats
    try:  # P1-0：用精靈目標線的停機門檻；門檻不大於取樣間隔時先講這件事，不試算（否則會被說成段外不足）
        p, line, _eff, conflict = _wizard_gap(name, wp, created)
        snap = policy.snapshot(_DATA_DIR, line=line)
        if conflict:
            value = _wizard_pending_value(conflict, sg_value)
            if value is None:
                return _wizard_conflict_note(conflict, p)
            snap = _with_pending_gap(snap, value)
        rule = demo.fwer_preview(name, gspec or "auto", int(window or 60), features, policy=snap)
    except Exception as exc:
        return html.Span(f"試算無法完成：{exc}", style={"color": _BAD})
    head = html.Div(["試算結果：加強檢查", html.Strong("會開" if rule["enabled"] else "不會開"),
                     f"（{_fwer_try_reason(rule)}）。"])
    lowered = wb.fwer_cap_lowered(rule, snap)
    return html.Div([head, html.Div(lowered, style={"color": "#c2410c", "fontWeight": 600}) if lowered else None,
                     html.Small("與建模用同一套選段、切分與判定；資料前後不相依時依計算秒數判斷，秒數會因電腦與負載不同，"
                                "建模時會重新量一次。", style={"color": "#637080"})])


def _fwer_try_reason(rule):
    secs = rule.get("seconds_per_window")
    secs = "—" if secs is None else f"{float(secs):.2f}"
    return {"block_short": f"資料前後相依，比較樣本只有 {rule.get('m')} 段，門檻 {rule.get('threshold_m')} 段",
            "block_enough": f"資料前後相依，比較樣本 {rule.get('m')} 段，達到門檻 {rule.get('threshold_m')} 段",
            "iid_fast": f"這條線的資料前後不相依，每段約 {secs} 秒，未超過上限 {rule.get('max_seconds'):g} 秒",
            "iid_slow": f"這條線的資料前後不相依，但每段約 {secs} 秒，超過上限 {rule.get('max_seconds'):g} 秒",
            "no_split": "訓練資料太短，切不出比較樣本"}.get(rule.get("reason_code"), "")


# ---------- 建模 ----------
def _current_criteria(acc=None):
    """啟用當下的判斷規則（最少時段數、誤報計法）；設定檔讀不到時退回建模當時的快照並標明。"""
    from health_index.deploy import activation
    try:
        return activation.criteria_from_values(policy.read(_DATA_DIR)["values"]), None
    except policy.PolicyUnreadable as exc:
        snap = ((acc or {}).get("policy") or {}).get("values") or {}
        return activation.criteria_from_values(snap), str(exc)


def _policy_diff_notes(acc, line=None):
    """模型保存的設定快照 vs 目前的判斷規則（設計 §8.6）；設定檔讀不到時不顯示差異。
    line＝模型目前所屬的線（P1-0 addendum ①：停機門檻用這條線的值比較）。"""
    try:
        return wb.policy_diff_notes(policy.diff((acc or {}).get("policy"), policy.read(_DATA_DIR), line=line))
    except policy.PolicyUnreadable:
        return []


def _build_scorecard(acc, blocked=False, line=None):
    """白話成效卡：回答「這個模型好不好」（稽核指出缺的『有效』定義）。回 list[html]。

    2026-10 第三步 3a：新口徑（schema 2）用 ``wb.acceptance_card``（段外／段內、可判定時段、上限、依目前設定）；
    舊紀錄維持原本兩行。3b：附加強檢查一行摘要（可展開說明，§8.4）與設定差異提示；blocked（沒存檔或不符合啟用條件）
    時不顯示「要開啟需要的長度」，避免和擋下原因並排被讀成補救方式。"""
    if not acc.get("available"):
        return [html.Div(f"（驗收未跑：{acc.get('error', '資料不足')}）", style={"fontSize": "13px", "color": "#888"})]
    if acc.get("schema") == 2:
        criteria, err = _current_criteria(acc)
        card = [wb.acceptance_card(acc, criteria),
                wb.fwer_note(acc.get("fwer_rule"), acc=acc, alarm_count=criteria.get("alarm_count", 2), blocked=blocked,
                             window=acc.get("window"), policy_snapshot=acc.get("policy")),
                *_policy_diff_notes(acc, line)]
        if err:
            card.insert(0, wb.notice("判斷規則設定檔無法讀取，以下依建模當時的設定顯示", err, "warning"))
        return card
    fpr, recall = acc.get("holdout_golden_fpr"), acc.get("drift_recall")

    def _row(ok, good, bad):
        return html.Div(("✓ " if ok else "✗ ") + (good if ok else bad),
                        style={"color": _OK if ok else _BAD, "fontSize": "13px", "margin": "2px 0"})

    rows = [_row(bool(acc.get("fpr_ok")),
                 f"正常時不亂報警（誤報 {fpr}，標準 ≤ 5%）",
                 f"正常時會誤報（誤報 {fpr} 超過 5% 標準）")]
    if recall is not None:
        rows.append(_row(acc.get("recall_ok") is not False,
                         f"抓得到已知的異常（抓到 {recall:.0%}）",
                         f"抓不到已知的異常（只抓到 {recall:.0%}）＝形同無效監控"))
    return rows


@app.callback(Output("wizard-bundle", "data"), Output("build-result", "children"),
              Output("registry-refresh", "data", allow_duplicate=True), Output("wizard-pending", "data"),
              Output("wiz-created", "data"),
              Input("btn-build", "n_clicks"), State("wiz-proc", "data"), State("wiz-name", "value"),
              State("dataset", "value"), State("golden-spec", "data"), State("golden-range", "value"),
              State("window", "value"), State("feature-sel", "value"), State("feature-sel", "options"),
              State("wiz-created", "data"),
              State("wiz-sg-value", "value"), State("wiz-sg-actor", "value"), State("wiz-sg-reason", "value"),
              State("wiz-confirm", "value"), State("wiz-confirm-actor", "value"), State("wiz-confirm-note", "value"),
              State(*wb.CURRENT_USER), prevent_initial_call=True, running=wb.busy_controls("build"))
def _build(_n, wp, wiz_name, name, gspec, grange, window, feats, feat_opts, created=None, sg_value=None, sg_actor=None,
           sg_reason=None, confirm=None, confirm_actor=None, confirm_note=None, current_user=None):
    """建立/更換模型（registry）：全新製程先建 placeholder 再建模；既有製程直接登錄新版本。

    2026-10 第三步 3c（D2）：建模一律存成待啟用版本，不再直接成為現役；能不能啟用由下方啟用區依目前設定判斷
    （``_wizard_activation``），這裡只回傳 wizard-pending。驗收跑不起來或模型檔已存在時仍不存檔，寫真正原因。

    P0 收尾（最終驗收：同一個精靈重建多開一條同名產線 tep_tp-2）：全新製程只在這次精靈第一次建模時建立，記在
    wiz-created；之後回頭改設定再建，沿用那條製程新增版本。那條已被刪除時才另建；換了資料源則擋下（請回首頁新增）。

    P1-0（設計 §3.4、使用者裁決 Q2 (a)）：建模前先用目標線的停機門檻（全新線＝全系統預設）檢查「門檻不大於取樣間隔」。
    衝突且第①關沒填這條線的停機門檻（含修改人、理由）→ 在建立產線之前擋下、講對原因；有填 → 建立產線（全新線）後
    先寫入這條線的設定（policy.update_line，稽核同判斷規則設定頁），再取這條線的快照建模。

    P1-7（監控設計 §5.2）：自家資料（資料管理的資料版本）在建立產線之前先過正常基準段規則與第②關人工確認
    （demo.own_data_block；不過就不留下空產線），建模時把確認（核對人、依據）一起存進模型紀錄。

    畫面流程定稿 G1（§1.2 補記名）：建立產線與建模都記在目前使用者名下（原本一律「未具名」）；頁首沒填照樣可建（待啟用
    版本不是上線動作），紀錄寫「未具名」並在結果小字提醒。

    畫面流程定稿 G3（§4.2，不留空殼）：這一下新建的產線，在建模沒有完成的每個出口（寫這條線的停機門檻失敗、建模拋錯、
    模型檔已存在、驗收跑不起來沒存檔）都由 ``_discard_new_line`` 收回（軟刪除、留稽核；已寫入的本線停機門檻一併清除），
    wiz-created 改回只記嘗試次數（``{"attempts": N}``，沒有 process_id），下一次按會用新的內部代號重建、畫面名稱不變。
    沿用的線（同一精靈已存過版本）與既有產線不收回。"""
    gap_note = None
    new_line = None  # G3：這一下新建的產線紀錄（建模沒完成時收回）
    policy_version = None  # G3：這一下寫入新線停機門檻後的設定版本號（收回時一併清除用）
    by = str(current_user or "").strip() or "未具名"
    anon_note = (html.Div("頁首沒有填目前使用者：這次的紀錄（建立產線、建模）寫成「未具名」。", className="pg-help")
                 if by == "未具名" else None)
    wp = wp or {"mode": "new"}
    created = created or None
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    golden = gspec or {"range": list(grange or [0, 600])}  # 連續/勾選/自動 規格；無則退回 RangeSlider 連續
    feats = feats or []
    if feats and len(feats) < 2:  # 子集至少 2（PCA 需求）——前端先擋，給友善訊息
        # 17a：callback 有 5 個輸出（含 wiz-created）；少回一個 Dash 會報錯、使用者看不到提示。wiz-created 不動（這一下沒建線）
        return None, html.Span("❌ 監控參數至少需選 2 個", style={"color": _BAD}), no_update, None, no_update
    all_feats = [o["value"] for o in (feat_opts or [])]
    features = None if (not feats or set(feats) == set(all_feats)) else feats  # 全選→None（全用）；子集→傳清單
    try:
        storage.require_writable(_storage_ctx(), 'registry_write')  # P0-3：資料不見或損壞時不建製程、不建模
        # 2026-10 第三步：建模當下的判斷規則快照隨驗收紀錄保存；設定檔損壞時擋下（不用預設值硬建、不建製程）
        pstate = policy.read(_DATA_DIR)
        reuse = None
        if wp.get("mode") == "build" and wp.get("process_id"):
            pid, dataset = wp["process_id"], wp["dataset"]
            if _workspace_head(wp):
                raise ValueError('此製程已有工作區使用版本，請從「資料管理 → 建立候選／驗證與使用版本」更換。')
            target = AssetStore(_REGISTRY).get_process(pid)
        else:  # 全新製程：選資料源即隱式建製程（item3 快路，不強制先建 placeholder）
            dataset = name
            if not dataset:  # G2 V8：新增產線不沿用上一次的資料，清空後沒選就按建模 → 講明，不建產線
                raise ValueError("請先在第①關選擇資料（新增產線不沿用上一次選的資料）。這次沒有建立產線，也沒有建模。")
            reuse = _created_process(created)
            if reuse and reuse["dataset"] != dataset:
                raise ValueError(f"這次精靈已建立製程「{reuse['display_name']}」（資料源 {wb.dataset_title(reuse['dataset'])}），"
                                 "不能改用另一個資料源再建；要建立另一條產線，請回首頁按「新增製程」。")
            target = reuse
        # P1-0：停機門檻衝突在建立產線之前檢查（不留空線、不把原因說成段外太短）
        eff = policy.effective(pstate, "stop_gap_minutes", policy.line_ref(target))
        conflict = demo.stop_gap_precheck(dataset, eff, line_name=target["display_name"] if target else None,
                                          pid=target["id"] if target else None)
        pending = None
        if conflict:
            nothing = "這次沒有建立產線，也沒有建模。" if target is None else "這次沒有建模。"
            pending = _wizard_pending_value(conflict, sg_value)
            if pending is None:
                raise ValueError(_wizard_gap_text(conflict, target) + nothing)
            if not str(sg_actor or "").strip() or not str(sg_reason or "").strip():
                raise ValueError("請在第①關填寫修改人姓名與理由（寫入這條線的停機門檻要留修改紀錄）。" + nothing)
        confirmation = None
        if _wsd.is_own(dataset):  # P1-7：正常基準段規則與人工確認在建立產線之前檢查（不留空產線）
            confirmation = {"stable": "stable" in (confirm or []), "qualified": "qualified" in (confirm or []),
                            "actor": str(confirm_actor or "").strip(), "note": str(confirm_note or "").strip()}
            block = demo.own_data_block(dataset, golden, window=int(window or 60), features=features,
                                        confirmation=confirmation)
            if block is not None:
                nothing = "這次沒有建立產線，也沒有建模。" if target is None else "這次沒有建模。"
                why = block["block_message"]
                raise ValueError(why["reason"] + (why["remedy"] or "") + nothing)
        if target is not None:
            pid = target["id"]
        else:
            disp = (wiz_name or "").strip() or catalog.describe(dataset)["title"]
            new_line = demo.create_process(_REGISTRY, display_name=disp, dataset=dataset, at=at, by=by,
                                           reserved=storage.reserved_ids(_storage_ctx()))
            pid = new_line["id"]
            _remember()
            created = {"process_id": pid, "dataset": dataset, "display_name": disp,
                       "attempts": int((created or {}).get("attempts") or 0) + 1}  # G3：同一次精靈第幾次建立
        if pending is not None:
            try:
                state = demo.set_line_policy(_REGISTRY, _DATA_DIR, pid, "stop_gap_minutes", pending, by=sg_actor,
                                             reason=sg_reason, expected_version=pstate["version"])
            except ValueError as exc:
                if new_line is not None:  # G3：剛建的線會被收回，不能再叫人「從製程清單按建立監控基準」（死路）
                    raise ValueError(f"這條線的停機門檻沒有寫入：{exc}。這次沒有建模。") from None
                raise ValueError(f"這條線的停機門檻沒有寫入：{exc}。這次沒有建模；可到「監控設定 → 判斷規則設定 → "
                                 "各產線的停機門檻」設定後，再從製程清單按「建立監控基準」。") from None
            if new_line is not None:
                policy_version = int(state["version"])
            gap_note = (f"已寫入「{state['audit'][-1]['line']['display_name']}」的停機門檻 {pending:g} 分鐘"
                        f"（本線設定，修改人 {state['audit'][-1]['by']}；只影響這條線）。")
        snap = policy.snapshot(_DATA_DIR, at=at, line=policy.line_ref(AssetStore(_REGISTRY).get_process(pid)))
        r = demo.build_model_for_process(_REGISTRY, _MODELS_DIR, pid, golden=golden,
                                         window=int(window or 60), at=at, features=features, policy=snap,
                                         confirmation=confirmation, by=by)
    except Exception as e:
        failed = html.Span(f"❌ 建模失敗：{e}", style={"color": _BAD})
        gone, back = False, None
        if new_line is not None:  # G3：這一下新建的產線沒有任何版本 → 收回，不留空殼
            created, back, gone = _discard_new_line(new_line, created, by, at, policy_version)
        if gap_note:  # P1-0：這條線的停機門檻已寫入（有稽核）——照實列出，不讓人以為什麼都沒改
            failed = html.Div([failed, html.Div(gap_note + (_GAP_CLEARED if gone else
                                                            "設定已生效；修正建模問題後再按一次「建立模型」即可。"),
                                                style={"fontSize": "13px", "color": "#51607a"})])
        if back is not None:
            failed = html.Div([failed, back])
        note = _anon_failure_note(anon_note, new_line, created)
        if note is not None:  # 產線已建立（未具名）：照實提醒；G3 收回了也一樣（建立與收回的紀錄都寫成「未具名」）
            failed = html.Div([failed, note])
        return None, failed, no_update, None, created or no_update
    if r.get("saved"):
        _remember()
    acc = r.get("acceptance") or {}
    back, gone = None, False
    if not r.get("saved") and new_line is not None:  # G3：沒存檔＝這一下新建的產線沒有版本 → 收回
        created, back, gone = _discard_new_line(new_line, created, by, at, policy_version)
        if gap_note and gone:
            gap_note += _GAP_CLEARED
    if r.get("block_reason") == "artifact_exists":  # P0-4：不覆寫既有模型檔，說明真正原因（不是波動太大）
        return (None, html.Div([html.Div(gap_note, style={"fontSize": "13px", "color": "#51607a"}) if gap_note else None,
                                html.Div(f"⛔ {r['message']}", style={"color": _BAD, "fontWeight": 500}), back,
                                _anon_failure_note(anon_note, new_line, created)]),
                no_update, None, created or no_update)
    if not r.get("saved"):  # 驗收跑不起來（acceptance_unavailable）：寫真正原因，不存檔
        why = r.get("block_message") or {"reason": acc.get("error") or "驗收無法完成。", "remedy": ""}
        return None, html.Div([
            html.Div(gap_note, style={"fontSize": "13px", "color": "#51607a"}) if gap_note else None,
            html.Div("⛔ 這次沒有存檔：" + why["reason"], style={"color": _BAD, "fontWeight": 500}),
            html.Div(why["remedy"], style={"fontSize": "13px", "color": "#51607a", "marginTop": "4px"}),
            *(_build_scorecard(acc, blocked=True) if acc.get("available") else []),
            back,
            _anon_failure_note(anon_note, new_line, created),
        ]), no_update, None, created or no_update
    m, mod = r["build"], r["model"]
    proc = AssetStore(_REGISTRY).get_process(pid)
    disp_name = proc["display_name"]
    bundle = {"bundle_path": os.path.join(_MODELS_DIR, mod["path"]), "dataset": dataset,
              "process_id": pid, "display_name": disp_name, "model_id": mod["id"]}
    # 3c（D2）：一律只存成待啟用版本；能不能啟用、原因與補救在下方啟用區依目前設定即時判斷（不在這張卡寫死）
    # P0 收尾：卡片標題放進 pattern id 的區塊，啟用（或在別處改變狀態）後由 _wizard_build_head 依目前狀態重畫
    head = html.Div(_build_head_children(mod, disp_name, None),
                    id={"type": "wizard-build-head", "pid": pid, "mid": mod["id"]})
    act_blocked = not (r.get("activation") or {}).get("allowed", False)
    tech = html.Details([
        html.Summary("建模摘要 / 技術細節", style={"fontSize": "12px", "color": "#888", "cursor": "pointer"}),
        html.Div(f"golden {m['golden_range']}，{m['n_golden']} 樣本，監控 {len(m.get('x_columns', []))} 參數"
                 f"，指紋健康度 {m['fingerprint_hi']:.3f}" + ("，含軟測量 Ŷ" if m.get("has_y_health") else "")
                 + (f"｜{acc.get('verdict', '')}" if acc.get("available") else ""),
                 style={"fontSize": "12px", "color": "#888", "marginTop": "4px"})])
    own_notice = wb.own_data_notice(acc, mod.get("provenance")) if _wsd.is_own(dataset) else None  # P1-7（T-W14）
    msg = html.Div([
        head,
        html.Div(gap_note, style={"fontSize": "13px", "color": "#51607a"}) if gap_note else None,
        anon_note,
        own_notice,
        wb.stuck_build_note(m.get("validity")),  # A7（設計 §3.5-I）：卡值提醒（只加字、不擋）
        html.Div("這個模型好不好：", style={"fontSize": "13px", "fontWeight": 500, "marginTop": "6px"}),
        *_build_scorecard(acc, blocked=act_blocked, line=policy.line_ref(proc)),
        tech,
        html.Div("按「下一關」可回播歷史資料看這個版本的表現（待啟用版本回播不建立事件）。",
                 style={"fontSize": "13px", "color": "#51607a", "marginTop": "6px"}),
    ])
    return bundle, msg, _dt.datetime.now().timestamp(), {"process_id": pid, "model_id": mod["id"]}, created or no_update


def _anon_failure_note(anon_note, new_line, created):
    """精靈建模失敗的三個出口（建模拋例外〔含寫本線停機門檻失敗〕、模型檔已存在、沒存檔）共用的「未具名」提醒條件（17a）：
    頁首沒填目前使用者（``anon_note`` 不是 None），而且這一下建立過產線（含已收回）或沿用這次精靈已建立的產線 →
    回傳 ``anon_note``；否則 None（沒有任何紀錄寫成「未具名」時不提醒）。"""
    if anon_note is not None and (new_line is not None or (created or {}).get("process_id")):
        return anon_note
    return None


_GAP_CLEARED = "產線收回時，這條線的停機門檻也一併清除（有修改紀錄）；再按一次「建立模型」會重新寫入第①關填的值。"


def _discard_new_line(rec, created, by, at, policy_version):
    """精靈建模沒有完成：收回這一下新建、一個版本都沒有的產線（畫面流程定稿 G3 §4.2；``demo.discard_new_process``）。

    回傳 (wiz-created 的新值, 接在失敗訊息後的說明, 是否已收回)。收回成功 → wiz-created 只留嘗試次數（下一次按會建新的，
    內部代號換新、畫面名稱不變）；收回本身失敗 → 照實寫「產線已建立但沒有模型，請到監控設定移除」，不吞錯（Rule 12），
    wiz-created 仍帶著那條線（下一次按沿用它，不再多一條）。"""
    attempts = int((created or {}).get("attempts") or 1)
    try:
        demo.discard_new_process(_REGISTRY, _DATA_DIR, rec["id"], created_at=rec["created_at"], by=by, at=at,
                                 attempt=attempts, line_policy_version=policy_version)
    except Exception as exc:  # noqa: BLE001 - 收回失敗照實寫出
        return created, html.Div(f"⚠ 產線已建立但沒有模型，請到監控設定移除「{rec['display_name']}」"
                                 f"（系統收回失敗：{exc}）。", style={"color": _BAD, "fontSize": "13px"}), False
    return {"attempts": attempts}, html.Div(
        f"這次沒有留下產線（剛建的「{rec['display_name']}」已收回，紀錄在監控設定的「已移除的製程」）。"
        "請修正上面的問題後再按一次「建立模型」；重試會用新的內部代號（畫面名稱不變）。",
        style={"fontSize": "13px", "color": "#51607a", "marginTop": "4px"}), True


def _created_process(created):
    """這次精靈已建立、仍存在（未刪除）的製程紀錄；沒有、已刪除或登錄讀不到（交給 require_writable 擋）時回 None。"""
    if not (created or {}).get("process_id"):
        return None
    try:
        p = AssetStore(_REGISTRY).get_process(created["process_id"])
    except (KeyError, OSError, ValueError):
        return None
    return None if p.get("deleted") else p


def _build_head_children(m, disp_name, cur):
    """第④關建模結果卡的標題（P0 收尾）：依這個版本目前的狀態寫，不寫死建模當下的「還不是現役」。"""
    sub = {"fontSize": "13px", "color": "#51607a"}
    if m.get("pending_activation") is True:
        return [html.Div(f"✅ 已存成待啟用版本：{disp_name}（v{m['version']}）", style={"color": _OK, "fontWeight": 500}),
                html.Div("還不是現役：通過下方的啟用條件、按「啟用為現役」之後，首頁才會改用這個版本。", style=sub)]
    if cur is not None and cur["id"] == m["id"]:
        from health_index.deploy import activation
        if activation.is_unverified(m):  # P1-M4b 收尾 (2)：與第⑤關、首頁、版本表同一個標示
            return [html.Div(f"✅ 已啟用為現役：{disp_name}（v{m['version']}{activation.UNVERIFIED_TAG}）",
                             style={"color": "#c2410c", "fontWeight": 600}),  # 與首頁版本欄同一套橘字
                    html.Div("首頁與產線頁已改用這個版本。下方是建模當時的驗收結果。" + wb.UNVERIFIED_ACTIVE_NOTE,
                             style=sub)]
        return [html.Div(f"✅ 已啟用為現役：{disp_name}（v{m['version']}）", style={"color": _OK, "fontWeight": 500}),
                html.Div("首頁與產線頁已改用這個版本。下方是建模當時的驗收結果。", style=sub)]
    return [html.Div(f"這個版本（v{m['version']}）目前不是現役，也不是待啟用", style={"fontWeight": 500}),
            html.Div("可能已有其他版本啟用或已刪除，請到「版本與驗收紀錄」確認。", style=sub)]


@app.callback(Output({"type": "wizard-build-head", "pid": ALL, "mid": ALL}, "children"),
              Input("registry-refresh", "data"), Input("activate-result", "data"),
              State({"type": "wizard-build-head", "pid": ALL, "mid": ALL}, "id"), prevent_initial_call=True)
def _wizard_build_head(_refresh=0, _activated=None, ids=None):
    """啟用（或刪除、在別處啟用別的版本）之後，第④關卡片標題依目前狀態重畫（最終驗收：啟用成功後上方仍寫「還不是現役」）。"""
    out = []
    for key in ids or []:
        m = _model_record(key["pid"], key["mid"])
        try:
            store = AssetStore(_REGISTRY)
            cur, disp = store.current_model(key["pid"]), store.get_process(key["pid"])["display_name"]
        except (KeyError, OSError, ValueError):
            m = None
        out.append(no_update if m is None else _build_head_children(m, disp, cur))
    return out


def _model_record(pid, model_id):
    """registry 中的模型紀錄（含已刪）；登錄讀不到或找不到回 None。"""
    try:
        return next((m for m in AssetStore(_REGISTRY).list_models(pid, include_deleted=True) if m["id"] == model_id),
                    None)
    except (KeyError, OSError, ValueError):
        return None


def _activation_panel(m, pid, *, where, actor):
    """啟用區（依目前設定即時判斷）；精靈第④關與版本紀錄頁共用。actor＝目前使用者（G1 §1.2 帶入啟用人欄）。"""
    criteria, err = _current_criteria()
    store = AssetStore(_REGISTRY)
    return wb.activation_panel(m, current=store.current_model(pid), criteria=None if err else criteria,
                               policy_error=err, bound=bool(_workspace_head({"process_id": pid})), where=where,
                               actor=actor)


@app.callback(Output("wizard-activate", "children"), Input("wizard-pending", "data"),
              Input("registry-refresh", "data"), Input("policy-refresh", "data"), State(*wb.CURRENT_USER))
def _wizard_activation(pending, _refresh=0, _policy_refresh=0, actor=None):
    """第④關啟用區：每次依目前判斷規則重算（改了設定或啟用後即時更新，不沿用建模當下的判定）。"""
    if not pending or not pending.get("model_id"):
        return ""
    m = _model_record(pending["process_id"], pending["model_id"])
    if m is None:
        return wb.notice("找不到這個版本", "登錄讀不到或版本已不存在，請到「版本與驗收紀錄」確認。", "unknown")
    return html.Div([html.Div("啟用", style={"fontWeight": 500, "marginBottom": "4px"}),
                     _activation_panel(m, pending["process_id"], where="wizard", actor=actor)],
                    className="pg-panel")


@app.callback(Output("wizard-source", "children"), Input("wizard-pending", "data"), Input("registry-refresh", "data"),
              Input("src-result", "data"), State(*wb.CURRENT_USER))
def _wizard_source(pending, _refresh=0, result=None, actor=None):
    """第⑤關「之後的新資料從哪裡來？」資料來源卡（§9.5）：收資料與評分分兩行；自家資料的線可在這裡綁檔案資料來源。"""
    pid = (pending or {}).get("process_id")
    if not pid:
        return None
    info = _ds.card_data(_DATA_DIR, _REGISTRY, _MODELS_DIR, pid)
    return html.Div([html.Div("之後的新資料從哪裡來？（可以之後再到產線頁設定）", style={"fontWeight": 500, "marginBottom": "4px"}),
                     _ds.source_card(info, where="wizard", result=result, actor=actor)])


@app.callback(Output("wp5-text", "children"), Input("wizard-pending", "data"), Input("registry-refresh", "data"))
def _wizard_done(pending, _refresh=0):
    """第⑤關文字依第④關這個版本目前的狀態（3e 行為驗證者）：剛啟用成功時不得再寫「待啟用版本已保存。啟用前…」。"""
    m = _model_record(pending["process_id"], pending["model_id"]) if (pending or {}).get("model_id") else None
    if m is None or m.get("pending_activation") is True:
        return _DONE_PENDING_TEXT
    try:
        cur = AssetStore(_REGISTRY).current_model(pending["process_id"])
    except (KeyError, OSError, ValueError):
        cur = None
    if cur is not None and cur["id"] == m["id"]:
        from health_index.deploy import activation
        tag = activation.UNVERIFIED_TAG if activation.is_unverified(m) else ""  # P1-M4b：與首頁同一個標示
        return (f"已啟用為現役（v{m['version']}{tag}）：首頁與產線頁改用這個版本。"
                "下一步可以回播歷史資料看它的表現。待辦由自動監控開立；看產線頁不會新增待辦。"  # G2 V16（P1-M3 起）
                "每次建模都會留下一個版本，可在「版本與驗收紀錄」查看。此動作不代表已接入現場。")
    return (f"這個版本（v{m['version']}）目前不是現役，也不是待啟用（可能已有其他版本啟用或已刪除），"
            "請到「版本與驗收紀錄」確認。此動作不代表已接入現場。")


@app.callback(Output("legacy-navmsg", "children", allow_duplicate=True), Input("wizard-bundle", "data"),
              Input("screen", "data"), prevent_initial_call=True)
def _clear_build_hint(bundle, _screen=None):
    """模型建好後（或用「繼續上次的基準設定」回到精靈時已有模型），清掉建模完成前按「下一關」留下的
    「請先按『建立模型』…」，避免和上方的驗收卡互相矛盾（3e 行為驗證者）。還沒有模型時提示仍成立，不動。"""
    return "" if (bundle or {}).get("bundle_path") else no_update


@app.callback(Output("registry-refresh", "data", allow_duplicate=True), Output("activate-result", "data"),
              Input({"type": "activate-model", "mid": ALL, "where": ALL}, "n_clicks"),
              State({"type": "activate-actor", "mid": ALL, "where": ALL}, "value"),
              State({"type": "activate-note", "mid": ALL, "where": ALL}, "value"),
              State({"type": "activate-ack", "mid": ALL, "where": ALL}, "value"),
              prevent_initial_call=True)
def _activate(_clicks, actors, notes, acks=None, triggered=None):
    """「啟用為現役」：關卡在 registry 層（依目前設定），這裡只收姓名／理由；被擋時寫真正原因。
    P1-M4b：acks＝「我了解這個模型抓偏移的能力沒有驗證過」勾選（與按鈕依序對應），原樣交給 registry 判斷（使用者
    裁決 Q-M1 (b)：沒有標準答案的資料只豁免「偵測力未驗證」，要勾確認並填理由）。

    3c 第 2 輪複驗：結果只存進 activate-result（含哪個版本、在哪一區按、時間），由 ``_wizard_activate_feedback`` ／
    ``_history_activate_feedback`` 依目前顯示的版本／產線與目前現役決定要不要顯示，換版本、換線或在別處啟用後不殘留。

    畫面流程定稿 G1（§1.2）：不再把啟用人記在這台瀏覽器（activate-actor-last 退場）；啟用人欄改由目前使用者帶入。"""
    t = triggered or ctx.triggered_id
    if triggered is None:
        if not isinstance(t, dict) or not ctx.triggered[0].get("value"):
            return (no_update,) * 2  # 重新掛載的按鈕不是新的點擊
        i = [x["id"] for x in ctx.inputs_list[0]].index(t)
    else:
        i = 0
    actor, note = (actors[i] or "").strip(), (notes[i] or "").strip()
    ack = bool((acks or [])[i]) if acks is not None and i < len(acks) else False

    def result(ok, title, text):
        return {"mid": t["mid"], "where": t.get("where"), "ok": ok, "title": title, "text": text,
                "ts": _dt.datetime.now().timestamp()}
    if not actor:
        return no_update, result(False, "沒有啟用", "請填寫啟用人姓名／工號。")
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        rec = demo.activate_model_for_process(_REGISTRY, _MODELS_DIR, _DATA_DIR, t["mid"], by=actor, at=at, note=note,
                                              storage_ctx=_storage_ctx(), acknowledge_unverified=ack)
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        return no_update, result(False, "沒有啟用", str(exc))
    _remember()
    from health_index.deploy import activation
    if activation.is_unverified(rec):  # P1-M4b：講清楚標示與意義（收尾 (1)：不用「試用」，這是正式設為現役）
        done = result(True, f"已{activation.ACTIVATE_UNVERIFIED}",
                      f"v{rec['version']} 已設為現役（{actor}，沒有期限）；首頁與產線頁改用這個版本，自動監控會用"
                      f"它評分、開待辦。首頁、產線頁與每件待辦都標「{activation.PERFORMANCE_UNVERIFIED}」：抓不抓得到偏移沒有"
                      "驗證過，沒有告警不代表沒有偏移。")
        return done["ts"], done
    done = result(True, "已啟用為現役", f"v{rec['version']} 已設為現役（{actor}）；首頁與產線頁改用這個版本。")
    return done["ts"], done


@app.callback(Output({"type": "activate-model", "mid": MATCH, "where": MATCH}, "disabled"),
              Input({"type": "activate-ack", "mid": MATCH, "where": MATCH}, "value"),
              Input({"type": "activate-actor", "mid": MATCH, "where": MATCH}, "value"),
              State({"type": "activate-meta", "mid": MATCH, "where": MATCH}, "data"), prevent_initial_call=True)
def _ack_gate(value, actor=None, meta=None):
    """「啟用為現役」按鈕的停用：「可以啟用」時，效能未驗證沒勾「我了解…」→ 停用（P1-M4b 收尾 (6)；registry 仍會拒絕，
    雙重把關）；畫面流程定稿 G1（§1.3）另加：啟用人姓名空白 → 停用（最終鈕寫明以誰的名義，沒有名字不能按）。
    不能啟用的版本（meta.allowed 為假）不動按鈕（維持啟用區依啟用條件畫出的停用）。"""
    meta = meta or {}
    if not meta.get("allowed"):
        return no_update
    return (bool(meta.get("unverified")) and not bool(value)) or not str(actor or "").strip()


def _refresh_ts(value):
    """registry-refresh／policy-refresh 的值（時間戳；初值 0）轉成數字，非數字當 0。"""
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _activate_feedback_view(res, pid, refresh, policy_refresh):
    """依目前狀態判斷啟用結果還成不成立：成功＝該版本仍是 pid 這條線的現役；失敗＝之後登錄與設定都沒變。

    版本不屬於 pid（換線）、已不是現役（在別處啟用了別的版本、已刪除）或登錄讀不到時一律不顯示，不沿用舊訊息。"""
    if not res or not pid or not res.get("mid"):
        return ""
    try:
        store = AssetStore(_REGISTRY)
        if not any(m["id"] == res["mid"] for m in store.list_models(pid, include_deleted=True)):
            return ""
        cur = store.current_model(pid)
    except (KeyError, OSError, ValueError):
        return ""
    if res.get("ok"):
        still = cur is not None and cur["id"] == res["mid"]
        return wb.notice(res["title"], res["text"]) if still else ""
    ts = float(res.get("ts") or 0)
    if _refresh_ts(refresh) > ts or _refresh_ts(policy_refresh) > ts:
        return ""  # 之後登錄或設定改變過：失敗原因可能已不成立，交給上方即時重算的啟用區
    return wb.notice(res["title"], res["text"], "warning")


@app.callback(Output("wizard-activate-feedback", "children"), Input("activate-result", "data"),
              Input("wizard-pending", "data"), Input("registry-refresh", "data"), Input("policy-refresh", "data"))
def _wizard_activate_feedback(res, pending, refresh=0, policy_refresh=0):
    """第④關的啟用結果：只在第④關正顯示那個版本、且結果仍成立時顯示（換版本、換線就清掉）。"""
    if not res or res.get("where") != "wizard" or not pending or pending.get("model_id") != res.get("mid"):
        return ""
    return _activate_feedback_view(res, pending.get("process_id"), refresh, policy_refresh)


@app.callback(Output("history-activate-feedback", "children"), Input("activate-result", "data"),
              Input("hist-proc", "data"), Input("registry-refresh", "data"), Input("policy-refresh", "data"))
def _history_activate_feedback(res, pid, refresh=0, policy_refresh=0):
    """版本紀錄頁的啟用結果：只在正顯示那個版本所屬的產線、且結果仍成立時顯示（換線就清掉）。"""
    if not res or res.get("where") != "history":
        return ""
    return _activate_feedback_view(res, pid, refresh, policy_refresh)


def _chart_time(value):
    """異常證據圖的 x 軸時間（P1-6 A3 驗證者：與起點標註「12:30（台灣時間）」同一個口徑）：有時區 → 換成台灣時間的
    牆鐘寫法、不帶時差（Plotly 會忽略字串裡的時差直接照牆鐘畫，UTC 原字串會比標註差 8 小時）；沒有時區、不是字串
    （列號）或讀不懂 → 原樣，不猜。"""
    import pandas as pd
    if not isinstance(value, str):
        return value
    try:
        t = pd.Timestamp(value)
    except (TypeError, ValueError):
        return value
    if pd.isna(t) or t.tzinfo is None:
        return value
    return t.tz_convert("Asia/Taipei").tz_localize(None).strftime("%Y-%m-%d %H:%M:%S")


def _chart_axis_title(pts):
    """橫軸標題標明口徑（shown_time 規則）：資料時間都有時區 → 「時間（台灣時間）」；都沒有 → 「時間（資料未標時區）」；
    即時線（``ts_local``，P1-6 B 起換成台灣時間牆鐘）→「時間（台灣時間）」；只有列號或混雜 → 「時間」（維持原樣）。"""
    import pandas as pd
    if any(p.get("ts_local") for p in pts):
        return "時間（台灣時間）"
    zones = set()
    for p in pts:
        ts = p.get("ts")
        if not ts:
            return "時間"
        try:
            t = pd.Timestamp(str(ts))
        except (TypeError, ValueError):
            return "時間"
        zones.add(None if pd.isna(t) else t.tzinfo is not None)
    return {frozenset({True}): "時間（台灣時間）", frozenset({False}): "時間（資料未標時區）"}.get(frozenset(zones), "時間")


def _timeline_fig(pts, threshold):
    """健康時間線圖（共用：_run 初繪 + 門檻 slider 重繪）。threshold 控制門檻線位置（what-if）。
    P1-6（A2）：點的顏色只看告警結果（``workbench.point_colors``，與產線明細同一套，不用真值上色）；hover 寫換線回來
    判定的短標籤；回歸段起點直線與回歸期淡灰底只靠 point 自己的欄位（slider 只拿 tl-store 的點重畫時也保留）。
    P1-6 A3：有時區的資料時間一律經 ``_chart_time`` 換成台灣時間再畫（曲線、告警、起點線、底色、換模型線同一口徑，
    與起點標註一致）；下鑽只用 customdata 的 [start, win]，不受影響。"""
    xs = [p.get("ts_local") or _chart_time(p.get("ts")) or p["start"] for p in pts]  # ts_local：即時線的台灣時間牆鐘（P1-6 B 起經 _chart_time，D-12）
    colors = wb.point_colors(pts)
    custom = [[p.get("spe_mean"), p.get("gsi_mean"),
               "｜".join(x for x in (f"換線回來：{p['reentry_zh']}" if p.get("reentry_zh") else "",
                                     f"{p['model_label']}｜停機門檻 {float(p['stop_gap_minutes']):g} 分鐘"
                                     if p.get("model_label") and p.get("stop_gap_minutes") is not None else "") if x),
               p.get("stream_id"), p["start"], p["end"] - p["start"]]
              for p in pts]  # 末兩位 [start, win]：A20 下鑽用該點確切窗（=bundle.window 掃出）、非重算；即時線另標模型版本與停機門檻
    # 倒數第三位＝即時線的資料流（接續的資料流列號從 0 重來，同列號要靠它分；C1 下鑽）
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xs, y=[p["health_index"] for p in pts], mode="lines+markers",
                  marker={"color": colors, "size": 9}, line={"color": "#999"}, name="健康指標", customdata=custom,
                  hovertemplate="時間 %{x}<br>健康度 %{y:.3f}<br>SPE %{customdata[0]}　GSI %{customdata[1]}<br>%{customdata[2]}<extra></extra>"))
    fig.add_trace(go.Scatter(x=xs, y=[p.get("confidence") for p in pts], mode="lines",
                  line={"color": _CONF, "dash": "dot"}, name="可信度",
                  customdata=[[p.get("stream_id"), p["start"], p["end"] - p["start"]] for p in pts],  # A21+A20：帶 [start,win]
                  hovertemplate="時間 %{x}<br>可信度 %{y:.3f}<extra></extra>"))
    al = [(x, p["health_index"], p["start"], p["end"] - p["start"], p.get("stream_id"))
          for x, p in zip(xs, pts) if p["persisted_alarm"]]
    if al:
        fig.add_trace(go.Scatter(x=[a[0] for a in al], y=[a[1] for a in al], mode="markers",
                      marker={"symbol": "x", "color": _BAD, "size": 14}, name="告警",
                      customdata=[[a[4], a[2], a[3]] for a in al]))  # 末兩位 [start, win]、倒數第三位資料流
    fig.add_hline(y=threshold, line_dash="dash", line_color="#888", annotation_text=f"門檻 {threshold}")
    def _x_end(i):  # 淡灰底右緣＝回歸期最後一窗的結束（有時間戳用窗末列時間，沒有就用列號）
        p = pts[i]
        if p.get("ts_local"):
            return xs[i]
        return _chart_time(p.get("evaluated_at") or p["end"]) if p.get("ts") else p["end"]
    wb.reentry_marks(fig, pts, x_of=lambda i: xs[i], x_end_of=_x_end)
    for x, p in zip(xs, pts):  # P1-M6（§9.2）：即時線換模型、改停機門檻的那一點畫垂直線並標註
        if p.get("epoch_mark"):
            fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, yref="paper", line={"color": _ACCENT, "dash": "dash"})
            fig.add_annotation(x=x, y=1, yref="paper", text=p["epoch_mark"], showarrow=False, xanchor="left",
                               font={"size": 11, "color": _ACCENT})
    fig.update_layout(yaxis={"title": "健康指標 (1=健康)", "range": [0, 1.05]},
                      xaxis={"title": _chart_axis_title(pts)}, height=420, legend={"orientation": "h"})
    return fig


def _validity_ctx(line=None):
    """A7（GAP-R1.1.1.2-a）：卡值檢查的評分設定（判斷規則讀不到 → 往外丟 PolicyUnreadable，呼叫端照既有規則處理）。
    A8（b1）：line＝這條線（``policy.line_ref``），套用這條線的「不檢查卡值」例外（與自動監控同一份設定）；宣告檔讀不到
    → 往外丟 FaultsUnreadable（呼叫端明講、不評分，不改用沒有例外的設定）。"""
    from health_index.deploy import validity_context
    return validity_context.context(_DATA_DIR, line)


def _bundle_line(bundle):
    """A8（b1）：bundle 的產線（例外紀錄要對到哪一條線）；沒有 process_id 或登錄查不到 → None（沒有例外）。"""
    pid = (bundle or {}).get("process_id")
    if not pid:
        return None
    try:
        return policy.line_ref(AssetStore(_REGISTRY).get_process(pid))
    except (KeyError, ValueError, OSError):
        return None


def _bundle_stop_gap(bundle):
    """異常證據與 CSV 用的停機門檻（P1-0 §3.3 #9–#10）：bundle 有 process_id → 這條線的值（登錄找不到 → ValueError，
    不猜成全系統值）；沒有 process_id（直接呼叫或舊狀態）→ 全系統預設並標「未綁產線」（維持既有行為；不拿資料集名稱
    當產線代號去查）。設定檔損壞 → PolicyUnreadable。"""
    pid = (bundle or {}).get("process_id")
    if pid:
        return {**demo.line_stop_gap(_REGISTRY, _DATA_DIR, pid), "unbound": False}
    eff = policy.resolve(_DATA_DIR, "stop_gap_minutes", None)
    return {"value": eff["value"], "source": "global", "line_name": None, "line": None, "unbound": True}


def _pending_model(bundle):
    """回播的 bundle 若對到 registry 中 ``pending_activation is True`` 的紀錄，回傳該紀錄；其餘一律 None（相容紅隊 M3：
    沒有 process_id、對不到紀錄、登錄讀不到時維持現行行為，不擴大擋事件的範圍）。"""
    m = _bundle_model(bundle)
    return m if m is not None and m.get("pending_activation") is True else None


def _unverified_notice(bundle):
    """異常證據頁：回播的是啟用為現役（效能未驗證）的模型時，與首頁、產線頁同一個標示（P1-M4b，使用者裁決 Q-M1 (b)）。"""
    from health_index.deploy import activation
    m = _bundle_model(bundle)
    if not activation.is_unverified(m):
        return None
    assert m is not None
    return wb.notice(f"v{m['version']}{activation.UNVERIFIED_TAG}",
                     "這個模型抓不抓得到偏移沒有驗證過（資料沒有已知偏移的時段）。分數與告警照常計算，"
                     "但沒有告警不代表沒有偏移。", "warning")


def _bundle_model(bundle):
    """回播的 bundle 對到的 registry 模型紀錄：有 ``model_id`` 比 id，沒有（L1 之前產線頁存的舊 bundle）比 bundle 檔名；
    沒有 process_id、對不到紀錄、登錄讀不到 → None。"""
    pid = (bundle or {}).get("process_id")
    if not pid:
        return None
    try:
        models = AssetStore(_REGISTRY).list_models(pid, include_deleted=True)
    except (KeyError, OSError, ValueError):
        return None
    name = os.path.basename(str(bundle.get("bundle_path") or ""))
    return next((x for x in models if x["id"] == bundle.get("model_id")), None) if bundle.get("model_id") else \
        next((x for x in models if os.path.basename(str(x.get("path") or "")) == name), None)


def _reentry_todo_args(sg):
    """異常證據頁「換線回來的那一段」的待辦欄輸入（P1-6 A3，§5.1；與產線明細同一份）：這條線的待辦、自動監控狀態、
    線身分。沒綁產線（不知道是哪條線）或待辦紀錄讀不到 → 不給（表格沒有待辦欄，不寫「尚未開待辦」；讀不到的原因由
    頁面上方的資料夾提醒說明）。自動監控狀態讀不到 → 照樣查待辦，查不到時寫「自動監控狀態讀不到」。"""
    from health_index.deploy import monitor
    line = sg.get("line")
    if sg.get("unbound") or not line:
        return {}
    try:
        incidents = IncidentStore(_INCIDENTS).list(product=line["id"])
    except (ValueError, OSError):
        return {}
    try:
        status = monitor.status(_MODELS_DIR, _DATA_DIR)
    except Exception as exc:  # noqa: BLE001 —— 只是說明文字，不影響評分畫面
        status = {"state": "unknown", "tone": "unknown", "text": f"自動監控狀態讀不到：{exc}", "lines": {}}
    return {"incidents": incidents, "monitor_status": status, "line": line}


def _monitor_notice(pid):
    """異常證據頁頂端（監控設計 §9.3、D-24）：這一頁只顯示評分、不開待辦；寫出自動監控上次何時跑過。
    「立即檢查這條線」按鈕在版面固定位置（``monitor-check``）。讀狀態失敗不影響評分畫面。"""
    from health_index.deploy import monitor
    try:
        s = monitor.status(_MODELS_DIR, _DATA_DIR)
    except Exception as exc:  # noqa: BLE001 —— 只是說明文字
        return wb.notice("待辦由自動監控開立", f"這一頁只顯示評分結果，不會開待辦。自動監控狀態讀不到：{exc}", "unknown")
    run = s.get("last_run") or s.get("last_check")
    if run is None:
        last = "自動監控還沒有執行過：沒人開網頁時不會評分、也不會開待辦，請依手冊設定排程"
    else:
        last = f"上次 {wb.shown_time(run.get('finished_at') or run.get('started_at'))}"
    hint = "；可按下方「立即檢查這條線」馬上跑一次（只處理這條線）" if pid else ""
    note = None
    if pid:  # 改過停機門檻：時間線依目前門檻重算，之前的待辦依當時門檻（lifecycle §6.3.1-4）
        try:
            ref = policy.line_ref(AssetStore(_REGISTRY).get_process(pid))
            body = s["lines"].get(monitor.line_key(ref)) if ref and ref.get("created_at") else None
            note = wb.epoch_threshold_note(body)
        except (KeyError, ValueError, OSError):
            note = None
    return wb.notice("待辦由自動監控開立", f"這一頁只顯示評分結果，不會開待辦。待辦由自動監控開立（{last}）{hint}。"
                     + (note or ""), "info" if run is not None else "unknown")


# TF-3 (b)：綁了資料來源的線，按「立即檢查這條線」之後，下方完整趨勢 5 分鐘內不重算（_run_view、_RUN_FRESH_SECONDS 不改）
F5_HINT = "這一區 5 分鐘內不重算；要看最新結果請按 F5 重新整理。"


@app.callback(Output("monitor-check-result", "children"), Input("monitor-check", "n_clicks"),
              State("bundle-store", "data"), prevent_initial_call=True, running=wb.busy_controls("monitor_check"))
def _monitor_check_now(n_clicks, bundle):
    """「立即檢查這條線」（§9.3）：在網頁裡跑一次自動監控、只處理這條線；拿不到 monitor.lock → 明講、不等。"""
    if not n_clicks:
        return no_update
    pid = (bundle or {}).get("process_id")
    if not pid:
        return wb.notice("這個模型沒有綁定產線", "自動監控只評登錄裡的產線；請從首頁或監控設定進入這條線。", "unknown")
    from health_index.deploy import monitor
    try:
        rep = monitor.run_once(_MODELS_DIR, _DATA_DIR, only=pid, interactive=True)
    except Exception as exc:  # noqa: BLE001
        return wb.notice("這次檢查沒有完成", str(exc), "warning")
    if rep.status == "busy":
        return wb.notice("自動監控正在執行", "排程或監控視窗正在跑這一輪，請稍後再看結果（不會重複開案）。", "unknown")
    if rep.fatal:
        title = "自動監控意外中止" if rep.fatal.get("code") == monitor.UNEXPECTED else "自動監控無法開始"
        return wb.notice(title, rep.fatal.get("message") or "", "warning")
    line = next(iter(rep.lines.values()), {})
    if line.get("failed"):
        return wb.notice("這條線檢查失敗", line.get("message") or "", "warning")
    text = str(line.get("message") or "完成").rstrip("。")
    if "created" not in line:  # P1-M4 收尾：沒有評分（沒有現役模型、這輪沒輪到等）就沒有寫待辦，不能說「已寫入」
        return wb.notice("這條線這次沒有評分", text + "。", "unknown")
    if line.get("switched"):  # 主代理（收尾驗證 minor）：這輪剛切換使用版本、本輪不寫待辦——同樣不能接「已寫入」
        return wb.notice("這條線這次沒有寫待辦", text + "。", "unknown")
    tail = F5_HINT if line.get("mode") == "stream" else ""
    return wb.notice("已檢查這條線", text + "。結果已寫入待辦清單。" + tail)


# ---------- 產線頁下方的完整趨勢與逐段證據（L1：原「異常證據」頁；_run 本體與回傳不變，Dash 註冊改由 _run_view 包裝）----------
def _run(screen, bundle, name, window):
    """這條線的完整時間線、品質圖與狀態區（回傳 (狀態區, 時間線圖, 品質圖, tl-store 的點)）。L1：只在產線頁計算
    （``wb.LINE_SCREENS``；舊名 results 只為相容）；沒有 bundle＝這條線沒有現役模型。"""
    if screen not in wb.LINE_SCREENS:
        return "", go.Figure(), go.Figure(), []
    if not bundle:  # L1 §2.2：沒有現役模型的線（不再寫「請先建立模型」）；L2：分頁有了，指到「模型與版本」分頁
        return (wb.notice("這條線還沒有現役模型", "沒有可看的趨勢；請按上方「管理此製程的監控基準」建立模型，或到上方「模型與版本」"
                          "分頁啟用待啟用的版本。", "unknown"), go.Figure(), go.Figure(), [])
    live = _live_view(bundle)
    if live is not None:  # P1-M6（§9.3、C1）：即時線讀自動監控已存的分數（與首頁、產線明細同一份），不回播建模資料
        return _live_result(bundle, live)
    if _workspace_head(bundle):
        return _workspace_result(bundle)
    if not _registered_process_active(bundle):
        return wb.notice("此製程已移除或無法讀取", "請回監控設定確認製程。這次不會回播或建立告警。", "unknown"), go.Figure(), go.Figure(), []
    name = bundle.get("dataset") or name      # 製程綁定的資料源（解耦後評分用 dataset，非 process_id）
    pid = bundle.get("process_id") or name    # incident 綁 process_id（解孤兒事件對齊）
    try:  # P1-0：停機門檻取這條線的設定；設定檔或登錄損壞時明講、不評分（不改用預設值）
        sg = _bundle_stop_gap(bundle)
    except policy.PolicyUnreadable as exc:
        return wb.notice("判斷規則設定檔無法讀取", str(exc), "warning"), go.Figure(), go.Figure(), []
    except ValueError as exc:
        return wb.notice("無法判斷這條線的停機門檻", str(exc), "unknown"), go.Figure(), go.Figure(), []
    rec = _bundle_model(bundle) or {}  # P1-6（A2）：所選模型紀錄（含待啟用版本）的驗收證據；查不到＝未驗證（保守）
    try:  # A8（b1）：這條線的例外；宣告檔讀不到 → 明講、不評分（不改用沒有例外的設定）
        vctx = _validity_ctx(sg.get("line"))
    except FaultsUnreadable as exc:
        return wb.notice(wb.FAULTS_TITLE, wb.faults_text(exc), "warning"), go.Figure(), go.Figure(), []
    try:
        tl = demo.score_timeline(bundle["bundle_path"], name, window=None,  # A20：用 bundle.window 單一真相（非精靈輸入）
                                 stop_gap_minutes=sg["value"], stop_gap_source=sg["source"], line_name=sg["line_name"],
                                 acceptance=rec.get("acceptance"), activation_mode=rec.get("activation_mode"),
                                 validity=vctx)
    except Exception as e:
        return html.Span(f"❌ 模擬失敗：{e}", style={"color": _BAD}), go.Figure(), go.Figure(), []
    tl["stop_gap_unbound"] = sg["unbound"]
    pts = tl["points"]
    evidence = tl.get("all_points", pts)
    if _workspace_head(bundle):
        return _workspace_result(bundle)
    # P0-3：上次的使用版本在目前工作區找不到 → 不顯示舊模型 v1 的結果；事件資料不見或損壞 → 照常評分（說明照列）。
    st = storage.inspect(_storage_ctx())
    if pid in st.lines:
        return wb.notice("這條線的使用版本找不到", st.lines[pid], "unknown"), go.Figure(), go.Figure(), []
    events_blocked = st.blocks("open_incident", pid)
    pending_rec = _pending_model(bundle)  # 3c：回播待啟用版本只看表現
    # P1-M3（監控設計 D-24、lifecycle §6.3.1-5：事件只有一個寫入者）：這一頁只顯示評分結果，**不開待辦**；
    # 待辦一律由自動監控開立（沒人開網頁也會開）。頁面提供「立即檢查這條線」（在網頁裡跑一次自動監控、只處理這條線）。
    all_alarmed = [p for p in evidence if p["persisted_alarm"]]
    tag_map = demo.tag_map_for(_MODELS_DIR, name)  # 肇因也顯 DCS 位號（紅隊現場工程師）

    def _detail(p):
        return demo.incident_detail(bundle["bundle_path"], name, p["start"], p["end"], tag_map=tag_map, validity=vctx)
    worst = min(all_alarmed, key=lambda p: p["health_index"]) if all_alarmed else None
    worst_top = _detail(worst)["top_cause"] if worst is not None else None  # 下鑽較慢：算完再確認使用版本
    if _workspace_head(bundle):  # 計算期間這條線剛被切到工作區版本：顯示新版本，不顯示舊模型的結果
        return _workspace_result(bundle)
    # ymap 的 x 與健康時間線同一口徑（P1-6 A3 第二輪驗證者：有時區換成台灣時間、沒有時區照原樣；同頁兩張圖不得差 8 小時）
    xs = [_chart_time(p.get("ts")) or p["start"] for p in pts]
    fig = _timeline_fig(pts, 0.6)
    ymap = go.Figure()
    if tl.get("has_y_mapping"):
        yhat = [p.get("yhat_mean") for p in pts]
        band = [p.get("yhat_band") or 0 for p in pts]
        up = [h + b if h is not None else None for h, b in zip(yhat, band)]
        lo = [h - b if h is not None else None for h, b in zip(yhat, band)]
        ymap.add_trace(go.Scatter(x=xs + xs[::-1], y=up + lo[::-1], fill="toself",
                       fillcolor="rgba(21,101,192,0.12)", line={"color": "rgba(0,0,0,0)"},
                       name="conformal 帶（近似覆蓋）", hoverinfo="skip"))
        ymap.add_trace(go.Scatter(x=xs, y=yhat, mode="lines", line={"color": _CONF}, name="Ŷ 軟測量預測"))
        ya = [(x, p["y_actual_mean"]) for x, p in zip(xs, pts) if p.get("y_actual_mean") is not None]
        if ya:
            ymap.add_trace(go.Scatter(x=[a[0] for a in ya], y=[a[1] for a in ya], mode="markers",
                           marker={"color": _BAD, "size": 6}, name="實際 Y（量測到達）"))
        gy = tl.get("golden_yhat_mean")  # 增量8：golden 期預測品質基準線（Ŷ 水準漂移的參考）
        if gy is not None:
            ymap.add_hline(y=gy, line_dash="dot", line_color=_OK, annotation_text="golden Ŷ 基準")
        qx = [(x, p.get("yhat_mean")) for x, p in zip(xs, pts) if p.get("y_quality_persisted")]
        if qx:  # 品質飄移告警窗標記（多一個維度監控）
            ymap.add_trace(go.Scatter(x=[a[0] for a in qx], y=[a[1] for a in qx], mode="markers",
                           marker={"symbol": "x", "color": _BAD, "size": 13}, name="品質飄移告警"))
        ymap.update_layout(title="L3 軟測量：Ŷ 預測 vs 實際 Y（帶外／✕＝品質飄移：X→Y 關係偏移或 Ŷ 水準漂移）",
                           xaxis={"title": _chart_axis_title(pts)}, yaxis={"title": "Y（軟量測標的）"},
                           height=300, legend={"orientation": "h"})
    else:
        ymap.update_layout(height=80, annotations=[{"text": "此模型無 Y 軟量測標的（不顯示映射子圖）",
                           "showarrow": False, "font": {"color": "#999"}}],
                           xaxis={"visible": False}, yaxis={"visible": False})
    n_alarm = tl["n_alarms"]
    title = bundle.get("display_name") or name
    msg = f"{title}：{demo.timeline_status(tl)}"
    note = (f"　·　圖表顯示 {len(pts)} 窗；已完整計算 {tl.get('n_evaluated_windows', len(evidence))} 窗。"
            + ("圖上只畫部分時段，太短的換線回來段可能看不到，請以下方「換線回來的那一段」表格為準。"
               if tl.get("reentries") else "")
            if tl.get("subsampled") else "")
    # 粗→細中層：最嚴重窗摘要（① 健康指標總覽 → ② 為什麼超標 → ③ 點窗看製程參數）
    worst_line = html.Span()
    if worst is not None:
        w = worst
        where = wb.shown_time(w.get("ts")) or f"資料第 {w['start']}～{w['end']} 列"  # L3（T-I13）：資料時間，列號只在沒有時間時
        worst_line = html.Div(f"② 最嚴重：{where} 起的一段　主因 {worst_top}　健康 {wb.hi3(w['health_index'])}"
                              f"　可信 {w['confidence']}（點下方時間線該紅點看完整肇因與製程參數）",
                              style={"color": _BAD, "fontSize": "13px", "fontWeight": 400, "marginTop": "4px"})
    # 增量8 ③ 品質維度（Y 側）：預測品質 Ŷ 偏移 / X→Y 殘差超界 → 防量產次級品
    q_line = html.Span()
    if tl.get("has_y_mapping"):
        n_quality = tl.get("n_quality_alarms", 0)
        n_unreliable = tl.get("n_quality_unreliable", 0)  # A13：Ŷ 外推、無實際 Y 可驗證的窗
        n_obs = sum(1 for p in evidence if p.get("y_observed"))
        sparse = n_obs < max(1, len(evidence)) * 0.5
        n_pred = sum(1 for p in evidence if p.get("yhat_mean") is not None)
        if n_quality:
            qtxt = f"③ 品質維度：⚠ {n_quality} 個品質飄移窗（預測品質 Ŷ 偏移／X→Y 殘差超界）——恐量產次級品，建議查品質標的"
            qcol = _BAD
        elif not n_pred:
            qtxt = "③ 品質維度：無法判斷，目前沒有有效的品質預測"
            qcol = "#b26a00"
        else:
            qtxt = "③ 品質維度：未觸發持續品質告警" + ("（Y 量測稀疏：尚不足以確認品質穩定）" if sparse else "")
            qcol = _OK if not sparse else "#b26a00"
        if n_unreliable:  # A13：外推窗 Ŷ→prior mean 使 z 縮小 → 不可當「品質穩定」憑據，誠實標「不可信、改看 X 側」
            qtxt += (f"　⚠ 另有 {n_unreliable} 窗 Ŷ 外推（X 離建模域），Ŷ-drift 判讀不可信、"
                     "非真穩定，品質改看 X 側告警（A13）")
            qcol = "#b26a00" if qcol == _OK else qcol
        q_line = html.Div(qtxt, style={"color": qcol, "fontSize": "13px", "marginTop": "6px"})
    uncertain = not evidence or any(p.get("status") in ("unavailable", "pending") for p in evidence)
    status_color = _BAD if n_alarm else ("#b26a00" if uncertain else _OK)
    status = html.Div([
        *wb.storage_notices(events_blocked),
        html.Div("① 健康指標", style={"color": "#94a3b8", "fontSize": "12px"}),
        html.Span([html.Span(msg, style={"color": status_color}),
                   html.Span(note, style={"color": "#888", "fontSize": "13px", "fontWeight": 400})]),
        wb.notice(f"這是尚未啟用的版本 v{pending_rec['version']}：只回播歷史資料，不建立事件。",
                  "啟用為現役之前，首頁與待辦不使用這個版本。", "warning") if pending_rec else None,
        _unverified_notice(bundle) if not pending_rec else None,  # P1-M4b：啟用為現役（效能未驗證）的模型
        _monitor_notice(bundle.get("process_id")),  # P1-M3：放在 msg 之後，不改 children[1] 的位置
        *wb.timeline_notes(tl),  # P0-9：三處共用的告警口徑說明（放在 msg 之後，不改 children[1] 的位置）
        # P1-0 §4.4：停機門檻不大於取樣間隔時，一鍵到這條線的設定處（沒綁產線時不知道是哪條線，不放）
        wb.stop_gap_button(pid, "results")
        if tl.get("stop_gap_conflict") and not sg["unbound"] else None,
        worst_line,
        q_line,
        # P1-6（A2）：換線回來的那一段（與產線明細共用；判定只用計算結果）；A3：待辦欄（這條線的待辦與自動監控狀態）
        wb.reentry_block(tl, **wb.reentry_model_flags(rec, _current_criteria(rec.get("acceptance"))[0]),
                         **_reentry_todo_args(sg)),
        # L1：「前往此製程的告警待辦」移除（產線頁的「待辦」分頁取代）
    ])
    return status, fig, ymap, pts


_RUN_FRESH_SECONDS = 300  # L1 §2.3：5 分鐘內回到同一條線、同一個模型不重算


def _run_version_title(bundle):
    """證據區標題寫明算的是哪個版本（L1 §2.2、T-U13）：精靈預覽待啟用版本時寫「待啟用 vN 的試算（上方摘要是現役 vM；
    啟用前首頁與待辦不用這個版本）」；現役寫「現役 vN 的完整趨勢」；對不到模型紀錄（套用版本、舊狀態）不寫。"""
    m = _bundle_model(bundle)
    if m is None:
        return None
    try:
        cur = AssetStore(_REGISTRY).current_model(bundle["process_id"])
    except (KeyError, OSError, ValueError):
        cur = None
    if m.get("pending_activation") is True:
        now = f"上方摘要是現役 v{cur['version']}" if cur is not None else "這條線還沒有現役模型"
        return html.Div(f"待啟用 v{m['version']} 的試算（{now}；啟用前首頁與待辦不用這個版本）",
                        style={"color": "#b26a00", "fontWeight": 600, "fontSize": "14px"})
    label = f"現役 v{m['version']}" if cur is not None and cur["id"] == m["id"] else f"v{m['version']}（不是現役）"
    return html.Div(f"{label} 的完整趨勢", style={"fontWeight": 600, "fontSize": "14px"})


@app.callback(Output("run-status", "children"), Output("timeline", "figure"), Output("ymap", "figure"),
              Output("tl-store", "data"), Output("run-key", "data"),
              Input("screen", "data"), Input("bundle-store", "data"), State("dataset", "value"),
              State("window", "value"), State("run-key", "data"), prevent_initial_call=True)
def _run_view(screen, bundle, name, window, last=None):
    """產線頁下方的完整趨勢（L1 §2.3）。換頁、換線自動觸發的計算**不鎖整頁**（沒有 ``running=``；只有那一塊的
    dcc.Loading 在轉圈，§1.1）。不在產線頁 → 全部 no_update（不清空、不算）；同一條線、同一個模型（``wb.run_key``）
    5 分鐘內算過 → 全部 no_update（切回分頁、回到同一條線不重算）；否則呼叫 ``_run`` 並寫明算於幾點。"""
    if screen not in wb.LINE_SCREENS:
        return (no_update,) * 5
    key = wb.run_key(bundle)
    if isinstance(last, dict) and last.get("key") == key and \
            _dt.datetime.now().timestamp() - float(last.get("at") or 0) < _RUN_FRESH_SECONDS:
        return (no_update,) * 5
    status, fig, ymap, pts = _run(screen, bundle, name, window)
    # A9 H2：5 分鐘從**算完**起算（原本從開始算起算：第一次算超過 5 分鐘時，畫出來就已過期，點回一定整頁重算）
    done = _dt.datetime.now()
    head = [_run_version_title(bundle) if bundle else None,
            html.Div(f"這份結果算於 {done.strftime('%H:%M')}（5 分鐘內回到這條線不重算）", className="pg-help")]
    return (html.Div([*[h for h in head if h is not None], status]), fig, ymap, pts,
            {"key": key, "at": done.timestamp()})


@app.callback(Output("timeline", "figure", allow_duplicate=True), Output("thr-readout", "children"),
              Input("hi-thr", "value"), State("tl-store", "data"), prevent_initial_call=True)
def _recolor(thr, pts):
    """門檻 what-if：移動門檻線 + 算「此門檻下幾窗低於門檻」，不重新評分、不改模型實際告警（製程工程師調靈敏度）。"""
    if not pts or isinstance(pts, dict):
        return no_update, ""
    n = sum(1 for p in pts if p["health_index"] is not None and p["health_index"] < thr)
    return _timeline_fig(pts, thr), f"門檻 {thr} 試算：{n}/{len(pts)} 窗低於門檻（what-if，不改模型實際告警）"


def _same_time(a, b):
    """點擊的 x 與點的時間是否同一刻：Plotly 回傳「2026-10-08 00:10」（空白分隔），存的是「2026-10-08T00:10」，不能比字串。"""
    try:
        ta, tb = _dt.datetime.fromisoformat(str(a)), _dt.datetime.fromisoformat(str(b))
    except (TypeError, ValueError):
        return False
    if (ta.tzinfo is None) != (tb.tzinfo is None):
        return False
    return ta == tb


def _live_point(pts, start, end, x, stream_id=None):
    """點到的是即時線的哪一段（P1-M6）：tl-store 裡帶 ``stream_id`` 的點，依資料流與列號對到；不是即時線 → None。

    接續的資料流（改資料夾，D-7）列號從 0 重來，同一條鏈會有列號相同的點：點擊帶了資料流（customdata 倒數第三位）就用它
    分；沒帶（舊格式）就用解析後的時間比對；仍分不出來 → 不猜（None 之外的唯一結果才回傳）。"""
    hits = [p for p in (pts if isinstance(pts, list) else []) if isinstance(p, dict) and p.get("stream_id")
            and p.get("start") == start and p.get("end") == end]
    if stream_id:
        hits = [p for p in hits if p.get("stream_id") == stream_id]
    if len(hits) > 1:  # 接續的資料流列號可能重複：再用點到的時間分
        hits = [p for p in hits if _same_time(x, p.get("ts_local")) or _same_time(x, p.get("ts"))]
    return hits[0] if len(hits) == 1 else None


_UNCHECKED = object()  # 直接呼叫（單元測試的舊呼叫）沒有傳 run-key：不做「還在計算」的檢查


@app.callback(Output("window-detail", "children"), Input("timeline", "clickData"), Input("role-sel", "value"),
              State("bundle-store", "data"), State("dataset", "value"), State("window", "value"),
              State("tl-store", "data"), State("run-key", "data"), prevent_initial_call=True,
              running=wb.busy_controls("window"))
def _detail(click, role, bundle, name, window, pts=None, run=_UNCHECKED):
    if not bundle or not click:
        return ""
    if run is not _UNCHECKED and (not isinstance(run, dict) or run.get("key") != wb.run_key(bundle)):
        # L1 §2.3（T-U20）：新的一條線還在算，畫面上的點可能是上一條線的——不拿新線的模型去算舊點
        return html.Span("這條線的結果還在計算，算完再點。", style={"color": "#ef6c00", "fontSize": "13px"})
    pt = click["points"][0]
    cd = pt.get("customdata")  # 末兩位 = [窗 start, 窗長 win]（x 軸已改 wall-clock，不能用 x 反推）
    live = (_live_point(pts, int(cd[-2]), int(cd[-2]) + int(cd[-1]), pt.get("x"), cd[-3] if len(cd) >= 3 else None)
            if cd and len(cd) >= 2 else None)
    if live is None and _workspace_head(bundle):
        return wb.notice('請使用固定驗證證據', '此製程已切換工作區版本，請到驗證報告選擇視窗查看；舊圖不再重算。')
    name = bundle.get("dataset") or name  # 與 _run 一致：評分用製程綁定的資料源
    # A21+A20：所有可點 trace（健康/可信/告警）均帶 [start,win]；缺失＝點到不可下鑽元素（如門檻線）→ 明確拒絕，
    # 不用脆弱退路 pointNumber×window（降採樣 step≠window 系統性錯位）。win 取自該點（=bundle.window 掃出的確切窗，
    # A20 單一真相），非重算 start+精靈窗長 → 下鑽窗與時間線窗一致。
    if not cd or len(cd) < 2:
        return html.Span("此處不可下鑽，請點「健康指標」曲線上的點或「告警」✕ 標記。",
                         style={"color": "#ef6c00", "fontSize": "13px"})
    start, win = int(cd[-2]), int(cd[-1])
    end = start + win
    if live is None and any(isinstance(p, dict) and p.get("stream_id") and p.get("start") == start
                            and p.get("end") == end for p in (pts if isinstance(pts, list) else [])):
        return html.Span("這一點對不到即時資料流的哪一段（接續的資料流列號相同、時間也對不上），不猜；請重新點選一次。",
                         style={"color": "#ef6c00", "fontSize": "13px"})  # 不退回建模資料或另一條資料流（C1）
    data_name = name  # L3：這一段的原始數值從哪一份資料讀（畫參數趨勢、查單位）
    try:
        if live is not None:  # P1-M6（§9.3、C1）：即時線用資料流本身下鑽（列號＝已存分數的 start／end），模型＝評這一段的模型
            from health_index.deploy.replay_workspace import ReplayWorkspace
            model = live.get("model") or {}
            root = str(ReplayWorkspace(_DATA_DIR).root) if model.get("kind") == "workspace" else _MODELS_DIR
            data_name = _wsd.stream_dataset_name(live["stream_id"])
            d = demo.window_detail(os.path.join(root, model["path"]), data_name,
                                   start, end, tag_map=demo.tag_map_for(_MODELS_DIR, name),
                                   feature_map=model.get("feature_map"), validity=_validity_ctx(_bundle_line(bundle)),
                                   stored=live)
        else:
            d = demo.window_detail(bundle["bundle_path"], name, start, end,
                                   tag_map=demo.tag_map_for(_MODELS_DIR, name),
                                   validity=_validity_ctx(_bundle_line(bundle)))
    except FaultsUnreadable as exc:  # A8（b1）：宣告檔讀不到 → 明講、不評分
        return wb.notice(wb.FAULTS_TITLE, wb.faults_text(exc), "warning")
    except Exception as e:
        return html.Span(f"❌ 詳細指標載入失敗：{e}", style={"color": _BAD})
    # S1：這一段有一格一格慢慢變的儀表（不算卡值）→ 最前面寫一句（無法判讀時加在「無法判斷」後面）
    stair = (html.P(validity.stair_drill_text(d["stair_inputs"]), className="pg-help")
             if d.get("stair_inputs") else None)
    if d.get("status") == "unavailable":
        out = html.Span("無法判斷：" + d["verdict"]["reason"], style={"color": "#777"})
        return html.Div([out, stair]) if stair is not None else out
    mspc, pv = d["mspc"], (d["fwer_pvalues"] or {})
    rows = [html.Tr([html.Td(d["layers"][k]["name"]), html.Td(k),
                     html.Td("⚠" if d["layers"][k]["unhealthy"] else "✅"), html.Td(str(pv.get(k, "—"))),
                     html.Td(d["layers"][k]["action"], style={"color": "#51607a", "fontSize": "12px"})])
            for k in ("L1", "L2", "L4")]
    rbc_top = "、".join(f"{v}({s})" for v, s in d["rbc_ranking"][:5])
    rbc_note = "" if d.get("tag_mapped") else "（顯資料集欄名；現場 DCS 位號對照放 tags/{產品}.json 即自動套用）"
    ss = d.get("soft_sensor", {})
    if not ss.get("available"):
        ss_line = "軟測量（Ŷ / 可信度）：此模型無 Y 標的（未提供軟量測）。"
    elif ss.get("n_y_obs", 0) > 0:
        mh = ss.get("map_health")
        qflag = "　⚠ 品質飄移旗標：殘差超界（X 正常但實際 Y 偏，X→Y 關係斷）" if ss.get("y_flagged") else ""
        ss_line = (f"軟測量：Ŷ {ss['yhat_mean']}　實際 Y {ss['y_actual_mean']}　±帶 {ss['band_half_mean']}"
                   f"（{'conformal' if ss['cp_available'] else 'std 近似'}，{ss['n_y_obs']} 筆 Y）"
                   f"　X→Y 可信度：{mh if mh is not None else '觀測不足'}{qflag}")
    else:
        ss_line = "軟測量：本窗尚無 Y 到達（延遲量測）——待 Y 落地後給 Ŷ 與 X→Y 可信度。"
    v = d.get("verdict", {})
    vcol = {"ok": _OK, "warn": "#b26a00", "bad": _BAD}.get(v.get("tone"), "#51607a")
    top_var = d["rbc_ranking"][0][0] if d.get("rbc_ranking") else "(待查)"
    label, tone, sop = wb.window_guidance(d)
    identity = f"{bundle.get('display_name') or name} · 窗 [{start}:{end}]"
    if role == "operator":  # 作業員視圖：只給紅綠/可信/源頭/動作，藏 GSI/T²/SPE/p-value/Ŷ 等術語（漸進揭露）
        # L3（§3.2、T-I13）：時段用資料時間寫（列號只在工程師視圖）；T-I9：偏高偏低與同一張參數趨勢圖
        src = live if live is not None else next(
            (p for p in (pts if isinstance(pts, list) else []) if isinstance(p, dict)
             and p.get("start") == start and p.get("end") == end), None) or {}
        span = wb.data_span(src.get("start_ts") or src.get("ts"), src.get("end_ts") or src.get("evaluated_at"))
        # TF-1：製程參數沒觸發的段不列參數排行、不畫主因趨勢（比照 13a 檢查報告）；觸發的段照舊
        triggered = bool(d.get("alarm"))
        direction = (d.get("direction") or {}) if triggered else {}
        unit = wb.declared_unit(data_name, direction.get("data_column"))
        dline = wb.direction_line(direction, unit)
        return _card([
            stair,
            html.H5(f"{bundle.get('display_name') or name} · {span or '點選的'}這一段", style={"margin": "0 0 8px"}),
            wb.notice(label, sop, tone),
            html.Div(f"製程參數：{'已觸發' if d['alarm'] else '未觸發'}；適用域可信度 {d['confidence']}（低值須先確認外推風險）"),
            wb.quality_evidence(ss),
            html.Div(f"優先核對的製程參數：{top_var}") if triggered else html.P(wb.WINDOW_NOT_TRIGGERED, className="pg-help"),
            html.Div(f"偏高偏低：{dline}") if dline else None,
            _evidence_trend(data_name, direction, [start, end], unit=unit) if direction else None,
            html.Div(f"模型版本：{d['model_version']}", className="pg-help"),
            # §5 V4（L3）：原本叫人「切換導覽列的工程師指標」，但那個切換在這一塊上方的展開區裡
            html.Div("展開上方「判讀顯示與門檻試算（選用）」，選「工程師指標」可看完整數字與參數排行。",
                     style={"color": "#888", "fontSize": "12px", "marginTop": "6px"}),
        ])
    return _card([
        stair,
        html.H5(identity + " · " + label, style={"margin": "0 0 8px"}),
        wb.notice(label, sop, tone),
        html.Div([html.Span("製程 X 判讀：" + v.get("label", ""), style={"fontWeight": 500}), html.Span("　" + v.get("reason", "")),
                  html.Div(sop, style={"marginTop": "4px"})],
                 style={"background": "#f6f7f9", "borderLeft": f"4px solid {vcol}", "padding": "8px 12px",
                        "color": vcol, "marginBottom": "8px"}),
        html.Div(f"健康度 {d['subscores']}　|　可信度 {d['confidence']}"
                 "（操作域 T²；低＝外推應保留。低健康＋高可信＝可信的告警）",
                 style={"marginBottom": "6px", "fontWeight": 500}),
        html.Div(f"GSI {mspc['GSI_mean']}　|　T² {mspc['T2_mean']} / 限 {mspc['T2_limit']}（越限 {mspc['T2_exceed_frac']:.0%}）"
                 f"　|　SPE {mspc['SPE_mean']} / 限 {mspc['SPE_limit']}（越限 {mspc['SPE_exceed_frac']:.0%}）",
                 style={"marginBottom": "8px"}),
        html.Table([html.Thead(html.Tr([html.Th(h) for h in ("層", "代號", "狀態", "p-value", "建議檢查")]))]
                   + [html.Tbody(rows)], style={"width": "100%", "fontSize": "13px", "borderCollapse": "collapse"}),
        html.Div([html.Span(f"RBC 肇因排行 (top5)：{rbc_top}"),
                  html.Span(rbc_note, style={"color": "#888", "fontSize": "12px"})], style={"marginTop": "8px"}),
        html.Div(ss_line, style={"marginTop": "6px", "color": _CONF}),
        html.Div(f"品質維度涵蓋：{ss.get('coverage')}" if ss.get("available") else "",
                 style={"color": "#888", "fontSize": "12px", "marginTop": "2px"}),  # 誠實揭露 map-only/含 dist
        html.Div(f"模型版本：{d['model_version']}", style={"color": "#888", "fontSize": "12px", "marginTop": "4px"}),
    ])


_SEV_COL = {"critical": _BAD, "warning": "#b26a00", "info": "#51607a"}


@app.callback(Output("events-body", "children"), Input("screen", "data"), Input("events-refresh", "data"),
              Input("evt-filter", "value"), Input("evt-product", "data"), Input("evt-query", "value"))
def _events_body(screen, refresh, status, product=None, query=None):
    if screen != "events":
        return no_update
    st = storage.inspect(_storage_ctx())
    notices = wb.storage_notices(st)
    if {"incidents_corrupt", "incidents_missing"} & set(st.codes):  # 不得顯示「目前沒有符合條件的事件」
        return html.Div(notices)
    try:
        ov = demo.event_overview(_INCIDENTS)  # G2 V11：效益估算輸入拿掉（P2-5 再接回），用預設假設
        try:
            names = {p["id"]: p["display_name"] for p in AssetStore(_REGISTRY).list_processes(include_deleted=True)}
        except ValueError:
            names = {}
            notices.append(html.P("模型資料目前無法讀取，產線名稱以代號顯示。", className="pg-help"))
        return html.Div([*notices, wb.event_list(ov, names, status or "active", product, query)]) if notices \
            else wb.event_list(ov, names, status or "active", product, query)
    except Exception as exc:
        return wb.notice("事件紀錄無法載入", f"請檢查事件檔案後重試。{exc}", "unknown")


@app.callback(Output("events-refresh", "data"), Output("event-feedback", "children"),
              Input({"type": "ack-inc", "id": ALL}, "n_clicks"), Input({"type": "close-inc", "id": ALL}, "n_clicks"),
              Input({"type": "reopen-inc", "id": ALL}, "n_clicks"),
              State({"type": "note-inc", "id": ALL}, "value"), State({"type": "reason-inc", "id": ALL}, "value"),
              State({"type": "rev-inc", "id": ALL}, "data"), State({"type": "reopen-reason", "id": ALL}, "value"),
              State("event-actor", "value"), State("events-refresh", "data"), prevent_initial_call=True)
def _event_action(_a, _c, _r, _notes, _reasons, _revs, _reopen_reasons, actor, refresh):
    """認領／關案／重開（P1-3）：一律帶畫面上看到的版本號；別人已先改過 → 黃框說明是誰、何時，並重新整理清單。"""
    if not ctx.triggered or not ctx.triggered[0].get("value"):
        return no_update, no_update
    t = ctx.triggered_id
    if not isinstance(t, dict):
        return no_update, no_update
    actor = (actor or "").strip()  # 記入稽核軌跡（取代寫死「工程師」；真 auth 為 P2）

    def _by_id(group_idx, default=None):  # 依事件 id 取本案卡片的值（note/reason/rev/reopen-reason group）
        for st in ctx.states_list[group_idx]:
            if isinstance(st.get("id"), dict) and st["id"].get("id") == t["id"]:
                return st.get("value") if st.get("value") not in (None, "") else default
        return default

    action = {"ack-inc": "ack", "close-inc": "close", "reopen-inc": "reopen"}.get(t.get("type"))
    if action is None:
        return no_update, no_update
    seen = _by_id(2)
    try:
        wb.act_on_incident(_INCIDENTS, t["id"], action, actor, note=_by_id(0, ""),
                           reason=_by_id(3, "") if action == "reopen" else _by_id(1, "real"),
                           expected_status_rev=None if seen is None else int(seen))
    except IncidentChanged as exc:   # 舊畫面：不寫，黃框說明，並重新整理成最新狀態
        return (refresh or 0) + 1, wb.notice(f"{t['id']} 未更新：別人已先處理", str(exc), "warning")
    except LockBusy:
        return no_update, wb.notice("未完成操作", "另一個程式正在寫入待辦，請稍後再按一次。", "warning")
    except Exception as exc:
        return no_update, wb.notice("未完成操作", str(exc), "warning")
    done = {"ack": "認領", "close": "記錄並關案", "reopen": "重開"}[action]
    return (refresh or 0) + 1, wb.notice("已更新事件", f"{t['id']} 已{done}。")


@app.callback(Output("dl-incidents", "data"), Input("btn-export-incidents", "n_clicks"), prevent_initial_call=True)
def _dl_incidents(_n):
    try:
        incs = demo.event_overview(_INCIDENTS)["incidents"]
    except ValueError:  # 事件檔損壞：不下載半套資料（頁首已說明）
        return no_update
    return {"content": demo.incidents_to_csv(incs), "filename": "incidents.csv"}


@app.callback(Output("dl-timeline", "data"), Output("export-timeline-status", "children"),
              Input("btn-export-timeline", "n_clicks"),
              State("bundle-store", "data"), State('tl-store', 'data'), prevent_initial_call=True)
def _dl_timeline(_n, bundle, displayed=None):
    if not bundle:
        return no_update, no_update
    if _workspace_head(bundle):
        from health_index.deploy.replay_workspace import ReplayWorkspace
        from frontend.replay_workspace import csv_report
        if not isinstance(displayed, dict) or not displayed.get('binding_id'): return no_update, no_update
        store = ReplayWorkspace(_DATA_DIR); binding = store.binding(displayed['binding_id'])
        if binding['process']['id'] != bundle['process_id']: return no_update, no_update
        report, result = store._evidence(binding['evidence'])
        role = binding['evidence']['role']
        return {'content': csv_report({**report, 'results': {role: result}}), 'filename': f"{binding['id']}_timeline.csv"}, ""
    name = bundle.get("dataset")
    fname = bundle.get("process_id") or name
    try:  # 與異常證據同一個停機門檻（這條線的設定；P1-0）；設定檔或登錄損壞時明講、不匯出（不改用預設值）
        sg = _bundle_stop_gap(bundle)
    except policy.PolicyUnreadable as exc:
        return no_update, wb.notice("判斷規則設定檔無法讀取，未匯出時間線", str(exc), "warning")
    except ValueError as exc:
        return no_update, wb.notice("無法判斷這條線的停機門檻，未匯出時間線", str(exc), "unknown")
    rec = _bundle_model(bundle) or {}  # P1-6（A2）：與異常證據同一份驗收證據，CSV 的 reentry_zh 才會與畫面相同
    try:  # A8（b1）：這條線的例外；宣告檔讀不到 → 明講、不匯出
        vctx = _validity_ctx(sg.get("line"))
    except FaultsUnreadable as exc:
        return no_update, wb.notice(wb.FAULTS_TITLE + "，未匯出時間線", wb.faults_text(exc), "warning")
    tl = demo.score_timeline(bundle["bundle_path"], name, window=None, stop_gap_minutes=sg["value"],
                             stop_gap_source=sg["source"], line_name=sg["line_name"],
                             acceptance=rec.get("acceptance"), activation_mode=rec.get("activation_mode"),
                             validity=vctx)
    used = tl.get("stop_gap_minutes", sg["value"])  # 評分當下實際用的門檻與來源，逐列寫進 CSV（可追溯）
    label = f"{used:g} 分鐘（未綁產線，用全系統預設）" if sg["unbound"] else wb.stop_gap_label(used, sg["source"])
    return ({"content": demo.timeline_to_csv(tl.get("all_points", tl["points"]), stop_gap_minutes=used,
                                             stop_gap_source=sg["source"]),
             "filename": f"{fname}_timeline.csv"},
            f"已匯出時間線：停機門檻 {label}（依匯出當下的設定重新計算；若畫面開啟後有人改過設定，請重新整理畫面再比對）。"
            "CSV 每列的 stop_gap_minutes、stop_gap_source 欄記錄此值與來源（line＝本線設定、global＝全系統預設）。"
            # P1-6（A2，§8.5）
            "segment 欄是段號（換產品或停機就換段）；reentry 欄是該段「換線回來的那一段」判定代碼（clean／residual／"
            "drift_later／insufficient，空白＝不是換線回來的段），reentry_zh 是同一判定的中文（依模型驗收證據與時段數；"
            "未驗證、舊版驗收或證據不足的模型不會寫「乾淨回來了」；「乾淨回來了」用驗收偵測率的保守估計（95% 信心下限）算，"
            "三個未驗證假設見產線頁註腳）。")


# ---------- 新建製程 / 製程刪除 / 歷史頁（增量7）----------
@app.callback(Output("newproc-form", "style"), Output("np-status", "children", allow_duplicate=True),
              Input("btn-newproc", "n_clicks"), State("newproc-form", "style"), prevent_initial_call=True)
def _toggle_newproc(_n, st):
    """切換新建製程表單顯隱。資料不見或損壞時不打開，並在按鈕下方說明原因（P0-3；不能按了沒反應）。"""
    shown = (st or {}).get("display") != "none"
    hits = storage.inspect(_storage_ctx()).blocks("registry_write") if not shown else []
    if hits:
        reason = "；".join(dict.fromkeys(i.title.rstrip("。") for i in hits))
        return {"display": "none", "margin": "12px 0"}, html.Span(f"⛔ 目前無法登記新製程：{reason}。", style={"color": _BAD})
    return {"display": "none" if shown else "block", "margin": "12px 0"}, (no_update if shown else "")  # 打開時清掉上次的擋下原因


@app.callback(Output("np-status", "children"), Output("registry-refresh", "data", allow_duplicate=True),
              Output("newproc-form", "style", allow_duplicate=True),
              Output("settings-focus", "data", allow_duplicate=True), Output("settings-search", "value", allow_duplicate=True),
              Input("btn-np-create", "n_clicks"), State("np-name", "value"), State("np-dataset", "value"),
              State("np-area", "value"), State(*wb.CURRENT_USER), prevent_initial_call=True)
def _np_create(_n, name, dataset, area, current_user=None):
    """建立 placeholder 製程（先佔名，稍後熱插拔模型）。G1 §1.2：記在目前使用者名下（沒填＝「未具名」）。"""
    nm = (name or "").strip()
    if not nm:
        return html.Span("請填製程名稱", style={"color": _BAD}), no_update, no_update, no_update, no_update
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        ctx = _storage_ctx()
        storage.require_writable(ctx, 'registry_write')  # P0-3：資料不見或損壞時不新增（避免蓋掉舊紀錄）
        p = demo.create_process(_REGISTRY, display_name=nm, dataset=dataset, at=at, area=(area or "").strip() or None,
                                by=str(current_user or "").strip() or "未具名",
                                reserved=storage.reserved_ids(ctx))  # P0-4：避開事件、使用版本、模型檔用過的代號
    except Exception as e:
        return html.Span(f"建立失敗：{e}", style={"color": _BAD}), no_update, no_update, no_update, no_update
    _remember()
    return (html.Span(f"✅ 已建立製程「{p['display_name']}」（待建模）", style={"color": _OK}),
            _dt.datetime.now().timestamp(), {"display": "none", "margin": "12px 0"}, p["id"], "")


def _value_for(pid, group, values):
    """ALL 的 State 裡，觸發的那條線（pid）那一格的值（依 ctx.states_list 的 id 對應；對不到回 None，不猜別的格）。"""
    try:
        ids = [x["id"] for x in ctx.states_list[group]]
    except (AttributeError, IndexError, KeyError, TypeError, MissingCallbackContextException):
        return None
    for i, v in zip(ids, values or []):
        if isinstance(i, dict) and i.get("pid") == pid:
            return v
    return None


@app.callback(Output("registry-refresh", "data", allow_duplicate=True),
              Output({"type": "del-proc-feedback", "pid": ALL}, "children"),
              Input({"type": "del-proc", "pid": ALL}, "n_clicks"),
              State({"type": "del-proc-actor", "pid": ALL}, "value"),
              State({"type": "del-proc-reason", "pid": ALL}, "value"), prevent_initial_call=True)
def _del_proc(clicks, actors=None, reasons=None):
    """軟刪除製程（完全隱藏，只在歷史可見）+ 關閉孤兒事件。

    畫面流程定稿 G1（§1.2、§1.3）：姓名與理由讀這條線自己的紅框（不再讀告警待辦頁的姓名欄）；沒填姓名不移除（移除會關掉
    未結待辦，不能無名）；理由選填（不新增必填要求），有填就寫進稽核與關案說明。"""
    n = len(clicks or [])
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not clicks or not any(c for c in clicks if c):
        return no_update, [no_update] * n
    actor = str(_value_for(t["pid"], 0, actors) or "").strip()
    reason = str(_value_for(t["pid"], 1, reasons) or "").strip()
    try:
        ids = [x["id"] for x in ctx.states_list[0]]
    except (AttributeError, IndexError, KeyError, TypeError):
        ids = []
    feedback: list = [no_update] * n
    where = next((k for k, i in enumerate(ids) if isinstance(i, dict) and i.get("pid") == t["pid"]), None)
    if not actor:
        if where is not None and where < n:
            feedback[where] = wb.notice("沒有移除", "請先填姓名／工號（移除會關閉這條線的未結待辦，要留下是誰做的）。",
                                        "warning")
        return no_update, feedback
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    demo.delete_process(_REGISTRY, t["pid"], reason="使用者刪除" + (f"：{reason}" if reason else ""), by=actor,
                        at=at, incidents_path=_INCIDENTS)
    return _dt.datetime.now().timestamp(), feedback


@app.callback(Output("registry-refresh", "data", allow_duplicate=True), Output("history-rollback-feedback", "children"),
              Input({"type": "rollback-model", "pid": ALL}, "n_clicks"),
              State({"type": "rollback-actor", "pid": ALL}, "value"),
              State({"type": "rollback-reason", "pid": ALL}, "value"),
              State({"type": "rollback-label", "pid": ALL}, "data"), prevent_initial_call=True)
def _rollback(clicks, actors=None, reasons=None, labels=None):
    """「退回上一個啟用過的版本」（A7）：只經 demo.rollback_current_model（不接 delete_model）。要退回的兩個版本**只**取畫面上
    的 rollback-label（不得在這裡重算 rollback_target 換掉：按下去刪的、退到的必須是畫面寫的那兩個，T-RB7）。
    姓名、理由必填；連點兩下時第二下寫「已經退回過了」，不把成功蓋成警告。重新掛載的按鈕（值 0）不是點擊。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not clicks or not any(c for c in clicks if c):
        return no_update, no_update
    pid = t["pid"]
    actor = str(_value_for(pid, 0, actors) or "").strip()
    reason = str(_value_for(pid, 1, reasons) or "").strip()
    label = _value_for(pid, 2, labels)
    if not actor:
        return no_update, wb.notice("沒有退回", "請先填姓名／工號（退回會改變監看用的模型，要留下是誰做的）。", "warning")
    if not reason:
        return no_update, wb.notice("沒有退回", "請填寫退回的理由（例如哪支儀表已修好）。", "warning")
    if not isinstance(label, dict) or not label.get("from_id") or not label.get("to_id"):
        return no_update, wb.notice("沒有退回", "讀不到畫面上要退回的版本，請重新整理這一頁再確認。", "warning")
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        rec = demo.rollback_current_model(_REGISTRY, _MODELS_DIR, _DATA_DIR, pid, from_id=label["from_id"],
                                          to_id=label["to_id"], by=actor, reason=reason, at=at,
                                          storage_ctx=_storage_ctx())
    except RollbackStale as exc:
        try:
            now_cur = AssetStore(_REGISTRY).get_process(pid)["current_model_id"]
        except (KeyError, OSError, ValueError):
            now_cur = None  # 讀失敗當作不相等
        if now_cur == label["to_id"]:  # 連點兩下：第一下已退回
            return no_update, wb.notice("已經退回過了",
                                        f"現役已經是 {str(label.get('action', '退回')).replace('退回 ', '')}，這一下沒有再退回。")
        return no_update, wb.notice("沒有退回", str(exc), "warning")
    except (ValueError, KeyError, RuntimeError, OSError, sqlite3.Error) as exc:
        return no_update, wb.notice("沒有退回", str(exc), "warning")
    _remember()
    to, frm = rec["to"]["version"], rec["from"]["version"]
    return (_dt.datetime.now().timestamp(),
            wb.notice("已退回", f"現役改回 v{to}（{actor}）；v{frm} 已標成已刪除（模型檔與紀錄保留）。首頁與產線頁改用 v{to}；"
                               "自動監控下一輪起用它評分。"))


@app.callback(Output("history-rollback-feedback", "children", allow_duplicate=True), Input("hist-proc", "data"),
              prevent_initial_call=True)
def _clear_rollback_feedback(_pid):
    """換線（或重新進入模型與版本分頁）時清掉上一條線的退回結果（A7）。"""
    return ""


# ---------- A8（b1，規格 A7 附錄 A.5）：產線頁「不檢查卡值的例外」的新增與解除（比照 _del_proc；一般色、單步，§11 D19） ----------
def _value_by(group, values, **keys):
    """ALL 的 State 裡，id 的各鍵都等於 keys 的那一格的值（對不到回 None，不猜別的格）。"""
    try:
        ids = [x["id"] for x in ctx.states_list[group]]
    except (AttributeError, IndexError, KeyError, TypeError, MissingCallbackContextException):
        return None
    for i, v in zip(ids, values or []):
        if isinstance(i, dict) and all(i.get(k) == want for k, want in keys.items()):
            return v
    return None


def _exempt_line(pid):
    try:
        return policy.line_ref(AssetStore(_REGISTRY).get_process(pid))
    except KeyError:
        raise ValueError("找不到這條線（可能已刪除），請重新整理。") from None


@app.callback(Output("registry-refresh", "data", allow_duplicate=True),
              Output("fleet-exempt-feedback", "children", allow_duplicate=True),
              Input({"type": "exempt-add", "pid": ALL}, "n_clicks"),
              State({"type": "exempt-column", "pid": ALL}, "value"),
              State({"type": "exempt-actor", "pid": ALL}, "value"),
              State({"type": "exempt-reason", "pid": ALL}, "value"), prevent_initial_call=True)
def _exempt_add(clicks, columns=None, actors=None, reasons=None):
    """標記這條線的某支儀表「不檢查卡值」（不限時間，直到解除）。姓名、理由、儀表必填；寫入前檢查資料可寫；成功後
    registry-refresh 讓產線頁重畫（表格、下拉的「已標記」）。重新掛載的按鈕（值 0）不是點擊。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not clicks or not any(c for c in clicks if c):
        return no_update, no_update
    pid = t["pid"]
    col = str(_value_for(pid, 0, columns) or "").strip()
    actor = str(_value_for(pid, 1, actors) or "").strip()
    reason = str(_value_for(pid, 2, reasons) or "").strip()
    if not actor:
        return no_update, wb.notice("沒有標記", "請填寫姓名／工號（標記會讓這支儀表卡住時不被發現，要留下是誰做的）。", "warning")
    if not reason:
        return no_update, wb.notice("沒有標記", "請填寫理由（例如：儀電確認閥門本來就全開）。", "warning")
    if not col:
        return no_update, wb.notice("沒有標記", "請先選儀表。", "warning")
    from health_index.deploy import instrument_faults
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        storage.require_writable(_storage_ctx(), "registry_write")  # P0-3：資料不見或損壞時不寫
        instrument_faults.add(_DATA_DIR, _exempt_line(pid), col, by=actor, reason=reason, at=at)
    except (ValueError, OSError) as exc:  # 含 FaultsUnreadable、StorageBlocked、LockBusy、RegistryUnreadable
        return no_update, wb.notice("沒有標記", str(exc), "warning")
    return (_dt.datetime.now().timestamp(),
            wb.notice("已標記", f"{col} 不檢查卡值（{actor}）。這條線之後的評分不檢查它卡值（資料來源凍結照常判斷）；固定資料"
                               "的線下一輪自動監控整份重新評分，即時資料流已評過的時段不重算；首頁會一直提醒。下方完整趨勢最晚"
                               " 5 分鐘內（或重新整理後）用新設定重算。"))


@app.callback(Output("registry-refresh", "data", allow_duplicate=True),
              Output("fleet-exempt-feedback", "children", allow_duplicate=True),
              Input({"type": "exempt-resolve", "rid": ALL, "pid": ALL}, "n_clicks"),
              State({"type": "exempt-resolve-reason", "rid": ALL, "pid": ALL}, "value"),
              State({"type": "exempt-actor", "pid": ALL}, "value"), prevent_initial_call=True)
def _exempt_resolve(clicks, reasons=None, actors=None):
    """解除一筆例外（恢復檢查卡值）：姓名用觸發者的線（pid）那一欄、理由用觸發者那一筆（rid）的解除理由欄。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not clicks or not any(c for c in clicks if c):
        return no_update, no_update
    pid, rid = t["pid"], t["rid"]
    reason = str(_value_by(0, reasons, rid=rid, pid=pid) or "").strip()
    actor = str(_value_for(pid, 1, actors) or "").strip()
    if not actor:
        return no_update, wb.notice("沒有解除", "請填寫姓名／工號（標記會讓這支儀表卡住時不被發現，要留下是誰做的）。", "warning")
    if not reason:
        return no_update, wb.notice("沒有解除", "請填寫理由（例如：儀電確認閥門本來就全開）。", "warning")
    from health_index.deploy import instrument_faults
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        storage.require_writable(_storage_ctx(), "registry_write")
        rec = instrument_faults.resolve(_DATA_DIR, rid, line=_exempt_line(pid), by=actor, reason=reason, at=at)
    except (ValueError, OSError) as exc:
        return no_update, wb.notice("沒有解除", str(exc), "warning")
    return (_dt.datetime.now().timestamp(),
            wb.notice("已解除", f"{rec['column']} 恢復檢查卡值（{actor}）。之後的評分會檢查它卡值。"))


@app.callback(Output("fleet-exempt-feedback", "children", allow_duplicate=True), Input("fleet-line", "data"),
              prevent_initial_call=True)
def _clear_exempt_feedback(_pid):
    """換線時清掉上一條線的標記／解除結果（A8）。"""
    return ""


@app.callback(Output("history-body", "children"), Input("hist-proc", "data"), Input("registry-refresh", "data"),
              Input("policy-refresh", "data"), State(*wb.CURRENT_USER), prevent_initial_call=True)
def _history_body(pid, _r, _policy_refresh=0, actor=None):
    """製程歷史/稽核：版本清單（含 acceptance 快照）+ 稽核 log + 服役期事件；已刪製程給還原入口。
    G1：啟用人與還原人的姓名欄帶入目前使用者（actor）。
    L4（§2.7）：head 區之後插入步驟條（已刪除的線不放）與版本時間軸（v 與工作區版本 rN 同一條）。
    A7：版本表多「監控參數」「每窗資料筆數」兩欄、golden 格寫建模時選的段；版本表上方有可以退回時放「退回上一個啟用過的
    版本」紅框（_rollback_info 判斷），步驟條 ⑤ 同一個判斷加「去退回 vN」。"""
    if not pid:
        return ""
    try:
        h = demo.model_history(_REGISTRY, pid, incidents_path=_INCIDENTS)
    except Exception as e:
        return html.Span(f"❌ 載入歷史失敗：{e}", style={"color": _BAD})
    p = h["process"]
    cur = p.get("current_model_id")
    bound = _workspace_head({'process_id': pid})
    pend = [m["version"] for m in h["models"] if m.get("pending_activation") and not m["deleted"]]
    none_text = f"（無現役，另有待啟用 v{max(pend)}）" if pend else "（無，待建模）"  # 3c：不寫成「待建模」
    head = [html.H3(f"製程歷史：{p['display_name']}", style={"margin": "0 0 4px"}),
            html.Div(f"資料源 {wb.dataset_title(p['dataset'])}　·　狀態 {'已刪除' if p['deleted'] else '使用中'}"
                     f"　·　原登錄 {cur or none_text}", style={"color": "#51607a", "fontSize": "13px"})]
    if bound:
        if 'unresolved' in bound:  # P0-3：使用版本無法判斷時明講，不整頁錯誤、不假裝知道是哪一版
            head.insert(0, wb.notice('使用版本無法判斷', f"{bound['unresolved'].rstrip('。')}。以下是原登錄版本歷史，不代表目前使用版本。", 'unknown'))
        else:
            head.insert(0, wb.notice(f"目前顯示工作區 r{bound['revision']}", '下方版本表是原登錄版本；工作區版本的套用與回退紀錄在「版本時間軸」。'))
        head.insert(1, wb.button('查看工作區使用版本', {'type': 'ui-validation', 'pid': pid}))
    if p["deleted"]:
        head.append(_restore_box(pid, actor))
    unresolved = bool(bound) and 'unresolved' in bound
    try:
        bindings, bindings_error = _workspace_bindings(pid), None
    except Exception as exc:  # P0-3：讀不到就明講（時間軸寫「讀不到」，不當成沒有套用過），不整頁錯誤
        bindings, bindings_error = None, exc
    rows = wb.version_timeline(h["models"], bindings, audit=h["audit"],
                               current_model_id=None if bound else cur,
                               head_binding_id=bound.get('binding_id') if bound and not unresolved else None)
    # 版本清單（含 acceptance 快照 + 是否現役 + 服役期事件數）
    inc_by = {}
    for it in h["incidents"]:
        inc_by[tuple(it.get("window", []))] = inc_by.get(tuple(it.get("window", [])), 0) + 1
    vrows, activatable = [], {}
    from health_index.deploy import activation
    cur_rec = next((m for m in h["models"] if m["id"] == cur), None)
    for m in h["models"]:
        acc = m.get("acceptance") or {}
        criteria = _current_criteria(acc)[0]
        accs = wb.acceptance_brief(acc, criteria)  # 新舊格式都能顯示（舊紀錄標「舊版驗收」）
        tag = ("　← 原登錄版本" if bound else "　← 現役") if m["id"] == cur else ("　（已刪）" if m["deleted"] else "")
        new = acc.get("schema") == 2
        fwer = wb.fwer_note(acc.get("fwer_rule") if new else None, acc=acc if new else None,
                            alarm_count=criteria.get("alarm_count", 2), window=acc.get("window"),
                            blocked=bool(activation.hard_blockers(activation.activation_blockers(acc, criteria))),
                            policy_snapshot=acc.get("policy"))
        pending = bool(m.get("pending_activation")) and not m["deleted"] and not p["deleted"]
        act = (_activation_panel(m, pid, where="history", actor=actor) if pending else "—")
        if pending:
            activatable[m["id"]] = _panel_allowed(act)
        cols, win = _version_columns(m)  # A7：監控參數與每窗資料筆數（已刪除的版本也列）
        vrows.append(html.Tr([html.Td(f"v{m['version']}{tag}"), html.Td(_version_state(m, cur, cur_rec, bound, criteria)),
                              html.Td(wb.version_golden_cell(m)), html.Td(wb.version_params_cell(cols)),
                              html.Td(wb.version_window_cell(win)), html.Td(accs), html.Td(fwer),
                              html.Td(wb.shown_time(m.get("created_at")) or "未記錄"), html.Td(m.get("created_by", "")),
                              html.Td(act)]))  # G2 V3：紀錄時間換台灣時間，不印原始 ISO
    try:  # A7：退回區用目前的判斷規則寫「v前 能不能啟用」（只寫、不擋）；讀不到照實寫
        criteria_now = activation.criteria_from_values(policy.read(_DATA_DIR)["values"])
    except policy.PolicyUnreadable:
        criteria_now = None
    info = None
    if not p["deleted"]:
        info = _rollback_info(p, h["models"], cur, bool(bound), criteria_now, demo._bound_to_source(_DATA_DIR, p),
                              pid in storage.inspect(_storage_ctx()).lines)
    if not p["deleted"]:  # 步驟條「⑤」的按鈕文字用上面版本表「啟用」欄同一個判斷（activatable）
        head.append(wb.lifecycle_bar(wb.lifecycle_steps(pid, models=h["models"], current_model_id=cur, head=bound,
                                                        activatable=activatable,
                                                        revert={"to": info["to"]["version"]} if info else None)))
    head.append(wb.version_timeline_view(rows, bindings_error=bindings_error, head_unresolved=unresolved))
    shown = next((m for m in h["models"] if m["id"] == cur), None) or next(
        (m for m in reversed(h["models"]) if not m["deleted"]), None)
    diff_notes = _policy_diff_notes(shown.get("acceptance"), policy.line_ref(p)) if shown else []
    if diff_notes:
        diff_notes = [html.Div(f"v{shown['version']} 與目前的判斷規則設定不同：", style={"fontSize": "12px", "marginTop": "8px"}),
                      *diff_notes]
    vtable = html.Table([html.Thead(html.Tr([html.Th(x) for x in ("版本", "狀態", "golden", "監控參數", "每窗資料筆數",
                                                                  "驗收快照", "加強檢查", "建立時間", "建立者", "啟用")])),
                        html.Tbody(vrows)], style={"width": "100%", "fontSize": "13px", "borderCollapse": "collapse",
                                                   "marginTop": "10px"})
    # 稽核 log（log存取）
    arows = [html.Tr([html.Td(wb.shown_time(a.get("at")) or "未記錄"), html.Td(a["actor"]), html.Td(a["action"]),
                      html.Td(a.get("detail", ""), style={"color": "#51607a"})]) for a in reversed(h["audit"])]
    atable = html.Table([html.Thead(html.Tr([html.Th(x) for x in ("時間", "操作者", "動作", "細節")])),
                        html.Tbody(arows)], style={"width": "100%", "fontSize": "12px", "borderCollapse": "collapse",
                                                   "marginTop": "10px"})
    return html.Div(head + [
        html.Div("模型版本（含驗收快照——判斷是否該回退）", id="hist-versions",
                 style={"fontWeight": 500, "marginTop": "12px"}),
        *([wb.rollback_panel(info, actor=actor)] if info else []), vtable,
        *diff_notes,
        html.Div(f"服役期事件：{len(h['incidents'])} 件", style={"fontSize": "13px", "color": "#51607a", "marginTop": "10px"}),
        html.Div("稽核 log（log 存取）", style={"fontWeight": 500, "marginTop": "12px"}), atable,
    ])


def _workspace_bindings(pid):
    """這條線的工作區版本紀錄（L4 時間軸用；ReplayWorkspace.history，新到舊）。讀不到時拋例外，由呼叫端明講。"""
    from health_index.deploy.replay_workspace import ReplayWorkspace
    return ReplayWorkspace(_DATA_DIR).history(_REGISTRY, pid)


def _panel_allowed(panel):
    """版本表「啟用」欄（``_activation_panel``）算好的「能不能啟用」（``activate-meta`` 的 allowed；找不到回 None）。
    L4 步驟條「去啟用 vN」的文字讀同一個結果，不另算規則，兩處不會說法不一。"""
    nodes = [panel]
    while nodes:
        node = nodes.pop()
        if isinstance(node, (list, tuple)):
            nodes.extend(node)
            continue
        nid = getattr(node, "id", None)
        if isinstance(nid, dict) and nid.get("type") == "activate-meta":
            return bool((getattr(node, "data", None) or {}).get("allowed"))
        kids = getattr(node, "children", None)
        if kids is not None:
            nodes.append(kids)
    return None


def _restore_box(pid, actor):
    """還原產線（不是危險動作：可再移除）；姓名讀這裡的欄位（G1 §1.2：不再跨頁讀告警待辦頁的姓名欄），帶入目前使用者。"""
    return html.Div([dcc.Input(id={"type": "restore-proc-actor", "pid": pid}, type="text", value=actor or "",
                               placeholder="還原人姓名／工號"),
                     _btn("還原此製程", {"type": "restore-proc", "pid": pid}, primary=True)],
                    className="pg-toolbar", style={"marginTop": "8px"})


def _version_columns(m):
    """版本表兩欄（A7）：新紀錄讀登錄的 x_columns／window；沒有的舊紀錄讀模型檔（bundle.load(verify=False)，不重放
    指紋；撰寫時實測暖快取每個 8～10 ms，規格 §10-2）；讀不到 → (None, None)，畫面寫「讀不到」，不拿資料集的全部
    參數或預設筆數頂替。"""
    if m.get("x_columns") is not None and m.get("window") is not None:
        return list(m["x_columns"]), int(m["window"])
    from health_index.deploy.bundle import load
    try:
        b = load(os.path.join(_MODELS_DIR, m["path"]), verify=False)
        return list(b.x_columns), int(getattr(b, "window", None) or b.config.drift_window)
    except Exception:  # noqa: BLE001 —— 只影響這兩格的顯示
        return None, None


def _rollback_info(p, models, cur, bound, criteria, live, moved=False):
    """版本表上方退回區要不要出現與內容（A7）：線沒刪、沒有工作區使用版本（含無法判斷：bound 為真）、上次用的工作區
    使用版本沒有被搬走（moved 為假）、有現役、assets.rollback_target 有目標 → info；否則 None（不出現，不是停用）。
    gate＝用目前的判斷規則看目標能不能啟用（activation.describe；只寫、不擋，規格 §11 D3）。"""
    from health_index.deploy import activation
    if p["deleted"] or bound or moved or cur is None:
        return None
    target = rollback_target(models, cur)
    frm = next((m for m in models if m["id"] == cur), None)
    if target is None or frm is None:
        return None
    to = target["version"]
    cols, w = _version_columns(target)
    tail = "；退回不重新檢查這一點（恢復的是先前核可過的狀態）。"
    if criteria is None:
        gate = f"判斷規則設定讀不到，無法用目前的規則檢查 v{to}" + tail
    else:
        view = activation.describe(target.get("acceptance"), criteria)
        if view["allowed"] and view.get("unverified"):
            gate = f"用目前的判斷規則看，v{to} 可以啟用（{activation.PERFORMANCE_UNVERIFIED}）" + tail
        elif view["allowed"]:
            gate = f"用目前的判斷規則看，v{to} 可以啟用" + tail
        else:
            why = "；".join(b["reason"].rstrip("。") for b in activation.hard_blockers(view["blockers"]))
            gate = f"用目前的判斷規則看，v{to} 不能啟用（{why}）" + tail
    newer_pending = sorted(m["version"] for m in models if m.get("pending_activation") and not m["deleted"]
                           and target["version"] < m["version"] < frm["version"])
    return {"pid": p["id"], "from": {"id": frm["id"], "version": frm["version"]},
            "to": {"id": target["id"], "version": to, "n_params": None if cols is None else len(cols), "window": w,
                   "unverified": activation.is_unverified(target)},
            "live": live, "gate": gate, "newer_pending": newer_pending}


def _version_state(m, cur, cur_rec, bound, criteria):
    """版本表「狀態」欄（3c）：現役（綁定工作區的線沿用既有規則寫「原登錄版本」）／待啟用（可啟用｜未通過）／
    曾啟用／已刪除。待啟用的判斷依目前設定即時重算。"""
    from health_index.deploy import activation
    if m["deleted"]:
        return "已刪除"
    unverified = activation.UNVERIFIED_TAG if activation.is_unverified(m) else ""  # P1-M4b
    if m["id"] == cur:
        return ("原登錄版本" if bound else "現役") + unverified
    if m.get("pending_activation"):
        if cur_rec is not None and int(cur_rec["version"]) > int(m["version"]):
            return "待啟用（較新的版本已是現役，不能啟用）"
        blockers = activation.activation_blockers(m.get("acceptance"), criteria)
        if activation.hard_blockers(blockers):
            return "待啟用（未通過）"
        return (f"待啟用・{activation.CAN_ACTIVATE_UNVERIFIED}" if activation.waived_blockers(blockers)
                else "待啟用（可啟用）")
    return ("曾啟用" if m.get("activated_at") else "曾啟用（舊版，建立即啟用）") + unverified


@app.callback(Output("registry-refresh", "data", allow_duplicate=True),
              Input({"type": "restore-proc", "pid": ALL}, "n_clicks"),
              State({"type": "restore-proc-actor", "pid": ALL}, "value"), prevent_initial_call=True)
def _restore_proc(clicks, actors=None):
    """還原被軟刪除的製程（歷史頁入口）。G1：姓名讀還原鈕旁的欄位（依觸發的產線取那一格），不再讀告警待辦頁的欄位。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value") or not clicks or not any(c for c in clicks if c):
        return no_update
    actor = _value_for(t["pid"], 0, actors)
    at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    demo.restore_process(_REGISTRY, t["pid"], by=str(actor or "").strip() or "未具名", at=at)
    return _dt.datetime.now().timestamp()


# ---------- 段分析（可解釋視圖）----------
@app.callback(Output("seg-params", "options"), Output("seg-params", "value"), Input("seg-dataset", "value"))
def _segview_params(name):
    """依資料源填監控參數選項（預設全選）。"""
    try:
        cols = demo.dataset_overview(name)["x_columns"]
    except Exception:
        return [], []
    return [{"label": c, "value": c} for c in cols], cols


@app.callback(Output("segview-status", "children"), Output("segview-fig", "figure"), Output("segview-table", "children"),
              Input("btn-segview-run", "n_clicks"),
              State("seg-dataset", "value"), State("seg-method", "value"),
              State("seg-params", "value"), State("seg-stats", "value"), prevent_initial_call=True,
              # G1 §1.1：小波法約 6 分鐘——只鎖這個工具（送出鈕、資料源、方法與參數欄一起停用，結果才不會和畫面上的
              # 設定對不上；也不能重複送出），不鎖整頁
              running=wb.busy_controls("segview") + [(Output("btn-segview-run", "disabled"), True, False),
                                                     (Output("seg-dataset", "disabled"), True, False),
                                                     (Output("segview-form", "className"), "pg-tool-busy", "")])
def _segview_run(_n, name, method, params, stats):
    """呼叫 demo.segment_view → trace 圖（golden/比較區段帶）+ [參數×統計] 偏離排序表（Holm，非告警）。"""
    if not params:
        return html.Span("⚠ 至少選 1 個監控參數", style={"color": "#ef6c00"}), go.Figure(), no_update
    import warnings as _w
    try:
        with _w.catch_warnings():
            _w.simplefilter("ignore")
            v = demo.segment_view(name, method=method, features=params, stats=stats or None)
    except Exception as e:
        return html.Span(f"❌ 分析失敗：{e}", style={"color": _BAD}), go.Figure(), no_update

    fig = go.Figure()
    shown = v["params"][:6]  # 限 6 條 trace 保可讀
    for p in shown:
        tr = v["traces"][p]
        fig.add_trace(go.Scatter(x=tr["x"], y=tr["v"], mode="lines", name=p, line={"width": 1}))
    for s, e in v["golden"]["runs"]:
        fig.add_vrect(x0=s, x1=e, fillcolor="rgba(16,185,129,0.10)", line_width=0)
    for s, e in v["query"]["segments"]:
        fig.add_vrect(x0=s, x1=e, fillcolor="rgba(99,102,241,0.12)", line_width=0)
    fig.update_layout(height=300, margin={"l": 44, "r": 10, "t": 30, "b": 28},
                      title=f"參數 trace（綠帶=golden、紫帶=比較區段；顯示前 {len(shown)}/{len(v['params'])} 參數）",
                      legend={"orientation": "h", "y": -0.22}, font={"size": 11})

    d = v["drift"]
    th = {"textAlign": "left", "padding": "4px 8px", "borderBottom": "2px solid #e3e8ef", "color": "#51607a"}
    td = {"padding": "4px 8px", "borderBottom": "1px solid #eef2ff"}
    head = html.Tr([html.Th(h, style=th) for h in ["參數", "統計", "段", "偏離 z", "Holm p", "判定"]])
    rows = []
    for c in d["cells"][:20]:
        if c["z"] is None:
            verdict, zt, pt = html.Span("樣本不足", style={"color": "#94a3b8"}), "—", "—"
        elif c["significant_holm"]:
            verdict = html.Span("偏離（Holm 顯著）", style={"color": _BAD, "fontWeight": 500})
            zt, pt = f"{c['z']:+.2f}", f"{c['p_raw']:.3f}"
        else:
            verdict = html.Span("雜訊內", style={"color": "#51607a"})
            zt, pt = f"{c['z']:+.2f}", f"{c['p_raw']:.3f}"
        seg = c["seg_global"]
        rows.append(html.Tr([html.Td(c["param"], style=td), html.Td(c["stat"], style=td),
                             html.Td(f"[{seg[0]},{seg[1]})" if seg else "—", style=td),
                             html.Td(zt, style=td), html.Td(pt, style=td), html.Td(verdict, style=td)]))
    table = html.Table([html.Thead(head), html.Tbody(rows)],
                       style={"width": "100%", "fontSize": "13px", "borderCollapse": "collapse"})
    status = html.Div([
        html.Div(v["note"], style={"marginBottom": "4px"}),
        html.Span(f"Holm 顯著 {d['n_significant']}/{d['n_comparisons']} 個 [參數×統計]；雜訊帶 z≈{d['chance_band_z']}；"
                  f"分段法 {v['method']}、{v['query']['n_segments']} 段（前 20 筆，依 |z| 排序）。",
                  style={"fontWeight": 500}),
    ])
    return status, fig, table


@app.callback([Output("pg-page-title", "children"), Output("pg-page-subtitle", "children")]
              + [Output(id, "className") for id, *_ in wb.NAV],
              Input("screen", "data"), Input("evt-product", "data"), Input("hist-proc", "data"))
def _shell_state(screen, evt_product=None, hist_proc=None):
    """頁首標題、副標與側欄亮哪一項。L2（§2.1、T-U22）：產線頁的「待辦」「模型與版本」分頁（帶線的 events／history）當產線頁
    處理——標題與副標用 TITLES["fleet"]、側欄固定亮「製程監控」，切分頁時不跳；不帶線的全廠待辦、版本頁照舊。
    evt-product、hist-proc 是 Input（不是 State）：從某條線的待辦按上一頁回到全廠待辦時 screen 不變、只有 evt-product 變。"""
    on_line_tab = screen in ("events", "history") and wb.page_state(
        screen, evt_line=evt_product, hist_line=hist_proc)["page"] == "line"
    key = "fleet" if on_line_tab else screen
    title, subtitle = wb.TITLES.get(key, wb.TITLES["home"])
    section = wb.PARENTS.get(key, key)
    return title, subtitle, *["pg-nav-item active" if target == section else "pg-nav-item" for _, target, *_ in wb.NAV]


@app.callback(Output("screen", "data", allow_duplicate=True), Output("evt-product", "data"),
              Output("evt-scope", "children"), Output("evt-filter", "value"),
              Output("evt-query", "value"),
              Input({"type": "ui-events", "pid": ALL, "source": ALL}, "n_clicks"), Input("evt-clear", "n_clicks"),
              Input("nav-events", "n_clicks"), State("screen", "data"),
              prevent_initial_call=True)
def _events_for_line(clicks, clear, _nav=0, screen=None):
    """到告警待辦（全廠或某條線）。L2（§2.6）：screen＝按下時所在的畫面——從產線頁「模型與版本」分頁（history）按「待辦」
    分頁時篩選設「全部紀錄」（主管查處理過的件；取代 B5-1 的按鈕），其餘「待處理」；source 以 "inc:" 開頭（L3「到待辦處理
    INC-xxxx」）→ 搜尋欄填那個編號、篩選「全部紀錄」（已關案的也找得到）。"""
    t = ctx.triggered_id
    if not ctx.triggered or not ctx.triggered[0].get("value"):
        return (no_update,) * 5
    if t in ("evt-clear", "nav-events"):
        return "events", None, _events_scope(None), "active", ""
    if not isinstance(t, dict) or not any(clicks or []):
        return (no_update,) * 5
    source = str(t.get("source") or "")
    if source.startswith("inc:"):
        return "events", t["pid"], _events_scope(t["pid"]), "all", source[len("inc:"):]
    flt = "all" if source == "tab" and screen == "history" else "active"
    return "events", t["pid"], _events_scope(t["pid"]), flt, ""


def _events_scope(pid):
    """告警待辦頁「目前篩選」的文字（_events_for_line 與 _sync_url 共用，L2）：沒有線→「全部製程」（字面不改：
    test_navigation_ui 比對）；有線→「目前篩選：名稱」（登錄讀不到用代號）。"""
    if not pid:
        return "全部製程"
    try:
        name = AssetStore(_REGISTRY).get_process(pid)["display_name"]
    except (KeyError, ValueError):
        name = pid
    return f"目前篩選：{name}"


# L2 §2.6 壞網址的說明（url-notice；畫面文字，沒有程式比對）
_URL_NOT_FOUND = "找不到這條產線：{pid}。可能已被移除或網址打錯；已移除的產線可到監控設定查看與還原。"
_URL_REMOVED = "網址指的是已移除的「{name}」，所以改開它的「模型與版本」：這裡可以查看版本與稽核紀錄，也可以在下方還原。"
_URL_NO_WIZARD = "建模精靈的進度不會存在網址裡（重新整理或用新分頁打開就會清空）；已改開監控設定，請從這裡重新開始。"


def _url_target(want, wiz_proc):
    """網址要的畫面 → 實際要開的畫面與說明（L2 §2.6 壞網址；只讀登錄，不寫任何東西）。回傳 (狀態, (標題, 說明) 或 None)。
    - 產線在登錄裡找不到（KeyError）→ 首頁＋「找不到這條產線…」；
    - 登錄讀不到（其他例外）→ 照網址開那條線、不說明（產線頁各區塊自己會寫讀不到的原因；不在這裡猜成「找不到」，Rule 12）；
    - 已移除（軟刪除）的線、要的不是「模型與版本」→ 改開它的「模型與版本」＋說明；
    - page=wizard 但這個分頁沒有進行中的精靈（wiz-proc 空）→ 監控設定＋說明；
    - 其餘照網址。"""
    if want["page"] == "line":
        try:
            p = AssetStore(_REGISTRY).get_process(want["line"])
        except KeyError:
            return {"page": "home", "line": None, "tab": None}, ("網址打不開指定的畫面",
                                                                _URL_NOT_FOUND.format(pid=want["line"]))
        except Exception:  # noqa: BLE001 —— 讀不到登錄由產線頁說明，這裡不猜
            return want, None
        if p.get("deleted") and want["tab"] != "versions":
            return ({**want, "tab": "versions"},
                    ("這條產線已被移除", _URL_REMOVED.format(name=p.get("display_name") or want["line"])))
        return want, None
    if want["page"] == "wizard" and not wiz_proc:
        return {"page": "settings", "line": None, "tab": None}, ("建模精靈沒有進行中的進度", _URL_NO_WIZARD)
    return want, None


@app.callback(Output("url", "search"),
              Output("screen", "data", allow_duplicate=True), Output("fleet-line", "data", allow_duplicate=True),
              Output("evt-product", "data", allow_duplicate=True), Output("evt-scope", "children", allow_duplicate=True),
              Output("evt-filter", "value", allow_duplicate=True), Output("evt-query", "value", allow_duplicate=True),
              Output("hist-proc", "data", allow_duplicate=True), Output("bundle-store", "data", allow_duplicate=True),
              Output("url-notice", "children"),
              Input("url", "search"), Input("screen", "data"), Input("fleet-line", "data"),
              Input("evt-product", "data"), Input("hist-proc", "data"),
              State("wiz-proc", "data"), State("bundle-store", "data"),
              prevent_initial_call="initial_duplicate")
def _sync_url(search, screen, fleet_line=None, evt_product=None, hist_proc=None, wiz_proc=None, bundle=None):
    """唯一寫網址（url.search）的 callback（L2 §2.6、設計 A §3.1；T-U7 鎖住）。兩個方向放在同一個函式：dash-renderer 把
    「自己的輸出又觸發自己」剪掉，不會無限迴圈；拆成兩個 callback 會互相再觸發，順序依賴瀏覽器端排程（探針對照組）。

    - 觸發者是畫面（screen、fleet-line、evt-product、hist-proc 變了）：目前畫面的狀態與網址**解析後**相同 → 不推網址（不推重複
      歷史；不比字串——參數順序不同、空白寫成 %20 或 + 都是同一個畫面），只清掉 url-notice（畫面動過，說明已不適用：例如照
      「沒有進行中的精靈」的說明按「新增監控製程」進到精靈，網址本來就是 ?page=wizard）；不同才輸出標準網址（pushState 一筆）
      並清掉 url-notice。
    - 觸發者是網址（初次載入 triggered_id=None、上一頁／下一頁、貼上的連結）：解析網址、經 _url_target 擋壞網址；與目前畫面
      相同就只寫 url-notice；不同就寫畫面——產線頁趨勢分頁同時寫 bundle-store（fleet.line_bundle，與目前相同不寫），待辦
      同時寫 evt-scope、evt-filter="active"、evt-query=""（與按「待辦」分頁一致）。**這個分支從不寫網址**：不多推歷史；壞網址
      留在網址列，按上一頁也不會被推回來。
    - 每個畫面輸出與目前值相同就回 no_update（不觸發下游重算，例如 fleet-line 相同就不重畫摘要）。"""
    t = ctx.triggered_id
    now = wb.page_state(screen, line=fleet_line, evt_line=evt_product, hist_line=hist_proc)
    if t not in (None, "url"):  # 畫面 → 網址
        if wb.parse_search(search) == now:
            return (no_update,) * 9 + ("",)  # 狀態＝網址：不推歷史；說明（若有）已不適用，清掉
        return (wb.url_search(now),) + (no_update,) * 8 + ("",)
    target, note = _url_target(wb.parse_search(search), wiz_proc)  # 網址 → 畫面
    out: list = [no_update] * 10
    out[9] = wb.notice(note[0], note[1], "warning") if note else ""
    if target == now:
        return tuple(out)
    page, pid, tab = target["page"], target["line"], target["tab"]
    new_screen = wb.TAB_SCREENS[tab] if page == "line" else page
    out[1] = no_update if new_screen == screen else new_screen
    if new_screen == "fleet":
        out[2] = no_update if pid == fleet_line else pid
        new = _fleet.line_bundle(_REGISTRY, _MODELS_DIR, _DATA_DIR, pid)
        out[8] = no_update if new == bundle else new
    elif new_screen == "events":
        line = pid if page == "line" else None
        out[3], out[4], out[5], out[6] = line, _events_scope(line), "active", ""
    elif new_screen == "history":
        out[7] = no_update if pid == hist_proc else pid
    return tuple(out)


@app.callback(Output("line-tabs", "children"),
              Input("screen", "data"), Input("fleet-line", "data"), Input("evt-product", "data"),
              Input("hist-proc", "data"), Input("line-asset", "data"), Input("registry-refresh", "data"),
              Input("events-refresh", "data"), prevent_initial_call=True)
def _line_tabs(screen, fleet_line=None, evt_product=None, hist_proc=None, asset=None, _r=None, _e=None):
    """產線頁的分頁列（L2 §2.6）：只在產線頁三個分頁顯示（wb.page_state 的 page="line"），其餘回 None（空白）。名稱讀登錄
    （讀不到用代號、不拋錯）；待辦數直接數這條線未結（open＋ack）的待辦，讀不到傳 None（寫「件數讀不到」）；燈號只在趨勢
    分頁顯示，只取 _fleet_detail 已算好的 line-asset，而且 pid 要是這條線（不同或沒有就不顯示）——line-asset 只在趨勢分頁
    更新，帶到待辦／版本分頁會是舊的（規格 §0.1 D10）。**不得另跑 assets_overview**（T-U9）。不鎖整頁、不在 dcc.Loading 裡。"""
    st = wb.page_state(screen, line=fleet_line, evt_line=evt_product, hist_line=hist_proc)
    if st["page"] != "line":
        return None
    pid = st["line"]
    try:
        p = AssetStore(_REGISTRY).get_process(pid)
        name, removed = p.get("display_name") or pid, bool(p.get("deleted"))
    except Exception:  # noqa: BLE001 —— 分頁列只是導覽，讀不到名稱照樣顯示代號
        name, removed = pid, False
    try:
        n_todo = sum(1 for i in IncidentStore(_INCIDENTS).list(product=pid) if i.get("status") in ("open", "ack"))
    except Exception:  # noqa: BLE001 —— 讀不到（損壞、被鎖）寫「件數讀不到」，不寫 0
        n_todo = None
    lamp = asset if st["tab"] == "trend" and isinstance(asset, dict) and asset.get("pid") == pid else {}
    return wb.line_tabs(pid, name, lamp.get("status"), n_todo, st["tab"], pending=bool(lamp.get("pending")),
                        removed=removed)


@app.callback(Output("event-evidence", "children"), Input({"type": "ui-evidence", "id": ALL}, "n_clicks"),
              prevent_initial_call=True, running=wb.busy_controls("event"))
def _event_evidence(clicks):
    if not isinstance(ctx.triggered_id, dict) or not ctx.triggered[0].get("value"):
        return no_update
    return _event_evidence_view(ctx.triggered_id["id"], where="events")


@app.callback(Output("line-evidence", "children"), Output("line-evidence-pid", "data"),
              Input({"type": "line-evidence", "id": ALL}, "n_clicks"), Input("fleet-line", "data"),
              State("line-evidence-pid", "data"), prevent_initial_call=True, running=wb.busy_controls("line_evidence"))
def _line_evidence(clicks, line=None, shown=None):
    """產線頁告警列「看這個參數的趨勢」（L3 §3.2）：在這一頁下方打開同一個證據面板（底部是「到待辦處理」）。使用者按的短
    計算 → 整頁鎖（op line_evidence）。換線 → 清空（不留別條線的面板）；告警列重畫出現的新按鈕（n_clicks＝0）不算按下。
    line-evidence-pid＝面板是在哪一條線打開的：在產線頁再點同一條線的卡片、分頁列的「趨勢與異常」會照樣寫同一個 pid 到
    fleet-line（Dash 對同值輸出仍觸發下游），新舊相同就不是換線，面板留著（L3 收尾）。"""
    if ctx.triggered_id == "fleet-line":
        return (no_update, no_update) if line == shown else ("", None)
    if not isinstance(ctx.triggered_id, dict) or not ctx.triggered[0].get("value"):
        return no_update, no_update
    return _event_evidence_view(ctx.triggered_id["id"], where="line"), line


# L3（§3.2、T-I11）：待辦頁證據面板的「回到 INC-xxxx 的卡片」——捲到那張卡（wb.event_list 的 evt-card-<編號>）。只捲畫面，
# 不改任何資料；輸出寫到一個沒有人讀的 Store。
app.clientside_callback("""function(clicks) {
    var cc = (window.dash_clientside || {}).callback_context || {};
    var t = (cc.triggered || [])[0];
    if (!t || !t.value) return window.dash_clientside.no_update;
    var pid = t.prop_id.slice(0, t.prop_id.lastIndexOf('.'));
    var el = document.getElementById('evt-card-' + JSON.parse(pid).id);
    if (el) { el.scrollIntoView({block: 'start'}); }
    return window.dash_clientside.no_update;
}""", Output("evt-card-scroll", "data"), Input({"type": "evt-card-back", "id": ALL}, "n_clicks"),
                        prevent_initial_call=True)


def _worst_evidence(it):
    """這件待辦目前的最嚴重窗是哪一筆證據給的（卡片的資料時間與下鑽窗跟著它；P1-M3，批次 2 留下的 (a)）。"""
    w = list(it.get("window") or [])
    hits = [e for e in it.get("evidence") or []
            if [(e.get("worst") or {}).get("start"), (e.get("worst") or {}).get("end")] == w]
    return hits[-1] if hits else None


def _stream_row_at(sid, row, ts):
    """資料流 ``sid`` 的第 ``row`` 列的資料時間是否就是 ``ts``：True／False；讀不到資料流或缺時間 → None（未核對）。"""
    import pandas as pd
    if not sid or row is None or not ts:
        return None
    try:
        part = _wsd.stream_rows(_wsd.stream_dataset_name(sid), int(row), int(row) + 1)
        got, want = pd.Timestamp(part["timestamp"].iloc[0]), pd.Timestamp(ts)
    except (_wsd.WorkspaceDataUnavailable, KeyError, ValueError, IndexError, TypeError):
        return None
    if (got.tzinfo is None) != (want.tzinfo is None):
        return None
    return bool(got == want)


def _stream_provenance(it):
    """資料流待辦最嚴重時段的出處：(證據, 資料流文字, 模型文字)（F0 第 2 輪，驗證者實測）。

    同一件待辦可能有多個 epoch 的證據都記著同一個最嚴重窗（換模型重評、改資料夾後鏈上的期間跨資料流重建），而證據的
    ``stream_id／model_label`` 記的是「那一輪」、不是「那一窗」：不能取最後一筆。資料流＝用資料流本身的列核對
    （第 start 列的資料時間＝最嚴重窗的資料時間）；恰好一條核對成功才寫，核對不了而只有一條可能時照寫並標「未能核對」，
    其餘寫「無法確定」（不猜）。模型＝這條資料流上 ``model_version`` 與待辦相同（待辦的主因就是那一版存的）的證據。"""
    w = list(it.get("window") or [])
    hits = [e for e in it.get("evidence") or []
            if [(e.get("worst") or {}).get("start"), (e.get("worst") or {}).get("end")] == w]
    sids = list(dict.fromkeys(e.get("stream_id") for e in hits if e.get("stream_id")))
    ts = it.get("detected_at") if any((e.get("worst") or {}).get("ts") for e in hits) else None
    check = {s: _stream_row_at(s, w[0] if w else None, ts) for s in sids}
    ok = [s for s in sids if check[s] is True]
    sid = ok[0] if len(ok) == 1 else (sids[0] if not ok and len(sids) == 1 and check[sids[0]] is None else None)
    if sid is not None:
        stream = _wsd.stream_dataset_name(sid) + ("" if check[sid] else "，讀不到這條資料流、未能核對列號")
        hits = [e for e in hits if e.get("stream_id") == sid]
    elif sids:
        stream = "無法確定是哪一條：用資料流本身的資料核對不出這一段在哪一條資料流，系統不猜"
        hits = []
    else:
        stream = "未記錄"
    mv = it.get("model_version")
    same = [e for e in hits if mv and e.get("model_version") == mv] or hits
    labels = list(dict.fromkeys(e.get("model_label") for e in same if e.get("model_label")))
    label = labels[0] if len(labels) == 1 else (f"建立於 {mv}" if mv else "未記錄")
    return (same[0] if same else {}), stream, label


def _evidence_actions(it, where):
    """證據面板底部（L3 §3.2、T-I11）：產線頁上 →「到待辦處理 INC-xxxx」（切到這條線的待辦分頁、搜尋這一件、篩選全部紀錄）；
    待辦頁上 →「回到 INC-xxxx 的卡片」（面板在清單最上方，看完不用捲回去找卡）。"""
    iid = it["id"]
    if where == "line":
        return html.Div([wb.button(f"到待辦處理 {iid}", {"type": "ui-events", "pid": it.get("product"),
                                                          "source": f"inc:{iid}"}, primary=True)], className="pg-actions")
    return html.Div([wb.button(f"回到 {iid} 的卡片", {"type": "evt-card-back", "id": iid})], className="pg-actions")


def _trend_column(direction, tag_map=None):
    """畫趨勢要讀的資料欄：L3 起的待辦存了 data_column；舊紀錄只有顯示名稱 → 依位號對照反查（查不到就用名稱本身）。"""
    d = direction or {}
    if d.get("data_column"):
        return str(d["data_column"])
    name = d.get("variable")
    if not name:
        return None
    back = {str(v): str(k) for k, v in (tag_map or {}).items()}
    return back.get(str(name), str(name))


def _evidence_trend(name, direction, window, *, column=None, unit=None):
    """參數趨勢區塊（L3 §3.2）：讀最嚴重那一段前後各 10 段的原始數值畫圖（demo.variable_trend，不載模型、不評分）。
    讀不到（資料不見、舊待辦沒有欄名）就照實寫原因，不讓整個證據面板失敗、不拿別的資料補（Rule 12）。"""
    column = column or _trend_column(direction)
    if not name or not column or not window or len(window) != 2:
        return html.P("這件待辦沒有保存可以畫趨勢的資料欄或時段，不畫趨勢。", className="pg-help")
    start, end = int(window[0]), int(window[1])
    try:
        trend = demo.variable_trend(name, column, start, end, pad_rows=10 * max(1, end - start))
    except Exception as exc:  # noqa: BLE001 —— 趨勢只是輔助，讀不到照實說
        why = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc  # KeyError 轉字串會多一對英文引號
        return html.P(f"這個參數的趨勢讀不到：{why}", className="pg-help", style={"color": "#b26a00"})
    notes = [wb.TREND_NOTE]
    if not has_values(direction):
        notes.append("這件是較早開立的待辦，沒有保存正常範圍，只畫數值。")
    if trend.get("downsampled"):
        notes.append(f"資料點多，每 {trend['step']} 筆畫成一點（平均）。")
    if trend.get("other_spans"):  # L3 第一輪紅隊：別的產品不能用這個產品的正常範圍框
        notes.append("灰底是其他產品的時段，正常範圍帶只適用於這個產品。")
    return html.Div([dcc.Graph(figure=_fleet.variable_trend_figure(trend, direction, unit=unit),
                               config={**wb.GRAPH_CONFIG, "displayModeBar": False}),
                     html.P("".join(notes), className="pg-help")])


def _stream_evidence_view(it, where="events"):
    """資料流（stream）待辦的異常證據（畫面流程定稿 F0、§8.1 T-I4）：待辦的列號是資料流本身的列號，拿這條線登錄的
    資料集（建模資料）的同樣列號重算會指到別的資料。只顯示開案時保存的主因、一起偏的參數與偏高偏低（自動監控評這一段
    時已用資料流本身算好），不重算；品質種類沒有保存逐段的品質數字，照實說並指路。
    L3（§3.2）：主因卡（偏多少附單位）＋這條資料流本身的參數趨勢（只讀那幾列）＋一起偏的參數占比。"""
    ev, stream, label = _stream_provenance(it)
    source = ev.get("data_source") or ("無法確定" if stream.startswith("無法確定") else "未記錄")
    if it.get("title_prefix"):
        label += f"（{it['title_prefix']}）"
    when = wb.incident_time(it, it.get("detected_at")) or "未記錄"
    line_name = (it.get("line") or {}).get("display_name") or it.get("product")
    drill = (f"要看這一段的詳細指標，請到這條線的產線頁，在下方「完整趨勢與逐段證據」的時間線上點資料時間 {when} 的那一段"
             "（用資料流本身的資料計算）。")
    data_name = wb.incident_data_name(it, ev) if ev.get("stream_id") else None
    body = [html.H3(f"{it['id']} · 異常證據"),
            wb.notice("這件是即時資料流的待辦：顯示開案時保存的證據，不重算",
                      f"{line_name} · 資料來源「{source}」（資料流 {stream}）· 最嚴重時段"
                      f"（資料時間 {when}）· 模型 {label}。下面是自動監控評這一段時，用資料流本身的資料算好、隨待辦保存"
                      "的結果；這裡不拿建模時登錄的資料重算，以免對到別的資料。")]
    if it.get("kind") == "quality":
        body += [wb.instrument_card(it),
                 wb.notice("品質量測偏移", "這件是品質量測偏移，不是單一參數偏移。待辦沒有保存逐段的品質數字"
                           "（實際 Y、預測 Ŷ、可信帶）。" + drill, "warning"), _evidence_actions(it, where)]
        return html.Section(body, className="pg-panel")
    direction = it.get("direction") or {}
    unit = wb.declared_unit(data_name, _trend_column(direction))
    body.append(wb.instrument_card({**it, "top_cause": it.get("top_cause") or ev.get("top_cause") or "未記錄"},
                                   unit=unit))
    if data_name:
        body.append(_evidence_trend(data_name, direction, it.get("window"), unit=unit))
    else:  # 不知道是哪一條資料流（或沒記錄）：不畫，不猜
        body.append(html.P("無法確定最嚴重時段在哪一條資料流，不畫趨勢（不猜）。", className="pg-help"))
    body.append(wb.contributor_table(it.get("top_contributors") or ev.get("top_contributors") or []))
    body.append(html.P("先核對資料有效性，再對照當時操作與檢驗紀錄。參數排序提供查核線索，不直接指定調整方向。" + drill,
                       className="pg-help"))
    body.append(_evidence_actions(it, where))
    return html.Section(body, className="pg-panel")


def _workspace_evidence_view(it, ev, where="events"):
    """資料管理報告開的待辦（套用線，L3 §3.3）：主因卡照顯示（主因、偏高或偏低）；報告的列號是報告內的列號，拿別的資料
    畫會對到別的地方 → 不畫趨勢、指路到那份報告。"""
    body = [html.H3(f"{it['id']} · 異常證據"),
            wb.instrument_card(it),
            wb.notice("這件依資料管理的驗證報告開立",
                      f"報告「{ev.get('report_title') or ev.get('report_id')}」（{it.get('title_prefix') or '離線回播'}）。"
                      f"最嚴重時段（資料時間 {wb.incident_time(it, it.get('detected_at'))}）："
                      "報告的列號是報告內的列號，這裡不拿別的資料畫參數趨勢、也不重算；逐段證據請到這條線的「模型與版本」分頁，"
                      "按步驟條的「去驗證」查看該份報告。")]  # L4：原暫寫「資料管理 → 驗證與使用版本」
    if it.get("kind") != "quality":
        body.append(wb.contributor_table(it.get("top_contributors") or []))
    body.append(_evidence_actions(it, where))
    return html.Section(body, className="pg-panel")


def _event_evidence_view(incident_id, where="events"):
    """待辦的異常證據（待辦卡「查看異常證據」與產線頁告警列「看這個參數的趨勢」共用；L3 §3.2）。由上而下：主因卡 →
    參數趨勢（依最嚴重證據的 source_mode：static 讀證據的資料集、stream 讀那條資料流、workspace 不畫）→ 一起偏的參數
    （在前 5 名中的占比，不顯示原始分數）→ 底部動作（where="line"：到待辦處理；"events"：回到卡片）。
    static 仍用最嚴重證據的模型與窗重算（既有意圖：模型版本、品質證據，以及舊待辦沒存一起偏的參數時的排行）。"""
    try:
        it = next(i for i in IncidentStore(_INCIDENTS).list() if i["id"] == incident_id)
        ev = _worst_evidence(it)
        if (ev.get("source_mode") if ev is not None else it.get("source_mode")) == "stream":
            return _stream_evidence_view(it, where)  # F0：資料流的列號不是登錄資料集的列號，不重算
        if ev is not None and ev.get("source_mode") == "workspace":
            # 資料管理報告的列號是段內列號：拿登錄資料集重算會指到別的資料，只指路、不重算
            return _workspace_evidence_view(it, ev, where)
        store = AssetStore(_REGISTRY)
        p = store.get_process(it["product"])
        models = store.list_models(it["product"], include_deleted=True)
        m = next((m for m in models if m["id"] == ev.get("model_key")), None) if ev is not None else None
        version = it.get("model_version")
        if m is None:
            m = next((m for m in models if m["created_at"] == version), None) if version else store.current_model(it["product"])
        if m is None:
            raise ValueError("找不到事件對應的模型版本，請先查看模型歷史。")
        dataset = (ev or {}).get("dataset") or p["dataset"]
        tag_map = demo.tag_map_for(_MODELS_DIR, dataset)
        d = demo.window_detail(os.path.join(_MODELS_DIR, m["path"]), dataset, *it["window"], tag_map=tag_map,
                               validity=_validity_ctx(policy.line_ref(p)))  # A8（b1）：這條線的例外
        # A7：依目前的卡值檢查這段無法判讀（升級前因卡值被報成製程偏移、已開的待辦正是這種案子）→ 不提早結束：照樣畫
        # 開案時存的主因與一起偏的參數，加一個框說明（這次的排行是空的，不用）
        unreadable = d.get("status") == "unavailable"
        direction = it.get("direction") or {}
        column = _trend_column(direction, tag_map)
        unit = wb.declared_unit(dataset, column)
        body = [html.H3(f"{it['id']} · 異常證據"),
                wb.notice("核對當時的製程與量測", f"{p['display_name']} · 最嚴重時段（資料時間 "
                          f"{wb.incident_time(it, it.get('detected_at'))}）· 模型 v{m['version']}"
                          + ("。舊事件未保存模型版本，本次以現役模型重算。" if not version and ev is None
                             else "。使用這件待辦最嚴重時段對應的模型重算。")),
                wb.instrument_card(it, unit=unit)]
        if unreadable:
            opened = wb.shown_time(it.get("opened_at")) if it.get("opened_at") else "較早"
            body.insert(2, wb.notice("此窗依目前的卡值檢查無法判讀",
                                     f"依目前的卡值檢查，這段無法判讀（{(d.get('verdict') or {}).get('reason')}）；這件待辦是 "
                                     f"{opened} 依當時的規則開立的。下面是開案時存的內容；先確認儀表，再處理這件待辦。", "unknown"))
        if it.get("kind") == "quality":
            body.append(wb.quality_evidence(d.get("soft_sensor") or {}))
        else:
            body.append(_evidence_trend(dataset, direction, it.get("window"), column=column, unit=unit))
        # 一起偏的參數：待辦存的那一份（開案時算的）；舊待辦沒存 → 用這次重算的排行（無法判讀時這次的排行是空的，不用）
        body.append(wb.contributor_table(it.get("top_contributors") or ([] if unreadable else d.get("rbc_ranking")) or []))
        body.append(html.P("先核對資料有效性，再對照當時操作與檢驗紀錄。參數排序提供查核線索，不直接指定調整方向。",
                           className="pg-help"))
        body.append(_evidence_actions(it, where))
        return html.Section(body, className="pg-panel")
    except FaultsUnreadable as exc:  # A8（b1）：宣告檔讀不到 → 明講、不評分
        return wb.notice(wb.FAULTS_TITLE, wb.faults_text(exc), "warning")
    except Exception as exc:
        return wb.notice("無法載入異常證據", str(exc), "unknown")


@app.callback(Output("wizard-bundle", "data", allow_duplicate=True), Output("build-result", "children", allow_duplicate=True),
              Output("wstep", "data", allow_duplicate=True), Output("wizard-pending", "data", allow_duplicate=True),
              Input("wiz-proc", "data"), Input("dataset", "value"), Input("feature-sel", "value"),
              Input("golden-spec", "data"), Input("window", "value"), Input("wiz-name", "value"),
              State("wstep", "data"), prevent_initial_call=True)
def _invalidate_legacy(*values):
    step = values[-1] or 1
    return None, "設定已更新，請重新建立並驗收模型。", 1 if ctx.triggered_id == "wiz-proc" else min(step, 4), None


@app.callback(Output("go-results", "disabled"), Input("wizard-bundle", "data"), Input("registry-refresh", "data"))
def _legacy_result_ready(bundle, _refresh=0):
    return not bool((bundle or {}).get("bundle_path")) or not _registered_process_active(bundle)


@app.callback(Output("window-detail", "children", allow_duplicate=True), Output("timeline", "clickData"),
              Output("thr-readout", "children", allow_duplicate=True),
              Input("bundle-store", "data"), prevent_initial_call=True)
def _clear_model_evidence(bundle):
    return "", None, ""


@app.callback(Output("event-evidence", "children", allow_duplicate=True),
              Input("evt-product", "data"), Input("screen", "data"), Input("evt-filter", "value"),
              Input("evt-query", "value"), prevent_initial_call=True)
def _clear_event_evidence(*_):
    return ""


# 畫面流程定稿 G1 §1.4：做完一步自動捲到結果。沿用原本 event-focus 的做法（通用化成 wb.autoscroll_js），每個結果區
# 一個 clientside callback；待辦證據（event-evidence）照舊輸出到 event-focus。
for _target in wb.AUTOSCROLL_TARGETS:
    app.clientside_callback(wb.autoscroll_js(_target),
                            Output("event-focus" if _target == "event-evidence" else f"pg-scroll-{_target}", "data"),
                            Input(_target, "children"), Input("pg-controls", "className"), prevent_initial_call=True)


# 畫面流程定稿 G1 §1.1：計算中提示與鎖定。只有 page_lock 為真的 op 忙碌時才整頁鎖（inert）與停用組合控制項；提示取鎖住
# 的那一個（沒有整頁鎖時取第一個忙碌中的），寫「正在〔動作〕… 已等 N 秒（通常約…）」，每秒更新（忙碌結束清掉計時器）。
# 提示是純文字，React 以 textContent 更新；計時器也只改 textContent，兩者不會互相打架。
_BUSY_JS = """function() {
    var LABELS = %s, OPS = %s, N = %d;
    var w = window, flags = Array.prototype.slice.call(arguments);
    var busy = OPS.filter(function(op, i) { return !!flags[i]; });
    var since = w._pgBusySince = w._pgBusySince || {};
    Object.keys(since).forEach(function(op) { if (busy.indexOf(op) < 0) delete since[op]; });
    busy.forEach(function(op) { if (!since[op]) since[op] = Date.now(); });
    var locking = busy.filter(function(op) { return LABELS[op][2]; });
    var lock = locking.length > 0;
    var controls = document.getElementById('pg-controls');
    if (controls) controls.inert = lock;
    var shown = lock ? locking[0] : busy[0];
    var text = function() {
        if (!shown || !since[shown]) return '';
        var L = LABELS[shown], sec = Math.max(0, Math.round((Date.now() - since[shown]) / 1000));
        return '正在' + L[0] + '… 已等 ' + sec + ' 秒' + (L[1] ? '（' + L[1] + '）' : '') + '。'
            + (L[2] ? '完成後即可繼續操作。' : '可以先到其他頁，算完回來看結果。');
    };
    w._pgBusyText = text;
    if (shown && !w._pgBusyTimer) {
        w._pgBusyTimer = setInterval(function() {
            var el = document.getElementById('ui-busy-message'), t = w._pgBusyText ? w._pgBusyText() : '';
            if (el && t) el.textContent = t;
        }, 1000);
    }
    if (!shown && w._pgBusyTimer) { clearInterval(w._pgBusyTimer); w._pgBusyTimer = null; }
    return [lock ? 'pg-controls busy' : 'pg-controls', text()].concat(Array(N).fill(lock));
}""" % (json.dumps(wb.BUSY_LABELS, ensure_ascii=False), json.dumps(list(wb.BUSY_OPERATIONS)), len(wb.COMPOSITE_CONTROLS))
app.clientside_callback(_BUSY_JS, [Output("pg-controls", "className"), Output("ui-busy-message", "children")]
                        + [Output(id, "disabled") for id in wb.COMPOSITE_CONTROLS],
                        [Input(f"ui-busy-{op}", "data") for op in wb.BUSY_OPERATIONS])


# ---------- 畫面流程定稿 G1 §1.2：目前使用者帶入與閒置清空 ----------
_PREFILL_KEYS = {"activate-actor": {"mid": ALL, "where": ALL}, "policy-actor": {"key": ALL},
                 "policy-line-actor": {"key": ALL}, "src-actor": {"pid": ALL, "where": ALL},
                 "src-rebase-actor": {"pid": ALL, "where": ALL}, "del-proc-actor": {"pid": ALL},
                 "restore-proc-actor": {"pid": ALL}, "rollback-actor": {"pid": ALL},
                 "exempt-actor": {"pid": ALL}}  # A8（b1）：產線頁「不檢查卡值的例外」新增與解除共用的姓名欄
assert set(_PREFILL_KEYS) == set(wb.PREFILL_PATTERN)


def _prefilled(current, previous, value):
    new = wb.prefill_value(current, previous, value)
    return no_update if new == ("" if value is None else str(value)) else new


@app.callback(*[Output(i, "value", allow_duplicate=True) for i in wb.PREFILL_STATIC],
              *[Output({"type": t, **_PREFILL_KEYS[t]}, "value", allow_duplicate=True) for t in wb.PREFILL_PATTERN],
              Output("current-user-prev", "data"),
              Input(*wb.CURRENT_USER), State("current-user-prev", "data"),
              *[State(i, "value") for i in wb.PREFILL_STATIC],
              *[State({"type": t, **_PREFILL_KEYS[t]}, "value") for t in wb.PREFILL_PATTERN],
              prevent_initial_call="initial_duplicate")
def _prefill_actors(current, previous, *values):
    """頁首目前使用者 → 各姓名欄（§1.2，使用者裁決 Q1）：空欄或「還是上一位」的欄位換成目前使用者（目前使用者清空時一起
    清空）；被刻意改成別人的不動（``wb.prefill_value``）。理由、說明、門檻值、勾選框一律不帶入。稽核照記表單送出當下那一欄
    的值（不直接讀頁首）。沒變的欄位回 no_update（不觸發依賴這些欄位的 callback）。"""
    n = len(wb.PREFILL_STATIC)
    statics = [_prefilled(current, previous, v) for v in values[:n]]
    patterns = [[_prefilled(current, previous, v) for v in (group or [])] for group in values[n:]]
    return (*statics, *patterns, str(current or ""))


# 閒置清空（§1.2）：沿用每 60 秒的 tick 檢查最後一次點擊／按鍵；閒置 ≥ USER_IDLE_MINUTES 且有填 → 清空目前使用者（帶入的
# 欄位經 _prefill_actors 一起清空），頁首寫明原因。重新填了名字就收起提示。已在隔離的瀏覽器實測：重新整理後帶入、換人、
# 閒置清空（把最後操作時間往前調 31 分鐘模擬）；實際等 30 分鐘沒有實測（W 走查再確認）。
# 一定要 prevent_initial_call=True（行為驗證者重現）：它輸出到目前使用者欄位，若載入時也跑而回 no_update，Dash 會略過
# _prefill_actors 的載入呼叫——按 F5 後各姓名欄不帶入、「上一位」也沒記到，換人或閒置清空時會留著上一班的名字。
# 因此第一次執行是第一次 tick（載入後 60 秒）或使用者改名字時：那時才掛監聽、起算最後操作時間（只會讓閒置清空最多晚
# 1 分鐘，不會提早）。
_IDLE_JS = """function(n, user) {
    var w = window, USER_IDLE_MS = %d, nu = w.dash_clientside.no_update;
    if (!w._pgIdleWatch) {
        w._pgIdleWatch = true;
        w._pgLastActive = Date.now();
        ['click', 'keydown'].forEach(function(e) {
            document.addEventListener(e, function() { w._pgLastActive = Date.now(); }, true);
        });
    }
    var cc = w.dash_clientside.callback_context || {};
    var byUser = (cc.triggered || []).some(function(t) { return t && t.prop_id === '%s.%s'; });
    // 改名字本身就是操作（貼上、自動填入不一定有點擊／按鍵事件）：重新起算，免得下一次 tick 把剛填的名字當閒置清掉
    if (byUser) { w._pgLastActive = Date.now(); return [nu, user ? '' : nu]; }
    if (user && Date.now() - w._pgLastActive >= USER_IDLE_MS) return ['', '已閒置 %d 分鐘，請重新填寫目前使用者。'];
    return [nu, nu];
}""" % (wb.USER_IDLE_MINUTES * 60000, wb.CURRENT_USER[0], wb.CURRENT_USER[1], wb.USER_IDLE_MINUTES)
app.clientside_callback(_IDLE_JS, Output(*wb.CURRENT_USER), Output("current-user-note", "children"),
                        Input("tick", "n_intervals"), Input(*wb.CURRENT_USER), prevent_initial_call=True)


# ---------- 畫面流程定稿 G1 §1.3：危險動作最終鈕上的名字跟著姓名欄即時更新（只改文字與停用，不碰資料） ----------
_DANGER_LABEL_JS = """function(actor, action) {
    actor = String(actor || '').trim();
    return actor ? '以 ' + actor + ' 的名義' + action : '請先填姓名，再' + action;
}"""


def _label_js(body, params="actor, tpl"):
    return "function(" + params + ") {\n    var L = (" + _DANGER_LABEL_JS + ");\n" + body + "\n}"


_NO_NAME = "!String(actor || '').trim()"
app.clientside_callback(_label_js("    return [L(actor, '移除「' + (tpl || {}).name + '」'), " + _NO_NAME + "];"),
                        Output({"type": "del-proc", "pid": MATCH}, "children"),
                        Output({"type": "del-proc", "pid": MATCH}, "disabled"),
                        Input({"type": "del-proc-actor", "pid": MATCH}, "value"),
                        State({"type": "del-proc-label", "pid": MATCH}, "data"), prevent_initial_call=True)
app.clientside_callback(_label_js("    return [L(actor, (tpl || {}).action || ''), " + _NO_NAME + "];"),  # A7：退回
                        Output({"type": "rollback-model", "pid": MATCH}, "children"),
                        Output({"type": "rollback-model", "pid": MATCH}, "disabled"),
                        Input({"type": "rollback-actor", "pid": MATCH}, "value"),
                        State({"type": "rollback-label", "pid": MATCH}, "data"), prevent_initial_call=True)
# A8（b1，規格附錄 A.4 第 4、5 點）：「不檢查卡值」新增鈕的文字與停用跟著儀表與姓名欄；解除鈕跟著姓名欄（一般色、不寫
# 「以 某某 的名義」：不是 UI-G1 危險動作，§11 D19）。宣告檔讀不到（meta.locked）→ 整組停用。
_EXEMPT_ADD_JS = """function(col, actor, meta) {
    if ((meta || {}).locked) return ['儀表例外與故障紀錄讀不到', true];
    if (!col) return ['請先選儀表', true];
    if (!String(actor || '').trim()) return ['請先填姓名，再標記 ' + col + ' 不檢查卡值', true];
    return ['標記 ' + col + ' 不檢查卡值', false];
}"""
_EXEMPT_RESOLVE_JS = """function(actor, meta, clicks) {
    var off = Boolean((meta || {}).locked) || !String(actor || '').trim();
    return (clicks || []).map(function() { return off; });
}"""
app.clientside_callback(_EXEMPT_ADD_JS,
                        Output({"type": "exempt-add", "pid": MATCH}, "children"),
                        Output({"type": "exempt-add", "pid": MATCH}, "disabled"),
                        Input({"type": "exempt-column", "pid": MATCH}, "value"),
                        Input({"type": "exempt-actor", "pid": MATCH}, "value"),
                        State({"type": "exempt-meta", "pid": MATCH}, "data"), prevent_initial_call=True)
app.clientside_callback(_EXEMPT_RESOLVE_JS,
                        Output({"type": "exempt-resolve", "rid": ALL, "pid": MATCH}, "disabled"),
                        Input({"type": "exempt-actor", "pid": MATCH}, "value"),
                        State({"type": "exempt-meta", "pid": MATCH}, "data"),
                        State({"type": "exempt-resolve", "rid": ALL, "pid": MATCH}, "n_clicks"),
                        prevent_initial_call=True)
app.clientside_callback(_label_js("    return L(actor, (tpl || {}).action || '');"),
                        Output({"type": "activate-model", "mid": MATCH, "where": MATCH}, "children"),
                        Input({"type": "activate-actor", "mid": MATCH, "where": MATCH}, "value"),
                        State({"type": "activate-meta", "mid": MATCH, "where": MATCH}, "data"), prevent_initial_call=True)
app.clientside_callback(_label_js("    return [L(actor, (tpl || {}).action || ''), " + _NO_NAME + "];"),
                        Output({"type": "src-rebase", "pid": MATCH, "where": MATCH}, "children"),
                        Output({"type": "src-rebase", "pid": MATCH, "where": MATCH}, "disabled"),
                        Input({"type": "src-rebase-actor", "pid": MATCH, "where": MATCH}, "value"),
                        State({"type": "src-rebase-label", "pid": MATCH, "where": MATCH}, "data"), prevent_initial_call=True)
app.clientside_callback(_label_js("    if (!(tpl || {}).danger) return [window.dash_clientside.no_update, window.dash_clientside.no_update];\n"
                                  "    return [L(actor, tpl.action), " + _NO_NAME + "];"),
                        Output({"type": "src-bind", "pid": MATCH, "where": MATCH}, "children"),
                        Output({"type": "src-bind", "pid": MATCH, "where": MATCH}, "disabled"),
                        Input({"type": "src-actor", "pid": MATCH, "where": MATCH}, "value"),
                        State({"type": "src-bind-label", "pid": MATCH, "where": MATCH}, "data"), prevent_initial_call=True)
# 改回全系統預設：對象跟著下拉選的線（picked＝選的值，options＝選項）
app.clientside_callback(_label_js("    var opt = (options || []).filter(function(o) { return o.value === picked; })[0];\n"
                                  "    var name = opt ? '把「' + opt.label + '」改回全系統預設' : '把這條線改回全系統預設';\n"
                                  "    return [L(actor, name), " + _NO_NAME + "];", params="actor, picked, options"),
                        Output({"type": "policy-line-reset", "key": MATCH}, "children"),
                        Output({"type": "policy-line-reset", "key": MATCH}, "disabled"),
                        Input({"type": "policy-line-actor", "key": MATCH}, "value"),
                        Input({"type": "policy-line-select", "key": MATCH}, "value"),
                        State({"type": "policy-line-select", "key": MATCH}, "options"), prevent_initial_call=True)
# 清除殘留設定：每一列的最終鈕都用上方同一個修改人欄（ALL）
app.clientside_callback(_label_js("    var a = (actor || [])[0];\n"
                                  "    var labels = (tpl || []).map(function(t) { return L(a, '清除「' + (t || {}).name + '」的停機門檻設定'); });\n"
                                  "    return [labels, (tpl || []).map(function() { return !String(a || '').trim(); })];"),
                        Output({"type": "policy-line-clear", "pid": ALL}, "children"),
                        Output({"type": "policy-line-clear", "pid": ALL}, "disabled"),
                        Input({"type": "policy-line-actor", "key": ALL}, "value"),
                        State({"type": "policy-line-clear-label", "pid": ALL}, "data"), prevent_initial_call=True)


app.layout = wb.shell(app.layout)
_bw.register(app, val_log_dir=os.path.join(_MODELS_DIR, 'batch_validation_logs'))  # batch-AVM 9 步精靈 callbacks（INC-5；與 5 步精靈並存；AF6：第⑧關的驗證紀錄放在 batch_analyses 旁邊）
_bq.register(app, os.path.join(_MODELS_DIR, 'batch_analyses'))
_bat.register(app, folder=os.path.join(_MODELS_DIR, 'batch_analyses'))  # 2026-11 AF7：審查頁讀模型、存審查報告（同一個資料夾）
_dw.register(app, data_dir=_DATA_DIR, registry_path=_REGISTRY, models_dir=_MODELS_DIR)
_fleet.register(app, registry_path=_REGISTRY, models_dir=_MODELS_DIR, incidents_path=_INCIDENTS, workspace_dir=_DATA_DIR)  # #4 產線總覽
_ds.register(app, data_dir=_DATA_DIR, registry_path=_REGISTRY, models_dir=_MODELS_DIR, storage_ctx=_storage_ctx)  # P1-M5 資料來源卡

if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("HEALTH_INDEX_PORT", "8051")))
