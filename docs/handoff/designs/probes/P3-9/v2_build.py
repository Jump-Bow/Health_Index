"""v2 prototype (P3-9 revision after red team): build v2/proto from HEAD 823e9dc copy.

- General files: take the b56e010 prototype file (P3-9/proto) when HEAD's file is byte-identical to the
  b56e010 copy (P3-9/src); otherwise fail loud.
- Rename sites (features.py, verify_optional_data.py:243, demo_app.py loop e): NO rename; per-line
  ``# type: ignore[code]  # reason`` on the HEAD text instead.
- notify.py: ``cast("dict", g3).get(...)`` directly (no new variable).
- Protected files (option d): HEAD text + per-line ``# type: ignore[code]  # reason`` only.
- demo_app.py: HEAD text + ignores (lines 44-49 no-redef; loop e misc).
"""
import pathlib
import re
import shutil
import sys

S = pathlib.Path(sys.argv[1])
V = S / "v2"
HEAD, PROTO, OLDSRC, OLDPROTO = V / "head", V / "proto", S / "src", S / "proto"

GENERAL_FROM_OLD_PROTO = [
    "src/health_index/adapters/ccpp.py", "src/health_index/adapters/dataframe.py",
    "src/health_index/adapters/steel.py", "src/health_index/adapters/tep.py",
    "src/health_index/api/server.py", "src/health_index/batch_avm/homogeneity.py",
    "src/health_index/batch_avm/mapping.py", "src/health_index/batch_avm/selection.py",
    "src/health_index/batch_avm/whiten.py", "src/health_index/deploy/acceptance.py",
    "src/health_index/deploy/alarms.py", "src/health_index/deploy/bundle.py",
    "src/health_index/deploy/demo.py", "src/health_index/deploy/runner.py",
    "src/health_index/deploy/sources.py", "src/health_index/preprocess/segment.py",
    "src/health_index/validation/cv_harness.py",
    "frontend/batch_analysis.py", "frontend/batch_onboarding.py", "frontend/batch_wizard.py",
    "frontend/candidate_workspace.py", "frontend/data_workspace.py",
]


def same(a, b):
    return a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def add_ignore(rel, lineno, code, reason):
    p = PROTO / rel
    lines = p.read_text(encoding="utf-8").split("\n")
    s = lines[lineno - 1]
    tag = f"# type: ignore[{code}]  # {reason}"
    m = re.search(r"\s{2}#\s", s)  # existing trailing comment (none of the target lines has '#' inside strings)
    if m:
        lines[lineno - 1] = s[:m.start()] + "  " + tag + "；" + s[m.end():]
    else:
        lines[lineno - 1] = s.rstrip() + "  " + tag
    p.write_text("\n".join(lines), encoding="utf-8", newline="\n")


for rel in GENERAL_FROM_OLD_PROTO:
    if not same(OLDSRC / rel, HEAD / rel):
        sys.exit(f"HEAD changed since b56e010: {rel}")
    shutil.copyfile(OLDPROTO / rel, PROTO / rel)

# notify.py: from old proto but without the g3d alias
rel = "src/health_index/notify.py"
assert same(OLDSRC / rel, HEAD / rel)
t = (OLDPROTO / rel).read_text(encoding="utf-8")
t2 = re.sub(r"\n(\s*)g3d = cast\(\"dict\", g3\)[^\n]*\n", "\n", t)
t2 = t2.replace("g3d.get(", 'cast("dict", g3).get(')
assert "g3d" not in t2 and t2 != t, "notify rewrite failed"
(PROTO / rel).write_text(t2, encoding="utf-8", newline="\n")

# tools/verify_optional_data.py: old proto minus the rename (rename site -> ignore)
rel = "tools/verify_optional_data.py"
assert same(OLDSRC / rel, HEAD / rel)
t = (OLDPROTO / rel).read_text(encoding="utf-8").replace("member_file", "source")
(PROTO / rel).write_text(t, encoding="utf-8", newline="\n")
assert t.count("with bundle.open(member) as source") == 1
add_ignore(rel, t.count("\n", 0, t.find("with bundle.open(member) as source")) + 1, "assignment",
           "source 在上方 copyfileobj 迴圈已是另一種檔案物件；兩處各自在 with 內用完")

# features.py: HEAD text + 2 ignores (no rename)
rel = "src/health_index/preprocess/features.py"
shutil.copyfile(HEAD / rel, PROTO / rel)
add_ignore(rel, 118, "assignment", "與 trim 分支的 e（int）同名；兩分支各自 return，不會混用")
add_ignore(rel, 119, "attr-defined", "同上：此分支的 e 是陣列")

# demo_app.py: HEAD text + ignores
rel = "frontend/demo_app.py"
for n in range(44, 50):
    add_ignore(rel, n, "no-redef", "script 直跑的備援 import（與套件 import 同名）；mypy 無法表達")
src = (PROTO / rel).read_text(encoding="utf-8").split("\n")
loops = [i + 1 for i, s in enumerate(src) if s.strip().startswith('for s, e in v["golden"]["runs"]') or
         s.strip().startswith('for s, e in v["query"]["segments"]')]
assert len(loops) == 2, loops
for n in loops:
    add_ignore(rel, n, "misc", "與上方 except ... as e 同名；except 結束時 e 已被刪除，這裡重新指定不影響")

# protected files (option d): HEAD text + per-line ignores only
PROT = [
    ("src/health_index/detectors/conformal_cv.py", 76, "var-annotated", "numpy 型別描述推不出 dtype（第三方 stub）"),
    ("src/health_index/detectors/conformal_cv.py", 79, "var-annotated", "同上"),
    ("src/health_index/detectors/conformal_cv.py", 80, "var-annotated", "同上"),
    ("src/health_index/detectors/conformal_cv.py", 84, "attr-defined", "make_estimator 標 Callable[[], object]；實際回傳 sklearn 估計器"),
    ("src/health_index/detectors/conformal_cv.py", 91, "attr-defined", "同上"),
    ("src/health_index/detectors/conformal_cv.py", 123, "index", "上方 if not self.available: raise 保證 cv_resid_ 不是 None"),
    ("src/health_index/detectors/dqi_x.py", 64, "var-annotated", "numpy 型別描述推不出 dtype（第三方 stub）"),
    ("src/health_index/detectors/dqi_x.py", 66, "var-annotated", "同上"),
    ("src/health_index/detectors/drift.py", 209, "index", "np.quantile 傳入陣列時回傳陣列；stub 判成純量"),
    ("src/health_index/health.py", 296, "var-annotated", "numpy 型別描述推不出 dtype（第三方 stub）"),
    ("src/health_index/health.py", 297, "var-annotated", "同上"),
    ("src/health_index/validation/benchmark.py", 152, "operator", "ch 為 None ⇔ clean_seg 為 None，此處已先判斷"),
]
for rel, n, code, why in PROT:
    add_ignore(rel, n, code, why)
print("built", PROTO)
