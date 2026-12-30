"""Fast automated checks for core feature, profile, and decision behavior."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import math
from unittest.mock import patch

from authenticate import score_attempt
from build_profile import build_profile
from full_validation import evaluate_scores, run_validation
from keystroke_capture import save_attempt, summarize_events
from multi_user import (check_password, cross_validate_profiles, make_password_record,
                        replace_password_record)
from fresh_session_experiment import run_experiment
from keystroke_model import ALGORITHM_ID, attempt_vector, robust_prototype
from gui_app import AuthenticatorApp
from training_protocol import (RANDOM_CHALLENGE_POLICY, PHRASE_REPEATS, PRACTICE_PHRASES,
                               profile_is_trained, profile_progress)

WORKSPACE = Path(__file__).resolve().parent


class ProjectTests(unittest.TestCase):
    def test_mousewheel_scrolls_only_inside_registered_scrollable_tabs(self):
        canvas = SimpleNamespace()
        scrolls = []
        canvas.yview_scroll = lambda units, mode: scrolls.append((units, mode))
        content = SimpleNamespace(master=canvas)
        another_canvas = SimpleNamespace()
        other_scrolls = []
        another_canvas.yview_scroll = lambda units, mode: other_scrolls.append((units, mode))
        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.access_canvas = canvas
        app.scroll_canvases = [canvas, another_canvas]
        app.root = SimpleNamespace(winfo_containing=lambda _x, _y: content)

        result = app._on_access_mousewheel(SimpleNamespace(x_root=10, y_root=10, delta=-120, num=None))
        self.assertEqual(result, "break")
        self.assertEqual(scrolls, [(2, "units")])

        app.root = SimpleNamespace(winfo_containing=lambda _x, _y: SimpleNamespace(master=another_canvas))
        result = app._on_access_mousewheel(SimpleNamespace(x_root=10, y_root=10, delta=-120, num=None))
        self.assertEqual(result, "break")
        self.assertEqual(other_scrolls, [(2, "units")])
        app.root = SimpleNamespace(winfo_containing=lambda _x, _y: SimpleNamespace(master=None))
        result = app._on_access_mousewheel(SimpleNamespace(x_root=10, y_root=10, delta=120, num=None))
        self.assertIsNone(result)
        self.assertEqual(scrolls, [(2, "units")])
        self.assertEqual(other_scrolls, [(2, "units")])

    def test_registered_pane_scroll_animates_and_bubbles_at_its_edge(self):
        class Root:
            def __init__(self):
                self.callbacks = []

            def after(self, _delay, callback):
                self.callbacks.append(callback)
                return len(self.callbacks)

            def after_cancel(self, _job):
                pass

        class Pane:
            def __init__(self):
                self.top = 0.0

            def yview(self):
                return self.top, self.top + 0.5

            def yview_moveto(self, top):
                self.top = top

        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.root = Root()
        app._scroll_animations = {}
        pane = Pane()
        with patch("gui_app.time.monotonic", side_effect=[0.0, 0.14]):
            self.assertTrue(app._smooth_scroll_widget(pane, 2))
            app.root.callbacks.pop(0)()
        self.assertAlmostEqual(pane.top, 0.08)
        pane.top = 0.0
        self.assertFalse(app._smooth_scroll_widget(pane, -1))

    def test_changing_enrollment_phrase_restarts_active_capture(self):
        class Value:
            def __init__(self):
                self.value = None

            def set(self, value):
                self.value = value

        calls = []
        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.enroll_phrase_combo = SimpleNamespace(current=lambda: 1)
        app.enroll_phrase_index = Value()
        app.enroll_phrase_text = Value()
        app.enroll_status = Value()
        app.recording = True
        app.capture_mode = "enroll"
        app.cancel_current_capture = lambda: calls.append("cancel")
        app._select_profile = lambda: calls.append("refresh")
        app.start_enrollment_capture = lambda: calls.append("restart")

        app._enroll_phrase_changed()

        self.assertEqual(calls, ["cancel", "refresh", "restart"])
        self.assertEqual(app.enroll_phrase_index.value, 1)
        self.assertEqual(app.enroll_phrase_text.value, PRACTICE_PHRASES[1])
        self.assertIn("unfinished sample was discarded", app.enroll_status.value)

    def test_incomplete_timing_sample_rearms_capture(self):
        class Value:
            def __init__(self):
                self.value = None

            def set(self, value):
                self.value = value

        scheduled = []
        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.recording = True
        app.capture_mode = "test"
        app.login_password_verified = True
        app.challenge_phrase_index = 0
        app.events = []
        app.challenge_entry = SimpleNamespace(delete=lambda *_args: None)
        app.identify_button = SimpleNamespace(configure=lambda **_kwargs: None)
        app.score_tree = SimpleNamespace(get_children=lambda: ())
        app.login_result = Value()
        app.login_detail = Value()
        app.root = SimpleNamespace(after=lambda _delay, callback: scheduled.append(callback))
        app._write_access_event = lambda *_args: None
        app._end_recording = lambda: (setattr(app, "recording", False), setattr(app, "capture_mode", None))
        app._resume_test_capture = lambda: (setattr(app, "recording", True), setattr(app, "capture_mode", "test"))

        with patch("gui_app.summarize_events", return_value={"features": {
                "dwell_time": [0.1] * 2, "flight_time": [0.08] * 2}}):
            app.identify_typist()

        self.assertTrue(app.login_password_verified)
        self.assertFalse(app.recording)
        self.assertEqual(len(scheduled), 1)
        scheduled[0]()
        self.assertTrue(app.recording)
        self.assertEqual(app.capture_mode, "test")
        self.assertIn("Timing sample not accepted", app.login_result.value)

    def test_fixed_sentence_access_uses_timing_scores_not_entry_text(self):
        class Value:
            def __init__(self, value=""):
                self.value = value

            def set(self, value):
                self.value = value

        class Tree:
            def __init__(self):
                self.rows = {}

            def get_children(self):
                return tuple(self.rows)

            def delete(self, item):
                self.rows.pop(item, None)

            def insert(self, _parent, _where, iid, values):
                self.rows[iid] = values

        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.recording = True
        app.capture_mode = "test"
        app.capture_invalid_reason = None
        app.events = []
        app.login_password_verified = True
        app.challenge_phrase_index = 0
        app.challenge_entry = SimpleNamespace(
            get=lambda: (_ for _ in ()).throw(AssertionError("login text must not be read for identity matching")),
            delete=lambda *_args: None,
        )
        app.identify_button = SimpleNamespace(configure=lambda **_kwargs: None)
        app.login_result = Value()
        app.login_detail = Value()
        app.score_tree = Tree()
        app.cv_result = {"algorithm": ALGORITHM_ID, "challenge_policy": RANDOM_CHALLENGE_POLICY,
                         "profile_ids": ["alice", "bob"],
                         "timing_scales": [1.0] * 10,
                         "session_threshold": -0.3}
        app.records = {
            "alice": {"name": "ALICE", "attempt_files": [Path("a")], "model": {"score": -0.2}},
            "bob": {"name": "BOB", "attempt_files": [Path("b")], "model": {"score": -0.5}},
        }
        decisions = []
        app._write_access_event = lambda *args: decisions.append(args)
        app._end_recording = lambda: (setattr(app, "recording", False), setattr(app, "capture_mode", None))

        with patch("gui_app.summarize_events", return_value={"features": {
                "dwell_time": [0.1] * len(PRACTICE_PHRASES[0]), "flight_time": [0.08] * 24}}), \
             patch("gui_app.identity_mean_log_likelihood",
                   side_effect=lambda _features, model, _scales: model["score"]):
            app.identify_typist()

        self.assertIn("ACCESS GRANTED · ALICE", app.login_result.value)
        self.assertIn("Typed text was not stored", app.login_detail.value)
        self.assertEqual(decisions[0][0:2], ("ALICE", "GRANTED"))

    def test_edit_keys_mark_capture_for_discard(self):
        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.recording = True
        app.capture_mode = "enroll"
        app.capture_invalid_reason = None
        app.events = []
        app.key_tokens = {}
        app.pressed = set()
        app._key_press(SimpleNamespace(keysym="BackSpace"), "enroll")
        self.assertIn("Editing keys", app.capture_invalid_reason)
        app.capture_invalid_reason = None
        app._flag_capture_edit(None, "enroll")
        self.assertIn("Clipboard", app.capture_invalid_reason)
        app.capture_invalid_reason = None
        app._flag_capture_edit(None, "test")
        self.assertIsNone(app.capture_invalid_reason)

    @patch("gui_app.random.randrange", side_effect=[0, 2])
    def test_access_uses_random_lowercase_unpunctuated_sentence(self, choose):
        class Value:
            def __init__(self):
                self.value = ""

            def set(self, value):
                self.value = value

        chosen = []
        app = AuthenticatorApp.__new__(AuthenticatorApp)
        app.login_password_verified = True
        app.recording = False
        app.capture_mode = None
        app.challenge_phrase_index = 0
        app.challenge_phrase_order = [1, 0, 2]
        app.completed_challenge_indices = []
        app.challenge_phrase = Value()
        app.challenge_entry = SimpleNamespace(configure=lambda **_kwargs: None)
        app._start_recording = lambda *_args: (setattr(app, "recording", True), setattr(app, "capture_mode", "test"))

        app.start_test_capture()
        chosen.append(app.challenge_phrase_index)
        self.assertEqual(chosen[-1], 0)
        self.assertIn(PRACTICE_PHRASES[0], app.challenge_phrase.value)
        self.assertTrue(all(phrase == phrase.lower() and not phrase.endswith(".")
                            for phrase in PRACTICE_PHRASES))
        app.completed_challenge_indices.append(chosen[-1])

        app.recording = False
        app._start_recording = lambda *_args: (setattr(app, "recording", True), setattr(app, "capture_mode", "test"))
        app.start_test_capture()
        chosen.append(app.challenge_phrase_index)
        self.assertEqual(chosen, [0, 2])
        self.assertIn(PRACTICE_PHRASES[2], app.challenge_phrase.value)

    def test_enrollment_plan_is_15_samples(self):
        self.assertEqual(len(PRACTICE_PHRASES), 3)
        self.assertEqual(PHRASE_REPEATS, 5)
        self.assertEqual(profile_progress({}), (0, 15))
        self.assertFalse(profile_is_trained({0: 5, 1: 5, 2: 4}))
        self.assertTrue(profile_is_trained({0: 5, 1: 5, 2: 5}))

    def test_event_summary_dwell_and_flight(self):
        result = summarize_events([
            {"kind": "press", "key_id": "a", "time": 0.0},
            {"kind": "release", "key_id": "a", "time": 0.1},
            {"kind": "press", "key_id": "b", "time": 0.16},
            {"kind": "release", "key_id": "b", "time": 0.25},
        ])
        self.assertAlmostEqual(result["dwell_time"][0], 0.1)
        self.assertAlmostEqual(result["flight_time"][0], 0.06)

    def test_long_idle_gaps_are_excluded(self):
        result = summarize_events([
            {"kind": "press", "key_id": "a", "time": 0.0},
            {"kind": "release", "key_id": "a", "time": 0.1},
            {"kind": "press", "key_id": "b", "time": 2.0},
            {"kind": "release", "key_id": "b", "time": 2.1},
        ])
        self.assertEqual(result["flight_time"], [])
        self.assertEqual(len(result["dwell_time"]), 2)

    def test_saved_attempt_contains_timing_not_typed_text(self):
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as temp:
            path = save_attempt([
                {"kind": "press", "key_id": "key:0", "time": 1.0},
                {"kind": "release", "key_id": "key:0", "time": 1.1},
                {"kind": "press", "key_id": "key:1", "time": 1.16},
                {"kind": "release", "key_id": "key:1", "time": 1.25},
            ], Path(temp))
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("practice phrase", content)
            self.assertEqual(json.loads(content)["sample_count"]["dwell_time"], 2)

    def test_build_and_score_profile(self):
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as temp:
            root = Path(temp)
            attempts = []
            for index in range(2):
                path = root / f"attempt_{index}.json"
                path.write_text(json.dumps({"features": {
                    "dwell_time": [0.10, 0.11, 0.09, 0.105],
                    "flight_time": [0.08, 0.09, 0.075, 0.085],
                }}), encoding="utf-8")
                attempts.append(path)
            profile = build_profile(attempts)
            self.assertAlmostEqual(profile["features"]["dwell_time"]["mean"], 0.10125)
            self.assertEqual(profile["algorithm"], ALGORITHM_ID)
            self.assertEqual(len(profile["prototype"]), 10)
            self.assertTrue(math.isfinite(score_attempt({
                "dwell_time": [0.1, 0.102], "flight_time": [0.08, 0.084]
            }, profile)))

    def test_attempt_level_prototype_is_robust_to_one_outlier_attempt(self):
        rows = [[1.0 + index * 0.1] * 10 for index in range(3)] + [[50.0] * 10]
        prototype = robust_prototype(rows)
        self.assertEqual(prototype, [1.15] * 10)
        attempt = attempt_vector({"dwell_time": [0.09, 0.10, 0.11],
                                  "flight_time": [0.05, 0.06, 0.07]})
        self.assertEqual(len(attempt), 10)

    def test_validation_outputs_roc_and_bounded_metrics(self):
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as temp:
            metrics = run_validation(Path(temp), seed=11, attempts=100)
            self.assertTrue((Path(temp) / "roc_curve.png").is_file())
            self.assertTrue(0 <= metrics["EER"] <= 1)
            self.assertTrue(0 <= metrics["FAR_at_equal_error_threshold"] <= 1)
            self.assertTrue(0 <= metrics["FRR_at_equal_error_threshold"] <= 1)

    def test_captured_score_validation_separates_classes(self):
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as temp:
            metrics = evaluate_scores([4.0, 5.0, 6.0], [-6.0, -5.0, -4.0], Path(temp))
            self.assertEqual(metrics["EER"], 0.0)
            self.assertEqual(metrics["genuine_attempts"], 3)
            self.assertTrue((Path(temp) / "roc_curve.png").is_file())

    def test_password_hash_and_named_profile_cross_validation(self):
        password_record = make_password_record("coursework-pass")
        self.assertNotIn("coursework-pass", json.dumps(password_record))
        self.assertTrue(check_password("coursework-pass", password_record))
        self.assertFalse(check_password("wrong-pass", password_record))
        changed = replace_password_record("coursework-pass", "new-coursework-pass", password_record)
        self.assertTrue(check_password("new-coursework-pass", changed))
        self.assertFalse(check_password("coursework-pass", changed))
        with self.assertRaises(ValueError):
            replace_password_record("wrong-pass", "another-password", changed)
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as temp:
            root = Path(temp)
            profiles = {}
            for user_id, center in (("alice", 0.08), ("bob", 0.20)):
                paths = []
                for phrase_index in range(1, 4):
                    for attempt_index in range(5):
                        offset = attempt_index * 0.0005 + phrase_index * 0.0001
                        path = root / user_id / f"phrase_{phrase_index:02d}" / f"attempt_{attempt_index}.json"
                        path.parent.mkdir(parents=True, exist_ok=True)
                        values = [center + offset + (j % 4) * 0.001 for j in range(len(PRACTICE_PHRASES[phrase_index - 1]))]
                        flights = [center * 0.7 + offset + (j % 3) * 0.001 for j in range(20)]
                        path.write_text(json.dumps({"features": {"dwell_time": values, "flight_time": flights}}), encoding="utf-8")
                        paths.append(path)
                profiles[user_id] = {"name": user_id.title(), "attempt_files": paths}
            result = cross_validate_profiles(profiles, root / "cv")
            self.assertEqual(result["total"], 30)
            self.assertEqual(result["accuracy"], 1.0)
            self.assertEqual(result["algorithm"], ALGORITHM_ID)
            self.assertIn("leave-one-attempt-out", result["validation_method"])
            self.assertIsNotNone(result["session_threshold"])
            self.assertEqual(result["challenge_count"], 1)
            self.assertEqual(len(result["timing_scales"]), 10)
            self.assertLessEqual(result["target_far_actual"], result["target_far"] + 1e-12)
            self.assertTrue((root / "cv" / "roc_curve.png").is_file())

    def test_fresh_session_experiment_feature_ablation(self):
        with tempfile.TemporaryDirectory(dir=WORKSPACE) as temp:
            root = Path(temp)
            profiles = {}
            for user_id, center in (("alice", 0.08), ("bob", 0.20)):
                training, holdout = [], []
                for phrase_index, phrase in enumerate(PRACTICE_PHRASES, 1):
                    for i in range(8):
                        split = "training" if i < 5 else "holdout"
                        path = root / user_id / split / f"phrase_{phrase_index:02d}" / f"attempt_{i}.json"
                        path.parent.mkdir(parents=True, exist_ok=True)
                        offset = i * .0002 + phrase_index * .002
                        features = {"dwell_time": [center + offset + (j % 4) * .001 for j in range(len(phrase))],
                                    "flight_time": [center * .7 + offset + (j % 3) * .001 for j in range(16)]}
                        path.write_text(json.dumps({"features": features}), encoding="utf-8")
                        (training if i < 5 else holdout).append(path)
                profiles[user_id] = {"name": user_id.title(), "attempt_files": training, "holdout_files": holdout}
            output = root / "experiment"
            report = run_experiment(profiles, output)
            self.assertEqual(set(report["results"]), {"Dwell only", "Flight only", "Combined"})
            self.assertEqual(report["results"]["Combined"]["total"], 18)
            self.assertEqual(report["fresh_holdout_attempts"], {"Alice": 9, "Bob": 9})
            for result in report["results"].values():
                self.assertTrue(0 <= result["metrics"]["EER"] <= 1)
                self.assertTrue(Path(result["roc_path"]).is_file())
            self.assertTrue((output / "fresh_session_report.json").is_file())
            self.assertTrue((output / "fresh_session_trials.csv").is_file())


if __name__ == "__main__":
    unittest.main()
