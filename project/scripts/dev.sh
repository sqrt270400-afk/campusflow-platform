#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
BACKEND_MAIN="$BACKEND_DIR/app/main.py"
REQUIREMENTS="$BACKEND_DIR/requirements.txt"
FRONTEND_PACKAGE="$FRONTEND_DIR/package.json"
VENV_DIR="$ROOT/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"
VITE_BIN="$FRONTEND_DIR/node_modules/vite/bin/vite.js"
ENV_FILE="$ROOT/.env"
SKIP_INSTALL=0

if [[ "${1:-}" == "--skip-install" ]]; then
  SKIP_INSTALL=1
elif [[ $# -gt 0 ]]; then
  printf '用法：bash scripts/dev.sh [--skip-install]\n' >&2
  exit 2
fi

for required in "$BACKEND_MAIN" "$REQUIREMENTS" "$FRONTEND_PACKAGE"; do
  if [[ ! -f "$required" ]]; then
    printf '缺少实际启动文件：%s\n' "$required" >&2
    exit 1
  fi
done

for command_name in python node npm; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    printf '未找到命令：%s\n' "$command_name" >&2
    exit 1
  fi
done

if [[ -f "$ENV_FILE" ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "${line//[[:space:]]/}" || "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" == *"="* ]] || continue
    key="${line%%=*}"
    value="${line#*=}"
    key="${key//[[:space:]]/}"
    value="${value#"${value%%[![:space:]]*}"}"
    value="${value%"${value##*[![:space:]]}"}"
    if [[ ${#value} -ge 2 && (("$value" == \"*\" ) || ("$value" == \'*\' )) ]]; then
      value="${value:1:${#value}-2}"
    fi
    if [[ "$key" =~ ^(CF_[A-Za-z0-9_]+|VITE_[A-Za-z0-9_]+)$ ]]; then
      export "$key=$value"
    fi
  done < "$ENV_FILE"
fi

ENVIRONMENT_KIND="${CF_ENVIRONMENT:-DEV}"
ENVIRONMENT_KIND="${ENVIRONMENT_KIND^^}"
DEMO_PASSWORD="${CF_DEMO_PASSWORD:-}"
if [[ "$ENVIRONMENT_KIND" == "DEV" || "$ENVIRONMENT_KIND" == "TEST" ]]; then
  if [[ -z "$DEMO_PASSWORD" || ${#DEMO_PASSWORD} -lt 12 ]]; then
    printf 'DEV/TEST 启动前必须在 .env 或进程环境中设置 CF_DEMO_PASSWORD，长度不少于 12 个字符；请勿将实际密码写入脚本或仓库。\n' >&2
    exit 1
  fi
fi

if [[ ! -x "$VENV_PYTHON" ]]; then
  python -m venv "$VENV_DIR"
fi

if [[ "$SKIP_INSTALL" -eq 0 ]]; then
  "$VENV_PYTHON" -m pip install -r "$REQUIREMENTS"
  npm --prefix "$FRONTEND_DIR" ci
fi

if [[ ! -f "$VITE_BIN" ]]; then
  printf '缺少 Vite 入口，请先安装前端依赖：%s\n' "$VITE_BIN" >&2
  exit 1
fi

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  status=$?
  trap - EXIT INT TERM
  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    if [[ -n "$pid" ]]; then
      wait "$pid" 2>/dev/null || true
    fi
  done
  exit "$status"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(
  cd "$BACKEND_DIR"
  if [[ "$ENVIRONMENT_KIND" == "DEV" ]]; then
    exec "$VENV_PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir app
  fi
  exec "$VENV_PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
) &
BACKEND_PID=$!

(
  cd "$FRONTEND_DIR"
  exec node "$VITE_BIN"
) &
FRONTEND_PID=$!

printf 'CampusFlow 后端：http://127.0.0.1:8000/api/health\n'
printf 'CampusFlow 前端：http://127.0.0.1:5173 或 http://[::1]:5173\n'
printf '停止：在当前终端按 Ctrl+C，脚本将尝试结束后端 PID %s 和前端 PID %s。\n' "$BACKEND_PID" "$FRONTEND_PID"

set +e
wait -n "$BACKEND_PID" "$FRONTEND_PID"
STATUS=$?
set -e
exit "$STATUS"
