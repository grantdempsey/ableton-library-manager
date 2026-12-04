"""Personal folder priorities affect review presentation, never cleanup evidence."""
import os
import tkinter as tk
from tkinter import ttk

import gui_theme


KINDS = ("One-Shots", "Loops")
PRIORITIES = ("Review first", "Normal", "Review last")
ALL_PRIORITIES = "All priorities"
CONFIG_KEY = "CLUTTER_REVIEW_PRIORITIES"
FOLDERS = {
    "One-Shots": (
        "808 Sub Bass", "Bass", "Bells & Mallets", "Brass & Winds",
        "Cinematic & Ambience", "Claps", "Cymbals & Crashes", "Foley",
        "Glitches & Micro-Percussion", "Guitar", "Hi-Hats", "Keys & Piano",
        "Kicks", "Melodic & Synth One-Shots", "Nature", "Needs review",
        "Other One-Shots", "Percussion", "Snares", "Sound Fx",
        "Strings & Orchestral", "Toms", "Vocals & Chants",
    ),
    "Loops": (
        "Bass & Low End", "Drums & Percussion", "FX, Texture & Ambience",
        "Kits, Stems & Phrases", "Melodic & Harmonic", "Needs review", "Vocals",
    ),
}


def validate(settings: object) -> dict[str, dict[str, str]]:
    if not isinstance(settings, dict) or any(kind not in KINDS for kind in settings):
        raise ValueError("Review priorities must contain only One-Shots and Loops settings.")
    result = {}
    for kind in KINDS:
        folders = settings.get(kind, {})
        if not isinstance(folders, dict):
            raise ValueError("Review priorities must map folder names to priorities.")
        seen = set()
        for folder, priority in folders.items():
            if (not isinstance(folder, str) or not folder.strip()
                    or folder != folder.strip() or folder in (".", "..")
                    or "/" in folder or "\\" in folder
                    or not isinstance(priority, str) or priority not in PRIORITIES):
                raise ValueError("Choose a folder name and Review first, Normal, or Review last.")
            if folder.casefold() in seen:
                raise ValueError(f"Review priorities contain the same folder twice: {folder}")
            seen.add(folder.casefold())
        result[kind] = dict(folders)
    return result


def starter() -> dict[str, dict[str, str]]:
    settings = {kind: {} for kind in KINDS}
    for kind, first, last in (
        ("One-Shots",
         ("808 Sub Bass", "Melodic & Synth One-Shots", "Needs review", "Other One-Shots", "Sound Fx"),
         ("Bells & Mallets", "Brass & Winds", "Cinematic & Ambience", "Foley",
          "Glitches & Micro-Percussion", "Guitar", "Keys & Piano", "Nature",
          "Strings & Orchestral", "Vocals & Chants")),
        ("Loops", ("Kits, Stems & Phrases", "Needs review"),
         ("FX, Texture & Ambience", "Vocals")),
    ):
        settings[kind].update((folder, PRIORITIES[0]) for folder in first)
        settings[kind].update((folder, PRIORITIES[2]) for folder in last)
    return settings


def sound_folder(path: str, library_root: str, loop_layout) -> tuple[str, str] | None:
    try:
        parts = os.path.relpath(os.path.abspath(path), os.path.abspath(library_root)).split(os.sep)
    except ValueError:
        return None  # A different drive has no category relative to this library.
    if len(parts) < 4 or parts[0].casefold() != "samples":
        return None
    kind = next((kind for kind in KINDS if parts[1].casefold() == kind.casefold()), None)
    if kind is None:
        return None
    position = 2
    if kind == "Loops":
        if "role" not in loop_layout:
            return None
        position += loop_layout.index("role")
    if position >= len(parts) - 1:
        return None
    return kind, parts[position]


def lookup(settings: dict[str, dict[str, str]], folder: tuple[str, str] | None) -> str:
    if folder is not None:
        kind, name = folder
        return next(
            (priority for category, priority in settings[kind].items()
             if category.casefold() == name.casefold()), PRIORITIES[1],
        )
    return PRIORITIES[1]


def folder_choices(settings, one_shots, loops, paths, library_root, loop_layout):
    folders = {kind: set(settings[kind]) for kind in KINDS}
    folders["One-Shots"].update(
        folder.replace("\\", "/").split("/")[0] for folder in one_shots
    )
    folders["Loops"].update(loops)
    for path in paths:
        folder = sound_folder(path, library_root, loop_layout)
        if folder is not None:
            folders[folder[0]].add(folder[1])
    return folders


class PriorityEditor(tk.Frame):
    def __init__(self, parent, settings, folders, *, on_save, on_cancel):
        theme = gui_theme.THEME
        super().__init__(parent, bg=theme["bg_dark"])
        self.original = validate(settings)
        self.settings = validate(settings)
        self.folders = folders
        self.kind = tk.StringVar(self, value=KINDS[0])
        self.priority = tk.StringVar(self, value=PRIORITIES[1])
        self.status = tk.StringVar(self, value="Changes take effect only when you save.")
        self.sort_column = "folder"
        self.sort_reverse = False
        heading = tk.Label(
            self, text="Review priorities", bg=theme["bg_dark"], fg=theme["fg_light"],
            anchor="w", font=("Segoe UI", 10, "bold"),
        )
        heading.pack(fill="x")
        hint = tk.Label(
            self, text="Select a folder, use Set priority below, then click Save priorities. "
                       "Priorities only order and filter the review; they never mark sounds "
                       "or change Favorites.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
        )
        hint.pack(fill="x", pady=(2, 6))
        hint.bind("<Configure>", lambda event: hint.configure(wraplength=max(1, event.width)))
        controls = tk.Frame(self, bg=theme["bg_dark"])
        controls.pack(fill="x", pady=(0, 6))
        self.kind_box = ttk.Combobox(
            controls, textvariable=self.kind, values=KINDS, state="readonly", width=12,
        )
        self.kind_box.pack(side="left")
        tk.Label(controls, text="Set priority:", bg=theme["bg_dark"],
                 fg=theme["fg_light"]).pack(side="left", padx=(12, 6))
        self.priority_box = ttk.Combobox(
            controls, textvariable=self.priority, values=PRIORITIES,
            state="disabled", width=14,
        )
        self.priority_box.pack(side="left")
        footer = tk.Frame(self, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", pady=(6, 0))
        setup = tk.Frame(footer, bg=theme["bg_dark"])
        setup.pack(fill="x")

        def button(parent, text, command, *, primary=False):
            return tk.Button(
                parent, text=text, command=command, bd=0, padx=8,
                bg=theme["btn_primary"] if primary else theme["btn_secondary"],
                fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
                activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
                activeforeground=theme["fg_light"], disabledforeground=theme["fg_muted"],
            )

        button(setup, "Use suggested setup", lambda: self.replace(starter())).pack(side="left")
        button(setup, "Set all to Normal", lambda: self.replace(validate({}))).pack(side="left", padx=6)
        actions = tk.Frame(footer, bg=theme["bg_dark"])
        actions.pack(fill="x", pady=(6, 0))
        button(actions, "Cancel", on_cancel).pack(side="right")
        self.save_button = button(
            actions, "Save priorities", lambda: on_save(self.settings, self.original), primary=True,
        )
        self.save_button.pack(side="right", padx=6)
        status = tk.Label(
            actions, textvariable=self.status, bg=theme["bg_dark"], fg=theme["fg_muted"],
            anchor="w", justify="left",
        )
        status.pack(side="left", fill="x", expand=True)
        status.bind("<Configure>", lambda event: status.configure(wraplength=max(1, event.width)))
        body = tk.Frame(self, bg=theme["bg_dark"])
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            body, columns=("folder", "priority"), show="headings", selectmode="browse", height=5,
        )
        self.tree.column("folder", width=320, minwidth=140)
        self.tree.column("priority", width=130, minwidth=110, stretch=False)
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for column in ("folder", "priority"):
            self.tree.heading(column, command=lambda column=column: self.sort_by(column))
        self.kind_box.bind("<<ComboboxSelected>>", lambda _event: self.fill())
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self.selection_changed())
        self.priority_box.bind("<<ComboboxSelected>>", lambda _event: self.change_priority())
        self.fill()

    def fill(self):
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        kind = self.kind.get()
        names = {}
        for name in (*FOLDERS[kind], *self.folders[kind], *self.settings[kind]):
            names[name.casefold()] = name
        ordered = sorted(names.values(), key=lambda name: (
            PRIORITIES.index(lookup(self.settings, (kind, name)))
            if self.sort_column == "priority" else name.casefold(),
            name.casefold(),
        ), reverse=self.sort_reverse)
        for name in ordered:
            self.tree.insert("", "end", iid=name, values=(name, lookup(self.settings, (kind, name))))
        self.tree.selection_set(tuple(name for name in selected if self.tree.exists(name)))
        if self.tree.selection():
            self.tree.focus(self.tree.selection()[0])
            self.tree.see(self.tree.selection()[0])
        for column, label in (("folder", "Folder"), ("priority", "Review priority")):
            self.tree.heading(
                column, text=f"{label} {'v' if self.sort_reverse else '^'}"
                if column == self.sort_column else f"{label} <>",
            )
        self.save_button.configure(state="normal" if self.settings != self.original else "disabled")
        self.selection_changed()

    def selection_changed(self):
        selected = self.tree.selection()
        self.priority_box.configure(state="readonly" if selected else "disabled")
        if selected:
            self.priority.set(lookup(self.settings, (self.kind.get(), selected[0])))

    def change_priority(self):
        selected = self.tree.selection()
        if not selected:
            return
        name = selected[0]
        settings = self.settings[self.kind.get()]
        for previous in tuple(settings):
            if previous.casefold() == name.casefold():
                del settings[previous]
        if self.priority.get() != PRIORITIES[1]:
            settings[name] = self.priority.get()
        self.status.set("Unsaved changes. Save to update review order and filters.")
        self.fill()

    def replace(self, settings):
        self.settings = validate(settings)
        self.status.set("Setup loaded for loops and one-shots. Review it, then save or cancel.")
        self.fill()

    def sort_by(self, column):
        self.sort_reverse = not self.sort_reverse if column == self.sort_column else False
        self.sort_column = column
        self.fill()
