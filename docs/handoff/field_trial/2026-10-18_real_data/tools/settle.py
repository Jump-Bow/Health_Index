# -*- coding: utf-8 -*-
"""開機後「穩定了沒」：以運轉期後段為準，每天有幾個參數的日中位數偏離 > K 個穩健標準差（只看穩態列）。
同時列出專案自己的乾淨區段（clean_runs）。只印列號與「資料第 N 天」，不印數值。

用法（先用 run_e2e.py 跑過一次，--root 指同一個資料夾）：
  set HI_PROJECT=專案資料夾
  python settle.py --root D:\\HI_test\\runs\\T1 --day1 YYYY-MM-DD --ref 480:541 --days 432:542 [--exclude 點位1,點位2] [--only 點位,...]
  --day1：資料第 1 天的日期（當地時間）；--ref：當作「已穩定」的參考期（第幾天，含起不含迄）；--days：要列出的天數範圍。
"""
import argparse
import json
import os
import sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--root", required=True)
ap.add_argument("--day1", required=True, help="資料第 1 天（YYYY-MM-DD，當地時間）")
ap.add_argument("--ref", required=True, help="參考期 起:迄（第幾天）")
ap.add_argument("--days", required=True, help="列出 起:迄（第幾天）")
ap.add_argument("--exclude", default="")
ap.add_argument("--only", default="")
ap.add_argument("--k", type=float, default=3.0)
ap.add_argument("--tz", default="Asia/Taipei")
ap.add_argument("--window", type=int, default=60)
a = ap.parse_args()

root = Path(a.root)
os.environ["HEALTH_INDEX_DATA_DIR"] = str(root / "hi_data" / "workspace")
os.environ["HEALTH_INDEX_MODELS_DIR"] = str(root / "hi_data" / "models")
PROJECT = Path(os.environ["HI_PROJECT"])
sys.path[:0] = [str(PROJECT / "src"), str(PROJECT)]

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from health_index.adapters import registry  # noqa: E402
from health_index.deploy import workspace_datasets as wsd  # noqa: E402

res = json.loads((root / "e2e_result.json").read_text(encoding="utf-8"))
ds, gt = registry.build(res["dataset"])
fr = ds.frame
only = [c.strip() for c in a.only.split(",") if c.strip()]
excl = {c.strip() for c in a.exclude.split(",") if c.strip()}
cols = [c for c in (only or gt.x_columns) if c not in excl]
local = fr["timestamp"].dt.tz_convert(a.tz)
day = ((local - pd.Timestamp(a.day1, tz=a.tz)).dt.total_seconds() / 86400 + 1).to_numpy()
cadence = float(res["args"].get("sample_seconds") or 600)

runs = wsd.clean_runs(fr, cols, cadence)
need = 2 * wsd.minimum_rows(a.window, len(cols))
print(f"rows={len(fr)} cols={len(cols)} need={need}")
for s, e in runs:
    est = 20 * (e - s) ** 2 / 2**30
    print(f"clean run rows {s}-{e} n={e - s} day {day[s]:.1f}-{day[e - 1]:.1f} auto-suggest est {est:.2f} GB"
          + ("  <-- >= need" if e - s >= need else ""))

steady = (fr["mode"] == "steady").to_numpy() if "mode" in fr else np.ones(len(fr), bool)
X = fr[cols].to_numpy(dtype=float)
r0, r1 = (float(v) for v in a.ref.split(":"))
ref = steady & (day >= r0) & (day < r1)
med = np.nanmedian(X[ref], axis=0)
q75, q25 = np.nanpercentile(X[ref], [75, 25], axis=0)
sc = (q75 - q25) / 1.349
sc[~(sc > 0)] = np.nan
print(f"day : n_params(|daily median - reference median| > {a.k:g} robust SD)  [steady rows only]")
d0, d1 = (int(v) for v in a.days.split(":"))
for dd in range(d0, d1):
    m = steady & (day >= dd) & (day < dd + 1)
    if m.sum() < max(1, int(43200 / cadence)):  # 少於半天的穩態列不列
        continue
    z = np.abs(np.nanmedian(X[m], axis=0) - med) / sc
    n = int(np.nansum(z > a.k))
    print(f"{dd}: {n}  " + "#" * n)
