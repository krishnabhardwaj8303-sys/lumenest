"""Requirements 1-3: starts without hardware, simulator connects to the backend, live readings update."""
import os, subprocess, sys, time, urllib.request, json, socket
from conftest import ROOT, make_service, Client, DashboardServer
from lumenest.types import DataSource
from lumenest_app.simulator import SimLightSensor, SimImuSensor, SimTempSensor


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_req1_cli_starts_without_any_hardware_and_serves_the_dashboard(tmp_path):
    port = free_port()
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "run_dashboard.py"), "--no-browser", "--port", str(port),
                          "--data-dir", str(tmp_path / "d"), "--settings", str(tmp_path / "s.json")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        health = None
        for _ in range(60):
            try:
                health = json.load(urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=1)); break
            except OSError:
                time.sleep(0.25)
        assert health and health["ok"] and health["source"] == "SIMULATED" and health["mode"] == "internal-simulator"
        html = urllib.request.urlopen("http://127.0.0.1:%d/" % port).read().decode()
        assert "LUMENEST" in html and "app.js" in html
        time.sleep(2.2)
        st = json.load(urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port))
        assert st["ready"] and st["seq"] >= 2                      # the loop is running by itself
    finally:
        p.terminate(); p.wait(5)


def test_req1_port_in_use_gives_a_clear_error_not_a_traceback(tmp_path):
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(); port = s.getsockname()[1]
    r = subprocess.run([sys.executable, os.path.join(ROOT, "run_dashboard.py"), "--no-browser", "--port", str(port),
                        "--data-dir", str(tmp_path / "d"), "--settings", str(tmp_path / "s.json")], capture_output=True, text=True, timeout=20)
    s.close()
    assert r.returncode == 2 and "cannot start the web server" in r.stderr and "Traceback" not in r.stderr


def test_req2_backend_polls_the_simulated_sensors_through_the_phase3_sensor_hub(svc):
    from lumenest.sensors import SensorHub
    assert isinstance(svc.hub, SensorHub)
    assert isinstance(svc.hub.sensors["light"], SimLightSensor) and isinstance(svc.hub.sensors["imu"], SimImuSensor)
    assert isinstance(svc.hub.sensors["temp"], SimTempSensor)
    svc.step(4)
    st = svc.state()
    assert all(st["sensors"][k]["state_name"] == "OK" for k in ("light", "imu", "temp"))
    assert st["source"] == "SIMULATED" and st["simulated"] is True and st["mode"] == "internal-simulator"
    assert st["alert"]["state_name"] == "NORMAL"
    assert svc.hub.sensors["light"].rig.c.led_percent == 60.0


def test_req2_external_simulator_process_connects_through_the_ingest_endpoint(tmp_path):
    import sim_client
    from lumenest_app.simulator import VirtualRig
    s = make_service(tmp_path, sensors="external"); srv = DashboardServer(s, port=0); srv.start()
    try:
        rig = VirtualRig(seed=3)
        for i in range(6):
            status, body = sim_client.post(srv.url, sim_client.payload_from_rig(rig, i * 1000))
            assert status == 200 and set(body["accepted"]) == {"light", "imu", "temp"}
            s.step(1)
        st = s.state()
        assert st["mode"] == "external-feed" and st["sensors"]["light"]["state_name"] == "OK"
        assert st["alert"]["state_name"] == "NORMAL" and st["reading"]["value_valid"]
        rig.set_controls({"disconnect_light": True})                     # client stops sending light data
        time.sleep(0.01)
        s.feed.max_age_s = 0.0                                             # make the feed stale immediately
        s.step(5)
        assert s.state()["alert"]["state_name"] == "SENSOR_FAULT"
    finally:
        srv.shutdown(); s.stop()


def test_req3_live_readings_update_in_the_background_loop(tmp_path):
    s = make_service(tmp_path); s.rig.set_controls({"time_scale": 20.0}); s.start()
    try:
        time.sleep(1.2)
        a = s.state(); time.sleep(0.8); b = s.state()
        assert b["seq"] > a["seq"] + 5                                     # ~20 ticks per wall second
        assert b["sim_time_ms"] > a["sim_time_ms"]
        assert b["reading"]["value"] != a["reading"]["value"]              # noise makes consecutive samples differ
    finally:
        s.stop()


def test_req3_same_seed_gives_identical_simulation(tmp_path):
    a = make_service(tmp_path, seed=5, name="x"); b = make_service(tmp_path, seed=5, name="y"); c = make_service(tmp_path, seed=6, name="z")
    for s in (a, b, c): s.step(20)
    va = [p["value"] for p in a.history_since(0)["points"]]
    assert va == [p["value"] for p in b.history_since(0)["points"]] and va != [p["value"] for p in c.history_since(0)["points"]]


def test_simulated_sensors_are_tagged_simulated_and_obey_the_phase3_interfaces():
    from lumenest_app.simulator import VirtualRig
    from lumenest.sensors.base import LightSensor, ImuSensor, TempSensor
    rig = VirtualRig(seed=1)
    for cls, base in ((SimLightSensor, LightSensor), (SimImuSensor, ImuSensor), (SimTempSensor, TempSensor)):
        s = cls(rig); assert isinstance(s, base) and s.source == DataSource.SIMULATED
        assert s.read(0).source == DataSource.SIMULATED
