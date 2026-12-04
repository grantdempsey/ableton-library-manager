import os
import gc
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

import gui_theme
import library_jobs
import performance_log
from job_progress import JobOutcome, JobResult
import sorter_engine
import tab_matrix
from tab_import import ImportTab
from tab_organize import OrganizeTab
from tab_experimental import ExperimentalTab


class ReleaseUiTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="alm-release-ui-")
        self.addCleanup(fixture.cleanup)
        self.root_dir = Path(fixture.name)
        self.home = self.root_dir / "home"
        self.home.mkdir()
        self.library = self.home / "User Library"
        self.library.mkdir()
        self.source = self.home / "incoming"
        self.source.mkdir()
        self.config = self.home / "library_config.json"
        self.index = self.home / "library_assets.db"
        self.patchers = [
            mock.patch.object(sorter_engine, "CONFIG_FILE", str(self.config)),
            mock.patch.object(sorter_engine, "ASSET_INDEX_FILE", str(self.index)),
            mock.patch.object(gui_theme, "USER_HOME", str(self.home)),
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", str(self.library)),
            mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk is unavailable: {error}")
        self.addCleanup(self._destroy_root)
        self.root.geometry("900x540+0+0")
        self.root.update_idletasks()
        self.screenshot_dir = self.root_dir / "screenshots"
        self.screenshot_dir.mkdir(exist_ok=True)
        self.screenshot_run = uuid.uuid4().hex[:8]

    def _destroy_root(self):
        jobs = getattr(self.root, "_background_jobs", ())
        for _thread, cancel in jobs:
            if cancel is not None:
                cancel()
        try:
            for callback in self.root.tk.call("after", "info"):
                self.root.tk.call("after", "cancel", callback)
            self.root.destroy()
        except tk.TclError:
            pass
        for thread, _cancel in jobs:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive(), "Background work did not stop.")
        del self.root
        gc.collect()

    def test_dialog_position_tracks_moved_owner_and_nested_window(self):
        self.root.geometry("900x540+240+160")
        self.root.update()
        child = tk.Toplevel(self.root)
        child.geometry("400x300")
        gui_theme.center_window(child, self.root)
        child.update()
        nested = tk.Toplevel(child)
        nested.geometry("200x120")
        gui_theme.center_window(nested, child)
        nested.update()
        for owner, window in ((self.root, child), (child, nested)):
            self.assertLessEqual(
                abs((owner.winfo_rootx() + owner.winfo_width() / 2)
                    - (window.winfo_rootx() + window.winfo_width() / 2)), 5,
            )
            self.assertLessEqual(
                abs((owner.winfo_rooty() + owner.winfo_height() / 2)
                    - (window.winfo_rooty() + window.winfo_height() / 2)), 5,
            )
        child.destroy()

    def test_dialog_position_does_not_clamp_secondary_monitor_to_primary(self):
        owner = mock.Mock()
        owner.winfo_toplevel.return_value = owner
        owner.winfo_rootx.return_value = -1600
        owner.winfo_rooty.return_value = 100
        owner.winfo_width.return_value = 800
        owner.winfo_height.return_value = 600
        window = mock.Mock()
        window.winfo_width.return_value = 400
        window.winfo_height.return_value = 200
        window.winfo_rootx.return_value = window.winfo_x.return_value = 0
        window.winfo_rooty.return_value = window.winfo_y.return_value = 0
        window.winfo_screenwidth.return_value = 1920
        window.winfo_screenheight.return_value = 1080
        gui_theme.center_window(window, owner)
        window.geometry.assert_called_once_with("-2920+300")

    def test_themed_messages_use_explicit_parent(self):
        parent = mock.Mock()
        with (
            mock.patch.object(tab_matrix, "show_notice") as notice,
            mock.patch.object(tab_matrix, "ask_confirm", return_value=True) as confirm,
        ):
            tab_matrix.messagebox.showerror("Title", "Problem", parent=parent)
            self.assertTrue(tab_matrix.messagebox.askyesno("Title", "Continue?", parent=parent))
        notice.assert_called_once_with(parent, "Title", "Problem")
        confirm.assert_called_once_with(parent, "Title", "Continue?")

    def test_unexpected_callback_error_shows_one_owned_notice_and_saves_private_diagnostics(self):
        loader = importlib.machinery.SourceFileLoader(
            "release_error_app", str(Path(__file__).resolve().parents[1] / "AbletonLibraryManager.pyw")
        )
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        self.root.report_callback_exception = module.ProductionStudioManagerApp.report_callback_exception.__get__(
            self.root, type(self.root)
        )
        self.root.geometry("1020x700+240+160")
        owner = tk.Toplevel(self.root)
        owner.geometry(
            f"360x240+{self.root.winfo_screenwidth() // 2 - 180}"
            f"+{self.root.winfo_screenheight() // 2 - 120}"
        )
        owner.update()
        owner.grab_set()
        self.addCleanup(lambda: owner.winfo_exists() and owner.destroy())
        seen = []

        def fail():
            raise RuntimeError("private sound path and tag")

        def inspect_notice():
            for popup in owner.winfo_children():
                if isinstance(popup, tk.Toplevel):
                    popup.update_idletasks()
                    text = next(widget for widget in popup.winfo_children()
                                if isinstance(widget, tk.Frame))
                    text = next(widget for widget in text.winfo_children() if isinstance(widget, tk.Text))
                    seen.append((popup.title(), popup.cget("bg"), text.get("1.0", "end"),
                                 popup.winfo_rootx() + popup.winfo_width() // 2,
                                 popup.winfo_rooty() + popup.winfo_height() // 2))
                    popup.destroy()

        self.root.after(0, fail)
        self.root.after(70, fail)
        self.root.after(150, inspect_notice)
        with self.assertLogs("release_error_app", level="ERROR"):
            self.root.update()
        self.assertEqual(1, len(seen))
        self.assertEqual("Unexpected error", seen[0][0])
        self.assertEqual(gui_theme.THEME["bg_dark"], seen[0][1])
        self.assertIn("may not have finished", seen[0][2])
        self.assertIn("diagnostic", seen[0][2].lower())
        self.assertEqual(str(owner), str(self.root.grab_current()))
        self.assertLessEqual(abs(seen[0][3] - (owner.winfo_rootx() + owner.winfo_width() // 2)), 5)
        self.assertLessEqual(abs(seen[0][4] - (owner.winfo_rooty() + owner.winfo_height() // 2)), 5)
        records = [json.loads(line) for path in performance_log.log_directory().glob("*.jsonl")
                   for line in path.read_text(encoding="utf-8").splitlines()]
        errors = [item for item in records if item["operation"] == "ui_callback"]
        self.assertEqual(2, len(errors))
        self.assertEqual("RuntimeError", errors[0]["error_type"])
        self.assertEqual("test_release_ui", errors[0]["error_module"])
        self.assertGreater(errors[0]["error_line"], 0)
        self.assertNotIn("private", json.dumps(errors))

    def test_unexpected_callback_error_explains_diagnostic_save_failure(self):
        loader = importlib.machinery.SourceFileLoader(
            "release_error_app", str(Path(__file__).resolve().parents[1] / "AbletonLibraryManager.pyw")
        )
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        with mock.patch.object(performance_log, "record", return_value=False), \
                mock.patch.object(tab_matrix, "show_notice") as notice, \
                self.assertLogs("release_error_app", level="ERROR"):
            module.ProductionStudioManagerApp.report_callback_exception(
                self.root, RuntimeError, RuntimeError("private"), None
            )
        self.assertIn("could not be saved", notice.call_args.args[2])

    def test_error_popup_opens_over_the_window_in_use_and_returns_its_grab(self):
        self.root.geometry("900x540+240+160")
        self.root.update()
        child = tk.Toplevel(self.root)
        child.geometry(
            f"360x240+{self.root.winfo_screenwidth() // 2 - 180}"
            f"+{self.root.winfo_screenheight() // 2 - 120}"
        )
        child.update()
        child.grab_set()
        self.addCleanup(lambda: child.winfo_exists() and child.destroy())
        seen = []

        def inspect_popup():
            popups = [window for window in child.winfo_children() + self.root.winfo_children()
                      if isinstance(window, tk.Toplevel) and window is not child]
            if not popups:
                self.root.after(20, inspect_popup)
                return
            popup = popups[0]
            popup.update_idletasks()
            seen.append((popup.winfo_rootx() + popup.winfo_width() // 2,
                         popup.winfo_rooty() + popup.winfo_height() // 2))
            popup.destroy()

        for parent in (self.root, None):
            self.root.after(20, inspect_popup)
            kwargs = {"parent": parent} if parent is not None else {}
            tab_matrix.messagebox.showerror("Library", "database is locked", **kwargs)
            self.assertEqual(str(self.root.grab_current()), str(child))
        center = (child.winfo_rootx() + child.winfo_width() // 2,
                  child.winfo_rooty() + child.winfo_height() // 2)
        self.assertEqual(len(seen), 2)
        for x, y in seen:
            self.assertLessEqual(abs(x - center[0]), 5)
            self.assertLessEqual(abs(y - center[1]), 5)

    def test_popup_falls_back_when_its_window_was_closed(self):
        closed = tk.Toplevel(self.root)
        closed.destroy()
        self.root.update()
        self.assertIs(tab_matrix.dialog_owner(closed), self.root)

    def _destroy_panel(self, panel):
        try:
            for callback in self.root.tk.call("after", "info"):
                self.root.after_cancel(callback)
            panel.destroy()
        except tk.TclError:
            pass

    def _capture(self, filename):
        if os.name == "nt":
            path = self.screenshot_dir / f"{self.screenshot_run}-{filename.replace('.png', '.bmp')}"
            size = self._capture_windows_bitmap(path)
            self.assertGreater(path.stat().st_size, 0)
            return size
        try:
            from PIL import ImageGrab
            x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
            image = ImageGrab.grab(bbox=(x, y, x + self.root.winfo_width(), y + self.root.winfo_height()))
            path = self.screenshot_dir / f"{self.screenshot_run}-{filename}"
            image.save(path)
            size = image.size
        except ImportError:
            self.skipTest("Desktop screenshot capture requires Pillow outside Windows.")
        self.assertGreater(path.stat().st_size, 0)
        return size

    def _capture_windows_bitmap(self, path):
        import ctypes

        width, height = self.root.winfo_width(), self.root.winfo_height()
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        user32.GetParent.restype = ctypes.c_void_p
        window = user32.GetParent(ctypes.c_void_p(self.root.winfo_id()))
        screen = user32.GetDC(None)
        memory = gdi32.CreateCompatibleDC(screen)
        bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
        previous = gdi32.SelectObject(memory, bitmap)
        try:
            if not user32.PrintWindow(ctypes.c_void_p(window), memory, 1):
                raise OSError("Windows could not capture the Tk window.")

            class BitmapInfoHeader(ctypes.Structure):
                _fields_ = [
                    ("size", ctypes.c_uint32), ("width", ctypes.c_int32),
                    ("height", ctypes.c_int32), ("planes", ctypes.c_uint16),
                    ("bit_count", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                    ("image_size", ctypes.c_uint32), ("x_pixels", ctypes.c_int32),
                    ("y_pixels", ctypes.c_int32), ("colors_used", ctypes.c_uint32),
                    ("colors_important", ctypes.c_uint32),
                ]

            class BitmapInfo(ctypes.Structure):
                _fields_ = [("header", BitmapInfoHeader), ("colors", ctypes.c_uint32 * 3)]

            info = BitmapInfo()
            info.header = BitmapInfoHeader(
                ctypes.sizeof(BitmapInfoHeader), width, -height, 1, 32, 0,
                width * height * 4, 0, 0, 0, 0,
            )
            pixels = ctypes.create_string_buffer(width * height * 4)
            gdi32.SelectObject(memory, previous)
            if not gdi32.GetDIBits(
                memory, bitmap, 0, height, pixels, ctypes.byref(info), 0,
            ):
                raise OSError("Windows could not read the Tk window screenshot.")
            raw = pixels.raw
            header = struct.pack(
                "<2sIHHI", b"BM", 54 + len(raw), 0, 0, 54,
            ) + struct.pack(
                "<IiiHHIIiiII", 40, width, -height, 1, 32, 0,
                len(raw), 0, 0, 0, 0,
            )
            path.write_bytes(header + raw)
        finally:
            gdi32.SelectObject(memory, previous)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory)
            user32.ReleaseDC(None, screen)
        return width, height

    def test_import_has_distinct_preview_and_apply_and_does_not_create_destination(self):
        panel = ImportTab(self.root)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        self.root.update()
        panel.src_dir_var.set(str(self.source))
        destination = self.home / "not-created"
        panel.dest_dir_var.set(str(destination))
        worker = mock.Mock()
        with mock.patch("tab_import.gui_theme.library_job_available", return_value=True), \
                mock.patch("tab_import.ParallelLibrarySorter", return_value=worker) as sorter:
            panel.preview_import()
        self.root.update_idletasks()

        sorter.assert_called_once()
        self.assertTrue(sorter.call_args.kwargs["preview_only"])
        self.assertFalse(sorter.call_args.kwargs["audio_only"])
        self.assertTrue(sorter.call_args.kwargs["supported_only"])
        self.assertTrue(panel.copy_mode_var.get())
        self.assertEqual("Copy (keep originals)", panel.copy_radio.cget("text"))
        self.assertEqual("Move (remove originals)", panel.move_radio.cget("text"))
        self.assertEqual("Choose folder…", panel.source_button.cget("text"))
        worker.start_parallel_sort.assert_called_once_with()
        self.assertEqual("disabled", panel.apply_btn.cget("state"))
        self.assertFalse(hasattr(panel, "undo_btn"))
        self.assertFalse(hasattr(panel, "audio_type_group"))
        self.assertIs(panel.copy_radio.master, panel.move_radio.master)
        self.assertLess(
            panel.operation_group.winfo_rootx() + panel.operation_group.winfo_width(),
            panel.review_group.winfo_rootx(),
        )
        self.assertEqual(gui_theme.THEME["btn_secondary"], panel.preview_btn.cget("background"))
        self.assertEqual(gui_theme.THEME["btn_primary"], panel.apply_btn.cget("background"))
        self.assertNotEqual(gui_theme.THEME["accent_neon"], panel.apply_btn.cget("background"))
        self.assertEqual(gui_theme.THEME["fg_muted"], panel.apply_btn.cget("disabledforeground"))
        for control in (
            panel.copy_radio, panel.move_radio, panel.preview_btn, panel.apply_btn,
            panel.cancel_btn, panel.console_log,
        ):
            self.assertTrue(control.winfo_ismapped(), str(control))
            self.assertGreater(control.winfo_width(), 0, str(control))
            self.assertGreater(control.winfo_height(), 0, str(control))
            self.assertGreaterEqual(control.winfo_rootx(), self.root.winfo_rootx(), str(control))
            self.assertLessEqual(
                control.winfo_rootx() + control.winfo_width(),
                self.root.winfo_rootx() + self.root.winfo_width(), str(control),
            )
        self.assertFalse(destination.exists())
        self.assertFalse(self.config.exists())
        self.assertFalse(self.index.exists())
        screenshot_size = self._capture("import-ui.png")
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()), screenshot_size)

    def test_advanced_does_not_expose_internal_diagnostics(self):
        with mock.patch.object(ExperimentalTab, "read_live_options_file"), mock.patch(
            "tab_experimental.gui_theme.reveal_folder_in_explorer",
        ) as reveal:
            panel = ExperimentalTab(self.root, None)
            self.addCleanup(self._destroy_panel, panel)
            panel.pack(fill="both", expand=True)
            self.root.update()
        def widget_texts(widget):
            for child in widget.winfo_children():
                if "text" in child.keys():
                    yield str(child.cget("text")).lower()
                yield from widget_texts(child)
        labels = "\n".join(widget_texts(panel))
        for internal_label in ("performance logs", "storage summary", "log timings"):
            self.assertNotIn(internal_label, labels)
        self.assertIn("reload settings from disk", labels)
        self.assertNotIn("documentation url:", labels)
        pending = [panel]
        actions = {}
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Button):
                actions[widget.cget("text")] = widget
        self.assertIs(actions["Save changes"].master, actions["Reload settings from disk"].master)
        self.assertGreater(actions["Save changes"].winfo_rooty(), panel.ent_path.winfo_rooty())
        self.assertTrue(actions["Ableton documentation"].winfo_ismapped())
        reveal.assert_not_called()

    def test_completed_import_preview_does_not_trigger_library_rescans(self):
        panel = ImportTab(self.root)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        self.root.update()
        panel.active_sorter = SimpleNamespace(
            preview_only=True, operation_errors=[], preview_records=[],
            cancel_event=SimpleNamespace(is_set=lambda: False),
            reviewed_plan={"kind": "ordinary"},
        )
        panel._preview_settings = panel._settings_snapshot()
        with mock.patch("tab_import.tab_matrix.rescan_suggestions") as rescan, \
                mock.patch("tab_import.messagebox.showinfo"), \
                mock.patch.object(self.root, "event_generate") as event_generate:
            panel.handle_pipeline_completion(
                JobResult("Import", JobOutcome.COMPLETED, preview=True, copy_mode=True)
            )
        rescan.assert_not_called()
        event_generate.assert_not_called()
        self.assertEqual("normal", panel.apply_btn.cget("state"))
        self.assertFalse(self.config.exists())
        self.assertFalse(self.index.exists())

    def test_import_completion_distinguishes_review_imports_from_sounds_left_at_source(self):
        panel = ImportTab(self.root)
        self.addCleanup(self._destroy_panel, panel)
        panel.active_sorter = SimpleNamespace(
            operation_errors=[], skipped_records=[], supported_only=True,
        )
        cases = (
            (2, {"Samples imported to Needs review": 2},
             "Import complete; 2 sounds in Samples / Needs review."),
            (0, {"Audio categories need review": 2},
             "No files imported; 2 sounds left at source for category review."),
            (1, {"Audio categories need review": 2},
             "Import finished; 2 sounds left at source for category review."),
        )
        with mock.patch("tab_import.messagebox.showinfo") as notice, \
                mock.patch("sound_match_dialog.fingerprint_automatically"), \
                mock.patch.object(self.root, "event_generate"):
            for succeeded, counts, expected in cases:
                with self.subTest(counts=counts):
                    panel.handle_pipeline_completion(JobResult(
                        "Import", JobOutcome.COMPLETED, processed=3, succeeded=succeeded,
                        total=3, copy_mode=True, counts=counts,
                    ))
                    self.assertEqual(expected, panel.import_status_var.get())
                    self.assertIn(expected, notice.call_args.args[1])

    def test_organize_uses_measured_scrollable_geometry_and_collapses_repair_options(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.backup_required_var.set(False)
        panel.pack(fill="both", expand=True)
        self.root.geometry("900x540+0+0")
        self.root.update()
        canvas = panel._organize_canvas
        region = tuple(map(int, canvas.cget("scrollregion").split()))
        viewport_height = canvas.winfo_height()
        self.assertGreater(viewport_height, 0)
        self.assertGreater(region[3] - region[1], 0)
        self.assertFalse(panel.repair_group.winfo_ismapped())
        self.assertEqual("normal", panel.btn_execute.cget("state"))
        self.assertEqual(gui_theme.THEME["btn_primary"], panel.btn_execute.cget("background"))
        self.assertNotEqual(gui_theme.THEME["accent_neon"], panel.btn_execute.cget("background"))
        self.assertEqual(gui_theme.THEME["fg_muted"], panel.btn_execute.cget("disabledforeground"))
        self.assertTrue(panel.btn_preview.winfo_ismapped())
        self.assertFalse(hasattr(panel, "btn_history"))
        self.assertFalse(panel.ent_src.winfo_ismapped())
        self.assertFalse(panel.btn_cancel.winfo_ismapped())
        self.assertFalse(panel.progress_bar.winfo_ismapped())
        self.assertEqual(panel.btn_preview.winfo_rooty(), panel.btn_execute.winfo_rooty())
        self.assertLess(panel.btn_execute.winfo_rootx(), panel.btn_preview.winfo_rootx())
        self.assertEqual(gui_theme.THEME["btn_secondary"], panel.btn_preview.cget("background"))
        self.assertTrue(panel.btn_export_plan.winfo_ismapped())
        self.assertTrue(panel.btn_repeated_repair.winfo_ismapped())
        self.assertEqual("disabled", panel.btn_export_plan.cget("state"))
        row_right = panel.btn_repeated_repair.winfo_rootx() + panel.btn_repeated_repair.winfo_width()
        viewport_right = canvas.winfo_rootx() + canvas.winfo_width()
        self.assertLessEqual(row_right, viewport_right)
        safety_bottom = panel.safety_group.winfo_rooty() + panel.safety_group.winfo_height()
        viewport_bottom = canvas.winfo_rooty() + viewport_height
        self.assertLessEqual(safety_bottom, viewport_bottom)
        self.assertLessEqual(self.root.winfo_width(), self.root.winfo_screenwidth())
        self.assertLessEqual(self.root.winfo_height(), self.root.winfo_screenheight())
        screenshot_size = self._capture("organize-ui.png")
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()), screenshot_size)
        canvas.yview_moveto(1.0)
        self.root.update()
        viewport_top = canvas.winfo_rooty()
        viewport_bottom = viewport_top + canvas.winfo_height()
        self.assertGreaterEqual(panel.console_log.winfo_rooty(), viewport_top)
        self.assertLessEqual(
            panel.console_log.winfo_rooty() + panel.console_log.winfo_height(),
            viewport_bottom,
        )
        canvas.yview_moveto(0.0)
        self.root.update()
        for control in (
            panel.btn_preview, panel.btn_execute, panel.btn_export_plan,
            panel.btn_repeated_repair,
        ):
            self.assertGreaterEqual(control.winfo_rooty(), canvas.winfo_rooty())
            self.assertLessEqual(
                control.winfo_rooty() + control.winfo_height(),
                canvas.winfo_rooty() + canvas.winfo_height(),
            )

    def test_organize_tools_are_visible_and_repair_button_toggles_options(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        self.root.update()
        deadline = time.monotonic() + 0.15
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(panel.btn_export_plan.winfo_ismapped())
        self.assertTrue(panel.btn_repeated_repair.winfo_ismapped())
        self.assertEqual("disabled", panel.btn_export_plan.cget("state"))
        reviewed_plan = {"operations": []}
        panel.reviewed_plan = reviewed_plan
        panel._sync_workflow_controls()
        panel.btn_repeated_repair.invoke()
        self.root.update()
        self.assertTrue(panel.repair_group.winfo_ismapped())
        self.assertTrue(panel.scan_nested_btn.winfo_ismapped())
        for control in (panel.scan_nested_btn, panel.repair_nested_btn,
                        panel.repair_selected_nested_btn, panel.nested_select_all_button):
            self.assertTrue(control.winfo_ismapped())
            self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                 panel.winfo_rootx() + panel.winfo_width())
        self.assertEqual(gui_theme.THEME["btn_primary"], panel.scan_nested_btn.cget("background"))
        for control in (panel.btn_execute, panel.btn_preview, panel.btn_export_plan,
                        panel.plan_summary_label):
            self.assertFalse(control.winfo_ismapped())
        self.assertTrue(panel.btn_repeated_repair.winfo_ismapped())
        panel.preview_running = True
        panel._sync_workflow_controls()
        self.root.update()
        self.assertTrue(panel.progress_bar.winfo_ismapped())
        self.assertTrue(panel.btn_cancel.winfo_ismapped())
        self.assertFalse(panel.btn_execute.winfo_ismapped())
        panel.preview_running = False
        panel._sync_workflow_controls()
        panel.btn_repeated_repair.invoke()
        self.root.update()
        self.assertFalse(panel.repair_group.winfo_ismapped())
        for control in (panel.btn_execute, panel.btn_preview, panel.btn_export_plan,
                        panel.plan_summary_label):
            self.assertTrue(control.winfo_ismapped())
        self.assertIs(reviewed_plan, panel.reviewed_plan)
        self.assertEqual("normal", panel.btn_export_plan.cget("state"))

    def test_repeated_folder_repair_finds_and_confirms_before_moving(self):
        source = self.library / "Samples" / "Samples" / "kick.wav"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"fixture audio")
        destination = self.library / "Samples" / "kick.wav"
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        panel.library_dir_var.set(str(self.library))
        self.root.update()
        panel.btn_repeated_repair.invoke()
        panel.scan_nested_btn.invoke()

        def finish_scan():
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                self.root.update()
                if not panel.has_pending_job() and panel.scan_nested_btn.cget("state") == "normal":
                    return
                time.sleep(0.01)
            self.fail("Repeated-folder scan did not finish")

        finish_scan()
        self.assertEqual(1, len(panel.nested_repair_suggestions))
        self.assertTrue(source.is_file())
        self.assertFalse(destination.exists())
        self.assertEqual(gui_theme.THEME["btn_primary"], panel.repair_nested_btn.cget("background"))
        self.assertEqual(gui_theme.THEME["btn_secondary"], panel.scan_nested_btn.cget("background"))
        with mock.patch("tab_organize.messagebox.askyesno", return_value=False) as confirm:
            panel.repair_nested_btn.invoke()
        confirm.assert_called_once()
        self.assertTrue(source.is_file())
        self.assertFalse(destination.exists())
        with mock.patch("tab_organize.messagebox.askyesno", return_value=True):
            panel.repair_nested_btn.invoke()
        finish_scan()
        self.assertFalse(source.exists())
        self.assertEqual(b"fixture audio", destination.read_bytes())
        self.assertEqual(gui_theme.THEME["btn_primary"], panel.scan_nested_btn.cget("background"))

    def test_selected_repeated_folder_repair_moves_only_selected_file(self):
        sources = [self.library / "Samples" / "Samples" / name
                   for name in ("kick.wav", "snare.wav")]
        sources[0].parent.mkdir(parents=True)
        for source in sources:
            source.write_bytes(b"fixture audio")
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        panel.library_dir_var.set(str(self.library))
        self.root.update()
        panel.btn_repeated_repair.invoke()
        panel.scan_nested_btn.invoke()
        deadline = time.monotonic() + 10
        while panel.has_pending_job() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(panel.has_pending_job())
        self.assertEqual(2, len(panel.nested_repair_suggestions))
        row = next(item for item in panel.nested_tree.get_children()
                   if panel.nested_tree.set(item, "Source") == str(sources[0]))
        panel.nested_tree.selection_set(row)
        self.root.update()
        with mock.patch("tab_organize.messagebox.askyesno", return_value=False):
            panel.repair_selected_nested_btn.invoke()
        self.assertTrue(all(source.exists() for source in sources))
        with mock.patch("tab_organize.messagebox.askyesno", return_value=True):
            panel.repair_selected_nested_btn.invoke()
            deadline = time.monotonic() + 10
            while panel.has_pending_job() and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertFalse(panel.has_pending_job())
        self.assertFalse(sources[0].exists())
        self.assertTrue(sources[1].exists())
        self.assertEqual(b"fixture audio", (self.library / "Samples" / "kick.wav").read_bytes())
        self.assertEqual([str(sources[1])],
                         [item["source"] for item in panel.nested_repair_suggestions])

    def test_repeated_folder_repair_stops_after_current_file_and_keeps_job_ownership(self):
        sources = [self.library / "Samples" / "Samples" / name
                   for name in ("kick.wav", "snare.wav")]
        sources[0].parent.mkdir(parents=True)
        for source in sources:
            source.write_bytes(b"fixture audio")
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        panel.library_dir_var.set(str(self.library))
        panel.show_nested_suggestions(sorter_engine.find_nested_folder_repairs(str(self.library)))
        panel.btn_repeated_repair.invoke()
        self.root.update()
        started = threading.Event()
        proceed = threading.Event()
        transfer = sorter_engine.ableton_tags.transfer_sample

        def delayed_transfer(*args, **kwargs):
            started.set()
            if not proceed.wait(5):
                raise TimeoutError("Test did not release the transfer")
            return transfer(*args, **kwargs)

        try:
            with mock.patch("tab_organize.messagebox.askyesno", return_value=True), \
                    mock.patch.object(sorter_engine.ableton_tags, "transfer_sample", side_effect=delayed_transfer):
                panel.repair_nested_btn.invoke()
                self.assertTrue(started.wait(5))
                self.root.update()
                self.assertTrue(panel.has_pending_job())
                self.assertEqual("Stop", panel.btn_cancel.cget("text"))
                self.assertIsNone(library_jobs.coordinator.claim("other work"))
                panel.btn_cancel.invoke()
                self.assertIn("Stopping after the current file", panel.progress_text_var.get())
                self.assertIsNone(library_jobs.coordinator.claim("other work"))
                proceed.set()
                deadline = time.monotonic() + 10
                while panel.has_pending_job() and time.monotonic() < deadline:
                    self.root.update()
                    time.sleep(0.01)
                self.assertFalse(panel.has_pending_job())
        finally:
            proceed.set()
        self.assertFalse(sources[0].exists())
        self.assertTrue(sources[1].exists())
        self.assertIn("Stopped: processed 1 of 2", panel.nested_status_lbl.cget("text"))
        self.assertEqual([str(sources[1])],
                         [item["source"] for item in panel.nested_repair_suggestions])
        deadline = time.monotonic() + 2
        while "Folder repair stopped" not in panel.console_log.get("1.0", "end") and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIn("Folder repair stopped", panel.console_log.get("1.0", "end"))
        lease = library_jobs.coordinator.claim("other work")
        self.assertIsNotNone(lease)
        lease.release()

    def test_repeated_folder_repair_failure_keeps_rows_and_reports_error(self):
        source = self.library / "Samples" / "Samples" / "kick.wav"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"fixture audio")
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        panel.library_dir_var.set(str(self.library))
        panel.show_nested_suggestions(sorter_engine.find_nested_folder_repairs(str(self.library)))
        panel.btn_repeated_repair.invoke()
        self.root.update()
        with mock.patch("tab_organize.messagebox.askyesno", return_value=True), \
                mock.patch("tab_organize.messagebox.showerror") as error, \
                mock.patch("tab_organize.sorter_engine.repair_nested_folder_files",
                           side_effect=OSError("Cannot start repair")):
            panel.repair_nested_btn.invoke()
            deadline = time.monotonic() + 5
            while panel.has_pending_job() and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertFalse(panel.has_pending_job())
            error.assert_called_once()
        self.assertTrue(source.exists())
        self.assertEqual(1, len(panel.nested_repair_suggestions))
        self.assertEqual("normal", panel.repair_nested_btn.cget("state"))
        panel.prepopulate_user_library_path()
        self.assertIn("Folder repair failed", panel.progress_text_var.get())

    def test_organize_tool_buttons_follow_job_lifetime(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        self.root.update()
        self.assertEqual("disabled", panel.btn_export_plan.cget("state"))
        self.assertEqual("normal", panel.btn_repeated_repair.cget("state"))
        self.assertTrue(panel.bloat_review_enabled.get())
        with mock.patch.object(panel, "has_pending_job", return_value=True):
            panel._sync_workflow_controls()
            self.assertEqual("disabled", panel.btn_repeated_repair.cget("state"))
            self.assertFalse(panel.bloat_review_enabled.get())
        with mock.patch.object(panel, "has_pending_job", return_value=False):
            panel._sync_workflow_controls()
        self.assertEqual("normal", panel.btn_repeated_repair.cget("state"))
        self.assertTrue(panel.bloat_review_enabled.get())

    def test_organize_activity_grows_with_window_and_short_content_still_scrolls(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        expanded_window_height = min(900, self.root.maxsize()[1], self.root.winfo_screenheight() - 100)

        def resize(height):
            self.root.geometry(f"1020x{height}")
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                self.root.update()
                if self.root.winfo_height() == height:
                    return
                time.sleep(0.01)
            self.fail(f"Window did not settle at the available height {height}")

        resize(min(700, expanded_window_height - 120))
        initial_height = panel.console_log.winfo_height()
        initial_window_height = self.root.winfo_height()
        resize(expanded_window_height)
        window_growth = self.root.winfo_height() - initial_window_height
        self.assertGreater(window_growth, 0)
        self.assertGreaterEqual(panel.console_log.winfo_height(), initial_height + window_growth - 10)
        expanded_height = panel.console_log.winfo_height()
        panel.toggle_repair_options()
        self.root.update()
        self.assertLess(panel.console_log.winfo_height(), expanded_height)
        panel.toggle_repair_options()
        self.root.update()
        self.assertEqual(expanded_height, panel.console_log.winfo_height())
        panel.toggle_repair_options()
        self.root.geometry("900x380")
        self.root.update()
        canvas = panel._organize_canvas
        self.assertGreater(panel._organize_content.winfo_height(), canvas.winfo_height())
        canvas.yview_moveto(1)
        self.root.update()
        self.assertLessEqual(
            panel.console_log.winfo_rooty() + panel.console_log.winfo_height(),
            canvas.winfo_rooty() + canvas.winfo_height(),
        )
        panel.toggle_repair_options()
        resize(expanded_window_height)
        self.assertEqual(expanded_height, panel.console_log.winfo_height())

    def test_organize_preview_cannot_enable_apply_without_a_complete_plan(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.backup_required_var.set(False)
        panel.pack(fill="both", expand=True)
        self.root.update()
        panel.library_dir_var.set(str(self.library))
        incomplete = mock.Mock()
        incomplete.operation_errors = [{"operation": "scan", "source": "fixture", "error": "failed"}]
        incomplete.cancel_event.is_set.return_value = False
        incomplete.reviewed_plan = None
        panel.preview_sorter = incomplete
        with mock.patch("tab_organize.show_notice"):
            panel.show_preview_results(
                JobResult("Organization", JobOutcome.FAILED, error_count=1, preview=True)
            )
        self.assertEqual("normal", panel.btn_execute.cget("state"))
        self.assertIsNone(panel.reviewed_plan)

    def test_completed_organize_preview_enables_only_the_reviewed_plan(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.backup_required_var.set(False)
        panel.pack(fill="both", expand=True)
        self.root.update()
        panel.library_dir_var.set(str(self.library))
        panel.preview_sorter = SimpleNamespace(
            operation_errors=[], cancel_event=SimpleNamespace(is_set=lambda: False),
            reviewed_plan={"kind": "ordinary"}, preview_records=[],
        )
        panel._preview_settings = panel._settings_snapshot()
        with mock.patch("tab_organize.show_notice"), \
                mock.patch.object(self.root, "event_generate") as event_generate:
            panel.show_preview_results(
                JobResult("Organization", JobOutcome.COMPLETED, preview=True)
            )
        self.assertEqual("normal", panel.btn_execute.cget("state"))
        self.assertEqual("normal", panel.btn_export_plan.cget("state"))
        self.assertEqual("normal", panel.btn_export_plan.cget("state"))
        self.assertEqual(gui_theme.THEME["btn_primary"], panel.btn_execute.cget("background"))
        self.assertIn("0 planned operations", panel.plan_summary_var.get())
        event_generate.assert_not_called()

    def test_preview_reports_repeated_folder_collisions_without_claiming_success(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.backup_required_var.set(False)
        panel.pack(fill="both", expand=True)
        self.root.update()
        panel.library_dir_var.set(str(self.library))
        panel.preview_sorter = SimpleNamespace(
            operation_errors=[], cancel_event=SimpleNamespace(is_set=lambda: False),
            reviewed_plan={"kind": "ordinary"}, preview_records=[],
            skipped_records=[{
                "source": "repeated/source.wav", "destination": "occupied/source.wav",
                "reason": "repeated_folder_collision",
            }],
        )
        panel._preview_settings = panel._settings_snapshot()
        with mock.patch("tab_organize.show_notice") as notice, \
                mock.patch.object(panel, "write_console_message") as activity:
            panel.show_preview_results(JobResult("Organization", JobOutcome.COMPLETED, preview=True))
        self.assertIn("1 left for review", panel.plan_summary_var.get())
        self.assertIn("left in place", notice.call_args.kwargs["cards"][0][0])
        messages = "\n".join(call.args[0] for call in activity.call_args_list)
        self.assertIn("repeated/source.wav", messages)
        self.assertIn("occupied/source.wav", messages)

    def test_large_library_warning_stays_visible_after_rules_refresh_and_backup_toggle(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        panel.library_dir_var.set(str(self.library))
        panel.lbl_alert.configure(text="")
        panel._sync_workflow_controls()
        self.root.update()
        self.assertFalse(panel.f_alert_box.winfo_ismapped())
        self.config.write_text('{"NEW_RULES_PENDING": false}', encoding="utf-8")
        panel._volume_results.put((str(self.library), (101.0, 16001, True), None))
        panel._finish_volume_check()
        self.root.update()
        self.assertTrue(panel.f_alert_box.winfo_ismapped())
        self.assertIn("Large library detected", panel.lbl_alert.cget("text"))
        panel.backup_required_var.set(False)
        panel.check_for_new_learned_rules_intercept()
        self.root.update()
        self.assertIn("Large library detected", panel.lbl_alert.cget("text"))
        self.assertIn("16,001 files", panel.lbl_alert.cget("text"))
        self.config.write_text('{"NEW_RULES_PENDING": true}', encoding="utf-8")
        panel.check_for_new_learned_rules_intercept()
        self.assertIn("Large library detected", panel.lbl_alert.cget("text"))
        self.assertIn("Optional sorting suggestions", panel.lbl_alert.cget("text"))

    def test_volume_check_runs_without_backup_and_waits_for_pending_results(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.library_dir_var.set(str(self.library))
        panel.backup_required_var.set(False)
        with mock.patch("tab_organize.threading.Thread") as thread:
            thread.return_value.is_alive.return_value = False
            panel.trigger_instant_volume_safeguard_check()
            thread.return_value.start.assert_called_once()
            panel.trigger_instant_volume_safeguard_check()
            thread.assert_called_once()
            different = self.home / "Different Library"
            different.mkdir()
            panel.library_dir_var.set(str(different))
            panel._volume_results.put((str(self.library), (101.0, 16001, True), None))
            panel._finish_volume_check()
            self.assertNotIn("Large library detected", panel.lbl_alert.cget("text"))
            self.assertEqual(str(different), thread.call_args.kwargs["args"][0])
            panel._volume_results.put((str(different), (0.01, 2, False), None))
            panel._finish_volume_check()
            self.assertNotIn("Large library detected", panel.lbl_alert.cget("text"))

    def test_organize_running_controls_and_tool_buttons_follow_job_lifetime(self):
        panel = OrganizeTab(self.root, None)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        self.root.update()
        panel.preview_running = True
        panel.btn_cancel.config(state="normal")
        panel._sync_workflow_controls()
        self.root.update()
        self.assertTrue(panel.btn_cancel.winfo_ismapped())
        self.assertTrue(panel.progress_bar.winfo_ismapped())
        self.assertEqual("disabled", panel.btn_repeated_repair.cget("state"))
        self.assertFalse(panel.bloat_review_enabled.get())
        panel.preview_running = False
        panel.lbl_alert.config(text="")
        panel._sync_workflow_controls()
        self.root.update()
        self.assertFalse(panel.btn_cancel.winfo_ismapped())
        self.assertFalse(panel.f_alert_box.winfo_ismapped())
        panel.lbl_alert.config(text="Backup needs attention")
        panel._sync_workflow_controls()
        self.root.update()
        self.assertTrue(panel.f_alert_box.winfo_ismapped())
        self.assertEqual("normal", panel.btn_repeated_repair.cget("state"))
        self.assertTrue(panel.bloat_review_enabled.get())
        panel.btn_repeated_repair.invoke()
        self.root.update()
        self.assertTrue(panel.repair_group.winfo_ismapped())
        panel.btn_repeated_repair.invoke()
        self.root.update()
        self.assertFalse(panel.repair_group.winfo_ismapped())

    def test_home_instructions_and_scrollable_layout(self):
        import tab_cover
        frame = tk.Frame(self.root)
        frame.pack(fill="both", expand=True)
        with mock.patch.object(sorter_engine, "library_status_summary", return_value={
            "sounds": 0, "rules_enabled": 0, "rules": 0, "suggestions": 0,
            "last_cleanup": None, "backups": 0,
        }):
            tab_cover.build(frame)
        self.root.update()
        pending = [frame]
        texts = []
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if "text" in widget.keys():
                texts.append(str(widget.cget("text")))
        self.assertNotIn("Preview only", "\n".join(texts))
        self.assertNotIn("Version 2.1.1", "\n".join(texts))
        self.assertNotIn("Smart Learning", "\n".join(texts))
        self.assertNotIn("Help the app learn repeated naming patterns", "\n".join(texts))
        self.assertIn("Preview is optional; use it to review a plan before applying.", "\n".join(texts))
        self.assertTrue(any(isinstance(widget, tk.Canvas) for widget in frame.winfo_children()))

    def test_skip_removal_is_list_scoped_and_selection_dependent(self):
        from tab_exclusions import ExclusionsTab
        with mock.patch.object(sorter_engine, "pending_legacy_exclusions", return_value=[]):
            panel = ExclusionsTab(self.root)
        panel.pack(fill="both", expand=True)
        self.root.update()
        self.assertEqual("disabled", panel.btn_remove.cget("state"))
        item = panel.tree.get_children()[0]
        panel.tree.selection_set(item)
        self.root.update()
        self.assertEqual("normal", panel.btn_remove.cget("state"))
        self.assertGreater(panel.btn_remove.winfo_rooty(), panel.tree.winfo_rooty())
        panel.configuration_read_only = True
        panel._update_remove_state()
        self.assertEqual("disabled", panel.btn_remove.cget("state"))

    def test_exclusion_names_are_consistent_and_case_variants_remove_together(self):
        from tab_exclusions import ExclusionsTab
        names = ["Cold Storage", "cold storage", "EastWest", "No Key Info"]

        def save_names(directories):
            names[:] = sorted(directories)

        with (
            mock.patch.object(sorter_engine, "IGNORED_DIRECTORIES", names),
            mock.patch.object(sorter_engine, "CONFIG_LOAD_ERROR", None),
            mock.patch.object(sorter_engine, "XO_CONFIG_LOAD_ERROR", None),
            mock.patch.object(sorter_engine, "pending_legacy_exclusions", return_value=[]),
            mock.patch.object(sorter_engine, "save_ignored_directories", side_effect=save_names) as save,
            mock.patch("tab_exclusions.messagebox.showinfo") as info,
            mock.patch("tab_exclusions.ask_confirm", return_value=True),
            mock.patch("tab_exclusions.show_notice") as notice,
        ):
            panel = ExclusionsTab(self.root)
            panel.pack(fill="both", expand=True)
            self.root.update()
            rows = {panel.tree.set(row, "pattern"): row for row in panel.tree.get_children()}
            self.assertEqual({"cold storage", "eastwest", "no key info"}, set(rows))
            save.assert_not_called()
            panel.ent_pattern.insert(0, "COLD STORAGE")
            panel.add_exclusion_pattern()
            info.assert_called_once()
            save.assert_not_called()
            panel.tree.selection_set(rows["no key info"])
            panel.remove_exclusion_pattern()
            notice.assert_called_once()
            save.assert_not_called()
            panel.tree.selection_set(rows["cold storage"])
            panel.remove_exclusion_pattern()
            self.assertEqual({"EastWest", "No Key Info"}, save.call_args.args[0])
            self.assertEqual({"eastwest", "no key info"}, {
                panel.tree.set(row, "pattern") for row in panel.tree.get_children()
            })
            panel.ent_pattern.delete(0, tk.END)
            panel.ent_pattern.insert(0, "SerUm Library")
            panel.add_exclusion_pattern()
            self.assertEqual({"EastWest", "No Key Info", "SerUm Library"}, save.call_args.args[0])
            self.assertIn("serum library", {
                panel.tree.set(row, "pattern") for row in panel.tree.get_children()
            })

    def test_library_uses_live_collections_without_select_page_and_shows_rescan(self):
        from tab_tags import TagsTab
        panel = TagsTab(self.root)
        self.addCleanup(self._destroy_panel, panel)
        panel.pack(fill="both", expand=True)
        self.root.geometry("1020x700+0+0")
        self.root.update()
        self.assertFalse(hasattr(panel, "saved_button"))
        self.assertTrue(panel.collection_list.winfo_exists())
        self.assertTrue(panel.rescan_button.winfo_ismapped())
        self.assertGreater(panel.rescan_button.winfo_width(), 60)
        panel._show_selected_asset()
        self.assertEqual("disabled", panel._selection_buttons["Clear selection"].cget("state"))
        self.assertNotIn("Select page", panel._selection_buttons)
        self.assertIn("Select all matching", panel._selection_buttons)
        self.assertGreater(panel.rescan_button.winfo_rooty(), panel.asset_tree.winfo_rooty())
        with mock.patch("tab_cover.open_guide") as guide:
            panel.library_help_button.invoke()
        guide.assert_called_once_with(panel, "Find sounds in your library")
        self.root.geometry("900x380")
        self.root.update()
        self.assertTrue(panel.library_help_button.winfo_ismapped())
        self.assertGreater(panel.library_help_button.winfo_width(), 60)

    def test_application_default_and_minimum_geometry_fit_screen(self):
        path = Path(__file__).resolve().parent.parent / "AbletonLibraryManager.pyw"
        loader = importlib.machinery.SourceFileLoader("release_ui_geometry", str(path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        dimensions = module.ProductionStudioManagerApp._window_dimensions
        screen = (self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        default = dimensions(*screen)
        small_display = dimensions(min(screen[0], 1024), min(screen[1], 768))
        self.assertLessEqual(default[0], screen[0])
        self.assertLessEqual(default[1], screen[1])
        self.assertLessEqual(small_display[0], screen[0])
        self.assertLessEqual(small_display[1], screen[1])
        self.assertEqual((1440, 900), dimensions(1920, 1080))
        self.assertEqual((964, 668), dimensions(1024, 768))


if __name__ == "__main__":
    unittest.main()
