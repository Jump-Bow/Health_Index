"""P2-2c 實驗：建模時量「預測力」——在正常基準段的化驗值上做「依時間切成連續 5 塊」的交叉驗證 R²（skill）。

為何連續切塊：前後相關的資料若隨機或交錯切折，相鄰點會同時出現在訓練與驗證，預測力被高估（TEP 訓練列 R²≈1、
段外 ≈0 就是背點的結果）。連續切塊讓每一折驗證的都是「沒見過的一段時間」。
軟測量基底沿用 make_soft_sensor（與正式建模同一選擇規則：GPR／PLS），每折重新 fit（不碰偵測器數學）。
比對：同一模型在「基準段外、有化驗值的列」的實際 R²（exp_p22_softsensor.json 的 r2_holdout_rows）。
另做負對照：把 ccpp 的 Y 依時間順序打亂（X 與 Y 無關）→ skill 應 ≤ 0。
輸出 exp_p22c_skill.json。
"""
import json
import os
import time

import _env  # noqa: F401
import numpy as np

from exp_p22_softsensor import _register_sparse
from health_index.adapters import registry
from health_index.adapters.dataframe import _resolve_golden
from health_index.config import DEFAULT
from health_index.detectors.soft_sensor import make_soft_sensor
from health_index.interface import Y_VALUE

OUT = os.path.join(_env.A, "exp_p22c_skill.json")


def blocked_cv_r2(X, y, K=5, config=DEFAULT):
    obs = np.flatnonzero(np.isfinite(y))
    Xo, yo = X[obs], y[obs]
    n = len(yo)
    folds = np.array_split(np.arange(n), K)  # 依時間順序連續切塊
    pred = np.full(n, np.nan)
    for f in folds:
        tr = np.setdiff1d(np.arange(n), f)
        ss = make_soft_sensor(config, n_samples=len(tr), n_features=X.shape[1]).fit(Xo[tr], yo[tr])
        pred[f] = ss.predict(Xo[f])
    sse = float(((yo - pred) ** 2).sum())
    sst = float(((yo - yo.mean()) ** 2).sum())
    return 1 - sse / sst, n


def golden_xy(name, golden=None, shuffle_y=False):
    ds, gt = registry.build(name)
    fr = ds.frame
    cols = list(gt.x_columns)
    gm = np.asarray(gt.golden_mask) if golden is None else _resolve_golden(
        golden, len(fr), x_arr=fr[cols].to_numpy(float), config=DEFAULT)
    X = fr.loc[gm, cols].to_numpy(float)
    y = fr.loc[gm, Y_VALUE].to_numpy(float)
    if shuffle_y:
        rng = np.random.default_rng(0)
        y = y.copy()
        y[np.isfinite(y)] = rng.permutation(y[np.isfinite(y)])
    return X, y


if __name__ == "__main__":
    _register_sparse("ccpp", 20, "ccpp_sparse20")
    rows = []
    for name, golden, sh in (("ccpp", None, False), ("ccpp_sparse20", None, False), ("tep_tp", (0, 3000), False),
                             ("tep", None, False), ("ccpp_sparse20", None, True)):
        t0 = time.time()
        X, y = golden_xy(name, golden, sh)
        r2, n = blocked_cv_r2(X, y)
        rows.append({"dataset": name + ("（Y 打亂負對照）" if sh else ""), "n_y": n, "p": X.shape[1],
                     "blocked_cv_r2": round(r2, 4), "elapsed_s": round(time.time() - t0, 2)})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
