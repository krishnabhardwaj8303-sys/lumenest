# Architecture (Phase 3 scope)

```
 Mock sensors (PC)  --+                                     +--> OLED simulator / SSD1306
 Real drivers (ESP32) +--> SensorHub --> Engine.process() --+--> BuzzerController -> buzzer
   (A1 interfaces)        (monitoring)        |             +--> outputs (CSV rows, dashboard in Phase 4)
                                              v
   validation (A2) -> tilt (A3) -> relative response -> compensation (A5) -> calibration (A4)
                                              -> dose (A6) -> alerts (A7) -> display (A8)
```
Data flow per tick: light reading -> validity state (+ reason bits) -> orientation/tilt state -> relative response
(counts / (integration ms x gain)) -> optional validated corrections -> calibration profile (relative or physical) ->
dose integrator (valid + correctly placed samples only) -> alert machine (priority, 60 s rule) -> display + buzzer.

PC <-> ESP32: the Engine only sees readings and statuses. On the PC they come from mock sensors; on the ESP32 from
`firmware/hardware/lumenest_drivers.h`. Everything above that line is the same logic in two languages, held together by
`conformance/vectors/` (Python is the reference; the C++ runner must reproduce every output).

Data storage: CSV with a `# source=` header per file (`datasets.py`), profiles as JSON (PC) / compact key=value (device).
Dashboard communication (REST on both PC server and ESP32) is specified in API_CONTRACT.md and implemented in Phase 4.

## Phases 5-8 (additions; Phase-3 core untouched)
```
sensors:  built-in simulator | /api/ingest | HardwareBridge <- transport (serial | TCP | HTTP | emulator) <- ESP32 (LumenestDevice.ino)
          -> LumenestService.tick() -> Phase-3 engine -> sessions/CSV, REST, dashboard
extensions (/api/analysis, /calibration, /reliability, /hardware, /system) register through lumenest_app/ext.py; each is source-scoped
analysis: study CSV (+meta, +commit) --lumenest_analysis (E1/E2/E3)--> report JSON/CSV/MD in data/<source>/reports
calibration: capture (tick observer) -> gates -> Phase-3 build_profile -> candidate -> accept -> data/<source>/profiles + history.jsonl (hash chain)
```
