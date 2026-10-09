"""變異測試範例（P1 各批使用）：在 <本檔所在資料夾>/<變異名>/src 放一份「故意改壞」的程式複本，
再以 -o pythonpath=<複本>/src（正斜線）跑指定測試；測試失敗＝變異被抓到（CAUGHT）。
用法：MUT_TEST=tests/test_xxx.py python run_mut_example.py <變異名1> <變異名2> …；REPO 改成你的 repo 路徑。
pyproject 的 pytest pythonpath 會把 repo 的 src 放最前面，所以一定要用 -o 覆寫，否則載入的是 repo 原程式、變異假性存活。"""

import os
import re
import subprocess
import sys

M = os.path.dirname(os.path.abspath(__file__))
REPO = r"D:\奇美\PIMS資料分析"
names = sys.argv[1:] or ["delete_race", "busy", "ackby", "tz"]
test = os.environ.get("MUT_TEST", "tests/test_incident_lifecycle.py")
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
for name in names:
    src = os.path.join(M, name, "src").replace(os.sep, "/")
    env["PYTHONPATH"] = src + ";."
    r = subprocess.run([os.path.join(REPO, ".venv", "Scripts", "python.exe"), "-m", "pytest", "-p", "no:cacheprovider",
                        "-q", "-o", f"pythonpath={src} .", test],
                       capture_output=True, text=True, env=env, encoding="utf-8", errors="replace", cwd=REPO)
    fails = re.findall(r"FAILED (\S+)", r.stdout)
    last = [line for line in r.stdout.splitlines() if "passed" in line or "failed" in line][-1:]
    print(name, "->", "CAUGHT" if r.returncode else "SURVIVED", [f.split("::")[-1] for f in fails], last)
