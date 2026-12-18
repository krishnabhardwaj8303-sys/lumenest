"""A6 - time-integrated dose (trapezoidal rule on real elapsed timestamps).

Rules:
  * area is added between two CONSECUTIVE samples only if BOTH are valid and dt <= max_gap_ms;
  * if either is invalid, no area is added and the time is booked as paused_invalid_s;
  * if both are valid but dt > max_gap_ms (data hole), nothing is integrated across the hole
    (no interpolation / invention) and the time is booked as gap_s;
  * timestamps are uint32 ms with wrap-around; dt == 0 or going backwards -> sample rejected;
  * the unit of the session is locked by the first valid sample (RELATIVE or PHYSICAL);
    a later valid sample with a different unit is rejected (reset the session to change unit);
  * NaN / inf / negative values are treated as INVALID samples.
Dose unit: PHYSICAL uW/cm2/nm * s = uJ/cm2/nm ; RELATIVE a.u. * s = relative dose index.
"""
import math
from dataclasses import dataclass
from .types import SessionState, DoseResult, Unit, elapsed_ms

HALF = 0x80000000


@dataclass
class DoseConfig:
    max_gap_ms: int = 5000        # PROVISIONAL: > 5 sampling intervals at the 1 s default rate


DOSE_UNIT_LABEL = {Unit.PHYSICAL: "uJ/cm2/nm", Unit.RELATIVE: "a.u.*s"}


class DoseIntegrator:
    def __init__(self, cfg: DoseConfig = None):
        self.cfg = cfg or DoseConfig()
        self.session_id = 0
        self._zero()
        self.state = SessionState.IDLE

    def _zero(self):
        self.dose = 0.0
        self.valid_s = 0.0
        self.paused_invalid_s = 0.0
        self.gap_s = 0.0
        self.total_s = 0.0
        self.sample_count = 0
        self.rejected_nonmonotonic = 0
        self.rejected_unit = 0
        self.ignored = 0
        self.unit = 0                 # locked on first valid sample
        self._have_prev = False
        self._prev_t = 0
        self._prev_v = 0.0
        self._prev_valid = False
        self.started_ms = 0

    # --------------------------------------------------------- session control
    def start(self, now_ms: int) -> None:
        if self.state == SessionState.RUNNING:
            return
        if self.state == SessionState.IDLE:
            self.session_id += 1
            self._zero()
            self.started_ms = now_ms
        self._have_prev = False        # time spent stopped is never integrated
        self.state = SessionState.RUNNING

    def stop(self) -> None:
        if self.state == SessionState.RUNNING:
            self.state = SessionState.STOPPED
            self._have_prev = False

    def reset(self) -> None:
        self._zero()
        self.state = SessionState.IDLE

    # ---------------------------------------------------------------- samples
    def add_sample(self, t_ms: int, value: float, valid: bool, unit: int) -> int:
        if self.state != SessionState.RUNNING:
            self.ignored += 1
            return DoseResult.IGNORED_NOT_RUNNING
        if valid and (value != value or math.isinf(value) or value < 0.0):
            valid = False
        if valid:
            if self.unit == 0:
                self.unit = int(unit)
            elif int(unit) != self.unit:
                self.rejected_unit += 1
                return DoseResult.REJECTED_UNIT_MISMATCH
        if self._have_prev:
            dt = elapsed_ms(self._prev_t, t_ms)
            if dt == 0 or dt >= HALF:
                self.rejected_nonmonotonic += 1
                return DoseResult.REJECTED_NONMONOTONIC
            dts = dt / 1000.0
            self.total_s += dts
            if self._prev_valid and valid:
                if dt <= self.cfg.max_gap_ms:
                    self.dose += 0.5 * (self._prev_v + value) * dts
                    self.valid_s += dts
                else:
                    self.gap_s += dts
            else:
                self.paused_invalid_s += dts
        self._have_prev = True
        self._prev_t, self._prev_v, self._prev_valid = t_ms, (value if valid else 0.0), valid
        self.sample_count += 1
        return DoseResult.ACCEPTED

    @property
    def dose_unit_label(self) -> str:
        return DOSE_UNIT_LABEL.get(self.unit, "")
