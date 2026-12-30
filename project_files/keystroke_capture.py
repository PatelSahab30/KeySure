"""Collect dwell and flight timings for a single consenting user's attempt.

Only derived dwell/flight timing arrays are stored; literal typed characters
and key identifiers are never written to disk. The desktop UI owns capture and cancellation.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

def summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert timestamped press/release events to dwell/flight features."""
    pressed: dict[str, float] = {}
    dwell: list[float] = []
    flight: list[float] = []
    last_press = None
    previous_release: float | None = None
    for event in events:
        if event["kind"] == "reset":
            # A corrected character splits the attempt into clean timing segments.
            # This prevents the pause spent correcting a typo from becoming flight time.
            pressed.clear()
            last_press = None
            previous_release = None
            continue
        key_id = str(event["key_id"])
        timestamp = float(event["time"])
        if event["kind"] == "press":
            if key_id in pressed:  # Ignore auto-repeat while a key is held.
                continue
            if previous_release is not None:
                flight_duration = timestamp - previous_release
                if 0.0 < flight_duration <= 1.0:
                    flight.append(flight_duration)
            pressed[key_id] = timestamp
            last_press = key_id
            previous_release = None
        elif event["kind"] == "release" and key_id in pressed:
            start = pressed.pop(key_id)
            dwell_duration = timestamp - start
            if 0.0 < dwell_duration <= 2.0:
                dwell.append(dwell_duration)
            if key_id == last_press:
                previous_release = timestamp
    return {
        "dwell_time": dwell,
        "flight_time": flight,
        "features": {"dwell_time": dwell, "flight_time": flight},
    }


def save_attempt(events: list[dict[str, Any]], output: Path) -> Path:
    """Summarize timing events and save a timing-only JSON attempt."""
    result = summarize_events(events)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"attempt_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json"
    payload = {
        "schema_version": 1,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "units": "seconds",
        "sample_count": {name: len(values) for name, values in result["features"].items()},
        "features": result["features"],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
