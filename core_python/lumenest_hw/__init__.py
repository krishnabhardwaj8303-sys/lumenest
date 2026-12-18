"""Lumenest Phase 6: hardware communication layer (ESP32 <-> PC).

Wire protocol 'LUMENEST/1' (protocol.py), transports (serial, TCP, HTTP polling, in-memory), a SIMULATED ESP32 emulator
(emulator.py) and the HardwareBridge (bridge.py: handshake, watchdog, reconnection, invalid-data rejection, source check).
Nothing here has been run against a physical board. The emulator is the only peer it has been tested with."""
HW_VERSION = "0.6.0"
