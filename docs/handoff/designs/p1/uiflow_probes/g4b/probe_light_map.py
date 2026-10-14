"""G4b 探針 5：probe_map.py 的兩機台／換產品／停機／欄名互換報告上，逐段比對「存的分數＋同一組排行函式」與 window_detail。"""
import os, sys, json, sqlite3
G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code"); RUN = os.path.join(G, "run_map")
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws"); os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
assert not os.path.normcase(os.environ["HEALTH_INDEX_DATA_DIR"]).startswith(os.path.normcase(r"D:\奇美\PIMS資料分析\data"))
sys.path[:0] = [os.path.join(CODE, "src"), CODE]
import warnings; warnings.filterwarnings("ignore")
import numpy as np
import health_index; assert health_index.__file__.lower().startswith(CODE.lower())
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.alarms import build_alarm_event
from health_index.deploy.bundle import load
from health_index.deploy.data_workspace import DataWorkspace
from health_index.deploy.episodes import direction_of
from health_index.deploy.runner import WindowScore
ws = DataWorkspace(os.environ["HEALTH_INDEX_DATA_DIR"])
rep = ws.report(ws.reports()[0]["id"])
pts = rep["result"]["points"]; fmap = rep["declaration"]["feature_map"]
k = rep["snapshot"]["summary"]["machines"].index(rep["declaration"]["machine"]) + 1
name = wsd.dataset_name(rep["snapshot"]["id"], k)
frame = wsd.build(name)[0].frame; src = frame["source_row"].to_numpy()
bp = str(ws.root / rep["model"]["path"]); b = load(bp); cols = list(b.x_columns); m = b.health.mspc_
same, diff, skipped = 0, [], 0
for i, p in enumerate(pts):
    if p["raw_alarm"] is None:
        skipped += 1; continue
    s = int(np.flatnonzero(src == p["source_rows"][0])[0]); e = s + len(p["source_rows"])
    X = frame[[fmap[c] for c in cols]].to_numpy(float)[s:e]
    sc = WindowScore(start=p["start"], end=p["end"], health_index=p["health_index"], subscores=p["subscores"],
                     hard_gates=p["hard_gates"], raw_alarm=p["raw_alarm"], persisted_alarm=p["persisted_alarm"],
                     consecutive=p["consecutive"], fwer=p.get("fwer"), status=p["status"], reasons=p["reasons"])
    ranking = [[str(c), float(v)] for c, v in build_alarm_event(b, sc, X).top_contributors]
    top = ranking[0][0]
    dr = direction_of(m.mean_, m.std_, X, cols.index(top), variable=top, column_name=top, data_column=fmap[top])
    d = demo.window_detail(bp, name, s, e, feature_map=fmap)
    if ranking == d["rbc_ranking"] and dr == d["direction"]:
        same += 1
    else:
        diff.append((i, ranking, d["rbc_ranking"], dr, d["direction"]))
print("same", same, "diff", len(diff), "skipped(unavailable)", skipped, diff[:2])
