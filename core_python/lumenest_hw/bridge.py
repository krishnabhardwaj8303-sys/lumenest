"""HardwareBridge: connects the PC backend (Phase-3 engine inside LumenestService) to a LUMENEST/1 device.

States: DISCONNECTED -> HANDSHAKE -> STREAMING -> (STALLED | DISCONNECTED) -> reconnect with exponential back-off;
        REFUSED = the device announced / sent the wrong data source or protocol: never retried automatically.
Frame-driven: every accepted data frame updates the feed and triggers ONE engine tick stamped with the bridge's own monotonic
clock (device uptime is kept only for diagnostics, so a rebooting device cannot rewind engine time). When frames stop, the
bridge keeps ticking at the sampling interval with aged-out data, so the engine reports TIMEOUT -> SENSOR_FAULT and the
dose integrator pauses exactly as it does for any other sensor outage (Phase-3 rules, nothing re-implemented here).
NEVER holds its own lock while calling into the service (the service calls status() under its lock)."""
import collections
import datetime
import threading
import time
from typing import Optional

from lumenest.types import DataSource, SensorStatus
from .config import HardwareConfigStore, HardwareConfigError
from .protocol import parse_line, ProtocolError, encode, REJECT_REASONS
from .transport import (Transport, TransportError, LineTooLong, SerialTransport, TcpTransport, HttpPollTransport,
                        loopback_pair, list_serial_ports)

DISCONNECTED, HANDSHAKE, STREAMING, STALLED, REFUSED, STOPPED = "DISCONNECTED", "HANDSHAKE", "STREAMING", "STALLED", "REFUSED", "STOPPED"


def _utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _printable(s: str, n: int = 60) -> str:
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in s[:n])


class HardwareBridge:
    def __init__(self, service, store: HardwareConfigStore, clock=time.monotonic, transport_factory=None):
        self.svc, self.store, self.clock = service, store, clock
        if service.feed is not None:
            service.feed.clock = clock                       # one time base for feed ageing and the watchdog
        self.transport_factory = transport_factory          # tests: callable(cfg) -> Transport (overrides the real ones)
        self.lock = threading.Lock()
        self.state = DISCONNECTED
        self.enabled = store.cfg.transport != "none" and store.cfg.auto_connect
        self.transport: Optional[Transport] = None
        self.emulator = None; self._emu_runner = None; self._emu_rig = None; self._emu_faults = {}
        self.device = {}; self.last_error = store.warning or ""
        self.t0 = clock(); self.last_engine_ms = -1
        self.last_frame_t = None; self.last_tick_t = None; self.last_seq = None; self.last_dev_ms = None
        self.next_attempt = self.t0; self.attempts = 0; self.handshake_deadline = 0.0
        self.counters = collections.Counter(); self.rejected = collections.Counter()
        self.rejects = collections.deque(maxlen=50); self.events = collections.deque(maxlen=100)
        self.frame_times = collections.deque(maxlen=20)
        self.bad_source_run = 0; self.expect_restart = False
        self._thread = None; self._stop = threading.Event()
        self._event("info", "bridge created (transport=%s, source=%s)" % (store.cfg.transport, service.source.name))

    # ------------------------------------------------------------------ logging
    def _event(self, level, msg):
        with self.lock:
            self.events.append({"t_utc": _utc(), "level": level, "msg": msg})

    def _reject(self, reason, line=""):
        with self.lock:
            self.rejected[reason] += 1
            self.rejects.append({"t_utc": _utc(), "reason": reason, "sample": _printable(line if isinstance(line, str) else "")})

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear(); self.state = DISCONNECTED if self.state == STOPPED else self.state
        self._thread = threading.Thread(target=self._loop, name="lumenest-bridge", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._close_transport("bridge stopped")
        self.state = STOPPED

    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def connect(self):
        """Manual connect / retry (also clears REFUSED)."""
        self.enabled = True; self.attempts = 0; self.next_attempt = self.clock()
        if self.state in (REFUSED, STALLED, STOPPED):
            self.state = DISCONNECTED
        self._event("info", "connect requested")

    def disconnect(self):
        self.enabled = False
        self._close_transport("disconnect requested")
        self.state = DISCONNECTED
        self._event("info", "disconnect requested; automatic reconnection paused")

    def set_interval(self, ms: int):
        if self.transport and self.state == STREAMING and 250 <= ms <= 10000:
            try: self.transport.write_line(encode({"t": "cmd", "cmd": "config", "interval_ms": int(ms)}))
            except TransportError as e: self._link_lost("write failed: %s" % e)

    # ------------------------------------------------------------------ transports
    def _make_transport(self) -> Transport:
        cfg = self.store.cfg
        if self.transport_factory:
            return self.transport_factory(cfg)
        if cfg.transport == "serial":
            return SerialTransport(cfg.serial_port, cfg.baud)
        if cfg.transport == "tcp":
            return TcpTransport(cfg.tcp_host, cfg.tcp_port)
        if cfg.transport == "http":
            return HttpPollTransport(cfg.http_url)
        if cfg.transport == "emulator":
            if self.svc.source != DataSource.SIMULATED:
                raise TransportError("the emulator only produces SIMULATED data; it cannot feed a REAL backend")
            from .emulator import EmulatedDevice, EmulatorRunner
            from lumenest_app.simulator import VirtualRig
            host, dev_end = loopback_pair(); dev_end.open()
            if self._emu_rig is None:
                self._emu_rig = VirtualRig(seed=7)
            self.emulator = EmulatedDevice(dev_end, rig=self._emu_rig, interval_ms=self.svc.interval_ms)
            self.emulator.boot = self.clock()
            for k, v in self._emu_faults.items():
                self.emulator.faults[k] = v
            self._emu_runner = EmulatorRunner(self.emulator); self._emu_runner.start()
            return host
        raise TransportError("no transport configured (hardware.json transport=none)")

    def _close_transport(self, why=""):
        t, self.transport = self.transport, None
        if t is not None:
            try: t.close()
            except Exception: pass
        if self._emu_runner is not None:
            self._emu_runner.stop(); self._emu_runner = None
        if why:
            self._event("info", "link closed: " + why)

    def _link_lost(self, why):
        self._close_transport()
        with self.lock:
            self.counters["link_lost"] += 1
        self.last_error = why
        self._event("warn", "link lost: " + why)
        self._schedule_retry(self.clock(), DISCONNECTED)

    def _schedule_retry(self, now, state):
        cfg = self.store.cfg
        delay = min(cfg.reconnect_max_s, cfg.reconnect_initial_s * (2 ** min(self.attempts, 16)))
        self.attempts += 1; self.next_attempt = now + delay; self.state = state

    def _connect(self, now):
        cfg = self.store.cfg
        if cfg.transport == "none" and not self.transport_factory:
            self.enabled = False; self.last_error = "no hardware transport configured"
            return
        try:
            t = self._make_transport(); t.open()
        except TransportError as e:
            self.last_error = str(e); self._event("warn", "connect failed: %s" % e)
            if "cannot feed a REAL backend" in str(e):
                self.state = REFUSED; self.enabled = False; return
            self._schedule_retry(now, DISCONNECTED); self.counters["connect_failures"] += 1; return
        self.transport = t; self.state = HANDSHAKE; self.handshake_deadline = now + cfg.handshake_timeout_s
        self.last_seq = None; self.device = {}; self.bad_source_run = 0
        self.counters["connects"] += 1
        self._event("info", "opened %s; waiting for hello" % t.description)
        try:
            t.write_line(encode({"t": "cmd", "cmd": "hello"}))
            iv = self.svc.interval_ms
            if 250 <= iv <= 10000:
                t.write_line(encode({"t": "cmd", "cmd": "config", "interval_ms": iv}))
        except TransportError as e:
            self._link_lost("write failed: %s" % e)

    # ------------------------------------------------------------------ frame handling (public: unit-testable)
    def _engine_ms(self, now) -> int:
        ms = int((now - self.t0) * 1000)
        if ms <= self.last_engine_ms:
            ms = self.last_engine_ms + 1
        self.last_engine_ms = ms
        return ms

    def _tick(self, now, fresh: bool = True):
        """fresh=False: no new frame is behind this tick (watchdog); the feed is expired so the engine sees TIMEOUT readings
        instead of re-using an old sample (which would add phantom dose)."""
        if not fresh:
            self.svc.feed.expire()
        try:
            self.svc.tick(self._engine_ms(now))
        except Exception as e:                                         # keep the bridge alive, surface the problem
            self.svc.last_error = "%s: %s" % (type(e).__name__, e)
        self.last_tick_t = now

    def process_line(self, line, now: Optional[float] = None) -> str:
        """Handle one received line. Returns a short outcome word (accepted / rejected:<reason> / hello / ...)."""
        now = self.clock() if now is None else now
        if isinstance(line, LineTooLong):
            self._reject("too_long", ""); return "rejected:too_long"
        try:
            f = parse_line(line)
        except ProtocolError as e:
            self._reject(e.reason, line); return "rejected:" + e.reason
        expect = self.svc.source.name
        if f.kind == "hello":
            if f.src != expect:
                return self._refuse("device announces src=%s but this backend is %s" % (f.src, expect))
            self.device = {"fw": f.raw.get("fw", ""), "board": f.raw.get("board", ""), "src": f.src, "interval_ms": f.raw.get("interval_ms"),
                           "sensors": f.raw.get("sensors", {})}
            if self.state == STREAMING:
                self.expect_restart = True                             # hello while streaming = the device (re)booted
            if self.state == HANDSHAKE:
                self.state = STREAMING; self.last_frame_t = now
                self._event("info", "handshake ok: %s (%s)" % (self.device["fw"], self.device["board"]))
            return "hello"
        if f.kind in ("pong", "err"):
            if f.kind == "err":
                self._event("warn", "device error: %s" % _printable(str(f.raw.get("msg", f.raw.get("code", ""))), 80))
            return f.kind
        if self.state != STREAMING:
            with self.lock: self.counters["pre_handshake"] += 1
            return "ignored:no_handshake"
        if f.src != expect:
            self.bad_source_run += 1; self._reject("source_mismatch", line)
            if self.bad_source_run >= 3:
                return self._refuse("device keeps sending src=%s frames to a %s backend" % (f.src, expect))
            return "rejected:source_mismatch"
        self.bad_source_run = 0
        if self.last_seq is not None and f.seq <= self.last_seq:
            restart = f.seq == 0 or self.expect_restart               # a reboot starts at 0, or announced itself with a new hello
            if restart and f.ms < (self.last_dev_ms or 0):             # and its uptime went back
                with self.lock: self.counters["device_reboots"] += 1
                self._event("warn", "device reboot detected (sequence restarted)")
            else:
                self._reject("seq_replay", line); return "rejected:seq_replay"
        elif self.last_seq is not None and f.seq > self.last_seq + 1:
            with self.lock: self.counters["frames_lost"] += f.seq - self.last_seq - 1
        self.last_seq, self.last_dev_ms, self.last_frame_t = f.seq, f.ms, now
        self.expect_restart = False
        with self.lock:
            self.counters["frames_ok"] += 1; self.frame_times.append(now)
        iv = self.svc.interval_ms / 1000.0
        if self.last_tick_t is not None and now - self.last_tick_t < 0.5 * iv:
            with self.lock: self.counters["frames_decimated"] += 1
            return "decimated"
        self._feed(f)
        self._tick(now)
        return "accepted"

    def _feed(self, f):
        feed = self.svc.feed
        S = SensorStatus
        if f.light is not None:
            d = dict(f.light); d["status"] = S[d["status"]]
            if d["status"] != S.OK:
                d.update(clear=0.0, red=0.0, green=0.0, blue=0.0)
            feed.put("light", d)
        if f.imu is not None:
            d = dict(f.imu); d["status"] = S[d["status"]]
            if d["status"] != S.OK:
                d.update(ax=0.0, ay=0.0, az=0.0)
            feed.put("imu", d)
        if f.temp is not None:
            d = dict(f.temp); d["status"] = S[d["status"]]
            if d["status"] != S.OK:
                d["temp_c"] = 0.0
            feed.put("temp", d)

    def _refuse(self, why):
        self._close_transport(); self.state = REFUSED; self.enabled = False; self.last_error = why
        self._event("error", "REFUSED: " + why)
        return "refused"

    def housekeeping(self, now: Optional[float] = None):
        """Watchdog + keep the engine ticking while frames are missing."""
        now = self.clock() if now is None else now
        cfg = self.store.cfg
        if self.state == HANDSHAKE and now > self.handshake_deadline:
            self._close_transport(); self.last_error = "no hello from the device within %.1f s" % cfg.handshake_timeout_s
            self._event("warn", self.last_error); self.counters["handshake_timeouts"] += 1
            self._schedule_retry(now, DISCONNECTED)
        elif self.state == STREAMING and self.last_frame_t is not None and now - self.last_frame_t > cfg.stall_timeout_s:
            self._close_transport(); self.last_error = "no valid frame for %.1f s" % (now - self.last_frame_t)
            self.counters["stalls"] += 1
            self._event("warn", "STALLED: " + self.last_error)
            self._schedule_retry(now, STALLED)
        iv = self.svc.interval_ms / 1000.0
        period = 1.5 * iv if self.state == STREAMING else iv      # while streaming, give a late frame time to arrive first
        if self.last_tick_t is None or now - self.last_tick_t >= period:
            self._tick(now, fresh=False)

    def reconnect_due(self, now) -> bool:
        return self.enabled and self.state in (DISCONNECTED, STALLED) and now >= self.next_attempt

    def on_connect_success(self):
        self.attempts = 0

    # ------------------------------------------------------------------ thread
    def _loop(self):
        while not self._stop.is_set():
            now = self.clock()
            try:
                if self.reconnect_due(now):
                    self._connect(now)
                if self.transport is not None and self.state in (HANDSHAKE, STREAMING):
                    try:
                        line = self.transport.readline(0.1)
                    except TransportError as e:
                        self._link_lost(str(e)); line = None
                    if line is not None:
                        before = self.state
                        self.process_line(line, self.clock())
                        if before == HANDSHAKE and self.state == STREAMING:
                            self.attempts = 0
                else:
                    self._stop.wait(0.05)
                self.housekeeping(self.clock())
            except Exception as e:
                self.last_error = "bridge: %s: %s" % (type(e).__name__, e)
                self._stop.wait(0.2)

    # ------------------------------------------------------------------ status / faults
    def status(self) -> dict:
        now = self.clock()
        with self.lock:
            ft = list(self.frame_times)
            rate = (len(ft) - 1) / (ft[-1] - ft[0]) if len(ft) >= 2 and ft[-1] > ft[0] and now - ft[-1] < 10 else 0.0
            c = self.counters
            return {"state": self.state, "enabled": self.enabled, "transport": self.store.cfg.transport,
                    "link": self.transport.description if self.transport else None,
                    "data_source": self.svc.source.name, "emulated": self.store.cfg.transport == "emulator",
                    "device": dict(self.device), "last_error": self.last_error,
                    "last_frame_age_s": round(now - self.last_frame_t, 2) if self.last_frame_t is not None else None,
                    "frame_rate_hz": round(rate, 2), "next_retry_in_s": round(max(0.0, self.next_attempt - now), 1) if self.enabled and self.state in (DISCONNECTED, STALLED) else None,
                    "counters": {"frames_ok": c["frames_ok"], "frames_decimated": c["frames_decimated"], "frames_lost": c["frames_lost"],
                                 "connects": c["connects"], "connect_failures": c["connect_failures"], "link_lost": c["link_lost"],
                                 "stalls": c["stalls"], "handshake_timeouts": c["handshake_timeouts"], "device_reboots": c["device_reboots"],
                                 "rejected_total": sum(self.rejected.values())},
                    "rejected_by_reason": {r: self.rejected.get(r, 0) for r in REJECT_REASONS},
                    "recent_rejects": list(self.rejects)[-8:], "recent_events": list(self.events)[-12:],
                    "config": dict(vars(self.store.cfg))}

    def emulator_fault(self, name: str, value):
        if self.store.cfg.transport != "emulator":
            raise HardwareConfigError(["fault injection only exists for the emulator transport"])
        from .emulator import FAULT_KEYS
        if name == "reboot":
            if self.emulator: self.emulator.reboot()
            return
        if name not in FAULT_KEYS:
            raise HardwareConfigError(["unknown fault %r" % name])
        self._emu_faults[name] = float(value)
        if self.emulator: self.emulator.set_fault(name, value)

    def emulator_controls(self, d: dict) -> dict:
        """Set simulator controls of the emulated device (LED, distance, tilt, disconnects, saturation ...)."""
        if self.store.cfg.transport != "emulator":
            raise HardwareConfigError(["emulator controls only exist for the emulator transport"])
        from lumenest_app.simulator import VirtualRig, validate_controls, SimControlError
        if self._emu_rig is None:
            self._emu_rig = VirtualRig(seed=7)
        try:
            self._emu_rig.set_controls(validate_controls(d))
        except SimControlError as e:
            raise HardwareConfigError([str(e)])
        return {k: getattr(self._emu_rig.c, k) for k in d}
