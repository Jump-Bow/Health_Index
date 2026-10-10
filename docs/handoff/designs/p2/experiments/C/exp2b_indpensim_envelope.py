"""P2-7 實驗 2b：IndPenSim 同等誤報的單變數包絡（逐時間點平均 ±L·σ，L 由參考批留一法 max|z| 的 95 百分位決定）。

配方固定的變數在同一時間點各參考批完全相同，σ=0 → ±3σ 包絡沒有定義（每批都被判異常），所以 σ 加下限（標準化單位）。
輸出（2026-10-10 實測，設計 design_C.md §2.3(e)）：
  floor 0.05 matched lim 207.8 normal 6/70 faulty 6/10 | 3sigma normal 70 faulty 10
  floor 0.1  matched lim 104.5 normal 6/70 faulty 6/10 | 3sigma normal 70 faulty 10
  floor 0.25 matched lim 44.9  normal 7/70 faulty 7/10 | 3sigma normal 69 faulty 10
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"]

import numpy as np  # noqa: E402

from health_index.adapters import indpensim as ip  # noqa: E402
from health_index.detectors.batch_dtw import BatchDTW  # noqa: E402

ds = ip.load()
ref = [ds.batches[i] for i in range(20)]
m = BatchDTW()
allX = np.vstack(ref)
m.mean_, m.std_ = allX.mean(0), allX.std(0) + 1e-9  # 與 BatchDTW.fit 同一標準化（不跑 DTW）
P = np.stack([m._prep(b) for b in ref])
for floor in (0.05, 0.1, 0.25):
    loo = []
    for i in range(20):
        o = np.delete(P, i, 0)
        mu, sd = o.mean(0), np.maximum(o.std(0), floor)
        loo.append(np.abs((P[i] - mu) / sd).max())
    lim = float(np.quantile(loo, 0.95))
    mu, sd = P.mean(0), np.maximum(P.std(0), floor)
    f = lambda b: float(np.abs((m._prep(b) - mu) / sd).max())  # noqa: E731
    n = [f(ds.batches[i]) for i in range(20, 90)]
    fl = [f(ds.batches[i]) for i in range(90, 100)]
    print("floor", floor, "matched lim", round(lim, 1), "normal", sum(x > lim for x in n), "/70 faulty",
          sum(x > lim for x in fl), "/10 | 3sigma normal", sum(x > 3 for x in n), "faulty", sum(x > 3 for x in fl))
