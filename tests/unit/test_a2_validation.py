"""A2 - validation tests: normal, boundary, invalid and fault conditions.
Expected values are computed by hand from the APDS-9960 datasheet formulas."""
import math
import pytest
from lumenest.types import *
from lumenest.validation import (validate_light_sample, ValidationConfig, max_count_for,
                                 integration_ms, validate_temperature)

CFG = ValidationConfig()          # gain 1, ATIME 219 -> max_count = 1025*37 = 37925


def rd(**kw):
    base = dict(t_ms=0, clear=1000, red=300, green=400, blue=500, gain_x=1, atime=219)
    base.update(kw)
    return LightReading(**base)


def test_datasheet_formulas():
    assert max_count_for(219) == 37925.0
    assert max_count_for(0) == 65535.0           # 1025*256 = 262400 -> capped at 65535
    assert max_count_for(255) == 1025.0
    assert integration_ms(219) == pytest.approx(37 * 2.78)
    assert integration_ms(255) == pytest.approx(2.78)


def test_normal_sample_is_valid():
    res = validate_light_sample(rd(), CFG)
    assert res.validity == Validity.VALID and res.reasons == 0 and res.valid


def test_dark_all_zero_is_valid():
    assert validate_light_sample(rd(clear=0, red=0, green=0, blue=0), CFG).valid


@pytest.mark.parametrize("st", [SensorStatus.NOT_RESPONDING, SensorStatus.BUS_ERROR, SensorStatus.TIMEOUT])
def test_non_ok_status_is_sensor_fault(st):
    res = validate_light_sample(rd(status=st), CFG)
    assert res.validity == Validity.SENSOR_FAULT and res.reasons == R_STATUS


def test_saturation_boundary():
    limit = 0.98 * 37925.0                        # 37166.5
    assert validate_light_sample(rd(clear=limit - 0.5, red=100, green=100, blue=100), CFG).valid
    res = validate_light_sample(rd(clear=limit, red=100, green=100, blue=100), CFG)
    assert res.validity == Validity.SATURATED and res.reasons & R_SATURATED


def test_saturation_on_single_color_channel_is_detected():
    res = validate_light_sample(rd(clear=40000, red=100, green=100, blue=39000), CFG)
    assert res.validity == Validity.SATURATED


def test_saturation_beats_other_problems():
    res = validate_light_sample(rd(clear=37925, red=0, green=0, blue=0, ambient_clear=30000), CFG)
    assert res.validity == Validity.SATURATED
    assert res.reasons & R_AMBIENT_FRACTION        # secondary reason still reported


@pytest.mark.parametrize("field,val", [("clear", -1), ("red", -0.1), ("green", float("nan")),
                                       ("blue", 70000)])
def test_range_violations_are_implausible_not_saturated(field, val):
    res = validate_light_sample(rd(**{field: val}), CFG)
    assert res.validity == Validity.IMPLAUSIBLE and res.reasons & R_RANGE
    assert not (res.reasons & R_SATURATED)


def test_clear_channel_inconsistent_with_rgb():
    res = validate_light_sample(rd(clear=100, red=300, green=400, blue=500), CFG)   # 100 < 0.5*500
    assert res.validity == Validity.IMPLAUSIBLE and res.reasons & R_CHANNEL_RATIO
    # exactly on the boundary: 250 = 0.5*500 is OK
    assert validate_light_sample(rd(clear=250, red=100, green=100, blue=500), CFG).valid


def test_config_mismatch_gain_or_atime():
    assert validate_light_sample(rd(gain_x=4), CFG).reasons & R_CONFIG_MISMATCH
    res = validate_light_sample(rd(atime=200), CFG)
    assert res.validity == Validity.IMPLAUSIBLE and res.reasons & R_CONFIG_MISMATCH


def test_ambient_fraction_boundary():
    # ambient/clear == 0.2 exactly is allowed, anything above is flagged
    assert validate_light_sample(rd(clear=1000, ambient_clear=200), CFG).valid
    res = validate_light_sample(rd(clear=1000, ambient_clear=200.1), CFG)
    assert res.validity == Validity.AMBIENT_CONTAMINATED and res.reasons & R_AMBIENT_FRACTION


def test_ambient_unknown_is_not_flagged():
    assert validate_light_sample(rd(ambient_clear=-1), CFG).valid


def test_ambient_with_zero_clear():
    assert validate_light_sample(rd(clear=0, red=0, green=0, blue=0, ambient_clear=5), CFG).validity == Validity.AMBIENT_CONTAMINATED
    assert validate_light_sample(rd(clear=0, red=0, green=0, blue=0, ambient_clear=0), CFG).valid


def test_blue_green_screening_window():
    cfg = ValidationConfig(bg_enabled=True, bg_min=1.0, bg_max=2.0)
    assert validate_light_sample(rd(green=400, blue=500, clear=1000), cfg).valid            # 1.25
    res = validate_light_sample(rd(green=400, blue=100, clear=1000), cfg)                    # 0.25
    assert res.validity == Validity.AMBIENT_CONTAMINATED and res.reasons & R_BG_RATIO
    assert validate_light_sample(rd(green=100, blue=250, clear=1000), cfg).validity == Validity.AMBIENT_CONTAMINATED  # 2.5
    # too little green to judge a ratio -> not flagged
    assert validate_light_sample(rd(green=5, blue=100, clear=1000), cfg).valid


def test_blue_green_screening_off_by_default():
    assert validate_light_sample(rd(green=400, blue=1), CFG).valid


def test_every_sample_gets_a_defined_state_fuzz():
    import random
    rng = random.Random(7)
    for _ in range(2000):
        r = rd(clear=rng.uniform(-100, 70000), red=rng.uniform(-100, 70000),
               green=rng.uniform(-100, 70000), blue=rng.uniform(-100, 70000),
               ambient_clear=rng.choice([-1, 0, 100, 40000]))
        res = validate_light_sample(r, CFG)
        assert res.validity in list(Validity)
        assert (res.validity == Validity.VALID) == (res.reasons == 0)


def test_temperature_plausibility():
    assert validate_temperature(SensorStatus.OK, 25.0)
    assert validate_temperature(SensorStatus.OK, -40.0) and validate_temperature(SensorStatus.OK, 125.0)
    assert not validate_temperature(SensorStatus.OK, 125.1)
    assert not validate_temperature(SensorStatus.OK, -40.1)
    assert not validate_temperature(SensorStatus.OK, float("nan"))
    assert not validate_temperature(SensorStatus.BUS_ERROR, 25.0)
