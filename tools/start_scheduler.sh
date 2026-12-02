#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=common.sh
source "$ROOT/tools/common.sh"

action="${1:-restart}"
case "$action" in
  start|restart) ;;
  stop)
    guoxin_stop_bg celery-pdf
    guoxin_stop_bg celery-beat
    exit 0 ;;
  status)
    ok=0
    for svc in celery-pdf celery-beat; do
      if guoxin_pid_alive "$RUN_DIR/$svc.pid"; then
        echo "$svc 运行中（PID $(tr -d '[:space:]' <"$RUN_DIR/$svc.pid")）。"
      else
        echo "$svc 未运行。"
        ok=1
      fi
    done
    exit "$ok" ;;
  *)
    echo "用法：bash tools/start_scheduler.sh [start|restart|stop|status]" >&2
    exit 2 ;;
esac

guoxin_require_python
guoxin_source_env

if ! "$APP_PYTHON" -c 'import celery, kombu.transport.redis' >/dev/null 2>&1; then
  echo "正在安装 Celery 和 Redis 队列依赖..."
  "$APP_PYTHON" -m pip install -r "$ROOT/backend/requirements.txt"
fi

guoxin_ensure_redis

for svc in celery-pdf celery-beat; do
  if [[ -f "$RUN_DIR/$svc.pid" ]]; then
    guoxin_stop_bg "$svc"
  fi
done

echo "启动 Celery PDF 识别 worker 与 beat（委外管理平台）。"
# threads 池在导入 PyMuPDF 后不再 fork。worker 与 beat 保持独立进程。
guoxin_start_bg celery-pdf "$ROOT/backend" \
  "$APP_PYTHON" -m celery -A guoxin_plat worker --pool=threads -c 1 -Q pdf_import -n "pdf@%h" --loglevel=INFO
guoxin_start_bg celery-beat "$ROOT/backend" \
  "$APP_PYTHON" -m celery -A guoxin_plat beat --loglevel=INFO
