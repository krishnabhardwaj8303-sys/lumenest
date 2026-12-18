# Connecting the MYOSA / ESP32 board to Lumenest

> Everything on the device side is **UNTESTED ON HARDWARE**. The PC side was tested against an emulator that speaks the same protocol.
> Work through `docs/HARDWARE_INTEGRATION_CHECKLIST.md` and tick items only with real observations.

## 1. Architecture
```
APDS9960 / MPU6050 / SI7021 --I2C--> ESP32 (LumenestDevice.ino) --USB serial or WiFi--> PC: HardwareBridge -> Phase-3 engine -> dashboard
```
The board only reads sensors and streams raw frames (`LUMENEST/1`, one JSON line each with a CRC-32). The PC runs the tested engine. The board's frames carry
`"src":"REAL"`, so a backend started with `--source simulated` refuses it, and the emulator (`src=SIMULATED`) is refused by a REAL backend.

## 2. Wiring (values from `firmware/hardware/board_config.h`; every VERIFY must be checked against the MYOSA documentation)
| Signal | Default | Check |
|---|---|---|
| I2C SDA / SCL | GPIO 21 / 22, 100 kHz | VERIFY on the MYOSA motherboard |
| APDS9960 (light) | 0x39 | fixed by the chip |
| MPU6050 (tilt) | 0x68 (0x69 if AD0 high) | VERIFY |
| SI7021 (temperature) | 0x40 | fixed by the chip |
| SSD1306 OLED (not used by the streaming sketch) | 0x3C / 0x3D | VERIFY |
| Fixture LED / buzzer | GPIO 25 (fallback buzzer) | VERIFY; MYOSA actuator-board interface is not implemented |
Mount the light sensor under the neutral-density window used during calibration; keep the MPU6050 rigidly fixed to the sensor head (axis directions / `up_sign` must be confirmed).

## 3. Flash the board
1. Install the Arduino IDE (or arduino-cli) with the ESP32 core; libraries *Adafruit GFX*, *Adafruit SSD1306*; install `firmware/lumenest_core` as a library (copy to your `Arduino/libraries`).
2. `scripts/build_device_sketch.sh` (or copy `firmware/hardware/lumenest_drivers.h` and `board_config.h` next to the sketch by hand).
3. Open `firmware_device/lumenest_stream/LumenestDevice.ino`, board *ESP32 Dev Module*, upload. Serial monitor 115200 baud shows one `hello` line, then one `data` line per second.
4. Optional WiFi: copy `wifi_secrets.h.example` to `wifi_secrets.h`, define `LUMENEST_WIFI`; the same lines are served on TCP 8266 and as REST (`GET /api/health`, `GET /api/raw`).

## 4. Connect the PC
USB serial (Windows: find the COM port in Device Manager -> Ports):
```powershell
.\scripts\start_hardware.ps1 -Port COM5          # = python run_dashboard.py --sensors device --source real --device serial:COM5@115200
```
Other transports: `--device tcp:192.168.4.1:8266`, `--device http://192.168.4.1`. Settings can also be edited on the **Hardware** tab (stored in `config/hardware.json`).
Expected on the Hardware tab: state **STREAMING**, rate ~1 Hz, "src=REAL", rejected frames ~0. Live tab: source badge **REAL DATA**, relative units (no calibrated profile yet).

## 5. What the bridge does
* **Handshake**: sends `hello` + `config(interval)`; waits for the device's `hello` (src, firmware, sensors). Wrong source or protocol version -> **REFUSED** (no retry; fix and press *Connect*).
* **Rejects** malformed frames (bad CRC / JSON / schema, NaN, over-long line, replayed sequence, wrong source) and lists them with reasons; odd-but-valid values still go to the engine, which reports INVALID / SATURATED.
* **Watchdog**: no valid frame for `stall_timeout_s` (default 4 s) -> **STALLED**, engine reports SENSOR_FAULT, dose pauses; reconnect with back-off 1, 2, 4 ... 30 s.
* **Disconnect** button pauses automatic reconnection until *Connect*.

## 6. Known limitations
* `ambient_clear` is sent as -1 (not measured), so ambient contamination cannot be detected on hardware yet.
* ATIME/gain on the chip (1x, ATIME 219) must equal the profile's `sensor_gain_x` / `sensor_atime`; the driver checks by read-back.
* One board at a time; no authentication on any link.
