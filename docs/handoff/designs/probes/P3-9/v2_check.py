"""v2 checks (my own, independent of the red team's tools).

1. comment-only files: token streams without COMMENT tokens are identical, and ast.dump(include_attributes=True)
   identical (=> same code objects incl. line numbers).
2. symtable: for every scope in old file, every old name keeps the same binding kind in new
   (local / global-explicit / global-implicit / free / parameter / imported); new names are reported.
Usage: v2_check.py <old_root> <new_root> <rel>...
"""
import ast
import io
import pathlib
import symtable
import sys
import tokenize


def toks(p):
    src = p.read_text(encoding="utf-8")
    return [(t.type, t.string) for t in tokenize.generate_tokens(io.StringIO(src).readline)
            if t.type not in (tokenize.COMMENT, tokenize.NL)]


def kind(sym):
    if sym.is_parameter():
        return "param"
    if sym.is_free():
        return "free"
    if sym.is_declared_global():
        return "global-decl"
    if sym.is_local():
        return "local"
    if sym.is_global():
        return "global"
    return "other"


def scopes(tab, prefix=""):
    name = prefix + "/" + tab.get_name() + f"@{tab.get_type()}"
    yield name, {s.get_name(): kind(s) for s in tab.get_symbols()}
    seen = {}
    for ch in tab.get_children():
        k = ch.get_name()
        seen[k] = seen.get(k, 0) + 1
        yield from scopes(ch, name + (f"#{seen[k]}" if seen[k] > 1 else ""))


def main():
    old, new, rels = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3:]
    bad = 0
    for rel in rels:
        po, pn = old / rel, new / rel
        comment_only = toks(po) == toks(pn)
        same_ast = ast.dump(ast.parse(po.read_text(encoding="utf-8")), include_attributes=True) == \
            ast.dump(ast.parse(pn.read_text(encoding="utf-8")), include_attributes=True)
        so = dict(scopes(symtable.symtable(po.read_text(encoding="utf-8"), rel, "exec")))
        sn = dict(scopes(symtable.symtable(pn.read_text(encoding="utf-8"), rel, "exec")))
        changed, added = [], []
        for sc, syms in so.items():
            if sc not in sn:
                changed.append(f"scope gone {sc}")
                continue
            for nm, k in syms.items():
                if sn[sc].get(nm) != k:
                    changed.append(f"{sc}:{nm} {k}->{sn[sc].get(nm)}")
            added += [f"{sc}:{nm}({k})" for nm, k in sn[sc].items() if nm not in syms]
        added += [f"new scope {sc}" for sc in sn if sc not in so]
        if changed:
            bad += 1
        print(f"{rel}: comment_only={comment_only} same_ast_with_lines={same_ast} "
              f"binding_changes={changed or 0} new_names={sorted(set(a.split(':')[-1] for a in added)) or 0}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
