// A5 - compensation switches. Twin of core_python/lumenest/compensation.py
#pragma once
#include "lumenest_calibration.h"

namespace lumenest {

struct CompensationSwitches { bool tilt_enabled = false; bool temp_enabled = false; };
struct CompensationResult { real_t value; uint8_t tilt_status, temp_status; real_t tilt_factor, temp_factor; };

inline CompensationResult apply_compensation(real_t value, const CalibrationProfile& p, const CompensationSwitches& sw,
                                             uint8_t tilt_state, real_t tilt_deg, bool temp_valid, real_t temp_c) {
  CompensationResult r = {value, COMP_OFF, COMP_OFF, 1.0, 1.0};
  if (sw.tilt_enabled) {
    if (!p.tilt_model) r.tilt_status = COMP_NO_MODEL;
    else if (!p.tilt_validated) r.tilt_status = COMP_NOT_VALIDATED;
    else if (tilt_state != TILT_OK) r.tilt_status = COMP_UNAVAILABLE;
    else {
      real_t f = 1.0 + p.tilt_c1 * tilt_deg + p.tilt_c2 * tilt_deg * tilt_deg;
      if (f > 0.0) { r.tilt_factor = f; r.tilt_status = COMP_APPLIED; r.value = r.value / f; }
      else r.tilt_status = COMP_UNAVAILABLE;
    }
  }
  if (sw.temp_enabled) {
    if (!p.temp_model) r.temp_status = COMP_NO_MODEL;
    else if (!p.temp_validated) r.temp_status = COMP_NOT_VALIDATED;
    else if (!temp_valid) r.temp_status = COMP_UNAVAILABLE;
    else {
      real_t f = 1.0 + p.temp_k * (temp_c - p.temp_ref);
      if (f > 0.0) { r.temp_factor = f; r.temp_status = COMP_APPLIED; r.value = r.value / f; }
      else r.temp_status = COMP_UNAVAILABLE;
    }
  }
  return r;
}

}  // namespace lumenest
