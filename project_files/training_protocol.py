"""Versioned fixed-phrase enrollment protocol for timing-only identity checks."""

from __future__ import annotations

import json
import math
from pathlib import Path

PROTOCOL_ID = "strict_timing_v4_3x5"
PHRASE_REPEATS = 5
MIN_FLIGHTS = 5
LOGIN_PHRASE_INDEX = 0  # Legacy/default index; login now selects randomly.
RANDOM_CHALLENGE_POLICY = "random_enrolled_phrase_v1"
PRACTICE_PHRASES = (
    "bright stars shine over the quiet lake",
    "small steps make steady progress every day",
    "fresh coffee warms the morning routine",
)


def phrase_directory(profile_folder: Path, phrase_index: int) -> Path:
    if not 0 <= phrase_index < len(PRACTICE_PHRASES):
        raise ValueError("Unknown practice phrase")
    # Keep previous punctuation/capitalization captures safely untouched. The
    # strict v4 prompts must only train against samples captured in this path.
    return profile_folder / "practice_attempts_v4" / f"phrase_{phrase_index + 1:02d}"


def load_profile_attempts(profile_folder: Path) -> tuple[list[Path], dict[int, int]]:
    """Load only current-protocol attempts, leaving any legacy data untouched."""
    counts: dict[int, int] = {}
    files: list[Path] = []
    for phrase_index in range(len(PRACTICE_PHRASES)):
        folder = phrase_directory(profile_folder, phrase_index)
        phrase_files = usable_attempt_files(sorted(folder.glob("attempt_*.json")))
        counts[phrase_index] = len(phrase_files)
        files.extend(phrase_files)
    return files, counts


def complete_sample(features, phrase_index):
    """Require a full set of releases and enough adjacent, non-overlapping flights."""
    if not 0 <= phrase_index < len(PRACTICE_PHRASES):
        return False
    n = len(PRACTICE_PHRASES[phrase_index])
    def valid(xs, limit):
        return all(type(x) in (int, float) and 0 < x <= limit and math.isfinite(x) for x in xs)
    d, f = features["dwell_time"], features["flight_time"]
    return len(d) == n and MIN_FLIGHTS <= len(f) < n and valid(d, 2) and valid(f, 1)


def usable_attempt_files(paths: list[Path]) -> list[Path]:
    usable = []
    for item in paths:
        path = Path(item)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            index = int(path.parent.name.removeprefix("phrase_")) - 1
            if path.parent.name != f"phrase_{index + 1:02d}":
                continue
            features = payload["features"]
            if not complete_sample(features, index):
                continue
            counts = payload.get("sample_count")
            if counts is not None and any(counts[k] != len(features[k]) for k in ("dwell_time","flight_time")):
                continue
            usable.append(path)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return usable


def attempt_quality_counts(paths: list[Path]) -> dict[str, int]:
    """Count model-eligible attempts for each fixed practice phrase."""
    usable = set(usable_attempt_files(paths))
    return {f"phrase_{index + 1:02d}": sum(Path(path).parent.name == f"phrase_{index + 1:02d}"
                                                  and Path(path) in usable for path in paths)
            for index in range(len(PRACTICE_PHRASES))}


def profile_progress(counts: dict[int, int]) -> tuple[int, int]:
    """Return satisfied repetition slots and total slots required."""
    completed = sum(min(counts.get(i, 0), PHRASE_REPEATS) for i in range(len(PRACTICE_PHRASES)))
    return completed, len(PRACTICE_PHRASES) * PHRASE_REPEATS


def profile_is_trained(counts: dict[int, int]) -> bool:
    return all(counts.get(i, 0) >= PHRASE_REPEATS for i in range(len(PRACTICE_PHRASES)))
