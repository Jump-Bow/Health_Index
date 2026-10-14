"""首頁（assets_overview 全廠）隨產線數的耗時；燈號快取原型（只在本腳本 monkeypatch）命中後的耗時與逐位相同。"""
import os, sys, time, json, hashlib, pickle, threading, copy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
import pandas as pd
from health_index.deploy import demo
from health_index.adapters import registry

per = {}
orig = demo._score_current
def timed(models_dir, model_rec, window, extra=None, **kw):
    t = time.perf_counter(); r = orig(models_dir, model_rec, window, extra, **kw)
    per[model_rec["id"]] = (round(time.perf_counter() - t, 2), r[2]); return r
demo._score_current = timed
def overview():
    return demo.assets_overview(REG, MODELS, incidents_path=INC, workspace_dir=DATA)
with T("assets_overview(all) cold #1"): ov1 = overview()
print("per line:", json.dumps(per, ensure_ascii=False)); per.clear()
with T("assets_overview(all) cold #2 (no cache, same as every 60 s tick today)"): ov2 = overview()

# ---- 燈號快取原型：鍵＝模型檔 sha256＋資料內容摘要＋停機門檻＋窗長；值＝(回傳, extra 的內容) 的 pickle bytes ----
_C = {}; _L = threading.Lock()
def model_sha(path):
    with open(path, "rb") as f: return hashlib.sha256(f.read()).hexdigest()
def frame_digest(frame):
    h = hashlib.sha256(); h.update(repr([(c, str(t)) for c, t in frame.dtypes.items()]).encode())
    h.update(pd.util.hash_pandas_object(frame, index=True).to_numpy().tobytes()); return h.hexdigest()
stats = {"hit": 0, "miss": 0, "key_s": 0.0}
def cached(models_dir, model_rec, window, extra=None, **kw):
    t = time.perf_counter()
    try:
        ds, _ = registry.build(model_rec["dataset"])
        key = json.dumps([model_sha(os.path.join(models_dir, model_rec["path"])), frame_digest(ds.frame), window, kw],
                         sort_keys=True, default=repr, ensure_ascii=False)
    except Exception:
        key = None
    stats["key_s"] += time.perf_counter() - t
    if key is not None:
        with _L: blob = _C.get(key)
        if blob is not None:
            stats["hit"] += 1
            r, ex = pickle.loads(blob)
            if extra is not None: extra.update(ex)
            return r
    stats["miss"] += 1
    ex = {}
    r = orig(models_dir, model_rec, window, ex, **kw)
    if extra is not None: extra.update(ex)
    if key is not None and r[2] in ("healthy", "alarm"):
        with _L: _C[key] = pickle.dumps((r, ex))
    return r
demo._score_current = cached
with T("cached overview miss"): ov3 = overview()
print(stats); stats.update(hit=0, miss=0, key_s=0.0)
with T("cached overview hit"): ov4 = overview()
print(stats)
strip = lambda ov: json.dumps([{k: v for k, v in a.items()} for a in ov["assets"]], sort_keys=True, default=repr, ensure_ascii=False)
print("lamp fields identical (no cache vs cache miss vs cache hit):", strip(ov1) == strip(ov3) == strip(ov4))
print("lines:", len(ov4["assets"]), "cache bytes:", sum(len(v) for v in _C.values()))
