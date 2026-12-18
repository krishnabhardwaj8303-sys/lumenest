"""REST API: contract, error handling, static files, security basics."""
import http.client, json, os
import pytest
from conftest import ROOT


def test_all_documented_endpoints_exist_and_return_json(web):
    s, c, _ = web; s.step(5)
    for path in ("/api/health", "/api/state", "/api/history", "/api/alerts", "/api/sessions", "/api/settings", "/api/profiles", "/api/sim"):
        st, body, r = c.get(path); assert st == 200 and "application/json" in r.getheader("Content-Type"), path
        assert r.getheader("Cache-Control") == "no-store"
    st, body, _ = c.get("/api/state")
    for key in ("api_version", "source", "simulated", "reading", "dose", "session", "tilt", "temperature", "alert", "sensors",
                "compensation", "profile", "display", "settings", "sim_time_ms", "seq"):
        assert key in body, key
    assert body["api_version"] == 1 and len(body["display"]["lines"]) == 8 and all(len(l) <= 21 for l in body["display"]["lines"])


def test_state_before_the_first_sample_is_well_formed(web):
    _, c, _ = web
    st, body, _ = c.get("/api/state"); assert st == 200 and body["ready"] is False and body["source"] == "SIMULATED"


def test_session_endpoints_over_http(web):
    s, c, _ = web; s.step(3)
    assert c.post("/api/session/start")[1]["state_name"] == "RUNNING"
    assert c.post("/api/session/start")[0] == 200
    s.step(3)
    assert c.post("/api/session/stop")[1]["state_name"] == "STOPPED"
    st, body, _ = c.post("/api/session/stop"); assert st == 409 and body["error"]["code"] == "session_state"
    assert c.post("/api/session/reset")[1]["state_name"] == "IDLE"
    assert c.post("/api/session/reset")[0] == 409
    assert c.get("/api/sessions")[1]["sessions"][0]["status"] == "completed"


def test_alert_ack_over_http(web):
    s, c, _ = web; s.step(4); s.sim_set({"tilt_deg": 30}); s.step(3)
    assert c.get("/api/alerts")[1]["current"]["state_name"] == "REPOSITION"
    assert c.post("/api/alerts/ack")[1] == {"acknowledged": True}
    st, body, _ = c.post("/api/alerts/ack"); assert st == 409 and body["error"]["code"] == "nothing_to_ack"


def test_settings_over_http_valid_and_invalid(web):
    s, c, _ = web
    st, body, _ = c.post("/api/settings", {"low_threshold": 12.5}); assert st == 200 and body["low_threshold"] == 12.5
    st, body, _ = c.post("/api/settings", {"tilt_limit_deg": 500, "low_duration_s": 0})
    assert st == 400 and body["error"]["code"] == "invalid_settings" and len(body["error"]["details"]) == 2
    assert c.get("/api/settings")[1]["low_threshold"] == 12.5                  # failed update changed nothing


def test_history_query_parameters(web):
    s, c, _ = web; s.step(20)
    assert len(c.get("/api/history?since=15")[1]["points"]) == 5
    assert len(c.get("/api/history?limit=3")[1]["points"]) == 3 and c.get("/api/history?limit=3")[1]["points"][-1]["seq"] == 20
    assert c.get("/api/history?since=abc")[0] == 400
    assert c.get("/api/history?since=-5")[0] == 200


def test_sim_endpoints_over_http(web):
    s, c, _ = web; s.step(3)
    assert c.post("/api/sim", {"led_percent": 33})[1]["controls"]["led_percent"] == 33
    st, body, _ = c.post("/api/sim", {"led_percent": 500}); assert st == 400 and body["error"]["code"] == "bad_sim_control"
    assert c.post("/api/sim", {"warp": 1})[0] == 400
    assert c.post("/api/sim/scenario", {"name": "tilt_test"})[1]["scenario"]["name"] == "tilt_test"
    assert c.post("/api/sim/scenario", {"name": "nope"})[0] == 400
    assert c.post("/api/sim/action", {"action": "bump"})[0] == 200 and c.post("/api/sim/action", {"action": "x"})[0] == 400
    assert "tilt_test" in c.get("/api/sim")[1]["scenarios"]


def test_error_responses_have_one_consistent_shape(web):
    _, c, _ = web
    for method, path, body, code in (("GET", "/api/nope", None, 404), ("GET", "/api/alerts/ack", None, 405), ("POST", "/api/state", {}, 405),
                                     ("POST", "/", {}, 405)):
        st, b, _ = c.call(method, path, body); assert st == code and b["error"]["code"] and b["error"]["message"], (method, path)


def test_malformed_and_oversized_bodies_are_rejected_not_crashing(web):
    s, c, _ = web
    st, b, _ = c.call("POST", "/api/settings", raw=b"{broken", headers={"Content-Type": "application/json"}); assert st == 400 and b["error"]["code"] == "bad_json"
    st, b, _ = c.call("POST", "/api/settings", raw=b"[1,2]", headers={"Content-Type": "application/json"}); assert st == 400
    st, b, _ = c.call("POST", "/api/settings", raw=b"x" * 70000, headers={"Content-Type": "application/json"}); assert st == 413
    assert c.get("/api/health")[1]["ok"]                                       # server still alive


def test_static_files_are_served_and_path_traversal_is_blocked(web):
    _, c, srv = web
    st, body, r = c.get("/"); assert st == 200 and b"LUMENEST" in body and "text/html" in r.getheader("Content-Type")
    st, body, r = c.get("/app.js"); assert st == 200 and "javascript" in r.getheader("Content-Type")
    assert c.get("/style.css")[0] == 200 and c.get("/missing.png")[0] == 404
    secret_markers = (b"profile_id", b"sys.path.insert", b"root:", b"[settings]")
    for evil in ("/../../run_dashboard.py", "/../../config/profiles/uncalibrated_relative.json", "/../index.html.bak",
                 "/..%2f..%2frun_dashboard.py", "/%2e%2e/%2e%2e/run_dashboard.py", "//etc/passwd", "/../../../../../../etc/passwd",
                 "/..\\..\\run_dashboard.py"):
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
        conn.request("GET", evil); r = conn.getresponse(); data = r.read(); conn.close()
        assert r.status in (400, 404), (evil, r.status)
        assert not any(m in data for m in secret_markers), evil


def test_backend_error_in_the_loop_is_reported_not_fatal(tmp_path):
    from conftest import make_service
    s = make_service(tmp_path); s.step(3)
    orig = s.engine.process
    s.engine.process = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    s.start(); import time; time.sleep(1.4)
    assert s.health()["loop_running"] and "boom" in (s.state()["last_error"] or "")
    s.engine.process = orig; s.stop()


def test_server_binds_to_localhost_by_default(tmp_path):
    from lumenest_app.__main__ import main
    import argparse, lumenest_app.__main__ as m
    src = open(m.__file__).read()
    assert 'default="127.0.0.1"' in src


def test_frontend_contains_no_alert_or_dose_logic():
    import re
    js = open(os.path.join(ROOT, "dashboard", "frontend", "app.js")).read()
    patterns = [r"value\s*[<>]=?\s*\w*thr", r"threshold\s*[<>]", r"elapsed\w*\s*>=", r"\+=\s*.*\*\s*dt", r"trapez", r"recover_ms",
                r"alert_state\s*[=!]==?\s*\d", r"\.validity\s*===?\s*\d"]
    for pat in patterns:
        assert not re.search(pat, js), "frontend must not re-implement engine logic: " + pat
    assert "needs_ack" in js and "state_name" in js                 # it only displays what the API says
