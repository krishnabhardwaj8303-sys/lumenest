# Phase 6 report - hardware integration and ESP32 communication

Status: **communication layer implemented and tested against a SIMULATED emulator only. Nothing has been run on an ESP32, a MYOSA board, a USB serial port or a WiFi link.**

## What was built
| Area | Files |
|---|---|
| Wire protocol LUMENEST/1 (JSON lines, CRC-32, strict schema) | `core_python/lumenest_hw/protocol.py` |
| Transports: serial (pyserial), TCP, HTTP polling (ESP32 REST), in-memory | `.../transport.py` |
| SIMULATED ESP32 emulator with fault injection | `.../emulator.py` |
| HardwareBridge: handshake, watchdog, reconnection (exponential back-off), invalid-frame rejection, source check | `.../bridge.py` |
| Hardware configuration (`config/hardware.json`, validated, atomic save) | `.../config.py` |
| REST `/api/hardware/*` (status, ports, config, connect, disconnect, emulator fault/controls) | `core_python/lumenest_app/hardware_api.py` |
| Service device mode (`--sensors device --device serial:COM5 | tcp:HOST:PORT | http://HOST | emulator`) | additive edits in `service.py`, `__main__.py`, `ext.py` |
| Device firmware: protocol header (pure C++) + Arduino sketch (serial, optional TCP/REST) | `firmware_device/` |
| Dashboard Hardware tab | `dashboard/frontend/view_hardware.js` |
| Tests | `tests/hardware/` (80), `scripts/mutations_p6.py` |

## Design decisions
* **PC runs the tested engine; the board streams raw frames.** The Python Phase-3 engine processes frames; the ESP32 only reads sensors (Phase-3 drivers) and sends them. Nothing from Phase 3 was changed.
* **Frame-driven engine, bridge clock.** Each accepted frame updates the feed and triggers one engine tick stamped with the PC's monotonic clock; device uptime is diagnostic only (a reboot cannot rewind engine time). `LumenestService.tick()` gained an optional `now_ms`; with no argument it behaves exactly as in Phase 4.
* **Outages are honest.** With no fresh frame the bridge expires the feed, so the engine sees TIMEOUT readings -> SENSOR_FAULT, and the Phase-3 dose rules pause integration and refuse to bridge long gaps. (A test found that re-using an aged sample added phantom dose; fixed by expiring the feed.)
* **Protocol rejection covers malformed frames only** (bad CRC / JSON / schema, non-finite numbers, over-long line, replayed sequence, wrong source, unknown type). Well-formed but physically odd values (negative counts, saturation) are forwarded so Phase-3 validation reports INVALID / SATURATED rather than the data silently disappearing.
* **Source isolation.** The data source is fixed by the backend (`--source`), not by a config file. A device announcing the other source in `hello` is REFUSED (no automatic retry); 3 consecutive wrong-source frames also refuse; the emulator cannot be used with a REAL backend; `/api/ingest` is disabled in device mode so two feeders can never mix.
* **Reboot detection is conservative:** a sequence restart is accepted only at seq 0 with uptime going back, or after a new `hello`; otherwise a lower sequence number is a replay and is dropped (the first version accepted a replayed seq 1; caught by a test).
* **Real ambient light is not measured by the sketch** (`amb = -1`): ambient-contamination detection therefore only works with simulated data until a dark-reading procedure is added on hardware.

## Test evidence (`docs/test_evidence/phase6/`)
| Check | Result |
|---|---|
| All Python tests (incl. browser wrapper) | **479 passed**, 0 failed |
| New Phase-6 tests | 80 (protocol 22, C++<->Python wire conformance 6, transports + config 11, emulator 7, bridge 26, REST + real-time threads 8) |
| C++ wire format: frames built by the device header are parsed by the Python parser (values compared); CRC-32 equals `zlib` on a corpus; Python commands parsed by the C++ parser; bad-CRC / out-of-range rejected; NaN never emitted; tiny buffer fails cleanly | passed |
| Device sketch compile-check against host stubs (serial-only and WiFi variants) | OK - **syntax/type only** |
| Phase-3 C++ conformance (0 mismatches) + unit tests (24,088 checks) | PASSED; Phase-3 files byte-identical (hash test) |
| Mutation: Phase 3 C++ / Phase 4 app / Phase 5 | 25/25, 23/23, 33/33 detected |
| **Mutation: Phase 6** (34 bugs incl. 4 in the C++ header) | **34 / 34 detected** (first run 32: a missing emulator-fault unit test and a weak bool-as-number test; both fixed) |
| Browser UI (desktop + mobile) | **23 / 23 passed** (+4 Hardware-tab tests) |
Screenshots: `docs/screenshots/14_hardware_emulator.png`, `15_hardware_stalled.png`, `16_live_sensor_fault_from_bridge.png`, `17_hardware_mobile.png`.

## Not verified (pending real hardware)
Serial port opening/permissions/USB reset behaviour, WiFi TCP/REST, `LumenestDevice.ino` on a real ESP32 (timing, buffer sizes, I2C), real sensor frame rates, pin/address VERIFY items in `board_config.h`, behaviour when a real cable is pulled. All are listed in `docs/HARDWARE_INTEGRATION_CHECKLIST.md`.
