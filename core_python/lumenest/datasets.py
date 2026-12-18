"""Strict separation of SIMULATED and REAL data (Phase-3 condition 4).

Rules enforced here:
  * a dataset file has ONE source, declared in its first line:  '# source=SIMULATED' or '# source=REAL'
  * every row repeats the source in its `source` column and must match the header
  * SIMULATED data may only be written under data/simulated/ (or a path containing 'simulated'),
    REAL data only under data/real/ ; file names must start with 'sim_' / 'real_'
  * readers refuse files whose header, rows, folder or name disagree, and analysis code must
    pass `expect=` so a wrong-source file can never be loaded silently.
"""
import csv
import io
import os
from .types import DataSource


class DatasetSourceError(ValueError):
    pass


COLUMNS = ["session_id", "t_ms", "source", "validity", "alert_state", "tilt_deg", "temp_c",
           "clear", "red", "green", "blue", "gain_x", "atime", "relative_response", "value", "unit",
           "dose", "profile_id", "profile_version", "tilt_comp", "temp_comp"]


def _name(src: int) -> str:
    return "SIMULATED" if src == DataSource.SIMULATED else "REAL"


def _check_path(path: str, src: int):
    base = os.path.basename(path)
    parts = [p.lower() for p in os.path.normpath(path).split(os.sep)]
    if src == DataSource.SIMULATED:
        if not base.startswith("sim_") or "real" in parts:
            raise DatasetSourceError("SIMULATED data must be in a 'simulated' folder and named sim_*.csv: %s" % path)
    else:
        if not base.startswith("real_") or "simulated" in parts:
            raise DatasetSourceError("REAL data must be in a 'real' folder and named real_*.csv: %s" % path)


class DatasetWriter:
    def __init__(self, path: str, source: int, columns=None):
        _check_path(path, source)
        self.path, self.source = path, int(source)
        self.columns = columns or COLUMNS
        if "source" not in self.columns:
            raise DatasetSourceError("dataset needs a 'source' column")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._f = open(path, "w", newline="")
        self._f.write("# source=%s\n" % _name(source))
        self._w = csv.DictWriter(self._f, fieldnames=self.columns)
        self._w.writeheader()

    def write(self, row: dict):
        if row.get("source", _name(self.source)) not in (_name(self.source), int(self.source)):
            raise DatasetSourceError("row source %r does not match dataset source %s" % (row.get("source"), _name(self.source)))
        row = dict(row); row["source"] = _name(self.source)
        self._w.writerow({k: row.get(k, "") for k in self.columns})

    def close(self):
        self._f.close()

    def __enter__(self): return self
    def __exit__(self, *a): self.close()


def read_dataset(path: str, expect: int):
    """Return list of row dicts. `expect` is mandatory: the caller states which source it wants."""
    _check_path(path, expect)
    with open(path, newline="") as f:
        first = f.readline().strip()
        if first not in ("# source=SIMULATED", "# source=REAL"):
            raise DatasetSourceError("missing source header in %s" % path)
        header_src = first.split("=", 1)[1]
        if header_src != _name(expect):
            raise DatasetSourceError("%s is %s but %s was expected" % (path, header_src, _name(expect)))
        rows = list(csv.DictReader(f))
    for r in rows:
        if r.get("source") != header_src:
            raise DatasetSourceError("mixed sources inside %s (row says %r, header says %s)" % (path, r.get("source"), header_src))
    return rows
