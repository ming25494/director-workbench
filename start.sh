#!/bin/bash
# 独立编导工作台启动器（默认 127.0.0.1:8767）
set -e
cd "$(dirname "$0")"

PORT="${1:-${DIRECTOR_PORT:-8767}}"
export DIRECTOR_PORT="$PORT"

PY="${DIRECTOR_PYTHON:-/usr/bin/python3}"
[ -x "$PY" ] || PY=python3

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "端口 $PORT 已被占用："
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | tail -2
  echo "换一个端口：./start.sh 8768"
  exit 1
fi

echo "启动独立编导工作台 → http://127.0.0.1:$PORT/"
exec "$PY" -m backend.server
