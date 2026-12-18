import pytest
from lumenest.types import *
from lumenest.display import (DisplayModel, format_display, fmt_value, OledSimulator, buzzer_is_on,
                              pattern_period_ms, BuzzerController, COLS, ROWS)
from lumenest.sensors import MockBuzzer


def test_every_line_fits_the_oled_for_all_alert_states():
    for s in AlertState:
        m = DisplayModel(alert_state=s, value_valid=True, value=12345.678, unit=Unit.PHYSICAL,
                         dose=987654.3, dose_unit=Unit.PHYSICAL, tilt_state=TiltState.OUT_OF_RANGE,
                         tilt_deg=123.45, temp_valid=True, temp_c=-12.34, profile_id="a_very_long_profile_id",
                         low_elapsed_ms=45000, alarm_active=True)
        lines = format_display(m)
        assert len(lines) == ROWS and all(len(x) <= COLS for x in lines)


def test_normal_relative_screen_exact_text():
    m = DisplayModel(alert_state=AlertState.NORMAL, value_valid=True, value=4.861, unit=Unit.RELATIVE,
                     dose=118.25, dose_unit=Unit.RELATIVE, tilt_deg=3.04, temp_valid=True, temp_c=26.04,
                     session=SessionState.RUNNING, profile_id="uncalibrated_relative")
    assert format_display(m) == ["LUMENEST NORMAL", "REL 4.861 a.u.", "DOSE 118.2 a.u.*s", "TILT 3.0 deg OK",
                                 "S L:OK I:OK T:26.0C", "", "SESS RUN", "SIMULATED uncalibrate"[:21]]


def test_physical_units_only_shown_when_unit_is_physical():
    m = DisplayModel(alert_state=AlertState.NORMAL, value_valid=True, value=24.5, unit=Unit.PHYSICAL,
                     dose=118.0, dose_unit=Unit.PHYSICAL)
    L = format_display(m)
    assert L[1] == "IRR 24.50 uW/cm2/nm" and L[2] == "DOSE 118.0 uJ/cm2/nm"
    m.unit = m.dose_unit = Unit.RELATIVE
    L = format_display(m)
    assert "uW" not in L[1] and "uJ" not in L[2]


def test_invalid_value_never_shown_as_number():
    assert format_display(DisplayModel(value_valid=False, value=99.9))[1] == "IRR ----"


def test_source_tag_real_vs_simulated():
    assert format_display(DisplayModel(source=DataSource.REAL))[7].startswith("REAL")
    assert format_display(DisplayModel(source=DataSource.SIMULATED))[7].startswith("SIMULATED")


def test_status_messages():
    f = lambda **k: format_display(DisplayModel(**k))
    assert f(alert_state=AlertState.REPOSITION)[5] == "REPOSITION HEAD"
    assert f(alert_state=AlertState.SENSOR_FAULT)[5] == "CHECK SENSORS"
    assert f(alert_state=AlertState.NORMAL, low_elapsed_ms=23400)[5] == "LOW TIMER 23/60s"
    assert f(alert_state=AlertState.LOW_IRRADIANCE, alarm_active=True)[6] == "SESS IDLE ALARM"
    assert f(alert_state=AlertState.LOW_IRRADIANCE, acknowledged=True)[6] == "SESS IDLE ACK"


def test_tilt_and_sensor_lines_for_each_tilt_state():
    f = lambda st: format_display(DisplayModel(tilt_state=st, tilt_deg=12.34))
    assert f(TiltState.OUT_OF_RANGE)[3] == "TILT 12.3 deg OUT" and "I:TLT" in f(TiltState.OUT_OF_RANGE)[4]
    assert f(TiltState.UNRELIABLE)[3] == "TILT MOVING" and "I:MOV" in f(TiltState.UNRELIABLE)[4]
    assert f(TiltState.FAULT)[3] == "TILT -- (IMU)" and "I:FLT" in f(TiltState.FAULT)[4]


def test_fmt_value_ranges_and_never_wider_than_6_chars():
    assert fmt_value(5) == "5.000" and fmt_value(50) == "50.00" and fmt_value(500) == "500.0"
    assert fmt_value(5000) == "5000" and fmt_value(-3) == "0.000" and fmt_value(float("nan")) == "--"
    assert fmt_value(999.4) == "999.4" and fmt_value(999.5) == "1000"
    assert fmt_value(999999.4) == "999999" and fmt_value(999999.5) == ">1e6" and fmt_value(1e9) == ">1e6"
    import random
    rng = random.Random(1)
    for _ in range(5000):
        x = 10 ** rng.uniform(-3, 7)
        assert len(fmt_value(x)) <= 6, x


def test_sensor_line_fits_with_negative_temperature():
    L = format_display(DisplayModel(temp_valid=True, temp_c=-12.34))
    assert L[4] == "S L:OK I:OK T:-12.3C" and len(L[4]) <= COLS


def test_oled_simulator_renders_and_clips():
    o = OledSimulator()
    o.show(["x" * 40, "b"])
    txt = o.render_ascii().split("\n")
    assert len(txt) == ROWS + 2 and all(len(r) == COLS + 2 for r in txt)
    assert len(o.history) == 1 and o.lines[0] == "x" * COLS


def test_buzzer_pattern_timing_by_hand():
    LOW, INV, FLT = BuzzerPattern.LOW, BuzzerPattern.INVALID_POSITION, BuzzerPattern.SENSOR_FAILURE
    assert [pattern_period_ms(p) for p in (LOW, INV, FLT)] == [2000, 1000, 1000]
    assert [buzzer_is_on(LOW, t) for t in (0, 199, 200, 1999, 2000, 2199)] == [True, True, False, False, True, True]
    assert [buzzer_is_on(INV, t) for t in (0, 99, 100, 199, 200, 299, 300, 999, 1000)] == \
        [True, True, False, False, True, True, False, False, True]
    assert [buzzer_is_on(FLT, t) for t in (0, 699, 700, 999)] == [True, True, False, False]
    assert buzzer_is_on(BuzzerPattern.NONE, 0) is False


def test_patterns_are_distinct():
    seqs = {p: tuple(buzzer_is_on(p, t) for t in range(0, 2000, 50))
            for p in (BuzzerPattern.LOW, BuzzerPattern.INVALID_POSITION, BuzzerPattern.SENSOR_FAILURE)}
    assert len(set(seqs.values())) == 3


def test_buzzer_controller_follows_alarm_and_restarts_pattern_on_change():
    b = MockBuzzer(); c = BuzzerController(b)
    assert c.update(1000, BuzzerPattern.LOW, True) is True          # starts at beat 0
    assert c.update(1300, BuzzerPattern.LOW, True) is False
    assert c.update(1300, BuzzerPattern.LOW, False) is False        # acknowledged -> silent
    assert c.update(5000, BuzzerPattern.SENSOR_FAILURE, True) is True   # restart at beat 0
    assert b.on is True
    c.update(5800, BuzzerPattern.NONE, False); assert b.on is False
