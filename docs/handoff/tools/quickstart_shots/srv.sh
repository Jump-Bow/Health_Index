#!/usr/bin/env bash
# 用法：srv.sh start [--code 程式資料夾] ；srv.sh stop ；srv.sh reset（清掉 WORK/rt/hi_data，下一次從空的工作區開始）
# 伺服器紀錄在 WORK/logs/server.txt（第一行 PID）；只停自己開的那個 PID。
source "$(cd "$(dirname "$0")" && pwd)/env.sh" || exit 2
cmd="$1"; shift
case "$cmd" in
  start)
    if netstat -ano | grep LISTENING | grep -q ":$PORT "; then echo "port $PORT already in use"; exit 1; fi
    nohup "$PY" "$G/serve.py" --port "$PORT" --work "$WORK_W" --repo "$REPO_W" "$@" > "$WORK/logs/server.txt" 2>&1 &
    for i in $(seq 1 240); do
      if grep -q "Running on\|Traceback\|AssertionError" "$WORK/logs/server.txt" 2>/dev/null; then break; fi
      sleep 0.5
    done
    head -1 "$WORK/logs/server.txt" | cut -c1-12
    if grep -q "Traceback" "$WORK/logs/server.txt"; then grep -n -A3 "Traceback" "$WORK/logs/server.txt" | tail -8; exit 1; fi
    netstat -ano | grep LISTENING | grep ":$PORT " || { echo "server not listening"; exit 1; }
    ;;
  stop)
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$G_W\\stop.ps1" -what server -work "$WORK_W"
    ;;
  reset)
    rm -rf "$WORK/rt/hi_data"; echo "rt/hi_data removed"
    ;;
  *) echo "usage: srv.sh start|stop|reset"; exit 2;;
esac
