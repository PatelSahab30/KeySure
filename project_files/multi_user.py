"""Storage and cross-validation helpers for named keystroke identity profiles."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
from pathlib import Path
from typing import Any

from keystroke_model import (ALGORITHM_ID, attempt_vector, cohort_scales,
                             prototype_score, robust_prototype)
from build_profile import load_attempt
from full_validation import evaluate_scores
from training_protocol import (PRACTICE_PHRASES, RANDOM_CHALLENGE_POLICY,
                               usable_attempt_files)

PBKDF2_ITERATIONS = 310_000


def make_password_record(password: str) -> dict[str, Any]:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return {"algorithm": "pbkdf2_hmac_sha256", "iterations": PBKDF2_ITERATIONS,
            "salt": salt.hex(), "digest": digest.hex()}


def check_password(password: str, record: dict[str, Any]) -> bool:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(record["salt"]), int(record["iterations"]))
    return hmac.compare_digest(digest.hex(), record["digest"])


def replace_password_record(current_password: str, new_password: str,
                            record: dict[str, Any]) -> dict[str, Any]:
    """Return a fresh salted record only when the current password is correct."""
    if not check_password(current_password, record):
        raise ValueError("Current shared password is incorrect")
    return make_password_record(new_password)


def cross_validate_profiles(profiles: dict[str, dict[str, Any]], output: Path,
                            min_attempts: int = 3, *,
                            names: tuple[str, ...] = ("dwell_time", "flight_time")) -> dict[str, Any]:
    """Validate random login prompts using profiles pooled across all phrases."""
    if len(profiles) < 2:
        raise ValueError("Create at least two named profiles to validate identity recognition")
    if min_attempts < 2:
        raise ValueError("Each training fold needs at least one remaining attempt")
    if len({r["name"].casefold() for r in profiles.values()}) != len(profiles):
        raise ValueError("Use distinct profile names")
    seen = set()
    unique_timings = set()
    prepared: dict[str, dict[str, Any]] = {}
    for profile_id, record in profiles.items():
        files = usable_attempt_files([Path(item) for item in record.get("attempt_files", [])])
        for path in files:
            if path.resolve() in seen:
                raise ValueError("Duplicate enrollment path")
            seen.add(path.resolve())
            features = load_attempt(path)
            values = tuple(tuple(features[k]) for k in ("dwell_time", "flight_time"))
            if values in unique_timings:
                raise ValueError("Repeated enrollment timings. Collect distinct attempts.")
            unique_timings.add(values)
        if len(files) < min_attempts:
            raise ValueError(f"{record['name']} needs at least {min_attempts} saved samples")
        groups: dict[str, list[Path]] = {}
        for path in files:
            groups.setdefault(path.parent.name, []).append(path)
        for group, group_files in groups.items():
            if len(group_files) < min_attempts:
                raise ValueError(f"{record['name']} needs at least {min_attempts} samples in {group}")
        prepared[profile_id] = {"name": record["name"], "groups": groups,
                                "attempts": {group: [load_attempt(path) for path in paths]
                                             for group, paths in groups.items()}}

    group_names = set(next(iter(prepared.values()))["groups"])
    if any(set(record["groups"]) != group_names for record in prepared.values()):
        raise ValueError("Every profile must have training attempts for the same phrase groups")
    required_phrases = {f"phrase_{index:02d}" for index in range(1, 4)}
    if group_names != required_phrases:
        raise ValueError("Every profile needs clean samples for all three enrollment phrases")
    groups = sorted(group_names)
    genuine: list[float] = []
    impostors: list[float] = []
    confusion = {prepared[key]["name"]: {prepared[key2]["name"]: 0 for key2 in prepared}
                 for key in prepared}
    correct = total = 0

    # Validate every phrase that the login screen can randomly select. Each
    # fold holds out the same phrase/repetition across profiles; prototypes pool
    # all other attempts from all training phrases.
    for prompt_group in groups:
        fold_count = min(len(person["attempts"][prompt_group])
                         for person in prepared.values())
        for heldout_index in range(fold_count):
            training_vectors = [attempt_vector(features)
                                for person in prepared.values()
                                for group in groups
                                for index, features in enumerate(person["attempts"][group])
                                if group != prompt_group or index != heldout_index]
            scales = cohort_scales(training_vectors)
            prototypes = {
                profile_id: robust_prototype(
                    attempt_vector(features)
                    for group in groups
                    for index, features in enumerate(person["attempts"][group])
                    if group != prompt_group or index != heldout_index)
                for profile_id, person in prepared.items()
            }
            for actual_id, actual in prepared.items():
                features = actual["attempts"][prompt_group][heldout_index]
                scores = {candidate_id: prototype_score(features, model, scales, names)
                          for candidate_id, model in prototypes.items()}
                genuine.append(scores[actual_id])
                impostors.append(max(value for candidate_id, value in scores.items()
                                     if candidate_id != actual_id))
                predicted = max(scores, key=scores.get)
                confusion[actual["name"]][prepared[predicted]["name"]] += 1
                correct += predicted == actual_id
                total += 1

    metrics = evaluate_scores(genuine, impostors, output)
    target_far = 0.05
    ordered_impostors = sorted(impostors)
    allowed_false_accepts = math.floor(target_far * len(ordered_impostors))
    threshold = (ordered_impostors[-allowed_false_accepts - 1]
                 if allowed_false_accepts < len(ordered_impostors)
                 else ordered_impostors[0] - 1e-12)
    observed_far = sum(score > threshold for score in impostors) / len(impostors)
    observed_frr = sum(score <= threshold for score in genuine) / len(genuine)
    all_vectors = [attempt_vector(features) for person in prepared.values()
                   for group in groups for features in person["attempts"][group]]
    timing_scales = cohort_scales(all_vectors)
    return {"metrics": metrics, "accuracy": correct / total, "correct": correct,
            "total": total, "confusion": confusion, "profile_count": len(prepared),
            "algorithm": ALGORITHM_ID, "timing_scales": timing_scales,
            "session_threshold": threshold, "target_far": target_far,
            "target_far_actual": observed_far, "target_frr_actual": observed_frr,
            "policy_thresholds": {"random_phrase": threshold}, "challenge_count": 1,
            "challenge_policy": RANDOM_CHALLENGE_POLICY,
            "validation_method": "leave-one-attempt-out across all three random practice prompts; each user's model pools the remaining training attempts; scoring uses timing only",
            "profile_ids": sorted(prepared)}
