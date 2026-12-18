"""A4 - lamp-specific calibration profiles.

SCIENTIFIC RULES (enforced in code, not just documented):
  * APDS-9960 is NOT a spectrally matched radiometer. Counts are converted to a
    RELATIVE response = counts / (integration_ms * gain_x).
  * Physical units (uW/cm2/nm) are produced only when physical_allowed(profile) is True:
        - fitted from REAL data (never SIMULATED),
        - calibrated against a named reference radiometer (instrument, serial, date present),
        - >= 3 training and >= 1 held-out points,
        - held-out mean abs error <= PHYSICAL_CLAIM_MAX_ERROR_PCT (15 %, the proposal's E1 rule).
    Otherwise the system shows relative response / relative dose index only.
  * No conversion factor is ever invented or defaulted.
"""
import hashlib
import json
import random
import re
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Tuple

from .types import DataSource, Unit, LightReading
from .validation import integration_ms

SCHEMA_VERSION = 1
PHYSICAL_CLAIM_MAX_ERROR_PCT = 15.0      # proposal E1: above 15 % -> relative monitoring only
MAX_POLY_COEFFS = 4                      # c0..c3 (ESP32-friendly fixed size)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class CalibrationError(ValueError):
    pass


@dataclass
class ReferenceInfo:
    calibrated_against_reference: bool = False
    instrument: str = ""
    model: str = ""
    serial: str = ""
    calibration_date: str = ""          # date of the reference instrument's own calibration
    traceability: str = ""
    units: str = "uW/cm2/nm"
    n_train: int = 0
    n_heldout: int = 0
    heldout_mean_abs_pct_error: Optional[float] = None
    heldout_max_abs_pct_error: Optional[float] = None
    notes: str = ""


@dataclass
class TemperatureModel:
    coeff_per_c: Optional[float] = None   # fractional sensor drift per deg C
    ref_c: float = 25.0
    validated: bool = False               # set True only from E2 evidence


@dataclass
class TiltModel:
    c1: Optional[float] = None            # response r(t) = 1 + c1*t + c2*t^2, t in degrees
    c2: float = 0.0
    validated: bool = False               # set True only from E2 evidence


@dataclass
class BgWindow:
    enabled: bool = False
    min: float = 0.0
    max: float = 1e9


@dataclass
class CalibrationProfile:
    profile_id: str
    lamp_type: str
    profile_version: str = "0.1.0"
    revision: int = 1
    created_utc: str = ""
    supersedes: Optional[str] = None
    data_source: str = "NONE"             # "REAL" | "SIMULATED" | "NONE"
    channel: int = 3                      # 0 clear, 1 red, 2 green, 3 blue
    sensor_gain_x: int = 1
    sensor_atime: int = 219
    poly: List[float] = field(default_factory=lambda: [0.0, 1.0])
    reference: ReferenceInfo = field(default_factory=ReferenceInfo)
    bg_window: BgWindow = field(default_factory=BgWindow)
    temperature: TemperatureModel = field(default_factory=TemperatureModel)
    tilt: TiltModel = field(default_factory=TiltModel)
    schema_version: int = SCHEMA_VERSION
    content_hash: str = ""

    # ------------------------------------------------------------------ rules
    @property
    def physical_allowed(self) -> bool:
        return physical_allowed(self)

    @property
    def unit(self) -> int:
        return Unit.PHYSICAL if self.physical_allowed else Unit.RELATIVE

    def version_tuple(self) -> Tuple[int, int, int, int]:
        m = SEMVER_RE.match(self.profile_version)
        if not m:
            raise CalibrationError("bad profile_version %r (need MAJOR.MINOR.PATCH)" % self.profile_version)
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)), self.revision)


def physical_allowed(p: CalibrationProfile) -> bool:
    r = p.reference
    return bool(
        p.data_source == "REAL"
        and r.calibrated_against_reference
        and r.instrument and r.serial and r.calibration_date
        and r.n_train >= 3 and r.n_heldout >= 1
        and r.heldout_mean_abs_pct_error is not None
        and r.heldout_mean_abs_pct_error <= PHYSICAL_CLAIM_MAX_ERROR_PCT
        and len(p.poly) >= 2
    )


# ---------------------------------------------------------------- conversions
def relative_response(counts: float, gain_x: int, atime: int) -> float:
    """counts per millisecond of integration per unit of analog gain (a.u.)."""
    return counts / (integration_ms(atime) * gain_x)


def channel_counts(r: LightReading, channel: int) -> float:
    return (r.clear, r.red, r.green, r.blue)[channel]


def poly_eval(coeffs, x: float) -> float:
    acc = 0.0
    for c in reversed(coeffs):
        acc = acc * x + c
    return acc


def apply_calibration(p: CalibrationProfile, rel: float) -> Tuple[float, int]:
    """Return (value, Unit). Physical conversion only when allowed, else the relative value."""
    if p.physical_allowed:
        return max(0.0, poly_eval(p.poly, rel)), Unit.PHYSICAL
    return rel, Unit.RELATIVE


# ------------------------------------------------------------------ hash / io
def _hash_payload(p: CalibrationProfile) -> dict:
    d = asdict(p)
    d.pop("content_hash", None)
    d.pop("created_utc", None)          # timestamps do not change the technical content
    return d


def compute_hash(p: CalibrationProfile) -> str:
    blob = json.dumps(_hash_payload(p), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def finalize(p: CalibrationProfile) -> CalibrationProfile:
    p.version_tuple()                    # validates semver
    _check(p)
    p.content_hash = compute_hash(p)
    return p


def _check(p: CalibrationProfile) -> None:
    if not p.profile_id or not re.match(r"^[A-Za-z0-9_.-]+$", p.profile_id):
        raise CalibrationError("profile_id must be non-empty [A-Za-z0-9_.-]")
    if p.channel not in (0, 1, 2, 3):
        raise CalibrationError("channel must be 0..3")
    if p.sensor_gain_x not in (1, 4, 16, 64):
        raise CalibrationError("sensor_gain_x must be 1, 4, 16 or 64")
    if not (0 <= p.sensor_atime <= 255):
        raise CalibrationError("sensor_atime must be 0..255")
    if not (2 <= len(p.poly) <= MAX_POLY_COEFFS) or any(c != c for c in p.poly):
        raise CalibrationError("poly needs 2..%d finite coefficients" % MAX_POLY_COEFFS)
    if p.data_source not in ("REAL", "SIMULATED", "NONE"):
        raise CalibrationError("data_source must be REAL, SIMULATED or NONE")
    if p.reference.calibrated_against_reference and p.data_source != "REAL":
        raise CalibrationError("a reference calibration claim requires data_source == REAL")


def export_profile_json(p: CalibrationProfile) -> str:
    d = asdict(finalize(p))
    return json.dumps(d, indent=2, sort_keys=True)


def profile_from_dict(d: dict) -> CalibrationProfile:
    try:
        if d.get("schema_version") != SCHEMA_VERSION:
            raise CalibrationError("unsupported schema_version %r" % d.get("schema_version"))
        p = CalibrationProfile(
            profile_id=d["profile_id"], lamp_type=d["lamp_type"],
            profile_version=d["profile_version"], revision=int(d["revision"]),
            created_utc=d.get("created_utc", ""), supersedes=d.get("supersedes"),
            data_source=d["data_source"], channel=int(d["channel"]),
            sensor_gain_x=int(d["sensor_gain_x"]), sensor_atime=int(d["sensor_atime"]),
            poly=[float(x) for x in d["poly"]],
            reference=ReferenceInfo(**d["reference"]),
            bg_window=BgWindow(**d["bg_window"]),
            temperature=TemperatureModel(**d["temperature"]),
            tilt=TiltModel(**d["tilt"]),
            content_hash=d.get("content_hash", ""))
    except (KeyError, TypeError) as e:
        raise CalibrationError("malformed profile: %s" % e)
    p.version_tuple()
    _check(p)
    if p.content_hash != compute_hash(p):
        raise CalibrationError("content_hash mismatch: profile was modified or corrupted")
    return p


def import_profile_json(text: str) -> CalibrationProfile:
    try:
        d = json.loads(text)
    except json.JSONDecodeError as e:
        raise CalibrationError("invalid JSON: %s" % e)
    return profile_from_dict(d)


def export_compact(p: CalibrationProfile) -> str:
    """key=value text read by the ESP32 core (no JSON parser on the device)."""
    p = finalize(p)
    r = p.reference
    complete = int(bool(r.instrument and r.serial and r.calibration_date))
    L = ["id=%s" % p.profile_id, "version=%s" % p.profile_version, "revision=%d" % p.revision,
         "hash=%s" % p.content_hash,
         "data_source=%d" % (1 if p.data_source == "REAL" else 0),
         "channel=%d" % p.channel, "gain=%d" % p.sensor_gain_x, "atime=%d" % p.sensor_atime,
         "ref_calibrated=%d" % int(r.calibrated_against_reference), "ref_complete=%d" % complete,
         "n_train=%d" % r.n_train, "n_heldout=%d" % r.n_heldout,
         "heldout_err=%r" % (-1.0 if r.heldout_mean_abs_pct_error is None else float(r.heldout_mean_abs_pct_error)),
         "npoly=%d" % len(p.poly)]
    L += ["c%d=%r" % (i, float(c)) for i, c in enumerate(p.poly)]
    L += ["bg_enabled=%d" % int(p.bg_window.enabled), "bg_min=%r" % float(p.bg_window.min),
          "bg_max=%r" % float(p.bg_window.max),
          "temp_model=%d" % int(p.temperature.coeff_per_c is not None),
          "temp_k=%r" % float(p.temperature.coeff_per_c or 0.0), "temp_ref=%r" % float(p.temperature.ref_c),
          "temp_validated=%d" % int(p.temperature.validated),
          "tilt_model=%d" % int(p.tilt.c1 is not None),
          "tilt_c1=%r" % float(p.tilt.c1 or 0.0), "tilt_c2=%r" % float(p.tilt.c2),
          "tilt_validated=%d" % int(p.tilt.validated)]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------- store
class ProfileStore:
    """Keeps every version of every profile; one profile id is active at a time."""
    MAX_PROFILES_ON_DEVICE = 4          # ESP32 limit (see firmware CalibrationStore)

    def __init__(self):
        self._history = {}              # id -> list of profiles, ascending version
        self._active_id = None
        self._active_version = None

    def add(self, p: CalibrationProfile) -> None:
        finalize(p)
        hist = self._history.setdefault(p.profile_id, [])
        if hist and p.version_tuple() <= hist[-1].version_tuple():
            raise CalibrationError("profile %s version %s r%d is not newer than %s r%d" % (
                p.profile_id, p.profile_version, p.revision, hist[-1].profile_version, hist[-1].revision))
        hist.append(p)
        if self._active_id is None:
            self.set_active(p.profile_id)

    def ids(self):
        return sorted(self._history)

    def versions(self, profile_id):
        return [(x.profile_version, x.revision) for x in self._history.get(profile_id, [])]

    def set_active(self, profile_id: str, version: Optional[str] = None) -> None:
        hist = self._history.get(profile_id)
        if not hist:
            raise CalibrationError("unknown profile %r" % profile_id)
        if version is not None and not any(x.profile_version == version for x in hist):
            raise CalibrationError("unknown version %s of %s" % (version, profile_id))
        self._active_id, self._active_version = profile_id, version

    def active(self) -> CalibrationProfile:
        if self._active_id is None:
            raise CalibrationError("no active calibration profile")
        hist = self._history[self._active_id]
        if self._active_version is None:
            return hist[-1]
        return [x for x in hist if x.profile_version == self._active_version][-1]


# -------------------------------------------------------------------- fitting
def fit_polynomial(x: List[float], y: List[float], degree: int) -> List[float]:
    """Least squares via normal equations + Gaussian elimination (pure Python, degree <= 3)."""
    if degree < 1 or degree > MAX_POLY_COEFFS - 1:
        raise CalibrationError("degree must be 1..%d" % (MAX_POLY_COEFFS - 1))
    if len(x) != len(y) or len(x) < degree + 1:
        raise CalibrationError("need at least degree+1 points")
    n = degree + 1
    A = [[sum(xi ** (i + j) for xi in x) for j in range(n)] for i in range(n)]
    b = [sum(yi * xi ** i for xi, yi in zip(x, y)) for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(A[r][col]))
        if abs(A[piv][col]) < 1e-12:
            raise CalibrationError("singular fit (points not distinct enough)")
        A[col], A[piv] = A[piv], A[col]
        b[col], b[piv] = b[piv], b[col]
        for r in range(col + 1, n):
            f = A[r][col] / A[col][col]
            for c in range(col, n):
                A[r][c] -= f * A[col][c]
            b[r] -= f * b[col]
    coef = [0.0] * n
    for i in range(n - 1, -1, -1):
        coef[i] = (b[i] - sum(A[i][j] * coef[j] for j in range(i + 1, n))) / A[i][i]
    return coef


def split_train_heldout(n: int, heldout_fraction: float = 0.3, seed: int = 1):
    """Deterministic index split. Always >= 1 held-out point."""
    if n < 4:
        raise CalibrationError("need at least 4 points to keep a held-out set")
    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    k = max(1, int(round(n * heldout_fraction)))
    return sorted(idx[k:]), sorted(idx[:k])


@dataclass
class FitReport:
    coeffs: List[float]
    n_train: int
    n_heldout: int
    heldout_mean_abs_pct_error: float
    heldout_max_abs_pct_error: float
    train_rmse: float


def fit_report(rel: List[float], ref: List[float], degree: int = 1, heldout_fraction: float = 0.3,
               seed: int = 1, heldout_idx: Optional[List[int]] = None) -> FitReport:
    if any(v <= 0 for v in ref):
        raise CalibrationError("reference values must be > 0 for percentage errors")
    if heldout_idx is None:
        tr, ho = split_train_heldout(len(rel), heldout_fraction, seed)
    else:
        ho = sorted(set(heldout_idx))
        tr = [i for i in range(len(rel)) if i not in set(ho)]
        if not ho or not tr:
            raise CalibrationError("train and held-out sets must both be non-empty")
    coef = fit_polynomial([rel[i] for i in tr], [ref[i] for i in tr], degree)
    errs = [abs(poly_eval(coef, rel[i]) - ref[i]) / ref[i] * 100.0 for i in ho]
    rmse = (sum((poly_eval(coef, rel[i]) - ref[i]) ** 2 for i in tr) / len(tr)) ** 0.5
    return FitReport(coef, len(tr), len(ho), sum(errs) / len(errs), max(errs), rmse)


def build_profile(profile_id: str, lamp_type: str, version: str, revision: int,
                  rel: Optional[List[float]] = None, ref: Optional[List[float]] = None,
                  source: int = DataSource.SIMULATED, reference_meta: Optional[dict] = None,
                  degree: int = 1, heldout_fraction: float = 0.3, seed: int = 1,
                  heldout_idx: Optional[List[int]] = None, created_utc: str = "",
                  **kw) -> Tuple[CalibrationProfile, Optional[FitReport]]:
    """Build a profile.

    No data                -> relative-only profile.
    Data from SIMULATED    -> profile can be fitted (to test the pipeline) but is permanently
                              marked SIMULATED and can never produce physical units.
    Data from REAL         -> physical units only if complete reference_meta is given AND the
                              held-out error rule passes (checked by physical_allowed()).
    """
    p = CalibrationProfile(profile_id=profile_id, lamp_type=lamp_type, profile_version=version,
                           revision=revision, created_utc=created_utc, **kw)
    report = None
    if rel is not None and ref is not None:
        report = fit_report(rel, ref, degree, heldout_fraction, seed, heldout_idx)
        p.poly = list(report.coeffs)
        p.data_source = "REAL" if source == DataSource.REAL else "SIMULATED"
        if source == DataSource.REAL and reference_meta is not None:
            p.reference = ReferenceInfo(calibrated_against_reference=True, n_train=report.n_train,
                                        n_heldout=report.n_heldout,
                                        heldout_mean_abs_pct_error=report.heldout_mean_abs_pct_error,
                                        heldout_max_abs_pct_error=report.heldout_max_abs_pct_error,
                                        **reference_meta)
        else:
            p.reference = ReferenceInfo(n_train=report.n_train, n_heldout=report.n_heldout,
                                        heldout_mean_abs_pct_error=report.heldout_mean_abs_pct_error,
                                        heldout_max_abs_pct_error=report.heldout_max_abs_pct_error,
                                        notes="fit only; not calibrated against a reference radiometer")
    return finalize(p), report


def default_relative_profile() -> CalibrationProfile:
    """The shipped default: relative response only. Contains NO conversion factor."""
    p, _ = build_profile("uncalibrated_relative", "any", "1.0.0", 1)
    p.reference.notes = "Relative response only. No reference calibration."
    return finalize(p)
