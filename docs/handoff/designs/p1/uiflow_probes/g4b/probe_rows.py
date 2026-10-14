import os, sys, json, sqlite3
G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
ws = os.path.join(G, "run_map", "ws")
con = sqlite3.connect("file:" + os.path.join(ws, "catalog.sqlite3").replace("\\", "/") + "?mode=ro", uri=True)
idx = json.loads(con.execute("SELECT body FROM reports").fetchone()[0]); con.close()
rep = json.load(open(os.path.join(ws, idx["path"]), encoding="utf-8"))
pts = rep["result"]["points"]
for i in (0, 1, 19, 20, 21, 30, 41):
    p = pts[i]
    print(i, "segment", p["segment"], "start/end", p["start"], p["end"], "source_rows", p["source_rows"][0], "-", p["source_rows"][-1], "n", len(p["source_rows"]), "ts", p["timestamp"])
print("keys", sorted(pts[0].keys()))
print("report keys", sorted(rep.keys()), "model keys", sorted(rep["model"].keys()))
print("decl keys", sorted(rep["declaration"].keys()))
print("seg keys", sorted(rep["result"]["segments"][0].keys()))
