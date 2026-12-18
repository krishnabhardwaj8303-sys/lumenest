"""Shared types, enums and numeric codes for Lumenest.

The integer codes below are part of the PC <-> ESP32 API contract. The C++
core (firmware/lumenest_core/src/lumenest_types.h) uses the SAME values and
the golden test vectors in conformance/vectors/ rely on them.
"""
from dataclasses import dataclass
from enum import IntEnum

# ---------------------------------------------------------------- data source
class DataSource(IntEnum):
    """Every sample/dataset is tagged. SIMULATED data must never be mixed with REAL."""
    SIMULATED = 0
    REAL = 1

# --------------------------------------------------------------- sensor level
class SensorStatus(IntEnum):
    OK = 0
    NOT_RESPONDING = 1   # no I2C ACK / device missing
    BUS_ERROR = 2        # I2C transaction failed
    TIMEOUT = 3          # data not ready / stale

class ChannelState(IntEnum):
    UNKNOWN = 0
    OK = 1
    DEGRADED = 2         # some consecutive failures, below disconnect limit
    DISCONNECTED = 3     # failures >= limit
    STALE = 4            # reads succeeded before, but nothing fresh for too long

# ----------------------------------------------------------------- validation
class Validity(IntEnum):
    VALID = 0
    SENSOR_FAULT = 1
    SATURATED = 2
    IMPLAUSIBLE = 3
    AMBIENT_CONTAMINATED = 4

# reason bits (a sample can carry several)
R_STATUS = 1            # sensor status != OK
R_SATURATED = 2         # channel at/above saturation limit
R_RANGE = 4             # negative / NaN / above 16-bit maximum
R_CHANNEL_RATIO = 8     # clear channel inconsistent with R/G/B
R_CONFIG_MISMATCH = 16  # reported gain/ATIME differ from the fixed configuration
R_AMBIENT_FRACTION = 32 # ambient share of clear counts too high
R_BG_RATIO = 64         # blue/green ratio outside screening window

# ----------------------------------------------------------------------- tilt
class TiltState(IntEnum):
    OK = 0
    OUT_OF_RANGE = 1     # head tilted beyond the configured limit -> REPOSITION
    UNRELIABLE = 2       # |a| not ~1 g (head moving / bumped) -> INVALID
    FAULT = 3            # IMU not responding

# ----------------------------------------------------------- calibration/unit
class Unit(IntEnum):
    RELATIVE = 1         # relative response, arbitrary units
    PHYSICAL = 2         # uW/cm2/nm, only with real reference calibration

class CompStatus(IntEnum):
    OFF = 0
    APPLIED = 1
    NO_MODEL = 2
    NOT_VALIDATED = 3
    UNAVAILABLE = 4      # temp sensor unusable / tilt state not OK

# ---------------------------------------------------------------------- dose
class SessionState(IntEnum):
    IDLE = 0
    RUNNING = 1
    STOPPED = 2

class DoseResult(IntEnum):
    ACCEPTED = 0
    IGNORED_NOT_RUNNING = 1
    REJECTED_NONMONOTONIC = 2
    REJECTED_UNIT_MISMATCH = 3

# -------------------------------------------------------------------- alerts
class AlertState(IntEnum):
    INITIALIZING = 0
    NORMAL = 1
    LOW_IRRADIANCE = 2
    REPOSITION = 3
    INVALID = 4
    SATURATED = 5
    SENSOR_FAULT = 6

# Strict priority, highest first (condition 2 of the approved Phase-3 brief)
ALERT_PRIORITY = (
    AlertState.SENSOR_FAULT,
    AlertState.SATURATED,
    AlertState.INVALID,
    AlertState.REPOSITION,
    AlertState.LOW_IRRADIANCE,
    AlertState.NORMAL,
)

class BuzzerPattern(IntEnum):
    NONE = 0
    LOW = 1
    INVALID_POSITION = 2
    SENSOR_FAILURE = 3

EVENT_STATE_CHANGE = 0
EVENT_ACK = 1

# ------------------------------------------------------------------ readings
@dataclass
class LightReading:
    """One APDS-9960 RGBC measurement plus the configuration it was taken with."""
    t_ms: int
    status: int = SensorStatus.OK
    clear: float = 0.0
    red: float = 0.0
    green: float = 0.0
    blue: float = 0.0
    gain_x: int = 1          # 1, 4, 16 or 64
    atime: int = 219         # APDS-9960 ATIME register (integration = (256-ATIME)*2.78 ms)
    ambient_clear: float = -1.0   # < 0 means "ambient not measured"
    source: int = DataSource.SIMULATED

@dataclass
class ImuReading:
    t_ms: int
    status: int = SensorStatus.OK
    ax: float = 0.0          # accelerometer, in g
    ay: float = 0.0
    az: float = 1.0
    source: int = DataSource.SIMULATED

@dataclass
class TempReading:
    t_ms: int
    status: int = SensorStatus.OK
    temp_c: float = 25.0
    source: int = DataSource.SIMULATED

U32 = 0xFFFFFFFF

def elapsed_ms(prev_ms: int, cur_ms: int) -> int:
    """uint32 millisecond difference with wrap-around (same as C++ unsigned subtraction)."""
    return (cur_ms - prev_ms) & U32
