"""Ink pixels per icon cell in strip_dpr*.png (contrast >= 1.5 vs cell background corner). python -I ink.py strip_dpr1.png 1"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pngtool as pt
items = ["※", "×", "☆", "＠", "»", "〉", "○", "●", "□", "↹", "？", "■", "－", "◇", "▲"]
w, h, rows = pt.read_png(sys.argv[1]); s = float(sys.argv[2])
def Y(r, g, b): return 0.2126 * pt.lin(r) + 0.7152 * pt.lin(g) + 0.0722 * pt.lin(b)
def px(x, y): r = rows[y]; return r[3 * x], r[3 * x + 1], r[3 * x + 2]
out = []
for k, ch in enumerate(items):
    x0, y0 = int((4 + k * 32) * s), int(4 * s); x1, y1 = int((4 + k * 32 + 28) * s), int((4 + 22) * s)
    bg = Y(*px(x0 + 2, y0 + 2)) if ch != "×" else 1.0
    n = 0; best = 1.0
    for y in range(y0 + 1, y1 - 1):
        for x in range(x0 + 1, x1 - 1):
            c = (bg + 0.05) / (Y(*px(x, y)) + 0.05)
            best = max(best, c)
            n += c >= 1.5
    out.append(f"{ch} ink={n} maxcontrast={best:.2f}")
print(sys.argv[1]); print("\n".join(out))
