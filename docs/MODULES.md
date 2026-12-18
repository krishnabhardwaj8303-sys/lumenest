# Module reference (A1-A8 + engine)

| ID | Python file | C++ header | Unit tests | What it does |
|---|---|---|---|---|
| A1 | `sensors/base.py`, `monitor.py`, `mock.py` | `lumenest_sensors.h`, `lumenest_channel_monitor.h` | `test_a1_sensors.py` | Hardware-independent interfaces, mocks with fault injection, per-sensor connection state (UNKNOWN/OK/DEGRADED/DISCONNECTED/STALE), polling hub with own intervals |
| A2 | `validation.py` | `lumenest_validation.h` | `test_a2_validation.py` | VALID / SENSOR_FAULT / SATURATED / IMPLAUSIBLE / AMBIENT_CONTAMINATED with reason bits; APDS-9960 full-scale from ATIME |
| A3 | `tilt.py` | `lumenest_tilt.h` | `test_a3_tilt.py` | Tilt/pitch/roll from MPU6050, limit with hysteresis, moving-head detection. No numerical correction |
| A4 | `calibration.py` | `lumenest_calibration.h` | `test_a4_calibration.py` | Profiles with versioning + reference metadata, relative response, physical units only when allowed, fitting with train/held-out split (PC) |
| A5 | `compensation.py` | `lumenest_compensation.h` | `test_a5_compensation.py` | Runtime tilt/temperature switches; applied only with a validated model and usable input |
| A6 | `dose.py` | `lumenest_dose.h` | `test_a6_dose.py` | Trapezoidal dose, pauses on invalid, no integration across gaps, uint32 wrap, unit lock, session control |
| A7 | `alerts.py` | `lumenest_alerts.h` | `test_a7_alerts.py` | Strict-priority state machine, 60 s sustained-low rule, hysteresis, debounce, acknowledge, event ring |
| A8 | `display.py` | `lumenest_display.h` | `test_a8_display_buzzer.py` | 8x21 OLED layout, OLED simulator, three buzzer patterns, buzzer controller |
| - | `engine.py` | `lumenest_engine.h` | `integration/test_engine.py` | Chains A1-A8; refuses SIMULATED/REAL mixing |
| - | `datasets.py` | - | `test_datasets.py` | Single-source dataset files |

## Key defaults (all PROVISIONAL until measured; each is configurable and cross-checked Python == C++ by `defaults.csv`)
saturation 98 % of full scale, clear >= 0.5 x max(R,G,B), ambient <= 20 % of clear, tilt limit 10 deg (+2 deg hysteresis),
accelerometer magnitude 0.85-1.15 g, low-alert duration 60 s, low hysteresis 5 %, recovery hold 2 s, dose gap limit 5 s.
Set your own values from bench data; the 10 deg tilt limit and the low threshold in particular are placeholders.

## Behaviour decisions worth knowing
* Reposition vs invalid: tilt beyond limit -> REPOSITION; bumped head, ambient light, implausible counts -> INVALID; saturation -> SATURATED.
* An IMU fault is SENSOR_FAULT when `imu_required` (default), because placement cannot be checked.
* A sample that is not usable resets the low-irradiance timer; low light is never claimed from unusable data.
* Compensation divides the relative response before calibration: `value = poly(rel / tilt_factor / temp_factor)`.
* Changing profile between relative and physical units requires restating the low threshold and resets the dose session.

## Phases 5-8
| Package | Role |
|---|---|
| `lumenest_analysis` | stats, source-strict study I/O, E1, E2, E3, report export, SIMULATED study generators |
| `lumenest_hw` | LUMENEST/1 protocol, transports, ESP32 emulator, HardwareBridge, hardware config |
| `lumenest_calib` | calibration workflow + capture gates, hash-chained history, ambient rule validation, data quality, stability, fault campaign, long runs |
| `lumenest_app` (new files) | `ext.py` (extension mechanism), `analysis_api.py`, `calibration_api.py`, `reliability_api.py`, `hardware_api.py`, `system_api.py` |
| `firmware_device` | `lumenest_proto.h` (wire protocol, host-verified), `LumenestDevice.ino` (UNTESTED ON HARDWARE), host stubs |
