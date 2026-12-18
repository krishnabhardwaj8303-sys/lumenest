"""Validation of the ambient-light contamination rule (A2). The product has NO ambient compensation model: contaminated samples
are flagged and excluded, never corrected. This module checks (a) that the implemented rule flags exactly what the configured
threshold says (software conformance, SIMULATED) and (b) evaluates the rule against LABELLED samples from a real experiment
(room light on/off, lamp on) once such data exist: sensitivity, specificity, confusion matrix."""
from typing import List, Optional

from lumenest.types import LightReading, SensorStatus, DataSource, Validity
from lumenest.validation import validate_light_sample, ValidationConfig

FRACTIONS = (0.0, 0.05, 0.10, 0.15, 0.19, 0.20, 0.21, 0.25, 0.30, 0.40, 0.60, 0.90)


def _reading(clear: float, amb: float, src=DataSource.SIMULATED) -> LightReading:
    return LightReading(t_ms=0, status=SensorStatus.OK, clear=clear, red=clear * 0.04, green=clear * 0.15, blue=clear * 0.7, gain_x=1, atime=219,
                        ambient_clear=amb, source=src)


def conformance(cfg: Optional[ValidationConfig] = None, clear: float = 20000.0) -> dict:
    cfg = cfg or ValidationConfig()
    rows = []
    for f in FRACTIONS:
        r = validate_light_sample(_reading(clear, f * clear), cfg)
        expect = f > cfg.ambient_fraction_max
        rows.append({"ambient_fraction": f, "flagged": r.validity == Validity.AMBIENT_CONTAMINATED, "expected_flag": expect, "ok": (r.validity == Validity.AMBIENT_CONTAMINATED) == expect})
    nm = validate_light_sample(_reading(clear, -1.0), cfg)
    verdict = "CONSISTENT" if all(x["ok"] for x in rows) else "INCONSISTENT"
    return {"kind": "AMBIENT", "source": "SIMULATED", "verdict": verdict, "verdict_scope": "SIMULATED_ONLY", "threshold_fraction": cfg.ambient_fraction_max,
            "rows": rows, "not_measured_flagged": nm.validity == Validity.AMBIENT_CONTAMINATED,
            "warnings": ["Ambient light not measured (ambient_clear = -1) is NOT flagged: on hardware the sketch currently reports -1, so contamination "
                         "cannot be detected until a dark-reading procedure exists."] if nm.validity != Validity.AMBIENT_CONTAMINATED else [],
            "claim": {"physical_units_allowed": False, "scope": "software rule conformance only; the threshold itself is PROVISIONAL"}}


def evaluate_labelled(rows: List[dict], source: str, cfg: Optional[ValidationConfig] = None) -> dict:
    """rows: clear, ambient_clear, contaminated (0/1 truth from the experiment)."""
    cfg = cfg or ValidationConfig(); tp = fp = tn = fn = 0
    for i, r in enumerate(rows, start=2):
        try:
            clear, amb, truth = float(r["clear"]), float(r["ambient_clear"]), str(r["contaminated"]).strip() in ("1", "true", "True")
        except (KeyError, ValueError):
            raise ValueError("row %d: needs numeric clear, ambient_clear and contaminated 0/1" % i)
        flagged = validate_light_sample(_reading(clear, amb), cfg).validity == Validity.AMBIENT_CONTAMINATED
        tp += flagged and truth; fn += (not flagged) and truth; fp += flagged and (not truth); tn += (not flagged) and (not truth)
    pos, neg = tp + fn, tn + fp
    return {"kind": "AMBIENT", "source": source, "verdict_scope": "SIMULATED_ONLY" if source == "SIMULATED" else "REAL",
            "verdict": "EVALUATED" if pos and neg else "INSUFFICIENT_DATA", "confusion": {"TP": tp, "FN": fn, "FP": fp, "TN": tn},
            "sensitivity_pct": tp / pos * 100.0 if pos else None, "specificity_pct": tn / neg * 100.0 if neg else None, "n": len(rows),
            "warnings": [] if pos and neg else ["need both contaminated and clean samples"],
            "claim": {"physical_units_allowed": False, "scope": "labelled-sample evaluation of the flagging rule"}}
