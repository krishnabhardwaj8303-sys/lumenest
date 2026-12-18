"""Mutation check: inject ONE deliberate bug at a time into a COPY of the project and run the given test directories.
A mutation that the tests do not notice is reported as MISSED (= a test gap).
Usage: python scripts/mutate.py scripts/mutations_p5.py [--out docs/test_evidence/mutation_p5.txt]
A mutation file defines TESTS = ["tests/analysis", ...] and MUTATIONS = [(name, file, old, new), ...]."""
import importlib.util, os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_one(spec, tests, ignore):
    name, rel, old, new = spec
    d = tempfile.mkdtemp(); dst = os.path.join(d, "p")
    shutil.copytree(HERE, dst, ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".pytest_cache", "screenshots", "*.zip", ".git"))
    fp = os.path.join(dst, rel); s = open(fp).read()
    if old not in s:
        shutil.rmtree(d, True); return name, "INVALID"
    open(fp, "w").write(s.replace(old, new, 1))
    r = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"] + tests, cwd=dst, capture_output=True, text=True)
    shutil.rmtree(d, True)
    return name, ("MISSED" if r.returncode == 0 else "detected")


def main():
    mf = sys.argv[1]; out = None
    if "--out" in sys.argv: out = sys.argv[sys.argv.index("--out") + 1]
    spec = importlib.util.spec_from_file_location("muts", mf); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    muts = m.MUTATIONS
    if "--slice" in sys.argv:                                  # --slice 0:15  (run a part; results are appended to --out)
        a, b = sys.argv[sys.argv.index("--slice") + 1].split(":"); muts = muts[int(a or 0):int(b or len(muts))]
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(lambda s: run_one(s, m.TESTS, None), muts))
    lines = ["%-9s: %s" % (st, n) for n, st in res]
    det = sum(1 for _, s in res if s == "detected"); bad = len(res) - det
    lines.append("mutations=%d detected=%d missed_or_invalid=%d" % (len(res), det, bad))
    print("\n".join(lines))
    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "a" if "--slice" in sys.argv else "w").write("\n".join(lines) + "\n")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
