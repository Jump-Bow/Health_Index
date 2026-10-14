"""R2.1.1 設計探針（唯讀量測）：示範資料的產品分布與最後一列產品、建模最少筆數、clean_runs 成本、資料流讀取成本。"""
import os
import sys
import time
import json
import sqlite3
from pathlib import Path

SP = Path(os.environ["P3GAP_SP"])
assert os.environ["HEALTH_INDEX_DATA_DIR"].replace("\\", "/").startswith(str(SP).replace("\\", "/")), os.environ["HEALTH_INDEX_DATA_DIR"]
assert os.environ["HEALTH_INDEX_MODELS_DIR"].replace("\\", "/").startswith(str(SP).replace("\\", "/"))

import numpy as np
import pandas as pd
import health_index
assert str(SP).replace("\\", "/").lower() in health_index.__file__.replace("\\", "/").lower(), health_index.__file__
print("health_index from", health_index.__file__)

from health_index.adapters import registry
from health_index.deploy import workspace_datasets as wsd
from health_index.interface import GRADE_LABEL, MODE, TIMESTAMP

out = {}
# (a) demo datasets
for name in ["tep", "tep_tp", "synthetic", "uci_gas_drift", "ccpp", "steel"]:
    try:
        t0 = time.perf_counter()
        ds, gt = registry.build(name)
        fr = ds.frame
        g = fr[GRADE_LABEL].astype(str) if GRADE_LABEL in fr.columns else None
        info = {"rows": len(fr), "build_s": round(time.perf_counter() - t0, 2), "has_grade": g is not None,
                "has_mode": MODE in fr.columns, "n_x": len(ds.x_columns)}
        if g is not None:
            seq = g.ne(g.shift()).cumsum()
            info["n_segments_by_grade"] = int(seq.max())
            info["products"] = sorted(g.unique().tolist())[:12]
            info["last_product"] = g.iloc[-1]
            gm = np.asarray(gt.golden_mask, dtype=bool)
            info["golden_products"] = sorted(g[gm].unique().tolist()) if gm.any() else []
            info["last_in_golden_products"] = g.iloc[-1] in set(info["golden_products"])
        if TIMESTAMP in fr.columns:
            dt = fr[TIMESTAMP].diff().dt.total_seconds().dropna()
            info["median_dt_s"] = float(dt.median()) if len(dt) else None
        out[name] = info
    except Exception as exc:  # noqa
        out[name] = {"error": f"{type(exc).__name__}: {exc}"}

# (b) need values
out["need_rows"] = {p: 2 * wsd.minimum_rows(60, p) for p in (3, 5, 10, 18, 20, 22, 30, 50)}

# (c) clean_runs cost on own-data-shaped frames
def frame(n, p, seg=7200, cadence=60):
    ts = pd.date_range("2026-01-01", periods=n, freq=f"{cadence}s", tz="UTC")
    rng = np.random.default_rng(0)
    df = pd.DataFrame({TIMESTAMP: ts, GRADE_LABEL: np.where((np.arange(n) // seg) % 2 == 0, "A", "D"),
                       MODE: "steady", "campaign_id": ((np.arange(n) // seg)).astype(str), "machine_id": "M1"})
    x = rng.normal(size=(n, p))
    x[rng.random(n) < 0.0005, 0] = np.nan  # 零星無效值
    for j in range(p):
        df[f"x{j}"] = x[:, j]
    return df

for n in (43_200, 259_200):
    df = frame(n, 22)
    cols = [f"x{j}" for j in range(22)]
    t0 = time.perf_counter()
    runs = wsd.clean_runs(df, cols, 60.0)
    t1 = time.perf_counter()
    xa = df[cols].to_numpy(dtype=float)
    best = max(((e - s) for s, e in runs), default=0)
    ok = [(s, e) for s, e in runs if e - s >= 440 and wsd._varies(xa[s:e])]
    t2 = time.perf_counter()
    out[f"clean_runs_{n}x22"] = {"runs": len(runs), "best": int(best), "qualifying": len(ok),
                                  "clean_runs_s": round(t1 - t0, 3), "varies_s": round(t2 - t1, 3)}

# (d) stream frame() read cost: build a stream-shaped sqlite like ingest._STREAM_TABLES
from health_index.deploy.ingest import StreamSource, _STREAM_TABLES
for n in (43_200, 259_200):
    path = SP / "dd" / f"probe_stream_{n}.sqlite3"
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(_STREAM_TABLES)
    df = frame(n, 22)
    x = df[[f"x{j}" for j in range(22)]].to_numpy(dtype="<f8")
    rows = [(i, df[TIMESTAMP].iloc[i].isoformat(), "M1", df[GRADE_LABEL].iloc[i], "steady", df["campaign_id"].iloc[i],
             f"f.csv:{i+2}", x[i].tobytes()) for i in range(n)]
    con.executemany("INSERT INTO rows VALUES (?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    src = StreamSource(path, "probe", [f"x{j}" for j in range(22)], [f"x{j}" for j in range(22)])
    t0 = time.perf_counter()
    fr = src.frame()
    t1 = time.perf_counter()
    t2 = time.perf_counter()
    li = src.last_row_info()
    t3 = time.perf_counter()
    out[f"stream_frame_{n}x22"] = {"rows": len(fr), "frame_s": round(t1 - t0, 3), "last_row_info_s": round(t3 - t2, 4),
                                    "db_mb": round(path.stat().st_size / 1e6, 1)}
    path.unlink()

print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
