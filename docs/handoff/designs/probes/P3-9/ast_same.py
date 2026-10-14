"""Prove a type-only edit does not change runtime code: compare two trees' Python ASTs after
erasing what only the type checker reads.

Usage: python ast_same.py <old_root> <new_root> [paths...]   (paths relative to roots; default: all .py)
Exit 0 = every file equivalent; 1 = list of files whose runtime AST differs (first differing node shown).

Erased (runtime-inert for this codebase -- no get_type_hints/__annotations__ introspection outside
FastAPI/pydantic/dataclasses, checked by git grep):
  * function parameter / return annotations (kept verbatim in files importing fastapi or pydantic);
  * annotations of local AnnAssign inside function bodies (``x: T = v`` -> ``x = v``; bare ``x: T`` dropped);
  * class/module-level AnnAssign keep target and value; the annotation is replaced by a placeholder unless
    it mentions ClassVar / InitVar / KW_ONLY / Final (those change dataclass fields);
  * ``cast(T, v)`` / ``typing.cast(T, v)`` -> ``v``; a resulting ``x = x`` statement is dropped;
  * ``if TYPE_CHECKING:`` blocks without else; ``import typing`` / ``from typing import ...``;
  * comments (``# type: ignore[...]``) never reach the AST.
Everything else (asserts, renames, new statements, docstrings) counts as a runtime difference.
"""
import ast
import pathlib
import sys

_SEMANTIC_ANN = ("ClassVar", "InitVar", "KW_ONLY", "Final")


def _is_cast(node):
    f = node.func
    return (isinstance(f, ast.Name) and f.id == "cast") or (
        isinstance(f, ast.Attribute) and f.attr == "cast" and isinstance(f.value, ast.Name) and f.value.id == "typing")


def _is_type_checking(test):
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


class Erase(ast.NodeTransformer):
    def __init__(self, keep_signatures):
        self.keep_signatures = keep_signatures
        self.depth = 0  # >0 while inside a function body

    def _strip_args(self, a):
        if self.keep_signatures:
            return
        for arg in a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]:
            arg.annotation = None

    def visit_FunctionDef(self, node):
        self._strip_args(node.args)
        if not self.keep_signatures:
            node.returns = None
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        self.depth += 1
        node.body = self._body(node.body)
        self.depth -= 1
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        saved, self.depth = self.depth, 0
        saved_cls, self.in_class = getattr(self, "in_class", False), True
        node.bases = [self.visit(b) for b in node.bases]
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.body = self._body(node.body)
        self.depth, self.in_class = saved, saved_cls
        return node

    def visit_Lambda(self, node):
        node.body = self.visit(node.body)
        return node

    def _body(self, stmts):
        out = []
        for s in stmts:
            r = self.visit(s)
            if r is None:
                continue
            out.extend(r if isinstance(r, list) else [r])
        return out or [ast.Pass()]

    def generic_visit(self, node):
        for field, old in ast.iter_fields(node):
            if isinstance(old, list) and old and isinstance(old[0], ast.stmt):
                setattr(node, field, self._body(old))
            elif isinstance(old, list):
                setattr(node, field, [self.visit(x) if isinstance(x, ast.AST) else x for x in old])
            elif isinstance(old, ast.AST):
                setattr(node, field, self.visit(old))
        return node

    def visit_AnnAssign(self, node):
        module_level = self.depth == 0 and not getattr(self, "in_class", False)
        # local annotations are never evaluated (PEP 526); module-level ones only fill __annotations__
        # and, under PEP 563 (keep_signatures False), are stored as strings -- the bound value is what runs.
        if self.depth > 0 or (module_level and not self.keep_signatures):
            if node.value is None:
                return None
            return self.visit(ast.Assign(targets=[node.target], value=node.value, lineno=node.lineno))
        text = ast.unparse(node.annotation)
        if not any(k in text for k in _SEMANTIC_ANN):
            node.annotation = ast.Name(id="ANN", ctx=ast.Load())
        if node.value is not None:
            node.value = self.visit(node.value)
        return node

    def visit_Assign(self, node):
        node.value = self.visit(node.value)
        node.targets = [self.visit(t) for t in node.targets]
        if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Name)
                and node.targets[0].id == node.value.id):
            return None  # x = cast(T, x) -> x = x -> nothing
        return node

    def visit_Call(self, node):
        if _is_cast(node) and len(node.args) == 2:
            t = node.args[0]
            if not (isinstance(t, ast.Constant) and isinstance(t.value, str)):
                # cast() evaluates its first argument at runtime; only a string literal is inert
                return ast.Name(id="CAST_WITH_EVALUATED_TYPE", ctx=ast.Load())
            return self.visit(node.args[1])
        return self.generic_visit(node)

    def visit_If(self, node):
        if _is_type_checking(node.test) and not node.orelse:
            return None
        return self.generic_visit(node)

    def visit_Import(self, node):
        names = [a for a in node.names if a.name != "typing"]
        if not names:
            return None
        node.names = names
        return node

    def visit_ImportFrom(self, node):
        return None if node.module == "typing" else node


class Alias(ast.NodeTransformer):
    """Map renamed local names back (new -> old) so a pure rename compares equal."""
    def __init__(self, mapping):
        self.mapping = mapping

    def visit_Name(self, node):
        node.id = self.mapping.get(node.id, node.id)
        return node


def normalized(path, aliases=None):
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    if aliases:
        tree = Alias(aliases).visit(tree)
    keep = any(m in src for m in ("import fastapi", "from fastapi", "import pydantic", "from pydantic"))
    future = "from __future__ import annotations" in src
    # Without PEP 563, signature/class/module annotations are evaluated at runtime: then they must not change.
    tree = Erase(keep or not future).visit(tree)
    return ast.dump(tree, include_attributes=False)


def first_diff(a, b):
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[max(0, i - 120): i + 120], b[max(0, i - 120): i + 120]


def main():
    args = sys.argv[1:]
    aliases = {}
    while "--alias" in args:  # --alias <relpath>:<new>=<old>  (pure local rename, checked by mapping back)
        i = args.index("--alias")
        rel, pair = args[i + 1].rsplit(":", 1)
        new_name, old_name = pair.split("=")
        aliases.setdefault(pathlib.Path(rel).as_posix(), {})[new_name] = old_name
        del args[i:i + 2]
    old, new = pathlib.Path(args[0]), pathlib.Path(args[1])
    rels = args[2:] or sorted(p.relative_to(new).as_posix() for p in new.rglob("*.py"))
    bad = 0
    for rel in rels:
        po, pn = old / rel, new / rel
        if not po.exists() or not pn.exists():
            print(f"MISSING {rel}")
            bad += 1
            continue
        a, b = normalized(po), normalized(pn, aliases.get(pathlib.Path(rel).as_posix()))
        if a != b:
            bad += 1
            x, y = first_diff(a, b)
            print(f"DIFF {rel}\n  old: ...{x}...\n  new: ...{y}...")
    print(f"{len(rels) - bad} equivalent, {bad} different")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
