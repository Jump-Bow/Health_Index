"""從 API 取得資料（資料管理「① 加入另一份資料」的第二種來源）與資料來源設定清單（監控設計 §5.3、批次 7）。

流程與手動匯入同一條路（D-3）：填 API 連線設定（網址、參數、時間參數、認證的環境變數名稱、回傳格式）→「試抓」看回傳
的欄位與前幾筆（不存任何東西）→ 下方「確認資料的意義」與匯入檔案共用（時間欄、時區、取樣間隔、機台、參數、單位、
無效值代碼、量測極限）→「存 API 設定並抓成資料版本」：設定封存成新版本（改既有設定要對得上畫面上的版本），再依時段抓
歷史資料存成資料版本（``SourceCatalog.pull_history``；量測極限的確認和手動匯入一樣；沒宣告的文字依使用者裁決 Q-M3
當無效值，畫面醒目列出參數、文字與資料時間）。

金鑰：只填**環境變數名稱**；值放在執行網頁與自動監控的 Windows 帳號的使用者環境變數。畫面只顯示「這個網頁程式讀得到／
讀不到」，從不顯示值。真實 API 規格待 IT 回覆（使用者裁決 Q-M4）；第一版只支援寬表＋Basic／Bearer。
本檔是呈現殼：設定檢查、抓取、遮蔽金鑰的規則全在 ``health_index.deploy.ingest``（已測）。
"""
from __future__ import annotations

import hashlib
import json
import os
from uuid import uuid4

from dash import Input, Output, State, dash_table, dcc, html, no_update

from health_index.deploy import ingest
from health_index.deploy.data_workspace import DataWorkspace, RangeConfirmationRequired

try:
    from frontend import workbench as wb
except ImportError:  # script 直跑
    import workbench as wb  # type: ignore[no-redef]

SECRET_NOTE = ("金鑰放在執行網頁與自動監控的 Windows 帳號的使用者環境變數裡，這裡只填變數名稱（例如 PIMS_API_TOKEN），"
               "不要填金鑰本身。設定或修改環境變數後，網頁程式和自動監控都要重新啟動才讀得到。")
PARAMS_NOTE = ("參數一行一個「名稱=值」；值是金鑰時寫「名稱=env:變數名」。注意：放在參數裡的金鑰會出現在網址，可能被代理伺服器或"
               "對方的紀錄記下，建議改用認證方式或 header。")
REUSE_NOTE = ("只帶入這一區的連線設定（網址、參數、認證、回傳格式）。下方「確認資料的意義」的欄位對應、單位、無效值代碼與"
              "量測極限不會帶入：試抓後要重新填（例如要把狀態文字加進無效值代碼時，也要把整份欄位對應重新填好），再保存。")
SPEC_NOTE = ("第一版只支援寬表：每筆一個時間點、各參數各一欄（JSON 記錄清單或 CSV）；認證只支援 Bearer、Basic，或 header 引用"
             "環境變數。真實 API 的規格（寬表或長表、品質旗標、分頁限流）等 IT 回覆後再加，不猜。")
# 2026-10 D1（W1 §5.5；主代理擇定 Q1）：「從 API 取得」這一版不收化驗值、不記取值方式
API_VALUE_KIND_NOTE = "從 API 取得的資料這一版不記錄取值方式與點位描述；請向 IT 確認 API 給的是平均值還是當時值。"
API_LAB_REFUSED = ("從 API 取得的資料，這一版不保存化驗值。請清空「化驗值欄位」再存；化驗值請放在檔案裡，用「上傳檔案（Excel／CSV）」"
                   "匯入。")
_FIELDS = ("title", "url", "params", "start_param", "end_param", "time_format", "auth", "token_env", "user_env",
           "pass_env", "headers", "format", "records_path", "timeout", "retries", "settle")
DEFAULT_FORM = {"title": "", "url": "", "params": "", "start_param": "start", "end_param": "end",
                "time_format": "iso_utc", "auth": "bearer", "token_env": "", "user_env": "", "pass_env": "",
                "headers": "", "format": "json_records", "records_path": "data.items",
                "timeout": ingest.API_DEFAULTS["timeout_s"], "retries": ingest.API_DEFAULTS["retries"],
                "settle": ingest.API_DEFAULTS["settle_seconds"]}


def _pairs(text) -> dict:
    """「名稱=值」一行一個 → dict；值以 env: 開頭（可有前綴，例如「Token env:VAR」）→ {"env": 變數名[, "prefix"]}。
    寫不出名稱的行原樣留下（讓後端給白話錯誤），不默默丟掉。"""
    out: dict = {}
    for line in str(text or "").splitlines():
        if not line.strip():
            continue
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep:
            out[line.strip()] = ""
            continue
        if "env:" in value:
            prefix, _, env = value.partition("env:")
            item = {"env": env.strip()}
            if prefix:
                item["prefix"] = prefix
            out[name] = item
        else:
            out[name] = value
    return out


def _pairs_text(items) -> str:
    lines = []
    for name, value in (items or {}).items():
        if isinstance(value, dict):
            lines.append(f"{name}={value.get('prefix') or ''}env:{value.get('env')}")
        else:
            lines.append(f"{name}={value}")
    return "\n".join(lines)


def connection_from_form(form: dict) -> dict:
    """畫面欄位 → API 連線設定（未檢查；檢查在 ``ingest._check_api_connection``，錯誤訊息從那裡來）。"""
    f = {**DEFAULT_FORM, **{k: v for k, v in (form or {}).items() if v is not None}}
    auth = None
    if f["auth"] == "bearer":
        auth = {"type": "bearer", "env": str(f["token_env"] or "").strip()}
    elif f["auth"] == "basic":
        auth = {"type": "basic", "user_env": str(f["user_env"] or "").strip(),
                "password_env": str(f["pass_env"] or "").strip()}
    headers = _pairs(f["headers"])
    response = ({"format": "csv", "encoding": "utf-8-sig", "delimiter": ","} if f["format"] == "csv" else
                {"format": "json_records", "records_path": str(f["records_path"] or "").strip()})
    return {"url": str(f["url"] or "").strip(), "params": _pairs(f["params"]),
            "time_params": {"start": str(f["start_param"] or "").strip(), "end": str(f["end_param"] or "").strip(),
                            "format": f["time_format"]},
            "auth": auth, "headers": headers, "response": response, "timeout_s": f["timeout"],
            "retries": f["retries"], "backoff_s": ingest.API_DEFAULTS["backoff_s"], "settle_seconds": f["settle"]}


def form_from_spec(spec: dict) -> dict:
    """已存的 API 設定 → 畫面欄位（改版時帶入）。"""
    conn = spec.get("connection") or {}
    auth = conn.get("auth") or {}
    tp = conn.get("time_params") or {}
    resp = conn.get("response") or {}
    return {"title": spec.get("title") or "", "url": conn.get("url") or "", "params": _pairs_text(conn.get("params")),
            "start_param": tp.get("start") or "start", "end_param": tp.get("end") or "end",
            "time_format": tp.get("format") or "iso_utc", "auth": auth.get("type") or "none",
            "token_env": auth.get("env") or "", "user_env": auth.get("user_env") or "",
            "pass_env": auth.get("password_env") or "", "headers": _pairs_text(conn.get("headers")),
            "format": resp.get("format") or "json_records", "records_path": resp.get("records_path") or "",
            "timeout": conn.get("timeout_s"), "retries": conn.get("retries"), "settle": conn.get("settle_seconds")}


def draft_digest(conn: dict, start, end) -> str:
    """試抓時的設定與時段摘要：保存時要和試抓時相同（改了設定或時段要重新試抓，免得照沒看過的欄位保存）。"""
    return hashlib.sha256(json.dumps([conn, str(start or ""), str(end or "")], sort_keys=True, ensure_ascii=False,
                                     default=str).encode()).hexdigest()


def env_status(conn: dict, environ=None) -> str:
    """這個網頁程式讀不讀得到設定裡的環境變數（只說已設定／未設定，不顯示值）。"""
    env = os.environ if environ is None else environ
    names = ingest.env_names(conn)
    if not names:
        return "這份設定沒有用到金鑰。"
    return "這個網頁程式：" + "、".join(f"{n}（{'已設定' if env.get(n) else '未設定'}）" for n in names) + \
        "。自動監控是另一個程式，要在執行它的帳號另外設定。"


def api_specs(data_dir) -> list[dict]:
    try:
        return [s for s in ingest.SourceCatalog(data_dir).specs() if s.get("kind") == "api"]
    except (ingest.SourceError, OSError, ValueError):
        return []


def spec_options(data_dir) -> list[dict]:
    return [{"label": f"{s['title']}（第 {s['revision']} 版；{s['connection']['url']}）", "value": s["id"]}
            for s in api_specs(data_dir)]


def _field(label, component, help_text=None):
    return html.Div([html.Label(label, htmlFor=component.id), component,
                     html.Small(help_text, className="pg-help") if help_text else None], className="dm-field")


def _input(id_, value=None, **kw):
    return dcc.Input(id=id_, value=value, debounce=False, **kw)


def layout():
    """「從 API 取得」區塊（放在資料管理 ① 的檔案上傳旁；用「資料從哪裡來」切換）。"""
    d = DEFAULT_FORM
    return html.Div([
        dcc.Store(id="dm-api-loaded"),
        wb.notice("從 API 取得資料（第一版）", SPEC_NOTE, "info"),
        html.P(API_VALUE_KIND_NOTE, className="pg-help"),
        _field("沿用已存的 API 設定（選了會帶入下方欄位；保存時存成新版本）",
               dcc.Dropdown(id="dm-api-existing", options=[], placeholder="新的 API 設定請留空"), REUSE_NOTE),
        html.Div([
            _field("資料來源名稱", _input("dm-api-title", d["title"], type="text", placeholder="例如：A 線 PI API")),
            _field("網址（不含 ? 之後的參數）", _input("dm-api-url", d["url"], type="text",
                                                   placeholder="https://pims.example/api/history"),
                   "網址不能帶帳號密碼，也不能帶查詢字串。"),
            _field("開始時間的參數名", _input("dm-api-start-param", d["start_param"], type="text")),
            _field("結束時間的參數名", _input("dm-api-end-param", d["end_param"], type="text")),
            _field("時間格式", dcc.Dropdown(id="dm-api-time-format", value=d["time_format"], clearable=False,
                                         options=[{"label": "ISO UTC（2026-10-08T01:00:00Z）", "value": "iso_utc"},
                                                  {"label": "epoch 秒（1970 年起算的秒數）", "value": "epoch_s"}])),
            _field("認證方式", dcc.Dropdown(id="dm-api-auth", value=d["auth"], clearable=False,
                                         options=[{"label": "Bearer 金鑰", "value": "bearer"},
                                                  {"label": "Basic 帳號密碼", "value": "basic"},
                                                  {"label": "不需要認證（或用下方 header）", "value": "none"}])),
            _field("Bearer 金鑰的環境變數名稱", _input("dm-api-token-env", d["token_env"], type="text",
                                                    placeholder="例如 PIMS_API_TOKEN")),
            _field("Basic 帳號的環境變數名稱", _input("dm-api-user-env", d["user_env"], type="text")),
            _field("Basic 密碼的環境變數名稱", _input("dm-api-pass-env", d["pass_env"], type="text")),
            _field("回傳格式", dcc.Dropdown(id="dm-api-format", value=d["format"], clearable=False,
                                         options=[{"label": "JSON 記錄清單", "value": "json_records"},
                                                  {"label": "CSV（UTF-8、逗號）", "value": "csv"}])),
            _field("JSON 記錄所在位置（records_path）", _input("dm-api-records-path", d["records_path"], type="text"),
                   "例如 data.items；回傳本身就是清單時留空。"),
            _field("逾時秒數（網頁；自動監控一律 30 秒）", _input("dm-api-timeout", d["timeout"], type="number", min=1,
                                                         max=300)),
            _field("網頁抓取的重試次數（自動監控不重試）", _input("dm-api-retries", d["retries"], type="number", min=0,
                                                       max=5, step=1)),
            _field("不抓最近幾秒（資料還沒到齊）", _input("dm-api-settle", d["settle"], type="number", min=0)),
        ], className="dm-grid"),
        _field("其他參數", dcc.Textarea(id="dm-api-params", value=d["params"], placeholder="tag_group=L1",
                                     style={"width": "100%", "height": "60px"}), PARAMS_NOTE),
        _field("其他 header（選填；值只能引用環境變數）",
               dcc.Textarea(id="dm-api-headers", value=d["headers"], placeholder="X-Api-Key=env:PIMS_API_KEY",
                            style={"width": "100%", "height": "48px"})),
        html.P(SECRET_NOTE, className="pg-help"),
        html.Div(id="dm-api-env"),
        html.Div([
            _field("抓取開始（含時差）", _input("dm-api-from", None, type="text",
                                             placeholder="2026-09-01T00:00:00+08:00")),
            _field("抓取結束（含時差）", _input("dm-api-to", None, type="text", placeholder="2026-09-30T23:59:00+08:00")),
            _field("設定人／抓取人（必填）", _input("dm-api-by", None, type="text")),
            _field("理由（必填，會留紀錄）", _input("dm-api-reason", None, type="text",
                                              placeholder="例如：依 IT 提供的 API 文件 v1")),
        ], className="dm-grid"),
        html.P("試抓只要開始之後的第一段（最多 24 小時），不重試、不存任何東西；看到欄位後，到下方「確認資料的意義」填時間欄、"
               "參數、單位等，再按「存 API 設定並抓成資料版本」（會依時段分段抓完整段，與手動匯入同一套檢查）。",
               className="pg-help"),
        wb.button("試抓並讀取欄位", "dm-api-test", primary=True),
        dcc.Loading(html.Div(id="dm-api-test-message", role="status")),
    ], id="dm-api-box", style={"display": "none"})


def _form(values) -> dict:
    return dict(zip(_FIELDS, values))


def specs_view(data_dir) -> html.Div:
    """「資料來源設定」清單：每份設定的最新版本、種類、網址或資料夾、環境變數讀不讀得到（不顯示值）、綁了哪些資料流與
    它們的大小和最近一次收資料結果（每條資料流最近 20 次的明細在產線頁的資料來源卡）。"""
    try:
        cat = ingest.SourceCatalog(data_dir)
        specs = cat.specs()
    except (ingest.SourceError, OSError, ValueError) as exc:
        return wb.notice("資料來源設定讀不到", str(exc), "warning")
    if not specs:
        return html.P("還沒有資料來源設定。檔案來源在產線頁的資料來源卡綁定；API 來源在上方「① 加入另一份資料 → 從 API 取得」"
                      "建立。", className="pg-help")
    try:
        bindings = cat.current_bindings()
    except (ingest.SourceError, OSError, ValueError):  # 只是附加資訊
        bindings = []
    items = []
    for s in specs:
        conn = s.get("connection") or {}
        where = conn.get("url") if s["kind"] == "api" else f"{conn.get('folder')}\\{conn.get('pattern')}"
        lines = [html.Strong(f"{s['title']}（{'API' if s['kind'] == 'api' else '檔案'}，第 {s['revision']} 版）"),
                 html.Div(f"{where}｜{s.get('created_by')} 於 {wb.shown_time(s.get('created_at'))}：{s.get('reason')}",
                          className="pg-help")]
        if s["kind"] == "api":
            lines.append(html.Div(env_status(conn), className="pg-help"))
        for b in bindings:
            if (b.get("spec") or {}).get("id") != s["id"]:
                continue
            try:
                info = cat.stream_info(b["stream_id"])
                runs = cat.runs(b["stream_id"], limit=1)
            except (ingest.SourceError, OSError, ValueError) as exc:
                lines.append(html.Div(f"・{b['line'].get('display_name') or b['line'].get('id')}：資料流讀不到（{exc}）",
                                      className="pg-help"))
                continue
            last = runs[0] if runs else None
            what = ("還沒有收過" if last is None else
                    f"上次 {wb.shown_time(last.get('at'))} " + ("成功" if last.get("ok") else
                                                              f"失敗：{(last.get('error') or {}).get('message')}"))
            lines.append(html.Div(f"・{b['line'].get('display_name') or b['line'].get('id')}（設定第 {b['spec']['revision']} 版）："
                                  f"資料流已收 {int(info['rows']):,} 筆、{info['bytes'] / 1024 / 1024:.1f} MB；{what}",
                                  className="pg-help"))
        items.append(html.Li(lines, style={"marginBottom": "6px"}))
    return html.Ul(items)


def register(app, *, data_dir) -> None:
    """「從 API 取得」的 callbacks（切換來源種類、帶入已存設定、試抓、存設定並抓成資料版本）與資料來源清單。"""
    try:
        from frontend.data_workspace import declaration_fields, preview_extras, prefill_unconfirmed, save_message, snapshot_choices
    except ImportError:  # script 直跑
        from data_workspace import declaration_fields, preview_extras, prefill_unconfirmed, save_message, snapshot_choices  # type: ignore[no-redef]

    states = [State(f"dm-api-{k.replace('_', '-')}", "value") for k in _FIELDS]

    @app.callback(Output("dm-file-box", "style"), Output("dm-api-box", "style"), Output("dm-save", "style"),
                  Output("dm-api-save", "style"), Output("dm-value-kind-box", "style"), Output("dm-folder-box", "style"),
                  Output("dm-folder-save", "style"), Input("dm-source-kind", "value"))
    def choose_kind(kind):
        """D1：「從 API 取得」時收起「這份資料怎麼取值」那一段（API 這一版不記取值方式，主代理擇定 Q1）。
        D2：資料夾匯入時顯示資料夾那一段與合併保存鈕（新輸出接在最後，既有 5 個的位置不動）；取值方式那一段要顯示：資料夾匯入照上傳記取值方式。"""
        shown, hidden = {}, {"display": "none"}
        if kind == "api":
            return hidden, shown, hidden, shown, hidden, hidden, hidden
        if kind == "folder":
            return hidden, hidden, hidden, hidden, shown, shown, shown
        return shown, hidden, shown, hidden, shown, hidden, hidden

    @app.callback(Output("dm-api-existing", "options"), Output("dm-sources-list", "children"),
                  Input("screen", "data"), Input("dm-refresh", "data"), Input("registry-refresh", "data"))
    def lists(screen, _refresh, _registry):
        if screen != "data":
            return no_update, no_update
        return spec_options(data_dir), specs_view(data_dir)

    @app.callback([Output(f"dm-api-{k.replace('_', '-')}", "value") for k in _FIELDS] + [Output("dm-api-loaded", "data")],
                  Input("dm-api-existing", "value"), prevent_initial_call=True)
    def load_existing(spec_id):
        if not spec_id:
            return [no_update] * len(_FIELDS) + [None]
        try:
            spec = ingest.SourceCatalog(data_dir).spec(spec_id)
        except ingest.SourceError:
            return [no_update] * len(_FIELDS) + [None]
        form = form_from_spec(spec)
        return [form[k] for k in _FIELDS] + [{"id": spec["id"], "revision": spec["revision"]}]

    @app.callback(Output("dm-api-env", "children"), *[Input(f"dm-api-{k}", "value") for k in (
        "auth", "token-env", "user-env", "pass-env", "headers", "params")])
    def show_env(auth, token, user, password, headers, params):
        conn = connection_from_form({"auth": auth, "token_env": token, "user_env": user, "pass_env": password,
                                     "headers": headers, "params": params})
        try:
            checked = ingest.check_api_connection({**conn, "url": "https://x.invalid/api",
                                                   "time_params": {"start": "s", "end": "e", "format": "iso_utc"}})
        except ingest.SourceError:
            return ""
        return html.Small(env_status(checked), className="pg-help")

    @app.callback(Output("dm-parsed", "data", allow_duplicate=True), Output("dm-preview", "children", allow_duplicate=True),
                  Output("dm-parse-message", "children", allow_duplicate=True), Output("dm-api-test-message", "children"),
                  Input("dm-api-test", "n_clicks"), *states, State("dm-api-from", "value"), State("dm-api-to", "value"),
                  prevent_initial_call=True,
                  running=wb.busy_controls("api_test") + [(Output("dm-api-test", "disabled"), True, False)])
    def test(n, *values):
        if not n:
            return (no_update,) * 4
        form = _form(values[:len(_FIELDS)])
        start, end = values[len(_FIELDS):]
        conn = connection_from_form(form)
        out = ingest.SourceCatalog(data_dir).test_spec({"kind": "api", "title": form.get("title") or "試抓",
                                                        "connection": conn}, start=start, end=end)
        if not out["ok"]:
            err = out["error"] or {}
            return None, "", "", wb.notice("試抓沒有成功", err.get("message") or "", "warning")
        frame = out["frame"]
        if frame is None:
            return None, "", "", wb.notice("試抓完成：沒有資料", f"{out['message']} 請求：{out['url']}", "unknown")
        frame.attrs["source_rows"] = list(range(1, len(frame) + 1))  # 這裡的「列」＝回傳的第幾筆
        edges, raw_range = preview_extras(frame, 0)
        columns = list(frame.columns)
        parsed = dict(api=True, digest=draft_digest(conn, start, end), columns=columns, numeric=[], edges=edges,
                      raw_range=raw_range, upload_id=None, parse=None)
        preview = dash_table.DataTable(data=frame.head(8).fillna("").astype(str).to_dict("records"),
                                       columns=[dict(name=c, id=c) for c in columns], style_table={"overflowX": "auto"},
                                       style_cell={"textAlign": "left", "padding": "8px", "fontSize": "13px"})
        msg = wb.notice("試抓完成", f"{out['message']}（只抓了開始之後的第一段，最多 24 小時）請求：{out['url']}。請到下方"
                                 "「確認資料的意義」填寫欄位，再按「存 API 設定並抓成資料版本」。")
        return parsed, preview, msg, msg

    @app.callback(Output("dm-range-confirm-box", "style", allow_duplicate=True),
                  Output("dm-range-confirm", "value", allow_duplicate=True),
                  Input("dm-api-test", "n_clicks"), Input("dm-api-from", "value"), Input("dm-api-to", "value"),
                  Input("dm-api-existing", "value"), Input("dm-source-kind", "value"), Input("dm-parsed", "data"),
                  *[Input(f"dm-api-{k.replace('_', '-')}", "value") for k in _FIELDS], prevent_initial_call=True)
    def range_reset(*_changed):
        """畫面流程定稿 G2 V10（比照精靈的 ``_wiz_api_range_reset``）：重新試抓、改時段、改設定、換資料來源種類，或重新讀取、重新列出之後，
        之前的量測極限提醒與勾選都不算數——收起勾選框並清勾，下一次保存若仍疑似越界會重新提醒（P0-11 Q5）。"""
        return {"display": "none"}, []

    mapping_states = [State(i, p) for i, p in [
        ("dm-title", "value"), ("dm-time", "value"), ("dm-timezone", "value"), ("dm-cadence", "value"),
        ("dm-machine-col", "value"), ("dm-machine-fixed", "value"), ("dm-product-col", "value"),
        ("dm-product-fixed", "value"), ("dm-mode-col", "value"), ("dm-mode-fixed", "value"), ("dm-campaign-col", "value"),
        ("dm-y-col", "value"), ("dm-features", "value"), ("dm-units", "data"), ("dm-range-confirm", "value")]]

    @app.callback(Output("dm-save-message", "children", allow_duplicate=True),
                  Output("dm-snapshot", "value", allow_duplicate=True), Output("dm-refresh", "data", allow_duplicate=True),
                  Output("dm-snapshot", "options", allow_duplicate=True),
                  Output("dm-range-confirm-box", "style", allow_duplicate=True),
                  Output("dm-range-confirm", "value", allow_duplicate=True),
                  Output("dm-api-loaded", "data", allow_duplicate=True),
                  Input("dm-api-save", "n_clicks"), State("dm-parsed", "data"), State("dm-api-loaded", "data"), *states,
                  State("dm-api-from", "value"), State("dm-api-to", "value"), State("dm-api-by", "value"),
                  State("dm-api-reason", "value"), *mapping_states,
                  State("dm-prefill", "data"), State("dm-prefill-confirm", "value"),
                  prevent_initial_call=True,
                  running=wb.busy_controls("api_pull") + [(Output("dm-import-fields", "disabled"), True, False)])
    def save(n, parsed, loaded, *values):
        if not n:
            return (no_update,) * 7
        form = _form(values[:len(_FIELDS)])
        start, end, by, reason = values[len(_FIELDS):len(_FIELDS) + 4]
        tail = len(_FIELDS) + 4 + len(mapping_states)
        mapping_values = values[len(_FIELDS) + 4:tail]
        prefill, prefill_confirm = (list(values[tail:]) + [None, None])[:2]  # G4：直接呼叫（測試）沒傳＝沒有帶入
        blocked = prefill_unconfirmed(prefill, prefill_confirm, "存 API 設定並抓成資料版本")
        if blocked:  # 畫面流程定稿 G4 §6 B5-3：與「保存資料版本」同一個關卡（存的是同一份畫面上的欄位設定）
            return (wb.notice("尚未保存", blocked, "warning"), no_update, no_update, no_update, no_update, no_update, no_update)
        out = save_and_pull(data_dir, form, start=start, end=end, by=by, reason=reason, parsed=parsed, loaded=loaded,
                            mapping_values=mapping_values, declaration_fields=declaration_fields)
        if out["kind"] == "range":
            return (wb.notice("尚未保存：量測極限可能填成了規格界限", out["text"], "warning"), no_update, no_update, no_update,
                    {}, no_update, out.get("loaded", no_update))
        if out["kind"] == "error":
            return (wb.notice(out["title"], out["text"], "warning"), no_update, no_update, no_update, no_update, no_update,
                    out.get("loaded", no_update))
        rec = out["snapshot"]
        msg = html.Div([wb.notice("已從 API 抓成資料版本", out["text"]), save_message(rec),
                        wb.next_buttons("save", ref=rec["id"], snapshot=rec["id"])])
        return (msg, rec["id"], uuid4().hex, snapshot_choices(DataWorkspace(data_dir).snapshots()), {"display": "none"}, [],
                out["loaded"])


def save_and_pull(data_dir, form: dict, *, start, end, by, reason, parsed, loaded, mapping_values,
                  declaration_fields) -> dict:
    """「存 API 設定並抓成資料版本」（純函式，callback 只是薄殼）。回 {kind: ok|range|error, title, text, snapshot,
    loaded}。設定沒變就沿用原版本（不為了同一份設定一直加版本）；改既有設定要對得上畫面上帶入的版本。
    2026-10 D1（W1 §5.5）：選了化驗值欄位（y_col，多選）就不存並說明（API 這一版不收化驗值；[] 與 None 照舊放行）；
    mapping 不再放 y_column（清單放進去會讓 normalize_frame 的角色集合出現不可雜湊的值），也不放取值方式（主代理擇定 Q1）。"""
    (title, time, zone, cadence, machine_col, machine, product_col, product, mode_col, mode, campaign_col, y_col,
     features, unit_rows, range_confirm) = mapping_values
    conn = connection_from_form(form)
    if not parsed or not parsed.get("api") or parsed.get("digest") != draft_digest(conn, start, end):
        return {"kind": "error", "title": "尚未保存", "text": "API 設定或抓取時段在試抓之後改過了，請先重新「試抓並讀取欄位」再保存。"}
    if y_col:
        return {"kind": "error", "title": "尚未保存", "text": API_LAB_REFUSED}
    by, reason = str(by or "").strip(), str(reason or "").strip()
    if not by or not reason:
        return {"kind": "error", "title": "尚未保存", "text": "請填設定人／抓取人與理由（會留紀錄）。"}
    mapping = dict(timestamp=time, timezone=zone, sample_seconds=cadence, machine_column=machine_col, machine=machine,
                   product_column=product_col, product=product, mode_column=mode_col, mode=mode,
                   campaign_column=campaign_col, features=features,
                   units={r["source"]: str(r.get("unit") or "").strip() for r in unit_rows or []},
                   **declaration_fields(unit_rows))
    mapping = {k: v for k, v in mapping.items() if v not in (None, "")}
    cat = ingest.SourceCatalog(data_dir)
    spec_title = str(form.get("title") or "").strip() or str(title or "").strip()
    draft = {"kind": "api", "title": spec_title, "connection": conn, "mapping": mapping}
    try:
        spec = None
        if loaded and loaded.get("id"):
            old = cat.spec(loaded["id"])
            same = (int(old["revision"]) == int(loaded["revision"]) and old["title"] == spec_title[:100]
                    and old["connection"] == ingest.check_api_connection(conn)
                    and old["mapping"] == ingest.check_mapping(mapping))
            spec = old if same else cat.save_spec({**draft, "id": loaded["id"]}, by=by, reason=reason,
                                                  expected_revision=loaded["revision"])
        else:
            spec = cat.save_spec(draft, by=by, reason=reason)
    except ingest.SourceError as exc:
        return {"kind": "error", "title": "API 設定沒有保存", "text": str(exc)}
    now_loaded = {"id": spec["id"], "revision": spec["revision"]}
    try:
        rec = cat.pull_history(spec["id"], start, end, title=str(title or "").strip() or spec["title"], by=by,
                               range_confirmed="confirmed" in (range_confirm or []), revision=spec["revision"])
    except RangeConfirmationRequired as exc:
        return {"kind": "range", "text": str(exc), "loaded": now_loaded}
    except ingest.SourceError as exc:
        return {"kind": "error", "title": f"API 設定已存（第 {spec['revision']} 版），但這次沒有抓成資料版本", "text": str(exc),
                "loaded": now_loaded}
    machines = rec["summary"].get("machines") or []
    return {"kind": "ok", "snapshot": rec, "loaded": now_loaded,
            "text": f"API 設定「{spec['title']}」第 {spec['revision']} 版；抓了 {rec['summary']['rows']:,} 筆"
                    f"（{len(machines)} 個機台）存成資料版本「{rec['title']}」。之後可以用它建第一個基準，建好的產線可在"
                    "產線頁綁這個 API 讓自動監控收新資料。"}


def pull_for_wizard(data_dir, spec_id, start, end, *, title, by, range_confirmed, revision=None,
                    range_columns=None) -> dict:
    """精靈第①關「從 API 抓一段歷史資料」（純函式）：抓完先存成資料版本，回 {ok, text, dataset, range, warn, revision,
    columns}。warn＝沒宣告的文字當成無效值的醒目說明（使用者裁決 Q-M3；沒有 → ''）。revision＝這次用的設定版本（沒指定＝
    最新）：量測極限的提醒針對哪一版設定，確認後就抓那一版（提醒與確認之間別人改了設定，不會把確認套到沒看過的新版）。
    columns＝提醒點名的參數（排序）；確認時傳回 range_columns，疑似越界的參數變了就重新提醒（P1-M7 收尾）。"""
    from health_index.deploy import workspace_datasets as wsd
    try:
        from frontend import data_workspace as dw
    except ImportError:  # script 直跑
        import data_workspace as dw  # type: ignore[no-redef]
    if not spec_id:
        return {"ok": False, "text": "請先選擇 API 資料來源設定。"}
    cat = ingest.SourceCatalog(data_dir)
    try:
        revision = int(cat.spec(spec_id, revision)["revision"])
        rec = cat.pull_history(spec_id, start, end, title=title, by=by, range_confirmed=range_confirmed,
                               revision=revision, range_columns=range_columns)
    except RangeConfirmationRequired as exc:
        return {"ok": False, "range": True, "text": str(exc), "revision": revision,
                "columns": sorted(getattr(exc, "columns", []) or [])}
    except ingest.SourceError as exc:
        return {"ok": False, "text": str(exc)}
    machines = rec["summary"].get("machines") or []
    more = f"這份資料有 {len(machines)} 個機台，下拉選單可以改選其他機台。" if len(machines) > 1 else ""
    return {"ok": True, "dataset": wsd.dataset_name(rec["id"], 1),
            "warn": dw.undeclared_text_note(rec["summary"], rec["mapping"].get("timezone")),
            "text": f"已抓 {rec['summary']['rows']:,} 筆存成資料版本「{rec['title']}」，下方已改選這份資料。{more}"}

