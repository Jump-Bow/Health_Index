"""#4 多產線健康總覽（北極星）：一屏看全部產線健康 → 點某線就地展開三部分
（線上即時記錄／告警歷史紀錄／模型建立詳細資訊），告警歷史下鑽到偏移的 X 參數或 Y 量測。

方案 B（使用者定調）：一條產線＝一個既有監控點(process/dataset)，per-line 健康沿用
``demo.assets_overview`` 已算好的三態燈（零資料層改動）；「線上即時記錄」用
``demo.score_timeline`` 離線逐窗充當 demo 即時視圖。真逐 machine_id rollup 留作後續 backlog
（machine_id 計分語意待使用者拍板）。本檔為**呈現殼**——計分邏輯全在已單元測試的
``health_index.deploy.demo``／``deploy.events``；UI 不含演算法（NOT VERIFIED-visual）。
"""

from __future__ import annotations

import hashlib
import json
import os

import plotly.graph_objects as go
from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from health_index.deploy import demo
from health_index.deploy.activation import ACTIVATE_UNVERIFIED as _ACTIVATE_UNVERIFIED
from health_index.deploy.activation import UNVERIFIED_ACK_TEXT as _UNVERIFIED_ACK_TEXT
from health_index.deploy.activation import UNVERIFIED_TAG as _UNVERIFIED_TAG

_OK, _BAD, _CONF, _ACCENT = "#23734d", "#b42332", "#1565c0", "#2457a7"
_STATUS = {"healthy": ("● 未觸發告警", _OK), "alarm": ("● 需要確認", _BAD), "placeholder": ("○ 待建模", "#b26a00"),
           "data_unavailable": ("○ 資料源不可得", "#888"), "unknown": ("○ 未知", "#888"),
           "stale": ("○ 過期（自動監控未更新）", "#888")}  # P1-M6（C2）：即時線的監控停了，不顯示最後一次的綠燈
_UNAVAIL = {"placeholder": "尚未建立監控模型", "data_unavailable": "資料源不可得，無法評分"}


# ---------- 純函數（資料層，已測；callback 只是薄殼）----------
def fleet_overview(registry_path: str, models_dir: str, incidents_path: str, *, window: int = 60, workspace_dir=None,
                   only: str | None = None) -> dict:
    """逐產線健康總覽（方案 B：沿用 assets_overview 的三態燈，零新計分）。only＝只評這一條線（L1 產線頁的延後摘要）。"""
    return demo.assets_overview(registry_path, models_dir, incidents_path=incidents_path, window=window,
                                workspace_dir=workspace_dir, only=only)


def _version_text(asset: dict) -> str | None:
    """延後摘要上的版本（L1 §2.2；精靈預覽時要看得出上方是「現役 v3」）：有現役模型寫「現役 vN」，套用版本寫它的標示。"""
    if asset.get("version") is not None:
        # 啟用為現役（效能未驗證）的線，首頁的版本標示是「模型 vN · 效能未驗證」：同一個常數接在後面（不手寫）
        unverified = str(asset.get("version_label") or "").endswith(_UNVERIFIED_TAG)
        return f"現役 v{asset['version']}" + (_UNVERIFIED_TAG if unverified else "")
    return asset.get("version_label")


def _deferred_realtime(asset: dict) -> dict:
    """延後摘要的資料（L1 §2.2）：全部取自首頁同一份 asset，不呼叫 score_timeline／live_realtime（完整時間線在下方證據區
    算一次）。C1 的「換線回來觀察中」也照帶。"""
    return {"deferred": True, "live": bool(asset.get("stream")), "current_status": asset.get("status"),
            "current_health": asset.get("health"), "pending": bool(asset.get("pending", False)),
            "evidence_time": asset.get("evidence_time"), "version_label": _version_text(asset),
            "stale_reason": asset.get("unavailable_reason"), "reentry_watch": asset.get("reentry_watch"),
            "reentry_watch_error": asset.get("reentry_watch_error"), "data_outage": asset.get("data_outage")}


def line_detail_data(registry_path: str, models_dir: str, incidents_path: str, process_id: str, *,
                     window: int = 60, max_windows: int = 60, overview: dict | None = None, workspace_dir=None,
                     with_timeline: bool = True) -> dict:
    """單一產線三部分資料（全部綁該 process_id）：realtime／alarms／model_info。

    realtime＝score_timeline 逐窗健康（無現役模型→誠實標 unavailable，不杜撰）；
    alarms＝該線告警歷史（含 top_cause 下鑽肇因）；model_info＝版本/驗收/稽核。

    畫面流程定稿 L1（§2.2）：正式畫面（合併後的產線頁）一律 ``with_timeline=False``（延後模式）——不呼叫
    ``score_timeline``、``live_realtime``，摘要欄位全部取自這條線的 asset（``assets_overview(only=pid)``，只評這一條）；
    完整時間線在下方證據區（``demo_app._run``）只算一次。套用線另給 asset、這條線的待辦與模型紀錄（上方畫告警列）。
    預設 True＝相容路徑（既有呼叫與 P1-6 T-R14；列入待清理）。
    """
    deferred = not with_timeline
    only = process_id if deferred else None
    if workspace_dir is not None:
        from health_index.deploy.replay_workspace import ReplayWorkspace
        workspace = ReplayWorkspace(workspace_dir)
        try:
            if workspace.head(registry_path, process_id):
                out = dict(workspace_view=workspace.current(registry_path, process_id), process_id=process_id,
                           source=_source_info(workspace_dir, registry_path, models_dir, process_id))
                # P1-M6（D2b）：套用的線綁了即時來源 → 另顯示用工作區模型即時評分的結果（與首頁同一份分數）
                ov = overview or fleet_overview(registry_path, models_dir, incidents_path, window=window,
                                                workspace_dir=workspace_dir, only=only)
                asset = next((a for a in ov["assets"] if a["process_id"] == process_id), None)
                if deferred:  # L1：套用線也有延後摘要與告警列（P1-8：主因、偏高或偏低）
                    history = demo.model_history(registry_path, process_id, incidents_path=incidents_path)
                    out.update(deferred=True, asset=asset, alarms=history["incidents"], model_info=history,
                               realtime=_deferred_realtime(asset) if asset is not None else
                               {"unavailable": "（找不到此產線）"},
                               exempt=_exempt_info(workspace_dir, history.get("process"),
                                                   _applied_columns(out["workspace_view"])))
                    return out
                if asset is not None and asset.get("stream"):
                    from health_index.deploy.assets import AssetStore
                    out["realtime"] = live_realtime(workspace_dir, AssetStore(registry_path).get_process(process_id),
                                                    asset, registry_path=registry_path)
                return out
        except (OSError, ValueError, KeyError) as exc:
            return dict(workspace_error=str(exc), process_id=process_id)
    ov = overview or fleet_overview(registry_path, models_dir, incidents_path, window=window, workspace_dir=workspace_dir,
                                    only=only)
    asset = next((a for a in ov["assets"] if a["process_id"] == process_id), None)
    if asset is not None and asset["status"] == "data_unavailable" and asset.get("workspace_error"):
        return dict(workspace_error=asset["workspace_error"], process_id=process_id,  # 不退回舊模型評分（P0-3）
                    policy_error=bool(asset.get("policy_error")), faults_error=bool(asset.get("faults_error")))
    history = demo.model_history(registry_path, process_id, incidents_path=incidents_path)
    if workspace_dir is not None:  # 驗收快照摘要依目前判斷規則（最少時段數、計法）顯示；讀不到就用建模當時的
        from health_index.deploy import activation, policy
        try:
            state = policy.read(workspace_dir)
            history["criteria"] = activation.criteria_from_values(state["values"])
            history["policy_state"] = state  # 3b：設定差異提示（模型快照 vs 目前設定，依作用範圍寫）
        except policy.PolicyUnreadable:
            pass
    alarms = history["incidents"]
    if deferred and asset is not None and (asset.get("stream") or (asset["status"] in ("healthy", "alarm")
                                                                    and asset["bundle_path"])):
        realtime = _deferred_realtime(asset)  # L1：延後摘要（完整時間線在下方證據區）
    elif asset is not None and asset.get("stream") and workspace_dir is not None:
        # P1-M6（§9.2、C1）：即時線讀自動監控已存的分數（與首頁、異常證據同一份），不回播建模資料
        realtime = live_realtime(workspace_dir, history.get("process"), asset, registry_path=registry_path)
    elif asset is not None and asset["status"] in ("healthy", "alarm") and asset["bundle_path"]:
        # 2026-10 P0-9：用模型自己的窗長（window=None→bundle.window），與首頁、異常證據同一套定義；
        # 傳入的 window 只當沒有 bundle.window 的舊模型退路（交給 fleet_overview）。
        # P1-0：停機門檻用這條線的值（首頁 asset 已用 policy.effective 取好），不再拿 overview 的全系統值。
        gap, src = asset.get("stop_gap_minutes"), asset.get("stop_gap_source")
        if gap is None:  # 呼叫端自己組的 overview（舊呼叫）：依這條線的登錄紀錄重新取，不猜成全系統值
            from health_index.deploy import policy
            eff = policy.resolve(workspace_dir, "stop_gap_minutes", policy.line_ref(history.get("process")))
            gap, src = eff["value"], eff["source"]
        # P1-6（A2）：換線回來判定的證據等級用這個模型紀錄的驗收紀錄與啟用方式（查不到＝None＝未驗證，保守）
        rec = next((m for m in history.get("models") or [] if m.get("id") == asset.get("current_model_id")), None) or {}
        from health_index.deploy import policy as _policy, validity_context
        tl = demo.score_timeline(asset["bundle_path"], asset["dataset"], window=None, max_windows=max_windows,
                                 stop_gap_minutes=gap, stop_gap_source=src, line_name=asset.get("display_name"),
                                 acceptance=rec.get("acceptance"), activation_mode=rec.get("activation_mode"),
                                 # A8（b1）：這條線的「不檢查卡值」例外（與自動監控同一份設定）
                                 validity=validity_context.context(workspace_dir,
                                                                   _policy.line_ref(history.get("process"))))
        realtime = {"points": tl["points"], "n_alarms": tl["n_alarms"], "window": tl["window"],
                    "has_y_mapping": tl["has_y_mapping"], "product": tl["product"],
                    "n_quality_alarms": tl.get("n_quality_alarms", 0),
                    "current_health": asset["health"], "current_status": asset["status"],
                    "pending": asset.get("pending", False), "evidence_time": asset.get("evidence_time")}
        for key in ("n_excluded_windows", "n_excluded_by_reason", "n_short_gaps", "unconfirmed_segments", "model_grades",
                    "thin_training_grades", "warnings", "stop_gap_minutes", "stop_gap_source", "persistence_k",
                    "reentries", "reentry_unavailable", "reentry_evidence", "subsampled"):
            if key in tl:
                realtime[key] = tl[key]
    else:
        reason = ("（找不到此產線）" if asset is None else
                  asset.get("unavailable_reason") or _pending_text(asset)
                  or _UNAVAIL.get(asset["status"], "（無現役模型）"))
        realtime = {"unavailable": reason}
        if asset is not None and asset.get("stop_gap_conflict"):  # P1-0：一鍵到這條線的停機門檻設定處
            realtime["stop_gap_fix"] = process_id
    # P1-6 A3：「換線回來的那一段」的待辦欄要寫自動監控上次何時執行（首頁同一份 monitor.status；沒有工作區＝None）
    return {"asset": asset, "realtime": realtime, "alarms": alarms, "model_info": history, "monitor": ov.get("monitor"),
            "source": _source_info(workspace_dir, registry_path, models_dir, process_id),
            "exempt": _exempt_info(workspace_dir, history.get("process"), _model_columns(models_dir, history))}


def _model_columns(models_dir, history: dict) -> list | None:
    """A8（b1）例外表單的儀表選項：這條線現役模型的資料欄（登錄模型的資料欄＝x_columns），依模型順序。新紀錄讀登錄的
    x_columns；舊紀錄讀模型檔（不重放指紋）；沒有現役模型 → []；讀不到 → None（畫面寫讀不到，不拿資料集的全部參數頂替）。"""
    proc = history.get("process") or {}
    cur = next((m for m in history.get("models") or [] if m.get("id") == proc.get("current_model_id")), None)
    if cur is None:
        return []
    if cur.get("x_columns") is not None:
        return [str(c) for c in cur["x_columns"]]
    from health_index.deploy.bundle import load
    try:
        return [str(c) for c in load(os.path.join(models_dir, cur["path"]), verify=False).x_columns]
    except Exception:  # noqa: BLE001 —— 只影響下拉選項
        return None


def _applied_columns(view: dict) -> list | None:
    """套用的線：檢查報告用的模型參數經報告宣告的欄位對應（feature_map）後的資料欄，依模型順序；讀不到 → None。"""
    try:
        report, binding = view["report"], view["binding"]
        role = (binding.get("evidence") or {}).get("role") or "reference"
        fmap = (report.get("declaration") or {}).get("feature_map") or {}
        return [str(fmap.get(c, c)) for c in report["artifacts"][role]["x_columns"]]
    except (KeyError, TypeError, AttributeError):
        return None


def _exempt_info(workspace_dir, process: dict | None, columns) -> dict | None:
    """A8（b1）產線頁「不檢查卡值的例外」小節的資料：這條線的全部例外紀錄（新的在上）、可標的儀表、宣告檔讀不到的原因。
    沒有工作區（舊呼叫、單元測試）或找不到線 → None（不畫這一節）。"""
    if workspace_dir is None or not process:
        return None
    from health_index.deploy import instrument_faults, policy
    line = policy.line_ref(process)
    info = {"pid": process.get("id"), "columns": columns, "records": [], "error": None}
    try:
        info["records"] = instrument_faults.for_line(instrument_faults.read(workspace_dir), line)
    except instrument_faults.FaultsUnreadable as exc:
        info["error"] = str(exc)
    return info


def line_bundle(registry_path, models_dir, workspace_dir, process_id) -> dict | None:
    """產線頁下方完整趨勢要用的 bundle（L1；原 ``demo_app._open_model`` 的本體）：套用線 →
    ``{process_id, offline_binding}``（使用版本無法判斷也走這條，由證據區明講）；有現役模型 →
    ``{bundle_path, dataset, process_id, display_name, model_id}``；沒有現役模型或登錄讀不到 → None（證據區寫
    「這條線還沒有現役模型」）。"""
    if not process_id:
        return None
    from health_index.deploy.assets import AssetStore
    if workspace_dir is not None:
        from health_index.deploy.replay_workspace import ReplayWorkspace
        try:
            if ReplayWorkspace(workspace_dir).head(registry_path, process_id):
                return {"process_id": process_id, "offline_binding": True}
        except ValueError:  # 使用版本無法判斷：一律走「已綁定」路徑明講，不退回舊模型
            return {"process_id": process_id, "offline_binding": True}
    store = AssetStore(registry_path)
    try:
        cur = store.current_model(process_id)
        if cur is None:
            return None
        p = store.get_process(process_id)
    except (KeyError, ValueError, OSError):
        return None
    return {"bundle_path": os.path.join(models_dir, cur["path"]), "dataset": cur["dataset"], "process_id": process_id,
            "display_name": p["display_name"], "model_id": cur["id"]}


# 自動監控這條線的紀錄裡，算進簽名的欄位（L1 §2.5；驗證者第 1 輪）：只留「真的變了畫面才會不同」的內容——模式、評分設定
# （epoch）、燈號、評到哪、資料到哪、段數、還有幾段等評分、提醒、停機門檻、套用版本。每一輪都會改寫的執行時間與編號
# （updated_at、last.at、last.run_id、last.ingest_run_id）、本輪收資料統計（source）、本輪待辦計數（incidents、report）、
# 延後說明（deferred.at）不算：否則排程一開，沒有新資料摘要也每輪重畫。新待辦由簽名的 incidents 一節反映。
_MONITOR_SIG_KEYS = ("mode", "epoch_id", "epoch", "light", "scoring", "scored_until_ts", "data_until_ts", "newest_data_ts",
                     "n_windows", "backlog_windows", "interrupted_alarms", "notices", "stop_gap", "workspace",
                     "quality")  # A7：儀表問題紀錄變了產線頁才重畫


def _monitor_signature(rec: dict, interval) -> dict:
    """簽名用的自動監控線紀錄：固定欄位＋本輪成敗（ok／stage）＋資料來源收到哪裡（watermark／newest_data_ts：只收資料、
    還沒有現役模型的線，收了新資料只有這兩個會變；沒有新資料的一輪不變。只在本輪成功時算：失敗輪可能沒讀到（None）、
    退避略過輪從游標讀到，兩者交替不能每次都重畫，那段期間也不會有新資料）＋首頁同一個燈號判斷（``monitor.stream_asset``，
    含「過期」：自動監控停擺時燈號轉灰色，摘要要跟著重畫；它只在停擺或評分出錯時帶時間或訊息，平常是固定內容）。"""
    from health_index.deploy import monitor
    last = rec.get("last") or {}
    source = rec.get("source") or {}
    return {**{k: rec.get(k) for k in _MONITOR_SIG_KEYS},
            "last": {"ok": last.get("ok"), "stage": last.get("stage")},
            "source": ({"watermark": source.get("watermark"), "newest_data_ts": source.get("newest_data_ts")}
                       if last.get("ok") else None),
            "light_now": monitor.stream_asset(rec, interval=interval)}


def line_signature(registry_path, incidents_path, workspace_dir, models_dir, process_id) -> str:
    """產線頁每 60 秒刷新用的簽名（L1 §2.5）：只讀、不評分。這條線的登錄紀錄（含現役模型）與模型清單、工作區使用版本、
    這條線的待辦（編號、狀態、嚴重度、最後看到的時間）、判斷規則的版本、自動監控這條線的狀態（收了新資料、燈號改變或
    停擺才會變；每一輪的執行時間不算，見 ``_monitor_signature``）。讀不到的部分記下錯誤字串（照樣算簽名；之後讀得到就會變）。"""
    from health_index.deploy import monitor, policy
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.events import IncidentStore
    parts: dict = {}

    def grab(name, fn):
        try:
            parts[name] = fn()
        except Exception as exc:  # noqa: BLE001 —— 簽名只決定要不要重畫，讀不到也照樣算
            parts[name] = f"讀不到：{type(exc).__name__}: {exc}"
    store = AssetStore(registry_path)
    grab("process", lambda: store.get_process(process_id))
    grab("models", lambda: [[m.get("id"), m.get("version"), m.get("pending_activation"), m.get("deleted"),
                             m.get("activated_at")] for m in store.list_models(process_id, include_deleted=True)])
    grab("incidents", lambda: [[i.get("id"), i.get("status"), i.get("severity"), i.get("last_seen_ts"),
                                i.get("status_rev")] for i in IncidentStore(incidents_path).list(product=process_id)])
    if workspace_dir is not None:
        from health_index.deploy.replay_workspace import ReplayWorkspace
        grab("workspace", lambda: (ReplayWorkspace(workspace_dir).head(registry_path, process_id) or {}).get("binding_id"))
        grab("policy", lambda: policy.read(workspace_dir).get("version"))

        def _faults():  # A8（b1）：別人在另一個分頁標或解除例外時，這一頁的例外表也要跟著重畫
            from health_index.deploy import instrument_faults
            return instrument_faults.for_line(instrument_faults.read(workspace_dir),
                                              policy.line_ref(store.get_process(process_id)))
        grab("faults", _faults)

        def _monitor_line():
            ref = policy.line_ref(store.get_process(process_id))
            if not ref or not ref.get("created_at"):
                return None
            st = monitor.status(models_dir, workspace_dir)
            rec = (st.get("lines") or {}).get(monitor.line_key(ref))
            return None if rec is None else _monitor_signature(rec, st.get("interval_minutes"))
        grab("monitor", _monitor_line)
    text = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def next_attention_line(assets: list, current: str | None) -> dict | None:
    """「下一條需要確認的產線」（L1 §2.5）：照首頁同一個排序（``workbench.line_priority``），從目前這條之後找下一條
    「需要確認」（紅燈）或「待確認」（最後一段單次超標）的線；後面沒有就從頭找（繞回），目前這條不算；都沒有 → None。"""
    from frontend import workbench as wb
    ordered = sorted(assets, key=wb.line_priority)
    pids = [a["process_id"] for a in ordered]
    start = pids.index(current) + 1 if current in pids else 0
    for a in ordered[start:] + ordered[:start]:
        if a["process_id"] != current and (a.get("status") == "alarm"
                                           or (a.get("status") == "healthy" and a.get("pending"))):
            return a
    return None


def _next_line_view(overview: dict, current: str | None):
    a = next_attention_line(overview.get("assets") or [], current)
    if a is None:
        return None
    state = "需要確認" if a.get("status") == "alarm" else "待確認"
    return html.Button(f"下一條需要確認的產線：{a['display_name']}（{state}）→",
                       id={"type": "fleet-next", "pid": a["process_id"]}, n_clicks=0, className="pg-button")


def live_realtime(workspace_dir, process: dict | None, asset: dict, *, registry_path=None) -> dict:
    """即時線（綁了資料來源、用自動監控評分）的「歷史健康趨勢」資料（P1-M6，§9.2）：``monitor.line_view`` 的已存分數
    （最近 30 天的資料時間）、每段的模型版本與停機門檻、換模型／改門檻的標註點。燈號與首頁同一個來源（asset）。
    P1-6 B：另帶換線回來的判定（``registry_path``＝讀驗收紀錄定證據等級；None＝一律未驗證）。"""
    from health_index.deploy import monitor, policy
    ref = policy.line_ref(process)
    view = (monitor.line_view(workspace_dir, ref, points=True, registry_path=registry_path).get("stream")
            if ref and ref.get("created_at") else None)
    if not view or not view["points"]:
        return {"unavailable": asset.get("unavailable_reason") or "自動監控還沒有評過這條線收進來的新資料。", "live": True}
    pts = [p for p in view["points"] if p.get("status") != "not_applicable"]
    skipped = len(view["points"]) - len(pts)
    out = {"points": pts, "n_alarms": sum(1 for p in pts if p.get("persisted_alarm")), "window": view.get("window"),
           "warnings": [f"另有 {skipped} 段跨換線／停機或屬於模型不適用的產品、非穩態，未評分"] if skipped else [],
           "has_y_mapping": False, "product": None, "n_quality_alarms": 0, "current_health": asset.get("health"),
           "current_status": asset.get("status"), "pending": asset.get("pending", False),
           "evidence_time": asset.get("evidence_time"), "stale_reason": asset.get("unavailable_reason"),
           "live": True, "marks": view.get("marks") or [], "days": view.get("days"),
           "n_excluded_windows": len(view["points"]) - len(pts), "stop_gap_minutes": view.get("stop_gap_minutes"),
           "stop_gap_source": view.get("stop_gap_source"), "persistence_k": view.get("persistence_k")}
    for k in ("reentries", "reentry_evidence", "reentry_unavailable", "reentry_unknown", "reentry_truncated",
              "reentry_error"):
        if k in view:
            out[k] = view[k]
    return out


def _source_info(workspace_dir, registry_path, models_dir, process_id):
    """資料來源卡的資料（P1-M5，監控設計 §9.5）；沒有工作區（舊呼叫、單元測試）→ None（不顯示這一節）。"""
    if workspace_dir is None:
        return None
    from frontend import data_sources
    return data_sources.card_data(workspace_dir, registry_path, models_dir, process_id)


def _source_section(detail, result=None, actor=None):
    if not detail.get("source"):
        return None
    from frontend import data_sources
    return _section("資料來源", data_sources.source_card(detail["source"], where="fleet", result=result, actor=actor))


def realtime_figure(rt: dict) -> go.Figure:
    """線上即時健康記錄圖：逐窗健康折線，marker 依告警結果上色（``workbench.point_colors``，與異常證據同一套）。
    P1-6（A2）：hover 寫換線回來判定的短標籤（不再寫真值 region）；回歸段起點畫實線並標註（取代該處的段落虛線），
    回歸期淡灰底（``workbench.reentry_marks``，只靠 point 自己的欄位）。"""
    from frontend import workbench as wb
    fig = go.Figure()
    pts = rt.get("points", [])
    xs = list(range(1, len(pts) + 1))
    ys = [p.get("health_index") for p in pts]
    colors = wb.point_colors(pts)
    # P1-M6（§9.2）：即時線每段標示是哪個模型版本、哪個停機門檻評的
    custom = [[f"換線回來：{p['reentry_zh']}" if p.get("reentry_zh") else "", p.get("spe_mean"), p.get("ts") or "",
               f"{p['model_label']}｜停機門檻 {float(p['stop_gap_minutes']):g} 分鐘"
               if p.get("model_label") and p.get("stop_gap_minutes") is not None else ""] for p in pts]
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="lines+markers", name="健康指標",
        line={"color": "#999"}, marker={"color": colors, "size": 8}, customdata=custom,
        hovertemplate="窗 %{x}<br>健康度 %{y:.3f}<br>SPE %{customdata[1]}　%{customdata[0]}"
                      "<br>%{customdata[2]}<br>%{customdata[3]}<extra></extra>"))
    starts = set(wb.reentry_marks(fig, pts, x_of=lambda i: i + 0.5, x_end_of=lambda i: i + 1.5))
    for i in range(1, len(pts)):  # 2026-10 P0-8：換產品／停機處畫虛線斷開（只加形狀，不動 trace 與下鑽 index）
        if i in starts:  # P1-6（A2）：回歸段起點已畫實線＋標註，同一個 x 不疊兩條
            continue
        a, b = pts[i - 1].get("segment"), pts[i].get("segment")
        if (a is not None and b is not None and a != b) or (rt.get("live") and pts[i].get("new_segment")):
            fig.add_vline(x=i + 0.5, line_dash="dot", line_color="#94a3b8")
    for mark in rt.get("marks") or []:  # P1-M6（§9.2）：換模型、改停機門檻的那一點畫垂直線並標註
        at = next((j for j, p in enumerate(pts) if p.get("start") == mark.get("start") and p.get("ts") == mark.get("ts")),
                  None)
        if at is not None:  # 第 at 點（從 0 數）畫在 x＝at+1：標在它和前一點之間
            fig.add_vline(x=at + 0.5, line_dash="dash", line_color=_ACCENT)
            fig.add_annotation(x=at + 0.5, y=1.02, text=mark.get("text"), showarrow=False, font={"size": 11},
                               xanchor="left")
    fig.update_layout(margin={"l": 40, "r": 12, "t": 28, "b": 30}, height=240,
                      yaxis={"title": "健康指標 (1=健康)", "range": [0, 1.05]},
                      xaxis={"title": "時間窗（近＝右）"}, showlegend=False,
                      title={"text": "歷史資料健康趨勢", "font": {"size": 14}})
    return fig


def _pending_text(a: dict) -> str | None:
    """沒有現役、只有待啟用版本的線（2026-10 第三步 3c）：寫「尚未啟用」而不是「尚未建立」，並附第一個原因。"""
    pv = a.get("pending_version") if a.get("status") == "placeholder" else None
    if not pv:
        return None
    from frontend import workbench as wb
    why = ("；" + wb.pending_reason(pv) if pv.get("first_reason") else
           "；" + wb.UNVERIFIED_PENDING_TEXT if pv.get("allowed") and pv.get("unverified") else  # P1-M4b
           "；符合啟用條件，可到監控設定啟用" if pv.get("allowed") else "")
    return f"尚未啟用現役模型（另有待啟用 v{pv['version']}{why}）"


# ---------- 呈現（layout-builds 驗證，視覺 NOT VERIFIED）----------
def _dataset_title(name) -> str:
    """資料源顯示標題（P1-7：自家資料不印內部名稱 ws-…）。"""
    from frontend import workbench as wb
    return wb.dataset_title(name)


def _line_card(a: dict, selected: bool) -> html.Div:
    txt, col = _STATUS.get(a["status"], _STATUS["unknown"])
    pv = a.get("pending_version") if a["status"] == "placeholder" else None
    if pv:  # 3c：建模被擋後不再顯示「待建模」（使用者會以為建模失敗而一再重建）
        txt = f"○ 待啟用（v{pv['version']}）"
    conflict = a["status"] == "data_unavailable" and a.get("stop_gap_conflict")
    if conflict:  # P1-0 收尾：停機門檻不大於取樣間隔不是資料源問題，不能把人引去查資料來源
        from frontend import workbench as wb
        txt = f"○ {wb.STOP_GAP_STATUS}"
    hp = (f"健康度 {_hi3(a['health'])}　{a.get('version_label') or 'v' + str(a['version'])}" if a["health"] is not None
          else (_pending_text(a) or "尚未建立監控模型") if a["status"] == "placeholder"
          else "（停機門檻需設定，無法評分）" if conflict
          else "（自動監控沒有更新，狀態未知）" if a["status"] == "stale" else "（資料源不可得）")
    ai = a.get("active_incidents", 0)
    border = _ACCENT if selected else (_BAD if a["status"] == "alarm" else "#e3e8ef")
    return html.Div([
        html.Div(a["display_name"], style={"fontWeight": 500}),
        html.Div(f"區域 {a['area'] or '未分區'}　·　資料源 {_dataset_title(a['dataset'])}",
                 style={"color": "#94a3b8", "fontSize": "11px"}),
        html.Div(txt, style={"color": col, "fontSize": "14px", "margin": "4px 0"}),
        html.Div(hp, style={"color": "#51607a", "fontSize": "12px"}),
        html.Div(f"未結事件 {ai}" if ai else ("待辦數讀不到" if ai is None else ""),  # G3：讀不到不當成 0
                 style={"color": _BAD if ai else "#946200", "fontSize": "12px"}),
        html.Div("待確認：最後一段單次超標" if a.get("pending") else "", style={"color": "#946200", "fontSize": "12px"}),
        html.Div(a.get("unavailable_reason") or "", style={"color": "#946200", "fontSize": "12px"}),
        html.Button("查看此產線 →", id={"type": "fleet-open", "pid": a["process_id"]}, n_clicks=0,
                    style={"marginTop": "6px", "padding": "4px 10px", "fontSize": "12px", "borderRadius": "7px",
                           "border": f"1px solid {_ACCENT}", "cursor": "pointer",
                           "background": _ACCENT if selected else "#fff", "color": "#fff" if selected else _ACCENT}),
    ], style={"display": "inline-block", "width": "230px", "marginRight": "10px", "marginBottom": "10px",
              "verticalAlign": "top", "border": f"1px solid {border}", "borderWidth": "2px" if selected else "1px",
              "borderRadius": "12px", "padding": "14px 16px", "background": "#fff"})


def line_cards(overview: dict, selected_pid: str | None = None) -> list:
    """逐產線卡片（總覽格）+ 全廠健康 banner。無產線→引導文案。"""
    assets = overview["assets"]
    pcol = {"alarm": _BAD, "healthy": _OK, "empty": "#637080", "data_unavailable": "#637080"}[overview["plant_status"]]
    ptxt = {"alarm": "有產線需確認", "healthy": "已監控產線未觸發告警", "empty": "尚無監控中產線",
            "data_unavailable": "部分產線資料無法判斷，請檢查資料來源"}[overview["plant_status"]]
    if overview["plant_status"] == "data_unavailable":  # P1-0 收尾：停機門檻衝突要講它自己的原因
        unavailable = [a for a in assets if a["status"] == "data_unavailable"]
        n_gap = sum(1 for a in unavailable if a.get("stop_gap_conflict"))
        if n_gap and n_gap == len(unavailable):
            ptxt = f"部分產線無法判斷：{n_gap} 條停機門檻需設定（停機門檻不大於取樣間隔）"
        elif n_gap:
            ptxt = f"部分產線資料無法判斷，請檢查資料來源；其中 {n_gap} 條是停機門檻需設定"
    banner = html.Div(f"全廠：{ptxt}　·　{overview['n_monitored']} 監控中／{overview['n_alarm']} 告警／"
                      f"{overview['n_placeholder']} 待建模／待啟用",
                      className="pg-flash" if overview["plant_status"] == "alarm" else "",
                      style={"borderLeft": f"4px solid {pcol}", "background": "#f6f7f9", "padding": "10px 14px",
                             "color": pcol, "fontWeight": 500, "marginBottom": "12px"})
    if not assets:
        from frontend import workbench as wb
        if wb.storage_blocked(overview):  # 資料不見或損壞：不顯示新增引導（P0-3），頁首說明原因
            return [banner]
        return [banner, html.Div("尚無產線。到「總覽」新建製程/監控模型後即出現在此。",
                                 style={"color": "#51607a", "background": "#f6f7f9", "padding": "14px",
                                        "borderRadius": "10px"})]
    from frontend import workbench as wb
    ordered = sorted(assets, key=wb.line_priority)  # 畫面流程定稿 G3（§4.1）：與首頁同一個排序鍵（原本照資料順序）
    return [banner, html.Div([_line_card(a, a["process_id"] == selected_pid) for a in ordered])]


def _hi3(value) -> str:
    """健康度一律取 3 位小數（P0 收尾）；與 workbench.hi3 同一寫法。"""
    from frontend import workbench as wb
    return wb.hi3(value)


def _section(title: str, body) -> html.Div:
    return html.Div([html.Div(title, style={"fontWeight": 500, "margin": "12px 0 6px", "fontSize": "15px"}), body],
                    style={"borderTop": "1px solid #eef0f4", "paddingTop": "8px"})


def _realtime_view(rt: dict, *, fwer_on=None, fpr_high=None, incidents=None, monitor_status=None,
                   line=None) -> html.Div:
    """歷史健康趨勢一節。P1-6（A2）：在口徑說明之後放「換線回來的那一段」（與異常證據共用 ``workbench.reentry_block``）；
    新參數都是有預設值的關鍵字參數（既有呼叫只傳 rt）。P1-6 A3：incidents（這條線的待辦）、monitor_status
    （``monitor.status``）與 line（線身分）都給時，表格多「待辦」欄。"""
    if rt.get("deferred"):  # L1：延後摘要（不畫圖、不放換線回來判定；完整趨勢在下方證據區）
        return _deferred_view(rt)
    if "unavailable" in rt:
        fix = None
        if rt.get("stop_gap_fix"):  # P1-0：停機門檻不大於取樣間隔 → 一鍵到這條線的設定處
            from frontend import workbench as wb
            fix = wb.stop_gap_button(rt["stop_gap_fix"], "detail")
        return html.Div([f"（歷史記錄無法判讀：{rt['unavailable']}）", fix],
                        style={"color": "#51607a", "background": "#f6f7f9", "padding": "10px 14px", "borderRadius": "8px"})
    _t, col = _STATUS.get(rt["current_status"], _STATUS["unknown"])
    if rt.get("live"):  # P1-M6：即時資料（自動監控已存的分數），不是完整回播
        head = html.Div(f"最後一段：{_t}　健康度 {_hi3(rt['current_health'])}　·　最近 {rt.get('days')} 天的資料共 "
                        f"{len(rt['points'])} 段，其中 {rt['n_alarms']} 段持續告警（與首頁同一份分數）",
                        style={"color": col, "fontSize": "13px", "marginBottom": "4px"})
    else:
        head = html.Div(f"資料末窗：{_t}　健康度 {_hi3(rt['current_health'])}　·　圖表顯示 {len(rt['points'])} 個時間窗；"
                        f"完整回播共 {rt['n_alarms']} 個製程告警窗" + (f"、{rt['n_quality_alarms']} 個品質飄移窗" if rt["has_y_mapping"] else ""),
                        style={"color": col, "fontSize": "13px", "marginBottom": "4px"})
    timestamps = [p['ts'] for p in rt['points'] if p.get('ts')]
    from frontend import workbench as wb
    period = (f"圖示資料時間：{wb.shown_time(timestamps[0])} 至 {wb.shown_time(timestamps[-1])}（各窗起點）" if timestamps else
              "此資料源未提供時間戳，圖表僅顯示時間窗順序。")
    pending = ([html.Div(f"待確認：最後一段單次超標（資料時間 {wb.shown_time(rt.get('evidence_time')) or '未提供'}）",
                         style={"color": "#946200", "fontSize": "13px"})] if rt.get("pending") else [])
    if rt.get("live") and rt.get("current_status") in ("stale", "data_unavailable") and rt.get("stale_reason"):
        pending.append(html.Div(rt["stale_reason"], style={"color": "#946200", "fontSize": "13px"}))
    sampled = (html.P("圖上只畫部分時段，太短的換線回來段可能看不到，請以上方表格為準。", className="pg-help")
               if rt.get("subsampled") and rt.get("reentries") else None)
    return html.Div([head, *pending, *wb.timeline_notes(rt, disclosures=True),
                     wb.reentry_block(rt, fwer_on=fwer_on, fpr_high=fpr_high, incidents=incidents,
                                      monitor_status=monitor_status, stream=bool(rt.get("live")), line=line),
                     html.Div(period, className="pg-help"),
                     dcc.Graph(figure=realtime_figure(rt), config={**wb.GRAPH_CONFIG, "displayModeBar": False}), sampled])


_EVIDENCE_HINT = ("完整趨勢、換線回來的判定與每一段的原因在下方「完整趨勢與逐段證據」（第一次打開這條線時需要一點時間計算；"
                  "算的時候只有那一塊在轉圈，這一頁其他地方照樣能按）。")
# L4：指路原暫寫「資料管理 → 驗證與使用版本」（到了那裡要再選一次產線）；改指本線「模型與版本」分頁的步驟條
_WORKSPACE_ALARM_NOTE = ("這條線的待辦依資料管理的驗證報告開立；報告的列號是報告內的列號，這裡不拿別的資料畫圖。逐段證據請到"
                         "這條線的「模型與版本」分頁，按步驟條的「去驗證」查看那份報告。")


def _deferred_view(rt: dict) -> html.Div:
    """產線頁上方的延後摘要（L1 §2.2）：最後一段的燈號、健康度、資料時間與版本（首頁同一份 asset），待確認、過期原因、
    C1「換線回來觀察中」；完整趨勢在下方。"""
    from frontend import workbench as wb
    from health_index.deploy import monitor
    _t, col = _STATUS.get(str(rt.get("current_status")), _STATUS["unknown"])
    hp = f"健康度 {_hi3(rt['current_health'])}" if rt.get("current_health") is not None else "沒有有效分數"
    when = wb.shown_time(rt.get("evidence_time")) or "未提供"
    ver = f"　·　{rt['version_label']}" if rt.get("version_label") else ""
    outage = rt.get("data_outage")  # GAP-R1.1.2.3：停送中「最後一段」其實判得出來，現在不知道的是「目前」
    head = (monitor.outage_text(outage, kind="headline", evidence_time=rt.get("evidence_time"), fmt=wb.shown_time)
            + ver) if outage else f"最後一段：{_t}　{hp}（資料時間 {when}）{ver}"
    rows: list = [html.Div(head, style={"color": col, "fontSize": "14px", "fontWeight": 500, "marginBottom": "4px"})]
    if rt.get("pending"):
        rows.append(html.Div(f"待確認：最後一段單次超標（資料時間 {when}）", style={"color": "#946200", "fontSize": "13px"}))
    if outage:
        rows.append(html.Div(monitor.outage_text(outage, kind="reason", fmt=wb.shown_time),
                             style={"color": "#946200", "fontSize": "13px"}))
    elif rt.get("current_status") in ("stale", "data_unavailable") and rt.get("stale_reason"):
        rows.append(html.Div(rt["stale_reason"], style={"color": "#946200", "fontSize": "13px"}))
    if not outage:  # 「換線回來觀察中」在說明燈號；停送中沒有燈號
        rows.append(wb.reentry_watch_note(rt))  # P1-6 C1：剛換線回來，燈號可能仍是換線前的結果
    rows.append(html.P(("與首頁同一份分數（自動監控已存的結果）。" if rt.get("live") else "與首頁同一份分數。") + _EVIDENCE_HINT,
                       className="pg-help"))
    return html.Div([r for r in rows if r is not None])


def _alarm_history_view(alarms: list) -> html.Div:
    """產線頁告警列（L3 §3.2）：每件寫主因參數與偏高偏低（待辦已存的描述，不重算；有原單位數字時附單位），按鈕「看這個
    參數的趨勢」在這一頁下方打開主因卡、參數趨勢與一起偏的參數（demo_app._line_evidence）。"""
    from frontend import workbench as wb
    if not alarms:  # G2 V16：待辦由自動監控開立（P1-M3），看這一頁不會開（舊句「開啟異常證據…才會記錄」已不成立）
        return html.Div("這條線目前沒有待辦。待辦由自動監控開立，看這一頁不會新增待辦。", className="pg-help")
    rows = []
    for it in sorted(alarms, key=lambda x: x.get("detected_at", ""), reverse=True):
        kind = it.get("kind", "process")
        ktxt, kcol = ("品質飄移（Y 量測）", "#7c3aed") if kind == "quality" else ("製程異常（X 參數）", _ACCENT)
        cause = it.get("top_cause") or "—"
        rows.append(html.Div([
            html.Span(it["id"] + "　", style={"fontWeight": 500}),
            html.Span(ktxt, style={"background": kcol, "color": "#fff", "borderRadius": "6px",
                                   "padding": "1px 8px", "fontSize": "12px", "marginRight": "8px"}),
            *_task_tags(it),  # P1-M4b 收尾 (3)：逐件標示（效能未驗證、離線回播），與待辦卡片同一個來源
            html.Span({"open": "待認領", "ack": "處理中", "closed": "已關案"}.get(it['status'], it['status']) + "　", style={"color": "#51607a", "fontSize": "12px"}),
            # 下鑽肇因：偏移的 X 參數或 Y 量測（本畫面存在的理由）；L3：用語「主因參數」（§1.5）
            html.Span(f"主因參數 {cause}" if kind != "quality" else f"主因 {cause}",
                      style={"color": _BAD, "fontWeight": 500, "fontSize": "13px"}),
            # L1（T-U16、P1-8）／L3：偏高或偏低（待辦已存的描述，不重算；有原單位數字時附單位）；舊待辦沒有就不寫
            html.Div("偏高偏低：" + direction, style={"color": "#51607a", "fontSize": "12px", "marginTop": "2px"})
            if (direction := wb.direction_line(it.get("direction"), wb.incident_unit(it))) else None,
            # G2 V3：資料時間依待辦的時區規則（沒有時差的資料標「資料未標時區」），不印原始 ISO 字串
            html.Div(f"健康 {_hi3(it['health'])}｜可信 {it['confidence']}｜"
                     f"{wb.incident_time(it, it.get('detected_at')) or '未記錄'}",
                     style={"color": "#51607a", "fontSize": "12px", "marginTop": "2px"}),
            html.Button("看品質證據" if kind == "quality" else "看這個參數的趨勢", id={"type": "line-evidence", "id": it["id"]},
                        n_clicks=0, className="pg-button"),
        ], style={"borderBottom": "1px solid #f0f2f6", "padding": "6px 0"}))
    return html.Div(rows)


# ---------- L3（§3.2）：單一參數趨勢圖（純函數）----------
TREND_BAND_NAME = "正常時大多數資料的範圍（平均 ± 3 個正常波動，不是規格界限）"
TREND_IN_RANGE_NOTE = "最嚴重那一段的曲線在範圍內，但它和其他參數的關係變了"
TREND_OTHER_PRODUCT = "其他產品（範圍帶不適用）"
_TREND_OTHER = "rgba(120,120,120,0.14)"
TREND_RELATION_NOTE = "這段平均沒有明顯偏離正常，異常在於它和其他參數的關係改變"
# 13a UI-G4b（§3.3-4）：資料管理檢查報告「選的這個時段」（不一定最嚴重；picked=True 時用這兩句與另一個標題）
TREND_PICKED = "選的這個時段"
TREND_IN_RANGE_NOTE_PICKED = "這個時段的曲線在範圍內，但它和其他參數的關係變了"
_TREND_WORST = "rgba(180,35,50,0.12)"


def _trend_x(values: list, kind: str) -> tuple[list, str]:
    """趨勢圖橫軸（與完整趨勢同一口徑）：有時區 → 台灣時間的牆鐘寫法（不帶時差，Plotly 會忽略字串裡的時差）；沒有時區
    → 原樣；列號 → 列號。標題寫明口徑（shown_time 規則：不猜）。"""
    import pandas as pd
    if kind != "time":
        return list(values), "資料列號"
    out, zones = [], set()
    for v in values:
        try:
            t = pd.Timestamp(v) if v is not None else None
        except (TypeError, ValueError):
            t = None
        if t is None or pd.isna(t):
            out.append(v)
            continue
        zones.add(t.tzinfo is not None)
        out.append(t.tz_convert("Asia/Taipei").tz_localize(None).strftime("%Y-%m-%d %H:%M:%S")
                   if t.tzinfo is not None else t.strftime("%Y-%m-%d %H:%M:%S"))
    title = {frozenset({True}): "時間（台灣時間）", frozenset({False}): "時間（資料未標時區）"}.get(frozenset(zones), "時間")
    return out, title


def trend_in_band(trend: dict, direction: dict | None) -> bool | None:
    """最嚴重那一段的曲線都在「正常平均 ± 3 個正常波動」之內？沒有正常範圍（舊紀錄）或沒有有效值 → None。

    L3 第一輪紅隊：「每個參數都在範圍內」描述的是最嚴重那一段；前後各 10 段常含其他產品的時段與零星雜訊，整條一起判
    幾乎不會成立（使用者看不到這句）。有 ``worst_range`` 這個鍵（demo.variable_trend，那一段未降採樣的最小、最大值）就只看
    它——值是 None（那一段全是缺值）→ None，不退回整條（整條在範圍內不代表最嚴重那一段在；L3 收尾）；沒有這個鍵（呼叫端
    自己組的趨勢）才看整條。"""
    d = direction or {}
    m, sd = d.get("normal_mean"), d.get("normal_sd")
    if "worst_range" in trend:
        vals = list(trend["worst_range"] or [])
    else:
        vals = [v for v in trend.get("v") or [] if v is not None]
    if m is None or sd is None or not float(sd) > 0 or not vals:
        return None
    lo, hi = float(m) - 3 * float(sd), float(m) + 3 * float(sd)
    return all(lo <= float(v) <= hi for v in vals)


def variable_trend_figure(trend: dict, direction: dict | None, *, unit: str | None = None,
                          picked: bool = False) -> go.Figure:
    """單一參數在異常前後的數值（L3 §3.2；設計 A §3.5）：數值線；有正常平均與正常波動時加「正常平均」虛線與「平均 ± 3 個
    正常波動」淡底（圖例寫明不是規格界限）；最嚴重那一段淡紅底；其他產品的時段灰底（範圍帶不適用）。主因 |z| < 1（隱性
    偏移）時加註：最嚴重那一段的曲線全在範圍內 →「最嚴重那一段的曲線在範圍內，但它和其他參數的關係變了」；那一段有點
    超出範圍 → 只寫「這段平均沒有明顯偏離…關係改變」（不說成在範圍內）。
    只畫、不判斷（數字來自 demo.variable_trend 與待辦已存的 direction）。
    picked=True（13a UI-G4b，檢查報告選的時段）：淡紅底標「選的這個時段」、隱性偏移註記寫「這個時段…」、標題「{name} 在這個
    時段前後的數值」——選的不一定最嚴重，報告也沒有發出告警；預設 False 時行為逐字不變。"""
    d = direction or {}
    xs, xtitle = _trend_x(trend.get("x") or [], trend.get("x_kind") or "row")
    ys = list(trend.get("v") or [])
    name = d.get("variable") or trend.get("column") or "參數"
    fig = go.Figure()
    m, sd = d.get("normal_mean"), d.get("normal_sd")
    if m is not None and sd is not None and float(sd) > 0 and xs:
        lo, hi = float(m) - 3 * float(sd), float(m) + 3 * float(sd)
        fig.add_trace(go.Scatter(x=[xs[0], xs[-1], xs[-1], xs[0]], y=[lo, lo, hi, hi], fill="toself", mode="lines",
                                 line={"width": 0}, fillcolor="rgba(35,115,77,0.10)", name=TREND_BAND_NAME,
                                 hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=[xs[0], xs[-1]], y=[float(m), float(m)], mode="lines", name="正常平均",
                                 line={"color": _OK, "dash": "dash"}, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", name="數值", line={"color": _ACCENT}))
    wx = trend.get("worst_x") or []
    if len(wx) == 2 and wx[0] is not None and wx[1] is not None:
        a, _t = _trend_x([wx[0], wx[1]], trend.get("x_kind") or "row")
        fig.add_vrect(x0=a[0], x1=a[1], fillcolor=_TREND_WORST, line_width=0, layer="below",
                      annotation_text=TREND_PICKED if picked else "最嚴重的一段", annotation_position="top left")
    for k, (o0, o1) in enumerate(trend.get("other_spans") or []):  # 其他產品的時段：灰底、註明範圍帶不適用（只標第一段的字）
        if o0 is None or o1 is None:
            continue
        b, _t = _trend_x([o0, o1], trend.get("x_kind") or "row")
        fig.add_vrect(x0=b[0], x1=b[1], fillcolor=_TREND_OTHER, line_width=0, layer="below",
                      **({"annotation_text": TREND_OTHER_PRODUCT, "annotation_position": "bottom left"} if k == 0 else {}))
    z = d.get("z")
    if z is not None and abs(float(z)) < 1:
        inside = trend_in_band(trend, d)
        in_range = TREND_IN_RANGE_NOTE_PICKED if picked else TREND_IN_RANGE_NOTE
        fig.add_annotation(text=in_range if inside else TREND_RELATION_NOTE, xref="paper", yref="paper",
                           x=0.5, y=1.08, showarrow=False, font={"color": _BAD, "size": 13})
    u = str(unit or "").strip()
    title = f"{name} 在這個時段前後的數值" if picked else f"{name} 在異常前後的數值"
    fig.update_layout(title=title, height=320, legend={"orientation": "h", "y": -0.25},
                      xaxis={"title": xtitle}, yaxis={"title": f"{name}（{u}）" if u else name},
                      margin={"t": 70, "b": 40})
    return fig


def _task_tags(it: dict) -> list:
    """產線頁告警紀錄每件待辦的標示（P1-M4b 收尾 (3)(4)）：開案前綴（「效能未驗證」「離線回播・效能未驗證」
    「原登錄版本快照・離線回播」）照寫；開案後才併入效能未驗證模型證據的，加「含效能未驗證模型的證據」。含「效能未驗證」
    的用與首頁同一套橘字。"""
    from frontend import workbench as wb
    from health_index.deploy.activation import PERFORMANCE_UNVERIFIED
    tags = [t for t in (it.get("title_prefix"), wb.unverified_task_label(it)) if t]
    out = []
    for tag in dict.fromkeys(tags):  # 前綴本身含「效能未驗證」時兩者相同，只寫一次
        color = "#c2410c" if PERFORMANCE_UNVERIFIED in tag else "#51607a"
        out.append(html.Span(tag + "　", style={"color": color, "fontWeight": 600, "fontSize": "12px"}))
    return out


def _model_info_view(history: dict) -> html.Div:
    """模型資訊。2026-10 第三步 3c（相容紅隊 M2）：沒有現役時**不退回** models[-1]（會把待啟用版本寫成現役），
    改寫「現役：無（另有待啟用 vN）」，待啟用版本的資訊標明尚未啟用；有現役時另列「另有 N 個待啟用版本」——只列比現役
    新的（較舊的永遠不能啟用，不寫「查看與啟用」；3c 驗證者）。"""
    p = history["process"]
    cur = p.get("current_model_id")
    models = history.get("models", [])
    pend = [m for m in models if m.get("pending_activation") and not m.get("deleted")]
    cm = next((m for m in models if m["id"] == cur), None)
    shown = cm or (max(pend, key=lambda m: m["version"]) if pend else None)
    if cm is not None:
        head = f"現役 v{cm['version']}" + (_UNVERIFIED_TAG if _unverified(cm) else "")
    elif pend:
        head = f"現役：無（另有待啟用 v{max(m['version'] for m in pend)}）"
    else:
        head = "現役 （無，待建模）"
    lines = [html.Div(f"資料源 {_dataset_title(p['dataset'])}　·　{head}　·　共 {len(models)} 個版本",
                      style={"fontSize": "13px", "color": "#51607a"})]
    if shown is not None:
        from frontend import workbench as wb
        cm = shown
        accs = wb.acceptance_brief(cm.get("acceptance"), history.get("criteria"))  # 新舊格式都能顯示
        label = (f"現役 v{cm['version']}" + (_UNVERIFIED_TAG if _unverified(cm) else "") if cm["id"] == cur
                 else f"待啟用 v{cm['version']}（尚未啟用，不是現役）")
        span = (cm.get("provenance") or {}).get("baseline_span")  # TF-2 (c)：L3 之前／示範資料沒有 → 照舊
        period = f"｜正常基準段 {wb.baseline_period_text(span)}" if span else ""
        lines.append(html.Div(f"{label}｜golden {cm.get('golden_range')}{period}｜{accs}｜"
                              f"建於 {wb.shown_time(cm.get('created_at')) or '未記錄'}　{cm.get('created_by', '')}",
                              style={"fontSize": "13px", "marginTop": "4px"}))
        newer = [m for m in pend if m["id"] != cm["id"] and (cm["id"] != cur or m["version"] > cm["version"])]
        if newer:
            lines.append(html.Div(f"另有 {len(newer)} 個待啟用版本（" + "、".join(f"v{m['version']}" for m in newer)
                                  + "），可在「版本與驗收紀錄」查看與啟用。", style={"fontSize": "12px", "color": "#946200"}))
        acc = cm.get("acceptance") or {}
        new = acc.get("schema") == 2  # 3b：加強檢查說明（舊紀錄寫「規則上線前」）與設定差異提示
        criteria = history.get("criteria") or {}
        lines.append(wb.fwer_note(acc.get("fwer_rule") if new else None, acc=acc if new else None,
                                  alarm_count=criteria.get("alarm_count", 2), window=acc.get("window"),
                                  policy_snapshot=acc.get("policy")))
        if history.get("policy_state") is not None:
            from health_index.deploy import policy
            lines.extend(wb.policy_diff_notes(policy.diff(acc.get("policy"), history["policy_state"],
                                                          line=policy.line_ref(history.get("process")))))
    lines.append(html.Div(f"服役期事件 {len(history.get('incidents', []))} 件　·　稽核 log "
                          f"{len(history.get('audit', []))} 筆", style={"fontSize": "12px", "color": "#94a3b8",
                                                                        "marginTop": "4px"}))
    return html.Div(lines)


def _reentry_flags(history) -> dict:
    """「換線回來的那一段」的加強檢查／誤報提醒依現役模型紀錄（P1-6 A2；查不到＝不顯示這兩句）。"""
    from frontend import workbench as wb
    cur = (history.get("process") or {}).get("current_model_id")
    m = next((x for x in history.get("models") or [] if x.get("id") == cur), None)
    return wb.reentry_model_flags(m, history.get("criteria"))


def _reentry_todo_args(detail) -> dict:
    """「換線回來的那一段」待辦欄的輸入（P1-6 A3，§5.1）：這條線的待辦（告警紀錄同一份）、自動監控狀態、線身分。"""
    from health_index.deploy import policy
    return {"incidents": detail.get("alarms"), "monitor_status": detail.get("monitor"),
            "line": policy.line_ref((detail.get("model_info") or {}).get("process"))}


def _unverified(m) -> bool:
    """模型紀錄是「啟用為現役（效能未驗證）」（P1-M4b，使用者裁決 Q-M1 (b)）。"""
    from health_index.deploy.activation import is_unverified
    return is_unverified(m)


def _unverified_note(history):
    """產線頁：現役模型是啟用為現役（效能未驗證）時，寫明誰在什麼理由下啟用、綠燈不代表沒有偏移（P1-M4b；首頁版本欄
    同一個詞）。"""
    cur = (history.get("process") or {}).get("current_model_id")
    m = next((x for x in history.get("models") or [] if x["id"] == cur), None)
    if not _unverified(m):
        return None
    from frontend import workbench as wb
    assert m is not None
    when = wb.shown_time(m.get("activated_at")) or str(m.get("activated_at") or "")[:19]
    return wb.notice(f"現役 v{m['version']}{_UNVERIFIED_TAG}",
                     f"這個模型抓不抓得到偏移沒有驗證過（資料沒有已知偏移的時段）。由 {m.get('activated_by') or '未記錄'} 於 {when} "
                     f"啟用為現役（沒有期限），理由：{m.get('activation_note') or '未填'}。分數照常計算、會開待辦，但沒有告警不代表沒有偏移；"
                     "請定期對照品質與操作紀錄。", "warning")


def _threshold_note(asset):
    """改了停機門檻之後，時間線依目前門檻重算、之前的待辦依當時門檻（lifecycle §6.3.1-4；P1-M3）。"""
    from frontend import workbench as wb
    note = wb.epoch_threshold_note((asset or {}).get("monitor_line"))
    return html.P(note, className="pg-help", style={"color": wb.BLUE}) if note else None


def detail_panel(detail: dict, *, source_result=None, actor=None) -> html.Div:
    """單一產線就地展開的三部分面板（即時記錄／告警歷史／模型資訊）；P1-M5 另有「資料來源」一節（收資料與評分分開）。
    actor＝目前使用者（畫面流程定稿 G1 §1.2：資料來源卡的設定人欄帶入）。"""
    if 'workspace_view' in detail:
        from frontend.replay_workspace import bound_panel
        section = _source_section(detail, source_result, actor)
        from frontend import workbench as wb  # P1-6（A2，§8.6）：套用線的封存證據不判定換線回來，明講
        # P1-6 B（D-11）：綁了即時資料來源（D2b）時，下方即時資料流會判定，只說封存報告不判定（延後模式看 asset.stream）
        live_src = (bool((detail.get("asset") or {}).get("stream")) if detail.get("deferred")
                    else bool(detail.get("realtime")))
        note = html.P(wb.REENTRY_WORKSPACE_LIVE_NOTE if live_src else wb.REENTRY_WORKSPACE_NOTE, className="pg-help")
        if detail.get("deferred"):
            return _workspace_deferred_panel(detail, note, section, actor=actor)
        panel = bound_panel(detail['workspace_view'], detail['process_id'])
        live = None
        if detail.get("realtime"):  # P1-M6（D2b）：工作區模型即時評分的結果
            live = _section("即時資料評分（用這個套用版本評收進來的新資料）", _realtime_view(detail["realtime"]))
        return html.Div([x for x in (panel, note, live, section) if x is not None])
    if 'workspace_error' in detail:
        from frontend import workbench as wb
        if detail.get('faults_error'):  # A8（b1）：靜態線不評分；回退版本修不好它，不放那顆鈕
            return html.Div(wb.notice(wb.FAULTS_TITLE, wb.faults_text(detail['workspace_error']), 'unknown'))
        title = '判斷規則設定檔無法讀取' if detail.get('policy_error') else '目前使用版本無法讀取'
        return html.Div([wb.notice(title, detail['workspace_error'], 'unknown'),
                         wb.button('檢查與回退版本', {'type': 'ui-validation', 'pid': detail['process_id']})])
    name = detail["model_info"]["process"]["display_name"]
    pid = detail["model_info"]["process"]["id"]
    # L1（§2.2）：「查看異常證據與完整趨勢」（open-model）與「查看與處理此製程事件」移除——完整趨勢就在同一頁下方，
    # 待辦改由產線頁的「待辦」分頁進入（同一頁不放兩個去待辦的鈕）
    actions = [html.Button("管理此製程的監控基準", id={"type": "ui-config", "pid": pid, "source": "fleet"},
                           n_clicks=0, className="pg-button")]
    deferred = bool(detail["realtime"].get("deferred"))
    return html.Div([
        html.H2(name),
        html.P("即時資料：自動監控從資料來源收進來、每輪評分的結果（首頁與產線頁同一份分數）。"
               if detail["realtime"].get("live") else "歷史資料回播。下列時間與分數不代表現場已持續採集。",
               className="pg-help"),
        _unverified_note(detail["model_info"]),
        _threshold_note(detail.get("asset")),
        html.Div(actions, className="pg-actions"),
        _section("目前狀態" if deferred else "歷史健康趨勢",
                 _realtime_view(detail["realtime"], **_reentry_flags(detail["model_info"]), **_reentry_todo_args(detail))),
        _section("告警紀錄與偏移線索", _alarm_history_view(detail["alarms"])),
        quality_section(detail, actor=actor),
        _source_section(detail, source_result, actor),
        html.Details([html.Summary("查看使用的模型與建立資訊"), _model_info_view(detail["model_info"])], className="pg-optional-tools"),
    ], style={"border": "1px solid #e3e8ef", "borderRadius": "12px", "padding": "16px 18px",
              "background": "#fff", "marginTop": "8px"})


_QUALITY_GRAY = ("這些時段因為儀表的值不能用而無法判讀：不評分、不算健康也不算告警、不開待辦、不算進誤報率。一支儀表的值"
                 "不能用時，整段都無法判讀（2026-10-14 的決定），所以一支儀表卡住或故障期間，這條線整條看不到。")
_VALVE_NOTE = ("控制閥開度、控制器輸出被製程推到全開或全關並停在那裡時（正常資料裡沒出現過），也會被判成卡值，整條線變灰、"
               "指名這支儀表。儀電確認儀表正常時，請製程工程師查製程——這時候製程可能正在出事，而這條線沒有在監看。")


def _when(value):
    import pandas as pd
    try:
        t = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(t):
        return None
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _overlapping_alarm(item: dict, alarms: list):
    """與這筆紀錄期間重疊、還沒解除的持續告警（不是品質種類）的開始時間；沒有 → None（只加註，不改開案規則）。"""
    import pandas as pd
    now = pd.Timestamp.now(tz="UTC")
    lo = _when(item.get("since_ts"))
    hi = now if item.get("ongoing") else _when(item.get("end_ts"))
    if lo is None or hi is None:
        return None
    for a in alarms or []:
        ep = a.get("episode") or {}
        if a.get("kind") == "quality" or a.get("status") not in ("open", "ack") or ep.get("cleared_ts") is not None:
            continue
        a_lo = _when(ep.get("start_ts"))
        a_hi = _when(ep.get("last_seen_ts")) or now
        if a_lo is not None and a_lo <= hi and lo <= a_hi:
            return ep.get("start_ts")
    return None


def _quality_rows(q: dict, alarms: list) -> html.Table:
    from frontend import workbench as wb
    from health_index.deploy import validity

    def t(value, row=None):
        return wb.shown_time(value) or (f"第 {row} 列" if row is not None else "未記錄")
    rows = []
    for it in q["items"]:
        head = "" if it.get("since_exact") else "至少從 "
        since = t(it.get("since_ts"), it.get("since_row"))
        if it.get("ongoing"):
            period = f"{head}{since}～（進行中）"
        else:
            period = f"{head}{since}～{t(it.get('end_ts'))}"
            lo, hi = _when(it.get("since_ts")), _when(it.get("end_ts"))
            if it.get("end_reason") != "not_monitored" and it.get("since_exact") and lo is not None and hi is not None:
                period += f"（{validity.duration_text((hi - lo).total_seconds())}）"
        notes = []
        if it.get("kind") == "stair":  # S1：取代卡值的三句（說明欄不出現「卡住」）
            notes.append(validity.stair_note(it))
            if it.get("end_reason") == "not_monitored":
                notes.append(validity.stair_not_monitored_note(it.get("replaced_by")))
            started = _overlapping_alarm(it, alarms)
            if started is not None:
                notes.append(validity.stair_alarm_note(t(started)))
            rows.append(html.Tr([html.Td(it.get("column") or "（全部參數）"), html.Td(validity.KIND_ZH["stair"]),
                                 html.Td(period), html.Td("；".join(notes))]))
            continue
        if it.get("kind") == "stuck" and it.get("value") is not None:
            notes.append(f"同一個值 {validity.num(it['value'])}")
        if it.get("end_reason") == "not_monitored":
            notes.append(f"之後改用不含這支儀表的 {it.get('replaced_by') or '版本'}，沒有再檢查它（是否還卡著不知道）。")
        started = _overlapping_alarm(it, alarms)
        if started is not None:
            notes.append(f"同期間還有沒解除的持續告警（{t(started)} 起），可能是這支儀表卡住前後的值造成的，請先確認儀表再處理"
                         "那件待辦。")
        n_stair, then = validity.stair_context(it, q["items"], thresholds=q.get("thresholds"),
                                               sample_seconds=q.get("sample_seconds"))
        if n_stair > 0:  # S1 D8：卡值完全落在別支儀表的階梯時段裡
            notes.append(validity.stuck_near_stair_note(n_stair))
        if then:
            notes.append(validity.stuck_then_stair_note())
        rows.append(html.Tr([html.Td(it.get("column") or "（全部參數）"), html.Td(validity.KIND_ZH.get(it.get("kind"),
                                                                                                   str(it.get("kind")))),
                             html.Td(period), html.Td("；".join(notes))]))
    return html.Table([html.Thead(html.Tr([html.Th(x) for x in ("儀表", "問題", "期間", "說明")])), html.Tbody(rows)],
                      className="pg-evidence-table")


def _waiting_text(live: bool) -> list:
    """等料收合區（設計 §3.5-C a 批原文，2026-10-14 複審後修正＋稍後修訂；第 2、4 步照 a2 的版本表欄位與退回按鈕寫）。
    按鈕、欄名、分頁名稱用畫面上的實際字面（T-DQ8 (3) 對照畫出來的元件核對）。"""
    then = ("自動監控下一輪起，之後的新資料用它評分，已評過的時段不重算" if live else
            "自動監控下一輪起用它把這份資料整份重新評分，之前評過分的時段維持原待辦")
    return [
        html.P([html.Strong("目前的做法"), "：一支儀表卡住時，含有卡住那幾筆的時段都無法判讀，所以這條線會整條暫停評分，首頁"
                "顯示灰色「無法判斷」，直到這支儀表的值恢復變動、標了「不檢查卡值」的例外、或改用不含它的版本為止。同一個值要連續"
                "超過門檻筆數才算卡住（各參數"
                "要多久，見下方「卡值怎麼判斷」），在那之前照常評分。灰色是照實告訴大家「這段時間沒有在監看」，不會被當成健康，也不會"
                "開新的製程待辦。"]),
        html.P([html.Strong("代價"), "：儀表要等料或等維修的那幾天，這條線完全沒有監看。例如等料件 3 天＝這 3 天這條線沒有監看。"
                "另外，儀表壞了但數字還在跳（不是卡住）時，系統看不出來，會照常評分，可能報成製程問題；確定要等料很久時，請照下面的"
                "做法先建一個不含它的版本。"]),
        html.P([html.Strong("要等很久時，可以先這樣頂著"), "（只適用於監控設定那一列有「重建基準」按鈕的線；版本寫「工作區 rN」的"
                "線不適用，見下一段）："]),
        html.Ol([
            html.Li("在產線頁上方按「管理此製程的監控基準」，到監控設定頁這條線那一列按「重建基準」，進入建模精靈。"),
            html.Li("第①關「監控的製程參數」預設是全部勾選（不是原版本的參數）：照「模型與版本」分頁版本表原版本那一列的「監控參數」"
                    "勾，再取消勾選這支儀表（至少要留 2 個）。第②關的正常基準段建議和原版本同一段：同一列的「golden」欄寫「選段 [起:迄]」"
                    "時（例如「選段 [120:720]」），那就是原版本建模時選的段，選「進階：自選連續區間」設成這個範圍（讀數「列 [起:迄]」對得"
                    "上；括號裡的「訓練用」是系統拿前半建模的列，不用照填）；那一欄只寫「訓練用的列」時（示範資料或較早建的版本），那是"
                    "建模實際用的列、不一定是當時選的整段，請找建模的人確認；原版本若是勾選生產批次建的，這個範圍會包含沒勾的批次，也請"
                    "找建模的人確認。自家資料的線，第②關要重新勾確認並填核對人與依據。第③關「每窗資料筆數」填同一列的「每窗資料筆數」。"
                    "第④關按「建立模型」。"),
            html.Li("建好後在精靈下方（或「模型與版本」分頁版本表的「啟用」欄）按「把 vN 設為現役」（按鈕上會寫「以 您的名字 的名義…」；"
                    f"自家資料的線是「把 vN {_ACTIVATE_UNVERIFIED}」，要先勾「{_UNVERIFIED_ACK_TEXT}」並填理由）。啟用後"
                    "這條線恢復評分，只是不看這支儀表；新版本的驗收結果在「模型與版本」分頁。如果那裡寫「不能啟用」，照寫的原因處理；處理"
                    "不了，這條線只能等儀表修好。"),
            html.Li("儀表修好、值恢復變動之後，到「模型與版本」分頁，按「退回上一個啟用過的版本」：頂替用的版本會被標成已刪除（模型檔"
                    "與紀錄保留、歷史看得到，但不能再啟用），現役改回上一個啟用過的版本——也就是原版本，參數、每窗資料筆數、驗收都是原來"
                    f"的；{then}。按鈕上會寫要退回哪一版，最後的紅色按鈕寫「以 您的名字 的名義…」。中間若還啟用過別的版本，要一版一版退。"
                    "儀表還卡著就退回，這條線會馬上又整條變灰。另一條路：照 1～3 再做一次，把這支儀表勾回來，建一個新版本並啟用（會重新"
                    "驗收）。兩條路都沒做，這支儀表會一直被排除在監看之外。"),
        ]),
        # A8（b1，設計 §3.5-C「b1 批補的字」：第 4 步之後加一句）
        html.P("不要用「不檢查卡值」的例外讓灰色消失：例外會把卡住的值放回評分，這支儀表真的壞了也看不出來；例外只給本來就會"
               "長時間停在同一個值的儀表用。"),
        html.P([html.Strong("按過資料管理「套用」的線"), "（包括原本用建模精靈建的；版本寫「工作區 rN」開頭，監控設定那一列的按鈕是"
                "「驗證／更換／回退」）：候選模型會沿用原模型的全部參數，去不掉一支儀表；這種線目前只能等儀表修好。"]),
        html.P([html.Strong("這是可以改的做法"), "：如果現場常常要等料好幾天，可以改成「去掉壞掉的儀表、其他儀表照常監看」（系統"
                "拿同一段正常資料臨時建一個模型，標「效能未驗證」）。這要另外開發，也會改掉「一支儀表的值不能用時，整段無法判讀」的"
                "規則（2026-10-14 的決定）；需要時請找系統負責人（系統負責人可查使用者選擇紀錄 R1.1.1.2-Q3：2026-10-14 選了「整條線"
                "變灰」）。"]),
    ]


def _threshold_text(q: dict | None) -> list:
    from frontend import workbench as wb  # noqa: F401（與其他節同一個字型樣式）
    from health_index.deploy import validity
    th = (q or {}).get("thresholds")
    m = float((th or {}).get("multiplier") or (q or {}).get("multiplier") or validity.DEFAULT_MULTIPLIER)
    head = html.P(f"一支儀表停在同一個值，連續的筆數超過『它在建模用的正常資料裡最長停過的 {m:g} 倍』、而且至少 5 筆，就算卡值；"
                  "從那一筆起不用來評分。建模精靈把正常基準段切成前後兩半時，『建模用的正常資料』只有前半。所有參數同時停住，算資料"
                  "來源凍結。建模用的資料和之後收的資料，小數位數要一樣：建模用全精度、之後收的檔只留 1～2 位小數時，變化慢的儀表會常常"
                  "連續好幾筆相同，被誤判成卡值。各參數目前的門檻：")
    stair_rule = html.P(validity.STAIR_RULE_TEXT)  # S1
    if not th:
        items = [html.Li("門檻要等自動監控下一次評分才看得到。")]
    else:
        every = (q or {}).get("sample_seconds")
        items = []
        for col, t in (th.get("columns") or {}).items():
            if t.get("k") is None:
                items.append(html.Li(f"{col}：建模用的正常資料裡完全沒有變過，無法分辨卡住或本來就不動，不檢查卡值"))
                continue
            dur = validity.duration_text(float(t["k"]) * float(every)) if every else None
            unit = ""  # S1：最小單位（舊門檻沒有這個鍵 → 不寫）
            if "quantum" in t:
                unit = (f"；最小單位 {validity.num(t['quantum'])}" if t["quantum"] is not None else
                        f"；{validity.STAIR_NO_QUANTUM}")
            items.append(html.Li(f"{col}：{t['k']} 筆（" + (f"{dur}；" if dur else "")
                                 + f"建模用的正常資料裡最長停過 {t.get('longest')} 筆{unit}）"))
    tail = html.P(f"5 筆與 {m:g} 倍都是暫定值；倍數可在「監控設定 → 判斷規則設定」調大。只看完全相同的數字，所以變化很小但每筆"
                  "不同的值不算卡值。")
    return [head, stair_rule, html.Ul(items), tail]


def quality_section(detail: dict, *, actor=None) -> html.Div:
    """產線頁「儀表問題紀錄」（GAP-R1.1.1.2-a）：讀自動監控寫在線狀態的 quality 摘要（資料流＝最近 30 天的已存分數、
    靜態線＝整份時間線），不在頁面重算；另有等料說明與門檻清單。A8（b1）：最後一個子節「不檢查卡值的例外」（紀錄表、
    新增與解除表單；``detail["exempt"]`` 由 ``line_detail_data`` 讀好，沒有＝不畫）；actor＝目前使用者（UI-G1 帶入）。"""
    from frontend import workbench as wb  # S1：階梯說明的收合區（三個畫面共用）
    asset = detail.get("asset") or {}
    body = asset.get("monitor_line") or {}
    q = body.get("quality")
    live = bool(asset.get("stream"))
    applied = "workspace_view" in detail
    parts: list = []
    if applied and not live:
        parts.append(html.P("這條線用資料管理套用的版本：因為儀表的值不能用而無法判讀的時段、與一格一格的慢慢變化（不算卡值），"
                            "寫在那份驗證報告裡（資料管理 →「驗證與使用版本」）。", className="pg-help"))
    elif q is None:
        parts.append(html.P("自動監控還沒有評過這條線，儀表問題紀錄要等自動監控評過才有（可以按下方「立即檢查這條線」，或等下"
                            "一輪）。", className="pg-help"))
    elif not q.get("items"):
        parts.append(html.P(f"最近 {q.get('days')} 天沒有因為儀表的值不能用而無法判讀的時段（只檢查評分當時的版本監看的參數）。"
                            if q.get("scope") == "stream" else
                            "這份資料沒有因為儀表的值不能用而無法判讀的時段（只檢查目前版本監看的參數）。", className="pg-help"))
    else:
        parts.append(_quality_rows(q, detail.get("alarms") or []))
        if q.get("more_stair"):  # S1：被截掉的紀錄裡有階梯
            parts.append(html.P(f"另有 {q['more']} 筆紀錄沒有列出（其中 {q['more_stair']} 筆是一格一格的慢慢變化）。",
                                className="pg-help"))
        elif q.get("more"):
            parts.append(html.P(f"另有 {q['more']} 筆較早的紀錄沒有列出。", className="pg-help"))
        if any(it.get("kind") != "stair" for it in q["items"]):  # S1：只有階梯紀錄時沒有無法判讀的時段
            parts.append(html.P(_QUALITY_GRAY, className="pg-help"))
        if any(it.get("kind") == "stair" for it in q["items"]):
            parts.append(wb.stair_howto())
    stuck_now = any(it.get("ongoing") and it.get("kind") == "stuck" for it in ((q or {}).get("items") or []))
    parts.append(html.Details([html.Summary("儀表其實正常、被誤判成卡值時怎麼辦"), html.Ol([
        # A8（b1，設計 §3.5-C 第 1 點）：最前面插例外這條出路（原 1、2 往後移）
        html.Li("在下方「不檢查卡值的例外」標這支儀表：只影響這條線的這支儀表；它真的卡住時也不會被發現，所以要確定它本來就會"
                "長時間停在同一個值（例如設定值、全開的閥）。"),
        html.Li("到「監控設定 → 判斷規則設定」把「卡值倍數」調大：所有產線一起變，只讓本來就常停住的儀表更晚被判卡值（變化快的"
                "儀表仍是 5 筆）。"),
        html.Li("建一個不含這支儀表的版本（步驟與限制見下一個收合區「儀表卡住時，…」的第 1～4 步）：新版本可能只能以「效能未驗證」"
                "啟用（首頁會標示）；儀表修好或確認之後，到「模型與版本」分頁按「退回上一個啟用過的版本」改回原版本（或再建一個含它"
                "的版本並啟用），否則它會一直被排除在外。按過資料管理「套用」的線（監控設定那一列沒有「重建基準」、版本寫「工作區 rN」）"
                "做不到這一步（候選模型沿用原模型的全部參數）。"),
    ]), html.P(_VALVE_NOTE, className="pg-help")], open=stuck_now, className="pg-optional-tools"))
    parts.append(html.Details([html.Summary("儀表卡住時，整條線為什麼變灰？等料、維修要很久怎麼辦"), *_waiting_text(live)],
                              open=False, className="pg-optional-tools"))
    parts.append(html.Details([html.Summary("卡值怎麼判斷"), *_threshold_text(q)], open=False, className="pg-optional-tools"))
    if detail.get("exempt") is not None:
        parts.append(exempt_section(detail["exempt"], actor=actor))
    return _section("儀表問題紀錄", html.Div(parts))


EXEMPT_TITLE = "不檢查卡值的例外"
EXEMPT_HELP = ("只在確定這支儀表本來就會長時間停在同一個值時使用（例如設定值、全開的閥）。線一直灰色不是標這個的理由：標了之後"
               "它真的卡住也不會被發現，它的值照常用來評分。只影響這條線；首頁會一直提醒這條線標了例外。")


def exempt_section(info: dict, *, actor=None) -> html.Div:
    """A8（b1，規格 A7 附錄 A.4；設計 §3.5-H）：「不檢查卡值的例外」——說明、這條線的全部紀錄（新的在上）、新增表單
    （一般色、單步，§11 D19）、每一筆未解除紀錄的解除欄。宣告檔讀不到 → 頂端紅字、表單整組停用（``exempt-meta.locked``）。
    按鈕文字與停用由 demo_app 的 clientside callback 跟著儀表與姓名欄即時更新；這裡畫出的初始狀態與它的規則相同。"""
    from frontend import workbench as wb
    pid = info.get("pid")
    locked = bool(info.get("error"))
    name = str(actor or "").strip()
    records = list(info.get("records") or [])
    parts: list = [html.H4(EXEMPT_TITLE, style={"margin": "12px 0 6px"})]
    if locked:
        parts.append(wb.notice(wb.FAULTS_TITLE, wb.faults_text(info["error"]), "unknown"))
    parts.append(html.P(EXEMPT_HELP, className="pg-help"))
    rows = []
    for r in records:
        rid = r.get("id")
        if r.get("resolved_at") is not None:
            undo: object = f"{r.get('resolved_by')} {wb.shown_time(r.get('resolved_at')) or r.get('resolved_at')}：" \
                        f"{r.get('resolve_reason')}"
        else:
            undo = html.Div([
                html.Small(f"解除後，這條線之後的評分，{r.get('column')} 重新檢查卡值。請填理由。",
                           style={"display": "block"}),
                dcc.Input(id={"type": "exempt-resolve-reason", "rid": rid, "pid": pid}, type="text",
                          placeholder="解除理由（必填）", disabled=locked),
                html.Button("解除（恢復檢查卡值）", id={"type": "exempt-resolve", "rid": rid, "pid": pid}, n_clicks=0,
                            className="pg-button", disabled=locked or not name)])
        rows.append(html.Tr([html.Td(r.get("column")),
                             html.Td(f"{r.get('declared_by')} {wb.shown_time(r.get('declared_at')) or r.get('declared_at')} 起"),
                             html.Td(r.get("reason")), html.Td(undo)]))
    if rows:
        parts.append(html.Table([html.Thead(html.Tr([html.Th(x) for x in ("儀表", "生效", "理由", "解除")])),
                                 html.Tbody(rows)], className="pg-evidence-table"))
    elif not locked:
        parts.append(html.P("這條線沒有標不檢查卡值的儀表。", className="pg-help"))
    columns = info.get("columns")
    marked = {r.get("column") for r in records if r.get("resolved_at") is None}
    options = [{"label": f"{c}（已標記）", "value": c, "disabled": True} if c in marked else {"label": c, "value": c}
               for c in (columns or [])]
    if columns is None:
        parts.append(html.P("讀不到這條線現役模型的參數，無法列出可以標的儀表。", className="pg-help"))
    elif not columns:
        parts.append(html.P("這條線還沒有現役模型，沒有可以標的儀表。", className="pg-help"))
    parts.append(html.Div([
        dcc.Dropdown(id={"type": "exempt-column", "pid": pid}, options=options, placeholder="儀表", disabled=locked,
                     style={"minWidth": "180px"}),
        dcc.Input(id={"type": "exempt-actor", "pid": pid}, type="text", value=name, placeholder="姓名／工號（必填）",
                  disabled=locked),
        dcc.Input(id={"type": "exempt-reason", "pid": pid}, type="text",
                  placeholder="理由（必填，例如：儀電確認閥門本來就全開）", style={"width": "320px"}, disabled=locked),
        html.Button("儀表例外與故障紀錄讀不到" if locked else "請先選儀表", id={"type": "exempt-add", "pid": pid},
                    n_clicks=0, className="pg-button", disabled=True),
        dcc.Store(id={"type": "exempt-meta", "pid": pid}, data={"locked": locked}),
    ], className="pg-toolbar"))
    return html.Div(parts)


def _workspace_deferred_panel(detail: dict, note, section, *, actor=None) -> html.Div:
    """套用線（資料管理套用的版本）在合併頁上方的畫法（L1 §2.2）：延後摘要、告警列（主因、偏高或偏低）、資料來源卡。
    使用版本區塊（``bound_panel``）整頁恰好一份：沒綁來源 → 在下方證據區（``_workspace_result``），這裡不畫；
    綁了來源（D2b）→ 證據區走即時資料流、不畫它，所以這裡畫一份。"""
    asset = detail.get("asset") or {}
    live = bool(asset.get("stream"))
    process = (detail.get("model_info") or {}).get("process") or {}
    name = asset.get("display_name") or process.get("display_name") or detail["process_id"]
    alarms = detail.get("alarms") or []
    from health_index.deploy.replay_workspace import OFFLINE_UNVERIFIED  # 與首頁同一個標示（不手寫）
    parts = [html.H2(name),
             html.P(f"這條線使用資料管理套用的版本（{OFFLINE_UNVERIFIED}）"
                    + ("；也綁了資料來源，下方是用這個套用版本即時評收進來的新資料的結果。" if live else
                       "；下方是這個使用版本的封存證據。"), className="pg-help"),
             _section("目前狀態", _realtime_view(detail.get("realtime") or {"unavailable": "（找不到此產線）"}))]
    if live:
        from frontend.replay_workspace import bound_panel
        parts += [bound_panel(detail["workspace_view"], detail["process_id"]), note]
    parts.append(_section("告警紀錄與偏移線索", html.Div([
        _alarm_history_view(alarms),
        html.P(_WORKSPACE_ALARM_NOTE, className="pg-help") if alarms and not live else None])))
    parts.append(quality_section(detail, actor=actor))  # A7：套用的線也有等料說明（沒綁來源時紀錄指到檢查報告）
    parts.append(section)
    return html.Div([x for x in parts if x is not None],
                    style={"border": "1px solid #e3e8ef", "borderRadius": "12px", "padding": "16px 18px",
                           "background": "#fff", "marginTop": "8px"})


def layout() -> list:
    """scr-fleet 內容殼（比照 batch_wizard：inline 掛入 demo_app，不走 _VIEWS）。L1：demo_app 在後面接上完整趨勢與逐段
    證據（原異常證據頁的元件），合成一頁。"""
    return [
        dcc.Store(id="fleet-line"),  # 目前選取的產線 process_id
        dcc.Store(id="fleet-detail-sig"),  # L1 §2.5：這條線的簽名（每 60 秒只讀簽名，變了才重畫摘要）
        dcc.Store(id="line-asset"),  # L2 §2.6：分頁列的燈號＝_fleet_detail 已算好的 asset（{pid, status, pending}）
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "flex-start"}, children=[
            html.Div([html.H3("產線頁", style={"margin": "0 0 4px", "fontWeight": 500}),
                      html.Div("上方是這條產線目前的狀態與待辦線索，下方是完整趨勢與逐段證據。",
                               style={"color": "#51607a", "fontSize": "14px"})]),
            html.Button("← 全部製程", id="btn-fleet-home", n_clicks=0,
                        style={"padding": "9px 18px", "borderRadius": "9px", "border": f"1px solid {_ACCENT}",
                               "cursor": "pointer", "background": "#fff", "color": _ACCENT, "fontWeight": 500}),
        ]),
        html.Div(id="fleet-next", className="pg-actions"),  # L1：下一條需要確認的產線
        html.Details([html.Summary("切換其他製程"), html.Div(id="fleet-metrics", style={"margin": "14px 0"})], className="pg-optional-tools"),
        # A8（b1）：「不檢查卡值的例外」標記／解除的結果（放在會重畫的 fleet-detail 之外：寫入後面板重畫不會洗掉；換線清空；
        # 表單在面板下方，結果寫入後自動捲到這裡＝wb.AUTOSCROLL_TARGETS）
        html.Div(id="fleet-exempt-feedback", role="status"),
        # L1 §2.5：真的有新資料要重畫時，舊內容半透明留著（不整塊消失）；半秒內畫完就不顯示轉圈
        dcc.Loading(html.Div(id="fleet-detail"), overlay_style={"visibility": "visible", "opacity": 0.6}, delay_show=500),
        # L3（§3.2）：告警列「看這個參數的趨勢」的面板（在 fleet-detail 外：摘要每分鐘依簽名重畫時不會被清掉；換線清空）
        dcc.Loading(html.Div(id="line-evidence", role="region", tabIndex=-1, **{"aria-label": "待辦的主因參數與趨勢"})),
        dcc.Store(id="line-evidence-pid"),  # L3 收尾：上面的面板是在哪一條線打開的（同一條線再寫 fleet-line 不清空）
    ]


def register(app, *, registry_path: str, models_dir: str, incidents_path: str, workspace_dir=None) -> None:
    """把產線總覽 callbacks 掛上 app（demo_app 呼叫，傳入單一真相的 registry 路徑）。"""
    from frontend import workbench as _wb  # 目前使用者的來源集中在 workbench.CURRENT_USER（G1 §1.2）

    @app.callback(Output("fleet-metrics", "children"), Output("fleet-next", "children"),
                  Input("screen", "data"), Input("fleet-line", "data"),
                  Input("registry-refresh", "data"), Input("events-refresh", "data"), Input("tick", "n_intervals"))
    def _fleet_metrics(screen, selected, _r, _e, _t):
        """「切換其他製程」清單（既有：每 tick 算全廠）＋ L1「下一條需要確認的產線」（同一份總覽、首頁同一個排序）。"""
        if screen not in _wb.LINE_SCREENS:  # 僅在本屏計算，避免每 tick 重評全廠
            return no_update, no_update
        ov = fleet_overview(registry_path, models_dir, incidents_path, workspace_dir=workspace_dir)
        from frontend import workbench as wb
        return [*wb.storage_notices(ov.get("storage")), *line_cards(ov, selected)], _next_line_view(ov, selected)

    @app.callback(Output("fleet-line", "data"), Output("bundle-store", "data", allow_duplicate=True),
                  Input({"type": "fleet-open", "pid": ALL}, "n_clicks"),
                  Input({"type": "fleet-next", "pid": ALL}, "n_clicks"),
                  State("bundle-store", "data"), prevent_initial_call=True)
    def _fleet_select(clicks, _next=None, bundle=None):
        """同頁換線（產線卡或「下一條需要確認的產線」）：一併換下方完整趨勢的 bundle；算出的 bundle 與目前相同就不寫
        （L1 §2.3：切回同一條線不重算）。"""
        t = ctx.triggered_id
        if not isinstance(t, dict) or not ctx.triggered[0].get("value"):
            return no_update, no_update
        new = line_bundle(registry_path, models_dir, workspace_dir, t["pid"])
        return t["pid"], (no_update if new == bundle else new)

    @app.callback(Output("fleet-detail-sig", "data"),
                  Input("tick", "n_intervals"), Input("fleet-line", "data"), Input("screen", "data"),
                  State("fleet-detail-sig", "data"), prevent_initial_call=True)
    def _fleet_tick(_t, pid, screen, last=None):
        """每 60 秒（L1 §2.5）：只讀這條線的簽名，與上次不同才寫（產線摘要才會重畫）。不在任何 dcc.Loading 裡、不鎖整頁。
        換線、進產線頁時也先算一次，讓之後的 tick 有基準（摘要本來就會因換線重畫；Dash 等這裡算完才畫一次）。"""
        if screen not in _wb.LINE_SCREENS or not pid:
            return no_update
        try:
            sig = line_signature(registry_path, incidents_path, workspace_dir, models_dir, pid)
        except Exception:  # noqa: BLE001 —— 簽名算不出來就不重畫（不影響已顯示的內容）
            return no_update
        return no_update if sig == last else sig

    @app.callback(Output("fleet-detail", "children"), Output("line-asset", "data"),
                  Input("fleet-line", "data"), Input("events-refresh", "data"), Input("fleet-detail-sig", "data"),
                  Input("screen", "data"), Input('registry-refresh', 'data'), Input("src-result", "data"),
                  State(*_wb.CURRENT_USER), prevent_initial_call=True)
    def _fleet_detail(pid, _e, _sig, screen, _r=None, src=None, actor=None):
        """產線頁上方（L1）：延後摘要、告警列、資料來源卡、模型資訊。tick 不再是 Input（改由 _fleet_tick 的簽名決定）。
        L2（§2.6）：另輸出 line-asset＝這條線已算好的燈號 {pid, status, pending}，給分頁列用（分頁列不另評分）。"""
        if screen not in _wb.LINE_SCREENS:
            return no_update, no_update
        if not pid:
            return html.Div("點上方任一產線 → 查看歷史健康記錄／告警歷史／模型資訊。",
                            style={"color": "#51607a", "background": "#f6f7f9", "padding": "14px",
                                   "borderRadius": "10px", "marginTop": "8px"}), None
        try:
            d = line_detail_data(registry_path, models_dir, incidents_path, pid, workspace_dir=workspace_dir,
                                 with_timeline=False)
        except Exception as e:  # 誠實降級，不吞錯
            return html.Div(f"❌ 載入產線失敗：{e}", style={"color": _BAD}), {"pid": pid, "status": None, "pending": False}
        a = d.get("asset") or {}
        return (detail_panel(d, source_result=src, actor=actor),
                {"pid": pid, "status": a.get("status"), "pending": bool(a.get("pending"))})
