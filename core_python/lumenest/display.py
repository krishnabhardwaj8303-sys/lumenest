"""A8 - OLED screen layout, OLED simulator and buzzer patterns.

format_display() produces the 8 text lines (21 characters max) of a 128x64 SSD1306
at text size 1. It is pure and deterministic, with a C++ twin verified by golden vectors.
"""
from dataclasses import dataclass
from .types import (AlertState, BuzzerPattern, TiltState, Validity, Unit, SessionState, DataSource)
from .sensors.base import Display, Buzzer

COLS, ROWS = 21, 8

STATE_NAME = {AlertState.INITIALIZING: "INIT", AlertState.NORMAL: "NORMAL", AlertState.LOW_IRRADIANCE: "LOW IRR",
              AlertState.REPOSITION: "REPOSITION", AlertState.INVALID: "INVALID",
              AlertState.SATURATED: "SATURATED", AlertState.SENSOR_FAULT: "SENS FAULT"}
SESSION_NAME = {SessionState.IDLE: "IDLE", SessionState.RUNNING: "RUN", SessionState.STOPPED: "STOP"}


@dataclass
class DisplayModel:
    alert_state: int = AlertState.INITIALIZING
    value_valid: bool = False
    value: float = 0.0
    unit: int = Unit.RELATIVE
    dose: float = 0.0
    dose_unit: int = Unit.RELATIVE
    tilt_state: int = TiltState.OK
    tilt_deg: float = 0.0
    light_validity: int = Validity.VALID
    temp_valid: bool = False
    temp_c: float = 0.0
    low_elapsed_ms: int = 0
    low_duration_ms: int = 60000
    alarm_active: bool = False
    acknowledged: bool = False
    session: int = SessionState.IDLE
    source: int = DataSource.SIMULATED
    profile_id: str = ""


def fmt_value(x: float) -> str:
    if x != x:
        return "--"
    if x < 0:
        x = 0.0
    if x >= 999999.5:
        return ">1e6"
    if x < 10:
        return "%.3f" % x
    if x < 100:
        return "%.2f" % x
    if x < 999.5:
        return "%.1f" % x
    return "%.0f" % x


def _light_tag(v):
    return {Validity.VALID: "OK", Validity.SATURATED: "SAT", Validity.AMBIENT_CONTAMINATED: "AMB",
            Validity.IMPLAUSIBLE: "BAD", Validity.SENSOR_FAULT: "FLT"}[v]


def _imu_tag(s):
    return {TiltState.OK: "OK", TiltState.OUT_OF_RANGE: "TLT", TiltState.UNRELIABLE: "MOV", TiltState.FAULT: "FLT"}[s]


def format_display(m: DisplayModel) -> list:
    L = []
    L.append("LUMENEST " + STATE_NAME[m.alert_state])
    if m.value_valid:
        L.append(("REL " + fmt_value(m.value) + " a.u.") if m.unit == Unit.RELATIVE
                 else ("IRR " + fmt_value(m.value) + " uW/cm2/nm"))
    else:
        L.append("IRR ----")
    L.append("DOSE " + fmt_value(m.dose) + (" a.u.*s" if m.dose_unit == Unit.RELATIVE else " uJ/cm2/nm"))
    if m.tilt_state == TiltState.OK:
        L.append("TILT %.1f deg OK" % m.tilt_deg)
    elif m.tilt_state == TiltState.OUT_OF_RANGE:
        L.append("TILT %.1f deg OUT" % m.tilt_deg)
    elif m.tilt_state == TiltState.UNRELIABLE:
        L.append("TILT MOVING")
    else:
        L.append("TILT -- (IMU)")
    L.append("S L:%s I:%s T:%s" % (_light_tag(m.light_validity), _imu_tag(m.tilt_state),
                                      ("%.1fC" % m.temp_c) if m.temp_valid else "--"))
    s = m.alert_state
    if s == AlertState.LOW_IRRADIANCE:
        msg = "BELOW LIMIT"
    elif s == AlertState.REPOSITION:
        msg = "REPOSITION HEAD"
    elif s == AlertState.INVALID:
        msg = "INVALID READING"
    elif s == AlertState.SATURATED:
        msg = "SATURATED-ADD ND"
    elif s == AlertState.SENSOR_FAULT:
        msg = "CHECK SENSORS"
    elif m.low_elapsed_ms > 0:
        msg = "LOW TIMER %d/%ds" % (m.low_elapsed_ms // 1000, m.low_duration_ms // 1000)
    else:
        msg = ""
    L.append(msg)
    alarm = "ACK" if (m.acknowledged and s in (2, 3, 4, 5, 6)) else ("ALARM" if m.alarm_active else "")
    L.append(("SESS " + SESSION_NAME[m.session] + " " + alarm).rstrip())
    L.append(("SIMULATED" if m.source == DataSource.SIMULATED else "REAL") + " " + m.profile_id[:11])
    return [x[:COLS] for x in L]


class OledSimulator(Display):
    """PC stand-in for the SSD1306. Keeps the last frame and a history."""

    def __init__(self):
        self.lines = [""] * ROWS
        self.history = []

    def show(self, lines: list) -> None:
        self.lines = (list(lines) + [""] * ROWS)[:ROWS]
        self.lines = [x[:COLS] for x in self.lines]
        self.history.append(list(self.lines))

    def render_ascii(self) -> str:
        top = "+" + "-" * COLS + "+"
        return "\n".join([top] + ["|" + x.ljust(COLS) + "|" for x in self.lines] + [top])


# ------------------------------------------------------------------- buzzer
# (on_ms, off_ms) segments, repeated while the alarm is active.
PATTERNS = {
    BuzzerPattern.LOW: ((200, 1800),),                         # one short beep every 2 s
    BuzzerPattern.INVALID_POSITION: ((100, 100), (100, 700)),  # double beep every 1 s
    BuzzerPattern.SENSOR_FAILURE: ((700, 300),),               # long beeps, 1 s period
}


def pattern_period_ms(p: int) -> int:
    return sum(a + b for a, b in PATTERNS.get(p, ()))


def buzzer_is_on(pattern: int, elapsed_in_alarm_ms: int) -> bool:
    segs = PATTERNS.get(pattern)
    if not segs:
        return False
    t = elapsed_in_alarm_ms % pattern_period_ms(pattern)
    for on, off in segs:
        if t < on:
            return True
        t -= on
        if t < off:
            return False
        t -= off
    return False


class BuzzerController:
    """Drives a Buzzer (MYOSA actuator board or GPIO fallback) from alert output."""

    def __init__(self, buzzer: Buzzer):
        self.buzzer = buzzer
        self._pattern = BuzzerPattern.NONE
        self._start = 0

    def update(self, now_ms: int, pattern: int, alarm_active: bool) -> bool:
        if not alarm_active or pattern == BuzzerPattern.NONE:
            self._pattern = BuzzerPattern.NONE
            self.buzzer.set(False)
            return False
        if pattern != self._pattern:
            self._pattern, self._start = pattern, now_ms
        on = buzzer_is_on(pattern, (now_ms - self._start) & 0xFFFFFFFF)
        self.buzzer.set(on)
        return on
