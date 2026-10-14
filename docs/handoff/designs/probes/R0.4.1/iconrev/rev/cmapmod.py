"""Read-only cmap check (pure struct parser; no project import)."""
import struct, sys, os, json

FONTS = {
    "Segoe UI": r"C:\Windows\Fonts\segoeui.ttf",
    "Segoe UI Bold": r"C:\Windows\Fonts\segoeuib.ttf",
    "Segoe UI Symbol": r"C:\Windows\Fonts\seguisym.ttf",
    "Segoe UI Emoji": r"C:\Windows\Fonts\seguiemj.ttf",
    "MS JhengHei (msjh.ttc)": r"C:\Windows\Fonts\msjh.ttc",
    "MS JhengHei Bold (msjhbd.ttc)": r"C:\Windows\Fonts\msjhbd.ttc",
    "MingLiU (mingliu.ttc)": r"C:\Windows\Fonts\mingliu.ttc",
    "MS YaHei (msyh.ttc)": r"C:\Windows\Fonts\msyh.ttc",
    "SimSun (simsun.ttc)": r"C:\Windows\Fonts\simsun.ttc",
    "Arial": r"C:\Windows\Fonts\arial.ttf",
}



def font_offsets(data):
    if data[:4] == b"ttcf":
        n = struct.unpack(">I", data[8:12])[0]
        return list(struct.unpack(">%dI" % n, data[12:12 + 4 * n]))
    return [0]


def tables(data, off):
    num = struct.unpack(">H", data[off + 4:off + 6])[0]
    out = {}
    for i in range(num):
        rec = data[off + 12 + 16 * i: off + 28 + 16 * i]
        tag, _, toff, tlen = struct.unpack(">4sIII", rec)
        out[tag.decode("latin1")] = (toff, tlen)
    return out


def family_name(data, tb):
    if "name" not in tb:
        return "?"
    off, _ = tb["name"]
    fmt, count, so = struct.unpack(">HHH", data[off:off + 6])
    best = None
    for i in range(count):
        pid, eid, lid, nid, ln, lo = struct.unpack(">HHHHHH", data[off + 6 + 12 * i: off + 18 + 12 * i])
        if nid in (1, 4) and pid == 3:
            s = data[off + so + lo: off + so + lo + ln].decode("utf-16-be", "replace")
            if lid == 0x409:
                return s
            best = best or s
    return best or "?"


def cmap_set(data, tb):
    off, _ = tb["cmap"]
    _, n = struct.unpack(">HH", data[off:off + 4])
    cps = set()
    for i in range(n):
        pid, eid, so = struct.unpack(">HHI", data[off + 4 + 8 * i: off + 12 + 8 * i])
        st = off + so
        fmt = struct.unpack(">H", data[st:st + 2])[0]
        if fmt == 4 and (pid, eid) in ((3, 1), (0, 3), (0, 4)):
            segx2 = struct.unpack(">H", data[st + 6:st + 8])[0]
            seg = segx2 // 2
            ends = struct.unpack(">%dH" % seg, data[st + 14: st + 14 + segx2])
            starts = struct.unpack(">%dH" % seg, data[st + 16 + segx2: st + 16 + 2 * segx2])
            deltas = struct.unpack(">%dh" % seg, data[st + 16 + 2 * segx2: st + 16 + 3 * segx2])
            ro_pos = st + 16 + 3 * segx2
            ros = struct.unpack(">%dH" % seg, data[ro_pos: ro_pos + segx2])
            for k in range(seg):
                for c in range(starts[k], ends[k] + 1):
                    if c == 0xFFFF:
                        continue
                    if ros[k] == 0:
                        g = (c + deltas[k]) & 0xFFFF
                    else:
                        gp = ro_pos + 2 * k + ros[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", data[gp:gp + 2])[0]
                        if g:
                            g = (g + deltas[k]) & 0xFFFF
                    if g:
                        cps.add(c)
        elif fmt == 12 and (pid, eid) in ((3, 10), (0, 4), (0, 6)):
            ng = struct.unpack(">I", data[st + 12:st + 16])[0]
            for j in range(ng):
                s, e, g0 = struct.unpack(">III", data[st + 16 + 12 * j: st + 28 + 12 * j])
                for c in range(s, e + 1):
                    if g0 + (c - s):
                        cps.add(c)
    return cps

