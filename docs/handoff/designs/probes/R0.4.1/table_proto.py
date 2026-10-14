"""建議狀態表的原型（只在暫存區）：檢查對比、灰階值、兩兩不同，並量產生 CSS 的時間。"""
import sys, time, itertools
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, sys.argv[1])
from contrast import cr, gray
TONES = {"alarm": ("#b42332", "#fcebed"), "warning": ("#946200", "#fff4da"), "ok": ("#23734d", "#eaf4ee"),
         "unknown": ("#4b5a6b", "#e9edf2"), "unverified": ("#c2410c", "#fff1e8")}
LINE = {"alarm": ("需要確認", "▲", "alarm"), "healthy": ("未觸發告警", "●", "ok"),
        "data_unavailable": ("無法判斷", "？", "unknown"), "stale": ("過期（自動監控未更新）", "■", "unknown"),
        "placeholder": ("待建模", "○", "warning"), "removed": ("已移除", "×", "unknown")}
CLASS_TONE = {**{k: v[2] for k, v in LINE.items()}, "unknown": "unknown", "pending": "warning", "warning": "warning"}
for t, (fg, bg) in TONES.items():
    print(f"{t:10s} 字對底 {cr(fg, bg):4.2f}  字對白 {cr(fg, '#ffffff'):4.2f}  灰階 字{gray(fg):3d} 底{gray(bg):3d}")
pairs = [(LINE[a][2], LINE[a][1]) for a in LINE]
assert len(set(pairs)) == len(pairs) and len({v[1] for v in LINE.values()}) == len(LINE)
print("主狀態 (色調, 圖示) 兩兩不同：OK；圖示兩兩不同：OK")
def css():
    root = ":root{" + "".join(f"--{n}:{TONES[t][0]};" for n, t in (("red", "alarm"), ("amber", "warning"), ("green", "ok"), ("gray", "unknown"), ("orange", "unverified"))) + "}"
    return root + "".join(f".pg-status.{c}{{background:{TONES[t][1]};color:{TONES[t][0]}}}" for c, t in CLASS_TONE.items())
t0 = time.perf_counter()
for _ in range(10000): s = css()
print(f"產生 CSS 一次約 {(time.perf_counter() - t0) / 10000 * 1e6:.1f} 微秒，長度 {len(s)} 字元")
print(s)
