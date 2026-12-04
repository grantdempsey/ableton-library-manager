# AbletonLibraryManager.pyw - Complete Production Application Orchestrator
if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()

import tkinter as tk
from tkinter import ttk, filedialog
import platform
import queue
import time
import os
import json
import datetime
import logging
import threading

# Import Modular Studio Layout Tabs
from tab_manage import AddOrganizeTab
from tab_exclusions import ExclusionsTab
from tab_experimental import ExperimentalTab
from tab_tags import TagsTab
from tab_integrations import IntegrationsTab
import tab_cover
import tab_matrix
from tab_matrix import messagebox
import gui_theme
import performance_log
import ableton_tags
import sorter_engine
import xo_filter

class ProductionStudioManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        version = self._display_version()
        self.title(f"Ableton Library Manager — {version}")
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        width, height = self._window_dimensions(screen_width, screen_height)
        self.geometry(f"{width}x{height}")
        self.minsize(min(1020, width), min(700, height))
        try:
            startup_lease = gui_theme.claim_library_job(
                self, "Startup state recovery", notify=False,
            )
        except OSError as error:
            messagebox.showerror(
                "Could not secure application state",
                f"Startup recovery was not run and no library operation was started:\n\n{error}",
                parent=self,
            )
            self.destroy()
            return
        if startup_lease is None:
            messagebox.showwarning(
                "Another manager operation is active",
                "This manager could not secure library access for startup recovery. "
                "Close the other manager after its operation finishes, then restart this app.",
                parent=self,
            )
            self.destroy()
            return
        startup_lease_transferred = False
        try:
            startup_lease_transferred = self._initialize_with_startup_lease(startup_lease)
        finally:
            if not startup_lease_transferred and startup_lease.active:
                startup_lease.release()

    def _initialize_with_startup_lease(self, startup_lease):
        try:
            migration_warnings = sorter_engine.initialize_runtime_storage()
            sorter_engine.load_external_config()
        except (OSError, ValueError) as error:
            messagebox.showerror(
                "Application data migration failed",
                "Your existing state files were preserved. The application cannot continue "
                f"until migration succeeds:\n\n{error}",
                parent=self,
            )
            self.destroy()
            return False
        try:
            xo_filter.apply_custom_types()
        except (OSError, ValueError) as error:
            messagebox.showwarning(
                "XO folder configuration could not be loaded",
                "Built-in XO folder matching remains available, but custom XO folders "
                "could not be loaded. Repair the profile before editing Rules > Folder exclusions.\n\n"
                f"{error}",
                parent=self,
            )
        gui_theme.set_active_library_path(sorter_engine.ACTIVE_LIBRARY_PATH)
        self._startup_recovery_pending = True
        self._startup_recovery_results = queue.Queue()
        self._startup_rescan_after_id = None
        self.set_application_styling_theme()
        self.build_notebook_tabs()
        self._closing = False

        # 🌟 THE ABSOLUTE TERMINATOR PROTOCOL BINDING:
        # Explicitly monitors the OS window close (X) button action to intercept zombie worker threads
        self.install_shutdown_handlers()
        if migration_warnings:
            self.after(500, lambda: messagebox.showwarning(
                "Some older state was preserved",
                "A newer stable profile was kept where state files conflicted. "
                "The older files were not changed and remain available for manual recovery.\n\n"
                + "\n".join(migration_warnings[:12]),
                parent=self,
            ))
        self._start_startup_recovery(startup_lease)
        self._startup_rescan_after_id = self.after(1500, self._rescan_after_startup_recovery)
        return True

    @staticmethod
    def _display_version():
        try:
            import build_info
            return build_info.display_version()
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).error("Build identity unavailable: %s", error)
            return "Build identity unavailable"

    def report_callback_exception(self, exception_type, exception, traceback):
        logging.getLogger(__name__).error(
            "Unexpected interface callback failure",
            exc_info=(exception_type, exception, traceback),
        )
        last_frame = traceback
        while last_frame is not None and last_frame.tb_next is not None:
            last_frame = last_frame.tb_next
        location = {} if last_frame is None else {
            "error_module": last_frame.tb_frame.f_globals.get("__name__"),
            "error_line": last_frame.tb_lineno,
        }
        saved = performance_log.record(
            "ui_callback", time.perf_counter(), outcome="failed",
            error_type=exception_type.__name__, **location,
        )
        if getattr(self, "_reporting_callback_error", False):
            return
        self._reporting_callback_error = True
        try:
            diagnostic = (
                "A local diagnostic was saved in:\n"
                f"{performance_log.log_directory()}\n\n"
                "It contains the error type and code location, not sound names or contents. "
                "Nothing is sent automatically."
                if saved else
                "A local diagnostic could not be saved. Nothing was sent."
            )
            tab_matrix.show_notice(
                self, "Unexpected error",
                "Something went wrong. The last action may not have finished. "
                "Check the results and History / Recovery before trying again.\n\n" + diagnostic,
            )
        finally:
            self._reporting_callback_error = False

    @staticmethod
    def _window_dimensions(screen_width, screen_height):
        return (
            min(1440, max(320, screen_width - 60)),
            min(900, max(320, screen_height - 100)),
        )

    def open_history_recovery(self):
        existing = getattr(self, "_history_window", None)
        if existing is not None and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            self._refresh_history_list()
            return

        theme = gui_theme.THEME
        window = tk.Toplevel(self)
        self._history_window = window
        window.title("History / Recovery")
        gui_theme.configure_window_owner(window, self)
        window.geometry("820x480")
        window.minsize(700, 360)
        gui_theme.center_window(window, self)
        window.configure(bg=theme["bg_dark"])
        style = ttk.Style(window)
        style.configure(
            "History.TFrame", background=theme["bg_dark"],
        )
        style.configure(
            "History.Panel.TFrame", background=theme["bg_panel"],
        )
        style.configure(
            "History.TLabel", background=theme["bg_dark"], foreground=theme["fg_light"],
        )
        style.configure(
            "History.Heading.TLabel", background=theme["bg_dark"],
            foreground=theme["fg_light"], font=("Segoe UI", 12, "bold"),
        )
        style.configure(
            "History.Treeview", background=theme["bg_field"],
            fieldbackground=theme["bg_field"], foreground=theme["fg_light"],
            bordercolor=theme["border"], rowheight=28,
        )
        style.map(
            "History.Treeview",
            background=[("selected", theme["tag_enabled"])],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "History.Treeview.Heading", background=theme["btn_secondary"],
            foreground=theme["fg_light"], font=("Segoe UI", 9, "bold"), padding=6,
        )
        style.map(
            "History.Treeview.Heading",
            background=[("active", theme["btn_secondary_hover"])],
        )
        style.configure(
            "History.Primary.TButton", background=theme["btn_primary"],
            foreground=theme["btn_primary_fg"], padding=(10, 6), borderwidth=0,
        )
        style.map(
            "History.Primary.TButton",
            background=[("disabled", theme["btn_secondary"]), ("active", theme["btn_primary_hover"])],
            foreground=[("disabled", theme["fg_muted"])],
        )
        style.configure(
            "History.Secondary.TButton", background=theme["btn_secondary"],
            foreground=theme["fg_light"], padding=(10, 6), borderwidth=0,
        )
        style.map(
            "History.Secondary.TButton",
            background=[("active", theme["btn_secondary_hover"])],
            foreground=[("disabled", theme["fg_muted"])],
        )
        style.configure(
            "History.Danger.TButton", background=theme["btn_danger"],
            foreground="#ffffff", padding=(10, 6), borderwidth=0,
        )
        style.map(
            "History.Danger.TButton",
            background=[("active", theme["btn_danger_hover"])],
        )
        header = ttk.Frame(window, style="History.TFrame")
        header.pack(fill="x", padx=18, pady=(14, 8))
        ttk.Label(
            header, text="History / Recovery", style="History.Heading.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            header,
            text="Undo restores files where possible. Deleting history removes undo records, "
                 "not your library's audio. Fully undone history and the saved copies that let "
                 f"removed duplicates be put back are cleared after "
                 f"{sorter_engine.DUPLICATE_COPY_RETENTION_DAYS} days. "
                 "Entries tied to unfinished recovery are always kept.",
            wraplength=760, justify="left", style="History.TLabel",
        ).pack(anchor="w", pady=(4, 0))
        wrapper = ttk.Frame(window, style="History.Panel.TFrame")
        self._history_wrapper = wrapper
        self._history_recovery_progress_frame = ttk.Frame(window, style="History.TFrame")
        self._history_recovery_status = ttk.Label(
            self._history_recovery_progress_frame, style="History.TLabel",
        )
        self._history_recovery_status.pack(side="left")
        self._history_recovery_stop = ttk.Button(
            self._history_recovery_progress_frame, text="Stop",
            command=self.organize_panel.stop_recovery_scan, style="History.Secondary.TButton",
        )
        self._history_recovery_indicator = ttk.Progressbar(
            self._history_recovery_progress_frame, mode="indeterminate",
            style=gui_theme.green_progress_style(window),
        )
        self._history_recovery_indicator.pack(side="right", fill="x", expand=True, padx=(8, 0))
        wrapper.pack(fill="both", expand=True, padx=18, pady=6)
        columns = ("action", "created", "remaining")
        self._history_tree = ttk.Treeview(
            wrapper, columns=columns, show="headings", selectmode="browse",
            style="History.Treeview",
        )
        for column, heading, width in (
            ("action", "Operation", 160), ("created", "Date", 155),
            ("remaining", "Files to restore", 130),
        ):
            self._history_tree.heading(column, text=heading)
            self._history_tree.column(column, width=width, anchor="w")
        self._sort_history = gui_theme.make_table_sortable(
            self._history_tree,
            keys={"created": lambda value: (
                datetime.datetime.strptime(value, "%b %d, %Y %I:%M %p")
                if value != "—" else datetime.datetime.min
            )},
        )
        scroll = ttk.Scrollbar(wrapper, orient="vertical", command=self._history_tree.yview)
        self._history_tree.configure(yscrollcommand=scroll.set)
        self._history_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self._history_paths = {}
        self._history_remaining = {}
        actions = ttk.Frame(window, style="History.TFrame")
        actions.pack(side="bottom", fill="x", padx=18, pady=(6, 14), before=wrapper)
        storage = ttk.Frame(window, style="History.TFrame")
        storage.pack(side="bottom", fill="x", padx=18, pady=(4, 0), before=wrapper)
        self._history_space_button = ttk.Button(
            storage, text="Free up space…", command=self._free_history_space,
            style="History.Secondary.TButton",
        )
        self._history_space_button.pack(side="right")
        self._history_space_stop = ttk.Button(
            storage, text="Stop", command=self._stop_history_space,
            style="History.Secondary.TButton",
        )
        self._history_space_label = ttk.Label(
            storage, style="History.TLabel", wraplength=560, justify="left",
        )
        self._history_space_label.pack(side="left", fill="x", expand=True)
        self._history_undo_button = ttk.Button(
            actions, text="Undo selected…", command=self._undo_selected_history,
            style="History.Primary.TButton",
        )
        self._history_undo_button.pack(side="left")
        ttk.Button(
            actions, text="Retry recovery",
            command=self.organize_panel.scan_transfer_recovery,
            style="History.Secondary.TButton",
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            actions, text="Delete history…",
            command=self._delete_history,
            style="History.Danger.TButton",
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            actions, text="Close", command=window.destroy,
            style="History.Secondary.TButton",
        ).pack(side="right")
        self._history_tree.bind("<<TreeviewSelect>>", self._history_selection_changed)
        self._refresh_history_list()
        self._set_history_recovery_progress(getattr(self.organize_panel, "_recovery_phase", None))

    def _set_history_recovery_progress(self, phase):
        frame = getattr(self, "_history_recovery_progress_frame", None)
        if frame is None or not frame.winfo_exists():
            return
        indicator = self._history_recovery_indicator
        if phase is None:
            indicator.stop()
            frame.pack_forget()
            return
        stopping = (
            phase == "recovery_scan"
            and getattr(self.organize_panel, "_recovery_scan_stop", None) is not None
            and self.organize_panel._recovery_scan_stop.is_set()
        )
        self._history_recovery_status.configure(
            text="Stopping the recovery check…" if stopping else
            "Checking for unfinished changes…" if phase == "recovery_scan" else
            "Recovering changes. This cannot be stopped safely."
        )
        if phase == "recovery_scan":
            self._history_recovery_stop.configure(state="disabled" if stopping else "normal")
            self._history_recovery_stop.pack(side="right", padx=(8, 0))
        else:
            self._history_recovery_stop.pack_forget()
        frame.pack(fill="x", padx=18, pady=(0, 4), before=self._history_wrapper)
        indicator.start(40)

    def _refresh_history_list(self):
        tree = getattr(self, "_history_tree", None)
        if tree is None or not tree.winfo_exists():
            return
        selected_paths = {self._history_paths.get(item) for item in tree.selection()}
        focused_path = self._history_paths.get(tree.focus())
        date_errors = []
        with sorter_engine._MOVE_LOG_LOCK:
            try:
                directory = sorter_engine._move_log_dir()
                paths = [
                    os.path.join(directory, name)
                    for name in os.listdir(directory)
                    if name.lower().endswith((".jsonl", ".jsonl.undone"))
                ]
            except FileNotFoundError:
                paths = []
            except OSError as error:
                messagebox.showerror(
                    "Could not refresh history",
                    "Previous entries and your selection were kept. "
                    "Reopen History / Recovery to try again.\n\n" + str(error),
                    parent=self._history_window,
                )
                return
            dated_paths, undated_paths = [], []
            for path in paths:
                try:
                    dated_paths.append((os.path.getmtime(path), path))
                except FileNotFoundError:
                    continue
                except OSError as error:
                    undated_paths.append(path)
                    date_errors.append(f"{os.path.basename(path)}: {error}")
            paths = [path for _, path in sorted(dated_paths, reverse=True)] + undated_paths
        for item in tree.get_children():
            tree.delete(item)
        self._history_paths.clear()
        self._history_remaining.clear()
        for path in paths:
            try:
                with sorter_engine._MOVE_LOG_LOCK:
                    remaining, created = sorter_engine.describe_move_log(path)
                    with open(path, "r", encoding="utf-8") as handle:
                        first_record = next((json.loads(line) for line in handle if line.strip()), {})
                if not isinstance(first_record, dict):
                    raise ValueError("History entry has no operation details")
                kind = first_record.get("job_kind", "move")
                operation = {
                    "organize": "Organize", "import": "Import (Move)",
                    "bloat_cleanup": "Quarantine",
                }.get(kind, "File move")
                item = tree.insert(
                    "", "end", values=(operation, created, f"{remaining:,}"),
                )
                self._history_paths[item] = path
                self._history_remaining[item] = remaining
            except FileNotFoundError:
                continue
            except (OSError, ValueError, TypeError):
                item = tree.insert("", "end", values=("Needs review", "—", "—"))
                self._history_paths[item] = path
                self._history_remaining[item] = None
        self._sort_history()
        tree.selection_set([
            item for item, path in self._history_paths.items() if path in selected_paths
        ])
        for item, path in self._history_paths.items():
            if path == focused_path:
                tree.focus(item)
                break
        self._history_selection_changed()
        self._show_history_space()
        self.event_generate("<<RecoveryStorageChanged>>", when="tail")
        if date_errors:
            messagebox.showwarning(
                "Some history dates could not be checked",
                "These entries were kept for review:\n\n" + "\n".join(date_errors[:8]),
                parent=self._history_window,
            )

    def _show_history_space(self):
        label = getattr(self, "_history_space_label", None)
        if label is None or not label.winfo_exists() or getattr(self, "_history_space_job", None):
            return
        try:
            usage = sorter_engine.duplicate_copy_usage()
        except OSError:
            usage = None
        if usage is None:
            text, state = "Saved duplicate copies could not be measured.", "disabled"
        elif usage["copies"]:
            text = (
                f"{usage['copies']:,} saved duplicate copies use "
                f"{usage['bytes'] / 1024 ** 3:,.1f} GB so removed duplicates can be put back."
            )
            state = "normal"
        else:
            text, state = "No saved duplicate copies are using space.", "disabled"
        label.configure(text=text)
        self._history_space_button.configure(state=state)

    def _free_history_space(self):
        usage = sorter_engine.duplicate_copy_usage()
        if not usage["copies"]:
            self._show_history_space()
            return
        if not messagebox.askyesno(
            "Free up space?",
            f"Remove {usage['copies']:,} saved duplicate copies "
            f"({usage['bytes'] / 1024 ** 3:,.1f} GB)?\n\n"
            "The duplicates already removed from your library can no longer be put back. "
            "The sounds that were kept and all other history stay as they are. "
            "Copies tied to unfinished recovery are kept.",
            parent=self._history_window,
        ):
            return
        lease = gui_theme.claim_library_job(self, "Free up space")
        if lease is None:
            return
        stop = threading.Event()
        updates = queue.Queue()
        self._history_space_job = stop

        def work():
            try:
                result = sorter_engine.release_duplicate_copies(
                    progress=lambda done, total: updates.put(("progress", done, total)),
                    stop=stop,
                )
            except (OSError, ValueError, TypeError) as error:
                result = {"copies": 0, "bytes": 0, "kept_for_recovery": 0,
                          "errors": [str(error)], "stopped": False}
            updates.put(("done", result))

        try:
            gui_theme.start_background_job(self, work, cancel=stop.set, lease=lease)
        except RuntimeError as error:
            self._history_space_job = None
            messagebox.showerror("Could not free up space", str(error), parent=self._history_window)
            return
        self._history_space_button.configure(state="disabled")
        self._history_space_stop.configure(state="normal")
        self._history_space_stop.pack(side="right", padx=(0, 8))
        self._history_space_label.configure(text="Freeing up space…")
        self.after(50, lambda: self._poll_history_space(updates))

    def _stop_history_space(self):
        stop = getattr(self, "_history_space_job", None)
        if stop is not None:
            stop.set()
            self._history_space_stop.configure(state="disabled")
            self._history_space_label.configure(
                text="Stopping after the current history item…"
            )

    def _poll_history_space(self, updates):
        result = None
        try:
            while True:
                message = updates.get_nowait()
                if message[0] == "progress":
                    stop = getattr(self, "_history_space_job", None)
                    label = getattr(self, "_history_space_label", None)
                    if (stop is not None and not stop.is_set() and label is not None
                            and label.winfo_exists()):
                        label.configure(
                            text=f"Freeing up space… {message[1]:,} of {message[2]:,} history items checked"
                        )
                else:
                    result = message[1]
        except queue.Empty:
            pass
        if result is None:
            if not self._closing:
                self.after(100, lambda: self._poll_history_space(updates))
            return
        self._history_space_job = None
        window = getattr(self, "_history_window", None)
        if window is None or not window.winfo_exists():
            return
        self._history_space_stop.pack_forget()
        self._refresh_history_list()
        freed = f"Removed {result['copies']:,} saved copies ({result['bytes'] / 1024 ** 3:,.1f} GB). "
        kept = (
            f"{result['kept_for_recovery']:,} history item(s) tied to unfinished recovery were kept. "
            if result["kept_for_recovery"] else ""
        )
        if result["errors"]:
            messagebox.showwarning(
                "Some space could not be freed",
                freed + kept + "These items were left as they were:\n\n"
                + "\n".join(result["errors"][:8]),
                parent=window,
            )
        elif result["stopped"]:
            messagebox.showinfo(
                "Stopped",
                freed + kept + "The remaining copies were kept and can still be removed later.",
                parent=window,
            )
        else:
            messagebox.showinfo("Space freed", freed + kept, parent=window)

    def _history_selection_changed(self, _event=None):
        selected = self._history_tree.selection()
        remaining = self._history_remaining.get(selected[0]) if selected else None
        self._history_undo_button.configure(
            state="normal" if remaining else "disabled"
        )

    def _undo_selected_history(self):
        selected = self._history_tree.selection()
        if not selected:
            messagebox.showinfo("Select a history item", "Choose a history item to undo.", parent=self._history_window)
            return
        if not self._history_remaining.get(selected[0]):
            messagebox.showinfo(
                "Nothing to restore", "This change has already been completed.",
                parent=self._history_window,
            )
            return
        path = self._history_paths.get(selected[0])
        if path:
            self.import_dashboard.undo_move_import(path)

    def _delete_history(self):
        history_count = len(self._history_paths)
        if not history_count:
            messagebox.showinfo(
                "No history to delete",
                "There are no history entries to delete.",
                parent=self._history_window,
            )
            return
        if not messagebox.askyesno(
            "Delete history?",
            f"Delete up to {history_count:,} history item(s), including items that can still be undone? "
            "Undo will no longer be available for deleted entries. Sounds in your library are not changed; "
            "saved copies of removed duplicates are deleted with their history. "
            "Entries tied to unfinished recovery will be kept.",
            parent=self._history_window,
        ):
            return
        lease = gui_theme.claim_library_job(self, "Delete history")
        if lease is None:
            return
        with lease:
            try:
                result = sorter_engine.delete_move_history()
            except OSError as error:
                messagebox.showerror(
                    "Could not delete history", str(error),
                    parent=self._history_window,
                )
                return
        self._refresh_history_list()
        if result["errors"]:
            retained = result["kept_for_recovery"]
            messagebox.showwarning(
                "Some history could not be deleted",
                f"Deleted {result['deleted']:,} history item(s). "
                f"{retained:,} item(s) linked to unfinished recovery were kept. "
                "Some entries could not be checked and were kept:\n\n"
                + "\n".join(result["errors"][:8]),
                parent=self._history_window,
            )
        else:
            retained = result["kept_for_recovery"]
            retained_summary = (
                f"{retained:,} item(s) linked to unfinished recovery were kept. "
                if retained else ""
            )
            messagebox.showinfo(
                "History deleted",
                f"Deleted {result['deleted']:,} history item(s). "
                + retained_summary
                + "Sounds in your library were not changed.",
                parent=self._history_window,
            )

    def _start_startup_recovery(self, lease=None):
        if self._closing:
            self._startup_recovery_pending = False
            if lease is not None:
                lease.release()
            return
        if lease is None:
            lease = gui_theme.claim_library_job(
                self, "Startup transfer recovery", notify=False,
            )
            if lease is None:
                self.after(100, self._start_startup_recovery)
                return

        self.status_lbl.config(text="Checking for unfinished file changes…")

        def recover():
            try:
                pending_tags = ableton_tags.find_tag_edit_recovery(
                    sorter_engine.tag_edit_recovery_directory()
                )
                if pending_tags:
                    result = {"journals_found": 0, "recovered": 0, "errors": [],
                              "tag_journals": pending_tags}
                else:
                    result = sorter_engine.recover_startup_transfers(gui_theme.USER_LIBRARY_PATH)
                    if not result["errors"]:
                        try:
                            tidied = sorter_engine.tidy_move_history()
                        except (OSError, ValueError, TypeError) as error:
                            tidied = {"errors": [str(error)]}
                        for problem in tidied["errors"][:5]:
                            logging.getLogger(__name__).warning("History cleanup skipped: %s", problem)
            except (OSError, ValueError, TypeError) as error:
                result = {"journals_found": 0, "recovered": 0, "errors": [str(error)]}
            self._startup_recovery_results.put(result)

        try:
            self._startup_recovery_thread = gui_theme.start_background_job(
                self, recover, library_job="Startup transfer recovery",
                lease=lease, notify_busy=False,
            )
        except RuntimeError as error:
            self._startup_recovery_pending = False
            self.status_lbl.config(text="Startup recovery could not be started.")
            messagebox.showwarning(
                "Startup recovery could not start",
                f"Unfinished file changes were not changed. Open History / Recovery and choose Retry recovery to try again.\n\n{error}",
                parent=self,
            )
            return
        self.after(30, self._poll_startup_recovery)

    def _poll_startup_recovery(self):
        try:
            result = self._startup_recovery_results.get_nowait()
        except queue.Empty:
            if not self._closing:
                self.after(30, self._poll_startup_recovery)
            return
        self._startup_recovery_pending = False
        if self._closing:
            return
        errors = result["errors"]
        recovered = result["recovered"]
        change_word = "change" if recovered == 1 else "changes"
        recovery_verb = "was" if recovered == 1 else "were"
        if result.get("tag_journals"):
            self.status_lbl.config(text="An interrupted tag save needs recovery.")
            messagebox.showwarning(
                "Interrupted tag save",
                "Close Live and other manager windows, then open History / Recovery and choose "
                "Retry recovery. Until then, avoid changing the affected sounds or their tags. "
                "File-transfer recovery was also postponed; restart the manager after resolving "
                "the tag save to check all transfer locations.\n\n"
                + "\n".join(result["tag_journals"][:12]),
                parent=self,
            )
        elif errors:
            self.status_lbl.config(
                text=f"Recovery: {recovered:,} unfinished file {change_word} restored; "
                     f"{len(errors):,} need review."
            )
            details = "\n".join(errors[:12])
            if len(errors) > 12:
                details += f"\n…and {len(errors) - 12:,} more."
            messagebox.showwarning(
                "Some file changes need review",
                f"{recovered:,} unfinished file {change_word} restored. {len(errors):,} need review. "
                "Open History / Recovery and choose Retry recovery after reviewing the details.\n\n"
                + details,
                parent=self,
            )
        elif recovered:
            self.status_lbl.config(
                text=f"Recovery complete: {recovered:,} unfinished file {change_word} restored."
            )
            messagebox.showinfo(
                "File changes recovered",
                f"{recovered:,} unfinished file {change_word} {recovery_verb} restored. "
                "Unfinished transfers were put back as they were; completed transfers were kept. "
                "Library search will now refresh.",
                parent=self,
            )
        else:
            self.status_lbl.config(text="Ready. Preview is optional; completed moves can be undone.")

    def _rescan_after_startup_recovery(self):
        if self._closing:
            return
        if self._startup_recovery_pending:
            self._startup_rescan_after_id = self.after(100, self._rescan_after_startup_recovery)
            return
        self.tags_panel.rescan_library(notify_busy=False)

    def install_shutdown_handlers(self):
        self.protocol("WM_DELETE_WINDOW", self.request_graceful_shutdown)
        if platform.system() == "Darwin":
            self.tk.createcommand("tk::mac::Quit", self.request_graceful_shutdown)

    def set_application_styling_theme(self):
        """Builds custom application styles mapped to our decoupled central theme file."""
        style = ttk.Style()
        t = gui_theme.THEME
        
        # 🌟 FIXED CROSS-PLATFORM GRAPHICS THEME: Use 'aqua' on macOS, 'clam' on Windows/Linux
        current_sys = platform.system()
        if current_sys == "Darwin":
            style.theme_use("aqua")
        else:
            style.theme_use("clam")

        # 🌟 FIXED CROSS-PLATFORM TYPOGRAPHY STACK: Ensures text metrics scale perfectly on Mac Retina panels
        font_family = "Helvetica" if current_sys == "Darwin" else "Segoe UI"
        self.configure(bg=t["bg_dark"])
        for pattern, value in (
            ("*Font", (font_family, 9)),
            ("*Button.Font", (font_family, 9)),
            ("*Button.padX", 10), ("*Button.padY", 4),
            ("*Button.relief", "flat"), ("*Button.overRelief", "flat"),
            ("*Button.disabledForeground", t["fg_muted"]),
            ("*Button.highlightBackground", t["bg_dark"]),
            ("*Button.highlightColor", t["tag_enabled"]),
            ("*Button.highlightThickness", 1),
            ("*Entry.highlightBackground", t["border"]),
            ("*Entry.background", t["bg_field"]),
            ("*Entry.foreground", t["fg_light"]),
            ("*Entry.insertBackground", t["fg_light"]),
            ("*Entry.highlightColor", t["tag_enabled"]),
            ("*Entry.disabledBackground", t["bg_field"]),
            ("*Entry.disabledForeground", t["fg_muted"]),
            ("*Entry.readonlyBackground", t["bg_field"]),
            ("*Entry.selectBackground", t["tag_enabled"]),
            ("*Entry.selectForeground", "#ffffff"),
            ("*Listbox.selectBackground", t["tag_enabled"]),
            ("*Listbox.selectForeground", "#ffffff"),
            ("*Listbox.background", t["bg_field"]),
            ("*Listbox.foreground", t["fg_light"]),
            ("*Listbox.highlightBackground", t["border"]),
            ("*Listbox.highlightColor", t["tag_enabled"]),
            ("*Text.background", t["bg_field"]),
            ("*Text.foreground", t["fg_light"]),
            ("*Text.insertBackground", t["fg_light"]),
            ("*Text.selectBackground", t["tag_enabled"]),
            ("*Text.selectForeground", t["fg_light"]),
            ("*Text.highlightBackground", t["border"]),
            ("*Text.highlightColor", t["tag_enabled"]),
            ("*Scrollbar.background", t["bg_panel"]),
            ("*Scrollbar.activeBackground", t["hover_dark"]),
            ("*Scrollbar.troughColor", t["bg_dark"]),
            ("*Scrollbar.borderWidth", 0),
            ("*Scrollbar.width", 12),
        ):
            self.option_add(pattern, value)
        gui_theme.install_button_focus_style(self)

        # Window Frame Backgrounds and Layout Typographies
        style.configure(".", background=t["bg_dark"], foreground=t["fg_light"], font=(font_family, 9))
        style.configure("TLabel", background=t["bg_dark"], foreground=t["fg_light"])
        style.configure("TFrame", background=t["bg_dark"])
        style.configure("TLabelframe", background=t["bg_dark"], foreground=t["accent_neon"],
                        bordercolor=t["border"], lightcolor=t["border"], darkcolor=t["border"])
        style.configure("TLabelframe.Label", background=t["bg_dark"], foreground=t["accent_neon"], font=(font_family, 10, "bold"))

        # Entry Boxes and Input Fields Properties
        style.configure("TEntry", fieldbackground=t["bg_field"], foreground=t["fg_light"], bordercolor=t["border"], insertcolor=t["fg_light"], padding=5)
        style.map("TEntry", fieldbackground=[("disabled", t["bg_panel"]), ("focus", t["bg_field"])],
                  foreground=[("disabled", t["fg_muted"])], bordercolor=[("focus", t["tag_enabled"])])

        # Dropdown Combobox Layout Arrays
        style.configure("TCombobox", fieldbackground=t["bg_field"], background=t["bg_panel"], foreground=t["fg_light"],
                        bordercolor=t["border"], lightcolor=t["bg_field"], darkcolor=t["bg_field"], arrowcolor=t["fg_muted"])
        style.map("TCombobox", fieldbackground=[("disabled", t["bg_field"]), ("readonly", t["bg_field"])],
                  foreground=[("disabled", t["fg_muted"]), ("readonly", t["fg_light"])],
                  background=[("pressed", t["hover_dark"]), ("active", t["hover_dark"])],
                  arrowcolor=[("disabled", t["border"]), ("active", t["fg_light"])])
        style.configure("TScrollbar", background=t["bg_panel"], troughcolor=t["bg_dark"],
                        bordercolor=t["bg_dark"], lightcolor=t["bg_panel"], darkcolor=t["bg_panel"],
                        arrowcolor=t["fg_muted"], gripcount=0)
        style.map("TScrollbar", background=[("active", t["hover_dark"])],
                  lightcolor=[("active", t["hover_dark"])], darkcolor=[("active", t["hover_dark"])],
                  arrowcolor=[("active", t["fg_light"]), ("disabled", t["border"])])
        
        self.option_add("*TCombobox*Listbox.background", t["bg_field"])
        self.option_add("*TCombobox*Listbox.foreground", t["fg_light"])
        self.option_add("*TCombobox*Listbox.selectBackground", t["tag_enabled"])
        self.option_add("*TCombobox*Listbox.selectForeground", "#101014")

        # Control Buttons Highlight Mapping
        style.configure("TButton", background=t["btn_secondary"], foreground=t["fg_light"],
                        bordercolor=t["btn_secondary"], lightcolor=t["btn_secondary"],
                        darkcolor=t["btn_secondary"], focuscolor=t["tag_enabled"],
                        padding=(10, 5), font=(font_family, 9, "bold"))
        style.map("TButton",
            background=[("disabled", t["bg_field"]), ("active", t["btn_secondary_hover"])],
            lightcolor=[("disabled", t["bg_field"]), ("active", t["btn_secondary_hover"])],
            darkcolor=[("disabled", t["bg_field"]), ("active", t["btn_secondary_hover"])],
            bordercolor=[("focus", t["tag_enabled"]), ("disabled", t["bg_field"])],
            foreground=[("disabled", t["fg_muted"]), ("active", t["fg_light"])]
        )

        # Tabbed Notebook Structure Settings
        style.configure(
            "TNotebook", background=t["bg_dark"], borderwidth=0,
            bordercolor=t["bg_dark"], lightcolor=t["bg_dark"], darkcolor=t["bg_dark"],
        )
        style.configure(
            "TNotebook.Tab", background=t["bg_panel"], foreground=t["fg_muted"],
            bordercolor=t["border"], lightcolor=t["border"], darkcolor=t["border"],
            padding=(12, 6), font=(font_family, 9, "bold"),
        )
        style.map("TNotebook.Tab", 
            background=[("selected", t["bg_dark"]), ("active", t["hover_dark"])], 
            foreground=[("selected", t["tag_enabled"]), ("active", t["fg_light"])]
        )
        style.configure(
            "Treeview",
            background=t["bg_field"],
            fieldbackground=t["bg_field"],
            foreground=t["fg_light"],
            bordercolor=t["border"],
            lightcolor=t["border"],
            darkcolor=t["border"],
            rowheight=27
        )
        style.map(
            "Treeview",
            background=[("selected", t["tag_enabled"])],
            foreground=[("selected", "white")]
        )
        style.configure(
            "Treeview.Heading",
            background=t["bg_panel"],
            foreground=t["fg_light"],
            bordercolor=t["border"],
            lightcolor=t["border"],
            darkcolor=t["border"],
            font=(font_family, 9, "bold")
        )

        style.configure("TRadiobutton", background=t["bg_dark"], foreground=t["fg_light"])
        style.map("TRadiobutton", foreground=[("active", t["fg_light"])])
        style.configure("TCheckbutton", background=t["bg_dark"], foreground=t["fg_light"])
        style.map("TCheckbutton", foreground=[("active", t["fg_light"])])

    def build_notebook_tabs(self):
        """Injects modular workspace panel segments into the core window display layer."""
        library_bar = ttk.Frame(self)
        library_bar.pack(fill="x", padx=10, pady=(7, 0))
        ttk.Label(library_bar, text="Active User Library:").pack(side="left")
        self.active_library_var = tk.StringVar(value=gui_theme.USER_LIBRARY_PATH)
        ttk.Entry(
            library_bar, textvariable=self.active_library_var, state="readonly",
        ).pack(side="left", fill="x", expand=True, padx=8)
        history_button = ttk.Button(
            library_bar, text="History / Recovery", command=self.open_history_recovery,
        )
        choose_button = ttk.Button(library_bar, text="Choose…", command=self.choose_active_library)
        choose_button.pack(side="right")
        history_button.pack(side="right", padx=(0, 6))

        # Master Notebook Controller Definition
        self.tab_notebook = ttk.Notebook(self)
        self.tab_notebook.enable_traversal()

        # System Status Footnote Strip Bar
        status_bar = ttk.Frame(self, height=26)
        status_bar.pack(fill="x", side="bottom", padx=5, pady=(2, 5))
        
        # 🌟 FIXED TYPOGRAPHY CALL: Refactored system footnote text style properties safely
        current_sys = platform.system()
        font_family = "Helvetica" if current_sys == "Darwin" else "Segoe UI"
        
        self.status_lbl = tk.Label(
            status_bar, 
            text="Ready | Preview changes before importing or organizing.",
            font=(font_family, 9),
            bg=gui_theme.THEME["bg_dark"],
            fg=gui_theme.THEME["fg_muted"],
            anchor="w"
        )
        self.status_lbl.pack(side="left", fill="x", expand=True, padx=8, pady=2)
        self.tab_notebook.pack(fill="both", expand=True, padx=5, pady=5)

        # WORKSPACE TAB MOUNT SEQUENCING:
        # 1. Home Welcome View Panel
        tab1_frame = ttk.Frame(self.tab_notebook)
        self.tab_notebook.add(tab1_frame, text=" Home ")
        tab_cover.build(tab1_frame)

        # 2. Searchable sound index
        self.tags_panel = TagsTab(self.tab_notebook, self.status_lbl)
        self.tab_notebook.add(self.tags_panel, text=" Library ")
        self.bind("<<LibraryChanged>>", self.tags_panel.invalidate_library, add="+")

        # 3. Sorting rules and folder exclusions
        self.rules_panel = ttk.Frame(self.tab_notebook)
        self.exclusion_panel = tab_matrix.build(
            self.rules_panel, self.status_lbl, exclusions_factory=ExclusionsTab,
        )

        # 4. Import Dashboard
        self.library_workflow = AddOrganizeTab(self.tab_notebook, self.status_lbl)
        self.import_dashboard = self.library_workflow.import_dashboard
        self.organize_panel = self.library_workflow.organize_panel
        self.tab_notebook.add(self.library_workflow, text=" Add & Organize ")
        self.tab_notebook.add(self.rules_panel, text=" Rules ")

        # 6. Integrations
        self.integrations_panel = IntegrationsTab(self.tab_notebook)
        self.tab_notebook.add(self.integrations_panel, text=" Integrations ")

        # 7. Experimental Options Engine Panel
        self.experimental_panel = ExperimentalTab(self.tab_notebook, self.status_lbl)
        self.tab_notebook.add(self.experimental_panel, text=" Advanced ")

        # 🌟 THE BULLETPROOF TAB WATCHDOG TRACKER:
        # Monitors master notebook tab focus changes directly on the main UI execution loop thread
        self.tab_notebook.bind("<<NotebookTabChanged>>", self.intercept_tab_focus_swap_events)
        self.tab_notebook.focus_set()

    def choose_active_library(self):
        selected = filedialog.askdirectory(
            parent=self,
            title="Choose the shared Ableton User Library",
            initialdir=gui_theme.USER_LIBRARY_PATH or None,
        )
        if selected:
            self.set_active_library(selected)

    def set_active_library(self, path):
        lease = gui_theme.claim_library_job(self, "Change active User Library")
        if lease is None:
            return False
        try:
            selected = sorter_engine.set_active_library_path(path)
        except (OSError, ValueError) as error:
            messagebox.showerror("Could not change User Library", str(error), parent=self)
            return False
        finally:
            lease.release()
        gui_theme.set_active_library_path(selected)
        self.active_library_var.set(selected)
        self.import_dashboard.set_active_library_path(selected)
        self.organize_panel.set_active_library_path(selected)
        tab_matrix.refresh_matrix_data()
        self.event_generate("<<LibraryChanged>>", when="tail")
        self.tags_panel.rescan_library(notify_busy=False)
        return True

    def open_library_workflow(self, mode):
        self.library_workflow.show_mode(mode)
        self.tab_notebook.select(self.library_workflow)

    def intercept_tab_focus_swap_events(self, event):
        """Intercepts layout tab navigation actions instantly and safely triggers targeted script safeguards."""
        focused = self.focus_get()
        if (
            focused is not None
            and str(focused).startswith(str(self.tab_notebook) + ".")
            and not focused.winfo_viewable()
        ):
            self.tab_notebook.focus_set()
        try:
            active_tab_widget = self.nametowidget(self.tab_notebook.select())
        except Exception:
            return

        if active_tab_widget == self.tags_panel:
            self.tags_panel.ensure_loaded()
        elif (
            active_tab_widget == self.library_workflow
            and self.library_workflow.mode_var.get() == "organize"
        ):
            self.organize_panel.trigger_instant_volume_safeguard_check()

    def request_graceful_shutdown(self):
        """Request worker cancellation, then close normally after workers finish."""
        if self._closing:
            return
        batch = self.tags_panel._live_batch_dialog
        if batch is not None:
            batch.close()
            if self.tags_panel._live_batch_dialog is not None:
                return
        self._closing = True
        self.tags_panel.stop_sound()
        self.status_lbl.config(
            text=" Application Status: Finishing current file safely before closing…",
            fg=gui_theme.THEME["accent_gold"]
        )
        for panel in (self.import_dashboard, self.organize_panel):
            sorter = getattr(panel, "active_sorter", None)
            if sorter:
                sorter.cancel()
        preview = getattr(self.organize_panel, "preview_sorter", None)
        if preview is not None:
            preview.cancel()
        for thread, cancel in getattr(self, "_background_jobs", []):
            if thread.is_alive() and cancel is not None:
                cancel()
        self._wait_for_workers_before_close(time.monotonic() + 5.0)

    def _wait_for_workers_before_close(self, deadline):
        active = [
            getattr(panel, "active_sorter", None)
            for panel in (self.import_dashboard, self.organize_panel)
        ]
        active.append(getattr(self.organize_panel, "preview_sorter", None))
        if (any(sorter and sorter.is_running() for sorter in active)
                or any(thread.is_alive() for thread, _cancel in getattr(self, "_background_jobs", []))
                or self.organize_panel.has_pending_job()
                # Cold-storage moves must finish so no file is left half-transferred.
                or getattr(self.organize_panel, "_bloat_cleanup_queue", None) is not None
                or self.tags_panel.has_pending_library_work()):
            self.after(100, self._wait_for_workers_before_close, deadline)
            return
        self.destroy()

if __name__ == "__main__":
    import sound_match_dialog
    sound_match_dialog.AUTOMATIC["enabled"] = True
    app = ProductionStudioManagerApp()
    app.mainloop()
