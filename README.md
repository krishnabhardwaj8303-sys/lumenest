


**Analysis, calibration and reliability**


**Hardware link and system**


### **Videos**

<video controls width="100%">
<source src="/lumenest-demo.mp4" type="video/mp4">
</video>

*The demo video (`lumenest-demo.mp4`, in the same folder as this file) shows the alerts above. A recording on the MYOSA hardware will replace or extend it as soon as the kit is available; the blog states which hardware produced which data.*

---

## Features (Detailed)

### **1. System architecture**

```mermaid
flowchart LR
    L["Blue lamp"] --> H["Optical head<br/>diffuser + ND window + APDS-9960"]
    H --> V["Sample validation<br/>saturation, ambient, fault"]
    T["MPU6050<br/>tilt"] --> G["Tilt validity<br/>OK / REPOSITION / INVALID"]
    S["SI7021<br/>temperature"] --> C["Calibration +<br/>switchable compensation"]
    V --> C
    G --> C
    C --> D["Dose integration<br/>valid samples only"]
    D --> A["Alert state machine"]
    A --> O["OLED + buzzer"]
    D --> W["CSV log + local Wi-Fi page"]
```

The same engine exists twice: a **Python reference** and a **C++ twin** for the ESP32, tied together by golden test vectors in `conformance/vectors/` (the C++ runner must reproduce every Python output; the last run had 0 mismatches).

| MYOSA element | Role in Lumenest |
|---|---|
| ESP32 motherboard | Sampling, calibration, dose integration, alert logic, CSV log, local Wi-Fi page |
| APDS9960 | Primary sensor: raw clear, red, green and blue counts at fixed gain (1x) and integration time (ATIME 219) |
| MPU6050 | Sensor-head tilt; flags invalid placement. Any numerical correction is fitted and validated, not assumed to be a cosine |
| SI7021 | Head temperature for the warm-up drift model; if absent, temperature compensation is omitted automatically |
| OLED SSD1306 | Live irradiance (or relative index), dose, status, tilt/validity flag |
| Actuator board | Buzzer patterns for alerts; fallback is an external buzzer on an ESP32 GPIO |

The extra sensors do more than add data: **tilt decides whether a light reading is valid, and temperature decides whether it is drift-corrected.**

### **2. Processing pipeline (one tick)**

```mermaid
flowchart TD
    R["Light reading + IMU + temperature"] --> A2["Validation<br/>VALID / SENSOR_FAULT / SATURATED /<br/>IMPLAUSIBLE / AMBIENT_CONTAMINATED"]
    R --> A3["Tilt state<br/>OK / OUT_OF_RANGE / UNRELIABLE / FAULT"]
    A2 --> REL["Relative response<br/>counts / (integration ms x gain)"]
    REL --> A5["Compensation (optional)<br/>tilt, temperature"]
    A3 --> A5
    A5 --> A4["Calibration profile<br/>relative or physical unit"]
    A4 --> A6["Dose integrator"]
    A6 --> A7["Alert machine<br/>strict priority + 60 s rule"]
    A7 --> A8["OLED lines + buzzer pattern"]
```

### **3. Optical head and test fixture**

* **Head:** APDS-9960 behind an opal/PTFE-type diffuser and a replaceable neutral-density window, in a 3D-printed housing with a fixed sensor-to-window distance and a side-light shield. The diffuser fixes the angular response and the ND layer prevents saturation under strong blue light.
* **Fixture (low voltage only):** a blue LED source (about 450-465 nm), a MOSFET PWM dimmer and a marked rail for distance (10-60 cm) and tilt (0-60 degrees).
* **Status:** drawings are complete and printing has started; photos will be added when the head is mounted on the MYOSA board.

The APDS-9960 is **not** a spectrally matched radiometer, so Lumenest never treats its counts as irradiance by themselves. That is why calibration, validity checks and a relative-first display exist (sections 4 to 7).

### **4. Sample validation**

Every light sample receives an explicit validity state, and all reason bits are reported, never silently dropped.

| Rule | Result |
|---|---|
| Sensor status is not OK | `SENSOR_FAULT` |
| Any channel at or above 98% of full scale | `SATURATED` |
| Negative, NaN, or above 16-bit maximum; clear channel below 0.5 x max(R,G,B); reported gain/ATIME differs from the fixed configuration | `IMPLAUSIBLE` |
| Ambient share of clear counts above 20%; blue/green ratio outside a screening window | `AMBIENT_CONTAMINATED` |

Priority: FAULT, then SATURATED, then IMPLAUSIBLE, then AMBIENT, then VALID. At gain 1x and ATIME 219 the integration time is `(256 - 219) x 2.78 ms = 102.9 ms` and the digital full scale is `min(65535, 1025 x 37) = 37,925` counts. The conversion to a **relative response** is:

```plaintext
relative_response = counts / (integration_ms x gain)
```

All thresholds are configurable and are marked **PROVISIONAL** in the code until real bench data tunes them. The blue/green ratio is only a screening flag, never a calibration input.

### **5. Tilt validity (MPU6050)**

```plaintext
tilt_deg = acos( (az x up_sign) / |a| )      # angle between the head normal and gravity
```

* Default limit 10 degrees (PROVISIONAL, to be set from E2) with 2 degrees hysteresis, so a head sitting on the limit does not flicker.
* If the acceleration magnitude is outside 0.85-1.15 g, the head is moving and the estimate is `UNRELIABLE`, which raises INVALID instead of a tilt value.
* This module only decides whether the placement is valid. **No cosine law is assumed anywhere**; a numerical correction is applied only if E2 data justify one (section 7).

### **6. Lamp-specific calibration and units**

One mapping is fitted per lamp type (a polynomial of up to degree 3, a fixed size that fits the ESP32) from (relative response, reference radiometer) pairs, with a deterministic train/held-out split. **Physical units (uW/cm2/nm) are produced only when all of these hold:**

1. the profile is fitted from REAL data, never SIMULATED;
2. it was calibrated against a named reference radiometer (instrument, serial and calibration date recorded);
3. it has at least 3 training points and 1 held-out point;
4. held-out mean absolute error is 15% or less (the E1 rule from our proposal).

Otherwise the display shows a **relative response and a relative dose index** (a.u., a.u.*s). No conversion factor is ever invented or defaulted. Without a reference radiometer we claim only relative behaviour: linearity against PWM, agreement with the inverse-distance trend, repeatability and drift.

### **7. Switchable tilt and temperature compensation**

Each correction is applied **only when all four conditions hold**: its run-time switch is on; the calibration profile contains a model for it; that model is marked `validated` (set from E2 evidence, never by default); and its input is usable.

```plaintext
temperature :  value_corrected = value / (1 + k x (T - T_ref))
tilt        :  value_corrected = value / (1 + c1 x t + c2 x t^2)      # t = tilt in degrees, fitted, not a cosine law
```

Otherwise the value passes through unchanged and the reason is reported. If the SI7021 is missing or invalid, temperature compensation is omitted automatically. Because the switches work at run time, E2 can compare ON and OFF without re-flashing.

### **8. Dose integration**

Dose is the trapezoidal integral of the processed value over real elapsed time:

```plaintext
dose = sum over consecutive sample pairs of  0.5 x (v1 + v2) x dt
```

* Area is added only if **both** samples are valid and `dt <= 5 s` (PROVISIONAL).
* If either sample is invalid, nothing is added and the time is booked as `paused_invalid_s`.
* If both are valid but there is a data hole, nothing is integrated across it (no interpolation, no invention); the time is booked as `gap_s`.
* Timestamps are 32-bit milliseconds with wrap-around handling; a repeated or backward timestamp is rejected.
* The unit (relative or physical) is locked by the first valid sample; a later sample with a different unit is rejected.

### **9. Alert state machine**

Strict priority, highest first: **SENSOR_FAULT, SATURATED, INVALID, REPOSITION, LOW_IRRADIANCE, NORMAL.**

```mermaid
stateDiagram-v2
    [*] --> INITIALIZING
    INITIALIZING --> NORMAL: start-up period over (3 s)
    NORMAL --> LOW_IRRADIANCE: below threshold for 60 s on usable samples
    LOW_IRRADIANCE --> NORMAL: above threshold + 5% for 2 s
    NORMAL --> REPOSITION: tilt out of range
    NORMAL --> INVALID: unreliable reading
    NORMAL --> SATURATED: saturated sample
    NORMAL --> SENSOR_FAULT: sensor not responding
    REPOSITION --> NORMAL: condition false for 2 s
    INVALID --> NORMAL: condition false for 2 s
    SATURATED --> NORMAL: condition false for 2 s
    SENSOR_FAULT --> NORMAL: condition false for 2 s
```

* Fault, saturation, invalid and reposition conditions are raised immediately and released only after the condition has been false for 2 s, so alerts do not flicker.
* LOW_IRRADIANCE requires the value to stay below the threshold for the configured time (bench default **60 s**) on **usable samples only**. A sample that is not usable resets the timer: **low irradiance is never claimed from unusable measurements.**
* Acknowledge silences the buzzer for the current alert; any change of the displayed state re-arms it. State changes and acknowledgements are stored with timestamps in a 32-entry ring buffer.
* Three buzzer patterns: low irradiance, invalid position (reposition, invalid, saturated) and sensor failure.

### **10. OLED display and buzzer**

The display model produces **8 text lines of 21 characters** for a 128x64 SSD1306 at text size 1, using state names such as `NORMAL`, `LOW IRR`, `REPOSITION`, `INVALID`, `SATURATED` and `SENS FAULT`, plus the irradiance (or relative index), dose, tilt and validity flag. It is a pure, deterministic function with a C++ twin verified by golden vectors, so the screen on the board matches what the PC simulator shows.

### **11. Hardware bridge and the LUMENEST/1 protocol**

The ESP32 firmware streams one JSON object per line over USB serial (or Wi-Fi), each protected by a CRC-32. The PC bridge validates every frame and feeds the same engine used in simulation.

```plaintext
{"t":"data","seq":42,"ms":42000,"src":"REAL",
 "light":{"status":"OK","clear":..,"red":..,"green":..,"blue":..,"gain":1,"atime":219,"amb":-1},
 "imu":{"status":"OK","ax":..,"ay":..,"az":..},
 "temp":{"status":"OK","c":..},"crc":"xxxxxxxx"}
```

* **Malformed frames are rejected and counted by reason** (too long, bad JSON, bad CRC, wrong types, non-finite numbers, replayed sequence number, source mismatch).
* **Odd but well-formed values are not rejected** here. A saturated or negative reading must reach the validation stage so it shows up as SATURATED or INVALID instead of silently vanishing.
* The bridge detects a stalled link (STALLED, then SENSOR_FAULT with dose frozen), reconnects with back-off, and never integrates dose across an outage. A replayed frame is not mistaken for a device reboot.
* This path was tested against an **emulated ESP32** only. The device sketch (`LumenestDevice.ino`) has been compile-checked against host stubs but **never run on a board**.

### **12. Dashboard**

A display-only web application with six tabs. It never computes a status itself; every alert, validity flag and dose value comes from the engine through the REST API.

| Tab | Purpose |
|---|---|
| Live | Irradiance, dose, tilt, validity, alert state; simulator controls for tilt, ND window, sensor disconnect |
| Analysis | Run E1, E2, E3 on study files and read the reports (JSON, CSV, Markdown) |
| Calibration | Capture levels against a reference reading, fit, accept a new versioned profile |
| Reliability | Data-quality and stability checks, fault-injection campaign, one-hour long run |
| Hardware | Bridge status, frame counts, rejected frames, fault injection on the emulator |
| System | System information and the installation self-check |

### **13. Evaluation methodology: E1, E2, E3**

Targets are our own engineering goals, not official criteria. The analysis code implements the decision rules exactly, so a verdict cannot be tuned after seeing the data.

| Test | Method | Decision rule |
|---|---|---|
| **E1** Accuracy and repeatability | At least 8 levels over 10-60 cm, 3 repeats each, sensor vs reference; baseline is a plain single-factor APDS-9960; fit on training levels, error on held-out levels (plus leave-one-out) | Mean error 7% or less and worst 12% or less: `TARGET_MET`. Mean up to 15%: physical units allowed, target not met. Above 15%: `RELATIVE_ONLY` |
| **E2** Value of compensation | Tilt 0-60 degrees and a 60-minute warm-up; same level measured at a nominal and several other conditions; each correction ON and OFF; fitted on training conditions, tested on held-out ones | Keep a correction only if it beats the repeatability noise floor on held-out data; otherwise `VALIDITY_FLAG_ONLY` |
| **E3** Pass/fail decision | 20 or more blinded random levels around a bench threshold; Lumenest vs reference | At least 95% agreement outside a +/-10% guard band; report sensitivity, specificity, confusion matrix and a Wilson 95% interval |

Integrity rules built into the code:
* **SIMULATED evidence can never allow a physical claim or a `validated` flag.**
* **E3 is blinded by construction:** the device results file is hashed and committed *before* the reference values are unblinded. REAL data without a valid commit gets the verdict `NOT_BLINDED`, and no claim is made.
* The E3 device decision comes from the real alert engine and is not recomputed by the analysis script.

### **14. Reliability and testing**

| Check | Result (on a PC, no hardware involved) |
|---|---|
| Python tests | **614 passed**, 0 failed |
| C++ engine vs Python golden vectors | **0 mismatches** |
| C++ unit checks (`-Wall -Wextra -Werror`) | **24,088 checks, 0 failed** |
| Real-browser UI suite (Chromium, 1440 px desktop and 420 px mobile) | **27 / 27 passed** |
| Application smoke tests (simulator / emulated ESP32) | 26 / 26 and 21 / 21 |
| Mutation testing (bugs injected on purpose, one at a time) | **169 / 169 detected** |
| Installation self-check | PASS, including a live SIMULATED/REAL isolation test |

Mutation testing found real gaps in every phase (for example 29 of 33 first run in analysis, 36 of 45 in calibration). They were closed, not hidden. Defects found and fixed along the way include a replayed frame mistaken for a reboot, phantom dose from an aged sample during an outage, a drift gate that fired on pure noise, and a table that overflowed on the System tab. Full details are in `FINAL_TESTING_REPORT.md`.

**What this does and does not prove:** it shows the logic is consistent and defensive. It does **not** show that the instrument is accurate; only real measurements against a reference can do that.

### **15. Data integrity: SIMULATED and REAL never mix**

Every sample, file, report, profile and calibration entry carries a source tag. The backend, ingest, bridge handshake, file storage, reports and API refuse to mix SIMULATED and REAL data. Acceptance limits that are not from our proposal are marked **placeholder** in code and reports, and no coefficient, threshold or result is invented.

### **16. Plan after the kit arrives**

| Days | Work |
|---|---|
| 1-4 | Bring-up: port the tested firmware to the MYOSA ESP32, fix pins, I2C addresses and library versions, read raw RGBC, tilt and temperature, first logs |
| 5-9 | Mount the APDS-9960 in the printed head; check saturation, angular response and ambient rejection on the rail |
| 10-14 | Fit the lamp-specific mapping; run E1 against the baseline; go/no-go on the accuracy target |
| 15-19 | E2: tilt 0-60 degrees and 60-minute warm-up, each correction on and off |
| 20-23 | E3: 20 or more blinded levels around the bench threshold |
| 24-28 | Logging polish, real photos, demo video, finish the blog with measured results only |

**Fallbacks:** no SI7021 means no temperature compensation; no actuator board means a GPIO buzzer; no reference radiometer means relative claims only; no gain from compensation means that claim is dropped. If the kit arrives late, E2 and E3 are shortened rather than skipped, and anything not finished is reported as not finished.

### **17. Results**

**Verified so far (software, PC only, real test runs)**

| Item | Status |
|---|---|
| Engine logic (validation, tilt, calibration, compensation, dose, alerts, display) | Tested: 614 Python tests, C++ twin with 0 conformance mismatches |
| Dashboard, API, simulator, hardware bridge against an emulated ESP32 | Tested in a real browser and with local servers |
| E1/E2/E3 pipelines, reports | Tested on SIMULATED data only; no claim made |
| Calibration workflow, history chain, quality and stability tools | Tested with SIMULATED data and labelled fixtures |

**Real-hardware results (pending; will be filled with measured data only, negative results included)**

| Item | Status | Result |
|---|---|---|
| Board bring-up (I2C addresses, pins, gain/ATIME read-back) | pending | |
| Printed head and fixture photos | pending | |
| LED output vs PWM linearity | pending | |
| E1 accuracy vs plain APDS-9960 baseline | pending | |
| E2 tilt and temperature, ON vs OFF | pending | |
| E3 confusion matrix, sensitivity, specificity | pending | |
| Recorded demo on MYOSA hardware | pending | |

We deliberately show **no synthetic accuracy numbers** here. The simulator is an arbitrary model; its output is used only to exercise code paths and is never quoted as a result.

### **18. Limitations and honesty notes**

* **No real measurement exists yet.** All numbers produced by the software so far are SIMULATED. Real results will appear in section 17 only after they are measured.
* The device sketch is only compile-checked against host stubs; it has never run on a board. I2C timing, power noise, real sample rate, warm-up and drift are unknown until hardware tests are done.
* Acceptance limits not given in our proposal (validation, tilt, capture, quality, stability thresholds) are **placeholders** until real data tunes them.
* The APDS-9960 is not a spectrally matched radiometer. Without a traceable reference radiometer, claims stay **relative**; physical units require the conditions in section 6.
* We do not yet have a reference radiometer. We are asking department labs and mentors; the plan has a relative-only fallback.
* The local server has no authentication and binds to 127.0.0.1 only. The ESP32 streams frames; it does not serve the REST API.
* The UI was tested in Chromium only; the PowerShell scripts were not run on Windows by the developer.
* Literature values such as 30 uW/cm2/nm are context only. **Lumenest does not prescribe or control treatment.**

---

## Usage Instructions

Start the dashboard with simulated data and try the alerts yourself:

```plaintext
python run_dashboard.py --selfcheck
python run_dashboard.py
```

Open http://127.0.0.1:8765/ and follow this two-minute tour:

1. **Live:** set simulation speed to 10x, drag head tilt to 30 degrees (REPOSITION), untick the ND window (SATURATED), disconnect the light sensor (SENSOR_FAULT).
2. **Analysis:** generate the SIMULATED demo studies and run E1, E2 and E3; note the "SIMULATED, no claim" labels and the E3 confusion matrix.
3. **Hardware:** restart with the emulator and inject *Stop sending* or *Corrupt 30 %* to watch STALLED, rejected frames, SENSOR_FAULT and recovery.
4. **Calibration:** start a session, capture 6 or more levels (type the reference reading), fit, accept; a new versioned profile appears.
5. **Reliability:** record a session on Live, check data quality and stability, run the fault campaign, start a one-hour long run.
6. **System:** run the self-check.

Run the analysis pipelines from the command line:

```plaintext
python run_analysis.py
```

Run with the emulated ESP32, or with a real MYOSA board over USB serial (not yet validated on hardware):

```plaintext
python run_dashboard.py --sensors device --device emulator
python run_dashboard.py --sensors device --device serial:COM5 --source real
```

Before trusting any real reading, work through `docs/HARDWARE_INTEGRATION_CHECKLIST.md`. Sample Python clients that talk to the same REST API as the dashboard are in `examples/`.

---

## Tech Stack

* **MYOSA hardware:** ESP32 motherboard, APDS9960, MPU6050, SI7021, SSD1306 OLED, Actuator board
* **Firmware:** Arduino / C++ (engine core, sensor drivers, USB/Wi-Fi streaming sketch)
* **Backend and tools:** Python 3 (engine, simulator, analysis, calibration, hardware bridge, REST server)
* **Dashboard:** HTML, CSS and JavaScript (display only, no engine logic)
* **Testing:** pytest, a C++ conformance and unit runner, Node.js with headless Chromium, mutation testing
* **Fabrication:** 3D-printed optical head and fixture, blue LED with MOSFET PWM dimmer

---

## Requirements / Installation

Python 3.10 or newer. Node.js is needed only for the browser UI tests.

**Windows (PowerShell):**

```powershell
git clone https://github.com/krishnabhardwaj8303-sys/lumenest.git
cd lumenest
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
.\scripts\start_dashboard.ps1
```

**Linux / macOS:**

```bash
git clone https://github.com/krishnabhardwaj8303-sys/lumenest.git
cd lumenest
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run_dashboard.py --selfcheck
python -m pytest tests -q
```

**For the board:** install the Arduino libraries *Adafruit SSD1306* and *Adafruit GFX*, copy `firmware/hardware/lumenest_drivers.h` and `board_config.h` next to the sketch, edit every `VERIFY` item in `board_config.h` (SDA/SCL pins, MPU6050 and OLED addresses, buzzer GPIO), and follow `docs/HARDWARE_CONNECTION.md`.

---

## File Structure (Optional)

```
/lumenest
|-- README.md                  this blog (front matter + sections)
|-- lumenest-demo.mp4          demo video
|-- assets/images/Lumenest/    cover image and screenshots
|-- core_python/
|  |-- lumenest/               reference engine (validation, tilt, calibration, dose, alerts, display)
|  |-- lumenest_app/           simulator, service, REST server
|  |-- lumenest_analysis/      E1 / E2 / E3 pipelines and reports
|  |-- lumenest_hw/            LUMENEST/1 protocol, transports, emulator, bridge
|  `-- lumenest_calib/         calibration workflow, history, quality, stability, faults
|-- firmware/                  C++ engine twin and sensor drivers
|-- firmware_device/           ESP32 streaming sketch and wire-protocol header
|-- dashboard/frontend/        display-only web UI
|-- conformance/               golden vectors shared by Python and C++
|-- tests/  ui_tests/          pytest suites and real-browser tests
|-- docs/                      guides, API reference, hardware checklist, test evidence
|-- PHASE5_REPORT.md ... PHASE8_FINAL_REPORT.md, FINAL_TESTING_REPORT.md
`-- run_dashboard.py  run_analysis.py
```

---

## License (Optional)

MIT (see `LICENSE`). This is a bench engineering study and is not a medical device.

---

## Contribution Notes (Optional)

Issues and pull requests are welcome, especially real measurement data from other lamp types and reference radiometers. Please keep pure-logic changes covered by tests, tag hardware data as REAL and never mix it with SIMULATED data, and mark any new threshold as a placeholder until measurements justify it.

### References

1. Givans et al., Open-source light calibration system for hyperbilirubinemia phototherapy treatments, Explor Digit Health Technol, 2026. https://doi.org/10.37349/edht.2026.101184
2. Subramanian S, Sankar MJ, Deorari AK, et al., Evaluation of phototherapy devices used for neonatal hyperbilirubinemia, Indian Pediatr 2011;48:689-96.
3. Pejaver RK, Vishwanath J, An audit of phototherapy units, Indian J Pediatr 2000;67:883-4.
4. Owa JA, Adebami OJ, Fadero FF, Slusher TM, Irradiance readings of phototherapy equipment: Nigeria, Indian J Pediatr 2011;78:996-8. https://doi.org/10.1007/s12098-011-0382-4
5. MYOSA Mini Kit, motherboard and sensor pages. https://myosa-sensors.org