#!/usr/bin/env bash
# 一行重跑：bash run_all.sh [--code 程式資料夾] [shoot.mjs 的參數，例如 --no-marks]
#   1. 清掉 WORK/rt/hi_data（每次從空的工作區開始，資料版本、模型 v1、驗證次數才會和上次一樣）
#   2. 起伺服器（serve.py；--code 預設＝WORK/code，先用 snapshot.sh 換成要截的程式）
#   3. node tool/shoot.mjs 走流程截圖 → WORK/shots
#   4. 停伺服器（只停自己的 PID）；Edge 由 shoot.mjs 自己關、再清殘留
source "$(cd "$(dirname "$0")" && pwd)/env.sh" || exit 2
CODE_ARGS=()
SHOOT_ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --code) CODE_ARGS=(--code "$2"); shift 2;;
    *) SHOOT_ARGS+=("$1"); shift;;
  esac
done
for f in "$WORK/rt/pi/L1_2025-02/converted/wide_20250203_20250612.csv" "$WORK/rt/pi/L1_2025-06/converted/wide_20250613_20251020.csv" "$WORK/sim/lab_sim/units_L1.csv"; do
  [ -f "$f" ] || { echo "缺練習資料：$f（先跑 make_data.sh）"; exit 1; }
done
if [ ${#CODE_ARGS[@]} -eq 0 ] && [ ! -d "$WORK/code/frontend" ]; then echo "缺程式快照：$WORK/code（先跑 snapshot.sh）"; exit 1; fi
"$G/srv.sh" reset
"$G/srv.sh" start "${CODE_ARGS[@]}" || { "$G/srv.sh" stop; exit 1; }
node "$G/tool/shoot.mjs" --work "$WORK_W" --base "http://127.0.0.1:$PORT" "${SHOOT_ARGS[@]}"
rc=$?
"$G/srv.sh" stop
grep -c "Traceback" "$WORK/logs/server.txt" | sed 's/^/server Traceback: /'
exit $rc
