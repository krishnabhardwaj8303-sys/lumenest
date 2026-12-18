import json, os, pytest
from helpers import make_service
from lumenest.types import DataSource
from lumenest.calibration import fit_polynomial
from lumenest_calib.workflow import CalibError, bump_version

LEDS = [10, 20, 30, 45, 60, 75, 90, 100]

def mgr(svc): return [e for e in svc.extensions if e.prefix == "/calibration"][0].mgr

def sim_session(svc, m, leds=LEDS, ref_of=lambda l: l * 0.4 + 1.0, n=30, pid="bench_lamp", meta=None):
    sid = m.new_session({"profile_id": pid, "lamp_type": "SIM lamp", "reference": meta or {}})["id"]
    for i, l in enumerate(leds):
        svc.sim_set({"led_percent": l}); svc.step(5); m.start_capture(sid, "L%d" % i, ref_of(l), n); svc.step(n + 15)
    return sid

def test_bump_version():
    assert bump_version(None) == "1.0.0" and bump_version("1.0.0") == "1.1.0" and bump_version("2.9.0") == "2.10.0"

def test_full_simulated_workflow_fit_version_history_and_persistence(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = sim_session(s, m)
    lv = m._get(sid)["levels"]; assert len(lv) == 8 and all(l["quality_ok"] for l in lv)
    v = m.finalize(sid, {}); c = v["candidate"]; assert v["state"] == "candidate"
    good = sorted(lv, key=lambda l: l["reference"])
    from lumenest.calibration import split_train_heldout
    tr, ho = split_train_heldout(8, 0.3, 1)
    expect = fit_polynomial([good[i]["mean_rel"] for i in tr], [good[i]["reference"] for i in tr], 1)
    assert c["poly"] == pytest.approx(expect) and c["n_train"] == len(tr) and c["n_heldout"] == len(ho)                  # the frozen Phase-3 fit, on the operator's pairs
    assert c["version"] == "1.0.0" and c["data_source"] == "SIMULATED" and c["physical_allowed"] is False and c["unit"] == "relative"
    assert any("permanently SIMULATED" in w for w in c["warnings"]) and c["e1_verdict"] and c["study_file"].startswith("sim_e1_cal_")
    assert "bench_lamp" not in s.store.ids()                                                                              # a candidate is not active / not stored
    a = m.accept(sid, "bench test"); assert a["state"] == "accepted" and s.store.versions("bench_lamp") == [("1.0.0", 1)]
    assert os.path.exists(os.path.join(s.cal_profiles_dir, "bench_lamp_v1.0.0_r1.json")) and "/simulated/profiles" in s.cal_profiles_dir.replace(os.sep, "/")
    with pytest.raises(CalibError) as e: m.accept(sid)
    assert e.value.http == 409
    ev = [x["event"] for x in m.history.read()]; assert ev[0] == "session_created" and ev.count("level_captured") == 8 and ev[-2:] == ["candidate_built", "accepted"]
    assert m.history.verify()["ok"]
    s2 = make_service(tmp_path)                                                                                           # same data dir: "restart"
    assert s2.store.versions("bench_lamp") == [("1.0.0", 1)] and len(mgr(s2).list()) == 1 and mgr(s2).history.verify()["entries"] == len(ev)

def test_second_calibration_bumps_version_and_records_what_it_supersedes(tmp_path):
    s = make_service(tmp_path); m = mgr(s)
    s1 = sim_session(s, m); m.finalize(s1, {}); m.accept(s1)
    first_hash = s.store._history["bench_lamp"][0].content_hash
    s2 = sim_session(s, m, ref_of=lambda l: l * 0.42 + 1.0); c = m.finalize(s2, {})["candidate"]
    assert c["version"] == "1.1.0" and c["supersedes"] == first_hash
    m.accept(s2); assert s.store.versions("bench_lamp") == [("1.0.0", 1), ("1.1.0", 1)]
    cmp = m.compare(("bench_lamp", "1.0.0"), ("bench_lamp", "1.1.0")); assert cmp["poly_delta"][1] != 0 and len(cmp["output_change_pct"]) == 4 and cmp["same_data_source"]

def test_compensation_models_are_inherited_from_the_parent_profile(tmp_path):
    s = make_service(tmp_path); m = mgr(s)
    sid = m.new_session({"profile_id": "sim_compensation_demo", "lamp_type": "SIMULATOR bench model"})["id"]
    for i, l in enumerate(LEDS):
        s.sim_set({"led_percent": l}); s.step(5); m.start_capture(sid, "L%d" % i, l * 0.4 + 1, 30); s.step(45)
    c = m.finalize(sid, {})["candidate"]; assert c["inherited_models"]["tilt"]["c2"] == -0.000152 and c["inherited_models"]["temperature"]["coeff_per_c"] == -0.003 and c["version"] == "1.1.0"

def test_bad_levels_are_excluded_and_too_few_levels_refuse_to_fit(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = m.new_session({"profile_id": "p", "lamp_type": "x"})["id"]
    s.sim_set({"tilt_deg": 40}); s.step(5); m.start_capture(sid, "T", 5.0, 20); s.step(70)                                # tilted: every sample rejected
    bad = m._get(sid)["levels"][0]; assert not bad["quality_ok"] and bad["n_valid"] == 0 and bad["rejected_by_reason"]
    for i, l in enumerate([10, 30, 50, 70, 90]):
        s.sim_set({"tilt_deg": 0, "led_percent": l}); s.step(5); m.start_capture(sid, "G%d" % i, l * 0.4 + 1, 30); s.step(45)
    with pytest.raises(CalibError) as e: m.finalize(sid, {})
    assert e.value.http == 422 and "have 5" in str(e.value) and "invented" in str(e.value) and m._get(sid)["candidate"] is None
    s.sim_set({"led_percent": 100}); s.step(5); m.start_capture(sid, "G5", 41.0, 30); s.step(45)
    c = m.finalize(sid, {})["candidate"]; assert c["n_levels"] == 6 and c["excluded_levels"][0]["level_id"] == "T"

def test_capture_input_validation_and_conflicts(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = m.new_session({"profile_id": "p", "lamp_type": "x"})["id"]
    for bad in [("bad id!", 5, 30), ("A", 0, 30), ("A", -1, 30), ("A", True, 30), ("A", "5", 30), ("A", float("nan"), 30), ("A", 5, 4), ("A", 5, 601), ("A", 5, 2.5), ("A", 5, True)]:
        with pytest.raises(CalibError): m.start_capture(sid, *bad)
    with pytest.raises(CalibError): m.new_session({"profile_id": "../x", "lamp_type": "x"})
    with pytest.raises(CalibError): m.new_session({"profile_id": "p"})                                                    # lamp_type required
    with pytest.raises(CalibError): m.new_session({"profile_id": "p", "lamp_type": "x", "reference": {"serial": "x" * 200}})
    m.start_capture(sid, "A", 5.0, 20)
    with pytest.raises(CalibError) as e: m.start_capture(sid, "B", 6.0, 20)
    assert e.value.http == 409
    with pytest.raises(CalibError): m.finalize(sid, {})                                                                    # a capture is still running
    m.abort_capture(); assert m.capture_status() is None
    s.step(40); assert m._get(sid)["levels"] == []                                                                         # aborted capture produced nothing
    s.step(5); m.start_capture(sid, "A", 5.0, 5); s.step(20)
    with pytest.raises(CalibError) as e: m.start_capture(sid, "A", 5.0, 20)
    assert "already captured" in str(e.value)
    m.discard_level(sid, "A"); assert m._get(sid)["levels"] == []
    with pytest.raises(CalibError) as e: m.discard_level(sid, "A")
    assert e.value.http == 404
    for bad in ({"degree": 5}, {"degree": True}, {"heldout_fraction": 0.9}, {"min_levels": 1}):
        with pytest.raises(CalibError): m.finalize(sid, bad)
    with pytest.raises(CalibError) as e: m._get("../../etc")
    assert e.value.http == 404

def test_accept_needs_a_candidate_and_says_so(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = m.new_session({"profile_id": "p", "lamp_type": "x"})["id"]
    with pytest.raises(CalibError) as e: m.accept(sid)
    assert e.value.code == "conflict" and "no candidate profile" in str(e.value)
    sid2 = sim_session(s, m, leds=[10, 20, 30, 45, 60, 75], n=20); m.finalize(sid2, {}); m.accept(sid2)
    with pytest.raises(CalibError) as e: m.accept(sid2)
    assert e.value.code == "conflict" and "no candidate profile" in str(e.value)                 # already accepted: state is no longer 'candidate'
    assert len(s.store.versions("bench_lamp")) == 1

def test_reject_and_state_machine(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = sim_session(s, m, leds=[10, 20, 30, 45, 60, 75], n=20)
    m.finalize(sid, {}); assert m.reject(sid, "not happy")["state"] == "rejected"
    for fn in (lambda: m.accept(sid), lambda: m.finalize(sid, {}), lambda: m.start_capture(sid, "Z", 1.0, 10), lambda: m.reject(sid)):
        with pytest.raises(CalibError) as e: fn()
        assert e.value.http == 409
    assert "bench_lamp" not in s.store.ids() and [x["event"] for x in m.history.read()][-1] == "rejected"

def test_accept_refuses_a_tampered_candidate(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = sim_session(s, m); m.finalize(sid, {})
    cand = m._get(sid)["candidate"]; d = json.loads(cand["profile_json"]); d["poly"][1] = 9.0; cand["profile_json"] = json.dumps(d)       # coefficient edited by hand
    with pytest.raises(CalibError) as e: m.accept(sid)
    assert e.value.code == "integrity" and e.value.http == 409 and "bench_lamp" not in s.store.ids()

def test_accept_refuses_a_candidate_of_the_wrong_source_even_if_the_hash_was_recomputed(tmp_path):
    import dataclasses
    from lumenest.calibration import import_profile_json, export_profile_json, compute_hash
    s = make_service(tmp_path); m = mgr(s); sid = sim_session(s, m); m.finalize(sid, {})
    cand = m._get(sid)["candidate"]; p = import_profile_json(cand["profile_json"]); p = dataclasses.replace(p, data_source="REAL"); p = dataclasses.replace(p, content_hash=compute_hash(p))
    cand["profile_json"] = export_profile_json(p)
    with pytest.raises(CalibError) as e: m.accept(sid)
    assert e.value.code in ("source_mismatch", "integrity") and "bench_lamp" not in s.store.ids() and not os.path.exists(os.path.join(s.cal_profiles_dir, "bench_lamp_v1.0.0_r1.json"))

def test_profile_import_source_rules_and_duplicates(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = sim_session(s, m); m.finalize(sid, {}); m.accept(sid)
    txt = m.svc.store._history["bench_lamp"][0]; from lumenest.calibration import export_profile_json; txt = export_profile_json(txt)
    with pytest.raises(CalibError) as e: m.import_profile(txt)
    assert e.value.http == 409                                                                                              # same version again
    r = make_service(tmp_path, DataSource.REAL, "external", name="r"); rm = mgr(r)
    with pytest.raises(CalibError) as e: rm.import_profile(txt)
    assert e.value.code == "source_mismatch" and "bench_lamp" not in r.store.ids()
    for bad in ("{", 5, "x" * 30000, json.dumps({"schema_version": 1})):
        with pytest.raises(CalibError): rm.import_profile(bad)
    real = json.loads(txt); real["profile_id"] = "from_real"; real["data_source"] = "REAL"; real["reference"]["calibrated_against_reference"] = True
    from lumenest.calibration import import_profile_json
    with pytest.raises(CalibError): m.import_profile(json.dumps(real))                                                     # REAL-data profile into a SIMULATED backend

def test_simulated_backend_does_not_load_real_profiles_from_disk_and_vice_versa(tmp_path):
    s = make_service(tmp_path); m = mgr(s); sid = sim_session(s, m); m.finalize(sid, {}); m.accept(sid)
    src = os.path.join(s.cal_profiles_dir, "bench_lamp_v1.0.0_r1.json")
    r = make_service(tmp_path, DataSource.REAL, "external")
    assert "bench_lamp" not in r.store.ids()                                                                                # REAL backend never sees the SIMULATED-made profile
    os.makedirs(r.cal_profiles_dir, exist_ok=True); open(os.path.join(r.cal_profiles_dir, "smuggled.json"), "w").write(open(src).read())
    r2 = make_service(tmp_path, DataSource.REAL, "external"); assert "bench_lamp" not in r2.store.ids() and any("does not match" in w for w in r2.warnings)

# ------------------------------------------------------------------ REAL backend: physical-unit rule (fixture readings, NOT measurements)
def real_session(tmp_path, nonlin=0.0, meta=None, ref_scale=0.5):
    """Feeds counts that follow a known law through the REAL ingest path. Unit-test fixture only."""
    s = make_service(tmp_path, DataSource.REAL, "external"); m = mgr(s)
    sid = m.new_session({"profile_id": "real_lamp", "lamp_type": "fixture", "reference": meta if meta is not None else
                         {"instrument": "RadX", "model": "1", "serial": "9", "calibration_date": "2026-01-01", "traceability": "fixture"}})["id"]
    blues = [2000, 4000, 6000, 8000, 10000, 12000, 14000, 16000]
    for i, b in enumerate(blues):
        ref = ref_scale * (b / 102.86) * (1 + nonlin * ((i % 2) * 2 - 1))                       # reference radiometer value for this level (nonlin = deliberate level-dependent error)
        m.start_capture(sid, "R%d" % i, ref, 20)
        for k in range(30):
            s.ingest({"source": "REAL", "light": {"clear": b * 1.4, "red": b * .06, "green": b * .2, "blue": b + (k % 3 - 1)}, "imu": {"ax": 0, "ay": 0, "az": 1}, "temp": {"temp_c": 25.0}})
            s.step(1)
    return s, m, sid

def test_real_calibration_with_reference_metadata_and_good_fit_allows_physical_units(tmp_path):
    s, m, sid = real_session(tmp_path)
    assert all(l["quality_ok"] for l in m._get(sid)["levels"])
    c = m.finalize(sid, {})["candidate"]
    assert c["data_source"] == "REAL" and c["physical_allowed"] is True and c["unit"] == "uW/cm2/nm" and c["heldout_mean_abs_pct_error"] < 1.0
    assert c["e1_verdict"] == "TARGET_MET"
    m.accept(sid); p = s.store.active() if False else s.store._history["real_lamp"][-1]
    assert p.reference.calibrated_against_reference and p.reference.instrument == "RadX" and p.reference.calibration_date == "2026-01-01"

def test_real_calibration_without_reference_metadata_stays_relative(tmp_path):
    s, m, sid = real_session(tmp_path, meta={"instrument": "RadX"})
    c = m.finalize(sid, {})["candidate"]
    assert c["physical_allowed"] is False and any("metadata incomplete" in w for w in c["warnings"])
    m.accept(sid); p = s.store._history["real_lamp"][-1]
    assert p.reference.calibrated_against_reference is False and p.data_source == "REAL"                     # no reference claim without a identified reference

def test_real_calibration_with_poor_fit_stays_relative(tmp_path):
    s, m, sid = real_session(tmp_path, nonlin=0.4)
    c = m.finalize(sid, {})["candidate"]
    assert c["heldout_mean_abs_pct_error"] > 15 and c["physical_allowed"] is False and c["e1_verdict"] == "RELATIVE_ONLY"

def test_real_session_study_file_is_real_and_reproducible(tmp_path):
    s, m, sid = real_session(tmp_path); c = m.finalize(sid, {})["candidate"]
    p = os.path.join(s.recorder.dir, "studies", c["study_file"]); assert os.path.basename(p).startswith("real_e1_cal_") and "/real/" in p.replace(os.sep, "/")
    from lumenest_analysis.studyio import sha256_file; assert sha256_file(p) == c["study_sha256"] and open(p).readline().strip() == "# source=REAL"
