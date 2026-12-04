# tab_organize.py - Piece 1: Framework Component Initialization & UI Grid Layout
import tkinter as tk
from tkinter import ttk, filedialog
from tab_matrix import messagebox, themed_dialog, ask_confirm, show_notice
import os
import sys
import threading
import queue
import zipfile
import json
import tempfile
import hashlib
import sqlite3
from collections import Counter

from audio_preview import AudioPreview, AutoPlaySelection, autoplay_error_message
from audio_duration import DurationCheck, format_duration
from favorite_suggestions import LIVE_TYPE_PREFIX
import clutter_priorities
from review_filters import TreeReviewFilters, length_bounds
import favorite_suggestions
from favorite_suggestions_dialog import FavoriteSuggestionsDialog
from review_choices import open_review_choices
from waveform_preview import OriginalSoundPreview, WaveformPreview
import gui_theme
import sorter_engine
import tag_evidence
import tag_review_dialog
import sound_match_dialog
import ableton_tags
import performance_log
import library_jobs
from job_progress import JobOutcome, JobProgress, JobResult, format_job_summary, format_progress, undo_hint


def _configure_bloat_dialog_styles(window):
    theme = gui_theme.THEME
    font_family = (
        "Helvetica" if window.tk.call("tk", "windowingsystem") == "aqua"
        else "Segoe UI"
    )
    style = ttk.Style(window)
    style.configure("Bloat.TFrame", background=theme["bg_dark"])
    style.configure(
        "Bloat.TLabel", background=theme["bg_dark"], foreground=theme["fg_light"],
        font=(font_family, 9),
    )
    style.configure(
        "Bloat.TEntry", fieldbackground=theme["bg_field"],
        foreground=theme["fg_light"], bordercolor=theme["border"],
        insertcolor=theme["fg_light"], padding=5, font=(font_family, 9),
    )
    style.map(
        "Bloat.TEntry",
        fieldbackground=[("disabled", theme["bg_panel"]), ("!disabled", theme["bg_field"])],
        foreground=[("disabled", theme["fg_muted"]), ("!disabled", theme["fg_light"])],
        bordercolor=[("focus", theme["tag_enabled"]), ("!focus", theme["border"])],
    )
    style.configure(
        "Bloat.TButton", background=theme["bg_panel"], foreground=theme["fg_light"],
        bordercolor=theme["border"], padding=(10, 5),
        font=(font_family, 9, "bold"),
    )
    style.map(
        "Bloat.TButton",
        background=[
            ("disabled", theme["bg_field"]),
            ("pressed", theme["hover_dark"]),
            ("active", theme["hover_dark"]),
        ],
        foreground=[
            ("disabled", theme["fg_muted"]),
            ("active", theme["fg_light"]),
        ],
    )
    style.configure(
        "Bloat.TScrollbar", background=theme["bg_panel"],
        troughcolor=theme["bg_dark"], bordercolor=theme["bg_dark"],
        arrowcolor=theme["fg_muted"],
    )
    style.layout(
        "Bloat.TScrollbar", style.layout("Vertical.TScrollbar"),
    )
    style.map("Bloat.TScrollbar", background=[("active", theme["hover_dark"])])


class OrganizeTab(ttk.Frame):
    def __init__(self, parent, status_label_ref):
        """Initializes the master user library optimization panel with backup safeguards."""
        super().__init__(parent)
        self.status_lbl = status_label_ref
        
        self.library_dir_var = tk.StringVar(value="")
        self.backup_required_var = tk.BooleanVar(value=True)
        self.backup_location_var = tk.StringVar(value="")
        self.nested_repair_suggestions = []
        self.active_sorter = None
        self.preview_running = False
        self.reviewed_plan = None
        self._reviewed_settings = None
        self._volume_results = queue.Queue()
        self._volume_thread = None
        self._volume_notice_target = None
        self._volume_warning = ""
        self._rules_notice = ""
        self._job_results = queue.Queue()
        self._job_pending = False
        self._nested_repair_cancel = None
        self._cleanup_lease = None
        self._sort_pending = False
        self._console_messages = queue.Queue()
        self._bloat_report_queue = None
        self._folder_review_queue = None
        self._folder_review_cancel = None
        self._folder_review_issues = ()
        self._bloat_collection_root = ""
        self._bloat_cleanup_queue = None
        self._bloat_cleanup_destination = None
        self._bloat_cleanup_callback = None
        self._bloat_cleanup_dialog_parent = None
        self._bloat_cleanup_status_callback = None
        self._bloat_report_cancel_event = None
        self._bloat_candidate_paths = None
        self._bloat_review_candidates = None
        self._bloat_report_available = False
        self._bloat_candidate_identities = {}
        self._bloat_kick_snare_matches = None
        self._bloat_archive_queue = {}
        self._bloat_favorite_queue = {}
        self._bloat_review_scope = "clutter"
        self._bloat_workspace_states = {}
        self._bloat_refresh_running = False
        self._bloat_refresh_generation = 0
        self._bloat_refresh_cancel = threading.Event()
        self.bloat_status_var = tk.StringVar(value="Choose a task to get started.")
        self.bloat_review_enabled = tk.BooleanVar(value=True)
        
        self.setup_ui_layout()
        self.library_dir_var.trace_add("write", self._invalidate_review)
        self.backup_required_var.trace_add("write", self._invalidate_review)
        self.after(30, self._poll_job_results)
        self.after(50, self.prepopulate_user_library_path)

        # 🌟 FIXED INTERCEPT BIND: Checks event targets cleanly to suppress recursive sub-widget event bubbling
        self.bind("<Visibility>", lambda e: self.handle_tab_view_activation(e))
        root = self.winfo_toplevel()
        refresh_binding = root.bind("<<LibraryChanged>>", self._refresh_bloat_presence, add="+")

        def release_refresh(event):
            if event.widget is self:
                self._bloat_refresh_cancel.set()
                if self._folder_review_cancel is not None:
                    self._folder_review_cancel.set()
                root.unbind("<<LibraryChanged>>", refresh_binding)

        self.bind("<Destroy>", release_refresh, add="+")

    @staticmethod
    def _check_bloat_presence(items, cancel):
        missing, errors = [], []
        for item in items:
            if cancel.is_set():
                break
            path = item["path"]
            try:
                os.stat(path, follow_symlinks=False)
            except FileNotFoundError:
                if item.get("verification_pending"):
                    errors.append(f"{path}: an earlier action still needs verification in History / Recovery.")
                else:
                    missing.append(path)
            except OSError as error:
                errors.append(f"{path}: {error}")
        return missing, errors

    def _refresh_bloat_presence(self, event=None):
        if event is not None:
            self._bloat_refresh_generation += 1
        if self._bloat_refresh_running or not self._bloat_review_candidates:
            return
        generation = self._bloat_refresh_generation
        try:
            lease = library_jobs.coordinator.claim("Refresh review results")
        except OSError as error:
            self.bloat_status_var.set(f"Review refresh could not start: {error}. Existing results were kept.")
            return
        if lease is None:
            self.after(100, self._refresh_bloat_presence)
            return
        self._bloat_refresh_running = True
        results = queue.Queue()
        items = tuple(self._bloat_review_candidates)
        clutter = getattr(self, "_bloat_review_scope", "clutter") == "clutter"
        library = gui_theme.USER_LIBRARY_PATH

        def inspect():
            missing, errors = self._check_bloat_presence(items, self._bloat_refresh_cancel)
            protected = []
            if clutter and not self._bloat_refresh_cancel.is_set():
                try:
                    favorites = {
                        os.path.normcase(os.path.abspath(path))
                        for path in sorter_engine.list_indexed_assets(
                            library_root=library, favorites_only=True, limit=-1, paths_only=True,
                        )
                    }
                    protected = [
                        item["path"] for item in items
                        if os.path.normcase(os.path.abspath(item["path"])) in favorites
                        and not item.get("verification_pending")
                    ]
                except (OSError, ValueError, sqlite3.Error) as error:
                    errors.append(f"Favorites could not be verified: {error}. Existing results were kept.")
            return missing, protected, errors

        def work():
            reported = False
            try:
                results.put(inspect())
                reported = True
            finally:
                if not reported:
                    results.put(([], [], [
                        f"Unexpected review refresh error: {sys.exc_info()[1]}. Existing results were kept."
                    ]))

        def finish():
            try:
                missing, protected, errors = results.get_nowait()
            except queue.Empty:
                self.after(30, finish)
                return
            self._bloat_refresh_running = False
            if generation != self._bloat_refresh_generation:
                self._refresh_bloat_presence()
                return
            OrganizeTab._remove_bloat_moved_paths(self, missing, across_views=True)
            OrganizeTab._remove_bloat_moved_paths(self, protected)
            self.winfo_toplevel().event_generate("<<ClutterReviewChanged>>", when="tail")
            if errors:
                show_notice(
                    self.winfo_toplevel(), "Review refresh needs attention",
                    "Unverifiable sounds and their choices were kept.\n\n" + "\n".join(errors[:5]),
                )

        try:
            thread = gui_theme.start_background_job(
                self, work, lease=lease, cancel=self._bloat_refresh_cancel.set,
            )
        except RuntimeError as error:
            self._bloat_refresh_running = False
            self.bloat_status_var.set(f"Review refresh could not start: {error}. Existing results were kept.")
            return
        if thread is None:
            self._bloat_refresh_running = False
            return
        self.after(30, finish)

    def open_sound_types(self):
        import sound_match_dialog

        owner = self.winfo_toplevel()
        browser = getattr(owner, "tags_panel", None)
        if browser is None:
            messagebox.showinfo("Audio type check", "Open the Library and scan it first.", parent=owner)
            return
        if os.path.normcase(os.path.abspath(self.library_dir_var.get())) != os.path.normcase(
            os.path.abspath(gui_theme.USER_LIBRARY_PATH)
        ):
            messagebox.showinfo(
                "Audio type check", "Select this library as the active Library before checking its audio.",
                parent=owner,
            )
            return
        window = getattr(self, "_sound_types_window", None)
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            return
        self._sound_types_window = sound_match_dialog.open_placement_review(browser, type_review=True)

    def handle_tab_view_activation(self, event):
        """Triggers path cleaning constraints and runs the rules intercept scanning loop seamlessly on view."""
        # 🌟 CRITICAL SAFETY SHIELD: Only run if the event target matches this specific frame container widget
        if event.widget == self:
            self.strip_text_highlights()
            self.check_for_new_learned_rules_intercept()

    def setup_ui_layout(self):
        """Create a scrollable cleanup workspace that remains usable on short screens."""
        t = gui_theme.THEME

        canvas = tk.Canvas(self, bg=t["bg_dark"], highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = ttk.Frame(canvas)
        self._organize_canvas = canvas
        self._organize_content = content
        self._organize_window = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", self._resize_workspace)
        canvas.bind("<Configure>", self._resize_workspace)

        heading = tk.Frame(content, bg=t["bg_dark"])
        heading.pack(fill="x", padx=15, pady=8)
        header_lbl = ttk.Label(heading, text="Clean up an existing library", font=("Segoe UI", 12, "bold"))
        header_lbl.pack(side="left")
        self.organize_help_button = tk.Button(
            heading, text="Organize help…", command=self.show_organize_help,
            bg=t["btn_secondary"], fg=t["fg_light"], bd=0, padx=8,
            takefocus=True,
            activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
        )
        self.organize_help_button.pack(side="right")
        tk.Label(
            content,
            text="The app checks each sound's type and category, reusing earlier audio-check results when available. "
                 "New sounds take longer; "
                 "uncertain categories stay in place. Files in repeated folders may also move. "
                 "Preview is optional; moves can be undone. Keep a backup.",
            font=("Segoe UI", 9), bg=t["bg_dark"], fg=t["fg_muted"],
            justify="left", anchor="w", wraplength=900
        ).pack(fill="x", padx=15, pady=(0, 8))

        # 2. TARGET DIRECTORY SELECTION BLOCK
        src_group = ttk.LabelFrame(content, text=" 1. Choose the library ")

        f_src_row = tk.Frame(src_group, bg=t["bg_dark"])
        f_src_row.pack(fill="x", padx=15, pady=8)

        self.ent_src = tk.Entry(
            f_src_row, font=("Consolas", 9), bg=t["bg_field"], fg=t["accent_gold"],
            readonlybackground=t["bg_field"], state="readonly", bd=0, highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["tag_enabled"], relief="flat",
            textvariable=self.library_dir_var, insertbackground=t["fg_light"],
        )
        self.ent_src.pack(side="left", fill="x", expand=True, ipady=3)

        btn_browse_src = tk.Button(
            f_src_row, text="Change…", font=("Segoe UI", 8),
            bg=t["bg_dark"], fg=t["fg_muted"], activebackground=t["hover_dark"], activeforeground=t["tag_enabled"],
            bd=0, highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["border"], relief="flat", padx=10, command=self.select_library_directory
        )
        btn_browse_src.pack(side="right", padx=(8, 0))

        # 3. SAFETY CARD: keep the size warning next to the backup choice
        safety_group = tk.Frame(
            content, bg=t["bg_field"], bd=0, highlightthickness=1, relief="flat",
            highlightbackground=t["bg_panel"], highlightcolor=t["bg_panel"]
        )
        self.safety_group = safety_group
        safety_group.pack(fill="x", padx=15, pady=10)
        self.f_alert_box = tk.Frame(safety_group, bg=t["bg_field"])
        self.f_alert_box.pack(fill="x", padx=12, pady=(8, 2))
        
        self.lbl_alert = tk.Label(
            self.f_alert_box, 
            text="⚠️ This changes files inside the selected library. Keep the backup option on unless you have another backup.",
            font=("Segoe UI", 11, "bold"), bg=t["bg_field"], fg="#ff9900",
            anchor="w", justify="left", wraplength=900
        )
        self.lbl_alert.pack(fill="x", pady=8)

        repair_group = ttk.LabelFrame(content, text=" Advanced repair: repeated folders ")
        repair_group.pack(fill="x", padx=15, pady=(0, 8))
        tk.Label(
            repair_group,
            text="Find repeated folders such as Samples/Samples or Loops/.../Loops. "
                 "Nothing moves until you review and approve the suggestions.",
            font=("Segoe UI", 8), bg=t["bg_dark"], fg=t["fg_muted"],
            anchor="w", justify="left", wraplength=900
        ).pack(fill="x", padx=10, pady=(6, 3))
        repair_actions = tk.Frame(repair_group, bg=t["bg_dark"])
        repair_actions.pack(fill="x", padx=10, pady=(0, 6))
        self.scan_nested_btn = tk.Button(
            repair_actions, text="Find repeated folders", command=self.scan_nested_folders,
            bg=t["btn_primary"], fg=t["btn_primary_fg"],
            activebackground=t["btn_primary_hover"], activeforeground=t["btn_primary_fg"],
            disabledforeground=t["fg_muted"], bd=1
        )
        self.scan_nested_btn.pack(side="left")
        self.repair_nested_btn = tk.Button(
            repair_actions, text="Repair all found files", command=self.repair_nested_folders,
            bg=t["btn_secondary"], fg=t["fg_muted"], activebackground=t["btn_primary_hover"],
            activeforeground=t["btn_primary_fg"], disabledforeground=t["fg_muted"],
            bd=1, state="disabled"
        )
        self.repair_nested_btn.pack(side="left", padx=8)
        self.repair_selected_nested_btn = tk.Button(
            repair_actions, text="Repair selected", command=lambda: self.repair_nested_folders(selected_only=True),
            bg=t["btn_secondary"], fg=t["fg_light"], activebackground=t["btn_secondary_hover"],
            activeforeground=t["fg_light"], disabledforeground=t["fg_muted"],
            bd=1, state="disabled",
        )
        self.repair_selected_nested_btn.pack(side="left", padx=(0, 8))
        self.nested_status_lbl = tk.Label(
            repair_actions, text="No scan run yet.", font=("Segoe UI", 8),
            bg=t["bg_dark"], fg=t["fg_muted"]
        )
        self.nested_status_lbl.pack(side="left", padx=4)
        nested_wrapper = ttk.Frame(repair_group)
        nested_wrapper.pack(fill="x", padx=10, pady=(0, 5))
        nested_scroll = ttk.Scrollbar(nested_wrapper, orient="vertical")
        nested_scroll.pack(side="right", fill="y")
        self.nested_tree = ttk.Treeview(
            nested_wrapper, columns=("Source", "Destination", "Reason"),
            show="headings", height=2, yscrollcommand=nested_scroll.set,
            selectmode="extended"
        )
        self.nested_tree.pack(fill="x", expand=True)
        nested_scroll.config(command=self.nested_tree.yview)
        for column, width in (("Source", 300), ("Destination", 300), ("Reason", 220)):
            self.nested_tree.heading(
                column, text=f"{column} <>",
                command=lambda column=column: self._sort_nested_suggestions(column),
            )
            self.nested_tree.column(column, width=width, anchor="w")
        select_nested_page = gui_theme.bind_page_select_all(
            self.nested_tree, lambda: self.scan_nested_btn.cget("state") == "normal",
        )
        self.nested_select_all_button = tk.Button(
            repair_actions, text="Select all on page", command=select_nested_page,
            bg=t["btn_secondary"], fg=t["fg_light"],
            activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
            disabledforeground=t["fg_muted"], bd=1, state="disabled",
        )
        self.nested_select_all_button.pack(side="left", padx=(0, 6), before=self.nested_status_lbl)
        self._nested_sort_column = None
        self._nested_sort_reverse = False
        self._nested_page = 0
        self._nested_selected = set()
        self.nested_tree.bind("<<TreeviewSelect>>", self._nested_selection_changed, add="+")
        self.nested_pager = tk.Frame(repair_group, bg=t["bg_dark"])
        self.nested_previous = tk.Button(
            self.nested_pager, text="Previous page", command=lambda: self._change_nested_page(-1),
            bg=t["btn_secondary"], fg=t["fg_light"],
        )
        self.nested_previous.pack(side="left")
        self.nested_next = tk.Button(
            self.nested_pager, text="Next page", command=lambda: self._change_nested_page(1),
            bg=t["btn_secondary"], fg=t["fg_light"],
        )
        self.nested_next.pack(side="left", padx=(6, 0))
        self.repair_group = repair_group
        self.repair_group_open = False
        repair_group.pack_forget()

        # 4. UNIFIED DESKTOP ACTION CONTROL ROW
        f_actions_row = tk.Frame(safety_group, bg=t["bg_field"])
        f_actions_row.pack(fill="x", padx=12, pady=(4, 10))
        f_actions_row.columnconfigure(0, weight=1)

        cb_wrapper = tk.Frame(f_actions_row, bg=t["bg_field"])
        cb_wrapper.grid(row=0, column=0, sticky="w")

        self.cb_backup = tk.Checkbutton(
            cb_wrapper,
            text="Create a backup before cleanup (saved as a .zip file)",
            variable=self.backup_required_var,
            command=self.trigger_instant_volume_safeguard_check,
            bg=t["bg_field"], fg=t["fg_light"], selectcolor=t["bg_field"],
            activebackground=t["bg_field"], activeforeground=t["fg_light"],
            disabledforeground=t["fg_muted"], font=("Segoe UI", 9, "bold"),
        )
        self.cb_backup.pack(side="left", padx=5, anchor="w")
        self.lbl_backup_location = tk.Label(
            f_actions_row, textvariable=self.backup_location_var,
            font=("Segoe UI", 8), bg=t["bg_field"], fg=t["fg_muted"],
            anchor="w", justify="left", wraplength=620
        )
        self.lbl_backup_location.grid(row=1, column=0, columnspan=2, sticky="ew", padx=5, pady=(4, 0))
        self.lbl_backup_location.bind(
            "<Configure>",
            lambda event: self.lbl_backup_location.configure(wraplength=max(1, event.width)),
        )

        f_tools_row = tk.Frame(content, bg=t["bg_dark"])
        f_tools_row.pack(fill="x", padx=15, pady=(4, 8))
        self.btn_execute = tk.Button(
            f_tools_row, text="Organize now", font=("Segoe UI", 9, "bold"),
            bg=t["btn_primary"], fg=t["btn_primary_fg"],
            activebackground=t["btn_primary_hover"], activeforeground=t["btn_primary_fg"],
            disabledforeground=t["fg_muted"],
            bd=0, padx=14, pady=6, command=self.organize_when_ready
        )
        self.btn_preview = tk.Button(
            f_tools_row, text="Preview changes (optional)", font=("Segoe UI", 9),
            bg=t["btn_secondary"], fg=t["fg_light"],
            activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
            disabledforeground=t["fg_muted"], bd=0, padx=14, pady=6, command=self.preview_cleanup
        )
        self.btn_execute.pack(side="left")
        self.btn_preview.pack(side="left", padx=8)
        self.btn_undo = tk.Button(
            f_tools_row, text="Undo last cleanup", font=("Segoe UI", 9),
            bg=t["btn_secondary"], fg=t["fg_light"],
            activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
            bd=1, padx=12, pady=4, command=self.undo_last_cleanup
        )
        self.btn_undo.pack_forget()
        self.btn_recover = tk.Button(
            f_tools_row, text="Retry recovery", font=("Segoe UI", 9),
            bg=t["btn_secondary"], fg=t["fg_light"],
            activebackground=t["btn_secondary_hover"], activeforeground=t["fg_light"],
            bd=1, padx=8, pady=4, command=self.scan_transfer_recovery,
        )
        self.btn_recover.pack_forget()
        self.btn_export_plan = tk.Button(
            f_tools_row, text="Save plan…", state="disabled",
            command=self.export_reviewed_plan,
            bg=t["btn_secondary"], fg=t["fg_light"], padx=10, pady=5,
        )
        self.btn_repeated_repair = tk.Button(
            f_tools_row, text="Repeated-folder repair…",
            bg=t["btn_secondary"], fg=t["fg_light"], padx=10, pady=5,
            command=self.toggle_repair_options,
        )
        self.btn_repeated_repair.pack(side="right", padx=(0, 6))
        self.btn_export_plan.pack(side="right", padx=(0, 6))
        self.plan_summary_var = tk.StringVar(value="Ready to organize. Preview is optional.")
        self.plan_summary_label = tk.Label(
            content, textvariable=self.plan_summary_var, bg=t["bg_dark"], fg=t["fg_light"],
            anchor="w", justify="left", wraplength=900,
        )
        self.plan_summary_label.pack(fill="x", padx=15, pady=(0, 8))

# tab_organize.py - Piece 2: Automated Verification Loops & Safeguard Intercept Logic
        # 5. PROGRESS FEEDBACK BAR MATRIX
        f_progress_row = tk.Frame(content, bg=t["bg_dark"])
        self._progress_row = f_progress_row
        f_progress_row.pack(fill="x", padx=15, pady=2)

        self.progress_bar = ttk.Progressbar(
            f_progress_row, orient="horizontal", mode="determinate",
            style=gui_theme.green_progress_style(f_progress_row),
        )
        self.btn_cancel = tk.Button(
            f_progress_row, text="Cancel", font=("Segoe UI", 9),
            bg=t["btn_secondary"], fg=t["fg_light"],
            activebackground=t["btn_danger_hover"], activeforeground="white",
            bd=1, padx=12, pady=4, state="disabled", command=self.cancel_running_job,
        )
        self.progress_text_var = tk.StringVar(value="")
        tk.Label(
            f_progress_row, textvariable=self.progress_text_var, font=("Segoe UI", 9),
            bg=t["bg_dark"], fg=t["fg_muted"], anchor="w"
        ).pack(fill="x")

        # 6. ACTIVE PIPELINE PROCESSING CONSOLE OUTPUT
        console_frame = ttk.LabelFrame(content, text=" Activity ")
        console_frame.pack(fill="both", expand=True, padx=15, pady=(6, 10))

        f_txt_wrapper = tk.Frame(console_frame, bg=t["bg_field"], bd=0, highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["border"], relief="flat")
        f_txt_wrapper.pack(fill="both", expand=True, padx=10, pady=10)

        scrollbar = ttk.Scrollbar(f_txt_wrapper, orient="vertical")
        scrollbar.pack(side="right", fill="y")

        self.console_log = tk.Text(
            f_txt_wrapper, wrap="word", state="disabled", font=("Consolas", 9),
            background=t["bg_field"], foreground=t["fg_light"], insertbackground=t["fg_light"],
            yscrollcommand=scrollbar.set, bd=0, highlightthickness=0, height=8
        )
        self.console_log.pack(side="left", fill="both", expand=True, padx=5, pady=5)
        scrollbar.config(command=self.console_log.yview)

        self.lbl_alert.bind("<Configure>", lambda event: self.lbl_alert.configure(wraplength=max(1, event.width)))
        self._sync_workflow_controls()

    def show_organize_help(self):
        import tab_cover
        tab_cover.open_guide(self, "Organize an existing library")

    def _resize_workspace(self, _event=None):
        canvas = self._organize_canvas
        canvas.itemconfigure(
            self._organize_window, width=canvas.winfo_width(),
            height=max(canvas.winfo_height(), self._organize_content.winfo_reqheight()),
        )
        canvas.configure(scrollregion=canvas.bbox("all"))

    def _sync_workflow_controls(self):
        busy = self.has_pending_job()
        reviewed = self.reviewed_plan is not None
        t = gui_theme.THEME
        self.btn_preview.config(
            bg=t["btn_primary"] if reviewed or busy else t["btn_secondary"],
            fg=t["btn_primary_fg"] if reviewed or busy else t["fg_light"],
        )
        self.btn_execute.config(bg=t["btn_primary"] if not busy else t["btn_secondary"])
        self.btn_export_plan.config(
            state="normal" if reviewed and not busy else "disabled",
        )
        self.btn_repeated_repair.config(state="disabled" if busy else "normal")
        if self._bloat_report_queue is None:
            self.bloat_review_enabled.set(not busy and self._bloat_cleanup_queue is None)
        if busy:
            if not self.progress_bar.winfo_manager():
                self.btn_cancel.pack(side="right", padx=(8, 0))
                self.progress_bar.pack(side="left", fill="x", expand=True, pady=(2, 1))
        else:
            self.btn_cancel.pack_forget()
            self.progress_bar.pack_forget()
        if self.lbl_alert.cget("text"):
            if not self.f_alert_box.winfo_manager():
                self.f_alert_box.pack(fill="x", padx=12, pady=(8, 2), before=self.cb_backup.master.master)
        else:
            self.f_alert_box.pack_forget()

    def toggle_repair_options(self):
        if self.repair_group_open:
            self.repair_group.pack_forget()
            self.repair_group_open = False
            self.btn_repeated_repair.configure(text="Repeated-folder repair…")
            self.btn_execute.pack(side="left")
            self.btn_preview.pack(side="left", padx=8)
            self.btn_export_plan.pack(side="right", padx=(0, 6))
            self.plan_summary_label.pack(
                fill="x", padx=15, pady=(0, 8), before=self._progress_row,
            )
            self.btn_repeated_repair.focus_set()
        else:
            self.repair_group.pack(fill="x", padx=15, pady=(0, 8), after=self.safety_group)
            self.repair_group_open = True
            self.btn_repeated_repair.configure(text="Back to organizing")
            for button in (self.btn_execute, self.btn_preview, self.btn_export_plan):
                button.pack_forget()
            self.plan_summary_label.pack_forget()
            self.scan_nested_btn.focus_set()
        self.update_idletasks()
        self._resize_workspace()
        self._organize_canvas.yview_moveto(1 if self.repair_group_open else 0)

    def _settings_snapshot(self):
        library = self.library_dir_var.get().strip()
        return (
            os.path.normcase(os.path.abspath(library)) if library else "",
            bool(self.backup_required_var.get()),
        )

    def _invalidate_review(self, *_):
        had_review = self.reviewed_plan is not None
        self.reviewed_plan = None
        self._reviewed_settings = None
        if hasattr(self, "btn_execute"):
            self.btn_export_plan.config(state="disabled")
            self.plan_summary_var.set("Ready to organize. Preview is optional.")
            self.progress_text_var.set(
                "Preview is stale; Organize now will use current settings." if had_review else ""
            )
            self._sync_workflow_controls()

    def export_reviewed_plan(self):
        sorter = getattr(self, "preview_sorter", None)
        if self.reviewed_plan is None or sorter is None:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="Save organize plan",
            defaultextension=".json", filetypes=[("JSON plan", "*.json")],
        )
        if not path:
            return
        try:
            sorter.export_plan(path)
        except (OSError, ValueError, TypeError) as error:
            messagebox.showerror("Could not save plan", str(error), parent=self)
            return
        self.progress_text_var.set(f"Plan saved to {path}")

    def check_for_new_learned_rules_intercept(self):
        """🌟 FIXED INTERCEPT: Explicitly reads local configuration script matrices directly to intercept unverified background rules."""
        config_filepath = getattr(sorter_engine, 'CONFIG_FILE', 'library_config.json')
        if not os.path.exists(config_filepath):
            return

        try:
            with open(config_filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)

            has_new_rules = data.get("NEW_RULES_PENDING", False)

            if has_new_rules:
                # Enforce style modifications cleanly on main loop parameters
                self._rules_notice = (
                    "Optional sorting suggestions are available in Rules. You can organize without approving them."
                )
            else:
                self._rules_notice = "Cleanup moves files inside the active library. Keep a backup."
            self._refresh_safety_notice()
        except Exception as e:
            print(f"DEBUG: Rule Intercept Error -> {str(e)}")

    def _refresh_safety_notice(self):
        self.lbl_alert.configure(
            text="\n".join(message for message in (self._volume_warning, self._rules_notice) if message),
            fg=gui_theme.THEME["accent_gold"],
        )
        self._sync_workflow_controls()

    def wipe_console_log(self):
        self.console_log.config(state="normal")
        self.console_log.delete("1.0", tk.END)
        self.console_log.config(state="disabled")

    def _activate_bloat_workspace_scope(self, scope):
        current = getattr(self, "_bloat_review_scope", "clutter") or "clutter"
        if current == scope:
            return
        fields = (
            "_bloat_review_candidates", "_bloat_report_available", "_bloat_candidate_paths",
            "_bloat_candidate_identities", "_bloat_kick_snare_matches",
            "_bloat_archive_queue", "_bloat_favorite_queue", "_bloat_duplicate_keepers",
            "_bloat_duplicate_warning",
            "_bloat_collection_root",
        )
        defaults = (None, False, None, {}, None, {}, {}, {}, "", "")
        states = self.__dict__.setdefault("_bloat_workspace_states", {})
        states[current] = {
            name: getattr(self, name, default)
            for name, default in zip(fields, defaults)
        }
        selected = states.pop(scope, {})
        for name, default in zip(fields, defaults):
            setattr(self, name, selected.get(name, default))
        self._bloat_review_scope = scope
        self._bloat_refresh_generation += 1
        OrganizeTab._retire_bloat_singleton_groups(self)

    def resume_sample_review(self, scope):
        if self._bloat_report_queue is not None or self._folder_review_queue is not None:
            return
        state = self.__dict__ if self._bloat_review_scope == scope else self._bloat_workspace_states.get(scope, {})
        if not state.get("_bloat_review_candidates"):
            show_notice(self.winfo_toplevel(), "Resume review", "No earlier sounds remain in this review.")
            return
        self._activate_bloat_workspace_scope(scope)
        self.open_bloat_review()

    def open_folder_review(self):
        if (self._bloat_report_queue is not None or self._folder_review_queue is not None
                or self._bloat_cleanup_queue is not None):
            show_notice(self.winfo_toplevel(), "Review a folder", "Wait for the current review action to finish first.")
            return
        root = os.path.abspath(gui_theme.USER_LIBRARY_PATH)
        folder = filedialog.askdirectory(
            parent=self.winfo_toplevel(), title="Choose a User Library folder to review",
            initialdir=root, mustexist=True,
        )
        if not folder:
            return
        lease = gui_theme.claim_library_job(self, "Prepare folder review")
        if lease is None:
            return
        messages = queue.Queue()
        cancel = threading.Event()
        self._folder_review_queue = messages
        self._folder_review_cancel = cancel
        self.bloat_review_enabled.set(False)
        self.bloat_status_var.set("Loading indexed sounds from the selected folder; no audio scan...")

        def work():
            try:
                report = sorter_engine.collect_folder_review(
                    root, folder, cancel_event=cancel,
                    progress_callback=lambda text: messages.put(("progress", text)),
                )
            except Exception as error:
                messages.put(("result", None, error))
            else:
                messages.put(("result", report, None))

        def finish():
            try:
                while True:
                    message = messages.get_nowait()
                    if message[0] == "progress":
                        if not cancel.is_set():
                            self.bloat_status_var.set(message[1])
                    else:
                        _, report, error = message
                        break
            except queue.Empty:
                self.after(30, finish)
                return
            self._folder_review_queue = None
            self._folder_review_cancel = None
            self.bloat_review_enabled.set(True)
            if cancel.is_set() or isinstance(error, sorter_engine.BloatAnalysisCancelled):
                self.bloat_status_var.set("Folder review stopped. Previous results and marks were kept.")
                return
            if error is not None:
                self.bloat_status_var.set("Folder review failed. Previous results and marks were kept.")
                messagebox.showerror("Folder review failed", str(error), parent=self.winfo_toplevel())
                return
            if os.path.normcase(root) != os.path.normcase(os.path.abspath(gui_theme.USER_LIBRARY_PATH)):
                self.bloat_status_var.set("The active library changed. Folder results were not opened.")
                return
            self._folder_review_issues = tuple(report["issues"])
            if report["issues"]:
                show_notice(
                    self.winfo_toplevel(), "Some sounds could not be checked",
                    f"{len(report['issues']):,} sounds were not added. No files were changed. "
                    "Use Folder loading issues on Review samples to see the full list.\n\n"
                    + "\n".join(f"{item['path']}: {item['reason']}" for item in report["issues"][:5]),
                )
            if not report["items"]:
                self.bloat_status_var.set("No reviewable indexed audio in this folder. Previous results were kept.")
                show_notice(
                    self.winfo_toplevel(), "Review a folder",
                    "No reviewable indexed audio was found. Serum resources are omitted. "
                    "If you added files outside the app, scan the Library first.",
                )
                return
            self._activate_bloat_workspace_scope("collection")
            current = {item["path"]: item for item in self._bloat_review_candidates or ()}
            paths = {item["path"] for item in report["items"]}
            pending = set(self._bloat_archive_queue) | set(self._bloat_favorite_queue)
            retained = [item for path, item in current.items()
                        if path not in paths and (path in pending or item.get("verification_pending"))]
            self._bloat_review_candidates = tuple(report["items"] + retained)
            self._bloat_collection_root = folder
            self._bloat_candidate_paths = tuple(self._bloat_archive_queue)
            self._bloat_candidate_identities.update({
                item["path"]: (item["size"], item["modified_ns"]) for item in report["items"]
            })
            self.bloat_status_var.set(
                f"Folder ready: {len(report['items']):,} sounds; {report['protected']:,} protected resources omitted. "
                f"{len(report['issues']):,} could not be added. "
                f"{len(retained):,} earlier marked or unverified sounds kept. No audio scan or automatic marks."
            )
            self.open_bloat_review()

        try:
            thread = gui_theme.start_background_job(self, work, lease=lease, cancel=cancel.set)
        except RuntimeError as error:
            messages.put(("result", None, error))
        else:
            if thread is None:
                messages.put(("result", None, RuntimeError("The folder review could not start.")))
        self.after(30, finish)

    def show_folder_review_issues(self):
        if self._folder_review_issues:
            themed_dialog(
                self.winfo_toplevel(), "Folder loading issues",
                "These sounds could not be verified during the last completed folder load. "
                "They were not added to that review and no files were changed.\n\n"
                + "\n\n".join(f"{item['path']}\n{item['reason']}" for item in self._folder_review_issues),
                [("Close", None)], default=None,
            )

    def open_clutter_review(self):
        if self._bloat_report_queue is not None:
            self.open_bloat_hub()
            return
        if getattr(self, "_bloat_review_scope", "clutter") != "clutter":
            if "clutter" in self._bloat_workspace_states:
                self._activate_bloat_workspace_scope("clutter")
                self.open_bloat_review()
            else:
                self.open_bloat_report_when_ready()
            return
        if (
            self._bloat_report_queue is not None
            or self._bloat_report_available
            or self._bloat_review_candidates
            or self._bloat_archive_queue
            or self._bloat_favorite_queue
        ):
            self.open_bloat_hub()
            return
        self.open_bloat_report_when_ready()

    def open_review_priorities(self, *, parent=None):
        existing = getattr(self, "_review_priorities_window", None)
        if existing is not None and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            return
        parent = parent or self.winfo_toplevel()
        try:
            priorities = sorter_engine.load_clutter_review_priorities()
        except (OSError, ValueError) as error:
            show_notice(parent, "Review priorities", f"Could not load review priorities: {error}")
            return
        folders = clutter_priorities.folder_choices(
            priorities, sorter_engine.DRUM_KEYWORDS.values(), sorter_engine.LOOP_ROLE_CATEGORIES,
            (item["path"] for item in self._bloat_review_candidates or ()),
            gui_theme.USER_LIBRARY_PATH, tuple(sorter_engine.LOOP_LAYOUT),
        )
        previous_grab = parent.grab_current()
        window = tk.Toplevel(parent)
        self._review_priorities_window = window
        window.title("Review priorities")
        window.configure(bg=gui_theme.THEME["bg_dark"])
        gui_theme.configure_window_owner(window, parent)
        window.geometry("640x500")
        window.minsize(520, 400)
        gui_theme.center_window(window, parent)

        def close():
            window.destroy()
            if previous_grab is not None and previous_grab.winfo_exists():
                previous_grab.grab_set()
            if parent.winfo_exists():
                parent.focus_set()

        def save(settings, expected):
            lease = gui_theme.claim_library_job(window, "Save review priorities")
            if lease is None:
                editor.status.set("Wait for the current library action to finish, then save.")
                return
            try:
                sorter_engine.save_clutter_review_priorities(settings, expected=expected)
            except (OSError, ValueError) as error:
                editor.status.set(f"Could not save priorities: {error}")
                return
            finally:
                lease.release()
            self.bloat_status_var.set(
                "Review priorities saved. The next clutter or duplicate review will use them."
            )
            close()

        editor = clutter_priorities.PriorityEditor(
            window, priorities, folders, on_save=save, on_cancel=close,
        )
        editor.pack(fill="both", expand=True, padx=16, pady=12)
        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Escape>", lambda _event: close())
        window.grab_set()
        editor.kind_box.focus_set()

    def open_bloat_report_when_ready(self, *, on_started=None):
        self.open_bloat_report()
        if on_started is not None and self._bloat_report_queue is not None:
            on_started()

    def open_bloat_hub(self, *, parent=None):
        existing = getattr(self, "_bloat_hub", None)
        if existing is not None and existing.winfo_exists():
            existing.destroy()
        theme = gui_theme.THEME
        window = tk.Toplevel(self)
        self._bloat_hub = window
        window.title("Check clutter")
        parent = parent or self
        gui_theme.configure_window_owner(window, parent)
        window.geometry("620x360")
        window.minsize(520, 300)
        gui_theme.center_window(window, parent)
        window.configure(bg=theme["bg_dark"])
        clutter_tab = tk.Frame(window, bg=theme["bg_dark"])
        clutter_tab.pack(fill="both", expand=True, padx=12, pady=8)
        tk.Label(
            clutter_tab, text="Technical checks and listening hints", font=("Segoe UI", 12, "bold"),
            bg=theme["bg_dark"], fg=theme["fg_light"], anchor="w",
        ).pack(fill="x", padx=12, pady=(8, 4))
        intro = tk.Label(
            clutter_tab,
            text="Check audio, recording lengths, names and folders for listening hints, not musical value. "
                 "New or changed audio must be read in full; unchanged checks are reused. "
                 "Few results can mean your library is already clean. To thin valid sounds without a scan, "
                 "return to Review samples and choose Review a folder. Nothing moves without your approval.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], justify="left",
            anchor="w", wraplength=560,
        )
        intro.pack(fill="x", padx=12, pady=(0, 6))
        intro.bind("<Configure>", lambda event: intro.configure(wraplength=max(1, event.width)))
        actions = tk.Frame(clutter_tab, bg=theme["bg_dark"])
        actions.pack(fill="x", padx=12)
        tk.Button(
            actions, text="Review priorities…",
            command=lambda: self.open_review_priorities(parent=window),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=14, pady=4,
        ).pack(anchor="w", pady=(0, 8))
        start_button = tk.Button(
            actions, text="Check clutter",
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
            activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
            bd=0, padx=14, pady=4,
        )
        start_button.pack(anchor="w", pady=(0, 8))
        def start_report():
            self.open_bloat_report_when_ready(
                on_started=lambda: window.destroy() if window.winfo_exists() else None,
            )

        start_button.configure(command=start_report, disabledforeground=theme["fg_muted"])
        kick_button = tk.Button(
            actions, command=self.open_bloat_kick_snare_review,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0,
        )
        resume_button = tk.Button(
            actions, command=lambda: self.open_bloat_review(parent=window),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0,
        )

        def refresh_report_actions():
            state = "normal" if self.bloat_review_enabled.get() and self._bloat_report_queue is None else "disabled"
            start_button.configure(state=state)
            pair_count = len(self._bloat_kick_snare_matches or ()) if getattr(
                self, "_bloat_review_scope", "clutter"
            ) == "duplicates" else 0
            kick_button.configure(
                state=state,
                text=f"Review similar kicks & snares ({pair_count:,} {'pair' if pair_count == 1 else 'pairs'})…",
            )
            resume_button.configure(
                state=state,
                text=("Resume duplicate review…" if getattr(self, "_bloat_review_scope", "clutter") == "duplicates"
                      else "Resume clutter report review…" if self._bloat_report_available
                      else "Review marked sounds…"),
            )
            if self._bloat_review_candidates:
                if not resume_button.winfo_manager():
                    resume_button.pack(anchor="w", pady=(0, 6))
            else:
                resume_button.pack_forget()
            if pair_count:
                if not kick_button.winfo_manager():
                    if resume_button.winfo_manager():
                        kick_button.pack(anchor="w", pady=(0, 6), before=resume_button)
                    else:
                        kick_button.pack(anchor="w", pady=(0, 6))
            else:
                kick_button.pack_forget()

        window._refresh_report_actions = refresh_report_actions
        refresh_report_actions()
        state_trace = self.bloat_review_enabled.trace_add(
            "write", lambda *_args: refresh_report_actions() if window.winfo_exists() else None,
        )
        window.bind(
            "<Destroy>",
            lambda event: self.bloat_review_enabled.trace_remove("write", state_trace)
            if event.widget is window else None,
            add="+",
        )
        footer = tk.Frame(clutter_tab, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=12, pady=8, before=actions)
        legacy_results = queue.Queue()
        legacy_widgets = []

        def check_legacy_decisions():
            try:
                result = sorter_engine.list_saved_bloat_review_decisions(limit=1)
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                legacy_results.put(error)
            else:
                legacy_results.put(bool(result["decisions"]))

        def show_legacy_decisions():
            if not window.winfo_exists():
                return
            try:
                result = legacy_results.get_nowait()
            except queue.Empty:
                window.after(50, show_legacy_decisions)
                return
            for widget in legacy_widgets:
                widget.destroy()
            legacy_widgets.clear()
            if isinstance(result, Exception):
                label = tk.Label(
                    footer, text=f"Couldn't check earlier decisions: {result}",
                    bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w",
                    wraplength=250, justify="left",
                )
                label.pack(side="top", fill="x")
                legacy_widgets.append(label)
            if result:
                button = tk.Button(
                    footer, text="Review earlier decisions…",
                    command=lambda: self.open_saved_bloat_decisions(on_close=refresh_legacy_decisions),
                    bg=theme["btn_secondary"], fg=theme["fg_light"],
                    activebackground=theme["btn_secondary_hover"],
                    activeforeground=theme["fg_light"],
                )
                button.pack(side="left", padx=(0, 6))
                legacy_widgets.append(button)

        def refresh_legacy_decisions():
            if not window.winfo_exists():
                return
            try:
                if gui_theme.start_background_job(window, check_legacy_decisions) is not None:
                    window.after(50, show_legacy_decisions)
            except RuntimeError as error:
                legacy_results.put(error)
                show_legacy_decisions()

        refresh_legacy_decisions()
        tk.Button(
            footer, text="Close", command=window.destroy,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            bd=0,
        ).pack(side="right")

    def _resume_favorites_review(self, root):
        existing = getattr(self, "_favorite_suggestions", None)
        if existing is None or not existing.window.winfo_exists():
            return False
        if os.path.normcase(existing.root) != os.path.normcase(os.path.abspath(root)):
            messagebox.showwarning(
                "Find sounds to keep",
                "The open Favorites review belongs to a different library. "
                "Return to that library to finish it before starting another review.",
                parent=self.winfo_toplevel(),
            )
        else:
            existing.refresh_workspace_navigation()
            existing.window.deiconify()
            existing.window.lift()
            if not existing.busy and (existing.checked or existing.clutter_checked):
                existing.status.set(
                    "Resuming your marked sounds. Review your choices, or use "
                    "Search again to discard the marks and start a fresh search."
                )
        return True

    def open_favorites_when_ready(self, *, on_opened=None):
        root = self.library_dir_var.get().strip()
        if not root or not os.path.isdir(root):
            messagebox.showerror("Find sounds to keep", "Choose an existing library first.",
                                 parent=self.winfo_toplevel())
            return
        if self._resume_favorites_review(root):
            existing = getattr(self, "_favorite_suggestions", None)
            if (on_opened is not None and existing is not None
                    and os.path.normcase(existing.root) == os.path.normcase(os.path.abspath(root))):
                on_opened()
            return

        def open_suggestions():
            self.open_favorite_suggestions(method="sound")
            existing = getattr(self, "_favorite_suggestions", None)
            if on_opened is not None and existing is not None and existing.window.winfo_exists():
                on_opened()

        sound_match_dialog.after_fingerprinting(
            self, "Find sounds to keep",
            sound_match_dialog.waiting_reason(
                "Find sounds to keep", "suggest sounds like your Favorites",
            ),
            open_suggestions,
        )

    def open_review_workspace_scope(self, scope, favorite_review):
        if favorite_review.busy or favorite_review._clutter_review_open:
            return
        if self._bloat_report_queue is not None or self._bloat_cleanup_queue is not None:
            favorite_review.status.set("Wait for the current review action to finish first.")
            return
        if os.path.normcase(os.path.abspath(favorite_review.root)) != os.path.normcase(
            os.path.abspath(gui_theme.USER_LIBRARY_PATH)
        ):
            messagebox.showerror(
                "Review sounds", "The active library changed. Return to the original library first.",
                parent=favorite_review.window,
            )
            return
        current = getattr(self, "_bloat_review_scope", "clutter")
        state = self._bloat_workspace_states.get(scope) if current != scope else None
        candidates = state.get("_bloat_review_candidates") if state is not None else (
            self._bloat_review_candidates if current == scope else None
        )
        if candidates:
            if current != scope:
                self._activate_bloat_workspace_scope(scope)
            if self.open_bloat_review():
                favorite_review._stop_preview()
                favorite_review.window.withdraw()
            return
        if scope == "collection":
            favorite_review.status.set("No folder review is available. Start one from Review samples.")
            return

        def started():
            if not favorite_review.window.winfo_exists():
                return
            self._bloat_return_to_favorites = favorite_review
            favorite_review._stop_preview()
            favorite_review.window.withdraw()

        if scope == "clutter":
            self.open_bloat_report_when_ready(on_started=started)
        else:
            self.open_duplicate_review(on_started=started)

    def open_favorite_suggestions(self, *, method="both", choose_initial_words=False):
        root = self.library_dir_var.get().strip()
        if not root or not os.path.isdir(root):
            messagebox.showerror(
                "Find sounds to keep", "Choose an existing library first.",
                parent=self.winfo_toplevel(),
            )
            return
        if self._resume_favorites_review(root):
            return
        self._favorite_suggestions = FavoriteSuggestionsDialog(
            self, self.library_dir_var, method=method, choose_initial_words=choose_initial_words,
        )

    def _stage_bloat_review_choices(self, paths, choice):
        keys = {os.path.normcase(os.path.abspath(path)) for path in paths}
        state = (self.__dict__.get("_bloat_workspace_states", {}).get("clutter")
                 if getattr(self, "_bloat_review_scope", "clutter") != "clutter"
                 else self.__dict__)
        if state is None:
            return
        if choice == "favorite" and state.get("_bloat_candidate_paths") is not None:
            state["_bloat_candidate_paths"] = tuple(
                path for path in state["_bloat_candidate_paths"]
                if os.path.normcase(os.path.abspath(path)) not in keys
            )
        archive_queue = state.setdefault("_bloat_archive_queue", {})
        favorite_queue = state.setdefault("_bloat_favorite_queue", {})
        for choices in (archive_queue, favorite_queue):
            for path in tuple(choices):
                if os.path.normcase(os.path.abspath(path)) in keys:
                    choices.pop(path, None)
        if choice is not None:
            target = favorite_queue if choice == "favorite" else archive_queue
            for item in state.get("_bloat_review_candidates") or ():
                if os.path.normcase(os.path.abspath(item["path"])) in keys:
                    target[item["path"]] = item

    def review_favorite_suggestions_as_clutter(
        self, paths, root, *, parent, on_archived=None, on_favorited=None, on_close=None,
        archive_paths=(), start_archive=False, favorite_paths=(),
    ):
        if self._bloat_report_queue is not None or self._bloat_cleanup_queue is not None:
            messagebox.showwarning(
                "Clutter review", "Wait for the current clutter action to finish first.",
                parent=parent,
            )
            return
        root = os.path.normcase(os.path.abspath(root))
        if root != os.path.normcase(os.path.abspath(gui_theme.USER_LIBRARY_PATH)):
            messagebox.showerror(
                "Clutter review", "The active library changed. Close and reopen this window.",
                parent=parent,
            )
            return
        current_scope = getattr(self, "_bloat_review_scope", "clutter")
        clutter_state = self.__dict__.get("_bloat_workspace_states", {}).get("clutter", {})
        current_candidates = (
            self._bloat_review_candidates if current_scope == "clutter"
            else clutter_state.get("_bloat_review_candidates")
        )
        existing = {
            os.path.normcase(os.path.abspath(item["path"])): item
            for item in (current_candidates or ())
        }
        added = []
        try:
            decisions = sorter_engine._load_bloat_review_decisions()
            for path in dict.fromkeys((*paths, *favorite_paths)):
                item = self._bloat_review_item(
                    path, root, "Selected in Find sounds to keep", decisions,
                )
                if os.path.normcase(item["path"]) not in existing:
                    added.append(item)
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror("Clutter review", str(error), parent=parent)
            return
        if current_scope != "clutter":
            self._activate_bloat_workspace_scope("clutter")
        self._bloat_review_candidates = tuple(self._bloat_review_candidates or ()) + tuple(added)
        hub = getattr(self, "_bloat_hub", None)
        if hub is not None and hub.winfo_exists():
            hub._refresh_report_actions()
        staged_keys = {os.path.normcase(os.path.abspath(path)) for path in archive_paths}
        favorite_queue = self.__dict__.setdefault("_bloat_favorite_queue", {})
        for item in self._bloat_review_candidates:
            if os.path.normcase(os.path.abspath(item["path"])) in staged_keys:
                self._bloat_archive_queue[item["path"]] = item
                favorite_queue.pop(item["path"], None)
        self._stage_bloat_review_choices(favorite_paths, "favorite")
        self.open_bloat_review(
            focus_paths=paths, on_archived=on_archived, on_favorited=on_favorited, on_close=on_close,
            start_archive_paths=tuple(archive_paths) if start_archive else (),
            parent=parent, start_favorite_paths=tuple(favorite_paths),
        )
        return True

    @staticmethod
    def _bloat_review_item(path, root, reason, decisions):
        """A clutter-review row for an indexed sound inside the library; review-only."""
        path = os.path.normpath(os.path.abspath(path))
        if (
            os.path.normcase(os.path.commonpath((root, path))) != root
            or os.path.normcase(os.path.commonpath((
                os.path.realpath(root), os.path.realpath(path)
            ))) != os.path.normcase(os.path.realpath(root))
            or os.path.islink(path) or not os.path.isfile(path)
            or sorter_engine.get_indexed_asset(path) is None
        ):
            raise ValueError(f"Sound is missing, linked, outside the library, or no longer indexed: {path}")
        info = os.stat(path, follow_symlinks=False)
        return {
            "path": path, "reason": reason,
            "size": info.st_size, "modified_ns": info.st_mtime_ns,
            "decision": decisions.get((path, info.st_size, info.st_mtime_ns)),
        }

    def _unmarked_sound_alike_paths(self, keep=()):
        """Paths of sound-alike rows not marked Favorite or clutter; `keep` stays listed."""
        marked = (set(self.__dict__.get("_bloat_archive_queue", {}))
                  | set(self.__dict__.get("_bloat_favorite_queue", {})) | set(keep))
        return {item["path"] for item in (self._bloat_review_candidates or ())
                if item.get("sound_alike") and item["path"] not in marked}

    def _drop_unmarked_sound_alike_items(self, keep=()):
        drop = self._unmarked_sound_alike_paths(keep)
        if drop:
            self._bloat_review_candidates = tuple(
                item for item in self._bloat_review_candidates if item["path"] not in drop
            )
        return len(drop)

    def _add_sound_alike_review_items(self, example, matches):
        """Add sound-alike matches to clutter review as unmarked rows; returns the added rows."""
        root = os.path.normcase(os.path.abspath(gui_theme.USER_LIBRARY_PATH))
        existing = {
            os.path.normcase(os.path.abspath(item["path"]))
            for item in (self._bloat_review_candidates or ())
        }
        decisions = sorter_engine._load_bloat_review_decisions()
        added = []
        for match in matches:
            if os.path.normcase(os.path.abspath(match["path"])) in existing:
                continue
            try:
                item = self._bloat_review_item(
                    match["path"], root,
                    sound_match_dialog.alike_reason(example, match["similarity"]), decisions,
                )
            except (OSError, ValueError):
                continue
            item["sound_alike"] = True
            existing.add(os.path.normcase(item["path"]))
            added.append(item)
        self._bloat_review_candidates = tuple(self._bloat_review_candidates or ()) + tuple(added)
        return added

    def open_bloat_kick_snare_review(self):
        matches = tuple(self._bloat_kick_snare_matches or ())
        if not matches:
            show_notice(
                self.winfo_toplevel(), "Kick and snare review",
                "No similar kick or snare pairs were found in the last duplicate check.",
            )
            return

        candidates = {
            item["path"]: item for item in (self._bloat_review_candidates or ())
        }
        # Pairs whose sounds were already favorited or archived drop out; the rest stay reviewable.
        matches = tuple(
            match for match in matches
            if all(file["path"] in candidates for file in match["files"])
        )
        self._bloat_kick_snare_matches = matches
        if not matches:
            show_notice(
                self.winfo_toplevel(), "Kick and snare review",
                "No pairs from the last duplicate check are still available. "
                "Run Check duplicates again to compare current sounds.",
            )
            return

        theme = gui_theme.THEME
        window = tk.Toplevel(self)
        window.title("Review similar kicks and snares")
        gui_theme.configure_window_owner(window, self)
        window.configure(bg=theme["bg_dark"])
        width = max(680, min(1080, window.winfo_screenwidth() - 60))
        height = max(420, min(620, window.winfo_screenheight() - 100))
        window.geometry(f"{width}x{height}")
        window.minsize(min(680, width), min(420, height))
        gui_theme.center_window(window, self)
        tk.Label(
            window,
            text=(
                "These are possible duplicate or very similar sounds, not quality "
                "judgments. Select a pair, audition both, then choose which sound to "
                "keep. The other is only checked for the normal archive review; "
                "nothing moves until you confirm its preview. Live Favorites stay protected."
            ),
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
            wraplength=1020,
        ).pack(fill="x", padx=14, pady=(14, 8))

        frame = ttk.Frame(window)
        frame.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        columns = ("role", "match", "first", "second")
        tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
        for column, title, size in (
            ("role", "Sound type", 90),
            ("match", "Finding", 185),
            ("first", "Sound A", 240),
            ("second", "Sound B", 240),
        ):
            tree.heading(column, text=title)
            tree.column(
                column, width=size, minwidth=80 if column == "role" else 140,
                stretch=column in {"first", "second"},
            )
        vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        matches_by_id = {}
        pair_paths = set()
        for index, match in enumerate(matches):
            first, second = match["files"]
            item_id = str(index)
            matches_by_id[item_id] = match
            pair_paths.update((first["path"], second["path"]))
            tree.insert(
                "", "end", iid=item_id,
                values=(
                    match["role"].capitalize(),
                    f"{match['similarity']:.1%} — {match['match_type']}",
                    os.path.basename(first["path"]),
                    os.path.basename(second["path"]),
                ),
            )

        window.review_filters = TreeReviewFilters(
            window, tree, lambda row: tuple(file["path"] for file in matches_by_id[row]["files"]),
            scope_note="Pairs stay together. Pending quarantine choices are kept.",
        )
        window.review_filters.pack(fill="x", padx=14, before=frame)
        apply_pair_sort = gui_theme.make_table_sortable(tree, keys={
            "match": lambda value: (
                0, float(value.split("%", 1)[0])
            ) if "%" in value else (1, value.casefold()),
        }, row_filter=window.review_filters)
        window.review_filters.apply()
        if tree.get_children():
            tree.selection_set(tree.get_children()[0])
        detail_var = tk.StringVar()
        status_var = tk.StringVar(value="No quarantine choices made. No files are selected.")
        tk.Label(
            window, textvariable=detail_var, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w", justify="left", wraplength=1020,
        ).pack(fill="x", padx=14, pady=(0, 4))

        audio_preview = AudioPreview(window, on_status=status_var.set)
        archive_queue = self.__dict__.setdefault("_bloat_archive_queue", {})
        pair_decisions = {}
        preview_is_stoppable = False

        def selected_match():
            selection = tree.selection()
            return matches_by_id.get(selection[0]) if selection else None

        def update_details(_event=None):
            match = selected_match()
            if match is None:
                detail_var.set("Select a pair to compare.")
                return
            first, second = match["files"]
            durations = [
                f"{item['duration_seconds']:.2f}s"
                if item["duration_seconds"] is not None else "duration unchecked"
                for item in (first, second)
            ]
            detail_var.set(
                f"A: {first['path']} ({durations[0]})\n"
                f"B: {second['path']} ({durations[1]})"
            )

        tree.bind("<<TreeviewSelect>>", update_details)
        update_details()

        def play_file(file_index):
            nonlocal preview_is_stoppable
            match = selected_match()
            if match is None:
                status_var.set("Select a pair first.")
                return
            path = match["files"][file_index]["path"]
            try:
                uses_default_player = audio_preview.play(path)
            except (OSError, ValueError) as error:
                messagebox.showerror("Play sound", str(error), parent=window)
                return
            preview_is_stoppable = not uses_default_player
            stop_button.configure(state="normal" if preview_is_stoppable else "disabled")
            status_var.set(
                f"Playing {os.path.basename(path)}."
                if preview_is_stoppable else
                f"Opened {os.path.basename(path)} in the default player."
            )

        def stop_preview():
            nonlocal preview_is_stoppable
            audio_preview.stop()
            preview_is_stoppable = False
            stop_button.configure(state="disabled")
            status_var.set("Preview stopped.")

        def choose_keeper(file_index):
            match = selected_match()
            if match is None:
                status_var.set("Select a pair first.")
                return
            first, second = match["files"]
            keeper = match["files"][file_index]["path"]
            pair_id = tree.selection()[0]
            pair_decisions[pair_id] = keeper
            kept_paths = set(pair_decisions.values())
            self._bloat_candidate_paths = tuple(
                path for path in (self._bloat_candidate_paths or ()) if path not in kept_paths
            )
            discarded_paths = {
                item["path"]
                for decision_id, keep_path in pair_decisions.items()
                for item in matches_by_id[decision_id]["files"]
                if item["path"] != keep_path
            } - kept_paths
            for path in pair_paths:
                archive_queue.pop(path, None)
            favorited = set()
            for path in discarded_paths:
                candidate = candidates[path]
                if "favorite" in candidate.get("tags", []):
                    favorited.add(path)
                else:
                    archive_queue[path] = candidate
                    self.__dict__.setdefault("_bloat_favorite_queue", {}).pop(path, None)
            loser = second["path"] if keeper == first["path"] else first["path"]
            if loser in favorited:
                status_var.set(
                    f"Choice saved. {os.path.basename(loser)} is a Favorite and stays protected."
                )
            else:
                status_var.set(
                    f"Choice saved: keep {os.path.basename(keeper)}; "
                    f"{len(archive_queue):,} sound(s) marked for quarantine."
                )
            continue_button.configure(
                state="normal" if pair_decisions else "disabled",
            )

        controls = tk.Frame(window, bg=theme["bg_dark"])
        controls.pack(fill="x", padx=14, pady=(0, 8))
        play_first = tk.Button(
            controls, text="Play A", command=lambda: play_file(0),
            bg=theme["btn_playback"], fg=theme["fg_light"], bd=0, padx=10,
        )
        play_first.pack(side="left")
        play_second = tk.Button(
            controls, text="Play B", command=lambda: play_file(1),
            bg=theme["btn_playback"], fg=theme["fg_light"], bd=0, padx=10,
        )
        play_second.pack(side="left", padx=(6, 0))
        stop_button = tk.Button(
            controls, text=f"{gui_theme.STOP_SYMBOL} Stop",
            command=stop_preview, state="disabled",
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0, padx=10,
        )
        stop_button.pack(side="left", padx=(6, 0))

        def update_preview_status(message):
            nonlocal preview_is_stoppable
            try:
                preview_is_stoppable = audio_preview.has_active_process
            except OSError as error:
                preview_is_stoppable = False
                message = str(error)
            stop_button.configure(state="normal" if preview_is_stoppable else "disabled")
            status_var.set(message)

        audio_preview.set_status_handler(update_preview_status)
        tk.Button(
            controls, text="Keep A; check B", command=lambda: choose_keeper(0),
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0, padx=10,
        ).pack(side="left", padx=(14, 0))
        tk.Button(
            controls, text="Keep B; check A", command=lambda: choose_keeper(1),
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0, padx=10,
        ).pack(side="left", padx=(6, 0))
        status_label = tk.Label(
            window, textvariable=status_var, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w",
        )
        status_label.pack(fill="x", padx=14, pady=(0, 6))
        footer = tk.Frame(window, bg=theme["bg_dark"])
        footer.pack(fill="x", padx=14, pady=(0, 12))

        def continue_to_archive_review():
            if not pair_decisions:
                status_var.set("Choose which sound to keep in at least one pair first.")
                return
            audio_preview.stop()
            window.destroy()
            self.open_bloat_review()

        continue_button = tk.Button(
            footer, text="Review sounds before archiving…",
            command=continue_to_archive_review, state="disabled",
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"], bd=0, padx=10,
        )
        continue_button.pack(side="left")
        tk.Button(
            footer, text="Close", command=window.destroy,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0, padx=10,
        ).pack(side="right")
        root = self.winfo_toplevel()
        def refresh_pairs(_event):
            candidates.clear()
            candidates.update({
                item["path"]: item for item in self._bloat_review_candidates or ()
            })
            selected = set(tree.selection()) | window.review_filters.hidden_selection
            window.review_filters.reset()
            tree.delete(*tree.get_children())
            for row, match in tuple(matches_by_id.items()):
                if not all(item["path"] in candidates for item in match["files"]):
                    matches_by_id.pop(row)
                    pair_decisions.pop(row, None)
                    continue
                first, second = match["files"]
                tree.insert("", "end", iid=row, values=(
                    match["role"].capitalize(),
                    f"{match['similarity']:.1%} — {match['match_type']}",
                    os.path.basename(first["path"]), os.path.basename(second["path"]),
                ))
            pair_paths.clear()
            pair_paths.update(
                item["path"] for match in matches_by_id.values() for item in match["files"]
            )
            tree.selection_set(tuple(row for row in selected if row in matches_by_id))
            apply_pair_sort()
            window.review_filters.apply()
            continue_button.configure(state="normal" if pair_decisions else "disabled")
            update_details()
            status_var.set(f"{len(matches_by_id):,} pairs remain. Pending quarantine choices were kept.")

        binding = root.bind("<<ClutterReviewChanged>>", refresh_pairs, add="+")
        window.bind("<Destroy>", lambda event: (
            root.unbind("<<ClutterReviewChanged>>", binding) if event.widget is window else None
        ), add="+")
        window.bind("<Destroy>", lambda event: (
            audio_preview.stop() if event.widget is window else None
        ), add="+")
        window.protocol("WM_DELETE_WINDOW", window.destroy)

    def open_duplicate_review(self, *, on_started=None):
        if self._bloat_report_queue is not None or getattr(self, "_folder_review_queue", None) is not None:
            return

        def start():
            state = (self.__dict__ if self._bloat_review_scope == "duplicates"
                     else self._bloat_workspace_states.get("duplicates", {}))
            if ((state.get("_bloat_archive_queue") or state.get("_bloat_favorite_queue")) and not ask_confirm(
                self.winfo_toplevel(), "Start a new review?",
                "Starting a new report may replace choices marked in the previous duplicate review. "
                "No files or Favorites are changed. Continue?",
                yes_text="Start new review",
            )):
                return
            self.open_bloat_report(duplicates_only=True)
            if on_started is not None and self._bloat_report_queue is not None:
                on_started()

        sound_match_dialog.after_fingerprinting(
            self, "Check duplicates",
            sound_match_dialog.waiting_reason(
                "Check duplicates", "compare sampled audio and saved sound fingerprints",
            ),
            start,
        )

    def open_bloat_report(self, *, duplicates_only=False):
        if self._bloat_report_queue is not None or getattr(self, "_folder_review_queue", None) is not None:
            return
        hub = getattr(self, "_bloat_hub", None)
        parent = hub if hub is not None and hub.winfo_exists() else self.winfo_toplevel()
        report_detail = themed_dialog(
            parent, "Choose a duplicate check",
            "Near duplicates (recommended) compares sampled audio and saved sound fingerprints "
            "so you can listen to similar sounds and useful variations. "
            "Unchanged sounds reuse saved audio checks; the first check still needs to read audio. "
            "The near + exact check also reads complete files to confirm exact copies and can take longer. "
            "Neither check changes your sounds or Live tags. Both can be stopped. "
            "Near matches are never selected automatically.",
            [
                ("Cancel", None),
                ("Near duplicates (recommended)", "near"),
                ("Near + exact copies (slower)", "full"),
            ],
            default=None, keep_buttons_visible=True,
        ) if duplicates_only else "quick"
        if report_detail is None:
            return
        scan_duplicates = duplicates_only and report_detail == "full"
        scan_audio = duplicates_only
        review_scope = "duplicates" if duplicates_only else "clutter"
        lease = gui_theme.claim_library_job(self, "Duplicate check" if duplicates_only else "Clutter report")
        if lease is None:
            return
        self._bloat_report_queue = queue.Queue()
        self._bloat_report_scope = review_scope
        report_queue = self._bloat_report_queue
        cancel_event = threading.Event()
        self._bloat_report_cancel_event = cancel_event
        self.bloat_review_enabled.set(False)
        self.bloat_status_var.set(
            "Comparing exact copies and saved near-duplicate audio…"
            if duplicates_only and scan_duplicates else
            "Comparing near duplicates from sampled audio and saved fingerprints; exact-copy scan skipped…"
            if duplicates_only else
            "Checking file names, folders, projects and audio for clutter…"
            if not scan_audio and not scan_duplicates else
            "Analyzing audio files and project references…"
            if scan_audio and not scan_duplicates else
            "Checking exact duplicates and project references…"
            if scan_duplicates and not scan_audio else
            "Running full audio, project, and exact duplicate checks…"
        )

        def report_progress(message):
            report_queue.put(("progress", message))

        def work():
            try:
                report = sorter_engine.analyze_bloat_candidates(
                    gui_theme.USER_LIBRARY_PATH,
                    scan_duplicates=scan_duplicates,
                    scan_audio=scan_audio,
                    progress_callback=report_progress,
                    cancel_event=cancel_event,
                    review_scope=review_scope,
                )
            except sorter_engine.BloatAnalysisCancelled as error:
                report_queue.put(("result", None, error))
            except Exception as error:  # Report unexpected worker failures instead of leaving the review busy.
                report_queue.put(("result", None, error))
            else:
                report_queue.put(("result", report, None))
            finally:
                lease.release()

        try:
            threading.Thread(target=work, name="bloat-report", daemon=True).start()
        except RuntimeError as error:
            lease.release()
            report_queue.put(("result", None, error))
        self.after(30, self._finish_bloat_report)

    def _finish_bloat_report(self):
        if self._bloat_report_queue is None:
            return
        try:
            while True:
                message = self._bloat_report_queue.get_nowait()
                if message[0] == "progress":
                    cancel = getattr(self, "_bloat_report_cancel_event", None)
                    if cancel is None or not cancel.is_set():
                        self.bloat_status_var.set(message[1])
                    continue
                _kind, report, error = message
                break
        except queue.Empty:
            self.after(30, self._finish_bloat_report)
            return
        self._bloat_report_queue = None
        self._bloat_report_cancel_event = None
        review_scope = getattr(self, "_bloat_report_scope", "clutter") or "clutter"
        self._bloat_report_scope = None
        report_name = "Duplicate check" if review_scope == "duplicates" else "Clutter report"
        return_to_favorites = self.__dict__.pop("_bloat_return_to_favorites", None)

        def resume_favorites():
            if return_to_favorites is not None and return_to_favorites.window.winfo_exists():
                return_to_favorites.window.deiconify()
                return_to_favorites.window.lift()
                return_to_favorites.status.set(self.bloat_status_var.get())

        self.bloat_review_enabled.set(True)
        hub = getattr(self, "_bloat_hub", None)
        if hub is not None and hub.winfo_exists():
            hub._refresh_report_actions()
        if error is not None:
            # Keep the last finished review; each choice is rechecked before files move.
            kept = (
                " Your previous review is still available."
                if self._bloat_review_candidates else ""
            )
            if isinstance(error, sorter_engine.BloatAnalysisCancelled):
                self.bloat_status_var.set(f"{report_name} stopped. No files were changed.{kept}")
                resume_favorites()
                return
            self.bloat_status_var.set(f"{report_name} failed.{kept}")
            messagebox.showerror(f"{report_name} failed", str(error), parent=self.winfo_toplevel())
            resume_favorites()
            return
        OrganizeTab._activate_bloat_workspace_scope(self, review_scope)
        summary = report["summary"]
        project_usage = report["project_usage"]
        asset_audit = report["asset_audit"]
        pack_review = report["pack_review"]
        previous_candidates = self._bloat_review_candidates or ()
        previous_archive = dict(self._bloat_archive_queue)
        previous_favorites = dict(self._bloat_favorite_queue)
        candidates = list(report["review_candidates"])
        candidate_paths = {item["path"] for item in candidates}
        unreadable_paths = {
            item["path"] for item in report.get("unreadable", ())
            if not item.get("missing", False)
        }
        for item in previous_candidates:
            if item["path"] not in candidate_paths and (
                item["path"] in unreadable_paths or item.get("verification_pending")
            ):
                retained = dict(item, verification_pending=True)
                note = "Could not verify this sound; earlier finding and choices kept"
                if note not in retained["reason"]:
                    retained["reason"] += "; " + note
                candidates.append(retained)
                candidate_paths.add(item["path"])
        self._bloat_review_candidates = tuple(candidates)
        self._bloat_report_available = True
        self._bloat_review_scope = review_scope
        self._bloat_kick_snare_matches = tuple(
            report.get("kick_snare_matches", ())
        )
        if hub is not None and hub.winfo_exists():
            hub._refresh_report_actions()
        automatic_paths = {item["path"] for item in report["cleanup_candidates"]}
        archive_choices = {
            item["path"]: item for item in self._bloat_review_candidates
            if item["path"] in automatic_paths
        }
        archive_choices.update({
            path: item for path, item in previous_archive.items() if path in candidate_paths
        })
        favorite_choices = {
            path: item for path, item in previous_favorites.items() if path in candidate_paths
        }
        for path in favorite_choices:
            archive_choices.pop(path, None)
        self._bloat_archive_queue.clear()
        self._bloat_archive_queue.update(archive_choices)
        self._bloat_favorite_queue.clear()
        self._bloat_favorite_queue.update(favorite_choices)

        self._bloat_candidate_identities = {
            item["path"]: (item["size"], item["modified_ns"])
            for item in self._bloat_review_candidates
        }
        self._bloat_candidate_paths = tuple(archive_choices)
        self._bloat_candidate_identities.update({
            path: (item["size"], item["modified_ns"]) for path, item in archive_choices.items()
        })
        self._bloat_duplicate_keepers = {
            item["path"]: group["keep"]
            for group in report.get("duplicate_groups", ())
            for item in group["candidates"]
        }
        OrganizeTab._retire_bloat_singleton_groups(self)
        other = getattr(self, "_favorite_suggestions", None)
        if other is not None and other.window.winfo_exists() and review_scope != "duplicates":
            self._stage_bloat_review_choices(other.checked, "favorite")
            self._stage_bloat_review_choices(other.clutter_checked, "clutter")
        self.winfo_toplevel().event_generate("<<ClutterReviewChanged>>", when="tail")
        if review_scope == "duplicates":
            serum_note = (
                f"Serum presets and resources omitted: {summary['serum_excluded_count']:,}."
                if summary.get("serum_excluded_count") else ""
            )
            exact = summary["duplicate_groups"]
            near = summary["similar_sound_group_count"]
            file_warning = (
                f"{summary['unreadable_count']:,} file(s) could not be checked; this review is incomplete."
                if summary["unreadable_count"] else ""
            )
            audio_warning = (
                f"{summary['duplicate_audio_unchecked_count']:,} sound(s) could not be checked for sampled near matches."
                if summary.get("duplicate_audio_unchecked_count") else ""
            )
            exact_note = ("Exact-copy scan skipped." if summary["duplicate_scan_skipped"]
                          else f"{exact:,} exact groups.")
            self._bloat_duplicate_warning = " ".join(note for note in (
                exact_note if summary["duplicate_scan_skipped"] else "", file_warning, audio_warning,
            ) if note)
            self.bloat_status_var.set(
                f"Duplicate check finished: {near:,} near-duplicate groups. "
                f"{summary['near_duplicate_pair_count']:,} sampled near-match pairs. "
                f"{exact_note if not summary['duplicate_scan_skipped'] else ''} "
                f"{self._bloat_duplicate_warning} {serum_note} No files moved."
            )
            if self._bloat_review_candidates:
                if not self.open_bloat_review():
                    resume_favorites()
            else:
                show_notice(
                    self.winfo_toplevel(), "Duplicate check",
                    "No duplicate candidates were found. Near matches use bounded audio samples and "
                    "available earlier audio-check results, and can miss matches. "
                    + self._bloat_duplicate_warning + " " + serum_note + " No files were changed.",
                )
                resume_favorites()
            return
        technical_problems = sorted(
            report["signal_buckets"]["technical_problems"],
            key=lambda item: item["path"].casefold(),
        )
        lines = [
            *(
                [f"Words from clutter you moved: {', '.join(summary['learned_words'])}",
                 f"  Name matches: {summary['learned_word_match_count']:,} (review hints only)",
                 ""]
                if summary.get("learned_words") else []
            ),
            f"{'Sounds checked' if review_scope == 'clutter' else 'Indexed sounds'}: "
            f"{summary['indexed_count']:,}",
            f"{'Checked sounds size' if review_scope == 'clutter' else 'Library size'}: "
            f"{summary['indexed_bytes'] / (1024 * 1024):,.1f} MB",
            *([f"Favorites omitted: {summary.get('favorites_excluded_count', 0):,}"]
              if review_scope == "clutter" else []),
            f"Serum presets and resources omitted: {summary.get('serum_excluded_count', 0):,}",
            *([f"Earlier decisions still applied: {summary['review_decision_count']:,}"]
              if summary["review_decision_count"] else []),
            "Exact and near duplicates: use Check duplicates separately.",
            "",
            "File access and sound lengths",
            f"  Unreadable files: {summary['unreadable_count']:,}",
            f"  Technical findings: {summary['technical_problem_count']:,}",
            f"  Sound lengths checked: {summary.get('audio_length_checked_count', 0):,}",
            f"  Sound lengths unavailable: {summary.get('audio_length_unavailable_count', 0):,}",
            ("  Audio clutter checks: skipped" if summary.get("audio_clutter_skipped", True) else
             f"  Audio checked for clutter: {summary.get('audio_clutter_checked_count', 0):,}"),
            f"  Sounds with audio clutter hints: {summary.get('audio_clutter_finding_count', 0):,}",
            f"  Audio clutter checks unavailable: {summary.get('audio_clutter_unavailable_count', 0):,}",
            "  Dead space, brief spikes and repeated passages are listening hints only.",
            "",
            "Folder and file-name clues (suggestions only)",
            (
                "  Folder size check: off"
                if pack_review["folder_average_threshold_bytes"] is None
                else (
                    "  Folder size check: folders with 3+ audio files averaging "
                    f"{pack_review['folder_average_threshold_bytes'] / (1024 * 1024):g} "
                    "MB each"
                )
            ),
            (
                "  Recording length check: off"
                if pack_review["long_audio_threshold_seconds"] is None
                else (
                    "  Recording length check: skipped with audio checks"
                    if summary["audio_analysis_skipped"] and review_scope != "clutter" else
                    "  Recording length check: at least "
                    f"{pack_review['long_audio_threshold_seconds'] / 60:g} minutes "
                    "(when length is available)"
                )
            ),
            f"  Folders meeting size check (summary only): "
            f"{summary['large_audio_folder_count']:,}",
            f"  Folders with kit, construction, or track-part wording: "
            f"{summary['possible_kit_stem_folder_count']:,}",
            (
                "  Long recordings: not checked"
                if summary["audio_analysis_skipped"] and review_scope != "clutter" else
                f"  Long recordings: {summary['long_audio_file_count']:,}"
            ),
            f"  Possible related track-part sets/files: "
            f"{summary['stem_variation_group_count']:,}/"
            f"{summary['stem_variation_file_count']:,}",
            f"  Same recording name in multiple formats: "
            f"{summary['same_name_format_group_count']:,}",
            f"  Numbered file sets/files: "
            f"{summary['numbered_variant_group_count']:,}/"
            f"{summary['numbered_variant_file_count']:,} (information only)",
            f"  Names suggesting a full mix or loop: "
            f"{summary['full_mix_file_count']:,} (name clue only)",
            "",
            "Index coverage (read-only)",
            f"  Unindexed audio files: {asset_audit['unindexed_audio_count']:,} "
            f"({asset_audit['unindexed_audio_bytes'] / (1024 * 1024):,.1f} MB)",
            f"  Indexed audio paths missing from disk: "
            f"{asset_audit['missing_indexed_audio_count']:,}",
            f"  Orphaned Ableton .asd sidecars: "
            f"{asset_audit['orphaned_asd_sidecar_count']:,}",
            f"  Scanned types: "
            f"{asset_audit['asset_type_counts']['audio']:,} audio, "
            f"{asset_audit['asset_type_counts']['MIDI']:,} MIDI, "
            f"{asset_audit['asset_type_counts']['preset/native']:,} preset/native, "
            f"{asset_audit['asset_type_counts']['Live Set/project pack']:,} "
            f"Live Set/project pack, "
            f"{asset_audit['asset_type_counts']['ZIP archive']:,} ZIP",
            f"  Verified archive/extracted pairs (byte-for-byte): "
            f"{len(asset_audit['verified_archive_pairs']):,} of "
            f"{asset_audit['archive_pair_candidate_count']:,} candidates",
            "",
            "Project usage (direct Ableton .als/.alp references)",
            f"  Live Sets scanned: {project_usage['project_files_scanned']:,} "
            f"of {project_usage['project_files_found']:,} found",
            f"  External Live Sets scanned: "
            f"{project_usage['external_project_files_scanned']:,} of "
            f"{project_usage['external_project_files_found']:,} found",
            f"  Project packs scanned: {project_usage['project_packs_scanned']:,} "
            f"of {project_usage['project_packs_found']:,} found; embedded Live Sets: "
            f"{project_usage['project_pack_sets_scanned']:,} of "
            f"{project_usage['project_pack_sets_found']:,} scanned",
            f"  SampleRef references matched to indexed audio: "
            f"{project_usage['matched_project_references']:,}",
            f"  Indexed audio assets referenced: "
            f"{project_usage['referenced_asset_count']:,}",
            f"  Additional non-SampleRef FileRefs (informational): "
            f"{project_usage['additional_file_references']:,}; matched indexed "
            f"audio paths: {project_usage['matched_additional_file_references']:,}",
            *(
                ["  Pack-internal relative paths are not resolved; only explicit User Library/absolute "
                 "references can match indexed audio."]
                if project_usage["project_packs_found"] else []
            ),
            "",
            "Tags and placement: use the Library's tag and category reviews.",
            "",
            "Possibly low-value: not assessed",
            "Clutter signals require explicit item-level review and selection; "
            "health metrics use bounded sampling and may miss brief defects.",
        ]
        for item in pack_review["large_audio_folders"][:3]:
            kit_hint = (
                f"; folder-name clue: {', '.join(item['kit_markers'])}"
                if item["kit_markers"]
                else "; no kit/construction/track-part wording (size summary only)"
            )
            duration_hint = (
                f"; length available for {item['duration_files']:,} files"
                if item["duration_files"] else
                "; recording length unavailable"
            )
            lines.append(
                f"  Folder size summary: {item['file_count']:,} audio files, "
                f"{item['total_bytes'] / (1024 * 1024):.1f} MB total, "
                f"{item['average_bytes'] / (1024 * 1024):.1f} MB average"
                f"{kit_hint}{duration_hint}"
            )
            lines.append(f"    {item['path']}")
        for item in pack_review["long_audio_files"][:3]:
            lines.append(
                f"  Long recording: {item['duration_seconds'] / 60:.1f} minutes, "
                f"{item['size'] / (1024 * 1024):.1f} MB - {item['path']}"
            )
        for item in pack_review["stem_variation_groups"][:3]:
            variants = ", ".join(
                variant["name"] for variant in item["variants"]
            )
            lines.append(
                f"  Possible related track parts ({variants}; "
                f"{item['file_count']:,} files): {item['folder']}"
            )
        for item in pack_review["same_name_format_groups"][:3]:
            lines.append(
                f"  Same recording name in {', '.join(item['formats'])}: "
                f"{item['base_name']} - {item['folder']}"
            )
        for item in pack_review["numbered_variant_groups"][:3]:
            numbers = ", ".join(str(number) for number in item["numbers"][:8])
            if len(item["numbers"]) > 8:
                numbers += ", ..."
            lines.append(
                f"  Numbered file set ({item['base_name']} {numbers}; "
                f"{item['file_count']:,} files): {item['folder']}"
            )
        for item in pack_review["full_mix_files"][:3]:
            lines.append(
                f"  Name suggests a {item['variant'].lower()}: {item['path']}"
            )
        if any((
            summary["large_audio_folder_count"] > 3,
            summary["long_audio_file_count"] > 3,
            summary["stem_variation_group_count"] > 3,
            summary["same_name_format_group_count"] > 3,
            summary["numbered_variant_group_count"] > 3,
            summary["full_mix_file_count"] > 3,
        )):
            lines.append("  Examples limited to the first three per clue type.")
        lines.append(
            "  These clues only suggest where to look. Numbered files may be "
            "alternate takes or different sound layers. Nothing is selected "
            "for storage."
        )
        legacy_inventory = asset_audit["legacy_folder_inventory"]
        lines.extend(["", "Imported/Processed roots (read-only inventory)"])
        if legacy_inventory["roots"]:
            for item in legacy_inventory["roots"]:
                extensions = sorted(
                    item["extension_counts"].items(),
                    key=lambda pair: (-pair[1], pair[0].casefold()),
                )[:6]
                extension_text = ", ".join(
                    f"{extension}: {count:,}" for extension, count in extensions
                ) or "none"
                lines.append(
                    f"  {item['name']}: {item['file_count']:,} files, "
                    f"{item['total_bytes']:,} bytes; "
                    f"{item['nested_directory_count']:,} nested folders "
                    f"(max depth {item['max_depth']})"
                )
                lines.append(f"    Extensions: {extension_text}")
                if item["audio_file_count"]:
                    duration_line = (
                        f"    Measured audio duration: "
                        f"{item['audio_duration_seconds'] / 3600:,.2f} h "
                        f"across {item['audio_duration_files']:,} of "
                        f"{item['audio_file_count']:,} audio files"
                    )
                    if not item["audio_duration_scan_complete"]:
                        partial_reasons = []
                        if item["audio_duration_unreadable_count"]:
                            partial_reasons.append(
                                f"{item['audio_duration_unreadable_count']:,} "
                                "unreadable/unsupported"
                            )
                        if item["audio_duration_scan_limited"]:
                            partial_reasons.append("bounded file limit reached")
                        if not partial_reasons:
                            partial_reasons.append("folder inventory incomplete")
                        duration_line += " (partial: " + "; ".join(
                            partial_reasons
                        ) + ")"
                    lines.append(duration_line)
                if item["top_level_folders"]:
                    lines.append(
                        "    First-level folders: "
                        + ", ".join(item["top_level_folders"])
                    )
                lines.append(f"    Root: {item['path']}")
                if not item["scan_complete"]:
                    lines.append(
                        f"    Inventory partial ({item['error_count']:,} errors)."
                    )
        else:
            lines.append("  No top-level Imported or Processed folders found.")
        lines.append("  Inventory only; folder names do not imply files are disposable.")
        if not legacy_inventory["scan_complete"]:
            lines.append("  Legacy-folder inventory incomplete; counts may be partial.")
        if summary["near_duplicate_scan_truncated"]:
            lines.append(
                "  Comparison limit reached; some eligible audio pairs "
                "were not assessed."
            )
        if summary["audio_health_decoder_error"]:
            lines.append(
                "  SoundFile checks unavailable: "
                + summary["audio_health_decoder_error"]
            )
        for path in asset_audit["unindexed_audio_paths"][:2]:
            lines.append(f"  Unindexed audio: {path}")
        for path in asset_audit["missing_indexed_audio_paths"][:2]:
            lines.append(f"  Missing indexed audio: {path}")
        for path in asset_audit["orphaned_asd_sidecar_paths"][:2]:
            lines.append(f"  Orphaned .asd sidecar: {path}")
        for path in project_usage["external_project_roots"]:
            lines.append(f"  External project folder: {path}")
        for item in asset_audit["largest_indexed_audio"][:2]:
            lines.append(
                f"  Largest indexed audio (size only): {item['size']:,} bytes "
                f"- {item['path']}"
            )
        for item in asset_audit["oldest_indexed_audio"][:2]:
            lines.append(
                f"  Oldest indexed audio (last modified "
                f"{item['modified_utc']}): {item['path']}"
            )
        for pair in asset_audit["verified_archive_pairs"][:2]:
            lines.append(
                f"  Verified archive pair ({pair['file_count']:,} files, "
                f"{pair['bytes_verified']:,} bytes): {pair['archive_path']} "
                f"-> {pair['extracted_directory']}"
            )
        if not asset_audit["scan_complete"]:
            lines.append(
                f"  Index coverage scan incomplete "
                f"({asset_audit['scan_error_count']:,} errors); counts may be partial."
            )
        if not asset_audit["archive_pair_scan_complete"]:
            lines.append(
                "  Archive-pair verification incomplete; some pairs may not "
                "have been checked."
            )
        if asset_audit["archive_pair_scan_limited"]:
            lines.append("  An archive-pair safety limit was reached.")
        if (
            project_usage["project_files_scanned"]
            or project_usage["project_pack_sets_scanned"]
        ):
            lines.append(
                f"  No detected SampleRef match (review only): "
                f"{project_usage['unreferenced_asset_count']:,}"
            )
            for item in project_usage["unreferenced_assets"][:3]:
                lines.append(f"    {item['path']}")
            for item in project_usage["referenced_assets"][:2]:
                lines.append(
                    f"  SampleRef-referenced: {item['path']} "
                    f"({item['project_count']:,} project sources)"
                )
            for item in project_usage["additional_referenced_assets"][:2]:
                lines.append(
                    f"  Additional FileRef match (not verified as sample use): "
                    f"{item['path']} ({item['project_count']:,} project sources)"
                )
            if project_usage["details_truncated"]:
                lines.append("  Example paths are limited to the first 20 per group.")
        else:
            if (
                project_usage["project_files_found"]
                or project_usage["project_packs_found"]
            ):
                lines.append(
                    f"  Indexed audio assets not assessed: "
                    f"{project_usage['unassessed_asset_count']:,} "
                    "(no readable Live Sets or project-pack sets found)"
                )
            else:
                lines.append(
                    "  No Ableton Live Sets or project packs found; indexed audio usage is unknown."
                )
        if not project_usage["project_scan_complete"]:
            lines.append(
                "  Project scan incomplete; no detected SampleRef is not proof "
                "that an asset is unused."
            )
        if project_usage["project_scan_limited"]:
            lines.append("  A configured project-scan safety limit was reached.")
        if (
            project_usage["project_files_unreadable"]
            or project_usage["project_files_skipped"]
            or project_usage["project_pack_sets_unreadable"]
            or project_usage["project_pack_sets_skipped"]
            or project_usage["project_packs_unreadable"]
            or project_usage["project_packs_skipped"]
            or project_usage["directory_scan_error_count"]
        ):
            lines.append(
                f"  Unreadable/skipped Live Sets: "
                f"{project_usage['project_files_unreadable'] + project_usage['project_files_skipped']:,}; "
                f"project packs: "
                f"{project_usage['project_packs_unreadable'] + project_usage['project_packs_skipped']:,}; "
                f"embedded sets: "
                f"{project_usage['project_pack_sets_unreadable'] + project_usage['project_pack_sets_skipped']:,}; "
                f"directory errors: {project_usage['directory_scan_error_count']:,}"
            )
        for group in report["sampled_format_groups"][:3]:
            lines.extend([
                "",
                f"Possible same-audio format match "
                f"({group['sampled_values']:,} values sampled):",
            ])
            for item in group["files"][:3]:
                lines.append(f"  {item['format']}: {item['path']}")
            if len(group["files"]) > 3:
                lines.append(f"  …and {len(group['files']) - 3:,} more files")
        for match in report["near_duplicate_matches"][:3]:
            lines.extend([
                "",
                f"Possible near-audio match "
                f"({match['similarity']:.1%} sampled "
                f"{match['feature']} similarity; durations differ by "
                f"{match['duration_difference']:.1%}):",
                f"  {match['files'][0]['path']}",
                f"  {match['files'][1]['path']}",
            ])
        for item in technical_problems[:5]:
            lines.extend([
                "",
                f"Technical issue: {item['path']}",
                f"  {item['reason']}",
            ])
        for item in report.get("audio_clutter_unchecked", ())[:5]:
            lines.extend(["", f"Audio not checked: {item['path']}", f"  {item['reason']}"])
        if summary["duplicate_scan_skipped"]:
            self.bloat_status_var.set(
                f"Clutter check finished: {len(self._bloat_review_candidates or ()):,} "
                "sounds to review. "
                f"{summary.get('audio_clutter_checked_count', 0):,} audio checks completed, "
                f"{summary.get('audio_clutter_cache_hit_count', 0):,} reused."
            )
            if summary.get("audio_length_unavailable_count"):
                self.bloat_status_var.set(
                    self.bloat_status_var.get()
                    + f" Length unavailable for {summary['audio_length_unavailable_count']:,} sounds."
                )
            if summary.get("audio_clutter_unavailable_count"):
                self.bloat_status_var.set(
                    self.bloat_status_var.get()
                    + f" Audio couldn't be checked for {summary['audio_clutter_unavailable_count']:,} sounds."
                )
        else:
            self.bloat_status_var.set(
                f"Clutter report complete: {summary['duplicate_candidate_count']:,} "
                "conservative duplicate candidates."
            )
        report_text = "\n".join(lines)

        def show_report(update_message=None):
            display_text = report_text
            if update_message:
                display_text += (
                    "\n\n" + update_message
                    + "\nReport details above are from the original scan."
                )
            actions = [("Close", False)]
            if technical_problems:
                actions.append((
                    "Open first technical issue", technical_problems[0]["path"],
                ))
            if summary["review_decision_count"]:
                actions.append(("Review earlier decisions", "saved_decisions"))
            selected = themed_dialog(
                self.winfo_toplevel(), "Clutter report", display_text,
                actions, default=False, heading="Read-only library review",
            )
            if selected == "saved_decisions":
                self.open_saved_bloat_decisions(
                    on_close=lambda: self.after_idle(show_report)
                )
            elif isinstance(selected, str):
                try:
                    gui_theme.open_file_with_default_player(selected)
                except OSError as error:
                    messagebox.showerror("Open audio file", str(error))

        if self._bloat_review_candidates:
            if not self.open_bloat_review():
                resume_favorites()
        else:
            show_report()
            resume_favorites()

    def cancel_bloat_report(self):
        folder_active = getattr(self, "_folder_review_queue", None) is not None
        cancel_event = self._folder_review_cancel if folder_active else self._bloat_report_cancel_event
        if cancel_event is None or cancel_event.is_set():
            return
        cancel_event.set()
        name = ("folder loading" if folder_active else "duplicate check"
                if getattr(self, "_bloat_report_scope", None) == "duplicates" else "file check")
        self.bloat_status_var.set(f"Stopping {name} after the current check…")

    def open_saved_bloat_decisions(self, on_close=None):
        theme = gui_theme.THEME
        window = tk.Toplevel(self)
        window.title("Manage saved clutter decisions")
        window.configure(bg=theme["bg_dark"])
        gui_theme.configure_window_owner(window, self)
        window.minsize(640, 400)
        width = max(640, min(900, window.winfo_screenwidth() - 60))
        height = max(360, min(480, window.winfo_screenheight() - 100))
        window.geometry(f"{width}x{height}")
        gui_theme.center_window(window, self)
        tk.Label(
            window,
            text="Select old Keep or Don't suggest again decisions to remove. "
                 "Run the report again to see the updated results.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], justify="left",
            wraplength=600,
        ).pack(fill="x", padx=14, pady=10)
        footer = tk.Frame(window, bg=theme["bg_dark"])
        footer.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        frame = ttk.Frame(window)
        frame.pack(fill="both", expand=True, padx=14)
        tree = ttk.Treeview(
            frame, columns=("decision", "file", "path"), show="headings",
            selectmode="extended",
        )
        for column, title, width in (
            ("decision", "Saved decision", 140),
            ("file", "File", 200),
            ("path", "Path", 500),
        ):
            tree.heading(column, text=title)
            tree.column(column, width=width)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        status = tk.StringVar(value="Loading saved decisions…")
        tk.Label(footer, textvariable=status, bg=theme["bg_dark"],
                 fg=theme["fg_muted"], anchor="w").pack(fill="x", pady=6)
        paging = tk.Frame(footer, bg=theme["bg_dark"])
        paging.pack(fill="x", pady=(0, 6))
        controls = tk.Frame(footer, bg=theme["bg_dark"])
        controls.pack(fill="x")
        decisions = {}
        busy = False
        select_page = gui_theme.bind_page_select_all(tree, lambda: not busy)
        page = 0
        page_size = 1000
        has_next = False
        sort_column = "path"
        sort_reverse = False
        titles = {"decision": "Saved decision", "file": "File", "path": "Path"}

        def close():
            if busy:
                return
            window.destroy()
            if on_close is not None:
                on_close()

        select_all_button = tk.Button(
            controls, text="Select all on page", command=select_page,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8, state="disabled",
        )
        select_all_button.pack(side="left", padx=(0, 6))
        remove_button = tk.Button(
            controls, text="Remove selected decisions",
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
            command=lambda: remove_selected(),
            activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8,
        )
        remove_button.pack(side="left")
        previous_button = tk.Button(
            paging, text="Previous page", command=lambda: change_page(-1),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8,
        )
        previous_button.pack(side="left", padx=6)
        next_button = tk.Button(
            paging, text="Next page", command=lambda: change_page(1),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8,
        )
        next_button.pack(side="left")
        close_button = tk.Button(
            controls, text="Close", command=close,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8,
        )
        close_button.pack(side="right")

        def run_work(work, message, lease=None, requested_page=None):
            nonlocal busy
            busy = True
            select_all_button.configure(state="disabled")
            remove_button.configure(state="disabled")
            close_button.configure(state="disabled")
            previous_button.configure(state="disabled")
            next_button.configure(state="disabled")
            status.set(message)
            results = queue.Queue()

            def worker():
                try:
                    work()
                    result_page = page if requested_page is None else requested_page
                    result = sorter_engine.list_saved_bloat_review_decisions(
                        limit=page_size, offset=result_page * page_size,
                        sort_by=sort_column, sort_reverse=sort_reverse,
                    )
                    if not result["decisions"] and result_page > 0:
                        result_page -= 1
                        result = sorter_engine.list_saved_bloat_review_decisions(
                            limit=page_size, offset=result_page * page_size,
                            sort_by=sort_column, sort_reverse=sort_reverse,
                        )
                except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                    results.put((None, error, page))
                else:
                    results.put((result, None, result_page))
                finally:
                    if lease is not None:
                        lease.release()

            def finish():
                nonlocal busy, page, has_next
                try:
                    result, error, result_page = results.get_nowait()
                except queue.Empty:
                    window.after(30, finish)
                    return
                busy = False
                select_all_button.configure(state="normal" if tree.get_children() else "disabled")
                remove_button.configure(state="normal")
                close_button.configure(state="normal")
                if error is not None:
                    previous_button.configure(state="normal" if page else "disabled")
                    next_button.configure(state="normal" if has_next else "disabled")
                    status.set("Could not update saved decisions.")
                    messagebox.showerror("Saved decisions", str(error), parent=window)
                    return
                page = result_page
                has_next = result["truncated"]
                for column, title in titles.items():
                    tree.heading(
                        column,
                        text=(f"{title} {'v' if sort_reverse else '^'}"
                              if column == sort_column else f"{title} <>"),
                    )
                previous_button.configure(state="normal" if page else "disabled")
                next_button.configure(state="normal" if has_next else "disabled")
                tree.delete(*tree.get_children())
                decisions.clear()
                for index, item in enumerate(result["decisions"]):
                    item_id = str(index)
                    decisions[item_id] = item
                    tree.insert("", "end", iid=item_id, values=(
                        "Keep" if item["decision"] == "keep" else "Don't suggest again",
                        os.path.basename(item["path"]), item["path"],
                    ))
                select_all_button.configure(state="normal" if decisions else "disabled")
                status.set(
                    f"Page {page + 1:,}: {len(decisions):,} saved decision(s) shown."
                    + (" More are on the next page." if has_next else "")
                )

            try:
                threading.Thread(target=worker, daemon=True).start()
            except RuntimeError as error:
                if lease is not None:
                    lease.release()
                busy = False
                remove_button.configure(state="normal")
                close_button.configure(state="normal")
                previous_button.configure(state="normal" if page else "disabled")
                next_button.configure(state="normal" if has_next else "disabled")
                status.set("Could not load saved decisions.")
                messagebox.showerror("Saved decisions", str(error), parent=window)
                return
            window.after(30, finish)

        def change_page(offset):
            if busy or (offset < 0 and not page) or (offset > 0 and not has_next):
                return
            run_work(lambda: None, "Loading saved decisions…",
                     requested_page=page + offset)

        def sort_by(column):
            nonlocal sort_column, sort_reverse
            if busy:
                return
            sort_reverse = not sort_reverse if sort_column == column else False
            sort_column = column
            run_work(lambda: None, "Sorting saved decisions…", requested_page=0)

        for column in titles:
            tree.heading(column, command=lambda column=column: sort_by(column))

        def remove_selected():
            selected = [decisions[item_id] for item_id in tree.selection()
                        if item_id in decisions]
            if not selected:
                status.set("Select one or more saved decisions to remove.")
                return
            lease = gui_theme.claim_library_job(window, "Remove saved clutter decisions")
            if lease is not None:
                run_work(lambda: sorter_engine.clear_bloat_review_decisions(selected),
                         "Removing saved decisions…", lease)

        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Escape>", lambda _event: close())
        window.grab_set()
        window.focus_set()
        run_work(lambda: None, "Loading saved decisions…")

    def open_bloat_review(
        self, on_close=None, *, focus_paths=(), on_archived=None, on_favorited=None,
        start_archive_paths=(), parent=None, start_favorite_paths=(), initial_group=None,
    ):
        other_review = getattr(self, "_favorite_suggestions", None)
        if other_review is not None and other_review.window.winfo_exists() and other_review.busy:
            show_notice(self.winfo_toplevel(), "Review clutter", "Wait for the Favorites action to finish first.")
            return
        duplicate_review = getattr(self, "_bloat_review_scope", "clutter") == "duplicates"
        collection_review = getattr(self, "_bloat_review_scope", "clutter") == "collection"
        if not duplicate_review and self._bloat_review_candidates:
            try:
                favorites = sorter_engine.list_indexed_assets(
                    library_root=gui_theme.USER_LIBRARY_PATH, favorites_only=True,
                    limit=-1, paths_only=True,
                )
            except (OSError, ValueError, sqlite3.Error) as error:
                show_notice(self.winfo_toplevel(), "Clutter review",
                            f"Could not check Favorites. Try opening the review again: {error}")
                return
            favorite_keys = {os.path.normcase(os.path.abspath(path)) for path in favorites}
            protected = [
                item["path"] for item in self._bloat_review_candidates
                if "favorite" in item.get("tags", ())
                or os.path.normcase(os.path.abspath(item["path"])) in favorite_keys
            ]
            if not collection_review:
                OrganizeTab._remove_bloat_moved_paths(self, protected)
        if duplicate_review:
            OrganizeTab._retire_bloat_singleton_groups(self)
        candidates = tuple(self._bloat_review_candidates or ())
        if not candidates:
            show_notice(
                self.winfo_toplevel(), "Clutter review",
                "There are no undecided review candidates in the current report.",
            )
            return
        if collection_review:
            priorities = clutter_priorities.validate({})
        else:
            try:
                priorities = sorter_engine.load_clutter_review_priorities()
            except (OSError, ValueError) as error:
                show_notice(self.winfo_toplevel(), "Clutter review",
                            f"Could not load review priorities: {error}")
                return
        library_root = gui_theme.USER_LIBRARY_PATH
        loop_layout = tuple(sorter_engine.LOOP_LAYOUT)
        if other_review is not None and other_review.window.winfo_exists():
            other_review._stop_preview()
            other_review._clutter_review_open = True
        theme = gui_theme.THEME
        window = tk.Toplevel(self)
        audio_preview = AudioPreview(window, on_status=lambda message: status.set(message))
        auto_play = AutoPlaySelection(audio_preview)
        window.title("Review duplicates" if duplicate_review else
                     "Review a folder" if collection_review else "Review possible clutter")
        window.configure(bg=theme["bg_dark"])
        parent = parent or self.winfo_toplevel()
        gui_theme.configure_window_owner(window, parent)
        window.resizable(True, True)
        disabled_owners = []

        def restore_review_input():
            if os.name != "nt":
                window.grab_set()

        def block_review_owners():
            if os.name != "nt":
                restore_review_input()
                return
            # A Tk grab suppresses Windows title-bar minimize commands.
            owners = [self.winfo_toplevel(), parent.winfo_toplevel()]
            if other_review is not None and other_review.window.winfo_exists():
                owners.append(other_review.window)
            for owner in dict.fromkeys(owners):
                if not owner.attributes("-disabled"):
                    owner.attributes("-disabled", True)
                    disabled_owners.append(owner)

        screen_height = window.winfo_screenheight()
        width = max(640, min(1040, window.winfo_screenwidth() - 60))
        minimum_base = 440 if duplicate_review else 400
        minimum_height = min(
            max(minimum_base, round(minimum_base * float(window.tk.call("tk", "scaling")))),
            max(minimum_base, screen_height - 100),
        )
        height = max(minimum_height, min(560, screen_height - 100))
        window.geometry(f"{width}x{height}")
        window.minsize(min(640, width), minimum_height)
        gui_theme.center_window(window, parent)

        workspace_navigation = tk.Frame(window, bg=theme["bg_dark"])
        workspace_navigation.pack(fill="x", padx=16, pady=(4, 0))
        tk.Label(
            workspace_navigation, text="Review sounds:", bg=theme["bg_dark"],
            fg=theme["fg_light"],
        ).pack(side="left", padx=(0, 6))
        def selected_workspace(label):
            tk.Label(
                workspace_navigation, text=label, bg=theme["tag_enabled"],
                fg=theme["bg_dark"], padx=8, pady=3,
            ).pack(side="left", padx=(0, 4))

        def switch_duplicates():
            if busy:
                return
            if self._bloat_workspace_states.get("duplicates", {}).get("_bloat_review_candidates"):
                close_window()
                if window.winfo_exists():
                    return
                self._activate_bloat_workspace_scope("duplicates")
                self.open_bloat_review()
            else:
                self.open_duplicate_review(on_started=close_window)

        collection_switch_button = None
        saved_collection = self.__dict__.get("_bloat_workspace_states", {}).get("collection", {})
        if not duplicate_review and not collection_review:
            selected_workspace("File checks")
        if collection_review:
            selected_workspace("Folder")
        elif saved_collection.get("_bloat_review_candidates"):
            def switch_collection():
                if not busy:
                    close_window()
                    if not window.winfo_exists():
                        self.resume_sample_review("collection")

            collection_switch_button = tk.Button(
                workspace_navigation, text="Folder…", command=switch_collection,
                bg=theme["btn_secondary"], fg=theme["fg_light"],
                activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], bd=0, padx=8, pady=3,
            )
            collection_switch_button.pack(side="left", padx=(0, 4))
        switch_button = None
        if duplicate_review:
            selected_workspace("Duplicates")
        else:
            switch_button = tk.Button(
                workspace_navigation, text="Duplicates…", command=switch_duplicates,
                bg=theme["btn_secondary"], fg=theme["fg_light"],
                activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], bd=0, padx=8, pady=3,
            )
            switch_button.pack(side="left", padx=(0, 4))
        favorite_switch_button = tk.Button(
            workspace_navigation, text="Favorites…",
            command=lambda: self.open_favorites_when_ready(on_opened=close_window),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8, pady=3,
        )
        favorite_switch_button.pack(side="left")

        instructions = tk.Label(
            window,
            text=(
                "Expand a group to compare its sounds. Mark individual sounds; "
                "Favorites stay protected and nothing moves before preview. "
                "Similarity compares each sound's fingerprint to the group's reference."
            ) + (" " + getattr(self, "_bloat_duplicate_warning", "")) if duplicate_review else (
                (
                    "Use Previous/Next or Show to browse groups (Alt+Left/Right). "
                    "Similar isn't identical; marks apply to all; Favorites stay protected."
                ) if initial_group else (
                    "Use Previous/Next or Show to browse similar groups (Alt+Left/Right). "
                    "Marks apply across all results. Favorites stay protected; nothing moves before preview."
                )
            ),
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w", justify="left",
        )
        instructions.pack(fill="x", padx=16, pady=(2, 0))
        if collection_review:
            instructions.configure(text=(
                "Listen, favorite keepers, or mark sounds for quarantine; no sound here was judged clutter. "
                "Marks span pages and filters; earlier marked sounds remain when you change folders. "
                "Favorites are hidden unless you show them, and stay protected. Review choices before anything moves.\n"
                f"Folder: {self._bloat_collection_root}"
            ))
        if duplicate_review:
            instructions.configure(text=instructions.cget("text") +
                                   " Folder fit compares Live tags or saved audio, not names alone. "
                                   "Hints never change quarantine marks or the kept exact copy.")
        instructions.bind(
            "<Configure>", lambda event: instructions.configure(wraplength=max(1, event.width))
        )
        filters = tk.Frame(window, bg=theme["bg_dark"])
        filters.pack(fill="x", padx=16, pady=(0, 4))
        tk.Label(filters, text="Show:", bg=theme["bg_dark"], fg=theme["fg_light"]).pack(side="left")
        all_sounds = "All sounds"
        group_var = tk.StringVar(window, value=initial_group or all_sounds)
        group_box = ttk.Combobox(filters, textvariable=group_var, state="readonly", width=36)
        group_box.pack(side="left", fill="x", expand=True, padx=6)
        group_navigation_frame = tk.Frame(filters, bg=theme["bg_dark"])
        group_navigation_frame.pack(side="right", padx=(4, 0))
        previous_group_button = tk.Button(
            group_navigation_frame, text="Previous group",
            command=lambda: change_similar_group(-1),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"), padx=7,
            state="disabled",
        )
        previous_group_button.pack(side="left", padx=(0, 4))
        group_position_label = tk.Label(
            group_navigation_frame, text="", bg=theme["bg_dark"], fg=theme["fg_muted"],
            font=("Segoe UI", 9), padx=2,
        )
        group_position_label.pack(side="left", padx=(0, 4))
        next_group_button = tk.Button(
            group_navigation_frame, text="Next group",
            command=lambda: change_similar_group(1),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"), padx=7,
            state="disabled",
        )
        next_group_button.pack(side="left")
        search_frame = tk.Frame(window, bg=theme["bg_dark"])
        search_frame.pack(fill="x", padx=16)
        tk.Label(search_frame, text="Filter:", bg=theme["bg_dark"], fg=theme["fg_light"]).pack(side="left")
        search_var = tk.StringVar(window)
        search_entry = tk.Entry(
            search_frame, textvariable=search_var, width=12, bg=theme["bg_field"], fg=theme["fg_light"],
            insertbackground=theme["fg_light"], selectbackground=theme["tag_enabled"],
            selectforeground=theme["fg_light"], relief="flat", highlightthickness=1,
            highlightbackground=theme["border"], highlightcolor=theme["accent_neon"],
        )
        search_entry.pack(side="left", padx=(6, 0), ipady=3)
        hide_favorites_var = tk.BooleanVar(window, value=False)
        show_favorites_var = tk.BooleanVar(window, value=False)
        hide_favorites_button = None
        if duplicate_review or collection_review:
            hide_favorites_button = tk.Checkbutton(
                search_frame, text="Show Favorites" if collection_review else "Hide Favorites",
                variable=show_favorites_var if collection_review else hide_favorites_var,
                command=lambda: change_favorite_filter(),
                bg=theme["bg_dark"], fg=theme["fg_light"], selectcolor=theme["bg_field"],
                activebackground=theme["bg_dark"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], takefocus=True,
            )
            hide_favorites_button.pack(side="left", padx=(8, 0))
        advanced_open = False
        advanced_filter = ("", "All formats", None, None)
        advanced_frame = tk.LabelFrame(
            window, text="Advanced filters", bg=theme["bg_panel"], fg=theme["fg_light"],
            relief="flat", padx=8, pady=4,
        )
        folder_var = tk.StringVar(window)
        format_var = tk.StringVar(window, value="All formats")
        minimum_var = tk.StringVar(window)
        maximum_var = tk.StringVar(window)
        filter_feedback = tk.StringVar(window, value="Unknown lengths stay visible. Marks are unchanged.")
        advanced_entries = []
        for row, column, label, variable in (
            (0, 0, "Folder contains:", folder_var),
            (1, 0, "Minimum seconds:", minimum_var),
            (1, 2, "Maximum seconds:", maximum_var),
        ):
            tk.Label(advanced_frame, text=label, bg=theme["bg_panel"], fg=theme["fg_light"]).grid(
                row=row, column=column, sticky="w", padx=(0, 4), pady=2,
            )
            entry = tk.Entry(
                advanced_frame, textvariable=variable, width=10,
                bg=theme["bg_field"], fg=theme["fg_light"], insertbackground=theme["fg_light"],
                selectbackground=theme["tag_enabled"], selectforeground=theme["fg_light"],
                disabledbackground=theme["bg_panel"], disabledforeground=theme["fg_muted"],
                relief="flat", highlightthickness=1, highlightbackground=theme["border"],
                highlightcolor=theme["accent_neon"],
            )
            entry.grid(row=row, column=column + 1, sticky="ew", padx=(0, 8), pady=2, ipady=3)
            entry.bind("<Return>", lambda _event: apply_advanced_filters())
            entry.bind("<KP_Enter>", lambda _event: apply_advanced_filters())
            advanced_entries.append(entry)
        tk.Label(advanced_frame, text="Format:", bg=theme["bg_panel"], fg=theme["fg_light"]).grid(
            row=0, column=2, sticky="w", padx=(0, 4),
        )
        format_box = ttk.Combobox(
            advanced_frame, textvariable=format_var, state="readonly", width=10,
            values=("All formats", *sorted({
                os.path.splitext(item["path"])[1].lower() for item in candidates
                if os.path.splitext(item["path"])[1]
            })),
        )
        format_box.grid(row=0, column=3, sticky="ew", padx=(0, 8), pady=2)
        advanced_frame.columnconfigure(1, weight=1)
        advanced_frame.columnconfigure(3, weight=1)
        advanced_actions = tk.Frame(advanced_frame, bg=theme["bg_panel"])
        advanced_actions.grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))
        advanced_buttons = []
        for label, command in (
            ("Apply filters", lambda: apply_advanced_filters()),
            ("Reset advanced filters", lambda: reset_advanced_filters()),
        ):
            button = tk.Button(
                advanced_actions, text=label, command=command, bg=theme["btn_secondary"],
                fg=theme["fg_light"], activebackground=theme["btn_secondary_hover"],
                activeforeground=theme["fg_light"], disabledforeground=theme["fg_muted"],
                bd=0, padx=8, pady=3, font=("Segoe UI", 9, "bold"),
            )
            button.pack(side="left", padx=(0, 6))
            advanced_buttons.append(button)
        feedback_label = tk.Label(
            advanced_frame, textvariable=filter_feedback, bg=theme["bg_panel"],
            fg=theme["fg_muted"], anchor="w", justify="left",
        )
        feedback_label.grid(row=3, column=0, columnspan=4, sticky="ew")
        feedback_label.bind(
            "<Configure>", lambda event: feedback_label.configure(wraplength=max(1, event.width)),
        )
        advanced_button = tk.Button(
            search_frame, text="Advanced filters", command=lambda: toggle_advanced_filters(),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=8, font=("Segoe UI", 9, "bold"),
        )
        advanced_button.pack(side="right")
        priority_frame = tk.Frame(window, bg=theme["bg_panel"])
        if not collection_review:
            priority_frame.pack(fill="x", padx=16, pady=(4, 4))
        priority_var = tk.StringVar(window, value=clutter_priorities.ALL_PRIORITIES)
        priorities_button = tk.Button(
            priority_frame, text="Review priorities", command=lambda: open_priorities(),
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"], bd=0, padx=14, pady=5,
            activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
            disabledforeground=theme["fg_muted"], font=("Segoe UI", 9, "bold"),
        )
        priorities_button.pack(side="left", padx=(6, 12), pady=4)
        tk.Label(priority_frame, text="Priority:", bg=theme["bg_panel"],
                 fg=theme["fg_light"]).pack(side="left", padx=(0, 4))
        priority_box = ttk.Combobox(
            priority_frame, textvariable=priority_var, state="readonly", width=14,
            values=(clutter_priorities.ALL_PRIORITIES, *clutter_priorities.PRIORITIES),
        )
        priority_box.pack(side="left")
        priority_box.bind("<<ComboboxSelected>>", lambda event: change_group(event))
        frame = ttk.Frame(window)
        tree = ttk.Treeview(
            frame, columns=("favorite", "checked", "category", "filename", "length",
                            "reason", "path", "priority", "folder_fit", "similarity"),
            show="headings", selectmode="extended",
        )
        tree.configure(displaycolumns=(
            ("favorite", "checked", "filename", "length", "reason", "path")
            if collection_review else
            ("favorite", "checked", "filename", "priority", "length", "reason", "path")
        ))
        tree.heading("priority", text="Review priority")
        tree.column("priority", width=120, minwidth=110, stretch=False)
        gui_theme.show_fingerprint_column(tree)
        if duplicate_review:
            tree.configure(displaycolumns=("favorite", "checked", "similarity", "filename",
                                           "folder_fit", "priority", "length", "path"))
            tree.heading("#0", text="Group", image="", anchor="w")
            tree.column("#0", width=160, minwidth=140, stretch=False, anchor="w")
        tree.heading("checked", text="Quarantine")
        tree.column("checked", width=85, minwidth=85, stretch=False, anchor="center")
        tree.heading("favorite", text="Favorite", image=gui_theme.star_icon(tree))
        tree.column("favorite", width=85, minwidth=85, stretch=False, anchor="center")
        tree.heading("category", text="Category")
        tree.column("category", width=145, minwidth=110, stretch=False)
        tree.heading("filename", text="Sound")
        tree.heading("length", text="Length")
        tree.heading("reason", text="Review note" if collection_review else "Why it was flagged")
        tree.heading("path", text="Location")
        tree.column("filename", width=190, minwidth=120, stretch=False)
        tree.column("length", width=85, minwidth=75, stretch=False, anchor="center")
        tree.column("reason", width=280, minwidth=180, stretch=False)
        tree.column("path", width=420, minwidth=220, stretch=False)
        tree.heading("folder_fit", text="Folder fit")
        tree.column("folder_fit", width=170, minwidth=150, stretch=False)
        tree.heading("similarity", text="Similarity")
        tree.column("similarity", width=105, minwidth=95, stretch=False, anchor="center")

        def resize_review_columns(_event=None):
            if duplicate_review:
                fixed_width = tree.column("#0", "width") + sum(
                    tree.column(column, "width")
                    for column in ("favorite", "checked", "filename", "similarity",
                                   "folder_fit", "priority", "length")
                )
                tree.column("path", width=max(220, tree.winfo_width() - fixed_width - 2))
                return
            fixed_width = gui_theme.FINGERPRINT_COLUMN_WIDTH + sum(tree.column(column, "width") for column in (
                "favorite", "checked", "filename", "length",
            ))
            if not collection_review:
                fixed_width += tree.column("priority", "width")
            flexible_width = max(400, tree.winfo_width() - fixed_width - 2)
            reason_width = min(320, max(180, round(flexible_width * 0.35)))
            path_width = max(220, flexible_width - reason_width)
            tree.column("reason", width=reason_width)
            tree.column("path", width=path_width)

        tree.bind("<Configure>", resize_review_columns, add="+")
        window.after_idle(resize_review_columns)
        tree.tag_configure("protected", foreground="#79dba5")
        tree.tag_configure("review", foreground="#f4ce79")
        tree.tag_configure("alike", foreground="#9ecbff")
        tree.tag_configure("other", foreground="#c5cad5")
        tree.tag_configure("group", background=theme["bg_panel"], foreground=theme["fg_light"],
                           font=("Segoe UI", 9, "bold"))
        vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        page_size = 50 if duplicate_review else 500
        page_index = 0
        rendered_page_index = None
        cached_groups = ()
        group_rows = {}
        open_groups = set()
        open_selected_groups = True
        group_controls = None
        group_order = {}
        archive_queue = self.__dict__.setdefault("_bloat_archive_queue", {})
        favorite_queue = self.__dict__.setdefault("_bloat_favorite_queue", {})
        items_by_id = {}
        selected_paths = set(focus_paths)
        initial_focus = bool(focus_paths)
        category_rank = {"alike": 0, "review": 1, "other": 2}
        sort_mode = (
            "priority" if any(
                value != clutter_priorities.PRIORITIES[1]
                for folders in priorities.values() for value in folders.values()
            ) else "#0" if duplicate_review else "category"
        )
        sort_reverse = False
        cached_source = None
        cached_sort = None
        cached_candidates = ()
        saved_favorites = frozenset(favorite_keys) if collection_review else None
        hidden_favorites = frozenset(favorite_keys) if collection_review else frozenset()
        favorites_verified = True
        favorites_filter_version = 0
        def clear_protected_choices():
            removed = set()
            for choices in (archive_queue, favorite_queue):
                for path in tuple(choices):
                    if os.path.normcase(os.path.abspath(path)) in hidden_favorites:
                        choices.pop(path, None)
                        removed.add(path)
            self._bloat_candidate_paths = tuple(
                path for path in self._bloat_candidate_paths or ()
                if os.path.normcase(os.path.abspath(path)) not in hidden_favorites
            )
            return len(removed)

        initial_protected_choices = clear_protected_choices() if collection_review else 0
        durations = {}
        durations_version = 0
        alike_view = None
        column_titles = {
            "checked": "Quarantine", "favorite": "Favorite", "category": "Category", "filename": "Sound",
            "length": "Length", "reason": "Review note" if collection_review else "Why it was flagged",
            "path": "Location",
        }
        if not collection_review:
            column_titles["priority"] = "Review priority"
        if duplicate_review:
            column_titles["folder_fit"] = "Folder fit"
            column_titles["similarity"] = "Similarity"
        folder_hints = {}
        group_similarity = {}
        folder_hints_version = 0
        folder_hint_generation = 0
        folder_hint_timer = None
        folder_hint_signature = None
        folder_hint_refresh_pending = False
        folder_hint_stop = threading.Event()
        folder_hint_summary = "Checking duplicate folders…"
        folder_cache = {}
        priority_cache = {}
        priority_version = 0
        priority_editor = None
        priority_groups = {}

        def folder_for(item):
            path = item["path"]
            if path not in folder_cache:
                folder_cache[path] = clutter_priorities.sound_folder(path, library_root, loop_layout)
            return folder_cache[path]

        def folder_priority(item):
            folder = folder_for(item)
            if folder not in priority_cache:
                priority_cache[folder] = clutter_priorities.lookup(priorities, folder)
            return priority_cache[folder]

        def refresh_priority_groups():
            current = self._bloat_review_candidates or ()
            key = (id(current), len(current), priority_version)
            if priority_groups.get("key") != key:
                ranks = {}
                for item in current:
                    group = item.get("similar_group")
                    if group:
                        rank = clutter_priorities.PRIORITIES.index(folder_priority(item))
                        ranks[group] = min(rank, ranks.get(group, rank))
                priority_groups.update(
                    key=key, source=current, ranks=ranks,
                    order={group: index for index, group in enumerate(ranks)},
                )

        def priority_for(item):
            group = item.get("similar_group")
            if not group:
                return folder_priority(item)
            refresh_priority_groups()
            return clutter_priorities.PRIORITIES[priority_groups["ranks"][group]]

        def category_for(item):
            if item.get("sound_alike"):
                return "alike"
            if item.get("learned_words") or item.get("related_learned_words"):
                return "review"
            return "other"

        category_labels = (("Near duplicates", "Exact duplicates", "Needs attention") if duplicate_review else
                           ("Sounds alike", "Your words", "Related audio", "Other"))
        session_skipped = set()

        def label_for(item):
            if duplicate_review:
                if item.get("comparison_unavailable"):
                    return "Needs attention"
                return "Exact duplicates" if item.get("evidence") == "exact" else "Near duplicates"
            category = category_for(item)
            if category == "review" and not item.get("learned_words"):
                return "Related audio"
            return {"alike": "Sounds alike", "review": "Your words", "other": "Other"}[category]

        live_types = {}
        live_types_version = 0
        group_cache = {}

        def groups_for(item):
            sound_type = live_types.get(item["path"])
            return (
                *((item["similar_group"],) if item.get("similar_group")
                  and not item.get("comparison_unavailable") else ()),
                label_for(item), *((LIVE_TYPE_PREFIX + sound_type,) if sound_type else ()),
            )

        def chosen_group():
            return group_var.get().rsplit(" (", 1)[0]

        def refresh_groups():
            """Offer each group with its size; Live types come from the sounds' own Live tags."""
            current = self._bloat_review_candidates or ()
            key = (id(current), len(current), live_types_version)
            if group_cache.get("key") != key:
                counts = Counter(group for item in current for group in groups_for(item))
                names = sorted(
                    (name for name in counts if name.startswith("Similar group ")),
                    key=lambda name: int(name.split(" ", 3)[2].rstrip(":")),
                ) + [
                    name for name in category_labels if counts.get(name)
                ] + sorted(
                    (name for name in counts if name.startswith(LIVE_TYPE_PREFIX)),
                    key=lambda name: (-counts[name], name),
                )
                # Holding the source keeps its id from being reused while it is the cache key.
                group_cache.update(
                    key=key, source=current, labels={name: f"{name} ({counts[name]:,})" for name in names},
                    similar_groups=tuple(
                        name for name in names if name.startswith("Similar group ")
                    ),
                    everything=f"{all_sounds} ({len(current):,})",
                )
            labels = group_cache["labels"]
            group_box["values"] = (group_cache["everything"], *labels.values())
            group_var.set(labels.get(chosen_group(), group_cache["everything"]))

        def favorites_in_library():
            nonlocal saved_favorites
            if saved_favorites is None:
                saved_favorites = gui_theme.favorite_keys(gui_theme.USER_LIBRARY_PATH)
            return saved_favorites

        def reload_hidden_favorites():
            nonlocal hidden_favorites, saved_favorites, favorites_verified, favorites_filter_version
            removed = 0
            try:
                paths = sorter_engine.list_indexed_assets(
                    library_root=library_root, favorites_only=True, limit=-1, paths_only=True,
                )
            except (OSError, ValueError, sqlite3.Error) as error:
                favorites_verified = False
                if not collection_review:
                    hide_favorites_var.set(False)
                    hidden_favorites = frozenset()
                show_notice(window, "Could not check Favorites",
                            f"Favorites could not be checked. "
                            f"{'Existing choices were kept; try again before marking sounds.' if collection_review else 'All sounds remain visible.'} "
                            f"{error}")
            else:
                hidden_favorites = frozenset(os.path.normcase(os.path.abspath(path)) for path in paths)
                saved_favorites = hidden_favorites
                favorites_verified = True
                if collection_review:
                    removed = clear_protected_choices()
            favorites_filter_version += 1
            return removed

        def protected_choices_message(count):
            return (f"{count:,} existing Favorite(s) were removed from pending choices; "
                    "nothing moved.") if count else None

        def change_favorite_filter():
            nonlocal page_index
            if busy:
                return
            removed = reload_hidden_favorites() if collection_review or hide_favorites_var.get() else 0
            page_index = 0
            fill_page(protected_choices_message(removed), preserve_view=False)

        def duplicate_group_key(item):
            if item.get("comparison_unavailable"):
                return ("Pending", item["path"])
            if item.get("evidence") == "exact":
                return ("Exact", getattr(self, "_bloat_duplicate_keepers", {}).get(
                    item["path"], item["path"],
                ))
            return ("Near", item.get("similar_group") or item["path"])

        def similarity_text(item):
            key = duplicate_group_key(item)
            if key[0] == "Exact":
                return "Exact"
            if group_similarity.get(key) is None:
                return "—"
            if item["path"] == item.get("similarity_reference"):
                return "Reference"
            return f"{item['similarity_score']:.1%}"

        def add_candidates(items, start, parent="", fingerprinted=None):
            if fingerprinted is None:
                fingerprinted = sound_match_dialog.sound_match.fingerprinted_paths() if items else frozenset()
            favorites = favorites_in_library() if items else frozenset()
            for index, item in enumerate(items, start):
                item_id = str(index)
                items_by_id[item_id] = item
                category = category_for(item)
                label = label_for(item)
                tree.insert(
                    parent, "end", iid=item_id,
                    values=(
                        "[x]" if item["path"] in favorite_queue else "[ ]",
                        "[x]" if item["path"] in archive_queue else "[ ]",
                        label,
                        os.path.basename(item["path"]),
                        format_duration(durations.get(item["path"])),
                        item["reason"],
                        item["path"],
                        priority_for(item),
                        folder_hints.get(os.path.abspath(item["path"]), {}).get("label", "Not checked")
                        if duplicate_review else "",
                        similarity_text(item) if duplicate_review else "",
                    ),
                    tags=(category,),
                    **gui_theme.fingerprint_mark(tree, item["path"], fingerprinted, favorites),
                )

        status = tk.StringVar(window)

        def toggle_advanced_filters():
            nonlocal advanced_open
            if busy:
                return
            advanced_open = not advanced_open
            if advanced_open:
                advanced_frame.pack(
                    fill="x", padx=16, pady=(4, 0),
                    before=frame if collection_review else priority_frame,
                )
                advanced_frame.update_idletasks()
            else:
                advanced_frame.pack_forget()
            window.minsize(min(640, width), min(
                max(minimum_base, screen_height - 100),
                minimum_height + (advanced_frame.winfo_reqheight() if advanced_open else 0),
            ))
            update_filter_button()

        def update_filter_button():
            advanced_button.configure(text=(
                "Hide advanced filters" if advanced_open else
                "Advanced filters (active)" if advanced_filter != ("", "All formats", None, None) else
                "Advanced filters"
            ))

        def apply_advanced_filters():
            nonlocal advanced_filter, page_index
            if busy:
                return "break"
            try:
                bounds = length_bounds(minimum_var.get(), maximum_var.get())
            except ValueError as error:
                filter_feedback.set(f"Could not apply filters: {error}")
                return "break"
            advanced_filter = (folder_var.get().strip().casefold(), format_var.get(), *bounds)
            filter_feedback.set("Unknown lengths stay visible. Marks are unchanged.")
            page_index = 0
            update_filter_button()
            fill_page(preserve_view=False)
            return "break"

        def reset_advanced_filters():
            if busy:
                return
            folder_var.set("")
            format_var.set("All formats")
            minimum_var.set("")
            maximum_var.set("")
            apply_advanced_filters()

        def matches_advanced_filters(item):
            folder, extension, minimum, maximum = advanced_filter
            path = item["path"]
            if folder not in os.path.dirname(path).casefold():
                return False
            if extension != "All formats" and os.path.splitext(path)[1].lower() != extension:
                return False
            seconds = durations.get(path)
            return seconds is None or (
                (minimum is None or seconds >= minimum) and (maximum is None or seconds <= maximum)
            )

        def shown_candidates():
            nonlocal alike_view
            current = self._bloat_review_candidates or ()
            if session_skipped:
                current = tuple(item for item in current if item["path"] not in session_skipped)
            if alike_view is not None:
                shown = tuple(item for item in current if item["path"] in alike_view["paths"])
                if not shown:
                    alike_view = None
            else:
                shown = None
            group = chosen_group()
            words = tuple(search_var.get().casefold().split())
            key = (id(current), len(current), live_types_version, group, words,
                   priority_version, priority_var.get(),
                   advanced_filter, durations_version, hide_favorites_var.get(), show_favorites_var.get(),
                   favorites_filter_version,
                   id(alike_view) if alike_view is not None else None)
            if group_cache.get("shown_key") != key:
                candidates = shown if alike_view is not None else (
                    current if group == all_sounds else
                    tuple(item for item in current if group in groups_for(item))
                )
                group_cache.update(shown_key=key, shown_source=current, shown=tuple(
                    item for item in candidates if (
                        priority_var.get() == clutter_priorities.ALL_PRIORITIES
                        or priority_for(item) == priority_var.get()
                    ) and (not (hide_favorites_var.get() or
                                (collection_review and not show_favorites_var.get()))
                           or os.path.normcase(os.path.abspath(item["path"])) not in hidden_favorites
                    ) and matches_advanced_filters(item) and all(
                        word in (item["path"] + " " + item["reason"] + " " + label_for(item)).casefold()
                        for word in words
                    )
                ))
            return group_cache["shown"]

        search_timer = None

        def search_changed(*_args):
            nonlocal search_timer
            if search_timer is not None:
                window.after_cancel(search_timer)
            search_timer = window.after(200, apply_search)

        def apply_search():
            nonlocal search_timer, page_index
            search_timer = None
            if busy:
                search_timer = window.after(200, apply_search)
                return
            page_index = 0
            fill_page(preserve_view=False)

        def apply_search_from_key(_event=None):
            nonlocal search_timer
            if search_timer is not None:
                window.after_cancel(search_timer)
                search_timer = None
            apply_search()
            return "break"

        search_entry.bind("<Return>", apply_search_from_key)
        search_entry.bind("<KP_Enter>", apply_search_from_key)
        search_var.trace_add("write", search_changed)

        def clear_search():
            nonlocal search_timer
            if search_var.get():
                search_var.set("")
                if search_timer is not None:
                    window.after_cancel(search_timer)
                    search_timer = None

        def change_group(_event=None):
            nonlocal alike_view, page_index
            if busy:
                return
            alike_view = None
            page_index = 0
            fill_page(preserve_view=False)

        def change_similar_group(offset):
            if busy:
                return
            groups = group_cache.get("similar_groups", ())
            if not groups:
                return
            try:
                current = groups.index(chosen_group())
            except ValueError:
                if offset < 0:
                    return
                current = -1
            target = current + offset
            if 0 <= target < len(groups):
                group_var.set(group_cache["labels"][groups[target]])
                change_group()

        def change_group_from_key(offset):
            change_similar_group(offset)
            return "break"

        window.bind("<Alt-Left>", lambda _event: change_group_from_key(-1), add="+")
        window.bind("<Alt-Right>", lambda _event: change_group_from_key(1), add="+")
        group_box.bind("<<ComboboxSelected>>", change_group)

        def live_types_ready(types):
            nonlocal live_types, live_types_version
            if not window.winfo_exists():
                return
            live_types = types
            live_types_version += 1
            previous_status = status.get()
            refresh_groups()
            status.set(previous_status)

        def find_live_types():
            paths = tuple(item["path"] for item in self._bloat_review_candidates or ())
            if not paths:
                return
            found = queue.Queue()
            stop = threading.Event()

            def worker():
                try:
                    found.put(sorter_engine.live_sound_types(paths, cancel=stop.is_set))
                except (InterruptedError, OSError, sorter_engine.sqlite3.Error):
                    found.put(None)

            def poll():
                if not window.winfo_exists():
                    stop.set()
                    return
                try:
                    types = found.get_nowait()
                except queue.Empty:
                    window.after(100, poll)
                    return
                if types:
                    live_types_ready(types)

            if gui_theme.start_background_job(window, worker, cancel=stop.set) is not None:
                window.after(100, poll)

        last_status_prefix = None
        last_rendered_status = None

        def fill_page(status_prefix=None, *, preserve_view=True):
            nonlocal page_index, cached_source, cached_sort, cached_candidates, initial_focus
            nonlocal rendered_page_index, cached_groups, last_status_prefix, last_rendered_status
            nonlocal group_similarity
            last_status_prefix = status_prefix
            if duplicate_review:
                OrganizeTab._retire_bloat_singleton_groups(self)
            all_current = self._bloat_review_candidates or ()
            if duplicate_review:
                for item in sorted(all_current, key=lambda item: item.get("evidence") == "exact"):
                    key = duplicate_group_key(item)
                    group_order.setdefault(key, len(group_order))
                full_counts = Counter(duplicate_group_key(item) for item in all_current)
                groups = {}
                for item in all_current:
                    groups.setdefault(duplicate_group_key(item), []).append(item)
                group_similarity = {}
                for key, members in groups.items():
                    if key[0] != "Near":
                        continue
                    reference = members[0].get("similarity_reference")
                    if (not reference or not any(item["path"] == reference for item in members)
                            or any(item.get("similarity_reference") != reference for item in members)):
                        continue
                    scores = [item.get("similarity_score") for item in members if item["path"] != reference]
                    if scores and all(isinstance(score, (int, float)) and 0 <= score <= 1 for score in scores):
                        group_similarity[key] = min(scores)
                for row, key in group_rows.items():
                    if tree.item(row, "open"):
                        open_groups.add(key)
                    else:
                        open_groups.discard(key)
            refresh_groups()
            current = shown_candidates()
            rendered_page = rendered_page_index
            vertical, horizontal = tree.yview()[0], tree.xview()[0]
            previous_rows = tree.get_children()
            top_item = (
                items_by_id.get(previous_rows[min(
                    round(vertical * len(previous_rows)), len(previous_rows) - 1
                )])
                if previous_rows else None
            )
            top_path = top_item["path"] if top_item else None
            focused_item = items_by_id.get(tree.focus())
            focused_path = focused_item["path"] if focused_item else None
            focused_group = tree.focus() if tree.focus() in group_rows else None
            selected_paths.difference_update(item["path"] for item in items_by_id.values())
            selected_paths.update(
                items_by_id[item_id]["path"]
                for item_id in tree.selection() if item_id in items_by_id
            )
            selected_paths.intersection_update(item["path"] for item in all_current)
            current_sort = (
                sort_mode, sort_reverse,
                frozenset(archive_queue) if sort_mode == "checked" else None,
                frozenset(favorite_queue) if sort_mode == "favorite" else None,
                sound_match_dialog.sound_match.fingerprinted_paths() if sort_mode == "#0" else None,
                priority_version,
                folder_hints_version if sort_mode == "folder_fit" else None,
            )
            if alike_view is not None or current is not cached_source or current_sort != cached_sort:
                if sort_mode == "#0" and duplicate_review:
                    cached_candidates = tuple(sorted(
                        current, key=lambda item: group_order[duplicate_group_key(item)],
                        reverse=sort_reverse,
                    ))
                elif sort_mode == "length":
                    known = [item for item in current if durations.get(item["path"]) is not None]
                    unknown = [item for item in current if durations.get(item["path"]) is None]
                    cached_candidates = tuple(
                        sorted(known, key=lambda item: (durations[item["path"]], item["path"].casefold()),
                               reverse=sort_reverse)
                        + sorted(unknown, key=lambda item: item["path"].casefold())
                    )
                elif sort_mode == "similarity" and duplicate_review:
                    def similarity_sort(item):
                        group = duplicate_group_key(item)
                        score = group_similarity.get(group)
                        return (
                            score is None,
                            0 if score is None else score if sort_reverse else -score,
                            group_order[group],
                        )
                    cached_candidates = tuple(sorted(current, key=similarity_sort))
                elif sort_mode == "#0":
                    # Favorites, then fingerprinted sounds, first (^) or last (v); names stay A-Z.
                    fingerprinted, favorites = current_sort[4], favorites_in_library()
                    sign = 1 if sort_reverse else -1
                    cached_candidates = tuple(sorted(current, key=lambda item: (
                        sign * gui_theme.mark_rank(item["path"], fingerprinted, favorites),
                        os.path.basename(item["path"]).casefold(),
                    )))
                elif sort_mode == "category":
                    key = lambda item: category_rank[category_for(item)]
                elif sort_mode == "priority":
                    refresh_priority_groups()
                    key = lambda item: (
                        clutter_priorities.PRIORITIES.index(priority_for(item)),
                        priority_groups["order"].get(
                            item.get("similar_group"), len(priority_groups["order"]),
                        ),
                        category_rank[category_for(item)],
                        os.path.basename(item["path"]).casefold(),
                    )
                elif sort_mode == "checked":
                    key = lambda item: item["path"] not in archive_queue
                elif sort_mode == "favorite":
                    key = lambda item: item["path"] not in favorite_queue
                elif sort_mode == "filename":
                    key = lambda item: os.path.basename(item["path"]).casefold()
                elif sort_mode == "folder_fit":
                    key = lambda item: (
                        folder_hints.get(os.path.abspath(item["path"]), {}).get("rank", 5),
                        os.path.basename(item["path"]).casefold(), item["path"].casefold(),
                    )
                else:
                    key = lambda item: item[sort_mode].casefold()
                if sort_mode not in ("length", "#0", "similarity"):
                    cached_candidates = tuple(sorted(current, key=key, reverse=sort_reverse))
                if duplicate_review:
                    grouped = {}
                    for item in cached_candidates:
                        grouped.setdefault(duplicate_group_key(item), []).append(item)
                    cached_groups = tuple(tuple(items) for items in grouped.values())
                    cached_candidates = tuple(item for items in cached_groups for item in items)
                cached_source, cached_sort = current, current_sort
            if initial_focus:
                page_index = next(
                    (index // page_size for index, items in enumerate(
                        cached_groups if duplicate_review else ((item,) for item in cached_candidates)
                    ) if any(item["path"] in selected_paths for item in items)), 0
                )
                initial_focus = False
            remaining = len(current)
            page_count = len(cached_groups) if duplicate_review else remaining
            page_index = min(page_index, max(0, (page_count - 1) // page_size))
            preserve_view = preserve_view and rendered_page == page_index
            tree.delete(*tree.get_children())
            items_by_id.clear()
            group_rows.clear()
            start = page_index * page_size
            if duplicate_review:
                sound_start = sum(len(items) for items in cached_groups[:start])
                fingerprinted = (sound_match_dialog.sound_match.fingerprinted_paths()
                                 if cached_groups else frozenset())
                for items in cached_groups[start:start + page_size]:
                    key = duplicate_group_key(items[0])
                    row = f"group:{group_order[key]}"
                    group_rows[row] = key
                    count_label = (f"{len(items):,} of {full_counts[key]:,}"
                                   if len(items) != full_counts[key] else f"{len(items):,}")
                    tree.insert(
                        "", "end", iid=row,
                        text=("Needs attention: no comparison" if key[0] == "Pending" else
                              f"{key[0]} group {group_order[key] + 1} ({count_label} "
                              f"{'copies' if key[0] == 'Exact' else 'sounds'})"),
                        open=key in open_groups or (open_selected_groups and (
                            any(item["path"] in selected_paths for item in items)
                            or chosen_group() == items[0].get("similar_group"))),
                        tags=("group",),
                    )
                    keeper = getattr(self, "_bloat_duplicate_keepers", {}).get(items[0]["path"])
                    reference = items[0].get("similarity_reference") if key in group_similarity else None
                    tree.set(row, "filename", (
                        f"Keep: {os.path.basename(keeper)}" if keeper else
                        f"Reference: {os.path.basename(reference)}" if reference else
                        os.path.basename(items[0]["path"])
                    ))
                    score = group_similarity.get(key)
                    tree.set(row, "similarity", (
                        f"{score:.1%} min" if score is not None else
                        "Exact" if key[0] == "Exact" else "—"
                    ))
                    tree.set(row, "priority", priority_for(items[0]))
                    if keeper:
                        tree.set(row, "path", keeper)
                        tree.set(row, "folder_fit", folder_hints.get(os.path.abspath(keeper), {}).get("label", "Not checked"))
                    add_candidates(items, sound_start, row, fingerprinted)
                    sound_start += len(items)
            else:
                add_candidates(cached_candidates[start:start + page_size], start)
            rendered_page_index = page_index
            tree.selection_set(tuple(
                item_id for item_id, item in items_by_id.items()
                if item["path"] in selected_paths
            ))
            if not preserve_view:
                tree.yview_moveto(0)
            for item_id, item in items_by_id.items():
                if item["path"] == focused_path:
                    tree.focus(item_id)
                    if not preserve_view:
                        tree.see(item_id)
                    break
            else:
                if focused_group and tree.exists(focused_group):
                    tree.focus(focused_group)
                visible_selection = tree.selection()
                if visible_selection:
                    tree.focus(visible_selection[0])
                    if not preserve_view:
                        tree.see(visible_selection[0])
            if preserve_view:
                current_rows = tree.get_children()
                for index, item_id in enumerate(current_rows):
                    if item_id in items_by_id and items_by_id[item_id]["path"] == top_path:
                        vertical = index / len(current_rows)
                        break
                tree.yview_moveto(vertical)
                tree.xview_moveto(horizontal)
            for column, title in column_titles.items():
                tree.heading(
                    column,
                    text=(f"{title} {'v' if sort_reverse else '^'}"
                          if column == sort_mode else f"{title} <>"),
                )
            if duplicate_review:
                tree.heading("#0", text="Group " + (
                    ("v" if sort_reverse else "^") if sort_mode == "#0" else "<>"
                ))
            else:
                gui_theme.fingerprint_heading(tree, sort_reverse if sort_mode == "#0" else None)
            if alike_view is not None and not status_prefix:
                status_prefix = (
                    f"Showing sounds like {alike_view['name']}. "
                    "Use Show all sounds to go back to the full list; matches you didn't mark are cleared."
                )
            detail = (
                f"{start + 1 if remaining else 0:,}–"
                f"{min(start + page_size, remaining):,} of {remaining:,}; "
                f"{len(favorite_queue):,} favorite; {len(archive_queue):,} marked for quarantine."
            )
            if duplicate_review:
                detail = (
                    f"Groups {start + 1 if page_count else 0:,}–"
                    f"{min(start + page_size, page_count):,} of {page_count:,}; "
                    f"{len(items_by_id):,} of {remaining:,} sounds on this page; "
                    f"{len(favorite_queue):,} favorite; {len(archive_queue):,} marked for quarantine."
                )
            if advanced_filter[2:] != (None, None):
                unknown = sum(durations.get(item["path"]) is None for item in current)
                if unknown:
                    detail += f" {unknown:,} sound(s) with unknown lengths remain visible."
            status.set(f"{status_prefix} {detail}" if status_prefix else detail)
            last_rendered_status = status.get()
            update_action_buttons()
            start_folder_hints()

        def sort_by(mode):
            nonlocal sort_mode, sort_reverse, page_index
            if busy:
                return
            sort_reverse = not sort_reverse if sort_mode == mode else False
            sort_mode = mode
            page_index = 0
            fill_page(preserve_view=False)

        for column in column_titles:
            tree.heading(column, command=lambda column=column: sort_by(column))
        tree.heading("#0", command=lambda: sort_by("#0"))
        status_label = tk.Label(
            window, textvariable=status, bg=theme["bg_dark"], fg=theme["fg_muted"],
            anchor="w", justify="left",
        )
        status_label.bind(
            "<Configure>", lambda event: status_label.configure(wraplength=max(1, event.width)),
        )
        folder_hint_frame = tk.Frame(window, bg=theme["bg_dark"])
        folder_hint_text = tk.StringVar(window, value=folder_hint_summary)
        folder_hint_label = tk.Label(
            folder_hint_frame, textvariable=folder_hint_text, bg=theme["bg_dark"],
            fg=theme["fg_light"], anchor="w", justify="left",
        )
        folder_hint_label.pack(side="left", fill="x", expand=True)
        folder_hint_label.bind(
            "<Configure>", lambda event: folder_hint_label.configure(wraplength=max(1, event.width)),
        )
        folder_hint_progress = ttk.Progressbar(
            folder_hint_frame, mode="indeterminate", length=60,
            style=gui_theme.green_progress_style(window),
        )

        def stop_folder_hints():
            folder_hint_stop.set()
            folder_hint_text.set("Stopping folder check; the current tag read finishes first.")
            folder_hint_stop_button.configure(state="disabled")

        folder_hint_stop_button = tk.Button(
            folder_hint_frame, text="Stop folder check", command=stop_folder_hints,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"), padx=7,
        )

        def update_folder_hint_text():
            if not duplicate_review:
                return
            ids = selected_ids()
            hint = (folder_hints.get(os.path.abspath(items_by_id[ids[0]]["path"]))
                    if len(ids) == 1 else None)
            folder_hint_text.set(
                f"{hint['label']}: {hint['detail']}" if hint else folder_hint_summary
            )

        def update_folder_hint_cells():
            for item_id, item in items_by_id.items():
                tree.set(item_id, "folder_fit", folder_hints.get(
                    os.path.abspath(item["path"]), {},
                ).get("label", "Not checked"))
            for row, key in group_rows.items():
                if key[0] == "Exact":
                    tree.set(row, "folder_fit", folder_hints.get(
                        os.path.abspath(key[1]), {},
                    ).get("label", "Not checked"))
            update_folder_hint_text()

        def start_folder_hints(*, force=False):
            nonlocal folder_hint_generation, folder_hint_signature, folder_hint_stop
            nonlocal folder_hint_summary, folder_hints_version
            nonlocal folder_hint_refresh_pending, folder_hint_timer
            if not duplicate_review:
                return
            if busy:
                if force:
                    if folder_hint_timer is not None:
                        window.after_cancel(folder_hint_timer)
                        folder_hint_timer = None
                    folder_hint_refresh_pending = True
                    folder_hint_generation += 1
                    folder_hint_stop.set()
                    folder_hints.clear()
                    folder_hints_version += 1
                    folder_hint_summary = "Folder hints will refresh after the current action finishes."
                    folder_hint_progress.stop()
                    folder_hint_progress.pack_forget()
                    folder_hint_stop_button.pack_forget()
                    update_folder_hint_cells()
                return
            force = force or folder_hint_refresh_pending
            folder_hint_refresh_pending = False
            candidates = tuple(self._bloat_review_candidates or ())
            signature = tuple(
                (item["path"], item.get("size"), item.get("modified_ns"), item.get("verification_pending"))
                for item in candidates
            )
            if signature == folder_hint_signature and not force:
                return
            folder_hint_signature = signature
            if folder_hint_timer is not None:
                window.after_cancel(folder_hint_timer)
                folder_hint_timer = None
            folder_hint_stop.set()
            folder_hint_stop = threading.Event()
            stop = folder_hint_stop
            folder_hint_generation += 1
            generation = folder_hint_generation
            folder_hints.clear()
            folder_hints_version += 1
            folder_hint_summary = "Checking duplicate folders…"
            update_folder_hint_cells()
            groups = {}
            for item in candidates:
                groups.setdefault(duplicate_group_key(item), []).append(item)
            for key, members in groups.items():
                if key[0] == "Exact" and key[1] not in {item["path"] for item in members}:
                    members.append({"path": key[1]})
            events = queue.Queue()

            def work():
                try:
                    result = sound_match_dialog.sound_match.duplicate_folder_hints(
                        groups.values(), library_root, cancel=stop.is_set,
                        progress=lambda done, total, phase, hints: events.put(
                            ("progress", (done, total, phase, hints))),
                    )
                except sound_match_dialog.sound_match.Cancelled:
                    events.put(("stopped", None))
                except (OSError, ValueError, sqlite3.Error) as error:
                    events.put(("error", str(error)))
                else:
                    events.put(("done", result))

            def poll():
                nonlocal folder_hint_summary, folder_hints_version, folder_hint_timer
                folder_hint_timer = None
                if not window.winfo_exists() or generation != folder_hint_generation:
                    stop.set()
                    return
                changed, finished = False, False
                while True:
                    try:
                        kind, value = events.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "progress":
                        done, total, phase, hints = value
                        folder_hint_summary = f"{phase}: {done:,} of {total:,} sounds checked."
                        if hints:
                            folder_hints.update(hints)
                            changed = True
                    else:
                        finished = True
                        if kind == "done":
                            folder_hints.update(value)
                            changed = True
                            unavailable = sum(hint["label"] == "Cannot check" for hint in folder_hints.values())
                            folder_hint_summary = (
                                f"Folder check complete. {unavailable:,} sound(s) could not be checked. "
                                "Select a sound for the reason; "
                                "near matches are not confirmed copies."
                            )
                        elif kind == "stopped":
                            folder_hint_summary = (
                                "Folder check stopped. Finished hints remain; unchecked sounds have no recommendation."
                            )
                        else:
                            folder_hint_summary = f"Folder check failed: {value}. Finished hints remain."
                if changed:
                    folder_hints_version += 1
                    if sort_mode == "folder_fit":
                        fill_page()
                update_folder_hint_cells()
                if finished:
                    folder_hint_progress.stop()
                    folder_hint_progress.pack_forget()
                    folder_hint_stop_button.pack_forget()
                else:
                    folder_hint_timer = window.after(100, poll)

            folder_hint_stop_button.configure(state="normal")
            folder_hint_stop_button.pack(side="right", padx=(6, 0))
            folder_hint_progress.pack(side="right", padx=(6, 0))
            folder_hint_progress.start()
            if gui_theme.start_background_job(window, work, cancel=stop.set) is None:
                folder_hint_progress.stop()
                folder_hint_progress.pack_forget()
                folder_hint_stop_button.pack_forget()
                folder_hint_summary = "Folder check could not start. No folder recommendation was made."
                update_folder_hint_text()
            else:
                folder_hint_timer = window.after(100, poll)
        playback_frame = tk.Frame(window, bg=theme["bg_dark"])
        waveform_row = tk.Frame(window, bg=theme["bg_dark"])
        def seek_waveform(path, seconds):
            nonlocal preview_is_stoppable
            if busy:
                status.set("Wait until the current action finishes before playing a sound.")
                return
            try:
                audio_preview.seek(path, seconds)
            except (OSError, ValueError) as error:
                preview_is_stoppable = False
                stop_button.configure(state="disabled")
                status.set(f"Could not play from that point: {error}")
            else:
                preview_is_stoppable = True
                stop_button.configure(state="normal")
                status.set(f"Playing from {format_duration(seconds)}; use Stop to end the preview.")

        waveform = WaveformPreview(waveform_row, on_seek=seek_waveform)
        def play_original(path):
            nonlocal preview_is_stoppable
            if busy:
                status.set("Wait until the current action finishes before playing a sound.")
                return
            auto_play.update((), False)
            try:
                external = audio_preview.play(path)
            except (OSError, ValueError) as error:
                preview_is_stoppable = False
                stop_button.configure(state="disabled")
                messagebox.showerror("Play original", str(error), parent=window)
                return
            preview_is_stoppable = not external
            stop_button.configure(state="normal" if preview_is_stoppable else "disabled")
            status.set(
                "Playback opened in your default player; stop it there." if external else
                f"Playing original: {os.path.basename(path)}; use Stop to end the preview."
            )

        def seek_original(path, seconds):
            auto_play.update((), False)
            seek_waveform(path, seconds)

        original_preview = OriginalSoundPreview(
            window, on_play=play_original, on_seek=seek_original,
        )
        page_frame = tk.Frame(playback_frame, bg=theme["bg_dark"])
        action_frame = tk.Frame(window, bg=theme["bg_dark"])
        placement_frame = tk.Frame(window, bg=theme["bg_dark"])
        archive_frame = tk.Frame(window, bg=theme["bg_dark"])
        buttons = []
        buttons.append(favorite_switch_button)
        if switch_button is not None:
            buttons.append(switch_button)
        if collection_switch_button is not None:
            buttons.append(collection_switch_button)
        buttons.append(original_preview.play_button)
        buttons.extend((previous_group_button, next_group_button))
        preview_is_stoppable = False
        busy = False
        model_refresh_pending = False
        buttons.append(priorities_button)
        buttons.extend((advanced_button, *advanced_buttons))
        if hide_favorites_button is not None:
            buttons.append(hide_favorites_button)

        def set_controls_enabled(enabled):
            nonlocal busy, model_refresh_pending
            busy = not enabled
            search_entry.configure(state="normal" if enabled else "disabled")
            for entry in advanced_entries:
                entry.configure(state="normal" if enabled else "disabled")
            format_box.configure(state="readonly" if enabled else "disabled")
            priority_box.configure(state="readonly" if enabled else "disabled")
            priorities_button.configure(bg=theme["btn_primary"] if enabled else theme["btn_secondary"])
            for button in buttons:
                button.configure(
                    state="normal" if enabled else "disabled",
                )
            update_action_buttons()
            if enabled:
                stop_button.configure(
                    state="normal" if preview_is_stoppable else "disabled",
                )
                if model_refresh_pending:
                    model_refresh_pending = False
                    window.after_idle(lambda: refresh_model(None))

        def finish_priorities():
            nonlocal priority_editor
            priority_editor.destroy()
            priority_editor = None
            window.title("Review duplicates" if duplicate_review else
                         "Review a folder" if collection_review else "Review possible clutter")
            instructions.pack(fill="x", padx=16, pady=(2, 0))
            filters.pack(fill="x", padx=16, pady=(0, 4))
            search_frame.pack(fill="x", padx=16)
            if group_controls is not None:
                group_controls.pack(fill="x", padx=16, pady=(2, 0))
            if advanced_open:
                advanced_frame.pack(fill="x", padx=16, pady=(4, 0))
            priority_frame.pack(fill="x", padx=16, pady=(4, 4))
            archive_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 4))
            placement_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
            action_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
            status_label.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
            waveform_row.pack(side="bottom", fill="x", padx=16)
            playback_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
            frame.pack(fill="both", expand=True, padx=16)
            set_controls_enabled(True)
            fill_page("Review priorities only affect order and filters; all marks are unchanged.")

        def save_priorities(settings, expected):
            nonlocal priorities, priority_version, sort_mode, sort_reverse, page_index
            lease = gui_theme.claim_library_job(window, "Save review priorities")
            if lease is None:
                return
            try:
                priorities = sorter_engine.save_clutter_review_priorities(settings, expected=expected)
            except (OSError, ValueError) as error:
                priority_editor.status.set(f"Could not save priorities: {error}")
                return
            finally:
                lease.release()
            priority_cache.clear()
            priority_version += 1
            sort_mode = "priority"
            sort_reverse = False
            page_index = 0
            finish_priorities()

        def open_priorities():
            nonlocal priorities, priority_version, priority_editor, preview_is_stoppable
            if busy:
                return
            try:
                priorities = sorter_engine.load_clutter_review_priorities()
            except (OSError, ValueError) as error:
                status.set(f"Could not load review priorities: {error}")
                return
            priority_cache.clear()
            priority_version += 1
            folders = clutter_priorities.folder_choices(
                priorities, sorter_engine.DRUM_KEYWORDS.values(), sorter_engine.LOOP_ROLE_CATEGORIES,
                (item["path"] for item in self._bloat_review_candidates or ()), library_root, loop_layout,
            )
            audio_preview.stop()
            preview_is_stoppable = False
            set_controls_enabled(False)
            for row in (instructions, filters, search_frame, advanced_frame, priority_frame, playback_frame, waveform_row,
                        action_frame, placement_frame, archive_frame, status_label):
                row.pack_forget()
            if group_controls is not None:
                group_controls.pack_forget()
            frame.pack_forget()
            priority_editor = clutter_priorities.PriorityEditor(
                window, priorities, folders, on_save=save_priorities, on_cancel=finish_priorities,
            )
            priority_editor.pack(fill="both", expand=True, padx=16, pady=4)
            window.title("Review priorities")
            status.set("Editing review priorities. Nothing has been marked or moved.")

        def update_group_navigation():
            groups = group_cache.get("similar_groups", ())
            if not groups:
                group_navigation_frame.pack_forget()
                group_position_label.configure(text="")
                previous_group_button.configure(state="disabled")
                next_group_button.configure(state="disabled")
                return
            if not group_navigation_frame.winfo_manager():
                group_navigation_frame.pack(
                    side="right", padx=(4, 0), before=duration_check.frame,
                )
            try:
                current = groups.index(chosen_group())
            except ValueError:
                group_position_label.configure(text=f"{len(groups):,} similar groups")
                previous_group_button.configure(state="disabled")
                next_group_button.configure(state="disabled" if busy else "normal")
                return
            group_position_label.configure(text=f"Group {current + 1:,} of {len(groups):,}")
            previous_group_button.configure(
                state="normal" if current > 0 and not busy else "disabled",
            )
            next_group_button.configure(
                state="normal" if current + 1 < len(groups) and not busy else "disabled",
            )

        def update_action_buttons():
            sound_match_dialog.update_find_alike_button(
                alike_button, selected_ids(), busy,
            )
            refresh_button.configure(
                state="normal" if (not busy or refresh_pending)
                and not (refresh_pending and refresh_cancel.is_set()) else "disabled",
            )
            if duplicate_review:
                select_all_button.configure(state="normal" if tree.get_children() and not busy else "disabled")
            for button in placement_buttons:
                button.configure(state="normal" if selected_ids() and not busy else "disabled")
            for row in group_rows:
                items = [items_by_id[child] for child in tree.get_children(row)]
                for column, choices in (("favorite", favorite_queue), ("checked", archive_queue)):
                    count = sum(item["path"] in choices for item in items)
                    tree.set(row, column, f"{count:,} marked" if count else "")
            archive_button.configure(
                state="normal" if (archive_queue or favorite_queue) and not busy else "disabled",
                bg=theme["btn_primary"] if (archive_queue or favorite_queue) and not busy else theme["btn_secondary"],
                disabledforeground=theme["fg_muted"],
            )
            shown_count = len(cached_groups) if duplicate_review else len(shown_candidates())
            show_paging = shown_count > page_size
            if show_paging and not page_frame.winfo_manager():
                page_frame.pack(side="left", before=show_all_button) if show_all_button.winfo_manager() \
                    else page_frame.pack(side="left")
            elif not show_paging:
                page_frame.pack_forget()
            if alike_view is not None and not show_all_button.winfo_manager():
                show_all_button.pack(side="left", padx=(0, 6))
            elif alike_view is None:
                show_all_button.pack_forget()
            if alike_view is not None:
                original_preview.set_path(alike_view["example"])
                if not original_preview.winfo_manager():
                    original_preview.pack(fill="x", padx=16, pady=(0, 4), before=frame)
            else:
                original_preview.pack_forget()
                original_preview.set_path(None)
            previous_button.configure(state="normal" if page_index > 0 and not busy else "disabled")
            next_button.configure(
                state="normal" if (page_index + 1) * page_size < shown_count
                and not busy else "disabled"
            )
            update_group_navigation()

        def selected_ids():
            return [
                item_id
                for item_id in tree.selection()
                if item_id in items_by_id
            ]

        def refresh_checked_sort():
            if sort_mode not in ("checked", "favorite"):
                return
            selected_paths = {items_by_id[item_id]["path"] for item_id in selected_ids()}
            fill_page()
            tree.selection_set(tuple(
                item_id for item_id, item in items_by_id.items()
                if item["path"] in selected_paths
            ))

        def check_selected(checked):
            item_ids = selected_ids()
            if not item_ids:
                status.set("Select one or more sounds first.")
                return
            if collection_review and not favorites_verified:
                status.set("Favorites could not be verified. Refresh before marking sounds.")
                return
            eligible = [item_id for item_id in item_ids if not collection_review or
                        os.path.normcase(os.path.abspath(items_by_id[item_id]["path"])) not in hidden_favorites]
            for item_id in eligible:
                item = items_by_id[item_id]
                if checked:
                    archive_queue[item["path"]] = item
                    favorite_queue.pop(item["path"], None)
                else:
                    archive_queue.pop(item["path"], None)
                tree.set(item_id, "checked", "[x]" if checked else "[ ]")
                tree.set(item_id, "favorite", "[x]" if item["path"] in favorite_queue else "[ ]")
            sync_favorite_review((items_by_id[item_id]["path"] for item_id in eligible),
                                 "clutter" if checked else None)
            refresh_checked_sort()
            update_action_buttons()
            status.set(f"{len(archive_queue):,} sound(s) marked for quarantine."
                       + (" Existing Favorites stay protected." if len(eligible) != len(item_ids) else ""))

        def exclude_automatic(paths):
            keys = {os.path.normcase(os.path.abspath(path)) for path in paths}
            self._bloat_candidate_paths = tuple(
                path for path in (self._bloat_candidate_paths or ())
                if os.path.normcase(os.path.abspath(path)) not in keys
            )

        def toggle_selected_checks():
            item_ids = selected_ids()
            if not item_ids:
                status.set("Select one or more sounds first.")
                return
            eligible = [item_id for item_id in item_ids if not collection_review or
                        os.path.normcase(os.path.abspath(items_by_id[item_id]["path"])) not in hidden_favorites]
            check_selected(not all(
                items_by_id[item_id]["path"] in archive_queue for item_id in eligible
            ))

        def toggle_checkbox(event):
            if busy or tree.identify_region(event.x, event.y) != "cell":
                return
            column = tree.identify_column(event.x)
            if column not in ("#1", "#2"):
                return
            item_id = tree.identify_row(event.y)
            if item_id in items_by_id:
                item = items_by_id[item_id]
                if collection_review and (not favorites_verified or
                        os.path.normcase(os.path.abspath(item["path"])) in hidden_favorites):
                    status.set("Existing Favorites stay protected." if favorites_verified else
                               "Favorites could not be verified. Refresh before marking sounds.")
                    return "break"
                selected_queue = favorite_queue if column == "#1" else archive_queue
                other_queue = archive_queue if column == "#1" else favorite_queue
                if item["path"] in selected_queue:
                    selected_queue.pop(item["path"])
                else:
                    selected_queue[item["path"]] = item
                    other_queue.pop(item["path"], None)
                    if column == "#1":
                        exclude_automatic((item["path"],))
                tree.set(item_id, "checked", "[x]" if item["path"] in archive_queue else "[ ]")
                tree.set(item_id, "favorite", "[x]" if item["path"] in favorite_queue else "[ ]")
                sync_favorite_review((item["path"],), (
                    "favorite" if item["path"] in favorite_queue else
                    "clutter" if item["path"] in archive_queue else None
                ))
                refresh_checked_sort()
                update_action_buttons()
                status.set(f"{len(favorite_queue):,} favorite; {len(archive_queue):,} marked for quarantine.")
            return "break"

        tree.bind("<Button-1>", toggle_checkbox)

        def sync_favorite_review(paths, choice):
            if other_review is not None and other_review.window.winfo_exists():
                other_review.sync_review_choices(paths, choice)

        def toggle_keyboard_checks(_event):
            if not busy:
                toggle_selected_checks()
            return "break"

        tree.bind("<space>", toggle_keyboard_checks)
        def select_expanded_sounds():
            if not busy:
                tree.selection_set(tuple(
                    row for row in items_by_id if tree.item(tree.parent(row), "open")
                ))

        select_page = (gui_theme.bind_select_all(tree, select_expanded_sounds) if duplicate_review else
                       gui_theme.bind_page_select_all(tree, lambda: not busy))
        if duplicate_review:
            group_controls = tk.Frame(window, bg=theme["bg_dark"])
            group_controls.pack(fill="x", padx=16, pady=(2, 0), after=search_frame)

        def set_group_expansion(expanded):
            nonlocal open_selected_groups
            if busy:
                return
            open_selected_groups = expanded
            open_groups.clear()
            if expanded:
                open_groups.update(
                    duplicate_group_key(item) for item in self._bloat_review_candidates or ()
                )
            for row in group_rows:
                tree.item(row, open=expanded)
            status.set(
                "Expanded all groups, including other pages. Marks and selections are unchanged."
                if expanded else
                "Collapsed all groups. Marks and selections are unchanged."
            )

        if duplicate_review:
            for label, expanded in (("Expand all", True), ("Collapse all", False)):
                button = tk.Button(
                    group_controls, text=label,
                    command=lambda expanded=expanded: set_group_expansion(expanded),
                    bg=theme["btn_secondary"], fg=theme["fg_light"],
                    activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                    disabledforeground=theme["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"), padx=10,
                )
                button.pack(side="left", padx=(0, 6))
                buttons.append(button)
        if duplicate_review:
            select_all_button = tk.Button(
                group_controls, text="Select expanded sounds", command=select_page,
                bg=theme["btn_secondary"], fg=theme["fg_light"],
                activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"), padx=10,
            )
            select_all_button.pack(side="left", padx=6)
            buttons.append(select_all_button)

        def start_keyboard_selection(_event):
            if busy:
                return "break"
            if not tree.focus():
                children = tree.get_children()
                if children:
                    tree.focus(children[0])
                    tree.selection_set(children[0])
                    tree.see(children[0])
                return "break"

        tree.bind("<Down>", start_keyboard_selection)
        tree.bind("<Up>", start_keyboard_selection)

        def change_page(offset):
            nonlocal page_index
            total = len(cached_groups) if duplicate_review else len(shown_candidates())
            page_index = max(0, min(page_index + offset, max(0, (total - 1) // page_size)))
            fill_page(preserve_view=False)

        def play_selected_sound():
            nonlocal preview_is_stoppable
            item_ids = selected_ids()
            if len(item_ids) != 1:
                status.set("Select exactly one sound to audition.")
                return
            path = items_by_id[item_ids[0]]["path"]
            try:
                uses_default_player = audio_preview.play(path)
            except (OSError, ValueError) as error:
                messagebox.showerror("Play sound", str(error), parent=window)
                return
            preview_is_stoppable = not uses_default_player
            if uses_default_player:
                stop_button.configure(state="disabled")
                status.set(
                    f"Opened {os.path.basename(path)} in the default player; "
                    "stop it there when finished."
                )
            else:
                stop_button.configure(state="normal")
                status.set(
                    f"Playing {os.path.basename(path)}; use Stop to end the preview."
                )

        def find_sounds_alike():
            item_ids = selected_ids()
            if busy or len(item_ids) != 1:
                status.set("Select one sound to find sounds like it.")
                return
            example = items_by_id[item_ids[0]]["path"]
            audio_preview.stop()

            def done(matches, error):
                nonlocal initial_focus, quiet_selection, alike_view, page_index
                alike_progress.stop()
                alike_progress.pack_forget()
                set_controls_enabled(True)
                if error is not None:
                    status.set("Couldn't find sounds like this.")
                    messagebox.showerror(
                        "Find similar samples", f"Couldn't analyze this sound's audio: {error}",
                        parent=window,
                    )
                    return
                try:
                    self._drop_unmarked_sound_alike_items(keep=(example,))
                    added = self._add_sound_alike_review_items(example, matches)
                except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                    status.set("Couldn't add sounds like this.")
                    messagebox.showerror("Find similar samples", str(error), parent=window)
                    return
                if not added:
                    alike_view = None
                    fill_page(
                        f"No other fingerprinted sounds match {os.path.basename(example)} "
                        "that aren't already in this list.",
                        preserve_view=False,
                    )
                    return
                selected_paths.clear()
                tree.selection_remove(tree.selection())
                clear_search()
                alike_view = {
                    "name": os.path.basename(example),
                    "example": example,
                    "paths": frozenset(item["path"] for item in added),
                }
                page_index = 0
                durations_paths = tuple(item["path"] for item in self._bloat_review_candidates or ())
                duration_check.start(lambda paths=durations_paths: paths)
                fill_page(
                    f"Showing {len(added):,} sound(s) like {os.path.basename(example)}, "
                    "added as \u201cSounds alike\u201d. Nothing is marked; listen, then mark "
                    "Favorite or mark for quarantine. Show all sounds returns to the full list and clears "
                    "matches you didn't mark.",
                    preserve_view=False,
                )
                quiet_selection = tuple(selected_ids())

            replaced = self._unmarked_sound_alike_paths(keep=(example,))
            if sound_match_dialog.find_alike(
                window, example, done,
                exclude=[item["path"] for item in self._bloat_review_candidates or ()
                         if item["path"] not in replaced],
            ):
                set_controls_enabled(False)
                alike_progress.pack(side="left", padx=(6, 0))
                alike_progress.start(12)
                status.set(f"Finding sounds like {os.path.basename(example)}…")

        def show_all_sounds():
            nonlocal alike_view, initial_focus, quiet_selection
            example = alike_view["example"] if alike_view else None
            alike_view = None
            group_var.set(all_sounds)
            priority_var.set(clutter_priorities.ALL_PRIORITIES)
            clear_search()
            selected_paths.update(
                items_by_id[item_id]["path"] for item_id in tree.selection() if item_id in items_by_id
            )
            removed = self._drop_unmarked_sound_alike_items()
            selected_paths.intersection_update(
                item["path"] for item in self._bloat_review_candidates or ()
            )
            if not selected_paths and example:
                selected_paths.add(example)
            initial_focus = bool(selected_paths)
            kept = sum(bool(item.get("sound_alike")) for item in self._bloat_review_candidates or ())
            message = " ".join(part for part in (
                f"Cleared {removed:,} sound-alike match(es) you didn't mark." if removed else "",
                f"{kept:,} marked sound-alike match(es) stay listed." if kept else "",
            ) if part)
            fill_page(message or None, preserve_view=False)
            # Keep the selection without replaying it, so the cleared count stays readable.
            quiet_selection = tuple(selected_ids())

        def stop_preview():
            nonlocal preview_is_stoppable
            audio_preview.stop()
            preview_is_stoppable = False
            stop_button.configure(state="disabled")
            status.set("Preview stopped.")

        def double_click_sound(event):
            if tree.identify_row(event.y) in group_rows:
                return
            if tree.identify_column(event.x) not in ("#1", "#2"):
                play_selected_sound()
            return "break"

        tree.bind("<Double-1>", double_click_sound)

        def group_closed(_event):
            row = tree.focus()
            if row in group_rows:
                tree.selection_remove(tree.get_children(row))
                update_action_buttons()

        if duplicate_review:
            tree.bind("<<TreeviewClose>>", group_closed)

        def autoplay_selection(_event=None):
            nonlocal preview_is_stoppable
            if busy:
                return
            paths = tuple(items_by_id[item_id]["path"] for item_id in selected_ids())
            try:
                path = auto_play.update(paths, True)
            except (OSError, ValueError) as error:
                preview_is_stoppable = False
                stop_button.configure(state="disabled")
                status.set(autoplay_error_message(error))
                return
            if len(paths) != 1:
                if preview_is_stoppable:
                    audio_preview.stop()
                preview_is_stoppable = False
                stop_button.configure(state="disabled")
            elif path:
                preview_is_stoppable = True
                stop_button.configure(state="normal")
                status.set(f"Playing {os.path.basename(path)}. Click the waveform to jump; use Stop to end playback.")

        quiet_selection = None

        def review_selection(event):
            nonlocal quiet_selection
            update_action_buttons()
            waveform.select(tuple(items_by_id[item_id]["path"] for item_id in selected_ids()))
            update_folder_hint_text()
            if quiet_selection is not None and tuple(selected_ids()) == quiet_selection:
                return
            quiet_selection = None
            autoplay_selection(event)

        tree.bind("<<TreeviewSelect>>", review_selection)

        def mark_favorite():
            item_ids = selected_ids()
            if not item_ids:
                status.set("Select one or more items first.")
                return
            if collection_review and not favorites_verified:
                status.set("Favorites could not be verified. Refresh before marking sounds.")
                return
            eligible = [item_id for item_id in item_ids if not collection_review or
                        os.path.normcase(os.path.abspath(items_by_id[item_id]["path"])) not in hidden_favorites]
            mark = bool(eligible) and not all(items_by_id[item_id]["path"] in favorite_queue for item_id in eligible)
            for item_id in eligible:
                item = items_by_id[item_id]
                if mark:
                    favorite_queue[item["path"]] = item
                    archive_queue.pop(item["path"], None)
                else:
                    favorite_queue.pop(item["path"], None)
                tree.set(item_id, "favorite", "[x]" if mark else "[ ]")
                tree.set(item_id, "checked", "[x]" if item["path"] in archive_queue else "[ ]")
            if mark:
                exclude_automatic(items_by_id[item_id]["path"] for item_id in eligible)
            sync_favorite_review((items_by_id[item_id]["path"] for item_id in eligible),
                                 "favorite" if mark else None)
            refresh_checked_sort()
            update_action_buttons()
            status.set(f"{len(favorite_queue):,} favorite; {len(archive_queue):,} marked for quarantine."
                       + (" Existing Favorites stay protected." if len(eligible) != len(item_ids) else ""))

        def favorite_selected():
            paths = tuple(favorite_queue)
            if not paths:
                status.set("Mark one or more sounds as Favorite first.")
                return
            if not ask_confirm(
                window, "Add to Live Favorites",
                f"Add {len(paths):,} marked sound(s) to Live's red Favorites? "
                "Close Live first. These sounds will leave the archive list"
                + (" and remain available when Favorites are shown." if collection_review else " and this review."),
                "Add to Favorites",
            ):
                return
            lease = gui_theme.claim_library_job(window, "Favorite sounds")
            if lease is None:
                return
            result_queue = queue.Queue()
            set_controls_enabled(False)
            status.set(f"Adding {len(paths):,} sound(s) to Live Favorites. Saving cannot be stopped…")

            def work():
                reported = False
                try:
                    try:
                        sorter_engine.bulk_update_asset_tags(paths, "favorite")
                    except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                        result_queue.put(error)
                    else:
                        result_queue.put(None)
                    reported = True
                finally:
                    if not reported:
                        result_queue.put(RuntimeError(
                            f"Unexpected Favorites update error: {sys.exc_info()[1]}"
                        ))

            try:
                thread = gui_theme.start_background_job(window, work, lease=lease)
            except RuntimeError as error:
                set_controls_enabled(True)
                status.set("Could not start adding Favorites.")
                messagebox.showerror("Clutter review", str(error), parent=window)
                return
            if thread is None:
                set_controls_enabled(True)
                status.set("The application is closing; no Favorites update was started.")
                return

            def finish_save():
                nonlocal preview_is_stoppable
                try:
                    error = result_queue.get_nowait()
                except queue.Empty:
                    window.after(30, finish_save)
                    return
                set_controls_enabled(True)
                if error is not None:
                    OrganizeTab._flag_bloat_unverified_paths(self, paths)
                    self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
                    status.set("Favorites update may be incomplete; review these sounds before archiving.")
                    messagebox.showerror(
                        "Clutter review",
                        f"Favorites may have changed even though the update did not finish. "
                        f"Check them in Live and rescan before archiving.\n\n{error}",
                        parent=window,
                    )
                    return
                audio_preview.stop()
                preview_is_stoppable = False
                stop_button.configure(state="disabled")
                removed_paths = set(paths)
                following = next_after(removed_paths)
                apply_favorites(removed_paths)
                update_action_buttons()
                self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
                if on_favorited is not None:
                    on_favorited(paths)
                elif other_review is not None and other_review.window.winfo_exists():
                    other_review._remove_favorited(paths)
                fill_and_continue(
                    f"Added {len(removed_paths):,} sound(s) to Live Favorites. "
                    "Reopen Live and allow time for its display to update.",
                    following,
                )

            window.after(30, finish_save)

        def review_key(path):
            return os.path.normcase(os.path.normpath(os.path.abspath(path)))

        def next_after(paths):
            """The nearest row left in the shown list once `paths` are done, so review continues there."""
            done = {review_key(path) for path in paths}
            rows = [item["path"] for item in cached_candidates]
            positions = [index for index, path in enumerate(rows) if review_key(path) in done]
            if not positions:
                return None
            after = [path for path in rows[positions[0]:] if review_key(path) not in done]
            before = [path for path in rows[:positions[0]] if review_key(path) not in done]
            return after[0] if after else (before[-1] if before else None)

        def fill_and_continue(message, following):
            """Refresh the list, keeping the chosen group and selecting the next sound without playing it."""
            nonlocal initial_focus, quiet_selection
            if following is None or not any(item["path"] == following for item in shown_candidates()):
                fill_page(message)
                return
            selected_paths.clear()
            selected_paths.add(following)
            # fill_page reads the shown page's selection from the tree, so select the row there too.
            tree.selection_set(tuple(
                item_id for item_id, item in items_by_id.items() if item["path"] == following
            ))
            initial_focus = True
            fill_page(f"{message} Next: {os.path.basename(following)}.", preserve_view=False)
            for item_id, item in items_by_id.items():
                if item["path"] == following:
                    tree.focus(item_id)
                    tree.see(item_id)
                    break
            quiet_selection = tuple(selected_ids())

        def finish_archive(moved_paths, status_message):
            moved_keys = OrganizeTab._remove_bloat_moved_paths(self, moved_paths, across_views=True)
            if not window.winfo_exists():
                return

            path_key = review_key
            following = next_after(moved_paths) if moved_paths else None
            for path in tuple(archive_queue):
                if path_key(path) in moved_keys:
                    archive_queue.pop(path, None)
            for path in tuple(favorite_queue):
                if path_key(path) in moved_keys:
                    favorite_queue.pop(path, None)

            set_controls_enabled(True)
            tree.configure(selectmode="extended")
            restore_review_input()
            window.focus_set()
            if moved_paths:
                if on_archived is not None:
                    on_archived(moved_paths)
                elif other_review is not None and other_review.window.winfo_exists():
                    other_review._remove_archived(moved_paths)
                update_action_buttons()
            fill_and_continue(status_message, following)

        def apply_favorites(paths):
            nonlocal hidden_favorites, saved_favorites, favorites_filter_version
            removed = set(paths)
            for path in removed:
                favorite_queue.pop(path, None)
                archive_queue.pop(path, None)
            OrganizeTab._update_inactive_bloat_favorites(self, removed)
            self._bloat_review_candidates = tuple(
                dict(item, tags=sorted(set(item.get("tags", ())) | {"favorite"}))
                if item["path"] in removed else item
                for item in self._bloat_review_candidates or ()
                if duplicate_review or collection_review or item["path"] not in removed
            )
            self._bloat_candidate_paths = tuple(
                path for path in self._bloat_candidate_paths or () if path not in removed
            )
            if collection_review:
                hidden_favorites = hidden_favorites | {
                    os.path.normcase(os.path.abspath(path)) for path in removed
                }
                saved_favorites = hidden_favorites
                favorites_filter_version += 1
            OrganizeTab._retire_bloat_singleton_groups(self)

        def finish_combined_favorites(paths):
            apply_favorites(paths)
            self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
            if on_favorited is not None:
                on_favorited(paths)
            elif other_review is not None and other_review.window.winfo_exists():
                other_review._remove_favorited(paths)

        def archive_checked(paths=None, *, favorite_paths=()):
            nonlocal preview_is_stoppable
            if paths is None:
                checked_items = tuple(archive_queue.values())
            else:
                keys = {os.path.normcase(os.path.abspath(path)) for path in paths}
                checked_items = tuple(
                    item for path, item in archive_queue.items()
                    if os.path.normcase(os.path.abspath(path)) in keys
                )
            if not checked_items:
                status.set("Mark one or more sounds for quarantine first.")
                return
            kept_paths = [
                item["path"] for item in checked_items
                if item.get("decision") == "keep"
            ]
            if kept_paths and not ask_confirm(
                window, "Override Keep decisions?",
                f"{len(kept_paths):,} selected item(s) were previously marked Keep. "
                "Quarantine them only if you intend to override those decisions.",
                "Override Keep",
            ):
                restore_review_input()
                return
            previous_paths = self._bloat_candidate_paths
            previous_identities = self._bloat_candidate_identities
            self._bloat_candidate_paths = tuple(
                item["path"] for item in checked_items
            )
            self._bloat_candidate_identities = {
                item["path"]: (item["size"], item["modified_ns"])
                for item in checked_items
            }
            audio_preview.stop()
            preview_is_stoppable = False
            set_controls_enabled(False)
            tree.configure(selectmode="none")
            window.grab_release()
            status.set("Preparing the quarantine preview…")

            def finish_checked_archive(moved_paths, status_message):
                moved_keys = {
                    os.path.normcase(os.path.normpath(os.path.abspath(path)))
                    for path in moved_paths
                }
                finish_archive(moved_paths, status_message)
                self._bloat_candidate_paths = tuple(
                    path for path in (previous_paths or ())
                    if os.path.normcase(os.path.normpath(os.path.abspath(path))) not in moved_keys
                )
                self._bloat_candidate_identities = {
                    path: identity for path, identity in (previous_identities or {}).items()
                    if os.path.normcase(os.path.normpath(os.path.abspath(path))) not in moved_keys
                }

            started = self.open_bloat_cleanup(
                on_complete=finish_checked_archive,
                dialog_parent=window,
                on_status=status.set,
                favorite_paths=favorite_paths, on_favorited=finish_combined_favorites,
            )
            if not started:
                finish_checked_archive((), "No sounds moved; selection is still available.")
            else:
                restore_review_input()
                window.focus_set()

        def review_choices():
            if collection_review:
                removed = reload_hidden_favorites()
                if not favorites_verified:
                    status.set("Favorites could not be verified. Refresh before reviewing choices.")
                    return
                if removed:
                    fill_page(protected_choices_message(removed))
            if not archive_queue and not favorite_queue:
                if not collection_review or not removed:
                    status.set("Mark sounds as Favorite or for quarantine first.")
                return
            audio_preview.stop()
            open_review_choices(
                window, tuple(favorite_queue), tuple(archive_queue),
                on_favorites=favorite_selected, on_clutter=archive_checked,
                on_combined=lambda: archive_checked(favorite_paths=tuple(favorite_queue)),
            )

        def skip_selected():
            paths = tuple(items_by_id[item_id]["path"] for item_id in selected_ids())
            if not paths or busy:
                return
            following = next_after(paths)
            session_skipped.update(paths)
            for path in paths:
                archive_queue.pop(path, None)
                favorite_queue.pop(path, None)
            sync_favorite_review(paths, None)
            fill_and_continue(
                f"Skipped {len(paths):,} sound(s) for this review only. No preference saved and nothing moved.",
                following,
            )

        def show_skipped():
            session_skipped.clear()
            fill_page("Skipped sounds are visible again.")

        def review_tags_or_placement(*, tags_only):
            nonlocal cached_sort, preview_is_stoppable
            paths = tuple(items_by_id[item_id]["path"] for item_id in selected_ids())
            if busy or not paths:
                status.set("Select one or more sounds first.")
                return
            browser = getattr(self.winfo_toplevel(), "tags_panel", None)
            if browser is None:
                messagebox.showinfo(
                    "Review tags and placement", "Open the Library and scan it first.", parent=window,
                )
                return
            if os.path.normcase(os.path.abspath(gui_theme.USER_LIBRARY_PATH)) != os.path.normcase(
                    os.path.abspath(library_root)):
                messagebox.showinfo(
                    "Review tags and placement", "The active library changed. Reopen this report.",
                    parent=window,
                )
                return
            if tags_only:
                existing = browser._live_batch_dialog
                if existing is not None:
                    messagebox.showinfo(
                        "Edit Live tags", "Finish or close the open tag editor first.", parent=window,
                    )
                    existing.lift()
                    return
                browser._open_live_batch(paths)
                child = browser._live_batch_dialog
                if child is None:
                    return
            else:
                def moved(moved_paths):
                    nonlocal cached_sort
                    OrganizeTab._remove_bloat_moved_paths(self, moved_paths, across_views=True)
                    selected_paths.difference_update(moved_paths)
                    cached_sort = None

                child = sound_match_dialog.ListeningWindow(
                    browser, paths=paths, parent=window, on_moved=moved,
                )
            audio_preview.stop()
            preview_is_stoppable = False
            set_controls_enabled(False)
            gui_theme.configure_window_owner(child, window)
            gui_theme.center_window(child, window)
            child.grab_set()

            def finished(event):
                if event.widget is not child or not window.winfo_exists():
                    return
                set_controls_enabled(True)
                fill_page("Review closed. Only approved changes were applied; remaining marks are unchanged.")
                find_live_types()
                restore_review_input()
                window.lift()

            child.bind("<Destroy>", finished, add="+")

        placement_buttons = []
        if not duplicate_review:
            placement_button = tk.Button(
                placement_frame, text="Review placement…", command=lambda: review_tags_or_placement(tags_only=False),
                bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
                activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
                disabledforeground=theme["fg_muted"], font=("Segoe UI", 9, "bold"), padx=10,
            )
            placement_button.pack(side="left")
            placement_buttons.append(placement_button)
        buttons.extend(placement_buttons)
        def sound_context_actions():
            actions = [
                ("Edit Live tags…", lambda: review_tags_or_placement(tags_only=True)),
                ("Mark Favorite", mark_favorite),
                ("Mark for quarantine", toggle_selected_checks),
            ]
            if len(selected_ids()) == 1:
                actions.extend((
                    ("Play sound", play_selected_sound),
                    (sound_match_dialog.FIND_ALIKE_LABEL, find_sounds_alike),
                ))
            if not duplicate_review:
                actions.append(("Select all on page", select_page))
            return actions

        gui_theme.bind_sound_context_menu(
            tree, sound_context_actions, is_sound=lambda row: row in items_by_id,
            sound_key=lambda row: items_by_id.get(row, {}).get("path"),
            busy=lambda: busy,
        )

        stop_button = tk.Button(
            playback_frame, text=f"{gui_theme.STOP_SYMBOL} Stop", command=stop_preview,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"],
            font=("Segoe UI", 9, "bold"), padx=10,
            state="disabled",
        )
        stop_button.pack(side="right")
        buttons.append(stop_button)

        def update_preview_status(message):
            nonlocal preview_is_stoppable
            try:
                preview_is_stoppable = audio_preview.has_active_process
            except OSError as error:
                preview_is_stoppable = False
                message = str(error)
            stop_button.configure(
                state="normal" if preview_is_stoppable and not busy else "disabled",
            )
            status.set(message)

        audio_preview.set_status_handler(update_preview_status)
        play_button = tk.Button(
            playback_frame, text="Play sound", command=play_selected_sound,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], font=("Segoe UI", 9, "bold"), padx=10,
        )
        play_button.pack(side="right", padx=(0, 6))
        buttons.append(play_button)
        alike_button = tk.Button(
            playback_frame, text=sound_match_dialog.FIND_ALIKE_LABEL, command=find_sounds_alike,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], font=("Segoe UI", 9, "bold"), padx=10,
            state="disabled",
        )
        alike_button.pack(side="right", padx=(0, 6))
        buttons.append(alike_button)
        refresh_pending = False
        refresh_cancel = threading.Event()

        def refresh_results():
            nonlocal refresh_pending
            if refresh_pending:
                refresh_cancel.set()
                refresh_button.configure(state="disabled")
                status.set("Stopping refresh after the current file check…")
                return
            if busy:
                return
            refresh_pending = True
            refresh_cancel.clear()
            items = tuple(self._bloat_review_candidates or ())
            generation = self._bloat_refresh_generation
            refreshed = queue.Queue()
            status.set("Checking which review sounds are still present…")
            set_controls_enabled(False)
            refresh_button.configure(text="Stop refresh", state="normal")
            refresh_progress.pack(side="right", padx=(0, 6), before=refresh_button)
            refresh_progress.start(40)

            def work():
                try:
                    result = self._check_bloat_presence(items, refresh_cancel)
                except (OSError, ValueError) as error:
                    refreshed.put((None, error))
                else:
                    refreshed.put((result, None))

            def restore_refresh_controls():
                nonlocal refresh_pending
                refresh_pending = False
                refresh_progress.stop()
                refresh_progress.pack_forget()
                refresh_button.configure(text="Refresh results")
                set_controls_enabled(True)

            def finish():
                nonlocal refresh_pending
                if not window.winfo_exists():
                    refresh_cancel.set()
                    return
                try:
                    result, error = refreshed.get_nowait()
                except queue.Empty:
                    window.after(30, finish)
                    return
                restore_refresh_controls()
                if error is not None:
                    status.set(f"Could not refresh the review; existing results were kept: {error}")
                    return
                if generation != self._bloat_refresh_generation and not refresh_cancel.is_set():
                    refresh_results()
                    return
                missing, errors = result
                OrganizeTab._remove_bloat_moved_paths(self, missing, across_views=True)
                self.winfo_toplevel().event_generate("<<ClutterReviewChanged>>", when="tail")
                message = (
                    f"Refresh {'stopped' if refresh_cancel.is_set() else 'finished'}: "
                    f"{len(missing):,} confirmed missing sounds were removed "
                    "from this review. Remaining choices were kept."
                )
                if refresh_cancel.is_set():
                    message += " Some sounds may not have been checked."
                if errors:
                    message += f" {len(errors):,} sounds could not be verified and remain listed."
                    show_notice(window, "Refresh needs review", "\n".join(errors[:5]))
                fill_page(message)

            try:
                thread = gui_theme.start_background_job(
                    window, work, cancel=refresh_cancel.set, library_job="Refresh review results",
                )
            except RuntimeError as error:
                restore_refresh_controls()
                status.set(f"Could not refresh the review: {error}")
                return
            if thread is None:
                restore_refresh_controls()
                status.set("No refresh started. Try again after the current action.")
            else:
                window.after(30, finish)

        refresh_button = tk.Button(
            search_frame, text="Refresh results", command=refresh_results,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], font=("Segoe UI", 9, "bold"), padx=10,
        )
        refresh_button.pack(side="right", padx=(0, 6), before=advanced_button)
        buttons.append(refresh_button)
        refresh_progress = ttk.Progressbar(
            search_frame, mode="indeterminate", length=45,
            style=gui_theme.green_progress_style(search_frame),
        )
        alike_progress = ttk.Progressbar(
            action_frame, mode="indeterminate", length=90,
            style=gui_theme.green_progress_style(action_frame),
        )
        archive_button = tk.Button(
            archive_frame, text="Review choices…", command=review_choices,
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"], bd=0,
            font=("Segoe UI", 9, "bold"), padx=10,
        )
        archive_button.pack(side="left", padx=(0, 6))
        buttons.append(archive_button)
        page_buttons = []
        for label, offset in (("Previous", -1), ("Next", 1)):
            button = tk.Button(
                page_frame, text=label, command=lambda offset=offset: change_page(offset),
                bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
                font=("Segoe UI", 9, "bold"), padx=10,
            )
            page_buttons.append(button)
            buttons.append(button)
            button.pack(side="left", padx=(0, 6))
        previous_button, next_button = page_buttons
        show_all_button = tk.Button(
            playback_frame, text="Show all sounds", command=show_all_sounds,
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
            activebackground=theme["btn_primary_hover"], activeforeground=theme["btn_primary_fg"],
            disabledforeground=theme["fg_muted"], bd=0, font=("Segoe UI", 9, "bold"), padx=10,
        )
        buttons.append(show_all_button)
        close_button = tk.Button(
            archive_frame, text="Close", command=lambda: close_window(),
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0,
            font=("Segoe UI", 9, "bold"), padx=10,
        )
        close_button.pack(side="right")
        buttons.append(close_button)

        def durations_ready(values):
            nonlocal durations, cached_sort, durations_version
            durations = values
            durations_version += 1
            cached_sort = None
            previous_status = status.get()
            fill_page()
            if advanced_filter == ("", "All formats", None, None):
                status.set(previous_status)

        def durations_updated(values):
            durations.update(values)
            for item_id, item in items_by_id.items():
                if item["path"] in values:
                    tree.set(item_id, "length", format_duration(values[item["path"]]))

        duration_check = DurationCheck(
            filters, durations_ready, on_update=durations_updated, compact=True,
        )
        duration_check.status_label.configure(wraplength=200)
        group_box.pack_forget()
        duration_check.frame.pack(side="right")
        group_box.pack(side="left", fill="x", expand=True, padx=6)
        waveform.canvas.pack(fill="x")
        fill_page(
            protected_choices_message(initial_protected_choices) or (
                "Selected sounds are highlighted. Review their Favorite and quarantine marks."
                if focus_paths else None
            )
        )
        archive_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 4))
        placement_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
        action_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
        status_label.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
        if duplicate_review:
            folder_hint_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
        waveform_row.pack(side="bottom", fill="x", padx=16)
        playback_frame.pack(side="bottom", fill="x", padx=16, pady=(2, 0))
        frame.pack(fill="both", expand=True, padx=16)
        paths = tuple(item["path"] for item in self._bloat_review_candidates or ())
        duration_check.start(lambda paths=paths: paths)
        find_live_types()
        start_folder_hints()

        def close_window():
            if not window.winfo_exists():
                return
            if priority_editor is not None:
                finish_priorities()
            if busy:
                return
            audio_preview.stop()
            # The sound-alike view and its Show all sounds button don't outlive this window,
            # so leave only marked matches for the next time the review opens.
            self._drop_unmarked_sound_alike_items()
            window.destroy()
            if other_review is not None and other_review.window.winfo_exists():
                other_review._clutter_review_closed()
            if on_close is not None:
                on_close()

        window.protocol("WM_DELETE_WINDOW", close_window)
        def on_destroy(event):
            if event.widget is window:
                for owner in disabled_owners:
                    if owner.winfo_exists():
                        owner.attributes("-disabled", False)
                refresh_cancel.set()
                folder_hint_stop.set()
                if folder_hint_timer is not None:
                    window.after_cancel(folder_hint_timer)
                root.unbind("<<LibraryChanged>>", refresh_binding)
                root.unbind("<<ClutterReviewChanged>>", model_binding)
                if search_timer is not None:
                    window.after_cancel(search_timer)
                audio_preview.stop()

        window.bind("<Destroy>", on_destroy)
        root = self.winfo_toplevel()
        def refresh_model(_event):
            nonlocal saved_favorites, model_refresh_pending
            saved_favorites = None
            if busy:
                model_refresh_pending = True
            elif window.winfo_exists():
                removed = reload_hidden_favorites() if collection_review or hide_favorites_var.get() else 0
                prefix = protected_choices_message(removed) or (
                    status.get() if status.get() != last_rendered_status else last_status_prefix
                )
                fill_page(prefix)
                start_folder_hints()

        def refresh_library_model(event):
            refresh_model(event)
            start_folder_hints(force=True)

        refresh_binding = root.bind(
            "<<LibraryChanged>>", refresh_library_model, add="+",
        )
        model_binding = root.bind("<<ClutterReviewChanged>>", refresh_model, add="+")
        window.bind("<Escape>", lambda _event: close_window())
        gui_theme.keep_table_visible(window, tree)
        block_review_owners()
        tree.focus_set()
        if start_archive_paths:
            window.after_idle(
                lambda: archive_checked(start_archive_paths, favorite_paths=start_favorite_paths)
                if window.winfo_exists() else None
            )
        return True

    def _retire_bloat_singleton_groups(self):
        if getattr(self, "_bloat_review_scope", None) != "duplicates":
            return
        candidates = self._bloat_review_candidates or ()
        counts = Counter(
            item.get("similar_group") or item["path"]
            for item in candidates if item.get("evidence") != "exact"
        )
        pending = set(self.__dict__.get("_bloat_archive_queue", {})) | set(
            self.__dict__.get("_bloat_favorite_queue", {})
        ) | set(self.__dict__.get("_bloat_candidate_paths") or ())
        pending = {os.path.normcase(os.path.abspath(path)) for path in pending}
        retained, retired = [], set()
        changed = False
        for item in candidates:
            unavailable = (item.get("evidence") != "exact"
                           and counts[item.get("similar_group") or item["path"]] < 2)
            if unavailable and not (
                os.path.normcase(os.path.abspath(item["path"])) in pending
                or item.get("verification_pending")
            ):
                retired.add(item["path"])
                continue
            if bool(item.get("comparison_unavailable")) != unavailable:
                item = dict(item)
                if unavailable:
                    item["comparison_unavailable"] = True
                else:
                    item.pop("comparison_unavailable", None)
                changed = True
            retained.append(item)
        if retired or changed:
            self._bloat_review_candidates = tuple(retained)
            self._bloat_candidate_identities = {
                path: identity for path, identity in (
                    self.__dict__.get("_bloat_candidate_identities") or {}
                ).items() if path not in retired
            }

    def _remove_bloat_moved_paths(self, moved_paths, *, across_views=False):
        def path_key(path):
            return os.path.normcase(os.path.normpath(os.path.abspath(path)))

        moved_keys = {path_key(path) for path in moved_paths}
        if not moved_keys:
            return moved_keys
        for name in ("_bloat_archive_queue", "_bloat_favorite_queue"):
            choices = self.__dict__.get(name, {})
            for path in tuple(choices):
                if path_key(path) in moved_keys:
                    choices.pop(path, None)
        self._bloat_review_candidates = tuple(
            item for item in (self._bloat_review_candidates or ())
            if path_key(item["path"]) not in moved_keys
        )
        self._bloat_candidate_paths = tuple(
            path for path in (self._bloat_candidate_paths or ())
            if path_key(path) not in moved_keys
        )
        self._bloat_candidate_identities = {
            path: identity
            for path, identity in (self._bloat_candidate_identities or {}).items()
            if path_key(path) not in moved_keys
        }
        if across_views:
            for state in self.__dict__.get("_bloat_workspace_states", {}).values():
                for name in ("_bloat_archive_queue", "_bloat_favorite_queue",
                             "_bloat_candidate_identities", "_bloat_duplicate_keepers"):
                    values = state.get(name) or {}
                    for path in tuple(values):
                        if path_key(path) in moved_keys:
                            values.pop(path, None)
                state["_bloat_review_candidates"] = tuple(
                    item for item in state.get("_bloat_review_candidates") or ()
                    if path_key(item["path"]) not in moved_keys
                )
                state["_bloat_candidate_paths"] = tuple(
                    path for path in state.get("_bloat_candidate_paths") or ()
                    if path_key(path) not in moved_keys
                )
        OrganizeTab._retire_bloat_singleton_groups(self)
        return moved_keys

    def _flag_bloat_unverified_paths(self, paths):
        pending = set(paths)
        for item in self._bloat_review_candidates or ():
            if item["path"] in pending:
                item["verification_pending"] = True
        for state in self.__dict__.get("_bloat_workspace_states", {}).values():
            for item in state.get("_bloat_review_candidates") or ():
                if item["path"] in pending:
                    item["verification_pending"] = True

    def _update_inactive_bloat_favorites(self, paths):
        favorite_keys = {os.path.normcase(os.path.abspath(path)) for path in paths}
        for scope, state in self.__dict__.get("_bloat_workspace_states", {}).items():
            for name in ("_bloat_archive_queue", "_bloat_favorite_queue"):
                choices = state.get(name) or {}
                for path in tuple(choices):
                    if os.path.normcase(os.path.abspath(path)) in favorite_keys:
                        choices.pop(path, None)
            state["_bloat_candidate_paths"] = tuple(
                path for path in state.get("_bloat_candidate_paths") or ()
                if os.path.normcase(os.path.abspath(path)) not in favorite_keys
            )
            updated = []
            for item in state.get("_bloat_review_candidates") or ():
                if os.path.normcase(os.path.abspath(item["path"])) not in favorite_keys:
                    updated.append(item)
                elif scope in ("duplicates", "collection"):
                    updated.append(dict(item, tags=sorted(set(item.get("tags", ())) | {"favorite"})))
            state["_bloat_review_candidates"] = tuple(updated)

    def _record_bloat_favorites(self, paths):
        favorite_keys = {os.path.normcase(os.path.abspath(path)) for path in paths}
        OrganizeTab._update_inactive_bloat_favorites(self, paths)
        if getattr(self, "_bloat_review_scope", "clutter") not in ("duplicates", "collection"):
            OrganizeTab._remove_bloat_moved_paths(self, paths)
            return
        for name in ("_bloat_archive_queue", "_bloat_favorite_queue"):
            choices = self.__dict__.get(name, {})
            for path in tuple(choices):
                if os.path.normcase(os.path.abspath(path)) in favorite_keys:
                    choices.pop(path, None)
        self._bloat_candidate_paths = tuple(
            path for path in self._bloat_candidate_paths or ()
            if os.path.normcase(os.path.abspath(path)) not in favorite_keys
        )
        self._bloat_review_candidates = tuple(
            dict(item, tags=sorted(set(item.get("tags", ())) | {"favorite"}))
            if os.path.normcase(os.path.abspath(item["path"])) in favorite_keys else item
            for item in self._bloat_review_candidates or ()
        )

    def _finish_bloat_cleanup_callback(self, moved_paths=(), status_message=""):
        self._close_bloat_cleanup_progress()
        callback = self._bloat_cleanup_callback
        self._bloat_cleanup_callback = None
        self._bloat_cleanup_dialog_parent = None
        self._bloat_cleanup_status_callback = None
        self._bloat_cleanup_favorite_paths = ()
        self._bloat_cleanup_favorite_callback = None
        self._bloat_cleanup_selected_paths = None
        if callback is not None:
            callback(tuple(moved_paths), status_message)

    def _open_bloat_cleanup_progress(self, parent, title, cancel_event):
        self._close_bloat_cleanup_progress(keep_window=True)
        theme = gui_theme.THEME
        window = self.__dict__.get("_bloat_cleanup_workflow_window")
        new_window = window is None or not window.winfo_exists()
        if new_window:
            window = tk.Toplevel(parent)
            self._bloat_cleanup_workflow_window = window
        elif window is not parent:
            for child in window.winfo_children():
                child.destroy()
        window.title(title)
        window.configure(bg=theme["bg_dark"])
        if new_window:
            gui_theme.configure_window_owner(window, parent)
            window.resizable(True, True)
        _configure_bloat_dialog_styles(window)
        frame = ttk.Frame(window, style="Bloat.TFrame", padding=16)
        children = window.winfo_children()
        frame.pack(
            side="bottom", fill="x",
            **({"before": children[0]} if children[0] is not frame else {}),
        )
        status_var = tk.StringVar(value="Starting…")
        status_label = ttk.Label(
            frame, textvariable=status_var, style="Bloat.TLabel",
            wraplength=480,
        )
        status_label.pack(fill="x", pady=(0, 12))
        status_label.bind(
            "<Configure>", lambda event: status_label.configure(wraplength=max(1, event.width)),
        )
        progress = ttk.Progressbar(
            frame, mode="indeterminate",
            style=gui_theme.green_progress_style(frame),
        )
        progress.start()
        progress.pack(side="bottom", fill="x", pady=(0, 14), before=status_label)
        cancel_button = ttk.Button(
            frame, text="Cancel", style="Bloat.TButton",
            command=lambda: self._cancel_bloat_cleanup_progress(
                cancel_event, status_var, cancel_button,
            ),
        )
        cancel_button.pack(side="bottom", anchor="e", before=progress)
        if new_window or window is not parent:
            window.geometry("520x170")
            window.minsize(400, 170)
        if new_window:
            gui_theme.center_window(window, parent)
        window.protocol(
            "WM_DELETE_WINDOW",
            lambda: self._cancel_bloat_cleanup_progress(
                cancel_event, status_var, cancel_button,
            ),
        )
        window.bind(
            "<Escape>", lambda _event: self._cancel_bloat_cleanup_progress(
                cancel_event, status_var, cancel_button,
            ),
        )
        self._bloat_cleanup_progress_window = window
        self._bloat_cleanup_progress_frame = frame
        self._bloat_cleanup_progress_status = status_var
        self._bloat_cleanup_progress_bar = progress
        self._bloat_cleanup_progress_cancel = cancel_button
        window.grab_set()
        window.focus_set()

    @staticmethod
    def _cancel_bloat_cleanup_progress(cancel_event, status_var, cancel_button):
        if not cancel_event.is_set():
            cancel_event.set()
            status_var.set("Stopping after the current sound…")
            cancel_button.configure(state="disabled")

    def _close_bloat_cleanup_progress(self, *, keep_window=False):
        window = getattr(self, "_bloat_cleanup_progress_window", None)
        frame = self.__dict__.get("_bloat_cleanup_progress_frame")
        workflow = self.__dict__.get("_bloat_cleanup_workflow_window")
        self._bloat_cleanup_progress_window = None
        self._bloat_cleanup_progress_frame = None
        self._bloat_cleanup_progress_status = None
        self._bloat_cleanup_progress_bar = None
        self._bloat_cleanup_progress_cancel = None
        if keep_window:
            if frame is not None and frame.winfo_exists():
                frame.destroy()
            return
        self._bloat_cleanup_workflow_window = None
        if workflow is not None:
            window = workflow
        if window is not None:
            try:
                if window.winfo_exists():
                    window.destroy()
            except tk.TclError:
                pass

    def _queue_bloat_cleanup_progress(self, progress):
        progress_queue = getattr(self, "_bloat_cleanup_progress_queue", None)
        if progress_queue is not None:
            progress_queue.put(progress)

    def _poll_bloat_cleanup_progress(self):
        progress_queue = getattr(self, "_bloat_cleanup_progress_queue", None)
        if progress_queue is None:
            return
        latest = None
        try:
            while True:
                latest = progress_queue.get_nowait()
        except queue.Empty:
            pass
        if latest is not None:
            text = format_progress(latest)
            saving_favorites = latest.phase.startswith("Saving Favorites")
            cancel_event = getattr(self, "_bloat_cleanup_cancel_event", None)
            if cancel_event is not None and cancel_event.is_set():
                text = "Stopping after the Favorites save…" if saving_favorites else "Stopping after the current sound…"
            status_var = getattr(self, "_bloat_cleanup_progress_status", None)
            progress_bar = getattr(self, "_bloat_cleanup_progress_bar", None)
            if status_var is not None:
                status_var.set(text)
            if progress_bar is not None:
                if latest.total:
                    progress_bar.stop()
                    progress_bar.configure(
                        mode="determinate", maximum=latest.total, value=latest.completed,
                    )
                elif str(progress_bar.cget("mode")) != "indeterminate":
                    progress_bar.configure(mode="indeterminate")
                    progress_bar.start()
            if self._bloat_cleanup_status_callback is not None:
                self._bloat_cleanup_status_callback(text)
            self.bloat_status_var.set(text)
        if getattr(self, "_bloat_cleanup_progress_queue", None) is not None:
            self.after(50, self._poll_bloat_cleanup_progress)

    def open_bloat_cleanup(
        self, on_complete=None, dialog_parent=None, on_status=None, *, choose_folder=False,
        favorite_paths=(), on_favorited=None, paths=None,
    ):
        dialog_parent = dialog_parent or self.winfo_toplevel()
        if self._bloat_cleanup_queue is not None:
            return False
        cleanup_paths = tuple(paths) if paths is not None else self._bloat_candidate_paths
        if cleanup_paths is None:
            messagebox.showwarning(
                "Run a review first",
                "Quarantine only receives reviewed selections. "
                "Choose Check duplicates or Check clutter and complete a review first.",
                parent=dialog_parent,
            )
            return False
        if not cleanup_paths:
            messagebox.showinfo(
                "No selected candidates",
                "There are no selected candidates to move. Choose items from the "
                "review list or run the bloat report again.",
                parent=dialog_parent,
            )
            return False
        cleanup_paths = tuple(cleanup_paths)
        cleanup_root = gui_theme.USER_LIBRARY_PATH
        chooser_options = {
            "parent": self.__dict__.get("_bloat_cleanup_workflow_window") or dialog_parent,
            "title": "Choose a quarantine folder",
        }
        last_cold_storage = sorter_engine.BLOAT_COLD_STORAGE_PATH
        if last_cold_storage and os.path.isdir(last_cold_storage):
            chooser_options["initialdir"] = last_cold_storage
        reuse_folder = not choose_folder and last_cold_storage and os.path.isdir(last_cold_storage)
        cold_storage = last_cold_storage if reuse_folder else filedialog.askdirectory(**chooser_options)
        if not cold_storage:
            return False
        if not reuse_folder:
            try:
                sorter_engine.set_bloat_cold_storage_path(cold_storage)
            except (OSError, ValueError) as error:
                messagebox.showwarning(
                    "Folder preference not saved",
                    f"The selected folder will be used this time, but could not be remembered:\n{error}",
                    parent=dialog_parent,
                )
        lease = gui_theme.claim_library_job(dialog_parent, "Archive planning")
        if lease is None:
            return False
        self._bloat_cleanup_queue = queue.Queue()
        self._bloat_cleanup_selected_paths = cleanup_paths if paths is not None else None
        expected_identities = self._bloat_candidate_identities if paths is None else None
        duplicate_keepers = getattr(self, "_bloat_duplicate_keepers", None) if paths is None else None
        self._bloat_cleanup_destination = cold_storage
        self._bloat_cleanup_dialog_parent = dialog_parent
        self._bloat_cleanup_status_callback = on_status
        self._bloat_cleanup_favorite_paths = tuple(favorite_paths)
        self._bloat_cleanup_favorite_callback = on_favorited
        cancel_event = threading.Event()
        self._bloat_cleanup_cancel_event = cancel_event
        self._bloat_cleanup_progress_queue = queue.Queue()
        self._open_bloat_cleanup_progress(
            dialog_parent, "Preparing quarantine preview", cancel_event,
        )
        if on_status is not None:
            on_status("Preparing the quarantine preview…")
        self.bloat_review_enabled.set(False)
        self.bloat_status_var.set("Preparing the quarantine preview…")

        def work():
            try:
                plan = sorter_engine.plan_bloat_cleanup(
                    cleanup_paths, cold_storage,
                    library_root=cleanup_root,
                    include_favorites=False,
                    include_live_tagged=paths is not None,
                    expected_identities=expected_identities,
                    duplicate_keepers=duplicate_keepers,
                    progress_callback=self._queue_bloat_cleanup_progress,
                    cancel_event=cancel_event,
                )
            except (
                OSError, ValueError, sorter_engine.sqlite3.Error,
                sorter_engine.BloatCleanupCancelled,
            ) as error:
                self._bloat_cleanup_queue.put((None, error))
            else:
                self._bloat_cleanup_queue.put((plan, None))
            finally:
                lease.release()

        self._bloat_cleanup_callback = on_complete
        try:
            threading.Thread(
                target=work, name="bloat-cleanup-plan", daemon=True,
            ).start()
        except RuntimeError as error:
            lease.release()
            self._bloat_cleanup_queue = None
            self._bloat_cleanup_callback = None
            self._bloat_cleanup_dialog_parent = None
            self._bloat_cleanup_status_callback = None
            self._bloat_cleanup_favorite_paths = ()
            self._bloat_cleanup_favorite_callback = None
            self._bloat_cleanup_progress_queue = None
            self._bloat_cleanup_cancel_event = None
            self._close_bloat_cleanup_progress()
            self.bloat_review_enabled.set(True)
            self.bloat_status_var.set("Could not start the quarantine preview.")
            messagebox.showerror(
                "Quarantine move", str(error), parent=dialog_parent,
            )
            return False
        self.after(50, self._poll_bloat_cleanup_progress)
        self.after(30, self._finish_bloat_cleanup_plan)
        return True

    def _finish_bloat_cleanup_plan(self):
        if self._bloat_cleanup_queue is None:
            return
        try:
            plan, error = self._bloat_cleanup_queue.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_bloat_cleanup_plan)
            return
        self._bloat_cleanup_queue = None
        self._bloat_cleanup_progress_queue = None
        self._bloat_cleanup_cancel_event = None
        self._close_bloat_cleanup_progress(keep_window=True)
        self.bloat_review_enabled.set(True)
        dialog_parent = (
            self._bloat_cleanup_dialog_parent or self.winfo_toplevel()
        )
        if error is not None:
            if isinstance(error, sorter_engine.BloatCleanupCancelled):
                self.bloat_status_var.set("Quarantine preview cancelled.")
                self._finish_bloat_cleanup_callback(
                    (), "Preview cancelled; no sounds were moved.",
                )
                return
            self.bloat_status_var.set("Quarantine preview failed.")
            if themed_dialog(
                dialog_parent, "Could not prepare moves",
                f"{error}\n\nNothing moved. Choose another folder or return to your marked sounds.",
                [("Back to review", None), ("Change folder…", "folder")], default=None,
                keep_buttons_visible=True,
            ) == "folder":
                self._change_bloat_cleanup_folder(dialog_parent)
                return
            self._finish_bloat_cleanup_callback(
                (), "Preview failed; selected items are still available."
            )
            return
        self._review_bloat_live_tagged_items(plan)

    def _review_bloat_live_tagged_items(self, plan):
        live_tagged = [
            item for item in plan["skipped"]
            if item["reason"] == "Protected: manual Live tags"
        ]
        if not live_tagged:
            self._confirm_bloat_cleanup_plan(plan)
            return

        theme = gui_theme.THEME
        dialog_parent = (
            self._bloat_cleanup_dialog_parent or self.winfo_toplevel()
        )
        window = self.__dict__.get("_bloat_cleanup_workflow_window")
        if window is None or not window.winfo_exists():
            window = tk.Toplevel(dialog_parent)
            self._bloat_cleanup_workflow_window = window
        for child in window.winfo_children():
            child.destroy()
        window.title("Review manually Live-tagged sounds")
        window.configure(bg=theme["bg_dark"])
        gui_theme.configure_window_owner(window, dialog_parent)
        window.resizable(True, True)
        width = max(640, min(980, window.winfo_screenwidth() - 60))
        height = max(380, min(520, window.winfo_screenheight() - 100))
        window.geometry(f"{width}x{height}")
        window.minsize(min(620, width), min(360, height))
        gui_theme.center_window(window, dialog_parent)
        _configure_bloat_dialog_styles(window)
        description = tk.Label(
            window,
            text=(
                "These sounds have manual Live tags. Red Favorites stay protected.\n"
                "Select sounds to include; the rest stay out of this move. Use Select all or "
                "Ctrl+A (Command+A on Mac). Nothing moves before the final preview."
            ),
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w",
            font=("Segoe UI", 9), justify="left", wraplength=780,
        )
        description.pack(fill="x", padx=14, pady=(12, 8))
        description.bind(
            "<Configure>", lambda event: description.configure(wraplength=max(1, event.width)),
        )
        frame = ttk.Frame(window, style="Bloat.TFrame")
        frame.pack(fill="both", expand=True, padx=14)
        tree = ttk.Treeview(
            frame, columns=("filename", "path"), show="headings",
            selectmode="extended",
        )
        tree.heading("filename", text="File")
        tree.heading("path", text="Path")
        tree.column("filename", width=200, minwidth=120, stretch=False)
        tree.column("path", width=620, minwidth=280, stretch=True)
        scrollbar = ttk.Scrollbar(
            frame, orient="vertical", command=tree.yview,
            style="Bloat.TScrollbar",
        )
        tree.configure(yscrollcommand=scrollbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        items_by_id = {}
        for index, item in enumerate(live_tagged):
            item_id = str(index)
            items_by_id[item_id] = item
            tree.insert(
                "", "end", iid=item_id,
                values=(os.path.basename(item["source"]), item["source"]),
            )
        window.review_filters = TreeReviewFilters(
            window, tree, lambda row: items_by_id[row]["source"],
            scope_note="Hidden selections return when shown; only visible selections are included.",
        )
        window.review_filters.pack(fill="x", padx=14, before=frame)
        gui_theme.make_table_sortable(tree, row_filter=window.review_filters)
        window.review_filters.apply()
        status_var = tk.StringVar(value=f"0 of {len(live_tagged):,} tagged sounds selected")
        status_label = tk.Label(
            window, textvariable=status_var, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w",
        )
        buttons_frame = tk.Frame(window, bg=theme["bg_dark"])
        buttons_frame.pack(side="bottom", fill="x", padx=14, pady=(4, 12), before=frame)
        status_label.pack(side="bottom", fill="x", padx=14, pady=(6, 2), before=frame)
        buttons = []
        busy = False

        def update_selection(_event=None):
            if not busy:
                status_var.set(
                    f"{len(tree.selection()):,} of {len(live_tagged):,} tagged sounds selected"
                )

        tree.bind("<<TreeviewSelect>>", update_selection)
        select_all = gui_theme.bind_page_select_all(tree, lambda: not busy)
        window.bind("<Control-a>", select_all)
        window.bind("<Command-a>", select_all)

        def finish_without_live_tags():
            if busy:
                return
            self._confirm_bloat_cleanup_plan(plan)

        def include_selected():
            nonlocal busy
            selected = [
                items_by_id[item_id]
                for item_id in tree.selection()
                if item_id in items_by_id
            ]
            if not selected:
                status_var.set("Select one or more sounds, or leave them out.")
                return
            lease = gui_theme.claim_library_job(
                window, "Live-tagged bloat review",
            )
            if lease is None:
                return
            busy = True
            window.review_filters.set_enabled(False)
            tree.configure(selectmode="none")
            for button in buttons:
                button.configure(state="disabled")
            status_var.set(f"Rechecking {len(selected):,} selected sound(s)…")
            self.bloat_status_var.set("Rechecking selected Live-tagged sounds…")
            self._bloat_cleanup_queue = queue.Queue()
            cancel_event = threading.Event()
            self._bloat_cleanup_cancel_event = cancel_event
            self._bloat_cleanup_progress_queue = queue.Queue()
            self._open_bloat_cleanup_progress(
                window, "Rechecking selected sounds", cancel_event,
            )
            self.bloat_review_enabled.set(False)
            selected_paths = tuple(item["source"] for item in selected)

            def work():
                try:
                    live_plan = sorter_engine.plan_bloat_cleanup(
                        selected_paths, plan["cold_storage"],
                        library_root=plan["library_root"],
                        include_favorites=False,
                        include_live_tagged=True,
                        expected_identities=self._bloat_candidate_identities,
                        duplicate_keepers=getattr(self, "_bloat_duplicate_keepers", None),
                        progress_callback=self._queue_bloat_cleanup_progress,
                        cancel_event=cancel_event,
                    )
                except (
                    OSError, ValueError, sorter_engine.sqlite3.Error,
                    sorter_engine.BloatCleanupCancelled,
                ) as error:
                    self._bloat_cleanup_queue.put((None, error))
                else:
                    self._bloat_cleanup_queue.put((live_plan, None))
                finally:
                    lease.release()

            try:
                threading.Thread(
                    target=work, name="bloat-live-tag-review", daemon=True,
                ).start()
            except RuntimeError as error:
                lease.release()
                self._bloat_cleanup_queue = None
                self._bloat_cleanup_progress_queue = None
                self._bloat_cleanup_cancel_event = None
                self._close_bloat_cleanup_progress(keep_window=True)
                self.bloat_review_enabled.set(True)
                busy = False
                window.review_filters.set_enabled(True)
                window.protocol("WM_DELETE_WINDOW", cancel_review)
                window.bind("<Escape>", lambda _event: cancel_review())
                tree.configure(selectmode="extended")
                for button in buttons:
                    button.configure(state="normal")
                status_var.set("Could not recheck selected sounds.")
                messagebox.showerror(
                    "Clutter review", str(error), parent=window,
                )
                return

            def finish_recheck():
                nonlocal busy
                try:
                    live_plan, error = self._bloat_cleanup_queue.get_nowait()
                except queue.Empty:
                    window.after(30, finish_recheck)
                    return
                self._bloat_cleanup_queue = None
                self._bloat_cleanup_progress_queue = None
                self._bloat_cleanup_cancel_event = None
                self._close_bloat_cleanup_progress(keep_window=True)
                self.bloat_review_enabled.set(True)
                if error is not None:
                    busy = False
                    window.protocol("WM_DELETE_WINDOW", cancel_review)
                    window.bind("<Escape>", lambda _event: cancel_review())
                    tree.configure(selectmode="extended")
                    for button in buttons:
                        button.configure(state="normal")
                    if isinstance(error, sorter_engine.BloatCleanupCancelled):
                        status_var.set(
                            "Recheck cancelled; selected sounds remain out of this move."
                        )
                        return
                    status_var.set("Could not recheck selected sounds.")
                    messagebox.showerror(
                        "Clutter review", str(error), parent=window,
                    )
                    return
                selected_keys = {
                    os.path.normcase(os.path.normpath(os.path.abspath(path)))
                    for path in selected_paths
                }
                combined_plan = {
                    **plan,
                    "entries": plan["entries"] + live_plan["entries"],
                    "skipped": [
                        item for item in plan["skipped"]
                        if os.path.normcase(os.path.normpath(
                            os.path.abspath(item["source"])
                        )) not in selected_keys
                    ] + live_plan["skipped"],
                    "include_live_tagged": True,
                }
                self._confirm_bloat_cleanup_plan(combined_plan)

            window.after(50, self._poll_bloat_cleanup_progress)
            window.after(30, finish_recheck)

        ttk.Button(
            buttons_frame, text="Select all",
            command=select_all, style="Bloat.TButton",
        ).pack(side="left")
        buttons.append(buttons_frame.winfo_children()[-1])
        ttk.Button(
            buttons_frame, text="Leave out",
            command=finish_without_live_tags, style="Bloat.TButton",
        ).pack(side="right")
        buttons.append(buttons_frame.winfo_children()[-1])
        ttk.Button(
            buttons_frame, text="Include selected",
            command=include_selected, style="Bloat.TButton",
        ).pack(side="right", padx=(0, 6))
        buttons.append(buttons_frame.winfo_children()[-1])
        def cancel_review():
            if busy:
                self._cancel_bloat_cleanup_progress(
                    self._bloat_cleanup_cancel_event,
                    self._bloat_cleanup_progress_status,
                    self._bloat_cleanup_progress_cancel,
                )
            else:
                self._finish_bloat_cleanup_callback(
                    (), "No sounds moved; selection is still available.",
                )

        ttk.Button(
            buttons_frame, text="Cancel", command=cancel_review, style="Bloat.TButton",
        ).pack(side="left", padx=6)
        buttons.append(buttons_frame.winfo_children()[-1])
        window.protocol("WM_DELETE_WINDOW", cancel_review)
        window.bind("<Escape>", lambda _event: cancel_review())
        window.grab_set()
        tree.focus_set()

    def _change_bloat_cleanup_folder(self, dialog_parent):
        callback = self._bloat_cleanup_callback
        if not self.open_bloat_cleanup(
            on_complete=callback, dialog_parent=dialog_parent,
            on_status=self._bloat_cleanup_status_callback, choose_folder=True,
            favorite_paths=getattr(self, "_bloat_cleanup_favorite_paths", ()),
            on_favorited=getattr(self, "_bloat_cleanup_favorite_callback", None),
            paths=self.__dict__.get("_bloat_cleanup_selected_paths"),
        ):
            self._bloat_cleanup_callback = callback
            self._finish_bloat_cleanup_callback(
                (), "No sounds moved; selection is still available.",
            )

    def _confirm_bloat_cleanup_plan(self, plan):
        entries, skipped = plan["entries"], plan["skipped"]
        dialog_parent = (
            self._bloat_cleanup_dialog_parent or self.winfo_toplevel()
        )
        manual_note = (
            "Your selected sounds may have manual Live tags; those tags are preserved.\n"
            if self.__dict__.get("_bloat_cleanup_selected_paths") is not None else
            "Manually Live-tagged sounds are left out of this move "
            "unless selected in the batch review.\n"
        )
        preview = (
            f"Ready to move {len(entries):,} sound(s) to:\n{self._bloat_cleanup_destination}\n\n"
            f"Need attention before moving: {len(skipped):,}\n"
            "Sounds in Live's red Favorites Collection are always excluded; other "
            "Ableton Live Collections are not checked. "
            + manual_note +
            "Files will be moved, not deleted. Existing Live sidecars, app tags, "
            "and undo/recovery records are preserved."
        )
        preview += gui_theme.quarantine_replacement_note(entries)
        favorites = getattr(self, "_bloat_cleanup_favorite_paths", ())
        if favorites:
            preview = (
                f"Save {len(favorites):,} sound(s) to Live's red Favorites, then:\n\n" + preview
                + "\n\nClose Live first. Favorites are saved before moves; if saving fails, "
                "no moves start. Stopping waits for the Favorites save, then stops further moves. "
                "Undo Favorites with Undo last batch; undo moves in History / Recovery."
            )
        if skipped:
            preview += "\n\nItems needing attention:\n" + "\n".join(
                f"- {item['source']}: {item['reason']}" for item in skipped[:5]
            )
        buttons = [("Cancel", None), ("Change folder…", "folder")]
        if entries or favorites:
            label = ("Save Favorites & move to quarantine" if favorites and entries
                     else "Save Favorites" if favorites else
                     "Replace & move to quarantine" if any("previous_destination" in entry for entry in entries)
                     else "Move to quarantine")
            buttons.append((label, True))
        workflow = self.__dict__.get("_bloat_cleanup_workflow_window")
        action = themed_dialog(
            dialog_parent, "Review quarantine preview", preview,
            buttons,
            default=None, keep_buttons_visible=True,
            **({"existing_window": workflow} if workflow is not None else {}),
        )
        if action == "folder":
            self._change_bloat_cleanup_folder(dialog_parent)
            return
        if action is not True or not (entries or favorites):
            self._finish_bloat_cleanup_callback(
                (), "No sounds moved; selection is still available."
            )
            return
        if self._bloat_cleanup_status_callback is not None:
            self._bloat_cleanup_status_callback(
                "Moving approved sounds to the quarantine folder…"
            )
        lease = gui_theme.claim_library_job(dialog_parent, "Archive cleanup")
        if lease is None:
            self._finish_bloat_cleanup_callback(
                (), "Could not start cleanup; selected items are still available."
            )
            return
        self.bloat_review_enabled.set(False)
        self.bloat_status_var.set("Moving approved sounds to the quarantine folder…")
        self._bloat_cleanup_queue = queue.Queue()
        cancel_event = threading.Event()
        self._bloat_cleanup_cancel_event = cancel_event
        self._bloat_cleanup_progress_queue = queue.Queue()
        self._open_bloat_cleanup_progress(
            dialog_parent, "Moving approved sounds", cancel_event,
        )

        def work():
            try:
                if favorites:
                    result = favorite_suggestions.apply_review_choices(
                        plan, favorites, progress_callback=self._queue_bloat_cleanup_progress,
                        cancel_event=cancel_event,
                    )
                else:
                    result = sorter_engine.apply_bloat_cleanup(
                        plan,
                        progress_callback=self._queue_bloat_cleanup_progress,
                        cancel_event=cancel_event,
                    )
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                self._bloat_cleanup_queue.put((None, error))
            else:
                self._bloat_cleanup_queue.put((result, None))
            finally:
                lease.release()

        try:
            threading.Thread(
                target=work, name="bloat-cleanup", daemon=True,
            ).start()
        except RuntimeError as error:
            lease.release()
            self._bloat_cleanup_queue = None
            self._bloat_cleanup_progress_queue = None
            self._bloat_cleanup_cancel_event = None
            self._close_bloat_cleanup_progress()
            self.bloat_review_enabled.set(True)
            self.bloat_status_var.set("Could not start the quarantine move.")
            messagebox.showerror(
                "Quarantine move", str(error), parent=dialog_parent,
            )
            self._finish_bloat_cleanup_callback(
                (), "Cleanup could not start; selected items are still available."
            )
            return
        self.after(50, self._poll_bloat_cleanup_progress)
        self.after(30, self._finish_bloat_cleanup)

    def _finish_bloat_cleanup(self):
        if self._bloat_cleanup_queue is None:
            return
        try:
            result, error = self._bloat_cleanup_queue.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_bloat_cleanup)
            return
        self._bloat_cleanup_queue = None
        self._bloat_cleanup_progress_queue = None
        self._bloat_cleanup_cancel_event = None
        self._close_bloat_cleanup_progress()
        self.bloat_review_enabled.set(True)
        if error is not None:
            OrganizeTab._flag_bloat_unverified_paths(self, (
                *(self.__dict__.get("_bloat_cleanup_selected_paths") or self._bloat_candidate_paths or ()),
                *getattr(self, "_bloat_cleanup_favorite_paths", ()),
            ))
            self.bloat_status_var.set("Quarantine move failed.")
            messagebox.showerror(
                "Quarantine move failed", str(error),
                parent=self._bloat_cleanup_dialog_parent or self.winfo_toplevel(),
            )
            self._finish_bloat_cleanup_callback(
                (), "Cleanup failed; selected items are still available."
            )
            return
        moved = result["moved"]
        moved_paths = tuple(result.get("moved_paths", ()))
        if result["errors"] or result.get("skipped") or result.get("uncertain"):
            completed = set(moved_paths) | set(result.get("favorited_paths", ()))
            OrganizeTab._flag_bloat_unverified_paths(self, (
                path for path in (self.__dict__.get("_bloat_cleanup_selected_paths")
                                 or self._bloat_candidate_paths or ()) if path not in completed
            ))
        if moved_paths:
            OrganizeTab._remove_bloat_moved_paths(self, moved_paths, across_views=True)
            other = getattr(self, "_favorite_suggestions", None)
            if other is not None and other.window.winfo_exists():
                other._remove_archived(moved_paths)
            self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
        favorited = result.get("favorited_paths", ())
        favorite_callback = getattr(self, "_bloat_cleanup_favorite_callback", None)
        if favorited and favorite_callback is not None:
            favorite_callback(favorited)
        cancelled = result.get("cancelled", False)
        if cancelled and moved:
            status_message = (
                f"Stopped after moving {moved:,} sound(s) to the quarantine folder. "
                "The remaining sounds stayed in the library."
            )
        elif cancelled:
            status_message = "Quarantine move stopped; sounds that were not moved stay on the review list."
        else:
            status_message = f"Moved {moved:,} sound(s) to the quarantine folder."
        if favorited:
            status_message = f"Saved {len(favorited):,} Live Favorites. " + status_message
        if result.get("uncertain"):
            status_message = (
                f"Saved {len(favorited):,} Live Favorites. Quarantine moves could not be fully verified; "
                "check History / Recovery before retrying."
            )
        if result.get("replaced"):
            status_message += (
                f" Replaced {result['replaced']:,} existing quarantine file(s); "
                "previous copies were saved in Previous versions."
            )
        if result["log_path"]:
            status_message += " " + undo_hint("moves")
        if result["errors"]:
            status_message += (
                f" {len(result['errors']):,} issue(s) occurred; "
                "check the details and History / Recovery."
            )
        self.bloat_status_var.set(status_message)
        if self._bloat_cleanup_callback is not None:
            if result["errors"]:
                show_notice(
                    self._bloat_cleanup_dialog_parent or self.winfo_toplevel(),
                    "Quarantine moves need review",
                    "Check History / Recovery before retrying these items:\n\n"
                    + "\n".join(result["errors"][:8]),
                    heading="Cleanup needs review",
                )
            self._finish_bloat_cleanup_callback(
                result.get("moved_paths", ()), status_message,
            )
            return
        if cancelled or result["log_path"] or result["errors"]:
            message = status_message
            if result["errors"]:
                message += "\n\nDetails:\n" + "\n".join(
                    f"- {error}" for error in result["errors"][:5]
                )
            show_notice(
                self._bloat_cleanup_dialog_parent or self.winfo_toplevel(),
                "Quarantine move",
                message,
                heading="Cleanup needs review" if result["errors"] else (
                    "Cleanup stopped" if cancelled else "Cleanup complete"
                ),
            )
        self._bloat_cleanup_dialog_parent = None
        self._bloat_cleanup_status_callback = None
        self._bloat_cleanup_favorite_paths = ()
        self._bloat_cleanup_favorite_callback = None

    def scan_nested_folders(self):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return
        target_path = self.library_dir_var.get().strip()
        if not target_path or not os.path.isdir(target_path):
            messagebox.showerror("Folder Required", "Choose a valid library folder before scanning.")
            return
        self.scan_nested_btn.config(
            state="disabled", bg=gui_theme.THEME["btn_primary"],
            fg=gui_theme.THEME["btn_primary_fg"],
        )
        self.repair_nested_btn.config(state="disabled", bg=gui_theme.THEME["btn_secondary"], fg=gui_theme.THEME["fg_muted"])
        self.repair_selected_nested_btn.config(state="disabled")
        self.nested_select_all_button.configure(state="disabled")
        self.nested_status_lbl.config(text="Scanning for repeated folders…")

        self._start_job("nested", lambda: sorter_engine.find_nested_folder_repairs(target_path))

    def has_pending_job(self):
        return self._job_pending or self._sort_pending or self.preview_running

    def _show_recovery_progress(self, phase):
        self._recovery_phase = phase
        if phase is None:
            self.progress_bar.stop()
            self.progress_bar.configure(mode="determinate")
            self.btn_cancel.configure(command=self.cancel_running_job, text="Cancel", state="disabled")
        else:
            self.progress_text_var.set(
                "Checking for unfinished changes…" if phase == "recovery_scan"
                else "Recovering changes. This cannot be stopped safely."
            )
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start(40)
            self.btn_cancel.configure(
                command=self.stop_recovery_scan, text="Stop",
                state="normal" if phase == "recovery_scan" else "disabled",
            )
        callback = getattr(self.winfo_toplevel(), "_set_history_recovery_progress", None)
        if callable(callback):
            callback(phase)

    def _start_job(self, kind, work, *, cancel=None):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return False
        self._job_pending = True
        self._job_target = self.library_dir_var.get().strip()
        start_messages = {
            "undo": "Returning files to their original folders…",
            "nested": "Searching for repeated folders…",
            "nested_repair": "Starting repeated-folder repair…",
            "recovery_scan": "Checking for unfinished file and tag changes…",
            "transfer_recovery": "Recovering file and tag changes…",
        }
        if kind in start_messages:
            self.write_console_message(start_messages[kind])
        if kind in {"recovery_scan", "transfer_recovery"}:
            self._show_recovery_progress(kind)
        def worker():
            try:
                result = work()
            except (OSError, ValueError, zipfile.BadZipFile, zipfile.LargeZipFile, sorter_engine.sqlite3.Error) as error:
                self._job_results.put((kind, None, error))
            else:
                self._job_results.put((kind, result, None))
        labels = {
            "backup": "Library backup", "undo": "Undo cleanup", "nested": "Nested-folder scan",
            "nested_repair": "Repeated-folder repair",
            "recovery_scan": "Recovery scan", "transfer_recovery": "Recovery",
        }
        cleanup_lease = self.__dict__.get("_cleanup_lease") if kind == "backup" else None
        try:
            thread = gui_theme.start_background_job(
                self, worker, cancel=cancel, library_job=labels[kind], lease=cleanup_lease,
                release_lease=cleanup_lease is None,
            )
        except (OSError, ValueError, RuntimeError) as error:
            self._job_results.put((kind, None, error))
            return True
        if thread is None:
            self._job_pending = False
            if kind in {"recovery_scan", "transfer_recovery"}:
                self._show_recovery_progress(None)
            self._release_cleanup_lease()
            self._restore_job_controls()
            return False
        return True

    def _poll_job_results(self):
        try:
            while True:
                message = self._console_messages.get_nowait()
                display_message = (
                    format_progress(message)
                    if isinstance(message, JobProgress) else str(message)
                )
                self.console_log.config(state="normal")
                self.console_log.insert(tk.END, f"{display_message}\n")
                self.console_log.see(tk.END)
                self.console_log.config(state="disabled")
                self.update_progress_from_status(message)
        except queue.Empty:
            pass
        try:
            kind, result, error = self._job_results.get_nowait()
        except queue.Empty:
            pass
        else:
            self._job_pending = False
            closing = getattr(self.winfo_toplevel(), "_closing", False)
            if kind == "nested_repair":
                self._nested_repair_cancel = None
                self.btn_cancel.configure(command=self.cancel_running_job, text="Cancel", state="disabled")
            if kind in {"recovery_scan", "transfer_recovery"}:
                self._show_recovery_progress(None)
            if error is not None:
                if kind == "backup":
                    self.handle_backup_fault(self._job_target, str(error))
                elif kind == "recovery_scan" and isinstance(error, ableton_tags.RecoveryScanStopped):
                    self._restore_job_controls()
                    self.progress_text_var.set(str(error))
                    if not closing:
                        parent = self.winfo_toplevel()
                        history = getattr(parent, "_history_window", None)
                        if history is not None and history.winfo_exists():
                            parent = history
                        show_notice(parent, "Recovery check stopped", str(error))
                else:
                    self._restore_job_controls()
                    titles = {
                        "undo": "Undo failed",
                        "nested": "Folder scan failed",
                        "nested_repair": "Folder repair failed",
                        "recovery_scan": "Recovery check failed",
                        "transfer_recovery": "Recovery failed",
                    }
                    if kind == "nested_repair" and not closing:
                        self.show_nested_suggestions(self.nested_repair_suggestions)
                    self.progress_text_var.set(
                        f"{titles.get(kind, 'Operation failed')}; review the error details."
                    )
                    if closing:
                        self.write_console_message(f"{titles.get(kind, 'Operation failed')}: {error}")
                    else:
                        parent = self
                        if kind in {"recovery_scan", "transfer_recovery"}:
                            root = self.winfo_toplevel()
                            history = getattr(root, "_history_window", None)
                            parent = history if history is not None and history.winfo_exists() else root
                        messagebox.showerror(
                            titles.get(kind, "Library operation failed"),
                            str(error),
                            parent=parent,
                        )
            elif kind == "backup":
                if not closing:
                    self.write_backup_success_log(*result)
                else:
                    self._release_cleanup_lease()
            elif kind == "undo":
                if not closing:
                    self.finish_undo(result)
            elif kind == "nested":
                if not closing:
                    self.show_nested_suggestions(result)
            elif kind == "nested_repair":
                if not closing:
                    self._restore_job_controls()
                    self.finish_nested_repair(*result)
            elif kind == "recovery_scan":
                if not closing:
                    self.show_transfer_recovery(result)
            elif kind == "transfer_recovery":
                if not closing:
                    self.finish_transfer_recovery(result)
        self._sync_workflow_controls()
        self.after(30, self._poll_job_results)

    def _restore_job_controls(self):
        self.btn_execute.config(state="normal")
        self.btn_export_plan.config(state="normal" if self.reviewed_plan is not None else "disabled")
        for button in (self.btn_preview, self.btn_undo, self.scan_nested_btn, self.btn_recover):
            button.config(state="normal")
        self.nested_select_all_button.configure(
            state="normal" if self.nested_tree.get_children() else "disabled",
        )
        self._nested_selection_changed()
        self.cb_backup.config(state="normal")
        self.btn_cancel.config(state="disabled")

    def _release_cleanup_lease(self):
        lease = self.__dict__.get("_cleanup_lease")
        if lease is not None:
            lease.release()
            self._cleanup_lease = None

    def scan_transfer_recovery(self):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return
        root = self.library_dir_var.get().strip()
        self._recovery_checked_transfers = bool(root and os.path.isdir(root))
        self._recovery_scan_stop = threading.Event()
        self.btn_recover.config(state="disabled")
        self._start_job(
            "recovery_scan",
            lambda: sorter_engine.find_library_recovery(
                root if self._recovery_checked_transfers else None,
                stop=self._recovery_scan_stop.is_set,
            ),
        )

    def stop_recovery_scan(self):
        stop = getattr(self, "_recovery_scan_stop", None)
        if stop is not None:
            stop.set()
            self.btn_cancel.configure(state="disabled")
            self.progress_text_var.set("Stopping the recovery check…")
            parent = self.winfo_toplevel()
            button = getattr(parent, "_history_recovery_stop", None)
            if button is not None and button.winfo_exists():
                button.configure(state="disabled")
                parent._history_recovery_status.configure(text="Stopping the recovery check…")

    def show_transfer_recovery(self, journals):
        self._restore_job_controls()
        parent = self.winfo_toplevel()
        history = getattr(parent, "_history_window", None)
        if history is not None and history.winfo_exists():
            parent = history
        if not journals:
            self.progress_text_var.set(
                "No unfinished changes found." if self._recovery_checked_transfers else
                "No unfinished tag saves found; file transfers were not checked."
            )
            show_notice(
                parent, "Recovery check",
                "No unfinished changes found." if self._recovery_checked_transfers else
                "No unfinished tag saves found. Choose an existing library folder to check file transfers.",
            )
            return
        change_word = "change" if len(journals) == 1 else "changes"
        self.progress_text_var.set(f"Found {len(journals):,} recovery {change_word}.")
        for journal in journals:
            self.write_console_message(f"Recovery file: {journal}")
        if ask_confirm(
            parent, "Retry recovery?",
            f"Found {len(journals):,} recovery {change_word}. Close Live and other library-manager windows first.\n\n"
            + ("" if self._recovery_checked_transfers else
               "Only tag saves were checked; choose an existing library folder to check file transfers.\n\n")
            + "Changes that did not finish will be rolled back. Completed changes are kept. "
            "Files that have changed or conflict are left for review. Newer changes also update library search "
            "and undo history; rescan the Library after tag recovery. Keep backups. Once recovery starts, "
            "it cannot be stopped safely; wait for it to finish.",
            "Retry recovery",
        ):
            self.btn_recover.config(state="disabled")
            self._start_job("transfer_recovery", lambda: sorter_engine.recover_library_changes(journals))

    def finish_transfer_recovery(self, result):
        self._restore_job_controls()
        parent = self.winfo_toplevel()
        parent.event_generate("<<LibraryChanged>>", when="tail")
        history = getattr(parent, "_history_window", None)
        if history is not None and history.winfo_exists():
            parent = history
        for error in result["errors"]:
            self.write_console_message(f"Recovery needs attention: {error}")
        heading = "Recovery needs review" if result["errors"] else "Recovery finished"
        self.progress_text_var.set(heading)
        recovered = result["recovered"]
        change_word = "change" if recovered == 1 else "changes"
        show_notice(
            parent, heading,
            f"Processed {recovered:,} unfinished file or tag {change_word}; "
            f"kept {result.get('committed_tags', 0):,} completed tag save(s); "
            f"{len(result['errors']):,} need review.\n"
            "Library search and undo history were updated for newer transfers. Rescan the Library "
            "after tag recovery. Unresolved recovery data and audio were kept.",
            heading=heading,
        )

    def _sort_nested_suggestions(self, column):
        self._nested_sort_reverse = (
            not self._nested_sort_reverse if self._nested_sort_column == column else False
        )
        self._nested_sort_column = column
        self._nested_page = 0
        for heading in ("Source", "Destination", "Reason"):
            self.nested_tree.heading(
                heading,
                text=(f"{heading} {'v' if self._nested_sort_reverse else '^'}"
                      if heading == column else f"{heading} <>"),
            )
        self.show_nested_suggestions(self.nested_repair_suggestions)

    def _change_nested_page(self, offset):
        self._nested_page += offset
        self.show_nested_suggestions(self.nested_repair_suggestions)

    def _remember_nested_selection(self):
        shown = {
            tuple(self.nested_tree.item(item, "values"))
            for item in self.nested_tree.get_children()
        }
        self._nested_selected.difference_update(shown)
        self._nested_selected.update(
            tuple(self.nested_tree.item(item, "values"))
            for item in self.nested_tree.selection()
        )

    def _nested_selection_changed(self, _event=None):
        self._remember_nested_selection()
        self.repair_selected_nested_btn.configure(
            state="normal" if self._nested_selected and not self.has_pending_job() else "disabled",
        )

    def show_nested_suggestions(self, suggestions):
        if suggestions is not self.nested_repair_suggestions:
            self._nested_page = 0
            self._nested_selected.clear()
        else:
            self._remember_nested_selection()
        self.nested_repair_suggestions = suggestions
        self._nested_selected.intersection_update(
            (item["source"], item["destination"], item["reason"]) for item in suggestions
        )
        self.nested_tree.delete(*self.nested_tree.get_children())
        visible = suggestions
        if self._nested_sort_column:
            column = self._nested_sort_column.lower()
            visible = sorted(
                suggestions, key=lambda item: item[column].casefold(),
                reverse=self._nested_sort_reverse,
            )
        selected_items = []
        count = len(suggestions)
        self._nested_page = max(0, min(self._nested_page, max(0, (count - 1) // 500)))
        start = self._nested_page * 500
        for suggestion in visible[start:start + 500]:
            values = (suggestion["source"], suggestion["destination"], suggestion["reason"])
            item = self.nested_tree.insert(
                "", "end",
                values=values,
            )
            if values in self._nested_selected:
                selected_items.append(item)
        self.nested_tree.selection_set(selected_items)
        self.repair_selected_nested_btn.configure(
            state="normal" if self._nested_selected and not self.has_pending_job() else "disabled",
        )
        self.nested_select_all_button.configure(state="normal" if count else "disabled")
        if count > 500:
            self.nested_pager.pack(fill="x", padx=10, pady=(0, 5))
            self.nested_previous.config(state="normal" if self._nested_page else "disabled")
            self.nested_next.config(state="normal" if start + 500 < count else "disabled")
        else:
            self.nested_pager.pack_forget()
        self.scan_nested_btn.config(
            state="normal",
            bg=gui_theme.THEME["btn_secondary"] if suggestions else gui_theme.THEME["btn_primary"],
            fg=gui_theme.THEME["fg_light"] if suggestions else gui_theme.THEME["btn_primary_fg"],
        )
        if suggestions:
            self.repair_nested_btn.config(
                state="normal", bg=gui_theme.THEME["btn_primary"],
                fg=gui_theme.THEME["btn_primary_fg"]
            )
        else:
            self.repair_nested_btn.config(
                state="disabled", bg=gui_theme.THEME["btn_secondary"],
                fg=gui_theme.THEME["fg_muted"]
            )
        self.nested_status_lbl.config(
            text=(
                f"Found {count:,} files; showing {start + 1:,}–{min(start + 500, count):,}."
                if count > 500 else
                f"Found {count:,} files to fix." if count else "No repeated folders found."
            )
        )
        self.progress_text_var.set(self.nested_status_lbl.cget("text"))

    def repair_nested_folders(self, *, selected_only=False):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return
        if not self.nested_repair_suggestions:
            return
        suggestions = self.nested_repair_suggestions
        if selected_only:
            self._remember_nested_selection()
            suggestions = [
                item for item in suggestions
                if (item["source"], item["destination"], item["reason"]) in self._nested_selected
            ]
            if not suggestions:
                return
        approved = messagebox.askyesno(
            "Confirm Nested Folder Repair",
            f"Move {'the selected' if selected_only else 'all'} {len(suggestions):,} "
            "file(s) to the proposed locations?\n\n"
            "Existing files will never be overwritten. Files with collisions will be skipped.",
            icon="warning", parent=self,
        )
        if not approved:
            return
        suggestions = list(suggestions)
        cancel_event = threading.Event()
        self._nested_repair_cancel = cancel_event
        total = len(suggestions)

        def work():
            processed = 0

            def progress(completed, count):
                nonlocal processed
                processed = completed
                self.write_console_message(JobProgress(
                    "Repeated-folder repair", "Repairing files", completed, count,
                ))

            results = sorter_engine.repair_nested_folder_files(
                suggestions, cancel_event=cancel_event, progress_callback=progress,
            )
            return results, processed, total

        if not self._start_job("nested_repair", work, cancel=cancel_event.set):
            self._nested_repair_cancel = None
            return
        self.scan_nested_btn.config(state="disabled")
        self.repair_nested_btn.config(state="disabled")
        self.repair_selected_nested_btn.config(state="disabled")
        self.nested_select_all_button.config(state="disabled")
        self.progress_bar.configure(mode="determinate", value=0)
        self.progress_text_var.set(f"Repairing files: 0 of {total:,}.")
        self.nested_status_lbl.config(text="Repairing files. Stop after the current file if needed.")
        self.btn_cancel.configure(command=self.stop_nested_repair, text="Stop", state="normal")
        self._sync_workflow_controls()

    def stop_nested_repair(self):
        if self._nested_repair_cancel is not None:
            self._nested_repair_cancel.set()
            self.btn_cancel.configure(state="disabled")
            self.progress_text_var.set("Stopping after the current file finishes…")

    def finish_nested_repair(self, results, processed, total):
        moved = set(results["moved_paths"])
        self.nested_repair_suggestions[:] = [
            item for item in self.nested_repair_suggestions if item["source"] not in moved
        ]
        self.show_nested_suggestions(self.nested_repair_suggestions)
        self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
        self.write_console_message(
            f"Folder repair {'stopped' if processed < total else 'finished'}: "
            f"{results['moved']:,} files moved, "
            f"{results['skipped']:,} skipped, {len(results['errors']):,} errors."
        )
        if results["errors"]:
            self.write_console_message("First item needing attention: " + results["errors"][0])
        message = (
            f"{'Stopped' if processed < total else 'Finished'}: "
            f"processed {processed:,} of {total:,}; moved {results['moved']:,}; skipped {results['skipped']:,}; "
            f"{len(results['errors']):,} need review; {len(self.nested_repair_suggestions):,} remain."
        )
        self.nested_status_lbl.configure(text=message)
        self.progress_text_var.set(message)

    def write_console_message(self, feedback_string):
        self._console_messages.put(feedback_string)

    def update_progress_from_status(self, status):
        if isinstance(status, JobProgress):
            self.progress_text_var.set(format_progress(status))
            self.progress_bar["value"] = status.completed * 100 / status.total
        elif status.startswith((
            "Scanning the Library",
            "Searching for repeated folders",
            "Checking for unfinished file changes",
            "Restoring unfinished file changes",
            "Returning files to their original folders",
            "Preparing a library backup",
            "Backing up library files",
            "Reading Ableton tags",
            "Planning where each file will go",
            "Removing empty folders",
            "Starting organization",
        )):
            self.progress_text_var.set(status)
        elif (
            status in {"Organization complete.", "Import complete."}
            or "cancelled" in status.lower()
        ):
            self.progress_text_var.set("")

    def trigger_instant_volume_safeguard_check(self):
        target_path = self.library_dir_var.get().strip()
        if target_path != self._volume_notice_target:
            self._volume_notice_target = target_path
            self._volume_warning = ""
            self._refresh_safety_notice()
        if not target_path or not os.path.exists(target_path):
            return
        if self._volume_thread is not None:
            return
        if not self._volume_warning:
            self._volume_warning = "Checking library size…"
            self._refresh_safety_notice()
        self._volume_thread = threading.Thread(
            target=self.evaluate_folder_mass_asynchronously, args=(target_path,), daemon=True,
        )
        self._volume_thread.start()
        self.after(50, self._finish_volume_check)

    def _finish_volume_check(self):
        try:
            target, result, error = self._volume_results.get_nowait()
        except queue.Empty:
            self.after(50, self._finish_volume_check)
            return
        self._volume_thread = None
        if target != self.library_dir_var.get().strip():
            self.trigger_instant_volume_safeguard_check()
            return
        self._volume_notice_target = target
        if error is not None:
            self._volume_warning = f"Library size could not be checked completely: {error}"
            self._refresh_safety_notice()
        elif result[2]:
            self.render_high_volume_warning_modal(*result)
        else:
            self._volume_warning = ""
            self._refresh_safety_notice()

    def strip_text_highlights(self):
        try:
            self.ent_src.selection_clear()
            self.ent_src.xview_moveto(0)
        except Exception:
            pass

    def select_library_directory(self):
        current_typed_path = self.library_dir_var.get().strip()
        starting_dir = current_typed_path if (current_typed_path and os.path.exists(current_typed_path)) else None
        
        selected = filedialog.askdirectory(
            parent=self, title="Choose the library folder to organize", initialdir=starting_dir,
        )
        if selected:
            app = self.winfo_toplevel()
            if hasattr(app, "set_active_library"):
                app.set_active_library(selected)
            else:
                self.set_active_library_path(selected)

    def prepopulate_user_library_path(self):
        if self.library_dir_var.get().strip():
            return
        resolved_library_path = gui_theme.USER_LIBRARY_PATH

        self.set_active_library_path(resolved_library_path, check_safety=False)

    def set_active_library_path(self, path, *, check_safety=True):
        self.ent_src.config(state="normal")
        self.library_dir_var.set(os.path.normpath(path))
        self.ent_src.config(state="readonly")
        self.update_backup_location()
        self.strip_text_highlights()
        if check_safety:
            self.trigger_instant_volume_safeguard_check()
        self.check_for_new_learned_rules_intercept()

# tab_organize.py - Piece 3: Thread-Safe Zip Archivers & Storage Mass Calculators
    def preview_cleanup(self):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return
        target_path = self.library_dir_var.get().strip()
        if not target_path or not os.path.exists(target_path):
            messagebox.showerror("Routing Fault", "Please select a valid user library path first.")
            return
        if not gui_theme.library_job_available(self, "Cleanup preview"):
            return
        self._invalidate_review()
        for button in (self.btn_execute, self.btn_preview, self.btn_undo, self.btn_export_plan):
            button.config(state="disabled")
        self.btn_cancel.config(state="normal")
        self.progress_bar["value"] = 0
        self.wipe_console_log()
        self.write_console_message("Previewing cleanup. Nothing will be moved or indexed…")
        clean_target = os.path.normpath(target_path)
        self.preview_sorter = sorter_engine.ParallelLibrarySorter(
            src_path=clean_target, dest_path=clean_target, window_el=self,
            update_status_callback=self.write_console_message,
            result_callback=self.show_preview_results, copy_mode=False, preview_only=True
        )
        self.preview_running = True
        self._preview_settings = self._settings_snapshot()
        self.preview_sorter.start_parallel_sort()

    def show_preview_results(self, result: JobResult):
        if getattr(self.winfo_toplevel(), "_closing", False) is True:
            self.preview_running = False
            return
        self.btn_cancel.config(state="disabled")
        self.preview_running = False
        self.btn_preview.config(state="normal")
        self.btn_undo.config(state="normal")
        errors = self.preview_sorter.operation_errors
        cancelled = result.outcome == JobOutcome.CANCELLED
        has_errors = (
            result.error_count > 0
            or result.outcome in {JobOutcome.PARTIAL, JobOutcome.FAILED}
        )
        plan = getattr(self.preview_sorter, "reviewed_plan", None)
        if (
            has_errors or cancelled or not isinstance(plan, dict)
            or self._preview_settings != self._settings_snapshot()
        ):
            self.progress_bar["value"] = 0
            self.reviewed_plan = None
            self._reviewed_settings = None
            self.btn_export_plan.config(state="disabled")
            self.btn_execute.config(state="normal")
            self._sync_workflow_controls()
            self.progress_text_var.set(
                "Preview incomplete; no files moved. Retry or organize directly."
            )
            for failure in errors[:25]:
                self.write_console_message(
                    f"PREVIEW ERROR [{failure['operation']}] {failure['source']}: {failure['error']}"
                )
            show_notice(
                self.winfo_toplevel(), "Preview incomplete",
                "The preview is incomplete because it was cancelled or files could not be checked. "
                "No files were moved. Review the activity log, then retry or organize directly.",
                heading="Preview incomplete",
            )
            return
        self.reviewed_plan = plan
        self._reviewed_settings = self._settings_snapshot()
        self.btn_execute.config(state="normal")
        self.btn_export_plan.config(state="normal")
        self.progress_text_var.set("Preview complete. You can organize using this plan or save it.")
        self.progress_bar["value"] = 100
        records = self.preview_sorter.preview_records
        moves = [r for r in records if os.path.normpath(os.path.dirname(r["source"])) != os.path.normpath(r["destination"])]
        duplicates = sum(record.get("action") == "duplicate" for record in moves)
        renames = sum(record.get("collision") == "rename" for record in moves)
        repeated_moves = sum(bool(record.get("repeated_folder_repair")) for record in moves)
        repeated_collisions = [
            record for record in getattr(self.preview_sorter, "skipped_records", ())
            if record.get("reason") == "repeated_folder_collision"
        ]
        for record in moves[:100]:
            destination = record.get("destination_path", os.path.join(record["destination"], record["filename"]))
            self.write_console_message(
                f"{record.get('action', 'move')}: {record['source']} -> {destination} "
                f"(collision: {record.get('collision', 'none')})"
            )
        for record in repeated_collisions[:100]:
            self.write_console_message(
                f"Repeated folder left unchanged: {record['source']} "
                f"(destination already in use: {record['destination']})"
            )
        if len(repeated_collisions) > 100:
            self.write_console_message("Showing the first 100 repeated-folder collisions. Save the plan for the complete list.")
        if len(moves) > 100:
            self.write_console_message(f"Showing the first 100 of {len(moves):,} planned file operations.")
        already_organized = sum(
            1 for record in getattr(self.preview_sorter, "skipped_records", ())
            if record.get("reason") == "already_organized"
        )
        in_place = len(records) - len(moves) + already_organized
        checked = len(records) + already_organized + len(repeated_collisions)
        self.plan_summary_var.set(
            f"{len(moves):,} planned operations · {duplicates:,} duplicates · "
            f"{renames:,} renamed collisions · {in_place:,} already organized.\n"
            f"{repeated_moves:,} repeated-folder files to move; "
            f"{len(repeated_collisions):,} left for review because a destination is in use.\n"
            "The preview is optional. Use Save plan to save the complete plan."
        )
        self._sync_workflow_controls()
        scope_note = (
            f"Reviewed {checked:,} files for this plan; some files "
            "(such as .asd analysis files) are left alone. "
        )
        evidence_records = [
            record
            for record in records if record.get("tag_suggestion")
        ]
        for record in evidence_records[:100]:
            self.write_console_message(
                f"{record['source']}\n    {tag_evidence.describe_preview_evidence(record)}"
            )
        if len(evidence_records) > 100:
            self.write_console_message(
                f"Showing the first 100 of {len(evidence_records):,} manual Live-tag recommendations."
            )
        evidence_cards = [(
            f"{len(evidence_records):,} manual Live-tag recommendations",
            "Exact tags, alternatives and conflicts are shown in the activity log below "
            "(first 100). These are review-only; they do not change this cleanup plan."
        )] if evidence_records else []
        if repeated_collisions:
            evidence_cards.insert(0, (
                f"{len(repeated_collisions):,} repeated-folder files left in place",
                "Their destination is already in use. Review the paths in Activity; nothing is overwritten.",
            ))
        held = tag_review_dialog.held_records(plan)
        if held:
            evidence_cards.insert(0, tag_review_dialog.summary_card(held))
        library_root = os.path.normpath(self.library_dir_var.get().strip())
        buttons = [("Review…", "review"), ("Close", False)] if held else [("Close", False)]
        if not moves:
            message = (
                f"No moves are planned for the {checked:,} files reviewed. "
                "Some files (such as .asd analysis files) are not counted. "
                "Any tag recommendations are review-only and do not change the routing plan."
            )
            if not held:
                show_notice(self.winfo_toplevel(), "Preview", message,
                            heading="No planned moves", cards=evidence_cards)
                return
            choice = themed_dialog(
                self.winfo_toplevel(), "Preview", message,
                buttons, default=False, heading="No planned moves", cards=evidence_cards
            )
            if choice == "review":
                tag_review_dialog.open_tag_review(self.winfo_toplevel(), held, library_root)
            return
        groups = {}
        for record in moves:
            try:
                label = os.path.relpath(record["destination"], library_root)
            except ValueError:
                label = record["destination"]
            groups.setdefault(label, []).append(
                os.path.basename(record.get("destination_path", record["filename"]))
            )
        ordered = sorted(groups.items(), key=lambda item: -len(item[1]))
        cards = [
            (f"{label}  -  {len(names):,} file{'s' if len(names) != 1 else ''}",
             "e.g. " + ", ".join(names[:3]))
            for label, names in ordered[:8]
        ]
        if len(ordered) > 8:
            rest = sum(len(names) for _label, names in ordered[8:])
            cards.append((f"{len(ordered) - 8} more folders  -  {rest:,} files", ""))
        cards.extend(evidence_cards)

        def present(misfits):
            shown = list(cards)
            if misfits:
                shown.insert(0, self._misfit_card(misfits))
            choice = themed_dialog(
                self.winfo_toplevel(), "Preview of cleanup",
                f"{len(moves) - duplicates:,} files would move; {duplicates:,} identical duplicates would merge "
                f"with undo recovery; {renames:,} files need renamed destinations; "
                f"{in_place:,} are already in place. {repeated_moves:,} moves correct repeated folders; "
                f"{len(repeated_collisions):,} repeated-folder files stay where they are because "
                "their destination is in use. " + scope_note +
                "Audio and sidecars have not been changed. Exact names are in the activity log (first 100). "
                "Apply will verify that the reviewed files, destinations and settings are unchanged. "
                "A mismatch stops the cleanup before writes. Every move is logged for recovery.",
                buttons, default=False,
                heading="Here is what would happen", cards=shown
            )
            if choice == "review":
                tag_review_dialog.open_tag_review(self.winfo_toplevel(), held, library_root)

        self._check_plan_sounds(moves, library_root, present)

    def _misfit_card(self, misfits):
        lines = [
            f"{item['folder']}: {item['checked'] - item['agree']:,} of {item['checked']:,} checked sound more "
            f"like {item['other']}" for item in misfits[:3]
        ]
        if len(misfits) > 3:
            lines.append(f"and {len(misfits) - 3:,} more folders (see Activity)")
        for item in misfits:
            self.write_console_message(
                f"Sound check: sounds headed to {item['folder']} mostly sound like {item['other']} "
                f"({item['checked'] - item['agree']:,} of {item['checked']:,} fingerprinted)."
            )
        return (
            f"{len(misfits):,} planned folder{'s' if len(misfits) != 1 else ''} may not fit by sound",
            "; ".join(lines) + ". This doesn't change the plan. Listen in the Library; if a name or tag "
            "is wrong, fix it and preview again.",
        )

    def _check_plan_sounds(self, moves, library_root, present):
        """Compare planned one-shot destinations with fingerprints before showing the preview; skippable."""
        if not sound_match_dialog.sound_match.fingerprints_exist() or not sound_match_dialog.sound_match.plan_targets(
                moves, library_root):
            present(())
            return
        results = queue.Queue()
        state = {"done": False}

        def work():
            try:
                results.put(sound_match_dialog.sound_match.plan_misfits(moves, library_root))
            except Exception as error:  # A failed hint must never block the preview.
                results.put(error)

        def finish(misfits):
            if state["done"]:
                return
            state["done"] = True
            self.preview_running = False
            self.progress_bar.stop()
            self.progress_bar.configure(mode="determinate")
            self.progress_bar["value"] = 100
            self.btn_cancel.configure(command=self.cancel_running_job, text="Cancel", state="disabled")
            self.btn_preview.config(state="normal")
            self._sync_workflow_controls()
            self.progress_text_var.set("Preview complete. You can organize using this plan or export it.")
            present(misfits)

        def poll():
            if state["done"] or not self.winfo_exists():
                return
            try:
                found = results.get_nowait()
            except queue.Empty:
                self.after(50, poll)
                return
            if isinstance(found, Exception):
                self.write_console_message(f"Sound check skipped: {found}")
                found = ()
            finish(found)

        if gui_theme.start_background_job(self, work) is None:
            present(())
            return
        self.preview_running = True
        self.btn_preview.config(state="disabled")
        self.progress_text_var.set("Checking planned sounds for audio matches…")
        self.progress_bar.configure(mode="indeterminate")
        self.progress_bar.start(40)
        self.btn_cancel.configure(command=lambda: finish(()), text="Skip sound check", state="normal")
        self.after(50, poll)

    def undo_last_cleanup(self):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return
        log_path = sorter_engine.latest_move_log()
        if not log_path:
            show_notice(self.winfo_toplevel(), "Undo", "There is no cleanup to undo.", heading="Nothing to undo")
            return
        count, created = sorter_engine.describe_move_log(log_path)
        if not ask_confirm(
            self.winfo_toplevel(), "Undo last cleanup?",
            f"Move {count:,} files from the cleanup on {created} back to where they were?\n\n"
            "Files that were changed or moved since then are skipped, and nothing is overwritten.",
            "Undo cleanup"
        ):
            return
        for button in (self.btn_execute, self.btn_preview, self.btn_undo):
            button.config(state="disabled")
        self._start_job(
            "undo",
            lambda: sorter_engine.undo_move_log(
                log_path,
                progress=lambda done, total: self.write_console_message(
                    JobProgress("Undo", "Moving back", done, total)
                ),
            ),
        )

    def finish_undo(self, result):
        self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
        for button in (self.btn_execute, self.btn_preview, self.btn_undo):
            button.config(state="normal")
        message = f"{result['restored']:,} files moved back."
        if result["skipped"]:
            message += (
                f"\n{result['skipped']:,} could not be restored because the original folder is occupied, "
                "a file is missing, or a file changed. These items are kept so you can retry."
            )
        if result["errors"]:
            message += f"\n{len(result['errors'])} failed; see the activity log."
            for error in result["errors"][:25]:
                self.write_console_message(f"Undo needs attention: {error}")
        self.progress_text_var.set(
            "Undo needs review." if result["errors"] or result["skipped"] else "Undo complete."
        )
        self.write_console_message(message.replace("\n", " "))
        heading = "Undo needs review" if result["errors"] or result["skipped"] else "Undo finished"
        show_notice(self.winfo_toplevel(), heading, message, heading=heading)

    def organize_when_ready(self):
        """Organize now, or after first fingerprinting finishes so moved sounds aren't read twice."""
        sound_match_dialog.after_fingerprinting(
            self, "Organize now", sound_match_dialog.moving_reason("Organizing"),
            self.execute_library_restructure, start_automatically=False,
        )

    def execute_library_restructure(self):
        if self.has_pending_job() or getattr(self.winfo_toplevel(), "_closing", False):
            return
        target_path = self.library_dir_var.get().strip()
        if not target_path or not os.path.exists(target_path):
            messagebox.showerror("Routing Fault", "Please select a valid user library path before launching execution threads.")
            return
        approved_plan = None
        if self.reviewed_plan is not None and self._reviewed_settings == self._settings_snapshot():
            approved_plan = self.reviewed_plan
        elif self.reviewed_plan is not None:
            self._invalidate_review()
            messagebox.showwarning(
                "Preview is stale",
                "The old preview won't be used. Organize now will plan and move files using the current settings.",
                parent=self,
            )
        if not ask_confirm(
            self.winfo_toplevel(), "Organize library now?",
            f"Library: {target_path}\n\n"
            + (
                "The reviewed plan will be applied. Changed files or settings stop the cleanup before it writes. "
                if approved_plan is not None else
                "Destinations will be planned and files moved in one pass using the current settings. "
            )
            + "Files in repeated folders, including non-audio files, may move to remove repeated folder names. "
            "Existing destinations are not overwritten. Use Preview changes to review moves first. "
            "Moving files can affect projects or presets that reference them. "
            "Completed moves can be undone from History / Recovery.",
            "Organize now"
        ):
            return
        lease = gui_theme.claim_library_job(self, "Library backup and cleanup")
        if lease is None:
            return
        self._cleanup_lease = lease

        self.btn_execute.config(state="disabled")
        self.btn_export_plan.config(state="disabled")
        self.btn_preview.config(state="disabled")
        self.btn_undo.config(state="disabled")
        self.cb_backup.config(state="disabled")
        self.progress_bar["value"] = 0
        self.wipe_console_log()

        if self.backup_required_var.get():
            self.write_console_message("Creating a backup before organizing…")
            target_dest = self.get_backup_directory(target_path)
            self.write_console_message(f"Backup location: {target_dest}")
            self._approved_plan_after_backup = approved_plan
            self._start_job(
                "backup",
                lambda: self.run_safeguard_archiver_thread(target_path),
            )
        else:
            self.kickoff_sorting_engine(target_path, approved_plan)

    def evaluate_folder_mass_asynchronously(self, target_path):
        """Count the complete library so the safety notice reports actual totals."""
        total_bytes = 0
        local_files_count = 0
        try:
            stack = [os.path.normpath(target_path)]
            while stack:
                current_dir = stack.pop()
                with os.scandir(current_dir) as scandir_iterator:
                    for entry in scandir_iterator:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name != "Ableton Folder Info":
                                stack.append(os.path.normpath(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            if not entry.name.startswith("._") and entry.name != "desktop.ini":
                                total_bytes += entry.stat().st_size
                                local_files_count += 1
        except OSError as error:
            self._volume_results.put((target_path, None, error))
        else:
            gigabytes_mass = total_bytes / (1024 ** 3)
            is_massive_structure = local_files_count > 15000 or total_bytes > (100 * 1024 ** 3)
            self._volume_results.put((
                target_path, (gigabytes_mass, local_files_count, is_massive_structure), None,
            ))

    def render_high_volume_warning_modal(self, gigabytes_mass, local_files_count, is_massive_structure=False):
        """Shows a persistent inline warning instead of interrupting the user's workflow."""
        self._volume_warning = (
            f"Large library detected ({local_files_count:,} files, approximately "
            f"{gigabytes_mass:.1f} GB). A backup may take some time and needs extra disk space."
        )
        self._refresh_safety_notice()

    @performance_log.timed("library_backup", lambda result, self, *args, **kwargs: {
        "files": self._performance_backup_files,
        "source_bytes": self._performance_backup_bytes,
    })
    def run_safeguard_archiver_thread(self, target_path):
        backup_dir = self.get_backup_directory(target_path)
        if os.path.commonpath((os.path.abspath(target_path), os.path.abspath(backup_dir))) == os.path.abspath(target_path):
            raise ValueError("Choose a library whose backup directory is outside the library.")
        os.makedirs(backup_dir, exist_ok=True)
        descriptor, archive_full_path = tempfile.mkstemp(
            prefix="User_Library_Backup_", suffix=".zip", dir=backup_dir
        )
        os.close(descriptor)
        try:
            self.write_console_message("Backing up library files…")
            local_files_to_pack = []
            stack = [os.path.normpath(target_path)]
            while stack:
                current_dir = stack.pop()
                with os.scandir(current_dir) as entries:
                    for entry in entries:
                        if entry.is_symlink():
                            raise ValueError(f"Backup cannot safely include linked content: {entry.path}")
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(os.path.normpath(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            local_files_to_pack.append((entry.path, sorter_engine._file_identity(entry.path)))
            self._performance_backup_files = len(local_files_to_pack)
            self._performance_backup_bytes = sum(identity["size"] for _, identity in local_files_to_pack)
            with zipfile.ZipFile(archive_full_path, "w", zipfile.ZIP_STORED, allowZip64=True) as archive:
                for index, (path, identity) in enumerate(local_files_to_pack, 1):
                    if sorter_engine._file_identity(path) != identity:
                        raise ValueError(f"File changed during backup: {path}")
                    archive.write(path, os.path.relpath(path, target_path))
                    if index % 1000 == 0 or index == len(local_files_to_pack):
                        self.write_console_message(
                            JobProgress(
                                "Backup", "Backing up", index, len(local_files_to_pack),
                            )
                        )
            with zipfile.ZipFile(archive_full_path) as archive:
                expected_names = {os.path.relpath(path, target_path).replace(os.sep, "/") for path, _identity in local_files_to_pack}
                if len(archive.infolist()) != len(expected_names) or set(archive.namelist()) != expected_names:
                    raise OSError("Backup archive does not contain every selected file exactly once.")
                if archive.testzip() is not None:
                    raise OSError("Backup archive integrity check failed.")
                for path, identity in local_files_to_pack:
                    with archive.open(os.path.relpath(path, target_path).replace(os.sep, "/")) as contents:
                        if hashlib.file_digest(contents, "sha256").hexdigest() != identity["sha256"]:
                            raise OSError(f"Backup bytes differ from source: {path}")
                    if sorter_engine._file_identity(path) != identity:
                        raise ValueError(f"File changed during backup: {path}")
            self.write_console_message(
                f"Backup verified: {len(local_files_to_pack):,} files, including Ableton metadata."
            )
            return target_path, archive_full_path
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            try:
                os.remove(archive_full_path)
            except OSError as cleanup_error:
                raise OSError(
                    f"Backup failed ({error}); incomplete archive could not be removed: "
                    f"{archive_full_path}: {cleanup_error}"
                ) from error
            raise OSError(f"Backup incomplete; cleanup did not start: {error}") from error

    def get_backup_directory(self, target_path):
        """Keep backups beside, not inside, the library for visibility and safe rescans."""
        parent_dir = os.path.dirname(os.path.normpath(target_path))
        return os.path.join(parent_dir, "Ableton Library Backups")

    def update_backup_location(self):
        target_path = self.library_dir_var.get().strip()
        if target_path:
            self.backup_location_var.set(
                f"Backup location: {self.get_backup_directory(target_path)}"
            )
        else:
            self.backup_location_var.set("Backup location will appear after you choose a library.")

# tab_organize.py - Piece 4: Parallel Sorting Engine Activation & Reporting Matrices
    def write_backup_success_log(self, target_path, archive_full_path):
        self.write_console_message(f"Backup saved to:\n -> {archive_full_path}")
        self.kickoff_sorting_engine(
            target_path, getattr(self, "_approved_plan_after_backup", None),
        )

    def handle_backup_fault(self, target_path, error_string):
        self.btn_execute.config(state="normal")
        self.btn_export_plan.config(state="normal" if self.reviewed_plan is not None else "disabled")
        self.btn_preview.config(state="normal")
        self.btn_undo.config(state="normal")
        self.btn_cancel.config(state="disabled")
        self.cb_backup.config(state="normal")
        if getattr(self.winfo_toplevel(), "_closing", False):
            self.write_console_message(f"Backup failed; cleanup did not start: {error_string}")
            self.progress_text_var.set("Backup failed; organization did not start.")
            self._release_cleanup_lease()
            return
        self.progress_text_var.set("Backup failed; organization did not start.")
        proceed_regardless = messagebox.askyesno(
            "Backup failed",
            f"Could not create a backup:\n{error_string}\n\nContinue without a backup?",
            icon="warning",
        )
        if proceed_regardless:
            self.kickoff_sorting_engine(
                target_path, getattr(self, "_approved_plan_after_backup", None),
            )
        else:
            self._release_cleanup_lease()

    def kickoff_sorting_engine(self, target_path, approved_plan=None):
        if getattr(self.winfo_toplevel(), "_closing", False):
            self._release_cleanup_lease()
            return
        self._sort_pending = True
        for button in (self.btn_execute, self.btn_preview, self.btn_undo, self.btn_export_plan):
            button.config(state="disabled")
        self.cb_backup.config(state="disabled")
        clean_target = os.path.normpath(target_path.strip())
        self.progress_bar["value"] = 0
        self.progress_text_var.set("")
        self.write_console_message("Starting organization…")
        self.active_sorter = sorter_engine.ParallelLibrarySorter(
            src_path=clean_target, dest_path=clean_target, window_el=self,
            update_status_callback=self.write_console_message,
            result_callback=self.handle_execution_complete, copy_mode=False,
            approved_plan=approved_plan,
        )
        self.btn_cancel.config(state="normal")
        lease = self.__dict__.get("_cleanup_lease")
        self._cleanup_lease = None
        self.active_sorter.start_parallel_sort(job_lease=lease)

    def cancel_running_job(self):
        sorter = self.active_sorter if self.btn_execute.cget("state") == "disabled" and self.active_sorter else None
        sorter = getattr(self, "preview_sorter", None) if self.preview_running else sorter
        if not sorter:
            return
        if ask_confirm(
            self.winfo_toplevel(), "Stop now?",
            "Sound checks and transfers already in progress may finish. No new files will start. "
            "Completed moves stay where they are; use History / Recovery to undo them.",
            "Stop"
        ):
            sorter.cancel()
            self.btn_cancel.config(state="disabled")
            self.write_console_message("Stopping after sound checks and transfers in progress finish…")

    def handle_execution_complete(self, result: JobResult):
        tracking_stats = result.counts
        self._sort_pending = False
        if getattr(self.winfo_toplevel(), "_closing", False) is True:
            return
        self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
        import sound_match_dialog
        sound_match_dialog.fingerprint_automatically(self.winfo_toplevel())
        self.btn_cancel.config(state="disabled")
        self.reviewed_plan = None
        self._reviewed_settings = None
        self.btn_execute.config(state="normal")
        self.btn_export_plan.config(state="disabled")
        self.btn_preview.config(state="normal")
        self.btn_undo.config(state="normal")
        self.cb_backup.config(state="normal")
        self.progress_bar["value"] = 100
        
        was_cancelled = result.outcome == JobOutcome.CANCELLED
        operation_errors = self.active_sorter.operation_errors if self.active_sorter else []
        needs_review = bool(
            result.error_count
            or result.outcome in {JobOutcome.PARTIAL, JobOutcome.FAILED}
            or tracking_stats.get("Errors/Skipped Files", 0)
            or tracking_stats.get("Repeated folder collisions", 0)
        )
        if was_cancelled:
            outcome = "Organization stopped. Completed moves can be undone."
            if needs_review:
                outcome += " Some items need review; see Activity."
        elif needs_review:
            outcome = "Organization finished; some files need review. See Activity."
        else:
            outcome = "Organization complete."
        self.progress_bar["value"] = 0 if was_cancelled or needs_review else 100
        self.write_console_message(outcome)
        self.progress_text_var.set(outcome)
        self.plan_summary_var.set(outcome + " Preview is optional for remaining work.")
        lines = []
        if tracking_stats.get("Native Live Racks (.adg, .amxd, .alc, .adv)", 0) > 0: lines.append(f"• Native Racks: {tracking_stats['Native Live Racks (.adg, .amxd, .alc, .adv)']}")
        if tracking_stats.get("Synth Presets & Wavetables (.fxp, .vital)", 0) > 0: lines.append(f"• Presets: {tracking_stats['Synth Presets & Wavetables (.fxp, .vital)']}")
        if tracking_stats.get("Loops Separated by BPM & Key", 0) > 0: lines.append(f"• Loops Sorted: {tracking_stats['Loops Separated by BPM & Key']}")
        if tracking_stats.get("One-Shots Grouped by Drum Type", 0) > 0: lines.append(f"• One-Shots Filed: {tracking_stats['One-Shots Grouped by Drum Type']}")
        if tracking_stats.get(sorter_engine.DEMO_STAT, 0) > 0: lines.append(f"• Demo tracks: {tracking_stats[sorter_engine.DEMO_STAT]}")
        if tracking_stats.get("Repeated folder files moved", 0):
            lines.append(f"• Repeated-folder files moved: {tracking_stats['Repeated folder files moved']:,}")
        repeated_collisions = [
            record for record in (getattr(self.active_sorter, "skipped_records", None) or [])
            if record.get("reason") == "repeated_folder_collision"
        ]
        if repeated_collisions:
            lines.append(f"• Repeated-folder files left in place: {len(repeated_collisions):,}. See Activity.")
            for record in repeated_collisions[:100]:
                self.write_console_message(
                    f"Repeated folder left unchanged: {record['source']} "
                    f"(destination already in use: {record['destination']})"
                )
            if len(repeated_collisions) > 100:
                self.write_console_message(
                    "Showing the first 100 repeated-folder collisions. "
                    "Use Repeated-folder repair to review the remaining paths."
                )
        if tracking_stats.get("Errors/Skipped Files", 0):
            lines.append(f"Errors/Skipped Items: {tracking_stats['Errors/Skipped Files']}")
        if operation_errors:
            lines.append("• Review required: see the detailed file errors in the activity log.")
            for failure in operation_errors[:25]:
                self.write_console_message(
                    f"ERROR [{failure['operation']}] {failure['source']} -> "
                    f"{failure['destination'] or 'destination unavailable'}: {failure['error']}"
                )
            if len(operation_errors) > 25:
                self.write_console_message(
                    f"ERROR: {len(operation_errors) - 25} additional file errors omitted from the log."
                )
        summary = "\n".join([format_job_summary(result), *lines])

        try: master_window_container = self.nametowidget(".")
        except Exception:
            try: master_window_container = self.master
            except Exception: master_window_container = self.winfo_toplevel()

        self.bell()
        held = tag_review_dialog.held_records(
            getattr(self.active_sorter, "skipped_records", None) or [])
        if held:
            card = tag_review_dialog.summary_card(held)
            self.write_console_message(card[0] + ". Use Review in the summary to see them.")
            choice = themed_dialog(
                master_window_container, "Library cleanup", f"{outcome}\n\nSummary:\n{summary}",
                [("Review…", "review"), ("OK", None)], default=None,
                heading="Organize finished", cards=[card],
            )
            if choice == "review":
                tag_review_dialog.open_tag_review(
                    self.winfo_toplevel(), held,
                    os.path.normpath(self.library_dir_var.get().strip()),
                )
        else:
            notification = messagebox.showwarning if needs_review or was_cancelled else messagebox.showinfo
            notification("Library cleanup", f"{outcome}\n\nSummary:\n{summary}", parent=master_window_container)
        if self.status_lbl:
            self.status_lbl.config(
                text=outcome,
                fg=gui_theme.THEME["accent_gold"] if needs_review or was_cancelled else gui_theme.THEME["accent_neon"],
            )
