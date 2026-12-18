// Processing engine tying A1-A8 together. Twin of core_python/lumenest/engine.py
#pragma once
#include "lumenest_types.h"
#include "lumenest_validation.h"
#include "lumenest_tilt.h"
#include "lumenest_calibration.h"
#include "lumenest_compensation.h"
#include "lumenest_dose.h"
#include "lumenest_alerts.h"
#include "lumenest_display.h"

namespace lumenest {

struct EngineConfig {
  ValidationConfig validation;
  TiltConfig tilt;
  AlertConfig alert;
  DoseConfig dose;
  bool imu_required = true;
};

struct EngineOutput {
  uint32_t t_ms; uint8_t source;
  uint8_t validity, reasons, tilt_state;
  real_t tilt_deg, pitch_deg, roll_deg;
  bool temp_valid; real_t temp_c;
  real_t relative_response, value; bool value_valid; uint8_t unit;
  uint8_t tilt_comp, temp_comp;
  double dose; uint8_t dose_unit; double dose_valid_s, dose_paused_s, dose_gap_s; uint8_t session;
  uint8_t alert_state; bool alarm_active; uint8_t pattern; bool acknowledged; uint32_t low_elapsed_ms;
};

enum EngineStatus : int8_t { ENGINE_OK = 0, ENGINE_SOURCE_MIX = -1, ENGINE_PROFILE_MISMATCH = -2 };

class Engine {
 public:
  Engine() : tilt_(cfg.tilt), dose_(cfg.dose), alerts_(cfg.alert) {}
  EngineConfig cfg;
  CompensationSwitches switches;
  CalibrationProfile profile;

  // Call after filling cfg and profile. Re-applies configuration to the sub-modules.
  int8_t begin() {
    if (profile.gain != cfg.validation.gain_x || profile.atime != cfg.validation.atime) return ENGINE_PROFILE_MISMATCH;
    cfg.validation.bg_enabled = profile.bg_enabled;
    cfg.validation.bg_min = profile.bg_min; cfg.validation.bg_max = profile.bg_max;
    tilt_.cfg = cfg.tilt; dose_.cfg = cfg.dose; alerts_.cfg = cfg.alert;
    source_set_ = false;
    return ENGINE_OK;
  }
  void start_session(uint32_t now) { dose_.start(now); }
  void stop_session() { dose_.stop(); }
  void reset_session() { dose_.reset(); }
  bool acknowledge(uint32_t now) { return alerts_.acknowledge(now); }
  const DoseIntegrator& dose() const { return dose_; }
  const AlertMachine& alerts() const { return alerts_; }

  int8_t process(uint32_t now, const LightReading& light, const ImuReading& imu, const TempReading& temp, EngineOutput& o) {
    if (!source_set_) { source_ = light.source; source_set_ = true; }
    if (light.source != source_ || imu.source != source_ || temp.source != source_) return ENGINE_SOURCE_MIX;

    ValidationResult vr = validate_light_sample(light, cfg.validation);
    TiltResult tr = tilt_.update(imu.status, imu.ax, imu.ay, imu.az);
    const bool t_ok = validate_temperature(temp.status, temp.temp_c);
    const real_t t_c = t_ok ? temp.temp_c : 0.0;
    const bool tilt_gate = tr.state == TILT_OK || (tr.state == TILT_FAULT && !cfg.imu_required);
    const bool sample_ok = vr.valid() && tilt_gate;

    real_t rel = 0.0, value = 0.0; uint8_t unit = profile.unit();
    uint8_t comp_t = COMP_OFF, comp_p = COMP_OFF;
    if (vr.valid()) {
      rel = relative_response(channel_counts(light, profile.channel), light.gain_x, light.atime);
      CompensationResult cr = apply_compensation(rel, profile, switches, tr.state, tr.tilt_deg, t_ok, t_c);
      comp_t = cr.tilt_status; comp_p = cr.temp_status;
      value = apply_calibration(profile, cr.value, unit);
    }
    dose_.add_sample(now, value, sample_ok, unit);

    AlertInput ai;
    ai.now_ms = now;
    ai.sensor_fault = vr.validity == V_SENSOR_FAULT || (cfg.imu_required && tr.state == TILT_FAULT);
    ai.saturated = vr.validity == V_SATURATED;
    ai.invalid = vr.validity == V_IMPLAUSIBLE || vr.validity == V_AMBIENT || tr.state == TILT_UNRELIABLE;
    ai.reposition = tr.state == TILT_OUT_OF_RANGE;
    ai.value_valid = sample_ok; ai.value = value;
    AlertOutput ao = alerts_.update(ai);

    o.t_ms = now; o.source = light.source; o.validity = vr.validity; o.reasons = vr.reasons;
    o.tilt_state = tr.state; o.tilt_deg = tr.tilt_deg; o.pitch_deg = tr.pitch_deg; o.roll_deg = tr.roll_deg;
    o.temp_valid = t_ok; o.temp_c = t_c; o.relative_response = rel; o.value = value; o.value_valid = sample_ok;
    o.unit = unit; o.tilt_comp = comp_t; o.temp_comp = comp_p;
    o.dose = dose_.dose; o.dose_unit = dose_.unit ? dose_.unit : unit;
    o.dose_valid_s = dose_.valid_s; o.dose_paused_s = dose_.paused_invalid_s; o.dose_gap_s = dose_.gap_s;
    o.session = dose_.state;
    o.alert_state = ao.state; o.alarm_active = ao.alarm_active; o.pattern = ao.pattern;
    o.acknowledged = ao.acknowledged; o.low_elapsed_ms = ao.low_elapsed_ms;
    return ENGINE_OK;
  }

  void display_lines(const EngineOutput& o, DisplayLines L) const {
    DisplayModel m;
    m.alert_state = o.alert_state; m.value_valid = o.value_valid; m.value = o.value; m.unit = o.unit;
    m.dose = o.dose; m.dose_unit = o.dose_unit; m.tilt_state = o.tilt_state; m.tilt_deg = o.tilt_deg;
    m.light_validity = o.validity; m.temp_valid = o.temp_valid; m.temp_c = o.temp_c;
    m.low_elapsed_ms = o.low_elapsed_ms; m.low_duration_ms = cfg.alert.low_duration_ms;
    m.alarm_active = o.alarm_active; m.acknowledged = o.acknowledged; m.session = o.session; m.source = o.source;
    m.set_profile_id(profile.id);
    format_display(m, L);
  }

 private:
  TiltValidator tilt_; DoseIntegrator dose_; AlertMachine alerts_;
  uint8_t source_ = 0; bool source_set_ = false;
};

}  // namespace lumenest
