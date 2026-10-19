"""Pure-Python profile of the converted organized wide table: shutdowns, NaN structure, clean runs, flat runs."""
import csv
import glob
import math
import sys
from collections import defaultdict

paths = sorted(glob.glob(sys.argv[1]))
times, rows = [], []
tags = None
for p in paths:
    with open(p, encoding="utf-8-sig") as f:
        r = csv.reader(f)
        head = next(r)
        tags = head[1:]
        for row in r:
            times.append(row[0])
            rows.append([float(x) if x else math.nan for x in row[1:]])
n, m = len(rows), len(tags)
print(f"rows={n} tags={m} {times[0]} .. {times[-1]}")
out = open(sys.argv[2], "w", encoding="utf-8-sig")

# 1) NaN per tag and rows with any NaN
nan_tag = [sum(1 for r in rows if r[j] != r[j]) for j in range(m)]
any_nan = [any(x != x for x in r) for r in rows]
all_nan = [all(x != x for x in r) for r in rows]
out.write(f"rows={n}, rows with any NaN={sum(any_nan)}, rows all NaN={sum(all_nan)}\n")
for j in sorted(range(m), key=lambda j: -nan_tag[j]):
    out.write(f"NaN {tags[j]:<16} {nan_tag[j]:>6} ({nan_tag[j] / n:.1%})\n")


def runs(mask):
    res, s = [], None
    for i, b in enumerate(mask + [False]):
        if b and s is None:
            s = i
        elif not b and s is not None:
            res.append((s, i))
            s = None
    return res


# 2) clean runs (no NaN in any tag)
clean = runs([not x for x in any_nan])
clean.sort(key=lambda se: se[1] - se[0], reverse=True)
out.write("\nLongest clean runs (all 60 tags valid):\n")
for s, e in clean[:10]:
    out.write(f"  {times[s]} .. {times[e - 1]}  {e - s} rows ({(e - s) / 144:.1f} d)\n")

# 3) clean runs excluding the worst tags
worst = {tags[j] for j in range(m) if nan_tag[j] > 0.02 * n}
keep = [j for j in range(m) if tags[j] not in worst]
any_nan2 = [any(r[j] != r[j] for j in keep) for r in rows]
clean2 = runs([not x for x in any_nan2])
clean2.sort(key=lambda se: se[1] - se[0], reverse=True)
out.write(f"\nExcluding tags with >2% NaN {sorted(worst)} -> {len(keep)} tags; longest clean runs:\n")
for s, e in clean2[:10]:
    out.write(f"  {times[s]} .. {times[e - 1]}  {e - s} rows ({(e - s) / 144:.1f} d)\n")

# 4) Feed-based shutdown detection (daily means of main feeds); argv[3] = comma list of indicator tags (first = main feed)
wanted = sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else []
feeds = [t for t in wanted if t in tags]
idx = {t: tags.index(t) for t in feeds}
daily = defaultdict(lambda: defaultdict(list))
for t, r in zip(times, rows):
    d = t[:10]
    for f in feeds:
        x = r[idx[f]]
        if x == x:
            daily[d][f].append(x)
out.write("\nDaily mean of main feeds/speeds (flag days where any < 30% of its median):\n")
med = {}
for f in feeds:
    vals = sorted(sum(v[f]) / len(v[f]) for v in daily.values() if v[f])
    med[f] = vals[len(vals) // 2]
out.write("  medians: " + ", ".join(f"{f}={med[f]:.4g}" for f in feeds) + "\n")
for d in sorted(daily):
    means = {f: (sum(daily[d][f]) / len(daily[d][f]) if daily[d][f] else math.nan) for f in feeds}
    mins = {f: (min(daily[d][f]) if daily[d][f] else math.nan) for f in feeds}
    low = [f for f in feeds if mins[f] == mins[f] and mins[f] < 0.3 * med[f]]
    if low:
        out.write(f"  {d} " + " ".join(f"{f}:{means[f]:.4g}/min{mins[f]:.4g}" for f in feeds) + f"  LOW:{low}\n")

# 5) low-feed episodes at 10-min resolution for the main feed (first indicator tag)
f = feeds[0] if feeds else None
if f in idx:
    j = idx[f]
    low = [(r[j] == r[j] and r[j] < 0.3 * med[f]) for r in rows]
    eps = runs(low)
    out.write(f"\n{f} < 30% of median episodes (>= 1 h):\n")
    for s, e in eps:
        if e - s >= 6:
            out.write(f"  {times[s]} .. {times[e - 1]}  {(e - s) / 6:.1f} h\n")

# 6) flat runs per tag (identical consecutive values), longest
out.write("\nLongest flat run per tag (identical consecutive 10-min values):\n")
for j in range(m):
    best, cur, start, bstart = 0, 0, 0, 0
    prev = None
    for i, r in enumerate(rows):
        x = r[j]
        if x == x and x == prev:
            cur += 1
        else:
            cur, start = 1, i
        if cur > best:
            best, bstart = cur, start
        prev = x
    if best >= 12:
        out.write(f"  {tags[j]:<16} {best:>6} rows ({best / 6:.1f} h) from {times[bstart]} value={rows[bstart][j]}\n")
out.close()
print("done")
