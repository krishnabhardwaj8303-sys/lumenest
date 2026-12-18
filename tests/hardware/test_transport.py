import http.server, threading, time, pytest
from lumenest_hw import protocol as P
from lumenest_hw.transport import (LoopbackTransport, loopback_pair, TcpTransport, HttpPollTransport, SerialTransport, TransportError,
                                    LineTooLong, list_serial_ports)
from lumenest_hw.emulator import EmulatedDevice, serve_tcp
from lumenest_hw.config import validate, HardwareConfigError, parse_device_spec, HardwareConfigStore
from conftest import data, hello

def test_loopback_round_trip_timeout_and_close():
    a, b = loopback_pair(); a.open(); b.open()
    a.write_line("x"); assert b.readline(0.1) == "x" and b.readline(0.01) is None
    a.close()
    with pytest.raises(TransportError): a.write_line("y")
    with pytest.raises(TransportError): a.readline(0.01)

def test_tcp_transport_against_the_emulator_over_a_real_socket():
    srv, th, port = serve_tcp(lambda link: EmulatedDevice(link, seed=3, interval_ms=250))
    try:
        t = TcpTransport("127.0.0.1", port); t.open()
        t.write_line(P.encode({"t": "cmd", "cmd": "hello"}))
        got, end = [], time.time() + 3
        while time.time() < end and len(got) < 3:
            l = t.readline(0.2)
            if isinstance(l, str): got.append(P.parse_line(l))
        assert got[0].kind == "hello" and got[0].src == "SIMULATED" and any(f.kind == "data" for f in got)
        t.close(); assert not t.is_open()
        with pytest.raises(TransportError): t.write_line("x")
    finally:
        srv.stop_evt.set(); srv.close()

def test_tcp_connect_refused_and_peer_close_are_transport_errors():
    with pytest.raises(TransportError): TcpTransport("127.0.0.1", 1).open()
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1); port = s.getsockname()[1]
    t = TcpTransport("127.0.0.1", port); t.open(); c, _ = s.accept(); c.close()
    with pytest.raises(TransportError, match="closed"):
        for _ in range(20): t.readline(0.1)
    s.close()

def test_tcp_overlong_line_is_reported_not_fatal():
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
    t = TcpTransport("127.0.0.1", s.getsockname()[1]); t.open(); c, _ = s.accept()
    c.sendall(b"x" * 3000 + b"\n" + data(1).encode() + b"\n")
    seen = []
    for _ in range(10):
        l = t.readline(0.2)
        if l is not None: seen.append(l)
    assert isinstance(seen[0], LineTooLong) and P.parse_line(seen[1]).seq == 1
    c.close(); s.close()

class _H(http.server.BaseHTTPRequestHandler):
    n = 0
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/api/health": body = hello()
        elif self.path == "/api/raw": _H.n += 1; body = data(_H.n)
        else: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.end_headers(); self.wfile.write(body.encode())
    def do_POST(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

def test_http_poll_transport_against_a_local_rest_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        t = HttpPollTransport("http://127.0.0.1:%d" % srv.server_address[1], poll_interval_s=0.05); t.open()
        assert P.parse_line(t.readline(1)).kind == "hello"
        a, b = P.parse_line(t.readline(1)), P.parse_line(t.readline(1)); assert b.seq == a.seq + 1
        t.write_line(P.encode({"t": "cmd", "cmd": "ping"}))
    finally:
        srv.shutdown()
    with pytest.raises(TransportError): t.readline(0.5)                      # server gone

def test_http_transport_open_fails_cleanly_when_unreachable():
    with pytest.raises(TransportError): HttpPollTransport("http://127.0.0.1:1").open()

def test_serial_transport_errors_are_clean_without_hardware():
    with pytest.raises(TransportError): SerialTransport("COM99").open()      # no pyserial port / no such device
    assert isinstance(list_serial_ports(), list)
    with pytest.raises(TransportError): SerialTransport("COM99").write_line("x")

# --------------------------------------------------------------------- hardware configuration
def test_config_validation_rules():
    assert validate({}).transport == "none"
    for bad in ({"transport": "usb"}, {"transport": "serial", "serial_port": "rm -rf"}, {"transport": "serial", "serial_port": ""}, {"baud": 5}, {"baud": "fast"},
                {"tcp_port": 70000}, {"transport": "tcp", "tcp_host": "bad host!"}, {"transport": "http", "http_url": "ftp://x"}, {"stall_timeout_s": 0.1},
                {"reconnect_initial_s": 10, "reconnect_max_s": 1}, {"auto_connect": "yes"}, {"nonsense": 1}, {"baud": True}, {"tcp_port": True}, {"stall_timeout_s": True}):
        with pytest.raises(HardwareConfigError): validate(bad)
    assert validate({"transport": "serial", "serial_port": "COM5"}).serial_port == "COM5"
    assert validate({"transport": "serial", "serial_port": "/dev/ttyUSB0"}).transport == "serial"
    assert validate({"transport": "http", "http_url": "http://192.168.4.1"}).http_url.endswith("1")

def test_device_spec_parsing():
    assert parse_device_spec("emulator") == {"transport": "emulator"}
    assert parse_device_spec("serial:COM5@57600") == {"transport": "serial", "serial_port": "COM5", "baud": 57600}
    assert parse_device_spec("tcp:10.0.0.5:8266") == {"transport": "tcp", "tcp_host": "10.0.0.5", "tcp_port": 8266}
    assert parse_device_spec("http://10.0.0.5")["transport"] == "http"
    for bad in ("usb:1", "tcp:nohost", "serial:COM5@abc"):
        with pytest.raises(HardwareConfigError): parse_device_spec(bad)

def test_config_store_persists_atomically_and_survives_corruption(tmp_path):
    p = str(tmp_path / "hw.json"); s = HardwareConfigStore(p)
    s.update({"transport": "tcp", "tcp_host": "10.0.0.5"}); assert HardwareConfigStore(p).cfg.tcp_host == "10.0.0.5"
    with pytest.raises(HardwareConfigError): s.update({"tcp_port": 0})
    assert HardwareConfigStore(p).cfg.tcp_port == 8266                        # failed update changed nothing on disk
    open(p, "w").write("{broken"); s2 = HardwareConfigStore(p)
    assert s2.cfg.transport == "none" and "ignored" in s2.warning
    assert HardwareConfigStore(p, device_spec="emulator").cfg.transport == "emulator"
