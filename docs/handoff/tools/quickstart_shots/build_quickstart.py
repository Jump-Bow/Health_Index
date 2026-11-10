"""組圖文手順：把原稿裡的圖佔位換成內嵌的 WebP（data URI），輸出成一個不連外的 HTML。只用 Python 標準庫。

用法（在 repo 根目錄或任何地方都可以；路徑預設都相對於這支腳本）：
    python build_quickstart.py                      # 原稿 quality_quickstart.src.html ＋ shots\ → docs/guides/quality_quickstart.html
    python build_quickstart.py --check              # 只檢查、不寫檔（結束碼 1＝有問題）
    python build_quickstart.py --list               # 列出原稿用到的每一張圖（檔名、KB、寬高）；只列、不寫檔
    python build_quickstart.py --shots 別的圖資料夾 --out 別的輸出檔 --max-mb 5

原稿的寫法：
- 圖：``<img {{img:09_w2_added.marked}} alt="…">``。``{{img:名稱}}`` 換成 ``src="data:image/webp;base64,…" width="W" height="H"``。
  名稱可以含編號（``09_w2_added.marked``），也可以不含（``w2_added.marked``：找 ``NN_w2_added.marked.webp``，編號會隨加拍的圖改變）。
- 其他 ``{{…}}`` 一律當成寫錯，停下。

組完會檢查（有一項不過就不寫檔、結束碼 1）：
- 每個佔位都找得到圖；圖是 WebP；
- 輸出檔小於 --max-mb（預設 5 MB；程式只送這一個檔，圖一定要內嵌）；
- 不引用任何外部資源（src、href、url() 只能是 data: 或頁內錨點 #…；程式只送這一個檔，相對連結也會壞）；
- 看得到的字裡沒有這台電腦的路徑或使用者名稱（樣式見 _PRIVATE；用跳脫字元寫，免得這支腳本自己被掃到）；
- 輸出是 UTF-8 無 BOM、換行 LF。
"""
from __future__ import annotations

import argparse
import base64
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SRC = HERE / "quality_quickstart.src.html"
DEFAULT_SHOTS = HERE / "shots"
DEFAULT_OUT = HERE.parents[2] / "guides" / "quality_quickstart.html"   # docs/handoff/tools/quickstart_shots → docs/guides

_PLACEHOLDER = re.compile(r"\{\{img:([A-Za-z0-9_.\-]+)\}\}")
_ANY_BRACES = re.compile(r"\{\{[^}]*\}\}")
# 這台電腦的路徑、使用者名稱、暫存資料夾（用跳脫字元與字元類寫，避免這支腳本本身出現那些字）
_PRIVATE = [re.compile(p, re.I) for p in (
    r"[a-z]:[\\/]+users[\\/]",
    r"app[d]ata",
    r"scratch[p]ad",
    r"cd1f6be[e]",
    "".join(map(chr, (0x5947, 0x7f8e))),
    "PIMS" + "".join(map(chr, (0x8cc7, 0x6599, 0x5206, 0x6790))),
    r"\ba[s]us\b",
)]
_EXTERNAL = re.compile(r"""(?:src|href|action|poster)\s*=\s*["']\s*(?!data:|#)([^"']*)["']""", re.I)
_CSS_URL = re.compile(r"url\(\s*['\"]?(?!data:)([^)'\"]+)", re.I)


def webp_size(data: bytes) -> tuple[int, int]:
    """WebP 的寬高（VP8 ／ VP8L ／ VP8X 三種）。不是 WebP 時丟 ValueError。"""
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("不是 WebP")
    kind = data[12:16]
    if kind == b"VP8 ":
        w, h = struct.unpack("<HH", data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if kind == b"VP8L":
        b = data[21:25]
        w = 1 + (((b[1] & 0x3F) << 8) | b[0])
        h = 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        return w, h
    if kind == b"VP8X":
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return w, h
    raise ValueError(f"不認得的 WebP 區塊：{kind!r}")


def find_image(shots: Path, name: str) -> Path:
    exact = shots / f"{name}.webp"
    if exact.is_file():
        return exact
    hits = sorted(p for p in shots.glob(f"*_{name}.webp") if re.fullmatch(r"\d+_" + re.escape(name) + r"\.webp", p.name))
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise FileNotFoundError(f"找不到圖：{name}（在 {shots.name} 裡找 {name}.webp 或 NN_{name}.webp）")
    raise FileNotFoundError(f"圖的名稱對到好幾個檔：{name} → {[p.name for p in hits]}")


def visible_text(html: str) -> str:
    """去掉 data URI、script、style 與標籤之後的字（隱私檢查用）。"""
    s = re.sub(r"data:image/[a-z]+;base64,[A-Za-z0-9+/=]+", "", html)
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", s)


def build(src: Path, shots: Path, max_mb: float) -> tuple[str, list[dict], list[str]]:
    text = src.read_text(encoding="utf-8")
    problems: list[str] = []
    used: list[dict] = []
    cache: dict[str, str] = {}

    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name not in cache:
            try:
                path = find_image(shots, name)
                data = path.read_bytes()
                w, h = webp_size(data)
            except (OSError, ValueError) as e:
                problems.append(str(e))
                return m.group(0)
            cache[name] = f'src="data:image/webp;base64,{base64.b64encode(data).decode("ascii")}" width="{w}" height="{h}"'
            used.append({"name": name, "file": path.name, "kb": round(len(data) / 1024, 1), "width": w, "height": h})
        return cache[name]

    out = _PLACEHOLDER.sub(repl, text)
    for left in _ANY_BRACES.findall(out):
        problems.append(f"原稿有沒換掉的佔位：{left}")
    if "\r" in out:
        problems.append("原稿有 CR（請存成 LF）")
    if out.startswith("﻿"):
        problems.append("原稿開頭有 BOM")
    for m in _EXTERNAL.finditer(out):
        problems.append(f"引用了外部資源：{m.group(1)[:80]}")
    for m in _CSS_URL.finditer(out):
        problems.append(f"樣式引用了外部資源：{m.group(1)[:80]}")
    shown = visible_text(out)
    for pat in _PRIVATE:
        hit = pat.search(shown)
        if hit:
            problems.append(f"看得到的字裡有這台電腦的路徑或名稱：…{shown[max(0, hit.start() - 30):hit.end() + 30]}…")
    size = len(out.encode("utf-8"))
    if size >= max_mb * 1024 * 1024:
        problems.append(f"檔案 {size / 1024 / 1024:.2f} MB，超過上限 {max_mb} MB：少放幾張圖或降低圖的品質")
    return out, used, problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="組圖文手順（圖內嵌、不連外）")
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    ap.add_argument("--shots", type=Path, default=DEFAULT_SHOTS)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--max-mb", type=float, default=5.0)
    ap.add_argument("--check", action="store_true", help="只檢查、不寫檔")
    ap.add_argument("--list", action="store_true", help="列出用到的圖（不寫檔）")
    a = ap.parse_args(argv)
    out, used, problems = build(a.src, a.shots, a.max_mb)
    size = len(out.encode("utf-8"))
    if a.list or problems:
        for u in used:
            print(f"  {u['file']:<34} {u['kb']:>6} KB  {u['width']}×{u['height']}")
    print(f"圖 {len(used)} 張（原檔合計 {sum(u['kb'] for u in used):.0f} KB）；輸出 {size / 1024 / 1024:.2f} MB（{size:,} 位元組）")
    if problems:
        print("有問題，沒有寫檔：", file=sys.stderr)
        for p in problems:
            print("  - " + p, file=sys.stderr)
        return 1
    if not a.check and not a.list:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_bytes(out.encode("utf-8"))
        print(f"已寫入 {a.out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
