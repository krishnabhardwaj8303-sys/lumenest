import json, os, pytest
from lumenest_analysis import e3, synth
from lumenest_analysis.studyio import StudyError, write_study

T = 100.0
def build(refs, states, tmp_path, src="SIMULATED"):
    sub = "simulated" if src == "SIMULATED" else "real"; pre = "sim" if src == "SIMULATED" else "real"
    dp = str(tmp_path / sub / ("%s_e3_device_t.csv" % pre)); rp = str(tmp_path / sub / ("%s_e3_reference_t.csv" % pre))
    ids = ["B%02d" % i for i in range(len(refs))]
    write_study(dp, src, ["source", "level_id", "alert_state"], [dict(source=src, level_id=i, alert_state=s) for i, s in zip(ids, states)], {"note": "unit-test fixture"})
    write_study(rp, src, ["source", "level_id", "reference"], [dict(source=src, level_id=i, reference=r) for i, r in zip(ids, refs)],
                {"note": "unit-test fixture, not a measurement", "unblinded_utc": "2999-01-01T00:00:00Z"})
    return dp, rp

def ideal(n=24):
    refs = [50 + 100 * i / (n - 1) for i in range(n)]                 # 50 .. 150
    return refs, ["NORMAL" if r >= T else "LOW_IRRADIANCE" for r in refs]

def cfg(**k): return e3.E3Config(**dict({"threshold": T}, **k))

def test_perfect_agreement_confusion_matrix(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path)
    r = e3.run_e3(dp, rp, "SIMULATED", cfg())
    n_guard = sum(abs(x - T) <= 10 for x in refs)
    assert r["n_guard_band"] == n_guard and r["n_scored"] == 24 - n_guard
    cm = r["confusion_matrix"]
    assert cm["PASS"][1:] == [0, 0] and cm["FAIL"][0] == 0 and cm["PASS"][0] + cm["FAIL"][1] == r["n_scored"]
    assert r["agreement_pct"] == 100.0 and r["verdict"] == "AGREEMENT_TARGET_MET"

def test_guard_band_levels_are_excluded_even_when_wrong(tmp_path):
    refs, st = ideal()
    for i, x in enumerate(refs):
        if abs(x - T) <= 10: st[i] = "NORMAL" if st[i] == "LOW_IRRADIANCE" else "LOW_IRRADIANCE"
    dp, rp = build(refs, st, tmp_path)
    assert e3.run_e3(dp, rp, "SIMULATED", cfg())["agreement_pct"] == 100.0

def test_guard_band_edge_is_inclusive(tmp_path):
    refs = [90.0, 110.0] + [60.0] * 5 + [140.0] * 5
    st = ["NORMAL", "LOW_IRRADIANCE"] + ["LOW_IRRADIANCE"] * 5 + ["NORMAL"] * 5
    dp, rp = build(refs, st, tmp_path); r = e3.run_e3(dp, rp, "SIMULATED", cfg(min_levels=5))
    assert r["n_guard_band"] == 2

def test_one_miss_in_20_scored_is_exactly_95_percent_and_meets_target(tmp_path):
    refs = [40 + i for i in range(10)] + [150 + i for i in range(10)]        # 20 scored, none in guard
    st = ["LOW_IRRADIANCE"] * 10 + ["NORMAL"] * 10; st[0] = "NORMAL"
    dp, rp = build(refs, st, tmp_path); r = e3.run_e3(dp, rp, "SIMULATED", cfg())
    assert r["agreement_pct"] == 95.0 and r["verdict"] == "AGREEMENT_TARGET_MET" and r["confusion_matrix"]["FAIL"][0] == 1
    assert any("Wilson" in w for w in r["warnings"])                        # honest about the wide interval

def test_two_misses_in_20_fails_target(tmp_path):
    refs = [40 + i for i in range(10)] + [150 + i for i in range(10)]
    st = ["LOW_IRRADIANCE"] * 10 + ["NORMAL"] * 10; st[0] = "NORMAL"; st[15] = "LOW_IRRADIANCE"
    dp, rp = build(refs, st, tmp_path)
    r = e3.run_e3(dp, rp, "SIMULATED", cfg()); assert r["agreement_pct"] == 90.0 and r["verdict"] == "AGREEMENT_TARGET_NOT_MET"

def test_other_alert_states_are_no_decision_and_count_against_agreement(tmp_path):
    refs, st = ideal(); i = next(k for k, x in enumerate(refs) if x > 130); st[i] = "INVALID"
    dp, rp = build(refs, st, tmp_path); r = e3.run_e3(dp, rp, "SIMULATED", cfg())
    assert r["n_no_decision"] == 1 and r["confusion_matrix"]["PASS"][2] == 1 and r["agreement_pct"] < 100
    for s in ("REPOSITION", "SATURATED", "SENSOR_FAULT", "INITIALIZING", "garbage", "99"):
        assert e3.device_decision(s) == "NO_DECISION"
    assert e3.device_decision("normal") == "PASS" and e3.device_decision("1") == "PASS" and e3.device_decision("2") == "FAIL"

def test_fewer_than_20_levels_is_insufficient(tmp_path):
    refs, st = ideal(19); dp, rp = build(refs, st, tmp_path)
    assert e3.run_e3(dp, rp, "SIMULATED", cfg())["verdict"] == "INSUFFICIENT_LEVELS"

def test_one_sided_levels_are_insufficient_class_balance(tmp_path):
    refs = [150 + i for i in range(22)]; dp, rp = build(refs, ["NORMAL"] * 22, tmp_path)
    assert e3.run_e3(dp, rp, "SIMULATED", cfg())["verdict"] == "INSUFFICIENT_CLASS_BALANCE"

def test_mismatched_or_duplicate_level_ids_are_errors(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path)
    rows = open(rp).read().splitlines(); open(rp, "w").write("\n".join(rows[:-1]) + "\n")
    with pytest.raises(StudyError, match="level_id sets differ"): e3.run_e3(dp, rp, "SIMULATED", cfg())
    open(rp, "w").write("\n".join(rows + [rows[-1], rows[-1]]) + "\n")
    with pytest.raises(StudyError): e3.run_e3(dp, rp, "SIMULATED", cfg())

def test_threshold_must_be_positive(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path)
    with pytest.raises(StudyError): e3.run_e3(dp, rp, "SIMULATED", e3.E3Config(threshold=0))

# ------------------------------------------------------------------ blinding
def test_real_data_without_commit_is_not_blinded(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path, "REAL")
    r = e3.run_e3(dp, rp, "REAL", cfg()); assert r["verdict"] == "NOT_BLINDED" and r["blinding"]["ok"] is False

def test_real_data_with_proper_commit_is_accepted(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path, "REAL")
    e3.commit_device_results(dp, "REAL", now_utc="2026-01-01T00:00:00Z")
    r = e3.run_e3(dp, rp, "REAL", cfg()); assert r["verdict"] == "AGREEMENT_TARGET_MET" and r["blinding"]["ok"]

def test_editing_device_file_after_commit_is_detected(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path, "REAL")
    e3.commit_device_results(dp, "REAL", now_utc="2026-01-01T00:00:00Z")
    open(dp, "a").write("REAL,B99,NORMAL\n")
    v = e3.verify_commit(dp, {"unblinded_utc": "2999-01-01T00:00:00Z"}, "REAL"); assert not v["ok"] and "changed" in v["reason"]

def test_reference_unblinded_before_commit_is_detected(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path, "REAL")
    e3.commit_device_results(dp, "REAL", now_utc="2026-06-01T00:00:00Z")
    v = e3.verify_commit(dp, {"unblinded_utc": "2026-05-01T00:00:00Z"}, "REAL"); assert not v["ok"] and "before" in v["reason"]
    assert not e3.verify_commit(dp, {}, "REAL")["ok"]

def test_commit_of_other_source_is_rejected(tmp_path):
    refs, st = ideal(); dp, rp = build(refs, st, tmp_path, "SIMULATED")
    with pytest.raises(StudyError): e3.commit_device_results(dp, "REAL")

# ------------------------------------------- the generated study uses the real engine
def test_generated_study_decisions_come_from_the_engine(tmp_path):
    d, r = synth.make_e3(str(tmp_path / "simulated" / "sim_e3_device_g.csv"), str(tmp_path / "simulated" / "sim_e3_reference_g.csv"), seed=3)
    res = e3.run_e3(d, r, "SIMULATED", cfg(threshold=60.0))
    assert res["verdict"] == "AGREEMENT_TARGET_MET" and res["n_levels"] == 24 and res["n_no_decision"] == 0

def test_a_biased_device_loses_agreement(tmp_path):
    d, r = synth.make_e3(str(tmp_path / "simulated" / "sim_e3_device_b.csv"), str(tmp_path / "simulated" / "sim_e3_reference_b.csv"), seed=3, device_bias_pct=-30)
    res = e3.run_e3(d, r, "SIMULATED", e3.E3Config(threshold=60.0))
    assert res["verdict"] == "AGREEMENT_TARGET_NOT_MET" and res["confusion_matrix"]["PASS"][1] > 0

def test_level_exactly_at_threshold_has_truth_pass_and_is_never_scored(tmp_path):
    refs = [100.0] + [60.0] * 5 + [140.0] * 5
    st = ["NORMAL"] + ["LOW_IRRADIANCE"] * 5 + ["NORMAL"] * 5
    dp, rp = build(refs, st, tmp_path)
    r = e3.run_e3(dp, rp, "SIMULATED", cfg(guard_pct=0.0, min_levels=5))
    assert r["n_guard_band"] == 1 and r["levels"][0]["in_guard_band"] and r["levels"][0]["agrees"] is None   # inclusive even at 0 %
    assert r["levels"][0]["truth"] == "PASS" and r["agreement_pct"] == 100.0                                    # truth is still recorded
