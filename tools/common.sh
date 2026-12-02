# 供项目根目录和 tools 下的脚本 source。调用前须设置 ROOT。

if [[ -z "${ROOT:-}" ]]; then
  echo "内部错误：未设置 ROOT。" >&2
  return 1 2>/dev/null || exit 1
fi

GUOXIN_WINDOWS=0
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) GUOXIN_WINDOWS=1 ;;
esac
APP_PYTHON="$ROOT/backend/.venv/bin/python"
if [[ "$GUOXIN_WINDOWS" == 1 ]]; then
  APP_PYTHON="$ROOT/backend/.venv/Scripts/python.exe"
  export PYTHONUTF8=1
fi
RUN_DIR="$ROOT/backend/run"
LOG_DIR="$ROOT/backend/logs"
REDIS_DIR="$ROOT/tools/redis"

guoxin_source_env() {
  local file="$ROOT/linux_env.sh"
  if [[ ! -f "$file" ]]; then
    if [[ ! -f "$ROOT/linux_env.example.sh" ]]; then
      echo "缺少 linux_env.sh。" >&2
      return 1
    fi
    cp "$ROOT/linux_env.example.sh" "$file"
    chmod 600 "$file"
    echo "已生成 linux_env.sh。请填写变量后再启动。" >&2
  fi
  set -a
  # shellcheck disable=SC1091
  source "$file"
  set +a
}

guoxin_require_python() {
  if [[ ! -x "$APP_PYTHON" ]]; then
    echo "未找到后端虚拟环境。请先运行 ./setup.sh。" >&2
    return 1
  fi
}

guoxin_redis_open() {
  "$APP_PYTHON" -c 'import socket; s=socket.create_connection(("127.0.0.1",6379),2); s.close()' >/dev/null 2>&1
}

guoxin_ensure_redis() {
  if guoxin_redis_open; then
    return 0
  fi
  if ! command -v redis-server >/dev/null 2>&1; then
    "$ROOT/tools/install_redis.sh"
  fi
  mkdir -p "$REDIS_DIR/data"
  redis-server \
    --daemonize yes \
    --bind 127.0.0.1 \
    --port 6379 \
    --protected-mode yes \
    --dir "$REDIS_DIR/data" \
    --pidfile "$REDIS_DIR/redis.pid" \
    --logfile "$REDIS_DIR/redis.log" \
    --dbfilename dump.rdb
  local attempt
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if guoxin_redis_open; then
      return 0
    fi
    sleep 0.3
  done
  echo "Redis 未能在 127.0.0.1:6379 启动。请查看 $REDIS_DIR/redis.log。" >&2
  return 1
}

guoxin_pid_alive() {
  local pidfile="$1"
  [[ -f "$pidfile" ]] || return 1
  if [[ "$GUOXIN_WINDOWS" == 1 ]]; then
    guoxin_windows_process status "$pidfile"
    return $?
  fi
  local pid
  pid="$(tr -d '[:space:]' <"$pidfile")"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

# Git Bash 的 $! 不是持久可用的 Windows PID。记录原生 PID 和创建时间，
# 停止时核验身份，避免残留 PID 文件误杀被系统复用编号的其他进程。
guoxin_windows_process() {
  "$APP_PYTHON" - "$@" <<'PY'
import ctypes
import json
import os
import shutil
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

action, filename, *arguments = sys.argv[1:]
pidfile = Path(filename)
identity_file = Path(filename + ".json")
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]

def process_identity(pid):
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        return None, None
    times = [wintypes.FILETIME() for _ in range(4)]
    if kernel.WaitForSingleObject(handle, 0) != 258 or not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
        kernel.CloseHandle(handle)
        return None, None
    return handle, (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime

def recorded_process():
    try:
        pid = int(pidfile.read_text().strip())
        recorded = json.loads(identity_file.read_text())
        if pid <= 0 or recorded["pid"] != pid:
            return None, None
        handle, created = process_identity(pid)
        if handle and created == recorded["created"]:
            return handle, pid
        if handle:
            kernel.CloseHandle(handle)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, None

handle, pid = recorded_process()
if action == "status":
    if handle:
        kernel.CloseHandle(handle)
    sys.exit(0 if handle else 1)
if action == "stop":
    if handle:
        try:
            subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                "/PID", str(pid), "/T", "/F"], check=True, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        finally:
            kernel.CloseHandle(handle)
    pidfile.unlink(missing_ok=True)
    identity_file.unlink(missing_ok=True)
elif action == "start":
    if handle:
        kernel.CloseHandle(handle)
        sys.exit(0)
    workdir, logfile, *command = arguments
    executable = shutil.which(command[0]) or command[0]
    command[0] = executable
    if Path(executable).suffix.lower() in (".cmd", ".bat"):
        command = [os.environ["COMSPEC"], "/d", "/s", "/c", subprocess.list2cmdline(command)]
    with open(logfile, "ab", buffering=0) as log:
        process = subprocess.Popen(command, cwd=workdir, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, close_fds=True,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    handle, created = process_identity(process.pid)
    if not handle:
        sys.exit("后台进程启动失败，请检查日志。")
    kernel.CloseHandle(handle)
    identity_file.write_text(json.dumps({"pid": process.pid, "created": created}), encoding="utf-8")
    pidfile.write_text(str(process.pid) + "\n", encoding="ascii")
else:
    sys.exit("未知进程操作。")
PY
}

guoxin_start_bg() {
  local name="$1"
  local workdir="$2"
  shift 2
  mkdir -p "$RUN_DIR" "$LOG_DIR"
  local pidfile="$RUN_DIR/$name.pid"
  if guoxin_pid_alive "$pidfile"; then
    echo "$name 已在运行。"
    return 0
  fi
  if [[ "$GUOXIN_WINDOWS" == 1 ]]; then
    guoxin_windows_process start "$pidfile" "$workdir" "$LOG_DIR/$name.log" "$@"
    echo "已启动 $name。"
    return 0
  fi
  rm -f "$pidfile"
  (
    cd "$workdir" || exit 1
    exec nohup "$@"
  ) >>"$LOG_DIR/$name.log" 2>&1 < /dev/null &
  echo $! >"$pidfile"
  echo "已启动 $name。"
}

guoxin_stop_bg() {
  local name="$1"
  local pidfile="$RUN_DIR/$name.pid"
  if [[ ! -f "$pidfile" ]]; then
    return 0
  fi
  if [[ "$GUOXIN_WINDOWS" == 1 ]]; then
    guoxin_windows_process stop "$pidfile"
    echo "已停止 $name。"
    return 0
  fi
  local pid
  pid="$(tr -d '[:space:]' <"$pidfile" || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    local attempt
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pidfile"
  echo "已停止 $name。"
}

guoxin_web_port_open() {
  "$APP_PYTHON" -c 'import socket; s=socket.create_connection(("127.0.0.1",8001),1); s.close()' >/dev/null 2>&1
}

guoxin_wait_web() {
  local attempt
  for attempt in {1..30}; do
    if ! guoxin_pid_alive "$RUN_DIR/web.pid"; then
      break
    fi
    if "$APP_PYTHON" -c 'import urllib.request; r=urllib.request.urlopen("http://127.0.0.1:8001/",timeout=1); raise SystemExit(0 if r.status == 200 else 1)' >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "网站未就绪，请检查 $LOG_DIR/web.log。" >&2
  return 1
}

guoxin_stop_redis() {
  local pidfile="$REDIS_DIR/redis.pid"
  [[ -f "$pidfile" ]] || return 0
  local pid
  pid="$(tr -d '[:space:]' <"$pidfile" || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    local attempt
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
    echo "已停止本项目启动的 Redis。"
  fi
  rm -f "$pidfile"
}

guoxin_open_browser() {
  local url="$1"
  if [[ -n "${GUOXIN_PLAT_NO_BROWSER+x}" || -n "${CONTRACT_LEDGER_NO_BROWSER+x}" ]]; then
    return 0
  fi
  if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    return 0
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 || true
  fi
}
