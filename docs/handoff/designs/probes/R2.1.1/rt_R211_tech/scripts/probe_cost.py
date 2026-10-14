"""紅隊探針（唯讀）：重量 clean_runs／_varies 與 StreamSource.frame() 的成本；另估 %.17g 匯出每列位元組數。"""
import os
import time
import json
import sqlite3
from pathlib import Path

SP = Path(os.environ["RT_SP"])
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.environ[k].replace("\\", "/").lower().startswith(str(SP).replace("\\", "/").lower()), (k, os.environ[k])

import numpy as np
import pandas as pd
import health_index
assert str(SP).replace("\\", "/").lower() in health_index.__file__.replace("\\", "/").lower(), health_index.__file__
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.ingest import StreamSource, _STREAM_TABLES
from health_index.interface import GRADE_LABEL, MODE, TIMESTAMP


def frame(n, p, seg=7200, cadence=60):
    ts = pd.date_range("2026-01-01", periods=n, freq=f"{cadence}s", tz="UTC")
    rng = np.random.default_rng(0)
    df = pd.DataFrame({TIMESTAMP: ts, GRADE_LABEL: np.where((np.arange(n) // seg) % 2 == 0, "A", "D"),
                       MODE: "steady", "campaign_id": ((np.arange(n) // seg)).astype(str), "machine_id": "M1"})
    x = rng.normal(loc=100.0, scale=5.0, size=(n, p))
    for j in range(p):
        df[f"x{j}"] = x[:, j]
    return df

out = {}
cols = [f"x{j}" for j in range(22)]
for n in (43_200, 259_200):
    df = frame(n, 22)
    t0 = time.perf_counter(); runs = wsd.clean_runs(df, cols, 60.0); t1 = time.perf_counter()
    xa = df[cols].to_numpy(dtype=float)
    ok = [(s, e) for s, e in runs if e - s >= 440 and wsd._varies(xa[s:e])]
    t2 = time.perf_counter()
    out[f"clean_runs_{n}"] = {"clean_runs_s": round(t1 - t0, 3), "varies_s": round(t2 - t1, 3), "runs": len(runs)}
    if n == 259_200:
        path = SP / "dd" / "rt_stream.sqlite3"
        if path.exists():
            path.unlink()
        con = sqlite3.connect(path); con.executescript(_STREAM_TABLES)
        con.executemany("INSERT INTO rows VALUES (?,?,?,?,?,?,?,?)",
                        [(i, df[TIMESTAMP].iloc[i].isoformat(), "M1", df[GRADE_LABEL].iloc[i], "steady",
                          df["campaign_id"].iloc[i], f"f.csv:{i+2}", xa[i].astype("<f8").tobytes()) for i in range(n)])
        con.commit(); con.close()
        src = StreamSource(path, "rt", cols, cols)
        t0 = time.perf_counter(); fr = src.frame(); t1 = time.perf_counter()
        t2 = time.perf_counter(); part = src.frame(n - 300, n); t3 = time.perf_counter()
        out["stream_frame_259200"] = {"full_s": round(t1 - t0, 2), "last300_s": round(t3 - t2, 4),
                                      "db_mb": round(path.stat().st_size / 1e6, 1)}
        path.unlink()
    # %.17g 匯出每列位元組（d 批 TD-1 要逐位還原）
    sample = df.iloc[:2000]
    lines = []
    for r in sample.itertuples(index=False):
        vals = ",".join("%.17g" % getattr(r, c) for c in cols)
        lines.append(f"{getattr(r, TIMESTAMP).isoformat()},M1,{getattr(r, GRADE_LABEL)},steady,{getattr(r, 'campaign_id')},{vals}\n")
    bpr = sum(len(s.encode()) for s in lines) / len(lines)
    out["export_bytes_per_row_22p"] = round(bpr, 1)
    out["rows_in_10MB_22p"] = int(10 * 1024 * 1024 / bpr)
print(json.dumps(out, ensure_ascii=False, indent=1))
