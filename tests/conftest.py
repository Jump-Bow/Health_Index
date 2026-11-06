"""WHY: 預設 MODELS_DIR 改到專案 data/models 之後，任何 import frontend.demo_app 的測試若沒設環境變數，
就會把模型、事件、manifest 寫進使用者的真實資料夾。conftest 在收集任何測試模組之前強制指到暫存目錄。

必須放在模組頂層：demo_app 第一次 import 時就把路徑固化進各 register 的閉包，事後 monkeypatch 改不到。
"""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

import pytest

_ROOT = tempfile.mkdtemp(prefix="health_index_pytest_")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(_ROOT, "models")   # 強制覆寫，不用 setdefault
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(_ROOT, "workspace")  # 開發者 shell 指向真實資料也不能被測試寫入
# W1b：沒設時預設會算到 %TEMP%\pi，跑出測試暫存夾；開發者 shell 設了匯入資料夾也不能被測試讀到（強制覆寫、不建）
os.environ["HEALTH_INDEX_IMPORT_ROOT"] = os.path.join(_ROOT, "import")
atexit.register(shutil.rmtree, _ROOT, True)

PYTEST_STORAGE_ROOT = _ROOT
_PROJECT = Path(__file__).resolve().parents[1]
_PROTECTED = [_PROJECT / "data" / "models", _PROJECT / "data" / "workspace"]


def _listing(folder: Path) -> dict | None:
    """只讀：檔案相對路徑 → (大小, mtime_ns)；資料夾不存在回 None。"""
    if not folder.exists():
        return None
    return {str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file()}


@pytest.fixture(scope="session", autouse=True)
def _project_data_untouched():
    """T2b WHY：曾有 import 副作用碰過真實 catalog；測試結束時專案 data/models、data/workspace 不得有任何變動。"""
    before = {str(p): _listing(p) for p in _PROTECTED}
    yield
    after = {str(p): _listing(p) for p in _PROTECTED}
    changed = [p for p in before if before[p] != after[p]]
    assert not changed, f"測試改動了專案的真實資料夾：{changed}"
