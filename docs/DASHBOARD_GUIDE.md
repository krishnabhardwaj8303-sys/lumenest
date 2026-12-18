# Dashboard guide (Phase 4)

Start: `python run_dashboard.py` (PowerShell: `powershell -ExecutionPolicy Bypass -File scripts\start_dashboard.ps1`) -> http://127.0.0.1:8765/
Options: `--port 8766`, `--seed 1` (reproducible noise), `--no-browser`, `--sensors external` (readings arrive by `POST /api/ingest`), `--source real` (only with `--sensors external`).

## What is on the page
| Area | Shows | Comes from |
|---|---|---|
| Top bar + yellow banner | LUMENEST, data source badge (SIMULATED/REAL), connection state, simulated instrument time | `/api/state` (`source`, `simulated`) |
| System status | one of INITIALIZING, NORMAL, LOW_IRRADIANCE, REPOSITION, INVALID, SATURATED, SENSOR_FAULT; buzzer; Acknowledge button; low-timer bar | Phase-3 `AlertMachine` |
| Live response | relative response (a.u.) or uW/cm2/nm if the profile is reference calibrated; "NOT COUNTED" with the reason | Phase-3 engine |
| Dose | relative dose index (or integrated dose), valid / paused / gap seconds | Phase-3 `DoseIntegrator` |
| Session | duration (running time only), state, record number | service |
| Tilt, Temperature | MPU6050 tilt + state vs limit; SI7021 temperature | engine |
| Calibration profile | id, version, units, fit-data source | `ProfileStore` |
| Response vs time | line (valid samples), threshold, red ticks (not counted), shaded bands (alert active); window 1/5/15 min/all | `/api/history` |
| Sensors | connection state of each sensor, sample validity + reasons, raw counts, compensation status | engine + `SensorHub` |
| Instrument display | the exact 8x21 text the OLED would show | Phase-3 `format_display` |
| Alerts | timestamped history (sim time + UTC), acknowledgements | engine event ring |
| Session & data | Start / Stop / Reset (click twice), Export CSV, history table with CSV per session | recorder |
| Settings | sampling interval, low threshold, low-alert duration, tilt limit + hysteresis, calibration profile, temperature/tilt compensation, tilt sensor required | validated by `settings.py`, saved to `config/app_settings.json` |
| Simulator controls | see below | `VirtualRig` |

## Simulator controls
LED intensity, distance, head tilt, ambient light, sensor noise, room temperature, invalid-sample rate + type (negative, nan, inconsistent, wrong_config, bus_error), ND window, LED warm-up drift, ambient measurement available, disconnect light/tilt/temperature sensor, simulation speed (1-20x), buttons Bump head / Restart warm-up / Defaults, and scenarios: normal, low_light, tilt_test, saturation, contamination, disconnect, invalid_burst, warmup.
Tip: set speed to 10x and the low-alert duration to 10 s to see LOW_IRRADIANCE within a few seconds.

## Files written
* `data/simulated/sim_session_NNN_<time>.csv` (first line `# source=SIMULATED`), one row per sample while a session is running; index `sim_sessions_index.json`.
* `config/app_settings.json`: settings + a few simulator controls (fault injections are never saved).

## Tabs (Phases 5-8)
* **Live** - the Phase-4 dashboard. **Analysis** - E1/E2/E3 on study files of this backend's source, reports and exports.
* **Calibration** - reference calibration sessions, profile versions, hash-chained history. **Reliability** - data quality, stability, fault campaign, long runs.
* **Hardware** - bridge status, connection settings, rejected frames, events; emulator fault injection. **System** - versions and self-check.
The orange SIMULATED banner / badge is shown on every tab whenever the backend serves SIMULATED data.
