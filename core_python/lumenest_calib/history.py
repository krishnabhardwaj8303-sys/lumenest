"""Append-only, hash-chained calibration history (one file per data source). Each entry contains the SHA-256 of the previous
entry, so editing or deleting an old line is detectable by verify()."""
import datetime
import hashlib
import json
import os
import threading


class HistoryError(ValueError):
    pass


def _h(entry: dict) -> str:
    return hashlib.sha256(json.dumps({k: v for k, v in entry.items() if k != "hash"}, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class CalibrationHistory:
    def __init__(self, path: str, source: str):
        if source not in ("REAL", "SIMULATED"):
            raise HistoryError("source must be REAL or SIMULATED")
        self.path, self.source, self.lock = path, source, threading.Lock()

    def read(self) -> list:
        if not os.path.exists(self.path):
            return []
        out = []
        for i, line in enumerate(open(self.path), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                raise HistoryError("history line %d is not valid JSON" % i)
        return out

    def append(self, event: str, **data) -> dict:
        with self.lock:
            prev = self.read()
            e = {"seq": len(prev) + 1, "utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "source": self.source, "event": event, "data": data, "prev": prev[-1]["hash"] if prev else "0" * 64}
            e["hash"] = _h(e)
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "a") as f:
                f.write(json.dumps(e, sort_keys=True, default=str) + "\n")
            return e

    def verify(self) -> dict:
        problems, prev = [], "0" * 64
        try:
            entries = self.read()
        except HistoryError as e:
            return {"ok": False, "entries": 0, "problems": [str(e)]}
        for i, e in enumerate(entries, start=1):
            if e.get("seq") != i:
                problems.append("entry %d: sequence number %r (an entry was removed or reordered)" % (i, e.get("seq")))
            if e.get("prev") != prev:
                problems.append("entry %d: chain broken (previous hash does not match)" % i)
            if e.get("hash") != _h(e):
                problems.append("entry %d: content was modified" % i)
            if e.get("source") != self.source:
                problems.append("entry %d: source %r does not match this %s history" % (i, e.get("source"), self.source))
            prev = e.get("hash", "")
        return {"ok": not problems, "entries": len(entries), "problems": problems}
