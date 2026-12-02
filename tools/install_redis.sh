#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

if command -v redis-server >/dev/null 2>&1; then
  echo "已安装 redis-server：$(command -v redis-server)"
  exit 0
fi

echo "正在安装 Redis..."
if command -v apt-get >/dev/null 2>&1; then
  if [[ "$(id -u)" -eq 0 ]]; then
    apt-get update
    apt-get install -y redis-server
  elif command -v sudo >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y redis-server
  else
    echo "需要 root 权限安装 redis-server。请执行：sudo apt-get install -y redis-server" >&2
    exit 1
  fi
elif command -v dnf >/dev/null 2>&1; then
  if [[ "$(id -u)" -eq 0 ]]; then
    dnf install -y redis
  elif command -v sudo >/dev/null 2>&1; then
    sudo dnf install -y redis
  else
    echo "需要 root 权限安装 redis。请执行：sudo dnf install -y redis" >&2
    exit 1
  fi
else
  echo "未找到 redis-server。请先安装发行版软件包 redis-server。" >&2
  exit 1
fi

if ! command -v redis-server >/dev/null 2>&1; then
  echo "安装结束，但仍未找到 redis-server。" >&2
  exit 1
fi
echo "Redis 已安装：$(command -v redis-server)"
