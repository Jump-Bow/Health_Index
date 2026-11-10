"""核對圖文手順裡引用的畫面字（「…」）在程式裡找得到。只用 Python 標準庫；不 import 專案的程式（用 ast 讀原始碼）。

用法：
    python check_quotes.py                       # 原稿 quality_quickstart.src.html；程式＝這個 repo 的 frontend/、src/
    python check_quotes.py --manifest shots/manifest.json   # 另外拿截圖當下畫面上的字（manifest 的 key_text）來對
    python check_quotes.py --html 別的檔 --repo 別的 repo

怎麼算「找得到」：程式＝frontend/、src/ 與轉檔工具（EXTRA_SOURCES）的字串常數。引文用「…」省略的地方切開，每一段再把數字、N、k 這類會變的部分切開，剩下的字（2 個字以上）要依序出現在
同一個程式字串常數裡（f-string 的 {…} 與 .format 的 {…} 當成會變的部分），或依序出現在截圖當下的畫面字裡。
這是近似的檢查：印出找不到的引文，由人逐條看（有些是程式在執行時才拼起來的句子）。
原稿裡不是畫面字的「」（例如引用試點指南的章節名）放在 class="nq" 的元素裡，或在引文前面加 <!--nq-->，不檢查。
"""
from __future__ import annotations

import argparse
import ast
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]   # docs/handoff/tools/quickstart_shots → repo
_VAR = re.compile(r"(?:\{[^{}]*\}|%\{[^{}]*\}|[0-9][0-9,.]*|\b[NnkKMmabr]\b|…)")


# 手順也引用轉檔工具視窗印的字（它不在 frontend/、src/）
EXTRA_SOURCES = ("docs/handoff/field_trial/2026-10-18_real_data/tools/pims_to_wide.py",)


def program_strings(repo: Path) -> list[str]:
    out: list[str] = []
    files = sorted((repo / "frontend").glob("*.py")) + sorted((repo / "src").rglob("*.py"))
    files += [repo / p for p in EXTRA_SOURCES if (repo / p).is_file()]
    for p in files:
        tree = ast.parse(p.read_text(encoding="utf-8-sig"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.strip():
                out.append(n.value)
            elif isinstance(n, ast.JoinedStr):
                out.append("".join(v.value if isinstance(v, ast.Constant) else "{…}" for v in n.values))
    return out


def quotes(source: str) -> list[str]:
    s = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", source, flags=re.S | re.I)
    s = re.sub(r'<([a-z0-9]+)[^>]*class="[^"]*\bnq\b[^"]*"[^>]*>.*?</\1>', " ", s, flags=re.S | re.I)
    s = re.sub(r"<!--nq-->\s*「[^」]*」", " ", s)
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    found, depth, start = [], 0, 0
    for i, ch in enumerate(s):   # 外層的「」（裡面可以再有「」）
        if ch == "「":
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == "」" and depth:
            depth -= 1
            if depth == 0:
                found.append(s[start:i])
    return found


def pieces(q: str) -> list[str]:
    return [p.strip() for p in _VAR.split(q) if len(p.strip()) >= 2]


def found_in(q: str, corpus: list[str]) -> bool:
    ps = pieces(q)
    if not ps:
        return True
    norm = lambda t: t.replace("\\n", "\n")
    for text in corpus:
        t, at = norm(text), 0
        for p in ps:
            k = t.find(p, at)
            if k < 0:
                break
            at = k + len(p)
        else:
            return True
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", type=Path, default=HERE / "quality_quickstart.src.html")
    ap.add_argument("--repo", type=Path, default=REPO)
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--show", action="store_true", help="也列出找得到的")
    a = ap.parse_args(argv)
    prog = program_strings(a.repo)
    screen: list[str] = []
    if a.manifest and a.manifest.is_file():
        m = json.loads(a.manifest.read_text(encoding="utf-8"))
        for s in m.get("shots", []):
            screen += [k.get("text", "") for k in s.get("key_text", [])]
    qs = quotes(a.html.read_text(encoding="utf-8"))
    uniq = list(dict.fromkeys(qs))
    in_prog, in_screen, missing = [], [], []
    for q in uniq:
        if found_in(q, prog):
            in_prog.append(q)
        elif screen and found_in(q, screen):
            in_screen.append(q)
        else:
            missing.append(q)
    print(f"引文 {len(qs)} 處（不重複 {len(uniq)} 句）：程式字串找得到 {len(in_prog)}、只在截圖畫面字找得到 {len(in_screen)}、找不到 {len(missing)}")
    if a.show:
        for q in in_prog:
            print("  [程式] 「" + q + "」")
    for q in in_screen:
        print("  [畫面] 「" + q + "」")
    for q in missing:
        print("  [找不到] 「" + q + "」")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
