"""batch-AVM 9 步建模精靈（INC-5，呈現殼）。

9 步：①挑製程+時間區間 → ②顯示區間內有資料的機台 → ③挑製程參數 → ④切批+修剪 Temporal（疊圖）
+勾選批次 → ⑤轉換 Indicator（[param×stat]，惰性計算+進度）→ ⑥DQI 資料品質/完整度 → ⑦建映射模型
→ ⑧選測試時間區間 → ⑨映射與監控結果（GSI/可信度 CP-band/隱性飄移，點擊下鑽粗→細）。

架構：本檔為**呈現殼**——計算全在已單元測試的 batch_avm/*（selection/quality/mapping）與
preprocess/batch_features；callback 為薄殼、核心為本檔可直呼的純函數（tests/test_batch_wizard.py）。
「轉換計算」採 **thread + dcc.Interval 輪詢**（使用者定案的輕量進度方案）；模型/評分等不可 JSON
物件放模組級快取、dcc.Store 只放 token。與現行 5 步精靈並存（Rule 3；驗證後汰換）。
呈現一律稱「可信度（CP-band）」，不得稱 RI。
"""

from __future__ import annotations

import itertools
import threading

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dcc, html, no_update
try:
    from frontend import workbench as wb
except ImportError:
    import workbench as wb

from health_index.adapters import registry
from health_index.batch_avm.attribution import domain_exit_attribution, y_event_attribution
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.batch_avm.quality import batch_quality_view, golden_eligibility
from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
from health_index.batch_avm.selection import cut_batches, machines_in_interval
from health_index.config import DEFAULT
from health_index.preprocess.batch_features import batch_indicator_matrix, batch_temporal_overlay, _trim_span
from health_index.preprocess.features import detect_steady_segments
from health_index.y_history import YHistoryMonitor

_ACCENT = "#4338ca"
_OK, _BAD = "#16a34a", "#dc2626"
_STATS_ALL = ("mean", "std", "min", "max", "range", "median", "count", "cv")
_META = ("batch", "start", "end", "len")

# 模組級快取（呈現層；不可 JSON 物件不入 dcc.Store，只存 token）
_token = itertools.count(1)
_DS: dict = {}      # dataset name → (ds, gt)
_CUT: dict = {}     # token → cut_batches 結果
_JOBS: dict = {}    # token → {progress, done, error, cells, xs_cols, xs}
_MODELS: dict = {}  # token → (BatchAvmModel, feat_cols)
_MODEL_META: dict = {}  # Frozen transformation and explicit baseline review.
_SCORES: dict = {}  # token → score_batches 結果 + meta


# ---------- 可測純函數（callback 薄殼呼叫） ----------

def load_dataset(name: str):
    """registry 建構 +（呈現層）快取；同名同參重複載入不重算。"""
    if name not in _DS:
        _DS[name] = registry.build(name)
    return _DS[name]


def do_cut(name: str, machine: str, start, end, batch_minutes: int) -> int:
    """切批並快取，回 token。"""
    ds, _ = load_dataset(name)
    res = cut_batches(ds.frame, ds.x_columns, machine=machine,
                      start=start or None, end=end or None, batch_minutes=int(batch_minutes))
    res["x_columns"] = list(ds.x_columns)
    res["dataset"] = name
    res["batch_minutes"] = int(batch_minutes)
    res["source_window"] = [start or None, end or None]
    res["timestamps"] = pd.to_datetime(ds.frame["timestamp"]).iloc[res["frame_positions"]].reset_index(drop=True)
    tok = next(_token)
    _CUT[tok] = res
    return tok


def overlay_figure(cut_tok: int, param: str, trim_pct: float) -> go.Figure:
    """④ 疊圖：全批 trace + 中位/分位帶（display-only resample）+ trim 區。"""
    c = _CUT[cut_tok]
    j = c["x_columns"].index(param)
    ov = batch_temporal_overlay(c["X"], c["spans"], param=j, trim_frac=trim_pct / 100.0, resample_n=100)
    fig = go.Figure()
    for tr in ov.traces:
        fig.add_scatter(x=tr["t"], y=tr["values"], mode="lines", line={"width": 1, "color": "rgba(67,56,202,0.25)"},
                        name=f"P{tr['batch'] + 1}", showlegend=False, hovertemplate=f"P{tr['batch'] + 1}<extra></extra>")
    if ov.median is not None:
        fig.add_scatter(x=ov.grid, y=ov.band_hi, mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=ov.grid, y=ov.band_lo, mode="lines", line={"width": 0}, fill="tonexty",
                        fillcolor="rgba(21,101,192,0.15)", name="10–90% 帶", showlegend=True)
        fig.add_scatter(x=ov.grid, y=ov.median, mode="lines", line={"width": 2, "color": "#1565c0"}, name="中位軌跡")
    fig.update_layout(height=300, margin={"l": 40, "r": 10, "t": 28, "b": 30},
                      title={"text": f"{param}：{len(c['spans'])} 批疊圖（批內進度 0–100%，已修剪頭尾 {trim_pct:.0f}%）",
                             "font": {"size": 13}}, xaxis={"title": "批內進度"}, yaxis={"title": param})
    return fig


def convert_cells(cut_tok: int, params: list, stats: list, trim_pct: float, progress_cb=None) -> dict:
    """⑤ 指標轉換核心：X*=[param×stat]（含進度回呼）。回 {cells, xs_cols, xs}。"""
    c = _CUT[cut_tok]
    cols = [p for p in c["x_columns"] if p in set(params)]
    Xsel = c["X"][:, [c["x_columns"].index(p) for p in cols]]
    xs = batch_indicator_matrix(Xsel, c["spans"], cols, stats=tuple(stats), trim_frac=trim_pct / 100.0)
    cells = []
    for i, p in enumerate(cols):
        for st in stats:
            col = f"{p}__{st}"
            cells.append({"param": p, "stat": st, "values": [None if not np.isfinite(v) else float(v)
                                                             for v in xs[col].to_numpy(dtype=float)]})
        if progress_cb:
            progress_cb(int((i + 1) / max(1, len(cols)) * 100))
    feat_cols = [cc for cc in xs.columns if cc not in _META]
    return {"cells": cells, "xs_cols": feat_cols, "xs": xs, "cut_tok": cut_tok,
            "transform": {"version": 1, "params": cols, "stats": list(stats), "trim_pct": float(trim_pct),
                          "batch_minutes": c["batch_minutes"], "dataset": c["dataset"], "machine": c["machine"]}}


def start_convert_job(cut_tok: int, params: list, stats: list, trim_pct: float) -> int:
    """⑤ 惰性計算：背景 thread 算、_JOBS 回報進度（dcc.Interval 輪詢）。"""
    tok = next(_token)
    _JOBS[tok] = {"progress": 0, "done": False, "error": None}

    def _run():
        try:
            out = convert_cells(cut_tok, params, stats, trim_pct,
                                progress_cb=lambda p: _JOBS[tok].__setitem__("progress", p))
            _JOBS[tok].update(out)
            _JOBS[tok]["done"] = True
        except Exception as e:  # 呈現層：錯誤進面板、不炸 server
            _JOBS[tok]["error"] = f"{type(e).__name__}: {e}"
            _JOBS[tok]["done"] = True

    threading.Thread(target=_run, daemon=True).start()
    return tok


def quality_view_for(cut_tok: int, golden_batches: list, stats: list, trim_pct: float, params=None) -> dict:
    """⑥ DQI：golden=④ 勾選批。"""
    c = _CUT[cut_tok]
    cols = [p for p in c["x_columns"] if params is None or p in params]
    return batch_quality_view(c["X"][:, [c["x_columns"].index(p) for p in cols]], c["y"], c["spans"], cols,
                              golden_batches=golden_batches if golden_batches else None,
                              stats=tuple(stats), trim_frac=trim_pct / 100.0)


def batch_review_rows(cut_tok: int, trim_pct: float) -> list[dict]:
    """Actual sample times, with the same X trim as the frozen training transform."""
    c = _CUT[cut_tok]
    rows = []
    for i, (s, e) in enumerate(c['spans']):
        a, b = _trim_span(s, e, float(trim_pct) / 100.0)
        rows.append(dict(batch=i, start=c['timestamps'].iloc[s].isoformat(),
                         end=c['timestamps'].iloc[e - 1].isoformat(),
                         x_start=c['timestamps'].iloc[a].isoformat() if b > a else None,
                         x_end=c['timestamps'].iloc[b - 1].isoformat() if b > a else None,
                         y=float(c['y'][i]) if np.isfinite(c['y'][i]) else None))
    return rows


def suggest_stable_batches(cut_tok: int, selected: list, params: list, trim_pct: float) -> dict:
    """Advisory SSD on each whole effective batch, never on held-out/future rows.

    cut_batches already separates grade/mode/campaign boundaries. Partial SSD
    spans do not change training spans or qualify the rest of a batch. No fallback.
    """
    c = _CUT[cut_tok]
    cols = [c['x_columns'].index(p) for p in params]
    if not cols:
        raise ValueError('請先選擇製程參數')
    suggested, excluded = [], {}
    for i in sorted(set(selected or [])):
        s, e = _trim_span(*c['spans'][i], float(trim_pct) / 100.0)
        X = c['X'][s:e][:, cols]
        if not np.isfinite(X).all():
            excluded[i] = '有效 X 含缺值或非有限值'
        elif len(X) < DEFAULT.seg_min_len:
            excluded[i] = f'有效 X 少於 {DEFAULT.seg_min_len} 筆，無法自動判穩'
        else:
            spans = detect_steady_segments(X, method='ssd')
            if (0, len(X)) in spans:
                suggested.append(i)
            else:
                excluded[i] = '未找到涵蓋整批有效 X 的平穩段（可能有趨勢、變點或凍結）'
    return dict(suggested=suggested, excluded=excluded)


def stable_batches_in_time(cut_tok: int, selected: list, start, end) -> list[int]:
    if not start or not end:
        raise ValueError('請填寫選取起訖時間')
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    if pd.isna(a) or pd.isna(b) or a > b:
        raise ValueError('選取起始時間不得晚於結束時間')
    rows = batch_review_rows(cut_tok, 0)
    return [i for i in sorted(set(selected or []))
            if a <= pd.Timestamp(rows[i]['start']) and pd.Timestamp(rows[i]['end']) <= b]


def quality_timeline_figure(cut_tok, param, trim_pct, selected, suggested, stable):
    """Display real timestamps; color only the exact X rows used by the model."""
    c = _CUT[cut_tok]
    col = c['x_columns'].index(param)
    fig = go.Figure()
    for label, indices, color, trimmed in (
        ('原始批次', range(len(c['spans'])), '#cbd5e1', False),
        ('基準候選有效 X', selected or [], '#64748b', True),
        ('自動平穩候選', suggested or [], '#2563eb', True),
        ('已確認穩態', stable or [], '#16a34a', True),
    ):
        xs, ys, batches = [], [], []
        for i in sorted(set(indices)):
            s, e = c['spans'][i]
            if trimmed:
                s, e = _trim_span(s, e, float(trim_pct) / 100.0)
            xs.extend(c['timestamps'].iloc[s:e].astype(str).tolist() + [None])
            ys.extend([float(v) if np.isfinite(v) else None for v in c['X'][s:e, col]] + [None])
            batches.extend([f'P{i + 1}'] * (e - s) + [None])
        fig.add_scatter(x=xs, y=ys, customdata=batches, name=label, mode='lines',
                        line=dict(color=color, width=2 if trimmed else 1), connectgaps=False,
                        hovertemplate='%{customdata}<br>%{x}<br>%{y:.4g}<extra>%{fullData.name}</extra>')
    fig.update_layout(height=350, margin=dict(l=44, r=12, t=15, b=30),
                      xaxis=dict(type='date', title='實際資料時間', rangeslider=dict(visible=True, thickness=.12)),
                      yaxis=dict(title=param), legend=dict(orientation='h', y=1.15),
                      uirevision=f'{cut_tok}:{param}:{trim_pct}')
    return fig


def fit_from_job(job_tok: int, cut_tok: int, golden_batches: list, *, stable_batches=None,
                 qualified_batches=None, review_note: str = "") -> int:
    """⑦ 建模：X*（⑤ 轉換結果）取 golden 批列 × 有限 y → fit，回 model token。

    Raises:
        ValueError: 轉換未完成、或 golden 批中有限 y 不足 2。
    """
    j = _JOBS.get(job_tok)
    if not j or not j.get("done") or j.get("error"):
        raise ValueError("請先完成 ⑤ 轉換計算")
    if j.get("cut_tok") != cut_tok:
        raise ValueError("轉換資料來源 source 與目前切批不一致，請重新轉換")
    c = _CUT[cut_tok]
    xs = j["xs"]
    feat_cols = j["xs_cols"]
    review = golden_eligibility(golden_batches, stable_batches, qualified_batches, c["y"])
    rows = review["eligible"]
    if len(rows) < 2 or not review_note.strip():
        raise ValueError("請分別確認至少兩批的穩態及品質合格，並填寫確認依據；未知不視為合格")
    Xg = xs[feat_cols].to_numpy(dtype=float)[rows]
    yg = c["y"][rows]
    ok = np.isfinite(yg)
    if int(ok.sum()) < 2:
        raise ValueError(f"golden 批有限 y 僅 {int(ok.sum())} 筆（<2），無法建映射模型")
    m = fit_batch_model(Xg[ok], yg[ok], columns=feat_cols)
    tok = next(_token)
    _MODELS[tok] = (m, feat_cols, Xg[ok], yg[ok])  # 存 golden (X*, y) 供殘差/G1 監控
    training_end = max(c["timestamps"].iloc[c["spans"][i][1] - 1] for i in rows)
    available_end = max(pd.Timestamp(c["y_available_at"][i]) for i in rows)
    _MODEL_META[tok] = {"transform": j["transform"].copy(), "review": review, "review_note": review_note.strip(),
                        "training_end": max(training_end, available_end).isoformat(),
                        "baseline": [batch_review_rows(cut_tok, j['transform']['trim_pct'])[i] for i in rows],
                        "source_window": c.get('source_window', [None, None]),
                        "selection": {"selected": list(golden_batches), "stable": list(stable_batches or []),
                                      "qualified": list(qualified_batches or [])}}
    return tok


def attribute_batch(model_tok: int, xstar_row) -> dict:
    """⑨ 下鑽歸因：G2（哪個參數推動 Ŷ）+ G3（哪個參數推出適用域）。正確性見 test_attribution。"""
    m = _MODELS[model_tok][0]
    return {"g2": y_event_attribution(m, xstar_row), "g3": domain_exit_attribution(m, xstar_row)}


def monitor_y_channel(model, gx_golden, gy_golden, test_xstar, test_y) -> dict:
    """⑨ Y 側監控：殘差漂移（G2 偵測線）+ 純 Y-vs-歷史（G1）。不足則誠實標 unavailable。"""
    out: dict = {"residual": None, "g1": None}
    ty = np.asarray(test_y, dtype=float)
    try:
        rm = fit_residual_monitor(model, gx_golden, gy_golden)
        rres = score_residuals(rm, model, test_xstar, ty)
        out["residual"] = {**rres["summary"], "null_kind": rres["null_kind"]}
    except ValueError as e:
        out["residual"] = {"unavailable": str(e)}
    gy = np.asarray(gy_golden, dtype=float)
    gy = gy[np.isfinite(gy)]
    if gy.size >= DEFAULT.g1_min_golden:
        out["g1"] = YHistoryMonitor().fit(gy).score(ty)["summary"]
    else:
        out["g1"] = {"unavailable": f"歷史 Y 僅 {gy.size} 筆（< {DEFAULT.g1_min_golden}）"}
    return out


def score_test_interval(name: str, machine: str, tstart, tend, batch_minutes: int,
                        model_tok: int, params: list, stats: list, trim_pct: float) -> int:
    """⑧→⑨ 測試區間切批 → X* → score_batches，回 score token。"""
    m, feat_cols, gx, gy = _MODELS[model_tok]
    meta = _MODEL_META[model_tok]
    requested = {"version": 1, "params": list(params), "stats": list(stats), "trim_pct": float(trim_pct),
                 "batch_minutes": int(batch_minutes), "dataset": name, "machine": machine}
    if requested != meta["transform"]:
        raise ValueError("測試前處理與建模時不一致（來源、機台、批長、參數、統計、trim 必須相同）")
    cut_tok = do_cut(name, machine, tstart, tend, batch_minutes)
    if _CUT[cut_tok]["timestamps"].iloc[0] <= pd.Timestamp(meta["training_end"]):
        raise ValueError("測試區間必須晚於訓練 training 區間，不能包含建模資料")
    out = convert_cells(cut_tok, params, stats, trim_pct)
    if list(out["xs_cols"]) != list(feat_cols):
        raise ValueError("測試區間的 X* 欄位與建模時不一致（參數/統計選擇需相同）")
    test_xstar = out["xs"][feat_cols].to_numpy(dtype=float)
    res = score_batches(m, test_xstar)
    c = _CUT[cut_tok]
    res["batch_start_times"] = c["batch_start_times"]
    res["y"] = [None if not np.isfinite(v) else float(v) for v in c["y"]]
    res["_model_tok"] = model_tok           # 供下鑽歸因（呈現層快取，不入 dcc.Store）
    res["_xstar"] = test_xstar
    res["test_request"] = {"test_start": tstart or None, "test_end": tend or None}
    res["test_batches"] = batch_review_rows(cut_tok, trim_pct)
    res["y_monitor"] = monitor_y_channel(m, gx, gy, test_xstar, c["y"])  # 殘差(G2)+G1
    tok = next(_token)
    _SCORES[tok] = res
    return tok


def guard_next(step: int, flags: dict) -> tuple[int, str]:
    """步進守門：缺前置就留在原步並回提示（UX 稽核：精靈要有 step guard）。"""
    need = {1: ("loaded", "請先按「載入資料」"), 2: ("machine", "請先選一台機台"),
            3: ("params", "請至少勾選一個製程參數"), 4: ("cut", "請先按「切批」"),
            5: ("converted", "請先完成「轉換計算」"), 6: ("quality_reviewed", "請分別確認穩態、品質合格與確認依據"),
            7: ("model", "請先按「建立模型」"),
            8: ("scored", "請先完成 ⑧ 的「評分」")}
    if step in need:
        key, msg = need[step]
        if not flags.get(key):
            return step, msg
    return min(step + 1, 9), ""


def score_figure(res: dict) -> go.Figure:
    """⑨ 每批監控圖：T²/limit 與 SPE/limit 比值（>1=超限）+ 異常標記；點擊下鑽。"""
    s = res["summary"]
    n = len(res["batches"])
    xs = list(range(1, n + 1))
    def ratios(key):
        limit = s[f'{key}_lim']
        return [b[key] / limit for b in res['batches']] if np.isfinite(limit) and limit > 0 else [None] * n
    t2r, sper = ratios('t2'), ratios('spe')
    colors = [_BAD if b["anomaly"] or b.get("g3_ad_alarm") else ("#718096" if b.get("g3_ad_alarm") is None else _OK)
              for b in res["batches"]]
    fig = go.Figure()
    fig.add_scatter(x=xs, y=t2r, mode="lines+markers", name="T²/限",
                    marker={"color": colors, "size": 9}, line={"color": "#94a3b8", "width": 1})
    fig.add_scatter(x=xs, y=sper, mode="lines+markers", name="SPE/限",
                    marker={"color": colors, "size": 9, "symbol": "diamond"}, line={"color": "#cbd5e1", "width": 1})
    fig.add_hline(y=1.0, line={"dash": "dash", "color": _BAD}, annotation_text="控制限")
    unavailable = [name for name, vals in (('T²', t2r), ('SPE', sper)) if all(v is None for v in vals)]
    if unavailable:
        fig.add_annotation(text='、'.join(unavailable) + ' 控制限為零或不可用，無法顯示比值；請查看原始統計量。',
                           xref='paper', yref='paper', x=0, y=1.12, showarrow=False, font=dict(color='#b45309'))
    fig.update_layout(height=320, margin={"l": 40, "r": 10, "t": 24, "b": 30},
                      xaxis={"title": "批次（時間序）"}, yaxis={"title": "統計量 / 控制限"},
                      legend={"orientation": "h"})
    return fig


# ---------- 版面 ----------

def _card(children):
    return html.Div(children, className="pg-panel")


def _bbtn(label, bid, primary=False, **kw):
    return html.Button(label, id=bid, n_clicks=0, className="pg-button primary" if primary else "pg-button", **kw)


_STEP_TITLES = ("① 選擇歷史資料", "② 選擇機台", "③ 選擇製程參數", "④ 設定批次範圍", "⑤ 計算每批特徵",
                "⑥ 確認合格基準", "⑦ 訓練品質模型", "⑧ 驗證後段資料", "⑨ 查看結果並保存")

_STEP_HELP = ("選擇歷史資料並載入。後續會預留較晚批次作測試。", "選一台機台，避免混用不同設備的基準。",
              "選擇要分析的製程參數；之後的模型與品質檢查使用相同參數。", "看疊圖選基準候選；保留後面的批次測試。",
              "將每批曲線整理成平均值、波動等特徵，讓模型可以學習。按「轉換計算」後等待完成。", "先檢查資料，再分別確認穩態與品質合格。兩者都確認才可納入基準。",
              "使用已確認的基準建立模型。這裡的批次模型供分析測試，尚未發布到現場。",
              "用模型沒學過的較晚資料，檢查品質預測與偏移；沿用訓練時的資料處理設定。", "先查看需確認的批次與模型限制，再按「保存分析並完成」保留報告。")


def result_summary(res, *, interactive=True):
    batches = res["batches"]
    ym = res.get("y_monitor") or {}
    cards = []
    for title, key in (("量測品質是否偏移 · G1", "g1"), ("X→Y 關係是否改變 · G2", "residual")):
        label, tone, action = wb.channel_status(ym.get(key))
        cards.append(html.Div([html.H4(title), html.Strong(label), html.Small(action)], className=f"pg-channel {tone}"))
    flagged = sum(bool(b.get("g3_ad_alarm")) for b in batches)
    unknown = sum(b.get("g3_ad_alarm") is None for b in batches)
    cards.append(html.Div([html.H4("預測適用域 · G3"), html.Strong(f"{flagged} 批需確認" if flagged else ("資料不足" if unknown else "未觸發")),
                            html.Small("查看超出適用域的批次與參數，先確認預測是否可採信。" if flagged
                                       else "補足基準量測後重新評估。" if unknown else "目前批次未觸發適用域告警。")],
                          className="pg-channel " + ("alarm" if flagged else "unknown" if unknown else "healthy")))
    risky = [f"P{i + 1}" for i, b in enumerate(batches) if b.get("anomaly") or b.get("g3_ad_alarm")]
    return html.Div([html.Div(cards, className="pg-channel-grid"),
                    wb.notice("下一步：查看需要確認的批次" if risky else "下一步：確認量測覆蓋與驗證限制",
                              "、".join(risky[:20]) + ("：點下方批次展開證據。" if interactive else "：對照下表的時間、量測與預測，核對當時紀錄。") if risky else "未觸發告警不代表量測已全部驗證；資料不足項目請先補足。",
                              "warning" if risky else "info"),
                    html.P(f"本次測試 {len(batches)} 批 · " + ("有預測可信帶" if res["summary"].get("cv_available")
                                                              else "量測不足，無預測可信帶"), className="pg-help")])


def layout() -> list:
    """batch-AVM 精靈畫面（掛在 demo_app 的 scr-batchwiz）。"""
    panels = [
        html.Div(id="bwp1", children=_card([
            html.H4(_STEP_TITLES[0], style={"margin": "0 0 8px"}),
            html.Div("選擇歷史資料。可先載入全部，第四步會預選前段作基準候選，留下後段測試。", className="pg-help"),
            html.Div(style={"display": "flex", "gap": "8px", "flexWrap": "wrap", "margin": "8px 0"}, children=[
                dcc.Dropdown(id="bw-dataset", value="tep_fleet", clearable=False, style={"width": "260px"},
                             options=[{"label": "TEP 多機台 fleet（示範）", "value": "tep_fleet"},
                                      {"label": "TEP（單機台）", "value": "tep"},
                                      {"label": "TEP 保時序", "value": "tep_tp"}]),
                dcc.Input(id="bw-start", type="text", placeholder="起（如 2026-03-01，可留空）", style={"width": "220px"}),
                dcc.Input(id="bw-end", type="text", placeholder="迄（不含，可留空）", style={"width": "220px"}),
                _bbtn("載入資料", "bw-load", primary=True),
            ]),
            html.Div(id="bw-msg1", style={"fontSize": "13px"}),
        ])),
        html.Div(id="bwp2", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[1], style={"margin": "0 0 8px"}),
            html.Div("選擇一台有生產資料的機台。不同機台需分別建立基準。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "8px"}),
            html.Div(dcc.RadioItems(id="bw-machine-radio", options=[], value=None), id="bw-machines"),
            html.Div(id="bw-msg2", style={"fontSize": "13px"}),
        ])),
        html.Div(id="bwp3", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[2], style={"margin": "0 0 8px"}),
            dcc.Checklist(id="bw-params", options=[], value=[], inline=True,
                          style={"fontSize": "13px", "maxHeight": "160px", "overflowY": "auto"}),
        ])),
        html.Div(id="bwp4", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[3], style={"margin": "0 0 8px"}),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "flexWrap": "wrap"}, children=[
                html.Span("每批時長（分鐘）", style={"fontSize": "13px"}),
                dcc.Input(id="bw-batchmin", type="number", value=60, min=1, style={"width": "90px"}),
                html.Span("修剪頭尾各 %", style={"fontSize": "13px", "marginLeft": "8px"}),
                dcc.Slider(id="bw-trim", min=0, max=20, step=1, value=5,
                           marks={0: "0", 5: "5", 10: "10", 20: "20"}),
                _bbtn("切批", "bw-cut", primary=True),
            ]),
            html.Div(id="bw-msg4", style={"fontSize": "13px", "margin": "6px 0"}),
            dcc.Dropdown(id="bw-ovparam", options=[], style={"width": "260px"}),
            dcc.Graph(id="bw-overlay", config={"displayModeBar": False}),
            html.Div("選擇基準候選批次（先預選前段；請對照紀錄排除異常／次級品）：", style={"fontSize": "13px", "margin": "6px 0"}),
            dcc.Checklist(id="bw-batches", options=[], value=[], inline=True,
                          style={"fontSize": "12px", "maxHeight": "120px", "overflowY": "auto"}),
        ])),
        html.Div(id="bwp5", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[4], style={"margin": "0 0 8px"}),
            html.Div("勾選需要的統計指標，再按「轉換計算」。完成後可切換指標查看批次差異。",
                     style={"fontSize": "13px", "color": "#51607a"}),
            dcc.Checklist(id="bw-stats", value=["mean", "std"], inline=True, style={"fontSize": "13px"},
                          options=[{"label": f" {s}", "value": s} for s in _STATS_ALL]),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "margin": "8px 0"}, children=[
                _bbtn("轉換計算", "bw-convert", primary=True),
                html.Div(id="bw-prog", style={"fontSize": "13px"}),
            ]),
            dcc.Interval(id="bw-poll", interval=500, disabled=True),
            dcc.Dropdown(id="bw-chart-stat", options=[], style={"width": "180px"}),
            html.Div(id="bw-runcharts"),
        ])),
        html.Div(id="bwp6", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[5], style={"margin": "0 0 8px"}),
            html.Div("先檢查資料，再核對哪些批次生產穩定、品質合格。沒有品質量測的批次不能直接當作正常。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            html.Details([
                html.Summary("資料檢查與品質合格有什麼不同？"),
                html.P("資料品質檢查（DQI）確認製程參數是否可用；平穩候選只是曲線較平穩的資料。兩者都不能取代檢驗或放行紀錄，仍須分別確認穩態與品質合格。"),
            ], className="pg-optional-tools pg-help"),
            _bbtn("自動檢查資料與尋找平穩候選", "bw-dqi-btn", primary=True),
            dcc.Loading(html.Div(id="bw-dqi-out", style={"marginTop": "8px"}), delay_show=0),
            html.Div(id="bw-auto-summary", className="pg-help", role="status"),
            _bbtn("確認並採用自動平穩候選", "bw-apply-auto"),
            html.H5("對照時間與曲線選取", style={"marginTop": "20px"}),
            html.P("灰線為原始資料，深灰為基準候選的有效 X，藍線為自動平穩候選，綠線為已確認穩態。可拖曳圖下時間軸縮小範圍。", className="pg-help"),
            dcc.Dropdown(id="bw-quality-param", options=[], clearable=False, placeholder="選擇要看的製程參數"),
            dcc.Graph(id="bw-quality-trend", config={"displayModeBar": False}),
            dcc.Dropdown(id="bw-review-batch", options=[], clearable=False, placeholder="查看批次的實際時間與量測"),
            html.Div(id="bw-review-detail", className="pg-help"),
            html.Div([
                dcc.Input(id="bw-select-start", type="text", placeholder="選取起：YYYY-MM-DD HH:MM"),
                dcc.Input(id="bw-select-end", type="text", placeholder="選取迄：YYYY-MM-DD HH:MM"),
                _bbtn("確認此時間內批次為穩態", "bw-apply-time"),
            ], className="pg-toolbar"),
            html.P("時間選取只納入完整落在起訖時間內的基準候選批次；也可在下方逐批調整。", className="pg-help"),
            html.Div(id="bw-selection-message", className="pg-inline-feedback", role="status"),
            html.Div("已確認為穩態的批次（依製程紀錄判定）："),
            dcc.Dropdown(id="bw-stable", options=[], value=[], multi=True),
            html.Div("已確認品質合格的批次（依檢驗或放行紀錄判定，DQI 通過不等於合格）："),
            dcc.Dropdown(id="bw-qualified", options=[], value=[], multi=True),
            dcc.Input(id="bw-review-note", type="text", placeholder="確認依據／紀錄編號與確認人", style={"width": "100%"}),
            _bbtn("已核對紀錄：確認所選穩態批次品質合格", "bw-confirm-quality"),
            html.P("此按鈕是你的人工確認；自動平穩與 DQI 均不會代替產品品質放行。", className="pg-help"),
            html.Div(id="bw-eligible-summary", className="pg-help", role="status"),
        ])),
        html.Div(id="bwp7", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[6], style={"margin": "0 0 8px"}),
            html.Div("只使用已確認穩態、品質合格且具有有效量測的基準批次。完成後查看模型限制，再進行歷史驗證。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            _bbtn("建立模型", "bw-fit", primary=True),
            html.Div(id="bw-fit-pending", className="pg-help", role="status"),
            dcc.Loading(html.Div(id="bw-fit-out", role="status", style={"marginTop": "8px", "fontSize": "13px"}), delay_show=0),
        ])),
        html.Div(id="bwp8", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[7], style={"margin": "0 0 8px"}),
            html.Div(style={"display": "flex", "gap": "8px", "flexWrap": "wrap"}, children=[
                dcc.Input(id="bw-tstart", type="text", placeholder="測試起（須晚於建模資料）", style={"width": "240px"}),
                dcc.Input(id="bw-tend", type="text", placeholder="測試迄（可留空）", style={"width": "200px"}),
                _bbtn("評分", "bw-score-btn", primary=True),
            ]),
            html.Div(id="bw-msg8", style={"fontSize": "13px", "marginTop": "6px"}),
            html.Div(id="bw-test-help", className="pg-help"),
            _bbtn("返回基準選取", "bw-back-golden"),
        ])),
        html.Div(id="bwp9", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[8], style={"margin": "0 0 8px"}),
            wb.notice('最後一步：保存這次分析', '先查看結果，再按頁尾「保存分析並完成」。模型、設定及驗證結果會保留，回「歷史分析」可再次查看；這不會啟動現場監控。'),
            dcc.Input(id='bw-analysis-name', type='text', placeholder='分析名稱（選填，如 A 產品回歸驗證）', maxLength=100),
            html.Div(id='bw-finish-message', role='status', className='pg-inline-feedback'),
            html.Div(id="bw-score-summary"),
            html.Label("選擇批次查看證據", htmlFor="bw-inspect"),
            dcc.Dropdown(id="bw-inspect", options=[], placeholder="評分後選擇批次", clearable=False),
            dcc.Graph(id="bw-scoregraph", config={"displayModeBar": False}),
            html.Div("點上圖任一批 → 展開該批細節（粗→細）", style={"fontSize": "12px", "color": "#51607a"}),
            html.Div(id="bw-detail", style={"marginTop": "8px"}),
        ])),
    ]
    return [
        dcc.Store(id="bw-step", data=1),
        dcc.Store(id="bw-q1"), dcc.Store(id="bw-machine"), dcc.Store(id="bw-cut-token"),
        dcc.Store(id="bw-job"), dcc.Store(id="bw-model"), dcc.Store(id="bw-score-token"),
        dcc.Store(id="bw-reviewed"),
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.Div([html.H2("訓練批次品質模型 · 逐步設定"),
                      html.P("自行挑選合格批次、調整每批特徵，再建立品質預測模型與驗證。", className="pg-help"),
                      html.P("完成後：模型與驗證報告保存在「歷史分析」，不會替換監控中的模型。", className="pg-help"),
                      wb.button('改用簡易批次訓練', 'bw-quick'),
                      html.Details([
                          html.Summary("查看流程與使用時機（原九步訓練）"),
                          html.P("這就是原本的九步批次訓練。左側依序帶你準備資料、確認合格基準、訓練模型，再用較晚資料驗證；最後按「保存分析並完成」保留結果。"),
                          html.P("需要逐批選取基準，或調整製程參數、批長、頭尾修剪與統計特徵時，使用此流程。不需逐項調整時，可改用簡易批次訓練。兩者不會自動互相帶入尚未保存的設定。"),
                      ], className="pg-optional-tools pg-help")]),
        ]),
        html.Div([html.Aside(html.Ol(id="bw-stepbar", className="pg-stepper")),
            html.Div([wb.notice("本步要完成什麼", html.Div(id="bw-step-help")), *panels,
                      html.Div(id="bw-navmsg", className="pg-inline-feedback", role="status"),
                      html.Div([_bbtn("上一步", "bw-prev"), html.Span(id="bw-next-hint", className="pg-form-help"),
                                _bbtn("下一步", "bw-next", primary=True)], className="pg-wizard-footer")],
                     className="pg-wizard-content")], className="pg-wizard-grid"),
    ]


# ---------- callbacks（薄殼） ----------

def register(app) -> None:
    """把精靈 callbacks 掛上 app（demo_app 呼叫）。"""

    @app.callback(Output("bw-q1", "data"), Output("bw-machines", "children"), Output("bw-msg1", "children"),
                  Output("bw-params", "options"), Output("bw-params", "value"), Output("bw-ovparam", "options"),
                  Input("bw-load", "n_clicks"),
                  State("bw-dataset", "value"), State("bw-start", "value"), State("bw-end", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("load"))
    def _bw_load(_, name, start, end):
        try:
            ds, _gt = load_dataset(name)
            ms = machines_in_interval(ds.frame, start=start or None, end=end or None)
            if not ms:
                return None, dcc.RadioItems(id="bw-machine-radio", options=[], value=None), "此時間區間無資料，請調整起迄時間後重新載入。", [], [], []
            radio = dcc.RadioItems(
                id="bw-machine-radio", value=ms[0]["machine"],
                options=[{"label": f" {m['machine']}｜{m['n_rows']} 筆｜Y {m['n_y']} 筆｜{m['first'][:10]}~{m['last'][:10]}",
                          "value": m["machine"]} for m in ms],
                style={"fontSize": "13px"})
            popt = [{"label": f" {c}", "value": c} for c in ds.x_columns]
            oopt = [{"label": c, "value": c} for c in ds.x_columns]
            return ({"name": name, "start": start, "end": end}, radio,
                    f"已載入 {len(ms)} 台機台。可用期間 {ds.frame['timestamp'].min()} 至 {ds.frame['timestamp'].max()}。下一步選機台。", popt, list(ds.x_columns), oopt)
        except Exception as e:
            return None, dcc.RadioItems(id="bw-machine-radio", options=[], value=None), f"無法載入：{e}。請確認來源與時間後重試。", [], [], []

    @app.callback(Output("bw-machine", "data"), Input("bw-machine-radio", "value"), prevent_initial_call=True)
    def _bw_machine(v):
        return v

    @app.callback(Output("bw-stable", "options"), Output("bw-qualified", "options"),
                  Output("bw-stable", "value"), Output("bw-qualified", "value"), Output("bw-review-note", "value"),
                  Output('bw-selection-message', 'children'),
                  Input("bw-cut-token", "data"), Input("bw-batches", "value"), Input("bw-trim", "value"))
    def _bw_review_options(tok, selected, trim):
        rows = batch_review_rows(tok, float(trim or 0)) if tok in _CUT else []
        opts = [{"label": f"P{i + 1}｜{rows[i]['start'].replace('T', ' ')} ～ {rows[i]['end'].replace('T', ' ')}"
                          + ('｜有 Y' if rows[i]['y'] is not None else '｜未量測'), "value": i} for i in (selected or [])] if rows else []
        return opts, opts, [], [], "", ""

    @app.callback(Output('bw-quality-param', 'options'), Output('bw-quality-param', 'value'),
                  Output('bw-review-batch', 'options'), Output('bw-review-batch', 'value'),
                  Output('bw-select-start', 'value'), Output('bw-select-end', 'value'),
                  Input('bw-cut-token', 'data'), Input('bw-batches', 'value'), State('bw-params', 'value'))
    def _bw_review_controls(tok, selected, params):
        if tok not in _CUT or not selected:
            return [], None, [], None, '', ''
        rows = batch_review_rows(tok, 0)
        indices = sorted(set(selected))
        opts = [{'label': f"P{i+1}｜{rows[i]['start'].replace('T', ' ')}", 'value': i} for i in indices]
        return ([{'label': p, 'value': p} for p in params], params[0] if params else None, opts, indices[0],
                rows[indices[0]]['start'].replace('T', ' '), rows[indices[-1]]['end'].replace('T', ' '))

    @app.callback(Output('bw-quality-trend', 'figure'), Output('bw-review-detail', 'children'),
                  Output('bw-auto-summary', 'children'), Input('bw-cut-token', 'data'),
                  Input('bw-quality-param', 'value'), Input('bw-review-batch', 'value'),
                  Input('bw-trim', 'value'), Input('bw-batches', 'value'), Input('bw-stable', 'value'),
                  Input('bw-reviewed', 'data'))
    def _bw_review_preview(tok, param, batch, trim, selected, stable, reviewed):
        if tok not in _CUT or not param:
            return go.Figure(), '請先完成切批。', '請先執行自動檢查。'
        reviewed = reviewed if (reviewed or {}).get('cut') == tok else {}
        suggested = reviewed.get('suggested', [])
        fig = quality_timeline_figure(tok, param, float(trim or 0), selected, suggested, stable)
        rows = batch_review_rows(tok, float(trim or 0))
        row = rows[batch] if isinstance(batch, int) and 0 <= batch < len(rows) else None
        detail = (f"P{batch+1}｜原批 {row['start']} ～ {row['end']}；有效 X {row['x_start']} ～ {row['x_end']}；"
                  + (f"整批量測 Y 平均 {row['y']:.4g}" if row['y'] is not None else '本批未量測 Y')) if row else '請選批次查看實際範圍。'
        if row:
            fig.add_vrect(x0=row['start'], x1=row['end'], fillcolor='#2563eb', opacity=.08, line_width=1)
        message = (f"自動找到 {len(suggested)} 批平穩候選（僅限第四步的基準候選）。請對照曲線與紀錄確認後採用。"
                   if suggested else '未找到可自動選取的整批平穩候選；請查看原因、調整批長或依製程紀錄手動確認。') if reviewed else '請先執行自動檢查。'
        if row and reviewed.get('excluded'):
            reason = reviewed['excluded'].get(str(batch), reviewed['excluded'].get(batch))
            if reason:
                detail += f'；未自動建議：{reason}'
        return fig, detail, message

    @app.callback(Output('bw-stable', 'value', allow_duplicate=True), Output('bw-qualified', 'value', allow_duplicate=True),
                  Output('bw-selection-message', 'children', allow_duplicate=True),
                  Input('bw-apply-auto', 'n_clicks'), Input('bw-apply-time', 'n_clicks'), Input('bw-confirm-quality', 'n_clicks'),
                  State('bw-cut-token', 'data'), State('bw-batches', 'value'), State('bw-reviewed', 'data'),
                  State('bw-select-start', 'value'), State('bw-select-end', 'value'),
                  State('bw-stable', 'value'), State('bw-review-note', 'value'), prevent_initial_call=True)
    def _bw_apply_review(_a, _t, _q, tok, selected, reviewed, start, end, stable, note):
        if not ctx.triggered[0].get('value'):
            return no_update, no_update, no_update
        try:
            if tok not in _CUT:
                raise ValueError('請先完成切批')
            if ctx.triggered_id == 'bw-confirm-quality':
                if not (note or '').strip():
                    raise ValueError('請先填寫確認依據／紀錄編號與確認人，再按人工品質確認')
                confirmed = sorted(set(selected or []) & set(stable or []))
                if not confirmed:
                    raise ValueError('請先選取並確認穩態批次')
                return no_update, confirmed, f'已依你填寫的紀錄確認 {len(confirmed)} 批品質合格；無 Y 的批次仍不納入建模。'
            if ctx.triggered_id == 'bw-apply-auto':
                if (reviewed or {}).get('cut') != tok:
                    raise ValueError('請先執行目前資料的自動檢查')
                chosen = sorted(set(reviewed.get('suggested', [])) & set(selected or []))
                if not chosen:
                    raise ValueError('沒有可自動採用的候選；請對照曲線後手動確認')
            else:
                chosen = stable_batches_in_time(tok, selected or [], start, end)
                if not chosen:
                    raise ValueError('此時間範圍沒有完整的基準候選批次，請調整起訖時間')
            return chosen, no_update, f'已選取 {len(chosen)} 批為確認穩態；請繼續核對品質紀錄。'
        except (ValueError, TypeError) as exc:
            return no_update, no_update, str(exc)

    @app.callback(Output("bw-cut-token", "data"), Output("bw-msg4", "children"),
                  Output("bw-batches", "options"), Output("bw-batches", "value"), Output("bw-ovparam", "value"),
                  Input("bw-cut", "n_clicks"),
                  State("bw-q1", "data"), State("bw-machine", "data"), State("bw-batchmin", "value"),
                  State("bw-params", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("cut"))
    def _bw_cut(_, q1, machine, bmin, params):
        try:
            tok = do_cut(q1["name"], machine, q1.get("start"), q1.get("end"), bmin)
            c = _CUT[tok]
            opts = [{"label": f" P{i + 1}（{t[:16]}）", "value": i} for i, t in enumerate(c["batch_start_times"])]
            msg = (f"✓ 切出 {len(c['spans'])} 批（每批 {bmin} 分鐘；丟棄不完整尾批 {c['n_dropped_partial']}）；"
                   f"Y 覆蓋 {int(np.isfinite(c['y']).sum())}/{len(c['y'])} 批")
            ovp = (params or c["x_columns"])[0]
            n_reference = min(len(opts), max(2, int(len(opts) * .6)))
            return tok, msg + "。先預選前 60% 作候選，請對照紀錄調整；其餘保留測試。", opts, [o["value"] for o in opts[:n_reference]], ovp
        except Exception as e:
            return None, f"無法切批：{e}。請確認已載入資料並選好機台。", [], [], None

    @app.callback(Output("bw-overlay", "figure"),
                  Input("bw-ovparam", "value"), Input("bw-trim", "value"), Input("bw-cut-token", "data"),
                  prevent_initial_call=True)
    def _bw_overlay(param, trim, tok):
        if not tok or not param:
            return no_update
        return overlay_figure(tok, param, float(trim or 0))

    @app.callback(Output("bw-job", "data"), Output("bw-poll", "disabled"), Output("bw-chart-stat", "options"),
                  Output("bw-chart-stat", "value"),
                  Input("bw-convert", "n_clicks"),
                  State("bw-cut-token", "data"), State("bw-params", "value"), State("bw-stats", "value"),
                  State("bw-trim", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("bw_convert"))  # G1 §1.1：只鎖按下那一下（背景計算照 bw-prog）
    def _bw_convert(_, tok, params, stats, trim):
        if not tok or not params or not stats:
            return None, True, [], None
        job = start_convert_job(tok, params, stats, float(trim or 0))
        return job, False, [{"label": s, "value": s} for s in stats], stats[0]

    @app.callback(Output("bw-prog", "children"), Output("bw-poll", "disabled", allow_duplicate=True),
                  Output("bw-runcharts", "children"),
                  Input("bw-poll", "n_intervals"), Input("bw-chart-stat", "value"),
                  State("bw-job", "data"),
                  prevent_initial_call=True)
    def _bw_poll(_n, chart_stat, job):
        j = _JOBS.get(job or -1)
        if not j:
            return no_update, no_update, no_update
        if j.get("error"):
            return f"⛔ {j['error']}", True, no_update
        if not j["done"]:
            return f"計算中… {j['progress']}%", False, no_update
        cells = [c for c in j["cells"] if c["stat"] == (chart_stat or "mean")]
        shown = cells[:12]
        charts = []
        for c in shown:
            xs_axis = list(range(1, len(c["values"]) + 1))
            f = go.Figure(go.Scatter(x=xs_axis, y=c["values"], mode="lines+markers", marker={"size": 5}))
            f.update_layout(height=120, margin={"l": 34, "r": 6, "t": 22, "b": 18},
                            title={"text": f"{c['param']}__{c['stat']}", "font": {"size": 11}},
                            xaxis={"visible": False}, yaxis={"tickfont": {"size": 9}})
            charts.append(dcc.Graph(figure=f, config={"displayModeBar": False}))
        note = (f"共 {len(j['cells'])} 張（param×stat）已計算；此頁顯示 {chart_stat} 前 {len(shown)} 張，"
                f"其餘以上方下拉切換") if len(j["cells"]) > len(shown) else f"共 {len(j['cells'])} 張已計算"
        grid = html.Div([html.Div(f"✓ 轉換完成。{note}", style={"fontSize": "12px", "color": "#51607a"}),
                         html.Div(charts, className="pg-grid",
                                  style={"display": "grid", "gridTemplateColumns": "repeat(3,1fr)", "gap": "6px"})])
        return "✓ 100%", True, grid

    @app.callback(Output("bw-dqi-out", "children"), Output("bw-reviewed", "data"),
                  Input("bw-dqi-btn", "n_clicks"),
                  State("bw-cut-token", "data"), State("bw-batches", "value"),
                  State("bw-stats", "value"), State("bw-trim", "value"), State("bw-params", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("dqi"))
    def _bw_dqi(_, tok, golden, stats, trim, params):
        if not tok:
            return "請先在第四步切批。", None
        try:
            v = quality_view_for(tok, golden or [], stats or ["mean", "std"], float(trim or 0), params=params)
            suggestion = suggest_stable_batches(tok, golden or [], params or [], float(trim or 0))
        except Exception as exc:
            return f"資料檢查未完成：{exc}", None
        s = v["summary"]
        badges = html.Div(style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "fontSize": "13px"}, children=[
            html.Span(f"批數 {s['n_batches']}"),
            html.Span(f"Y 覆蓋 {s['n_y_present']}/{s['n_batches']}（{s['y_coverage']:.0%}）"),
            html.Span("量測總數達到可信帶樣本門檻；仍須確認合格基準數" if s["y_enough_for_mapping"] else "量測總數不足可信帶門檻",
                      style={"color": _OK if s["y_enough_for_mapping"] else "#b45309"}),
            html.Span("DQI 已計算" if s["dqi_available"] else "DQI 無法計算（基準批不足或特徵不可用）"),
        ])
        warn = html.Div([html.Div(f"⚠ {w}", style={"color": "#b45309", "fontSize": "12px"}) for w in s["warnings"]])
        head = ["批", "n", "批長異常", "DQI 超限", "Y", "Y 界外", "Y 卡值"]
        rows = [html.Tr([html.Th(h, style={"textAlign": "left", "padding": "2px 8px"}) for h in head])]
        for b in v["per_batch"]:
            mark = lambda f: "—" if f is None else ("⚠" if f else "✓")
            rows.append(html.Tr([
                html.Td(f"P{b['batch'] + 1}", style={"padding": "2px 8px"}), html.Td(b["n"]),
                html.Td(mark(b["n_out_of_family"])), html.Td(mark(b["dqi_x_over"])),
                html.Td("✓" if b["y_present"] else "未量測"),
                html.Td(mark(b["y_out_of_bounds"])), html.Td(mark(b["y_stuck"])),
            ], style={"fontSize": "12px"}))
        return html.Div([badges, warn, html.Div(html.Table(rows), className="pg-quality-table")]), {"cut": tok, **suggestion}

    @app.callback(Output("bw-model", "data"), Output("bw-fit-out", "children"),
                  Input("bw-fit", "n_clicks"),
                  State("bw-job", "data"), State("bw-cut-token", "data"), State("bw-batches", "value"),
                  State("bw-stable", "value"), State("bw-qualified", "value"), State("bw-review-note", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("fit") + [
                      (Output('bw-fit-pending', 'children'), '正在建立映射模型與檢查可信帶，請稍候…', ''),
                      (Output('bw-fit', 'children'), '建模中…', '建立模型'),
                  ])
    def _bw_fit(_, job, tok, golden, stable, qualified, note):
        try:
            mtok = fit_from_job(job, tok, golden or [], stable_batches=stable, qualified_batches=qualified,
                                review_note=note or "")
            m, feat_cols, _gx, _gy = _MODELS[mtok]
            info = [html.Div(f"✓ 模型建立完成：{('PLS（高維共線）' if m.mapping_kind == 'pls' else 'GPR（小維度非線性）')}"
                             f"，特徵 {len(feat_cols)} 欄、golden {m.n_golden_} 批", style={"color": _OK}),
                    # 最壞覆蓋依建模批數與折數算（AF1，Theorem 4）；無條件捨去，底線不往上進位；
                    # 批數不能被折數整除時是近似 → 寫「約」並明講真正的底線可能更低（統計驗證者推得 K=5、
                    # n<49 時最多高估約 9 個百分點，NOT VERIFIED；不寫「偏高」，免得被讀成覆蓋更高）；
                    # 理論值的前提（可交換）一併寫出
                    html.Div((f"✓ 可信帶：CV+（誠實最壞覆蓋{'約' if m.cv_.coverage_floor_is_approx else ''} "
                              f"≥{int(np.floor(m.cv_.coverage_floor * 100 + 1e-9))}%，依建模批數與折數計算"
                              + ("；批數不能被折數整除，這是近似值，批數少時真正的底線可能更低"
                                 if m.cv_.coverage_floor_is_approx else "")
                              + "）（批與批可交換時的理論值；前後批相關或製程有變化時，實際可能更低）"
                              if m.cv_.available
                              else "⚠ golden 批的有效 Y 不足 CV+ 門檻——Ŷ 無可信帶，僅點預測"),
                             style={"color": "#0f172a" if m.cv_.available else "#b45309"})]
            if m.reduced_:
                info.append(html.Div(f"⚠ X* 高維小 n：已預投影至 {m.r_} 維（批次下鑽歸因暫不可用）"
                                     + ("；且變異匱乏（degraded），建議增加 golden 批" if m.degraded_ else ""),
                            style={"color": "#b45309"}))
            if m.mspc_.spe_lim_ == 0:
                info.append(wb.notice('SPE 殘差監控限制', '此模型的 SPE 控制限為零，無法呈現 SPE／控制限比值。仍可查看 T² 與品質預測，請增加基準資料及確認特徵變異。', 'warning'))
            info.append(html.P('建模已完成，請按下方「前往測試區間 →」。', className='pg-help'))
            return mtok, html.Div(info)
        except Exception as e:
            return None, wb.notice("建模未完成", str(e), "warning")

    @app.callback(Output("bw-score-token", "data"), Output("bw-msg8", "children"),
                  Output("bw-score-summary", "children"), Output("bw-scoregraph", "figure"),
                  Input("bw-score-btn", "n_clicks"),
                  State("bw-q1", "data"), State("bw-machine", "data"), State("bw-tstart", "value"),
                  State("bw-tend", "value"), State("bw-batchmin", "value"), State("bw-model", "data"),
                  State("bw-params", "value"), State("bw-stats", "value"), State("bw-trim", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("score"))
    def _bw_score(_, q1, machine, ts, te, bmin, mtok, params, stats, trim):
        try:
            stok = score_test_interval(q1["name"], machine, ts or None, te or None, bmin, mtok,
                                       params, stats, float(trim or 0))
            res = _SCORES[stok]
            cards = result_summary(res)
            return stok, "✓ 評分完成", cards, score_figure(res)
        except Exception as e:
            return None, f"評分未完成：{e}", "請完成評分後查看結果。", go.Figure()

    @app.callback(Output("bw-detail", "children"),
                  Input("bw-scoregraph", "clickData"), Input("bw-inspect", "value"), State("bw-score-token", "data"),
                  prevent_initial_call=True)
    def _bw_detail(click, selected, stok):
        if stok not in _SCORES:
            return ""
        if ctx.triggered_id == "bw-scoregraph" and click:
            i = int(click["points"][0]["x"]) - 1
        elif selected is not None:
            i = int(selected)
        else:
            return ""
        res = _SCORES[stok]
        if not 0 <= i < len(res["batches"]):
            return ""
        b = res["batches"][i]
        s = res["summary"]
        y_obs = res["y"][i] if i < len(res.get("y", [])) else None
        band = (f"[{b['band_lo']:.3f}, {b['band_hi']:.3f}]" if b["band_lo"] is not None else "—（無帶）")
        attr = attribute_batch(res["_model_tok"], res["_xstar"][i])  # G2 敏感度歸因（Y 事件）
        g2 = attr["g2"]
        g2_cause = (f"{g2['top_param']}（推動 Ŷ {g2['delta_yhat']:+.3f}）" if g2["reliable"]
                    else "⚠ X* 離域，Ŷ 敏感度歸因不可信")
        # G3 正式 AD（leverage + 宣告 Ŷ 範圍，取代 T²/SPE 代理；ad_ 無則 None）
        if b.get("g3_ad_alarm") is None:
            g3_cause = "—（AD 未建：golden Y 範圍退化）"
        elif b["g3_ad_alarm"]:
            g3_cause = f"⚠ {b['g3_ad_top']}（{b['g3_ad_reason']}；leverage {b['leverage']:.3f}）"
        else:
            g3_cause = f"域內未觸發（leverage {b['leverage']:.3f}，Ŷ 在範圍）"
        rows = [("時間", res["batch_start_times"][i][:16]),
                ("Ŷ（虛擬量測）", f"{b['yhat']:.3f}　可信帶 {band}"),
                ("實際 Y", f"{y_obs:.3f}" if y_obs is not None and np.isfinite(y_obs) else "未量測"),
                ("T² / 限", f"{b['t2']:.2f} / {s['t2_lim']:.2f}" + ("　⚠ 超限" if b["t2_over"] else "")),
                ("SPE / 限", f"{b['spe']:.2f} / {s['spe_lim']:.2f}" + ("　⚠ 超限" if b["spe_over"] else "")),
                ("GSI", f"{b['gsi']:.2f}"),
                ("X 參數範圍（T²/SPE）", "域內；預測仍須對照下列適用域及可信帶" if b["yhat_reliable"] else "超出建模範圍，先確認預測是否可採信"),
                ("G2 哪個參數推動 Ŷ", g2_cause),
                ("G3 哪個參數推出域", g3_cause)]
        return _card([html.Div(f"批 P{i + 1} 細節", style={"fontWeight": 500, "marginBottom": "6px"}),
                      html.Table([html.Tr([html.Td(k, style={"color": "#51607a", "padding": "2px 10px 2px 0"}),
                                           html.Td(v)]) for k, v in rows], style={"fontSize": "13px"})])

    @app.callback(Output("bw-step", "data"), Output("bw-navmsg", "children"),
                  Input("bw-next", "n_clicks"), Input("bw-prev", "n_clicks"), Input("bw-back-golden", "n_clicks"),
                  State("bw-step", "data"), State("bw-q1", "data"), State("bw-machine", "data"),
                  State("bw-params", "value"), State("bw-cut-token", "data"), State("bw-job", "data"),
                  State("bw-model", "data"), State("bw-score-token", "data"),
                  State("bw-stable", "value"), State("bw-qualified", "value"), State("bw-review-note", "value"),
                  State("bw-reviewed", "data"), State('bw-batches', 'value'),
                  prevent_initial_call=True)
    def _bw_nav(_n, _p, _g, step, q1, machine, params, cut, job, model, score, stable, qualified, note, reviewed, selected):
        if ctx.triggered_id == "bw-back-golden":
            return 4, "請調整基準候選批次，保留較晚資料供測試。"
        if ctx.triggered_id == "bw-prev":
            return max(1, (step or 1) - 1), ""
        j = _JOBS.get(job or -1)
        eligible = golden_eligibility(selected or [], stable, qualified, _CUT[cut]["y"])["eligible"] if cut in _CUT else []
        flags = {"loaded": bool(q1), "machine": bool(machine), "params": bool(params), "cut": cut in _CUT,
                 "converted": bool(j and j.get("done") and not j.get("error")),
                 "quality_reviewed": bool(len(eligible) >= 2 and (note or "").strip() and (reviewed or {}).get("cut") == cut),
                 "model": model in _MODELS, "scored": score in _SCORES}
        return guard_next(step or 1, flags)

    @app.callback([Output(f"bwp{i}", "style") for i in range(1, 10)] + [Output("bw-stepbar", "children"),
                  Output("bw-step-help", "children"), Output("bw-prev", "disabled"), Output("bw-next", "disabled"),
                  Output("bw-next", "children"), Output("bw-next-hint", "children")],
                  Input("bw-step", "data"), Input('bw-model', 'data'), Input('bw-score-token', 'data'))
    def _bw_panels(step, model, score=None):
        step = step or 1
        styles = [{"display": "block"} if i == step else {"display": "none"} for i in range(1, 10)]
        bar = [html.Li([html.Span("✓" if i < step else str(i), className="pg-step-dot"), t[2:]],
                       className="current" if i == step else "done" if i < step else "",
                       **{"aria-current": "step" if i == step else "false"}) for i, t in enumerate(_STEP_TITLES, 1)]
        ready = model in _MODELS
        scored = score in _SCORES and _SCORES[score].get('_model_tok') == model
        label = '前往測試區間 →' if step == 7 and ready else ('保存分析並完成' if step == 9 else '下一步 →')
        hint = '請先按「建立模型」，完成後即可繼續。' if step == 7 and not ready else f'步驟 {step} / 9'
        return (*styles, bar, _STEP_HELP[step - 1], step == 1, (step == 9 and not scored) or (step == 7 and not ready), label, hint)

    @app.callback(Output("bw-eligible-summary", "children"), Input("bw-cut-token", "data"),
                  Input("bw-batches", "value"), Input("bw-stable", "value"), Input("bw-qualified", "value"))
    def _eligibility(tok, selected, stable, qualified):
        if tok not in _CUT:
            return "請先完成切批與資料轉換。"
        review = golden_eligibility(selected or [], stable, qualified, _CUT[tok]["y"])
        n = len(review["eligible"])
        return f"目前真正可納入基準：{n} 批（候選 ∩ 穩態 ∩ 品質合格 ∩ 有量測）。至少需 2 批；可信帶可能需要更多。"

    @app.callback(Output("bw-inspect", "options"), Output("bw-inspect", "value"), Input("bw-score-token", "data"))
    def _inspection_choices(stok):
        if stok not in _SCORES:
            return [], None
        batches = _SCORES[stok]["batches"]
        options = [{"label": f"P{i + 1} · " + ("需要確認" if b.get("anomaly") or b.get("g3_ad_alarm") else "查看證據"), "value": i}
                   for i, b in enumerate(batches)]
        first = next((i for i, b in enumerate(batches) if b.get("anomaly") or b.get("g3_ad_alarm")), 0)
        return options, first if options else None

    @app.callback(Output("bw-tstart", "value"), Output("bw-test-help", "children"), Input("bw-model", "data"))
    def _test_start(model):
        if model not in _MODEL_META:
            return None, "建模完成後，這裡會帶入最早可測試時間。"
        meta = _MODEL_META[model]
        transform = meta["transform"]
        ds, _ = load_dataset(transform["dataset"])
        times = pd.to_datetime(ds.frame["timestamp"])
        future = times[times > pd.Timestamp(meta["training_end"])]
        if future.empty:
            return None, "沒有較晚資料可測試。請按「返回基準選取」減少基準批次，或重新載入更多歷史資料。"
        return future.iloc[0].isoformat(), f"測試資料必須晚於 {meta['training_end']}。已帶入下一個可用時間；仍須確認所選機台有資料。"

    @app.callback(Output("bw-navmsg", "children", allow_duplicate=True),
                  [Input(id, "data") for id in ("bw-q1", "bw-cut-token", "bw-job", "bw-reviewed", "bw-model", "bw-score-token")],
                  prevent_initial_call=True)
    def _clear_navigation_message(*_):
        return ""

    # Each stage only invalidates downstream outputs: a DAG, never a callback cycle.
    def invalidate_stage(inputs, outputs):
        @app.callback([Output(id, prop, allow_duplicate=True) for id, prop, _ in outputs],
                      [Input(id, prop) for id, prop in inputs], prevent_initial_call=True)
        def clear_stage(*values):
            return tuple(value() if callable(value) else value for _, _, value in outputs)

    invalidate_stage([(id, "value") for id in ("bw-dataset", "bw-start", "bw-end")],
                     [("bw-q1", "data", None)])
    invalidate_stage([("bw-q1", "data"), ("bw-machine", "data"), ("bw-params", "value"), ("bw-batchmin", "value")],
                     [("bw-cut-token", "data", None), ("bw-overlay", "figure", go.Figure),
                      ("bw-msg4", "children", "資料設定已更新，請重新切批。")])
    invalidate_stage([("bw-cut-token", "data"), ("bw-trim", "value"), ("bw-stats", "value")],
                     [("bw-job", "data", None), ("bw-runcharts", "children", ""),
                      ("bw-prog", "children", "請按「轉換計算」。")])
    invalidate_stage([("bw-job", "data"), ("bw-batches", "value")],
                     [("bw-reviewed", "data", None), ("bw-dqi-out", "children", "請檢查目前資料的 DQI／完整度。")])
    invalidate_stage([("bw-reviewed", "data"), ("bw-stable", "value"), ("bw-qualified", "value"), ("bw-review-note", "value")],
                     [("bw-model", "data", None), ("bw-fit-out", "children", "請使用目前確認的基準建立模型。")])
    invalidate_stage([("bw-model", "data"), ("bw-tstart", "value"), ("bw-tend", "value")],
                     [("bw-score-token", "data", None), ("bw-score-summary", "children", "請以目前設定完成評分。"),
                      ("bw-msg8", "children", "測試設定已更新，請按「評分」。"),
                      ("bw-scoregraph", "figure", go.Figure), ("bw-detail", "children", "")])
