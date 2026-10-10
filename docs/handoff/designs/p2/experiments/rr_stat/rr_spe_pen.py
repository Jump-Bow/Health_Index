"""紅隊（統計）RR-SPE-PEN：IndPenSim 上留出 SPE 的完整分布與「設計規則 vs 相對中位數規則」排除了哪些批。
IndPenSim 唯讀讀 repo data/indpensim/process_only.csv（經 B\\pen_bridge）；SPE 用 rr_spe 的輕量重寫。"""
import json
import os
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rr_spe as R  # noqa: E402  (會設定並 assert HEALTH_INDEX_*)

sys.path.insert(0, os.path.join(os.path.dirname(HERE), "B"))
warnings.simplefilter("ignore")
import numpy as np  # noqa: E402
import pen_bridge as pb  # noqa: E402
from health_index.preprocess.batch_features import batch_indicator_matrix  # noqa: E402

FR, XC, INFO = pb.frame(slot=False)
X, spans, Y = pb.batch_matrix(FR, XC)
xs = batch_indicator_matrix(X, spans, list(XC), stats=("mean", "std"), trim_frac=0.05)
cols = [c for c in xs.columns if c not in ("batch", "start", "end", "len")]
XS = xs[cols].to_numpy(float)
XS = XS[:, np.isfinite(XS).all(0)]


def rules(h):
    out = {}
    l, e = R.rule_design(h); out["design"] = (l, e)
    med = np.median(h)
    for c in (10, 20, 30):
        exc = [int(i) for i in np.flatnonzero(h > c * med)]
        keep = np.setdiff1d(np.arange(len(h)), exc)
        out[f"median{c}"] = (float(np.quantile(h[keep], 0.99, method="higher")), exc)
    out["loo_max"] = (float(h.max()), [])
    return out


res = {}
g = np.arange(20)
h = R.heldout(XS[g])
model = R.pca(XS[g])
res["golden_1_20_heldout_sorted_desc"] = [[int(i) + 1, round(float(h[i]), 2)] for i in np.argsort(h)[::-1]]
res["golden_1_20_median"] = round(float(np.median(h)), 3)
s21, s91 = R.spe(model, XS[20:30]), R.spe(model, XS[90:100])
res["golden_1_20"] = {k: {"limit": round(l, 2), "excluded_batches": [i + 1 for i in e],
                          "normal21_30_spe_over": int((s21 > l).sum()), "fault91_100_spe_over": int((s91 > l).sum())}
                      for k, (l, e) in rules(h).items()}
rng = np.random.default_rng(20261010)
agg = {}
for s in range(30):
    perm = rng.permutation(30)
    gg, tt = np.sort(perm[:20]), np.sort(perm[20:])
    hh = R.heldout(XS[gg])
    mm = R.pca(XS[gg])
    st = R.spe(mm, XS[tt])
    for k, (l, e) in rules(hh).items():
        a = agg.setdefault(k, {"test_spe_over": 0, "n": 0, "excluded_batch_counts": {}})
        a["test_spe_over"] += int((st > l).sum()); a["n"] += len(tt)
        for i in e:
            b = str(int(gg[i]) + 1)
            a["excluded_batch_counts"][b] = a["excluded_batch_counts"].get(b, 0) + 1
res["random30_splits"] = agg
print(json.dumps(res, indent=1))
with open(os.path.join(HERE, "rr_spe_pen.json"), "w", encoding="utf-8") as fh:
    json.dump(res, fh, indent=1)
