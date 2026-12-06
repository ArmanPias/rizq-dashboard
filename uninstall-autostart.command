#!/usr/bin/env bash
# Removes both background agents (dashboard + updater). Your data and this folder are not deleted.
AGENTS="$HOME/Library/LaunchAgents"
for L in com.rizqcreation.dashboard com.rizqcreation.dashboard-updater; do
  launchctl unload -w "$AGENTS/$L.plist" 2>/dev/null; rm -f "$AGENTS/$L.plist"
done
echo "Rizq dashboard autostart and auto-update removed."
