"""Read and cache sound lengths without decoding audio samples."""

import math
import os
import queue
import sqlite3
import stat
import sys
import threading
import tkinter as tk
from tkinter import ttk
import wave

import gui_theme
import sorter_engine


def format_duration(seconds):
    if seconds is None:
        return "—"
    tenths = round(seconds * 10)
    minutes, tenths = divmod(tenths, 600)
    hours, minutes = divmod(minutes, 60)
    whole_seconds, decimal = divmod(tenths, 10)
    prefix = f"{hours}:{minutes:02d}" if hours else str(minutes)
    return f"{prefix}:{whole_seconds:02d}.{decimal}"


def cached_durations(paths):
    paths = list(dict.fromkeys(paths))
    result = {}
    connection = sorter_engine._asset_index_connection()
    try:
        for start in range(0, len(paths), 500):
            batch = paths[start:start + 500]
            placeholders = ",".join("?" for _ in batch)
            result.update(connection.execute(
                f"SELECT d.path, d.duration_seconds FROM audio_duration_cache d "
                f"JOIN assets a ON a.path = d.path AND a.size = d.size "
                f"AND a.modified_time = d.modified_time "
                f"WHERE d.path IN ({placeholders})", batch,
            ).fetchall())
    finally:
        connection.close()
    return result


def _read_duration(path):
    extension = os.path.splitext(path)[1].lower()
    try:
        if extension == ".wav":
            with wave.open(path, "rb") as sound:
                frames, rate = sound.getnframes(), sound.getframerate()
            if rate > 0:
                return frames / rate
        elif extension in {".aif", ".aiff", ".aifc"}:
            sound = sorter_engine._AiffPCMReader(path)
            try:
                return sound.getnframes() / sound.getframerate()
            finally:
                sound.close()
    except (sorter_engine._UnsupportedAudioFormat, EOFError, OSError, ValueError, wave.Error):
        pass
    try:
        import soundfile
    except (ImportError, OSError):
        return None
    try:
        info = soundfile.info(path)
    except (OSError, RuntimeError, ValueError):
        return None
    if info.frames < 0 or info.samplerate <= 0:
        return None
    seconds = info.frames / info.samplerate
    return seconds if math.isfinite(seconds) else None


def scan_durations(paths, cancel_event, progress=None, batch_callback=None):
    """Measure indexed audio headers, caching results only for unchanged files."""
    paths = list(dict.fromkeys(paths))
    results = {}
    connection = sorter_engine._asset_index_connection()
    try:
        total = len(paths)
        if progress:
            progress(0, total)
        for start in range(0, total, 200):
            if cancel_event.is_set():
                break
            batch = paths[start:start + 200]
            placeholders = ",".join("?" for _ in batch)
            indexed = {
                path: (size, modified, cached, duration)
                for path, size, modified, cached, duration in connection.execute(
                    f"SELECT a.path, a.size, a.modified_time, d.path, d.duration_seconds "
                    f"FROM assets a LEFT JOIN audio_duration_cache d "
                    f"ON d.path = a.path AND d.size = a.size "
                    f"AND d.modified_time = a.modified_time "
                    f"WHERE a.path IN ({placeholders})", batch,
                )
            }
            updates = []
            for path in batch:
                if cancel_event.is_set():
                    break
                entry = indexed.get(path)
                duration = None
                if entry is not None:
                    size, modified, cached, duration = entry
                    if cached is None and os.path.splitext(path)[1].lower() in sorter_engine.AUDIO_EXTS:
                        try:
                            before = os.stat(path, follow_symlinks=False)
                            if (stat.S_ISREG(before.st_mode) and before.st_size == size
                                    and before.st_mtime == modified):
                                duration = _read_duration(path)
                                after = os.stat(path, follow_symlinks=False)
                                if (stat.S_ISREG(after.st_mode) and after.st_size == before.st_size
                                        and after.st_mtime_ns == before.st_mtime_ns):
                                    updates.append((path, size, modified, duration))
                                else:
                                    duration = None
                        except OSError:
                            duration = None
                results[path] = duration
                if progress and (len(results) % 200 == 0 or len(results) == total):
                    progress(len(results), total)
            if updates:
                with connection:
                    connection.executemany(
                        "INSERT INTO audio_duration_cache (path, size, modified_time, duration_seconds) "
                        "SELECT ?, ?, ?, ? WHERE EXISTS "
                        "(SELECT 1 FROM assets WHERE path = ? AND size = ? AND modified_time = ?) "
                        "ON CONFLICT(path) DO UPDATE SET size=excluded.size, "
                        "modified_time=excluded.modified_time, duration_seconds=excluded.duration_seconds",
                        [(path, size, modified, duration, path, size, modified)
                         for path, size, modified, duration in updates],
                    )
            if batch_callback:
                batch_callback({path: results[path] for path in batch if path in results})
    finally:
        connection.close()
    return results


class DurationCheck:
    """A cancellable background length check attached to one sound list."""

    def __init__(self, parent, on_complete, *, on_update=None, compact=False, automatic=False):
        self.paths = None
        self.on_complete = on_complete
        self.on_update = on_update
        self.compact = compact
        self.automatic = automatic
        self.frame = tk.Frame(parent, bg=gui_theme.THEME["bg_dark"])
        self.status = tk.StringVar(self.frame, value="")
        self.status_label = tk.Label(
            self.frame, textvariable=self.status, bg=gui_theme.THEME["bg_dark"],
            fg=gui_theme.THEME["fg_muted"], anchor="w", justify="left",
            # Keep compact rows from resizing themselves as wrapped text changes width.
            width=16 if compact else 0,
        )
        self.button = tk.Button(
            self.frame, text="Stop length check", command=self.stop, bd=0,
            bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_light"],
            activebackground=gui_theme.THEME["btn_secondary_hover"],
            activeforeground=gui_theme.THEME["fg_light"],
            disabledforeground=gui_theme.THEME["fg_muted"],
        )
        if not automatic:
            self.button.pack(side="right")
        if not automatic:
            self.status_label.pack(side="left", fill="x", expand=True)
        self.status_label.bind(
            "<Configure>",
            lambda event: self.status_label.configure(wraplength=max(1, event.width)),
        )
        self.progress = ttk.Progressbar(
            self.frame, mode="indeterminate", length=45,
            style=gui_theme.green_progress_style(self.frame),
        )
        self.messages = queue.Queue()
        self.cancel_event = None
        self.pending = False
        self.frame.bind("<Destroy>", self._destroy, add="+")

    def start(self, paths=None):
        if paths is not None:
            self.paths = paths
        if self.cancel_event is not None:
            self.pending = True
            self.cancel_event.set()
            return
        self.pending = False
        cancel = threading.Event()
        self.cancel_event = cancel
        path_supplier = self.paths
        messages = self.messages
        self.status.set("Checking sound lengths…")
        if not self.status_label.winfo_manager():
            self.status_label.pack(side="left", fill="x", expand=True)
        if self.automatic:
            self.progress.stop()
            self.progress.configure(mode="indeterminate")
            self.progress.pack(side="left", padx=(4, 6), before=self.status_label)
            self.progress.start(40)
        if not self.button.winfo_manager():
            self.button.pack(side="right", before=self.status_label)
        self.button.configure(text="Stop check" if self.compact else "Stop length check",
                              command=self.stop, state="normal")

        def worker():
            reported = False
            try:
                try:
                    paths = path_supplier()
                    result = scan_durations(
                        paths, cancel,
                        lambda done, total: messages.put(("progress", (done, total))),
                        batch_callback=lambda batch: messages.put(("batch", batch)),
                    )
                except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                    messages.put(("error", str(error)))
                else:
                    messages.put(("done", result))
                reported = True
            finally:
                if not reported:
                    messages.put(("error", f"Unexpected length check error: {sys.exc_info()[1]}"))

        try:
            thread = gui_theme.start_background_job(self.frame, worker, cancel=cancel.set)
        except RuntimeError as error:
            self.cancel_event = None
            self.progress.stop()
            self.progress.pack_forget()
            self.status.set(f"Could not start length check: {error}")
            self.button.configure(text="Retry length check" if self.automatic else "Check lengths",
                                  command=self.start)
            return
        if thread is None:
            self.cancel_event = None
            self.progress.stop()
            self.progress.pack_forget()
            self.status.set("Length check was not started; the app is closing.")
            self.button.configure(text="Check lengths", command=self.start, state="disabled")
            return
        self.frame.after(40, self._poll)

    def stop(self):
        if self.cancel_event is not None:
            self.pending = False
            self.cancel_event.set()
            self.status.set("Stopping length check…")
            self.button.configure(state="disabled")

    def _destroy(self, event):
        if event.widget is self.frame and self.cancel_event is not None:
            self.pending = False
            self.cancel_event.set()

    def _poll(self):
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except queue.Empty:
                self.frame.after(40, self._poll)
                return
            if kind == "progress":
                if not self.cancel_event.is_set():
                    done, total = value
                    if self.automatic:
                        self.progress.stop()
                        self.progress.configure(mode="determinate", maximum=max(1, total), value=done)
                    self.status.set(
                        f"Lengths {done:,}/{total:,}…" if self.compact
                        else f"Checking lengths: {done:,} of {total:,}…"
                    )
                continue
            if kind == "batch":
                if not self.pending and self.on_update is not None:
                    self.on_update(value)
                continue
            cancelled = self.cancel_event.is_set()
            self.cancel_event = None
            self.progress.stop()
            self.progress.pack_forget()
            if self.pending:
                self.start()
                return
            self.button.configure(text="Check lengths", command=self.start, state="normal")
            if kind == "error":
                self.status.set(f"Length check failed: {value}")
                if self.automatic:
                    self.button.configure(text="Retry length check")
            else:
                self.on_complete(value)
                unavailable = sum(duration is None for duration in value.values())
                if cancelled:
                    self.status.set("Lengths incomplete." if self.compact
                                    else "Length check stopped; unknown lengths sort last.")
                    if self.automatic:
                        self.button.configure(text="Resume length check")
                elif unavailable:
                    self.status.set(f"Lengths unavailable: {unavailable:,}." if self.compact
                                    else f"Length unavailable for {unavailable:,} sound(s); shown as —.")
                    if self.automatic:
                        self.button.pack_forget()
                else:
                    self.status.set("Lengths checked." if self.compact else "Sound lengths checked.")
                    self.button.pack_forget()
                    if self.automatic:
                        self.status_label.pack_forget()
                        self.frame.configure(height=1)
            return
