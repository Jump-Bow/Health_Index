"""R2.3.1 探針（唯讀量測，不改任何程式）：段外驗收的取樣間隔、每週換算、外推／內插、時間成本。

在 git archive HEAD 的複本上跑；資料夾全部指向本探針自己的目錄並 assert。
"""
import os
import sys
import time

SP = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(SP, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(SP, "models")
REPO = os.path.join(SP, "repo")
sys.path[:0] = [os.path.join(REPO, "src"), REPO]

import numpy as np  # noqa: E402
import health_index  # noqa: E402

assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(REPO)), health_index.__file__
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(SP) and os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(SP)

from health_index.deploy import acceptance as A, activation as act, policy  # noqa: E402
from health_index.interface import TIMESTAMP  # noqa: E402

snap = policy.snapshot(None)
print("policy values", snap["values"])
names = sys.argv[1:] or ["tep", "tep_tp"]
for name in names:
    t0 = time.perf_counter()
    try:
        rep = A.acceptance_from_dataset(name, window=60, policy=snap, golden=None)
    except Exception as exc:  # noqa: BLE001
        print(name, "FAILED", type(exc).__name__, exc)
        continue
    t_acc = time.perf_counter() - t0
    fr, gt, cols, gm = A._golden_select(name, None, None)
    ts = fr[TIMESTAMP] if TIMESTAMP in fr.columns else None
    sel_rows = np.flatnonzero(np.asarray(gm, dtype=bool))
    out = rep.groups["outside"]
    print(f"\n== {name}: rows={len(fr)} window={rep.window} k={rep.persistence_k} mode={rep.fit_plan['mode']} "
          f"primary={rep.primary_group} t_acceptance={t_acc:.1f}s")
    print("  ts dtype:", None if ts is None else ts.dtype, "tz:", None if ts is None else getattr(ts.dt, "tz", None))
    print("  selection rows:", int(sel_rows.min()), "-", int(sel_rows.max()) + 1, "n=", len(sel_rows))
    for g in ("outside", "inside"):
        d = rep.groups[g]
        print(f"  {g}: source={d.get('source')} windows={d.get('windows')} scored={d.get('scored')} "
              f"eligible={d.get('eligible')} persistent={d.get('persistent')} events={d.get('events')} "
              f"capped={d.get('capped')} total={d.get('windows_total')} time_span={d.get('time_span')}")
        print(f"     row_runs={d.get('row_runs')}")
        print(f"     evaluated_runs={d.get('evaluated_runs')}")
    if ts is None or out.get("source") == "unavailable":
        continue
    t1 = time.perf_counter()
    spans = out["evaluated_runs"]
    diffs = []
    for a, b in spans:
        v = ts.iloc[a:b]
        dd = v.diff().dropna().dt.total_seconds().to_numpy()
        diffs.append(dd[dd > 0])
    dt_h = float(np.median(np.concatenate(diffs))) / 3600.0
    t_dt = time.perf_counter() - t1
    w = rep.window
    win_h = w * dt_h
    per_week = 168.0 / win_h
    ev, el, sc = out["events"], out["eligible"], out["scored"]
    est = ev / el * per_week if el else None
    up = act.fpr_upper95(ev, el)
    up_w = None if up is None else up * per_week
    after = sum((b - a) // w for a, b in spans if a > sel_rows.max())
    before = sum((b - a) // w for a, b in spans if a <= sel_rows.max())
    ev_span = [str(ts.iloc[spans[0][0]]), str(ts.iloc[spans[-1][1] - 1])]
    hours_scored = sc * win_h
    print(f"  dt median={dt_h * 60:.2f} min, window={win_h:.2f} h, windows/week={per_week:.1f}, t_dt={t_dt * 1000:.1f} ms")
    print(f"  weekly est={est} (events {ev}/{el} eligible), CP upper95/week={up_w}; scored hours={hours_scored:.1f} "
          f"(={hours_scored / 168:.2f} weeks)")
    print(f"  evaluated windows after selection={after}, before/between={before}; evaluated span={ev_span}")
    pv = act.fpr_view(out, 2)
    print(f"  current card: persistent {pv['alarms']}/{pv['denom']} upper95={pv['upper95']}; "
          f"target 5% x windows/week = {0.05 * per_week:.2f}")
