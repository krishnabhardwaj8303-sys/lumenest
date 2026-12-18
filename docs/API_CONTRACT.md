# Common API contract (PC Python <-> ESP32 C++)

The Python package `core_python/lumenest` is the **reference**. `firmware/lumenest_core/src` is its C++ twin.
Same names, same integer codes, same behaviour; equivalence is checked by `conformance/vectors/` (see TESTING_REPORT).

## Functions and classes

| Module | Python | C++ |
|---|---|---|
| A1 interfaces | `LightSensor`, `ImuSensor`, `TempSensor`, `Display`, `Buzzer` | `LightSensorIf`, `ImuSensorIf`, `TempSensorIf`, `DisplayIf`, `BuzzerIf` |
| A1 monitoring | `ChannelMonitor`, `SensorHub`, `effective_status` | same names |
| A2 | `validate_light_sample(reading, cfg)`, `validate_temperature` | same names |
| A3 | `TiltValidator.update(status, ax, ay, az)` | `TiltValidator::update(...)` |
| A4 | `CalibrationProfile`, `relative_response`, `apply_calibration`, `ProfileStore`, `export_compact`, fitting tools | `CalibrationProfile`, `parse_compact`, `CalibrationStore`; **fitting is PC-only** |
| A5 | `apply_compensation(...)`, `CompensationSwitches` | same names |
| A6 | `DoseIntegrator` (`start/stop/reset/add_sample`) | same names |
| A7 | `AlertMachine.update(AlertInput)`, `acknowledge`, `events` | `AlertMachine::update`, `acknowledge`, `event_at(i)` |
| A8 | `format_display`, `buzzer_is_on`, `BuzzerController`, `OledSimulator` | `format_display`, `buzzer_is_on`, `BuzzerController` |
| Engine | `LumenestEngine.process(now, light, imu, temp)` | `Engine::process(now, light, imu, temp, out)` |

## Numeric codes (identical in both languages; `types.py` / `lumenest_types.h`)
SensorStatus 0 OK,1 NOT_RESPONDING,2 BUS_ERROR,3 TIMEOUT. Validity 0 VALID,1 SENSOR_FAULT,2 SATURATED,3 IMPLAUSIBLE,4 AMBIENT_CONTAMINATED.
TiltState 0 OK,1 OUT_OF_RANGE,2 UNRELIABLE,3 FAULT. Unit 1 RELATIVE,2 PHYSICAL.
AlertState 0 INITIALIZING,1 NORMAL,2 LOW_IRRADIANCE,3 REPOSITION,4 INVALID,5 SATURATED,6 SENSOR_FAULT.
**Priority: SENSOR_FAULT > SATURATED > INVALID > REPOSITION > LOW_IRRADIANCE > NORMAL.**
BuzzerPattern 0 NONE,1 LOW,2 INVALID_POSITION,3 SENSOR_FAILURE. DataSource 0 SIMULATED,1 REAL.

## Time
All timestamps are `uint32` milliseconds with wrap-around (`elapsed_ms(prev, cur) = (cur - prev) mod 2^32`). Time going backwards or standing still is rejected by the dose integrator.

## Calibration profile
JSON (PC): schema in `calibration.py`, versioned (`profile_version` MAJOR.MINOR.PATCH + `revision`), SHA-256 content hash verified on import, `reference` block with instrument/model/serial/calibration date/traceability/held-out error.
Compact text (device): `export_compact()` -> `key=value` lines read by `parse_compact()` (unknown keys are refused).
**Physical units only if** data_source == REAL, calibrated against a named reference, >=3 training and >=1 held-out points, held-out mean error <= 15 %.

## SIMULATED vs REAL
Every reading and output carries `source`. `LumenestEngine`/`Engine` refuse to process a mixture (`SourceMixError` / `ENGINE_SOURCE_MIX`). Datasets are single-source files in `data/simulated` or `data/real` (see `datasets.py`).

## ESP32 resource rules for the core
Header-only; no heap (`new/malloc`), no exceptions, no STL, no `String`; fixed arrays only (event ring = 32, profile store = 4 profiles, 8x21 display buffer). Enforced by `tests/conformance/test_golden.py::test_cpp_core_uses_no_heap_exceptions_or_stl`.
Measured `sizeof` on the PC build (double): Engine 864 B, AlertMachine 360 B, DoseIntegrator 96 B, CalibrationProfile 200 B, CalibrationStore 808 B, SensorHub 240 B. These are static RAM figures only; flash size and run time on the ESP32 have NOT been measured.

## Dashboard / REST (implemented on the PC in Phase 4; ESP32 firmware does NOT serve it yet)
All responses are JSON (`Cache-Control: no-store`); errors always look like `{"error": {"code", "message", "details"}}`.
| Method + path | Purpose |
|---|---|
| GET `/api/health` | liveness, version, source, mode |
| GET `/api/state` | everything the dashboard shows (reading, dose, session, tilt, temperature, alert, sensors, compensation, profile, display lines, settings) |
| GET `/api/history?since=N&limit=M` | samples with `seq > N` (incremental polling); `truncated` if the client missed old data |
| GET `/api/alerts?limit=N` | current alert + timestamped event history (newest first) |
| POST `/api/alerts/ack` | acknowledge (409 if nothing to acknowledge) |
| POST `/api/session/start` `stop` `reset` | session control (409 on invalid transitions) |
| GET `/api/sessions`, `/api/sessions/<id>/export.csv`, `/api/export.csv` | session records; CSV of a past / the current session (404 if none) |
| GET/POST `/api/settings` | read / partially update (400 with a list of problems) |
| GET `/api/profiles` | calibration profiles |
| PC only: GET/POST `/api/sim`, POST `/api/sim/scenario`, `/api/sim/action`, POST `/api/ingest` | simulator control; external reading feed (`source` must equal the backend's source, else 409) |
The `source` field (SIMULATED/REAL) is part of `/api/state`, every CSV row, every session record and every ingest payload.

## Phases 5-8
The complete, test-checked endpoint list is in `docs/API_REFERENCE.md`. The ESP32 still does not serve REST; it streams LUMENEST/1 frames (`docs/HARDWARE_CONNECTION.md`).
