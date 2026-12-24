#!/usr/bin/env bash
# Molo home server — one-command setup (macOS, or Linux with systemd).
# Molo 家里这一端：一条命令装好。
#
#   ./setup.sh            interactive / 一问一答
#   ./setup.sh --yes      accept defaults (AI off, Chinese/English from your system language)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
YES=0; [ "${1:-}" = "--yes" ] && YES=1
MOLO_HOME="${MOLO_HOME:-$HOME/.molo}"
mkdir -p "$MOLO_HOME"
ENVF="$MOLO_HOME/server.env"
PY="$ROOT/.venv/bin/python"

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
ask()  {
  local q="$1" d="${2:-}" a
  if [ $YES = 1 ]; then echo "$d"; return; fi
  read -r -p "$q ${d:+[$d] }" a </dev/tty || true
  echo "${a:-$d}"
}
asksecret() {
  local q="$1" a
  read -r -s -p "$q " a </dev/tty || true; echo >&2
  echo "$a"
}

OS="$(uname -s)"
say "1/6  Checking tools / 检查工具"
command -v python3 >/dev/null || { echo "Python 3.11+ is required: https://www.python.org/downloads/"; exit 1; }
python3 - <<'EOF' || { echo "Python 3.11+ is required / 需要 Python 3.11 以上"; exit 1; }
import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)
EOF
if [ "$OS" = Darwin ]; then
  if ! ls /opt/homebrew/lib/libopus.dylib /usr/local/lib/libopus.dylib >/dev/null 2>&1; then
    command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh  (then re-run ./setup.sh)"; exit 1; }
    brew install opus
  fi
else
  need=""
  ldconfig -p 2>/dev/null | grep -q libopus.so.0 || need="$need libopus0"
  python3 -c "import ensurepip, venv" 2>/dev/null || need="$need python3-venv"
  command -v bzip2 >/dev/null || need="$need bzip2"
  command -v curl >/dev/null || need="$need curl"
  [ -z "$need" ] || { echo "Install these first, then re-run / 先装这几样再重跑：  sudo apt install -y$need"; exit 1; }
fi
echo "✓ python3, libopus"

say "2/6  Python packages / 安装依赖 (.venv)"
[ -x "$PY" ] || python3 -m venv .venv
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q -r requirements.txt
echo "✓ .venv"

say "3/6  Speech models / 下载语音模型 (~1.3 GB, once)"
./scripts/models.sh

say "4/6  Settings / 设置"
if [ -f "$ENVF" ] && [ "$(ask "$ENVF exists. Keep it? (Y/n)" Y)" != "n" ]; then
  echo "✓ keeping $ENVF"
else
  case "${LANG:-}" in zh*) dl=zh ;; *) dl=en ;; esac
  lang="$(ask "Language for server messages — zh / en" "$dl")"
  data="$(ask "Where to keep your recordings and database (存数据的文件夹)" "$MOLO_HOME/data")"
  port="$(ask "Port" 4450)"
  umask 077
  {
    echo "# Molo server settings — written by setup.sh. Keep this file private."
    echo "MOLO_HOME=$MOLO_HOME"
    echo "MOLO_LANG=$lang"
    echo "MOLO_DATA=$data"
    echo "MOLO_PORT=$port"
    echo "MOLO_MODELS=$ROOT/models"
    echo "MOLO_LLM_PROVIDER=none"
  } > "$ENVF"
  chmod 600 "$ENVF"
  echo "✓ $ENVF written (chmod 600)"
fi
set -a; . "$ENVF"; set +a
MOLO_DATA="${MOLO_DATA:-$MOLO_HOME/data}"
MOLO_PORT="${MOLO_PORT:-4450}"
mkdir -p "$MOLO_DATA"; chmod 700 "$MOLO_DATA"

if [ ! -f "$MOLO_DATA/admin_password" ]; then
  if [ $YES = 1 ]; then
    echo "(skipped admin password — run: .venv/bin/python server/molo_server.py set-password)"
  else
    echo "Password for the web dashboard (http://<this computer>:${MOLO_PORT}/admin). 至少 8 位。"
    "$PY" server/molo_server.py set-password
  fi
fi

say "5/6  Background services / 后台服务"
if [ "$(ask "Start Molo now and on every login? (Y/n)" Y)" != "n" ]; then
  if [ "$OS" = Darwin ]; then
    "$ROOT/review/molo_ctl.sh" start
  else
    UD="$HOME/.config/systemd/user"; mkdir -p "$UD"
    for svc in asr server; do
      script="$ROOT/$( [ $svc = asr ] && echo asr/server.py || echo server/molo_server.py )"
      cat > "$UD/molo-$svc.service" <<EOF
[Unit]
Description=Molo $svc
[Service]
WorkingDirectory=$ROOT
ExecStart=$PY -u $script
Restart=always
[Install]
WantedBy=default.target
EOF
    done
    systemctl --user daemon-reload
    systemctl --user enable --now molo-asr molo-server
    echo "✓ systemd --user: molo-asr, molo-server"
  fi
  printf "  waiting for the server"
  up=0
  for _ in $(seq 1 40); do curl -fs --noproxy '*' "http://127.0.0.1:${MOLO_PORT}/health" >/dev/null 2>&1 && { up=1; break; }; printf .; sleep 1; done; echo
  [ $up = 1 ] || echo "  The server did not answer within 40 s. Check logs in $MOLO_DATA/logs/."
else
  echo "Run manually in two terminals:  $PY asr/server.py   and   $PY server/molo_server.py"
fi

say "6/6  Check & pair your iPhone / 检查并配对手机"
"$PY" server/molo_server.py doctor || true
"$PY" server/molo_server.py pair
cat <<'EOF'

Next / 接下来：
  • iPhone app:   cd app/ios && ./configure.sh --no-health  (or use Codemagic / GitHub Actions)
  • Pendant:      see firmware/README.md
  • New pairing code any time:   .venv/bin/python server/molo_server.py pair
  • Away from home? Put the server behind Tailscale, then pair with that URL:
        .venv/bin/python server/molo_server.py pair http://<your-tailscale-ip>:4450
EOF
