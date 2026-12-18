#!/usr/bin/env bash
# Proves the conformance runner is not vacuous: each deliberate bug in a COPY of the C++ core must be detected.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$HERE/firmware/tests/conformance_runner.cpp"; UT="$HERE/firmware/tests/test_core.cpp"; VEC="$HERE/conformance/vectors"
detected=0; missed=0
mut() {   # name file sed-expression
  local name="$1" file="$2" expr="$3" d; d=$(mktemp -d)
  cp -r "$HERE/firmware/lumenest_core" "$d/core"
  sed -i "$expr" "$d/core/src/$file"
  if cmp -s "$HERE/firmware/lumenest_core/src/$file" "$d/core/src/$file"; then echo "  [INVALID MUTATION - no change] $name"; missed=$((missed+1)); return; fi
  g++ -std=c++17 -I"$d/core/src" -I"$HERE/firmware/tests" "$RUN" -o "$d/r" 2>/dev/null || { echo "  [build error] $name"; missed=$((missed+1)); return; }
  g++ -std=c++17 -I"$d/core/src" -I"$HERE/firmware/tests" "$UT" -o "$d/u" 2>/dev/null || { echo "  [build error] $name"; missed=$((missed+1)); return; }
  if "$d/r" "$VEC" >/dev/null 2>&1 && "$d/u" >/dev/null 2>&1; then echo "  MISSED   : $name"; missed=$((missed+1)); else echo "  detected : $name"; detected=$((detected+1)); fi
  rm -rf "$d"
}
mut "saturation default 0.98->0.90"        lumenest_validation.h 's/real_t sat_fraction = 0.98;/real_t sat_fraction = 0.90;/'
mut "min clear ratio default 0.5->0.3"     lumenest_validation.h 's/real_t min_clear_ratio = 0.5;/real_t min_clear_ratio = 0.3;/'
mut "ambient fraction default 0.2->0.3"    lumenest_validation.h 's/real_t ambient_fraction_max = 0.2;/real_t ambient_fraction_max = 0.3;/'
mut "ATIME step 2.78->2.8"                 lumenest_validation.h 's/ATIME_STEP_MS = 2.78;/ATIME_STEP_MS = 2.8;/'
mut "tilt limit default 10->12"            lumenest_tilt.h       's/real_t max_tilt_deg = 10.0;/real_t max_tilt_deg = 12.0;/'
mut "tilt hysteresis exit < -> <="         lumenest_tilt.h       's/if (tilt < cfg.max_tilt_deg - cfg.hysteresis_deg)/if (tilt <= cfg.max_tilt_deg - cfg.hysteresis_deg)/'
mut "pitch sign flipped"                   lumenest_tilt.h       's/atan2(-ax,/atan2(ax,/'
mut "alert: swap SATURATED/INVALID priority" lumenest_alerts.h   's/else if (sat_.active) next = ALERT_SATURATED;/else if (false) next = ALERT_SATURATED;/'
mut "alert: low duration 60 s -> 50 s"     lumenest_alerts.h     's/low_duration_ms = 60000;/low_duration_ms = 50000;/'
mut "alert: hysteresis 5% -> 0%"           lumenest_alerts.h     's/low_hyst_frac = 0.05;/low_hyst_frac = 0.0;/'
mut "alert: recover 2000 -> 1000 ms"       lumenest_alerts.h     's/recover_ms = 2000;/recover_ms = 1000;/'
mut "alert: ack does not re-arm on change" lumenest_alerts.h     's/state = next; acknowledged = false; }/state = next; }/'
mut "dose: gap rule <= to <"               lumenest_dose.h       's/if (dt <= cfg.max_gap_ms)/if (dt < cfg.max_gap_ms)/'
mut "dose: integrate even if invalid"      lumenest_dose.h       's/if (prev_valid_ \&\& valid)/if (prev_valid_ || valid)/'
mut "dose: trapezoid -> rectangle"         lumenest_dose.h       's/0.5 \* (prev_v_ + value)/prev_v_/'
mut "dose: default max gap 5000->6000"     lumenest_dose.h       's/max_gap_ms = 5000;/max_gap_ms = 6000;/'
mut "comp: ignore validated flag (temp)"   lumenest_compensation.h 's/else if (!p.temp_validated) r.temp_status = COMP_NOT_VALIDATED;//'
mut "comp: tilt divide -> multiply"        lumenest_compensation.h 's/r.tilt_factor = f; r.tilt_status = COMP_APPLIED; r.value = r.value \/ f;/r.tilt_factor = f; r.tilt_status = COMP_APPLIED; r.value = r.value * f;/'
mut "calib: 15% physical limit -> 25%"     lumenest_calibration.h 's/PHYSICAL_CLAIM_MAX_ERROR_PCT = 15.0;/PHYSICAL_CLAIM_MAX_ERROR_PCT = 25.0;/'
mut "calib: physical allowed w/o REAL data" lumenest_calibration.h 's/return data_source == 1 \&\& ref_calibrated/return ref_calibrated/'
mut "display: LOW TIMER text"              lumenest_display.h    's/LOW TIMER %u/LOW TMR %u/'
mut "display: buzzer LOW 200->300 ms"      lumenest_display.h    's/out\[0\] = {200, 1800}/out[0] = {300, 1700}/'
mut "monitor: disconnect after n+1"        lumenest_channel_monitor.h 's/failures >= cfg.fault_after_failures/failures > cfg.fault_after_failures/'
mut "engine: IMU fault not a sensor fault" lumenest_engine.h     's/ai.sensor_fault = vr.validity == V_SENSOR_FAULT || (cfg.imu_required \&\& tr.state == TILT_FAULT);/ai.sensor_fault = vr.validity == V_SENSOR_FAULT;/'
mut "engine: dose uses non-gated sample"   lumenest_engine.h     's/dose_.add_sample(now, value, sample_ok, unit);/dose_.add_sample(now, value, vr.valid(), unit);/'
echo "detected=$detected missed=$missed"
[ "$missed" -eq 0 ]
