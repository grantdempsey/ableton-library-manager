# tab_exclusions.py - Piece 1: Framework Imports & Configuration Synchronization
import tkinter as tk
import json
import hashlib
from tkinter import ttk, filedialog
import gui_theme
import sorter_engine
from tab_matrix import ask_confirm, show_notice, messagebox

class ExclusionsTab(ttk.Frame):
    def __init__(self, parent):
        """Initializes the folder tracking block ignore rule dashboard array."""
        super().__init__(parent)
        
        self.resolved_backend_key = "IGNORED_DIRECTORIES"
        self.active_exclusions_set = set()
        self.configuration_read_only = bool(
            sorter_engine.CONFIG_LOAD_ERROR or sorter_engine.XO_CONFIG_LOAD_ERROR
        )
        self.configuration_error = (
            sorter_engine.CONFIG_LOAD_ERROR or sorter_engine.XO_CONFIG_LOAD_ERROR
        )
        
        # Pull configurations and align memory slots
        self.synchronize_backend_variables()

        self.setup_ui_layout()
        self.refresh_exclusion_list()
        self.bind("<Visibility>", self._refresh_external_exclusions, add="+")
        try:
            pending = sorter_engine.pending_legacy_exclusions()
            if pending:
                missing = sorted({name for entry in pending for name in entry["missing"]})
                self.configuration_notice.config(
                    text="Import/Organize is blocked until previous exclusions are reviewed: "
                         + ", ".join(missing),
                )
        except (OSError, ValueError) as error:
            self.configuration_notice.config(text=f"Previous exclusions review failed: {error}")

    def synchronize_backend_variables(self):
        """Maps the configuration loaded by application startup into the UI."""
        if hasattr(sorter_engine, 'IGNORED_DIRECTORIES'):
            raw_val = sorter_engine.IGNORED_DIRECTORIES
            if isinstance(raw_val, (list, set)):
                self.active_exclusions_set = set(raw_val)

        # 🌟 CORE DEFENSIVE AUTOMATION:
        # Guarantees unpitched loop containers are protected right out of the box
        if "No Key Info" not in self.active_exclusions_set:
            self.active_exclusions_set.add("No Key Info")

    def _refresh_external_exclusions(self, event=None):
        if event is not None and event.widget is not self:
            return False
        current = set(sorter_engine.IGNORED_DIRECTORIES) | {"No Key Info"}
        if current == self.active_exclusions_set:
            return False
        self.active_exclusions_set = current
        self.refresh_exclusion_list()
        return True

    def update_configuration_state(self):
        """Lock edits once the shared profile has failed to load or save."""
        error = sorter_engine.CONFIG_LOAD_ERROR or sorter_engine.XO_CONFIG_LOAD_ERROR
        if error and not getattr(self, "configuration_read_only", False):
            self.configuration_read_only = True
            self.configuration_error = error
            if hasattr(self, "ent_pattern"):
                ExclusionsTab._set_edit_controls(self, "disabled")
                notice = getattr(self, "configuration_notice", None)
                if notice is not None:
                    notice.config(
                        text=f"Configuration could not be loaded. This list is read-only until it is repaired.\n{error}"
                    )
        return getattr(self, "configuration_read_only", False)

    def _set_edit_controls(self, state):
        for control in (getattr(self, "ent_pattern", None),
                        getattr(self, "btn_add", None),
                        getattr(self, "btn_remove", None),
                        getattr(self, "btn_review", None)):
            if control is not None:
                control.config(state=state)

    def flush_changes_to_backend_memory(self):
        """Publish the new selection only after the profile was saved successfully."""
        if ExclusionsTab.update_configuration_state(self):
            return False
        try:
            sorter_engine.save_ignored_directories(self.active_exclusions_set)
        except (OSError, ValueError) as error:
            self.active_exclusions_set = set(sorter_engine.IGNORED_DIRECTORIES) | {"No Key Info"}
            self.configuration_read_only = True
            self.configuration_error = str(error)
            ExclusionsTab._set_edit_controls(self, "disabled")
            notice = getattr(self, "configuration_notice", None)
            if notice is not None:
                notice.config(
                    text=f"Configuration could not be saved. This list is read-only until it is repaired.\n{error}"
                )
            messagebox.showerror("Could not save exclusions", str(error))
            return False
        return True

    def setup_ui_layout(self):
        """Draws the simplified high-fidelity exclusion panels with all headers stripped down."""
        t = gui_theme.THEME

        # 1. Main Simplified Title Header
        header_lbl = ttk.Label(self, text="Folder exclusions", font=("Segoe UI", 12, "bold"))
        header_lbl.pack(anchor="w", padx=15, pady=15)
        tk.Label(
            self,
            text="Add folder names that the app should leave alone while scanning. "
                 "Names are shown in lowercase and matched without regard to capitalization.",
            font=("Segoe UI", 9), bg=t["bg_dark"], fg=t["fg_muted"],
            justify="left", anchor="w", wraplength=900
        ).pack(fill="x", padx=15, pady=(0, 8))

        # 2. INPUT SELECTION TRAY
        input_group = ttk.LabelFrame(self, text=" Add a folder to exclude ")
        input_group.pack(fill="x", padx=15, pady=10, ipady=5)

        f_row = tk.Frame(input_group, bg=t["bg_dark"])
        f_row.pack(fill="x", padx=15, pady=8)

        self.ent_pattern = tk.Entry(f_row, font=("Consolas", 10), bg=t["bg_field"], fg=t["fg_light"], bd=0, highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["tag_enabled"], relief="flat", insertbackground=t["fg_light"])
        self.ent_pattern.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 10))
        self.ent_pattern.bind("<Return>", lambda e: self.add_exclusion_pattern())

        btn_add = tk.Button(
            f_row, text="Add folder", font=("Segoe UI", 9, "bold"),
            bg=t["btn_primary"], fg=t["btn_primary_fg"],
            activebackground=t["btn_primary_hover"], activeforeground=t["btn_primary_fg"],
            bd=0, padx=20, command=self.add_exclusion_pattern
        )
        btn_add.pack(side="right")
        self.btn_add = btn_add
        self.configuration_notice = tk.Label(
            self, text="", font=("Segoe UI", 9), bg=t["bg_dark"],
            fg=t["accent_gold"], justify="left", anchor="w", wraplength=900,
        )
        self.configuration_notice.pack(fill="x", padx=15, pady=(0, 4))
        self.btn_review = tk.Button(
            self, text="Review previous exclusions", command=self.review_previous_settings,
            bg=t["btn_secondary"], fg=t["fg_light"],
        )
        self.btn_review.pack(anchor="w", padx=15, pady=(0, 4))
        if self.configuration_read_only:
            error = self.configuration_error or "The configuration could not be loaded."
            self.configuration_notice.config(
                text=f"Configuration could not be loaded. This list is read-only until it is repaired.\n{error}"
            )
            self._set_edit_controls("disabled")

        # 3. INSULATED STYLE CONFIGURATION
        try:
            style = ttk.Style(self.master)
            style.configure("Exclusions.Treeview", background=t["bg_field"], foreground=t["fg_light"], fieldbackground=t["bg_field"], rowheight=24, font=("Segoe UI", 9))

            style.map("Exclusions.Treeview",
                background=[("selected", t["tag_enabled"]), ("active", t["bg_field"])],
                foreground=[("selected", "white"), ("active", t["fg_light"])]
            )
        except Exception:
            pass

        # tab_exclusions.py - Piece 3: Treeview Generation Elements
        t = gui_theme.THEME

        # 4. ENTRY LISTING TABLE WINDOW DISPLAY CONTAINER
        grid_group = ttk.LabelFrame(self, text=" Excluded folders ")
        grid_group.pack(fill="both", expand=True, padx=15, pady=10)
        f_tree_frame = tk.Frame(grid_group, bg=t["bg_field"], bd=0, highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["border"], relief="flat")

        self.tree = ttk.Treeview(f_tree_frame, columns=("pattern",), show="headings", style="Exclusions.Treeview", selectmode="browse")
        self.tree.heading("pattern", text="Excluded folder")
        self._sort_exclusions = gui_theme.make_table_sortable(self.tree)
        self.tree.column("pattern", stretch=True, anchor="w", minwidth=300)
        self.tree.pack(side="left", fill="both", expand=True)

        scroll = ttk.Scrollbar(f_tree_frame, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.config(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._update_remove_state())

        self.btn_remove = tk.Button(
            grid_group, text="Remove selected", font=("Segoe UI", 9),
            bg=t["btn_secondary"], fg=t["fg_light"],
            activebackground=t["btn_danger_hover"], activeforeground="white",
            disabledforeground=t["fg_muted"], bd=1, padx=15, state="disabled",
            command=self.remove_exclusion_pattern,
        )
        self.btn_remove.pack(side="bottom", anchor="e", padx=10, pady=(0, 10))
        f_tree_frame.pack(fill="both", expand=True, padx=10, pady=10)

    def _update_remove_state(self):
        self.btn_remove.config(
            state="normal" if self.tree.selection() and not self.configuration_read_only else "disabled"
        )

    def refresh_exclusion_list(self):
        """Wipes and re-populates active registry logs into layout grids accurately."""
        self.tree.delete(*self.tree.get_children())
        self._exclusion_rows = {}
        groups = {}
        for item in sorted(self.active_exclusions_set, key=lambda value: (value.casefold(), value)):
            if item:
                groups.setdefault(item.casefold(), []).append(item)
        for items in groups.values():
            row = self.tree.insert("", tk.END, values=(items[0].lower(),))
            self._exclusion_rows[row] = set(items)
        self._sort_exclusions()
        self._update_remove_state()

    def add_exclusion_pattern(self):
        if self.update_configuration_state():
            return
        if self._refresh_external_exclusions():
            messagebox.showwarning(
                "Exclusions updated",
                "The exclusions changed elsewhere. Review the refreshed list and try again.",
                parent=self,
            )
            return
        token = self.ent_pattern.get().strip()
        if not token:
            messagebox.showwarning("Type a folder name", "Type the name of a folder to skip, then choose Add folder.")
            return
            
        if token.casefold() in {item.casefold() for item in self.active_exclusions_set}:
            messagebox.showinfo("Already excluded", "That folder name is already excluded; capitalization does not matter.")
            return
            
        self.active_exclusions_set.add(token)
        if not self.flush_changes_to_backend_memory():
            return
        self.refresh_exclusion_list()
        self.ent_pattern.delete(0, tk.END)

    def review_previous_settings(self):
        if self.update_configuration_state():
            return
        lease = gui_theme.claim_library_job(self, "Exclusions review")
        if lease is None:
            return
        merged = 0
        try:
            pending = sorter_engine.pending_legacy_exclusions()
            if not pending:
                path = filedialog.askopenfilename(
                    parent=self, title="Select a previous build's library_config.json",
                    filetypes=[("Profile JSON", "*.json")],
                )
                if not path:
                    return
                with open(path, "rb") as handle:
                    contents = handle.read()
                data = sorter_engine._validate_config(json.loads(contents))
                pending = [{
                    "path": path, "digest": hashlib.sha256(contents).hexdigest(),
                    "missing": data.get("IGNORED_DIRECTORIES", []),
                }]
            for entry in pending:
                if not ask_confirm(
                    self.winfo_toplevel(), "Restore previous exclusions?",
                    f"Profile: {entry['path']}\n\nFolders: {', '.join(entry['missing'])}\n\n"
                    "Merge these into the current exclusions list? Other settings are not replaced.",
                    "Merge exclusions",
                ):
                    continue
                sorter_engine.merge_legacy_exclusions(
                    entry["path"], expected_digest=entry.get("digest"),
                )
                merged += 1
            remaining = sorter_engine.pending_legacy_exclusions()
            self.configuration_notice.config(
                text="Previous exclusions still need review before sorting."
                if remaining else "Exclusions saved in the shared per-user profile."
            )
        except (OSError, ValueError) as error:
            saved = f"{merged} profile(s) were merged before the error. " if merged else ""
            messagebox.showerror("Could not review previous exclusions", saved + str(error), parent=self)
        finally:
            self.active_exclusions_set = set(sorter_engine.IGNORED_DIRECTORIES) | {"No Key Info"}
            self.refresh_exclusion_list()
            lease.release()

    def remove_exclusion_pattern(self):
        """Removes a chosen directory pattern from backend rules with an active safety verification gate."""
        if self.update_configuration_state():
            return
        if self._refresh_external_exclusions():
            messagebox.showwarning(
                "Exclusions updated",
                "The exclusions changed elsewhere. Review the refreshed list and try again.",
                parent=self,
            )
            return
        selected_target = self.tree.selection()
        if not selected_target:
            messagebox.showwarning(
                "Selection Error", "Select an excluded folder from the list first.",
            )
            return
            
        values = self.tree.item(selected_target[0], "values")
        if values and len(values) > 0:
            actual_token = values[0]
            saved_tokens = self._exclusion_rows[selected_target[0]]
            
            # 🚨 BASELINE SAFETY SYSTEM INTENT EXCLUSION:
            # Prevents you from accidentally removing core engine layout protection routes
            if actual_token.casefold() == "no key info":
                show_notice(
                    self.winfo_toplevel(), "Permission Denied",
                    "The 'No Key Info' rule is a built-in guard that keeps unpitched samples out of key-based sorting.\n\n"
                    "It can't be removed.",
                    heading="This rule can't be removed"
                )
                return
            
            confirm_purge = ask_confirm(
                self.winfo_toplevel(), "Verify Exclusion Removal",
                f"Stop skipping '{actual_token}'?\n\n"
                "It will be included in future sorting scans.",
                "Remove"
            )
            
            if confirm_purge:
                if self._refresh_external_exclusions():
                    messagebox.showwarning(
                        "Exclusions updated",
                        "The exclusions changed while you were confirming. Review the refreshed list and try again.",
                        parent=self,
                    )
                    return
                if saved_tokens & self.active_exclusions_set:
                    self.active_exclusions_set.difference_update(saved_tokens)
                    self.flush_changes_to_backend_memory()
                    self.refresh_exclusion_list()
