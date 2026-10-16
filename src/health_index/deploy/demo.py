"""線上模擬 demo 的可測 orchestration（4 步流程的邏輯核心；UI 殼只呼叫本層）。

四步（docs/plans/deployment_plan.md §7）：選定資料範圍 → 建立模型 → 確認模擬資料 → 查看健康指標。
本層回傳**可序列化** dict（UI 框架無關、可單元測試）；UI（Dash）只負責呈現。

瓶子優先：資料源用公開資料集（registry），PI 為 stub。
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import warnings

import numpy as np

from ..adapters import registry
from ..config import DEFAULT
from ..health import HealthIndex
from ..interface import GRADE_LABEL, TIMESTAMP, Y_VALUE
from ..y_health import YHealthIndex
from .acceptance import acceptance_from_dataset
from .alarms import build_alarm_event
from .assets import AssetStore, RollbackStale, rollback_target
from .bundle import build_bundle, load, save
from .episodes import direction_of, incident_episodes
from .events import _SEVERITY_RANK, IncidentStore, closed_by_text, history_lines, severity_of
from . import activation
from . import policy as _policy
from . import validity as _validity
from . import reentry as _reentry
from .roi import estimate_roi
from .runner import RunnerState, WindowScore, poll_once, resolve_persistence_k, run_replay
from .sources import (SEG_SHORT_GAP, SEG_STOP, FrameSource, segment_ids, segment_starts, stop_gap_conflict,
                      stop_gap_conflict_message, suggest_stop_gap_minutes)


# demo 精靈只呈現 **CSTR 相關**資料集（TEP 含 CSTR 反應器 + 品質 Y），減少非專業使用者的稽核干擾（依使用者指示）。
# synthetic / ccpp / steel / uci 等仍註冊於 registry.available() 供測試/驗證使用，只是不列入 demo UI。
_DEMO_DATASETS = ("tep_tp", "tep")


def available_datasets() -> list[str]:
    """demo 精靈可選的資料集：**只列 CSTR 相關**（TEP 變體）以減少非專業使用者干擾。

    其餘資料集（synthetic/ccpp/steel/uci…）仍在 ``registry.available()`` 供測試與離線驗證，
    不列入本清單。以交集回傳（未註冊者自動略過，graceful）。
    """
    avail = set(registry.available())
    return [d for d in _DEMO_DATASETS if d in avail]


def demo_data_ready() -> bool:
    """示範資料（TEP）的檔案在不在（TF-2 (d)）：與 ``registry.build`` 讀檔同一個路徑（``tep.DEFAULT_DIR``，相對於
    啟動資料夾）、同一組檔名；只看檔案在不在，不讀內容（Rule 6）。試用包沒有示範資料（依授權不上傳）。"""
    from ..adapters import tep
    return all(os.path.isfile(os.path.join(tep.DEFAULT_DIR, f + ".mat")) for f in {p[0] for p in tep._PLAN})


def _segments(gt) -> list[dict]:
    return [{"start": s.start, "end": s.end, "label": s.label} for s in gt.segments]


def dataset_overview(name: str, **build_kwargs) -> dict:
    """步驟1：資料集概覽——列數/維度/分段/golden 建議範圍（供使用者選定資料範圍）。"""
    ds, gt = registry.build(name, **build_kwargs)
    gm = np.asarray(gt.golden_mask)
    gidx = np.flatnonzero(gm)
    golden_range = [int(gidx[0]), int(gidx[-1] + 1)] if gidx.size else None
    return {
        "dataset": name,
        "n_rows": int(len(ds.frame)),
        "n_features": int(len(gt.x_columns)),
        "x_columns": list(gt.x_columns),
        "segments": _segments(gt),
        "golden_suggested": golden_range,  # 真值建議；UI 可讓使用者覆寫或選 'auto'
        "has_labeled_drift": bool(gt.drift_mask is not None),
    }


def dataset_preview(name: str, *, max_points: int = 500, **build_kwargs) -> dict:
    """步驟2 視覺化：資料的「標準化偏離度」時間線（每列 z-score 後的 RMS，越高＝越偏離全域平均）+ campaign
    分段 + 真值 golden 建議。供前端畫預覽圖讓使用者「看著選 golden」（非健康指標，僅選段輔助）。

    長資料集降採樣為 ≤max_points 個分箱均值（保互動）。確定性，無模型 fit（golden 尚未選，避免雞生蛋）。
    """
    ds, gt = registry.build(name, **build_kwargs)
    fr = ds.frame
    cols = list(gt.x_columns)
    X = fr[cols].to_numpy(dtype=float)
    mu = np.nanmean(X, axis=0)
    sd = np.nanstd(X, axis=0)
    sd[sd == 0] = 1.0
    z = (X - mu) / sd
    dev = np.sqrt(np.nanmean(z * z, axis=1))  # 每列偏離度（sigma 單位 RMS）；揭露暫態/位移
    n = len(dev)
    if n > max_points:  # 分箱均值降採樣
        edges = np.linspace(0, n, max_points + 1).astype(int)
        xs, vs = [], []
        for b in range(max_points):
            s, e = int(edges[b]), int(edges[b + 1])
            if e > s:
                xs.append((s + e) // 2)
                vs.append(round(float(np.nanmean(dev[s:e])), 3))
    else:
        xs = list(range(n))
        vs = [round(float(v), 3) for v in dev]
    ts_col = fr[TIMESTAMP] if TIMESTAMP in fr.columns else None
    xt = [str(ts_col.iloc[i]) for i in xs] if ts_col is not None else None
    gm = np.asarray(gt.golden_mask)
    gidx = np.flatnonzero(gm)
    segs = [{"id": s.id, "start": s.start, "end": s.end, "label": s.label} for s in gt.segments]
    return {
        "name": name, "n_rows": n, "series_x": xs, "series_v": vs, "series_t": xt,
        "segments": segs, "golden_suggested": [int(gidx[0]), int(gidx[-1] + 1)] if gidx.size else None,
    }


def golden_arg_from_spec(name: str, spec, *, window: int | None = None, features=None, **build_kwargs):
    """UI golden 規格 → ``build_and_save_model`` 接受的引數（接出後端 _resolve_golden 既有能力）。

    spec：``"auto"``（穩定優先）| ``"auto_long"``（長度優先，2026-10 第三步 3b；回 bool mask）| ``(s,e)``/``[s,e]`` |
    ``{"range":[s,e]}`` | ``{"segments":[seg_id,...]}``（多段/非連續）。

    自家資料（``ws-``，2026-10 P1-7，監控設計 §5.2、D-9）：自動建議改由 ``workspace_datasets.auto_golden`` 只在最早一段
    夠長的乾淨資料內找（回 bool mask；需要的長度依 window，沒給用預設窗長）；正常基準段必須連續，不提供勾選生產批次。
    示範資料不看 window，行為不變。

    features（TF-2 (f)）：第①關勾選的參數（None＝全部）。自家資料的自動建議只看這些參數（取消勾選一直不動的參數後，
    自動建議才找得到段）；示範資料不看，行為不變。
    """
    from . import workspace_datasets as _wsd
    if _wsd.is_own(name):
        if spec in ("auto", "auto_long"):
            return _wsd.auto_golden(name, "long" if spec == "auto_long" else "stable", window=window, features=features)
        if isinstance(spec, dict) and "segments" in spec:
            raise ValueError("自家資料的正常基準段必須是同一產品、同一生產段、連續不中斷的一段，不提供勾選生產批次；"
                             "請用自動建議或自選連續區間。")
    if spec == "auto":
        return "auto"
    if spec == "auto_long":  # 長度優先：同一組變點、同一套乾淨準則，往後接相鄰同產品的平穩區段（不跨產品）
        from ..adapters.dataframe import _auto_select_golden

        ds, gt = registry.build(name, **build_kwargs)
        x_arr = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)
        labels = ds.frame[GRADE_LABEL].to_numpy() if GRADE_LABEL in ds.frame.columns else None
        return np.asarray(_auto_select_golden(x_arr, config=DEFAULT, stacklevel=3, prefer="long", labels=labels))
    if isinstance(spec, dict) and "segments" in spec:
        ds, gt = registry.build(name, **build_kwargs)
        n = len(ds.frame)
        mask = np.zeros(n, dtype=bool)
        by_id = {s.id: s for s in gt.segments}
        for sid in spec["segments"]:
            seg = by_id.get(int(sid))
            if seg is not None:
                mask[seg.start : seg.end] = True
        if not mask.any():
            raise ValueError("未勾選任何有效 campaign 作為 golden")
        return mask
    if isinstance(spec, dict) and "range" in spec:
        return (int(spec["range"][0]), int(spec["range"][1]))
    if isinstance(spec, (list, tuple)) and len(spec) == 2:
        return (int(spec[0]), int(spec[1]))
    raise ValueError(f"非法 golden 規格: {spec!r}")


def fwer_preview(name: str, golden_spec, window: int | None, features: list[str] | None = None, *,
                 policy: dict | None = None, **build_kwargs) -> dict:
    """第②關「試算加強檢查會不會開」（2026-10 第三步 3b）：與建模相同的選段、建模方式（3e：整段建模或前後各半，
    ``acceptance.plan_fit``）、擬合與 D1 判定（``acceptance.fwer_preview``，同一段程式），不驗收、不存檔。
    policy＝目前的判斷規則快照（None→預設值）。"""
    from .acceptance import fwer_preview as _preview

    policy = _policy.snapshot(None) if policy is None else policy
    garg = golden_arg_from_spec(name, golden_spec, window=window, features=features, **build_kwargs)
    return _preview(name, golden=garg, window=window, policy=policy, features=features, **build_kwargs)


def fit_plan_preview(name: str, golden_spec, window: int | None, features: list[str] | None = None, *,
                     policy: dict | None = None, **build_kwargs) -> dict:
    """第②關「建模方式」預告（2026-10 第三步 3e）：與建模同一個 ``acceptance.plan_fit``（只看真值標記與時間分段，
    不擬合）。回傳驗收紀錄同格式的 ``fit_plan``。policy＝目前的判斷規則快照（停機門檻；None→預設值）。
    golden_spec 也可以是已解析好的 bool 選段 mask（第②關自動建議已算出的選段，避免再跑一次自動選段；Rule 6）。"""
    from .acceptance import fit_plan_preview as _plan

    policy = _policy.snapshot(None) if policy is None else policy
    garg = (np.asarray(golden_spec, dtype=bool) if isinstance(golden_spec, np.ndarray)
            else golden_arg_from_spec(name, golden_spec, window=window, features=features, **build_kwargs))
    return _plan(name, golden=garg, window=window, policy=policy, features=features, **build_kwargs)


def resolve_golden_runs(name: str, spec, *, window: int | None = None, features=None, **build_kwargs) -> dict:
    """把 golden 規格解析為連續區間 runs（供前端預覽疊圖）+ 選取樣本數。auto 走變點切段。
    window：自家資料的自動建議需要的長度依窗長（P1-7）；示範資料不看。"""
    from ..adapters.dataframe import _resolve_golden

    arg = golden_arg_from_spec(name, spec, window=window, features=features, **build_kwargs)
    ds, gt = registry.build(name, **build_kwargs)
    n = len(ds.frame)
    x_arr = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)
    m = np.asarray(_resolve_golden(arg, n, x_arr=x_arr, config=DEFAULT))
    runs, i = [], 0
    while i < n:
        if m[i]:
            j = i
            while j < n and m[j]:
                j += 1
            runs.append([int(i), int(j)])
            i = j
        else:
            i += 1
    return {"runs": runs, "n_selected": int(m.sum())}


def _mask_runs(m) -> list[list[int]]:
    """bool mask → 連續區間 runs（全域索引）。"""
    m = np.asarray(m, dtype=bool)
    n = len(m)
    runs, i = [], 0
    while i < n:
        if m[i]:
            j = i
            while j < n and m[j]:
                j += 1
            runs.append([int(i), int(j)])
            i = j
        else:
            i += 1
    return runs


def _downsample_traces(X: np.ndarray, qs: int, qe: int, cols: list, max_points: int) -> dict:
    """query 區 [qs,qe) 逐參數降採樣序列（分箱均值；保互動）。回傳 {param: {x:[全域 idx], v:[值]}}。"""
    seg = X[qs:qe]
    length = qe - qs
    if length <= max_points:
        xs = list(range(qs, qe))
        return {c: {"x": xs, "v": [round(float(v), 4) for v in seg[:, j]]} for j, c in enumerate(cols)}
    edges = np.linspace(0, length, max_points + 1).astype(int)
    xs = [int(qs + (edges[b] + edges[b + 1]) // 2) for b in range(max_points) if edges[b + 1] > edges[b]]
    out = {}
    for j, c in enumerate(cols):
        vs = [round(float(np.mean(seg[int(edges[b]):int(edges[b + 1]), j])), 4)
              for b in range(max_points) if edges[b + 1] > edges[b]]
        out[c] = {"x": xs, "v": vs}
    return out


def _round_cell(c: dict) -> dict:
    """偏離 cell JSON 安全化：NaN→None（JSON 無 NaN）、四捨五入。"""
    z, p = c["z"], c["p_raw"]
    return {
        "seg_index": int(c["seg_index"]), "param": c["param"], "stat": c["stat"],
        "seg_global": c.get("seg_global"), "obs": round(float(c["obs"]), 4),
        "z": None if np.isnan(z) else round(float(z), 3),
        "p_raw": None if np.isnan(p) else round(float(p), 4),
        "significant_holm": bool(c["significant_holm"]),
    }


def segment_view(
    name: str,
    *,
    method: str | None = None,
    features: list[str] | None = None,
    golden=None,
    query=None,
    stats: list[str] | None = None,
    max_points: int = 400,
    **build_kwargs,
) -> dict:
    """特徵建構層 UI endpoint（**獨立於主路徑**）：穩態段定義 + [參數×統計] 偏離視圖。

    **可解釋/品質溝通視圖，非偵測器告警**（紅隊 v2，is_advisory=True）：隱性飄移主訊號仍是
    ``score_timeline`` 的 L2 SPE。本函式為**唯一**觸碰 ``preprocess.features`` 的 demo 出口；主路徑函式
    （``score_timeline``/``window_detail``）不得呼叫本函式或 features（結構不變式，test 鎖）。

    跨 grade 閘（§4）：golden＝資料集 golden_mask（或使用者選段）、query＝drift 段（無則後半，warn）——
    皆同 golden grade 內比較，不跨 grade pool。

    Args:
        name: 資料集。method: 段定義 ``trim``/``ssd``（None→config.seg_method）。features: 參數子集（None→全）。
        golden: golden 規格（'auto'/(s,e)/{segments|range}/mask；None→真值 golden_mask）。
        query: 比較區 (s,e)（None→drift 段；無 drift→後半）。stats: 統計量子集（None→config.seg_statistics）。

    Returns:
        可序列化 dict：method/params/stats、golden runs、query 段（全域）、feature_table、
        drift.cells（依 |z| 排序、Holm 顯著旗標、chance_band、is_advisory）、逐參數 traces、誠實揭露 note。
    """
    from ..adapters.dataframe import _resolve_golden
    from ..preprocess.features import detect_steady_segments, segment_drift_view, segment_statistics

    ds, gt = registry.build(name, **build_kwargs)
    fr = ds.frame
    n = len(fr)
    cols = list(gt.x_columns)
    if features:
        cols = [c for c in cols if c in features]
        if not cols:
            raise ValueError(f"未選到有效參數；可用: {list(gt.x_columns)}")
    X = fr[cols].to_numpy(dtype=float)
    meth = method or DEFAULT.seg_method
    stat_list = list(stats) if stats else list(DEFAULT.seg_statistics)

    # golden 區（pooled steady 樣本）——block-bootstrap null 抽窗來源
    garg = golden_arg_from_spec(name, golden, **build_kwargs) if golden is not None else gt.golden_mask
    gmask = np.asarray(_resolve_golden(garg, n, x_arr=fr[cols].to_numpy(dtype=float), config=DEFAULT))
    golden_X = X[gmask]

    # query 區（連續 (qs,qe)）：指定 > drift 段 > 後半（fallback warn）
    if query is not None:
        qs, qe = int(query[0]), int(query[1])
    elif gt.drift_mask is not None and np.asarray(gt.drift_mask).any():
        di = np.flatnonzero(np.asarray(gt.drift_mask))
        qs, qe = int(di.min()), int(di.max() + 1)
    else:
        qs, qe = n // 2, n
        warnings.warn(
            "segment_view：無 drift 標記且未指定 query → 取後半段為比較區（僅示意）。", RuntimeWarning, stacklevel=2
        )
    query_X = X[qs:qe]

    qsegs = detect_steady_segments(query_X, method=meth)
    gsegs = detect_steady_segments(golden_X, method=meth)  # 顯示 golden 如何被切（drift view 用 raw 窗、非此段）
    feat_df = segment_statistics(query_X, qsegs, cols, stats=stat_list)
    view = segment_drift_view(golden_X, query_X, qsegs, cols, stats=stat_list)

    qseg_global = [[qs + s, qs + e] for s, e in qsegs]
    feat_records = []
    for rec in feat_df.to_dict("records"):
        rec = dict(rec)
        rec["seg_index"], rec["seg_len"] = int(rec["seg_index"]), int(rec["seg_len"])
        rec["seg_start"], rec["seg_end"] = int(rec["seg_start"]) + qs, int(rec["seg_end"]) + qs
        feat_records.append(rec)
    cells = []
    for c in view["cells"]:
        cc = dict(c)
        cc["seg_global"] = qseg_global[c["seg_index"]] if c["seg_index"] < len(qseg_global) else None
        cells.append(cc)
    cells.sort(key=lambda c: (bool(np.isnan(c["z"])), -abs(c["z"]) if not np.isnan(c["z"]) else 0.0))
    n_sig = int(sum(bool(c["significant_holm"]) for c in cells))

    return {
        "dataset": name, "method": meth, "params": cols, "stats": stat_list,
        "golden": {"runs": _mask_runs(gmask), "n": int(gmask.sum())},
        "query": {"start": qs, "end": qe, "segments": qseg_global, "n_segments": len(qsegs)},
        "golden_segments_local": [[int(s), int(e)] for s, e in gsegs],
        "feature_table": feat_records,
        "drift": {
            "cells": [_round_cell(c) for c in cells],
            "n_comparisons": int(view["n_comparisons"]),
            "chance_band_z": round(float(view["chance_band_z"]), 3),
            "is_advisory": True,
            "n_significant": n_sig,
        },
        "traces": _downsample_traces(X, qs, qe, cols, max_points),
        "note": (
            "此為**可解釋視圖、非告警**：逐參數段統計對保邊際型隱性飄移天生鈍，主訊號仍看健康指標(L2 SPE)。"
            f"已對 {int(view['n_comparisons'])} 個[參數×統計]做 Holm 校正（雜訊帶 z≈{round(float(view['chance_band_z']), 2)}）。"
        ),
    }


def build_and_save_model(
    name: str,
    *,
    golden=None,
    models_dir: str = "models",
    created_at: str,
    product: str | None = None,
    features: list[str] | None = None,
    window: int | None = None,
    **build_kwargs,
) -> dict:
    """步驟2：以選定 golden 範圍建模 → bundle → 存檔。回傳 bundle 路徑與指紋摘要。

    Args:
        name: 資料集名。
        golden: golden 範圍——(start,end) | bool mask | float比例 | 'auto'（None→用真值 golden_mask）。
        models_dir: bundle 存放目錄（自動建立）。
        created_at: 建模時間字串（git 時間權威；UI 由呼叫端提供）。
        product: 模型/產品識別（None→用 name）。
        features: 監控特徵子集（None→全用）。存入 bundle.x_columns，scoring 自動只用這些欄（≥2，PCA 需求）。
        window: 部署評分窗長（A20）→ 存入 bundle.window 作單一真相；下鑽/匯出/總覽燈預設讀此。None→不設（消費端預設）。

    Returns:
        {bundle_path, product, golden_range, fingerprint_hi, n_golden, x_columns, window}。
    """
    ds, gt = registry.build(name, **build_kwargs)
    cols = list(gt.x_columns)
    if features:  # 特徵子集：保資料集原欄序，只取選定欄（≥2）
        sel = [c for c in cols if c in features]
        if len(sel) < 2:
            raise ValueError(f"監控特徵至少需 2 個（選到 {len(sel)}）；可用: {cols}")
        cols = sel
    fr = ds.frame
    if golden is None:
        gm = np.asarray(gt.golden_mask)
    else:  # 使用者選 (start,end) / 'auto' / 比例 → 重用 from_frame 的 golden 解析
        from ..adapters.dataframe import _resolve_golden

        gm = _resolve_golden(golden, len(fr), x_arr=fr[cols].to_numpy(dtype=float), config=DEFAULT)
    Xg = fr.loc[gm, cols].to_numpy(dtype=float)
    hi = HealthIndex().fit(Xg)
    # C2：有軟量測 Y 時一併 fit YHealthIndex 存入 bundle（供 demo 顯示 Ŷ + Y-confirmed 可信度）。
    # 閘 n>p（非僅 ≥2）：避免退化軟測量（紅隊 RT2：n≤p 時 GPR/PLS 過擬合→band=0、has_y_health 過度承諾）。
    y_health = None
    if Y_VALUE in fr.columns:
        yg = fr.loc[gm, Y_VALUE].to_numpy(dtype=float)
        if int(np.isfinite(yg).sum()) >= max(2, Xg.shape[1] + 1):
            try:
                y_health = YHealthIndex().fit(Xg, yg)
            except (ValueError, RuntimeError) as e:  # 訓練不足/常數X等 → 無 Y 健康；warn surface 不靜默（Rule 12）
                warnings.warn(f"YHealthIndex fit 失敗（{e}）→ bundle 無 Y 健康", RuntimeWarning, stacklevel=2)
                y_health = None
    bundle = build_bundle(product or name, hi, cols, golden=Xg, created_at=created_at, y_health=y_health,
                          window=window, compute_fwer=False)
    bundle.training_rows = np.flatnonzero(gm).tolist()
    os.makedirs(models_dir, exist_ok=True)
    path = os.path.join(models_dir, f"{product or name}.joblib")
    save(bundle, path)
    gidx = np.flatnonzero(np.asarray(gm))
    return {
        "bundle_path": path,
        "product": bundle.product,
        "golden_range": [int(gidx[0]), int(gidx[-1] + 1)] if gidx.size else None,
        "fingerprint_hi": float(bundle.fingerprint_hi),
        "n_golden": int(len(Xg)),
        "has_y_health": bundle.y_health is not None,  # 有軟量測→demo 可顯示 Ŷ + Y-confirmed 可信度
        "x_columns": list(cols),  # 實際監控的特徵子集（供前端顯示「監控 7/10 參數」）
        "window": bundle.window,  # A20：存入的評分窗長（單一真相）
    }


def replay_preview(name: str, *, window: int = 60, **build_kwargs) -> dict:
    """步驟3：確認將被重放的模擬資料——列數/分段/預估窗數（讓使用者確認再跑）。"""
    ds, gt = registry.build(name, **build_kwargs)
    n = len(ds.frame)
    return {
        "dataset": name,
        "n_rows": int(n),
        "window": int(window),
        "n_windows_est": int(max(0, n // window)),
        "segments": _segments(gt),
        "has_labeled_drift": bool(gt.drift_mask is not None),
    }


GAP_WARN_FRAC = 0.2  # 暫定：因停機不評分的窗超過可評分窗的這個比例就警告（未經現場標定）
_EXCLUDED_ZH = {"different_product": "其他產品", "product_change": "跨換線", "time_gap": "因資料中斷（停機）",
                "stop_gap_not_above_sampling": "因停機門檻不大於取樣間隔（不是真的停機）",
                "nonsteady": "非穩態（換線過渡／維修）"}
# nonsteady（2026-10 P1-7，D-10）只在資料有 mode 欄時才出現在 n_excluded_by_reason（示範資料的時間線逐位不變）
_EXCLUDED_ORDER = ("different_product", "nonsteady", "product_change", "time_gap", "stop_gap_not_above_sampling")


def default_stop_gap_minutes() -> float:
    """停機門檻的全系統出廠預設值（不讀設定檔）。只供沒有工作區的舊單元測試路徑參考；正式程式碼評某一條線一律經
    ``policy.resolve``／``policy.effective`` 取該線的值（P1-0；T9 靜態檢查限制呼叫處）。"""
    return _policy.resolve(None, "stop_gap_minutes", None)["value"]


def sample_seconds(name: str, **build_kwargs) -> float | None:
    """資料的取樣間隔（秒）：精靈第③關把每段筆數換算成時間用（P1-M4 收尾）。自家資料用匯入時宣告的取樣間隔；示範資料
    用時間欄同一產品段相鄰列時間差的中位數——門檻 0 時 ``stop_gap_conflict`` 回傳的就是它（與停機判斷同一算法，
    不另算一套）。沒有時間欄或讀不到回 None（畫面就不換算）。"""
    from . import workspace_datasets as _wsd
    if _wsd.is_own(name):
        every = (_wsd.snapshot_info(name) or {}).get("sample_seconds")
        return float(every) if every else None
    ds, _gt = registry.build(name, **build_kwargs)
    return stop_gap_conflict(ds.frame, stop_gap_minutes=0.0)


def _require_stop_gap(value) -> float:
    """必填的停機門檻（P1-0 addendum ③）：傳 None 直接拋 TypeError，不再默默用預設 30 分鐘。"""
    if value is None:
        raise TypeError("stop_gap_minutes 必須明確給這條線的停機門檻（policy.resolve），不接受 None")
    return float(value)


def line_stop_gap(registry_path: str, data_dir, pid: str) -> dict:
    """畫面只有 pid 時（異常證據、CSV、設定頁聚焦）取這條線的停機門檻（P1-0 §3.3）。

    ``AssetStore(registry).get_process(pid)`` → ``policy.resolve``；回傳 ``{value, source, line_name, line}``。
    找不到這條線 → ValueError（不猜成全系統值）；登錄或設定檔損壞 → 原樣拋出。"""
    try:
        p = AssetStore(registry_path).get_process(pid)
    except KeyError:
        raise ValueError(f"製程登錄裡找不到這條線（{pid}），無法判斷它的停機門檻；這次不評分。") from None
    line = _policy.line_ref(p)
    eff = _policy.resolve(data_dir, "stop_gap_minutes", line)
    return {"value": eff["value"], "source": eff["source"], "line_name": p.get("display_name"), "line": line}


def set_line_policy(registry_path: str, data_dir, pid: str, key: str, value, *, by: str, reason: str,
                    expected_version: int) -> dict:
    """畫面儲存某條線的設定（P1-0 §2.6）：登錄查得到、未刪除、有建立時間才寫；value=None＝改回全系統預設。

    登錄讀不到 → RegistryUnreadable 原樣拋出（不猜）；找不到或已刪除 → ValueError。回傳 ``policy.update_line`` 的結果。"""
    try:
        p = AssetStore(registry_path).get_process(pid)
    except KeyError:
        raise ValueError(f"製程登錄裡找不到這條線（{pid}），未修改。") from None
    if p.get("deleted"):
        raise ValueError(f"「{p.get('display_name')}」已刪除，不能修改它的設定（還原後才能修改）。")
    return _policy.update_line(data_dir, key, _policy.line_ref(p), value, by=by, reason=reason,
                               expected_version=expected_version)


def stop_gap_precheck(dataset: str, eff: dict, *, line_name: str | None, pid: str | None) -> dict | None:
    """精靈用（P1-0 §3.4）：這份資料在這個停機門檻下會不會「門檻不大於取樣間隔」。只讀資料，不寫檔。

    eff＝``policy.effective``／``resolve`` 的結果（全新線＝全系統預設）。衝突回
    ``{sample_seconds, suggest, message, stop_gap_minutes, source, pid, line_name}``（完整版訊息），否則 None。"""
    ds, _gt = registry.build(dataset)
    gap = float(eff["value"])
    cadence = stop_gap_conflict(ds.frame, stop_gap_minutes=gap)
    if cadence is None:
        return None
    return {"sample_seconds": cadence, "suggest": suggest_stop_gap_minutes(cadence), "stop_gap_minutes": gap,
            "source": eff.get("source"), "pid": pid, "line_name": line_name,
            "message": stop_gap_conflict_message(cadence, gap, source=eff.get("source"), line_name=line_name)}


def _timeline_scope(bundle, frame, window: int, stop_gap_minutes: float) -> dict:
    """舊時間線與首頁燈號的分段（2026-10 P0-8）：換產品／機台、停機（缺口 ≥ 停機門檻）分段；非模型產品的列段號 -1。

    模型適用產品取 bundle 凍結的訓練列（``training_rows``），不用回播時的 ``gt.golden_mask``：換了 ground-truth
    標籤也不能改變模型的判定。**只適用舊登錄模型**（``training_rows`` 是 ``ds.frame`` 的列號）；工作區候選模型存的是
    原始檔案列號，語義不同，不得套用（它們不走這條路徑）。未記錄訓練列、沒有產品欄或列號超出範圍 → 不排除任何產品，
    ``model_grades=None``（畫面揭露），但換產品仍分段、歸零。適用範圍只看產品、不看機台（資料管理則先選定單一機台）。
    訓練列中不足一窗的產品列入 ``thin``：只警告、不自動排除（自動排除會是一條新的判斷規則）。
    2026-10 P1-7（監控設計 D-10）：資料有 ``mode`` 欄時，非穩態（換線過渡、維修）的列也不適用（段號 -1），由共用的
    ``workspace_datasets.applicable_mask`` 決定（與資料管理 ``score_snapshot`` 的 nonsteady 一致）；沒有 mode 欄的資料
    （全部示範資料）行為逐位不變。
    """
    from .workspace_datasets import applicable_mask

    model_grades, thin = model_grades_of(bundle, frame, window)
    applicable = applicable_mask(frame, model_grades)
    codes = segment_starts(frame, stop_gap_minutes=stop_gap_minutes)
    segs = segment_ids(frame, stop_gap_minutes=stop_gap_minutes, applicable=applicable, codes=codes)
    return {"segments": segs, "codes": codes, "model_grades": model_grades, "thin": thin}


def model_grades_of(bundle, frame, window: int) -> tuple[list | None, list]:
    """舊登錄模型適用的產品（``_timeline_scope`` 的規則，抽出來給自動監控即時評分共用；P1-M6）：bundle 凍結的訓練列
    （``training_rows``，``frame`` 的列號）的產品；未記錄訓練列、沒有產品欄或列號超出範圍 → (None, [])。
    第二個值＝訓練列中不足一窗的產品（只警告、不排除）。"""
    grade = frame[GRADE_LABEL] if GRADE_LABEL in frame.columns else None
    rows = getattr(bundle, "training_rows", None)
    rows = list(rows) if rows is not None else []
    if grade is None or not rows or max(rows) >= len(frame) or min(rows) < 0:
        return None, []
    counts = grade.iloc[rows].value_counts()
    return sorted(counts.index.tolist()), sorted(g for g, c in counts.items() if c < window)


def _timeline_segments(bundle, frame, window: int, stop_gap_minutes: float):
    """(段號, 模型適用產品或 None, 訓練列中不足一窗的產品)；規則見 ``_timeline_scope``。"""
    scope = _timeline_scope(bundle, frame, window, stop_gap_minutes)
    return scope["segments"], scope["model_grades"], scope["thin"]


def score_timeline(
    bundle_path: str,
    name: str,
    *,
    window: int | None = None,
    compute_fwer: bool | None = None,
    persistence_k: int | None = None,
    max_windows: int | None = None,
    stop_gap_minutes: float,
    stop_gap_source: str | None = None,
    line_name: str | None = None,
    acceptance: dict | None = None,
    activation_mode: str | None = None,
    validity: dict | None = None,
    **build_kwargs,
) -> dict:
    """步驟4：載入模型 → 重放資料集 → 回傳健康指標時間線（P1-6 A2 起不帶真值標記；換線回來判定見下）。

    window：None→讀 **bundle.window**（A20 單一真相）→ 仍無則 60。確保時間線/下鑽/匯出用同一窗長口徑。
    max_windows：圖表最多顯示窗數（None→高維 40、其餘 150）。全部完整窗仍會計算，
    all_points 保留完整結果，points 僅供畫圖；此為離線完整回放，長資料的計算時間隨窗數增加。
    需限制單次工作量時使用 poll_once(max_windows_per_poll=...) 接續，不能跳窗冒充連續監控。
    stop_gap_minutes：這條線的停機門檻（**必填**，``policy.resolve`` 取得；P1-0 起不接受 None、不再默默用預設值）。
    2026-10 P0-8：換產品、停機（缺口 ≥ 門檻）分段，非模型產品與跨段的窗不評分（列在 excluded_windows，依原因計數），
    回到 A 的第一窗不繼承前段計數。stop_gap_source（'line'／'global'）與 line_name 只用於說明與追溯，不影響計算。
    2026-10 P1-6（批次 A1）：acceptance／activation_mode＝這個模型登錄紀錄的驗收紀錄與啟用方式（沒給＝未驗證，保守：
    不會寫「乾淨回來了」）。另回傳 ``reentries``（換線回來的每一段與判定，``reentry.reentries``）、``reentry_unavailable``
    （None／``stop_gap_conflict``／``no_training_rows``：不判定的原因）、``reentry_evidence``（``reentry.evidence_of``），
    並把判定寫進每個 point（``reentry``、``reentry_zh``、``reentry_mark``、``reentry_mark_text``）。只用評分結果，不看真值。
    GAP-R1.1.1.2-a（A7）：validity＝卡值檢查的評分設定（``validity_context.context`` 由呼叫端算好；None＝預設，**預設就
    檢查卡值**）。評分前把卡值、資料來源凍結的格子換成 NaN（原始資料不改），含它們的段無法判讀；無法判讀的點加
    ``invalid_inputs``（被標的欄、種類、格數，含純無效值）；回傳加 ``validity``＝{rule, multiplier, thresholds, sample_seconds}。

    Returns:
        {product, window, points:[...], n_alarms, has_y_mapping, subsampled, n_windows, excluded_windows,
        n_excluded_by_reason, n_short_gaps, unconfirmed_segments, model_grades, stop_gap_minutes, stop_gap_source,
        warnings, ...}。
    """
    stop_gap = _require_stop_gap(stop_gap_minutes)
    bundle = load(bundle_path)  # verify=True：指紋不符即拒載
    window = window if window is not None else (getattr(bundle, "window", None) or 60)  # A20：單一真相
    ds, _gt = registry.build(name, **build_kwargs)  # 不看真值（P1-6 A2 起時間線不再帶 region）
    src = FrameSource(ds.frame, list(bundle.x_columns), y_value=Y_VALUE if Y_VALUE in ds.frame else None,
                      y_timestamp="y_timestamp" if "y_timestamp" in ds.frame else None)
    n = len(ds.frame)
    if max_windows is None:  # 高維圖表限制顯示點數；仍須評估全部完整窗。
        max_windows = 40 if len(bundle.x_columns) > 64 else 150
    step = window
    if max_windows <= 0:
        raise ValueError("max_windows must be positive")
    scope = _timeline_scope(bundle, ds.frame, window, stop_gap)
    segs, codes = scope["segments"], scope["codes"]
    # 門檻不大於取樣間隔：每一筆都會被判成停機（規則不改，使用者裁決 1），但原因要講對，不能說成停機（Rule 12）
    conflict = stop_gap_conflict(ds.frame, stop_gap_minutes=stop_gap)
    gap_reason = "stop_gap_not_above_sampling" if conflict is not None else "time_gap"
    ctx = validity if validity is not None else _validity.default_context()  # 預設就檢查卡值
    cols = list(bundle.x_columns)
    th = _validity.thresholds(bundle, ctx["multiplier"])
    ts_all = ds.frame[TIMESTAMP] if TIMESTAMP in ds.frame.columns else None
    ts_txt = [str(t) for t in ts_all] if ts_all is not None else None  # 與點的 ts 同寫法
    vf = _validity.flags(ds.frame[cols].to_numpy(dtype=float), columns=cols, thresholds=th, ctx=ctx, timestamps=ts_txt)
    vsrc = _validity.ValiditySource(src, vf)
    scores = run_replay(bundle, vsrc, window=window, step=step, compute_fwer=compute_fwer, persistence_k=persistence_k,
                        segments=segs)
    grade = ds.frame[GRADE_LABEL].to_numpy() if GRADE_LABEL in ds.frame.columns else None
    # P1-7（D-10）：有 mode 欄時，非穩態的不評分窗原因是 nonsteady（先看非穩態，再看其他產品）
    nonsteady_rows = (ds.frame["mode"].astype(str).to_numpy() != "steady") if "mode" in ds.frame.columns else None
    # 2026-10 P1-6（A2）：移除每窗 region（照標準答案與產品代號貼的 golden／clean_reentry／drift）；畫面與 CSV 改用
    # 計算出的換線回來判定（reentry）。真值分組只留在測試（tests/truth.py）。

    m = bundle.health.mspc_
    yh = bundle.y_health  # L3 映射模組（軟測量）；有則每窗附 Ŷ vs 實際 Y（供對照子圖）
    cfg = bundle.config
    yvals = ds.frame[Y_VALUE].to_numpy(dtype=float) if (yh is not None and Y_VALUE in ds.frame.columns) else None
    ts_col = ds.frame[TIMESTAMP] if TIMESTAMP in ds.frame.columns else None  # wall-clock（對齊 DCS/historian）
    gy_mu = gy_sd = None  # 增量8：golden 期預測品質 Ŷ 基準（供 Ŷ 水準漂移 z）
    if yh is not None and getattr(bundle, "y_reference", None) is not None:
        gy_mu, gy_sd = bundle.y_reference
    points = []
    excluded = []
    # P1-2：每段第一列的時間（待辦記錄異常所在段從何時開始；監控設計 §7.3）
    seg_ids, seg_first = np.unique(np.asarray(segs), return_index=True)
    seg_start = dict(zip((int(v) for v in seg_ids), (int(i) for i in seg_first)))
    for s in scores:
        if s.status == "not_applicable":  # 其他產品／跨換線／停機：不評分、不畫點、不進事件，依原因計數
            why = s.reasons[0] if s.reasons else "segment_boundary"
            if why == "different_product" and nonsteady_rows is not None and nonsteady_rows[s.start:s.end].any():
                why = "nonsteady"
            elif why != "different_product":
                why = gap_reason if (codes[s.start + 1:s.end] == SEG_STOP).any() else "product_change"
            excluded.append({"start": s.start, "end": s.end, "reason": why,
                             "ts": str(ts_col.iloc[s.start]) if ts_col is not None else None,
                             "end_ts": str(ts_col.iloc[s.end - 1]) if ts_col is not None else None})
            continue
        Xw = src.x_slice(s.start, s.end)
        pt: dict = {  # 值的型別各異（移除 region 後 mypy 會把字面值推成窄的聯集）
            "start": s.start,
            "end": s.end,
            "ts": str(ts_col.iloc[s.start]) if ts_col is not None else None,  # 窗起點真實時間戳
            "health_index": round(s.health_index, 4) if s.health_index is not None else None,
            "raw_alarm": s.raw_alarm,
            "persisted_alarm": s.persisted_alarm,
            "consecutive": s.consecutive,
            "segment": int(segs[s.start]),
            "segment_start_ts": str(ts_col.iloc[seg_start[int(segs[s.start])]]) if ts_col is not None else None,
            "data_product": str(grade[s.start]) if grade is not None else None,  # 該窗資料的產品（待辦與通知用）
            "subscores": {k: round(v, 3) for k, v in s.subscores.items()},
            "status": s.status, "reasons": s.reasons, "model_version": bundle.created_at,
            "evaluated_at": str(ts_col.iloc[s.end - 1]) if ts_col is not None else None,
            "evidence_id": hashlib.sha256((str(getattr(bundle, "model_id", bundle.created_at)) + name
                                             + str(s.start) + str(s.end)
                                             + (str(ts_col.iloc[s.start]) if ts_col is not None else "")).encode()
                                            + np.ascontiguousarray(Xw).tobytes()).hexdigest(),
        }
        st = vsrc.stair_detail(s.start, s.end)  # S1：一格一格的階梯（不算卡值）也記下來；兩種點都寫，有內容才寫
        if st:
            pt["stair_inputs"] = st
        if s.status == "unavailable":
            pt.update(spe_mean=None, t2_mean=None, gsi_mean=None, confidence=None,
                      y_observed=False, y_actual_mean=None, y_map_health=None, y_flagged=None,
                      quality_status="unavailable", y_quality_raw=False)
            bad = vsrc.detail(s.start, s.end)  # A7：指名被標的欄與種類（含純無效值：HEAD 靜態線不指名，這次補）
            if bad:
                pt["invalid_inputs"] = bad
            points.append(pt)
            continue
        pt.update({
            # X-only 多變量指標（cheap，無 permutation）：供時間線呈現「SPE 升起」等 AVM 細節（C1）
            "spe_mean": round(float(m.spe(Xw).mean()), 4),
            "t2_mean": round(float(m.t2(Xw).mean()), 4),
            "gsi_mean": round(float(m.gsi(Xw).mean()), 4),
            "confidence": round(float(bundle.health.confidence(Xw)), 4),  # C2：HI 判讀可信度（域相似度）
        })
        if yh is not None:  # L3 映射：Ŷ + conformal 帶 + 實際 Y（窗內有觀測才有）→ Ŷ vs Y 對照
            yhat = yh.ss_.predict(Xw)
            wy_mean = float(np.mean(yhat))
            pt["yhat_mean"] = round(wy_mean, 4)
            pt["yhat_band"] = round(float(np.mean(yh._band_half(Xw))), 4)
            # A13：GPR 外推（X 離建模域＝confidence 低）時 Ŷ→prior mean 使 Ŷ-drift z **縮小** → 隱性品質漏報。
            # 以 confidence（域相似度）判外推 → 該窗 Ŷ-drift z **不可信為健康**（不以 z 縮小當健康憑據，紅隊 A13）。
            pt["yhat_drift_reliable"] = bool(pt["confidence"] >= cfg.y_extrap_confidence_min)
            yw = src.y_values_asof(s.end)[s.start:s.end] if yvals is not None else np.array([])
            obs = np.isfinite(yw)
            pt["y_actual_mean"] = round(float(yw[obs].mean()), 4) if bool(obs.any()) else None
            # 增量8 品質維度——① Ŷ 水準漂移（預測品質飄，半隱性）：窗均值相對 golden Ŷ 的 z（golden-σ）
            z = (wy_mean - gy_mu) / (gy_sd + 1e-9) if (gy_mu is not None and gy_sd is not None) else None
            pt["yhat_drift_z"] = round(z, 3) if z is not None else None
            # ② X→Y 殘差超界需窗內有足夠 Y 觀測才可判，否則標 None（未知）。
            mh, yflag = None, None
            if int(obs.sum()) >= cfg.y_map_min_obs:
                mh = yh.map_health(Xw, yw)
                yflag = bool(yh.y_flagged(Xw, yw))
            pt["y_map_health"] = round(mh, 4) if mh is not None else None
            pt["y_flagged"] = yflag
            pt["y_observed"] = bool(obs.any())
            pt["quality_evidence_id"] = hashlib.sha256(pt["evidence_id"].encode()
                                                       + np.ascontiguousarray(yw).tobytes()).hexdigest()
            pt["quality_status"] = "observed" if mh is not None else "unavailable"
            pt["prediction_status"] = "in_domain" if pt["yhat_drift_reliable"] else "out_of_domain"
            level_drift = z is not None and abs(z) >= cfg.y_trend_z_max
            pt["y_quality_raw"] = bool(level_drift or yflag)  # 任一品質訊號（Ŷ 漂移 或 殘差超界）
        points.append(pt)
    if yh is not None:  # Y 品質持續告警：連續 k 窗 raw（濾單點，類比 X 側 persistence）
        k, run, prev = cfg.drift_persistence_k, 0, None
        for pt in points:
            if pt["segment"] != prev:
                run = 0  # 換產品／停機後重新計算，不把拿掉的 B 前後的 A 接起來
            prev = pt["segment"]
            run = run + 1 if pt.get("y_quality_raw") else 0
            pt["y_quality_persisted"] = bool(run >= k)
    all_points = points
    # 2026-10 P1-6（A1）：換線回來的那一段（只用分段與評分結果；不看 gt）。門檻衝突時每一列都是一段、整條線評不了分；
    # 訓練列不合法時無法排除其他產品與建模段 → 都不判定（設計 §1.2）。沒有產品欄但訓練列合法 → 照常判定（GAP-10）。
    k_used = resolve_persistence_k(bundle, persistence_k)
    re_evidence = _reentry.evidence_of(acceptance, activation_mode=activation_mode, k=k_used)
    re_items: list[dict] = []
    if conflict is not None:
        re_unavailable: str | None = "stop_gap_conflict"
    elif not _reentry.training_rows_ok(getattr(bundle, "training_rows", None), n):
        re_unavailable = "no_training_rows"
    else:
        re_unavailable = None
        re_items = _reentry.reentries(all_points, ds.frame, segs, k=k_used, stop_gap_minutes=stop_gap,
                                      stop_gap_source=stop_gap_source, training_rows=bundle.training_rows,
                                      evidence=re_evidence, stream=False)
    _reentry.annotate_points(all_points, re_items)  # 顯示用 points 是同一批 dict，抽樣後也帶著
    by_reason = {k: 0 for k in _EXCLUDED_ORDER if k != "nonsteady" or nonsteady_rows is not None}
    for e in excluded:
        by_reason[str(e["reason"])] = by_reason.get(str(e["reason"]), 0) + 1
    last_row = {}
    for i, sid in enumerate(segs):
        last_row[int(sid)] = i
    seen = {}
    for pt in all_points:
        if pt["raw_alarm"] is not None:
            seen[pt["segment"]] = pt  # 每段最後一個已評分窗
    unconfirmed = [{"segment": sid, "start": pt["start"], "end": pt["end"], "closed": last_row.get(sid, n - 1) < n - 1}
                   for sid, pt in seen.items() if pt["raw_alarm"] and not pt["persisted_alarm"]]
    warns = []
    conflict_info = None
    if conflict is not None:
        conflict_info = {"sample_seconds": conflict, "suggest": suggest_stop_gap_minutes(conflict),
                         "message": stop_gap_conflict_message(conflict, stop_gap, source=stop_gap_source,
                                                              line_name=line_name)}
        warns.append(conflict_info["message"])
    if by_reason["time_gap"] > GAP_WARN_FRAC * max(1, len(all_points)):
        warns.append(f"有 {by_reason['time_gap']} 段因資料中斷（停機）未評分，比例偏高，請檢查資料連續性或停機門檻設定")
    subsampled = len(all_points) > max_windows  # Display only; every window is evaluated.
    if subsampled:
        points = [points[i] for i in np.linspace(0, len(points) - 1, max_windows, dtype=int)]
    return {
        "product": bundle.product,
        "window": int(window),
        "points": points,
        "all_points": all_points,
        "n_evaluated_windows": len(all_points),
        "n_unavailable": sum(p["status"] == "unavailable" for p in all_points),
        "mode": "historical_replay", "y_availability": src.availability_assumption,
        "model_version": bundle.created_at,
        "n_alarms": int(sum(p["persisted_alarm"] for p in all_points)),
        "has_y_mapping": yh is not None,  # 前端據此決定是否畫 Ŷ vs Y 子圖
        "n_quality_alarms": int(sum(p.get("y_quality_persisted", False) for p in all_points)),
        # A13：Ŷ 外推（帶膨脹）且窗內無足夠實際 Y 可驗證的窗數——該段 Ŷ-drift 判讀不可信（z 縮小非真健康、隱性品質可能漏報）
        "n_quality_unreliable": int(sum(1 for p in all_points if p.get("yhat_drift_reliable") is False
                                        and p.get("y_map_health") is None)) if yh is not None else 0,
        "golden_yhat_mean": round(gy_mu, 4) if gy_mu is not None else None,
        "golden_yhat_std": round(gy_sd, 4) if gy_sd is not None else None,
        "subsampled": subsampled,  # Display only.
        "coverage_frac": round(min(1.0, len(all_points) * window / n), 3) if n else 0.0,
        "n_windows": len(points),
        "step": int(step),  # 全部相鄰窗評估；顯示限點不改 persistence。
        "persistence_spans_gaps": False,
        "persistence_note": None,
        # 2026-10 P0-8：換產品、停機分段（停機門檻＝評分當下的判斷規則設定，記下供追溯）
        "stop_gap_minutes": stop_gap, "stop_gap_source": stop_gap_source, "segment_rule": "stop_gap_v1",
        "persistence_k": resolve_persistence_k(bundle, persistence_k),
        "excluded_windows": excluded, "n_excluded_windows": len(excluded), "n_excluded_by_reason": by_reason,
        "n_short_gaps": int((codes == SEG_SHORT_GAP).sum()), "time_gaps_checked": TIMESTAMP in ds.frame.columns,
        "model_grades": scope["model_grades"], "thin_training_grades": scope["thin"],
        "unconfirmed_segments": unconfirmed, "warnings": warns, "stop_gap_conflict": conflict_info,
        # P1-2：這次實際讀到的資料到哪一列（含尾端湊不滿一窗、沒評分的列）；待辦證據的 data_until（關案基準）。
        # 不用最後一個完整窗的結束：換窗長的模型重評同一份資料，網格不同、會評到這些尾端列，但它們不是新資料。
        # P1-M2 程式審查：取有效時間的最大值，不取最後一列（最後一列是 NaT 或資料沒依時間排序時會退回窗結束點、換窗長出假紅框）
        "data_until_ts": (str(ts_col.dropna().max()) if (ts_col is not None and n and ts_col.notna().any()) else None),
        "data_until_row": int(n),
        "reentries": re_items, "reentry_unavailable": re_unavailable, "reentry_evidence": re_evidence,
        # A7：卡值檢查的設定與門檻（自動監控寫「儀表問題紀錄」用；取樣間隔與 demo.sample_seconds 示範資料同一算法）
        "validity": {"rule": ctx["rule"], "multiplier": float(ctx["multiplier"]), "thresholds": th,
                     "sample_seconds": stop_gap_conflict(ds.frame, stop_gap_minutes=0.0)},
    }


def tag_map_for(models_dir: str, product: str) -> dict:
    """讀 ``{models_dir}/tags/{product}.json``（x_column → 現場 DCS 位號）；無則回 {}（識別映射）。

    現場位號為客戶 DCS/historian 專有 → 以可放置的 config 檔承載（NOT VERIFIED stub），讓 RBC 肇因能顯示
    工程師認得的位號（如 xmeas07 → TIC-205）而非資料集內部欄名（紅隊現場工程師「最後一哩」）。
    """
    p = os.path.join(models_dir, "tags", f"{product}.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def variable_trend(name: str, data_column: str, start: int, end: int, *, pad_rows: int, max_points: int = 400,
                   **build_kwargs) -> dict:
    """單一參數在異常前後的原始數值（畫面流程定稿 L3 §3.1；設計 A §3.5）：讀 ``[start−pad_rows, end+pad_rows)`` 這段
    的那一欄，超出資料範圍就截掉。不載模型、不評分（描述用的數字，不是另一個判斷；Rule 5）。

    - ``st-<資料流>``：只讀這段的列（``workspace_datasets.stream_rows``；列號＝資料流列號，與自動監控已存分數一致），
      尾端先用資料流目前的列數截（``stream_rows`` 對超出範圍的行為未驗證，不依賴它）；**不退回登錄的資料集**；
    - 其他：``registry.build``（自家資料版本 ``ws-…`` 有程序內快取）。
    - 長度超過 ``max_points`` 時分箱平均降採樣（只為畫圖；每箱取第一列的時間／列號），回傳 ``step``＝每箱幾列。
    - L3 第一輪紅隊：前後各 10 段常跨到別的產品，用這個產品的正常範圍去框別的產品會像異常 → 回傳 ``other_spans``（產品欄
      與最嚴重那一段第一列不同的連續列，各一組 [第一列的 x, 最後一列的 x]；產品欄缺值的列不標）；「曲線在不在範圍內」
      只該看最嚴重那一段 → 回傳 ``worst_range``（那一段有效原始值的 [最小, 最大]，未降採樣；沒有有效值 None）。

    Returns:
        ``{"name", "column", "x"（時間字串或列號）, "x_kind"（"time"／"row"）, "v"（缺值為 None）, "rows"（實際讀的
        [lo, hi)）, "worst"（[start, end]）, "worst_x"（最嚴重那一段第一列與最後一列的 x）, "worst_range",
        "other_spans", "step", "downsampled"}``。欄名不在資料裡拋 KeyError（白話）。
    """
    import pandas as pd

    from . import workspace_datasets as _wsd
    start, end, pad = int(start), int(end), max(0, int(pad_rows))
    if end <= start or start < 0:
        raise ValueError("時段範圍不對")
    lo, hi = max(0, start - pad), end + pad
    sid = _wsd.parse_stream_name(name)
    if sid is not None:
        from .ingest import SourceCatalog
        hi = min(hi, int(SourceCatalog(_wsd.data_dir()).stream_info(sid)["rows"]))
        frame = _wsd.stream_rows(name, lo, hi) if hi > lo else pd.DataFrame()
    else:
        ds, _gt = registry.build(name, **build_kwargs)
        hi = min(hi, len(ds.frame))
        frame = ds.frame.iloc[lo:hi].reset_index(drop=True)
    if data_column not in frame.columns:
        raise KeyError(f"資料裡沒有「{data_column}」這個參數欄")
    v = pd.to_numeric(frame[data_column], errors="coerce").to_numpy(dtype=float)
    rows = np.arange(lo, lo + len(v))
    ts = frame[TIMESTAMP] if TIMESTAMP in frame.columns and frame[TIMESTAMP].notna().any() else None
    x_all = [str(t) if not pd.isna(t) else None for t in ts] if ts is not None else [int(r) for r in rows]

    def _x(row: int):
        i = row - lo
        return x_all[i] if 0 <= i < len(x_all) else None
    wv = v[max(0, start - lo):max(0, end - lo)]
    wv = wv[np.isfinite(wv)]
    worst_range = [float(wv.min()), float(wv.max())] if wv.size else None
    other_spans: list = []
    if GRADE_LABEL in frame.columns and 0 <= start - lo < len(frame) and not pd.isna(frame[GRADE_LABEL].iloc[start - lo]):
        ref = str(frame[GRADE_LABEL].iloc[start - lo])
        other = [not pd.isna(g) and str(g) != ref for g in frame[GRADE_LABEL]]
        i = 0
        while i < len(other):
            if not other[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(other) and other[j + 1]:
                j += 1
            other_spans.append([x_all[i], x_all[j]])
            i = j + 1
    step = max(1, -(-len(v) // max(1, int(max_points))))  # 無條件進位
    if step > 1:
        keep = list(range(0, len(v), step))
        with np.errstate(invalid="ignore"):
            vals = [v[i:i + step] for i in keep]
            v_out = [float(np.nanmean(b)) if np.isfinite(b).any() else None for b in vals]
        x_out = [x_all[i] for i in keep]
    else:
        v_out = [float(a) if np.isfinite(a) else None for a in v]
        x_out = list(x_all)
    return {"name": name, "column": data_column, "x": x_out, "x_kind": "time" if ts is not None else "row",
            "v": v_out, "rows": [int(lo), int(lo + len(v))], "worst": [start, end],
            "worst_x": [_x(start), _x(end - 1)], "worst_range": worst_range, "other_spans": other_spans,
            "step": int(step), "downsampled": step > 1}


def window_detail(
    bundle_path: str,
    name: str,
    start: int,
    end: int,
    *,
    compute_fwer: bool | None = None,
    as_of_cursor: int | None = None,
    as_of_time=None,
    tag_map: dict | None = None,
    feature_map: dict | None = None,
    validity: dict | None = None,
    stored: dict | None = None,
    **build_kwargs,
) -> dict:
    """單一窗的**詳細 AVM 指標**（點選時間線某窗時的下鑽，C1）：GSI/T²/SPE 原始值與控制限、RBC 肇因
    排行、各層 p-value 與分層語義（重用 alarms.engineer_view）。

    P1-M6（監控設計 §9.3、C1）：``name`` 是 ``st-<資料流>`` 時只讀這一窗的列（列號＝資料流列號，與自動監控已存分數的
    start／end 一致），不整條載入；``feature_map``＝模型欄名 → 資料欄名（資料管理套用版本的欄位對應，D2b；None＝同名）。

    回答使用者「demo 看不到 GSI/RI 等詳細指標」：本函式把偵測器內部量（原 subscores 摺疊掉的 GSI/T²/SPE/
    RBC/p-value）攤開供工程師下鑽。Y 側（軟測量 Ŷ + 可信度）在 C2 另接（需 bundle.y_health）。

    GAP-R1.1.1.2-a（A7）：靜態資料在這一窗之前的資料上做卡值檢查（``validity``；None＝預設），被標的段回 unavailable、
    ``verdict.reason`` 寫哪支儀表卡值或資料來源凍結、``invalid_inputs`` 列明細，不算排行。資料流（``st-``）以已存分數為準
    （P1-UI-F0）：``stored``＝這一段已存的分數；已存的是卡值等無法判讀段 → 不讀資料、直接回說明；其他情況照舊只讀這一段、
    不套卡值檢查（評過分的段當時就沒有被標的格子；之後改了倍數也不改寫已評的段）。

    Args:
        bundle_path: 已存檔 bundle 路徑（載入走指紋 verify）。
        name: 資料集名（重建以取該窗 X）。
        start, end: 窗的列區間 [start, end)。
        compute_fwer: 是否算各層 p-value（較貴；False 則 p_value 全 None）。

    Returns:
        dict：engineer_view（layers/rbc_ranking/model_version）+ ``mspc``（GSI/T²/SPE 原始與限、越限比例）
        + ``subscores`` + ``fwer_pvalues`` + ``alarm``/``is_alarm``。
    """
    from dataclasses import replace as _replace

    from . import workspace_datasets as _wsd
    bundle = load(bundle_path)
    cols = list(bundle.x_columns)
    base = 0
    stream = _wsd.parse_stream_name(name) is not None
    if stream and stored is not None and stored.get("status") == "unavailable" and \
            _validity.quality_of(stored.get("invalid_inputs"), n_columns=len(cols)) is not None:
        return {**_unavailable_detail(_validity.drill_text(stored["invalid_inputs"], n_columns=len(cols))),
                "invalid_inputs": stored["invalid_inputs"]}
    if stream and int(start) >= 0:
        frame = _wsd.stream_rows(name, int(start), int(end))  # 只讀這一窗（第 0 列＝資料流第 start 列）
        base = int(start)
    else:
        ds, _gt = registry.build(name, **build_kwargs)
        frame = ds.frame
    fmap = {c: feature_map[c] for c in cols if feature_map and feature_map.get(c, c) != c}
    if fmap:
        frame = frame.rename(columns={v: k for k, v in fmap.items()})
    s0, e0 = int(start) - base, int(end) - base
    X = frame.iloc[s0:e0][cols].to_numpy(dtype=float)
    compute_fwer = getattr(bundle, "compute_fwer", True) if compute_fwer is None else compute_fwer
    if as_of_cursor is not None and (as_of_cursor < end or as_of_cursor - base > len(frame)):
        raise ValueError("as_of_cursor must be between window end and source length")
    if s0 < 0 or e0 <= s0 or e0 > len(frame):
        raise ValueError("invalid window bounds")
    src = FrameSource(frame.iloc[:e0], cols)
    vsrc = None
    if not stream:
        # A7／S1：靜態資料對整份做卡值檢查。卡值只看之前的列；階梯要看出去那一步，所以用整份，下鑽與時間線同一段判得
        # 一樣（D6）
        ctx = validity or _validity.default_context()
        th = _validity.thresholds(bundle, ctx["multiplier"])
        ts = [str(t) for t in frame[TIMESTAMP]] if TIMESTAMP in frame.columns else None
        vf = _validity.flags(frame[cols].to_numpy(dtype=float), columns=cols, thresholds=th, ctx=ctx, timestamps=ts)
        vsrc = _validity.ValiditySource(src, vf)
    scores, _ = poll_once(bundle, vsrc if vsrc is not None else src, RunnerState(cursor=s0),
                          window=e0 - s0, compute_fwer=compute_fwer)
    score = _replace(scores[0], start=int(start), end=int(end))
    stair = vsrc.stair_detail(s0, e0) if vsrc is not None else {}  # S1：有內容才放
    if score.status == "unavailable":
        if vsrc is None:
            return _unavailable_detail("資料缺漏或非有限值")
        d = vsrc.detail(s0, e0)
        return {**_unavailable_detail(_validity.drill_text(d, n_columns=len(cols))), "invalid_inputs": d,
                **({"stair_inputs": stair} if stair else {})}
    hi = bundle.health
    m = hi.mspc_
    t2, spe, gsi = m.t2(X), m.spe(X), m.gsi(X)
    fwer = score.fwer
    detail = build_alarm_event(bundle, score, X).engineer_view()  # layers + rbc_ranking + model_version
    tm = tag_map or {}  # 位號對照：RBC 肇因欄名 → 現場 DCS 位號（無 config 則維持欄名）
    raw_top = detail["rbc_ranking"][0][0] if detail.get("rbc_ranking") else None
    detail["rbc_ranking"] = [[tm.get(v, v), s] for v, s in detail["rbc_ranking"]]
    # P1-2（監控設計 §7.3）：主因參數本身偏高或偏低（描述，不是另一個告警判斷；待辦與通知用）
    # L3（§3.1）：另存模型欄名、資料欄名（套用版本、資料流的欄位對應）與原單位數字，供「偏多少」與單一參數趨勢
    detail["direction"] = (direction_of(m.mean_, m.std_, X, cols.index(raw_top), variable=tm.get(raw_top, raw_top),
                                        column_name=raw_top, data_column=(feature_map or {}).get(raw_top, raw_top))
                           if raw_top in cols else None)
    detail["tag_mapped"] = bool(tm)
    detail["alarm"] = score.raw_alarm
    detail["is_alarm"] = bool(hi.is_alarm(X))
    detail["subscores"] = {k: round(v, 4) for k, v in score.subscores.items()}
    detail["fwer_pvalues"] = {k: round(float(v), 4) for k, v in fwer.items()} if fwer else None
    detail["mspc"] = {  # AVM 原始量（subscores 摺疊掉的細節）
        "GSI_mean": round(float(gsi.mean()), 4),
        "T2_mean": round(float(t2.mean()), 4),
        "T2_limit": round(float(m.t2_lim_), 4),
        "T2_exceed_frac": round(float((t2 > m.t2_lim_).mean()), 4),
        "SPE_mean": round(float(spe.mean()), 4),
        "SPE_limit": round(float(m.spe_lim_), 4),
        "SPE_exceed_frac": round(float((spe > m.spe_lim_).mean()), 4),
    }
    detail["confidence"] = round(float(hi.confidence(X)), 4)  # C2：HI 判讀可信度（T² 操作域相似度）
    # 軟測量區塊（Y 側）：Ŷ + conformal 帶 + Y-confirmed 可信度（X→Y 模型是否還成立，正交於 X 側 HI）。
    yh = bundle.y_health
    if yh is None:
        detail["soft_sensor"] = {"available": False}
    else:
        ysrc = FrameSource(frame, cols, y_value=Y_VALUE,
                           y_timestamp="y_timestamp" if "y_timestamp" in frame else None)
        yw = ysrc.y_values_asof(as_of_cursor - base if as_of_cursor is not None else e0,
                                as_of=as_of_time)[s0:e0]
        obs = np.isfinite(yw)
        n_obs = int(obs.sum())
        # 誠實揭露品質維度涵蓋（紅隊 blocker：勿隱含「全品質涵蓋」）：純量 Y 只有 map(X→Y 關係)分量，
        # 無 dist(多維品質分布)分量——y_mspc_ 為 None 即代表此資料集為純量品質。
        dist_avail = yh.y_mspc_ is not None
        coverage = ("含 X→Y 關係(map) + 多維品質分布(dist)" if dist_avail
                    else "純量品質：僅監控 X→Y 關係(map)；無多維品質分布(dist)維度")
        ss_block: dict = {"available": True, "n_y_obs": n_obs, "cp_available": bool(yh.ss_.cp_available),
                          "y_flagged": None, "status": "unavailable", "dist_available": dist_avail, "coverage": coverage}
        if n_obs > 0:
            Xo = X[obs]
            yhat = yh.ss_.predict(Xo)
            band = yh._band_half(Xo)  # CP 半寬 or 2×std（與 /softsensor 同邏輯，內部 helper 重用）
            mh = yh.map_health(X, yw)  # Y-confirmed 可信度（殘差相對可信帶）；觀測 < y_map_min_obs 回 None
            ss_block.update(
                {
                    "yhat_mean": round(float(np.mean(yhat)), 4),
                    "y_actual_mean": round(float(np.mean(yw[obs])), 4),
                    "band_half_mean": round(float(np.mean(band)), 4),
                    "map_health": round(float(mh), 4) if mh is not None else None,
                    "status": "observed" if mh is not None else "unavailable",
                    "y_flagged": bool(yh.y_flagged(X, yw)) if mh is not None else None,
                }
            )
        detail["soft_sensor"] = ss_block
    # 真偽一句話結論（現場工程師：把數字翻成判斷）。確定性規則（Rule 5）：可信度 + 多層一致 + 是否告警。
    n_bad = sum(1 for k in ("L1", "L2", "L4") if detail["layers"][k]["unhealthy"])
    conf, alarm = detail["confidence"], detail["alarm"]
    if not alarm:
        verdict = {"label": "正常", "tone": "ok", "reason": "未達告警門檻"}
    elif conf < 0.6:
        verdict = {"label": "存疑（外推）", "tone": "warn",
                   "reason": f"可信度 {conf} 偏低，操作點可能在建模域外；先觀察、對照歷史趨勢再判"}
    elif n_bad >= 2:
        verdict = {"label": "可信告警", "tone": "bad",
                   "reason": f"可信度 {conf} 高且 {n_bad} 層一致異常；建議現場查下列肇因參數"}
    else:
        verdict = {"label": "存疑（單層/邊緣）", "tone": "warn",
                   "reason": f"僅 {n_bad} 層異常；建議持續觀察、確認非雜訊"}
    detail["verdict"] = verdict
    detail["as_of_cursor"] = as_of_cursor if as_of_cursor is not None else int(end)
    detail["as_of_time"] = str(as_of_time) if as_of_time is not None else None
    detail["reassessment"] = as_of_time is not None or (as_of_cursor is not None and as_of_cursor > int(end))
    if stair:
        detail["stair_inputs"] = stair
    return detail


def _unavailable_detail(reason: str) -> dict:
    """``window_detail`` 無法判讀時的回傳（HEAD 的形狀；reason＝白話說明）。"""
    return {"status": "unavailable", "alarm": None, "confidence": None, "health_index": None,
            "rbc_ranking": [], "layers": {}, "subscores": {}, "mspc": {}, "fwer_pvalues": None,
            "soft_sensor": {"available": False, "status": "unavailable", "n_y_obs": 0},
            "verdict": {"label": "無法判斷", "tone": "warn", "reason": reason}}


def acceptance_summary(name: str, *, holdout_frac: float = 0.5, window: int = 60,
                       features: list[str] | None = None, golden=None, **build_kwargs) -> dict:
    """建模後驗收摘要（製程工程師簽核依據）：時間連續 hold-out 的 golden FPR / drift recall / SPC-blind / 裁決。

    **舊口徑（單次、只看基準段後半）、待清理、UI 不使用**（2026-10 第三步）：它與使用者裁決的持續口徑相互矛盾
    （Rule 7），已登記 backlog 移除；精靈建模改走 ``build_model_for_process(policy=…)`` 的新口徑。
    接 ``acceptance.acceptance_from_dataset``（取代前端寫死的「可上線」文案）；資料/驗收失敗回 available=False。
    compute_fwer=False 以維建模流程互動速度（Rule 6）。features：與建模對齊的監控特徵子集（None→全用）。
    golden：與建模對齊的 golden 規格（None→資料集真值段）——驗收即驗實際上線的模型（季節性資料選平穩段過關）。
    """
    try:
        r = acceptance_from_dataset(name, holdout_frac=holdout_frac, window=window, compute_fwer=False,
                                    features=features, golden=golden, **build_kwargs)
    except Exception as e:  # 資料缺/golden 太短等 → 誠實標不可驗收，不假裝可上線（Rule 12）
        return {"available": False, "error": str(e)}
    return _acceptance_dict(r)


def _acceptance_dict(r) -> dict:
    """驗收報告 → registry 快照 dict。schema 2（2026-10 第三步）另附段內／段外／偏移群組、計數與判斷規則快照
    （比率與上下限不存，由畫面與關卡依當下計法即時算）。``holdout_golden_fpr`` 原意不變（段內單次超標率），
    0 時段時寫 null（不寫 NaN：JSON 存檔不接受，讀取端也可能把它當 0）。"""
    fpr = float(r.holdout_golden_fpr) if r.holdout_golden_fpr is not None else float("nan")
    out = {
        "available": True,
        "holdout_golden_fpr": round(fpr, 4) if np.isfinite(fpr) else None,
        "fpr_ok": bool(r.fpr_ok),
        "drift_recall": None if r.drift_recall is None else round(float(r.drift_recall), 4),
        "recall_ok": r.recall_ok,
        "spc_blind": r.spc_blind,
        "y_holdout_fpr": None if r.y_holdout_fpr is None else round(float(r.y_holdout_fpr), 4),  # #3 Y 側誤報率
        "y_fpr_ok": r.y_fpr_ok,
        "passed": bool(r.passed),
        "verdict": r.verdict(),
        # #2（Option A）：誠實標 FPR 為保守 out-of-sample 估計，非部署模型實測值
        "estimate_note": "FPR 為前段 golden 模型在後段未參與訓練資料的估計；不保證真實產線效果。",
    }
    if getattr(r, "schema", 1) == 2:
        out.update(r.schema2_fields())
        where = ("基準段外的已確認正常資料（整段建模，基準段全部用於訓練）"
                 if (getattr(r, "fit_plan", None) or {}).get("mode") == "full"
                 else "基準段外的已確認正常資料（以及基準段後半）")
        out["estimate_note"] = (f"誤報率在{where}上量測，依時間線同一套分段與計數規則；"
                                "上限假設各時段獨立，連續製程前後相依時實際不確定性更大；不保證真實產線效果。")
    return out


def monitoring_overview(models_dir: str = "models", *, window: int = 60) -> list[dict]:
    """監控總覽（作業員/處長第一眼）：列出已建模型的**當前健康紅綠燈**（評最後一窗），非僅檔名。

    product==資料源名（demo 慣例）→ 重建資料集評最後一窗 health/alarm。資料源不可得則標 data_unavailable。
    注意（2026-10 P0-9）：本函式仍是「最後 w 列、單次超標」口徑，只供 plant_overview／plant_hierarchy 使用，
    不在畫面上，也**不是**首頁燈號的來源（首頁用 assets_overview → _score_current 的持續口徑）。
    """
    out: list[dict] = []
    for p in sorted(glob.glob(os.path.join(models_dir, "*.joblib"))):
        product = os.path.splitext(os.path.basename(p))[0]
        rec = {"product": product, "bundle_path": p, "health": None, "alarm": None, "status": "unknown"}
        try:
            b = load(p)
            ds, gt = registry.build(product)
            X = ds.frame[list(b.x_columns)].to_numpy(dtype=float)
            w = b.window or window
            if len(X) < w or not np.isfinite(X[-w:]).all():
                raise ValueError("incomplete or invalid monitoring window")
            Xw = X[-w:]
            rec["health"] = round(float(b.health.health_index(Xw)), 3)
            result, _ = poll_once(b, FrameSource(ds.frame.iloc[-w:], b.x_columns), RunnerState(), window=w)
            if result[0].status == "unavailable":
                raise ValueError("monitoring score unavailable")
            rec["alarm"] = result[0].raw_alarm
            rec["status"] = "alarm" if rec["alarm"] else "healthy"
        except Exception:  # 資料源不在 registry / 檔損 → 誠實標，不杜撰健康度
            rec["status"] = "data_unavailable"
        out.append(rec)
    return out


QUALITY_CAUSE_RESIDUAL = "品質飄移：X→Y 殘差超界（X 正常、實際 Y 偏，隱性）"
QUALITY_CAUSE_LEVEL = "品質飄移：預測品質 Ŷ 水準偏移（純預測外推、窗內無實際 Y）"
_NO_DETAIL = "(見窗下鑽)"


def incident_detail(bundle_path: str, name: str, start: int, end: int, *, tag_map: dict | None = None,
                    validity: dict | None = None, stored: dict | None = None, **build_kwargs) -> dict:
    """待辦的主因欄位（一次 ``window_detail``，與證據頁同一算法）：``{top_cause, top_contributors（前 5）,
    n_layers_consistent（L1/L2/L4 同時異常層數，A19）, direction（§7.3）}``。下鑽失敗 → 主因「(見窗下鑽)」（既有行為）。"""
    try:
        d = window_detail(bundle_path, name, start, end, tag_map=tag_map, validity=validity, stored=stored,
                          **build_kwargs)
    except Exception:
        return {"top_cause": _NO_DETAIL, "top_contributors": [], "n_layers_consistent": 0, "direction": None}
    rbc = d.get("rbc_ranking") or []
    return {"top_cause": str(rbc[0][0]) if rbc else _NO_DETAIL,
            "top_contributors": [[str(v), round(float(s), 4)] for v, s in rbc[:5]],
            "n_layers_consistent": sum(1 for k in ("L1", "L2", "L4") if d.get("layers", {}).get(k, {}).get("unhealthy")),
            "direction": d.get("direction")}


def incident_plans(points: list[dict], *, key: str, evidence: dict, detail, until_ts: str | None,
                   until_row: int | None, kinds=("process", "quality")) -> list[dict]:
    """P1-2／P1-1（監控設計 §6.6、§7.1–§7.3）：每窗分數（``episodes.timeline_points`` 的格式）→ 每個持續異常期間
    一組 ``IncidentStore.upsert_episode`` 參數（不含線身分、時間、停機門檻等呼叫端欄位）。

    製程（process）依 ``persisted_alarm``；品質（quality）依 ``y_quality_raw``／``y_quality_persisted``，嚴重度沿用
    ``quality_incident_decision``。期間規則見 ``episodes.incident_episodes``。主因等欄位由 ``detail(最嚴重窗)`` 取得
    （回傳 ``{top_cause, top_contributors, n_layers_consistent, direction}``；製程種類才呼叫）。
    ``evidence``＝這次證據的共同欄位（``key`` 由呼叫端給：自動監控用 ``模式|epoch``，同一段資料每個 epoch 各一筆）；
    每筆證據一律帶 ``data_until_ts／row``＝這次**實際讀到**的資料範圍的最後時間／列號（含尾端湊不滿一窗、不評分的
    列；主代理裁定：after_close 的基準，缺了會退回舊基準、出假紅框）。
    P1-M3（批次 3）：取代只給異常證據頁用的 ``timeline_incident_plans``（頁面不再開案，D-24）。"""
    plans = []
    for kind in kinds:
        for ep in incident_episodes(points, kind):
            w = ep["worst"]
            ev = {**evidence, "key": key, "start_ts": ep["start_ts"], "last_seen_ts": ep["last_seen_ts"],
                  "n_alarm_windows": ep["n_alarm_windows"],
                  "worst": {"start": w["start"], "end": w["end"], "ts": w.get("start_ts")},
                  "data_until_ts": until_ts, "data_until_row": until_row}
            if kind == "process":
                d = detail(w)  # 可另帶 confidence／severity（例：資料管理報告的點沒有可信度，由下鑽算出；讀不到則封頂）
                health = float(w["health_index"])
                conf = float(d["confidence"] if d.get("confidence") is not None else (w.get("confidence") or 0.0))
                sev = d.get("severity") or severity_of(health, conf, int(d["n_layers_consistent"] or 0))
                d = {k: d.get(k) for k in ("top_cause", "top_contributors", "n_layers_consistent", "direction")}
            else:
                qd = quality_incident_decision(w)
                health, conf, sev = float(qd["health"]), float(qd["confidence"]), qd["severity"]
                d = {"top_cause": QUALITY_CAUSE_RESIDUAL if w.get("y_map_health") is not None else QUALITY_CAUSE_LEVEL,
                     "top_contributors": [], "n_layers_consistent": 0, "direction": None}
            ev.update(d, health=round(health, 4), confidence=round(conf, 4), severity=sev)
            plans.append(dict(kind=kind, episode=ep, evidence=ev, severity=sev, health=health, confidence=conf,
                              data_product=ep.get("data_product"), model_version=evidence.get("model_version"), **d))
    return plans


def quality_incident_decision(qw: dict, *, y_trend_z_max: float | None = None) -> dict:
    """品質事件 health/severity 決策（可測後端邏輯；紅隊 A14/A15）。UI 只呼叫、不自算（Rule 3）。

    A15（無 Y 證據不開 critical + 去 magic 9）：``y_map_health is None``＝純 Ŷ 水準漂移——Ŷ 由**已漂移的 X
    外推**得來（推論的推論），窗內無實際 Y 落地證據，且該 X 漂移已被 X 側 health 抓 → 計入 critical＝雙重計數
    + 警報疲勞。故純 Ŷ 路徑 severity **上限 warning（絕不 critical）**、不計入 critical 品質 KPI；health 用可解釋
    z_ref（``y_trend_z_max``）取代硬編 9：z=z_ref→0.5、z=2·z_ref→0。
    A14（不借 X 側 confidence）：severity 由**品質側證據**（map_health / Ŷ-z）定，不經 ``severity_of(health,
    X_confidence)``——X 側 T² 可信度量的是操作域相似度，與「品質判讀可否信」是不同軸，借用會使品質事件
    severity 失真。confidence 欄改存品質側指標（有實際 Y 殘差證據＝高；純 Ŷ 外推＝低）。

    Args:
        qw: ``score_timeline`` 的品質告警窗點（須含 ``y_map_health``/``yhat_drift_z``）。
        y_trend_z_max: Ŷ 水準漂移 z 門檻（None→``config.y_trend_z_max``，單一 config 治理）。

    Returns:
        ``{health, severity, confidence, count_in_critical_kpi}``。
    """
    zref = DEFAULT.y_trend_z_max if y_trend_z_max is None else float(y_trend_z_max)
    mh = qw.get("y_map_health")
    z = abs(qw.get("yhat_drift_z") or 0.0)
    if mh is not None:  # 有實際 Y 殘差證據（X 正常、實際 Y 偏，X→Y 關係斷）→ 可達 critical
        qh = float(mh)
        sev = "critical" if qh < 0.45 else ("warning" if qh < 0.6 else "info")
        return {"health": round(qh, 4), "severity": sev, "confidence": 1.0, "count_in_critical_kpi": True}
    # 純 Ŷ 水準漂移（無實際 Y）：可解釋 z_ref、上限 warning、不計 critical KPI
    qh = max(0.0, round(1.0 - min(z / (2.0 * zref), 1.0), 3))  # z=z_ref→0.5、z=2·z_ref→0（取代硬編 9）
    sev = "warning" if z >= zref else "info"  # 絕不升 critical（A15：無 Y 證據 + 與 X 側雙重計數）
    return {"health": qh, "severity": sev, "confidence": 0.4, "count_in_critical_kpi": False}


def event_overview(store_path: str, *, avg_loss_per_unplanned_stop: float = 1_000_000.0) -> dict:
    """事件頁資料（現場工程師閉環 + 處長 KPI/ROI）：事件清單 + stats(含 MTTR) + ROI 估算。"""
    store = IncidentStore(store_path)
    incs = store.list()
    return {"incidents": incs, "stats": store.stats(),
            "roi": estimate_roi(incs, avg_loss_per_unplanned_stop=avg_loss_per_unplanned_stop)}


def plant_overview(models_dir: str = "models", *, incidents_path: str | None = None, window: int = 60) -> dict:
    """全廠視圖（生產處長，P2）：各裝置（=模型/產品）當前健康燈 + 未結事件數，彙總成全廠總燈。

    全廠總燈：任一裝置告警→alarm；皆健康→healthy；無裝置→empty。incidents_path 提供時附各裝置 active 事件數。
    """
    assets = monitoring_overview(models_dir, window=window)
    if incidents_path:
        st = IncidentStore(incidents_path)
        for a in assets:
            a["active_incidents"] = sum(1 for i in st.list(product=a["product"]) if i["status"] in ("open", "ack"))
    n_alarm = sum(1 for a in assets if a["status"] == "alarm")
    unknown = any(a["status"] == "data_unavailable" for a in assets)
    plant_status = "empty" if not assets else ("alarm" if n_alarm else ("data_unavailable" if unknown else "healthy"))
    return {"plant_status": plant_status, "n_assets": len(assets), "n_alarm": n_alarm, "assets": assets}


def plant_hierarchy(models_dir: str = "models", *, incidents_path: str | None = None, window: int = 60) -> dict:
    """廠區階層視圖（處長 P2）：依 ``{models_dir}/plant.json``（product→區域）把裝置分組成區域。

    無 config → 全部歸「未分區」（與扁平等價）。真實 廠→區→裝置 拓樸為客戶專有，以 config 承載（stub）。
    """
    pv = plant_overview(models_dir, incidents_path=incidents_path, window=window)
    try:
        with open(os.path.join(models_dir, "plant.json"), encoding="utf-8") as f:
            amap = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        amap = {}
    groups: dict = {}
    for a in pv["assets"]:
        groups.setdefault(amap.get(a["product"], "未分區"), []).append(a)
    areas = [{"area": k, "assets": v, "n_alarm": sum(1 for x in v if x["status"] == "alarm")}
             for k, v in groups.items()]
    return {**pv, "areas": areas, "configured": bool(amap)}


def incidents_to_csv(incidents: list[dict]) -> str:
    """事件清單 → CSV 字串（工程師/處長匯出、稽核留痕，P1）。

    P1-3：既有欄位順序不變，後面加 closed_by（關案人；舊紀錄寫「舊紀錄未記錄關案人…」）、reopen_count、
    status_rev、history（處理歷程，同一格內每筆以「｜」分隔）；開頭加 BOM，Excel 直接開啟中文不亂碼。
    """
    import csv
    import io

    cols = ["id", "product", "kind", "detected_at", "opened_at", "severity", "status", "health", "confidence",
            "top_cause", "ack_by", "ack_at", "closed_at", "mttr_sec", "close_reason", "close_note",
            "closed_by", "reopen_count", "status_rev", "history"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for it in incidents:
        w.writerow({**it, "closed_by": closed_by_text(it), "reopen_count": it.get("reopen_count", 0),
                    "status_rev": it.get("status_rev", 0), "history": "｜".join(history_lines(it))})
    return "\ufeff" + buf.getvalue()


def timeline_to_csv(points: list[dict], *, stop_gap_minutes: float | None = None,
                    stop_gap_source: str | None = None) -> str:
    """健康時間線 → CSV 字串（匯出窗級指標，P1）。

    stop_gap_minutes：評分當下使用的停機門檻（判斷規則設定）；給了就逐列加 stop_gap_minutes 欄，事後可追溯（2026-10）。
    stop_gap_source：給了就逐列加 stop_gap_source 欄（line＝本線設定、global＝全系統預設；P1-0）。
    2026-10 P1-6（A2）：``region`` 欄（照標準答案貼的標籤）改成 ``segment, reentry, reentry_zh``（位置不變），值直接讀
    point 的同名欄位（``score_timeline`` 已寫好；缺就空白）——CSV 不自己產生文字，與畫面同一份。
    GAP-R1.1.1.2-a：最後一欄 invalid_inputs＝無法判讀的段被標的欄與種類（例 ``TI101:stuck;PRES:invalid``），畫面看得出卡值
    與無效值，匯出也分得出來。
    """
    import csv
    import io

    cols = ["ts", "start", "end", "segment", "reentry", "reentry_zh", "health_index", "confidence", "spe_mean", "t2_mean", "gsi_mean",
            "raw_alarm", "persisted_alarm", "status", "reasons", "model_version", "evaluated_at", "evidence_id"]
    extra: dict = {}
    if stop_gap_minutes is not None:
        extra["stop_gap_minutes"] = stop_gap_minutes
    if stop_gap_source is not None:
        extra["stop_gap_source"] = stop_gap_source
    cols += list(extra)
    cols.append("invalid_inputs")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for p in points:
        w.writerow({**p, **extra, "invalid_inputs": _validity.csv_text(p.get("invalid_inputs"))})
    return buf.getvalue()


def timeline_status(timeline: dict) -> str:
    points = timeline.get("all_points", timeline.get("points", []))
    if timeline.get("n_alarms", 0):
        base = f"⚠ {timeline['n_alarms']} 個持續告警窗"
    elif not points or any(p.get("status") == "unavailable" for p in points):
        base = "— 部分或全部資料無法判斷，不能確認全程健康"
    elif any(p.get("raw_alarm") for p in points):
        base = "⚠ 偏移訊號待確認，尚未達持續告警條件"
    else:
        base = "已評分時段未觸發製程告警"
    extras = timeline_disclosures(timeline)
    return base + ("。" + "；".join(extras) if extras else "")


def timeline_disclosures(timeline: dict) -> list[str]:
    """2026-10 P0-8：未評分、掉筆、短回歸段、適用產品等揭露（每項為 0 就不列）。舊 dict 沒有這些欄位時回空清單。"""
    out = []
    by = timeline.get("n_excluded_by_reason") or {}
    parts = [f"{_EXCLUDED_ZH[k]} {by[k]} 段" for k in _EXCLUDED_ORDER if by.get(k)]
    if parts:
        out.append("另有" + "、".join(parts) + "未評分")
    if timeline.get("n_short_gaps"):
        out.append(f"另有 {timeline['n_short_gaps']} 處短暫掉筆（短於停機門檻），未切段")
    closed = sum(1 for u in timeline.get("unconfirmed_segments") or [] if u.get("closed"))
    if closed:
        out.append(f"{closed} 段回到此產品後太短，未能確認是否持續偏移")
    if "model_grades" in timeline and timeline["model_grades"] is None:
        out.append("此模型未記錄訓練產品，無法排除其他產品的時段")
    for g in timeline.get("thin_training_grades") or []:
        out.append(f"訓練資料含少量產品 {g}（不足一窗），{g} 的時段也會被評分；請確認正常基準段沒有圈到其他產品")
    out.extend(timeline.get("warnings") or [])
    return out


# ====== 增量7：模型 registry orchestration（製程/模型解耦；UI 殼只呼叫本層）======
# 設計與不變式見 docs/design/model_registry_design.md（已 3 紅隊複審）。assets.AssetStore 管狀態，本層接資料集評分。

def create_process(registry_path: str, *, display_name: str, dataset: str, by: str = "未具名",
                   at: str, area: str | None = None, reserved=()) -> dict:
    """建立製程（placeholder，先無模型）。dataset 必須已註冊。reserved＝登錄外仍被使用的代號（P0-4）。回傳 process record。"""
    return AssetStore(registry_path).create_process(display_name=display_name, dataset=dataset, by=by, at=at, area=area,
                                                    reserved=reserved)


def _artifact_exists(process_id: str, stem: str) -> dict:
    return {"saved": False, "acceptance": {"available": False}, "process_id": process_id,
            "block_reason": "artifact_exists",
            "message": f"模型檔 {stem}.joblib 已存在（不屬於目前登錄），為避免覆蓋舊模型，本次未建立。"
                       "請工程師執行 verify 查看，把該檔移到別處（不要刪除）後重試。"}


def own_data_block(dataset: str, golden, *, window: int, features: list[str] | None = None,
                   confirmation: dict | None = None) -> dict | None:
    """自家資料（``ws-``）建模前的兩道關（2026-10 P1-7，監控設計 §5.2 ①②）：回傳擋下的結果（同
    ``build_model_for_process`` 沒存檔時的格式，不含 process_id），可以建模回 None。不寫任何檔；精靈在建立產線之前
    也呼叫它（不過就不留下空產線），``build_model_for_process`` 再判斷一次（權威）。

    ① 選段先過 ``candidate_workspace.training_problems``（與資料管理「建立候選」同一套規則、訊息逐字相同；長度要
    2×建模最少列數，因為前半訓練、後半檢查誤報）：整個選段都不能有無效值——不讓深處的英文錯誤
    （holdout contains unavailable windows）浮到畫面。② 人工確認：穩態、產品合格、核對人、依據都要有
    （自家資料沒有標準答案，正常基準段只能靠人確認）。golden＝UI 規格或已解析的引數（mask／(s,e)）。"""
    from ..adapters.dataframe import _resolve_golden
    from .candidate_workspace import training_problems
    from . import workspace_datasets as _wsd

    garg = (golden if isinstance(golden, (np.ndarray, tuple))
            else golden_arg_from_spec(dataset, golden, window=window, features=features))
    ds, gt = registry.build(dataset)
    fr = ds.frame
    cols = [c for c in gt.x_columns if not features or c in features]
    remedy = ("自家資料的正常基準段必須是同一產品、同一生產段、穩態、連續不中斷、沒有無效值的一段（和資料管理「建立候選」"
              "同一套規則）；請改選範圍，或用自動建議。建模精靈用前半訓練、後半檢查誤報，所以選段要是建模最少列數的 2 倍。")
    rows = np.flatnonzero(np.asarray(_resolve_golden(garg, len(fr)), dtype=bool))
    if not rows.size or rows[-1] - rows[0] + 1 != rows.size:
        problems = ["正常基準段必須是連續的一段（沒有選到資料，或選了好幾段不相連的資料）。"]
    else:
        info = _wsd.snapshot_info(dataset) or {}
        problems = training_problems(fr.iloc[rows], product=str(fr[GRADE_LABEL].iloc[rows[0]]),
                                     cadence=float(info.get("sample_seconds") or 0), columns=cols,
                                     summary=info.get("summary"), minimum=2 * _wsd.minimum_rows(window, len(cols)),
                                     positions=rows)  # P1-M4 收尾：無效值的建議用精靈滑桿的位置說
    if problems:
        reason = "選的正常基準段不符合規則：" + " ".join(problems)
        return {"saved": False, "acceptance": {"available": False, "error": reason}, "block_reason": "baseline_invalid",
                "block_message": {"reason": reason, "remedy": remedy}}
    c = confirmation or {}
    if (c.get("stable") is not True or c.get("qualified") is not True or not str(c.get("actor") or "").strip()
            or not str(c.get("note") or "").strip()):
        reason = ("請在第②關勾選「我確認這段期間是穩態正常生產」與「我確認這段期間的產品合格」，並填核對人與依據"
                  "（自家資料沒有標準答案，正常基準段是否正常只能靠人確認）。")
        return {"saved": False, "acceptance": {"available": False, "error": reason},
                "block_reason": "confirmation_required",
                "block_message": {"reason": reason, "remedy": "確認紀錄會隨模型保存（核對人、依據），之後可追溯。"}}
    return None


def _own_provenance(dataset: str, bundle, confirmation: dict) -> dict:
    """自家資料模型的來源紀錄（T-W12）：資料版本、機台、單位、取樣、時區、人工確認、適用產品（訓練列的產品）。"""
    from . import workspace_datasets as _wsd
    from .data_workspace import _json

    info = _wsd.snapshot_info(dataset) or {}
    ds, _gt = registry.build(dataset)
    rows = list(bundle.training_rows or [])
    products = sorted({str(g) for g in ds.frame[GRADE_LABEL].iloc[rows]}) if rows else []
    mapping = info.get("mapping") or {}
    cols = list(bundle.x_columns)
    return {"kind": "workspace_snapshot", "dataset": dataset, "snapshot_id": info.get("snapshot_id"),
            "snapshot_title": info.get("title"), "machine": info.get("machine"), "data_sha256": info.get("data_sha256"),
            "mapping_sha256": hashlib.sha256(_json(mapping).encode()).hexdigest(), "features": cols,
            "units": {c: (mapping.get("units") or {}).get(c) for c in cols},
            "sample_seconds": info.get("sample_seconds"), "timezone": info.get("timezone"),
            "applicable_products": products,
            "confirmation": {"stable": True, "qualified": True, "actor": str(confirmation["actor"]).strip(),
                             "note": str(confirmation["note"]).strip()}}


def _baseline_span(dataset: str, garg) -> dict | None:
    """自家資料建模時選的正常基準段（TF-2 (c)）：garg 是 (起, 迄) 或已解析的 bool mask（自家資料一定連續，
    ``own_data_block`` 已擋）。回 ``workspace_datasets.selection_span``；讀不到回 None（模型資訊照舊，不猜）。"""
    from . import workspace_datasets as _wsd
    if isinstance(garg, tuple):
        s, e = int(garg[0]), int(garg[1])
    else:
        idx = np.flatnonzero(np.asarray(garg, dtype=bool))
        if not idx.size:
            return None
        s, e = int(idx[0]), int(idx[-1]) + 1
    try:
        return _wsd.selection_span(dataset, s, e)
    except (KeyError, ValueError, OSError):
        return None


def build_model_for_process(registry_path: str, models_dir: str, process_id: str, *, golden, window: int,
                            by: str = "未具名", at: str, holdout_frac: float = 0.5,
                            features: list[str] | None = None, policy: dict | None = None,
                            confirmation: dict | None = None) -> dict:
    """為製程建立/更換模型（重建基準）：驗收 → 存版本化 bundle → 登錄成**待啟用版本**（不動現役）。

    2026-10 第三步 3c（使用者裁決 D2：建模與啟用分開）：誤報、Y 誤報、偵測力都**不再擋存檔**；驗收能跑完就存檔、
    ``record_build(activate=False)``，之後由 ``activate_model_for_process`` 依啟用關卡（目前設定）設為現役。
    證據不足的模型可存成候選，但不能設為現役。驗收跑不起來時維持 ``saved=False``、``block_reason="acceptance_unavailable"``。
    更換模型＝同製程再建一次（version 單調+1；舊現役在新版本啟用前照常使用）。acceptance 快照存入 model record
    供歷史頁判 rollback（紅隊 RT-3）。golden 可為 (s,e) / "auto" / {"segments":[...]}（接出 mask/auto 選法）。
    features：監控特徵子集（None→全用）；驗收與建模同步用此子集。policy：建模當下的判斷規則快照
    （``policy.snapshot``；None→預設值），同時是本次回傳的啟用判定所用的「目前設定」。
    回傳 {saved, pending, acceptance, model, build, activation: {allowed, unverified, blockers, data_limited_note}}。

    自家資料（``ws-`` 資料集，2026-10 P1-7，監控設計 §5.2）：先過 ``own_data_block``（正常基準段規則與人工確認
    confirmation＝{stable, qualified, actor, note}），不過就不建模、``saved=False``、``block_reason``＝baseline_invalid／
    confirmation_required、``block_message`` 寫真正原因；建模後模型檔與登錄紀錄一起存 ``applicable_products``、
    ``provenance``（T-W12）。自家資料沒有標準答案：驗收必為前後各半（no_truth）、偵測力未驗證；P1-M4b 起這一條可以
    勾確認、填理由後啟用為現役（效能未驗證）（``activation.describe`` 的 ``unverified``；使用者裁決 Q-M1 (b)），其他關卡不變。
    """
    if policy is None:
        policy = _policy.snapshot(None, at=at, line=None)
    store = AssetStore(registry_path)
    p = store.get_process(process_id)
    snap_line = policy.get("line")
    if snap_line is not None and (snap_line.get("id") != p["id"]
                                  or (snap_line.get("created_at") or None) != (p.get("created_at") or None)):
        # P1-0 §3.2：快照取的是另一條線（或同代號的舊線）的停機門檻，用它建模會讓驗收與這條線的上線口徑不同
        raise ValueError("建模用的設定快照屬於另一條線（或同代號的舊線），未建模。")
    dataset = p["dataset"]
    from . import workspace_datasets as _wsd
    own = _wsd.is_own(dataset)
    try:
        garg = golden_arg_from_spec(dataset, golden, window=int(window),
                                    features=features)  # spec → build 引數（連續/勾選 mask/自動）
        block = own_data_block(dataset, garg, window=int(window), features=features,
                               confirmation=confirmation) if own else None
    except _wsd.WorkspaceDataUnavailable as exc:  # 找不到資料版本：明講，不建模
        return {"saved": False, "acceptance": {"available": False, "error": str(exc)}, "process_id": process_id,
                "block_reason": "data_unavailable", "block_message": {"reason": str(exc), "remedy": ""}}
    if block is not None:
        return {**block, "process_id": process_id}
    version = int(p["next_version"])  # peek：build_and_save_model 不動 registry，record_build 會給同號（下方 assert）
    # 驗收對齊使用者選的 golden + 子集（非固定真值段）→ 季節性/時序資料圈平穩段即可過 FPR gate
    stem = f"{process_id}__v{version}"
    path = os.path.join(models_dir, f"{stem}.joblib")
    if os.path.exists(path):  # P0-4：絕不覆寫已存在的模型檔（可能是舊登錄或備份還原要用的那一份）
        return _artifact_exists(process_id, stem)
    try:
        report, bundle = acceptance_from_dataset(dataset, holdout_frac=holdout_frac, window=int(window),
                                                 features=features, golden=garg, policy=policy,
                                                 created_at=at, product=stem, return_bundle=True)
        acc = _acceptance_dict(report)
    except (ValueError, RuntimeError) as exc:
        return {"saved": False, "acceptance": {"available": False, "error": str(exc)},
                "process_id": process_id, "block_reason": "acceptance_unavailable"}
    # 治理（2026-10 第三步 3c，D2）：誤報（段外／段內、持續／單次）、Y 側誤報、偵測力都改在「啟用」時把關
    # （activation.activation_blockers，依啟用當下的設定）；存檔不再是關卡，證據不足的版本也存成待啟用供查看與回播。
    os.makedirs(models_dir, exist_ok=True)
    if os.path.exists(path):  # 驗收期間才出現的同名檔：同樣不覆寫
        return _artifact_exists(process_id, stem)
    provenance = None
    if own:  # P1-7（T-W12）：適用產品與來源紀錄隨模型檔與登錄紀錄保存（不入指紋）
        provenance = _own_provenance(dataset, bundle, confirmation or {})
        span = _baseline_span(dataset, garg)  # TF-2 (c)：建模時選的正常基準段（列號與精靈拉桿相同）、資料時間、產品
        if span is not None:
            provenance["baseline_span"] = span
        bundle.applicable_products = list(provenance["applicable_products"])
        bundle.provenance = provenance
    save(bundle, path)  # Save the exact accepted artifact; never refit on holdout.
    rows = bundle.training_rows
    m = {"bundle_path": path, "product": stem, "golden_range": [rows[0], rows[-1] + 1],
         "n_golden": len(rows), "fingerprint_hi": bundle.fingerprint_hi,
         "has_y_health": bundle.y_health is not None, "x_columns": list(bundle.x_columns), "window": bundle.window}
    rec = store.record_build(process_id, path=f"{stem}.joblib", dataset=dataset, golden_range=m["golden_range"],
                             fingerprint_hi=m["fingerprint_hi"], has_y_health=m["has_y_health"],
                             acceptance=acc if acc.get("available") else None, by=by, at=at, activate=False,
                             provenance=provenance, x_columns=list(bundle.x_columns),
                             window=bundle.window)  # A7：版本表兩欄（＝上面 m 的兩鍵）
    if rec["version"] != version:  # fail-loud：版本 peek 與登錄不一致（registry 被並發改動）
        raise RuntimeError(f"版本不一致：peek v{version} vs 登錄 v{rec['version']}")
    gate = activation.describe(rec["acceptance"], activation.criteria_from_values(policy.get("values") or {}))
    try:  # A7（設計 §3.5-I）：建模結果訊息的卡值提醒用（不寫進登錄）；取樣間隔讀不到 → None
        every = sample_seconds(dataset)
    except Exception:  # noqa: BLE001 —— 只少換算成時間
        every = None
    m["validity"] = {"thresholds": _validity.thresholds(bundle, _validity.acceptance_context(policy)["multiplier"]),
                     "n_train": int(len(bundle.training_rows or [])), "sample_seconds": every}
    return {"saved": True, "pending": True, "acceptance": acc, "model": rec, "build": m, "process_id": process_id,
            "activation": gate}


def activate_model_for_process(registry_path: str, models_dir: str, data_dir, model_id: str, *, by: str, at: str,
                               note: str = "", storage_ctx=None, acknowledge_unverified: bool = False) -> dict:
    """把待啟用版本設為現役（2026-10 第三步 3c，使用者裁決 D2）。回傳更新後的模型紀錄。

    依序：資料不見或損壞時不寫（``storage.require_writable``）→ 讀**目前**判斷規則（損壞拋錯，不用預設值）→
    綁定工作區使用版本的線拒絕（首頁看的是工作區版本，啟用不會生效）→ 模型檔存在且指紋相符 →
    ``AssetStore.activate_model``（關卡在 registry 層：版本檢查、啟用條件，不符拋 ``ActivationBlocked``）。
    ``acknowledge_unverified``（P1-M4b）：畫面上「我了解這個模型抓偏移的能力沒有驗證過」的勾選，原樣傳給 registry。
    """
    from . import storage
    from .replay_workspace import ReplayWorkspace
    ctx = storage_ctx or storage.StorageContext(
        models_dir=str(models_dir), data_dir=str(data_dir), registry_path=str(registry_path),
        incidents_path=os.path.join(str(models_dir), "incidents.json"))
    storage.require_writable(ctx, "registry_write")
    try:
        criteria = activation.criteria_from_values(_policy.read(data_dir)["values"])
    except _policy.PolicyUnreadable as exc:
        raise ValueError(f"判斷規則設定檔無法讀取，不能判斷啟用條件，這次沒有啟用：{exc}") from exc
    store = AssetStore(registry_path)
    m = next((x for q in store.list_processes(include_deleted=True)
              for x in store.list_models(q["id"], include_deleted=True) if x["id"] == model_id), None)
    if m is None:
        raise KeyError(f"找不到模型 '{model_id}'")
    if ReplayWorkspace(data_dir).head(registry_path, m["process_id"]):
        raise ValueError("此製程已有工作區使用版本，啟用不會改變首頁；請從「資料管理 → 驗證與使用版本」更換。")
    load(os.path.join(models_dir, m["path"]), verify=True)  # 模型檔不見或被換掉：拋錯，不啟用
    rec = store.activate_model(model_id, by=by, at=at, note=note, criteria=criteria,
                               acknowledge_unverified=acknowledge_unverified)
    try:
        storage.remember(ctx, storage.inspect(ctx))
    except OSError:
        pass  # 記錄失敗不影響啟用；下一次刷新首頁會再記
    return rec


def rollback_current_model(registry_path: str, models_dir: str, data_dir, process_id: str, *, from_id: str,
                           to_id: str, by: str, reason: str, at: str, storage_ctx=None) -> dict:
    """「退回上一個啟用過的版本」（A7）：與 activate_model_for_process 同等的包裝；按鈕只能呼叫這一個（不得接
    demo.delete_model）。依序檢查，任何一項不符拋錯（ValueError／KeyError／OSError），登錄不變：
    資料不見或損壞不寫、上次用的工作區使用版本沒有被搬走 → 沒有工作區使用版本（含無法判斷）→ 產線沒刪 → 畫面上的
    現役與目標仍成立 → 目標模型檔存在、指紋重放相符，而且和登錄紀錄的指紋（與參數、窗長）相同 → 綁了資料來源的線，
    目標和資料來源契約相符 → AssetStore.rollback_current（姓名、理由、再比一次 id、寫稽核）。回傳 {"from", "to"}。

    退回不重跑啟用關卡（規格 §11 D3：恢復的是先前核可過的狀態；畫面照實寫目前規則看得結果）。"""
    import sqlite3
    from . import storage
    from .ingest import SourceCatalog, SourceError
    from .replay_workspace import ReplayWorkspace
    ctx = storage_ctx or storage.StorageContext(
        models_dir=str(models_dir), data_dir=str(data_dir), registry_path=str(registry_path),
        incidents_path=os.path.join(str(models_dir), "incidents.json"))
    st = storage.require_writable(ctx, "registry_write")
    if process_id in st.lines:  # 上次用的工作區使用版本被搬走：自動監控對這條線報錯，退回等於沒生效（§11 D30）
        raise ValueError(f"這條線上次使用的版本找不到，退回不會生效，這次沒有退回：{st.lines[process_id]}")
    try:
        head = ReplayWorkspace(data_dir).head(registry_path, process_id)
    except (ValueError, sqlite3.Error, OSError) as exc:
        raise ValueError(f"這條線的使用版本無法判斷（{exc}），這次沒有退回；請到「資料管理 → 驗證與使用版本」處理。") from exc
    if head:
        raise ValueError("此製程已有工作區使用版本，退回不會改變首頁；要換版本請到「資料管理 → 驗證與使用版本」回退。")
    store = AssetStore(registry_path)
    p = store.get_process(process_id)
    if p["deleted"]:
        raise ValueError(f"「{p['display_name']}」已移除，不能退回。")
    models = store.list_models(process_id, include_deleted=True)
    cur_id = p["current_model_id"]
    target = rollback_target(models, cur_id)
    if target is None and cur_id == from_id:
        raise ValueError("沒有可以退回的版本（要有另一個較舊、啟用過、還沒刪除的版本），這次沒有退回。")
    m_cur = next((m for m in models if m["id"] == cur_id), None)
    if cur_id != from_id or target is None or target["id"] != to_id:
        def label(m):
            return "（沒有）" if m is None else f"v{m['version']}"
        raise RollbackStale(f"畫面上的版本已經不是目前的狀態（現役是 {label(m_cur)}，可以退回的是 {label(target)}），"
                            "這次沒有退回；請重新整理這一頁再確認。")
    try:
        bundle = load(os.path.join(models_dir, target["path"]), verify=True)
    except Exception as exc:  # noqa: BLE001 —— 不見、壞掉、指紋重放不符都是「不能退回」
        raise ValueError(f"v{target['version']} 的模型檔不見或被換過，不能退回：{exc}") from exc
    # 和登錄紀錄比（verify 只比模型檔自己存的指紋，換成另一個完好的模型檔照樣通過；啟用有同一缺口，屬既有問題不改）
    window = int(getattr(bundle, "window", None) or bundle.config.drift_window)
    if (round(float(bundle.fingerprint_hi), 4) != target["fingerprint_hi"]
            or (target.get("x_columns") is not None and [str(c) for c in bundle.x_columns] != target["x_columns"])
            or (target.get("window") is not None and window != target["window"])):
        raise ValueError(f"v{target['version']} 的模型檔和登錄紀錄不符（可能被換過），不能退回。")
    cat = SourceCatalog(data_dir)  # 資料來源契約（設計疑點 2，§11 D2）
    try:
        binding = cat.binding_for(_policy.line_ref(p))
    except (SourceError, sqlite3.Error, OSError, ValueError) as exc:
        raise ValueError(f"讀不到這條線的資料來源紀錄，無法確認退回後的版本和資料來源是否相符，這次沒有退回：{exc}") from exc
    if binding is not None:
        problems = cat.contract_problems(binding, bundle, target)  # columns=None：登錄模型與資料流同名
        if problems:
            p_cur = m_cur["version"] if m_cur is not None else "?"
            raise ValueError(
                f"退回後的 v{target['version']} 和這條線綁定的資料來源不相符，自動監控會停止評分，這次沒有退回："
                f"{'；'.join(problems)}。這條線的資料來源是在 v{p_cur} 期間綁定或改綁的，只列了 v{p_cur} 的參數；"
                "退回前沒辦法把少掉的參數加回去（改綁時列的是現役版本的參數）。請改走「重建一個含這些參數的版本並啟用」，"
                "啟用後到產線頁「資料來源」按「儲存改綁這條線的資料來源」重新存一次。")
    rec = store.rollback_current(process_id, expected_current_id=from_id, expected_target_id=to_id, by=by,
                                 reason=reason, at=at)
    try:
        storage.remember(ctx, storage.inspect(ctx))
    except OSError:
        pass  # 記錄失敗不影響退回；下一次刷新首頁會再記
    return rec


def delete_model(registry_path: str, model_id: str, *, reason: str = "", by: str = "未具名", at: str) -> dict:
    """軟刪除單一模型版本（只翻旗標不刪檔；若為現役→current 退回最高版未刪）。"""
    return AssetStore(registry_path).soft_delete_model(model_id, reason=reason, by=by, at=at)


def delete_process(registry_path: str, process_id: str, *, reason: str = "", by: str = "未具名", at: str,
                   incidents_path: str | None = None) -> dict:
    """軟刪除製程（完全隱藏，只在歷史可見）；給 incidents_path 則強制關閉其孤兒 active 事件。"""
    store = IncidentStore(incidents_path) if incidents_path else None
    return AssetStore(registry_path).soft_delete_process(process_id, reason=reason, by=by, at=at, incident_store=store)


DISCARD_REASON = "建模沒有完成，系統收回"  # 已移除清單用這個開頭認出「系統收回」的線（畫面流程定稿 G3 §4.2）


def discard_reason(attempt: int) -> str:
    """收回的稽核理由（G3 §4.2）：寫明同一次精靈第幾次嘗試，「建立、收回、建立、收回」看得出是同一次重試。"""
    return f"{DISCARD_REASON}（同一次精靈第 {int(attempt)} 次嘗試）"


def discard_new_process(registry_path: str, data_dir, process_id: str, *, created_at: str, by: str, at: str,
                        attempt: int = 1, line_policy_version: int | None = None) -> dict:
    """精靈建模沒有完成時，收回「這一下剛建、一個版本都沒有」的產線（畫面流程定稿 G3 §4.2；不留空殼）。

    防呆（任一不成立就拋 ValueError、什麼都不改）：登錄裡有這條線、未刪除、建立時間等於這一次建立時的值（P0-2 身分＝
    代號＋建立時間）、登錄裡這條線**沒有任何模型紀錄（含已刪除的）**。
    動作：line_policy_version 不是 None（這一下已寫入這條線的停機門檻，值＝寫入後的設定版本號）→ 先用
    ``policy.update_line(..., None)`` 清掉這條線的設定（避免留下「沒有產線在使用的設定」；版本號不符＝別人改過，
    拋錯、不收回）；再 ``AssetStore.soft_delete_process``（軟刪除、稽核留紀錄，不是永久刪除）。兩筆稽核都記 by。
    回傳 ``{"process": 收回的紀錄, "policy_cleared": bool, "reason": 稽核理由}``。"""
    store = AssetStore(registry_path)
    try:
        p = store.get_process(process_id)
    except KeyError:
        raise ValueError(f"登錄裡找不到這條線（{process_id}），沒有收回。") from None
    if p.get("deleted"):
        raise ValueError(f"「{p['display_name']}」已移除，沒有再收回一次。")
    if p.get("created_at") != created_at:
        raise ValueError(f"「{p['display_name']}」的建立時間和這次建立的不同（是另一條同代號的線），沒有收回。")
    if store.list_models(process_id, include_deleted=True):
        raise ValueError(f"「{p['display_name']}」已有模型紀錄，不能當成空殼收回。")
    reason = discard_reason(attempt)
    cleared = False
    if line_policy_version is not None:
        _policy.update_line(data_dir, "stop_gap_minutes", _policy.line_ref(p), None, by=by,
                            reason=f"{reason}，一併清除這條線的停機門檻", expected_version=int(line_policy_version),
                            at=at)
        cleared = True
    rec = store.soft_delete_process(process_id, reason=reason, by=by, at=at)
    return {"process": rec, "policy_cleared": cleared, "reason": reason}


def discarded_reasons(registry_path: str) -> dict:
    """系統收回的線 → 收回理由（G3 §4.2；已移除清單直接寫原因）。看每條線**最後一次**移除的稽核：之後被還原又被人移除
    的線不算；理由取稽核 detail 的 ``reason=`` 段（``AssetStore.soft_delete_process`` 的寫法）。"""
    last: dict = {}
    for a in AssetStore(registry_path).audit_log():  # 新 → 舊
        if a.get("action") == "delete_process" and a.get("process_id") not in last:
            last[a.get("process_id")] = str(a.get("detail") or "")
    prefix = "reason=" + DISCARD_REASON
    return {pid: d[len("reason="):].split("；關閉孤兒事件")[0] for pid, d in last.items() if d.startswith(prefix)}


def restore_process(registry_path: str, process_id: str, *, by: str = "未具名", at: str) -> dict:
    """還原被軟刪除的製程（入口在歷史/稽核頁）。"""
    return AssetStore(registry_path).restore_process(process_id, by=by, at=at)


def model_history(registry_path: str, process_id: str, *, incidents_path: str | None = None) -> dict:
    """模型歷史監控紀錄：版本清單(含 acceptance 快照) + 稽核 log + 該製程服役期 incidents（紅隊 RT-3）。"""
    h = AssetStore(registry_path).history(process_id)
    incs = IncidentStore(incidents_path).list(product=process_id) if incidents_path else []
    return {**h, "incidents": incs}


def _current_window_detail(b, frame, w: int, stop_gap_minutes: float,
                           validity: dict | None = None) -> tuple[WindowScore, dict]:
    """首頁燈（2026-10 P0-9）：與 score_timeline 同格線、同分段、同一個 poll_once 計數的「最後一個可評分窗」。

    持續告警 ⇔ 該窗連續計數 ≥ k ⇔ 最後 k 窗都單次超標、在同一段、中間沒有不可評分的窗；所以從第 last−k+1 窗、
    計數 0 起跑，結果和從頭回播相同。快速路徑：先只評最後一窗；沒超標就是 0（健康的線只評 1 窗），
    超標才補評前 k−1 窗（共 1+k 窗）。計數一律由 poll_once 算，不另寫一套。最後不足一窗的列等下次（同線上 runner）。
    GAP-R1.1.1.2-a（A7）：評分前做卡值檢查（validity；None＝預設，與時間線同一個 flags），回傳 (窗, 明細)；明細＝這一窗
    無法判讀時被標的欄與種類（``ValiditySource.detail``），評得到分時是空的。
    """
    segs = _timeline_segments(b, frame, w, stop_gap_minutes)[0]
    complete = len(frame) // w  # 時間線的格線：[j*w, (j+1)*w)

    def ok(j):
        ids = segs[j * w:(j + 1) * w]
        return ids.min() >= 0 and ids.min() == ids.max()
    last = next((j for j in range(complete - 1, -1, -1) if ok(j)), None)
    if last is None:
        raise ValueError("no applicable complete window")
    end = (last + 1) * w
    ctx = validity or _validity.default_context()
    th = _validity.thresholds(b, ctx["multiplier"])
    cols = list(b.x_columns)
    # S1：與時間線、下鑽同樣對整份算（階梯要看出去那一步；D6）
    ts = [str(t) for t in frame[TIMESTAMP]] if TIMESTAMP in frame.columns else None
    vf = _validity.flags(frame[cols].to_numpy(dtype=float), columns=cols, thresholds=th, ctx=ctx, timestamps=ts)
    src = _validity.ValiditySource(FrameSource(frame.iloc[:end], b.x_columns), vf)

    def run(first):
        scores, _ = poll_once(b, src, RunnerState(cursor=first * w), window=w, segments=segs[:end])
        return scores[-1]
    s = run(last)
    k = resolve_persistence_k(b)
    if s.raw_alarm and k > 1:
        s = run(max(0, last - k + 1))  # 單窗超標才補評前 k-1 窗（最後一窗重評，共 1+k 窗）
    return s, (src.detail(s.start, s.end) if s.status == "unavailable" else {})


def _current_window(b, frame, w: int, stop_gap_minutes: float) -> WindowScore:
    """舊入口（簽名與回傳型別不變；``tests/test_demo.py`` 直接呼叫）：``_current_window_detail`` 的窗，用預設卡值設定。"""
    return _current_window_detail(b, frame, w, stop_gap_minutes)[0]


def _score_current(models_dir: str, model_rec: dict, window: int, extra: dict | None = None, *,
                   stop_gap_minutes: float, stop_gap_source: str | None = None, line_name: str | None = None,
                   pid: str | None = None, validity: dict | None = None) -> tuple:
    """評現役模型的首頁燈。回傳 (health, alarm, status)；資料源/檔不可得→(None,None,'data_unavailable')。

    2026-10 P0-9：與時間線、產線明細、異常證據同一套定義——「最後一個可評分窗是否為持續告警」（連續 k 段超標），
    不再是「最後 w 列單次超標」。有傳 ``extra``（dict）時填入 pending（最後一窗單次超標、尚未持續）、
    evidence_time（該窗結束的資料時間）、window_start／window_end；停機門檻不大於資料取樣間隔而無法判斷時，
    填入 unavailable_reason（白話原因的短版，首頁窄欄顯示）與 stop_gap_conflict＝{sample_seconds, suggest}（首頁據此放
    「設定這條線的停機門檻」按鈕；P1-0）。stop_gap_minutes＝這條線的停機門檻（**必填**；None 在進入 try 之前就拋
    TypeError，不會被吞成「資料不可得」）。
    2026-10 P1-6 C1：有燈號時另填 reentry_watch（剛換線回來、完整時段不到 2 個；None＝不提示）或 reentry_watch_error
    （提示算不出來；``_reentry_watch_safe`` 自己接住例外，燈號不變）。
    GAP-R1.1.1.2-a：最後一段因儀表的值不能用而無法判讀 → extra 填原因句與 data_quality（卡值、資料來源凍結），首頁建議
    下一步與主按鈕據此改（workbench.overview）；只有無效值時填原因句（列號），沒有 data_quality。``validity``＝卡值檢查的
    評分設定（呼叫端算好；None＝預設）。
    """
    stop = _require_stop_gap(stop_gap_minutes)
    try:
        b = load(os.path.join(models_dir, model_rec["path"]))
        w = getattr(b, "window", None) or window  # A20：燈用該模型 bundle.window（單一真相），無則退回傳入
        try:
            ds, _gt = registry.build(model_rec["dataset"])
        except ValueError as exc:  # P1-7：自家資料的資料版本找不到 → 首頁明講（P0-3），不只是灰燈
            from .workspace_datasets import WorkspaceDataUnavailable
            if extra is not None and isinstance(exc, WorkspaceDataUnavailable):
                # P1-M4 收尾：資料版本紀錄整筆找不到時用模型紀錄存的標題，不印內部代號
                title = (model_rec.get("provenance") or {}).get("snapshot_title")
                extra["unavailable_reason"] = exc.text(title).split("。")[0] + "。"
            raise
        conflict = stop_gap_conflict(ds.frame, stop_gap_minutes=stop)
        if conflict is not None:  # 每一筆都會被判成停機：無法判斷，但原因要講對（不是停機）
            if extra is not None:
                extra["unavailable_reason"] = stop_gap_conflict_message(conflict, stop, source=stop_gap_source,
                                                                        line_name=line_name, short=True)
                extra["stop_gap_conflict"] = {"sample_seconds": conflict, "suggest": suggest_stop_gap_minutes(conflict)}
            raise ValueError("stop gap threshold not above sampling interval")
        s, detail = _current_window_detail(b, ds.frame, w, stop, validity=validity)
        if s.status == "unavailable" or s.health_index is None:
            if extra is not None and detail:
                ts_col = ds.frame[TIMESTAMP] if TIMESTAMP in ds.frame.columns else None
                ts_end = str(ts_col.iloc[s.end - 1]) if ts_col is not None else None
                dq = _validity.quality_of(detail, n_columns=len(b.x_columns))
                if dq is not None:
                    extra.update(unavailable_reason=_validity.quality_text(dq, kind="reason"), data_quality=dq,
                                 evidence_time=ts_end, window_start=s.start, window_end=s.end)
                else:  # 純無效值：寫法比照資料流的純無效值句，用列號代替原檔位置
                    where = "；".join(f"{c} 在第 {v.get('first_row')}–{v.get('last_row')} 列" for c, v in detail.items())
                    extra.update(unavailable_reason=f"最後一段無法判讀（{where}）；下一段照常評分。",
                                 evidence_time=ts_end, window_start=s.start, window_end=s.end)
            if detail:
                return None, None, "data_unavailable"
            raise ValueError("monitoring score unavailable")
        if extra is not None:
            ts = ds.frame[TIMESTAMP] if TIMESTAMP in ds.frame.columns else None
            extra.update(pending=bool(s.raw_alarm) and not s.persisted_alarm,
                         evidence_time=str(ts.iloc[s.end - 1]) if ts is not None else None,
                         window_start=s.start, window_end=s.end)
            _reentry_watch_safe(b, ds.frame, w, stop, extra, stop_gap_source=stop_gap_source)  # P1-6 C1：燈號不動
        alarm = s.persisted_alarm
        return round(float(s.health_index), 3), alarm, ("alarm" if alarm else "healthy")
    except Exception:  # 檔損/指紋漂移/資料源不可得 → 誠實標，不杜撰健康度
        return None, None, "data_unavailable"


def _reentry_watch_safe(b, frame, w: int, stop_gap_minutes: float, extra: dict, *,
                        stop_gap_source: str | None = None) -> None:
    """首頁「換線回來觀察中」（2026-10 P1-6 批次 C1；設計 §4.2、§5.2）：資料最後一列所在段是換線（停機、維修）回來的段、
    完整時段還不到 m＝max(k, 2) 個時，在 extra 填 ``reentry_watch``＝``reentry.watch`` 的結果，另加 stop_gap_source、
    lamp_ts（燈號那一窗結束的資料時間＝已填的 evidence_time）與 text（中文由 ``reentry.watch_text`` 產生）。分段與
    ``_current_window`` 同一個 ``_timeline_segments``（同模型、同窗長、同一條線的停機門檻）；燈號計算完全不動。

    自己接住所有例外：失敗時只寫 ``extra["reentry_watch_error"]``、不填 reentry_watch、不往外拋——``_score_current``
    外層的 ``except Exception`` 會把例外吞成「資料不可得」，健康或告警的線就會變灰（第二輪 R2-M3）。"""
    try:
        segs = _timeline_segments(b, frame, w, stop_gap_minutes)[0]
        info = _reentry.watch(frame, segs, k=resolve_persistence_k(b), window=w, stop_gap_minutes=stop_gap_minutes,
                              training_rows=getattr(b, "training_rows", None))
        if info is not None:
            info = dict(info, stop_gap_source=stop_gap_source, lamp_ts=extra.get("evidence_time"))
            info["text"] = _reentry.watch_text(info)
        extra["reentry_watch"] = info
    except Exception as exc:  # noqa: BLE001 —— 只少這行提示，不影響燈號
        extra["reentry_watch_error"] = str(exc) or type(exc).__name__


def _pending_version(models: list[dict], criteria: dict | None) -> dict:
    """最高版、未刪除、**比現役新**的待啟用版本摘要（首頁「○ 待啟用（vN）」、監控設定「另有待啟用 vN」與第一個原因）；
    沒有就回空 dict。比現役舊的待啟用版本永遠不能啟用（``AssetStore.activate_model`` 拒絕），不列入提示（3c 驗證者：
    否則監控設定寫「可啟用」，版本紀錄與 registry 卻拒絕）。現役＝最高版、已啟用、未刪除（registry 不變式）。"""
    live = [int(m["version"]) for m in models if not m.get("deleted") and not m.get("pending_activation")]
    floor = max(live, default=0)
    pend = [m for m in models if m.get("pending_activation") and not m.get("deleted") and int(m["version"]) > floor]
    if not pend:
        return {}
    m = max(pend, key=lambda x: x["version"])
    info: dict = {"version": m["version"], "model_id": m["id"], "allowed": None, "first_reason": None, "more_reasons": 0,
                  "unverified": False}
    if criteria is not None:
        all_blockers = activation.activation_blockers(m.get("acceptance"), criteria)
        blockers = activation.hard_blockers(all_blockers)  # P1-M4b：可豁免的「偵測力未驗證」不算未通過
        # P0 收尾：其餘原因數也帶上，畫面寫「另有 N 項」，不能只顯示第一個把較嚴重的藏起來
        info.update(allowed=not blockers, first_reason=blockers[0]["reason"] if blockers else None,
                    more_reasons=max(0, len(blockers) - 1),
                    unverified=bool(activation.waived_blockers(all_blockers)))
    return {"pending_version": info}


def _bound_to_source(workspace_dir, p: dict) -> bool:
    """這條線（代號＋建立時間）綁了資料來源（P1-M5／M6）；讀不到資料來源紀錄 → False（由自動監控與資料來源卡明講）。"""
    import sqlite3
    from .ingest import SourceCatalog, SourceError
    ref = _policy.line_ref(p)
    if not ref or not ref.get("created_at"):
        return False
    try:
        return SourceCatalog(workspace_dir).binding_for(ref) is not None
    except (SourceError, sqlite3.Error, OSError, ValueError):
        return False


def _live_asset(a: dict, p: dict, cur: dict | None, binding: dict | None, monitor_state: dict | None,
                policy_error: str | None) -> None:
    """綁了資料來源、有現役模型（或資料管理套用版本）的線＝即時線（P1-M6）：首頁燈號＝自動監控已存的最後一個可評分段
    （``monitor.stream_asset``；與產線明細、異常證據同一份分數，C1），不呼叫 ``_score_current``（那會回播建模資料，與
    即時資料是兩回事；M22）。監控超過停擺門檻沒更新這條線 → 灰色「過期」（C2）。"""
    from . import monitor as _monitor
    if binding is not None:  # 套用版本的線綁了來源：用工作區模型即時評分（D2b），標示「效能未驗證」
        a.update({k: v for k, v in binding.items() if k not in ("status", "health", "alarm", "pending", "evidence_time")})
        a["version_label"] = (f"工作區 r{binding.get('workspace_revision')} · {activation.PERFORMANCE_UNVERIFIED}"
                              "（即時評分）")
    elif cur is not None:
        a["version"] = cur["version"]
        a["bundle_path"] = None  # 即時線不回播建模資料（產線明細、證據頁讀已存分數）
        if activation.is_unverified(cur):
            a.update(performance_unverified=True, version_label=f"模型 v{cur['version']}{activation.UNVERIFIED_TAG}")
    if policy_error:
        a.update(status="data_unavailable", workspace_error=policy_error, policy_error=policy_error)
        return
    ref = _policy.line_ref(p)
    body = ((monitor_state or {}).get("lines") or {}).get(_monitor.line_key(ref))
    a.update(_monitor.stream_asset(body, interval=(monitor_state or {}).get("interval_minutes")))


def assets_overview(registry_path: str, models_dir: str, *, incidents_path: str | None = None, window: int = 60,
                    workspace_dir=None, storage_ctx=None, only: str | None = None) -> dict:
    """總覽資料源（取代 plant_hierarchy 接 registry）：列非刪製程（含 placeholder「待建模」），健康燈**三態**
    （綠健康/紅告警/灰待建模或不可得），依 area 分組。placeholder 不進綠紅分母（紅隊：避免污染全廠健康語意）。

    回傳 {plant_status, n_assets, n_monitored, n_alarm, n_placeholder, configured, areas, assets}。
    無 registry 檔 → 空 registry（n_assets=0），前端顯「尚無製程」。
    2026-10 第三步 3c：沒有現役、但有未刪除的待啟用版本的線，加 ``pending_version``＝{version, allowed, first_reason,
    unverified}（最高版的待啟用版本；依目前判斷規則判斷，設定讀不到時只給版本號；P1-M4b：unverified＝可啟用（效能
    未驗證）、會標「效能未驗證」）。不新增燈號、仍是 placeholder，不進綠紅分母。
    欄名不用 ``pending``（那是「最後一段單次超標、待確認」）。
    P1-M4b：現役是啟用為現役（效能未驗證）的線加 ``performance_unverified`` 與 ``version_label``（「模型 vN · 效能未驗證」，
    與工作區「離線回播・效能未驗證」同一套標示）。
    有給 workspace_dir（2026-10 P0-3）：另回 storage（資料不見／損壞的判定）與 incidents_error；
    registry 或事件檔讀不到不拋錯，一條線出錯只影響那條線；最後把這次看到的身分集合記下來。
    畫面流程定稿 G3（§4.1）：每條線另給 ``active_open``（待認領件數，沒人接）與 ``active_severity``（待認領＋處理中的
    最高嚴重度；沒有未結待辦＝None），供 ``workbench.line_priority`` 排序；事件檔讀不到時與 ``active_incidents`` 一起是
    None（不知道，不當成 0）。只加欄位，燈號與其他欄位不變。
    畫面流程定稿 L1（§2.2）：``only``＝產線代號時只評這一條線（產線頁的延後摘要；原本每次評全廠，0.55 秒 × 線數），
    回傳的 asset 與全廠版逐欄相同；而且**不呼叫** ``storage.remember``（只看一條線時不能把其他線當成這次沒看到，
    保守不改身分紀錄）。預設 None＝原本的全廠行為。
    """
    store = AssetStore(registry_path)
    inc_store = IncidentStore(incidents_path) if incidents_path else None
    assets = []
    st = ctx = None
    incidents_error = None
    policy_error = None
    criteria: dict | None = activation.criteria_from_values({})  # 沒有工作區（單元測試的舊路徑）：預設值
    # P1-0：判斷規則只讀一次；每條線再用 policy.effective 取自己的停機門檻（沒有工作區＝全部用出廠預設）
    pstate: dict | None = {"values": {}, "lines": {}}
    if workspace_dir is not None:  # 判斷規則設定（停機門檻）；損壞時明講，不改用預設值
        try:
            pstate = _policy.read(workspace_dir)
            criteria = activation.criteria_from_values(pstate["values"])
        except _policy.PolicyUnreadable as exc:
            policy_error = str(exc)
            pstate = None  # 讀不到設定時畫面不得顯示預設 30 分鐘（說明改寫成「見判斷規則設定」）
            criteria = None  # 待啟用版本只給版本號，不猜能不能啟用
    stop_gap: float | None = (_policy.effective(pstate, "stop_gap_minutes", None)["value"]
                              if pstate is not None else None)  # 全系統預設（首頁說明用）
    faults_error = None  # A8（b1）：儀表例外紀錄讀不到 → 首頁頂端明講；靜態線不評分（不改用沒有例外的設定）
    if workspace_dir is not None:
        from . import instrument_faults as _faults
        try:
            _faults.read(workspace_dir)
        except _faults.FaultsUnreadable as exc:
            faults_error = str(exc)
    if workspace_dir is not None:
        from . import storage
        from .assets import RegistryUnreadable
        from .replay_workspace import OFFLINE_UNVERIFIED, ReplayWorkspace
        ctx = storage_ctx or storage.StorageContext(
            models_dir=str(models_dir), data_dir=str(workspace_dir), registry_path=str(registry_path),
            incidents_path=str(incidents_path or os.path.join(models_dir, "incidents.json")))
        st = storage.inspect(ctx)
        workspace = ReplayWorkspace(workspace_dir)
        try:
            processes = store.list_processes()
        except RegistryUnreadable:
            processes = []  # 損壞：由 storage 明講，不整頁錯誤，也不假裝是空系統
    else:
        workspace = None
        processes = store.list_processes()  # 預設不含已軟刪除（完全隱藏）
    if only is not None:  # L1：產線頁只評這一條線
        processes = [p for p in processes if p["id"] == only]
    active: dict | None = None
    active_open: dict = {}  # 畫面流程定稿 G3（§4.1）：待認領件數（沒人接）與未結待辦的最高嚴重度，首頁排序用
    active_severity: dict = {}
    backfill_open = 0
    if inc_store is not None:
        try:
            active = {}
            for i in inc_store.list():
                if i["status"] in ("open", "ack"):
                    active[i["product"]] = active.get(i["product"], 0) + 1
                    backfill_open += bool(i.get("backfill"))
                    if i["status"] == "open":
                        active_open[i["product"]] = active_open.get(i["product"], 0) + 1
                    sev, worst = i.get("severity"), active_severity.get(i["product"])
                    if sev in _SEVERITY_RANK and (worst is None or _SEVERITY_RANK[sev] > _SEVERITY_RANK[worst]):
                        active_severity[i["product"]] = sev
        except ValueError as exc:
            if workspace is None:
                raise
            active, incidents_error = None, str(exc)
    monitor_state = None
    if workspace_dir is not None:  # P1-M3（§9.1）：首頁「自動監控」列與每條線的監控小字；讀不到不影響燈號
        from . import monitor as _monitor
        try:
            monitor_state = _monitor.status(models_dir, workspace_dir)
        except Exception as exc:  # noqa: BLE001
            monitor_state = {"state": "unknown", "tone": "unknown", "text": f"自動監控狀態讀不到：{exc}", "lines": {}}
    for p in processes:
        a = {"process_id": p["id"], "display_name": p["display_name"], "dataset": p["dataset"],
             "area": p["area"], "current_model_id": p["current_model_id"], "version": None,
             "health": None, "alarm": None, "status": "placeholder", "bundle_path": None,
             "active_incidents": 0, "active_open": 0, "active_severity": None}
        if st is not None and p["id"] in st.lines:  # 上次的使用版本找不到：不退回舊模型評分
            a.update(status="data_unavailable", workspace_error=st.lines[p["id"]],
                     version_label=f"工作區（找不到上次的版本）· {OFFLINE_UNVERIFIED}")
        else:
            try:
                cur = store.current_model(p["id"])
                binding = workspace.asset(registry_path, p['id']) if workspace else None
                live = workspace_dir is not None and (binding is not None or cur is not None) and \
                    _bound_to_source(workspace_dir, p)
                if live:  # P1-M6（M22、C2）：即時線的燈號讀自動監控已存的分數，不重算資料集
                    _live_asset(a, p, cur, binding, monitor_state, policy_error)
                    if pstate is not None:
                        eff = _policy.effective(pstate, "stop_gap_minutes", _policy.line_ref(p))
                        a.update(stop_gap_minutes=eff["value"], stop_gap_source=eff["source"])
                elif binding is not None:
                    a.update(binding)
                elif cur is not None:
                    a["version"] = cur["version"]
                    a["bundle_path"] = os.path.join(models_dir, cur["path"])
                    if activation.is_unverified(cur):  # P1-M4b：啟用為現役（效能未驗證）（Q-M1 (b)）
                        a.update(performance_unverified=True,
                                 version_label=f"模型 v{cur['version']}{activation.UNVERIFIED_TAG}")
                    if policy_error:
                        a.update(status="data_unavailable", workspace_error=policy_error, policy_error=policy_error)
                    elif faults_error:  # A8（b1）：不評分、不改用沒有例外的設定（產線頁寫同一句）
                        a.update(status="data_unavailable", workspace_error=faults_error, faults_error=faults_error)
                    else:
                        extra: dict = {}
                        eff = _policy.effective(pstate or {}, "stop_gap_minutes", _policy.line_ref(p))
                        a.update(stop_gap_minutes=eff["value"], stop_gap_source=eff["source"])
                        from . import validity_context as _validity_context
                        vctx = (_validity_context.context(workspace_dir, _policy.line_ref(p), pstate=pstate)
                                if workspace_dir is not None else _validity.default_context())
                        a["health"], a["alarm"], a["status"] = _score_current(
                            models_dir, cur, window, extra=extra, stop_gap_minutes=eff["value"],
                            stop_gap_source=eff["source"], line_name=p["display_name"], pid=p["id"], validity=vctx)
                        a.update(pending=bool(extra.get("pending", False)), evidence_time=extra.get("evidence_time"))
                        # P1-6 C1：首頁「換線回來觀察中」（算不出來時只有 error，燈號照常）
                        a["reentry_watch"] = extra.get("reentry_watch")
                        a["reentry_watch_error"] = extra.get("reentry_watch_error")
                        if extra.get("unavailable_reason"):
                            a["unavailable_reason"] = extra["unavailable_reason"]
                        if extra.get("stop_gap_conflict"):
                            a["stop_gap_conflict"] = extra["stop_gap_conflict"]
                        if extra.get("data_quality"):  # A7：最後一段卡值或資料來源凍結（首頁講對要找誰）
                            a["data_quality"] = extra["data_quality"]
                else:
                    try:  # 只是附加資訊：最小或舊格式的登錄紀錄（缺欄位）照舊顯示 placeholder，不讓整條線變成不可得
                        a.update(_pending_version(store.list_models(p["id"]), criteria))
                    except (KeyError, TypeError):
                        pass
            except (ValueError, OSError, KeyError) as exc:
                if workspace is None:
                    raise
                a.update(status="data_unavailable", workspace_error=str(exc))
        if inc_store is not None:  # 事件檔讀不到：三個都是「不知道」（None），不當成 0（G3 §4.1-3）
            a["active_incidents"] = None if active is None else active.get(p["id"], 0)
            a["active_open"] = None if active is None else active_open.get(p["id"], 0)
            a["active_severity"] = None if active is None else active_severity.get(p["id"])
        if monitor_state is not None and p.get("created_at"):
            a["monitor_line"] = (monitor_state.get("lines") or {}).get(_monitor.line_key(_policy.line_ref(p)))
        elif monitor_state is not None:  # 缺建立時間的線不能安全記錄進度：自動監控略過它，首頁要明講（不默默略過）
            a["monitor_line"] = {"last": {"ok": False, "message": _monitor.NO_CREATED_AT}}
        assets.append(a)
    n_alarm = sum(1 for a in assets if a["status"] == "alarm")
    n_monitored = sum(1 for a in assets if a["status"] in ("healthy", "alarm"))
    n_placeholder = sum(1 for a in assets if a["status"] in ("placeholder", "data_unavailable"))
    unavailable = any(a["status"] in ("data_unavailable", "stale") for a in assets)  # stale＝即時線的監控過期（P1-M6）
    plant_status = "alarm" if n_alarm else ("data_unavailable" if unavailable else ("healthy" if n_monitored else "empty"))
    groups: dict = {}
    for a in assets:
        groups.setdefault(a["area"] or "未分區", []).append(a)
    areas = [{"area": k, "assets": v, "n_alarm": sum(1 for x in v if x["status"] == "alarm")}
             for k, v in groups.items()]
    # P1-0：頂層 stop_gap_minutes＝全系統預設；n_line_stop_gap＝顯示中、另有本線設定的線數（首頁說明用）
    n_line = 0 if pstate is None else sum(
        1 for p in processes if _policy.effective(pstate, "stop_gap_minutes", _policy.line_ref(p))["source"] == "line")
    out = {"plant_status": plant_status, "n_assets": len(assets), "n_monitored": n_monitored,
           "n_alarm": n_alarm, "n_placeholder": n_placeholder, "configured": any(a["area"] for a in assets),
           "areas": areas, "assets": assets, "stop_gap_minutes": stop_gap, "n_line_stop_gap": n_line,
           "policy_error": policy_error, "faults_error": faults_error}
    if st is not None and ctx is not None:
        from . import storage
        out.update(storage=st, incidents_error=incidents_error, monitor=monitor_state, backfill_open=backfill_open)
        if only is not None:  # L1：只看一條線時不記錄身分集合（其他線不是消失，只是這次沒看）
            return out
        try:
            storage.remember(ctx, st)
        except OSError:
            pass  # 記錄失敗不影響畫面；下一次刷新會再試（manifest 只增不減）
    return out
