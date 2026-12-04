import tkinter as tk
from tkinter import ttk

import gui_theme
import sound_match_dialog
import tab_matrix
from tab_import import ImportTab
from tab_organize import OrganizeTab


class AddOrganizeTab(ttk.Frame):
    def __init__(self, parent, status_label_ref=None):
        super().__init__(parent)
        self.mode_var = tk.StringVar(value="add")
        theme = gui_theme.THEME

        header = tk.Frame(self, bg=theme["bg_dark"])
        header.pack(fill="x", padx=15, pady=(14, 4))
        tk.Label(
            header, text="Add & Organize", font=("Segoe UI", 12, "bold"),
            bg=theme["bg_dark"], fg=theme["fg_light"],
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Choose a task below to add sounds, organize your User Library, or review what to keep.",
            font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"],
            wraplength=900, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        self.content = ttk.Notebook(self)
        self.content.pack(fill="both", expand=True, padx=15, pady=10)
        self.import_dashboard = ImportTab(self.content, status_label_ref)
        self.organize_panel = OrganizeTab(self.content, status_label_ref)
        self.refine_panel = tk.Frame(self.content, bg=theme["bg_dark"])
        refine_heading = tk.Frame(self.refine_panel, bg=theme["bg_dark"])
        refine_heading.pack(fill="x", padx=16, pady=(16, 8))
        tk.Label(
            refine_heading, text="Choose what to do with your samples",
            bg=theme["bg_dark"], fg=theme["fg_light"],
            font=("Segoe UI", 12, "bold"), anchor="w",
        ).pack(side="left")
        self.refine_help_button = tk.Button(
            refine_heading, text="Help for these tools…", command=self.show_refine_help,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0, padx=8,
            takefocus=True,
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
        )
        self.refine_help_button.pack(side="right")
        refine_intro = tk.Label(
            self.refine_panel,
            text="Start with a folder to make room, or choose a focused check below. "
                 "Nothing moves until you review and approve it.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w",
            justify="left", wraplength=900,
        )
        refine_intro.pack(fill="x", padx=16, pady=(0, 8))
        refine_intro.bind(
            "<Configure>",
            lambda event: refine_intro.configure(wraplength=max(1, event.width)),
        )
        refine_scroll_area = tk.Frame(self.refine_panel, bg=theme["bg_dark"])
        refine_scroll_area.pack(fill="x", padx=(16, 0))
        self.refine_scrollbar = ttk.Scrollbar(refine_scroll_area, orient="vertical")
        self.refine_canvas = tk.Canvas(
            refine_scroll_area, bg=theme["bg_dark"], highlightthickness=0, bd=0, height=1,
            yscrollcommand=self.refine_scrollbar.set,
        )
        self.refine_canvas.pack(side="left", fill="x", expand=True, padx=(0, 16))
        self.refine_scrollbar.configure(command=self.refine_canvas.yview)
        refine_actions = tk.Frame(self.refine_canvas, bg=theme["bg_dark"])
        self._refine_actions = refine_actions
        refine_window = self.refine_canvas.create_window((0, 0), window=refine_actions, anchor="nw")
        self.refine_canvas.bind(
            "<Configure>",
            lambda event: self.refine_canvas.itemconfigure(refine_window, width=event.width),
        )
        def size_refine_cards(event):
            width = max(1, min(1080, event.width))
            refine_actions.columnconfigure(0, minsize=width, weight=int(event.width < 1080))

        refine_actions.bind("<Configure>", size_refine_cards)
        def make_refine_card(row, title, description):
            card = tk.Frame(
                refine_actions, bg=theme["bg_panel"],
                highlightbackground=theme["border"], highlightthickness=1,
            )
            card.grid(row=row, column=0, sticky="ew", pady=(0 if row == 0 else 8, 0))
            tk.Label(
                card, text=title, font=("Segoe UI", 10, "bold"),
                bg=theme["bg_panel"], fg=theme["fg_light"], anchor="w",
            ).pack(fill="x", padx=12, pady=(10, 0))
            intro = tk.Label(
                card, text=description, bg=theme["bg_panel"], fg=theme["fg_muted"],
                anchor="w", justify="left", wraplength=1000,
            )
            intro.pack(fill="x", padx=12, pady=(3, 4))
            intro.bind(
                "<Configure>", lambda event, label=intro:
                label.configure(wraplength=max(1, event.width)),
            )
            actions = tk.Frame(card, bg=theme["bg_panel"])
            actions.pack(fill="x", padx=12, pady=(0, 10))
            actions.columnconfigure(1, weight=1)
            return card, actions

        refine_button_width = max(map(len, (
            "Find sounds like my Favorites…", "Review priorities…", "Check clutter…", "Check duplicates…",
            "Check Loop / One Shot tags…", "Review a folder…", *sound_match_dialog.SOUND_MATCHING_LABELS,
        )))

        def add_refine_action(parent, row, text, command, description, *, primary=False):
            button = tk.Button(
                parent, text=text, command=command,
                bg=theme["btn_primary"] if primary else theme["btn_secondary"],
                fg=theme["btn_primary_fg"] if primary else theme["fg_light"],
                activebackground=theme["btn_primary_hover"] if primary
                else theme["btn_secondary_hover"],
                activeforeground=theme["btn_primary_fg"] if primary else theme["fg_light"],
                disabledforeground=theme["fg_muted"], bd=0, padx=10, pady=6,
                width=refine_button_width, anchor="center",
            )
            button.grid(row=row, column=0, sticky="ew", padx=(0, 16), pady=(0, 8))
            detail = tk.Label(
                parent, text=description, bg=theme["bg_panel"], fg=theme["fg_muted"],
                anchor="w", justify="left", wraplength=1000,
            )
            detail.grid(row=row, column=1, sticky="ew", pady=(0, 8))
            detail.bind(
                "<Configure>", lambda event, label=detail:
                label.configure(wraplength=max(1, event.width)),
            )
            return button

        self.refine_collection_card, collection_actions = make_refine_card(
            0, "Thin a collection",
            "Too many valid sounds? Listen through a library folder and keep the ones that earn their place.",
        )
        self.refine_folder_button = add_refine_action(
            collection_actions, 0, "Review a folder…", self.organize_panel.open_folder_review,
            "Choose a User Library folder. Opens indexed audio only; no full audio scan or fingerprinting wait. "
            "Favorites are hidden unless you show them; Serum resources are omitted. Nothing is marked automatically.",
            primary=True,
        )
        self.refine_folder_issues_button = tk.Button(
            collection_actions, text="Folder loading issues",
            command=self.organize_panel.show_folder_review_issues,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=10, pady=5,
            width=refine_button_width,
        )
        self.refine_folder_issues_button.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.refine_folder_issues_button.grid_remove()
        self.refine_keep_card, keep_actions = make_refine_card(
            2, "Find sounds to keep",
            "Discover useful sounds rather than looking for faults.",
        )
        self.refine_review_button = add_refine_action(
            keep_actions, 0, "Find sounds like my Favorites…",
            self.organize_panel.open_favorites_when_ready,
            "Compare audio, file names, or both with Favorites. You choose which sounds to favorite.",
        )

        self.refine_archive_card, archive_actions = make_refine_card(
            1, "Compare versions",
            "Compare exact copies and similar sounds. Similarity does not mean a sound is unwanted.",
        )
        self.refine_duplicate_button = add_refine_action(
            archive_actions, 0, "Check duplicates…",
            self.organize_panel.open_duplicate_review,
            "Compare sampled audio and saved fingerprints; checking exact copies is optional and slower. "
            "Only verified exact copies may be preselected.",
        )
        self.refine_check_card, check_actions = make_refine_card(
            3, "Check files",
            "Find technical problems and recording clues, not a verdict on musical quality.",
        )
        self.refine_clutter_button = add_refine_action(
            check_actions, 0, "Check files…", self.organize_panel.open_clutter_review,
            "The clutter report checks dead space, quiet spikes, repetition, names and recording lengths. "
            "New or changed audio is read in full; unchanged checks are reused. It may find little in a clean library.",
        )
        self.refine_priorities_button = add_refine_action(
            check_actions, 1, "Review priorities…",
            self.organize_panel.open_review_priorities,
            "Optional: order and filter results by folder. Priorities do not find more sounds or skip audio checks.",
        )

        self.refine_categories_card, category_actions = make_refine_card(
            4, "Fix categories and tags",
            "Use these tools when a sample is in the wrong category or its Loop / One Shot tag is uncertain.",
        )
        self.sound_matching_button = add_refine_action(
            category_actions, 0, sound_match_dialog.SOUND_MATCHING_LABEL,
            self.open_sound_matching,
            "Listen to samples without a category, choose where they belong, and approve any suggested folder move.",
        )
        self.sound_types_button = add_refine_action(
            category_actions, 1, "Check Loop / One Shot tags…",
            self.organize_panel.open_sound_types,
            "Confirm whether samples are loops or one-shots. Save the tag in Ableton Live; moving files is optional.",
        )
        self._resume_review_buttons = {}
        for scope, actions, row, label in (
            ("collection", collection_actions, 1, "Resume folder review"),
            ("duplicates", archive_actions, 1, "Resume duplicate review"),
            ("clutter", check_actions, 2, "Resume file-check review"),
        ):
            button = tk.Button(
                actions, text=label, command=lambda scope=scope: self.organize_panel.resume_sample_review(scope),
                bg=theme["btn_secondary"], fg=theme["fg_light"],
                activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], bd=0, padx=10, pady=5,
                width=refine_button_width,
            )
            button.grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 4))
            button.grid_remove()
            self._resume_review_buttons[scope] = button
        self.sound_matching_progress_row = tk.Frame(category_actions, bg=theme["bg_panel"])
        self.sound_matching_progress = ttk.Progressbar(
            self.sound_matching_progress_row, mode="indeterminate", length=90,
            style=gui_theme.green_progress_style(self.sound_matching_progress_row),
        )
        self.sound_matching_progress.pack(side="left", padx=(0, 8))
        self.sound_matching_status = tk.StringVar(master=self, value="")
        tk.Label(
            self.sound_matching_progress_row, textvariable=self.sound_matching_status,
            bg=theme["bg_panel"], fg=theme["fg_light"], anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self._sound_matching_after = None
        self.winfo_toplevel().bind(
            sound_match_dialog.LISTENING_CHANGED, self._watch_sound_matching, add="+",
        )

        self.refine_status = self.organize_panel.bloat_status_var
        refine_status_row = tk.Frame(self.refine_panel, bg=theme["bg_dark"])
        refine_status_row.pack(fill="x", padx=16, pady=(8, 4))
        tk.Label(
            refine_status_row, text="Status:", font=("Segoe UI", 9, "bold"),
            bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w",
        ).pack(side="left", padx=(0, 6))
        status_text = tk.Label(
            refine_status_row, textvariable=self.refine_status,
            bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w",
            justify="left", wraplength=900,
        )
        status_text.pack(fill="x", expand=True)
        status_text.bind(
            "<Configure>", lambda event: status_text.configure(wraplength=max(1, event.width)),
        )
        self.refine_progress_row = tk.Frame(self.refine_panel, bg=theme["bg_dark"])
        self.refine_progress = ttk.Progressbar(
            self.refine_progress_row, mode="indeterminate",
            style=gui_theme.green_progress_style(self.refine_progress_row),
        )
        self.refine_stop_button = tk.Button(
            self.refine_progress_row, text=f"{gui_theme.STOP_SYMBOL} Stop clutter report",
            command=self.organize_panel.cancel_bloat_report,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], state="disabled", bd=0, padx=10, pady=5,
        )
        self.refine_stop_button.pack(side="right", padx=(8, 0))
        self.refine_progress.pack(side="left", fill="x", expand=True)
        self._refine_report_active = False
        self.organize_panel.bloat_status_var.trace_add("write", self._sync_refine_progress)
        self.organize_panel.bloat_review_enabled.trace_add("write", self._sync_refine_progress)
        refine_actions.bind("<Configure>", self._fit_refine_cards, add="+")
        self.refine_panel.bind("<Configure>", self._fit_refine_cards, add="+")
        pending = [refine_actions, self.refine_canvas]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            widget.bind("<MouseWheel>", self._scroll_refine_cards, add="+")
            if widget.tk.call("tk", "windowingsystem") == "x11":
                widget.bind("<Button-4>", lambda event: self._scroll_refine_cards(event, -3), add="+")
                widget.bind("<Button-5>", lambda event: self._scroll_refine_cards(event, 3), add="+")
            if isinstance(widget, tk.Button):
                widget.bind("<FocusIn>", self._reveal_refine_control, add="+")
        self._panels = {
            "add": self.import_dashboard,
            "organize": self.organize_panel,
            "refine": self.refine_panel,
        }
        for mode, label in (
            ("add", "Add new sounds"),
            ("organize", "Organize this library"),
            ("refine", "Review samples"),
        ):
            self.content.add(self._panels[mode], text=f"  {label}  ")
        self.content.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.content.bind("<<NotebookTabChanged>>", gui_theme.keep_notebook_focus_visible, add="+")
        self.show_mode("add")

    def show_refine_help(self):
        import tab_cover
        tab_cover.open_guide(self, "Clean up a little at a time")

    def _fit_refine_cards(self, _event=None):
        """Show every Refine card when there is room; otherwise scroll them above the pinned status."""
        canvas = self.refine_canvas
        content = self._refine_actions.winfo_reqheight()
        current = int(canvas.cget("height"))
        panel_height = self.refine_panel.winfo_height()
        if panel_height > 1:
            others = 0
            for row in self.refine_panel.pack_slaves():
                if row is canvas.master:
                    continue
                pady = row.pack_info().get("pady", 0)
                pady = sum(map(int, pady)) if isinstance(pady, tuple) else 2 * int(pady)
                others += row.winfo_reqheight() + pady
            available = panel_height - others
            height = max(80, min(content, available))
        else:
            height = content
        if height != current:
            canvas.configure(height=height)
        canvas.configure(scrollregion=(0, 0, 0, content))
        needs_scroll = content > height
        if needs_scroll and not self.refine_scrollbar.winfo_manager():
            self.refine_scrollbar.pack(side="right", fill="y", before=canvas)
        elif not needs_scroll and self.refine_scrollbar.winfo_manager():
            self.refine_scrollbar.pack_forget()
            canvas.yview_moveto(0)

    def _scroll_refine_cards(self, event, units=None):
        if not self.refine_scrollbar.winfo_manager():
            return None
        if units is None and event.delta:
            if gui_theme.CURRENT_OS == "Darwin":
                units = -max(-3, min(3, event.delta))
            else:
                units = -3 * (1 if event.delta > 0 else -1) * max(1, abs(event.delta) // 120)
        if units is not None:
            self.refine_canvas.yview_scroll(units, "units")
            return "break"
        return None

    def _reveal_refine_control(self, event):
        canvas = self.refine_canvas
        content_height = self._refine_actions.winfo_height()
        if not content_height:
            return
        top = event.widget.winfo_rooty() - self._refine_actions.winfo_rooty()
        bottom = top + event.widget.winfo_height()
        visible_top = canvas.canvasy(0)
        visible_bottom = visible_top + canvas.winfo_height()
        if top < visible_top:
            canvas.yview_moveto(max(0, top - 8) / content_height)
        elif bottom > visible_bottom:
            canvas.yview_moveto((bottom + 8 - canvas.winfo_height()) / content_height)

    def open_sound_matching(self):
        panel = getattr(self.winfo_toplevel(), "tags_panel", None)
        if panel is None:
            tab_matrix.show_notice(
                self.winfo_toplevel(), "Sound matching",
                "Sound matching isn't available until the Library has loaded.",
            )
            return
        panel._open_listening()

    def _watch_sound_matching(self, _event=None):
        """While fingerprinting runs, the card shows how far it has got."""
        if self._sound_matching_after is not None:
            self.after_cancel(self._sound_matching_after)
            self._sound_matching_after = None
        if not self.winfo_exists():
            return
        panel = getattr(self.winfo_toplevel(), "tags_panel", None)
        window = getattr(panel, "_listening_window", None)
        window_open = window is not None and window.winfo_exists()
        text, progress = sound_match_dialog.sound_matching_state(window_open)
        if self.sound_matching_button.cget("text") != text:
            self.sound_matching_button.configure(text=text)
        if progress is None:
            if self.sound_matching_progress_row.winfo_manager():
                self.sound_matching_progress.stop()
                self.sound_matching_progress_row.grid_remove()
        else:
            if self.sound_matching_status.get() != progress:
                self.sound_matching_status.set(progress)
            if not self.sound_matching_progress_row.winfo_manager():
                self.sound_matching_progress_row.grid(
                    row=2, column=0, columnspan=2, sticky="ew", pady=(0, 8),
                )
            job = sound_match_dialog.active_job()
            if job is not None and job.alive():
                self.sound_matching_progress.start(40)
            else:
                self.sound_matching_progress.stop()
        job = sound_match_dialog.active_job()
        if window_open or (job is not None and job.alive()):
            self._sound_matching_after = self.after(1000, self._watch_sound_matching)

    def _sync_refine_progress(self, *_args):
        folder_active = self.organize_panel._folder_review_queue is not None
        active = self.organize_panel._bloat_report_queue is not None or folder_active
        self.refine_duplicate_button.configure(state="disabled" if active else "normal")
        self.refine_folder_button.configure(state="disabled" if active else "normal")
        panel = self.organize_panel
        if panel._folder_review_issues:
            self.refine_folder_issues_button.configure(
                text=f"Folder loading issues ({len(panel._folder_review_issues):,})",
                state="disabled" if active else "normal",
            )
            self.refine_folder_issues_button.grid()
        else:
            self.refine_folder_issues_button.grid_remove()
        for scope, button in self._resume_review_buttons.items():
            state = panel.__dict__ if panel._bloat_review_scope == scope else panel._bloat_workspace_states.get(scope, {})
            count = len(state.get("_bloat_review_candidates") or ())
            if count:
                button.configure(
                    text=f"Resume {'folder' if scope == 'collection' else 'duplicate' if scope == 'duplicates' else 'file-check'} "
                         f"review ({count:,})",
                    state="disabled" if active else "normal",
                )
                button.grid()
            else:
                button.grid_remove()
        if active != self._refine_report_active:
            if active:
                self.refine_progress_row.pack(fill="x", padx=16, pady=4)
                self.refine_progress.start(12)
            else:
                self.refine_progress.stop()
                self.refine_progress_row.pack_forget()
            self._refine_report_active = active
        cancel_event = (self.organize_panel._folder_review_cancel if folder_active
                        else self.organize_panel._bloat_report_cancel_event)
        self.refine_stop_button.configure(
            text=f"{gui_theme.STOP_SYMBOL} Stop " + ("loading folder" if folder_active else
                 "duplicate check" if getattr(panel, "_bloat_report_scope", None) == "duplicates" else "file check"),
            state="normal" if active and cancel_event is not None and not cancel_event.is_set()
            else "disabled"
        )

    def _on_tab_changed(self, _event=None):
        selected = self.content.select()
        for mode, panel in self._panels.items():
            if selected == str(panel):
                self.mode_var.set(mode)
                break
        if self.mode_var.get() == "refine":
            self._sync_refine_progress()
        root = self.winfo_toplevel()
        notebook = getattr(root, "tab_notebook", None)
        if (
            self.mode_var.get() == "organize" and notebook is not None
            and notebook.select() == str(self)
        ):
            self.organize_panel.trigger_instant_volume_safeguard_check()

    def show_mode(self, mode):
        if mode not in self._panels:
            raise ValueError(f"Unknown library workflow: {mode}")
        self.mode_var.set(mode)
        self.content.select(self._panels[mode])
