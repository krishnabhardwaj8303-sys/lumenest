"""A3 - tilt module tests with hand-computed geometry."""
import math
import pytest
from lumenest.types import TiltState, SensorStatus
from lumenest.tilt import TiltValidator, TiltConfig, compute_orientation


def g_for(tilt_deg, about="x"):
    t = math.radians(tilt_deg)
    return (0.0, math.sin(t), math.cos(t)) if about == "x" else (math.sin(t), 0.0, math.cos(t))


def test_flat_head_has_zero_tilt():
    tilt, pitch, roll, mag = compute_orientation(0, 0, 1.0)
    assert tilt == pytest.approx(0.0, abs=1e-9) and mag == pytest.approx(1.0)
    assert pitch == pytest.approx(0.0, abs=1e-9) and roll == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("deg", [5, 10, 30, 45, 60, 89])
def test_known_angles_recovered(deg):
    tilt, _, _, mag = compute_orientation(*g_for(deg))
    assert tilt == pytest.approx(deg, abs=1e-9) and mag == pytest.approx(1.0)


def test_roll_and_pitch_signs():
    _, pitch, roll, _ = compute_orientation(*g_for(20, "x"))
    assert roll == pytest.approx(20.0) and pitch == pytest.approx(0.0, abs=1e-9)
    _, pitch, roll, _ = compute_orientation(*g_for(20, "y"))
    assert pitch == pytest.approx(-20.0) and roll == pytest.approx(0.0, abs=1e-9)


def test_inverted_mount_uses_up_sign():
    assert compute_orientation(0, 0, -1.0, up_sign=-1)[0] == pytest.approx(0.0, abs=1e-9)
    assert compute_orientation(0, 0, -1.0, up_sign=1)[0] == pytest.approx(180.0)


def test_zero_vector_is_safe():
    assert compute_orientation(0, 0, 0)[0:3] == (0.0, 0.0, 0.0)


def test_validator_ok_inside_limit_and_out_beyond():
    v = TiltValidator(TiltConfig(max_tilt_deg=10, hysteresis_deg=2))
    assert v.update(SensorStatus.OK, *g_for(5)).state == TiltState.OK
    assert v.update(SensorStatus.OK, *g_for(10.0)).state == TiltState.OK          # == limit is allowed
    assert v.update(SensorStatus.OK, *g_for(10.5)).state == TiltState.OUT_OF_RANGE


def test_hysteresis_prevents_flicker_at_the_limit():
    v = TiltValidator(TiltConfig(max_tilt_deg=10, hysteresis_deg=2))
    v.update(SensorStatus.OK, *g_for(12))
    states = [v.update(SensorStatus.OK, *g_for(a)).state for a in (9.9, 10.1, 9.5, 8.5, 8.01, 7.9)]
    # stays OUT until tilt < 8.0 (8.01 chosen to avoid float noise at exactly 8.0)
    assert states == [TiltState.OUT_OF_RANGE] * 5 + [TiltState.OK]


def test_hysteresis_only_once_cleared_it_needs_limit_again():
    v = TiltValidator(TiltConfig(max_tilt_deg=10, hysteresis_deg=2))
    v.update(SensorStatus.OK, *g_for(12)); v.update(SensorStatus.OK, *g_for(5))
    assert v.update(SensorStatus.OK, *g_for(9.9)).state == TiltState.OK


def test_motion_makes_estimate_unreliable_and_keeps_latch():
    v = TiltValidator(TiltConfig(max_tilt_deg=10, hysteresis_deg=2))
    v.update(SensorStatus.OK, *g_for(20))
    r = v.update(SensorStatus.OK, 0.0, 0.0, 1.5)           # bumped: 1.5 g
    assert r.state == TiltState.UNRELIABLE
    assert v.update(SensorStatus.OK, *g_for(20)).state == TiltState.OUT_OF_RANGE


@pytest.mark.parametrize("mag", [0.849, 1.151, 0.0])
def test_magnitude_boundaries_unreliable(mag):
    v = TiltValidator()
    assert v.update(SensorStatus.OK, 0, 0, mag).state == TiltState.UNRELIABLE


@pytest.mark.parametrize("mag", [0.85, 1.15])
def test_magnitude_boundary_values_accepted(mag):
    assert TiltValidator().update(SensorStatus.OK, 0, 0, mag).state == TiltState.OK


def test_imu_fault_and_nan():
    v = TiltValidator()
    assert v.update(SensorStatus.NOT_RESPONDING, 0, 0, 1).state == TiltState.FAULT
    assert v.update(SensorStatus.OK, float("nan"), 0, 1).state == TiltState.UNRELIABLE


def test_no_numerical_correction_is_exposed_by_this_module():
    import lumenest.tilt as m
    assert not any("correct" in n.lower() for n in dir(m))
