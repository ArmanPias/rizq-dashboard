#!/usr/bin/env bash
# Run once. Keeps the Rizq dashboard running in the background at http://127.0.0.1:8010 (starts at login,
# restarts if it stops) and checks GitHub for updates every hour. Undo with uninstall-autostart.command.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
PLIST="$AGENTS/com.rizqcreation.dashboard.plist"
UPLIST="$AGENTS/com.rizqcreation.dashboard-updater.plist"
AGENT_PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

xattr -dr com.apple.quarantine "$DIR" 2>/dev/null || true
chmod +x "$DIR"/*.sh "$DIR"/*.command 2>/dev/null || true
mkdir -p "$AGENTS" "$DIR/data-cache"

echo "Setting up (first run takes about a minute)..."
cd "$DIR"
PY="$(command -v python3 || true)"
[ -n "$PY" ] || { echo "Python 3 is required: https://www.python.org/downloads/"; exit 1; }
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
[ -f .env ] || cp .env.example .env

# stop any earlier copy of the agents (including one that points at an old folder)
for P in "$PLIST" "$UPLIST"; do launchctl unload "$P" 2>/dev/null || true; done

cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.rizqcreation.dashboard</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/run.sh</string></array>
  <key>EnvironmentVariables</key><dict><key>OPEN_BROWSER</key><string>0</string><key>PORT</key><string>8010</string>
    <key>PATH</key><string>$AGENT_PATH</string></dict>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$DIR/data-cache/server.log</string>
  <key>StandardErrorPath</key><string>$DIR/data-cache/server.log</string>
</dict></plist>
PL

cat > "$UPLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.rizqcreation.dashboard-updater</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/update.sh</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$AGENT_PATH</string></dict>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>3600</integer>
  <key>StandardOutPath</key><string>$DIR/data-cache/update.log</string>
  <key>StandardErrorPath</key><string>$DIR/data-cache/update.log</string>
</dict></plist>
PL

launchctl load -w "$PLIST"
launchctl load -w "$UPLIST"
echo "Waiting for the dashboard to start..."
for _ in $(seq 1 30); do
  curl -fs --max-time 2 "http://127.0.0.1:8010/api/health" >/dev/null 2>&1 && break
  sleep 2
done
[ "${RIZQ_NO_OPEN:-0}" = "1" ] || open "http://127.0.0.1:8010" 2>/dev/null || true
echo "Done. The dashboard runs in the background at http://127.0.0.1:8010 and starts with your Mac."
echo "It checks GitHub for updates every hour and updates itself (log: data-cache/update.log)."
echo "Don't move or delete this folder: $DIR"
