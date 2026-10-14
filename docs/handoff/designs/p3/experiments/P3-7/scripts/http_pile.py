"""首頁每 60 秒刷新時，若一次刷新要 ~56 秒以上，下一次刷新會疊上去：每 45 秒發一次首頁請求（共 3 次），看回應時間是否越來越長。"""
import os, sys, time, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import http_probe as hp
t0 = time.perf_counter(); ths = []
for i in range(3):
    th = threading.Thread(target=hp.go, args=(f"home refresh #{i+1} (sent +{45*i}s)", hp.home)); th.start(); ths.append(th)
    if i < 2: time.sleep(45)
for th in ths: th.join()
print(f"[http] wall {time.perf_counter()-t0:.0f}s")
