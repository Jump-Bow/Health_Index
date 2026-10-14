"""紅隊探針（唯讀）：示範線預設「自動建議（穩定優先）」選到的訓練列產品，與資料最後一列產品是否一致。"""
import os
import sys
import time
import json
from pathlib import Path

SP = Path(os.environ["RT_SP"])
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert os.environ[k].replace("\\", "/").lower().startswith(str(SP).replace("\\", "/").lower()), (k, os.environ[k])
assert Path.cwd().resolve() == (SP / "repo").resolve(), Path.cwd()

import numpy as np
import health_index
assert str(SP).replace("\\", "/").lower() in health_index.__file__.replace("\\", "/").lower(), health_index.__file__

from health_index.adapters import registry
from health_index.adapters.dataframe import _resolve_golden
from health_index.config import DEFAULT
from health_index.interface import GRADE_LABEL
from health_index.deploy import demo

out = {}
for name in ("tep", "tep_tp"):
    t0 = time.perf_counter()
    ds, gt = registry.build(name)
    fr = ds.frame
    g = fr[GRADE_LABEL].astype(str)
    x = fr[list(gt.x_columns)].to_numpy(dtype=float)
    info = {"rows": len(fr), "last_product": g.iloc[-1]}
    gm = np.asarray(gt.golden_mask, dtype=bool)
    info["gt_golden_products"] = sorted(g[gm].unique().tolist())
    for spec in ("auto", "auto_long"):
        try:
            arg = demo.golden_arg_from_spec(name, spec, window=60)
            m = np.asarray(_resolve_golden(arg, len(fr), x_arr=x, config=DEFAULT), dtype=bool)
            info[f"{spec}_products"] = sorted(g[m].unique().tolist())
            info[f"{spec}_n"] = int(m.sum())
        except Exception as exc:  # noqa: BLE001
            info[f"{spec}_error"] = f"{type(exc).__name__}: {exc}"
    # 最後一列所在連續同產品段的長度
    seq = g.ne(g.shift()).cumsum()
    info["last_run_len"] = int((seq == seq.iloc[-1]).sum())
    info["elapsed_s"] = round(time.perf_counter() - t0, 1)
    out[name] = info
print(json.dumps(out, ensure_ascii=False, indent=1))
