"""P2-2 實驗：品質預測（L3 軟測量 Ŷ）在「可預測資料」與「稀疏化驗值」下的現況（HEAD，未改程式）。

量測（每個資料集，用 demo.build_and_save_model + demo.score_timeline，即畫面同一後端）：
- 軟測量種類（GPR/PLS）、帶寬來源（conformal / 模型標準差）、訓練 Y 筆數
- 未參與訓練的列：Ŷ 對實際 Y 的 R²（逐列）、Ŷ 的標準差 vs 實際 Y 的標準差（是否一條平線）
- 時間線：每窗 Ŷ 的標準差、每窗實際 Y 筆數、map_health 被算出的窗數（比對有沒有跑）
- 稀疏化驗值（ccpp 每 20 列留 1 筆 Y）時：改用「最近 K 筆已到化驗值」比對可算出的窗數（設計 P2-2b 的對照）

用法：python exp_p22_softsensor.py  → 寫 exp_p22_softsensor.json
"""
import json
import os
import time

import _env  # noqa: F401  （先設隔離環境）
import numpy as np
import pandas as pd

from health_index.adapters import registry
from health_index.adapters.base import GroundTruth
from health_index.deploy import demo
from health_index.deploy.bundle import load
from health_index.interface import Y_VALUE

OUT = os.path.join(_env.A, "exp_p22_softsensor.json")
MD = os.path.join(_env.A, "models", "p22")


def _register_sparse(base: str, every: int, name: str):
    def builder(**kw):
        ds, gt = registry.build(base, **kw)
        fr = ds.frame.copy()
        keep = np.zeros(len(fr), bool)
        keep[::every] = True
        fr.loc[~keep, Y_VALUE] = np.nan
        ds2 = type(ds)(frame=fr, x_columns=ds.x_columns, name=name)
        return ds2, gt
    registry.register(name, builder, overwrite=True)


def r2(y, yhat):
    y, yhat = np.asarray(y, float), np.asarray(yhat, float)
    ok = np.isfinite(y) & np.isfinite(yhat)
    y, yhat = y[ok], yhat[ok]
    ss = float(((y - y.mean()) ** 2).sum())
    return float(1 - ((y - yhat) ** 2).sum() / ss) if ss > 0 else float("nan")


def trailing_k_counts(frame, pts, k):
    """「最近 k 筆已到化驗值（同一段內、不跨換產品／停機）」可湊滿的窗數（對照 P2-2b 設計）。"""
    y = frame[Y_VALUE].to_numpy(float)
    meas = np.flatnonzero(np.isfinite(y))
    n_ok = 0
    for p in pts:
        if p.get("yhat_mean") is None:
            continue
        seg_start = p["start"] - 0  # 這裡的實驗資料沒有換產品／停機；正式設計要用段起點
        cnt = int(((meas < p["end"]) & (meas >= 0)).sum())
        n_ok += cnt >= k
    return n_ok


def run(name, golden=None, window=60):
    t0 = time.time()
    os.makedirs(MD, exist_ok=True)
    info = demo.build_and_save_model(name, golden=golden, models_dir=MD, created_at="2026-10-10T00:00:00",
                                     product=f"p22-{name}", window=window)
    b = load(info["bundle_path"])
    ds, gt = registry.build(name)
    fr = ds.frame
    out = {"dataset": name, "has_y_health": info["has_y_health"], "n_golden_rows": info["n_golden"]}
    if b.y_health is None:
        out["note"] = "沒有品質模型（has_y_health=False）"
        return out
    ss = b.y_health.ss_
    gm = np.asarray(gt.golden_mask)
    if golden is not None:
        from health_index.adapters.dataframe import _resolve_golden
        gm = _resolve_golden(golden, len(fr), x_arr=fr[list(b.x_columns)].to_numpy(float), config=b.config)
    yg = fr.loc[gm, Y_VALUE].to_numpy(float)
    X = fr[list(b.x_columns)].to_numpy(float)
    y = fr[Y_VALUE].to_numpy(float)
    yhat = ss.predict(X)
    hold = ~gm & np.isfinite(y)
    out.update({
        "model": getattr(ss, "method", "gpr"),
        "n_train_y": int(np.isfinite(yg).sum()),
        "cp_available": bool(ss.cp_available),
        "band_kind": "conformal" if ss.cp_available else "model_std(2x)",
        "r2_train_rows": round(r2(y[gm], yhat[gm]), 4),
        "r2_holdout_rows": round(r2(y[hold], yhat[hold]), 4),
        "std_y_holdout": round(float(np.nanstd(y[hold])), 4),
        "std_yhat_holdout": round(float(np.std(yhat[hold])), 6),
    })
    tl = demo.score_timeline(info["bundle_path"], name, stop_gap_minutes=1e9, stop_gap_source="global")
    pts = [p for p in tl["all_points"] if p.get("yhat_mean") is not None]
    yhm = np.array([p["yhat_mean"] for p in pts])
    nobs = [int(np.isfinite(y[p["start"]:p["end"]]).sum()) for p in pts]
    band = np.array([p["yhat_band"] for p in pts])
    out.update({
        "n_windows_with_yhat": len(pts),
        "std_window_yhat_mean": round(float(np.std(yhm)), 6),
        "window_y_obs_min_med_max": [int(np.min(nobs)), int(np.median(nobs)), int(np.max(nobs))],
        "n_windows_map_health": int(sum(p.get("y_map_health") is not None for p in pts)),
        "band_half_median": round(float(np.median(band)), 4),
        "n_quality_alarms": tl["n_quality_alarms"],
        "n_windows_trailing5_possible": trailing_k_counts(fr, pts, 5),
        "elapsed_s": round(time.time() - t0, 1),
    })
    # 逐列帶覆蓋（未參與訓練、有 Y 的列）：|y−ŷ| ≤ 帶半寬 的比例（名目 90%）
    bh = b.y_health._band_half(X[hold])
    out["band_coverage_holdout_rows"] = round(float(np.mean(np.abs(y[hold] - yhat[hold]) <= bh)), 4)
    return out


if __name__ == "__main__":
    _register_sparse("ccpp", 20, "ccpp_sparse20")
    res = []
    for nm, g in (("ccpp", None), ("ccpp_sparse20", None), ("tep_tp", (0, 3000)), ("tep", None)):
        try:
            r = run(nm, golden=g)
        except Exception as e:  # 失敗照實記錄（Rule 12）
            r = {"dataset": nm, "error": repr(e)}
        print(json.dumps(r, ensure_ascii=False))
        res.append(r)
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
