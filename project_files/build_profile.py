"""Build a Gaussian genuine-user profile from captured JSON attempts."""

from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path
from typing import Any

import math
import statistics
from keystroke_model import ALGORITHM_ID, attempt_vector, robust_prototype

FEATURE_NAMES = ("dwell_time", "flight_time")
FEATURE_LIMITS = {"dwell_time": (0.0, 2.0), "flight_time": (0.0, 1.0)}


def load_attempt(path: Path) -> dict[str, list[float]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    features = data.get("features", data)
    cleaned: dict[str, list[float]] = {}
    for name in FEATURE_NAMES:
        low, high = FEATURE_LIMITS[name]
        cleaned[name] = [float(x) for x in features.get(name, [])
                         if math.isfinite(float(x)) and low < float(x) <= high]
    return cleaned


def build_profile(paths: list[Path], min_samples: int = 5) -> dict[str, Any]:
    if not paths:
        raise ValueError("No attempt files supplied")
    samples = {name: [] for name in FEATURE_NAMES}
    attempt_vectors = []
    for path in paths:
        attempt = load_attempt(path)
        attempt_vectors.append(attempt_vector(attempt))
        for name in FEATURE_NAMES:
            samples[name].extend(attempt[name])
    profile: dict[str, Any] = {
        "schema_version": 1,
        "model": ALGORITHM_ID,
        "algorithm": ALGORITHM_ID,
        "units": "seconds",
        "features": {},
        "prototype": robust_prototype(attempt_vectors),
        "source_attempts": len(paths),
    }
    for name, values in samples.items():
        if len(values) < min_samples:
            raise ValueError(f"Need at least {min_samples} {name} observations; found {len(values)}")
        # MLE variance (ddof=0); floor protects the Gaussian density from zero variance.
        mean = statistics.fmean(values)
        variance = statistics.fmean((value - mean) ** 2 for value in values)
        std = max(math.sqrt(variance), 1e-4)
        profile["features"][name] = {"mean": mean, "std": std, "variance": std**2, "count": len(values)}
    return profile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attempts", nargs="+", type=Path, help="Captured attempt JSON files")
    parser.add_argument("--output", type=Path, default=Path("user_profile.json"))
    parser.add_argument("--min-samples", type=int, default=5)
    args = parser.parse_args()
    expanded: list[Path] = []
    for item in args.attempts:
        matches = [Path(name) for name in glob.glob(str(item))]
        expanded.extend(matches if matches else [item])
    profile = build_profile(expanded, args.min_samples)
    args.output.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print(f"Wrote profile to {args.output}")


if __name__ == "__main__":
    main()
