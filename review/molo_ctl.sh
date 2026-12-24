#!/usr/bin/env bash
# Molo 默录 · macOS 后台服务统一管理脚本（ASR + Server + 自动复盘）
# 用法：
#   ./review/molo_ctl.sh start      # 安装并启动 local.molo.{asr,server,review}
#   ./review/molo_ctl.sh stop       # 停止全部 Molo 后台服务
#   ./review/molo_ctl.sh restart    # 重启全部服务
#   ./review/molo_ctl.sh status     # 查看服务健康、转写队列与最新复盘日志
#   ./review/molo_ctl.sh run-now    # 立即触发一次自动复盘巡检
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MOLO_HOME="${MOLO_HOME:-$HOME/.molo}"
MOLO_DATA="${MOLO_DATA:-$MOLO_HOME/data}"
if [ -z "${MOLO_MODELS:-}" ]; then
  if [ -d "$MOLO_HOME/models" ]; then
    MOLO_MODELS="$MOLO_HOME/models"
  else
    MOLO_MODELS="$REPO_ROOT/models"
  fi
fi
MOLO_REVIEW_CONFIG="${MOLO_REVIEW_CONFIG:-$MOLO_HOME/review/config.json}"
PYTHON_BIN="${PYTHON_BIN:-$REPO_ROOT/.venv/bin/python}"
LAUNCH_DIR="$HOME/Library/LaunchAgents"
UID_NUM="$(id -u)"

LABELS=(
  "local.molo.asr"
  "local.molo.server"
  "local.molo.review"
)

write_plists() {
  mkdir -p "$LAUNCH_DIR" "$MOLO_DATA/logs" "$MOLO_HOME/review/state" "$MOLO_HOME/review/output" "$MOLO_HOME/bin"

  cat > "$LAUNCH_DIR/local.molo.asr.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.molo.asr</string>
  <key>ProgramArguments</key><array>
    <string>$PYTHON_BIN</string>
    <string>-u</string>
    <string>$REPO_ROOT/asr/server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO_ROOT</string>
  <key>Nice</key><integer>10</integer>
  <key>EnvironmentVariables</key><dict>
    <key>ASR_IDLE_S</key><string>300</string>
    <key>MOLO_HOME</key><string>$MOLO_HOME</string>
    <key>MOLO_DATA</key><string>$MOLO_DATA</string>
    <key>MOLO_MODELS</key><string>$MOLO_MODELS</string>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$MOLO_DATA/logs/asr.log</string>
  <key>StandardErrorPath</key><string>$MOLO_DATA/logs/asr.log</string>
</dict></plist>
EOF

  cat > "$LAUNCH_DIR/local.molo.server.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.molo.server</string>
  <key>ProgramArguments</key><array>
    <string>$PYTHON_BIN</string>
    <string>-u</string>
    <string>$REPO_ROOT/server/molo_server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO_ROOT</string>
  <key>Nice</key><integer>10</integer>
  <key>EnvironmentVariables</key><dict>
    <key>MOLO_HOME</key><string>$MOLO_HOME</string>
    <key>MOLO_DATA</key><string>$MOLO_DATA</string>
    <key>MOLO_MODELS</key><string>$MOLO_MODELS</string>
    <key>MOLO_REVIEW_CONFIG</key><string>$MOLO_REVIEW_CONFIG</string>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$MOLO_DATA/logs/server.log</string>
  <key>StandardErrorPath</key><string>$MOLO_DATA/logs/server.log</string>
</dict></plist>
EOF

  cat > "$LAUNCH_DIR/local.molo.review.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.molo.review</string>
  <key>ProgramArguments</key><array>
    <string>$PYTHON_BIN</string>
    <string>-u</string>
    <string>$REPO_ROOT/review/auto_review.py</string>
    <string>--config</string>
    <string>$MOLO_REVIEW_CONFIG</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO_ROOT</string>
  <key>Nice</key><integer>10</integer>
  <key>StartInterval</key><integer>300</integer>
  <key>RunAtLoad</key><false/>
  <key>EnvironmentVariables</key><dict>
    <key>HOME</key><string>$HOME</string>
    <key>MOLO_HOME</key><string>$MOLO_HOME</string>
    <key>MOLO_DATA</key><string>$MOLO_DATA</string>
    <key>MOLO_REVIEW_CONFIG</key><string>$MOLO_REVIEW_CONFIG</string>
    <key>CODEX_HOME</key><string>$HOME/.codex</string>
    <key>PATH</key><string>/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS:$HOME/.local/antigravity-cli/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>StandardOutPath</key><string>$MOLO_DATA/logs/molo-review.log</string>
  <key>StandardErrorPath</key><string>$MOLO_DATA/logs/molo-review.log</string>
</dict></plist>
EOF
}

cmd_start() {
  if [ ! -x "$PYTHON_BIN" ]; then
    echo "错误：找不到 Python 环境：$PYTHON_BIN" >&2
    exit 1
  fi
  write_plists
  for lbl in "${LABELS[@]}"; do
    launchctl bootout "gui/$UID_NUM/$lbl" 2>/dev/null || true
    launchctl bootstrap "gui/$UID_NUM" "$LAUNCH_DIR/$lbl.plist"
  done
  echo "✓ Molo 后台服务已全部启动（local.molo.asr / local.molo.server / local.molo.review）"
  echo "  数据目录：$MOLO_DATA"
  echo "  日志目录：$MOLO_DATA/logs/"
}

cmd_stop() {
  for lbl in "${LABELS[@]}"; do
    launchctl bootout "gui/$UID_NUM/$lbl" 2>/dev/null || true
  done
  echo "✓ Molo 后台服务已全部停止"
}

cmd_restart() {
  cmd_stop
  sleep 1
  cmd_start
}

cmd_status() {
  echo "=== Molo 后台服务状态 ==="
  for lbl in "${LABELS[@]}"; do
    if launchctl print "gui/$UID_NUM/$lbl" >/dev/null 2>&1; then
      pid="$(launchctl print "gui/$UID_NUM/$lbl" 2>/dev/null | awk '/pid =/{print $3; exit}')"
      printf "  [RUNNING] %-22s (pid=%s)\n" "$lbl" "${pid:-idle}"
    else
      printf "  [STOPPED] %-22s\n" "$lbl"
    fi
  done
  echo ""
  echo "=== HTTP 健康检查 ==="
  printf "  ASR (:4411):    "
  curl -sf --max-time 2 http://127.0.0.1:4411/health && echo "" || echo "UNREACHABLE"
  printf "  Server (:4450): "
  curl -sf --max-time 2 http://127.0.0.1:4450/health && echo "" || echo "UNREACHABLE"
  if [ -f "$MOLO_DATA/logs/molo-review.log" ]; then
    echo ""
    echo "=== 最近复盘日志 ==="
    tail -n 10 "$MOLO_DATA/logs/molo-review.log"
  fi
}

cmd_run_now() {
  launchctl kickstart "gui/$UID_NUM/local.molo.review"
  echo "✓ 已触发 local.molo.review 巡检，日志见 $MOLO_DATA/logs/molo-review.log"
}

case "${1:-status}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  restart) cmd_restart ;;
  status) cmd_status ;;
  run-now) cmd_run_now ;;
  *) echo "用法：$0 {start|stop|restart|status|run-now}" >&2; exit 2 ;;
esac
