// Lumenest core - shared types. Numeric codes MUST match core_python/lumenest/types.py.
// Design limits for ESP32: no heap, no exceptions, no RTTI, fixed-size arrays only.
#pragma once
#include <stdint.h>
#include <math.h>

namespace lumenest {

// double by default (ESP32 handles it fine at the 1-50 Hz rates used here and it keeps the
// C++ core bit-comparable with the Python reference). Define LUMENEST_USE_FLOAT to save RAM;
// the golden vectors have NOT been verified for that build.
#ifdef LUMENEST_USE_FLOAT
typedef float real_t;
#else
typedef double real_t;
#endif

enum DataSource : uint8_t { SRC_SIMULATED = 0, SRC_REAL = 1 };
enum SensorStatus : uint8_t { SS_OK = 0, SS_NOT_RESPONDING = 1, SS_BUS_ERROR = 2, SS_TIMEOUT = 3 };
enum ChannelState : uint8_t { CH_UNKNOWN = 0, CH_OK = 1, CH_DEGRADED = 2, CH_DISCONNECTED = 3, CH_STALE = 4 };
enum Validity : uint8_t { V_VALID = 0, V_SENSOR_FAULT = 1, V_SATURATED = 2, V_IMPLAUSIBLE = 3, V_AMBIENT = 4 };

enum : uint8_t {
  R_STATUS = 1, R_SATURATED = 2, R_RANGE = 4, R_CHANNEL_RATIO = 8,
  R_CONFIG_MISMATCH = 16, R_AMBIENT_FRACTION = 32, R_BG_RATIO = 64
};

enum TiltState : uint8_t { TILT_OK = 0, TILT_OUT_OF_RANGE = 1, TILT_UNRELIABLE = 2, TILT_FAULT = 3 };
enum Unit : uint8_t { UNIT_NONE = 0, UNIT_RELATIVE = 1, UNIT_PHYSICAL = 2 };
enum CompStatus : uint8_t { COMP_OFF = 0, COMP_APPLIED = 1, COMP_NO_MODEL = 2, COMP_NOT_VALIDATED = 3, COMP_UNAVAILABLE = 4 };
enum SessionState : uint8_t { SESSION_IDLE = 0, SESSION_RUNNING = 1, SESSION_STOPPED = 2 };
enum DoseResult : uint8_t { DOSE_ACCEPTED = 0, DOSE_IGNORED_NOT_RUNNING = 1, DOSE_REJECTED_NONMONOTONIC = 2, DOSE_REJECTED_UNIT_MISMATCH = 3 };
enum AlertState : uint8_t {
  ALERT_INITIALIZING = 0, ALERT_NORMAL = 1, ALERT_LOW_IRRADIANCE = 2, ALERT_REPOSITION = 3,
  ALERT_INVALID = 4, ALERT_SATURATED = 5, ALERT_SENSOR_FAULT = 6
};
enum BuzzerPattern : uint8_t { BUZ_NONE = 0, BUZ_LOW = 1, BUZ_INVALID_POSITION = 2, BUZ_SENSOR_FAILURE = 3 };
enum EventKind : uint8_t { EV_STATE_CHANGE = 0, EV_ACK = 1 };

struct LightReading {
  uint32_t t_ms = 0;
  uint8_t status = SS_OK;
  real_t clear = 0, red = 0, green = 0, blue = 0;
  uint8_t gain_x = 1;
  uint8_t atime = 219;
  real_t ambient_clear = -1;   // < 0: not measured
  uint8_t source = SRC_SIMULATED;
};
struct ImuReading {
  uint32_t t_ms = 0;
  uint8_t status = SS_OK;
  real_t ax = 0, ay = 0, az = 1;
  uint8_t source = SRC_SIMULATED;
};
struct TempReading {
  uint32_t t_ms = 0;
  uint8_t status = SS_OK;
  real_t temp_c = 25;
  uint8_t source = SRC_SIMULATED;
};

// uint32 millisecond difference with wrap-around (same as Python elapsed_ms()).
inline uint32_t elapsed_ms(uint32_t prev, uint32_t cur) { return cur - prev; }

static const real_t kPi = 3.141592653589793;

}  // namespace lumenest
