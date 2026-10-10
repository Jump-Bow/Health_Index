"""P2-7 實驗 2：G1（合成儀器漂移）與 IndPenSim（L5 BatchDTW）在「沒用過的正常資料」上的誤報與偵測，並對照單變數管制圖。

唯讀 repo；輸出寫本資料夾 exp2_result.json。不 import frontend。
"""
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"]

import numpy as np  # noqa: E402

from health_index.adapters import instrument_drift as idr  # noqa: E402
from health_index.deploy.activation import fpr_upper95  # noqa: E402
from health_index.y_history import YHistoryMonitor  # noqa: E402

out = {}
SEEDS = range(100)


def shewhart_first(yg, yo):
    mu, sd = float(np.mean(yg)), float(np.std(yg)) + 1e-12
    idx = np.flatnonzero(np.abs((yo - mu) / sd) > 3)
    return int(idx[0]) if len(idx) else None


# --- G1 無漂移：每次 200 筆線上 Y，至少誤報一次的比例（run 級）
for label, kw in (("nodrift_200", dict(n_stable=50, n_drift=150, drift_total_sigma=0.0)),):
    g1_any, sh_any = 0, 0
    for s in SEEDS:
        yg, yo, _ = idr.generate(seed=s, **kw)
        m = YHistoryMonitor().fit(yg)
        g1_any += int(m.score(yo)["summary"]["alarm"])
        sh_any += int(shewhart_first(yg, yo) is not None)
    out[label] = {"runs": len(SEEDS), "g1_runs_with_alarm": g1_any, "g1_upper95": fpr_upper95(g1_any, len(SEEDS)),
                  "shewhart_runs_with_alarm": sh_any}
    print(label, out[label], flush=True)

# --- G1 有漂移：緩漂 1.5σ（預設）、1.0σ；階躍 1σ —— 從漂移開始到第一次告警的筆數
for label, kw in (("ramp1.5", dict(drift_total_sigma=1.5)), ("ramp1.0", dict(drift_total_sigma=1.0)),
                  ("step1.0", dict(drift_total_sigma=0.0, step_sigma=1.0, step_at=50))):
    d_g1, d_sh, early_g1 = [], [], 0
    for s in SEEDS:
        yg, yo, tr = idr.generate(seed=s, **kw)
        start = tr["drift_start"] if tr["step_at"] is None else tr["step_at"]
        sm = YHistoryMonitor().fit(yg).score(yo)["summary"]
        fa = sm["first_alarm_idx"]
        sh = shewhart_first(yg, yo)
        d_g1.append(None if fa is None else fa - start)
        d_sh.append(None if sh is None else sh - start)
        early_g1 += int(fa is not None and fa < start)
    def summ(v):
        hit = [x for x in v if x is not None and x >= 0]
        return {"detected_after_start": len(hit), "median_delay": float(np.median(hit)) if hit else None,
                "p90_delay": float(np.quantile(hit, 0.9)) if hit else None,
                "alarm_before_start": sum(1 for x in v if x is not None and x < 0), "never": sum(1 for x in v if x is None)}
    both = [(a, b) for a, b in zip(d_g1, d_sh) if a is not None and a >= 0]
    g1_earlier = sum(1 for a, b in both if b is None or b < 0 or a < b)
    out[label] = {"g1": summ(d_g1), "shewhart": summ(d_sh), "g1_earlier_than_shewhart_runs": g1_earlier,
                  "runs": len(SEEDS)}
    print(label, out[label], flush=True)

# --- IndPenSim：L5 BatchDTW，參考批 1–20，沒用過的正常批 21–90，故障批 91–100
try:
    from health_index.adapters import indpensim as ip
    from health_index.detectors.batch_dtw import BatchDTW
    t0 = time.time()
    ds = ip.load()
    ref = [ds.batches[i] for i in range(20)]
    m = BatchDTW().fit(ref)
    norm_idx, fault_idx = list(range(20, 90)), list(range(90, 100))
    dev_n = [bool(m.is_deviation(ds.batches[i])) for i in norm_idx]
    dev_f = [bool(m.is_deviation(ds.batches[i])) for i in fault_idx]
    # 單變數管制圖（逐時間點包絡）：每批重採樣成同長度，參考批每個時間點每支儀表的平均 ±3σ；任一點超出＝這批異常
    P = np.stack([m._prep(b) for b in ref])  # (20, L, p) 已正規化／降採樣（與 DTW 同前處理）
    mu, sd = P.mean(0), P.std(0) + 1e-9
    def spc_flag(b):
        z = np.abs((m._prep(b) - mu) / sd)
        return bool((z > 3).any())
    spc_n = [spc_flag(ds.batches[i]) for i in norm_idx]
    spc_f = [spc_flag(ds.batches[i]) for i in fault_idx]
    by_regime = {}
    for lo, hi, lab in ((20, 30, "21-30 recipe"), (30, 60, "31-60 operator"), (60, 90, "61-90 APC+Raman")):
        sel = [dev_n[i - 20] for i in range(lo, hi)]
        by_regime[lab] = {"n": len(sel), "dtw_flagged": int(sum(sel)),
                          "spc_flagged": int(sum(spc_n[i - 20] for i in range(lo, hi)))}
    out["indpensim"] = {
        "normal_heldout": {"n": len(dev_n), "dtw_flagged": int(sum(dev_n)), "dtw_upper95": fpr_upper95(int(sum(dev_n)), len(dev_n)),
                           "spc_flagged": int(sum(spc_n))},
        "by_regime": by_regime,
        "faulty": {"n": len(dev_f), "dtw_flagged": int(sum(dev_f)), "spc_flagged": int(sum(spc_f)),
                   "dtw_only": int(sum(1 for a, b in zip(dev_f, spc_f) if a and not b))},
        "prep_shape": list(P.shape), "sec": round(time.time() - t0, 1),
    }
    print("indpensim", out["indpensim"], flush=True)
except FileNotFoundError as e:
    out["indpensim"] = {"skipped": str(e)}

with open(os.path.join(HERE, "exp2_result.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1, default=str)
print("done")
