"""PC simulator of the Lumenest sensor head. EVERYTHING produced here is SIMULATED.

The rig is a simple, openly arbitrary physical model (documented below) - it is a test bench for the software,
NOT a model of real APDS-9960 / lamp behaviour, and its numbers must never be reported as measurements.

Model (per sample):
    S = (led% / 100) * (30 cm / distance)^2 * cos(tilt) * ND * drift * temp_factor
      ND          = 1.0 with the neutral-density window fitted, 4.0 without (so the sensor saturates easily)
      drift       = 1 - 0.08 * thermal                 (only if warm-up is enabled; thermal rises toward 1 with tau = 300 s)
      temp_factor = 1 - 0.003 * (T_head - 25 C)        (T_head = room + 6 C * thermal when warm-up is enabled)
    counts: clear = 20000*S + A, red = 800*S + 0.30*A, green = 3000*S + 0.33*A, blue = 14000*S + 0.30*A   (A = ambient counts)
    Gaussian noise sigma = noise% of value + 2 counts; counts clip at the APDS-9960 full scale for the configured ATIME.
The simulated sensors implement the SAME interfaces as the real drivers (lumenest.sensors.base), so the Phase-3
SensorHub / engine cannot tell the difference.
"""
import math
import random
from dataclasses import dataclass, asdict, fields
from typing import Dict, List, Optional, Tuple

from lumenest.types import (LightReading, ImuReading, TempReading, SensorStatus, DataSource)
from lumenest.sensors.base import LightSensor, ImuSensor, TempSensor
from lumenest.validation import max_count_for

REF_DISTANCE_CM = 30.0
BASE_COUNTS = {"clear": 20000.0, "red": 800.0, "green": 3000.0, "blue": 14000.0}
AMBIENT_SHARE = {"clear": 1.0, "red": 0.30, "green": 0.33, "blue": 0.30}
WARMUP_TAU_S = 300.0
WARMUP_DROP = 0.08
WARMUP_TEMP_RISE_C = 6.0
TEMP_COEFF_PER_C = -0.003

INVALID_MODES = ("none", "negative", "nan", "inconsistent", "wrong_config", "bus_error")


class SimControlError(ValueError):
    pass


@dataclass
class RigControls:
    led_percent: float = 60.0
    distance_cm: float = 30.0
    tilt_deg: float = 0.0
    ambient_counts: float = 0.0
    noise_pct: float = 1.0
    room_temp_c: float = 24.0
    nd_window: bool = True
    warmup_enabled: bool = False
    report_ambient: bool = True          # ambient measurement available to the validator
    disconnect_light: bool = False
    disconnect_imu: bool = False
    disconnect_temp: bool = False
    invalid_mode: str = "none"
    invalid_rate_pct: float = 0.0
    time_scale: float = 1.0              # simulated seconds per wall second (1..20)


_LIMITS = {"led_percent": (0, 100), "distance_cm": (5, 100), "tilt_deg": (0, 90), "ambient_counts": (0, 60000),
           "noise_pct": (0, 20), "room_temp_c": (-10, 60), "invalid_rate_pct": (0, 100), "time_scale": (1, 20)}
_BOOLS = {"nd_window", "warmup_enabled", "report_ambient", "disconnect_light", "disconnect_imu", "disconnect_temp"}


def validate_controls(d: dict) -> dict:
    """Return a cleaned dict (known keys only, ranges enforced) or raise SimControlError."""
    names = {f.name for f in fields(RigControls)}
    out = {}
    for k, v in d.items():
        if k not in names:
            raise SimControlError("unknown simulator control %r" % k)
        if k in _BOOLS:
            if not isinstance(v, bool):
                raise SimControlError("%s must be true/false" % k)
            out[k] = v
        elif k == "invalid_mode":
            if v not in INVALID_MODES:
                raise SimControlError("invalid_mode must be one of %s" % ", ".join(INVALID_MODES))
            out[k] = v
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                raise SimControlError("%s must be a number" % k)
            lo, hi = _LIMITS[k]
            if not (lo <= v <= hi):
                raise SimControlError("%s must be between %s and %s" % (k, lo, hi))
            out[k] = float(v)
    return out


# ------------------------------------------------------------------ scenarios
def _ramp(field: str, a: float, b: float, t0: float, dur: float) -> List[Tuple[float, dict]]:
    n = max(1, int(dur))
    return [(t0 + dur * i / n, {field: a + (b - a) * i / n}) for i in range(n + 1)]


SCENARIOS: Dict[str, dict] = {
    "normal": {"title": "Normal operation (defaults)", "steps": [(0, {})]},
    "low_light": {"title": "LED fades to 10 % -> sustained LOW_IRRADIANCE",
                  "steps": _ramp("led_percent", 60, 10, 5, 20) + [(120, {"led_percent": 60})]},
    "tilt_test": {"title": "Head tilts 0 -> 30 deg and back -> REPOSITION",
                  "steps": _ramp("tilt_deg", 0, 30, 5, 15) + _ramp("tilt_deg", 30, 0, 40, 15)},
    "saturation": {"title": "ND window removed for 15 s -> SATURATED",
                   "steps": [(5, {"nd_window": False, "led_percent": 100}), (20, {"nd_window": True, "led_percent": 60})]},
    "contamination": {"title": "Room light 20 s -> AMBIENT_CONTAMINATED / INVALID",
                      "steps": [(5, {"ambient_counts": 12000}), (25, {"ambient_counts": 0})]},
    "disconnect": {"title": "Light sensor unplugged 10 s, then IMU 10 s -> SENSOR_FAULT",
                   "steps": [(5, {"disconnect_light": True}), (15, {"disconnect_light": False, "disconnect_imu": True}),
                             (25, {"disconnect_imu": False})]},
    "invalid_burst": {"title": "50 % inconsistent samples for 20 s -> INVALID, dose pauses",
                      "steps": [(5, {"invalid_mode": "inconsistent", "invalid_rate_pct": 50}),
                                (25, {"invalid_mode": "none", "invalid_rate_pct": 0})]},
    "warmup": {"title": "LED warm-up drift (cold start, use time scale >= 10)",
               "steps": [(0, {"warmup_enabled": True, "led_percent": 60})]},
}
DEFAULT_CONTROLS = RigControls()


class VirtualRig:
    """State + physics of the simulated bench. Not thread-safe by itself (the service holds a lock)."""

    def __init__(self, controls: Optional[RigControls] = None, seed: Optional[int] = None):
        self.c = controls or RigControls()
        self.rng = random.Random(seed)
        self.thermal = 0.0
        self._last_ms: Optional[int] = None
        self._bump = False
        self.scenario: Optional[str] = None
        self._scn_start = 0
        self._scn_steps: List[Tuple[float, dict]] = []
        self._scn_idx = 0

    # ---------------------------------------------------------------- controls
    def set_controls(self, d: dict) -> dict:
        clean = validate_controls(d)
        for k, v in clean.items():
            setattr(self.c, k, v)
        return clean

    def controls_dict(self) -> dict:
        return asdict(self.c)

    def reset_defaults(self, keep_time_scale: bool = True) -> None:
        ts = self.c.time_scale
        self.c = RigControls()
        if keep_time_scale:
            self.c.time_scale = ts
        self.scenario, self._scn_steps = None, []

    def restart_warmup(self) -> None:
        self.thermal = 0.0

    def request_bump(self) -> None:
        self._bump = True

    # --------------------------------------------------------------- scenarios
    def start_scenario(self, name: str, now_ms: int) -> None:
        if name not in SCENARIOS:
            raise SimControlError("unknown scenario %r" % name)
        if name == "normal":
            self.reset_defaults()
        self.scenario, self._scn_start, self._scn_idx = name, now_ms, 0
        self._scn_steps = sorted(SCENARIOS[name]["steps"], key=lambda s: s[0])
        if name == "warmup":
            self.restart_warmup()

    def _apply_scenario(self, now_ms: int) -> None:
        if not self.scenario:
            return
        t = (now_ms - self._scn_start) / 1000.0
        while self._scn_idx < len(self._scn_steps) and self._scn_steps[self._scn_idx][0] <= t:
            self.set_controls(self._scn_steps[self._scn_idx][1])
            self._scn_idx += 1
        if self._scn_idx >= len(self._scn_steps) and self.scenario != "warmup":
            self.scenario = None                      # finished (controls stay as the script left them)

    def scenario_state(self) -> Optional[dict]:
        return {"name": self.scenario, "title": SCENARIOS[self.scenario]["title"]} if self.scenario else None

    # ----------------------------------------------------------------- physics
    def advance(self, now_ms: int) -> None:
        """Move the simulated clock to now_ms: scenario steps and LED thermal state."""
        dt = 0.0 if self._last_ms is None else max(0.0, (now_ms - self._last_ms) / 1000.0)
        self._last_ms = now_ms
        self._apply_scenario(now_ms)
        target = 1.0 if (self.c.led_percent > 0 and self.c.warmup_enabled) else 0.0
        self.thermal += (target - self.thermal) * (1.0 - math.exp(-dt / WARMUP_TAU_S))

    def head_temp_c(self) -> float:
        return self.c.room_temp_c + (WARMUP_TEMP_RISE_C * self.thermal if self.c.warmup_enabled else 0.0)

    def signal(self) -> float:
        c = self.c
        s = (c.led_percent / 100.0) * (REF_DISTANCE_CM / c.distance_cm) ** 2 * math.cos(math.radians(c.tilt_deg))
        s *= 1.0 if c.nd_window else 4.0
        if c.warmup_enabled:
            s *= 1.0 - WARMUP_DROP * self.thermal
        return s * (1.0 + TEMP_COEFF_PER_C * (self.head_temp_c() - 25.0))

    def _noisy(self, v: float) -> float:
        sigma = self.c.noise_pct / 100.0 * abs(v) + 2.0
        return v + self.rng.gauss(0.0, sigma)

    # ---------------------------------------------------------------- readings
    def light_reading(self, now_ms: int, gain_x: int, atime: int) -> LightReading:
        c = self.c
        if c.disconnect_light:
            return LightReading(t_ms=now_ms, status=SensorStatus.NOT_RESPONDING, gain_x=gain_x, atime=atime,
                                source=DataSource.SIMULATED)
        s, amb, full = self.signal(), c.ambient_counts, max_count_for(atime)
        vals = {}
        for ch in ("clear", "red", "green", "blue"):
            raw = BASE_COUNTS[ch] * s * gain_x + AMBIENT_SHARE[ch] * amb
            vals[ch] = float(round(min(full, max(0.0, self._noisy(raw)))))
        r = LightReading(t_ms=now_ms, status=SensorStatus.OK, gain_x=gain_x, atime=atime, source=DataSource.SIMULATED,
                         ambient_clear=(max(0.0, self._noisy(amb)) if c.report_ambient else -1.0), **vals)
        if c.invalid_mode != "none" and self.rng.random() * 100.0 < c.invalid_rate_pct:
            m = c.invalid_mode
            if m == "negative":
                r.blue = -50.0
            elif m == "nan":
                r.clear = float("nan")
            elif m == "inconsistent":
                r.clear = 40.0
            elif m == "wrong_config":
                r.gain_x = 4 if gain_x != 4 else 1
            elif m == "bus_error":
                r.status = SensorStatus.BUS_ERROR
        return r

    def imu_reading(self, now_ms: int) -> ImuReading:
        c = self.c
        if c.disconnect_imu:
            return ImuReading(t_ms=now_ms, status=SensorStatus.NOT_RESPONDING, source=DataSource.SIMULATED)
        t = math.radians(c.tilt_deg)
        n = lambda: self.rng.gauss(0.0, 0.003)
        r = ImuReading(t_ms=now_ms, status=SensorStatus.OK, ax=n(), ay=math.sin(t) + n(), az=math.cos(t) + n(),
                       source=DataSource.SIMULATED)
        if self._bump:
            r.az += 0.6
            self._bump = False
        return r

    def temp_reading(self, now_ms: int) -> TempReading:
        if self.c.disconnect_temp:
            return TempReading(t_ms=now_ms, status=SensorStatus.NOT_RESPONDING, source=DataSource.SIMULATED)
        return TempReading(t_ms=now_ms, status=SensorStatus.OK, temp_c=self.head_temp_c() + self.rng.gauss(0.0, 0.05),
                           source=DataSource.SIMULATED)


# ----------------------- simulated sensors: same interfaces as the real drivers
class SimLightSensor(LightSensor):
    source = DataSource.SIMULATED

    def __init__(self, rig: VirtualRig, gain_x: int = 1, atime: int = 219):
        self.rig, self.gain_x, self.atime = rig, gain_x, atime

    def configure(self, gain_x: int, atime: int) -> bool:
        self.gain_x, self.atime = gain_x, atime
        return True

    def read(self, now_ms: int) -> LightReading:
        return self.rig.light_reading(now_ms, self.gain_x, self.atime)


class SimImuSensor(ImuSensor):
    source = DataSource.SIMULATED

    def __init__(self, rig: VirtualRig):
        self.rig = rig

    def read(self, now_ms: int) -> ImuReading:
        return self.rig.imu_reading(now_ms)


class SimTempSensor(TempSensor):
    source = DataSource.SIMULATED

    def __init__(self, rig: VirtualRig):
        self.rig = rig

    def read(self, now_ms: int) -> TempReading:
        return self.rig.temp_reading(now_ms)
