import math, os, pytest
from lumenest_analysis import e1, stats
from lumenest_analysis.studyio import StudyError, write_study, load_study

def mk(levels, repeats=3, k=1.0, noise=None, ref_scale=1.0):
    """rows with rel = k*ref (optionally perturbed per level by relative factors in `noise`)"""
    rows = []
    for i, ref in enumerate(levels):
        f = (noise or {}).get(i, 1.0)
        for r in range(repeats):
            rows.append({"level_id": "L%d" % i, "repeat": r, "rel_response": str(k * ref * f * (1 + (r - 1) * 0.001)), "reference": str(ref * ref_scale), "valid": "1"})
    return rows

LV = [10, 20, 30, 40, 50, 60, 70, 80]
META_OK = {"reference": {"instrument": "RadX", "serial": "123", "calibration_date": "2026-01-01"}}

def test_perfect_linear_data_has_tiny_error_and_target_met():
    r = e1.run_e1(mk(LV), META_OK, "REAL")
    assert r["verdict"] == "TARGET_MET" and r["heldout"]["mean_abs_pct_error"] < 0.2
    assert r["claim"]["physical_units_allowed"] is True and r["verdict_scope"] == "REAL"

def test_repeatability_pooled_cv_matches_hand_computation():
    rows = []
    for lid, vals in (("A", [100, 102, 98]), ("B", [50, 50, 50])):
        for v in vals: rows.append({"level_id": lid, "rel_response": str(v), "reference": "1", "valid": "1"})
    r = e1.run_e1(rows, {}, "SIMULATED")
    cvA = 2.0 / 100 * 100                     # sd of (100,102,98) = 2.0, mean 100
    assert r["repeatability"]["pooled_cv_pct"] == pytest.approx(math.sqrt((cvA ** 2 + 0) / 2))
    assert r["repeatability"]["max_cv_pct"] == pytest.approx(2.0)

@pytest.mark.parametrize("mean,worst,exp", [(7.0, 12.0, "TARGET_MET"), (7.01, 10, "PHYSICAL_ALLOWED_TARGET_NOT_MET"),
                                            (5, 12.01, "PHYSICAL_ALLOWED_TARGET_NOT_MET"), (15.0, 20, "PHYSICAL_ALLOWED_TARGET_NOT_MET"),
                                            (15.01, 15.5, "RELATIVE_ONLY")])
def test_verdict_boundaries(mean, worst, exp):
    assert e1.classify(mean, worst, e1.E1Config()) == exp

def test_large_nonlinearity_gives_relative_only():
    noise = {i: (1.0 + 0.5 * (i % 2)) for i in range(8)}          # +-50 % level-to-level scatter
    r = e1.run_e1(mk(LV, noise=noise), META_OK, "REAL")
    assert r["verdict"] == "RELATIVE_ONLY" and r["claim"]["physical_units_allowed"] is False

def test_invalid_samples_are_rejected_and_counted():
    rows = mk(LV); rows[0]["valid"] = "0"; rows[0]["rel_response"] = "999999"; rows[1]["valid"] = "0"
    r = e1.run_e1(rows, META_OK, "REAL")
    assert r["n_invalid_rejected"] == 2 and r["levels"][0]["n_valid"] == 1
    assert r["heldout"]["mean_abs_pct_error"] < 1.0               # the 999999 outlier did not leak in

def test_no_reference_column_values_gives_NO_REFERENCE():
    rows = mk(LV)
    for r in rows: r["reference"] = ""
    out = e1.run_e1(rows, META_OK, "REAL")
    assert out["verdict"] == "NO_REFERENCE" and out["claim"]["physical_units_allowed"] is False and out["fit"] is None
    assert out["repeatability"]["pooled_cv_pct"] is not None      # repeatability still reported

def test_real_data_without_reference_metadata_cannot_claim_physical_units():
    r = e1.run_e1(mk(LV), {}, "REAL")
    assert r["verdict"] == "NO_REFERENCE" and r["claim"]["physical_units_allowed"] is False
    assert any("metadata" in w for w in r["warnings"])
    r2 = e1.run_e1(mk(LV), {"reference": {"instrument": "RadX", "serial": "1"}}, "REAL")   # no calibration date
    assert r2["claim"]["physical_units_allowed"] is False

def test_simulated_data_never_allows_physical_claim_even_when_perfect():
    r = e1.run_e1(mk(LV), META_OK, "SIMULATED")
    assert r["verdict"] == "TARGET_MET" and r["verdict_scope"] == "SIMULATED_ONLY"
    assert r["claim"]["physical_units_allowed"] is False and "SIMULATED" in r["claim"]["scope"]

def test_insufficient_levels():
    r = e1.run_e1(mk([10, 20, 30]), META_OK, "REAL")
    assert r["verdict"] == "INSUFFICIENT_DATA" and r["claim"]["physical_units_allowed"] is False

def test_zero_or_negative_reference_is_an_error():
    with pytest.raises(StudyError): e1.run_e1(mk([0, 10, 20, 30, 40, 50, 60]), META_OK, "REAL")

def test_non_numeric_cell_reports_row():
    rows = mk(LV); rows[3]["rel_response"] = "abc"
    with pytest.raises(StudyError, match="row 5"): e1.run_e1(rows, META_OK, "REAL")

def test_split_is_deterministic_and_heldout_disjoint_from_train():
    a = e1.run_e1(mk(LV), META_OK, "REAL"); b = e1.run_e1(mk(LV), META_OK, "REAL")
    assert a["fit"] == b["fit"] and not set(a["fit"]["train_levels"]) & set(a["fit"]["heldout_levels"])
    assert a["fit"]["n_train"] + a["fit"]["n_heldout"] == 8

def test_heldout_error_value_matches_independent_computation():
    from lumenest.calibration import fit_polynomial, poly_eval
    noise = {2: 1.10, 5: 0.93}
    rows = mk(LV, noise=noise, repeats=1)
    r = e1.run_e1(rows, META_OK, "REAL")
    lv = {x["level_id"]: x for x in r["levels"]}
    tr = r["fit"]["train_levels"]; ho = r["fit"]["heldout_levels"]
    c = fit_polynomial([lv[i]["mean_rel"] for i in tr], [lv[i]["reference"] for i in tr], 1)
    errs = [abs(poly_eval(c, lv[i]["mean_rel"]) - lv[i]["reference"]) / lv[i]["reference"] * 100 for i in ho]
    assert r["heldout"]["mean_abs_pct_error"] == pytest.approx(sum(errs) / len(errs))
    assert r["heldout"]["worst_abs_pct_error"] == pytest.approx(max(errs))

def test_quadratic_fit_removes_curvature():
    rows = []
    for i, rel in enumerate([5, 10, 15, 20, 25, 30, 35, 40, 45, 50]):
        ref = 1.2 * rel + 0.02 * rel * rel                       # reference is exactly quadratic in the device response
        for r in range(3): rows.append({"level_id": "L%d" % i, "rel_response": str(rel), "reference": str(ref), "valid": "1"})
    lin = e1.run_e1(rows, META_OK, "REAL", e1.E1Config(degree=1)); quad = e1.run_e1(rows, META_OK, "REAL", e1.E1Config(degree=2))
    assert quad["heldout"]["mean_abs_pct_error"] < 1e-6 < lin["heldout"]["mean_abs_pct_error"]

def test_file_round_trip_with_source_check(tmp_path):
    p = str(tmp_path / "simulated" / "sim_e1_x.csv")
    write_study(p, "SIMULATED", ["source", "level_id", "rel_response", "reference", "valid"],
                [dict(source="SIMULATED", level_id="L%d" % i, rel_response=i * 2.0, reference=i, valid=1) for i in range(1, 9)], {"note": "unit test"})
    rows, meta = load_study(p, "SIMULATED", e1.REQUIRED)
    assert len(rows) == 8 and meta["source"] == "SIMULATED"

def test_stats_helpers():
    assert stats.cv_pct([1]) is None and stats.stdev([5]) == 0.0
    lo, hi = stats.wilson_interval(19, 20); assert 75 < lo < 78 and 98 < hi < 100
    assert stats.wilson_interval(0, 0) == (0.0, 100.0)
    assert stats.fit_through_origin([1, 2, 3], [2, 4, 6], 1) == [pytest.approx(2.0)]
    c = stats.fit_through_origin([1, 2, 3, 4], [x * 0.5 - 0.1 * x * x for x in (1, 2, 3, 4)], 2)
    assert c == [pytest.approx(0.5), pytest.approx(-0.1)]
