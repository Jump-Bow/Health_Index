"""Scratch bridge (design B, P2-4): IndPenSim -> ProcessDataset, runtime registered only (repo untouched).

Two layouts:
- slot=True  : each batch put in a fixed 300 h calendar slot (reproduces what the current UI needs: fixed-minute cut).
- slot=False : batches laid back-to-back by real duration + GAP_H hours (what the proposed adapter would do);
               campaign_id = batch number so a batch-id cut can use it.
X = online process variables only: cols 2..26 of process_only.csv minus offline/off-line lab columns and minus the
online penicillin concentration P (the product itself; corr with batch-end P_offline ~0.99997 per phase2 FX5 evidence).
Y = last finite Offline Penicillin concentration of each batch (batch-end titre), placed on that row.
"""
import os, sys
ROOT = r"D:/奇美/PIMS資料分析"
sys.path.insert(0, ROOT + "/src"); sys.path.insert(0, ROOT)
import numpy as np, pandas as pd

CSV = ROOT + "/data/indpensim/process_only.csv"   # read-only
BASE = pd.Timestamp("2025-06-01", tz="UTC")
P_ON = "Penicillin concentration(P:g/L)"
P_OFF = "Offline Penicillin concentration(P_offline:P(g L^{-1}))"
FAULT = "Fault reference(Fault_ref:Fault ref)"
CTRL = "0 - Recipe driven 1 - Operator controlled(Control_ref:Control ref)"
SLOT_H = 300
GAP_H = 0.0


def raw():
    return pd.read_csv(CSV)


def x_columns(cols):
    return [c for c in cols[1:26] if "offline" not in c.lower() and "off-line" not in c.lower() and c != P_ON]


def frame(slot=True):
    r = raw()
    xc = x_columns(list(r.columns))
    t = r["Time (h)"].to_numpy()
    bid = np.cumsum(np.r_[1, (np.diff(t) < 0).astype(int)])
    parts, info = [], {}
    start = BASE
    for k in sorted(pd.unique(bid)):
        k = int(k)
        blk = r[bid == k]
        th = blk["Time (h)"].to_numpy(float)
        t0 = BASE + pd.Timedelta(hours=SLOT_H * (k - 1)) if slot else start
        ts = t0 + pd.to_timedelta(th, unit="h")
        f = blk[xc].astype(float).reset_index(drop=True)
        f.insert(0, "timestamp", ts)
        f["machine_id"] = "PEN-1"
        f["grade_label"] = "penicillin"
        f["campaign_id"] = str(k)
        po = blk[P_OFF].to_numpy(float)
        fin = np.flatnonzero(np.isfinite(po))
        y = np.full(len(blk), np.nan)
        yts = pd.Series(pd.NaT, index=range(len(blk)), dtype="datetime64[ns, UTC]")
        if fin.size:
            j = fin[-1]
            y[j] = po[j]
            yts.iloc[j] = ts[j]
        f["y_value"] = y
        f["y_timestamp"] = yts.to_numpy()
        f["_k"] = k
        f["_fault"] = blk[FAULT].to_numpy() > 0
        info[k] = dict(n=len(blk), hours=float(th.max()), y=float(po[fin[-1]]) if fin.size else None,
                       fault=bool((blk[FAULT] > 0).any()), ctrl=int(blk[CTRL].max()) if CTRL in blk else None)
        parts.append(f)
        start = ts[-1] + pd.Timedelta(hours=GAP_H) + pd.Timedelta(minutes=12)
    return pd.concat(parts, ignore_index=True), tuple(xc), info


def batch_matrix(fr, xc):
    """(X rows, spans per batch, y per batch) using batch number boundaries (proposed batch-id cut)."""
    k = fr["_k"].to_numpy()
    X = fr[list(xc)].to_numpy(float)
    edges = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
    ends = np.r_[edges[1:], len(k)]
    spans = [(int(s), int(e)) for s, e in zip(edges, ends)]
    yv = fr["y_value"].to_numpy(float)
    y = np.array([np.nanmax(yv[s:e]) if np.isfinite(yv[s:e]).any() else np.nan for s, e in spans])
    return X, spans, y
