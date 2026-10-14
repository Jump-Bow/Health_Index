"""R1.1.3.1 revision probe (runs against a git-archive copy of HEAD 1c55e9a; never touches the repo data).

Measures: (1) DataWorkspace.read_snapshot on a ~10 MB snapshot (the extra read the save message would need);
(2) what normalize_frame says today for a mapping that lacks product_column (API-style: None keys removed);
(3) cost of merging blank-row positions into ranges (message helper prototype).
"""
import io
import os
import sys
import time
from pathlib import Path

SP = Path(__file__).resolve().parents[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = str(SP / "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = str(SP / "models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"]
assert "scratchpad" in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path.insert(0, str(SP / "copy" / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import health_index  # noqa: E402
assert str(SP / "copy") in health_index.__file__, health_index.__file__
print("health_index from:", health_index.__file__)

from health_index.deploy.data_workspace import DataWorkspace, normalize_frame  # noqa: E402

root = SP / "data"
ws = DataWorkspace(root)
assert str(ws.root).startswith(str(SP)), ws.root

# (1) ~10 MB CSV: 43,200 rows x 22 params, A->B->A
n, p = 43_200, 22
rng = np.random.default_rng(0)
ts = pd.date_range("2026-09-01 00:00:00", periods=n, freq="min").strftime("%Y-%m-%d %H:%M:%S")
prod = np.array(["A"] * (n // 3) + ["B"] * (n // 3) + ["A"] * (n - 2 * (n // 3)))
cols = {f"P{j:02d}": rng.normal(100, 5, n).round(5) for j in range(p)}
df = pd.DataFrame({"TIME": ts, "PROD": prod, **cols})
buf = io.StringIO()
df.to_csv(buf, index=False)
content = buf.getvalue().encode("utf-8-sig")
print("csv bytes:", len(content))
up = ws.upload("probe.csv", content)
mapping = dict(timestamp="TIME", timezone="Asia/Taipei", sample_seconds=60, machine="M1", product_column="PROD",
               mode="steady", features=list(cols), units={c: "unitless" for c in cols})
t0 = time.perf_counter()
rec = ws.create_snapshot(up["id"], mapping, title="probe")
print(f"create_snapshot: {time.perf_counter() - t0:.3f} s")
times = []
for _ in range(5):
    t0 = time.perf_counter()
    _rec, frame = ws.read_snapshot(rec["id"])
    times.append(time.perf_counter() - t0)
print("read_snapshot s:", [round(t, 3) for t in times], "rows", len(frame))

# (2) API-style mapping (None keys stripped, product fixed, no campaign column)
small = df.head(6).copy()
api_map = {k: v for k, v in dict(timestamp="TIME", timezone="Asia/Taipei", sample_seconds=60, machine="M1",
                                product="A", mode="steady", features=list(cols)[:2],
                                units={c: "unitless" for c in list(cols)[:2]}).items() if v not in (None, "")}
out, summary = normalize_frame(small, api_map)
print("api-style keys missing:", [k for k in ("product_column", "mode_column", "campaign_column", "machine_column")
                                  if k not in api_map])
print("api-style result:", out[["machine_id", "grade_label", "mode", "campaign_id"]].iloc[0].tolist(),
      summary["event_context"])

# (3) range merge prototype
def ranges(rows, limit=3):
    rows = np.asarray(rows, dtype=np.int64)
    if not rows.size:
        return [], 0
    cut = np.flatnonzero(np.diff(rows) != 1) + 1
    parts = np.split(rows, cut)
    return [(int(r[0]), int(r[-1]), int(r.size)) for r in parts[:limit]], max(0, len(parts) - limit)

blank = np.r_[np.arange(1203, 3203), [5000, 5001], [7000]]
t0 = time.perf_counter()
for _ in range(100):
    res = ranges(blank)
print("ranges:", res, f"{(time.perf_counter() - t0) / 100 * 1e3:.3f} ms each")
big = np.arange(2, 100_002)[::2]  # worst case: 50,000 isolated rows
t0 = time.perf_counter()
res = ranges(big)
print("ranges worst (50k isolated):", res[0][:1], res[1], f"{(time.perf_counter() - t0) * 1e3:.1f} ms")
