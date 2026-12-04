import os
import tkinter as tk
from tkinter import ttk

import gui_theme


def open_review_choices(parent, favorites, clutter, *, on_favorites, on_clutter, on_combined=None):
    if favorites and clutter and on_combined is not None:
        on_combined()
        return
    if clutter and not favorites:
        on_clutter()
        return
    if favorites and not clutter:
        on_favorites()
        return
    if not favorites and not clutter:
        return
    theme = gui_theme.THEME
    previous_grab = parent.grab_current()
    window = tk.Toplevel(parent)
    window.title("Review choices")
    window.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(window, parent)
    window.geometry("720x500")
    window.minsize(560, 360)
    gui_theme.center_window(window, parent)

    tk.Label(
        window, text="Favorites and quarantine are separate steps. Review quarantine lets you choose "
                     "a quarantine folder outside your library. Nothing moves until you approve "
                     "the preview; unfinished choices stay in the review.",
        bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
        wraplength=520,
    ).pack(fill="x", padx=12, pady=(12, 8))
    footer = tk.Frame(window, bg=theme["bg_dark"])
    footer.pack(side="bottom", fill="x", padx=12, pady=12)
    body = tk.Frame(window, bg=theme["bg_dark"])
    body.pack(fill="both", expand=True, padx=12)
    text = tk.Text(
        body, wrap="none", bg=theme["bg_field"], fg=theme["fg_light"],
        selectbackground=theme["tag_enabled"], selectforeground=theme["fg_light"],
    )
    vertical = ttk.Scrollbar(body, orient="vertical", command=text.yview)
    horizontal = ttk.Scrollbar(body, orient="horizontal", command=text.xview)
    text.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    text.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    body.rowconfigure(0, weight=1)
    body.columnconfigure(0, weight=1)
    for label, paths in (("Favorites", favorites), ("Marked for quarantine", clutter)):
        text.insert("end", f"{label} ({len(paths):,})\n")
        for path in sorted(paths, key=os.path.normcase):
            text.insert("end", f"  {path}\n")
        text.insert("end", "\n")
    text.configure(state="disabled")

    def close():
        window.destroy()
        if previous_grab is not None and previous_grab.winfo_exists():
            previous_grab.grab_set()
        if parent.winfo_exists():
            parent.focus_set()

    def proceed(callback):
        close()
        callback()

    def button(label, command, enabled=True):
        return tk.Button(
            footer, text=label, command=command,
            state="normal" if enabled else "disabled",
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8,
        )

    favorite_button = button("Add Favorites…", lambda: proceed(on_favorites), bool(favorites))
    gui_theme.style_favorite_button(favorite_button, enabled=bool(favorites))
    favorite_button.pack(side="left")
    button("Review quarantine…", lambda: proceed(on_clutter), bool(clutter)).pack(side="left", padx=6)
    cancel = button("Back", close)
    cancel.pack(side="right")
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Escape>", lambda _event: close())
    window.grab_set()
    cancel.focus_set()
