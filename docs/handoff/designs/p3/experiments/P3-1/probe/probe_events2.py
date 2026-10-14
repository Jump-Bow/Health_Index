"""P3-1 設計探針（唯讀、只在暫存複本跑）：
1. 用 tep_tp 拿掉真值（模擬自家資料：前後各半、no_truth）建模，量建模時間。
2. 把真值的「偏移段」與幾段「正常段」當成已知事件（以時間範圍表示），用時間線同一格線（列 0 起、每 w 列一窗）
   從事件前 k-1 窗起評分（cursor），量每窗時間、每件事件的單窗超標率、持續告警。
3. 對照：同一模型整條時間線（score_timeline 同一套 run_replay）評到的同一批窗，確認 cursor 起評結果相同。
4. 印出三態信賴規則表與 reentry.min_windows_for_clean 的例子。
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
DATA = Path(os.environ["HEALTH_INDEX_DATA_DIR"]).resolve()
MODELS = Path(os.environ["HEALTH_INDEX_MODELS_DIR"]).resolve()
assert "scratchpad" in str(DATA) and "scratchpad" in str(MODELS), (DATA, MODELS)
os.chdir(ROOT)  # tep 讀 data/tep（相對路徑）＝暫存複本內的唯讀副本
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import numpy as np  # noqa: E402

import health_index  # noqa: E402
assert str(ROOT) in health_index.__file__, health_index.__file__

from health_index.adapters import registry  # noqa: E402
from health_index.deploy import acceptance, activation, policy, reentry  # noqa: E402
from health_index.deploy.demo import _timeline_scope  # noqa: E402
from health_index.deploy.runner import RunnerState, poll_once, resolve_persistence_k, run_replay  # noqa: E402
from health_index.deploy.sources import FrameSource  # noqa: E402
from health_index.interface import TIMESTAMP  # noqa: E402

out = {}


def notruth(**kw):
    import dataclasses
    ds, gt = registry.build("tep_tp", **kw)
    return ds, dataclasses.replace(gt, drift_mask=None)


registry.register("_p31_notruth", notruth, overwrite=True)
ds, gt = registry.build("tep_tp", seed=0)
truth_drift = np.asarray(registry.build("tep_tp", seed=0)[1].drift_mask, dtype=bool)
golden = np.asarray(gt.golden_mask, dtype=bool)
fr = ds.frame
out["rows"] = int(len(fr))
out["ts_first"] = str(fr[TIMESTAMP].iloc[0]) if TIMESTAMP in fr else None
out["ts_naive"] = bool(TIMESTAMP in fr and fr[TIMESTAMP].dt.tz is None)
g_idx = np.flatnonzero(golden)
out["golden_rows"] = [int(g_idx[0]), int(g_idx[-1]) + 1, int(golden.sum())]

pol = policy.snapshot(None, line=None)
t0 = time.perf_counter()
rep, bundle = acceptance.acceptance_from_dataset(os.environ.get("P31_DS", "_p31_notruth"), seed=0, window=60, golden=golden, policy=pol,
                                                 return_bundle=True, created_at="p31-probe")
out["build_seconds"] = round(time.perf_counter() - t0, 2)
acc = rep.schema2_fields()
out["fit_plan"] = (acc.get("fit_plan") or {}).get("reason_code")
out["truth_none"] = activation.truth_none({**acc, "drift_recall": rep.drift_recall})
out["fwer"] = {k: (bundle.fwer_rule or {}).get(k) for k in ("enabled", "reason_code")}
w = int(bundle.window or 60)
k = resolve_persistence_k(bundle)
out["window"], out["k"] = w, k
seg = np.asarray(_timeline_scope(bundle, fr, w, 30.0)["segments"])
complete = len(fr) // w


def ok(j):
    ids = seg[j * w:(j + 1) * w]
    return ids.min() >= 0 and ids.min() == ids.max()


def runs(mask):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    br = np.flatnonzero(np.diff(idx) != 1) + 1
    return [(int(a[0]), int(a[-1]) + 1) for a in np.split(idx, br)]


train = set(int(r) for r in bundle.training_rows)
events = [("truth_drift", a, b) for a, b in runs(truth_drift)]
# 幾段正常（非真值偏移、非訓練列）當「假事件」：模型不該抓到
normal = ~truth_drift & ~golden
for i, (a, b) in enumerate(runs(normal)):
    if b - a >= 6 * w and len(events) < 6:
        events.append((f"normal_{i}", a, a + 6 * w))

src = FrameSource(fr, list(bundle.x_columns))
per = []
timing = []
for name, a, b in events:
    ts_a, ts_b = fr[TIMESTAMP].iloc[a], fr[TIMESTAMP].iloc[b - 1]
    # 時間範圍 → 完全落在事件內的格線窗（列 0 起、每 w 列）
    inside = [j for j in range(complete) if j * w >= a and (j + 1) * w <= b and ok(j)
              and not any(r in train for r in range(j * w, (j + 1) * w))]
    if not inside:
        per.append({"event": name, "rows": [a, b], "windows": 0})
        continue
    first = max(0, inside[0] - (k - 1))
    end = (inside[-1] + 1) * w
    t1 = time.perf_counter()
    scores, _ = poll_once(bundle, FrameSource(fr.iloc[:end], list(bundle.x_columns)), RunnerState(cursor=first * w),
                          window=w, segments=seg[:end])
    dt = time.perf_counter() - t1
    timing.append((len(scores), dt))
    by = {s.start // w: s for s in scores}
    sel = [by[j] for j in inside if j in by]
    scored = [s for s in sel if s.status not in ("not_applicable", "unavailable")]
    single = sum(bool(s.raw_alarm) for s in scored)
    pers = sum(bool(s.persisted_alarm) for s in scored)
    per.append({"event": name, "rows": [a, b], "time": [str(ts_a), str(ts_b)], "windows": len(sel),
                "scored": len(scored), "single": single, "persistent": pers,
                "rate": round(single / len(scored), 3) if scored else None,
                "cp_lower": round(activation.fpr_lower95(single, len(scored)), 3) if scored else None})
out["events"] = per
out["seconds_per_window"] = round(sum(t for _, t in timing) / max(1, sum(n for n, _ in timing)), 4)
out["scored_windows_total_incl_leadin"] = sum(n for n, _ in timing)

# 對照：整條回播（時間線同一個 run_replay）在同一批窗的 raw／persisted 是否相同
t2 = time.perf_counter()
full = run_replay(bundle, src, window=w, step=w, segments=seg)
out["full_replay_seconds"] = round(time.perf_counter() - t2, 2)
out["full_replay_windows"] = len(full)
fb = {s.start // w: s for s in full}
mism = 0
for name, a, b in events:
    inside = [j for j in range(complete) if j * w >= a and (j + 1) * w <= b and ok(j)
              and not any(r in train for r in range(j * w, (j + 1) * w))]
    if not inside:
        continue
    first = max(0, inside[0] - (k - 1))
    end = (inside[-1] + 1) * w
    scores, _ = poll_once(bundle, FrameSource(fr.iloc[:end], list(bundle.x_columns)), RunnerState(cursor=first * w),
                          window=w, segments=seg[:end])
    by = {s.start // w: s for s in scores}
    for j in inside:
        s1, s2 = by.get(j), fb.get(j)
        if (s1 is None) != (s2 is None) or (s1 and (bool(s1.raw_alarm) != bool(s2.raw_alarm)
                                                    or bool(s1.persisted_alarm) != bool(s2.persisted_alarm))):
            mism += 1
out["cursor_vs_full_mismatch_windows"] = mism

# 三態規則（事件為單位）：通過＝CP 下限 > 0.5；未通過＝CP 上限 < 0.5；其餘證據不足
table = []
for m in range(1, 11):
    for x in range(m, -1, -1):
        lo, up = activation.fpr_lower95(x, m), activation.fpr_upper95(x, m)
        state = "verified" if lo > 0.5 else "missed" if up < 0.5 else "insufficient"
        table.append({"x": x, "m": m, "lower": round(lo, 3), "upper": round(up, 3), "state": state})
out["three_state"] = [r for r in table if r["state"] != "insufficient"]
ex = {}
for h, s in [(5, 5), (8, 10), (10, 10), (9, 10), (6, 6), (4, 5), (3, 6), (12, 12)]:
    ex[f"{h}/{s}"] = {"lower": round(activation.fpr_lower95(h, s), 3),
                      "min_windows_for_clean": reentry.min_windows_for_clean(h, s, k)}
out["reentry_min_windows"] = ex
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
