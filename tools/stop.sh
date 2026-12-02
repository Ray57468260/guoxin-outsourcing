#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=common.sh
source "$ROOT/tools/common.sh"

case "${1:-all}" in
  web)
    guoxin_stop_bg web
    echo "本地网站已停止。"
    exit 0 ;;
  all) ;;
  *) echo "用法：bash tools/stop.sh [web|all]" >&2; exit 2 ;;
esac

guoxin_stop_nginx() {
  local pidfile="$ROOT/tools/nginx/nginx.pid"
  local conf="$ROOT/tools/nginx/nginx.conf"
  if [[ ! -f "$pidfile" ]]; then
    return 0
  fi
  if [[ -f "$conf" ]] && command -v nginx >/dev/null 2>&1; then
    nginx -s quit -c "$conf" -p "$ROOT/tools/nginx" >/dev/null 2>&1 || true
  fi
  local pid
  pid="$(tr -d '[:space:]' <"$pidfile" || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
  echo "已停止 Nginx。"
}

guoxin_stop_nginx
guoxin_stop_bg web
guoxin_stop_bg django
guoxin_stop_bg vite
guoxin_stop_bg celery-pdf
guoxin_stop_bg celery-beat
guoxin_stop_redis
echo "网站、调度和开发进程已停止。"
