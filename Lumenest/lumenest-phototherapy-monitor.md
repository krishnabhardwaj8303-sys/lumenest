---
publishDate: 2027-01-10T00:00:00Z
title: Lumenest - Continuous Phototherapy Irradiance Monitor
excerpt: A low-cost MYOSA-based monitor that measures blue phototherapy light at the baby's position, integrates the dose and warns staff when irradiance stays too low. Bench study, not a medical device.
image: Lumenest/lumenest-cover.png
tags:
- Healthcare
- Phototherapy
- APDS9960
- MPU6050
- SI7021
- ESP32
- Calibration
---

> A calibrated, continuous phototherapy irradiance monitor for neonatal-care equipment, built from MYOSA kit parts.

---

## Acknowledgements

Team Varishtha: Krishna Bhardwaj (team lead) and Manoj Kumar, B.Tech ECE, Guru Ghasidas Vishwavidyalaya, Bilaspur, Chhattisgarh. Faculty mentor: Mrs. Pragati Patharia, Assistant Professor, Dept. of ECE. Thanks to the IEEE Sensors Council and the MYOSA team for the kit and the opportunity. Prior open-source work by Givans et al. on APDS-9960 phototherapy meters [1] shaped our scope.

> **Safety and scope.** Lumenest is a bench instrument study, not a medical device. It never controls or switches phototherapy equipment. No infants, patients or clinical trials are involved. The test rig is low-voltage DC.

> **Honest status.** All numbers shown by the software in this repository so far come from a simulator or an emulated ESP32 and are labelled SIMULATED. Real-hardware results are listed in the last subsection of "Features (Detailed)" and appear only after they are measured.

---

## Overview

**What it does.** Lumenest measures blue phototherapy light at the baby's position, keeps a continuous record, integrates the delivered dose over time, and sounds an alert when irradiance stays below a set level or when the reading is not trustworthy (wrong tilt, saturated sensor, sensor fault).

**What problem it solves.** Phototherapy is the first-line treatment for newborn jaundice, but it works only if enough blue light reaches the baby. Lamps lose output with age and the dose changes with distance and angle, none of which is visible to the eye. An Indian audit found only 18 of 58 units (31%) delivering acceptable irradiance [3], and a Nigerian survey found only 6 of 63 units above 10 uW/cm2/nm, none at intensive level [4]. Handheld radiometers are costly and used for occasional spot checks, with no record over a session and no warning when geometry changes.

**Who it is for.** Biomedical technicians and nursing staff in district hospitals that run phototherapy units without a radiometer.

**What is new (and what is not).** An open-source APDS-9960 meter already exists and has limited accuracy [1], so the sensor is not our novelty. We test whether a diffuser plus ND-window head, lamp-specific calibration, and the MYOSA tilt and temperature sensors improve a plain APDS-9960 baseline on held-out readings. We keep each claim only if the data supports it.

**Key features:**
* APDS-9960 behind a diffuser and replaceable ND window in a 3D-printed head with fixed geometry
* Sample validation: saturation, ambient contamination and sensor-fault detection
* MPU6050 tilt validity (INVALID / REPOSITION) and SI7021 temperature drift handling, each switchable on and off for fair testing
* Time-integrated dose that pauses during invalid periods
* Sustained-low alert with hysteresis, OLED status and buzzer patterns
* Timestamped CSV log and a local Wi-Fi page, with no cloud or paid service
* PC dashboard, simulator, analysis and calibration tools, plus 614 automated tests

---

## Demo / Examples

### **Images**

The screenshots below are real captures of the running software in a real browser. They use SIMULATED data, and the dashboard shows a banner saying so. Photos of the printed head and the test fixture on the MYOSA board will be added when the kit arrives.

<p align="center">
<img src="/assets/images/Lumenest/lumenest-dashboard-normal.png" width="800"><br/>
<i>Live tab: normal operation (SIMULATED data, labelled by the orange banner)</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-alert-reposition.png" width="800"><br/>
<i>REPOSITION: head tilted past the limit, dose paused</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-alert-saturated.png" width="800"><br/>
<i>SATURATED: ND window removed, sample rejected</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-alert-sensor-fault.png" width="800"><br/>
<i>SENSOR_FAULT: light sensor disconnected</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-alert-low-irradiance.png" width="800"><br/>
<i>LOW_IRRADIANCE: sustained-low alert</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-analysis-e1.png" width="800"><br/>
<i>Analysis tab: E1 pipeline (SIMULATED, no claim made)</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-analysis-e3.png" width="800"><br/>
<i>Analysis tab: E3 confusion matrix (SIMULATED, no claim made)</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-hardware-emulator.png" width="800"><br/>
<i>Hardware tab: bridge streaming from an emulated ESP32</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-calibration.png" width="800"><br/>
<i>Calibration tab: fitted candidate profile (SIMULATED)</i>
</p>

<p align="center">
<img src="/assets/images/Lumenest/lumenest-mobile.png" width="800"><br/>
<i>Mobile layout (420 px)</i>
</p>

### **Videos**

<video controls width="100%">
<source src="/lumenest-demo.mp4" type="video/mp4">
</video>

*(Demo video file `lumenest-demo.mp4` to be recorded on the MYOSA hardware and placed in the same folder as this file.)*

---

## Features (Detailed)

### **1. Optical head and test fixture**

The APDS-9960 sits behind an opal/PTFE-type diffuser and a replaceable neutral-density window, in a 3D-printed housing with a fixed sensor-to-window distance and a side-light shield. This fixes the angular response and prevents saturation. The fixture is a blue LED (about 450-465 nm), a MOSFET PWM dimmer and a marked rail for distance (10-60 cm) and tilt (0-60 degrees). Everything is low-voltage DC.

### **2. How it works: signal path**

```plaintext
Blue lamp -> Optical head (diffuser + ND + APDS-9960)
          -> Sample validation (saturation, ambient, sensor fault)
          -> Calibration + switchable tilt/temperature compensation
          -> Dose integration (paused when invalid)
          -> Alert state machine -> OLED + buzzer
          -> CSV log + local Wi-Fi page
MPU6050 tilt  -> tilt validity ---^        SI7021 temperature -> drift model ---^
```

The APDS-9960 runs at fixed gain (1x) and integration time (ATIME 219), so counts are comparable. Alert priority, highest first: SENSOR_FAULT, SATURATED, INVALID, REPOSITION, LOW_IRRADIANCE, NORMAL.

### **3. How each MYOSA part is used**

| MYOSA element | Role in Lumenest |
|---|---|
| ESP32 motherboard | Sampling, calibration, dose integration, alert logic, logging, local Wi-Fi page |
| APDS9960 | Primary sensor: raw blue and green counts at fixed gain and integration time |
| MPU6050 | Head tilt; flags invalid placement. Any numerical correction is fitted and validated, not assumed to be a cosine |
| SI7021 | Head temperature for the warm-up drift model; omitted if the sensor is not supplied |
| OLED SSD1306 | Live irradiance (or relative index), dose, status, tilt/validity flag |
| Actuator board | Buzzer patterns for alerts; fallback is a GPIO buzzer |

The extra sensors do more than add data: tilt decides whether a reading is valid, and temperature decides whether it is drift-corrected.

### **4. Calibration and units**

One mapping is fitted per lamp type and tested on held-out readings. Physical units (uW/cm2/nm) are shown only for a REAL profile fitted against a named reference radiometer with held-out error of 15% or less. Otherwise the display shows a relative dose index and we claim relative response only: linearity against PWM, agreement with the inverse-distance trend, repeatability and drift. The blue/green ratio is only a screening flag.

### **5. Alerts and dose**

A sustained-low alert fires after a configurable time (bench setting 60 s), with a small hysteresis to avoid flicker. A separate INVALID / REPOSITION status covers tilt, saturation and sensor faults. Dose is integrated trapezoidally from validated samples only, and is paused, never extrapolated, during invalid periods or sensor outages.

### **6. Software architecture**

The logic was first written as a Python reference engine with a C++ twin, behind a small sensor interface, so the same code runs on a PC with mock sensors today and on the ESP32 later. A bridge speaks a checksummed serial protocol (LUMENEST/1) to the board, and a local web dashboard (Live, Analysis, Calibration, Reliability, Hardware, System tabs) displays what the engine reports. The dashboard never computes status itself. SIMULATED and REAL data are kept strictly separate in code, files and reports, and no threshold is invented: limits not from our proposal are marked placeholder.

### **7. Testing done so far (PC only)**

| Check | Result |
|---|---|
| Python tests | 614 passed |
| C++ engine vs Python golden vectors | 0 mismatches |
| C++ unit checks | 24,088 checks, 0 failed |
| Real-browser UI suite (desktop and 420 px mobile) | 27 / 27 |
| Mutation testing (bugs injected on purpose) | 169 / 169 detected |

Mutation testing exposed real test gaps in every phase; they were fixed and are listed in `FINAL_TESTING_REPORT.md`. None of this involved physical hardware: it shows the logic is sound, not that the instrument is accurate.

### **8. Evaluation plan and results status**

Targets are our own engineering goals, not official criteria.

| Test | Method | Decision rule |
|---|---|---|
| E1 Accuracy and repeatability | At least 8 levels over 10-60 cm, 3 repeats, sensor vs reference; baseline is a plain single-factor APDS-9960 | Mean error 7% or less, worst 12% or less on held-out data; above 15%, claim relative monitoring only |
| E2 Value of compensation | Tilt 0-60 degrees and a 60-minute warm-up, each correction on and off | Keep a correction only if it beats repeatability on held-out data; otherwise keep it as a validity flag |
| E3 Pass/fail decision | 20 or more blinded random levels around a bench threshold | At least 95% agreement outside a +/-10% guard band; report sensitivity, specificity, confusion matrix |

**Real-hardware results (to be filled with measured data only, negative results included):**

| Item | Status | Result |
|---|---|---|
| Board bring-up (I2C addresses, pins, gain/ATIME read-back) | pending | |
| LED output vs PWM linearity | pending | |
| E1 accuracy vs baseline | pending | |
| E2 tilt and temperature on/off | pending | |
| E3 confusion matrix | pending | |

**Known limitations:** no real measurement exists yet; the device sketch has only been compile-checked, never run on a board; the reference radiometer is not yet secured, so claims stay relative without one; the server has no authentication and binds to 127.0.0.1 only; the UI was tested in Chromium only.

---

## Usage Instructions

Start the dashboard with simulated data and try the alerts:

```plaintext
python run_dashboard.py --selfcheck
python run_dashboard.py
```

Then open http://127.0.0.1:8765/ and:

1. **Live:** set simulation speed to 10x, drag head tilt to 30 degrees (REPOSITION), untick the ND window (SATURATED), disconnect the light sensor (SENSOR_FAULT).
2. **Analysis:** generate the SIMULATED demo studies and run E1, E2 and E3.
3. **Hardware:** start with the emulated ESP32 and inject stop-sending or corrupted frames to watch STALLED and recovery.
4. **Calibration:** capture 6 or more levels against a typed reference reading, fit, and accept a new profile version.

Run the E1-E3 pipelines from the command line:

```plaintext
python run_analysis.py
```

With a real MYOSA board connected over USB serial (not yet validated on hardware):

```plaintext
python run_dashboard.py --sensors device --device serial:COM5 --source real
```

Follow `docs/HARDWARE_INTEGRATION_CHECKLIST.md` before trusting any real reading.

---

## Tech Stack

* **MYOSA hardware:** ESP32 motherboard, APDS9960, MPU6050, SI7021, SSD1306 OLED, Actuator board
* **Firmware:** Arduino / C++ (engine core, drivers, serial streaming sketch)
* **Software:** Python 3 (engine, simulator, analysis, calibration, hardware bridge, REST server)
* **Dashboard:** HTML, CSS and JavaScript (display only)
* **Testing:** pytest, a C++ conformance and unit runner, Node.js with headless Chromium
* **Fabrication:** 3D-printed optical head and fixture, blue LED with MOSFET PWM dimmer

---

## Requirements / Installation

Python 3.10 or newer. Node.js is needed only for the browser UI tests.

```bash
git clone https://github.com/krishnabhardwaj8303-sys/lumenest.git
cd lumenest
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run_dashboard.py --selfcheck
python -m pytest tests -q
```

On Windows use `scripts\install.ps1` (see `docs/INSTALL_WINDOWS.md`). For the board, install the Arduino libraries Adafruit SSD1306 and Adafruit GFX, then follow `docs/HARDWARE_CONNECTION.md`.

---

## File Structure (Optional)

```
/lumenest
├─ Lumenest/              this blog (.md), cover image, screenshots, demo video
├─ core_python/           engine, simulator, analysis, hardware bridge, calibration
├─ firmware/              C++ engine twin and drivers
├─ firmware_device/       ESP32 streaming sketch and wire protocol
├─ dashboard/frontend/    display-only web UI
├─ conformance/           golden vectors shared by Python and C++
├─ tests/  ui_tests/      pytest suites and browser tests
├─ docs/                  guides, API reference, test evidence
├─ run_dashboard.py  run_analysis.py
└─ README.md
```

---

## License (Optional)

MIT. This is a bench engineering study and is not a medical device. Literature values such as 30 uW/cm2/nm are context only; Lumenest does not prescribe treatment.

---

## Contribution Notes (Optional)

Issues and pull requests are welcome, especially real measurement data from other lamp types. Data from hardware must be tagged REAL and never mixed with SIMULATED data. Please keep new thresholds marked as placeholders until they are justified by measurements.

### References

1. Givans et al., Open-source light calibration system for hyperbilirubinemia phototherapy treatments, Explor Digit Health Technol, 2026. https://doi.org/10.37349/edht.2026.101184
2. Subramanian S, Sankar MJ, Deorari AK, et al., Evaluation of phototherapy devices used for neonatal hyperbilirubinemia, Indian Pediatr 2011;48:689-96.
3. Pejaver RK, Vishwanath J, An audit of phototherapy units, Indian J Pediatr 2000;67:883-4.
4. Owa JA, Adebami OJ, Fadero FF, Slusher TM, Irradiance readings of phototherapy equipment: Nigeria, Indian J Pediatr 2011;78:996-8. https://doi.org/10.1007/s12098-011-0382-4
