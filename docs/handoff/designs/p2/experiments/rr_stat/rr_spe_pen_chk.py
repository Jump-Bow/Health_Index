"""紅隊：IndPenSim 隨機切分中不含批 7 的切分，列出留出 SPE 前 3 名與設計規則排除結果。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import rr_spe_pen as P  # 會重跑一次（輸出相同檔）
import numpy as np
rng = np.random.default_rng(20261010)
for s in range(30):
    perm = rng.permutation(30); gg = np.sort(perm[:20])
    if 6 in gg: continue
    hh = P.R.heldout(P.XS[gg]); o = np.argsort(hh)[::-1][:3]
    l, e = P.R.rule_design(hh)
    print(s, [(int(gg[i]) + 1, round(float(hh[i]), 2)) for i in o], "excluded", [int(gg[i]) + 1 for i in e], "median", round(float(np.median(hh)), 2))
