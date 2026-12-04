import os
import threading
import unittest
import wave
from unittest import mock

import audio_duration
import sorter_engine

sqlite3_connect = sorter_engine.sqlite3.connect


class AssetPagingTests(unittest.TestCase):
    def setUp(self):
        self.original_db = sorter_engine.ASSET_INDEX_FILE
        self.temp_dir = self._make_temp_dir()
        sorter_engine.ASSET_INDEX_FILE = os.path.join(self.temp_dir, "assets.db")

    def tearDown(self):
        sorter_engine.ASSET_INDEX_FILE = self.original_db
        self._cleanup_temp_dir()

    def _make_temp_dir(self):
        import tempfile
        return tempfile.mkdtemp()

    def _cleanup_temp_dir(self):
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_library_pages_still_read_while_another_job_is_writing(self):
        path = os.path.join(self.temp_dir, "kick.wav")
        with open(path, "wb") as sound_file:
            sound_file.write(b"audio")
        sorter_engine.index_asset(path, "Sounds", "test", 1.0, [])
        writer = sorter_engine.sqlite3.connect(sorter_engine.ASSET_INDEX_FILE, timeout=0)
        try:
            writer.execute("BEGIN EXCLUSIVE")
            writer.execute("UPDATE assets SET filename = 'busy.wav'")
            with mock.patch.object(sorter_engine.sqlite3, "connect",
                                   lambda *args, **kwargs: sqlite3_connect(*args, timeout=0.2)):
                self.assertEqual(1, len(sorter_engine.list_indexed_assets(limit=10, offset=0)))
        finally:
            writer.rollback()
            writer.close()

    def test_first_connection_reads_while_another_job_is_writing(self):
        path = os.path.join(self.temp_dir, "kick.wav")
        with open(path, "wb") as sound_file:
            sound_file.write(b"audio")
        sorter_engine.index_asset(path, "Sounds", "test", 1.0, ["category:Drums"])
        # A new app launch prepares the schema again; nothing needs writing this time.
        sorter_engine._ASSET_SCHEMA_READY.discard(os.path.abspath(sorter_engine.ASSET_INDEX_FILE))
        writer = sorter_engine.sqlite3.connect(sorter_engine.ASSET_INDEX_FILE, timeout=0)
        try:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE assets SET filename = 'busy.wav'")
            with mock.patch.object(sorter_engine.sqlite3, "connect",
                                   lambda *args, **kwargs: sqlite3_connect(*args, timeout=0.2)):
                self.assertEqual(1, len(sorter_engine.list_indexed_assets(limit=10, offset=0)))
        finally:
            writer.rollback()
            writer.close()

    def test_tag_filter_matches_spelling_variants_and_live_catalog_rows(self):
        library = os.path.join(self.temp_dir, "library")
        paths = {}
        for name in ("app.wav", "catalog.wav", "hidden.wav", "other.wav"):
            paths[name] = os.path.join(library, name)
            os.makedirs(library, exist_ok=True)
            with open(paths[name], "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(paths[name], library, "test", 1.0, [])
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                connection.execute(
                    "INSERT INTO asset_tags VALUES (?, ' Ableton:TYPE|Loop', 1, 'ableton')",
                    (paths["app.wav"],),
                )
                connection.execute(
                    "INSERT INTO asset_tags VALUES (?, 'ableton:type|loop', 1, 'ableton')",
                    (paths["app.wav"],),
                )
                connection.executemany(
                    "INSERT INTO live_catalog_tags VALUES (?, ?)",
                    [(paths[name], sorter_engine.LIVE_CATALOG_TAG_PREFIX + "Type|Loop")
                     for name in ("catalog.wav", "hidden.wav")],
                )
                connection.execute("INSERT INTO live_catalog_provenance VALUES (?)", (paths["hidden.wav"],))
                connection.execute("INSERT INTO live_hidden_tags VALUES (?, 'Type|Loop')", (paths["hidden.wav"],))
                connection.execute(
                    "INSERT INTO asset_tags VALUES (?, 'favorite ', 1, 'collection')",
                    (paths["other.wav"],),
                )
        finally:
            connection.close()
        for sort_by in ("filename", "duration", "folder"):
            with self.subTest(sort_by=sort_by):
                found = sorter_engine.list_indexed_assets(
                    tag_filter="ableton:type|loop ", library_root=library, limit=-1,
                    paths_only=True, sort_by=sort_by,
                )
                self.assertEqual(sorted([paths["app.wav"], paths["catalog.wav"]]), sorted(found))
        self.assertEqual(2, sorter_engine.count_indexed_assets(library, tag_filter="Ableton:Type|Loop"))
        self.assertEqual(
            [paths["other.wav"]],
            sorter_engine.list_indexed_assets(favorites_only=True, library_root=library,
                                             limit=-1, paths_only=True),
        )
        self.assertEqual([], sorter_engine.list_indexed_assets(
            tag_filter="type|loop", library_root=library, limit=-1, paths_only=True))

    def test_rescan_rewrites_live_cache_only_for_changed_sounds(self):
        library = os.path.join(self.temp_dir, "library")
        os.makedirs(library)
        for name in ("a.wav", "b.wav"):
            with open(os.path.join(library, name), "wb") as handle:
                handle.write(b"audio")
        sorter_engine.index_existing_library(library)
        stale = os.path.join(library, "b.wav")
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                connection.execute(
                    "INSERT INTO asset_tags VALUES (?, 'ableton:Old', 1, 'ableton')", (stale,)
                )
        finally:
            connection.close()
        with mock.patch.object(
            sorter_engine, "_cache_ableton_tags", wraps=sorter_engine._cache_ableton_tags
        ) as rewrite:
            sorter_engine.index_existing_library(library)
        self.assertEqual([stale], [call.args[1] for call in rewrite.call_args_list])
        record = sorter_engine.list_indexed_assets(library_root=library, limit=-1)
        self.assertFalse(any("ableton:Old" in row["tags"] for row in record))

    def test_asset_results_can_be_paged_without_the_old_cap(self):
        for index in range(3):
            path = os.path.join(self.temp_dir, f"sound_{index}.wav")
            with open(path, "wb") as sound_file:
                sound_file.write(b"audio")
            sorter_engine.index_asset(path, "Sounds", "test", 1.0, [])

        first = sorter_engine.list_indexed_assets(limit=2, offset=0)
        second = sorter_engine.list_indexed_assets(limit=2, offset=2)
        self.assertEqual(2, len(first))
        self.assertEqual(1, len(second))

    def test_bulk_results_keep_sorted_visible_tags_across_batches(self):
        paths = [os.path.join(self.temp_dir, f"sound_{index:04}.wav") for index in range(1001)]
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                connection.executemany(
                    "INSERT INTO assets VALUES (?, ?, 1, 0, ?, 'test', 1, '')",
                    [(path, os.path.basename(path), self.temp_dir) for path in paths],
                )
                connection.executemany(
                    "INSERT INTO asset_tags VALUES (?, ?, ?, ?)",
                    [(path, tag, enabled, source) for path in paths for tag, enabled, source in (
                        ("name:z", 1, "generated"), ("category:a", 1, "generated"),
                        ("private", 1, "personal"), ("disabled", 0, "ableton"),
                    )],
                )
        finally:
            connection.close()
        records = sorter_engine.list_indexed_assets(library_root=self.temp_dir, limit=-1)
        self.assertEqual(paths, [row["path"] for row in records])
        self.assertTrue(all(row["tags"] == ["category:a", "name:z"] for row in records))

    def test_path_capture_matches_all_browser_query_branches(self):
        library = os.path.join(self.temp_dir, "library")
        fixtures = (
            ("Loops", "kick_loop.wav", ["favorite", "shared", "bpm:120"]),
            ("One-Shots", "kick.wav", ["shared"]),
            ("MIDI", "notes.mid", ["shared"]),
            ("", "ignore.txt", ["shared"]),
        )
        for folder, filename, tags in fixtures:
            path = os.path.join(library, folder, filename)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, tags)
        outside = os.path.join(self.temp_dir, "outside.wav")
        with open(outside, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(outside, self.temp_dir, "test", 1.0, [])
        for search, tag, favorites in (
            ("", "", False), ("type:loop", "", False), ("type:midi", "", False),
            ("type:one-shot", "shared", False), ("", "shared", False),
            ("", "", True), ("kick -loop", "shared", False),
            ("bpm:120", "shared", True),
        ):
            with self.subTest(search=search, tag=tag, favorites=favorites):
                kwargs = dict(
                    search_text=search, tag_filter=tag, favorites_only=favorites,
                    library_root=library, limit=-1
                )
                records = sorter_engine.list_indexed_assets(**kwargs)
                paths = sorter_engine.list_indexed_assets(**kwargs, paths_only=True)
                self.assertEqual(list(dict.fromkeys(row["path"] for row in records)), paths)
                self.assertFalse(any(path.endswith(".txt") for path in paths))
                self.assertNotIn(outside, paths)
        with mock.patch.object(sorter_engine, "_asset_rows_with_tags", wraps=sorter_engine._asset_rows_with_tags) as rows:
            paths = sorter_engine.list_indexed_assets(limit=-1, paths_only=True)
            self.assertTrue(paths)
            self.assertTrue(rows.call_args.args[2])

    def test_sorting_is_stable_across_pages_for_all_browser_queries(self):
        library = os.path.join(self.temp_dir, "library")
        for folder, filename in (
            ("Z Loops", "same.wav"), ("A Loops", "z.wav"),
            ("B Loops", "same.wav"), ("", "b.wav"),
        ):
            path = os.path.join(library, folder, filename)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, ["favorite", "shared"])
        for search, tag, favorite in (
            ("", "", False), ("type:loop", "", False),
            ("type:loop", "shared", False), ("", "shared", False),
            ("", "", True), ("wav", "shared", True),
        ):
            for column in ("filename", "folder"):
                for reverse in (False, True):
                    with self.subTest(search=search, tag=tag, favorite=favorite,
                                      column=column, reverse=reverse):
                        options = dict(
                            search_text=search, tag_filter=tag, favorites_only=favorite,
                            library_root=library, sort_by=column, sort_reverse=reverse,
                        )
                        all_rows = sorter_engine.list_indexed_assets(**options, limit=-1)
                        paged = [
                            row for offset in range(0, len(all_rows), 2)
                            for row in sorter_engine.list_indexed_assets(**options, limit=2, offset=offset)
                        ]
                        self.assertEqual(all_rows, paged)
                        key = (lambda row: row["filename"].casefold()) if column == "filename" else (
                            lambda row: (
                                "User Library" if row["destination"] == library
                                else os.path.relpath(row["destination"], library)
                            ).casefold()
                        )
                        self.assertEqual(sorted(all_rows, key=key, reverse=reverse), all_rows)
        with self.assertRaises(ValueError):
            sorter_engine.list_indexed_assets(sort_by="path; DROP TABLE assets")

    def test_fingerprint_sort_groups_marked_sounds_before_paging_in_every_query(self):
        import sound_match

        library = os.path.join(self.temp_dir, "library")
        paths = {}
        for name in ("d.wav", "b.wav", "c.wav", "a.wav"):
            path = os.path.join(library, "Loops", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, ["favorite", "shared"])
            paths[name] = path
        unmarked = [row["filename"] for row in sorter_engine.list_indexed_assets(
            library_root=library, sort_by="fingerprint", limit=-1,
        )]
        self.assertEqual(["a.wav", "b.wav", "c.wav", "d.wav"], unmarked)
        connection = sound_match._connect()
        try:
            with connection:
                connection.executemany(
                    "INSERT INTO fingerprints VALUES (?, 1, 1, x'00')",
                    [(paths[name],) for name in ("d.wav", "b.wav")],
                )
        finally:
            connection.close()
        expected = {
            False: ["b.wav", "d.wav", "a.wav", "c.wav"],
            True: ["a.wav", "c.wav", "b.wav", "d.wav"],
        }
        for search, tag, favorite in (
            ("", "", False), ("type:loop", "", False), ("loops", "", False),
            ("", "", True), ("wav", "", True),
        ):
            for reverse in (False, True):
                with self.subTest(search=search, tag=tag, favorite=favorite, reverse=reverse):
                    options = dict(
                        search_text=search, tag_filter=tag, favorites_only=favorite,
                        library_root=library, sort_by="fingerprint", sort_reverse=reverse,
                    )
                    paged = [
                        row["filename"] for offset in (0, 2)
                        for row in sorter_engine.list_indexed_assets(**options, limit=2, offset=offset)
                    ]
                    self.assertEqual(expected[reverse], paged)

    def test_mark_sort_lists_favorites_before_fingerprinted_sounds_across_pages(self):
        import sound_match

        library = os.path.join(self.temp_dir, "library")
        paths = {}
        for name, tags in (("a.wav", ["shared"]), ("b.wav", ["favorite"]),
                           ("c.wav", ["shared"]), ("d.wav", ["favorite"])):
            path = os.path.join(library, "Loops", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, tags)
            paths[name] = path
        connection = sound_match._connect()
        try:
            with connection:
                connection.executemany(
                    "INSERT INTO fingerprints VALUES (?, 1, 1, x'00')",
                    [(paths[name],) for name in ("a.wav", "d.wav")],
                )
        finally:
            connection.close()
        for reverse, expected in ((False, ["d.wav", "b.wav", "a.wav", "c.wav"]),
                                  (True, ["c.wav", "a.wav", "b.wav", "d.wav"])):
            with self.subTest(reverse=reverse):
                paged = [
                    row["filename"] for offset in (0, 2)
                    for row in sorter_engine.list_indexed_assets(
                        library_root=library, sort_by="fingerprint", sort_reverse=reverse,
                        limit=2, offset=offset,
                    )
                ]
                self.assertEqual(expected, paged)

    def test_audio_lengths_sort_numerically_before_paging_and_expire_on_change(self):
        paths = []
        for name, frames in (("long.wav", 1230), ("short.wav", 20), ("medium.wav", 140)):
            path = os.path.join(self.temp_dir, name)
            with wave.open(path, "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(10)
                handle.writeframes(b"\0\0" * frames)
            sorter_engine.index_asset(path, self.temp_dir, "test", 1.0, ["favorite"])
            paths.append(path)
        unknown = os.path.join(self.temp_dir, "notes.mid")
        with open(unknown, "wb") as handle:
            handle.write(b"midi")
        sorter_engine.index_asset(unknown, self.temp_dir, "test", 1.0, [])

        measured = audio_duration.scan_durations(paths + [unknown], threading.Event())
        self.assertEqual([123.0, 2.0, 14.0, None], [measured[path] for path in paths + [unknown]])
        self.assertEqual("2:03.0", audio_duration.format_duration(measured[paths[0]]))
        self.assertEqual("—", audio_duration.format_duration(None))
        for reverse, expected in ((False, [paths[1], paths[2], paths[0], unknown]),
                                  (True, [paths[0], paths[2], paths[1], unknown])):
            pages = [
                row for offset in (0, 2)
                for row in sorter_engine.list_indexed_assets(
                    library_root=self.temp_dir, sort_by="duration", sort_reverse=reverse,
                    include_durations=True, limit=2, offset=offset,
                )
            ]
            self.assertEqual(expected, [row["path"] for row in pages])

        with wave.open(paths[1], "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(10)
            handle.writeframes(b"\0\0" * 50)
        sorter_engine.index_asset(paths[1], self.temp_dir, "test", 1.0, [])
        self.assertNotIn(paths[1], audio_duration.cached_durations(paths))
        refreshed = audio_duration.scan_durations(paths, threading.Event())
        self.assertEqual(5.0, refreshed[paths[1]])

    def test_audio_length_check_can_stop_without_opening_more_files(self):
        event = threading.Event()
        event.set()
        with mock.patch.object(audio_duration, "_read_duration") as read:
            self.assertEqual({}, audio_duration.scan_durations(["missing.wav"], event))
        read.assert_not_called()

    def test_audio_length_is_not_cached_if_the_file_changes_during_the_read(self):
        path = os.path.join(self.temp_dir, "changed.wav")
        with open(path, "wb") as handle:
            handle.write(b"original")
        sorter_engine.index_asset(path, self.temp_dir, "test", 1.0, [])

        def change_during_read(_path):
            with open(path, "ab") as handle:
                handle.write(b"changed")
            return 5.0

        with mock.patch.object(audio_duration, "_read_duration", side_effect=change_during_read):
            results = audio_duration.scan_durations([path], threading.Event())
        self.assertIsNone(results[path])
        self.assertNotIn(path, audio_duration.cached_durations([path]))

    def test_mp3_length_uses_the_optional_audio_decoder(self):
        try:
            import soundfile
        except (ImportError, OSError):
            self.skipTest("SoundFile is not installed")
        if "MPEG_LAYER_III" not in soundfile.available_subtypes("MP3"):
            self.skipTest("MP3 encoding is unavailable")
        path = os.path.join(self.temp_dir, "loop.mp3")
        soundfile.write(path, [0.0] * 16000, 16000, format="MP3", subtype="MPEG_LAYER_III")
        sorter_engine.index_asset(path, self.temp_dir, "test", 1.0, [])
        result = audio_duration.scan_durations([path], threading.Event())
        self.assertAlmostEqual(1.0, result[path], delta=0.1)

    def test_saved_decisions_sort_before_pagination(self):
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                connection.executemany(
                    "INSERT INTO bloat_review_decisions VALUES (?, 1, 1, ?, 'today')",
                    [
                        (os.path.join(self.temp_dir, f"folder-{3 - index}", f"file-{index}.wav"),
                         "keep" if index % 2 else "never")
                        for index in range(4)
                    ],
                )
        finally:
            connection.close()
        for column in ("decision", "file", "path"):
            for reverse in (False, True):
                with self.subTest(column=column, reverse=reverse):
                    options = dict(sort_by=column, sort_reverse=reverse)
                    first = sorter_engine.list_saved_bloat_review_decisions(**options, limit=2)
                    second = sorter_engine.list_saved_bloat_review_decisions(**options, limit=2, offset=2)
                    self.assertTrue(first["truncated"])
                    self.assertFalse(second["truncated"])
                    rows = first["decisions"] + second["decisions"]
                    key = {
                        "decision": lambda row: "keep" if row["decision"] == "keep" else "don't suggest again",
                        "file": lambda row: os.path.basename(row["path"]).casefold(),
                        "path": lambda row: row["path"].casefold(),
                    }[column]
                    self.assertEqual(sorted(rows, key=key, reverse=reverse), rows)

    def test_selection_summary_chunks_and_rejects_missing_paths(self):
        connection = sorter_engine._asset_index_connection()
        paths = [os.path.join(self.temp_dir, f"sample_{index}.wav") for index in range(1101)]
        with connection:
            connection.executemany(
                "INSERT INTO assets VALUES (?, ?, 1, 0, ?, 'test', 1, '')",
                [(path, os.path.basename(path), self.temp_dir) for path in paths]
            )
            connection.executemany(
                "INSERT INTO asset_tags VALUES (?, ?, 1, ?)",
                [(path, "ableton:Sounds|Shared", "ableton") for path in paths]
                + [(path, "shared-local", "personal") for path in paths]
                + [(paths[0], "ableton:Character|Some", "ableton")]
            )
        connection.close()
        summary = sorter_engine.summarize_asset_selection(paths + paths[:1])
        self.assertEqual({"Sounds|Shared": 1101, "Character|Some": 1}, summary["live_counts"])
        self.assertNotIn("personal_counts", summary)
        with self.assertRaisesRegex(ValueError, "no longer indexed"):
            sorter_engine.summarize_asset_selection(paths + ["missing.wav"])
        connect = sorter_engine._asset_index_connection
        def limited_connection():
            connection = connect()
            connection.setlimit(sorter_engine.sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 600)
            return connection
        with mock.patch.object(sorter_engine, "_asset_index_connection", side_effect=limited_connection):
            connection = connect()
            with connection:
                connection.executemany(
                    "INSERT INTO asset_tags VALUES (?, 'favorite', 1, 'collection')",
                    [(path,) for path in paths]
                )
            connection.close()
            self.assertEqual(1101, sorter_engine.count_indexed_assets(self.temp_dir, favorites_only=True))
            connection = connect()
            with connection:
                connection.execute(
                    "DELETE FROM asset_tags WHERE tag = 'favorite' AND source = 'collection'"
                )
            connection.close()
            self.assertEqual(0, sorter_engine.count_indexed_assets(self.temp_dir, favorites_only=True))
            for remove in (False, True):
                with self.assertRaisesRegex(ValueError, "no longer indexed"):
                    sorter_engine.bulk_update_asset_tags(
                        paths + [os.path.join(self.temp_dir, "zzz-missing.wav")],
                        "favorite", remove=remove
                    )
            self.assertEqual(0, sorter_engine.count_indexed_assets(self.temp_dir, favorites_only=True))


if __name__ == "__main__":
    unittest.main()
