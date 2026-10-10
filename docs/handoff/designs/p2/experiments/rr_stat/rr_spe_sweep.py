"""紅隊：相對中位數規則倍數 c ∈ {10,20,30} 的掃描（關鍵情境；種子 92000+，每情境 60）。輸出 rr_spe_sweep.json。"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import functools
import rr_spe as R
out = {}
cases = [("clean_gauss_n20", 20, "gauss", []), ("clean_t3_n20", 20, "t3", []), ("clean_t2.5_n20", 20, "t2.5", []),
         ("clean_gauss_n10", 10, "gauss", []), ("clean_t2.5_n10", 10, "t2.5", []),
         ("out1_5sd", 20, "gauss", [(3, 0, 5)]), ("out2_40sd_difffeat", 20, "gauss", [(3, 0, 40), (8, 5, 40)]),
         ("out2_40_25sd", 20, "gauss", [(3, 0, 40), (8, 5, 25)])]
for c in (20, 30):
    R.rule_median = functools.partial(R.rule_median.__wrapped__ if hasattr(R.rule_median, "__wrapped__") else R.rule_median, ratio=c) if False else (lambda h, _c=c, _f=R.rule_median: _f(h, ratio=_c))
    for nm, n, tail, outs in cases:
        r = R.scenario(nm, n, tail, outs)
        out[f"c{c}_{nm}"] = {k: r[k] for k in ("seeds_clean_batch_excluded", "seeds_outlier_not_excluded", "normal_flag", "normal_n", "covert_hit", "covert_n")}
        print(c, nm, json.dumps(out[f"c{c}_{nm}"]), flush=True)
    R.rule_median = R.rule_median.__defaults__[1] if False else R.rule_median
json.dump(out, open(os.path.join(HERE, "rr_spe_sweep.json"), "w"), indent=1)
