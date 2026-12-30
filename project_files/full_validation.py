"""Synthetic FAR/FRR/EER and ROC validation using Python's standard library."""

from __future__ import annotations

import argparse
import math
import random
import struct
import zlib
from pathlib import Path

FEATURES = ("dwell_time", "flight_time")


def make_attempt(rng: random.Random, mean: float, std: float, count: int) -> dict[str, list[float]]:
    return {
        "dwell_time": [max(0.01, rng.gauss(mean, std)) for _ in range(count)],
        "flight_time": [max(0.005, rng.gauss(mean * 0.8, std * 1.3)) for _ in range(count)],
    }


def make_profile(data: dict[str, list[float]]) -> dict:
    profile = {"features": {}}
    for name, values in data.items():
        mean = sum(values) / len(values)
        variance = sum((x - mean) ** 2 for x in values) / len(values)
        profile["features"][name] = {"mean": mean, "std": max(math.sqrt(variance), 1e-4)}
    return profile


def llr(features: dict[str, list[float]], genuine: dict, impostor: dict) -> float:
    score = 0.0
    for name in FEATURES:
        for x in features[name]:
            for model, sign in ((genuine, 1), (impostor, -1)):
                params = model["features"][name]
                std = max(params["std"], 1e-4)
                score += sign * (-0.5 * math.log(2 * math.pi * std * std) -
                                 (x - params["mean"]) ** 2 / (2 * std * std))
    return score


def write_png(path: Path, fars: list[float], tars: list[float], eer_index: int) -> None:
    """Write a compact ROC plot PNG without third-party imaging packages."""
    width, height = 800, 600
    image = bytearray([255, 255, 255] * width * height)

    def pixel(x: int, y: int, color: tuple[int, int, int]) -> None:
        if 0 <= x < width and 0 <= y < height:
            offset = (y * width + x) * 3
            image[offset:offset + 3] = bytes(color)

    def line(x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int], thickness: int = 1) -> None:
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        error = dx + dy
        while True:
            for ox in range(-(thickness // 2), thickness // 2 + 1):
                for oy in range(-(thickness // 2), thickness // 2 + 1):
                    pixel(x0 + ox, y0 + oy, color)
            if x0 == x1 and y0 == y1:
                break
            twice = 2 * error
            if twice >= dy:
                error += dy
                x0 += sx
            if twice <= dx:
                error += dx
                y0 += sy

    left, top, plot_w, plot_h = 72, 35, 680, 500
    grid = (225, 230, 236)
    for step in range(6):
        x = left + step * plot_w // 5
        y = top + step * plot_h // 5
        line(x, top, x, top + plot_h, grid)
        line(left, y, left + plot_w, y, grid)
    line(left, top, left, top + plot_h, (50, 57, 65), 2)
    line(left, top + plot_h, left + plot_w, top + plot_h, (50, 57, 65), 2)
    line(left, top + plot_h, left + plot_w, top, (165, 170, 178), 1)
    coords = [(left + round(max(0, min(1, x)) * plot_w),
               top + plot_h - round(max(0, min(1, y)) * plot_h)) for x, y in zip(fars, tars)]
    coords.sort()
    for first, second in zip(coords, coords[1:]):
        line(first[0], first[1], second[0], second[1], (31, 119, 180), 3)
    if fars:
        point = (left + round(max(0, min(1, fars[eer_index])) * plot_w),
                 top + plot_h - round(max(0, min(1, tars[eer_index])) * plot_h))
        for ox in range(-6, 7):
            for oy in range(-6, 7):
                if ox * ox + oy * oy <= 36:
                    pixel(point[0] + ox, point[1] + oy, (214, 39, 40))

    raw = b"".join(b"\0" + image[y * width * 3:(y + 1) * width * 3] for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    path.write_bytes(png)


def run_validation(output: Path, seed: int = 7, attempts: int = 500) -> dict[str, float]:
    if attempts < 2:
        raise ValueError("Use at least 2 attempts per class")
    rng = random.Random(seed)
    train_n = 6000
    genuine_train = make_attempt(rng, 0.105, 0.022, train_n)
    impostor_train = make_attempt(rng, 0.112, 0.028, train_n)
    genuine_profile, impostor_profile = make_profile(genuine_train), make_profile(impostor_train)
    genuine_scores = [llr(make_attempt(rng, 0.105, 0.022, 28), genuine_profile, impostor_profile)
                      for _ in range(attempts)]
    impostor_scores = [llr(make_attempt(rng, 0.112, 0.028, 28), genuine_profile, impostor_profile)
                       for _ in range(attempts)]
    metrics = evaluate_scores(genuine_scores, impostor_scores, output)
    print("Validation metrics (synthetic data):")
    for key, value in metrics.items():
        print(f"  {key}: {value}")
    print(f"ROC plot: {output / 'roc_curve.png'}")
    return metrics


def evaluate_scores(genuine_scores: list[float], impostor_scores: list[float], output: Path) -> dict[str, float]:
    """Calculate FAR/FRR/EER and render an ROC curve from held-out scores."""
    if not genuine_scores or not impostor_scores:
        raise ValueError("Need both genuine and impostor attempts to compute ROC metrics")
    all_scores = genuine_scores + impostor_scores
    low, high = min(all_scores), max(all_scores)
    span = max(high - low, 1.0)
    thresholds = [low - span] + sorted(set(all_scores)) + [high + span]
    genuine_n, impostor_n = len(genuine_scores), len(impostor_scores)
    fars = [sum(score > threshold for score in impostor_scores) / impostor_n for threshold in thresholds]
    frrs = [sum(score <= threshold for score in genuine_scores) / genuine_n for threshold in thresholds]
    eer_index = min(range(len(thresholds)), key=lambda i: abs(fars[i] - frrs[i]))
    eer = (fars[eer_index] + frrs[eer_index]) / 2
    roc_points = sorted(zip(fars, [1 - value for value in frrs]))
    auc = sum((x2 - x1) * (y1 + y2) / 2
              for (x1, y1), (x2, y2) in zip(roc_points, roc_points[1:]))
    output.mkdir(parents=True, exist_ok=True)
    write_png(output / "roc_curve.png", fars, [1 - value for value in frrs], eer_index)
    return {"FAR_at_equal_error_threshold": fars[eer_index],
            "FRR_at_equal_error_threshold": frrs[eer_index],
            "EER": eer, "threshold_at_equal_error": thresholds[eer_index],
            "ROC_AUC": auc,
            "genuine_attempts": genuine_n, "impostor_attempts": impostor_n}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("validation_output"))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--attempts", type=int, default=500)
    args = parser.parse_args()
    run_validation(args.output_dir, args.seed, args.attempts)


if __name__ == "__main__":
    main()
