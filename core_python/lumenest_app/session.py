"""Session recording: timestamped CSV logging + historical session index. Source-separated.

SIMULATED sessions live in <data>/simulated/sim_session_*.csv, REAL ones in <data>/real/real_session_*.csv
(enforced by lumenest.datasets.DatasetWriter). The two sources have separate index files, so one can never list or
export the other's records.
"""
import datetime
import json
import os
import re
import tempfile
import threading
from typing import List, Optional

from lumenest.types import DataSource
from lumenest.datasets import DatasetWriter, COLUMNS, DatasetSourceError

LOG_COLUMNS = COLUMNS + ["wall_utc", "value_valid", "reasons", "tilt_state", "pitch_deg", "roll_deg", "temp_valid",
                         "profile_hash", "light_status", "imu_status", "temp_status", "alarm", "threshold"]


class FlushingWriter(DatasetWriter):
    """DatasetWriter that flushes every row so a live export always sees the latest data."""

    def write(self, row: dict):
        super().write(row)
        self._f.flush()


def _utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SessionRecorder:
    def __init__(self, data_root: str, source: int):
        self.source = int(source)
        sub = "simulated" if self.source == DataSource.SIMULATED else "real"
        self.prefix = "sim" if self.source == DataSource.SIMULATED else "real"
        self.dir = os.path.join(data_root, sub)
        os.makedirs(self.dir, exist_ok=True)
        self.index_path = os.path.join(self.dir, "%s_sessions_index.json" % self.prefix)
        self._lock = threading.RLock()
        self._writer: Optional[FlushingWriter] = None
        self._current: Optional[dict] = None
        self._records = self._load_index()
        for r in self._records:                       # a crash/kill leaves records open: mark them honestly
            if r.get("status") in ("running", "stopped"):
                r["status"] = "interrupted"
        self._save_index()

    # -------------------------------------------------------------------- index
    def _load_index(self) -> List[dict]:
        try:
            with open(self.index_path) as f:
                data = json.load(f)
            return [r for r in data if r.get("source") == self._src_name()]   # never accept foreign-source records
        except (OSError, ValueError):
            return []

    def _src_name(self) -> str:
        return "SIMULATED" if self.source == DataSource.SIMULATED else "REAL"

    def _save_index(self) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(self._records, f, indent=1)
        os.replace(tmp, self.index_path)

    # ------------------------------------------------------------------ control
    @property
    def current(self) -> Optional[dict]:
        return self._current

    def begin(self, meta: dict) -> dict:
        with self._lock:
            if self._current is not None:
                return self._current
            rid = max([r["record_id"] for r in self._records], default=0) + 1
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
            fname = "%s_session_%03d_%s.csv" % (self.prefix, rid, stamp)
            self._writer = FlushingWriter(os.path.join(self.dir, fname), self.source, LOG_COLUMNS)
            rec = dict(meta, record_id=rid, file=fname, source=self._src_name(), started_wall=_utc(), ended_wall=None,
                       status="running", samples=0, duration_s=0.0, dose=0.0, dose_unit="", final_state="")
            self._records.append(rec)
            self._current = rec
            self._save_index()
            return rec

    def write(self, row: dict) -> None:
        with self._lock:
            if self._writer is None or self._current is None:
                return
            self._writer.write(row)                       # raises DatasetSourceError if the row's source differs
            self._current["samples"] += 1

    def update(self, **kw) -> None:
        with self._lock:
            if self._current is not None:
                self._current.update(kw)
                self._save_index()

    def mark(self, status: str, **kw) -> None:
        self.update(status=status, **kw)

    def finish(self, **kw) -> Optional[dict]:
        with self._lock:
            if self._current is None:
                return None
            self._current.update(kw, status="completed", ended_wall=_utc())
            if self._writer:
                self._writer.close()
            rec, self._current, self._writer = self._current, None, None
            self._save_index()
            return rec

    def close(self) -> None:
        with self._lock:
            if self._current is not None:
                self._current["status"] = "interrupted" if self._current["status"] == "running" else self._current["status"]
                self._save_index()
            if self._writer:
                self._writer.close()
            self._writer, self._current = None, None

    # ------------------------------------------------------------------- access
    def list(self) -> List[dict]:
        with self._lock:
            return [dict(r) for r in reversed(self._records)]

    def path_for(self, record_id: int) -> Optional[str]:
        with self._lock:
            for r in self._records:
                if r["record_id"] == record_id:
                    p = os.path.join(self.dir, r["file"])
                    return p if os.path.exists(p) and re.match(r"^[\w.-]+$", r["file"]) else None
        return None
