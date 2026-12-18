// A4 - calibration profile (compact key=value form). Twin of core_python/lumenest/calibration.py
// The device never fits; fitting is done on the PC (Python) and the profile is exported with
// export_compact(). Physical units are produced ONLY when physical_allowed() is true.
#pragma once
#include <stdlib.h>
#include <string.h>
#include "lumenest_types.h"
#include "lumenest_validation.h"

namespace lumenest {

static const real_t PHYSICAL_CLAIM_MAX_ERROR_PCT = 15.0;  // proposal E1 rule
static const int MAX_POLY = 4;

struct CalibrationProfile {
  char id[24];
  char version[12];
  char hash[20];
  uint16_t revision;
  uint8_t data_source;      // 1 = REAL fit data
  uint8_t channel;          // 0 clear, 1 red, 2 green, 3 blue
  uint8_t gain;
  uint8_t atime;
  bool ref_calibrated, ref_complete;
  int32_t n_train, n_heldout;
  real_t heldout_err;       // < 0 means unknown
  uint8_t npoly;
  real_t poly[MAX_POLY];
  bool bg_enabled;
  real_t bg_min, bg_max;
  bool temp_model; real_t temp_k, temp_ref; bool temp_validated;
  bool tilt_model; real_t tilt_c1, tilt_c2; bool tilt_validated;

  CalibrationProfile() { memset(this, 0, sizeof(*this)); npoly = 2; poly[1] = 1.0; gain = 1; atime = 219;
                          channel = 3; heldout_err = -1.0; bg_max = 1e9; temp_ref = 25.0; }

  bool physical_allowed() const {
    return data_source == 1 && ref_calibrated && ref_complete && n_train >= 3 && n_heldout >= 1 &&
           heldout_err >= 0.0 && heldout_err <= PHYSICAL_CLAIM_MAX_ERROR_PCT && npoly >= 2;
  }
  uint8_t unit() const { return physical_allowed() ? UNIT_PHYSICAL : UNIT_RELATIVE; }
};

inline real_t relative_response(real_t counts, uint8_t gain, uint8_t atime) {
  return counts / (integration_ms(atime) * gain);
}
inline real_t channel_counts(const LightReading& r, uint8_t ch) {
  switch (ch) { case 0: return r.clear; case 1: return r.red; case 2: return r.green; default: return r.blue; }
}
inline real_t poly_eval(const real_t* c, int n, real_t x) {
  real_t acc = 0.0;
  for (int i = n - 1; i >= 0; i--) acc = acc * x + c[i];
  return acc;
}
inline real_t apply_calibration(const CalibrationProfile& p, real_t rel, uint8_t& unit) {
  if (p.physical_allowed()) {
    unit = UNIT_PHYSICAL;
    real_t v = poly_eval(p.poly, p.npoly, rel);
    return v > 0.0 ? v : 0.0;
  }
  unit = UNIT_RELATIVE;
  return rel;
}

namespace detail {
inline void copy_str(char* dst, size_t n, const char* s, size_t len) {
  size_t k = len < n - 1 ? len : n - 1;
  memcpy(dst, s, k); dst[k] = 0;
}
}

// Parse the key=value text produced by export_compact(). Returns false on unknown/invalid input.
inline bool parse_compact(const char* text, CalibrationProfile& p) {
  p = CalibrationProfile();
  p.npoly = 0;
  bool have_id = false, have_poly = false;
  const char* s = text;
  while (*s) {
    const char* eol = s; while (*eol && *eol != '\n') eol++;
    const char* eq = s; while (eq < eol && *eq != '=') eq++;
    if (eq < eol) {
      size_t klen = eq - s; const char* v = eq + 1; size_t vlen = eol - v;
      char key[16]; char val[48];
      if (klen >= sizeof(key) || vlen >= sizeof(val)) return false;
      memcpy(key, s, klen); key[klen] = 0; memcpy(val, v, vlen); val[vlen] = 0;
      const double d = strtod(val, nullptr); const long l = strtol(val, nullptr, 10);
      if (!strcmp(key, "id")) { detail::copy_str(p.id, sizeof p.id, val, vlen); have_id = true; }
      else if (!strcmp(key, "version")) detail::copy_str(p.version, sizeof p.version, val, vlen);
      else if (!strcmp(key, "hash")) detail::copy_str(p.hash, sizeof p.hash, val, vlen);
      else if (!strcmp(key, "revision")) p.revision = (uint16_t)l;
      else if (!strcmp(key, "data_source")) p.data_source = (uint8_t)l;
      else if (!strcmp(key, "channel")) p.channel = (uint8_t)l;
      else if (!strcmp(key, "gain")) p.gain = (uint8_t)l;
      else if (!strcmp(key, "atime")) p.atime = (uint8_t)l;
      else if (!strcmp(key, "ref_calibrated")) p.ref_calibrated = l != 0;
      else if (!strcmp(key, "ref_complete")) p.ref_complete = l != 0;
      else if (!strcmp(key, "n_train")) p.n_train = (int32_t)l;
      else if (!strcmp(key, "n_heldout")) p.n_heldout = (int32_t)l;
      else if (!strcmp(key, "heldout_err")) p.heldout_err = d;
      else if (!strcmp(key, "npoly")) { if (l < 2 || l > MAX_POLY) return false; p.npoly = (uint8_t)l; have_poly = true; }
      else if (key[0] == 'c' && key[1] >= '0' && key[1] <= '3' && key[2] == 0) p.poly[key[1] - '0'] = d;
      else if (!strcmp(key, "bg_enabled")) p.bg_enabled = l != 0;
      else if (!strcmp(key, "bg_min")) p.bg_min = d;
      else if (!strcmp(key, "bg_max")) p.bg_max = d;
      else if (!strcmp(key, "temp_model")) p.temp_model = l != 0;
      else if (!strcmp(key, "temp_k")) p.temp_k = d;
      else if (!strcmp(key, "temp_ref")) p.temp_ref = d;
      else if (!strcmp(key, "temp_validated")) p.temp_validated = l != 0;
      else if (!strcmp(key, "tilt_model")) p.tilt_model = l != 0;
      else if (!strcmp(key, "tilt_c1")) p.tilt_c1 = d;
      else if (!strcmp(key, "tilt_c2")) p.tilt_c2 = d;
      else if (!strcmp(key, "tilt_validated")) p.tilt_validated = l != 0;
      else return false;   // unknown key: refuse rather than guess
    }
    s = *eol ? eol + 1 : eol;
  }
  if (!have_id || !have_poly) return false;
  if (!(p.gain == 1 || p.gain == 4 || p.gain == 16 || p.gain == 64) || p.channel > 3) return false;
  return true;
}

// Fixed-size store (ESP32): at most 4 profiles, latest version per id wins, one active.
class CalibrationStore {
 public:
  static const int CAPACITY = 4;
  int count() const { return n_; }
  bool add(const CalibrationProfile& p) {
    for (int i = 0; i < n_; i++)
      if (!strcmp(items_[i].id, p.id)) {
        if (!newer(p, items_[i])) return false;
        items_[i] = p; return true;
      }
    if (n_ >= CAPACITY) return false;
    items_[n_++] = p;
    if (active_ < 0) active_ = 0;
    return true;
  }
  bool set_active(const char* id) {
    for (int i = 0; i < n_; i++) if (!strcmp(items_[i].id, id)) { active_ = i; return true; }
    return false;
  }
  const CalibrationProfile* active() const { return active_ >= 0 ? &items_[active_] : nullptr; }
 private:
  static bool newer(const CalibrationProfile& a, const CalibrationProfile& b) {
    int av[3] = {0, 0, 0}, bv[3] = {0, 0, 0};
    sscanf3(a.version, av); sscanf3(b.version, bv);
    for (int i = 0; i < 3; i++) { if (av[i] != bv[i]) return av[i] > bv[i]; }
    return a.revision > b.revision;
  }
  static void sscanf3(const char* s, int* out) {
    int k = 0; out[0] = out[1] = out[2] = 0;
    while (*s && k < 3) { if (*s == '.') k++; else if (*s >= '0' && *s <= '9') out[k] = out[k] * 10 + (*s - '0'); s++; }
  }
  CalibrationProfile items_[CAPACITY];
  int n_ = 0, active_ = -1;
};

}  // namespace lumenest
