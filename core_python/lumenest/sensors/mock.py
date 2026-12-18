"""A1 - mock sensors for PC simulation and tests. ALL readings are tagged SIMULATED.

Each mock is driven by a `script`: a callable f(now_ms) -> reading-field dict, or
a list of such dicts consumed in order. Fault injection is built in:
  * fail_from_ms / fail_until_ms : window during which read() reports an error
  * fail_status                  : which error status to report
"""
from typing import Callable, Optional, Sequence, Union
from ..types import (LightReading, ImuReading, TempReading, SensorStatus, DataSource)
from .base import LightSensor, ImuSensor, TempSensor, Display, Buzzer

Script = Union[Callable[[int], dict], Sequence[dict], None]


class _Faultable:
    def __init__(self, script: Script = None, fail_from_ms=None, fail_until_ms=None,
                 fail_status=SensorStatus.NOT_RESPONDING):
        self._script = script
        self._i = 0
        self.fail_from_ms = fail_from_ms
        self.fail_until_ms = fail_until_ms
        self.fail_status = fail_status
        self.read_count = 0

    def _failing(self, now_ms: int) -> bool:
        if self.fail_from_ms is None:
            return False
        if now_ms < self.fail_from_ms:
            return False
        return self.fail_until_ms is None or now_ms < self.fail_until_ms

    def _next(self, now_ms: int) -> dict:
        self.read_count += 1
        s = self._script
        if s is None:
            return {}
        if callable(s):
            return s(now_ms)
        item = s[min(self._i, len(s) - 1)]
        self._i += 1
        return item


class MockLightSensor(_Faultable, LightSensor):
    source = DataSource.SIMULATED

    def __init__(self, script: Script = None, **kw):
        _Faultable.__init__(self, script, **kw)
        self.gain_x, self.atime = 1, 219
        self.accept_config = True

    def configure(self, gain_x: int, atime: int) -> bool:
        if not self.accept_config:
            return False
        self.gain_x, self.atime = gain_x, atime
        return True

    def read(self, now_ms: int) -> LightReading:
        if self._failing(now_ms):
            self.read_count += 1
            return LightReading(t_ms=now_ms, status=self.fail_status, gain_x=self.gain_x,
                                atime=self.atime, source=self.source)
        f = self._next(now_ms)
        return LightReading(t_ms=now_ms, status=f.get("status", SensorStatus.OK),
                            clear=f.get("clear", 0.0), red=f.get("red", 0.0),
                            green=f.get("green", 0.0), blue=f.get("blue", 0.0),
                            gain_x=f.get("gain_x", self.gain_x), atime=f.get("atime", self.atime),
                            ambient_clear=f.get("ambient_clear", -1.0), source=self.source)


class MockImuSensor(_Faultable, ImuSensor):
    source = DataSource.SIMULATED

    def read(self, now_ms: int) -> ImuReading:
        if self._failing(now_ms):
            self.read_count += 1
            return ImuReading(t_ms=now_ms, status=self.fail_status, source=self.source)
        f = self._next(now_ms)
        return ImuReading(t_ms=now_ms, status=f.get("status", SensorStatus.OK),
                          ax=f.get("ax", 0.0), ay=f.get("ay", 0.0), az=f.get("az", 1.0),
                          source=self.source)


class MockTempSensor(_Faultable, TempSensor):
    source = DataSource.SIMULATED

    def read(self, now_ms: int) -> TempReading:
        if self._failing(now_ms):
            self.read_count += 1
            return TempReading(t_ms=now_ms, status=self.fail_status, source=self.source)
        f = self._next(now_ms)
        return TempReading(t_ms=now_ms, status=f.get("status", SensorStatus.OK),
                           temp_c=f.get("temp_c", 25.0), source=self.source)


class MockDisplay(Display):
    """Captures what would be shown (OLED simulator lives in display.py)."""

    def __init__(self):
        self.frames = []

    def show(self, lines: list) -> None:
        self.frames.append(list(lines))


class MockBuzzer(Buzzer):
    """Records (state) transitions only."""

    def __init__(self):
        self.on = False
        self.transitions = []

    def set(self, on: bool) -> None:
        if on != self.on:
            self.transitions.append(on)
        self.on = on
