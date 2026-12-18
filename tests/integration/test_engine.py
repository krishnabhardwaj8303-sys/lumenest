"""Integration tests: the whole A1-A8 chain with mock sensors (no hardware).
All data here is SIMULATED test input. Nothing is a measurement."""
import pytest
from lumenest.types import *
from lumenest.calibration import (ProfileStore, default_relative_profile, finalize, CalibrationProfile,
                                  TemperatureModel, TiltModel, build_profile, CalibrationError)
from lumenest.compensation import CompensationSwitches
from lumenest.engine import LumenestEngine, EngineConfig, SourceMixError
from lumenest.alerts import AlertConfig
from lumenest.sensors import *
from lumenest.display import OledSimulator, BuzzerController


def make_engine(thr=2.0, **kw):
    store = ProfileStore(); store.add(default_relative_profile())
    cfg = EngineConfig(alert=AlertConfig(low_threshold=thr, low_duration_ms=60000, recover_ms=2000, init_ms=3000))
    return LumenestEngine(store, cfg, **kw)


def light(t, blue=500, **kw):
    d = dict(t_ms=t, clear=1000, red=300, green=400, blue=blue, gain_x=1, atime=219)
    d.update(kw); return LightReading(**d)


def imu(t, **kw): return ImuReading(t_ms=t, **kw)
def temp(t, c=25.0, **kw): return TempReading(t_ms=t, temp_c=c, **kw)


def run(e, seconds, **kw):
    out = None
    for s in range(seconds):
        t = s * 1000
        out = e.process(t, light(t, **kw.get("l", {})), imu(t, **kw.get("i", {})), temp(t, **kw.get("t", {})))
    return out


def test_01_runs_without_hardware_and_normal_operation():
    e = make_engine(); e.start_session(0)
    o = run(e, 10)
    assert o.alert_state == AlertState.NORMAL and o.value_valid and o.validity == Validity.VALID
    assert o.source == DataSource.SIMULATED and o.unit == Unit.RELATIVE
    assert o.relative_response == pytest.approx(500 / (37 * 2.78))
    assert o.dose == pytest.approx(o.relative_response * 9.0)         # 9 s between 10 samples


def test_saturation_detected_and_excluded_from_dose():
    e = make_engine(); e.start_session(0)
    run(e, 5)
    o = e.process(5000, light(5000, clear=40000, blue=39000), imu(5000), temp(5000))
    assert o.validity == Validity.SATURATED and o.alert_state == AlertState.SATURATED and not o.value_valid
    assert o.pattern == BuzzerPattern.INVALID_POSITION


def test_ambient_contamination_flagged_and_dose_paused():
    e = make_engine(); e.start_session(0)
    run(e, 5)
    o = e.process(5000, light(5000, ambient_clear=500), imu(5000), temp(5000))
    assert o.validity == Validity.AMBIENT_CONTAMINATED and o.alert_state == AlertState.INVALID
    o2 = e.process(6000, light(6000, ambient_clear=500), imu(6000), temp(6000))
    assert o2.dose == pytest.approx(o.dose) and o2.dose_paused_s > 0


def test_tilt_beyond_limit_causes_reposition_and_dose_pause():
    e = make_engine(); e.start_session(0)
    o = run(e, 5)
    d0 = o.dose
    import math
    t = math.radians(30)
    for s in range(5, 10):
        o = e.process(s * 1000, light(s * 1000), imu(s * 1000, ay=math.sin(t), az=math.cos(t)), temp(s * 1000))
    assert o.alert_state == AlertState.REPOSITION and o.tilt_state == TiltState.OUT_OF_RANGE
    assert o.dose == pytest.approx(d0)                         # paused: nothing added after tilt began
    assert o.pattern == BuzzerPattern.INVALID_POSITION


def test_sustained_low_alert_after_60_s_and_dose_keeps_integrating_valid_low_samples():
    e = make_engine(thr=2.0); e.start_session(0)
    o = run(e, 70, l=dict(blue=50))                             # rel = 0.486 < 2.0
    assert o.alert_state == AlertState.LOW_IRRADIANCE and o.alarm_active and o.pattern == BuzzerPattern.LOW
    assert o.dose > 0 and o.value_valid


def test_low_not_declared_when_nothing_below_threshold():
    e = make_engine(thr=2.0); e.start_session(0)
    assert run(e, 120).alert_state == AlertState.NORMAL


def test_sensor_disconnection_via_hub_gives_sensor_fault_then_recovers():
    store = ProfileStore(); store.add(default_relative_profile())
    e = LumenestEngine(store, EngineConfig(alert=AlertConfig(low_threshold=1.0, recover_ms=2000, init_ms=1000)))
    L = MockLightSensor(lambda t: dict(clear=1000, red=300, green=400, blue=500), fail_from_ms=10000, fail_until_ms=20000)
    hub = SensorHub(L, MockImuSensor(None), MockTempSensor(None),
                    MonitorConfig(1000, 3), MonitorConfig(1000, 3), MonitorConfig(1000, 3))
    e.start_session(0); seen = {}
    for s in range(0, 30):
        t = s * 1000
        h = hub.poll(t)
        lr = h.light
        lr = LightReading(t_ms=t, status=h.light_status, clear=lr.clear, red=lr.red, green=lr.green, blue=lr.blue,
                          gain_x=lr.gain_x, atime=lr.atime, source=lr.source)
        seen[s] = e.process(t, lr, h.imu, h.temp).alert_state
    assert seen[9] == AlertState.NORMAL
    assert seen[13] == AlertState.SENSOR_FAULT                  # after 3 failed polls (t=10,11,12 s)
    assert seen[21] == AlertState.SENSOR_FAULT                  # recovery debounce
    assert seen[25] == AlertState.NORMAL


def test_imu_fault_is_sensor_fault_when_required_and_ignored_when_not():
    e = make_engine(); e.start_session(0)
    o = run(e, 5, i=dict(status=SensorStatus.NOT_RESPONDING))
    assert o.alert_state == AlertState.SENSOR_FAULT and not o.value_valid
    store = ProfileStore(); store.add(default_relative_profile())
    e2 = LumenestEngine(store, EngineConfig(imu_required=False, alert=AlertConfig(low_threshold=1.0)))
    e2.start_session(0)
    o = run(e2, 10, i=dict(status=SensorStatus.NOT_RESPONDING))
    assert o.alert_state == AlertState.NORMAL and o.value_valid


def test_missing_temperature_sensor_omits_compensation_automatically():
    store = ProfileStore()
    store.add(finalize(CalibrationProfile("comp", "lamp", temperature=TemperatureModel(0.01, 25.0, True),
                                          tilt=TiltModel(0.01, 0.0, True))))
    e = LumenestEngine(store, EngineConfig(), CompensationSwitches(tilt_enabled=True, temp_enabled=True))
    o = e.process(0, light(0), imu(0), None)
    assert o.temp_comp == CompStatus.UNAVAILABLE and o.tilt_comp == CompStatus.APPLIED
    assert o.value == pytest.approx(o.relative_response)         # tilt 0 deg -> factor 1


def test_compensation_switch_toggle_changes_value_at_runtime():
    store = ProfileStore()
    store.add(finalize(CalibrationProfile("comp", "lamp", temperature=TemperatureModel(0.01, 25.0, True))))
    e = LumenestEngine(store, EngineConfig())
    a = e.process(0, light(0), imu(0), temp(0, 35.0))
    e.switches.temp_enabled = True
    b = e.process(1000, light(1000), imu(1000), temp(1000, 35.0))
    assert a.temp_comp == CompStatus.OFF and b.temp_comp == CompStatus.APPLIED
    assert b.value == pytest.approx(a.value / 1.10)


def test_calibration_profile_switching_and_unit_safety():
    store = ProfileStore(); store.add(default_relative_profile())
    rel = [1.0 + i for i in range(10)]; ref = [2 * x + 1 for x in rel]
    real, _ = build_profile("TEST_ONLY_phys", "bench", "1.0.0", 1, rel, ref, source=DataSource.REAL,
                            reference_meta=dict(instrument="REF", model="m", serial="s", calibration_date="d"))
    store.add(real)
    e = LumenestEngine(store, EngineConfig(alert=AlertConfig(low_threshold=1.0)))
    e.start_session(0)
    o1 = e.process(0, light(0), imu(0), temp(0)); assert o1.unit == Unit.RELATIVE
    with pytest.raises(CalibrationError):                       # unit change needs a new threshold
        e.select_profile("TEST_ONLY_phys")
    assert e.store.active().profile_id == "uncalibrated_relative"
    e.select_profile("TEST_ONLY_phys", low_threshold=5.0)
    assert e.dose.state == SessionState.IDLE and e.cfg.alert.low_threshold == 5.0
    e.start_session(1000)
    o2 = e.process(1000, light(1000), imu(1000), temp(1000))
    assert o2.unit == Unit.PHYSICAL and o2.value == pytest.approx(2 * o2.relative_response + 1)
    assert o2.profile_id == "TEST_ONLY_phys"


def test_profile_for_other_sensor_config_is_rejected():
    store = ProfileStore()
    store.add(finalize(CalibrationProfile("g4", "lamp", sensor_gain_x=4)))
    with pytest.raises(CalibrationError): LumenestEngine(store, EngineConfig())


def test_simulated_and_real_data_cannot_be_mixed():
    e = make_engine()
    e.process(0, light(0), imu(0), temp(0))
    with pytest.raises(SourceMixError):
        e.process(1000, light(1000, source=DataSource.REAL), imu(1000), temp(1000))
    e2 = make_engine()
    with pytest.raises(SourceMixError):
        e2.process(0, light(0), imu(0, source=DataSource.REAL), temp(0))


def test_oled_and_buzzer_follow_engine_output():
    e = make_engine(); e.start_session(0)
    oled, buz = OledSimulator(), MockBuzzer(); bc = BuzzerController(buz)
    o = run(e, 5, i=dict(ax=0.0, ay=0.5, az=0.866))             # 30 deg tilt
    oled.show(e.display_lines(o)); bc.update(o.t_ms, o.pattern, o.alarm_active)
    assert oled.lines[0] == "LUMENEST REPOSITION" and oled.lines[5] == "REPOSITION HEAD"
    assert oled.lines[7].startswith("SIMULATED") and buz.on is True
    e.acknowledge(5000)
    o = e.process(5000, light(5000), imu(5000, ay=0.5, az=0.866), temp(5000))
    bc.update(5000, o.pattern, o.alarm_active); assert buz.on is False


def test_alert_priority_through_the_whole_chain():
    e = make_engine(); e.start_session(0); run(e, 5)
    # saturated + tilted + imu ok: SATURATED beats REPOSITION
    o = e.process(5000, light(5000, clear=50000, blue=50000), imu(5000, ay=0.5, az=0.866), temp(5000))
    assert o.alert_state == AlertState.SATURATED
    # light sensor fault beats saturation
    o = e.process(6000, light(6000, status=SensorStatus.BUS_ERROR), imu(6000, ay=0.5, az=0.866), temp(6000))
    assert o.alert_state == AlertState.SENSOR_FAULT


def test_long_sampling_gap_not_integrated_end_to_end():
    e = make_engine(); e.start_session(0)
    e.process(0, light(0), imu(0), temp(0)); e.process(1000, light(1000), imu(1000), temp(1000))
    o = e.process(21000, light(21000), imu(21000), temp(21000))          # 20 s hole
    assert o.dose_gap_s == pytest.approx(20.0) and o.dose == pytest.approx(o.relative_response * 1.0)


def test_session_control_via_engine():
    e = make_engine()
    o = e.process(0, light(0), imu(0), temp(0)); assert o.session == SessionState.IDLE and o.dose == 0
    e.start_session(1000); o = run(e, 3); assert o.session == SessionState.RUNNING
    e.stop_session(); assert e.process(9000, light(9000), imu(9000), temp(9000)).session == SessionState.STOPPED
    e.reset_session(); assert e.process(10000, light(10000), imu(10000), temp(10000)).dose == 0
