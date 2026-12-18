"""A1 - hardware-independent sensor interfaces.

Real drivers (ESP32/MYOSA, see firmware/hardware/) and the mocks in
mock.py implement exactly these interfaces, so nothing above this layer
knows whether it is talking to hardware or to a simulator.

Contract: read() never raises for hardware problems. It returns a reading whose
`status` field says what went wrong (OK / NOT_RESPONDING / BUS_ERROR / TIMEOUT).
"""
from abc import ABC, abstractmethod
from ..types import LightReading, ImuReading, TempReading, DataSource


class LightSensor(ABC):
    source: int = DataSource.REAL

    @abstractmethod
    def configure(self, gain_x: int, atime: int) -> bool:
        """Fix gain and integration time. Returns False if the device rejected it."""

    @abstractmethod
    def read(self, now_ms: int) -> LightReading: ...


class ImuSensor(ABC):
    source: int = DataSource.REAL

    @abstractmethod
    def read(self, now_ms: int) -> ImuReading: ...


class TempSensor(ABC):
    source: int = DataSource.REAL

    @abstractmethod
    def read(self, now_ms: int) -> TempReading: ...


class Display(ABC):
    """128x64 text display (SSD1306): 8 lines of at most 21 characters."""
    COLS = 21
    ROWS = 8

    @abstractmethod
    def show(self, lines: list) -> None: ...


class Buzzer(ABC):
    @abstractmethod
    def set(self, on: bool) -> None: ...
