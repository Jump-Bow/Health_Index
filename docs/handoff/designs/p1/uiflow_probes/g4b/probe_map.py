"""G4b 探針 1：檢查報告的時段 → 自家資料集 ws-<id>-m<k> 的列號對應，以及 demo.window_detail 重算是否與報告一致。
兩台機台交錯、M1 中途換產品 B 再換回 A、M1 有一段停機缺口、資料欄名與模型欄名不同（含 FEED/TEMP 互換）、一格 -9999。
只在 scratchpad 複本與自己的資料夾跑；不碰 repo data/。"""
import json
import os
import sys
import time

G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code")
RUN = os.path.join(G, "run_map")
REPO = r"D:\奇美\PIMS資料分析"
os.makedirs(RUN, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.normcase(os.path.abspath(os.environ[k])).startswith(os.path.normcase(os.path.join(REPO, "data")))
sys.path[:0] = [os.path.join(CODE, "src"), CODE]

import numpy as np
import pandas as pd

import health_index
assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(CODE)), health_index.__file__
print("health_index from", health_index.__file__)

from health_index.adapters import registry as reg
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.bundle import build_bundle, save
from health_index.deploy.data_workspace import DataWorkspace
from health_index.health import HealthIndex

rng = np.random.default_rng(11)
N = 1000
rows = []
for t in range(N):
    ts = pd.Timestamp("2026-09-01 08:00") + pd.Timedelta(minutes=t)
    for m in ("M1", "M2"):
        if m == "M1" and 700 <= t < 760:  # M1 停機 60 分鐘
            continue
        z1, z2 = rng.normal(size=2)
        prod = "B" if (m == "M1" and 400 <= t < 500) else "A"
        feed = 10 + z1
        temp = 50 + 0.97 * z1 + 0.25 * z2
        if m == "M1" and t >= 850:  # 隱性：相關翻轉，各自仍在範圍內
            temp = 50 - 0.97 * z1 + 0.25 * z2
        pres = 3 + z2
        rows.append({"時間": ts.strftime("%Y-%m-%d %H:%M:%S"), "機台": m, "產品": prod,
                     "TEMP": feed, "FEED": temp, "P1": pres})  # 資料欄名故意與模型欄名互換
df = pd.DataFrame(rows)
df.loc[(df["機台"] == "M1").to_numpy().nonzero()[0][330], "P1"] = -9999  # 一格無效值

ws = DataWorkspace(os.environ["HEALTH_INDEX_DATA_DIR"])
up = ws.upload("two_machines.csv", df.to_csv(index=False).encode("utf-8"))
mapping = dict(timestamp="時間", features=["TEMP", "FEED", "P1"], timezone="Asia/Taipei", machine_column="機台",
               product_column="產品", machine=None, product=None, mode_column=None, campaign_column=None, mode="steady",
               y_column=None, units={"TEMP": "t/h", "FEED": "C", "P1": "bar"}, sample_seconds=60,
               invalid_codes={"P1": [-9999.0]})
rec = ws.create_snapshot(up["id"], mapping, title="兩機台")
print("machines", rec["summary"]["machines"], "rows", rec["summary"]["rows"])

# 模型欄名 FEED/TEMP/PRES；訓練＝M1 產品 A 前 300 筆（乾淨）
m1 = df[df["機台"] == "M1"].reset_index(drop=True)
train = np.c_[m1["TEMP"].to_numpy()[:300], m1["FEED"].to_numpy()[:300], m1["P1"].to_numpy()[:300]].astype(float)
mods = os.environ["HEALTH_INDEX_MODELS_DIR"]
os.makedirs(mods, exist_ok=True)
bundle = build_bundle("A", HealthIndex().fit(train), ["FEED", "TEMP", "PRES"], golden=train, created_at="v1",
                      window=20, compute_fwer=True)
save(bundle, os.path.join(mods, "model.joblib"))
regp = os.path.join(mods, "registry.json")
with open(regp, "w", encoding="utf-8") as f:
    json.dump(dict(processes=[dict(id="P", display_name="R-101", created_at="fixture-process", deleted=False,
                                   dataset="fixture", area="test", current_model_id="v1")],
                   models=[dict(id="v1", process_id="P", version=1, path="model.joblib")]), f)
decl = dict(machine="M1", product="A", feature_map={"FEED": "TEMP", "TEMP": "FEED", "PRES": "P1"},
            model_units={"FEED": "t/h", "TEMP": "C", "PRES": "bar"}, sample_seconds=60,
            anchor="2026-09-01T08:00:00+08:00", confirmed=True, actor="qa", note="probe")
t0 = time.perf_counter()
report = ws.evaluate(rec["id"], regp, mods, "v1", decl)
print("evaluate s", round(time.perf_counter() - t0, 2), "status", report["result"]["status"],
      "points", len(report["result"]["points"]), "raw", report["result"]["raw_alarm_windows"],
      "unavail", report["result"]["unavailable_windows"])
print("segments", [(s["reason"], s["rows"], s["product"]) for s in report["result"]["segments"]])

machines = report["snapshot"]["summary"]["machines"]
k = machines.index(report["declaration"]["machine"]) + 1
name = wsd.dataset_name(report["snapshot"]["id"], k)
ds, _ = reg.build(name)
src = ds.frame["source_row"].to_numpy()
concat = [r for s in report["result"]["segments"] for r in s["source_rows"]]
print("ws frame rows", len(src), "concat segments == ws source_row:", concat == src.tolist())
print("source_row unique in ws frame:", len(set(src.tolist())) == len(src))
bundle_path = str(ws.root / report["model"]["path"])
mismatch, checked, times = [], 0, []
for i, p in enumerate(report["result"]["points"]):
    pos = np.flatnonzero(src == p["source_rows"][0])
    assert len(pos) == 1, (i, pos)
    s = int(pos[0]); e = s + len(p["source_rows"])
    assert src[s:e].tolist() == p["source_rows"], i
    t0 = time.perf_counter()
    d = demo.window_detail(bundle_path, name, s, e, feature_map=report["declaration"]["feature_map"])
    times.append(time.perf_counter() - t0)
    checked += 1
    if p["raw_alarm"] is None:
        if d.get("status") != "unavailable":
            mismatch.append((i, "unavailable", d.get("status")))
        continue
    ok = d["alarm"] == p["raw_alarm"] and d["subscores"] == {k2: round(v, 4) for k2, v in p["subscores"].items()}
    if not ok:
        mismatch.append((i, p["raw_alarm"], d["alarm"], p["subscores"], d["subscores"]))
print("checked", checked, "mismatch", mismatch[:5], "n_mismatch", len(mismatch))
print("window_detail s: min %.3f median %.3f max %.3f" % (min(times), sorted(times)[len(times) // 2], max(times)))
alarm_i = next(i for i, p in enumerate(report["result"]["points"]) if p["raw_alarm"])
p = report["result"]["points"][alarm_i]
s = int(np.flatnonzero(src == p["source_rows"][0])[0]); e = s + len(p["source_rows"])
d = demo.window_detail(bundle_path, name, s, e, feature_map=report["declaration"]["feature_map"])
print("alarm window", alarm_i, "rows", s, e, "rbc", d["rbc_ranking"][:3], "direction", d["direction"])
tr = demo.variable_trend(name, d["direction"]["data_column"], s, e, pad_rows=10 * (e - s))
print("trend rows", tr["rows"], "worst_x", tr["worst_x"], "point ts", p["timestamp"], p["end_timestamp"],
      "other_spans", tr["other_spans"][:2], "x_kind", tr["x_kind"])
print("declared unit", wsd.declared_unit(name, d["direction"]["data_column"]))
segs = sorted({q["segment"] for q in report["result"]["points"]})
print("segment ids", segs)
first = segs[0]
b_i = max(i for i, q in enumerate(report["result"]["points"]) if q["segment"] == first)
q = report["result"]["points"][b_i]
s2 = int(np.flatnonzero(src == q["source_rows"][0])[0]); e2 = s2 + len(q["source_rows"])
tr2 = demo.variable_trend(name, "TEMP", s2, e2, pad_rows=10 * (e2 - s2))
print("near product B: point", b_i, q["timestamp"], "rows", s2, e2, "other_spans", tr2["other_spans"][:2])
for i, q in enumerate(report["result"]["points"]):
    if q["raw_alarm"]:
        s3 = int(np.flatnonzero(src == q["source_rows"][0])[0]); e3 = s3 + len(q["source_rows"])
        d3 = demo.window_detail(bundle_path, name, s3, e3, feature_map=report["declaration"]["feature_map"])
        print("alarm", i, q["timestamp"], "hi", round(q["health_index"], 3), "rbc", d3["rbc_ranking"][:3],
              "z", (d3["direction"] or {}).get("z"), "layers", {k: v["unhealthy"] for k, v in d3["layers"].items()})
