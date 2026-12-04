import importlib.machinery
import importlib.util
import ast
import datetime
import gc
import json
import os
import queue
import shutil
import tempfile
import threading
import time
import tkinter as tk
import unittest
import wave
from tkinter import font as tkfont, ttk
from unittest import mock

import ableton_tags
import gui_theme
import sorter_engine
import tab_cover
import tab_matrix
import xo_dialog
import performance_log
import clutter_priorities
from job_progress import JobOutcome, JobProgress, JobResult, format_job_summary
from tab_import import ImportTab
from tab_manage import AddOrganizeTab
from tab_organize import OrganizeTab, _configure_bloat_dialog_styles
from tab_integrations import IntegrationsTab
from tab_tags import TagsTab
from tab_experimental import ExperimentalTab


class CompletionNotificationTests(unittest.TestCase):
    def test_home_opens_searchable_getting_started_guide(self):
        parent = mock.MagicMock()
        root = parent.winfo_toplevel.return_value
        root._guide_window = None
        root.winfo_width.return_value = 1100
        root.winfo_height.return_value = 800
        document = mock.MagicMock()
        document.index.return_value = "1.0"
        document.search.return_value = "3.0"
        value = mock.MagicMock()
        value.get.return_value = "favorite"
        summary = {
            "sounds": None, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }
        with (
            mock.patch("tab_cover.tk.Canvas"),
            mock.patch("tab_cover.tk.Frame"),
            mock.patch("tab_cover.tk.Label"),
            mock.patch("tab_cover.tk.Checkbutton"),
            mock.patch("tab_cover.tk.Button") as button,
            mock.patch("tab_cover.tk.Text", return_value=document),
            mock.patch("tab_cover.tk.Toplevel"),
            mock.patch("tab_cover.tk.StringVar", return_value=value),
            mock.patch("tab_cover.tk.BooleanVar"),
            mock.patch("tab_cover.ttk.Scrollbar"),
            mock.patch("tab_cover.ttk.Entry"),
            mock.patch("tab_cover.ttk.Progressbar"),
            mock.patch("tab_cover.gui_theme.green_progress_style"),
            mock.patch("tab_cover.gui_theme.center_window"),
            mock.patch("tab_cover.sorter_engine.library_status_summary", return_value=summary),
        ):
            tab_cover.build(parent)
            guide = next(call.kwargs["command"] for call in button.call_args_list
                         if call.kwargs.get("text") == "Getting started guide…")
            with mock.patch("builtins.open", side_effect=PermissionError("denied")), \
                    mock.patch("tab_cover.messagebox.showerror") as error:
                guide()
            error.assert_called_once()
            guide()
            self.assertTrue(any("Your first import" in str(call) for call in document.insert.call_args_list))
            document.image_create.assert_not_called()
            find = next(call.kwargs["command"] for call in button.call_args_list
                        if call.kwargs.get("text") == "Find next")
            find()
            document.search.assert_called()
            document.see.assert_called_with("3.0")

    def test_clutter_report_starts_directly_without_a_mode_choice(self):
        panel = mock.MagicMock()
        panel._bloat_report_queue = None
        panel._folder_review_queue = None
        with mock.patch("tab_organize.themed_dialog") as show_dialog, \
                mock.patch.object(gui_theme, "claim_library_job", return_value=mock.Mock()), \
                mock.patch("tab_organize.threading.Thread") as thread:
            OrganizeTab.open_bloat_report(panel)
        show_dialog.assert_not_called()
        thread.return_value.start.assert_called_once()
        panel.bloat_review_enabled.set.assert_called_once_with(False)

    def test_bloat_report_stop_handler_requests_cooperative_cancellation(self):
        organize_event = threading.Event()
        organize_panel = mock.MagicMock()
        organize_panel._folder_review_queue = None
        organize_panel._bloat_report_cancel_event = organize_event
        OrganizeTab.cancel_bloat_report(organize_panel)
        self.assertTrue(organize_event.is_set())
        organize_panel.bloat_status_var.set.assert_called_once_with(
            "Stopping file check after the current check…"
        )

    def test_long_themed_dialog_scrolls_content_and_keeps_actions_in_footer(self):
        dialog = mock.MagicMock()
        dialog.winfo_screenwidth.return_value = 1024
        dialog.winfo_screenheight.return_value = 768
        content_frame = mock.MagicMock()
        action_frame = mock.MagicMock()
        text = mock.MagicMock()
        scrollbar = mock.MagicMock()
        buttons = [mock.MagicMock() for _ in range(4)]
        font = mock.MagicMock()
        font.measure.side_effect = lambda value: len(value) * 7
        text.winfo_reqheight.return_value = 480
        scrollbar.winfo_reqwidth.return_value = 16
        action_frame.winfo_reqheight.return_value = 136
        for button in buttons:
            button.winfo_reqwidth.return_value = 100
        anchor = mock.MagicMock()
        message = "\n".join(f"Report line {index}" for index in range(100))
        with (
            mock.patch("tab_matrix.tk.Toplevel", return_value=dialog),
            mock.patch("tab_matrix.tk.Label") as label_factory,
            mock.patch("tab_matrix.tkfont.Font", return_value=font),
            mock.patch(
                "tab_matrix.tk.Frame",
                side_effect=[content_frame, action_frame],
            ),
            mock.patch("tab_matrix.tk.Text", return_value=text) as text_factory,
            mock.patch("tab_matrix.tk.Scrollbar", return_value=scrollbar),
            mock.patch("tab_matrix.tk.Button", side_effect=buttons) as button_factory,
            mock.patch("tab_matrix._center_over"),
        ):
            label_factory.return_value.winfo_reqheight.return_value = 22
            result = tab_matrix.themed_dialog(
                anchor, "Long report", message,
                [("Close", None), ("Open issue", "issue"),
                 ("Review items", "review"), ("Cold storage", "archive")],
                default=None, heading="Read-only review",
            )

        self.assertIsNone(result)
        geometry = dialog.geometry.call_args.args[0]
        self.assertLess(int(geometry.rsplit("x", 1)[1]), dialog.winfo_screenheight())
        self.assertIs(text_factory.call_args.args[0], content_frame)
        text.pack.assert_called_once_with(side="left", fill="both", expand=True)
        scrollbar.pack.assert_called_once_with(side="right", fill="y")
        text.configure.assert_any_call(state="disabled")
        self.assertEqual(4, button_factory.call_count)
        for button in buttons:
            button.pack.assert_called_once()
            self.assertEqual("x", button.pack.call_args.kwargs["fill"])
            self.assertIs(button_factory.call_args_list[0].args[0], action_frame)

    def test_sorter_classifies_completed_cancelled_and_failed_results(self):
        cases = (
            (0, 0, False, JobOutcome.COMPLETED),
            (0, 1, True, JobOutcome.CANCELLED),
            (0, 1, False, JobOutcome.FAILED),
        )
        for succeeded, errors, cancelled, expected in cases:
            with self.subTest(expected=expected):
                sorter = sorter_engine.ParallelLibrarySorter(
                    "incoming", "library", mock.Mock(), mock.Mock(),
                )
                sorter.total_files = 1
                sorter.processed_files = 1
                sorter.successful_files = succeeded
                sorter.stats["Errors/Skipped Files"] = errors
                if cancelled:
                    sorter.cancel_event.set()

                self.assertEqual(expected, sorter.create_job_result().outcome)

    def test_sorter_reports_structured_partial_result(self):
        window = mock.Mock()
        window.after.side_effect = lambda _delay, callback: callback()
        received = []
        sorter = sorter_engine.ParallelLibrarySorter(
            "incoming", "library", window, mock.Mock(),
            result_callback=received.append,
        )
        sorter.total_files = 3
        sorter.processed_files = 3
        sorter.successful_files = 2
        sorter.stats["Errors/Skipped Files"] = 1
        sorter.operation_errors.append({"error": "fixture"})

        sorter._notify_completion()

        self.assertEqual(1, len(received))
        self.assertIsInstance(received[0], JobResult)
        self.assertEqual("Import", received[0].operation)
        self.assertEqual(JobOutcome.PARTIAL, received[0].outcome)
        self.assertEqual((2, 3, 1), (
            received[0].succeeded, received[0].processed, received[0].error_count
        ))
        sorter.stats["Errors/Skipped Files"] = 99
        self.assertEqual(1, received[0].counts["Errors/Skipped Files"])

    def test_organize_progress_labels_planning_and_filing_separately(self):
        planning_panel = mock.MagicMock()
        OrganizeTab.update_progress_from_status(
            planning_panel, JobProgress("Organization", "Planning", 25, 100)
        )
        planning_panel.progress_bar.__setitem__.assert_called_once_with("value", 25)
        planning_panel.progress_text_var.set.assert_called_once_with(
            "Planning: 25 of 100 files (25%)"
        )

        filing_panel = mock.MagicMock()
        OrganizeTab.update_progress_from_status(
            filing_panel, JobProgress("Organization", "Organizing", 50, 100, latest="kick.wav")
        )
        filing_panel.progress_bar.__setitem__.assert_called_once_with("value", 50)
        filing_panel.progress_text_var.set.assert_called_once_with(
            "Organizing: 50 of 100 files (50%); latest: kick.wav"
        )

        for update, expected in (
            (JobProgress("Backup", "Backing up", 25, 100), "Backing up: 25 of 100 files (25%)"),
            (JobProgress("Undo", "Moving back", 75, 100), "Moving back: 75 of 100 files (75%)"),
            (JobProgress("Import", "Importing Serum 2 files", 50, 100),
             "Importing Serum 2 files: 50 of 100 files (50%)"),
        ):
            with self.subTest(phase=update.phase):
                panel = mock.MagicMock()
                OrganizeTab.update_progress_from_status(panel, update)
                panel.progress_text_var.set.assert_called_once_with(expected)

    def test_organize_progress_ignores_internal_batch_messages(self):
        panel = mock.MagicMock()

        OrganizeTab.update_progress_from_status(panel, "Batch complete (25/100)")

        panel.progress_bar.__setitem__.assert_not_called()
        panel.progress_text_var.set.assert_not_called()

    def test_import_progress_status_avoids_redundant_operation_prefix(self):
        panel = mock.MagicMock()
        ImportTab.write_console_message(
            panel, JobProgress("Import", "Importing", 2, 5, latest="kick.wav")
        )
        panel.status_lbl.config.assert_called_once()
        self.assertEqual(
            " Importing: 2 of 5 files (40%); latest: kick.wav",
            panel.status_lbl.config.call_args.kwargs["text"],
        )
        panel.import_status_var.set.assert_called_once_with(
            "Importing: 2 of 5 files (40%); latest: kick.wav"
        )

    def test_completion_counts_distinguish_preview_copy_and_partial_move(self):
        preview = format_job_summary(JobResult(
            "Import", JobOutcome.COMPLETED, processed=2, succeeded=2, total=2, preview=True
        ))
        self.assertIn("Checked: 2 of 2 supported files.", preview)
        self.assertIn("No files were changed.", preview)
        copied = format_job_summary(JobResult(
            "Import", JobOutcome.COMPLETED, processed=2, succeeded=2, total=2, copy_mode=True
        ))
        self.assertIn("Original files were kept.", copied)
        partial = format_job_summary(JobResult(
            "Organization", JobOutcome.CANCELLED, processed=2, succeeded=1,
            total=5, error_count=1,
        ))
        self.assertIn("Processed: 2 of 5 supported files.", partial)
        self.assertIn("Not processed in this run: 3.", partial)
        self.assertIn("Issues reported: 1.", partial)
        self.assertIn("History / Recovery", partial)

    def test_import_action_starts_directly_when_no_plan_was_previewed(self):
        panel = mock.Mock(reviewed_plan=None)

        ImportTab.apply_approved_plan(panel)

        panel._start_import.assert_called_once_with(preview=False, approved_plan=None)

    def test_organize_action_starts_directly_when_no_plan_was_previewed(self):
        with tempfile.TemporaryDirectory() as library:
            panel = mock.MagicMock()
            panel.has_pending_job.return_value = False
            panel.winfo_toplevel.return_value._closing = False
            panel.library_dir_var.get.return_value = library
            panel.reviewed_plan = None
            panel.backup_required_var.get.return_value = False
            panel.kickoff_sorting_engine = mock.Mock()
            lease = object()
            with mock.patch("tab_organize.ask_confirm", return_value=True), mock.patch(
                "tab_organize.gui_theme.claim_library_job", return_value=lease
            ):
                OrganizeTab.execute_library_restructure(panel)

        panel.kickoff_sorting_engine.assert_called_once_with(library, None)

    def test_classic_content_widgets_explicitly_set_surface_colors(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        checked = 0
        for path in (*root.glob("*.py"), *root.glob("*.pyw")):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                constructor = node.func
                classic = (
                    isinstance(constructor, ast.Attribute)
                    and isinstance(constructor.value, ast.Name)
                    and constructor.value.id == "tk"
                    and constructor.attr in {"Text", "Listbox", "Entry", "Canvas", "Spinbox"}
                ) or (isinstance(constructor, ast.Name) and constructor.id == "ScrolledText")
                if not classic:
                    continue
                checked += 1
                options = {keyword.arg for keyword in node.keywords}
                with self.subTest(file=path.name, line=node.lineno):
                    self.assertTrue(options & {"bg", "background"}, "Missing explicit dark surface")
                    if not (isinstance(constructor, ast.Attribute) and constructor.attr == "Canvas"):
                        self.assertTrue(options & {"fg", "foreground"}, "Missing explicit text color")
        self.assertGreater(checked, 30)

    def test_in_place_organize_preview_exposes_separate_tag_recommendation(self):
        panel = mock.MagicMock()
        panel.winfo_toplevel.return_value._closing = False
        panel._settings_snapshot.return_value = ("library", False)
        panel._preview_settings = ("library", False)
        panel.preview_sorter.reviewed_plan = {"kind": "ordinary"}
        panel.btn_cancel = mock.Mock()
        panel.btn_preview = mock.Mock()
        panel.btn_undo = mock.Mock()
        panel.btn_execute = mock.Mock()
        panel.btn_export_plan = mock.Mock()
        panel.progress_bar = mock.MagicMock()
        panel.progress_text_var = mock.Mock()
        panel.preview_sorter.operation_errors = []
        panel.preview_sorter.cancel_event.is_set.return_value = False
        panel.preview_sorter.preview_records = [{
            "source": os.path.join("library", "Other One-Shots", "unknown.wav"),
            "filename": "unknown.wav",
            "destination": os.path.join("library", "Other One-Shots"),
            "tag_suggestion": {
                "destination": "Snares", "status": "suggested alternative to catch-all",
                "assignments": ["Sounds|Snare"]
            }
        }]
        with mock.patch("tab_organize.show_notice") as notice:
            OrganizeTab.show_preview_results(
                panel, JobResult("Organization", JobOutcome.COMPLETED, preview=True)
            )
        self.assertIn("Sounds|Snare", panel.write_console_message.call_args.args[0])
        messages = "\n".join(
            call.args[0] for call in panel.write_console_message.call_args_list
        )
        self.assertIn("normal routing plan is unchanged", messages)
        self.assertEqual("No planned moves", notice.call_args.kwargs["heading"])
        self.assertIn("1 manual Live-tag", notice.call_args.kwargs["cards"][0][0])

    def test_completions_notify_even_with_partial_operation_errors(self):
        for panel_class, method_name, arguments in (
            (
                ImportTab, "handle_pipeline_completion",
                (JobResult("Import", JobOutcome.COMPLETED),),
            ),
            (
                OrganizeTab, "handle_execution_complete",
                (JobResult("Organization", JobOutcome.COMPLETED),),
            ),
            (
                OrganizeTab, "show_preview_results",
                (JobResult("Organization", JobOutcome.COMPLETED, preview=True),),
            ),
            (OrganizeTab, "finish_undo", ({"restored": 1, "skipped": 0, "errors": []},)),
        ):
            with self.subTest(method=method_name):
                panel = mock.MagicMock()
                panel.active_sorter = None
                panel.preview_sorter.preview_records = []
                panel.preview_sorter.operation_errors = []
                panel.preview_sorter.cancel_event.is_set.return_value = False
                if method_name == "show_preview_results":
                    panel.winfo_toplevel.return_value._closing = False
                    panel._settings_snapshot.return_value = ("library", False)
                    panel._preview_settings = ("library", False)
                    panel.preview_sorter.reviewed_plan = {"kind": "ordinary"}
                    panel.btn_cancel = mock.Mock()
                    panel.btn_preview = mock.Mock()
                    panel.btn_undo = mock.Mock()
                    panel.btn_execute = mock.Mock()
                    panel.btn_export_plan = mock.Mock()
                    panel.progress_bar = mock.MagicMock()
                    panel.progress_text_var = mock.Mock()
                with mock.patch("sound_match_dialog.fingerprint_automatically") as fingerprint, mock.patch(
                    "tab_matrix.rescan_suggestions"
                ), mock.patch(
                    "tab_matrix.messagebox.showinfo"
                ), mock.patch("tab_organize.show_notice"):
                    getattr(panel_class, method_name)(panel, *arguments)
                if method_name in {"handle_pipeline_completion", "handle_execution_complete"}:
                    fingerprint.assert_called_once_with(panel.winfo_toplevel())
                else:
                    fingerprint.assert_not_called()
                if method_name == "show_preview_results":
                    panel.winfo_toplevel().event_generate.assert_not_called()
                else:
                    panel.winfo_toplevel().event_generate.assert_called_once_with(
                        "<<LibraryChanged>>", when="tail"
                    )

    def test_partial_and_cancelled_import_and_organize_check_fingerprints(self):
        for panel_class, method_name, operation in (
            (ImportTab, "handle_pipeline_completion", "Import"),
            (OrganizeTab, "handle_execution_complete", "Organization"),
        ):
            for outcome in (JobOutcome.PARTIAL, JobOutcome.CANCELLED, JobOutcome.FAILED):
                with self.subTest(operation=operation, outcome=outcome):
                    panel = mock.MagicMock()
                    panel.active_sorter = None
                    panel.winfo_toplevel.return_value._closing = False
                    result = JobResult(operation, outcome, processed=1, succeeded=1, total=2)
                    with mock.patch("sound_match_dialog.fingerprint_automatically") as fingerprint, \
                            mock.patch("tab_matrix.rescan_suggestions"), \
                            mock.patch("tab_import.messagebox.showwarning"), \
                            mock.patch("tab_organize.messagebox.showwarning"):
                        getattr(panel_class, method_name)(panel, result)
                    fingerprint.assert_called_once_with(panel.winfo_toplevel())

    def test_import_preview_does_not_start_fingerprinting(self):
        panel = mock.MagicMock()
        panel.winfo_toplevel.return_value._closing = False
        panel.active_sorter.preview_records = []
        panel.active_sorter.operation_errors = []
        panel.active_sorter.zip_finalization = None
        panel.active_sorter.skipped_records = []
        with mock.patch("sound_match_dialog.fingerprint_automatically") as fingerprint, \
                mock.patch("tab_import.messagebox.showinfo"):
            ImportTab.handle_pipeline_completion(
                panel, JobResult("Import", JobOutcome.COMPLETED, preview=True)
            )
        fingerprint.assert_not_called()

    def test_cancelled_jobs_with_errors_report_stopped_and_remaining_work(self):
        result = JobResult(
            "Import", JobOutcome.CANCELLED, processed=2, succeeded=1, total=5,
            error_count=1, counts={"Errors/Skipped Files": 1},
        )
        for panel_class, method_name, notification_path in (
            (ImportTab, "handle_pipeline_completion", "tab_import.messagebox.showwarning"),
            (OrganizeTab, "handle_execution_complete", "tab_organize.messagebox.showwarning"),
        ):
            with self.subTest(method=method_name):
                panel = mock.MagicMock()
                panel.active_sorter = None
                panel.winfo_toplevel.return_value._closing = False
                with mock.patch(notification_path) as notification, mock.patch(
                    "tab_matrix.rescan_suggestions"
                ):
                    getattr(panel_class, method_name)(panel, result)
                message = notification.call_args.args[1]
                self.assertIn("stopped", message.lower())
                self.assertIn("Processed: 2 of 5 supported files.", message)
                self.assertIn("Not processed in this run: 3.", message)
                self.assertIn("Issues reported: 1.", message)

    def test_nested_repair_notifies_after_operation(self):
        panel = mock.Mock()
        panel.nested_repair_suggestions = [{"source": "old", "destination": "new"}]
        OrganizeTab.finish_nested_repair(
            panel, {"moved": 1, "moved_paths": ["old"], "skipped": 0, "errors": []}, 1, 1,
        )
        panel.winfo_toplevel().event_generate.assert_called_once_with(
            "<<LibraryChanged>>", when="tail"
        )


class FoundationUiTests(unittest.TestCase):
    def test_suggestion_sound_check_does_not_call_unchecked_sounds_unfingerprinted(self):
        check = {"state": "ok", "files": 4, "checked": 2, "agree": 2}
        self.assertEqual("2 of 2 agree; 2 not checked", tab_matrix.sound_check_text(check))
        check["checked"] = 0
        self.assertEqual("No sounds checked", tab_matrix.sound_check_text(check))

    def invoke_sound_action(self, window, action):
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(w for w in descendants(window) if isinstance(w, ttk.Treeview))
        row = next(row for row in (tree.selection() or tree.get_children()) if tree.set(row, "path"))
        tree.see(row)
        window.update_idletasks()
        x, y, _width, _height = tree.bbox(row)
        with mock.patch("gui_theme.tk.Menu.tk_popup"):
            tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        tree.sound_menu.invoke(action)

    def invoke_review_action(self, button, action):
        parent = button.winfo_toplevel()
        button.invoke()
        review = next((child for child in parent.winfo_children()
                       if isinstance(child, tk.Toplevel) and child.title() == "Review choices"), None)
        if review is None:
            return
        footer = next(child for child in review.winfo_children() if isinstance(child, tk.Frame)
                      and any(isinstance(widget, tk.Button) and widget.cget("text") == action
                              for widget in child.winfo_children()))
        next(widget for widget in footer.winfo_children()
             if isinstance(widget, tk.Button) and widget.cget("text") == action).invoke()

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        for target, attribute, value in (
            (sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.temp_dir.name, "assets.db")),
            (sorter_engine, "CONFIG_FILE", os.path.join(self.temp_dir.name, "config.json")),
            (gui_theme, "USER_LIBRARY_PATH", self.temp_dir.name),
        ):
            patcher = mock.patch.object(target, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        config = sorter_engine._default_config()
        config["ACTIVE_LIBRARY_PATH"] = self.temp_dir.name
        sorter_engine._write_config(config, create_backup=False)
        sorter_engine.load_external_config()


    def test_import_activity_wraps_long_messages(self):
        root = self.create_root()
        root.geometry("640x400")
        panel = ImportTab(root)
        panel.pack(fill="both", expand=True)
        message = "A long import activity message " * 20
        panel.console_log.configure(state="normal")
        panel.console_log.insert("1.0", message)
        panel.console_log.configure(state="disabled")
        root.update()
        self.assertEqual("word", panel.console_log.cget("wrap"))
        self.assertGreater(panel.console_log.count("1.0", "end-1c", "displaylines")[0], 1)
        self.assertEqual(message, panel.console_log.get("1.0", "end-1c"))

    def test_organize_activity_wraps_long_messages(self):
        root = self.create_root()
        root.geometry("640x400")
        panel = OrganizeTab(root, None)
        panel.pack(fill="both", expand=True)
        message = "A long organize activity message " * 20
        panel.console_log.configure(state="normal")
        panel.console_log.insert("1.0", message)
        panel.console_log.configure(state="disabled")
        root.update()
        self.assertEqual("word", panel.console_log.cget("wrap"))
        self.assertGreater(panel.console_log.count("1.0", "end-1c", "displaylines")[0], 1)
        self.assertEqual(message, panel.console_log.get("1.0", "end-1c"))

    def test_import_only_shows_export_after_preview_and_cancel_while_running(self):
        root = self.create_root()
        panel = ImportTab(root)
        panel.pack(fill="both", expand=True)
        root.update()
        self.assertFalse(panel.export_btn.winfo_ismapped())
        self.assertFalse(panel.cancel_btn.winfo_ismapped())

        source = os.path.join(self.temp_dir.name, "incoming")
        os.mkdir(source)
        with open(os.path.join(source, "kick.wav"), "wb") as handle:
            handle.write(b"audio")
        panel.src_dir_var.set(source)
        panel.dest_dir_var.set(os.path.join(self.temp_dir.name, "library"))
        with mock.patch("tab_import.gui_theme.library_job_available", return_value=True), \
                mock.patch("tab_import.ParallelLibrarySorter") as worker:
            panel._start_import(preview=True)
            root.update_idletasks()
            self.assertTrue(panel.cancel_btn.winfo_ismapped())
            self.assertFalse(panel.export_btn.winfo_ismapped())
            worker.return_value.start_parallel_sort.assert_called_once()

    def test_xo_default_destination_uses_platform_home_path(self):
        home = os.path.join(self.temp_dir.name, "user home")
        self.assertEqual(
            os.path.join(home, "XO Samples for Filters"),
            xo_dialog.default_destination(home),
        )

    def test_home_next_step_follows_library_state(self):
        library = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, library, ignore_errors=True)
        info = {"sounds": 12, "suggestions": 0}
        step = lambda info, counts=(10, 10), running=False, where=library: \
            tab_cover.next_step(info, counts, running, where)[2]
        self.assertEqual("choose", step(info, where=""))
        self.assertEqual("choose", step(info, where=os.path.join(library, "missing")))
        self.assertEqual("index", step(dict(info, sounds=None)))
        self.assertEqual("index", step(dict(info, sounds=0)))
        self.assertEqual("refine", step(dict(info, suggestions=2, one_shot_suggestions=0,
                                            loop_suggestions=2)))
        next_text = tab_cover.next_step(dict(info, suggestions=2, one_shot_suggestions=0,
                                             loop_suggestions=2), (10, 10), False, library)[0]
        self.assertNotIn("suggestion", next_text)
        self.assertEqual("fingerprint", step(info, counts=(3, 10)))
        self.assertEqual("refine", step(info, counts=(3, 10), running=True))
        self.assertEqual("refine", step(info, counts="unavailable"))
        self.assertEqual("refine", step(info))
        self.assertIsNone(tab_cover.next_step(None, None, False, library))

        root = self.create_root()
        root.tab_notebook = ttk.Notebook(root)
        root.tab_notebook.pack(fill="both", expand=True)
        home = ttk.Frame(root.tab_notebook)
        root.tab_notebook.add(home, text="Home")
        root.rules_panel = ttk.Frame(root.tab_notebook)
        root.tab_notebook.add(root.rules_panel, text="Rules")
        summary = {"sounds": 12, "rules_enabled": 0, "rules": 0, "suggestions": 3,
                   "one_shot_suggestions": 2, "loop_suggestions": 1,
                   "last_cleanup": None, "backups": 0}
        with mock.patch.object(sorter_engine, "library_status_summary", return_value=summary), \
                mock.patch.object(gui_theme, "USER_LIBRARY_PATH", library), \
                mock.patch("sound_match.fingerprint_counts", return_value=(10, 10)):
            tab_cover.build(home)
            root.update()
            pending, buttons, labels = [home], {}, []
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
                elif isinstance(widget, tk.Label):
                    labels.append(widget.cget("text"))
            self.assertTrue(any("3 optional sample suggestions: 2 one-shot, 1 loop" in text
                                for text in labels))
            self.assertFalse(any("suggestions" in text and "Next step:" in text for text in labels))
            summary.update(suggestions=1, one_shot_suggestions=0, loop_suggestions=1)
            root.event_generate("<<RuleSuggestionsChanged>>")
            root.update()
            status_text, pending = [], [home]
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Label):
                    status_text.append(widget.cget("text"))
            self.assertTrue(any("1 optional sample suggestion: 0 one-shot, 1 loop" in text
                                for text in status_text))
            self.assertNotIn("Review suggestions", buttons)
            self.assertEqual(gui_theme.THEME["btn_primary"], buttons["Review my sounds"].cget("bg"))

    def test_home_start_here_keeps_guides_without_navigation_shortcuts(self):
        root = self.create_root()
        root.tab_notebook = ttk.Notebook(root)
        root.tab_notebook.pack(fill="both", expand=True)
        home = ttk.Frame(root.tab_notebook)
        root.tab_notebook.add(home, text="Home")
        root.library_workflow = ttk.Frame(root.tab_notebook)
        root.tab_notebook.add(root.library_workflow, text="Add & Organize")
        root.import_dashboard = ttk.Frame(root.library_workflow)
        root.organize_panel = ttk.Frame(root.library_workflow)
        root.tags_panel = ttk.Frame(root.tab_notebook)
        root.tab_notebook.add(root.tags_panel, text="Library")
        root.workflow_mode = None
        def open_workflow(mode):
            root.workflow_mode = mode
            root.tab_notebook.select(root.library_workflow)
        root.open_library_workflow = open_workflow
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": None, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }):
            tab_cover.build(home)
        root.update()
        pending, buttons = [home], {}
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button):
                buttons[widget.cget("text")] = widget
        for label in ("Add new sounds", "Organize library", "Find sounds", "Review samples"):
            self.assertNotIn(label, buttons)
        self.assertIn("Getting started guide…", buttons)
        self.assertIn("Detailed reference…", buttons)
        self.assertIsNone(root.workflow_mode)

    def test_home_status_counts_fingerprinted_sounds_in_background(self):
        root = self.create_root()
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        summary = {"sounds": 12, "rules_enabled": 0, "rules": 0, "suggestions": 0,
                   "last_cleanup": None, "backups": 0}
        with mock.patch.object(sorter_engine, "library_status_summary", return_value=summary), \
                mock.patch("sound_match.fingerprint_counts", return_value=(3, 10)):
            tab_cover.build(home)
            labels = []
            pending = [home]
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Label):
                    labels.append(widget)
            status = next(label for label in labels if "Counting fingerprinted sounds" in str(label.cget("text")))
            self.assertIn("Counting fingerprinted sounds…", status.cget("text"))
            deadline = time.monotonic() + 5
            while "3 of 10 one-shots and loops fingerprinted" not in status.cget("text"):
                self.assertLess(time.monotonic(), deadline, status.cget("text"))
                root.update()
                time.sleep(0.02)

    def test_home_reports_backup_space_and_opens_recovery(self):
        root = self.create_root()
        root.geometry("800x600")
        root.open_history_recovery = mock.Mock()
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        summary = {"sounds": 12, "rules_enabled": 0, "rules": 0, "suggestions": 0,
                   "last_cleanup": None, "backups": 0}
        usage = {"copies": 2, "bytes": 2 * 1024 ** 3}
        with mock.patch.object(sorter_engine, "library_status_summary", return_value=summary), \
                mock.patch.object(sorter_engine, "duplicate_copy_usage", side_effect=lambda: dict(usage)), \
                mock.patch.object(tab_cover.housekeeping, "library_zip_backup_usage",
                                  return_value={"copies": 1, "bytes": 1024 ** 2}), \
                mock.patch("sound_match.fingerprint_counts", return_value=(12, 12)):
            tab_cover.build(home)
            root.update()
            pending, labels, buttons = [home], [], {}
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Label):
                    labels.append(widget)
                elif isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
            deadline = time.monotonic() + 5
            while not any("Saved duplicate undo copies: 2.0 GB" in str(label.cget("text"))
                          for label in labels):
                self.assertLess(time.monotonic(), deadline)
                root.update()
                time.sleep(0.02)
            text = next(label.cget("text") for label in labels
                        if "Saved duplicate undo copies:" in str(label.cget("text")))
            self.assertIn("2 copies", text)
            self.assertIn("Backup ZIPs beside this library: 1.0 MB (1 backup)", text)
            buttons["Review History / Recovery…"].invoke()
            root.open_history_recovery.assert_called_once()
            usage.update(copies=0, bytes=0)
            root.event_generate("<<RecoveryStorageChanged>>", when="tail")
            deadline = time.monotonic() + 5
            while not any("Saved duplicate undo copies: 0 B" in str(label.cget("text"))
                          for label in labels):
                self.assertLess(time.monotonic(), deadline)
                root.update()
                time.sleep(0.02)

    def test_home_backup_check_can_stop_and_reports_errors(self):
        root = self.create_root()
        root.geometry("800x600")
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        started, release = threading.Event(), threading.Event()
        def slow_check():
            started.set()
            release.wait(5)
            return {"copies": 0, "bytes": 0}
        summary = {"sounds": 12, "rules_enabled": 0, "rules": 0, "suggestions": 0,
                   "last_cleanup": None, "backups": 0}
        try:
            with mock.patch.object(sorter_engine, "library_status_summary", return_value=summary), \
                    mock.patch.object(sorter_engine, "duplicate_copy_usage", side_effect=slow_check), \
                    mock.patch.object(tab_cover.housekeeping, "library_zip_backup_usage"), \
                    mock.patch("sound_match.fingerprint_counts", return_value=(12, 12)):
                tab_cover.build(home)
                root.update()
                self.assertTrue(started.wait(5))
                pending, buttons, labels = [home], {}, []
                while pending:
                    widget = pending.pop()
                    pending.extend(widget.winfo_children())
                    if isinstance(widget, tk.Button):
                        buttons[widget.cget("text")] = widget
                    elif isinstance(widget, tk.Label):
                        labels.append(widget)
                self.assertTrue(buttons["Stop checking"].winfo_ismapped())
                buttons["Stop checking"].invoke()
                self.assertTrue(any("Disk access cannot be interrupted" in str(label.cget("text"))
                                    for label in labels))
                release.set()
                deadline = time.monotonic() + 5
                while not any("Stopped checking backup space" in str(label.cget("text"))
                              for label in labels):
                    self.assertLess(time.monotonic(), deadline)
                    root.update()
                    time.sleep(0.02)
                with mock.patch.object(sorter_engine, "duplicate_copy_usage", side_effect=OSError("denied")), \
                        mock.patch.object(tab_cover.housekeeping, "library_zip_backup_usage",
                                          side_effect=OSError("unavailable")):
                    root.event_generate("<<RecoveryStorageChanged>>", when="tail")
                    deadline = time.monotonic() + 5
                    while not any("denied" in str(label.cget("text")) for label in labels):
                        self.assertLess(time.monotonic(), deadline)
                        root.update()
                        time.sleep(0.02)
                    self.assertTrue(any("unavailable" in str(label.cget("text")) for label in labels))
        finally:
            release.set()

    def test_getting_started_guide_fits_minimum_window(self):
        root = self.create_root()
        root.geometry("1020x700")
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": None, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }):
            tab_cover.build(home)
        pending = [home]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and widget.cget("text") == "Getting started guide…":
                widget.invoke()
                break
        else:
            self.fail("Getting started guide button not found")
        window = root._guide_window
        window.geometry("520x400")
        root.update()
        pending = [window]
        text = None
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Text):
                text = widget
        self.assertIsNotNone(text)
        self.assertFalse(text.image_names())
        self.assertIn("Your first import", text.get("1.0", "end"))
        self.assertIn("Clean up a little at a time", text.get("1.0", "end"))
        tab_cover.open_guide(home, "Organize an existing library")
        root.update()
        self.assertIs(window, root._guide_window, "help reuses the open guide")
        self.assertEqual("Organize an existing library", text.get("@0,0 linestart", "@0,0 lineend"))
        self.assertLessEqual(text.winfo_rootx() + text.winfo_width(),
                             window.winfo_rootx() + window.winfo_width())
        self.assertLessEqual(text.winfo_rooty() + text.winfo_height(),
                             window.winfo_rooty() + window.winfo_height())

    def test_library_workflow_switches_between_task_tabs(self):
        root = self.create_root()
        root.tab_notebook = ttk.Notebook(root)
        root.tab_notebook.pack(fill="both", expand=True)
        workflow = AddOrganizeTab(root)
        workflow.organize_panel.backup_required_var.set(False)
        root.tab_notebook.add(workflow, text="Add & Organize")
        root.tab_notebook.select(workflow)
        root.update()
        self.assertEqual(
            ["Add new sounds", "Organize this library", "Review samples"],
            [workflow.content.tab(tab, "text").strip() for tab in workflow.content.tabs()],
        )
        self.assertTrue(workflow.import_dashboard.winfo_ismapped())
        self.assertFalse(workflow.organize_panel.winfo_ismapped())

        workflow.content.select(workflow.organize_panel)
        root.update()
        self.assertFalse(workflow.import_dashboard.winfo_ismapped())
        self.assertTrue(workflow.organize_panel.winfo_ismapped())

        self.assertEqual("organize", workflow.mode_var.get())
        workflow.content.select(workflow.import_dashboard)
        root.update()
        self.assertTrue(workflow.import_dashboard.winfo_ismapped())
        self.assertFalse(workflow.organize_panel.winfo_ismapped())

    def test_home_status_groups_fit_minimum_window_at_multiple_scales(self):
        root = self.create_root()
        root.geometry("1020x700")
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        summary = {
            "sounds": 76527, "rules_enabled": 12, "rules": 12, "suggestions": 0,
            "last_cleanup": "Nov 25, 2026 01:48 PM", "last_cleanup_files": 8, "backups": 15,
        }
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                home = ttk.Frame(root)
                home.pack(fill="both", expand=True)
                with mock.patch.object(sorter_engine, "library_status_summary", return_value=summary), \
                        mock.patch("sound_match.fingerprint_counts", return_value=(68744, 68744)):
                    tab_cover.build(home)
                    root.update()
                pending, buttons, labels = [home], {}, {}
                while pending:
                    widget = pending.pop()
                    pending.extend(widget.winfo_children())
                    if isinstance(widget, tk.Button):
                        buttons[widget.cget("text")] = widget
                    elif isinstance(widget, tk.Label):
                        labels[widget.cget("text")] = widget
                groups = [labels[label] for label in ("Sounds", "Sorting rules", "Cleanup & backups")]
                self.assertTrue(any("76,527 sounds indexed" in text for text in labels))
                for first, second in zip(groups, groups[1:]):
                    self.assertGreaterEqual(second.winfo_rooty(),
                                            first.winfo_rooty() + first.winfo_height() + 8)
                for label in ("Getting started guide…", "Detailed reference…"):
                    button = buttons[label]
                    self.assertTrue(button.winfo_ismapped(), label)
                    self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(), label)
                    self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                         root.winfo_rootx() + root.winfo_width(), label)
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                         root.winfo_rooty() + root.winfo_height(), label)
                for widget in labels.values():
                    self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                         root.winfo_rootx() + root.winfo_width(), widget.cget("text"))
                    self.assertGreaterEqual(widget.winfo_height(), widget.winfo_reqheight(),
                                            widget.cget("text"))
                canvas = next(widget for widget in home.winfo_children() if isinstance(widget, tk.Canvas))
                canvas.yview_moveto(1)
                root.update()
                for name in ("Review History / Recovery…", "Review my sounds"):
                    button = buttons[name]
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                         root.winfo_rooty() + root.winfo_height(), name)
                home.destroy()

    def test_home_content_stays_centered_and_resizes_with_window(self):
        root = self.create_root()
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": None, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }):
            tab_cover.build(home)
        canvas = next(widget for widget in home.winfo_children() if isinstance(widget, tk.Canvas))
        window = canvas.find_all()[0]
        widths = []
        wide = min(1440, root.winfo_screenwidth() - 40)
        narrow = min(900, max(320, wide - 300))
        for width in (wide, narrow, wide):
            root.geometry(f"{width}x700")
            root.update()
            content_width = int(canvas.itemcget(window, "width"))
            x, _y = canvas.coords(window)
            self.assertLessEqual(content_width, 1080)
            self.assertAlmostEqual(canvas.winfo_width() / 2, x + content_width / 2, delta=1)
            widths.append(content_width)
        self.assertLess(widths[1], widths[0])
        self.assertEqual(widths[0], widths[2])

    @unittest.skipUnless(os.name == "nt", "Windows maximize behavior")
    def test_home_remains_visible_after_maximize_and_resize(self):
        root = self.create_root()
        root.geometry("1200x700")
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": None, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }):
            tab_cover.build(home)
        canvas = next(widget for widget in home.winfo_children() if isinstance(widget, tk.Canvas))
        window = canvas.find_all()[0]
        content = canvas.nametowidget(canvas.itemcget(window, "window"))
        root.open_library_workflow = mock.Mock()
        root.update()
        root.state("zoomed")
        root.update()
        root.state("normal")
        root.geometry("1020x700")
        root.update()

        self.assertEqual(0, canvas.canvasx(0))
        self.assertTrue(content.winfo_ismapped())
        left, _top, right, _bottom = canvas.bbox(window)
        self.assertGreaterEqual(left, canvas.canvasx(0))
        self.assertLessEqual(right, canvas.canvasx(canvas.winfo_width()))
        pending = [content]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and widget.cget("text") == "Getting started guide…":
                with mock.patch.object(tab_cover, "open_guide") as guide:
                    widget.invoke()
                    guide.assert_called_once_with(home)
                break
        else:
            self.fail("Getting started guide is missing")
        root.open_library_workflow.assert_not_called()

    def test_home_can_scroll_with_wheel_over_a_guide_link(self):
        root = self.create_root()
        root.geometry("800x350")
        outside = tk.Label(root, text="Outside Home")
        outside.pack(side="bottom")
        home = ttk.Frame(root)
        home.pack(fill="both", expand=True)
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": None, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }):
            tab_cover.build(home)
        root.update()
        canvas = next(widget for widget in home.winfo_children() if isinstance(widget, tk.Canvas))
        pending = [home]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and widget.cget("text") == "Getting started guide…":
                break
        else:
            self.fail("Getting started guide is missing")
        outside.event_generate("<MouseWheel>", delta=-120)
        root.update()
        self.assertEqual(canvas.yview()[0], 0)
        widget.event_generate("<MouseWheel>", delta=-120)
        root.update()
        self.assertGreater(canvas.yview()[0], 0)
        widget.event_generate("<MouseWheel>", delta=120)
        root.update()
        self.assertEqual(canvas.yview()[0], 0)
        with mock.patch.object(gui_theme, "CURRENT_OS", "Darwin"):
            widget.event_generate("<MouseWheel>", delta=-1)
            root.update()
            self.assertGreater(canvas.yview()[0], 0)
            widget.event_generate("<MouseWheel>", delta=1)
            root.update()
            self.assertEqual(canvas.yview()[0], 0)
        if root.tk.call("tk", "windowingsystem") == "x11":
            widget.event_generate("<Button-5>")
            root.update()
            self.assertGreater(canvas.yview()[0], 0)
            widget.event_generate("<Button-4>")
            root.update()
            self.assertEqual(canvas.yview()[0], 0)

    def test_home_next_step_opens_clutter_review(self):
        root = self.create_root()
        root.tab_notebook = ttk.Notebook(root)
        root.tab_notebook.pack(fill="both", expand=True)
        home = ttk.Frame(root.tab_notebook)
        root.tab_notebook.add(home, text="Home")
        workflow = AddOrganizeTab(root.tab_notebook)
        root.tab_notebook.add(workflow, text="Add & Organize")
        root.tab_notebook.select(home)
        root.open_library_workflow = lambda mode: (
            workflow.show_mode(mode), root.tab_notebook.select(workflow)
        )
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": 12, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }), mock.patch("sound_match.fingerprint_counts", return_value=(12, 12)):
            tab_cover.build(home)
            root.update()
            deadline = time.monotonic() + 5
            while True:
                pending, button = [home], None
                while pending:
                    widget = pending.pop()
                    pending.extend(widget.winfo_children())
                    if isinstance(widget, tk.Button) and widget.cget("text") == "Review my sounds":
                        button = widget
                if button is not None:
                    break
                self.assertLess(time.monotonic(), deadline)
                root.update()
                time.sleep(0.02)
        button.invoke()
        root.update()
        self.assertEqual(str(workflow), root.tab_notebook.select())
        self.assertTrue(workflow.refine_panel.winfo_ismapped())
        with mock.patch.object(workflow.organize_panel, "open_bloat_report") as report, \
                mock.patch("tab_organize.sound_match_dialog.after_fingerprinting") as readiness:
            workflow.refine_clutter_button.invoke()
        root.update()
        report.assert_called_once_with()
        readiness.assert_not_called()
        self.assertFalse(hasattr(workflow.organize_panel, "_bloat_hub"))

    def test_context_help_opens_from_each_workflow_without_starting_work(self):
        root = self.create_root()
        root.geometry("1020x700")
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        self.assertEqual("Preview changes (optional)", workflow.import_dashboard.preview_btn.cget("text"))
        self.assertEqual("Preview changes (optional)", workflow.organize_panel.btn_preview.cget("text"))
        self.assertEqual("Save plan…", workflow.import_dashboard.export_btn.cget("text"))
        self.assertEqual("Save plan…", workflow.organize_panel.btn_export_plan.cget("text"))
        with mock.patch("tab_cover.open_guide") as guide:
            for mode, button in (
                ("add", workflow.import_dashboard.help_button),
                ("organize", workflow.organize_panel.organize_help_button),
                ("refine", workflow.refine_help_button),
            ):
                workflow.show_mode(mode)
                root.update()
                self.assertTrue(button.winfo_ismapped(), mode)
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(), mode)
                self.assertEqual("1", str(button.cget("takefocus")))
                button.invoke()
            self.assertEqual(
                ["Add sounds", "Organize an existing library", "Clean up a little at a time"],
                [call.args[1] for call in guide.call_args_list],
            )
            self.assertIsNone(workflow.import_dashboard.active_sorter)
            self.assertIsNone(workflow.organize_panel.active_sorter)
            self.assertIsNone(workflow.organize_panel._bloat_report_queue)

    def test_progress_style_uses_green_colorable_elements(self):
        root = self.create_root()
        style = ttk.Style(root)
        original_theme = style.theme_use()
        self.addCleanup(style.theme_use, original_theme)
        for theme in ("clam", "default"):
            if theme not in style.theme_names():
                continue
            with self.subTest(theme=theme):
                style.theme_use(theme)
                name = gui_theme.green_progress_style(root)
                self.assertEqual(gui_theme.THEME["accent_neon"], style.lookup(name, "background"))
                self.assertEqual(gui_theme.THEME["bg_field"], style.lookup(name, "troughcolor"))
                layout = str(style.layout(name))
                self.assertIn("Green.Progressbar.trough", layout)
                self.assertIn("Green.Progressbar.pbar", layout)
                for mode in ("determinate", "indeterminate"):
                    bar = ttk.Progressbar(root, mode=mode, style=name)
                    bar.pack(fill="x")
                    root.update()
                    self.assertTrue(bar.winfo_ismapped())
                    bar.destroy()

    def test_focused_buttons_use_a_themed_fill_instead_of_the_dotted_box(self):
        root = self.create_root()
        gui_theme.install_button_focus_style(root)
        primary = tk.Button(root, text="Build XO folder", bg=gui_theme.THEME["btn_primary"])
        restyled = tk.Button(root, text="Favorite", bg=gui_theme.THEME["btn_secondary"])
        primary.pack()
        restyled.pack()
        root.update()
        primary.event_generate("<FocusIn>")
        shade = primary.cget("bg")
        self.assertNotEqual(gui_theme.THEME["btn_primary"], shade)
        self.assertGreater(sum(primary.winfo_rgb(shade)),
                           sum(primary.winfo_rgb(gui_theme.THEME["btn_primary"])))
        primary.event_generate("<FocusIn>")
        self.assertEqual(shade, primary.cget("bg"))
        primary.event_generate("<FocusOut>")
        self.assertEqual(gui_theme.THEME["btn_primary"], primary.cget("bg"))
        restyled.event_generate("<FocusIn>")
        gui_theme.style_favorite_button(restyled)
        restyled.event_generate("<FocusOut>")
        self.assertEqual(gui_theme.THEME["tag_enabled"], restyled.cget("bg"))
        self.assertEqual(str(gui_theme.star_icon(restyled)), str(restyled.cget("image")))
        gui_theme.style_favorite_button(restyled, enabled=False)
        self.assertEqual("disabled", str(restyled.cget("state")))
        self.assertEqual(str(gui_theme.star_icon(restyled, muted=True)), str(restyled.cget("image")))

    def test_context_help_and_primary_actions_fit_minimum_window(self):
        root = self.create_root()
        root.geometry("1020x700")
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                workflow = AddOrganizeTab(root)
                workflow.pack(fill="both", expand=True)
                for mode, controls in (
                    ("add", (workflow.import_dashboard.help_button, workflow.import_dashboard.apply_btn,
                             workflow.import_dashboard.preview_btn)),
                    ("organize", (workflow.organize_panel.organize_help_button, workflow.organize_panel.btn_execute,
                                  workflow.organize_panel.btn_preview, workflow.organize_panel.btn_export_plan,
                                  workflow.organize_panel.btn_repeated_repair)),
                    ("refine", (workflow.refine_help_button,
                                workflow.refine_folder_button,
                                workflow.refine_review_button,
                                workflow.refine_priorities_button,
                                workflow.refine_clutter_button, workflow.refine_duplicate_button,
                                workflow.sound_matching_button,
                                workflow.sound_types_button, workflow.refine_stop_button)),
                ):
                    workflow.show_mode(mode)
                    if mode == "refine":
                        workflow.organize_panel._bloat_report_queue = queue.Queue()
                        workflow.organize_panel._bloat_report_cancel_event = threading.Event()
                        workflow.organize_panel.bloat_status_var.set("Checking sounds...")
                    root.update()
                    for control in controls:
                        if mode == "refine":
                            control.event_generate("<FocusIn>")
                            root.update()
                        self.assertTrue(control.winfo_ismapped(), f"{mode}: {control.cget('text')}")
                        self.assertGreaterEqual(control.winfo_width(), control.winfo_reqwidth(),
                                                control.cget("text"))
                        self.assertGreaterEqual(control.winfo_height(), control.winfo_reqheight(),
                                                control.cget("text"))
                        self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                             root.winfo_rootx() + root.winfo_width())
                        self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                             root.winfo_rooty() + root.winfo_height())
                        if mode == "refine":
                            self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                                 control.master.winfo_rooty() + control.master.winfo_height())
                    if mode == "refine":
                        action_buttons = (
                            workflow.refine_folder_button,
                            workflow.refine_review_button, workflow.refine_priorities_button,
                            workflow.refine_clutter_button,
                            workflow.refine_duplicate_button, workflow.sound_matching_button,
                            workflow.sound_types_button,
                        )
                        self.assertEqual(1, len({button.winfo_width() for button in action_buttons}))
                        self.assertEqual(1, len({button.winfo_height() for button in action_buttons}))
                        self.assertEqual(1, len({button.winfo_rootx() for button in action_buttons}))
                        details = []
                        for button in action_buttons:
                            self.assertEqual("center", button.cget("anchor"))
                            details.extend(
                                widget for widget in button.master.winfo_children()
                                if isinstance(widget, tk.Label)
                                and widget.grid_info().get("row") == button.grid_info()["row"]
                            )
                        self.assertEqual(7, len(details))
                        self.assertEqual(1, len({label.winfo_rootx() for label in details}))
                        pending = [workflow.refine_panel]
                        labels = []
                        while pending:
                            widget = pending.pop()
                            pending.extend(widget.winfo_children())
                            if isinstance(widget, tk.Label) and widget.winfo_ismapped():
                                labels.append(widget)
                                self.assertGreaterEqual(
                                    widget.winfo_height(), widget.winfo_reqheight(),
                                    widget.cget("text"),
                                )
                                self.assertLessEqual(
                                    widget.winfo_rooty() + widget.winfo_height(),
                                    widget.master.winfo_rooty() + widget.master.winfo_height(),
                                    widget.cget("text"),
                                )
                        self.assertTrue(any(
                            label.cget("text") == "Choose what to do with your samples"
                            for label in labels
                        ))
                        self.assertIs(workflow.refine_keep_card, workflow.refine_review_button.master.master)
                        self.assertIs(workflow.refine_check_card, workflow.refine_clutter_button.master.master)
                        self.assertIs(workflow.refine_archive_card, workflow.refine_duplicate_button.master.master)
                        self.assertIs(workflow.refine_categories_card, workflow.sound_matching_button.master.master)
                        self.assertIs(workflow.refine_categories_card, workflow.sound_types_button.master.master)
                        self.assertLess(
                            workflow.refine_collection_card.winfo_rooty(),
                            workflow.refine_archive_card.winfo_rooty(),
                        )
                        self.assertLess(
                            workflow.refine_archive_card.winfo_rooty(),
                            workflow.refine_categories_card.winfo_rooty(),
                        )
                        self.assertTrue(workflow.refine_progress.winfo_ismapped())
                        self.assertLess(
                            workflow.refine_progress.winfo_rooty()
                            - (workflow.sound_types_button.winfo_rooty()
                               + workflow.sound_types_button.winfo_height()),
                            100,
                        )
                        self.assertGreaterEqual(workflow.refine_progress.winfo_height(),
                                                workflow.refine_progress.winfo_reqheight())
                        self.assertEqual("normal", str(workflow.refine_stop_button.cget("state")))
                        workflow.organize_panel._bloat_report_queue = None
                        workflow.organize_panel._bloat_report_cancel_event = None
                        workflow.organize_panel.bloat_status_var.set("Report stopped.")
                workflow.destroy()

    def test_clutter_entry_skips_hub_for_new_report_and_keeps_resume_hub(self):
        panel = mock.Mock()
        panel._bloat_review_scope = "clutter"
        panel._bloat_report_queue = None
        panel._bloat_report_available = False
        panel._bloat_review_candidates = None
        panel._bloat_archive_queue = {}
        panel._bloat_favorite_queue = {}

        OrganizeTab.open_clutter_review(panel)
        panel.open_bloat_report_when_ready.assert_called_once_with()
        panel.open_bloat_hub.assert_not_called()

        panel.reset_mock()
        panel._bloat_review_candidates = ({"path": "example.wav"},)
        OrganizeTab.open_clutter_review(panel)
        panel.open_bloat_hub.assert_called_once_with()
        panel.open_bloat_report_when_ready.assert_not_called()

    def test_refine_samples_navigation_and_report_progress(self):
        root = self.create_root()
        root.geometry("720x500")
        with mock.patch.object(OrganizeTab, "open_favorites_when_ready", autospec=True) as favorites, \
                mock.patch.object(OrganizeTab, "open_sound_types", autospec=True) as types, \
                mock.patch.object(OrganizeTab, "open_duplicate_review", autospec=True) as duplicates, \
                mock.patch.object(OrganizeTab, "open_clutter_review", autospec=True) as bloat:
            workflow = AddOrganizeTab(root)
            workflow.pack(fill="both", expand=True)
            workflow.show_mode("refine")
            root.update()
            self.assertTrue(workflow.refine_panel.winfo_ismapped())
            self.assertFalse(workflow.organize_panel.winfo_ismapped())
            self.assertFalse(workflow.refine_stop_button.winfo_ismapped())
            self.assertFalse(hasattr(workflow, "refine_advanced_button"))
            self.assertEqual("Find sounds like my Favorites…", workflow.refine_review_button.cget("text"))
            self.assertEqual("Check files…", workflow.refine_clutter_button.cget("text"))
            self.assertEqual("Check duplicates…", workflow.refine_duplicate_button.cget("text"))
            self.assertLess(workflow.refine_archive_card.grid_info()["row"],
                            workflow.refine_keep_card.grid_info()["row"])
            self.assertLess(workflow.refine_keep_card.grid_info()["row"],
                            workflow.refine_check_card.grid_info()["row"])
            workflow.refine_duplicate_button.invoke()
            duplicates.assert_called_once_with(workflow.organize_panel)
            self.assertEqual("Check Loop / One Shot tags…", workflow.sound_types_button.cget("text"))
            for button in (workflow.refine_review_button, workflow.refine_clutter_button,
                           workflow.refine_duplicate_button,
                           workflow.sound_matching_button, workflow.sound_types_button,
                           workflow.refine_help_button):
                button.event_generate("<FocusIn>")
                root.update()
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                     workflow.winfo_rootx() + workflow.winfo_width())
                bottom = workflow.winfo_rooty() + workflow.winfo_height()
                if button is not workflow.refine_help_button:
                    bottom = workflow.refine_canvas.winfo_rooty() + workflow.refine_canvas.winfo_height()
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), bottom,
                                     button.cget("text"))
            self.assertEqual(
                workflow._refine_actions.winfo_reqheight() > workflow.refine_canvas.winfo_height(),
                bool(workflow.refine_scrollbar.winfo_ismapped()),
                "the scrollbar shows only when the cards overflow",
            )
            workflow.refine_review_button.invoke()
            favorites.assert_called_once_with(workflow.organize_panel)
            bloat.assert_not_called()
            workflow.refine_clutter_button.invoke()
            bloat.assert_called_once_with(workflow.organize_panel)
            workflow.sound_types_button.invoke()
            types.assert_called_once_with(workflow.organize_panel)
            self.assertEqual("Review sound categories…", workflow.sound_matching_button.cget("text"))
            root.tags_panel = mock.Mock(_listening_window=None)
            workflow.sound_matching_button.invoke()
            root.tags_panel._open_listening.assert_called_once_with()
            job = mock.Mock(alive=lambda: True, has_work=lambda: True,
                            progress_text=lambda: "Fingerprinting sounds: 4 of 10")
            width = workflow.sound_matching_button.winfo_reqwidth()
            with mock.patch("sound_match_dialog._job", job):
                root.event_generate("<<ListeningChanged>>")
                root.update_idletasks()
                self.assertEqual("Review sound categories…", workflow.sound_matching_button.cget("text"))
                self.assertEqual(width, workflow.sound_matching_button.winfo_reqwidth())
                self.assertTrue(workflow.sound_matching_progress_row.winfo_manager())
                self.assertIn("Fingerprinting sounds: 4 of 10", workflow.sound_matching_status.get())
                job.alive = lambda: False
                job.has_work = lambda: False
                workflow._watch_sound_matching()
                self.assertFalse(workflow.sound_matching_progress_row.winfo_manager())
            self.assertEqual("Review sound categories…", workflow.sound_matching_button.cget("text"))
            del root.tags_panel
            focused = workflow.refine_help_button
            visited = set()
            for _ in range(100):
                visited.add(str(focused))
                focused = focused.tk_focusNext()
                if str(focused) in visited:
                    break
            for button in (workflow.refine_help_button, workflow.refine_review_button,
                           workflow.refine_clutter_button, workflow.sound_matching_button,
                           workflow.sound_types_button):
                self.assertIn(str(button), visited)
            workflow.organize_panel._bloat_report_queue = queue.Queue()
            workflow.organize_panel._bloat_report_cancel_event = threading.Event()
            progress_text = (
                "Checking audio for clutter: 4 of 79,000 sounds; 3 reused from saved checks; "
                "reading a long recording with a descriptive filename.wav (25% of its audio)…"
            )
            workflow.organize_panel.bloat_status_var.set(progress_text)
            root.update()
            self.assertEqual(progress_text, workflow.refine_status.get())
            status_label = next(
                label for frame in workflow.refine_panel.winfo_children()
                for label in frame.winfo_children()
                if isinstance(label, tk.Label) and str(label.cget("textvariable")) == str(workflow.refine_status)
            )
            self.assertGreaterEqual(status_label.winfo_height(), status_label.winfo_reqheight())
            self.assertTrue(workflow.refine_progress.winfo_ismapped())
            self.assertTrue(workflow.refine_stop_button.winfo_ismapped())
            self.assertLessEqual(
                workflow.refine_stop_button.winfo_rooty() + workflow.refine_stop_button.winfo_height(),
                workflow.winfo_rooty() + workflow.winfo_height(),
            )
            self.assertEqual("normal", str(workflow.refine_stop_button.cget("state")))
            self.assertEqual("disabled", str(workflow.refine_duplicate_button.cget("state")))
            workflow.refine_stop_button.invoke()
            self.assertTrue(workflow.organize_panel._bloat_report_cancel_event.is_set())
            self.assertEqual("disabled", str(workflow.refine_stop_button.cget("state")))
            workflow.organize_panel._bloat_report_queue = None
            workflow.organize_panel._bloat_report_cancel_event = None
            workflow.organize_panel.bloat_status_var.set("Clutter report stopped. No files were changed.")
            root.update()
            self.assertFalse(workflow.refine_progress.winfo_ismapped())
            self.assertFalse(workflow.refine_stop_button.winfo_ismapped())
            self.assertIn("stopped", workflow.refine_status.get())
            self.assertEqual("normal", str(workflow.refine_duplicate_button.cget("state")))

    def test_folder_review_keeps_scopes_and_marked_sounds_and_exposes_resume(self):
        root = self.create_root()
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        workflow.show_mode("refine")
        panel = workflow.organize_panel
        folder = os.path.join(self.temp_dir.name, "Samples")
        os.makedirs(folder)
        sound = os.path.join(folder, "Sound.wav")
        with wave.open(sound, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(44100)
            audio.writeframes(b"\0\0" * 100)
        sorter_engine.index_asset(sound, folder, "test", 1.0, [])
        previous = {"path": "earlier.wav", "size": 1, "modified_ns": 2}
        panel._bloat_review_candidates = (previous,)
        panel._bloat_archive_queue = {previous["path"]: previous}
        with mock.patch("tab_organize.filedialog.askdirectory", return_value=folder) as choose, \
                mock.patch.object(panel, "open_bloat_review") as review, \
                mock.patch("tab_organize.sound_match_dialog.after_fingerprinting") as wait:
            workflow.refine_folder_button.invoke()
            self.assertIs(choose.call_args.kwargs["parent"], root)
            self.assertEqual("normal", str(workflow.refine_stop_button.cget("state")))
            self.assertIn("loading folder", workflow.refine_stop_button.cget("text"))
            deadline = time.monotonic() + 5
            while panel._folder_review_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(panel._folder_review_queue)
            review.assert_called_once()
            wait.assert_not_called()
            self.assertEqual("collection", panel._bloat_review_scope)
            self.assertEqual([sound], [item["path"] for item in panel._bloat_review_candidates])
            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertEqual((previous,), panel._bloat_workspace_states["clutter"]["_bloat_review_candidates"])
            self.assertTrue(workflow._resume_review_buttons["clutter"].winfo_manager())
            item = panel._bloat_review_candidates[0]
            panel._bloat_archive_queue = {sound: item}
            panel._bloat_favorite_queue = {}
            second = os.path.join(self.temp_dir.name, "Second")
            os.makedirs(second)
            second_sound = os.path.join(second, "Second.wav")
            shutil.copyfile(sound, second_sound)
            sorter_engine.index_asset(second_sound, second, "test", 1.0, [])
            choose.return_value = second
            workflow.refine_folder_button.invoke()
            deadline = time.monotonic() + 5
            while panel._folder_review_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(panel._folder_review_queue)
            self.assertEqual({sound, second_sound}, {item["path"] for item in panel._bloat_review_candidates})
            self.assertEqual({sound: item}, panel._bloat_archive_queue)
            workflow._resume_review_buttons["clutter"].invoke()
            self.assertEqual("clutter", panel._bloat_review_scope)
            self.assertEqual({previous["path"]: previous}, panel._bloat_archive_queue)
            workflow._resume_review_buttons["collection"].invoke()
            self.assertEqual({sound: item}, panel._bloat_archive_queue)

    def test_folder_review_stop_and_failure_preserve_previous_results(self):
        root = self.create_root()
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        workflow.show_mode("refine")
        root.update()
        panel = workflow.organize_panel
        previous = ({"path": "earlier.wav", "size": 1, "modified_ns": 2},)
        panel._bloat_review_candidates = previous
        started = threading.Event()

        def loading(_root, _folder, *, cancel_event, progress_callback):
            progress_callback("Preparing folder review...")
            started.set()
            if not cancel_event.wait(30):
                raise RuntimeError("The test did not stop folder loading.")
            raise sorter_engine.BloatAnalysisCancelled("Stopped")

        with mock.patch("tab_organize.filedialog.askdirectory", return_value=self.temp_dir.name), \
                mock.patch.object(sorter_engine, "collect_folder_review", side_effect=loading) as collect, \
                mock.patch.object(panel, "open_bloat_review") as review, \
                mock.patch("tab_organize.messagebox.showerror") as error:
            panel.open_folder_review()
            self.assertTrue(started.wait(5))
            self.addCleanup(panel._folder_review_cancel.set)

            # Native progress animation can keep the event queue continuously busy.
            def redraw():
                if panel._folder_review_queue is not None:
                    root.after(1, redraw)
                    time.sleep(0.01)

            root.after(0, redraw)
            root.update_idletasks()
            self.assertEqual("normal", str(workflow.refine_stop_button.cget("state")), str(error.call_args))
            workflow.refine_stop_button.invoke()
            deadline = time.monotonic() + 5
            while panel._folder_review_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(panel._folder_review_queue)
            self.assertIs(previous, panel._bloat_review_candidates)
            error.assert_not_called()
            self.assertIn("stopped", panel.bloat_status_var.get())
            collect.side_effect = PermissionError("Folder unavailable")
            panel.open_folder_review()
            deadline = time.monotonic() + 5
            while panel._folder_review_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(panel._folder_review_queue)
            self.assertIs(previous, panel._bloat_review_candidates)
            error.assert_called_once()
            review.assert_not_called()
            issues = [{"path": f"Unavailable-{index}.wav", "reason": "Not readable"} for index in range(6)]
            collect.side_effect = None
            collect.return_value = {"items": [], "issues": issues, "protected": 0}
            with mock.patch("tab_organize.show_notice"), mock.patch("tab_organize.themed_dialog") as details:
                panel.open_folder_review()
                deadline = time.monotonic() + 5
                while panel._folder_review_queue is not None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertIsNone(panel._folder_review_queue)
                self.assertIs(previous, panel._bloat_review_candidates)
                self.assertEqual(tuple(issues), panel._folder_review_issues)
                self.assertTrue(workflow.refine_folder_issues_button.winfo_manager())
                workflow.refine_folder_issues_button.invoke()
                self.assertIn("Unavailable-5.wav", details.call_args.args[2])

    def test_clutter_report_is_only_in_refine_and_can_be_stopped_there(self):
        root = self.create_root()
        root.geometry("1020x700")
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        workflow.show_mode("organize")
        root.update()
        pending = [workflow.organize_panel]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and widget.winfo_ismapped():
                self.assertNotIn("bloat", widget.cget("text").lower())
                self.assertNotIn("clutter", widget.cget("text").lower())

        started = threading.Event()
        def analyze(_root, *, progress_callback, cancel_event, **_options):
            progress_callback("Checking the test library...")
            started.set()
            if not cancel_event.wait(30):
                raise RuntimeError("The test did not cancel the report.")
            raise sorter_engine.BloatAnalysisCancelled("Stopped")

        with mock.patch("tab_organize.themed_dialog", return_value="quick"), \
                mock.patch("tab_organize.messagebox.showerror") as error, \
                mock.patch.object(gui_theme, "claim_library_job", return_value=mock.Mock()), \
                mock.patch.object(sorter_engine, "analyze_bloat_candidates", side_effect=analyze), \
                mock.patch(
                    "tab_organize.sound_match_dialog.after_fingerprinting",
                    side_effect=lambda _parent, _title, _reason, callback: callback(),
                ):
            workflow.show_mode("refine")
            root.update()
            workflow.refine_clutter_button.invoke()
            self.assertTrue(started.wait(5))
            self.addCleanup(workflow.organize_panel._bloat_report_cancel_event.set)
            root.update_idletasks()
            self.assertEqual("normal", str(workflow.refine_review_button.cget("state")))
            self.assertEqual("normal", str(workflow.refine_stop_button.cget("state")))
            self.assertTrue(workflow.refine_progress.winfo_ismapped())
            workflow.refine_clutter_button.invoke()
            root.update_idletasks()
            hub = workflow.organize_panel._bloat_hub
            self.assertTrue(hub.winfo_exists())
            start_button = next(
                widget for body in hub.winfo_children()
                for frame in body.winfo_children()
                for widget in frame.winfo_children()
                if isinstance(widget, tk.Button) and widget.cget("text") == "Check clutter"
            )
            self.assertEqual("disabled", start_button.cget("state"))
            workflow.show_mode("organize")
            root.update_idletasks()
            self.assertNotIn("bloat", workflow.organize_panel.plan_summary_var.get().lower())
            workflow.show_mode("refine")
            root.update_idletasks()
            workflow.refine_stop_button.invoke()
            deadline = time.monotonic() + 5
            while workflow.organize_panel._bloat_report_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(workflow.organize_panel._bloat_report_queue)
            self.assertIn("stopped", workflow.refine_status.get().lower())
            self.assertEqual("normal", str(workflow.refine_review_button.cget("state")))
            self.assertEqual("normal", start_button.cget("state"))
            self.assertFalse(workflow.refine_progress.winfo_ismapped())
            error.assert_not_called()

    def test_duplicate_check_offers_near_review_and_optional_exact_scan_with_visible_stop(self):
        root = self.create_root()
        root.geometry("1000x700")
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        workflow.show_mode("refine")
        started = threading.Event()
        options_seen = {}

        def analyze(_root, *, progress_callback, cancel_event, **options):
            options_seen.update(options)
            progress_callback(
                "Checking sounds for near duplicates: 72,000 of 72,857 sounds; "
                "71,998 reused from saved checks…"
            )
            started.set()
            if not cancel_event.wait(5):
                raise RuntimeError("The test did not cancel the search.")
            raise sorter_engine.BloatAnalysisCancelled("Stopped")

        def after_fingerprinting(_parent, _title, _reason, callback):
            callback()

        for choice, exact in (("near", False), ("full", True)):
            with self.subTest(choice=choice), \
                    mock.patch("tab_organize.sound_match_dialog.after_fingerprinting",
                               side_effect=after_fingerprinting), \
                    mock.patch.object(gui_theme, "claim_library_job", return_value=mock.Mock()), \
                    mock.patch.object(sorter_engine, "analyze_bloat_candidates", side_effect=analyze), \
                    mock.patch("tab_organize.themed_dialog", return_value=choice) as chooser:
                started.clear()
                workflow.refine_duplicate_button.invoke()
                self.assertTrue(started.wait(5))
                root.update()
                chooser.assert_called_once()
                self.assertEqual([None, "near", "full"],
                                 [value for _label, value in chooser.call_args.args[3]])
                self.assertTrue(options_seen["scan_audio"])
                self.assertEqual(exact, options_seen["scan_duplicates"])
                self.assertEqual("duplicates", options_seen["review_scope"])
                self.assertTrue(workflow.refine_progress.winfo_ismapped())
                self.assertLessEqual(
                    workflow.refine_stop_button.winfo_rooty() + workflow.refine_stop_button.winfo_height(),
                    root.winfo_rooty() + root.winfo_height(),
                )
                self.assertLessEqual(
                    workflow.refine_stop_button.winfo_rootx() + workflow.refine_stop_button.winfo_width(),
                    root.winfo_rootx() + root.winfo_width(),
                )
                self.assertEqual("disabled", workflow.refine_duplicate_button.cget("state"))
                workflow.refine_stop_button.invoke()
                deadline = time.monotonic() + 5
                while workflow.organize_panel._bloat_report_queue is not None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertIsNone(workflow.organize_panel._bloat_report_queue)
                self.assertIn("stopped", workflow.refine_status.get().lower())
                self.assertEqual("normal", workflow.refine_duplicate_button.cget("state"))

    def test_duplicate_scan_choice_can_cancel_without_starting_or_replacing_choices(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        panel._bloat_archive_queue = {"chosen.wav": {"path": "chosen.wav"}}
        with mock.patch("tab_organize.themed_dialog", return_value=None), \
                mock.patch.object(gui_theme, "claim_library_job") as claim:
            panel.open_bloat_report(duplicates_only=True)
        claim.assert_not_called()
        self.assertIsNone(panel._bloat_report_queue)
        self.assertIn("chosen.wav", panel._bloat_archive_queue)

    def test_find_near_duplicates_confirms_before_replacing_marked_choices(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        panel._bloat_review_scope = "duplicates"
        path = os.path.join(self.temp_dir.name, "marked.wav")
        panel._bloat_archive_queue = {path: {"path": path}}
        with mock.patch(
            "tab_organize.sound_match_dialog.after_fingerprinting",
            side_effect=lambda _parent, _title, _reason, callback: callback(),
        ), mock.patch("tab_organize.ask_confirm", side_effect=[False, True]) as confirm, \
                mock.patch.object(panel, "open_bloat_report") as start:
            panel.open_duplicate_review()
            start.assert_not_called()
            self.assertIn(path, panel._bloat_archive_queue)
            panel.open_duplicate_review()
            start.assert_called_once_with(duplicates_only=True)
            self.assertEqual(2, confirm.call_count)
            panel._activate_bloat_workspace_scope("collection")
            start.reset_mock()
            confirm.side_effect = [False]
            panel.open_duplicate_review()
            start.assert_not_called()
            self.assertIn(path, panel._bloat_workspace_states["duplicates"]["_bloat_archive_queue"])

    def test_review_workspace_switches_views_and_preserves_choices(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        paths = []
        for name in ("clutter.wav", "similar-a.wav", "similar-b.wav", "folder.wav"):
            path = os.path.join(self.temp_dir.name, name)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            paths.append(path)

        def candidate(path, **extra):
            stat = os.stat(path)
            return dict(path=path, size=stat.st_size, modified_ns=stat.st_mtime_ns,
                        reason="Review", evidence="possible", **extra)
        clutter = candidate(paths[0])
        first = candidate(paths[1], similar_group="Similar group")
        second = candidate(paths[2], similar_group="Similar group")
        panel._bloat_review_candidates = (clutter,)
        panel._bloat_report_available = True
        panel._bloat_archive_queue = {paths[0]: clutter}
        panel._activate_bloat_workspace_scope("collection")
        folder = candidate(paths[3])
        panel._bloat_review_candidates = (folder,)
        panel._bloat_archive_queue = {paths[3]: folder}
        panel._activate_bloat_workspace_scope("duplicates")
        panel._bloat_review_candidates = (first, second)
        panel._bloat_report_available = True

        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch("audio_duration.scan_durations", return_value={}), \
                mock.patch.object(sorter_engine, "list_indexed_assets", return_value=[]):
            panel.open_bloat_review()
            root.update()
            self.assertEqual({}, panel._bloat_archive_queue)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)
            buttons = {w.cget("text"): w for w in descendants(window) if isinstance(w, tk.Button)}
            self.assertNotIn("File checks…", buttons)
            switch = buttons["Folder…"]
            switch.invoke()
            root.update()
            self.assertEqual("collection", panel._bloat_review_scope)
            self.assertEqual({paths[3]}, set(panel._bloat_archive_queue))
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            switch = next(w for w in descendants(window)
                          if isinstance(w, tk.Button) and w.cget("text") == "Duplicates…")
            switch.invoke()
            root.update()
            self.assertEqual("duplicates", panel._bloat_review_scope)
            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertEqual({paths[1], paths[2]},
                             {item["path"] for item in panel._bloat_review_candidates})
            self.assertEqual({paths[0]}, set(
                panel._bloat_workspace_states["clutter"]["_bloat_archive_queue"]))
            self.assertEqual({paths[3]}, set(
                panel._bloat_workspace_states["collection"]["_bloat_archive_queue"]))
            panel._remove_bloat_moved_paths([paths[0]], across_views=True)
            self.assertFalse(panel._bloat_workspace_states["clutter"]["_bloat_archive_queue"])

    def test_workspace_cancelled_first_duplicate_check_keeps_review_open(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        path = os.path.join(self.temp_dir.name, "clutter.wav")
        panel._bloat_review_candidates = ({"path": path, "reason": "review", "size": 1,
                                           "modified_ns": 1},)
        panel._bloat_archive_queue = {path: panel._bloat_review_candidates[0]}
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch("audio_duration.scan_durations", return_value={}), \
                mock.patch.object(sorter_engine, "list_indexed_assets", return_value=[]), \
                mock.patch("tab_organize.sound_match_dialog.after_fingerprinting",
                           side_effect=lambda _parent, _title, _reason, callback: callback()), \
                mock.patch("tab_organize.themed_dialog", return_value=None):
            panel.open_bloat_review()
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            stack = [window]
            while stack:
                widget = stack.pop()
                if isinstance(widget, tk.Button) and widget.cget("text") == "Duplicates…":
                    widget.invoke()
                    break
                stack.extend(widget.winfo_children())
            else:
                self.fail("Similar sounds switch not found")
            self.assertTrue(window.winfo_exists())
            self.assertIsNone(panel._bloat_report_queue)
            self.assertIn(path, panel._bloat_archive_queue)

    def test_workspace_favorites_and_unverified_outcomes_propagate(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        favorite = os.path.join(self.temp_dir.name, "favorite.wav")
        uncertain = os.path.join(self.temp_dir.name, "uncertain.wav")
        first = {"path": favorite, "similar_group": "group", "evidence": "possible"}
        second = {"path": uncertain, "similar_group": "group", "evidence": "possible"}
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = (first, second)
        panel._bloat_archive_queue = {favorite: first, uncertain: second}
        panel._activate_bloat_workspace_scope("clutter")
        panel._bloat_review_candidates = (dict(first), dict(second))
        panel._update_inactive_bloat_favorites([favorite])
        panel._flag_bloat_unverified_paths([uncertain])
        saved = panel._bloat_workspace_states["duplicates"]
        self.assertNotIn(favorite, saved["_bloat_archive_queue"])
        self.assertIn(uncertain, saved["_bloat_archive_queue"])
        self.assertIn("favorite", saved["_bloat_review_candidates"][0]["tags"])
        self.assertTrue(saved["_bloat_review_candidates"][1]["verification_pending"])
        self.assertTrue(panel._bloat_review_candidates[1]["verification_pending"])

    def test_workspace_failed_or_stopped_other_check_preserves_review(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        path = os.path.join(self.temp_dir.name, "marked.wav")
        candidate = {"path": path}
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_archive_queue = {path: candidate}
        for error in (sorter_engine.BloatAnalysisCancelled(), RuntimeError("check failed")):
            with self.subTest(error=type(error).__name__), \
                    mock.patch("tab_organize.messagebox.showerror") as showerror:
                panel._bloat_report_queue = queue.Queue()
                panel._bloat_report_queue.put(("result", None, error))
                panel._bloat_report_scope = "duplicates"
                panel._finish_bloat_report()
                self.assertEqual("clutter", panel._bloat_review_scope)
                self.assertEqual((candidate,), panel._bloat_review_candidates)
                self.assertIn(path, panel._bloat_archive_queue)
                self.assertEqual(not isinstance(error, sorter_engine.BloatAnalysisCancelled),
                                 showerror.called)

    def test_favoriting_duplicate_keeps_it_as_protected_comparison(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        candidates = []
        for name in ("first.wav", "second.wav"):
            path = os.path.join(self.temp_dir.name, name)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, self.temp_dir.name, "test", 0.3, [])
            stat = os.stat(path)
            candidates.append({"path": path, "reason": "review", "size": stat.st_size,
                               "modified_ns": stat.st_mtime_ns, "evidence": "possible",
                               "similar_group": "Similar group"})
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(candidates)
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch("audio_duration.scan_durations", return_value={}), \
                mock.patch("tab_organize.ask_confirm", return_value=True):
            panel.open_bloat_review()
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            stack, tree, review = [window], None, None
            while stack:
                widget = stack.pop()
                if isinstance(widget, ttk.Treeview):
                    tree = widget
                if isinstance(widget, tk.Button) and widget.cget("text") == "Review choices…":
                    review = widget
                stack.extend(widget.winfo_children())
            self.assertIsNotNone(tree)
            self.assertIsNotNone(review)
            group = tree.get_children()[0]
            row = tree.get_children(group)[0]
            tree.selection_set(row)
            root.update()
            self.invoke_sound_action(window, "Mark Favorite")
            self.invoke_review_action(review, "Add Favorites…")
            deadline = time.monotonic() + 5
            while panel._bloat_favorite_queue and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(panel._bloat_favorite_queue)
            self.assertEqual(2, len(panel._bloat_review_candidates))
            self.assertIn("favorite", panel._bloat_review_candidates[0].get("tags", ()))
            self.assertFalse(panel._bloat_archive_queue)

    def test_rule_builder_hides_pattern_until_advanced_without_changing_saved_rule(self):
        root = self.create_root()
        tab_matrix.launch_interactive_rule_builder(root)
        window = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        pending, widgets = [window], []
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        pattern = next(w for w in widgets if isinstance(w, tk.Label)
                       and w.cget("text") == "Matching pattern:")
        advanced = next(w for w in widgets if isinstance(w, tk.Checkbutton)
                        and w.cget("text") == "Advanced: use a custom matching pattern")
        self.assertFalse(pattern.winfo_manager())
        advanced.invoke()
        self.assertTrue(pattern.winfo_manager())
        advanced.invoke()
        self.assertFalse(pattern.winfo_manager())
        word_label = next(w for w in widgets if isinstance(w, tk.Label)
                          and w.cget("text") == "When file name contains the word:")
        word_entry = word_label.master.grid_slaves(row=0, column=1)[0]
        word_entry.insert(0, "kick")
        word_entry.focus_force()
        root.update()
        word_entry.event_generate("<KeyRelease>", keysym="k")
        root.update()
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=True) as confirm, \
                mock.patch.object(sorter_engine, "plan_rule_placement", return_value=None), \
                mock.patch.object(sorter_engine, "add_rule_with_smart_priority",
                                  return_value={"position": 1, "total": 1, "above": False}) as save, \
                mock.patch.object(tab_matrix, "_status_label_ref", None), \
                mock.patch.object(tab_matrix, "refresh_matrix_data"):
            next(w for w in widgets if isinstance(w, tk.Button)
                 and w.cget("text") == "Save rule").invoke()
        save.assert_called_once_with(r"\bkick(s)?\b", "Kicks")
        self.assertIn("containing the word 'kick'", confirm.call_args.args[2])

    def test_bloat_dialog_styles_follow_shared_palette_without_global_changes(self):
        root = self.create_root()
        root.withdraw()
        style = ttk.Style(root)
        default_label_background = style.lookup("TLabel", "background")
        default_button_background = style.lookup("TButton", "background")

        _configure_bloat_dialog_styles(root)

        self.assertEqual(
            gui_theme.THEME["bg_dark"],
            style.lookup("Bloat.TFrame", "background"),
        )
        self.assertEqual(
            gui_theme.THEME["fg_light"],
            style.lookup("Bloat.TLabel", "foreground"),
        )
        self.assertEqual(
            gui_theme.THEME["bg_panel"],
            style.lookup("Bloat.TButton", "background"),
        )
        self.assertEqual(
            gui_theme.THEME["fg_light"],
            style.lookup("Bloat.TButton", "foreground", ("active",)),
        )
        self.assertEqual(
            gui_theme.THEME["tag_enabled"],
            style.lookup("Bloat.TEntry", "bordercolor", ("focus",)),
        )
        self.assertEqual(
            gui_theme.THEME["bg_field"],
            style.lookup("Bloat.TEntry", "fieldbackground"),
        )
        ttk.Scrollbar(root, orient="vertical", style="Bloat.TScrollbar")
        self.assertTrue(style.layout("Bloat.TScrollbar"))
        self.assertEqual(default_label_background, style.lookup("TLabel", "background"))
        self.assertEqual(default_button_background, style.lookup("TButton", "background"))

    def test_bloat_hub_offers_report_and_resume(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        panel._bloat_review_candidates = ({"path": "example.wav"},)
        panel._bloat_report_available = True
        with mock.patch.object(panel, "open_bloat_report") as report, \
                mock.patch.object(panel, "open_bloat_review") as review, \
                mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.temp_dir.name), \
                mock.patch.object(sorter_engine, "list_saved_bloat_review_decisions",
                                  return_value={"decisions": [], "truncated": False}):
            panel.open_bloat_hub()
            window = panel._bloat_hub
            window.geometry("520x300")
            root.update()
            time.sleep(0.08)
            root.update()
            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)
            buttons = {w.cget("text"): w for w in descendants(window)
                       if isinstance(w, tk.Button)
                       and (w.cget("text") != "Close" or w.winfo_ismapped())}
            self.assertNotIn("More options ▾", buttons)
            self.assertNotIn("Review earlier decisions…", buttons)
            self.assertNotIn("Find favorites…", buttons)
            self.assertEqual("Check clutter", window.title())
            self.assertFalse(any(isinstance(w, ttk.Notebook) for w in descendants(window)))
            self.assertFalse(any(isinstance(w, tk.Menubutton) for w in descendants(window)))
            for label in ("Find sounds to keep…", "Resume Favorites review…"):
                self.assertNotIn(label, buttons)
            for label in ("Review priorities…", "Check clutter", "Resume clutter report review…", "Close"):
                self.assertTrue(buttons[label].winfo_ismapped(), label)
            self.assertNotIn("Point these out", buttons)
            self.assertNotIn("Words from clutter you moved…", buttons)
            buttons["Resume clutter report review…"].invoke()
            review.assert_called_once()
            buttons["Check clutter"].invoke()
            report.assert_called_once()
            self.assertTrue(window.winfo_exists())
            report.side_effect = lambda: setattr(panel, "_bloat_report_queue", object())
            buttons["Check clutter"].invoke()
            self.assertFalse(window.winfo_exists())
            panel._bloat_report_queue = None

    def test_bloat_hub_updates_when_report_finishes_while_it_is_open(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        panel._bloat_report_queue = queue.Queue()
        panel.bloat_review_enabled.set(False)
        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", ""):
            panel.open_bloat_hub()
        window = panel._bloat_hub
        panel._bloat_review_candidates = ({"path": "example.wav"},)
        panel._bloat_report_available = True
        panel._bloat_kick_snare_matches = (("first.wav", "second.wav"),)
        panel._bloat_report_queue = None
        panel.bloat_review_enabled.set(True)
        root.update()
        buttons = []
        pending = [window]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and widget.winfo_ismapped():
                buttons.append(widget)
        self.assertIn("Resume clutter report review…", [w.cget("text") for w in buttons])
        self.assertNotIn("Review similar kicks & snares (1 pair)…",
                      [w.cget("text") for w in buttons])
        panel._bloat_review_scope = "duplicates"
        window._refresh_report_actions()
        self.assertTrue(any(widget.cget("text") == "Resume duplicate review…" for widget in buttons))
        self.assertTrue(all(w.cget("state") == "normal" for w in buttons))
        window.destroy()

    def test_bloat_hub_offers_legacy_recovery_only_when_needed(self):
        for outcome in ({"decisions": [{"decision": "keep"}]}, OSError("index unavailable")):
            with self.subTest(outcome=outcome):
                root = self.create_root()
                scaling = root.tk.call("tk", "scaling")
                self.addCleanup(root.tk.call, "tk", "scaling", scaling)
                root.tk.call("tk", "scaling", 2.0)
                panel = OrganizeTab(root, None)
                options = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
                with mock.patch.object(sorter_engine, "list_saved_bloat_review_decisions", **options) as check, \
                        mock.patch.object(panel, "open_saved_bloat_decisions") as open_saved:
                    panel.open_bloat_hub()
                    window = panel._bloat_hub
                    window.geometry("520x300")

                    def descendants(widget):
                        for child in widget.winfo_children():
                            yield child
                            yield from descendants(child)

                    deadline = time.monotonic() + 5
                    button = None
                    while button is None and time.monotonic() < deadline:
                        root.update()
                        button = next((
                            item for item in descendants(window)
                            if isinstance(item, tk.Button)
                            and item.cget("text") == "Review earlier decisions…"
                        ), None)
                        time.sleep(0.01)
                    self.assertIsNotNone(button)
                    self.assertTrue(button.winfo_ismapped())
                    self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                    self.assertLessEqual(
                        button.winfo_rootx() + button.winfo_width(),
                        window.winfo_rootx() + window.winfo_width(),
                    )
                    if isinstance(outcome, Exception):
                        self.assertTrue(any(
                            isinstance(item, tk.Label) and "index unavailable" in item.cget("text")
                            for item in descendants(window)
                        ))
                    button.invoke()
                    open_saved.assert_called_once_with(on_close=mock.ANY)
                    check.side_effect = None
                    check.return_value = {"decisions": []}
                    open_saved.call_args.kwargs["on_close"]()
                    deadline = time.monotonic() + 5
                    while button.winfo_exists() and time.monotonic() < deadline:
                        root.update()
                        time.sleep(0.01)
                    self.assertFalse(button.winfo_exists())
                    window.destroy()

    def test_bloat_hub_primary_actions_fit_minimum_window_at_multiple_scales(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        panel = OrganizeTab(root, None)
        panel._bloat_review_candidates = ({"path": "example.wav"},)
        panel._bloat_report_available = True
        patches = (mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.temp_dir.name),)
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                panel.open_bloat_hub()
                window = panel._bloat_hub
                window.geometry("520x300")
                root.update()
                pending, buttons = [window], {}
                while pending:
                    widget = pending.pop()
                    pending.extend(widget.winfo_children())
                    if isinstance(widget, tk.Button) and widget.winfo_ismapped():
                        buttons[widget.cget("text")] = widget
                for label in ("Review priorities…", "Check clutter", "Resume clutter report review…", "Close"):
                    button = buttons[label]
                    self.assertTrue(button.winfo_ismapped(), label)
                    self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(), label)
                    self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                         window.winfo_rootx() + window.winfo_width(), label)
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                         window.winfo_rooty() + window.winfo_height(), label)
                window.destroy()

    def test_review_filter_enter_applies_immediately_without_window_actions(self):
        root = self.create_root()
        candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"sound-{index:03}.wav"),
             "reason": "review", "size": 1, "modified_ns": 1,
             "similar_group": f"Near group {index // 2}", "evidence": "possible"}
            for index in range(620)
        )
        for scope in ("clutter", "duplicates"):
            for key in ("Return", "KP_Enter"):
                with self.subTest(scope=scope, key=key), \
                        mock.patch("audio_duration.scan_durations", return_value={}), \
                        mock.patch("tab_organize.AudioPreview"):
                    panel = ttk.Frame(root)
                    panel._bloat_review_scope = scope
                    panel._bloat_review_candidates = candidates
                    panel._bloat_candidate_paths = ()
                    panel._bloat_candidate_identities = {}
                    OrganizeTab.open_bloat_review(panel)
                    root.update()
                    window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))

                    def descendants(widget):
                        for child in widget.winfo_children():
                            yield child
                            yield from descendants(child)

                    widgets = list(descendants(window))
                    tree = next(child for child in widgets if isinstance(child, ttk.Treeview))
                    entry = next(child for child in widgets if isinstance(child, tk.Entry)
                                 and not isinstance(child, ttk.Combobox)
                                 and isinstance(child.master, tk.Frame))
                    buttons = {child.cget("text"): child for child in widgets if isinstance(child, tk.Button)}
                    if scope == "duplicates":
                        tree.item(tree.get_children()[0], open=True)
                        first = tree.get_children(tree.get_children()[0])[0]
                    else:
                        first = tree.get_children()[0]
                    marked = tree.set(first, "path")
                    tree.selection_set(first)
                    self.invoke_sound_action(window, "Mark for quarantine")
                    fallback = mock.Mock()
                    window.bind(f"<{key}>", fallback)
                    entry.focus_force()
                    root.update()
                    entry.insert(0, "sound-619")
                    if key == "KP_Enter" and os.name == "nt":
                        # Windows Tk maps the physical keypad Enter to Return.
                        binding = entry.bind("<KP_Enter>")
                        self.assertTrue(binding)
                        command = binding.split("[", 1)[1].split()[0]
                        self.assertEqual("break", entry.tk.call(command, "keypad Enter"))
                    else:
                        entry.event_generate(f"<{key}>", when="now")
                    rows = (tuple(row for group in tree.get_children() for row in tree.get_children(group))
                            if scope == "duplicates" else tree.get_children())
                    self.assertEqual(["sound-619.wav"], [tree.set(row, "filename") for row in rows])
                    self.assertIs(entry, root.focus_get())
                    self.assertEqual({marked}, set(panel._bloat_archive_queue))
                    fallback.assert_not_called()
                    pending = [
                        timer for timer in root.tk.splitlist(root.tk.call("after", "info"))
                        if "apply_search" in str(root.tk.call("after", "info", timer))
                    ]
                    self.assertEqual([], pending)
                    window.destroy()

    def test_bloat_review_keyboard_selects_and_checks_without_archiving(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        path = os.path.join(self.temp_dir.name, "first.wav")
        panel._bloat_review_candidates = ({
            "path": path, "reason": "Review hint", "size": 10,
            "modified_ns": 100, "decision": None,
        },)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel.open_bloat_cleanup = mock.Mock()
        root.update()
        root.focus_force()
        root.update()
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(widget for widget in panel.winfo_children() if isinstance(widget, tk.Toplevel))
        tree = root.focus_get()
        self.assertIsInstance(tree, ttk.Treeview)
        self.assertEqual((), tree.selection())
        tree.event_generate("<Down>")
        root.update()
        self.assertEqual(("0",), tree.selection())
        self.assertFalse(panel.__dict__.get("_bloat_archive_queue"))
        tree.event_generate("<space>")
        root.update()
        self.assertEqual({path}, set(panel._bloat_archive_queue))
        tree.event_generate("<Tab>")
        root.update()
        self.assertEqual("Play sound", root.focus_get().cget("text"))
        archive = next(
            widget for frame in window.winfo_children() for widget in frame.winfo_children()
            if isinstance(widget, tk.Button) and widget.cget("text") == "Review choices…"
        )
        self.invoke_review_action(archive, "Review quarantine…")
        tree.focus_set()
        tree.event_generate("<space>")
        root.update()
        self.assertEqual({path}, set(panel._bloat_archive_queue))
        panel.open_bloat_cleanup.assert_called_once()
        window.destroy()

    def test_confirmation_starts_on_cancel_and_tabs_in_visible_order(self):
        root = self.create_root()
        root.update()
        root.focus_force()
        root.update()
        observed = []

        def inspect_dialog():
            dialog = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
            root.update()
            observed.append(root.focus_get().cget("text"))
            root.focus_get().event_generate("<Tab>")
            root.update()
            observed.append(root.focus_get().cget("text"))
            root.focus_get().event_generate("<Shift-Tab>")
            root.update()
            observed.append(root.focus_get().cget("text"))
            root.focus_get().invoke()

        root.after(100, inspect_dialog)
        result = tab_matrix.ask_confirm(root, "Confirm", "Check this change.", yes_text="Apply")
        self.assertFalse(result)
        self.assertEqual(["Cancel", "Apply", "Cancel"], observed)

    def test_bloat_review_archives_checked_items_and_retains_failed_items(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        root.tk.call("tk", "scaling", 2.0)
        panel = ttk.Frame(root)
        first = {
            "path": os.path.join(self.temp_dir.name, "first.wav"),
            "reason": "Low confidence",
            "size": 10,
            "modified_ns": 100,
            "decision": None,
        }
        selected = {
            "path": os.path.join(self.temp_dir.name, "selected.wav"),
            "reason": "Possible format match",
            "size": 20,
            "modified_ns": 200,
            "decision": None,
        }
        later = {
            "path": os.path.join(self.temp_dir.name, "later.wav"),
            "reason": "Similar length",
            "size": 30,
            "modified_ns": 300,
            "decision": None,
        }
        panel._bloat_review_candidates = (first, selected, later)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._remove_bloat_moved_paths = (
            lambda paths: OrganizeTab._remove_bloat_moved_paths(panel, paths)
        )
        panel.open_bloat_cleanup = mock.Mock()

        OrganizeTab.open_bloat_review(panel)
        root.update_idletasks()
        window = next(
            widget for widget in panel.winfo_children()
            if isinstance(widget, tk.Toplevel)
        )
        window.geometry("640x400")
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(
            widget for widget in widgets
            if isinstance(widget, ttk.Treeview)
        )
        self.assertEqual("extended", str(tree.cget("selectmode")))
        tree.selection_set("1", "2")
        archive = next(
            widget for widget in widgets
            if widget.winfo_class() == "Button"
            and widget.cget("text") == "Review choices…"
        )
        self.assertEqual("disabled", archive.cget("state"))
        self.invoke_sound_action(window, "Mark for quarantine")
        self.assertEqual("normal", archive.cget("state"))
        tree.selection_set("0")

        self.invoke_review_action(archive, "Review quarantine…")

        self.assertEqual(
            (selected["path"], later["path"]),
            panel._bloat_candidate_paths,
        )
        self.assertEqual(
            {
                selected["path"]: (20, 200),
                later["path"]: (30, 300),
            },
            panel._bloat_candidate_identities,
        )
        panel.open_bloat_cleanup.assert_called_once()
        self.assertTrue(window.winfo_exists())
        self.assertEqual("none", str(tree.cget("selectmode")))
        on_complete = panel.open_bloat_cleanup.call_args.kwargs["on_complete"]
        on_complete(
            (selected["path"],),
            "Moved 1 sound to the archive folder.",
        )
        self.assertEqual("extended", str(tree.cget("selectmode")))
        self.assertEqual(
            (first, later),
            panel._bloat_review_candidates,
        )
        self.assertEqual(["0", "1"], list(tree.get_children()))
        self.assertEqual("[x]", tree.set("1", "checked"))
        self.assertTrue(window.winfo_exists())
        self.assertFalse(any(isinstance(widget, tk.Button) and widget.cget("text") == "Review moved words…"
                             for widget in widgets))

        self.invoke_review_action(archive, "Review quarantine…")
        self.assertEqual((later["path"],), panel._bloat_candidate_paths)
        panel.open_bloat_cleanup.assert_called_with(
            on_complete=mock.ANY,
            dialog_parent=window,
            on_status=mock.ANY,
            favorite_paths=(), on_favorited=mock.ANY,
        )
        panel.open_bloat_cleanup.call_args.kwargs["on_complete"](
            (later["path"],), "Moved 1 sound to the archive folder."
        )
        self.assertEqual((first,), panel._bloat_review_candidates)
        self.assertEqual(["0"], list(tree.get_children()))
        self.assertTrue(window.winfo_exists())

    def test_bloat_cleanup_returns_moved_paths_to_open_review(self):
        panel = mock.MagicMock()
        moved_path = os.path.join(self.temp_dir.name, "moved.wav")
        callback = mock.Mock()
        panel._bloat_cleanup_queue.get_nowait.return_value = (
            {
                "moved": 1,
                "moved_paths": [moved_path],
                "skipped": 0,
                "errors": [],
                "log_path": "move-log.jsonl",
            },
            None,
        )
        panel._bloat_cleanup_callback = callback
        panel._finish_bloat_cleanup_callback = (
            lambda moved_paths=(), status_message="":
            OrganizeTab._finish_bloat_cleanup_callback(
                panel, moved_paths, status_message,
            )
        )

        with mock.patch("tab_organize.show_notice") as show_notice:
            OrganizeTab._finish_bloat_cleanup(panel)

        callback.assert_called_once_with(
            (moved_path,), "Moved 1 sound(s) to the quarantine folder. "
            "To undo, use History / Recovery on the top bar."
        )
        show_notice.assert_not_called()
        self.assertIsNone(panel._bloat_cleanup_callback)

    def test_verified_quarantine_updates_all_open_reviews_even_with_an_expired_callback(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        first = {"path": os.path.join(self.temp_dir.name, "moved.wav"), "reason": "Review",
                 "size": 10, "modified_ns": 100, "decision": None}
        failed = {"path": os.path.join(self.temp_dir.name, "failed.wav"), "reason": "Review",
                  "size": 10, "modified_ns": 100, "decision": None}
        with open(failed["path"], "wb") as sound:
            sound.write(b"x" * failed["size"])
        panel._bloat_review_candidates = (first, failed)
        panel._bloat_archive_queue = {item["path"]: item for item in (first, failed)}
        panel.open_bloat_review()
        panel.open_bloat_review()
        root.update()
        windows = [w for w in panel.winfo_children() if isinstance(w, tk.Toplevel)]
        trees = []
        for window in windows:
            pending = [window]
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, ttk.Treeview):
                    trees.append(widget)
        panel._bloat_cleanup_callback = lambda _paths, _message: None
        panel._bloat_cleanup_queue = queue.Queue()
        panel._bloat_cleanup_queue.put(({
            "moved": 1, "moved_paths": [first["path"]], "skipped": 1,
            "errors": ["The other sound could not be moved"], "log_path": None,
            "cancelled": True,
        }, None))
        with mock.patch("tab_organize.show_notice"):
            panel._finish_bloat_cleanup()
        root.update()
        self.assertEqual((failed,), panel._bloat_review_candidates)
        self.assertEqual({failed["path"]}, set(panel._bloat_archive_queue))
        self.assertEqual(2, len(trees))
        self.assertTrue(all(len(tree.get_children()) == 1 for tree in trees))
        self.assertIn("stopped", panel.bloat_status_var.get().lower())

    def test_review_refresh_removes_confirmed_missing_paths_but_keeps_unverified_choices(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        missing = os.path.join(self.temp_dir.name, "missing.wav")
        unknown = os.path.join(self.temp_dir.name, "unknown.wav")
        items = tuple({"path": path, "reason": "Review", "size": 10,
                       "modified_ns": 100, "decision": None} for path in (missing, unknown))
        panel._bloat_review_candidates = items
        panel._bloat_archive_queue = {item["path"]: item for item in items}
        panel.open_bloat_review()
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
        pending = [window]
        buttons = []
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button):
                buttons.append(widget)
        refresh = next(button for button in buttons if button.cget("text") == "Refresh results")
        original_stat = os.stat

        def inspect(path, *args, **kwargs):
            if os.fspath(path) == unknown:
                raise PermissionError("Cannot verify this sound")
            return original_stat(path, *args, **kwargs)

        with mock.patch("tab_organize.os.stat", side_effect=inspect), \
                mock.patch("tab_organize.show_notice") as notice:
            refresh.invoke()
            deadline = time.monotonic() + 5
            while len(panel._bloat_review_candidates) == 2:
                self.assertLess(time.monotonic(), deadline)
                root.update()
                time.sleep(0.01)
            notice.assert_called_once()
        self.assertEqual((items[1],), panel._bloat_review_candidates)
        self.assertEqual({unknown}, set(panel._bloat_archive_queue))

    def test_review_refresh_starts_stops_and_reports_failure_without_losing_choices(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        paths = tuple(os.path.join(self.temp_dir.name, name) for name in ("gone.wav", "keep.wav"))
        items = tuple({"path": path, "reason": "Review", "size": 10,
                       "modified_ns": 100} for path in paths)
        panel._bloat_review_candidates = items
        panel._bloat_archive_queue = {paths[0]: items[0]}
        panel._bloat_favorite_queue = {paths[1]: items[1]}
        panel.open_bloat_review()
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
        widgets = []
        pending = [window]
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        refresh = next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Refresh results")
        status = next(w for w in window.winfo_children()
                      if isinstance(w, tk.Label) and str(w.cget("textvariable")))
        started = threading.Event()

        def wait_for(predicate):
            deadline = time.monotonic() + 4
            while not predicate() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(predicate())
            root.update()

        def check(_items, cancel):
            started.set()
            if not cancel.wait(3):
                raise RuntimeError("The refresh was not stopped.")
            return [paths[0]], []

        with mock.patch.object(panel, "_check_bloat_presence", side_effect=check):
            refresh.invoke()
            self.assertEqual("Stop refresh", refresh.cget("text"))
            root.update()
            self.assertTrue(any(isinstance(w, ttk.Progressbar) and w.winfo_ismapped()
                                for w in refresh.master.winfo_children()))
            wait_for(started.is_set)
            refresh.invoke()
            self.assertIn("Stopping", window.getvar(status.cget("textvariable")))
            wait_for(lambda: refresh.cget("text") == "Refresh results")
        self.assertEqual((items[1],), panel._bloat_review_candidates)
        self.assertEqual({paths[1]}, set(panel._bloat_favorite_queue))
        self.assertIn("Some sounds may not have been checked", window.getvar(status.cget("textvariable")))
        with mock.patch.object(panel, "_check_bloat_presence", side_effect=OSError("cannot refresh")):
            refresh.invoke()
            wait_for(lambda: refresh.cget("text") == "Refresh results")
        self.assertIn("existing results were kept: cannot refresh", window.getvar(status.cget("textvariable")))
        self.assertEqual("normal", refresh.cget("state"))
        self.assertEqual((items[1],), panel._bloat_review_candidates)
        self.assertEqual({paths[1]}, set(panel._bloat_favorite_queue))

    def test_library_change_reconciles_closed_reviews_without_losing_unverified_choices(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        paths = [os.path.join(self.temp_dir.name, name) for name in
                 ("present.wav", "denied.wav", "missing.wav", "recovery.wav")]
        for path in paths[:2]:
            with open(path, "wb") as handle:
                handle.write(b"fixture")
        items = tuple({"path": path, "reason": "Review", "size": 7,
                       "modified_ns": 100, "decision": None} for path in paths)
        items[-1]["verification_pending"] = True
        panel._bloat_review_candidates = items
        panel._bloat_archive_queue.update({item["path"]: item for item in items})
        original_stat = os.stat

        def inspect(path, *args, **kwargs):
            if os.fspath(path) == paths[1]:
                raise PermissionError("Cannot verify this sound")
            return original_stat(path, *args, **kwargs)

        root.update()
        with mock.patch("tab_organize.os.stat", side_effect=inspect), \
                mock.patch("tab_organize.show_notice") as notice:
            root.event_generate("<<LibraryChanged>>", when="tail")
            deadline = time.monotonic() + 5
            while len(panel._bloat_review_candidates) == 4:
                self.assertLess(time.monotonic(), deadline)
                root.update()
                time.sleep(0.01)
            notice.assert_called_once()
        self.assertEqual({paths[0], paths[1], paths[3]},
                         {item["path"] for item in panel._bloat_review_candidates})
        self.assertEqual({paths[0], paths[1], paths[3]}, set(panel._bloat_archive_queue))

    def test_new_report_keeps_pending_choices_and_unverifiable_rows_in_shared_queues(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        items = tuple({"path": os.path.join(self.temp_dir.name, name), "reason": "Review",
                       "size": 7, "modified_ns": 100, "decision": None}
                      for name in ("present.wav", "denied.wav", "missing.wav"))
        panel._bloat_review_scope = "clutter"
        panel._bloat_review_candidates = items
        panel._bloat_archive_queue.update({item["path"]: item for item in items})
        shared_queue = panel._bloat_archive_queue
        report = sorter_engine.analyze_bloat_candidates(
            self.temp_dir.name, scan_audio=False, scan_duplicates=False, review_scope="clutter",
        )
        report["review_candidates"] = [dict(items[0], reason="A current clutter clue")]
        report["unreadable"] = [
            {"path": items[1]["path"], "reason": "Permission denied", "missing": False},
            {"path": items[2]["path"], "reason": "Missing", "missing": True},
        ]
        panel._bloat_report_queue = queue.Queue()
        panel._bloat_report_queue.put(("result", report, None))
        with mock.patch.object(panel, "open_bloat_review"):
            panel._finish_bloat_report()
        self.assertIs(shared_queue, panel._bloat_archive_queue)
        self.assertEqual({items[0]["path"], items[1]["path"]}, set(shared_queue))
        self.assertEqual({items[0]["path"], items[1]["path"]},
                         {item["path"] for item in panel._bloat_review_candidates})
        self.assertTrue(panel._bloat_review_candidates[-1]["verification_pending"])

    def test_bloat_cleanup_progress_is_visible_and_cancellable(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        panel.pack(fill="both", expand=True)
        cancel_event = threading.Event()
        panel._bloat_cleanup_cancel_event = cancel_event
        panel._bloat_cleanup_progress_queue = queue.Queue()
        panel._bloat_cleanup_progress_queue.put(
            JobProgress("Archive cleanup", "Moving approved sounds", 1, 2,
                        "sounds", "kick.wav")
        )
        panel._bloat_cleanup_status_callback = mock.Mock()
        panel._open_bloat_cleanup_progress(
            root, "Moving approved sounds", cancel_event,
        )
        self.addCleanup(panel._close_bloat_cleanup_progress)
        panel._bloat_cleanup_progress_window.geometry("400x170")
        root.update()
        self.assertEqual("indeterminate", str(panel._bloat_cleanup_progress_bar.cget("mode")))

        panel._poll_bloat_cleanup_progress()
        root.update_idletasks()
        self.assertEqual(
            2, float(panel._bloat_cleanup_progress_bar.cget("maximum")),
        )
        self.assertEqual(
            1, float(panel._bloat_cleanup_progress_bar.cget("value")),
        )
        self.assertIn("1 of 2 sounds", panel._bloat_cleanup_progress_status.get())
        window = panel._bloat_cleanup_progress_window
        for widget in (panel._bloat_cleanup_progress_bar, panel._bloat_cleanup_progress_cancel):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(
                widget.winfo_rootx() + widget.winfo_width(),
                window.winfo_rootx() + window.winfo_width(),
            )
            self.assertLessEqual(
                widget.winfo_rooty() + widget.winfo_height(),
                window.winfo_rooty() + window.winfo_height(),
            )

        panel._bloat_cleanup_progress_cancel.invoke()
        self.assertTrue(cancel_event.is_set())
        self.assertEqual(
            "disabled", str(panel._bloat_cleanup_progress_cancel.cget("state")),
        )
        self.assertIn(
            "Stopping after the current sound",
            panel._bloat_cleanup_progress_status.get(),
        )
        panel._bloat_cleanup_progress_queue = None

    def test_bloat_cleanup_uses_one_parent_and_keeps_protected_categories(self):
        panel = mock.MagicMock()
        selected_path = os.path.join(self.temp_dir.name, "selected.wav")
        destination = os.path.join(self.temp_dir.name, "Cold Storage")
        dialog_parent = mock.Mock()
        lease = mock.Mock()
        panel._bloat_cleanup_queue = None
        panel._bloat_candidate_paths = (selected_path,)
        panel._bloat_candidate_identities = {}
        plan = {"entries": [], "skipped": []}

        with mock.patch.object(
            sorter_engine, "BLOAT_COLD_STORAGE_PATH", "",
        ), mock.patch(
            "tab_organize.filedialog.askdirectory", return_value=destination,
        ) as choose_folder, mock.patch(
            "tab_organize.sorter_engine.set_bloat_cold_storage_path",
        ) as remember_folder, mock.patch(
            "tab_organize.gui_theme.claim_library_job", return_value=lease,
        ), mock.patch(
            "tab_organize.sorter_engine.plan_bloat_cleanup", return_value=plan,
        ) as make_plan, mock.patch(
            "tab_organize.threading.Thread",
        ) as thread_type, mock.patch(
            "tab_organize.ask_confirm",
        ) as confirm:
            thread_type.return_value.start.side_effect = lambda: (
                thread_type.call_args.kwargs["target"]()
            )
            started = OrganizeTab.open_bloat_cleanup(
                panel, dialog_parent=dialog_parent,
            )

        self.assertTrue(started)
        choose_folder.assert_called_once_with(
            parent=dialog_parent, title="Choose a quarantine folder",
        )
        remember_folder.assert_called_once_with(destination)
        confirm.assert_not_called()
        make_plan.assert_called_once_with(
            (selected_path,), destination,
            library_root=gui_theme.USER_LIBRARY_PATH,
            include_favorites=False, include_live_tagged=False,
            expected_identities={},
            duplicate_keepers=mock.ANY,
            progress_callback=mock.ANY,
            cancel_event=mock.ANY,
        )
        lease.release.assert_called_once_with()

    def test_quarantine_reuses_one_window_for_tags_preview_and_moves(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        destination = os.path.join(self.temp_dir.name, "Quarantine")
        ordinary = os.path.join(self.temp_dir.name, "ordinary.wav")
        tagged = os.path.join(self.temp_dir.name, "tagged.wav")
        plan = {
            "library_root": self.temp_dir.name, "cold_storage": destination,
            "entries": [{"source": ordinary}],
            "skipped": [{"source": tagged, "reason": "Protected: manual Live tags"}],
        }
        panel._bloat_cleanup_dialog_parent = root
        panel._bloat_cleanup_destination = destination
        panel._bloat_candidate_identities = {}
        panel._bloat_cleanup_callback = mock.Mock()
        completed = panel._bloat_cleanup_callback
        panel._open_bloat_cleanup_progress(root, "Preparing quarantine preview", threading.Event())
        window = panel._bloat_cleanup_workflow_window
        panel._close_bloat_cleanup_progress(keep_window=True)
        panel._review_bloat_live_tagged_items(plan)
        stages = []
        failures = []

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def inspect_and_approve():
            try:
                self.assertIs(window, panel._bloat_cleanup_workflow_window)
                self.assertEqual([window], [
                    child for child in root.winfo_children() if isinstance(child, tk.Toplevel)
                ])
                move.assert_not_called()
                text = next(widget for widget in descendants(window) if isinstance(widget, tk.Text))
                self.assertIn("Ready to move 2", text.get("1.0", "end"))
                stages.append("preview")
                next(widget for widget in descendants(window)
                     if isinstance(widget, tk.Button)
                     and widget.cget("text") == "Move to quarantine").invoke()
            except Exception as error:
                failures.append(error)
                window.destroy()

        def move_approved(combined, **_kwargs):
            self.assertEqual([ordinary, tagged], [entry["source"] for entry in combined["entries"]])
            self.assertIs(window, panel._bloat_cleanup_workflow_window)
            self.assertEqual([window], [
                child for child in root.winfo_children() if isinstance(child, tk.Toplevel)
            ])
            stages.append("moving")
            return {"moved": 2, "moved_paths": (ordinary, tagged), "log_path": "", "errors": []}

        with mock.patch("tab_organize.gui_theme.claim_library_job", side_effect=lambda *_: mock.Mock()), \
                mock.patch("tab_organize.sorter_engine.plan_bloat_cleanup",
                           return_value={"entries": [{"source": tagged}], "skipped": []}) as recheck, \
                mock.patch("tab_organize.sorter_engine.apply_bloat_cleanup",
                           side_effect=move_approved) as move, \
                mock.patch("tab_organize.threading.Thread") as thread_type:
            thread_type.return_value.start.side_effect = lambda: thread_type.call_args.kwargs["target"]()
            tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
            tree.selection_set("0")
            next(widget for widget in descendants(window)
                 if widget.winfo_class() == "TButton"
                 and widget.cget("text") == "Include selected").invoke()
            self.assertIs(window, panel._bloat_cleanup_progress_window)
            move.assert_not_called()
            root.after(60, inspect_and_approve)
            deadline = time.monotonic() + 5
            while not completed.called and not failures and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
        if failures:
            raise failures[0]
        self.assertEqual(["preview", "moving"], stages)
        self.assertTrue(completed.called)
        self.assertFalse(window.winfo_exists())
        self.assertEqual((tagged,), recheck.call_args.args[0])
        self.assertTrue(recheck.call_args.kwargs["include_live_tagged"])

    def test_quarantine_cancel_after_tag_recheck_failure_keeps_choices(self):
        for error in (OSError("Cannot read sound"), sorter_engine.BloatCleanupCancelled()):
            with self.subTest(error=type(error).__name__):
                root = self.create_root()
                panel = OrganizeTab(root, None)
                path = os.path.join(self.temp_dir.name, "tagged.wav")
                panel._bloat_cleanup_dialog_parent = root
                panel._bloat_candidate_identities = {}
                panel._bloat_archive_queue = {path: {"path": path}}
                panel._bloat_cleanup_callback = mock.Mock()
                completed = panel._bloat_cleanup_callback
                panel._review_bloat_live_tagged_items({
                    "library_root": self.temp_dir.name, "cold_storage": self.temp_dir.name,
                    "entries": [], "skipped": [
                        {"source": path, "reason": "Protected: manual Live tags"},
                    ],
                })
                window = panel._bloat_cleanup_workflow_window
                pending = [window]
                widgets = []
                while pending:
                    widget = pending.pop()
                    widgets.append(widget)
                    pending.extend(widget.winfo_children())
                tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
                tree.selection_set("0")
                with mock.patch("tab_organize.gui_theme.claim_library_job", return_value=mock.Mock()), \
                        mock.patch("tab_organize.sorter_engine.plan_bloat_cleanup", side_effect=error), \
                        mock.patch("tab_organize.messagebox.showerror"), \
                        mock.patch("tab_organize.threading.Thread") as thread_type:
                    thread_type.return_value.start.side_effect = lambda: (
                        thread_type.call_args.kwargs["target"]()
                    )
                    next(widget for widget in widgets if widget.winfo_class() == "TButton"
                         and widget.cget("text") == "Include selected").invoke()
                    time.sleep(0.05)
                    root.update()
                self.assertIs(window, panel._bloat_cleanup_workflow_window)
                self.assertEqual("extended", str(tree.cget("selectmode")))
                window.tk.call(window.protocol("WM_DELETE_WINDOW"))
                self.assertTrue(completed.called)
                self.assertEqual({path}, set(panel._bloat_archive_queue))
                self.assertFalse(window.winfo_exists())

    def test_clutter_moves_reuse_folder_and_recheck_after_changing_it(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        sound = os.path.join(self.temp_dir.name, "sample.wav")
        with open(sound, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(sound, self.temp_dir.name, "test", 0.1, [])
        info = os.stat(sound)
        panel._bloat_candidate_paths = (sound,)
        panel._bloat_candidate_identities = {sound: (info.st_size, info.st_mtime_ns)}
        completed = mock.Mock()
        with (
            tempfile.TemporaryDirectory() as old_folder,
            tempfile.TemporaryDirectory() as new_folder,
            mock.patch.object(sorter_engine, "BLOAT_COLD_STORAGE_PATH", old_folder),
            mock.patch.object(sorter_engine, "MOVE_LOG_DIR", os.path.join(self.temp_dir.name, "logs")),
            mock.patch("tab_organize.filedialog.askdirectory", return_value=new_folder) as chooser,
            mock.patch("tab_organize.themed_dialog", side_effect=("folder", True)) as preview,
            mock.patch("tab_organize.gui_theme.claim_library_job", side_effect=lambda *_: mock.Mock()),
            mock.patch.object(sorter_engine, "plan_bloat_cleanup",
                              wraps=sorter_engine.plan_bloat_cleanup) as plan,
            mock.patch("tab_organize.messagebox.showerror") as errors,
        ):
            self.assertTrue(panel.open_bloat_cleanup(on_complete=completed, dialog_parent=root))
            chooser.assert_not_called()
            deadline = time.monotonic() + 10
            while not completed.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(completed.called)
            self.assertFalse(os.path.exists(sound))
            self.assertFalse(os.path.exists(os.path.join(old_folder, "sample.wav")))
            self.assertTrue(os.path.isfile(os.path.join(new_folder, "sample.wav")))
            self.assertEqual([old_folder, new_folder], [call.args[1] for call in plan.call_args_list])
            self.assertIn(old_folder, preview.call_args_list[0].args[2])
            self.assertIn(new_folder, preview.call_args_list[1].args[2])
            chooser.assert_called_once_with(
                parent=preview.call_args_list[0].kwargs["existing_window"],
                title="Choose a quarantine folder", initialdir=old_folder,
            )
            self.assertEqual((sound,), completed.call_args.args[0])
            errors.assert_not_called()

    def test_changing_clutter_folder_can_be_cancelled_without_losing_callback(self):
        panel = mock.Mock()
        panel._bloat_cleanup_favorite_paths = ()
        panel._bloat_cleanup_favorite_callback = None
        panel._bloat_cleanup_callback = mock.Mock()
        callback = panel._bloat_cleanup_callback
        panel.open_bloat_cleanup.return_value = False
        OrganizeTab._change_bloat_cleanup_folder(panel, panel.window)
        panel.open_bloat_cleanup.assert_called_once_with(
            on_complete=callback, dialog_parent=panel.window,
            on_status=panel._bloat_cleanup_status_callback, choose_folder=True,
            favorite_paths=(), on_favorited=None, paths=None,
        )
        self.assertIs(callback, panel._bloat_cleanup_callback)
        panel._finish_bloat_cleanup_callback.assert_called_once_with(
            (), "No sounds moved; selection is still available.",
        )

    def test_clutter_preview_cancel_never_starts_moves(self):
        panel = mock.Mock()
        panel._bloat_cleanup_favorite_paths = ()
        panel._bloat_cleanup_dialog_parent = panel.window
        panel._bloat_cleanup_destination = "archive"
        plan = {"entries": [{"source": "sample.wav"}], "skipped": []}
        with mock.patch("tab_organize.themed_dialog", return_value=None) as preview, \
                mock.patch("tab_organize.gui_theme.claim_library_job") as claim:
            OrganizeTab._confirm_bloat_cleanup_plan(panel, plan)
        claim.assert_not_called()
        self.assertIsNone(preview.call_args.kwargs["default"])
        panel._finish_bloat_cleanup_callback.assert_called_once_with(
            (), "No sounds moved; selection is still available.",
        )

    def test_clutter_preview_with_only_skips_can_choose_another_folder(self):
        panel = mock.Mock()
        panel._bloat_cleanup_favorite_paths = ()
        plan = {"entries": [], "skipped": [
            {"source": "sample.wav", "reason": "Destination folder is occupied by a file"},
        ]}
        with mock.patch("tab_organize.themed_dialog", return_value="folder") as preview, \
                mock.patch("tab_organize.gui_theme.claim_library_job") as claim:
            OrganizeTab._confirm_bloat_cleanup_plan(panel, plan)
        claim.assert_not_called()
        self.assertEqual([("Cancel", None), ("Change folder…", "folder")],
                         preview.call_args.args[3])
        self.assertIn("Destination folder is occupied by a file", preview.call_args.args[2])
        panel._change_bloat_cleanup_folder.assert_called_once_with(
            panel._bloat_cleanup_dialog_parent,
        )

    def test_library_cold_storage_excludes_protected_categories_without_prompts(self):
        panel = mock.MagicMock()
        selected_path = os.path.join(self.temp_dir.name, "selected.wav")
        destination = os.path.join(self.temp_dir.name, "Cold Storage")
        plan = {"entries": [{"source": selected_path}], "skipped": []}

        with mock.patch(
            "tab_tags.filedialog.askdirectory", return_value=destination,
        ), mock.patch(
            "tab_tags.sorter_engine.set_bloat_cold_storage_path",
        ) as remember_folder, mock.patch(
            "tab_tags.sorter_engine.plan_bloat_cleanup", return_value=plan,
        ) as make_plan, mock.patch(
            "tab_tags.ask_confirm", return_value=False,
        ) as confirm:
            panel._selected_paths.return_value = (selected_path,)
            TagsTab._open_bloat_cleanup(panel)

        make_plan.assert_called_once_with(
            (selected_path,), destination,
            library_root=gui_theme.USER_LIBRARY_PATH,
            include_favorites=False, include_live_tagged=False,
        )
        remember_folder.assert_called_once_with(destination)
        confirm.assert_called_once()
        self.assertEqual("Review quarantine preview", confirm.call_args.args[1])

    def test_library_archive_move_does_not_require_a_missing_toolbar_button(self):
        panel = mock.MagicMock()
        selected_path = os.path.join(self.temp_dir.name, "selected.wav")
        destination = os.path.join(self.temp_dir.name, "Archive")
        panel._selected_paths.return_value = (selected_path,)
        panel._selection_buttons = {
            "Select all matching": mock.Mock(),
            "Clear selection": mock.Mock(),
        }
        lease = mock.Mock()
        plan = {"entries": [{"source": selected_path}], "skipped": []}

        with (
            mock.patch(
                "tab_tags.filedialog.askdirectory", return_value=destination,
            ) as choose_folder,
            mock.patch("tab_tags.sorter_engine.set_bloat_cold_storage_path"),
            mock.patch("tab_tags.sorter_engine.plan_bloat_cleanup", return_value=plan),
            mock.patch("tab_tags.ask_confirm", return_value=True),
            mock.patch("tab_tags.gui_theme.claim_library_job", return_value=lease),
            mock.patch("tab_tags.gui_theme.start_background_job") as start_job,
        ):
            TagsTab._open_bloat_cleanup(panel)

        choose_folder.assert_called_once_with(
            parent=panel, title="Choose an archive folder",
        )
        start_job.assert_called_once_with(
            panel, mock.ANY, lease=lease, release_lease=True,
        )
        panel.after.assert_called_once()

    def test_bloat_live_tagged_batch_review_rechecks_only_selected_items(self):
        root = self.create_root()
        scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", scaling)
        root.tk.call("tk", "scaling", 2.0)
        panel = OrganizeTab(root, None)
        panel.pack(fill="both", expand=True)
        live_one = os.path.join(self.temp_dir.name, "live-one.wav")
        live_two = os.path.join(self.temp_dir.name, "live-two.wav")
        favorite_live = os.path.join(self.temp_dir.name, "favorite-live.wav")
        destination = os.path.join(self.temp_dir.name, "Cold Storage")
        base_entry = {"source": os.path.join(self.temp_dir.name, "ordinary.wav")}
        plan = {
            "version": 1,
            "library_root": self.temp_dir.name,
            "cold_storage": destination,
            "include_favorites": False,
            "include_live_tagged": False,
            "entries": [base_entry],
            "skipped": [
                {"source": live_one, "reason": "Protected: manual Live tags"},
                {"source": live_two, "reason": "Protected: manual Live tags"},
                {
                    "source": favorite_live,
                    "reason": "Protected: favorite and manual Live tags",
                },
            ],
        }
        live_entry = {"source": live_one, "destination": "cold/live-one.wav"}
        live_plan = {
            **plan,
            "entries": [live_entry],
            "skipped": [],
            "include_live_tagged": True,
        }
        panel._bloat_cleanup_queue = None
        panel._bloat_cleanup_dialog_parent = root
        panel._bloat_cleanup_status_callback = None
        panel._bloat_cleanup_destination = destination
        panel._bloat_candidate_identities = {live_one: (10, 100)}
        panel.bloat_review_enabled = mock.Mock()
        panel.bloat_status_var = mock.Mock()
        panel._confirm_bloat_cleanup_plan = mock.Mock()
        lease = mock.Mock()

        OrganizeTab._review_bloat_live_tagged_items(panel, plan)
        root.update()
        review_window = next(
            widget for widget in root.winfo_children()
            if isinstance(widget, tk.Toplevel)
        )

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(review_window))
        self.assertTrue(any(
            widget.winfo_class() == "TButton" and widget.cget("text") == "Leave out"
            for widget in widgets
        ))
        self.assertTrue(any(
            isinstance(widget, tk.Label) and "rest stay out of this move" in widget.cget("text")
            for widget in widgets
        ))
        tree = next(
            widget for widget in widgets
            if isinstance(widget, ttk.Treeview)
        )
        self.assertEqual("extended", str(tree.cget("selectmode")))
        self.assertEqual(2, len(tree.get_children()))
        review_window.geometry("620x360")
        root.update()
        select_all_button = next(
            widget for widget in widgets
            if widget.winfo_class() == "TButton" and widget.cget("text") == "Select all"
        )
        select_all_button.invoke()
        root.update()
        self.assertEqual({"0", "1"}, set(tree.selection()))
        panel._confirm_bloat_cleanup_plan.assert_not_called()
        review_window.review_filters.text.set("live-one")
        review_window.review_filters.notify()
        self.assertEqual(("0",), tree.selection())
        review_window.review_filters.text.set("")
        review_window.review_filters.notify()
        self.assertEqual({"0", "1"}, set(tree.selection()))
        tree.selection_remove(*tree.selection())
        tree.focus_force()
        tree.event_generate("<Control-a>")
        root.update()
        self.assertEqual({"0", "1"}, set(tree.selection()))
        self.assertTrue(tree.bind("<Command-a>"))
        extra_buttons = [
            widget for widget in widgets
            if widget.winfo_class() == "TButton"
            and widget.cget("text") == "Leave out"
        ]
        for button in (select_all_button, *extra_buttons):
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(
                button.winfo_rootx() + button.winfo_width(),
                review_window.winfo_rootx() + review_window.winfo_width(),
            )
            self.assertLessEqual(
                button.winfo_rooty() + button.winfo_height(),
                review_window.winfo_rooty() + review_window.winfo_height(),
            )
        tree.selection_set("0")
        include_button = next(
            widget for widget in widgets
            if widget.winfo_class() == "TButton"
            and widget.cget("text") == "Include selected"
        )
        self.assertTrue(include_button.winfo_ismapped())
        self.assertLessEqual(
            include_button.winfo_rootx() + include_button.winfo_width(),
            review_window.winfo_rootx() + review_window.winfo_width(),
        )
        self.assertLessEqual(
            include_button.winfo_rooty() + include_button.winfo_height(),
            review_window.winfo_rooty() + review_window.winfo_height(),
        )
        self.assertGreater(tree.winfo_height(), 40)
        self.assertEqual((1, 1), tuple(map(int, review_window.resizable())))
        if os.name == "nt":
            self.assertEqual("", review_window.transient())

        with mock.patch(
            "tab_organize.gui_theme.claim_library_job", return_value=lease,
        ), mock.patch(
            "tab_organize.sorter_engine.plan_bloat_cleanup",
            return_value=live_plan,
        ) as make_plan, mock.patch(
            "tab_organize.threading.Thread",
        ) as thread_type:
            thread_type.return_value.start.side_effect = lambda: (
                thread_type.call_args.kwargs["target"]()
            )
            include_button.invoke()
            time.sleep(0.05)
            root.update()

        make_plan.assert_called_once_with(
            (live_one,), destination,
            library_root=self.temp_dir.name,
            include_favorites=False, include_live_tagged=True,
            expected_identities={live_one: (10, 100)},
            duplicate_keepers=mock.ANY,
            progress_callback=mock.ANY,
            cancel_event=mock.ANY,
        )
        combined = panel._confirm_bloat_cleanup_plan.call_args.args[0]
        self.assertEqual([base_entry, live_entry], combined["entries"])
        self.assertEqual(
            [plan["skipped"][1], plan["skipped"][2]],
            combined["skipped"],
        )
        self.assertTrue(combined["include_live_tagged"])
        lease.release.assert_called_once_with()

    def test_select_all_rechecks_only_live_tagged_sounds_and_waits_for_preview(self):
        root = self.create_root()
        panel = mock.MagicMock()
        panel._bloat_cleanup_dialog_parent = root
        panel._bloat_candidate_identities = {}
        panel._bloat_duplicate_keepers = None
        first, second, favorite = (
            os.path.join(self.temp_dir.name, name)
            for name in ("first.wav", "second.wav", "favorite.wav")
        )
        plan = {
            "library_root": self.temp_dir.name, "cold_storage": self.temp_dir.name,
            "entries": [], "skipped": [
                {"source": first, "reason": "Protected: manual Live tags"},
                {"source": second, "reason": "Protected: manual Live tags"},
                {"source": favorite, "reason": "Protected: favorite and manual Live tags"},
            ],
        }
        OrganizeTab._review_bloat_live_tagged_items(panel, plan)
        root.update()
        window = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
        buttons = {
            widget.cget("text"): widget for widget in descendants(window)
            if widget.winfo_class() == "TButton"
        }
        lease = mock.Mock()
        live_plan = {"entries": [{"source": first}, {"source": second}], "skipped": []}
        with mock.patch("tab_organize.gui_theme.claim_library_job", return_value=lease), \
                mock.patch("tab_organize.sorter_engine.plan_bloat_cleanup", return_value=live_plan) as recheck, \
                mock.patch("tab_organize.threading.Thread") as thread_type:
            buttons["Select all"].invoke()
            self.assertEqual({"0", "1"}, set(tree.selection()))
            buttons["Include selected"].invoke()
            self.assertEqual("disabled", str(buttons["Select all"].cget("state")))
            tree.selection_set("0")
            tree.focus_force()
            tree.event_generate("<Control-a>")
            root.update()
            self.assertEqual(("0",), tree.selection())
            thread_type.call_args.kwargs["target"]()
            time.sleep(0.05)
            root.update()
        self.assertEqual((first, second), recheck.call_args.args[0])
        self.assertFalse(recheck.call_args.kwargs["include_favorites"])
        self.assertTrue(recheck.call_args.kwargs["include_live_tagged"])
        combined = panel._confirm_bloat_cleanup_plan.call_args.args[0]
        self.assertEqual(live_plan["entries"], combined["entries"])
        self.assertEqual([plan["skipped"][2]], combined["skipped"])
        lease.release.assert_called_once_with()

    def test_bloat_review_auditions_one_selected_item_and_stops(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        candidates = [
            {
                "path": os.path.join(self.temp_dir.name, f"sample-{index}.wav"),
                "reason": "Low confidence",
                "size": 10,
                "modified_ns": 100,
                "decision": None,
            }
            for index in range(2)
        ]
        panel._bloat_review_candidates = tuple(candidates)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._remove_bloat_moved_paths = (
            lambda paths: OrganizeTab._remove_bloat_moved_paths(panel, paths)
        )
        panel._unmarked_sound_alike_paths = (
            lambda keep=(): OrganizeTab._unmarked_sound_alike_paths(panel, keep)
        )
        panel._drop_unmarked_sound_alike_items = (
            lambda keep=(): OrganizeTab._drop_unmarked_sound_alike_items(panel, keep)
        )
        panel.open_bloat_cleanup = mock.Mock()

        with mock.patch("tab_organize.AudioPreview") as preview_type, \
                mock.patch("waveform_preview.read_waveform", return_value=([(-0.5, 0.5)], False)), \
                mock.patch("waveform_preview._read_duration", return_value=60.0):
            preview = preview_type.return_value
            OrganizeTab.open_bloat_review(panel)
            root.update_idletasks()
            window = next(
                widget for widget in panel.winfo_children()
                if isinstance(widget, tk.Toplevel)
            )

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(
                widget for widget in widgets
                if isinstance(widget, ttk.Treeview)
            )
            buttons = {
                widget.cget("text"): widget
                for widget in widgets
                if widget.winfo_class() == "Button"
            }
            tree.selection_set("0", "1")
            root.update()
            preview.play.assert_not_called()

            tree.selection_set("0")
            root.update()
            preview.play.assert_called_once_with(candidates[0]["path"], allow_default_player=False)
            self.assertEqual(tk.NORMAL, buttons[f"{gui_theme.STOP_SYMBOL} Stop"].cget("state"))
            canvas = next(widget for widget in widgets if isinstance(widget, tk.Canvas))
            deadline = time.monotonic() + 5
            while canvas.cget("cursor") != "hand2" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual("hand2", canvas.cget("cursor"))
            width = canvas.winfo_width()
            canvas.event_generate("<Button-1>", x=(width - 1) // 2, y=5)
            preview.seek.assert_called_once()
            self.assertEqual(candidates[0]["path"], preview.seek.call_args.args[0])
            self.assertAlmostEqual(60.0 * ((width - 1) // 2) / (width - 1), preview.seek.call_args.args[1])
            buttons[f"{gui_theme.STOP_SYMBOL} Stop"].invoke()
            preview.stop.assert_called()
            self.assertEqual(tk.DISABLED, buttons[f"{gui_theme.STOP_SYMBOL} Stop"].cget("state"))
            buttons["Play sound"].invoke()
            preview.play.assert_called_with(candidates[0]["path"])
            buttons["Close"].invoke()
            self.assertFalse(window.winfo_exists())

    def test_bloat_review_bounds_reason_column_without_show_in_folder(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"sample-{index}.wav"),
             "reason": "review", "size": 1, "modified_ns": 1}
            for index in range(2)
        )
        panel._bloat_review_candidates = candidates
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            window.geometry("1800x600")
            root.update()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            self.assertNotIn("decision", tree.cget("columns"))
            self.assertLessEqual(tree.column("reason", "width"), 320)
            self.assertGreater(tree.column("path", "width"), tree.column("reason", "width"))
            self.assertFalse(any(isinstance(w, tk.Menubutton) for w in widgets))
            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertEqual(candidates, panel._bloat_review_candidates)
            window.destroy()

    def test_bloat_review_auto_play_follows_selection_without_changing_archive_checks(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        paths = [os.path.join(self.temp_dir.name, f"sample-{index}.wav") for index in range(2)]
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Review", "size": 10, "modified_ns": 100, "decision": None}
            for path in paths
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel.open_bloat_cleanup = mock.Mock()
        panel._drop_unmarked_sound_alike_items = mock.Mock()
        with mock.patch("tab_organize.AudioPreview") as preview_type:
            OrganizeTab.open_bloat_review(panel)
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            controls = {w.cget("text"): w for w in widgets
                        if w.winfo_class() in ("Button", "Checkbutton")}
            tree.selection_set("0")
            root.update()
            preview = preview_type.return_value
            preview.play.assert_called_once_with(paths[0], allow_default_player=False)
            tree.focus("0")
            tree.focus_force()
            tree.tk.call(tree.heading("checked", "command"))
            root.update()
            tree.event_generate("<space>")
            root.update()
            self.assertEqual("[x]", tree.set("0", "checked"))
            self.assertEqual("0", tree.focus())
            tree.event_generate("<Down>")
            root.update()
            preview.play.assert_called_with(paths[1], allow_default_player=False)
            self.invoke_sound_action(window, 'Mark for quarantine')
            root.update()
            self.assertEqual("[x]", tree.set("1", "checked"))
            self.assertEqual(2, preview.play.call_count)
            tree.selection_set("0", "1")
            root.update()
            self.assertEqual(2, preview.play.call_count)
            self.assertEqual("[x]", tree.set("1", "checked"))
            self.assertEqual(tk.DISABLED, controls[f"{gui_theme.STOP_SYMBOL} Stop"].cget("state"))
            preview.play.side_effect = OSError("No preview player")
            tree.selection_set("0")
            root.update()
            statuses = [
                root.getvar(str(w.cget("textvariable")))
                for w in widgets
                if w.winfo_class() == "Label" and w.cget("textvariable")
            ]
            self.assertTrue(any("Auto-play failed: No preview player" in text
                                for text in statuses))
            status_label = next(
                w for w in widgets if w.winfo_class() == "Label" and w.cget("textvariable")
                and "Auto-play failed: No preview player" in root.getvar(str(w.cget("textvariable")))
            )
            window.geometry("640x400")
            root.update()
            self.assertLessEqual(int(status_label.cget("wraplength")), status_label.winfo_width())
            self.assertGreaterEqual(status_label.winfo_height(), status_label.winfo_reqheight())
            self.assertEqual(tk.DISABLED, controls[f"{gui_theme.STOP_SYMBOL} Stop"].cget("state"))
            preview.play.side_effect = None
            tree.selection_set("1")
            root.update()
            self.assertEqual(4, preview.play.call_count)
            controls["Close"].invoke()

    def test_bloat_review_down_arrow_audio_crash_preserves_window_and_marks(self):
        from audio_preview import AudioPreview
        from tests.test_playback_support import _crash_preview_worker, _hold_preview_worker

        root = self.create_root()
        root.tk.call("tk", "scaling", 1.0)
        panel = ttk.Frame(root)
        paths = [os.path.join(self.temp_dir.name, f"crash-check-{index}.wav")
                 for index in range(2)]
        for path in paths:
            with open(path, "wb") as handle:
                handle.write(b"test audio")
        items = tuple(
            {"path": path, "reason": "Review", "size": 10, "modified_ns": 100}
            for path in paths
        )
        panel._bloat_review_candidates = items
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._bloat_archive_queue = {paths[0]: items[0]}
        panel._drop_unmarked_sound_alike_items = mock.Mock()
        root.report_callback_exception = mock.Mock()
        previews = []

        def create_preview(*args, **kwargs):
            preview = AudioPreview(*args, **kwargs)
            previews.append(preview)
            self.addCleanup(preview.stop)
            return preview

        def wait_until(predicate):
            deadline = time.monotonic() + 10
            while not predicate() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(predicate())

        with (
            mock.patch("tab_organize.AudioPreview", side_effect=create_preview),
            mock.patch("audio_preview._isolate_windows_audio", return_value=True),
            mock.patch("audio_preview._preview_worker", _hold_preview_worker),
        ):
            OrganizeTab.open_bloat_review(panel)
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            window.geometry("640x400")

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            tree.selection_set("0")
            root.update()
            first = previews[0]._stream_player
            wait_until(first.ready.is_set)
            with mock.patch("audio_preview._preview_worker", _crash_preview_worker):
                tree.focus("0")
                tree.focus_force()
                root.update()
                tree.event_generate("<Down>")
                root.update()
                self.assertEqual(("1",), tree.selection())
                wait_until(lambda: previews[0]._stream_player is None)
            statuses = [
                root.getvar(str(w.cget("textvariable"))) for w in widgets
                if w.winfo_class() == "Label" and w.cget("textvariable")
            ]
            self.assertTrue(any("stopped unexpectedly" in text for text in statuses), statuses)
            self.assertTrue(window.winfo_exists())
            self.assertEqual(640, window.winfo_width())
            self.assertGreaterEqual(window.winfo_height(), 400)
            self.assertGreaterEqual(tree.winfo_height(), 80)
            error_label = next(
                w for w in widgets if w.winfo_class() == "Label" and w.cget("textvariable")
                and "stopped unexpectedly" in root.getvar(str(w.cget("textvariable")))
            )
            self.assertGreaterEqual(error_label.winfo_height(), error_label.winfo_reqheight())
            self.assertLessEqual(
                error_label.winfo_y() + error_label.winfo_height(), window.winfo_height(),
            )
            self.assertTrue(first.done.is_set())
            self.assertIsNone(first._process)
            self.assertEqual("[x]", tree.set("0", "checked"))
            self.assertEqual({paths[0]}, set(panel._bloat_archive_queue))
            stop = next(w for w in widgets if w.winfo_class() == "Button"
                        and w.cget("text") == f"{gui_theme.STOP_SYMBOL} Stop")
            self.assertEqual(tk.DISABLED, stop.cget("state"))
            next(w for w in widgets if w.winfo_class() == "Button"
                 and w.cget("text") == "Close").invoke()
            root.report_callback_exception.assert_not_called()

    def test_bloat_review_double_click_tries_manual_playback_after_auto_play_fails(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        path = os.path.join(self.temp_dir.name, "sample.wav")
        panel._bloat_review_candidates = (
            {"path": path, "reason": "Review", "size": 10, "modified_ns": 100},
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview") as preview_type:
            preview = preview_type.return_value
            preview.play.side_effect = [OSError("No preview player"), True]
            OrganizeTab.open_bloat_review(panel)
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            tree = next(w for frame in window.winfo_children() for w in frame.winfo_children()
                        if isinstance(w, ttk.Treeview))
            tree.selection_set("0")
            root.update()
            x, y, width, height = tree.bbox("0", "filename")
            for timestamp in (100, 200):
                tree.event_generate("<ButtonPress-1>", x=x + width // 2, y=y + height // 2,
                                    time=timestamp)
                tree.event_generate("<ButtonRelease-1>", x=x + width // 2, y=y + height // 2,
                                    time=timestamp + 10)
            root.update()
            self.assertEqual(
                [mock.call(path, allow_default_player=False), mock.call(path)],
                preview.play.call_args_list,
            )
            window.destroy()

    def test_bloat_review_loads_large_candidate_lists_in_bounded_batches(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_candidates = tuple(
            {
                "path": os.path.join(self.temp_dir.name, f"candidate-{index}.wav"),
                "reason": "Low confidence",
                "size": 10,
                "modified_ns": 100,
                "decision": None,
            }
            for index in range(501)
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._remove_bloat_moved_paths = (
            lambda paths: OrganizeTab._remove_bloat_moved_paths(panel, paths)
        )
        panel.open_bloat_cleanup = mock.Mock()

        OrganizeTab.open_bloat_review(panel)
        root.update_idletasks()
        window = next(
            widget for widget in panel.winfo_children()
            if isinstance(widget, tk.Toplevel)
        )

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(
            widget for widget in widgets
            if isinstance(widget, ttk.Treeview)
        )
        self.assertEqual(500, len(tree.get_children()))
        self.assertTrue(any(
            "of 501" in root.getvar(widget.cget("textvariable"))
            for widget in widgets
            if isinstance(widget, tk.Label) and widget.cget("textvariable")
        ))

        tree.selection_set("0")
        self.invoke_sound_action(window, 'Mark for quarantine')
        next(widget for widget in widgets if widget.winfo_class() == "Button"
             and widget.cget("text") == "Next").invoke()
        self.assertEqual(["500"], list(tree.get_children()))
        tree.selection_set("500")
        self.invoke_sound_action(window, 'Mark for quarantine')
        next(widget for widget in widgets if widget.winfo_class() == "Button"
             and widget.cget("text") == "Previous").invoke()
        self.assertEqual("[x]", tree.set("0", "checked"))
        self.assertEqual(500, len(tree.get_children()))
        self.assertIn("499", tree.get_children())
        self.assertEqual(501, len(panel._bloat_review_candidates))
        self.assertEqual(2, len(panel._bloat_archive_queue))

        search_label = next(widget for widget in widgets
                            if isinstance(widget, tk.Label)
                            and widget.cget("text") == "Filter:")
        search = next(widget for widget in search_label.master.winfo_children()
                      if isinstance(widget, tk.Entry))
        search.insert(0, "CANDIDATE-500")
        time.sleep(0.25)
        root.update()
        self.assertEqual(1, len(tree.get_children()))
        match = tree.get_children()[0]
        self.assertEqual("candidate-500.wav", tree.set(match, "filename"))
        self.assertEqual("[x]", tree.set(match, "checked"))
        self.assertIn(match, tree.selection())
        self.assertEqual(2, len(panel._bloat_archive_queue))
        search.delete(0, "end")
        search.insert(0, "no such sound")
        time.sleep(0.25)
        root.update()
        self.assertEqual((), tree.get_children())
        self.assertEqual(2, len(panel._bloat_archive_queue))
        search.delete(0, "end")
        time.sleep(0.25)
        root.update()
        self.assertEqual(500, len(tree.get_children()))
        self.assertEqual("[x]", tree.set("0", "checked"))
        self.assertEqual(2, len(panel._bloat_archive_queue))

        self.assertTrue(tree.bind("<Command-a>"))
        tree.focus_force()
        root.update()
        tree.event_generate("<Control-a>")
        root.update()
        self.assertEqual(500, len(tree.selection()))
        self.assertEqual(2, len(panel._bloat_archive_queue))
        self.invoke_review_action(
            next(widget for widget in widgets if widget.winfo_class() == "Button"
                 and widget.cget("text") == "Review choices…"),
            "Review quarantine…",
        )
        self.assertEqual(
            {os.path.join(self.temp_dir.name, "candidate-0.wav"),
             os.path.join(self.temp_dir.name, "candidate-500.wav")},
            set(panel._bloat_candidate_paths),
        )
        panel.open_bloat_cleanup.call_args.kwargs["on_complete"]((), "Cancelled")
        window.destroy()

    def test_review_paging_and_recovery_actions_fit_together_at_high_dpi(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        root.tk.call("tk", "scaling", 2.0)
        panel = ttk.Frame(root)
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"sample-{index}.wav"),
             "reason": "review", "size": 1, "modified_ns": 1}
            for index in range(503)
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._remove_bloat_moved_paths = lambda paths: OrganizeTab._remove_bloat_moved_paths(panel, paths)
        panel.open_bloat_cleanup = mock.Mock(return_value=True)
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            window.geometry("640x400")
            root.update()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            buttons = {w.cget("text"): w for w in widgets if isinstance(w, tk.Button)}
            search_label = next(w for w in widgets if isinstance(w, tk.Label)
                                and w.cget("text") == "Filter:")
            search = next(w for w in search_label.master.winfo_children()
                          if isinstance(w, tk.Entry))
            self.assertTrue(search.winfo_ismapped())
            self.assertGreater(search.winfo_width(), 60)
            group_box = next(w for w in widgets if isinstance(w, ttk.Combobox))
            self.assertTrue(group_box.winfo_ismapped())
            self.assertGreater(group_box.winfo_width(), 60)
            self.assertEqual((1, 1), tuple(map(int, window.resizable())))
            if os.name == "nt":
                self.assertEqual("", window.transient())
            tree.selection_set("0")
            self.invoke_sound_action(window, 'Mark for quarantine')
            self.invoke_review_action(buttons["Review choices…"], "Review quarantine…")
            refresh = buttons["Refresh results"]
            self.assertEqual("disabled", refresh.cget("state"))
            tree.selection_remove(*tree.selection())
            tree.focus_force()
            root.update()
            tree.event_generate("<Control-a>")
            root.update()
            self.assertFalse(tree.selection())
            moved = panel._bloat_review_candidates[0]["path"]
            panel.open_bloat_cleanup.call_args.kwargs["on_complete"]((moved,), "Moved.")
            self.assertEqual("normal", refresh.cget("state"))
            root.update()
            for label in ("Previous", "Next"):
                button = buttons[label]
                self.assertTrue(button.winfo_ismapped(), label)
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(), label)
                self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                     window.winfo_rootx() + window.winfo_width(), label)
            self.assertGreater(tree.winfo_height(), 30)
            waveform = next(w for w in widgets if isinstance(w, tk.Canvas))
            self.assertGreater(waveform.winfo_width(), 80)
            window.destroy()

    def test_bloat_review_archives_learned_word_matches_without_extra_prompt(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        item = {
            "path": os.path.join(self.temp_dir.name, "protected.wav"),
            "reason": "blacklist match",
            "learned_words": ["festival"],
            "size": 10, "modified_ns": 100, "decision": None,
        }
        panel._bloat_review_candidates = (item,)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._remove_bloat_moved_paths = (
            lambda paths: OrganizeTab._remove_bloat_moved_paths(panel, paths)
        )
        panel.open_bloat_cleanup = mock.Mock(return_value=True)
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        x, y, width, height = tree.bbox("0", "checked")
        tree.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
        root.update()
        self.assertEqual("[x]", tree.set("0", "checked"))
        archive = next(w for w in widgets if w.winfo_class() == "Button"
                       and w.cget("text") == "Review choices…")
        with mock.patch("tab_organize.ask_confirm") as confirm:
            self.invoke_review_action(archive, "Review quarantine…")
        panel.open_bloat_cleanup.assert_called_once()
        confirm.assert_not_called()
        self.assertNotIn(
            "include_profile_protected",
            panel.open_bloat_cleanup.call_args.kwargs,
        )
        panel.open_bloat_cleanup.call_args.kwargs["on_complete"]((), "Cancelled")
        self.assertEqual("[x]", tree.set("0", "checked"))
        window.destroy()

    def test_library_sorting_uses_all_pages_and_preserves_selection(self):
        root = self.create_root()
        paths = []
        for folder, filename in (("z", "a.wav"), ("a", "b.wav"), ("m", "c.wav")):
            path = os.path.join(self.temp_dir.name, folder, filename)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
            paths.append(path)
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                for path, duration in zip(paths, (15.0, 2.0, 120.0)):
                    info = os.stat(path)
                    connection.execute(
                        "INSERT INTO audio_duration_cache VALUES (?, ?, ?, ?)",
                        (path, info.st_size, info.st_mtime, duration),
                    )
        finally:
            connection.close()
        panel = TagsTab(root, None)
        panel._page_size = 2
        panel._render_results(load_sidebar=False)
        first = panel.asset_tree.get_children()[0]
        panel.asset_tree.selection_set(first)
        panel.asset_tree.tk.call(panel.asset_tree.heading("Folder", "command"))
        self.assertEqual(["a", "m"], [
            panel.asset_tree.set(item, "Folder") for item in panel.asset_tree.get_children()
        ])
        self.assertIn(paths[0], panel._selection_paths)
        panel._next_page()
        self.assertEqual("z", panel.asset_tree.set(panel.asset_tree.get_children()[0], "Folder"))
        self.assertEqual((panel.asset_tree.get_children()[0],), panel.asset_tree.selection())
        panel.asset_tree.tk.call(panel.asset_tree.heading("Folder", "command"))
        self.assertEqual("z", panel.asset_tree.set(panel.asset_tree.get_children()[0], "Folder"))
        self.assertIn(paths[0], panel._selection_paths)
        panel.asset_tree.tk.call(panel.asset_tree.heading("Length", "command"))
        self.assertEqual(["0:02.0", "0:15.0"], [
            panel.asset_tree.set(item, "Length") for item in panel.asset_tree.get_children()
        ])
        self.assertIn(paths[0], panel._selection_paths)
        panel._next_page()
        self.assertEqual("2:00.0", panel.asset_tree.set(panel.asset_tree.get_children()[0], "Length"))
        panel.asset_tree.tk.call(panel.asset_tree.heading("Length", "command"))
        self.assertEqual("2:00.0", panel.asset_tree.set(panel.asset_tree.get_children()[0], "Length"))

    def test_partial_nested_repair_retains_failed_rows_and_their_selection(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        items = [
            {"source": os.path.join(self.temp_dir.name, name),
             "destination": os.path.join(self.temp_dir.name, "fixed", name), "reason": "Repeated folder"}
            for name in ("moved.wav", "failed.wav", "skipped.wav")
        ]
        remaining = items[1:]
        panel.show_nested_suggestions(items)
        panel.nested_tree.selection_set(panel.nested_tree.get_children())
        with mock.patch("tab_organize.messagebox.askyesno", return_value=True), \
                mock.patch("tab_organize.gui_theme.claim_library_job", return_value=mock.MagicMock()), \
                mock.patch("tab_organize.sorter_engine.repair_nested_folder_files", return_value={
                    "moved": 1, "moved_paths": [items[0]["source"]], "skipped": 1,
                    "errors": ["The other sound could not be verified"],
                }), mock.patch.object(panel, "scan_nested_folders") as rescan:
            panel.repair_nested_folders()
            deadline = time.monotonic() + 5
            while panel.has_pending_job() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(panel.has_pending_job())
        self.assertEqual(remaining, panel.nested_repair_suggestions)
        self.assertEqual(panel.nested_tree.get_children(), panel.nested_tree.selection())
        rescan.assert_not_called()

    def test_nested_repair_sort_includes_suggestions_beyond_display_limit(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        suggestions = [
            {"source": f"folder-{500 - index:03}", "destination": "target", "reason": "repeat"}
            for index in range(501)
        ]
        panel.show_nested_suggestions(suggestions)
        self.assertEqual("folder-500", panel.nested_tree.set(panel.nested_tree.get_children()[0], "Source"))
        panel.nested_tree.tk.call(panel.nested_tree.heading("Source", "command"))
        self.assertEqual("folder-000", panel.nested_tree.set(panel.nested_tree.get_children()[0], "Source"))
        self.assertEqual(500, len(panel.nested_tree.get_children()))
        panel.nested_select_all_button.invoke()
        root.update()
        self.assertEqual(500, len(panel.nested_tree.selection()))
        self.assertFalse(panel.has_pending_job())
        first = panel.nested_tree.get_children()[0]
        panel.nested_tree.selection_set(first)
        self.assertEqual("Repair all found files", panel.repair_nested_btn.cget("text"))
        panel.nested_next.invoke()
        self.assertEqual("folder-500", panel.nested_tree.set(panel.nested_tree.get_children()[0], "Source"))
        self.assertIn("showing 501–501", panel.nested_status_lbl.cget("text"))
        panel.nested_previous.invoke()
        self.assertEqual("folder-000", panel.nested_tree.set(panel.nested_tree.selection()[0], "Source"))
        panel.nested_select_all_button.configure(state="disabled")
        panel._restore_job_controls()
        self.assertEqual("normal", panel.nested_select_all_button.cget("state"))
        panel.show_nested_suggestions([])
        self.assertEqual("disabled", panel.nested_select_all_button.cget("state"))

    def test_selected_nested_repair_uses_selection_across_pages(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        items = [
            {"source": f"sound-{index:03}", "destination": f"fixed-{index:03}", "reason": "repeat"}
            for index in range(501)
        ]
        original = list(items)
        panel.show_nested_suggestions(items)
        panel.nested_tree.selection_set(panel.nested_tree.get_children()[0])
        panel.nested_next.invoke()
        panel.nested_tree.selection_set(panel.nested_tree.get_children()[0])
        root.update()
        self.assertEqual("normal", panel.repair_selected_nested_btn.cget("state"))
        with mock.patch("tab_organize.messagebox.askyesno", return_value=True) as confirm, \
                mock.patch("tab_organize.gui_theme.claim_library_job", return_value=mock.MagicMock()), \
                mock.patch("tab_organize.sorter_engine.repair_nested_folder_files", return_value={
                    "moved": 1, "moved_paths": [items[0]["source"]], "skipped": 1, "errors": [],
                }) as repair:
            panel.repair_selected_nested_btn.invoke()
            deadline = time.monotonic() + 5
            while panel.has_pending_job() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(panel.has_pending_job())
        self.assertEqual([original[0], original[500]], repair.call_args.args[0])
        self.assertIn("selected 2", confirm.call_args.args[1])
        self.assertEqual(original[1:], panel.nested_repair_suggestions)
        self.assertEqual(("sound-500", "fixed-500", "repeat"),
                         tuple(panel.nested_tree.item(panel.nested_tree.selection()[0], "values")))

    def test_table_sort_preserves_selection_and_sorts_counts_numerically(self):
        root = self.create_root()
        tree = ttk.Treeview(root, columns=("name", "count"), show="headings")
        tree.heading("name", text="Name")
        tree.heading("count", text="Count")
        refresh_sort = gui_theme.make_table_sortable(tree)
        tree.insert("", "end", iid="first", values=("sound10", "1,000/2,000"))
        tree.insert("", "end", iid="second", values=("sound2", "20/2,000"))
        tree.selection_set("first")
        tree.tk.call(tree.heading("count", "command"))
        self.assertEqual(("second", "first"), tree.get_children())
        self.assertEqual(("first",), tree.selection())
        tree.tk.call(tree.heading("count", "command"))
        self.assertEqual(("first", "second"), tree.get_children())
        tree.delete(*tree.get_children())
        tree.insert("", "end", iid="new", values=("sound1", "3/2,000"))
        tree.insert("", "end", iid="newer", values=("sound3", "50/2,000"))
        refresh_sort()
        self.assertEqual(("newer", "new"), tree.get_children())

    def test_table_marks_column_sorts_favorites_then_fingerprinted_first(self):
        root = self.create_root()
        tree = ttk.Treeview(root, columns=("name",), show="headings")
        tree.heading("name", text="Name")
        ranks = {"plain": 0, "heard": 1, "favorite": 2, "both": 3}
        gui_theme.make_table_sortable(tree, marks=ranks.__getitem__)
        self.assertIn("tree", str(tree.cget("show")))
        for iid in ("plain", "heard", "favorite", "both"):
            tree.insert("", "end", iid=iid, values=(iid,))
        tree.selection_set("heard")
        tree.tk.call(tree.heading("#0", "command"))
        self.assertEqual(("both", "favorite", "heard", "plain"), tree.get_children())
        self.assertEqual("^", tree.heading("#0", "text"))
        tree.tk.call(tree.heading("#0", "command"))
        self.assertEqual(("plain", "heard", "favorite", "both"), tree.get_children())
        self.assertEqual(("heard",), tree.selection())
        tree.tk.call(tree.heading("name", "command"))
        self.assertEqual("<>", tree.heading("#0", "text"))

    def test_bloat_review_sorts_learned_word_categories_without_losing_checks(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_candidates = tuple(
            {
                "path": os.path.join(self.temp_dir.name, name),
                "learned_words": terms,
                "related_learned_words": related,
                "evidence": evidence,
                "reason": {"both.wav": "zebra", "other.wav": "Alpha"}.get(name, "review"),
                "size": 1, "modified_ns": 1,
                "decision": {"both.wav": "Keep", "other.wav": "Archived"}.get(name),
            }
            for name, protected, terms, related, evidence in (
                ("both.wav", False, [], ["demo"], "clue"),
                ("long.wav", False, [], [], "clue"),
                ("other.wav", False, [], [], "exact"),
                ("protected.wav", False, [], [], "possible"),
                ("related.wav", False, [], ["demo"], "possible"),
                ("review.wav", False, ["demo"], [], "clue"),
            )
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        self.assertEqual(["Related audio", "Related audio", "Your words", "Other", "Other", "Other"], [
            tree.set(item_id, "category") for item_id in tree.get_children()
        ])
        self.assertEqual("[ ]", tree.set(tree.get_children()[0], "checked"))
        self.assertEqual([("review",), ("review",), ("review",), ("other",), ("other",), ("other",)], [
            tree.item(item_id, "tags") for item_id in tree.get_children()
        ])
        group = next(w for w in widgets if isinstance(w, ttk.Combobox))
        group.set(next(value for value in group["values"] if value.startswith("Your words (")))
        group.event_generate("<<ComboboxSelected>>")
        root.update()
        search_label = next(w for w in widgets if isinstance(w, tk.Label)
                            and w.cget("text") == "Filter:")
        search = next(w for w in search_label.master.winfo_children() if isinstance(w, tk.Entry))
        search.insert(0, "OTHER")
        time.sleep(0.25)
        root.update()
        self.assertEqual((), tree.get_children())
        search.delete(0, "end")
        search.insert(0, "REVIEW")
        time.sleep(0.25)
        root.update()
        tree.tk.call(tree.heading("filename", "command"))
        self.assertEqual(["review.wav"], [
            tree.set(item_id, "filename") for item_id in tree.get_children()
        ])
        search.delete(0, "end")
        group.set(group["values"][0])
        group.event_generate("<<ComboboxSelected>>")
        time.sleep(0.25)
        root.update()
        tree.tk.call(tree.heading("category", "command"))
        tree.selection_set("0")
        selected_filename = tree.set("0", "filename")
        self.invoke_sound_action(window, "Mark for quarantine")
        checked_filename = tree.set(tree.selection()[0], "filename")
        tree.tk.call(tree.heading("category", "command"))
        checked_iid = next(
            item_id for item_id in tree.get_children()
            if tree.set(item_id, "filename") == checked_filename
        )
        self.assertEqual("[x]", tree.set(checked_iid, "checked"))
        self.assertEqual(selected_filename, tree.set(tree.selection()[0], "filename"))
        self.invoke_sound_action(window, "Mark for quarantine")
        toggled_iid = next(
            item_id for item_id in tree.get_children()
            if tree.set(item_id, "filename") == checked_filename
        )
        self.assertEqual("[ ]", tree.set(toggled_iid, "checked"))
        self.invoke_sound_action(window, "Mark for quarantine")
        tree.tk.call(tree.heading("filename", "command"))
        self.assertEqual("both.wav", tree.set("0", "filename"))
        checked_iid = next(
            item_id for item_id in tree.get_children()
            if tree.set(item_id, "filename") == checked_filename
        )
        self.assertEqual("[x]", tree.set(checked_iid, "checked"))
        for column in ("reason", "path"):
            tree.tk.call(tree.heading(column, "command"))
            values = [tree.set(item_id, column) for item_id in tree.get_children()]
            self.assertEqual(sorted(values, key=str.casefold), values)
            self.assertTrue(tree.heading(column, "text").endswith("^"))
            tree.tk.call(tree.heading(column, "command"))
            values = [tree.set(item_id, column) for item_id in tree.get_children()]
            self.assertEqual(sorted(values, key=str.casefold, reverse=True), values)
            self.assertTrue(tree.heading(column, "text").endswith("v"))
        tree.tk.call(tree.heading("checked", "command"))
        checked_iid = next(
            item_id for item_id in tree.get_children()
            if tree.set(item_id, "filename") == checked_filename
        )
        self.assertEqual("[x]", tree.set(checked_iid, "checked"))
        tree.tk.call(tree.heading("checked", "command"))
        checked_iid = next(
            item_id for item_id in tree.get_children()
            if tree.set(item_id, "filename") == checked_filename
        )
        self.assertEqual("[x]", tree.set(checked_iid, "checked"))
        tree.selection_set("0")
        self.invoke_sound_action(window, 'Mark for quarantine')
        tree.tk.call(tree.heading("checked", "command"))
        self.assertEqual(["[x]", "[x]"], [
            tree.set(item_id, "checked") for item_id in tree.get_children()[:2]
        ])
        window.destroy()

    def test_review_priorities_can_be_saved_before_any_report_without_scanning(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        workflow.show_mode("refine")
        panel = workflow.organize_panel
        root.geometry(
            f"660x520+{max(0, (root.winfo_screenwidth() - 660) // 2)}"
            f"+{max(0, (root.winfo_screenheight() - 520) // 2)}"
        )
        root.update()
        with mock.patch.object(sorter_engine, "analyze_bloat_candidates") as analyze, \
                mock.patch.object(sorter_engine, "list_indexed_assets") as enumerate_assets, \
                mock.patch.object(sorter_engine, "DRUM_KEYWORDS",
                                  {"fixture": "Personal Hits/Subfolder"}):
            workflow.refine_priorities_button.invoke()
            root.update()
            window = panel._review_priorities_window
            editor = next(child for child in window.winfo_children()
                          if isinstance(child, clutter_priorities.PriorityEditor))
            self.assertIs(root, window._dialog_owner)
            self.assertEqual("" if os.name == "nt" else str(root), str(window.transient()))
            self.assertTrue(editor.tree.exists("Personal Hits"))
            self.assertLessEqual(abs(
                window.winfo_rootx() + window.winfo_width() / 2
                - root.winfo_rootx() - root.winfo_width() / 2
            ), 20)
            for scaling in (1.0, 1.5, 2.0):
                root.tk.call("tk", "scaling", scaling)
                width, height = window.minsize()
                window.geometry(f"{width}x{height}")
                root.update()
                self.assertGreater(editor.tree.winfo_height(), 30)
                pending = [editor]
                while pending:
                    child = pending.pop()
                    pending.extend(child.winfo_children())
                    if isinstance(child, (tk.Button, ttk.Combobox)):
                        self.assertTrue(child.winfo_ismapped())
                        self.assertGreaterEqual(child.winfo_width(), child.winfo_reqwidth())
                        self.assertLessEqual(child.winfo_rootx() + child.winfo_width(),
                                             window.winfo_rootx() + window.winfo_width())
            self.assertIsNone(panel._bloat_report_queue)
            panel.open_review_priorities()
            self.assertIs(window, panel._review_priorities_window)
            editor.tree.selection_set("Personal Hits")
            editor.tree.event_generate("<<TreeviewSelect>>")
            root.update()
            self.assertEqual("readonly", str(editor.priority_box.cget("state")))
            editor.priority_box.set("Review last")
            editor.priority_box.event_generate("<<ComboboxSelected>>")
            root.update()
            self.assertEqual("Review last", editor.tree.set("Personal Hits", "priority"))
            editor.kind_box.set("Loops")
            editor.kind_box.event_generate("<<ComboboxSelected>>")
            editor.tree.selection_set("Bass & Low End")
            editor.tree.event_generate("<<TreeviewSelect>>")
            root.update()
            editor.priority_box.set("Review first")
            editor.priority_box.event_generate("<<ComboboxSelected>>")
            root.update()
            chosen = clutter_priorities.validate({
                "One-Shots": {"Personal Hits": "Review last"},
                "Loops": {"Bass & Low End": "Review first"},
            })
            with mock.patch.object(sorter_engine, "save_clutter_review_priorities",
                                   side_effect=PermissionError("Fixture denied")):
                editor.save_button.invoke()
            self.assertIn("Fixture denied", editor.status.get())
            self.assertTrue(window.winfo_exists())
            editor.save_button.invoke()
            root.update()
            self.assertFalse(window.winfo_exists())
            self.assertEqual(chosen, sorter_engine.load_clutter_review_priorities())
            self.assertIn("next clutter or duplicate review", panel.bloat_status_var.get())
            workflow.refine_priorities_button.invoke()
            window = panel._review_priorities_window
            editor = next(child for child in window.winfo_children()
                          if isinstance(child, clutter_priorities.PriorityEditor))
            editor.replace(clutter_priorities.validate({}))
            window.focus_force()
            root.update()
            window.event_generate("<Escape>")
            root.update()
            self.assertFalse(window.winfo_exists())
            self.assertEqual(chosen, sorter_engine.load_clutter_review_priorities())
            analyze.assert_not_called()
            enumerate_assets.assert_not_called()

    def test_clutter_review_omits_saved_favorites_even_in_an_older_report(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        paths = [os.path.join(self.temp_dir.name, name)
                 for name in ("saved.wav", "newly-saved.wav", "ordinary.wav")]
        items = tuple(
            {"path": path, "reason": "Fixture", "size": 1, "modified_ns": 1,
             "tags": ["favorite"] if index == 0 else []}
            for index, path in enumerate(paths)
        )
        panel._bloat_review_candidates = items
        panel._bloat_candidate_paths = tuple(paths)
        panel._bloat_candidate_identities = {path: (1, 1) for path in paths}
        panel._bloat_archive_queue = {item["path"]: item for item in items}
        panel._bloat_favorite_queue = {paths[1]: items[1]}
        with mock.patch.object(sorter_engine, "list_indexed_assets",
                               side_effect=OSError("Fixture index unavailable")), \
                mock.patch("tab_organize.show_notice") as notice:
            OrganizeTab.open_bloat_review(panel)
        self.assertIn("Could not check Favorites", notice.call_args.args[2])
        self.assertEqual(items, panel._bloat_review_candidates)
        self.assertEqual(set(paths), set(panel._bloat_archive_queue))
        self.assertFalse(any(isinstance(child, tk.Toplevel) for child in panel.winfo_children()))
        original_list = sorter_engine.list_indexed_assets

        def assets(*args, **kwargs):
            if kwargs.get("favorites_only"):
                return [paths[1]]
            return original_list(*args, **kwargs)

        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=assets):
            OrganizeTab.open_bloat_review(panel)
            root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        self.assertEqual([paths[2]], [tree.set(row, "path") for row in tree.get_children()])
        self.assertEqual((items[2],), panel._bloat_review_candidates)
        self.assertEqual({paths[2]}, set(panel._bloat_archive_queue))
        self.assertEqual({}, panel._bloat_favorite_queue)
        self.assertEqual((paths[2],), panel._bloat_candidate_paths)
        self.assertEqual({paths[2]: (1, 1)}, panel._bloat_candidate_identities)

    def test_clutter_priorities_edit_filter_sort_full_results_and_preserve_marks(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        paths = [
            os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Bass", f"a-{index:03}.wav")
            for index in range(500)
        ] + [
            os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Sound Fx", "z-first.wav"),
            os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Foley", "z-last.wav"),
        ]
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Fixture", "size": 1, "modified_ns": 1, "decision": None}
            for path in paths
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def button(text):
            return next(child for child in descendants(window)
                        if isinstance(child, tk.Button) and child.cget("text") == text)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        tree.selection_set("0")
        self.invoke_sound_action(window, 'Mark for quarantine')
        tree.selection_set("1")
        self.invoke_sound_action(window, 'Mark Favorite')
        original_marks = (dict(panel._bloat_archive_queue), dict(panel._bloat_favorite_queue))
        button("Review priorities").invoke()
        root.update()
        editor = next(child for child in descendants(window)
                      if isinstance(child, clutter_priorities.PriorityEditor))
        self.assertFalse(tree.winfo_ismapped())
        button("Use suggested setup").invoke()
        editor.tree.selection_set("Bass")
        editor.selection_changed()
        editor.priority.set("Review last")
        editor.change_priority()
        editor.kind.set("Loops")
        editor.fill()
        self.assertEqual("Normal", editor.tree.set("Bass & Low End", "priority"))
        button("Cancel").invoke()
        root.update()
        self.assertEqual(clutter_priorities.validate({}), sorter_engine.load_clutter_review_priorities())
        self.assertTrue(tree.winfo_ismapped())

        button("Review priorities").invoke()
        root.update()
        editor = next(child for child in descendants(window)
                      if isinstance(child, clutter_priorities.PriorityEditor))
        button("Use suggested setup").invoke()
        with mock.patch.object(sorter_engine, "save_clutter_review_priorities",
                               side_effect=PermissionError("Fixture denied")):
            button("Save priorities").invoke()
        self.assertIn("Fixture denied", editor.status.get())
        self.assertTrue(editor.winfo_exists())
        button("Save priorities").invoke()
        root.update()
        self.assertEqual("z-first.wav", tree.set("0", "filename"))
        self.assertEqual("Review first", tree.set("0", "priority"))
        self.assertEqual("Normal", tree.set("499", "priority"))
        self.assertEqual(original_marks, (panel._bloat_archive_queue, panel._bloat_favorite_queue))
        self.assertEqual("a-001.wav", tree.set(tree.selection()[0], "filename"))
        button("Next").invoke()
        self.assertEqual("Normal", tree.set("500", "priority"))
        self.assertEqual("Review last", tree.set("501", "priority"))
        priority_filter = next(child for child in descendants(window) if isinstance(child, ttk.Combobox)
                               and tuple(child.cget("values"))[0] == clutter_priorities.ALL_PRIORITIES)
        priority_filter.set("Review last")
        priority_filter.event_generate("<<ComboboxSelected>>")
        root.update()
        self.assertEqual(1, len(tree.get_children()))
        self.assertEqual("z-last.wav", tree.set("0", "filename"))
        self.assertEqual(original_marks, (panel._bloat_archive_queue, panel._bloat_favorite_queue))
        priority_filter.set(clutter_priorities.ALL_PRIORITIES)
        priority_filter.event_generate("<<ComboboxSelected>>")
        root.update()
        tree.tk.call(tree.heading("priority", "command"))
        self.assertEqual("Review last", tree.set("0", "priority"))

    def test_clutter_priority_editor_fits_minimum_size_and_can_reset_or_cancel(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        panel = ttk.Frame(root)
        panel._bloat_review_candidates = ({
            "path": os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Custom", "a.wav"),
            "reason": "Fixture", "size": 1, "modified_ns": 1, "decision": None,
        },)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        launch = next(child for child in descendants(window)
                      if isinstance(child, tk.Button) and child.cget("text") == "Review priorities")
        priority_filter = next(child for child in descendants(window)
                               if isinstance(child, ttk.Combobox)
                               and tuple(child.cget("values"))[0] == clutter_priorities.ALL_PRIORITIES)
        search = next(child for child in descendants(window) if isinstance(child, tk.Entry))
        for scaling in (1.0, 1.5, 2.0):
            root.tk.call("tk", "scaling", scaling)
            window.geometry("640x400")
            root.update()
            self.assertIs(launch.master, priority_filter.master)
            self.assertIsNot(launch.master, search.master)
            self.assertGreaterEqual(launch.winfo_width(), launch.winfo_reqwidth())
            self.assertGreaterEqual(launch.winfo_height(), launch.winfo_reqheight())
            self.assertGreaterEqual(launch.winfo_height(), priority_filter.winfo_height())
            for child in (launch, priority_filter):
                self.assertTrue(child.winfo_ismapped())
                self.assertLessEqual(child.winfo_rootx() + child.winfo_width(),
                                     window.winfo_rootx() + window.winfo_width())
            self.assertGreaterEqual(launch.master.winfo_rooty(),
                                    search.master.winfo_rooty() + search.master.winfo_height())
        launch.invoke()
        editor = next(child for child in descendants(window)
                      if isinstance(child, clutter_priorities.PriorityEditor))
        for scaling in (1.0, 1.5, 2.0):
            root.tk.call("tk", "scaling", scaling)
            window.geometry("640x400")
            root.update()
            self.assertGreater(editor.tree.winfo_height(), 30)
            for child in descendants(editor):
                if isinstance(child, (tk.Button, ttk.Combobox)):
                    self.assertTrue(child.winfo_ismapped())
                    self.assertGreaterEqual(child.winfo_width(), child.winfo_reqwidth())
                    self.assertLessEqual(child.winfo_rootx() + child.winfo_width(),
                                         window.winfo_rootx() + window.winfo_width())
            self.assertTrue(editor.tree.exists("Custom"))
        editor.replace(clutter_priorities.starter())
        editor.replace(clutter_priorities.validate({}))
        self.assertEqual("Normal", editor.tree.set("Sound Fx", "priority"))
        self.assertEqual("disabled", editor.save_button.cget("state"))
        window.event_generate("<Escape>")
        root.update()
        self.assertEqual(clutter_priorities.validate({}), sorter_engine.load_clutter_review_priorities())

    def test_duplicate_groups_keep_members_together_across_sorting_and_pages(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"group-{group:02}-{member}.wav"),
             "reason": "Repeated similarity explanation", "size": 1, "modified_ns": 1,
             "decision": None, "evidence": "possible",
             "similar_group": f"Similar group {group + 1}: group-{group:02}.wav"}
            for group in range(52) for member in ("a", "b")
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(child for child in widgets if isinstance(child, ttk.Treeview))
        buttons = {child.cget("text"): child for child in widgets if isinstance(child, tk.Button)}
        self.assertNotIn("reason", tree.cget("displaycolumns"))
        self.assertNotIn("category", tree.cget("displaycolumns"))
        self.assertEqual(50, len(tree.get_children()))
        self.assertTrue(all(len(tree.get_children(group)) == 2 for group in tree.get_children()))
        selection = tree.selection()
        buttons["Expand all"].invoke()
        self.assertTrue(all(tree.item(group, "open") for group in tree.get_children()))
        self.assertEqual(selection, tree.selection())
        self.assertFalse(panel._bloat_archive_queue)
        buttons["Next"].invoke()
        self.assertEqual(2, len(tree.get_children()))
        self.assertTrue(all(tree.item(group, "open") for group in tree.get_children()))
        buttons["Previous"].invoke()
        self.assertTrue(all(tree.item(group, "open") for group in tree.get_children()))
        buttons["Collapse all"].invoke()
        self.assertTrue(all(not tree.item(group, "open") for group in tree.get_children()))
        self.assertEqual(selection, tree.selection())
        buttons["Next"].invoke()
        self.assertTrue(all(not tree.item(group, "open") for group in tree.get_children()))
        buttons["Previous"].invoke()
        first_group = tree.get_children()[0]
        first_sound = tree.get_children(first_group)[0]
        first_path = tree.set(first_sound, "path")
        tree.selection_set(first_group)
        tree.see(first_group)
        root.update_idletasks()
        x, y, _width, _height = tree.bbox(first_group)
        with mock.patch("gui_theme.tk.Menu.tk_popup") as popup:
            tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        popup.assert_not_called()
        self.assertEqual((first_group,), tree.selection())
        self.assertFalse(panel._bloat_archive_queue)
        tree.item(first_group, open=True)
        tree.selection_set(first_sound)
        self.invoke_sound_action(window, 'Mark for quarantine')
        self.assertEqual("1 marked", tree.set(first_group, "checked"))
        tree.item(first_group, open=False)
        tree.focus(first_group)
        tree.event_generate("<<TreeviewClose>>")
        buttons["Select expanded sounds"].invoke()
        self.assertNotIn(first_sound, tree.selection())
        self.assertEqual({first_path}, set(panel._bloat_archive_queue))
        tree.tk.call(tree.heading("filename", "command"))
        tree.tk.call(tree.heading("filename", "command"))
        buttons["Next"].invoke()
        self.assertEqual(2, len(tree.get_children()))
        marked = next(row for group in tree.get_children() for row in tree.get_children(group)
                      if tree.set(row, "path") == first_path)
        self.assertEqual("[x]", tree.set(marked, "checked"))
        self.assertTrue(all(len(tree.get_children(group)) == 2 for group in tree.get_children()))
        self.assertEqual({first_path}, set(panel._bloat_archive_queue))
        self.assertEqual("normal", buttons["Review choices…"].cget("state"))

    def test_duplicate_folder_hints_sort_full_groups_and_keep_choices_at_minimum_size(self):
        root = self.create_root()
        callback_errors = mock.Mock()
        root.report_callback_exception = callback_errors
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, "Samples", "One-Shots", folder,
                                  f"same-{group:02}.wav"),
             "reason": "Near match", "size": 1, "modified_ns": 1, "evidence": "possible",
             "similar_group": f"Similar group {group + 1}: same-{group:02}.wav"}
            for group in range(52) for folder in ("Bass", "808 Sub Bass")
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        hints = {
            item["path"]: {
                "label": "Likely better folder" if index == 102 else "Other folder"
                         if index == 103 else "Not enough evidence",
                "detail": "Saved audio comparison favors Bass.",
                "rank": 0 if index == 102 else 2 if index == 103 else 3,
            }
            for index, item in enumerate(panel._bloat_review_candidates)
        }

        def start(_window, work, **_options):
            work()
            return mock.Mock()

        with mock.patch("tab_organize.gui_theme.start_background_job", side_effect=start), \
                mock.patch("tab_organize.sound_match_dialog.sound_match.duplicate_folder_hints",
                           return_value=hints) as compare, \
                mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            self.addCleanup(lambda: window.winfo_exists() and window.destroy())
            window.geometry("%dx%d" % window.minsize())

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            tree = next(w for w in descendants(window) if isinstance(w, ttk.Treeview))
            deadline = time.time() + 3
            while time.time() < deadline:
                root.update()
                if any(tree.set(row, "folder_fit") == "Not enough evidence"
                       for group in tree.get_children() for row in tree.get_children(group)):
                    break
                time.sleep(0.01)
            self.assertEqual(1, compare.call_count)
            self.assertFalse(panel._bloat_archive_queue)
            self.assertFalse(panel._bloat_favorite_queue)
            first = tree.get_children(tree.get_children()[0])[0]
            path = tree.set(first, "path")
            tree.selection_set(first)
            buttons = {w.cget("text"): w for w in descendants(window) if isinstance(w, tk.Button)}
            self.invoke_sound_action(window, 'Mark for quarantine')
            root.update()
            self.assertEqual({path}, set(panel._bloat_archive_queue))
            tree.tk.call(tree.heading("folder_fit", "command"))
            root.update()
            first_group = tree.get_children()[0]
            self.assertIn("same-51.wav", tree.set(tree.get_children(first_group)[0], "path"))
            self.assertEqual("Likely better folder",
                             tree.set(tree.get_children(first_group)[0], "folder_fit"))
            self.assertEqual({path}, set(panel._bloat_archive_queue))
            self.assertEqual(1, compare.call_count)
            self.assertGreater(tree.winfo_height(), 30)
            for label in ("Review choices…", "Close",
                          "Expand all", "Collapse all", "Select expanded sounds"):
                control = buttons[label]
                self.assertTrue(control.winfo_ismapped(), label)
                self.assertGreaterEqual(control.winfo_width(), control.winfo_reqwidth(), label)
                self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                     window.winfo_rootx() + window.winfo_width(), label)
                self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                     window.winfo_rooty() + window.winfo_height(), label)
            callback_errors.assert_not_called()

    def test_duplicate_singletons_retire_after_moves_without_dropping_pending_or_unverified_sounds(self):
        root = self.create_root()
        panel = ttk.Frame(root)

        def candidate(name, group, **extra):
            path = os.path.join(self.temp_dir.name, name + ".wav")
            with open(path, "wb") as handle:
                handle.write(b"unchanged sound")
            return {"path": path, "similar_group": group, "evidence": "possible",
                    "reason": "Near match", "size": 15, "modified_ns": 1, **extra}

        resolved = [candidate(name, "Similar group 1") for name in ("moved", "remaining")]
        active = [candidate(name, "Similar group 2") for name in ("active-a", "active-b")]
        marked = [candidate(name, "Similar group 3") for name in ("marked-moved", "marked")]
        uncertain = [candidate("uncertain-moved", "Similar group 4"),
                     candidate("uncertain", "Similar group 4", verification_pending=True)]
        exact = candidate("exact-copy", None, evidence="exact")
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple((*resolved, *active, *marked, *uncertain, exact))
        panel._bloat_archive_queue = {marked[1]["path"]: marked[1]}
        panel._bloat_favorite_queue = {}
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {
            item["path"]: (item["size"], item["modified_ns"]) for item in panel._bloat_review_candidates
        }
        moved = tuple(item["path"] for item in (resolved[0], marked[0], uncertain[0]))
        removed = OrganizeTab._remove_bloat_moved_paths(panel, moved)
        self.assertEqual({os.path.normcase(path) for path in moved}, removed)
        remaining = {item["path"]: item for item in panel._bloat_review_candidates}
        self.assertNotIn(resolved[1]["path"], remaining)
        self.assertTrue(os.path.isfile(resolved[1]["path"]))
        self.assertEqual({marked[1]["path"]}, set(panel._bloat_archive_queue))
        self.assertTrue(remaining[marked[1]["path"]]["comparison_unavailable"])
        self.assertTrue(remaining[uncertain[1]["path"]]["comparison_unavailable"])
        self.assertIn(exact["path"], remaining)
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        near = [row for row in tree.get_children() if tree.item(row, "text").startswith("Near group")]
        self.assertEqual(1, len(near))
        self.assertEqual(2, len(tree.get_children(near[0])))
        pending = [row for row in tree.get_children() if tree.item(row, "text").startswith("Needs attention")]
        self.assertEqual(2, len(pending))
        self.assertEqual({marked[1]["path"]}, set(panel._bloat_archive_queue))
        panel._bloat_archive_queue.clear()
        root.event_generate("<<ClutterReviewChanged>>", when="tail")
        root.update()
        self.assertNotIn(marked[1]["path"], {item["path"] for item in panel._bloat_review_candidates})
        self.assertTrue(os.path.isfile(marked[1]["path"]))
        self.assertIn(uncertain[1]["path"], {item["path"] for item in panel._bloat_review_candidates})

    def test_duplicate_filter_does_not_retire_a_group_with_two_underlying_sounds(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, name), "reason": "Near match",
             "size": 1, "modified_ns": 1, "evidence": "possible", "similar_group": "Similar group 1"}
            for name in ("first.wav", "second.wav")
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        search = next(child for child in descendants(window) if type(child) is tk.Entry)
        search.insert(0, "first.wav")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            root.update()
            if len(tree.get_children()) == 1 and "1 of 2" in tree.item(tree.get_children()[0], "text"):
                break
            time.sleep(0.01)
        self.assertIn("1 of 2", tree.item(tree.get_children()[0], "text"))
        self.assertEqual(2, len(panel._bloat_review_candidates))

    def test_duplicate_similarity_sorts_complete_groups_before_paging(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        candidates = []
        for index in range(52):
            anchor = os.path.join(self.temp_dir.name, f"anchor-{index:02}.wav")
            partner = os.path.join(self.temp_dir.name, f"partner-{index:02}.wav")
            score = 0.981 + index / 10000
            for path, similarity in ((anchor, None), (partner, score)):
                candidates.append({
                    "path": path, "reason": "Near match", "size": 1, "modified_ns": 1,
                    "evidence": "possible", "similar_group": f"Similar group {index + 1}",
                    "similarity_reference": anchor, "similarity_score": similarity,
                })
        unknown = [
            {"path": os.path.join(self.temp_dir.name, name), "reason": "Old near match",
             "size": 1, "modified_ns": 1, "evidence": "possible", "similar_group": "Similar group 53"}
            for name in ("old-a.wav", "old-b.wav")
        ]
        candidates.extend(unknown)
        candidates.append({
            "path": os.path.join(self.temp_dir.name, "exact.wav"), "reason": "Exact",
            "size": 1, "modified_ns": 1, "evidence": "exact",
        })
        panel._bloat_review_candidates = tuple(candidates)
        panel._bloat_archive_queue = {candidates[1]["path"]: candidates[1]}
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        tree.tk.call(tree.heading("similarity", "command"))
        root.update()
        group = tree.get_children()[0]
        self.assertIn("anchor-51.wav", tree.set(group, "filename"))
        self.assertEqual("98.6% min", tree.set(group, "similarity"))
        children = tree.get_children(group)
        self.assertEqual({"Reference", "98.6%"}, {tree.set(row, "similarity") for row in children})
        self.assertEqual({candidates[1]["path"]}, set(panel._bloat_archive_queue))
        tree.tk.call(tree.heading("similarity", "command"))
        root.update()
        group = tree.get_children()[0]
        self.assertIn("anchor-00.wav", tree.set(group, "filename"))
        self.assertEqual("98.1% min", tree.set(group, "similarity"))
        next_page = next(child for child in descendants(window)
                         if isinstance(child, tk.Button) and child.cget("text") == "Next")
        next_page.invoke()
        root.update()
        remaining = tree.get_children()
        self.assertEqual(["—", "Exact"], [tree.set(row, "similarity") for row in remaining[-2:]])

    def test_duplicate_similarity_becomes_unknown_when_reference_leaves_the_group(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        paths = [os.path.join(self.temp_dir.name, name) for name in ("anchor.wav", "a.wav", "b.wav")]
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Near match", "size": 1, "modified_ns": 1,
             "evidence": "possible", "similar_group": "Similar group 1",
             "similarity_reference": paths[0], "similarity_score": score}
            for path, score in zip(paths, (None, 0.985, 0.99))
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        self.assertEqual("98.5% min", tree.set(tree.get_children()[0], "similarity"))
        panel._bloat_review_candidates = panel._bloat_review_candidates[1:]
        root.event_generate("<<ClutterReviewChanged>>", when="tail")
        root.update()
        group = tree.get_children()[0]
        self.assertEqual("—", tree.set(group, "similarity"))
        self.assertEqual({"—"}, {tree.set(row, "similarity") for row in tree.get_children(group)})

    def test_duplicate_review_can_hide_saved_favorites_without_losing_marks_or_selection(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        paths = [os.path.join(self.temp_dir.name, name)
                 for name in ("saved.wav", "ordinary.wav", "pending.wav")]
        for path in paths:
            with open(path, "wb") as stream:
                stream.write(b"audio")
            sorter_engine.index_asset(
                path, self.temp_dir.name, "test", 1.0,
                ["favorite"] if path == paths[0] else [],
            )
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Near match", "size": 5, "modified_ns": 1,
             "evidence": "possible", "similar_group": "Similar group 1",
             "similarity_reference": paths[0], "similarity_score": score}
            for path, score in zip(paths, (None, 0.985, 0.99))
        )
        panel._bloat_archive_queue = {paths[1]: panel._bloat_review_candidates[1]}
        panel._bloat_favorite_queue = {paths[2]: panel._bloat_review_candidates[2]}
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        window.geometry("%dx%d" % window.minsize())
        root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        checkbox = next(child for child in descendants(window)
                        if isinstance(child, tk.Checkbutton) and child.cget("text") == "Hide Favorites")
        self.assertTrue(checkbox.winfo_ismapped())
        self.assertGreaterEqual(checkbox.winfo_width(), checkbox.winfo_reqwidth())
        self.assertLessEqual(checkbox.winfo_rootx() + checkbox.winfo_width(),
                             window.winfo_rootx() + window.winfo_width())
        before_sound = sum(tree.column(column, "width")
                           for column in ("#0", "favorite", "checked", "similarity"))
        self.assertGreaterEqual(tree.winfo_width() - before_sound, 150)
        group = tree.get_children()[0]
        tree.item(group, open=True)
        saved = next(row for row in tree.get_children(group) if tree.set(row, "path") == paths[0])
        tree.selection_set(saved)
        checkbox.invoke()
        root.update()
        group = tree.get_children()[0]
        self.assertIn("2 of 3", tree.item(group, "text"))
        self.assertEqual("98.5% min", tree.set(group, "similarity"))
        self.assertIn("saved.wav", tree.set(group, "filename"))
        self.assertEqual(set(paths[1:]), {tree.set(row, "path") for row in tree.get_children(group)})
        self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
        self.assertEqual({paths[2]}, set(panel._bloat_favorite_queue))
        self.assertEqual(3, len(panel._bloat_review_candidates))
        sorter_engine.index_asset(paths[2], self.temp_dir.name, "test", 1.0, ["favorite"])
        root.event_generate("<<LibraryChanged>>", when="tail")
        root.update()
        group = tree.get_children()[0]
        self.assertEqual([paths[1]], [tree.set(row, "path") for row in tree.get_children(group)])
        checkbox.invoke()
        root.update()
        self.assertEqual(paths[0], tree.set(tree.selection()[0], "path"))
        self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
        self.assertEqual({paths[2]}, set(panel._bloat_favorite_queue))

    def test_folder_review_ignores_priorities_but_keeps_advanced_filters_and_marks(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "collection"
        panel._bloat_collection_root = self.temp_dir.name
        paths = [os.path.join(self.temp_dir.name, "Samples", "One-Shots", folder, name)
                 for folder, name in (("Kicks", "kick.wav"), ("Snares", "snare.wav"))]
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Listening", "size": 1, "modified_ns": 1,
             "evidence": "manual"} for path in paths
        )
        panel._bloat_archive_queue = {paths[0]: panel._bloat_review_candidates[0]}
        panel._bloat_candidate_paths = (paths[0],)
        panel._bloat_candidate_identities = {}
        priorities = {"One-Shots": {"Snares": "Review first"}, "Loops": {}}
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch.object(sorter_engine, "load_clutter_review_priorities",
                                  return_value=priorities) as load:
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        self.assertNotIn("priority", tree.cget("displaycolumns"))
        self.assertEqual(paths, [tree.set(row, "path") for row in tree.get_children()])
        self.assertFalse(any(isinstance(child, tk.Button) and child.cget("text") == "Review priorities"
                             and child.winfo_ismapped() for child in descendants(window)))
        load.assert_not_called()
        advanced = next(child for child in descendants(window)
                        if isinstance(child, tk.Button) and child.cget("text") == "Advanced filters")
        advanced.invoke()
        root.update()
        self.assertEqual("Hide advanced filters", advanced.cget("text"))
        advanced_frame = next(child for child in descendants(window)
                              if isinstance(child, tk.LabelFrame) and child.cget("text") == "Advanced filters")
        folder_entry = next(child for child in advanced_frame.winfo_children()
                            if isinstance(child, tk.Entry))
        folder_entry.insert(0, "Snares")
        apply_button = next(child for child in descendants(advanced_frame)
                            if isinstance(child, tk.Button) and child.cget("text") == "Apply filters")
        apply_button.invoke()
        root.update()
        self.assertEqual([paths[1]], [tree.set(row, "path") for row in tree.get_children()])
        self.assertEqual({paths[0]}, set(panel._bloat_archive_queue))

    def test_folder_review_shows_protected_favorites_without_staging_them(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "collection"
        panel._bloat_collection_root = self.temp_dir.name
        paths = [os.path.join(self.temp_dir.name, name)
                 for name in ("saved.wav", "ordinary.wav", "pending.wav")]
        for path in paths:
            with open(path, "wb") as stream:
                stream.write(b"audio")
            sorter_engine.index_asset(path, self.temp_dir.name, "test", 1.0,
                                      ["favorite"] if path == paths[0] else [])
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Listening", "size": 5, "modified_ns": 1,
             "evidence": "manual"} for path in paths
        )
        panel._bloat_archive_queue = {paths[0]: panel._bloat_review_candidates[0]}
        panel._bloat_favorite_queue = {paths[2]: panel._bloat_review_candidates[2]}
        panel._bloat_candidate_paths = (paths[0],)
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        window.geometry("%dx%d" % window.minsize())
        root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        checkbox = next(child for child in descendants(window)
                        if isinstance(child, tk.Checkbutton) and child.cget("text") == "Show Favorites")
        self.assertTrue(checkbox.winfo_ismapped())
        self.assertGreaterEqual(checkbox.winfo_width(), checkbox.winfo_reqwidth())
        self.assertLessEqual(checkbox.winfo_rootx() + checkbox.winfo_width(),
                             window.winfo_rootx() + window.winfo_width())
        self.assertEqual(set(paths[1:]), {tree.set(row, "path") for row in tree.get_children()})
        self.assertEqual({}, panel._bloat_archive_queue)
        self.assertEqual({paths[2]}, set(panel._bloat_favorite_queue))
        checkbox.invoke()
        root.update()
        rows = {tree.set(row, "path"): row for row in tree.get_children()}
        self.assertEqual(set(paths), set(rows))
        tree.see(rows[paths[0]])
        root.update_idletasks()
        for column in ("favorite", "checked"):
            x, y, width, height = tree.bbox(rows[paths[0]], column)
            tree.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
        self.assertNotIn(paths[0], panel._bloat_archive_queue)
        self.assertNotIn(paths[0], panel._bloat_favorite_queue)
        tree.selection_set((rows[paths[0]], rows[paths[1]]))
        self.invoke_sound_action(window, "Mark for quarantine")
        self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
        tree.selection_set((rows[paths[0]], rows[paths[1]]))
        self.invoke_sound_action(window, "Mark for quarantine")
        self.assertEqual({}, panel._bloat_archive_queue)
        tree.selection_set((rows[paths[0]], rows[paths[1]]))
        self.invoke_sound_action(window, "Mark Favorite")
        self.assertNotIn(paths[0], panel._bloat_favorite_queue)
        self.assertIn(paths[1], panel._bloat_favorite_queue)
        sorter_engine.index_asset(paths[1], self.temp_dir.name, "test", 1.0, ["favorite"])
        root.event_generate("<<LibraryChanged>>", when="tail")
        root.update()
        self.assertNotIn(paths[1], panel._bloat_favorite_queue)
        self.assertEqual(3, len(panel._bloat_review_candidates))
        checkbox.invoke()
        root.update()
        self.assertEqual([paths[2]], [tree.set(row, "path") for row in tree.get_children()])
        self.assertEqual({paths[2]}, set(panel._bloat_favorite_queue))
        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=OSError("index unavailable")), \
                mock.patch("tab_organize.show_notice") as notice:
            checkbox.invoke()
            self.assertIn("index unavailable", notice.call_args.args[2])
            review = next(child for child in descendants(window)
                          if isinstance(child, tk.Button) and child.cget("text") == "Review choices…")
            with mock.patch("tab_organize.open_review_choices") as choices:
                review.invoke()
                choices.assert_not_called()
        self.assertEqual({paths[2]}, set(panel._bloat_favorite_queue))

    def test_folder_favorites_filter_applies_before_pagination(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "collection"
        panel._bloat_collection_root = self.temp_dir.name
        paths = [os.path.join(self.temp_dir.name, f"sound-{index:03}.wav") for index in range(501)]
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Listening", "size": 1, "modified_ns": 1,
             "evidence": "manual"} for path in paths
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch.object(sorter_engine, "list_indexed_assets", return_value=[paths[0]]):
            OrganizeTab.open_bloat_review(panel)
            root.update()
            window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
            self.addCleanup(lambda: window.winfo_exists() and window.destroy())

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
            checkbox = next(child for child in descendants(window)
                            if isinstance(child, tk.Checkbutton) and child.cget("text") == "Show Favorites")
            self.assertEqual(500, len(tree.get_children()))
            self.assertNotIn(paths[0], {tree.set(row, "path") for row in tree.get_children()})
            checkbox.invoke()
            root.update()
            next_page = next(child for child in descendants(window)
                             if isinstance(child, tk.Button) and child.cget("text") == "Next")
            self.assertTrue(next_page.winfo_ismapped())
            next_page.invoke()
            root.update()
            self.assertEqual(1, len(tree.get_children()))
            checkbox.invoke()
            root.update()
            self.assertEqual(500, len(tree.get_children()))

    def test_folder_with_only_favorites_opens_for_optional_listening(self):
        root = self.create_root()
        workflow = AddOrganizeTab(root)
        workflow.pack(fill="both", expand=True)
        panel = workflow.organize_panel
        sound = os.path.join(self.temp_dir.name, "saved.wav")
        with open(sound, "wb") as stream:
            stream.write(b"audio")
        sorter_engine.index_asset(sound, self.temp_dir.name, "test", 1.0, ["favorite"])
        with mock.patch("tab_organize.filedialog.askdirectory", return_value=self.temp_dir.name), \
                mock.patch.object(panel, "open_bloat_review") as review:
            panel.open_folder_review()
            deadline = time.monotonic() + 5
            while panel._folder_review_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(panel._folder_review_queue)
            review.assert_called_once()
            self.assertEqual([sound], [item["path"] for item in panel._bloat_review_candidates])

    def test_duplicate_favorites_filter_reports_index_failures_without_hiding_results(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, name), "reason": "Near match",
             "size": 1, "modified_ns": 1, "evidence": "possible", "similar_group": "Similar group 1"}
            for name in ("first.wav", "second.wav")
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        checkbox = next(child for child in descendants(window)
                        if isinstance(child, tk.Checkbutton) and child.cget("text") == "Hide Favorites")
        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=OSError("index unavailable")), \
                mock.patch("tab_organize.show_notice") as notice:
            checkbox.invoke()
        self.assertIn("index unavailable", notice.call_args.args[2])
        self.assertEqual("0", str(checkbox.getvar(checkbox.cget("variable"))))
        self.assertEqual(2, len(tree.get_children(tree.get_children()[0])))

    def test_duplicate_folder_check_waits_stops_reports_failure_and_refreshes_without_changing_marks(self):
        from sound_match import Cancelled

        root = self.create_root()
        callback_errors = mock.Mock()
        root.report_callback_exception = callback_errors
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, folder, f"same-{group}.wav"),
             "reason": "Near match", "size": 1, "modified_ns": 1, "evidence": "possible",
             "similar_group": f"Similar group {group + 1}"}
            for group in range(2) for folder in ("Bass", "808 Sub Bass")
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        paths = tuple(item["path"] for item in panel._bloat_review_candidates)
        release = threading.Event()
        threads = []
        calls = []

        def start(_window, work, **_options):
            thread = threading.Thread(target=work)
            threads.append(thread)
            thread.start()
            return thread

        def compare(_groups, _library, *, cancel, progress):
            calls.append(True)
            if len(calls) == 1:
                progress(2, 4, "Comparing duplicate folders", {
                    paths[0]: {"label": "Likely better folder", "detail": "Live tags point to Bass.", "rank": 0},
                    paths[1]: {"label": "Other folder", "detail": "Live tags point to Bass.", "rank": 2},
                })
                release.wait(3)
                if cancel():
                    raise Cancelled()
            if len(calls) == 2:
                raise PermissionError("tag folder is unreadable")
            return {
                path: {"label": "Likely better folder" if index == 1 else "Other folder",
                       "detail": "Live tags point to 808 Sub Bass.", "rank": 0 if index == 1 else 2}
                for index, path in enumerate(paths)
            }

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def wait_for(predicate):
            deadline = time.time() + 3
            while time.time() < deadline and not predicate():
                root.update()
                time.sleep(0.01)
            self.assertTrue(predicate())

        with mock.patch("tab_organize.gui_theme.start_background_job", side_effect=start), \
                mock.patch("tab_organize.sound_match_dialog.sound_match.duplicate_folder_hints",
                           side_effect=compare), mock.patch("tab_organize.AudioPreview"):
            try:
                OrganizeTab.open_bloat_review(panel)
                window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
                window.geometry("%dx%d" % window.minsize())
                widgets = list(descendants(window))
                tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
                stop = next(w for w in widgets if isinstance(w, tk.Button)
                            and w.cget("text") == "Stop folder check")
                hint_label = next(w for w in widgets if isinstance(w, tk.Label)
                                  and str(w.cget("textvariable"))
                                  and w.master is stop.master)
                hint_text = lambda: root.getvar(hint_label.cget("textvariable"))
                row_for = lambda path: next(row for group in tree.get_children()
                                            for row in tree.get_children(group) if tree.set(row, "path") == path)
                wait_for(lambda: tree.set(row_for(paths[0]), "folder_fit") == "Likely better folder")
                self.assertTrue(stop.winfo_ismapped())
                self.assertGreater(tree.winfo_height(), 30)
                tree.selection_set(row_for(paths[1]))
                self.invoke_sound_action(window, 'Mark for quarantine')
                tree.selection_remove(*tree.selection())
                stop.invoke()
                release.set()
                wait_for(lambda: "Folder check stopped" in hint_text())
                self.assertEqual("Likely better folder", tree.set(row_for(paths[0]), "folder_fit"))
                self.assertEqual("Not checked", tree.set(row_for(paths[2]), "folder_fit"))
                root.event_generate("<<LibraryChanged>>", when="tail")
                wait_for(lambda: "Folder check failed" in hint_text())
                self.assertIn("unreadable", hint_text())
                self.assertEqual("Not checked", tree.set(row_for(paths[0]), "folder_fit"))
                root.event_generate("<<LibraryChanged>>", when="tail")
                wait_for(lambda: "Folder check complete" in hint_text())
                self.assertEqual("Likely better folder", tree.set(row_for(paths[1]), "folder_fit"))
                self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
                callback_errors.assert_not_called()
            finally:
                release.set()
                for thread in threads:
                    thread.join(5)
                if "window" in locals() and window.winfo_exists():
                    window.destroy()

    def test_review_advanced_filters_preserve_hidden_marks_and_explain_unknown_lengths(self):
        root = self.create_root()
        entries = (
            ("Bass", "a.wav", 1.0), ("Bass", "b.WAV", 2.0),
            ("Bass", "c.flac", 3.0), ("Leads", "d.wav", 8.0),
            ("Bass", "unknown.wav", None), ("Bass", "f.wav", 4.0),
        )
        candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, folder, name),
             "reason": "Useful clutter detail", "size": 1, "modified_ns": 1,
             "decision": None, "evidence": "possible", "similar_group": "Similar group 1: a.wav"}
            for folder, name, _seconds in entries
        )
        durations = {item["path"]: entry[2] for item, entry in zip(candidates, entries)}

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        for scope in ("clutter", "duplicates"):
            with self.subTest(scope=scope), \
                    mock.patch("audio_duration.scan_durations", return_value=durations), \
                    mock.patch("tab_organize.AudioPreview"):
                panel = ttk.Frame(root)
                panel._bloat_review_scope = scope
                panel._bloat_review_candidates = candidates
                panel._bloat_candidate_paths = ()
                panel._bloat_candidate_identities = {}
                OrganizeTab.open_bloat_review(panel)
                root.update()
                window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
                self.addCleanup(lambda w=window: w.winfo_exists() and w.destroy())
                widgets = list(descendants(window))
                tree = next(child for child in widgets if isinstance(child, ttk.Treeview))
                buttons = {child.cget("text"): child for child in widgets if isinstance(child, tk.Button)}
                advanced = next(child for child in widgets if isinstance(child, tk.LabelFrame)
                                and child.cget("text") == "Advanced filters")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    root.update()
                    sound_rows = (tuple(child for group in tree.get_children()
                                        for child in tree.get_children(group))
                                  if scope == "duplicates" else tree.get_children())
                    if all(tree.set(row, "length") != "—" for row in sound_rows
                           if tree.set(row, "filename") != "unknown.wav"):
                        break
                    time.sleep(0.01)
                self.assertNotIn("category", tree.cget("displaycolumns"))
                self.assertEqual(scope == "clutter", "reason" in tree.cget("displaycolumns"))
                if scope == "duplicates":
                    tree.item(tree.get_children()[0], open=True)
                marked = next(row for row in sound_rows if tree.set(row, "filename") == "a.wav")
                tree.selection_set(marked)
                self.invoke_sound_action(window, 'Mark for quarantine')
                buttons["Advanced filters"].invoke()
                fields = {(int(child.grid_info()["row"]), int(child.grid_info()["column"])): child
                          for child in advanced.winfo_children() if isinstance(child, tk.Entry)}
                fields[(0, 1)].insert(0, "BASS")
                fields[(1, 1)].insert(0, "2")
                fields[(1, 3)].insert(0, "4")
                next(child for child in advanced.winfo_children()
                     if isinstance(child, ttk.Combobox)).set(".wav")
                buttons["Apply filters"].invoke()
                root.update()
                filtered_rows = (tuple(child for group in tree.get_children()
                                       for child in tree.get_children(group))
                                 if scope == "duplicates" else tree.get_children())
                self.assertEqual({"b.WAV", "f.wav", "unknown.wav"},
                                 {tree.set(row, "filename") for row in filtered_rows})
                self.assertEqual({candidates[0]["path"]}, set(panel._bloat_archive_queue))
                if scope == "duplicates":
                    self.assertIn("3 of 6", tree.item(tree.get_children()[0], "text"))
                self.assertTrue(any("1 sound(s) with unknown lengths remain visible" in child.cget("text")
                                    for child in widgets if isinstance(child, tk.Label)))
                fields[(1, 1)].delete(0, "end")
                fields[(1, 1)].insert(0, "not a length")
                buttons["Apply filters"].invoke()
                self.assertTrue(any("enter seconds" in child.cget("text")
                                    for child in widgets if isinstance(child, tk.Label)))
                self.assertTrue(all(tree.exists(row) for row in filtered_rows))
                fields[(1, 1)].delete(0, "end")
                fields[(1, 1)].insert(0, "nan")
                buttons["Apply filters"].invoke()
                self.assertTrue(any("Could not apply filters" in child.cget("text")
                                    for child in widgets if isinstance(child, tk.Label)))
                self.assertTrue(all(tree.exists(row) for row in filtered_rows))
                fields[(1, 1)].delete(0, "end")
                fields[(1, 1)].insert(0, "5")
                buttons["Apply filters"].invoke()
                self.assertTrue(any("cannot exceed" in child.cget("text")
                                    for child in widgets if isinstance(child, tk.Label)))
                window.geometry("640x400")
                root.update()
                self.assertGreater(tree.winfo_height(), 30)
                for field in fields.values():
                    self.assertLessEqual(field.winfo_rootx() + field.winfo_width(),
                                         window.winfo_rootx() + window.winfo_width())
                buttons["Reset advanced filters"].invoke()
                restored_rows = (tuple(child for group in tree.get_children()
                                       for child in tree.get_children(group))
                                 if scope == "duplicates" else tree.get_children())
                self.assertEqual(6, len(restored_rows))
                self.assertEqual({candidates[0]["path"]}, set(panel._bloat_archive_queue))
                window.destroy()

    def test_duplicate_exact_groups_use_keeper_not_one_catch_all_section(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"copy-{group}-{member}.wav"),
             "reason": "Exact content duplicate", "size": 1, "modified_ns": 1,
             "decision": None, "evidence": "exact"}
            for group in range(2) for member in ("a", "b")
        )
        panel._bloat_duplicate_keepers = {
            item["path"]: os.path.join(self.temp_dir.name, f"original-{index // 2}.wav")
            for index, item in enumerate(panel._bloat_review_candidates)
        }
        panel._bloat_archive_queue = {
            item["path"]: item for item in panel._bloat_review_candidates
        }
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        tree = next(child for frame in window.winfo_children() for child in frame.winfo_children()
                    if isinstance(child, ttk.Treeview))
        self.assertEqual(2, len(tree.get_children()))
        for group in tree.get_children():
            self.assertIn("Exact group", tree.item(group, "text"))
            children = tree.get_children(group)
            self.assertEqual(2, len(children))
            self.assertTrue(all(tree.set(row, "checked") == "[x]" for row in children))
        self.assertEqual(4, len(panel._bloat_archive_queue))

    def test_duplicate_priorities_keep_near_partners_visible_and_exact_marks_unchanged(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = "duplicates"
        entries = (
            ("Sound Fx", "first.wav", "Similar group 1: first.wav"),
            ("Foley", "partner.wav", "Similar group 1: first.wav"),
            ("Foley", "last-a.wav", "Similar group 2: last-a.wav"),
            ("Foley", "last-b.wav", "Similar group 2: last-a.wav"),
            ("Foley", "exact.wav", None),
        )
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, "Samples", "One-Shots", folder, name),
             "reason": "Fixture", "size": 1, "modified_ns": 1, "decision": None,
             "evidence": "near" if group else "exact",
             "tags": ["favorite"] if name == "partner.wav" else [],
             **({"similar_group": group} if group else {})}
            for folder, name, group in entries
        )
        exact = panel._bloat_review_candidates[-1]
        panel._bloat_archive_queue = {exact["path"]: exact}
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        sorter_engine.save_clutter_review_priorities(
            clutter_priorities.starter(), expected=sorter_engine.load_clutter_review_priorities(),
        )
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(child for child in panel.winfo_children() if isinstance(child, tk.Toplevel))
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        tree = next(child for child in descendants(window) if isinstance(child, ttk.Treeview))
        priority_filter = next(child for child in descendants(window) if isinstance(child, ttk.Combobox)
                               and tuple(child.cget("values"))[0] == clutter_priorities.ALL_PRIORITIES)
        priority_filter.set("Review first")
        priority_filter.event_generate("<<ComboboxSelected>>")
        root.update()
        rows = tuple(row for group in tree.get_children() for row in tree.get_children(group))
        self.assertEqual({"first.wav", "partner.wav"},
                         {tree.set(row, "filename") for row in rows})
        self.assertTrue(all(tree.set(row, "priority") == "Review first" for row in rows))
        self.assertTrue(all(tree.set(row, "checked") == "[ ]" for row in rows))
        self.assertEqual({exact["path"]: exact}, panel._bloat_archive_queue)
        review_button = next(child for child in descendants(window)
                             if isinstance(child, tk.Button) and child.cget("text") == "Review choices…")
        self.assertEqual("normal", review_button.cget("state"))
        priority_filter.set("Review last")
        priority_filter.event_generate("<<ComboboxSelected>>")
        root.update()
        rows = tuple(row for group in tree.get_children() for row in tree.get_children(group))
        self.assertEqual({"last-a.wav", "last-b.wav", "exact.wav"},
                         {tree.set(row, "filename") for row in rows})
        exact_row = next(row for row in rows if tree.set(row, "filename") == "exact.wav")
        self.assertEqual("[x]", tree.set(exact_row, "checked"))

    def test_bloat_review_sorts_all_candidates_before_paging(self):
        for scope in ("clutter", "collection"):
            with self.subTest(scope=scope):
                self._check_review_sorting(scope)

    def _check_review_sorting(self, scope):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = scope
        panel._bloat_collection_root = self.temp_dir.name
        panel._bloat_review_candidates = tuple(
            {
                "path": os.path.join(self.temp_dir.name, f"sample-{index:03}.wav"),
                "reason": f"reason-{501 - index:03}", "size": 1,
                "modified_ns": 1, "decision": None,
            }
            for index in range(502)
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        OrganizeTab.open_bloat_review(panel)
        root.update()
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        previous = next(w for w in widgets if w.winfo_class() == "Button"
                        and w.cget("text") == "Previous")
        next_page = next(w for w in widgets if w.winfo_class() == "Button"
                         and w.cget("text") == "Next")
        archive = next(w for w in widgets if w.winfo_class() == "Button"
                       and w.cget("text").startswith("Review choices"))
        self.assertEqual("disabled", previous.cget("state"))
        self.assertEqual("normal", next_page.cget("state"))
        self.assertEqual("disabled", archive.cget("state"))
        self.assertEqual(gui_theme.THEME["btn_secondary"], archive.cget("bg"))
        for expected, turn in ((500, next_page), (2, previous)):
            self.invoke_sound_action(window, "Select all on page")
            root.update()
            self.assertEqual(expected, len(tree.selection()))
            self.assertFalse(panel.__dict__.get("_bloat_archive_queue"))
            self.assertFalse(panel.__dict__.get("_bloat_favorite_queue"))
            self.assertEqual("disabled", archive.cget("state"))
            tree.selection_remove(*tree.selection())
            root.update()
            turn.invoke()
            root.update()
        tree.selection_set("0")
        self.invoke_sound_action(window, 'Mark for quarantine')
        self.assertEqual("normal", archive.cget("state"))
        self.assertEqual(gui_theme.THEME["btn_primary"], archive.cget("bg"))
        tree.selection_remove(*tree.selection())
        tree.tk.call(tree.heading("reason", "command"))
        self.assertEqual("reason-000", tree.set("0", "reason"))
        self.assertEqual("reason-499", tree.set("499", "reason"))
        self.assertEqual("sample-501.wav", tree.set("0", "filename"))
        tree.selection_set("0")
        tree.tk.call(tree.heading("filename", "command"))
        self.assertEqual((), tree.selection())
        next_page.invoke()
        self.assertEqual("normal", previous.cget("state"))
        self.assertEqual("disabled", next_page.cget("state"))
        self.assertEqual("normal", archive.cget("state"))
        self.assertEqual("sample-501.wav", tree.set(tree.selection()[0], "filename"))
        previous.invoke()
        self.assertEqual("disabled", previous.cget("state"))
        self.assertEqual("[x]", tree.set("0", "checked"))
        next_page.invoke()
        self.assertEqual("sample-501.wav", tree.set(tree.selection()[0], "filename"))
        window.destroy()

    def test_bloat_review_sorts_lengths_across_pages_without_losing_choices(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"sample-{index:03}.wav"),
             "reason": "Review", "size": 1, "modified_ns": 1}
            for index in range(502)
        )
        panel._bloat_review_candidates = candidates
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        durations = {item["path"]: (None if index == 501 else float(501 - index))
                     for index, item in enumerate(candidates)}
        with mock.patch("audio_duration.scan_durations", return_value=durations), \
                mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
            deadline = time.monotonic() + 5
            while tree.set("0", "length") == "—" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual("8:21.0", tree.set("0", "length"))
            tree.selection_set("0")
            self.invoke_sound_action(window, 'Mark for quarantine')
            tree.tk.call(tree.heading("length", "command"))
            self.assertEqual("sample-500.wav", tree.set("0", "filename"))
            self.assertEqual("0:01.0", tree.set("0", "length"))
            next(w for w in widgets if w.winfo_class() == "Button"
                 and w.cget("text") == "Next").invoke()
            self.assertEqual("[x]", tree.set("500", "checked"))
            self.assertEqual("—", tree.set("501", "length"))
            tree.tk.call(tree.heading("length", "command"))
            self.assertEqual("sample-000.wav", tree.set("0", "filename"))
            self.assertEqual("[x]", tree.set("0", "checked"))
            marked = frozenset(
                os.path.normcase(os.path.abspath(candidates[index]["path"])) for index in (501, 7)
            )
            with mock.patch("sound_match.fingerprinted_paths", return_value=marked):
                tree.tk.call(tree.heading("#0", "command"))
                self.assertEqual("^", tree.heading("#0", "text"))
                self.assertEqual("Length <>", tree.heading("length", "text"))
                self.assertEqual(["sample-007.wav", "sample-501.wav", "sample-000.wav"],
                                 [tree.set(str(index), "filename") for index in range(3)])
                self.assertTrue(tree.item("0", "image"))
                self.assertFalse(tree.item("2", "image"))
                self.assertEqual("[x]", tree.set("2", "checked"))
                tree.tk.call(tree.heading("#0", "command"))
                self.assertEqual("v", tree.heading("#0", "text"))
                self.assertEqual("sample-000.wav", tree.set("0", "filename"))
                next(w for w in widgets if w.winfo_class() == "Button"
                     and w.cget("text") == "Next").invoke()
                self.assertEqual(["sample-007.wav", "sample-501.wav"],
                                 [tree.set(str(index), "filename") for index in (500, 501)])
            window.destroy()

    def test_bloat_review_keeps_scroll_when_marking_a_sorted_list(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"sample-{index:03}.wav"),
             "reason": "review", "size": 1, "modified_ns": 1}
            for index in range(100)
        )
        panel._bloat_review_candidates = candidates
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with mock.patch("tab_organize.AudioPreview"):
            OrganizeTab.open_bloat_review(panel)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            root.update()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            tree.tk.call(tree.heading("checked", "command"))
            tree.focus("0")
            tree.selection_set("60", "61")
            tree.yview_moveto(0.55)
            tree.xview_moveto(0.3)
            root.update()
            vertical, horizontal = tree.yview()[0], tree.xview()[0]
            self.assertGreater(vertical, 0.4)
            rows = tree.get_children()
            top_path = tree.set(rows[round(vertical * len(rows))], "path")
            self.invoke_sound_action(window, "Mark for quarantine")
            root.update()
            rows = tree.get_children()
            self.assertEqual(top_path, tree.set(rows[round(tree.yview()[0] * len(rows))], "path"))
            self.assertAlmostEqual(horizontal, tree.xview()[0], delta=0.015)
            self.assertEqual({candidates[60]["path"], candidates[61]["path"]},
                             {tree.set(item, "path") for item in tree.selection()})
            self.assertEqual({candidates[60]["path"], candidates[61]["path"]},
                             set(panel._bloat_archive_queue))
            self.assertEqual(100, len(panel._bloat_review_candidates))
            window.destroy()

    def test_clutter_tag_and_placement_handoffs_keep_marks_and_restore_owner(self):
        root = self.create_root()
        panel = ttk.Frame(root)
        paths = tuple(os.path.join(self.temp_dir.name, name) for name in ("one.wav", "two.wav"))
        panel._bloat_review_candidates = tuple(
            {"path": path, "reason": "Uncertain placement", "size": 1, "modified_ns": 1}
            for path in paths
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        browser = mock.Mock()
        browser._live_batch_dialog = None
        root.tags_panel = browser

        def open_tags(selected):
            browser._live_batch_dialog = tk.Toplevel(root)

        browser._open_live_batch.side_effect = open_tags
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch("tab_organize.sound_match_dialog.ListeningWindow") as review:
            review.side_effect = lambda _browser, **kwargs: tk.Toplevel(kwargs["parent"])
            OrganizeTab.open_bloat_review(panel)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            root.update()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
            buttons = {w.cget("text"): w for w in widgets if isinstance(w, tk.Button)}
            tree.selection_set("0", "1")
            root.update()
            self.invoke_sound_action(window, 'Mark for quarantine')
            marks = set(panel._bloat_archive_queue)
            self.invoke_sound_action(window, "Edit Live tags…")
            browser._open_live_batch.assert_called_once_with(paths)
            editor = browser._live_batch_dialog
            self.assertIs(window, editor._dialog_owner)
            self.assertIs(editor, editor.grab_current())
            self.assertEqual("disabled", buttons["Review placement…"].cget("state"))
            editor.destroy()
            browser._live_batch_dialog = None
            root.update()
            if os.name == "nt":
                self.assertIsNone(window.grab_current())
                self.assertTrue(root.attributes("-disabled"))
            else:
                self.assertIs(window, window.grab_current())
            self.assertEqual(marks, set(panel._bloat_archive_queue))
            self.assertEqual(set(paths), {tree.set(iid, "path") for iid in tree.selection()})

            buttons["Review placement…"].invoke()
            self.assertEqual(paths, review.call_args.kwargs["paths"])
            self.assertIs(window, review.call_args.kwargs["parent"])
            placement = next(w for w in window.winfo_children() if isinstance(w, tk.Toplevel))
            self.assertIs(placement, placement.grab_current())
            review.call_args.kwargs["on_moved"]((paths[0],))
            placement.destroy()
            root.update()
            if os.name == "nt":
                self.assertIsNone(window.grab_current())
                self.assertTrue(root.attributes("-disabled"))
            else:
                self.assertIs(window, window.grab_current())
            self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
            self.assertEqual([paths[1]], [item["path"] for item in panel._bloat_review_candidates])
            window.destroy()

    @unittest.skipUnless(os.name == "nt", "Windows title-bar regression")
    def test_sample_reviews_can_minimize_without_a_grab_and_keep_owner_blocked(self):
        root = self.create_root()
        panel = OrganizeTab(root, None)
        path = os.path.join(self.temp_dir.name, "review.wav")
        with open(path, "wb") as handle:
            handle.write(b"audio")
        info = os.stat(path)
        candidate = {"path": path, "reason": "review", "size": info.st_size,
                     "modified_ns": info.st_mtime_ns}
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch("audio_duration.scan_durations", return_value={}), \
                mock.patch.object(sorter_engine, "list_indexed_assets", return_value=[]):
            for scope in ("collection", "clutter", "duplicates"):
                with self.subTest(scope=scope):
                    panel._bloat_review_scope = scope
                    panel._bloat_review_candidates = (candidate,)
                    panel._bloat_archive_queue = {path: candidate}
                    panel.open_bloat_review()
                    window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
                    root.update()
                    self.assertIsNone(window.grab_current(),
                                      "Tk ignores native minimize commands while a review has a grab")
                    self.assertTrue(root.attributes("-disabled"))
                    window.iconify()
                    root.update()
                    self.assertEqual("iconic", window.state())
                    self.assertTrue(root.attributes("-disabled"))
                    window.deiconify()
                    root.update()
                    self.assertEqual("normal", window.state())
                    self.assertIsNone(window.grab_current())
                    self.assertEqual({path}, set(panel._bloat_archive_queue))
                    window.destroy()
                    root.update()
                    self.assertFalse(root.attributes("-disabled"))
            root.attributes("-disabled", True)
            panel.open_bloat_review()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            window.destroy()
            self.assertTrue(root.attributes("-disabled"), "Preserve an already-disabled owner")
            root.attributes("-disabled", False)

    def test_bloat_review_buttons_remain_visible_at_minimum_size(self):
        for scope in ("clutter", "collection"):
            with self.subTest(scope=scope):
                self._check_review_minimum(scope)

    def _check_review_minimum(self, scope):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        panel = ttk.Frame(root)
        panel._bloat_review_scope = scope
        panel._bloat_collection_root = os.path.join(self.temp_dir.name, "Descriptive folder name" * 4)
        panel._bloat_review_candidates = ({
            "path": os.path.join(self.temp_dir.name, "sample.wav"),
            "reason": "review", "size": 1, "modified_ns": 1, "decision": None,
            "similar_group": "Similar group 1: sample.wav",
        },)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                OrganizeTab.open_bloat_review(panel)
                window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
                window.geometry("640x400")
                root.update()

                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)

                waveform = next(
                    widget for widget in descendants(window)
                    if isinstance(widget, tk.Canvas) and int(widget.cget("height")) == 34
                )
                self.assertTrue(waveform.winfo_ismapped())
                self.assertGreaterEqual(waveform.winfo_height(), 30)
                self.assertEqual((1, 1), tuple(map(int, window.resizable())))
                if os.name == "nt":
                    self.assertEqual("", window.transient())
                tree = next(widget for widget in descendants(window)
                            if isinstance(widget, ttk.Treeview))
                self.assertGreater(tree.winfo_height(), 30)
                buttons = [w for w in descendants(window)
                           if w.winfo_class() in ("Button", "Checkbutton", "Menubutton")]
                for label in ("Previous", "Next"):
                    page_button = next(
                        button for button in buttons if button.cget("text") == label
                    )
                    self.assertEqual("disabled", page_button.cget("state"))
                    self.assertFalse(page_button.winfo_ismapped())
                self.assertFalse(any(button.cget("text") == "Undo hide" for button in buttons))
                self.assertFalse(any(button.cget("text") == "Skip" for button in buttons))
                visible = [button for button in buttons if button.winfo_ismapped()]
                self.assertEqual(
                    {"Play sound", f"{gui_theme.STOP_SYMBOL} Stop",
                     "Previous group", "Next group",
                     "Find similar…", "Refresh results", "Review choices…", "Close",
                     "Duplicates…", "Favorites…", "Review placement…", "Advanced filters"} |
                    ({"Show Favorites"} if scope == "collection" else {"Review priorities"}),
                    {button.cget("text") for button in visible}
                    - {"Stop check", "Check lengths"},
                )
                self.assertFalse(any(isinstance(button, tk.Menubutton) for button in buttons))
                alike = next(button for button in visible if button.cget("text") == "Find similar…")
                play = next(button for button in visible if button.cget("text") == "Play sound")
                self.assertIs(alike.master, play.master)
                for button in visible:
                    self.assertTrue(button.winfo_ismapped(), button.cget("text"))
                    self.assertGreaterEqual(
                        button.winfo_width(), button.winfo_reqwidth(), button.cget("text"),
                    )
                    self.assertLessEqual(
                        button.winfo_rootx() + button.winfo_width(),
                        window.winfo_rootx() + window.winfo_width(), button.cget("text"),
                    )
                    self.assertLessEqual(
                        button.winfo_rooty() + button.winfo_height(),
                        window.winfo_rooty() + window.winfo_height(), button.cget("text"),
                    )
                self.assertNotIn("Review moved words…", [button.cget("text") for button in buttons])
                stop = next(button for button in visible
                            if button.cget("text") == f"{gui_theme.STOP_SYMBOL} Stop")
                self.assertEqual(gui_theme.THEME["btn_secondary"], stop.cget("bg"))
                window.destroy()

    def test_kick_snare_review_requires_a_keeper_choice_before_checking_archive(self):
        root = self.create_root()
        paths = []
        candidates = []
        files = []
        for name in ("kick-a.wav", "kick-b.wav"):
            path = os.path.join(self.temp_dir.name, name)
            with open(path, "wb") as handle:
                handle.write(name.encode())
            stat = os.stat(path)
            paths.append(path)
            candidate = {
                "path": path, "reason": "similar kick", "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns, "decision": None, "tags": [],
                "learned_words": [], "related_learned_words": [],
                "evidence": "possible",
            }
            candidates.append(candidate)
            files.append({
                "path": path, "size": stat.st_size, "modified_ns": stat.st_mtime_ns,
                "tags": [], "decision": None, "format": "WAV",
                "duration_seconds": 0.1,
            })
        panel = OrganizeTab(root, None)
        panel._bloat_review_candidates = tuple(candidates)
        panel._bloat_archive_queue = {}
        panel._bloat_kick_snare_matches = ({
            "role": "kick", "match_type": "Sampled waveform match",
            "similarity": 0.997, "feature": "waveform", "files": files,
        },)
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch.object(root, "report_callback_exception") as callback_error:
            panel.open_bloat_kick_snare_review()
            root.update()
            window = next(
                item for item in panel.winfo_children()
                if isinstance(item, tk.Toplevel)
            )

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
            tree.selection_set("0")
            next(
                widget for widget in widgets
                if widget.winfo_class() == "Button"
                and widget.cget("text") == "Keep A; check B"
            ).invoke()

            self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
            window.review_filters.text.set("no matching pair")
            window.review_filters.notify()
            self.assertEqual((), tree.get_children())
            self.assertEqual((), tree.selection())
            self.assertEqual({paths[1]}, set(panel._bloat_archive_queue))
            window.review_filters.text.set("kick-b")
            window.review_filters.notify()
            self.assertEqual(("0",), tree.get_children())
            self.assertEqual(("0",), tree.selection())
            self.assertTrue(all(os.path.isfile(path) for path in paths))
            self.assertTrue(any(
                widget.winfo_class() == "Button"
                and widget.cget("text") == "Review sounds before archiving…"
                and widget.cget("state") == "normal"
                for widget in widgets
            ))
            os.replace(paths[1], os.path.join(self.temp_dir.name, "quarantined.wav"))
            panel._remove_bloat_moved_paths((paths[1],))
            root.event_generate("<<ClutterReviewChanged>>", when="tail")
            root.update()
            self.assertEqual((), tree.get_children())
            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertTrue(os.path.isfile(paths[0]))
            callback_error.assert_not_called()
            self.assertTrue(any(
                widget.winfo_class() == "Button"
                and widget.cget("text") == "Review sounds before archiving…"
                and widget.cget("state") == "disabled"
                for widget in widgets
            ))
            window.destroy()

    def test_kick_snare_review_never_checks_a_favorite_for_archive(self):
        root = self.create_root()
        paths = []
        candidates = []
        files = []
        for name, tags in (("snare-a.wav", []), ("snare-b.wav", ["favorite"])):
            path = os.path.join(self.temp_dir.name, name)
            with open(path, "wb") as handle:
                handle.write(name.encode())
            stat = os.stat(path)
            paths.append(path)
            candidates.append({
                "path": path, "reason": "similar snare", "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns, "decision": None, "tags": tags,
                "learned_words": [], "related_learned_words": [],
                "evidence": "possible",
            })
            files.append({
                "path": path, "size": stat.st_size, "modified_ns": stat.st_mtime_ns,
                "tags": tags, "decision": None, "format": "WAV",
                "duration_seconds": 0.1,
            })
        panel = OrganizeTab(root, None)
        panel._bloat_review_candidates = tuple(candidates)
        panel._bloat_archive_queue = {}
        panel._bloat_kick_snare_matches = ({
            "role": "snare", "match_type": "Sampled waveform match",
            "similarity": 0.997, "feature": "waveform", "files": files,
        },)
        with mock.patch("tab_organize.AudioPreview"):
            panel.open_bloat_kick_snare_review()
            root.update()
            window = next(
                item for item in panel.winfo_children()
                if isinstance(item, tk.Toplevel)
            )

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
            tree.selection_set("0")
            next(
                widget for widget in widgets
                if widget.winfo_class() == "Button"
                and widget.cget("text") == "Keep A; check B"
            ).invoke()

            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertTrue(all(os.path.isfile(path) for path in paths))
            window.destroy()

    def test_checked_blacklist_matches_move_through_real_preview(self):
        for scope in ("clutter", "collection"):
            with self.subTest(scope=scope):
                self._check_review_real_preview(scope)

    def _check_review_real_preview(self, scope):
        root = self.create_root()
        paths = []
        candidates = []
        for name in ("bass-one.wav", "bass-two.wav"):
            path = os.path.join(self.temp_dir.name, name)
            with open(path, "wb") as handle:
                handle.write(name.encode())
            sorter_engine.index_asset(path, self.temp_dir.name, "test", 0.3, [])
            file_stat = os.stat(path)
            paths.append(path)
            candidates.append({
                "path": path, "reason": "blacklist match",
                "learned_words": ["bass"], "size": file_stat.st_size,
                "modified_ns": file_stat.st_mtime_ns, "decision": None,
            })
        panel = OrganizeTab(root, None)
        panel._bloat_review_scope = scope
        panel._bloat_collection_root = self.temp_dir.name
        panel._bloat_review_candidates = (
            tuple(sorter_engine.collect_folder_review(self.temp_dir.name, self.temp_dir.name)["items"])
            if scope == "collection" else tuple(candidates)
        )
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        with tempfile.TemporaryDirectory() as cold, mock.patch.object(
            sorter_engine, "MOVE_LOG_DIR", os.path.join(self.temp_dir.name, "logs"),
        ), mock.patch(
            "tab_organize.filedialog.askdirectory", return_value=cold,
        ), mock.patch(
            "tab_organize.themed_dialog", return_value=True,
        ) as confirm, mock.patch(
            "tab_organize.gui_theme.claim_library_job", side_effect=lambda *_: mock.Mock(),
        ), mock.patch(
            "tab_organize.AudioPreview",
        ), mock.patch(
            "tab_organize.messagebox.showerror",
        ) as error_notice:
            panel.open_bloat_review()
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            tree.selection_set("0", "1")
            self.invoke_sound_action(window, 'Mark for quarantine')
            self.invoke_review_action(
                next(w for w in widgets if w.winfo_class() == "Button"
                     and w.cget("text") == "Review choices…"),
                "Review quarantine…",
            )
            deadline = time.monotonic() + 10
            while tree.get_children() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual([], list(tree.get_children()))
            self.assertTrue(all(not os.path.exists(path) for path in paths))
            self.assertTrue(all(os.path.isfile(os.path.join(cold, os.path.basename(path)))
                                for path in paths))
            self.assertEqual(1, confirm.call_count)
            error_notice.assert_not_called()
            window.destroy()
            restored = sorter_engine.undo_move_log(sorter_engine.latest_move_log())
            self.assertEqual(2, restored["restored"])
            self.assertTrue(all(os.path.isfile(path) for path in paths))

    def test_bloat_review_still_warns_before_overriding_saved_keep(self):
        root = self.create_root()
        path = os.path.join(self.temp_dir.name, "kept.wav")
        candidate = {
            "path": path, "reason": "review", "size": 1,
            "modified_ns": 1, "decision": "keep",
        }
        panel = OrganizeTab(root, None)
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_archive_queue = {path: candidate}
        with mock.patch("tab_organize.AudioPreview"), \
                mock.patch("tab_organize.ask_confirm", return_value=False) as confirm, \
                mock.patch("tab_organize.filedialog.askdirectory") as directory:
            panel.open_bloat_review()
            root.update()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            tree = next(w for w in descendants(window) if isinstance(w, ttk.Treeview))
            self.assertNotIn("decision", tree.cget("columns"))
            review = next(w for w in descendants(window) if isinstance(w, tk.Button)
                          and w.cget("text") == "Review choices…")
            self.invoke_review_action(review, "Review quarantine…")
            self.assertEqual("Override Keep decisions?", confirm.call_args.args[1])
            directory.assert_not_called()
            self.assertIn(path, panel._bloat_archive_queue)
            window.destroy()

    def test_saved_bloat_decisions_can_be_removed_from_manager(self):
        root = self.create_root()
        ttk.Style(root).configure("Treeview", rowheight=27)
        path = os.path.join(self.temp_dir.name, "saved.wav")
        with open(path, "wb") as handle:
            handle.write(b"saved decision")
        sorter_engine.index_asset(path, self.temp_dir.name, "test", 0.3, [])
        file_stat = os.stat(path)
        sorter_engine.save_bloat_review_decisions([{
            "path": path, "size": file_stat.st_size,
            "modified_ns": file_stat.st_mtime_ns, "decision": "never",
        }])
        panel = ttk.Frame(root)
        OrganizeTab.open_saved_bloat_decisions(panel)
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        deadline = time.monotonic() + 5
        while not tree.get_children() and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        self.assertEqual(1, len(tree.get_children()))
        select_page = next(w for w in widgets if w.winfo_class() == "Button"
                           and w.cget("text") == "Select all on page")
        window.geometry("640x400")
        root.update()
        for button in (w for w in widgets if w.winfo_class() == "Button"):
            self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
            self.assertLessEqual(
                button.winfo_rootx() + button.winfo_width(),
                window.winfo_rootx() + window.winfo_width(),
            )
            self.assertLessEqual(
                button.winfo_rooty() + button.winfo_height(),
                window.winfo_rooty() + window.winfo_height(),
            )
        select_page.invoke()
        root.update()
        self.assertEqual(("0",), tree.selection())
        self.assertEqual(1, len(sorter_engine.list_saved_bloat_review_decisions()["decisions"]))
        next(w for w in widgets if w.winfo_class() == "Button"
             and w.cget("text") == "Remove selected decisions").invoke()
        deadline = time.monotonic() + 5
        while tree.get_children() and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        self.assertEqual([], list(tree.get_children()))
        self.assertEqual([], sorter_engine.list_saved_bloat_review_decisions()["decisions"])
        self.assertEqual("disabled", select_page.cget("state"))
        window.destroy()

    def test_bloat_review_favorite_selected_protects_item(self):
        root = self.create_root()
        path = os.path.join(self.temp_dir.name, "favorite.wav")
        with open(path, "wb") as handle:
            handle.write(b"favorite")
        sorter_engine.index_asset(path, self.temp_dir.name, "test", 0.3, [])
        file_stat = os.stat(path)
        candidate = {
            "path": path, "reason": "review", "size": file_stat.st_size,
            "modified_ns": file_stat.st_mtime_ns, "decision": None,
        }
        panel = ttk.Frame(root)
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_candidate_paths = (path,)
        panel._bloat_candidate_identities = {}
        panel._bloat_archive_queue = {path: candidate}
        OrganizeTab.open_bloat_review(panel)
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
        window.geometry("640x400")
        root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        tree.selection_set("0")
        self.invoke_sound_action(window, "Mark Favorite")
        self.assertNotIn(path, panel._bloat_archive_queue)
        self.assertIn(path, panel._bloat_favorite_queue)
        review_button = next(w for w in widgets if isinstance(w, tk.Button)
                             and w.cget("text") == "Review choices…")
        with mock.patch("tab_organize.ask_confirm", return_value=False):
            self.invoke_review_action(review_button, "Add Favorites…")
        self.assertIn(path, panel._bloat_favorite_queue)
        self.assertTrue(os.path.isfile(path))
        with mock.patch("tab_organize.ask_confirm", return_value=True) as confirm:
            self.invoke_review_action(review_button, "Add Favorites…")
        self.assertIn("Close Live", confirm.call_args.args[2])
        deadline = time.monotonic() + 5
        while tree.get_children() and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        self.assertEqual([], list(tree.get_children()))
        self.assertIn("favorite", sorter_engine.get_indexed_asset(path)["tags"])
        self.assertEqual([1], ableton_tags.read_sample_collection_ids([path])[
            os.path.normcase(os.path.abspath(path))
        ])
        self.assertNotIn(path, panel._bloat_archive_queue)
        self.assertNotIn(path, panel._bloat_candidate_paths)
        with tempfile.TemporaryDirectory() as cold:
            plan = sorter_engine.plan_bloat_cleanup([path], cold, library_root=self.temp_dir.name)
        self.assertEqual("Protected: favorite", plan["skipped"][0]["reason"])
        self.assertEqual([], sorter_engine.list_saved_bloat_review_decisions()["decisions"])
        window.destroy()

    def test_bloat_review_failed_favorite_keeps_checked_item_available(self):
        root = self.create_root()
        path = os.path.join(self.temp_dir.name, "candidate.wav")
        with open(path, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(path, self.temp_dir.name, "test", 0.3, [])
        file_stat = os.stat(path)
        candidate = {"path": path, "reason": "review", "size": file_stat.st_size,
                     "modified_ns": file_stat.st_mtime_ns, "decision": None}
        panel = OrganizeTab(root, None)
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_candidate_paths = (path,)
        panel._bloat_candidate_identities = {}
        panel._bloat_archive_queue = {path: candidate}
        OrganizeTab.open_bloat_review(panel)
        window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(window))
        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
        tree.selection_set("0")
        with (
            mock.patch("tab_organize.ask_confirm", return_value=True),
            mock.patch.object(sorter_engine, "bulk_update_asset_tags", side_effect=OSError("save failed")),
            mock.patch("tab_organize.messagebox.showerror") as error,
        ):
            self.invoke_sound_action(window, "Mark Favorite")
            review_button = next(w for w in widgets if isinstance(w, tk.Button)
                                 and w.cget("text") == "Review choices…")
            self.invoke_review_action(review_button, "Add Favorites…")
            deadline = time.monotonic() + 5
            while not error.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            error.assert_called_once()
            self.assertIn("may have changed", error.call_args.args[1])
        self.assertEqual(["0"], list(tree.get_children()))
        self.assertTrue(candidate["verification_pending"])
        self.assertNotIn(path, panel._bloat_archive_queue)
        self.assertIn(path, panel._bloat_favorite_queue)
        self.assertTrue(os.path.isfile(path))
        window.destroy()

    def test_bloat_mixed_choices_survive_pages_cancel_and_partial_archive(self):
        for scope in ("clutter", "collection"):
            with self.subTest(scope=scope):
                self._check_review_mixed_choices(scope)

    def _check_review_mixed_choices(self, scope):
        root = self.create_root()
        panel = ttk.Frame(root)
        panel._bloat_review_scope = scope
        panel._bloat_collection_root = self.temp_dir.name
        candidates = tuple(
            {"path": os.path.join(self.temp_dir.name, f"sample-{index:03}.wav"),
             "reason": "review", "size": 1, "modified_ns": 1, "decision": None}
            for index in range(501)
        )
        panel._bloat_review_candidates = candidates
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._remove_bloat_moved_paths = lambda paths: OrganizeTab._remove_bloat_moved_paths(panel, paths)
        panel.open_bloat_cleanup = mock.Mock(return_value=True)
        with (
            mock.patch("tab_organize.AudioPreview"),
            mock.patch("tab_organize.ask_confirm", return_value=True),
            mock.patch.object(sorter_engine, "bulk_update_asset_tags") as save,
        ):
            OrganizeTab.open_bloat_review(panel)
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            root.update()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(window))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            buttons = {w.cget("text"): w for w in widgets if isinstance(w, tk.Button)}
            tree.selection_set("0")
            self.invoke_sound_action(window, 'Mark Favorite')
            tree.selection_set("1")
            self.invoke_sound_action(window, 'Mark Favorite')
            self.invoke_sound_action(window, 'Mark for quarantine')
            self.assertNotIn(candidates[1]["path"], panel._bloat_favorite_queue)
            self.assertIn(candidates[1]["path"], panel._bloat_archive_queue)
            buttons["Next"].invoke()
            tree.selection_set("500")
            self.invoke_sound_action(window, 'Mark for quarantine')
            buttons["Review choices…"].invoke()
            save.assert_not_called()
            panel.open_bloat_cleanup.assert_called_once()
            callbacks = panel.open_bloat_cleanup.call_args.kwargs
            self.assertEqual((candidates[0]["path"],), callbacks["favorite_paths"])
            self.assertEqual({candidates[1]["path"], candidates[500]["path"]},
                             set(panel._bloat_candidate_paths))
            callbacks["on_favorited"]((candidates[0]["path"],))
            self.assertEqual({candidates[1]["path"], candidates[500]["path"]},
                             set(panel._bloat_archive_queue))

            def selected_paths():
                return [tree.set(item, "path") for item in tree.selection()]

            # Review continues at the next sound in the same list, even from another page.
            callbacks["on_complete"](
                (candidates[1]["path"],), "One moved; one skipped.",
            )
            self.assertEqual({candidates[500]["path"]}, set(panel._bloat_archive_queue))
            self.assertEqual([candidates[2]["path"]], selected_paths())
            window.destroy()

    def test_choice_review_fits_minimum_window_at_multiple_scales(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        panel = ttk.Frame(root)
        candidate = {"path": os.path.join(self.temp_dir.name, "sample.wav"),
                     "reason": "review", "size": 1, "modified_ns": 1, "decision": None}
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel._bloat_archive_queue = {candidate["path"]: candidate}
        panel._bloat_favorite_queue = {
            os.path.join(self.temp_dir.name, "favorite.wav"): {"path": "favorite.wav"},
        }
        panel._bloat_cleanup_destination = "Cold storage"
        panel._bloat_cleanup_dialog_parent = root
        panel._bloat_cleanup_favorite_paths = tuple(panel._bloat_favorite_queue)
        panel._bloat_cleanup_status_callback = None
        panel._finish_bloat_cleanup_callback = mock.Mock()
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)

                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)

                errors = []
                def inspect():
                    review = next((w for w in root.winfo_children()
                                   if isinstance(w, tk.Toplevel) and w.title() == "Review quarantine preview"), None)
                    if review is None:
                        root.after(10, inspect)
                        return
                    try:
                        review.geometry("560x360")
                        root.update_idletasks()
                        choices = next(w for w in descendants(review) if isinstance(w, tk.Text))
                        self.assertIn("Save 1 sound(s) to Live's red Favorites", choices.get("1.0", "end"))
                        self.assertGreater(choices.winfo_height(), 30)
                        for button in (w for w in descendants(review) if isinstance(w, tk.Button)):
                            self.assertTrue(button.winfo_ismapped(), button.cget("text"))
                            self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(), button.cget("text"))
                            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                                 review.winfo_rootx() + review.winfo_width(), button.cget("text"))
                            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                                 review.winfo_rooty() + review.winfo_height(), button.cget("text"))
                    except Exception as error:
                        errors.append(error)
                    finally:
                        next(w for w in descendants(review) if isinstance(w, tk.Button)
                             and w.cget("text") == "Cancel").invoke()
                root.after(10, inspect)
                OrganizeTab._confirm_bloat_cleanup_plan(
                    panel, {"entries": [{"source": candidate["path"]}], "skipped": []},
                )
                if errors:
                    raise errors[0]

    def test_report_preselects_only_confirmed_duplicates_in_review(self):
        root = self.create_root()
        paths = []
        for folder in ("first", "second"):
            directory = os.path.join(self.temp_dir.name, folder)
            os.mkdir(directory)
            path = os.path.join(directory, "sample.wav")
            with open(path, "wb") as handle:
                handle.write(b"identical fixture")
            sorter_engine.index_asset(path, directory, "test", 1.0, [])
            paths.append(path)
        report = sorter_engine.analyze_bloat_candidates(self.temp_dir.name)
        expected = {item["path"] for item in report["cleanup_candidates"]}
        self.assertEqual(1, len(expected))
        hint_path = os.path.join(self.temp_dir.name, "possible.wav")
        with open(hint_path, "wb") as handle:
            handle.write(b"not confirmed")
        stat = os.stat(hint_path)
        report["review_candidates"].append({
            "path": hint_path, "reason": "Possible format match",
            "size": stat.st_size, "modified_ns": stat.st_mtime_ns, "decision": None,
        })
        panel = OrganizeTab(root, None)
        panel._bloat_report_queue = queue.Queue()
        panel._bloat_report_queue.put(("result", report, None))
        with (
            mock.patch("tab_organize.themed_dialog") as report_dialog,
            mock.patch.object(panel, "open_bloat_review") as review,
        ):
            panel._finish_bloat_report()
        report_dialog.assert_not_called()
        review.assert_called_once_with()
        self.assertEqual(expected, set(panel._bloat_archive_queue))
        self.assertNotIn(hint_path, panel._bloat_archive_queue)
        self.assertTrue(all(os.path.isfile(path) for path in paths))
        panel._favorite_suggestions = mock.Mock(checked=expected, clutter_checked=set())
        panel._favorite_suggestions.window.winfo_exists.return_value = True
        panel._bloat_report_queue = queue.Queue()
        panel._bloat_report_queue.put(("result", report, None))
        with mock.patch.object(panel, "open_bloat_review"):
            panel._finish_bloat_report()
        self.assertEqual(expected, set(panel._bloat_favorite_queue))
        self.assertEqual({}, panel._bloat_archive_queue)
        self.assertEqual((), panel._bloat_candidate_paths)

    def test_duplicate_review_shows_both_types_and_marks_only_exact_copies(self):
        root = self.create_root()
        scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", scaling)
        root.tk.call("tk", "scaling", 2.0)
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "AbletonLibraryManager.pyw")
        loader = importlib.machinery.SourceFileLoader("duplicate_layout_app", path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        application = importlib.util.module_from_spec(spec)
        loader.exec_module(application)
        application.ProductionStudioManagerApp.set_application_styling_theme(root)
        paths = []
        candidates = []
        for index in range(3):
            path = os.path.join(self.temp_dir.name, f"sample-{index}.wav")
            with open(path, "wb") as handle:
                handle.write(b"fixture")
            info = os.stat(path)
            candidate = {"path": path, "reason": "similar", "size": info.st_size,
                         "modified_ns": info.st_mtime_ns, "decision": None,
                         "evidence": "possible" if index < 2 else "exact"}
            if index < 2:
                candidate["similar_group"] = "Similar group 1: sample-0.wav"
            candidates.append(candidate)
            paths.append(path)
        report = sorter_engine.analyze_bloat_candidates(
            self.temp_dir.name, scan_duplicates=False, scan_audio=False,
        )
        report["review_candidates"] = candidates
        report["cleanup_candidates"] = [candidates[-1]]
        report["duplicate_groups"] = [{"keep": paths[0], "candidates": [{"path": paths[-1]}]}]
        report["summary"]["duplicate_groups"] = 1
        report["summary"]["similar_sound_group_count"] = 1
        panel = OrganizeTab(root, None)
        clutter_choice = {"path": paths[0], "reason": "clutter choice"}
        panel._bloat_review_candidates = (clutter_choice,)
        panel._bloat_archive_queue = {paths[0]: clutter_choice}
        panel._bloat_report_queue = queue.Queue()
        panel._bloat_report_scope = "duplicates"
        panel._bloat_report_queue.put(("result", report, None))
        with (
            mock.patch("tab_organize.AudioPreview"),
            mock.patch.object(tk.Toplevel, "winfo_screenheight", return_value=720),
            mock.patch.object(tk.Toplevel, "winfo_screenwidth", return_value=1024),
        ):
            panel._finish_bloat_report()
            window = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            window.geometry("640x400")
            root.update()
            pending, tree, group = [window], None, None
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, ttk.Treeview):
                    tree = widget
                elif isinstance(widget, ttk.Combobox):
                    group = widget
            self.assertIn("Near duplicates", " ".join(group.cget("values")))
            self.assertIn("Exact duplicates", " ".join(group.cget("values")))
            deadline = time.monotonic() + 5
            while tree.winfo_height() < 80 and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertGreaterEqual(
                tree.winfo_height(), 80,
                f"window={window.geometry()}, minimum={window.minsize()}, "
                f"requested={window.winfo_reqwidth()}x{window.winfo_reqheight()}",
            )
            rows = tuple(item for group_id in tree.get_children() for item in tree.get_children(group_id))
            self.assertEqual({os.path.basename(path) for path in paths}, {
                tree.set(item, "filename") for item in rows
            })
            for item in rows:
                if tree.set(item, "filename") != os.path.basename(paths[-1]):
                    self.assertEqual("[ ]", tree.set(item, "checked"))
            self.assertEqual({paths[-1]}, set(panel._bloat_archive_queue))
            self.assertEqual({paths[0]}, set(
                panel._bloat_workspace_states["clutter"]["_bloat_archive_queue"]
            ))
            self.assertTrue(all(os.path.isfile(path) for path in paths))
            window.destroy()

    def test_near_duplicate_review_explains_when_no_groups_are_found(self):
        root = self.create_root()
        report = sorter_engine.analyze_bloat_candidates(
            self.temp_dir.name, scan_duplicates=False, scan_audio=False,
        )
        report["summary"]["duplicate_audio_unchecked_count"] = 2
        panel = OrganizeTab(root, None)
        panel._bloat_report_queue = queue.Queue()
        panel._bloat_report_scope = "duplicates"
        panel._bloat_report_queue.put(("result", report, None))
        with mock.patch("tab_organize.show_notice") as notice, \
                mock.patch.object(panel, "open_bloat_review") as review:
            panel._finish_bloat_report()
        review.assert_not_called()
        self.assertIn("can miss matches", notice.call_args.args[2])
        self.assertIn("2 sound(s) could not be checked", notice.call_args.args[2])
        self.assertIn("No files were changed", notice.call_args.args[2])
        self.assertIn("Exact-copy scan skipped", notice.call_args.args[2])
        self.assertIn("Exact-copy scan skipped", panel.bloat_status_var.get())
        self.assertNotIn("0 exact groups", panel.bloat_status_var.get())

    def test_report_only_offers_earlier_decisions_when_they_apply(self):
        root = self.create_root()
        report = sorter_engine.analyze_bloat_candidates(self.temp_dir.name)
        report["review_candidates"] = []
        report["cleanup_candidates"] = []
        panel = OrganizeTab(root, None)
        for count in (0, 1):
            with self.subTest(count=count):
                report["summary"]["review_decision_count"] = count
                panel._bloat_report_queue = queue.Queue()
                panel._bloat_report_queue.put(("result", report, None))
                with mock.patch("tab_organize.themed_dialog", return_value=False) as dialog:
                    panel._finish_bloat_report()
                message = dialog.call_args.args[2]
                actions = dialog.call_args.args[3]
                self.assertEqual(bool(count), "Earlier decisions still applied" in message)
                self.assertEqual(bool(count), ("Review earlier decisions", "saved_decisions") in actions)

    def test_review_omits_history_action_without_erasing_saved_decisions(self):
        root = self.create_root()
        path = os.path.join(self.temp_dir.name, "history.wav")
        with open(path, "wb") as handle:
            handle.write(b"review decision history")
        sorter_engine.index_asset(path, self.temp_dir.name, "test", 1.0, [])
        file_stat = os.stat(path)
        candidate = {
            "path": os.path.normpath(path),
            "reason": "Low confidence",
            "size": file_stat.st_size,
            "modified_ns": file_stat.st_mtime_ns,
            "decision": "keep",
        }
        sorter_engine.save_bloat_review_decisions([
            {**candidate, "decision": "keep"}
        ])
        panel = ttk.Frame(root)
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_candidate_paths = ()
        panel._bloat_candidate_identities = {}
        panel.open_bloat_cleanup = mock.Mock()

        OrganizeTab.open_bloat_review(panel)
        root.update_idletasks()
        review_window = next(
            widget for widget in panel.winfo_children()
            if isinstance(widget, tk.Toplevel)
        )

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(review_window))
        review_tree = next(
            widget for widget in widgets
            if isinstance(widget, ttk.Treeview)
        )
        review_tree.selection_set("0")
        self.assertFalse(any(isinstance(widget, tk.Menubutton) for widget in widgets))
        labels = {widget.cget("text") for widget in widgets if isinstance(widget, tk.Button)}
        self.assertNotIn("Decision history", labels)
        self.assertNotIn("Check audio problems for selected sounds…", labels)
        history = sorter_engine.load_bloat_review_decision_history([candidate["path"]])
        self.assertEqual("keep", history["events"][candidate["path"]][0]["decision"])
        review_window.destroy()

    def test_confirmation_buttons_fit_full_labels_at_multiple_scales(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        for scaling, approve in ((1.0, True), (1.5, False), (2.0, True)):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                measurements = []
                deadline = time.monotonic() + 3

                def inspect_dialog():
                    dialog = next(widget for widget in root.winfo_children()
                                  if isinstance(widget, tk.Toplevel))
                    row = dialog.winfo_children()[-1]
                    buttons = row.winfo_children()
                    dialog.update_idletasks()
                    if (not dialog.winfo_ismapped() or any(button.winfo_width() <= 1 for button in buttons)
                            ) and time.monotonic() < deadline:
                        root.after(20, inspect_dialog)
                        return
                    for button in buttons:
                        text_width = tkfont.Font(font=button.cget("font")).measure(button.cget("text"))
                        padding = button.winfo_pixels(button.cget("padx"))
                        measurements.append((button.winfo_width(), text_width + 2 * padding,
                                             button.winfo_x(), row.winfo_width()))
                    next(button for button in buttons
                         if (button.cget("text") != "Cancel") == approve).invoke()

                root.after(50, inspect_dialog)
                result = tab_matrix.ask_confirm(
                    root, "Replace older XO output?",
                    "Confirm only if this is your dedicated generated XO folder.",
                    "Replace and keep backup",
                )
                self.assertEqual(result, approve)
                self.assertEqual(len(measurements), 2)
                for width, required_width, left, row_width in measurements:
                    self.assertGreaterEqual(width, required_width)
                    self.assertGreaterEqual(left, 0)
                    self.assertLessEqual(left + width, row_width)

    def test_clutter_preview_actions_fit_at_minimum_size(self):
        root = self.create_root()
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                measurements = []

                def inspect_dialog():
                    dialog = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
                    dialog.geometry("%dx%d" % dialog.minsize())
                    dialog.update_idletasks()
                    row = next(w for w in dialog.winfo_children() if isinstance(w, tk.Frame)
                               and any(isinstance(c, tk.Button) for c in w.winfo_children()))
                    for button in row.winfo_children():
                        measurements.append((button.winfo_ismapped(), button.winfo_width(),
                                             button.winfo_reqwidth(), button.winfo_x(),
                                             button.winfo_y(), button.winfo_height(),
                                             row.winfo_width(), row.winfo_height()))
                    next(w for w in row.winfo_children() if w.cget("text") == "Cancel").invoke()

                root.after(50, inspect_dialog)
                self.assertIsNone(tab_matrix.themed_dialog(
                    root, "Review quarantine preview", "Ready to move 2 sounds to quarantine.",
                    [("Cancel", None), ("Change folder…", "folder"), ("Move to quarantine", True)],
                    default=None, keep_buttons_visible=True,
                ))
                self.assertEqual(3, len(measurements))
                for mapped, width, required, x, y, height, row_width, row_height in measurements:
                    self.assertTrue(mapped)
                    self.assertGreaterEqual(width, required)
                    self.assertGreaterEqual(x, 0)
                    self.assertGreaterEqual(y, 0)
                    self.assertLessEqual(x + width, row_width)
                    self.assertLessEqual(y + height, row_height)

    def test_replacement_quarantine_preview_fits_minimum_size_and_cancel_keeps_choices(self):
        root = self.create_root()
        callback_errors = mock.Mock()
        root.report_callback_exception = callback_errors
        panel = mock.Mock()
        panel._bloat_cleanup_dialog_parent = root
        panel._bloat_cleanup_destination = os.path.join(self.temp_dir.name, "Quarantine")
        panel._bloat_cleanup_favorite_paths = ()
        plan = {"entries": [{
            "source": "sample.wav",
            "previous_destination": os.path.join(panel._bloat_cleanup_destination, "Previous versions", "sample.wav"),
        }], "skipped": []}
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        for scaling in (1.0, 1.5, 2.0):
            with self.subTest(scaling=scaling):
                root.tk.call("tk", "scaling", scaling)
                measurements = []

                def inspect_dialog():
                    dialog = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
                    try:
                        dialog.geometry("%dx%d" % dialog.minsize())
                        dialog.update_idletasks()
                        row = next(w for w in dialog.winfo_children() if isinstance(w, tk.Frame)
                                   and any(isinstance(c, tk.Button) for c in w.winfo_children()))
                        for button in row.winfo_children():
                            measurements.append((
                                button.cget("text"), button.winfo_ismapped(), button.winfo_width(),
                                button.winfo_reqwidth(), button.winfo_x(), row.winfo_width(),
                            ))
                    finally:
                        next(w for w in row.winfo_children() if w.cget("text") == "Cancel").invoke()

                root.after(50, inspect_dialog)
                with mock.patch("tab_organize.gui_theme.claim_library_job") as claim:
                    OrganizeTab._confirm_bloat_cleanup_plan(panel, plan)
                claim.assert_not_called()
                callback_errors.assert_not_called()
                self.assertEqual(
                    ["Cancel", "Change folder…", "Replace & move to quarantine"],
                    [text for text, *_ in measurements],
                )
                for text, mapped, width, required, x, row_width in measurements:
                    self.assertTrue(mapped, text)
                    self.assertGreaterEqual(width, required, text)
                    self.assertGreaterEqual(x, 0, text)
                    self.assertLessEqual(x + width, row_width, text)
                panel._finish_bloat_cleanup_callback.assert_called_with(
                    (), "No sounds moved; selection is still available.",
                )

    def test_shared_dialogs_fit_content_and_keep_actions_visible(self):
        root = self.create_root()
        root.geometry("1036x740")
        original_scaling = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scaling)
        cases = (
            ("short", "Select a rule in the Rules list first.", None, None,
             [("OK", None)], False),
            ("multiline", "First line\nSecond line\nThird line", None, None,
             [("Cancel", False), ("Continue", True)], False),
            ("cards", "Choose what to do.", "Read before continuing",
             [("First option", "Explanation of the first option."),
              ("Second option", "Explanation of the second option.")],
             [("Cancel", False), ("Replace and keep backup", True)], False),
            ("wide buttons", "Choose an action.", None, None,
             [("Cancel and return to the previous screen", None),
              ("Review all of the selected sound files", "review"),
              ("Continue and save the selected choices", "save")], False),
            ("long", "\n".join(f"Report line {index}" for index in range(100)),
             "Read-only review", None,
             [("Close", None), ("Open issue", "issue"),
              ("Review items", "review"), ("Cold storage", "archive")], True),
        )
        for scaling in (1.0, 1.5, 2.0):
            root.tk.call("tk", "scaling", scaling)
            for name, message, heading, cards, buttons, scrolls in cases:
                with self.subTest(scaling=scaling, case=name):
                    measurements = {}

                    def inspect_dialog():
                        dialog = next(widget for widget in root.winfo_children()
                                      if isinstance(widget, tk.Toplevel))
                        try:
                            dialog.update_idletasks()
                            content = next(child for child in dialog.winfo_children()
                                           if isinstance(child, tk.Frame)
                                           and any(isinstance(widget, tk.Text)
                                                   for widget in child.winfo_children()))
                            text = next(widget for widget in content.winfo_children()
                                        if isinstance(widget, tk.Text))
                            footer = next(child for child in dialog.winfo_children()
                                          if isinstance(child, tk.Frame) and child is not content)
                            controls = footer.winfo_children()
                            measurements.update(
                                width=dialog.winfo_width(),
                                height=dialog.winfo_height(),
                                screen_width=dialog.winfo_screenwidth(),
                                screen_height=dialog.winfo_screenheight(),
                                text_height=text.winfo_height(),
                                view=text.yview(),
                                buttons=[
                                    (button.winfo_width(), button.winfo_reqwidth(),
                                     button.winfo_x(), button.winfo_y(),
                                     button.winfo_height(), footer.winfo_width(),
                                     footer.winfo_height())
                                    for button in controls
                                ],
                                escape=bool(dialog.bind("<Escape>")),
                            )
                            text.yview_moveto(1)
                            measurements["end_view"] = text.yview()
                        finally:
                            dialog.destroy()

                    root.after(100, inspect_dialog)
                    tab_matrix.themed_dialog(root, "Select a rule", message, buttons,
                                             default=buttons[0][1], heading=heading, cards=cards)
                    self.assertLessEqual(measurements["width"], measurements["screen_width"] - 40)
                    self.assertLessEqual(measurements["height"], measurements["screen_height"] - 80)
                    self.assertGreater(measurements["text_height"], 1)
                    self.assertTrue(measurements["escape"])
                    if name == "short":
                        self.assertLess(measurements["width"], 600)
                        self.assertLess(measurements["height"], 200)
                    if scrolls:
                        self.assertLess(measurements["view"][1], 1.0)
                    else:
                        self.assertEqual(measurements["view"], (0.0, 1.0))
                    self.assertEqual(measurements["end_view"][1], 1.0)
                    for width, requested, x, y, height, row_width, row_height in measurements["buttons"]:
                        self.assertGreaterEqual(width, requested)
                        self.assertGreaterEqual(x, 0)
                        self.assertGreaterEqual(y, 0)
                        self.assertLessEqual(x + width, row_width)
                        self.assertLessEqual(y + height, row_height)

    def test_shared_dialog_escape_keeps_the_default_choice(self):
        root = self.create_root()

        def cancel_dialog():
            dialog = next(widget for widget in root.winfo_children()
                          if isinstance(widget, tk.Toplevel))
            dialog.focus_force()
            dialog.event_generate("<Escape>")

        root.after(100, cancel_dialog)
        self.assertFalse(tab_matrix.ask_confirm(
            root, "Confirm", "Continue?", "Continue",
        ))

    def test_shared_dialog_reuse_handles_window_destruction(self):
        root = self.create_root()
        window = tk.Toplevel(root)
        root.after(50, window.destroy)
        self.assertIsNone(tab_matrix.themed_dialog(
            root, "Quarantine preview", "Nothing moves before approval.",
            [("Cancel", None)], existing_window=window,
        ))
        self.assertFalse(window.winfo_exists())

    def test_normal_library_render_automatically_records_timings(self):
        root = self.create_root()
        sample = os.path.join(self.temp_dir.name, "private kick.wav")
        with open(sample, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(sample, self.temp_dir.name, "test", 1.0, [])
        panel = TagsTab(root, None)
        panel.search_var.set("private")
        panel._render_results(load_sidebar=False)
        with open(next(performance_log.log_directory().glob("*.jsonl")), encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle]
        record = next(record for record in records if record["operation"] == "library_page_render")
        self.assertTrue(record["has_search"])
        self.assertEqual(1, record["visible_rows"])
        self.assertNotIn("private", str(record))

    def test_import_exposes_history_and_recovery_outside_setup_at_minimum_window_size(self):
        root = self.create_root()
        root.geometry("1036x740")
        panel = ImportTab(root)
        panel.pack(fill="both", expand=True)
        root.update()
        self.assertEqual("Cancel import", panel.cancel_btn.cget("text"))
        self.assertEqual("disabled", panel.cancel_btn.cget("state"))
        self.assertFalse(panel.cancel_btn.winfo_ismapped())
        self.assertFalse(panel.export_btn.winfo_ismapped())
        self.assertFalse(hasattr(panel, "undo_btn"))
        self.assertTrue(panel.source_button.winfo_ismapped())
        self.assertLessEqual(
            panel.source_button.winfo_rootx() + panel.source_button.winfo_width(),
            root.winfo_rootx() + root.winfo_width(),
        )
        panel.copy_mode_var.set(False)
        self.assertFalse(panel.copy_mode_var.get())
        self.assertEqual("normal", panel.move_radio.cget("state"))
        for button in (panel.move_radio,):
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(
                button.winfo_rootx() + button.winfo_width(),
                root.winfo_rootx() + root.winfo_width(),
            )

        path = os.path.join(self.temp_dir.name, "moves_approved.jsonl")
        loader = importlib.machinery.SourceFileLoader(
            "history_ui_app", os.path.join(os.path.dirname(os.path.dirname(__file__)), "AbletonLibraryManager.pyw")
        )
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        root.organize_panel = mock.Mock()
        root.organize_panel._recovery_phase = None
        root.organize_panel._recovery_scan_stop = threading.Event()
        root.import_dashboard = mock.Mock()
        root._undo_selected_history = lambda: module.ProductionStudioManagerApp._undo_selected_history(root)
        root._delete_history = lambda: module.ProductionStudioManagerApp._delete_history(root)
        root._free_history_space = lambda: module.ProductionStudioManagerApp._free_history_space(root)
        root._stop_history_space = lambda: module.ProductionStudioManagerApp._stop_history_space(root)
        root._history_selection_changed = (
            lambda event=None: module.ProductionStudioManagerApp._history_selection_changed(root, event)
        )
        root._set_history_recovery_progress = (
            lambda phase: module.ProductionStudioManagerApp._set_history_recovery_progress(root, phase)
        )
        root._refresh_history_list = mock.Mock()
        module.ProductionStudioManagerApp.open_history_recovery(root)
        self.assertTrue(root._history_window.winfo_exists())
        root.update()
        self.assertFalse(root._history_recovery_progress_frame.winfo_ismapped())
        root._set_history_recovery_progress("recovery_scan")
        root.update()
        self.assertTrue(root._history_recovery_progress_frame.winfo_ismapped())
        self.assertIn("Checking", root._history_recovery_status.cget("text"))
        self.assertEqual("normal", str(root._history_recovery_stop.cget("state")))
        root._history_recovery_stop.invoke()
        root.organize_panel.stop_recovery_scan.assert_called_once_with()
        root.organize_panel._recovery_scan_stop.set()
        root._set_history_recovery_progress("recovery_scan")
        self.assertIn("Stopping", root._history_recovery_status.cget("text"))
        self.assertEqual("disabled", str(root._history_recovery_stop.cget("state")))
        root._set_history_recovery_progress("recovery")
        root.update()
        self.assertIn("cannot be stopped safely", root._history_recovery_status.cget("text"))
        self.assertFalse(root._history_recovery_stop.winfo_ismapped())
        root._set_history_recovery_progress(None)
        history_style = ttk.Style(root)
        self.assertEqual(
            gui_theme.THEME["bg_field"],
            history_style.lookup("History.Treeview", "fieldbackground"),
        )
        self.assertEqual(
            gui_theme.THEME["btn_danger"],
            history_style.lookup("History.Danger.TButton", "background"),
        )
        self.assertNotIn("path", root._history_tree["columns"])
        history_action = root._history_tree.insert(
            "", "end", values=("Import (Move)", "Nov 02, 2025 12:00 PM", "10"),
        )
        older_action = root._history_tree.insert(
            "", "end", values=("Organize", "Feb 02, 2025 12:00 PM", "2"),
        )
        root._history_paths[history_action] = path
        root._history_remaining[history_action] = 10
        root._history_tree.selection_set(history_action)
        root._history_tree.tk.call(root._history_tree.heading("created", "command"))
        self.assertEqual((older_action, history_action), root._history_tree.get_children())
        root._history_tree.tk.call(root._history_tree.heading("remaining", "command"))
        self.assertEqual((older_action, history_action), root._history_tree.get_children())
        self.assertEqual((history_action,), root._history_tree.selection())
        module.ProductionStudioManagerApp._undo_selected_history(root)
        root.import_dashboard.undo_move_import.assert_called_once_with(path)
        actions = [
            widget.cget("text")
            for widget in root._history_window.winfo_children()
            for widget in widget.winfo_children()
            if widget.winfo_class() in ("TButton", "Button")
        ]
        self.assertIn("Undo selected…", actions)
        self.assertIn("Retry recovery", actions)
        self.assertIn("Delete history…", actions)
        self.assertNotIn("Scan interrupted transfers", actions)
        root._history_paths = {"completed": path, "pending": path + ".older"}
        with mock.patch.object(
            module.gui_theme, "claim_library_job", return_value=mock.MagicMock()
        ), mock.patch.object(
            module.sorter_engine, "delete_move_history",
            return_value={"deleted": 1, "kept_for_recovery": 0, "errors": []},
        ) as clear_history, mock.patch.object(
            module.messagebox, "askyesno", return_value=True
        ) as confirm, mock.patch.object(module.messagebox, "showinfo"), mock.patch.object(
            root, "_refresh_history_list"
        ) as refresh:
            module.ProductionStudioManagerApp._delete_history(root)
        clear_history.assert_called_once_with()
        refresh.assert_called_once_with()
        self.assertIn("2 history item", confirm.call_args.args[1])
        self.assertIn("Undo will no longer be available", confirm.call_args.args[1])
        self.assertIn("Sounds in your library are not changed", confirm.call_args.args[1])
        self.assertIn("saved copies of removed duplicates", confirm.call_args.args[1])

        root._closing = False
        for name in ("_show_history_space", "_poll_history_space"):
            method = getattr(module.ProductionStudioManagerApp, name)
            setattr(root, name, lambda *args, method=method: method(root, *args))
        usage = {"copies": 3, "bytes": 3 * 1024 ** 3}
        with mock.patch.object(module.sorter_engine, "duplicate_copy_usage", return_value=usage):
            root._show_history_space()
        self.assertIn("3 saved duplicate copies use 3.0 GB", root._history_space_label.cget("text"))
        self.assertEqual("normal", str(root._history_space_button.cget("state")))
        root._history_window.geometry("700x360")
        root.update()
        button = root._history_space_button
        self.assertTrue(button.winfo_ismapped())
        self.assertLessEqual(
            button.winfo_rooty() + button.winfo_height(),
            root._history_window.winfo_rooty() + root._history_window.winfo_height(),
        )
        released = {"copies": 3, "bytes": 3 * 1024 ** 3, "kept_for_recovery": 0,
                    "errors": [], "stopped": False}
        with mock.patch.object(
            module.gui_theme, "claim_library_job", return_value=mock.MagicMock()
        ), mock.patch.object(
            module.sorter_engine, "duplicate_copy_usage", return_value=usage,
        ), mock.patch.object(
            module.sorter_engine, "release_duplicate_copies", return_value=released,
        ) as release, mock.patch.object(
            module.messagebox, "askyesno", return_value=True
        ) as confirm, mock.patch.object(module.messagebox, "showinfo") as done, mock.patch.object(
            root, "_refresh_history_list"
        ) as refresh:
            module.ProductionStudioManagerApp._free_history_space(root)
            self.assertIn("can no longer be put back", confirm.call_args.args[1])
            deadline = time.time() + 5
            while not done.called and time.time() < deadline:
                root.update()
                time.sleep(0.02)
        release.assert_called_once()
        refresh.assert_called_once_with()
        self.assertEqual("Space freed", done.call_args.args[0])
        self.assertIn("Removed 3 saved copies (3.0 GB)", done.call_args.args[1])
        self.assertIsNone(root._history_space_job)

    def create_root(self, factory=tk.Tk):
        try:
            root = factory()
        except tk.TclError as error:
            self.skipTest(f"Tk display is unavailable: {error}")
        def close_root():
            nonlocal root
            for callback in root.tk.splitlist(root.tk.call("after", "info")):
                root.tk.call("after", "cancel", callback)
            root.destroy()
            for worker, cancel in getattr(root, "_background_jobs", ()):
                if cancel is not None:
                    cancel()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive(), "Background work did not stop.")
            del root
            gc.collect()

        self.addCleanup(close_root)
        return root

    def show_candidate_table(self, root):
        tree = tab_matrix._candidate_tree
        child = tree
        while child.master is not None:
            parent = child.master
            if isinstance(parent, ttk.Notebook):
                parent.select(child)
            child = parent
        root.update()
        return tree

    def test_integrations_opens_existing_builder(self):
        root = self.create_root()
        tab = IntegrationsTab(root)
        tab.pack(fill="both", expand=True)
        root.update()
        with mock.patch("tab_integrations.xo_dialog.open_xo_builder") as builder:
            tab.xo_button.invoke()
        builder.assert_called_once_with(tab)
        labels = [
            widget.cget("text") for widget in tab.winfo_children()
            if isinstance(widget, tk.Label)
        ]
        self.assertTrue(any("Prepare sample folders" in text for text in labels))
        xo_labels = []
        pending = [tab]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Label):
                xo_labels.append(widget.cget("text"))
        self.assertTrue(any("add the folder in XO and check the sounds" in text for text in xo_labels))
        browser = TagsTab(root)
        self.assertNotIn("xo_button", browser.__dict__)

    def test_review_table_keeps_rows_visible_when_details_grow(self):
        root = self.create_root()
        root.geometry("640x400")
        root.minsize(640, 400)
        details = tk.Frame(root, height=260)
        details.pack(side="bottom", fill="x")
        tree = ttk.Treeview(root)
        tree.pack(fill="both", expand=True)
        gui_theme.keep_table_visible(root, tree)
        root.update()
        self.assertGreaterEqual(tree.winfo_height(), 80)
        details.configure(height=380)
        root.update()
        self.assertGreaterEqual(tree.winfo_height(), 80)
        self.assertGreater(root.minsize()[1], 400)
        self.assertEqual(640, root.minsize()[0])
        self.assertLessEqual(root.minsize()[1], root.winfo_screenheight() - 60)

    def test_review_widens_before_clipping_controls_on_short_screens(self):
        root = self.create_root()
        root.geometry("640x400")
        root.minsize(640, 400)
        details = tk.Frame(root, height=300)
        details.pack(side="bottom", fill="x")
        instructions = tk.Label(
            root, text="Listen and review the marked sounds before moving them. " * 20,
            wraplength=640, font=("Segoe UI", 9),
        )
        instructions.pack(fill="x")
        instructions.bind(
            "<Configure>", lambda event: instructions.configure(wraplength=event.width),
        )
        tree = ttk.Treeview(root)
        tree.pack(fill="both", expand=True)
        root.update()
        screen_height = details.winfo_reqheight() + instructions.winfo_reqheight() + 120
        with mock.patch.object(root, "winfo_screenheight", return_value=screen_height), \
                mock.patch.object(root, "winfo_screenwidth", return_value=1400):
            gui_theme.keep_table_visible(root, tree)
            root.update()
        self.assertGreater(root.winfo_width(), 640)
        self.assertGreaterEqual(tree.winfo_height(), 80)
        self.assertGreaterEqual(instructions.winfo_height(), instructions.winfo_reqheight())

    def test_shared_polish_keeps_controls_visible_at_minimum_size(self):
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "AbletonLibraryManager.pyw")
        loader = importlib.machinery.SourceFileLoader("polish_app", path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        root = self.create_root()
        module.ProductionStudioManagerApp.set_application_styling_theme(root)
        root.geometry("1020x700")
        style = ttk.Style(root)
        self.assertEqual(
            gui_theme.THEME["fg_light"], style.lookup("TButton", "foreground", ("active",)),
        )
        self.assertEqual(
            gui_theme.THEME["tag_enabled"], style.lookup("TEntry", "bordercolor", ("focus",)),
        )
        self.assertEqual(
            gui_theme.THEME["tag_enabled"],
            style.lookup("TNotebook.Tab", "foreground", ("selected",)),
        )
        combobox = ttk.Combobox(root, values=("One", "Two"))
        popdown = root.tk.call("ttk::combobox::PopdownWindow", str(combobox))
        self.assertEqual(
            gui_theme.THEME["tag_enabled"],
            root.tk.call(f"{popdown}.f.l", "cget", "-selectbackground"),
        )
        self.assertNotEqual(
            style.lookup("TButton", "foreground", ("disabled",)),
            style.lookup("TButton", "background", ("disabled",))
        )
        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True)
        library = TagsTab(notebook)
        notebook.add(library, text="Library")
        root.update()
        self.assertGreater(library.search_entry.winfo_width(), 150)
        row_height = tkfont.Font(font=library.tag_list.cget("font")).metrics("linespace") + 2
        self.assertGreaterEqual(library.tag_list.winfo_height(), 3 * row_height)
        self.assertIsNone(library._live_batch_dialog)
        self.assertGreater(library.assigned_tags_text.winfo_height(), 20)
        root.geometry("1020x620")
        for content in (library.assigned_tags_text,):
            root.update()
            for control in (content, library.find_related_button):
                self.assertTrue(control.winfo_ismapped(), str(control))
                self.assertGreater(control.winfo_height(), 20)
                self.assertLessEqual(
                    control.winfo_rooty() + control.winfo_height(),
                    library.inspector.winfo_rooty() + library.inspector.winfo_height()
                )
        root.geometry("1020x700")
        root.update()
        for control in (library.rescan_button, library.discovery_button, library.filter_button):
            self.assertTrue(control.winfo_ismapped())
            self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                 root.winfo_rootx() + root.winfo_width())
        button = tk.Button(root, text="Disabled", state="disabled")
        self.assertEqual(gui_theme.THEME["fg_muted"], button.cget("disabledforeground"))
        entry = tk.Entry(root, state="disabled")
        self.assertEqual(gui_theme.THEME["bg_field"], entry.cget("disabledbackground"))
        for widget_class in (tk.Text, tk.Listbox, tk.Entry):
            widget = widget_class(root)
            for state in ("normal", "disabled"):
                widget.configure(state=state)
                self.assertEqual(gui_theme.THEME["bg_field"], widget.cget("background"))
                self.assertEqual(gui_theme.THEME["fg_light"], widget.cget("foreground"))
                self.assertEqual(gui_theme.THEME["tag_enabled"], widget.cget("selectbackground"))
                self.assertEqual(gui_theme.THEME["tag_enabled"], widget.cget("highlightcolor"))
        with mock.patch.object(ExperimentalTab, "read_live_options_file"), mock.patch.object(
            ExperimentalTab, "automated_background_verify_sweep"
        ):
            advanced = ExperimentalTab(notebook, None)
            notebook.add(advanced, text="Advanced")
            notebook.select(advanced)
            root.update()
        self.assertLessEqual(advanced.lbl_tooltip.winfo_rooty() + advanced.lbl_tooltip.winfo_height(),
                             root.winfo_rooty() + root.winfo_height())
        check = next(child for row in advanced.winfo_children() for panel in row.winfo_children()
                     for holder in panel.winfo_children() for child in holder.winfo_children()
                     if isinstance(child, tk.Checkbutton))
        check.event_generate("<FocusIn>")
        root.update()
        self.assertNotEqual("Hover over an option to see a plain-English explanation.",
                            advanced.lbl_tooltip.cget("text"))

    def test_rules_exposes_manual_candidate_source_and_review_details(self):
        root = self.create_root()
        root.geometry("1020x620")
        status = ttk.Label(root)
        candidate = {
            "token": "quasar", "target": "Snares", "pattern": r"\bquasar\w*\b",
            "count": 27, "evidence_total": 30, "status": "pending",
            "evidence_source": "live_manual", "evidence_tags": ["Sounds|Snare"],
            "examples": ["Quasar 1.wav"],
        }
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", [candidate]):
            tab_matrix.build(root, status)
            root.update()
            tree = self.show_candidate_table(root)
            row = tree.get_children()[0]
            self.assertEqual("live_manual", tree.set(row, "Source"))
            widgets = [root]
            use_button = None
            refresh_button = None
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Use this suggestion":
                    use_button = widget
                if isinstance(widget, tk.Button) and widget.cget("text") == "Refresh suggestions":
                    refresh_button = widget
            self.assertIsNotNone(use_button)
            self.assertIsNotNone(refresh_button)
            self.assertEqual(gui_theme.THEME["btn_secondary"], use_button.cget("bg"))
            self.assertEqual(gui_theme.THEME["btn_secondary"], refresh_button.cget("bg"))
            tree.selection_set(row)
            root.update()
            self.assertEqual(gui_theme.THEME["btn_primary"], use_button.cget("bg"))
            self.assertEqual(gui_theme.THEME["btn_secondary"], refresh_button.cget("bg"))
            tree.selection_remove(row)
            root.update()
            self.assertEqual(gui_theme.THEME["btn_secondary"], use_button.cget("bg"))
            self.assertEqual(gui_theme.THEME["btn_secondary"], refresh_button.cget("bg"))

    def test_rules_primary_actions_fit_at_minimum_size(self):
        root = self.create_root()
        root.geometry("1020x620")
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", []):
            tab_matrix.build(root, ttk.Label(root))
        root.update()
        pending = [root]
        notebook = None
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, ttk.Notebook):
                notebook = widget
        self.assertIsNotNone(notebook)
        for index, name in ((0, "Edit layout…"), (1, "Edit rules…"),
                            (2, "Advanced options…")):
            notebook.select(index)
            if index == 1:
                root._sample_override_view.set("Saved overrides")
            root.update()
            panel = notebook.nametowidget(notebook.tabs()[index])
            pending = [panel]
            buttons = []
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.winfo_ismapped():
                    buttons.append(widget)
            primary = [button for button in buttons if button.cget("bg") == gui_theme.THEME["btn_primary"]]
            self.assertEqual([name], [button.cget("text") for button in primary])
            button = primary[0]
            self.assertEqual(gui_theme.THEME["btn_primary_hover"], button.cget("activebackground"))
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                 root.winfo_rootx() + root.winfo_width())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 root.winfo_rooty() + root.winfo_height())
            if index == 1:
                root._sample_override_view.set("Suggestions")
                root.update()
                pending = [panel]
                buttons = []
                while pending:
                    widget = pending.pop()
                    pending.extend(widget.winfo_children())
                    if isinstance(widget, tk.Button) and widget.winfo_ismapped():
                        buttons.append(widget)
                for label in ("Clear suggestions…", "Hidden suggestions…", "Refresh suggestions"):
                    control = next(button for button in buttons if button.cget("text") == label)
                    self.assertGreaterEqual(control.winfo_width(), control.winfo_reqwidth())
                    self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                         root.winfo_rootx() + root.winfo_width())

    def test_sample_override_views_keep_selection_and_offer_details_without_two_tables(self):
        root = self.create_root()
        root.geometry("1020x620")
        candidate = {
            "token": "quasar", "target": "Snares", "pattern": r"\bquasar\w*\b",
            "count": 27, "evidence_total": 30, "status": "pending",
            "evidence_source": "live_manual", "evidence_tags": ["Sounds|Snare"],
        }
        self.enterContext(mock.patch.object(gui_theme, "start_background_job", return_value=None))
        self.enterContext(mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", [candidate]))
        self.enterContext(mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", []))
        tab_matrix.build(root, ttk.Label(root))
        pending, widgets = [root], []
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        notebook = next(widget for widget in widgets if isinstance(widget, ttk.Notebook))
        notebook.select(1)
        tree = self.show_candidate_table(root)
        row = tree.get_children()[0]
        tree.selection_set(row)
        root.update()
        self.assertTrue(tree.winfo_viewable())
        self.assertFalse(tab_matrix._drum_tree.winfo_viewable())
        more = next(widget for widget in widgets
                    if isinstance(widget, tk.Checkbutton) and widget.cget("text") == "More columns")
        self.assertNotIn("Generated Pattern", tree["displaycolumns"])
        more.invoke()
        self.assertIn("Generated Pattern", tree["displaycolumns"])
        more.invoke()
        self.assertNotIn("Generated Pattern", tree["displaycolumns"])
        root._sample_override_view.set("Saved overrides")
        root.update()
        self.assertFalse(tree.winfo_viewable())
        self.assertTrue(tab_matrix._drum_tree.winfo_viewable())
        edit = next(widget for widget in widgets
                    if isinstance(widget, tk.Button) and widget.cget("text") == "Edit rules…")
        self.assertTrue(edit.winfo_viewable())
        root._sample_override_view.set("Suggestions")
        root.update()
        self.assertEqual((row,), tree.selection())
        self.assertFalse(edit.winfo_viewable())
        use = next(widget for widget in widgets
                   if isinstance(widget, tk.Button) and widget.cget("text") == "Use this suggestion")
        self.assertEqual("normal", use.cget("state"))
        original_scale = root.tk.call("tk", "scaling")
        self.addCleanup(root.tk.call, "tk", "scaling", original_scale)
        for scale in (1.0, 1.5, 2.0):
            root.tk.call("tk", "scaling", scale)
            root.update()
            self.assertGreater(tree.winfo_height(), 100)
            for widget in widgets:
                if isinstance(widget, (tk.Button, tk.Checkbutton, tk.Radiobutton)) and widget.winfo_viewable():
                    self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                         root.winfo_rootx() + root.winfo_width(), widget.cget("text"))
                    self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                         root.winfo_rooty() + root.winfo_height(), widget.cget("text"))
        sorter_engine.LEARNED_RULE_CANDIDATES.clear()
        tab_matrix.refresh_matrix_data()
        root.update()
        self.assertFalse(use.winfo_viewable())
        self.assertTrue(any(
            isinstance(widget, tk.Label) and widget.winfo_viewable()
            and "No suggestions to review" in widget.cget("text")
            for widget in widgets
        ))

    def test_advanced_rule_options_keep_close_and_all_actions_accessible(self):
        root = self.create_root()
        root.geometry("1020x620")
        # Later clicks and automatic refreshes must not start real jobs on the temporary index.
        self.enterContext(mock.patch.object(gui_theme, "start_background_job", return_value=None))
        tab_matrix.build(root, ttk.Label(root))
        root.update()
        pending = [root]
        notebook = None
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, ttk.Notebook):
                notebook = widget
        self.assertIsNotNone(notebook)
        original_scale = float(root.tk.call("tk", "scaling"))
        self.addCleanup(root.tk.call, "tk", "scaling", original_scale)
        for index, scale in ((1, 1.0), (2, 1.8)):
            root.tk.call("tk", "scaling", scale)
            notebook.select(index)
            root.update()
            panel = notebook.nametowidget(notebook.tabs()[index])
            pending = [panel]
            advanced = None
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == (
                    "Edit rules…" if index == 1 else "Advanced options…"
                ):
                    advanced = widget
            self.assertIsNotNone(advanced)
            advanced.invoke()
            popup = next(w for w in root.winfo_children()
                         if isinstance(w, tk.Toplevel) and w.title() == "Edit rules")
            popup.geometry("340x360")
            root.update()
            pending, buttons, canvas = [popup], {}, None
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
                if isinstance(widget, tk.Canvas):
                    canvas = widget
            close = buttons["Close"]
            self.assertTrue(close.winfo_ismapped())
            self.assertGreaterEqual(close.winfo_height(), close.winfo_reqheight() + 8)
            self.assertLessEqual(close.winfo_rooty() + close.winfo_height(),
                                 popup.winfo_rooty() + popup.winfo_height())
            self.assertIsNotNone(canvas)
            self.assertLess(canvas.yview()[1], 1)
            canvas.yview_moveto(1)
            root.update()
            last_action = buttons["Add missing default rules"]
            self.assertGreaterEqual(last_action.winfo_rooty(), canvas.winfo_rooty())
            self.assertLessEqual(last_action.winfo_rooty() + last_action.winfo_height(),
                                 canvas.winfo_rooty() + canvas.winfo_height())
            self.assertLessEqual(last_action.winfo_rooty() + last_action.winfo_height(),
                                 close.winfo_rooty())
            canvas.yview_moveto(0)
            root.update()
            last_action.event_generate("<FocusIn>")
            root.update()
            self.assertLessEqual(last_action.winfo_rooty() + last_action.winfo_height(),
                                 canvas.winfo_rooty() + canvas.winfo_height())
            close.invoke()
            root.update()
            self.assertFalse(popup.winfo_exists())

    def test_advanced_status_does_not_replace_shared_operation_status(self):
        root = self.create_root()
        shared = tk.Label(root, text="Importing: 2 of 5 files")
        with mock.patch.object(gui_theme, "OPTIONS_PATH", os.path.join(self.temp_dir.name, "missing.txt")):
            advanced = ExperimentalTab(root, shared)
            root.update()
        self.assertIn("Options.txt is missing", advanced.status_lbl.cget("text"))
        self.assertEqual("Importing: 2 of 5 files", shared.cget("text"))

    def test_advanced_naming_evidence_setting_preserves_preferences_and_reports_failure(self):
        root = self.create_root()
        with mock.patch.object(gui_theme, "start_background_job", return_value=None), \
                mock.patch.object(sorter_engine, "SMART_LEARNING_ENABLED", False):
            tab_matrix.build(root, ttk.Label(root))
            root.update()
            pending, buttons = [root], []
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Edit rules…":
                    buttons.append(widget)
            self.assertTrue(buttons)
            buttons[0].invoke()
            popup = next(w for w in root.winfo_children()
                         if isinstance(w, tk.Toplevel) and w.title() == "Edit rules")
            popup.geometry("340x360")
            root.update()
            pending, controls = [popup], []
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Checkbutton) and widget.cget("text") == "Collect repeated naming evidence":
                    controls.append(widget)
            self.assertEqual(1, len(controls))
            control = controls[0]
            self.assertFalse(root.getboolean(root.getvar(control.cget("variable"))))
            self.assertFalse(sorter_engine.SMART_LEARNING_ENABLED)
            control.invoke()
            self.assertTrue(sorter_engine.SMART_LEARNING_ENABLED)
            with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
                self.assertTrue(json.load(handle)["SMART_LEARNING_ENABLED"])
            with mock.patch.object(sorter_engine, "_write_config", side_effect=OSError("denied")), \
                    mock.patch.object(tab_matrix.messagebox, "showerror") as error:
                control.invoke()
            self.assertTrue(sorter_engine.SMART_LEARNING_ENABLED)
            self.assertTrue(root.getboolean(root.getvar(control.cget("variable"))))
            self.assertIn("denied", error.call_args.args[1])
            popup.destroy()

    def test_reset_rules_is_shared_requires_confirmation_without_scanning_suggestions(self):
        root = self.create_root()
        with mock.patch.object(gui_theme, "start_background_job", return_value=None):
            tab_matrix.build(root, ttk.Label(root))
        root.update()
        pending, resets = [root], []
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and widget.cget("text") in (
                    "Reset all rules…", "Reset all sorting rules…"):
                resets.append(widget)
            if isinstance(widget, tk.Button) and widget.cget("text") == "Edit rules…":
                widget.invoke()
        popup = tab_matrix._advanced_popup["window"]
        pending = [popup]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button) and "Reset all" in widget.cget("text"):
                resets.append(widget)
            if isinstance(widget, tk.Button):
                self.assertNotIn("backup", widget.cget("text"), "Restore sits beside Reset, not in Advanced.")
        self.assertEqual(1, len(resets), "One app-wide reset, not one per tab.")
        self.assertEqual(["Restore rules…"], [w.cget("text") for w in resets[0].master.winfo_children()
                                               if isinstance(w, tk.Button) and "Restore" in w.cget("text")])
        reset = resets[0]
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=False), \
                mock.patch.object(tab_matrix, "_sync_config_state") as save, \
                mock.patch.object(tab_matrix, "rescan_suggestions") as rescan:
            reset.invoke()
            save.assert_not_called()
            rescan.assert_not_called()
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=True) as confirm, \
                mock.patch.object(tab_matrix, "_sync_config_state", return_value=True) as save, \
                mock.patch.object(tab_matrix, "rescan_suggestions") as rescan:
            reset.invoke()
            self.assertIs(tab_matrix._reset_sorting_rules, save.call_args.args[1])
            rescan.assert_not_called()
            self.assertIn("saved first", confirm.call_args.args[2])
            self.assertIn("Restore rules", confirm.call_args.args[2])
            self.assertIn("loops", confirm.call_args.args[2])

    def test_restore_rules_defaults_to_before_reset_and_reports_what_came_back(self):
        root = self.create_root()
        when = datetime.datetime(2026, 11, 22, 12, 4)
        choices = [
            {"path": "newer.json", "when": when, "before_reset": False,
             "summary": {"sound_rules": 12, "loop_clues": 0, "approved_suggestions": 0}},
            {"path": "reset.json", "when": when, "before_reset": True,
             "summary": {"sound_rules": 44, "loop_clues": 53, "approved_suggestions": 32}},
        ]
        seen = {}

        def press_restore():
            dialog = next(w for w in root.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Restore rules")
            pending = [dialog]
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Listbox):
                    seen["selected"] = widget.curselection()
                    seen["rows"] = widget.get(0, "end")
                if isinstance(widget, tk.Button) and widget.cget("text") == "Restore":
                    restore_button = widget
            restore_button.invoke()

        root.after(50, press_restore)
        with mock.patch.object(sorter_engine, "rule_backups", return_value=choices), \
                mock.patch.object(sorter_engine, "restore_rules_from_backup",
                                  return_value=choices[1]["summary"]) as restore, \
                mock.patch.object(tab_matrix, "refresh_matrix_data"), \
                mock.patch.object(tab_matrix, "show_notice") as notice:
            self.assertTrue(tab_matrix.restore_rules_backup(root))
        self.assertEqual((1,), seen["selected"])
        self.assertIn("before reset", seen["rows"][1])
        self.assertIn("44 sound rules, 53 loop clues, 32 approved suggestions", seen["rows"][1])
        restore.assert_called_once_with("reset.json")
        self.assertIn("44 sound rules", notice.call_args.args[2])

    def test_rules_show_readable_clue_and_use_exact_pattern_in_advanced_action(self):
        root = self.create_root()
        root.geometry("1020x620")
        pattern = r"kick(?:_|\s+)[0-9]+"
        with (
            mock.patch.object(sorter_engine, "DRUM_KEYWORDS", {pattern: "Kicks"}),
            mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", []),
            mock.patch.object(sorter_engine, "set_rule_metadata") as set_metadata,
            mock.patch.object(tab_matrix, "ask_confirm", return_value=True),
        ):
            tab_matrix.build(root, ttk.Label(root))
            root.update()
            tree = tab_matrix._drum_tree
            widgets = [root]
            notebooks = []
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, ttk.Notebook):
                    notebooks.append(widget)
            self.assertTrue(notebooks)
            notebooks[0].select(1)
            root._sample_override_view.set("Saved overrides")
            root.update()
            self.assertTrue(tree.winfo_ismapped())
            row = tree.get_children()[0]
            self.assertEqual(pattern, tree.item(row, "values")[0])
            self.assertEqual("Custom pattern (see Edit rules)", tree.set(row, "Name clue"))
            for suggested, clue in ((r"\brain\w*\b", "starts with rain"), (r"\bkick(s)?\b", "kick(s)")):
                self.assertEqual(clue, tab_matrix.rule_clue(suggested))
            self.assertNotIn("Regex Pattern", tree.cget("displaycolumns"))
            self.assertTrue(tree.cget("xscrollcommand"))
            tree.tk.call(tree.heading("Name clue", "command"))
            tree.selection_set(row)
            widgets = [root]
            buttons = []
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Edit rules…":
                    buttons.append(widget)
                if isinstance(widget, tk.Button) and widget.cget("text") == "Use all suggestions":
                    self.assertEqual("disabled", widget.cget("state"))
                if isinstance(widget, tk.Label) and widget.cget("text").startswith("Filename clues choose"):
                    self.assertLessEqual(int(widget.cget("wraplength")), widget.winfo_width())
            self.assertTrue(buttons)
            buttons[-1].invoke()
            root.update()
            popup = tab_matrix._advanced_popup["window"]
            self.assertIsNotNone(popup)
            pending = list(popup.winfo_children())
            labels = []
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Label):
                    labels.append(widget.cget("text"))
            self.assertTrue(any(pattern in text for text in labels))
            pending = list(popup.winfo_children())
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Disable selected rule":
                    widget.invoke()
                    break
            else:
                self.fail("Advanced rule action was not found")
            set_metadata.assert_called_once_with(pattern, enabled=False)

    def test_rules_can_include_exclusions_as_a_rules_section(self):
        root = self.create_root()
        exclusions = tab_matrix.build(
            root, ttk.Label(root), exclusions_factory=lambda parent: ttk.Frame(parent)
        )
        root.update()
        widgets = [root]
        notebook = None
        while widgets:
            widget = widgets.pop()
            widgets.extend(widget.winfo_children())
            if isinstance(widget, ttk.Notebook):
                notebook = widget
                break
        self.assertIsNotNone(notebook)
        section_names = [
            notebook.tab(tab, "text").strip()
            for tab in notebook.tabs()
        ]
        self.assertEqual(["Folder layout", "Sample overrides", "Other file rules", "Folder exclusions"], section_names)
        self.assertIs(exclusions.master, notebook)

    def test_rules_explains_candidate_refresh_side_effects(self):
        root = self.create_root()
        with mock.patch.object(tab_matrix.rule_suggester, "suggest_rules", return_value=[]):
            tab_matrix.build(root, ttk.Label(root))
            labels, buttons = [], []
            pending = [root]
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Label):
                    labels.append(widget)
                if isinstance(widget, tk.Button):
                    buttons.append(widget)
        details = next(label for label in labels if "Refresh checks one-shots and loops" in label.cget("text"))
        self.assertFalse(details.winfo_manager())
        next(button for button in buttons if button.cget("text") == "How suggestions work ▾").invoke()
        self.assertTrue(details.winfo_manager())
        self.assertIn("mark suggestions stale", details.cget("text"))
        self.assertIn("after Import or Organize", details.cget("text"))
        self.assertIn("only when you choose Refresh suggestions", details.cget("text"))
        self.assertTrue(any("never move files or change rules" in label.cget("text") for label in labels))

    def test_opening_rules_and_finishing_fingerprinting_do_not_scan_suggestions(self):
        root = self.create_root()
        job = mock.Mock()
        job.alive.return_value = True
        job.has_work.return_value = True
        with mock.patch.object(tab_matrix.rule_suggester, "suggest_rules") as shots, \
                mock.patch.object(tab_matrix.loop_rule_suggester, "suggest_loop_role_rules") as loops, \
                mock.patch("sound_match_dialog.active_job", return_value=job):
            tab_matrix.build(root, ttk.Label(root))
            root.update()
            root.event_generate("<<ListeningChanged>>")
            root.update()
            job.alive.return_value = False
            job.outcome = ("listened", {"listened": 10})
            root.event_generate("<<ListeningChanged>>")
            deadline = time.monotonic() + 2.2
            while time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            shots.assert_not_called()
            loops.assert_not_called()

    def test_rule_approval_rechecks_in_background_and_reports_stale_evidence(self):
        root = self.create_root()
        status = ttk.Label(root)
        candidate = {
            "token": "quasar", "target": "Snares", "pattern": r"\bquasar\w*\b",
            "count": 20, "status": "pending", "evidence_source": "live_manual",
        }
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        def recheck(*_args):
            started.set()
            if not release.wait(3):
                raise ValueError("Recheck timed out")
            raise ValueError("Suggestion is no longer supported")
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", [candidate]), mock.patch.object(
            sorter_engine, "review_learning_candidates", side_effect=recheck
        ) as review, mock.patch.object(tab_matrix.messagebox, "showerror") as error:
            tab_matrix.build(root, status)
            tree = self.show_candidate_table(root)
            tree.selection_set(tree.get_children()[0])
            root.update()
            widgets = [root]
            buttons = {}
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
            use = buttons["Use this suggestion"]
            use.invoke()
            self.assertTrue(started.wait(1))
            self.assertEqual(1, len(root._background_jobs))
            self.assertTrue(root._background_jobs[0][0].is_alive())
            self.assertFalse(root._background_jobs[0][0].daemon)
            for name in ("Use this suggestion", "Use all suggestions", "Hide suggestion"):
                self.assertEqual("disabled", buttons[name].cget("state"))
            self.assertEqual("disabled", buttons["Refresh suggestions"].cget("state"))
            self.assertEqual(gui_theme.THEME["btn_secondary"], buttons["Refresh suggestions"].cget("bg"))
            self.assertEqual(gui_theme.THEME["btn_secondary"], use.cget("bg"))
            ticks = []
            root.after(0, lambda: ticks.append(True))
            root.update()
            self.assertEqual([True], ticks)
            use.invoke()
            self.assertEqual(1, review.call_count)
            release.set()
            deadline = time.monotonic() + 3
            while not error.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            review.assert_called_once_with((("quasar", "Snares"),), "approved")
            self.assertIn("no longer supported", error.call_args.args[1])
            self.assertIn("check saved rules before retrying", status.cget("text"))
            self.assertEqual(1, len(tree.selection()))
            self.assertEqual("normal", buttons["Use this suggestion"].cget("state"))
            self.assertEqual("normal", buttons["Use all suggestions"].cget("state"))
            self.assertEqual("normal", buttons["Hide suggestion"].cget("state"))
            self.assertEqual("normal", buttons["Refresh suggestions"].cget("state"))
            self.assertEqual(gui_theme.THEME["btn_secondary"], buttons["Refresh suggestions"].cget("bg"))
            root._closing = True
            with mock.patch.object(tab_matrix.rule_suggester, "suggest_rules") as scan:
                use.invoke()
                tab_matrix.rescan_suggestions()
            scan.assert_not_called()
            self.assertEqual(1, review.call_count)

    def test_several_selected_suggestions_are_checked_once_and_place_is_kept(self):
        root = self.create_root()
        status = tk.Label(root)
        candidates = [
            {"token": word, "target": "Snares", "pattern": rf"\b{word}\w*\b", "count": 30 - index,
             "status": "pending", "evidence_source": "live_manual"}
            for index, word in enumerate(("alpha", "bravo", "charlie"))
        ]
        def approve(selections, _decision):
            for item in candidates:
                if (item["token"], item["target"]) in selections:
                    item["status"] = "approved"
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", candidates), \
                mock.patch.object(sorter_engine, "review_learning_candidates", side_effect=approve) as review:
            tab_matrix.build(root, status)
            tree = self.show_candidate_table(root)
            tree.selection_set(tree.get_children()[:2])
            root.update()
            widgets, buttons = [root], {}
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
            buttons["Select all"].invoke()
            root.update()
            self.assertEqual(3, len(tree.selection()))
            review.assert_not_called()
            self.assertTrue(all(item["status"] == "pending" for item in candidates))
            tree.selection_set(tree.get_children()[:2])
            root.update()
            use = buttons["Use 2 selected suggestions"]
            self.assertIn("Hide 2 selected", buttons)
            use.invoke()
            deadline = time.monotonic() + 2
            while len(tree.get_children()) != 1 and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
        review.assert_called_once_with((("alpha", "Snares"), ("bravo", "Snares")), "approved")
        remaining = tree.get_children()
        self.assertEqual(1, len(remaining))
        self.assertEqual((remaining[0],), tree.selection(), "The next suggestion is selected for review.")
        self.assertEqual("Use this suggestion", use.cget("text"))

    def test_clear_suggestions_hides_both_sample_types_but_keeps_active_rules(self):
        root = self.create_root()
        status = tk.Label(root)
        candidates = [
            {"token": word, "target": "Snares", "pattern": word, "count": 30,
             "status": "pending", "library_root": library}
            for word, library in (("alpha", self.temp_dir.name), ("bravo", self.temp_dir.name),
                                  ("other", os.path.join(self.temp_dir.name, "other")))
        ]
        def hide(selections, decision, *, library_root):
            self.assertEqual("rejected", decision)
            self.assertEqual(self.temp_dir.name, library_root)
            for candidate in candidates:
                if (candidate["token"], candidate["target"]) in selections:
                    candidate["status"] = "rejected"

        loop = {"token": "rhodes", "target": "Melodic & Harmonic", "count": 25,
                "evidence_total": 25, "status": "pending", "library_root": self.temp_dir.name}
        active_loop = {**loop, "token": "shaker", "status": "approved"}
        def hide_loop(_selections, _decision):
            loop["status"] = "rejected"

        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", candidates), \
                mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", [loop, active_loop]), \
                mock.patch.object(tab_matrix.loop_rule_suggester, "review_loop_role_suggestions",
                                  side_effect=hide_loop) as loop_review, \
                mock.patch.object(sorter_engine, "review_learning_candidates", side_effect=hide) as review, \
                mock.patch.object(tab_matrix, "ask_confirm", side_effect=[False, True]) as confirm:
            tab_matrix.build(root, status)
            pending, buttons = [root], {}
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
            clear = buttons["Clear suggestions…"]
            clear.invoke()
            review.assert_not_called()
            self.assertIn("Active rules and files won't change", confirm.call_args.args[2])
            clear.invoke()
            deadline = time.monotonic() + 3
            while len(tab_matrix._candidate_tree.get_children()) != 1 and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual(1, len(tab_matrix._candidate_tree.get_children()))
            self.assertEqual("disabled", clear.cget("state"))
            self.assertEqual("pending", candidates[2]["status"])
            self.assertIn("Dismissed 3 suggestions", status.cget("text"))
            self.assertEqual("approved", active_loop["status"])
            loop_review.assert_called_once_with(
                (("rhodes", "Melodic & Harmonic", self.temp_dir.name),), "rejected",
            )
            review.assert_called_once_with(
                (("alpha", "Snares"), ("bravo", "Snares")), "rejected",
                library_root=self.temp_dir.name,
            )

    def test_clear_suggestions_persists_without_changing_rules(self):
        root = self.create_root()
        status = tk.Label(root)
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            config = json.load(handle)
        config["LEARNED_RULE_CANDIDATES"] = [
            {"token": word, "target": "Claps", "pattern": word, "count": 30,
             "status": "pending", "library_root": self.temp_dir.name}
            for word in ("alpha", "bravo")
        ]
        sorter_engine._write_config(config, create_backup=False)
        sorter_engine.load_external_config()
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=True):
            tab_matrix.build(root, status)
            pending = [root]
            clear = None
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Clear suggestions…":
                    clear = widget
            self.assertIsNotNone(clear)
            clear.invoke()
            deadline = time.monotonic() + 3
            while tab_matrix._candidate_tree.get_children() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual((), tab_matrix._candidate_tree.get_children())
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(["rejected", "rejected"],
                         [item["status"] for item in saved["LEARNED_RULE_CANDIDATES"]])
        self.assertEqual(config["DRUM_KEYWORDS"], saved["DRUM_KEYWORDS"])
        self.assertEqual(config["RULE_METADATA"], saved["RULE_METADATA"])

    def test_shared_refresh_checks_one_shots_and_loops_and_reports_waiting_suggestions(self):
        root = self.create_root()
        status = tk.Label(root)
        loop = {"token": "nebula", "target": "Vocals", "count": 20, "evidence_total": 20, "examples": [],
                "min_files": 20, "min_share": 0.95, "library_root": self.temp_dir.name}
        with mock.patch.object(gui_theme, "start_background_job", return_value=None):
            tab_matrix.build(root, status)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
        with mock.patch.object(tab_matrix.rule_suggester, "suggest_rules", return_value=[]) as one_shots, \
                mock.patch.object(tab_matrix.loop_rule_suggester, "suggest_loop_role_rules",
                                  return_value=[loop]) as loops:
            tab_matrix.rescan_suggestions()
            deadline = time.monotonic() + 5
            while "Suggestions checked" not in status.cget("text") and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
        one_shots.assert_called_with(self.temp_dir.name)
        loops.assert_called_with(self.temp_dir.name)
        self.assertIn("1 loop suggestion", status.cget("text"))
        self.assertIn("Sample overrides", status.cget("text"))

    def test_loop_layout_summary_is_visible_and_failed_scan_cannot_be_applied(self):
        root = self.create_root()
        result = sorter_engine.recommend_loop_layout(self.temp_dir.name)
        result["role_taxonomy"] = {
            "total": 2,
            "categories": {
                "Drums & Percussion": 1, "Bass & Low End": 0, "Melodic & Harmonic": 0,
                "Vocals": 0, "FX, Texture & Ambience": 0, "Kits, Stems & Phrases": 0,
                "Needs review": 1,
            },
            "examples": [{
                "path": os.path.join(self.temp_dir.name, "mystery.wav"),
                "role": "Needs review", "basis": "no clear role/use hint",
            }],
        }
        def find_widgets(window):
            widgets, pending = [], [window]
            while pending:
                widget = pending.pop()
                widgets.append(widget)
                pending.extend(widget.winfo_children())
            return widgets
        with mock.patch.object(sorter_engine, "recommend_loop_layout", return_value=result), \
                mock.patch.object(sorter_engine, "LOOP_LAYOUT", ["bpm", "key"]):
            win = tab_matrix.open_loop_layout(root, self.temp_dir.name)
            widgets = find_widgets(win)
            use = next(widget for widget in widgets if isinstance(widget, tk.Button) and widget.cget("text") == "Use recommended")
            deadline = time.monotonic() + 3
            while use.cget("state") == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual("normal", use.cget("state"))
            texts = [widget.cget("text") for widget in widgets if isinstance(widget, tk.Label)]
            summary = next(text for text in texts if text.startswith("Recommended:"))
            self.assertIn("1 loop has no clear role yet", summary)
            self.assertNotIn("tagged loops", summary)
            self.assertNotIn("preview", summary)
            self.assertNotIn("Tempo", summary)
            self.assertNotIn("Musical key", summary)
            options = [widget for widget in widgets if isinstance(widget, tk.Checkbutton)]
            self.assertTrue(options)
            self.assertTrue(all(not widget.winfo_ismapped() for widget in options))
            advanced = next(widget for widget in widgets
                            if isinstance(widget, tk.Button) and widget.cget("text") == "Advanced layout…")
            advanced.invoke()
            root.update()
            self.assertTrue(all(widget.winfo_ismapped() for widget in find_widgets(win)
                                if isinstance(widget, tk.Checkbutton)))
            for button in find_widgets(win):
                if isinstance(button, tk.Button):
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                         win.winfo_rooty() + win.winfo_height())
            advanced.invoke()
            root.update()
            self.assertEqual(["bpm", "key"], sorter_engine.LOOP_LAYOUT)
            save = next(widget for widget in widgets
                        if isinstance(widget, tk.Button) and widget.cget("text") == "Save")
            with mock.patch.object(tab_matrix, "_sync_config_state", return_value=True) as sync:
                save.invoke()
            saved = {"LOOP_LAYOUT": ["bpm", "key"]}
            sync.call_args.args[1](saved)
            self.assertEqual(["role"], saved["LOOP_LAYOUT"])
            widgets = find_widgets(win)
            self.assertFalse(any(isinstance(widget, ttk.Progressbar) and widget.winfo_ismapped()
                                 for widget in widgets))
            self.assertFalse(any(isinstance(widget, tk.Button) and widget.cget("text") == "Evidence" for widget in widgets))
            for button in (use,):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), win.winfo_rooty() + win.winfo_height())
            win.destroy()
        with mock.patch.object(sorter_engine, "recommend_loop_layout", side_effect=ValueError("Invalid manual sidecar")):
            win = tab_matrix.open_loop_layout(root, self.temp_dir.name)
            widgets = find_widgets(win)
            deadline = time.monotonic() + 3
            while not any("Invalid manual sidecar" in widget.cget("text") for widget in widgets if isinstance(widget, tk.Label)) and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(any("Invalid manual sidecar" in widget.cget("text") for widget in widgets if isinstance(widget, tk.Label)))
            for button in widgets:
                if isinstance(button, tk.Button) and button.cget("text") == "Use recommended":
                    self.assertEqual("disabled", button.cget("state"))

    def test_loop_suggestions_share_sample_overrides_and_keep_layout_separate(self):
        root = self.create_root()
        status = ttk.Label(root)
        one_shot = {"token": "snap", "target": "Claps", "count": 25, "pattern": r"\bsnap\b",
                    "status": "pending"}
        loops = [
            {"token": "snap", "target": "Drums & Percussion", "count": 30, "evidence_total": 31,
             "status": state, "library_root": library}
            for state, library in (("pending", self.temp_dir.name), ("approved", self.temp_dir.name),
                                   ("pending", os.path.join(self.temp_dir.name, "other")))
        ]
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", [one_shot]), \
                mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", loops):
            tab_matrix.build(root, status)
            pending, buttons, notebook = [root], {}, None
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
                if isinstance(widget, ttk.Notebook):
                    notebook = widget
            self.assertNotIn("Review loop suggestions…", buttons)
            self.assertEqual("Folder layout", notebook.tab(0, "text").strip())
            tree = self.show_candidate_table(root)
            rows = tree.get_children()
            self.assertEqual(3, len(rows))
            self.assertEqual(["One-shot", "Loop", "Loop"], [tree.set(row, "Type") for row in rows])
            self.assertEqual(["Review", "Review", "In use"], [tree.set(row, "State") for row in rows])
            tree.selection_set(rows[-1])
            root.update()
            self.assertEqual("normal", buttons["Stop using loop suggestion"].cget("state"))
            self.assertEqual("disabled", buttons["Use this suggestion"].cget("state"))
            self.assertEqual("disabled", buttons["Hide suggestion"].cget("state"))

    def test_shared_suggestions_route_same_word_by_type_and_report_partial_failure(self):
        root = self.create_root()
        status = tk.Label(root)
        shot = {"token": "snap", "target": "Claps", "count": 25, "pattern": r"\bsnap\b",
                "status": "pending"}
        loop = {"token": "snap", "target": "Drums & Percussion", "count": 30,
                "evidence_total": 30, "status": "pending", "library_root": self.temp_dir.name}

        def save_shots(*_args):
            shot["status"] = "approved"

        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", [shot]), \
                mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", [loop]), \
                mock.patch.object(sorter_engine, "review_learning_candidates", side_effect=save_shots) as shots, \
                mock.patch.object(tab_matrix.loop_rule_suggester, "review_loop_role_suggestions",
                                  side_effect=ValueError("Loop evidence changed")) as loops, \
                mock.patch.object(tab_matrix.messagebox, "showerror") as error:
            tab_matrix.build(root, status)
            tree = self.show_candidate_table(root)
            tree.selection_set(tree.get_children())
            root.update()
            pending, use = [root], None
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Use 2 selected suggestions":
                    use = widget
            use.invoke()
            deadline = time.monotonic() + 3
            while not error.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            shots.assert_called_once_with((("snap", "Claps"),), "approved")
            loops.assert_called_once_with((("snap", "Drums & Percussion", self.temp_dir.name),), "approved")
            self.assertIn("1 suggestion(s) saved", status.cget("text"))
            self.assertNotIn("no selected rules added", status.cget("text"))
            self.assertEqual("pending", loop["status"])
            self.assertEqual(1, len(tree.get_children()))
            self.assertEqual(tree.get_children(), tree.selection())

    def test_shared_loop_approval_can_be_stopped_without_reviewing_one_shots(self):
        root = self.create_root()
        status = tk.Label(root)
        loop = {"token": "rhodes", "target": "Melodic & Harmonic", "count": 25,
                "evidence_total": 25, "status": "pending", "library_root": self.temp_dir.name}
        def approve(_selections, _decision):
            loop["status"] = "approved"
        def stop(_token):
            loop["status"] = "removed"
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", []), \
                mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", [loop]), \
                mock.patch.object(sorter_engine, "review_learning_candidates") as shots, \
                mock.patch.object(tab_matrix.loop_rule_suggester, "review_loop_role_suggestions",
                                  side_effect=approve) as review, \
                mock.patch.object(tab_matrix.loop_rule_suggester, "remove_loop_role_hint",
                                  side_effect=stop) as remove, \
                mock.patch.object(tab_matrix, "ask_confirm", side_effect=[False, True]):
            tab_matrix.build(root, status)
            tree = self.show_candidate_table(root)
            tree.selection_set(tree.get_children()[0])
            root.update()
            pending, buttons = [root], {}
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
            buttons["Use this suggestion"].invoke()
            deadline = time.monotonic() + 3
            while "Approved" not in status.cget("text") and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            review.assert_called_once_with(
                (("rhodes", "Melodic & Harmonic", self.temp_dir.name),), "approved",
            )
            self.assertEqual("In use", tree.set(tree.get_children()[0], "State"))
            stop_button = buttons["Stop using loop suggestion"]
            self.assertEqual("normal", stop_button.cget("state"))
            stop_button.invoke()
            remove.assert_not_called()
            stop_button.invoke()
            deadline = time.monotonic() + 3
            while tree.get_children() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual((), tree.get_children())
            remove.assert_called_once_with("rhodes")
            shots.assert_not_called()

    def test_rule_suggestion_refresh_is_next_to_its_results(self):
        root = self.create_root()
        status = ttk.Label(root)
        with mock.patch.object(gui_theme, "start_background_job", return_value=None):
            tab_matrix.build(root, status)

        pending = [root]
        widgets = []
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        refresh_buttons = [
            widget for widget in widgets
            if isinstance(widget, tk.Button)
            and widget.cget("text") == "Refresh suggestions"
        ]
        self.assertEqual(1, len(refresh_buttons))
        self.assertIs(
            refresh_buttons[0].master.master,
            tab_matrix._candidate_tree.master.master,
        )
        import_profile = next(
            widget for widget in widgets
            if isinstance(widget, tk.Button) and widget.cget("text") == "Import profile…"
        )
        self.assertNotIn(
            refresh_buttons[0], import_profile.master.winfo_children()
        )

    def test_loop_suggestion_review_is_optional_and_reports_empty_results(self):
        root = self.create_root()
        threads = []
        def start_fixture_scan(_owner, target, **_kwargs):
            thread = threading.Thread(target=target)
            thread.start()
            threads.append(thread)
            return thread
        with mock.patch.object(gui_theme, "start_background_job", side_effect=start_fixture_scan):
            win = tab_matrix.open_loop_role_suggestions(root, self.temp_dir.name)
        widgets = []
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            root.update()
            widgets = [win]
            pending = [win]
            while pending:
                widget = pending.pop()
                widgets.append(widget)
                pending.extend(widget.winfo_children())
            statuses = [
                widget.cget("text") for widget in widgets
                if isinstance(widget, tk.Label)
            ]
            if any("No new suggestions" in text for text in statuses):
                break
            time.sleep(0.01)

        button_labels = {
            widget.cget("text") for widget in widgets if isinstance(widget, tk.Button)
        }
        self.assertTrue({
            "Use this suggestion", "Use all suggestions",
            "Hide suggestion", "Stop using this suggestion",
            "Refresh suggestions",
        }.issubset(button_labels))
        self.assertTrue(any("No new suggestions" in text for text in statuses))
        win.destroy()
        for thread in threads:
            thread.join(3)

    def test_loop_suggestion_controls_fit_minimum_window(self):
        root = self.create_root()
        with mock.patch.object(gui_theme, "start_background_job", return_value=None):
            win = tab_matrix.open_loop_role_suggestions(root, self.temp_dir.name)
        win.geometry("720x360")
        root.update()
        pending = [win]
        buttons = {}
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button):
                buttons[widget.cget("text")] = widget
        for name in (
            "Refresh suggestions", "Hidden suggestions…", "Close", "Use this suggestion",
            "Use all suggestions", "Hide suggestion", "Stop using this suggestion",
        ):
            button = buttons[name]
            self.assertTrue(button.winfo_ismapped(), name)
            self.assertGreaterEqual(button.winfo_rooty(), win.winfo_rooty(), name)
            self.assertLessEqual(
                button.winfo_rooty() + button.winfo_height(),
                win.winfo_rooty() + win.winfo_height(), name,
            )
        win.destroy()

    def test_quarantine_shows_legacy_decisions_and_restores_without_enabling_rule(self):
        root = self.create_root()
        sorter_engine.record_learning_evidence([("quasar", "Snares")] * 20)
        sorter_engine.review_learning_candidate("quasar", "Snares", "rejected")
        win = tab_matrix.open_suggestion_quarantine(root)
        win.geometry("560x300")
        root.update()
        pending = [win]
        widgets = []
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
        restore = next(
            widget for widget in widgets
            if isinstance(widget, tk.Button) and widget.cget("text") == "Restore for review"
        )
        self.assertEqual(1, len(tree.get_children()))
        self.assertIn("Older suggestion", tree.item(tree.get_children()[0], "values")[3])
        tree.selection_set(tree.get_children()[0])
        tree.event_generate("<<TreeviewSelect>>")
        root.update()
        self.assertEqual("normal", restore.cget("state"))
        with mock.patch.object(
            sorter_engine, "restore_quarantined_suggestion", side_effect=OSError("write failed")
        ), mock.patch.object(tab_matrix.messagebox, "showerror") as error:
            restore.invoke()
        error.assert_called_once()
        self.assertEqual(1, len(tree.get_children()))
        self.assertEqual("rejected", sorter_engine.LEARNED_RULE_CANDIDATES[0]["status"])
        restore.invoke()
        root.update()
        self.assertEqual([], list(tree.get_children()))
        self.assertEqual("stale", sorter_engine.LEARNED_RULE_CANDIDATES[0]["status"])
        self.assertNotIn(r"\bquasar\w*\b", sorter_engine.DRUM_KEYWORDS)
        self.assertTrue(restore.winfo_ismapped())
        self.assertLessEqual(
            restore.winfo_rooty() + restore.winfo_height(),
            win.winfo_rooty() + win.winfo_height(),
        )
        win.destroy()

    def test_loop_suggestion_approval_rechecks_evidence_in_background(self):
        root = self.create_root()
        threads = []
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        candidate = {
            "token": "quasar", "target": "Drums & Percussion", "count": 20,
            "evidence_total": 20, "examples": ["Quasar_Drum_Loop_100.wav"],
            "library_root": self.temp_dir.name, "min_files": 20, "min_share": 0.9,
            "status": "pending",
        }

        def start_fixture_job(_owner, target, **_kwargs):
            thread = threading.Thread(target=target)
            thread.start()
            threads.append(thread)
            return thread

        def recheck(*_args):
            started.set()
            if not release.wait(3):
                raise ValueError("Recheck timed out")
            raise ValueError("A selected loop suggestion is no longer supported")

        with mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", [candidate]), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "suggest_loop_role_rules", return_value=[]), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "store_loop_role_suggestions", return_value=0), \
             mock.patch.object(gui_theme, "start_background_job", side_effect=start_fixture_job), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "review_loop_role_suggestions", side_effect=recheck) as review, \
             mock.patch.object(tab_matrix.messagebox, "showerror") as error, \
             mock.patch.object(tab_matrix, "show_notice") as show_notice:
            win = tab_matrix.open_loop_role_suggestions(root, self.temp_dir.name)

            def find_widgets():
                found, pending = [], [win]
                while pending:
                    widget = pending.pop()
                    found.append(widget)
                    pending.extend(widget.winfo_children())
                return found

            widgets = find_widgets()
            candidate_tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                root.update()
                widgets = find_widgets()
                if candidate_tree.get_children() and any(
                    isinstance(widget, tk.Label)
                    and widget.cget("text") == "No new suggestions; your current filing rules are unchanged."
                    for widget in widgets
                ):
                    break
                time.sleep(0.01)
            self.assertTrue(candidate_tree.get_children())
            candidate_tree.selection_set(candidate_tree.get_children()[0])
            candidate_tree.event_generate("<<TreeviewSelect>>")
            root.update()

            widgets = find_widgets()
            buttons = {
                widget.cget("text"): widget for widget in widgets
                if isinstance(widget, tk.Button)
            }
            buttons["Use this suggestion"].invoke()
            self.assertTrue(started.wait(1))
            self.assertEqual(2, len(threads))
            self.assertTrue(threads[-1].is_alive())
            for name in ("Use this suggestion", "Use all suggestions", "Hide suggestion"):
                self.assertEqual("disabled", buttons[name].cget("state"))
            ticks = []
            root.after(0, lambda: ticks.append(True))
            root.update()
            self.assertEqual([True], ticks)

            release.set()
            deadline = time.monotonic() + 3
            while not error.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            review.assert_called_once_with(
                (("quasar", "Drums & Percussion", self.temp_dir.name),), "approved"
            )
            self.assertIn("no longer supported", error.call_args.args[1])
            self.assertTrue(any(
                isinstance(widget, tk.Label) and "Saving did not finish." in widget.cget("text")
                for widget in widgets
            ))
            for name in ("Use this suggestion", "Hide suggestion"):
                self.assertEqual("normal", buttons[name].cget("state"))
            win.destroy()
        for thread in threads:
            thread.join(3)

    def test_loop_use_all_rechecks_the_current_library_suggestions(self):
        root = self.create_root()
        threads = []
        candidates = [
            {
                "token": token, "target": "Drums & Percussion", "count": 20,
                "evidence_total": 20, "examples": [f"{token}_Drum_Loop.wav"],
                "library_root": self.temp_dir.name, "min_files": 20,
                "min_share": 0.9, "status": "pending",
            }
            for token in ("quasar", "nebula")
        ]

        def start_fixture_job(_owner, target, **_kwargs):
            thread = threading.Thread(target=target)
            thread.start()
            threads.append(thread)
            return thread

        with mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", candidates), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "suggest_loop_role_rules", return_value=[]), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "store_loop_role_suggestions", return_value=0), \
             mock.patch.object(gui_theme, "start_background_job", side_effect=start_fixture_job), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "review_loop_role_suggestions") as review, \
             mock.patch.object(tab_matrix, "ask_confirm", return_value=True) as confirm:
            win = tab_matrix.open_loop_role_suggestions(root, self.temp_dir.name)

            def find_widgets():
                found, pending = [], [win]
                while pending:
                    widget = pending.pop()
                    found.append(widget)
                    pending.extend(widget.winfo_children())
                return found

            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                root.update()
                if any(
                    isinstance(widget, tk.Label)
                    and widget.cget("text") == "No new suggestions; your current filing rules are unchanged."
                    for widget in find_widgets()
                ):
                    break
                time.sleep(0.01)
            widgets = find_widgets()
            buttons = {
                widget.cget("text"): widget for widget in widgets
                if isinstance(widget, tk.Button)
            }
            buttons["Use all suggestions"].invoke()
            confirm.assert_called_once()

            deadline = time.monotonic() + 3
            while not review.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            review.assert_called_once_with(
                (("quasar", "Drums & Percussion", self.temp_dir.name),
                 ("nebula", "Drums & Percussion", self.temp_dir.name)),
                "approved",
            )
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                root.update()
                if any(
                    isinstance(widget, tk.Label)
                    and widget.cget("text").startswith("Approved 2 suggestions.")
                    for widget in find_widgets()
                ):
                    break
                time.sleep(0.01)
            self.assertTrue(any(
                isinstance(widget, tk.Label)
                and widget.cget("text").startswith("Approved 2 suggestions.")
                for widget in find_widgets()
            ))
            win.destroy()
        for thread in threads:
            thread.join(3)

    def test_loop_stop_using_confirms_and_removes_selected_hint(self):
        root = self.create_root()
        threads = []
        candidate = {
            "token": "quasar", "target": "Drums & Percussion", "count": 20,
            "evidence_total": 20, "examples": ["Quasar_Drum_Loop.wav"],
            "library_root": self.temp_dir.name, "min_files": 20, "min_share": 0.9,
            "status": "approved",
        }

        def start_fixture_job(_owner, target, **_kwargs):
            thread = threading.Thread(target=target)
            thread.start()
            threads.append(thread)
            return thread

        with mock.patch.object(sorter_engine, "LOOP_ROLE_CANDIDATES", [candidate]), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "suggest_loop_role_rules", return_value=[]), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "store_loop_role_suggestions", return_value=0), \
             mock.patch.object(gui_theme, "start_background_job", side_effect=start_fixture_job), \
             mock.patch.object(tab_matrix.loop_rule_suggester, "remove_loop_role_hint") as remove, \
             mock.patch.object(tab_matrix, "ask_confirm", return_value=True) as confirm:
            win = tab_matrix.open_loop_role_suggestions(root, self.temp_dir.name)

            def find_widgets():
                found, pending = [], [win]
                while pending:
                    widget = pending.pop()
                    found.append(widget)
                    pending.extend(widget.winfo_children())
                return found

            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                root.update()
                if any(
                    isinstance(widget, tk.Label)
                    and widget.cget("text") == "No new suggestions; your current filing rules are unchanged."
                    for widget in find_widgets()
                ):
                    break
                time.sleep(0.01)
            widgets = find_widgets()
            tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
            tree.selection_set(tree.get_children()[0])
            tree.event_generate("<<TreeviewSelect>>")
            root.update()
            buttons = {
                widget.cget("text"): widget for widget in widgets
                if isinstance(widget, tk.Button)
            }
            buttons["Stop using this suggestion"].invoke()
            confirm.assert_called_once()

            deadline = time.monotonic() + 3
            while not remove.called and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            remove.assert_called_once_with("quasar")
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not any(
                isinstance(widget, tk.Label)
                and widget.cget("text") == "Stopped using this suggestion; no files moved."
                for widget in find_widgets()
            ):
                root.update()
                time.sleep(0.01)
            self.assertTrue(any(
                isinstance(widget, tk.Label)
                and widget.cget("text") == "Stopped using this suggestion; no files moved."
                for widget in find_widgets()
            ))
            win.destroy()
        for thread in threads:
            thread.join(3)

    def test_rules_use_all_submits_one_atomic_review(self):
        root = self.create_root()
        status = ttk.Label(root)
        candidates = [
            {"token": token, "target": "Snares", "pattern": rf"\b{token}\w*\b", "count": 20, "status": "pending"}
            for token in ("quasar", "nebula")
        ]
        candidates.extend(
            {"token": f"legacy{count}", "target": "Nature", "pattern": rf"\blegacy{count}\b",
             "count": count, "status": "pending"}
            for count in (5, 7, 19)
        )
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", candidates), mock.patch.object(
            sorter_engine, "review_learning_candidates"
        ) as review, mock.patch.object(tab_matrix, "ask_confirm", return_value=True):
            tab_matrix.build(root, status)
            rows = tab_matrix._candidate_tree.get_children()
            self.assertEqual(2, len(rows))
            self.assertTrue(all(int(tab_matrix._candidate_tree.item(row, "values")[3]) >= 20 for row in rows))
            widgets = [root]
            use_all = None
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, tk.Button) and widget.cget("text") == "Use all suggestions":
                    use_all = widget
            self.assertIsNotNone(use_all)
            use_all.invoke()
            deadline = time.monotonic() + 3
            while use_all.cget("state") == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            review.assert_called_once_with((("quasar", "Snares"), ("nebula", "Snares")), "approved")
            self.assertIn("Approved 2 suggestions.", status.cget("text"))

    def test_one_shot_use_all_waits_for_gold_suggestions_to_be_reviewed(self):
        root = self.create_root()
        root.geometry("1020x620")
        original_scale = float(root.tk.call("tk", "scaling"))
        self.addCleanup(root.tk.call, "tk", "scaling", original_scale)
        root.tk.call("tk", "scaling", 1.8)
        status = ttk.Label(root)
        candidates = [
            {"token": token, "target": "Snares", "pattern": rf"\b{token}\w*\b",
             "count": 20, "status": "pending"}
            for token in ("quasar", "nebula")
        ]
        candidates[1]["sound_check"] = {
            "state": "ok", "checked": 20, "agree": 0, "other": "Kicks",
        }
        with mock.patch.object(sorter_engine, "LEARNED_RULE_CANDIDATES", candidates), \
                mock.patch.object(sorter_engine, "review_learning_candidates") as review:
            tab_matrix.build(root, status)
            root.update()
            widgets, buttons, hints = [root], {}, []
            while widgets:
                widget = widgets.pop()
                widgets.extend(widget.winfo_children())
                if isinstance(widget, tk.Button):
                    buttons[widget.cget("text")] = widget
                elif isinstance(widget, tk.Label) and "Review gold suggestions individually" in widget.cget("text"):
                    hints.append(widget)
                elif isinstance(widget, ttk.Notebook):
                    widget.select(1)
            root.update()
            use_all = buttons["Use all suggestions"]
            self.assertEqual("disabled", use_all.cget("state"))
            self.assertTrue(hints[0].winfo_ismapped())
            for widget in (use_all, hints[0], buttons["Hide suggestion"]):
                self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                     root.winfo_rootx() + root.winfo_width())
                self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                     root.winfo_rooty() + root.winfo_height())
            use_all.invoke()
            review.assert_not_called()
            tree = self.show_candidate_table(root)
            tree.focus_force()
            tree.event_generate("<Control-a>")
            root.update()
            self.assertEqual(2, len(tree.selection()))
            self.assertTrue(tree.bind("<Command-a>"))
            gold = next(row for row in tree.get_children() if "sound_disagrees" in tree.item(row, "tags"))
            tree.selection_set(gold)
            root.update()
            self.assertEqual("normal", buttons["Use this suggestion"].cget("state"))
            candidates[1]["status"] = "rejected"
            tab_matrix.refresh_matrix_data()
            tree._update_review_controls()
            self.assertEqual("normal", use_all.cget("state"))
            self.assertFalse(hints[0].winfo_manager())

            started, release = threading.Event(), threading.Event()
            self.addCleanup(release.set)
            def wait_for_scan(_library):
                started.set()
                if not release.wait(3):
                    raise ValueError("Scan timed out")
                return []
            with mock.patch.object(tab_matrix.rule_suggester, "suggest_rules", side_effect=wait_for_scan), \
                    mock.patch.object(tab_matrix.rule_suggester, "add_suggestions_as_candidates"), \
                    mock.patch.object(tab_matrix.loop_rule_suggester, "suggest_loop_role_rules", return_value=[]), \
                    mock.patch.object(tab_matrix.loop_rule_suggester, "store_loop_role_suggestions"), \
                    mock.patch.object(tab_matrix.sound_match, "fingerprint_status", return_value=None):
                tab_matrix.rescan_suggestions()
                self.assertTrue(started.wait(1))
                self.assertEqual("disabled", use_all.cget("state"))
                release.set()
                deadline = time.monotonic() + 3
                while use_all.cget("state") == "disabled" and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertEqual("normal", use_all.cget("state"))

    def test_xo_destination_verification_keeps_ui_responsive_and_can_be_cancelled(self):
        root = self.create_root()
        xo_dialog.open_xo_builder(root)
        win = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
        pending, widgets = [win], []
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        scan = next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Scan")
        build = next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Build folder")
        cancel = next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Cancel")
        stats = {"scanned": 1, "unclassified": 0, "loops_skipped": 0}
        with mock.patch("xo_dialog.xo_filter.build_plan", return_value=({"Kicks": ["fixture.wav"]}, stats)):
            scan.invoke()
            deadline = time.monotonic() + 3
            while scan.cget("state") == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
        entered = threading.Event()
        worker_threads, heartbeats = [], []
        def blocked_review(*args, should_cancel, status, **kwargs):
            worker_threads.append(threading.get_ident())
            status("Checking previous output: fixture.wav")
            entered.set()
            deadline = time.monotonic() + 3
            while not should_cancel() and time.monotonic() < deadline:
                time.sleep(0.01)
            if not should_cancel():
                raise TimeoutError("UI failed to cancel blocked verification")
            raise xo_dialog.xo_filter.BuildCancelled()
        with mock.patch("xo_dialog.xo_filter.review_output_destination", side_effect=blocked_review), \
                mock.patch("xo_dialog.xo_filter.rebuild_folder") as rebuild:
            build.invoke()
            self.assertTrue(entered.wait(1))
            root.after(0, lambda: heartbeats.append(True))
            deadline = time.monotonic() + 3
            while not any(
                isinstance(w, tk.Label) and "Checking previous output: fixture.wav" in w.cget("text")
                for w in widgets
            ) and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual([True], heartbeats)
            self.assertNotEqual(threading.get_ident(), worker_threads[0])
            self.assertFalse(any(
                isinstance(w, tk.Label) and "Elapsed:" in w.cget("text") for w in widgets
            ))
            self.assertTrue(cancel.winfo_ismapped())
            cancel.invoke()
            while scan.cget("state") == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(any(
                isinstance(w, tk.Label) and "Build cancelled" in w.cget("text") for w in widgets
            ))
            rebuild.assert_not_called()

    def test_xo_simple_scan_loop_filter_and_failed_rescan_disable_build(self):
        output_parent = tempfile.TemporaryDirectory()
        self.addCleanup(output_parent.cleanup)
        root = self.create_root()
        with mock.patch.object(xo_dialog, "DEFAULT_DEST", os.path.join(output_parent.name, "XO")):
            xo_dialog.open_xo_builder(root)
        win = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
        widgets = []
        pending = [win]
        while pending:
            widget = pending.pop()
            widgets.append(widget)
            pending.extend(widget.winfo_children())
        scan = next(widget for widget in widgets if isinstance(widget, tk.Button) and widget.cget("text") == "Scan")
        build = next(widget for widget in widgets if isinstance(widget, tk.Button) and widget.cget("text") == "Build folder")
        controls = [
            widget.cget("text") for widget in widgets
            if isinstance(widget, (tk.Button, tk.Checkbutton))
        ]
        self.assertEqual(
            {"Change…", "Scan", "Build folder", "Close", "Cancel", "Include loops (XO works best with one-shots)"},
            set(controls),
        )
        # Scope choices appear with the scan result instead of before it.
        root.update()
        self.assertFalse(any(
            widget.winfo_ismapped() for widget in widgets
            if isinstance(widget, tk.Checkbutton) and widget.cget("text").startswith(("Include", "Leave out"))
        ))
        status = next(
            widget for widget in widgets
            if isinstance(widget, tk.Label) and widget.cget("text") == "Click Scan to see what will be created."
        )
        loops = next(widget for widget in widgets if isinstance(widget, tk.Checkbutton)
                     and widget.cget("text").startswith("Include loops"))
        path = os.path.join(self.temp_dir.name, "unknown.wav")
        similar_path = os.path.join(self.temp_dir.name, "similar.wav")
        stats = {
            "scanned": 2, "unclassified": 0, "loops_skipped": 0,
        }

        def finish_scan():
            deadline = time.monotonic() + 3
            while scan.cget("state") == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual("normal", scan.cget("state"))

        with mock.patch(
            "xo_dialog.xo_filter.build_plan", return_value=({"Snares": [path, similar_path]}, stats)
        ) as plan, mock.patch("sound_match.near_identical_groups") as compare:
            scan.invoke()
            finish_scan()
            self.assertFalse(plan.call_args.kwargs.get("use_live_tags", False))
            self.assertFalse(plan.call_args.kwargs["include_loops"])
            loops.invoke()
            finish_scan()
            self.assertEqual(2, plan.call_count)
            self.assertTrue(plan.call_args.kwargs["include_loops"])
            compare.assert_not_called()
        self.assertEqual("normal", build.cget("state"))
        import library_jobs
        with library_jobs.coordinator.claim("Import"), mock.patch(
            "gui_theme.messagebox.showwarning"
        ) as busy, mock.patch("xo_dialog.xo_filter.build_plan") as blocked_scan, mock.patch(
            "xo_dialog.xo_filter.rebuild_folder"
        ) as blocked_build:
            scan.invoke()
            build.invoke()
        self.assertEqual(2, busy.call_count)
        blocked_scan.assert_not_called()
        blocked_build.assert_not_called()
        self.assertEqual("normal", build.cget("state"))
        with mock.patch("xo_dialog.xo_filter.rebuild_folder", return_value={
            "linked": 1, "copied": 0, "existing": 0, "failed": 1,
            "cancelled": False,
            "errors": [{
                "source": path, "destination": os.path.join(output_parent.name, "XO", "Snares", "unknown.wav"),
                "error": "permission denied",
            }],
        }) as build_folder, mock.patch("xo_dialog.show_notice") as failure_notice:
            build.invoke()
            deadline = time.monotonic() + 3
            while "Build failed" not in status.cget("text") and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual({"Snares": [path, similar_path]}, build_folder.call_args.args[0])
            self.assertIn("Previous output was not replaced", status.cget("text"))
            self.assertIn("Resolve the reported file or destination problem", failure_notice.call_args.args[2])
            self.assertEqual(failure_notice.call_args.kwargs["cards"][0][0], path)
            self.assertIn("permission denied", failure_notice.call_args.kwargs["cards"][0][1])
        output = os.path.join(output_parent.name, "old-xo-output")
        os.mkdir(output)
        old_file = os.path.join(output, "keep.txt")
        with open(old_file, "wb") as handle:
            handle.write(b"older output")
        destination_entry = next(widget for widget in widgets if isinstance(widget, tk.Entry))
        destination_entry.delete(0, tk.END)
        destination_entry.insert(0, output)
        with mock.patch("xo_dialog.ask_confirm", return_value=False) as confirm, mock.patch(
            "xo_dialog.xo_filter.rebuild_folder",
        ) as rebuild:
            build.invoke()
            deadline = time.monotonic() + 3
            while confirm.call_count == 0 and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            confirm.assert_called_once()
            while scan.cget("state") == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            rebuild.assert_not_called()
        with mock.patch("xo_dialog.ask_confirm", return_value=True), mock.patch(
            "xo_dialog.xo_filter.rebuild_folder", return_value={
                "linked": 1, "copied": 0, "existing": 0, "failed": 0, "cancelled": False,
                "published": True, "retained_backup": output + ".previous-fixture",
            },
        ) as rebuild:
            build.invoke()
            deadline = time.monotonic() + 3
            while "Folder replaced" not in status.cget("text") and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(rebuild.call_args.kwargs["adopt_existing"])
            self.assertIn("Previous output retained at", status.cget("text"))
            self.assertIn("verify the expected sounds", status.cget("text"))
        with open(old_file, "rb") as handle:
            self.assertEqual(b"older output", handle.read())
        with mock.patch("xo_dialog.xo_filter.build_plan", side_effect=ValueError("Invalid XO folder configuration")):
            scan.invoke()
            finish_scan()
        self.assertEqual("disabled", build.cget("state"))
        self.assertTrue(any("Invalid XO folder configuration" in widget.cget("text")
                            for widget in widgets if isinstance(widget, tk.Label)))
        many_types = {f"Group {index}": [path] for index in range(40)}
        with mock.patch("xo_dialog.xo_filter.build_plan", return_value=(many_types, stats)):
            scan.invoke()
            finish_scan()
        win.geometry("640x580")
        root.update()
        self.assertTrue(build.winfo_ismapped())
        self.assertLessEqual(build.winfo_rooty() + build.winfo_height(), win.winfo_rooty() + win.winfo_height())
        canvas = next(widget for child in win.winfo_children() for widget in child.winfo_children()
                      if isinstance(widget, tk.Canvas))
        self.assertGreater(canvas.bbox("all")[3], canvas.winfo_height())
        canvas.yview_moveto(1)
        root.update()
        self.assertGreater(canvas.yview()[0], 0)

    def test_app_mounts_integrations_and_refreshes_browser_after_event(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "AbletonLibraryManager.pyw"
        )
        loader = importlib.machinery.SourceFileLoader("foundation_app", path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        def fake_organize(parent, _status):
            panel = ttk.Frame(parent)
            panel.open_favorite_suggestions = mock.Mock()
            panel.open_bloat_hub = mock.Mock()
            panel.open_review_priorities = mock.Mock()
            panel.open_clutter_review = mock.Mock()
            panel.open_folder_review = mock.Mock()
            panel.show_folder_review_issues = mock.Mock()
            panel.resume_sample_review = mock.Mock()
            panel.open_duplicate_review = mock.Mock()
            panel.open_favorites_when_ready = mock.Mock()
            panel.open_sound_types = mock.Mock()
            panel.cancel_bloat_report = mock.Mock()
            panel.bloat_status_var = tk.StringVar(parent, value="")
            panel.bloat_review_enabled = tk.BooleanVar(parent, value=True)
            panel._bloat_report_queue = None
            panel._folder_review_queue = None
            panel._folder_review_issues = ()
            panel._bloat_review_scope = "clutter"
            panel._bloat_workspace_states = {}
            return panel

        with mock.patch.object(module.tab_cover, "build"), mock.patch.object(
            module.tab_matrix, "build"
        ), mock.patch("tab_manage.ImportTab", side_effect=lambda parent, _status: ttk.Frame(parent)), mock.patch(
            "tab_manage.OrganizeTab", side_effect=fake_organize
        ), mock.patch.object(
            module, "ExclusionsTab", side_effect=ttk.Frame
        ), mock.patch.object(
            module, "ExperimentalTab", side_effect=lambda parent, _status: ttk.Frame(parent)
        ), mock.patch.object(TagsTab, "rescan_library"), mock.patch.object(
            TagsTab, "_request_sidebar_load"
        ), mock.patch.object(TagsTab, "_check_durations"):
            app = self.create_root(module.ProductionStudioManagerApp)
            app.tab_notebook.select(app.tags_panel)
            app.update()
            tab_labels = [
                app.tab_notebook.tab(tab, "text").strip()
                for tab in app.tab_notebook.tabs()
            ]
            self.assertEqual(6, len(tab_labels))
            self.assertIn("Add & Organize", tab_labels)
            self.assertIn("Integrations", [
                app.tab_notebook.tab(tab, "text").strip()
                for tab in app.tab_notebook.tabs()
            ])
            module.tab_matrix.build.assert_called_once_with(
                app.rules_panel, app.status_lbl, exclusions_factory=module.ExclusionsTab,
            )
            self.assertTrue(
                app.tab_notebook.tab(app.tags_panel, "text").strip().endswith("Library")
            )
            app.tags_panel._static_counts["old"] = {"All sounds": 100}
            app.tags_panel._page_index = 5
            with mock.patch.object(
                app.tags_panel, "_request_sidebar_load"
            ) as load_sidebar, mock.patch.object(
                app.tags_panel, "_render_results"
            ) as render:
                app.event_generate("<<LibraryChanged>>", when="tail")
                app.update()
            self.assertEqual({}, app.tags_panel._static_counts)
            self.assertEqual(0, app.tags_panel._page_index)
            render.assert_called_once_with(load_sidebar=False)
            load_sidebar.assert_called_once_with(self.temp_dir.name)

            def load_sidebar_now(library_root):
                tab = app.tags_panel
                tab._sidebar_generation += 1
                data = tab._load_sidebar_data(
                    library_root, "All sounds", False
                )
                tab._finish_sidebar_load(data, None, tab._sidebar_generation)

            with mock.patch.object(
                app.tags_panel, "_request_sidebar_load", side_effect=load_sidebar_now
            ):
                for count, filename in enumerate(("first.wav", "second.wav"), start=1):
                    asset_path = os.path.join(self.temp_dir.name, filename)
                    with open(asset_path, "wb") as handle:
                        handle.write(b"sound")
                    sorter_engine.index_asset(
                        asset_path, self.temp_dir.name, "test", 1.0, ["favorite"]
                    )
                    app.event_generate(
                        "<<LibraryChanged>>", when="tail"
                    )
                    app.update()
                    self.assertEqual(count, app.tags_panel._cached_total_count)
                    self.assertEqual(count, len(app.tags_panel._asset_paths))
                    self.assertIn(
                        f"({count})", app.tags_panel.collection_list.get(0)
                    )
                    self.assertIn(
                        f"library total: {count}",
                        app.tags_panel.total_label.cget("text")
                    )
            batch = mock.Mock()
            app.tags_panel._live_batch_dialog = batch
            app.request_graceful_shutdown()
            batch.close.assert_called_once_with()
            self.assertFalse(app._closing)
            app.tags_panel._live_batch_dialog = None
            app.tags_panel._refresh_running = True
            app.organize_panel.has_pending_job = lambda: False
            with mock.patch.object(app, "destroy") as destroy, mock.patch.object(app, "after") as schedule:
                app._wait_for_workers_before_close(0)
            destroy.assert_not_called()
            schedule.assert_called_once()
            app.tags_panel._refresh_running = False


if __name__ == "__main__":
    unittest.main()
