"""A3 - tilt validity from MPU6050 accelerometer readings.

tilt_deg   : angle between the sensor-head normal (z axis) and gravity direction.
             0 deg = head flat and facing 'up' (az = +1 g when up_sign = +1).
pitch/roll : conventional angles from the accelerometer (for display/logging).

NUMERICAL TILT CORRECTION IS NOT DONE HERE. This module only decides whether the
placement is valid. A correction is only applied by compensation.py when E2 data
justified it (see that module). No cosine law is assumed anywhere.

Hysteresis: OUT_OF_RANGE is entered when tilt_deg > max_tilt_deg and left only when
tilt_deg < max_tilt_deg - hysteresis_deg, so a head sitting on the limit does not flicker.
"""
import math
from dataclasses import dataclass
from .types import TiltState, SensorStatus

RAD2DEG = 180.0 / math.pi


@dataclass
class TiltConfig:
    max_tilt_deg: float = 10.0       # PROVISIONAL - to be set from E2 results
    hysteresis_deg: float = 2.0
    mag_min_g: float = 0.85          # |a| outside [min,max] -> head moving, estimate unreliable
    mag_max_g: float = 1.15
    up_sign: int = 1                 # +1: az = +1 g when head faces up; -1 if mounted inverted


@dataclass
class TiltResult:
    state: int
    tilt_deg: float
    pitch_deg: float
    roll_deg: float
    mag_g: float


def compute_orientation(ax: float, ay: float, az: float, up_sign: int = 1):
    """Return (tilt_deg, pitch_deg, roll_deg, magnitude_g). Magnitude 0 -> angles 0."""
    mag = math.sqrt(ax * ax + ay * ay + az * az)
    if mag < 1e-9:
        return 0.0, 0.0, 0.0, mag
    c = (az * up_sign) / mag
    c = max(-1.0, min(1.0, c))
    tilt = math.acos(c) * RAD2DEG
    pitch = math.atan2(-ax, math.sqrt(ay * ay + az * az)) * RAD2DEG
    roll = math.atan2(ay, az) * RAD2DEG
    return tilt, pitch, roll, mag


class TiltValidator:
    def __init__(self, cfg: TiltConfig = None):
        self.cfg = cfg or TiltConfig()
        self.out_of_range = False       # hysteresis latch
        self.last = TiltResult(TiltState.FAULT, 0.0, 0.0, 0.0, 0.0)

    def reset(self):
        self.out_of_range = False

    def update(self, status: int, ax: float, ay: float, az: float) -> TiltResult:
        c = self.cfg
        if status != SensorStatus.OK:
            self.last = TiltResult(TiltState.FAULT, 0.0, 0.0, 0.0, 0.0)
            return self.last
        if any(v != v for v in (ax, ay, az)):             # NaN
            self.last = TiltResult(TiltState.UNRELIABLE, 0.0, 0.0, 0.0, 0.0)
            return self.last
        tilt, pitch, roll, mag = compute_orientation(ax, ay, az, c.up_sign)
        if mag < c.mag_min_g or mag > c.mag_max_g:
            self.last = TiltResult(TiltState.UNRELIABLE, tilt, pitch, roll, mag)
            return self.last                               # latch unchanged
        if self.out_of_range:
            if tilt < c.max_tilt_deg - c.hysteresis_deg:
                self.out_of_range = False
        else:
            if tilt > c.max_tilt_deg:
                self.out_of_range = True
        state = TiltState.OUT_OF_RANGE if self.out_of_range else TiltState.OK
        self.last = TiltResult(state, tilt, pitch, roll, mag)
        return self.last
