#!/usr/bin/env bash
# Box-side: copy the improved app from the working copy into this repo, scan for secrets, commit and push.
# Usage: dev/publish.sh "what changed"        (run from anywhere; needs `gh auth login` done once)
# Source of truth for code is the box app (default /workspace/rizq-dashboard); this repo owns the Mac
# files (run.sh, install*.sh, update.sh, README.md). Data is never copied: crm/, data-cache/, tokens/, .env, config.json.
set -eu
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${RIZQ_APP_DIR:-/workspace/rizq-dashboard}"
MSG="${1:-Update dashboard}"
[ -f "$SRC/app/main.py" ] || { echo "source app not found at $SRC"; exit 1; }
cd "$REPO_DIR"

# 1. sync code only (Mac-specific files stay as they are in the repo)
for d in app static tests; do rm -rf "$d"; cp -R "$SRC/$d" "$d"; done
cp "$SRC/sample/__init__.py" "$SRC/sample/make_sample.py" sample/
cp "$SRC/requirements.txt" "$SRC/.env.example" "$SRC/run.command" .
find . -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true

# 2. safety scan: refuse to publish data or secrets
git add -A
BAD="$(git diff --cached --name-only | grep -Ei '\.(xlsx|xls|csv|env|pem|key|json)$|^(crm|tokens|credentials|data-cache|imports)/|(^|/)\.env$|config\.json$' || true)"
[ -z "$BAD" ] || { echo "REFUSING: data/secret-looking files staged:"; echo "$BAD"; git reset -q; exit 1; }
HITS="$(git diff --cached -U0 | grep -E '^\+' | grep -E 'pk_[0-9A-Za-z]{12,}|ya29\.|GOCSPX-|gh[pousr]_[0-9A-Za-z]{20,}|AIza[0-9A-Za-z_-]{20}|BEGIN [A-Z ]*PRIVATE KEY|"refresh_token"|"client_secret"|[A-Za-z0-9._%+-]+@(gmail|outlook|hotmail|yahoo|icloud)\.com' || true)"
[ -z "$HITS" ] || { echo "REFUSING: possible secret in staged changes:"; echo "$HITS"; git reset -q; exit 1; }

# 3. commit + push
if git diff --cached --quiet; then echo "Nothing new to publish."; else git commit -q -m "$MSG"; fi
git push -q origin HEAD:main
SHA="$(git rev-parse HEAD)"
echo "Published ${SHA:0:7} to https://github.com/ArmanPias/rizq-dashboard (Macs update within the hour)"
# the box shows the same version in /api/status
mkdir -p "$SRC/data-cache" && printf '%s\n' "$SHA" > "$SRC/data-cache/.version"
