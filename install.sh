#!/usr/bin/env bash
# One-line installer for the Rizq Creation dashboard (macOS):
#   curl -fsSL https://raw.githubusercontent.com/ArmanPias/rizq-dashboard/main/install.sh | bash
# Installs to ~/rizq-dashboard, keeps it running in the background at http://127.0.0.1:8010 and updates itself hourly.
# Safe to re-run (it then just updates). Moves settings/tokens from an older copy (e.g. in Downloads) if it finds one.
# Test hooks: RIZQ_TARGET, RIZQ_REPO, RIZQ_API_URL, RIZQ_ZIP_URL, RIZQ_SEARCH_DIRS, RIZQ_SKIP_AGENTS=1
set -u
REPO="${RIZQ_REPO:-ArmanPias/rizq-dashboard}"
TARGET="${RIZQ_TARGET:-$HOME/rizq-dashboard}"
API_URL="${RIZQ_API_URL:-https://api.github.com/repos/$REPO/commits/main}"
ZIP_URL="${RIZQ_ZIP_URL:-https://codeload.github.com/$REPO/zip/@SHA@}"
BRANCH_ZIP_URL="${RIZQ_BRANCH_ZIP_URL:-https://codeload.github.com/$REPO/zip/refs/heads/main}"
AGENTS="$HOME/Library/LaunchAgents"
OLD_PLIST="$AGENTS/com.rizqcreation.dashboard.plist"
die() { echo "ERROR: $*" >&2; exit 1; }
say() { echo "==> $*"; }

command -v curl >/dev/null && command -v unzip >/dev/null || die "curl and unzip are required"
PY="$(command -v python3 || true)"
[ -n "$PY" ] || die "Python 3 is required. Install it from https://www.python.org/downloads/ and run this again."
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' </dev/null || die "Python 3.9 or newer is required (found: $("$PY" --version 2>&1))."

# 1. find an older copy (before we stop its agent)
OLD=""
if [ -x /usr/libexec/PlistBuddy ] && [ -f "$OLD_PLIST" ]; then
  OLD="$(/usr/libexec/PlistBuddy -c 'Print :WorkingDirectory' "$OLD_PLIST" 2>/dev/null || true)"
fi
if [ -z "$OLD" ] || [ ! -d "$OLD" ] || [ "$OLD" = "$TARGET" ]; then
  OLD=""
  for d in ${RIZQ_SEARCH_DIRS:-"$HOME/Downloads/rizq-dashboard" "$HOME/Downloads/rizq-dashboard/rizq-dashboard" "$HOME/Desktop/rizq-dashboard" "$HOME/Documents/rizq-dashboard"}; do
    [ "$d" != "$TARGET" ] && [ -f "$d/app/main.py" ] && { OLD="$d"; break; }
  done
fi

# 2. download the newest code
TMP="$(mktemp -d "${TMPDIR:-/tmp}/rizq-install.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
SHA="$(curl -fsSL --max-time 30 -H 'Accept: application/vnd.github.sha' "$API_URL" 2>/dev/null | tr -d '[:space:]')"
if [ "${#SHA}" -eq 40 ] && [ -z "${SHA//[0-9a-f]/}" ]; then
  say "Downloading the dashboard (${SHA:0:7})"
  curl -fsSL --max-time 180 -o "$TMP/app.zip" "${ZIP_URL//@SHA@/$SHA}" </dev/null || die "download failed. Check your internet connection and try again."
else  # GitHub API busy or blocked: take the branch download and read its commit id from the zip comment
  say "Downloading the dashboard"
  curl -fsSL --max-time 180 -o "$TMP/app.zip" "$BRANCH_ZIP_URL" </dev/null || die "could not reach GitHub. Check your internet connection and try again."
  SHA="$(unzip -z "$TMP/app.zip" 2>/dev/null | tail -n1 | tr -d '[:space:]')"
  { [ "${#SHA}" -eq 40 ] && [ -z "${SHA//[0-9a-f]/}" ]; } || SHA="unknown"
fi
unzip -tq "$TMP/app.zip" >/dev/null 2>&1 || die "the download is corrupt, please run the command again"
mkdir "$TMP/x" && unzip -q "$TMP/app.zip" -d "$TMP/x" || die "could not unpack the download"
SRC=""; for d in "$TMP"/x/*/; do SRC="${d%/}"; break; done
[ -f "$SRC/app/main.py" ] || die "the download does not look like the dashboard"

# 3b. stop the old background agents and any copy still running on the dashboard port
if [ "${RIZQ_SKIP_AGENTS:-0}" != "1" ]; then
  for P in "$OLD_PLIST" "$AGENTS/com.rizqcreation.dashboard-updater.plist"; do
    [ -f "$P" ] && { say "Stopping the old background agent"; launchctl unload "$P" 2>/dev/null || true; }
  done
  pkill -f "uvicorn app.main:app --host 127.0.0.1 --port 8010" 2>/dev/null || true
fi

# 4. install (fresh) or update (existing)
if [ -f "$TARGET/app/main.py" ]; then
  say "Already installed at $TARGET, updating it"
  chmod +x "$TARGET"/*.sh "$TARGET"/*.command 2>/dev/null
  RIZQ_NO_RESTART=1 bash "$TARGET/update.sh" --force || die "update failed"
else
  say "Installing to $TARGET"
  mkdir -p "$TARGET" && cp -R "$SRC/." "$TARGET/" || die "could not copy files to $TARGET"
  mkdir -p "$TARGET/data-cache"
  printf '%s\n' "$SHA" > "$TARGET/data-cache/.version"
  if [ -n "$OLD" ]; then
    say "Moving your settings from $OLD"
    for n in .env config.json tokens credentials crm imports data-cache; do
      [ -e "$OLD/$n" ] || continue
      if [ -d "$OLD/$n" ]; then mkdir -p "$TARGET/$n"; cp -R "$OLD/$n/." "$TARGET/$n/" 2>/dev/null || true
      else cp "$OLD/$n" "$TARGET/$n"; fi
    done
    printf '%s\n' "$SHA" > "$TARGET/data-cache/.version"
    # point any absolute paths in the saved settings at the new folder
    if [ -f "$TARGET/config.json" ]; then
      sed "s#$OLD#$TARGET#g" "$TARGET/config.json" > "$TARGET/config.json.tmp" && mv "$TARGET/config.json.tmp" "$TARGET/config.json"
    fi
    echo "    (the old folder is left in place; you can delete it once you see your data in the new dashboard)"
  fi
fi
chmod +x "$TARGET"/*.sh "$TARGET"/*.command 2>/dev/null
xattr -dr com.apple.quarantine "$TARGET" 2>/dev/null || true

# 5. background agents (dashboard + hourly updater) and open the browser
if [ "${RIZQ_SKIP_AGENTS:-0}" = "1" ]; then say "Skipping background agents (test mode)"; exit 0; fi
bash "$TARGET/install-autostart.command" </dev/null
