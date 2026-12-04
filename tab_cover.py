# tab_cover.py - Ableton Production Assets & Sample Studio Manager Unified Home Dashboard
import os
import sys
import threading
import tkinter as tk
from tkinter import ttk
import gui_theme
import housekeeping
import sorter_engine
from tab_matrix import messagebox

GUIDE = ("USER-GUIDE.md", "Getting started guide", "_guide_window")


def open_guide(owner, section=None):
    """Opens the Getting started guide, scrolled to the heading `section` when given."""
    open_document(owner.winfo_toplevel(), *GUIDE, section=section)


def open_document(root, filename, title, window_attribute, section=None):
    t = gui_theme.THEME
    font_family = "Helvetica" if gui_theme.CURRENT_OS == "Darwin" else "Segoe UI"
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    document = os.path.join(base_dir, filename)
    if not os.path.isfile(document):
        document = os.path.join(os.path.dirname(sys.executable), filename)
    try:
        with open(document, "r", encoding="utf-8") as handle:
            content = handle.read()
    except (OSError, UnicodeError) as error:
        messagebox.showerror("Could not open guide", f"{title} could not be opened.\n\n{error}", parent=root)
        return
    existing = getattr(root, window_attribute, None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_set()
        if section:
            existing.show_section(section)
        return
    win = tk.Toplevel(root)
    setattr(root, window_attribute, win)
    win.title(title)
    win.configure(bg=t["bg_dark"])
    gui_theme.configure_window_owner(win, root)
    root.update_idletasks()
    width = min(820, max(520, root.winfo_width() - 80))
    height = min(680, max(400, root.winfo_height() - 80))
    win.geometry(f"{width}x{height}")
    gui_theme.center_window(win, root)
    search_row = tk.Frame(win, bg=t["bg_dark"])
    search_row.pack(fill="x", padx=10, pady=(10, 0))
    tk.Label(search_row, text="Find in guide:", bg=t["bg_dark"], fg=t["fg_light"]).pack(side="left")
    query = tk.StringVar()
    search_entry = ttk.Entry(search_row, textvariable=query)
    search_entry.pack(side="left", fill="x", expand=True, padx=8)
    search_status = tk.StringVar()
    body = tk.Frame(win, bg=t["bg_dark"])
    body.pack(fill="both", expand=True, padx=10, pady=(10, 6))
    scroll = ttk.Scrollbar(body, orient="vertical")
    scroll.pack(side="right", fill="y")
    text = tk.Text(
        body, wrap="word", bg=t["bg_field"], fg=t["fg_light"], relief="flat",
        font=(font_family, 10), padx=14, pady=10, yscrollcommand=scroll.set,
        insertbackground=t["fg_light"]
    )
    text.pack(side="left", fill="both", expand=True)
    scroll.config(command=text.yview)
    text.tag_configure("h1", font=(font_family, 15, "bold"), foreground=t["accent_neon"], spacing1=10, spacing3=4)
    text.tag_configure("h2", font=(font_family, 12, "bold"), foreground=t["accent_neon"], spacing1=10, spacing3=3)
    text.tag_configure("h3", font=(font_family, 10, "bold"), foreground=t["fg_light"], spacing1=6)
    text.tag_configure("code", font=("Consolas", 9), foreground=t["fg_muted"])
    text.tag_configure(
        "search_hit",
        background=t["accent_gold"],
        foreground=t["bg_dark"],
    )
    headings = {}
    in_code = False
    for line in content.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            text.insert("end", line + "\n", "code")
            continue
        stripped = line.lstrip("#")
        level = len(line) - len(stripped)
        if 1 <= level <= 6 and line.startswith("#"):
            headings.setdefault(stripped.strip(), text.index("end-1c"))
            text.insert("end", stripped.strip() + "\n", f"h{min(level, 3)}")
        else:
            text.insert("end", line.replace("**", "").replace("`", "") + "\n")
    text.config(state="disabled")
    def find_next(_event=None):
        term = query.get().strip()
        if not term:
            search_status.set("Enter words to find.")
            return
        start = text.index("insert + 1 chars")
        match = text.search(term, start, stopindex="end", nocase=True)
        if not match:
            match = text.search(term, "1.0", stopindex=start, nocase=True)
        if not match:
            search_status.set("No match found.")
            return
        end = f"{match}+{len(term)}c"
        text.tag_remove("sel", "1.0", "end")
        text.tag_remove("search_hit", "1.0", "end")
        text.tag_add("search_hit", match, end)
        text.mark_set("insert", match)
        text.see(match)
        text.tag_raise("search_hit")
        search_status.set("Match found")
    tk.Button(
        search_row, text="Find next", command=find_next,
        bg=t["btn_secondary"], fg=t["fg_light"], bd=0, padx=8,
        activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
    ).pack(side="left")
    tk.Label(search_row, textvariable=search_status, bg=t["bg_dark"], fg=t["fg_muted"]).pack(side="left", padx=6)
    search_entry.bind("<Return>", find_next)
    tk.Button(
        win, text="Close", command=win.destroy, bg=t["btn_secondary"], fg=t["fg_light"],
        activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"], bd=1, padx=18
    ).pack(pady=(0, 10))
    win.bind("<Escape>", lambda _e: win.destroy())
    def show_section(name):
        index = headings.get(name)
        if index is not None:
            text.yview(index)
            text.mark_set("insert", index)
    win.show_section = show_section
    if section:
        win.update_idletasks()
        show_section(section)
    win.focus_set()


def suggestion_breakdown(info):
    return f"{info['one_shot_suggestions']:,} one-shot, {info['loop_suggestions']:,} loop"


def backup_size(size):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:,.0f} {unit}" if unit == "B" else f"{size:,.1f} {unit}"
        size /= 1024


def next_step(info, fingerprint_counts, fingerprinting, library):
    """The one thing most worth doing next on Home: (explanation, button text, action) or None."""
    if not library or not os.path.isdir(library):
        return ("Choose the Ableton User Library this app should manage.", "Choose User Library…", "choose")
    if info is None:
        return None
    if not info["sounds"]:
        return ("Your sounds haven't been indexed yet. Indexing lets you search them in the Library tab; "
                "nothing is moved.", "Index my sounds", "index")
    if (not fingerprinting and isinstance(fingerprint_counts, tuple)
            and fingerprint_counts[0] < fingerprint_counts[1]):
        return ("Fingerprint your sounds so the app can find ones that sound alike. It runs in the "
                "background while you work.", "Fingerprint sounds…", "fingerprint")
    return ("Review your sounds: find ones worth keeping and possible clutter.", "Review my sounds", "refine")


def build(parent_frame):
    """Assembles the primary welcome splash screen layout with clean, punchy copy."""
    t = gui_theme.THEME
    font_family = "Helvetica" if gui_theme.CURRENT_OS == "Darwin" else "Segoe UI"

    # 1. Main Background Container
    canvas = tk.Canvas(parent_frame, bg=t["bg_dark"], highlightthickness=0)
    scroll = ttk.Scrollbar(parent_frame, orient="vertical", command=canvas.yview)
    scroll.pack(side="right", fill="y")
    canvas.pack(fill="both", expand=True)
    canvas.configure(yscrollcommand=scroll.set)
    f_center_box = tk.Frame(canvas, bg=t["bg_dark"])
    window = canvas.create_window((20, 12), window=f_center_box, anchor="nw")

    def update_scrollregion(_event=None):
        bounds = canvas.bbox(window)
        if bounds is not None:
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), bounds[3] + 12))

    def resize_content(event):
        width = min(1080, max(1, event.width - 40))
        canvas.coords(window, max(0, (event.width - width) // 2), 12)
        canvas.itemconfigure(window, width=width)
        update_scrollregion()

    canvas.bind("<Configure>", resize_content)
    f_center_box.bind("<Configure>", update_scrollregion)

    # 2. Main Header Branding
    lbl_brand = tk.Label(
        f_center_box, 
        text="Ableton Library Manager",
        font=(font_family, 16, "bold"),
        bg=t["bg_dark"], 
        fg=t["accent_neon"]
    )
    lbl_brand.pack(anchor="w", padx=10, pady=(0, 5))

    # 3. System Deployment Subtitle
    lbl_version = tk.Label(
        f_center_box, 
        text="Add and organize sounds, find what you need, and manage your library.",
        font=(font_family, 11),
        bg=t["bg_dark"], 
        fg=t["fg_muted"]
    )
    lbl_version.pack(anchor="w", padx=10, pady=(0, 16))

    # 4. PRIMARY SYSTEM FEATURE EXPLANATION CARD
    f_info_card = tk.Frame(
        f_center_box, bg=t["bg_panel"], bd=0, highlightthickness=1,
        highlightbackground=t["border"], highlightcolor=t["border"],
    )
    f_info_card.pack(fill="x", padx=10, ipady=10)

    tk.Label(f_info_card, text="Start here", font=(font_family, 11, "bold"), bg=t["bg_panel"], fg=t["fg_light"]).pack(anchor="w", padx=15, pady=(6, 2))

    lbl_guide_body = tk.Label(
        f_info_card,
        text="Add new sounds to your library, or organize sounds already there.\n"
             "Preview is optional; use it to review a plan before applying.\n"
             "Library: find sounds and edit Live tags. Rules: folder layouts, exclusions and optional overrides.",
        font=(font_family, 11), bg=t["bg_panel"], fg=t["fg_muted"],
        justify="left", anchor="w", wraplength=760
    )
    lbl_guide_body.pack(fill="x", padx=15, pady=(0, 8))
    lbl_guide_body.bind("<Configure>", lambda event: lbl_guide_body.configure(
        wraplength=max(1, event.width - 4)))

    lbl_readme = tk.Button(
        f_info_card, text="Getting started guide…", font=(font_family, 10, "underline"),
        bg=t["bg_panel"], fg=t["accent_neon"], cursor="hand2",
        activebackground=t["bg_panel"], activeforeground=t["fg_light"],
        bd=0, highlightthickness=1, highlightbackground=t["bg_panel"],
        highlightcolor=t["tag_enabled"],
        command=lambda: open_guide(parent_frame),
    )
    lbl_readme.pack(anchor="w", padx=15, pady=(0, 4))
    tk.Button(
        f_info_card, text="Detailed reference…", font=(font_family, 9, "underline"),
        bg=t["bg_panel"], fg=t["fg_muted"], cursor="hand2",
        activebackground=t["bg_panel"], activeforeground=t["fg_light"],
        bd=0, highlightthickness=1, highlightbackground=t["bg_panel"],
        highlightcolor=t["tag_enabled"],
        command=lambda: open_document(parent_frame.winfo_toplevel(), "README.md", "Detailed reference", "_readme_window"),
    ).pack(anchor="w", padx=15, pady=(0, 4))

    # 4b. LIBRARY STATUS CARD
    f_status_card = tk.Frame(
        f_center_box, bg=t["bg_panel"], bd=0, highlightthickness=1,
        highlightbackground=t["border"], highlightcolor=t["border"],
    )
    f_status_card.pack(fill="x", padx=10, pady=(12, 0), ipady=6)
    tk.Label(f_status_card, text="Library status", font=(font_family, 11, "bold"), bg=t["bg_panel"], fg=t["fg_light"]).pack(anchor="w", padx=15, pady=(6, 12))
    status_var = tk.StringVar(value="Loading…")
    rules_var = tk.StringVar()
    cleanup_var = tk.StringVar()
    status_groups = tk.Frame(f_status_card, bg=t["bg_panel"])
    status_groups.pack(fill="x", padx=15, pady=(0, 8))
    status_groups.grid_columnconfigure(1, weight=1)
    details = []
    for row, (heading, value) in enumerate((
        ("Sounds", status_var), ("Sorting rules", rules_var), ("Cleanup & backups", cleanup_var),
    )):
        tk.Label(
            status_groups, text=heading, font=(font_family, 10, "bold"),
            bg=t["bg_panel"], fg=t["fg_light"], anchor="w",
        ).grid(row=row, column=0, sticky="nw", padx=(0, 18), pady=(0, 12))
        group = tk.Frame(status_groups, bg=t["bg_panel"])
        group.grid(row=row, column=1, sticky="ew", pady=(0, 12))
        label = tk.Label(
            group, textvariable=value, font=(font_family, 11), bg=t["bg_panel"], fg=t["fg_light"],
            justify="left", anchor="w", wraplength=600,
        )
        label.pack(fill="x")
        label.bind("<Configure>", lambda event: event.widget.configure(
            wraplength=max(1, event.width - 4)))
        details.append(group)
    recovery_details = details[-1]

    storage_var = tk.StringVar(value="Checking backup space…")
    storage_label = tk.Label(
        recovery_details, textvariable=storage_var, font=(font_family, 10), bg=t["bg_panel"],
        fg=t["fg_muted"], justify="left", anchor="w", wraplength=760,
    )
    storage_label.pack(fill="x", pady=(6, 6))
    storage_label.bind("<Configure>", lambda event: storage_label.configure(wraplength=max(1, event.width - 4)))
    storage_progress = tk.Frame(recovery_details, bg=t["bg_panel"])
    storage_indicator = ttk.Progressbar(
        storage_progress, mode="indeterminate", style=gui_theme.green_progress_style(f_status_card),
    )
    storage_indicator.pack(side="left", fill="x", expand=True)
    storage_stop = tk.Button(
        storage_progress, text="Stop checking", bg=t["btn_secondary"], fg=t["fg_light"], bd=0,
        activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"], padx=8,
    )
    storage_stop.pack(side="right", padx=(8, 0))
    tk.Button(
        recovery_details, text="Review History / Recovery…",
        command=lambda: parent_frame.winfo_toplevel().open_history_recovery(),
        bg=t["btn_secondary"], fg=t["fg_light"], bd=0, padx=10, pady=5,
        activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
        highlightbackground=t["bg_panel"], highlightcolor=t["tag_enabled"],
    ).pack(anchor="w", pady=(0, 4))

    next_row = tk.Frame(f_status_card, bg=t["bg_panel"])
    next_row.pack(fill="x", padx=15, pady=(0, 6))
    next_text = tk.Label(next_row, text="", font=(font_family, 10), bg=t["bg_panel"], fg=t["accent_neon"],
                         justify="left", anchor="w", wraplength=520)
    next_button = tk.Button(
        next_row, text="", bg=t["btn_primary"], fg=t["btn_primary_fg"], bd=0,
        relief="flat", overrelief="flat", padx=10, pady=6,
        activebackground=t["btn_primary_hover"], activeforeground=t["btn_primary_fg"],
        highlightbackground=t["bg_panel"], highlightcolor=t["tag_enabled"],
    )
    next_button.pack(side="right", padx=(10, 0))
    next_text.pack(side="left", fill="x", expand=True)

    def run_next(action):
        import sound_match_dialog
        root = parent_frame.winfo_toplevel()
        if action == "choose":
            root.choose_active_library()
        elif action == "index":
            root.tab_notebook.select(root.tags_panel)
            root.tags_panel.rescan_library()
        elif action == "rules":
            root.tab_notebook.select(root.rules_panel)
        elif action == "fingerprint":
            if sound_match_dialog.offer_listening(root, "Fingerprint sounds"):
                on_listening_changed()
        else:
            root.open_library_workflow("refine")

    def show_next():
        import sound_match_dialog
        step = next_step(fingerprints["info"], fingerprints["counts"],
                         sound_match_dialog.fingerprinting_in_progress(), gui_theme.USER_LIBRARY_PATH)
        if step is None:
            next_row.pack_forget()
            return
        text, label, action = step
        next_text.config(text="Next step: " + text)
        next_button.config(text=label, command=lambda: run_next(action))
        if not next_row.winfo_ismapped():
            next_row.pack(fill="x", padx=15, pady=(0, 6))

    def fit_next(event):
        next_text.config(wraplength=max(200, event.width - next_button.winfo_reqwidth() - 20))

    next_row.bind("<Configure>", fit_next, add="+")

    # Counting fingerprints reads the whole index, so it runs off the UI thread.
    fingerprints = {"counts": None, "counting": False, "after": None, "info": None}
    storage = {"counting": False, "refresh": False, "stop": None}

    def stop_backup_check():
        if storage["stop"] is None:
            return
        storage["refresh"] = False
        storage["stop"].set()
        storage_stop.configure(state="disabled")
        storage_var.set("Stopping after the current folder check. Disk access cannot be interrupted.")

    storage_stop.configure(command=stop_backup_check)

    def count_backup_space():
        try:
            if not f_status_card.winfo_exists():
                return
        except tk.TclError:
            return
        if storage["counting"]:
            storage["refresh"] = True
            return
        storage["counting"] = True
        storage["refresh"] = False
        stop = threading.Event()
        storage["stop"] = stop
        storage_stop.configure(state="normal")
        storage_progress.pack(fill="x", pady=(0, 8), after=storage_label)
        storage_indicator.start(40)
        storage_var.set("Checking backup space…")
        library = gui_theme.USER_LIBRARY_PATH
        result = []

        def work():
            try:
                lines = []
                try:
                    copies = sorter_engine.duplicate_copy_usage()
                    lines.append(f"Saved duplicate undo copies: {backup_size(copies['bytes'])} "
                                 f"({copies['copies']:,} {'copy' if copies['copies'] == 1 else 'copies'}). "
                                 "Review in History / Recovery.")
                except OSError as error:
                    lines.append(f"Could not measure saved duplicate undo copies: {error}")
                if not stop.is_set():
                    try:
                        backups = housekeeping.library_zip_backup_usage(library)
                        lines.append(f"Backup ZIPs beside this library: {backup_size(backups['bytes'])} "
                                     f"({backups['copies']:,} backup{'s' if backups['copies'] != 1 else ''}), "
                                     "possibly including other libraries.")
                    except (OSError, ValueError) as error:
                        lines.append(f"Backup ZIPs beside this library: {error}")
                result.append("\n".join(lines))
            except Exception as error:  # noqa: BLE001 - report background failures on Home
                result.append(f"Could not check backup space: {error}")

        def wait():
            try:
                exists = f_status_card.winfo_exists()
            except tk.TclError:
                return
            if not exists:
                return
            if not result:
                f_status_card._root().after(150, wait)
                return
            storage["counting"] = False
            storage["stop"] = None
            storage_indicator.stop()
            storage_progress.pack_forget()
            if storage["refresh"] or library != gui_theme.USER_LIBRARY_PATH:
                count_backup_space()
            elif stop.is_set():
                storage_var.set("Stopped checking backup space. Reopen Home to check again.")
            else:
                storage_var.set(result[0])

        try:
            thread = gui_theme.start_background_job(f_status_card, work, cancel=stop.set)
        except RuntimeError as error:
            thread = None
            failure = f"Could not start checking backup space: {error}"
        else:
            failure = "Could not start checking backup space."
        if thread is None:
            storage["counting"] = False
            storage["stop"] = None
            storage_indicator.stop()
            storage_progress.pack_forget()
            storage_var.set(failure)
            return
        f_status_card._root().after(150, wait)

    def fingerprint_line():
        import sound_match_dialog
        job = sound_match_dialog.active_job()
        live = job.counts() if job is not None and sound_match_dialog.fingerprinting_in_progress() else None
        if live is not None:
            return f"{live[0]:,} of {live[1]:,} one-shots and loops fingerprinted (fingerprinting now)"
        counts = fingerprints["counts"]
        if counts == "unavailable":
            return "Fingerprinting isn't available in this copy of the app"
        if counts is None:
            return "Counting fingerprinted sounds…"
        return f"{counts[0]:,} of {counts[1]:,} one-shots and loops fingerprinted"

    def count_fingerprints():
        if fingerprints["counting"]:
            return
        import sound_match
        fingerprints["counting"] = True
        result = []
        library = gui_theme.USER_LIBRARY_PATH

        def work():
            try:
                result.append(sound_match.fingerprint_counts(library) or "unavailable")
            except Exception:
                result.append("unavailable")

        def wait():
            try:
                if not f_status_card.winfo_exists():
                    return
            except tk.TclError:
                return
            if not result:
                f_status_card._root().after(150, wait)
                return
            fingerprints["counting"] = False
            fingerprints["counts"] = result[0]
            show_status()

        if gui_theme.start_background_job(f_status_card, work) is None:
            fingerprints["counting"] = False
            return
        f_status_card._root().after(150, wait)

    def follow_fingerprinting():
        """Keep the live count moving while Home is visible and fingerprinting runs."""
        import sound_match_dialog
        fingerprints["after"] = None
        try:
            if not f_status_card.winfo_ismapped():
                return
        except tk.TclError:
            return
        if sound_match_dialog.fingerprinting_in_progress():
            show_status()
            fingerprints["after"] = f_status_card._root().after(1000, follow_fingerprinting)

    def on_listening_changed(_event=None):
        try:
            if not f_status_card.winfo_exists():
                return
        except tk.TclError:
            return
        count_fingerprints()
        if fingerprints["after"] is None:
            follow_fingerprinting()

    def refresh_status(_event=None):
        try:
            fingerprints["info"] = sorter_engine.library_status_summary()
        except Exception:
            fingerprints["info"] = None
            status_var.set("Status is not available right now.")
            rules_var.set("")
            cleanup_var.set("")
            show_next()
            count_backup_space()
            return
        show_status()
        count_fingerprints()
        count_backup_space()
        if fingerprints["after"] is None:
            follow_fingerprinting()

    def show_status():
        info = fingerprints["info"]
        if info is None:
            return
        sounds = "not scanned yet" if info["sounds"] is None else f"{info['sounds']:,} sounds indexed"
        status_var.set(f"{sounds}\n{fingerprint_line()}")
        rules_var.set("\n".join([
            f"{info['rules_enabled']} of {info['rules']} sorting rules are on",
            f"{info['suggestions']:,} optional sample suggestion{'s' if info['suggestions'] != 1 else ''}: "
            f"{suggestion_breakdown(info)}"
            if info["suggestions"] else "Sample suggestions are optional (Rules > Sample overrides)",
        ]))
        cleanup_var.set("\n".join([
            f"Last cleanup: {info['last_cleanup_files']:,} files moved on {info['last_cleanup']} (can be undone)"
            if info["last_cleanup"] else "No cleanup has been run yet",
            f"{info['backups']} automatic rule backup{'s' if info['backups'] != 1 else ''} saved",
        ]))
        show_next()

    refresh_status()
    f_status_card.bind("<Map>", refresh_status)
    import sound_match_dialog
    f_status_card._root().bind(sound_match_dialog.LISTENING_CHANGED, on_listening_changed, add="+")

    def on_library_changed(_event=None):
        try:
            if f_status_card.winfo_exists():
                fingerprints["counts"] = None
                refresh_status()
        except tk.TclError:
            pass

    f_status_card._root().bind("<<LibraryChanged>>", on_library_changed, add="+")
    f_status_card._root().bind("<<RuleSuggestionsChanged>>", refresh_status, add="+")
    f_status_card._root().bind("<<RecoveryStorageChanged>>", lambda _event: count_backup_space(), add="+")

    # 7. Navigation Footer Prompt
    tk.Label(
        f_center_box, text="Choose a task in Add & Organize to get started. Preview is optional.",
        font=(font_family, 9), bg=t["bg_dark"], fg=t["fg_muted"]
    ).pack(pady=(12, 0))

    def scroll_home(event, units=None):
        if units is None and event.delta:
            if gui_theme.CURRENT_OS == "Darwin":
                units = -max(-3, min(3, event.delta))
            else:
                units = -3 * (1 if event.delta > 0 else -1) * max(1, abs(event.delta) // 120)
        if units is None:
            return None
        canvas.yview_scroll(units, "units")
        return "break"

    def bind_scroll(widget):
        widget.bind("<MouseWheel>", scroll_home, add="+")
        if canvas.tk.call("tk", "windowingsystem") == "x11":
            widget.bind("<Button-4>", lambda event: scroll_home(event, -3), add="+")
            widget.bind("<Button-5>", lambda event: scroll_home(event, 3), add="+")
        for child in widget.winfo_children():
            bind_scroll(child)

    bind_scroll(canvas)
    bind_scroll(scroll)
