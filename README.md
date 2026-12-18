# Lumenest

**A calibrated, continuous phototherapy irradiance monitor for neonatal-care equipment, built on the MYOSA platform.**
Team Varishtha, Guru Ghasidas Vishwavidyalaya, Bilaspur | IEEE MYOSA 7.0 (IEEE APSCON 2027) | software release 1.0.0

> **Bench study only. Not a medical device.** Lumenest never controls phototherapy equipment, and no infants or patients are involved.
> **Honesty note:** every number produced by this repository so far comes from a *simulator or an emulated ESP32*. Real-hardware results are reported separately in [the blog, "Evaluation plan and results status"](Lumenest/lumenest-phototherapy-monitor.md) and only after they are measured.

![Lumenest live dashboard](Lumenest/lumenest-dashboard-normal.png)

## The problem in one paragraph
Phototherapy treats newborn jaundice only if enough blue light reaches the baby. Audits found that only 31% of 58 Indian units and 6% of 63 Nigerian units delivered acceptable irradiance; lamps age and the geometry changes with no visible warning, while radiometers are costly and used for spot checks only. Lumenest asks a practical question: *how far can careful optics, lamp-specific calibration and the MYOSA tilt and temperature sensors take an APDS-9960 build towards a trustworthy pass/fail check?*

## Read in this order
| Step | Document | What you get |
|---|---|---|
| 1 | [Lumenest/lumenest-phototherapy-monitor.md](Lumenest/lumenest-phototherapy-monitor.md) | The MYOSA project blog: overview, demo, features, usage, tech stack |
| 2 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the engine, simulator, bridge and dashboard fit together |
| 3 | [docs/TECHNICAL_README.md](docs/TECHNICAL_README.md) | Install, run, two-minute tour, folder layout |
| 4 | [docs/HARDWARE_INTEGRATION_CHECKLIST.md](docs/HARDWARE_INTEGRATION_CHECKLIST.md) | Exactly what still needs the MYOSA board |
| 5 | [FINAL_TESTING_REPORT.md](FINAL_TESTING_REPORT.md) | 614 tests, 169 mutation checks, what was and was not verified |
| 6 | [PHASE5_REPORT.md](PHASE5_REPORT.md) ... [PHASE8_FINAL_REPORT.md](PHASE8_FINAL_REPORT.md) | Development history, defects found and fixed |

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: see docs/INSTALL_WINDOWS.md
pip install -r requirements.txt
python run_dashboard.py --selfcheck                    # installation check
python run_dashboard.py                                # opens http://127.0.0.1:8765/ (SIMULATED data)
python -m pytest tests -q                              # full test suite
```

## MYOSA parts used
ESP32 motherboard, APDS9960 (primary light sensor), MPU6050 (tilt validity), SI7021 (temperature drift), SSD1306 OLED, Actuator board (buzzer).

## Repository map
```
Lumenest/               MYOSA blog (.md), cover image, screenshots, demo video
core_python/            reference engine, simulator, analysis, hardware bridge, calibration tools
firmware/               C++ twin of the engine + driver code (verified on PC, not yet on a board)
firmware_device/        ESP32 streaming sketch + wire protocol (compile-checked only)
dashboard/frontend/     display-only web UI
conformance/            golden test vectors shared by the Python and C++ engines
tests/ ui_tests/        pytest suites and real-browser UI tests
docs/                   guides, API reference, evidence
```

## Licence
MIT (see [LICENSE](LICENSE)). Literature values such as 30 uW/cm2/nm are context only; Lumenest does not prescribe treatment.
