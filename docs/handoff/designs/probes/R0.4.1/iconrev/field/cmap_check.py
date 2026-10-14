"""只讀字型檔的 cmap（format 4 / 12），列出候選圖示在各字型有沒有字形。不 import 專案。"""
import struct
import sys

FONTS = {
    "SegoeUISymbol": r"C:\Windows\Fonts\seguisym.ttf",
    "MSJhengHei": r"C:\Windows\Fonts\msjh.ttc",
    "SegoeUI": r"C:\Windows\Fonts\segoeui.ttf",
    "SegoeUIEmoji": r"C:\Windows\Fonts\seguiemj.ttf",
}


def tables(data, off):
    num = struct.unpack(">H", data[off + 4:off + 6])[0]
    t = {}
    for i in range(num):
        rec = data[off + 12 + 16 * i: off + 28 + 16 * i]
        tag = rec[:4].decode("latin1")
        _, o, ln = struct.unpack(">III", rec[4:])
        t[tag] = (o, ln)
    return t


def cmap_set(data, toff):
    o, _ = toff["cmap"]
    n = struct.unpack(">H", data[o + 2:o + 4])[0]
    cps = set()
    for i in range(n):
        pid, eid, sub = struct.unpack(">HHI", data[o + 4 + 8 * i: o + 12 + 8 * i])
        s = o + sub
        fmt = struct.unpack(">H", data[s:s + 2])[0]
        if fmt == 4:
            segx2 = struct.unpack(">H", data[s + 6:s + 8])[0]
            seg = segx2 // 2
            ends = struct.unpack(">%dH" % seg, data[s + 14:s + 14 + segx2])
            starts = struct.unpack(">%dH" % seg, data[s + 16 + segx2:s + 16 + 2 * segx2])
            deltas = struct.unpack(">%dh" % seg, data[s + 16 + 2 * segx2:s + 16 + 3 * segx2])
            roff_pos = s + 16 + 3 * segx2
            roffs = struct.unpack(">%dH" % seg, data[roff_pos:roff_pos + segx2])
            for k in range(seg):
                for c in range(starts[k], ends[k] + 1):
                    if c == 0xFFFF:
                        continue
                    if roffs[k] == 0:
                        g = (c + deltas[k]) & 0xFFFF
                    else:
                        p = roff_pos + 2 * k + roffs[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", data[p:p + 2])[0]
                        if g:
                            g = (g + deltas[k]) & 0xFFFF
                    if g:
                        cps.add(c)
        elif fmt == 12:
            ng = struct.unpack(">I", data[s + 12:s + 16])[0]
            for k in range(ng):
                a, b, g0 = struct.unpack(">III", data[s + 16 + 12 * k: s + 28 + 12 * k])
                for c in range(a, b + 1):
                    if g0 + (c - a):
                        cps.add(c)
    return cps


def font_cps(path):
    data = open(path, "rb").read()
    if data[:4] == b"ttcf":
        off = struct.unpack(">I", data[12:16])[0]  # 第 0 個字型（微軟正黑體 Regular）
    else:
        off = 0
    return cmap_set(data, tables(data, off))


CANDS = "▲●？■□－◇×↹※≠⇆⇄↔⇋⇌↻⟲◎☆★＊⊖⊕⊗⊙⇒⇨☞→↗∅⊘⬚▣◈◉▽▼△○◆＝≒"
if __name__ == "__main__":
    sets = {k: font_cps(v) for k, v in FONTS.items()}
    print("char  U+     " + "  ".join(f"{k:>13}" for k in sets))
    for ch in CANDS:
        print(f"{ch}    {ord(ch):04X}   " + "  ".join(f"{('有' if ord(ch) in s else '無'):>12}" for s in sets.values()))
