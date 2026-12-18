// A1 - per-sensor connection monitoring. Twin of core_python/lumenest/sensors/monitor.py
#pragma once
#include "lumenest_types.h"

namespace lumenest {

struct MonitorConfig {
  uint32_t interval_ms = 1000;
  uint16_t fault_after_failures = 3;
  uint16_t stale_factor = 5;
};

class ChannelMonitor {
 public:
  explicit ChannelMonitor(const MonitorConfig& c = MonitorConfig()) : cfg(c) {}
  MonitorConfig cfg;
  uint32_t failures = 0;
  bool due(uint32_t now) const { return !polled_once_ || elapsed_ms(last_poll_, now) >= cfg.interval_ms; }
  void mark_polled(uint32_t now) { polled_once_ = true; last_poll_ = now; }
  void update(uint32_t now, bool ok) {
    if (ok) { failures = 0; ever_ok_ = true; last_ok_ = now; } else { failures++; }
  }
  uint8_t state(uint32_t now) const {
    if (failures >= cfg.fault_after_failures) return CH_DISCONNECTED;
    if (ever_ok_ && (uint64_t)elapsed_ms(last_ok_, now) > (uint64_t)cfg.stale_factor * cfg.interval_ms) return CH_STALE;
    if (failures > 0) return CH_DEGRADED;
    if (ever_ok_) return CH_OK;
    return CH_UNKNOWN;
  }
 private:
  bool ever_ok_ = false, polled_once_ = false;
  uint32_t last_ok_ = 0, last_poll_ = 0;
};

inline uint8_t effective_status(uint8_t raw, uint8_t chan_state) {
  if (chan_state == CH_DISCONNECTED) return raw == SS_OK ? (uint8_t)SS_NOT_RESPONDING : raw;
  if (chan_state == CH_STALE || chan_state == CH_UNKNOWN) return SS_TIMEOUT;
  return raw;
}

}  // namespace lumenest
