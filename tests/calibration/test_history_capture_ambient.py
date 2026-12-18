import json, os, pytest, random
from types import SimpleNamespace as NS
from lumenest.types import Validity, AlertState
from lumenest_calib.history import CalibrationHistory, HistoryError
from lumenest_calib import capture as C, ambient

# ------------------------------------------------------------------ history
def hist(tmp_path, src="SIMULATED"): return CalibrationHistory(str(tmp_path / "h.jsonl"), src)

def test_history_chain_verifies_and_numbers_entries(tmp_path):
    h = hist(tmp_path)
    for i in range(5): h.append("ev", i=i)
    v = h.verify(); assert v == {"ok": True, "entries": 5, "problems": []}
    e = h.read(); assert [x["seq"] for x in e] == [1, 2, 3, 4, 5] and e[0]["prev"] == "0" * 64 and e[1]["prev"] == e[0]["hash"]

def test_history_detects_modification_deletion_reordering_and_foreign_source(tmp_path):
    h = hist(tmp_path)
    for i in range(4): h.append("ev", i=i)
    lines = open(h.path).read().splitlines()
    def write(ls): open(h.path, "w").write("\n".join(ls) + "\n")
    write([lines[0], lines[1].replace('"i": 1', '"i": 9'), lines[2], lines[3]]); assert not h.verify()["ok"] and "modified" in h.verify()["problems"][0]
    write([lines[0], lines[2], lines[3]]); v = h.verify(); assert not v["ok"] and any("chain broken" in p or "sequence" in p for p in v["problems"])
    write([lines[0], lines[2], lines[1], lines[3]]); assert not h.verify()["ok"]
    write(lines[:3]); assert h.verify()["ok"]                                  # truncating the TAIL is not detectable by a chain alone (documented limit)
    write(lines); other = CalibrationHistory(h.path, "REAL"); assert not other.verify()["ok"] and "source" in other.verify()["problems"][0]

def test_history_rejects_bad_source_and_garbage_lines(tmp_path):
    with pytest.raises(HistoryError): CalibrationHistory(str(tmp_path / "x"), "MARS")
    h = hist(tmp_path); h.append("a"); open(h.path, "a").write("not json\n")
    assert h.verify()["ok"] is False

# ------------------------------------------------------------------ capture gates
def out(validity=Validity.VALID, alert=AlertState.NORMAL, rel=100.0): return NS(validity=int(validity), alert_state=int(alert), relative_response=rel)

def test_sample_ok_rules_and_reasons():
    assert C.sample_ok(out()) is None and C.sample_ok(out(alert=AlertState.LOW_IRRADIANCE)) is None      # low light is a legitimate calibration level
    assert C.sample_ok(out(Validity.SATURATED)) == "validity_saturated" and C.sample_ok(out(Validity.AMBIENT_CONTAMINATED)) == "validity_ambient_contaminated"
    for a in (AlertState.REPOSITION, AlertState.INVALID, AlertState.SENSOR_FAULT, AlertState.INITIALIZING, AlertState.SATURATED):
        assert C.sample_ok(out(alert=a)) == "alert_" + a.name.lower()
    assert C.sample_ok(out(rel=0.0)) == "no_response" and C.sample_ok(out(rel=float("nan"))) == "no_response"

def samples(n, f, noise=0.0, seed=1, temp=lambda i: 25.0):
    r = random.Random(seed)
    return [{"t_ms": i * 1000, "rel": f(i) * (1 + r.gauss(0, noise)), "tilt": 0.5, "temp_c": temp(i)} for i in range(n)]

def test_clean_level_passes_with_hand_computed_cv():
    lv = C.summarise("L", 10.0, [{"t_ms": i * 1000, "rel": v, "tilt": 0, "temp_c": 25.0} for i, v in enumerate([100, 101, 99] * 10)], {}, C.CaptureConfig())
    assert lv["quality_ok"] and lv["mean_rel"] == pytest.approx(100.0) and lv["cv_pct"] == pytest.approx(0.8305, abs=1e-3) and lv["valid_fraction"] == 1.0

def test_noise_above_limit_is_flagged():
    lv = C.summarise("L", 1, samples(40, lambda i: 100.0, noise=0.05), {}, C.CaptureConfig()); assert not lv["quality_ok"] and any("noise CV" in p for p in lv["problems"])

def test_real_drift_is_flagged_but_pure_noise_is_not():
    ramp = C.summarise("L", 1, samples(60, lambda i: 100.0 * (1 + 0.004 * i / 1.0 * 1.0), noise=0.002), {}, C.CaptureConfig())      # +0.4 %/s = 24 %/min
    assert any("drift" in p for p in ramp["problems"]) and abs(ramp["drift_pct_per_min"]) > 20
    flagged = sum(1 for seed in range(300) if any("drift" in p for p in
                  C.summarise("L", 1, samples(20, lambda i: 100.0, noise=0.01, seed=seed), {}, C.CaptureConfig())["problems"]))
    assert flagged / 300 < 0.02                                   # flat signal + 1 % noise: false drift alarms stay rare (3-sigma rule)

def test_temperature_movement_valid_fraction_and_min_samples_are_flagged():
    lv = C.summarise("L", 1, samples(40, lambda i: 100.0, temp=lambda i: 25 + i * 0.1), {}, C.CaptureConfig()); assert any("temperature moved" in p for p in lv["problems"])
    lv = C.summarise("L", 1, samples(10, lambda i: 100.0), {"alert_reposition": 10}, C.CaptureConfig()); assert any("valid fraction" in p for p in lv["problems"]) and lv["n_rejected"] == 10
    lv = C.summarise("L", 1, samples(5, lambda i: 100.0), {}, C.CaptureConfig()); assert any("only 5 valid" in p for p in lv["problems"])
    lv = C.summarise("L", 1, [], {"validity_sensor_fault": 7}, C.CaptureConfig()); assert not lv["quality_ok"] and lv["problems"] == ["no usable samples"]

# ------------------------------------------------------------------ ambient rule
def test_ambient_rule_conforms_at_the_configured_threshold():
    r = ambient.conformance()
    assert r["verdict"] == "CONSISTENT" and r["source"] == "SIMULATED" and r["claim"]["physical_units_allowed"] is False
    flagged = {x["ambient_fraction"]: x["flagged"] for x in r["rows"]}
    assert flagged[0.20] is False and flagged[0.21] is True and flagged[0.19] is False and flagged[0.9] is True
    assert r["not_measured_flagged"] is False and "NOT flagged" in r["warnings"][0]

def test_ambient_conformance_follows_a_changed_threshold():
    from lumenest.validation import ValidationConfig
    r = ambient.conformance(ValidationConfig(ambient_fraction_max=0.10)); flagged = {x["ambient_fraction"]: x["flagged"] for x in r["rows"]}
    assert flagged[0.10] is False and flagged[0.15] is True and r["verdict"] == "CONSISTENT"

def test_labelled_evaluation_confusion_matrix():
    rows = ([{"clear": 20000, "ambient_clear": 8000, "contaminated": 1}] * 6 + [{"clear": 20000, "ambient_clear": 1000, "contaminated": 1}] * 2 +   # 2 missed
            [{"clear": 20000, "ambient_clear": 500, "contaminated": 0}] * 9 + [{"clear": 20000, "ambient_clear": 6000, "contaminated": 0}])           # 1 false alarm
    r = ambient.evaluate_labelled(rows, "SIMULATED")
    assert r["confusion"] == {"TP": 6, "FN": 2, "FP": 1, "TN": 9} and r["sensitivity_pct"] == 75.0 and r["specificity_pct"] == 90.0
    assert ambient.evaluate_labelled(rows[:6], "REAL")["verdict"] == "INSUFFICIENT_DATA"
    with pytest.raises(ValueError): ambient.evaluate_labelled([{"clear": "x"}], "REAL")

# ---- an attacker who recomputes the hashes: only the chain / sequence checks can catch these
def _rewrite(h, mutate):
    from lumenest_calib.history import _h
    es = h.read(); mutate(es)
    for e in es: e["hash"] = _h(e)
    open(h.path, "w").write("\n".join(json.dumps(e, sort_keys=True) for e in es) + "\n")

def test_history_chain_link_is_checked_independently_of_the_content_hash(tmp_path):
    h = hist(tmp_path)
    for i in range(4): h.append("ev", i=i)
    _rewrite(h, lambda es: es[2].__setitem__("prev", "f" * 64))                      # hash recomputed, link falsified
    v = h.verify(); assert not v["ok"] and any("chain broken" in p for p in v["problems"])

def test_history_sequence_is_checked_independently_of_hashes_and_links(tmp_path):
    h = hist(tmp_path)
    for i in range(4): h.append("ev", i=i)
    def renumber(es):
        es[1]["seq"] = 7
        from lumenest_calib.history import _h
        es[1]["hash"] = _h(es[1]); es[2]["prev"] = es[1]["hash"]                      # keep hashes and links self-consistent
    _rewrite(h, renumber)
    v = h.verify(); assert not v["ok"] and any("sequence" in p for p in v["problems"])

def test_a_significant_but_small_drift_is_not_reported():
    ramp = [{"t_ms": i * 1000, "rel": 100.0 * (1 + 0.0000833 * i), "tilt": 0, "temp_c": 25.0} for i in range(60)]     # +0.5 %/min, no noise
    lv = C.summarise("L", 1, ramp, {}, C.CaptureConfig())
    assert 0.4 < lv["drift_pct_per_min"] < 0.6 and not any("drift" in p for p in lv["problems"]) and lv["quality_ok"]
