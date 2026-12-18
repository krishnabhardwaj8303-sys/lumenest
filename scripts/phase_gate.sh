#!/usr/bin/env bash
# Regression gate run after every phase. Usage: scripts/phase_gate.sh <tag> <step>
#   steps: py | cpp | mut34 | mutnew | ui     (each is short enough to run on its own; results go to docs/test_evidence/<tag>/)
set -u
cd "$(dirname "$0")/.."; TAG="${1:-dev}"; STEP="${2:-py}"; OUT="docs/test_evidence/$TAG"; mkdir -p "$OUT"
export CHROME_PATH="${CHROME_PATH:-}" LUMENEST_UI_NODE_MODULES="${LUMENEST_UI_NODE_MODULES:-}"
case "$STEP" in
  py)   python3 -m pytest tests -q -p no:cacheprovider 2>&1 | tee "$OUT/pytest_all.txt" | tail -4 ;;
  cpp)  ( cd firmware/tests
          g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../lumenest_core/src conformance_runner.cpp -o /tmp/lumenest_conf && /tmp/lumenest_conf ../../conformance/vectors
          g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../lumenest_core/src test_core.cpp -o /tmp/lumenest_unit && /tmp/lumenest_unit ) 2>&1 | tee "$OUT/cpp_phase3.txt" | tail -6 ;;
  mut3) scripts/mutation_check.sh 2>&1 | tee "$OUT/mutation_phase3_cpp.txt" | tail -2 ;;
  mut4) scripts/mutation_check_app.sh 2>&1 | tee "$OUT/mutation_phase4_app.txt" | tail -2 ;;
  ui)   ( cd ui_tests && SCREENSHOT_DIR="$PWD/../docs/screenshots" RESULTS_JSON="$PWD/../$OUT/ui_results.json" node run_ui_tests.mjs ) 2>&1 | tee "$OUT/ui_tests_output.txt" | tail -3 ;;
  *) echo "unknown step"; exit 2 ;;
esac
