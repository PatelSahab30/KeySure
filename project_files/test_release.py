"""Release regression tests. All attempts are fictional and temporary."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch
import tkinter as tk

from gui_app import AuthenticatorApp
from training_protocol import PRACTICE_PHRASES, complete_sample, usable_attempt_files
from keystroke_capture import summarize_events
from keystroke_model import attempt_vector
from full_validation import evaluate_scores
from fresh_session_experiment import run_experiment
from lab import generate, write_dashboard


class ResearchTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_overlap_never_reuses_previous_release(self):
        events = [{"kind": kind, "key_id": k, "time": t} for kind,k,t in [
            ("press","a",0), ("press","b",.03), ("release","b",.08),
            ("release","a",.10), ("press","c",.14), ("press","d",.15)]]
        row = summarize_events(events)
        self.assertEqual(len(row["flight_time"]), 1)
        self.assertAlmostEqual(row["flight_time"][0], .06)

    def test_rejects_short_nonfinite_or_long(self):
        n = len(PRACTICE_PHRASES[0])
        for d in [[.1]*(n-1), [.1]*(n+1), [.1]*(n-1)+[float("nan")]]:
            self.assertFalse(complete_sample({"dwell_time":d, "flight_time":[.1]*8},0))

    def test_model_has_no_key_order_or_text_input(self):
        a = {"dwell_time":[.11,.09,.12], "flight_time":[.03,.08]}
        b = {k:list(reversed(v)) for k,v in a.items()}
        self.assertEqual(attempt_vector(a), attempt_vector(b))
        self.assertEqual(len(attempt_vector(a)), 10)

    def test_bad_counts_and_unreadable_json(self):
        p = generate(self.root)["P01"]["attempt_files"][0]
        obj = json.loads(p.read_text())
        obj["sample_count"] = {"dwell_time":2, "flight_time":9}
        p.write_text(json.dumps(obj))
        self.assertEqual(usable_attempt_files([p]), [])
        p.write_text("{")
        self.assertEqual(usable_attempt_files([p]), [])

    def test_roc_ties_are_chance(self):
        stats = evaluate_scores([1,1],[1,1],self.root)
        self.assertAlmostEqual(stats["ROC_AUC"],.5)

    def test_duplicate_enrollment_across_profiles(self):
        from multi_user import cross_validate_profiles
        rows = generate(self.root)
        first = rows["P01"]["attempt_files"][0]
        rows["P02"]["attempt_files"][1].write_bytes(first.read_bytes())
        with self.assertRaisesRegex(ValueError, "Repeated enrollment"):
            cross_validate_profiles(rows,self.root/"out")

    def test_rejects_copied_enrollment(self):
        rows = generate(self.root)
        rows["P01"]["holdout_files"][0].write_bytes(rows["P02"]["attempt_files"][0].read_bytes())
        with self.assertRaisesRegex(ValueError,"overlapping"):
            run_experiment(rows,self.root/"out")

    def test_holdout_does_not_change_calibration(self):
        rows = generate(self.root)
        rows["P01"]["name"] = "PrivateAlias"
        first = run_experiment(rows,self.root/"first")
        p = rows["P01"]["holdout_files"][0]
        obj = json.loads(p.read_text())
        obj["features"]["dwell_time"] = [.3]*len(PRACTICE_PHRASES[0])
        p.write_text(json.dumps(obj))
        second = run_experiment(rows,self.root/"second")
        for key in first["results"]:
            self.assertEqual(first["results"][key]["threshold"],second["results"][key]["threshold"])
        self.assertNotEqual(first["results"]["Combined"]["trials"],second["results"]["Combined"]["trials"])
        write_dashboard(first,self.root/"report.html",synthetic=False)
        doc = (self.root/"report.html").read_text(encoding="utf8")
        self.assertNotIn("PrivateAlias",doc)
        self.assertNotIn("__REPORT__",doc)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = AuthenticatorApp(self.root, data_dir=self.directory)
        self.root.update()
        dialogs = patch("gui_app.messagebox")
        self.dialogs = dialogs.start()
        self.addCleanup(dialogs.stop)
        self.dialogs.showerror.side_effect = AssertionError
        self.dialogs.showwarning.side_effect = AssertionError

    def test_no_password_reset_shortcut(self):
        with self.assertRaises(ValueError):
            self.app.open_password_flow("forgot")

    def test_enroll_validate_and_verify(self):
        a = self.app
        self.assertEqual(a.notebook.index("current"),1)
        password = "unit-test-only"
        for box in (a.setup_password, a.setup_confirm):
            box.insert(0,password)
        a.set_shared_password()
        self.assertNotIn(password,a.vault_path.read_text())
        a.notebook.select(a.enroll_tab)
        self.root.update()
        for person, center in [("One",.08),("Two",.16)]:
            a.name_entry.insert(0,person)
            a.add_profile()
            for i, prompt in enumerate(PRACTICE_PHRASES):
                a.enroll_phrase_combo.current(i)
                a._enroll_phrase_changed()
                for j in range(5):
                    a.start_enrollment_capture()
                    self.type_sample(prompt,center+j*.0001+i*.000007)
                    a.stop_enrollment_capture()
            self.assertIsNotNone(a._selected()["model"])
        a.validate_profiles()
        self.assertEqual(a.cv_result["total"],30)
        a.notebook.select(a.test_tab)
        self.root.update()
        a.test_entry.insert(0,"wrong")
        a.verify_login_password()
        self.assertFalse(a.recording)
        a.test_entry.insert(0,password)
        a.verify_login_password()
        self.assertTrue(a.recording)
        self.type_sample(PRACTICE_PHRASES[a.challenge_phrase_index],.0802)
        a.identify_typist()
        self.assertIn("ACCESS GRANTED",a.login_result.get())
        self.assertIn("One",a.login_result.get())
        self.assertFalse(a.events or a.key_tokens or a.pressed)
        self.assertFalse(a.login_password_verified)
        for f in self.directory.rglob("*.json"):
            self.assertNotIn(PRACTICE_PHRASES[0], f.read_text(encoding="utf8"))
        a.notebook.select(a.experiment_tab)
        self.root.update()
        for user, center in [("One",.08),("Two",.16)]:
            a.holdout_person.set(user)
            for i, phrase in enumerate(PRACTICE_PHRASES):
                for j in range(2):
                    a.holdout_phrase_combo.current(i)
                    a.start_holdout_capture()
                    self.type_sample(phrase, center + .00003*(1+j+2*i))
                    a.save_holdout_capture()
        with patch("lab.open_report") as display:
            a.run_fresh_experiment()
            display.assert_called_once()
        report = self.directory / "fresh_session_experiment"
        self.assertTrue((report/"dashboard.html").is_file())
        self.assertEqual(len(a.experiment_tree.get_children()),3)
        a.notebook.select(a.test_tab)
        self.root.update()
        first = next(self.directory.rglob("practice_attempts_v4/phrase_01/attempt_*.json"))
        first.write_text("{}")
        a.test_entry.insert(0,password)
        a.verify_login_password()
        self.assertIsNone(a.cv_result)
        self.assertFalse(a.recording)

    def type_sample(self,prompt,center):
        a = self.app
        self.assertTrue(a.recording)
        t = 1.0
        for j,ch in enumerate(prompt):
            event = SimpleNamespace(char=ch,keysym=ch if ch!=" " else "space")
            with patch("gui_app.time.monotonic",return_value=t):
                a._key_press(event,a.capture_mode)
            a.capture_entry.insert("end",ch)
            a.capture_entry.icursor("end")
            t += center + j%3*.002
            with patch("gui_app.time.monotonic",return_value=t):
                a._key_release(event,a.capture_mode)
            t += center*.65 + j%4*.001
