// A3 - tilt validity. Twin of core_python/lumenest/tilt.py.
// No numerical tilt correction here (see lumenest_compensation.h).
#pragma once
#include "lumenest_types.h"

namespace lumenest {

struct TiltConfig {
  real_t max_tilt_deg = 10.0;   // PROVISIONAL
  real_t hysteresis_deg = 2.0;
  real_t mag_min_g = 0.85;
  real_t mag_max_g = 1.15;
  int8_t up_sign = 1;
};
struct TiltResult { uint8_t state; real_t tilt_deg, pitch_deg, roll_deg, mag_g; };

inline void compute_orientation(real_t ax, real_t ay, real_t az, int up_sign,
                                real_t& tilt, real_t& pitch, real_t& roll, real_t& mag) {
  const real_t r2d = 180.0 / kPi;
  mag = sqrt(ax * ax + ay * ay + az * az);
  if (mag < 1e-9) { tilt = pitch = roll = 0.0; return; }
  real_t c = (az * up_sign) / mag;
  if (c > 1.0) c = 1.0;
  if (c < -1.0) c = -1.0;
  tilt = acos(c) * r2d;
  pitch = atan2(-ax, sqrt(ay * ay + az * az)) * r2d;
  roll = atan2(ay, az) * r2d;
}

class TiltValidator {
 public:
  explicit TiltValidator(const TiltConfig& c = TiltConfig()) : cfg(c) {}
  TiltConfig cfg;
  void reset() { out_of_range_ = false; }
  TiltResult update(uint8_t status, real_t ax, real_t ay, real_t az) {
    TiltResult r = {TILT_FAULT, 0, 0, 0, 0};
    if (status != SS_OK) { r.state = TILT_FAULT; return r; }
    if (ax != ax || ay != ay || az != az) { r.state = TILT_UNRELIABLE; return r; }
    real_t tilt, pitch, roll, mag;
    compute_orientation(ax, ay, az, cfg.up_sign, tilt, pitch, roll, mag);
    r.tilt_deg = tilt; r.pitch_deg = pitch; r.roll_deg = roll; r.mag_g = mag;
    if (mag < cfg.mag_min_g || mag > cfg.mag_max_g) { r.state = TILT_UNRELIABLE; return r; }
    if (out_of_range_) { if (tilt < cfg.max_tilt_deg - cfg.hysteresis_deg) out_of_range_ = false; }
    else if (tilt > cfg.max_tilt_deg) out_of_range_ = true;
    r.state = out_of_range_ ? TILT_OUT_OF_RANGE : TILT_OK;
    return r;
  }
 private:
  bool out_of_range_ = false;
};

}  // namespace lumenest
