"""A4 - calibration tests. Fit tests use exact synthetic polynomials with KNOWN answers
(unit-test inputs, not experimental data)."""
import json
import pytest
from lumenest.types import DataSource, Unit, LightReading
from lumenest.calibration import *
from lumenest.calibration import _check


REF_META = dict(instrument="Reference radiometer", model="TEST-MODEL", serial="TEST-123",
                calibration_date="2026-01-01", traceability="TEST-ONLY")


def lin_data(n=10):
    rel = [1.0 + i for i in range(n)]
    return rel, [2.0 * x + 1.0 for x in rel]            # exact: ref = 2*rel + 1


def test_relative_response_formula():
    # 500 counts, ATIME 219 -> 37*2.78 = 102.86 ms, gain 1
    assert relative_response(500, 1, 219) == pytest.approx(500 / 102.86)
    assert relative_response(500, 4, 219) == pytest.approx(500 / (102.86 * 4))


def test_poly_eval_horner():
    assert poly_eval([1, 2, 3], 2.0) == 1 + 4 + 12
    assert poly_eval([5.0], 9.0) == 5.0


def test_fit_recovers_exact_line_and_parabola():
    c = fit_polynomial([0, 1, 2, 3], [1, 3, 5, 7], 1)
    assert c == pytest.approx([1.0, 2.0])
    xs = [0, 1, 2, 3, 4]
    c2 = fit_polynomial(xs, [1 + 2 * x + 0.5 * x * x for x in xs], 2)
    assert c2 == pytest.approx([1.0, 2.0, 0.5])


def test_fit_rejects_bad_input():
    with pytest.raises(CalibrationError): fit_polynomial([1, 2], [1, 2], 2)
    with pytest.raises(CalibrationError): fit_polynomial([1, 1, 1], [1, 2, 3], 1)   # singular
    with pytest.raises(CalibrationError): fit_polynomial([1, 2, 3], [1, 2, 3], 4)


def test_split_is_deterministic_disjoint_and_nonempty():
    tr, ho = split_train_heldout(10, 0.3, seed=5)
    assert (tr, ho) == split_train_heldout(10, 0.3, seed=5)
    assert set(tr).isdisjoint(ho) and sorted(tr + ho) == list(range(10)) and len(ho) == 3
    assert len(split_train_heldout(4, 0.01)[1]) == 1
    with pytest.raises(CalibrationError): split_train_heldout(3)


def test_fit_report_exact_data_has_zero_error():
    rel, ref = lin_data()
    rep = fit_report(rel, ref, degree=1)
    assert rep.coeffs == pytest.approx([1.0, 2.0]) and rep.heldout_mean_abs_pct_error == pytest.approx(0, abs=1e-9)
    assert rep.n_train + rep.n_heldout == 10


def test_fit_report_percentage_error_by_hand():
    rel = [1, 2, 3, 4, 5, 6]
    ref = [10, 20, 30, 40, 50, 66]          # last point 10 % high; held out explicitly
    rep = fit_report(rel, ref, degree=1, heldout_idx=[5])
    assert rep.coeffs == pytest.approx([0.0, 10.0], abs=1e-9)
    assert rep.heldout_mean_abs_pct_error == pytest.approx(100 * 6 / 66)       # |60-66|/66
    with pytest.raises(CalibrationError): fit_report(rel, ref, heldout_idx=[0, 1, 2, 3, 4, 5])
    with pytest.raises(CalibrationError): fit_report(rel, [0] + ref[1:])


def test_default_profile_is_relative_and_has_no_conversion():
    p = default_relative_profile()
    assert not p.physical_allowed and p.unit == Unit.RELATIVE
    assert apply_calibration(p, 3.7) == (3.7, Unit.RELATIVE)           # identity, no invented factor


def test_simulated_data_can_never_give_physical_units():
    rel, ref = lin_data()
    p, rep = build_profile("sim", "bench", "0.1.0", 1, rel, ref, source=DataSource.SIMULATED,
                           reference_meta=REF_META)
    assert p.data_source == "SIMULATED" and not p.reference.calibrated_against_reference
    assert not p.physical_allowed
    assert apply_calibration(p, 4.0)[1] == Unit.RELATIVE


def test_real_data_with_complete_reference_gives_physical_units():
    rel, ref = lin_data()
    p, _ = build_profile("TEST_ONLY_real_fixture", "bench", "1.0.0", 1, rel, ref,
                         source=DataSource.REAL, reference_meta=REF_META)
    assert p.physical_allowed and p.unit == Unit.PHYSICAL
    v, u = apply_calibration(p, 4.0)
    assert v == pytest.approx(9.0) and u == Unit.PHYSICAL


@pytest.mark.parametrize("missing", ["instrument", "serial", "calibration_date"])
def test_incomplete_reference_metadata_blocks_physical_units(missing):
    rel, ref = lin_data()
    meta = dict(REF_META, **{missing: ""})
    p, _ = build_profile("t", "bench", "1.0.0", 1, rel, ref, source=DataSource.REAL, reference_meta=meta)
    assert not p.physical_allowed


def test_real_data_without_reference_meta_stays_relative():
    rel, ref = lin_data()
    p, _ = build_profile("t", "bench", "1.0.0", 1, rel, ref, source=DataSource.REAL)
    assert p.data_source == "REAL" and not p.physical_allowed


def test_error_above_15_percent_blocks_physical_units():
    rel = [1, 2, 3, 4, 5, 6]
    ref = [10, 20, 30, 40, 50, 66]
    p, rep = build_profile("t", "bench", "1.0.0", 1, rel, ref, source=DataSource.REAL,
                           reference_meta=REF_META, heldout_idx=[5])
    assert rep.heldout_mean_abs_pct_error < 15 and p.physical_allowed
    ref2 = [10, 20, 30, 40, 50, 80]          # 80 vs 60 -> 25 % error
    p2, rep2 = build_profile("t", "bench", "1.0.1", 1, rel, ref2, source=DataSource.REAL,
                             reference_meta=REF_META, heldout_idx=[5])
    assert rep2.heldout_mean_abs_pct_error > 15 and not p2.physical_allowed


def test_negative_physical_output_is_clamped_to_zero():
    p, _ = build_profile("TEST_ONLY_clamp", "bench", "1.0.0", 1, *lin_data(), source=DataSource.REAL,
                         reference_meta=REF_META)
    p.poly = [-5.0, 1.0]
    assert apply_calibration(finalize(p), 1.0)[0] == 0.0


def test_reference_claim_requires_real_source():
    p = CalibrationProfile("x", "y", data_source="SIMULATED")
    p.reference.calibrated_against_reference = True
    with pytest.raises(CalibrationError): finalize(p)


def test_json_roundtrip_preserves_everything_and_hash():
    p, _ = build_profile("roundtrip", "bench", "1.2.3", 4, *lin_data(), source=DataSource.REAL,
                         reference_meta=REF_META, created_utc="2026-12-09T00:00:00Z",
                         temperature=TemperatureModel(0.002, 25.0, False), tilt=TiltModel(0.001, 0.0, False))
    text = export_profile_json(p)
    q = import_profile_json(text)
    assert q.profile_version == "1.2.3" and q.revision == 4 and q.poly == p.poly
    assert q.reference.serial == "TEST-123" and q.content_hash == p.content_hash
    assert q.physical_allowed == p.physical_allowed


def test_tampering_is_detected():
    text = export_profile_json(default_relative_profile())
    d = json.loads(text); d["poly"] = [0.0, 99.0]
    with pytest.raises(CalibrationError, match="content_hash"):
        import_profile_json(json.dumps(d))


def test_malformed_input_is_rejected():
    for bad in ["not json", "{}", json.dumps({"schema_version": 99})]:
        with pytest.raises(CalibrationError): import_profile_json(bad)
    p = default_relative_profile()
    for field, val in [("channel", 7), ("sensor_gain_x", 3), ("sensor_atime", 300), ("profile_version", "1.2")]:
        q = CalibrationProfile("a", "b"); setattr(q, field, val)
        with pytest.raises(CalibrationError): finalize(q)


def test_hash_ignores_timestamp_but_not_coefficients():
    a = default_relative_profile(); b = default_relative_profile()
    b.created_utc = "2030-01-01T00:00:00Z"
    assert compute_hash(a) == compute_hash(b)
    b.poly = [0.0, 2.0]
    assert compute_hash(a) != compute_hash(b)


def test_store_versioning_switching_and_history():
    s = ProfileStore()
    a1 = finalize(CalibrationProfile("lampA", "A", profile_version="1.0.0"))
    a2 = finalize(CalibrationProfile("lampA", "A", profile_version="1.1.0", poly=[0.0, 2.0]))
    b1 = finalize(CalibrationProfile("lampB", "B", profile_version="1.0.0"))
    s.add(a1); s.add(a2); s.add(b1)
    assert s.ids() == ["lampA", "lampB"] and s.versions("lampA") == [("1.0.0", 1), ("1.1.0", 1)]
    assert s.active().profile_id == "lampA" and s.active().profile_version == "1.1.0"   # latest
    s.set_active("lampA", "1.0.0"); assert s.active().poly == [0.0, 1.0]                # pinned old version
    s.set_active("lampB"); assert s.active().profile_id == "lampB"
    with pytest.raises(CalibrationError): s.add(finalize(CalibrationProfile("lampA", "A", profile_version="1.0.0")))
    with pytest.raises(CalibrationError):      # 1.0.0 r2 is still older than 1.1.0 r1
        s.add(finalize(CalibrationProfile("lampA", "A", profile_version="1.0.0", revision=2)))
    s.add(finalize(CalibrationProfile("lampA", "A", profile_version="1.1.0", revision=2)))   # same version, newer revision
    assert s.versions("lampA")[-1] == ("1.1.0", 2)
    with pytest.raises(CalibrationError): s.set_active("nope")
    with pytest.raises(CalibrationError): s.set_active("lampA", "9.9.9")
    with pytest.raises(CalibrationError): ProfileStore().active()
