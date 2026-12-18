"""Hardware configuration (config/hardware.json): which transport to use and how patiently to reconnect.
The data SOURCE is deliberately not configurable here: it is fixed by the backend (--source) and checked against what the
device announces, so a configuration file can never turn simulated frames into REAL data."""
import json
import os
import re
import tempfile
from dataclasses import dataclass, asdict, fields

TRANSPORTS = ("none", "serial", "tcp", "http", "emulator")
PORT_RE = re.compile(r"^(COM[0-9]{1,3}|/dev/[A-Za-z0-9_./-]{1,60}|/dev/cu\.[A-Za-z0-9_.-]{1,60})$")
HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


class HardwareConfigError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class HardwareConfig:
    transport: str = "none"
    serial_port: str = ""
    baud: int = 115200
    tcp_host: str = ""
    tcp_port: int = 8266
    http_url: str = ""
    handshake_timeout_s: float = 3.0
    stall_timeout_s: float = 4.0
    reconnect_initial_s: float = 1.0
    reconnect_max_s: float = 30.0
    auto_connect: bool = True


def validate(d: dict) -> HardwareConfig:
    known = {f.name for f in fields(HardwareConfig)}
    probs = ["unknown field %r" % k for k in d if k not in known]
    base = asdict(HardwareConfig()); base.update({k: v for k, v in d.items() if k in known})

    def num(k, lo, hi, integer=False):
        v = base[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            probs.append("%s must be a number" % k); return
        if integer and int(v) != v:
            probs.append("%s must be an integer" % k)
        if not (lo <= v <= hi):
            probs.append("%s must be between %s and %s" % (k, lo, hi))
    if base["transport"] not in TRANSPORTS:
        probs.append("transport must be one of %s" % ", ".join(TRANSPORTS))
    num("baud", 1200, 2000000, True); num("tcp_port", 1, 65535, True); num("handshake_timeout_s", 0.5, 30)
    num("stall_timeout_s", 1.0, 120); num("reconnect_initial_s", 0.1, 60); num("reconnect_max_s", 0.1, 600)
    if not isinstance(base["auto_connect"], bool):
        probs.append("auto_connect must be true or false")
    if not probs and base["reconnect_max_s"] < base["reconnect_initial_s"]:
        probs.append("reconnect_max_s must be >= reconnect_initial_s")
    t = base["transport"]
    if t == "serial" and not PORT_RE.match(str(base["serial_port"])):
        probs.append("serial_port must look like COM5 or /dev/ttyUSB0")
    if t == "tcp" and not HOST_RE.match(str(base["tcp_host"])):
        probs.append("tcp_host is not a valid host name or address")
    if t == "http" and not re.match(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$", str(base["http_url"])):
        probs.append("http_url must look like http://192.168.4.1")
    if probs:
        raise HardwareConfigError(probs)
    for k in ("baud", "tcp_port"):
        base[k] = int(base[k])
    for k in ("handshake_timeout_s", "stall_timeout_s", "reconnect_initial_s", "reconnect_max_s"):
        base[k] = float(base[k])
    return HardwareConfig(**base)


def parse_device_spec(spec: str) -> dict:
    """'serial:COM5', 'serial:COM5@57600', 'tcp:192.168.4.1:8266', 'http://192.168.4.1', 'emulator'."""
    if spec == "emulator":
        return {"transport": "emulator"}
    if spec.startswith("serial:"):
        port, _, baud = spec[7:].partition("@")
        d = {"transport": "serial", "serial_port": port}
        if baud:
            try: d["baud"] = int(baud)
            except ValueError: raise HardwareConfigError(["baud in --device must be an integer"])
        return d
    if spec.startswith("tcp:"):
        host, _, port = spec[4:].rpartition(":")
        if not host or not port.isdigit():
            raise HardwareConfigError(["tcp device must look like tcp:HOST:PORT"])
        return {"transport": "tcp", "tcp_host": host, "tcp_port": int(port)}
    if spec.startswith("http://") or spec.startswith("https://"):
        return {"transport": "http", "http_url": spec}
    raise HardwareConfigError(["unknown --device %r (use serial:COM5, tcp:HOST:PORT, http://HOST or emulator)" % spec])


class HardwareConfigStore:
    def __init__(self, path: str, device_spec=None):
        self.path, self.warning = path, None
        self.cfg = HardwareConfig()
        try:
            if os.path.exists(path):
                self.cfg = validate(json.load(open(path)))
        except (ValueError, OSError) as e:
            self.warning = "hardware config %s ignored (%s); using defaults" % (os.path.basename(path), e)
        if device_spec:
            d = asdict(self.cfg); d.update(parse_device_spec(device_spec)); self.cfg = validate(d)

    def update(self, d: dict) -> HardwareConfig:
        cur = asdict(self.cfg); cur.update(d)
        new = validate(cur)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path) or ".", suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(asdict(new), f, indent=1)
        os.replace(tmp, self.path)
        self.cfg = new
        return new
