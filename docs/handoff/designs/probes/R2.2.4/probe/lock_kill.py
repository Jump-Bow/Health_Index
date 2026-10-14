"""探針：建模期間握著的檔案鎖，在程序被強制結束後會不會由作業系統釋放（中斷處理用它判斷「建模還在跑」）。"""
import os
import subprocess
import sys
import time

SP = os.environ["P3GAP_SP"]
COPY = os.path.join(SP, "head")
sys.path[:0] = [os.path.join(COPY, "src")]
import health_index  # noqa: E402
assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(COPY)), health_index.__file__
from health_index.deploy.filelock import LockBusy, file_lock  # noqa: E402

target = os.path.join(SP, "run", "lockprobe", "wd-x.building")
os.makedirs(os.path.dirname(target), exist_ok=True)
child_code = (
    "import sys,time; sys.path.insert(0, sys.argv[2]);"
    "from health_index.deploy.filelock import file_lock;"
    "cm=file_lock(sys.argv[1]); cm.__enter__(); print('held', flush=True); time.sleep(60)"
)
p = subprocess.Popen([sys.executable, "-I", "-c", child_code, target, os.path.join(COPY, "src")],
                     stdout=subprocess.PIPE, text=True)
print("child pid", p.pid)
assert p.stdout.readline().strip() == "held"
res = {}
try:
    with file_lock(target, blocking=False):
        res["while_alive"] = "acquired (UNEXPECTED)"
except LockBusy:
    res["while_alive"] = "LockBusy"
p.kill()  # Windows: TerminateProcess（模擬工作管理員結束工作）
p.wait(timeout=10)
time.sleep(0.2)
try:
    with file_lock(target, blocking=False):
        res["after_kill"] = "acquired"
except LockBusy:
    res["after_kill"] = "LockBusy (UNEXPECTED)"
print(res)
