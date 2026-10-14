"""自動監控（static 模式）在 10 條線上的輪次耗時：第一輪（每條線第一次評分）、第二輪（讀已存分數）。給 P3-10 R3.5.1 參考。"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import monitor
for i in range(1, 5):
    t = time.perf_counter()
    rep = monitor.run_once(MODELS, DATA)
    dt = time.perf_counter() - t
    done = {k: (v.get("mode"), v.get("new_scores"), (v.get("message") or "")[:40]) for k, v in rep.lines.items()}
    print(f"[round {i}] {dt:.1f}s exit {rep.exit_code} status {rep.status}", flush=True)
    for k, v in done.items():
        print("   ", k.split("@")[0], v, flush=True)
