"""Backward-compatibility guards (mechanical, not promises).
 1. Every Phase-3 file (core, C++ twin, golden vectors, Phase-3 tests, shipped relative profile) is byte-identical
    to the baseline recorded in baseline_manifest.json.
 2. No baseline test function was deleted or renamed."""
import hashlib, json, os, re
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAN = json.load(open(os.path.join(ROOT, "tests", "regression", "baseline_manifest.json")))


def test_phase3_files_are_byte_identical_to_baseline():
    bad = []
    for rel, digest in MAN["phase3_files"].items():
        p = os.path.join(ROOT, rel)
        if not os.path.isfile(p):
            bad.append("MISSING " + rel)
        elif hashlib.sha256(open(p, "rb").read()).hexdigest() != digest:
            bad.append("CHANGED " + rel)
    assert not bad, "Phase-3 code must stay untouched:\n" + "\n".join(bad)


def test_no_phase3_file_was_added_inside_frozen_core_dirs():
    known = set(MAN["phase3_files"])
    extra = []
    for top in ("core_python/lumenest", "firmware", "conformance/vectors"):
        for r, _, fs in os.walk(os.path.join(ROOT, top)):
            for f in fs:
                if f.endswith(".pyc") or "__pycache__" in r: continue
                rel = os.path.relpath(os.path.join(r, f), ROOT).replace(os.sep, "/")
                if rel not in known: extra.append(rel)
    assert not extra, "new files inside frozen Phase-3 directories: %s" % extra


def test_baseline_test_functions_still_exist():
    missing = []
    for nid in MAN["baseline_test_functions"]:
        path, name = nid.split("::", 1)
        name = name.split("::")[-1]
        p = os.path.join(ROOT, path)
        if not os.path.isfile(p) or not re.search(r"^\s*def %s\(" % re.escape(name), open(p).read(), re.M):
            missing.append(nid)
    assert not missing, "baseline tests deleted/renamed: %s" % missing[:10]


def test_manifest_is_substantial():
    assert len(MAN["phase3_files"]) >= 70 and len(MAN["baseline_test_functions"]) >= 250
