"""Hardware REST API + real-time end-to-end runs with the SIMULATED ESP32 emulator (threads, real clock)."""
import json, time, pytest
from conftest import ROOT
from lumenest.types import DataSource

def wait_for(fn, timeout=12.0, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(step)
    return None

def hw(c): return c.get("/api/hardware/status")[1]

def test_status_on_a_plain_simulator_backend_explains_itself(plainweb):
    s, c, _ = plainweb
    st, b, _ = c.get("/api/hardware/status"); assert st == 200 and b["bridge"] is False and "--sensors device" in b["message"]
    for method, path in (("POST", "/api/hardware/connect"), ("POST", "/api/hardware/disconnect"), ("GET", "/api/hardware/config")):
        assert c.call(method, path, {} if method == "POST" else None)[0] == 409
    assert c.get("/api/state")[1]["hardware"] is None and c.get("/api/health")[1]["mode"] == "internal-simulator"

def test_device_backend_streams_from_the_emulator_and_marks_everything_simulated(web):
    s, c, _ = web
    assert wait_for(lambda: hw(c)["state"] == "STREAMING" and hw(c)["counters"]["frames_ok"] >= 3, 12)
    h = hw(c); assert h["bridge"] and h["emulated"] and h["data_source"] == "SIMULATED" and h["device"]["src"] == "SIMULATED" and h["device"]["board"] == "EMULATOR"
    st = c.get("/api/state")[1]
    assert st["mode"] == "device-bridge" and st["simulated"] is True and st["source"] == "SIMULATED" and st["hardware"]["state"] == "STREAMING"
    assert c.get("/api/health")[1]["loop_running"] is True
    assert c.post("/api/ingest", {"source": "SIMULATED"})[0] == 409                                # second feeder is refused
    assert wait_for(lambda: c.get("/api/state")[1]["ready"], 8)

def test_config_endpoint_validates_persists_and_reports(web, tmp_path):
    s, c, _ = web
    assert c.post("/api/hardware/config", {"baud": 3})[0] == 400
    st, b, _ = c.post("/api/hardware/config", {"stall_timeout_s": 2.5, "reconnect_initial_s": 0.2}); assert st == 200 and b["saved"] and b["stall_timeout_s"] == 2.5
    assert json.load(open(tmp_path / "hw.json"))["stall_timeout_s"] == 2.5 and c.get("/api/hardware/config")[1]["stall_timeout_s"] == 2.5
    assert c.post("/api/hardware/config", {"transport": "serial", "serial_port": "x; rm"})[0] == 400
    assert c.get("/api/hardware/ports")[1]["ports"] == [] or isinstance(c.get("/api/hardware/ports")[1]["ports"], list)
    assert c.get("/api/hardware/nothing")[0] == 404

def test_emulator_fault_injection_stall_recovery_and_sensor_fault_alert(web):
    s, c, _ = web
    assert c.post("/api/hardware/config", {"stall_timeout_s": 1.5, "reconnect_initial_s": 0.3, "reconnect_max_s": 1.0})[0] == 200
    assert wait_for(lambda: hw(c)["state"] == "STREAMING", 12)
    assert wait_for(lambda: c.get("/api/state")[1].get("alert", {}).get("state_name") == "NORMAL", 12)
    assert c.post("/api/hardware/emulator/fault", {"fault": "stalled", "value": 1})[0] == 200
    assert wait_for(lambda: hw(c)["state"] in ("STALLED", "DISCONNECTED", "HANDSHAKE"), 8)                # watchdog notices
    assert wait_for(lambda: c.get("/api/state")[1]["alert"]["state_name"] == "SENSOR_FAULT", 15)           # engine reports it
    assert c.post("/api/hardware/emulator/fault", {"fault": "stalled", "value": 0})[0] == 200
    assert wait_for(lambda: hw(c)["state"] == "STREAMING" and hw(c)["counters"]["connects"] >= 2, 15)       # reconnected
    assert wait_for(lambda: c.get("/api/state")[1]["alert"]["state_name"] == "NORMAL", 15)
    h = hw(c); assert h["counters"]["stalls"] >= 1

def test_corrupt_and_garbage_frames_are_rejected_while_the_rest_keeps_flowing(web):
    s, c, _ = web
    assert wait_for(lambda: hw(c)["state"] == "STREAMING", 12)
    c.post("/api/hardware/config", {"stall_timeout_s": 30})
    for f, v in (("corrupt_pct", 40), ("garbage_pct", 30), ("duplicate_pct", 30)):
        assert c.post("/api/hardware/emulator/fault", {"fault": f, "value": v})[0] == 200
    assert c.post("/api/settings", {"sampling_interval_ms": 250})[0] == 200                               # speeds the emulator up via config cmd
    assert wait_for(lambda: hw(c)["counters"]["rejected_total"] >= 4, 20)
    h = hw(c); r = h["rejected_by_reason"]
    assert r["bad_crc"] + r["bad_json"] >= 2 and h["counters"]["frames_ok"] >= 3 and h["state"] == "STREAMING"
    assert all(len(x["sample"]) <= 60 for x in h["recent_rejects"])
    assert c.post("/api/hardware/emulator/fault", {"fault": "bogus", "value": 1})[0] == 400

def test_emulator_sensor_controls_drive_the_dashboard_alerts(web):
    s, c, _ = web
    assert wait_for(lambda: c.get("/api/state")[1].get("alert", {}).get("state_name") == "NORMAL", 15)
    assert c.post("/api/hardware/emulator/controls", {"disconnect_light": True})[0] == 200
    assert wait_for(lambda: c.get("/api/state")[1]["alert"]["state_name"] == "SENSOR_FAULT", 15)
    assert c.post("/api/hardware/emulator/controls", {"disconnect_light": False})[0] == 200
    assert wait_for(lambda: c.get("/api/state")[1]["alert"]["state_name"] == "NORMAL", 15)
    assert c.post("/api/hardware/emulator/controls", {"led_percent": 9999})[0] == 400

def test_disconnect_and_connect_endpoints(web):
    s, c, _ = web
    assert wait_for(lambda: hw(c)["state"] == "STREAMING", 12)
    assert c.post("/api/hardware/disconnect", {})[0] == 200
    h = hw(c); assert h["state"] == "DISCONNECTED" and h["enabled"] is False
    time.sleep(1.5); assert hw(c)["state"] == "DISCONNECTED"                                             # no automatic reconnect
    assert c.post("/api/hardware/connect", {})[0] == 200
    assert wait_for(lambda: hw(c)["state"] == "STREAMING", 12)

def test_real_backend_with_the_emulator_is_refused_through_the_whole_stack(tmp_path):
    from helpers import make_service, Client
    from lumenest_app.server import DashboardServer
    s = make_service(tmp_path, DataSource.REAL, "device", device="emulator", hardware_config_path=str(tmp_path / "hw.json"))
    srv = DashboardServer(s, port=0); srv.start(); s.start(); c = Client(srv.port)
    try:
        assert wait_for(lambda: hw(c)["state"] == "REFUSED", 8)
        h = hw(c); assert h["data_source"] == "REAL" and h["counters"]["frames_ok"] == 0 and "REAL" in h["last_error"]
        assert wait_for(lambda: c.get("/api/state")[1].get("alert", {}).get("state_name") == "SENSOR_FAULT", 15)   # no data -> fault, not fake values
        st = c.get("/api/state")[1]; assert st["source"] == "REAL" and st["simulated"] is False
    finally:
        srv.shutdown(); s.stop()

def test_cli_flags_and_errors(tmp_path):
    import subprocess, sys, os
    run = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "run_dashboard.py"), "--no-browser", "--port", "0"] + list(a), capture_output=True, text=True, timeout=20)
    r = run("--sensors", "device", "--device", "usb:1", "--data-dir", str(tmp_path), "--settings", str(tmp_path / "s.json")); assert r.returncode == 2 and "unknown --device" in r.stderr
