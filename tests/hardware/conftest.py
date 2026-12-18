import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "core_python"))
import pytest
from helpers import make_service, Client, ROOT
from lumenest.types import DataSource
from lumenest_app.server import DashboardServer
from lumenest_hw.bridge import HardwareBridge
from lumenest_hw.protocol import encode
from lumenest_hw.transport import Transport, TransportError


class FakeClock:
    def __init__(self, t=100.0): self.t = t
    def __call__(self): return self.t
    def advance(self, dt): self.t += dt; return self.t


class FakeTransport(Transport):
    description = "fake"
    def __init__(self, lines=None, fail_open=None):
        self.lines, self.written, self._open, self.fail_open, self.raise_on_read = list(lines or []), [], False, fail_open, None
    def open(self):
        if self.fail_open: raise TransportError(self.fail_open)
        self._open = True
    def close(self): self._open = False
    def is_open(self): return self._open
    def write_line(self, line):
        if not self._open: raise TransportError("closed")
        self.written.append(line)
    def readline(self, timeout):
        if self.raise_on_read: raise TransportError(self.raise_on_read)
        return self.lines.pop(0) if self.lines else None


def hello(src="SIMULATED", proto=1, interval=1000):
    return encode({"t": "hello", "proto": proto, "fw": "t", "board": "T", "src": src, "interval_ms": interval, "sensors": {"light": 1, "imu": 1, "temp": 1}})


def data(seq, ms=None, src="SIMULATED", clear=20000, red=800, green=3000, blue=14000, light="OK", imu="OK", temp="OK", tilt=(0.0, 0.0, 1.0), c=25.0):
    o = {"t": "data", "seq": seq, "ms": seq * 1000 if ms is None else ms, "src": src}
    o["light"] = {"status": light}
    if light == "OK": o["light"].update(clear=clear, red=red, green=green, blue=blue, gain=1, atime=219, amb=-1)
    o["imu"] = {"status": imu}
    if imu == "OK": o["imu"].update(ax=tilt[0], ay=tilt[1], az=tilt[2])
    o["temp"] = {"status": temp}
    if temp == "OK": o["temp"]["c"] = c
    return encode(o)


class Rig:
    """service (device mode) + bridge on a fake clock; drive it with feed()/idle()."""
    def __init__(self, tmp_path, source=DataSource.SIMULATED, transport="tcp:localhost:1", **cfg):
        self.svc = make_service(tmp_path, source, "device", device=transport, hardware_config_path=str(tmp_path / "hw.json"))
        if cfg: self.svc.bridge.store.update(cfg)
        self.clock = FakeClock()
        self.fake = FakeTransport()
        self.br = HardwareBridge(self.svc, self.svc.bridge.store, clock=self.clock, transport_factory=lambda c: self.fake)
        self.svc.bridge = self.br
        self.br._connect(self.clock())
    def handshake(self, src="SIMULATED"):
        return self.br.process_line(hello(src), self.clock())
    def feed(self, line, dt=1.0):
        self.clock.advance(dt); out = self.br.process_line(line, self.clock()); self.br.housekeeping(self.clock()); return out
    def idle(self, dt):
        self.clock.advance(dt); self.br.housekeeping(self.clock())
    def alert(self): return self.svc.state()["alert"]["state_name"]
    def dose(self): return self.svc.state()["dose"]


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path); yield r; r.svc.stop()


@pytest.fixture
def web(tmp_path):
    s = make_service(tmp_path, DataSource.SIMULATED, "device", device="emulator", hardware_config_path=str(tmp_path / "hw.json"))
    srv = DashboardServer(s, port=0); srv.start(); s.start()
    yield s, Client(srv.port), srv
    srv.shutdown(); s.stop()


@pytest.fixture
def plainweb(tmp_path):
    s = make_service(tmp_path); srv = DashboardServer(s, port=0); srv.start()
    yield s, Client(srv.port), srv
    srv.shutdown(); s.stop()
