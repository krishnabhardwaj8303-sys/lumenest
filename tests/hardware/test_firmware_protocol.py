"""The device-side C++ encoder/parser (firmware_device/lumenest_stream/lumenest_proto.h) is compiled on the PC and checked
against the Python protocol module: this verifies the WIRE FORMAT. It says nothing about the Arduino/I2C code, which is
UNTESTED ON HARDWARE."""
import os, shutil, subprocess, zlib, pytest
from helpers import ROOT
from lumenest_hw import protocol as P

GXX = shutil.which("g++")
pytestmark = pytest.mark.skipif(GXX is None, reason="g++ not available: C++ wire-format check NOT run")

@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("proto") / "proto_host")
    r = subprocess.run([GXX, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + os.path.join(ROOT, "firmware", "lumenest_core", "src"),
                        os.path.join(ROOT, "firmware_device", "tests", "proto_host_test.cpp"), "-o", out], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out

def run(binary, mode, stdin=""):
    return subprocess.run([binary, mode], input=stdin, capture_output=True, text=True, timeout=20).stdout.splitlines()

def test_cpp_frames_are_accepted_by_the_python_parser_with_matching_values(binary):
    lines = run(binary, "frames")
    hello, ok, down, nan_frame, extreme, pong, error, tiny = lines
    h = P.parse_line(hello); assert h.kind == "hello" and h.src == "REAL" and h.raw["interval_ms"] == 1000 and h.raw["sensors"] == {"light": 1, "imu": 1, "temp": 1}
    f = P.parse_line(ok)
    assert (f.seq, f.ms, f.src) == (0, 1000, "REAL")
    assert f.light["clear"] == 20000 and f.light["blue"] == 14000 and f.light["gain_x"] == 1 and f.light["atime"] == 219 and f.light["ambient_clear"] == -1.0
    assert f.imu["ax"] == pytest.approx(0.01234) and f.imu["az"] == pytest.approx(0.99981) and f.temp["temp_c"] == pytest.approx(24.513)
    d = P.parse_line(down); assert (d.light["status"], d.imu["status"], d.temp["status"]) == ("NOT_RESPONDING", "BUS_ERROR", "TIMEOUT")
    n = P.parse_line(nan_frame); assert n.light == {"status": "BUS_ERROR"} and n.seq == 4294967295       # NaN never on the wire
    e = P.parse_line(extreme); assert e.light["blue"] == 65535 and e.temp["temp_c"] == -5.25 and e.imu["az"] == -1.0
    assert P.parse_line(pong).kind == "pong" and P.parse_line(error).kind == "err"
    assert tiny == "tiny=-1"                                                    # buffer too small: clean failure, no overflow

def test_every_cpp_frame_fits_the_protocol_line_limit(binary):
    assert all(len(l) <= P.MAX_LINE for l in run(binary, "frames") if l.startswith("{"))

def test_crc32_matches_zlib_on_a_corpus(binary):
    corpus = ["", "a", "123456789", '{"t":"data","seq":1', "x" * 400, "\u00e9t\u00e9", '{"a":"b"}' * 10]
    got = run(binary, "crc", "\n".join(corpus) + "\n")
    assert got == ["%08x" % (zlib.crc32(c.encode("utf-8")) & 0xFFFFFFFF) for c in corpus]

def test_python_commands_are_understood_by_the_cpp_parser(binary):
    cmds = [P.encode({"t": "cmd", "cmd": "hello"}), P.encode({"t": "cmd", "cmd": "ping"}), P.encode({"t": "cmd", "cmd": "config", "interval_ms": 500}),
            P.encode({"t": "cmd", "cmd": "config", "interval_ms": 250}), P.encode({"t": "cmd", "cmd": "config", "interval_ms": 10000})]
    assert run(binary, "cmd", "\n".join(cmds) + "\n") == ["1 0", "2 0", "3 500", "3 250", "3 10000"]

def test_cpp_parser_rejects_bad_crc_out_of_range_and_unknown(binary):
    good = P.encode({"t": "cmd", "cmd": "config", "interval_ms": 500})
    cmds = [good.replace("500", "501"), good[:-3] + "00}", P.encode({"t": "cmd", "cmd": "config", "interval_ms": 249}), P.encode({"t": "cmd", "cmd": "config", "interval_ms": 10001}),
            P.encode({"t": "cmd", "cmd": "config"}), P.encode({"t": "cmd", "cmd": "reformat"}), P.encode({"t": "data", "cmd": "hello"}), "garbage", ""]
    assert run(binary, "cmd", "\n".join(cmds) + "\n") == ["4 0", "4 0", "5 0", "5 0", "5 0", "5 0", "5 0", "5 0", "5 0"]

def test_device_sketch_compiles_against_host_stubs_serial_and_wifi():
    r = subprocess.run(["bash", os.path.join(ROOT, "firmware_device", "compile_check.sh")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("OK") == 2

def test_sketch_is_marked_untested_on_hardware_and_never_claims_simulated():
    src = open(os.path.join(ROOT, "firmware_device", "lumenest_stream", "LumenestDevice.ino")).read()
    assert "UNTESTED ON HARDWARE" in src and 'SRC = "REAL"' in src and "SIMULATED" not in src.replace("simulated", "")
