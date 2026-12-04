"""Shared chooser for optional words learned from the user's own choices."""

import tkinter as tk
from tkinter import ttk

import gui_theme


def choose_words(parent, title, explanation, suggestions, chosen=(), *, example_label, empty_message,
                 use_label="Use chosen words"):
    """Let the user tick learned words. Returns a tuple, or None when cancelled."""
    theme = gui_theme.THEME
    window = tk.Toplevel(parent)
    window.title(title)
    window.configure(bg=theme["bg_dark"])
    gui_theme.configure_window_owner(window, parent)
    window.minsize(420, 260)
    result = {"words": None}
    intro = tk.Label(
        window, text=explanation, bg=theme["bg_dark"], fg=theme["fg_muted"],
        justify="left", anchor="w", wraplength=440,
    )
    intro.pack(fill="x", padx=14, pady=(14, 8))
    intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(1, event.width)))
    footer = tk.Frame(window, bg=theme["bg_dark"])
    footer.pack(side="bottom", fill="x", padx=14, pady=(10, 14))
    area = tk.Frame(window, bg=theme["bg_dark"])
    area.pack(fill="both", expand=True, padx=14)
    canvas = tk.Canvas(area, bg=theme["bg_dark"], bd=0, highlightthickness=0)
    scrollbar = ttk.Scrollbar(area, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    body = tk.Frame(canvas, bg=theme["bg_dark"])
    body_window = canvas.create_window((0, 0), window=body, anchor="nw")
    body.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(body_window, width=event.width))
    window.bind("<MouseWheel>", lambda event: canvas.yview_scroll(
        -1 if event.delta > 0 else 1, "units"))
    window.bind("<Button-4>", lambda _event: canvas.yview_scroll(-1, "units"))
    window.bind("<Button-5>", lambda _event: canvas.yview_scroll(1, "units"))
    choices = {}
    if suggestions:
        for item in suggestions:
            variable = tk.BooleanVar(window, value=item["word"] in chosen)
            choices[item["word"]] = variable
            detail = ("previously chosen" if item.get("previously_chosen") else
                      f"{item['count']:,} {example_label}, {item['total']:,} in your Library")
            tk.Checkbutton(
                body, variable=variable,
                text=f"{item['word']}  —  {detail}",
                bg=theme["bg_dark"], fg=theme["fg_light"], selectcolor=theme["bg_field"],
                activebackground=theme["bg_dark"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], highlightthickness=0, anchor="w",
            ).pack(fill="x")
    else:
        empty = tk.Label(
            body, text=empty_message, bg=theme["bg_dark"], fg=theme["fg_light"],
            justify="left", anchor="w", wraplength=440,
        )
        empty.pack(fill="x")
        empty.bind("<Configure>", lambda event: empty.configure(wraplength=max(1, event.width)))
    def button(text, command, *, primary=False):
        return tk.Button(
            footer, text=text, command=command, bd=0, padx=10, pady=4,
            bg=theme["btn_primary"] if primary else theme["btn_secondary"],
            fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
            activebackground=theme["btn_primary_hover"] if primary else theme["btn_secondary_hover"],
            activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
            disabledforeground=theme["fg_muted"],
        )

    def use():
        result["words"] = tuple(word for word, variable in choices.items() if variable.get())
        window.destroy()

    def clear():
        for variable in choices.values():
            variable.set(False)

    if choices:
        button("Cancel", window.destroy).pack(side="right")
        use_button = button(use_label, use, primary=True)
        use_button.pack(side="right", padx=6)
        button("Clear all", clear).pack(side="left")
    else:
        use_button = button("Close", window.destroy, primary=True)
        use_button.pack(side="right")
    window.bind("<Escape>", lambda _event: window.destroy())
    window.update_idletasks()
    window.geometry(f"{max(480, window.winfo_reqwidth())}x{max(260, window.winfo_reqheight())}")
    gui_theme.center_window(window, parent)
    window.grab_set()
    use_button.focus_set()
    window.wait_window()
    return result["words"]
