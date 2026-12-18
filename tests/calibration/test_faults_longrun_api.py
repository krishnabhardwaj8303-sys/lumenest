import os, time, pytest
from lumenest_calib import faults, longrun, quality
from lumenest.types import DataSource

def test_campaign_passes_all_cases_and_reports_timings():
    r = faults.run_campaign(seed=1)
    assert r["verdict"] == "PASS" and r["n_cases"] == 10 and r["source"] == "SIMULATED"
    low = [c for c in r["cases"] if c["expected_state"] == "LOW_IRRADIANCE"][0]; assert 55 <= low["time_to_state_s"] <= 90 and low["dose_delta_during_fault"] > 0
    assert all(c["recovery_s"] is not None and c["recovery_s"] < 30 for c in r["cases"]) and all(c["dose_delta_during_fault"] == 0 for c in r["cases"] if c["dose_paused_required"])

def test_campaign_can_fail_when_the_expectation_is_wrong():
    wrong = [("unplugged light but expecting NORMAL", {"disconnect_light": True}, "NORMAL", False, (0, 5)),
             ("tilt but expecting later than it happens", {"tilt_deg": 30.0}, "REPOSITION", True, (20, 30)),
             ("tilt but claiming the dose keeps growing", {"tilt_deg": 30.0}, "REPOSITION", False, (0, 10)),
             ("never-occurring state", {}, "SENSOR_FAULT", True, (0, 5))]
    r = faults.run_campaign(cases=wrong); assert r["verdict"] == "FAIL" and r["n_pass"] == 0 and all(c["problems"] for c in r["cases"])
    assert any("appeared after" in p for p in r["cases"][1]["problems"]) and any("never appeared" in p for p in r["cases"][3]["problems"])

def test_campaign_fails_when_the_dose_does_not_pause_or_the_system_does_not_recover(monkeypatch):
    r = faults.run_campaign(cases=[("low light but claiming the dose pauses", {"led_percent": 5.0}, "LOW_IRRADIANCE", True, (55, 90))])
    assert r["verdict"] == "FAIL" and any("must pause" in p for p in r["cases"][0]["problems"])
    monkeypatch.delitem(faults.DEFAULTS, "disconnect_light")                                  # the fault is no longer cleared between cases
    r = faults.run_campaign(cases=[("light unplugged, never replugged", {"disconnect_light": True}, "SENSOR_FAULT", True, (0, 20))])
    assert r["verdict"] == "FAIL" and any("did not recover" in p for p in r["cases"][0]["problems"]) and r["cases"][0]["recovery_s"] is None

def test_campaign_is_reproducible():
    a, b = faults.run_campaign(seed=5), faults.run_campaign(seed=5)
    assert [(c["time_to_state_s"], c["recovery_s"]) for c in a["cases"]] == [(c["time_to_state_s"], c["recovery_s"]) for c in b["cases"]]

def test_long_run_is_screened_and_labelled_simulated(tmp_path):
    r = longrun.run_long(0.5, 3, str(tmp_path), warmup=True, inject_faults=True)
    assert r["ticks"] == 1800 and r["quality"]["verdict"] == "PASS" and r["quality"]["source"] == "SIMULATED" and r["stability"]["source"] == "SIMULATED"
    assert r["stability"]["n_valid"] < 1800 - 20                                                           # injected faults produced invalid samples
    assert open(r["session_file"]).readline().strip() == "# source=SIMULATED"

def test_long_run_clean_has_no_invalid_samples_and_bounds(tmp_path):
    r = longrun.run_long(0.25, 1, str(tmp_path), warmup=False)
    assert r["stability"]["dropout_pct"] == 0 and r["stability"]["verdict"] in ("STABLE", "INSUFFICIENT_DATA", "NOISY")
    for bad in (0, -1, 25): 
        with pytest.raises(ValueError): longrun.run_long(bad, 1, str(tmp_path))

# ------------------------------------------------------------------ REST
def wait(fn, t=60):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.1)

def test_api_quality_stability_on_a_recorded_session(web):
    s, c, _ = web
    assert c.post("/api/session/start")[0] == 200; s.step(400); c.post("/api/session/stop")
    files = c.get("/api/reliability/sessions")[1]["files"]; assert len(files) == 1
    st, q, _ = c.post("/api/reliability/quality", {"file": files[0]["file"]}); assert st == 200 and q["report"]["result"]["verdict"] == "PASS" and q["report_id"].startswith("sim_rel_")
    st, b, _ = c.post("/api/reliability/stability", {"file": files[0]["file"], "start_s": 10}); assert st == 200 and b["report"]["result"]["verdict"] in ("STABLE", "NOISY", "DRIFTING", "INSUFFICIENT_DATA")
    assert c.get("/api/analysis/reports/%s/export.csv" % q["report_id"])[2].status == 200                      # the shared report exporter serves REL reports
    for bad in ({"file": "../x.csv"}, {"file": "nothere.csv"}, {"file": 5}, {}):
        assert c.post("/api/reliability/quality", bad)[0] in (400, 404)
    assert c.post("/api/reliability/stability", {"file": files[0]["file"], "start_s": "x"})[0] == 400

def test_api_faults_and_longrun_on_simulated_backend(web):
    s, c, _ = web
    st, r, _ = c.post("/api/reliability/faults", {"seed": 2}); assert st == 200 and r["report"]["result"]["verdict"] == "PASS"
    assert c.post("/api/reliability/longrun", {"hours": 0})[0] == 400 and c.post("/api/reliability/longrun", {"hours": 1, "warmup": "yes"})[0] == 400
    st, b, _ = c.post("/api/reliability/longrun", {"hours": 0.2, "seed": 1, "inject_faults": True}); assert st == 200 and b["state"] == "running"
    assert c.post("/api/reliability/longrun", {"hours": 0.2})[0] in (409, 200)
    done = wait(lambda: c.get("/api/reliability/longrun")[1]["state"] in ("done", "error")); assert done
    f = c.get("/api/reliability/longrun")[1]; assert f["state"] == "done" and f["report_id"]
    rep = c.get("/api/analysis/reports/" + f["report_id"])[1]; assert rep["result"]["kind"] == "LONGRUN" and rep["source"] == "SIMULATED"

def test_api_session_file_names_cannot_escape_the_data_folder(web):
    s, c, _ = web
    open(os.path.join(os.path.dirname(s.recorder.dir), "marker.csv"), "w").write("# source=SIMULATED\n")          # a real file one level up
    for name in ("../marker.csv", "..%2Fmarker.csv", "a/b.csv", "..\\marker.csv"):
        assert c.post("/api/reliability/quality", {"file": name})[0] == 400, name
    assert c.post("/api/calibration/ambient/evaluate", {"dataset": "../marker.csv"})[0] == 400

def test_api_refuses_simulator_driven_actions_on_a_real_backend(realweb):
    s, c, _ = realweb
    assert c.post("/api/reliability/faults", {})[0] == 409 and c.post("/api/reliability/longrun", {"hours": 1})[0] == 409
    assert c.get("/api/reliability/sessions")[1] == {"source": "REAL", "files": []}
    assert c.get("/api/reliability/nothing")[0] == 404

def test_api_calibration_end_to_end(web):
    s, c, _ = web
    st, ses, _ = c.post("/api/calibration/sessions", {"profile_id": "api_lamp", "lamp_type": "sim"}); assert st == 200; sid = ses["id"]
    for i, l in enumerate([10, 20, 30, 45, 60, 75]):
        s.sim_set({"led_percent": l}); s.step(5)
        assert c.post("/api/calibration/sessions/%s/capture" % sid, {"level_id": "L%d" % i, "reference": l * 0.4 + 1, "n_samples": 25})[0] == 200
        assert c.get("/api/calibration/sessions/%s" % sid)[1]["capture"]["n_target"] == 25
        s.step(40)
    st, v, _ = c.post("/api/calibration/sessions/%s/finalize" % sid, {}); assert st == 200 and v["candidate"]["physical_allowed"] is False and "profile_json" in v["candidate"]
    st, a, _ = c.post("/api/calibration/sessions/%s/accept" % sid, {"note": "api"}); assert st == 200 and a["state"] == "accepted"
    vers = c.get("/api/calibration/profiles")[1]["versions"]; assert any(x["id"] == "api_lamp" and x["version"] == "1.0.0" for x in vers)
    assert "api_lamp" in [p["id"] for p in c.get("/api/profiles")[1]["profiles"]]                              # visible to the Phase-4 profile list too
    h = c.get("/api/calibration/history")[1]; assert h["verify"]["ok"] and h["entries"][-1]["event"] == "accepted"
    assert c.get("/api/calibration/profiles/api_lamp/1.0.0")[1]["profile_json"].startswith("{")
    st, cmpd, _ = c.post("/api/calibration/profiles/compare", {"a": {"id": "api_lamp", "version": "1.0.0"}, "b": {"id": "uncalibrated_relative", "version": "1.0.0"}}); assert st == 200 and "poly_delta" in cmpd
    # tamper with the history file: verification must fail
    hp = s.calibration.history.path; txt = open(hp).read().replace("api", "xyz", 1); open(hp, "w").write(txt)
    assert c.get("/api/calibration/history")[1]["verify"]["ok"] is False

def test_api_calibration_errors(web):
    s, c, _ = web
    assert c.post("/api/calibration/sessions", {"profile_id": "bad id"})[0] == 400 and c.post("/api/calibration/sessions", {"profile_id": "ok"})[0] == 400
    assert c.get("/api/calibration/sessions/cal_20260101_000000_abcd")[0] == 404 and c.get("/api/calibration/sessions/..%2f..")[0] in (400, 404)
    sid = c.post("/api/calibration/sessions", {"profile_id": "p", "lamp_type": "x"})[1]["id"]
    assert c.post("/api/calibration/sessions/%s/capture" % sid, {"level_id": "A", "reference": -1})[0] == 400
    assert c.post("/api/calibration/sessions/%s/finalize" % sid, {})[0] == 422 and c.post("/api/calibration/sessions/%s/accept" % sid, {})[0] == 409
    assert c.post("/api/calibration/profiles/compare", {"a": 1})[0] == 400 and c.post("/api/calibration/profiles/compare", {"a": {"id": "x", "version": "1.0.0"}, "b": {"id": "y", "version": "1.0.0"}})[0] == 404
    assert c.get("/api/calibration/profiles/x/1.0")[0] == 404 and c.get("/api/calibration/ambient/conformance")[1]["verdict"] == "CONSISTENT"
    assert c.post("/api/calibration/ambient/evaluate", {"dataset": "../a.csv"})[0] == 400 and c.post("/api/calibration/ambient/evaluate", {"dataset": "sim_a.csv"})[0] == 404

def test_api_ambient_evaluate_labelled_study(web):
    s, c, _ = web
    from lumenest_analysis.studyio import write_study
    d = os.path.join(s.recorder.dir, "studies"); rows = [dict(source="SIMULATED", clear=20000, ambient_clear=a, contaminated=t) for a, t in [(8000, 1)] * 5 + [(500, 0)] * 5]
    write_study(os.path.join(d, "sim_ambient_t.csv"), "SIMULATED", ["source", "clear", "ambient_clear", "contaminated"], rows)
    st, b, _ = c.post("/api/calibration/ambient/evaluate", {"dataset": "sim_ambient_t.csv"}); assert st == 200
    assert b["report"]["result"]["confusion"] == {"TP": 5, "FN": 0, "FP": 0, "TN": 5} and b["report_id"].startswith("sim_cal_")

def test_real_backend_calibration_api_is_source_isolated(realweb):
    s, c, _ = realweb
    assert c.get("/api/calibration/sessions")[1]["source"] == "REAL" and c.get("/api/calibration/history")[1]["entries"] == []
    assert c.get("/api/calibration/history")[1]["verify"]["ok"]
