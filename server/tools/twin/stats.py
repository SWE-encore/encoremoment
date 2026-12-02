"""Small exact statistics without SciPy: what the twin's reports need and nothing more."""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np

Z95 = NormalDist().inv_cdf(.975)


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _poisson_cdf(k: int, mu: float) -> float:
    if mu == 0:
        return 1.0
    term = total = math.exp(-mu)
    for i in range(1, k + 1):
        term *= mu / i
        total += term
    return min(1.0, total)


def poisson_rate(k: int, exposure: float, alpha: float = .05) -> tuple[float, float]:
    """Exact (Garwood) interval for a rate: k events in ``exposure`` units (for example hours)."""
    def solve(target, below):
        lo, hi = 0.0, max(10.0, 10.0 * (k + 1))
        for _ in range(200):
            mid = (lo + hi) / 2
            value = _poisson_cdf(k if below else k - 1, mid)  # falls as mid grows
            if value > target:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2
    lower = 0.0 if k == 0 else solve(1 - alpha / 2, below=False)
    upper = solve(alpha / 2, below=True)
    return (lower / exposure, upper / exposure)


def bootstrap_ratio(pairs: list[tuple[int, int]], rng: np.random.Generator, draws: int = 2000) -> tuple[float, float]:
    """95% percentile interval of sum(k)/sum(n), resampling whole sessions (reactions in a session are not
    independent)."""
    if not pairs:
        return (math.nan, math.nan)
    arr = np.array(pairs, dtype=float)
    idx = rng.integers(0, len(arr), size=(draws, len(arr)))
    k, n = arr[idx, 0].sum(axis=1), arr[idx, 1].sum(axis=1)
    ratio = np.divide(k, n, out=np.full_like(k, np.nan), where=n > 0)
    lo, hi = np.nanpercentile(ratio, [2.5, 97.5])
    return (float(lo), float(hi))


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: b and c are the discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _ranks(values) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    order = values.argsort(kind="mergesort")
    ranks = np.empty(len(values))
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and values[order[j + 1]] == values[order[i]]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x, y) -> float:
    if len(x) < 3:
        return math.nan
    rx, ry = _ranks(x), _ranks(y)
    if rx.std() == 0 or ry.std() == 0:
        return math.nan
    return float(np.corrcoef(rx, ry)[0, 1])
