"""User settings: validation, defaults and atomic persistence (JSON)."""
import json
import os
import tempfile
from dataclasses import dataclass, asdict, fields
from typing import List, Optional, Tuple


class SettingsError(ValueError):
    def __init__(self, problems: List[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Settings:
    sampling_interval_ms: int = 1000
    low_threshold: float = 30.0          # in the unit of the active profile (relative response by default)
    low_duration_s: int = 60
    tilt_limit_deg: float = 10.0
    tilt_hysteresis_deg: float = 2.0
    profile_id: str = "uncalibrated_relative"
    temp_comp: bool = False
    tilt_comp: bool = False
    imu_required: bool = True


# name -> (type, low, high)  (None = no bound)
_NUM = {"sampling_interval_ms": (int, 250, 10000), "low_threshold": (float, 0.0, 1e9),
        "low_duration_s": (int, 1, 3600), "tilt_limit_deg": (float, 1.0, 89.0),
        "tilt_hysteresis_deg": (float, 0.0, 30.0)}
_BOOL = ("temp_comp", "tilt_comp", "imu_required")


def validate(d: dict, base: Optional[Settings] = None) -> Settings:
    """Merge d over base (partial updates allowed) and validate. Raises SettingsError listing every problem."""
    cur = asdict(base or Settings())
    problems = []
    known = {f.name for f in fields(Settings)}
    for k, v in d.items():
        if k not in known:
            problems.append("unknown setting %r" % k)
            continue
        if k in _NUM:
            typ, lo, hi = _NUM[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                problems.append("%s must be a number" % k)
            elif typ is int and float(v) != int(v):
                problems.append("%s must be a whole number" % k)
            elif not (lo <= v <= hi):
                problems.append("%s must be between %s and %s" % (k, lo, hi))
            else:
                cur[k] = typ(v)
        elif k in _BOOL:
            if not isinstance(v, bool):
                problems.append("%s must be true or false" % k)
            else:
                cur[k] = v
        elif k == "profile_id":
            if not isinstance(v, str) or not v:
                problems.append("profile_id must be a non-empty string")
            else:
                cur[k] = v
    if "tilt_limit_deg" in cur and cur["tilt_hysteresis_deg"] >= cur["tilt_limit_deg"]:
        problems.append("tilt_hysteresis_deg must be smaller than tilt_limit_deg")
    if problems:
        raise SettingsError(problems)
    return Settings(**cur)


class SettingsStore:
    """Persists {"settings": {...}, "sim": {...}} atomically. A corrupt file never crashes the app."""

    def __init__(self, path: str):
        self.path = path

    def load(self) -> Tuple[Settings, dict, Optional[str]]:
        if not os.path.exists(self.path):
            return Settings(), {}, None
        try:
            with open(self.path) as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("top level must be an object")
            return validate(data.get("settings", {})), dict(data.get("sim", {})), None
        except (OSError, ValueError, SettingsError) as e:
            return Settings(), {}, "settings file %s could not be used (%s); defaults loaded" % (self.path, e)

    def save(self, settings: Settings, sim: dict) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(self.path)), suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"settings": asdict(settings), "sim": sim}, f, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
