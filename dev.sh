#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tools/common.sh
source "$ROOT/tools/common.sh"
cd "$ROOT"

if [[ ! -x "$APP_PYTHON" || ! -d "$ROOT/frontend/node_modules" ]]; then
  "$ROOT/setup.sh"
fi

guoxin_source_env
(cd "$ROOT/backend" && "$APP_PYTHON" manage.py migrate)
"$ROOT/tools/start_scheduler.sh"
guoxin_start_bg django "$ROOT/backend" "$APP_PYTHON" manage.py runserver 127.0.0.1:8001
guoxin_start_bg vite "$ROOT/frontend" npm run dev
guoxin_open_browser "http://127.0.0.1:5174"

echo "开发服务已在后台启动。"
echo "前端 http://127.0.0.1:5174"
echo "API  http://127.0.0.1:8001/api/"
echo "日志目录 $LOG_DIR"
echo "停止请执行 ./tools/stop.sh"
