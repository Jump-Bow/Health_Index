"""探針（GAP-N11 紅隊修訂）：用 ast 掃 HEAD 複本，找出所有「會把待辦設成已關」的寫法。
不 import 產品程式，只讀原始碼。用法：python -I close_scan.py <repo_root> [extra_file ...]"""
import ast
import sys
from pathlib import Path

root = Path(sys.argv[1])
extra = [Path(p) for p in sys.argv[2:]]


def is_closed_value(node):
    return (isinstance(node, ast.Name) and node.id == "CLOSED") or (
        isinstance(node, ast.Constant) and node.value == "closed")


def scan(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits = []

    class V(ast.NodeVisitor):
        def __init__(self):
            self.stack = []

        def visit_ClassDef(self, n):
            self.stack.append(n.name)
            self.generic_visit(n)
            self.stack.pop()

        def visit_FunctionDef(self, n):
            self.stack.append(n.name)
            self.generic_visit(n)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def where(self):
            return ".".join(self.stack) or "<module>"

        def visit_Call(self, n):
            kw = {k.arg: k.value for k in n.keywords if k.arg}
            fname = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "?")
            # 規則 1：IncidentStore.close 的呼叫（帶 note= 或 reason=）
            if fname == "close" and ("note" in kw or "reason" in kw):
                hits.append(("R1 close(note/reason)", self.where(), n.lineno))
            # 規則 2：任何呼叫帶 to=CLOSED／"closed"、action="close"、status=CLOSED／"closed"
            if "to" in kw and is_closed_value(kw["to"]):
                hits.append(("R2 to=CLOSED", self.where(), n.lineno))
            if "action" in kw and isinstance(kw["action"], ast.Constant) and kw["action"].value == "close":
                hits.append(("R2 action='close'", self.where(), n.lineno))
            if "status" in kw and is_closed_value(kw["status"]):
                hits.append(("R2 status=CLOSED", self.where(), n.lineno))
            self.generic_visit(n)

        def visit_Assign(self, n):
            for t in n.targets:
                if (isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                        and t.slice.value == "status" and is_closed_value(n.value)):
                    hits.append(("R2 ['status']=CLOSED", self.where(), n.lineno))
            self.generic_visit(n)

    V().visit(tree)
    return hits


files = sorted(list((root / "src" / "health_index").rglob("*.py")) + list((root / "frontend").glob("*.py"))) + extra
for f in files:
    for kind, where, line in scan(f):
        print(f"{kind}\t{f.relative_to(root) if root in f.parents else f}:{line}\t{where}")
