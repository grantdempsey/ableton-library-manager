import queue
import os
import threading
import tkinter as tk
from tkinter import ttk

import ableton_tags
import gui_theme
import sorter_engine
import sound_match
import tag_evidence
from tab_matrix import ask_confirm, messagebox, show_notice


class LiveTagBatchDialog(tk.Toplevel):
    """Edits a fixed selection through assigned tags, optional extra edits and a previewed save."""

    def __init__(self, browser, paths):
        super().__init__(browser)
        self.browser = browser
        self.paths = tuple(paths)
        self.off_page = len(set(paths) - set(browser._asset_paths.values()))
        self.operations = []
        self.conflicting_tags = set()
        self.plan = None
        self.busy = False
        self.saving = False
        self.save_after_review = False
        self.stop_event = threading.Event()
        self.results = queue.Queue()
        theme = gui_theme.THEME
        self.theme = theme
        font_family = "Helvetica" if self.tk.call("tk", "windowingsystem") == "aqua" else "Segoe UI"
        self.surface = theme["bg_panel"]
        self.field = theme["bg_field"]
        self.edge = theme["border"]
        style = ttk.Style(self)
        style.configure(
            "LiveEditor.Treeview", background=self.field, fieldbackground=self.field,
            foreground=theme["fg_light"], bordercolor=self.edge, rowheight=25,
        )
        style.map(
            "LiveEditor.Treeview", background=[("selected", theme["tag_enabled"])],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "LiveEditor.Treeview.Heading", background=theme["btn_secondary"],
            foreground=theme["fg_light"], font=(font_family, 9, "bold"),
        )
        style.map(
            "LiveEditor.Treeview.Heading",
            background=[("active", theme["btn_secondary_hover"])],
        )
        for suffix in ("TCombobox", "TEntry"):
            name = f"LiveEditor.{suffix}"
            style.configure(
                name, fieldbackground=self.field, foreground=theme["fg_light"],
                bordercolor=self.edge, insertcolor=theme["fg_light"], padding=5,
            )
            style.map(
                name, fieldbackground=[("disabled", theme["bg_panel"]), ("!disabled", self.field)],
                foreground=[("disabled", theme["fg_muted"]), ("!disabled", theme["fg_light"])],
                bordercolor=[("focus", theme["tag_enabled"]), ("!focus", self.edge)],
            )
        self.title("Edit Live tags")
        self.minsize(680, 740)
        browser._place_dialog(self, 760, 700)
        self.configure(bg=gui_theme.THEME["bg_dark"])
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.action_var = tk.StringVar(self, value="Add")
        self.tag_var = tk.StringVar(self)
        self.group_var = tk.StringVar(self, value=browser.live_group_var.get())
        self.replacement_var = tk.StringVar(self)
        self._initial_draft = self._draft_values()
        self.status_var = tk.StringVar(
            self, value="Click an assigned tag or choose an action below. Nothing is saved yet."
        )
        self.header = tk.Frame(self, bg=theme["bg_dark"])
        self.header.pack(fill="x", padx=16, pady=(12, 8))
        self.selection_label = tk.Label(
            self.header,
            text=f"{len(paths):,} {'sound' if len(paths) == 1 else 'sounds'} selected"
                 + (f"  |  {self.off_page:,} not on this page" if self.off_page else ""),
            bg=theme["bg_dark"], fg=theme["accent_neon"],
            font=(font_family, 11, "bold"),
        )
        self.selection_label.pack(anchor="w")
        self.selection_instructions = tk.Label(
            self.header,
            text="Use Reload tags from Live after Live changes. Inherited folder tags must be changed in Live.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], font=(font_family, 9),
        )
        self.selection_instructions.pack(anchor="w", pady=(3, 0))

        self.assigned_frame = tk.Frame(
            self, bg=self.surface, highlightbackground=self.edge, highlightthickness=1,
        )
        self.assigned_frame.pack(fill="x", padx=16, pady=(0, 8))
        assigned_header = tk.Frame(self.assigned_frame, bg=self.surface)
        assigned_header.pack(fill="x", padx=10, pady=(8, 2))
        self.assigned_heading = tk.Label(
            assigned_header, text="Live tags", bg=self.surface, fg=theme["fg_light"],
            font=(font_family, 10, "bold"),
        )
        self.assigned_heading.pack(side="left")
        self.assignment_instructions = tk.Label(
            assigned_header, text="Select a tag to remove or rename it.",
            bg=self.surface, fg=theme["fg_muted"], font=(font_family, 8),
        )
        self.assignment_instructions.pack(side="left", padx=(10, 0))
        assigned_table = tk.Frame(self.assigned_frame, bg=self.surface)
        assigned_table.pack(fill="x", padx=10, pady=(2, 5))
        assigned_scroll = ttk.Scrollbar(assigned_table)
        assigned_scroll.pack(side="right", fill="y")
        self.assigned_tree = ttk.Treeview(
            assigned_table, columns=("tag", "count"), show="headings", height=3,
            selectmode="browse", yscrollcommand=assigned_scroll.set, style="LiveEditor.Treeview"
        )
        self.assigned_tree.heading("tag", text="Group and tag")
        self.assigned_tree.heading("count", text="Selected")
        self._sort_assignments = gui_theme.make_table_sortable(self.assigned_tree)
        self.assigned_tree.column("tag", width=420, minwidth=200)
        self.assigned_tree.column("count", width=100, minwidth=90, stretch=False, anchor="center")
        self.assigned_tree.pack(side="left", fill="x", expand=True)
        assigned_scroll.configure(command=self.assigned_tree.yview)
        self.assigned_tree.bind("<<TreeviewSelect>>", self.select_assignment)
        tools = tk.Frame(self.assigned_frame, bg=self.surface)
        self.folder_suggestion = tk.Frame(self.assigned_frame, bg=self.surface)
        self.folder_suggestion_label = tk.Label(
            self.folder_suggestion, text="", bg=self.surface, fg=theme["fg_light"],
            font=(font_family, 9), justify="left", anchor="w", wraplength=440,
        )
        self.folder_suggestion_label.pack(side="left", fill="x", expand=True)
        self.folder_suggestion_button = tk.Button(
            self.folder_suggestion, text="Use this tag", command=self.use_folder_suggestion,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], relief="flat", bd=0, padx=10, pady=4,
            font=(font_family, 9),
        )
        self.folder_suggestion_button.pack(side="right")
        self.folder_tag = None
        tools.pack(fill="x", padx=10, pady=(0, 8))
        self.tools_frame = tools
        self.suggestion_status = tk.Label(
            tools, textvariable=browser.tag_suggestions_status, wraplength=390,
            bg=self.surface, fg=theme["fg_muted"], font=(font_family, 8), justify="left",
        )
        self.suggestion_status.pack(side="left", fill="x", expand=True)
        self.options_menu = tk.Menu(
            self, tearoff=False, bg=self.surface, fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            borderwidth=0,
        )
        self.options_menu.add_command(label="Reload assigned tags", command=self.refresh_assignments)
        self.options_menu.add_command(
            label="Change suggestion source…", command=browser._choose_live_vocabulary_database
        )
        self.options_button = tk.Menubutton(
            tools, text="More options", menu=self.options_menu,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            relief="flat", bd=0, padx=10, pady=5, font=(font_family, 9),
        )
        self.options_button.pack(side="right")

        controls = tk.Frame(
            self, bg=self.surface, highlightbackground=self.edge, highlightthickness=1,
        )
        self.controls = controls
        controls.pack(fill="x", padx=16, pady=(0, 8))
        self.edit_heading = tk.Label(
            controls, text="Make a change", bg=self.surface, fg=theme["fg_light"],
            font=(font_family, 10, "bold"),
        )
        self.edit_heading.pack(anchor="w", padx=10, pady=(8, 5))
        fields = tk.Frame(controls, bg=self.surface)
        fields.pack(fill="x", padx=10)
        self.action_entry = ttk.Combobox(
            fields, textvariable=self.action_var, values=("Add", "Remove", "Rename"),
            state="readonly", width=10, style="LiveEditor.TCombobox"
        )
        self.action_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.tag_entry = ttk.Combobox(
            fields, textvariable=self.tag_var, width=24, style="LiveEditor.TCombobox"
        )
        self.tag_entry.grid(row=1, column=2, sticky="ew")
        self.replacement_label = tk.Label(
            fields, text="Replace with", bg=self.surface, fg=theme["fg_light"],
            font=(font_family, 9),
        )
        self.replacement_label.grid(row=2, column=0, sticky="w", pady=(7, 0))
        self.replacement_entry = ttk.Entry(
            fields, textvariable=self.replacement_var, style="LiveEditor.TEntry"
        )
        self.replacement_entry.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(7, 0))
        self.group_entry = ttk.Combobox(
            fields, textvariable=self.group_var, values=ableton_tags.TAG_GROUPS, width=16,
            postcommand=self.load_suggestions, style="LiveEditor.TCombobox"
        )
        self.group_entry.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        fields.columnconfigure(2, weight=1)
        for column, label in enumerate(("Action", "Group", "Tag")):
            tk.Label(fields, text=label, bg=self.surface, fg=theme["fg_muted"],
                     font=(font_family, 8, "bold")).grid(
                row=0, column=column, sticky="w", pady=(0, 3),
                padx=(0, 8) if column < 2 else 0,
            )
        self.operation_instructions = tk.Label(
            controls, text="Preview includes this form. Add it to the list to combine several edits.",
            bg=self.surface, fg=theme["fg_muted"], font=(font_family, 8), justify="left",
        )
        self.operation_instructions.pack(anchor="w", padx=10, pady=(6, 4))
        self.listing = tk.Listbox(
            controls, height=2, exportselection=False,
            bg=theme["bg_field"], fg=theme["fg_light"],
            selectbackground=theme["tag_enabled"], selectforeground=theme["fg_light"],
            highlightbackground=theme["border"], highlightcolor=theme["tag_enabled"],
            highlightthickness=1, bd=0, font=(font_family, 9), activestyle="none",
        )
        actions = tk.Frame(controls, bg=self.surface)
        self.actions_frame = actions
        actions.pack(fill="x", padx=10, pady=(0, 8))
        self.queue_button = tk.Button(
            actions, text="Add to list", command=self.enqueue,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], relief="flat", bd=0, padx=10, pady=5,
            font=(font_family, 9),
        )
        self.queue_button.pack(side="left")
        self.remove_button = tk.Button(
            actions, text="Remove selected", command=self.remove,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], relief="flat", bd=0, padx=10, pady=5,
            font=(font_family, 9),
        )

        footer = tk.Frame(self, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=16, pady=(6, 12))
        tk.Label(
            footer, text="Close Ableton Live before saving.",
            bg=theme["bg_dark"], fg=theme["accent_gold"],
            font=(font_family, 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            footer, text="Only tag assignments change. Audio stays untouched; existing sidecars are backed up.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], font=(font_family, 8),
        ).pack(anchor="w", pady=(2, 0))
        self.recovery_warning = tk.Label(
            footer, text="Interrupted saves: close Live, then use History / Recovery to review them.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], font=(font_family, 8),
        )
        self.recovery_warning.pack(anchor="w", pady=(1, 5))
        button_row = tk.Frame(footer, bg=theme["bg_dark"])
        button_row.pack(fill="x")
        self.close_button = tk.Button(
            button_row, text="Close", command=self.close,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            relief="flat", bd=0, padx=12, pady=6, font=(font_family, 9),
        )
        self.close_button.pack(side="left")
        self.stop_button = tk.Button(
            button_row, text="Stop", command=self.stop_read,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], relief="flat", bd=0, padx=12, pady=6,
            font=(font_family, 9),
        )
        self.save_button = tk.Button(
            button_row, text="Review and save", command=self.save, state="disabled",
            bg=theme["btn_secondary"], fg=theme["fg_muted"],
            activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
            disabledforeground=theme["fg_muted"], relief="flat", bd=0, padx=14, pady=6,
            font=(font_family, 9, "bold"),
        )
        self.save_button.pack(side="right")
        self.review_button = tk.Button(
            button_row, text="Preview changes", command=self.review,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], relief="flat", bd=0, padx=12, pady=6,
            font=(font_family, 9),
        )
        self.review_button.pack(side="right", padx=(0, 8))

        preview_frame = tk.Frame(
            self, bg=self.surface, highlightbackground=self.edge, highlightthickness=1,
        )
        preview_frame.pack(fill="both", expand=True, padx=16, pady=(0, 2))
        preview_header = tk.Frame(preview_frame, bg=self.surface)
        preview_header.pack(fill="x", padx=10, pady=(7, 4))
        self.preview_heading = tk.Label(
            preview_header, text="Review", bg=self.surface, fg=theme["fg_light"],
            font=(font_family, 10, "bold"),
        )
        self.preview_heading.pack(side="left")
        tk.Label(
            preview_header, text="Changes are listed by sound.",
            bg=self.surface, fg=theme["fg_muted"], font=(font_family, 8),
        ).pack(side="left", padx=(10, 0))
        self.status_label = tk.Label(
            preview_frame, textvariable=self.status_var, wraplength=660,
            bg=self.surface, fg=theme["fg_muted"], font=(font_family, 8), justify="left",
        )
        self.status_label.pack(fill="x", padx=10, pady=(0, 4))
        self.progress = ttk.Progressbar(
            preview_frame, mode="indeterminate",
            style=gui_theme.green_progress_style(preview_frame),
        )
        preview_body = tk.Frame(preview_frame, bg=self.surface)
        preview_body.pack(fill="both", expand=True, padx=10, pady=(0, 9))
        scroll = ttk.Scrollbar(preview_body)
        scroll.pack(side="right", fill="y")
        self.preview = tk.Text(
            preview_body, height=5, wrap="word", state="disabled",
            yscrollcommand=scroll.set, bg=self.field, fg=theme["fg_light"],
            insertbackground=theme["fg_light"], selectbackground=theme["tag_enabled"],
            selectforeground=theme["fg_light"], highlightbackground=self.edge,
            highlightcolor=theme["tag_enabled"], highlightthickness=1, bd=0,
            font=(font_family, 9), padx=10, pady=7,
        )
        self.preview.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self.preview.yview)
        self.edit_controls = (
            self.tag_entry, self.replacement_entry, self.queue_button,
            self.remove_button, self.review_button, self.group_entry,
            self.options_button, self.assigned_tree
        )
        self.tag_var.trace_add("write", self.invalidate)
        self.replacement_var.trace_add("write", self.invalidate)
        self.action_var.trace_add("write", self.invalidate)
        self.group_var.trace_add("write", self.invalidate)
        self.tag_entry.configure(postcommand=self.load_suggestions)
        self._show_rename_fields()
        self._initial_refresh_id = self.after_idle(self.refresh_assignments)

    def load_suggestions(self):
        self.browser._load_live_tag_suggestions()
        self.browser._update_tag_suggestion_choices()

    def select_assignment(self, _event=None):
        if self.busy:
            return
        selection = self.assigned_tree.selection()
        if selection:
            tag, count = self.assigned_tree.item(selection[0], "values")
            self.tag_var.set(tag)
            self.group_var.set(tag.split("|")[0])
            if self.action_var.get().casefold() == "add":
                self.action_var.set("Remove")
            self.invalidate()
            if tag in self.conflicting_tags:
                self.status_var.set(
                    f"{tag} has conflicting decisions; Live may show a different result. "
                    "Review it in Live before removing or renaming it."
                )
            else:
                self.status_var.set(
                    f"{tag} is assigned to {count.replace('/', ' of ')} selected sounds. The form is set to "
                    f"{self.action_var.get()}; nothing is saved yet."
                )

    def refresh_assignments(self):
        if self._initial_refresh_id is not None:
            self.after_cancel(self._initial_refresh_id)
            self._initial_refresh_id = None
        if self.busy:
            return
        self.invalidate()
        self.set_busy(True)
        self.status_var.set("Reading assigned Live tags. No sample tags are being written.")
        def worker():
            try:
                sorter_engine.refresh_live_tag_cache(self.paths)
                if self.stop_event.is_set():
                    self.results.put(("assignments", None, None))
                    return
                summary = sorter_engine.summarize_asset_selection(self.paths)
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                self.results.put(("assignments", None, error))
            else:
                self.results.put(("assignments", summary, None))
        threading.Thread(target=worker, daemon=True).start()
        self.after(30, self.finish)

    def show_assignments(self, summary):
        self.conflicting_tags = set(summary.get("conflicting_live_counts", {}))
        self.assignment_instructions.configure(
            text="Some tags conflict; check them in Live." if self.conflicting_tags
            else "Select a tag to remove or rename it."
        )
        self.assigned_tree.delete(*self.assigned_tree.get_children())
        for tag, count in sorted(summary["live_counts"].items()):
            self.assigned_tree.insert("", "end", values=(tag, f"{count:,}/{len(self.paths):,}"))
        self._sort_assignments()
        self.show_folder_suggestion(summary["live_counts"])

    def show_folder_suggestion(self, live_counts):
        """Offer one Live type tag: from the sounds' fingerprints when they agree, else their folder."""
        root = gui_theme.USER_LIBRARY_PATH
        folder = tag_evidence.folder_live_tag(self.paths, root)
        self._suggestion_token = getattr(self, "_suggestion_token", 0) + 1
        token = self._suggestion_token
        self._show_suggestion(live_counts, folder, None)
        results = queue.Queue()
        paths = tuple(self.paths)

        def work():
            try:
                results.put((sound_match.sounds_like(paths, root), None))
            except Exception as error:  # noqa: BLE001 - report failure without blocking tag editing
                results.put((None, error))

        def poll():
            if not self.winfo_exists() or token != self._suggestion_token:
                return
            try:
                sounds, error = results.get_nowait()
            except queue.Empty:
                self.after(50, poll)
                return
            if sounds is not None or error is not None:
                self._show_suggestion(live_counts, folder, sounds, error=error)

        threading.Thread(target=work, daemon=True).start()
        self.after(50, poll)

    def _show_suggestion(self, live_counts, folder, sounds, *, error=None):
        total = len(self.paths)
        sound_tag = sound_match.live_tag_for_folder(sounds["label"]) if sounds else None
        if sound_tag:
            heard = f"{sounds['count']:,} of {total:,}"
            if folder and folder[1] == sound_tag:
                text = (f"These sounds are in {folder[0]} and sound like it too ({heard} by fingerprint). "
                        f"Tag them {sound_tag} so Live can filter them?")
            elif folder:
                text = (f"These sounds are in {folder[0]}, but by fingerprint {heard} sound like "
                        f"{sounds['label']}. Tag them {sound_tag}?")
            else:
                text = (f"By fingerprint, {heard} sound like {sounds['label']}. "
                        f"Tag them {sound_tag} so Live can filter them too?")
            tag = sound_tag
        elif folder:
            text = f"These sounds are in {folder[0]}. Tag them {folder[1]} so Live can filter them too?"
            tag = folder[1]
        else:
            tag = None
        if not tag or live_counts.get(tag, 0) >= total:
            self.folder_tag = None
            text = ""
        else:
            self.folder_tag = tag
        if error is not None:
            text = " ".join(part for part in (text, f"Could not check sounds: {error}") if part)
        if not text:
            self.folder_suggestion.pack_forget()
            return
        if self.folder_tag:
            self.folder_suggestion_button.configure(state="normal")
            if not self.folder_suggestion_button.winfo_manager():
                self.folder_suggestion_button.pack(side="right")
        else:
            self.folder_suggestion_button.configure(state="disabled")
            self.folder_suggestion_button.pack_forget()
        self.folder_suggestion_label.configure(text=text)
        self.folder_suggestion.pack(fill="x", padx=10, pady=(0, 4), before=self.tools_frame)

    def use_folder_suggestion(self):
        if self.busy or not self.folder_tag:
            return
        self.action_var.set("Add")
        self.group_var.set(self.folder_tag.split("|")[0])
        self.tag_var.set(self.folder_tag)
        self.invalidate()
        self.status_var.set(
            f"Ready to add {self.folder_tag}. Preview or review and save; nothing is saved yet."
        )

    def set_preview(self, text):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    def _draft_values(self):
        return (
            self.action_var.get(), self.tag_var.get(),
            self.group_var.get(), self.replacement_var.get(),
        )

    def _set_save_enabled(self, enabled):
        primary = self.theme["btn_primary"] if enabled else self.theme["btn_secondary"]
        foreground = self.theme["btn_primary_fg"] if enabled else self.theme["fg_muted"]
        self.save_button.configure(
            state="normal" if enabled else "disabled",
            text="Save reviewed changes" if self.plan is not None else "Review and save",
            bg=primary, fg=foreground,
        )

    def invalidate(self, *_args):
        self.plan = None
        self.save_after_review = False
        has_draft = bool(
            self.operations or self.tag_var.get().strip() or self.replacement_var.get().strip()
        )
        self._set_save_enabled(has_draft)
        self.set_preview("Preview changes to see the exact edits for each sound.")
        has_current_edit = bool(self.tag_var.get().strip() or self.replacement_var.get().strip())
        queued_count = len(self.operations)
        if has_current_edit:
            self.status_var.set(
                f"Edit ready. Review and save, or preview first. "
                f"{queued_count:,} additional edit(s) queued; nothing saved."
            )
        elif queued_count:
            self.status_var.set(
                f"{queued_count:,} edit(s) queued. Preview or review and save them; nothing saved."
            )
        else:
            self.status_var.set("Choose an action and tag, or select a tag above. Nothing is saved yet.")
        if self.operations:
            self.queue_button.configure(text="Add another")
            self.listing.pack(fill="x", padx=10, pady=(0, 5), before=self.actions_frame)
            self.remove_button.pack(side="left")
        else:
            self.queue_button.configure(text="Add to list")
            self.listing.pack_forget()
            self.remove_button.pack_forget()
        self._show_rename_fields()

    def _show_rename_fields(self):
        for control in (self.replacement_label, self.replacement_entry):
            if self.action_var.get().casefold() == "rename":
                control.grid()
            else:
                control.grid_remove()

    def _current_operation(self):
        try:
            action = self.action_var.get().casefold()
            if action not in {"add", "remove", "rename"}:
                raise ValueError("Choose add, remove, or rename.")
            tag = ableton_tags.qualify_tag(self.tag_var.get(), self.group_var.get())
            replacement = (
                ableton_tags.qualify_tag(self.replacement_var.get(), self.group_var.get()) if action == "rename" else None
            )
        except ValueError as error:
            messagebox.showerror("Invalid Live tag action", str(error), parent=self)
            return None
        return ableton_tags.TagOperation(action, tag, replacement)

    def enqueue(self):
        if self.busy:
            return
        operation = self._current_operation()
        if operation is None:
            return
        self.operations.append(operation)
        self.listing.insert(
            "end", f"{operation.action}: {operation.tag}"
            + (f" -> {operation.replacement}" if operation.replacement else "")
        )
        self.tag_var.set("")
        self.replacement_var.set("")
        self.invalidate()
        self.tag_entry.focus_set()

    def remove(self):
        if self.busy:
            return
        selection = self.listing.curselection()
        if selection:
            self.operations.pop(selection[0])
            self.listing.delete(selection[0])
            self.invalidate()

    def set_busy(self, busy, saving=False):
        self.busy = busy
        self.saving = saving
        if busy:
            self.stop_event.clear()
            self.progress.pack(fill="x", padx=10, pady=(0, 4), before=self.preview.master)
            self.progress.start(40)
            if not saving:
                self.stop_button.configure(state="normal")
                self.stop_button.pack(side="left", padx=(8, 0), after=self.close_button)
        else:
            self.progress.stop()
            self.progress.pack_forget()
            self.stop_button.pack_forget()
        for control in self.edit_controls:
            if control is self.assigned_tree:
                control.state(["disabled"] if busy else ["!disabled"])
            else:
                control.configure(state="disabled" if busy else "normal")
        self.action_entry.configure(state="disabled" if busy else "readonly")
        self.close_button.configure(state="disabled" if busy else "normal")
        self._set_save_enabled(False)
        self.browser._show_selected_asset()

    def stop_read(self):
        if self.busy and not self.saving:
            self.stop_event.set()
            self.stop_button.configure(state="disabled")
            self.status_var.set(
                "Stopping after the current check. An in-progress index refresh may finish; no tags are saved."
            )

    def review(self, save_after_review=False):
        if self.busy:
            return
        operations = list(self.operations)
        if self.tag_var.get().strip() or self.replacement_var.get().strip():
            operation = self._current_operation()
            if operation is None:
                return
            operations.append(operation)
        if not operations:
            show_notice(self, "Edit Live tags", "Enter a tag or add an extra change first.")
            return
        if self._initial_refresh_id is not None:
            self.after_cancel(self._initial_refresh_id)
            self._initial_refresh_id = None
        self.invalidate()
        self.save_after_review = save_after_review
        self.set_busy(True)
        operations = tuple(operations)
        self.status_var.set("Preparing changes. No tags have been saved.")
        def worker():
            try:
                sorter_engine.refresh_live_tag_cache(self.paths)
                if self.stop_event.is_set():
                    self.results.put(("review", None, None))
                    return
                summary = sorter_engine.summarize_asset_selection(self.paths)
                if self.stop_event.is_set():
                    self.results.put(("review", None, None))
                    return
                derived_tags = sorter_engine.catalog_nonmanual_tags(self.paths)
                if self.stop_event.is_set():
                    self.results.put(("review", None, None))
                    return
                inherited_tags = sorter_engine.catalog_inherited_tags(self.paths)
                plan = ableton_tags.prepare_batch(
                    self.paths, operations, derived_tags=derived_tags, inherited_tags=inherited_tags,
                )
                plan.catalog_nonmanual_tags = derived_tags
                plan.catalog_inherited_tags = inherited_tags
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                self.results.put(("review", None, error))
            else:
                self.results.put(("review", (plan, summary), None))
        threading.Thread(target=worker, daemon=True).start()
        self.after(30, self.finish)

    def save(self):
        if self.busy:
            return
        if self.plan is None:
            self.review(save_after_review=True)
            return
        lease = gui_theme.claim_library_job(self, "Live tag save")
        if lease is None:
            return
        plan = self.plan
        self.set_busy(True, saving=True)
        self.status_var.set("Saving reviewed sidecars. This cannot be stopped safely; do not close the app.")
        def worker():
            try:
                sorter_engine.summarize_asset_selection(self.paths)
                if sorter_engine.catalog_nonmanual_tags(self.paths) != plan.catalog_nonmanual_tags:
                    raise ValueError("Live catalog tags changed during review. Preview again.")
                if sorter_engine.catalog_inherited_tags(self.paths) != plan.catalog_inherited_tags:
                    raise ValueError("Inherited Live tags changed during review. Preview again.")
                backups = plan.commit(recovery_directory=sorter_engine.tag_edit_recovery_directory())
            except ableton_tags.TagEditSavedError as error:
                try:
                    sorter_engine.refresh_live_tag_cache(self.paths)
                    summary = sorter_engine.summarize_asset_selection(self.paths)
                except (OSError, ValueError, sorter_engine.sqlite3.Error) as refresh_error:
                    self.results.put(("saved_recovery", None, OSError(
                        f"{error}\nThe saved tags could not be refreshed: {refresh_error}"
                    )))
                else:
                    self.results.put(("saved_recovery", summary, error))
                return
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                self.results.put(("save", None, error))
                return
            try:
                sorter_engine.refresh_live_tag_cache(self.paths)
                summary = sorter_engine.summarize_asset_selection(self.paths)
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                self.results.put(("cache", backups, error))
            else:
                self.results.put(("save", (backups, summary), None))
        try:
            thread = gui_theme.start_background_job(self, worker, lease=lease)
        except RuntimeError as error:
            self.results.put(("save", None, error))
            self.after(30, self.finish)
            return
        if thread is None:
            self.set_busy(False)
            self._set_save_enabled(True)
            return
        self.after(30, self.finish)

    def finish(self):
        try:
            stage, result, error = self.results.get_nowait()
        except queue.Empty:
            self.after(30, self.finish)
            return
        stopped = self.stop_event.is_set() and stage in ("review", "assignments")
        self.set_busy(False)
        if error is not None:
            self.plan = None
            self.save_after_review = False
            if stage == "saved_recovery":
                self.operations.clear()
                self.listing.delete(0, "end")
                self.tag_var.set("")
                self.replacement_var.set("")
                self.status_var.set("Tags saved; recovery record needs review. Rescan the library.")
                warning = str(error)
                if result is not None:
                    self.show_assignments(result)
                    try:
                        self.browser._render_results(refresh_sidebar=True)
                    except (OSError, ValueError, sorter_engine.sqlite3.Error) as refresh_error:
                        warning += f"\nThe Library display could not refresh: {refresh_error}"
                messagebox.showwarning(
                    "Tags saved - recovery needs review",
                    f"{warning}\n\nDo not repeat this edit. Close Live and use History / Recovery, "
                    "then rescan the library.",
                    parent=self,
                )
            elif stage == "cache":
                self.operations.clear()
                self.listing.delete(0, "end")
                self.tag_var.set("")
                self.replacement_var.set("")
                self.status_var.set("Sidecars saved. Index refresh failed; rescan the library.")
                messagebox.showerror(
                    "Tags Saved - Index Refresh Failed",
                    f"The sidecars were saved, but the index could not refresh: {error}\n"
                    "Rescan the library. Do not repeat this batch just to refresh the display.",
                    parent=self
                )
            elif stage == "assignments":
                self.status_var.set("Could not read assigned tags. Reload to retry; no tag assignments were written.")
                messagebox.showerror("Read Live Tags Failed", str(error), parent=self)
            else:
                self.status_var.set(
                    "Tag save did not finish. Edits were kept; check History / Recovery before retrying."
                    if stage == "save" else "Tag edit failed. Review the error before retrying."
                )
                messagebox.showerror("Live Tag Edit Failed", str(error), parent=self)
                has_draft = bool(
                    self.operations or self.tag_var.get().strip() or self.replacement_var.get().strip()
                )
                if has_draft:
                    self._set_save_enabled(True)
            if stage in ("save", "cache", "saved_recovery"):
                self.winfo_toplevel()._root().event_generate("<<LibraryChanged>>", when="tail")
            return
        if stopped:
            self.plan = None
            self.save_after_review = False
            self.status_var.set("Stopped. No tags were saved; your edits are still available.")
            has_draft = bool(self.operations or self.tag_var.get().strip() or self.replacement_var.get().strip())
            self._set_save_enabled(has_draft)
            return
        if stage == "assignments":
            self.show_assignments(result)
            has_draft = bool(self.operations or self.tag_var.get().strip() or self.replacement_var.get().strip())
            self._set_save_enabled(has_draft)
            self.status_var.set(
                "Choose Add to assign a tag, or select an assigned tag to remove or rename it. Nothing saved."
                if result["live_counts"] else "No Live tags found. Refresh the Live catalog or add a tag."
            )
        elif stage == "review":
            result, summary = result
            self.show_assignments(summary)
            self.plan = result
            save_after_review = self.save_after_review
            self.save_after_review = False
            self.status_var.set(
                f"{len(result.sample_changes):,} "
                f"{'sound' if len(result.sample_changes) == 1 else 'sounds'} will change; "
                f"{result.unchanged_count:,} unchanged. No tags saved yet. "
                "Interrupted saves can be reviewed in History / Recovery."
            )
            lines = []
            for path, added, removed in result.sample_changes[:200]:
                lines.extend((os.path.basename(path), f"  Location: {path}"))
                lines.extend(f"  + {tag}" for tag in added)
                lines.extend(f"  - {tag}" for tag in removed)
            if len(result.sample_changes) > 200:
                lines.append(f"... {len(result.sample_changes) - 200:,} more changed sounds (included in save).")
            self.set_preview(
                "\n".join(lines) or "No net changes. Refresh the Live catalog if a tag is missing."
            )
            if result.changes:
                self._set_save_enabled(True)
                if save_after_review:
                    additions = sorted({tag for _path, added, _removed in result.sample_changes for tag in added})
                    removals = sorted({tag for _path, _added, removed in result.sample_changes for tag in removed})
                    summary_lines = [
                        f"{len(result.sample_changes):,} sound(s) will change.",
                        f"{len(result.changes):,} sidecar(s) will be written; existing sidecars are backed up.",
                    ]
                    if additions:
                        summary_lines.append("Add: " + ", ".join(additions))
                    if removals:
                        summary_lines.append("Remove: " + ", ".join(removals))
                    summary_lines.extend((
                        "Automatic tags are hidden for affected sounds.",
                        "Catalog results may be out of date; refresh after changes in Live.",
                        "Audio files will not change.",
                        "Close Ableton Live before saving.",
                        "If saving is interrupted, close Live and use History / Recovery before editing again.",
                    ))
                    if ask_confirm(self, "Save Live tag changes?", "\n\n".join(summary_lines), "Save changes"):
                        self.save()
                    else:
                        self.status_var.set("Review ready. Nothing saved; select Save changes when ready.")
        else:
            backups, summary = result
            self.plan = None
            self.operations.clear()
            self.listing.delete(0, "end")
            self.tag_var.set("")
            self.replacement_var.set("")
            self.set_preview("")
            self.status_var.set(
                f"Changes saved. {len(backups):,} sidecar backup(s) created. "
                "Live acceptance is not verified."
            )
            self.show_assignments(summary)
            self.winfo_toplevel()._root().event_generate("<<LibraryChanged>>", when="tail")
            try:
                self.browser._render_results(refresh_sidebar=True)
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                messagebox.showerror(
                    "Tags Saved - Display Refresh Failed",
                    f"Sidecars and index were saved. Refresh the Library display: {error}", parent=self
                )

    def close(self):
        if self.busy:
            show_notice(self, "Edit Live tags", "Wait for the current tag operation to finish.")
            return
        has_draft = (
            self._draft_values() != self._initial_draft
            and (self.tag_var.get().strip() or self.replacement_var.get().strip())
        )
        if (self.operations or self.plan is not None or has_draft) and not ask_confirm(
            self, "Discard Live tag changes", "Discard these unsaved edits? No files will change.",
            "Discard"
        ):
            return
        self.browser._live_batch_dialog = None
        self.destroy()
        self.browser._show_selected_asset()
