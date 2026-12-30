"""Polished multi-user enrollment and password-protected identity demo."""

from __future__ import annotations

import json
import hashlib
import random
import shutil
import time
import tkinter as tk
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from tkinter import messagebox, simpledialog, ttk
from authenticate import identity_mean_log_likelihood
from build_profile import build_profile
from keystroke_model import ALGORITHM_ID
from full_validation import evaluate_scores
from keystroke_capture import save_attempt, summarize_events
from multi_user import (check_password, cross_validate_profiles, make_password_record,
                        replace_password_record)
from fresh_session_experiment import run_experiment
from training_protocol import (complete_sample, PRACTICE_PHRASES, PHRASE_REPEATS, PROTOCOL_ID, RANDOM_CHALLENGE_POLICY, phrase_directory,
                               load_profile_attempts, profile_progress, profile_is_trained,
                               usable_attempt_files, attempt_quality_counts)


class AuthenticatorApp:
    MIN_SAMPLES = 5
    MIN_CLEAN_SAMPLES = PHRASE_REPEATS
    ACCESS_CHALLENGE_COUNT = 1
    HOLDOUT_REPEATS = 2

    def __init__(self, root: tk.Tk, *, data_dir: Path | None = None) -> None:
        self.root = root
        self.base = Path(__file__).resolve().parent
        self.data = data_dir or self.base / "app_data" / "strict_v4"
        self.profiles_dir = self.data / "profiles"
        self.settings_path = self.data / "settings.json"
        self.vault_path = self.data / "vault.json"
        self.access_log_path = self.data / "access_log.jsonl"
        self.index_path = self.profiles_dir / "index.json"
        self.validation_dir = self.data / "validation"
        self.data.mkdir(exist_ok=True, parents=True)
        self.profiles_dir.mkdir(exist_ok=True)
        self.dark_mode = self._load_theme_preference()
        self.records: dict[str, dict[str, Any]] = {}
        self.vault: dict[str, Any] | None = None
        self.password_change_mode = False
        self.cv_result: dict[str, Any] | None = None
        self.capture_mode: str | None = None
        self.capture_profile_id: str | None = None
        self.login_password_verified = False
        self.challenge_phrase_index: int | None = None
        self.challenge_phrase_order: list[int] = []
        self.completed_challenge_indices: list[int] = []
        self.challenge_score_rows: list[dict[str, float]] = []
        self.recording = False
        self.events: list[dict[str, Any]] = []
        self.key_tokens: dict[str, str] = {}
        self.pressed: set[str] = set()
        self.capture_invalid_reason: str | None = None
        self.capture_entry: ttk.Entry | None = None
        self.chart: tk.PhotoImage | None = None
        self.experiment_charts: list[tk.PhotoImage] = []
        self.scroll_canvases: list[tk.Canvas] = []
        self._scroll_contents: dict[tk.Canvas, tk.Widget] = {}
        self._tree_scrollbars: dict[ttk.Treeview, ttk.Scrollbar] = {}
        self._scroll_animations: dict[tk.Widget, dict[str, Any]] = {}

        self.root.title("KeySure  |  Typing rhythm lab")
        self.root.report_callback_exception = self._report_callback_exception
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        # A centered, comfortably sized first window keeps the interface readable
        # without stretching cards and tables across very wide displays. Users
        # can still maximize it whenever they want more workspace.
        window_width = min(1480, max(960, screen_width - 96))
        window_height = min(900, max(640, screen_height - 120))
        self.root.geometry(f"{window_width}x{window_height}+{max(0, (screen_width - window_width) // 2)}+{max(0, (screen_height - window_height) // 2)}")
        self.root.minsize(min(960, window_width), min(640, window_height))
        self.root._keysure_app = self
        self._style()
        self._load_data()
        self._build_ui()
        self._refresh_all()
        self._refresh_access_log()
        if not self.vault:
            self.open_password_flow("set")
        # Keep wheel scrolling in the table under the pointer, otherwise route
        # it to the active tab's outer canvas.
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.unbind_all(sequence)
        self.root.bind_all("<Return>", self._global_enter_action, add="+")
        self.root.bind_all("<MouseWheel>", self._on_access_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self._on_access_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self._on_access_mousewheel, add="+")

    def _style(self) -> None:
        p = self._colors()
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        self.root.configure(background=p["bg"])
        style.configure(".", font=("Segoe UI", 10), foreground=p["fg"], background=p["bg"])
        style.configure("TFrame", background=p["bg"])
        style.configure("Card.TFrame", background=p["card"])
        style.configure("TLabel", background=p["bg"], foreground=p["fg"], font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=p["card"], foreground=p["fg"], font=("Segoe UI", 10))
        style.configure("Brand.TLabel", background=p["bg"], foreground=p["brand"], font=("Segoe UI", 27, "bold"))
        style.configure("Muted.TLabel", background=p["bg"], foreground=p["muted"], font=("Segoe UI", 10))
        style.configure("CardTitle.TLabel", background=p["card"], foreground=p["title"], font=("Segoe UI", 13, "bold"))
        style.configure("Metric.TLabel", background=p["card"], foreground=p["accent"], font=("Segoe UI", 18, "bold"))
        style.configure("TButton", padding=(12, 8), background=p["button"], foreground=p["fg"],
                        font=("Segoe UI", 10), relief="flat", borderwidth=0, focusthickness=1)
        style.map("TButton", background=[("disabled", p["disabled"]), ("pressed", p["button_active"]),
                                         ("active", p["button_active"])],
                  foreground=[("disabled", p["disabled_fg"])])
        style.configure("Accent.TButton", padding=(14, 9), background=p["accent"], foreground=p["accent_fg"],
                        font=("Segoe UI", 10, "bold"), relief="flat", borderwidth=0, focusthickness=1)
        style.map("Accent.TButton", background=[("disabled", p["disabled"]), ("active", p["accent_active"])],
                  foreground=[("disabled", p["disabled_fg"])])
        style.configure("Theme.TButton", padding=(12, 8), background=p["button"], foreground=p["accent"],
                        font=("Segoe UI", 10, "bold"), relief="flat", borderwidth=0)
        style.configure("TEntry", padding=(10, 8), fieldbackground=p["input"], foreground=p["fg"],
                        borderwidth=1, relief="flat")
        style.configure("TCombobox", padding=(8, 6), fieldbackground=p["input"], foreground=p["fg"],
                        borderwidth=1, relief="flat")
        style.map("TCombobox", fieldbackground=[("readonly", p["input"])], foreground=[("readonly", p["fg"])])
        style.configure("Treeview", background=p["card"], fieldbackground=p["card"], foreground=p["fg"],
                        rowheight=32, font=("Segoe UI", 10), borderwidth=0, relief="flat")
        style.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", p["select_fg"])])
        style.configure("Treeview.Heading", background=p["button"], foreground=p["muted"],
                        font=("Segoe UI", 9, "bold"), padding=(10, 9), relief="flat", borderwidth=0)
        style.map("Treeview.Heading", background=[("active", p["button_active"])])
        style.configure("TNotebook", background=p["bg"], borderwidth=0, tabmargins=(0, 0, 5, 0))
        style.configure("TNotebook.Tab", background=p["button"], foreground=p["fg"],
                        padding=(16, 10), font=("Segoe UI", 10, "bold"), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", p["card"])], foreground=[("selected", p["accent"])])
        style.configure("TProgressbar", background=p["accent"], troughcolor=p["button"], bordercolor=p["border"])
        style.configure("Vertical.TScrollbar", background=p["button"], troughcolor=p["bg"],
                        arrowcolor=p["muted"], borderwidth=0, arrowsize=12, width=12)
        self._update_native_widget_colors(self.root)

    def _maximize_window(self) -> None:
        try:
            self.root.state("zoomed")
        except tk.TclError:
            # The initial screen-aware geometry remains active on platforms
            # without a native maximized-window state.
            pass

    def _colors(self) -> dict[str, str]:
        if self.dark_mode:
            return {"bg": "#0d202c", "card": "#142e3f", "fg": "#e7edf7", "muted": "#a2aec2",
                    "brand": "#f8fafc", "title": "#f1f5f9", "accent": "#75e1ca", "accent_fg": "#10172b",
                    "accent_active": "#a1f1df", "disabled": "#29364a", "disabled_fg": "#8592a8",
                    "button": "#202d43", "button_active": "#2d3c55", "input": "#0f192b",
                    "border": "#33425b", "select": "#09796b", "select_fg": "#ffffff"}
        return {"bg": "#f1f4f6", "card": "#ffffff", "fg": "#172033", "muted": "#64728a",
                "brand": "#101b34", "title": "#18243a", "accent": "#006e66", "accent_fg": "#ffffff",
                "accent_active": "#005951", "disabled": "#e7ebf3", "disabled_fg": "#8792a5",
                "button": "#edf1f8", "button_active": "#dfe7f4", "input": "#ffffff",
                "border": "#dbe3ef", "select": "#006e66", "select_fg": "#ffffff"}

    def _update_native_widget_colors(self, widget: tk.Misc) -> None:
        p = self._colors()
        for child in widget.winfo_children():
            if isinstance(child, tk.Canvas):
                child.configure(background=p["card"])
            self._update_native_widget_colors(child)

    def _on_access_mousewheel(self, event: Any) -> str | None:
        """Smooth-scroll the deepest pane under the pointer, bubbling at its edges."""
        try:
            target = self.root.winfo_containing(event.x_root, event.y_root)
        except tk.TclError:
            return None
        if target is None:
            return None

        if getattr(event, "num", None) == 4:
            units = -2.5
        elif getattr(event, "num", None) == 5:
            units = 2.5
        else:
            delta = getattr(event, "delta", 0)
            if not delta:
                return None
            units = -delta / 120 * 2.5
            if abs(units) < 0.1:
                units = -0.1 if delta > 0 else 0.1

        widget = target
        while widget is not None:
            for tree, scrollbar in getattr(self, "_tree_scrollbars", {}).items():
                if widget == tree or widget == scrollbar:
                    if self._smooth_scroll_widget(tree, units):
                        return "break"
            for canvas, content in getattr(self, "_scroll_contents", {}).items():
                if widget == content:
                    if self._smooth_scroll_widget(canvas, units):
                        return "break"
            if widget in getattr(self, "scroll_canvases", ()):
                if self._smooth_scroll_widget(widget, units):
                    return "break"
            widget = getattr(widget, "master", None)
        return None

    def _smooth_scroll_widget(self, widget: Any, units: float) -> bool:
        """Animate wheel movement and report False when the parent should scroll."""
        try:
            view = widget.yview()
            if not view:
                return False
            first, last = float(view[0]), float(view[1])
            span = max(0.0, min(1.0, last - first))
            if span >= 0.999:
                return False
            if isinstance(widget, tk.Canvas):
                bounds = widget.bbox("all")
                extent = max(widget.winfo_height(), (bounds[3] - bounds[1]) if bounds else 0)
                delta = units * 24.0 / max(extent, 1)
            elif isinstance(widget, ttk.Treeview):
                total_rows = max(len(widget.get_children()), 1)
                delta = units / total_rows
            else:
                delta = units * span * 0.08

            animations = getattr(self, "_scroll_animations", None)
            if animations is None:
                animations = self._scroll_animations = {}
            previous = animations.get(widget)
            base = previous["target"] if previous else first
            target = max(0.0, min(1.0 - span, base + delta))
            if abs(target - first) < 1e-5:
                return False
            if previous and previous.get("after_id") is not None:
                try:
                    self.root.after_cancel(previous["after_id"])
                except tk.TclError:
                    pass
            animation = {"start": first, "target": target,
                         "started": time.monotonic(), "after_id": None}
            animations[widget] = animation

            def tick() -> None:
                if animations.get(widget) is not animation:
                    return
                progress = min(1.0, (time.monotonic() - animation["started"]) / 0.14)
                eased = 1.0 - (1.0 - progress) ** 3
                try:
                    widget.yview_moveto(animation["start"] +
                                        (animation["target"] - animation["start"]) * eased)
                except tk.TclError:
                    animations.pop(widget, None)
                    return
                if progress >= 1.0:
                    animations.pop(widget, None)
                else:
                    animation["after_id"] = self.root.after(10, tick)

            animation["after_id"] = self.root.after(10, tick)
            return True
        except (tk.TclError, AttributeError, TypeError, IndexError):
            try:
                widget.yview_scroll(round(units), "units")
                return True
            except (tk.TclError, AttributeError):
                return False

    def _load_theme_preference(self) -> bool:
        try:
            settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return bool(settings.get("dark_mode", False))
        except (OSError, json.JSONDecodeError, AttributeError):
            return False

    def toggle_theme(self) -> None:
        self.dark_mode = not self.dark_mode
        self._style()
        self.theme_button.configure(text="☀ Light mode" if self.dark_mode else "☾ Dark mode")
        try:
            self.settings_path.write_text(json.dumps({"dark_mode": self.dark_mode}, indent=2) + "\n",
                                          encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Could not save appearance", f"Your theme changed for this session, but the setting could not be saved:\n{exc}")

    def _report_callback_exception(self, exc_type: type[BaseException], exc_value: BaseException,
                                   exc_traceback: Any) -> None:
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        messagebox.showerror("KeySure error", f"The action could not be completed:\n\n{exc_value}\n\nDetails:\n{details}")

    def _cohort_signature(self):
        """Invalidate calibration if the underlying training set changes on disk."""
        digest = hashlib.sha256(PROTOCOL_ID.encode())
        for pid, record in sorted(self.records.items()):
            if not record.get("model"):
                continue
            digest.update(pid.encode())
            for path in load_profile_attempts(record["folder"])[0]:
                digest.update(path.parent.name.encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
        return digest.hexdigest()

    def _load_data(self) -> None:
        if self.vault_path.exists():
            try:
                self.vault = json.loads(self.vault_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raise ValueError("Cannot read the existing password record.")
        if self.index_path.exists():
            try:
                index = json.loads(self.index_path.read_text(encoding="utf-8"))
                for item in index.get("profiles", []):
                    profile_id = item["id"]
                    folder = self.profiles_dir / profile_id
                    attempts, counts = load_profile_attempts(folder)
                    if folder.resolve().parent != self.profiles_dir.resolve():
                        raise ValueError("Invalid profile directory")
                    model = self._build_person_model(attempts, item["name"]) if profile_is_trained(counts) else None
                    self.records[profile_id] = {"id": profile_id, "name": item["name"],
                                                "folder": folder, "attempt_files": attempts, "phrase_counts": counts,
                                                "model": model}
            except (OSError, json.JSONDecodeError, KeyError):
                raise ValueError("Corrupt profile index. Restore a backup before continuing.")
        metrics_path = self.data / "cv_metrics.json"
        if metrics_path.exists():
            try:
                self.cv_result = json.loads(metrics_path.read_text(encoding="utf-8"))
                if (self.cv_result.get("cohort") != self._cohort_signature() or
                        self.cv_result.get("algorithm") != ALGORITHM_ID or
                        self.cv_result.get("challenge_policy") != RANDOM_CHALLENGE_POLICY or
                        self.cv_result.get("session_threshold") is None or
                        not self.cv_result.get("policy_thresholds") or
                        self.cv_result.get("profile_ids") != sorted(
                            key for key, record in self.records.items() if record.get("model"))):
                    self.cv_result = None
            except (OSError, json.JSONDecodeError):
                self.cv_result = None

    def _build_person_model(self, files: list[Path], person_name: str) -> dict[str, Any] | None:
        """Rebuild a current-version model from timing-only enrollment attempts."""
        files = usable_attempt_files(files)
        quality = attempt_quality_counts(files)
        if any(quality.get(f"phrase_{index + 1:02d}", 0) < self.MIN_CLEAN_SAMPLES
               for index in range(len(PRACTICE_PHRASES))):
            return None
        model = build_profile(files)
        model["person_name"] = person_name
        model["source_attempts"] = len(files)
        model["training_protocol"] = PROTOCOL_ID
        model["quality_counts"] = quality
        return model

    def _build_ui(self) -> None:
        shell = ttk.Frame(self.root, padding=(24, 16))
        shell.pack(fill="both", expand=True)
        brand_row = ttk.Frame(shell)
        brand_row.pack(fill="x")
        ttk.Label(brand_row, text="KeySure", style="Brand.TLabel").pack(side="left")
        ttk.Label(brand_row, text="TYPING RHYTHM LAB", style="Muted.TLabel").pack(side="left", padx=(12, 0), pady=(11, 0))
        self.vault_badge = tk.StringVar(value="PASSWORD NOT SET")
        ttk.Label(brand_row, textvariable=self.vault_badge, style="Muted.TLabel").pack(side="right", pady=(11, 0))
        from lab import open_demo
        ttk.Button(brand_row, text="Explore synthetic demo", command=open_demo).pack(side="right", padx=12)
        self.theme_button = ttk.Button(brand_row, text="☀ Light mode" if self.dark_mode else "☾ Dark mode",
                                       style="Theme.TButton", command=self.toggle_theme)
        self.theme_button.pack(side="right", padx=(0, 12))
        ttk.Label(shell, text="Start in Access to set a demo password. Enroll two people, validate, then try a timing check.",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 14))

        self.notebook = ttk.Notebook(shell)
        self.notebook.pack(fill="both", expand=True)
        self.enroll_tab = ttk.Frame(self.notebook, style="TFrame")
        self.test_tab = ttk.Frame(self.notebook, style="TFrame")
        self.validation_tab = ttk.Frame(self.notebook, style="TFrame")
        self.experiment_tab = ttk.Frame(self.notebook, style="TFrame")
        self.notebook.add(self.enroll_tab, text="Enrollment")
        self.notebook.add(self.test_tab, text="Access & password")
        self.notebook.add(self.validation_tab, text="Calibration")
        self.notebook.add(self.experiment_tab, text="Session test")
        self._build_enrollment_tab()
        self._build_test_tab()
        self._build_validation_tab()
        self._build_experiment_tab()
        if not self.vault:
            self.notebook.select(self.test_tab)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        footer = ttk.Frame(shell, style="Card.TFrame", padding=(12, 8))
        footer.pack(fill="x", pady=(10, 0))
        ttk.Label(footer, text="LOCAL RESEARCH PROTOTYPE    /    Use aliases and a demo password. Timing samples are sensitive and stored locally.",
                  style="Card.TLabel").pack(anchor="w")

    def _make_scrollable_content(self, tab: ttk.Frame) -> tuple[ttk.Frame, tk.Canvas]:
        """Create a native Tkinter canvas and scrollbar for each tab."""
        viewport = ttk.Frame(tab)
        viewport.pack(fill="both", expand=True)
        colors = self._colors()
        canvas = tk.Canvas(viewport, background=colors["card"], highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = ttk.Frame(canvas, style="Card.TFrame")
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")

        def update_region(_event: Any = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def fit_width(event: Any) -> None:
            canvas.itemconfigure(window_id, width=event.width)

        content.bind("<Configure>", update_region, add="+")
        canvas.bind("<Configure>", fit_width, add="+")
        canvas.configure(yscrollincrement=24)
        self.scroll_canvases.append(canvas)
        self._scroll_contents[canvas] = content
        return content, canvas

    def _attach_tree_scrollbar(self, container: ttk.Frame, tree: ttk.Treeview) -> None:
        """Attach a native scrollbar and register its wheel-scroll target."""
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        self._tree_scrollbars[tree] = scrollbar

    def _build_enrollment_tab(self) -> None:
        # Keep the password status strip outside the scrollable canvas. This
        # prevents a large/partially scrolled content region from leaving an
        # awkward blank band above it.
        setup = ttk.Frame(self.enroll_tab, style="Card.TFrame", padding=(12, 8))
        setup.pack(fill="x", pady=(0, 8))
        self.enroll_password_status = tk.StringVar(value="Shared password is managed in Access & password.")
        ttk.Label(setup, textvariable=self.enroll_password_status, style="Card.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(setup, text="Open Access", command=lambda: self.notebook.select(self.test_tab)).pack(side="right")

        content, _canvas = self._make_scrollable_content(self.enroll_tab)
        body = ttk.Frame(content)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, style="Card.TFrame", padding=14)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.configure(width=360)
        left.pack_propagate(False)
        ttk.Label(left, text="Participant aliases", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(left, text="Use a different alias for each participant.", style="Card.TLabel").pack(anchor="w", pady=(4, 10))
        form = ttk.Frame(left, style="Card.TFrame")
        form.pack(fill="x", pady=(0, 10))
        self.name_entry = ttk.Entry(form)
        self.name_entry.pack(side="left", fill="x", expand=True)
        self.name_entry.bind("<Return>", self._add_profile_on_enter)
        ttk.Button(form, text="Add", style="Accent.TButton", command=self.add_profile).pack(side="left", padx=(7, 0))
        # Reserve space for profile actions before letting the list expand; otherwise
        # the expanding Treeview can consume the whole card on tall windows.
        profile_actions = ttk.Frame(left, style="Card.TFrame")
        profile_actions.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(profile_actions, text="Rename", command=self.rename_profile).pack(side="left", fill="x", expand=True)
        ttk.Button(profile_actions, text="Delete", command=self.delete_profile).pack(side="left", fill="x", expand=True, padx=(8, 0))
        profile_table = ttk.Frame(left, style="Card.TFrame")
        profile_table.pack(fill="both", expand=True)
        self.profile_tree = ttk.Treeview(profile_table, columns=("samples", "status"), show="tree headings", height=12, selectmode="browse")
        self.profile_tree.heading("#0", text="PERSON")
        self.profile_tree.heading("samples", text="SAMPLES")
        self.profile_tree.heading("status", text="PROFILE")
        self.profile_tree.column("#0", width=145)
        self.profile_tree.column("samples", width=75, anchor="center")
        self.profile_tree.column("status", width=90, anchor="center")
        self._attach_tree_scrollbar(profile_table, self.profile_tree)
        self.profile_tree.bind("<<TreeviewSelect>>", self._select_profile)

        right = ttk.Frame(body, style="Card.TFrame", padding=18)
        right.pack(side="left", fill="both", expand=True)
        ttk.Label(right, text="Capture typing samples", style="CardTitle.TLabel").pack(anchor="w")
        self.selected_name = tk.StringVar(value="Select or add a person")
        ttk.Label(right, textvariable=self.selected_name, style="Metric.TLabel").pack(anchor="w", pady=(4, 2))
        enrollment_help = ttk.Label(right, text="Type each lowercase practice phrase five times (15 new samples total). Prompts have no capital letters or final punctuation. Older samples remain preserved but are not reused because their keystroke timing was captured with different prompts.",
                                    style="Card.TLabel", wraplength=1100)
        enrollment_help.pack(fill="x", anchor="w", pady=(4, 12))
        self._wrap_to_available_width(enrollment_help)
        self.enroll_phrase_index = tk.IntVar(value=0)
        phrase_row = ttk.Frame(right, style="Card.TFrame")
        phrase_row.pack(fill="x", pady=(0, 7))
        ttk.Label(phrase_row, text="Practice phrase", style="Card.TLabel").pack(side="left")
        self.enroll_phrase_combo = ttk.Combobox(phrase_row, state="readonly", width=8,
            values=[f"{i + 1} / {len(PRACTICE_PHRASES)}" for i in range(len(PRACTICE_PHRASES))])
        self.enroll_phrase_combo.current(0)
        self.enroll_phrase_combo.pack(side="left", padx=8)
        self.enroll_phrase_combo.bind("<<ComboboxSelected>>", self._enroll_phrase_changed)
        self.enroll_phrase_text = tk.StringVar(value=PRACTICE_PHRASES[0])
        ttk.Label(right, textvariable=self.enroll_phrase_text, style="CardTitle.TLabel", wraplength=610).pack(anchor="w", pady=(0, 8))
        self.progress = ttk.Progressbar(right, maximum=len(PRACTICE_PHRASES) * PHRASE_REPEATS, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 5))
        self.progress_text = tk.StringVar(value="0 of 5 enrollment samples")
        ttk.Label(right, textvariable=self.progress_text, style="Card.TLabel").pack(anchor="w", pady=(0, 12))
        self.enroll_entry = ttk.Entry(right, font=("Segoe UI", 13))
        self.enroll_entry.pack(fill="x", pady=(0, 10))
        self.enroll_entry.bind("<KeyPress>", lambda event: self._key_press(event, "enroll"))
        self.enroll_entry.bind("<KeyRelease>", lambda event: self._key_release(event, "enroll"))
        for sequence in ("<<Paste>>", "<<PasteSelection>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            self.enroll_entry.bind(sequence, lambda event, mode="enroll": self._flag_capture_edit(event, mode), add="+")
        self.enroll_entry.bind("<FocusIn>", self._enroll_focus)
        self.enroll_entry.bind("<Return>", self._save_enrollment_on_enter)
        action = ttk.Frame(right, style="Card.TFrame")
        action.pack(fill="x")
        # Explicit keyboard-accessible start, alongside automatic focus capture.
        self.start_enroll_button = ttk.Button(action, text="Start capture", command=self.start_enrollment_capture)
        self.start_enroll_button.pack(side="left", padx=(0, 8))
        self.stop_enroll_button = ttk.Button(action, text="Save sample", style="Accent.TButton", command=self.stop_enrollment_capture, state="disabled")
        self.stop_enroll_button.pack(side="left")
        ttk.Separator(right).pack(fill="x", pady=15)
        self.profile_detail = tk.StringVar(value="No profile selected.")
        profile_detail_label = ttk.Label(right, textvariable=self.profile_detail, style="Card.TLabel", justify="left", wraplength=1100)
        profile_detail_label.pack(fill="x", anchor="w")
        self._wrap_to_available_width(profile_detail_label)
        self.enroll_status = tk.StringVar(value="Set a shared password, then add an alias to begin.")
        enroll_status_label = ttk.Label(right, textvariable=self.enroll_status, style="Card.TLabel", wraplength=1100)
        enroll_status_label.pack(fill="x", anchor="w", pady=(12, 0))
        self._wrap_to_available_width(enroll_status_label)

    def _build_test_tab(self) -> None:
        content, canvas = self._make_scrollable_content(self.test_tab)
        self.access_canvas = canvas
        card = ttk.Frame(content, style="Card.TFrame", padding=22)
        card.pack(fill="x", expand=True)
        ttk.Label(card, text="Password and typist check", style="CardTitle.TLabel").pack(anchor="w")
        access_help = ttk.Label(card, text="After the shared password is accepted, one of the three practice sentences is selected at random. Identity verification uses only dwell and flight timings, not the typed text.",
                                style="Card.TLabel", wraplength=1100)
        access_help.pack(fill="x", anchor="w", pady=(5, 18))
        self._wrap_to_available_width(access_help)

        password_card = ttk.Frame(card, style="Card.TFrame")
        password_card.pack(fill="x", pady=(0, 14))
        password_heading = ttk.Frame(password_card, style="Card.TFrame")
        password_heading.pack(fill="x")
        self.password_help = tk.StringVar(value="No shared password set. Create one to enable access testing and enrollment.")
        ttk.Label(password_heading, textvariable=self.password_help, style="CardTitle.TLabel").pack(side="left", fill="x", expand=True)
        choices = ttk.Frame(password_card, style="Card.TFrame")
        choices.pack(fill="x", pady=(7, 6))
        self.create_password_button = ttk.Button(choices, text="Set shared password", style="Accent.TButton",
                                                 command=lambda: self.open_password_flow("set"))
        self.create_password_button.pack(side="left")
        self.change_password_button = ttk.Button(choices, text="Change existing password",
                                                 command=lambda: self.open_password_flow("change"))
        self.change_password_button.pack(side="left", padx=(7, 0))
        self.password_form = ttk.Frame(password_card, style="Card.TFrame")
        self.current_password_label = ttk.Label(self.password_form, text="Current password", style="Card.TLabel")
        self.current_password = ttk.Entry(self.password_form, show="●", width=20)
        self.new_password_label = ttk.Label(self.password_form, text="New password", style="Card.TLabel")
        self.setup_password = ttk.Entry(self.password_form, show="●", width=20)
        self.confirm_password_label = ttk.Label(self.password_form, text="Confirm password", style="Card.TLabel")
        self.setup_confirm = ttk.Entry(self.password_form, show="●", width=20)
        for entry in (self.current_password, self.setup_password, self.setup_confirm):
            entry.bind("<Return>", self._set_password_on_enter)
        for column, (label, entry) in enumerate(((self.current_password_label, self.current_password),
                                                 (self.new_password_label, self.setup_password),
                                                 (self.confirm_password_label, self.setup_confirm))):
            label.grid(row=0, column=column, sticky="w", padx=(0 if column == 0 else 10, 0))
            entry.grid(row=1, column=column, sticky="ew", padx=(0 if column == 0 else 10, 0), pady=(4, 0))
            self.password_form.columnconfigure(column, weight=1)
        self.password_form_action = ttk.Frame(self.password_form, style="Card.TFrame")
        self.password_form_action.grid(row=2, column=0, columnspan=3, sticky="w", pady=(7, 0))
        self.password_save_button = ttk.Button(self.password_form_action, text="Save Password",
                                               style="Accent.TButton", command=self.set_shared_password)
        self.password_save_button.pack(side="left")
        self.password_cancel_button = ttk.Button(self.password_form_action, text="Cancel",
                                                 command=self.close_password_flow)
        self.password_cancel_button.pack(side="left", padx=(7, 0))
        self.password_form.pack_forget()
        self.password_form_action.grid_remove()

        ttk.Label(card, text="Enter the shared password", style="Card.TLabel", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.test_entry = ttk.Entry(card, show="●", font=("Segoe UI", 15), width=42)
        self.test_entry.pack(anchor="w", fill="x", pady=(7, 12))
        self.test_entry.bind("<Return>", self._verify_password_on_enter)
        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.pack(anchor="w")
        self.start_test_button = ttk.Button(buttons, text="Verify password", style="Accent.TButton", command=self.verify_login_password)
        self.start_test_button.pack(side="left")
        self.identify_button = ttk.Button(buttons, text="Check typist", command=self.identify_typist, state="disabled")
        self.identify_button.pack(side="left", padx=(8, 0))
        self.challenge_phrase = tk.StringVar(value="Verify the shared password to begin a random-sentence timing check.")
        ttk.Label(card, textvariable=self.challenge_phrase, style="CardTitle.TLabel", wraplength=900).pack(anchor="w", pady=(18, 7))
        self.challenge_entry = ttk.Entry(card, font=("Segoe UI", 14), state="disabled")
        self.challenge_entry.pack(fill="x", pady=(0, 10))
        self.challenge_entry.bind("<KeyPress>", lambda event: self._key_press(event, "test"))
        self.challenge_entry.bind("<KeyRelease>", lambda event: self._key_release(event, "test"))
        for sequence in ("<<Paste>>", "<<PasteSelection>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            self.challenge_entry.bind(sequence, lambda event, mode="test": self._flag_capture_edit(event, mode), add="+")
        self.challenge_entry.bind("<Return>", self._identify_on_enter)
        ttk.Label(card, text="RESULT", style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(25, 5))
        self.login_result = tk.StringVar(value="No test run yet")
        login_result_label = ttk.Label(card, textvariable=self.login_result, style="Metric.TLabel", wraplength=1100)
        login_result_label.pack(fill="x", anchor="w")
        self._wrap_to_available_width(login_result_label)
        self.login_detail = tk.StringVar(value="After entering a correct password, the closest enrolled typing profile is shown.")
        login_detail_label = ttk.Label(card, textvariable=self.login_detail, style="Card.TLabel", wraplength=1100)
        login_detail_label.pack(fill="x", anchor="w", pady=(7, 15))
        self._wrap_to_available_width(login_detail_label)
        ttk.Label(card, text="PROFILE SCORES", style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(5, 7))
        score_table = ttk.Frame(card, style="Card.TFrame")
        score_table.pack(fill="x", pady=(0, 4))
        self.score_tree = ttk.Treeview(score_table, columns=("person", "score", "samples"), show="headings", height=8)
        self.score_tree.heading("person", text="PROFILE NAME")
        self.score_tree.heading("score", text="TYPING RHYTHM MATCH SCORE")
        self.score_tree.heading("samples", text="ENROLLMENT SAMPLES")
        self.score_tree.column("person", width=300)
        self.score_tree.column("score", width=250, anchor="center")
        self.score_tree.column("samples", width=200, anchor="center")
        self._attach_tree_scrollbar(score_table, self.score_tree)

        ttk.Label(card, text="RECENT ACCESS EVENTS", style="Card.TLabel",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(18, 7))
        ttk.Label(card, text="Latest password and identity decisions on this device. Passwords and typed text are never stored.",
                  style="Card.TLabel", wraplength=900).pack(anchor="w", pady=(0, 6))
        log_frame = ttk.Frame(card, style="Card.TFrame")
        log_frame.pack(fill="both", expand=True)
        self.access_log_tree = ttk.Treeview(log_frame,
            columns=("time", "user", "decision", "reason"), show="headings", height=6)
        for column, title, width in (("time", "TIME", 175), ("user", "USER", 180),
                                     ("decision", "ACCESS", 120), ("reason", "DETAIL", 450)):
            self.access_log_tree.heading(column, text=title)
            self.access_log_tree.column(column, width=width, anchor="w")
        self._attach_tree_scrollbar(log_frame, self.access_log_tree)

    def _build_validation_tab(self) -> None:
        content, canvas = self._make_scrollable_content(self.validation_tab)
        self.validation_canvas = canvas
        card = ttk.Frame(content, style="Card.TFrame", padding=20)
        card.pack(fill="x", expand=True)
        ttk.Label(card, text="Random-sentence timing validation", style="CardTitle.TLabel").pack(anchor="w")
        description = ttk.Label(card, text="Validation holds out samples from all three possible random login sentences. Each profile is built from its other timing samples, pooled across all three training phrases. The typed text is not used in the identity score.",
                                style="Card.TLabel", wraplength=1000)
        description.pack(fill="x", anchor="w", pady=(5, 12))
        self._wrap_to_available_width(description)
        self.validate_button = ttk.Button(card, text="Run validation", style="Accent.TButton", command=self.validate_profiles)
        self.validate_button.pack(anchor="w", pady=(0, 12))
        self.validation_summary = tk.StringVar(value="Collect 15 samples per person.")
        summary_label = ttk.Label(card, textvariable=self.validation_summary, style="Metric.TLabel", wraplength=1000)
        summary_label.pack(fill="x", anchor="w", pady=(0, 12))
        self._wrap_to_available_width(summary_label)
        confusion_table = ttk.Frame(card, style="Card.TFrame")
        confusion_table.pack(fill="x", pady=(0, 12))
        self.confusion_tree = ttk.Treeview(confusion_table, show="tree headings", height=5)
        self.confusion_tree.heading("#0", text="CONFUSION MATRIX — actual person → predicted person")
        self.confusion_tree.column("#0", width=1000)
        self._attach_tree_scrollbar(confusion_table, self.confusion_tree)
        ttk.Label(card, text="ROC curve · X-axis: false acceptance rate (FAR)  ·  Y-axis: true acceptance rate (TAR)",
                  style="CardTitle.TLabel").pack(anchor="w", pady=(4, 2))
        self.roc_label = ttk.Label(card, text="The ROC curve will appear here after validation.", style="Card.TLabel", anchor="center")
        self.roc_label.pack(fill="both", expand=True)
        self.roc_interpretation = tk.StringVar(value="Run validation to get an interpretation of this graph and its results.")
        interpretation_label = ttk.Label(card, textvariable=self.roc_interpretation,
                                          style="Card.TLabel", wraplength=1000, justify="left")
        interpretation_label.pack(fill="x", anchor="w", pady=(6, 2))
        self._wrap_to_available_width(interpretation_label)
        graph_legend = ttk.Label(card,
                  text="Blue curve: model performance across decision thresholds; closer to the upper-left is better.  Grey diagonal: random-guess baseline.  Red dot: equal-error point, where FAR and FRR are closest. Lower EER means fewer false accepts and false rejects.",
                  style="Muted.TLabel", wraplength=1000, justify="left")
        graph_legend.pack(fill="x", anchor="w", pady=(6, 2))
        self._wrap_to_available_width(graph_legend)

    def _build_experiment_tab(self) -> None:
        content, _canvas = self._make_scrollable_content(self.experiment_tab)
        card = ttk.Frame(content, style="Card.TFrame", padding=20)
        card.pack(fill="x", expand=True)
        ttk.Label(card, text="Fresh-session holdout · feature ablation", style="CardTitle.TLabel").pack(anchor="w")
        experiment_help = ttk.Label(card, text="Train each person's profile first. In a later session, type each of the three practice phrases twice (6 samples per person). The app advances to the next phrase when two samples are saved. FAR and FRR use the frozen training cutoff. EER is a separate estimate from the holdout curve.", style="Card.TLabel", wraplength=1100)
        experiment_help.pack(fill="x", anchor="w", pady=(5, 12))
        self._wrap_to_available_width(experiment_help)
        controls = ttk.Frame(card, style="Card.TFrame")
        controls.pack(fill="x", pady=(0, 12))
        ttk.Label(controls, text="Selected profile", style="Card.TLabel").pack(side="left")
        self.holdout_person = tk.StringVar()
        self.holdout_combo = ttk.Combobox(controls, textvariable=self.holdout_person, state="readonly", width=28)
        self.holdout_combo.pack(side="left", padx=(8, 14))
        self.holdout_combo.bind("<<ComboboxSelected>>", self._holdout_person_changed)
        self.holdout_phrase_combo = ttk.Combobox(controls, state="readonly", width=9,
            values=[f"Phrase {i + 1}" for i in range(len(PRACTICE_PHRASES))])
        self.holdout_phrase_combo.current(0)
        self.holdout_phrase_combo.pack(side="left")
        self.holdout_phrase_text = tk.StringVar(value=PRACTICE_PHRASES[0])
        ttk.Label(card, textvariable=self.holdout_phrase_text, style="CardTitle.TLabel", wraplength=1000).pack(anchor="w", pady=(0, 8))
        self.holdout_phrase_combo.bind("<<ComboboxSelected>>", self._holdout_phrase_changed)
        self.holdout_entry = ttk.Entry(card, font=("Segoe UI", 13))
        self.holdout_entry.pack(fill="x", pady=(0, 10))
        self.holdout_entry.bind("<KeyPress>", lambda event: self._key_press(event, "holdout"))
        self.holdout_entry.bind("<KeyRelease>", lambda event: self._key_release(event, "holdout"))
        for sequence in ("<<Paste>>", "<<PasteSelection>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            self.holdout_entry.bind(sequence, lambda event, mode="holdout": self._flag_capture_edit(event, mode), add="+")
        self.holdout_entry.bind("<FocusIn>", self._holdout_focus)
        self.holdout_entry.bind("<Return>", self._save_holdout_on_enter)
        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(anchor="w")
        self.holdout_start_button = ttk.Button(actions, text="Start capture", command=self.start_holdout_capture)
        self.holdout_start_button.pack(side="left")
        self.holdout_save_button = ttk.Button(actions, text="Save sample", style="Accent.TButton", command=self.save_holdout_capture, state="disabled")
        self.holdout_save_button.pack(side="left", padx=(8, 0))
        self.experiment_run_button = ttk.Button(actions, text="Run feature comparison", command=self.run_fresh_experiment)
        self.experiment_run_button.pack(side="left", padx=(8, 0))
        self.experiment_status = tk.StringVar(value="Select a trained person. Save each phrase twice; progress will show how many samples remain.")
        experiment_status_label = ttk.Label(card, textvariable=self.experiment_status, style="Card.TLabel", wraplength=1100)
        experiment_status_label.pack(fill="x", anchor="w", pady=(12, 10))
        self._wrap_to_available_width(experiment_status_label)
        self.experiment_tree = ttk.Treeview(card, columns=("feature", "accuracy", "eer", "far", "frr", "n"), show="headings", height=4)
        for column, heading, width in (("feature", "FEATURE SET", 180), ("accuracy", "TOP-1 ACCURACY", 150), ("eer", "EER", 100), ("far", "RIVAL FAR", 110), ("frr", "FRR", 100), ("n", "HOLDOUTS", 100)):
            self.experiment_tree.heading(column, text=heading)
            self.experiment_tree.column(column, width=width, anchor="center")
        self.experiment_tree.pack(fill="x", pady=(0, 8))
        self.experiment_chart_label = ttk.Label(card, text="Dwell, flight, and combined ROC curves will appear after the experiment.", style="Card.TLabel", anchor="center")
        self.experiment_chart_label.pack(fill="both", expand=True)

    def _save_index(self) -> None:
        items = [{"id": key, "name": value["name"]} for key, value in self.records.items()]
        self.index_path.write_text(json.dumps({"profiles": items}, indent=2), encoding="utf-8")

    def _write_access_event(self, user: str, decision: str, reason: str) -> None:
        """Append a privacy-conscious access event; never persist passwords or typed text."""
        event = {"timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                 "user": user, "decision": decision, "reason": reason}
        self.data.mkdir(parents=True, exist_ok=True)
        with self.access_log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        self._refresh_access_log()

    def _refresh_access_log(self) -> None:
        if not hasattr(self, "access_log_tree"):
            return
        for item in self.access_log_tree.get_children():
            self.access_log_tree.delete(item)
        if not self.access_log_path.exists():
            return
        try:
            lines = self.access_log_path.read_text(encoding="utf-8").splitlines()
            events = [json.loads(line) for line in lines[-100:] if line.strip()]
        except (OSError, json.JSONDecodeError):
            return
        for index, event in enumerate(reversed(events)):
            timestamp = event.get("timestamp", "")
            try:
                timestamp = datetime.fromisoformat(timestamp).astimezone().strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
            self.access_log_tree.insert("", "end", iid=f"event_{index}", values=(
                timestamp, event.get("user", "Unknown"), event.get("decision", "DENIED"), event.get("reason", "")))

    def _set_password_on_enter(self, _event: Any = None) -> str:
        self.set_shared_password()
        return "break"

    def _add_profile_on_enter(self, _event: Any = None) -> str:
        self.add_profile()
        return "break"

    def _verify_password_on_enter(self, _event: Any = None) -> str:
        self.verify_login_password()
        return "break"

    def _global_enter_action(self, event: Any) -> str | None:
        """Let Enter run the primary action on whichever tab is open."""
        focus = self.root.focus_get()
        # Entry widgets have dedicated bindings; preserve their typing/capture behavior.
        if event.widget in (self.current_password, self.setup_password, self.setup_confirm, self.name_entry,
                            self.test_entry, self.enroll_entry, self.challenge_entry,
                            self.holdout_entry):
            return None
        tab = self.notebook.index("current")
        if tab == 0:
            if focus in (self.setup_password, self.setup_confirm):
                self.set_shared_password()
            elif focus == self.name_entry:
                self.add_profile()
            elif focus == self.enroll_entry and self.recording and self.capture_mode == "enroll":
                self.stop_enrollment_capture()
        elif tab == 1:
            if focus == self.test_entry:
                self.verify_login_password()
            elif focus == self.challenge_entry:
                self.identify_typist()
        elif tab == 2:
            if focus in (self.validate_button, self.validation_tab):
                self.validate_profiles()
            return "break"
        elif tab == 3:
            if focus == self.holdout_entry and self.recording and self.capture_mode == "holdout":
                self.save_holdout_capture()
            elif focus in (self.experiment_run_button, self.experiment_tab):
                self.run_fresh_experiment()
            return "break"
        return "break"

    def _selected(self) -> dict[str, Any] | None:
        selected = self.profile_tree.selection()
        return self.records.get(selected[0]) if selected else None

    def _refresh_all(self) -> None:
        previous_selection = self.profile_tree.selection() if hasattr(self, "profile_tree") else ()
        keep_selected = previous_selection[0] if previous_selection else None
        if self.vault:
            self.vault_badge.set("SHARED PASSWORD SET")
            self.enroll_password_status.set("Password set. Collect 15 samples per participant, then open Calibration.")
            self.password_help.set("PASSWORD ALREADY SET · Enter the shared password below to test access.")
            self.create_password_button.pack_forget()
            self.change_password_button.pack(side="left", padx=(7, 0))
        else:
            self.vault_badge.set("SETUP NEEDED")
            self.enroll_password_status.set("Set a shared demo password before adding profiles.")
            self.password_help.set("NO SHARED PASSWORD SET · Create one below to enable access testing.")
            self.create_password_button.pack(side="left")
            self.change_password_button.pack_forget()
        for item in self.profile_tree.get_children():
            self.profile_tree.delete(item)
        for key, record in self.records.items():
            record["attempt_files"], record["phrase_counts"] = load_profile_attempts(record["folder"])
            n, required = profile_progress(record["phrase_counts"])
            ready = profile_is_trained(record["phrase_counts"]) and bool(record.get("model"))
            self.profile_tree.insert("", "end", iid=key, text=record["name"],
                                     values=(f"{n}/{required}", "Ready" if ready else "Collecting"))
        if hasattr(self, "holdout_combo"):
            self.holdout_combo.configure(values=[record["name"] for record in self.records.values() if record.get("model")])
            if self.holdout_person.get() not in self.holdout_combo.cget("values"):
                trained = next((r["name"] for r in self.records.values() if r.get("model")), "")
                self.holdout_person.set(trained)
        if self.records:
            selected = keep_selected if keep_selected in self.records else next(iter(self.records))
            self.profile_tree.selection_set(selected)
            self._select_profile()
        else:
            self.selected_name.set("Select or add a person")
            self.profile_detail.set("Add a named profile to begin enrollment.")
            self.progress.configure(value=0)
            self.progress_text.set(f"0/{len(PRACTICE_PHRASES) * PHRASE_REPEATS} total")
        enabled = "normal" if self.vault else "disabled"
        self.name_entry.configure(state=enabled)
        self.start_enroll_button.configure(state="normal" if self.vault and self.records else "disabled")
        self.start_test_button.configure(state="normal" if self.vault and any(r.get("model") for r in self.records.values()) else "disabled")
        self._update_holdout_progress()
        if self.cv_result:
            current_ids = sorted(key for key, record in self.records.items() if record.get("model"))
            if self.cv_result.get("profile_ids") != current_ids:
                self._invalidate_validation()
        ready_profiles = sum(bool(r.get("model")) for r in self.records.values())
        if not self.cv_result:
            self.validation_summary.set(
                f"{ready_profiles} ready profiles. " +
                ("Run validation to set the access threshold." if ready_profiles >= 2 else
                 "Enroll at least two people with five samples per prompt (15 per person)."))
        if self.cv_result:
            far = self.cv_result.get("target_far_actual", self.cv_result.get("target_far", 0.05))
            frr = self.cv_result.get("target_frr_actual", 0.0)
            self.login_detail.set(
                f"Random-sentence timing threshold {self.cv_result['session_threshold']:.3f} · "
                f"measured FAR {far:.1%}, FRR {frr:.1%}."
            )

    def open_password_flow(self, mode: str) -> None:
        if mode not in {"set", "change"}:
            raise ValueError("Unknown password flow")
        if mode == "set" and self.vault:
            return
        if mode == "change" and not self.vault:
            return
        self.password_change_mode = mode == "change"
        self.password_form.pack(fill="x", pady=(7, 0))
        self.password_form_action.grid()
        if mode == "set":
            self.current_password_label.grid_remove()
            self.current_password.grid_remove()
            self.password_help.set("Create a shared password with at least 8 characters and confirm it.")
            self.password_save_button.configure(text="Set Password")
            self.setup_password.focus_set()
        elif mode == "change":
            self.current_password_label.grid()
            self.current_password.grid()
            self.password_help.set("Change existing password · current password is required. Press Enter to save.")
            self.password_save_button.configure(text="Save New Password")
            self.current_password.focus_set()
        for entry in (self.current_password, self.setup_password, self.setup_confirm):
            entry.delete(0, "end")

    def close_password_flow(self) -> None:
        self.password_form.pack_forget()
        self.password_change_mode = False
        for entry in (self.current_password, self.setup_password, self.setup_confirm):
            entry.delete(0, "end")
        self.password_help.set("PASSWORD ALREADY SET · Enter the shared password below to test access." if self.vault
                               else "NO SHARED PASSWORD SET · Create one below to enable access testing.")

    def set_shared_password(self) -> None:
        first = self.setup_password.get()
        confirm = self.setup_confirm.get()
        if len(first) < 8:
            messagebox.showwarning("Password too short", "Use at least eight characters.")
            self.setup_password.focus_set()
            return
        if first != confirm:
            messagebox.showwarning("Passwords do not match", "Type the same password in both boxes.")
            self.setup_confirm.focus_set()
            return
        changed = self.vault is not None
        if self.password_change_mode:
            try:
                self.vault = replace_password_record(self.current_password.get(), first, self.vault)
            except ValueError:
                messagebox.showwarning("Current password incorrect", "Enter the existing shared password to change it.")
                self.current_password.focus_set()
                return
        else:
            if self.vault:
                messagebox.showinfo("Password already set", "Choose Change existing password first.")
                return
            self.vault = make_password_record(first)

        self.vault_path.write_text(json.dumps(self.vault, indent=2), encoding="utf-8")
        if changed:
            decision = "PASSWORD CHANGED"
            reason = "Shared access password changed"
        else:
            decision = "SETUP"
            reason = "Shared access password configured"
        self._write_access_event("System", decision, reason)
        self.login_password_verified = False
        if self.recording:
            self.cancel_current_capture()
        self.close_password_flow()
        self._refresh_all()
        if not changed:
            self.notebook.select(self.enroll_tab)
        title = "Password updated" if changed else "Password configured"
        detail = "Only a salted password hash is saved. Use a unique demo password."
        messagebox.showinfo(title, detail)
    @staticmethod
    def _normalized_profile_name(name: str) -> str:
        """Normalize spaces and case when comparing visible profile names."""
        return " ".join(name.split()).casefold()

    def _duplicate_profile(self, name: str, exclude_id: str | None = None) -> dict[str, Any] | None:
        normalized = self._normalized_profile_name(name)
        return next((item for item in self.records.values()
                     if item["id"] != exclude_id and
                     self._normalized_profile_name(item["name"]) == normalized), None)

    def _show_duplicate_profile(self, record: dict[str, Any]) -> None:
        """Select and reveal the existing profile that blocked a duplicate name."""
        if not self.profile_tree.exists(record["id"]):
            self._refresh_all()
        self.profile_tree.selection_set(record["id"])
        self.profile_tree.focus(record["id"])
        self.profile_tree.see(record["id"])
        self._select_profile()
        messagebox.showwarning(
            "Name already used",
            f"A profile named {record['name']!r} already exists and is selected in the list. "
            "Choose a different name, or use this existing profile.",
            parent=self.root,
        )

    def add_profile(self) -> None:
        if not self.vault:
            messagebox.showinfo("Set password first", "Create the shared password before adding users.")
            return
        name = self.name_entry.get().strip()
        if not name:
            messagebox.showwarning("Name required", "Enter the person's name for this profile.")
            return
        duplicate = self._duplicate_profile(name)
        if duplicate:
            self._show_duplicate_profile(duplicate)
            return
        profile_id = uuid.uuid4().hex[:12]
        folder = self.profiles_dir / profile_id
        for phrase_index in range(len(PRACTICE_PHRASES)):
            phrase_directory(folder, phrase_index).mkdir(parents=True, exist_ok=True)
        self.records[profile_id] = {"id": profile_id, "name": name, "folder": folder,
                                    "attempt_files": [], "phrase_counts": {i: 0 for i in range(len(PRACTICE_PHRASES))}, "model": None}
        self._invalidate_validation()
        self._save_index()
        self.name_entry.delete(0, "end")
        self._refresh_all()
        self.profile_tree.selection_set(profile_id)
        self._select_profile()

    def rename_profile(self) -> None:
        record = self._selected()
        if record is None:
            messagebox.showinfo("Select a profile", "Choose a profile to rename.")
            return
        new_name = simpledialog.askstring("Rename profile", "Enter the new profile name:",
                                          initialvalue=record["name"], parent=self.root)
        if new_name is None:
            return
        new_name = new_name.strip()
        if not new_name:
            messagebox.showwarning("Name required", "A profile name cannot be empty.")
            return
        duplicate = self._duplicate_profile(new_name, exclude_id=record["id"])
        if duplicate:
            self._show_duplicate_profile(duplicate)
            return
        record["name"] = new_name
        self._invalidate_validation()
        self._save_index()
        self._refresh_all()

    def delete_profile(self) -> None:
        record = self._selected()
        if record is None:
            messagebox.showinfo("Select a profile", "Choose a profile to delete.")
            return
        if not messagebox.askyesno(
                "Delete profile",
                f"Delete {record['name']} and permanently remove its enrolled typing samples, model, and fresh-session samples?",
                parent=self.root):
            return
        folder = Path(record["folder"]).resolve()
        profiles_root = self.profiles_dir.resolve()
        if folder.parent != profiles_root:
            messagebox.showerror("Could not delete profile", "The profile data folder is outside the profiles directory.")
            return
        try:
            if folder.exists():
                shutil.rmtree(folder)
        except OSError as exc:
            messagebox.showerror("Could not delete profile", str(exc))
            return
        del self.records[record["id"]]
        if self.capture_profile_id == record["id"]:
            self.cancel_current_capture()
        self.login_password_verified = False
        self.challenge_phrase_index = None
        self.challenge_phrase_order = []
        self.completed_challenge_indices = []
        self.challenge_score_rows = []
        if hasattr(self, "challenge_entry"):
            self.challenge_entry.delete(0, "end")
        if hasattr(self, "login_result"):
            self.login_result.set("Profile list changed · verify the password again")
        if hasattr(self, "score_tree"):
            for item in self.score_tree.get_children():
                self.score_tree.delete(item)
        self._invalidate_validation()
        self._save_index()
        self._refresh_all()

    def _select_profile(self, _event: Any = None) -> None:
        record = self._selected()
        if not record:
            return
        attempts, counts = load_profile_attempts(record["folder"])
        record["attempt_files"], record["phrase_counts"] = attempts, counts
        self.selected_name.set(record["name"])
        n, required = profile_progress(counts)
        phrase_n = min(counts.get(self.enroll_phrase_index.get(), 0), PHRASE_REPEATS)
        self.progress.configure(value=n)
        self.progress_text.set(f"{n}/{required} total · phrase {self.enroll_phrase_index.get() + 1}: {phrase_n}/{PHRASE_REPEATS}")
        if record.get("model"):
            features = record["model"]["features"]
            self.profile_detail.set(
                f"Profile ready · built from {record['model'].get('source_attempts', n)} attempts\n"
                f"Dwell: μ {features['dwell_time']['mean'] * 1000:.1f} ms   σ {features['dwell_time']['std'] * 1000:.1f} ms\n"
                f"Flight: μ {features['flight_time']['mean'] * 1000:.1f} ms   σ {features['flight_time']['std'] * 1000:.1f} ms"
            )
        else:
            self.profile_detail.set("Profile model will be created automatically when enough valid prompt samples are captured.")
        self.start_enroll_button.configure(state="normal" if self.vault else "disabled")

    def _enroll_phrase_changed(self, _event: Any = None) -> None:
        index = self.enroll_phrase_combo.current()
        if index < 0:
            return
        restart_capture = self.recording and self.capture_mode == "enroll"
        if restart_capture:
            self.cancel_current_capture()
        self.enroll_phrase_index.set(index)
        self.enroll_phrase_text.set(PRACTICE_PHRASES[index])
        self._select_profile()
        if restart_capture:
            self.start_enrollment_capture()
            self.enroll_status.set("Phrase changed. The unfinished sample was discarded and capture restarted for this phrase.")

    def _holdout_phrase_changed(self, _event: Any = None) -> None:
        index = self.holdout_phrase_combo.current()
        if not 0 <= index < len(PRACTICE_PHRASES):
            return
        restart_capture = self.recording and self.capture_mode == "holdout"
        if restart_capture:
            self.cancel_current_capture()
        self.holdout_phrase_text.set(PRACTICE_PHRASES[index])
        self._update_holdout_progress()
        if restart_capture:
            self.start_holdout_capture()
            self.experiment_status.set("Phrase changed. The unfinished holdout was discarded and capture restarted for this phrase.")

    def _holdout_person_changed(self, _event: Any = None) -> None:
        self._update_holdout_progress()

    def _holdout_counts(self, record: dict[str, Any]) -> dict[int, int]:
        base = record["folder"] / "fresh_session_holdout"
        return {index: len(usable_attempt_files(list((base / f"phrase_{index + 1:02d}").glob("attempt_*.json"))))
                for index in range(len(PRACTICE_PHRASES))}

    def _update_holdout_progress(self) -> None:
        if not hasattr(self, "experiment_status"):
            return
        name = self.holdout_person.get()
        trained = [item for item in self.records.values() if item.get("model")]
        record = next((item for item in trained if item["name"] == name), None)
        if record is None:
            return
        counts = self._holdout_counts(record)
        completed = sum(min(count, self.HOLDOUT_REPEATS) for count in counts.values())
        profile_required = len(PRACTICE_PHRASES) * self.HOLDOUT_REPEATS
        overall_completed = sum(
            min(count, self.HOLDOUT_REPEATS)
            for item in trained for count in self._holdout_counts(item).values()
        )
        overall_required = len(trained) * profile_required
        next_profile = next((item for item in trained if item is not record and
                             sum(min(count, self.HOLDOUT_REPEATS)
                                 for count in self._holdout_counts(item).values()) < profile_required), None)
        if completed >= profile_required:
            if overall_completed >= overall_required:
                self.experiment_status.set(
                    f"Holdout collection complete for all trained profiles: {overall_completed}/{overall_required} samples. Run feature comparison now."
                )
            elif next_profile:
                self.experiment_status.set(
                    f"{name}: {completed}/{profile_required} complete. {next_profile['name']} still needs holdout samples. "
                    f"Overall progress: {overall_completed}/{overall_required}."
                )
            return
        index = self.holdout_phrase_combo.current()
        index = index if index >= 0 else 0
        saved = min(counts[index], self.HOLDOUT_REPEATS)
        remaining = self.HOLDOUT_REPEATS - saved
        unit = "time" if remaining == 1 else "times"
        self.experiment_status.set(
            f"{name}: Phrase {index + 1} has {saved}/{self.HOLDOUT_REPEATS} saved; "
            f"type it {remaining} more {unit}. This profile: {completed}/{profile_required}; "
            f"all trained profiles: {overall_completed}/{overall_required} samples."
        )

    def _enroll_focus(self, _event: Any = None) -> None:
        if not self.recording:
            self.start_enrollment_capture()

    def _save_enrollment_on_enter(self, _event: Any = None) -> str:
        if self.recording and self.capture_mode == "enroll":
            self.stop_enrollment_capture()
            return "break"
        return "break"

    def _capture_prompt(self, origin: str) -> str:
        if origin == "enroll":
            return PRACTICE_PHRASES[self.enroll_phrase_index.get()]
        if origin == "holdout":
            return PRACTICE_PHRASES[self.holdout_phrase_combo.current()]
        phrase_index = self.challenge_phrase_index
        return PRACTICE_PHRASES[phrase_index if phrase_index is not None else 0]

    def _key_press(self, event: Any, origin: str) -> None:
        if not self.recording or self.capture_mode != origin:
            return
        # Enter is the submit shortcut, not part of the biometric phrase timing.
        if event.keysym in {"Return", "KP_Enter"}:
            return
        if event.keysym == "Escape":
            self.cancel_current_capture()
            return
        if event.keysym in {"BackSpace", "Delete", "Left", "Right", "Home", "End",
                            "Control_L", "Control_R", "Alt_L", "Alt_R", "Insert"}:
            self.capture_invalid_reason = "Editing keys invalidate a sample. Start again."
            return
        if self.capture_invalid_reason or not event.char or not event.char.isprintable():
            return
        # Prompt validation is transient. Only timing arrays reach the model.
        index = len(self.capture_entry.get())
        prompt = self._capture_prompt(origin)
        token = self._token(event.keysym)
        if (index >= len(prompt) or prompt[index] != event.char or token in self.pressed
                or self.capture_entry.index("insert") != index
                or self.capture_entry.selection_present()):
            self.capture_invalid_reason = "Type the prompt exactly, without editing."
            return
        self.pressed.add(token)
        self.events.append({"kind": "press", "key_id": token, "time": time.monotonic()})

    def _flag_capture_edit(self, _event: Any, origin: str) -> str | None:
        if self.recording and self.capture_mode == origin:
            self.capture_invalid_reason = "Clipboard or undo editing was used. Type the sentence once without corrections."
            return "break"

    def _on_tab_changed(self, _event: Any = None) -> None:
        current_tab = self.notebook.index("current")
        if current_tab != 1:
            self.login_password_verified = False
            self.challenge_phrase_index = None
            self.test_entry.delete(0, "end")
            for box in (self.current_password, self.setup_password, self.setup_confirm):
                box.delete(0, "end")
        if self.recording:
            expected_tab = {"enroll": 0, "test": 1, "holdout": 3}.get(self.capture_mode)
            if expected_tab is not None and current_tab != expected_tab:
                self.cancel_current_capture()
        if current_tab == 1 and self.login_password_verified and self.challenge_phrase_index is not None:
            if not self.recording:
                self._resume_test_capture()

    def _resume_test_capture(self) -> None:
        """Re-arm timing capture for the same phrase after the user returns to Access & password."""
        if self.notebook.index("current") != 1 or not self.login_password_verified or self.challenge_phrase_index is None or self.recording:
            return
        self.challenge_entry.configure(state="normal")
        self._start_recording("test", self.challenge_entry)
        if self.recording and self.capture_mode == "test":
            self.login_result.set("Timing check ready · capture active")
            self.login_detail.set("Type the displayed sentence, then press Enter. Leaving this tab ends verification.")

    def _retry_test_capture(self) -> None:
        """Restart the same password-verified challenge after a rejected attempt."""
        self._resume_test_capture()
        if self.recording and self.capture_mode == "test":
            self.login_result.set("Timing sample not accepted · try again")
            self.login_detail.set("The previous attempt was discarded. Type the displayed sentence again from the beginning and press Enter.")

    def _key_release(self, event: Any, origin: str) -> None:
        if not self.recording or self.capture_mode != origin:
            return
        token = self._token(event.keysym)
        if token in self.pressed:
            self.pressed.remove(token)
            self.events.append({"kind": "release", "key_id": token, "time": time.monotonic()})

    def _token(self, keysym: str) -> str:
        if keysym not in self.key_tokens:
            self.key_tokens[keysym] = f"key:{len(self.key_tokens)}"
        return self.key_tokens[keysym]

    def _start_recording(self, mode: str, entry: ttk.Entry) -> None:
        if self.recording or self.notebook.index("current") != {"test":1, "holdout":3, "enroll":0}[mode]:
            return
        self.capture_mode = mode
        self.recording = True
        self.events = []
        self.key_tokens = {}
        self.pressed = set()
        self.capture_invalid_reason = None
        self.capture_entry = entry
        entry.delete(0, "end")
        entry.focus_set()
        self.start_enroll_button.configure(state="disabled")
        self.stop_enroll_button.configure(state="normal" if mode == "enroll" else "disabled")
        self.start_test_button.configure(state="disabled")
        self.identify_button.configure(state="normal" if mode == "test" else "disabled")
        if hasattr(self, "holdout_start_button"):
            self.holdout_start_button.configure(state="disabled")
            self.holdout_save_button.configure(state="normal" if mode == "holdout" else "disabled")
        if mode == "enroll":
            self.profile_tree.state(["disabled"])
        elif mode == "holdout":
            self.holdout_combo.configure(state="disabled")
        if mode == "enroll":
            self.enroll_status.set("Capture active automatically. Type the displayed phrase, then click Save sample.")
        elif mode == "holdout":
            self._update_holdout_progress()
            record = self.records.get(self.capture_profile_id or "")
            phrase_index = self.holdout_phrase_combo.current()
            counts = self._holdout_counts(record) if record else {}
            saved = counts.get(phrase_index, 0) if phrase_index >= 0 else 0
            trained = [item for item in self.records.values() if item.get("model")]
            completed = sum(min(count, self.HOLDOUT_REPEATS)
                            for item in trained for count in self._holdout_counts(item).values())
            remaining = max(0, len(trained) * len(PRACTICE_PHRASES) * self.HOLDOUT_REPEATS - completed)
            self.experiment_status.set(
                f"Capture armed · Type Phrase {phrase_index + 1} and save sample {saved + 1}/{self.HOLDOUT_REPEATS}. "
                f"{remaining} samples remain overall."
            )
        else:
            self.login_result.set("Recording timing sample…")
            self.login_detail.set("Type the displayed phrase, then press Enter or select Check typist.")

    def start_enrollment_capture(self) -> None:
        record = self._selected()
        if not self.vault or not record:
            messagebox.showinfo("Select a profile", "Set the password and select a person's profile first.")
            return
        if self.recording:
            return
        self.capture_profile_id = record["id"]
        self._start_recording("enroll", self.enroll_entry)

    def cancel_current_capture(self) -> None:
        if not self.recording:
            return
        mode = self.capture_mode
        self.recording = False
        if mode == "enroll":
            self.enroll_entry.delete(0, "end")
            self.enroll_status.set("Capture cancelled. Focus the phrase field to try again.")
        elif mode == "holdout":
            self.holdout_entry.delete(0, "end")
            self.experiment_status.set("Holdout capture cancelled; no data was saved.")
        elif mode == "test":
            self.challenge_entry.delete(0, "end")
            if self.login_password_verified:
                self.login_password_verified = False
                self.challenge_phrase_index = None
                self.login_result.set("Capture cancelled")
                self.login_detail.set("Use the shared password to begin again.")
            else:
                self.login_result.set("Timing check cancelled")
                self.login_detail.set("Verify the password again to start a new sample.")
        self._end_recording()

    def stop_enrollment_capture(self) -> None:
        if not self.recording or self.capture_mode != "enroll":
            return
        record = self.records.get(self.capture_profile_id or "")
        entered = self.enroll_entry.get()
        self.recording = False
        self.stop_enroll_button.configure(state="disabled")
        self.enroll_entry.delete(0, "end")
        phrase_index = self.enroll_phrase_index.get()
        if getattr(self, "capture_invalid_reason", None):
            self.enroll_status.set("Sample discarded: " + self.capture_invalid_reason)
            messagebox.showwarning("Edited sample discarded", self.capture_invalid_reason)
            self._end_recording()
            self.root.after(150, self._retry_enrollment_capture)
            return
        if not record or entered != PRACTICE_PHRASES[phrase_index]:
            self.enroll_status.set("Sample discarded: capture will restart. Type the displayed practice phrase exactly.")
            messagebox.showwarning("Phrase mismatch", "Type the displayed practice phrase exactly. Nothing was saved.")
            self._end_recording()
            self.root.after(150, self._retry_enrollment_capture)
            return
        features = summarize_events(self.events)["features"]
        if not complete_sample(features, phrase_index):
            self.enroll_status.set("Sample discarded: capture will restart. Type the full phrase at a steady pace.")
            messagebox.showwarning("Sample too short", "This sample did not contain enough dwell/flight timings. Type the full prompt and release the last key before submitting.")
            self._end_recording()
            self.root.after(150, self._retry_enrollment_capture)
            return
        try:
            attempt_dir = phrase_directory(record["folder"], phrase_index)
            save_attempt(self.events, attempt_dir)
            self._invalidate_validation()
            files, counts = load_profile_attempts(record["folder"])
            record["attempt_files"], record["phrase_counts"] = files, counts
            if profile_is_trained(counts):
                model = self._build_person_model(files, record["name"])
                record["model"] = model
                model_path = record["folder"] / "profile.json"
                if model is not None:
                    model_path.write_text(json.dumps(model, indent=2), encoding="utf-8")
                    self.enroll_status.set(f"{record['name']}'s profile is ready using clean samples.")
                else:
                    model_path.unlink(missing_ok=True)
                    self.enroll_status.set(f"Saved. {record['name']} needs at least {self.MIN_CLEAN_SAMPLES} clean attempts for each phrase before recognition is enabled.")
            else:
                completed, required = profile_progress(counts)
                self.enroll_status.set(f"Saved phrase {phrase_index + 1}, sample {counts[phrase_index]}/{PHRASE_REPEATS}. Overall progress: {completed}/{required}.")
            self._refresh_all()
            self._select_profile()
            self.root.after(150, self._resume_enrollment_capture)
        except Exception as exc:
            messagebox.showerror("Could not save sample", str(exc))
        finally:
            self._end_recording()

    def start_holdout_capture(self) -> None:
        name = self.holdout_person.get()
        trained = [r for r in self.records.values() if r.get("model")]
        record = next((r for r in trained if r["name"] == name), None)
        if not record or not self.vault:
            messagebox.showinfo("Training profile required", "Build a trained profile before collecting holdout samples.")
            return
        counts = self._holdout_counts(record)
        total_required = len(PRACTICE_PHRASES) * self.HOLDOUT_REPEATS
        completed = sum(min(count, self.HOLDOUT_REPEATS) for count in counts.values())
        if completed >= total_required:
            record = next((item for item in trained if
                           sum(min(count, self.HOLDOUT_REPEATS)
                               for count in self._holdout_counts(item).values()) < total_required), None)
            if record is None:
                self._update_holdout_progress()
                return
            self.holdout_person.set(record["name"])
            counts = self._holdout_counts(record)
            self._update_holdout_progress()
        phrase_index = self.holdout_phrase_combo.current()
        if phrase_index < 0 or counts[phrase_index] >= self.HOLDOUT_REPEATS:
            phrase_index = next(i for i in range(len(PRACTICE_PHRASES))
                                if counts[i] < self.HOLDOUT_REPEATS)
            self.holdout_phrase_combo.current(phrase_index)
            self.holdout_phrase_text.set(PRACTICE_PHRASES[phrase_index])
            self._update_holdout_progress()
        self.capture_profile_id = record["id"]
        self._start_recording("holdout", self.holdout_entry)

    def _holdout_focus(self, _event: Any = None) -> None:
        if not self.recording:
            self.start_holdout_capture()

    def _save_holdout_on_enter(self, _event: Any = None) -> str:
        if self.recording and self.capture_mode == "holdout":
            self.save_holdout_capture()
        return "break"

    def _resume_enrollment_capture(self) -> None:
        if self.notebook.index("current") != 0:
            return
        record = self._selected()
        if not record or not self.vault or profile_is_trained(record.get("phrase_counts", {})):
            return
        next_phrase = next((i for i in range(len(PRACTICE_PHRASES))
                            if record["phrase_counts"].get(i, 0) < PHRASE_REPEATS), None)
        if next_phrase is not None:
            self.enroll_phrase_combo.current(next_phrase)
            self._enroll_phrase_changed()
            self.start_enrollment_capture()

    def _retry_enrollment_capture(self) -> None:
        if self.notebook.index("current") != 0:
            return
        """Re-arm the same enrollment phrase after an invalid or too-short sample."""
        record = self._selected()
        if record and self.vault and not self.recording:
            self.capture_profile_id = record["id"]
            self._start_recording("enroll", self.enroll_entry)

    def save_holdout_capture(self) -> None:
        if not self.recording or self.capture_mode != "holdout":
            return
        record = self.records.get(self.capture_profile_id or "")
        entered = self.holdout_entry.get()
        features = summarize_events(self.events)["features"]
        self.holdout_entry.delete(0, "end")
        phrase_index = self.holdout_phrase_combo.current()
        if getattr(self, "capture_invalid_reason", None):
            self.experiment_status.set("Holdout discarded: " + self.capture_invalid_reason)
            messagebox.showwarning("Edited sample discarded", self.capture_invalid_reason)
            self._end_recording()
            self.root.after(150, self._retry_holdout_capture)
            return
        if not record or phrase_index < 0 or entered != PRACTICE_PHRASES[phrase_index]:
            self.experiment_status.set("Holdout discarded: capture will restart. Type the selected practice phrase exactly.")
            messagebox.showwarning("Phrase mismatch", "Nothing was saved. Type the selected practice phrase exactly.")
            self._end_recording()
            self.root.after(150, self._retry_holdout_capture)
            return
        if not complete_sample(features, phrase_index):
            self.experiment_status.set("Holdout discarded: capture will restart. Type the full phrase at a steady pace.")
            messagebox.showwarning("Sample too short", "Type the full displayed phrase at a steady pace and retry.")
            self._end_recording()
            self.root.after(150, self._retry_holdout_capture)
            return
        try:
            folder = record["folder"] / "fresh_session_holdout" / f"phrase_{phrase_index + 1:02d}"
            save_attempt(self.events, folder)
            counts = self._holdout_counts(record)
            completed = sum(min(count, self.HOLDOUT_REPEATS) for count in counts.values())
            total_required = len(PRACTICE_PHRASES) * self.HOLDOUT_REPEATS
            next_phrase = next((i for i in range(len(PRACTICE_PHRASES))
                                if counts[i] < self.HOLDOUT_REPEATS), None)
            trained = [item for item in self.records.values() if item.get("model")]
            overall_completed = sum(
                min(count, self.HOLDOUT_REPEATS)
                for item in trained for count in self._holdout_counts(item).values()
            )
            overall_required = len(trained) * total_required
            if next_phrase is None:
                next_record = next((item for item in trained if item["id"] != record["id"] and
                                    sum(min(count, self.HOLDOUT_REPEATS)
                                        for count in self._holdout_counts(item).values()) < total_required), None)
                if next_record is None:
                    self.experiment_status.set(
                        f"Holdout collection complete for all trained profiles: {overall_completed}/{overall_required} samples. "
                        "You can run feature comparison now."
                    )
                else:
                    next_counts = self._holdout_counts(next_record)
                    next_phrase = next(i for i in range(len(PRACTICE_PHRASES))
                                       if next_counts[i] < self.HOLDOUT_REPEATS)
                    self.holdout_person.set(next_record["name"])
                    self.holdout_phrase_combo.current(next_phrase)
                    self.holdout_phrase_text.set(PRACTICE_PHRASES[next_phrase])
                    remaining = self.HOLDOUT_REPEATS - next_counts[next_phrase]
                    self.experiment_status.set(
                        f"{record['name']} complete ({completed}/{total_required}). Next profile: {next_record['name']}, "
                        f"Phrase {next_phrase + 1} · type it {remaining} more time(s). "
                        f"All profiles: {overall_completed}/{overall_required} samples."
                    )
                    self.root.after(150, self._resume_holdout_capture)
            elif counts[phrase_index] >= self.HOLDOUT_REPEATS and next_phrase != phrase_index:
                self.holdout_phrase_combo.current(next_phrase)
                self.holdout_phrase_text.set(PRACTICE_PHRASES[next_phrase])
                saved = counts[next_phrase]
                self.experiment_status.set(
                    f"Phrase {phrase_index + 1} complete ({self.HOLDOUT_REPEATS}/{self.HOLDOUT_REPEATS}). "
                    f"Next: Phrase {next_phrase + 1} · save {self.HOLDOUT_REPEATS - saved} samples. "
                    f"This profile: {completed}/{total_required}; all profiles: {overall_completed}/{overall_required}."
                )
                self.root.after(150, self._resume_holdout_capture)
            else:
                remaining = self.HOLDOUT_REPEATS - counts[phrase_index]
                self.experiment_status.set(
                    f"Saved Phrase {phrase_index + 1}: {counts[phrase_index]}/{self.HOLDOUT_REPEATS}. "
                    f"Type it {remaining} more time(s). This profile: {completed}/{total_required}; "
                    f"all profiles: {overall_completed}/{overall_required}."
                )
                self.root.after(150, self._resume_holdout_capture)
        except Exception as exc:
            messagebox.showerror("Could not save holdout", str(exc))
        finally:
            self._end_recording()

    def run_fresh_experiment(self) -> None:
        profiles = {key: {"name": r["name"],
                          "attempt_files": load_profile_attempts(r["folder"])[0],
                          "holdout_files": usable_attempt_files(sorted((r["folder"] / "fresh_session_holdout").glob("phrase_*/attempt_*.json")))}
                    for key, r in self.records.items() if r.get("model")}
        incomplete: list[tuple[str, int, int]] = []
        for profile_id, profile in profiles.items():
            counts = {i: 0 for i in range(len(PRACTICE_PHRASES))}
            for path in profile["holdout_files"]:
                for index in counts:
                    if path.parent.name == f"phrase_{index + 1:02d}":
                        counts[index] += 1
                        break
            for index, count in counts.items():
                if count < self.HOLDOUT_REPEATS:
                    incomplete.append((profile_id, index, count))
        if incomplete:
            profile_id, phrase_index, count = incomplete[0]
            record = self.records[profile_id]
            self.holdout_person.set(record["name"])
            self.holdout_phrase_combo.current(phrase_index)
            self.holdout_phrase_text.set(PRACTICE_PHRASES[phrase_index])
            self._update_holdout_progress()
            missing = self.HOLDOUT_REPEATS - count
            self.experiment_status.set(
                f"More holdouts needed: {record['name']} · Phrase {phrase_index + 1} needs {missing} more. "
                "The comparison needs two samples for every phrase from every trained profile."
            )
            messagebox.showwarning(
                "More holdout samples needed",
                f"{record['name']} still needs {missing} holdout sample(s) for Phrase {phrase_index + 1}. "
                "The experiment needs two samples for each phrase from every trained profile."
            )
            return
        try:
            output = self.data / "fresh_session_experiment"
            report = run_experiment(profiles, output, min_training=self.MIN_CLEAN_SAMPLES, min_holdout=2)
            from lab import write_dashboard
            write_dashboard(report, output / "dashboard.html", synthetic=False)
            self.experiment_charts.clear()
            for item in self.experiment_tree.get_children():
                self.experiment_tree.delete(item)
            summaries = []
            for feature, result in report["results"].items():
                metrics = result["metrics"]
                self.experiment_tree.insert("", "end", values=(feature, f"{result['accuracy']:.1%}",
                    f"{metrics['EER']:.1%}", f"{result['holdout_far']:.1%}",
                    f"{result['holdout_frr']:.1%}", result["total"]))
                summaries.append(f"{feature}: accuracy {result['accuracy']:.1%}, EER {metrics['EER']:.1%}")
            self._show_experiment_charts(report)
            from lab import open_report
            try:
                open_report(output / "dashboard.html")
            except OSError:
                messagebox.showinfo("Report saved", str(output / "dashboard.html"))
            self.experiment_status.set("Fresh-session test complete · " + "   |   ".join(summaries) +
                f"\nReport: {output / 'fresh_session_report.json'} · CSV: {output / 'fresh_session_trials.csv'}")
        except Exception as exc:
            messagebox.showerror("Experiment needs more data", str(exc))

    def _show_experiment_charts(self, report: dict[str, Any]) -> None:
        for child in self.experiment_chart_label.winfo_children():
            child.destroy()
        for feature, result in report["results"].items():
            try:
                image = tk.PhotoImage(file=result["roc_path"])
                scale = max(1, (image.width() + 299) // 300)
                if scale > 1:
                    image = image.subsample(scale, scale)
                self.experiment_charts.append(image)
                ttk.Label(self.experiment_chart_label, image=image, text=feature, compound="top", style="Card.TLabel").pack(side="left", fill="both", expand=True, padx=4)
            except tk.TclError:
                self.experiment_chart_label.configure(text="ROC plots saved under app_data/strict_v4/fresh_session_experiment/.")

    def _resume_holdout_capture(self) -> None:
        self.start_holdout_capture()

    def _retry_holdout_capture(self) -> None:
        if self.notebook.index("current") != 3:
            return
        """Re-arm the same holdout phrase after an invalid or too-short sample."""
        if not self.recording:
            self.start_holdout_capture()
    def _end_recording(self) -> None:
        self.events.clear()
        self.key_tokens.clear()
        self.pressed.clear()
        self.capture_entry = None
        ended_mode = self.capture_mode
        self.recording = False
        self.capture_mode = None
        if ended_mode == "test":
            self.challenge_entry.delete(0, "end")
            self.challenge_entry.configure(state="disabled")
        self.stop_enroll_button.configure(state="disabled")
        self.identify_button.configure(state="disabled")
        if hasattr(self, "holdout_save_button"):
            self.holdout_save_button.configure(state="disabled")
            self.holdout_start_button.configure(state="normal" if any(r.get("model") for r in self.records.values()) else "disabled")
            self.holdout_combo.configure(state="readonly")
            self.holdout_phrase_combo.configure(state="readonly")
        self.enroll_phrase_combo.configure(state="readonly")
        self.profile_tree.state(["!disabled"])
        self.capture_profile_id = None
        self.start_test_button.configure(state="normal" if self.vault and any(r.get("model") for r in self.records.values()) else "disabled")
        self.start_enroll_button.configure(state="normal" if self.vault and self._selected() else "disabled")

    def start_test_capture(self) -> None:
        if not self.login_password_verified:
            return
        if self.recording:
            self.cancel_current_capture()
            self.login_password_verified = True
        self.challenge_phrase_index = random.randrange(len(PRACTICE_PHRASES))
        self.challenge_phrase_order = [self.challenge_phrase_index]
        self.challenge_phrase.set(f"Type this sentence to identify the typist:  {PRACTICE_PHRASES[self.challenge_phrase_index]}")
        self.challenge_entry.configure(state="normal")
        self._start_recording("test", self.challenge_entry)
        if not self.recording or self.capture_mode != "test":
            self.challenge_phrase.set("Could not start capture. Return to this tab and verify the password again.")
            self.login_result.set("Phrase capture did not start")
            self.identify_button.configure(state="disabled")

    def verify_login_password(self) -> None:
        if not self.vault:
            messagebox.showinfo("No password", "Set the shared password in Access first.")
            return
        if self.recording:
            self.cancel_current_capture()
        entered_password = self.test_entry.get()
        self.test_entry.delete(0, "end")
        password_matches = check_password(entered_password, self.vault)
        entered_password = ""
        if not password_matches:
            self.login_password_verified = False
            self.challenge_phrase_order = []
            self.completed_challenge_indices = []
            self.challenge_score_rows = []
            self.challenge_phrase_index = None
            self.challenge_entry.configure(state="disabled")
            self.login_result.set("ACCESS DENIED · Password incorrect")
            self.login_detail.set("Timing capture was not started.")
            self._write_access_event("Unknown", "DENIED", "Incorrect shared password")
            self.test_entry.focus_set()
            return
        if not self.cv_result or self.cv_result.get("cohort") != self._cohort_signature():
            self.login_password_verified = False
            self._invalidate_validation()
            self.login_result.set("Calibration required")
            self.login_detail.set("Enroll at least two profiles and run validation in Calibration before testing access.")
            return
        self.login_password_verified = True
        self.challenge_phrase_order = []
        self.completed_challenge_indices = []
        self.challenge_score_rows = []
        for item in self.score_tree.get_children():
            self.score_tree.delete(item)
        self.start_test_capture()
        if self.recording and self.capture_mode == "test":
            self.login_result.set("Password correct · timing check active")
            self.login_detail.set("Type the randomly selected practice sentence and press Enter. Only its timing summary is compared with each person's pooled training profile.")

    def identify_typist(self) -> None:
        if not self.recording or self.capture_mode != "test":
            if self.login_password_verified and self.challenge_phrase_index is not None:
                self._resume_test_capture()
                self.login_result.set("Capture restarted · type the displayed sentence")
                self.login_detail.set("Type the displayed sentence from the beginning and press Enter.")
            else:
                self.login_result.set("No active timing capture")
                self.login_detail.set("Enter the shared password to start a fresh timing capture.")
            return
        self.recording = False
        self.challenge_entry.delete(0, "end")
        self.identify_button.configure(state="disabled")
        if getattr(self, "capture_invalid_reason", None):
            self.login_result.set("Attempt discarded · corrections detected")
            self.login_detail.set("Please type a fresh sentence without editing or pasting; the capture will restart.")
            self._write_access_event("Unknown", "RETRY", "Edited timing sample discarded")
            self._end_recording()
            self.login_password_verified = True
            self.root.after(150, self._retry_test_capture)
            return
        if not self.login_password_verified or self.challenge_phrase_index is None:
            self.login_result.set("No active timing check")
            self.login_detail.set("Verify the shared password before checking typing identity.")
            self._end_recording()
            return
        features = summarize_events(self.events)["features"]
        if not complete_sample(features, self.challenge_phrase_index):
            self.login_result.set("Timing sample not accepted · retry")
            self.login_detail.set("Not enough key timings were captured. Type the full displayed sentence from the beginning and press Enter again.")
            self._write_access_event("Unknown", "RETRY", "Timing sample too short for identity comparison")
            self._end_recording()
            self.login_password_verified = True
            self.root.after(150, self._retry_test_capture)
            return
        eligible_ids = sorted(key for key, record in self.records.items() if record.get("model"))
        if (len(eligible_ids) < 2 or not self.cv_result or self.cv_result.get("algorithm") != ALGORITHM_ID or
                self.cv_result.get("challenge_policy") != RANDOM_CHALLENGE_POLICY or
                self.cv_result.get("profile_ids") != eligible_ids or
                len(self.cv_result.get("timing_scales", [])) != 10):
            self.login_result.set("Identity model needs validation")
            self.login_detail.set("Run Validate Model to calibrate the pooled timing model for the current profiles.")
            self._write_access_event("Unknown", "UNVERIFIED", "Password accepted; identity model not calibrated for current profiles")
            self._end_recording()
            self.login_password_verified = False
            return
        timing_scales = self.cv_result["timing_scales"]
        scores: dict[str, float] = {}
        for key, record in self.records.items():
            model = record.get("model")
            if not model:
                continue
            try:
                scores[key] = identity_mean_log_likelihood(features, model, timing_scales)
            except (ValueError, KeyError, TypeError):
                continue
        if len(scores) != len(eligible_ids):
            self.login_result.set("Identity models incomplete")
            self.login_detail.set("At least one profile has no compatible pooled timing model. Rebuild profiles and validate again.")
            self._write_access_event("Unknown", "UNVERIFIED", "Pooled timing profile unavailable")
            self._end_recording()
            self.login_password_verified = False
            return
        self._end_recording()
        candidates = sorted(((key, self.records[key], score) for key, score in scores.items()),
                            key=lambda item: item[2], reverse=True)
        _, winner, winner_score = candidates[0]
        second_score = candidates[1][2] if len(candidates) > 1 else None
        threshold = self.cv_result.get("session_threshold")
        if threshold is None:
            self.login_result.set("Identity model needs validation")
            self.login_detail.set("No random-sentence timing threshold is calibrated. Run Validate Model first.")
            self._write_access_event("Unknown", "UNVERIFIED", "Random-sentence timing threshold missing")
            self.login_password_verified = False
            return
        if winner_score > threshold and second_score is not None and winner_score > second_score:
            margin_text = f" · lead over next profile {winner_score - second_score:.2f}" if second_score is not None else ""
            self.login_result.set(f"ACCESS GRANTED · {winner['name']}")
            self.login_detail.set(f"Password correct. Pooled timing match score {winner_score:.2f} · threshold {threshold:.2f}{margin_text}. Typed text was not stored.")
            self._write_access_event(winner["name"], "GRANTED", f"Password and timing identity accepted (score {winner_score:.2f})")
            for item in self.score_tree.get_children():
                self.score_tree.delete(item)
            for key, record, score in candidates:
                self.score_tree.insert("", "end", iid=key,
                                       values=(record["name"], f"{score:.3f}", len(record["attempt_files"])))
            self.login_password_verified = False
            return
        self.login_result.set("ACCESS DENIED · No enrolled typing match")
        self.login_detail.set(f"Password correct, but the overall timing score {winner_score:.2f} had a tie or did not clear the threshold {threshold:.2f}.")
        self._write_access_event("Unknown", "DENIED", f"Password accepted; no calibrated timing match (best score {winner_score:.2f})")
        for item in self.score_tree.get_children():
            self.score_tree.delete(item)
        for key, record, score in candidates:
            self.score_tree.insert("", "end", iid=key,
                                   values=(record["name"], f"{score:.3f}", len(record["attempt_files"])))
        self.login_password_verified = False
        self.challenge_phrase_index = None

    def _identify_on_enter(self, _event: Any = None) -> str:
        self.identify_typist()
        return "break"

    def validate_profiles(self) -> None:
        eligible = {key: {"name": record["name"], "attempt_files": record["attempt_files"]}
                    for key, record in self.records.items() if record.get("model")}
        try:
            for key, item in eligible.items():
                record = self.records[key]
                files, counts = load_profile_attempts(record["folder"])
                if not profile_is_trained(counts):
                    self._invalidate_validation()
                    raise ValueError("An enrollment file changed. Collect missing samples first.")
                record["attempt_files"] = item["attempt_files"] = files
                record["model"] = self._build_person_model(files, record["name"])
            result = cross_validate_profiles(eligible, self.validation_dir, min_attempts=self.MIN_CLEAN_SAMPLES)
            metrics = result["metrics"]
            self.cv_result = {"cohort": self._cohort_signature(), "algorithm": result["algorithm"], "challenge_policy": result["challenge_policy"],
                              "timing_scales": result["timing_scales"],
                              "validation_method": result["validation_method"],
                              "threshold": metrics["threshold_at_equal_error"], "metrics": metrics,
                              "session_threshold": result["session_threshold"],
                              "target_far": result["target_far"],
                              "target_far_actual": result["target_far_actual"],
                              "target_frr_actual": result["target_frr_actual"],
                              "policy_thresholds": result["policy_thresholds"],
                              "challenge_count": result["challenge_count"],
                              "profile_ids": result["profile_ids"],
                              "accuracy": result["accuracy"], "correct": result["correct"],
                              "total": result["total"], "confusion": result["confusion"]}
            (self.data / "cv_metrics.json").write_text(json.dumps(self.cv_result, indent=2), encoding="utf-8")
            self.validation_summary.set(
                f"Random-prompt top-1 accuracy: {result['accuracy']:.1%}  ·  EER: {metrics['EER']:.1%}  ·  "
                f"FAR: {metrics['FAR_at_equal_error_threshold']:.1%}  ·  FRR: {metrics['FRR_at_equal_error_threshold']:.1%}\n"
                f"Access selects one of three sentences at random and compares pooled dwell/flight timing only. "
                f"Timing threshold: {result['session_threshold']:.3f} (target FAR {result['target_far']:.0%}). "
                f"Calibration-fold FAR/FRR at that threshold: {result['target_far_actual']:.1%}/{result['target_frr_actual']:.1%}; "
                f"leave-one-attempt-out folds cover all three random prompts; a separate later session is still needed for independent confirmation."
            )
            self.roc_interpretation.set(self._interpret_validation_result(
                metrics, result["accuracy"], result["correct"], result["total"]))
            for item in self.confusion_tree.get_children():
                self.confusion_tree.delete(item)
            for actual, predictions in result["confusion"].items():
                details = "   |   ".join(f"{name}: {count}" for name, count in predictions.items())
                self.confusion_tree.insert("", "end", text=f"{actual}  →  {details}")
            self._show_chart(self.validation_dir / "roc_curve.png")
            self.notebook.select(self.validation_tab)
            self._refresh_all()
        except Exception as exc:
            messagebox.showerror("Validation needs more data", str(exc))

    @staticmethod
    def _interpret_validation_result(metrics: dict[str, Any], accuracy: float,
                                     correct: int, total: int) -> str:
        """Explain the current ROC graph using the measured held-out results."""
        auc = float(metrics["ROC_AUC"])
        eer = float(metrics["EER"])
        far = float(metrics["FAR_at_equal_error_threshold"])
        frr = float(metrics["FRR_at_equal_error_threshold"])

        if auc >= 0.90:
            separation = "The curve is close to the upper-left: genuine and impostor typing samples are strongly separated."
        elif auc >= 0.80:
            separation = "The curve is mostly toward the upper-left: the two groups are separated well, with some overlap."
        elif auc >= 0.70:
            separation = "The curve shows moderate separation, but genuine and impostor samples still overlap."
        elif auc >= 0.60:
            separation = "The curve is only a little better than the grey random baseline; separation is weak."
        elif auc >= 0.50:
            separation = "The curve is close to the grey random baseline; this run shows little useful separation."
        else:
            separation = "The curve falls below the random baseline, suggesting the scores overlap heavily or rank the two groups in the wrong order."

        return (f"Interpretation for random-sentence timing recognition: {separation} AUC is {auc:.1%} (0.5 is random; 1.0 is perfect). "
                f"At the red equal-error point, about {eer:.1%} of attempts are errors on each side "
                f"(FAR {far:.1%}, FRR {frr:.1%}). Pooled timing top-1 identification got {correct} of {total} "
                f"held-out attempts right ({accuracy:.1%}). The threshold is calibrated on these folds; confirm with later sessions before relying on it.")

    def _invalidate_validation(self) -> None:
        self.cv_result = None
        metrics_path = self.data / "cv_metrics.json"
        if metrics_path.exists():
            metrics_path.unlink()
        if hasattr(self, "validation_summary"):
            self.validation_summary.set("Profiles changed. Run random-sentence timing validation again to calibrate the current profiles.")
            for item in self.confusion_tree.get_children():
                self.confusion_tree.delete(item)
            self.chart = None
            self.roc_label.configure(image="", text="Run validation again after changing profiles.")

    def _show_chart(self, path: Path) -> None:
        try:
            self.chart = tk.PhotoImage(file=str(path))
            target_width = max(600, min(1200, self.validation_canvas.winfo_width() - 64))
            scale = max(1, (self.chart.width() + target_width - 1) // target_width)
            if scale > 1:
                self.chart = self.chart.subsample(scale, scale)
            self.roc_label.configure(image=self.chart, text="")
        except (tk.TclError, AttributeError):
            self.roc_label.configure(text=f"ROC plot saved to {path}", image=None)

    @staticmethod
    def _wrap_to_available_width(label: ttk.Label, padding: int = 12) -> None:
        """Adjust long labels to the actual width allocated by the current window."""
        def resize(event: Any) -> None:
            target = max(240, min(1200, event.width - padding))
            try:
                current = int(label.cget("wraplength"))
            except (TypeError, ValueError, tk.TclError):
                current = 0
            if abs(current - target) > 8:
                label.configure(wraplength=target)

        label.bind("<Configure>", resize, add="+")


def main() -> None:
    root = tk.Tk()
    AuthenticatorApp(root)
    try:
        root.mainloop()
    finally:
        app = getattr(root, "_keysure_app", None)
        if app and app.recording:
            app.recording = False


if __name__ == "__main__":
    main()
