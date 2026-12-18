// A1 - hardware-independent sensor interfaces + hub. Twin of core_python/lumenest/sensors/.
// Real drivers (firmware/hardware/) and test mocks implement these interfaces.
#pragma once
#include "lumenest_types.h"
#include "lumenest_channel_monitor.h"
#include "lumenest_display.h"

namespace lumenest {

class LightSensorIf { public: virtual ~LightSensorIf() {}
  virtual bool configure(uint8_t gain_x, uint8_t atime) = 0;
  virtual LightReading read(uint32_t now_ms) = 0; };
class ImuSensorIf { public: virtual ~ImuSensorIf() {} virtual ImuReading read(uint32_t now_ms) = 0; };
class TempSensorIf { public: virtual ~TempSensorIf() {} virtual TempReading read(uint32_t now_ms) = 0; };
class DisplayIf { public: virtual ~DisplayIf() {} virtual void show(const char lines[8][22]) = 0; };
class BuzzerIf { public: virtual ~BuzzerIf() {} virtual void set(bool on) = 0; };

struct HubSnapshot {
  LightReading light; ImuReading imu; TempReading temp;
  bool have_light, have_imu, have_temp;
  uint8_t light_state, imu_state, temp_state;
  uint8_t light_status, imu_status, temp_status;   // effective statuses
};

// No heap: the hub only holds pointers to sensors owned by the caller.
class SensorHub {
 public:
  SensorHub(LightSensorIf* l, ImuSensorIf* i, TempSensorIf* t,
            MonitorConfig lc = MonitorConfig(), MonitorConfig ic = MonitorConfig(), MonitorConfig tc = MonitorConfig())
      : l_(l), i_(i), t_(t), lm_(lc), im_(ic), tm_(tc) {
    snap_.have_light = snap_.have_imu = snap_.have_temp = false;
  }
  HubSnapshot poll(uint32_t now) {
    if (l_ && lm_.due(now)) { snap_.light = l_->read(now); lm_.mark_polled(now); lm_.update(now, snap_.light.status == SS_OK); snap_.have_light = true; }
    if (i_ && im_.due(now)) { snap_.imu = i_->read(now); im_.mark_polled(now); im_.update(now, snap_.imu.status == SS_OK); snap_.have_imu = true; }
    if (t_ && tm_.due(now)) { snap_.temp = t_->read(now); tm_.mark_polled(now); tm_.update(now, snap_.temp.status == SS_OK); snap_.have_temp = true; }
    snap_.light_state = lm_.state(now); snap_.imu_state = im_.state(now); snap_.temp_state = tm_.state(now);
    snap_.light_status = effective_status(snap_.have_light ? snap_.light.status : (uint8_t)SS_TIMEOUT, snap_.light_state);
    snap_.imu_status = effective_status(snap_.have_imu ? snap_.imu.status : (uint8_t)SS_TIMEOUT, snap_.imu_state);
    snap_.temp_status = effective_status(snap_.have_temp ? snap_.temp.status : (uint8_t)SS_TIMEOUT, snap_.temp_state);
    return snap_;
  }
 private:
  LightSensorIf* l_; ImuSensorIf* i_; TempSensorIf* t_;
  ChannelMonitor lm_, im_, tm_;
  HubSnapshot snap_;
};

// Drives any BuzzerIf (MYOSA actuator board or GPIO fallback) from alert output. Twin of display.BuzzerController.
class BuzzerController {
 public:
  explicit BuzzerController(BuzzerIf* b) : b_(b) {}
  bool update(uint32_t now, uint8_t pattern, bool alarm_active) {
    if (!alarm_active || pattern == BUZ_NONE) { pattern_ = BUZ_NONE; if (b_) b_->set(false); return false; }
    if (pattern != pattern_) { pattern_ = pattern; start_ = now; }
    const bool on = buzzer_is_on(pattern, elapsed_ms(start_, now));
    if (b_) b_->set(on);
    return on;
  }
 private:
  BuzzerIf* b_; uint8_t pattern_ = BUZ_NONE; uint32_t start_ = 0;
};

}  // namespace lumenest
