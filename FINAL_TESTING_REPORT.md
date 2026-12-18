# LUMENEST 1.0.0 - final testing report

All results below were produced by running the commands shown, **on the unzipped release package** (`LUMENEST_PHASE8_FINAL.zip` contents, fresh directory), on Linux with Python 3.12.3,
g++, Node.js and headless Chromium (Playwright build). Raw outputs: `docs/test_evidence/phase8/`. **No physical hardware was involved in any test. No Windows machine was available.**

## 1. Results
| Check | Command | Result |
|---|---|---|
| All Python tests | `python -m pytest tests -q` | **614 passed**, 0 failed, 0 skipped (177 s) |
| of which Phase 3 (unit 175 + integration 17 + conformance 9) | | 201 |
| Phase 4 backend | `tests/app` | 117 (116 original + 1 API-snapshot guard) |
| Phase 5 analysis | `tests/analysis` | 76 |
| Phase 6 hardware | `tests/hardware` | 80 |
| Phase 7 calibration / reliability | `tests/calibration` | 60 |
| Phase 8 API-reference + system | `tests/docs` 63, `tests/system` 12 | 75 |
| Backward-compatibility guards | `tests/regression` (75 frozen Phase-3 files byte-identical, no new files in frozen dirs, 261 baseline test functions still present) + Phase-4 browser wrapper | 4 + 1 |
| C++ core vs Python golden vectors | `firmware/tests/conformance_runner` | **0 mismatches** |
| C++ hand-written unit tests | `firmware/tests/test_core` (`-Wall -Wextra -Werror`) | **24,088 checks, 0 failed** |
| Real-browser UI suite (headless Chromium, desktop 1440 px + mobile 420 px) | `ui_tests/run_ui_tests.mjs` | **27 / 27 passed** |
| Real application started from the unzipped package, simulator mode | HTTP smoke script: page, 8 assets, 6 tabs, health, state, source labelling, self-check, tilt -> REPOSITION, session + CSV, E1, E3, fault campaign | **26 / 26** |
| Real application, emulated-ESP32 mode | page, assets, tabs, state, self-check, bridge STREAMING with frames | **21 / 21** |
| Installation self-check (`run_dashboard.py --selfcheck`) | | **PASS** (7 checks incl. live SIMULATED/REAL isolation test and 75-file Phase-3 integrity) |
| Device sketch compile-check against host stubs (serial and WiFi variants) | `firmware_device/compile_check.sh` | OK (**syntax / types only**) |
| Wire format: C++ encoder/parser vs Python protocol | in `tests/hardware` | passed |

## 2. Mutation testing (deliberate bugs injected one at a time into a copy; a surviving mutant = a test gap)
| Suite | Mutants | Detected | Notes |
|---|---|---|---|
| Phase 3 C++ core | 25 | 25 | |
| Phase 4 application | 23 | 23 | |
| Phase 5 analysis | 33 | 33 | first run 29; 4 gaps closed |
| Phase 6 hardware | 34 | 34 | first run 32; 2 gaps closed |
| Phase 7 calibration / reliability | 45 | 45 | first run 36; 9 gaps closed |
| Phase 8 system | 9 | 9 | first run 4; 5 gaps closed |
| **Total** | **169** | **169** | |
Mutation runs were done on the first fresh-unzip package; between it and the final package only `dashboard/frontend/style.css` and `view_system.js` changed (see `docs/test_evidence/phase8/MUTATION_NOTE.txt`).

## 3. Per-phase gate (Phases 5, 6, 7, 8)
After every phase: all Python tests, Phase-3 regression (hash guard + C++ conformance/unit), Phase-4 regression (117 backend tests + 16 original UI tests), the phase's new tests, all earlier mutation suites re-run where shared code changed, the Chromium suite, desktop and mobile layout checks.
Counts at each gate: pytest 399 -> 479 -> 539 -> 614; UI 19 -> 23 -> 26 -> 27. Evidence: `docs/test_evidence/phase5..8/`.

## 4. Defects found by this testing and fixed (not hidden)
Phase 5: 4 mutation gaps (E2 evaluated on training data, history of report source checks, ...). Phase 6: a replayed frame was mistaken for a device reboot; re-using an aged sample during an outage added phantom dose; an emulator fault injector and a bool-as-number config case were untested.
Phase 7: the drift gate fired on pure noise (now a 3-sigma rule, false-alarm rate < 2 %); an unhandled error on a tampered candidate (now a 409); newest-first session list; a "null" text in the candidate panel; 9 mutation gaps.
Phase 8: self-check negative paths untested (5 gaps); the System tab table overflowed its card and long tables were clipped at 5 rows (fixed, screenshots re-taken); a CLI test wrote into the project data folder (fixed).

## 5. Verified on the PC only / not verified
* Verified: all software behaviour above, with SIMULATED data, an emulated ESP32, local TCP/HTTP servers, and labelled unit-test fixtures (REAL-source fixtures are named as fixtures and are not measurements).
* **Not verified (pending hardware):** every item in `docs/HARDWARE_INTEGRATION_CHECKLIST.md`: USB serial and WiFi links to a real ESP32; `LumenestDevice.ino` on a board; I2C drivers, pins and addresses; real sensor noise, drift and warm-up; reference calibration, E1/E2/E3 on real data; placeholder acceptance limits; ambient measurement on hardware.
* **Not verified (environment):** the PowerShell scripts and Windows paths (no Windows machine; Linux equivalents were run); browsers other than Chromium; Safari/Firefox rendering.
* No performance claims are made (the only timing figures are test durations; sizeof figures for the C++ core are from Phase 3).
