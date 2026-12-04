import os
import tempfile
import unittest
from unittest import mock

import ableton_tags
import sorter_engine


class DiscoveryFilterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name
        patcher = mock.patch.object(sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.root, "assets.db"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.paths = []
        for filename, local, live in (
            ("deep_kick.wav", ["category:Review"], ["Sounds|Bass", "Character|Warm"]),
            ("bright_kick.wav", ["category:Review"], ["Sounds|Bass"]),
            ("raw_kick.wav", ["category:Review"], []),
            ("loose_kick.wav", [], ["Character|Bright"]),
        ):
            path = os.path.join(self.root, "One-Shots", filename)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1, local)
            for tag in live:
                ableton_tags.prepare_edit([path], tag).commit()
            self.paths.append(path)
        sorter_engine.refresh_live_tag_cache(self.paths)
        sorter_engine.add_asset_tag(self.paths[0], "favorite")

    def assert_query(self, query, expected, **kwargs):
        arguments = dict(search_text=query, library_root=self.root, **kwargs)
        records = sorter_engine.list_indexed_assets(**arguments, limit=-1)
        paths = sorter_engine.list_indexed_assets(**arguments, limit=-1, paths_only=True)
        self.assertEqual(set(expected), {record["path"] for record in records})
        self.assertEqual(set(expected), set(paths))
        self.assertEqual(len(expected), sorter_engine.count_indexed_assets(**arguments))
        paged = [
            row["path"] for offset in range(len(expected))
            for row in sorter_engine.list_indexed_assets(**arguments, limit=1, offset=offset)
        ]
        self.assertEqual(paths, paged)
        facet_kwargs = {key: value for key, value in arguments.items() if key != "tag_filter"}
        if "tag_filter" not in arguments:
            expected_counts = {}
            for record in records:
                for tag in record["tags"]:
                    expected_counts[tag] = expected_counts.get(tag, 0) + 1
            self.assertEqual(expected_counts, dict(sorter_engine.list_indexed_tags(**facet_kwargs)))

    def test_manual_presence_and_missing_group_keep_counts_facets_and_paths_consistent(self):
        self.assert_query("live:none", self.paths[2:3])
        self.assert_query("live:tagged", [self.paths[0], self.paths[1], self.paths[3]])
        self.assert_query("missing-group:Character", self.paths[1:3])
        self.assert_query("missing-group:Sounds", self.paths[2:])
        self.assert_query("type:one-shot missing-group:Character tag:category:review", self.paths[1:3])
        self.assert_query("live:tagged missing-group:Character", self.paths[1:2])
        self.assert_query("live:none live:tagged", [])

    def test_search_is_case_insensitive_for_ascii_and_unicode(self):
        path = os.path.join(self.root, "One-Shots", "Straße_KICK.wav")
        with open(path, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(path, os.path.dirname(path), "ÉTUDE", 1, ["category:Äther"])
        ableton_tags.prepare_edit([path], "Éclat|Chaud").commit()
        ableton_tags.prepare_edit([path], "Straße|Hell").commit()
        sorter_engine.refresh_live_tag_cache([path])

        self.assert_query("KICK", self.paths + [path])
        for query in ("straße", "STRASSE", '"STRASSE_KICK"', "STRASSE kick",
                      "äther", "ÄTHER", "tag:category:äther", "ANYTAG:category:ÄTHER",
                      '"tag:ableton:éclat|chaud"', '"ANYTAG:ableton:ÉCLAT|CHAUD"',
                      "type:STRASSE", "reason:étude"):
            with self.subTest(query=query):
                self.assert_query(query, [path])
        self.assert_query("kick -STRASSE", self.paths)
        self.assert_query("-tag:category:äther", self.paths)
        self.assert_query("missing-group:ÉCLAT", self.paths)
        self.assert_query("missing-group:STRASSE", self.paths)
        self.assert_query("", [path], tag_filter="CATEGORY:äther")
        self.assert_query("", [path], tag_filter="ABLETON:éclat|chaud")

    def test_any_all_and_excluded_tags_compose_with_existing_filters(self):
        self.assert_query('"tag:ableton:Sounds|Bass" "tag:ableton:Character|Warm"', self.paths[:1])
        self.assert_query('"anytag:ableton:Sounds|Bass" anytag:favorite', self.paths[:2])
        self.assert_query('"anytag:ableton:Sounds|Bass" "anytag:ableton:Character|Bright"', [self.paths[0], self.paths[1], self.paths[3]])
        self.assert_query('anytag:category:review anytag:favorite -tag:favorite', self.paths[1:3])
        self.assert_query('anytag:category:review missing-group:Character', self.paths[1:3])
        self.assert_query('anytag:category:review', self.paths[:1], favorites_only=True)
        self.assert_query('live:none', self.paths[2:3], tag_filter="category:Review")

    def test_group_matching_is_case_insensitive_literal_and_source_specific(self):
        path = self.paths[2]
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute(
                "INSERT INTO asset_tags VALUES (?, 'Character|Local does not count', 1, 'personal')", (path,)
            )
        connection.close()
        ableton_tags.prepare_edit([path], "Char_acter|Special").commit()
        sorter_engine.refresh_live_tag_cache([path])
        self.assert_query("missing-group:CHARACTER", self.paths[1:3])
        self.assert_query("missing-group:Char_acter", [self.paths[0], self.paths[1], self.paths[3]])
        self.assert_query("missing-group:Char%", self.paths)
        self.assert_query("missing-group:Char", self.paths)

    def test_quoted_full_hierarchies_and_group_names(self):
        ableton_tags.prepare_edit(self.paths[:1], "Custom Group|Multi Word").commit()
        sorter_engine.refresh_live_tag_cache(self.paths[:1])
        self.assert_query('"anytag:ableton:Custom Group|Multi Word"', self.paths[:1])
        self.assert_query('"missing-group:Custom Group"', self.paths[1:])

    def test_external_removal_changes_discovery_after_cache_refresh(self):
        ableton_tags.prepare_edit(self.paths[:1], "Character|Warm", remove=True).commit()
        self.assert_query("missing-group:Character", self.paths[1:3])
        sorter_engine.refresh_live_tag_cache(self.paths[:1])
        self.assert_query("missing-group:Character", self.paths[:3])

    def test_reason_filter_matches_results_and_tag_facets(self):
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute(
                "UPDATE assets SET classification_reason = ? WHERE path = ?",
                ("filename_rule", self.paths[0]),
            )
        connection.close()
        self.assert_query("reason:filename_rule", self.paths[:1])
        self.assert_query("reason:filename_rule missing-group:Character", [])

    def test_collection_type_matches_consistently_with_other_filters(self):
        ableton_tags.prepare_edit(self.paths[:1], "Type|Loop").commit()
        sorter_engine.refresh_live_tag_cache(self.paths[:1])
        midi = os.path.join(self.root, "One-Shots", "notes.mid")
        named_midi = os.path.join(self.root, "One-Shots", "midi_sample.wav")
        for path in (midi, named_midi):
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1, ["category:Review"])

        self.assert_query("type:loop", self.paths[:1])
        self.assert_query("type:loop live:tagged", self.paths[:1])
        self.assert_query("type:loop", self.paths[:1], tag_filter="category:Review")
        self.assert_query("type:loop -type:loop", [])
        self.assert_query("type:midi", [midi])
        self.assert_query("type:midi live:none", [midi])
        self.assert_query("type:midi", [midi], tag_filter="category:Review")
        self.assert_query("-type:midi", self.paths + [named_midi])
        self.assert_query("bpm:midi", [named_midi])
        self.assert_query("type:midi bpm:midi", [])

    def test_excluded_structured_filters_match_results_and_tag_facets(self):
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute(
                "UPDATE assets SET classification_reason = ? WHERE path = ?",
                ("filename_rule", self.paths[0]),
            )
        connection.close()
        self.assert_query("-type:one-shot", [])
        self.assert_query("-bpm:deep", self.paths[1:])
        self.assert_query("-key:loose", self.paths[:3])
        self.assert_query("-key:warm", self.paths[1:])
        self.assert_query("-reason:test", self.paths[:1])
        self.assert_query("reason:filename_rule -bpm:deep", [])
        self.assert_query("type:one-shot -reason:test", self.paths[:1])
        self.assert_query("type:one-shot anytag:category:review -reason:test", self.paths[:1])

    def test_key_filter_is_musically_exact_across_filenames_and_live_key_tags(self):
        named = os.path.join(self.root, "Loops", "Pad F#m 120.wav")
        sample = os.path.join(self.root, "Loops", "Sample Ambience.wav")
        tagged = os.path.join(self.root, "Loops", "untitled.wav")
        for path in (named, sample, tagged):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1, [])
        for tag in ("Key|Gb", "Key|Minor"):
            ableton_tags.prepare_edit([tagged], tag).commit()
        sorter_engine.refresh_live_tag_cache([tagged])

        self.assertEqual("F#MIN", sorter_engine.filename_key_identity(named))
        self.assert_query("key:F#m", [named, tagged])
        self.assert_query('"key:F# minor"', [named, tagged])
        self.assert_query("key:Am", [])
        self.assert_query("key:F#maj", [])
        self.assert_query("-key:F#m", self.paths + [sample])

    def test_catalog_tags_match_searches_without_materializing_the_view(self):
        prefix = sorter_engine.LIVE_CATALOG_TAG_PREFIX
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.executemany(
                "INSERT INTO live_catalog_tags VALUES (?, ?)",
                ((self.paths[1], prefix + "Type|Loop"), (self.paths[2], prefix + "Mood|Zqxv")),
            )
            connection.executemany(
                "INSERT INTO live_catalog_provenance VALUES (?)", ((self.paths[1],), (self.paths[2],))
            )
            connection.execute("INSERT INTO live_hidden_tags VALUES (?, ?)", (self.paths[2], "Mood|Zqxv"))
        connection.close()

        self.assert_query("type:loop", self.paths[1:2])
        self.assert_query('"tag:ableton:Type|Loop"', self.paths[1:2])
        self.assert_query('"anytag:ableton:type|loop"', self.paths[1:2])
        self.assert_query('"-tag:ableton:Type|Loop"', [self.paths[0]] + self.paths[2:])
        self.assert_query("zqxv", [])

        statements = []
        original = sorter_engine._asset_index_connection

        def traced():
            traced_connection = original()
            traced_connection.set_trace_callback(statements.append)
            return traced_connection

        with mock.patch.object(sorter_engine, "_asset_index_connection", traced):
            sorter_engine.list_indexed_assets("type:loop kick", library_root=self.root)
        query = next(sql for sql in statements if "LIMIT" in sql and "ORDER BY" in sql)
        connection = original()
        try:
            plan = [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + query)]
        finally:
            connection.close()
        self.assertFalse([step for step in plan if "visible_asset_tags" in step and "CO-ROUTINE" in step], plan)

    def test_shared_live_tag_search_uses_visible_tags_and_excludes_conflicts(self):
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute(
                "INSERT INTO live_catalog_tags VALUES (?, ?)",
                (self.paths[0], sorter_engine.LIVE_CATALOG_TAG_PREFIX + "Type|One Shot"),
            )
            connection.execute(
                "INSERT INTO live_catalog_provenance VALUES (?)", (self.paths[0],)
            )
            connection.execute(
                "INSERT INTO live_hidden_tags VALUES (?, ?)",
                (self.paths[0], "Character|Warm"),
            )
        connection.close()

        query = sorter_engine.build_shared_live_tag_search(self.paths[0])

        self.assertIn('"relatedtag:ableton:Sounds|Bass"', query)
        self.assertIn('"relatedtag:ableton:Type|One Shot"', query)
        self.assertNotIn("Character|Warm", query)
        self.assert_query(query, self.paths[:2])

    def test_related_search_ignores_conflicting_tags_on_matching_sounds(self):
        query = sorter_engine.build_shared_live_tag_search(self.paths[1])
        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute(
                "INSERT INTO live_hidden_tags VALUES (?, ?)",
                (self.paths[0], "Sounds|Bass"),
            )
        connection.close()
        self.assert_query(query, self.paths[1:2])
        self.assert_query('"anytag:ableton:Sounds|Bass"', self.paths[:2])

    def test_related_search_matches_unicode_tag_case(self):
        ableton_tags.prepare_edit(self.paths[2:3], "Character|ÉNERGÉTIQUE").commit()
        ableton_tags.prepare_edit(self.paths[3:4], "Character|énergétique").commit()
        sorter_engine.refresh_live_tag_cache(self.paths[2:])
        query = sorter_engine.build_shared_live_tag_search(self.paths[2])
        self.assert_query(query, self.paths[2:])

    def test_related_search_excludes_example_before_paging_and_counting(self):
        query = sorter_engine.build_shared_live_tag_search(self.paths[1])
        example = os.path.join(os.path.dirname(self.paths[1]), ".", os.path.basename(self.paths[1]))
        options = dict(search_text=query, library_root=self.root, exclude_path=example)
        results = sorter_engine.list_indexed_assets(**options, limit=-1)
        paths = sorter_engine.list_indexed_assets(**options, paths_only=True, limit=-1)
        self.assertEqual(self.paths[:1], paths)
        self.assertEqual(paths, [row["path"] for row in results])
        self.assertEqual(1, sorter_engine.count_indexed_assets(**options))
        self.assertEqual(paths, sorter_engine.list_indexed_assets(**options, paths_only=True, limit=1))
        self.assertEqual([], sorter_engine.list_indexed_assets(**options, paths_only=True, limit=1, offset=1))
        self.assertEqual(
            {tag: 1 for tag in results[0]["tags"]},
            dict(sorter_engine.list_indexed_tags(**options)),
        )
        options.update(
            search_text=sorter_engine.build_shared_live_tag_search(self.paths[3]),
            exclude_path=self.paths[3],
        )
        self.assertEqual([], sorter_engine.list_indexed_assets(**options))
        self.assertEqual(0, sorter_engine.count_indexed_assets(**options))
        self.assertEqual([], sorter_engine.list_indexed_tags(**options))

    def test_excluded_example_is_respected_by_optimized_browser_queries(self):
        for search, tag, favorite in (
            ("", "", False), ("type:one-shot", "", False),
            ("type:one-shot", "category:Review", False),
            ("", "category:Review", False), ("", "", True),
        ):
            with self.subTest(search=search, tag=tag, favorite=favorite):
                options = dict(
                    library_root=self.root, search_text=search,
                    tag_filter=tag, favorites_only=favorite,
                )
                all_paths = sorter_engine.list_indexed_assets(**options, paths_only=True, limit=-1)
                self.assertIn(self.paths[0], all_paths)
                remaining = [path for path in all_paths if path != self.paths[0]]
                options["exclude_path"] = self.paths[0]
                self.assertEqual(remaining, sorter_engine.list_indexed_assets(**options, paths_only=True, limit=-1))
                self.assertEqual(len(remaining), sorter_engine.count_indexed_assets(**options))
                self.assertEqual(len(remaining), sorter_engine.list_indexed_assets(**options, count_only=True))

    def test_empty_excluded_path_is_rejected(self):
        for function in (
            sorter_engine.list_indexed_assets,
            sorter_engine.count_indexed_assets,
            sorter_engine.list_indexed_tags,
        ):
            with self.subTest(function=function.__name__), self.assertRaisesRegex(ValueError, "cannot be empty"):
                function(exclude_path="")

    def test_shared_live_tag_search_rejects_missing_unusable_or_ambiguous_evidence(self):
        with self.assertRaisesRegex(ValueError, "no longer indexed"):
            sorter_engine.build_shared_live_tag_search(os.path.join(self.root, "missing.wav"))
        with self.assertRaisesRegex(ValueError, "no usable Live tags"):
            sorter_engine.build_shared_live_tag_search(self.paths[2])

        connection = sorter_engine._asset_index_connection()
        with connection:
            connection.execute(
                "INSERT INTO asset_tags VALUES (?, ?, 1, 'ableton')",
                (self.paths[2], 'ableton:Sounds|A \"quoted\" tag'),
            )
        connection.close()
        with self.assertRaisesRegex(ValueError, "cannot be represented"):
            sorter_engine.build_shared_live_tag_search(self.paths[2])

    def test_malformed_discovery_filters_fail_explicitly_everywhere(self):
        for query in (
            "live:unknown", "-live:none", "anytag:", "missing-group:", "missing-group:Sounds|Bass",
            "relatedtag:", "-relatedtag:ableton:Sounds|Bass", "relatedtag:name:kick",
        ):
            for function in (
                lambda: sorter_engine.list_indexed_assets(query),
                lambda: sorter_engine.count_indexed_assets(search_text=query),
                lambda: sorter_engine.list_indexed_tags(search_text=query),
            ):
                with self.subTest(query=query), self.assertRaises(ValueError):
                    function()
