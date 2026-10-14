"""模擬伺服器內（Dash 多執行緒、同一個 Python 程序）的同時計算：鋼廠完整趨勢 + 每 60 秒的全廠總覽 (+ 重複的一份)。"""
import os, sys, time, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
dup = "--dup" in sys.argv
store = AssetStore(REG)
p = next(x for x in store.list_processes() if x["dataset"] == "steel")
cur = store.current_model(p["id"])
eff = policy.resolve(DATA, "stop_gap_minutes", policy.line_ref(p))
bp = os.path.join(MODELS, cur["path"])
t0 = time.perf_counter()
done = threading.Event()
log = []
def tl(label):
    s = time.perf_counter()
    demo.score_timeline(bp, "steel", window=None, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"],
                        acceptance=cur.get("acceptance"), activation_mode=cur.get("activation_mode"))
    log.append(f"{label}: started +{s-t0:.0f}s, took {time.perf_counter()-s:.1f}s")
def overview_loop():
    n = 0
    while not done.is_set():
        s = time.perf_counter()
        demo.assets_overview(REG, MODELS, incidents_path=INC, workspace_dir=DATA)
        n += 1
        log.append(f"overview#{n}: started +{s-t0:.0f}s, took {time.perf_counter()-s:.1f}s")
        done.wait(max(0.0, 60 - (time.perf_counter() - s)))
def summary():
    s = time.perf_counter()
    demo.assets_overview(REG, MODELS, incidents_path=INC, workspace_dir=DATA, only=p["id"])
    log.append(f"summary(only): took {time.perf_counter()-s:.1f}s")
ths = [threading.Thread(target=tl, args=("timeline#1",)), threading.Thread(target=summary)]
ov = threading.Thread(target=overview_loop, daemon=True)
for t in ths: t.start()
ov.start()
if dup:
    time.sleep(20)
    t2 = threading.Thread(target=tl, args=("timeline#2 (duplicate, +20s)",)); t2.start(); ths.append(t2)
for t in ths: t.join()
done.set()
print("\n".join(log)); print(f"wall {time.perf_counter()-t0:.1f}s")
