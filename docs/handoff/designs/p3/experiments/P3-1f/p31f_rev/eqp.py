import sqlite3, json, time, random
con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE monitor_scores(epoch_id TEXT NOT NULL, start_row INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(epoch_id, start_row))")
for q in ["SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row LIMIT 1",
          "SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row DESC LIMIT 1"]:
    print(q, con.execute("EXPLAIN QUERY PLAN " + q, ("e",)).fetchall())
# timing with 4 epochs x 125k rows of ~1.3KB
pad = "x" * 1100
rows = []
for e in range(4):
    for i in range(125000):
        rows.append((f"ep{e}", i * 60, json.dumps({"start_ts": f"2026-01-01T00:{i%60:02d}:00+00:00", "end_ts": "2026", "status": "healthy", "pad": pad})))
con.executemany("INSERT INTO monitor_scores VALUES (?,?,?)", rows)
con.commit()
t = time.perf_counter()
for e in range(4):
    for q in ["SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row LIMIT 1",
              "SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row DESC LIMIT 1"]:
        con.execute(q, (f"ep{e}",)).fetchone()
print("8 PK queries on 500k rows (in-memory):", round(time.perf_counter() - t, 5), "s")
