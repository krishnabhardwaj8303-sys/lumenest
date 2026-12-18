"""A6 - dose integration tests. Expected values are calculated by hand."""
import math
import pytest
from lumenest.types import SessionState, DoseResult, Unit
from lumenest.dose import DoseIntegrator, DoseConfig

R, P = Unit.RELATIVE, Unit.PHYSICAL


def run(samples, cfg=None, unit=R):
    d = DoseIntegrator(cfg); d.start(0)
    for t, v, ok in samples:
        d.add_sample(t, v, ok, unit)
    return d


def test_constant_irradiance_dose_is_value_times_time():
    d = run([(i * 1000, 10.0, True) for i in range(11)])           # 10 s at 10
    assert d.dose == pytest.approx(100.0) and d.valid_s == pytest.approx(10.0) and d.total_s == pytest.approx(10.0)


def test_linear_ramp_trapezoid_is_exact():
    # 0 -> 10 over 10 s: area = 0.5*10*10 = 50
    d = run([(i * 1000, float(i), True) for i in range(11)])
    assert d.dose == pytest.approx(50.0)


def test_irregular_sampling_uses_actual_timestamps():
    # (0,2) (500,2) (2500,4): 2*0.5 + 0.5*(2+4)*2.0 = 1 + 6 = 7
    d = run([(0, 2.0, True), (500, 2.0, True), (2500, 4.0, True)])
    assert d.dose == pytest.approx(7.0)


def test_invalid_period_pauses_integration():
    s = [(0, 10, True), (1000, 10, True), (2000, 10, False), (3000, 10, False), (4000, 10, True), (5000, 10, True)]
    d = run(s)
    # integrated: 0-1 s and 4-5 s only = 20 ; 1-4 s booked as paused (3 s)
    assert d.dose == pytest.approx(20.0)
    assert d.paused_invalid_s == pytest.approx(3.0) and d.valid_s == pytest.approx(2.0)
    assert d.total_s == pytest.approx(5.0)


def test_invalid_sample_value_is_ignored_even_if_large():
    d = run([(0, 5, True), (1000, 1e9, False), (2000, 5, True)])
    assert d.dose == 0.0 and d.paused_invalid_s == pytest.approx(2.0)


def test_gap_boundary_exactly_max_gap_is_integrated():
    d = run([(0, 10, True), (5000, 10, True)])                       # == 5 s gap allowed
    assert d.dose == pytest.approx(50.0) and d.gap_s == 0.0


def test_gap_longer_than_max_is_not_integrated():
    d = run([(0, 10, True), (5001, 10, True), (6001, 10, True)])
    assert d.dose == pytest.approx(10.0)                              # only the last 1 s
    assert d.gap_s == pytest.approx(5.001) and d.valid_s == pytest.approx(1.0)


def test_custom_gap_limit():
    d = run([(0, 10, True), (3000, 10, True)], DoseConfig(max_gap_ms=2000))
    assert d.dose == 0.0 and d.gap_s == pytest.approx(3.0)


def test_nan_inf_negative_values_are_invalid_not_integrated():
    for bad in (float("nan"), float("inf"), -1.0):
        d = run([(0, 5, True), (1000, bad, True), (2000, 5, True)])
        assert d.dose == 0.0, bad
        assert d.paused_invalid_s == pytest.approx(2.0)


def test_non_monotonic_and_duplicate_timestamps_rejected():
    d = DoseIntegrator(); d.start(0)
    assert d.add_sample(1000, 5, True, R) == DoseResult.ACCEPTED
    assert d.add_sample(1000, 5, True, R) == DoseResult.REJECTED_NONMONOTONIC
    assert d.add_sample(500, 5, True, R) == DoseResult.REJECTED_NONMONOTONIC
    assert d.add_sample(2000, 5, True, R) == DoseResult.ACCEPTED
    assert d.rejected_nonmonotonic == 2 and d.dose == pytest.approx(5.0)


def test_uint32_timestamp_wraparound():
    t0 = 0xFFFFFC18                       # 1000 ms before wrap
    d = DoseIntegrator(); d.start(t0)
    d.add_sample(t0, 10, True, R)
    d.add_sample((t0 + 1000) & 0xFFFFFFFF, 10, True, R)       # wraps to 0
    d.add_sample((t0 + 2000) & 0xFFFFFFFF, 10, True, R)
    assert d.dose == pytest.approx(20.0) and d.rejected_nonmonotonic == 0


def test_missing_readings_are_not_invented():
    d = run([(0, 10, True), (1000, 10, True)])                # then nothing arrives
    assert d.dose == pytest.approx(10.0)                      # no extrapolation past last sample


def test_unit_is_locked_and_mismatch_rejected():
    d = DoseIntegrator(); d.start(0)
    d.add_sample(0, 1.0, True, R)
    assert d.add_sample(1000, 1.0, True, P) == DoseResult.REJECTED_UNIT_MISMATCH
    assert d.rejected_unit == 1 and d.dose_unit_label == "a.u.*s"
    d.reset(); d.start(0); d.add_sample(0, 1.0, True, P)
    assert d.dose_unit_label == "uJ/cm2/nm"


def test_invalid_sample_does_not_lock_unit():
    d = DoseIntegrator(); d.start(0)
    d.add_sample(0, 1.0, False, P)
    assert d.unit == 0
    d.add_sample(1000, 1.0, True, R)
    assert d.unit == R


def test_session_lifecycle():
    d = DoseIntegrator()
    assert d.state == SessionState.IDLE
    assert d.add_sample(0, 1, True, R) == DoseResult.IGNORED_NOT_RUNNING and d.ignored == 1
    d.start(100); assert d.state == SessionState.RUNNING and d.session_id == 1 and d.started_ms == 100
    d.add_sample(100, 10, True, R); d.add_sample(1100, 10, True, R)
    assert d.dose == pytest.approx(10.0)
    d.stop(); assert d.state == SessionState.STOPPED
    assert d.add_sample(2100, 10, True, R) == DoseResult.IGNORED_NOT_RUNNING
    d.start(60000)                                             # resume: keeps dose, skips stopped time
    d.add_sample(60000, 10, True, R); d.add_sample(61000, 10, True, R)
    assert d.dose == pytest.approx(20.0) and d.session_id == 1 and d.gap_s == 0.0
    d.reset(); assert d.state == SessionState.IDLE and d.dose == 0.0 and d.sample_count == 0
    d.start(0); assert d.session_id == 2


def test_start_while_running_is_noop():
    d = run([(0, 10, True), (1000, 10, True)])
    d.start(5000)
    assert d.dose == pytest.approx(10.0)


def test_invalid_period_dose_never_exceeds_valid_only_dose():
    import random
    rng = random.Random(3)
    t, d = 0, DoseIntegrator(); d.start(0)
    expect_upper = 0.0
    for _ in range(500):
        d.add_sample(t, 10.0, rng.random() < 0.7, R)
        t += 1000
    assert d.dose <= 10.0 * d.total_s + 1e-9
    assert d.dose == pytest.approx(10.0 * d.valid_s)
    assert d.valid_s + d.paused_invalid_s + d.gap_s == pytest.approx(d.total_s)
