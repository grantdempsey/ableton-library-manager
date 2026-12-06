import gc
import queue
import os
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock

import gui_theme
import library_jobs
import sorter_engine
import ableton_tags
import live_catalog
import sound_match
from tab_tags import TagsTab


class LibraryInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        for target, attribute, value in (
            (sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.temp_dir.name, "assets.db")),
            (sorter_engine, "CONFIG_FILE", os.path.join(self.temp_dir.name, "config.json")),
            (gui_theme, "USER_LIBRARY_PATH", self.temp_dir.name),
            (library_jobs, "coordinator", library_jobs.LibraryJobCoordinator(
                os.path.join(self.temp_dir.name, "library_jobs.lock")
            )),
        ):
            patcher = mock.patch.object(target, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        databases = mock.patch("live_catalog.available_databases", return_value=())
        databases.start()
        self.addCleanup(databases.stop)
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display is unavailable: {error}")
        self.addCleanup(self.close_root)
        self.root.geometry("1020x620")
        self.tab = TagsTab(self.root)
        self.tab.pack(fill="both", expand=True)
        self.root.update()
        deadline = time.monotonic() + 5
        while self.tab._sidebar_loading and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.tab._sidebar_loading, "Initial sidebar loading did not finish.")
        if self.tab._metadata_after_id is not None:
            self.tab.after_cancel(self.tab._metadata_after_id)
            self.tab._metadata_after_id = None
        for method in ("_request_sidebar_load", "_draw_waveform"):
            patcher = mock.patch.object(self.tab, method)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.error_patcher = mock.patch("tab_tags.messagebox.showerror")
        self.show_error = self.error_patcher.start()
        self.addCleanup(self.error_patcher.stop)
        self.paths = []
        for filename, tags in (
            ("first.wav", ["shared", "only-first", "category:Kicks", "name:first"]),
            ("second.wav", ["shared", "category:Snares", "name:second"]),
        ):
            path = os.path.join(self.temp_dir.name, filename)
            with open(path, "wb") as handle:
                handle.write(b"unchanged sound")
            sorter_engine.index_asset(path, self.temp_dir.name, "test", 1.0, tags)
            self.paths.append(path)
        self.tab._render_results(load_sidebar=False)
        self.root.update()

    def close_root(self):
        jobs = getattr(self.root, "_background_jobs", ())
        for _worker, cancel in jobs:
            if cancel is not None:
                cancel()
        for callback in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.tk.call("after", "cancel", callback)
        self.root.destroy()
        for worker, _cancel in jobs:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), "Background work did not stop.")
        gc.collect()

    def select(self, paths):
        items = [item for item, path in self.tab._asset_paths.items() if path in paths]
        self.tab.asset_tree.selection_set(items)
        self.root.update()

    def open_sound_menu(self, path=None):
        tree = self.tab.asset_tree
        row = next(row for row, sound in self.tab._asset_paths.items() if sound == path) if path else tree.selection()[0]
        tree.see(row)
        self.root.update_idletasks()
        x, y, _width, _height = tree.bbox(row)
        with mock.patch("gui_theme.tk.Menu.tk_popup"):
            tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        return tree.sound_menu

    def invoke_sound_action(self, label):
        self.open_sound_menu().invoke(label)

    def test_context_tags_target_clicked_sound_and_preserve_multi_selection(self):
        captured = []
        with mock.patch.object(
            self.tab, "_open_live_batch",
            side_effect=lambda paths=None: captured.append(tuple(paths or self.tab._selected_paths())),
        ):
            self.select(self.paths[:1])
            self.open_sound_menu(self.paths[1]).invoke("Edit Live tags…")
            self.assertEqual(self.paths[1:], self.tab._selected_paths())
            self.select(self.paths)
            self.open_sound_menu(self.paths[1]).invoke("Edit Live tags…")
        self.assertEqual([tuple(self.paths[1:]), tuple(self.paths)], captured)
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))

    def test_context_menu_ignores_blank_space_and_rejects_reused_rows(self):
        tree = self.tab.asset_tree
        with mock.patch("gui_theme.tk.Menu.tk_popup") as popup:
            tree.event_generate("<Button-3>", x=10, y=tree.winfo_height() - 1)
        popup.assert_not_called()
        self.select(self.paths[:1])
        self.root.geometry("1020x620+250+150")
        self.root.update()
        self.root.grab_set()
        row = tree.selection()[0]
        x, y, _width, _height = tree.bbox(row)
        with mock.patch("gui_theme.tk.Menu.tk_popup") as popup:
            tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        popup.assert_called_once_with(tree.winfo_rootx() + x + 10, tree.winfo_rooty() + y + 5)
        menu = tree.sound_menu
        self.assertIs(self.root, self.root.grab_current())
        self.tab._asset_paths[row] = self.paths[1]
        with mock.patch("gui_theme.messagebox.showinfo") as notice, \
                mock.patch.object(sorter_engine, "bulk_update_asset_tags") as update:
            menu.invoke("Add to Favorites")
        notice.assert_called_once()
        update.assert_not_called()
        self.root.grab_release()

    def wait_for_vocabulary(self):
        deadline = time.monotonic() + 3
        while (self.tab._live_vocabulary_queue is not None or self.tab._tag_suggestions_queue is not None) and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.tab._live_vocabulary_queue)
        self.assertIsNone(self.tab._tag_suggestions_queue)

    def wait_for_catalog(self):
        deadline = time.monotonic() + 5
        while self.tab._catalog_queue is not None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.tab._catalog_queue)

    def wait_for_related(self):
        deadline = time.monotonic() + 5
        while (self.tab._related_page_job is not None or self.tab._related_page_data is None) and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.tab._related_page_job)
        self.assertIsNotNone(self.tab._related_page_data)
        self.root.update()

    def discovery_widgets(self):
        dialog = next(
            child for child in self.tab.winfo_children()
            if isinstance(child, tk.Toplevel) and child.title() == "Add discovery filters"
        )
        widgets = []
        def collect(widget):
            for child in widget.winfo_children():
                widgets.append(child)
                collect(child)
        collect(dialog)
        listing = next(widget for widget in widgets if isinstance(widget, tk.Listbox))
        buttons = {widget.cget("text"): widget for widget in widgets if isinstance(widget, ttk.Button)}
        return dialog, listing, buttons

    def wait_for_discovery(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.005)
        self.assertTrue(predicate(), "Discovery dialog did not reach the expected state")
        self.root.update()

    def assert_discovery_fits(self, dialog):
        dialog.geometry("580x490")
        self.root.update()
        def check(widget):
            for child in widget.winfo_children():
                if child.winfo_ismapped():
                    self.assertLessEqual(child.winfo_rootx() + child.winfo_width(),
                                         dialog.winfo_rootx() + dialog.winfo_width())
                    self.assertLessEqual(child.winfo_rooty() + child.winfo_height(),
                                         dialog.winfo_rooty() + dialog.winfo_height())
                    if isinstance(child, ttk.Label):
                        self.assertGreaterEqual(child.winfo_height(), child.winfo_reqheight())
                    check(child)
        check(dialog)

    def test_find_related_menu_names_both_searches(self):
        self.select(self.paths[:1])
        with mock.patch("tab_tags.sound_match_dialog.listening_ready", return_value=True), \
                mock.patch.object(tk.Menu, "tk_popup", autospec=True) as popup, \
                mock.patch.object(self.tab, "_find_related_by_tags") as by_tags, \
                mock.patch.object(self.tab, "_find_sound_alike") as by_sound:
            self.tab.find_related_button.invoke()
            menu = popup.call_args.args[0]
            self.assertEqual("Find sounds with the same Live tags", menu.entrycget(0, "label"))
            self.assertEqual("Find similar…", menu.entrycget(1, "label"))
            menu.invoke(0)
            menu.invoke(1)
            by_tags.assert_called_once_with()
            by_sound.assert_called_once_with()

    def test_find_related_shows_shared_tags_and_excludes_example_across_pages(self):
        self.root.geometry("1020x620")
        for path, tags in (
            (self.paths[0], ("Sounds|Bass", "Character|Warm")),
            (self.paths[1], ("Sounds|Bass",)),
        ):
            for tag in tags:
                ableton_tags.prepare_edit([path], tag).commit()
        third = os.path.join(self.temp_dir.name, "third.wav")
        with open(third, "wb") as handle:
            handle.write(b"unchanged sound")
        sorter_engine.index_asset(third, self.temp_dir.name, "test", 1, [])
        ableton_tags.prepare_edit([third], "Character|Warm").commit()
        sorter_engine.refresh_live_tag_cache(self.paths + [third])
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.select(self.paths[:1])
        self.assertEqual("normal", str(self.tab.find_related_button.cget("state")))
        self.tab.find_related_button.invoke()
        self.wait_for_related()

        self.assertEqual(2, self.tab._filtered_count)
        self.assertEqual(self.paths[0], self.tab.related_original.waveform._path)
        self.assertTrue(self.tab.related_comparison.winfo_ismapped())
        for geometry in ("1020x700", "1200x800"):
            self.root.geometry(geometry)
            self.root.update()
            original = self.tab.related_original.waveform.canvas
            selected = self.tab.related_waveform.canvas
            self.assertEqual((original.winfo_width(), original.winfo_height(), original.winfo_rootx()),
                             (selected.winfo_width(), selected.winfo_height(), selected.winfo_rootx()))
        self.assertEqual([self.paths[1]], list(self.tab._asset_paths.values()))
        self.assertIn("cached Live data may be out of date", self.tab.related_text.get())
        self.assertEqual("normal", str(self.tab.next_page_button.cget("state")))
        sidebar = self.tab._load_sidebar_data(
            self.temp_dir.name, "All sounds", False, self.tab._related_query, self.paths[0],
        )
        self.assertEqual(1, dict(sidebar["tags"])["ableton:Sounds|Bass"])
        self.select(self.paths[1:2])
        self.assertEqual(self.paths[1], self.tab.related_waveform._path)
        with mock.patch.object(self.tab, "_play_sound") as play:
            self.tab.related_original.play_button.invoke()
            play.assert_called_once_with(self.paths[0])
        self.assertIn("Shared Live tags with first.wav", self.tab.assigned_tags_text.get("1.0", "end"))
        self.assertIn("Sounds > Bass", self.tab.assigned_tags_text.get("1.0", "end"))
        self.tab._select_all_matching()
        self.wait_for_select_all()
        self.assertEqual({self.paths[1], third}, set(self.tab._selected_paths()))
        self.tab._next_page()
        self.wait_for_related()
        self.assertEqual([third], list(self.tab._asset_paths.values()))
        self.assertEqual({self.paths[1], third}, set(self.tab._selected_paths()))
        self.tab._sort_assets("Filename")
        self.wait_for_related()
        self.assertEqual([third], list(self.tab._asset_paths.values()))
        self.assertEqual({self.paths[1], third}, set(self.tab._selected_paths()))
        for control in (self.tab.related_bar, self.tab.related_close, self.tab.find_related_button):
            self.assertTrue(control.winfo_viewable())
            self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                 self.root.winfo_rootx() + self.root.winfo_width())
            self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                 self.root.winfo_rooty() + self.root.winfo_height())
        self.assertGreaterEqual(self.tab.related_label.winfo_height(), self.tab.related_label.winfo_reqheight())
        self.assertLessEqual(
            self.tab.find_related_button.winfo_rootx() + self.tab.find_related_button.winfo_width(),
            self.tab.inspector.winfo_rootx() + self.tab.inspector.winfo_width(),
        )
        self.tab.related_close.invoke()
        self.root.update()
        self.assertIsNone(self.tab._related_example)
        self.assertFalse(self.tab.related_bar.winfo_ismapped())
        self.assertFalse(self.tab.related_comparison.winfo_ismapped())
        deadline = time.monotonic() + 5
        while self.tab._filtered_count != 3 and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(3, self.tab._filtered_count)
        self.assertEqual([third], list(self.tab._asset_paths.values()))

    def test_find_related_without_live_tags_preserves_selection_and_filters(self):
        self.select(self.paths[:1])
        self.tab.find_related_button.invoke()
        self.show_error.assert_called_once()
        self.assertIn("no usable Live tags", self.show_error.call_args.args[1])
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.assertIsNone(self.tab._related_example)

    def test_related_search_can_stop_and_discards_late_results(self):
        self.root.geometry("1020x620")
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Bass").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths[:1])
        started = threading.Event()
        release = threading.Event()
        original = sorter_engine.list_indexed_assets

        def delayed(*args, **kwargs):
            if "relatedtag:" in kwargs.get("search_text", ""):
                started.set()
                if not release.wait(5):
                    raise TimeoutError("Related search did not release.")
            return original(*args, **kwargs)

        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=delayed):
            self.tab.find_related_button.invoke()
            self.assertTrue(started.wait(2))
            self.root.update()
            self.assertTrue(self.tab.related_progress.winfo_ismapped())
            self.assertIn("finishes in the background", self.tab.related_text.get())
            for control in (self.tab.related_progress, self.tab.related_close, self.tab.related_label):
                self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                     self.root.winfo_rootx() + self.root.winfo_width())
                self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                     self.root.winfo_rooty() + self.root.winfo_height())
            self.tab.related_close.invoke()
            self.assertIsNone(self.tab._related_example)
            release.set()
            deadline = time.monotonic() + 5
            while self.tab._related_page_job is not None and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertIsNone(self.tab._related_page_job)
        self.assertEqual(set(self.paths), set(self.tab._asset_paths.values()))

    def test_related_search_failure_is_reported_and_restores_library(self):
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Bass").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        original = sorter_engine.list_indexed_assets
        for error in (OSError("Index unavailable"), AssertionError("Unexpected problem")):
            with self.subTest(error=error):
                self.select(self.paths[:1])

                def fail_related(*args, **kwargs):
                    if "relatedtag:" in kwargs.get("search_text", ""):
                        raise error
                    return original(*args, **kwargs)

                with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=fail_related), \
                        mock.patch("threading.excepthook"):
                    self.tab.find_related_button.invoke()
                    deadline = time.monotonic() + 5
                    while self.tab._related_page_job is not None and time.monotonic() < deadline:
                        self.root.update()
                        time.sleep(0.01)
                self.assertIsNone(self.tab._related_page_job)
                self.assertIsNone(self.tab._related_example)
                self.assertEqual(set(self.paths), set(self.tab._asset_paths.values()))
                self.assertIn(str(error), self.show_error.call_args.args[1])

    def test_related_search_restarts_if_filters_change_while_waiting(self):
        for path in self.paths:
            ableton_tags.prepare_edit([path], "Sounds|Bass").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths[:1])
        started = threading.Event()
        release = threading.Event()
        original = sorter_engine.list_indexed_assets
        requests = []

        def delayed(*args, **kwargs):
            if "relatedtag:" in kwargs.get("search_text", ""):
                requests.append(kwargs["search_text"])
                if len(requests) == 1:
                    started.set()
                    if not release.wait(5):
                        raise TimeoutError("Related search did not release.")
            return original(*args, **kwargs)

        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=delayed):
            self.tab.find_related_button.invoke()
            self.assertTrue(started.wait(2))
            self.tab.search_var.set("second")
            self.tab._apply_filter()
            release.set()
            self.wait_for_related()
        self.assertEqual(2, len(requests))
        self.assertIn("second", requests[-1])
        self.assertEqual(self.paths[1:2], list(self.tab._asset_paths.values()))

    def test_related_refresh_retains_selection_when_matches_change(self):
        for path in self.paths:
            ableton_tags.prepare_edit([path], "Sounds|Bass").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths[:1])
        self.tab.find_related_button.invoke()
        self.wait_for_related()
        self.select(self.paths[1:2])
        ableton_tags.prepare_edit(self.paths[1:2], "Sounds|Bass", remove=True).commit()
        sorter_engine.refresh_live_tag_cache(self.paths[1:2])
        self.tab.refresh()
        self.wait_for_related()
        self.assertEqual({}, self.tab._asset_paths)
        self.assertEqual(set(self.paths[1:2]), self.tab._selection_paths)
        self.assertEqual(0, self.tab._filtered_count)

    def test_catalog_refresh_browse_filter_and_inspector_at_minimum_size(self):
        self.root.geometry("1020x700")
        database = os.path.join(self.temp_dir.name, "Live-files-test.db")
        with open(database, "wb") as handle:
            handle.write(b"fixture")
        sample = live_catalog.CatalogSample(self.paths[0], (), ("Character|Warm",), ())
        with mock.patch.object(live_catalog, "available_databases", return_value=(database,)), mock.patch.object(
            live_catalog, "read_catalog", return_value=(sample,)
        ):
            self.tab._refresh_live_catalog()
            self.wait_for_catalog()
        self.assertIn("1 indexed sounds matched", self.tab.freshness_var.get())
        tags = sorter_engine.list_indexed_tags(self.temp_dir.name)
        self.tab.tag_source_var.set("Live tags")
        self.tab.tag_group_var.set("All groups")
        self.tab._render_tag_browser(tags)
        self.root.update()
        self.assertEqual(["All groups", "Character"], list(self.tab.tag_group_picker["values"]))
        self.assertIn("Live: Character|Warm", self.tab.tag_list.get(0))
        self.tab.tag_list.selection_set(0)
        self.tab._tag_selected(None)
        self.root.update()
        self.assertEqual([self.paths[0]], list(self.tab._asset_paths.values()))
        self.select([self.paths[0]])
        deadline = time.monotonic() + 3
        while self.tab._selection_summary_queue is not None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIn("Character > Warm", self.tab.assigned_tags_text.get("1.0", "end"))
        for control in (self.tab.catalog_button, self.tab.rescan_button, self.tab.monitor_live_check):
            self.assertTrue(control.winfo_viewable())
            self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                 self.root.winfo_rootx() + self.root.winfo_width())
        self.assertGreaterEqual(
            self.tab.freshness_label.winfo_height(),
            self.tab.freshness_label.winfo_reqheight(),
        )

    def test_catalog_stop_waits_for_worker_and_keeps_previous_results(self):
        database = os.path.join(self.temp_dir.name, "Live-files-test.db")
        with open(database, "wb") as handle:
            handle.write(b"fixture")
        started = threading.Event()
        def slow_refresh(_root, _database, *, cancel):
            started.set()
            deadline = time.monotonic() + 3
            while not cancel() and time.monotonic() < deadline:
                time.sleep(0.01)
            if not cancel():
                raise ValueError("Cancellation timed out")
            raise live_catalog.CatalogCancelled()
        with mock.patch.object(live_catalog, "available_databases", return_value=(database,)), mock.patch.object(
            sorter_engine, "refresh_live_catalog_tags", side_effect=slow_refresh
        ):
            self.tab._refresh_live_catalog()
            self.assertTrue(started.wait(2))
            self.assertEqual("Stop Live catalog", self.tab.catalog_button.cget("text"))
            self.tab._refresh_live_catalog()
            self.wait_for_catalog()
        self.assertIn("previous snapshot retained", self.tab.freshness_var.get())
        self.assertEqual("Reload tags from Live", self.tab.catalog_button.cget("text"))

    def test_auto_play_follows_selection_and_respects_stop(self):
        preview = mock.Mock()
        self.tab._audio_preview = preview
        self.tab._auto_play.preview = preview
        self.assertFalse(hasattr(self.tab, "autoplay_check"))
        self.select(self.paths[:1])
        preview.play.assert_called_once_with(self.paths[0], allow_default_player=False)
        self.tab._show_selected_asset()
        self.tab.stop_sound()
        self.tab._show_selected_asset()
        self.assertEqual(1, preview.play.call_count)
        self.select(self.paths[1:])
        preview.play.assert_called_with(self.paths[1], allow_default_player=False)
        self.select(self.paths)
        self.assertGreater(preview.stop.call_count, 0)
        self.select(self.paths[:1])
        preview.play.assert_called_with(self.paths[0], allow_default_player=False)
        self.select(self.paths[1:])
        preview.play.assert_called_with(self.paths[1], allow_default_player=False)

    def test_waveform_click_seeks_the_selected_sound(self):
        preview = mock.Mock()
        self.tab._audio_preview = preview
        self.tab._auto_play.preview = preview
        self.tab.status_label_ref = mock.Mock()
        self.select(self.paths[:1])
        self.tab.waveform.select((self.paths[0],))
        self.tab.waveform._peaks = [(-0.5, 0.5)]
        self.tab.waveform._duration = 60.0
        width = self.tab.waveform_canvas.winfo_width()
        self.tab.waveform_canvas.event_generate("<Button-1>", x=(width - 1) // 2, y=5)
        preview.seek.assert_called_once()
        self.assertEqual(self.paths[0], preview.seek.call_args.args[0])
        self.assertAlmostEqual(60.0 * ((width - 1) // 2) / (width - 1), preview.seek.call_args.args[1])
        self.assertIn("Playing from", self.tab.status_label_ref.config.call_args.kwargs["text"])

    def test_auto_play_reports_errors_and_manual_playback_remains_available(self):
        preview = mock.Mock()
        preview.play.side_effect = OSError("preview unavailable")
        self.tab._audio_preview = preview
        self.tab._auto_play.preview = preview
        self.tab.status_label_ref = mock.Mock()
        self.select(self.paths[:1])
        self.assertIn("preview unavailable", self.tab.status_label_ref.config.call_args.kwargs["text"])
        self.assertIn("Play sound", self.tab.status_label_ref.config.call_args.kwargs["text"])
        self.tab.play_selected_sound()
        self.show_error.assert_called_once()

    def test_selecting_midi_stops_audio_without_automatic_playback(self):
        midi = os.path.join(self.temp_dir.name, "notes.mid")
        with open(midi, "wb") as handle:
            handle.write(b"midi")
        sorter_engine.index_asset(midi, self.temp_dir.name, "test", 1.0, [])
        self.tab._render_results(load_sidebar=False)
        preview = mock.Mock()
        self.tab._audio_preview = preview
        self.tab._auto_play.preview = preview
        self.select(self.paths[:1])
        preview.reset_mock()
        self.select([midi])
        preview.play.assert_not_called()
        preview.stop.assert_called()

    def test_inspector_separates_assignments_and_suggestions_from_tag_editing(self):
        self.assertIsNone(self.tab._live_batch_dialog)
        self.assertFalse(hasattr(self.tab, "tag_editor"))
        self.assertFalse(hasattr(self.tab, "personal_tag_entry"))
        self.assertFalse(hasattr(self.tab, "edit_local_tags_button"))
        self.select(self.paths)
        text = self.tab.assigned_tags_text.get("1.0", "end")
        self.assertIn("Live tags (catalog snapshot may be out of date)", text)
        self.assertNotIn("App-only", text)
        self.assertNotIn("only-first", text)
        self.assertIn("Generated (search / classification)", text)
        self.assertIn("category:Kicks (1/2)", text)
        self.assertEqual("disabled", self.tab.assigned_tags_text.cget("state"))
        self.assertFalse(hasattr(self.tab, "selection_notebook"))
        self.assertTrue(self.tab._tag_actions_enabled)
        self.assertFalse(hasattr(self.tab, "edit_live_tags_button"))
        self.select([])
        self.assertIn("Select sounds", self.tab.assigned_tags_text.get("1.0", "end"))
        self.assertFalse(self.tab._tag_actions_enabled)

    def test_edit_live_tags_warns_without_selection(self):
        self.assertFalse(self.tab._tag_actions_enabled)
        with mock.patch("tab_tags.show_notice") as show_notice, mock.patch.object(
            self.tab, "_load_live_tag_suggestions",
        ) as load_suggestions:
            self.tab._open_tag_editor()
        show_notice.assert_called_once()
        self.assertIn("Select", show_notice.call_args.args[2])
        load_suggestions.assert_not_called()

    def test_passive_metadata_poll_does_not_pulse_edit_button(self):
        self.select(self.paths[:1])
        self.assertEqual("normal", ("normal" if self.tab._tag_actions_enabled else "disabled"))
        self.assertFalse(hasattr(self.tab, "edit_live_tags_button"))
        self.assertEqual(gui_theme.THEME["btn_primary"], self.tab.filter_button.cget("bg"))
        self.tab._metadata_queue = queue.Queue()
        try:
            self.tab._show_selected_asset()
            self.assertEqual("normal", ("normal" if self.tab._tag_actions_enabled else "disabled"))
        finally:
            self.tab._metadata_queue = None
            self.tab._show_selected_asset()

    def test_one_live_editor_captures_selection_and_close_discards_without_writing(self):
        self.select(self.paths[:1])
        self.invoke_sound_action("Edit Live tags…")
        self.root.update()
        dialog = self.tab._live_batch_dialog
        self.wait_for_batch(dialog)
        self.assertTrue(dialog.winfo_ismapped())
        self.assertEqual((self.paths[0],), dialog.paths)
        self.assertFalse(hasattr(self.tab, "tag_editor"))
        dialog.group_var.set("Genres")
        dialog.tag_var.set("Unsaved")
        dialog.review_button.invoke()
        self.wait_for_batch(dialog)
        self.select(self.paths)
        self.assertEqual((self.paths[0],), dialog.paths)
        self.assertIn(self.paths[0], dialog.preview.get("1.0", "end"))
        self.assertNotIn(self.paths[1], dialog.preview.get("1.0", "end"))
        with mock.patch("live_tag_batch.ask_confirm", return_value=False):
            dialog.close()
        self.assertTrue(dialog.winfo_exists())
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()
        self.assertIsNone(self.tab._live_batch_dialog)
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))

    def test_consolidated_assignments_reload_select_remove_and_rename(self):
        ableton_tags.prepare_edit(self.paths, "Genres|Shared").commit()
        ableton_tags.prepare_edit(self.paths[:1], "Character|Partial").commit()
        dialog = self.open_batch()
        self.assertEqual("Live tags", dialog.assigned_heading.cget("text"))
        self.assertEqual(
            "Select a tag to remove or rename it.",
            dialog.assignment_instructions.cget("text"),
        )
        self.assertEqual("Make a change", dialog.edit_heading.cget("text"))
        self.assertEqual("Review", dialog.preview_heading.cget("text"))
        self.assertEqual(
            [("Character|Partial", "1/2"), ("Genres|Shared", "2/2")],
            self.assigned_rows(dialog)
        )
        dialog.assigned_tree.selection_set(dialog.assigned_tree.get_children()[0])
        self.root.update()
        self.assertEqual("Remove", dialog.action_var.get())
        self.assertEqual("Character|Partial", dialog.tag_var.get())
        self.assertIn("assigned to 1 of 2 selected sounds", dialog.status_var.get())
        self.assertIn("nothing is saved yet", dialog.status_var.get())
        dialog.action_var.set("Rename")
        dialog.replacement_var.set("Genres|Renamed")
        dialog.review()
        self.wait_for_batch(dialog)
        self.assertIn("- Character|Partial", dialog.preview.get("1.0", "end"))
        self.assertIn("+ Genres|Renamed", dialog.preview.get("1.0", "end"))
        dialog.save()
        self.wait_for_batch(dialog)
        self.assertIn("Changes saved", dialog.status_var.get())
        self.assertEqual(
            [("Genres|Renamed", "1/2"), ("Genres|Shared", "2/2")],
            self.assigned_rows(dialog)
        )
        ableton_tags.prepare_edit(self.paths, "Genres|Shared", "remove").commit()
        dialog.refresh_assignments()
        self.wait_for_batch(dialog)
        self.assertEqual([("Genres|Renamed", "1/2")], self.assigned_rows(dialog))
        self.assertIsNone(dialog.plan)
        self.assertEqual("disabled", str(dialog.save_button.cget("state")))

    def test_assignment_read_failure_is_explicit_and_never_enables_save(self):
        dialog = self.open_batch()
        with mock.patch.object(
            sorter_engine, "refresh_live_tag_cache", side_effect=ValueError("Invalid sidecar")
        ), mock.patch("live_tag_batch.messagebox.showerror") as error:
            dialog.refresh_assignments()
            self.wait_for_batch(dialog)
        self.assertIn("Invalid sidecar", error.call_args.args[1])
        self.assertIn("Could not read", dialog.status_var.get())
        self.assertIsNone(dialog.plan)
        self.assertEqual("disabled", str(dialog.save_button.cget("state")))
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))

    def test_assignment_read_is_background_and_single_flight(self):
        dialog = self.open_batch()
        release = threading.Event()
        started = threading.Event()
        original = sorter_engine.refresh_live_tag_cache
        threads = []
        def delayed(paths):
            threads.append(threading.current_thread())
            started.set()
            if not release.wait(3):
                raise ValueError("Test reader timed out")
            return original(paths)
        with mock.patch.object(sorter_engine, "refresh_live_tag_cache", side_effect=delayed) as read:
            try:
                dialog.refresh_assignments()
                self.assertTrue(started.wait(1))
                dialog.refresh_assignments()
                heartbeat = []
                self.root.after_idle(lambda: heartbeat.append(True))
                self.root.update()
                self.assertEqual([True], heartbeat)
                self.assertEqual("disabled", str(dialog.save_button.cget("state")))
                self.assertTrue(dialog.busy)
            finally:
                release.set()
            self.wait_for_batch(dialog)
        self.assertEqual(1, read.call_count)
        self.assertTrue(all(thread is not threading.main_thread() for thread in threads))

    def test_favorites_still_target_captured_selection_without_app_tags(self):
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.tab._select_all_matching()
        self.wait_for_select_all()
        with mock.patch("tab_tags.ask_confirm", return_value=False):
            self.tab.bulk_remove_favorite()
        with mock.patch("tab_tags.ask_confirm", return_value=True):
            self.tab._update_selected_tag("favorite")
        for path in self.paths:
            self.assertIn("favorite", sorter_engine.get_asset_tags(path))
            self.assertNotIn("shared", sorter_engine.get_asset_tags(path))
        with mock.patch("tab_tags.ask_confirm", return_value=True):
            self.tab.bulk_remove_favorite()
        for path in self.paths:
            self.assertNotIn("favorite", sorter_engine.get_asset_tags(path))
        self.assertEqual(set(), self.tab._selection_paths)
        self.select(self.paths[:1])
        with self.assertRaisesRegex(ValueError, "App-only tags have been removed"):
            self.tab._update_selected_tag("custom")
        for attribute in ("personal_tag_entry", "personal_tag_list", "add_tag_button", "bulk_add_tag"):
            self.assertFalse(hasattr(self.tab, attribute))

    def test_pagination_view_and_metadata_controls_are_grouped_by_scope(self):
        self.assertEqual("Previous page", self.tab.previous_page_button.cget("text"))
        self.assertEqual("Next page", self.tab.next_page_button.cget("text"))
        self.assertIn("Page 1", self.tab.page_label.cget("text"))
        self.assertIs(self.tab.previous_page_button.master, self.tab.next_page_button.master)
        self.assertIs(self.tab.page_label.master, self.tab.next_page_button.master)
        self.assertIs(self.tab.page_label.master.master, self.tab.asset_tree.master)
        self.assertIsNot(self.tab.inspector_toggle.master, self.tab.page_label.master)
        self.assertIs(self.tab.monitor_live_check.master.master, self.tab.freshness_label.master)
        self.assertIs(self.tab.catalog_button.master, self.tab.monitor_live_check.master)
        self.assertIn("details panel", self.tab.inspector_toggle.cget("text"))
        self.assertFalse(hasattr(self.tab, "selection_notebook"))
        self.select(self.paths[:1])
        self.assertIn("category:Kicks", self.tab.assigned_tags_text.get("1.0", "end"))
        self.assertTrue(self.tab.assigned_tags_text.winfo_ismapped())
        self.assertFalse(hasattr(self.tab, "sound_details_text"))
        for control in (self.tab.previous_page_button, self.tab.next_page_button, self.tab.page_label):
            self.assertTrue(control.winfo_ismapped(), str(control))
            self.assertGreaterEqual(control.winfo_rootx(), self.tab.asset_tree.winfo_rootx())
            self.assertLessEqual(
                control.winfo_rootx() + control.winfo_width(),
                self.tab.asset_tree.master.winfo_rootx() + self.tab.asset_tree.master.winfo_width()
            )
        self.assertGreater(
            self.tab.monitor_live_check.winfo_rooty(),
            self.tab.browser_panes.winfo_rooty() + self.tab.browser_panes.winfo_height()
        )
        bottom = [self.tab.monitor_live_check,
                  self.tab.catalog_button, self.tab.rescan_button]
        for left, right in zip(bottom, bottom[1:]):
            self.assertTrue(right.winfo_ismapped(), str(right))
            self.assertLessEqual(left.winfo_rootx() + left.winfo_width(), right.winfo_rootx())
        self.assertLessEqual(
            self.tab.rescan_button.winfo_rootx() + self.tab.rescan_button.winfo_width(),
            self.tab.winfo_rootx() + self.tab.winfo_width(),
        )
        connection = sorter_engine._asset_index_connection()
        try:
            connection.executemany(
                "INSERT INTO asset_tags(asset_path, tag, enabled, source) VALUES (?, ?, ?, ?)",
                [
                    (self.paths[0], "ableton:Genres|Ambient", 1, "ableton"),
                    (self.paths[0], "category:Disabled", 0, "generated"),
                    (self.paths[0], "hidden-personal", 0, "personal"),
                ]
            )
            connection.commit()
        finally:
            connection.close()
        with mock.patch.object(ableton_tags.TagEdit, "commit") as write:
            self.select(self.paths)
            text = self.tab.assigned_tags_text.get("1.0", "end")
            self.assertIn("Genres > Ambient (1/2)", text)
            self.assertIn("category:Kicks (1/2)", text)
            self.assertNotIn("only-first", text)
            self.assertNotIn("category:Disabled", text)
            self.assertNotIn("hidden-personal", text)
            self.assertNotIn("\nshared\n", text)
            self.select(self.paths[:1])
            self.assertIn("Genres > Ambient", self.tab.assigned_tags_text.get("1.0", "end"))
            self.assertNotIn("category:Disabled", self.tab.assigned_tags_text.get("1.0", "end"))
            self.assertFalse(hasattr(self.tab, "sound_details_text"))
            write.assert_not_called()


    def test_live_vocabulary_augments_cached_custom_suggestions_without_assigning_tags(self):
        vocabulary = ("Genres", "Genres|Ambient", "My Group|Subgroup|Custom", "Drums|Snare|Rim")
        self.tab.live_group_var.set("My Group")
        self.tab.live_tag_var.set("Keep typed value")
        before = sorter_engine.list_indexed_tags(library_root=self.temp_dir.name)
        batch = self.open_batch()
        batch.tag_var.set("Keep typed value")
        with mock.patch("live_catalog.available_databases", return_value=("chosen.db",)), mock.patch(
            "live_catalog.read_vocabulary", return_value=vocabulary
        ) as read, mock.patch.object(ableton_tags.TagEdit, "commit") as write:
            self.tab._load_live_tag_suggestions()
            self.wait_for_vocabulary()
            self.assertEqual(
                ("Drums|Snare|Rim", "Genres|Ambient", "My Group|Subgroup|Custom"),
                batch.tag_entry.cget("values")
            )
            self.assertIn("My Group", batch.group_entry.cget("values"))
            self.assertNotIn("Format", batch.group_entry.cget("values"))
            self.assertEqual("Keep typed value", batch.tag_var.get())
            self.assertEqual("My Group", batch.group_var.get())
            self.tab._load_live_tag_suggestions()
            read.assert_called_once_with("chosen.db")
            batch.load_suggestions()
            self.assertIn("My Group", batch.group_entry.cget("values"))
            write.assert_not_called()
        self.assertEqual(before, sorter_engine.list_indexed_tags(library_root=self.temp_dir.name))

    def test_vocabulary_requires_database_choice_and_surfaces_read_errors(self):
        self.tab._live_vocabulary = ("Genres|Keep",)
        with mock.patch("live_catalog.available_databases", return_value=("one.db", "two.db")), mock.patch(
            "live_catalog.read_vocabulary"
        ) as read:
            self.tab._load_live_tag_suggestions()
            read.assert_not_called()
        with mock.patch("live_catalog.available_databases", return_value=("one.db",)), mock.patch(
            "live_catalog.read_vocabulary", side_effect=ValueError("Invalid vocabulary")
        ):
            self.tab._load_live_tag_suggestions()
            self.wait_for_vocabulary()
        self.assertEqual(("Genres|Keep",), self.tab._live_vocabulary)
        self.assertIn("Invalid vocabulary", self.show_error.call_args.args[1])
        self.assertIsNone(self.tab._live_vocabulary_database)

    def test_library_has_one_editable_browser_and_keeps_vocabulary_choice(self):
        self.assertFalse(hasattr(self.tab, "library_source_picker"))
        self.assertFalse(hasattr(self.tab, "_catalog_panel"))
        self.select(self.paths)
        self.tab._open_tag_editor()
        with mock.patch("tab_tags.filedialog.askopenfilename", return_value="selected.db"), mock.patch(
            "live_catalog.read_vocabulary", return_value=("Genres|Ambient", "Custom|Sub|Tag")
        ) as read, mock.patch.object(ableton_tags.TagEdit, "commit") as write:
            self.tab._choose_live_vocabulary_database()
            self.wait_for_vocabulary()
        read.assert_called_once_with("selected.db")
        write.assert_not_called()
        self.assertIn("Custom|Sub|Tag", self.tab._live_batch_dialog.tag_entry.cget("values"))
        self.assertEqual("selected.db", self.tab._selected_vocabulary_database)

    def test_library_help_explains_catalog_snapshot(self):
        with mock.patch("tab_tags.show_notice") as notice:
            self.tab._explain_tag_sources()
        help_text = notice.call_args.args[2]
        self.assertIn("Change suggestion source…", help_text)
        self.assertNotIn("Ableton catalog", help_text)
        self.tab._render_tag_browser([])
        self.assertIn("0 Live", self.tab.tag_browser_status.cget("text"))
        self.assertIn("catalog tags may be out of date", self.tab.tag_browser_status.cget("text"))

    def test_panes_resize_and_inspector_collapses_without_losing_selection(self):
        self.select(self.paths[:1])
        self.assertEqual(3, len(self.tab.browser_panes.panes()))
        before = self.tab.browser_panes.sash_coord(0)[0]
        self.tab.browser_panes.sash_place(0, before + 30, 0)
        self.root.update()
        self.assertGreater(self.tab.browser_panes.sash_coord(0)[0], before)
        self.assertEqual("normal", ("normal" if self.tab._tag_actions_enabled else "disabled"))
        self.assertTrue(self.tab.find_related_button.winfo_ismapped())
        self.assertIsNone(self.tab._live_batch_dialog)
        self.assertGreater(self.tab.assigned_tags_text.winfo_height(), 20)
        self.assertLess(
            self.tab.find_related_button.winfo_rootx() + self.tab.find_related_button.winfo_width(),
            self.root.winfo_rootx() + self.root.winfo_width()
        )
        self.tab.inspector_toggle.invoke()
        self.root.update()
        self.assertEqual(2, len(self.tab.browser_panes.panes()))
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.tab.inspector_toggle.invoke()
        self.root.update()
        self.assertEqual(3, len(self.tab.browser_panes.panes()))
        self.assertEqual(self.paths[:1], self.tab._selected_paths())

    def test_empty_selection_disables_editing_and_clears_waveform(self):
        self.select(self.paths[:1])
        self.tab.waveform_canvas.create_line(0, 0, 20, 20)
        self.select([])
        self.assertEqual("No sounds selected", self.tab.selection_count_var.get())
        for control in (self.tab.play_button, self.tab.find_related_button):
            self.assertEqual("disabled", control.cget("state"))
        self.assertFalse(self.tab._sound_actions_enabled)
        self.assertFalse(self.tab._tag_actions_enabled)
        self.assertEqual((), self.tab.waveform_canvas.find_all())
        self.assertIsNone(self.tab._live_batch_dialog)

    def test_context_favorites_apply_and_remove_without_exposed_buttons(self):
        self.select(self.paths[:1])
        self.root.update()
        self.assertFalse(hasattr(self.tab, "favorite_button"))
        self.invoke_sound_action("Add to Favorites")
        self.assertIn("favorite", sorter_engine.get_indexed_asset(self.paths[0])["tags"])
        self.select(self.paths[:2])
        self.root.update()
        self.invoke_sound_action("Remove from Favorites")
        for path in self.paths:
            self.assertNotIn("favorite", sorter_engine.get_indexed_asset(path)["tags"])
        self.select(self.paths[:1])
        self.root.update()
        self.assertFalse(hasattr(self.tab, "unfavorite_button"))

    def test_playback_after_removing_favorites_from_filtered_results(self):
        sorter_engine.bulk_update_asset_tags(self.paths, "favorite")
        self.tab._active_collection = "Favorites"
        self.tab.favorites_only = True
        self.tab._render_results(load_sidebar=False)
        self.root.update()
        self.select(self.paths[:1])
        self.invoke_sound_action("Remove from Favorites")
        self.root.update()
        self.assertNotIn(self.paths[0], self.tab._asset_paths.values())
        self.select(self.paths[1:])
        self.assertEqual(self.paths[1:], self.tab._selected_paths())
        self.assertTrue(self.tab.playback_row.winfo_ismapped())
        self.assertEqual("normal", self.tab.play_button.cget("state"))
        with mock.patch.object(self.tab, "_play_sound") as play:
            self.open_sound_menu().invoke("Play sound")
        play.assert_called_once_with(self.paths[1])

    def test_playback_after_removing_captured_favorites_across_pages(self):
        sorter_engine.bulk_update_asset_tags(self.paths, "favorite")
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.tab._select_all_matching()
        self.wait_for_select_all()
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        with mock.patch("tab_tags.ask_confirm", return_value=True):
            self.tab.bulk_remove_favorite()
        self.root.update()
        self.select(self.paths[:1])
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.assertTrue(self.tab.playback_row.winfo_ismapped())
        with mock.patch.object(self.tab, "_play_sound") as play:
            self.open_sound_menu().invoke("Play sound")
        play.assert_called_once_with(self.paths[0])

    def test_failed_or_cancelled_favorite_removal_keeps_selection(self):
        sorter_engine.bulk_update_asset_tags(self.paths, "favorite")
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.tab._select_all_matching()
        self.wait_for_select_all()
        with mock.patch("tab_tags.ask_confirm", return_value=False):
            self.tab.bulk_remove_favorite()
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        with mock.patch("tab_tags.ask_confirm", return_value=True), \
                mock.patch.object(sorter_engine, "bulk_update_asset_tags",
                                  side_effect=ValueError("Could not update favorites")):
            self.tab.bulk_remove_favorite()
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.show_error.assert_called_once()

    def test_removing_one_favorite_in_all_sounds_preserves_selection(self):
        sorter_engine.bulk_update_asset_tags(self.paths[:1], "favorite")
        self.select(self.paths[:1])
        self.invoke_sound_action("Remove from Favorites")
        self.root.update()
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.assertTrue(self.tab.playback_row.winfo_ismapped())

    def test_collections_scrollbar_at_minimum_size(self):
        self.root.geometry("1020x700")
        self.tab._refresh_collections([], {})
        self.root.update()
        scrollbar = self.tab.collection_scrollbar
        self.assertTrue(scrollbar.winfo_ismapped())
        self.assertLess(float(scrollbar.get()[1]), 1.0)
        scrollbar.event_generate("<ButtonPress-1>", x=scrollbar.winfo_width() // 2,
                                 y=scrollbar.winfo_height() - 3)
        scrollbar.event_generate("<ButtonRelease-1>", x=scrollbar.winfo_width() // 2,
                                 y=scrollbar.winfo_height() - 3)
        self.root.update()
        self.assertGreater(self.tab.collection_list.yview()[0], 0.0)

    def test_library_hints_are_cached_explainable_and_clear_on_multiselection(self):
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Snare").commit()
        sorter_engine.refresh_live_tag_cache(self.paths[:1])
        self.select(self.paths[:1])
        self.tab._show_selected_asset()
        self.assertIn("Snare", self.tab.assigned_tags_text.get("1.0", "end"))
        self.select(self.paths)
        self.assertFalse(hasattr(self.tab, "recommendation_text"))
        self.assertTrue(os.path.isfile(self.paths[0]))


    def test_inline_preview_survives_initial_idle_assignment_read(self):
        self.select(self.paths[:1])
        self.tab._edit_live_tags(self.paths[:1], "Sounds|Custom label", "add")
        dialog = self.tab._live_batch_dialog
        deadline = time.monotonic() + 4
        while dialog.results.empty() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(dialog.results.empty())
        dialog.finish()
        self.assertIsNotNone(dialog.plan)
        self.root.update_idletasks()
        self.assertFalse(dialog.busy)
        self.assertIsNotNone(dialog.plan)
        self.assertEqual("normal", str(dialog.save_button.cget("state")))
        self.finish_inline_change()
        self.assertIn("Sounds|Custom label", ableton_tags.sample_tags(self.paths[0]))

    def test_inline_custom_tags_round_trip_in_every_verified_group(self):
        self.select(self.paths[:1])
        for group in ableton_tags.TAG_GROUPS:
            with self.subTest(group=group), mock.patch("tab_tags.ask_confirm", return_value=True):
                self.tab.live_group_var.set(group)
                self.tab.live_tag_var.set("Custom label")
                self.preview_inline("add")
                self.finish_inline_change()
                self.assertIn(f"{group}|Custom label", ableton_tags.sample_tags(self.paths[0]))
                self.assertIn(f"{group}|Custom label", sorter_engine.get_indexed_asset(self.paths[0])["ableton_tags"])
                self.preview_inline("remove")
                self.finish_inline_change()
                self.assertNotIn(f"{group}|Custom label", ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[1]))

    def test_group_qualification_preserves_explicit_hierarchies_and_rejects_bad_groups(self):
        self.assertEqual("Genres|Custom|Deep", ableton_tags.qualify_tag("Genres|Custom|Deep", "Sounds"))
        self.assertEqual("My Group|Custom", ableton_tags.qualify_tag("Custom", "My Group"))
        for group in ("", "Sounds|Bass", "Bad\nGroup"):
            with self.assertRaises(ValueError):
                ableton_tags.qualify_tag("Custom", group)

    def test_batch_group_choice_rename_and_review_invalidation(self):
        dialog = self.open_batch()
        dialog.group_var.set("Genres")
        dialog.tag_var.set("Custom genre")
        dialog.enqueue()
        dialog.review()
        self.wait_for_batch(dialog)
        self.assertIsNotNone(dialog.plan)
        dialog.group_var.set("Character")
        self.assertIsNone(dialog.plan)
        self.assertEqual("normal", str(dialog.save_button.cget("state")))
        # A plain rename target uses the chosen group; explicit source keeps its own.
        dialog.action_var.set("rename")
        dialog.tag_var.set("Genres|Custom genre")
        dialog.replacement_var.set("Custom character")
        dialog.enqueue()
        self.assertEqual("Genres|Custom genre", dialog.operations[-1].tag)
        self.assertEqual("Character|Custom character", dialog.operations[-1].replacement)
        dialog.review()
        self.wait_for_batch(dialog)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.save()
            self.wait_for_batch(dialog)
        for path in self.paths:
            self.assertEqual(["Character|Custom character"], ableton_tags.sample_tags(path))

    def test_editor_offers_the_live_tag_for_a_one_shot_type_folder_until_it_is_saved(self):
        kicks = os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Kicks", "Pack")
        os.makedirs(kicks)
        filed = []
        for name in ("a.wav", "b.wav"):
            path = os.path.join(kicks, name)
            with open(path, "wb") as handle:
                handle.write(b"unchanged sound")
            sorter_engine.index_asset(path, kicks, "test", 1.0, [])
            filed.append(path)
        self.tab._render_results(load_sidebar=False)
        self.root.update()
        dialog = self.open_batch()
        self.assertFalse(dialog.folder_suggestion.winfo_ismapped())
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()

        self.select(filed)
        self.tab._open_live_batch()
        self.root.update()
        dialog = self.tab._live_batch_dialog
        self.wait_for_batch(dialog)
        self.root.update()
        self.assertTrue(dialog.folder_suggestion.winfo_ismapped())
        self.assertIn("Drums|Kick", dialog.folder_suggestion_label.cget("text"))
        dialog.folder_suggestion_button.invoke()
        self.assertEqual(("Add", "Drums", "Drums|Kick"), (
            dialog.action_var.get(), dialog.group_var.get(), dialog.tag_var.get()))
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.save()
            self.wait_for_batch(dialog)
            self.wait_for_batch(dialog)
        for path in filed:
            self.assertEqual(["Drums|Kick"], ableton_tags.sample_tags(path))
        self.root.update()
        self.assertFalse(dialog.folder_suggestion.winfo_ismapped())

    def test_editor_prefers_the_tag_the_sounds_fingerprints_agree_on(self):
        kicks = os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Kicks")
        os.makedirs(kicks)
        filed = []
        for name in ("a.wav", "b.wav"):
            path = os.path.join(kicks, name)
            with open(path, "wb") as handle:
                handle.write(b"unchanged sound")
            sorter_engine.index_asset(path, kicks, "test", 1.0, [])
            filed.append(path)
        self.tab._render_results(load_sidebar=False)
        self.root.update()
        snare = sound_match.live_tag_for_folder("Snares")
        self.select(filed)
        with mock.patch.object(sound_match, "sounds_like",
                               return_value={"label": "Snares", "count": 2, "checked": 2}) as heard:
            self.tab._open_live_batch()
            dialog = self.tab._live_batch_dialog
            self.wait_for_batch(dialog)
            deadline = time.monotonic() + 5
            while dialog.folder_tag != snare and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        self.assertEqual(set(filed), set(heard.call_args.args[0]))
        self.assertEqual(snare, dialog.folder_tag)
        text = dialog.folder_suggestion_label.cget("text")
        self.assertIn("by fingerprint 2 of 2 sound like Snares", text)
        self.assertIn(f"Tag them {snare}?", text)
        dialog.folder_suggestion_button.invoke()
        self.assertEqual(snare, dialog.tag_var.get())
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()

    def test_editor_reports_failed_sound_suggestion_without_disabling_tag_edits(self):
        detail = "broken sidecar " + ("long-folder-name\\" * 20) + "problem.xmp"
        with mock.patch.object(sound_match, "sounds_like", side_effect=ValueError(detail)):
            dialog = self.open_batch()
            deadline = time.monotonic() + 5
            while "broken sidecar" not in dialog.folder_suggestion_label.cget("text") and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        dialog.geometry("680x740")
        self.root.update()
        self.assertIn("Could not check sounds", dialog.folder_suggestion_label.cget("text"))
        self.assertIn("broken sidecar", dialog.folder_suggestion_label.cget("text"))
        self.assertTrue(dialog.folder_suggestion.winfo_ismapped())
        self.assertEqual("disabled", str(dialog.folder_suggestion_button.cget("state")))
        self.assertEqual("normal", str(dialog.tag_entry.cget("state")))
        self.assertTrue(dialog.save_button.winfo_ismapped())
        self.assertLessEqual(dialog.save_button.winfo_rooty() + dialog.save_button.winfo_height(),
                             dialog.winfo_rooty() + dialog.winfo_height())
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()

    def test_editor_keeps_folder_suggestion_when_sound_check_fails(self):
        kicks = os.path.join(self.temp_dir.name, "Samples", "One-Shots", "Kicks")
        os.makedirs(kicks)
        path = os.path.join(kicks, "sample.wav")
        with open(path, "wb") as handle:
            handle.write(b"unchanged sound")
        sorter_engine.index_asset(path, kicks, "test", 1.0, [])
        self.tab._render_results(load_sidebar=False)
        self.root.update()
        self.select([path])
        with mock.patch.object(sound_match, "sounds_like", side_effect=ValueError("broken sidecar")):
            self.tab._open_live_batch()
            dialog = self.tab._live_batch_dialog
            self.wait_for_batch(dialog)
            deadline = time.monotonic() + 5
            while "broken sidecar" not in dialog.folder_suggestion_label.cget("text") and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        text = dialog.folder_suggestion_label.cget("text")
        self.assertIn("Drums|Kick", text)
        self.assertIn("Could not check sounds", text)
        self.assertIn("broken sidecar", text)
        self.assertEqual("normal", str(dialog.folder_suggestion_button.cget("state")))
        dialog.folder_suggestion_button.invoke()
        self.assertEqual("Drums|Kick", dialog.tag_var.get())
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()

    def live_rows(self):
        text = self.tab.assigned_tags_text.get("1.0", "end")
        if "Live tags (catalog snapshot may be out of date)" not in text:
            return []
        section = text.split("Live tags (catalog snapshot may be out of date)\n", 1)[1]
        import re
        rows = []
        for line in section.strip().splitlines():
            if line == "Live Collections":
                break
            if not line.strip():
                continue
            if line == "None":
                continue
            match = re.fullmatch(r"(.*) \(([\d,]+)/([\d,]+)\)", line)
            if match:
                tag, count, total = match.groups()
                count, total = count.replace(",", ""), total.replace(",", "")
                rows.append((tag.replace(" > ", "|"), f"{count}/{total} {'all' if count == total else 'some'}"))
            else:
                rows.append((line.replace(" > ", "|"), "1/1 all"))
        return rows

    def test_selection_summary_displays_live_collections_separately(self):
        self.select(self.paths[:1])
        self.tab._show_selected_asset(selection_summary={
            "generated_counts": {"category:Kicks": 1},
            "live_counts": {"Sounds|Kick": 1},
            "collection_counts": {"Favorites": 1},
        })

        text = self.tab.assigned_tags_text.get("1.0", "end")
        self.assertIn("Live tags (catalog snapshot may be out of date)\nSounds > Kick", text)
        self.assertIn("Live Collections\nFavorites", text)

    def preview_inline(self, action="add"):
        try:
            tag = ableton_tags.qualify_tag(self.tab.live_tag_var.get(), self.tab.live_group_var.get())
        except ValueError as error:
            self.show_error("Live tags", str(error))
            return
        self.tab._edit_live_tags(self.tab._selected_paths(), tag, action)

    def suggestion_editor(self):
        if self.tab._live_batch_dialog is None:
            self.select(self.paths)
            self.tab._open_live_batch()
            self.root.update()
            self.wait_for_batch(self.tab._live_batch_dialog)
        return self.tab._live_batch_dialog

    def assigned_rows(self, dialog):
        return [
            dialog.assigned_tree.item(item, "values")
            for item in dialog.assigned_tree.get_children()
        ]

    def test_editor_previews_and_removes_catalog_only_tag(self):
        database = os.path.join(self.temp_dir.name, "Live-files-test.db")
        with open(database, "wb") as handle:
            handle.write(b"fixture")
        sample = live_catalog.CatalogSample(
            self.paths[0], (), ("Type|One Shot",), ()
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.temp_dir.name, database)
        self.select(self.paths[:1])
        self.tab._open_live_batch()
        self.root.update()
        dialog = self.tab._live_batch_dialog
        self.wait_for_batch(dialog)
        self.assertEqual([("Type|One Shot", "1/1")], self.assigned_rows(dialog))
        dialog.assigned_tree.selection_set(dialog.assigned_tree.get_children()[0])
        self.root.update()
        self.assertEqual("Remove", dialog.action_var.get())
        dialog.review()
        self.wait_for_batch(dialog)
        self.assertIn("- Type|One Shot", dialog.preview.get("1.0", "end"))
        self.assertEqual([], ableton_tags.read_sample_metadata(self.paths[:1])[
            os.path.normcase(os.path.abspath(self.paths[0]))
        ]["hidden_tags"])
        dialog.save()
        self.wait_for_batch(dialog)
        self.assertEqual(["Type|One Shot"], ableton_tags.read_sample_metadata(self.paths[:1])[
            os.path.normcase(os.path.abspath(self.paths[0]))
        ]["hidden_tags"])
        self.assertEqual([], self.assigned_rows(dialog))
        self.assertNotIn(
            ("ableton:Type|One Shot", 1), sorter_engine.list_indexed_tags(self.temp_dir.name)
        )

    def test_editor_rejects_changed_catalog_after_review(self):
        database = os.path.join(self.temp_dir.name, "Live-files-test.db")
        with open(database, "wb") as handle:
            handle.write(b"fixture")
        sample = live_catalog.CatalogSample(self.paths[0], (), ("Type|One Shot",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.temp_dir.name, database)
        self.select(self.paths[:1])
        self.tab._open_live_batch()
        dialog = self.tab._live_batch_dialog
        self.wait_for_batch(dialog)
        dialog.assigned_tree.selection_set(dialog.assigned_tree.get_children()[0])
        self.root.update()
        dialog.review()
        self.wait_for_batch(dialog)
        changed = live_catalog.CatalogSample(self.paths[0], (), ("Type|Loop",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(changed,)):
            sorter_engine.refresh_live_catalog_tags(self.temp_dir.name, database)
        with mock.patch("live_tag_batch.messagebox.showerror") as error:
            dialog.save()
            self.wait_for_batch(dialog)
        self.assertIn("catalog tags changed", error.call_args.args[1])
        self.assertEqual([], ableton_tags.read_sample_metadata(self.paths[:1])[
            os.path.normcase(os.path.abspath(self.paths[0]))
        ]["hidden_tags"])

    def test_editor_explains_inherited_tag_cannot_be_removed(self):
        database = os.path.join(self.temp_dir.name, "Live-files-test.db")
        with open(database, "wb") as handle:
            handle.write(b"fixture")
        tag = "Sounds|Woodwind"
        sample = live_catalog.CatalogSample(
            self.paths[0], (tag,), (), (), additional=(tag,), metadata_details=(f"IKey: {tag}",)
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.temp_dir.name, database)
        self.select(self.paths[:1])
        self.tab._open_live_batch()
        dialog = self.tab._live_batch_dialog
        self.wait_for_batch(dialog)
        dialog.assigned_tree.selection_set(dialog.assigned_tree.get_children()[0])
        self.root.update()
        with mock.patch("live_tag_batch.messagebox.showerror") as error:
            dialog.review()
            self.wait_for_batch(dialog)
        self.assertIn("inherited from a folder", error.call_args.args[1])
        self.assertIsNone(dialog.plan)
        self.assertEqual([], ableton_tags.read_sample_metadata(self.paths[:1])[
            os.path.normcase(os.path.abspath(self.paths[0]))
        ]["hidden_tags"])

    def set_browser_tags_from_index(self):
        self.tab._cached_tags = sorter_engine.list_indexed_tags(self.temp_dir.name)
        self.tab._render_tag_browser(self.tab._cached_tags)
        self.root.update()

    def test_tag_browser_prioritizes_live_and_navigates_sources_groups_and_find(self):
        for tag in ("Sounds|Bass|Deep", "Character|Warm", "Instrument|Synth"):
            ableton_tags.prepare_edit(self.paths[:1], tag).commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.set_browser_tags_from_index()
        self.assertEqual(
            ("All groups", "Character", "Instrument", "Sounds"),
            self.tab.tag_group_picker.cget("values")
        )
        self.assertEqual(
            ["ableton:Character|Warm", "ableton:Instrument|Synth", "ableton:Sounds|Bass|Deep"],
            [row[0] for row in self.tab._tag_browser_rows[:3]]
        )
        self.tab.tag_source_var.set("Live tags")
        self.tab.tag_group_var.set("Sounds")
        self.tab._tag_navigation_changed()
        self.assertEqual(["ableton:Sounds|Bass|Deep"], [row[0] for row in self.tab._tag_browser_rows])
        self.tab.tag_search_var.set("DEEP")
        self.tab._tag_navigation_changed()
        self.assertEqual(1, len(self.tab._tag_browser_rows))
        self.tab.tag_source_var.set("Generated tags")
        self.tab.tag_search_var.set("category:")
        self.tab._tag_navigation_changed()
        self.assertEqual("disabled", str(self.tab.tag_group_picker.cget("state")))
        self.assertEqual({"category:Kicks", "category:Snares"}, {row[0] for row in self.tab._tag_browser_rows})
        self.tab.tag_source_var.set("Local tags")
        self.tab.tag_search_var.set("shared")
        self.tab._tag_navigation_changed()
        self.assertEqual([], self.tab._tag_browser_rows)
        self.assertNotIn("Local tags", self.tab.tag_source_picker.cget("values"))
        self.show_error.assert_not_called()

    def test_discovery_builder_filters_and_selects_matching_sounds(self):
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Bass").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths)
        self.assertTrue(self.tab._add_discovery_filters(
            ["ableton:Sounds|Bass", "category:Snares"], "Match any",
            "Any manual Live tags", "Character"
        ))
        self.root.update()
        self.assertEqual(set(self.paths), set(self.tab._asset_paths.values()))
        self.assertEqual(set(), self.tab._selection_paths)
        search = self.tab.search_var.get()
        self.assertIn('"anytag:ableton:Sounds|Bass"', search)
        self.tab._select_all_matching()
        self.wait_for_select_all()
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.show_error.assert_not_called()

    def test_library_omits_app_saved_searches_and_page_select_button(self):
        self.assertFalse(hasattr(self.tab, "saved_collection_list"))
        self.assertFalse(hasattr(self.tab, "save_collection_button"))
        self.assertEqual(
            {"Select all matching", "Clear selection"},
            set(self.tab._selection_buttons),
        )

    def test_select_all_shortcut_captures_matches_across_pages(self):
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.root.update()
        self.assertEqual(1, len(self.tab.asset_tree.get_children()))
        self.assertTrue(self.tab.asset_tree.bind("<Command-a>"))
        self.tab.asset_tree.focus_force()
        self.tab.asset_tree.event_generate("<Control-a>")
        self.root.update()
        self.wait_for_select_all()
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))

    def test_search_shortcut_stays_in_main_window_and_cleans_up_its_binding(self):
        calls = []
        self.root.report_callback_exception = mock.Mock()
        self.root.bind("<Control-f>", lambda _event: calls.append("other"), add="+")
        dialog = tk.Toplevel(self.root)
        entry = tk.Entry(dialog)
        entry.pack()
        self.root.update()
        entry.focus_force()
        entry.event_generate("<Control-f>")
        self.root.update()
        self.assertIs(entry, self.root.focus_get())
        self.assertEqual([], calls)
        dialog.destroy()

        with mock.patch.object(self.tab, "toggle_selected_favorite") as toggle:
            self.tab.asset_tree.focus_force()
            self.tab.asset_tree.event_generate("<KeyPress-f>")
            self.root.update()
            toggle.assert_not_called()
            self.select(self.paths[:1])
            self.tab.asset_tree.event_generate("<Alt-KeyPress-f>")
            self.root.update()
            toggle.assert_not_called()
            self.tab.asset_tree.event_generate("<Control-f>")
            self.root.update()
            toggle.assert_not_called()
            self.assertIs(self.tab.search_entry, self.root.focus_get())
            self.tab.asset_tree.focus_force()
            self.tab.asset_tree.event_generate("<KeyPress-f>")
            self.root.update()
            toggle.assert_called_once_with()
        self.tab.after_cancel(self.tab._library_work_after_id)
        self.tab.destroy()
        self.root.focus_force()
        self.root.event_generate("<Control-f>")
        self.root.update()
        self.assertEqual(["other"], calls)
        self.root.report_callback_exception.assert_not_called()

    def test_discovery_builder_untagged_and_excluded_tag_modes(self):
        ableton_tags.prepare_edit(self.paths[:1], "Character|Warm").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.assertTrue(self.tab._add_discovery_filters([], "Match all", "No manual Live tags", ""))
        self.assertEqual(self.paths[1:], list(self.tab._asset_paths.values()))
        self.tab._clear_all_filters()
        self.assertTrue(self.tab._add_discovery_filters(
            ["ableton:Character|Warm"], "Exclude selected", "Any manual Live tags", ""
        ))
        self.assertEqual(self.paths[1:], list(self.tab._asset_paths.values()))
        self.show_error.assert_not_called()

    def test_discovery_invalid_inputs_preserve_search_and_selection(self):
        self.select(self.paths)
        before = self.tab.search_var.get()
        for tags, group in (([], ""), ([], "Sounds|Bass"), (['Bad"Tag'], ""), ([], 'Bad"Group')):
            self.assertFalse(self.tab._add_discovery_filters(tags, "Match all", "Any manual Live tags", group))
        self.assertEqual(4, self.show_error.call_count)
        self.assertEqual(before, self.tab.search_var.get())
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))

    def test_discovery_dialog_controls_fit_minimum_size(self):
        self.tab._open_discovery_filters()
        dialog, listing, buttons = self.discovery_widgets()
        self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
        self.assert_discovery_fits(dialog)
        for control in dialog.winfo_children():
            if not control.winfo_ismapped():
                continue
            self.assertLessEqual(control.winfo_rootx() + control.winfo_width(), dialog.winfo_rootx() + dialog.winfo_width())
            self.assertLessEqual(control.winfo_rooty() + control.winfo_height(), dialog.winfo_rooty() + dialog.winfo_height())
        for option, color in (
            ("background", "bg_field"), ("foreground", "fg_light"),
            ("selectbackground", "tag_enabled"), ("selectforeground", "fg_light"),
            ("highlightbackground", "border"), ("highlightcolor", "tag_enabled")
        ):
            self.assertEqual(gui_theme.THEME[color], listing.cget(option))
        listing.selection_set(0)
        self.assertEqual((0,), listing.curselection())
        dialog.destroy()

    def test_discovery_advanced_options_are_optional_and_keep_their_search_behavior(self):
        tags = [("ableton:Sounds|Bass", 2), ("category:Kicks", 1)]
        with mock.patch.object(sorter_engine, "list_indexed_tags", return_value=tags):
            self.tab._open_discovery_filters()
            dialog, listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            pickers = [
                widget for frame in dialog.winfo_children() for widget in frame.winfo_children()
                if isinstance(widget, ttk.Combobox)
            ]
            self.assertFalse(any(picker.winfo_ismapped() for picker in pickers))
            buttons["More options…"].invoke()
            self.root.update()
            options = next(frame for frame in dialog.winfo_children() if frame.winfo_name() == "discovery_options")
            pickers = [widget for widget in options.winfo_children() if isinstance(widget, ttk.Combobox)]
            self.assertEqual(3, len(pickers))
            self.assertTrue(all(picker.winfo_ismapped() for picker in pickers))
            self.assert_discovery_fits(dialog)
            pickers[0].set("Any selected tag")
            pickers[1].set("No manual Live tags")
            pickers[2].set("Character")
            self.assertTrue(listing.bind("<Command-a>"))
            listing.focus_force()
            listing.event_generate("<Control-a>")
            self.root.update()
            self.assertEqual((0, 1), listing.curselection())
            listing.selection_clear(0, "end")
            search_before = self.tab.search_var.get()
            buttons["Select all tags"].invoke()
            self.root.update()
            self.assertEqual((0, 1), listing.curselection())
            self.assertEqual(search_before, self.tab.search_var.get())
            buttons["Add to search"].invoke()
            search = self.tab.search_var.get()
            self.assertIn('"anytag:ableton:Sounds|Bass"', search)
            self.assertIn('"anytag:category:Kicks"', search)
            self.assertIn("live:none", search)
            self.assertIn('"missing-group:Character"', search)
            self.assertFalse(dialog.winfo_exists())

    def test_discovery_loads_off_thread_and_populates_in_batches(self):
        started = threading.Event()
        release = threading.Event()
        worker_threads = []
        tags = [(f"name:tag-{index:04}", 1) for index in reversed(range(600))]
        tags += [("ableton:Sounds|Bass", 2), ("legacy-label", 3)]

        def slow_query(root):
            worker_threads.append(threading.get_ident())
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release the tag query")
            return tags

        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=slow_query):
            try:
                self.tab._open_discovery_filters()
                dialog, listing, buttons = self.discovery_widgets()
                self.assertTrue(started.wait(2))
                self.root.update()
                self.assert_discovery_fits(dialog)
                self.assertNotEqual(threading.get_ident(), worker_threads[0])
                self.assertEqual("disabled", str(buttons["Add to search"].cget("state")))
                self.assertEqual("disabled", str(buttons["Select all tags"].cget("state")))
                self.assertEqual("disabled", str(listing.cget("state")))
                inserts = []
                intermediate = []
                status = next(
                    child for frame in dialog.winfo_children() for child in frame.winfo_children()
                    if isinstance(child, ttk.Label) and child.cget("textvariable")
                )
                original_insert = listing.insert
                def record_insert(index, *items):
                    inserts.append(len(items))
                    result = original_insert(index, *items)
                    if len(inserts) == 1:
                        dialog.after(0, lambda: intermediate.append((
                            listing.size(), status.getvar(status.cget("textvariable"))
                        )))
                    return result
                with mock.patch.object(listing, "insert", side_effect=record_insert):
                    release.set()
                    self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
                self.assertEqual([250, 250, 101], inserts)
                self.assertEqual([(250, "Adding tags: 250 of 601.")], intermediate)
                self.assertEqual(601, listing.size())
                self.assertEqual("normal", str(buttons["Select all tags"].cget("state")))
                self.assertEqual("ableton:Sounds|Bass (2)", listing.get(0))
                self.assertEqual("name:tag-0000 (1)", listing.get(1))
                self.assertFalse(any("legacy-label" in item for item in listing.get(0, "end")))
                self.assert_discovery_fits(dialog)
                listing.selection_set(0)
                buttons["Add to search"].invoke()
                self.assertFalse(dialog.winfo_exists())
                self.assertIn('"tag:ableton:Sounds|Bass"', self.tab.search_var.get())
            finally:
                release.set()

    def test_discovery_can_cancel_blocked_load_without_late_ui_updates(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        def slow_query(root):
            started.set()
            release.wait(5)
            finished.set()
            return [("name:late", 1)]
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=slow_query):
            try:
                self.tab._open_discovery_filters()
                dialog, _listing, buttons = self.discovery_widgets()
                self.assertTrue(started.wait(2))
                self.root.update()
                with mock.patch.object(dialog, "after_cancel", wraps=dialog.after_cancel) as cancel_timer:
                    buttons["Cancel"].invoke()
                cancel_timer.assert_called()
                self.assertFalse(dialog.winfo_exists())
                release.set()
                self.assertTrue(finished.wait(2))
                self.root.update()
                self.show_error.assert_not_called()
            finally:
                release.set()

    def test_discovery_reuses_unfiltered_tags_until_index_changes(self):
        tags = [("ableton:Sounds|Bass", 2), ("name:generated", 1)]
        with mock.patch.object(sorter_engine, "list_indexed_tags", return_value=tags) as query:
            for attempt in range(2):
                self.tab._open_discovery_filters()
                dialog, listing, buttons = self.discovery_widgets()
                self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
                self.assertEqual(["ableton:Sounds|Bass (2)", "name:generated (1)"], list(listing.get(0, "end")))
                if attempt == 0:
                    listing.selection_set(0)
                    buttons["Add to search"].invoke()
                    self.assertFalse(dialog.winfo_exists())
                else:
                    dialog.destroy()
            self.assertEqual(1, query.call_count)
            with mock.patch.object(self.tab, "_tab_is_visible", return_value=False):
                self.tab.invalidate_library()
            self.tab._open_discovery_filters()
            dialog, _listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            self.assertEqual(2, query.call_count)
            dialog.destroy()

    def test_discovery_does_not_cache_results_from_an_outdated_load(self):
        started = threading.Event()
        release = threading.Event()
        def query(root):
            started.set()
            release.wait(5)
            return [("name:old", 1)]
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=query):
            try:
                self.tab._open_discovery_filters()
                dialog, listing, buttons = self.discovery_widgets()
                self.assertTrue(started.wait(2))
                self.tab.invalidate_library()
                release.set()
                self.wait_for_discovery(lambda: buttons["Retry"].winfo_ismapped())
                self.assertEqual(0, listing.size())
                self.assertEqual("disabled", str(buttons["Add to search"].cget("state")))
                self.assertEqual("disabled", str(buttons["Select all tags"].cget("state")))
                self.assertIn("changed", self.show_error.call_args.args[1])
                dialog.destroy()
            finally:
                release.set()

    def test_discovery_refreshes_cached_choices_when_index_changes(self):
        with mock.patch.object(
            sorter_engine, "list_indexed_tags", wraps=sorter_engine.list_indexed_tags
        ) as query:
            self.tab._open_discovery_filters()
            dialog, _listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            dialog.destroy()
            sorter_engine.index_asset(self.paths[0], self.temp_dir.name, "test", 1, ["name:new"])
            self.tab._open_discovery_filters()
            dialog, listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            self.assertEqual(2, query.call_count)
            self.assertTrue(any("name:new" in item for item in listing.get(0, "end")))
            dialog.destroy()

    def test_discovery_rechecks_when_initial_query_creates_index(self):
        fingerprints = iter([None, [1, 1], [1, 1], [1, 1]])
        def fingerprint():
            return next(fingerprints, [1, 1])
        with mock.patch.object(sorter_engine, "_index_fingerprint", side_effect=fingerprint), mock.patch.object(
            sorter_engine, "list_indexed_tags", return_value=[]
        ) as query:
            self.tab._open_discovery_filters()
            dialog, listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            self.assertEqual(0, listing.size())
            self.assertEqual(2, query.call_count)
            dialog.destroy()
            self.tab._open_discovery_filters()
            dialog, _listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            self.assertEqual(2, query.call_count)
            self.show_error.assert_not_called()
            dialog.destroy()

    def test_discovery_rejects_stale_cached_choices_before_apply(self):
        with mock.patch.object(sorter_engine, "list_indexed_tags", return_value=[("name:old", 1)]):
            self.tab._open_discovery_filters()
            dialog, listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            listing.selection_set(0)
            self.tab.invalidate_library()
            buttons["Add to search"].invoke()
            self.assertTrue(dialog.winfo_exists())
            self.assertEqual("", self.tab.search_var.get())
            self.assertEqual("disabled", str(buttons["Add to search"].cget("state")))
            self.assertIn("changed", self.show_error.call_args.args[1])
            dialog.destroy()

    def test_discovery_can_cancel_during_list_population(self):
        release = threading.Event()
        def query(root):
            release.wait(5)
            return [(f"name:tag-{index:04}", 1) for index in range(600)]
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=query):
            try:
                self.tab._open_discovery_filters()
                dialog, listing, buttons = self.discovery_widgets()
                original_insert = listing.insert
                inserts = []
                def cancel_after_first_batch(index, *items):
                    inserts.append(len(items))
                    result = original_insert(index, *items)
                    dialog.after(0, buttons["Cancel"].invoke)
                    return result
                with mock.patch.object(listing, "insert", side_effect=cancel_after_first_batch):
                    release.set()
                    self.wait_for_discovery(lambda: not dialog.winfo_exists())
                self.assertEqual([250], inserts)
                self.show_error.assert_not_called()
            finally:
                release.set()

    def test_discovery_failure_can_retry_and_load_empty_results(self):
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=[OSError("read failed"), []]):
            self.tab._open_discovery_filters()
            dialog, listing, buttons = self.discovery_widgets()
            self.wait_for_discovery(lambda: buttons["Retry"].winfo_ismapped())
            self.assert_discovery_fits(dialog)
            self.assertEqual("disabled", str(buttons["Add to search"].cget("state")))
            self.assertEqual(dialog, self.show_error.call_args.kwargs["parent"])
            self.assertIn("read failed", self.show_error.call_args.args[1])
            buttons["Retry"].invoke()
            self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
            self.assertEqual(0, listing.size())
            dialog.destroy()

    def test_discovery_rejects_library_changes_during_and_after_loading(self):
        started = threading.Event()
        release = threading.Event()
        def slow_query(root):
            started.set()
            release.wait(5)
            return [("name:old", 1)]
        original_root = gui_theme.USER_LIBRARY_PATH
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=slow_query):
            try:
                self.tab._open_discovery_filters()
                dialog, listing, buttons = self.discovery_widgets()
                self.assertTrue(started.wait(2))
                gui_theme.USER_LIBRARY_PATH = original_root + "-changed"
                release.set()
                self.wait_for_discovery(lambda: buttons["Retry"].winfo_ismapped())
                self.assertEqual(0, listing.size())
                self.assertIn("library changed", self.show_error.call_args.args[1])
                gui_theme.USER_LIBRARY_PATH = original_root
                buttons["Retry"].invoke()
                self.wait_for_discovery(lambda: str(buttons["Add to search"].cget("state")) == "normal")
                listing.selection_set(0)
                gui_theme.USER_LIBRARY_PATH = original_root + "-changed"
                buttons["Add to search"].invoke()
                self.assertTrue(dialog.winfo_exists())
                self.assertEqual("", self.tab.search_var.get())
                self.assertEqual("disabled", str(buttons["Add to search"].cget("state")))
                self.assertIn("library changed", self.show_error.call_args.args[1])
                dialog.destroy()
            finally:
                release.set()
                gui_theme.USER_LIBRARY_PATH = original_root

    def test_tag_navigation_does_not_change_sound_filter_or_captured_selection(self):
        self.select(self.paths)
        self.set_browser_tags_from_index()
        self.tab.tag_source_var.set("Live tags")
        self.tab.tag_search_var.set("missing")
        self.tab._tag_navigation_changed()
        self.assertEqual((), tuple(self.tab._tag_browser_rows))
        self.assertEqual("None", self.tab.tag_list.get(0))
        self.assertEqual("", self.tab.active_tag_filter)
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        with mock.patch("tab_tags.show_notice") as help_notice:
            self.tab._explain_tag_sources()
        self.assertIn("automatic tags", help_notice.call_args.args[2])
        self.assertIn("outside your User Library", help_notice.call_args.args[2])

    def test_tag_browser_click_uses_exact_raw_hierarchy_not_display_text(self):
        tag = "Sounds|Bass  (Subtag)"
        ableton_tags.prepare_edit(self.paths[:1], tag).commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.set_browser_tags_from_index()
        index = next(i for i, row in enumerate(self.tab._tag_browser_rows) if row[0] == "ableton:" + tag)
        self.tab.tag_list.selection_set(index)
        self.tab._tag_selected(None)
        self.root.update()
        self.assertEqual("ableton:" + tag, self.tab.active_tag_filter)
        self.assertEqual(self.paths[:1], list(self.tab._asset_paths.values()))

    def test_clicking_first_tag_batch_does_not_truncate_remaining_tags(self):
        tags = [(f"name:generated-{index:04}", 1) for index in range(1200)]
        tags.append(("ableton:Sounds|Visible first", 1))
        self.tab._cached_tags = tags
        self.tab._render_tag_browser(tags)
        self.assertEqual(250, self.tab.tag_list.size())
        with mock.patch.object(self.tab, "_apply_tag_filter") as apply:
            self.tab._tag_released(mock.Mock(y=1))
            deadline = time.monotonic() + 2
            while self.tab._tag_render_after_id is not None and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.005)
        self.assertEqual(1201, self.tab.tag_list.size())
        apply.assert_called_once_with("ableton:Sounds|Visible first", exact=True)
        self.assertTrue(self.tab.tag_list.get(0).startswith("Live: Sounds|"))

    def test_tag_browser_refresh_replaces_renamed_removed_groups_and_counts(self):
        ableton_tags.prepare_edit(self.paths, "Sounds|Old").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.set_browser_tags_from_index()
        self.tab.tag_source_var.set("Live tags")
        self.tab.tag_group_var.set("Sounds")
        self.tab._tag_navigation_changed()
        self.assertEqual([("ableton:Sounds|Old", 2, "Live: Sounds|Old")], self.tab._tag_browser_rows)
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Old", replacement="Character|New").commit()
        ableton_tags.prepare_edit(self.paths[1:], "Sounds|Old", remove=True).commit()
        self.select(self.paths)
        self.tab._refresh_selected_live_tags()
        self.wait_for_live_refresh()
        self.set_browser_tags_from_index()
        self.assertEqual("All groups", self.tab.tag_group_var.get())
        self.assertEqual(("All groups", "Character"), self.tab.tag_group_picker.cget("values"))
        self.assertEqual([("ableton:Character|New", 1, "Live: Character|New")], self.tab._tag_browser_rows)
        self.show_error.assert_not_called()

    def test_sidebar_updates_from_real_cache_after_writes_refresh_and_rescan(self):
        def load_sidebar_now(library_root):
            self.tab._sidebar_generation += 1
            data = self.tab._load_sidebar_data(library_root, "All sounds", False)
            self.tab._finish_sidebar_load(data, None, self.tab._sidebar_generation)
        self.tab._request_sidebar_load.side_effect = load_sidebar_now
        self.tab.tag_source_var.set("Live tags")
        self.select(self.paths)
        with mock.patch("tab_tags.ask_confirm", return_value=True):
            self.tab.live_tag_var.set("Character|First")
            self.preview_inline()
        self.finish_inline_change()
        self.root.update()
        self.assertEqual([("ableton:Character|First", 2, "Live: Character|First")], self.tab._tag_browser_rows)
        ableton_tags.prepare_edit(self.paths, "Character|First", replacement="Sounds|External").commit()
        self.tab._refresh_selected_live_tags()
        self.wait_for_live_refresh()
        self.assertEqual([("ableton:Sounds|External", 2, "Live: Sounds|External")], self.tab._tag_browser_rows)
        ableton_tags.prepare_edit(self.paths, "Sounds|External", remove=True).commit()
        sorter_engine.index_existing_library(self.temp_dir.name)
        self.tab._finish_refresh(2, None)
        self.root.update()
        self.assertEqual([], self.tab._tag_browser_rows)
        self.assertEqual(("All groups",), self.tab.tag_group_picker.cget("values"))
        self.show_error.assert_not_called()

    def test_tag_browser_remains_usable_at_minimum_window(self):
        self.select(self.paths)
        self.tab._cached_tags = [(f"ableton:Sounds|Tag {index}", 1) for index in range(20)]
        self.tab._render_tag_browser(self.tab._cached_tags)
        self.root.update()
        self.assertGreaterEqual(self.tab.tag_list.winfo_height(), 70)
        self.assertGreaterEqual(self.tab.tag_list.winfo_width(), 100)
        for control in (self.tab.tag_source_picker, self.tab.tag_group_picker, self.tab.tag_search_entry):
            self.assertTrue(control.winfo_ismapped())
            self.assertLessEqual(
                control.winfo_rootx() + control.winfo_width(),
                self.tab.collection_list.master.master.winfo_rootx()
                + self.tab.collection_list.master.master.winfo_width()
            )

    def wait_for_live_refresh(self):
        deadline = time.monotonic() + 3
        while self.tab._live_refresh_queue is not None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.tab._live_refresh_queue)

    def run_metadata_probe(self):
        if self.tab._metadata_after_id is not None:
            self.tab.after_cancel(self.tab._metadata_after_id)
        self.tab._poll_live_metadata()
        deadline = time.monotonic() + 4
        while self.tab._metadata_queue is not None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.tab._metadata_queue)

    def test_metadata_monitor_updates_external_tags_without_changing_captured_selection(self):
        self.select(self.paths)
        ableton_tags.prepare_edit(self.paths[:1], "Character|External").commit()
        self.run_metadata_probe()
        self.assertIn("checking again", self.tab.freshness_var.get())
        self.assertEqual([], self.live_rows())
        self.run_metadata_probe()
        self.assertEqual([("Character|External", "1/2 some")], self.live_rows())
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.assertIn("Manual tags last checked:", self.tab.freshness_var.get())
        self.assertIsNotNone(self.tab._last_metadata_sync)
        self.tab._request_sidebar_load.assert_called()
        self.show_error.assert_not_called()

    def test_metadata_monitor_skips_hidden_disabled_and_batch_editor(self):
        with mock.patch("tab_tags.live_tag_sync.poll_live_metadata") as poll:
            self.tab.monitor_live_var.set(False)
            self.run_metadata_probe()
            self.tab.monitor_live_var.set(True)
            with mock.patch.object(self.tab, "_tab_is_visible", return_value=False):
                self.run_metadata_probe()
            self.select(self.paths)
            self.tab._open_live_batch()
            self.run_metadata_probe()
            poll.assert_not_called()
        self.assertIn("paused during", self.tab.freshness_var.get())

    def test_monitor_error_retains_cache_displays_failure_and_can_retry(self):
        ableton_tags.prepare_edit(self.paths, "Sounds|Keep").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths)
        with mock.patch("tab_tags.live_tag_sync.poll_live_metadata", side_effect=ValueError("Invalid metadata")):
            self.run_metadata_probe()
        self.assertIn("cached assignments retained: Invalid metadata", self.tab.freshness_var.get())
        self.assertEqual([("Sounds|Keep", "2/2 all")], self.live_rows())
        self.assertEqual("normal", ("normal" if self.tab._tag_actions_enabled else "disabled"))
        self.run_metadata_probe()
        self.run_metadata_probe()
        self.assertIn("Live tags checked", self.tab.freshness_var.get())

    def test_monitor_can_hide_selected_matches_without_retargeting_batch_selection(self):
        self.tab.search_var.set("live:none")
        self.tab._apply_filter()
        self.select(self.paths)
        ableton_tags.prepare_edit(self.paths, "Sounds|External").commit()
        self.run_metadata_probe()
        self.run_metadata_probe()
        self.root.update()
        self.assertEqual({}, self.tab._asset_paths)
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.assertEqual("2 sounds selected (2 off page)", self.tab.selection_count_var.get())

    def test_freshness_records_successful_scan_and_does_not_claim_success_on_failure(self):
        self.tab._finish_refresh(2, None)
        self.assertIsNotNone(self.tab._last_full_scan)
        last_scan = self.tab._last_full_scan
        self.tab._finish_refresh(0, ValueError("Invalid sidecar"))
        self.assertEqual(last_scan, self.tab._last_full_scan)
        self.assertIn("Scan failed", self.tab.freshness_var.get())
        self.assertIn(last_scan, self.tab.freshness_var.get())
        self.show_error.assert_called_once()

    def test_mark_column_heading_sorts_fingerprinted_sounds_first_then_last(self):
        import sound_match

        connection = sound_match._connect()
        try:
            with connection:
                connection.execute("INSERT INTO fingerprints VALUES (?, 1, 1, x'00')", (self.paths[1],))
        finally:
            connection.close()
        sound_match._fingerprinted.clear()
        self.addCleanup(sound_match._fingerprinted.clear)
        sort_marks = self.tab.asset_tree.heading("#0", "command")
        self.root.tk.call(sort_marks)
        self.root.update()
        self.assertEqual("^", self.tab.asset_tree.heading("#0", "text"))
        self.assertEqual("Filename <>", self.tab.asset_tree.heading("Filename", "text"))
        self.assertEqual(self.paths[::-1], list(self.tab._asset_paths.values()))
        self.assertTrue(self.tab.asset_tree.item(next(iter(self.tab._asset_paths)), "image"))
        self.root.tk.call(sort_marks)
        self.root.update()
        self.assertEqual("v", self.tab.asset_tree.heading("#0", "text"))
        self.assertEqual(self.paths, list(self.tab._asset_paths.values()))
        self.tab._sort_assets("Filename")
        self.assertEqual("<>", self.tab.asset_tree.heading("#0", "text"))

    def test_successful_scan_starts_fingerprinting_and_shows_its_progress_with_stop(self):
        import sound_match_dialog

        job = sound_match_dialog.ListeningJob()
        job.thread = mock.Mock(is_alive=lambda: True)
        job.last = (3, 10, {"already": 2, "total": 12, "unreadable": 0})
        with mock.patch.dict(sound_match_dialog._auto, {"paused": False, "rerun": False}), \
                mock.patch.object(sound_match_dialog, "fingerprint_automatically") as start, \
                mock.patch.object(sound_match_dialog, "_job", job), \
                mock.patch.object(sound_match_dialog.sound_match, "runtime_problem", return_value=None):
            self.tab._finish_refresh(0, ValueError("Invalid sidecar"))
            start.assert_not_called()
            self.tab._finish_refresh(2, None)
            start.assert_called_once_with(self.tab)
            self.root.update()
            self.assertTrue(self.tab.fingerprint_row.winfo_ismapped())
            self.assertIn("Fingerprinting sounds: 5 of 12", self.tab.fingerprint_text.get())
            self.assertEqual("Stop", self.tab.fingerprint_button.cget("text"))
            self.assertEqual(5, int(float(self.tab.fingerprint_progress.cget("value"))))
            with mock.patch.object(self.tab, "_render_results") as render:
                self.tab.fingerprint_button.invoke()
                self.assertTrue(job.stop_event.is_set())
                job.thread = mock.Mock(is_alive=lambda: False)
                job.outcome = ("listened", {"total": 12, "new": 10, "listened": 3, "unreadable": 0,
                                            "already": 2, "stopped": True})
                self.tab._show_fingerprinting()
                render.assert_called_once_with(load_sidebar=False)
            self.assertIn("paused", self.tab.fingerprint_text.get())
            self.assertEqual("Resume fingerprinting", self.tab.fingerprint_button.cget("text"))


    def test_monitor_probe_blocks_rescan_and_already_open_dialog_write(self):
        self.tab._metadata_queue = mock.Mock()
        try:
            with mock.patch("tab_tags.show_notice") as notice, mock.patch.object(
                ableton_tags, "prepare_edit"
            ) as write:
                self.assertFalse(self.tab._edit_live_tags(self.paths, "Sounds|No", "add"))
                self.tab.rescan_library()
            self.assertEqual(2, notice.call_count)
            write.assert_not_called()
        finally:
            self.tab._metadata_queue = None

    def open_batch(self):
        self.select(self.paths)
        self.tab._open_live_batch()
        self.root.update()
        self.wait_for_batch(self.tab._live_batch_dialog)
        return self.tab._live_batch_dialog

    def wait_for_batch(self, dialog):
        self.root.update()
        deadline = time.monotonic() + 4
        while dialog.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(dialog.busy)
        self.root.update()

    def finish_inline_change(self, save=True):
        dialog = self.tab._live_batch_dialog
        self.wait_for_batch(dialog)
        if save:
            dialog.save()
        self.wait_for_batch(dialog)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()

    def test_batch_surfaces_stay_dark_when_empty_reviewed_and_invalidated(self):
        dialog = self.open_batch()
        def check_surfaces():
            for widget in (dialog.listing, dialog.preview):
                for option, color in (
                    ("background", "bg_field"), ("foreground", "fg_light"),
                    ("selectbackground", "tag_enabled"), ("selectforeground", "fg_light"),
                    ("highlightbackground", "border"), ("highlightcolor", "tag_enabled")
                ):
                    expected = gui_theme.THEME[color]
                    if widget is dialog.preview:
                        expected = {"background": dialog.field, "highlightbackground": dialog.edge}.get(option, expected)
                    self.assertEqual(expected, widget.cget(option))
            self.assertEqual("disabled", dialog.preview.cget("state"))
        check_surfaces()
        dialog.tag_var.set("Sounds|Snare")
        dialog.queue_button.invoke()
        dialog.review_button.invoke()
        self.wait_for_batch(dialog)
        check_surfaces()
        self.assertEqual(gui_theme.THEME["btn_primary"], dialog.save_button.cget("background"))
        self.assertIn("Snare", dialog.preview.get("1.0", "end"))
        dialog.tag_var.set("Sounds|Kick")
        check_surfaces()
        self.assertIn("Preview changes", dialog.preview.get("1.0", "end"))
        self.assertNotIn("+ Sounds|Snare", dialog.preview.get("1.0", "end"))

    def test_live_editor_contrast_and_styles_do_not_change_other_pages(self):
        style = ttk.Style(self.root)
        default_entry = style.lookup("TCombobox", "fieldbackground")
        dialog = self.open_batch()
        def luminance(color):
            channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
            linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
            return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
        def contrast(first, second):
            light, dark = sorted((luminance(first), luminance(second)), reverse=True)
            return (light + 0.05) / (dark + 0.05)
        self.assertGreaterEqual(contrast(gui_theme.THEME["fg_light"], dialog.surface), 4.5)
        self.assertGreaterEqual(contrast(gui_theme.THEME["fg_light"], dialog.field), 4.5)
        self.assertEqual(gui_theme.THEME["border"], dialog.edge)
        self.assertEqual(gui_theme.THEME["bg_panel"], dialog.surface)
        self.assertEqual(gui_theme.THEME["bg_field"], dialog.field)
        self.assertGreaterEqual(
            contrast(dialog.save_button.cget("foreground"), dialog.save_button.cget("background")), 4.5
        )
        self.assertEqual("LiveEditor.TCombobox", dialog.tag_entry.cget("style"))
        self.assertEqual(default_entry, style.lookup("TCombobox", "fieldbackground"))
        self.assertNotEqual(dialog.review_button.cget("background"), gui_theme.THEME["bg_dark"])

    def test_batch_captures_selection_reviews_and_saves_combined_changes_once(self):
        dialog = self.open_batch()
        self.select(self.paths[:1])
        dialog.tag_var.set("Sounds|First")
        dialog.queue_button.invoke()
        dialog.tag_var.set("Character|Warm")
        dialog.queue_button.invoke()
        dialog.review_button.invoke()
        self.wait_for_batch(dialog)
        self.assertEqual(tuple(self.paths), dialog.paths)
        self.assertEqual(2, len(dialog.plan.sample_changes))
        self.assertEqual("normal", str(dialog.save_button.cget("state")))
        for path in self.paths:
            self.assertEqual([], ableton_tags.sample_tags(path))
        with mock.patch("live_tag_batch.ask_confirm", return_value=True) as confirm:
            dialog.save_button.invoke()
            self.wait_for_batch(dialog)
        confirm.assert_not_called()
        self.assertEqual([], dialog.operations)
        self.assertIsNone(dialog.plan)
        self.assertEqual("disabled", str(dialog.save_button.cget("state")))
        for path in self.paths:
            self.assertEqual(["Character|Warm", "Sounds|First"], ableton_tags.sample_tags(path))
            self.assertEqual(["Character|Warm", "Sounds|First"], sorter_engine.get_indexed_asset(path)["ableton_tags"])
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        dialog.close()
        self.assertIsNone(self.tab._live_batch_dialog)

    def test_batch_cancel_and_queue_mutation_invalidate_review(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|First")
        dialog.enqueue()
        dialog.review()
        self.wait_for_batch(dialog)
        with mock.patch("live_tag_batch.ask_confirm", return_value=False):
            dialog.close()
        self.assertIsNotNone(dialog.plan)
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))
        dialog.tag_var.set("Character|Changed")
        self.assertIsNone(dialog.plan)
        self.assertEqual("normal", str(dialog.save_button.cget("state")))
        dialog.enqueue()
        dialog.listing.selection_set(0)
        dialog.remove()
        self.assertEqual([ableton_tags.TagOperation("add", "Character|Changed")], dialog.operations)
        with mock.patch("live_tag_batch.ask_confirm", return_value=False):
            dialog.close()
        self.assertTrue(dialog.winfo_exists())
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.close()
        self.assertIsNone(self.tab._live_batch_dialog)

    def test_batch_noop_disables_save_and_busy_dialog_blocks_other_live_writes(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|Cancel")
        dialog.enqueue()
        dialog.action_var.set("remove")
        dialog.tag_var.set("Sounds|Cancel")
        dialog.enqueue()
        dialog.review()
        with mock.patch("live_tag_batch.show_notice") as notice:
            dialog.close()
            notice.assert_called_once()
        self.wait_for_batch(dialog)
        self.assertEqual("disabled", str(dialog.save_button.cget("state")))
        self.assertEqual(2, dialog.plan.unchanged_count)
        with mock.patch("tab_tags.show_notice"), mock.patch.object(ableton_tags, "prepare_edit") as write:
            self.assertFalse(self.tab._edit_live_tags(self.paths, "Sounds|No", "add"))
            write.assert_not_called()
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))

    def test_batch_conflict_requires_new_review_and_preserves_concurrent_tags(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|Planned")
        dialog.enqueue()
        dialog.review()
        self.wait_for_batch(dialog)
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Concurrent").commit()
        with mock.patch("live_tag_batch.ask_confirm", return_value=True), mock.patch(
            "live_tag_batch.messagebox.showerror"
        ) as error:
            dialog.save()
            self.wait_for_batch(dialog)
        self.assertIn("sidecars", error.call_args.args[1])
        self.assertIn("Preview again", error.call_args.args[1])
        self.assertIsNone(dialog.plan)
        self.assertEqual(1, len(dialog.operations))
        self.assertEqual(["Sounds|Concurrent"], ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[1]))

    def test_batch_cache_failure_reports_saved_and_clears_queue_to_prevent_repeat(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|Saved")
        dialog.enqueue()
        dialog.review()
        self.wait_for_batch(dialog)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True), mock.patch.object(
            sorter_engine, "refresh_live_tag_cache", side_effect=ValueError("Stale index")
        ), mock.patch("live_tag_batch.messagebox.showerror") as error:
            dialog.save()
            self.wait_for_batch(dialog)
        self.assertIn("sidecars were saved", error.call_args.args[1])
        self.assertEqual([], dialog.operations)
        self.assertIsNone(dialog.plan)
        self.assertEqual(["Sounds|Saved"], ableton_tags.sample_tags(self.paths[0]))

    def test_batch_saved_with_recovery_record_warns_and_does_not_repeat(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|Saved")
        dialog.enqueue()
        dialog.review()
        self.wait_for_batch(dialog)
        commit = dialog.plan.commit
        def save_then_report_cleanup_failure(**kwargs):
            commit(**kwargs)
            raise ableton_tags.TagEditSavedError("Recovery record retained")
        with mock.patch.object(dialog.plan, "commit", side_effect=save_then_report_cleanup_failure), mock.patch(
            "live_tag_batch.messagebox.showwarning"
        ) as warning:
            dialog.save()
            self.wait_for_batch(dialog)
        self.assertIn("Do not repeat", warning.call_args.args[1])
        self.assertEqual([], dialog.operations)
        self.assertIsNone(dialog.plan)
        self.assertEqual(["Sounds|Saved"], ableton_tags.sample_tags(self.paths[0]))
        self.assertIn("Sounds|Saved", sorter_engine.get_indexed_asset(self.paths[0])["ableton_tags"])

    def test_batch_review_failure_reports_error_and_reenables_queue(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|Planned")
        dialog.enqueue()
        with mock.patch.object(ableton_tags, "prepare_batch", side_effect=ValueError("Invalid metadata")), mock.patch(
            "live_tag_batch.messagebox.showerror"
        ) as error:
            dialog.review()
            self.wait_for_batch(dialog)
        self.assertIn("Invalid metadata", error.call_args.args[1])
        self.assertEqual("normal", str(dialog.queue_button.cget("state")))
        self.assertEqual("normal", str(dialog.save_button.cget("state")))

    def test_batch_reload_keeps_pending_edit_available(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|Planned")
        dialog.refresh_assignments()
        self.wait_for_batch(dialog)
        self.assertEqual("Sounds|Planned", dialog.tag_var.get())
        self.assertEqual("normal", str(dialog.save_button.cget("state")))

    def test_batch_stop_discards_pending_review_without_losing_edits(self):
        dialog = self.open_batch()
        dialog.geometry("680x740")
        dialog.tag_var.set("Sounds|Planned")
        started = threading.Event()
        release = threading.Event()
        original = ableton_tags.prepare_batch
        def delayed(*args, **kwargs):
            started.set()
            if not release.wait(3):
                raise ValueError("Test review timed out")
            return original(*args, **kwargs)
        with mock.patch.object(ableton_tags, "prepare_batch", side_effect=delayed):
            try:
                dialog.review()
                self.assertTrue(started.wait(2))
                self.root.update()
                self.assertTrue(dialog.progress.winfo_ismapped())
                self.assertTrue(dialog.stop_button.winfo_ismapped())
                self.assertEqual("disabled", str(dialog.save_button.cget("state")))
                self.assertEqual(gui_theme.THEME["btn_secondary"], dialog.save_button.cget("background"))
                self.assertLessEqual(
                    dialog.stop_button.winfo_rootx() + dialog.stop_button.winfo_width(),
                    dialog.winfo_rootx() + dialog.winfo_width(),
                )
                dialog.stop_button.invoke()
                self.assertIn("Stopping", dialog.status_var.get())
            finally:
                release.set()
            self.wait_for_batch(dialog)
        self.assertIn("Stopped.", dialog.status_var.get())
        self.assertEqual("Sounds|Planned", dialog.tag_var.get())
        self.assertIsNone(dialog.plan)
        self.assertEqual(gui_theme.THEME["btn_primary"], dialog.save_button.cget("background"))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[0]))
        self.assertFalse(dialog.progress.winfo_ismapped())

    def test_batch_rename_and_remove_share_one_review_and_preserve_unselected_sound(self):
        ableton_tags.prepare_edit(self.paths, "Sounds|Old").commit()
        ableton_tags.prepare_edit(self.paths, "Character|Remove").commit()
        self.select(self.paths[:1])
        self.tab._open_live_batch()
        dialog = self.tab._live_batch_dialog
        dialog.action_var.set("rename")
        dialog.tag_var.set("Sounds|Old")
        dialog.replacement_var.set("Instrument|Renamed")
        dialog.enqueue()
        dialog.action_var.set("remove")
        dialog.tag_var.set("Character|Remove")
        dialog.enqueue()
        dialog.review()
        self.wait_for_batch(dialog)
        self.assertIn("+ Instrument|Renamed", dialog.preview.get("1.0", "end"))
        self.assertIn("- Sounds|Old", dialog.preview.get("1.0", "end"))
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            dialog.save()
            self.wait_for_batch(dialog)
        self.assertEqual(["Instrument|Renamed"], ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual(["Character|Remove", "Sounds|Old"], ableton_tags.sample_tags(self.paths[1]))

    def test_batch_invalid_action_is_not_queued_and_empty_review_writes_nothing(self):
        dialog = self.open_batch()
        with mock.patch("live_tag_batch.show_notice") as notice:
            dialog.review()
        notice.assert_called_once()
        for action, tag, replacement in (
            ("rename", "Sounds|Valid", ""),
            ("add", "Sounds||Invalid", ""),
            ("unknown", "Sounds|Valid", ""),
        ):
            dialog.action_var.set(action)
            dialog.tag_var.set(tag)
            dialog.replacement_var.set(replacement)
            with mock.patch("live_tag_batch.messagebox.showerror") as error:
                dialog.enqueue()
            error.assert_called_once()
        self.assertEqual([], dialog.operations)
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))

    def test_batch_dialog_controls_fit_at_minimum_size(self):
        dialog = self.open_batch()
        self.assertFalse(dialog.replacement_entry.winfo_ismapped())
        self.assertFalse(dialog.listing.winfo_ismapped())
        dialog.tag_var.set("Sounds|First")
        dialog.enqueue()
        dialog.action_var.set("Rename")
        dialog.review()
        self.wait_for_batch(dialog)
        dialog.geometry("680x740")
        self.root.update()
        self.assertGreaterEqual(dialog.preview.winfo_height(), 50)
        for control in (
            dialog.action_entry, dialog.tag_entry, dialog.replacement_entry, dialog.queue_button,
            dialog.remove_button, dialog.review_button, dialog.preview, dialog.close_button, dialog.save_button,
            dialog.assigned_tree, dialog.options_button, dialog.group_entry, dialog.recovery_warning
        ):
            self.assertTrue(control.winfo_ismapped(), str(control))
            self.assertGreater(control.winfo_height(), 10)
            self.assertLessEqual(control.winfo_rootx() + control.winfo_width(), dialog.winfo_rootx() + dialog.winfo_width())
            self.assertLessEqual(control.winfo_rooty() + control.winfo_height(), dialog.winfo_rooty() + dialog.winfo_height())
        self.assertGreaterEqual(dialog.recovery_warning.winfo_width(), dialog.recovery_warning.winfo_reqwidth())

    def test_direct_preview_and_save_needs_no_queue_or_confirmation(self):
        self.select(self.paths[:1])
        self.tab._open_live_batch()
        dialog = self.tab._live_batch_dialog
        dialog.group_var.set("Genres")
        dialog.tag_var.set("Release test")
        dialog.review_button.invoke()
        self.wait_for_batch(dialog)
        self.assertEqual([], dialog.operations)
        self.assertIn(self.paths[0], dialog.preview.get("1.0", "end"))
        self.assertIn("+ Genres|Release test", dialog.preview.get("1.0", "end"))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[0]))
        with mock.patch("live_tag_batch.ask_confirm") as confirm:
            dialog.save_button.invoke()
            self.wait_for_batch(dialog)
        confirm.assert_not_called()
        self.assertEqual(["Genres|Release test"], ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[1]))
        self.assertEqual("", dialog.tag_var.get())
        self.assertEqual("disabled", str(dialog.save_button.cget("state")))

    def test_save_without_preview_reviews_then_confirms_and_removes_assignment(self):
        ableton_tags.prepare_edit(self.paths[:1], "Genres|Release test").commit()
        sorter_engine.refresh_live_tag_cache(self.paths[:1])
        dialog = self.open_batch()
        dialog.assigned_tree.selection_set(dialog.assigned_tree.get_children()[0])
        self.root.update()
        self.assertEqual("Remove", dialog.action_var.get())
        self.assertEqual("normal", str(dialog.save_button.cget("state")))
        with mock.patch("live_tag_batch.ask_confirm", return_value=True) as confirm:
            dialog.save_button.invoke()
            self.wait_for_batch(dialog)
        confirm.assert_called_once()
        self.assertIn("Remove: Genres|Release test", confirm.call_args.args[2])
        self.assertEqual([], ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[1]))
        self.assertIn("Changes saved.", dialog.status_var.get())
        self.assertIn("Live acceptance is not verified.", dialog.status_var.get())

    def test_canceling_direct_save_confirmation_leaves_assignments_unchanged(self):
        ableton_tags.prepare_edit(self.paths[:1], "Genres|Keep").commit()
        sorter_engine.refresh_live_tag_cache(self.paths[:1])
        dialog = self.open_batch()
        dialog.assigned_tree.selection_set(dialog.assigned_tree.get_children()[0])
        self.root.update()
        with mock.patch("live_tag_batch.ask_confirm", return_value=False) as confirm:
            dialog.save_button.invoke()
            self.wait_for_batch(dialog)
        confirm.assert_called_once()
        self.assertEqual(["Genres|Keep"], ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual([], ableton_tags.sample_tags(self.paths[1]))
        self.assertIsNotNone(dialog.plan)
        self.assertIn("Nothing saved", dialog.status_var.get())

    def test_preview_includes_extra_change_and_current_edit_without_duplicate(self):
        dialog = self.open_batch()
        dialog.tag_var.set("Sounds|First")
        dialog.enqueue()
        self.assertEqual("", dialog.tag_var.get())
        dialog.tag_var.set("Character|Warm")
        dialog.review()
        self.wait_for_batch(dialog)
        first_preview = dialog.preview.get("1.0", "end")
        self.assertIn("+ Sounds|First", first_preview)
        self.assertIn("+ Character|Warm", first_preview)
        dialog.review()
        self.wait_for_batch(dialog)
        self.assertEqual(first_preview, dialog.preview.get("1.0", "end"))
        self.assertEqual(1, len(dialog.operations))
        dialog.tag_var.set("Character|Changed")
        self.assertIsNone(dialog.plan)
        self.assertEqual("normal", str(dialog.save_button.cget("state")))

    def test_inline_live_summary_counts_mixed_tags_and_keeps_exact_hierarchies(self):
        ableton_tags.prepare_edit(self.paths, "Sounds|Shared").commit()
        ableton_tags.prepare_edit(self.paths[:1], "Character|Only first").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths)
        self.assertEqual([
            ("Character|Only first", "1/2 some"), ("Sounds|Shared", "2/2 all")
        ], self.live_rows())
        dialog = self.suggestion_editor()
        first = dialog.assigned_tree.get_children()[0]
        dialog.assigned_tree.selection_set(first)
        self.root.update()
        self.assertEqual("Character|Only first", dialog.tag_var.get())
        self.tab._load_live_tag_suggestions()
        self.wait_for_vocabulary()
        self.assertEqual(
            ("Character|Only first", "Sounds|Shared"), dialog.tag_entry.cget("values")
        )
        self.show_error.assert_not_called()

    def test_conflicting_live_tag_is_visible_as_uncertain_and_cannot_be_removed(self):
        tag = "Sounds|Lead"
        ableton_tags.TagEdit(
            {self.paths[0]: {tag}}, hidden_assignments={self.paths[0]: {tag}}
        ).commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths)
        summary_text = self.tab.assigned_tags_text.get("1.0", "end")
        self.assertIn("May differ in Live", summary_text)
        self.assertIn("Sounds > Lead (1/2)", summary_text)
        dialog = self.open_batch()
        self.assertIn("conflict", dialog.assignment_instructions.cget("text"))
        row = next(item for item in dialog.assigned_tree.get_children()
                   if dialog.assigned_tree.item(item, "values")[0] == tag)
        dialog.assigned_tree.selection_set(row)
        self.root.update()
        self.assertIn("conflicting decisions", dialog.status_var.get())
        with mock.patch("live_tag_batch.messagebox.showerror") as error:
            dialog.review()
            self.wait_for_batch(dialog)
        self.assertIn("both an assignment and a hidden decision", error.call_args.args[1])
        self.assertIn(tag, ableton_tags.sample_tags(self.paths[0]))

    def wait_for_select_all(self):
        deadline = time.monotonic() + 3
        while self.tab._select_all_queue is not None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.tab._select_all_queue)

    def test_select_all_large_empty_search_does_not_summarize_on_ui_thread_or_repeat(self):
        import threading
        paths = [os.path.join(self.temp_dir.name, f"large-{index}.wav") for index in range(1200)]
        ui_thread = threading.get_ident()
        calls = []
        release = threading.Event()
        def summarize(selected):
            calls.append(threading.get_ident())
            if threading.get_ident() != ui_thread:
                release.wait(3)
            return {
                "live_counts": {}, "collection_counts": {}, "generated_counts": {},
            }
        try:
            with mock.patch.object(sorter_engine, "list_indexed_assets", return_value=self.paths + paths), mock.patch.object(
                sorter_engine, "summarize_asset_selection", side_effect=summarize
            ):
                self.tab._select_all_matching()
                self.wait_for_select_all()
                self.tab._show_selected_asset()
                self.root.update()
                self.assertNotIn(ui_thread, calls, "Large summaries must not block Tk")
                self.assertEqual(1, len(calls))
                self.assertEqual(set(self.paths + paths), self.tab._selection_paths)
                self.tab._clear_selection()
                release.set()
                deadline = time.monotonic() + 3
                while getattr(self.tab, "_selection_summary_queue", None) is not None and time.monotonic() < deadline:
                    self.root.update()
                    time.sleep(0.01)
                self.assertEqual("No sound selected", self.tab.selected_asset_var.get())
        finally:
            release.set()

    def test_large_selection_summary_finishes_and_reports_errors_without_stale_tags(self):
        paths = {os.path.join(self.temp_dir.name, f"large-{index}.wav") for index in range(1200)}
        for error in (None, ValueError("Selection changed externally")):
            with self.subTest(error=error):
                self.tab._selection_paths = paths
                self.tab._selection_revision += 1
                with mock.patch.object(
                    sorter_engine, "summarize_asset_selection",
                    side_effect=error,
                    return_value={"live_counts": {"Sounds|Snare": 1200}, "personal_counts": {"shared": 1200},
                                  "generated_counts": {"category:Snares": 1200}, "collection_counts": {}}
                ):
                    self.tab._show_selected_asset()
                    self.assertEqual("disabled", ("normal" if self.tab._tag_actions_enabled else "disabled"))
                    self.assertEqual("disabled", ("normal" if self.tab._sound_actions_enabled else "disabled"))
                    deadline = time.monotonic() + 3
                    while self.tab._selection_summary_queue is not None and time.monotonic() < deadline:
                        self.root.update()
                        time.sleep(0.01)
                    self.assertIsNone(self.tab._selection_summary_queue)
                if error is None:
                    self.assertEqual([("Sounds|Snare", "1200/1200 all")], self.live_rows())
                    self.assertEqual("normal", ("normal" if self.tab._sound_actions_enabled else "disabled"))
                    self.assertNotIn("\nshared", self.tab.assigned_tags_text.get("1.0", "end"))
                else:
                    self.assertEqual("Selection is out of date", self.tab.selected_asset_var.get())
                    self.assertEqual([], self.live_rows())
                    self.assertEqual("disabled", ("normal" if self.tab._sound_actions_enabled else "disabled"))

    def test_row_selection_accumulates_across_pages_and_clear_removes_everything(self):
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.select(self.paths[:1])
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.tab._next_page()
        self.root.update()
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.assertEqual("1 sound selected (1 off page)", self.tab.selection_count_var.get())
        self.select(self.paths[1:])
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.tab._previous_page()
        self.root.update()
        self.assertEqual(1, len(self.tab.asset_tree.selection()))
        self.assertEqual("2 sounds selected (1 off page)", self.tab.selection_count_var.get())
        self.tab.asset_tree.selection_remove(self.tab.asset_tree.selection())
        self.root.update()
        self.assertEqual(self.paths[1:], self.tab._selected_paths())
        self.tab._clear_selection()
        self.root.update()
        self.assertEqual("No sounds selected", self.tab.selection_count_var.get())
        self.assertEqual(set(), self.tab._selection_paths)

    def test_all_matching_is_captured_and_live_actions_include_off_page_sounds(self):
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.tab._select_all_matching()
        self.wait_for_select_all()
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.assertEqual("2 sounds selected (1 off page)", self.tab.selection_count_var.get())
        self.tab.live_tag_var.set("Character|Batch")
        self.preview_inline()
        batch = self.tab._live_batch_dialog
        self.wait_for_batch(batch)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True) as confirm:
            batch.save()
        self.wait_for_batch(batch)
        self.assertIn("1 not on this page", batch.selection_label.cget("text"))
        batch.close()
        self.assertEqual([("Character|Batch", "2/2 all")], self.live_rows())
        for path in self.paths:
            self.assertEqual(["Character|Batch"], ableton_tags.sample_tags(path))
        new_path = os.path.join(self.temp_dir.name, "third.wav")
        with open(new_path, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(new_path, self.temp_dir.name, "test", 1.0, [])
        self.tab._render_results(load_sidebar=False)
        self.assertEqual(set(self.paths), set(self.tab._selected_paths()))
        self.assertEqual([], ableton_tags.sample_tags(new_path))

    def test_filter_changes_clear_captured_selection_instead_of_hiding_targets(self):
        self.tab._select_all_matching()
        self.wait_for_select_all()
        self.tab.search_var.set("first")
        self.tab._apply_filter()
        self.root.update()
        self.assertEqual(set(), self.tab._selection_paths)
        self.assertEqual("No sounds selected", self.tab.selection_count_var.get())
        self.tab._select_all_matching()
        self.wait_for_select_all()
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.assertEqual("1 sound selected", self.tab.selection_count_var.get())

    def test_delayed_select_all_does_not_replace_changed_selection_or_filters(self):
        for change in ("selection", "filter"):
            with self.subTest(change=change):
                self.tab._clear_selection()
                scope = self.tab._current_selection_scope()
                revision = self.tab._selection_revision
                with mock.patch("tab_tags.threading.Thread"), mock.patch.object(self.tab, "after"):
                    self.tab._select_all_matching()
                if change == "selection":
                    self.select(self.paths[:1])
                else:
                    self.tab.search_var.set("second")
                self.tab._select_all_queue.put((self.paths, None))
                self.tab._finish_select_all(scope, revision)
                self.assertEqual(
                    set(self.paths[:1]) if change == "selection" else set(),
                    self.tab._selection_paths
                )
                self.assertIsNone(self.tab._select_all_queue)

    def test_failed_select_all_preserves_existing_selection_and_reports_error(self):
        self.select(self.paths[:1])
        with mock.patch.object(sorter_engine, "list_indexed_assets", side_effect=ValueError("Unavailable")):
            self.tab._select_all_matching()
            self.wait_for_select_all()
        self.assertEqual(self.paths[:1], self.tab._selected_paths())
        self.assertIn("Unavailable", self.show_error.call_args.args[1])


    def test_stale_off_page_index_disables_writes_and_library_change_retains_selection(self):
        self.tab._page_size = 1
        self.tab._render_results(load_sidebar=False)
        self.tab._select_all_matching()
        self.wait_for_select_all()
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute("DELETE FROM assets WHERE path = ?", (self.paths[1],))
        connection.close()
        self.tab._show_selected_asset()
        self.assertEqual("disabled", ("normal" if self.tab._tag_actions_enabled else "disabled"))
        self.assertEqual("disabled", ("normal" if self.tab._sound_actions_enabled else "disabled"))
        self.tab.invalidate_library()
        self.root.update()
        self.assertEqual(set(self.paths), self.tab._selection_paths)
        self.tab.duration_check.stop()
        for thread, _cancel in getattr(self.root, "_background_jobs", []):
            thread.join(3)
            self.assertFalse(thread.is_alive())

    def test_partial_archive_refreshes_rows_and_keeps_failed_selection(self):
        self.select(self.paths)
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute("DELETE FROM assets WHERE path = ?", (self.paths[0],))
        connection.close()
        self.tab._bloat_cleanup_queue = queue.Queue()
        self.tab._bloat_cleanup_queue.put(({
            "moved": 1, "moved_paths": self.paths[:1], "skipped": 0,
            "errors": ["Second sound could not be moved"], "cancelled": False,
            "log_path": None,
        }, None))

        with mock.patch("tab_tags.show_notice"), \
                mock.patch.object(self.tab, "_check_durations"), \
                mock.patch.object(self.tab, "_refresh_live_catalog"):
            self.tab._finish_bloat_cleanup()
            self.root.update()

        self.assertEqual(self.paths[1:], list(self.tab._asset_paths.values()))
        self.assertEqual(set(self.paths[1:]), self.tab._selection_paths)
        self.assertEqual(1, self.tab._filtered_count)
        self.assertEqual(self.paths[1:], self.tab._selected_paths())

    def test_library_quarantine_freezes_selection_and_cancellation_keeps_it(self):
        self.root.organize_panel = mock.Mock()
        self.root.organize_panel.open_bloat_cleanup.return_value = True
        self.select(self.paths[:1])
        self.invoke_sound_action("Move to quarantine…")
        call = self.root.organize_panel.open_bloat_cleanup.call_args
        self.assertEqual(tuple(self.paths[:1]), call.kwargs["paths"])
        self.assertIs(self.root, call.kwargs["dialog_parent"])
        self.assertTrue(self.tab._quarantine_pending)
        self.assertEqual("disabled", ("normal" if self.tab._sound_actions_enabled and not self.tab._quarantine_pending else "disabled"))
        self.select(self.paths[1:])
        with mock.patch.object(self.tab, "_check_durations"), \
                mock.patch.object(self.tab, "_refresh_live_catalog"):
            call.kwargs["on_complete"]((), "Preview cancelled; no sounds were moved.")
            self.root.update()
        self.assertFalse(self.tab._quarantine_pending)
        self.assertEqual(set(self.paths[1:]), self.tab._selection_paths)
        self.assertTrue(all(os.path.isfile(path) for path in self.paths))
        self.assertEqual("normal", ("normal" if self.tab._sound_actions_enabled and not self.tab._quarantine_pending else "disabled"))

    def test_library_quarantine_uses_shared_preview_preserves_favorites_and_other_review_choices(self):
        from tab_organize import OrganizeTab
        quarantine = tempfile.TemporaryDirectory()
        self.addCleanup(quarantine.cleanup)
        panel = OrganizeTab(self.root, None)
        self.root.organize_panel = panel
        panel._bloat_candidate_paths = ("unrelated.wav",)
        panel._bloat_archive_queue["unrelated.wav"] = {"path": "unrelated.wav"}
        original_queue = dict(panel._bloat_archive_queue)
        ableton_tags.prepare_edit([self.paths[0]], "Character|Warm").commit()
        ableton_tags.prepare_collection_edit([self.paths[1]], ableton_tags.RED_COLLECTION_ID).commit()
        self.select(self.paths)
        def wait():
            deadline = time.monotonic() + 5
            while self.tab._quarantine_pending and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertFalse(self.tab._quarantine_pending)
        with mock.patch.object(sorter_engine, "BLOAT_COLD_STORAGE_PATH", quarantine.name), \
                mock.patch("tab_organize.themed_dialog", return_value=None) as preview, \
                mock.patch.object(self.tab, "_check_durations"), \
                mock.patch.object(self.tab, "_refresh_live_catalog"):
            self.invoke_sound_action("Move to quarantine…")
            wait()
            self.assertIn("manual Live tags; those tags are preserved", preview.call_args.args[2])
            self.assertTrue(all(os.path.isfile(path) for path in self.paths))
            self.assertEqual(set(self.paths), self.tab._selection_paths)
            self.assertEqual(original_queue, panel._bloat_archive_queue)
            preview.return_value = True
            self.invoke_sound_action("Move to quarantine…")
            wait()
        destination = os.path.join(quarantine.name, os.path.basename(self.paths[0]))
        self.assertTrue(os.path.isfile(destination))
        self.assertFalse(os.path.exists(self.paths[0]))
        self.assertTrue(os.path.isfile(self.paths[1]))
        self.assertEqual({"Character|Warm"}, set(ableton_tags.sample_tags(destination)))
        self.assertEqual(self.paths[1:], self.tab._selected_paths())
        self.assertEqual(1, self.tab._filtered_count)
        self.assertEqual(original_queue, panel._bloat_archive_queue)
        self.assertEqual(("unrelated.wav",), panel._bloat_candidate_paths)

    def test_library_quarantine_is_contextual_at_minimum_window(self):
        scaling = self.root.tk.call("tk", "scaling")
        self.addCleanup(self.root.tk.call, "tk", "scaling", scaling)
        self.tab._clear_selection()
        self.assertEqual("disabled", ("normal" if self.tab._sound_actions_enabled and not self.tab._quarantine_pending else "disabled"))
        self.select(self.paths[:1])
        for value in (1.0, 1.5, 2.0):
            self.root.tk.call("tk", "scaling", value)
            self.root.geometry("960x520")
            self.root.update()
            self.assertFalse(hasattr(self.tab, "quarantine_button"))
            menu = self.open_sound_menu()
            self.assertEqual("normal", menu.entrycget("Move to quarantine…", "state"))
            self.assertEqual(gui_theme.THEME["bg_field"], str(menu.cget("background")))

    def test_sound_actions_are_grouped_and_fit_minimum_window(self):
        for name in ("favorite_button", "unfavorite_button", "edit_live_tags_button", "quarantine_button"):
            self.assertFalse(hasattr(self.tab, name))
        scaling = self.root.tk.call("tk", "scaling")
        self.addCleanup(self.root.tk.call, "tk", "scaling", scaling)
        self.select(self.paths)
        for value in (1.0, 1.5, 2.0):
            with self.subTest(scale=value):
                self.root.tk.call("tk", "scaling", value)
                self.root.geometry("960x520")
                self.root.update()
                for control in (
                    self.tab.find_related_button, self.tab.assigned_tags_text,
                    self.tab.monitor_live_check, self.tab.catalog_button, self.tab.rescan_button,
                ):
                    self.assertTrue(control.winfo_viewable(), str(control))
                    self.assertGreater(control.winfo_height(), 0, str(control))
                    self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                         self.root.winfo_rootx() + self.root.winfo_width(), str(control))
                    self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                         self.root.winfo_rooty() + self.root.winfo_height(), str(control))
                self.assertGreaterEqual(self.tab.assigned_tags_text.winfo_height(), 45)
        self.select(self.paths[:1])
        self.assertTrue(self.tab.play_button.winfo_viewable())
        self.assertTrue(self.tab.waveform_canvas.winfo_viewable())

    def test_automatic_lengths_hide_idle_retry_but_preserve_stop_resume_and_errors(self):
        checker = self.tab.duration_check
        self.assertFalse(checker.button.winfo_manager())
        started = threading.Event()

        def scan(paths, cancel, progress, *, batch_callback):
            paths = tuple(paths)
            self.assertEqual(set(self.paths), set(paths))
            progress(1, len(paths))
            batch_callback({paths[0]: 2.0})
            started.set()
            cancel.wait(3)
            return {paths[0]: 2.0}

        def wait_for(predicate):
            deadline = time.monotonic() + 4
            while not predicate() and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertTrue(predicate())
            self.root.update()

        with mock.patch("audio_duration.scan_durations", side_effect=scan):
            self.tab._check_durations()
            self.assertIn("Checking", checker.status.get())
            self.assertTrue(checker.progress.winfo_manager())
            wait_for(lambda: started.is_set() and "1 of 2" in checker.status.get())
            self.assertEqual("Stop length check", checker.button.cget("text"))
            checker.button.invoke()
            self.assertIn("Stopping", checker.status.get())
            wait_for(lambda: checker.cancel_event is None)
        self.assertEqual("Resume length check", checker.button.cget("text"))
        self.assertFalse(checker.progress.winfo_manager())
        with mock.patch("audio_duration.scan_durations", side_effect=OSError("decoder unavailable")):
            checker.button.invoke()
            wait_for(lambda: checker.cancel_event is None)
        self.assertIn("Length check failed: decoder unavailable", checker.status.get())
        self.assertEqual("Retry length check", checker.button.cget("text"))
        with mock.patch("audio_duration.scan_durations", return_value={path: None for path in self.paths}):
            checker.button.invoke()
            wait_for(lambda: checker.cancel_event is None)
        self.assertIn("Length unavailable for 2", checker.status.get())
        self.assertFalse(checker.button.winfo_manager())
        with mock.patch("audio_duration.scan_durations", return_value={path: 2.0 for path in self.paths}):
            self.tab._check_durations()
            wait_for(lambda: checker.cancel_event is None)
        self.assertEqual("Sound lengths checked.", checker.status.get())
        self.assertFalse(checker.button.winfo_manager())

    def test_library_quarantine_partial_completion_keeps_failed_selection(self):
        self.root.organize_panel = mock.Mock()
        self.root.organize_panel.open_bloat_cleanup.return_value = True
        self.select(self.paths)
        self.invoke_sound_action("Move to quarantine…")
        complete = self.root.organize_panel.open_bloat_cleanup.call_args.kwargs["on_complete"]
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute("DELETE FROM assets WHERE path = ?", (self.paths[0],))
        connection.close()
        with mock.patch.object(self.tab, "_check_durations"), \
                mock.patch.object(self.tab, "_refresh_live_catalog"):
            complete(self.paths[:1], "Moved 1 sound; the other sound needs review.")
            self.root.update()
        self.assertEqual(self.paths[1:], self.tab._selected_paths())
        self.assertEqual(self.paths[1:], list(self.tab._asset_paths.values()))
        self.assertEqual(1, self.tab._filtered_count)
        self.assertFalse(self.tab._quarantine_pending)

    def test_multiple_selected_sounds_cannot_use_single_sound_playback(self):
        self.select(self.paths)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            self.tab._selected_path()

    def test_inline_apply_and_remove_only_change_frozen_selected_paths(self):
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Partial").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths)
        self.tab.live_tag_var.set("Sounds|Partial")
        with mock.patch("tab_tags.ask_confirm", return_value=True):
            self.preview_inline()
        self.finish_inline_change()
        self.assertEqual([("Sounds|Partial", "2/2 all")], self.live_rows())
        self.select(self.paths[:1])
        with mock.patch("tab_tags.ask_confirm", return_value=True):
            self.preview_inline("remove")
        self.finish_inline_change()
        self.assertEqual([], ableton_tags.sample_tags(self.paths[0]))
        self.assertEqual(["Sounds|Partial"], ableton_tags.sample_tags(self.paths[1]))
        self.assertNotIn("only-first", sorter_engine.get_asset_tags(self.paths[0]))
        self.show_error.assert_not_called()

    def test_inline_cancel_and_invalid_tag_never_write_sidecars(self):
        self.select(self.paths)
        self.tab.live_tag_var.set("Sounds|Cancelled")
        with mock.patch("tab_tags.ask_confirm", return_value=False):
            self.preview_inline()
        self.finish_inline_change(save=False)
        self.tab.live_tag_var.set("Sounds||Invalid")
        self.preview_inline()
        self.show_error.assert_called_once()
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))

    def test_existing_dialog_cannot_write_during_selected_refresh(self):
        self.tab._live_refresh_queue = mock.Mock()
        try:
            with mock.patch("tab_tags.show_notice") as notice, mock.patch.object(
                ableton_tags, "prepare_edit"
            ) as prepare:
                self.assertFalse(self.tab._edit_live_tags(self.paths, "Sounds|No", "add"))
            notice.assert_called_once()
            prepare.assert_not_called()
        finally:
            self.tab._live_refresh_queue = None

    def test_suggestion_failure_reports_error_and_retains_old_choices(self):
        dialog = self.suggestion_editor()
        dialog.tag_entry.configure(values=("Sounds|Stale",))
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=ValueError("Unavailable index")):
            self.tab._load_live_tag_suggestions()
            self.wait_for_vocabulary()
        self.assertEqual(("Sounds|Stale",), dialog.tag_entry.cget("values"))
        self.assertIn("Unavailable index", self.show_error.call_args.args[1])

    def test_slow_dropdown_query_is_background_single_flight_and_cached(self):
        dialog = self.suggestion_editor()
        release = threading.Event()
        threads = []
        def read(**_kwargs):
            threads.append(threading.current_thread())
            if not release.wait(3):
                raise ValueError("Test reader timed out")
            return [("ableton:Genres|Ambient", 5)]
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=read) as scan:
            try:
                start = time.perf_counter()
                for _ in range(10):
                    self.tab._load_live_tag_suggestions()
                self.assertLess(time.perf_counter() - start, 0.1)
                self.assertEqual(1, scan.call_count)
                heartbeat = []
                self.root.after(0, lambda: heartbeat.append(True))
                self.root.update()
                self.assertEqual([True], heartbeat)
            finally:
                release.set()
            self.wait_for_vocabulary()
            self.assertTrue(all(thread is not threading.main_thread() for thread in threads))
            self.assertIn("Genres|Ambient", dialog.tag_entry.cget("values"))
            self.tab.live_group_var.set("Keep custom group")
            self.tab.live_tag_var.set("Keep typed tag")
            for _ in range(10):
                self.tab._load_live_tag_suggestions()
            self.assertEqual(1, scan.call_count)
            self.assertEqual("Keep typed tag", self.tab.live_tag_var.get())
            self.assertEqual("Keep custom group", self.tab.live_group_var.get())
            self.tab._tag_suggestions_revision += 1
            self.tab._load_live_tag_suggestions()
            self.wait_for_vocabulary()
            self.assertEqual(2, scan.call_count)


    def test_suggestion_invalidation_discards_stale_read_and_updates_open_editors(self):
        release = threading.Event()
        started = threading.Event()
        calls = []
        def read(**_kwargs):
            calls.append(True)
            if len(calls) == 1:
                started.set()
                if not release.wait(3):
                    raise ValueError("Test reader timed out")
                return [("ableton:Workflow|Old", 1)]
            return [("ableton:Workflow|Current", 1)]
        self.select(self.paths)
        with mock.patch.object(sorter_engine, "list_indexed_tags", side_effect=read):
            try:
                self.tab._load_live_tag_suggestions()
                self.assertTrue(started.wait(1))
                self.tab._tag_suggestions_revision += 1
                self.tab._open_live_batch()
                batch = self.tab._live_batch_dialog
                self.tab._load_live_tag_suggestions()
            finally:
                release.set()
            self.wait_for_vocabulary()
            self.assertEqual(2, len(calls))
            self.assertNotIn("Workflow|Old", batch.tag_entry.cget("values"))
            self.assertIn("Workflow|Current", batch.tag_entry.cget("values"))
            tag_entry, group_entry = batch.tag_entry, batch.group_entry
            self.tab._live_vocabulary = ("Genres|Ambient",)
            self.tab._update_tag_suggestion_choices()
            self.assertIn("Genres|Ambient", tag_entry.cget("values"))
            self.assertIn("Genres", group_entry.cget("values"))

    def test_watcher_refresh_invalidates_dropdown_cache(self):
        self.tab._metadata_queue = queue.Queue()
        self.tab._metadata_queue.put(("refreshed", {}, None))
        before = self.tab._tag_suggestions_revision
        self.tab._finish_metadata_poll(gui_theme.USER_LIBRARY_PATH)
        self.assertGreater(self.tab._tag_suggestions_revision, before)

    def test_selection_edit_planning_does_not_block_tk(self):
        release = threading.Event()
        started = threading.Event()
        original = ableton_tags.prepare_batch
        def delayed(*args, **kwargs):
            started.set()
            if not release.wait(3):
                raise ValueError("Timed out waiting for test release")
            return original(*args, **kwargs)
        with mock.patch.object(ableton_tags, "prepare_batch", side_effect=delayed):
            try:
                before = time.monotonic()
                self.assertTrue(self.tab._edit_live_tags(self.paths, "Drums|Kick", "add"))
                self.assertLess(time.monotonic() - before, 0.5)
                self.assertTrue(started.wait(1))
                heartbeat = []
                self.root.after(0, lambda: heartbeat.append(True))
                self.root.update()
                self.assertEqual([True], heartbeat)
                self.assertTrue(self.tab._live_batch_dialog.busy)
            finally:
                release.set()
            self.wait_for_batch(self.tab._live_batch_dialog)
        self.assertEqual([], ableton_tags.sample_tags(self.paths[0]))

    def test_direct_live_edit_shows_existing_manual_and_catalog_tags(self):
        ableton_tags.prepare_edit(self.paths[:1], "Sounds|Voice").commit()
        database = os.path.join(self.temp_dir.name, "catalog.db")
        with open(database, "wb"):
            pass
        sample = live_catalog.CatalogSample(self.paths[0], (), ("Type|Loop",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.temp_dir.name, database)

        self.assertTrue(self.tab._edit_live_tags(self.paths[:1], "Sounds|Strings", "add"))
        batch = self.tab._live_batch_dialog
        self.wait_for_batch(batch)
        batch.geometry("680x740")
        self.root.update()
        rows = {batch.assigned_tree.item(row, "values")[0]: row
                for row in batch.assigned_tree.get_children()}
        self.assertEqual({"Sounds|Voice", "Type|Loop"}, set(rows))
        self.assertLessEqual(batch.assigned_tree.winfo_rootx() + batch.assigned_tree.winfo_width(),
                             batch.winfo_rootx() + batch.winfo_width())
        self.assertLessEqual(batch.assigned_tree.winfo_rooty() + batch.assigned_tree.winfo_height(),
                             batch.winfo_rooty() + batch.winfo_height())
        self.assertIsNotNone(batch.plan)
        self.assertEqual(["Sounds|Voice"], ableton_tags.sample_tags(self.paths[0]))
        batch.assigned_tree.selection_set(rows["Type|Loop"])
        self.root.update()
        self.assertEqual("Remove", batch.action_var.get())
        batch.review()
        self.wait_for_batch(batch)
        self.assertIn("- Type|Loop", batch.preview.get("1.0", "end"))
        self.assertEqual([], ableton_tags.read_sample_metadata(self.paths[:1])[
            os.path.normcase(os.path.abspath(self.paths[0]))
        ]["hidden_tags"])

    def test_selected_live_refresh_reads_external_changes_without_writing(self):
        ableton_tags.prepare_edit(self.paths, "Sounds|External").commit()
        self.select(self.paths[:1])
        with mock.patch.object(ableton_tags.TagEdit, "commit") as write:
            self.tab._refresh_selected_live_tags()
            self.assertEqual("disabled", ("normal" if self.tab._tag_actions_enabled else "disabled"))
            self.select(self.paths[1:])
            self.wait_for_live_refresh()
            write.assert_not_called()
        self.assertEqual(["Sounds|External"], sorter_engine.get_indexed_asset(self.paths[0])["ableton_tags"])
        self.assertEqual([], sorter_engine.get_indexed_asset(self.paths[1])["ableton_tags"])
        self.assertEqual(self.paths[1:], self.tab._selected_paths())
        self.assertEqual([], self.live_rows())
        self.show_error.assert_not_called()

    def test_selected_live_refresh_error_reenables_controls_and_keeps_cache(self):
        ableton_tags.prepare_edit(self.paths, "Sounds|Keep").commit()
        sorter_engine.refresh_live_tag_cache(self.paths)
        self.select(self.paths)
        with mock.patch.object(sorter_engine, "refresh_live_tag_cache", side_effect=ValueError("Invalid XMP")):
            self.tab._refresh_selected_live_tags()
            self.wait_for_live_refresh()
        self.assertEqual("normal", ("normal" if self.tab._tag_actions_enabled else "disabled"))
        self.assertEqual([("Sounds|Keep", "2/2 all")], self.live_rows())
        self.assertIn("Invalid XMP", self.show_error.call_args.args[1])


    def test_explicit_live_edit_confirms_writes_and_refreshes(self):
        self.select(self.paths)
        self.assertTrue(self.tab._edit_live_tags(self.paths, "Sounds|Shared", "add"))
        batch = self.tab._live_batch_dialog
        self.wait_for_batch(batch)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True) as confirm:
            batch.save()
        self.wait_for_batch(batch)
        self.assertIn("2 sounds selected", batch.selection_label.cget("text"))
        for path in self.paths:
            self.assertEqual(["Sounds|Shared"], ableton_tags.sample_tags(path))
            self.assertEqual(["Sounds|Shared"], sorter_engine.get_indexed_asset(path)["ableton_tags"])
        batch.close()
        self.assertTrue(self.tab._edit_live_tags(
            self.paths, "Sounds|Shared", "rename", "Character|Renamed"
        ))
        batch = self.tab._live_batch_dialog
        self.wait_for_batch(batch)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True):
            batch.save()
        self.wait_for_batch(batch)
        for path in self.paths:
            self.assertEqual(["Character|Renamed"], ableton_tags.sample_tags(path))
        self.show_error.assert_not_called()

    def test_cancelled_live_edit_does_not_create_sidecars(self):
        self.assertTrue(self.tab._edit_live_tags(self.paths, "Sounds|No", "add"))
        batch = self.tab._live_batch_dialog
        self.wait_for_batch(batch)
        with mock.patch("live_tag_batch.ask_confirm", return_value=False):
            batch.close()
        self.assertFalse(os.path.isdir(os.path.join(self.temp_dir.name, "Ableton Folder Info")))
        self.show_error.assert_not_called()

    def test_live_cache_error_explicitly_reports_that_sidecars_were_saved(self):
        self.assertTrue(self.tab._edit_live_tags(self.paths, "Sounds|Saved", "add"))
        batch = self.tab._live_batch_dialog
        self.wait_for_batch(batch)
        with mock.patch("live_tag_batch.ask_confirm", return_value=True), mock.patch(
            "tab_tags.sorter_engine.refresh_live_tag_cache", side_effect=ValueError("Stale index")
        ):
            batch.save()
            self.wait_for_batch(batch)
        self.assertIn("sidecars were saved", self.show_error.call_args.args[1])
        self.assertEqual(["Sounds|Saved"], ableton_tags.sample_tags(self.paths[0]))
    def test_clear_chips_independently_and_clear_all(self):
        self.tab.search_var.set("first")
        self.tab._active_collection = "Favorites"
        self.tab.favorites_only = True
        self.tab.active_tag_filter = "shared"
        self.tab._page_index = 5
        self.tab._render_results(load_sidebar=False)
        chips = self.tab.filter_chips.winfo_children()
        self.assertEqual(4, len(chips))
        chips[0].invoke()
        self.assertEqual("", self.tab.search_var.get())
        self.assertEqual("Favorites", self.tab._active_collection)
        self.assertEqual("shared", self.tab.active_tag_filter)
        self.assertEqual(0, self.tab._page_index)
        self.tab._clear_filter("collection")
        self.assertEqual("All sounds", self.tab._active_collection)
        self.assertFalse(self.tab.favorites_only)
        self.assertEqual("shared", self.tab.active_tag_filter)
        self.tab._clear_filter("tag")
        self.root.update()
        self.assertEqual(2, len(self.tab._asset_paths))
        self.assertEqual([], self.tab.filter_chips.winfo_children())
        self.tab.search_var.set("first")
        self.tab._render_results(load_sidebar=False)
        clear_all = self.tab.filter_chips.winfo_children()[-1]
        self.assertEqual("Clear all", clear_all.cget("text"))
        clear_all.invoke()
        self.assertEqual(2, len(self.tab._asset_paths))
        self.show_error.assert_not_called()

    def test_long_filter_chips_fit_at_minimum_width(self):
        self.tab.search_var.set("a long search " * 20)
        self.tab._active_collection = "One-shots"
        self.tab.active_tag_filter = "a-long-personal-tag-" * 4
        self.tab._refresh_filter_chips()
        self.root.update()
        right_edge = self.root.winfo_rootx() + self.root.winfo_width()
        for chip in self.tab.filter_chips.winfo_children():
            self.assertLess(chip.winfo_rootx() + chip.winfo_width(), right_edge)
        self.assertGreater(self.tab.assigned_tags_text.winfo_height(), 20)

class BulkTagValidationTests(unittest.TestCase):
    def test_bulk_changes_reject_stale_paths_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(
                sorter_engine, "ASSET_INDEX_FILE", os.path.join(directory, "assets.db")
            ):
                path = os.path.join(directory, "sound.wav")
                with open(path, "wb") as handle:
                    handle.write(b"sound")
                sorter_engine.index_asset(path, directory, "test", 1.0, ["favorite"])
                stale_path = os.path.join(directory, "not-indexed.wav")
                for remove in (False, True):
                    with self.assertRaisesRegex(ValueError, "no longer indexed"):
                        sorter_engine.bulk_update_asset_tags(
                            [path, stale_path], "favorite", remove=remove
                        )
                    self.assertEqual(["favorite"], sorter_engine.get_asset_tags(path))
                    self.assertEqual([], sorter_engine.get_asset_tags(stale_path))


if __name__ == "__main__":
    unittest.main()
