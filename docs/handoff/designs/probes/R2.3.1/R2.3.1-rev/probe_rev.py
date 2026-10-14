"""R2.3.1 修訂探針（唯讀量測，不改任何程式）：查證紅隊主張。

1. 各示範資料的取樣間隔：demo.sample_seconds（第③關同一來源）vs 訓練列時間差中位數。
2. synthetic golden=(0,290)：段外 evaluated_runs 是否含湊不滿一段的短區段；修訂規則的起訖時間。
3. 每週換算、一週最多可能開出的件數（wpw/(k+1)）、上限是否超過。
在 git archive HEAD 的複本上跑；資料夾全部指向本探針自己的目錄並 assert。
"""
import math
import os
import sys
import time

SP = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(SP, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(SP, "models")
REPO = os.path.join(SP, "repo")
sys.path[:0] = [os.path.join(REPO, "src"), REPO]
os.chdir(REPO)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import health_index  # noqa: E402

assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(REPO)), health_index.__file__
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(SP) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(SP)

from health_index.deploy import acceptance as A, activation as act, demo, policy  # noqa: E402
from health_index.interface import TIMESTAMP  # noqa: E402

snap = policy.snapshot(None)


def spans_with_windows(runs, w):
    return [(a, b) for a, b in runs if (b - a) // w >= 1]


def run(name, golden):
    t0 = time.perf_counter()
    rep, bundle = A.acceptance_from_dataset(name, window=60, policy=snap, golden=golden, return_bundle=True)
    t_acc = time.perf_counter() - t0
    fr, gt, cols, gm = A._golden_select(name, golden, None)
    ts = fr[TIMESTAMP] if TIMESTAMP in fr.columns else None
    w, k = rep.window, rep.persistence_k
    t1 = time.perf_counter()
    ss = demo.sample_seconds(name)
    t_ss = time.perf_counter() - t1
    tr = np.asarray(bundle.training_rows, dtype=int)
    med_tr = None
    if ts is not None:
        d = pd.to_datetime(ts.iloc[tr]).diff().dt.total_seconds().to_numpy()[1:]
        d = d[d > 0]
        med_tr = float(np.median(d)) if d.size else None
    print(f"\n== {name} golden={golden}: rows={len(fr)} w={w} k={k} mode={rep.fit_plan['mode']} "
          f"primary={rep.primary_group} t_acc={t_acc:.1f}s")
    print(f"  sample_seconds(demo)={ss} (t={t_ss * 1000:.0f} ms incl. reload); training-rows median={med_tr}")
    sel = np.flatnonzero(np.asarray(gm, dtype=bool))
    for g in ("outside", "inside"):
        dct = rep.groups[g]
        print(f"  {g}: src={dct.get('source')} windows={dct.get('windows')} scored={dct.get('scored')} "
              f"eligible={dct.get('eligible')} persistent={dct.get('persistent')} events={dct.get('events')}")
        runs = dct.get("evaluated_runs") or []
        print(f"     evaluated_runs={runs}")
        full = spans_with_windows(runs, w)
        if ts is not None and full:
            a0 = full[0][0]
            a1, b1 = full[-1]
            last = a1 + ((b1 - a1) // w) * w - 1
            print(f"     revised span: {ts.iloc[a0]} .. {ts.iloc[last]}")
            if runs:
                a, b = runs[0]
                print(f"     original rule start (first evaluated run) = {ts.iloc[a]}")
        if g == "outside" and runs:
            after = sum((b - a) // w for a, b in runs if a > sel.max())
            before = sum((b - a) // w for a, b in runs if a <= sel.max())
            print(f"     windows after={after} before/between={before}")
    prim = rep.groups[rep.primary_group]
    if ss and prim.get("eligible"):
        wpw = 168 * 3600 / (w * ss)
        ev, el = prim["events"], prim["eligible"]
        up = act.fpr_upper95(ev, el) * wpw
        mx = math.ceil(wpw / (k + 1))
        print(f"  wpw={wpw:.2f} est={ev / el * wpw:.2f} upper={up:.2f} physical max={mx} exceeds={up > mx}")


for name, golden in [("tep", None), ("tep_tp", None), ("synthetic", (0, 300)), ("synthetic", (0, 290)),
                     ("synthetic", (600, 900)), ("steel", None), ("ccpp", None)]:
    try:
        run(name, golden)
    except Exception as exc:  # noqa: BLE001
        print(name, golden, "FAILED", type(exc).__name__, exc)

from scipy.stats import beta  # noqa: E402
print("\n1/4: lower", act.fpr_lower95(1, 4), "upper", act.fpr_upper95(1, 4), "x168:",
      0.25 * 168, act.fpr_upper95(1, 4) * 168)
print("0/4 upper x168:", act.fpr_upper95(0, 4) * 168)
print("0/n needed for upper*168 <= 56:", next(n for n in range(1, 200) if act.fpr_upper95(0, n) * 168 <= 56))
