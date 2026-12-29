#!/bin/sh
# 工位远程受限 SSH 专用入口：固定脚本绝对路径与白名单环境变量，强制 MOLO_FORCE_SCOPE=work，忽略 SSH_ORIGINAL_COMMAND。
set -eu
unset SSH_ORIGINAL_COMMAND
export PATH="/usr/bin:/bin"

USER_HOME="${HOME:-}"
if [ -z "$USER_HOME" ] || [ ! -d "$USER_HOME/.molo" ]; then
  echo "Molo home directory not found" >&2
  exit 1
fi

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"
PY_BIN="$USER_HOME/.molo/mcp-venv/bin/python"
if [ ! -x "$PY_BIN" ]; then
  echo "Molo MCP python not found: $PY_BIN" >&2
  exit 1
fi

export HOME="$USER_HOME"
export MOLO_HOME="$USER_HOME/.molo"
export MOLO_MATCH_OTHER="0.48"
export MOLO_FORCE_SCOPE="work"
exec "$PY_BIN" -B "$SCRIPT_DIR/molo_mcp.py"
