"""Shared, view-only filters for sound-review lists."""
import math
import os
import tkinter as tk
from tkinter import ttk

from audio_duration import DurationCheck
import gui_theme


def length_bounds(minimum, maximum):
    try:
        bounds = tuple(float(value) if value.strip() else None for value in (minimum, maximum))
    except ValueError:
        raise ValueError("enter seconds, such as 2.5, or leave lengths blank.") from None
    if any(value is not None and (not math.isfinite(value) or value < 0) for value in bounds):
        raise ValueError("enter zero or a positive number of seconds.")
    if bounds[0] is not None and bounds[1] is not None and bounds[0] > bounds[1]:
        raise ValueError("minimum seconds cannot exceed maximum seconds.")
    return bounds


class ReviewFilters(tk.Frame):
    def __init__(self, parent, on_change, *, textvariable=None, show_text=True,
                 duration_for=None, scope_note="Filters do not clear pending choices."):
        theme = gui_theme.THEME
        super().__init__(parent, bg=theme["bg_dark"])
        self.on_change = on_change
        self.duration_for = duration_for
        self.paths = ()
        self.durations = {}
        self._length_paths = None
        self._timer = None
        self.enabled = True
        self.open = False
        self.advanced = ("", "All formats", None, None)
        self.text = textvariable if textvariable is not None else tk.StringVar(self)
        self.words = tuple(self.text.get().casefold().split())
        self.folder = tk.StringVar(self)
        self.format = tk.StringVar(self, value="All formats")
        self.minimum = tk.StringVar(self)
        self.maximum = tk.StringVar(self)
        self.feedback = tk.StringVar(self, value=scope_note)
        self.scope_note = scope_note
        self.error = False
        self.controls = []

        def entry(parent, variable, width):
            widget = tk.Entry(
                parent, textvariable=variable, width=width, bg=theme["bg_field"],
                fg=theme["fg_light"], insertbackground=theme["fg_light"],
                disabledbackground=theme["bg_field"], disabledforeground=theme["fg_muted"],
                selectbackground=theme["tag_enabled"], selectforeground="#101014",
                relief="flat", highlightthickness=1, highlightbackground=theme["border"],
                highlightcolor=theme["tag_enabled"],
            )
            widget.bind("<Return>", lambda _event: self.apply_advanced())
            widget.bind("<KP_Enter>", lambda _event: self.apply_advanced())
            self.controls.append(widget)
            return widget

        def button(parent, text, command):
            widget = tk.Button(
                parent, text=text, command=command, bd=0, padx=8,
                bg=theme["btn_secondary"], fg=theme["fg_light"],
                activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"],
            )
            self.controls.append(widget)
            return widget

        def label(parent, text):
            return tk.Label(parent, text=text, bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w")

        row = tk.Frame(self, bg=theme["bg_dark"])
        row.pack(fill="x")
        self.advanced_button = button(row, "Advanced filters", self.toggle)
        self.advanced_button.pack(side="right", padx=(6, 0))
        if show_text:
            label(row, "Filter:").pack(side="left")
            self.entry = entry(row, self.text, 16)
            self.entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
            self.entry.bind("<Return>", lambda _event: self.notify())
            self.entry.bind("<KP_Enter>", lambda _event: self.notify())
        self.panel = tk.Frame(self, bg=theme["bg_dark"])
        folder_row = tk.Frame(self.panel, bg=theme["bg_dark"])
        folder_row.pack(fill="x", pady=(5, 3))
        label(folder_row, "Folder contains:").pack(side="left")
        self.folder_entry = entry(folder_row, self.folder, 18)
        self.folder_entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
        limits = tk.Frame(self.panel, bg=theme["bg_dark"])
        limits.pack(fill="x", pady=(0, 3))
        label(limits, "Format:").pack(side="left")
        self.format_box = ttk.Combobox(
            limits, textvariable=self.format, state="readonly", width=10, values=("All formats",),
            style="ReviewFilter.TCombobox", name="review_filter_format",
        )
        style = ttk.Style(self)
        style.configure(
            "ReviewFilter.TCombobox", fieldbackground=theme["bg_field"], foreground=theme["fg_light"],
            background=theme["btn_secondary"], arrowcolor=theme["fg_light"], bordercolor=theme["border"],
        )
        style.map(
            "ReviewFilter.TCombobox",
            fieldbackground=[("disabled", theme["bg_panel"]), ("!disabled", theme["bg_field"])],
            foreground=[("disabled", theme["fg_muted"]), ("!disabled", theme["fg_light"])],
            background=[("active", theme["btn_secondary_hover"]), ("!active", theme["btn_secondary"])],
            selectbackground=[("!disabled", theme["tag_enabled"])],
            selectforeground=[("!disabled", "#101014")],
        )
        for option, value in (
            ("background", theme["bg_field"]), ("foreground", theme["fg_light"]),
            ("selectBackground", theme["tag_enabled"]), ("selectForeground", "#101014"),
        ):
            self.format_box.option_add(f"*review_filter_format*Listbox.{option}", value)
        self.controls.append(self.format_box)
        self.format_box.pack(side="left", padx=(4, 8))
        label(limits, "Min seconds:").pack(side="left")
        self.minimum_entry = entry(limits, self.minimum, 7)
        self.minimum_entry.pack(side="left", padx=(4, 8))
        label(limits, "Max seconds:").pack(side="left")
        self.maximum_entry = entry(limits, self.maximum, 7)
        self.maximum_entry.pack(side="left", padx=(4, 0))
        actions = tk.Frame(self.panel, bg=theme["bg_dark"])
        actions.pack(fill="x", pady=(0, 3))
        self.apply_button = button(actions, "Apply filters", self.apply_advanced)
        self.apply_button.pack(side="left")
        self.reset_button = button(actions, "Reset advanced filters", self.reset_advanced)
        self.reset_button.pack(side="left", padx=6)
        self.message = tk.Label(
            self, textvariable=self.feedback, bg=theme["bg_dark"], fg=theme["fg_muted"],
            anchor="w", justify="left", wraplength=500,
        )
        self.message.pack(fill="x", pady=(2, 0))
        self.message.bind("<Configure>", lambda event: self.message.configure(wraplength=max(1, event.width)))
        self.length_check = None
        self._text_trace = self.text.trace_add("write", self._text_changed)
        self.bind("<Destroy>", self._destroy, add="+")
        self.update_idletasks()
        owner = self.winfo_toplevel()
        width, height = owner.minsize()
        owner.minsize(width, min(height + self.winfo_reqheight(), max(360, owner.winfo_screenheight() - 100)))

    @property
    def has_length_limits(self):
        return any(value is not None for value in self.advanced[2:])

    def set_enabled(self, enabled):
        self.enabled = enabled
        for control in self.controls:
            control.configure(state=("readonly" if isinstance(control, ttk.Combobox) else "normal")
                              if enabled else "disabled")

    def toggle(self):
        if not self.enabled:
            return
        owner = self.winfo_toplevel()
        self.open = not self.open
        if self.open:
            self.panel.pack(fill="x", before=self.message)
            self.update_idletasks()
            self._minimum_before = owner.minsize()
            extra = self.panel.winfo_reqheight()
            owner.minsize(self._minimum_before[0], min(
                self._minimum_before[1] + extra, max(360, owner.winfo_screenheight() - 100),
            ))
        else:
            self.panel.pack_forget()
            owner.minsize(*self._minimum_before)
        self._update_button()

    def _update_button(self):
        self.advanced_button.configure(text=(
            "Hide advanced filters" if self.open else
            "Advanced filters (active)" if self.advanced != ("", "All formats", None, None)
            else "Advanced filters"
        ))

    def set_paths(self, paths):
        paths = tuple(dict.fromkeys(paths))
        if paths == self.paths:
            return
        self.paths = paths
        self.format_box.configure(values=(
            "All formats", *sorted({os.path.splitext(path)[1].lower() for path in paths
                                    if os.path.splitext(path)[1]}),
        ))
        if self.has_length_limits:
            self._start_lengths()

    def duration(self, path):
        return self.duration_for(path) if self.duration_for is not None else self.durations.get(path)

    def matches(self, path, text=""):
        if any(word not in (text + " " + path).casefold() for word in self.words):
            return False
        folder, extension, minimum, maximum = self.advanced
        if folder and folder not in os.path.dirname(path).casefold():
            return False
        if extension != "All formats" and os.path.splitext(path)[1].lower() != extension:
            return False
        duration = self.duration(path)
        return (duration is None or (
            (minimum is None or duration >= minimum) and (maximum is None or duration <= maximum)
        ))

    def set_counts(self, shown, total, unknown=0):
        if not self.error:
            text = f"Showing {shown:,} of {total:,}. {self.scope_note}"
            if self.has_length_limits and unknown:
                text += f" {unknown:,} unknown lengths kept."
            self.feedback.set(text)

    def apply_advanced(self):
        if not self.enabled:
            return "break"
        try:
            bounds = length_bounds(self.minimum.get(), self.maximum.get())
        except ValueError as error:
            self.error = True
            self.feedback.set(f"Could not apply filters: {error}")
            return "break"
        self.error = False
        self.advanced = (self.folder.get().strip().casefold(), self.format.get(), *bounds)
        self._update_button()
        self._start_lengths()
        self.notify()
        return "break"

    def reset_advanced(self):
        self.folder.set("")
        self.format.set("All formats")
        self.minimum.set("")
        self.maximum.set("")
        self.apply_advanced()

    def _start_lengths(self):
        if not self.has_length_limits:
            if self.length_check is not None:
                self.length_check.stop()
            return
        if self.duration_for is not None or not self.paths:
            return
        if self.length_check is None:
            self.length_check = DurationCheck(
                self, self._lengths_ready, on_update=self._lengths_ready, compact=True,
            )
            self.length_check.frame.pack(fill="x")
        if self._length_paths != self.paths:
            self._length_paths = self.paths
            self.length_check.start(lambda: self.paths)

    def _lengths_ready(self, durations):
        self.durations.update(durations)
        self.notify()

    def _text_changed(self, *_args):
        self.words = tuple(self.text.get().casefold().split())
        if self._timer is not None:
            self.after_cancel(self._timer)
        self._timer = self.after(200, self.notify)

    def notify(self):
        if self._timer is not None:
            self.after_cancel(self._timer)
            self._timer = None
        if self.enabled:
            self.on_change()
        return "break"

    def _destroy(self, event):
        if event.widget is self:
            self.text.trace_remove("write", self._text_trace)
            if self._timer is not None:
                self.after_cancel(self._timer)
                self._timer = None


class TreeReviewFilters(ReviewFilters):
    """Detach rows for display only; restore the full set before sorting or rebuilding."""

    def __init__(self, parent, tree, path_for, **options):
        self.tree = tree
        self.path_for = path_for
        self.rows = []
        self.hidden_selection = set()
        super().__init__(parent, self.apply, **options)

    def paths_for(self, row):
        paths = self.path_for(row)
        return (paths,) if isinstance(paths, str) else tuple(paths)

    def restore(self):
        existing = [row for row in self.rows if self.tree.exists(row)]
        known = set(existing)
        existing.extend(row for row in self.tree.get_children() if row not in known)
        for index, row in enumerate(existing):
            self.tree.move(row, "", index)

    def reset(self):
        self.restore()
        self.rows = []
        self.hidden_selection.clear()
        self._length_paths = None
        self.durations.clear()
        self.paths = ()

    def apply(self):
        self.restore()
        self.refresh()

    def refresh(self):
        selected = set(self.tree.selection()) | self.hidden_selection
        self.rows = list(self.tree.get_children())
        self.set_paths(path for row in self.rows for path in self.paths_for(row))
        visible, unknown = [], 0
        for row in self.rows:
            paths = self.paths_for(row)
            text = " ".join(str(value) for value in self.tree.item(row, "values"))
            matching = [path for path in paths if self.matches(path, text)]
            if matching:
                visible.append(row)
                unknown += self.has_length_limits and any(self.duration(path) is None for path in matching)
            else:
                self.tree.detach(row)
        visible_set = set(visible)
        self.hidden_selection = selected.difference(visible_set).intersection(self.rows)
        selection = tuple(row for row in visible if row in selected)
        if set(self.tree.selection()) != set(selection):
            self.tree.selection_set(selection)
        self.set_counts(len(visible), len(self.rows), unknown)
