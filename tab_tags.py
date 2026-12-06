import os
import queue
import sys
import threading
import datetime
import tkinter as tk
from tkinter import ttk, filedialog
from tab_matrix import messagebox, ask_confirm, show_notice

import gui_theme
import sorter_engine
import ableton_tags
import live_catalog
from live_tag_batch import LiveTagBatchDialog
import live_tag_sync
import performance_log
from job_progress import undo_hint
import sound_match
import sound_match_dialog

from audio_preview import AudioPreview, AutoPlaySelection, autoplay_error_message
from audio_duration import DurationCheck, format_duration
from waveform_preview import OriginalSoundPreview, WaveformPreview


NO_TAGS_LABEL = "None"


class TagsTab(ttk.Frame):
    """Browses indexed sounds with auditioning and inline tag curation."""

    def __init__(self, parent, status_label_ref=None):
        super().__init__(parent)
        self.status_label_ref = status_label_ref
        self.search_var = tk.StringVar()
        self.live_tag_var = tk.StringVar()
        self.live_group_var = tk.StringVar(value="Sounds")
        self.tag_source_var = tk.StringVar(value="All tags")
        self.tag_group_var = tk.StringVar(value="All groups")
        self.tag_search_var = tk.StringVar()
        self._tag_browser_rows = []
        self._tag_browser_after_id = None
        self._live_refresh_queue = None
        self._catalog_queue = None
        self._catalog_cancel = None
        self._catalog_freshness = "Live catalog: not checked this session."
        self._live_batch_dialog = None
        self._live_vocabulary = ()
        self._live_vocabulary_database = None
        self._selected_vocabulary_database = None
        self._live_vocabulary_queue = None
        self._tag_suggestions_queue = None
        self._tag_suggestions_scope = None
        self._indexed_live_suggestions = ()
        self._tag_suggestions_revision = 0
        self.tag_suggestions_status = tk.StringVar(value="")
        self.monitor_live_var = tk.BooleanVar(value=True)
        self.freshness_var = tk.StringVar(
            value="Live tags have not been checked this session. Use Rescan library to find new or removed sounds."
        )
        self._metadata_baseline = None
        self._metadata_candidate = None
        self._metadata_root = None
        self._metadata_queue = None
        self._metadata_after_id = None
        self._last_metadata_sync = None
        self._last_full_scan = None
        self.favorites_only = False
        self.active_tag_filter = ""
        self._updating_browser_filters = False
        self._page_size = 250
        self._page_index = 0
        self._sort_column = "filename"
        self._sort_reverse = False
        self.selected_asset_var = tk.StringVar(value="No sound selected")
        self.selected_tags_var = tk.StringVar(value="")
        self.selection_count_var = tk.StringVar(value="No sounds selected")
        self.inspector_visible_var = tk.BooleanVar(value=True)
        self._asset_paths = {}
        self._selection_paths = set()
        self._selection_scope = None
        self._selection_revision = 0
        self._select_all_queue = None
        self._related_example = None
        self._listening_window = None
        self._related_query = ""
        self._related_tags = ()
        self._related_library_root = None
        self._related_epoch = 0
        self._related_page_data = None
        self._related_page_job = None
        self._related_job_key = None
        self._related_pending = None
        self._audio_preview = AudioPreview(self, on_status=self._set_status)
        self._auto_play = AutoPlaySelection(self._audio_preview)
        self.bind("<Unmap>", lambda e: self.stop_sound() if e.widget is self else None)
        self._refresh_running = False
        self._active_collection = "All sounds"
        self._cached_tags = []
        self._discovery_cache = None
        self._discovery_revision = 0
        self._cached_tag_scope = None
        self._rendered_tag_scope = None
        self._cached_total_count = 0
        self._collection_counts = {}
        self._static_counts = {}
        self._filtered_count = 0
        self._sidebar_loaded = False
        self._sidebar_loading = False
        self._sidebar_generation = 0
        self._tag_render_generation = 0
        self._tag_selection_generation = 0
        self._tag_render_after_id = None
        self._has_loaded = False
        self._build_ui()
        self._library_work_results = queue.Queue()
        self._library_work_after_id = self.after(30, self._finish_library_work)
        self._selection_summary_queue = None
        self._bloat_cleanup_queue = None
        self._quarantine_pending = False
        self._metadata_after_id = self.after(5000, self._poll_live_metadata)

    def ensure_loaded(self):
        """Loads the browser when the Library tab is first opened."""
        if not self._has_loaded:
            self._has_loaded = True
            self._render_results(load_sidebar=False)
            self._request_sidebar_load(gui_theme.USER_LIBRARY_PATH)
            self._check_durations()
            self._refresh_live_catalog(automatic=True)

    def _build_ui(self):
        theme = gui_theme.THEME
        header = tk.Frame(self, bg=theme["bg_dark"])
        header.pack(fill="x", padx=15, pady=(14, 4))
        tk.Label(
            header, text="Library", font=("Segoe UI", 12, "bold"),
            bg=theme["bg_dark"], fg=theme["fg_light"]
        ).pack(side="left")
        self.library_help_button = tk.Button(
            header, text="Library help…", command=self.show_library_help,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=0, padx=8,
            takefocus=True, activebackground=theme["btn_secondary_hover"],
            activeforeground=theme["fg_light"],
        )
        self.library_help_button.pack(side="right")
        tk.Label(
            header, text="Right-click a sound for actions.",
            font=("Segoe UI", 9), bg=theme["bg_dark"], fg=theme["fg_muted"]
        ).pack(side="right", padx=12)
        self._editable_content = ttk.Frame(self)
        self._editable_content.pack(fill="both", expand=True)
        search_controls = tk.Frame(self._editable_content, bg=theme["bg_dark"])
        search_controls.configure(
            bg=theme["bg_panel"], bd=0, highlightthickness=1, relief="flat",
            highlightbackground=theme["border"], highlightcolor=theme["border"]
        )
        search_controls.pack(fill="x", padx=15, pady=(8, 6), ipady=3)
        tk.Label(search_controls, text="Search", bg=theme["bg_panel"], fg=theme["fg_muted"]).pack(side="left", padx=(10, 0))
        self.search_entry = tk.Entry(
            search_controls, textvariable=self.search_var, width=26,
            bg=theme["bg_field"], fg=theme["fg_light"],
            highlightbackground=theme["border"], highlightcolor=theme["tag_enabled"], relief="flat", bd=0, highlightthickness=1,
            insertbackground=theme["fg_light"]
        )
        self.search_entry.pack(side="left", padx=6, fill="x", expand=True, ipady=2)
        self.search_entry.bind("<Return>", lambda _event: self._apply_filter())
        self.filter_button = tk.Button(
            search_controls, text="Apply filter", command=self._apply_filter,
            bg=theme["btn_primary"], fg=theme["btn_primary_fg"],
            activebackground=theme["btn_primary_hover"],
            activeforeground=theme["btn_primary_fg"], bd=1
        )
        self.filter_button.pack(side="left", padx=6)
        self.discovery_button = tk.Button(
            search_controls, text="More filters…", command=self._open_discovery_filters,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=1
        )
        self.discovery_button.pack(side="left", padx=4)

        view_controls = tk.Frame(self._editable_content, bg=theme["bg_dark"])
        view_controls.pack(fill="x", padx=15, pady=(0, 3))
        self.total_label = tk.Label(
            view_controls, text="", bg=theme["bg_dark"], fg=theme["fg_muted"]
        )
        self.total_label.pack(side="left")
        self.inspector_toggle = tk.Checkbutton(
            view_controls, text="Show details panel", variable=self.inspector_visible_var,
            command=self._toggle_inspector, bg=theme["bg_dark"],
            fg=theme["fg_light"], selectcolor=theme["bg_field"],
            activebackground=theme["bg_dark"], activeforeground=theme["fg_light"]
        )
        self.inspector_toggle.pack(side="right", padx=12)
        self.filter_chips = tk.Frame(self._editable_content, bg=theme["bg_dark"])
        self.filter_chips.pack(fill="x", padx=15, pady=(0, 4))
        self.related_bar = tk.Frame(self._editable_content, bg=theme["bg_panel"])
        self.related_text = tk.StringVar(value="")
        self.related_close = tk.Button(
            self.related_bar, text="Clear related", command=self._clear_related,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=1,
        )
        self.related_close.pack(side="right", padx=4)
        self.related_progress = ttk.Progressbar(
            self.related_bar, mode="indeterminate",
            style=gui_theme.green_progress_style(self.related_bar), length=70,
        )
        self.related_label = tk.Label(
            self.related_bar, textvariable=self.related_text, bg=theme["bg_panel"],
            fg=theme["fg_light"], anchor="w", justify="left", wraplength=600,
        )
        self.related_label.pack(side="left", fill="x", expand=True, padx=6, pady=4)
        self.related_label.bind(
            "<Configure>",
            lambda event: self.related_label.configure(wraplength=max(100, event.width - 4)),
        )
        self.related_comparison = tk.Frame(self._editable_content, bg=theme["bg_dark"])
        self.related_original = OriginalSoundPreview(
            self.related_comparison, on_play=self._play_related_original,
            on_seek=self._seek_related_original,
        )
        self.related_original.pack(fill="x")
        related_selected = tk.Frame(self.related_comparison, bg=theme["bg_dark"])
        related_selected.pack(fill="x", pady=(3, 0))
        related_selected_header = tk.Frame(related_selected, bg=theme["bg_dark"])
        related_selected_header.pack(fill="x")
        tk.Label(
            related_selected_header, text="Selected sound", anchor="w",
            bg=theme["bg_dark"], fg=theme["fg_light"], font=("Segoe UI", 9),
        ).pack(side="left", fill="x", expand=True)
        self.related_play_selected = tk.Button(
            related_selected_header, text="Play sound", command=self.play_selected_sound,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=10, font=("Segoe UI", 9, "bold"),
        )
        self.related_play_selected.pack(side="right", padx=(6, 0))
        self.related_waveform = WaveformPreview(related_selected, on_seek=self._seek_waveform)
        self.related_waveform.canvas.pack(fill="x")
        freshness = tk.Frame(self._editable_content, bg=theme["bg_dark"])
        freshness.pack(side="bottom", fill="x", padx=15, pady=(0, 6))
        freshness_controls = tk.Frame(freshness, bg=theme["bg_dark"])
        freshness_controls.pack(fill="x")
        self.rescan_button = tk.Button(
            freshness_controls, text="Rescan library", command=self.rescan_library,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"],
            activeforeground=theme["fg_light"], bd=1,
        )
        self.rescan_button.pack(side="right", padx=(8, 0))
        self.catalog_button = tk.Button(
            freshness_controls, text="Reload tags from Live", command=self._refresh_live_catalog,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=1,
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"],
        )
        self.catalog_button.pack(side="right", padx=(8, 0))
        self.monitor_live_check = tk.Checkbutton(
            freshness_controls, text="Auto-check saved tag edits", variable=self.monitor_live_var,
            command=self._monitor_toggled, bg=theme["bg_dark"], fg=theme["fg_light"],
            selectcolor=theme["bg_field"], activebackground=theme["bg_dark"],
            activeforeground=theme["fg_light"]
        )
        self.monitor_live_check.pack(side="left", padx=(0, 12))
        refresh_explanation = tk.Label(
            freshness,
            text="Automatic checks read tags saved with each sound. Reload tags from Live also reads "
                 "Live's automatic tags. Rescan library finds added or removed sounds.",
            bg=theme["bg_dark"], fg=theme["fg_muted"], anchor="w",
            font=("Segoe UI", 8), justify="left",
        )
        refresh_explanation.pack(fill="x", pady=(3, 0))
        refresh_explanation.bind(
            "<Configure>",
            lambda event: refresh_explanation.configure(wraplength=max(1, event.width)),
        )
        self.freshness_label = tk.Label(
            freshness, textvariable=self.freshness_var, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w", font=("Segoe UI", 8),
            wraplength=800, justify="left"
        )
        self.freshness_label.pack(fill="x", expand=True)
        self.freshness_label.bind(
            "<Configure>",
            lambda event: self.freshness_label.configure(wraplength=max(100, event.width - 4)),
        )
        # Automatic fingerprinting after scans: hidden until there is something to say.
        self.fingerprint_row = tk.Frame(freshness, bg=theme["bg_dark"])
        self.fingerprint_icon = tk.Label(
            self.fingerprint_row, image=gui_theme.fingerprint_icon(self), bg=theme["bg_dark"],
        )
        self.fingerprint_icon.pack(side="left", padx=(0, 6))
        self.fingerprint_button = tk.Button(
            self.fingerprint_row, text="Stop", command=self._fingerprint_action,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=1, font=("Segoe UI", 8),
        )
        self.fingerprint_progress = ttk.Progressbar(
            self.fingerprint_row, mode="determinate", length=110,
            style=gui_theme.green_progress_style(self.fingerprint_row),
        )
        self.fingerprint_text = tk.StringVar(master=self, value="")
        self.fingerprint_label = tk.Label(
            self.fingerprint_row, textvariable=self.fingerprint_text, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w", justify="left", font=("Segoe UI", 8), wraplength=600,
        )
        self.fingerprint_label.pack(side="left", fill="x", expand=True)
        self.fingerprint_label.bind(
            "<Configure>",
            lambda event: self.fingerprint_label.configure(wraplength=max(100, event.width - 4)),
        )
        self._fingerprint_after = None
        self._fingerprint_busy = False
        self._fingerprint_action_state = None
        self.winfo_toplevel().bind(
            sound_match_dialog.LISTENING_CHANGED, self._show_fingerprinting, add="+",
        )
        selection_bar = tk.Frame(self._editable_content, bg=theme["bg_dark"])
        selection_bar.pack(fill="x", padx=15, pady=(0, 5))
        tk.Label(
            selection_bar, textvariable=self.selection_count_var, bg=theme["bg_dark"],
            fg=theme["fg_muted"], anchor="w"
        ).pack(side="left")
        self._selection_buttons = {}
        for text, command in (
            ("Select all matching", self._select_all_matching),
            ("Clear selection", self._clear_selection),
        ):
            button = tk.Button(
                selection_bar, text=text, command=command,
                bg=theme["btn_secondary"], fg=theme["fg_light"], bd=1
            )
            button.pack(side="right", padx=(5, 0))
            self._selection_buttons[text] = button

        self.browser_panes = tk.PanedWindow(
            self._editable_content, orient="horizontal", bg=theme["bg_dark"], bd=0,
            sashwidth=7, sashrelief="flat", showhandle=False, opaqueresize=True
        )
        browser = self.browser_panes
        browser.pack(fill="both", expand=True, padx=15, pady=(0, 8))
        sidebar = tk.Frame(
            browser, bg=theme["bg_field"], width=200, bd=0, highlightthickness=1, relief="flat",
            highlightbackground=theme["border"], highlightcolor=theme["border"]
        )
        browser.add(sidebar, minsize=150, width=200, stretch="never")
        tk.Label(
            sidebar, text="Collections", bg=theme["bg_field"], fg=theme["fg_muted"],
            font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(fill="x", padx=10, pady=(6, 4))
        collection_frame = tk.Frame(sidebar, bg=theme["bg_field"])
        collection_frame.pack(fill="x", padx=5)
        self.collection_scrollbar = ttk.Scrollbar(collection_frame, orient="vertical")
        self.collection_scrollbar.pack(side="right", fill="y")
        self.collection_list = tk.Listbox(
            sidebar, height=3, bg=theme["bg_field"], fg=theme["fg_light"],
            selectbackground=theme["tag_enabled"], selectforeground="white",
            relief="flat", highlightthickness=0, activestyle="none",
            exportselection=False, yscrollcommand=self.collection_scrollbar.set
        )
        self.collection_list.pack(in_=collection_frame, side="left", fill="x", expand=True)
        self.collection_scrollbar.configure(command=self.collection_list.yview)
        self.collection_list.bind("<<ListboxSelect>>", self._collection_selected)
        tk.Label(
            sidebar, text="Tags", bg=theme["bg_field"], fg=theme["fg_muted"],
            font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(fill="x", padx=10, pady=(2, 4))
        tag_navigation = tk.Frame(sidebar, bg=theme["bg_field"])
        tag_navigation.pack(fill="x", padx=5)
        self.tag_source_picker = ttk.Combobox(
            tag_navigation, textvariable=self.tag_source_var, state="readonly",
            values=("All tags", "Live tags", "Generated tags"), width=15
        )
        self.tag_source_picker.pack(fill="x")
        self.tag_source_picker.bind("<<ComboboxSelected>>", self._tag_navigation_changed)
        self.tag_group_picker = ttk.Combobox(
            tag_navigation, textvariable=self.tag_group_var, state="readonly",
            values=("All groups",), width=15
        )
        self.tag_group_picker.pack(fill="x", pady=3)
        self.tag_group_picker.bind("<<ComboboxSelected>>", self._tag_navigation_changed)
        tag_search_row = tk.Frame(tag_navigation, bg=theme["bg_field"])
        tag_search_row.pack(fill="x")
        tk.Label(
            tag_search_row, text="Find:", bg=theme["bg_field"], fg=theme["fg_muted"]
        ).pack(side="left")
        self.tag_search_entry = tk.Entry(
            tag_search_row, textvariable=self.tag_search_var, width=10,
            bg=theme["bg_dark"], fg=theme["fg_light"], insertbackground=theme["fg_light"]
        )
        self.tag_search_entry.pack(side="left", fill="x", expand=True)
        self.tag_search_var.trace_add("write", self._schedule_tag_navigation)
        self.tag_browser_status = tk.Label(
            tag_navigation, text="", bg=theme["bg_field"], fg=theme["fg_muted"],
            wraplength=175, justify="left", anchor="w", font=("Segoe UI", 8)
        )
        self.tag_browser_status.pack(fill="x", pady=(3, 0))
        tk.Button(
            tag_navigation, text="Tag sources / help", command=self._explain_tag_sources,
            bg=theme["btn_secondary"], fg=theme["fg_light"], bd=1
        ).pack(fill="x", pady=(0, 3))
        tag_list_frame = tk.Frame(sidebar, bg=theme["bg_field"])
        tag_list_frame.pack(fill="both", expand=True, padx=5, pady=(0, 8))
        tag_scrollbar = ttk.Scrollbar(tag_list_frame, orient="vertical")
        tag_scrollbar.pack(side="right", fill="y")
        tag_horizontal = ttk.Scrollbar(tag_list_frame, orient="horizontal")
        tag_horizontal.pack(side="bottom", fill="x")
        self.tag_list = tk.Listbox(
            tag_list_frame, bg=theme["bg_field"], fg=theme["fg_light"],
            selectbackground=theme["tag_enabled"], selectforeground="white",
            relief="flat", highlightthickness=0, activestyle="none", exportselection=False,
            yscrollcommand=tag_scrollbar.set, xscrollcommand=tag_horizontal.set
        )
        self.tag_list.pack(in_=tag_list_frame, side="left", fill="both", expand=True)
        self.tag_list.bind("<Configure>", self._size_tag_navigation, add="+")
        tag_scrollbar.configure(command=self.tag_list.yview)
        tag_horizontal.configure(command=self.tag_list.xview)
        self.tag_list.bind("<ButtonRelease-1>", self._tag_released, add="+")
        self.tag_list.bind("<KeyRelease-Up>", self._tag_selected, add="+")
        self.tag_list.bind("<KeyRelease-Down>", self._tag_selected, add="+")
        self.tag_list.bind("<Return>", self._tag_selected, add="+")
        wrapper = tk.Frame(
            browser, bg=theme["bg_field"], bd=0, highlightthickness=1, relief="flat",
            highlightbackground=theme["border"], highlightcolor=theme["border"]
        )
        browser.add(wrapper, minsize=300, width=500, stretch="always")
        page_controls = tk.Frame(wrapper, bg=theme["bg_field"])
        page_controls.pack(side="bottom", fill="x", pady=4)
        self.duration_check = DurationCheck(
            wrapper, self._durations_ready, on_update=self._durations_updated,
            automatic=True,
        )
        self.duration_check.frame.pack(side="bottom", fill="x")
        self.previous_page_button = tk.Button(
            page_controls, text="Previous page", command=self._previous_page,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], bd=1, state="disabled"
        )
        self.previous_page_button.pack(side="left", padx=4)
        self.next_page_button = tk.Button(
            page_controls, text="Next page", command=self._next_page,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], bd=1, state="disabled"
        )
        self.next_page_button.pack(side="right", padx=4)
        self.page_label = tk.Label(
            page_controls, text="", bg=theme["bg_field"], fg=theme["fg_muted"],
            justify="center", wraplength=130
        )
        self.page_label.pack(side="left", fill="x", expand=True)
        vertical_scrollbar = ttk.Scrollbar(wrapper, orient="vertical")
        vertical_scrollbar.pack(side="right", fill="y")
        horizontal_scrollbar = ttk.Scrollbar(wrapper, orient="horizontal")
        horizontal_scrollbar.pack(side="bottom", fill="x")
        self.asset_tree = ttk.Treeview(
            wrapper,
            columns=("Filename", "Length", "Folder"),
            show="headings",
            selectmode="extended",
            yscrollcommand=vertical_scrollbar.set,
            xscrollcommand=horizontal_scrollbar.set
        )
        gui_theme.bind_select_all(self.asset_tree, self._select_all_matching)
        gui_theme.show_fingerprint_column(self.asset_tree, self._sort_assets)
        self.asset_tree.pack(fill="both", expand=True)
        vertical_scrollbar.config(command=self.asset_tree.yview)
        horizontal_scrollbar.config(command=self.asset_tree.xview)
        for column, width in (("Filename", 280), ("Length", 85), ("Folder", 220)):
            self.asset_tree.heading(
                column, text=f"{column} ^" if column == "Filename" else f"{column} <>",
                command=lambda column=column: self._sort_assets(column),
            )
            self.asset_tree.column(column, width=width, minwidth=70 if column == "Length" else 20,
                                   stretch=column != "Length", anchor="w")

        selected = tk.Frame(
            browser, bg=theme["bg_field"], bd=0, highlightthickness=1, relief="flat",
            highlightbackground=theme["border"], highlightcolor=theme["border"]
        )
        self.inspector = selected
        browser.add(selected, minsize=280, width=310, stretch="never")
        selected_header = tk.Frame(selected, bg=theme["bg_field"])
        self._inspector_header = selected_header
        selected_header.pack(fill="x", padx=10, pady=(7, 0))
        tk.Label(
            selected, textvariable=self.selected_asset_var,
            font=("Segoe UI", 11, "bold"), bg=theme["bg_field"], fg=theme["accent_neon"],
            wraplength=275, justify="left", anchor="w"
        ).pack(in_=selected_header, fill="x")
        playback_row = tk.Frame(selected, bg=theme["bg_field"])
        self.playback_row = playback_row
        playback_row.pack(fill="x", padx=10, pady=(8, 0))
        discovery_actions = tk.Frame(selected, bg=theme["bg_field"])
        discovery_actions.columnconfigure(0, weight=1)
        self.play_button = tk.Button(
            playback_row, text="Play sound", command=self.play_selected_sound,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"],
            activeforeground=theme["fg_light"],
            bd=1, padx=8
        )
        self.play_button.pack(side="left")
        tk.Button(
            playback_row, text=f"{gui_theme.STOP_SYMBOL} Stop", command=self.stop_sound,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], bd=1, padx=8
        ).pack(side="left", padx=(6, 0))
        selected_folder_label = tk.Label(
            selected,
            textvariable=self.selected_tags_var,
            font=("Segoe UI", 9), bg=theme["bg_field"], fg=theme["fg_muted"],
            justify="left", wraplength=275, anchor="w"
        )
        selected_folder_label.pack(fill="x", padx=10, pady=(2, 7))
        selected_folder_label.bind(
            "<Configure>",
            lambda event: selected_folder_label.configure(
                wraplength=max(120, event.width - 4)
            ),
        )
        self.waveform = WaveformPreview(
            selected, on_seek=self._seek_waveform, height=24, empty_message="",
        )
        self.waveform_canvas = self.waveform.canvas
        self.waveform_canvas.pack(fill="x", padx=10, pady=(0, 6))
        discovery_actions.pack(fill="x", padx=10, pady=(0, 8))
        self.find_related_button = tk.Button(
            discovery_actions, text="Find related sounds", command=self._find_related,
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], state="disabled", bd=1,
        )
        self.find_related_button.grid(row=0, column=0, sticky="nsew")
        self.find_related_button.bind(
            "<Configure>",
            lambda event: event.widget.configure(wraplength=max(1, event.width - 18)),
        )
        tag_summary = tk.Frame(selected, bg=theme["bg_field"])
        tag_summary.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        tag_header = tk.Frame(tag_summary, bg=theme["bg_field"])
        tag_header.pack(fill="x", pady=(0, 4))
        tk.Label(
            tag_header, text="TAGS", bg=theme["bg_field"], fg=theme["accent_neon"],
            font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(side="left")
        tk.Label(
            tag_header, text="Right-click a sound to edit", bg=theme["bg_field"],
            fg=theme["fg_muted"], font=("Segoe UI", 8),
        ).pack(side="right")
        summary_scroll = ttk.Scrollbar(tag_summary)
        summary_scroll.pack(side="right", fill="y")
        self.assigned_tags_text = tk.Text(
            tag_summary, width=25, height=3, wrap="word", state="disabled",
            bg=theme["bg_dark"], fg=theme["fg_light"], bd=0,
            yscrollcommand=summary_scroll.set
        )
        self.assigned_tags_text.pack(fill="both", expand=True)
        summary_scroll.configure(command=self.assigned_tags_text.yview)
        self.asset_tree.bind("<<TreeviewSelect>>", self._page_selection_changed)
        self.sound_menu = gui_theme.bind_sound_context_menu(
            self.asset_tree, self._sound_context_actions,
            is_sound=lambda row: row in self._asset_paths,
            sound_key=lambda row: self._asset_paths.get(row),
            busy=lambda: self._quarantine_pending or bool(self._live_batch_dialog),
        )
        self.asset_tree.bind("<space>", self._shortcut_play_toggle)
        self.asset_tree.bind("<KeyPress-f>", self._shortcut_favorite)
        # Bind to this application's toplevel, not Tk's global "all" tag, so
        # Ctrl+F in a separate dialog cannot steal focus from that dialog.
        self._search_shortcut_root = self.winfo_toplevel()
        self._search_shortcut_bind_id = self._search_shortcut_root.bind(
            "<Control-f>", self._shortcut_focus_search, add="+",
        )
        self.bind("<Destroy>", self._cleanup_search_shortcut, add="+")
        self._refresh_filter_chips()
        self._show_selected_asset()

    def show_library_help(self):
        from tab_cover import open_guide
        open_guide(self, "Find sounds in your library")

    def _sound_context_actions(self):
        paths = self._selected_paths()
        actions = [
            ("Edit Live tags…", lambda: self._open_tag_editor(paths), self._tag_actions_enabled),
            ("Add to Favorites", lambda: self._context_favorites(paths), self._sound_actions_enabled),
            ("Remove from Favorites", lambda: self._context_favorites(paths, remove=True), self._sound_actions_enabled),
            ("Move to quarantine…", lambda: self._move_selected_to_quarantine(paths), self._sound_actions_enabled),
        ]
        if len(paths) == 1:
            actions.extend((
                ("Play sound", self.play_selected_sound, self._sound_actions_enabled),
                ("Find related sounds", self._find_related, self._sound_actions_enabled),
            ))
        return actions

    def _context_favorites(self, paths, *, remove=False):
        try:
            self._update_favorites(paths, remove=remove)
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror("Live Favorites Update Failed", str(error), parent=self.winfo_toplevel())

    def _open_tag_editor(self, paths=None):
        try:
            paths = tuple(self._selected_paths()) if paths is None else tuple(paths)
            if not paths:
                raise ValueError("Select one or more sounds first.")
        except ValueError as error:
            show_notice(
                self.winfo_toplevel(), "Edit Live tags",
                str(error),
            )
            return
        self._load_live_tag_suggestions()
        self._open_live_batch(paths)

    def _set_edit_live_tags_enabled(self, enabled):
        self._tag_actions_enabled = enabled

    def _toggle_inspector(self):
        if self.inspector_visible_var.get():
            self.browser_panes.add(
                self.inspector, minsize=280, width=310, stretch="never"
            )
        else:
            self.browser_panes.forget(self.inspector)


    def _load_live_tag_suggestions(self):
        self._request_live_vocabulary()
        scope = (gui_theme.USER_LIBRARY_PATH, self._tag_suggestions_revision)
        if self._tag_suggestions_queue is not None or scope == self._tag_suggestions_scope:
            return
        results = queue.Queue()
        self._tag_suggestions_queue = results
        self.tag_suggestions_status.set("Loading tag choices in the background…")
        def worker():
            try:
                tags = sorter_engine.list_indexed_tags(library_root=scope[0])
                results.put(tuple(
                    tag[len(ableton_tags.CACHE_PREFIX):] for tag, _count in tags
                    if tag.startswith(ableton_tags.CACHE_PREFIX)
                ))
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                results.put(error)
        threading.Thread(target=worker, daemon=True).start()
        self.after(30, lambda: self._finish_tag_suggestions(scope, results))

    def _finish_tag_suggestions(self, scope, results):
        try:
            result = results.get_nowait()
        except queue.Empty:
            self.after(30, lambda: self._finish_tag_suggestions(scope, results))
            return
        self._tag_suggestions_queue = None
        if scope != (gui_theme.USER_LIBRARY_PATH, self._tag_suggestions_revision):
            self._load_live_tag_suggestions()
            return
        if isinstance(result, Exception):
            self.tag_suggestions_status.set("Tag choices could not refresh; previous choices retained.")
            self._set_status(f"Tag suggestions failed; previous suggestions retained: {result}")
            messagebox.showerror("Live Tag Suggestions Failed", str(result), parent=self._live_batch_dialog or self)
            return
        self._indexed_live_suggestions = result
        self._tag_suggestions_scope = scope
        self.tag_suggestions_status.set("")
        self._update_tag_suggestion_choices()

    def _update_tag_suggestion_choices(self):
        hierarchies = sorted(set(self._live_vocabulary) | set(self._indexed_live_suggestions), key=str.casefold)
        groups = sorted(set(ableton_tags.TAG_GROUPS) | {tag.split("|")[0] for tag in hierarchies})
        if self._live_batch_dialog is not None:
            self._live_batch_dialog.tag_entry.configure(values=hierarchies)
            self._live_batch_dialog.group_entry.configure(values=groups)

    def _request_live_vocabulary(self):
        if self._live_vocabulary_queue is not None:
            return
        if self._selected_vocabulary_database is not None:
            database = self._selected_vocabulary_database
        else:
            databases = live_catalog.available_databases()
            if len(databases) != 1:
                if databases:
                    self._set_status("Multiple Live databases found. Use Change suggestion source… in the tag editor to choose one.")
                return
            database = str(databases[0])
        if database == self._live_vocabulary_database:
            return
        results = queue.Queue()
        self._live_vocabulary_queue = results
        self._set_status("Loading Live tag vocabulary in the background; no assignments are changed.")
        def worker():
            try:
                results.put(live_catalog.read_vocabulary(database))
            except (OSError, ValueError, live_catalog.sqlite3.Error) as error:
                results.put(error)
        threading.Thread(target=worker, daemon=True).start()
        self.after(30, lambda: self._finish_live_vocabulary(database, results))

    def _finish_live_vocabulary(self, database, results):
        try:
            vocabulary = results.get_nowait()
        except queue.Empty:
            self.after(30, lambda: self._finish_live_vocabulary(database, results))
            return
        self._live_vocabulary_queue = None
        if self._selected_vocabulary_database is not None and self._selected_vocabulary_database != database:
            self._request_live_vocabulary()
            return
        if isinstance(vocabulary, Exception):
            self._set_status(f"Live tag vocabulary failed to load; previous suggestions retained: {vocabulary}")
            messagebox.showerror("Live Tag Vocabulary Failed", str(vocabulary), parent=self)
            return
        self._live_vocabulary = tuple(tag for tag in vocabulary if "|" in tag)
        self._live_vocabulary_database = database
        self._update_tag_suggestion_choices()
        self._set_status(f"Loaded {len(self._live_vocabulary):,} Live tag suggestions; assignments unchanged.")

    def _choose_live_vocabulary_database(self):
        databases = live_catalog.available_databases()
        selected = filedialog.askopenfilename(
            parent=self._live_batch_dialog or self, title="Choose Live tag vocabulary database (read only)",
            initialdir=os.path.dirname(str(databases[0])) if databases else None,
            filetypes=(("Live catalog database", "Live-files-*.db"), ("SQLite database", "*.db")),
        )
        if selected:
            self._selected_vocabulary_database = selected
            self._request_live_vocabulary()


    def _refresh_selected_live_tags(self):
        if self._metadata_queue is not None or self._live_refresh_queue is not None or self._live_batch_dialog is not None:
            return
        try:
            paths = tuple(self._selected_paths())
        except ValueError as error:
            messagebox.showerror("Live tags", str(error))
            return
        lease = gui_theme.claim_library_job(self, "Selected Live metadata refresh")
        if lease is None:
            return
        results = queue.Queue()
        self._live_refresh_queue = results
        self._show_selected_asset()
        self._set_status(f"Reading Live metadata for {len(paths):,} selected sounds…")
        def worker():
            try:
                sorter_engine.refresh_live_tag_cache(paths)
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                results.put(error)
            else:
                results.put(None)
        try:
            thread = gui_theme.start_background_job(self, worker, lease=lease)
        except RuntimeError as error:
            results.put(error)
            self.after(30, self._finish_selected_live_refresh, len(paths))
            return
        if thread is None:
            self._live_refresh_queue = None
            self._show_selected_asset()
            return
        self.after(30, self._finish_selected_live_refresh, len(paths))

    def _finish_selected_live_refresh(self, count):
        try:
            error = self._live_refresh_queue.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_selected_live_refresh, count)
            return
        self._live_refresh_queue = None
        self._show_selected_asset()
        if error is not None:
            self._set_freshness(f"Selected refresh failed: {error}")
            messagebox.showerror("Live Metadata Refresh Failed", str(error))
            self._set_status("Live metadata refresh failed; cached assignments were not replaced.")
            return
        self._render_results(refresh_sidebar=True)
        self._set_freshness(f"Selected metadata refreshed ({count:,} sounds); not a full-library check.")
        self._set_status(f"Read Live metadata for {count:,} sounds. No sidecars or audio changed.")


    def _edit_live_tags(self, paths, tag, action, replacement=None):
        if self._metadata_queue is not None or self._live_refresh_queue is not None or self._live_batch_dialog is not None:
            show_notice(self.winfo_toplevel(), "Live tags", "Finish the metadata refresh or close the tag editor first.")
            return False
        try:
            operation = ableton_tags.TagOperation(
                action, ableton_tags.normalize_tag(tag),
                ableton_tags.normalize_tag(replacement) if replacement is not None else None,
            )
        except ValueError as error:
            messagebox.showerror("Invalid Live tag action", str(error))
            return False
        dialog = LiveTagBatchDialog(self, tuple(paths))
        self._live_batch_dialog = dialog
        dialog.title("Review Live tag change")
        dialog.action_var.set(operation.action)
        dialog.tag_var.set(operation.tag)
        dialog.replacement_var.set(operation.replacement or "")
        dialog.review()
        return True

    def _open_live_batch(self, paths=None):
        if self._live_batch_dialog is not None:
            self._live_batch_dialog.lift()
            return
        if self._metadata_queue is not None or self._live_refresh_queue is not None:
            show_notice(self.winfo_toplevel(), "Edit Live tags", "Wait for the metadata refresh to finish.")
            return
        try:
            paths = tuple(paths) if paths is not None else tuple(self._selected_paths())
        except ValueError as error:
            messagebox.showerror("Edit Live tags", str(error))
            return
        self._live_batch_dialog = LiveTagBatchDialog(self, paths)
        self._update_tag_suggestion_choices()
        self._show_selected_asset()

    def _tab_is_visible(self):
        try:
            return self.winfo_viewable()
        except tk.TclError:
            return False

    def _cleanup_search_shortcut(self, event):
        if event.widget is not self or not self._search_shortcut_bind_id:
            return
        try:
            root = self._search_shortcut_root
            binding = self._search_shortcut_bind_id
            key = ("bind", root._w, "<Control-f>")
            lines = root.tk.call(key).split("\n")
            prefix = f'if {{"[{binding} '
            # Older Tkinter unbind(sequence, funcid) removes every handler.
            root.tk.call(*key, "\n".join(line for line in lines if not line.startswith(prefix)))
            root.deletecommand(binding)
        except tk.TclError:
            pass
        self._search_shortcut_bind_id = None

    def _shortcut_focus_search(self, event):
        if (event.widget.winfo_toplevel()._w != self._search_shortcut_root._w
                or not self._tab_is_visible()):
            return None
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def _shortcut_play_toggle(self, _event):
        try:
            if self._audio_preview.has_active_process:
                self.stop_sound()
            else:
                self.play_selected_sound()
        except OSError as error:
            self._set_status(f"Playback failed: {error}")
        return "break"

    def _shortcut_favorite(self, event):
        # Ignore modifiers while leaving Caps Lock and, outside macOS, Num Lock alone.
        modifiers = 0x01 | 0x04 | 0x08 | 0x20 | 0x40 | 0x80 | 0x20000
        if sys.platform == "darwin":
            modifiers |= 0x10
        if event.state & modifiers:
            return None
        try:
            self._selected_path()
        except ValueError:
            self._set_status("Select one sound to change its Favorite.")
            return "break"
        self.toggle_selected_favorite()
        return "break"

    def _refresh_filter_chips(self):
        for widget in self.filter_chips.winfo_children():
            widget.destroy()
        filters = []
        if self.search_var.get().strip():
            filters.append(("search", f"Search: {self.search_var.get().strip()}"))
        if self._active_collection != "All sounds":
            filters.append(("collection", f"Collection: {self._active_collection}"))
        if self.active_tag_filter:
            filters.append(("tag", f"Tag: {self.active_tag_filter}"))
        theme = gui_theme.THEME
        for column, (kind, label) in enumerate(filters):
            label = label if len(label) <= 30 else label[:27] + "..."
            tk.Button(
                self.filter_chips, text=f"{label}  x",
                command=lambda kind=kind: self._clear_filter(kind),
                bg=theme["btn_secondary"], fg=theme["fg_light"], bd=1
            ).grid(row=0, column=column, sticky="w", padx=(0, 5), pady=1)
        if filters:
            tk.Button(
                self.filter_chips, text="Clear all", command=self._clear_all_filters,
                bg=theme["btn_secondary"], fg=theme["fg_light"], bd=1
            ).grid(row=0, column=len(filters), sticky="w", padx=3)

    def _clear_filter(self, kind):
        if kind == "search":
            self.search_var.set("")
        elif kind == "collection":
            self._active_collection = "All sounds"
            self.favorites_only = False
        elif kind == "tag":
            self.active_tag_filter = ""
        self._reload_filter_results()

    def _clear_all_filters(self):
        self._reset_related()
        self.search_var.set("")
        self._active_collection = "All sounds"
        self.favorites_only = False
        self.active_tag_filter = ""
        self._reload_filter_results()

    def _reload_filter_results(self):
        self.stop_sound()
        self._page_index = 0
        self._rendered_tag_scope = None
        self._tag_selection_generation = 0
        self._safe_render_results()
        self._request_sidebar_load(gui_theme.USER_LIBRARY_PATH)

    def _open_listening(self):
        window = self._listening_window
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            return
        self._listening_window = sound_match_dialog.open_placement_review(self)
        self.winfo_toplevel().event_generate(sound_match_dialog.LISTENING_CHANGED)

    def _find_related(self):
        if not sound_match_dialog.listening_ready():
            self._find_related_by_tags()
            return
        theme = gui_theme.THEME
        menu = tk.Menu(
            self, tearoff=0, bg=theme["bg_panel"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, relief="flat",
        )
        menu.add_command(label="Find sounds with the same Live tags", command=self._find_related_by_tags)
        menu.add_command(label=sound_match_dialog.FIND_ALIKE_LABEL, command=self._find_sound_alike)
        button = self.find_related_button
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def _find_sound_alike(self):
        try:
            path = self._selected_path()
        except ValueError as error:
            show_notice(self.winfo_toplevel(), "Find related sounds", str(error))
            return
        sound_match_dialog.SimilarSoundsWindow(self, path)

    def _find_related_by_tags(self):
        try:
            path = self._selected_path()
            query, tags = sorter_engine.describe_shared_live_tag_search(path)
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror(
                "Find related sounds",
                f"{error}\n\nCheck the sound's Live tags or refresh the Live catalog.",
                parent=self.winfo_toplevel(),
            )
            return
        self._related_example = path
        self._related_library_root = gui_theme.USER_LIBRARY_PATH
        self._related_query = query
        self._related_tags = tags
        self._related_epoch += 1
        self._related_page_data = None
        self._related_pending = None
        self.search_var.set("")
        self._active_collection = "All sounds"
        self.active_tag_filter = ""
        self.favorites_only = False
        self.related_bar.pack(fill="x", padx=15, pady=(0, 4), after=self.filter_chips)
        self.related_original.set_path(path)
        self.related_comparison.pack(fill="x", padx=15, pady=(0, 4), after=self.related_bar)
        self._reload_filter_results()

    def _reset_related(self):
        if self.__dict__.get("_related_example") is not None:
            self._related_epoch += 1
        self._related_example = None
        self._related_query = ""
        self._related_tags = ()
        self._related_library_root = None
        self._related_page_data = None
        self._related_pending = None
        self.related_progress.stop()
        self.related_progress.pack_forget()
        self.related_bar.pack_forget()
        self.related_comparison.pack_forget()
        self.related_original.set_path(None)
        self.related_waveform.select(())

    def _play_related_original(self, path):
        try:
            self._play_sound(path)
        except (OSError, ValueError) as error:
            messagebox.showerror("Play original", str(error), parent=self.winfo_toplevel())
        else:
            if not self._audio_preview.uses_default_player:
                self._set_status(f"Playing original: {os.path.basename(path)}.")

    def _seek_related_original(self, path, seconds):
        self._seek_waveform(path, seconds)

    def _clear_related(self):
        self._reset_related()
        self._reload_filter_results()

    def _browser_search(self, search, collection):
        collection_query = {
            "Loops": "type:loop", "One-shots": "type:one-shot", "MIDI": "type:midi",
        }.get(collection, "")
        return " ".join(part for part in (
            self.__dict__.get("_related_query", ""), search.strip(), collection_query,
        ) if part)

    def _invalidate_related_results(self, *, clear_selection=False):
        if self.__dict__.get("_related_example") is not None:
            self._related_epoch += 1
            self._related_page_data = None
            if clear_selection:
                self._capture_page_selection()
                if self._selection_paths:
                    self._clear_selection()
                    self._set_status("Selection cleared because library data changed. Select sounds again.")

    def _invalidate_discovery_cache(self):
        self._discovery_revision = self.__dict__.get("_discovery_revision", 0) + 1
        self._discovery_cache = None

    def _discovery_scope(self):
        return (
            gui_theme.USER_LIBRARY_PATH,
            self.__dict__.get("_discovery_revision", 0),
            sorter_engine._index_fingerprint(),
        )

    def _open_discovery_filters(self):
        dialog = tk.Toplevel(self)
        dialog.title("Add discovery filters")
        dialog.minsize(580, 490)
        self._place_dialog(dialog, 640, 560)
        theme = gui_theme.THEME
        dialog.configure(bg=theme["bg_dark"])
        ttk.Label(
            dialog, text="Choose tags to narrow the current search.",
            wraplength=540
        ).pack(fill="x", padx=12, pady=10)
        status_row = ttk.Frame(dialog)
        status_row.pack(fill="x", padx=12)
        status = tk.StringVar(dialog, value="")
        ttk.Label(status_row, textvariable=status, wraplength=420, justify="left").pack(
            side="left", fill="x", expand=True,
        )
        progress = ttk.Progressbar(
            status_row, mode="indeterminate", length=70,
            style=gui_theme.green_progress_style(dialog),
        )
        retry = ttk.Button(status_row, text="Retry", command=lambda: load_tags())
        ordered = []
        loaded_scope = None
        timer_id = None
        polling = []

        def schedule(delay, callback):
            nonlocal timer_id
            timer_id = dialog.after(delay, callback)

        def cancel_timer(event):
            nonlocal timer_id, insert_batch
            if event.widget is dialog and timer_id is not None:
                dialog.after_cancel(timer_id)
                timer_id = None
            if event.widget is dialog:
                # Break recursive callback cycles while Tk variables are still on the UI thread.
                polling.clear()
                insert_batch = None

        dialog.bind("<Destroy>", cancel_timer, add="+")
        frame = ttk.Frame(dialog)
        frame.pack(fill="both", expand=True, padx=12, pady=5)
        scroll = ttk.Scrollbar(frame)
        scroll.pack(side="right", fill="y")
        listing = tk.Listbox(
            frame, selectmode="extended", exportselection=False, height=8,
            yscrollcommand=scroll.set, bg=theme["bg_field"], fg=theme["fg_light"],
            selectbackground=theme["tag_enabled"], selectforeground=theme["fg_light"],
            highlightbackground=theme["border"], highlightcolor=theme["tag_enabled"],
            highlightthickness=1, bd=0, relief="flat", activestyle="dotbox",
            font=("Segoe UI", 9), state="disabled",
        )
        select_tags = gui_theme.bind_list_select_all(listing, lambda: listing.cget("state") == "normal")
        listing.pack(fill="both", expand=True)
        scroll.configure(command=listing.yview)
        mode = tk.StringVar(dialog, value="All selected tags")
        live_state = tk.StringVar(dialog, value="Don't filter by manual tags")
        group = tk.StringVar(dialog)
        options = ttk.Frame(dialog, name="discovery_options")
        options.columnconfigure(1, weight=1)
        ttk.Label(options, text="Use selected tags:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Combobox(
            options, textvariable=mode, state="readonly",
            values=("All selected tags", "Any selected tag", "Exclude selected tags")
        ).grid(row=0, column=1, sticky="ew", pady=2)
        ttk.Label(options, text="Manual Live tags:").grid(row=1, column=0, sticky="w", padx=(0, 8))
        ttk.Combobox(
            options, textvariable=live_state, state="readonly",
            values=("Don't filter by manual tags", "No manual Live tags", "Has manual Live tags")
        ).grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(options, text="Missing Live group:").grid(row=2, column=0, sticky="w", padx=(0, 8))
        group_picker = ttk.Combobox(
            options, textvariable=group,
            values=(), state="disabled",
        )
        group_picker.grid(row=2, column=1, sticky="ew", pady=2)
        ttk.Label(
            options, text="Manual Live tags exclude automatic and factory tags. "
            "Any-tag choices are combined with earlier any-tag filters.",
            wraplength=540, justify="left"
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))
        more_options = ttk.Button(dialog, text="More options…")
        more_options.pack(anchor="w", padx=12, pady=(0, 4))
        note = ttk.Label(
            dialog, text="Live tags may be out of date. Refresh after changes in Live.",
            wraplength=540, justify="left",
        )
        note.pack(fill="x", padx=12, pady=4)
        def show_options():
            more_options.pack_forget()
            options.pack(fill="x", padx=12, pady=(0, 4), before=note)
        more_options.configure(command=show_options)
        def apply():
            if loaded_scope != self._discovery_scope():
                listing.configure(state="disabled")
                group_picker.configure(state="disabled")
                apply_button.configure(state="disabled")
                select_all_button.configure(state="disabled")
                finish_error(ValueError("The library changed, or its tags were updated. Retry to load the current tags."))
                return
            if self._add_discovery_filters(
                [ordered[index][0] for index in listing.curselection()],
                {
                    "All selected tags": "Match all",
                    "Any selected tag": "Match any",
                    "Exclude selected tags": "Exclude selected",
                }[mode.get()],
                "Any manual Live tags" if live_state.get() == "Don't filter by manual tags" else live_state.get(),
                group.get(), parent=dialog,
            ):
                dialog.destroy()
        apply_button = ttk.Button(dialog, text="Add to search", command=apply, state="disabled")
        apply_button.pack(side="right", padx=12, pady=12)
        ttk.Button(dialog, text="Cancel", command=dialog.destroy).pack(side="left", padx=12, pady=12)
        select_all_button = ttk.Button(
            dialog, text="Select all tags", command=select_tags, state="disabled",
        )
        select_all_button.pack(side="left", padx=(0, 12), pady=12)

        def finish_error(error):
            select_all_button.configure(state="disabled")
            progress.stop()
            progress.pack_forget()
            retry.pack(side="right", padx=(6, 0))
            status.set("Could not load tags. Retry or cancel.")
            messagebox.showerror("Discovery filters", str(error), parent=dialog)

        def insert_batch(start, groups, scope):
            if scope[:2] != (gui_theme.USER_LIBRARY_PATH, self._discovery_revision):
                listing.configure(state="disabled")
                finish_error(ValueError("The library changed, or its tags were updated. Retry to load the current tags."))
                return
            end = min(start + 250, len(ordered))
            listing.configure(state="normal")
            if start < end:
                listing.insert("end", *(f"{tag} ({count})" for tag, count in ordered[start:end]))
            if end < len(ordered):
                listing.configure(state="disabled")
                status.set(f"Adding tags: {end:,} of {len(ordered):,}.")
                schedule(1, lambda: insert_batch(end, groups, scope))
                return
            nonlocal loaded_scope
            loaded_scope = scope
            group_picker.configure(values=groups, state="normal")
            select_all_button.configure(state="normal" if ordered else "disabled")
            apply_button.configure(state="normal")
            progress.stop()
            progress.pack_forget()
            status.set(
                f"{len(ordered):,} tags available. Tags already used in Live are listed first. "
                "Choose tags (Ctrl/Shift for several)."
            )

        def load_tags():
            nonlocal ordered, loaded_scope
            scope = self._discovery_scope()
            root = scope[0]
            results = queue.Queue()
            ordered = []
            loaded_scope = None
            listing.configure(state="normal")
            listing.delete(0, "end")
            listing.configure(state="disabled")
            group.set("")
            group_picker.configure(values=(), state="disabled")
            apply_button.configure(state="disabled")
            select_all_button.configure(state="disabled")
            retry.pack_forget()
            status.set("Loading tags. Cancel closes this window; the database check finishes in the background.")
            progress.pack(side="right", padx=(6, 0))
            progress.start(40)

            cached = self._discovery_cache
            if scope[2] is not None and cached is not None and cached[0] == scope:
                ordered, groups = cached[1:]
                status.set("Preparing saved tag choices.")
                insert_batch(0, groups, scope)
                return

            def worker():
                reported = False
                try:
                    try:
                        tags = [
                            (tag, count) for tag, count in sorter_engine.list_indexed_tags(root)
                            if tag.startswith((ableton_tags.CACHE_PREFIX, "category:", "name:"))
                        ]
                        tags.sort(key=lambda row: (
                            not row[0].startswith(ableton_tags.CACHE_PREFIX), row[0].casefold()
                        ))
                        groups = sorted({
                            tag[len(ableton_tags.CACHE_PREFIX):].split("|")[0]
                            for tag, _count in tags if tag.startswith(ableton_tags.CACHE_PREFIX)
                        })
                    except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                        results.put((None, None, error))
                    else:
                        results.put((tags, groups, None))
                    reported = True
                finally:
                    if not reported:
                        results.put((None, None, RuntimeError(
                            f"Unexpected tag loading error: {sys.exc_info()[1]}"
                        )))

            def poll():
                nonlocal ordered
                try:
                    tags, groups, error = results.get_nowait()
                except queue.Empty:
                    schedule(30, polling[0])
                    return
                polling.clear()
                current_scope = self._discovery_scope()
                if error is not None:
                    finish_error(error)
                elif scope[:2] == current_scope[:2] and scope[2] != current_scope[2]:
                    retry.invoke()
                elif scope != current_scope:
                    finish_error(ValueError("The library changed, or its tags were updated. Retry to load the current tags."))
                else:
                    ordered = tags
                    if scope[2] is not None:
                        self._discovery_cache = (scope, tags, groups)
                    insert_batch(0, groups, scope)

            polling.append(poll)
            try:
                threading.Thread(target=worker, daemon=True).start()
            except (OSError, RuntimeError) as error:
                results.put((None, None, error))
            schedule(30, polling[0])

        load_tags()

    def _add_discovery_filters(self, tags, mode, live_state, group, *, parent=None):
        try:
            if mode not in {"Match all", "Match any", "Exclude selected"}:
                raise ValueError("Choose a supported tag matching mode.")
            if live_state not in {"Any manual Live tags", "No manual Live tags", "Has manual Live tags"}:
                raise ValueError("Choose a supported manual Live tag filter.")
            tokens = []
            prefix = {"Match all": "tag:", "Match any": "anytag:", "Exclude selected": "-tag:"}[mode]
            for tag in tags:
                if not tag or '"' in tag or any(ord(char) < 32 for char in tag):
                    raise ValueError("This tag cannot be represented in search syntax.")
                tokens.append(f'"{prefix}{tag}"')
            if live_state != "Any manual Live tags":
                tokens.append("live:none" if live_state == "No manual Live tags" else "live:tagged")
            group = group.strip()
            if group:
                if "|" in group or '"' in group or any(ord(char) < 32 for char in group):
                    raise ValueError("Enter one Live group name, not a hierarchy.")
                tokens.append(f'"missing-group:{group}"')
            if not tokens:
                raise ValueError("Choose at least one discovery constraint.")
            search = " ".join([self.search_var.get().strip(), *tokens]).strip()
            sorter_engine._discovery_clauses(sorter_engine._parse_asset_search(search))
        except ValueError as error:
            messagebox.showerror("Discovery filters", str(error), parent=parent or self.winfo_toplevel())
            return False
        self.search_var.set(search)
        self._reload_filter_results()
        return True

    def refresh(self):
        self._invalidate_discovery_cache()
        self._invalidate_related_results()
        self._static_counts.clear()
        self._cached_tags = []
        self._cached_tag_scope = None
        self._rendered_tag_scope = None
        self._sidebar_loaded = False
        self._render_results(load_sidebar=False)
        self._request_sidebar_load(gui_theme.USER_LIBRARY_PATH)

    def invalidate_library(self, _event=None):
        """Invalidates index-derived state and reloads now or on the next visit."""
        self._invalidate_discovery_cache()
        self._invalidate_related_results()
        self._tag_suggestions_revision += 1
        if self._catalog_cancel is not None:
            self._catalog_cancel.set()
        self._capture_page_selection()
        if self._selection_scope is not None and self._selection_scope[0] != gui_theme.USER_LIBRARY_PATH:
            self._clear_selection()
        else:
            # Invalidate pending select-all jobs even if the captured selection is unchanged.
            self._selection_revision += 1
        self._sidebar_generation += 1
        self._static_counts.clear()
        self._cached_tags = []
        self._cached_tag_scope = None
        self._rendered_tag_scope = None
        self._sidebar_loaded = False
        self._has_loaded = False
        self._page_index = 0
        if self._tab_is_visible():
            self.ensure_loaded()

    def _set_freshness(self, text):
        scan = self._last_full_scan or "not this session"
        sync = self._last_metadata_sync or "not this session"
        catalog = self.__dict__.get("_catalog_freshness", "Live catalog: not checked this session.")
        self.freshness_var.set(
            f"{text}\nSounds last scanned: {scan} | Manual tags last checked: {sync}"
            + (f"\n{catalog}" if text != catalog else "")
        )

    def _refresh_live_catalog(self, *, automatic=False):
        if self._catalog_queue is not None:
            if not automatic:
                self._catalog_cancel.set()
                self._catalog_freshness = "Stopping Live catalog refresh; previous snapshot retained."
                self._set_freshness(self._catalog_freshness)
            return
        databases = live_catalog.available_databases()
        database = self._selected_vocabulary_database
        if database is None and len(databases) == 1:
            database = str(databases[0])
        elif database is None and not automatic:
            database = filedialog.askopenfilename(
                parent=self, title="Choose Live catalog (read only)",
                initialdir=os.path.dirname(str(databases[0])) if databases else None,
                filetypes=(("Live catalog database", "Live-files-*.db"), ("SQLite database", "*.db")),
            )
            if database:
                self._selected_vocabulary_database = database
        if not database:
            self._catalog_freshness = (
                "Live catalog not checked: choose a database with Reload tags from Live."
                if databases else "Live catalog not found; showing the tags saved earlier."
            )
            self._set_freshness(self._catalog_freshness)
            return
        root = gui_theme.USER_LIBRARY_PATH
        if not os.path.isdir(root):
            self._catalog_freshness = "Live catalog not checked: User Library is unavailable."
            self._set_freshness(self._catalog_freshness)
            return
        lease = gui_theme.claim_library_job(self, "Live catalog refresh", notify=not automatic)
        if lease is None:
            self._catalog_freshness = "Live catalog not refreshed; another library operation is running."
            self._set_freshness(self._catalog_freshness)
            return
        results = queue.Queue()
        cancel = threading.Event()
        self._catalog_queue = results
        self._catalog_cancel = cancel
        self.catalog_button.configure(text="Stop Live catalog")
        self._catalog_freshness = "Reading Live catalog; previous tags remain until the refresh completes."
        self._set_freshness(self._catalog_freshness)
        def worker():
            try:
                count = sorter_engine.refresh_live_catalog_tags(root, database, cancel=cancel.is_set)
            except (OSError, ValueError, live_catalog.CatalogCancelled, sorter_engine.sqlite3.Error) as error:
                results.put((None, error))
            else:
                results.put((count, None))
        try:
            thread = gui_theme.start_background_job(self, worker, cancel=cancel.set, lease=lease)
        except RuntimeError as error:
            results.put((None, error))
            thread = True
        if thread is None:
            self._catalog_queue = None
            self._catalog_cancel = None
            self.catalog_button.configure(text="Reload tags from Live")
            return
        self.after(30, lambda: self._finish_catalog_refresh(root, results))

    def _finish_catalog_refresh(self, root, results):
        try:
            count, error = results.get_nowait()
        except queue.Empty:
            self.after(30, lambda: self._finish_catalog_refresh(root, results))
            return
        self._catalog_queue = None
        self._catalog_cancel = None
        self._invalidate_discovery_cache()
        self.catalog_button.configure(text="Reload tags from Live")
        if isinstance(error, live_catalog.CatalogCancelled):
            self._catalog_freshness = "Live catalog refresh stopped; previous snapshot retained."
        elif error is not None:
            self._catalog_freshness = f"Live catalog refresh failed; previous snapshot retained: {error}"
            self._set_status(self._catalog_freshness)
        elif root != gui_theme.USER_LIBRARY_PATH:
            self._catalog_freshness = "Library location changed; refresh the Live catalog for this library."
        else:
            self._catalog_freshness = (
                f"Live catalog snapshot: {count:,} indexed sounds matched at "
                f"{datetime.datetime.now().strftime('%H:%M:%S')}. Refresh after changes in Live."
            )
            self._invalidate_related_results()
            self._safe_render_results()
            self._request_sidebar_load(root)
            self._show_selected_asset()
        self._set_freshness(self._catalog_freshness)

    def _monitor_toggled(self):
        if self.monitor_live_var.get():
            self._set_freshness("Live-tag monitoring enabled; waiting for a stable check.")
        else:
            self._set_freshness("Live-tag monitoring paused; external edits may not be reflected.")

    def _poll_live_metadata(self):
        self._metadata_after_id = None
        if getattr(self.winfo_toplevel(), "_closing", False):
            return
        if not self.monitor_live_var.get() or not self._tab_is_visible():
            self._metadata_after_id = self.after(5000, self._poll_live_metadata)
            return
        if self._refresh_running or self._live_refresh_queue is not None or self._live_batch_dialog is not None or self._catalog_queue is not None:
            self._set_freshness("Live-tag monitoring paused during scan / selected refresh / batch editing.")
            self._metadata_after_id = self.after(5000, self._poll_live_metadata)
            return
        lease = gui_theme.claim_library_job(self, "Live metadata monitor", notify=False)
        if lease is None:
            self._set_freshness("Live-tag monitoring paused while another library operation runs.")
            self._metadata_after_id = self.after(5000, self._poll_live_metadata)
            return
        root = gui_theme.USER_LIBRARY_PATH
        if root != self._metadata_root:
            self._metadata_baseline = None
            self._metadata_candidate = None
            self._metadata_root = root
        results = queue.Queue()
        self._metadata_queue = results
        baseline, candidate = self._metadata_baseline, self._metadata_candidate
        self._set_freshness("Checking Live tags in the background…")
        def worker():
            try:
                state, snapshot = live_tag_sync.poll_live_metadata(root, baseline, candidate)
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                results.put((None, None, error))
            else:
                results.put((state, snapshot, None))
        try:
            thread = gui_theme.start_background_job(self, worker, lease=lease)
        except RuntimeError as error:
            results.put((None, None, error))
            self._metadata_after_id = self.after(30, self._finish_metadata_poll, root)
            return
        if thread is None:
            self._metadata_queue = None
            return
        self._metadata_after_id = self.after(30, self._finish_metadata_poll, root)

    def _finish_metadata_poll(self, root):
        self._metadata_after_id = None
        try:
            state, snapshot, error = self._metadata_queue.get_nowait()
        except queue.Empty:
            self._metadata_after_id = self.after(30, self._finish_metadata_poll, root)
            return
        self._metadata_queue = None
        # Passive checks leave the inspector alone; a refresh below re-renders it.
        if root != gui_theme.USER_LIBRARY_PATH:
            self._metadata_baseline = None
            self._metadata_candidate = None
            self._set_freshness("Library location changed; waiting for a new metadata check.")
        elif error is not None:
            self._metadata_candidate = None
            self._set_freshness(f"Live-tag sync failed; cached assignments retained: {error}")
            self._set_status(f"Live-tag sync failed: {error}")
        elif state == "pending":
            self._metadata_candidate = snapshot
            self._set_freshness("Live tags may have changed; checking again before updating.")
        else:
            self._metadata_baseline = snapshot
            self._metadata_candidate = None
            self._last_metadata_sync = datetime.datetime.now().strftime("%H:%M:%S")
            if state == "refreshed":
                self._invalidate_discovery_cache()
                self._tag_suggestions_revision += 1
                self._invalidate_related_results()
                self._safe_render_results()
                self._static_counts.clear()
                self._request_sidebar_load(root)
            self._set_freshness(
                "Manual Live tags checked. Use Rescan library to find new or removed sounds."
                if self.monitor_live_var.get() else "Final metadata check finished; monitoring is paused."
            )
        self._metadata_after_id = self.after(5000, self._poll_live_metadata)

    def rescan_library(self, *, notify_busy=True):
        if getattr(self.winfo_toplevel(), "_closing", False):
            return
        if self._refresh_running:
            return
        if self._metadata_queue is not None or self._live_refresh_queue is not None or self._live_batch_dialog is not None:
            if notify_busy:
                show_notice(self.winfo_toplevel(), "Rescan library", "Finish the metadata refresh or close the tag editor first.")
            else:
                self.after(500, lambda: self.rescan_library(notify_busy=False))
            return
        library_root = gui_theme.USER_LIBRARY_PATH
        if not library_root or not os.path.isdir(library_root):
            self._set_freshness("Library unavailable; cached results may be stale.")
            messagebox.showerror("Rescan library", "The configured User Library is unavailable.")
            return
        lease = gui_theme.claim_library_job(self, "Library rescan", notify=notify_busy)
        if lease is None:
            if not notify_busy:
                self.after(500, lambda: self.rescan_library(notify_busy=False))
            return
        self._refresh_running = True
        self.rescan_button.configure(state="disabled")
        self._set_status("Finding sounds and checking Live tags…")
        self._set_freshness(
            "Finding sounds and checking their Live tags. Large libraries may take a while; "
            "audio and tags are not changed."
        )
        try:
            thread = gui_theme.start_background_job(
                self, lambda: self._discover_then_refresh(library_root), lease=lease,
            )
        except RuntimeError as error:
            self._library_work_results.put(("scan", 0, error, None))
            return
        if thread is None:
            self._refresh_running = False
            self.rescan_button.configure(state="normal")

    def _discover_then_refresh(self, library_root):
        try:
            discovered = sorter_engine.index_existing_library(library_root)
        except (
            OSError, ValueError, KeyError, TypeError, sorter_engine.sqlite3.Error
        ) as error:
            self._library_work_results.put(("scan", 0, error, None))
            return
        self._library_work_results.put(("scan", discovered, None, None))

    def _finish_library_work(self):
        try:
            while True:
                kind, result, error, generation = self._library_work_results.get_nowait()
                if kind == "scan":
                    self._finish_refresh(result, error)
                else:
                    self._finish_sidebar_load(result, error, generation)
        except queue.Empty:
            pass
        self._library_work_after_id = self.after(30, self._finish_library_work)

    def has_pending_library_work(self):
        return (
            self._refresh_running or self._sidebar_loading
            or self._metadata_queue is not None or self._live_refresh_queue is not None
            or self._catalog_queue is not None
        )

    def _request_sidebar_load(self, library_root):
        self._sidebar_generation += 1
        generation = self._sidebar_generation
        active_collection = self._active_collection
        favorites_only = self.favorites_only
        search_text = self.search_var.get()
        scoped_search = self._browser_search(search_text, active_collection)
        exclude_path = self.__dict__.get("_related_example")
        if self._sidebar_loading:
            return
        self._sidebar_loading = True
        threading.Thread(
            target=self._load_sidebar_then_apply,
            args=(
                library_root, active_collection, favorites_only,
                scoped_search, generation, exclude_path
            ),
            daemon=True
        ).start()

    def _load_sidebar_then_apply(
        self, library_root, active_collection, favorites_only,
        search_text, generation, exclude_path=None
    ):
        try:
            sidebar_data = self._load_sidebar_data(
                library_root, active_collection, favorites_only, search_text, exclude_path
            )
        except (
            OSError, ValueError, KeyError, TypeError, tk.TclError,
            sorter_engine.sqlite3.Error
        ) as error:
            self._library_work_results.put(("sidebar", None, error, generation))
            return
        self._library_work_results.put(("sidebar", sidebar_data, None, generation))

    def _finish_sidebar_load(self, sidebar_data, error, generation):
        self._sidebar_loading = False
        if generation != self._sidebar_generation:
            self._static_counts.clear()
            self._request_sidebar_load(gui_theme.USER_LIBRARY_PATH)
            return
        if error:
            self._set_status(f"Tag counts unavailable: {error}")
            return
        current_scope = (
            {"Loops": "type:loop", "One-shots": "type:one-shot",
             "MIDI": "type:midi"}.get(self._active_collection, ""),
            self.favorites_only,
            self._browser_search(self.search_var.get(), self._active_collection),
        )
        if self.__dict__.get("_related_example") is not None:
            current_scope += (self._related_example,)
        if sidebar_data["tag_scope"] != current_scope:
            self._request_sidebar_load(gui_theme.USER_LIBRARY_PATH)
            return
        self._cached_total_count = sidebar_data["total_count"]
        self._collection_counts = sidebar_data["collection_counts"]
        self._cached_tags = sidebar_data["tags"]
        self._cached_tag_scope = sidebar_data["tag_scope"]
        self._sidebar_loaded = True
        self._sidebar_loading = False
        self._rendered_tag_scope = None
        self._safe_render_results()

    def _load_sidebar_data(
        self, library_root, active_collection, favorites_only, search_text="", exclude_path=None
    ):
        """Loads only the bounded sidebar data needed by the browser."""
        collection_queries = {
            "Loops": "type:loop",
            "One-shots": "type:one-shot",
            "MIDI": "type:midi",
        }
        tag_scope = (
            collection_queries.get(active_collection, ""),
            favorites_only,
            search_text,
        )
        if exclude_path is not None:
            tag_scope += (exclude_path,)
        cache = self.__dict__.setdefault("_static_counts", {})
        static_counts = cache.get(library_root)
        default_scope = tag_scope == ("", False, "")
        fingerprint = sorter_engine._index_fingerprint()
        if default_scope and static_counts is None:
            snapshot = sorter_engine.load_sidebar_snapshot(library_root)
            if snapshot is not None:
                cache[library_root] = snapshot["static_counts"]
                return {
                    "total_count": snapshot["static_counts"]["All sounds"],
                    "collection_counts": {
                        **snapshot["static_counts"], "Favorites": snapshot["favorites"]
                    },
                    "tags": snapshot["tags"],
                    "tag_scope": tag_scope,
                }
        if static_counts is None:
            static_counts = {
                "All sounds": sorter_engine.count_indexed_assets(library_root),
                "Loops": sorter_engine.count_indexed_assets(
                    library_root, search_text="type:loop"
                ),
                "One-shots": sorter_engine.count_indexed_assets(
                    library_root, search_text="type:one-shot"
                ),
                "MIDI": sorter_engine.count_indexed_assets(
                    library_root, search_text="type:midi"
                ),
            }
            cache[library_root] = static_counts
        favorites_count = sorter_engine.count_indexed_assets(
            library_root, favorites_only=True
        )
        tags = sorter_engine.list_indexed_tags(
            library_root,
            search_text=search_text,
            favorites_only=tag_scope[1],
            **({"exclude_path": exclude_path} if exclude_path is not None else {}),
        )
        if default_scope:
            sorter_engine.save_sidebar_snapshot(
                library_root, static_counts, favorites_count, tags, fingerprint
            )
        return {
            "total_count": static_counts["All sounds"],
            "collection_counts": {**static_counts, "Favorites": favorites_count},
            "tags": tags,
            "tag_scope": tag_scope,
        }

    def _finish_refresh(self, discovered, error, sidebar_data=None):
        self._refresh_running = False
        self._invalidate_discovery_cache()
        self.rescan_button.configure(state="normal")
        self.__dict__.setdefault("_static_counts", {}).clear()
        self.filter_button.configure(state="normal")
        if error:
            self._set_freshness(f"Scan failed; cached results may be stale: {error}")
            self._set_status(f"Scan failed: {error}")
            messagebox.showerror("Scan failed", str(error))
            return
        self._last_full_scan = datetime.datetime.now().strftime("%H:%M:%S")
        self._metadata_baseline = None
        self._metadata_candidate = None
        self._set_freshness("Library scan complete; Live tags checked.")
        self._set_status(
            f"Scan complete. Found {discovered:,} sound{'s' if discovered != 1 else ''}."
        )
        if sidebar_data is not None:
            self._cached_total_count = sidebar_data["total_count"]
            self._collection_counts = sidebar_data["collection_counts"]
            self._cached_tags = sidebar_data["tags"]
            self._cached_tag_scope = sidebar_data["tag_scope"]
            self._sidebar_loaded = True
        else:
            self._sidebar_loaded = False
        self._page_index = 0
        self._render_results(refresh_sidebar=sidebar_data is None)
        if self._has_loaded:
            self._check_durations()
            self._refresh_live_catalog(automatic=True)
        self._fingerprint_after_scan()

    def _fingerprint_after_scan(self):
        if getattr(self.winfo_toplevel(), "_closing", False):
            return
        sound_match_dialog.fingerprint_automatically(self)
        self._show_fingerprinting()

    def _fingerprint_action(self):
        sound_match_dialog.fingerprint_action(self, self._fingerprint_action_state)
        self._show_fingerprinting()

    def _show_fingerprinting(self, _event=None):
        """Show what automatic fingerprinting is doing; marks refresh when a run finishes."""
        if self._fingerprint_after is not None:
            try:
                self.after_cancel(self._fingerprint_after)
            except tk.TclError:
                pass
            self._fingerprint_after = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        line, action, busy = sound_match_dialog.fingerprint_summary()
        job = sound_match_dialog.active_job()
        if self._fingerprint_busy and not busy:
            self._render_results(load_sidebar=False)
        self._fingerprint_busy = busy
        self._fingerprint_action_state = action
        if line is None:
            self.fingerprint_progress.stop()
            self.fingerprint_row.pack_forget()
            return
        if self.fingerprint_text.get() != line:
            self.fingerprint_text.set(line)
        label = sound_match_dialog.FINGERPRINT_ACTIONS.get(action) if action else None
        if action == "idle":
            label = None
        if label is None:
            self.fingerprint_button.pack_forget()
        else:
            self.fingerprint_button.configure(text=label, state="normal")
            if not self.fingerprint_button.winfo_manager():
                self.fingerprint_button.pack(side="right", padx=(8, 0), before=self.fingerprint_label)
        counts = job.counts() if busy and job is not None else None
        download = busy and job is not None and job.kind == "download" and job.last
        if busy:
            if counts is not None or download:
                done, total = counts if counts is not None else job.last
                if self.fingerprint_progress.cget("mode") != "determinate":
                    self.fingerprint_progress.stop()
                    self.fingerprint_progress.configure(mode="determinate")
                self.fingerprint_progress.configure(maximum=max(1, total), value=done)
            elif self.fingerprint_progress.cget("mode") != "indeterminate":
                self.fingerprint_progress.configure(mode="indeterminate")
                self.fingerprint_progress.start(40)
            if not self.fingerprint_progress.winfo_manager():
                self.fingerprint_progress.pack(side="left", padx=(0, 8), before=self.fingerprint_label)
        else:
            self.fingerprint_progress.stop()
            self.fingerprint_progress.pack_forget()
        if not self.fingerprint_row.winfo_manager():
            self.fingerprint_row.pack(fill="x", pady=(3, 0))
        if busy:
            self._fingerprint_after = self.after(500, self._show_fingerprinting)

    def _check_durations(self):
        root = gui_theme.USER_LIBRARY_PATH
        self.duration_check.start(
            lambda root=root: sorter_engine.list_indexed_assets(
                library_root=root, limit=-1, paths_only=True,
            )
        )

    def _durations_ready(self, _durations):
        self._invalidate_related_results()
        self._render_results(load_sidebar=False)

    def _durations_updated(self, durations):
        for item, path in self._asset_paths.items():
            if path in durations:
                self.asset_tree.set(item, "Length", format_duration(durations[path]))

    def _count_query(self, library_root, search_text):
        """Returns count_indexed_assets arguments, or None when the loaded total applies."""
        if (
            self._sidebar_loaded
            and self._active_collection == "All sounds"
            and not self.favorites_only
            and not self.active_tag_filter
            and not search_text
        ):
            return None
        return (
            (library_root, search_text, self.active_tag_filter, self.favorites_only),
            ({"exclude_path": self._related_example}
             if self.__dict__.get("_related_example") is not None else {}),
        )

    def _count_browser_results(self, library_root, search_text):
        query = self._count_query(library_root, search_text)
        if query is None:
            return self._cached_total_count
        args, kwargs = query
        return sorter_engine.count_indexed_assets(*args, **kwargs)

    def _set_total_label(self, counting=False, lower_bound=False):
        shown = f"{self._filtered_count:,}{'+' if counting or lower_bound else ''}"
        text = f"Showing {shown} results"
        if self._sidebar_loaded:
            text += f" (library total: {self._cached_total_count:,})"
        if counting:
            text += " - counting matches…"
        self.total_label.configure(text=text)

    def _request_result_count(self, library_root, search_text):
        """Counts large result sets in the background so page changes stay responsive."""
        self._count_generation = self.__dict__.get("_count_generation", 0) + 1
        query = self._count_query(library_root, search_text)
        if query is None:
            self._filtered_count = self._cached_total_count
            self._set_total_label()
            return
        key = (query[0], tuple(sorted(query[1].items())), tuple(sorter_engine._index_fingerprint() or ()))
        cache = self.__dict__.setdefault("_count_cache", {})
        if key in cache:
            self._filtered_count = cache[key]
            self._set_total_label()
            return
        self._set_total_label(counting=True)
        generation = self._count_generation
        results = queue.Queue()

        def worker():
            try:
                results.put(sorter_engine.count_indexed_assets(*query[0], **query[1]))
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                results.put(error)

        threading.Thread(target=worker, daemon=True).start()
        self.after(30, self._finish_result_count, results, generation, key)

    def _finish_result_count(self, results, generation, key):
        try:
            count = results.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_result_count, results, generation, key)
            return
        if generation != self.__dict__.get("_count_generation"):
            return
        if isinstance(count, Exception):
            # Keep the lower bound already shown; counts never block browsing.
            self._set_total_label(lower_bound=True)
            return
        cache = self.__dict__.setdefault("_count_cache", {})
        if len(cache) > 64:
            cache.clear()
        cache[key] = count
        self._filtered_count = count
        self._set_total_label()

    @performance_log.timed("library_page_render", lambda result, self, *args, **kwargs: {
        "page": self._page_index + 1,
        "visible_rows": len(self._asset_paths),
        "has_search": bool(self.search_var.get()),
        "has_tag_filter": bool(self.active_tag_filter),
        "favorites_only": self.favorites_only,
    })
    def _render_results(self, refresh_sidebar=False, load_sidebar=True):
        # Any pending background count belongs to the previous view.
        self._count_generation = self.__dict__.get("_count_generation", 0) + 1
        if refresh_sidebar:
            self._invalidate_discovery_cache()
            self._tag_suggestions_revision += 1
            self._invalidate_related_results()
        if (self.__dict__.get("_related_example") is not None
                and self._related_library_root != gui_theme.USER_LIBRARY_PATH):
            self._reset_related()
            self._set_status("Related search cleared because the library location changed.")
        self._refresh_filter_chips()
        self._capture_page_selection()
        scope = self._current_selection_scope()
        if scope != self._selection_scope:
            self._selection_paths.clear()
            self._selection_revision += 1
            self._selection_scope = scope
        selected_paths = self._selection_paths
        library_root = gui_theme.USER_LIBRARY_PATH
        collection_queries = {
            "Loops": "type:loop",
            "One-shots": "type:one-shot",
            "MIDI": "type:midi",
        }
        tag_scope = (
            collection_queries.get(self._active_collection, ""),
            self.favorites_only,
            self._browser_search(self.search_var.get(), self._active_collection),
        )
        if self.__dict__.get("_related_example") is not None:
            tag_scope += (self._related_example,)
        if refresh_sidebar:
            self.__dict__.setdefault("_static_counts", {}).clear()
        if load_sidebar and (
            refresh_sidebar or not self._sidebar_loaded
            or self._cached_tag_scope != tag_scope
        ):
            self._request_sidebar_load(library_root)
        if getattr(self, "_rendered_tag_scope", None) != self._cached_tag_scope:
            self._updating_browser_filters = True
            try:
                self._refresh_collections(
                    self._cached_tags, self._collection_counts
                )
                self._rendered_tag_scope = self._cached_tag_scope
            finally:
                self._updating_browser_filters = False
        else:
            self._set_collection_selection()
        search_text = self._browser_search(self.search_var.get(), self._active_collection)
        related_count = None
        if self.__dict__.get("_related_example") is not None:
            key = (
                scope, self._page_index, self._page_size, self._sort_column, self._sort_reverse,
                self._related_epoch,
            )
            if self._related_page_data is None or self._related_page_data[0] != key:
                self._request_related_page(key, library_root, search_text)
                return
            _, records, related_count = self._related_page_data
            self.related_progress.stop()
            self.related_progress.pack_forget()
            self.related_close.configure(text="Clear related")
            example_name = os.path.basename(self._related_example)
            if len(example_name) > 60:
                example_name = example_name[:57] + "..."
            self.related_text.set(
                f"Related to {example_name}: matching any Live tag. "
                "Select a sound to see shared tags. Tags were captured at search start; "
                "cached Live data may be out of date."
            )
        else:
            with performance_log.measure_phase("page_query"):
                records = sorter_engine.list_indexed_assets(
                    search_text, self.active_tag_filter, self.favorites_only,
                    limit=self._page_size + 1, offset=self._page_index * self._page_size,
                    library_root=library_root, sort_by=self._sort_column,
                    sort_reverse=self._sort_reverse, include_durations=True,
                )
        if not records and self._page_index:
            self._page_index = 0
            self._render_results(load_sidebar=False)
            return
        has_next_page = len(records) > self._page_size
        records = records[:self._page_size]
        self.page_label.configure(
            text=f"Page {self._page_index + 1}\n"
            f"{self._page_index * self._page_size + 1:,}-"
            f"{self._page_index * self._page_size + len(records):,}"
            if records else "No sounds on this page"
        )
        self._filtered_count = self._page_index * self._page_size + len(records)
        if related_count is not None:
            self._filtered_count = related_count
            self._set_total_label()
        elif has_next_page:
            with performance_log.measure_phase("count_query"):
                self._request_result_count(library_root, search_text)
        else:
            self._set_total_label()
        self.previous_page_button.configure(
            state="normal" if self._page_index else "disabled"
        )
        self.next_page_button.configure(
            state="normal" if has_next_page else "disabled"
        )
        with performance_log.measure_phase("tree_render"):
            self.asset_tree.delete(*self.asset_tree.get_children())
            self._asset_paths.clear()
            selected_items = []
            fingerprinted = sound_match.fingerprinted_paths() if records else frozenset()
            for record in records:
                folder = os.path.relpath(record["destination"], library_root)
                if folder == ".":
                    folder = "User Library"
                item_id = self.asset_tree.insert(
                    "", "end",
                    values=(
                        record["filename"], format_duration(record["duration_seconds"]), folder
                    ),
                    **gui_theme.fingerprint_mark(
                        self.asset_tree, record["path"], fingerprinted,
                        any(gui_theme.is_favorite_tag(tag) for tag in record["tags"]),
                    ),
                )
                self._asset_paths[item_id] = record["path"]
                if record["path"] in selected_paths:
                    selected_items.append(item_id)
            if not records:
                self.asset_tree.insert(
                    "", "end",
                    values=("No matching sounds", "", "Try another filter")
                )
            elif selected_items:
                self.asset_tree.selection_set(selected_items)
                self.asset_tree.focus(selected_items[0])
        with performance_log.measure_phase("selected_details"):
            self._show_selected_asset()

    def _request_related_page(self, key, library_root, search_text):
        self.related_text.set(
            "Finding shared Live tags… Stop search returns to the Library; "
            "the current database check finishes in the background."
        )
        self.related_close.configure(text="Stop search")
        if not self.related_progress.winfo_manager():
            self.related_progress.pack(side="right", padx=4)
            self.related_progress.start(40)
        self.asset_tree.delete(*self.asset_tree.get_children())
        self._asset_paths.clear()
        self.asset_tree.insert("", "end", values=("Finding related sounds…", "", ""))
        self.page_label.configure(text="Searching…")
        self.total_label.configure(text="Finding related sounds…")
        self.previous_page_button.configure(state="disabled")
        self.next_page_button.configure(state="disabled")
        self._show_selected_asset()
        options = {
            "search_text": search_text, "tag_filter": self.active_tag_filter,
            "favorites_only": self.favorites_only, "library_root": library_root,
            "exclude_path": self._related_example, "limit": self._page_size + 1,
            "offset": self._page_index * self._page_size, "sort_by": self._sort_column,
            "sort_reverse": self._sort_reverse, "include_durations": True,
        }
        request = (key, options)
        if self._related_page_job is not None:
            self._related_pending = None if key == self._related_job_key else request
            return
        self._start_related_page(request)

    def _start_related_page(self, request):
        key, options = request
        results = queue.Queue()
        self._related_page_job = results
        self._related_job_key = key

        def worker():
            reported = False
            try:
                try:
                    records = sorter_engine.list_indexed_assets(**options)
                    count_options = {
                        name: options[name] for name in (
                            "library_root", "search_text", "tag_filter", "favorites_only", "exclude_path",
                        )
                    }
                    count = sorter_engine.count_indexed_assets(**count_options)
                except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                    results.put((key, None, None, error))
                else:
                    results.put((key, records, count, None))
                reported = True
            finally:
                if not reported:
                    results.put((key, None, None, RuntimeError(
                        f"Unexpected related search error: {sys.exc_info()[1]}"
                    )))

        try:
            threading.Thread(target=worker, daemon=True).start()
        except (OSError, RuntimeError) as error:
            results.put((key, None, None, error))
        self.after(30, self._finish_related_page)

    def _finish_related_page(self):
        try:
            key, records, count, error = self._related_page_job.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_related_page)
            return
        self._related_page_job = None
        self._related_job_key = None
        pending, self._related_pending = self._related_pending, None
        if pending is not None:
            self._start_related_page(pending)
            return
        current = (
            self._current_selection_scope(), self._page_index, self._page_size,
            self._sort_column, self._sort_reverse, self._related_epoch,
        )
        if self._related_example is None:
            return
        if key != current:
            self._safe_render_results()
            return
        if error is not None:
            self._reset_related()
            self._reload_filter_results()
            messagebox.showerror("Find related sounds", str(error), parent=self.winfo_toplevel())
            return
        self._related_page_data = (key, records, count)
        self._safe_render_results()

    def _sort_assets(self, column):
        sort_column = {
            "#0": "fingerprint", "Filename": "filename", "Length": "duration", "Folder": "folder",
        }[column]
        self._sort_reverse = not self._sort_reverse if self._sort_column == sort_column else False
        self._sort_column = sort_column
        self._page_index = 0
        for heading in ("Filename", "Length", "Folder"):
            self.asset_tree.heading(
                heading,
                text=(f"{heading} {'v' if self._sort_reverse else '^'}"
                      if heading == column else f"{heading} <>"),
            )
        gui_theme.fingerprint_heading(self.asset_tree, self._sort_reverse if column == "#0" else None)
        self._render_results(load_sidebar=False)

    def _previous_page(self):
        if self._page_index:
            self._page_index -= 1
            self._render_results()

    def _next_page(self):
        if not self.next_page_button["state"] == "disabled":
            self._page_index += 1
            self._render_results()

    def _apply_filter(self):
        self._page_index = 0
        self._render_results()

    def _refresh_collections(self, tags, collection_counts=None):
        collection_counts = collection_counts or {}
        self.collection_list.delete(0, "end")
        for collection in (
            "All sounds", "Favorites", "Loops", "One-shots", "MIDI"
        ):
            count = collection_counts.get(collection)
            label = f"{collection}  ({count:,})" if count is not None else collection
            self.collection_list.insert("end", label)
        self._set_collection_selection()
        self._render_tag_browser(tags)

    def _size_tag_navigation(self, event):
        self.tag_browser_status.configure(wraplength=max(100, event.width))

    def _explain_tag_sources(self):
        show_notice(
            self.winfo_toplevel(), "Library tag sources",
            "Live tags: the tags you added in Live, plus Live's automatic tags read from its catalog. "
            "Use Reload tags from Live after changing automatic tags in Live. The catalog may miss some tags, "
            "such as tags inherited from folders, and sounds outside your User Library are not included.\n\n"
            "Edit Live tags… changes only the tags you added; automatic tags can be changed only in Live. "
            "Its suggestions come from Live's tag list; use Change suggestion source… if you have more "
            "than one Live database.\n\n"
            "Generated tags (category: and name:) are made by this app from file names. "
            "They are not Live tags.\n\n"
            "Auto-check saved tag edits rereads tags saved with each sound while Library is open. Rescan library finds "
            "new or deleted sounds. The tag list's group, source and Find controls only filter "
            "that list; they don't change your sound selection or search."
        )

    def _schedule_tag_navigation(self, *_args):
        if self._tag_browser_after_id is not None:
            self.after_cancel(self._tag_browser_after_id)
        self._tag_browser_after_id = self.after(100, self._tag_navigation_changed)

    def _tag_navigation_changed(self, _event=None):
        if self._tag_browser_after_id is not None:
            self.after_cancel(self._tag_browser_after_id)
            self._tag_browser_after_id = None
        self._render_tag_browser(self._cached_tags)

    def _render_tag_browser(self, tags):
        if self._tag_render_after_id is not None:
            self.after_cancel(self._tag_render_after_id)
            self._tag_render_after_id = None
        self.tag_list.delete(0, "end")
        self._tag_render_generation += 1
        groups = sorted({
            tag[len(ableton_tags.CACHE_PREFIX):].split("|")[0]
            for tag, _count in tags if tag.startswith(ableton_tags.CACHE_PREFIX)
        })
        self.tag_group_picker.configure(values=("All groups", *groups))
        if self.tag_group_var.get() not in ("All groups", *groups):
            self.tag_group_var.set("All groups")
        self.tag_group_picker.configure(
            state="readonly" if self.tag_source_var.get() in ("All tags", "Live tags") else "disabled"
        )
        source = self.tag_source_var.get()
        group = self.tag_group_var.get()
        search = self.tag_search_var.get().strip().casefold()
        rows = []
        for tag, count in tags:
            if tag.startswith(ableton_tags.CACHE_PREFIX):
                kind = "Live tags"
                label = tag[len(ableton_tags.CACHE_PREFIX):]
                rank = 0
            elif tag.startswith(("category:", "name:")):
                kind, label, rank = "Generated tags", tag, 2
            else:
                continue
            if source != "All tags" and source != kind:
                continue
            if source in ("All tags", "Live tags") and group != "All groups":
                if kind == "Generated tags" or label.split("|")[0] != group:
                    continue
            if search and search not in label.casefold():
                continue
            display = f"Live: {label}" if kind == "Live tags" else label
            rows.append((rank, label.casefold(), tag, count, display))
        rows.sort(key=lambda row: (row[0], row[1], row[2]))
        self._tag_browser_rows = [(tag, count, display) for _rank, _label, tag, count, display in rows]
        live_count = sum(tag.startswith(ableton_tags.CACHE_PREFIX) for tag, _count in tags)
        self.tag_browser_status.configure(
            text=f"{len(rows):,} tags; {live_count:,} Live.\n"
            "Counts follow search / collection; catalog tags may be out of date."
        )
        if not rows:
            self.tag_list.insert("end", NO_TAGS_LABEL)
            return
        self._insert_tag_batch(self._tag_browser_rows, 0, self._tag_render_generation)

    def _insert_tag_batch(self, tags, start, generation):
        if generation != self._tag_render_generation:
            return
        batch_end = min(start + 250, len(tags))
        for _tag, count, display in tags[start:batch_end]:
            self.tag_list.insert("end", f"{display}  ({count})")
        if batch_end < len(tags):
            self._tag_render_after_id = self.after(
                1, lambda: self._insert_tag_batch(
                    tags, batch_end, generation
                )
            )
            return
        self._tag_render_after_id = None
        if self.active_tag_filter and (
            self._tag_selection_generation != generation
            and not self.tag_list.curselection()
        ):
            for index, (tag, _count, _display) in enumerate(tags):
                if tag.lower() == self.active_tag_filter.lower():
                    self.tag_list.selection_set(index)
                    self.tag_list.see(index)
                    break

    def _tag_released(self, event):
        index = self.tag_list.nearest(event.y)
        if index < 0 or index >= self.tag_list.size():
            return
        if self.tag_list.get(index) == NO_TAGS_LABEL:
            self.tag_list.selection_clear(0, "end")
            return
        self._updating_browser_filters = True
        try:
            self.tag_list.selection_clear(0, "end")
            self.tag_list.selection_set(index)
        finally:
            self._updating_browser_filters = False
        self._apply_browser_tag_index(index)

    def _apply_browser_tag_index(self, index):
        if index < len(self._tag_browser_rows):
            self._apply_tag_filter(self._tag_browser_rows[index][0], exact=True)

    def _set_collection_selection(self):
        was_updating = self._updating_browser_filters
        self._updating_browser_filters = True
        try:
            self.collection_list.selection_clear(0, "end")
            collection_index = {
                "All sounds": 0, "Favorites": 1, "Loops": 2,
                "One-shots": 3, "MIDI": 4
            }
            if self._active_collection in collection_index:
                self.collection_list.selection_set(
                    collection_index[self._active_collection]
                )
        finally:
            self._updating_browser_filters = was_updating

    def _collection_selected(self, _event):
        if self._updating_browser_filters:
            return
        selection = self.collection_list.curselection()
        if not selection:
            return
        collections = (
            "All sounds", "Favorites", "Loops", "One-shots", "MIDI"
        )
        self.stop_sound()
        self._active_collection = collections[selection[0]]
        self.active_tag_filter = ""
        self.favorites_only = self._active_collection == "Favorites"
        self._page_index = 0
        self._updating_browser_filters = True
        try:
            self.tag_list.selection_clear(0, "end")
        finally:
            self._updating_browser_filters = False
        self._safe_render_results()
        self._request_sidebar_load(gui_theme.USER_LIBRARY_PATH)

    def _tag_selected(self, _event):
        if self._updating_browser_filters:
            return
        selection = self.tag_list.curselection()
        if not selection:
            return
        if self.tag_list.get(selection[0]) == NO_TAGS_LABEL:
            return
        self._apply_browser_tag_index(selection[0])

    def _apply_tag_filter(self, value, exact=False):
        self.stop_sound()
        self.active_tag_filter = value if exact else value.rsplit("  (", 1)[0]
        self.favorites_only = self._active_collection == "Favorites"
        self._page_index = 0
        self._tag_selection_generation = getattr(
            self, "_tag_render_generation", 0
        )
        self._safe_render_results()

    def _safe_render_results(self):
        try:
            self._render_results(load_sidebar=False)
        except (
            OSError, ValueError, KeyError, TypeError, tk.TclError,
            sorter_engine.sqlite3.Error
        ) as error:
            self._set_status(f"Browser update failed: {error}")
            messagebox.showerror("Library", str(error))

    def _set_status(self, text):
        if self.status_label_ref:
            self.status_label_ref.config(
                text=text,
                fg=gui_theme.THEME["accent_gold"]
            )

    def _show_selected_asset(self, selection_summary=None):
        paths = sorted(self._selection_paths)
        if len(paths) == 1:
            self.playback_row.pack(fill="x", padx=10, pady=(8, 0), after=self._inspector_header)
            self.waveform_canvas.pack(fill="x", padx=10, pady=(0, 6),
                                      before=self.find_related_button.master)
        else:
            self.playback_row.pack_forget()
            self.waveform_canvas.pack_forget()
        self.related_waveform.select(paths if self._related_example is not None else ())
        self.related_play_selected.configure(state="normal" if len(paths) == 1 else "disabled")
        if len(paths) != 1:
            self._auto_play.update((), True)
            self.stop_sound()
        self.assigned_tags_text.configure(state="normal")
        self.assigned_tags_text.delete("1.0", "end")
        self.assigned_tags_text.insert(
            "end", "Loading assigned tags…" if paths else "Select sounds to see their assigned tags."
        )
        self.assigned_tags_text.configure(state="disabled")
        off_page = len(self._selection_paths - set(self._asset_paths.values()))
        self.selection_count_var.set(
            f"{len(paths):,} sound{'s' if len(paths) != 1 else ''} selected"
            + (f" ({off_page:,} off page)" if off_page else "")
            if paths else "No sounds selected"
        )
        state = "normal" if paths else "disabled"
        self._selection_buttons["Clear selection"].configure(state=state)
        self._selection_buttons["Select all matching"].configure(
            state="normal" if self._asset_paths else "disabled"
        )
        self._sound_actions_enabled = bool(paths)
        self.find_related_button.configure(state="normal" if len(paths) == 1 else "disabled")
        self._set_edit_live_tags_enabled(
            bool(paths)
            and self._live_refresh_queue is None
            and self._live_batch_dialog is None
        )
        try:
            if selection_summary is None and len(paths) > 500:
                self.selected_asset_var.set(f"{len(paths):,} sounds selected")
                self.selected_tags_var.set("Loading selection tags in the background. You can clear or change selection.")
                self.play_button.configure(state="disabled")
                self._sound_actions_enabled = False
                self._set_edit_live_tags_enabled(False)
                self.stop_sound()
                self.waveform.select(())
                self.waveform_canvas.delete("all")
                if self._selection_summary_queue is None:
                    results = queue.Queue()
                    self._selection_summary_queue = results
                    revision = self._selection_revision
                    scope = self._current_selection_scope()
                    def worker():
                        try:
                            result = sorter_engine.summarize_asset_selection(paths)
                        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                            self._auto_play.update((), True)
                            results.put(error)
                        else:
                            results.put(result)
                    threading.Thread(target=worker, daemon=True).start()
                    self.after(30, self._finish_selection_summary, paths, revision, scope)
                return
            if isinstance(selection_summary, Exception):
                raise selection_summary
            summary = selection_summary if selection_summary is not None else sorter_engine.summarize_asset_selection(paths)
            lines = []
            conflicts = summary.get("conflicting_live_counts", {})
            if conflicts:
                lines.append("May differ in Live: conflicting tag decisions")
                lines.extend(
                    f"{' > '.join(tag.split('|'))} ({count:,}/{len(paths):,})"
                    for tag, count in sorted(conflicts.items())
                )
                lines.append("Review these tags in Live before removing or renaming them.")
                lines.append("")
            if self._related_example is not None and len(paths) == 1:
                present = {
                    tag.casefold(): tag for tag in summary["live_counts"]
                    if tag not in conflicts
                }
                shared = [present[tag.casefold()] for tag in self._related_tags if tag.casefold() in present]
                lines.append(f"Shared Live tags with {os.path.basename(self._related_example)}")
                lines.extend(" > ".join(tag.split("|")) for tag in shared)
                if not shared:
                    lines.append("Tags changed since this search. Refresh and search again.")
                lines.append("")
            for label, counts in (
                ("Generated (search / classification)", summary["generated_counts"]),
                ("Live tags (catalog snapshot may be out of date)", summary["live_counts"]),
                ("Live Collections", summary["collection_counts"]),
            ):
                lines.append(label)
                lines.extend(
                    f"{' > '.join(tag.split('|'))}"
                    + (f" ({count:,}/{len(paths):,})" if len(paths) > 1 else "")
                    for tag, count in sorted(counts.items())
                )
                if not counts:
                    lines.append("None")
                lines.append("")
            self.assigned_tags_text.configure(state="normal")
            self.assigned_tags_text.delete("1.0", "end")
            self.assigned_tags_text.insert(
                "end", "\n".join(lines) if paths else "Select sounds to see their assigned tags."
            )
            self.assigned_tags_text.configure(state="disabled")
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            for control in (self.play_button, self.find_related_button):
                control.configure(state="disabled")
            self._sound_actions_enabled = False
            self._set_edit_live_tags_enabled(False)
            self.selected_asset_var.set("Selection is out of date")
            self.selected_tags_var.set("Clear selection or rescan the Library before editing.")
            self.assigned_tags_text.configure(state="normal")
            self.assigned_tags_text.delete("1.0", "end")
            self.assigned_tags_text.insert("end", "Assignments unavailable: selection is out of date.")
            self.assigned_tags_text.configure(state="disabled")
            self._set_status(f"Live tag summary unavailable: {error}")
            return
        self.play_button.configure(state="normal" if len(paths) == 1 else "disabled")
        self.waveform.select(())
        self.waveform_canvas.delete("all")
        if not paths:
            self.selected_asset_var.set("No sound selected")
            self.selected_tags_var.set(
                "Select a sound to inspect it.\n"
                "Shift/Ctrl (Command on Mac): select several."
            )
            return
        if len(paths) > 1:
            self.stop_sound()
            self.selected_asset_var.set(f"{len(paths):,} sounds selected")
            self.selected_tags_var.set(
                "Right-click for tags, Favorites, or quarantine. Actions apply to every selected sound. "
                "Playback is available for a single sound."
            )
            return
        path = paths[0]
        record = sorter_engine.get_indexed_asset(path)
        if record is None:
            self._auto_play.update((), True)
            self.selected_asset_var.set("No sound selected")
            self.selected_tags_var.set("The selected sound is no longer indexed.")
            return
        self.selected_asset_var.set(record["filename"])
        folder = os.path.relpath(os.path.dirname(path), gui_theme.USER_LIBRARY_PATH)
        self.selected_tags_var.set(
            f"Folder: {'User Library' if folder == '.' else folder}"
        )
        self._draw_waveform(path)
        is_midi = os.path.splitext(path)[1].lower() in (".mid", ".midi")
        self._autoplay_selection(() if is_midi else (path,))

    def _finish_selection_summary(self, paths, revision, scope):
        if self._selection_summary_queue is None:
            return
        try:
            summary = self._selection_summary_queue.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_selection_summary, paths, revision, scope)
            return
        self._selection_summary_queue = None
        if (
            revision != self._selection_revision
            or scope != self._current_selection_scope()
            or set(paths) != self._selection_paths
        ):
            self._show_selected_asset()
            return
        self._show_selected_asset(selection_summary=summary)

    def _draw_waveform(self, path):
        self.waveform.select((path,))

    def _seek_waveform(self, path, seconds):
        self._audio_preview.set_status_handler(self._set_status)
        try:
            self._audio_preview.seek(path, seconds)
        except (OSError, ValueError) as error:
            self._set_status(f"Could not play from that point: {error}")
        else:
            self._set_status(f"Playing from {format_duration(seconds)}.")

    def toggle_selected_favorite(self):
        try:
            paths = self._selected_paths()
            if len(paths) > 1:
                self._update_selected_tag("favorite")
                return
            path = self._selected_path()
            record = sorter_engine.get_indexed_asset(path)
            if record is None:
                raise ValueError("The selected sound is no longer indexed.")
            if not self._update_selected_tag("favorite", remove="favorite" in record["tags"]):
                return
            if self.status_label_ref:
                self.status_label_ref.config(
                    text="Live Favorites updated.",
                    fg=gui_theme.THEME["accent_neon"]
                )
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror("Live Favorites Update Failed", str(error))

    def _selected_path(self):
        paths = self._selected_paths()
        if len(paths) != 1:
            raise ValueError("Select exactly one sound for playback or details.")
        return paths[0]

    def _selected_paths(self):
        self._capture_page_selection()
        paths = sorted(self._selection_paths)
        if not paths:
            raise ValueError("Select at least one indexed sound.")
        return paths

    def _current_selection_scope(self):
        return (
            gui_theme.USER_LIBRARY_PATH, self.search_var.get(),
            self.active_tag_filter, self.favorites_only, self._active_collection,
            self.__dict__.get("_related_example"),
        )

    def _capture_page_selection(self):
        visible = set(self._asset_paths.values())
        selected = {
            self._asset_paths[item] for item in self.asset_tree.selection()
            if item in self._asset_paths
        }
        updated = (self._selection_paths - visible) | selected
        if updated != self._selection_paths:
            self._selection_paths = updated
            self._selection_revision += 1

    def _page_selection_changed(self, _event=None):
        self._capture_page_selection()
        self._show_selected_asset()

    def _place_dialog(self, dialog, width, height):
        """Place a child dialog near the Library window and keep it on screen."""
        parent = self.winfo_toplevel()
        dialog.geometry(f"{width}x{height}")
        gui_theme.configure_window_owner(dialog, parent)
        gui_theme.center_window(dialog, parent)
        dialog.lift()
        dialog.focus_force()

    def _clear_selection(self):
        self._selection_paths.clear()
        self._selection_revision += 1
        self.asset_tree.selection_remove(self.asset_tree.selection())
        self._show_selected_asset()

    def _discard_selection(self, paths):
        self._capture_page_selection()
        discarded = set(paths)
        if not discarded:
            return
        self._selection_paths.difference_update(discarded)
        self._selection_revision += 1
        self.asset_tree.selection_remove(tuple(
            item for item in self.asset_tree.selection()
            if self._asset_paths.get(item) in discarded
        ))

    def _select_all_matching(self):
        if self._select_all_queue is not None:
            return
        self._capture_page_selection()
        scope = self._current_selection_scope()
        revision = self._selection_revision
        root, search, tag, favorites, collection, exclude_path = scope
        search = self._browser_search(search, collection)
        results = queue.Queue()
        self._select_all_queue = results
        self._set_status("Capturing all matching sounds for selection…")
        def worker():
            try:
                paths = sorter_engine.list_indexed_assets(
                    search, tag, favorites, library_root=root, limit=-1, paths_only=True,
                    **({"exclude_path": exclude_path} if exclude_path is not None else {}),
                )
            except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                results.put((None, error))
            else:
                results.put((paths, None))
        threading.Thread(target=worker, daemon=True).start()
        self.after(30, self._finish_select_all, scope, revision)

    def _finish_select_all(self, scope, revision):
        try:
            paths, error = self._select_all_queue.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_select_all, scope, revision)
            return
        self._select_all_queue = None
        self._capture_page_selection()
        if error is not None:
            messagebox.showerror("Selection Failed", str(error))
            return
        if scope != self._current_selection_scope() or revision != self._selection_revision:
            self._set_status("Select all cancelled because filters or selection changed.")
            return
        self._selection_scope = scope
        self._selection_paths = set(paths)
        self._selection_revision += 1
        self.asset_tree.selection_set(tuple(
            item for item, path in self._asset_paths.items() if path in self._selection_paths
        ))
        self._show_selected_asset()
        self._set_status(f"Captured {len(paths):,} matching sounds. Changing filters clears selection.")

    def _move_selected_to_quarantine(self, paths=None):
        if self._quarantine_pending:
            return
        try:
            paths = tuple(self._selected_paths()) if paths is None else tuple(paths)
            if not paths:
                raise ValueError("Select one or more sounds first.")
        except ValueError as error:
            show_notice(self.winfo_toplevel(), "Move to quarantine", str(error))
            return
        organizer = getattr(self.winfo_toplevel(), "organize_panel", None)
        if organizer is None:
            messagebox.showerror(
                "Move to quarantine", "The quarantine workflow is unavailable. Reopen the application.",
                parent=self.winfo_toplevel(),
            )
            return
        self.stop_sound()
        self._quarantine_pending = True

        def status(message):
            if self.winfo_exists():
                self._set_status(message)

        def complete(moved_paths, message):
            self._quarantine_pending = False
            if self.winfo_exists():
                self._discard_selection(moved_paths)
                self.invalidate_library()
                self._show_selected_asset()
                status(message)

        if not organizer.open_bloat_cleanup(
            paths=paths, dialog_parent=self.winfo_toplevel(), on_complete=complete, on_status=status,
        ):
            self._quarantine_pending = False
            self._show_selected_asset()
            status("Quarantine preview did not start. Your selection is unchanged.")

    def _open_bloat_cleanup(self):
        try:
            paths = self._selected_paths()
            chooser_options = {
                "parent": self,
                "title": "Choose an archive folder",
            }
            last_cold_storage = sorter_engine.BLOAT_COLD_STORAGE_PATH
            if last_cold_storage and os.path.isdir(last_cold_storage):
                chooser_options["initialdir"] = last_cold_storage
            cold_storage = filedialog.askdirectory(**chooser_options)
            if not cold_storage:
                return
            try:
                sorter_engine.set_bloat_cold_storage_path(cold_storage)
            except (OSError, ValueError) as error:
                messagebox.showwarning(
                    "Folder preference not saved",
                    "The selected folder will be used this time, but could not be remembered:\n"
                    + str(error),
                    parent=self,
                )
            plan = sorter_engine.plan_bloat_cleanup(
                paths, cold_storage, library_root=gui_theme.USER_LIBRARY_PATH,
                include_favorites=False,
                include_live_tagged=False,
            )
            entries = plan["entries"]
            skipped = plan["skipped"]
            preview = (
                f"Ready to move {len(entries):,} sound(s) to:\n{cold_storage}\n\n"
                f"Need attention before moving: {len(skipped):,}\n"
                "Live Favorites and manually Live-tagged sounds are excluded. "
                "Ableton Live Collections are not checked.\n"
                "Files will be moved, not deleted. Existing Live sidecars, app tags, "
                "and undo/recovery records are preserved."
            )
            preview += gui_theme.quarantine_replacement_note(entries)
            if skipped:
                preview += "\n\nItems needing attention:\n" + "\n".join(
                    f"- {item['source']}: {item['reason']}" for item in skipped[:5]
                )
            if not entries:
                show_notice(
                    self.winfo_toplevel(), "Archive preview", preview,
                    heading="Nothing is ready to move",
                )
                return
            if not ask_confirm(
                self.winfo_toplevel(), "Review quarantine preview", preview,
                "Replace & move approved sounds"
                if any("previous_destination" in entry for entry in entries) else "Move approved sounds",
            ):
                return
            lease = gui_theme.claim_library_job(self, "Archive cleanup")
            if lease is None:
                return
            self._bloat_cleanup_queue = queue.Queue()
            self._set_status("Moving approved sounds to the archive folder…")
            def work():
                try:
                    result = sorter_engine.apply_bloat_cleanup(plan)
                except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
                    self._bloat_cleanup_queue.put((None, error))
                else:
                    self._bloat_cleanup_queue.put((result, None))
            gui_theme.start_background_job(
                self, work, lease=lease, release_lease=True,
            )
            self.after(30, self._finish_bloat_cleanup)
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror("Archive move", str(error))

    def _finish_bloat_cleanup(self):
        if self._bloat_cleanup_queue is None:
            return
        try:
            result, error = self._bloat_cleanup_queue.get_nowait()
        except queue.Empty:
            self.after(30, self._finish_bloat_cleanup)
            return
        self._bloat_cleanup_queue = None
        if error is not None:
            self.invalidate_library()
            self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
            messagebox.showerror(
                "Archive move failed",
                f"{error}\n\nSome sounds may have moved before the error. "
                "Review the Library and History / Recovery.",
                parent=self.winfo_toplevel(),
            )
            return
        self._discard_selection(result["moved_paths"])
        self.invalidate_library()
        if result["moved"]:
            self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
        moved = result["moved"]
        details = f"Moved {moved:,} sound(s) to the archive folder."
        if result.get("replaced"):
            details += (
                f"\n\nReplaced {result['replaced']:,} existing quarantine file(s). "
                "Their previous versions are saved in Previous versions."
            )
        if result["cancelled"]:
            details += "\n\nStopped before all approved sounds were processed."
        if result["errors"]:
            details += "\n\nReview needed:\n" + "\n".join(result["errors"][:8])
        self._set_status(details.replace("\n", " "))
        if result["log_path"]:
            details += "\n\n" + undo_hint("moves")
        show_notice(
            self.winfo_toplevel(), "Archive move complete", details,
            heading="Cleanup complete" if not result["errors"] and not result["cancelled"] else "Cleanup needs review",
        )

    def bulk_remove_favorite(self):
        try:
            self._update_selected_tag("favorite", remove=True)
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror("Live Favorites Update Failed", str(error))

    def _update_selected_tag(self, tag, remove=False):
        paths = self._selected_paths()
        normalized_tag = tag.strip().lower()
        if normalized_tag != "favorite":
            raise ValueError("App-only tags have been removed. Use Edit Live tags instead.")
        return self._update_favorites(paths, remove=remove)

    def _update_favorites(self, paths, *, remove=False, parent=None):
        paths = tuple(paths)
        if not paths:
            raise ValueError("Select one or more sounds first.")
        off_page = len(set(paths) - set(self._asset_paths.values()))
        if parent is None and off_page and not ask_confirm(
            self.winfo_toplevel(), "Update captured selection",
            f"{'Remove' if remove else 'Apply'} favorite "
            f"for {len(paths):,} selected sounds, including {off_page:,} off the current page.\n"
            "This changes membership in Live's red Favorites Collection, not Live keyword tags.",
            "Update selected"
        ):
            return False
        lease = gui_theme.claim_library_job(parent or self, "Favorite update")
        if lease is None:
            return False
        with lease:
            sorter_engine.bulk_update_asset_tags(paths, "favorite", remove=remove)
        if remove and (
            len(paths) > 1 or self.favorites_only or self.active_tag_filter == "favorite"
        ):
            self._discard_selection(paths)
        self._render_results(refresh_sidebar=True)
        self.winfo_toplevel().event_generate("<<LibraryChanged>>", when="tail")
        self._set_status(
            f"{'Removed from' if remove else 'Added to'} Live Favorites for "
            f"{len(paths):,} sound{'s' if len(paths) != 1 else ''}."
        )
        return True

    def play_selected_sound(self):
        try:
            self._play_sound(self._selected_path())
        except (OSError, ValueError, sorter_engine.sqlite3.Error) as error:
            messagebox.showerror("Play Sound", str(error))

    def _play_sound(self, path):
        self._audio_preview.set_status_handler(self._set_status)
        if self._audio_preview.play(path):
            self._set_status("Playback opened in your default player; stop it there.")

    def _autoplay_selection(self, paths):
        self._audio_preview.set_status_handler(self._set_status)
        try:
            path = self._auto_play.update(paths, True)
        except (OSError, ValueError) as error:
            self._set_status(autoplay_error_message(error))
        else:
            if path:
                self._set_status("Playing sound. Click the waveform to play from another point.")

    def stop_sound(self):
        preview = getattr(self, "_audio_preview", None)
        if preview is not None:
            preview.stop()
