"""Sound matching: automatic on-device fingerprinting of one-shots and loops, and the windows that use it."""
import os
import queue
import sqlite3
import stat
import threading
import time
import tkinter as tk
from tkinter import ttk

import gui_theme
import sample_types
import sound_match
from audio_preview import autoplay_error_message
from tab_matrix import messagebox
from waveform_preview import OriginalSoundPreview, WaveformPreview
from review_filters import TreeReviewFilters

FONT = "Segoe UI"


def _review_file_identity(path):
    info = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Not a regular file")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class _LibraryChangeMonitor:
    """Coalesce library events and reconcile a snapshot under a quiet library lease."""

    def __init__(self, window, paths, busy, apply, *, library_root=None):
        self.window, self.paths, self.busy, self.apply = window, paths, busy, apply
        self.library_root = os.path.abspath(library_root) if library_root else None
        self.root = window._root()
        self.binding = self.root.bind("<<LibraryChanged>>", self.changed, add="+")
        window.bind("<Destroy>", self.destroy, add="+")
        self.revision = 0
        self.pending = False
        self.timer = None
        self.thread = None
        self.messages = queue.Queue()
        self.closed = False
        self.state = {
            "lock": threading.Lock(), "lease": None, "worker_done": False,
            "closed": False, "cancel": threading.Event(),
        }

    def changed(self, _event=None):
        self.revision += 1
        self.pending = True
        self.schedule()

    def invalidate(self):
        if self.pending or self.thread is not None:
            self.changed()

    def schedule(self):
        if not self.closed and self.timer is None:
            self.timer = self.window.after(100, self.poll)

    def poll(self):
        self.timer = None
        if self.closed:
            return
        if self.thread is not None:
            if self.thread.is_alive():
                self.schedule()
                return
            self.thread = None
            revision, states = self.messages.get_nowait()
            try:
                if revision == self.revision and not self.busy():
                    self.apply(states)
                else:
                    self.pending = True
            finally:
                with self.state["lock"]:
                    if self.state["lease"] is not None:
                        self.state["lease"].release()
                        self.state["lease"] = None
        if self.pending and not self.busy():
            paths = tuple(dict.fromkeys(self.paths()))
            if not paths:
                self.pending = False
                return
            revision = self.revision
            messages, root, state = self.messages, self.library_root, self.state

            def work():
                states = {}
                try:
                    root_available = True
                    if root:
                        try:
                            root_available = stat.S_ISDIR(os.stat(root, follow_symlinks=False).st_mode)
                        except OSError:
                            root_available = False
                    for path in paths:
                        if state["cancel"].is_set():
                            break
                        try:
                            if not root_available or (root and os.path.normcase(os.path.commonpath(
                                    (root, os.path.abspath(path)))) != os.path.normcase(root)):
                                raise ValueError("Library is unavailable or path is outside it")
                            states[path] = ("present", _review_file_identity(path))
                        except FileNotFoundError:
                            states[path] = ("missing", None)
                        except (OSError, ValueError):
                            states[path] = ("unknown", None)
                    if state["cancel"].is_set():
                        states = {path: ("unknown", None) for path in paths}
                except Exception:
                    states = {path: ("unknown", None) for path in paths}
                finally:
                    messages.put((revision, states))
                    with state["lock"]:
                        state["worker_done"] = True
                        if state["closed"] and state["lease"] is not None:
                            state["lease"].release()
                            state["lease"] = None

            try:
                lease = gui_theme.claim_library_job(
                    self.window, "Refreshing review results", notify=False,
                )
                if lease is None:
                    self.schedule()
                    return
                with state["lock"]:
                    state["lease"] = lease
                    state["worker_done"] = False
                thread = gui_theme.start_background_job(
                    self.window, work, cancel=state["cancel"].set, lease=lease, release_lease=False,
                )
            except (OSError, RuntimeError, ValueError):
                thread = None
            if thread is None:
                with state["lock"]:
                    if state["lease"] is not None:
                        state["lease"].release()
                        state["lease"] = None
            if thread is not None:
                self.pending = False
                self.thread = thread
        if self.pending or self.thread is not None:
            self.schedule()

    def destroy(self, event):
        if event.widget is not self.window or self.closed:
            return
        with self.state["lock"]:
            self.closed = True
            self.state["closed"] = True
            self.state["cancel"].set()
            if self.state["worker_done"] and self.state["lease"] is not None:
                self.state["lease"].release()
                self.state["lease"] = None
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer = None
        try:
            self.root.unbind("<<LibraryChanged>>", self.binding)
        except tk.TclError:
            pass


def _button(parent, text, command, *, primary=False, state="normal"):
    theme = gui_theme.THEME
    return tk.Button(
        parent, text=text, command=command, state=state,
        bg=theme["btn_primary"] if primary else theme["btn_secondary"],
        fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
        activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
        activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
        disabledforeground=theme["fg_muted"], bd=0, padx=12, pady=4, font=(FONT, 9, "bold"),
    )


def _table(parent, style_name, columns):
    theme = gui_theme.THEME
    style = ttk.Style(parent)
    style.configure(style_name, background=theme["bg_field"], fieldbackground=theme["bg_field"],
                    foreground=theme["fg_light"], rowheight=26, font=(FONT, 10))
    style.map(style_name, background=[("selected", theme["tag_enabled"])],
              foreground=[("selected", "#101014")])
    style.configure(f"{style_name}.Heading", background=theme["btn_secondary"],
                    foreground=theme["fg_light"], font=(FONT, 10, "bold"), padding=6)
    style.map(f"{style_name}.Heading", background=[("active", theme["btn_secondary_hover"])],
              foreground=[("active", theme["fg_light"])])
    body = tk.Frame(parent, bg=theme["bg_dark"])
    tree = ttk.Treeview(body, columns=[column for column, _title, _width in columns],
                        show="headings", style=style_name, selectmode="extended")
    for column, title, width in columns:
        tree.heading(column, text=title)
        tree.column(column, width=width, minwidth=70, stretch=True)
    scroll = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
    horizontal = ttk.Scrollbar(body, orient="horizontal", command=tree.xview)

    def horizontal_view(first, last):
        horizontal.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            horizontal.grid_remove()
        else:
            horizontal.grid(row=1, column=0, sticky="ew")

    tree.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal_view)
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    body.rowconfigure(0, weight=1)
    body.columnconfigure(0, weight=1)
    return body, tree


def _percent_key(value):
    try:
        return float(value.rstrip("%"))
    except ValueError:
        return -1.0


def _folder_text(path, library_root):
    try:
        folder = os.path.relpath(os.path.dirname(path), library_root)
    except ValueError:
        return os.path.dirname(path)
    return "User Library" if folder == "." else folder


def open_sound_tag_editor(owner, browser, paths, tag=None):
    paths = tuple(path for path in paths if os.path.isfile(path))
    if not paths:
        messagebox.showinfo("Edit Live tags", "Select sounds that still exist first.", parent=owner)
        return None
    if browser is None:
        messagebox.showinfo("Edit Live tags", "Open the Library first.", parent=owner)
        return None
    existing = getattr(browser, "_live_batch_dialog", None)
    if existing is not None:
        messagebox.showinfo("Edit Live tags", "Finish or close the open tag editor first.", parent=owner)
        existing.lift()
        return None
    previous_grab = owner.grab_current()
    if tag:
        browser._edit_live_tags(paths, tag, "add")
    else:
        browser._open_live_batch(paths)
    dialog = getattr(browser, "_live_batch_dialog", None)
    if isinstance(dialog, tk.Toplevel):
        gui_theme.configure_window_owner(dialog, owner)
        gui_theme.center_window(dialog, owner)
        gui_theme.inherit_modal_grab(dialog, previous_grab)
    return dialog


class _SoundTableWindow(tk.Toplevel):
    """Shared footer actions for a table of sounds."""

    def __init__(self, browser, title, size, minsize, *, parent=None):
        owner = parent or browser.winfo_toplevel()
        super().__init__(owner)
        theme = gui_theme.THEME
        self.browser = browser
        self.auto_play = browser._auto_play
        self._quiet_selection = None
        self.library_root = gui_theme.USER_LIBRARY_PATH
        self.paths = {}
        self.results = queue.Queue()
        self.stop_event = threading.Event()
        self.running = False
        self.title(title)
        self.configure(bg=theme["bg_dark"])
        gui_theme.configure_window_owner(self, owner)
        self.geometry(size)
        self.minsize(*minsize)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())

    def selected_paths(self):
        return [self.paths[item] for item in self.tree.selection() if item in self.paths]

    def add_select_all(self, parent):
        select_all = gui_theme.bind_page_select_all(self.tree, lambda: not self.running)
        self.bind("<Control-a>", select_all)
        self.bind("<Command-a>", select_all)
        self.select_all_button = _button(parent, "Select all", select_all, state="disabled")
        self.select_all_button.pack(side="right")

    def load_marks(self, rows):
        """Read Favorites and fingerprints once for the rows about to be shown."""
        self._favorites = gui_theme.favorite_keys(self.library_root) if rows else frozenset()
        self._fingerprinted = sound_match.fingerprinted_paths() if rows else frozenset()

    def mark(self, path):
        return gui_theme.fingerprint_mark(self.tree, path, self._fingerprinted, self._favorites)

    def mark_rank(self, item):
        path = self.paths.get(item)
        if path is None or not hasattr(self, "_favorites"):
            return 0
        return gui_theme.mark_rank(path, self._fingerprinted, self._favorites)

    def _need_one(self):
        paths = self.selected_paths()
        if not paths:
            messagebox.showinfo(self.title(), "Select a sound first.", parent=self)
            return None
        return paths[0]

    def play(self, _event=None):
        path = self._need_one()
        if path is None:
            return
        try:
            self.browser._play_sound(path)
            self.browser._audio_preview.set_status_handler(self.status.set)
        except (OSError, ValueError) as error:
            messagebox.showerror(self.title(), str(error), parent=self)

    def stop_playback(self):
        external = self.browser._audio_preview.uses_default_player
        self.browser.stop_sound()
        self.auto_play.update((), False)
        if external:
            messagebox.showinfo(self.title(), "This sound opened in your default player. Stop it there.", parent=self)

    def seek_waveform(self, path, seconds):
        self.browser._audio_preview.set_status_handler(self.status.set)
        try:
            self.browser._audio_preview.seek(path, seconds)
        except (OSError, ValueError) as error:
            messagebox.showerror(self.title(), f"Could not play from that point: {error}", parent=self)

    def selection_changed(self, _event=None):
        if getattr(self, "_moving", False):
            return
        paths = self.selected_paths()
        self.waveform.select(paths)
        if self.running:
            return
        if self._quiet_selection is not None and tuple(self.tree.selection()) == self._quiet_selection:
            return
        self._quiet_selection = None
        self.browser._audio_preview.set_status_handler(self.status.set)
        try:
            path = self.auto_play.update(paths, True)
        except (OSError, ValueError) as error:
            self.status.set(autoplay_error_message(error))
        else:
            if path:
                self.status.set(f"Playing {os.path.basename(path)}. Click the waveform to jump.")

    def selection_clicked(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.selection() == (row,):
            self._quiet_selection = None
            self.selection_changed()

    def edit_tags(self, tag=None):
        open_sound_tag_editor(self, self.browser, self.selected_paths(), tag)

    def bind_sound_actions(self):
        self.sound_menu = gui_theme.bind_sound_context_menu(
            self.tree, self.sound_context_actions,
            is_sound=lambda row: row in self.paths,
            sound_key=lambda row: self.paths.get(row),
            busy=lambda: self.running or getattr(self, "_moving", False)
            or getattr(self, "_move_preview_open", False) or getattr(self, "_quarantine_pending", False),
        )

    def sound_context_actions(self):
        actions = [
            ("Edit Live tags…", self.edit_tags),
            ("Add to Favorites", self.favorite_selected),
            ("Move to quarantine…", self.quarantine_selected),
        ]
        if len(self.selected_paths()) == 1:
            actions.extend((("Play sound", self.play), (FIND_ALIKE_LABEL, self.sounds_like_this)))
        return actions

    def favorite_selected(self):
        try:
            if self.browser._update_favorites(tuple(self.selected_paths()), parent=self):
                self.load_marks(self.paths.values())
                for row, path in self.paths.items():
                    self.tree.item(row, **self.mark(path))
                self.status.set("Selected sounds added to Live Favorites.")
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Favorites", str(error), parent=self)

    def quarantine_selected(self):
        paths = tuple(self.selected_paths())
        organizer = getattr(self.browser.winfo_toplevel(), "organize_panel", None)
        if organizer is None:
            messagebox.showerror("Move to quarantine", "Open Add & Organize first.", parent=self)
            return
        self.stop_playback()
        self._quarantine_pending = True
        monitor = getattr(self, "_library_monitor", None)
        if monitor is not None:
            monitor.invalidate()

        def complete(moved_paths, message):
            self._quarantine_pending = False
            if not self.winfo_exists():
                return
            moved = {os.path.normcase(os.path.abspath(path)) for path in moved_paths}
            removed_paths = []
            self.review_filters.restore()
            for row, path in tuple(self.paths.items()):
                if os.path.normcase(os.path.abspath(path)) in moved:
                    removed_paths.append(path)
                    self.tree.delete(row)
                    del self.paths[row]
                    if hasattr(self, "items"):
                        self.items.pop(row, None)
            if hasattr(self, "checked_paths"):
                self.checked_paths.difference_update(removed_paths)
            self.review_filters.apply()
            if not self.tree.selection() and not self.review_filters.hidden_selection and self.tree.get_children():
                first = self.tree.get_children()[0]
                self._quiet_selection = (first,)
                self.tree.selection_set(first)
            self.waveform.select(self.selected_paths())
            self.select_all_button.configure(
                state="normal" if self.tree.get_children() and not self.running else "disabled",
            )
            if moved and getattr(self, "on_moved", None) is not None:
                self.on_moved(tuple(moved_paths))
            self.status.set(message)
            if hasattr(self, "update_buttons"):
                self.update_buttons()

        if not organizer.open_bloat_cleanup(
            paths=paths, dialog_parent=self, on_complete=complete,
            on_status=lambda message: self.status.set(message) if self.winfo_exists() else None,
        ):
            self._quarantine_pending = False
            self.status.set("Quarantine preview did not start. Your selection is unchanged.")

    def sounds_like_this(self):
        path = self._need_one()
        if path is not None:
            previous_grab = self.grab_current()
            dialog = SimilarSoundsWindow(self.browser, path, parent=self)
            gui_theme.inherit_modal_grab(dialog, previous_grab)

    def watch(self, handle):
        if not self.winfo_exists():
            return
        # Progress updates only matter as the latest value; a backlog (for example after the
        # window was closed for a while) must not be replayed one by one.
        latest = None
        try:
            while True:
                kind, value = self.results.get_nowait()
                if kind in PROGRESS_KINDS:
                    latest = (kind, value)
                    continue
                if latest is not None:
                    handle(*self._progress_value(*latest))
                    latest = None
                handle(kind, value)
        except queue.Empty:
            pass
        if latest is not None:
            handle(*self._progress_value(*latest))
        if self.running:
            self.after(100, self.watch, handle)

    def _progress_value(self, kind, value):
        return kind, value

    def start(self, work, handle, *, library_job=None):
        monitor = getattr(self, "_library_monitor", None)
        if monitor is not None:
            monitor.invalidate()
        self.stop_event.clear()
        self.running = True
        if hasattr(self, "review_filters"):
            self.review_filters.set_enabled(False)

        def target():
            try:
                work()
            except sound_match.Cancelled:
                self.results.put(("stopped", None))
            except Exception as error:  # noqa: BLE001 - report every failure in the window
                self.results.put(("failed", error))
        try:
            thread = gui_theme.start_background_job(
                self, target, cancel=self.stop_event.set, library_job=library_job,
            )
        except RuntimeError as error:
            self.running = False
            if hasattr(self, "review_filters"):
                self.review_filters.set_enabled(True)
            messagebox.showerror(self.title(), f"Could not start: {error}", parent=self)
            return False
        if thread is None:
            self.running = False
            if hasattr(self, "review_filters"):
                self.review_filters.set_enabled(True)
            return False
        self.after(100, self.watch, handle)
        return True

    def close(self):
        self.stop_event.set()
        self.running = False
        self.stop_playback()
        self.destroy()


class ListeningJob:
    """App-wide download/fingerprint work; it outlives any window so closing one doesn't stop it."""

    def __init__(self, determinate=True, kind="listen"):
        self.results = queue.Queue()
        self.stop_event = threading.Event()
        self.started = time.monotonic()
        self.determinate = determinate
        self.kind = kind
        self.thread = None
        self.last = None
        self.notified = False
        self.outcome = None

    def alive(self):
        return self.thread is not None and self.thread.is_alive()

    def pending(self):
        return self.alive() or not self.results.empty()

    def counts(self):
        """(checked so far, sounds in the library), or None before counting finishes."""
        if self.kind != "listen" or self.last is None:
            return None
        done, _total, info = self.last
        return info["already"] + done, info["total"]

    def has_work(self):
        """True once new or changed sounds were found (not just a check that nothing changed)."""
        return self.kind == "listen" and self.last is not None and self.last[1] > 0

    def progress_text(self):
        counts = self.counts()
        if counts is None:
            return "Fingerprinting sounds…"
        return f"Fingerprinting sounds: {counts[0]:,} of {counts[1]:,}"


_job = None
PROGRESS_KINDS = frozenset({"download", "listen", "move_progress", "compare_progress"})
SOUND_MATCHING_LABEL = "Review sound categories…"
LISTENING_CHANGED = "<<ListeningChanged>>"
# Automatic fingerprinting: Stop pauses it for this session; a scan that ends mid-run queues a rerun.
_auto = {"paused": False, "rerun": False}
# Only the running app turns this on, so tests and tools that scan a library never start listening.
AUTOMATIC = {"enabled": False}


def active_job():
    return _job


def _note_progress(job, value):
    # Keep only the latest count; at most one wake-up waits in the queue at a time.
    job.last = value
    if not job.notified:
        job.notified = True
        job.results.put(("listen", None))


def _changed(widget):
    try:
        top = widget._root()
        if top.winfo_exists():
            top.event_generate(LISTENING_CHANGED, when="tail")
            return top
    except tk.TclError:
        pass
    return None


def _follow(top, job):
    """Tell every view when background work ends, then run anything queued behind it."""
    try:
        if not top.winfo_exists():
            return
        if job.alive():
            top.after(250, _follow, top, job)
            return
    except tk.TclError:
        return
    _changed(top)
    if _job is not job or _auto["paused"]:
        return
    if job.kind == "download" and job.outcome is not None and job.outcome[0] == "downloaded":
        fingerprint_automatically(top, resume=True)
    elif _auto["rerun"]:
        fingerprint_automatically(top)


def _run(widget, job, work):
    global _job

    def target():
        try:
            job.outcome = work()
        except sound_match.Cancelled:
            job.outcome = ("stopped", None)
        except Exception as error:  # noqa: BLE001 - shown wherever fingerprinting is reported
            job.outcome = ("failed", error)
        job.results.put(job.outcome)
    try:
        job.thread = gui_theme.start_background_job(widget, target, cancel=job.stop_event.set)
    except RuntimeError as error:
        job.outcome = ("failed", error)
        _job = job
        _changed(widget)
        return False
    if job.thread is None:
        return False
    _job = job
    top = _changed(widget)
    if top is not None:
        top.after(250, _follow, top, job)
    return True


def fingerprint_automatically(widget, library_root=None, *, resume=False):
    """Fingerprint new or changed sounds after Library scans, imports, and organization.

    Returns "started", "running" (another run follows the current one), "paused",
    "no-model", "unavailable" or "idle" (nothing could start).
    """
    if not resume and not AUTOMATIC["enabled"]:
        return "idle"
    if resume:
        _auto["paused"] = False
    if _auto["paused"]:
        return "paused"
    if sound_match.runtime_problem() is not None:
        return "unavailable"
    job = _job
    if job is not None and job.alive():
        _auto["rerun"] = True
        return "running"
    if not sound_match.model_ready():
        return "no-model"
    root = library_root or gui_theme.USER_LIBRARY_PATH
    if not root or not os.path.isdir(root):
        return "idle"
    _auto["rerun"] = False
    job = ListeningJob()

    def work():
        result = sound_match.listen(
            root, cancel=job.stop_event.is_set,
            progress=lambda done, total, info: _note_progress(job, (done, total, dict(info))),
        )
        return "listened", result
    return "started" if _run(widget, job, work) else "idle"


def download_model_automatically(widget):
    """One-time model download for copies that don't include it; fingerprinting follows."""
    _auto["paused"] = False
    job = _job
    if job is not None and job.alive():
        return False
    job = ListeningJob(kind="download")

    def progress(done, total):
        job.last = (done, total)

    def work():
        sound_match.download_model(progress=progress, cancel=job.stop_event.is_set)
        return "downloaded", None
    return _run(widget, job, work)


def pause_automatic():
    """Stop fingerprinting after the current sounds; it stays paused until resumed or the app restarts."""
    _auto["paused"] = True
    _auto["rerun"] = False
    job = _job
    if job is not None and job.alive():
        job.stop_event.set()


def automatic_state():
    """One of: unavailable, downloading, running, stopping, paused, no-model, failed, idle."""
    job = _job
    if job is not None and job.alive():
        if job.stop_event.is_set():
            return "stopping"
        return "downloading" if job.kind == "download" else "running"
    if sound_match.runtime_problem() is not None:
        return "unavailable"
    if _auto["paused"]:
        return "paused"
    if not sound_match.model_ready():
        return "no-model"
    if job is not None and job.outcome is not None and job.outcome[0] == "failed":
        return "failed"
    return "idle"


FINGERPRINT_ACTIONS = {
    "running": "Stop",
    "downloading": "Stop",
    "paused": "Resume fingerprinting",
    "no-model": "Download model (37 MB)",
    "failed": "Try again",
    "idle": "Fingerprint now",
}

# Shared wording wherever a feature depends on fingerprints, so every screen explains them the same way.
FINGERPRINT_ABOUT = ("Fingerprints let the app compare how sounds actually sound. They're made on this "
                     "computer, in the background, after Library scans, imports, and organization; nothing is uploaded. "
                     "Import and Organize do not require them for loop/one-shot checks.")
FINGERPRINT_WHEN = ("Fingerprinting runs by itself after Library scans, imports, and organization; "
                    "the Library tab shows its progress.")


def waiting_reason(feature, purpose):
    """The one sentence a waiting window shows for a read-only feature that needs fingerprints."""
    return f"{feature} uses fingerprints to {purpose}, and they're still being made."


def moving_reason(action):
    """Why an action that moves sounds waits for fingerprinting (it never starts by itself)."""
    return (
        f"{action} does not need the background fingerprinting run to finish. "
        "It reuses saved fingerprints and analyzes new or changed sounds as needed. "
        "Waiting can avoid fingerprinting moved sounds again."
    )


def fingerprint_action(widget, state=None):
    """Run the action that FINGERPRINT_ACTIONS names for the current state."""
    state = state or automatic_state()
    if state in {"running", "downloading"}:
        pause_automatic()
    elif state == "no-model":
        download_model_automatically(widget)
    elif state in {"paused", "failed", "idle"}:
        fingerprint_automatically(widget, resume=True)
    _changed(widget)


def fingerprint_summary():
    """(plain-language line, action state or None, busy) describing automatic fingerprinting.

    The line is None when there is nothing worth showing (for example before the first scan).
    """
    state = automatic_state()
    job = _job
    if state == "running":
        counts = job.counts()
        if counts is None:
            return "Checking for new or changed sounds to fingerprint…", None, True
        return (f"{job.progress_text()}. This runs in the background after Library scans, imports, and organization; "
                "fingerprinted sounds get a mark in the list.", "running", True)
    if state == "stopping":
        return "Stopping fingerprinting after the current sounds; finished fingerprints are kept.", None, True
    if state == "downloading":
        done, total = job.last or (0, sound_match.MODEL_SIZE)
        return (f"Downloading the audio analysis model (one time): {done / 1048576:.1f} of "
                f"{max(total, 1) / 1048576:.1f} MB. Only the model is downloaded; your sounds stay "
                "on this computer.", "downloading", True)
    if state == "unavailable":
        return None, None, False
    if state == "paused":
        return ("Fingerprinting is paused for now. Finished fingerprints are kept; Resume carries on "
                "where it stopped.", "paused", False)
    if state == "no-model":
        return ("Fingerprinting needs the audio analysis model, a one-time 37 MB download (LAION CLAP, "
                "Apache-2.0) from Hugging Face. Only the model is downloaded; your sounds stay on this "
                "computer.", "no-model", False)
    if state == "failed":
        return (f"Fingerprinting didn't finish: {job.outcome[1]}. Finished fingerprints are kept.",
                "failed", False)
    if job is None or job.kind != "listen" or job.outcome is None:
        return None, None, False
    kind, result = job.outcome
    if kind == "stopped" or result["stopped"]:
        return ("Fingerprinting stopped. Finished fingerprints are kept; the next scan carries on.",
                "idle", False)
    unreadable = (f" {result['unreadable']:,} couldn't be read and were skipped."
                  if result["unreadable"] else "")
    if not result["new"]:
        return (f"Fingerprints are up to date for {result['total'] - result['unreadable']:,} "
                f"sounds.{unreadable}", None, False)
    return (f"Fingerprinted {result['listened']:,} new or changed sounds.{unreadable}",
            None, False)


def fingerprinting_in_progress():
    """True while automatic fingerprinting (or its model download) is still making fingerprints."""
    state = automatic_state()
    if state not in {"running", "downloading", "stopping"}:
        return False
    counts = _job.counts() if _job is not None else None
    return counts is None or counts[0] < counts[1]


def _wait_progress():
    """(text, (done, total) or None) for the waiting window."""
    job = _job
    state = automatic_state()
    if state == "downloading" and job is not None:
        done, total = job.last or (0, sound_match.MODEL_SIZE)
        return (f"Downloading the audio analysis model (one time): {done / 1048576:.1f} of "
                f"{max(total, 1) / 1048576:.1f} MB", (done, max(total, 1)))
    if state == "stopping":
        return "Stopping fingerprinting after the current sounds…", None
    if job is None:
        return "Fingerprinting sounds…", None
    return job.progress_text(), job.counts()


_waiting = {"window": None}


class FingerprintWait(tk.Toplevel):
    """Holds one action until fingerprinting finishes, showing live progress near its owner.

    Read-only actions start by themselves when fingerprints are ready; actions that change files
    (`start_automatically=False`) wait for one click instead, so nothing moves unattended.
    """

    def __init__(self, owner, title, reason, action, *, run_label, start_automatically):
        super().__init__(owner)
        theme = gui_theme.THEME
        self.owner = owner
        self.action = action
        self.run_label = run_label
        self.start_automatically = start_automatically
        self.ready = False
        self._spinning = False
        self.title(title)
        gui_theme.configure_window_owner(self, owner)
        self.configure(bg=theme["bg_dark"])
        self.geometry("480x250")
        self.minsize(380, 230)
        gui_theme.center_window(self, owner)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        tk.Label(
            self, text="Waiting for fingerprints" if start_automatically else "Wait or run now",
            bg=theme["bg_dark"], fg=theme["fg_light"],
            anchor="w", font=(FONT, 11, "bold"),
        ).pack(fill="x", padx=14, pady=(14, 4))
        then = ("It starts by itself when fingerprinting finishes."
                if start_automatically else
                "Run now without waiting, or let fingerprinting finish first; nothing changes until you do.")
        self.message = tk.Label(
            self,
            text=f"{reason} {then} You can keep using the rest of the app.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
            wraplength=440, font=(FONT, 9),
        )
        self.message.pack(fill="x", padx=14)
        self.message.bind("<Configure>", lambda event: self.message.configure(
            wraplength=max(200, event.width - 4)))
        self.status = tk.StringVar(self, value="")
        tk.Label(
            self, textvariable=self.status, bg=theme["bg_dark"], fg=theme["fg_light"],
            anchor="w", font=(FONT, 9),
        ).pack(fill="x", padx=14, pady=(10, 4))
        self.progress = ttk.Progressbar(self, mode="indeterminate", style=gui_theme.green_progress_style(self))
        self.progress.pack(fill="x", padx=14)
        footer = tk.Frame(self, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=14, pady=12)
        _button(footer, "Cancel", self.cancel).pack(side="left")
        self.run_button = _button(footer, "Run now without waiting", self.run)
        self.run_button.pack(side="right")
        self.update_progress()

    def update_progress(self):
        if not self.winfo_exists() or self.ready:
            return
        if not fingerprinting_in_progress():
            self.finished()
            return
        text, counts = _wait_progress()
        self.status.set(text)
        if counts is None or not counts[1]:
            if not self._spinning:
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
                self._spinning = True
        else:
            if self._spinning:
                self.progress.stop()
                self._spinning = False
            self.progress.configure(mode="determinate", maximum=counts[1], value=counts[0])
        self.after(250, self.update_progress)

    def finished(self):
        if self.start_automatically:
            self.run()
            return
        self.ready = True
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=1, value=1)
        self.status.set("Fingerprints are ready.")
        self.message.configure(text=f"Fingerprinting has finished. Click {self.run_label} to start.")
        theme = gui_theme.THEME
        self.run_button.configure(
            text=self.run_label, bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
            activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
        )
        self.lift()

    def run(self):
        action, owner = self.action, self.owner
        self.close()
        if owner.winfo_exists():
            action()

    def cancel(self):
        self.close()

    def close(self):
        if _waiting["window"] is self:
            _waiting["window"] = None
        self.progress.stop()
        self.destroy()


def after_fingerprinting(owner, title, reason, action, *, run_label=None, start_automatically=True):
    """Run `action` now, or hold it in a waiting window while fingerprinting is still running.

    `reason` is one plain sentence saying why this action waits. Returns True when it ran now.
    """
    if not fingerprinting_in_progress():
        action()
        return True
    previous = _waiting["window"]
    if previous is not None and previous.winfo_exists():
        previous.close()
    _waiting["window"] = FingerprintWait(
        owner, title, reason, action, run_label=run_label or title,
        start_automatically=start_automatically,
    )
    return False


FIND_ALIKE_LABEL = "Find similar…"


def update_find_alike_button(button, paths, busy=False):
    button.configure(
        text=FIND_ALIKE_LABEL,
        state="normal" if len(paths) == 1 and not busy else "disabled",
    )


SOUND_MATCHING_LABELS = (SOUND_MATCHING_LABEL,)


def sound_matching_state(window_open):
    """(button label, progress line or None) for the button that opens the wrong-folder review.

    The label never changes, so the button never resizes; while fingerprinting runs, its
    counts go on their own line.
    """
    job = _job
    if job is not None and job.alive() and not window_open and job.has_work():
        return SOUND_MATCHING_LABEL, f"{job.progress_text()} — runs in the background after Library scans."
    return SOUND_MATCHING_LABEL, None


class SuggestedMovesReview(tk.Toplevel):
    def __init__(self, owner, plan):
        super().__init__(owner)
        theme = gui_theme.THEME
        self.owner = owner
        self.plan = plan
        self.category_changes = sum(bool(item.get("category_tags_to_remove")) for item in plan["items"])
        self.type_changes = sum(
            bool(item.get("type_tags_to_remove")) or (
                bool(plan.get("type_review")) and any(op.action == "remove" for op in item.get("tag_operations", ()))
            )
            for item in plan["items"]
        )
        self.category_approval = tk.BooleanVar(self, value=False)
        self._rows_ready = False
        has_changes = bool(plan["items"])
        self.title(
            "Sounds that need attention" if not has_changes else
            "Review type tags" if plan.get("tag_only") else "Review suggested moves"
        )
        gui_theme.configure_window_owner(self, owner)
        self.configure(bg=theme["bg_dark"])
        self.geometry("900x500")
        self.minsize(660, 400)
        intro = tk.Label(
            self, bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w", justify="left",
            text=(
                "These selected sounds need attention and were not changed. Read the issue for "
                "each sound in the details below. You can close this window and choose other sounds to continue."
                if not has_changes else
                "Check the proposed Live type tags, including any tags to remove. "
                "Approve removal of conflicting tags below when shown. No files will move. Close Live before saving. "
                "You can edit these tags again in Live or the Library."
                if plan.get("tag_only") else
                "Review each destination and the category or Loop / One Shot tags to remove and add. "
                "Approve the tag changes below to continue. Other tags and Favorites stay unchanged. "
                "Automatic tags marked for removal are hidden for that sound, not deleted from Live. "
                "Close Live first. Moves can break project or preset paths. Undo moves in "
                "History / Recovery; Live tag changes stay and can be edited separately."
                if self.category_changes or (self.type_changes and not plan.get("type_review")) else
                "Check the proposed type tags and destinations. Approve removal of conflicting tags "
                "below when shown. Close Live first. Moves can break sample paths in projects or presets. "
                "Undo moves in History / Recovery; Live tag changes stay and can be edited separately."
                if plan.get("type_review") else
                "Check each destination and Live tag. Suggestions can be wrong. Moves can break "
                "sample paths in projects or presets. Close Live before changing tags. Undo moves "
                "in History / Recovery; added Live tags stay and can be edited separately. "
                "Name conflicts get a (duplicate_name) suffix, numbered if needed; both sounds are kept."
            ),
            wraplength=860, font=(FONT, 9),
        )
        intro.pack(fill="x", padx=12, pady=(12, 6))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(200, event.width - 4)))
        footer = tk.Frame(self, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=12, pady=10)
        _button(footer, "Cancel" if has_changes else "Close", self.destroy).pack(side="right")
        action = ("Update tags and move" if self.category_changes or (self.type_changes and not plan.get("type_review")) else
                  "Tag" if plan.get("tag_only") else "Apply to" if plan.get("type_review") else "Move")
        self.apply_button = _button(
            footer, f"{action} {len(plan['items']):,} "
                    f"{'sound' if len(plan['items']) == 1 else 'sounds'}", self.apply,
            primary=True, state="disabled",
        )
        if has_changes:
            self.apply_button.pack(side="right", padx=(0, 6))
        if self.category_changes or self.type_changes:
            self.category_check = tk.Checkbutton(
                self, text=(f"Update category and Loop / One Shot tags ({self.category_changes:,} category, "
                            f"{self.type_changes:,} type changes)"
                            if self.category_changes and self.type_changes else
                            f"Remove conflicting type tags for {self.type_changes:,} "
                            f"{'sound' if self.type_changes == 1 else 'sounds'}"
                            if self.type_changes and plan.get("type_review") else
                            f"Replace conflicting Loop / One Shot tags for {self.type_changes:,} "
                            f"{'sound' if self.type_changes == 1 else 'sounds'}"
                            if self.type_changes else
                            f"Update conflicting category tags for {self.category_changes:,} "
                            f"{'sound' if self.category_changes == 1 else 'sounds'}"),
                variable=self.category_approval, command=self.update_apply_state,
                bg=theme["bg_dark"], fg=theme["fg_light"], selectcolor=theme["bg_field"],
                activebackground=theme["bg_dark"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], anchor="w", justify="left", font=(FONT, 9),
            )
            self.category_check.pack(side="bottom", fill="x", padx=12, pady=(4, 0))
            self.category_check.bind(
                "<Configure>", lambda event: self.category_check.configure(wraplength=max(200, event.width - 30)),
            )
        self.status = tk.StringVar(self)
        status_label = tk.Label(
            self, bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
            textvariable=self.status, wraplength=860,
        )
        status_label.pack(fill="x", padx=12, pady=(0, 4))
        status_label.bind(
            "<Configure>", lambda event: status_label.configure(wraplength=max(200, event.width - 4)),
        )
        body, tree = _table(self, "SuggestedMoves.Treeview", (
            ("sound", "Sound", 180), ("source", "From", 220),
            ("destination", "To", 220), ("tag", "Live tag / issue", 240),
        ))
        self.tree = tree
        details_frame = tk.Frame(self, bg=theme["bg_dark"])
        details_frame.pack(side="bottom", fill="x", padx=12, pady=(4, 0))
        details = tk.Text(
            details_frame, height=5, wrap="word", bg=theme["bg_field"], fg=theme["fg_light"],
            insertbackground=theme["fg_light"], selectbackground=theme["tag_enabled"],
            selectforeground="#101014", relief="flat", font=(FONT, 9),
        )
        self.details = details
        detail_scroll = ttk.Scrollbar(details_frame, orient="vertical", command=details.yview)
        details.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side="right", fill="y")
        details.pack(side="left", fill="both", expand=True)
        details.insert("1.0", "Select a sound to see its full destination or issue.")
        details.configure(state="disabled")
        row_details = {}
        category_rows = []
        row_paths = {}
        def show_details(_event=None):
            selection = tree.selection()
            text = row_details.get(selection[0], "") if selection else ""
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.insert("1.0", text or "Select a sound to see its full destination or issue.")
            details.configure(state="disabled")
        tree.bind("<<TreeviewSelect>>", show_details)
        self.review_filters = TreeReviewFilters(
            self, tree, lambda row: row_paths[row],
            scope_note=("Approval still includes ALL ready sounds, even when filtered out."
                        if has_changes else "Filters change this list only. No sounds will be changed."),
        )
        self.review_filters.pack(fill="x", padx=12)
        body.pack(fill="both", expand=True, padx=12)
        sort_rows = gui_theme.make_table_sortable(tree, row_filter=self.review_filters)
        rows = [(item, True) for item in plan["items"]] + [(item, False) for item in plan["skipped"]]
        def tag_changes(item):
            if item.get("category_tags_to_remove") or item.get("type_tags_to_remove"):
                return "; ".join(
                    ("Remove / hide automatic " if operation.hide_if_missing else
                     "Remove " if operation.action == "remove" else "Add ")
                    + operation.tag.replace("|", " > ")
                    for operation in item["tag_operations"]
                )
            return item["live_tag"] or "No matching Live tag; move only"

        def append_batch(start=0):
            if not self.winfo_exists():
                return
            end = min(start + 100, len(rows))
            for item, ready in rows[start:end]:
                iid = tree.insert("", "end", values=(
                    os.path.basename(item["source"]),
                    _folder_text(item["source"], plan["root"]),
                    os.path.join(_folder_text(item["destination"], plan["root"]),
                                 os.path.basename(item["destination"])) if ready else "Not moving",
                    (("Rename to " + os.path.basename(item["destination"]) + "; "
                      if item.get("renamed") else "")
                     + ("Best guess; check first · " if item.get("tentative") else "")
                     + tag_changes(item)) if ready else
                    item["error"].partition("\n")[0],
                ))
                row_paths[iid] = item["source"]
                row_details[iid] = (
                    (f"Renamed to avoid a conflict: {os.path.basename(item['destination'])}\n"
                     if item.get("renamed") else "")
                    + ("Best guess only; listen and check this category before moving.\n"
                       if item.get("tentative") else "")
                    + f"{item['destination']}\nLive tags: {tag_changes(item)}"
                    + ("\nOther tags and Favorites stay unchanged."
                       if item.get("category_tags_to_remove") or item.get("type_tags_to_remove") else "")
                    if ready else item["error"]
                )
                if ready and (item.get("category_tags_to_remove") or item.get("type_tags_to_remove")):
                    category_rows.append(iid)
            if end < len(rows):
                self.status.set(f"Preparing review: {end:,} of {len(rows):,} sounds.")
                self.after(1, lambda: append_batch(end))
                return
            sort_rows()
            renamed = sum(bool(item.get("renamed")) for item in plan["items"])
            if not has_changes:
                self.status.set(
                    f"{len(plan['skipped']):,} "
                    f"{'sound needs' if len(plan['skipped']) == 1 else 'sounds need'} attention. "
                    "No sounds will move or receive tags."
                )
            elif plan.get("type_review"):
                moving = sum(os.path.normcase(item["source"]) != os.path.normcase(item["destination"])
                             for item in plan["items"])
                self.status.set(f"{len(plan['items']):,} ready: {moving:,} will move and "
                                f"{len(plan['items']) - moving:,} will only receive tags; "
                                f"{len(plan['skipped']):,} need attention and will stay put.")
            else:
                tentative = sum(bool(item.get("tentative")) for item in plan["items"])
                self.status.set(f"{len(plan['items']):,} ready; {tentative:,} are best guesses to check; "
                                f"{renamed:,} renamed to keep both sounds; "
                                f"{len(plan['skipped']):,} need attention and will stay put.")
            self._rows_ready = True
            self.update_apply_state()
            if (not plan["items"] or self.category_changes or self.type_changes) and tree.get_children():
                visible_categories = [row for row in category_rows if row in tree.get_children()]
                first = visible_categories[0] if visible_categories else tree.get_children()[0]
                tree.selection_set(first)
                tree.focus(first)
                tree.see(first)
                show_details()
        append_batch()
        gui_theme.center_window(self, owner)
        if has_changes:
            self.grab_set()

    def update_apply_state(self):
        enabled = (self._rows_ready and bool(self.plan["items"])
                   and (not (self.category_changes or self.type_changes) or self.category_approval.get()))
        self.apply_button.configure(state="normal" if enabled else "disabled")

    def apply(self):
        if not self._rows_ready or not self.plan["items"]:
            self.status.set("Wait for the preview to finish. Only ready sounds can be changed.")
            return
        if (self.category_changes or self.type_changes) and not self.category_approval.get():
            self.status.set("Review the tag changes, then approve removal of conflicting tags below.")
            return
        plan = self.plan
        if self.category_changes:
            plan = {**plan, "category_tag_changes_approved": True}
        if any(item.get("type_tags_to_remove") for item in plan["items"]):
            plan = {**plan, "type_tag_changes_approved": True}
        self.destroy()
        self.owner.apply_moves(plan)


def open_placement_review(browser, *, type_review=False):
    attribute = "_type_review_window" if type_review else "_listening_window"
    window = getattr(browser, attribute, None)
    if isinstance(window, tk.Toplevel) and window.winfo_exists():
        window.deiconify()
        window.lift()
    else:
        window = ListeningWindow(browser, type_review=type_review)
        setattr(browser, attribute, window)
    return window


class ListeningWindow(_SoundTableWindow):
    """Review sounds that sound like another folder; fingerprinting itself runs after Library scans."""

    def __init__(self, browser, *, type_review=False, paths=None, parent=None, on_moved=None):
        self.type_review = type_review
        self.review_paths = tuple(paths) if paths is not None else None
        self.on_moved = on_moved
        self.checked_paths = set()
        self.review_only = True
        self.scope_button = None
        super().__init__(browser, "Review Loop / One Shot tags" if type_review else
                         "Review sound categories", "940x600", (660, 460), parent=parent)
        theme = gui_theme.THEME
        self.workspace_switch = None
        if self.review_paths is None:
            min_height = min(
                max(500, round(320 * float(self.tk.call("tk", "scaling")))),
                max(500, self.winfo_screenheight() - 100),
            )
            self.minsize(660, min_height)
            navigation = tk.Frame(self, bg=theme["bg_dark"])
            navigation.pack(fill="x", padx=12, pady=(4, 0))
            tk.Label(
                navigation, text="Review:", bg=theme["bg_dark"], fg=theme["fg_light"],
            ).pack(side="left", padx=(0, 6))
            tk.Label(
                navigation, text="Loop / One Shot" if type_review else "Categories",
                bg=theme["tag_enabled"], fg=theme["bg_dark"], padx=8, pady=3,
            ).pack(side="left", padx=(0, 4))
            self.workspace_switch = _button(
                navigation, "Categories…" if type_review else "Loop / One Shot…",
                self.switch_review,
            )
            self.workspace_switch.pack(side="left")
        intro = tk.Label(
            self,
            text=("Suggestions use audio, not filenames. Sustained, ambiguous, silent and "
                 "over-32-second sounds stay unchanged. No audio leaves this computer."
                 if type_review else
                 "Review the selected sounds. Right-click to edit Live tags; Move samples "
                 "previews suggested destinations. Nothing changes until you approve."
                 if self.review_paths is not None else
                 "Start with Needs review folders and saved uncertain placements in other folders. "
                 "Best guesses are uncertain: listen and check similar samples before choosing a category "
                 "or moving. Comparisons use starter sounds and explicit Live-tagged examples, "
                 "not automatically filled folders. You can also check the whole library."),
            bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w", justify="left", wraplength=880,
            font=(FONT, 10),
        )
        intro.pack(fill="x", padx=12, pady=(12, 6))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(240, event.width - 4)))

        steps = tk.Frame(self, bg=theme["bg_panel"])
        steps.pack(fill="x", padx=12, pady=(0, 8))
        self.status = tk.StringVar(self, value="")
        self.status_label = tk.Label(
            steps, textvariable=self.status, bg=theme["bg_panel"], fg=theme["fg_light"],
            anchor="w", justify="left", wraplength=560, font=(FONT, 9),
        )
        self.status_label.pack(side="left", fill="x", expand=True, padx=10, pady=8)
        self.status_label.bind(
            "<Configure>", lambda event: self.status_label.configure(wraplength=max(200, event.width - 4)))
        self.stop_button = _button(steps, "Stop", self.stop)
        self.action_button = _button(steps, "", self.run_action, primary=True)
        self.progress = ttk.Progressbar(
            self, mode="determinate", style=gui_theme.green_progress_style(self), maximum=1,
        )

        footer = tk.Frame(self, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=12, pady=12)
        heading_row = tk.Frame(self, bg=theme["bg_dark"])
        heading_row.pack(fill="x", padx=12)
        self.heading = tk.Label(
            heading_row, text="Suggested type tags" if type_review else
            "Selected sounds" if self.review_paths is not None else "Samples needing placement review",
            bg=theme["bg_dark"],
            fg=theme["accent_neon"], anchor="w", font=(FONT, 10, "bold"),
        )
        self.help = tk.Label(
            self,
            text=("Click a sound to listen; check sounds to change. Tag only saves Live Type tags "
                 "without moving files; Tag and move also previews destinations. Saving checks Live tag files. "
                 "Organize follows explicit Type tags; Live catalog includes automatic tags. "
                 "Click column titles to sort."
                 if type_review else
                 "Right-click to edit Live tags without moving files; then Organize to use your choices. "
                 "Move samples reviews suggested destinations. Find similar uses the first selected sound. "
                 "Match is sound similarity, not category accuracy. "
                 "Click a column title to sort."),
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left", wraplength=880,
            font=(FONT, 9),
        )
        self.help.pack(fill="x", padx=12, pady=(0, 6))
        self._category_help_text = self.help.cget("text")
        self.help.bind("<Configure>", lambda event: self.help.configure(wraplength=max(240, event.width - 4)))
        columns = (
            ("sound", "Sound", 260), ("now", "Current type" if type_review else "Current folder", 200),
            ("like", "Suggested", 140 if type_review else 190),
            ("sure", "Reason" if type_review else "Match", 260 if type_review else 80),
        )
        if type_review:
            columns = (("checked", "Check", 70),) + columns
        body, self.tree = _table(self, "Listening.Treeview", columns)
        self.add_select_all(heading_row)
        if type_review:
            self.tree.column("checked", width=70, minwidth=70, stretch=False, anchor="center")
            self.check_shown_button = _button(heading_row, "Check shown", self.check_shown)
            self.check_shown_button.pack(side="right", padx=(0, 6))
            self.clear_checks_button = _button(heading_row, "Clear checks", self.clear_checks)
            self.clear_checks_button.pack(side="right", padx=(0, 6))
            self.tree.bind("<Button-1>", self.toggle_check)
            self.tree.bind("<space>", self.check_selected)
        if not type_review:
            self.scope_button = _button(heading_row, "Review whole library", self.change_scope)
            self.scope_button.pack(side="right", padx=(0, 8))
        self.heading.pack(side="left", fill="x", expand=True)
        self.review_filters = TreeReviewFilters(self, self.tree, lambda row: self.paths[row])
        self.review_filters.pack(fill="x", padx=12)
        if type_review:
            self.check_status = tk.StringVar(self, value="0 checked for changes.")
            check_label = tk.Label(
                self, textvariable=self.check_status, bg=theme["bg_dark"], fg=theme["fg_muted"],
                anchor="w", justify="left", font=(FONT, 9),
            )
            check_label.pack(fill="x", padx=12, pady=(0, 4))
            check_label.bind("<Configure>", lambda event: check_label.configure(wraplength=max(1, event.width)))
        body.pack(fill="both", expand=True, padx=12)
        self.sort_rows = gui_theme.make_table_sortable(
            self.tree, keys={} if type_review else {"sure": _percent_key}, marks=self.mark_rank,
            on_sorted=self.type_sort_changed if type_review else None, row_filter=self.review_filters)
        self.tree.bind("<Double-1>", self.play_row)
        self.tree.bind("<Return>", self.play)
        self.tree.bind("<<TreeviewSelect>>", self.selection_changed)
        self.tree.bind("<ButtonRelease-1>", self.release_row)
        self.bind_sound_actions()

        self.waveform = WaveformPreview(self, on_seek=self.seek_waveform)
        self.waveform.canvas.pack(side="bottom", fill="x", padx=12, pady=(4, 0), before=body)
        playback_footer = footer
        changes_footer = footer
        if type_review:
            playback_footer = tk.Frame(footer, bg=theme["bg_dark"])
            playback_footer.pack(fill="x")
            changes_footer = tk.Frame(footer, bg=theme["bg_dark"])
            changes_footer.pack(fill="x", pady=(6, 0))
        self.play_button = _button(playback_footer, "Play sound", self.play)
        self.play_button.pack(side="left")
        self.play_stop_button = _button(playback_footer, f"{gui_theme.STOP_SYMBOL} Stop", self.stop_playback)
        self.play_stop_button.pack(side="left", padx=(6, 0))
        self.move_button = _button(changes_footer, "Tag and move…" if type_review else "Move samples…",
                                   self.review_moves, primary=True)
        self.move_button.pack(side="left", padx=(6, 0))
        if type_review:
            self.tag_button = _button(changes_footer, "Tag only…", self.tag_selected)
            self.tag_button.pack(side="left", padx=(6, 0))
        self.like_button = _button(playback_footer, FIND_ALIKE_LABEL, self.sounds_like_this)
        self.like_button.pack(side="left", padx=(6, 0))
        self.close_button = _button(changes_footer, "Close", self.close)
        self.close_button.pack(side="right")
        self.items = {}
        self.action = None
        self.counts = None
        self.job = None
        self.listen_summary = ""
        self._moving = False
        self._move_preview_open = False
        self._library_monitor = _LibraryChangeMonitor(
            self, lambda: tuple(self.paths.values()),
            lambda: self.running or self._move_preview_open or getattr(self, "_quarantine_pending", False),
            self._reconcile_library, library_root=self.library_root,
        )
        job = _job
        if not type_review and self.review_paths is None and job is not None and job.alive():
            self.adopt(job)
        else:
            self.refresh_state(review=True)
        self.after(1000, self._notice_new_work)
        gui_theme.keep_table_visible(self, self.tree)
        gui_theme.center_window(self, parent or browser)

    def toggle_check(self, event):
        if self.running or self._move_preview_open:
            return
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        row = self.tree.identify_row(event.y)
        if row in self.paths:
            path = self.paths[row]
            if path in self.checked_paths:
                self.checked_paths.remove(path)
            else:
                self.checked_paths.add(path)
            self.update_checks()
            return "break"

    def check_selected(self, _event=None):
        if not self.running and not self._move_preview_open:
            paths = set(self.selected_paths())
            if paths <= self.checked_paths:
                self.checked_paths.difference_update(paths)
            else:
                self.checked_paths.update(paths)
            self.update_checks()
        return "break"

    def check_shown(self):
        if not self.running and not self._move_preview_open:
            self.checked_paths.update(self.paths[row] for row in self.tree.get_children())
            self.update_checks()

    def clear_checks(self):
        if not self.running and not self._move_preview_open:
            self.checked_paths.clear()
            self.update_checks()

    def update_checks(self):
        for row, path in self.paths.items():
            self.tree.set(row, "checked", "[x]" if path in self.checked_paths else "[ ]")
        self.update_buttons()

    def play_row(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region == "heading":
            command = self.tree.heading(self.tree.identify_column(event.x), "command")
            if command:
                self.tree.tk.call(command)
            return "break"
        if region not in {"tree", "cell"}:
            return
        if self.type_review and self.tree.identify_column(event.x) == "#1":
            return "break"
        return self.play(event)

    def release_row(self, event):
        if self.tree.identify_region(event.x, event.y) not in {"tree", "cell"}:
            return
        if (self.type_review and self.tree.identify_column(event.x) == "#1"
                and self.tree.identify_row(event.y) in self.paths):
            return "break"
        return self.selection_clicked(event)

    def _reconcile_library(self, states):
        if os.path.normcase(os.path.abspath(gui_theme.USER_LIBRARY_PATH)) != os.path.normcase(
                os.path.abspath(self.library_root)):
            return
        missing = {path for path, (state, _identity) in states.items() if state == "missing"}
        removed = [iid for iid, path in self.paths.items() if path in missing]
        if not removed:
            return
        self.review_filters.restore()
        for iid in removed:
            self.tree.delete(iid)
            self.checked_paths.discard(self.paths.pop(iid, None))
            self.items.pop(iid, None)
        self.review_filters.apply()
        if not self.tree.selection() and not self.review_filters.hidden_selection and self.tree.get_children():
            first = self.tree.get_children()[0]
            self._quiet_selection = (first,)
            self.tree.selection_set(first)
        self.waveform.select(self.selected_paths())
        self.update_buttons()
        self.status.set(f"{len(removed):,} sound(s) no longer at their previous locations. "
                        "Unverifiable sounds remain in the review.")

    def adopt(self, job):
        """Follow background fingerprinting (or the model download) until it finishes, then review."""
        self.job = job
        self.set_running(True, determinate=job.counts() is not None or job.kind == "download")
        self.stop_button.configure(text="Stop fingerprinting" if job.kind == "listen" else "Stop download")
        self._follow_job()

    def _notice_new_work(self):
        if not self.winfo_exists():
            return
        job = _job
        if (not self.type_review and self.review_paths is None and not self.running and not self.items
                and job is not None
                and job.alive() and job is not self.job):
            self.adopt(job)
        self.after(1000, self._notice_new_work)

    def _follow_job(self):
        if not self.winfo_exists() or self.job is None:
            return
        job = self.job
        if job.alive():
            self._show_job(job)
            self.after(250, self._follow_job)
            return
        self.job = None
        line, _action, _busy = fingerprint_summary()
        self.listen_summary = line or ""
        self.set_running(False)
        self.refresh_state(review=True)

    def _show_job(self, job):
        if job.stop_event.is_set():
            self.stop_button.configure(state="disabled", text="Stopping…")
        if job.kind == "download":
            done, total = job.last or (0, sound_match.MODEL_SIZE)
            self.progress.configure(mode="determinate", maximum=max(1, total), value=done)
            self.status.set(f"Downloading the audio analysis model (one time)… {done / 1048576:.1f} of "
                            f"{max(total, 1) / 1048576:.1f} MB")
            return
        counts = job.counts()
        if counts is None:
            if self.progress.cget("mode") != "indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start(40)
            self.status.set("Checking for new or changed sounds to fingerprint…")
            return
        if self.progress.cget("mode") != "determinate":
            self.progress.stop()
            self.progress.configure(mode="determinate")
        overall, library = counts
        self.progress.configure(maximum=max(1, library), value=overall)
        done, total, info = job.last
        text = f"{job.progress_text()} sounds"
        elapsed = time.monotonic() - job.started
        if 20 <= done < total:
            minutes = max(1, round(elapsed / done * (total - done) / 60))
            text += f", about {minutes:,} min left"
        if info["unreadable"]:
            text += f" · {info['unreadable']:,} couldn't be read"
        self.status.set(text + ". The list below fills in when it finishes. You can close this window; "
                        "fingerprinting carries on in the background and the Library tab shows how far "
                        "it has got.")

    def type_sort_changed(self, column, reverse):
        if self.running:
            return
        self.tree.yview_moveto(0)
        rows = self.tree.get_children()
        if column == "#0":
            text = f"Sorted by Favorite and fingerprint marks: marked sounds {'last' if reverse else 'first'}."
        else:
            title = {"checked": "checked sounds", "sound": "Sound", "now": "Current type",
                     "like": "Suggested", "sure": "Reason"}[column]
            text = f"Sorted by {title}: {'Z to A' if reverse else 'A to Z'}."
            if len(rows) > 1:
                first = self.tree.set(rows[0], column)
                if all(self.tree.set(row, column) == first for row in rows[1:]):
                    text += f" All {len(rows):,} suggestions have the same value: {first}."
        self.status.set(text)

    def update_buttons(self):
        state = "normal" if self.tree.selection() and not self.running else "disabled"
        for button in (self.play_button, self.move_button, self.like_button):
            button.configure(state=state)
        if self.type_review:
            count = len(self.checked_paths.intersection(self.paths.values()))
            enabled = not self.running and not self._move_preview_open
            for button in (self.move_button, self.tag_button):
                button.configure(state="normal" if count and enabled else "disabled")
            self.check_shown_button.configure(
                state="normal" if self.tree.get_children() and enabled else "disabled")
            self.clear_checks_button.configure(state="normal" if self.checked_paths and enabled else "disabled")
            self.check_status.set(
                f"{count:,} checked for changes. Both tag actions include checked sounds hidden by filters."
            )
        if not self.type_review and not any(
                self.items[iid]["sounds_like"] is not None
                for iid in self.tree.selection() if iid in self.items):
            self.move_button.configure(state="disabled")
        if self.scope_button is not None:
            self.scope_button.configure(state="disabled" if self.running else "normal")
        if self.workspace_switch is not None:
            self.workspace_switch.configure(
                state="disabled" if self.running or self._move_preview_open
                or getattr(self, "_quarantine_pending", False) else "normal"
            )
        self.select_all_button.configure(
            state="normal" if self.tree.get_children() and not self.running else "disabled"
        )

    def switch_review(self):
        if self.running or self._move_preview_open or getattr(self, "_quarantine_pending", False):
            return
        if os.path.normcase(os.path.abspath(self.library_root)) != os.path.normcase(
            os.path.abspath(gui_theme.USER_LIBRARY_PATH)
        ):
            messagebox.showwarning(
                "Review sounds", "The active library changed. Return to the original library first.",
                parent=self,
            )
            return
        attribute = "_type_review_window" if self.type_review else "_listening_window"
        setattr(self.browser, attribute, self)
        other_attribute = "_listening_window" if self.type_review else "_type_review_window"
        previous = getattr(self.browser, other_attribute, None)
        if (isinstance(previous, tk.Toplevel) and previous.winfo_exists()
                and os.path.normcase(os.path.abspath(previous.library_root)) != os.path.normcase(
                    os.path.abspath(self.library_root)
                )):
            messagebox.showwarning(
                "Review sounds", "The other review belongs to a different library. "
                "Return to that library to finish it first.", parent=self,
            )
            return
        self.stop_playback()
        other = open_placement_review(self.browser, type_review=not self.type_review)
        gui_theme.center_window(other, self)
        self.withdraw()

    def change_scope(self):
        if self.running:
            return
        if self.review_paths is not None:
            self.review_paths = None
            self.review_only = False
        else:
            self.review_only = not self.review_only
        self.scope_button.configure(
            text="Review whole library" if self.review_only else "Review uncertain placements")
        self.heading.configure(
            text="Samples needing placement review" if self.review_only else "Suggested category changes")
        self.stop_playback()
        self.refresh_state(review=True)

    def selection_changed(self, event=None):
        super().selection_changed(event)
        if not self.type_review:
            self.help.configure(text=self._category_help_text)
        if not self._moving:
            self.update_buttons()
        if self.type_review and not self.running and len(self.tree.selection()) == 1:
            item = self.items.get(self.tree.selection()[0])
            if item:
                summary = getattr(self, "_type_summary_text", "")
                detail = f"{item['current']} → {item['kind']}: {item['reason']}. Listen before approving."
                self.status.set(f"{summary}\n{detail}" if summary else detail)
        elif not self.type_review and not self.running and len(self.tree.selection()) == 1:
            item = self.items.get(self.tree.selection()[0])
            if item and item.get("tentative"):
                caution = (" The starter and tagged examples disagree." if item.get("references_disagree") else "")
                self.status.set(f"Best guess: {item['sounds_like']} · based on {item['guess_basis']}.{caution} "
                                "Listen or find similar samples before approving.")
            elif item and item["sounds_like"] is not None:
                self.help.configure(
                    text=self._category_help_text
                    + f"\nSelected match: {item['confidence']:.0%} · "
                    f"based on {item.get('match_basis', 'reference sounds')}. Listen before approving."
                )

    def set_running(self, running, *, determinate=True):
        self.running = running
        self.review_filters.set_enabled(not running)
        if running:
            self.auto_play.update((), True)
            self.action_button.pack_forget()
            self.stop_button.configure(state="normal", text="Stop")
            self.stop_button.pack(side="right", padx=(4, 10), pady=8)
            self.progress.configure(mode="determinate" if determinate else "indeterminate", value=0)
            self.progress.pack(fill="x", padx=12, pady=(0, 8), after=self.status_label.master)
            if not determinate:
                self.progress.start(40)
        else:
            self.progress.stop()
            self.progress.pack_forget()
            self.stop_button.pack_forget()
        self.update_buttons()

    def _show_action(self, action):
        self.action = action
        label = FINGERPRINT_ACTIONS.get(action) if action not in {None, "running", "downloading"} else None
        if label is None:
            self.action_button.pack_forget()
            return
        self.action_button.configure(text=label, state="normal")
        if not self.action_button.winfo_manager():
            self.action_button.pack(side="right", padx=(4, 10), pady=8)

    def refresh_state(self, *, review=False):
        if self.type_review:
            self._show_action(None)
            if review:
                self.start_review()
            return
        problem = sound_match.runtime_problem()
        if problem:
            self._show_action(None)
            self.status.set(problem)
            return
        line, action, _busy = fingerprint_summary()
        has_fingerprints = os.path.exists(sound_match.database_path())
        if not has_fingerprints and action is None:
            action = "idle"
        self._show_action(action)
        if not has_fingerprints:
            self.status.set(" ".join(part for part in (
                "No sounds are fingerprinted yet. Fingerprinting starts by itself after each "
                "Library scan.", line or "") if part))
            return
        if review:
            self.start_review()
        elif line:
            self.status.set(line)

    def _counts_note(self):
        if self.counts is None or self.counts[0] >= self.counts[1]:
            return ""
        done, total = self.counts
        return f"{done:,} of {total:,} sounds have been checked so far."

    def run_action(self):
        action = self.action
        if action is None:
            return
        fingerprint_action(self, action)
        job = _job
        if job is not None and job.alive():
            self.adopt(job)
        else:
            self.refresh_state()

    def stop(self):
        self.stop_button.configure(state="disabled", text="Stopping…")
        if self.job is not None:
            pause_automatic()
            self.status.set(self.status.get() + " Stopping after the current sounds; finished "
                            "fingerprints are kept.")
            return
        self.stop_event.set()
        if self._moving:
            self.status.set("Stopping after the current sound and tag are safely finished.")
        elif self.type_review:
            self.status.set("Stopping after the current audio or Live-tag read."
                            " No tags or files will change.")

    def start_review(self):
        self.results = queue.Queue()
        self.stop_event = threading.Event()
        self.set_running(True, determinate=False)
        self.stop_button.configure(text="Stop checking" if self.type_review else "Stop comparing")
        self.status.set("Preparing Loop / One Shot suggestions. No tags or files will change."
                        if self.type_review else "Checking selected sounds. No tags or files will change."
                        if self.review_paths is not None else "Comparing your sounds with how they're filed…"
                        if not self.review_only else "Checking unresolved and uncertain placements…")
        root = self.library_root
        paths = self.review_paths

        def work():
            if self.type_review:
                self.results.put(("reviewed", sample_types.review(
                    root, cancel=self.stop_event.is_set,
                    progress=lambda kind, done, total: self.results.put(
                        ("compare_progress", (kind, done, total))),
                )))
                return
            self.results.put(("counts", sound_match.listening_counts(root)))
            self.results.put(("reviewed", sound_match.review(
                root, cancel=self.stop_event.is_set,
                review_only=self.review_only, paths=paths,
                progress=lambda kind, done, total: self.results.put(
                    ("compare_progress", (kind, done, total))
                ),
            )))
        if not self.start(work, self.handle, library_job="checking sound types" if self.type_review else None):
            self.set_running(False)
            self.status.set("Could not start the audio check.")

    def handle(self, kind, value):
        if kind == "counts":
            self.counts = value
        elif kind == "compare_progress":
            sound_kind, done, total = value
            if sound_kind == "type_tags":
                self.progress.configure(mode="indeterminate")
                self.progress.start(80)
                self.status.set("Reading current Live tags before checking audio."
                                "\nNo tags or files are being changed.")
                return
            if self.progress.cget("mode") != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(maximum=max(1, total), value=done)
            label = "audio types" if self.type_review else "loops" if sound_kind == sound_match.LOOP else "one-shots"
            self.status.set(f"Checking {label}: {done:,} of {total:,} sounds."
                            "\nNo tags or files are being changed.")
        elif kind == "reviewed":
            self.show_review(value)
        elif kind == "move_progress":
            phase, done, total, name = value
            if self.progress.cget("mode") != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(maximum=max(1, total), value=done)
            self.status.set(f"{phase}: {done:,} of {total:,} sounds · {name}"
                            + ("\nPreview only: no tags or files have changed." if not self._moving else ""))
        elif kind == "move_plan":
            self._move_preview_open = True
            self.set_running(False)
            if value["items"]:
                self.status.set("Preview ready. Review the proposed tags"
                                + ("; no files will move." if value.get("tag_only") else " and folder moves.")
                                + " Nothing has changed yet. Approve or cancel in the preview.")
            else:
                self.status.set(
                    "None of the selected sounds can be changed. Nothing was changed. "
                    "Read the issues or choose other sounds to continue."
                )
            try:
                preview = SuggestedMovesReview(self, value)
                def preview_closed(event):
                    if event.widget is preview:
                        self._move_preview_open = False
                        if self.winfo_exists() and self.tree.winfo_exists():
                            self.update_buttons()
                preview.bind("<Destroy>", preview_closed, add="+")
            except Exception:
                self._move_preview_open = False
                raise
        elif kind == "move_completed":
            source, destination = value
            self._completed_changes.append((source, destination))
            iid = self._moving_rows.pop(source, None)
            if iid is not None and iid in self.paths:
                self.tree.delete(iid)
                self.checked_paths.discard(source)
                self.paths.pop(iid)
                self.items.pop(iid)
                if not getattr(self, "_move_refresh_pending", False):
                    self._move_refresh_pending = True
                    self.after_idle(self._refresh_completed_rows)
        elif kind == "moves_done":
            self._quiet_selection = tuple(self.tree.selection())
            self._moving = False
            self.set_running(False)
            self.finish_moves(value)
        elif kind in {"stopped", "failed"}:
            was_moving = self._moving
            completed = getattr(self, "_completed_changes", ()) if was_moving else ()
            if was_moving:
                self.browser.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
                fingerprint_automatically(self.browser.winfo_toplevel())
                moved = tuple(source for source, destination in completed
                              if os.path.normcase(source) != os.path.normcase(destination))
                if moved and self.on_moved is not None:
                    self.on_moved(moved)
                self.review_filters.apply()
            self._quiet_selection = tuple(self.tree.selection())
            self._moving = False
            self.set_running(False)
            self.waveform.select(self.selected_paths())
            if kind == "failed":
                self.status.set(f"That didn't finish: {value}"
                                + (" Some changes may have been applied; check History / Recovery."
                                   if was_moving else ""))
                messagebox.showerror(self.title(), str(value), parent=self)
            else:
                self.status.set("Stopped; completed changes remain applied. Check History / Recovery."
                                if was_moving else
                                "Stopped checking. No tags or files were changed; results remain available.")

    def _refresh_completed_rows(self):
        self._move_refresh_pending = False
        if self.winfo_exists():
            self.review_filters.apply()
            self.update_buttons()

    def review_moves(self):
        self._review_choices(tag_only=False)

    def _review_choices(self, *, tag_only):
        if self.type_review:
            chosen = [dict(item) for item in self.items.values() if item["path"] in self.checked_paths]
        else:
            chosen = [
                dict(self.items[iid]) for iid in self.tree.selection() if iid in self.items]
        if not chosen or self.running:
            return
        self.results = queue.Queue()
        self.stop_event = threading.Event()
        self.set_running(True, determinate=False)
        self.stop_button.configure(text="Cancel preview")
        phase = ("Preparing tag preview" if tag_only else "Preparing tag-and-move preview"
                 if self.type_review else "Preparing move preview")
        self.status.set(f"{phase}… No tags or files have changed.")
        def progress(done, total, name):
            self.results.put(("move_progress", (phase, done, total, name)))
        def work():
            plan = (
                sample_types.plan_choices(chosen, self.library_root, tag_only=tag_only,
                    cancel=self.stop_event.is_set, progress=progress)
                if self.type_review else sound_match.plan_suggested_moves(
                    chosen, self.library_root, cancel=self.stop_event.is_set, progress=progress)
            )
            self.results.put(("move_plan", plan))
        if not self.start(work, self.handle, library_job="reviewing suggested moves"):
            self.set_running(False)
            self.status.set("Could not start reviewing moves.")

    def apply_moves(self, plan):
        if os.path.normcase(os.path.abspath(gui_theme.USER_LIBRARY_PATH)) != os.path.normcase(plan["root"]):
            messagebox.showwarning(self.title(), "The active library changed. Reopen this review.", parent=self)
            return
        self.results = queue.Queue()
        self.stop_event = threading.Event()
        self._moving = True
        self._moving_rows = {path: iid for iid, path in self.paths.items()}
        self._completed_changes = []
        self.set_running(True, determinate=False)
        self.waveform.select([])
        tag_only = plan.get("tag_only", False)
        self.stop_button.configure(text="Stop saving" if tag_only else
                                   "Stop changes" if plan.get("type_review") else "Stop moves")
        self.status.set("Saving reviewed type tags… Stop finishes the current sound safely."
                        if tag_only else "Saving tags and moving reviewed sounds… "
                        "Stop finishes the current sound safely." if plan.get("type_review") else
                        "Moving reviewed sounds… Stop finishes the current sound safely.")
        def progress(done, total, name):
            if plan.get("type_review"):
                item = plan["items"][done]
                phase = ("Saving tags (no move)" if os.path.normcase(item["source"])
                         == os.path.normcase(item["destination"]) else "Moving and saving tags")
            else:
                phase = "Moving"
            self.results.put(("move_progress", (phase, done, total, name)))
        def work():
            apply = sample_types.apply_choices if plan.get("type_review") else sound_match.apply_suggested_moves
            result = apply(
                plan, cancel=self.stop_event.is_set, progress=progress,
                completed=lambda source, destination: self.results.put(
                    ("move_completed", (source, destination))
                ),
            )
            self.results.put(("moves_done", result))
        if not self.start(work, self.handle, library_job="moving suggested sounds"):
            self._moving = False
            self.set_running(False)
            self.waveform.select(self.selected_paths())
            self.status.set("Could not start moving sounds.")

    def finish_moves(self, result):
        failed_tags = {entry["source"]: entry for entry in result["tag_failed"]}
        moved = {entry["source"]: entry["destination"] for entry in result["moved"]}
        tagged = {entry["source"] for entry in result.get("tagged", ())}
        uncertain = {entry["source"]: entry["destination"] for entry in result["failed"]
                     if entry.get("uncertain") and not os.path.exists(entry["source"])
                     and os.path.exists(entry["destination"])}
        needs_recovery = any(entry.get("uncertain") for entry in result["failed"])
        for iid, path in list(self.paths.items()):
            if path in uncertain:
                self.paths[iid] = uncertain[path]
                self.items[iid]["path"] = uncertain[path]
                if path in self.checked_paths:
                    self.checked_paths.remove(path)
                    self.checked_paths.add(uncertain[path])
                self.tree.set(iid, "now", _folder_text(uncertain[path], self.library_root))
                continue
            if path not in moved and path not in tagged:
                continue
            if path in failed_tags:
                destination = moved[path]
                self.paths[iid] = destination
                self.items[iid]["path"] = destination
                if path in self.checked_paths:
                    self.checked_paths.remove(path)
                    self.checked_paths.add(destination)
                self.tree.set(iid, "now", _folder_text(destination, self.library_root))
            else:
                self.tree.delete(iid)
                self.checked_paths.discard(path)
                self.paths.pop(iid)
                self.items.pop(iid)
        self.review_filters.apply()
        self._quiet_selection = tuple(self.tree.selection())
        self.waveform.select(self.selected_paths())
        self.update_buttons()
        if moved or tagged or needs_recovery:
            self.browser.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
            fingerprint_automatically(self.browser.winfo_toplevel())
        if moved and self.on_moved is not None:
            self.on_moved(tuple(moved))
        text = f"Moved {len(moved):,} sounds."
        if self.type_review:
            text = f"Saved type tags for {len(tagged) + len(moved) - len(failed_tags):,} sounds; moved {len(moved):,}."
        if moved:
            text += " Undo moves in History / Recovery; Live tags stay as saved."
        if result["cancelled"]:
            text += " Stopped; unstarted sounds remain in the list."
        elif result["interrupted"]:
            text += " Stopped because a sound needs attention; unstarted sounds remain in the list."
        issues = result["failed"] + result["tag_failed"]
        if issues:
            text += f" {len(issues):,} need attention and remain in the list."
        self.status.set(text)
        if issues:
            details = "\n".join(f"{os.path.basename(row['source'])}: {row['error']}" for row in issues[:20])
            messagebox.showwarning(self.title(), text + "\n\n" + details, parent=self)
        else:
            messagebox.showinfo(self.title(), text, parent=self)

    def show_review(self, summary):
        if summary.get("cancelled") and self.items:
            self.set_running(False)
            self.status.set("Stopped checking. Previous suggestions remain available; no files or tags changed.")
            return
        previous = list(self.items.values())
        selected_paths = {self.paths[iid] for iid in
                          set(self.tree.selection()) | self.review_filters.hidden_selection
                          if iid in self.paths}
        if self.type_review:
            self.stop_event.clear()
        self.review_filters.reset()
        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        self.items.clear()
        self.load_marks(summary["items"] + previous)
        items = summary["items"]
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=max(1, len(items)), value=0)

        def insert_item(iid, item):
            values = (
                os.path.basename(item["path"]),
                sample_types.current_type_label(item) if self.type_review else
                _folder_text(item["path"], self.library_root),
                item["kind"] if self.type_review else (
                    f"{item['sounds_like']} (best guess)" if item.get("tentative")
                    else item["sounds_like"] or "Choose a category"),
                item["reason"] if self.type_review else
                ("Disagree" if item.get("references_disagree") else "Check first"
                 if item.get("tentative") else
                 f"{item['confidence']:.0%}" if item["sounds_like"] is not None else "--"),
            )
            if self.type_review:
                values = ("[x]" if item["path"] in self.checked_paths else "[ ]",) + values
            self.tree.insert("", "end", iid=iid, values=values, **self.mark(item["path"]))
            self.paths[iid] = item["path"]
            self.items[iid] = item

        def finish_render(stopped, count):
            self.sort_rows()
            visible = set(self.tree.get_children())
            selected = tuple(iid for iid, path in self.paths.items()
                             if path in selected_paths and iid in visible)
            self.review_filters.hidden_selection.update(
                iid for iid, path in self.paths.items() if path in selected_paths and iid not in visible
            )
            if not selected and self.tree.get_children():
                selected = (self.tree.get_children()[0],)
            if selected:
                self._quiet_selection = selected
                self.tree.selection_set(selected)
            self.waveform.select(self.selected_paths())
            self.set_running(False)
            self.refresh_state()
            if stopped:
                self.status.set(f"Stopped preparing results. {count:,} new suggestions are shown; "
                                "previous suggestions remain available; nothing was changed.")
            else:
                self.show_review_status(summary)

        def restore_previous(rows, start, count):
            if not self.winfo_exists():
                return
            end = min(start + 100, len(rows))
            for index in range(start, end):
                insert_item(f"previous-{index}", rows[index])
            if end < len(rows):
                self.after(1, lambda: restore_previous(rows, end, count))
            else:
                finish_render(True, count)

        def append_batch(start=0):
            if not self.winfo_exists():
                return
            end = min(start + 100, len(items))
            if self.stop_event.is_set():
                end = start
            for index in range(start, end):
                insert_item(str(index), items[index])
            self.progress.configure(value=end)
            self.status.set(f"Preparing results: {end:,} of {len(items):,} sounds.")
            if end < len(items) and not self.stop_event.is_set():
                self.after(1, lambda: append_batch(end))
                return
            stopped = self.stop_event.is_set()
            if stopped:
                shown = set(self.paths.values())
                missing = [item for item in previous if item["path"] not in shown]
                self.stop_button.configure(state="disabled", text="Restoring…")
                self.status.set("Restoring previous suggestions… No files or tags changed.")
                restore_previous(missing, 0, end)
            else:
                finish_render(False, end)
        append_batch()

    def show_review_status(self, summary):
        if self.type_review:
            text = (f"{'Stopped. ' if summary['cancelled'] else ''}"
                    f"Checked {summary['checked']:,} of {summary['total']:,}; "
                    f"{len(summary['items']):,} suggestions; {summary['uncertain']:,} uncertain or not assessed.")
            if summary.get("reused"):
                text += f" Reused {summary['reused']:,} unchanged audio checks."
            if summary["issues"]:
                first = summary["issues"][0]
                text += f" {len(summary['issues']):,} could not be checked. First: {os.path.basename(first['path'])}: {first['error']}"
            self._type_summary_text = text
            self.status.set(text)
            return
        prefix = self.listen_summary
        self.listen_summary = ""
        listened = summary["listened"]
        if summary.get("review_only"):
            count = len(summary["items"])
            tentative = sum(item.get("tentative", False) for item in summary["items"])
            scope = "selected" if summary.get("selected_review") else "unresolved or uncertain"
            text = (f"Reviewed {listened:,} {scope} fingerprinted samples. "
                    f"{count - tentative:,} suggested categories; {tentative:,} "
                    f"{'best guess' if tentative == 1 else 'best guesses'} to check. "
                    "Listen or find similar samples; approve tags or moves only when they look right.")
            if not count:
                text += (
                    " No different category folders were suggested. Already-matching folders are omitted."
                    if listened else
                    " Use Tag samples in clutter review to edit tags without fingerprints; "
                    "scan the Library to prepare fresh comparisons."
                    if summary.get("selected_review") else
                    " Uncertain Import or Organize samples may still be at their original locations."
                )
        else:
            count = len(summary["items"])
            text = (f"{listened:,} sounds fingerprinted, compared with starter references for "
                    f"{summary['folders']} categories and explicit Live-tagged examples. "
                    + (f"{count:,} suggested category changes." if count
                       else "No category changes suggested."))
        if summary.get("outdated", 0):
            text += (f" {summary['outdated']:,} changed or missing sounds were excluded. "
                     "Scan the Library to update fingerprints.")
        self.status.set(" ".join(part for part in (prefix, text, self._counts_note()) if part))

    def sound_context_actions(self):
        actions = super().sound_context_actions()
        if not self.type_review:
            actions[0] = ("Edit Live tags…", self.tag_selected)
        return actions

    def tag_selected(self):
        if self.type_review:
            self._review_choices(tag_only=True)
            return
        tags = {self.items[iid]["live_tag"] for iid in self.tree.selection() if iid in self.items}
        self.edit_tags(tags.pop() if len(tags) == 1 and None not in tags else None)

    def close(self):
        # Closing stops only the comparison; background fingerprinting carries on.
        if self._moving:
            self.stop_event.set()
            self.status.set("Stopping after the current sound. Wait for the results before closing.")
            return
        self.stop_event.set()
        self.running = False
        self.job = None
        self.stop_playback()
        self.destroy()
        if getattr(self.browser, "_listening_window", None) is self:
            self.browser._listening_window = None
        if getattr(self.browser, "_type_review_window", None) is self:
            self.browser._type_review_window = None


ALIKE_LIMIT = 50


class SimilarSoundsWindow(_SoundTableWindow):
    def __init__(self, browser, path, *, limit=ALIKE_LIMIT, parent=None):
        name = os.path.basename(path)
        super().__init__(browser, f"Sounds like {name}", "820x520", (560, 380), parent=parent)
        theme = gui_theme.THEME
        self.example = path
        intro = tk.Label(
            self,
            text=f"Sounds that sound most like {name}, closest first. Only fingerprinted "
                 "sounds are included. Select sounds to listen. Right-click for tags, "
                 "Favorites, or quarantine. Click a column title to sort.",
            bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w", justify="left", wraplength=780,
            font=(FONT, 10),
        )
        intro.pack(fill="x", padx=12, pady=(12, 8))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(240, event.width - 4)))
        footer = tk.Frame(self, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=12, pady=6)
        self.status = tk.StringVar(self, value=f"Analyzing the audio of {name}…")
        self.progress = ttk.Progressbar(self, mode="indeterminate",
                                        style=gui_theme.green_progress_style(self))
        self.progress.pack(fill="x", padx=12, pady=(0, 6))
        self.progress.start(40)
        selection_row = tk.Frame(self, bg=theme["bg_dark"])
        selection_row.pack(fill="x", padx=12, pady=(0, 4))
        body, self.tree = _table(self, "Similar.Treeview", (
            ("sound", "Sound", 300), ("match", "Match", 80), ("folder", "Folder", 300),
        ))
        self.add_select_all(selection_row)
        self.review_filters = TreeReviewFilters(self, self.tree, lambda row: self.paths[row])
        self.review_filters.pack(fill="x", padx=12)
        body.pack(fill="both", expand=True, padx=12)
        self.sort_rows = gui_theme.make_table_sortable(
            self.tree, keys={"match": _percent_key}, marks=self.mark_rank, row_filter=self.review_filters,
        )
        self.tree.bind("<Double-1>", self.play)
        self.tree.bind("<Return>", self.play)
        self.tree.bind("<<TreeviewSelect>>", self.selection_changed)
        self.tree.bind("<ButtonRelease-1>", self.selection_clicked)
        self.bind_sound_actions()
        self.waveform = WaveformPreview(self, on_seek=self.seek_waveform)
        self.waveform.canvas.pack(side="bottom", fill="x", padx=12, pady=(4, 0), before=body)
        self.original_preview = OriginalSoundPreview(
            self, on_play=self.play_original, on_seek=self.seek_original,
        )
        self.original_preview.set_path(path)
        self.original_preview.pack(fill="x", padx=12, pady=(0, 4), before=selection_row)
        self.status_label = tk.Label(
            self, textvariable=self.status, bg=theme["bg_dark"], fg=theme["fg_muted"],
            font=(FONT, 9), anchor="w", justify="left",
        )
        self.status_label.pack(side="bottom", fill="x", padx=12, pady=(3, 0), before=body)
        self.status_label.bind(
            "<Configure>", lambda event: self.status_label.configure(wraplength=max(1, event.width)),
        )
        _button(footer, "Play sound", self.play).pack(side="left")
        _button(footer, f"{gui_theme.STOP_SYMBOL} Stop", self.stop_playback).pack(side="left", padx=(6, 0))
        _button(footer, "Close", self.close).pack(side="right")
        root = self.library_root
        self.start(lambda: self.results.put(("done", _similar_matches(path, root, limit=limit))),
                   self.handle)
        gui_theme.center_window(self, parent or browser)

    def play_original(self, path):
        self.auto_play.update((), False)
        try:
            self.browser._play_sound(path)
            self.browser._audio_preview.set_status_handler(self.status.set)
        except (OSError, ValueError) as error:
            messagebox.showerror(self.title(), str(error), parent=self)
        else:
            self.status.set(
                "Playback opened in your default player; stop it there."
                if self.browser._audio_preview.uses_default_player else
                f"Playing original: {os.path.basename(path)}."
            )

    def seek_original(self, path, seconds):
        self.auto_play.update((), False)
        self.seek_waveform(path, seconds)

    def handle(self, kind, value):
        self.running = False
        self.review_filters.set_enabled(True)
        self.progress.stop()
        self.progress.pack_forget()
        if kind == "failed":
            self.status.set("Couldn't analyze this sound's audio.")
            messagebox.showerror(self.title(), f"Couldn't analyze this sound's audio: {value}", parent=self)
            return
        if kind != "done":
            return
        self.load_marks(value)
        for index, match in enumerate(value):
            iid = str(index)
            self.tree.insert("", "end", iid=iid, values=(
                os.path.basename(match["path"]), f"{max(0.0, match['similarity']):.0%}",
                _folder_text(match["path"], self.library_root),
            ), **self.mark(match["path"]))
            self.paths[iid] = match["path"]
        self.sort_rows()
        self.status.set(f"{len(value):,} similar sounds" if value else
                        "No fingerprinted sounds to compare with yet. " + FINGERPRINT_WHEN)
        self.select_all_button.configure(state="normal" if value else "disabled")
        if self.tree.get_children():
            first = self.tree.get_children()[0]
            self._quiet_selection = (first,)
            self.tree.selection_set(first)
            self.tree.focus(first)
            self.waveform.select(self.selected_paths())


def listening_ready():
    """Cheap check for whether sound-alike search can run (no fingerprints are loaded)."""
    return (sound_match.model_ready() and os.path.exists(sound_match.database_path())
            and sound_match.runtime_problem() is None)


def _similar_matches(path, root, *, limit, exclude=(), similar=None):
    search = similar or sound_match.similar
    skip = {os.path.normcase(os.path.abspath(item)) for item in (*exclude, path)}
    return [
        match for match in search(path, root, limit=limit + len(skip))
        if os.path.normcase(os.path.abspath(match["path"])) not in skip
        and os.path.isfile(match["path"])
    ][:limit]


def offer_listening(window, title="Find similar samples"):
    """Explain that sound-alike search needs fingerprints and offer the one step that gets them."""
    from tab_matrix import ask_confirm, show_notice

    previous_grab = window.grab_current()
    problem = sound_match.runtime_problem()
    state = automatic_state()
    explain = FINGERPRINT_ABOUT
    started = False
    if problem is not None:
        show_notice(window, title, f"Finding sounds that sound alike isn't available here: {problem}")
    elif state in {"running", "downloading", "stopping"}:
        show_notice(window, title, explain + " Fingerprinting is running now; the Library tab shows "
                    "how far it has got. Try again when it finishes.")
    else:
        prompts = {
            "paused": ("Fingerprinting is paused. Resume it now?", "Resume fingerprinting"),
            "no-model": ("This copy needs the audio analysis model first: a one-time 37 MB download. "
                         "Download it and start fingerprinting?", "Download model (37 MB)"),
            "failed": ("The last fingerprinting run didn't finish. Try again now?", "Try again"),
        }
        question, button = prompts.get(state, ("Fingerprint your sounds now?", "Fingerprint now"))
        if ask_confirm(window, title, f"{explain}\n\n{question}", button):
            fingerprint_action(window, state)
            started = True
    if previous_grab is not None and previous_grab.winfo_exists():
        previous_grab.grab_set()
    return started


def find_alike(window, path, on_done, *, exclude=(), limit=ALIKE_LIMIT, similar=None):
    """Look up fingerprinted sounds that sound like `path` in the background.

    `on_done(matches, error)` runs on the Tk thread; matches skip `exclude` and missing files.
    Returns False when listening isn't set up (after offering to set it up) or work can't start.
    """
    if similar is None and not listening_ready():
        offer_listening(window)
        return False
    root = gui_theme.USER_LIBRARY_PATH
    results = queue.Queue()

    def work():
        try:
            matches = _similar_matches(path, root, limit=limit, exclude=exclude, similar=similar)
        except Exception as error:  # noqa: BLE001 - shown to the user in the owning window
            results.put((None, error))
        else:
            results.put((matches, None))

    try:
        if gui_theme.start_background_job(window, work) is None:
            return False
    except RuntimeError as error:
        on_done(None, error)
        return False

    def poll():
        if not window.winfo_exists():
            return
        try:
            matches, error = results.get_nowait()
        except queue.Empty:
            window.after(50, poll)
            return
        on_done(matches, error)

    window.after(50, poll)
    return True


def alike_reason(example, similarity):
    return f"Sounds like {os.path.basename(example)} ({max(0.0, similarity):.0%})"
