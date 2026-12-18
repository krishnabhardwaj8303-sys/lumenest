"""A1 - per-sensor connection monitoring and the polling hub.

ChannelMonitor is the testable heart of "sensor disconnection detection" and
has a line-by-line C++ twin (channel_monitor.h) verified by golden vectors.
"""
from dataclasses import dataclass, field
from typing import Optional
from ..types import ChannelState, SensorStatus, elapsed_ms, LightReading, ImuReading, TempReading


@dataclass
class MonitorConfig:
    interval_ms: int = 1000        # sampling interval for this sensor
    fault_after_failures: int = 3  # consecutive failures -> DISCONNECTED
    stale_factor: int = 5          # no successful read for stale_factor*interval -> STALE


class ChannelMonitor:
    def __init__(self, cfg: Optional[MonitorConfig] = None):
        self.cfg = cfg or MonitorConfig()
        self.failures = 0
        self.ever_ok = False
        self.last_ok_ms = 0
        self.last_poll_ms = 0
        self.polled_once = False

    def due(self, now_ms: int) -> bool:
        return (not self.polled_once) or elapsed_ms(self.last_poll_ms, now_ms) >= self.cfg.interval_ms

    def mark_polled(self, now_ms: int) -> None:
        self.polled_once = True
        self.last_poll_ms = now_ms

    def update(self, now_ms: int, ok: bool) -> None:
        if ok:
            self.failures = 0
            self.ever_ok = True
            self.last_ok_ms = now_ms
        else:
            self.failures += 1

    def state(self, now_ms: int) -> int:
        if self.failures >= self.cfg.fault_after_failures:
            return ChannelState.DISCONNECTED
        if self.ever_ok and elapsed_ms(self.last_ok_ms, now_ms) > self.cfg.stale_factor * self.cfg.interval_ms:
            return ChannelState.STALE
        if self.failures > 0:
            return ChannelState.DEGRADED
        if self.ever_ok:
            return ChannelState.OK
        return ChannelState.UNKNOWN


def effective_status(raw_status: int, chan_state: int) -> int:
    """Turn a channel state into the status the processing chain must use.

    A disconnected/stale/never-read sensor can never yield a usable sample,
    even if a previous good reading is still cached.
    """
    if chan_state == ChannelState.DISCONNECTED:
        return SensorStatus.NOT_RESPONDING if raw_status == SensorStatus.OK else raw_status
    if chan_state in (ChannelState.STALE, ChannelState.UNKNOWN):
        return SensorStatus.TIMEOUT
    return raw_status


@dataclass
class HubSnapshot:
    light: Optional[LightReading]
    imu: Optional[ImuReading]
    temp: Optional[TempReading]
    light_state: int
    imu_state: int
    temp_state: int
    light_status: int   # effective statuses (see effective_status)
    imu_status: int
    temp_status: int


class SensorHub:
    """Polls three sensors at their own configurable intervals."""

    def __init__(self, light, imu, temp,
                 light_cfg: Optional[MonitorConfig] = None,
                 imu_cfg: Optional[MonitorConfig] = None,
                 temp_cfg: Optional[MonitorConfig] = None):
        self.sensors = {"light": light, "imu": imu, "temp": temp}
        self.mon = {"light": ChannelMonitor(light_cfg), "imu": ChannelMonitor(imu_cfg),
                    "temp": ChannelMonitor(temp_cfg or MonitorConfig(interval_ms=2000))}
        self.last = {"light": None, "imu": None, "temp": None}

    def poll(self, now_ms: int) -> HubSnapshot:
        for name, sensor in self.sensors.items():
            mon = self.mon[name]
            if sensor is None:
                continue
            if mon.due(now_ms):
                reading = sensor.read(now_ms)
                mon.mark_polled(now_ms)
                mon.update(now_ms, reading.status == SensorStatus.OK)
                self.last[name] = reading
        st = {n: self.mon[n].state(now_ms) for n in self.mon}
        raw = {n: (self.last[n].status if self.last[n] is not None else SensorStatus.TIMEOUT) for n in self.last}
        return HubSnapshot(self.last["light"], self.last["imu"], self.last["temp"],
                           st["light"], st["imu"], st["temp"],
                           effective_status(raw["light"], st["light"]),
                           effective_status(raw["imu"], st["imu"]),
                           effective_status(raw["temp"], st["temp"]))
