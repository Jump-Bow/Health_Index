"""Prototype of the proposed 'load check' (CLAUDE.md health check): import every module of health_index and
frontend, py_compile tools/*.py. Refuses to run unless HEALTH_INDEX_* point inside <root>/.. scratch.
Usage: python -I v2_loadcheck.py <code_root> <scratch_root>
"""
import importlib
import os
import pathlib
import pkgutil
import py_compile
import sys
import time

root, scratch = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2]).resolve()
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    v = os.environ.get(k)
    if not v or not pathlib.Path(v).resolve().is_relative_to(scratch):
        sys.exit(f"載入檢查拒絕執行：{k}={v!r} 不在暫存資料夾 {scratch} 內")
sys.path[:0] = [str(root / "src"), str(root)]
t = time.perf_counter()
import health_index  # noqa: E402
import frontend  # noqa: E402
assert pathlib.Path(health_index.__file__).resolve().is_relative_to(root), health_index.__file__
assert pathlib.Path(frontend.__file__).resolve().is_relative_to(root), frontend.__file__
names, bad = [], []
for pkg in (health_index, frontend):
    for m in pkgutil.walk_packages(pkg.__path__, pkg.__name__ + "."):
        names.append(m.name)
        try:
            importlib.import_module(m.name)
        except Exception as exc:  # noqa: BLE001
            bad.append(f"{m.name}: {type(exc).__name__}: {exc}")
tools = sorted((root / "tools").glob("*.py"))
for p in tools:
    try:
        py_compile.compile(str(p), cfile=str(scratch / "pyc" / (p.name + "c")), doraise=True)
    except py_compile.PyCompileError as exc:
        bad.append(f"{p.name}: {exc}")
print(f"modules {len(names)} + 2 packages, tools {len(tools)}, failures {len(bad)}, {time.perf_counter() - t:.2f}s")
print("\n".join(bad))
sys.exit(1 if bad else 0)
