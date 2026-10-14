"""T-ST2 規則探針（修訂版）：只讀複本原始碼、不 import 專案；用 _screen_strings 同法取字，列出 HEAD 上會命中的完整清單。"""
import sys; sys.stdout.reconfigure(encoding="utf-8")
import ast, pathlib, time, collections

root = pathlib.Path(sys.argv[1])
MAIN = ["需要確認", "未觸發告警", "無法判斷", "過期（自動監控未更新）", "待建模", "已移除"]
VARIANT_PREFIX = ["停機門檻需設定", "待啟用（v"]      # 變體字「{」之前的字面
BADGE = ["待確認：最後一段單次超標"]
RETIRED_LABELS = ["資料源不可得"]
WORDS = MAIN + VARIANT_PREFIX + BADGE
ICONS = set("▲●？■□－○◇✕×")                           # 新表圖示＋舊 ●○×
SPACES = (" ", "　")


def screen_strings(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    # 每個字串常數連同所屬最內層函式名
    out = []
    def visit(node, fn):
        for ch in ast.iter_child_nodes(node):
            name = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else fn
            if isinstance(ch, ast.Constant) and isinstance(ch.value, str) and id(ch) not in docs:
                out.append((fn, ch.lineno, ch.value))
            visit(ch, name)
    visit(tree, "<module>")
    return out


def strip_icon(v):
    if len(v) >= 2 and v[0] in ICONS and v[1] in SPACES:
        return v[2:].lstrip(" 　"), True
    return v, False


def match(v):
    s = v.strip()
    body, had_icon = strip_icon(s)
    for w in WORDS:
        if s == w:
            return w, "等於"
        if had_icon and body == w:
            return w, "圖示＋空格＋字"
        if s.startswith(w + "（") or s.startswith(w + "："):
            return w, "字＋（／："
    for w in RETIRED_LABELS:
        if s == w:
            return w, "退役字：等於"
        if had_icon and body == w:
            return w, "退役字：圖示＋空格＋字"
    return None


t0 = time.perf_counter()
hits = []
neg = collections.Counter()
for p in sorted((root / "frontend").glob("*.py")):
    for fn, line, v in screen_strings(p):
        m = match(v)
        if m:
            hits.append((p.name, fn, line, m[1], m[0], v))
        # 確認退役字在句中、括號裡不會誤中
        if "資料源不可得" in v and not m:
            neg[(p.name, fn, v[:40])] += 1
dt = time.perf_counter() - t0
print(f"掃 frontend/*.py 耗時 {dt*1000:.0f} ms；命中 {len(hits)} 處")
for h in hits:
    print("  {}:{}  L{}  [{}] {} ← {!r}".format(*h))
print("含「資料源不可得」但未命中（確認不誤中）：")
for k in neg:
    print("  ", k)
