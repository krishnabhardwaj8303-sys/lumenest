import random, pytest
from lumenest_analysis import e2, synth
from lumenest_analysis.studyio import load_study, StudyError

def study(tmp_path, **kw):
    p = str(tmp_path / "simulated" / "sim_e2_t.csv"); synth.make_e2(p, **kw)
    return load_study(p, "SIMULATED", e2.REQUIRED)

def test_strong_tilt_and_temp_effects_are_retained(tmp_path):
    rows, meta = study(tmp_path)
    r = e2.run_e2(rows, meta, "SIMULATED")
    for fac in ("tilt", "temp"):
        f = r["factors"][fac]
        assert f["decision"] == "RETAIN_CORRECTION" and f["heldout"]["error_on_pct"] < f["heldout"]["error_off_pct"]
        assert f["heldout"]["improvement_pct"] > f["repeatability_cv_pct"]
    assert r["verdict"] == "COMPLETE"

def test_recovered_coefficients_are_close_to_the_simulated_truth(tmp_path):
    rows, meta = study(tmp_path, noise_pct=0.3)
    f = e2.run_e2(rows, meta, "SIMULATED")["factors"]
    assert f["tilt"]["model_coefficients"][0] == pytest.approx(-0.004, abs=0.0015)
    assert f["tilt"]["model_coefficients"][1] == pytest.approx(-0.0002, abs=0.00008)
    assert f["temp"]["model_coefficients"][0] == pytest.approx(-0.004, abs=0.0006)

def test_no_temperature_effect_is_not_retained(tmp_path):
    rows, meta = study(tmp_path, temp_effect=False)
    t = e2.run_e2(rows, meta, "SIMULATED")["factors"]["temp"]
    assert t["decision"] == "VALIDITY_FLAG_ONLY" and not t["retained"] and "within repeatability" in t["reason"]

def test_effect_smaller_than_noise_is_not_retained(tmp_path):
    rows, meta = study(tmp_path, noise_pct=6.0, temp_k=-0.0004)
    t = e2.run_e2(rows, meta, "SIMULATED")["factors"]["temp"]
    assert t["decision"] == "VALIDITY_FLAG_ONLY"

def test_k_rep_makes_the_rule_stricter(tmp_path):
    rows, meta = study(tmp_path)
    r = e2.run_e2(rows, meta, "SIMULATED", e2.E2Config(k_rep=1000.0))
    assert all(f["decision"] == "VALIDITY_FLAG_ONLY" for f in r["factors"].values())

def test_simulated_evidence_never_recommends_validated_flag(tmp_path):
    rows, meta = study(tmp_path)
    f = e2.run_e2(rows, meta, "SIMULATED")["factors"]["tilt"]
    assert f["retained"] and f["profile_recommendation"]["validated"] is False and "SIMULATED" in f["profile_recommendation"]["reason"]

def test_real_evidence_that_passes_recommends_validated(tmp_path):
    rows, meta = study(tmp_path)
    f = e2.run_e2(rows, meta, "REAL")["factors"]["tilt"]               # same rows, caller states REAL (unit test of the rule only)
    assert f["profile_recommendation"]["validated"] is True and len(f["profile_recommendation"]["coefficients"]) == 2

def test_heldout_conditions_are_not_in_training(tmp_path):
    rows, meta = study(tmp_path)
    t = e2.run_e2(rows, meta, "SIMULATED")["factors"]["tilt"]
    assert not set(t["train_conditions"]) & set(t["heldout_conditions"]) and t["heldout_conditions"]
    assert all(c["role"] == "heldout" for c in t["conditions"] if c["condition_id"] in t["heldout_conditions"])

def test_too_few_conditions_or_no_repeats(tmp_path):
    rows, meta = study(tmp_path)
    few = [r for r in rows if not (r["factor"] == "tilt" and r["condition_id"] in ("tilt_10", "tilt_15", "tilt_20", "tilt_25", "tilt_30"))]
    assert e2.run_e2(few, meta, "SIMULATED")["factors"]["tilt"]["decision"] == "INSUFFICIENT_DATA"
    one = [r for r in rows if not (r["factor"] == "temp" and r["condition_id"] == "temp_25" and r["repeat"] != "1")]
    assert e2.run_e2(one, meta, "SIMULATED")["factors"]["temp"]["decision"] == "INSUFFICIENT_DATA"

def test_missing_factor_and_unknown_factor(tmp_path):
    rows, meta = study(tmp_path)
    only = [r for r in rows if r["factor"] == "tilt"] + [dict(rows[0], factor="humidity")]
    r = e2.run_e2(only, meta, "SIMULATED")
    assert r["factors"]["temp"]["decision"] == "NO_DATA" and r["verdict"] == "PARTIAL" and any("humidity" in w for w in r["warnings"])

def test_invalid_samples_rejected(tmp_path):
    rows, meta = study(tmp_path)
    for r in rows[:5]: r["valid"] = "0"
    t = e2.run_e2(rows, meta, "SIMULATED")["factors"]["tilt"]
    assert t["n_invalid_rejected"] == 5

def test_nominal_condition_missing(tmp_path):
    rows, meta = study(tmp_path)
    rows = [r for r in rows if r["condition_id"] != "temp_25"]
    assert e2.run_e2(rows, meta, "SIMULATED")["factors"]["temp"]["decision"] in ("NO_DATA", "INSUFFICIENT_DATA")

def test_reported_heldout_error_is_computed_from_heldout_conditions_only(tmp_path):
    rows, meta = study(tmp_path)
    for fac in ("tilt", "temp"):
        f = e2.run_e2(rows, meta, "SIMULATED")["factors"][fac]
        held = [c for c in f["conditions"] if c["role"] == "heldout"]; train = [c for c in f["conditions"] if c["role"] == "train"]
        assert held and train and len(held) == len(f["heldout_conditions"])
        assert f["heldout"]["error_off_pct"] == pytest.approx(sum(c["error_off_pct"] for c in held) / len(held))
        assert f["heldout"]["error_on_pct"] == pytest.approx(sum(c["error_on_pct"] for c in held) / len(held))
        assert f["heldout"]["n_items"] == 3 * len(held)                      # 3 levels per condition
