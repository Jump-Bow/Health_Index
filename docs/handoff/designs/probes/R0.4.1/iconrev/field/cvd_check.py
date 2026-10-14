"""色調在灰階與色弱（Machado 2009，嚴重度 1.0 近似）下的差距。只用標準庫；不 import 專案。
ΔE 用 CIE76（Lab 歐氏距離），只當相對參考；約 <10 視為「一眼難分」、<5 幾乎一樣（經驗值，非文獻）。"""
import itertools

TONES = {  # GAP-R0.4.1 §3.2
    "alarm": ("#b42332", "#fcebed"),
    "warning": ("#946200", "#fff4da"),
    "ok": ("#23734d", "#eaf4ee"),
    "unknown": ("#4b5a6b", "#e9edf2"),
}
M = {
    "normal": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    "protan": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
}


def lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def rgb(h):
    return [lin(int(h[i:i + 2], 16)) for i in (1, 3, 5)]


def sim(h, m):
    v = rgb(h)
    return [max(0.0, min(1.0, sum(m[r][k] * v[k] for k in range(3)))) for r in range(3)]


def lab(v):
    r, g, b = v
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return (116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z)))


def de(a, b):
    return sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))) ** 0.5


def gray(v):
    y = 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    s = 12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055
    return round(s * 255)


for mode, m in M.items():
    print(f"== {mode}")
    for a, b in itertools.combinations(TONES, 2):
        fa, ba = (sim(x, m) for x in TONES[a])
        fb, bb = (sim(x, m) for x in TONES[b])
        print(f"  {a:8s} vs {b:8s}  字色 ΔE={de(fa, fb):5.1f}  框底 ΔE={de(ba, bb):5.1f}  字灰階 {gray(fa)}/{gray(fb)}")
