"""P2-1 實驗（專案示範資料）：tep_tp 的化驗值 Y 上，G1 現行 vs 校準版（C8）的行為。

tep_tp：0–3000 列 A（正常基準）、3000–3300 B、3300–3600 A（乾淨回來）、3600–3900 C、3900–4200 A（殘留偏移段，
偏移是 X 側隱性偏移；Y 由製程產生）。Y 每 20 列 1 筆。注意：TEP 的 Y=f(X)，結構上不能證明 G1（CLAUDE.md），
這裡只看「乾淨回來段的誤報」與「人工把乾淨回來段的 Y 平移（X 不動）」能不能抓到（同 FX6 s3 的做法）。
- 歷史 Y＝0–3000 列的 Y（150 筆）；線上＝模型產品 A 的其他段，各段分開從頭累計（相當於 Q-A3 選 (b) 歸零；設計建議的 (a) 延續會把前段的累積狀態帶進來，結果可能不同，未另測）。
- 輸出：歷史 Y 的 lag-1 自相關、C8 的 h／d、各段是否告警；平移 0／1／2σ 時乾淨回來段的告警與第幾筆。
"""
import json
import os

import _env  # noqa: F401
import numpy as np

from g1_proto import G1Calibrated, normal_scores
from health_index.adapters import registry
from health_index.interface import Y_VALUE
from health_index.y_history import YHistoryMonitor

OUT = os.path.join(_env.A, "exp_p21_tep.json")

if __name__ == "__main__":
    ds, gt = registry.build("tep_tp")
    y = ds.frame[Y_VALUE].to_numpy(float)
    yg = y[:3000]
    yg = yg[np.isfinite(yg)]
    u = normal_scores(yg)
    uc = u - u.mean()
    out = {"n_golden_y": int(len(yg)), "golden_lag1_autocorr_normal_scores": round(float(np.dot(uc[1:], uc[:-1]) / np.dot(uc, uc)), 3),
           "golden_y_sd": round(float(np.std(yg)), 4)}
    c5 = G1Calibrated(ns=True, aic=True, conservative=True, z_se=1.0).fit(yg)
    out["C8"] = {"phi_used": [round(float(v), 3) for v in c5.phi], "h": round(c5.h, 3), "d": round(c5.d, 3)}
    segs = {"A_clean_3300_3600": (3300, 3600), "A_residual_drift_3900_4200": (3900, 4200)}
    for shift in (0.0, 1.0, 2.0):
        for nm, (a, b) in segs.items():
            yo = y[a:b].copy()
            yo = yo[np.isfinite(yo)]
            if nm.startswith("A_clean"):
                yo = yo + shift * float(np.std(yg))
            elif shift:
                continue
            c0 = YHistoryMonitor().fit(yg).score(yo)["summary"]
            f5 = G1Calibrated(ns=True, aic=True, conservative=True, z_se=1.0).fit(yg).first_alarm(yo)
            out[f"{nm}_shift{shift}"] = {"n_y": int(len(yo)), "C0_alarm": c0["alarm"], "C0_first": c0["first_alarm_idx"],
                                         "C8_alarm": f5 is not None, "C8_first": f5}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
