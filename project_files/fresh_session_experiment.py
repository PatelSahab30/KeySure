"""Fresh-session holdout evaluation and dwell/flight ablation experiments."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from build_profile import build_profile, load_attempt
from full_validation import evaluate_scores
from keystroke_model import ALGORITHM_ID, prototype_score
from multi_user import cross_validate_profiles
from training_protocol import usable_attempt_files

FEATURE_SETS = {
    "Dwell only": ("dwell_time",),
    "Flight only": ("flight_time",),
    "Combined": ("dwell_time", "flight_time"),
}


def _score(features: dict[str, list[float]], model: dict[str, Any], names: tuple[str, ...],
           scales: list[float]) -> float:
    """Use the same robust attempt-level score as access and model validation."""
    return prototype_score(features, model["prototype"], scales, names)


def run_experiment(profiles: dict[str, dict[str, Any]], output: Path,
                   min_training: int = 5, min_holdout: int = 2) -> dict[str, Any]:
    """Train on enrollment attempts; test only explicitly collected fresh-session attempts.

    profiles maps id -> {name, attempt_files, holdout_files}. Holdout records are never
    included when fitting profile models. Impostor score per trial uses the strongest
    competing enrolled identity (a conservative open-set proxy).
    """
    if len(profiles) < 2:
        raise ValueError("Fresh-session identity testing needs at least two named profiles")
    # Compare the timing arrays themselves, so a renamed copy also fails.
    def fingerprint(path):
        features = load_attempt(path)
        return tuple(tuple(features[k]) for k in ("dwell_time", "flight_time"))

    training_samples = {fingerprint(path) for profile in profiles.values()
                        for path in usable_attempt_files(list(map(Path, profile["attempt_files"])))}
    held_out = set()
    prepared: dict[str, dict[str, Any]] = {}
    for profile_id, record in profiles.items():
        training = usable_attempt_files([Path(p) for p in record.get("attempt_files", [])])
        holdout = usable_attempt_files([Path(p) for p in record.get("holdout_files", [])])
        for sample in holdout:
            key = fingerprint(sample)
            if key in training_samples or key in held_out:
                raise ValueError("Duplicate or overlapping holdout. Record fresh timing samples.")
            held_out.add(key)
        train_groups: dict[str, list[Path]] = {}
        holdout_groups: dict[str, list[Path]] = {}
        for path in training:
            train_groups.setdefault(path.parent.name, []).append(path)
        for path in holdout:
            holdout_groups.setdefault(path.parent.name, []).append(path)
        if len(training) < min_training:
            raise ValueError(f"{record['name']} needs at least {min_training} enrollment samples")
        if len(holdout) < min_holdout:
            raise ValueError(f"{record['name']} needs at least {min_holdout} fresh-session test samples")
        if set(train_groups) != set(holdout_groups):
            raise ValueError(f"{record['name']} needs fresh holdouts for the same practice phrases used in training")
        for group, paths in train_groups.items():
            if len(paths) < min_training:
                raise ValueError(f"{record['name']} needs at least {min_training} training samples in {group}")
            if len(holdout_groups[group]) < min_holdout:
                raise ValueError(f"{record['name']} needs at least {min_holdout} fresh holdouts in {group}")
        model = build_profile(training)
        prepared[profile_id] = {"name": record["name"], "training": training,
                                "holdout": holdout, "train_groups": train_groups,
                                "holdout_groups": holdout_groups, "model": model}

    expected_groups = set(next(iter(prepared.values()))["train_groups"])
    if any(set(row["train_groups"]) != expected_groups for row in prepared.values()):
        raise ValueError("Every person must have training data for the same practice phrases")

    results: dict[str, Any] = {}
    for label, names in FEATURE_SETS.items():
        label_dir = output / label.lower().replace(" ", "_")
        calibration = cross_validate_profiles(profiles, label_dir / "calibration", min_training, names=names)
        frozen = calibration["session_threshold"]
        genuine: list[float] = []
        impostor: list[float] = []
        confusion = {p["name"]: {q["name"]: 0 for q in prepared.values()} for p in prepared.values()}
        correct = total = 0
        trial_rows: list[dict[str, Any]] = []
        for actual_id, actual in prepared.items():
            for path in actual["holdout"]:
                features = load_attempt(path)
                phrase_group = path.parent.name
                scores = {candidate_id: _score(features, candidate["model"], names,
                                               calibration["timing_scales"])
                          for candidate_id, candidate in prepared.items()}
                own = scores[actual_id]
                hardest = max(value for candidate_id, value in scores.items() if candidate_id != actual_id)
                genuine.append(own)
                impostor.append(hardest)
                predicted_id = max(scores, key=scores.get)
                confusion[actual["name"]][prepared[predicted_id]["name"]] += 1
                correct += predicted_id == actual_id
                total += 1
                trial_rows.append({"actual": actual["name"], "predicted": prepared[predicted_id]["name"],
                                   "genuine_score": own, "hardest_impostor_score": hardest,
                                   "phrase": phrase_group, "sample": path.name})
        metrics = evaluate_scores(genuine, impostor, label_dir)
        results[label] = {"threshold": frozen,
                          "holdout_far": sum(x > frozen for x in impostor) / total,
                          "holdout_frr": sum(x <= frozen for x in genuine) / total,
                          "correct_accepts": sum(g > frozen and g > other for g, other in zip(genuine, impostor)),
                          "accuracy": correct / total, "correct": correct, "total": total,
                          "metrics": metrics, "confusion": confusion, "trials": trial_rows,
                          "roc_path": str(label_dir / "roc_curve.png")}

    output.mkdir(parents=True, exist_ok=True)
    report = {"experiment": "fresh_session_feature_ablation", "algorithm": ALGORITHM_ID,
              "training_attempts": {
                  row["name"]: len(row["training"]) for row in prepared.values()},
              "fresh_holdout_attempts": {row["name"]: len(row["holdout"]) for row in prepared.values()},
              "results": results,
              "caveat": "Holdouts are excluded from fitting and calibration. Session separation is operator-controlled. FAR uses the strongest enrolled competitor, not unknown users."
              }
    (output / "fresh_session_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    # Flat, spreadsheet-friendly trial table.
    with (output / "fresh_session_trials.csv").open("w", encoding="utf-8", newline="") as stream:
        import csv
        def safe_cell(text):
            return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
        writer = csv.writer(stream)
        writer.writerow(["feature_set", "actual", "predicted", "phrase", "genuine_score", "hardest_impostor_score", "sample"])
        for label, result in results.items():
            for row in result["trials"]:
                writer.writerow([label, safe_cell(row["actual"]), safe_cell(row["predicted"]), row["phrase"], row["genuine_score"],
                                 row["hardest_impostor_score"], safe_cell(row["sample"])])
    return report
