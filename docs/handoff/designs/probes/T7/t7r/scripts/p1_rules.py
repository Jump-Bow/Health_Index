"""T7 修訂探針：既有 test_segment_view 的合成資料在新規則下夠不夠；穩態偵測法、小波法筆數×參數數的時間。
只讀、不寫任何 repo 檔；HEALTH_INDEX_* 指到自己的目錄並 assert。不 import tests/。"""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
sys.path.insert(0, os.path.join(HERE, "src"))
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(HERE)
assert os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(HERE)

import numpy as np  # noqa: E402

import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(HERE), health_index.__file__
from health_index.adapters import registry  # noqa: E402
from health_index.config import DEFAULT  # noqa: E402
from health_index.preprocess.features import detect_steady_segments, segment_drift_view  # noqa: E402


def qmin(p):
    return DEFAULT.seg_trim_head + DEFAULT.seg_trim_tail + max(DEFAULT.seg_min_len, int(np.ceil(DEFAULT.seg_min_obs_factor * p)))


print("health_index from", health_index.__file__)
print("qmin p=3,10,20,22:", qmin(3), qmin(10), qmin(20), qmin(22))

for npc in (300, 1000):
    ds, gt = registry.build("synthetic", seed=5, drift_strength=1.2, n_per_campaign=npc)
    g = int(np.asarray(gt.golden_mask).sum()); d = int(np.asarray(gt.drift_mask).sum()); p = len(gt.x_columns)
    cap = g // 10
    print(f"synthetic npc={npc}: golden={g} drift={d} p={p} cap={cap} qmin={qmin(p)} ok={cap >= qmin(p)}")
    X = ds.frame[list(gt.x_columns)].to_numpy(dtype=float)
    gm = np.asarray(gt.golden_mask); di = np.flatnonzero(np.asarray(gt.drift_mask))
    qs = int(di.min()); q = X[qs:qs + min(d, cap)]
    for meth, cols in (("trim", list(range(p))), ("ssd", [0, 3, 7])):
        segs = detect_steady_segments(q[:, cols], method=meth)
        v = segment_drift_view(X[gm][:, cols], q[:, cols], segs, [gt.x_columns[c] for c in cols], stats=list(DEFAULT.seg_statistics))
        nz = sum(1 for c in v["cells"] if not np.isnan(c["z"]))
        print(f"   {meth} cols={len(cols)} q={len(q)} segs={segs} cells={len(v['cells'])} non-nan z={nz}")

# 無 drift 那條：400 列 3 參數 golden (0,200) → 新規則；改成 2000 列 golden (0,1000)
for n, gend in ((400, 200), (2000, 1000)):
    rng = np.random.default_rng(0)
    X = rng.normal(0, 1, (n, 3))
    cap = gend // 10
    q = X[n // 2: n // 2 + min(n - n // 2, cap)]
    segs = detect_steady_segments(q, method="trim")
    print(f"nodrift n={n} golden={gend} cap={cap} qmin={qmin(3)} ok={cap >= qmin(3)} segs={segs}")

# 穩態偵測法、小波法：筆數×參數數的時間（每點最多跑一次；超過 60 秒的不跑更大的）
rng = np.random.default_rng(1)
for meth in ("ssd", "wavelet"):
    for p in (22, 44):
        for n in (500, 1000, 1500):
            X = rng.normal(0, 1, (n, p)).cumsum(axis=0) * 0.01 + rng.normal(0, 1, (n, p))
            t = time.perf_counter()
            segs = detect_steady_segments(X, method=meth)
            dt = time.perf_counter() - t
            print(f"{meth} n={n} p={p}: {dt:.2f}s segs={len(segs)}", flush=True)
            if dt > 30:
                break
