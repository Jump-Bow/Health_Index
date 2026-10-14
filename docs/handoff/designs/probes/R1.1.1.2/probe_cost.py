"""R1.1.1.2 探針 C：成本。資料流檔（與 ingest 同一個 schema、建在本探針資料夾）讀回看列；k_eff 計算；每輪遮罩。"""
import os, sys, time, sqlite3
SP = os.path.dirname(os.path.abspath(__file__))
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    os.environ[key] = os.path.join(SP, "data_dir" if "DATA" in key else "models_dir")
    assert os.environ[key].startswith(SP)
sys.path.insert(0, os.path.join(SP, "copy", "src")); sys.path.insert(0, SP)
import numpy as np
import health_index
assert os.path.abspath(health_index.__file__).startswith(SP)
from health_index.deploy import ingest
from probe_runlen import run_lengths  # 同資料夾探針（不 import tests/）

p = 22
path = os.path.join(SP, "data_dir", "probe_stream.sqlite3")
assert path.startswith(SP)
if os.path.exists(path):
    os.remove(path)
con = sqlite3.connect(path)
con.executescript(ingest._STREAM_TABLES)
cols = [f"x{i}" for i in range(p)]
import json
con.execute("INSERT INTO meta(id, body) VALUES (1, ?)", (json.dumps({"features": cols}),))
rng = np.random.default_rng(0)
rows = [(i, f"2026-10-14T00:{i%60:02d}:00+00:00", "M1", "A", "steady", None, f"r{i}",
         rng.standard_normal(p).astype("<f8").tobytes()) for i in range(20000)]
con.executemany("INSERT INTO rows VALUES (?,?,?,?,?,?,?,?)", rows)
con.commit(); con.close()
src = ingest.StreamSource(ingest.Path(path), "probe", cols, cols)
for n in (60, 600, 6000):
    t0 = time.perf_counter()
    for _ in range(20):
        X = src.x_slice(10000, 10000 + n)
    dt = (time.perf_counter() - t0) / 20
    t1 = time.perf_counter()
    for _ in range(20):
        r = np.stack([run_lengths(X[:, j]) for j in range(p)], axis=1)
    dm = (time.perf_counter() - t1) / 20
    print(f"資料流讀 {n} 列×{p} 欄：{dt*1000:.2f} ms；算連續長度：{dm*1000:.2f} ms")
for n, pp in ((3000, 22), (8760, 4), (20000, 50)):
    G = rng.standard_normal((n, pp)).round(1)
    t0 = time.perf_counter()
    lg = [int(run_lengths(G[:, j]).max()) for j in range(pp)]
    print(f"k_eff（基準段 {n}×{pp}）：{(time.perf_counter()-t0)*1000:.2f} ms")
