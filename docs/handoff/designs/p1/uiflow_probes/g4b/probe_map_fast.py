"""G4b 探針 1：檢查報告的時段 → 自家資料集 ws-<id>-m<k> 的列號對應，以及 demo.window_detail 重算是否與報告一致。
兩台機台交錯、M1 中途換產品 B 再換回 A、M1 有一段停機缺口、資料欄名與模型欄名不同（含 FEED/TEMP 互換）、一格 -9999。
只在 scratchpad 複本與自己的資料夾跑；不碰 repo data/。"""
import json
import os
import sys
import time

G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code")
RUN = os.path.join(G, "rev", "run_map2")
REPO = r"D:\奇美\PIMS資料分析"
os.makedirs(RUN, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.normcase(os.path.abspath(os.environ[k])).startswith(os.path.normcase(os.path.join(REPO, "data")))
sys.path[:0] = [os.path.join(CODE, "src"), CODE, os.path.join(CODE, "tests")]
from p011_fixtures import fast_config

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
bundle = build_bundle("A", HealthIndex(fast_config()).fit(train), ["FEED", "TEMP", "PRES"], golden=train, created_at="v1",
                      window=20, compute_fwer=False)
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
pts = report["result"]["points"]
machines = report["snapshot"]["summary"]["machines"]
name = wsd.dataset_name(report["snapshot"]["id"], machines.index("M1") + 1)
src = wsd.build(name)[0].frame["source_row"].to_numpy()
fired = [i for i, p in enumerate(pts) if p["raw_alarm"]]
print("REV fired", fired, "persisted", [i for i in fired if pts[i]["persisted_alarm"]],
      "unreadable", [i for i, p in enumerate(pts) if p["raw_alarm"] is None])
diff = [i for i in fired if int(np.flatnonzero(src == pts[i]["source_rows"][0])[0]) != pts[i]["start"]]
print("REV fired windows whose dataset start != in-segment start:", len(diff), "of", len(fired))
