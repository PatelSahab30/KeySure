"""Reproducible synthetic benchmark and a self-contained, offline report."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import webbrowser

from fresh_session_experiment import run_experiment
from training_protocol import PRACTICE_PHRASES

BASE = Path(__file__).resolve().parent
SEED = 22026


def generate(root: Path, seed: int = SEED):
    """Fictional means in milliseconds, independent attempts and a session shift."""
    rng = random.Random(seed)
    profiles = {}
    for person, (dwell, flight) in enumerate([(76, 59), (86, 103), (101, 69), (112, 99)], 1):
        name = f"P{person:02d}"
        row = {"name": name, "attempt_files": [], "holdout_files": []}
        profiles[name] = row
        for split, reps in [("attempt_files", 5), ("holdout_files", 4)]:
            shift = rng.gauss(0, 6) if split == "holdout_files" else 0
            for index, phrase in enumerate(PRACTICE_PHRASES, 1):
                directory = root / name / split / f"phrase_{index:02d}"
                directory.mkdir(parents=True, exist_ok=True)
                for repeat in range(reps):
                    pace = rng.gauss(0, 5) + shift
                    def draw(center, sd, count):
                        return [round(max(8, rng.gauss(center, sd)) / 1000, 6)
                                for _ in range(count)]
                    features = {
                        "dwell_time": draw(dwell + pace, 14 + person, len(phrase)),
                        "flight_time": draw(flight + pace * 1.4, 23 + 2 * person, len(phrase) - 4),
                    }
                    file = directory / f"attempt_{repeat}.json"
                    file.write_text(json.dumps({"features": features}), encoding="utf-8")
                    row[split].append(file)
    return profiles


def write_dashboard(report, path: Path, *, synthetic: bool):
    """Export scores with anonymous IDs only. Never embed arbitrary profile strings."""
    ids = list(report["training_attempts"])
    payload = {"synthetic": synthetic, "training": sum(report["training_attempts"].values()),
               "n": len(ids), "models": {}}
    for label, item in report["results"].items():
        payload["models"][label] = {
            "cut": item["threshold"], "auc": item["metrics"]["ROC_AUC"],
            "eer": item["metrics"]["EER"],
            "trials": [[ids.index(t["actual"]), ids.index(t["predicted"]),
                        t["genuine_score"], t["hardest_impostor_score"]] for t in item["trials"]]}
    template = (BASE / "dashboard.html").read_text(encoding="utf-8")
    text = json.dumps(payload, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(template.replace("__REPORT__", text), encoding="utf-8")


def benchmark(output: Path, seed: int = SEED):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        report = run_experiment(generate(root, seed), root / "results")
        write_dashboard(report, output / "demo.html", synthetic=True)
        summary = {label: {k: v for k, v in value.items() if k not in {"roc_path", "trials"}}
                   for label, value in report["results"].items()}
        result = {"synthetic": True, "seed": seed, "algorithm": report["algorithm"],
                  "training": 60, "holdout": 48, "models": summary}
        (output / "benchmark.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result


def open_report(path):
    url = path.resolve().as_uri()
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if key in os.environ:
            exe = Path(os.environ[key]) / "Google/Chrome/Application/chrome.exe"
            if exe.is_file():
                subprocess.Popen([str(exe), url])
                return
    webbrowser.open_new_tab(url)


def open_demo():
    path = BASE.parent / "docs" / "demo.html"
    if not path.exists():
        benchmark(path.parent)
    open_report(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=BASE.parent / "docs")
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    result = benchmark(args.output, args.seed)
    for label, row in result["models"].items():
        print(label, row["correct"], "/", row["total"], "correct accepts", row["correct_accepts"],
              "FAR", round(row["holdout_far"], 4), "FRR", round(row["holdout_frr"], 4),
              "AUC", round(row["metrics"]["ROC_AUC"], 4))
