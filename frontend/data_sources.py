"""資料來源卡（監控設計 §9.5；P1-4 檔案部分，批次 5）：產線頁與建模精靈第⑤關共用。

收資料與評分**分兩行**顯示，不能只寫「抓取成功」：
> 收資料：A 線匯出檔（設定第 2 版）｜機台 L1｜已收到 10/08 09:59｜上次 10:05 成功，新增 5 筆
> 評分：未進行——這條線還沒有現役模型，自動監控只收資料、不評分、不開待辦。

用資料管理資料版本建模的線（``ws-`` 資料集）可以在這裡綁檔案資料來源：沿用那份資料版本的欄位對應（時間欄、單位、
時區、無效值代碼），只填資料夾與檔名規則；預設從建模資料的最後一筆之後開始收（使用者裁決 Q-M2）。改綁時說明哪種
修改沿用同一條資料流、哪種從目前水位之後接續；來源被整個換掉時可「從某個時間之後重新開始收」（有稽核）。
P1-M7：資料版本是從 API 抓的 → 綁同一份 API 設定（最新版本）；之後在資料管理把 API 設定改版，回到這裡「改用最新版本」。
本檔是呈現殼：設定與收資料的規則全在 ``health_index.deploy.ingest``（已測）。
"""
from __future__ import annotations

import datetime as _dt

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from health_index.deploy import ingest, monitor, policy, storage
from health_index.deploy.assets import AssetStore, RegistryUnreadable

_RED, _AMBER, _GRAY, _BLUE = "#b42332", "#946200", "#637080", "#2457a7"
D7_NOTE = ("改綁時：只改「等檔案寫完的秒數」，沿用同一條資料流（已收的資料與評分進度不變）；改資料夾或檔名規則，會開一條新的"
           "資料流，從目前已收到的時間之後接續（不重收、不重評已收過的時段）。")
API_D7_NOTE = ("改用新版本時：只改逾時、重試、等資料到齊的秒數或金鑰的環境變數名稱，沿用同一條資料流（已收的資料與評分進度不變）；"
               "改網址、參數或欄位對應，會開一條新的資料流，從目前已收到的時間之後接續（不重收、不重評已收過的時段）。")
# TF-3 (a)：第一次綁定前的後果（紅框兩步；綁了不能解除，G1 §1.3 的危險動作）。依據：monitor 綁了來源的線只評收進來的新資料
# （_stream_line）、產線頁完整趨勢改讀即時評分（STREAM_VIEW_DAYS）、ingest 沒有解除綁定的功能。綁定前畫面上的資料：建模精靈的線
# 是建模資料、資料管理套用的線是檢查報告的資料版本；之前已評、已開的待辦不受影響（固定資料回播、依檢查報告開的待辦照舊）。
BIND_WARNING = ("綁定之後：(1) 這條線的產線頁「完整趨勢與逐段證據」改成只顯示收進來的新資料，看不到綁定前畫面上那份資料"
                "（建模或檢查用的資料）的歷史；(2) 自動監控之後只評收進來的新資料，那份資料裡還沒評過的部分不會補評；"
                "(3) 綁了就不能解除，畫面上沒有「解除綁定」。要看歷史、要補評，請在綁定之前做完。")
REBASE_NOTE = ("從某個時間之後重新開始收：開一條新的資料流、從這個時間之後重新收（舊資料流保留不改，會留紀錄）。用在來源檔被整個"
               "換掉、系統因「看起來像換成另一份資料」停住這條線時。")


def _time(value):
    from frontend import workbench as wb
    return wb.shown_time(value) or "（尚無資料）"


def card_data(data_dir, registry_path, models_dir, process_id: str) -> dict:
    """單一產線資料來源卡的資料（唯讀）：{process, ref, status（ingest.source_status）, monitor（監控的線狀態）,
    model（現役）, latest_model, defaults（可綁定時的預設值，ws- 線才有）, error}。讀不到只寫原因、不拋。"""
    out: dict = {"process_id": process_id, "process": None, "ref": None, "status": None, "monitor": None,
                 "model": None, "latest_model": None, "defaults": None, "error": None, "data_dir": str(data_dir)}
    try:
        store = AssetStore(str(registry_path))
        proc = store.get_process(process_id)
        out["process"], out["ref"] = proc, policy.line_ref(proc)
        out["model"] = store.current_model(process_id)
        models = [m for m in store.list_models(process_id) if not m.get("deleted")]
        out["latest_model"] = max(models, key=lambda m: m["version"]) if models else None
    except (KeyError, ValueError, OSError, RegistryUnreadable) as exc:
        out["error"] = f"產線登錄讀不到：{exc}"
        return out
    out["status"] = ingest.source_status(data_dir, out["ref"])
    if out["ref"] and out["ref"].get("created_at"):
        try:
            out["monitor"] = monitor.line_view(data_dir, out["ref"])["line"]
        except Exception:  # noqa: BLE001 —— 監控紀錄只是附加資訊
            out["monitor"] = None
    defaults = ingest.snapshot_defaults(data_dir, out["process"]["dataset"])
    if defaults is not None:
        defaults["contract"] = ingest.contract_for(out["model"] or out["latest_model"], defaults["mapping"])
    out["defaults"] = defaults
    return out


def collect_line(info: dict) -> tuple[str, str]:
    """「收資料」那一行（文字, 顏色）。"""
    st = info.get("status") or {}
    if st.get("error"):
        return f"收資料：讀不到資料來源紀錄（{st['error']}）", _RED
    if not st.get("bound"):
        return "收資料：還沒有綁資料來源——自動監控不會收這條線的新資料。", _GRAY
    b, spec, stream = st["binding"], st.get("spec") or {}, st.get("stream") or {}
    head = (f"收資料：{spec.get('title') or b['spec'].get('title')}（設定第 {b['spec']['revision']} 版）｜機台 {b['machine']}｜"
            f"已收到 {_time(stream.get('watermark'))}")
    runs = st.get("runs") or []
    if not runs:
        return head + "｜自動監控還沒有收過這條線的資料", _GRAY
    last = runs[0]
    if last.get("ok"):
        got = ingest.collect_text(last.get("new_rows") or 0, last.get("pending"))
        return head + f"｜上次 {_time(last.get('at'))} 成功，{got}", _GRAY
    err = last.get("error") or {}
    tail = "（暫時，下一輪會再試）" if err.get("retryable") else ""
    fails = int(stream.get("consecutive_failures") or 0)
    count = f"（已連續 {fails} 次）" if fails > 1 else ""
    return head + f"｜上次 {_time(last.get('at'))} 失敗{count}：{err.get('message')}{tail}", _RED


def scoring_line(info: dict) -> tuple[str, str]:
    """「評分」那一行（文字, 顏色）：沒有現役模型＝未進行（灰）；有現役模型（或資料管理套用的版本）＝自動監控即時評分的
    進度（P1-M6：「自動監控 v3｜已評到 …｜還有 N 段等評分」；契約不符、停機門檻衝突時寫未進行與原因）。"""
    st = info.get("status") or {}
    if not st.get("bound"):
        return "", _GRAY
    body = info.get("monitor") or {}
    scoring = body.get("scoring") or {}
    if info.get("model") is None and not (body.get("mode") == "stream" and scoring.get("state") == "scored"):
        if scoring.get("state") not in ("contract", "stop_gap_conflict"):
            return "評分：未進行——這條線還沒有現役模型，自動監控只收資料、不評分、不開待辦。", _GRAY
    text = scoring.get("text") if body.get("mode") == "stream" else None
    return "評分：" + (text or monitor.NOT_SCORED_YET), (_BLUE if scoring.get("state") == "scored" else _GRAY)


def _input(kind, pid, where, value=None, *, placeholder="", width="260px", type_="text"):
    return dcc.Input(id={"type": kind, "pid": pid, "where": where}, type=type_, value=value, placeholder=placeholder,
                     style={"width": width})


def _runs_view(runs: list) -> html.Details | None:
    if not runs:
        return None
    rows = []
    for r in runs[:20]:
        ok = r.get("ok")
        what = ingest.collect_text(r.get("new_rows") or 0, r.get("pending")) if ok else \
            f"失敗：{(r.get('error') or {}).get('message')}"
        notes = r.get("notices") or []  # 變短、更正、滾動等提醒只在發生那一輪出現：歷程裡也要看得到
        tail = f"（提醒：{notes[0]}" + (f" 等 {len(notes)} 則" if len(notes) > 1 else "") + "）" if notes else ""
        rows.append(html.Li(f"{_time(r.get('at'))}　{what}{tail}",
                            style={"color": _RED if not ok else (_AMBER if notes else _GRAY)}))
    return html.Details([html.Summary(f"最近 {len(rows)} 次收資料"), html.Ul(rows, style={"fontSize": "12px"})])


def source_card(info: dict, *, where: str, result: dict | None = None, actor: str | None = None) -> html.Div:
    """資料來源卡（§9.5）。``result``＝剛按下綁定／重新開始收的結果（同一條線、同一處才顯示）。
    ``actor``＝目前使用者（畫面流程定稿 G1 §1.2）：設定人欄產生時就帶入（理由不帶入）。"""
    from frontend import workbench as wb
    pid = info.get("process_id")
    parts: list = []
    if info.get("error"):
        return html.Div(wb.notice("資料來源讀不到", info["error"], "unknown"))
    text, color = collect_line(info)
    parts.append(html.Div(text, style={"color": color, "fontSize": "13px"}))
    score, scolor = scoring_line(info)
    if score:
        parts.append(html.Div(score, style={"color": scolor, "fontSize": "13px", "fontWeight": 600
                                            if info.get("model") is None else 400}))
    st = info.get("status") or {}
    runs = st.get("runs") or []
    for n in (runs[0].get("notices") or []) if runs else []:
        parts.append(html.Small(n, style={"color": _AMBER, "display": "block"}))
    stream = st.get("stream") or {}
    if stream:
        size = float(stream.get("bytes") or 0) / 1024 / 1024
        pend = (stream.get("pending") or {}).get("files") or []
        parts.append(html.Small(f"資料流：已收 {int(stream.get('rows') or 0):,} 筆、{size:.1f} MB"
                                + (f"；還有 {len(pend)} 個檔等下一輪讀" if pend else ""),
                                style={"color": _GRAY, "display": "block"}))
    view = _runs_view(runs)
    if view is not None:
        parts.append(view)
    if result and result.get("pid") == pid and result.get("where") == where:
        parts.append(wb.notice(result.get("title") or "", result.get("text") or "", "info" if result.get("ok") else "warning"))
    parts.append(_form(info, where, actor))
    return html.Div(parts, className="pg-panel")


def _backlog_text(info: dict) -> str:
    """舊資料流還有幾段沒評到（自動監控的 backlog_windows）；讀不到照實寫（不猜）。"""
    n = (info.get("monitor") or {}).get("backlog_windows")
    if isinstance(n, (int, float)) and not isinstance(n, bool):
        return f"舊資料流還沒評到的 {int(n)} 段不會再評"
    return "舊資料流裡還沒評到的資料不會再評（目前讀不到還有幾段）"


def _rebase_box(info: dict, pid, where, actor=None):
    """「重新開始收」（G1 §1.3 兩步紅框）：開新的資料流，舊資料流還沒評到的不再評。"""
    from frontend import workbench as wb
    return wb.danger_action("從某個時間之後重新開始收…", f"{REBASE_NOTE} 按下後：{_backlog_text(info)}。", [
        html.Div([_input("src-rebase-at", pid, where, placeholder="含時差，例如 2026-10-08T09:00:00+08:00", width="300px"),
                  _input("src-rebase-actor", pid, where, actor or "", placeholder="設定人（必填）", width="140px"),
                  _input("src-rebase-reason", pid, where, placeholder="理由（必填）", width="240px")],
                 className="pg-toolbar"),
        dcc.Store(id={"type": "src-rebase-label", "pid": pid, "where": where}, data={"action": "重新開始收這條線的資料"}),
        wb.danger_button("重新開始收這條線的資料", {"type": "src-rebase", "pid": pid, "where": where}, actor)])


def _bind_row(pid, where, actor, action, *, bound, info=None, note=None):
    """設定人、理由與綁定鈕，一律 G1 §1.3 兩步紅框。沒綁（第一次綁定）＝後果寫 ``BIND_WARNING``（TF-3 (a)：綁了不能解除、
    看不到綁定前那份資料的歷史、還沒評過的不補評）；已綁定（改綁、改用最新版本）＝後果寫舊資料流還沒評到的不再評。``src-bind-label`` 的
    danger 告訴 clientside 跟著姓名改按鈕文字（兩種都是 True）。"""
    from frontend import workbench as wb
    fields = [_input("src-actor", pid, where, actor or "", placeholder="設定人姓名／工號（必填）", width="180px"),
              _input("src-reason", pid, where, placeholder="理由（必填，會留紀錄）", width="300px")]
    label = dcc.Store(id={"type": "src-bind-label", "pid": pid, "where": where}, data={"danger": True, "action": action})
    consequence = (BIND_WARNING if not bound
                   else f"{note} {_backlog_text(info or {})}（只沿用同一條資料流時不受影響）。")
    return wb.danger_action(action + "…", consequence, [
        html.Div(fields, className="pg-toolbar"), label,
        wb.danger_button(action, {"type": "src-bind", "pid": pid, "where": where}, actor)])


def _api_form(info: dict, where: str, api: dict | None, actor=None):
    """API 資料來源的綁定／改用最新版本（P1-M7）。``api``＝資料版本的抓取來源（snapshot_defaults['api']）；已綁 API 時
    以目前綁定的設定為準。"""
    pid = info.get("process_id")
    defaults = info.get("defaults") or {}
    st = info.get("status") or {}
    bound = bool(st.get("bound"))
    if not bound:
        assert api is not None
        env = "、".join(api.get("env") or []) or "（不需要金鑰）"
        return html.Div([
            html.Div("綁定 API 資料來源（自動監控定期向 API 要新資料）", style={"fontWeight": 500, "marginTop": "8px"}),
            html.P(f"這份資料是從 API 設定「{api['title']}」抓的；綁定時用它的最新版本（第 {api['latest']} 版；{api['url']}）與"
                   f"欄位對應，機台 {defaults.get('machine')}。自動監控要讀得到金鑰的環境變數 {env}——自動監控和網頁是不同的程式，"
                   "要在執行自動監控的 Windows 帳號設定，設好後重新啟動。", className="pg-help"),
            html.Div([html.Span("只收這個時間之後：", className="pg-help"),
                      _input("src-start", pid, where, _start_value(defaults.get("start_after")), width="300px",
                             placeholder="含時差，例如 2026-09-30T23:59:00+08:00"),
                      html.Span("（預設＝建模資料的最後一筆，以台灣時間（+08:00）寫；中間沒人看過的資料也會收進來評；"
                                "API 一定要有開始時間）",
                                className="pg-help")], className="pg-toolbar"),
            _bind_row(pid, where, actor, "綁定資料來源", bound=False)])
    b, spec = st["binding"], st.get("spec") or {}
    latest = _latest_revision(info)
    rows = [html.Div("API 資料來源設定", style={"fontWeight": 500, "marginTop": "8px"}),
            html.P(f"目前用設定第 {b['spec']['revision']} 版（{(spec.get('connection') or {}).get('url')}）；最新第 {latest} 版。"
                   "要改網址、參數或金鑰的環境變數名稱，請到資料管理「① 加入另一份資料 → 從 API 取得」選這份設定改版，再回來這裡"
                   "改用新版本。", className="pg-help")]
    if latest > int(b["spec"]["revision"]):
        rows.append(_bind_row(pid, where, actor, f"改用最新版本（第 {latest} 版）", bound=True, info=info,
                              note="改網址、參數或欄位對應會開一條新的資料流："))
    rows += [html.P(API_D7_NOTE, className="pg-help"), _rebase_box(info, pid, where, actor)]
    return html.Div(rows)


def _latest_revision(info: dict) -> int:
    st = info.get("status") or {}
    spec = st.get("spec") or {}
    try:
        return int(ingest.SourceCatalog(info["data_dir"]).spec(spec["id"])["revision"])
    except (ingest.SourceError, KeyError, TypeError, OSError):
        return int(spec.get("revision") or 0)


def _form(info: dict, where: str, actor=None):
    pid = info.get("process_id")
    defaults = info.get("defaults")
    st = info.get("status") or {}
    if st.get("bound") and (st.get("spec") or {}).get("kind") == "api":
        return _api_form(info, where, None, actor)
    if not st.get("bound") and defaults is not None and defaults.get("api"):
        return _api_form(info, where, defaults["api"], actor)
    if defaults is None:
        return html.P("這條線的模型不是用資料管理的資料版本建立的（例如示範資料），系統不知道檔案的欄位對應，所以不能在這裡"
                      "綁檔案資料來源。請先到資料管理匯入一份這條線的資料，再用它建立模型。", className="pg-help")
    bound = bool(st.get("bound"))
    conn = ((st.get("spec") or {}).get("connection") or {}) if bound else {}
    rows = [
        html.Div("綁定檔案資料來源（共用資料夾的匯出檔，或一直長大的檔）" if not bound else "修改資料來源（改綁）",
                 style={"fontWeight": 500, "marginTop": "8px"}),
        html.P(f"沿用資料版本「{defaults.get('title')}」的欄位對應（時間欄、單位、時區、無效值代碼、量測極限）與讀檔方式；"
               f"機台 {defaults.get('machine')}。", className="pg-help"),
        html.Div([_input("src-folder", pid, where, conn.get("folder"), placeholder="資料夾（例如 \\\\plant-share\\exports\\L1）",
                         width="360px"),
                  _input("src-pattern", pid, where, conn.get("pattern") or "*.csv", placeholder="檔名規則（例如 L1_*.csv）",
                         width="160px"),
                  _input("src-settle", pid, where, conn.get("settle_seconds", ingest.DEFAULT_SETTLE_SECONDS),
                         type_="number", width="90px"),
                  html.Span("秒（等檔案寫完）", className="pg-help")], className="pg-toolbar"),
    ]
    if not bound:
        rows.append(html.Div([html.Span("只收這個時間之後：", className="pg-help"),
                              _input("src-start", pid, where, _start_value(defaults.get("start_after")), width="300px",
                                     placeholder="含時差，例如 2026-09-30T23:59:00+08:00"),
                              html.Span("（預設＝建模資料的最後一筆，以台灣時間（+08:00）寫；中間沒人看過的資料也會收進來評）",
                                        className="pg-help")],
                             className="pg-toolbar"))
    rows.append(_bind_row(pid, where, actor, "綁定資料來源" if not bound else "儲存改綁這條線的資料來源", bound=bound,
                          info=info, note="改資料夾或檔名規則會開一條新的資料流："))
    if bound:
        rows.append(html.P(D7_NOTE, className="pg-help"))
        rows.append(_rebase_box(info, pid, where, actor))
    return html.Div(rows)


def _start_value(value):
    """TF-3 (c)：「只收這個時間之後」的預設值改用台灣時間寫（同一個時刻，例如 2026-09-30T23:59:00+08:00）；送出時照舊要有時差
    （``_parse_time``）。沒有時區、讀不懂或空白 → 原樣（不猜）。"""
    import pandas as pd
    if value is None or str(value).strip() == "":
        return value
    try:
        t = pd.Timestamp(value)
    except (TypeError, ValueError):
        return value
    if pd.isna(t) or t.tzinfo is None:
        return value
    return t.tz_convert("Asia/Taipei").isoformat()


def _parse_time(text):
    import pandas as pd
    if text is None or not str(text).strip():
        return None
    t = pd.Timestamp(str(text).strip())
    if t.tzinfo is None:
        raise ValueError("時間要寫時差（例如 +08:00），系統不猜時區。")
    return t.isoformat()


def bind_action(data_dir, registry_path, models_dir, process_id: str, form: dict, *, storage_ctx=None) -> dict:
    """「綁定資料來源」／「儲存改綁」（純函式，callback 只是薄殼）。回傳 {ok, title, text, binding}。

    沒綁：建立這條線的檔案資料來源設定（沿用資料版本的欄位對應）並綁定。已綁：設定改版（帶畫面上看到的版本，別人剛
    改過就拒絕）再改綁（同一條資料流或從水位接續，依 D-7）。資料不見或損壞時不寫（P0-3）。"""
    info = card_data(data_dir, registry_path, models_dir, process_id)
    if info.get("error"):
        return {"ok": False, "title": "沒有綁定", "text": info["error"]}
    defaults = info.get("defaults")
    if defaults is None:
        return {"ok": False, "title": "沒有綁定", "text": "這條線的模型不是用資料管理的資料版本建立的，不能在這裡綁檔案資料來源。"}
    actor, reason = str(form.get("actor") or "").strip(), str(form.get("reason") or "").strip()
    if not actor or not reason:
        return {"ok": False, "title": "沒有綁定", "text": "請填設定人與理由（會留紀錄）。"}
    st = info["status"] or {}
    if (st.get("bound") and (st.get("spec") or {}).get("kind") == "api") or (not st.get("bound") and defaults.get("api")):
        return _bind_api(data_dir, registry_path, process_id, info, form, actor, reason, storage_ctx)
    try:
        if storage_ctx is not None:
            storage.require_writable(storage_ctx, "commit_binding", process_id=process_id)
        cat = ingest.SourceCatalog(data_dir)
        conn = {"folder": form.get("folder"), "pattern": form.get("pattern"), "parse": defaults["parse"],
                "settle_seconds": form.get("settle") if form.get("settle") not in (None, "") else
                ingest.DEFAULT_SETTLE_SECONDS}
        name = (info["process"] or {}).get("display_name") or process_id
        if st.get("bound"):
            old = st["spec"]
            spec = cat.save_spec({"id": old["id"], "kind": "file", "title": old["title"], "connection": conn,
                                  "mapping": defaults["mapping"]}, by=actor, reason=reason,
                                 expected_revision=old["revision"])
            b = cat.bind_line(registry_path, process_id, spec["id"], machine=defaults["machine"], start_after=None,
                              contract=defaults["contract"], by=actor, reason=reason,
                              expected_revision=st["binding"]["revision"], spec_revision=spec["revision"])
            how = ("沿用同一條資料流（已收的資料與進度不變）" if b["stream_id"] == st["binding"]["stream_id"] else
                   f"開了一條新的資料流，從 {_time(b.get('continues_from_ts'))} 之後接續")
            return {"ok": True, "title": "已改綁", "text": f"資料來源設定改成第 {spec['revision']} 版；{how}。自動監控下一輪"
                                                        "開始照新設定收資料。", "binding": b}
        spec = cat.save_spec({"kind": "file", "title": f"{name} 匯出檔", "connection": conn,
                              "mapping": defaults["mapping"]}, by=actor, reason=reason)
        b = cat.bind_line(registry_path, process_id, spec["id"], machine=defaults["machine"],
                          start_after=_parse_time(form.get("start")), contract=defaults["contract"], by=actor,
                          reason=reason)
    except (ingest.SourceError, storage.StorageBlocked, ValueError, KeyError, OSError) as exc:
        return {"ok": False, "title": "沒有綁定", "text": str(exc)}
    return _bound_message(info, b)


def _bound_message(info: dict, b: dict) -> dict:
    after = _time(b.get("start_after")) if b.get("start_after") else "（不限）"
    # P1-M7：批次 6 起有現役模型的線會用它評收進來的新資料（原本寫「在下一個版本提供」已不正確，Rule 12）
    tail = ("自動監控下一輪開始收；這條線還沒有現役模型，所以只收資料、不評分、不開待辦。" if info.get("model") is None
            else "自動監控下一輪開始收，並用現役模型評這些新資料。")
    return {"ok": True, "title": "已綁定資料來源", "text": f"只收 {after} 之後的資料。{tail}", "binding": b}


def _bind_api(data_dir, registry_path, process_id: str, info: dict, form: dict, actor: str, reason: str,
              storage_ctx) -> dict:
    """API 資料來源（P1-M7）：沒綁 → 綁抓這份資料時的 API 設定（最新版本）；已綁 → 改用最新版本（D-7：只改傳輸或金鑰的
    環境變數名稱沿用同一條資料流；改網址、參數、欄位對應從目前水位之後接續）。"""
    st = info["status"] or {}
    defaults = info.get("defaults") or {}
    try:
        if storage_ctx is not None:
            storage.require_writable(storage_ctx, "commit_binding", process_id=process_id)
        cat = ingest.SourceCatalog(data_dir)
        if st.get("bound"):
            old = st["binding"]
            latest = cat.spec(old["spec"]["id"])
            if int(latest["revision"]) == int(old["spec"]["revision"]):
                return {"ok": False, "title": "沒有改綁", "text": "目前已經是這份 API 設定的最新版本；要改設定請先到資料管理改版。"}
            contract = defaults.get("contract") or old["contract"]
            b = cat.bind_line(registry_path, process_id, latest["id"], machine=old["machine"], start_after=None,
                              contract=contract, by=actor, reason=reason, expected_revision=old["revision"],
                              spec_revision=latest["revision"])
            how = ("沿用同一條資料流（已收的資料與進度不變）" if b["stream_id"] == old["stream_id"] else
                   f"開了一條新的資料流，從 {_time(b.get('continues_from_ts'))} 之後接續")
            return {"ok": True, "title": "已改綁", "text": f"改用 API 設定第 {latest['revision']} 版；{how}。自動監控下一輪開始照"
                                                        "新設定收資料。", "binding": b}
        api = defaults["api"]
        b = cat.bind_line(registry_path, process_id, api["spec_id"], machine=defaults["machine"],
                          start_after=_parse_time(form.get("start")), contract=defaults["contract"], by=actor,
                          reason=reason, spec_revision=api["latest"])
    except (ingest.SourceError, storage.StorageBlocked, ValueError, KeyError, OSError) as exc:
        return {"ok": False, "title": "沒有綁定", "text": str(exc)}
    return _bound_message(info, b)


def rebase_action(data_dir, registry_path, process_id: str, form: dict, *, storage_ctx=None) -> dict:
    """「重新開始收」（純函式）：新資料流、從指定時間之後重收，舊資料流保留；必填時間、設定人、理由。"""
    actor, reason = str(form.get("actor") or "").strip(), str(form.get("reason") or "").strip()
    if not actor or not reason:
        return {"ok": False, "title": "沒有重新開始收", "text": "請填設定人與理由（會留紀錄）。"}
    try:
        at = _parse_time(form.get("at"))
        if at is None:
            return {"ok": False, "title": "沒有重新開始收", "text": "請填要從哪個時間之後重新開始收（含時差）。"}
        if storage_ctx is not None:
            storage.require_writable(storage_ctx, "commit_binding", process_id=process_id)
        b = ingest.SourceCatalog(data_dir).rebase(registry_path, process_id, start_after=at, by=actor, reason=reason)
    except (ingest.SourceError, storage.StorageBlocked, ValueError, KeyError, OSError) as exc:
        return {"ok": False, "title": "沒有重新開始收", "text": str(exc)}
    return {"ok": True, "title": "已重新開始收",
            "text": f"開了一條新的資料流，從 {_time(b['start_after'])} 之後重新收；舊資料流保留不改。", "binding": b}


def _value(values, ids, t):
    for v, i in zip(values or [], ids or []):
        if i.get("pid") == t["pid"] and i.get("where") == t["where"]:
            return v
    return None


def _busy(op):
    from frontend import workbench as wb
    return wb.busy_controls(op)


def register(app, *, data_dir, registry_path, models_dir, storage_ctx) -> None:
    """綁定、重新開始收的 callbacks；結果存進 ``src-result``，產線頁與第⑤關依它顯示回饋（換線、換處不殘留）。"""

    @app.callback(Output("src-result", "data"), Output("registry-refresh", "data", allow_duplicate=True),
                  Input({"type": "src-bind", "pid": ALL, "where": ALL}, "n_clicks"),
                  Input({"type": "src-rebase", "pid": ALL, "where": ALL}, "n_clicks"),
                  State({"type": "src-folder", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-pattern", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-settle", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-start", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-actor", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-reason", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-rebase-at", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-rebase-actor", "pid": ALL, "where": ALL}, "value"),
                  State({"type": "src-rebase-reason", "pid": ALL, "where": ALL}, "value"),
                  prevent_initial_call=True, running=_busy("source_bind"))
    def _source_action(_b, _r, folders, patterns, settles, starts, actors, reasons, at, ractors, rreasons):
        t = ctx.triggered_id
        if not isinstance(t, dict) or not ctx.triggered[0].get("value"):
            return no_update, no_update  # 重新掛載的按鈕不是新的點擊
        ids = {k: [x["id"] for x in ctx.states_list[i]] for i, k in enumerate(
            ("folder", "pattern", "settle", "start", "actor", "reason", "at", "ractor", "rreason"))}
        vals = dict(zip(ids, (folders, patterns, settles, starts, actors, reasons, at, ractors, rreasons)))

        def get(k):
            return _value(vals[k], ids[k], t)
        if t["type"] == "src-bind":
            out = bind_action(data_dir, registry_path, models_dir, t["pid"],
                              {"folder": get("folder"), "pattern": get("pattern"), "settle": get("settle"),
                               "start": get("start"), "actor": get("actor"), "reason": get("reason")},
                              storage_ctx=storage_ctx())
        else:
            out = rebase_action(data_dir, registry_path, t["pid"],
                                {"at": get("at"), "actor": get("ractor"), "reason": get("rreason")},
                                storage_ctx=storage_ctx())
        ts = _dt.datetime.now().timestamp()
        out = {k: v for k, v in out.items() if k != "binding"}
        return {**out, "pid": t["pid"], "where": t["where"], "ts": ts}, (ts if out.get("ok") else no_update)
