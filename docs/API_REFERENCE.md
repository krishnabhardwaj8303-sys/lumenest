# Lumenest REST API reference (v1, backend 1.0.0)

Base URL `http://127.0.0.1:8765` (local only; there is **no authentication**, never expose the port to a network). All responses are JSON
(`Cache-Control: no-store`) except the CSV / Markdown exports. Errors always have the shape
`{"error": {"code": "...", "message": "...", "details": ...}}` with the HTTP status in the table below. Request bodies are JSON objects
(max 1 MB); unknown fields in settings are refused with a list of problems. The dashboard polls `/api/state` once per second.

**Data source rule:** every backend serves exactly one source (`SIMULATED` or `REAL`, fixed by `--source`). Files, reports, profiles
and sessions of the other source are not reachable through any endpoint; mixing is refused (HTTP 409 `source_mismatch`).
The tables are checked by `tests/docs/test_api_reference.py` against the running server and the source code.

## Core (Phase 4, unchanged)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness, versions, source, mode, loop state |
| GET | `/api/state` | everything the Live tab shows (reading, dose, session, tilt, temperature, alert, sensors, profile, `hardware` block in device mode) |
| GET | `/api/history` | samples since `?since=N&limit=M` (incremental polling) |
| GET | `/api/alerts` | current alert + event history (`?limit=`) |
| POST | `/api/alerts/ack` | acknowledge the current alert (409 if none) |
| POST | `/api/session/start` | start a session (409 on invalid transition) |
| POST | `/api/session/stop` | stop the session |
| POST | `/api/session/reset` | reset the session (only when stopped) |
| GET | `/api/sessions` | historical session records of this source |
| GET | `/api/sessions/<id>/export.csv` | CSV of a past session (`# source=` header) |
| GET | `/api/export.csv` | CSV of the current session |
| GET | `/api/settings` | current settings |
| POST | `/api/settings` | partial update (`low_threshold`, `low_duration_ms`, `tilt_limit_deg`, `sampling_interval_ms`, `profile_id`, `temp_comp`, `tilt_comp`, ...); 400 lists every problem |
| GET | `/api/profiles` | calibration profiles known to this backend |
| GET | `/api/sim` | simulator controls (internal-simulator mode only) |
| POST | `/api/sim` | set simulator controls (LED, distance, tilt, ambient, noise, saturation, disconnects, invalid samples, warm-up, time scale) |
| POST | `/api/sim/scenario` | load a named scenario |
| POST | `/api/sim/action` | `reset_defaults`, ... |
| POST | `/api/ingest` | feed readings from an external program (`--sensors external`; `source` must equal the backend source; disabled in device mode) |

## Analysis - E1 / E2 / E3 (Phase 5)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/analysis/datasets` | study files of this backend's source (`<data>/<source>/studies`) |
| POST | `/api/analysis/demo` | write SIMULATED demo studies (`{"seed": 1}`); 409 on a REAL backend |
| POST | `/api/analysis/run` | `{"kind": "e1\|e2\|e3", "dataset": "file.csv", "reference": "file.csv" (e3), "params": {...}}` -> saved report |
| POST | `/api/analysis/commit` | freeze an E3 device-results file before unblinding (`{"dataset": "..."}`) |
| GET | `/api/analysis/reports` | saved reports (E1/E2/E3/REL/CAL) of this source |
| GET | `/api/analysis/reports/<rid>` | one report (JSON) |
| GET | `/api/analysis/reports/<rid>/export.json` | report download (also `export.csv`, `export.md`) |

## Calibration (Phase 7)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/calibration/profiles` | all profile versions with hashes, source, units, reference details |
| GET | `/api/calibration/profiles/<pid>/<ver>` | one profile as JSON text |
| POST | `/api/calibration/profiles/import` | `{"profile_json": "..."}`; refused if its data source differs from the backend's |
| POST | `/api/calibration/profiles/compare` | `{"a": {"id","version"}, "b": {...}}` |
| GET | `/api/calibration/history` | append-only history + chain verification result |
| GET | `/api/calibration/capture-config` | quality-gate limits (placeholders) |
| GET | `/api/calibration/sessions` | sessions + running capture |
| POST | `/api/calibration/sessions` | `{"profile_id", "lamp_type", "operator", "reference": {instrument, model, serial, calibration_date, traceability}}` |
| GET | `/api/calibration/sessions/<sid>` | session with levels, capture progress, candidate |
| POST | `/api/calibration/sessions/<sid>/capture` | `{"level_id", "reference", "n_samples"}` (operator-entered reference value) |
| POST | `/api/calibration/sessions/<sid>/abort` | abort the running capture |
| POST | `/api/calibration/sessions/<sid>/discard` | `{"level_id"}` |
| POST | `/api/calibration/sessions/<sid>/finalize` | `{"degree", "heldout_fraction", "min_levels"}` -> candidate (422 if too few good levels) |
| POST | `/api/calibration/sessions/<sid>/accept` | save the candidate as a new immutable version (409 otherwise) |
| POST | `/api/calibration/sessions/<sid>/reject` | discard the candidate |
| GET | `/api/calibration/ambient/conformance` | check the ambient-contamination rule against its threshold (SIMULATED check) |
| POST | `/api/calibration/ambient/evaluate` | labelled samples study `{"dataset"}` -> sensitivity / specificity report |

## Reliability (Phase 7)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/reliability/sessions` | recorded session CSVs of this source |
| POST | `/api/reliability/quality` | `{"file"}` -> 13 data-quality checks |
| POST | `/api/reliability/stability` | `{"file", "start_s", "end_s"}` -> warm-up, drift, noise, Allan deviation |
| POST | `/api/reliability/faults` | run the fault/recovery campaign (SIMULATED backends only) |
| POST | `/api/reliability/longrun` | `{"hours", "seed", "warmup", "inject_faults"}` background run (SIMULATED only) |
| GET | `/api/reliability/longrun` | progress / result of the long run |
| GET | `/api/reliability/ambient` | ambient-rule conformance table |

## Hardware bridge (Phase 6)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/hardware/status` | bridge state, device info, counters, rejected frames, events (`"bridge": false` when not in device mode) |
| GET | `/api/hardware/ports` | serial ports found (needs pyserial) |
| GET | `/api/hardware/config` | `hardware.json` contents |
| POST | `/api/hardware/config` | validated, saved atomically, applied at next (re)connect |
| POST | `/api/hardware/connect` | connect / retry (also clears REFUSED) |
| POST | `/api/hardware/disconnect` | disconnect and pause automatic reconnection |
| POST | `/api/hardware/emulator/fault` | emulator only: `{"fault": "stalled\|corrupt_pct\|garbage_pct\|duplicate_pct\|drop_pct\|overlong_pct\|wrong_source\|reboot", "value": n}` |
| POST | `/api/hardware/emulator/controls` | emulator only: simulator controls of the emulated device |

## System
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/system/info` | versions, mode, source, profiles, pyserial, extensions |
| GET | `/api/system/selfcheck` | runtime self-check (data folder, profiles, source isolation, frozen Phase-3 core hashes) |

## Status codes
200 ok - 400 invalid input (`bad_request`, `invalid_settings`, ...) - 404 unknown endpoint or resource - 405 method not allowed - 409 conflict
(`source_mismatch`, `conflict`, `ingest_disabled`, `no_bridge`) - 413 body too large - 422 insufficient data (calibration) - 500 internal (a bug: please report).

## ESP32 compatibility
The ESP32 does **not** serve this API. The board streams raw sensor frames (protocol LUMENEST/1, `docs/HARDWARE_CONNECTION.md`) and the PC
runs the engine. The Phase-3 C++ core (`firmware/lumenest_core`) can run on the board and is conformance-tested against the Python reference,
but no REST server for it has been built.
