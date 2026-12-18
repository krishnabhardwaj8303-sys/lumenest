#!/usr/bin/env bash
# Start the dashboard. Default: built-in simulator. Examples:
#   scripts/start_dashboard.sh                                   simulator
#   scripts/start_dashboard.sh --sensors device --device emulator            emulated ESP32 (SIMULATED)
#   scripts/start_dashboard.sh --sensors device --source real --device serial:/dev/ttyUSB0   real board (UNTESTED ON HARDWARE)
cd "$(dirname "$0")/.."; PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec $PY run_dashboard.py "$@"
