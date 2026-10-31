"""AF1 覆蓋率關卡（設計 design_v1.md §4.3）：CV+「依時間分塊」vs「交錯」在示範資料上的實測覆蓋。

為何存在：改 `detectors/conformal_cv.py` 的折法之前，先用示範資料量。在有時間相依的資料上，新折法
（依時間分塊）要比舊折法（交錯，第 i 筆放第 i mod K 折）更接近「蓋住 9 成的未來」；在沒有時間
相依的資料上，新折法不能把東西改壞。量不過就不改，回報使用者，新流程也不提供可信範圍。

做法（不改產品程式）：交錯折直接用產品的 `CVPlusConformal`；依時間分塊用本檔 `_fit_time_block`
在同一個 `CVPlusConformal` 實例上只換折的分配（`np.array_split` 連續塊，前面幾塊多 1 筆），殘差、
分位、區間公式一律走產品的 `predict_interval`。產品支援 `fold_mode` 之後（AF1 實作後），本檔另外
用產品的 `fold_mode="time_block"` 重算一次，逐位元比對兩者（確認實作就是關卡量過的那一個）。

三步（通過標準照 §4.3，事先寫死在下面的常數，不看結果調）：
1. i.i.d. 回歸檢查：`tests/test_conformal_cv.py::_iid_xy` 同款（n_train=120、測試 200），
   種子 5、7、11、13、17；依時間分塊的 5 種子平均覆蓋 ≥ 0.80 且 ≤ 0.999。
2. TEP 保時序 `tep_tp` 前段 3000 列連續正常段（golden）：每筆化驗（每 20 列）配它之前 20 分鐘
   `[t−20, t)` 的製程列（新流程的「化驗前固定時長」時窗、延遲 0、不修剪），統計量用精靈預設
   「平均、標準差」（§2.4）→ X* 44 欄（走 PLS）。5 個往前的起點：用前 48、66、84、102、120 批建
   CV+，量接下來 24 批的覆蓋。5 個起點中至少 4 個「依時間 ≥ 交錯 − 1/24」（平手算過）。
3. 「像這條線」批層級合成（本檔 `_like_line`，參數寫在函式說明）：同樣 5 個起點、20 個種子；
   每個起點取 20 個種子的平均覆蓋，5 個起點中至少 4 個「依時間比交錯更接近 0.9」（嚴格）。
另報敏感度（不當判定）：TEP 只用「平均」（22 欄、走 GPR）；「像這條線」改 150 批、每段 25 批。

隔離：只讀 `data/tep/*.mat`；import `health_index` 前要求 HEALTH_INDEX_DATA_DIR／MODELS_DIR
已設成專案以外的絕對路徑（assert）。輸出 `cvplus_fold_probe.json`（本檔同資料夾）。
確定性：全部固定種子；GPR 固定 random_state（產品設定）。
"""
from __future__ import annotations

import json
import os
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
for _k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    _v = os.environ.get(_k, "")
    assert _v and os.path.isabs(_v), f"{_k} 必須設成專案以外的絕對路徑（目前：{_v!r}）"
    assert not os.path.abspath(_v).lower().startswith(REPO.lower()), f"{_k} 不得指到專案資料夾：{_v}"
for _p in (os.path.join(REPO, "src"), REPO):
    if _p not in sys.path:
        sys.path.insert(0, _p)
os.chdir(REPO)  # adapters 用相對路徑 data/tep（唯讀）

import numpy as np  # noqa: E402

import health_index  # noqa: E402
from health_index.adapters import registry  # noqa: E402
from health_index.config import DEFAULT  # noqa: E402
from health_index.detectors.conformal_cv import CVPlusConformal  # noqa: E402
from health_index.detectors.soft_sensor import SoftSensor, make_soft_sensor  # noqa: E402
from health_index.interface import Y_VALUE  # noqa: E402
from health_index.preprocess.batch_features import batch_indicator_matrix  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cvplus_fold_probe.json")
ORIGINS = (48, 66, 84, 102, 120)   # §4.3 第 2 步
HORIZON = 24                        # 量接下來 24 批（容許差 1/24＝1 筆）
STEP1_SEEDS = (5, 7, 11, 13, 17)
STEP3_SEEDS = tuple(range(20))
TARGET = 1.0 - DEFAULT.cp_alpha     # 0.9
_HAS_FOLD_MODE = "fold_mode" in getattr(CVPlusConformal, "__dataclass_fields__", {})


def _time_block_labels(n: int, k: int) -> np.ndarray:
    """np.array_split 的連續塊（前面幾塊多 1 筆）→ 每筆的折號。"""
    labels = np.empty(n, dtype=int)
    for f, idx in enumerate(np.array_split(np.arange(n), k)):
        labels[idx] = f
    return labels


def _fit_time_block(make_estimator, X, y, config=DEFAULT) -> CVPlusConformal:
    """產品 CVPlusConformal.fit 的逐行複本，只把折分配換成依時間連續塊（關卡用，不改產品）。"""
    cv = CVPlusConformal(config)
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    obs = np.isfinite(y)
    X, y = X[obs], y[obs]
    n = int(y.shape[0])
    K = int(cv.n_folds) if cv.n_folds is not None else int(config.cv_plus_folds)
    K = max(1, min(K, n))
    cv.n_folds_effective_ = K
    alpha = float(config.cp_alpha)
    k_hi = int(np.ceil((1.0 - alpha) * (n + 1)))
    cv._available = (n >= config.cv_plus_min_obs) and (K >= 2) and (k_hi <= n)
    if not cv._available:
        cv.cv_resid_ = None
        return cv
    fold_of = _time_block_labels(n, K)
    cv.fold_of_ = fold_of
    cv.models_ = []
    resid = np.empty(n, dtype=float)
    resid_signed = np.empty(n, dtype=float)
    for k in range(K):
        te = np.where(fold_of == k)[0]
        trn = np.where(fold_of != k)[0]
        model = make_estimator().fit(X[trn], y[trn])
        cv.models_.append(model)
        pred = np.asarray(model.predict(X[te]), dtype=float).ravel()
        resid_signed[te] = y[te] - pred
        resid[te] = np.abs(y[te] - pred)
    cv.cv_resid_ = resid
    cv.cv_resid_signed_ = resid_signed
    cv.full_model_ = make_estimator().fit(X, y)
    cv._n = n
    return cv


def _cov_width(cv: CVPlusConformal, X, y) -> tuple[int, float, float]:
    """(蓋住筆數, 覆蓋率, 平均帶寬)。判定一律用筆數比（避免四捨五入卡在容許差邊界）。"""
    lo, hi = cv.predict_interval(X)
    hit = int(((y >= lo) & (y <= hi)).sum())
    return hit, hit / len(y), float(np.mean(hi - lo))


_PARITY: list = []  # 產品 fold_mode="time_block" 與本檔複本的逐位元比對紀錄（AF1 實作後才有）


def _both(make_estimator, Xtr, ytr, Xte, yte) -> dict:
    """同一份建模資料，交錯（產品）與依時間（複本）各建一次 CV+，量測試段覆蓋與平均帶寬。"""
    il = CVPlusConformal(DEFAULT).fit(make_estimator, Xtr, ytr)
    tb = _fit_time_block(make_estimator, Xtr, ytr)
    if not (il.available and tb.available):
        raise RuntimeError("CV+ 不可用（建模批數不足）——關卡設定錯誤，不得當作通過")
    if _HAS_FOLD_MODE:  # AF1 實作後：產品的 time_block 必須與關卡量過的複本逐位元相同
        prod = CVPlusConformal(DEFAULT, fold_mode="time_block").fit(make_estimator, Xtr, ytr)
        lo_p, hi_p = prod.predict_interval(Xte)
        lo_r, hi_r = tb.predict_interval(Xte)
        same = bool(np.array_equal(lo_p, lo_r) and np.array_equal(hi_p, hi_r)
                    and np.array_equal(prod.fold_of_, tb.fold_of_))
        _PARITY.append(same)
    hit_il, cov_il, w_il = _cov_width(il, Xte, yte)
    hit_tb, cov_tb, w_tb = _cov_width(tb, Xte, yte)
    return {"n_test": int(len(yte)), "hit_interleaved": hit_il, "hit_time_block": hit_tb,
            "cov_interleaved": round(cov_il, 4), "cov_time_block": round(cov_tb, 4),
            "width_interleaved": round(w_il, 6), "width_time_block": round(w_tb, 6),
            "width_ratio_tb_over_il": round(w_tb / w_il, 4) if w_il > 0 else None}


# ---------- 第 1 步：i.i.d. 回歸檢查 ----------

def _iid_xy(n, seed):  # 與 tests/test_conformal_cv.py::_iid_xy 同款
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, 3))
    y = X @ np.array([1.0, -0.5, 0.3]) + rng.normal(scale=0.2, size=n)
    return X, y


def step1() -> dict:
    rows = []
    for seed in STEP1_SEEDS:
        X, y = _iid_xy(320, seed)
        r = _both(lambda: SoftSensor(DEFAULT), X[:120], y[:120], X[120:], y[120:])
        rows.append({"seed": seed, **r})
    mean_tb = float(np.mean([r["hit_time_block"] / r["n_test"] for r in rows]))
    mean_il = float(np.mean([r["hit_interleaved"] / r["n_test"] for r in rows]))
    passed = (mean_tb >= 1.0 - 2 * DEFAULT.cp_alpha) and (mean_tb <= 0.999)
    return {"rows": rows, "mean_cov_time_block": round(mean_tb, 4), "mean_cov_interleaved": round(mean_il, 4),
            "criterion": "依時間分塊 5 種子平均覆蓋 ≥ 0.80 且 ≤ 0.999", "passed": bool(passed)}


# ---------- 第 2 步：TEP 保時序正常段（只往前） ----------

def tep_batches(stats=("mean", "std"), batch_rows: int = 20):
    """tep_tp golden 段（前 3000 列連續正常段）→ 每筆化驗一批：時窗 [t−20, t)、延遲 0、不修剪。"""
    ds, gt = registry.build("tep_tp")
    golden = np.flatnonzero(np.asarray(gt.golden_mask))
    assert golden[0] == 0 and golden[-1] == len(golden) - 1 == 2999, "golden 段不是前 3000 列連續段"
    fr = ds.frame.iloc[: len(golden)]
    Xrows = fr[list(ds.x_columns)].to_numpy(dtype=float)
    yrows = fr[Y_VALUE].to_numpy(dtype=float)
    t_lab = [int(t) for t in np.flatnonzero(np.isfinite(yrows)) if t - batch_rows >= 0]
    spans = [(t - batch_rows, t) for t in t_lab]
    xs = batch_indicator_matrix(Xrows, spans, list(ds.x_columns), stats=tuple(stats), trim_frac=0.0)
    cols = [c for c in xs.columns if "__" in c]
    Xs = xs[cols].to_numpy(dtype=float)
    keep = np.isfinite(Xs).all(axis=0)   # 比照 fit_batch_model 剔除非有限欄
    return Xs[:, keep], yrows[t_lab], {"n_batches": len(t_lab), "n_features": int(keep.sum()),
                                       "stats": list(stats), "first_lab_row": t_lab[0], "last_lab_row": t_lab[-1]}


def forward_origins(X, y) -> list:
    out = []
    for m in ORIGINS:
        if m + HORIZON > len(y):
            raise RuntimeError(f"批數不足：起點 {m} + {HORIZON} > {len(y)}")
        p = X.shape[1]
        r = _both(lambda: make_soft_sensor(DEFAULT, n_samples=m, n_features=p),
                  X[:m], y[:m], X[m:m + HORIZON], y[m:m + HORIZON])
        out.append({"origin": m, **r})
    return out


def step2(stats=("mean", "std")) -> dict:
    X, y, info = tep_batches(stats=stats)
    rows = forward_origins(X, y)
    for r in rows:  # ≥ 交錯 − 1/24 ⇔ 依時間蓋住的筆數 ≥ 交錯 − 1（容許差 1 筆，平手算過）
        r["tb_not_worse"] = bool(r["hit_time_block"] >= r["hit_interleaved"] - 1)
    n_ok = sum(r["tb_not_worse"] for r in rows)
    return {"data": info, "rows": rows, "n_origins_not_worse": n_ok,
            "criterion": "5 個起點中至少 4 個：依時間覆蓋 ≥ 交錯 − 1/24（平手算過）", "passed": bool(n_ok >= 4)}


# ---------- 第 3 步：「像這條線」批層級合成 ----------

def _ar1(rng, n, rho, size=None):
    """平穩 AR(1)，邊際變異 1。"""
    shape = (n,) if size is None else (n, size)
    e = rng.normal(size=shape)
    out = np.empty(shape)
    out[0] = e[0]
    s = np.sqrt(1.0 - rho * rho)
    for t in range(1, n):
        out[t] = rho * out[t - 1] + s * e[t]
    return out


def _like_line(seed: int, n: int = 300, n_seg: int = 6, p: int = 60, rho: float = 0.66,
               between_share: float = 0.23):
    """「像這條線」的批層級 X*／y（設計 §4.1；試用回報 report.md:65、:463、:466 描述的結構）。

    - 一天一批、n=300 批、6 段等長的操作點（段內不變、段間跳換）。
    - X*（60 欄，對齊這條線 60 點位、統計量只用平均，§4.4）＝段的操作點位置 μ_s（各欄 N(0,1)）
      ＋段內 AR(1)（ρ=0.66、變異 1）；段內 X 與 y 無關。
    - y＝段的化驗值水準 ν_s（與 μ_s 無關的隨機水準：模型只能「認得是哪一段」，猜不到沒見過的段）
      ＋段內 AR(1)（ρ=0.66，對齊 report.md:463 的前後批相關 0.66）；段間變異占比約 23%（report.md:65）。
    """
    rng = np.random.default_rng(seed)
    seg = np.repeat(np.arange(n_seg), int(np.ceil(n / n_seg)))[:n]
    mu = rng.normal(size=(n_seg, p))
    nu = rng.normal(size=n_seg) * np.sqrt(between_share)
    X = mu[seg] + _ar1(rng, n, rho, size=p)
    y = nu[seg] + _ar1(rng, n, rho) * np.sqrt(1.0 - between_share)
    return X, y


def step3(n: int = 300, n_seg: int = 6, p: int = 60) -> dict:
    per_seed = []
    for seed in STEP3_SEEDS:
        X, y = _like_line(seed, n=n, n_seg=n_seg, p=p)
        per_seed.append({"seed": seed, "rows": forward_origins(X, y)})
    rows = []
    for j, m in enumerate(ORIGINS):
        c_il = float(np.mean([s["rows"][j]["hit_interleaved"] / HORIZON for s in per_seed]))
        c_tb = float(np.mean([s["rows"][j]["hit_time_block"] / HORIZON for s in per_seed]))
        w_ratio = float(np.mean([s["rows"][j]["width_ratio_tb_over_il"] for s in per_seed]))
        seed_wins = sum(abs(s["rows"][j]["hit_time_block"] / HORIZON - TARGET)
                        < abs(s["rows"][j]["hit_interleaved"] / HORIZON - TARGET) for s in per_seed)
        rows.append({"origin": m, "mean_cov_interleaved": round(c_il, 4), "mean_cov_time_block": round(c_tb, 4),
                     "mean_width_ratio_tb_over_il": round(w_ratio, 4),
                     "tb_closer_to_0.9": bool(abs(c_tb - TARGET) < abs(c_il - TARGET)),
                     "seeds_tb_closer": int(seed_wins), "n_seeds": len(per_seed)})
    n_ok = sum(r["tb_closer_to_0.9"] for r in rows)
    return {"params": {"n": n, "n_seg": n_seg, "p": p, "rho": 0.66, "between_share": 0.23,
                       "seeds": list(STEP3_SEEDS)},
            "rows": rows, "n_origins_closer": n_ok,
            "criterion": "5 個起點中至少 4 個：依時間（20 種子平均）比交錯更接近 0.9（嚴格）",
            "passed": bool(n_ok >= 4), "per_seed": per_seed}


if __name__ == "__main__":
    t0 = time.time()
    res = {"health_index_file": os.path.relpath(health_index.__file__, REPO).replace(os.sep, "/"),
           "product_has_fold_mode": _HAS_FOLD_MODE,
           "alpha": DEFAULT.cp_alpha, "K": DEFAULT.cv_plus_folds}
    res["step1_iid"] = step1()
    print("step1", res["step1_iid"]["mean_cov_time_block"], res["step1_iid"]["passed"], flush=True)
    res["step2_tep"] = step2()
    print("step2", [(r["origin"], r["cov_interleaved"], r["cov_time_block"], r["width_ratio_tb_over_il"])
                    for r in res["step2_tep"]["rows"]], res["step2_tep"]["passed"], flush=True)
    res["step3_like_line"] = step3()
    print("step3", [(r["origin"], r["mean_cov_interleaved"], r["mean_cov_time_block"])
                    for r in res["step3_like_line"]["rows"]], res["step3_like_line"]["passed"], flush=True)
    sens = {"tep_mean_only_gpr": step2(stats=("mean",)),
            "like_line_150_batches_seg25": step3(n=150, n_seg=6)}
    res["sensitivity_not_gate"] = {k: {kk: vv for kk, vv in v.items() if kk != "per_seed"} for k, v in sens.items()}
    print("sens", {k: v["passed"] for k, v in sens.items()}, flush=True)
    res["gate_passed"] = bool(res["step1_iid"]["passed"] and res["step2_tep"]["passed"]
                              and res["step3_like_line"]["passed"])
    res["parity_product_vs_replica"] = (None if not _HAS_FOLD_MODE
                                        else {"n_checked": len(_PARITY), "all_identical": all(_PARITY)})
    res["elapsed_s"] = round(time.time() - t0, 1)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print("gate_passed", res["gate_passed"], "parity", res["parity_product_vs_replica"], "elapsed", res["elapsed_s"])
