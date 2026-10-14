"""G4b 探針 4：測試夾具可行性——8 個參數、隱性偏移（一個參數與其他參數的關係翻轉、每個參數都還在正常範圍內），
快速設定（視窗 20、重抽次數小）。確認：檢查報告有觸發的時段；觸發時段排行第一是被翻轉的參數；主因 |z| < 1（寫「關係改變」）；
每個參數在該段的平均都在正常平均 ± 1 個正常波動內（單變數管制圖抓不到）；輕量路徑（存的分數＋同一套排行）與 window_detail 排行相同。"""
import json
import os
import sys
import time

G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
CODE = os.path.join(G, "code")
RUN = os.path.join(G, "run_fixture")
REPO = r"D:\奇美\PIMS資料分析"
os.makedirs(RUN, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.normcase(os.path.abspath(os.environ[k])).startswith(os.path.normcase(os.path.join(REPO, "data")))
sys.path[:0] = [os.path.join(CODE, "src"), CODE, os.path.join(CODE, "tests")]
import warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd

import health_index
assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(CODE)), health_index.__file__
from health_index.deploy import demo, workspace_datasets as wsd
from health_index.deploy.alarms import build_alarm_event
from health_index.deploy.bundle import build_bundle, load, save
from health_index.deploy.data_workspace import DataWorkspace
from health_index.deploy.episodes import direction_of
from health_index.deploy.runner import WindowScore
from health_index.health import HealthIndex
from p011_fixtures import fast_config

T0 = time.perf_counter()
P, N, GOLD, DRIFT = 8, 1200, 600, 960
rng = np.random.default_rng(2026)
lat = rng.normal(size=(N, 3))
W = rng.normal(size=(3, P))
X = lat @ W + 0.3 * rng.normal(size=(N, P)) + 50
X[DRIFT:, 3] = 100 - X[DRIFT:, 3]  # 第 4 個參數（TI103）與其他參數的關係翻轉；平均與波動幅度不變
cols = [f"TI{100 + j}" for j in range(P)]
data_cols = [f"D{j}" for j in range(P)]  # 資料欄名與模型欄名不同（D2b 欄位對應）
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
print("evaluate done", round(time.perf_counter() - T0, 2), "s; windows", len(pts), "raw alarms",
      [i for i, p in enumerate(pts) if p["raw_alarm"]], "golden-period alarms",
      [i for i, p in enumerate(pts) if p["raw_alarm"] and i < GOLD // 20])
name = wsd.dataset_name(rec["id"], 1)
frame = wsd.build(name)[0].frame
src = frame["source_row"].to_numpy()
b = load(str(ws.root / rep["model"]["path"]))
m = b.health.mspc_
fmap = rep["declaration"]["feature_map"]
for i in [j for j, p in enumerate(pts) if p["raw_alarm"]][:6]:
    p = pts[i]
    s = int(np.flatnonzero(src == p["source_rows"][0])[0]); e = s + len(p["source_rows"])
    d = demo.window_detail(str(ws.root / rep["model"]["path"]), name, s, e, feature_map=fmap)
    Xw = frame[[fmap[c] for c in cols]].to_numpy(float)[s:e]
    sc = WindowScore(**{k: p[k] for k in ("start", "end", "health_index", "subscores", "hard_gates", "raw_alarm",
                                          "persisted_alarm", "consecutive")}, fwer=p.get("fwer"), status=p["status"],
                     reasons=p["reasons"])
    ev = build_alarm_event(b, sc, Xw)
    top = ev.top_contributors[0][0]
    light_dir = direction_of(m.mean_, m.std_, Xw, cols.index(top), variable=top, column_name=top, data_column=fmap[top])
    zmeans = np.abs((Xw.mean(axis=0) - m.mean_) / m.std_)
    print(i, p["timestamp"], "rows", s, e, "top3", d["rbc_ranking"][:3], "z", d["direction"]["z"],
          "max|mean z|", round(float(zmeans.max()), 2), "same ranking", ev.top_contributors == [tuple(x) for x in d["rbc_ranking"]]
          or [list(x) for x in ev.top_contributors] == d["rbc_ranking"], "same dir", light_dir == d["direction"])
print("total", round(time.perf_counter() - T0, 2), "s")
