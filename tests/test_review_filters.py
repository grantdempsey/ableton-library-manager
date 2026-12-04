import gc
import os
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock
import weakref

import gui_theme
from review_filters import ReviewFilters, TreeReviewFilters


class ReviewFilterTests(unittest.TestCase):
    def setUp(self):
        gc.collect()
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.geometry("680x480")
        self.root.minsize(620, 400)
        self.addCleanup(gc.collect)
        self.addCleanup(self.root.destroy)
        self.tree = ttk.Treeview(self.root, columns=("name", "number"), show="headings")
        self.tree.heading("name", text="Sound")
        self.tree.heading("number", text="Count")
        self.paths = {
            "a": os.path.abspath(os.path.join("Pack A", "kick.wav")),
            "b": os.path.abspath(os.path.join("Pack B", "kick.aiff")),
            "c": os.path.abspath(os.path.join("Pack A", "bass.wav")),
            "d": os.path.abspath(os.path.join("Pack A", "unknown.wav")),
        }
        for row, value in zip(self.paths, (10, 2, 1, 20)):
            self.tree.insert("", "end", iid=row, values=(os.path.basename(self.paths[row]), value))
        self.durations = {
            self.paths["a"]: 2.0, self.paths["b"]: 3.0, self.paths["c"]: 4.0,
        }
        self.filters = TreeReviewFilters(
            self.root, self.tree, self.paths.__getitem__, duration_for=self.durations.get,
        )
        self.filters.pack(fill="x")
        self.tree.pack(fill="both", expand=True)
        self.sort = gui_theme.make_table_sortable(self.tree, row_filter=self.filters)
        self.filters.apply()
        self.root.update()

    def pump_until(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_destroy_releases_filter_without_disabling_shared_text_variable(self):
        text = tk.StringVar(self.root)
        other_listener = mock.Mock()
        text.trace_add("write", other_listener)
        changed = mock.Mock()
        filters = ReviewFilters(self.root, changed, textvariable=text)
        text.set("kick")
        reference = weakref.ref(filters)
        filters.destroy()
        del filters
        gc.collect()
        self.assertIsNone(reference())
        text.set("bass")
        self.root.update()
        other_listener.assert_called()
        changed.assert_not_called()

    def test_enter_and_keypad_enter_apply_filters_without_bubbling_or_waiting(self):
        def press(entry, key):
            if key == "KP_Enter" and os.name == "nt":
                # Windows Tk cannot synthesize a distinct KP_Enter key event.
                binding = entry.bind("<KP_Enter>")
                self.assertTrue(binding)
                command = binding.split("[", 1)[1].split()[0]
                self.assertEqual("break", entry.tk.call(command, "keypad Enter"))
            else:
                entry.event_generate(f"<{key}>", when="now")

        for key in ("Return", "KP_Enter"):
            with self.subTest(key=key):
                fallback = mock.Mock()
                self.root.bind(f"<{key}>", fallback)
                self.filters.entry.focus_force()
                self.root.update()
                self.filters.text.set("kick")
                press(self.filters.entry, key)
                self.assertEqual(("a", "b"), self.tree.get_children())
                self.assertIsNone(self.filters._timer)
                fallback.assert_not_called()
                self.filters.text.set("")
                self.filters.notify()
                if not self.filters.open:
                    self.filters.toggle()
                self.filters.minimum_entry.focus_force()
                self.root.update()
                self.filters.minimum.set("nan")
                press(self.filters.minimum_entry, key)
                self.assertIn("Could not apply filters:", self.filters.feedback.get())
                self.assertEqual(tuple(self.paths), self.tree.get_children())
                fallback.assert_not_called()
                self.filters.reset_advanced()

    def test_filters_combine_folder_actual_extension_text_and_inclusive_lengths(self):
        self.filters.text.set("KICK")
        self.filters.folder.set("PACK A")
        self.filters.format.set(".wav")
        self.filters.minimum.set("2")
        self.filters.maximum.set("2")
        self.filters.apply_advanced()
        self.assertEqual(("a",), self.tree.get_children())
        self.filters.text.set("")
        self.filters.notify()
        self.assertEqual(("a", "d"), self.tree.get_children())
        self.assertIn("1 unknown lengths kept", self.filters.feedback.get())
        self.assertEqual((".aiff", ".wav"), tuple(self.filters.format_box["values"])[1:])

    def test_invalid_bounds_leave_previous_applied_results_and_show_correction(self):
        self.filters.maximum.set("3")
        self.filters.apply_advanced()
        before = self.filters.advanced, self.tree.get_children()
        for minimum, maximum in (("x", ""), ("nan", ""), ("", "inf"), ("-1", ""), ("4", "3")):
            with self.subTest(minimum=minimum, maximum=maximum):
                self.filters.minimum.set(minimum)
                self.filters.maximum.set(maximum)
                self.filters.apply_advanced()
                self.assertEqual(before, (self.filters.advanced, self.tree.get_children()))
                self.assertIn("Could not apply filters:", self.filters.feedback.get())
                self.filters.apply()
                self.assertIn("Could not apply filters:", self.filters.feedback.get())
        self.filters.reset_advanced()
        self.assertEqual(tuple(self.paths), self.tree.get_children())
        self.assertFalse(self.filters.error)

    def test_hidden_selections_are_not_actionable_and_restore_after_full_set_sort(self):
        self.tree.selection_set("a", "b")
        self.filters.text.set("aiff")
        self.filters.notify()
        self.assertEqual(("b",), self.tree.selection())
        self.assertEqual({"a"}, self.filters.hidden_selection)
        self.root.tk.call(self.tree.heading("number", "command"))
        self.filters.text.set("")
        self.filters.notify()
        self.assertEqual(("c", "b", "a", "d"), self.tree.get_children())
        self.assertEqual({"a", "b"}, set(self.tree.selection()))
        self.root.tk.call(self.tree.heading("number", "command"))
        self.assertEqual(("d", "a", "b", "c"), self.tree.get_children())
        self.assertEqual({"a", "b"}, set(self.tree.selection()))

    def test_rebuild_restores_detached_rows_before_deletion_and_can_reuse_ids(self):
        self.filters.text.set("aiff")
        self.filters.notify()
        self.filters.reset()
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", iid="a", values=("kick.wav", 9))
        self.tree.insert("", "end", iid="b", values=("kick.aiff", 8))
        self.sort()
        self.assertEqual(("b",), self.tree.get_children())
        self.filters.text.set("")
        self.filters.notify()
        self.assertEqual(("a", "b"), self.tree.get_children())
        self.assertEqual(set(), self.filters.hidden_selection)

    def test_pairs_stay_together_when_either_sound_matches(self):
        self.filters.path_for = lambda row: (self.paths["a"], self.paths["b"]) if row == "a" else ()
        self.filters.format.set(".aiff")
        self.filters.apply_advanced()
        self.assertEqual(("a",), self.tree.get_children())
        self.assertEqual(set(), self.filters.hidden_selection)

    def test_advanced_controls_fit_minimum_at_multiple_scales_and_busy_is_themed(self):
        original_scale = float(self.root.tk.call("tk", "scaling"))
        self.addCleanup(lambda: self.root.tk.call("tk", "scaling", original_scale))
        for scale in (1.0, 1.5, 2.0):
            with self.subTest(scale=scale):
                self.root.tk.call("tk", "scaling", scale)
                self.filters.toggle()
                width, height = self.root.minsize()
                self.root.geometry(f"{width}x{height}")
                self.root.update()
                self.assertGreater(self.tree.winfo_height(), 30)
                for control in self.filters.controls:
                    self.assertTrue(control.winfo_ismapped())
                    self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                         self.root.winfo_rootx() + self.root.winfo_width())
                self.filters.set_enabled(False)
                self.assertTrue(all(str(control.cget("state")) == "disabled"
                                    for control in self.filters.controls))
                self.assertEqual(gui_theme.THEME["bg_field"],
                                 self.filters.minimum_entry.cget("disabledbackground"))
                self.filters.set_enabled(True)
                self.assertEqual("readonly", str(self.filters.format_box.cget("state")))
                self.filters.toggle()

    def test_lazy_length_check_reports_progress_cancellation_and_retry_failure(self):
        self.filters.duration_for = None
        first_batch = threading.Event()

        def scan(paths, cancel, progress, *, batch_callback):
            paths = tuple(paths)
            progress(1, len(paths))
            result = {paths[0]: 2.0}
            batch_callback(result)
            first_batch.set()
            cancel.wait(5)
            return result

        with mock.patch("audio_duration.scan_durations", side_effect=scan):
            self.filters.folder.set("pack a")
            self.filters.apply_advanced()
            self.assertIsNone(self.filters.length_check)
            self.filters.minimum.set("3")
            self.filters.apply_advanced()
            checker = self.filters.length_check
            self.assertIn("Checking", checker.status.get())
            self.pump_until(lambda: first_batch.is_set() and "a" not in self.tree.get_children())
            self.assertIn("unknown lengths kept", self.filters.feedback.get())
            checker.stop()
            self.assertIn("Stopping", checker.status.get())
            self.pump_until(lambda: checker.cancel_event is None)
            self.assertIn("incomplete", checker.status.get())
        with mock.patch("audio_duration.scan_durations", side_effect=OSError("test decoder failure")):
            checker.button.invoke()
            self.pump_until(lambda: checker.cancel_event is None)
            self.assertIn("Length check failed: test decoder failure", checker.status.get())
            self.assertEqual(("c", "d"), self.tree.get_children())

    def test_initial_text_and_destroy_cancel_pending_refresh(self):
        text = tk.StringVar(self.root, value="bass")
        callback = mock.Mock()
        panel = ReviewFilters(self.root, callback, textvariable=text)
        self.assertFalse(panel.matches(self.paths["a"]))
        self.assertTrue(panel.matches(self.paths["c"]))
        text.set("kick")
        timer = panel._timer
        panel.destroy()
        self.assertNotIn(timer, self.root.tk.call("after", "info"))
        callback.assert_not_called()

    def test_tag_issue_review_filters_and_reveals_only_visible_selection(self):
        import tag_review_dialog
        window = tag_review_dialog.open_tag_review(
            self.root, [{"source": self.paths[row]} for row in ("a", "b")], os.getcwd(),
        )
        filters = window.review_filters
        self.addCleanup(window.destroy)
        filters.format.set(".aiff")
        filters.apply_advanced()
        self.assertEqual(("1",), filters.tree.get_children())
        self.assertEqual((), filters.tree.selection())
        filters.tree.selection_set("1")
        with mock.patch.object(gui_theme, "reveal_file_in_explorer") as reveal:
            next(control for child in window.winfo_children() for control in child.winfo_children()
                 if isinstance(control, tk.Button) and control.cget("text") == "Show in folder").invoke()
            reveal.assert_called_once_with(self.paths["b"])


if __name__ == "__main__":
    unittest.main()
