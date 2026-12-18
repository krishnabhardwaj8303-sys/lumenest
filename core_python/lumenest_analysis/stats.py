"""Small statistics helpers (standard library only)."""
import math
from typing import List, Optional, Sequence, Tuple


def mean(x: Sequence[float]) -> float:
    return sum(x) / len(x)


def stdev(x: Sequence[float]) -> float:
    """Sample standard deviation (n-1). 0.0 for fewer than 2 values."""
    n = len(x)
    if n < 2:
        return 0.0
    m = mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (n - 1))


def cv_pct(x: Sequence[float]) -> Optional[float]:
    if len(x) < 2:
        return None
    m = mean(x)
    return None if m == 0 else stdev(x) / abs(m) * 100.0


def pooled_cv_pct(groups: Sequence[Sequence[float]]) -> Optional[float]:
    """Root-mean-square of the per-group CVs (groups with >= 2 values and non-zero mean)."""
    cvs = [c for c in (cv_pct(g) for g in groups) if c is not None]
    return math.sqrt(sum(c * c for c in cvs) / len(cvs)) if cvs else None


def wilson_interval(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """Wilson score interval for a proportion k/n (in percent)."""
    if n <= 0:
        return (0.0, 100.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h) * 100.0, min(1.0, c + h) * 100.0)


def fit_through_origin(xs: List[float], ys: List[float], degree: int) -> List[float]:
    """Least squares y = c1*x (+ c2*x^2) WITHOUT constant term. Returns [c1] or [c1, c2]."""
    if degree not in (1, 2):
        raise ValueError("degree must be 1 or 2")
    if len(xs) != len(ys) or len(xs) < degree:
        raise ValueError("not enough points")
    s2 = sum(x * x for x in xs)
    if degree == 1:
        if s2 <= 1e-12:
            raise ValueError("all conditions identical")
        return [sum(x * y for x, y in zip(xs, ys)) / s2]
    s3 = sum(x ** 3 for x in xs); s4 = sum(x ** 4 for x in xs)
    b1 = sum(x * y for x, y in zip(xs, ys)); b2 = sum(x * x * y for x, y in zip(xs, ys))
    det = s2 * s4 - s3 * s3
    if abs(det) < 1e-9 * max(1.0, s2 * s4):
        return fit_through_origin(xs, ys, 1) + [0.0]
    return [(b1 * s4 - b2 * s3) / det, (s2 * b2 - s3 * b1) / det]
