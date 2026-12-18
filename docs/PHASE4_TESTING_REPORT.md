# Phase 4 testing report - dashboard + PC simulator

All results are from commands actually run on the build machine (Linux, Python 3.12, Node 20+, headless Chromium from `@sparticuz/chromium`, g++ 13).
Raw outputs: `docs/test_evidence/`. Screenshots: `docs/screenshots/` (taken by the UI tests from the real running dashboard).
**Everything here uses SIMULATED data. Nothing was run on MYOSA/ESP32 hardware, and no Windows machine was available.**

## Summary
| Suite | Command | Result |
|---|---|---|
| All Python tests (Phase 3 + Phase 4) | `python -m pytest tests` | **318 passed, 0 failed** (with the UI test enabled; 317 passed + 1 skipped when Node/Chromium is absent) |
| of which Phase 3 (unchanged) | `tests/unit`, `tests/integration`, `tests/conformance` | **201 passed** - requirement 12 |
| of which Phase 4 backend/simulator | `tests/app` | **116 passed** |
| Real-browser UI tests | `node ui_tests/run_ui_tests.mjs` | **16/16 passed** (also run through `tests/ui/test_ui.py`: 1 passed) |
| Phase 3 C++ core vs golden vectors / unit tests | see TESTING_REPORT.md | PASSED (re-run after Phase 4: 0 mismatches, 24,088 checks) |
| Phase 3 C++ mutation check | `scripts/mutation_check.sh` | detected=25 missed=0 |
| Phase 4 application mutation check | `scripts/mutation_check_app.sh` | detected=23 missed=0 |

Phase 3 source files (`core_python/lumenest`, `firmware/`) were not modified in Phase 4. Phase 4 adds the packages `core_python/lumenest_app`, `dashboard/`, `ui_tests/`, `tests/app`, `tests/ui`, `examples/sim_client.py`.

## Your 12 testing requirements -> evidence
| # | Requirement | Where tested | Result |
|---|---|---|---|
| 1 | Application starts without hardware | `test_01`: real subprocess `python run_dashboard.py`, health + page + loop running; port-in-use gives a clean error | PASS |
| 2 | Simulator connects to backend | `test_01`: simulated sensors are polled through the Phase-3 `SensorHub`; separate simulator process (`examples/sim_client.py`) feeds the backend via `/api/ingest` | PASS |
| 3 | Live readings update | `test_01`: background loop at 20x speed (seq and values advance); same seed -> identical run; UI-03 (page clock and value update) | PASS |
| 4 | Graph updates correctly | `test_03`: incremental `/api/history`, ordering, cap/truncation, invalid samples carry no value; UI-04: canvas contains blue line pixels and sample count grows | PASS |
| 5 | Alerts appear correctly | `test_03`: every state (LOW_IRRADIANCE, INVALID, REPOSITION, SATURATED, SENSOR_FAULT, NORMAL) from its simulated cause, clears afterwards; priority with overlapping causes; ack + 409; alert log equals the engine event ring exactly; UI-05..09, UI-13 | PASS |
| 6 | Invalid readings handled | `test_03`: 5 injected defect types rejected, never reach the value, no NaN in JSON; partial invalid rate pauses only those samples; reasons explained | PASS |
| 7 | Dose follows Phase-3 rules | `test_03`: equals an independent trapezoid of the history; pauses on invalid/reposition (valid->invalid interval not integrated); matches a standalone Phase-3 `DoseIntegrator` fed the same samples; stopped time not integrated | PASS |
| 8 | Session management | `test_04`: state machine + 409 errors, duration only while running, resume keeps record/file, reset starts a new record, records survive restart, crashed run marked "interrupted"; UI-10 | PASS |
| 9 | CSV export | `test_04`: `# source=SIMULATED` header, one row per sample, columns incl. profile id/version/hash, values equal what the dashboard showed, invalid rows have empty value, live export, past-session download, 404 without session; UI-10 | PASS |
| 10 | Settings persist after restart | `test_05`: all settings + persisted simulator controls restored by a new service instance; corrupt/foreign file -> defaults + warning; atomic write; UI-11 (reload keeps values) | PASS |
| 11 | Simulated and real cannot mix | `test_06`: SIMULATED backend refuses REAL readings (409) and vice versa; built-in simulator cannot be a REAL backend; separate folders, file prefixes, indexes; foreign-source index records ignored; recorder refuses wrong-source rows; engine guard | PASS |
| 12 | Phase 3 tests still pass | full run: 201 Phase-3 Python tests + C++ conformance/unit/mutation | PASS |

## UI tests (headless Chromium, real backend, real page)
| ID | What it checks |
|---|---|
| UI-01 | page loads with Lumenest branding and no JavaScript errors |
| UI-02 | simulated data is clearly marked (badge + banner + OLED + simulator panel) |
| UI-03 | live readings update every second (sim clock + value change) |
| UI-04 | graph draws and keeps growing |
| UI-05 | REPOSITION alert from simulated tilt; acknowledge works; history shows it |
| UI-06 | SATURATED alert when the ND window is removed |
| UI-07 | SENSOR_FAULT on disconnected light sensor and recovery |
| UI-08 | INVALID alert from ambient-light contamination; dose pauses |
| UI-09 | LOW_IRRADIANCE after the configured duration (settings form + LED slider) |
| UI-10 | session start / stop / reset, export and history table |
| UI-11 | settings validation errors are shown and settings persist across reload |
| UI-12 | compensation switches and profile selection are reflected |
| UI-13 | scenario buttons drive the simulator (low_light scenario ends in LOW_IRRADIANCE) |
| UI-14 | full-page screenshot incl. simulator panel + narrow (mobile) layout renders without overflow |
| UI-15 | connection-lost banner appears when the backend stops, and clears when it returns |
| UI-16 | no JavaScript errors occurred during the whole run |

Screenshots produced: `01_dashboard_normal`, `02_alert_reposition`, `03_alert_saturated`, `04_alert_sensor_fault`, `05_alert_invalid`, `06_alert_low_irradiance`, `07_compensation_profile`, `08_full_page`, `09_mobile`, `10_connection_lost`.

## Are the tests able to fail? (mutation check on the Phase-4 code)
23 deliberate bugs were injected one at a time (accept any data source, REAL allowed with the simulator, duration counts while stopped, ack never 409, off-by-one in history, settings not applied or not persisted, fault flags persisted, invalid value logged, wrong source reported, mislabelled acknowledgements, foreign index records trusted, crash recorded as "completed", validation rules dropped, path-traversal check removed, body-size limit removed, four simulator physics bugs). Result: **detected=23 missed=0**.
Development findings from this process, all fixed: the first mutation round missed 3 gaps (a path-traversal test that only went up one directory, no test for the crash path of the session index, no test for acknowledgement labelling).
The UI suite also caught a real regression of mine (a CSS edit made cards half-width on a phone, 85 px horizontal overflow); fixed and re-verified.

## Known limitations (not claimed to work)
* **No hardware**: the ESP32 does not serve this REST API yet. The endpoint names/shapes are defined (docs/API_CONTRACT.md) and the dashboard is display-only, but connecting it to a real board is unverified.
* **Windows not tested.** The Python code, PowerShell scripts and instructions were not run on Windows. UI tests ran only in Chromium (Linux); Firefox, Safari and mobile browsers were not tested (the 420 px layout was tested in desktop Chromium).
* The **simulator is an arbitrary model** (see `simulator.py` header), not a model of the real APDS-9960, lamp or optics. Its numbers must not be quoted as results. The `sim_compensation_demo` profile has models that match the simulator's own physics; they are NOT validated on hardware.
* **Physical units** (uW/cm2/nm) cannot appear in the dashboard with the shipped profiles - that needs a reference-calibrated REAL profile (Phase 3 rule). That display path is covered by Phase-3 unit tests, not by the dashboard tests.
* Phase-3 behaviour worth knowing: the first failed poll of a sensor already raises SENSOR_FAULT (the hub reports the raw error until three failures mark it DISCONNECTED).
* Time scale > 1 speeds up *simulated* time; CSV `t_ms` is simulated time, `wall_utc` is the real clock when the row was written.
* No authentication or HTTPS: the server binds to 127.0.0.1 by default. Do not expose it to a network.
* History for the live graph keeps the last 7200 samples; session CSV files are not truncated.
