"""Create tests/regression/baseline_manifest.json from a pristine copy of the Phase-3/4 baseline.
Usage: python scripts/make_baseline_manifest.py <baseline_project_dir>
Records SHA-256 of every Phase-3 file (frozen forever) and every baseline pytest node id (never to be deleted)."""
import hashlib, json, os, subprocess, sys

base = os.path.abspath(sys.argv[1]); here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FROZEN = ["core_python/lumenest", "firmware", "conformance/generate_golden.py", "conformance/vectors",
          "tests/unit", "tests/integration", "tests/conformance", "tests/conftest.py",
          "config/profiles/uncalibrated_relative.json", "config/profiles/uncalibrated_relative.compact.txt"]
files = {}
for item in FROZEN:
    p = os.path.join(base, item)
    walk = [p] if os.path.isfile(p) else [os.path.join(r, f) for r, _, fs in os.walk(p) for f in fs]
    for f in walk:
        if "__pycache__" in f or f.endswith(".pyc"): continue
        files[os.path.relpath(f, base).replace(os.sep, "/")] = hashlib.sha256(open(f, "rb").read()).hexdigest()
out = subprocess.run([sys.executable, "-m", "pytest", "tests", "--collect-only", "-q", "-p", "no:cacheprovider"], cwd=base,
                     capture_output=True, text=True).stdout
ids = sorted({l.split("[")[0] for l in out.splitlines() if "::" in l})
json.dump({"note": "Generated from the Phase-4 baseline. Frozen Phase-3 hashes + baseline test ids.", "phase3_files": dict(sorted(files.items())),
           "baseline_test_functions": ids}, open(os.path.join(here, "tests/regression/baseline_manifest.json"), "w"), indent=1)
print(len(files), "frozen files;", len(ids), "baseline test functions")
