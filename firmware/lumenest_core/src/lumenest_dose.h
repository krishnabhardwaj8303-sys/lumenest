// A6 - trapezoidal dose integration. Twin of core_python/lumenest/dose.py
// Accumulators are double on purpose: a float accumulator would lose precision in long sessions.
#pragma once
#include "lumenest_types.h"

namespace lumenest {

struct DoseConfig { uint32_t max_gap_ms = 5000; };

class DoseIntegrator {
 public:
  explicit DoseIntegrator(const DoseConfig& c = DoseConfig()) : cfg(c) { zero(); }
  DoseConfig cfg;
  uint8_t state = SESSION_IDLE;
  uint32_t session_id = 0;
  double dose, valid_s, paused_invalid_s, gap_s, total_s;
  uint32_t sample_count, rejected_nonmonotonic, rejected_unit, ignored;
  uint8_t unit;
  uint32_t started_ms;

  void start(uint32_t now) {
    if (state == SESSION_RUNNING) return;
    if (state == SESSION_IDLE) { session_id++; zero(); started_ms = now; }
    have_prev_ = false;
    state = SESSION_RUNNING;
  }
  void stop() { if (state == SESSION_RUNNING) { state = SESSION_STOPPED; have_prev_ = false; } }
  void reset() { zero(); state = SESSION_IDLE; }

  uint8_t add_sample(uint32_t t_ms, real_t value, bool valid, uint8_t u) {
    if (state != SESSION_RUNNING) { ignored++; return DOSE_IGNORED_NOT_RUNNING; }
    if (valid && (value != value || isinf(value) || value < 0.0)) valid = false;
    if (valid) {
      if (unit == UNIT_NONE) unit = u;
      else if (u != unit) { rejected_unit++; return DOSE_REJECTED_UNIT_MISMATCH; }
    }
    if (have_prev_) {
      uint32_t dt = elapsed_ms(prev_t_, t_ms);
      if (dt == 0 || dt >= 0x80000000u) { rejected_nonmonotonic++; return DOSE_REJECTED_NONMONOTONIC; }
      double dts = dt / 1000.0;
      total_s += dts;
      if (prev_valid_ && valid) {
        if (dt <= cfg.max_gap_ms) { dose += 0.5 * (prev_v_ + value) * dts; valid_s += dts; }
        else gap_s += dts;
      } else paused_invalid_s += dts;
    }
    have_prev_ = true; prev_t_ = t_ms; prev_v_ = valid ? value : 0.0; prev_valid_ = valid;
    sample_count++;
    return DOSE_ACCEPTED;
  }
  const char* unit_label() const {
    return unit == UNIT_PHYSICAL ? "uJ/cm2/nm" : unit == UNIT_RELATIVE ? "a.u.*s" : "";
  }
 private:
  void zero() {
    dose = valid_s = paused_invalid_s = gap_s = total_s = 0.0;
    sample_count = rejected_nonmonotonic = rejected_unit = ignored = 0;
    unit = UNIT_NONE; have_prev_ = false; prev_t_ = 0; prev_v_ = 0.0; prev_valid_ = false; started_ms = 0;
  }
  bool have_prev_ = false, prev_valid_ = false;
  uint32_t prev_t_ = 0;
  double prev_v_ = 0.0;
};

}  // namespace lumenest
