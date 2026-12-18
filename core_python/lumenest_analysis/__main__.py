"""CLI:  python -m lumenest_analysis <demo|e1|e2|e3|commit> ...   (run from the project root with core_python on PYTHONPATH,
or use  python run_analysis.py ...)"""
import argparse
import json
import os
import sys

from lumenest.types import DataSource
from . import e1, e2, e3, report, synth
from .studyio import StudyError, load_study, sha256_file, parse_source

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lumenest-analysis", description="E1/E2/E3 evidence pipelines (bench study)")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"))
    sp = ap.add_subparsers(dest="cmd", required=True)
    d = sp.add_parser("demo", help="write SIMULATED demo studies into data/simulated/studies"); d.add_argument("--seed", type=int, default=1)
    for name in ("e1", "e2"):
        p = sp.add_parser(name); p.add_argument("file"); p.add_argument("--source", required=True, choices=("simulated", "real"))
    p3 = sp.add_parser("e3"); p3.add_argument("device"); p3.add_argument("reference"); p3.add_argument("--source", required=True, choices=("simulated", "real"))
    p3.add_argument("--threshold", type=float, required=True); p3.add_argument("--guard-pct", type=float, default=10.0)
    c = sp.add_parser("commit", help="freeze E3 device results before unblinding"); c.add_argument("device"); c.add_argument("--source", required=True, choices=("simulated", "real"))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "demo":
            files = synth.make_demo_studies(os.path.join(a.data_dir, "simulated", "studies"), a.seed)
            print("SIMULATED demo studies written:"); [print("  ", v) for v in files.values()]; return 0
        if a.cmd == "commit":
            print(json.dumps(e3.commit_device_results(a.device, a.source), indent=1)); return 0
        src = parse_source(a.source)
        if a.cmd == "e3":
            res = e3.run_e3(a.device, a.reference, src, e3.E3Config(threshold=a.threshold, guard_pct=a.guard_pct))
            inputs = {os.path.basename(a.device): sha256_file(a.device), os.path.basename(a.reference): sha256_file(a.reference)}
            kind, params = "E3", res["config"]
        else:
            fn, req = (e1.run_e1, e1.REQUIRED) if a.cmd == "e1" else (e2.run_e2, e2.REQUIRED)
            rows, meta = load_study(a.file, src, req)
            res = fn(rows, meta, src); inputs = {os.path.basename(a.file): sha256_file(a.file)}
            kind, params = a.cmd.upper(), res["config"]
        rep = report.envelope(kind, src, res, inputs, params)
        paths = report.save_report(rep, a.data_dir)
        print("%s  source=%s  verdict=%s (%s)\n  %s" % (kind, rep["source"], res.get("verdict"), res.get("verdict_scope"), res.get("claim", {}).get("scope", "")))
        for k, v in paths.items(): print("  %-4s %s" % (k, v))
        return 0
    except StudyError as e:
        print("ERROR:", e, file=sys.stderr); return 2


if __name__ == "__main__":
    sys.exit(main())
