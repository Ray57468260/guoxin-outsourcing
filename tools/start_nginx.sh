#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=common.sh
source "$ROOT/tools/common.sh"

NGINX_DIR="$ROOT/tools/nginx"
NGINX_CONF="$NGINX_DIR/nginx.conf"
NGINX_PID="$NGINX_DIR/nginx.pid"
BACKEND="127.0.0.1:8001"

install_nginx() {
  if command -v nginx >/dev/null 2>&1; then
    return 0
  fi
  echo "正在安装 Nginx..."
  if command -v dnf >/dev/null 2>&1; then
    if [[ "$(id -u)" -eq 0 ]]; then
      dnf install -y nginx
    elif command -v sudo >/dev/null 2>&1; then
      sudo dnf install -y nginx
    else
      echo "需要 root 权限安装 nginx。请执行：sudo dnf install -y nginx" >&2
      return 1
    fi
  elif command -v apt-get >/dev/null 2>&1; then
    if [[ "$(id -u)" -eq 0 ]]; then
      DEBIAN_FRONTEND=noninteractive apt-get update
      DEBIAN_FRONTEND=noninteractive apt-get install -y nginx
    elif command -v sudo >/dev/null 2>&1; then
      sudo DEBIAN_FRONTEND=noninteractive apt-get update
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y nginx
    else
      echo "需要 root 权限安装 nginx。请执行：sudo apt-get install -y nginx" >&2
      return 1
    fi
  else
    echo "未找到 nginx。请先安装发行版软件包 nginx。" >&2
    return 1
  fi
}

write_config() {
  mkdir -p "$NGINX_DIR/logs" "$NGINX_DIR/tmp"
  cat >"$NGINX_CONF" <<EOF
worker_processes 1;
error_log $NGINX_DIR/logs/error.log;
pid $NGINX_PID;
events {
    worker_connections 1024;
}
http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log $NGINX_DIR/logs/access.log;
    client_body_temp_path $NGINX_DIR/tmp/client_body;
    proxy_temp_path $NGINX_DIR/tmp/proxy;
    fastcgi_temp_path $NGINX_DIR/tmp/fastcgi;
    uwsgi_temp_path $NGINX_DIR/tmp/uwsgi;
    scgi_temp_path $NGINX_DIR/tmp/scgi;
    client_max_body_size 60m;
    server {
        listen 0.0.0.0:80;
        server_name _;
        location / {
            proxy_pass http://$BACKEND;
            proxy_http_version 1.1;
            proxy_set_header Host \$http_host;
            proxy_set_header X-Real-IP \$remote_addr;
            proxy_set_header X-Forwarded-For \$remote_addr;
            proxy_set_header X-Forwarded-Proto \$scheme;
            proxy_buffering off;
            proxy_cache off;
            proxy_read_timeout 180s;
            proxy_send_timeout 180s;
        }
    }
}
EOF
}

stop_distro_nginx() {
  if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet nginx 2>/dev/null; then
    systemctl disable --now nginx >/dev/null 2>&1 || systemctl stop nginx >/dev/null 2>&1 || true
  elif command -v service >/dev/null 2>&1 && service nginx status >/dev/null 2>&1; then
    service nginx stop >/dev/null 2>&1 || true
  fi
}

install_nginx
if [[ ! -f /etc/nginx/mime.types ]]; then
  echo "未找到 /etc/nginx/mime.types。请安装完整的 nginx 软件包。" >&2
  exit 1
fi
write_config
nginx -t -c "$NGINX_CONF" -p "$NGINX_DIR"
stop_distro_nginx
if [[ -f "$NGINX_PID" ]] && kill -0 "$(tr -d '[:space:]' <"$NGINX_PID")" 2>/dev/null; then
  nginx -s reload -c "$NGINX_CONF" -p "$NGINX_DIR"
  echo "Nginx 已重新加载。HTTP 80 转发到 $BACKEND。"
else
  nginx -c "$NGINX_CONF" -p "$NGINX_DIR"
  echo "Nginx 已启动。HTTP 80 转发到 $BACKEND。"
fi
