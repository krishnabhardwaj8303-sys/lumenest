#!/usr/bin/env bash
# Linux/macOS/WSL/MSYS2: run everything that can be run.
set -e
cd "$(dirname "$0")/.."
python3 conformance/generate_golden.py
python3 -m pytest tests -q
if command -v g++ >/dev/null; then
  ( cd firmware/tests
    g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../lumenest_core/src conformance_runner.cpp -o /tmp/lumenest_conf && /tmp/lumenest_conf ../../conformance/vectors
    g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../lumenest_core/src test_core.cpp -o /tmp/lumenest_unit && /tmp/lumenest_unit )
  scripts/mutation_check.sh | tail -1
  scripts/mutation_check_app.sh | tail -1
else
  echo "g++ not found: C++ tests skipped (Python tests above are the primary suite)"
fi
