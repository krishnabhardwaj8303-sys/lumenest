import pytest
from lumenest.types import CompStatus, TiltState
from lumenest.calibration import CalibrationProfile, TemperatureModel, TiltModel, finalize
from lumenest.compensation import CompensationSwitches, apply_compensation

OK = TiltState.OK


def prof(temp=None, tilt=None):
    return finalize(CalibrationProfile("p", "lamp", temperature=temp or TemperatureModel(),
                                       tilt=tilt or TiltModel()))


VAL_T = TemperatureModel(coeff_per_c=0.01, ref_c=25.0, validated=True)
VAL_TILT = TiltModel(c1=0.01, c2=0.0, validated=True)


def run(value, p, sw, tilt_state=OK, tilt=0.0, tv=True, t=25.0):
    return apply_compensation(value, p, sw, tilt_state, tilt, tv, t)


def test_all_switches_off_is_identity():
    r = run(10.0, prof(VAL_T, VAL_TILT), CompensationSwitches())
    assert r.value == 10.0 and r.tilt_status == r.temp_status == CompStatus.OFF


def test_temperature_correction_by_hand():
    # +10 C above ref with k = 1 %/C -> factor 1.10 -> 11 / 1.10 = 10
    r = run(11.0, prof(temp=VAL_T), CompensationSwitches(temp_enabled=True), t=35.0)
    assert r.value == pytest.approx(10.0) and r.temp_status == CompStatus.APPLIED
    assert r.temp_factor == pytest.approx(1.10)


def test_tilt_correction_by_hand_is_polynomial_not_cosine():
    # tilt 20 deg, c1 = 1 %/deg -> factor 1.20 -> 12 / 1.2 = 10   (cos(20 deg) would give 0.9397)
    r = run(12.0, prof(tilt=VAL_TILT), CompensationSwitches(tilt_enabled=True), tilt=20.0)
    assert r.value == pytest.approx(10.0) and r.tilt_factor == pytest.approx(1.2)


def test_both_corrections_combine_multiplicatively():
    r = run(13.2, prof(VAL_T, VAL_TILT), CompensationSwitches(True, True), tilt=20.0, t=35.0)
    assert r.value == pytest.approx(13.2 / 1.2 / 1.1)


def test_switches_are_independent():
    p = prof(VAL_T, VAL_TILT)
    r = run(12.0, p, CompensationSwitches(tilt_enabled=True, temp_enabled=False), tilt=20.0, t=60.0)
    assert r.tilt_status == CompStatus.APPLIED and r.temp_status == CompStatus.OFF
    assert r.value == pytest.approx(10.0)
    r = run(11.0, p, CompensationSwitches(tilt_enabled=False, temp_enabled=True), tilt=40.0, t=35.0)
    assert r.temp_status == CompStatus.APPLIED and r.tilt_status == CompStatus.OFF and r.value == pytest.approx(10.0)


def test_switch_can_be_toggled_at_runtime_without_new_profile():
    p, sw = prof(VAL_T), CompensationSwitches()
    assert run(11.0, p, sw, t=35.0).value == 11.0
    sw.temp_enabled = True
    assert run(11.0, p, sw, t=35.0).value == pytest.approx(10.0)
    sw.temp_enabled = False
    assert run(11.0, p, sw, t=35.0).value == 11.0


def test_no_model_in_profile_means_no_correction_even_if_switched_on():
    r = run(11.0, prof(), CompensationSwitches(True, True), tilt=20.0, t=35.0)
    assert r.value == 11.0 and r.tilt_status == r.temp_status == CompStatus.NO_MODEL


def test_unvalidated_model_is_never_applied():
    unv_t = TemperatureModel(0.01, 25.0, validated=False)
    unv_tilt = TiltModel(0.01, 0.0, validated=False)
    r = run(11.0, prof(unv_t, unv_tilt), CompensationSwitches(True, True), tilt=20.0, t=35.0)
    assert r.value == 11.0 and r.tilt_status == r.temp_status == CompStatus.NOT_VALIDATED


def test_missing_temperature_sensor_omits_temperature_compensation_automatically():
    r = run(11.0, prof(temp=VAL_T), CompensationSwitches(temp_enabled=True), tv=False, t=35.0)
    assert r.value == 11.0 and r.temp_status == CompStatus.UNAVAILABLE


@pytest.mark.parametrize("st", [TiltState.OUT_OF_RANGE, TiltState.UNRELIABLE, TiltState.FAULT])
def test_tilt_correction_not_applied_when_tilt_state_not_ok(st):
    r = run(12.0, prof(tilt=VAL_TILT), CompensationSwitches(tilt_enabled=True), tilt_state=st, tilt=20.0)
    assert r.value == 12.0 and r.tilt_status == CompStatus.UNAVAILABLE


def test_nonpositive_factor_is_refused():
    r = run(5.0, prof(temp=TemperatureModel(0.1, 25.0, True)), CompensationSwitches(temp_enabled=True), t=-10.0)
    # 1 + 0.1*(-35) = -2.5 -> invalid model region, value untouched
    assert r.value == 5.0 and r.temp_status == CompStatus.UNAVAILABLE


def test_zero_tilt_and_reference_temperature_give_identity_factor():
    r = run(7.0, prof(VAL_T, VAL_TILT), CompensationSwitches(True, True), tilt=0.0, t=25.0)
    assert r.value == pytest.approx(7.0)
