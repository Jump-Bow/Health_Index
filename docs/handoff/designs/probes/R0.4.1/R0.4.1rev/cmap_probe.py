"""字型 cmap 探針：只讀字型檔，查指定字元是否有字形（不渲染）。支援 TTF 與 TTC（取第一個字型），cmap format 4／12。"""
import struct, sys
sys.stdout.reconfigure(encoding="utf-8")


def table_dir(data, off):
    num = struct.unpack(">H", data[off + 4:off + 6])[0]
    tabs = {}
    for i in range(num):
        rec = data[off + 12 + 16 * i: off + 28 + 16 * i]
        tag, _cs, toff, tlen = struct.unpack(">4sIII", rec)
        tabs[tag.decode("latin1")] = (toff, tlen)
    return tabs


def codepoints(path):
    data = open(path, "rb").read()
    off = 0
    if data[:4] == b"ttcf":
        off = struct.unpack(">I", data[12:16])[0]
    tabs = table_dir(data, off)
    coff = tabs["cmap"][0]
    n = struct.unpack(">H", data[coff + 2:coff + 4])[0]
    cps = set()
    for i in range(n):
        pid, eid, sub = struct.unpack(">HHI", data[coff + 4 + 8 * i: coff + 12 + 8 * i])
        so = coff + sub
        fmt = struct.unpack(">H", data[so:so + 2])[0]
        if fmt == 4:
            segx2 = struct.unpack(">H", data[so + 6:so + 8])[0]
            seg = segx2 // 2
            ends = struct.unpack(f">{seg}H", data[so + 14: so + 14 + segx2])
            starts = struct.unpack(f">{seg}H", data[so + 16 + segx2: so + 16 + 2 * segx2])
            deltas = struct.unpack(f">{seg}h", data[so + 16 + 2 * segx2: so + 16 + 3 * segx2])
            roff_pos = so + 16 + 3 * segx2
            roffs = struct.unpack(f">{seg}H", data[roff_pos: roff_pos + segx2])
            for k in range(seg):
                for c in range(starts[k], ends[k] + 1):
                    if c == 0xFFFF:
                        continue
                    if roffs[k] == 0:
                        g = (c + deltas[k]) & 0xFFFF
                    else:
                        p = roff_pos + 2 * k + roffs[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", data[p:p + 2])[0]
                        g = (g + deltas[k]) & 0xFFFF if g else 0
                    if g:
                        cps.add(c)
        elif fmt == 12:
            ng = struct.unpack(">I", data[so + 12:so + 16])[0]
            for k in range(ng):
                s, e, _g = struct.unpack(">III", data[so + 16 + 12 * k: so + 28 + 12 * k])
                cps.update(range(s, e + 1))
    return cps


GLYPHS = "▲●？■□－◇✕○×⊘—◆△"
for path in sys.argv[1:]:
    cps = codepoints(path)
    print(path.split("\\")[-1].split("/")[-1], " ".join(f"{g}{'有' if ord(g) in cps else '無'}" for g in GLYPHS))
