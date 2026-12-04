"""Optional sampled audio diagnostics for a deliberate selection or folder."""

import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk
from collections import deque

import gui_theme
import sound_match_dialog
import sorter_engine
from audio_preview import AudioPreview
from review_filters import TreeReviewFilters


class AudioHealthDialog:
    def __init__(self, parent, *, paths=(), folder=None):
        self.paths = tuple(dict.fromkeys(os.path.abspath(os.fspath(path)) for path in paths))
        self.folder = folder
        self.messages = queue.Queue()
        self.cancel = None
        self.busy = False
        self.close_when_done = False
        self.results = {}
        self.pending_paths = deque()
        self.pending_previous = deque()
        theme = gui_theme.THEME
        self.window = tk.Toplevel(parent)
        self.preview = AudioPreview(self.window, on_status=lambda message: self.playback.set(message))
        self.previous_grab = parent.grab_current()
        self.window.title("Check audio problems")
        self.window.configure(bg=theme["bg_dark"])
        gui_theme.configure_window_owner(self.window, parent)
        self.window.geometry("920x600")
        self.window.minsize(640, 480)
        gui_theme.center_window(self.window, parent)

        intro = tk.Label(
            self.window,
            text="Checks samples of audio for possible silence, clipping and an offset from zero. "
                 "These can be intentional; listen before deciding a sound has a problem. "
                 "A clean result does not verify the whole file. No sound files or Live tags change.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
        )
        intro.pack(fill="x", padx=12, pady=(12, 6))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(1, event.width)))
        footer = tk.Frame(self.window, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=12, pady=(6, 12))
        self.status = tk.StringVar(value="Starting audio check…")
        status_label = tk.Label(
            footer, textvariable=self.status, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w", justify="left",
        )
        status_label.pack(fill="x")
        status_label.bind("<Configure>", lambda event: status_label.configure(wraplength=max(1, event.width)))
        self.activity = ttk.Progressbar(footer, mode="indeterminate",
                                        style=gui_theme.green_progress_style(self.window))
        self.activity.pack(fill="x", pady=5)
        self.playback = tk.StringVar(value="Select one sound to listen.")
        playback_label = tk.Label(
            footer, textvariable=self.playback, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w", justify="left",
        )
        playback_label.pack(fill="x", pady=(0, 5))
        playback_label.bind("<Configure>", lambda event: playback_label.configure(wraplength=max(1, event.width)))
        controls = tk.Frame(footer, bg=theme["bg_dark"])
        controls.pack(fill="x")

        def button(text, command, primary=False):
            value = tk.Button(
                controls, text=text, command=command, bd=0, padx=10, pady=5,
                bg=theme["btn_primary"] if primary else theme["btn_secondary"],
                fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
                activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
                activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
                disabledforeground=theme["fg_muted"],
            )
            value.pack(side="left", padx=(0, 6))
            return value

        self.play_button = button("Play selected", self.play)
        self.stop_play_button = button("Stop playback", self.stop_playback)
        self.run_button = button("Check again", self.start, primary=True)
        self.stop_button = button("Stop check", self.stop)
        self.close_button = button("Close", self.close)
        body = ttk.Frame(self.window)
        body.pack(fill="both", expand=True, padx=12)
        style = ttk.Style(self.window)
        style.configure("AudioHealth.Treeview", background=theme["bg_field"],
                        fieldbackground=theme["bg_field"], foreground=theme["fg_light"], rowheight=26)
        style.map("AudioHealth.Treeview", background=[("selected", theme["tag_enabled"])],
                  foreground=[("selected", "#101014")])
        style.configure("AudioHealth.Treeview.Heading", background=theme["btn_secondary"],
                        foreground=theme["fg_light"], padding=6)
        style.map("AudioHealth.Treeview.Heading", background=[("active", theme["btn_secondary_hover"])])
        for direction in ("Vertical", "Horizontal"):
            name = f"AudioHealth.{direction}.TScrollbar"
            style.configure(name, background=theme["btn_secondary"], troughcolor=theme["bg_field"],
                            arrowcolor=theme["fg_light"], bordercolor=theme["bg_dark"])
            style.map(name, background=[("active", theme["btn_secondary_hover"]),
                                        ("disabled", theme["bg_dark"])])
        self.tree = ttk.Treeview(
            body, columns=("sound", "finding", "details", "folder"), show="headings",
            style="AudioHealth.Treeview", selectmode="browse",
        )
        for column, title, width in (
            ("sound", "Sound", 200), ("finding", "Finding", 150),
            ("details", "Details", 360), ("folder", "Folder", 220),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, minwidth=90)
        vertical = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview,
                                 style="AudioHealth.Vertical.TScrollbar")
        horizontal = ttk.Scrollbar(body, orient="horizontal", command=self.tree.xview,
                                   style="AudioHealth.Horizontal.TScrollbar")
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.filters = TreeReviewFilters(
            self.window, self.tree, lambda row: row,
            scope_note="Filtering changes the view, not which sounds are checked.",
        )
        self.filters.pack(fill="x", padx=12, pady=(0, 6), before=body)
        gui_theme.make_table_sortable(self.tree, row_filter=self.filters)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self.update_buttons())
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _event: self.close())
        self.stop_play_button.configure(state="disabled")
        self._library_monitor = sound_match_dialog._LibraryChangeMonitor(
            self.window, lambda: tuple(self.results), lambda: self.busy, self._reconcile_library,
        )
        self.window.grab_set()
        self.start()

    def _reconcile_library(self, states):
        changed = 0
        for path, (state, identity) in states.items():
            result = self.results.get(path)
            if result is None or (state == "present" and identity == result.get("_identity")
                                  and identity is not None):
                continue
            previous = result["status"]
            issues = list(result["issues"])
            if previous != "Not checked this run":
                issues.insert(0, f"Previous check: {previous}")
            note = ("Sound no longer at this location" if state == "missing" else
                    "Sound changed or could not be verified")
            if note not in issues:
                issues.append(note)
            self.add_result({"path": path, "status": "Not checked this run", "issues": issues})
            changed += 1
        if changed:
            self.filters.apply()
            self.update_buttons()
            checked = sum(row["status"] in {"No sampled problems", "Possible problem"}
                          for row in self.results.values())
            findings = sum(row["status"] == "Possible problem" for row in self.results.values())
            self.status.set(f"{checked:,} sounds checked; {findings:,} possible problems; "
                            f"listed sounds not checked: {len(self.results) - checked:,}. "
                            f"{changed:,} need checking again or could not be verified. "
                            "Previous findings remain available. No files changed.")

    def update_buttons(self):
        self.play_button.configure(state="normal" if not self.busy and self.tree.selection() else "disabled")
        self.run_button.configure(
            state="disabled" if self.busy else "normal",
            bg=gui_theme.THEME["btn_secondary"] if self.busy else gui_theme.THEME["btn_primary"],
        )
        self.stop_button.configure(state="normal" if self.busy and not self.cancel.is_set() else "disabled")

    def start(self):
        if self.busy:
            return
        self._library_monitor.invalidate()
        self.stop_playback()
        cancel = threading.Event()
        messages = self.messages

        def work():
            reported = False
            identities = {}

            def inputs(paths):
                messages.put(("inputs", paths))
                for path in paths:
                    if cancel.is_set():
                        break
                    try:
                        identities[path] = sound_match_dialog._review_file_identity(path)
                    except (OSError, ValueError):
                        pass

            try:
                try:
                    for result in sorter_engine.check_audio_problems(
                        paths=self.paths, folder=self.folder, cancel_event=cancel,
                        progress_callback=lambda text: messages.put(("progress", text)),
                        paths_callback=inputs,
                    ):
                        if result["status"] in {"No sampled problems", "Possible problem"}:
                            try:
                                identity = sound_match_dialog._review_file_identity(result["path"])
                            except (OSError, ValueError):
                                identity = None
                            if identity is None or identity != identities.get(result["path"]):
                                result = {
                                    "path": result["path"], "status": "Not checked this run",
                                    "issues": [f"Latest sampled check: {result['status']}",
                                               *result["issues"],
                                               "Sound changed or could not be verified during the check"],
                                }
                            else:
                                result["_identity"] = identity
                        messages.put(("row", result))
                except sorter_engine.BloatAnalysisCancelled:
                    messages.put(("done", "Stopped"))
                except (OSError, ValueError, RuntimeError, sorter_engine.sqlite3.Error) as error:
                    messages.put(("done", f"Check failed: {error}"))
                else:
                    messages.put(("done", "Finished"))
                reported = True
            finally:
                if not reported:
                    messages.put(("done", f"Unexpected audio-check failure: {sys.exc_info()[1]}"))

        try:
            thread = gui_theme.start_background_job(
                self.window, work, cancel=cancel.set, library_job="Check audio problems",
            )
        except RuntimeError as error:
            self.status.set(f"Could not start the check: {error}")
            self.update_buttons()
            return
        if thread is None:
            self.status.set("No check started. Wait for the current library action, then choose Check again.")
            self.update_buttons()
            return
        self.cancel = cancel
        self.busy = True
        self.pending_paths.clear()
        self.pending_paths.extend(self.paths)
        self.pending_previous = deque(self.results)
        self.status.set("Finding audio files…" if self.folder else f"Starting check of {len(self.paths):,} sounds…")
        self.activity.start(12)
        self.update_buttons()
        self.window.after(30, self.drain)

    def add_result(self, result):
        path = result["path"]
        previous = self.results.get(path)
        if previous and result["status"] in {"Couldn't check", "Not supported"}:
            prior = list(previous["issues"])
            if previous["status"] not in {"Not checked this run", "Couldn't check", "Not supported"}:
                prior.insert(0, f"Previous check: {previous['status']}")
            result = dict(result, issues=list(result["issues"]) + [
                issue for issue in prior if issue not in result["issues"]
            ])
        self.results[path] = result
        values = (os.path.basename(path), result["status"],
                  "; ".join(result["issues"]), os.path.dirname(path))
        if self.tree.exists(path):
            self.tree.item(path, values=values)
        else:
            self.tree.insert("", "end", iid=path, values=values)

    def drain(self):
        changed = False
        if self.pending_previous:
            for _number in range(min(200, len(self.pending_previous))):
                result = self.results[self.pending_previous.popleft()]
                if result["status"] != "Not checked this run":
                    previous = result["status"]
                    details = "; ".join(result["issues"])
                    self.add_result({
                        "path": result["path"], "status": "Not checked this run",
                        "issues": [f"Previous check: {previous}" + (f" — {details}" if details else "")],
                    })
            if self.pending_previous:
                self.window.after(1, self.drain)
                return
            self.filters.apply()
        if self.pending_paths:
            for _number in range(min(200, len(self.pending_paths))):
                path = self.pending_paths.popleft()
                if path not in self.results:
                    self.add_result({"path": path, "status": "Not checked this run", "issues": []})
            self.filters.apply()
            if self.pending_paths:
                self.window.after(1, self.drain)
                return
        for _number in range(500):
            try:
                kind, value = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "inputs":
                self.pending_paths.extend(value)
                self.window.after(1, self.drain)
                return
            elif kind == "row":
                self.add_result(value)
                changed = True
            elif kind == "progress":
                if not self.cancel.is_set():
                    self.status.set(value)
            else:
                self.busy = False
                self.activity.stop()
                checked = sum(row["status"] in {"No sampled problems", "Possible problem"} for row in self.results.values())
                findings = sum(row["status"] == "Possible problem" for row in self.results.values())
                unchecked = len(self.results) - checked
                self.status.set(
                    f"{value}. {checked:,} sounds checked; {findings:,} possible problems; "
                    f"listed sounds not checked: {unchecked:,}. No files changed."
                )
                self.update_buttons()
                if self.close_when_done:
                    self.destroy()
                    return
                break
        if changed:
            self.filters.apply()
        if self.busy:
            self.window.after(30, self.drain)

    def stop(self):
        if self.busy:
            self.cancel.set()
            self.status.set("Stopping after the current sound. Finished results stay available.")
            self.update_buttons()

    def play(self):
        selected = self.tree.selection()
        if self.busy or len(selected) != 1:
            return
        try:
            external = self.preview.play(selected[0])
        except (OSError, ValueError) as error:
            self.playback.set(f"Could not play this sound: {error}")
        else:
            self.stop_play_button.configure(state="disabled" if external else "normal")
            self.playback.set("Playback opened in your default player; stop it there." if external else "Playing selected sound.")

    def stop_playback(self):
        self.preview.stop()
        self.stop_play_button.configure(state="disabled")
        self.playback.set("Select one sound to listen.")

    def close(self):
        if self.busy:
            self.close_when_done = True
            self.stop()
        else:
            self.destroy()

    def destroy(self):
        self.preview.stop()
        self.window.destroy()
        if self.previous_grab is not None and self.previous_grab.winfo_exists():
            self.previous_grab.grab_set()
