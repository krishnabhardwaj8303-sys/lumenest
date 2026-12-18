"""A7 - alert state machine.

Priority (strict, highest first):
    SENSOR_FAULT > SATURATED > INVALID > REPOSITION > LOW_IRRADIANCE > NORMAL
(INITIALIZING is shown only while the start-up period runs and nothing else is active.)

Behaviour
  * Condition latches for FAULT / SATURATED / INVALID / REPOSITION: raised immediately,
    released only after the raw condition has been continuously false for recover_ms
    (debounce -> no flickering).
  * LOW_IRRADIANCE: value must stay below `low_threshold` for low_duration_ms (default 60 s)
    on USABLE samples only. Hysteresis: the timer resets only when value >= threshold*(1+low_hyst_frac);
    between threshold and that upper band the timer holds. The alert releases after the value
    has stayed >= upper band for recover_ms.
  * A sample that is not usable (any fault/saturation/invalid/reposition flag, or invalid value)
    resets the low timer: low irradiance is never claimed from unusable measurements.
  * Acknowledge silences the buzzer for the CURRENT alert; any change of the displayed state
    re-arms the alarm.
  * Events (state changes, acknowledgements) are stored with uint32 ms timestamps in a fixed ring buffer.
"""
from dataclasses import dataclass
from .types import (AlertState, BuzzerPattern, elapsed_ms, EVENT_STATE_CHANGE, EVENT_ACK)

EVENT_CAPACITY = 32

ALARM_STATES = (AlertState.SENSOR_FAULT, AlertState.SATURATED, AlertState.INVALID,
                AlertState.REPOSITION, AlertState.LOW_IRRADIANCE)

PATTERN_FOR_STATE = {
    AlertState.LOW_IRRADIANCE: BuzzerPattern.LOW,
    AlertState.REPOSITION: BuzzerPattern.INVALID_POSITION,
    AlertState.INVALID: BuzzerPattern.INVALID_POSITION,
    AlertState.SATURATED: BuzzerPattern.INVALID_POSITION,
    AlertState.SENSOR_FAULT: BuzzerPattern.SENSOR_FAILURE,
}


@dataclass
class AlertConfig:
    low_threshold: float = 1.0         # same unit as the processed value; MUST be set by the user
    low_duration_ms: int = 60000       # bench default from the proposal
    low_hyst_frac: float = 0.05
    recover_ms: int = 2000
    init_ms: int = 3000


@dataclass
class AlertInput:
    now_ms: int
    sensor_fault: bool = False
    saturated: bool = False
    invalid: bool = False
    reposition: bool = False
    value_valid: bool = False
    value: float = 0.0


@dataclass
class AlertEvent:
    t_ms: int
    kind: int          # EVENT_STATE_CHANGE | EVENT_ACK
    from_state: int
    to_state: int


@dataclass
class AlertOutput:
    state: int
    alarm_active: bool
    pattern: int
    acknowledged: bool
    low_elapsed_ms: int


class _Latch:
    def __init__(self):
        self.active = False
        self.pending = False
        self.since = 0

    def update(self, raw: bool, now_ms: int, recover_ms: int) -> None:
        if raw:
            self.active, self.pending = True, False
        elif self.active:
            if not self.pending:
                self.pending, self.since = True, now_ms
            if elapsed_ms(self.since, now_ms) >= recover_ms:
                self.active, self.pending = False, False


class AlertMachine:
    def __init__(self, cfg: AlertConfig = None):
        self.cfg = cfg or AlertConfig()
        self.reset()

    def reset(self):
        self.fault, self.sat, self.inval, self.repos, self.low = (_Latch() for _ in range(5))
        self.low_timer_running = False
        self.low_below_since = 0
        self.started = False
        self.init_start = 0
        self.state = AlertState.INITIALIZING
        self.acknowledged = False
        self._events = []                 # newest last, capped at EVENT_CAPACITY
        self.event_total = 0

    # --------------------------------------------------------------- events
    def _push(self, ev: AlertEvent):
        self._events.append(ev)
        if len(self._events) > EVENT_CAPACITY:
            self._events.pop(0)
        self.event_total += 1

    @property
    def events(self):
        return list(self._events)

    # ----------------------------------------------------------------- tick
    def update(self, inp: AlertInput) -> AlertOutput:
        c, now = self.cfg, inp.now_ms
        if not self.started:
            self.started, self.init_start = True, now

        self.fault.update(inp.sensor_fault, now, c.recover_ms)
        self.sat.update(inp.saturated, now, c.recover_ms)
        self.inval.update(inp.invalid, now, c.recover_ms)
        self.repos.update(inp.reposition, now, c.recover_ms)

        usable = (inp.value_valid and not inp.sensor_fault and not inp.saturated
                  and not inp.invalid and not inp.reposition)
        upper = c.low_threshold * (1.0 + c.low_hyst_frac)
        if usable:
            if inp.value < c.low_threshold:
                if not self.low_timer_running:
                    self.low_timer_running, self.low_below_since = True, now
                self.low.pending = False
                if elapsed_ms(self.low_below_since, now) >= c.low_duration_ms:
                    self.low.active = True
            elif inp.value >= upper:
                self.low_timer_running = False
                if self.low.active:
                    if not self.low.pending:
                        self.low.pending, self.low.since = True, now
                    if elapsed_ms(self.low.since, now) >= c.recover_ms:
                        self.low.active, self.low.pending = False, False
            else:                                   # inside hysteresis band: hold everything
                self.low.pending = False
        else:
            self.low_timer_running = False
            self.low.pending = False

        if self.fault.active:
            new = AlertState.SENSOR_FAULT
        elif self.sat.active:
            new = AlertState.SATURATED
        elif self.inval.active:
            new = AlertState.INVALID
        elif self.repos.active:
            new = AlertState.REPOSITION
        elif self.low.active:
            new = AlertState.LOW_IRRADIANCE
        elif elapsed_ms(self.init_start, now) < c.init_ms:
            new = AlertState.INITIALIZING
        else:
            new = AlertState.NORMAL

        if new != self.state:
            self._push(AlertEvent(now, EVENT_STATE_CHANGE, self.state, new))
            self.state = new
            self.acknowledged = False
        return self._output(now)

    def acknowledge(self, now_ms: int) -> bool:
        if self.state in ALARM_STATES and not self.acknowledged:
            self.acknowledged = True
            self._push(AlertEvent(now_ms, EVENT_ACK, self.state, self.state))
            return True
        return False

    def _output(self, now_ms: int) -> AlertOutput:
        alarm = self.state in ALARM_STATES and not self.acknowledged
        pattern = PATTERN_FOR_STATE.get(self.state, BuzzerPattern.NONE) if alarm else BuzzerPattern.NONE
        low_el = elapsed_ms(self.low_below_since, now_ms) if self.low_timer_running else 0
        return AlertOutput(self.state, alarm, pattern, self.acknowledged, low_el)
