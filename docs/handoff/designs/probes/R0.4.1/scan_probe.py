"""R0.4.1 靜態檢查原型（只讀複本的原始碼，不 import 專案）：量 HEAD 上要搬的處數與掃描耗時。"""
import sys; sys.stdout.reconfigure(encoding="utf-8")
import ast, re, sys, time, pathlib, collections
root = pathlib.Path(sys.argv[1])
TONE = {"#b42332", "#fcebed", "#23734d", "#eaf4ee", "#946200", "#fff4da", "#4b5a6b", "#e9edf2", "#c2410c"}
RETIRED = {"#dc2626", "#16a34a", "#b26a00", "#ef6c00", "#b45309", "#718096", "#637080"}
RES = TONE | RETIRED
LABELS = ["需要確認", "未觸發告警", "待建模", "無法判斷", "過期（自動監控未更新）", "停機門檻需設定", "已移除", "待確認：最後一段單次超標"]
def norm(h):
    h = h.lower()
    return "#" + "".join(c * 2 for c in h[1:]) if len(h) == 4 else h
def rgbhex(m):
    r, g, b = (int(x) for x in m.groups()[:3])
    return "#%02x%02x%02x" % (r, g, b)
HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")
t0 = time.perf_counter()
hits = collections.Counter(); kinds = collections.Counter(); files = 0
lab_hits = []
paths = [p for d in ("frontend", "src") for p in (root / d).rglob("*") if p.suffix in (".py", ".css")]
for p in paths:
    files += 1
    text = p.read_text(encoding="utf-8")
    rel = p.relative_to(root).as_posix()
    for m in HEX.finditer(text):
        h = norm(m.group())
        if h in RES:
            hits[rel] += 1; kinds["tone" if h in TONE else "retired"] += 1
    for m in RGB.finditer(text):
        h = rgbhex(m)
        if h in RES:
            hits[rel] += 1; kinds["rgb()"] += 1
    if p.suffix == ".py":
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                v = node.value.strip()
                v2 = v[2:] if len(v) > 2 and v[1] == " " and v[0] in "●○▲△？◇×" else v
                if v2 in LABELS:
                    lab_hits.append((rel, node.lineno, v))
dt = time.perf_counter() - t0
print(f"掃描 {files} 個檔，耗時 {dt*1000:.0f} ms")
print("保留色碼（色調＋退役）出現處數：", sum(hits.values()), dict(kinds))
for k, v in sorted(hits.items(), key=lambda x: -x[1]):
    print(f"  {v:3d}  {k}")
print("狀態字面（完全相等）出現處：", len(lab_hits))
for r in lab_hits:
    print("  ", *r)
