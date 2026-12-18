// A2 - sample validation. Twin of core_python/lumenest/validation.py
#pragma once
#include "lumenest_types.h"

namespace lumenest {

static const real_t ATIME_STEP_MS = 2.78;
static const real_t ADC_MAX = 65535.0;

struct ValidationConfig {
  uint8_t gain_x = 1;
  uint8_t atime = 219;
  real_t sat_fraction = 0.98;        // PROVISIONAL
  real_t min_clear_ratio = 0.5;      // PROVISIONAL
  real_t ambient_fraction_max = 0.2; // PROVISIONAL
  bool bg_enabled = false;
  real_t bg_min = 0.0, bg_max = 1e9;
  real_t bg_min_green_counts = 10.0;
};

struct ValidationResult {
  uint8_t validity;
  uint8_t reasons;
  real_t max_count;
  bool valid() const { return validity == V_VALID; }
};

inline real_t integration_ms(uint8_t atime) { return (256 - (int)atime) * ATIME_STEP_MS; }
inline real_t max_count_for(uint8_t atime) {
  real_t m = 1025.0 * (256 - (int)atime);
  return m < ADC_MAX ? m : ADC_MAX;
}
inline bool bad_count(real_t x) { return x != x || x < 0.0 || x > ADC_MAX; }

inline ValidationResult validate_light_sample(const LightReading& r, const ValidationConfig& c) {
  ValidationResult res;
  res.max_count = max_count_for(c.atime);
  if (r.status != SS_OK) { res.validity = V_SENSOR_FAULT; res.reasons = R_STATUS; return res; }
  uint8_t bits = 0;
  const real_t ch[4] = {r.clear, r.red, r.green, r.blue};
  const real_t sat_limit = c.sat_fraction * res.max_count;
  bool any_bad = false, any_sat = false;
  for (int i = 0; i < 4; i++) {
    if (bad_count(ch[i])) any_bad = true;
    else if (ch[i] >= sat_limit) any_sat = true;
  }
  if (any_bad) bits |= R_RANGE;
  if (any_sat) bits |= R_SATURATED;
  if (r.gain_x != c.gain_x || r.atime != c.atime) bits |= R_CONFIG_MISMATCH;
  if (!(bits & R_RANGE)) {
    real_t mx = r.red;
    if (r.green > mx) mx = r.green;
    if (r.blue > mx) mx = r.blue;
    if (r.clear < c.min_clear_ratio * mx) bits |= R_CHANNEL_RATIO;
    if (r.ambient_clear >= 0.0) {
      if (r.clear <= 0.0) { if (r.ambient_clear > 0.0) bits |= R_AMBIENT_FRACTION; }
      else if (r.ambient_clear / r.clear > c.ambient_fraction_max) bits |= R_AMBIENT_FRACTION;
    }
    if (c.bg_enabled && r.green >= c.bg_min_green_counts) {
      real_t ratio = r.blue / r.green;
      if (ratio < c.bg_min || ratio > c.bg_max) bits |= R_BG_RATIO;
    }
  }
  res.reasons = bits;
  if (bits & R_SATURATED) res.validity = V_SATURATED;
  else if (bits & (R_RANGE | R_CHANNEL_RATIO | R_CONFIG_MISMATCH)) res.validity = V_IMPLAUSIBLE;
  else if (bits & (R_AMBIENT_FRACTION | R_BG_RATIO)) res.validity = V_AMBIENT;
  else res.validity = V_VALID;
  return res;
}

inline bool validate_temperature(uint8_t status, real_t temp_c) {
  return status == SS_OK && temp_c == temp_c && temp_c >= -40.0 && temp_c <= 125.0;
}

}  // namespace lumenest
