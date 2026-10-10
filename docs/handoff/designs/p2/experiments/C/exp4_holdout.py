"""P2-7 實驗 4：用「建模、驗收都沒用過的正常資料」（設計提議的 n_holdout）量誤報，看樣本數能到多少、上限多少。

模擬設計中 adapter 的 n_holdout（附加在最後、不改既有列）：
- tep_tp：m1d00 保時序平穩區中，drift 段之後再隔 _TP_GAP 的連續列（建模、clean、drift 都沒碰過）。
- tep（iid）：m1d00 平穩 pool 中沒有被任何 campaign 抽到的列，再 iid 抽 n 列。
- synthetic：同 seed 的 RNG 在 5 個 campaign 之後再抽一段 A（與 generate 相同公式；既有列逐位元不變）。
模型＝產品驗收路徑（acceptance_from_dataset, policy 預設）實際建出的 bundle。評分用驗收同一個 _score_group／_group_stats。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"]

import numpy as np  # noqa: E402

from health_index.adapters import synthetic as syn  # noqa: E402
from health_index.adapters import tep  # noqa: E402
from health_index.deploy import policy  # noqa: E402
from health_index.deploy.acceptance import _group_stats, _score_group, acceptance_from_dataset  # noqa: E402
from health_index.deploy.activation import fpr_upper95  # noqa: E402

out = {}


def score(bundle, X, W):
    runs, spans, total, capped, _ = _score_group(bundle, X, np.arange(len(X)), W, None, cap=None)
    from health_index.deploy.runner import resolve_persistence_k
    st = _group_stats(runs, resolve_persistence_k(bundle))
    return st


for name, kw in (("tep_tp", {"seed": 0, "drift_strength": 0.7}), ("tep", {"seed": 0, "drift_strength": 1.0}),
                 ("synthetic", {"seed": 5, "drift_strength": 1.2})):
    rep, bundle = acceptance_from_dataset(name, policy=policy.snapshot(None), return_bundle=True, **kw)
    W = rep.window
    if name == "tep_tp":
        pool = tep._load_mat("m1d00", tep.DEFAULT_DIR)[tep._TP_REGION][:, tep.XMEAS_COLS]
        used_end = tep._TP_GOLDEN_LEN + tep._TP_GAP + 300 + tep._TP_GAP + 300  # golden, clean, drift（n_per_campaign=300）
        Xh = pool[used_end + tep._TP_GAP:]
    elif name == "tep":
        # 重演 generate 的 iid 抽樣，找出 m1d00 pool 被抽過的列
        rng = np.random.default_rng(kw["seed"])
        pools = {f: tep._load_mat(f, tep.DEFAULT_DIR)[tep._STATIONARY] for f in {p[0] for p in tep._PLAN}}
        used = set()
        for fname, _g, tag in tep._PLAN:
            npc = 300 * 2 if tag == "golden" else 300
            idx = rng.choice(len(pools[fname]), size=npc, replace=True)
            if fname == "m1d00":
                used.update(idx.tolist())
        unused = np.array(sorted(set(range(len(pools["m1d00"]))) - used))
        rng2 = np.random.default_rng(10_000 + kw["seed"])
        Xh = pools["m1d00"][unused[rng2.choice(len(unused), size=3600, replace=True)]][:, tep.XMEAS_COLS]
        out.setdefault("notes", {})["tep_unused_pool_rows"] = int(len(unused))
    else:
        # 重演 synthetic.generate（seed=5, p=10, r=3, n=300, drift 1.2）後再抽一段 A
        p, r, n, noise = 10, 3, 300, 0.3
        rng = np.random.default_rng(kw["seed"])
        Wl = rng.standard_normal((p, r)); norms = np.linalg.norm(Wl, axis=1); beta = rng.standard_normal(r)
        _ = syn._renorm_rows(Wl + kw["drift_strength"] * rng.standard_normal((p, r)), norms)
        for _i in range(5):
            z = rng.standard_normal((n, r)); rng.standard_normal((n, p)); rng.standard_normal(n)
        ds, _gt = syn.generate(seed=kw["seed"], drift_strength=kw["drift_strength"])
        nh = 3600
        z = rng.standard_normal((nh, r))
        Xh = z @ Wl.T + noise * rng.standard_normal((nh, p))
        # 自我檢查：重演的 RNG 與 generate 前 5 段一致（第一段 golden 重算比對）
        rng_chk = np.random.default_rng(kw["seed"]); W2 = rng_chk.standard_normal((p, r)); rng_chk.standard_normal(r)
        rng_chk.standard_normal((p, r)); z0 = rng_chk.standard_normal((n, r))
        x0 = z0 @ W2.T + noise * rng_chk.standard_normal((n, p))
        out.setdefault("notes", {})["synthetic_replay_matches_golden"] = bool(
            np.allclose(x0, ds.frame[list(ds.x_columns)].to_numpy()[:n]))
    st = score(bundle, np.asarray(Xh, float), W)
    out[name] = {"holdout_rows": int(len(Xh)), **st,
                 "persistent_upper95": fpr_upper95(st["persistent"], st["eligible"]),
                 "single_upper95": fpr_upper95(st["single"], st["scored"])}
    print(name, out[name], flush=True)

with open(os.path.join(HERE, "exp4_result.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(out.get("notes"))
