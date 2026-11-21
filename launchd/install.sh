#!/bin/bash
# Run OpenClip as login services so the 8 PM production fires without a terminal or the Claude app open.
#   bash launchd/install.sh     install + start (backend :8000, UI :3300)
#   bash launchd/install.sh off stop + remove
# Logs: logs/backend.log, logs/frontend.log
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
PATH_ENV="/opt/homebrew/opt/ffmpeg-full/bin:/opt/homebrew/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

if [ "${1:-}" = "off" ]; then
  for n in backend frontend; do
    launchctl bootout "gui/$(id -u)/com.openclip.$n" 2>/dev/null || true
    rm -f "$AGENTS/com.openclip.$n.plist"
  done
  echo "OpenClip services removed."
  exit 0
fi

mkdir -p "$AGENTS" "$ROOT/logs"
echo "Building the UI (production build)…"
(cd "$ROOT/frontend" && npm run build >/dev/null)

write_agent() { # name, workdir, command
  cat > "$AGENTS/com.openclip.$1.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.openclip.$1</string>
  <key>WorkingDirectory</key><string>$2</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>-c</string><string>$3</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$PATH_ENV</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$ROOT/logs/$1.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/$1.log</string>
</dict></plist>
EOF
  launchctl bootout "gui/$(id -u)/com.openclip.$1" 2>/dev/null || true
  # bootout is asynchronous; bootstrapping before the old agent is gone fails with "5: Input/output error"
  for _ in $(seq 20); do launchctl print "gui/$(id -u)/com.openclip.$1" >/dev/null 2>&1 || break; sleep 0.5; done
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/com.openclip.$1.plist"
}

write_agent backend "$ROOT/backend" "exec .venv/bin/python -m uvicorn api:app --port 8000"
write_agent frontend "$ROOT/frontend" "exec npx next start -p 3300 -H 127.0.0.1"  # localhost only; AirPlay holds 5000, Langfuse (Docker) holds 3000
echo "OpenClip is running: UI http://localhost:3300  API http://localhost:8000"
echo "To wake the Mac for the 8 PM run, you can schedule a wake (needs your password):"
echo "  sudo pmset repeat wake MTWRFSU 19:55:00"
