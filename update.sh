#!/usr/bin/env bash
# Rizq Creation dashboard self-updater (macOS/Linux, bash 3.2 compatible).
# Checks GitHub for a newer commit of ArmanPias/rizq-dashboard (main). If there is one it downloads the
# code to a temp folder, verifies it, swaps the app files in and restarts the dashboard.
# Your data is never touched: .env  config.json  tokens/  credentials/  crm/  imports/  data-cache/  .venv
# Usage: ./update.sh [--force]        (--force re-applies even when already on the latest commit)
# Test hooks: RIZQ_REPO, RIZQ_BRANCH, RIZQ_API_URL, RIZQ_ZIP_URL (may contain @SHA@), RIZQ_NO_RESTART=1
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="${RIZQ_REPO:-ArmanPias/rizq-dashboard}"
BRANCH="${RIZQ_BRANCH:-main}"
API_URL="${RIZQ_API_URL:-https://api.github.com/repos/$REPO/commits/$BRANCH}"
ZIP_URL="${RIZQ_ZIP_URL:-https://codeload.github.com/$REPO/zip/@SHA@}"
BRANCH_ZIP_URL="${RIZQ_BRANCH_ZIP_URL:-https://codeload.github.com/$REPO/zip/refs/heads/$BRANCH}"
LABEL="com.rizqcreation.dashboard"
CACHE="$DIR/data-cache"
VERSION_FILE="$CACHE/.version"
FORCE=0; [ "${1:-}" = "--force" ] && FORCE=1
# Never replaced or deleted by an update:
PRESERVE=" .env config.json tokens credentials crm imports data-cache .venv .git .update-tmp "

mkdir -p "$CACHE"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

# keep the log small (launchd appends to it)
LOGF="$CACHE/update.log"
if [ -f "$LOGF" ] && [ "$(wc -c < "$LOGF" | tr -d ' ')" -gt 500000 ]; then
  tail -n 200 "$LOGF" > "$LOGF.tmp" 2>/dev/null && cat "$LOGF.tmp" > "$LOGF"; rm -f "$LOGF.tmp"
fi

# one updater at a time (stale locks older than 30 min are ignored)
LOCK="$CACHE/.update.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +30 2>/dev/null)" ]; then rm -rf "$LOCK"; mkdir "$LOCK" 2>/dev/null || exit 0
  else log "another update is running, skipping"; exit 0; fi
fi
TMP="$(mktemp -d "${TMPDIR:-/tmp}/rizq-update.XXXXXX")"
cleanup() { rm -rf "$TMP" "$LOCK"; }
trap cleanup EXIT

fail() { log "ERROR: $* (install left unchanged)"; exit 1; }

# 1. what is the newest commit? (GitHub API first; if it is rate limited, download the branch zip and read
#    the commit id GitHub stores in the zip comment)
HAVE_ZIP=0
SHA="$(curl -fsSL --max-time 30 -H 'Accept: application/vnd.github.sha' "$API_URL" 2>/dev/null | tr -d '[:space:]')"
if ! [ "${#SHA}" -eq 40 ] || [ -n "${SHA//[0-9a-f]/}" ]; then
  log "GitHub API unavailable, using the branch download instead"
  curl -fsSL --max-time 180 -o "$TMP/new.zip" "$BRANCH_ZIP_URL" || fail "could not reach GitHub (offline?)"
  SHA="$(unzip -z "$TMP/new.zip" 2>/dev/null | tail -n1 | tr -d '[:space:]')"
  if ! [ "${#SHA}" -eq 40 ] || [ -n "${SHA//[0-9a-f]/}" ]; then fail "could not read the version of the download"; fi
  HAVE_ZIP=1
fi
CURRENT="$(head -n1 "$VERSION_FILE" 2>/dev/null | tr -d '[:space:]')"
if [ "$SHA" = "$CURRENT" ] && [ "$FORCE" -eq 0 ]; then log "up to date (${SHA:0:7})"; exit 0; fi
log "updating ${CURRENT:0:7} -> ${SHA:0:7}"

# 2. download to temp and verify before touching anything
if [ "$HAVE_ZIP" -eq 0 ]; then
  URL="${ZIP_URL//@SHA@/$SHA}"
  curl -fsSL --max-time 180 -o "$TMP/new.zip" "$URL" || fail "download failed ($URL)"
fi
unzip -tq "$TMP/new.zip" >/dev/null 2>&1 || fail "downloaded zip is corrupt"
mkdir "$TMP/x" && unzip -q "$TMP/new.zip" -d "$TMP/x" || fail "could not unpack zip"
NEW=""
for d in "$TMP"/x/*/; do NEW="${d%/}"; break; done
[ -n "$NEW" ] && [ -f "$NEW/app/main.py" ] && [ -f "$NEW/requirements.txt" ] && [ -f "$NEW/run.sh" ] \
  || fail "downloaded copy does not look like the dashboard"
bash -n "$NEW/run.sh" && bash -n "$NEW/update.sh" || fail "downloaded scripts failed a syntax check"

# 3. back up the current code (used for rollback), then swap files in
BK="$TMP/backup"; mkdir "$BK"
rollback() {
  log "rolling back to the previous code"
  for n in $(cd "$BK" && ls -A); do rm -rf "${DIR:?}/$n"; cp -R "$BK/$n" "$DIR/$n"; done
  for n in $(cat "$TMP/added" 2>/dev/null); do rm -rf "${DIR:?}/$n"; done
}
: > "$TMP/added"
REQ_CHANGED=0
cmp -s "$DIR/requirements.txt" "$NEW/requirements.txt" || REQ_CHANGED=1
[ -x "$DIR/.venv/bin/python" ] || REQ_CHANGED=1

for src in "$NEW"/* "$NEW"/.[!.]*; do
  [ -e "$src" ] || continue
  n="$(basename "$src")"
  case "$PRESERVE" in *" $n "*) continue ;; esac
  if [ -e "$DIR/$n" ]; then cp -R "$DIR/$n" "$BK/$n"; else echo "$n" >> "$TMP/added"; fi
  if [ -d "$src" ]; then
    case "$n" in
      app|static|tests|dev) rm -rf "${DIR:?}/$n"; cp -R "$src" "$DIR/$n" || { rollback; fail "copy of $n failed"; } ;;
      *) mkdir -p "$DIR/$n"; cp -R "$src/." "$DIR/$n/" || { rollback; fail "copy of $n failed"; } ;;
    esac
  else
    # copy + rename so a running script (this one) keeps its old file open safely
    cp "$src" "$DIR/.update-$n.new" && mv -f "$DIR/.update-$n.new" "$DIR/$n" || { rollback; fail "copy of $n failed"; }
  fi
done
chmod +x "$DIR"/*.sh "$DIR"/*.command 2>/dev/null
xattr -dr com.apple.quarantine "$DIR" 2>/dev/null || true

# 4. new Python packages if requirements changed
if [ "$REQ_CHANGED" -eq 1 ]; then
  log "requirements changed, installing packages"
  if [ ! -x "$DIR/.venv/bin/python" ]; then
    PY="$(command -v python3 || command -v python)"
    [ -n "$PY" ] && "$PY" -m venv "$DIR/.venv" || { rollback; fail "could not create the Python environment"; }
  fi
  "$DIR/.venv/bin/python" -m pip install -q --disable-pip-version-check -r "$DIR/requirements.txt" \
    || { rollback; fail "pip install failed"; }
fi

# 5. record the version, restart
printf '%s\n' "$SHA" > "$VERSION_FILE"
date '+%Y-%m-%dT%H:%M:%S%z' > "$CACHE/.version-updated"
log "updated to ${SHA:0:7}"
if [ "${RIZQ_NO_RESTART:-0}" != "1" ] && command -v launchctl >/dev/null 2>&1; then
  if launchctl kickstart -k "gui/$(id -u)/$LABEL" 2>/dev/null; then log "dashboard restarted"
  else log "dashboard agent is not loaded; run ./install-autostart.command (or restart run.command) to load the new version"; fi
fi
exit 0
