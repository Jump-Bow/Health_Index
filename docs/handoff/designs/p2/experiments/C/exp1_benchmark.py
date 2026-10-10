"""P2-7 實驗 1：現行 benchmark（v1）數字 vs 產品驗收路徑（policy 預設）在同一資料上的數字，並量「比管制圖早幾筆」。

唯讀 repo；所有輸出寫到本資料夾。執行：
  set HEALTH_INDEX_DATA_DIR / MODELS_DIR 到本資料夾子目錄（腳本開頭 assert）
  cd D:\\奇美\\PIMS資料分析 ; PYTHONPATH=src;. ; .venv\\Scripts\\python.exe <本檔>
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"] and "scratchpad" in os.environ["HEALTH_INDEX_MODELS_DIR"]

import numpy as np  # noqa: E402

from health_index.adapters import registry  # noqa: E402
from health_index.deploy import policy  # noqa: E402
from health_index.deploy.acceptance import acceptance_from_dataset  # noqa: E402
from health_index.deploy.activation import fpr_upper95  # noqa: E402
from health_index.validation.benchmark import _DEFAULT_SPECS, _segment_roles, evaluate_dataset  # noqa: E402

out = {"v1": {}, "product": {}}
for name, kw in _DEFAULT_SPECS:
    t0 = time.time()
    try:
        r = evaluate_dataset(name, **kw)
    except FileNotFoundError as e:
        out["v1"][name] = {"skipped": str(e)}
        continue
    out["v1"][name] = {**r.__dict__, "passed": r.passed, "sec": round(time.time() - t0, 1)}
    print("v1", name, out["v1"][name], flush=True)


def spc_delays(X, fit_rows, drift_rows, normal_rows, W, k):
    """單變數管制圖兩種畫法（與 HI 同窗格、同持續 k 的 B 版）：回傳偏移段內第一次告警的列位置（相對偏移段起點）
    與在 normal_rows 上的誤報率。"""
    G = X[fit_rows]
    mu, sd = G.mean(0), G.std(0) + 1e-9
    zabs = lambda A: np.abs((A - mu) / sd)  # noqa: E731
    # A：現場常見畫法——任何一支儀表任何一點超出 ±3σ 就算（逐點）
    def first_point(rows):
        hit = (zabs(X[rows]) > 3).any(1)
        idx = np.flatnonzero(hit)
        return (int(idx[0]) if len(idx) else None), float(hit.mean())
    dA, _ = first_point(drift_rows)
    _, fA_point = first_point(normal_rows)
    # 窗級：A 畫法換成窗（窗內任一點超標＝這窗超標），連續 k 窗＝持續
    def windows(rows, lim):
        rows = np.asarray(rows)
        n = len(rows) // W
        raw = [(zabs(X[rows[i * W:(i + 1) * W]]) > lim).any() for i in range(n)]
        run, per = 0, []
        for r in raw:
            run = run + 1 if r else 0
            per.append(run >= k)
        return raw, per
    # B：同等誤報預算——在訓練列上把窗內最大 |z| 的 95 百分位當管制線（每窗單次誤報約 5%）
    fr = np.asarray(fit_rows)
    nfw = len(fr) // W
    wmax = [zabs(X[fr[i * W:(i + 1) * W]]).max() for i in range(nfw)]
    limB = float(np.quantile(wmax, 0.95)) if wmax else float("nan")
    res = {}
    for lab, lim in (("A_win3sigma", 3.0), ("B_matched", limB)):
        raw_d, per_d = windows(drift_rows, lim)
        raw_n, per_n = windows(normal_rows, lim)
        fp = next((i for i, v in enumerate(per_d) if v), None)
        res[lab] = {"limit_z": round(lim, 3), "first_persistent_window": None if fp is None else fp + 1,
                    "first_persistent_row": None if fp is None else (fp + 1) * W,
                    "normal_single_rate": round(float(np.mean(raw_n)), 3) if raw_n else None,
                    "normal_persistent_rate": round(float(np.mean(per_n)), 3) if per_n else None,
                    "normal_windows": len(raw_n), "drift_windows": len(raw_d)}
    res["A_point"] = {"first_row": dA, "normal_point_rate": round(fA_point, 3)}
    return res


for name, kw in _DEFAULT_SPECS:
    t0 = time.time()
    try:
        ds, gt = registry.build(name, **kw)
    except FileNotFoundError as e:
        out["product"][name] = {"skipped": str(e)}
        continue
    golden, clean, drift = _segment_roles(gt)
    try:
        rep, bundle = acceptance_from_dataset(name, policy=policy.snapshot(None), return_bundle=True, **kw)
    except Exception as e:  # noqa: BLE001
        out["product"][name] = {"error": repr(e)}
        print("product", name, "ERROR", repr(e), flush=True)
        continue
    W, k = rep.window, rep.persistence_k
    o = rep.groups["outside"]
    d = rep.drift_stats or {}
    X = ds.frame[list(gt.x_columns)].to_numpy(float)
    fit_rows = np.asarray(bundle.training_rows)
    normal_rows = np.arange(clean.start, clean.end) if clean else np.array([], int)
    drift_rows = np.arange(drift.start, drift.end) if drift else np.array([], int)
    spc = spc_delays(X, fit_rows, drift_rows, normal_rows, W, k) if drift else None
    hi_first = d.get("first_persistent_window")
    out["product"][name] = {
        "fit_plan": (rep.fit_plan or {}).get("mode"), "window": W, "k": k, "n_fit": int(len(fit_rows)),
        "fwer_enabled": (rep.fwer_rule or {}).get("enabled"),
        "outside": {key: o.get(key) for key in ("rows", "windows", "scored", "eligible", "single", "persistent", "events",
                                                 "includes_clean_reentry")},
        "outside_persistent_upper95": fpr_upper95(o.get("persistent") or 0, o.get("eligible") or 0),
        "inside": {key: rep.groups["inside"].get(key) for key in ("scored", "eligible", "single", "persistent")},
        "drift": d, "drift_recall": rep.drift_recall, "spc_excess": rep.spc_exceedance_excess,
        "hi_first_persistent_row": None if hi_first is None else hi_first * W,
        "spc": spc, "blockers": [b.get("code") or b.get("reason") for b in rep.blockers], "passed": rep.passed,
        "sec": round(time.time() - t0, 1),
    }
    print("product", name, json.dumps(out["product"][name], ensure_ascii=False, default=str), flush=True)

with open(os.path.join(HERE, "exp1_result.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1, default=str)
print("done")
