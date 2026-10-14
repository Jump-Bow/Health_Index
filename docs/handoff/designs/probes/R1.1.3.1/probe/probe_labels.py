"""R1.1.3.1 design probe (read-only on repo; runs against a git-archive copy of HEAD).

Measures: (1) what HEAD does with blank / unknown labels in normalize_frame (block vs invalid modes);
(2) cost of a vectorized per-machine run-number function on 100k and 525,600 rows;
(3) cost of scanning label columns of a 525,600-row stream-like SQLite table (the rejected alternative);
(4) cost of a pure-Python incremental fold over 10,000 rows.
"""
import os
import sqlite3
import sys
import tempfile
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

from health_index.deploy.data_workspace import normalize_frame  # noqa: E402
from health_index.deploy.sources import segment_starts  # noqa: E402


def frame(n=12):
    t = pd.date_range("2026-01-01 00:00", periods=n, freq="min").astype(str)
    return pd.DataFrame({"time": t, "product": ["A"] * n, "mode": ["steady"] * n,
                         "p1": np.arange(n, dtype=float), "p2": np.arange(n, dtype=float) * 2})


def mapping(**kw):
    m = dict(timestamp="time", timezone="Asia/Taipei", sample_seconds=60, machine_column=None, machine="M1",
             product_column="product", product=None, mode_column="mode", mode=None, campaign_column=None,
             y_column=None, features=["p1", "p2"], units={"p1": "bar", "p2": "bar"})
    m.update(kw)
    return m


print("\n== (1) blank / unknown labels ==")
for label, mut in [("blank product", lambda f: f.__setitem__("product", ["A"] * 5 + [""] * 2 + ["A"] * 5)),
                   ("NaN product", lambda f: f.__setitem__("product", ["A"] * 5 + [None] * 2 + ["A"] * 5)),
                   ("mode RUN", lambda f: f.__setitem__("mode", ["steady"] * 5 + ["RUN"] * 2 + ["steady"] * 5))]:
    for how in ("block", "invalid"):
        f = frame()
        mut(f)
        try:
            normalize_frame(f, mapping(), undeclared_text=how)
            print(f"{label:14s} {how:8s}: accepted")
        except ValueError as exc:
            print(f"{label:14s} {how:8s}: ValueError: {exc}")

# fixed product/mode, no columns: every row labeled by the person
f = frame()
out, summary = normalize_frame(f.drop(columns=["product", "mode"]),
                               mapping(product_column=None, product="A", mode_column=None, mode="steady"))
print("fixed labels ->", out[["machine_id", "grade_label", "mode", "campaign_id"]].iloc[0].to_dict(),
      "event_context:", summary["event_context"])


print("\n== (2) vectorized run numbers ==")


def run_numbers(fr):
    """1-based per machine; +1 when (product, declared campaign) differs from previous row of the same machine."""
    machine = fr["machine_id"].astype(str).to_numpy() if "machine_id" in fr else np.full(len(fr), "")
    key = fr["grade_label"].astype(str)
    if "campaign_id" in fr:
        key = key + "\x1f" + fr["campaign_id"].astype(str)
    key = key.to_numpy()
    out = np.zeros(len(fr), dtype=np.int64)
    for m in pd.unique(machine):
        idx = np.flatnonzero(machine == m)
        k = key[idx]
        ch = np.empty(len(k), dtype=bool)
        ch[0] = True
        ch[1:] = k[1:] != k[:-1]
        out[idx] = np.cumsum(ch)
    return out


for n in (100_000, 525_600):
    rng = np.random.default_rng(0)
    prods = np.repeat(rng.choice(list("ABCD"), size=n // 1000 + 1), 1000)[:n]
    fr = pd.DataFrame({"machine_id": "M1", "grade_label": prods, "campaign_id": "not_provided"})
    t0 = time.perf_counter()
    for _ in range(5):
        r = run_numbers(fr)
    dt = (time.perf_counter() - t0) / 5
    print(f"n={n:>7,}: run_numbers {dt * 1000:.1f} ms, runs={int(r.max())}")
    ts = pd.date_range("2026-01-01", periods=n, freq="min")
    fr2 = fr.assign(timestamp=ts, mode="steady")
    t0 = time.perf_counter()
    segment_starts(fr2, stop_gap_minutes=30, sample_seconds=60)
    print(f"           (reference) segment_starts {(time.perf_counter() - t0) * 1000:.1f} ms")

# A->B->A import check with the prototype
f = frame(9)
f["product"] = ["A"] * 3 + ["B"] * 3 + ["A"] * 3
out, _ = normalize_frame(f, mapping())
print("A->B->A runs:", run_numbers(out).tolist())
f["camp"] = ["x"] * 2 + ["y"] + ["y"] * 3 + ["y"] * 3
out, _ = normalize_frame(f, mapping(campaign_column="camp"))
print("with declared campaign change inside first A:", run_numbers(out).tolist())


print("\n== (3) scan label columns of a 525,600-row stream-like table ==")
with tempfile.TemporaryDirectory(dir=str(SP / "data")) as d:
    db = Path(d) / "s.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE rows(row INTEGER PRIMARY KEY, ts TEXT NOT NULL, machine_id TEXT, grade_label TEXT, "
                "mode TEXT, campaign_id TEXT, source_ref TEXT, x BLOB NOT NULL)")
    n = 525_600
    xs = np.zeros(22, dtype="<f8").tobytes()
    rows = ((i, f"2026-01-01T00:00:00+00:00", "M1", "ABCD"[(i // 1000) % 4], "steady", "not_provided",
             f"f.csv:{i}", xs) for i in range(n))
    con.executemany("INSERT INTO rows VALUES (?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    size = db.stat().st_size / 1024 / 1024
    for rep in range(2):
        con = sqlite3.connect(db)
        t0 = time.perf_counter()
        got = con.execute("SELECT grade_label, campaign_id FROM rows ORDER BY row").fetchall()
        dt = time.perf_counter() - t0
        con.close()
        print(f"scan {len(got):,} rows ({size:.0f} MB file): {dt * 1000:.0f} ms (rep {rep})")


print("\n== (4) pure-Python incremental fold, 10,000 rows ==")
acc = {"machines": {}}
prods = np.repeat(list("ABAB"), 2500)
t0 = time.perf_counter()
for p in prods:
    st = acc["machines"].setdefault("M1", {"key": None, "n": 0})
    k = (str(p), "not_provided")
    if st["key"] != list(k):
        st["key"], st["n"] = list(k), st["n"] + 1
print(f"fold 10,000 rows: {(time.perf_counter() - t0) * 1000:.1f} ms, n={acc['machines']['M1']['n']}")
