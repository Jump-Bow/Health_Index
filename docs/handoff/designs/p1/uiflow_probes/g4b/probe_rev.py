"""G4b 修訂探針（紅隊意見查證）：
(1) fx8 夾具的觸發段裡哪些是持續觸發（T-PR1 改成「持續觸發排最前」後第一個選項是哪一段）；
(2) 觸發段排行前兩名是否同分（fx8 不該同分，T-PR1 才有鑑別力）；
(3) 殘差只剩 1 維（參數數－主成分數＝1）時，每個參數的 RBC 是否都等於 SPE（紅隊「結構上一定同分」）；
(4) 沒觸發的段主因 |z| 分布（紅隊「沒觸發的段幾乎都 |z|<1、主因卡一定寫關係改變」）。
只在暫存複本跑；HEALTH_INDEX_* 指到自己的資料夾並 assert；不啟動伺服器。"""
import json
import os
import sys
import warnings

G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code")
RUN = os.path.join(G, "rev", "run")
REPO = r"D:\奇美\PIMS資料分析"
os.makedirs(RUN, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.normcase(os.path.abspath(os.environ[k])).startswith(os.path.normcase(os.path.join(REPO, "data")))
sys.path[:0] = [os.path.join(CODE, "src"), CODE, os.path.join(CODE, "tests")]
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd

import health_index
assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(CODE)), health_index.__file__
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.alarms import build_alarm_event
from health_index.deploy.bundle import build_bundle, load, save
from health_index.deploy.data_workspace import DataWorkspace
from health_index.deploy.episodes import direction_of
from health_index.deploy.runner import WindowScore
from health_index.health import HealthIndex
from p011_fixtures import fast_config

P, N, GOLD, DRIFT = 8, 1200, 600, 960
rng = np.random.default_rng(2026)
lat = rng.normal(size=(N, 3))
W = rng.normal(size=(3, P))
X = lat @ W + 0.3 * rng.normal(size=(N, P)) + 50
X[DRIFT:, 3] = 100 - X[DRIFT:, 3]
cols = [f"TI{100 + j}" for j in range(P)]
data_cols = [f"D{j}" for j in range(P)]
df = pd.DataFrame(np.round(X, 4), columns=data_cols)
df.insert(0, "時間", pd.date_range("2026-09-01 08:00", periods=N, freq="min").strftime("%Y-%m-%d %H:%M:%S"))
df["產品"], df["機台"] = "A", "R-101"
ws = DataWorkspace(os.environ["HEALTH_INDEX_DATA_DIR"])
up = ws.upload("fx8.csv", df.to_csv(index=False).encode("utf-8"))
rec = ws.create_snapshot(up["id"], dict(timestamp="時間", features=data_cols, timezone="Asia/Taipei", machine_column="機台",
                                         product_column="產品", machine=None, product=None, mode_column=None,
                                         campaign_column=None, mode="steady", y_column=None,
                                         units={c: "kg/h" for c in data_cols}, sample_seconds=60), title="FX8")
mods = os.environ["HEALTH_INDEX_MODELS_DIR"]
os.makedirs(mods, exist_ok=True)
hi = HealthIndex(fast_config()).fit(X[:GOLD])
save(build_bundle("A", hi, cols, golden=X[:GOLD], created_at="v1", window=20, compute_fwer=False),
     os.path.join(mods, "model.joblib"))
regp = os.path.join(mods, "registry.json")
with open(regp, "w", encoding="utf-8") as f:
    json.dump(dict(processes=[dict(id="P", display_name="R-101", created_at="fixture-process", deleted=False,
                                   dataset="fixture", area="test", current_model_id="v1")],
                   models=[dict(id="v1", process_id="P", version=1, path="model.joblib")]), f)
decl = dict(machine="R-101", product="A", feature_map=dict(zip(cols, data_cols)), model_units={c: "kg/h" for c in cols},
            sample_seconds=60, anchor="2026-09-01T08:00:00+08:00", confirmed=True, actor="qa", note="probe")
rep = ws.evaluate(rec["id"], regp, mods, "v1", decl)
pts = rep["result"]["points"]
print("windows", len(pts), "raw", [i for i, p in enumerate(pts) if p["raw_alarm"]],
      "persisted", [i for i, p in enumerate(pts) if p["persisted_alarm"]],
      "unreadable", [i for i, p in enumerate(pts) if p["raw_alarm"] is None],
      "summary raw/persisted", rep["result"]["raw_alarm_windows"], rep["result"]["persisted_alarm_windows"])
name = wsd.dataset_name(rec["id"], 1)
frame = wsd.build(name)[0].frame
src = frame["source_row"].to_numpy()
b = load(str(ws.root / rep["model"]["path"]))
m = b.health.mspc_
print("model p, k (residual dims)", len(cols), m.P_k_.shape[1], "->", len(cols) - m.P_k_.shape[1])
fmap = rep["declaration"]["feature_map"]
unfired_z, ties = [], []
for i, p in enumerate(pts):
    if p["raw_alarm"] is None:
        continue
    s = int(np.flatnonzero(src == p["source_rows"][0])[0]); e = s + len(p["source_rows"])
    Xw = frame[[fmap[c] for c in cols]].to_numpy(float)[s:e]
    sc = WindowScore(**{k: p[k] for k in ("start", "end", "health_index", "subscores", "hard_gates", "raw_alarm",
                                          "persisted_alarm", "consecutive")}, fwer=p.get("fwer"), status=p["status"],
                     reasons=p["reasons"])
    top = build_alarm_event(b, sc, Xw).top_contributors
    d = direction_of(m.mean_, m.std_, Xw, cols.index(top[0][0]), variable=top[0][0], column_name=top[0][0],
                     data_column=fmap[top[0][0]])
    if p["raw_alarm"]:
        print("fired", i, "persisted", p["persisted_alarm"], "top2", top[:2], "z", d["z"], "tie", top[0][1] == top[1][1])
        ties.append(top[0][1] == top[1][1])
    else:
        unfired_z.append(abs(d["z"]))
print("unfired windows", len(unfired_z), "with |z|<1:", sum(z < 1 for z in unfired_z), "max |z|", max(unfired_z))
print("any tie among fired:", any(ties))

# (3) 殘差 1 維：3 個參數、2 個主成分（直接用 mspc 的投影算 RBC 與 SPE，比對是否相等）
from health_index.detectors.mspc import MSPC  # noqa: E402
import inspect  # noqa: E402
print("MSPC signature", inspect.signature(MSPC.__init__))
