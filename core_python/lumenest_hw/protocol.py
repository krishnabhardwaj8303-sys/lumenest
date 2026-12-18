"""LUMENEST/1 wire protocol: one JSON object per line, CRC-32 protected.

Line layout:   <compact JSON without its final '}'>,"crc":"xxxxxxxx"}      (CRC-32/zlib of everything before ',"crc"')
This is trivially producible on the ESP32 (snprintf the body, CRC the bytes, append the suffix) - see
firmware_device/lumenest_stream/lumenest_proto.h, which is verified against this module on the PC.

Frames device -> PC
  hello : {"t":"hello","proto":1,"fw":"...","board":"...","src":"REAL|SIMULATED","interval_ms":1000,"sensors":{"light":1,"imu":1,"temp":1}}
  data  : {"t":"data","seq":N,"ms":uptime_ms,"src":"REAL|SIMULATED",
           "light":{"status":"OK","clear":..,"red":..,"green":..,"blue":..,"gain":1,"atime":219,"amb":-1},
           "imu":{"status":"OK","ax":..,"ay":..,"az":..}, "temp":{"status":"OK","c":..}}
  err   : {"t":"err","code":"...","msg":"..."}
Commands PC -> device:  {"t":"cmd","cmd":"hello"|"ping"|"config","interval_ms":N}

Protocol-level rejection (frame dropped, counted by reason) covers malformed frames ONLY: not JSON, too long, bad CRC, wrong
types, non-finite numbers, unknown sensor status, replayed/non-increasing sequence number, source mismatch. A well-formed
frame carrying a physically odd value (negative counts, saturation ...) is NOT rejected here: the Phase-3 validation (A2) must
flag it, so that it shows up as INVALID / SATURATED instead of silently vanishing.
"""
import json
import math
import zlib
from dataclasses import dataclass, field
from typing import Optional

PROTO_VERSION = 1
MAX_LINE = 512
STATUS_NAMES = ("OK", "NOT_RESPONDING", "BUS_ERROR", "TIMEOUT")
SOURCES = ("REAL", "SIMULATED")
REJECT_REASONS = ("too_long", "bad_json", "bad_crc", "schema", "non_finite", "seq_replay", "source_mismatch", "unknown_type")


class ProtocolError(ValueError):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__("%s: %s" % (reason, detail) if detail else reason)
        self.reason, self.detail = reason, detail


def crc32_hex(body: str) -> str:
    return "%08x" % (zlib.crc32(body.encode("utf-8")) & 0xFFFFFFFF)


def encode(obj: dict) -> str:
    """Python-side frame/command encoder (used by the PC for commands and by the emulator)."""
    s = json.dumps(obj, separators=(",", ":"), allow_nan=False)
    if not s.endswith("}"):
        raise ValueError("frame must be a JSON object")
    body = s[:-1]
    return '%s,"crc":"%s"}' % (body, crc32_hex(body))


@dataclass
class Frame:
    kind: str
    raw: dict = field(default_factory=dict)
    seq: Optional[int] = None
    ms: Optional[int] = None
    src: Optional[str] = None
    light: Optional[dict] = None
    imu: Optional[dict] = None
    temp: Optional[dict] = None


def _reject_constant(name):
    raise ProtocolError("non_finite", name)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(d: dict, key: str, what: str) -> float:
    v = d.get(key)
    if not _is_num(v):
        raise ProtocolError("schema", "%s.%s must be a number" % (what, key))
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        raise ProtocolError("non_finite", "%s.%s" % (what, key))
    return float(v)


def _int(d: dict, key: str, what: str, lo: int, hi: int) -> int:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or not (lo <= v <= hi):
        raise ProtocolError("schema", "%s.%s must be an integer in %d..%d" % (what, key, lo, hi))
    return v


def _status(d: dict, what: str) -> str:
    s = d.get("status")
    if s not in STATUS_NAMES:
        raise ProtocolError("schema", "%s.status must be one of %s" % (what, "/".join(STATUS_NAMES)))
    return s


def parse_line(line: str, max_len: int = MAX_LINE) -> Frame:
    """Parse + validate one received line. Raises ProtocolError(reason)."""
    line = line.rstrip("\r\n")
    if len(line) > max_len:
        raise ProtocolError("too_long", "%d > %d" % (len(line), max_len))
    marker = ',"crc":"'
    i = line.rfind(marker)
    if i < 0 or not line.endswith('"}') or len(line) - i != len(marker) + 10:
        raise ProtocolError("bad_crc", "missing or malformed crc suffix")
    body, got = line[:i], line[i + len(marker):-2]
    if got != crc32_hex(body):
        raise ProtocolError("bad_crc", "expected %s" % crc32_hex(body))
    try:
        obj = json.loads(body + "}", parse_constant=_reject_constant)
    except ProtocolError:
        raise
    except (ValueError, RecursionError) as e:
        raise ProtocolError("bad_json", str(e)[:60])
    if not isinstance(obj, dict):
        raise ProtocolError("bad_json", "not an object")
    t = obj.get("t")
    if t == "hello":
        if obj.get("proto") != PROTO_VERSION:
            raise ProtocolError("schema", "unsupported protocol version %r" % (obj.get("proto"),))
        if obj.get("src") not in SOURCES:
            raise ProtocolError("schema", "hello.src must be REAL or SIMULATED")
        _int(obj, "interval_ms", "hello", 50, 60000)
        return Frame("hello", obj, src=obj["src"])
    if t == "err":
        return Frame("err", obj)
    if t == "pong":
        return Frame("pong", obj)
    if t != "data":
        raise ProtocolError("unknown_type", repr(t)[:30])
    f = Frame("data", obj, seq=_int(obj, "seq", "frame", 0, 2 ** 32 - 1), ms=_int(obj, "ms", "frame", 0, 2 ** 32 - 1))
    if obj.get("src") not in SOURCES:
        raise ProtocolError("schema", "frame.src must be REAL or SIMULATED")
    f.src = obj["src"]
    present = 0
    if "light" in obj:
        L = obj["light"]
        if not isinstance(L, dict):
            raise ProtocolError("schema", "light must be an object")
        st = _status(L, "light")
        f.light = {"status": st}
        if st == "OK":
            for k in ("clear", "red", "green", "blue"):
                f.light[k] = _num(L, k, "light")
            f.light["gain_x"] = _int(L, "gain", "light", 1, 64)
            f.light["atime"] = _int(L, "atime", "light", 0, 255)
            f.light["ambient_clear"] = _num(L, "amb", "light")
        present += 1
    if "imu" in obj:
        I = obj["imu"]
        if not isinstance(I, dict):
            raise ProtocolError("schema", "imu must be an object")
        st = _status(I, "imu"); f.imu = {"status": st}
        if st == "OK":
            for k in ("ax", "ay", "az"):
                f.imu[k] = _num(I, k, "imu")
        present += 1
    if "temp" in obj:
        T = obj["temp"]
        if not isinstance(T, dict):
            raise ProtocolError("schema", "temp must be an object")
        st = _status(T, "temp"); f.temp = {"status": st}
        if st == "OK":
            f.temp["temp_c"] = _num(T, "c", "temp")
        present += 1
    if present == 0:
        raise ProtocolError("schema", "data frame carries no sensor object")
    return f
