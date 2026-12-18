// A7 - alert state machine. Twin of core_python/lumenest/alerts.py
// Priority: SENSOR_FAULT > SATURATED > INVALID > REPOSITION > LOW_IRRADIANCE > NORMAL.
#pragma once
#include "lumenest_types.h"

namespace lumenest {

static const int EVENT_CAPACITY = 32;

struct AlertConfig {
  real_t low_threshold = 1.0;        // same unit as the processed value; MUST be set by the user
  uint32_t low_duration_ms = 60000;
  real_t low_hyst_frac = 0.05;
  uint32_t recover_ms = 2000;
  uint32_t init_ms = 3000;
};
struct AlertInput {
  uint32_t now_ms = 0;
  bool sensor_fault = false, saturated = false, invalid = false, reposition = false;
  bool value_valid = false;
  real_t value = 0.0;
};
struct AlertEvent { uint32_t t_ms; uint8_t kind, from_state, to_state; };
struct AlertOutput { uint8_t state; bool alarm_active; uint8_t pattern; bool acknowledged; uint32_t low_elapsed_ms; };

inline bool is_alarm_state(uint8_t s) { return s >= ALERT_LOW_IRRADIANCE; }
inline uint8_t pattern_for_state(uint8_t s) {
  switch (s) {
    case ALERT_LOW_IRRADIANCE: return BUZ_LOW;
    case ALERT_REPOSITION: case ALERT_INVALID: case ALERT_SATURATED: return BUZ_INVALID_POSITION;
    case ALERT_SENSOR_FAULT: return BUZ_SENSOR_FAILURE;
    default: return BUZ_NONE;
  }
}

class AlertMachine {
 public:
  explicit AlertMachine(const AlertConfig& c = AlertConfig()) : cfg(c) { reset(); }
  AlertConfig cfg;
  uint8_t state;
  bool acknowledged;

  void reset() {
    fault_ = Latch(); sat_ = Latch(); inval_ = Latch(); repos_ = Latch(); low_ = Latch();
    low_timer_running_ = false; low_below_since_ = 0; started_ = false; init_start_ = 0;
    state = ALERT_INITIALIZING; acknowledged = false; ev_count_ = 0; ev_head_ = 0; event_total = 0;
  }
  uint32_t event_total;
  int event_count() const { return ev_count_; }
  // i = 0 is the OLDEST retained event
  const AlertEvent& event_at(int i) const { return ev_[(ev_head_ + EVENT_CAPACITY - ev_count_ + i) % EVENT_CAPACITY]; }

  AlertOutput update(const AlertInput& in) {
    const uint32_t now = in.now_ms;
    if (!started_) { started_ = true; init_start_ = now; }
    fault_.update(in.sensor_fault, now, cfg.recover_ms);
    sat_.update(in.saturated, now, cfg.recover_ms);
    inval_.update(in.invalid, now, cfg.recover_ms);
    repos_.update(in.reposition, now, cfg.recover_ms);

    const bool usable = in.value_valid && !in.sensor_fault && !in.saturated && !in.invalid && !in.reposition;
    const real_t upper = cfg.low_threshold * (1.0 + cfg.low_hyst_frac);
    if (usable) {
      if (in.value < cfg.low_threshold) {
        if (!low_timer_running_) { low_timer_running_ = true; low_below_since_ = now; }
        low_.pending = false;
        if (elapsed_ms(low_below_since_, now) >= cfg.low_duration_ms) low_.active = true;
      } else if (in.value >= upper) {
        low_timer_running_ = false;
        if (low_.active) {
          if (!low_.pending) { low_.pending = true; low_.since = now; }
          if (elapsed_ms(low_.since, now) >= cfg.recover_ms) { low_.active = false; low_.pending = false; }
        }
      } else {
        low_.pending = false;
      }
    } else {
      low_timer_running_ = false;
      low_.pending = false;
    }

    uint8_t next;
    if (fault_.active) next = ALERT_SENSOR_FAULT;
    else if (sat_.active) next = ALERT_SATURATED;
    else if (inval_.active) next = ALERT_INVALID;
    else if (repos_.active) next = ALERT_REPOSITION;
    else if (low_.active) next = ALERT_LOW_IRRADIANCE;
    else if (elapsed_ms(init_start_, now) < cfg.init_ms) next = ALERT_INITIALIZING;
    else next = ALERT_NORMAL;

    if (next != state) { push(now, EV_STATE_CHANGE, state, next); state = next; acknowledged = false; }
    return output(now);
  }

  bool acknowledge(uint32_t now) {
    if (is_alarm_state(state) && !acknowledged) { acknowledged = true; push(now, EV_ACK, state, state); return true; }
    return false;
  }
  AlertOutput output(uint32_t now) const {
    AlertOutput o;
    o.state = state; o.acknowledged = acknowledged;
    o.alarm_active = is_alarm_state(state) && !acknowledged;
    o.pattern = o.alarm_active ? pattern_for_state(state) : (uint8_t)BUZ_NONE;
    o.low_elapsed_ms = low_timer_running_ ? elapsed_ms(low_below_since_, now) : 0;
    return o;
  }

 private:
  struct Latch {
    bool active = false, pending = false; uint32_t since = 0;
    void update(bool raw, uint32_t now, uint32_t recover_ms) {
      if (raw) { active = true; pending = false; }
      else if (active) {
        if (!pending) { pending = true; since = now; }
        if (elapsed_ms(since, now) >= recover_ms) { active = false; pending = false; }
      }
    }
  };
  void push(uint32_t t, uint8_t kind, uint8_t from, uint8_t to) {
    ev_[ev_head_] = {t, kind, from, to};
    ev_head_ = (ev_head_ + 1) % EVENT_CAPACITY;
    if (ev_count_ < EVENT_CAPACITY) ev_count_++;
    event_total++;
  }
  Latch fault_, sat_, inval_, repos_, low_;
  bool low_timer_running_, started_;
  uint32_t low_below_since_, init_start_;
  AlertEvent ev_[EVENT_CAPACITY];
  int ev_count_, ev_head_;
};

}  // namespace lumenest
