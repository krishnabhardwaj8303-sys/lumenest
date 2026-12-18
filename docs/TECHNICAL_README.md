# LUMENEST 1.0.0 - phototherapy irradiance monitor: software + hardware prototype

Bench-study software for a calibrated, continuous phototherapy irradiance monitor (Team Varishtha, IEEE MYOSA 7.0).
**Not a medical device. Never controls phototherapy equipment. No patients or infants are involved. All data in this repository is SIMULATED.**

![dashboard](screenshots/01_dashboard_normal.png)

## What exists and what has been verified
| Part | State |
|---|---|
| Phase-3 engine (validation, tilt, calibration, compensation, dose, alerts, display) - Python reference + C++ twin | tested; C++ conformance 0 mismatches; **unchanged** (hash-checked on every self-check) |
| Dashboard (Live, Analysis, Calibration, Reliability, Hardware, System tabs), PC simulator, REST API | tested in a real Chromium (desktop + 420 px mobile) |
| E1 / E2 / E3 pipelines, reports (JSON / CSV / Markdown) | tested on SIMULATED data only |
| Hardware bridge + LUMENEST/1 protocol + emulated ESP32, device firmware sketch | bridge/protocol tested against the **emulator**; sketch only **compile-checked**; **never run on a board** |
| Calibration workflow, profile versions, history, quality / stability / fault / long-run tools | tested with SIMULATED data and labelled fixtures |
| Real measurements, real calibration, real reference radiometer data | **none exist** - see `docs/HARDWARE_INTEGRATION_CHECKLIST.md` |

## Install and run (Windows, PowerShell)
Python 3.10+ from python.org (tick *Add python.exe to PATH*). Then, in the unzipped folder:
```powershell
cd C:\path\to\LUMENEST
powershell -ExecutionPolicy Bypass -File scripts\install.ps1      # venv + dependencies + self-check
.\scripts\start_dashboard.ps1                                     # simulator, opens http://127.0.0.1:8765/
.\scripts\start_emulator.ps1                                      # emulated ESP32 behind the hardware bridge (SIMULATED)
.\scripts\start_hardware.ps1 -Port COM5                           # REAL board over USB serial (UNTESTED ON HARDWARE)
python -m pytest tests -q                                         # test-suite
```
Linux/macOS: `scripts/install.sh`, `scripts/start_dashboard.sh [--sensors device --device emulator]`. Details: `docs/INSTALL_WINDOWS.md`.
> The PowerShell scripts could not be run by the developer (no Windows machine); they use the same commands that were tested on Linux.

## Two-minute tour
1. **Live**: set *Simulation speed* 10x; drag *Head tilt* to 30 -> REPOSITION; untick *ND window* -> SATURATED; *Disconnect light sensor* -> SENSOR_FAULT.
2. **Analysis**: *Generate SIMULATED demo studies*, run E1, E2, E3 - note the "SIMULATED, no claim" labelling and the E3 confusion matrix.
3. **Hardware**: restart with `start_emulator.ps1`; inject *Stop sending* or *Corrupt 30 %* and watch STALLED / rejected frames / SENSOR_FAULT / recovery.
4. **Calibration**: start a session, capture 6+ levels (type the reference reading), fit, accept -> a new SIMULATED profile version appears; the history chain stays OK.
5. **Reliability**: record a session on Live, then check data quality + stability; run the fault campaign; start a 1 h long run.
6. **System**: run the self-check.

## Layout
```
run_dashboard.py  run_analysis.py     start the dashboard / run the E1-E3 pipelines from the command line
core_python/lumenest/                 Phase-3 reference core (FROZEN)
core_python/lumenest_app/             simulator, service (engine + sessions + settings), REST server + extensions
core_python/lumenest_analysis/        Phase 5: E1/E2/E3, reports, simulated study generators
core_python/lumenest_hw/              Phase 6: protocol, transports, emulator, bridge, hardware config
core_python/lumenest_calib/           Phase 7: calibration workflow, history, quality, stability, faults, long runs
dashboard/frontend/                   display-only HTML/CSS/JS (no engine logic)
firmware/                             Phase-3 C++ core + drivers (FROZEN, UNTESTED ON HARDWARE)
firmware_device/                      Phase 6: device sketch + wire-protocol header (header verified on PC; sketch compile-checked)
config/                               profiles (relative only), hardware.json, app_settings.json (created on first use)
data/simulated|real/                  sessions, studies, reports, profiles, calibration history - strictly separated
tests/  ui_tests/  scripts/           pytest suites, real-browser tests, launchers + mutation / gate tooling
docs/                                 guides, API reference, per-phase evidence (docs/test_evidence/), screenshots/
```

## Rules built into the code
* The dashboard only displays; every status, alert, validity flag and dose value comes from the Phase-3 engine through the REST API.
* SIMULATED and REAL data never mix: backend, ingest, bridge handshake, files, reports, profiles, calibration history and API all refuse it.
* Physical units only for a REAL profile fitted to a named reference radiometer with held-out error <= 15 %; otherwise relative response / relative dose index.
* Alert priority: SENSOR_FAULT > SATURATED > INVALID > REPOSITION > LOW_IRRADIANCE > NORMAL.
* No coefficient, threshold or result is invented: acceptance limits that are not from the proposal are marked **placeholder** in code and reports.

## Documentation
`docs/API_REFERENCE.md` (every endpoint, checked by a test) - `docs/HARDWARE_CONNECTION.md` - `docs/TROUBLESHOOTING.md` - `docs/HARDWARE_INTEGRATION_CHECKLIST.md` (what still needs a board) -
`docs/DASHBOARD_GUIDE.md` - `docs/ARCHITECTURE.md` - `FINAL_TESTING_REPORT.md`, `PHASE5_REPORT.md` ... `PHASE8_FINAL_REPORT.md`.
