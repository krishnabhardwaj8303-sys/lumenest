"""Requirement 11: SIMULATED and REAL data can never mix (backend, ingest, recorder, files, engine)."""
import json, os
import pytest
from conftest import make_service, Client, DashboardServer, ROOT
from lumenest.types import DataSource, LightReading, ImuReading, TempReading
from lumenest.datasets import DatasetSourceError, read_dataset
from lumenest.engine import LumenestEngine, EngineConfig, SourceMixError
from lumenest_app.service import LumenestService, ServiceError
from lumenest_app.session import SessionRecorder, LOG_COLUMNS

GOOD = {"light": {"clear": 12000, "red": 480, "green": 1800, "blue": 8400}, "imu": {"ax": 0, "ay": 0, "az": 1}, "temp": {"temp_c": 24}}


def ext(tmp_path, source, name="e"):
    s = make_service(tmp_path, source=source, sensors="external", name=name)
    srv = DashboardServer(s, port=0); srv.start(); return s, Client(srv.port), srv


def test_the_builtin_simulator_cannot_run_as_a_REAL_backend(tmp_path):
    with pytest.raises(ServiceError) as e: make_service(tmp_path, source=DataSource.REAL, sensors="internal")
    assert e.value.code == "source_mismatch" and "only produces SIMULATED" in e.value.message


def test_a_simulated_backend_refuses_REAL_readings_with_409(tmp_path):
    s, c, srv = ext(tmp_path, DataSource.SIMULATED)
    try:
        st, body, _ = c.post("/api/ingest", dict(GOOD, source="REAL"))
        assert st == 409 and body["error"]["code"] == "source_mismatch" and "never mixed" in body["error"]["message"]
        assert s.feed.get("light") is None                                    # nothing was stored
        assert c.post("/api/ingest", dict(GOOD, source="SIMULATED"))[0] == 200
    finally:
        srv.shutdown(); s.stop()


def test_a_REAL_backend_refuses_SIMULATED_readings_and_accepts_REAL(tmp_path):
    s, c, srv = ext(tmp_path, DataSource.REAL)
    try:
        assert c.post("/api/ingest", dict(GOOD, source="SIMULATED"))[0] == 409
        assert c.post("/api/ingest", dict(GOOD, source="REAL"))[0] == 200
        s.step(5); st = s.state()
        assert st["source"] == "REAL" and st["simulated"] is False and st["reading"]["value_valid"]
        assert st["display"]["lines"][7].startswith("REAL")                    # instrument display says REAL, not SIMULATED
    finally:
        srv.shutdown(); s.stop()


def test_ingest_requires_an_explicit_valid_source_and_valid_numbers(tmp_path):
    s, c, srv = ext(tmp_path, DataSource.SIMULATED)
    try:
        for bad in (dict(GOOD), dict(GOOD, source="real"), dict(GOOD, source=None), {"source": "SIMULATED"},
                    {"source": "SIMULATED", "light": {"clear": "x", "red": 1, "green": 1, "blue": 1}},
                    {"source": "SIMULATED", "light": {"clear": 1, "red": 1, "green": 1}},
                    {"source": "SIMULATED", "imu": {"ax": 0, "ay": 0, "az": 1, "status": "BROKEN"}}):
            st, body, _ = c.post("/api/ingest", bad); assert st == 400, bad
    finally:
        srv.shutdown(); s.stop()


def test_internal_simulator_backend_does_not_accept_ingest(web):
    s, c, _ = web
    st, body, _ = c.post("/api/ingest", dict(GOOD, source="SIMULATED"))
    assert st == 409 and body["error"]["code"] == "not_external"


def test_real_and_simulated_sessions_are_stored_separately_and_never_listed_together(tmp_path):
    shared = tmp_path / "shared"
    sim = LumenestService(ROOT, DataSource.SIMULATED, "internal", data_root=str(shared), settings_path=str(tmp_path / "a.json"), seed=1)
    real = LumenestService(ROOT, DataSource.REAL, "external", data_root=str(shared), settings_path=str(tmp_path / "b.json"))
    sim.step(3); sim.session_start(); sim.step(4)
    real.feed.put("light", dict(GOOD["light"], status=0)); real.feed.put("imu", dict(GOOD["imu"], status=0)); real.feed.put("temp", dict(GOOD["temp"], status=0))
    real.step(3); real.session_start(); real.step(4)
    sp, rp = sim.export_path(), real.export_path()
    assert os.path.basename(os.path.dirname(sp)) == "simulated" and os.path.basename(os.path.dirname(rp)) == "real"
    assert os.path.basename(sp).startswith("sim_") and os.path.basename(rp).startswith("real_")
    assert open(sp).readline().strip() == "# source=SIMULATED" and open(rp).readline().strip() == "# source=REAL"
    assert read_dataset(sp, expect=DataSource.SIMULATED) and read_dataset(rp, expect=DataSource.REAL)
    with pytest.raises(DatasetSourceError): read_dataset(sp, expect=DataSource.REAL)
    with pytest.raises(DatasetSourceError): read_dataset(rp, expect=DataSource.SIMULATED)
    assert [r["source"] for r in sim.sessions()] == ["SIMULATED"] and [r["source"] for r in real.sessions()] == ["REAL"]
    assert real.recorder.path_for(1) != sim.recorder.path_for(1)
    sim.stop(); real.stop()


def test_recorder_refuses_a_row_with_the_wrong_source(tmp_path):
    rec = SessionRecorder(str(tmp_path), DataSource.SIMULATED); rec.begin({"profile_id": "x"})
    with pytest.raises(DatasetSourceError): rec.write({"t_ms": 0, "source": "REAL"})
    rec.write({"t_ms": 0, "source": "SIMULATED"}); rec.close()


def test_index_records_of_the_other_source_are_ignored(tmp_path):
    rec = SessionRecorder(str(tmp_path), DataSource.SIMULATED); rec.begin({"profile_id": "x"}); rec.close()
    idx = os.path.join(rec.dir, "sim_sessions_index.json")
    data = json.load(open(idx)); data.append(dict(data[0], record_id=77, source="REAL")); json.dump(data, open(idx, "w"))
    assert [r["record_id"] for r in SessionRecorder(str(tmp_path), DataSource.SIMULATED).list()] == [1]


def test_engine_level_guard_still_refuses_mixed_readings():
    from lumenest.calibration import ProfileStore, default_relative_profile
    st = ProfileStore(); st.add(default_relative_profile()); e = LumenestEngine(st, EngineConfig())
    L = LightReading(t_ms=0, clear=1000, red=300, green=400, blue=500)
    e.process(0, L, ImuReading(t_ms=0), TempReading(t_ms=0))
    with pytest.raises(SourceMixError): e.process(1000, L, ImuReading(t_ms=1000, source=DataSource.REAL), TempReading(t_ms=1000))


def test_real_backend_without_data_reports_timeout_faults_not_zero_readings(tmp_path):
    s = make_service(tmp_path, source=DataSource.REAL, sensors="external")
    s.step(5); st = s.state()
    assert st["alert"]["state_name"] == "SENSOR_FAULT" and st["reading"]["value_valid"] is False
    assert all(st["sensors"][k]["status_name"] == "TIMEOUT" for k in ("light", "imu", "temp"))
    s.stop()


def test_dashboard_page_shows_the_source_from_the_backend_not_a_hard_coded_label():
    js = open(os.path.join(ROOT, "dashboard", "frontend", "app.js")).read()
    assert "st.source + ' DATA'" in js and "st.simulated" in js
