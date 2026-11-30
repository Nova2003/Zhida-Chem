#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ]; then
  echo '请按 README.md 的安装命令创建项目虚拟环境。' >&2
  exit 2
fi
exec .venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8721 --workers 1 --no-access-log
