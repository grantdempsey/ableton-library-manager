import os
import queue
import sqlite3
import sys
import threading
import tkinter as tk
from collections import Counter
from tkinter import ttk

from audio_preview import AudioPreview, AutoPlaySelection, autoplay_error_message
from audio_duration import DurationCheck, format_duration
from review_filters import ReviewFilters
from waveform_preview import OriginalSoundPreview, WaveformPreview
import favorite_suggestions
import word_picker
import gui_theme
import sound_match_dialog
from review_choices import open_review_choices
from job_progress import format_progress, undo_hint
from tab_matrix import ask_confirm, messagebox


ALIKE_GROUP = "Sounds alike"
BUTTON_FONT = ("Segoe UI", 9, "bold")


def choose_search_method(parent):
    theme = gui_theme.THEME
    window = tk.Toplevel(parent)
    window.title("Find sounds to keep")
    window.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(window, parent)
    window.minsize(420, 280)
    result = {"method": None}
    title = tk.Label(
        window, text="How would you like to find sounds?", bg=theme["bg_dark"],
        fg=theme["fg_light"], anchor="w", font=("Segoe UI", 12, "bold"),
    )
    title.pack(fill="x", padx=16, pady=(16, 8))
    description = tk.Label(
        window, text="Compare audio, words in file names, or both with your Favorites. "
                     "Nothing is marked or moved.",
        bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
    )
    description.pack(fill="x", padx=16, pady=(0, 8))
    description.bind("<Configure>", lambda event: description.configure(wraplength=max(1, event.width)))

    def choose(method):
        result["method"] = method
        window.destroy()

    for label, method in (("Similar sounds", "sound"), ("Similar names…", "name"),
                          ("Both sounds and names…", "both")):
        tk.Button(
            window, text=label, command=lambda method=method: choose(method),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, font=BUTTON_FONT, padx=10, pady=4,
        ).pack(fill="x", padx=16, pady=(0, 4))
    tk.Button(
        window, text="Cancel", command=window.destroy, bg=theme["btn_secondary"],
        fg=theme["fg_light"], activebackground=theme["btn_secondary_hover"],
        activeforeground=theme["fg_light"], disabledforeground=theme["fg_muted"],
        bd=0, font=BUTTON_FONT, padx=10,
    ).pack(side="right", padx=16, pady=(4, 12))
    window.bind("<Escape>", lambda _event: window.destroy())
    window.update_idletasks()
    window.geometry(f"{max(440, window.winfo_reqwidth())}x{max(280, window.winfo_reqheight())}")
    gui_theme.center_window(window, parent)
    window.grab_set()
    window.wait_window()
    return result["method"]


class FavoriteSuggestionsDialog:
    PAGE_SIZE = 100
    chosen_words = ()

    def __init__(self, owner, library_var, *, method="both", choose_initial_words=False):
        self.owner = owner
        self.library_var = library_var
        self.root = os.path.abspath(library_var.get().strip())
        self.window = tk.Toplevel(owner)
        self.window.title("Find sounds to keep")
        gui_theme.configure_window_owner(self.window, owner)
        minimum_height = min(
            max(440, round(440 * float(self.window.tk.call("tk", "scaling")))),
            max(440, self.window.winfo_screenheight() - 100),
        )
        self.window.geometry(f"900x{max(600, minimum_height)}")
        self.window.minsize(640, minimum_height)
        self.window.configure(bg=gui_theme.THEME["bg_dark"])
        gui_theme.center_window(self.window, owner)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.preview = AudioPreview(self.window, on_status=lambda message: self.status.set(message))
        self.auto_play = AutoPlaySelection(self.preview)
        self._clutter_review_open = False
        self._quiet_selection = None
        self._alike_view = None
        self._selected_paths = set()
        self._filter_after = None
        self.window.bind(
            "<Unmap>", lambda event: self._stop_preview() if event.widget is self.window else None
        )
        self.window.bind("<Destroy>", self._cancel_filter, add="+")
        self.results = []
        self.durations = {}
        self.checked = set()
        self.clutter_checked = set()
        self.skipped = set()
        self.method = method
        self.words = () if method == "sound" else FavoriteSuggestionsDialog.chosen_words
        self._has_searched = False
        self._requested_method = None
        self._pending_word_change = None
        self.page = 0
        self.sort_column = "sound"
        self.sort_reverse = False
        self.busy = False
        self.cancel_event = None
        self.messages = queue.Queue()
        self.progress_messages = queue.SimpleQueue()
        self._build()
        self._library_monitor = sound_match_dialog._LibraryChangeMonitor(
            self.window, lambda: tuple(item["path"] for item in self.results),
            lambda: self.busy, self._reconcile_library, library_root=self.root,
        )
        self._refresh_intro()
        if choose_initial_words:
            self.status.set("Choose words to start searching, or close this window.")
            self.window.after_idle(self.choose_words)
        else:
            self.scan()

    def _build(self):
        theme = gui_theme.THEME
        window = self.window
        def button(parent, *, primary=False, **options):
            return tk.Button(
                parent, **options,
                bg=theme["btn_primary"] if primary else theme["btn_secondary"],
                fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
                activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
                activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
                disabledforeground=theme["fg_muted"], bd=0, font=BUTTON_FONT, padx=10,
            )

        self.workspace_buttons = []
        switch_scope = getattr(self.owner, "open_review_workspace_scope", None)
        if callable(switch_scope):
            navigation = tk.Frame(window, bg=theme["bg_dark"])
            navigation.pack(fill="x", padx=12, pady=(4, 0))
            tk.Label(
                navigation, text="Review sounds:", bg=theme["bg_dark"], fg=theme["fg_light"],
            ).pack(side="left", padx=(0, 6))
            for scope, label in (("collection", "Folder…"), ("duplicates", "Duplicates…")):
                control = button(
                    navigation, text=label,
                    command=lambda scope=scope: switch_scope(scope, self),
                )
                control.pack(side="left", padx=(0, 4))
                self.workspace_buttons.append(control)
            self.folder_workspace_button = self.workspace_buttons[0]
            self.duplicates_workspace_button = self.workspace_buttons[1]
            tk.Label(
                navigation, text="Favorites", bg=theme["tag_enabled"], fg=theme["bg_dark"],
                padx=8, pady=3,
            ).pack(side="left", padx=(0, 4))
            self.refresh_workspace_navigation()

        search = tk.Frame(window, bg=theme["bg_dark"])
        search.pack(fill="x", padx=12, pady=(4, 6))
        self.intro = tk.Label(
            search, text=self.INTRO,
            bg=theme["bg_dark"], fg=theme["fg_muted"], justify="left", anchor="w",
        )
        self.intro.bind("<Configure>", lambda event: self.intro.configure(wraplength=max(1, event.width)))
        self.change_search_button = button(search, text="Search options…", command=self.change_search)
        self.change_search_button.pack(side="right", padx=(8, 0))
        self.refresh_button = button(search, text="Refresh results", command=self.scan)
        self.refresh_button.pack(side="right", padx=(8, 0))
        self.intro.pack(side="left", fill="x", expand=True)
        filters = tk.Frame(window, bg=theme["bg_dark"])
        filters.pack(fill="x", padx=12)
        tk.Label(filters, text="Show:", bg=theme["bg_dark"], fg=theme["fg_light"]).pack(side="left")
        self.group = tk.StringVar(value="All suggestions")
        self.group_box = ttk.Combobox(filters, textvariable=self.group, state="readonly")
        self.group_box.pack(side="left", fill="x", expand=True, padx=6)
        self.group_box.bind("<<ComboboxSelected>>", self._change_group)
        self.show_all_button = button(
            filters, text="Show all sounds", command=self.show_all_sounds, primary=True,
        )
        filter_row = tk.Frame(window, bg=theme["bg_dark"])
        filter_row.pack(fill="x", padx=12)
        tk.Label(filter_row, text="Filter:", bg=theme["bg_dark"], fg=theme["fg_light"]).pack(side="left")
        self.filter_text = tk.StringVar(window)
        self.filter_entry = tk.Entry(
            filter_row, textvariable=self.filter_text, width=14,
            bg=theme["bg_field"], fg=theme["fg_light"], insertbackground=theme["fg_light"],
            selectbackground=theme["tag_enabled"], selectforeground=theme["fg_light"],
            relief="flat", highlightthickness=1, highlightbackground=theme["border"],
            highlightcolor=theme["accent_neon"],
        )
        self.filter_entry.pack(side="left", padx=(6, 0))
        self.filter_text.trace_add("write", self._filter_changed)
        self.filter_entry.bind("<Return>", self._apply_filter_from_key)
        self.filter_entry.bind("<KP_Enter>", self._apply_filter_from_key)
        self.count = tk.StringVar()
        tk.Label(filter_row, textvariable=self.count, bg=theme["bg_dark"],
                 fg=theme["fg_light"]).pack(side="right")
        self.review_filters = ReviewFilters(
            window, self._apply_filter, show_text=False,
            duration_for=lambda path: self.durations.get(path),
        )
        self.review_filters.pack(fill="x", padx=12)
        frame = ttk.Frame(window)
        frame.pack(fill="both", expand=True, padx=12)
        self.tree = ttk.Treeview(
            frame, columns=("checked", "clutter", "sound", "length", "reason", "folder"),
            show="headings", selectmode="extended", height=7,
        )
        gui_theme.show_fingerprint_column(self.tree, self._sort)
        for column, title, width in (
            ("checked", "Favorite", 70), ("clutter", "Quarantine", 85), ("sound", "Sound", 200),
            ("length", "Length", 85),
            ("reason", "Why suggested", 190), ("folder", "Folder", 240),
        ):
            self.tree.heading(column, text=title, command=lambda c=column: self._sort(c),
                              image=gui_theme.star_icon(self.tree) if column == "checked" else "")
            self.tree.column(
                column, width=width, minwidth=55, stretch=column not in ("checked", "clutter", "length"),
                anchor="center" if column in ("checked", "clutter", "length") else "w",
            )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Button-1>", self._toggle_checkbox)
        self.tree.bind("<ButtonRelease-1>", self._selection_clicked)
        self.tree.bind(
            "<Double-1>",
            lambda event: self.play() if self.tree.identify_column(event.x) not in ("#1", "#2") else "break",
        )
        self.tree.bind("<space>", lambda _event: self.check_selected())
        select_page = gui_theme.bind_page_select_all(self.tree, lambda: not self.busy)
        self.select_all_button = button(filters, text="Select all on page", command=select_page)
        self.group_box.pack_forget()
        self.select_all_button.pack(side="right", padx=(6, 0))
        self.group_box.pack(side="left", fill="x", expand=True, padx=6)
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        self.sound_menu = gui_theme.bind_sound_context_menu(
            self.tree, self._sound_context_actions,
            busy=lambda: self.busy or self._clutter_review_open,
        )
        paging = tk.Frame(window, bg=theme["bg_dark"])
        paging.pack(fill="x", padx=12)
        self.previous = button(paging, text="Previous", command=lambda: self._turn(-1))
        self.previous.pack(side="left")
        self.next = button(paging, text="Next", command=lambda: self._turn(1))
        self.next.pack(side="left", padx=4)
        self.page_text = tk.StringVar()
        tk.Label(paging, textvariable=self.page_text, bg=theme["bg_dark"],
                 fg=theme["fg_light"]).pack(side="left", padx=5)
        self.stop_button = button(
            paging, text=f"{gui_theme.STOP_SYMBOL} Stop", command=self._stop_preview,
        )
        self.stop_button.pack(side="right", padx=4)
        self.play_button = button(paging, text="Play sound", command=self.play)
        self.play_button.pack(side="right")
        self.alike_button = button(
            paging, text=sound_match_dialog.FIND_ALIKE_LABEL, command=self.find_sounds_alike,
            state="disabled",
        )
        self.alike_button.pack(side="right", padx=(0, 6))
        self.status = tk.StringVar(value="Finding suggestions…")
        self.status_label = tk.Label(
            window, textvariable=self.status, bg=theme["bg_dark"], fg=theme["fg_light"],
            anchor="w", wraplength=610, justify="left",
        )
        self.status_label.bind(
            "<Configure>", lambda event: self.status_label.configure(wraplength=max(1, event.width)),
        )
        self.status_label.pack(fill="x", padx=12, pady=1)
        self.progress_bar = ttk.Progressbar(
            window, mode="indeterminate", style=gui_theme.green_progress_style(window),
            length=100,
        )
        self.footer = tk.Frame(window, bg=theme["bg_dark"])
        self.footer.pack(fill="x", padx=12, pady=(2, 4))
        self.add_button = button(
            self.footer, text="Review choices…", command=self.review_choices, primary=True,
        )
        self.add_button.pack(side="left")
        self.undo_button = button(self.footer, text="Undo last batch", command=self.undo)
        self.undo_button.pack(side="left", padx=5)
        self.cancel_button = button(
            self.footer, text=f"{gui_theme.STOP_SYMBOL} Stop search", command=self.stop_scan,
        )
        self.close_button = button(self.footer, text="Close", command=self.close)
        self.close_button.pack(side="right")
        for control in (self.footer, self.status_label):
            control.pack_configure(side="bottom", before=frame)
        self.waveform = WaveformPreview(window, on_seek=self._seek_waveform)
        self.waveform.canvas.pack(side="bottom", fill="x", padx=12, pady=(3, 0), before=frame)
        self.original_preview = OriginalSoundPreview(
            window, on_play=self._play_original, on_seek=self._seek_original,
        )
        self._results_frame = frame
        paging.pack_configure(side="bottom", before=self.waveform.canvas)
        self.duration_check = DurationCheck(
            window, self._durations_ready, on_update=self._durations_updated,
        )
        self.duration_check.frame.pack(side="bottom", fill="x", padx=12, before=frame)

    def refresh_workspace_navigation(self):
        if not hasattr(self, "folder_workspace_button"):
            return
        states = self.owner.__dict__.get("_bloat_workspace_states", {})
        collection = (self.owner.__dict__ if
                      self.owner.__dict__.get("_bloat_review_scope") == "collection"
                      else states.get("collection", {}))
        if collection.get("_bloat_review_candidates"):
            self.folder_workspace_button.pack(
                side="left", padx=(0, 4), before=self.duplicates_workspace_button,
            )
            self.workspace_buttons = [self.folder_workspace_button, self.duplicates_workspace_button]
            self.folder_workspace_button.configure(state="disabled" if self.busy else "normal")
        else:
            self.folder_workspace_button.pack_forget()
            self.workspace_buttons = [self.duplicates_workspace_button]

    def _set_busy(self, busy, scanning=False):
        self.busy = busy
        self.review_filters.set_enabled(not busy)
        if busy:
            self._stop_preview()
            self.progress_bar.configure(mode="indeterminate", maximum=100, value=0)
            self.progress_bar.pack(
                side="bottom", fill="x", padx=12, pady=(0, 3), before=self.status_label,
            )
            self.progress_bar.start(12)
        else:
            self.progress_bar.stop()
            self.progress_bar.pack_forget()
        if busy and scanning:
            self.cancel_button.pack(side="left", padx=5)
        else:
            self.cancel_button.pack_forget()
        for widget in (self.change_search_button, self.refresh_button, self.undo_button,
                       self.add_button, self.show_all_button,
                       self.previous, self.next, self.select_all_button, *self.workspace_buttons):
            widget.configure(state="disabled" if busy else "normal")
        sound_match_dialog.update_find_alike_button(self.alike_button, self.tree.selection(), busy)
        self.original_preview.play_button.configure(state="disabled" if busy else "normal")
        self.group_box.configure(state="disabled" if busy else "readonly")
        self.filter_entry.configure(state="disabled" if busy else "normal")
        self.cancel_button.configure(state="normal" if busy and scanning else "disabled")
        if not busy:
            self._render()

    def _stop_preview(self):
        self.preview.stop()
        self.auto_play.update((), False)

    def _sound_context_actions(self):
        actions = [
            ("Edit Live tags…", self.edit_tags),
            ("Mark Favorite", self.check_selected),
            ("Mark for quarantine", self.check_selected_clutter),
        ]
        if len(self.tree.selection()) == 1:
            actions.extend((("Play sound", self.play), (sound_match_dialog.FIND_ALIKE_LABEL, self.find_sounds_alike)))
        return actions

    def edit_tags(self):
        browser = getattr(self.owner.winfo_toplevel(), "tags_panel", None)
        self._stop_preview()
        dialog = sound_match_dialog.open_sound_tag_editor(
            self.window, browser, self.tree.selection(),
        )
        if isinstance(dialog, tk.Toplevel):
            self._set_busy(True)

            def finished(event):
                if event.widget is dialog and self.window.winfo_exists():
                    self._set_busy(False)
                    self.status.set("Tag review closed. Your marked sounds are unchanged.")

            dialog.bind("<Destroy>", finished, add="+")

    def find_sounds_alike(self):
        selection = self.tree.selection()
        if self.busy or len(selection) != 1:
            self.status.set("Select one sound to find sounds like it.")
            return
        example = selection[0]
        self._stop_preview()
        # The previous search's unmarked matches are replaced, so they may be found again.
        replaced = self._unmarked_alike(keep=(example,))
        if sound_match_dialog.find_alike(
            self.window, example, lambda matches, error: self._alike_found(example, matches, error),
            exclude=[item["path"] for item in self.results if item["path"] not in replaced],
        ):
            self._library_monitor.invalidate()
            self._set_busy(True)
            self.status.set(f"Finding sounds like {os.path.basename(example)}…")

    def _alike_found(self, example, matches, error):
        self._set_busy(False)
        name = os.path.basename(example)
        if error is not None:
            self.status.set("Couldn't find similar samples.")
            messagebox.showerror("Find similar samples", f"Couldn't analyze this sound's audio: {error}",
                                 parent=self.window)
            return
        if not matches:
            self.status.set(f"No other fingerprinted sounds match {name} that aren't already listed.")
            return
        self._drop_unmarked_alike(keep=(example,))
        listed = {os.path.normcase(item["path"]) for item in self.results}
        added = []
        for match in matches:
            path = os.path.normpath(match["path"])
            if os.path.normcase(path) in listed:
                continue
            listed.add(os.path.normcase(path))
            relative = os.path.relpath(path, self.root)
            added.append({
                "path": path, "filename": os.path.basename(path),
                "folder": os.path.dirname(relative) or "User Library",
                "groups": (ALIKE_GROUP,),
                "reason": sound_match_dialog.alike_reason(example, match["similarity"]),
            })
        if not added:
            self._alike_view = None
            self._render(preserve_view=False)
            self.status.set(f"No other fingerprinted sounds match {name} that aren't already listed.")
            return
        if self.filter_text.get():
            self.filter_text.set("")
            self._cancel_filter()
        self.results = list(self.results) + added
        self._update_groups()
        self.group.set(next(value for value in self.group_box["values"]
                            if value.rsplit(" (", 1)[0] == ALIKE_GROUP))
        self._alike_view = {"name": name, "example": example,
                            "paths": frozenset(item["path"] for item in added)}
        self.page = 0
        self.tree.selection_remove(self.tree.selection())
        self._quiet_selection = ()
        self._render(preserve_view=False)
        self.status.set(
            f"Showing {len(added):,} sound(s) like {name}, added as \u201c{ALIKE_GROUP}\u201d. "
            "Nothing is marked; listen, then mark Favorite or mark for quarantine. "
            "Show all sounds returns to the full list and clears matches you didn't mark."
        )
        paths = tuple(item["path"] for item in self.results)
        self.duration_check.start(lambda paths=paths: paths)

    def send_to_clutter(self, paths=None, *, favorite_paths=()):
        paths = tuple(self.tree.selection()) if paths is None else tuple(paths)
        if not paths:
            self.status.set("Select one or more sounds to send to clutter review.")
            return
        if os.path.abspath(self.library_var.get().strip()) != self.root:
            messagebox.showerror(
                "Clutter review", "The active library changed. Close and reopen this window.",
                parent=self.window,
            )
            return
        self._stop_preview()
        staged = set(paths) & self.clutter_checked

        def closed():
            self._clutter_review_closed()
            self._render()

        self._clutter_review_open = bool(self.owner.review_favorite_suggestions_as_clutter(
            paths, self.root, parent=self.window, on_archived=self._remove_archived,
            on_favorited=self._remove_favorited,
            on_close=closed, archive_paths=staged, start_archive=True,
            favorite_paths=favorite_paths,
        ))

    def _clutter_review_closed(self):
        self._clutter_review_open = False

    def _stage_bloat_choices(self, paths, choice):
        stage = getattr(self.owner, "_stage_bloat_review_choices", None)
        if stage is not None:
            stage(paths, choice)

    def sync_review_choices(self, paths, choice):
        keys = {os.path.normcase(os.path.abspath(path)) for path in paths}
        matching = {item["path"] for item in self.results
                    if os.path.normcase(os.path.abspath(item["path"])) in keys}
        self.checked.difference_update(matching)
        self.clutter_checked.difference_update(matching)
        if choice == "favorite":
            self.checked.update(matching)
        elif choice == "clutter":
            self.clutter_checked.update(matching)
        self._render()

    def _remove_archived(self, paths):
        self._remove_completed(paths, "Quarantined")

    def _remove_favorited(self, paths):
        self._remove_completed(paths, "Added to Favorites")

    def _reconcile_library(self, states):
        if os.path.normcase(os.path.abspath(self.library_var.get().strip())) != os.path.normcase(self.root):
            return
        missing = [path for path, (state, _identity) in states.items() if state == "missing"]
        if missing:
            self._remove_completed(missing, "No longer at the previous location", preserve_selection=True)

    def _next_after(self, paths):
        """The nearest row left in the current group once `paths` are done, so review continues there."""
        done = {os.path.normcase(os.path.abspath(path)) for path in paths}
        rows = [item["path"] for item in self._filtered()]
        positions = [index for index, path in enumerate(rows)
                     if os.path.normcase(os.path.abspath(path)) in done]
        if not positions:
            return None
        remaining = [(index, path) for index, path in enumerate(rows)
                     if os.path.normcase(os.path.abspath(path)) not in done]
        after = [path for index, path in remaining if index > positions[0]]
        before = [path for index, path in remaining if index < positions[0]]
        return after[0] if after else (before[-1] if before else None)

    def _continue_at(self, path):
        """Select `path` without playing it and return a short note for the status line."""
        rows = [item["path"] for item in self._filtered()]
        if path not in rows:
            return ""
        self.page = rows.index(path) // self.PAGE_SIZE
        self._render(preserve_view=False)
        self._quiet_selection = (path,)
        self.tree.selection_set(path)
        self.tree.focus(path)
        self.tree.see(path)
        return f" Next: {os.path.basename(path)}."

    def _remove_completed(self, paths, action, *, preserve_selection=False):
        if not self.window.winfo_exists():
            return
        moved = {os.path.normcase(os.path.abspath(path)) for path in paths}
        selected = {os.path.normcase(os.path.abspath(path)) for path in self.tree.selection()}
        following = None if preserve_selection and selected - moved else self._next_after(paths)
        present = {
            os.path.normcase(os.path.abspath(item["path"])) for item in self.results
        } | {
            os.path.normcase(os.path.abspath(path)) for path in self.checked | self.clutter_checked
        }
        moved.intersection_update(present)
        if not moved:
            return
        self.results = [
            item for item in self.results
            if os.path.normcase(os.path.abspath(item["path"])) not in moved
        ]
        self.checked = {
            path for path in self.checked
            if os.path.normcase(os.path.abspath(path)) not in moved
        }
        self.clutter_checked = {
            path for path in self.clutter_checked
            if os.path.normcase(os.path.abspath(path)) not in moved
        }
        self._update_groups()
        self._render()
        if moved:
            self.status.set(f"{action}: {len(moved):,} sound(s); unfinished choices remain in the list."
                            + (self._continue_at(following) if following else ""))

    def _run(self, operation, label, *, scanning=False, cancellable=False, lease=None):
        self._library_monitor.invalidate()
        self.progress_messages = queue.SimpleQueue()
        self._set_busy(True, scanning or cancellable)
        self.status.set(label)

        def worker():
            reported = False
            try:
                try:
                    result = operation()
                except (OSError, ValueError, TypeError, KeyError, RuntimeError,
                        sqlite3.Error, favorite_suggestions.ScanCancelled) as error:
                    self.messages.put((None, error))
                else:
                    self.messages.put((result, None))
                reported = True
            finally:
                if not reported:
                    self.messages.put((None, RuntimeError(
                        f"Unexpected error in Favorites operation: {sys.exc_info()[1]}"
                    )))

        try:
            thread = gui_theme.start_background_job(
                self.window, worker, lease=lease,
                cancel=self.cancel_event.set if scanning or cancellable else None,
            )
        except RuntimeError as error:
            self._set_busy(False)
            self.status.set("Could not start the Favorites action.")
            messagebox.showerror("Favorites", str(error), parent=self.window)
            return False
        if thread is None:
            self._set_busy(False)
            self.status.set("The application is closing; no new action was started.")
            return False
        self.window.after(30, lambda: self._finish(scanning, cancellable))
        return True

    def _restore_pending_words(self):
        if self._pending_word_change is not None:
            self.words, self.method, previous_chosen = self._pending_word_change
            FavoriteSuggestionsDialog.chosen_words = previous_chosen
            self._pending_word_change = None
            self._refresh_intro()

    def _finish(self, scanning, cancellable=False):
        self._favorites = None
        latest = None
        try:
            while True:
                latest = self.progress_messages.get_nowait()
        except queue.Empty:
            pass
        if latest is not None and not (scanning and self.cancel_event.is_set()):
            if str(self.progress_bar.cget("mode")) != "determinate":
                self.progress_bar.stop()
            self.progress_bar.configure(
                mode="determinate", maximum=latest.total, value=latest.completed,
            )
            self.status.set(format_progress(latest))
        try:
            result, error = self.messages.get_nowait()
        except queue.Empty:
            self.window.after(30, lambda: self._finish(scanning, cancellable))
            return
        self._set_busy(False)
        if (scanning or cancellable) and error is None and self.cancel_event.is_set():
            error = favorite_suggestions.ScanCancelled()
        if error is not None:
            if scanning:
                self._restore_pending_words()
            else:
                self._requested_method = None
            if isinstance(error, favorite_suggestions.ScanCancelled):
                self.status.set("Search stopped. Previous suggestions are unchanged.")
            elif isinstance(error, favorite_suggestions.BatchConflictError):
                self.status.set("Recovery needs manual review.")
                if ask_confirm(
                    self.window, "Favorites recovery needs review",
                    f"{error}\n\nCheck your Favorites in Live. You can dismiss this "
                    "recovery record to allow new batches, but its changes cannot "
                    "then be undone here. Dismissing does not change Favorites.",
                    "Dismiss recovery record",
                ):
                    self._write("forget")
            else:
                self.status.set("Could not complete the Favorites action.")
                messagebox.showerror("Favorites", str(error), parent=self.window)
            return
        if scanning:
            self._pending_word_change = None
            self._has_searched = True
            self._alike_view = None
            self._stage_bloat_choices(self.checked | self.clutter_checked, None)
            self.results = result
            self.durations = {}
            self.checked.clear()
            self.clutter_checked.clear()
            self.group.set("All suggestions")
            self._update_groups()
            self.page = 0
            self.status.set(
                "Mark sounds as Favorite or mark for quarantine, then review your choices."
                if result else
                "No suggestions found. Add Favorites in Live, or use Search options to search by name."
            )
            paths = tuple(item["path"] for item in result)
            self.duration_check.start(lambda paths=paths: paths)
        else:
            action, count, paths = result
            if action == "learn":
                self._show_learned_words(count)
            elif action == "forget":
                self.status.set("Recovery record dismissed; Favorites were not changed.")
            else:
                following = self._next_after(paths) if action == "add" else None
                if action == "add":
                    self._stage_bloat_choices(paths, None)
                    record = getattr(self.owner, "_record_bloat_favorites", None)
                    if record is not None:
                        record(paths)
                    self.results = [item for item in self.results if item["path"] not in paths]
                    self._update_groups()
                    self.checked.difference_update(paths)
                self.status.set(
                    f"Added {count:,} sound(s). Existing Favorites were not changed."
                    if action == "add" else f"Undid {count:,} sound(s)."
                )
                if count:
                    self.status.set(
                        self.status.get() + " Reopen Live and allow time for Favorites to update; "
                        "then check them in Live." + (" " + undo_hint("favorites") if action == "add" else "")
                    )
                self.owner.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
                if following:
                    self._render()
                    self.status.set(self.status.get() + self._continue_at(following))
                    return
        self._render(preserve_view=not scanning)

    def _update_groups(self):
        selected = self.group.get().rsplit(" (", 1)[0]
        counts = {name: sum(name in item["groups"] for item in self.results)
                  for name in (*favorite_suggestions.GROUPS, ALIKE_GROUP)}
        live_types = Counter(group for item in self.results for group in item["groups"]
                             if group.startswith(favorite_suggestions.LIVE_TYPE_PREFIX))
        counts.update(sorted(live_types.items(), key=lambda pair: (-pair[1], pair[0])))
        labels = {name: f"{name} ({count:,})" for name, count in counts.items() if count}
        self.group_box["values"] = ("All suggestions", *labels.values())
        self.group.set(labels.get(selected, "All suggestions"))

    def scan(self, *, confirm_checked=True):
        if self.busy:
            return
        if confirm_checked and (self.checked or self.clutter_checked) and not ask_confirm(
            self.window, "Find new suggestions",
            "A new search clears your marked sounds. Continue?",
            "Search again",
        ):
            return
        self.cancel_event = threading.Event()
        words = self.words
        return self._run(
            lambda: favorite_suggestions.suggest(
                self.root, self.cancel_event, words=words,
                include_sound_matches=self.method != "name",
                progress_callback=self.progress_messages.put,
            ),
            "Loading indexed files for suggestions…", scanning=True,
        )

    def choose_words(self):
        if self.busy:
            return
        self.cancel_event = threading.Event()
        cancel_event = self.cancel_event
        started = self._run(
            lambda: ("learn", favorite_suggestions.learn_words(self.root, cancel_event), ()),
            "Looking for words your Favorites share…", cancellable=True,
        )
        if started is False:
            self._requested_method = None

    def change_search(self):
        if self.busy:
            return
        method = choose_search_method(self.window)
        if method is None:
            return
        if method == "sound":
            self._apply_words((), method=method)
        else:
            self._requested_method = method
            self.choose_words()

    INTRO = "Find sounds based on your Favorites."

    def _refresh_intro(self):
        method = {"sound": "Searching by sound.", "name": "Searching by name.",
                  "both": "Searching by sound and name."}[self.method]
        self.intro.configure(text=f"{self.INTRO} {method}" + (
            f" Name words: {', '.join(self.words)}." if self.words else ""
        ))

    def _show_learned_words(self, learned):
        self.status.set("Choose words to add to the search, or cancel to keep the current search.")
        method, self._requested_method = self._requested_method, None
        selected = self.words or FavoriteSuggestionsDialog.chosen_words
        suggestions = list(learned["words"])
        available = {item["word"] for item in suggestions}
        suggestions.extend({"word": word, "previously_chosen": True}
                           for word in selected if word not in available)
        clear_help = ("Choose at least one word." if (method or self.method) == "name"
                      else "Clear all to search by sound only.")
        words = word_picker.choose_words(
            self.window, "Words from your Favorites",
            f"These words appear often in the names of your {learned['favorite_count']:,} Live "
            "Favorites and rarely elsewhere in your Library. Change the selected words if you "
            f"like, then choose Search. {clear_help} Choices last until you close the app. "
            "Only file names on this computer are checked.",
            suggestions, selected or tuple(item["word"] for item in learned["words"][:5]),
            example_label="in Favorites",
            empty_message="No shared words stood out yet. Add more Favorites in Live, then try again.",
            use_label="Search",
        )
        if words is None:
            self.status.set("Search words unchanged." if self._has_searched else
                            "Search cancelled. Use Search options to try again.")
            return
        self._apply_words(words, method=method)

    def _apply_words(self, words, *, method=None):
        method = method or ("both" if self.method == "sound" and words else self.method)
        if (words == self.words and method == self.method and self._has_searched) or (
            (self.checked or self.clutter_checked) and not ask_confirm(
                self.window, "Find new suggestions",
                "A new search clears your marked sounds. Continue?", "Search again",
            )
        ):
            self.status.set("Search words unchanged.")
            self._refresh_intro()
            return
        if method == "name" and not words:
            self.status.set("Choose at least one word to search by name.")
            return
        self._pending_word_change = (
            self.words, self.method, FavoriteSuggestionsDialog.chosen_words,
        )
        self.method = method
        self.words = words
        if method != "sound":
            FavoriteSuggestionsDialog.chosen_words = words
        self._refresh_intro()
        if self.scan(confirm_checked=False) is False:
            self._restore_pending_words()

    def stop_scan(self):
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status.set("Stopping after the current check…")

    def _cancel_filter(self, event=None):
        if event is not None and event.widget is not self.window:
            return
        if self._filter_after is not None:
            self.window.after_cancel(self._filter_after)
            self._filter_after = None

    def _filter_changed(self, *_args):
        self._cancel_filter()
        self._filter_after = self.window.after(200, self._apply_filter)

    def _apply_filter_from_key(self, _event=None):
        self._cancel_filter()
        self._apply_filter()
        return "break"

    def _apply_filter(self):
        self._filter_after = None
        if self.busy:
            self._filter_after = self.window.after(200, self._apply_filter)
            return
        self.page = 0
        self._render(preserve_view=False)

    def _filtered(self):
        group = self.group.get().rsplit(" (", 1)[0]
        if self._alike_view is not None:
            rows = [item for item in self.results if item["path"] in self._alike_view["paths"]]
            if not rows:
                self._alike_view = None
        if self._alike_view is None:
            rows = [item for item in self.results
                    if group == "All suggestions" or group in item["groups"]]
        rows = [item for item in rows if item["path"] not in self.skipped]
        self.review_filters.set_paths(item["path"] for item in self.results)
        rows = [item for item in rows if self.review_filters.matches(item["path"])]
        words = self.filter_text.get().casefold().split()
        if words:
            rows = [
                item for item in rows if all(
                    word in (item["filename"] + " " + item["folder"]).casefold()
                    for word in words
                )
            ]
        if self.sort_column == "length":
            known = [item for item in rows if self.durations.get(item["path"]) is not None]
            unknown = [item for item in rows if self.durations.get(item["path"]) is None]
            return (sorted(known, key=lambda item: (self.durations[item["path"]], item["path"].casefold()),
                           reverse=self.sort_reverse)
                    + sorted(unknown, key=lambda item: item["path"].casefold()))
        if self.sort_column == "#0":
            fingerprinted = sound_match_dialog.sound_match.fingerprinted_paths()
            favorites = self._favorite_keys()
            sign = 1 if self.sort_reverse else -1
            return sorted(rows, key=lambda item: (
                sign * gui_theme.mark_rank(item["path"], fingerprinted, favorites),
                item["filename"].casefold(), item["path"].casefold(),
            ))
        def key(item):
            if self.sort_column == "checked":
                return (item["path"] in self.checked, item["path"].casefold())
            if self.sort_column == "clutter":
                return (item["path"] in self.clutter_checked, item["path"].casefold())
            field = "filename" if self.sort_column == "sound" else self.sort_column
            return (item[field].casefold(), item["path"].casefold())
        return sorted(rows, key=key, reverse=self.sort_reverse)

    def _favorite_keys(self):
        """Favorites for the star marks; read once and again after each scan or write finishes."""
        if getattr(self, "_favorites", None) is None:
            self._favorites = gui_theme.favorite_keys(self.root)
        return self._favorites

    def _render(self, *, preserve_view=True):
        rows = self._filtered()
        pages = max(1, (len(rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        old_page = self.page
        self.page = max(0, min(self.page, pages - 1))
        preserve_view = preserve_view and self.page == old_page
        vertical = self.tree.yview()[0]
        horizontal = self.tree.xview()[0]
        previous_rows = self.tree.get_children()
        top_row = (
            previous_rows[min(round(vertical * len(previous_rows)), len(previous_rows) - 1)]
            if previous_rows else None
        )
        selected = set(self.tree.selection())
        self._selected_paths.difference_update(previous_rows)
        self._selected_paths.update(selected)
        self._selected_paths.intersection_update(
            item["path"] for item in self.results if item["path"] not in self.skipped
        )
        if selected and self._quiet_selection is None:
            self._quiet_selection = tuple(self.tree.selection())
        focused = self.tree.focus()
        self.tree.delete(*self.tree.get_children())
        visible_selected = []
        visible_paths = set()
        fingerprinted = sound_match_dialog.sound_match.fingerprinted_paths() if rows else frozenset()
        favorites = self._favorite_keys() if rows else frozenset()
        for item in rows[self.page * self.PAGE_SIZE:(self.page + 1) * self.PAGE_SIZE]:
            self.tree.insert("", "end", iid=item["path"], values=(
                "[x]" if item["path"] in self.checked else "[ ]",
                "[x]" if item["path"] in self.clutter_checked else "[ ]",
                item["filename"], format_duration(self.durations.get(item["path"])),
                item["reason"], item["folder"],
            ), **gui_theme.fingerprint_mark(self.tree, item["path"], fingerprinted, favorites))
            visible_paths.add(item["path"])
            if item["path"] in self._selected_paths:
                visible_selected.append(item["path"])
        self.tree.selection_set(visible_selected)
        if not preserve_view:
            self.tree.yview_moveto(0)
        if focused in visible_paths:
            self.tree.focus(focused)
            if not preserve_view:
                self.tree.see(focused)
        if preserve_view:
            current_rows = self.tree.get_children()
            if top_row in current_rows:
                vertical = current_rows.index(top_row) / len(current_rows)
            self.tree.yview_moveto(vertical)
            self.tree.xview_moveto(horizontal)
        titles = {"checked": "Favorite", "clutter": "Quarantine", "sound": "Sound",
                  "length": "Length", "reason": "Why suggested", "folder": "Folder"}
        for column, title in titles.items():
            indicator = (" v" if self.sort_reverse else " ^") if column == self.sort_column else " <>"
            self.tree.heading(column, text=title + indicator)
        gui_theme.fingerprint_heading(self.tree, self.sort_reverse if self.sort_column == "#0" else None)
        if self._alike_view is not None and not self.show_all_button.winfo_manager():
            self.show_all_button.pack(side="left", padx=(0, 6), before=self.group_box)
        elif self._alike_view is None:
            self.show_all_button.pack_forget()
        if self._alike_view is not None:
            self.original_preview.set_path(self._alike_view["example"])
            if not self.original_preview.winfo_manager():
                self.original_preview.pack(
                    fill="x", padx=12, pady=(0, 4), before=self._results_frame,
                )
        else:
            self.original_preview.pack_forget()
            self.original_preview.set_path(None)
        self.count.set(f"{len(rows):,} shown · {len(self.checked):,} favorite · "
                       f"{len(self.clutter_checked):,} quarantine (all results)")
        self.review_filters.set_counts(
            len(rows), len(self.results),
            sum(self.durations.get(item["path"]) is None for item in rows),
        )
        self.page_text.set(f"Page {self.page + 1:,} of {pages:,}")
        if not self.busy:
            self.select_all_button.configure(state="normal" if rows else "disabled")
            self.previous.configure(state="normal" if self.page else "disabled")
            self.next.configure(state="normal" if self.page + 1 < pages else "disabled")
            self.add_button.configure(state="normal" if self.checked or self.clutter_checked else "disabled")

    def _durations_ready(self, durations):
        self.durations = durations
        self._render()

    def _durations_updated(self, durations):
        self.durations.update(durations)
        for path in self.tree.get_children():
            if path in durations:
                self.tree.set(path, "length", format_duration(durations[path]))
        if self.review_filters.has_length_limits:
            self._apply_filter()

    def _sort(self, column):
        self.sort_reverse = not self.sort_reverse if self.sort_column == column else False
        self.sort_column = column
        self.page = 0
        self._render(preserve_view=False)

    def _change_group(self, _event):
        self._alike_view = None
        self.page = 0
        self._render(preserve_view=False)

    def _unmarked_alike(self, keep=()):
        """Sound-alike rows found only by Find sounds like this and not marked; `keep` stays."""
        marked = self.checked | self.clutter_checked | set(keep)
        return {item["path"] for item in self.results
                if item["groups"] == (ALIKE_GROUP,) and item["path"] not in marked}

    def _drop_unmarked_alike(self, keep=()):
        drop = self._unmarked_alike(keep)
        if drop:
            self.results = [item for item in self.results if item["path"] not in drop]
            self._update_groups()
        return len(drop)

    def show_all_sounds(self):
        example = self._alike_view["example"] if self._alike_view else None
        self._alike_view = None
        if self.filter_text.get():
            self.filter_text.set("")
            self._cancel_filter()
        removed = self._drop_unmarked_alike()
        self.group.set("All suggestions")
        focused = self.tree.focus()
        rows = [item["path"] for item in self._filtered()]
        self.page = rows.index(focused) // self.PAGE_SIZE if focused in rows else 0
        self._render(preserve_view=False)
        if not self.tree.selection() and example in self.tree.get_children():
            self._quiet_selection = (example,)
            self.tree.selection_set(example)
            self.tree.focus(example)
        kept = sum(item["groups"] == (ALIKE_GROUP,) for item in self.results)
        self.status.set(
            "Showing all suggestions."
            + (f" Cleared {removed:,} sound-alike match(es) you didn't mark." if removed else "")
            + (f" {kept:,} marked sound-alike match(es) stay listed." if kept else "")
        )

    def _turn(self, offset):
        self.page += offset
        self._render(preserve_view=False)

    def _toggle_checkbox(self, event):
        if self.busy or self.tree.identify_region(event.x, event.y) != "cell":
            return
        column = self.tree.identify_column(event.x)
        if column not in ("#1", "#2"):
            return
        path = self.tree.identify_row(event.y)
        if path:
            selected = self.checked if column == "#1" else self.clutter_checked
            opposite = self.clutter_checked if column == "#1" else self.checked
            if path in selected:
                selected.remove(path)
                self._stage_bloat_choices((path,), None)
            else:
                selected.add(path)
                opposite.discard(path)
                self._stage_bloat_choices((path,), "favorite" if column == "#1" else "clutter")
            self._render()
        return "break"

    def check_selected(self):
        if self.busy:
            return
        selection = set(self.tree.selection())
        if not selection:
            self.status.set("Select one or more sounds first.")
            return
        if selection <= self.checked:
            self.checked.difference_update(selection)
            self._stage_bloat_choices(selection, None)
        else:
            self.checked.update(selection)
            self.clutter_checked.difference_update(selection)
            self._stage_bloat_choices(selection, "favorite")
        self._render()

    def check_selected_clutter(self):
        if self.busy:
            return
        selection = set(self.tree.selection())
        if not selection:
            self.status.set("Select one or more sounds first.")
            return
        if selection <= self.clutter_checked:
            self.clutter_checked.difference_update(selection)
            self._stage_bloat_choices(selection, None)
        else:
            self.clutter_checked.update(selection)
            self.checked.difference_update(selection)
            self._stage_bloat_choices(selection, "clutter")
        self._render()

    def skip_selected(self):
        if self.busy:
            return
        paths = set(self.tree.selection())
        if not paths:
            self.status.set("Select a sound to skip for this review.")
            return
        self.skipped.update(paths)
        self.checked.difference_update(paths)
        self.clutter_checked.difference_update(paths)
        self._stage_bloat_choices(paths, None)
        self._stop_preview()
        self._render()
        self.status.set(
            f"Skipped {len(paths):,} sound(s) for this review only. No preference saved and nothing moved."
        )

    def show_skipped(self):
        if self.busy:
            return
        self.skipped.clear()
        self._render()
        self.status.set("Skipped sounds are visible again.")

    def play(self):
        selected = self.tree.selection()
        if len(selected) != 1:
            self.status.set("Select one sound to play.")
            return
        try:
            external = self.preview.play(selected[0])
        except (OSError, ValueError) as error:
            messagebox.showerror("Play sound", str(error), parent=self.window)
        else:
            if external:
                self.status.set("Playback opened in your default player; stop it there.")
            else:
                self.status.set(f"Playing {os.path.basename(selected[0])}.")

    def _play_original(self, path):
        if self.busy or self._clutter_review_open:
            self.status.set("Wait until the current action finishes before playing a sound.")
            return
        self.auto_play.update((), False)
        try:
            external = self.preview.play(path)
        except (OSError, ValueError) as error:
            messagebox.showerror("Play original", str(error), parent=self.window)
        else:
            self.status.set("Playback opened in your default player; stop it there." if external else
                            f"Playing original: {os.path.basename(path)}.")

    def _seek_original(self, path, seconds):
        self.auto_play.update((), False)
        self._seek_waveform(path, seconds)

    def _autoplay_selection(self, _event=None):
        if self.busy or self._clutter_review_open:
            return
        try:
            path = self.auto_play.update(self.tree.selection(), True)
        except (OSError, ValueError) as error:
            self.status.set(autoplay_error_message(error))
        else:
            if path:
                self.status.set(f"Playing {os.path.basename(path)}. Click the waveform to jump.")

    def _seek_waveform(self, path, seconds):
        if self.busy or self._clutter_review_open:
            self.status.set("Wait until the current action finishes before playing a sound.")
            return
        try:
            self.preview.seek(path, seconds)
        except (OSError, ValueError) as error:
            self.status.set(f"Could not play from that point: {error}")
        else:
            self.status.set(f"Playing from {format_duration(seconds)}.")

    def _selection_changed(self, _event=None):
        sound_match_dialog.update_find_alike_button(self.alike_button, self.tree.selection(), self.busy)
        self.waveform.select(self.tree.selection())
        if self._quiet_selection is not None and tuple(self.tree.selection()) == self._quiet_selection:
            return
        self._quiet_selection = None
        self._autoplay_selection()

    def _selection_clicked(self, event):
        row = self.tree.identify_row(event.y)
        if (row and self.tree.selection() == (row,)
                and self.tree.identify_column(event.x) not in ("#1", "#2")):
            self._quiet_selection = None
            self._autoplay_selection()

    def _write(self, action):
        if os.path.abspath(self.library_var.get().strip()) != self.root:
            messagebox.showerror("Favorites", "The active library changed. Close and reopen this window.",
                                 parent=self.window)
            return
        lease = gui_theme.claim_library_job(self.window, "Favorite suggestions")
        if lease is None:
            return
        paths = tuple(self.checked)
        if action == "add":
            operation = lambda: (action, favorite_suggestions.add_favorites(self.root, paths), paths)
            label = f"Updating {len(paths):,} checked sound(s). Saving cannot be stopped once started."
        elif action == "undo":
            operation = lambda: (action, favorite_suggestions.undo_last_batch(self.root), paths)
            label = "Undoing the last batch. Saving cannot be stopped once started."
        else:
            operation = lambda: (action, favorite_suggestions.forget_interrupted_batch(self.root), paths)
            label = "Dismissing the recovery record…"
        self._run(operation, label, lease=lease)

    def add(self):
        if not self.checked:
            return
        if ask_confirm(
            self.window, "Add to Live Favorites",
            f"Add {len(self.checked):,} checked sound(s) to Live's red Favorites? "
            "Already-favorited sounds stay unchanged. Close Live before updating.",
            "Add to Favorites",
        ):
            self._write("add")

    def review_choices(self):
        if not self.checked and not self.clutter_checked:
            self.status.set("Mark sounds as Favorite or clutter first.")
            return
        self._stop_preview()
        open_review_choices(
            self.window, self.checked, self.clutter_checked,
            on_favorites=self.add,
            on_clutter=lambda: self.send_to_clutter(self.clutter_checked),
            on_combined=lambda: self.send_to_clutter(
                self.clutter_checked, favorite_paths=tuple(self.checked),
            ),
        )

    def undo(self):
        if ask_confirm(
            self.window, "Undo Favorites batch",
            "Remove only the Favorites added by the last suggestion batch? "
            "Close Live first. Undo stops if the affected metadata has changed.",
            "Undo batch",
        ):
            self._write("undo")

    def close(self):
        if self.busy:
            self.status.set(
                "Wait for the current action to finish, or use Stop search."
                if self.cancel_button.winfo_manager() else
                "Wait for saving or recovery to finish. This action cannot be stopped safely."
            )
            return
        self._cancel_filter()
        self._stop_preview()
        if getattr(self.owner, "_favorite_suggestions", None) is self and (self.checked or self.clutter_checked):
            self.window.withdraw()
        else:
            self.window.destroy()
