# Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| `ModuleNotFoundError: lumenest` when running Python | script run outside the project | run from the project root; tests add `core_python` to the path automatically (`tests/conftest.py`). For your own scripts set `PYTHONPATH=core_python` (PowerShell: `$env:PYTHONPATH="core_python"`) |
| `pytest` not found | not installed | `python -m pip install -r requirements.txt` |
| `test_vectors_regenerate_identically` fails | golden vectors are stale after a code change | `python conformance/generate_golden.py`, review the diff, rerun the tests |
| C++ tests skipped | `g++` not installed | optional on Windows (install MSYS2 + mingw-w64-gcc); Python suite is the primary one |
| `CalibrationError: content_hash mismatch` | profile file edited by hand | re-export it with `export_profile_json` |
| `CalibrationError: profile ... expects gain ..` | profile and sensor configuration differ | use a profile made for the same gain/ATIME or change `ValidationConfig` |
| `SourceMixError` / `ENGINE_SOURCE_MIX` | SIMULATED and REAL readings fed to one engine | use separate engine instances / sessions |
| `DatasetSourceError` | file in the wrong folder or with a wrong header | simulated -> `data/simulated/sim_*.csv`, real -> `data/real/real_*.csv` |
| Display shows `REL ... a.u.` instead of `uW/cm2/nm` | profile is not reference-calibrated (by design) | do the reference calibration, see checklist section 3 |
| Always `SATURATED` on hardware | too much light for gain/ATIME | add the neutral-density window, lower gain, shorten integration (change ATIME and the profile together) |
| `INVALID` with a steady head | accelerometer magnitude outside 0.85-1.15 g (vibration) or ambient/blue-green screening | check mounting, `TiltConfig.mag_*`, `ambient_clear` procedure |
| Dashboard page stays blank / "Cannot reach the Lumenest backend" | `run_dashboard.py` not running or other port | start it again; check the port printed in the console; try `--port 8766` |
| `cannot start the web server ... Is another copy already running?` | port 8765 in use | close the other copy or use `--port` |
| Settings revert after restart | `config/app_settings.json` not writable | check folder permissions; the console prints a WARNING when the file could not be used |
| Nothing is logged to CSV | no session running | press **Start** in *Session & data* (live monitoring works without a session, dose and logging need one) |
| Alert takes long to appear in the simulator | low-alert duration is 60 s at 1x speed | set *Simulation speed* to 10x or the duration to 10 s |
| UI tests: "puppeteer-core not installed" | optional | `cd ui_tests; npm install` and set `CHROME_PATH` on Windows |
| Hardware tab: **NOT ACTIVE** | backend started without `--sensors device` | use `start_emulator.ps1` or `start_hardware.ps1` |
| Hardware state **REFUSED**, "announces src=..." | device and backend disagree on the data source | REAL board needs `--source real`; emulator needs `--source simulated`; then press *Connect* |
| Hardware state **DISCONNECTED**, "cannot open COM5" | port busy (Arduino serial monitor open), wrong port, no driver | close other programs, check Device Manager, install the CP210x/CH340 driver, check `Ports` list on the Hardware tab |
| "pyserial is not installed" | optional dependency missing | `python -m pip install pyserial` (or re-run `scripts\install.ps1`) |
| Hardware state **STALLED** repeatedly | board not sending (crash, wrong baud, brown-out) or cable | check the serial monitor at 115200 baud, USB power, `stall_timeout_s` |
| Many `bad_crc` / `bad_json` rejects | electrical noise, wrong baud, two programs reading the port | shorter cable, 115200, close other serial programs |
| `source_mismatch` 409 in the API | a request tried to use data of the other source | each backend serves one source; start a second backend on another `--port` |
| Analysis: "missing source header" / "mixed sources" | study file not written by the tools or edited by hand | create files with `write_study` / the demo generator; header `# source=SIMULATED|REAL` and a `source` column are required |
| E3 verdict `NOT_BLINDED` | no valid commit of the device results before unblinding | *Commit (freeze)* the device file first; reference metadata needs `unblinded_utc` later than the commit |
| Calibration: "need at least 6 levels that passed the quality gates" | levels excluded (noise, drift, temperature, rejected samples) | read the *Problems* column, wait for warm-up, hold the lamp steady, recapture |
| Calibration history shows **CHAIN BROKEN** | `calibration/history.jsonl` was edited or truncated | restore it from a backup; do not edit it |
| Candidate shows RELATIVE UNITS ONLY on real data | reference metadata incomplete, or held-out error > 15 % | enter instrument, serial and calibration date; improve levels / degree; this is by design |
| Self-check **FAIL**: "Phase-3 core unchanged" | a frozen file was modified | restore it from the release ZIP |
| Long run / fault campaign "not available" | REAL backend | these drive the simulator; start a SIMULATED backend |
| Browser shows an old page after an update | cached JS | hard-refresh (Ctrl+F5) |
