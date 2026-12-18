"""A5 - independent runtime switches for tilt and temperature compensation.

A correction is applied ONLY when ALL of these hold:
  1. its switch is ON (runtime, no reflashing),
  2. the active calibration profile contains a model for it,
  3. the profile marks that model `validated` (set from E2 evidence, never by default),
  4. its input is usable (temperature sensor valid / tilt state OK).
Otherwise the value passes through unchanged and the reason is reported.

Models (fitted from data, not assumed):
  temperature : value_corrected = value / (1 + k * (T - T_ref))
  tilt        : value_corrected = value / (1 + c1*t + c2*t^2),  t = tilt in degrees
                (a fitted polynomial - NOT a cosine law)
If the SI7021 is missing or invalid, temperature compensation is omitted automatically.
"""
from dataclasses import dataclass
from .types import CompStatus, TiltState
from .calibration import CalibrationProfile


@dataclass
class CompensationSwitches:
    tilt_enabled: bool = False
    temp_enabled: bool = False


@dataclass
class CompensationResult:
    value: float
    tilt_status: int
    temp_status: int
    tilt_factor: float      # divisor actually applied (1.0 if not applied)
    temp_factor: float


def apply_compensation(value: float, profile: CalibrationProfile, switches: CompensationSwitches,
                       tilt_state: int, tilt_deg: float, temp_valid: bool, temp_c: float) -> CompensationResult:
    out = value
    tilt_status, tilt_factor = CompStatus.OFF, 1.0
    temp_status, temp_factor = CompStatus.OFF, 1.0

    if switches.tilt_enabled:
        m = profile.tilt
        if m.c1 is None:
            tilt_status = CompStatus.NO_MODEL
        elif not m.validated:
            tilt_status = CompStatus.NOT_VALIDATED
        elif tilt_state != TiltState.OK:
            tilt_status = CompStatus.UNAVAILABLE
        else:
            f = 1.0 + m.c1 * tilt_deg + m.c2 * tilt_deg * tilt_deg
            if f > 0.0:
                tilt_factor, tilt_status = f, CompStatus.APPLIED
                out = out / f
            else:
                tilt_status = CompStatus.UNAVAILABLE      # model invalid at this angle

    if switches.temp_enabled:
        m = profile.temperature
        if m.coeff_per_c is None:
            temp_status = CompStatus.NO_MODEL
        elif not m.validated:
            temp_status = CompStatus.NOT_VALIDATED
        elif not temp_valid:
            temp_status = CompStatus.UNAVAILABLE
        else:
            f = 1.0 + m.coeff_per_c * (temp_c - m.ref_c)
            if f > 0.0:
                temp_factor, temp_status = f, CompStatus.APPLIED
                out = out / f
            else:
                temp_status = CompStatus.UNAVAILABLE

    return CompensationResult(out, tilt_status, temp_status, tilt_factor, temp_factor)
