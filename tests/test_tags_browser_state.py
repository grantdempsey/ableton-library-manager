import unittest
import queue
from unittest import mock

import gui_theme
from tab_tags import TagsTab


class TagsBrowserStateTests(unittest.TestCase):
    def test_shortcut_cleanup_preserves_other_root_bindings(self):
        tab = object.__new__(TagsTab)
        root = mock.Mock()
        root._w = "."
        root.tk.call.return_value = (
            'if {"[before %#]" == "break"} break\n'
            'if {"[ours %#]" == "break"} break\n'
            'if {"[after %#]" == "break"} break'
        )
        tab._search_shortcut_root = root
        tab._search_shortcut_bind_id = "ours"

        tab._cleanup_search_shortcut(mock.Mock(widget=object()))
        root.tk.call.assert_not_called()
        tab._cleanup_search_shortcut(mock.Mock(widget=tab))

        self.assertEqual(
            'if {"[before %#]" == "break"} break\n'
            'if {"[after %#]" == "break"} break',
            root.tk.call.call_args.args[-1],
        )
        root.deletecommand.assert_called_once_with("ours")
        self.assertIsNone(tab._search_shortcut_bind_id)

    def test_freshness_separates_sound_scan_from_live_tag_check(self):
        tab = object.__new__(TagsTab)
        tab._last_full_scan = "10:00"
        tab._last_metadata_sync = "10:05"
        tab.freshness_var = mock.Mock()
        TagsTab._set_freshness(tab, "Use Rescan library to find new sounds.")
        text = tab.freshness_var.set.call_args.args[0]
        self.assertIn("Rescan library to find new sounds", text)
        self.assertIn("Sounds last scanned: 10:00", text)
        self.assertIn("Manual tags last checked: 10:05", text)
        self.assertIn("Live catalog: not checked this session", text)

    def test_status_omits_redundant_application_prefix(self):
        tab = object.__new__(TagsTab)
        tab.status_label_ref = mock.Mock()

        TagsTab._set_status(tab, "Scan complete.")

        tab.status_label_ref.config.assert_called_once_with(
            text="Scan complete.",
            fg=gui_theme.THEME["accent_gold"],
        )

    def test_library_change_invalidates_counts_and_preserves_filters(self):
        tab = object.__new__(TagsTab)
        tab._sidebar_generation = 3
        tab._catalog_cancel = None
        tab._static_counts = {"library": {"All sounds": 100}}
        tab._cached_tags = [("favorite", 100)]
        tab._cached_tag_scope = ("type:loop", False, "kick")
        tab._rendered_tag_scope = tab._cached_tag_scope
        tab._sidebar_loaded = True
        tab._has_loaded = True
        tab._page_index = 4
        tab._active_collection = "Loops"
        tab.active_tag_filter = "favorite"
        tab.search_var = mock.Mock()
        tab.search_var.get.return_value = "kick"
        tab._tab_is_visible = mock.Mock(return_value=False)
        tab.ensure_loaded = mock.Mock()
        tab._clear_selection = mock.Mock()
        tab._capture_page_selection = mock.Mock()
        tab._selection_scope = (gui_theme.USER_LIBRARY_PATH,)
        tab._selection_revision = 0
        tab._tag_suggestions_revision = 0

        tab.invalidate_library()

        self.assertEqual(4, tab._sidebar_generation)
        self.assertEqual({}, tab._static_counts)
        self.assertEqual([], tab._cached_tags)
        self.assertIsNone(tab._cached_tag_scope)
        self.assertIsNone(tab._rendered_tag_scope)
        self.assertFalse(tab._sidebar_loaded)
        self.assertFalse(tab._has_loaded)
        self.assertEqual(0, tab._page_index)
        self.assertEqual("Loops", tab._active_collection)
        self.assertEqual("favorite", tab.active_tag_filter)
        tab.search_var.set.assert_not_called()
        tab.ensure_loaded.assert_not_called()
        tab._clear_selection.assert_not_called()
        self.assertEqual(1, tab._selection_revision)
        self.assertEqual(1, tab._tag_suggestions_revision)

        tab._tab_is_visible.return_value = True
        tab.invalidate_library()
        tab.ensure_loaded.assert_called_once_with()

    def test_library_location_change_clears_captured_selection(self):
        tab = object.__new__(TagsTab)
        tab._sidebar_generation = 0
        tab._catalog_cancel = None
        tab._static_counts = {}
        tab._selection_scope = ("previous library",)
        tab._tag_suggestions_revision = 0
        tab._capture_page_selection = mock.Mock()
        tab._clear_selection = mock.Mock()
        tab._tab_is_visible = mock.Mock(return_value=False)

        with mock.patch.object(gui_theme, "USER_LIBRARY_PATH", "new library"):
            tab.invalidate_library()

        tab._capture_page_selection.assert_called_once_with()
        tab._clear_selection.assert_called_once_with()

    def test_archive_completion_discards_only_confirmed_moved_paths(self):
        tab = object.__new__(TagsTab)
        tab._selection_paths = {"moved", "failed", "skipped"}
        tab._selection_revision = 0
        tab._asset_paths = {"a": "moved", "b": "failed", "c": "skipped"}
        tab.asset_tree = mock.Mock()
        tab.asset_tree.selection.return_value = ("a", "b", "c")
        tab._bloat_cleanup_queue = queue.Queue()
        tab._bloat_cleanup_queue.put(({
            "moved": 1, "moved_paths": ["moved"], "skipped": 1,
            "errors": ["failed"], "cancelled": False, "log_path": None,
        }, None))
        tab.invalidate_library = mock.Mock()
        tab._set_status = mock.Mock()
        root = mock.Mock()
        tab.winfo_toplevel = mock.Mock(return_value=root)

        with mock.patch("tab_tags.show_notice"):
            tab._finish_bloat_cleanup()

        self.assertEqual({"failed", "skipped"}, tab._selection_paths)
        tab.asset_tree.selection_remove.assert_called_once_with(("a",))
        tab.invalidate_library.assert_called_once_with()
        root.event_generate.assert_called_once_with("<<LibraryChanged>>", when="tail")

    def test_archive_failure_keeps_selection_and_invalidates_possible_partial_moves(self):
        tab = object.__new__(TagsTab)
        tab._bloat_cleanup_queue = queue.Queue()
        tab._bloat_cleanup_queue.put((None, ValueError("unverifiable")))
        tab._selection_paths = {"failed"}
        tab.invalidate_library = mock.Mock()
        root = mock.Mock()
        tab.winfo_toplevel = mock.Mock(return_value=root)

        with mock.patch("tab_tags.messagebox.showerror") as showerror:
            tab._finish_bloat_cleanup()

        self.assertEqual({"failed"}, tab._selection_paths)
        tab.invalidate_library.assert_called_once_with()
        root.event_generate.assert_called_once_with("<<LibraryChanged>>", when="tail")
        self.assertIn("Some sounds may have moved", showerror.call_args.args[1])

    def test_unfavorite_only_discards_selection_after_success_in_favorites_view(self):
        tab = object.__new__(TagsTab)
        tab._selected_paths = mock.Mock(return_value=["sound"])
        tab._asset_paths = {"row": "sound"}
        tab.favorites_only = True
        tab.active_tag_filter = ""
        tab._discard_selection = mock.Mock()
        tab._render_results = mock.Mock()
        tab._set_status = mock.Mock()
        root = mock.Mock()
        tab.winfo_toplevel = mock.Mock(return_value=root)
        lease = mock.MagicMock()
        with mock.patch("tab_tags.gui_theme.claim_library_job", return_value=lease), \
                mock.patch("tab_tags.sorter_engine.bulk_update_asset_tags") as update:
            update.side_effect = ValueError("unverifiable")
            with self.assertRaises(ValueError):
                tab._update_selected_tag("favorite", remove=True)
            tab._discard_selection.assert_not_called()
            tab._render_results.assert_not_called()
            root.event_generate.assert_not_called()
            update.side_effect = None
            tab._update_selected_tag("favorite", remove=True)

        tab._discard_selection.assert_called_once_with(("sound",))
        tab._render_results.assert_called_once_with(refresh_sidebar=True)
        root.event_generate.assert_called_once_with("<<LibraryChanged>>", when="tail")

    def test_sidebar_reload_redraws_counts_even_when_scope_is_unchanged(self):
        tab = object.__new__(TagsTab)
        tab._sidebar_generation = 1
        tab._active_collection = "All sounds"
        tab.favorites_only = False
        tab.search_var = mock.Mock()
        tab.search_var.get.return_value = ""
        tab._rendered_tag_scope = ("", False, "")
        tab._safe_render_results = mock.Mock()
        data = {
            "total_count": 1,
            "collection_counts": {"All sounds": 1},
            "tags": [("favorite", 1)],
            "tag_scope": ("", False, ""),
        }

        tab._finish_sidebar_load(data, None, 1)

        self.assertIsNone(tab._rendered_tag_scope)
        self.assertEqual(1, tab._cached_total_count)
        self.assertEqual({"All sounds": 1}, tab._collection_counts)
        tab._safe_render_results.assert_called_once_with()

    def test_rescan_refreshes_sidebar_counts_and_resets_paging(self):
        tab = object.__new__(TagsTab)
        tab.rescan_button = mock.Mock()
        tab._set_freshness = mock.Mock()
        tab.filter_button = mock.Mock()
        tab._set_status = mock.Mock()
        tab._render_results = mock.Mock()
        tab._fingerprint_after_scan = mock.Mock()
        tab._page_index = 10
        tab._static_counts = {"All sounds": 100}
        tab._has_loaded = False

        tab._finish_refresh(1, None)

        tab._fingerprint_after_scan.assert_called_once_with()
        self.assertEqual(0, tab._page_index)
        self.assertEqual({}, tab._static_counts)
        tab._set_freshness.assert_called_once_with(
            "Library scan complete; Live tags checked."
        )
        tab._set_status.assert_called_once_with("Scan complete. Found 1 sound.")
        tab._render_results.assert_called_once_with(refresh_sidebar=True)

    def test_rescan_error_is_retained_for_deferred_ui_callback(self):
        tab = object.__new__(TagsTab)
        tab._finish_refresh = mock.Mock()
        tab._library_work_results = queue.Queue()
        callbacks = []
        tab.after = lambda _delay, callback: callbacks.append(callback)
        error = PermissionError("Library is inaccessible")

        with mock.patch(
            "tab_tags.sorter_engine.index_existing_library", side_effect=error
        ):
            tab._discover_then_refresh("library")

        tab._finish_library_work()
        tab._finish_refresh.assert_called_once_with(0, error)

    def test_programmatic_filter_selection_is_guarded(self):
        tab = object.__new__(TagsTab)
        tab._updating_browser_filters = True
        tab.refresh = mock.Mock()
        tab.collection_list = mock.Mock()
        tab.tag_list = mock.Mock()

        tab._collection_selected(None)
        tab._tag_selected(None)

        tab.refresh.assert_not_called()

    def test_empty_tag_cache_does_not_mean_sidebar_is_unloaded(self):
        tab = object.__new__(TagsTab)
        tab._sidebar_loaded = True
        tab._sidebar_generation = 0
        tab._sidebar_loading = False
        tab._cached_tags = []
        tab._cached_tag_scope = ("", False, "")
        tab._active_collection = "All sounds"
        tab.favorites_only = False
        tab._updating_browser_filters = False
        tab._cached_total_count = 0
        tab._collection_counts = {}
        tab._asset_paths = {}
        tab._selection_paths = set()
        tab._selection_scope = None
        tab._selection_revision = 0
        tab._page_index = 0
        tab._page_size = 250
        tab._sort_column = "filename"
        tab._sort_reverse = False
        tab.active_tag_filter = ""
        tab.search_var = mock.Mock()
        tab.search_var.get.return_value = ""
        tab.asset_tree = mock.Mock()
        tab.asset_tree.selection.return_value = []
        tab.asset_tree.get_children.return_value = []
        tab.page_label = mock.Mock()
        tab.total_label = mock.Mock()
        tab.previous_page_button = mock.Mock()
        tab.next_page_button = mock.Mock()
        tab.collection_list = mock.Mock()
        tab.tag_list = mock.Mock()
        tab._refresh_collections = mock.Mock()
        tab._refresh_filter_chips = mock.Mock()
        tab._show_selected_asset = mock.Mock()

        with mock.patch("tab_tags.sorter_engine.list_indexed_tags") as list_tags:
            with mock.patch.object(tab, "_load_sidebar_data") as load_sidebar:
                with mock.patch(
                    "tab_tags.sorter_engine.list_indexed_assets", return_value=[]
                ) as list_assets:
                    with mock.patch(
                        "tab_tags.sorter_engine.count_indexed_assets", return_value=0
                    ):
                        tab._render_results()
                        tab._page_index = 3
                        tab._render_results()

        load_sidebar.assert_not_called()
        list_tags.assert_not_called()
        self.assertEqual(0, tab._page_index)
        self.assertEqual(3, list_assets.call_count)
        self.assertEqual(0, tab._filtered_count)

    def test_sidebar_data_counts_library_independently_of_cached_total(self):
        tab = object.__new__(TagsTab)
        tab._active_collection = "Loops"
        tab.favorites_only = True
        with mock.patch(
            "tab_tags.sorter_engine.count_indexed_assets", return_value=44099
        ) as count_assets, mock.patch(
            "tab_tags.sorter_engine.list_indexed_tags", return_value=[("kick", 3)]
        ) as list_tags, mock.patch(
            "tab_tags.sorter_engine.load_sidebar_snapshot", return_value=None
        ), mock.patch("tab_tags.sorter_engine.save_sidebar_snapshot"):
            data = tab._load_sidebar_data("library", "All sounds", False)

        self.assertEqual(data["total_count"], 44099)
        self.assertEqual(
            data["collection_counts"],
            {
                "All sounds": 44099,
                "Favorites": 44099,
                "Loops": 44099,
                "One-shots": 44099,
                "MIDI": 44099,
            },
        )
        self.assertEqual(data["tag_scope"], ("", False, ""))
        self.assertEqual(count_assets.call_count, 5)
        list_tags.assert_called_once_with(
            "library", search_text="", favorites_only=False
        )

    def test_stale_sidebar_result_is_not_rendered(self):
        tab = object.__new__(TagsTab)
        tab._sidebar_generation = 2
        tab._sidebar_loading = True
        tab._static_counts = {"library": {"All sounds": 100}}
        tab._request_sidebar_load = mock.Mock()
        tab._finish_sidebar_load({"total_count": 1}, None, 1)

        tab._request_sidebar_load.assert_called_once()
        self.assertEqual({}, tab._static_counts)

    def test_tag_selection_does_not_mutate_collection_callback_state(self):
        tab = object.__new__(TagsTab)
        tab._updating_browser_filters = False
        tab.tag_list = mock.Mock()
        tab.collection_list = mock.Mock()
        tab.collection_list.curselection.return_value = []
        tab.tag_list.curselection.return_value = [0]
        tab.tag_list.get.return_value = "category:kick  (12)"
        tab._tag_browser_rows = [("category:kick", 12, "category:kick")]
        tab._page_index = 3
        tab.favorites_only = True
        tab.active_tag_filter = ""
        tab._active_collection = "Loops"
        tab._safe_render_results = mock.Mock()

        tab._tag_selected(None)

        self.assertEqual(tab.active_tag_filter, "category:kick")
        self.assertFalse(tab.favorites_only)
        self.assertEqual(tab._active_collection, "Loops")
        self.assertEqual(tab._page_index, 0)
        tab.collection_list.selection_clear.assert_not_called()
        tab._safe_render_results.assert_called_once_with()
        self.assertFalse(tab._updating_browser_filters)

    def test_collection_selection_helper_keeps_callback_guard_active(self):
        tab = object.__new__(TagsTab)
        tab._updating_browser_filters = False
        tab._active_collection = ""
        tab.collection_list = mock.Mock()

        tab._set_collection_selection()

        tab.collection_list.selection_clear.assert_called_once_with(0, "end")
        tab.collection_list.selection_set.assert_not_called()
        self.assertFalse(tab._updating_browser_filters)

    def test_tag_release_selects_clicked_row_explicitly(self):
        tab = object.__new__(TagsTab)
        tab._updating_browser_filters = False
        tab.tag_list = mock.Mock()
        tab.tag_list.nearest.return_value = 4
        tab.tag_list.size.return_value = 10
        tab.tag_list.get.return_value = "category:kick  (12)"
        tab._tag_browser_rows = [("category:kick", 12, "category:kick")] * 10
        tab._apply_tag_filter = mock.Mock()

        tab._tag_released(mock.Mock(y=25))

        tab.tag_list.selection_clear.assert_called_once_with(0, "end")
        tab.tag_list.selection_set.assert_called_once_with(4)
        tab._apply_tag_filter.assert_called_once_with("category:kick", exact=True)
        self.assertFalse(tab._updating_browser_filters)


if __name__ == "__main__":
    unittest.main()
