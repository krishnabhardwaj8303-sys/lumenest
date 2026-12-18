// A8 - OLED text layout and buzzer patterns. Twin of core_python/lumenest/display.py
// 128x64 SSD1306, text size 1: 8 lines x 21 characters (+ NUL).
#pragma once
#include <stdio.h>
#include <string.h>
#include "lumenest_types.h"

namespace lumenest {

static const int DISPLAY_COLS = 21;
static const int DISPLAY_ROWS = 8;

struct DisplayModel {
  uint8_t alert_state = ALERT_INITIALIZING;
  bool value_valid = false;
  real_t value = 0.0;
  uint8_t unit = UNIT_RELATIVE;
  real_t dose = 0.0;
  uint8_t dose_unit = UNIT_RELATIVE;
  uint8_t tilt_state = TILT_OK;
  real_t tilt_deg = 0.0;
  uint8_t light_validity = V_VALID;
  bool temp_valid = false;
  real_t temp_c = 0.0;
  uint32_t low_elapsed_ms = 0;
  uint32_t low_duration_ms = 60000;
  bool alarm_active = false, acknowledged = false;
  uint8_t session = SESSION_IDLE;
  uint8_t source = SRC_SIMULATED;
  char profile_id[24] = "";
  // Always use this instead of strcpy: truncates safely.
  void set_profile_id(const char* s) { strncpy(profile_id, s, sizeof profile_id - 1); profile_id[sizeof profile_id - 1] = 0; }
};

inline void fmt_value(real_t x, char* out, size_t n) {
  if (x != x) { snprintf(out, n, "--"); return; }
  if (x < 0) x = 0.0;
  if (x >= 999999.5) snprintf(out, n, ">1e6");
  else if (x < 10) snprintf(out, n, "%.3f", (double)x);
  else if (x < 100) snprintf(out, n, "%.2f", (double)x);
  else if (x < 999.5) snprintf(out, n, "%.1f", (double)x);
  else snprintf(out, n, "%.0f", (double)x);
}

namespace detail {
static const char* const STATE_NAME[7] = {"INIT", "NORMAL", "LOW IRR", "REPOSITION", "INVALID", "SATURATED", "SENS FAULT"};
static const char* const SESSION_NAME[3] = {"IDLE", "RUN", "STOP"};
inline const char* light_tag(uint8_t v) {
  switch (v) { case V_VALID: return "OK"; case V_SATURATED: return "SAT"; case V_AMBIENT: return "AMB";
               case V_IMPLAUSIBLE: return "BAD"; default: return "FLT"; }
}
inline const char* imu_tag(uint8_t s) {
  switch (s) { case TILT_OK: return "OK"; case TILT_OUT_OF_RANGE: return "TLT"; case TILT_UNRELIABLE: return "MOV"; default: return "FLT"; }
}
}  // namespace detail

typedef char DisplayLines[DISPLAY_ROWS][DISPLAY_COLS + 1];

inline void format_display(const DisplayModel& m, DisplayLines L) {
  char big[96], v[24], tb[24];
  for (int i = 0; i < DISPLAY_ROWS; i++) L[i][0] = 0;
  auto put = [&](int row, const char* s) { strncpy(L[row], s, DISPLAY_COLS); L[row][DISPLAY_COLS] = 0; };

  snprintf(big, sizeof big, "LUMENEST %s", detail::STATE_NAME[m.alert_state]); put(0, big);
  if (m.value_valid) {
    fmt_value(m.value, v, sizeof v);
    snprintf(big, sizeof big, m.unit == UNIT_RELATIVE ? "REL %s a.u." : "IRR %s uW/cm2/nm", v);
  } else snprintf(big, sizeof big, "IRR ----");
  put(1, big);
  fmt_value(m.dose, v, sizeof v);
  snprintf(big, sizeof big, m.dose_unit == UNIT_RELATIVE ? "DOSE %s a.u.*s" : "DOSE %s uJ/cm2/nm", v); put(2, big);
  switch (m.tilt_state) {
    case TILT_OK: snprintf(big, sizeof big, "TILT %.1f deg OK", (double)m.tilt_deg); break;
    case TILT_OUT_OF_RANGE: snprintf(big, sizeof big, "TILT %.1f deg OUT", (double)m.tilt_deg); break;
    case TILT_UNRELIABLE: snprintf(big, sizeof big, "TILT MOVING"); break;
    default: snprintf(big, sizeof big, "TILT -- (IMU)"); break;
  }
  put(3, big);
  if (m.temp_valid) snprintf(tb, sizeof tb, "%.1fC", (double)m.temp_c); else snprintf(tb, sizeof tb, "--");
  snprintf(big, sizeof big, "S L:%s I:%s T:%s", detail::light_tag(m.light_validity), detail::imu_tag(m.tilt_state), tb);
  put(4, big);
  const uint8_t s = m.alert_state;
  if (s == ALERT_LOW_IRRADIANCE) snprintf(big, sizeof big, "BELOW LIMIT");
  else if (s == ALERT_REPOSITION) snprintf(big, sizeof big, "REPOSITION HEAD");
  else if (s == ALERT_INVALID) snprintf(big, sizeof big, "INVALID READING");
  else if (s == ALERT_SATURATED) snprintf(big, sizeof big, "SATURATED-ADD ND");
  else if (s == ALERT_SENSOR_FAULT) snprintf(big, sizeof big, "CHECK SENSORS");
  else if (m.low_elapsed_ms > 0)
    snprintf(big, sizeof big, "LOW TIMER %u/%us", (unsigned)(m.low_elapsed_ms / 1000), (unsigned)(m.low_duration_ms / 1000));
  else big[0] = 0;
  put(5, big);
  const char* alarm = (m.acknowledged && s >= ALERT_LOW_IRRADIANCE) ? "ACK" : (m.alarm_active ? "ALARM" : "");
  snprintf(big, sizeof big, "SESS %s %s", detail::SESSION_NAME[m.session], alarm);
  { int n = (int)strlen(big); while (n > 0 && big[n - 1] == ' ') big[--n] = 0; }
  put(6, big);
  char pid[12]; strncpy(pid, m.profile_id, 11); pid[11] = 0;
  snprintf(big, sizeof big, "%s %s", m.source == SRC_SIMULATED ? "SIMULATED" : "REAL", pid); put(7, big);
}

// ---- buzzer patterns: (on_ms, off_ms) segments repeated while the alarm is active
struct BuzSeg { uint16_t on, off; };
inline int buzzer_segments(uint8_t pattern, BuzSeg* out) {
  switch (pattern) {
    case BUZ_LOW: out[0] = {200, 1800}; return 1;
    case BUZ_INVALID_POSITION: out[0] = {100, 100}; out[1] = {100, 700}; return 2;
    case BUZ_SENSOR_FAILURE: out[0] = {700, 300}; return 1;
    default: return 0;
  }
}
inline uint32_t buzzer_period_ms(uint8_t pattern) {
  BuzSeg s[2]; int n = buzzer_segments(pattern, s); uint32_t p = 0;
  for (int i = 0; i < n; i++) p += s[i].on + s[i].off;
  return p;
}
inline bool buzzer_is_on(uint8_t pattern, uint32_t elapsed) {
  BuzSeg s[2]; int n = buzzer_segments(pattern, s);
  if (n == 0) return false;
  uint32_t t = elapsed % buzzer_period_ms(pattern);
  for (int i = 0; i < n; i++) {
    if (t < s[i].on) return true;
    t -= s[i].on;
    if (t < s[i].off) return false;
    t -= s[i].off;
  }
  return false;
}

}  // namespace lumenest
