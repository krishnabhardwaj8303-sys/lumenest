"""Report envelope + JSON / CSV / Markdown export, source-separated.

Files: <data>/<simulated|real>/reports/<sim|real>_<kind>_<UTC stamp>_<hash8>.{json,csv,md}
The CSV goes through the Phase-3 DatasetWriter, so it carries the '# source=' header and the folder/name rules."""
import datetime
import hashlib
import json
import os
import re
from typing import Dict, List, Optional

from lumenest.datasets import DatasetWriter, DatasetSourceError
from . import ANALYSIS_VERSION
from .studyio import StudyError, parse_source, SRC_NAME

SAFE_ID = re.compile(r"^(sim|real)_(e[123]|cal|rel)_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$")


def reports_dir(data_root: str, source) -> str:
    return os.path.join(data_root, "simulated" if parse_source(source) == 0 else "real", "reports")


def envelope(kind: str, source, result: dict, inputs: Dict[str, str], params: dict, now: Optional[datetime.datetime] = None) -> dict:
    src = parse_source(source)
    if result.get("source") != SRC_NAME[src]:
        raise StudyError("result source %r does not match report source %s" % (result.get("source"), SRC_NAME[src]))
    now = now or datetime.datetime.now(datetime.timezone.utc)
    body = json.dumps({"k": kind, "r": result, "i": inputs, "p": params}, sort_keys=True, default=str)
    h = hashlib.sha256(body.encode()).hexdigest()[:8]
    rid = "%s_%s_%s_%s" % ("sim" if src == 0 else "real", kind.lower(), now.strftime("%Y%m%d_%H%M%S"), h)
    return {"report_id": rid, "kind": kind, "source": SRC_NAME[src], "created_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool_version": ANALYSIS_VERSION, "inputs_sha256": inputs, "params": params, "result": result,
            "disclaimer": ("SIMULATED data: every number is produced by the software simulator and is NOT a measurement."
                           if src == 0 else "Bench study, not a medical device. Claims are limited to the stated scope.")}


def _tables(rep: dict):
    """Flat table(s) for CSV: list of (columns, rows)."""
    r, k = rep["result"], rep["kind"]
    if k == "E1":
        cols = ["level_id", "n_total", "n_valid", "n_rejected", "mean_rel", "sd_rel", "cv_pct", "reference"]
        return cols, [dict(l) for l in r["levels"]]
    if k == "E2":
        cols = ["factor", "condition_id", "x", "role", "mean_ratio", "factor_applied", "error_off_pct", "error_on_pct"]
        rows = []
        for fac, f in r["factors"].items():
            for c in f.get("conditions", []):
                rows.append(dict(c, factor=fac))
        return cols, rows
    if k == "E3":
        cols = ["level_id", "reference", "truth", "device", "in_guard_band", "agrees"]
        return cols, [dict(l) for l in r["levels"]]
    if k in ("CAL", "REL"):
        return r.get("csv_columns", ["item", "value"]), r.get("csv_rows", [])
    raise StudyError("unknown report kind %s" % k)


def to_markdown(rep: dict) -> str:
    r, k = rep["result"], rep["kind"]
    L = ["# Lumenest %s report" % k, "", "**Data source: %s**" % rep["source"], "", "> " + rep["disclaimer"], "",
         "- report id: `%s`" % rep["report_id"], "- created: %s" % rep["created_utc"],
         "- verdict: **%s** (%s)" % (r.get("verdict", "n/a"), r.get("verdict_scope", ""))]
    if r.get("claim"):
        L.append("- claim scope: %s" % r["claim"].get("scope", ""))
    for name, digest in rep["inputs_sha256"].items():
        L.append("- input `%s` sha256 `%s`" % (name, digest[:16]))
    L.append("")
    if k == "E1":
        rp = r["repeatability"]
        L += ["## Repeatability", "pooled CV: %s %%" % ("%.2f" % rp["pooled_cv_pct"] if rp["pooled_cv_pct"] is not None else "n/a"), ""]
        if r.get("heldout"):
            h = r["heldout"]
            L += ["## Accuracy (held-out levels)", "mean error %.2f %% (target <= %.0f), worst %.2f %% (target <= %.0f)" % (
                h["mean_abs_pct_error"], r["targets"]["mean_pct"], h["worst_abs_pct_error"], r["targets"]["worst_pct"]),
                "leave-one-out mean error %.2f %%" % r["loo"]["mean_abs_pct_error"], ""]
    elif k == "E2":
        for fac, f in r["factors"].items():
            L.append("## %s: %s" % (fac, f.get("decision")))
            L.append(f.get("reason", ""))
            if f.get("heldout"):
                h = f["heldout"]; L.append("held-out error OFF %.2f %% / ON %.2f %%, repeatability %.2f %%" % (
                    h["error_off_pct"], h["error_on_pct"], f["repeatability_cv_pct"]))
            L.append("")
    elif k == "E3":
        cm = r["confusion_matrix"]
        L += ["## Confusion matrix (rows: reference truth, columns: device)", "", "| | PASS | FAIL | NO_DECISION |", "|---|---|---|---|",
              "| PASS | %d | %d | %d |" % tuple(cm["PASS"]), "| FAIL | %d | %d | %d |" % tuple(cm["FAIL"]), "",
              "levels %d (guard band %d, scored %d); agreement %s %% (95 %% CI %.1f-%.1f)" % (
                  r["n_levels"], r["n_guard_band"], r["n_scored"],
                  "%.1f" % r["agreement_pct"] if r["agreement_pct"] is not None else "n/a", *r["agreement_ci95_pct"]), ""]
    if r.get("summary_lines"):
        L += r["summary_lines"] + [""]
    if r.get("warnings"):
        L += ["## Warnings"] + ["- " + w for w in r["warnings"]]
    return "\n".join(L) + "\n"


def save_report(rep: dict, data_root: str) -> Dict[str, str]:
    d = reports_dir(data_root, rep["source"])
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, rep["report_id"])
    json.dump(rep, open(base + ".json", "w"), indent=1, default=str)
    cols, rows = _tables(rep)
    src = parse_source(rep["source"])
    with DatasetWriter(base + ".csv", src, ["source"] + [c for c in cols if c != "source"]) as w:
        for row in rows:
            w.write(dict(row, source=rep["source"]))
    open(base + ".md", "w").write(to_markdown(rep))
    return {"json": base + ".json", "csv": base + ".csv", "md": base + ".md"}


def load_report(data_root: str, report_id: str, expect) -> dict:
    exp = parse_source(expect)
    if not SAFE_ID.match(report_id):
        raise StudyError("bad report id")
    if (exp == 0) != report_id.startswith("sim_"):
        raise StudyError("report %s is not a %s report" % (report_id, SRC_NAME[exp]))
    p = os.path.join(reports_dir(data_root, exp), report_id + ".json")
    if not os.path.exists(p):
        raise StudyError("report %s not found" % report_id)
    rep = json.load(open(p))
    if rep.get("source") != SRC_NAME[exp]:
        raise StudyError("report file source mismatch")
    return rep


def report_path(data_root: str, report_id: str, expect, ext: str) -> str:
    load_report(data_root, report_id, expect)                      # validates id + source
    if ext not in ("json", "csv", "md"):
        raise StudyError("bad export format")
    return os.path.join(reports_dir(data_root, expect), "%s.%s" % (report_id, ext))


def list_reports(data_root: str, expect) -> List[dict]:
    exp = parse_source(expect); d = reports_dir(data_root, exp)
    out = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d), reverse=True):
            if f.endswith(".json") and SAFE_ID.match(f[:-5]):
                try:
                    rep = json.load(open(os.path.join(d, f)))
                except ValueError:
                    continue
                if rep.get("source") != SRC_NAME[exp]:
                    continue
                out.append({"report_id": rep["report_id"], "kind": rep["kind"], "source": rep["source"], "created_utc": rep["created_utc"],
                            "verdict": rep["result"].get("verdict"), "verdict_scope": rep["result"].get("verdict_scope")})
    return out
