// Lumenest bring-up sketch (1 Hz). UNTESTED ON HARDWARE.
// Wires the real drivers to the tested core and prints one CSV line per second. All readings from the
// real drivers are tagged REAL; the core refuses to mix them with SIMULATED data.
// Needs: Adafruit SSD1306 + Adafruit GFX libraries; copy firmware/hardware/*.h next to this sketch.
#include <lumenest.h>
#include "lumenest_drivers.h"
using namespace lumenest;

// Relative-only profile, identical to config/profiles/uncalibrated_relative (no conversion factor).
static const char PROFILE[] =
  "id=uncalibrated_relative\nversion=1.0.0\nrevision=1\nhash=none\ndata_source=0\nchannel=3\ngain=1\natime=219\n"
  "ref_calibrated=0\nref_complete=0\nn_train=0\nn_heldout=0\nheldout_err=-1.0\nnpoly=2\nc0=0.0\nc1=1.0\n";

Apds9960Driver light; Mpu6050Driver imu; Si7021Driver temp; OledDisplay oled; GpioBuzzer gpio_buzzer;
SensorHub hub(&light, &imu, &temp);
Engine engine; BuzzerController buzzer(&gpio_buzzer);
bool imu_ok, temp_ok;

void setup() {
  Serial.begin(115200);
  Wire.begin(LUMENEST_I2C_SDA, LUMENEST_I2C_SCL); Wire.setClock(LUMENEST_I2C_CLOCK_HZ);
  gpio_buzzer.begin(); oled.begin();
  bool l = light.begin() && light.configure(engine.cfg.validation.gain_x, engine.cfg.validation.atime);
  imu_ok = imu.begin(); temp_ok = temp.begin();
  Serial.println(l ? "light OK" : "light NOT FOUND");
  if (!parse_compact(PROFILE, engine.profile) || engine.begin() != ENGINE_OK) { Serial.println("profile error"); while (true) {} }
  engine.cfg.alert.low_threshold = 0.5;       // relative units: set from your own bench data
  engine.start_session(millis());
}

void loop() {
  static uint32_t last = 0; uint32_t now = millis();
  if (now - last < 1000) return;
  last = now;
  HubSnapshot s = hub.poll(now);
  LightReading L = s.light; L.status = s.light_status;
  ImuReading I = s.imu; I.status = s.imu_status;
  TempReading T = s.temp; T.status = s.temp_status;
  EngineOutput o;
  if (engine.process(now, L, I, T, o) != ENGINE_OK) return;
  DisplayLines lines; engine.display_lines(o, lines); oled.show(lines);
  buzzer.update(now, o.pattern, o.alarm_active);
  Serial.printf("REAL,%lu,%u,%u,%.4f,%.4f,%.4f,%u\n", (unsigned long)now, o.validity, o.alert_state, o.relative_response, o.value, o.dose, o.tilt_state);
}
