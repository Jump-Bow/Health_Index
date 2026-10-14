"""Read-only cmap + cp950 check for revision candidates (no project import). python -I cmap_rev.py"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cmapmod as cm
FONTS = {"Segoe UI": r"C:\Windows\Fonts\segoeui.ttf", "Segoe UI Symbol": r"C:\Windows\Fonts\seguisym.ttf",
         "JhengHei": r"C:\Windows\Fonts\msjh.ttc", "JhengHei Bold": r"C:\Windows\Fonts\msjhbd.ttc",
         "MingLiU": r"C:\Windows\Fonts\mingliu.ttc"}
CHARS = "↹※☆＠»☞⇒〉⌂⇨↪➔⊳▷☛⇢≫◎⊙⊕⊞♁⚑⚐✎†‡¶§¤◊⬡⌘ⓘ∞≈⇆⇄↔○●□■▲◇×？－"
sets = {}
for label, path in FONTS.items():
    data = open(path, "rb").read()
    off = cm.font_offsets(data)[0]
    sets[label] = cm.cmap_set(data, cm.tables(data, off))
rows = []
for ch in CHARS:
    try:
        ch.encode("cp950"); big5 = "Y"
    except UnicodeEncodeError:
        big5 = "."
    rows.append((ch, f"U+{ord(ch):04X}", big5, *["Y" if ord(ch) in s else "." for s in sets.values()]))
print("ch  code    cp950 " + " ".join(f"{k[:9]:>9}" for k in sets))
for r in rows:
    print(f"{r[0]}  {r[1]:7} {r[2]:>5} " + " ".join(f"{v:>9}" for v in r[3:]))
