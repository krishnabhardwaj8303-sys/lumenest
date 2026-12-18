import os, json, pytest
from lumenest.calibration import import_profile_json, export_compact, default_relative_profile, Unit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PDIR = os.path.join(ROOT, "config", "profiles")


def test_shipped_default_profile_loads_and_is_relative_only():
    p = import_profile_json(open(os.path.join(PDIR, "uncalibrated_relative.json")).read())
    assert p.unit == Unit.RELATIVE and not p.physical_allowed and p.data_source == "NONE"
    assert p.poly == [0.0, 1.0] and not p.reference.calibrated_against_reference


def test_every_shipped_profile_is_valid_and_none_claims_physical_units_without_real_reference():
    for f in os.listdir(PDIR):
        if f.endswith(".json"):
            p = import_profile_json(open(os.path.join(PDIR, f)).read())
            if p.physical_allowed:
                assert p.data_source == "REAL" and p.reference.instrument and p.reference.serial


def test_compact_file_matches_json_profile():
    assert open(os.path.join(PDIR, "uncalibrated_relative.compact.txt")).read() == export_compact(default_relative_profile())
