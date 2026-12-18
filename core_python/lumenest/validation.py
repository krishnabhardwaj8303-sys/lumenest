"""A2 - sample validation. Every light sample gets an explicit validity state.

Rules (all thresholds configurable, defaults marked PROVISIONAL until measured):
  1. sensor status != OK                      -> SENSOR_FAULT
  2. any channel >= sat_fraction * max_count  -> SATURATED
  3. negative / NaN / > 65535 counts          -> IMPLAUSIBLE (R_RANGE)
     clear channel < min_clear_ratio * max(R,G,B) -> IMPLAUSIBLE (R_CHANNEL_RATIO)
     reported gain/ATIME != configured values -> IMPLAUSIBLE (R_CONFIG_MISMATCH)
  4. ambient share of clear counts too high   -> AMBIENT_CONTAMINATED
     blue/green ratio outside screening window -> AMBIENT_CONTAMINATED (screening only)
Primary state priority: FAULT > SATURATED > IMPLAUSIBLE > AMBIENT > VALID.
All reason bits are reported, never silently dropped.
"""
import math
from dataclasses import dataclass
from .types import (LightReading, SensorStatus, Validity, R_STATUS, R_SATURATED, R_RANGE,
                    R_CHANNEL_RATIO, R_CONFIG_MISMATCH, R_AMBIENT_FRACTION, R_BG_RATIO)

ATIME_STEP_MS = 2.78       # APDS-9960 datasheet: integration time = (256 - ATIME) * 2.78 ms
ADC_MAX = 65535.0
VALID_GAINS = (1, 4, 16, 64)


@dataclass
class ValidationConfig:
    gain_x: int = 1
    atime: int = 219                   # 37 cycles ~ 102.9 ms  (PROVISIONAL)
    sat_fraction: float = 0.98         # PROVISIONAL
    min_clear_ratio: float = 0.5       # PROVISIONAL
    ambient_fraction_max: float = 0.2  # PROVISIONAL
    bg_enabled: bool = False           # blue/green screening off unless profile supplies a window
    bg_min: float = 0.0
    bg_max: float = 1e9
    bg_min_green_counts: float = 10.0  # ratio is meaningless below this signal level


@dataclass
class ValidationResult:
    validity: int
    reasons: int           # OR of R_* bits
    max_count: float

    @property
    def valid(self) -> bool:
        return self.validity == Validity.VALID


def integration_ms(atime: int) -> float:
    return (256 - atime) * ATIME_STEP_MS


def max_count_for(atime: int) -> float:
    """Digital full scale for a given ATIME: min(65535, 1025 * (256 - ATIME))."""
    return min(ADC_MAX, 1025.0 * (256 - atime))


def _bad(x: float) -> bool:
    return x != x or x < 0.0 or x > ADC_MAX     # NaN, negative, above 16-bit


def validate_light_sample(r: LightReading, cfg: ValidationConfig) -> ValidationResult:
    max_count = max_count_for(cfg.atime)
    if r.status != SensorStatus.OK:
        return ValidationResult(Validity.SENSOR_FAULT, R_STATUS, max_count)

    bits = 0
    ch = (r.clear, r.red, r.green, r.blue)
    sat_limit = cfg.sat_fraction * max_count

    if any(_bad(x) for x in ch):
        bits |= R_RANGE
    if any((not _bad(x)) and x >= sat_limit for x in ch):
        bits |= R_SATURATED
    if r.gain_x != cfg.gain_x or r.atime != cfg.atime:
        bits |= R_CONFIG_MISMATCH

    if not (bits & R_RANGE):
        if r.clear < cfg.min_clear_ratio * max(r.red, r.green, r.blue):
            bits |= R_CHANNEL_RATIO
        if r.ambient_clear >= 0.0:
            if r.clear <= 0.0:
                if r.ambient_clear > 0.0:
                    bits |= R_AMBIENT_FRACTION
            elif r.ambient_clear / r.clear > cfg.ambient_fraction_max:
                bits |= R_AMBIENT_FRACTION
        if cfg.bg_enabled and r.green >= cfg.bg_min_green_counts:
            ratio = r.blue / r.green
            if ratio < cfg.bg_min or ratio > cfg.bg_max:
                bits |= R_BG_RATIO

    if bits & R_SATURATED:
        v = Validity.SATURATED
    elif bits & (R_RANGE | R_CHANNEL_RATIO | R_CONFIG_MISMATCH):
        v = Validity.IMPLAUSIBLE
    elif bits & (R_AMBIENT_FRACTION | R_BG_RATIO):
        v = Validity.AMBIENT_CONTAMINATED
    else:
        v = Validity.VALID
    return ValidationResult(v, bits, max_count)


def validate_temperature(status: int, temp_c: float) -> bool:
    """SI7021 plausibility: status OK and -40..125 C (device range)."""
    return status == SensorStatus.OK and temp_c == temp_c and -40.0 <= temp_c <= 125.0
