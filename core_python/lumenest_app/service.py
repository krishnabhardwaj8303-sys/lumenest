"""LumenestService: runs the Phase-3 engine behind the REST API.

All measurement logic (validation, tilt, calibration, compensation, dose, alerts, display text, buzzer pattern)
is executed by `lumenest.engine.LumenestEngine` and the Phase-3 helpers. This module only:
  * feeds it readings (internal simulator or externally ingested readings) through the Phase-3 SensorHub,
  * keeps history / alert log / sessions / settings,
  * converts results to JSON for the API.
"""
import collections
import dataclasses
import datetime
import glob
import math
import os
import threading
import time
from dataclasses import asdict
from typing import Optional

from lumenest.types import (AlertState, BuzzerPattern, ChannelState, DataSource, DoseResult, ImuReading, LightReading,
                            SensorStatus, SessionState, TempReading, TiltState, Unit, Validity, CompStatus,
                            R_STATUS, R_SATURATED, R_RANGE, R_CHANNEL_RATIO, R_CONFIG_MISMATCH, R_AMBIENT_FRACTION,
                            R_BG_RATIO, EVENT_ACK)
from lumenest.alerts import AlertConfig, ALARM_STATES
from lumenest.calibration import ProfileStore, import_profile_json, CalibrationError
from lumenest.compensation import CompensationSwitches
from lumenest.dose import DoseConfig, DOSE_UNIT_LABEL
from lumenest.display import OledSimulator, BuzzerController
from lumenest.engine import LumenestEngine, EngineConfig, SourceMixError
from lumenest.sensors import SensorHub, MonitorConfig, MockBuzzer
from lumenest.sensors.base import LightSensor, ImuSensor, TempSensor
from lumenest.tilt import TiltConfig

from . import APP_VERSION, API_VERSION
from .settings import Settings, SettingsStore, SettingsError, validate as validate_settings
from .session import SessionRecorder, _utc
from .simulator import (VirtualRig, SimLightSensor, SimImuSensor, SimTempSensor, SCENARIOS, SimControlError,
                        validate_controls, RigControls)

HISTORY_MAX = 7200
ALERT_LOG_MAX = 500
PERSISTED_SIM_KEYS = ("time_scale", "noise_pct", "room_temp_c", "report_ambient", "warmup_enabled")
REASON_NAMES = ((R_STATUS, "sensor status error"), (R_SATURATED, "saturated"), (R_RANGE, "value out of range"),
                (R_CHANNEL_RATIO, "clear channel inconsistent"), (R_CONFIG_MISMATCH, "gain/ATIME mismatch"),
                (R_AMBIENT_FRACTION, "ambient light share too high"), (R_BG_RATIO, "blue/green ratio outside window"))


class ServiceError(Exception):
    def __init__(self, code: str, message: str, http: int = 400, details=None):
        super().__init__(message)
        self.code, self.message, self.http, self.details = code, message, http, details


def _num(x):
    """JSON-safe number (NaN/inf -> None)."""
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


def _name(enum_cls, v):
    try:
        return enum_cls(int(v)).name
    except ValueError:
        return str(v)


# ------------------------------------------------------- external reading feed
class ExternalFeed:
    """Latest readings pushed through /api/ingest. Readings older than max_age_s are reported as TIMEOUT."""

    def __init__(self, source: int, max_age_s: float = 5.0):
        self.source, self.max_age_s = int(source), max_age_s
        self.clock = time.monotonic                      # injectable (hardware-bridge tests use a fake clock)
        self.latest = {"light": None, "imu": None, "temp": None}
        self.stamp = {}
        self.lock = threading.Lock()

    def put(self, kind: str, payload: dict) -> None:
        with self.lock:
            self.latest[kind] = payload
            self.stamp[kind] = self.clock()

    def expire(self) -> None:
        """Forget all readings (the next get() reports TIMEOUT). Used by the hardware bridge for ticks without a fresh frame."""
        with self.lock:
            self.stamp.clear()

    def get(self, kind: str):
        with self.lock:
            p, t = self.latest[kind], self.stamp.get(kind, 0.0)
        if p is None or self.clock() - t > self.max_age_s:
            return None
        return p


class FeedLight(LightSensor):
    def __init__(self, feed, gain_x=1, atime=219):
        self.feed, self.gain_x, self.atime, self.source = feed, gain_x, atime, feed.source

    def configure(self, gain_x, atime):
        self.gain_x, self.atime = gain_x, atime
        return True

    def read(self, now_ms):
        p = self.feed.get("light")
        if p is None:
            return LightReading(t_ms=now_ms, status=SensorStatus.TIMEOUT, source=self.source)
        return LightReading(t_ms=now_ms, status=p.get("status", SensorStatus.OK), clear=p["clear"], red=p["red"],
                            green=p["green"], blue=p["blue"], gain_x=p.get("gain_x", self.gain_x),
                            atime=p.get("atime", self.atime), ambient_clear=p.get("ambient_clear", -1.0), source=self.source)


class FeedImu(ImuSensor):
    def __init__(self, feed): self.feed, self.source = feed, feed.source

    def read(self, now_ms):
        p = self.feed.get("imu")
        if p is None:
            return ImuReading(t_ms=now_ms, status=SensorStatus.TIMEOUT, source=self.source)
        return ImuReading(t_ms=now_ms, status=p.get("status", SensorStatus.OK), ax=p["ax"], ay=p["ay"], az=p["az"], source=self.source)


class FeedTemp(TempSensor):
    def __init__(self, feed): self.feed, self.source = feed, feed.source

    def read(self, now_ms):
        p = self.feed.get("temp")
        if p is None:
            return TempReading(t_ms=now_ms, status=SensorStatus.TIMEOUT, source=self.source)
        return TempReading(t_ms=now_ms, status=p.get("status", SensorStatus.OK), temp_c=p["temp_c"], source=self.source)


# ------------------------------------------------------------------- service
class LumenestService:
    def __init__(self, root: str, source: int = DataSource.SIMULATED, sensors: str = "internal",
                 data_root: Optional[str] = None, settings_path: Optional[str] = None,
                 profiles_dir: Optional[str] = None, seed: Optional[int] = None,
                 device: Optional[str] = None, hardware_config_path: Optional[str] = None):
        source = int(source)
        if sensors not in ("internal", "external", "device"):
            raise ServiceError("config", "sensors must be 'internal', 'external' or 'device'", 500)
        if sensors == "internal" and source != DataSource.SIMULATED:
            raise ServiceError("source_mismatch", "The built-in simulator only produces SIMULATED data; REAL data must "
                               "come from real hardware (use --sensors external).", 500)
        self.root, self.source, self.sensor_mode = root, DataSource(source), sensors
        self.lock = threading.RLock()
        self.warnings = []
        self.started_wall = time.time()

        # calibration profiles (invalid files are skipped with a warning, never trusted)
        self.store = ProfileStore()
        pdir = profiles_dir or os.path.join(root, "config", "profiles")
        for path in sorted(glob.glob(os.path.join(pdir, "*.json"))):
            try:
                self.store.add(import_profile_json(open(path).read()))
            except (CalibrationError, OSError) as e:
                self.warnings.append("profile %s skipped: %s" % (os.path.basename(path), e))
        # profiles created by the calibration workflow live per data source and are only loaded by a backend of that source
        self.cal_profiles_dir = os.path.join(data_root or os.path.join(root, "data"), self.source.name.lower(), "profiles")
        for path in sorted(glob.glob(os.path.join(self.cal_profiles_dir, "*.json"))):
            try:
                prof = import_profile_json(open(path).read())
                if prof.data_source not in (self.source.name, "NONE"):
                    raise CalibrationError("data_source %s does not match this %s backend" % (prof.data_source, self.source.name))
                self.store.add(prof)
            except (CalibrationError, OSError) as e:
                self.warnings.append("profile %s skipped: %s" % (os.path.basename(path), e))
        if not self.store.ids():
            raise ServiceError("config", "no valid calibration profile found in %s" % pdir, 500)
        self.observers = []                       # callables(output, light_reading, snapshot) run at the end of every tick

        # settings
        self.settings_store = SettingsStore(settings_path or os.path.join(root, "config", "app_settings.json"))
        self.settings, sim_saved, warn = self.settings_store.load()
        if warn:
            self.warnings.append(warn)
        if self.settings.profile_id not in self.store.ids():
            self.warnings.append("saved profile %r not found; using %r" % (self.settings.profile_id, self.store.ids()[0]))
            self.settings = dataclasses.replace(self.settings, profile_id=self.store.ids()[0])
        self.store.set_active(self.settings.profile_id)

        # sensors
        self.rig = None
        self.feed = None
        if sensors == "internal":
            self.rig = VirtualRig(seed=seed)
            saved = {k: v for k, v in sim_saved.items() if k in PERSISTED_SIM_KEYS}
            try:
                self.rig.set_controls(validate_controls(saved))
            except SimControlError as e:
                self.warnings.append("saved simulator controls ignored: %s" % e)
            light, imu, temp = SimLightSensor(self.rig), SimImuSensor(self.rig), SimTempSensor(self.rig)
        else:
            iv0 = self.settings.sampling_interval_ms
            # device mode: frames drive the ticks, so data older than 2.5 sampling intervals must read as TIMEOUT
            self.feed = ExternalFeed(source, max_age_s=max(1.0, 2.5 * iv0 / 1000.0)) if sensors == "device" else ExternalFeed(source)
            light, imu, temp = FeedLight(self.feed), FeedImu(self.feed), FeedTemp(self.feed)

        # Phase-3 engine
        s = self.settings
        cfg = EngineConfig(
            alert=AlertConfig(low_threshold=s.low_threshold, low_duration_ms=s.low_duration_s * 1000),
            tilt=TiltConfig(max_tilt_deg=s.tilt_limit_deg, hysteresis_deg=s.tilt_hysteresis_deg),
            dose=DoseConfig(max_gap_ms=max(5000, 5 * s.sampling_interval_ms)), imu_required=s.imu_required)
        self.engine = LumenestEngine(self.store, cfg, CompensationSwitches(tilt_enabled=s.tilt_comp, temp_enabled=s.temp_comp))
        light.configure(cfg.validation.gain_x, cfg.validation.atime)
        self._light_sensor = light
        self.hub = SensorHub(light, imu, temp, *self._monitor_cfgs())

        self.oled, self.buzzer = OledSimulator(), MockBuzzer()
        self.bc = BuzzerController(self.buzzer)
        self.recorder = SessionRecorder(data_root or os.path.join(root, "data"), source)

        self.now_ms = 0
        self.seq = 0
        self.history = collections.deque(maxlen=HISTORY_MAX)
        self.alert_log = collections.deque(maxlen=ALERT_LOG_MAX)
        self._ev_seen = 0
        self.last = None
        self.last_snap = None
        self.session_run_s = 0.0
        self.last_error = None
        self._thread = None
        self._stop = threading.Event()
        self.bridge = None
        if sensors == "device":
            from lumenest_hw.bridge import HardwareBridge
            from lumenest_hw.config import HardwareConfigStore
            hp = hardware_config_path or os.path.join(root, "config", "hardware.json")
            self.bridge = HardwareBridge(self, HardwareConfigStore(hp, device_spec=device))
        from .ext import build_extensions            # Phase 5+ endpoints (analysis, calibration, reliability, hardware)
        self.extensions = build_extensions(self)

    # ----------------------------------------------------------------- helpers
    def _monitor_cfgs(self):
        iv = self.settings.sampling_interval_ms
        m = MonitorConfig(interval_ms=iv, fault_after_failures=3)
        return m, MonitorConfig(interval_ms=iv, fault_after_failures=3), MonitorConfig(interval_ms=2 * iv, fault_after_failures=3)

    def _persist(self) -> None:
        sim = {k: v for k, v in self.rig.controls_dict().items() if k in PERSISTED_SIM_KEYS} if self.rig else {}
        self.settings_store.save(self.settings, sim)

    @property
    def interval_ms(self) -> int:
        return self.settings.sampling_interval_ms

    # -------------------------------------------------------------------- loop
    def start(self) -> None:
        if self.bridge is not None:                               # device mode: the bridge thread drives the engine
            self.bridge.start()
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="lumenest-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self.bridge is not None:
            self.bridge.stop()
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        with self.lock:
            self.recorder.close()

    def _run(self) -> None:
        nxt = time.monotonic()
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:                                    # keep running, surface the problem
                self.last_error = "%s: %s" % (type(e).__name__, e)
            scale = self.rig.c.time_scale if self.rig else 1.0
            nxt += self.interval_ms / 1000.0 / scale
            delay = nxt - time.monotonic()
            if delay > 0:
                self._stop.wait(delay)
            else:
                nxt = time.monotonic()

    def step(self, n: int = 1) -> None:
        """Run n ticks immediately (used by tests and the replay tools)."""
        for _ in range(n):
            self.tick()

    # -------------------------------------------------------------------- tick
    @property
    def mode_name(self) -> str:
        return "internal-simulator" if self.rig else ("device-bridge" if self.sensor_mode == "device" else "external-feed")

    def tick(self, now_ms: Optional[int] = None) -> None:
        """One engine step. now_ms=None: virtual clock (simulator / replay). now_ms given: the hardware bridge's monotonic
        clock (device mode); the elapsed time since the previous tick is then used for the session duration."""
        with self.lock:
            if now_ms is None:
                now, iv = self.now_ms, self.interval_ms
            else:
                now = int(now_ms) & 0xFFFFFFFF
                iv = max(0, (now - self.now_ms) & 0xFFFFFFFF) if self.seq else self.interval_ms
                if iv > 0x7FFFFFFF:
                    iv = 0
            if self.rig:
                self.rig.advance(now)
            snap = self.hub.poll(now)
            L = dataclasses.replace(snap.light, status=snap.light_status) if snap.light else \
                LightReading(t_ms=now, status=SensorStatus.TIMEOUT, source=self.source)
            I = dataclasses.replace(snap.imu, status=snap.imu_status) if snap.imu else \
                ImuReading(t_ms=now, status=SensorStatus.TIMEOUT, source=self.source)
            T = dataclasses.replace(snap.temp, status=snap.temp_status) if snap.temp else \
                TempReading(t_ms=now, status=SensorStatus.TIMEOUT, source=self.source)
            o = self.engine.process(now, L, I, T)
            lines = self.engine.display_lines(o)
            self.oled.show(lines)
            self.bc.update(now, o.pattern, o.alarm_active)
            self.last, self.last_snap, self.last_light = o, snap, L
            self.seq += 1
            self.history.append(self._point(o))
            self._mirror_events()
            for ob in list(self.observers):
                try:
                    ob(o, L, snap)
                except Exception as e:                                  # an observer must never break the measurement loop
                    self.last_error = "observer: %s: %s" % (type(e).__name__, e)
            if self.engine.dose.state == SessionState.RUNNING:
                self.session_run_s += iv / 1000.0
                if self.recorder.current is not None:
                    self.recorder.write(self._log_row(o, L, snap))
                    self.recorder.update(duration_s=round(self.session_run_s, 3), dose=o.dose,
                                         dose_unit=DOSE_UNIT_LABEL.get(o.dose_unit, ""), final_state=_name(AlertState, o.alert_state))
            self.now_ms = (now + iv) & 0xFFFFFFFF if now_ms is None else now

    def _point(self, o) -> dict:
        return {"seq": self.seq, "t_ms": o.t_ms, "wall_utc": _utc(), "value": _num(o.value) if o.value_valid else None,
                "relative_response": _num(o.relative_response), "value_valid": o.value_valid, "unit": int(o.unit),
                "validity": o.validity, "alert_state": o.alert_state, "dose": _num(o.dose), "tilt_deg": _num(o.tilt_deg),
                "temp_c": _num(o.temp_c) if o.temp_valid else None, "threshold": self.engine.cfg.alert.low_threshold,
                "session": o.session}

    def _log_row(self, o, L, snap) -> dict:
        rec = self.recorder.current
        prof = self.store.active()
        return {"session_id": rec["record_id"], "t_ms": o.t_ms, "source": DataSource(o.source).name,
                "validity": _name(Validity, o.validity), "alert_state": _name(AlertState, o.alert_state),
                "tilt_deg": _num(o.tilt_deg), "temp_c": _num(o.temp_c) if o.temp_valid else "",
                "clear": _num(L.clear), "red": _num(L.red), "green": _num(L.green), "blue": _num(L.blue),
                "gain_x": L.gain_x, "atime": L.atime, "relative_response": _num(o.relative_response),
                "value": _num(o.value) if o.value_valid else "", "unit": "uW/cm2/nm" if o.unit == Unit.PHYSICAL else "relative",
                "dose": _num(o.dose), "profile_id": prof.profile_id, "profile_version": prof.profile_version,
                "tilt_comp": _name(CompStatus, o.tilt_comp), "temp_comp": _name(CompStatus, o.temp_comp),
                "wall_utc": _utc(), "value_valid": int(o.value_valid), "reasons": o.reasons,
                "tilt_state": _name(TiltState, o.tilt_state), "pitch_deg": _num(o.pitch_deg), "roll_deg": _num(o.roll_deg),
                "temp_valid": int(o.temp_valid), "profile_hash": prof.content_hash,
                "light_status": _name(SensorStatus, snap.light_status), "imu_status": _name(SensorStatus, snap.imu_status),
                "temp_status": _name(SensorStatus, snap.temp_status), "alarm": int(o.alarm_active),
                "threshold": self.engine.cfg.alert.low_threshold}

    def _mirror_events(self) -> None:
        a = self.engine.alerts
        new = a.event_total - self._ev_seen
        if new <= 0:
            return
        evs = a.events[-min(new, len(a.events)):]
        for e in evs:
            self.alert_log.append({"id": self._ev_seen + 1, "t_ms": e.t_ms, "wall_utc": _utc(),
                                   "kind": "ack" if e.kind == EVENT_ACK else "state",
                                   "from_state": _name(AlertState, e.from_state), "to_state": _name(AlertState, e.to_state),
                                   "session_record": self.recorder.current["record_id"] if self.recorder.current else None})
            self._ev_seen += 1
        self._ev_seen = a.event_total

    # ----------------------------------------------------------------- session
    def _session_meta(self) -> dict:
        p = self.store.active()
        return {"profile_id": p.profile_id, "profile_version": p.profile_version, "profile_hash": p.content_hash,
                "unit": "uW/cm2/nm" if p.physical_allowed else "relative", "settings": asdict(self.settings),
                "started_sim_ms": self.now_ms, "sampling_interval_ms": self.interval_ms}

    def session_start(self) -> dict:
        with self.lock:
            d = self.engine.dose
            if d.state == SessionState.RUNNING:
                return self.session_info()
            if d.state == SessionState.IDLE:
                self.recorder.begin(self._session_meta())
                self.session_run_s = 0.0
            self.engine.start_session(self.now_ms)
            self.recorder.mark("running")
            return self.session_info()

    def session_stop(self) -> dict:
        with self.lock:
            if self.engine.dose.state != SessionState.RUNNING:
                raise ServiceError("session_state", "No running session to stop.", 409)
            self.engine.stop_session()
            self.recorder.mark("stopped", duration_s=round(self.session_run_s, 3))
            return self.session_info()

    def session_reset(self) -> dict:
        with self.lock:
            d = self.engine.dose
            if d.state == SessionState.IDLE:
                raise ServiceError("session_state", "No session to reset.", 409)
            self.recorder.finish(duration_s=round(self.session_run_s, 3), dose=d.dose,
                                 dose_unit=DOSE_UNIT_LABEL.get(d.unit, ""),
                                 final_state=_name(AlertState, self.last.alert_state) if self.last else "")
            self.engine.reset_session()
            self.session_run_s = 0.0
            return self.session_info()

    def session_info(self) -> dict:
        d, rec = self.engine.dose, self.recorder.current
        return {"state": int(d.state), "state_name": _name(SessionState, d.state), "record_id": rec["record_id"] if rec else None,
                "duration_s": round(self.session_run_s, 3), "engine_session_id": d.session_id,
                "file": rec["file"] if rec else None, "started_wall": rec["started_wall"] if rec else None}

    def sessions(self) -> list:
        return self.recorder.list()

    def export_path(self, record_id: Optional[int] = None) -> str:
        with self.lock:
            if record_id is None:
                rec = self.recorder.current
                if rec is None:
                    raise ServiceError("no_session", "No active session. Start a session first, or download a past session "
                                       "from the history table.", 404)
                record_id = rec["record_id"]
            p = self.recorder.path_for(record_id)
            if p is None:
                raise ServiceError("not_found", "Session %s not found." % record_id, 404)
            return p

    # ------------------------------------------------------------------ alerts
    def acknowledge(self) -> dict:
        with self.lock:
            ok = self.engine.acknowledge(self.now_ms)
            self._mirror_events()
            if not ok:
                raise ServiceError("nothing_to_ack", "There is no unacknowledged alert.", 409)
            return {"acknowledged": True}

    def alerts(self, limit: int = 100) -> dict:
        with self.lock:
            return {"current": self._alert_block(self.last) if self.last else None,
                    "events": list(self.alert_log)[-limit:][::-1]}

    # ---------------------------------------------------------------- settings
    def get_settings(self) -> dict:
        with self.lock:
            return asdict(self.settings)

    def apply_settings(self, update: dict) -> dict:
        with self.lock:
            new = validate_settings(update, self.settings)
            if new.profile_id not in self.store.ids():
                raise SettingsError(["unknown calibration profile %r" % new.profile_id])
            if new.profile_id != self.settings.profile_id:
                try:
                    self.engine.select_profile(new.profile_id, low_threshold=new.low_threshold)
                except CalibrationError as e:
                    raise SettingsError([str(e)])
                if self.engine.dose.state == SessionState.IDLE and self.recorder.current is not None:
                    self.recorder.finish(duration_s=round(self.session_run_s, 3), final_state="profile_changed")
                    self.session_run_s = 0.0
            c = self.engine.cfg
            c.alert.low_threshold, c.alert.low_duration_ms = new.low_threshold, new.low_duration_s * 1000
            c.tilt.max_tilt_deg, c.tilt.hysteresis_deg = new.tilt_limit_deg, new.tilt_hysteresis_deg
            c.imu_required = new.imu_required
            c.dose.max_gap_ms = max(5000, 5 * new.sampling_interval_ms)
            self.engine.switches.tilt_enabled, self.engine.switches.temp_enabled = new.tilt_comp, new.temp_comp
            self.settings = new
            for mon, cfg in zip(self.hub.mon.values(), self._monitor_cfgs()):
                mon.cfg = cfg
            if self.sensor_mode == "device":
                self.feed.max_age_s = max(1.0, 2.5 * new.sampling_interval_ms / 1000.0)
                if self.bridge: self.bridge.set_interval(new.sampling_interval_ms)
            self._persist()
            return asdict(new)

    def profiles(self) -> list:
        out = []
        for pid in self.store.ids():
            p = self.store._history[pid][-1]          # latest version of each profile
            out.append({"id": p.profile_id, "version": p.profile_version, "revision": p.revision, "lamp_type": p.lamp_type,
                        "unit": "uW/cm2/nm" if p.physical_allowed else "relative", "physical_allowed": p.physical_allowed,
                        "data_source": p.data_source, "notes": p.reference.notes, "hash": p.content_hash,
                        "tilt_model": {"present": p.tilt.c1 is not None, "validated": p.tilt.validated},
                        "temperature_model": {"present": p.temperature.coeff_per_c is not None, "validated": p.temperature.validated},
                        "active": p.profile_id == self.settings.profile_id})
        return out

    # --------------------------------------------------------------- simulator
    def sim_get(self) -> dict:
        if not self.rig:
            raise ServiceError("no_simulator", "This backend is not using the built-in simulator.", 404)
        with self.lock:
            return {"controls": self.rig.controls_dict(), "scenario": self.rig.scenario_state(), "thermal": round(self.rig.thermal, 3),
                    "scenarios": {k: v["title"] for k, v in SCENARIOS.items()}, "head_temp_c": round(self.rig.head_temp_c(), 2)}

    def sim_set(self, d: dict) -> dict:
        if not self.rig:
            raise ServiceError("no_simulator", "This backend is not using the built-in simulator.", 404)
        with self.lock:
            try:
                self.rig.set_controls(d)
            except SimControlError as e:
                raise ServiceError("bad_sim_control", str(e), 400)
            self._persist()
            return self.sim_get()

    def sim_scenario(self, name: str) -> dict:
        if not self.rig:
            raise ServiceError("no_simulator", "This backend is not using the built-in simulator.", 404)
        with self.lock:
            try:
                self.rig.start_scenario(name, self.now_ms)
            except SimControlError as e:
                raise ServiceError("bad_scenario", str(e), 400)
            return self.sim_get()

    def sim_action(self, action: str) -> dict:
        if not self.rig:
            raise ServiceError("no_simulator", "This backend is not using the built-in simulator.", 404)
        with self.lock:
            if action == "bump":
                self.rig.request_bump()
            elif action == "restart_warmup":
                self.rig.restart_warmup()
            elif action == "reset_defaults":
                self.rig.reset_defaults()
            else:
                raise ServiceError("bad_action", "unknown simulator action %r" % action, 400)
            self._persist()
            return self.sim_get()

    # ------------------------------------------------------------------ ingest
    def ingest(self, p: dict) -> dict:
        """Accept readings from an external feeder. The data source must match this backend exactly."""
        if self.feed is None:
            raise ServiceError("not_external", "This backend uses the built-in simulator; start it with --sensors external "
                               "to accept ingested readings.", 409)
        if self.sensor_mode == "device":
            raise ServiceError("ingest_disabled", "This backend reads a hardware device through the bridge; the REST ingest "
                               "endpoint is disabled so two feeders can never mix.", 409)
        src = p.get("source")
        if src not in ("SIMULATED", "REAL"):
            raise ServiceError("bad_request", "'source' must be \"SIMULATED\" or \"REAL\".", 400)
        if src != self.source.name:
            raise ServiceError("source_mismatch", "Refusing %s readings: this backend only accepts %s data. SIMULATED and "
                               "REAL data are never mixed." % (src, self.source.name), 409)

        def numbers(obj, keys):
            if not isinstance(obj, dict):
                raise ServiceError("bad_request", "expected an object", 400)
            out = dict(obj)
            for k in keys:
                v = obj.get(k)
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                    raise ServiceError("bad_request", "field %r must be a number" % k, 400)
                out[k] = float(v)
            if "status" in obj:
                if obj["status"] not in [s.name for s in SensorStatus]:
                    raise ServiceError("bad_request", "unknown status %r" % obj["status"], 400)
                out["status"] = int(SensorStatus[obj["status"]])
            return out
        got = []
        if "light" in p:
            self.feed.put("light", numbers(p["light"], ("clear", "red", "green", "blue"))); got.append("light")
        if "imu" in p:
            self.feed.put("imu", numbers(p["imu"], ("ax", "ay", "az"))); got.append("imu")
        if "temp" in p:
            self.feed.put("temp", numbers(p["temp"], ("temp_c",))); got.append("temp")
        if not got:
            raise ServiceError("bad_request", "payload contains no light, imu or temp readings", 400)
        return {"accepted": got}

    # ------------------------------------------------------------------- state
    def _alert_block(self, o) -> dict:
        c = self.engine.cfg.alert
        return {"state": o.alert_state, "state_name": _name(AlertState, o.alert_state), "alarm_active": o.alarm_active,
                "acknowledged": o.acknowledged, "pattern": o.pattern, "pattern_name": _name(BuzzerPattern, o.pattern),
                "low_elapsed_ms": o.low_elapsed_ms, "low_duration_ms": c.low_duration_ms, "threshold": c.low_threshold,
                "needs_ack": o.alert_state in [int(s) for s in ALARM_STATES] and not o.acknowledged}

    def state(self) -> dict:
        with self.lock:
            o, snap = self.last, self.last_snap
            base = {"api_version": API_VERSION, "app_version": APP_VERSION, "source": self.source.name,
                    "mode": self.mode_name, "simulated": self.source == DataSource.SIMULATED,
                    "sim_time_ms": self.now_ms, "wall_utc": _utc(), "seq": self.seq, "warnings": list(self.warnings),
                    "last_error": self.last_error, "hardware": self.bridge.status() if self.bridge else None, "settings": asdict(self.settings), "session": self.session_info(),
                    "scenario": self.rig.scenario_state() if self.rig else None,
                    "time_scale": self.rig.c.time_scale if self.rig else 1.0}
            if o is None:
                return dict(base, ready=False)
            prof = self.store.active()
            names = [n for bit, n in REASON_NAMES if o.reasons & bit]
            d = self.engine.dose
            return dict(base, ready=True,
                reading={"validity": o.validity, "validity_name": _name(Validity, o.validity), "reasons": o.reasons,
                         "reason_names": names, "value": _num(o.value), "value_valid": o.value_valid,
                         "relative_response": _num(o.relative_response), "unit": int(o.unit), "unit_name": _name(Unit, o.unit),
                         "unit_label": "uW/cm2/nm" if o.unit == Unit.PHYSICAL else "a.u. (relative)",
                         "counts": {"clear": _num(self.last_light.clear), "red": _num(self.last_light.red),
                                    "green": _num(self.last_light.green), "blue": _num(self.last_light.blue)}},
                dose={"value": _num(o.dose), "unit_label": DOSE_UNIT_LABEL.get(o.dose_unit, ""), "valid_s": round(o.dose_valid_s, 3),
                      "paused_s": round(o.dose_paused_s, 3), "gap_s": round(o.dose_gap_s, 3), "samples": d.sample_count,
                      "label": "Integrated dose" if o.dose_unit == Unit.PHYSICAL else "Relative dose index"},
                tilt={"state": o.tilt_state, "state_name": _name(TiltState, o.tilt_state), "tilt_deg": _num(o.tilt_deg),
                      "pitch_deg": _num(o.pitch_deg), "roll_deg": _num(o.roll_deg), "limit_deg": self.settings.tilt_limit_deg},
                temperature={"valid": o.temp_valid, "temp_c": _num(o.temp_c) if o.temp_valid else None},
                alert=self._alert_block(o),
                sensors={n: {"state": int(getattr(snap, n + "_state")), "state_name": _name(ChannelState, getattr(snap, n + "_state")),
                             "status_name": _name(SensorStatus, getattr(snap, n + "_status"))} for n in ("light", "imu", "temp")},
                compensation={"tilt": {"status": o.tilt_comp, "name": _name(CompStatus, o.tilt_comp), "enabled": self.settings.tilt_comp},
                              "temp": {"status": o.temp_comp, "name": _name(CompStatus, o.temp_comp), "enabled": self.settings.temp_comp}},
                profile={"id": prof.profile_id, "version": prof.profile_version, "hash": prof.content_hash,
                         "unit": "uW/cm2/nm" if prof.physical_allowed else "relative", "physical_allowed": prof.physical_allowed,
                         "data_source": prof.data_source, "notes": prof.reference.notes},
                display={"lines": list(self.oled.lines), "buzzer_on": self.buzzer.on})

    def history_since(self, since: int = 0, limit: int = 3600) -> dict:
        with self.lock:
            pts = [p for p in self.history if p["seq"] > since][-limit:]
            oldest = self.history[0]["seq"] if self.history else 0
            return {"latest_seq": self.seq, "oldest_seq": oldest, "points": pts, "truncated": bool(since and since + 1 < oldest)}

    def health(self) -> dict:
        return {"ok": True, "app_version": APP_VERSION, "api_version": API_VERSION, "source": self.source.name,
                "mode": self.mode_name, "uptime_s": round(time.time() - self.started_wall, 1),
                "ticks": self.seq, "loop_running": bool(self.bridge.alive() if self.bridge else (self._thread and self._thread.is_alive())), "last_error": self.last_error}
