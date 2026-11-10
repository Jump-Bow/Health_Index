# -*- coding: utf-8 -*-
"""圖文手順截圖用的 demo_app 服務（只給 headless Edge 截圖用；由 srv.sh 起停）。

用法：python serve.py --work 工作資料夾 --repo repo根目錄 [--code 程式資料夾] [--port 8921]
- --work：工作資料夾（env.sh 的 WORK；不可以在 repo 裡面）。資料工作區＝WORK\\rt\\hi_data\\workspace、模型＝WORK\\rt\\hi_data\\models、
  資料夾匯入的根＝WORK\\rt\\pi。三個環境變數 HEALTH_INDEX_* 先設好、assert 都在 WORK 底下，才 import demo_app。
- --code：要跑的程式（裡面要有 src/、frontend/、data/tep/）。預設＝WORK\\code（repo 工作樹的快照，snapshot.sh 產生）。
- 第一行印 "PID n"，stop.ps1 照它停（只停自己）。"""
import argparse
import os
import sys

FORBIDDEN_PORTS = {8000, 8051, 8890, 8931}   # 開發機上別人的服務

ap = argparse.ArgumentParser()
ap.add_argument("--work", required=True)
ap.add_argument("--repo", required=True)
ap.add_argument("--code", default=None)
ap.add_argument("--port", type=int, default=8921)
args = ap.parse_args()
assert args.port not in FORBIDDEN_PORTS, args.port


def _inside(path, root):
    path, root = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return path == root or path.startswith(root + os.sep)


WORK = os.path.abspath(args.work)
REPO = os.path.abspath(args.repo)
assert not _inside(WORK, REPO), ("WORK 不可以在 repo 裡面", WORK)
CODE = os.path.abspath(args.code or os.path.join(WORK, "code"))
RT = os.path.join(WORK, "rt")
for need in ("src", "frontend", os.path.join("data", "tep")):
    assert os.path.isdir(os.path.join(CODE, need)), (CODE, need)
DATA = os.path.join(RT, "hi_data", "workspace")
MODELS = os.path.join(RT, "hi_data", "models")
IMP = os.path.join(RT, "pi")
os.makedirs(DATA, exist_ok=True)
os.makedirs(MODELS, exist_ok=True)
assert os.path.isdir(IMP), IMP
os.environ["HEALTH_INDEX_DATA_DIR"] = DATA
os.environ["HEALTH_INDEX_MODELS_DIR"] = MODELS
os.environ["HEALTH_INDEX_IMPORT_ROOT"] = IMP
os.environ["HEALTH_INDEX_PORT"] = str(args.port)
for key in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR", "HEALTH_INDEX_IMPORT_ROOT"):
    value = os.environ[key]
    assert os.path.isabs(value), (key, value)
    assert _inside(value, WORK), (key, value)
    assert not _inside(value, REPO), (key, value)
assert os.environ.get("PYTHONDONTWRITEBYTECODE") == "1", "請先設 PYTHONDONTWRITEBYTECODE=1（srv.sh 會設）"
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(CODE, "src"), CODE]
os.chdir(CODE)  # TEP 示範資料走相對路徑 data/tep（快照裡複製的那一份）

from frontend import demo_app  # noqa: E402
from frontend import batch_wizard as _bw  # noqa: E402
from frontend import batch_audit as _bat  # noqa: E402
import health_index  # noqa: E402

for mod in (demo_app, _bw, _bat, health_index):
    assert _inside(mod.__file__, CODE), (mod.__name__, mod.__file__)
assert _inside(demo_app._MODELS_DIR, WORK), demo_app._MODELS_DIR
assert _inside(demo_app._DATA_DIR, WORK), demo_app._DATA_DIR
assert not demo_app._MODELS_IS_DEFAULT
assert demo_app._LEGACY_DIRS == ()
assert os.path.normcase(os.path.abspath(_bw.VAL_LOG_DIR)) == os.path.normcase(os.path.join(MODELS, "batch_validation_logs")), \
    _bw.VAL_LOG_DIR
assert os.path.normcase(os.path.abspath(_bat.FOLDER)) == os.path.normcase(os.path.join(MODELS, "batch_analyses")), _bat.FOLDER
print("PID", os.getpid(), "code", CODE, "data", demo_app._DATA_DIR, "models", demo_app._MODELS_DIR,
      "import_root", os.environ["HEALTH_INDEX_IMPORT_ROOT"], flush=True)
demo_app.app.run(debug=False, host="127.0.0.1", port=args.port)
