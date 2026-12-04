import importlib.machinery
import gc
import importlib.util
import os
import queue
from pathlib import Path
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
import wave
from unittest import mock
from types import SimpleNamespace
from tkinter import ttk

import ableton_tags
import favorite_suggestions
import favorite_suggestions_dialog
import gui_theme
import housekeeping
import library_jobs
import sorter_engine
import sound_match
import sound_match_dialog
import waveform_preview
import word_picker
from review_choices import open_review_choices
from job_progress import JobProgress
from tab_manage import AddOrganizeTab
from tab_organize import OrganizeTab


class ClutterReportFailureTests(unittest.TestCase):
    def test_unexpected_report_failure_releases_job_and_preserves_review(self):
        panel = mock.Mock()
        panel._folder_review_queue = None
        panel._bloat_report_queue = None
        panel._bloat_hub = None
        panel._bloat_review_candidates = ({"path": "previous.wav"},)
        panel.winfo_toplevel.return_value = panel
        lease = mock.Mock()
        with mock.patch.object(gui_theme, "claim_library_job", return_value=lease), \
                mock.patch.object(sorter_engine, "analyze_bloat_candidates",
                                  side_effect=RuntimeError("unexpected failure")), \
                mock.patch("tab_organize.threading.Thread") as thread, \
                mock.patch("tab_organize.messagebox.showerror") as showerror:
            thread.side_effect = lambda **kwargs: mock.Mock(start=kwargs["target"])
            OrganizeTab.open_bloat_report(panel)
            self.assertIsNotNone(panel._bloat_report_queue)
            OrganizeTab._finish_bloat_report(panel)
        lease.release.assert_called_once()
        self.assertIsNone(panel._bloat_report_queue)
        self.assertEqual(({"path": "previous.wav"},), panel._bloat_review_candidates)
        self.assertIn("previous review", panel.bloat_status_var.set.call_args.args[0])
        showerror.assert_called_once()

    def test_thread_start_failure_releases_job_and_preserves_review(self):
        panel = mock.Mock()
        panel._folder_review_queue = None
        panel._bloat_report_queue = None
        panel._bloat_hub = None
        panel._bloat_review_candidates = ({"path": "previous.wav"},)
        panel.winfo_toplevel.return_value = panel
        lease = mock.Mock()
        with mock.patch.object(gui_theme, "claim_library_job", return_value=lease), \
                mock.patch("tab_organize.threading.Thread") as thread, \
                mock.patch("tab_organize.messagebox.showerror") as showerror:
            thread.return_value.start.side_effect = RuntimeError("thread unavailable")
            OrganizeTab.open_bloat_report(panel)
            OrganizeTab._finish_bloat_report(panel)
        lease.release.assert_called_once()
        self.assertIsNone(panel._bloat_report_queue)
        self.assertEqual(({"path": "previous.wav"},), panel._bloat_review_candidates)
        showerror.assert_called_once()

    def test_stopping_duplicate_check_keeps_stop_status_during_queued_progress(self):
        panel = mock.Mock()
        panel._folder_review_queue = None
        panel._bloat_report_queue = queue.Queue()
        panel._bloat_report_cancel_event = threading.Event()
        panel._bloat_report_scope = "duplicates"
        panel._bloat_hub = None
        panel._bloat_review_candidates = ()
        panel._bloat_report_queue.put(("progress", "Checking earlier sound"))
        OrganizeTab.cancel_bloat_report(panel)
        OrganizeTab._finish_bloat_report(panel)
        self.assertEqual("Stopping duplicate check after the current check…",
                         panel.bloat_status_var.set.call_args.args[0])
        self.assertIsNotNone(panel._bloat_report_queue)


class CombinedReviewTests(unittest.TestCase):
    def test_external_change_removes_only_verified_missing_suggestions(self):
        dialog = mock.Mock()
        dialog.root = os.path.abspath("library")
        dialog.library_var.get.return_value = dialog.root
        favorite_suggestions_dialog.FavoriteSuggestionsDialog._reconcile_library(dialog, {
            "gone.wav": ("missing", None), "protected.wav": ("unknown", None),
        })
        dialog._remove_completed.assert_called_once_with(
            ["gone.wav"], "No longer at the previous location", preserve_selection=True,
        )

    def test_clutter_close_does_not_infer_completion_from_missing_queue_entry(self):
        dialog = mock.Mock()
        dialog.root = os.path.abspath("library")
        dialog.library_var.get.return_value = dialog.root
        dialog.clutter_checked = {"sound.wav"}
        dialog.owner._bloat_archive_queue = {}
        dialog.owner.review_favorite_suggestions_as_clutter.return_value = True
        favorite_suggestions_dialog.FavoriteSuggestionsDialog.send_to_clutter(
            dialog, ("sound.wav",),
        )
        options = dialog.owner.review_favorite_suggestions_as_clutter.call_args.kwargs
        options["on_close"]()
        self.assertEqual({"sound.wav"}, dialog.clutter_checked)
        dialog._clutter_review_closed.assert_called_once()

    def test_skip_is_temporary_and_clears_both_pending_choices(self):
        dialog = mock.Mock()
        dialog.busy = False
        dialog.tree.selection.return_value = ("sound.wav",)
        dialog.skipped = set()
        dialog.checked = {"sound.wav", "keep.wav"}
        dialog.clutter_checked = {"sound.wav", "aside.wav"}
        favorite_suggestions_dialog.FavoriteSuggestionsDialog.skip_selected(dialog)
        self.assertEqual({"sound.wav"}, dialog.skipped)
        self.assertEqual({"keep.wav"}, dialog.checked)
        self.assertEqual({"aside.wav"}, dialog.clutter_checked)
        dialog._stage_bloat_choices.assert_called_once_with({"sound.wav"}, None)
        favorite_suggestions_dialog.FavoriteSuggestionsDialog.show_skipped(dialog)
        self.assertEqual(set(), dialog.skipped)
        self.assertEqual({"keep.wav"}, dialog.checked)

    def test_saves_favorites_before_moves_and_reports_both_outcomes(self):
        plan = {"library_root": "library", "entries": [{"source": "aside.wav"}]}
        calls = []
        with mock.patch.object(favorite_suggestions, "add_favorites",
                               side_effect=lambda *_: calls.append("favorites")), \
                mock.patch.object(sorter_engine, "apply_bloat_cleanup",
                                  side_effect=lambda *_args, **_kwargs: (
                                      calls.append("moves") or
                                      {"moved": 1, "moved_paths": ["aside.wav"]}
                                  )):
            result = favorite_suggestions.apply_review_choices(plan, ["keep.wav"])
        self.assertEqual(["favorites", "moves"], calls)
        self.assertEqual(["keep.wav"], result["favorited_paths"])
        self.assertEqual(["aside.wav"], result["moved_paths"])

    def test_unverified_favorites_prevent_moves(self):
        plan = {"library_root": "library", "entries": [{"source": "aside.wav"}]}
        with mock.patch.object(favorite_suggestions, "add_favorites",
                               side_effect=ValueError("Metadata changed")), \
                mock.patch.object(sorter_engine, "apply_bloat_cleanup") as move:
            result = favorite_suggestions.apply_review_choices(plan, ["keep.wav"])
        move.assert_not_called()
        self.assertTrue(result["errors"])
        self.assertEqual([], result["favorited_paths"])
        self.assertEqual([], result["moved_paths"])

    def test_cancellation_before_and_during_save_keeps_truthful_results(self):
        plan = {"library_root": "library", "entries": [{"source": "aside.wav"}]}
        for before in (True, False):
            with self.subTest(before=before):
                cancel = threading.Event()
                if before:
                    cancel.set()
                with mock.patch.object(favorite_suggestions, "add_favorites",
                                       side_effect=lambda *_: cancel.set()) as save, \
                        mock.patch.object(sorter_engine, "apply_bloat_cleanup") as move:
                    result = favorite_suggestions.apply_review_choices(
                        plan, ["keep.wav"], cancel_event=cancel,
                    )
                self.assertEqual(0 if before else 1, save.call_count)
                move.assert_not_called()
                self.assertTrue(result["cancelled"])
                self.assertEqual([] if before else ["keep.wav"], result["favorited_paths"])

    def test_overlap_is_rejected_before_any_changes(self):
        plan = {"library_root": "library", "entries": [{"source": "keep.wav"}]}
        with mock.patch.object(favorite_suggestions, "add_favorites") as save, \
                mock.patch.object(sorter_engine, "apply_bloat_cleanup") as move:
            with self.assertRaisesRegex(ValueError, "cannot be a Favorite and selected to move"):
                favorite_suggestions.apply_review_choices(plan, ["keep.wav"])
        save.assert_not_called()
        move.assert_not_called()


class SoundExampleActionTests(unittest.TestCase):
    def test_single_choice_goes_directly_to_approval_without_an_extra_window(self):
        for favorites, clutter, expected in (
            (("keep.wav",), (), "favorites"),
            ((), ("clutter.wav",), "clutter"),
            ((), (), None),
        ):
            with self.subTest(favorites=favorites, clutter=clutter):
                add, move = mock.Mock(), mock.Mock()
                with mock.patch("review_choices.tk.Toplevel") as window:
                    open_review_choices(None, favorites, clutter, on_favorites=add, on_clutter=move)
                self.assertEqual(expected == "favorites", add.called)
                self.assertEqual(expected == "clutter", move.called)
                window.assert_not_called()

    def test_auto_play_uses_highlighted_sound_without_changing_checks(self):
        dialog = mock.Mock()
        dialog.busy = False
        dialog._clutter_review_open = False
        dialog.tree.selection.return_value = ("highlighted.wav",)
        dialog.checked = {"checked.wav"}
        dialog.auto_play = favorite_suggestions_dialog.AutoPlaySelection(dialog.preview)

        favorite_suggestions_dialog.FavoriteSuggestionsDialog._autoplay_selection(dialog)
        favorite_suggestions_dialog.FavoriteSuggestionsDialog._autoplay_selection(dialog)

        dialog.preview.play.assert_called_once_with(
            "highlighted.wav", allow_default_player=False,
        )
        self.assertEqual({"checked.wav"}, dialog.checked)

    def test_auto_play_reports_errors_in_the_status(self):
        dialog = mock.Mock()
        dialog.busy = False
        dialog._clutter_review_open = False
        dialog.tree.selection.return_value = ("missing.wav",)
        dialog.auto_play.update.side_effect = OSError("Sound not found")
        favorite_suggestions_dialog.FavoriteSuggestionsDialog._autoplay_selection(dialog)
        dialog.status.set.assert_called_once_with(
            "Auto-play failed: Sound not found Choose Play sound to try again."
        )

    def test_manual_play_requires_one_highlighted_sound(self):
        dialog = mock.Mock()
        for selection in ((), ("one.wav", "two.wav")):
            dialog.tree.selection.return_value = selection
            favorite_suggestions_dialog.FavoriteSuggestionsDialog.play(dialog)
        dialog.preview.play.assert_not_called()
        dialog.status.set.assert_called_with("Select one sound to play.")

    def test_manual_play_reports_external_player_and_errors(self):
        dialog = mock.Mock()
        dialog.tree.selection.return_value = ("sound.wav",)
        dialog.preview.play.return_value = True
        favorite_suggestions_dialog.FavoriteSuggestionsDialog.play(dialog)
        dialog.status.set.assert_called_with(
            "Playback opened in your default player; stop it there."
        )
        dialog.preview.play.side_effect = OSError("Sound not found")
        with mock.patch.object(favorite_suggestions_dialog.messagebox, "showerror") as error:
            favorite_suggestions_dialog.FavoriteSuggestionsDialog.play(dialog)
        error.assert_called_once_with("Play sound", "Sound not found", parent=dialog.window)


class WordPickerTests(unittest.TestCase):
    def pick(self, suggestions, chosen, action, *, example_label="in the archive folder"):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("600x400")

        def act():
            window = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            pending, widgets = [window], []
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                widgets.append(widget)
            self.assertGreaterEqual(window.winfo_width(), 420)
            action(window, widgets)

        root.after(50, act)
        return word_picker.choose_words(
            root, "Words", "Tick any words.", suggestions, chosen,
            example_label=example_label, empty_message="Nothing yet.",
        )

    @staticmethod
    def press(widgets, text):
        next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == text).invoke()

    def test_returns_ticked_words_and_none_when_cancelled(self):
        words = [{"word": "glass", "count": 4, "total": 1}, {"word": "vox", "count": 3, "total": 0}]

        def tick_vox(_window, widgets):
            boxes = [w for w in widgets if isinstance(w, tk.Checkbutton)]
            self.assertEqual(2, len(boxes))
            self.assertIn("4 in the archive folder, 1 in your Library", "".join(w.cget("text") for w in boxes))
            next(w for w in boxes if w.cget("text").startswith("vox")).invoke()
            self.press(widgets, "Use chosen words")

        self.assertEqual(("glass", "vox"), self.pick(words, ("glass",), tick_vox))
        self.assertEqual((), self.pick(words, ("glass",), lambda _w, widgets: (
            self.press(widgets, "Clear all"), self.press(widgets, "Use chosen words"))))
        self.assertIsNone(self.pick(words, ("glass",), lambda _w, widgets: self.press(widgets, "Cancel")))

    def test_favorite_word_counts_name_their_source(self):
        def check(_window, widgets):
            box = next(w for w in widgets if isinstance(w, tk.Checkbutton))
            self.assertIn("4 in Favorites, 1 in your Library", box.cget("text"))
            self.press(widgets, "Cancel")

        self.assertIsNone(self.pick([{"word": "glass", "count": 4, "total": 1}], (),
                                    check, example_label="in Favorites"))

    def test_empty_suggestions_explain_and_close_without_a_choice(self):
        def close(_window, widgets):
            self.assertIn("Nothing yet.", [w.cget("text") for w in widgets if isinstance(w, tk.Label)])
            self.assertEqual(["Close"], [w.cget("text") for w in widgets if isinstance(w, tk.Button)])
            self.press(widgets, "Close")

        self.assertIsNone(self.pick([], (), close))

    def test_long_word_list_scrolls_and_actions_fit_at_minimum_size(self):
        suggestions = [{"word": f"word{index}", "count": 4, "total": 1}
                       for index in range(12)]

        def check(window, widgets):
            window.geometry("420x260")
            window.update()
            canvas = next(w for w in widgets if isinstance(w, tk.Canvas))
            self.assertLess(canvas.yview()[1], 1)
            for label in ("Clear all", "Use chosen words", "Cancel"):
                button = next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == label)
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                self.assertGreaterEqual(button.winfo_height(), button.winfo_reqheight())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                     window.winfo_rooty() + window.winfo_height())
            canvas.yview_moveto(1)
            window.update()
            last = next(w for w in widgets if isinstance(w, tk.Checkbutton)
                        and w.cget("text").startswith("word11 "))
            self.assertLessEqual(last.winfo_rooty() + last.winfo_height(),
                                 canvas.winfo_rooty() + canvas.winfo_height())
            last.invoke()
            self.press(widgets, "Use chosen words")

        self.assertEqual(("word11",), self.pick(suggestions, (), check))

    def test_search_method_choice_and_cancel(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        for label, expected in (("Similar sounds", "sound"), ("Similar names…", "name"),
                                ("Both sounds and names…", "both"), ("Cancel", None)):
            with self.subTest(label=label):
                def choose():
                    window = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
                    window.geometry("420x260")
                    window.update()
                    for child in window.winfo_children():
                        if isinstance(child, tk.Button):
                            self.assertGreaterEqual(child.winfo_height(), child.winfo_reqheight())
                            self.assertLessEqual(child.winfo_rooty() + child.winfo_height(),
                                                 window.winfo_rooty() + window.winfo_height())
                    self.press(window.winfo_children(), label)
                root.after(30, choose)
                self.assertEqual(expected, favorite_suggestions_dialog.choose_search_method(root))


class FavoriteSuggestionTests(unittest.TestCase):
    def setUp(self):
        # Free Tk variables left by earlier windows here on the main thread; if a
        # worker thread collects them, Tk blocks that worker.
        gc.collect()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "library")
        os.mkdir(self.root)
        self.index_patch = mock.patch.object(
            sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.temp.name, "index.db")
        )
        self.index_patch.start()
        self.addCleanup(self.index_patch.stop)
        config = mock.patch.object(
            sorter_engine, "CONFIG_FILE", os.path.join(self.temp.name, "config.json")
        )
        config.start()
        self.addCleanup(config.stop)
        words = mock.patch.object(
            favorite_suggestions_dialog.FavoriteSuggestionsDialog, "chosen_words", ("cello", "harp", "forest"),
        )
        words.start()
        self.addCleanup(words.stop)
        labels = mock.patch.object(ableton_tags, "read_live_collection_labels", return_value={})
        labels.start()
        self.addCleanup(labels.stop)

    def asset(self, relative):
        path = os.path.normpath(os.path.join(self.root, relative))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
        return path

    def invoke_review_sound_action(self, tree, label):
        row = tree.selection()[0]
        tree.see(row)
        tree.update_idletasks()
        x, y, _width, _height = tree.bbox(row)
        with mock.patch("gui_theme.tk.Menu.tk_popup"):
            tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        tree.sound_menu.invoke(label)

    def favorite_ids(self, path):
        return ableton_tags.read_sample_collection_ids([path])[os.path.normcase(os.path.abspath(path))]

    def test_external_change_defers_then_removes_only_verified_missing_choices(self):
        gone = self.asset("gone.wav")
        protected = self.asset("protected.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        coordinator = library_jobs.LibraryJobCoordinator(os.path.join(self.temp.name, "jobs.lock"))
        with mock.patch.object(library_jobs, "coordinator", coordinator), \
                mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch.object(favorite_suggestions_dialog, "AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": path, "filename": os.path.basename(path), "folder": "User Library",
                 "groups": ("Words from your Favorites",), "reason": "name match"}
                for path in (gone, protected)
            ]
            dialog.checked = {gone}
            dialog.clutter_checked = {protected}
            dialog._update_groups()
            dialog._render()
            dialog.tree.selection_set(protected)
            os.remove(gone)
            identity = sound_match_dialog._review_file_identity

            def restricted(path):
                if path == protected:
                    raise PermissionError("test")
                return identity(path)

            with mock.patch.object(sound_match_dialog, "_review_file_identity", side_effect=restricted):
                dialog.busy = True
                root.event_generate("<<LibraryChanged>>", when="tail")
                deadline = time.monotonic() + 0.3
                while time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertEqual(2, len(dialog.results))
                dialog.busy = False
                deadline = time.monotonic() + 5
                while len(dialog.results) == 2 and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
            self.assertEqual([protected], [item["path"] for item in dialog.results])
            self.assertEqual({protected}, dialog.clutter_checked)
            self.assertFalse(dialog.checked)
            self.assertEqual((protected,), dialog.tree.selection())
            dialog.window.destroy()
            self.assertTrue(dialog._library_monitor.closed)

    def test_favorite_save_mirrors_missing_records_in_multiple_sidecars(self):
        existing = self.asset("Pack/recorded.wav")
        missing = self.asset("Pack/new favorite.wav")
        ableton_tags.prepare_edit([existing], "Sounds|Woodwind").commit()
        info = Path(existing).parent / "Ableton Folder Info"
        first = next(info.glob("*.xmp"))
        second = info / "another.xmp"
        second.write_bytes(first.read_bytes())
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch("favorite_suggestions_dialog.ask_confirm", return_value=True), \
                mock.patch("favorite_suggestions_dialog.messagebox.showerror") as notice, \
                mock.patch.object(gui_theme, "claim_library_job", return_value=mock.Mock(active=True)):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(root, tk.StringVar(root, value=self.root))
            self.addCleanup(dialog.close)
            dialog.results = [
                {"path": path, "filename": os.path.basename(path), "folder": "Pack",
                 "reason": "review", "groups": (favorite_suggestions.SOUNDS_LIKE_FAVORITES,)}
                for path in (existing, missing)
            ]
            dialog.checked.update((existing, missing))
            dialog._render()
            dialog.review_choices()
            self.wait_until(root, lambda: not dialog.busy)
            notice.assert_not_called()
            self.assertFalse(dialog.checked)
            self.assertEqual([], dialog.results)
            self.assertEqual([ableton_tags.RED_COLLECTION_ID], self.favorite_ids(existing))
            self.assertEqual([ableton_tags.RED_COLLECTION_ID], self.favorite_ids(missing))
            self.assertEqual(["Sounds|Woodwind"], ableton_tags.sample_tags(existing))
            self.assertEqual([], ableton_tags.sample_tags(missing))
            self.assertEqual({first, second}, set(info.glob("*.xmp")))

    def test_name_only_search_skips_audio_similarity(self):
        self.asset("warm bell.wav")
        with mock.patch.object(favorite_suggestions, "_add_sounds_like_favorites") as sounds:
            results = favorite_suggestions.suggest(
                self.root, words=("warm",), include_sound_matches=False,
            )
        sounds.assert_not_called()
        self.assertEqual(["warm bell.wav"], [item["filename"] for item in results])

    def test_favorites_starts_with_sound_matches_without_a_setup_choice(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        with mock.patch("favorite_suggestions_dialog.choose_search_method") as choose, \
                mock.patch("tab_organize.sound_match_dialog.after_fingerprinting") as wait, \
                mock.patch.object(panel, "open_favorite_suggestions") as open_review:
            panel.open_favorites_when_ready()
            open_review.assert_not_called()
            choose.assert_not_called()
            wait.assert_called_once()
            wait.call_args.args[3]()
            open_review.assert_called_once_with(method="sound")

    def test_search_modes_show_only_the_chosen_kinds_of_matches(self):
        favorite = self.asset("favorite.wav")
        name_match = self.asset("warm bell.wav")
        sound_match_path = self.asset("other.wav")
        favorite_suggestions.add_favorites(self.root, [favorite])
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        learned = {"favorite_count": 1, "words": [{"word": "warm", "count": 1, "total": 1}]}
        with mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch.object(favorite_suggestions, "learn_words", return_value=learned), \
                mock.patch.object(word_picker, "choose_words", return_value=("warm",)), \
                mock.patch.object(sound_match, "fingerprints_exist", return_value=True), \
                mock.patch.object(sound_match, "alike_many",
                                  return_value={sound_match_path: (favorite, 0.9)}):
            for method, expected in (("sound", {sound_match_path}), ("name", {name_match}),
                                     ("both", {name_match, sound_match_path})):
                with self.subTest(method=method):
                    dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                        root, tk.StringVar(root, value=self.root), method=method,
                        choose_initial_words=method != "sound",
                    )
                    root.update()
                    self.wait_until(root, lambda: not dialog.busy and dialog._has_searched)
                    self.assertEqual(expected, {item["path"] for item in dialog.results})
                    dialog.close()

    def test_reopening_unmarked_favorites_review_starts_fresh_without_another_click(self):
        first = self.asset("first.wav")
        second = self.asset("second.wav")
        rows = [
            [{"path": path, "filename": os.path.basename(path), "reason": "clue",
              "folder": "Pack", "groups": ("Sounds like your Favorites",)}]
            for path in (first, second)
        ]
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root), \
                mock.patch.object(favorite_suggestions, "suggest", side_effect=rows) as suggest, \
                mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch("tab_organize.sound_match_dialog.after_fingerprinting",
                           side_effect=lambda _owner, _title, _reason, action: action()):
            panel.open_favorites_when_ready()
            original = panel._favorite_suggestions
            self.wait_until(root, lambda: not original.busy and original._has_searched)
            original.filter_text.set("old filter")
            original.close()
            self.assertFalse(original.window.winfo_exists())
            panel.open_favorites_when_ready()
            reopened = panel._favorite_suggestions
            self.wait_until(root, lambda: not reopened.busy and reopened._has_searched)
            self.assertIsNot(original, reopened)
            self.assertEqual([second], [item["path"] for item in reopened.results])
            self.assertEqual("", reopened.filter_text.get())
            self.assertEqual(2, suggest.call_count)

    def test_closed_favorites_review_can_be_resumed_with_results_and_marks(self):
        first = self.asset("first.wav")
        second = self.asset("second.wav")
        rows = [{"path": path, "filename": os.path.basename(path), "reason": "clue",
                 "folder": "Pack", "groups": ("Sounds like your Favorites",)}
                for path in (first, second)]
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        with mock.patch.object(favorite_suggestions, "suggest", return_value=rows) as suggest, \
                mock.patch("favorite_suggestions_dialog.AudioPreview") as preview, \
                mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root):
            panel.open_favorite_suggestions(method="sound")
            dialog = panel._favorite_suggestions
            self.wait_until(root, lambda: not dialog.busy and dialog._has_searched)
            dialog.tree.selection_set(first)
            dialog.check_selected()
            dialog.tree.selection_set(second)
            dialog.check_selected_clutter()
            dialog.close()
            root.update()
            self.assertFalse(dialog.window.winfo_viewable())
            preview.return_value.stop.assert_called()
            panel.open_favorites_when_ready()
            root.update()
            self.assertIs(dialog, panel._favorite_suggestions)
            self.assertTrue(dialog.window.winfo_viewable())
            self.assertEqual({first}, dialog.checked)
            self.assertEqual({second}, dialog.clutter_checked)
            self.assertEqual((second,), dialog.tree.selection())
            self.assertEqual({first, second}, {item["path"] for item in dialog.results})
            suggest.assert_called_once()

    def test_clutter_reports_start_without_name_learning_or_extra_setup(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root), \
                mock.patch("tab_organize.themed_dialog") as options, \
                mock.patch.object(word_picker, "choose_words") as picker, \
                mock.patch("tab_organize.filedialog.askdirectory") as choose_folder, \
                mock.patch.object(sorter_engine, "analyze_bloat_candidates",
                                  side_effect=sorter_engine.BloatAnalysisCancelled()) as analyze:
            for detail, duplicates, exact, audio in (
                ("quick", False, False, False),
                ("near", True, False, True), ("full", True, True, True),
            ):
                with self.subTest(detail=detail, duplicates=duplicates):
                    options.reset_mock()
                    analyze.reset_mock()
                    options.return_value = detail
                    panel.open_bloat_report(duplicates_only=duplicates)
                    self.wait_until(root, lambda: analyze.called and panel._bloat_report_queue is None)
                    kwargs = analyze.call_args.kwargs
                    self.assertEqual(exact, kwargs["scan_duplicates"])
                    self.assertEqual(audio, kwargs["scan_audio"])
                    self.assertEqual("duplicates" if duplicates else "clutter",
                                     kwargs["review_scope"])
                    self.assertNotIn("learned_words", kwargs)
                    self.assertNotIn("additional_project_roots", kwargs)
                    self.assertEqual(1 if duplicates else 0, options.call_count)
            picker.assert_not_called()
            choose_folder.assert_not_called()

    def test_change_search_preserves_marks_when_cancelled_then_switches_method(self):
        sound = self.asset("sound.wav")
        name = self.asset("warm.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        learned = {"favorite_count": 1, "words": [{"word": "warm", "count": 1, "total": 1}]}

        def suggest(_root, _cancel, *, words, include_sound_matches, progress_callback):
            paths = [sound] if include_sound_matches else [name]
            return [{"path": path, "filename": os.path.basename(path), "reason": "clue",
                     "folder": "Pack", "groups": ()} for path in paths]

        with mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch.object(favorite_suggestions, "suggest", side_effect=suggest), \
                mock.patch.object(favorite_suggestions, "learn_words", return_value=learned), \
                mock.patch.object(word_picker, "choose_words", return_value=("warm",)), \
                mock.patch.object(favorite_suggestions_dialog, "choose_search_method", return_value="name"), \
                mock.patch.object(favorite_suggestions_dialog, "ask_confirm", side_effect=(False, True)):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root), method="sound",
            )
            self.addCleanup(dialog.close)
            self.wait_until(root, lambda: not dialog.busy and dialog._has_searched)
            dialog.checked.add(sound)
            dialog.change_search_button.invoke()
            self.wait_until(root, lambda: not dialog.busy)
            self.assertEqual("sound", dialog.method)
            self.assertEqual({sound}, dialog.checked)
            self.assertEqual({sound}, {item["path"] for item in dialog.results})
            dialog.change_search_button.invoke()
            self.wait_until(root, lambda: not dialog.busy and dialog.method == "name")
            self.assertEqual({name}, {item["path"] for item in dialog.results})
            self.assertEqual(set(), dialog.checked)

    def test_switching_reviews_with_marked_sounds_before_a_clutter_report(self):
        path = self.asset("sample.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def button(window, text):
            return next(w for w in descendants(window)
                        if isinstance(w, tk.Button) and w.cget("text") == text)

        with (
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
            mock.patch("tab_organize.AudioPreview"),
            mock.patch("tab_organize.sound_match_dialog.after_fingerprinting",
                       side_effect=lambda _owner, _title, _reason, callback: callback()),
        ):
            panel.open_favorite_suggestions()
            favorite = panel._favorite_suggestions
            favorite.results = [{"path": path, "filename": "sample.wav", "reason": "clue",
                                 "folder": self.root, "groups": []}]
            favorite._render()
            favorite.tree.selection_set(path)
            favorite.check_selected_clutter()
            self.assertTrue(panel.review_favorite_suggestions_as_clutter(
                [path], self.root, parent=favorite.window, archive_paths=[path],
            ))
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            button(review, "Close").invoke()
            self.assertFalse(panel._bloat_report_available)
            self.assertIn(path, favorite.clutter_checked)
            self.assertIn(path, panel._bloat_archive_queue)

            self.assertFalse(hasattr(favorite, "clutter_switch_button"))
            panel.open_bloat_hub(parent=favorite.window)
            hub = panel._bloat_hub
            root.update()
            self.assertIs(favorite.window, hub._dialog_owner)
            self.assertEqual("" if os.name == "nt" else str(favorite.window), str(hub.transient()))
            self.assertEqual("Check clutter", hub.title())
            self.assertTrue(button(hub, "Review marked sounds…").winfo_ismapped())
            button(hub, "Review marked sounds…").invoke()
            root.update()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            if os.name == "nt":
                self.assertIsNone(review.grab_current())
                for owner in (root, hub, favorite.window):
                    self.assertTrue(owner.attributes("-disabled"))
                self.assertEqual("", review.transient())
            else:
                self.assertEqual(review, review.grab_current())
                self.assertEqual(str(hub), str(review.transient()))
            self.assertTrue(favorite._clutter_review_open)
            self.assertIn(path, panel._bloat_archive_queue)

            review_buttons = [
                widget.cget("text") for widget in descendants(review)
                if isinstance(widget, tk.Button)
            ]
            self.assertNotIn("Switch to Favorites…", review_buttons)
            button(review, "Close").invoke()
            root.update()
            self.assertFalse(review.winfo_exists())
            if os.name == "nt":
                for owner in (root, hub, favorite.window):
                    self.assertFalse(owner.attributes("-disabled"))
            self.assertFalse(favorite._clutter_review_open)
            self.assertTrue(favorite.window.winfo_exists())
            self.assertIn(path, favorite.clutter_checked)
            self.assertIn(path, panel._bloat_archive_queue)

    def test_mixed_choices_survive_pages_and_go_to_one_combined_preview(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        paths = [os.path.join(self.root, f"sample-{index:03}.wav") for index in range(101)]
        rows = [{"path": path, "filename": os.path.basename(path), "reason": "clue",
                 "folder": self.root, "groups": []} for path in paths]

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
            mock.patch("favorite_suggestions_dialog.ask_confirm", return_value=True),
            mock.patch("favorite_suggestions_dialog.gui_theme.claim_library_job", return_value=mock.Mock()),
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch.object(favorite_suggestions, "add_favorites", return_value=1) as add,
            mock.patch.object(favorite_suggestions, "undo_last_batch", return_value=1),
            mock.patch.object(panel, "review_favorite_suggestions_as_clutter", return_value=True) as handoff,
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(panel, panel.library_dir_var)
            dialog.results = rows
            dialog._render()
            dialog.tree.selection_set(paths[0])
            dialog.check_selected()
            dialog.tree.selection_set(paths[1])
            dialog.check_selected()
            dialog.check_selected_clutter()
            self.assertNotIn(paths[1], dialog.checked)
            self.assertIn(paths[1], dialog.clutter_checked)
            dialog.next.invoke()
            dialog.tree.selection_set(paths[100])
            dialog.check_selected_clutter()
            dialog.add_button.invoke()
            add.assert_not_called()
            self.assertEqual((paths[0],), handoff.call_args.kwargs["favorite_paths"])
            self.assertEqual({paths[1], paths[100]}, set(handoff.call_args.args[0]))
            self.assertEqual({paths[1], paths[100]}, handoff.call_args.kwargs["archive_paths"])
            self.assertTrue(handoff.call_args.kwargs["start_archive"])
            handoff.call_args.kwargs["on_favorited"]((paths[0],))
            self.assertFalse(dialog.checked)
            panel._bloat_archive_queue = {paths[100]: {}}
            handoff.call_args.kwargs["on_archived"]((paths[1],))
            handoff.call_args.kwargs["on_close"]()
            self.assertEqual({paths[100]}, dialog.clutter_checked)
            self.assertTrue(any(item["path"] == paths[100] for item in dialog.results))
            dialog.close()

    def test_workspace_switch_preserves_favorite_and_clutter_choices(self):
        favorite_path = self.asset("favorite-review.wav")
        clutter_path = self.asset("clutter-review.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        stat = os.stat(clutter_path)
        candidate = {"path": clutter_path, "reason": "review", "size": stat.st_size,
                     "modified_ns": stat.st_mtime_ns}
        panel._bloat_review_scope = "collection"
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_archive_queue = {clutter_path: candidate}
        panel._bloat_report_available = True
        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root), \
                mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch("tab_organize.AudioPreview"):
            panel.open_favorite_suggestions()
            favorite = panel._favorite_suggestions
            favorite.results = [{"path": favorite_path, "filename": "favorite-review.wav",
                                 "reason": "suggested", "folder": self.root, "groups": []}]
            favorite.checked.add(favorite_path)
            favorite._render()
            self.assertEqual(["Folder…", "Duplicates…"],
                             [button.cget("text") for button in favorite.workspace_buttons])
            next(button for button in favorite.workspace_buttons
                 if button.cget("text") == "Folder…").invoke()
            root.update()
            self.assertEqual("withdrawn", favorite.window.state())
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review a folder")
            if os.name == "nt":
                self.assertTrue(root.attributes("-disabled"))
                self.assertTrue(favorite.window.attributes("-disabled"))
            stack = [review]
            while stack:
                widget = stack.pop()
                if isinstance(widget, tk.Button) and widget.cget("text") == "Favorites…":
                    widget.invoke()
                    break
                stack.extend(widget.winfo_children())
            else:
                self.fail("Favorites switch not found")
            root.update()
            self.assertFalse(review.winfo_exists())
            self.assertNotEqual("withdrawn", favorite.window.state())
            if os.name == "nt":
                self.assertFalse(root.attributes("-disabled"))
                self.assertFalse(favorite.window.attributes("-disabled"))
            self.assertEqual({favorite_path}, favorite.checked)
            self.assertEqual({clutter_path}, set(panel._bloat_archive_queue))

    def test_favorite_save_updates_inactive_clutter_and_protects_duplicate_comparison(self):
        favorite_path = self.asset("favorite-review.wav")
        other_path = self.asset("similar-review.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        clutter = {"path": favorite_path}
        panel._bloat_review_candidates = (clutter,)
        panel._bloat_archive_queue = {favorite_path: clutter}
        panel._activate_bloat_workspace_scope("duplicates")
        pair = tuple({"path": path, "similar_group": "group", "evidence": "possible"}
                     for path in (favorite_path, other_path))
        panel._bloat_review_candidates = pair
        panel._bloat_archive_queue = {favorite_path: pair[0]}
        panel._record_bloat_favorites([favorite_path])
        self.assertNotIn(favorite_path, panel._bloat_archive_queue)
        self.assertEqual(2, len(panel._bloat_review_candidates))
        self.assertIn("favorite", panel._bloat_review_candidates[0]["tags"])
        self.assertFalse(panel._bloat_workspace_states["clutter"]["_bloat_review_candidates"])
        self.assertFalse(panel._bloat_workspace_states["clutter"]["_bloat_archive_queue"])

    def test_workspace_stopped_first_check_returns_to_favorites(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)

        def start(*, on_started):
            panel._bloat_report_queue = queue.Queue()
            panel._bloat_report_scope = "clutter"
            on_started()

        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root), \
                mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch.object(panel, "open_bloat_report_when_ready", side_effect=start):
            panel.open_favorite_suggestions()
            favorite = panel._favorite_suggestions
            favorite.checked.add("unfinished.wav")
            panel.open_review_workspace_scope("clutter", favorite)
            self.assertEqual("withdrawn", favorite.window.state())
            panel._bloat_report_queue.put(("result", None, sorter_engine.BloatAnalysisCancelled()))
            panel._finish_bloat_report()
            root.update()
            self.assertNotEqual("withdrawn", favorite.window.state())
            self.assertEqual({"unfinished.wav"}, favorite.checked)
            self.assertIn("stopped", favorite.status.get().lower())

    def test_resuming_favorites_updates_available_folder_shortcut(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root), \
                mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"):
            panel.open_favorite_suggestions()
            favorite = panel._favorite_suggestions
            self.assertEqual(["Duplicates…"],
                             [button.cget("text") for button in favorite.workspace_buttons])
            favorite.window.withdraw()
            panel._bloat_workspace_states["collection"] = {
                "_bloat_review_candidates": ({"path": "folder.wav"},),
            }
            panel.open_favorite_suggestions()
            self.assertEqual(["Folder…", "Duplicates…"],
                             [button.cget("text") for button in favorite.workspace_buttons])
            panel._bloat_workspace_states["collection"]["_bloat_review_candidates"] = ()
            favorite.workspace_buttons[0].invoke()
            self.assertIn("No folder review", favorite.status.get())
            self.assertNotEqual("withdrawn", favorite.window.state())
            panel.open_favorite_suggestions()
            self.assertEqual(["Duplicates…"],
                             [button.cget("text") for button in favorite.workspace_buttons])

    def test_delayed_favorites_switch_allows_closing_current_review(self):
        path = self.asset("review.wav")
        stat = os.stat(path)
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = ({"path": path, "reason": "review",
                                           "size": stat.st_size, "modified_ns": stat.st_mtime_ns},)
        pending = []
        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root), \
                mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"), \
                mock.patch("tab_organize.AudioPreview"), \
                mock.patch("tab_organize.sound_match_dialog.after_fingerprinting",
                           side_effect=lambda _owner, _title, _reason, action: pending.append(action)):
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            stack, switch, close = [review], None, None
            while stack:
                widget = stack.pop()
                if isinstance(widget, tk.Button) and widget.cget("text") == "Favorites…":
                    switch = widget
                if isinstance(widget, tk.Button) and widget.cget("text") == "Close":
                    close = widget
                stack.extend(widget.winfo_children())
            self.assertIsNotNone(switch)
            switch.invoke()
            self.assertEqual(1, len(pending))
            self.assertIsNotNone(close)
            close.invoke()
            root.update()
            self.assertFalse(review.winfo_exists())
            pending[0]()
            self.assertTrue(panel._favorite_suggestions.window.winfo_exists())

    def test_marking_and_background_refresh_keep_scroll_position(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        paths = [os.path.join(self.root, f"sample-{index:03}.wav") for index in range(130)]
        rows = [{"path": path, "filename": os.path.basename(path), "reason": "clue",
                 "folder": self.root, "groups": []} for path in paths]
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = rows
            dialog._render()
            root.update()
            tree = dialog.tree
            tree.focus(paths[0])
            tree.selection_set(paths[60], paths[61])
            tree.yview_moveto(0.55)
            root.update()
            position = tree.yview()[0]
            self.assertGreater(position, 0.4)
            x, y, width, height = tree.bbox(paths[60], "checked")
            tree.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
            root.update()
            self.assertAlmostEqual(position, tree.yview()[0], delta=0.015)
            self.assertIn(paths[60], dialog.checked)
            for action in (dialog.check_selected_clutter, dialog.check_selected,
                           lambda: dialog._durations_ready({})):
                action()
                root.update()
                self.assertAlmostEqual(position, tree.yview()[0], delta=0.015)
                self.assertEqual({paths[60], paths[61]}, set(tree.selection()))
            self.assertEqual({paths[60], paths[61]}, dialog.checked)
            self.assertFalse(dialog.clutter_checked)
            dialog.next.invoke()
            root.update()
            self.assertEqual(0, tree.yview()[0])
            self.assertEqual({paths[60], paths[61]}, dialog.checked)
            dialog.close()

    def test_choice_changes_stay_consistent_between_open_reviews(self):
        sound = self.asset("shared.wav")
        stat = os.stat(sound)
        candidate = {"path": sound, "reason": "exact duplicate", "size": stat.st_size,
                     "modified_ns": stat.st_mtime_ns, "decision": None}
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_candidate_paths = (sound,)
        panel._bloat_archive_queue = {sound: candidate}
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
            mock.patch("tab_organize.AudioPreview"),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(panel, panel.library_dir_var)
            panel._favorite_suggestions = dialog
            dialog.results = [{"path": sound, "filename": "shared.wav", "reason": "clue",
                               "folder": self.root, "groups": []}]
            dialog._render()
            dialog.tree.selection_set(sound)
            dialog.check_selected()
            self.assertEqual({sound}, set(panel._bloat_favorite_queue))
            self.assertNotIn(sound, panel._bloat_archive_queue)
            self.assertNotIn(sound, panel._bloat_candidate_paths)
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            root.update()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            widgets = list(descendants(review))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            tree.selection_set("0")
            self.invoke_review_sound_action(tree, "Mark for quarantine")
            self.assertEqual(set(), dialog.checked)
            self.assertEqual({sound}, dialog.clutter_checked)
            self.assertEqual({sound}, set(panel._bloat_archive_queue))
            self.assertEqual({}, panel._bloat_favorite_queue)
            next(w for w in widgets if isinstance(w, tk.Button)
                 and w.cget("text") == "Close").invoke()
            dialog.tree.selection_set(sound)
            dialog.check_selected()
            self.assertEqual({sound}, dialog.checked)
            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertEqual({sound}, set(panel._bloat_favorite_queue))
            dialog.close()

    def test_clutter_review_shows_one_group_at_a_time_including_live_types(self):
        sounds = [self.asset(f"{name}.wav") for name in ("dupe", "worded", "kick")]
        candidates = tuple(
            {"path": path, "reason": "clue", "size": os.stat(path).st_size,
             "modified_ns": os.stat(path).st_mtime_ns, "decision": None, **extra}
            for path, extra in zip(sounds, (
                {"similar_group": "Similar group 10: dupe.wav"},
                {"learned_words": ["junk"], "similar_group": "Similar group 2: worded.wav"},
                {"similar_group": "Similar group 1: kick.wav"},
            ))
        )
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = candidates
        panel._bloat_candidate_paths = ()
        with (
            mock.patch("tab_organize.AudioPreview"),
            mock.patch("tab_organize.sorter_engine.live_sound_types", return_value={sounds[2]: "Kicks"}),
        ):
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            widgets, pending = [], [review]
            while pending:
                widget = pending.pop()
                widgets.append(widget)
                pending.extend(widget.winfo_children())
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            box = next(w for w in widgets if isinstance(w, ttk.Combobox)
                       and w.get().startswith("All sounds"))
            self.wait_until(root, lambda: any("Live type" in value for value in box["values"]))
            self.assertEqual(
                ("All sounds (3)", "Similar group 1: kick.wav (1)",
                 "Similar group 2: worded.wav (1)", "Similar group 10: dupe.wav (1)",
                 "Your words (1)", "Other (2)", "Live type: Kicks (1)"),
                tuple(box["values"]),
            )
            previous_group = next(
                w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Previous group"
            )
            next_group = next(
                w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Next group"
            )
            group_position = next(
                w for w in widgets if isinstance(w, tk.Label) and w.cget("text") == "3 similar groups"
            )
            review.geometry("640x400")
            root.update()
            self.assertEqual("disabled", previous_group.cget("state"))
            self.assertEqual("normal", next_group.cget("state"))
            for button in (previous_group, next_group):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(
                    button.winfo_rootx() + button.winfo_width(),
                    review.winfo_rootx() + review.winfo_width(),
                )

            next_group.invoke()
            root.update()
            self.assertTrue(box.get().startswith("Similar group 1:"))
            self.assertEqual("Group 1 of 3", group_position.cget("text"))
            next_group.invoke()
            root.update()
            self.assertTrue(box.get().startswith("Similar group 2:"))
            self.assertEqual("Group 2 of 3", group_position.cget("text"))
            review.focus_force()
            review.event_generate("<Alt-Left>", when="tail")
            root.update()
            self.assertTrue(box.get().startswith("Similar group 1:"))
            self.assertEqual("Group 1 of 3", group_position.cget("text"))

            def shown():
                return [tree.set(item, "path") for item in tree.get_children()]

            for choice, expected in (("Live type: Kicks (1)", [sounds[2]]), ("Your words (1)", [sounds[1]]),
                                     ("All sounds (3)", sounds)):
                box.set(choice)
                box.event_generate("<<ComboboxSelected>>")
                root.update()
                self.assertEqual(sorted(expected), sorted(shown()))
            next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Close").invoke()

    def test_clutter_review_navigates_hundreds_of_groups_without_dropdown_scrolling(self):
        sound = self.asset("sample.wav")
        stat = os.stat(sound)
        candidates = tuple(
            {
                "path": sound, "reason": "similar", "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns, "decision": None,
                "similar_group": f"Similar group {index}: sample.wav",
            }
            for index in range(1, 601)
        )
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = candidates
        panel._bloat_candidate_paths = ()
        with (
            mock.patch("tab_organize.AudioPreview"),
            mock.patch("tab_organize.DurationCheck.start"),
            mock.patch("tab_organize.gui_theme.start_background_job", return_value=None),
        ):
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            review.geometry("640x400")
            root.update()
            widgets, pending = [], [review]
            while pending:
                widget = pending.pop()
                widgets.append(widget)
                pending.extend(widget.winfo_children())
            box = next(w for w in widgets if isinstance(w, ttk.Combobox)
                       and w.get().startswith("All sounds"))
            position = next(
                w for w in widgets if isinstance(w, tk.Label) and w.cget("text") == "600 similar groups"
            )
            previous = next(
                w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Previous group"
            )
            following = next(
                w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Next group"
            )
            self.assertEqual(602, len(box["values"]))
            self.assertEqual("disabled", previous.cget("state"))
            self.assertEqual("normal", following.cget("state"))
            following.invoke()
            root.update()
            self.assertTrue(box.get().startswith("Similar group 1:"))
            self.assertEqual("Group 1 of 600", position.cget("text"))
            following.invoke()
            root.update()
            self.assertTrue(box.get().startswith("Similar group 2:"))
            self.assertEqual("Group 2 of 600", position.cget("text"))
            previous.invoke()
            root.update()
            self.assertTrue(box.get().startswith("Similar group 1:"))
            self.assertEqual("Group 1 of 600", position.cget("text"))
            next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "Close").invoke()

    def test_finished_choices_continue_at_the_next_sound_in_the_same_group(self):
        sounds = [self.asset(f"{name}.wav") for name in ("a", "b", "c")]
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(panel, panel.library_dir_var)
            self.addCleanup(dialog.close)
            dialog.results = [{"path": path, "filename": os.path.basename(path), "reason": "clue",
                               "folder": self.root, "groups": ("Live type: Kicks",)} for path in sounds]
            dialog._update_groups()
            dialog.group.set("Live type: Kicks (3)")
            dialog._render()
            dialog._remove_archived([sounds[1]])
            self.assertEqual("Live type: Kicks (2)", dialog.group.get())
            self.assertEqual((sounds[2],), dialog.tree.selection())
            self.assertIn("Next: c.wav.", dialog.status.get())
            dialog._remove_archived([sounds[2]])
            self.assertEqual((sounds[0],), dialog.tree.selection(), "the last sound continues upward")

    def test_name_search_opens_with_suggested_words_and_only_one_main_control(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        learned = {"favorite_count": 5, "words": [{"word": "warm", "count": 4, "total": 2}]}
        with (mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
              mock.patch("favorite_suggestions_dialog.AudioPreview"),
              mock.patch.object(favorite_suggestions, "learn_words", return_value=learned),
              mock.patch.object(word_picker, "choose_words", return_value=None) as picker):
            favorite_suggestions_dialog.FavoriteSuggestionsDialog.chosen_words = ()
            self.addCleanup(setattr, favorite_suggestions_dialog.FavoriteSuggestionsDialog, "chosen_words", ())
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(panel, panel.library_dir_var)
            self.addCleanup(dialog.close)
            self.assertEqual("Search options…", dialog.change_search_button.cget("text"))
            dialog.choose_words()
            self.wait_until(root, lambda: not dialog.busy)
            self.assertEqual(("warm",), picker.call_args.args[4])
            self.assertEqual((), dialog.words)
            self.assertEqual("Search", picker.call_args.kwargs["use_label"])

    def wait_until(self, root, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_name_match_setting_returns_to_previous_search_on_cancel_or_failure(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        favorite_suggestions_dialog.FavoriteSuggestionsDialog.chosen_words = ()
        with mock.patch("favorite_suggestions_dialog.AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            self.addCleanup(dialog.close)
            self.wait_until(root, lambda: not dialog.busy)
            previous = list(dialog.results)
            for error in (favorite_suggestions.ScanCancelled(), OSError("read failed")):
                with mock.patch.object(favorite_suggestions, "suggest", side_effect=error), \
                        mock.patch.object(favorite_suggestions_dialog.messagebox, "showerror"):
                    dialog._apply_words(("warm",))
                    self.wait_until(root, lambda: not dialog.busy)
                self.assertEqual((), dialog.words)
                self.assertEqual(previous, dialog.results)
            with mock.patch.object(gui_theme, "start_background_job", return_value=None):
                dialog._apply_words(("warm",))
            self.assertEqual((), dialog.words)

    def test_find_sounds_like_this_adds_unmarked_rows_to_favorites_suggestions(self):
        example = self.asset("Pack/cello.wav")
        listed = self.asset("Pack/harp.wav")
        alike = self.asset("Other/cello take.wav")
        kept = self.asset("Other/cello keeper.wav")
        later = self.asset("Other/cello later.wav")
        missing = os.path.join(self.root, "Other", "gone.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = ttk.Frame(root)
        searched = []

        def similar(path, library_root, *, limit):
            searched.append((path, library_root))
            if len(searched) > 1:
                return [{"path": later, "similarity": 0.9}]
            return [{"path": listed, "similarity": 0.95}, {"path": alike, "similarity": 0.91},
                    {"path": kept, "similarity": 0.9}, {"path": missing, "similarity": 0.9}]

        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("sound_match_dialog.listening_ready", return_value=True),
            mock.patch("sound_match.similar", side_effect=similar),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                panel, tk.StringVar(root, value=self.root),
            )
            dialog.window.geometry("640x440")
            dialog.results = [
                {"path": path, "filename": os.path.basename(path), "reason": "clue",
                 "folder": "Pack", "groups": ("Words from your Favorites",)}
                for path in (example, listed)
            ]
            dialog.checked.add(listed)
            dialog._update_groups()
            dialog._render()
            dialog.filter_text.set("cello")
            self.wait_until(root, lambda: len(dialog.tree.get_children()) == 1)
            dialog.tree.selection_set(example)
            root.update()
            dialog.alike_button.invoke()
            self.assertTrue(dialog.busy)
            self.assertIn("Finding sounds like cello.wav", dialog.status.get())
            self.wait_until(root, lambda: not dialog.busy)

            self.assertEqual([(example, self.root)], searched)
            rows = {item["path"]: item for item in dialog.results}
            self.assertEqual({example, listed, alike, kept}, set(rows))
            self.assertEqual("Sounds like cello.wav (91%)", rows[alike]["reason"])
            self.assertEqual(("Sounds alike",), rows[alike]["groups"])
            self.assertEqual({listed}, dialog.checked)
            self.assertEqual(set(), dialog.clutter_checked)
            self.assertTrue(dialog.group.get().startswith("Sounds alike"))
            self.assertEqual("", dialog.filter_text.get())
            self.assertEqual({alike, kept}, set(dialog.tree.get_children()))
            self.assertEqual((), dialog.tree.selection())
            self.assertEqual(example, dialog.original_preview.waveform._path)
            self.assertTrue(dialog.original_preview.winfo_ismapped())
            self.assertIn("Nothing is marked", dialog.status.get())
            self.assertGreaterEqual(dialog.tree.winfo_height(), 70)
            for geometry in ("640x440", "900x600"):
                dialog.window.geometry(geometry)
                root.update()
                original_canvas = dialog.original_preview.waveform.canvas
                selected_canvas = dialog.waveform.canvas
                self.assertEqual((original_canvas.winfo_width(), original_canvas.winfo_height(),
                                  original_canvas.winfo_rootx()),
                                 (selected_canvas.winfo_width(), selected_canvas.winfo_height(),
                                  selected_canvas.winfo_rootx()))
            dialog.original_preview.play_button.invoke()
            dialog.preview.play.assert_called_with(example)
            dialog.checked.add(kept)
            dialog.tree.selection_set(alike)
            root.update()
            self.assertEqual(alike, dialog.waveform._path)
            self.assertEqual(example, dialog.original_preview.waveform._path)
            dialog.preview.play.assert_called_with(alike, allow_default_player=False)
            root.update()
            dialog.alike_button.invoke()
            self.wait_until(root, lambda: not dialog.busy)

        # A new search replaces the previous search's unmarked matches; marked ones stay.
        self.assertEqual({example, listed, alike, kept, later}, {item["path"] for item in dialog.results})
        root.update()
        self.assertTrue(dialog.show_all_button.winfo_ismapped())
        dialog.show_all_button.invoke()
        root.update()
        self.assertEqual({example, listed, kept}, set(dialog.tree.get_children()))
        self.assertEqual({example, listed, kept}, {item["path"] for item in dialog.results})
        self.assertIn("Cleared 2 sound-alike match", dialog.status.get())
        self.assertIn("1 marked sound-alike match", dialog.status.get())
        self.assertFalse(dialog.original_preview.winfo_ismapped())
        self.assertFalse(dialog.show_all_button.winfo_ismapped())
        dialog.close()

    def test_find_sounds_like_this_adds_review_only_rows_to_clutter_review(self):
        example = self.asset("Pack/noise.wav")
        alike = self.asset("Other/noise copy.wav")
        stat = os.stat(example)
        candidate = {"path": example, "reason": "exact duplicate", "size": stat.st_size,
                     "modified_ns": stat.st_mtime_ns, "decision": None}
        other_path = self.asset("Pack/other.wav")
        marked = self.asset("Other/noise keeper.wav")
        other = dict(candidate, path=other_path, reason="exact duplicate")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = (candidate, other)
        panel._bloat_candidate_paths = (example,)
        panel._bloat_archive_queue = {}

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        with (
            mock.patch("tab_organize.AudioPreview") as preview_type,
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("sound_match_dialog.listening_ready", return_value=True),
            mock.patch("sound_match.similar", return_value=[
                {"path": example, "similarity": 1.0}, {"path": alike, "similarity": 0.88},
                {"path": marked, "similarity": 0.86},
            ]),
        ):
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            review.geometry("640x400")
            root.update()
            widgets = list(descendants(review))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            alike_button = next(w for w in widgets if isinstance(w, tk.Button)
                                and w.cget("text") == "Find similar…")
            tree.selection_set(next(item_id for item_id in tree.get_children()
                                    if tree.set(item_id, "path") == example))
            root.update()
            alike_button.invoke()
            self.assertEqual("disabled", str(alike_button.cget("state")))
            self.wait_until(root, lambda: len(panel._bloat_review_candidates) == 4)
            root.update()
            self.assertEqual("disabled", str(alike_button.cget("state")))
            added = panel._bloat_review_candidates[2]
            self.assertEqual(alike, added["path"])
            self.assertTrue(added["sound_alike"])
            self.assertEqual("Sounds like noise.wav (88%)", added["reason"])
            self.assertEqual(stat.st_size, added["size"])
            self.assertEqual({}, panel._bloat_archive_queue)
            self.assertEqual((example,), panel._bloat_candidate_paths)
            shown = {tree.set(item_id, "path"): item_id for item_id in tree.get_children()}
            self.assertEqual({alike, marked}, set(shown))
            self.assertEqual("Sounds alike", tree.set(shown[alike], "category"))
            self.assertEqual("[ ]", tree.set(shown[alike], "checked"))
            self.assertEqual((), tree.selection())
            original = next(w for w in descendants(review)
                            if isinstance(w, waveform_preview.OriginalSoundPreview))
            self.assertTrue(original.winfo_ismapped())
            self.assertEqual(example, original.waveform._path)
            self.assertGreaterEqual(tree.winfo_height(), 70)
            selected_canvas = next(w for w in descendants(review)
                                   if isinstance(w, tk.Canvas) and w is not original.waveform.canvas)
            duration_button = next(w for w in descendants(review) if isinstance(w, tk.Button)
                                   and str(w.cget("text")) in ("Stop check", "Check lengths"))
            duration_label = next(w for w in duration_button.master.winfo_children()
                                  if isinstance(w, tk.Label))
            for geometry in ("640x400", "1040x560"):
                review.geometry(geometry)
                for text in ("Lengths 1/100…", "Lengths unavailable: 100.",
                             "Length check failed: This sound could not be read completely."):
                    review.setvar(duration_label.cget("textvariable"), text)
                    root.update()
                    canvas = original.waveform.canvas
                    self.assertEqual((canvas.winfo_width(), canvas.winfo_height(), canvas.winfo_rootx()),
                                     (selected_canvas.winfo_width(), selected_canvas.winfo_height(),
                                      selected_canvas.winfo_rootx()),
                                     f"Original {original.winfo_height()}/{original.winfo_reqheight()}, "
                                     f"header {original.label.master.winfo_height()}/"
                                     f"{original.label.master.winfo_reqheight()}, "
                                     f"table {tree.winfo_height()}/{tree.winfo_reqheight()}, "
                                     f"window {review.winfo_height()}/{review.winfo_reqheight()}, "
                                     f"minimum {review.minsize()}")
                    self.assertGreaterEqual(duration_label.winfo_width(), duration_label.winfo_reqwidth())
                    self.assertGreaterEqual(duration_label.winfo_height(), duration_label.winfo_reqheight())
                    self.assertGreaterEqual(duration_button.winfo_width(), duration_button.winfo_reqwidth())
            review.geometry("640x400")
            root.update()
            status = next(w for w in widgets if isinstance(w, tk.Label) and w.cget("textvariable")
                          and "Nothing is marked" in review.getvar(w.cget("textvariable")))
            self.assertIn("Nothing is marked", review.getvar(status.cget("textvariable")))
            preview_type.return_value.play.return_value = False
            original.play_button.invoke()
            preview_type.return_value.play.assert_called_with(example)
            original_preview = next(w for w in widgets if isinstance(w, tk.Button)
                                    and w.cget("text") == f"{gui_theme.STOP_SYMBOL} Stop")
            self.assertEqual("normal", str(original_preview.cget("state")))
            tree.selection_set(shown[alike])
            root.update()
            preview_type.return_value.play.assert_called_with(alike, allow_default_player=False)
            self.assertEqual(example, original.waveform._path)
            show_all = next(w for w in descendants(review) if isinstance(w, tk.Button)
                            and w.cget("text") == "Show all sounds")
            self.assertTrue(show_all.winfo_ismapped())
            panel._bloat_archive_queue[marked] = panel._bloat_review_candidates[3]
            show_all.invoke()
            root.update()
            self.assertEqual({example, other_path, marked},
                             {tree.set(item_id, "path") for item_id in tree.get_children()})
            self.assertEqual({example, other_path, marked},
                             {item["path"] for item in panel._bloat_review_candidates})
            status_text = review.getvar(status.cget("textvariable"))
            self.assertIn("Cleared 1 sound-alike match", status_text)
            self.assertIn("1 marked sound-alike match", status_text)
            self.assertEqual([example], [tree.set(item_id, "path") for item_id in tree.selection()])
            self.assertFalse(show_all.winfo_ismapped())
            self.assertLessEqual(alike_button.winfo_rootx() + alike_button.winfo_width(),
                                 review.winfo_rootx() + review.winfo_width())
            next(w for w in widgets if isinstance(w, tk.Button)
                 and w.cget("text") == "Close").invoke()

    def test_closing_clutter_review_clears_unmarked_sound_alike_matches(self):
        example = self.asset("Pack/noise.wav")
        alike = self.asset("Other/noise copy.wav")
        marked = self.asset("Other/noise keeper.wav")
        stat = os.stat(example)
        candidate = {"path": example, "reason": "exact duplicate", "size": stat.st_size,
                     "modified_ns": stat.st_mtime_ns, "decision": None}
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_candidate_paths = (example,)
        panel._bloat_archive_queue = {}

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def open_review():
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            root.update()
            widgets = list(descendants(review))
            return review, widgets, next(w for w in widgets if isinstance(w, ttk.Treeview))

        def button(widgets, text):
            return next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == text)

        with (
            mock.patch("tab_organize.AudioPreview"),
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("sound_match_dialog.listening_ready", return_value=True),
            mock.patch("sound_match.similar", return_value=[
                {"path": alike, "similarity": 0.88}, {"path": marked, "similarity": 0.86},
            ]),
        ):
            review, widgets, tree = open_review()
            tree.selection_set(tree.get_children()[0])
            root.update()
            button(widgets, "Find similar…").invoke()
            self.wait_until(root, lambda: len(panel._bloat_review_candidates) == 3)
            root.update()
            self.assertTrue(button(widgets, "Show all sounds").winfo_ismapped())
            panel._bloat_archive_queue[marked] = panel._bloat_review_candidates[2]
            button(widgets, "Close").invoke()

            self.assertEqual({example, marked},
                             {item["path"] for item in panel._bloat_review_candidates})
            review, widgets, tree = open_review()
            self.assertEqual({example, marked},
                             {tree.set(item_id, "path") for item_id in tree.get_children()})
            self.assertFalse(button(widgets, "Show all sounds").winfo_ismapped())
            button(widgets, "Close").invoke()

    def test_find_sounds_like_this_works_for_loops_in_both_screens(self):
        loop = self.asset("Samples/Loops/Drums/top 124 bpm.wav")
        shot = self.asset("Pack/clap.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)

        def button_state(button):
            root.update()
            return str(button.cget("state")), button.cget("text")

        ready = ("normal", "Find similar…")
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
            mock.patch("tab_organize.AudioPreview"),
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("sound_match_dialog.find_alike", return_value=True) as find_alike,
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                ttk.Frame(root), tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": path, "filename": os.path.basename(path), "reason": "clue",
                 "folder": "Pack", "groups": ("Words from your Favorites",)}
                for path in (loop, shot)
            ]
            dialog._update_groups()
            dialog._render()
            root.update()
            dialog.tree.selection_set(loop)
            self.assertEqual(ready, button_state(dialog.alike_button))
            dialog.find_sounds_alike()
            self.assertEqual(loop, find_alike.call_args.args[1])
            dialog._set_busy(False)
            dialog.close()

            panel = OrganizeTab(root, None)
            panel.library_dir_var.set(self.root)
            stat = os.stat(loop)
            panel._bloat_review_candidates = tuple(
                {"path": path, "reason": "exact duplicate", "size": stat.st_size,
                 "modified_ns": stat.st_mtime_ns, "decision": None}
                for path in (loop, shot)
            )
            panel._bloat_candidate_paths = (loop, shot)
            panel._bloat_archive_queue = {}
            panel.open_bloat_review()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            root.update()
            pending, widgets = [review], []
            while pending:
                widget = pending.pop()
                widgets.append(widget)
                pending.extend(widget.winfo_children())
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            alike = next(w for w in widgets if isinstance(w, tk.Button)
                         and w.cget("text") == "Find similar…")
            rows = {tree.set(item_id, "path"): item_id for item_id in tree.get_children()}
            tree.selection_set(rows[loop])
            root.update()
            self.assertEqual(ready, button_state(alike))
            tree.selection_set((rows[loop], rows[shot]))
            root.update()
            self.assertEqual(("disabled", "Find similar…"), button_state(alike))
            tree.selection_set(rows[loop])
            root.update()
            alike.invoke()
            self.assertEqual(loop, find_alike.call_args.args[1])
            self.assertEqual(2, find_alike.call_count)
            find_alike.call_args.args[2]([], None)
            root.update()
            next(w for w in widgets if isinstance(w, tk.Button)
                 and w.cget("text") == "Close").invoke()

    def close_ui_root(self, root):
        for callback in root.tk.splitlist(root.tk.call("after", "info")):
            root.tk.call("after", "cancel", callback)
        root.destroy()
        for worker, cancel in getattr(root, "_background_jobs", ()):
            if cancel is not None:
                cancel()
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), "Background work did not stop.")

    def test_suggested_favorite_is_protected_from_bloat_cleanup(self):
        favorite = self.asset("Pack A/cello.wav")
        duplicate = self.asset("Pack B/duplicate.wav")
        self.assertEqual(1, favorite_suggestions.add_favorites(self.root, [favorite]))

        report = sorter_engine.analyze_bloat_candidates(self.root)
        group = report["duplicate_groups"][0]
        self.assertEqual(favorite, group["keep"])
        self.assertEqual({duplicate}, {item["path"] for item in group["candidates"]})

        cold_storage = os.path.join(self.temp.name, "cold-storage")
        plan = sorter_engine.plan_bloat_cleanup(
            [favorite, duplicate], cold_storage, library_root=self.root,
        )
        self.assertEqual([duplicate], [entry["source"] for entry in plan["entries"]])
        self.assertEqual("Protected: favorite", plan["skipped"][0]["reason"])
        self.assertTrue(os.path.isfile(favorite))

    def test_serum_resources_are_not_favorite_suggestions_or_learning_examples(self):
        protected = self.asset(os.path.join("Serum 2 Presets", "Samples", "CelloLoop.wav"))
        protected_favorite = self.asset(os.path.join("Serum 2 Presets", "Tables", "Glass.wav"))
        ordinary = self.asset(os.path.join("Sounds", "CelloLoop.wav"))
        favorite = self.asset(os.path.join("Sounds", "Glass.wav"))
        favorite_suggestions.add_favorites(self.root, [protected_favorite, favorite])
        rows = favorite_suggestions.suggest(self.root, words=("cello",))
        self.assertEqual([ordinary], [row["path"] for row in rows])
        self.assertEqual(1, favorite_suggestions.learn_words(self.root)["favorite_count"])
        self.assertTrue(os.path.isfile(protected))
        self.assertTrue(self.favorite_ids(protected_favorite))

    def test_chosen_words_match_file_names_but_not_folders_or_favorites(self):
        cello = self.asset("Sounds/CelloLoop.wav")
        self.asset("Forest recordings/001.wav")
        favorite = self.asset("Other/Cello long.wav")
        self.asset("Other/brain.wav")
        self.assertEqual(1, favorite_suggestions.add_favorites(self.root, [favorite]))
        self.assertEqual([], favorite_suggestions.suggest(self.root))
        rows = favorite_suggestions.suggest(self.root, words=("Cello", "forest"))
        self.assertEqual([cello], [row["path"] for row in rows])
        self.assertEqual((favorite_suggestions.WORDS_FROM_FAVORITES,), rows[0]["groups"])
        self.assertEqual("Name has cello", rows[0]["reason"])
        self.assertEqual([], self.favorite_ids(cello))

    def test_learn_words_offers_words_shared_by_favorites_without_choosing_them(self):
        favorites = [self.asset(f"Pack/Glass Pluck {index}.wav") for index in range(4)]
        for index in range(30):
            self.asset(f"Pack/Kick {index}.wav")
        self.assertEqual(4, favorite_suggestions.add_favorites(self.root, favorites))
        learned = favorite_suggestions.learn_words(self.root)
        self.assertEqual(4, learned["favorite_count"])
        self.assertEqual({"glass", "pluck"}, {item["word"] for item in learned["words"]})
        event = threading.Event()
        event.set()
        with self.assertRaises(favorite_suggestions.ScanCancelled):
            favorite_suggestions.learn_words(self.root, event)

    def test_choosing_learned_words_rescans_and_cancel_keeps_the_search(self):
        cello = self.asset("cello.wav")
        glass = self.asset("Glass bell.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
            root, tk.StringVar(root, value=self.root),
        )

        def wait():
            deadline = time.monotonic() + 10
            while (dialog.busy or dialog.duration_check.cancel_event is not None) and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(dialog.busy)
            root.update()

        wait()
        self.assertEqual({cello}, {item["path"] for item in dialog.results})
        learned = {"favorite_count": 4, "words": [{"word": "glass", "count": 4, "total": 1}]}
        with mock.patch.object(favorite_suggestions, "learn_words", return_value=learned), \
                mock.patch.object(favorite_suggestions_dialog.word_picker, "choose_words",
                                  return_value=None) as picker:
            dialog.choose_words()
            wait()
        self.assertEqual(learned["words"] + [
            {"word": word, "previously_chosen": True} for word in ("cello", "harp", "forest")
        ], picker.call_args.args[3])
        self.assertEqual(("cello", "harp", "forest"), picker.call_args.args[4])
        self.assertEqual("in Favorites", picker.call_args.kwargs["example_label"])
        self.assertEqual("Search", picker.call_args.kwargs["use_label"])
        self.assertEqual("Search words unchanged.", dialog.status.get())
        self.assertEqual({cello}, {item["path"] for item in dialog.results})
        with mock.patch.object(favorite_suggestions, "learn_words", return_value=learned), \
                mock.patch.object(favorite_suggestions_dialog.word_picker, "choose_words",
                                  return_value=("glass",)):
            dialog.choose_words()
            wait()
        self.assertEqual({glass}, {item["path"] for item in dialog.results})
        self.assertEqual(("glass",), favorite_suggestions_dialog.FavoriteSuggestionsDialog.chosen_words)
        dialog.checked.add(glass)
        with mock.patch.object(favorite_suggestions, "learn_words", return_value=learned), \
                mock.patch.object(favorite_suggestions_dialog.word_picker, "choose_words",
                                  return_value=("cello",)), \
                mock.patch.object(favorite_suggestions_dialog, "ask_confirm", return_value=False) as confirm:
            dialog.choose_words()
            wait()
        self.assertIn("clears your marked sounds", confirm.call_args.args[2])
        self.assertEqual(("glass",), dialog.words)
        self.assertEqual({glass}, dialog.checked)
        self.assertEqual({glass}, {item["path"] for item in dialog.results})
        dialog.close()

    def test_sounds_like_your_favorites_adds_and_merges_fingerprint_matches(self):
        favorite = self.asset("Pack/Bass wub.wav")
        foley = self.asset("Pack/foley.wav")
        alike = self.asset("Pack/001.wav")
        self.assertEqual(1, favorite_suggestions.add_favorites(self.root, [favorite]))
        matches = {foley: (favorite, 0.9), alike: (favorite, 0.87), favorite: (favorite, 1.0),
                   os.path.join(self.root, "not indexed.wav"): (favorite, 0.95)}
        progress = []
        with mock.patch.object(sound_match, "fingerprints_exist", return_value=True), \
                mock.patch.object(sound_match, "alike_many", return_value=matches) as alike_many:
            rows = {row["path"]: row for row in favorite_suggestions.suggest(
                self.root, words=("foley",), progress_callback=progress.append)}
        self.assertEqual([favorite], alike_many.call_args.args[0])
        self.assertEqual(sound_match.FAVORITE_ALIKE_THRESHOLD, alike_many.call_args.kwargs["threshold"])
        self.assertEqual({foley, alike}, set(rows))
        self.assertEqual((favorite_suggestions.WORDS_FROM_FAVORITES, favorite_suggestions.SOUNDS_LIKE_FAVORITES),
                         rows[foley]["groups"])
        self.assertEqual("Name has foley, sounds like Bass wub.wav (90%)", rows[foley]["reason"])
        self.assertEqual((favorite_suggestions.SOUNDS_LIKE_FAVORITES,), rows[alike]["groups"])
        self.assertEqual("Sounds like Bass wub.wav (87%)", rows[alike]["reason"])
        self.assertEqual("Comparing fingerprints with your Favorites", progress[-1].phase)
        self.assertEqual([], self.favorite_ids(alike))

        event = threading.Event()
        with mock.patch.object(sound_match, "fingerprints_exist", return_value=True), \
                mock.patch.object(sound_match, "alike_many", side_effect=sound_match.Cancelled()):
            with self.assertRaises(favorite_suggestions.ScanCancelled):
                favorite_suggestions.suggest(self.root, cancel_event=event)

    def test_search_can_be_cancelled(self):
        self.asset("cello.wav")
        event = threading.Event()
        event.set()
        with self.assertRaises(favorite_suggestions.ScanCancelled):
            favorite_suggestions.suggest(self.root, cancel_event=event)

    def test_search_reports_real_progress(self):
        sound = self.asset("cello.wav")
        self.asset("other.wav")
        progress = []
        with mock.patch.object(
            sorter_engine, "list_indexed_assets", wraps=sorter_engine.list_indexed_assets,
        ) as indexed:
            results = favorite_suggestions.suggest(self.root, words=("cello",), progress_callback=progress.append)
        self.assertEqual(dict(library_root=self.root, limit=-1, paths_only=True), indexed.call_args_list[0].kwargs)
        self.assertEqual([sound], [result["path"] for result in results])
        self.assertEqual([(0, 2), (2, 2)], [(item.completed, item.total) for item in progress])

    def test_cancel_during_index_loading_stops_before_classification(self):
        sound = self.asset("cello.wav")
        event = threading.Event()

        def load(**_kwargs):
            event.set()
            return [sound]

        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=load):
            with self.assertRaises(favorite_suggestions.ScanCancelled):
                favorite_suggestions.suggest(self.root, cancel_event=event)

    def test_favorite_controls_fit_minimum_window_at_multiple_scales(self):
        for scale in (1.0, 1.5, 2.0):
            with self.subTest(scale=scale):
                try:
                    root = tk.Tk()
                except tk.TclError as error:
                    self.skipTest(f"Tk display unavailable: {error}")
                original_scale = float(root.tk.call("tk", "scaling"))
                try:
                    root.tk.call("tk", "scaling", scale)
                    root.open_bloat_hub = mock.Mock()
                    root.open_review_workspace_scope = mock.Mock()
                    root._bloat_review_scope = "collection"
                    root._bloat_review_candidates = ({"path": "example.wav"},)
                    with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"):
                        dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                            root, tk.StringVar(root, value=self.root),
                        )
                    dialog.window.geometry("640x440")
                    root.update()
                    hint = dialog.intro
                    self.assertTrue(hint.winfo_ismapped())
                    self.assertGreaterEqual(hint.winfo_height(), hint.winfo_reqheight())
                    self.assertTrue(dialog.waveform.canvas.winfo_ismapped())
                    self.assertGreaterEqual(dialog.waveform.canvas.winfo_height(), 30)
                    self.assertGreater(dialog.tree.winfo_height(), 30)
                    self.assertTrue(dialog.filter_entry.winfo_ismapped())
                    self.assertGreater(dialog.filter_entry.winfo_width(), 60)
                    count_label = next(
                        widget for widget in dialog.filter_entry.master.winfo_children()
                        if isinstance(widget, tk.Label) and str(widget.cget("textvariable")) == str(dialog.count)
                    )
                    self.assertGreaterEqual(count_label.winfo_width(), count_label.winfo_reqwidth())
                    dialog._set_busy(True)
                    self.assertEqual("disabled", dialog.refresh_button.cget("state"))
                    dialog._set_busy(False)
                    self.assertEqual("normal", dialog.refresh_button.cget("state"))
                    self.assertFalse(hasattr(dialog, "more_menu"))
                    self.assertIs(dialog.refresh_button.master, dialog.change_search_button.master)
                    self.assertIs(dialog.alike_button.master, dialog.play_button.master)
                    self.assertFalse(any(
                        isinstance(widget, tk.Button) and widget.cget("text") == "Skip"
                        for widget in dialog.footer.winfo_children()
                    ))
                    for button in (dialog.change_search_button,
                                   dialog.refresh_button, dialog.alike_button,
                                   dialog.play_button, dialog.stop_button,
                                   dialog.add_button, dialog.close_button, *dialog.workspace_buttons):
                        self.assertTrue(button.winfo_ismapped(), button.cget("text"))
                        self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(),
                                                button.cget("text"))
                        self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                             dialog.window.winfo_rootx() + dialog.window.winfo_width())
                        self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                             dialog.window.winfo_rooty() + dialog.window.winfo_height())
                    self.assertLessEqual(
                        dialog.play_button.winfo_rootx() + dialog.play_button.winfo_width(),
                        dialog.stop_button.winfo_rootx(),
                    )
                    path = self.asset(f"preview-{scale}.wav")
                    dialog.results = [{"path": path, "filename": os.path.basename(path),
                                       "reason": "similar", "folder": "Pack",
                                       "groups": ("Sounds alike",)}]
                    dialog._alike_view = {
                        "example": path, "name": os.path.basename(path), "paths": frozenset((path,)),
                    }
                    dialog._update_groups()
                    dialog._render()
                    root.update()
                    self.assertTrue(dialog.original_preview.winfo_ismapped())
                    self.assertGreater(dialog.tree.winfo_height(), 30)
                    for control in (dialog.show_all_button, dialog.filter_entry,
                                    dialog.undo_button, dialog.add_button, dialog.close_button):
                        self.assertTrue(control.winfo_ismapped())
                        self.assertGreaterEqual(control.winfo_width(), control.winfo_reqwidth())
                        self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                             dialog.window.winfo_rootx() + dialog.window.winfo_width())
                finally:
                    root.tk.call("tk", "scaling", original_scale)
                    root.destroy()

    def test_filter_searches_all_pages_and_preserves_choices_and_selection(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": os.path.join(self.root, f"sample-{index:03}.wav"),
                 "filename": f"sample-{index:03}.wav", "folder": "Pack",
                 "reason": "name match", "groups": ("Words from your Favorites",)}
                for index in range(101)
            ]
            dialog._update_groups()
            dialog._render()
            first, last = dialog.results[0]["path"], dialog.results[-1]["path"]
            dialog.tree.selection_set(first)
            dialog.check_selected()
            dialog._turn(1)
            dialog.tree.selection_set(last)
            dialog.check_selected_clutter()
            dialog.filter_text.set("SAMPLE-100")
            self.wait_until(root, lambda: len(dialog.tree.get_children()) == 1
                            and dialog.tree.get_children()[0] == last)
            self.assertEqual((last,), dialog.tree.selection())
            self.assertEqual({first}, dialog.checked)
            self.assertEqual({last}, dialog.clutter_checked)
            dialog.filter_text.set("not found")
            self.wait_until(root, lambda: not dialog.tree.get_children())
            self.assertIn("0 shown", dialog.count.get())
            self.assertEqual({first}, dialog.checked)
            self.assertEqual({last}, dialog.clutter_checked)
            dialog.filter_text.set("")
            self.wait_until(root, lambda: len(dialog.tree.get_children()) == dialog.PAGE_SIZE)
            self.assertIn(first, dialog.tree.selection())
            dialog._turn(1)
            self.assertEqual((last,), dialog.tree.selection())
            dialog.close()

    def test_advanced_filters_run_before_paging_keep_marks_and_refresh_unknown_lengths(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": os.path.join(self.root, f"sample-{index:03}.wav"),
                 "filename": f"sample-{index:03}.wav", "folder": "Pack",
                 "reason": "name match", "groups": ("Words from your Favorites",)}
                for index in range(101)
            ]
            dialog._update_groups()
            dialog.durations = {item["path"]: float(index) for index, item in enumerate(dialog.results)}
            first, unknown, last = (dialog.results[index]["path"] for index in (0, 99, 100))
            dialog.durations[unknown] = None
            dialog.checked.add(first)
            dialog.clutter_checked.add(last)
            filters = dialog.review_filters
            filters.minimum.set("100")
            filters.maximum.set("100")
            filters.apply_advanced()
            self.assertEqual({unknown, last}, set(dialog.tree.get_children()))
            self.assertEqual(0, dialog.page)
            self.assertIn("1 unknown lengths kept", filters.feedback.get())
            filters.maximum.set("nan")
            filters.apply_advanced()
            self.assertEqual({unknown, last}, set(dialog.tree.get_children()))
            filters.maximum.set("100")
            filters.apply_advanced()
            dialog._durations_updated({unknown: 99.0})
            self.assertEqual((last,), dialog.tree.get_children())
            self.assertEqual({first}, dialog.checked)
            self.assertEqual({last}, dialog.clutter_checked)
            filters.reset_advanced()
            self.assertEqual(dialog.PAGE_SIZE, len(dialog.tree.get_children()))
            dialog.close()

    def test_filter_enter_applies_immediately_and_ignores_suggestion_reason(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": os.path.join(self.root, "Cymatics bass.wav"),
                 "filename": "Cymatics bass.wav", "folder": "Bass",
                 "reason": "Sounds like Cymatics reference.wav", "groups": ("Sounds alike",)},
                {"path": os.path.join(self.root, "Other bass.wav"),
                 "filename": "Other bass.wav", "folder": "Bass",
                 "reason": "Sounds like Cymatics reference.wav", "groups": ("Sounds alike",)},
                {"path": os.path.join(self.root, "Other/Cymatics.wav"),
                 "filename": "Cymatics.wav", "folder": "Other",
                 "reason": "Sounds alike", "groups": ("Sounds alike",)},
            ]
            dialog._update_groups()
            dialog._render()
            expected = {
                os.path.join(self.root, "Cymatics bass.wav"),
                os.path.join(self.root, "Other/Cymatics.wav"),
            }

            dialog.filter_text.set("cymatics")
            dialog.filter_entry.focus_force()
            root.update()
            dialog.filter_entry.event_generate("<Return>", when="now")
            root.update()
            self.assertEqual(expected, set(dialog.tree.get_children()))
            self.assertEqual("2 shown · 0 favorite · 0 quarantine (all results)", dialog.count.get())

            dialog.filter_text.set("sounds like")
            dialog.filter_entry.event_generate("<Return>", when="now")
            root.update()
            self.assertEqual((), dialog.tree.get_children())
            self.assertIn("0 shown", dialog.count.get())
            self.assertTrue(dialog.filter_entry.bind("<KP_Enter>"))
            dialog.close()

    def test_favorites_auto_play_follows_highlight_without_changing_checks(self):
        first = self.asset("cello.wav")
        second = self.asset("harp.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview") as preview_type,
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            self.assertFalse(hasattr(dialog, "autoplay_check"))
            dialog.results = [
                {"path": path, "filename": os.path.basename(path), "reason": "Clue",
                 "folder": self.root, "groups": []}
                for path in (first, second)
            ]
            dialog._render()
            root.update()
            dialog.tree.selection_set(first)
            root.update()
            self.assertEqual(first, dialog.waveform._path)
            preview = preview_type.return_value
            preview.play.assert_called_once_with(first, allow_default_player=False)
            dialog.waveform._peaks = [(-0.5, 0.5)]
            dialog.waveform._duration = 100.0
            width = dialog.waveform.canvas.winfo_width()
            dialog.waveform.canvas.event_generate("<Button-1>", x=(width - 1) // 2, y=5)
            root.update()
            preview.seek.assert_called_once()
            self.assertEqual(first, preview.seek.call_args.args[0])
            self.assertAlmostEqual(100.0 * ((width - 1) // 2) / (width - 1), preview.seek.call_args.args[1])
            self.assertEqual(set(), dialog.checked)
            dialog.tree.focus(first)
            dialog.tree.focus_force()
            dialog.tree.event_generate("<space>")
            root.update()
            self.assertEqual({first}, dialog.checked)
            self.assertEqual(first, dialog.tree.focus())
            dialog.tree.event_generate("<Down>")
            root.update()
            self.assertEqual(second, dialog.waveform._path)
            preview.play.assert_called_with(second, allow_default_player=False)
            dialog.check_selected()
            root.update()
            self.assertEqual({first, second}, dialog.checked)
            self.assertEqual(2, preview.play.call_count)
            dialog.stop_button.invoke()
            dialog._render()
            root.update()
            self.assertEqual(2, preview.play.call_count)
            dialog.play_button.invoke()
            preview.play.assert_called_with(second)
            self.assertEqual({first, second}, dialog.checked)
            self.assertEqual(3, preview.play.call_count)
            dialog.tree.selection_set(first)
            root.update()
            self.assertEqual(4, preview.play.call_count)
            preview.play.assert_called_with(first, allow_default_player=False)
            dialog.close()

    def test_favorites_can_audition_same_selection_after_switching_reviews(self):
        path = self.asset("cello.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        root.open_bloat_hub = mock.Mock()
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview") as preview_type,
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [{"path": path, "filename": "cello.wav", "reason": "Clue",
                               "folder": self.root, "groups": []}]
            dialog._render()
            root.update()
            dialog.tree.selection_set(path)
            root.update()
            preview = preview_type.return_value
            preview.play.assert_called_once_with(path, allow_default_player=False)
            dialog._stop_preview()
            bounds = dialog.tree.bbox(path, "sound")
            dialog.tree.event_generate("<Button-1>", x=bounds[0] + 5, y=bounds[1] + 5)
            dialog.tree.event_generate("<ButtonRelease-1>", x=bounds[0] + 5, y=bounds[1] + 5)
            root.update()
            self.assertEqual(2, preview.play.call_count)
            self.assertEqual(set(), dialog.checked)
            self.assertEqual(set(), dialog.clutter_checked)
            dialog.close()

    def test_favorites_arrow_selection_reaches_windows_audio_player(self):
        from audio_preview import _IsolatedAudio
        from tests.test_playback_support import _hold_preview_worker

        paths = [self.asset(name) for name in ("cello.wav", "harp.wav")]
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("audio_preview.platform.system", return_value="Windows"),
            mock.patch("audio_preview._preview_worker", _hold_preview_worker),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [{"path": path, "filename": os.path.basename(path), "reason": "Clue",
                               "folder": self.root, "groups": []} for path in paths]
            dialog._render()
            root.update()
            dialog.tree.selection_set(paths[0])
            dialog.tree.focus(paths[0])
            dialog.tree.focus_force()
            root.update()
            first = dialog.preview._stream_player
            self.assertIsInstance(first, _IsolatedAudio)
            self.assertTrue(first.ready.wait(10))
            dialog.tree.event_generate("<Down>")
            root.update()
            second = dialog.preview._stream_player
            self.assertIsInstance(second, _IsolatedAudio)
            self.assertTrue(second.ready.wait(10))
            self.assertEqual(paths[1], dialog.preview._audio_path)
            self.assertTrue(first.done.is_set())
            self.assertIsNone(first._process)
            self.assertEqual(set(), dialog.checked)
            dialog.close()
            self.assertTrue(second.done.is_set())
            self.assertIsNone(second._process)

    def test_exposed_actions_are_keyboard_accessible_and_stop_is_distinct(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
        root.update()
        self.assertFalse(hasattr(dialog, "more_menu"))
        for control in (dialog.refresh_button, dialog.alike_button, dialog.undo_button):
            self.assertTrue(control.bind_class("Button", "<space>"))
            self.assertTrue(control.winfo_viewable())
        self.assertEqual(f"{gui_theme.STOP_SYMBOL} Stop", dialog.stop_button.cget("text"))
        self.assertEqual(gui_theme.THEME["fg_light"], dialog.stop_button.cget("fg"))
        self.assertEqual(gui_theme.THEME["btn_secondary"], dialog.stop_button.cget("bg"))
        dialog.close()

    def test_selected_favorite_suggestion_can_be_reviewed_and_archived(self):
        sound = self.asset("demo.wav")
        existing = self.asset("existing.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        file_stat = os.stat(existing)
        candidate = {
            "path": existing, "reason": "Existing review", "size": file_stat.st_size,
            "modified_ns": file_stat.st_mtime_ns, "decision": None,
        }
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_archive_queue = {existing: candidate}
        panel._bloat_candidate_paths = (existing,)
        rows = [{"path": sound, "filename": "demo.wav", "reason": "clue",
                 "folder": self.root, "groups": []}]
        cold = os.path.join(self.temp.name, "cold")
        os.mkdir(cold)
        with (
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch.object(sorter_engine, "MOVE_LOG_DIR", os.path.join(self.temp.name, "logs")),
            mock.patch.object(sorter_engine, "BLOAT_COLD_STORAGE_PATH", ""),
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview"),
            mock.patch("tab_organize.AudioPreview"),
            mock.patch("tab_organize.filedialog.askdirectory", return_value=cold),
            mock.patch("tab_organize.themed_dialog", return_value=True),
            mock.patch("tab_organize.gui_theme.claim_library_job", side_effect=lambda *_: mock.Mock()),
            mock.patch("tab_organize.messagebox.showerror") as errors,
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(panel, panel.library_dir_var)
            dialog.results = rows
            dialog.checked.add(sound)
            dialog._render()
            dialog.tree.selection_set(sound)
            root.update()
            dialog.check_selected_clutter()
            self.assertNotIn(sound, dialog.checked)
            self.assertIn(sound, dialog.clutter_checked)
            dialog.add_button.invoke()
            self.assertFalse(any(isinstance(w, tk.Toplevel) and w.title() == "Review choices"
                                 for w in dialog.window.winfo_children()))
            deadline = time.monotonic() + 10
            while os.path.exists(sound) and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            while panel._bloat_cleanup_queue is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(os.path.exists(sound))
            self.assertTrue(os.path.isfile(os.path.join(cold, "demo.wav")))
            self.assertTrue(os.path.isfile(existing))
            self.assertIn(existing, panel._bloat_archive_queue)
            self.assertEqual([], dialog.results)
            self.assertNotIn(sound, dialog.checked)
            errors.assert_not_called()
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            review.event_generate("<Escape>")
            root.update()
            dialog.close()

    def test_immediate_archive_cancel_preserves_all_staged_choices(self):
        sound = self.asset("demo.wav")
        existing = self.asset("existing.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        info = os.stat(existing)
        candidate = {"path": existing, "reason": "old", "size": info.st_size,
                     "modified_ns": info.st_mtime_ns}
        panel._bloat_review_candidates = (candidate,)
        panel._bloat_archive_queue = {existing: candidate}
        panel._bloat_candidate_paths = (existing,)
        with (
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("tab_organize.AudioPreview"),
            mock.patch("tab_organize.filedialog.askdirectory", return_value="") as chooser,
        ):
            panel.review_favorite_suggestions_as_clutter(
                (sound,), self.root, parent=root, archive_paths=(sound,), start_archive=True,
            )
            root.update()
            chooser.assert_called_once()
            self.assertEqual({existing, sound}, set(panel._bloat_archive_queue))
            self.assertEqual((existing,), panel._bloat_candidate_paths)
            self.assertTrue(os.path.isfile(sound))
            self.assertTrue(os.path.isfile(existing))
            review = next(w for w in panel.winfo_children()
                          if isinstance(w, tk.Toplevel) and w.title() == "Review possible clutter")
            review.event_generate("<Escape>")

    def test_clutter_handoff_rejects_stale_sounds_without_changing_review(self):
        sound = self.asset("demo.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        old = {"path": "existing", "reason": "Existing review"}
        panel._bloat_review_candidates = (old,)
        panel._bloat_archive_queue = {"existing": old}
        os.unlink(sound)
        with (
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("tab_organize.messagebox.showerror") as error,
            mock.patch.object(panel, "open_bloat_review") as review,
        ):
            panel.review_favorite_suggestions_as_clutter((sound,), self.root, parent=root)
        error.assert_called_once()
        review.assert_not_called()
        self.assertEqual((old,), panel._bloat_review_candidates)
        self.assertEqual({"existing": old}, panel._bloat_archive_queue)

    def test_clutter_handoff_focuses_selected_sound_across_review_pages(self):
        sound = self.asset("demo.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        panel._bloat_review_candidates = tuple(
            {"path": os.path.join(self.root, f"old-{index}.wav"), "reason": "old",
             "size": 1, "modified_ns": 1}
            for index in range(500)
        )
        with (
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch("tab_organize.AudioPreview"),
        ):
            panel.review_favorite_suggestions_as_clutter((sound,), self.root, parent=root)
            root.update()
            review = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
            tree = next(w for child in review.winfo_children() for w in child.winfo_children()
                        if isinstance(w, ttk.Treeview))
            self.assertEqual(sound, tree.set(tree.selection()[0], "path"))
            self.assertEqual("[ ]", tree.set(tree.selection()[0], "checked"))
            self.assertFalse(panel._bloat_archive_queue)
            review.event_generate("<Escape>")

    def test_clutter_handoff_rechecks_changed_and_favorited_files_in_preview(self):
        changed = self.asset("changed.wav")
        protected = self.asset("favorite.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        panel = OrganizeTab(root, None)
        panel.library_dir_var.set(self.root)
        favorite_suggestions.add_favorites(self.root, [protected])
        cold = os.path.join(self.temp.name, "cold")
        with (
            mock.patch.object(gui_theme, "USER_LIBRARY_PATH", self.root),
            mock.patch.object(panel, "open_bloat_review"),
        ):
            panel.review_favorite_suggestions_as_clutter((changed, protected), self.root, parent=root)
        candidates = panel._bloat_review_candidates
        identities = {item["path"]: (item["size"], item["modified_ns"]) for item in candidates}
        with open(changed, "ab") as handle:
            handle.write(b"changed")
        plan = sorter_engine.plan_bloat_cleanup(
            (changed, protected), cold, library_root=self.root, expected_identities=identities,
        )
        self.assertEqual([], plan["entries"])
        reasons = {item["source"]: item["reason"] for item in plan["skipped"]}
        self.assertIn("changed", reasons[changed].lower())
        self.assertIn("favorite", reasons[protected].lower())
        self.assertTrue(os.path.isfile(changed))
        self.assertTrue(os.path.isfile(protected))

    def test_batch_and_persistent_undo_preserve_existing_favorites_and_other_tags(self):
        old = self.asset("old.wav")
        new = self.asset("new.wav")
        ableton_tags.prepare_collection_edit([old], ableton_tags.RED_COLLECTION_ID).commit()
        ableton_tags.prepare_collection_edit([new], 2).commit()
        ableton_tags.prepare_edit([new], "Sounds|Bass").commit()
        self.assertEqual(1, favorite_suggestions.add_favorites(self.root, [old, new]))
        self.assertEqual([1, 2], self.favorite_ids(new))
        self.assertIn("favorite", sorter_engine.get_asset_tags(old))
        self.assertIn("favorite", sorter_engine.get_asset_tags(new))
        plan = sorter_engine.plan_bloat_cleanup(
            [new], os.path.join(self.temp.name, "cold"), library_root=self.root,
        )
        self.assertIn("favorite", plan["skipped"][0]["reason"])

        self.assertEqual(1, favorite_suggestions.undo_last_batch(self.root))
        self.assertEqual([1], self.favorite_ids(old))
        self.assertEqual([2], self.favorite_ids(new))
        self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(new))
        self.assertNotIn("favorite", sorter_engine.get_asset_tags(new))

    def test_undo_refuses_changed_metadata_and_preserves_favorite(self):
        path = self.asset("cello.wav")
        favorite_suggestions.add_favorites(self.root, [path])
        ableton_tags.prepare_edit([path], "Sounds|Keys").commit()
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            favorite_suggestions.undo_last_batch(self.root)
        self.assertEqual([1], self.favorite_ids(path))
        self.assertEqual(["Sounds|Keys"], ableton_tags.sample_tags(path))

    def test_failed_write_leaves_recoverable_pending_record(self):
        path = self.asset("cello.wav")
        with mock.patch.object(ableton_tags.TagEdit, "commit", side_effect=OSError("write failed")):
            with self.assertRaisesRegex(favorite_suggestions.BatchIncompleteError, "write failed"):
                favorite_suggestions.add_favorites(self.root, [path])
        with self.assertRaisesRegex(ValueError, "needs attention"):
            favorite_suggestions.add_favorites(self.root, [path])
        self.assertEqual(0, favorite_suggestions.undo_last_batch(self.root))
        self.assertEqual([], self.favorite_ids(path))
        self.assertEqual(1, favorite_suggestions.add_favorites(self.root, [path]))

    def test_interrupted_cache_updates_can_be_recovered(self):
        path = self.asset("cello.wav")
        with mock.patch.object(sorter_engine, "refresh_live_tag_cache", side_effect=OSError("cache failed")):
            with self.assertRaisesRegex(favorite_suggestions.BatchIncompleteError, "cache failed"):
                favorite_suggestions.add_favorites(self.root, [path])
        self.assertEqual([1], self.favorite_ids(path))
        self.assertEqual(1, favorite_suggestions.undo_last_batch(self.root))
        self.assertEqual([], self.favorite_ids(path))

        favorite_suggestions.add_favorites(self.root, [path])
        with mock.patch.object(sorter_engine, "refresh_live_tag_cache", side_effect=OSError("cache failed")):
            with self.assertRaisesRegex(favorite_suggestions.BatchIncompleteError, "cache failed"):
                favorite_suggestions.undo_last_batch(self.root)
        self.assertEqual([], self.favorite_ids(path))
        self.assertEqual(1, favorite_suggestions.undo_last_batch(self.root))
        self.assertNotIn("favorite", sorter_engine.get_asset_tags(path))

    def test_conflicting_interrupted_batch_can_be_dismissed_without_metadata_changes(self):
        path = self.asset("cello.wav")
        other = self.asset("other.wav")
        with mock.patch.object(ableton_tags.TagEdit, "commit", side_effect=OSError("write failed")):
            with self.assertRaises(favorite_suggestions.BatchIncompleteError):
                favorite_suggestions.add_favorites(self.root, [path])
        ableton_tags.prepare_collection_edit([other], 1).commit()
        with self.assertRaises(favorite_suggestions.BatchConflictError):
            favorite_suggestions.undo_last_batch(self.root)
        favorite_suggestions.forget_interrupted_batch(self.root)
        self.assertEqual([], self.favorite_ids(path))
        self.assertEqual([1], self.favorite_ids(other))
        self.assertEqual(1, favorite_suggestions.add_favorites(self.root, [path]))

    def test_dialog_review_add_and_undo_at_minimum_size(self):
        first = self.asset("cello.wav")
        second = self.asset("harp.wav")
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.close_ui_root, root)
        library = tk.StringVar(root, value=self.root)
        lease = mock.Mock()
        with (
            mock.patch.object(favorite_suggestions_dialog.gui_theme, "claim_library_job", return_value=lease),
            mock.patch.object(favorite_suggestions_dialog, "ask_confirm", return_value=True),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(root, library)
            dialog.window.geometry("640x440")

            def wait():
                deadline = time.monotonic() + 10
                while dialog.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertFalse(dialog.busy, "Background operation did not finish")
                root.update()

            wait()
            self.assertEqual(2, len(dialog.tree.get_children()))
            for button in (dialog.change_search_button, dialog.add_button, dialog.undo_button, dialog.close_button):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                     dialog.window.winfo_rooty() + dialog.window.winfo_height())
            dialog.tree.selection_set(dialog.tree.get_children())
            dialog.check_selected()
            self.assertEqual({first, second}, dialog.checked)
            dialog.add()
            wait()
            self.assertEqual([1], self.favorite_ids(first))
            self.assertEqual([1], self.favorite_ids(second))
            self.assertIn("allow time for Favorites to update", dialog.status.get())
            wait()
            self.assertLessEqual(dialog.close_button.winfo_rooty() + dialog.close_button.winfo_height(),
                                 dialog.window.winfo_rooty() + dialog.window.winfo_height())
            dialog.undo()
            wait()
            self.assertEqual([], self.favorite_ids(first))
            self.assertEqual([], self.favorite_ids(second))
            self.assertIn("allow time for Favorites to update", dialog.status.get())
            self.assertLessEqual(dialog.close_button.winfo_rooty() + dialog.close_button.winfo_height(),
                                 dialog.window.winfo_rooty() + dialog.window.winfo_height())
            dialog.close()

    def test_dialog_sorts_full_result_set_and_keeps_checks_across_pages(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.close_ui_root, root)
        library = tk.StringVar(root, value=self.root)
        rows = [
            {"path": os.path.join(self.root, f"sound-{index:03}.wav"),
             "filename": f"sound-{index:03}.wav", "folder": "User Library",
             "groups": ("Words from your Favorites",), "reason": "cello"}
            for index in range(110)
        ]
        durations = {row["path"]: (None if index == 109 else float(110 - index))
                     for index, row in enumerate(rows)}
        with mock.patch.object(favorite_suggestions, "suggest", return_value=rows), \
                mock.patch("audio_duration.scan_durations", return_value=durations):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(root, library)
            deadline = time.monotonic() + 10
            while dialog.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(dialog.busy)
            while dialog.duration_check.cancel_event is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(dialog.duration_check.cancel_event)
            dialog.tree.selection_set(rows[0]["path"])
            dialog.check_selected()
            dialog._sort("sound")
            self.assertEqual(rows[-1]["path"], dialog.tree.get_children()[0])
            self.assertIn(rows[0]["path"], dialog.checked)
            dialog._turn(1)
            self.assertIn(rows[0]["path"], dialog.tree.get_children())
            self.assertEqual("[x]", dialog.tree.set(rows[0]["path"], "checked"))
            dialog.tree.selection_set(dialog.tree.get_children())
            dialog.check_selected()
            self.assertEqual(10, len(dialog.checked))
            dialog._sort("length")
            self.assertEqual(rows[108]["path"], dialog.tree.get_children()[0])
            self.assertEqual("0:02.0", dialog.tree.set(rows[108]["path"], "length"))
            dialog._turn(1)
            self.assertEqual(rows[109]["path"], dialog.tree.get_children()[-1])
            self.assertEqual("[x]", dialog.tree.set(rows[0]["path"], "checked"))
            dialog._sort("length")
            self.assertEqual(rows[0]["path"], dialog.tree.get_children()[0])
            marked = frozenset(os.path.normcase(os.path.abspath(rows[index]["path"])) for index in (105, 3))
            with mock.patch("sound_match.fingerprinted_paths", return_value=marked):
                sort_marks = dialog.tree.heading("#0", "command")
                root.tk.call(sort_marks)
                self.assertEqual("^", dialog.tree.heading("#0", "text"))
                self.assertEqual("Sound <>", dialog.tree.heading("sound", "text"))
                self.assertEqual([rows[3]["path"], rows[105]["path"], rows[0]["path"]],
                                 list(dialog.tree.get_children()[:3]))
                self.assertTrue(dialog.tree.item(rows[3]["path"], "image"))
                self.assertFalse(dialog.tree.item(rows[0]["path"], "image"))
                self.assertEqual("[x]", dialog.tree.set(rows[0]["path"], "checked"))
                root.tk.call(sort_marks)
                self.assertEqual("v", dialog.tree.heading("#0", "text"))
                self.assertEqual(rows[0]["path"], dialog.tree.get_children()[0])
                dialog._turn(1)
                self.assertEqual([rows[3]["path"], rows[105]["path"]], list(dialog.tree.get_children()[-2:]))
            dialog.close()

    def test_select_all_button_and_shortcuts_only_highlight_current_page(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"), \
                mock.patch("favorite_suggestions_dialog.AudioPreview"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": os.path.join(self.root, f"sample-{index:03}.wav"),
                 "filename": f"sample-{index:03}.wav", "reason": "clue",
                 "folder": self.root, "groups": []}
                for index in range(101)
            ]
            dialog._render()
            root.update()
            dialog.select_all_button.invoke()
            root.update()
            self.assertEqual(100, len(dialog.tree.selection()))
            self.assertFalse(dialog.checked)
            self.assertFalse(dialog.clutter_checked)
            dialog.tree.selection_remove(*dialog.tree.selection())
            self.assertTrue(dialog.tree.bind("<Command-a>"))
            dialog.tree.focus_force()
            dialog.tree.event_generate("<Control-a>")
            root.update()
            self.assertEqual(100, len(dialog.tree.selection()))
            self.assertFalse(dialog.checked)
            self.assertFalse(dialog.clutter_checked)
            dialog.check_selected()
            self.assertEqual(100, len(dialog.checked))
            dialog.next.invoke()
            dialog.select_all_button.invoke()
            root.update()
            self.assertEqual(1, len(dialog.tree.selection()))
            self.assertEqual(100, len(dialog.checked))
            self.assertFalse(dialog.clutter_checked)
            dialog.tree.focus_force()
            dialog.tree.event_generate("<Control-a>")
            root.update()
            self.assertEqual(1, len(dialog.tree.selection()))
            self.assertEqual(100, len(dialog.checked))
            dialog._set_busy(True)
            self.assertEqual("disabled", dialog.select_all_button.cget("state"))
            dialog.tree.selection_remove(*dialog.tree.selection())
            dialog.select_all_button.invoke()
            dialog.tree.event_generate("<Control-a>")
            root.update()
            self.assertFalse(dialog.tree.selection())
            dialog._set_busy(False)
            self.assertEqual("normal", dialog.select_all_button.cget("state"))
            dialog.results = []
            dialog._render()
            self.assertEqual("disabled", dialog.select_all_button.cget("state"))
            dialog.close()

    def test_length_check_only_offers_retry_when_needed(self):
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
        check = dialog.duration_check
        path = os.path.join(self.root, "sound.wav")

        def wait():
            deadline = time.monotonic() + 10
            while check.cancel_event is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(check.cancel_event)
            root.update()

        def cancelled(_paths, event, *_args, **_kwargs):
            event.wait(5)
            return {}

        with mock.patch("audio_duration.scan_durations", side_effect=cancelled):
            check.start(lambda: (path,))
            root.update()
            self.assertTrue(check.button.winfo_ismapped())
            check.stop()
            wait()
        self.assertEqual("Check lengths", check.button.cget("text"))
        self.assertTrue(check.button.winfo_ismapped())
        with mock.patch("audio_duration.scan_durations", return_value={path: 1.0}):
            check.button.invoke()
            wait()
        self.assertEqual("Sound lengths checked.", check.status.get())
        self.assertFalse(check.button.winfo_ismapped())
        with mock.patch("audio_duration.scan_durations", side_effect=OSError("test failure")):
            check.start()
            wait()
        self.assertIn("Length check failed", check.status.get())
        self.assertTrue(check.button.winfo_ismapped())
        dialog.close()

    def test_checkboxes_toggle_clicked_sound_without_changing_highlight(self):
        first = self.asset("cello.wav")
        second = self.asset("harp.wav")
        root = tk.Tk()
        self.addCleanup(self.close_ui_root, root)
        with (
            mock.patch.object(favorite_suggestions_dialog.FavoriteSuggestionsDialog, "scan"),
            mock.patch("favorite_suggestions_dialog.AudioPreview") as preview_type,
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            dialog.results = [
                {"path": path, "filename": os.path.basename(path), "reason": "Clue",
                 "folder": self.root, "groups": []}
                for path in (first, second)
            ]
            dialog._render()
            root.update()
            dialog.tree.selection_set(first)
            root.update()
            self.assertEqual("[ ]", dialog.tree.set(second, "checked"))
            x, y, width, height = dialog.tree.bbox(second, "checked")
            dialog.tree.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
            root.update()
            self.assertEqual({second}, dialog.checked)
            self.assertEqual("[x]", dialog.tree.set(second, "checked"))
            self.assertEqual((first,), dialog.tree.selection())
            preview_type.return_value.play.assert_called_once_with(first, allow_default_player=False)
            dialog._toggle_checkbox(mock.Mock(x=x + width // 2, y=y + height // 2))
            root.update()
            self.assertEqual(set(), dialog.checked)
            self.assertEqual("[ ]", dialog.tree.set(second, "checked"))
            self.assertEqual((first,), dialog.tree.selection())
            dialog.close()

    def test_dialog_removes_only_successfully_added_checked_suggestions(self):
        first = self.asset("cello.wav")
        second = self.asset("harp.wav")
        other = self.asset("foley.wav")
        real_suggest = favorite_suggestions.suggest
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.close_ui_root, root)
        lease = mock.Mock()
        with (
            mock.patch.object(favorite_suggestions_dialog.gui_theme, "claim_library_job", return_value=lease),
            mock.patch.object(favorite_suggestions_dialog, "ask_confirm", return_value=True),
            mock.patch.object(favorite_suggestions_dialog.messagebox, "showerror") as error_dialog,
            mock.patch.object(favorite_suggestions, "suggest", side_effect=lambda *args, **kwargs: [
                *real_suggest(*args, **kwargs),
                {"path": other, "filename": "foley.wav", "folder": "User Library",
                 "groups": (favorite_suggestions.SOUNDS_LIKE_FAVORITES,), "reason": "Sounds like a Favorite"},
            ]),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )

            def wait():
                deadline = time.monotonic() + 10
                while dialog.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertFalse(dialog.busy)
                root.update()

            wait()
            dialog.group.set("Words from your Favorites (2)")
            dialog._change_group(None)
            dialog.tree.selection_set(first)
            dialog.check_selected()
            with mock.patch.object(favorite_suggestions, "add_favorites", side_effect=ValueError("test error")):
                dialog.add()
                wait()
            error_dialog.assert_called_once()
            self.assertEqual({first}, dialog.checked)
            self.assertEqual({first, second}, set(dialog.tree.get_children()))

            dialog.add()
            wait()
            self.assertEqual([1], self.favorite_ids(first))
            self.assertEqual([], self.favorite_ids(second))
            self.assertEqual({second}, set(dialog.tree.get_children()))
            self.assertEqual("Words from your Favorites (1)", dialog.group.get())
            self.assertEqual({second, other}, {item["path"] for item in dialog.results})
            self.assertFalse(dialog.checked)

            dialog.tree.selection_set(second)
            dialog.check_selected()
            dialog.add()
            wait()
            self.assertEqual("All suggestions", dialog.group.get())
            self.assertEqual({other}, set(dialog.tree.get_children()))
            dialog.close()

    def test_dialog_add_uses_submitted_checks_even_if_checks_change_while_saving(self):
        first = self.asset("cello.wav")
        second = self.asset("harp.wav")
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.close_ui_root, root)
        release = threading.Event()
        self.addCleanup(release.set)
        with (
            mock.patch.object(favorite_suggestions_dialog.gui_theme, "claim_library_job", return_value=mock.Mock()),
            mock.patch.object(favorite_suggestions_dialog, "ask_confirm", return_value=True),
        ):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )

            def wait_for(predicate):
                deadline = time.monotonic() + 10
                while not predicate() and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertTrue(predicate())

            wait_for(lambda: not dialog.busy)
            dialog.tree.selection_set(first)
            dialog.check_selected()

            def save(_root, paths):
                self.assertEqual({first}, set(paths))
                if not release.wait(10):
                    raise RuntimeError("Test save timed out.")
                return 1

            with mock.patch.object(favorite_suggestions, "add_favorites", side_effect=save):
                dialog.add()
                dialog.tree.selection_set(second)
                dialog.check_selected()
                self.assertEqual({first}, dialog.checked)
                dialog.checked.add(second)
                release.set()
                wait_for(lambda: not dialog.busy)
            self.assertEqual({second}, dialog.checked)
            self.assertEqual({second}, {item["path"] for item in dialog.results})
            dialog.close()

    def test_dialog_themes_buttons_and_shows_cancellable_scan_progress(self):
        sound = self.asset("cello.wav")
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.close_ui_root, root)
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "AbletonLibraryManager.pyw")
        loader = importlib.machinery.SourceFileLoader("release_acceptance_app", path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        module.ProductionStudioManagerApp.set_application_styling_theme(root)
        library = tk.StringVar(root, value=self.root)
        with mock.patch.object(favorite_suggestions_dialog, "ask_confirm", return_value=True):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(root, library)
            dialog.window.geometry("640x440")

            def wait_for(predicate):
                deadline = time.monotonic() + 10
                while not predicate() and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertTrue(predicate(), "Timed out waiting for dialog")
                root.update()

            wait_for(lambda: not dialog.busy)
            for button in (dialog.change_search_button, dialog.previous, dialog.next,
                           dialog.play_button, dialog.stop_button, dialog.undo_button, dialog.cancel_button,
                           dialog.close_button):
                self.assertEqual(gui_theme.THEME["btn_secondary"], button.cget("bg"))
                self.assertEqual(gui_theme.THEME["fg_light"], button.cget("fg"))
            self.assertEqual(gui_theme.THEME["btn_primary"], dialog.add_button.cget("bg"))
            self.assertFalse(dialog.cancel_button.winfo_ismapped())
            dialog.checked.add(sound)
            previous_results = list(dialog.results)
            ready = threading.Event()

            def slow_search(_root, cancel_event, *, words, include_sound_matches, progress_callback):
                progress_callback(JobProgress("Favorites", "Checking indexed files", 4, 10))
                ready.set()
                if not cancel_event.wait(10):
                    raise RuntimeError("Test search was not stopped.")
                progress_callback(JobProgress("Favorites", "Checking indexed files", 5, 10))
                raise favorite_suggestions.ScanCancelled()

            with mock.patch.object(favorite_suggestions, "suggest", side_effect=slow_search):
                dialog.scan()
                self.assertEqual("indeterminate", str(dialog.progress_bar.cget("mode")))
                self.assertIn("Loading indexed files", dialog.status.get())
                wait_for(lambda: ready.is_set() and "4 of 10" in dialog.status.get())
                self.assertTrue(dialog.progress_bar.winfo_ismapped())
                self.assertEqual("determinate", str(dialog.progress_bar.cget("mode")))
                self.assertEqual(4, float(dialog.progress_bar.cget("value")))
                self.assertEqual("normal", str(dialog.cancel_button.cget("state")))
                self.assertTrue(dialog.cancel_button.winfo_ismapped())
                self.assertTrue(dialog.busy)
                for widget in (dialog.progress_bar, dialog.cancel_button, dialog.close_button):
                    self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                         dialog.window.winfo_rooty() + dialog.window.winfo_height())
                dialog.stop_scan()
                self.assertEqual("Stopping after the current check…", dialog.status.get())
                wait_for(lambda: not dialog.busy)
            self.assertEqual("Search stopped. Previous suggestions are unchanged.", dialog.status.get())
            self.assertEqual(previous_results, dialog.results)
            self.assertEqual({sound}, dialog.checked)
            self.assertFalse(dialog.progress_bar.winfo_ismapped())
            self.assertFalse(dialog.busy)
            dialog.close()

    def test_stopping_completed_but_unpublished_search_preserves_previous_results(self):
        sound = self.asset("cello.wav")
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.close_ui_root, root)
        with mock.patch.object(favorite_suggestions_dialog, "ask_confirm", return_value=True):
            dialog = favorite_suggestions_dialog.FavoriteSuggestionsDialog(
                root, tk.StringVar(root, value=self.root),
            )
            deadline = time.monotonic() + 10
            while dialog.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(dialog.busy)
            previous_results = list(dialog.results)
            dialog.checked.add(sound)
            with mock.patch.object(favorite_suggestions, "suggest", return_value=[]):
                dialog.scan()
                deadline = time.monotonic() + 10
                while dialog.messages.empty() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertFalse(dialog.messages.empty())
                dialog.stop_scan()
                deadline = time.monotonic() + 10
                while dialog.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
            self.assertFalse(dialog.busy)
            self.assertEqual(previous_results, dialog.results)
            self.assertEqual({sound}, dialog.checked)
            self.assertEqual("Search stopped. Previous suggestions are unchanged.", dialog.status.get())
            dialog.close()


if __name__ == "__main__":
    unittest.main()
