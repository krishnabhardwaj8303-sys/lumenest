// Real hardware drivers implementing the lumenest sensor interfaces.
// ================================================================================
//  UNTESTED ON HARDWARE.  Register maps are taken from the chip datasheets (APDS-9960,
//  MPU-6050, Si7021, SSD1306 via Adafruit library) and compile-checked against host stubs only.
//  Verify on the real MYOSA boards using docs/HARDWARE_INTEGRATION_CHECKLIST.md.
// ================================================================================
#pragma once
#ifdef ARDUINO
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_SSD1306.h>
#include "lumenest.h"
#include "board_config.h"

namespace lumenest {

namespace i2c {
// Returns true on success.
inline bool write_reg(TwoWire& w, uint8_t addr, uint8_t reg, uint8_t val) {
  w.beginTransmission(addr); w.write(reg); w.write(val); return w.endTransmission() == 0;
}
inline bool read_regs(TwoWire& w, uint8_t addr, uint8_t reg, uint8_t* buf, uint8_t n) {
  w.beginTransmission(addr); w.write(reg);
  if (w.endTransmission(false) != 0) return false;
  if (w.requestFrom(addr, n) != n) return false;
  for (uint8_t i = 0; i < n; i++) buf[i] = (uint8_t)w.read();
  return true;
}
}  // namespace i2c

// ---------------------------------------------------------------- APDS-9960 (colour/ambient)
class Apds9960Driver : public LightSensorIf {
 public:
  explicit Apds9960Driver(TwoWire& w = Wire, uint8_t addr = LUMENEST_APDS9960_ADDR) : w_(w), addr_(addr) {}
  bool begin() {
    uint8_t id = 0;
    if (!i2c::read_regs(w_, addr_, 0x92, &id, 1)) return false;           // ID register
    if (id != 0xAB && id != 0xA8) return false;                           // APDS-9960 ID values
    if (!i2c::write_reg(w_, addr_, 0x80, 0x01)) return false;             // ENABLE: PON
    delay(10);
    return i2c::write_reg(w_, addr_, 0x80, 0x03);                         // ENABLE: PON | AEN (colour engine)
  }
  bool configure(uint8_t gain_x, uint8_t atime) override {
    uint8_t code = gain_x == 1 ? 0 : gain_x == 4 ? 1 : gain_x == 16 ? 2 : gain_x == 64 ? 3 : 255;
    if (code == 255) return false;
    if (!i2c::write_reg(w_, addr_, 0x81, atime)) return false;            // ATIME
    if (!i2c::write_reg(w_, addr_, 0x8F, code)) return false;             // CONTROL.AGAIN
    uint8_t a = 0, c = 0;
    if (!i2c::read_regs(w_, addr_, 0x81, &a, 1) || !i2c::read_regs(w_, addr_, 0x8F, &c, 1)) return false;
    gain_ = gain_x; atime_ = atime;
    return a == atime && (c & 0x03) == code;                              // read-back verification
  }
  LightReading read(uint32_t now) override {
    LightReading r; r.t_ms = now; r.source = SRC_REAL; r.gain_x = gain_; r.atime = atime_;
    uint8_t st = 0;
    if (!i2c::read_regs(w_, addr_, 0x93, &st, 1)) { r.status = SS_BUS_ERROR; return r; }    // STATUS
    if (!(st & 0x01)) { r.status = SS_TIMEOUT; return r; }                // AVALID not set: no new integration yet
    uint8_t b[8];
    if (!i2c::read_regs(w_, addr_, 0x94, b, 8)) { r.status = SS_BUS_ERROR; return r; }      // CDATAL..BDATAH
    r.clear = (real_t)(b[0] | (b[1] << 8)); r.red = (real_t)(b[2] | (b[3] << 8));
    r.green = (real_t)(b[4] | (b[5] << 8)); r.blue = (real_t)(b[6] | (b[7] << 8));
    r.status = SS_OK; return r;
  }
 private:
  TwoWire& w_; uint8_t addr_; uint8_t gain_ = 1, atime_ = 219;
};

// ------------------------------------------------------------------------ MPU-6050 (accel)
class Mpu6050Driver : public ImuSensorIf {
 public:
  explicit Mpu6050Driver(TwoWire& w = Wire, uint8_t addr = LUMENEST_MPU6050_ADDR) : w_(w), addr_(addr) {}
  bool begin() {
    uint8_t who = 0;
    if (!i2c::read_regs(w_, addr_, 0x75, &who, 1) || (who != 0x68 && who != 0x70 && who != 0x72)) return false;  // WHO_AM_I
    if (!i2c::write_reg(w_, addr_, 0x6B, 0x00)) return false;             // PWR_MGMT_1: wake up
    return i2c::write_reg(w_, addr_, 0x1C, 0x00);                         // ACCEL_CONFIG: +/-2 g (16384 LSB/g)
  }
  ImuReading read(uint32_t now) override {
    ImuReading r; r.t_ms = now; r.source = SRC_REAL;
    uint8_t b[6];
    if (!i2c::read_regs(w_, addr_, 0x3B, b, 6)) { r.status = SS_BUS_ERROR; return r; }      // ACCEL_XOUT_H..ZOUT_L
    r.ax = (int16_t)((b[0] << 8) | b[1]) / 16384.0; r.ay = (int16_t)((b[2] << 8) | b[3]) / 16384.0;
    r.az = (int16_t)((b[4] << 8) | b[5]) / 16384.0; r.status = SS_OK; return r;
  }
 private:
  TwoWire& w_; uint8_t addr_;
};

// ------------------------------------------------------------------------ Si7021 (temperature)
class Si7021Driver : public TempSensorIf {
 public:
  explicit Si7021Driver(TwoWire& w = Wire, uint8_t addr = LUMENEST_SI7021_ADDR) : w_(w), addr_(addr) {}
  static uint8_t crc8(const uint8_t* d, int n) {                         // poly 0x31, init 0x00 (datasheet)
    uint8_t c = 0; for (int i = 0; i < n; i++) { c ^= d[i]; for (int k = 0; k < 8; k++) c = (c & 0x80) ? (uint8_t)((c << 1) ^ 0x31) : (uint8_t)(c << 1); } return c; }
  bool begin() { w_.beginTransmission(addr_); return w_.endTransmission() == 0; }
  TempReading read(uint32_t now) override {
    TempReading r; r.t_ms = now; r.source = SRC_REAL;
    w_.beginTransmission(addr_); w_.write(0xF3);                          // measure temperature, no-hold master
    if (w_.endTransmission() != 0) { r.status = SS_BUS_ERROR; return r; }
    delay(12);                                                            // conversion <= ~10.8 ms (blocking, read at <= 1 Hz)
    if (w_.requestFrom(addr_, (uint8_t)3) != 3) { r.status = SS_TIMEOUT; return r; }
    uint8_t d[3]; for (int i = 0; i < 3; i++) d[i] = (uint8_t)w_.read();
    if (crc8(d, 2) != d[2]) { r.status = SS_BUS_ERROR; return r; }        // CRC mismatch
    r.temp_c = 175.72 * (double)((d[0] << 8) | d[1]) / 65536.0 - 46.85; r.status = SS_OK; return r;
  }
 private:
  TwoWire& w_; uint8_t addr_;
};

// ------------------------------------------------------------------------ SSD1306 OLED
class OledDisplay : public DisplayIf {
 public:
  explicit OledDisplay(TwoWire& w = Wire) : d_(128, 64, &w, -1) {}
  bool begin(uint8_t addr = LUMENEST_OLED_ADDR) { return d_.begin(SSD1306_SWITCHCAPVCC, addr); }
  void show(const char lines[8][22]) override {
    d_.clearDisplay(); d_.setTextSize(1); d_.setTextColor(SSD1306_WHITE);
    for (int i = 0; i < 8; i++) { d_.setCursor(0, i * 8); d_.print(lines[i]); }
    d_.display();
  }
 private:
  Adafruit_SSD1306 d_;
};

// ------------------------------------------------------------------------ buzzers
// GPIO fallback (works for an ACTIVE buzzer; a passive buzzer would need tone()/ledc - VERIFY the part).
class GpioBuzzer : public BuzzerIf {
 public:
  GpioBuzzer(int pin = LUMENEST_GPIO_BUZZER_PIN, bool active_high = LUMENEST_BUZZER_ACTIVE_HIGH) : pin_(pin), ah_(active_high) {}
  void begin() { pinMode(pin_, OUTPUT); set(false); }
  void set(bool on) override { digitalWrite(pin_, (on == ah_) ? HIGH : LOW); }
 private:
  int pin_; bool ah_;
};

// MYOSA actuator board: its electrical/software interface has NOT been verified from documentation.
// begin() deliberately returns false so the sketch falls back to GpioBuzzer until this is implemented.
class MyosaActuatorBuzzer : public BuzzerIf {
 public:
  bool begin() { return false; }   // TODO(hardware): implement after reading the actuator-board documentation
  void set(bool) override {}
};

}  // namespace lumenest
#endif  // ARDUINO
