#!/usr/bin/env bash
# Rizq Creation dashboard: creates a virtualenv on first run, then starts on http://127.0.0.1:8010
set -e
cd "$(dirname "$0")"
PORT="${PORT:-8010}"
PY="$(command -v python3 || command -v python)"
if [ -z "$PY" ]; then echo "Python 3 is required: https://www.python.org/downloads/"; exit 1; fi
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (about a minute)..."
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "Rizq dashboard running at http://127.0.0.1:${PORT}  (Ctrl+C to stop)"
if [ "${OPEN_BROWSER:-1}" = "1" ] && command -v open >/dev/null 2>&1; then (sleep 2; open "http://127.0.0.1:${PORT}") & fi
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
