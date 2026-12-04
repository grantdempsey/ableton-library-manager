"""Review sounds whose manual Live tags disagree with how the app would sort them."""
import os
import tkinter as tk
from tkinter import ttk

import gui_theme
from review_filters import TreeReviewFilters
from tab_matrix import messagebox


def held_records(plan_or_records):
    records = plan_or_records.get("skipped", ()) if isinstance(plan_or_records, dict) else plan_or_records
    return [item for item in records or () if item.get("reason") == "tags_disagree"]


def summary_card(records):
    if not records:
        return None
    count = len(records)
    noun = "sound" if count == 1 else "sounds"
    return (
        f"{count:,} {noun} left where they are: your Live tags disagree",
        "Your Live tags disagree with how the app would file these sounds, so it did not guess. "
        "Choose Review to see them.",
    )


def open_tag_review(parent, records, library_root):
    theme = gui_theme.THEME
    window = tk.Toplevel(parent)
    window.title("Sounds to check")
    window.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(window, parent)
    window.geometry("900x480")
    window.minsize(560, 320)

    style = ttk.Style(window)
    style.configure("TagReview.Treeview", background=theme["bg_field"], fieldbackground=theme["bg_field"],
                    foreground=theme["fg_light"], rowheight=26, font=("Segoe UI", 10))
    style.map("TagReview.Treeview", background=[("selected", theme["tag_enabled"])],
              foreground=[("selected", "#101014")])
    style.configure("TagReview.Treeview.Heading", background=theme["btn_secondary"],
                    foreground=theme["fg_light"], font=("Segoe UI", 10, "bold"), padding=6)
    style.map("TagReview.Treeview.Heading", background=[("active", theme["btn_secondary_hover"])],
              foreground=[("active", theme["fg_light"])])

    intro = tk.Label(
        window,
        text="These sounds were left where they are because your Live tags disagree with how "
             "the app would file them. Nothing was moved or retagged. Review its Live tags, "
             "filename, folder, and any relevant rule before organizing again. Click a column title to sort.",
        bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left", wraplength=860,
    )
    intro.pack(fill="x", padx=12, pady=(12, 8))
    intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(240, event.width - 4)))

    footer = tk.Frame(window, bg=theme["bg_dark"])
    footer.pack(side="bottom", fill="x", padx=12, pady=12)
    body = tk.Frame(window, bg=theme["bg_dark"])
    body.pack(fill="both", expand=True, padx=12)
    columns = ("sound", "live", "app", "where")
    tree = ttk.Treeview(body, columns=columns, show="headings", style="TagReview.Treeview",
                        selectmode="extended")
    for column, title, width in (
        ("sound", "Sound", 240), ("live", "Your Live tags say", 170),
        ("app", "App would file it as", 190), ("where", "Where it is now", 260),
    ):
        tree.heading(column, text=title)
        tree.column(column, width=width, minwidth=90, stretch=True)
    vertical = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vertical.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    body.rowconfigure(0, weight=1)
    body.columnconfigure(0, weight=1)

    paths = {}
    for index, record in enumerate(records):
        source = record["source"]
        try:
            where = os.path.relpath(os.path.dirname(source), library_root)
        except ValueError:
            where = os.path.dirname(source)
        app = os.path.basename(record.get("planned_folder", "")) or "-"
        if record.get("in_place"):
            app = f"{app} (already filed)"
        item = tree.insert("", "end", iid=str(index), values=(
            os.path.basename(source), record.get("live_says", ""), app, where,
        ))
        paths[item] = source
    window.review_filters = TreeReviewFilters(window, tree, lambda row: paths[row])
    window.review_filters.pack(fill="x", padx=12, before=body)
    gui_theme.make_table_sortable(tree, row_filter=window.review_filters)
    window.review_filters.apply()

    count_text = tk.StringVar(window, value=f"{len(records):,} to check")

    def reveal(_event=None):
        selection = tree.selection()
        if not selection:
            messagebox.showinfo("Sounds to check", "Select a sound first.", parent=window)
            return
        try:
            gui_theme.reveal_file_in_explorer(paths[selection[0]])
        except FileNotFoundError:
            messagebox.showwarning(
                "Sounds to check", "That file is no longer there. It may have been moved or renamed.",
                parent=window,
            )

    def button(text, command, primary=False):
        return tk.Button(
            footer, text=text, command=command,
            bg=theme["btn_primary"] if primary else theme["btn_secondary"],
            fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
            activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
            activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
            bd=0, padx=12, pady=4, font=("Segoe UI", 9, "bold"),
        )

    button("Show in folder", reveal, primary=True).pack(side="left")
    tk.Label(footer, textvariable=count_text, bg=theme["bg_dark"], fg=theme["fg_muted"]).pack(
        side="left", padx=10)
    button("Close", window.destroy).pack(side="right")
    tree.bind("<Double-1>", reveal)
    tree.bind("<Return>", reveal)
    window.bind("<Escape>", lambda _event: window.destroy())
    if records:
        tree.selection_set("0")
        tree.focus("0")
    gui_theme.center_window(window, parent)
    tree.focus_set()
    return window
