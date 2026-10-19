"""Compare two converted wide CSV sets on common timestamps and tags (pure Python)."""
import csv
import glob
import math
import sys


def load(pattern):
    data, tags = {}, None
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8-sig") as f:
            r = csv.reader(f)
            head = next(r)
            tags = head[1:]
            for row in r:
                data[row[0]] = {t: (float(x) if x else math.nan) for t, x in zip(tags, row[1:])}
    return data, tags


a, ta = load(sys.argv[1])
b, tb = load(sys.argv[2])
common_t = sorted(set(a) & set(b))
common_tags = [t for t in ta if t in tb]
print(f"common timestamps {len(common_t)} ({common_t[0]} .. {common_t[-1]}), common tags {len(common_tags)}")
for tag in common_tags:
    diffs, scale = [], []
    for t in common_t:
        x, y = a[t][tag], b[t][tag]
        if x == x and y == y:
            diffs.append(abs(x - y))
            scale.append(abs(x))
    if not diffs:
        print(f"{tag:<16} no overlap")
        continue
    diffs.sort()
    med, p95, mx = diffs[len(diffs) // 2], diffs[int(0.95 * len(diffs))], diffs[-1]
    rng = (max(scale) - min(scale)) or 1.0
    print(f"{tag:<16} n={len(diffs):>5} median|d|={med:<10.4g} p95={p95:<10.4g} max={mx:<10.4g} typical|x|={sorted(scale)[len(scale)//2]:.4g}")
