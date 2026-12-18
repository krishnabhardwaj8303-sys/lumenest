"""The SIMULATED ESP32 emulator itself (deterministic, fake clock): it must speak the protocol and its fault injectors must do what they say."""
import pytest
from conftest import FakeClock
from lumenest_hw import protocol as P
from lumenest_hw.emulator import EmulatedDevice, parse_line_cmd
from lumenest_hw.transport import loopback_pair

def mk(**faults):
    host, dev = loopback_pair(); host.open(); dev.open(); clk = FakeClock(0.0)
    d = EmulatedDevice(dev, seed=5, interval_ms=1000, clock=clk)
    for k, v in faults.items(): d.set_fault(k, v)
    return d, host, clk

def emitted(d, clk, n=20):
    out = []
    for _ in range(n):
        out += d.step(); clk.t += 1.0
    return out

def test_normal_frames_are_valid_labelled_simulated_and_sequential():
    d, host, clk = mk(); lines = emitted(d, clk, 10)
    fr = [P.parse_line(l) for l in lines]
    assert [f.seq for f in fr] == list(range(10)) and {f.src for f in fr} == {"SIMULATED"} and all(f.light["status"] == "OK" for f in fr)
    assert fr[3].ms - fr[2].ms == 1000

def test_hello_ping_and_config_commands():
    d, host, clk = mk()
    host.write_line(P.encode({"t": "cmd", "cmd": "hello"})); host.write_line(P.encode({"t": "cmd", "cmd": "ping"}))
    host.write_line(P.encode({"t": "cmd", "cmd": "config", "interval_ms": 500})); host.write_line(P.encode({"t": "cmd", "cmd": "config", "interval_ms": 5}))
    host.write_line('{"t":"cmd","cmd":"hello","crc":"00000000"}')                                   # corrupted command: ignored
    d.step()
    got = [P.parse_line(host.readline(0.01)) for _ in range(3)]
    assert [g.kind for g in got] == ["hello", "pong", "err"] and d.interval_ms == 500 and len(d.cmds) == 4

def test_corrupt_garbage_overlong_duplicate_and_drop_injectors():
    for fault, check in (("corrupt_pct", lambda l: _reason(l) == "bad_crc"), ("garbage_pct", lambda l: _reason(l) in ("bad_crc", "bad_json")),
                         ("overlong_pct", lambda l: _reason(l) == "too_long")):
        d, host, clk = mk(**{fault: 100}); lines = emitted(d, clk, 6)
        assert len(lines) == 6 and all(check(l) for l in lines), fault
    d, host, clk = mk(duplicate_pct=100); lines = emitted(d, clk, 4)
    assert len(lines) == 8 and lines[0] == lines[1]
    d, host, clk = mk(drop_pct=100); assert emitted(d, clk, 5) == [] and d.dropped == 5
    d, host, clk = mk(stalled=1); assert emitted(d, clk, 5) == []

def _reason(line):
    try: P.parse_line(line)
    except P.ProtocolError as e: return e.reason
    return "ok"

def test_wrong_source_and_reboot():
    d, host, clk = mk(wrong_source=1)
    assert P.parse_line(emitted(d, clk, 1)[0]).src == "REAL"
    d, host, clk = mk(); emitted(d, clk, 5); d.reboot()
    seen = []
    while True:
        x = host.readline(0.01)
        if x is None: break
        seen.append(P.parse_line(x).kind)
    assert seen[-1] == "hello" and seen[:-1] == ["data"] * 5
    l = d.step(); assert P.parse_line(l[0]).seq == 0

def test_sensor_unplugged_in_the_rig_is_reported_in_the_frame():
    d, host, clk = mk(); d.rig.set_controls({"disconnect_light": True})
    f = P.parse_line(emitted(d, clk, 2)[-1]); assert f.light["status"] != "OK" and "clear" not in f.light and f.imu["status"] == "OK"

def test_command_parser_rejects_bad_crc_and_non_commands():
    for bad in ("x", P.encode({"t": "data"}), '{"t":"cmd","crc":"00000000"}', P.encode({"t": "cmd", "cmd": "ping"}).replace("ping", "pong")):
        with pytest.raises(P.ProtocolError): parse_line_cmd(bad)
    assert parse_line_cmd(P.encode({"t": "cmd", "cmd": "ping"}))["cmd"] == "ping"
