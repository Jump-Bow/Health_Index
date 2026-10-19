# -*- coding: utf-8 -*-
"""Real-data import attempt with the project's own backend (same functions the 資料管理 page calls).

Tries each original Excel file exactly as provided: DataWorkspace.upload -> read_upload(sheet, header_row) and records
the first message the user would get. Isolated workspace; never touches the project's data/ folder.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path

PROJECT = Path(os.environ.get("HI_PROJECT") or Path(__file__).resolve().parents[2] / "Health_Index-main" / "Health_Index-main")
sys.path[:0] = [str(PROJECT / "src"), str(PROJECT), str(Path(__file__).parent)]
from health_index.deploy.data_workspace import DataWorkspace, MAX_BYTES  # noqa: E402

from memlog import peak_mb  # noqa: E402

root = Path(sys.argv[1])
files = sys.argv[2:]
ws = DataWorkspace(root)
results = []
for f in files:
    p = Path(f)
    content = p.read_bytes()
    rec = dict(file=p.name, bytes=len(content), over_ui_limit=len(content) > MAX_BYTES)
    t0 = time.time()
    try:
        up = ws.upload(p.name, content)
        rec["upload"] = "ok"
        rec["sheets"] = up["sheets"]
        for header_row in (1, 2):
            t1 = time.time()
            try:
                frame = ws.read_upload(up["id"], sheet=up["sheets"][0], header_row=header_row)
                rec[f"read_header{header_row}"] = f"ok rows={len(frame)} cols={len(frame.columns)}"
            except Exception as exc:  # noqa: BLE001
                rec[f"read_header{header_row}"] = f"{type(exc).__name__}: {exc}"
            rec[f"read_header{header_row}_s"] = round(time.time() - t1, 1)
    except Exception as exc:  # noqa: BLE001
        rec["upload"] = f"{type(exc).__name__}: {exc}"
    rec["seconds"] = round(time.time() - t0, 1)
    rec["peak_mb"] = peak_mb()
    print(json.dumps(rec, ensure_ascii=False), flush=True)
    results.append(rec)
with open(root / "asis_results.json", "w", encoding="utf-8") as fo:
    json.dump(results, fo, ensure_ascii=False, indent=1)
