# MYOSA board integration checklist

All hardware code in `firmware/hardware/` is **UNTESTED ON HARDWARE**. Tick each item with a real observation.

## 0. Before power-up
- [ ] Read the MYOSA motherboard and sensor-board pages; confirm I2C pins, board addresses and voltage levels.
- [ ] Edit `firmware/hardware/board_config.h` (every `VERIFY`): SDA/SCL, MPU6050 address (0x68/0x69), OLED address (0x3C/0x3D), buzzer GPIO.
- [ ] Install Arduino libraries: *Adafruit SSD1306*, *Adafruit GFX*. Copy `firmware/hardware/lumenest_drivers.h` and `board_config.h` next to the sketch and install `firmware/lumenest_core` as a library (or copy `src/`).

## 1. One device at a time (serial monitor 115200)
- [ ] I2C scanner finds 0x39 (APDS9960), 0x68/0x69 (MPU6050), 0x40 (SI7021), 0x3C (OLED).
- [ ] `Apds9960Driver::begin()` accepts the ID; `configure(1, 219)` read-back succeeds; counts change when you cover the sensor.
- [ ] MPU6050 az ~ +1 g when flat; confirm axis directions and `up_sign` in `TiltConfig` (flip if the board is mounted inverted).
- [ ] SI7021 temperature matches a reference thermometer within the datasheet tolerance; CRC errors are reported as BUS_ERROR.
- [ ] OLED shows all 8 lines without wrapping.
- [ ] Buzzer: active vs passive? `GpioBuzzer` suits an active buzzer only. The MYOSA actuator board interface is **not implemented** (`MyosaActuatorBuzzer::begin()` returns false) - read its documentation first.

## 2. Core behaviour with the real sensors (all data tagged REAL)
- [ ] Cover/uncover the sensor: SATURATED with a bright source and no ND window; recovery after 2 s.
- [ ] Tilt the head past the limit: REPOSITION + double beep; back inside: clears after hysteresis + 2 s.
- [ ] Unplug each sensor: SENSOR_FAULT after 3 failed polls; replug: recovery.
- [ ] Hold irradiance below the threshold: LOW_IRRADIANCE after 60 s (bench value); acknowledge silences the buzzer.
- [ ] Confirm gain/ATIME actually used by the chip match `ValidationConfig` (the driver verifies by read-back).

## 3. Needed before any number is called irradiance
- [ ] Reference radiometer data on the SAME lamp type, saved as `data/real/real_*.csv` (header `# source=REAL`).
- [ ] Fit with the Python tools (`build_profile`) using held-out points; check held-out error <= 15 %.
- [ ] Fill the reference metadata (instrument, model, serial, calibration date, traceability).
- [ ] Only then does the profile report physical units. Otherwise the display stays "REL ... a.u.".
- [ ] Tilt/temperature models: set `validated=True` only from your E2 results.

## 4. Things the PC tests cannot tell you
I2C timing and clock-stretching on the ESP32, interrupt/RTOS interaction, power-supply noise on the sensors, real flash size and CPU time of the core on the ESP32, Wi-Fi coexistence. Measure them.

## 5. Added in Phases 6-7 (device streaming, bridge, calibration workflow)
- [ ] `firmware_device/lumenest_stream/LumenestDevice.ino` compiles in the Arduino IDE (only a host-stub compile-check was done) and prints `hello` + 1 `data` line/s at 115200.
- [ ] Paste a `data` line into `python -c "from lumenest_hw.protocol import parse_line; print(parse_line(input()))"` (from `core_python`): CRC and fields accepted.
- [ ] `start_hardware.ps1 -Port COMx`: Hardware tab shows STREAMING, `src=REAL`, rejected ~0 over 10 minutes; REAL badge on the Live tab.
- [ ] Pull the USB cable: STALLED within the stall timeout, SENSOR_FAULT on the Live tab, dose frozen; replug: reconnects by itself (back-off), dose resumes without integrating the gap.
- [ ] Reset the board while streaming: the bridge logs a reboot, engine time keeps increasing.
- [ ] Unplug each sensor on the bus: matching frame status (`NOT_RESPONDING`/`BUS_ERROR`) -> SENSOR_FAULT; replug -> recovery.
- [ ] Measured sample rate and jitter at the chosen interval (Reliability tab -> data quality: interval jitter, gaps).
- [ ] Wire a dark-reading procedure (fixture LED off) so `amb` is a real number, then run `ambient/evaluate` on labelled samples (room light on/off).
- [ ] Reference calibration (Calibration tab) with a real, traceable radiometer: >= 6 levels, instrument/serial/date entered; accept only if held-out error <= 15 %.
- [ ] Re-run E1 (>= 6 levels), E2 (tilt and temperature conditions, >= 3 repeats at the nominal condition) and E3 (>= 20 blinded levels, device results committed before unblinding) on REAL data.
- [ ] Long-duration stability record (hours, constant lamp): tune the placeholder limits in `capture.py`, `quality.py`, `stability.py` from real behaviour.
- [ ] Windows: run `scripts\install.ps1` and `scripts\start_dashboard.ps1` once and note any difference from the Linux behaviour.
