"""Simulator behaviour: every control does what it says. Expected numbers follow the documented simulator model."""
import math, pytest
from lumenest.types import SensorStatus, TiltState
from lumenest.calibration import relative_response
from lumenest.validation import max_count_for, validate_light_sample, ValidationConfig
from lumenest_app.simulator import VirtualRig, SimControlError, SCENARIOS, validate_controls


def rig(**c):
    r = VirtualRig(seed=1); r.c.noise_pct = 0.0
    for k, v in c.items(): setattr(r.c, k, v)
    r.advance(0); return r


def blue(r, now=0): return r.light_reading(now, 1, 219).blue


def test_led_intensity_scales_linearly_and_distance_follows_inverse_square():
    a, b = blue(rig(led_percent=30)), blue(rig(led_percent=60))
    assert b == pytest.approx(2 * a, rel=0.01)
    near, far = blue(rig(distance_cm=20)), blue(rig(distance_cm=40))
    assert near / far == pytest.approx(4.0, rel=0.02)


def test_reference_condition_gives_the_documented_counts():
    r = rig(); L = r.light_reading(0, 1, 219)
    s = 0.6 * (1 + (-0.003) * (24 - 25))                       # led 60 %, 30 cm, room 24 C
    assert L.blue == pytest.approx(14000 * s, abs=10) and L.clear == pytest.approx(20000 * s, abs=10)   # 2-count noise floor


def test_noise_control_changes_spread():
    import statistics
    def spread(pct):
        r = VirtualRig(seed=2); r.c.noise_pct = pct; r.advance(0)
        return statistics.pstdev([r.light_reading(i, 1, 219).blue for i in range(300)])
    assert spread(0.0) < 3.0 and spread(10.0) > 400


def test_noise_is_zero_mean_around_the_ideal_value():
    import statistics
    r = VirtualRig(seed=3); r.c.noise_pct = 5.0; r.advance(0)
    m = statistics.mean([r.light_reading(i, 1, 219).blue for i in range(2000)])
    assert m == pytest.approx(14000 * 0.6 * 1.003, rel=0.01)


def test_removing_nd_window_at_full_power_saturates_and_clips_at_full_scale():
    r = rig(led_percent=100, nd_window=False); L = r.light_reading(0, 1, 219)
    assert L.clear == max_count_for(219)
    assert validate_light_sample(L, ValidationConfig()).validity == 2          # Validity.SATURATED


def test_ambient_light_raises_all_channels_and_is_reported_for_the_validator():
    base = rig().light_reading(0, 1, 219); amb = rig(ambient_counts=10000).light_reading(0, 1, 219)
    assert amb.clear - base.clear == pytest.approx(10000, abs=5) and amb.red - base.red == pytest.approx(3000, abs=5)
    assert amb.ambient_clear == pytest.approx(10000, abs=5)
    assert rig(ambient_counts=10000, report_ambient=False).light_reading(0, 1, 219).ambient_clear == -1.0


def test_tilt_sets_accelerometer_direction_and_reduces_light_by_cos():
    r = rig(tilt_deg=30); I = r.imu_reading(0)
    assert math.degrees(math.atan2(I.ay, I.az)) == pytest.approx(30, abs=1.0)
    assert blue(r) / blue(rig()) == pytest.approx(math.cos(math.radians(30)), rel=0.01)


def test_bump_is_one_shot_and_makes_the_acceleration_magnitude_implausible():
    r = rig(); r.request_bump()
    a = r.imu_reading(0); b = r.imu_reading(1)
    assert math.sqrt(a.ax**2 + a.ay**2 + a.az**2) > 1.4 and math.sqrt(b.ax**2 + b.ay**2 + b.az**2) < 1.05


def test_disconnect_flags_make_each_sensor_unresponsive_independently():
    r = rig(disconnect_light=True)
    assert r.light_reading(0, 1, 219).status == SensorStatus.NOT_RESPONDING and r.imu_reading(0).status == SensorStatus.OK
    r = rig(disconnect_imu=True); assert r.imu_reading(0).status == SensorStatus.NOT_RESPONDING and r.temp_reading(0).status == 0
    r = rig(disconnect_temp=True); assert r.temp_reading(0).status == SensorStatus.NOT_RESPONDING and r.light_reading(0, 1, 219).status == 0


@pytest.mark.parametrize("mode,check", [("negative", lambda L: L.blue < 0), ("nan", lambda L: L.clear != L.clear),
                                        ("inconsistent", lambda L: L.clear < 0.5 * max(L.red, L.green, L.blue)),
                                        ("wrong_config", lambda L: L.gain_x != 1), ("bus_error", lambda L: L.status == SensorStatus.BUS_ERROR)])
def test_invalid_modes_inject_the_documented_defect(mode, check):
    r = rig(invalid_mode=mode, invalid_rate_pct=100.0)
    assert all(check(r.light_reading(i, 1, 219)) for i in range(20))


def test_invalid_rate_is_respected_statistically():
    r = rig(invalid_mode="negative", invalid_rate_pct=30.0)
    n = sum(r.light_reading(i, 1, 219).blue < 0 for i in range(3000))
    assert 0.25 < n / 3000 < 0.35 and sum(rig(invalid_mode="negative").light_reading(i, 1, 219).blue < 0 for i in range(200)) == 0


def test_warmup_drift_lowers_output_and_raises_head_temperature_with_tau_300_s():
    r = rig(warmup_enabled=True); b0, t0 = blue(r), r.head_temp_c()
    for s in range(1, 1501): r.advance(s * 1000)                           # 25 min of sim time
    assert r.thermal == pytest.approx(1.0, abs=0.01)
    assert blue(r, 1500000) < b0 * 0.93 and r.head_temp_c() == pytest.approx(t0 + 6.0, abs=0.1)
    r.restart_warmup(); assert r.thermal == 0.0
    r2 = rig(warmup_enabled=False)
    for s in range(1, 600): r2.advance(s * 1000)
    assert r2.thermal == 0.0 and r2.head_temp_c() == r2.c.room_temp_c


def test_warmup_time_constant():
    r = rig(warmup_enabled=True)
    for s in range(1, 301): r.advance(s * 1000)
    assert r.thermal == pytest.approx(1 - math.exp(-1), abs=0.01)


def test_temperature_reading_follows_room_temperature_control():
    r = rig(room_temp_c=40.0); assert r.temp_reading(0).temp_c == pytest.approx(40.0, abs=0.3)


def test_control_validation_rejects_bad_input():
    for bad in ({"led_percent": 101}, {"led_percent": -1}, {"distance_cm": 4}, {"tilt_deg": 91}, {"noise_pct": float("nan")},
                {"nd_window": "yes"}, {"invalid_mode": "bogus"}, {"nonsense": 1}, {"time_scale": 0}, {"led_percent": True}):
        with pytest.raises(SimControlError): validate_controls(bad)
    assert validate_controls({"led_percent": 5, "nd_window": False}) == {"led_percent": 5.0, "nd_window": False}


def test_every_scenario_is_well_formed_and_runs():
    for name, sc in SCENARIOS.items():
        r = rig(); r.start_scenario(name, 0)
        for t in range(0, 130):
            r.advance(t * 1000)                                           # must never raise (all steps validate)
    with pytest.raises(SimControlError): rig().start_scenario("nope", 0)


def test_scenario_changes_controls_at_the_scripted_times():
    r = rig(); r.start_scenario("tilt_test", 0)
    r.advance(0); assert r.c.tilt_deg == 0
    r.advance(12000); assert 0 < r.c.tilt_deg < 30
    r.advance(21000); assert r.c.tilt_deg == pytest.approx(30)
    r.advance(60000); assert r.c.tilt_deg == pytest.approx(0) and r.scenario is None
