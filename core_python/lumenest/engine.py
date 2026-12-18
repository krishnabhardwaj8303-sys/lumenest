"""Processing engine: connects A1-A8 into one tick-based pipeline.

    readings -> validation (A2) -> tilt (A3) -> relative response -> compensation (A5)
             -> calibration (A4) -> dose (A6) -> alerts (A7) -> display/buzzer (A8)

The engine is hardware independent: feed it readings from mock sensors (PC) or real
drivers (ESP32). Its C++ twin is firmware/lumenest_core/src/lumenest_engine.h.
"""
from dataclasses import dataclass, field
from typing import Optional
from .types import (LightReading, ImuReading, TempReading, SensorStatus, Validity, TiltState, Unit,
                    SessionState, DataSource, CompStatus)
from .validation import ValidationConfig, validate_light_sample, validate_temperature
from .tilt import TiltConfig, TiltValidator
from .calibration import (ProfileStore, CalibrationProfile, relative_response, channel_counts,
                          apply_calibration, CalibrationError)
from .compensation import CompensationSwitches, apply_compensation
from .dose import DoseConfig, DoseIntegrator
from .alerts import AlertConfig, AlertMachine, AlertInput
from .display import DisplayModel, format_display


class SourceMixError(ValueError):
    """Raised when REAL and SIMULATED readings would be combined."""


@dataclass
class EngineConfig:
    validation: ValidationConfig = field(default_factory=ValidationConfig)
    tilt: TiltConfig = field(default_factory=TiltConfig)
    alert: AlertConfig = field(default_factory=AlertConfig)
    dose: DoseConfig = field(default_factory=DoseConfig)
    imu_required: bool = True           # IMU fault -> SENSOR_FAULT (placement cannot be checked)


@dataclass
class EngineOutput:
    t_ms: int
    source: int
    validity: int
    reasons: int
    tilt_state: int
    tilt_deg: float
    pitch_deg: float
    roll_deg: float
    temp_valid: bool
    temp_c: float
    relative_response: float
    value: float
    value_valid: bool
    unit: int
    tilt_comp: int
    temp_comp: int
    dose: float
    dose_unit: int
    dose_valid_s: float
    dose_paused_s: float
    dose_gap_s: float
    session: int
    alert_state: int
    alarm_active: bool
    pattern: int
    acknowledged: bool
    low_elapsed_ms: int
    profile_id: str
    profile_version: str


class LumenestEngine:
    def __init__(self, store: ProfileStore, cfg: Optional[EngineConfig] = None,
                 switches: Optional[CompensationSwitches] = None):
        self.cfg = cfg or EngineConfig()
        self.store = store
        self.switches = switches or CompensationSwitches()
        self.tilt = TiltValidator(self.cfg.tilt)
        self.dose = DoseIntegrator(self.cfg.dose)
        self.alerts = AlertMachine(self.cfg.alert)
        self._source = None
        self._unit = None
        self._apply_profile(store.active())

    # --------------------------------------------------------------- profile
    def _apply_profile(self, p: CalibrationProfile) -> None:
        v = self.cfg.validation
        if (p.sensor_gain_x, p.sensor_atime) != (v.gain_x, v.atime):
            raise CalibrationError("profile %s expects gain %d / ATIME %d but the sensor is configured "
                                   "for gain %d / ATIME %d" % (p.profile_id, p.sensor_gain_x, p.sensor_atime,
                                                               v.gain_x, v.atime))
        v.bg_enabled, v.bg_min, v.bg_max = p.bg_window.enabled, p.bg_window.min, p.bg_window.max
        self._unit = p.unit

    def select_profile(self, profile_id: str, version: Optional[str] = None,
                       low_threshold: Optional[float] = None) -> None:
        """Switch calibration profile at run time. If the unit changes (relative <-> physical)
        the low threshold must be re-stated and the dose session is reset (units cannot mix)."""
        old_unit = self._unit
        prev = (self.store._active_id, self.store._active_version)
        self.store.set_active(profile_id, version)
        try:
            p = self.store.active()
            self._apply_profile(p)
        except CalibrationError:
            self.store._active_id, self.store._active_version = prev
            raise
        if p.unit != old_unit:
            if low_threshold is None:
                self.store._active_id, self.store._active_version = prev
                self._apply_profile(self.store.active())
                raise CalibrationError("unit changes with this profile: provide low_threshold in the new unit")
            self.dose.reset()
        if low_threshold is not None:
            self.cfg.alert.low_threshold = low_threshold

    # ---------------------------------------------------------------- control
    def start_session(self, now_ms: int): self.dose.start(now_ms)
    def stop_session(self): self.dose.stop()
    def reset_session(self): self.dose.reset()
    def acknowledge(self, now_ms: int) -> bool: return self.alerts.acknowledge(now_ms)

    # ------------------------------------------------------------------ tick
    def _check_source(self, *readings):
        for r in readings:
            if r is None:
                continue
            if self._source is None:
                self._source = int(r.source)
            elif int(r.source) != self._source:
                raise SourceMixError("engine is processing %s data but received %s data" % (
                    DataSource(self._source).name, DataSource(int(r.source)).name))

    def process(self, now_ms: int, light: LightReading, imu: Optional[ImuReading] = None,
                temp: Optional[TempReading] = None) -> EngineOutput:
        self._check_source(light, imu, temp)
        prof = self.store.active()
        vres = validate_light_sample(light, self.cfg.validation)

        if imu is None:
            imu = ImuReading(t_ms=now_ms, status=SensorStatus.TIMEOUT, source=light.source)
        tr = self.tilt.update(imu.status, imu.ax, imu.ay, imu.az)
        t_ok = temp is not None and validate_temperature(temp.status, temp.temp_c)
        t_c = temp.temp_c if t_ok else 0.0

        tilt_gate = tr.state == TiltState.OK or (tr.state == TiltState.FAULT and not self.cfg.imu_required)
        sample_ok = vres.valid and tilt_gate

        rel = value = 0.0
        unit = prof.unit
        comp_t = comp_p = CompStatus.OFF
        if vres.valid:
            rel = relative_response(channel_counts(light, prof.channel), light.gain_x, light.atime)
            comp = apply_compensation(rel, prof, self.switches, tr.state, tr.tilt_deg, t_ok, t_c)
            comp_t, comp_p = comp.tilt_status, comp.temp_status
            value, unit = apply_calibration(prof, comp.value)

        self.dose.add_sample(now_ms, value, sample_ok, unit)

        a = self.alerts.update(AlertInput(
            now_ms=now_ms,
            sensor_fault=(vres.validity == Validity.SENSOR_FAULT) or
                         (self.cfg.imu_required and tr.state == TiltState.FAULT),
            saturated=vres.validity == Validity.SATURATED,
            invalid=vres.validity in (Validity.IMPLAUSIBLE, Validity.AMBIENT_CONTAMINATED) or
                    tr.state == TiltState.UNRELIABLE,
            reposition=tr.state == TiltState.OUT_OF_RANGE,
            value_valid=sample_ok, value=value))

        d = self.dose
        return EngineOutput(
            t_ms=now_ms, source=int(light.source), validity=vres.validity, reasons=vres.reasons,
            tilt_state=tr.state, tilt_deg=tr.tilt_deg, pitch_deg=tr.pitch_deg, roll_deg=tr.roll_deg,
            temp_valid=t_ok, temp_c=t_c, relative_response=rel, value=value, value_valid=sample_ok,
            unit=int(unit), tilt_comp=int(comp_t), temp_comp=int(comp_p), dose=d.dose,
            dose_unit=d.unit if d.unit else int(unit), dose_valid_s=d.valid_s,
            dose_paused_s=d.paused_invalid_s, dose_gap_s=d.gap_s, session=int(d.state),
            alert_state=int(a.state), alarm_active=a.alarm_active, pattern=int(a.pattern),
            acknowledged=a.acknowledged, low_elapsed_ms=a.low_elapsed_ms,
            profile_id=prof.profile_id, profile_version=prof.profile_version)

    def display_model(self, o: EngineOutput) -> DisplayModel:
        return DisplayModel(
            alert_state=o.alert_state, value_valid=o.value_valid, value=o.value, unit=o.unit,
            dose=o.dose, dose_unit=o.dose_unit, tilt_state=o.tilt_state, tilt_deg=o.tilt_deg,
            light_validity=o.validity, temp_valid=o.temp_valid, temp_c=o.temp_c,
            low_elapsed_ms=o.low_elapsed_ms, low_duration_ms=self.cfg.alert.low_duration_ms,
            alarm_active=o.alarm_active, acknowledged=o.acknowledged, session=o.session,
            source=o.source, profile_id=o.profile_id)

    def display_lines(self, o: EngineOutput) -> list:
        return format_display(self.display_model(o))
