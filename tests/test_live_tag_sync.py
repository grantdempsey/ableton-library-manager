import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import xml.etree.ElementTree as ET

import ableton_tags
import live_catalog
import live_tag_sync
import sorter_engine


class LiveTagSyncTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name
        patcher = mock.patch.object(sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.root, "assets.db"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sample = os.path.join(self.root, "library", "sample.wav")
        os.makedirs(os.path.dirname(self.sample))
        with open(self.sample, "wb") as handle:
            handle.write(b"audio")
        self.library = os.path.dirname(self.sample)
        ableton_tags.prepare_collection_edit(
            [self.sample], ableton_tags.RED_COLLECTION_ID,
        ).commit()
        sorter_engine.index_asset(self.sample, self.library, "test", 1, ["favorite"])

    def settle(self, baseline=None):
        state, snapshot = live_tag_sync.poll_live_metadata(self.library, baseline)
        self.assertEqual("pending", state)
        state, refreshed = live_tag_sync.poll_live_metadata(self.library, baseline, snapshot)
        self.assertEqual("refreshed", state)
        self.assertEqual(snapshot, refreshed)
        return refreshed

    def test_catalog_tags_are_browsable_but_not_manual_or_routing_tags(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        tagged = live_catalog.CatalogSample(
            self.sample, (), ("Character|Warm",), (), additional=("Character|Warm",)
        )
        outside = live_catalog.CatalogSample(
            os.path.join(self.root, "outside", "sample.wav"), (), ("Sounds|Wrong",), ()
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(tagged, outside)):
            self.assertEqual(1, sorter_engine.refresh_live_catalog_tags(self.library, database))
        tag = ableton_tags.CACHE_PREFIX + "Character|Warm"
        self.assertIn((tag, 1), sorter_engine.list_indexed_tags(self.library))
        self.assertEqual(
            [self.sample],
            sorter_engine.list_indexed_assets(library_root=self.library, tag_filter=tag, paths_only=True),
        )
        self.assertEqual(
            [self.sample],
            sorter_engine.list_indexed_assets(library_root=self.library, search_text="warm live:none", paths_only=True),
        )
        self.assertEqual({"Character|Warm": 1}, sorter_engine.summarize_asset_selection([self.sample])["live_counts"])
        self.assertEqual({}, sorter_engine.summarize_asset_selection([self.sample])["manual_live_counts"])
        self.assertEqual([], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        self.assertNotIn(tag, sorter_engine.get_asset_tags(self.sample))
        self.assertIn("favorite", sorter_engine.get_asset_tags(self.sample))
        connection = sorter_engine._asset_index_connection()
        try:
            self.assertEqual([], connection.execute(
                "SELECT tag FROM main.visible_asset_tags WHERE tag = ?", (tag,)
            ).fetchall())
        finally:
            connection.close()
        self.assertEqual(b"fixture", database.read_bytes())
        ableton_tags.prepare_edit([self.sample], "Character|Warm").commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        self.assertEqual(1, dict(sorter_engine.list_indexed_tags(self.library))[tag])
        self.assertEqual({"Character|Warm": 1}, sorter_engine.summarize_asset_selection([self.sample])["live_counts"])
        self.assertEqual(
            {"Character|Warm": 1}, sorter_engine.summarize_asset_selection([self.sample])["manual_live_counts"]
        )
        self.assertIn(tag, sorter_engine.get_asset_tags(self.sample))

    def test_selection_counts_manual_and_catalog_tags_separately(self):
        second = os.path.join(self.library, "second.wav")
        Path(second).write_bytes(b"audio")
        sorter_engine.index_asset(second, self.library, "test", 1, [])
        ableton_tags.prepare_edit([self.sample], "Character|Warm").commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        samples = tuple(
            live_catalog.CatalogSample(path, (), ("Character|Warm",), ())
            for path in (self.sample, second)
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=samples):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        summary = sorter_engine.summarize_asset_selection([self.sample, second])
        self.assertEqual({"Character|Warm": 2}, summary["live_counts"])
        self.assertEqual({"Character|Warm": 1}, summary["manual_live_counts"])

    def test_catalog_nonmanual_evidence_retains_automatic_overlap(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        ableton_tags.prepare_edit([self.sample], "Character|Warm").commit()
        ableton_tags.prepare_edit([self.sample], "Sounds|Lead").commit()
        ableton_tags.prepare_edit([self.sample], "Sounds|Woodwind").commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        sample = live_catalog.CatalogSample(
            self.sample, ("Sounds|Lead", "Sounds|Woodwind"),
            ("Character|Warm", "Type|One Shot"), (),
            metadata_details=("IKey: Sounds|Woodwind",)
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        self.assertEqual(
            {self.sample: {"Character|Warm", "Sounds|Woodwind", "Type|One Shot"}},
            sorter_engine.catalog_nonmanual_tags([self.sample]),
        )
        self.assertEqual(
            {self.sample: {"Sounds|Woodwind"}},
            sorter_engine.catalog_inherited_tags([self.sample]),
        )

    def test_hidden_decision_does_not_hide_inherited_catalog_tag(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        tag = "Sounds|Woodwind"
        ableton_tags.TagEdit({}, hidden_assignments={self.sample: {tag}}).commit()
        sample = live_catalog.CatalogSample(
            self.sample, (tag,), (), (), additional=(tag,),
            metadata_details=(f"IKey: {tag}", f"HKey: {tag}"),
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        self.assertEqual({tag: 1}, sorter_engine.summarize_asset_selection([self.sample])["live_counts"])
        self.assertEqual({self.sample: {tag}}, sorter_engine.catalog_inherited_tags([self.sample]))

    def test_old_catalog_without_provenance_requires_refresh_for_overlap(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        ableton_tags.prepare_edit([self.sample], "Character|Warm").commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        sample = live_catalog.CatalogSample(self.sample, (), ("Character|Warm",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
            connection = sorter_engine._asset_index_connection()
            try:
                connection.execute("DELETE FROM live_catalog_provenance")
                connection.execute("DELETE FROM live_catalog_derived_tags")
                connection.commit()
            finally:
                connection.close()
            with self.assertRaisesRegex(ValueError, "Reload tags from Live"):
                sorter_engine.catalog_nonmanual_tags([self.sample])
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        self.assertEqual(
            {self.sample: {"Character|Warm"}},
            sorter_engine.catalog_nonmanual_tags([self.sample]),
        )

    def test_catalog_refresh_respects_live_hidden_automatic_tags(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        root = ableton_tags._new_document()
        bag = root.find(".//ablFR:items/rdf:Bag", ableton_tags.NAMESPACES)
        item = ET.SubElement(bag, f"{{{ableton_tags.NAMESPACES['rdf']}}}li")
        ET.SubElement(item, f"{{{ableton_tags.NAMESPACES['ablFR']}}}filePath").text = "sample.wav"
        hidden = ET.SubElement(item, f"{{{ableton_tags.NAMESPACES['ablFR']}}}hideKeywords")
        hidden_bag = ET.SubElement(hidden, f"{{{ableton_tags.NAMESPACES['rdf']}}}Bag")
        ET.SubElement(hidden_bag, f"{{{ableton_tags.NAMESPACES['rdf']}}}li").text = "Sounds|Old"
        info = Path(self.library, "Ableton Folder Info")
        info.mkdir(exist_ok=True)
        ET.ElementTree(root).write(info / "hidden.xmp", encoding="utf-8")
        sample = live_catalog.CatalogSample(
            self.sample, (), ("Type|One Shot",), (),
            additional=("Sounds|Old", "Type|One Shot"),
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        tags = dict(sorter_engine.list_indexed_tags(self.library))
        self.assertIn(ableton_tags.CACHE_PREFIX + "Type|One Shot", tags)
        self.assertNotIn(ableton_tags.CACHE_PREFIX + "Sounds|Old", tags)
        self.assertEqual([], sorter_engine.list_indexed_assets(
            library_root=self.library, tag_filter=ableton_tags.CACHE_PREFIX + "Sounds|Old",
            paths_only=True,
        ))

    def test_sidecar_refresh_updates_hidden_catalog_tags_without_losing_snapshot(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        sample = live_catalog.CatalogSample(self.sample, (), ("Type|One Shot",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        tag = ableton_tags.CACHE_PREFIX + "Type|One Shot"
        self.assertIn((tag, 1), sorter_engine.list_indexed_tags(self.library))

        ableton_tags.TagEdit({}, hidden_assignments={self.sample: {"Type|One Shot"}}).commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        self.assertNotIn((tag, 1), sorter_engine.list_indexed_tags(self.library))

        ableton_tags.TagEdit({}, hidden_assignments={self.sample: set()}).commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        self.assertIn((tag, 1), sorter_engine.list_indexed_tags(self.library))

        ableton_tags.TagEdit({}, hidden_assignments={self.sample: {"Type|One Shot"}}).commit()
        sorter_engine.index_existing_library(self.library)
        self.assertNotIn((tag, 1), sorter_engine.list_indexed_tags(self.library))

    def test_monitor_updates_hidden_tags_without_refreshing_the_catalog(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        ableton_tags.TagEdit({}, hidden_assignments={self.sample: {"Type|One Shot"}}).commit()
        sample = live_catalog.CatalogSample(
            self.sample, (), (), (), additional=("Type|One Shot",)
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        tag = ableton_tags.CACHE_PREFIX + "Type|One Shot"
        baseline = self.settle()
        self.assertNotIn((tag, 1), sorter_engine.list_indexed_tags(self.library))
        ableton_tags.TagEdit({}, hidden_assignments={self.sample: set()}).commit()
        self.settle(baseline)
        self.assertIn((tag, 1), sorter_engine.list_indexed_tags(self.library))

    def test_hidden_overlay_does_not_guess_precedence_over_manual_assignments(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        ableton_tags.prepare_edit([self.sample], "Sounds|Lead").commit()
        ableton_tags.TagEdit({}, hidden_assignments={self.sample: {"Sounds|Lead"}}).commit()
        sorter_engine.refresh_live_tag_cache([self.sample])
        sample = live_catalog.CatalogSample(self.sample, (), (), (), additional=("Sounds|Lead",))
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        self.assertIn(
            (ableton_tags.CACHE_PREFIX + "Sounds|Lead", 1),
            sorter_engine.list_indexed_tags(self.library),
        )

    def test_catalog_failure_and_cancel_preserve_previous_snapshot(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        old = live_catalog.CatalogSample(self.sample, (), ("Character|Old",), ())
        new = live_catalog.CatalogSample(self.sample, (), ("Character|New",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(old,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        calls = 0
        def cancel_during_write():
            nonlocal calls
            calls += 1
            return calls >= 7
        with mock.patch.object(live_catalog, "read_catalog", return_value=(new,)):
            with self.assertRaises(live_catalog.CatalogCancelled):
                sorter_engine.refresh_live_catalog_tags(self.library, database, cancel=cancel_during_write)
        with mock.patch.object(live_catalog, "read_catalog", side_effect=ValueError("broken")):
            with self.assertRaisesRegex(ValueError, "broken"):
                sorter_engine.refresh_live_catalog_tags(self.library, database)
        with mock.patch.object(live_catalog, "read_catalog", return_value=(live_catalog.CatalogSample(
            os.path.join(self.root, "elsewhere.wav"), (), (), ()
        ),)):
            with self.assertRaisesRegex(ValueError, "No indexed sounds matched"):
                sorter_engine.refresh_live_catalog_tags(self.library, database)
        tags = dict(sorter_engine.list_indexed_tags(self.library))
        self.assertIn(ableton_tags.CACHE_PREFIX + "Character|Old", tags)
        self.assertNotIn(ableton_tags.CACHE_PREFIX + "Character|New", tags)

    def test_malformed_hidden_tags_preserve_catalog_snapshot(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        old = live_catalog.CatalogSample(self.sample, (), ("Character|Old",), ())
        new = live_catalog.CatalogSample(self.sample, (), ("Character|New",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(old,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)

        root = ableton_tags._new_document()
        bag = root.find(".//ablFR:items/rdf:Bag", ableton_tags.NAMESPACES)
        item = ET.SubElement(bag, f"{{{ableton_tags.NAMESPACES['rdf']}}}li")
        ET.SubElement(item, f"{{{ableton_tags.NAMESPACES['ablFR']}}}filePath").text = "sample.wav"
        ET.SubElement(item, f"{{{ableton_tags.NAMESPACES['ablFR']}}}hideKeywords")
        info = Path(self.library, "Ableton Folder Info")
        info.mkdir(exist_ok=True)
        ET.ElementTree(root).write(info / "invalid-hidden.xmp", encoding="utf-8")

        with mock.patch.object(live_catalog, "read_catalog", return_value=(new,)):
            with self.assertRaisesRegex(ValueError, "Unsupported Ableton keyword structure"):
                sorter_engine.refresh_live_catalog_tags(self.library, database)
        tags = dict(sorter_engine.list_indexed_tags(self.library))
        self.assertIn(ableton_tags.CACHE_PREFIX + "Character|Old", tags)
        self.assertNotIn(ableton_tags.CACHE_PREFIX + "Character|New", tags)

    def test_catalog_refresh_rejects_sidecar_change_during_read(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        old = live_catalog.CatalogSample(self.sample, (), ("Character|Old",), ())
        new = live_catalog.CatalogSample(self.sample, (), ("Character|New",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(old,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        read_metadata = ableton_tags.read_sample_metadata

        def concurrent_edit(paths):
            result = read_metadata(paths)
            ableton_tags.prepare_edit([self.sample], "Character|Concurrent").commit()
            return result

        with mock.patch.object(live_catalog, "read_catalog", return_value=(new,)), mock.patch.object(
            ableton_tags, "read_sample_metadata", side_effect=concurrent_edit
        ):
            with self.assertRaisesRegex(ValueError, "metadata changed"):
                sorter_engine.refresh_live_catalog_tags(self.library, database)
        tags = dict(sorter_engine.list_indexed_tags(self.library))
        self.assertIn(ableton_tags.CACHE_PREFIX + "Character|Old", tags)
        self.assertNotIn(ableton_tags.CACHE_PREFIX + "Character|New", tags)

    def test_live_folder_tags_do_not_break_refresh_or_become_manual_assignments(self):
        nested = Path(self.library, "Folder", "nested.wav")
        nested.parent.mkdir()
        nested.write_bytes(b"audio")
        sorter_engine.index_asset(str(nested), self.library, "test", 1, [])
        info = nested.parent / "Ableton Folder Info"
        info.mkdir()
        root = ET.Element("{adobe:ns:meta/}xmpmeta")
        description = ET.SubElement(
            ET.SubElement(root, f"{{{ableton_tags.NAMESPACES['rdf']}}}RDF"),
            f"{{{ableton_tags.NAMESPACES['rdf']}}}Description",
        )
        ET.SubElement(description, f"{{{ableton_tags.NAMESPACES['ablFR']}}}resource").text = "folder"
        keywords = ET.SubElement(description, f"{{{ableton_tags.NAMESPACES['ablFR']}}}keywords")
        bag = ET.SubElement(keywords, f"{{{ableton_tags.NAMESPACES['rdf']}}}Bag")
        ET.SubElement(bag, f"{{{ableton_tags.NAMESPACES['rdf']}}}li").text = "Sounds|Woodwind|Synth Woodwind"
        sidecar = info / "folder.xmp"
        ET.ElementTree(root).write(sidecar, encoding="utf-8")

        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        sample = live_catalog.CatalogSample(
            str(nested), ("Sounds|Woodwind|Synth Woodwind",), ("Type|One Shot",), (),
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            self.assertEqual(1, sorter_engine.refresh_live_catalog_tags(self.library, database))
        tag = ableton_tags.CACHE_PREFIX + "Sounds|Woodwind|Synth Woodwind"
        self.assertIn((tag, 1), sorter_engine.list_indexed_tags(self.library))
        self.assertEqual([], ableton_tags.sample_tags(str(nested)))
        ableton_tags.prepare_edit([str(nested)], "Type|Loop").commit()
        self.assertEqual(["Type|Loop"], ableton_tags.sample_tags(str(nested)))
        self.settle()
        self.assertEqual(["Type|Loop"], sorter_engine.get_indexed_asset(str(nested))["ableton_tags"])
        self.assertIn("favorite", sorter_engine.get_asset_tags(self.sample))
        self.assertIn((tag, 1), sorter_engine.list_indexed_tags(self.library))
        self.assertEqual(
            "Sounds|Woodwind|Synth Woodwind",
            ET.parse(sidecar).findtext(".//ablFR:keywords/rdf:Bag/rdf:li", namespaces=ableton_tags.NAMESPACES),
        )

    def test_invalid_folder_keyword_bag_preserves_catalog_snapshot(self):
        database = Path(self.root, "Live-files-test.db")
        database.write_bytes(b"fixture")
        sample = live_catalog.CatalogSample(self.sample, (), ("Character|Old",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.library, database)
        root = ET.Element("{adobe:ns:meta/}xmpmeta")
        description = ET.SubElement(
            ET.SubElement(root, f"{{{ableton_tags.NAMESPACES['rdf']}}}RDF"),
            f"{{{ableton_tags.NAMESPACES['rdf']}}}Description",
        )
        ET.SubElement(description, f"{{{ableton_tags.NAMESPACES['ablFR']}}}resource").text = "folder"
        ET.SubElement(description, f"{{{ableton_tags.NAMESPACES['ablFR']}}}keywords")
        info = Path(self.library, "Ableton Folder Info")
        ET.ElementTree(root).write(info / "invalid-folder.xmp", encoding="utf-8")
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            with self.assertRaisesRegex(ValueError, "Unsupported Ableton keyword structure"):
                sorter_engine.refresh_live_catalog_tags(self.library, database)
        self.assertIn(
            (ableton_tags.CACHE_PREFIX + "Character|Old", 1),
            sorter_engine.list_indexed_tags(self.library),
        )

    def test_initial_sync_then_external_rename_removal_and_deleted_sidecars(self):
        ableton_tags.prepare_edit([self.sample], "Character|Old").commit()
        baseline = self.settle()
        self.assertEqual(["Character|Old"], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        self.assertEqual(("checked", baseline), live_tag_sync.poll_live_metadata(self.library, baseline))
        ableton_tags.prepare_edit([self.sample], "Character|Old", replacement="Sounds|New").commit()
        baseline = self.settle(baseline)
        self.assertEqual(["Sounds|New"], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        for sidecar in Path(self.library, "Ableton Folder Info").glob("*.xmp"):
            sidecar.unlink()
        self.settle(baseline)
        self.assertEqual([], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        self.assertNotIn("favorite", sorter_engine.get_asset_tags(self.sample))

    def test_external_collection_changes_refresh_favorites_and_other_collections(self):
        with mock.patch.object(ableton_tags, "read_live_collection_labels", return_value={1: "Favorites", 2: "Orange"}):
            baseline = self.settle()
            self.assertIn("favorite", sorter_engine.get_asset_tags(self.sample))
            ableton_tags.prepare_collection_edit([self.sample], 2).commit()
            baseline = self.settle(baseline)
            self.assertIn("favorite", sorter_engine.get_asset_tags(self.sample))
            self.assertIn("collection:Orange", sorter_engine.get_asset_tags(self.sample))
            ableton_tags.prepare_collection_edit([self.sample], 1, remove=True).commit()
            self.settle(baseline)
            self.assertNotIn("favorite", sorter_engine.get_asset_tags(self.sample))
            self.assertIn("collection:Orange", sorter_engine.get_asset_tags(self.sample))

    def test_malformed_metadata_keeps_existing_cache_and_recovers(self):
        ableton_tags.prepare_edit([self.sample], "Sounds|Keep").commit()
        baseline = self.settle()
        sidecar = next(Path(self.library, "Ableton Folder Info").glob("*.xmp"))
        original = sidecar.read_bytes()
        sidecar.write_bytes(b"<broken")
        state, candidate = live_tag_sync.poll_live_metadata(self.library, baseline)
        self.assertEqual("pending", state)
        with self.assertRaisesRegex(ValueError, "Invalid"):
            live_tag_sync.poll_live_metadata(self.library, baseline, candidate)
        self.assertEqual(["Sounds|Keep"], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        sidecar.write_bytes(original)
        self.assertEqual(("checked", baseline), live_tag_sync.poll_live_metadata(self.library, baseline))

    def test_read_only_probe_does_not_change_audio_or_sidecars(self):
        ableton_tags.prepare_edit([self.sample], "Sounds|Keep").commit()
        sidecar = next(Path(self.library, "Ableton Folder Info").glob("*.xmp"))
        before = sidecar.read_bytes()
        with mock.patch.object(ableton_tags.TagEdit, "commit") as writer:
            self.settle()
        writer.assert_not_called()
        self.assertEqual(before, sidecar.read_bytes())
        self.assertEqual(b"audio", Path(self.sample).read_bytes())

    def test_continuing_changes_reset_candidate_and_commit_conflicts_roll_back(self):
        ableton_tags.prepare_edit([self.sample], "Sounds|Original").commit()
        baseline = self.settle()
        ableton_tags.prepare_edit([self.sample], "Sounds|Later").commit()
        _state, first = live_tag_sync.poll_live_metadata(self.library, baseline)
        ableton_tags.prepare_edit([self.sample], "Character|Newest").commit()
        state, candidate = live_tag_sync.poll_live_metadata(self.library, baseline, first)
        self.assertEqual("pending", state)
        self.assertNotEqual(first, candidate)
        fingerprint = live_tag_sync._fingerprint
        calls = 0
        def changed_before_commit(paths, folders):
            nonlocal calls
            calls += 1
            if calls == 3:
                return ("concurrent change",)
            return fingerprint(paths, folders)
        with mock.patch.object(live_tag_sync, "_fingerprint", side_effect=changed_before_commit):
            with self.assertRaisesRegex(ValueError, "before cache commit"):
                live_tag_sync.poll_live_metadata(self.library, baseline, candidate)
        self.assertEqual(["Sounds|Original"], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        self.settle(baseline)
        self.assertEqual(
            ["Character|Newest", "Sounds|Later", "Sounds|Original"],
            sorter_engine.get_indexed_asset(self.sample)["ableton_tags"]
        )

    def test_unavailable_library_fails_instead_of_clearing_cached_rows(self):
        with self.assertRaises(NotADirectoryError):
            live_tag_sync.poll_live_metadata(os.path.join(self.root, "missing"))
        self.assertIn("favorite", sorter_engine.get_asset_tags(self.sample))

    def test_scope_keeps_all_nested_and_ancestor_folders_with_shared_parents(self):
        root = Path(self.library)
        paths = (
            str(root / "pack" / "deep" / "a.wav"),
            str(root / "pack" / "deep" / "b.wav"),
            str(root / "other" / "c.wav"),
            str(root / "root.wav"),
        )
        connection = mock.Mock()
        connection.execute.return_value = [(path,) for path in paths]
        indexed, folders = live_tag_sync._scope(connection, self.library)
        expected = {root, *root.parents, root / "pack", root / "pack" / "deep", root / "other"}
        self.assertEqual(paths, indexed)
        self.assertEqual(tuple(sorted(expected)), folders)

    def test_root_scope_and_ancestor_sidecars_are_read_without_touching_outside_cache(self):
        outside = os.path.join(self.root, "outside.wav")
        with open(outside, "wb") as handle:
            handle.write(b"audio")
        sorter_engine.index_asset(outside, self.root, "test", 1, [])
        plan = ableton_tags.TagEdit({
            self.sample: ["Character|Inside"], outside: ["Sounds|Outside"]
        })
        plan.commit()
        inside_sidecar = next(Path(self.library, "Ableton Folder Info").glob("*.xmp"))
        tree = ableton_tags.ET.parse(inside_sidecar)
        node = tree.getroot().find(".//ablFR:filePath", ableton_tags.NAMESPACES)
        node.text = "library/sample.wav"
        tree.write(Path(self.root, "Ableton Folder Info", inside_sidecar.name), encoding="utf-8")
        inside_sidecar.unlink()
        sorter_engine.refresh_live_tag_cache([outside])
        ableton_tags.prepare_edit([outside], "Sounds|New external").commit()
        self.settle()
        self.assertEqual(["Character|Inside"], sorter_engine.get_indexed_asset(self.sample)["ableton_tags"])
        self.assertEqual(["Sounds|Outside"], sorter_engine.get_indexed_asset(outside)["ableton_tags"])
        self.assertEqual([], ableton_tags.sample_tags(os.path.join(self.library, "not-indexed.wav")))
