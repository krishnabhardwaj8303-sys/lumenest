import json, pytest
from lumenest_hw import protocol as P
from lumenest_hw.transport import LineBuffer, LineTooLong
from conftest import data, hello

def err(line, **kw):
    with pytest.raises(P.ProtocolError) as e: P.parse_line(line, **kw)
    return e.value.reason

def test_valid_data_frame_parses_all_fields():
    f = P.parse_line(data(5, 5000, clear=123, blue=77, tilt=(0.1, -0.2, 0.97), c=31.5))
    assert (f.kind, f.seq, f.ms, f.src) == ("data", 5, 5000, "SIMULATED")
    assert f.light == {"status": "OK", "clear": 123.0, "red": 800.0, "green": 3000.0, "blue": 77.0, "gain_x": 1, "atime": 219, "ambient_clear": -1.0}
    assert f.imu["az"] == 0.97 and f.temp["temp_c"] == 31.5

def test_failed_sensors_need_no_values_and_partial_frames_are_allowed():
    f = P.parse_line(data(1, light="NOT_RESPONDING", imu="BUS_ERROR", temp="TIMEOUT"))
    assert f.light == {"status": "NOT_RESPONDING"} and f.imu["status"] == "BUS_ERROR"
    only_temp = P.encode({"t": "data", "seq": 1, "ms": 1, "src": "REAL", "temp": {"status": "OK", "c": 20}})
    f = P.parse_line(only_temp); assert f.light is None and f.imu is None and f.temp["temp_c"] == 20.0

def test_hello_parses_and_checks_version_and_source():
    f = P.parse_line(hello()); assert f.kind == "hello" and f.src == "SIMULATED"
    assert err(hello(proto=2)) == "schema"
    assert err(P.encode({"t": "hello", "proto": 1, "src": "MARS", "interval_ms": 1000})) == "schema"
    assert err(P.encode({"t": "hello", "proto": 1, "src": "REAL", "interval_ms": 5})) == "schema"

def test_every_rejection_reason_is_reachable():
    good = data(1)
    assert err(good[:-3] + "xx}") == "bad_crc"
    assert err("not json at all") == "bad_crc"
    body = '{"t":"data","seq":'; sealed = '%s,"crc":"%s"}' % (body, P.crc32_hex(body))
    assert err(sealed) == "bad_json"                                       # valid CRC, truncated JSON
    assert err("x" * 600) == "too_long"
    assert err(P.encode({"t": "wat"})) == "unknown_type"
    assert err(P.encode({"t": "data", "seq": "1", "ms": 1, "src": "REAL", "temp": {"status": "OK", "c": 1}})) == "schema"
    assert err(P.encode({"t": "data", "seq": 1, "ms": 1, "src": "REAL"})) == "schema"            # no sensors at all
    nan_body = '{"t":"data","seq":1,"ms":1,"src":"REAL","temp":{"status":"OK","c":NaN}'
    assert err('%s,"crc":"%s"}' % (nan_body, P.crc32_hex(nan_body))) == "non_finite"
    inf_body = nan_body.replace("NaN", "Infinity")
    assert err('%s,"crc":"%s"}' % (inf_body, P.crc32_hex(inf_body))) == "non_finite"

@pytest.mark.parametrize("mut", [
    lambda o: o["light"].__setitem__("clear", True), lambda o: o["light"].__setitem__("clear", "5"), lambda o: o["light"].__setitem__("gain", 1.5),
    lambda o: o["light"].__setitem__("gain", 0), lambda o: o["light"].__setitem__("atime", 256), lambda o: o["light"].__setitem__("status", "WEIRD"),
    lambda o: o.__setitem__("light", [1]), lambda o: o.__setitem__("seq", -1), lambda o: o.__setitem__("ms", 2 ** 32), lambda o: o.__setitem__("src", "X"),
    lambda o: o["imu"].__setitem__("ax", None), lambda o: o["temp"].__setitem__("c", [1])])
def test_schema_violations_are_rejected(mut):
    o = json.loads(data(3)); o.pop("crc"); mut(o)
    assert err(P.encode(o)) in ("schema", "non_finite")

def test_odd_but_well_formed_values_are_not_protocol_errors():
    f = P.parse_line(data(1, clear=-5, blue=1e9, c=-300))                  # A2 validation must flag these, not the protocol
    assert f.light["clear"] == -5.0 and f.light["blue"] == 1e9 and f.temp["temp_c"] == -300.0

def test_max_length_boundary():
    line = data(1)
    assert P.parse_line(line, max_len=len(line)).kind == "data"
    assert err(line, max_len=len(line) - 1) == "too_long"

def test_any_single_character_corruption_is_detected():
    line = data(12)
    missed = 0
    for i in range(len(line)):
        c = "Z" if line[i] != "Z" else "Y"
        bad = line[:i] + c + line[i + 1:]
        try: P.parse_line(bad)
        except P.ProtocolError: continue
        missed += 1
    assert missed == 0

def test_encode_refuses_nan_and_roundtrips():
    with pytest.raises(ValueError): P.encode({"t": "data", "x": float("nan")})
    assert P.crc32_hex("123456789") == "cbf43926"                           # the standard CRC-32 check value

def test_trailing_newline_is_tolerated():
    assert P.parse_line(data(1) + "\r\n").seq == 1

def test_line_buffer_splits_and_drops_overlong_lines():
    lb = LineBuffer(max_len=20)
    assert lb.feed(b"abc\ndef") == ["abc"] and lb.feed(b"g\r\n") == ["defg"]
    out = lb.feed(b"x" * 50 + b"\nok\n")
    assert out == [None, "ok"] and lb.overflows == 1
    assert lb.feed(b"\xff\xfe\n")[0] is not None                           # invalid UTF-8 does not crash
