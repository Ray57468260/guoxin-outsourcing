#!/bin/sh
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tools/common.sh
source "$ROOT/tools/common.sh"
cd "$ROOT"
guoxin_source_env

echo "[1/6] 检查 Python..."
PYTHON_BIN=""
for candidate in python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    PYTHON_BIN="$candidate"
    break
  fi
done
if [[ -z "$PYTHON_BIN" ]]; then
  echo "需要 Python 3.11 或更高版本。请安装 python3.11 后再运行 ./setup.sh。" >&2
  exit 1
fi

echo "[2/6] 创建虚拟环境并安装后端依赖..."
if [[ ! -x "$APP_PYTHON" ]]; then
  "$PYTHON_BIN" -m venv "$ROOT/backend/.venv"
fi
"$APP_PYTHON" -m pip install --upgrade pip
"$APP_PYTHON" -m pip install -r "$ROOT/backend/requirements.txt"

echo "[3/6] 检查 Node.js 并安装前端依赖..."
if ! command -v npm >/dev/null 2>&1; then
  echo "未找到 Node.js 和 npm。请安装 Node.js 20 或更高版本后重新运行 ./setup.sh。" >&2
  exit 1
fi
if ! node -e 'const major=Number(process.versions.node.split(".")[0]); process.exit(major>=20?0:1)'; then
  echo "需要 Node.js 20 或更高版本。" >&2
  exit 1
fi
(cd "$ROOT/frontend" && npm install)

echo "[4/6] 初始化 SQLite 数据库..."
(cd "$ROOT/backend" && "$APP_PYTHON" manage.py migrate)

echo "[5/6] 安装 Redis..."
"$ROOT/tools/install_redis.sh"

echo "[6/6] 安装 Nginx..."
if ! command -v nginx >/dev/null 2>&1; then
  if command -v dnf >/dev/null 2>&1; then
    if [[ "$(id -u)" -eq 0 ]]; then
      dnf install -y nginx
    elif command -v sudo >/dev/null 2>&1; then
      sudo dnf install -y nginx
    else
      echo "需要 root 权限安装 nginx，请手动执行：sudo dnf install -y nginx" >&2
    fi
  elif command -v apt-get >/dev/null 2>&1; then
    if [[ "$(id -u)" -eq 0 ]]; then
      DEBIAN_FRONTEND=noninteractive apt-get update
      DEBIAN_FRONTEND=noninteractive apt-get install -y nginx
    elif command -v sudo >/dev/null 2>&1; then
      sudo DEBIAN_FRONTEND=noninteractive apt-get update
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y nginx
    else
      echo "需要 root 权限安装 nginx，请手动执行：sudo apt-get install -y nginx" >&2
    fi
  else
    echo "未找到 nginx，请先使用系统包管理器安装 nginx。" >&2
  fi
fi

echo
echo "安装完成。运行 ./run.sh 启动系统。"
