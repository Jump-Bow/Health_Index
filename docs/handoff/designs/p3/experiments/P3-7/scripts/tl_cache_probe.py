"""完整趨勢快取原型（只在本腳本）：鍵的計算成本、命中成本、pickle 大小；命中結果與直接計算逐位相同；呼叫端改回傳 dict 不污染快取。"""
import os, sys, time, json, hashlib, pickle
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
import pandas as pd
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.adapters import registry
C = {}
def model_sha(path):
    with open(path, "rb") as f: return hashlib.sha256(f.read()).hexdigest()
def frame_digest(frame):
    h = hashlib.sha256(); h.update(repr([(c, str(t)) for c, t in frame.dtypes.items()]).encode())
    h.update(pd.util.hash_pandas_object(frame, index=True).to_numpy().tobytes()); return h.hexdigest()
def key_of(bp, name, kw):
    ds, _ = registry.build(name)
    return json.dumps(["score_timeline", model_sha(bp), name, frame_digest(ds.frame), kw], sort_keys=True, default=repr, ensure_ascii=False)
def cached_tl(bp, name, **kw):
    t = time.perf_counter(); k = key_of(bp, name, kw); tk = time.perf_counter() - t
    if k in C:
        t = time.perf_counter(); r = pickle.loads(C[k]); return r, ("hit", tk, time.perf_counter() - t)
    r = demo.score_timeline(bp, name, **kw)
    t = time.perf_counter(); C[k] = pickle.dumps(r, protocol=pickle.HIGHEST_PROTOCOL); return r, ("miss", tk, time.perf_counter() - t)
store = AssetStore(REG)
for ds_name in sys.argv[1:]:
    p = next(x for x in store.list_processes() if x["dataset"] == ds_name)
    cur = store.current_model(p["id"]); eff = policy.resolve(DATA, "stop_gap_minutes", policy.line_ref(p))
    bp = os.path.join(MODELS, cur["path"])
    kw = dict(window=None, stop_gap_minutes=eff["value"], stop_gap_source=eff["source"], line_name=p["display_name"],
              acceptance=cur.get("acceptance"), activation_mode=cur.get("activation_mode"))
    t = time.perf_counter(); r1, s1 = cached_tl(bp, ds_name, **kw); d1 = time.perf_counter() - t
    r1["stop_gap_unbound"] = False  # 呼叫端（_run）會改回傳 dict
    t = time.perf_counter(); r2, s2 = cached_tl(bp, ds_name, **kw); d2 = time.perf_counter() - t
    direct = demo.score_timeline(bp, ds_name, **kw)
    print(f"[probe] {ds_name}: miss {d1:.2f}s (key {s1[1]:.3f}s, dumps {s1[2]:.3f}s); hit {d2:.3f}s (key {s2[1]:.3f}s, loads {s2[2]:.3f}s); "
          f"pickled {len(C[key_of(bp, ds_name, kw)])/1024:.0f} KB; hit==direct {pickle.dumps(r2)==pickle.dumps(direct)}; "
          f"caller mutation leaked {'stop_gap_unbound' in r2}", flush=True)
