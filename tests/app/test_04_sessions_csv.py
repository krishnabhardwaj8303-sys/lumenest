"""Requirements 8-9: session management and CSV export."""
import csv, io, os
import pytest
from conftest import ROOT
from lumenest.datasets import read_dataset
from lumenest.types import DataSource
from lumenest_app.service import ServiceError


def parse(path):
    return read_dataset(path, expect=DataSource.SIMULATED)


def test_req8_session_state_machine_and_error_codes(svc):
    svc.step(3)
    for fn in (svc.session_stop, svc.session_reset):
        with pytest.raises(ServiceError) as e: fn()
        assert e.value.http == 409
    assert svc.session_start()["state_name"] == "RUNNING"
    assert svc.session_start()["state_name"] == "RUNNING"                    # idempotent
    svc.step(5); assert svc.session_stop()["state_name"] == "STOPPED"
    with pytest.raises(ServiceError): svc.session_stop()
    assert svc.session_start()["state_name"] == "RUNNING"                    # resume
    svc.step(2); assert svc.session_reset()["state_name"] == "IDLE"
    with pytest.raises(ServiceError): svc.session_reset()


def test_req8_duration_counts_only_running_time(svc):
    svc.step(5); assert svc.session_info()["duration_s"] == 0
    svc.session_start(); svc.step(10); assert svc.session_info()["duration_s"] == pytest.approx(10.0)
    svc.session_stop(); svc.step(30); assert svc.session_info()["duration_s"] == pytest.approx(10.0)
    svc.session_start(); svc.step(5); assert svc.session_info()["duration_s"] == pytest.approx(15.0)
    svc.session_reset(); assert svc.session_info()["duration_s"] == 0


def test_req8_resume_keeps_the_same_record_and_file_reset_creates_a_new_one(svc):
    svc.step(3); a = svc.session_start(); svc.step(4); svc.session_stop(); b = svc.session_start()
    assert a["record_id"] == b["record_id"] == 1 and a["file"] == b["file"]
    svc.step(3); svc.session_reset(); c = svc.session_start()
    assert c["record_id"] == 2 and c["file"] != a["file"]


def test_req8_history_records_are_complete_and_survive_restart(tmp_path):
    from conftest import make_service
    s = make_service(tmp_path); s.step(3); s.session_start(); s.step(20); s.session_reset()
    s.session_start(); s.step(4); s.stop()                                   # second session left open, app closed
    rec = make_service(tmp_path).sessions()                                  # a new app instance reads the index
    assert [r["record_id"] for r in rec] == [2, 1]
    r1 = rec[1]
    assert r1["status"] == "completed" and r1["samples"] == 20 and r1["duration_s"] == pytest.approx(20.0)
    assert r1["source"] == "SIMULATED" and r1["profile_id"] == "uncalibrated_relative" and r1["dose"] > 0 and r1["dose_unit"] == "a.u.*s"
    assert r1["settings"]["low_threshold"] == 30.0 and r1["ended_wall"].endswith("Z")
    assert rec[0]["status"] == "interrupted"                                 # unclean end is reported honestly, not as "completed"


def test_req8_sessions_do_not_start_logging_before_start_and_stop_logging_after_stop(svc):
    svc.step(5); assert svc.recorder.current is None
    svc.session_start(); svc.step(4); n = svc.recorder.current["samples"]; svc.session_stop(); svc.step(10)
    assert svc.recorder.current["samples"] == n == 4


# -------------------------------------------------------------------- 9. CSV
def test_req9_csv_has_source_header_columns_and_one_row_per_sample(svc):
    svc.step(2); svc.session_start(); svc.step(12)
    path = svc.export_path()
    text = open(path).read()
    assert text.splitlines()[0] == "# source=SIMULATED"
    rows = parse(path)                                                       # also validates the source rules
    assert len(rows) == 12 and {r["source"] for r in rows} == {"SIMULATED"}
    for col in ("t_ms", "wall_utc", "validity", "alert_state", "clear", "red", "green", "blue", "relative_response", "value", "unit",
                "dose", "tilt_deg", "temp_c", "profile_id", "profile_version", "profile_hash", "tilt_comp", "temp_comp", "threshold"):
        assert col in rows[0], col
    ts = [int(r["t_ms"]) for r in rows]; assert ts == sorted(ts) and ts[1] - ts[0] == 1000
    assert rows[0]["profile_id"] == "uncalibrated_relative" and len(rows[0]["profile_hash"]) == 16 and rows[0]["unit"] == "relative"


def test_req9_csv_values_equal_what_the_dashboard_showed(svc):
    svc.session_start(); svc.step(8)
    rows = parse(svc.export_path()); pts = [p for p in svc.history_since(0)["points"] if p["session"] == 1]
    assert len(rows) == len(pts)
    for r, p in zip(rows, pts):
        assert float(r["value"]) == pytest.approx(p["value"]) and int(r["t_ms"]) == p["t_ms"] and float(r["dose"]) == pytest.approx(p["dose"])


def test_req9_csv_marks_invalid_samples_and_never_writes_a_value_for_them(svc):
    svc.step(3); svc.session_start(); svc.sim_set({"tilt_deg": 30}); svc.step(5)
    r = parse(svc.export_path())[-1]
    assert r["value"] == "" and r["value_valid"] == "0" and r["tilt_state"] == "OUT_OF_RANGE" and r["alert_state"] == "REPOSITION" and r["alarm"] == "1"


def test_req9_live_export_during_a_running_session_is_up_to_date(svc):
    svc.session_start(); svc.step(3); n1 = len(parse(svc.export_path())); svc.step(4); n2 = len(parse(svc.export_path()))
    assert (n1, n2) == (3, 7)


def test_req9_export_without_session_is_a_clear_404(web):
    s, c, _ = web; s.step(3)
    st, body, _ = c.get("/api/export.csv")
    assert st == 404 and body["error"]["code"] == "no_session" and "Start a session" in body["error"]["message"]


def test_req9_http_export_headers_and_past_session_download(web):
    s, c, _ = web; s.step(2); s.session_start(); s.step(5)
    st, body, r = c.get("/api/export.csv")
    assert st == 200 and "text/csv" in r.getheader("Content-Type") and "attachment" in r.getheader("Content-Disposition")
    assert body.decode().startswith("# source=SIMULATED")
    s.session_reset()
    st, body2, r2 = c.get("/api/sessions/1/export.csv")
    assert st == 200 and body2.startswith(b"# source=SIMULATED") and len(body2) >= len(body)       # complete file incl. later rows
    assert c.get("/api/sessions/99/export.csv")[0] == 404
    assert c.get("/api/sessions/abc/export.csv")[0] == 404
    assert c.get("/api/sessions")[1]["sessions"][0]["file"].startswith("sim_session_")


def test_req9_files_are_written_under_data_simulated_with_sim_prefix(svc, tmp_path):
    svc.session_start(); svc.step(2)
    p = svc.export_path()
    assert os.path.basename(os.path.dirname(p)) == "simulated" and os.path.basename(p).startswith("sim_session_")


def test_req8_a_crashed_app_leaves_records_marked_interrupted_not_completed(tmp_path):
    from conftest import make_service
    s = make_service(tmp_path); s.step(3); s.session_start(); s.step(6)       # app killed here: stop()/close() never run
    again = make_service(tmp_path)                                           # next start-up reads the index
    rec = again.sessions()[0]
    assert rec["status"] == "interrupted" and rec["samples"] == 6 and rec["ended_wall"] is None
    again.step(2); again.session_start(); again.step(2)
    assert [r["record_id"] for r in again.sessions()] == [2, 1]             # ids continue after a crash


def test_req8_alert_events_are_labelled_state_or_ack_correctly(svc):
    svc.step(4); svc.sim_set({"tilt_deg": 30}); svc.step(3); svc.acknowledge()
    kinds = [e["kind"] for e in svc.alerts()["events"]]
    assert kinds[0] == "ack" and kinds.count("ack") == 1 and kinds.count("state") >= 2
