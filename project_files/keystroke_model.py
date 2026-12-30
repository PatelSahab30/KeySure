"""Attempt-level, robust keystroke identity scoring shared across the app."""

from __future__ import annotations

import math
import statistics
from typing import Any, Iterable


ALGORITHM_ID = "pooled_timing_fixed_sentence_v2"
FEATURE_DIMENSIONS = 10
SCALE_FLOOR = 0.0005


def attempt_vector(features: dict[str, list[float]]) -> list[float]:
    """Summarize one phrase attempt without letting long attempts dominate."""
    vector: list[float] = []
    for name in ("dwell_time", "flight_time"):
        values = sorted(float(value) for value in features.get(name, [])
                        if math.isfinite(float(value)) and float(value) > 0)
        if len(values) < 2:
            raise ValueError(f"Attempt needs at least two {name} observations")

        def quantile(fraction: float) -> float:
            # Linear interpolation avoids discontinuities in short samples.
            position = (len(values) - 1) * fraction
            lower = int(position)
            upper = min(lower + 1, len(values) - 1)
            weight = position - lower
            return values[lower] * (1 - weight) + values[upper] * weight

        vector.extend((statistics.fmean(values), statistics.median(values),
                       statistics.pstdev(values), quantile(0.25), quantile(0.75)))
    return vector


def robust_prototype(vectors: Iterable[list[float]]) -> list[float]:
    rows = list(vectors)
    if not rows:
        raise ValueError("Cannot train an identity model without attempts")
    if any(len(row) != FEATURE_DIMENSIONS for row in rows):
        raise ValueError("Unexpected attempt feature vector size")
    return [statistics.median(row[i] for row in rows) for i in range(FEATURE_DIMENSIONS)]


def cohort_scales(vectors: Iterable[list[float]]) -> list[float]:
    """Use one shared cohort scale so scores are comparable between users."""
    rows = list(vectors)
    if not rows:
        raise ValueError("Cannot scale an empty cohort")
    return [max(statistics.pstdev(row[i] for row in rows), SCALE_FLOOR)
            for i in range(FEATURE_DIMENSIONS)]


def prototype_score(features: dict[str, list[float]], prototype: list[float],
                    scales: list[float] | None = None,
                    feature_names: tuple[str, ...] = ("dwell_time", "flight_time")) -> float:
    """Return negative standardized distance; larger scores are better."""
    vector = attempt_vector(features)
    scale_values = scales or [0.05] * 5 + [0.05] * 5
    if len(prototype) != FEATURE_DIMENSIONS or len(scale_values) != FEATURE_DIMENSIONS:
        raise ValueError("Identity model has incompatible feature dimensions")
    indices = []
    if "dwell_time" in feature_names:
        indices.extend(range(0, 5))
    if "flight_time" in feature_names:
        indices.extend(range(5, 10))
    if not indices:
        raise ValueError("At least one timing feature is required")
    squared = [((vector[i] - prototype[i]) / max(float(scale_values[i]), SCALE_FLOOR)) ** 2
               for i in indices]
    return -math.sqrt(math.fsum(squared) / len(squared))
