"""Transports for the LUMENEST/1 line protocol. A transport only moves lines; it knows nothing about meaning.

SerialTransport  - USB serial (pyserial, optional dependency)         UNTESTED ON HARDWARE
TcpTransport     - raw TCP socket to the ESP32 (WiFi)                  tested against a local socket server
HttpPollTransport- polls GET <base>/api/raw (ESP32 REST)               tested against a local HTTP server
LoopbackTransport- in-memory pair (tests, emulator)
"""
import queue
import socket
import threading
import time
import urllib.error
import urllib.request
from typing import Optional

from .protocol import MAX_LINE


class TransportError(IOError):
    pass


class LineTooLong(Exception):
    pass


class LineBuffer:
    """Splits a byte stream into lines. Over-long lines are discarded up to the next newline and reported."""

    def __init__(self, max_len: int = MAX_LINE * 2):
        self.max_len, self.buf, self.dropping = max_len, bytearray(), False
        self.overflows = 0

    def feed(self, data: bytes):
        out = []
        for b in data:
            if b == 0x0A:
                if self.dropping:
                    self.dropping = False; out.append(None)            # None = an over-long line was discarded
                else:
                    out.append(self.buf.decode("utf-8", errors="replace").rstrip("\r"))
                self.buf.clear()
            elif not self.dropping:
                self.buf.append(b)
                if len(self.buf) > self.max_len:
                    self.dropping = True; self.overflows += 1; self.buf.clear()
        return out


class Transport:
    description = "abstract"

    def open(self): raise NotImplementedError
    def close(self): raise NotImplementedError
    def is_open(self) -> bool: raise NotImplementedError
    def write_line(self, line: str): raise NotImplementedError

    def readline(self, timeout: float):
        """Next line (str), or None on timeout, or the object LineTooLong() for a discarded over-long line.
        Raises TransportError if the link is gone."""
        raise NotImplementedError


# --------------------------------------------------------------------------- serial
def list_serial_ports():
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return [{"device": p.device, "description": p.description} for p in list_ports.comports()]


class SerialTransport(Transport):
    """UNTESTED ON HARDWARE (only the line splitting is unit-tested)."""

    def __init__(self, port: str, baud: int = 115200):
        self.port, self.baud, self._s, self._lb, self._pending = port, baud, None, LineBuffer(), []
        self.description = "serial %s @ %d" % (port, baud)

    def open(self):
        try:
            import serial
        except ImportError:
            raise TransportError("pyserial is not installed (python -m pip install pyserial)")
        try:
            self._s = serial.Serial(self.port, self.baud, timeout=0.1, write_timeout=1.0)
        except Exception as e:                                 # serial.SerialException, OSError ...
            raise TransportError("cannot open %s: %s" % (self.port, e))

    def close(self):
        s, self._s = self._s, None
        if s is not None:
            try: s.close()
            except Exception: pass

    def is_open(self): return self._s is not None

    def write_line(self, line):
        if not self._s: raise TransportError("serial port not open")
        try: self._s.write((line + "\n").encode())
        except Exception as e: raise TransportError("serial write failed: %s" % e)

    def readline(self, timeout):
        end = time.monotonic() + timeout
        while True:
            if self._pending:
                x = self._pending.pop(0); return LineTooLong() if x is None else x
            if not self._s: raise TransportError("serial port not open")
            try:
                data = self._s.read(256)
            except Exception as e:                             # unplugged USB cable raises here
                raise TransportError("serial read failed: %s" % e)
            if data:
                self._pending.extend(self._lb.feed(data)); continue
            if time.monotonic() >= end:
                return None


class TcpTransport(Transport):
    def __init__(self, host: str, port: int, connect_timeout: float = 3.0):
        self.host, self.port, self.ct, self._sock, self._lb, self._pending = host, port, connect_timeout, None, LineBuffer(), []
        self.description = "tcp %s:%d" % (host, port)

    def open(self):
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=self.ct)
        except OSError as e:
            raise TransportError("cannot connect to %s:%d: %s" % (self.host, self.port, e))

    def close(self):
        s, self._sock = self._sock, None
        if s is not None:
            try: s.close()
            except OSError: pass

    def is_open(self): return self._sock is not None

    def write_line(self, line):
        if not self._sock: raise TransportError("socket closed")
        try: self._sock.sendall((line + "\n").encode())
        except OSError as e: raise TransportError("send failed: %s" % e)

    def readline(self, timeout):
        if self._pending:
            x = self._pending.pop(0); return LineTooLong() if x is None else x
        if not self._sock: raise TransportError("socket closed")
        self._sock.settimeout(max(0.01, timeout))
        try:
            data = self._sock.recv(1024)
        except socket.timeout:
            return None
        except OSError as e:
            raise TransportError("receive failed: %s" % e)
        if data == b"":
            raise TransportError("connection closed by the device")
        self._pending.extend(self._lb.feed(data))
        return self.readline(0.0) if self._pending else None


class HttpPollTransport(Transport):
    """ESP32 REST mode: GET <base>/api/raw returns the newest data frame line; GET <base>/api/health returns a hello line.
    Commands are POSTed to <base>/api/cmd (best effort)."""

    def __init__(self, base_url: str, poll_interval_s: float = 0.5, timeout_s: float = 2.0):
        self.base, self.poll, self.timeout, self._open, self._last = base_url.rstrip("/"), poll_interval_s, timeout_s, False, 0.0
        self._queue = []
        self.description = "http %s" % self.base

    def _get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=self.timeout) as r:
                return r.read(MAX_LINE * 4).decode("utf-8", errors="replace").strip()
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise TransportError("HTTP request to %s%s failed: %s" % (self.base, path, e))

    def open(self):
        self._queue = [self._get("/api/health")]; self._open = True

    def close(self): self._open = False
    def is_open(self): return self._open

    def write_line(self, line):
        if not self._open: raise TransportError("not open")
        try:
            req = urllib.request.Request(self.base + "/api/cmd", data=line.encode(), method="POST")
            urllib.request.urlopen(req, timeout=self.timeout).read()
        except (urllib.error.URLError, OSError, ValueError):
            pass                                              # commands are optional over HTTP

    def readline(self, timeout):
        if not self._open: raise TransportError("not open")
        if self._queue: return self._queue.pop(0)
        wait = self._last + self.poll - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, timeout))
            if wait > timeout: return None
        self._last = time.monotonic()
        return self._get("/api/raw")


class LoopbackTransport(Transport):
    """One end of an in-memory link. Create with loopback_pair()."""

    def __init__(self, rx: "queue.Queue", tx: "queue.Queue", name: str):
        self.rx, self.tx, self._open, self.description = rx, tx, False, name
        self.peer_open = True

    def open(self):
        self._open = True

    def close(self):
        self._open = False

    def is_open(self): return self._open

    def write_line(self, line):
        if not self._open: raise TransportError("loopback closed")
        self.tx.put(line)

    def readline(self, timeout):
        if not self._open: raise TransportError("loopback closed")
        try:
            x = self.rx.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None
        if x is LineTooLong or isinstance(x, LineTooLong):
            return x
        if x == "__EOF__":
            self._open = False
            raise TransportError("peer closed the link")
        return x


def loopback_pair():
    a, b = queue.Queue(), queue.Queue()
    return LoopbackTransport(a, b, "loopback-host"), LoopbackTransport(b, a, "loopback-device")
