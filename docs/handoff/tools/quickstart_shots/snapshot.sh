#!/usr/bin/env bash
# 把 repo 工作樹的 src/、frontend/、data/tep 複製成 WORK/code（伺服器跑這份快照，不跑 repo 本身）。
# 換程式之後：bash snapshot.sh && bash run_all.sh
# 只讀 repo；複製（不是連結），不含 __pycache__。
source "$(cd "$(dirname "$0")" && pwd)/env.sh" || exit 2
set -e
rm -rf "$WORK/code"; mkdir -p "$WORK/code"
( cd "$REPO" && tar --exclude='__pycache__' --exclude='*.pyc' -cf - src frontend data/tep ) | tar -xf - -C "$WORK/code"
( cd "$REPO" && echo "HEAD $(git rev-parse --short HEAD)  git-diff-sha16 $(git diff | sha256sum | cut -c1-16)  $(git status --short | wc -l) changed  $(date '+%F %T')" ) | tee "$WORK/logs/code_snapshot.txt"
( cd "$WORK/code" && find . -type f | sort | xargs sha256sum ) > "$WORK/logs/code_snapshot_sha.txt"
wc -l < "$WORK/logs/code_snapshot_sha.txt" | sed 's/^/files: /'
