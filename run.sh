#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tools/common.sh
source "$ROOT/tools/common.sh"
cd "$ROOT"

action="start"
force_build=0
for arg in "$@"; do
  case "$arg" in
    -h|--help)
      echo "用法：bash run.sh [start|stop|restart|status] [--build]"
      echo "start（默认）：优先复用已构建的 frontend/dist，迁移数据库并后台启动本地网站。"
      echo "stop / restart / status：停止、重启、查看本地网站状态。"
      echo "--build：强制重新执行前端构建（npm run build）。"
      exit 0 ;;
    start|stop|restart|status) action="$arg" ;;
    --build) force_build=1 ;;
    *) echo "未知操作：$arg。请运行 bash run.sh --help。" >&2; exit 2 ;;
  esac
done
if [[ "$action" == stop ]]; then
  bash "$ROOT/tools/stop.sh" web
  exit 0
fi
if [[ "$action" == status ]]; then
  if guoxin_pid_alive "$RUN_DIR/web.pid" && guoxin_web_port_open; then
    echo "本地网站运行中：http://127.0.0.1:8001/（PID $(cat "$RUN_DIR/web.pid")）"
    exit 0
  fi
  echo "本地网站未运行。启动请执行 bash run.sh。"
  exit 1
fi

need_build=0
if [[ "$force_build" == 1 || ! -f "$ROOT/frontend/dist/index.html" ]]; then
  need_build=1
fi

if [[ ! -x "$APP_PYTHON" || ( "$need_build" == 1 && ! -d "$ROOT/frontend/node_modules" ) ]]; then
  if [[ "$GUOXIN_WINDOWS" == 1 ]]; then
    echo "缺少依赖。请先创建 backend/.venv 并安装 backend/requirements.txt，如需构建前端请在 frontend 目录执行 npm ci。" >&2
    exit 1
  fi
  echo "依赖尚未安装，开始执行 ./setup.sh..."
  bash "$ROOT/setup.sh"
fi

guoxin_source_env
scheduler_was_running=0
if [[ "$action" == restart ]]; then
  if guoxin_pid_alive "$RUN_DIR/celery-pdf.pid" || guoxin_pid_alive "$RUN_DIR/celery-beat.pid"; then
    scheduler_was_running=1
  fi
  bash "$ROOT/tools/stop.sh" web
fi
if guoxin_pid_alive "$RUN_DIR/web.pid"; then
  guoxin_wait_web
  echo "本地网站已在运行：http://127.0.0.1:8001/。重启请执行 bash run.sh restart（如需重编前端加 --build）。"
  exit 0
fi
if guoxin_web_port_open; then
  echo "127.0.0.1:8001 已被其他进程占用，请先停止原进程；未终止任何未知进程。" >&2
  exit 1
fi

if [[ "$need_build" == 1 ]]; then
  echo "[1/5] 构建前端..."
  (cd "$ROOT/frontend" && npm run build)
else
  echo "[1/5] 复用已构建的前端产物 frontend/dist..."
fi

echo "[2/5] 更新数据库..."
(cd "$ROOT/backend" && "$APP_PYTHON" manage.py migrate)

echo "[3/5] 确认管理员账号..."
(cd "$ROOT/backend" && "$APP_PYTHON" manage.py ensure_admin)

echo "[4/5] 后台启动本地网站..."
guoxin_start_bg web "$ROOT/backend" "$APP_PYTHON" manage.py runserver --noreload 127.0.0.1:8001
if ! guoxin_wait_web; then
  guoxin_stop_bg web
  exit 1
fi

echo "[5/5] 重启 Nginx..."
if [[ "$(id -u)" -eq 0 ]]; then
  bash "$ROOT/tools/start_nginx.sh"
elif command -v sudo >/dev/null 2>&1; then
  sudo bash "$ROOT/tools/start_nginx.sh" || echo "警告：Nginx 重启失败，可手动执行 sudo bash tools/start_nginx.sh。" >&2
else
  bash "$ROOT/tools/start_nginx.sh" || echo "警告：Nginx 重启失败，请使用 root 权限执行 bash tools/start_nginx.sh。" >&2
fi

if [[ "$scheduler_was_running" == 1 ]]; then
  echo "检测到 Celery 调度进程在运行，正在同步重启..."
  bash "$ROOT/tools/start_scheduler.sh" restart
fi

echo "本地网站已就绪：http://127.0.0.1:8001/"
echo "日志：$LOG_DIR/web.log；PID：$RUN_DIR/web.pid"
echo "停止：bash run.sh stop；重启：bash run.sh restart；状态：bash run.sh status"
guoxin_open_browser "http://127.0.0.1:8001/"
