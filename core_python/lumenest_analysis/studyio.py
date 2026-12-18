"""Loading study datasets with strict SIMULATED/REAL separation (re-uses Phase-3 `lumenest.datasets`).

A study file is a Phase-3 style dataset: first line '# source=SIMULATED|REAL', CSV header, rows with a `source`
column, file name sim_* / real_*, folder simulated / real. Optional sidecar `<file>.meta.json` holds reference
instrument metadata. Callers MUST state which source they expect."""
import hashlib
import json
import os
from typing import Dict, List, Tuple

from lumenest.types import DataSource
from lumenest.datasets import read_dataset, DatasetWriter, DatasetSourceError

SRC_NAME = {int(DataSource.SIMULATED): "SIMULATED", int(DataSource.REAL): "REAL"}


class StudyError(ValueError):
    pass


def parse_source(source) -> int:
    if isinstance(source, str):
        s = source.strip().upper()
        if s in ("SIMULATED", "SIM"):
            return int(DataSource.SIMULATED)
        if s == "REAL":
            return int(DataSource.REAL)
        raise StudyError("source must be 'SIMULATED' or 'REAL', got %r" % source)
    if int(source) in SRC_NAME:
        return int(source)
    raise StudyError("bad source %r" % (source,))


def meta_path(path: str) -> str:
    return (path[:-4] if path.endswith(".csv") else path) + ".meta.json"


def sha256_file(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def load_meta(path: str, expect: int) -> dict:
    mp = meta_path(path)
    if not os.path.exists(mp):
        return {}
    try:
        m = json.load(open(mp))
    except ValueError as e:
        raise StudyError("meta file %s is not valid JSON: %s" % (mp, e))
    if not isinstance(m, dict):
        raise StudyError("meta file %s must contain an object" % mp)
    if m.get("source") not in (None, SRC_NAME[expect]):
        raise StudyError("meta file says source=%s but %s was expected" % (m.get("source"), SRC_NAME[expect]))
    return m


def load_study(path: str, expect, required=()) -> Tuple[List[dict], dict]:
    """Return (rows, meta). Raises StudyError on any source mismatch, missing column or empty file."""
    exp = parse_source(expect)
    try:
        rows = read_dataset(path, exp)
    except DatasetSourceError as e:
        raise StudyError(str(e))
    except OSError as e:
        raise StudyError("cannot read %s: %s" % (path, e))
    if not rows:
        raise StudyError("%s contains no data rows" % os.path.basename(path))
    missing = [c for c in required if c not in rows[0]]
    if missing:
        raise StudyError("%s is missing column(s): %s" % (os.path.basename(path), ", ".join(missing)))
    return rows, load_meta(path, exp)


def num(row: dict, key: str, line: int, optional: bool = False):
    """Float from a CSV cell. Blank/'nan' -> None if optional, else StudyError."""
    v = (row.get(key) or "").strip()
    if v == "" or v.lower() == "nan":
        if optional:
            return None
        raise StudyError("row %d: column %r is empty" % (line, key))
    try:
        f = float(v)
    except ValueError:
        raise StudyError("row %d: column %r is not a number: %r" % (line, key, v))
    if f != f or f in (float("inf"), float("-inf")):
        raise StudyError("row %d: column %r is not finite" % (line, key))
    return f


def valid_flag(row: dict) -> bool:
    v = (row.get("valid") or "1").strip().lower()
    return v in ("1", "true", "valid", "yes")


def reference_meta_complete(meta: dict) -> bool:
    r = meta.get("reference") or {}
    return bool(r.get("instrument") and r.get("serial") and r.get("calibration_date"))


def write_study(path: str, source, columns: List[str], rows: List[dict], meta: dict = None) -> None:
    exp = parse_source(source)
    with DatasetWriter(path, exp, columns) as w:
        for r in rows:
            w.write(r)
    m = dict(meta or {}, source=SRC_NAME[exp])
    json.dump(m, open(meta_path(path), "w"), indent=1)
