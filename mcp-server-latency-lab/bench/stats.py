"""Latency statistics: percentiles, mean, standard deviation."""

from __future__ import annotations

import math
from typing import Iterable, Sequence


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile on sorted input, p in [0, 100]."""
    if not values:
        raise ValueError("percentile of empty sequence")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (p / 100) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (rank - lower)


def summarize(values: Iterable[float]) -> dict:
    samples = [float(v) for v in values]
    if not samples:
        raise ValueError("summary of empty sequence")
    mean = sum(samples) / len(samples)
    variance = sum((v - mean) ** 2 for v in samples) / len(samples)
    return {
        "n": len(samples),
        "p50_ms": round(percentile(samples, 50), 3),
        "p90_ms": round(percentile(samples, 90), 3),
        "p95_ms": round(percentile(samples, 95), 3),
        "p99_ms": round(percentile(samples, 99), 3),
        "mean_ms": round(mean, 3),
        "stddev_ms": round(math.sqrt(variance), 3),
        "min_ms": round(min(samples), 3),
        "max_ms": round(max(samples), 3),
    }
