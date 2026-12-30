"""Score an attempt against a genuine profile with a Gaussian log-likelihood ratio."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from keystroke_model import ALGORITHM_ID, prototype_score


FEATURE_NAMES = ("dwell_time", "flight_time")


def gaussian_logpdf(x: float, mean: float, std: float) -> float:
    """Log density of one observation under N(mean, std^2)."""
    return -0.5 * math.log(2 * math.pi * std**2) - ((x - mean) ** 2) / (2 * std**2)


def identity_log_likelihood(features: dict[str, list[float]], profile: dict[str, Any]) -> float:
    """Score a phrase under one enrolled person's independent Gaussian model."""
    total = 0.0
    for name in FEATURE_NAMES:
        values = [float(value) for value in features.get(name, [])]
        params = profile["features"][name]
        std = max(float(params["std"]), 1e-4)
        total += sum(gaussian_logpdf(value, float(params["mean"]), std) for value in values)
    return total


def identity_mean_log_likelihood(features: dict[str, list[float]], profile: dict[str, Any],
                                scales: list[float] | None = None) -> float:
    """Score an attempt, using the current robust model or a legacy Gaussian profile."""
    if profile.get("algorithm") == ALGORITHM_ID and "prototype" in profile:
        return prototype_score(features, profile["prototype"], scales or profile.get("scales"))
    observation_count = sum(len(features.get(name, [])) for name in FEATURE_NAMES)
    if observation_count == 0:
        raise ValueError("Attempt contains no timing observations")
    return identity_log_likelihood(features, profile) / observation_count


def score_attempt(features: dict[str, list[float]], profile: dict[str, Any],
                  impostor: dict[str, Any] | None = None) -> float:
    """Return sum log P(X|genuine) - log P(X|impostor), assuming independence."""
    total = 0.0
    for name in FEATURE_NAMES:
        xs = [float(value) for value in features.get(name, [])]
        if not xs:
            continue
        genuine = profile["features"][name]
        # With no separately trained population model, use a broad reference Gaussian.
        negative = (impostor or {}).get("features", {}).get(name)
        if negative is None:
            negative = {"mean": genuine["mean"], "std": max(genuine["std"] * 3.0, 0.05)}
        genuine_std = max(genuine["std"], 1e-4)
        negative_std = max(negative["std"], 1e-4)
        total += sum(gaussian_logpdf(x, genuine["mean"], genuine_std) for x in xs)
        total -= sum(gaussian_logpdf(x, negative["mean"], negative_std) for x in xs)
    return total


def load_attempt(path: Path) -> dict[str, list[float]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("features", data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attempt", type=Path)
    parser.add_argument("--profile", type=Path, default=Path("user_profile.json"))
    parser.add_argument("--impostor-profile", type=Path, help="Optional population impostor model JSON")
    parser.add_argument("--threshold", type=float, default=0.0)
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    impostor = json.loads(args.impostor_profile.read_text(encoding="utf-8")) if args.impostor_profile else None
    score = score_attempt(load_attempt(args.attempt), profile, impostor)
    decision = "ACCEPT" if score > args.threshold else "REJECT"
    print(f"Log-likelihood ratio: {score:.6f}\nThreshold: {args.threshold:.6f}\nDecision: {decision}")


if __name__ == "__main__":
    main()
