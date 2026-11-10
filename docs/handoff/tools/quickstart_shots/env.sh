# 共用的路徑（其他 .sh 會 source 這一支）。工具本身（這個資料夾）只放腳本與註記；跑出來的東西一律放在工作資料夾 WORK，不寫進 repo。
#   G     ＝這個資料夾（腳本、annotations.json、原稿、組檔腳本）
#   REPO  ＝repo 根目錄（預設：G 往上 4 層，也就是放在 docs/handoff/tools/quickstart_shots 時的 repo；可用環境變數 REPO 改）
#   WORK  ＝工作資料夾（預設：系統暫存資料夾底下的 quickstart_shots_work；可用環境變數 QS_WORK 改；不可以在 repo 裡面）。
#           程式快照 code、練習資料 sim 與 rt/pi、伺服器的工作區 rt/hi_data、Edge 的 edge_profile、截圖 shots、紀錄 logs 都在這裡
#   PY    ＝repo 的 venv python（可用環境變數 PY 改）
#   PORT  ＝伺服器的 port（預設 8921；可用環境變數 PORT 改）
G="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-$(cd "$G/../../../.." && pwd)}"
WORK="${QS_WORK:-${TEMP:-${TMP:-/tmp}}/quickstart_shots_work}"
if command -v cygpath >/dev/null 2>&1; then WORK="$(cygpath -u -a "$WORK")"; else case "$WORK" in /*) ;; *) WORK="$PWD/$WORK";; esac; fi
case "${WORK%/}/" in "$REPO"/*) echo "WORK 不可以在 repo 裡面：$WORK"; exit 2;; esac   # 先檢查、再建資料夾
mkdir -p "$WORK/logs"
WORK="$(cd "$WORK" && pwd)"
case "$WORK/" in "$REPO"/*) echo "WORK 不可以在 repo 裡面：$WORK"; exit 2;; esac
PY="${PY:-$REPO/.venv/Scripts/python.exe}"
PORT="${PORT:-8921}"
# 給 Windows 程式（node、python、powershell）用的寫法
if command -v cygpath >/dev/null 2>&1; then
  WORK_W="$(cygpath -w "$WORK")"; REPO_W="$(cygpath -w "$REPO")"; G_W="$(cygpath -w "$G")"
else
  WORK_W="$WORK"; REPO_W="$REPO"; G_W="$G"
fi
export QS_WORK="$WORK_W" QS_REPO="$REPO_W" PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8
