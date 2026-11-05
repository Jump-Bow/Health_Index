"""P2-B1 觸發量測（施工圖 docs/handoff/specs/W3b.md 第 2.1 版 §3.12；設計 design_v1.md §5.4 第 13 列；主代理擇定 Q5）。

為何存在：設計 §5.4 第 13 列：AF6 做完後量「驗證期正常批被標出『製程指標超出建模範圍』」的比例，任一情境超過 20% 就是 P2-B1
（批次降維模型的 SPE、leverage 修正）要不要提前的依據。本檔只量、只判定、寫原因；**不改排程、不改偵測器**——觸發時由主代理附
原因回報，不自動把 P2-B1 提前（W3b §3.12 第 5 點）。

判定式與門檻**跑之前就寫死**在下面的常數，並寫進 json（不看結果調；審查 A 建議 16、審查 B 必修 3）。「被標出」照畫面的定義
（W3b §1.3 第 12 點、frontend/batch_wizard.process_flags）在本檔重寫：t2_over，或（SPE 控制限不是 0 而且 spe_over），或
（leverage_informative 而且 leverage 超過 lev_limit）；G1 與「預測值超出範圍」不算。SPE 是不是 0 照 ZERO_LIMIT_TOL＝1e-9
（和 batch_wizard 同值）。P2-B1 觸發門檻 TRIGGER_FRAC 是本檔專用，和畫面警語的 config.batch_valid_flag_frac 是兩個設定
（W3b §1.3 第 11 點）。

情境（W3b §3.12 第 2 點；trigger=True 的才算進判定）：
- S1「可預測」：X ~ N(0,1)、n=300、p=30；y＝X[:, :3]@(1.0, 0.8, 0.6)＋N(0, 0.7)（照 tests/lab_fixtures.py::predictable_batches 的
  式子在本檔重寫，不 import tests/）；種子 0～39；前 240 批建（fit_batch_model(..., cv_fold_mode="time_block")）、後 60 批驗。
- S2「現場規模，指標比批多」：同 S1 的式子（每批獨立），p=120（60 參數 × 2 統計量）、n=135、前 108 建、後 27 驗；種子 0～39。
- S3「現場規模」：同 S2，p=60。
- S4 TEP 正常段（保時序，設計 §4.1）：lab_source('tep_tp')、default_rule、build_recipe(…, ('mean', 'std'), modeling＝第 0 列到第
  3000 列)、apply_recipe、time_split；只用 train_ids 建、valid_ids 評；去掉建模用的批裡有非有限值的欄；一次（確定性）。
- C1 TEP 隨機切（對照組，trigger=False）：S4 的候選批隨機分成同樣的建模／驗證批數，種子 0～49（不拿掉共用製程列；只用來看超標
  是不是時間前後變化造成的）。

隔離：import health_index 之前要求 HEALTH_INDEX_DATA_DIR／MODELS_DIR 已設成專案以外的絕對路徑（assert）；只讀 data/tep/*.mat；
不 import tests/、不 import frontend。輸出 p2b1_trigger_probe.json（本檔同資料夾）。確定性：全部固定種子；GPR 固定 random_state
（產品設定）。數字是**合成或示範資料上的**（NOT VERIFIED 於真實資料）。

P2-B1 之後重跑時給輸出路徑（第 1 個參數，例如實作者的暫存夾），AF6 的 json 不得蓋掉（施工圖 P2-B1 §3.9 第 1 點；判定式、門檻、
情境、種子、折法一字不改）。
"""
from __future__ import annotations

import json
import os
import sys
import time
import warnings
from datetime import datetime, timezone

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

from health_index.batch_avm import lab_batches as lb  # noqa: E402
from health_index.batch_avm import recipe as rc  # noqa: E402
from health_index.batch_avm.lab_source import lab_source  # noqa: E402
from health_index.batch_avm.mapping import fit_batch_model, score_batches  # noqa: E402

OUT = (os.path.abspath(sys.argv[1]) if len(sys.argv) > 1
       else os.path.join(os.path.dirname(os.path.abspath(__file__)), "p2b1_trigger_probe.json"))

# ---- 跑之前寫死（W3b §3.12 第 1 點）----
TRIGGER_FRAC = 0.2       # 設計 §5.4 第 13 列「任一超過 20%」；P2-B1 觸發專用（不是畫面警語的 config.batch_valid_flag_frac）
N_SEEDS = 40
N_RANDOM_SPLITS = 50
FORMULA = "triggered = 任一個量測情境（對照組除外）的 flag_mean > TRIGGER_FRAC；flag＝W3b §1.3 第 12 點（只算有效的檢查）"
ZERO_LIMIT_TOL = 1e-9    # 和 frontend/batch_wizard.ZERO_LIMIT_TOL 同值（SPE 控制限是 0＝主成分全保留）
COEF, NOISE = (1.0, 0.8, 0.6), 0.7
COVERS = {
    "yes": "P2-B1 原設計修得到：降維時 SPE 改在原特徵空間、用留出界限",
    "no_unreduced": ("P2-B1 原設計修不到：沒降維時 SPE 照舊用建模批自己考自己的界限（P2 設計 §6.3 第 2 點『行為同現況』；改用留出法"
                     "不在使用者 U9 同意的範圍，要另問使用者，W3b §10）"),
    "no_t2": "P2-B1 原設計修不到：P2-B1 不動 T²",
    "check_leverage": "要實際量：P2-B1 改 leverage 的計算空間（P2 設計 §6.3 第 3 點），效果沒有量過",
}
LEV_NOTE = "leverage 檢查無效（指標數接近或超過建模批數），畫面不算它；P2-B1 改 PLS 潛在空間後才有效"
EXPECTED_REVIEW_B = {  # W3b §3.12 第 4 點：審查 B 照第二版規格重跑的預期（NOT VERIFIED；本檔照本節正式量）
    "S1": {"flag_mean": 0.210, "n_over": "20/40", "main": "spe", "reduced": False, "reasons": "no_unreduced"},
    "S2": {"flag_mean": 0.011, "n_over": "0/40", "main": None, "reduced": True, "reasons": "只有 leverage 無效的附記"},
    "S3": {"flag_mean": 0.260, "n_over": "25/40", "main": "spe", "reduced": True, "reasons": "yes"},
    "S4": {"flag_mean": 0.586, "n_over": None, "main": "spe", "reduced": False, "reasons": "no_unreduced"},
    "C1": {"flag_mean": 0.52, "n_over": "50/50", "main": "spe", "reduced": False, "reasons": "（不算進判定）"},
    "triggered": True,
}


def _flags(model, X_valid) -> dict:
    """一個模型在驗證批上的「被標出」比例與拆解（畫面的定義，W3b §1.3 第 12 點）。"""
    res = score_batches(model, X_valid)
    s = res["summary"]
    ad = s.get("applicability") or {}
    spe_lim = s.get("spe_lim")
    spe_valid = bool(spe_lim is not None and np.isfinite(float(spe_lim)) and float(spe_lim) > ZERO_LIMIT_TOL)
    lev_valid = bool(ad.get("leverage_informative"))
    lim = ad.get("lev_limit")
    batches = res["batches"]
    t2 = np.array([bool(b["t2_over"]) for b in batches])
    spe = np.array([bool(b["spe_over"]) for b in batches])
    lev = np.array([bool(lim is not None and b.get("leverage") is not None and float(b["leverage"]) > float(lim))
                    for b in batches])
    flag = t2 | (spe_valid & spe) | (lev_valid & lev)
    return {"flag": float(flag.mean()), "t2": float(t2.mean()), "spe": float(spe.mean()), "spe_valid": spe_valid,
            "lev": float(lev.mean()), "lev_informative": lev_valid, "lev_limit": None if lim is None else float(lim),
            "reduced": bool(model.reduced_), "mapping_kind": str(model.mapping_kind)}


def _one(X_train, y_train, X_valid) -> dict:
    m = fit_batch_model(X_train, y_train, cv_fold_mode="time_block")
    row = _flags(m, X_valid)
    p = int(np.asarray(X_train).shape[1])
    row.update(n_train=int(len(y_train)), n_valid=int(len(X_valid)), p=p, n_over_p=float(len(y_train)) / p)
    return row


def _exchangeable(seed: int, n: int, p: int):
    """每批獨立的 X ~ N(0, 1)；y＝前 3 欄的線性組合＋雜訊（tests/lab_fixtures.predictable_batches 的式子，亂數順序相同）。"""
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, p))
    y = X[:, :len(COEF)] @ np.asarray(COEF, dtype=float) + rng.normal(scale=NOISE, size=n)
    return X, y


def _aggregate(name: str, rows: list, *, trigger: bool) -> dict:
    flag = np.array([r["flag"] for r in rows])

    def mean(key):
        return round(float(np.mean([r[key] for r in rows])), 4)
    # 有效的部分：那一個種子的那一項檢查有效時才算（主因只在有效的檢查裡挑；W3b §3.12 第 4 點）
    valid_parts = {"t2": mean("t2"),
                   "spe": round(float(np.mean([r["spe"] if r["spe_valid"] else 0.0 for r in rows])), 4),
                   "leverage": round(float(np.mean([r["lev"] if r["lev_informative"] else 0.0 for r in rows])), 4)}
    main = max(("t2", "spe", "leverage"), key=lambda k: valid_parts[k])  # 同分照 t2、spe、leverage 的順序
    return {"scenario": name, "trigger": trigger, "n": len(rows), "flags": [round(float(v), 4) for v in flag],
            "flag_mean": round(float(flag.mean()), 4), "flag_median": round(float(np.median(flag)), 4),
            "flag_min": round(float(flag.min()), 4), "flag_max": round(float(flag.max()), 4),
            "n_over_trigger": int((flag > TRIGGER_FRAC).sum()),
            "decomposition_raw_mean": {"t2": mean("t2"), "spe": mean("spe"), "leverage": mean("lev")},
            "decomposition_valid_mean": valid_parts, "main": main,
            "spe_valid_share": mean("spe_valid"), "lev_informative_share": mean("lev_informative"),
            "reduced_share": mean("reduced"), "mapping_kind": sorted({r["mapping_kind"] for r in rows}),
            "n_train": sorted({r["n_train"] for r in rows}), "n_valid": sorted({r["n_valid"] for r in rows}),
            "p": sorted({r["p"] for r in rows}), "n_over_p": sorted({round(r["n_over_p"], 3) for r in rows}),
            "lev_limit": sorted({round(r["lev_limit"], 4) for r in rows if r["lev_limit"] is not None}),
            "per_seed": rows}


def _tep() -> tuple:
    """S4 與 C1 共用的 TEP 正常段：照配方切批、依時間分割；回 (X, y, 建模批位置, 驗證批位置, 說明)。"""
    src = lab_source("tep_tp")
    t = src.frame["timestamp"]
    recipe = rc.build_recipe(src, lb.default_rule(src), src.x_columns, ("mean", "std"),
                             modeling=[[t.iloc[0].isoformat(), t.iloc[3000].isoformat()]])
    c = rc.apply_recipe(src, recipe)
    split = lb.time_split(c)
    where = {s: i for i, s in enumerate(c["batch_ids"])}
    X = c["xs"][list(c["xs_cols"])].to_numpy(dtype=float)
    train = [where[s] for s in split["train_ids"]]
    valid = [where[s] for s in split["valid_ids"]]
    keep = np.isfinite(X[train]).all(axis=0)  # 去掉建模用的批裡有非有限值的欄（W3b §3.12）
    return X[:, keep], np.asarray(c["y"], dtype=float), train, valid, {
        "n_candidates": int(split["n_candidates"]), "n_columns": int(X.shape[1]), "n_columns_kept": int(keep.sum()),
        "train_dropped_shared": len(split["train_dropped_shared_ids"])}


def main() -> dict:
    warnings.filterwarnings("ignore")
    t0 = time.perf_counter()
    scenarios = []
    for key, name, n, p, n_train in (("S1", "S1 可預測 p=30（建 240、驗 60）", 300, 30, 240),
                                     ("S2", "S2 現場規模 p=120（建 108、驗 27）", 135, 120, 108),
                                     ("S3", "S3 現場規模 p=60（建 108、驗 27）", 135, 60, 108)):
        rows = []
        for seed in range(N_SEEDS):
            X, y = _exchangeable(seed, n, p)
            rows.append({"seed": seed, **_one(X[:n_train], y[:n_train], X[n_train:])})
        scenarios.append({"key": key, **_aggregate(name, rows, trigger=True)})
        print(key, scenarios[-1]["flag_mean"], scenarios[-1]["main"], flush=True)
    X, y, train, valid, tep_info = _tep()
    scenarios.append({"key": "S4", **_aggregate("S4 TEP 正常段（平均＋標準差，保時序）",
                                                [{"seed": None, **_one(X[train], y[train], X[valid])}], trigger=True),
                      "tep": tep_info})
    print("S4", scenarios[-1]["flag_mean"], scenarios[-1]["main"], flush=True)
    pool = np.array(train + valid)
    rows = []
    for seed in range(N_RANDOM_SPLITS):
        perm = np.random.default_rng(seed).permutation(pool)
        tr, va = np.sort(perm[:len(train)]), np.sort(perm[len(train):])
        rows.append({"seed": seed, **_one(X[tr], y[tr], X[va])})
    scenarios.append({"key": "C1", **_aggregate("C1 TEP 隨機切（對照組）", rows, trigger=False)})
    print("C1", scenarios[-1]["flag_mean"], scenarios[-1]["main"], flush=True)
    triggered = any(s["flag_mean"] > TRIGGER_FRAC for s in scenarios if s["trigger"])
    reasons = []
    for s in scenarios:
        if not s["trigger"] or s["flag_mean"] <= TRIGGER_FRAC:
            continue
        if s["main"] == "spe":
            covers = "yes" if s["reduced_share"] >= 0.5 else "no_unreduced"
        elif s["main"] == "t2":
            covers = "no_t2"
        else:
            covers = "check_leverage"
        reasons.append({"scenario": s["key"], "flag_mean": s["flag_mean"], "main": s["main"],
                        "reduced_share": s["reduced_share"], "p2b1_covers": covers, "p2b1_note": COVERS[covers]})
    lev_notes = [{"scenario": s["key"], "lev_invalid_share": round(1.0 - s["lev_informative_share"], 4), "note": LEV_NOTE}
                 for s in scenarios if s["lev_informative_share"] < 1.0]
    control = next(s for s in scenarios if s["key"] == "C1")
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "elapsed_s": round(time.perf_counter() - t0, 1),
            "constants": {"TRIGGER_FRAC": TRIGGER_FRAC, "N_SEEDS": N_SEEDS, "N_RANDOM_SPLITS": N_RANDOM_SPLITS,
                          "FORMULA": FORMULA, "ZERO_LIMIT_TOL": ZERO_LIMIT_TOL, "COEF": list(COEF), "NOISE": NOISE},
            "triggered": triggered, "reasons": reasons, "lev_notes": lev_notes,
            "control_flag_mean": control["flag_mean"], "expected_review_b": EXPECTED_REVIEW_B,
            "summary": [{k: v for k, v in s.items() if k not in ("per_seed", "flags")} for s in scenarios],
            "scenarios": scenarios}


if __name__ == "__main__":
    out = main()
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print("triggered =", out["triggered"], "→", OUT)
