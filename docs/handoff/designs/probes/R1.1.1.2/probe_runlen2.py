"""R1.1.1.2 探針 A2：基準段長短對「k_eff = max(k, 2×基準段最長停留)」的影響（鋼廠）；基準段整段不變的參數不檢查（IndPenSim）。"""
import os, sys
SP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SP)
import numpy as np, pandas as pd
from probe_runlen import run_lengths, longest, flagged  # noqa: E402  （同資料夾的探針；不 import tests/）

def seg_unreadable(golden, test, k, mult, w=60):
    any_row = np.zeros(len(test), bool)
    na = []
    for j in range(test.shape[1]):
        lg = longest(golden[:, j])
        if lg >= len(golden):  # 基準段整段不變：卡值檢查不適用
            na.append(j)
            continue
        any_row |= flagged(test[:, j], max(k, mult * lg))
    nwin = len(test) // w
    return sum(any_row[i*w:(i+1)*w].any() for i in range(nwin)), nwin, na

RO = os.path.join(SP, "ro_data")
st = pd.read_csv(os.path.join(RO, "steel", "Steel_industry_data.csv"), encoding="utf-8-sig")
S = st[["Lagging_Current_Reactive.Power_kVarh", "Leading_Current_Reactive_Power_kVarh",
        "Lagging_Current_Power_Factor", "Leading_Current_Power_Factor"]].to_numpy(float)
for days in (7, 14, 30, 91):
    n = days * 96
    for mult in (1, 2, 3):
        bad, nwin, na = seg_unreadable(S[:n], S[n:], 5, mult)
        lg = [longest(S[:n, j]) for j in range(4)]
        print(f"鋼廠 基準 {days} 天（{n} 列）×{mult}：基準最長停留 {lg}；之後 {nwin} 段中誤判無法判讀 {bad} 段（{bad/nwin*100:.1f}%）")
ip = pd.read_csv(os.path.join(RO, "indpensim", "process_only.csv"))
excl = ("offline", "Time", "Fault", "ref", "Raman", "PAT", "Batch", "flag", "Control")
xc = [c for c in ip.columns if not any(t.lower() in c.lower() for t in excl)]
t = ip["Time (h)"].to_numpy()
starts = np.concatenate([[0], np.where(np.diff(t) < 0)[0] + 1]); ends = np.concatenate([starts[1:], [len(t)]])
B = ip[xc].to_numpy(float)
for mult in (1, 2, 3):
    bad, nwin, na = seg_unreadable(B[starts[0]:ends[0]], B[starts[1]:ends[29]], 5, mult)
    print(f"IndPenSim 基準＝第 1 批 ×{mult}：不檢查（基準整批不變）{[xc[j][:20] for j in na]}；之後 {nwin} 段中誤判 {bad} 段（{bad/nwin*100:.1f}%）")
