# Lumenest: a continuous phototherapy irradiance monitor built on MYOSA

**Team Varishtha** | Krishna Bhardwaj (lead), Manoj Kumar | Mentor: Mrs. Pragati Patharia
Dept. of Electronics and Communication Engineering, Guru Ghasidas Vishwavidyalaya, Bilaspur, Chhattisgarh | IEEE MYOSA 7.0

> **Scope and safety.** Lumenest is a bench instrument study, not a medical device. It never controls or switches phototherapy equipment. No infants, patients or clinical trials are involved. The test rig is low-voltage DC.

## Contents
1. [Abstract](#1-abstract)
2. [Why this matters](#2-why-this-matters)
3. [Prior work and what we do differently](#3-prior-work-and-what-we-do-differently)
4. [System design](#4-system-design)
5. [MYOSA hardware and how each part is used](#5-myosa-hardware-and-how-each-part-is-used)
6. [Software](#6-software)
7. [How we test without lying to ourselves](#7-how-we-test-without-lying-to-ourselves)
8. [Evaluation plan: E1, E2, E3](#8-evaluation-plan-e1-e2-e3)
9. [Results on real hardware](#9-results-on-real-hardware)
10. [Limitations and honest status](#10-limitations-and-honest-status)
11. [Reproduce it](#11-reproduce-it)
12. [References](#12-references)

## 1. Abstract
Lumenest measures blue phototherapy light at the baby's position, integrates the delivered dose over time and warns staff when irradiance stays below a set level. It uses an APDS-9960 behind a diffuser and neutral-density window, an MPU6050 to decide whether a reading is geometrically valid, an SI7021 for warm-up drift, an OLED for status and a buzzer for alerts, all on one MYOSA I2C bus. We do not claim a new sensing idea. We test whether lamp-specific calibration plus tilt and temperature handling beat a plain single-factor APDS-9960 baseline on held-out readings, and we keep each claim only if the data supports it.

## 2. Why this matters
Phototherapy is the first-line treatment for newborn jaundice, but it works only if enough blue light reaches the baby. Lamp output falls with age, and the dose changes with distance and angle. None of this is visible to the eye.

* An Indian audit found only 18 of 58 units (31%) delivering acceptable irradiance [3].
* A Nigerian survey found only 6 of 63 units above 10 uW/cm2/nm and none at intensive level [4].
* Handheld radiometers are expensive and give a spot reading, with no record over a session and no warning when geometry changes.

Our intended users are biomedical technicians and nursing staff in district hospitals who run phototherapy without a radiometer. The quantity of interest is blue-band spectral irradiance in uW/cm2/nm; about 30 is the usual benchmark for intensive phototherapy [4]. This is context only.

## 3. Prior work and what we do differently
Givans et al. built open-source meters on the APDS-9960 and the AS7265x. Their APDS-9960 version was less accurate and not generally recommended [1]. The sensor is therefore not our novelty. We test four specific ideas:

| # | Idea | How it is judged |
|---|---|---|
| i | 3D-printed head with diffuser and ND layer to fix angular response and prevent saturation | saturation checks, angular response on the rail |
| ii | Calibration per lamp type, not one universal constant | held-out error against a reference |
| iii | MPU6050 tilt and SI7021 temperature corrections, each switched on and off | E2 |
| iv | Continuous logging, time-integrated dose and a sustained-low alert | E3 and scenario tests |

The novelty claim is kept only if the compensated version beats the plain baseline on held-out readings.

## 4. System design
```mermaid
flowchart LR
  L[Blue lamp] --> H[Optical head: diffuser + ND window + APDS-9960]
  H --> V[Sample validation: saturation, ambient, fault]
  T[MPU6050 tilt] --> G[Tilt validity: INVALID / REPOSITION]
  S[SI7021 temperature] --> C[Calibration + switchable compensation]
  V --> C
  G --> C
  C --> D[Dose integration, paused when invalid]
  D --> A[Alert state machine]
  A --> O[OLED + buzzer]
  D --> W[CSV log + local Wi-Fi page]
```

Alert priority, highest first: `SENSOR_FAULT > SATURATED > INVALID > REPOSITION > LOW_IRRADIANCE > NORMAL`. The sustained-low alert uses a configurable delay (bench value 60 s) with a small hysteresis to avoid flicker. Units are shown only where a calibration supports them; otherwise the display shows a relative dose index.

### Optical head and fixture
APDS-9960 behind an opal/PTFE-type diffuser and a replaceable ND window, in a 3D-printed housing with fixed sensor-to-window distance and a side-light shield. The test fixture is a blue LED (about 450-465 nm), a MOSFET PWM dimmer and a marked rail for distance (10-60 cm) and tilt (0-60 degrees).

*Photos of the printed head and fixture: add in section 9 once built.*

## 5. MYOSA hardware and how each part is used
| MYOSA element | Role in Lumenest |
|---|---|
| ESP32 motherboard | Sampling, calibration, dose integration, alert logic, logging, local Wi-Fi page |
| APDS9960 | Primary sensor: raw blue and green counts at fixed gain (1x) and integration time (ATIME 219) |
| MPU6050 | Head tilt; flags invalid placement. Any numerical correction is fitted and validated, not assumed to be a cosine |
| SI7021 | Head temperature for a warm-up drift model; if absent, temperature compensation is omitted |
| OLED SSD1306 | Live irradiance (or relative index), dose, status, tilt/validity flag |
| Actuator board | Buzzer patterns for alerts; fallback is a GPIO buzzer |

The extra sensors do more than add data: tilt decides whether a light reading is valid, and temperature decides whether it is drift-corrected.

## 6. Software
The firmware logic was written first as a reference engine in Python and a C++ twin, behind a small sensor interface so the same code runs on a PC with a mock sensor today and on the ESP32 later.

| Module | Job |
|---|---|
| Validation | Rejects saturated and ambient-contaminated samples, detects sensor faults |
| Tilt | Pitch/roll from the accelerometer, INVALID/REPOSITION flag |
| Calibration | Per-lamp mapping, fit routine on the PC, relative index when no reference exists |
| Compensation | Tilt and temperature corrections switchable at run time, so E2 needs no re-flash |
| Dose | Trapezoidal integration, paused during invalid periods |
| Alerts, display | State machine, OLED layouts, buzzer patterns |
| Analysis | E1/E2/E3 scripts, reports, plots |
| Bridge and dashboard | USB serial protocol, REST API, web UI (Live, Analysis, Calibration, Reliability, Hardware, System) |

| Normal | Reposition | Saturated |
|---|---|---|
| ![normal](assets/screenshots/01_dashboard_normal.png) | ![reposition](assets/screenshots/02_alert_reposition.png) | ![saturated](assets/screenshots/03_alert_saturated.png) |

| Sensor fault | Low irradiance | Mobile |
|---|---|---|
| ![fault](assets/screenshots/04_alert_sensor_fault.png) | ![low](assets/screenshots/06_alert_low_irradiance.png) | ![mobile](assets/screenshots/09_mobile.png) |

*All screenshots above use SIMULATED data; the dashboard shows a banner saying so.*

### Rules built into the code
* The dashboard only displays; every status, alert and dose value comes from the engine.
* SIMULATED and REAL data never mix (backend, files, reports, profiles, calibration history).
* Physical units only for a REAL profile fitted to a named reference radiometer with held-out error <= 15%.
* No coefficient or threshold is invented; limits not from the proposal are marked **placeholder**.

## 7. How we test without lying to ourselves
Software verified on a PC (details in [FINAL_TESTING_REPORT.md](FINAL_TESTING_REPORT.md)):

| Check | Result |
|---|---|
| Python tests | 614 passed |
| C++ engine vs Python golden vectors | 0 mismatches |
| C++ unit checks | 24,088 checks, 0 failed |
| Real-browser UI suite (Chromium, desktop and 420 px mobile) | 27 / 27 |
| Mutation testing (bugs injected on purpose) | 169 / 169 detected |

Mutation testing found real test gaps in every phase; they were closed, not hidden (see the testing report, section 4). **None of this involved physical hardware**; it shows the logic is sound, not that the instrument is accurate.

## 8. Evaluation plan: E1, E2, E3
Targets are our own engineering goals, not official criteria.

| Test | Method | Decision rule |
|---|---|---|
| E1 Accuracy and repeatability | At least 8 levels over 10-60 cm, 3 repeats, sensor vs reference; baseline is plain single-factor APDS-9960 | Mean error <= 7%, worst <= 12% on held-out data. Above 15%: claim relative monitoring only |
| E2 Value of compensation | Tilt 0-60 degrees and 60-minute warm-up, each correction on and off | Keep a correction only if it beats repeatability on held-out data; otherwise keep it as a validity flag |
| E3 Pass/fail decision | 20 or more blinded random levels around a bench threshold | At least 95% agreement outside a +/-10% guard band; report sensitivity, specificity, confusion matrix |

Without a reference radiometer we claim relative response only: linearity against PWM, agreement with the inverse-distance trend, repeatability and drift.

## 9. Results on real hardware
> **Fill this section only with measured data from the MYOSA boards, and state which hardware produced which data.** Negative results stay in.

| Item | Status | Result |
|---|---|---|
| Board bring-up (I2C addresses, pins, gain/ATIME read-back) | pending | |
| Printed head and fixture photos | pending | |
| LED output vs PWM linearity | pending | |
| E1 accuracy, with baseline | pending | |
| E2 tilt and temperature on/off | pending | |
| E3 confusion matrix | pending | |
| Demo video (local .mp4) | pending | |

## 10. Limitations and honest status
* No real measurement exists yet. The simulator is an arbitrary model; its numbers are never quoted as results.
* The device sketch was only compile-checked against host stubs; it has not run on a board.
* Acceptance limits not given in our proposal are placeholders until real data tunes them.
* The reference radiometer is not yet secured; without one, claims remain relative.
* The server has no authentication and binds to 127.0.0.1 only.
* UI tested in Chromium only; PowerShell scripts untested on Windows.

## 11. Reproduce it
```bash
pip install -r requirements.txt
python run_dashboard.py --selfcheck
python run_dashboard.py          # http://127.0.0.1:8765/
python -m pytest tests -q
```
Hardware steps: [docs/HARDWARE_INTEGRATION_CHECKLIST.md](docs/HARDWARE_INTEGRATION_CHECKLIST.md).

## 12. References
1. Givans et al., Open-source light calibration system for hyperbilirubinemia phototherapy treatments, Explor Digit Health Technol, 2026. https://doi.org/10.37349/edht.2026.101184
2. Subramanian S, Sankar MJ, Deorari AK, et al., Evaluation of phototherapy devices used for neonatal hyperbilirubinemia, Indian Pediatr 2011;48:689-96.
3. Pejaver RK, Vishwanath J, An audit of phototherapy units, Indian J Pediatr 2000;67:883-4.
4. Owa JA, Adebami OJ, Fadero FF, Slusher TM, Irradiance readings of phototherapy equipment: Nigeria, Indian J Pediatr 2011;78:996-8. https://doi.org/10.1007/s12098-011-0382-4
5. MYOSA Mini Kit, motherboard and SI7021 product pages: https://myosa-sensors.org
