"""資料流第二、三個檔：換線做 B → 換回 A（先 90 分鐘，觀察中）→ 第三個檔 A 帶隱性偏移（換線回來殘留）。"""
import sys
import numpy as np
import pandas as pd
sys.path.insert(0, sys.argv[2])
import gen_data as g  # noqa: E402

OUT = sys.argv[1]
state = np.zeros(2)
T = pd.Timestamp("2026-09-12 19:00:00")
parts = []
for minutes, prod, mode, dr in ((360, "B", "steady", None), (60, "B", "transition", None), (90, "A", "steady", None)):
    df, y, state = g.block(T, minutes, prod, mode, state, drift=dr)
    parts.append(g.lab(df, y))
    T = T + pd.Timedelta(minutes=minutes)
pd.concat(parts, ignore_index=True).to_csv(f"{OUT}/L1_2026-10b.csv", index=False, encoding="utf-8-sig")
print("b end", T)
df, y, state = g.block(T, 600, "A", "steady", state, drift="corr")
g.lab(df, y).to_csv(f"{OUT}/L1_2026-10c.csv", index=False, encoding="utf-8-sig")
print("c end", T + pd.Timedelta(minutes=600))
