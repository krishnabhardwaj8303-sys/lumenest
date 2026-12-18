"""SIMULATED ESP32 firmware emulator. Speaks LUMENEST/1 over a LoopbackTransport (or a TCP socket via serve_tcp) and takes
its sensor values from the PC simulator's virtual rig. EVERYTHING it sends is labelled src=SIMULATED. It exists so the
bridge, the watchdog and the reconnection logic can be exercised without a board. It is NOT evidence about real hardware.

Fault injection: drop_pct, corrupt_pct (breaks the CRC), garbage_pct (not JSON), duplicate_pct (replayed seq), overlong_pct,
stalled (stops sending, link stays open), wrong_source (announces REAL), reboot() (sequence + uptime restart, new hello),
plus every simulator control (disconnect_light, saturation ...) through `rig`."""
import random
import socket
import threading
import time
from typing import Optional

from lumenest.types import SensorStatus
from lumenest_app.simulator import VirtualRig, SimLightSensor, SimImuSensor, SimTempSensor
from .protocol import encode, parse_line, ProtocolError

FAULT_KEYS = ("drop_pct", "corrupt_pct", "garbage_pct", "duplicate_pct", "overlong_pct", "stalled", "wrong_source", "silent_hello")


class EmulatedDevice:
    def __init__(self, link, rig: Optional[VirtualRig] = None, seed: int = 1, interval_ms: int = 1000, clock=time.monotonic):
        self.link, self.rig, self.clock = link, rig or VirtualRig(seed=seed), clock
        self.rng = random.Random(seed ^ 0x5EED)
        self.light, self.imu, self.temp = SimLightSensor(self.rig), SimImuSensor(self.rig), SimTempSensor(self.rig)
        self.interval_ms = interval_ms
        self.faults = {k: 0.0 for k in FAULT_KEYS}
        self.seq = 0; self.boot = clock(); self.next_due = None
        self.sent = self.dropped = 0; self.cmds = []; self.lock = threading.Lock()

    # ---------------------------------------------------------------- helpers
    def src(self) -> str:
        return "REAL" if self.faults["wrong_source"] else "SIMULATED"

    def uptime_ms(self) -> int:
        return int((self.clock() - self.boot) * 1000)

    def hello(self) -> str:
        return encode({"t": "hello", "proto": 1, "fw": "lumenest-emulator/0.6", "board": "EMULATOR", "src": self.src(),
                       "interval_ms": self.interval_ms, "sensors": {"light": 1, "imu": 1, "temp": 1}})

    def reboot(self):
        with self.lock:
            self.seq = 0; self.boot = self.clock(); self.next_due = None
        if self.link.is_open():
            self.link.write_line(self.hello())

    def set_fault(self, name: str, value):
        if name not in FAULT_KEYS:
            raise KeyError(name)
        self.faults[name] = float(value)

    # ---------------------------------------------------------------- protocol
    def handle_command(self, line: str):
        try:
            f = parse_line_cmd(line)
        except ProtocolError:
            return
        self.cmds.append(f)
        c = f.get("cmd")
        if c == "hello" and not self.faults["silent_hello"]:
            self.link.write_line(self.hello())
        elif c == "ping":
            self.link.write_line(encode({"t": "pong", "ms": self.uptime_ms()}))
        elif c == "config":
            v = f.get("interval_ms")
            if isinstance(v, int) and not isinstance(v, bool) and 250 <= v <= 10000:
                self.interval_ms = v
            else:
                self.link.write_line(encode({"t": "err", "code": "bad_config", "msg": "interval_ms must be 250..10000"}))

    def _st(self, s) -> str:
        return SensorStatus(int(s)).name

    def build_data(self) -> str:
        ms = self.uptime_ms(); self.rig.advance(ms)
        L, I, T = self.light.read(ms), self.imu.read(ms), self.temp.read(ms)
        obj = {"t": "data", "seq": self.seq, "ms": ms, "src": self.src()}
        obj["light"] = {"status": self._st(L.status)}
        if L.status == SensorStatus.OK:
            obj["light"].update(clear=round(L.clear), red=round(L.red), green=round(L.green), blue=round(L.blue),
                                gain=int(L.gain_x), atime=int(L.atime), amb=round(L.ambient_clear, 1))
        obj["imu"] = {"status": self._st(I.status)}
        if I.status == SensorStatus.OK:
            obj["imu"].update(ax=round(I.ax, 5), ay=round(I.ay, 5), az=round(I.az, 5))
        obj["temp"] = {"status": self._st(T.status)}
        if T.status == SensorStatus.OK:
            obj["temp"]["c"] = round(T.temp_c, 3)
        return encode(obj)

    def _roll(self, key) -> bool:
        return self.rng.random() * 100.0 < self.faults[key]

    def pump_commands(self):
        while self.link.is_open():
            try:
                line = self.link.readline(0.0)
            except Exception:
                return
            if line is None:
                return
            if isinstance(line, str):
                self.handle_command(line)

    def step(self):
        """Process pending commands and, if due, emit one frame (with faults applied). Returns the lines written."""
        self.pump_commands()
        now = self.clock()
        if self.next_due is None:
            self.next_due = now
        out = []
        if now < self.next_due or self.faults["stalled"] or not self.link.is_open():
            return out
        self.next_due += self.interval_ms / 1000.0
        if self.next_due < now - 1.0:
            self.next_due = now + self.interval_ms / 1000.0
        line = self.build_data(); self.seq += 1
        if self._roll("drop_pct"):
            self.dropped += 1; return out
        if self._roll("corrupt_pct"):
            i = line.index('"seq"') + 7; line = line[:i] + ("9" if line[i] != "9" else "8") + line[i + 1:]     # CRC no longer matches
        elif self._roll("garbage_pct"):
            line = "\x07\x00garbage{{" + line[:20]
        elif self._roll("overlong_pct"):
            line = line[:-2] + ',"pad":"' + "x" * 700 + '"}'
        out.append(line)
        if self._roll("duplicate_pct"):
            out.append(line)
        for l in out:
            self.link.write_line(l); self.sent += 1
        return out


def parse_line_cmd(line: str) -> dict:
    """Validate + parse a PC->device command line (CRC protected, same suffix format)."""
    import json
    from .protocol import crc32_hex
    line = line.rstrip("\r\n"); marker = ',"crc":"'; i = line.rfind(marker)
    if i < 0 or not line.endswith('"}') or line[i + len(marker):-2] != crc32_hex(line[:i]):
        raise ProtocolError("bad_crc")
    try:
        o = json.loads(line[:i] + "}")
    except ValueError:
        raise ProtocolError("bad_json")
    if not isinstance(o, dict) or o.get("t") != "cmd":
        raise ProtocolError("schema")
    return o


class EmulatorRunner(threading.Thread):
    """Runs an EmulatedDevice in real time (used by the dashboard's emulator mode)."""

    def __init__(self, dev: EmulatedDevice, period_s: float = 0.02):
        super().__init__(name="lumenest-emulator", daemon=True)
        self.dev, self.period, self._stop_evt = dev, period_s, threading.Event()

    def run(self):
        while not self._stop_evt.is_set():
            try:
                self.dev.step()
            except Exception:
                pass
            self._stop_evt.wait(self.period)

    def stop(self):
        self._stop_evt.set()


def serve_tcp(dev_factory, host="127.0.0.1", port=0):
    """Tiny TCP server that exposes an emulated device (used to test TcpTransport). Returns (server_socket, thread, port)."""
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind((host, port)); srv.listen(1); srv.settimeout(0.2)
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except (socket.timeout, OSError):
                continue
            c.settimeout(0.02)
            from .transport import LineBuffer
            lb = LineBuffer(); dev = dev_factory(_SockLink(c, lb))
            while not stop.is_set():
                try:
                    dev.step()
                    time.sleep(0.01)
                except (OSError, Exception):
                    break
            try: c.close()
            except OSError: pass
    t = threading.Thread(target=loop, daemon=True); t.start()
    return _TcpServer(srv, stop), t, srv.getsockname()[1]


class _TcpServer:
    def __init__(self, sock, stop): self.sock, self.stop_evt = sock, stop
    def close(self):
        self.stop_evt.set()
        try: self.sock.close()
        except OSError: pass


class _SockLink:
    def __init__(self, sock, lb): self.s, self.lb, self.q, self._open = sock, lb, [], True
    def is_open(self): return self._open
    def write_line(self, line): self.s.sendall((line + "\n").encode())
    def readline(self, timeout):
        if self.q: return self.q.pop(0)
        try:
            d = self.s.recv(512)
        except socket.timeout:
            return None
        except OSError:
            self._open = False; raise
        if not d:
            self._open = False; raise OSError("closed")
        self.q.extend(x for x in self.lb.feed(d) if x is not None)
        return self.q.pop(0) if self.q else None
