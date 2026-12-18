#!/usr/bin/env bash
# Linux/macOS: one-time setup (virtual environment + dependencies + self-check). Use --no-venv to install into the current Python.
set -e; cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
$PY -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ required"'
if [ "$1" != "--no-venv" ]; then [ -d .venv ] || $PY -m venv .venv; PY=.venv/bin/python; fi
$PY -m pip install --upgrade pip >/dev/null
$PY -m pip install -r requirements.txt
$PY run_dashboard.py --selfcheck --port 0 --data-dir "${TMPDIR:-/tmp}/lumenest-selfcheck"
echo "Installed. Start with: scripts/start_dashboard.sh"
