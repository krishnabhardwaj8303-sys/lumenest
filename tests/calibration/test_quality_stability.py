import math, random, os, pytest
from lumenest_calib import quality as Q, stability as S

def rows(n=60, **over):
    out = []
    dose = 0.0
    for i in range(n):
        r = {"t_ms": str(i * 1000), "source": "SIMULATED", "validity": "VALID", "alert_state": "NORMAL", "relative_response": "100.0", "dose": "%.3f" % dose,
             "tilt_deg": "1.0", "temp_c": "25.0", "clear": str(20000 + i), "red": str(800 + i), "green": str(3000 + i), "blue": str(14000 + i), "profile_id": "p", "profile_hash": "h", "light_status": "OK"}
        out.append(r); dose += 100.0
    for k, f in over.items(): f(out)
    return out

def status(res, name): return [c for c in res["checks"] if c["name"] == name][0]["status"]
def run(**o): return Q.check_rows(rows(**o), "SIMULATED")

def test_clean_session_passes_every_check():
    r = run(); assert r["verdict"] == "PASS" and all(c["status"] == "PASS" for c in r["checks"]) and len(r["checks"]) >= 12

def test_too_few_rows_missing_columns_and_wrong_source():
    assert status(Q.check_rows(rows(5), "SIMULATED"), "row_count") == "FAIL"
    def drop(rs): [r.pop("dose") for r in rs]
    r = run(m=drop); assert status(r, "schema") == "FAIL" and r["verdict"] == "FAIL"
    def mixed(rs): rs[7]["source"] = "REAL"
    assert status(run(m=mixed), "source") == "FAIL"

def test_time_problems():
    def back(rs): rs[20]["t_ms"] = "5000"
    assert status(run(m=back), "time_monotonic") == "FAIL"
    def gap(rs):
        for r in rs[300:]: r["t_ms"] = str(int(r["t_ms"]) + 20000)
    r = Q.check_rows(rows(600, m=gap), "SIMULATED"); assert status(r, "sampling_gaps") == "WARN" and [c for c in r["checks"] if c["name"] == "sampling_gaps"][0]["longest_s"] == 21
    def bigg(rs):
        for r in rs[10:]: r["t_ms"] = str(int(r["t_ms"]) + 100000)
    assert status(run(m=bigg), "sampling_gaps") == "FAIL"
    def jit(rs):
        random.seed(1); t = 0
        for r in rs: t += random.choice([800, 1200, 1000]); r["t_ms"] = str(t)
    assert status(run(m=jit), "interval_jitter") == "WARN"

def test_non_numeric_cells():
    def bad(rs): rs[3]["relative_response"] = "abc"; rs[4]["dose"] = "nan"
    assert status(run(m=bad), "numeric_fields") == "FAIL"

def test_dose_rules():
    def dec(rs): rs[30]["dose"] = "1.0"
    assert status(run(m=dec), "dose_monotonic") == "FAIL"
    def grows_on_invalid(rs):
        rs[10]["validity"] = "SATURATED"
        for i in range(10, 60): rs[i]["dose"] = "%.3f" % (float(rs[i]["dose"]) + 50)         # invalid row 10 adds +50 relative to row 9
    assert status(run(m=grows_on_invalid), "dose_pauses_on_invalid") == "FAIL"
    def paused(rs):
        rs[10]["validity"] = "SATURATED"
        for i in range(10, 60): rs[i]["dose"] = rs[9]["dose"] if i == 10 else rs[i]["dose"]
    assert status(run(m=paused), "dose_pauses_on_invalid") == "PASS"

def test_stuck_sensor_levels():
    def stuck(n):
        def f(rs):
            for i in range(10, 10 + n):
                for c in ("clear", "red", "green", "blue"): rs[i][c] = rs[10][c]
        return f
    assert status(Q.check_rows(rows(200, m=stuck(20)), "SIMULATED"), "stuck_sensor") == "PASS"
    assert status(Q.check_rows(rows(200, m=stuck(35)), "SIMULATED"), "stuck_sensor") == "WARN"
    assert status(Q.check_rows(rows(200, m=stuck(130)), "SIMULATED"), "stuck_sensor") == "FAIL"
    def stuck_bad_status(rs):
        for i in range(10, 160):
            for c in ("clear", "red", "green", "blue"): rs[i][c] = "0"
            rs[i]["light_status"] = "NOT_RESPONDING"
    assert status(Q.check_rows(rows(200, m=stuck_bad_status), "SIMULATED"), "stuck_sensor") == "PASS"      # unplugged sensor is a fault, not a "stuck" one

def test_validity_saturation_temperature_profile():
    def inv(frac):
        def f(rs):
            for i in range(int(len(rs) * frac)): rs[i]["validity"] = "IMPLAUSIBLE"; rs[i]["dose"] = "0"
        return f
    assert status(run(m=inv(0.3)), "validity_mix") == "WARN" and status(run(m=inv(0.6)), "validity_mix") == "FAIL"
    def sat(rs):
        for i in range(6): rs[i]["validity"] = "SATURATED"; rs[i]["dose"] = "0"
    assert status(run(m=sat), "saturation") == "WARN"
    def hot(rs): rs[5]["temp_c"] = "85"
    assert status(run(m=hot), "temperature") == "WARN"
    def notemp(rs): [r.__setitem__("temp_c", "") for r in rs]
    assert status(run(m=notemp), "temperature") == "WARN"
    def prof(rs): rs[30]["profile_hash"] = "other"
    assert status(run(m=prof), "profile_consistent") == "WARN"

def test_check_file_source_header_and_real_session_from_the_service(tmp_path):
    from helpers import make_service
    s = make_service(tmp_path); s.session_start(); s.step(60); s.session_stop()
    f = [x for x in os.listdir(s.recorder.dir) if x.endswith(".csv")][0]; p = os.path.join(s.recorder.dir, f)
    r = Q.check_file(p, "SIMULATED"); assert r["verdict"] == "PASS", [c for c in r["checks"] if c["status"] != "PASS"]
    bad = Q.check_file(p, "REAL"); assert bad["verdict"] == "FAIL" and bad["source"] == "REAL" and bad["checks"][0]["name"] == "source"

# ------------------------------------------------------------------ stability
def sig(n, f, noise=0.0, seed=1, tilt=0.5):
    r = random.Random(seed)
    return [{"t_ms": str(i * 1000), "relative_response": "%.6f" % (f(i) * (1 + r.gauss(0, noise))), "validity": "VALID", "tilt_deg": str(tilt), "temp_c": "25"} for i in range(n)]

def test_flat_signal_is_stable_with_no_warmup():
    r = S.analyse_rows(sig(1800, lambda i: 100.0, 0.01), "SIMULATED")
    assert r["verdict"] == "STABLE" and abs(r["drift_pct_per_h"]) < 2 * max(r["drift_se_pct_per_h"], 0.5) and r["warmup_s"] < 60 and r["noise_cv_pct"] == pytest.approx(1.0, abs=0.25)

def test_linear_drift_is_measured_and_flagged():
    r = S.analyse_rows(sig(3600, lambda i: 100.0 * (1 + 0.10 * i / 3600), 0.002), "SIMULATED")         # +10 %/h
    assert r["verdict"] == "DRIFTING" and r["drift_pct_per_h"] == pytest.approx(9.5, abs=1.0)

def test_warmup_time_is_found():
    r = S.analyse_rows(sig(3600, lambda i: 100.0 * (1 - 0.1 * math.exp(-i / 300.0)), 0.001), "SIMULATED")   # time constant 300 s: within 1 % after ~690 s
    assert 500 < r["warmup_s"] < 900 and r["verdict"] == "STABLE"

def test_noise_verdict_and_allan_slope_of_white_noise():
    r = S.analyse_rows(sig(4000, lambda i: 100.0, 0.05, seed=3), "SIMULATED"); assert r["verdict"] == "NOISY"
    a = {x["tau_samples"]: x["adev_pct"] for x in S.analyse_rows(sig(6000, lambda i: 100.0, 0.01, seed=4), "SIMULATED")["allan"]}
    assert a[1] / a[16] == pytest.approx(4.0, rel=0.25)                                                   # white noise: ADEV ~ tau^-1/2

def test_insufficient_data_and_operator_warnings_and_dropouts():
    assert S.analyse_rows(sig(50, lambda i: 100.0), "SIMULATED")["verdict"] == "INSUFFICIENT_DATA"
    rs = sig(600, lambda i: 100.0, 0.005)
    for i in range(100, 160): rs[i]["validity"] = "SATURATED"
    for i in range(300, 600, 2): rs[i]["tilt_deg"] = "9"
    r = S.analyse_rows(rs, "SIMULATED"); assert r["dropout_pct"] == pytest.approx(10.0) and r["longest_invalid_run_samples"] == 60 and any("tilt varied" in w for w in r["warnings"])

def test_time_window_selection():
    rs = sig(2000, lambda i: 100.0 * (1 + 0.5 * (i > 1000)), 0.001)
    assert S.analyse_rows(rs, "SIMULATED", end_s=999)["mean_response"] == pytest.approx(100.0, rel=0.01)
    assert S.analyse_rows(rs, "SIMULATED", start_s=1001)["mean_response"] == pytest.approx(150.0, rel=0.01)

def test_allan_deviation_hand_value():
    y = [1.0, 2.0, 1.0, 2.0]; a = S.allan_deviation(y, [1])
    assert a[0]["adev_pct"] == pytest.approx(math.sqrt(((1 + 1 + 1) / 3) / 2) * 100.0)                    # diffs 1,-1,1 -> mean square 1 -> sigma = sqrt(1/2)

def test_noise_alone_is_never_called_drift_even_when_the_slope_estimate_is_large():
    flagged = 0
    for seed in range(40):
        r = S.analyse_rows(sig(150, lambda i: 100.0, 0.03, seed=seed), "SIMULATED")
        flagged += r["verdict"] == "DRIFTING"
    assert flagged <= 2                                                                    # |drift| usually exceeds 2 %/h here by noise alone; the 2-SE rule keeps false DRIFTING calls near 5 %
    r = S.analyse_rows(sig(150, lambda i: 100.0, 0.03, seed=1), "SIMULATED"); assert abs(r["drift_pct_per_h"]) > 2 * r["drift_se_pct_per_h"] or r["verdict"] != "DRIFTING"
