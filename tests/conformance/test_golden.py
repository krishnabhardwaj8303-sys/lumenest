"""Conformance: golden vectors are reproducible, cover every state, and the C++ core matches them."""
import collections, filecmp, os, shutil, subprocess, sys, tempfile
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VEC = os.path.join(ROOT, "conformance", "vectors")
sys.path.insert(0, os.path.join(ROOT, "conformance"))


def rows(name):
    return [l.rstrip("\n").split(",") for l in open(os.path.join(VEC, name)) if l.strip() and l[0] not in "#@"]


def test_vectors_regenerate_identically(tmp_path):
    import generate_golden
    generate_golden.main(str(tmp_path))
    names = sorted(os.listdir(VEC))
    assert names == sorted(os.listdir(tmp_path))
    for n in names:
        assert filecmp.cmp(os.path.join(VEC, n), os.path.join(tmp_path, n), shallow=False), n + " is stale: rerun conformance/generate_golden.py"


def test_validation_vectors_cover_every_validity_code_and_reason_bit():
    r = rows("validation.csv")
    assert {int(x[17]) for x in r} == {0, 1, 2, 3, 4}
    bits = 0
    for x in r: bits |= int(x[18])
    assert bits == 1 | 2 | 4 | 8 | 16 | 32 | 64


def test_engine_basic_covers_every_alert_state_and_validity():
    r = rows("engine_basic.csv")
    assert {int(x[33]) for x in r} == set(range(7))
    assert {int(x[16]) for x in r} == {0, 1, 2, 3, 4}
    assert {int(x[18]) for x in r} == {0, 1, 2, 3}            # all tilt states


def test_alert_vectors_cover_every_state_pattern_and_ack():
    r = rows("alerts.csv")
    assert {int(x[14]) for x in r} == set(range(7)) and {int(x[16]) for x in r} == {0, 1, 2, 3}
    assert any(x[19] == "1" for x in r) and any(x[19] == "0" for x in r)


def test_dose_vectors_cover_every_result_code():
    assert {int(x[7]) for x in rows("dose.csv")} == {-1, 0, 1, 2, 3}


def test_display_vectors_cover_all_alert_states():
    assert {int(x[0]) for x in rows("display.csv")} == set(range(7))


def test_physical_and_relative_units_both_present_in_calibration_vectors():
    assert {int(x[7]) for x in rows("calibration.csv")} == {1, 2}


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed (C++ conformance is optional on Windows)")
def test_cpp_core_matches_golden_vectors_and_passes_its_own_unit_tests(tmp_path):
    ft = os.path.join(ROOT, "firmware", "tests"); core = os.path.join(ROOT, "firmware", "lumenest_core", "src")
    for src, exe, args in [("conformance_runner.cpp", "runner", [VEC]), ("test_core.cpp", "unit", [])]:
        out = str(tmp_path / exe)
        b = subprocess.run(["g++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + core, "-I" + ft,
                            os.path.join(ft, src), "-o", out], capture_output=True, text=True)
        assert b.returncode == 0, b.stderr
        r = subprocess.run([out] + args, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-2000:]


def test_cpp_core_uses_no_heap_exceptions_or_stl():
    import re
    forbidden = re.compile(r"\bnew\s|\bmalloc\s*\(|\bcalloc\s*\(|\bdelete\s|\bthrow\b|\btry\s*\{|std::|#include\s*<(vector|string|map|iostream|memory)>|\bString\b")
    core = os.path.join(ROOT, "firmware", "lumenest_core", "src")
    for f in sorted(os.listdir(core)):
        for i, line in enumerate(open(os.path.join(core, f)), 1):
            code = line.split("//")[0]
            assert not forbidden.search(code), "%s:%d uses a construct that is not allowed in the device core: %s" % (f, i, line.strip())
