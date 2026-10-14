"""Pure-python PNG decode/crop/zoom/grayscale/encode (no PIL). Usage:
python -I pngtool.py in.png out.png [--crop x0 y0 x1 y1] [--zoom k] [--gray]
--gray: WCAG 2.x relative luminance -> sRGB gray of equal luminance (same as design's contrast.py definition).
"""
import struct, sys, zlib


def read_png(path):
    data = open(path, "rb").read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, w = 8, b"", None
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, _, _, il = struct.unpack(">IIBBBBB", body)
            assert bd == 8 and il == 0 and ct in (2, 6), (bd, ct, il)
            ch = 3 if ct == 2 else 4
        elif typ == b"IDAT":
            idat += body
    raw = zlib.decompress(idat)
    stride = w * ch
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        f = raw[i]; i += 1
        line = bytearray(raw[i:i + stride]); i += stride
        if f == 1:
            for x in range(ch, stride): line[x] = (line[x] + line[x - ch]) & 255
        elif f == 2:
            for x in range(stride): line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride): line[x] = (line[x] + ((line[x - ch] if x >= ch else 0) + prev[x]) // 2) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - ch] if x >= ch else 0; b = prev[x]; c = prev[x - ch] if x >= ch else 0
                p = a + b - c; pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line[k] for x in range(w) for k in (x * ch, x * ch + 1, x * ch + 2)))
        prev = line
    return w, h, rows  # RGB rows


def write_png(path, w, h, rows):
    raw = b"".join(b"\x00" + r for r in rows)
    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xFFFFFFFF)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def unlin(y):
    v = 12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055
    return max(0, min(255, round(v * 255)))


GRAY = {}


def gray(r, g, b):
    k = (r, g, b)
    if k not in GRAY:
        GRAY[k] = unlin(0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b))
    return GRAY[k]


def main(a):
    src, dst = a[0], a[1]
    w, h, rows = read_png(src)
    if "--crop" in a:
        i = a.index("--crop"); x0, y0, x1, y1 = map(int, a[i + 1:i + 5])
        rows = [r[x0 * 3:x1 * 3] for r in rows[y0:y1]]; w, h = x1 - x0, y1 - y0
    if "--gray" in a:
        out = []
        for r in rows:
            out.append(bytes(v for x in range(w) for v in [gray(r[3 * x], r[3 * x + 1], r[3 * x + 2])] * 3))
        rows = out
    if "--zoom" in a:
        k = int(a[a.index("--zoom") + 1])
        rows = [bytes(v for x in range(w) for _ in range(k) for v in r[3 * x:3 * x + 3]) for r in rows for _ in range(k)]
        w, h = w * k, h * k
    write_png(dst, w, h, rows)
    print(dst, w, h)


if __name__ == "__main__":
    main(sys.argv[1:])
