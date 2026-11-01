"""TDD-3 batch-AVM 結構隔離 WHY 測試（Rule 9）。

marquee WHY（隔離裁決 A + 風險稽核）：batch-AVM/[param×stat] 只隔離於**告警/KPI 融合層**、
呈現/下鑽放行——「放行顯示是安全的」這個前提**靠融合隔離被結構鎖死**才成立。既有測試只鎖
舊特徵層 token（segment_*）與 features→skeleton 單向；batch-AVM 新模組（batch_features/
conformal_cv/batch_avm 套件）沒有任何自動鎖，不變式靠 docstring 慣例＝會靜默腐爛。
X* 聚合已丟批內跨感測相關（對 covert drift 天生鈍），若回流融合會稀釋主訊號 L2 SPE——
本檔測試失敗＝有人把 batch-AVM 接回主告警鏈，必須先撤回再談。
"""

import ast
import inspect
import os
import subprocess
import sys
from pathlib import Path

import health_index.health as health_mod
from health_index.deploy import demo
from health_index.detectors import conformal_cv as conformal_cv_mod
from health_index.preprocess import batch_features as batch_features_mod

# batch-AVM 側模組/符號——主告警路徑不得引用
_BATCH_TOKENS = (
    "batch_avm",
    "batch_features",
    "batch_temporal_overlay",
    "batch_indicator_matrix",
    "conformal_cv",
    "CVPlusConformal",
)

def _imported_modules(mod) -> list[str]:
    """AST 抽取模組實際 import 的模組名（含函式內 lazy import）——純度驗 import 耦合，不誤傷 docstring 散文。"""
    tree = ast.parse(inspect.getsource(mod))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            out.append(node.module or "")
    return out


def test_main_path_functions_do_not_reference_batch_avm():
    """主路徑函式（score_timeline/window_detail）原始碼不得出現 batch-AVM token。"""
    for fn in (demo.score_timeline, demo.window_detail):
        src = inspect.getsource(fn)
        for tok in _BATCH_TOKENS:
            assert tok not in src, f"主路徑 {fn.__name__} 引用了 batch-AVM：{tok}"


def test_health_module_does_not_import_batch_avm():
    """HealthIndex 所在模組（health.py 全檔）不得出現 batch-AVM token。"""
    src = inspect.getsource(health_mod)
    for tok in _BATCH_TOKENS:
        assert tok not in src, f"health.py 引用了 batch-AVM：{tok}"


def test_batch_features_is_pure_of_skeleton():
    """batch_features 為純 numpy/pandas 函數層：不得 import 骨架/偵測器（本層出錯不可能影響 HI/alarm）。"""
    for m in _imported_modules(batch_features_mod):
        assert not any(b in m for b in ("health", "detectors", "deploy", "interface")), \
            f"batch_features import 了骨架模組：{m}"


def test_conformal_cv_does_not_touch_live_detectors():
    """conformal_cv 只吃 make_estimator 工廠：不得 import HealthIndex/MSPC/DQIx（僅允許 config 與 validation.time_folds）。"""
    for m in _imported_modules(conformal_cv_mod):
        assert not any(b in m for b in ("health", "mspc", "dqi_x", "drift", "deploy")), \
            f"conformal_cv import 了骨架模組：{m}"


def test_main_import_graph_excludes_batch_avm():
    """模組層 import graph：載入主路徑（health + deploy.demo）不得連帶載入任何 batch-AVM 模組。

    子行程檢查（不受本測試行程既有 import 汙染）——比原始碼字串掃描更強：
    擋住「主路徑模組層 import batch-AVM」這種掃描函式原始碼抓不到的耦合。

    範圍擴大（AF2，W3a §6.2）：自動監控的入口與共用資料層（deploy.monitor、deploy.workspace_datasets、
    deploy.data_workspace、deploy.ingest）也不得連帶載入批次模組；AF2 起 workspace_datasets 多了給批次用的
    lab_samples，方向只能是批次 → 共用。禁用名稱加 cv_harness（它 import conformal_cv）。期望值不變（仍是不得有）。
    """
    repo = Path(__file__).resolve().parents[1]
    code = (
        "import sys; import health_index.health, health_index.deploy.demo, health_index.deploy.monitor, "
        "health_index.deploy.workspace_datasets, health_index.deploy.data_workspace, health_index.deploy.ingest; "
        "bad = sorted(m for m in sys.modules if any(t in m for t in "
        "('batch_avm', 'batch_features', 'conformal_cv', 'cv_harness'))); "
        "assert not bad, f'主路徑 import graph 含 batch-AVM 模組: {bad}'"
    )
    env = {**os.environ, "PYTHONPATH": str(repo / "src")}
    r = subprocess.run([sys.executable, "-c", code], cwd=str(repo), env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---------------------------------------------------------------- AF2（W3a §6.2 T-W3a-25、-26）：掃描補洞
_SRC = Path(__file__).resolve().parents[1] / "src" / "health_index"
_BATCH_SIDE = ("batch_avm", "batch_features", "conformal_cv", "cv_harness")


def _qualname(path: Path) -> str:
    """``src/health_index/deploy/monitor.py`` → ``health_index.deploy.monitor``；``…/deploy/__init__.py`` →
    ``health_index.deploy``。"""
    parts = list(Path(path).resolve().relative_to(_SRC.parent).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports_resolved(path, qualname: str) -> list[tuple[int, str]]:
    """（行號, 絕對模組名）：``ast.walk`` 全部 Import／ImportFrom（含函式內的延遲 import）；相對 import 依 ``level`` 換成
    絕對名稱，ImportFrom 連 ``names`` 一起記（``from .. import batch_avm`` → ``health_index.batch_avm``）。套件：
    ``__init__.py`` 以 qualname 本身當套件（level 1＝它自己），其他檔以 qualname 去掉最後一段當套件，level 每多 1 往上一層。

    不取代 ``_imported_modules``：那一個回相對名稱，``test_batch_features_is_pure_of_skeleton`` 等用 ``"health" in m`` 判斷，
    換成絕對名稱每個都含 health_index（W3a §6.2 表末、§10 風險 7）。"""
    path = Path(path)
    pkg = qualname.split(".") if path.name == "__init__.py" else qualname.split(".")[:-1]
    out: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.extend((node.lineno, a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                up = node.level - 1
                assert up <= len(pkg) - 1, f"{path}:{node.lineno} 相對 import 超出套件頂層"
                base = pkg[:len(pkg) - up]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            out.append((node.lineno, module))
            out.extend((node.lineno, f"{module}.{a.name}" if module else a.name) for a in node.names)
    return out


def _batch_side_imports(path, qualname: str) -> list[str]:
    return [f"{Path(path).name}:{line}: {name}" for line, name in _imports_resolved(path, qualname)
            if any(tok in name.split(".") for tok in _BATCH_SIDE)]


def test_main_path_modules_never_import_batch_side_modules():
    """T-W3a-25 WHY（AF2，設計 §2.11、§4.2 隔離列）：現有寫法對 ``from .. import batch_avm`` 會漏（``_imported_modules`` 只記
    ``node.module``），而且只掃 batch_features、conformal_cv 兩個檔；AF2 起 deploy/workspace_datasets.py 多了給批次用的函式，
    最容易被反過來 import。主判斷鏈那邊的任何模組（deploy／adapters／detectors〔除 conformal_cv〕／preprocess〔除
    batch_features〕／api 全部，加 health、interface、config、notify、y_history、y_health），含函式內的延遲 import，都不得引用
    批次這邊。現在的程式上就是綠的（守門）。"""
    files = []
    for sub, skip in (("deploy", None), ("adapters", None), ("detectors", "conformal_cv.py"),
                      ("preprocess", "batch_features.py"), ("api", None)):
        files += [p for p in sorted((_SRC / sub).rglob("*.py")) if p.name != skip]
    files += [_SRC / f for f in ("health.py", "interface.py", "config.py", "notify.py", "y_history.py", "y_health.py")]
    assert len(files) >= 50 and all(p.is_file() for p in files)  # 掃描真的有掃到檔（不是空轉）
    bad = [hit for p in files for hit in _batch_side_imports(p, _qualname(p))]
    assert not bad, bad


def test_import_scanner_catches_every_import_form(tmp_path):
    """T-W3a-26 WHY（Rule 9）：掃描器本身漏掉一種寫法、或把套件算錯一層，上一條就會在該紅的時候綠；所以斷言解出的名稱本身，
    不只違不違規。"""
    x = tmp_path / "x.py"
    x.write_text(
        "from .. import batch_avm\n"
        "def f():\n"
        "    from ..batch_avm.lab_batches import lab_batches\n"
        "import health_index.batch_avm.recipe as r\n"
        "from health_index import batch_avm\n"
        "from ..preprocess import batch_features\n"
        "from ..detectors import conformal_cv\n"
        "from . import demo\n"
        "from ..preprocess import features\n", encoding="utf-8")
    got = _imports_resolved(x, "health_index.deploy.x")
    assert (1, "health_index.batch_avm") in got
    assert (3, "health_index.batch_avm.lab_batches") in got and (3, "health_index.batch_avm.lab_batches.lab_batches") in got
    assert (4, "health_index.batch_avm.recipe") in got and (5, "health_index.batch_avm") in got
    assert (6, "health_index.preprocess.batch_features") in got and (7, "health_index.detectors.conformal_cv") in got
    assert (8, "health_index.deploy") in got and (8, "health_index.deploy.demo") in got
    assert (9, "health_index.preprocess.features") in got
    assert sorted({int(h.split(":")[1]) for h in _batch_side_imports(x, "health_index.deploy.x")}) == [1, 3, 4, 5, 6, 7]
    init = tmp_path / "__init__.py"
    init.write_text("from .monitor import x\nfrom .. import batch_avm\n", encoding="utf-8")
    got = _imports_resolved(init, "health_index.deploy")
    assert got == [(1, "health_index.deploy.monitor"), (1, "health_index.deploy.monitor.x"),
                   (2, "health_index"), (2, "health_index.batch_avm")]
    assert [int(h.split(":")[1]) for h in _batch_side_imports(init, "health_index.deploy")] == [2]
    assert _qualname(_SRC / "deploy" / "monitor.py") == "health_index.deploy.monitor"
    assert _qualname(_SRC / "deploy" / "__init__.py") == "health_index.deploy"
