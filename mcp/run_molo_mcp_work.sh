#!/bin/sh
# 工位远程受限 SSH 专用入口：固定绝对路径与白名单环境变量，强制 MOLO_FORCE_SCOPE=work，忽略 SSH_ORIGINAL_COMMAND。
set -eu
unset SSH_ORIGINAL_COMMAND
export HOME="~"
export PATH="/usr/bin:/bin"
export MOLO_HOME="~/.molo"
export MOLO_MATCH_OTHER="0.48"
export MOLO_FORCE_SCOPE="work"
exec ~/.molo/mcp-venv/bin/python -B ~/Projects/Molo/mcp/molo_mcp.py
