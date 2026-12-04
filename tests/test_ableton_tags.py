import errno
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import ableton_tags
import sorter_engine


READ_LIVE_COLLECTION_LABELS = ableton_tags.read_live_collection_labels
RDF = ableton_tags.NAMESPACES["rdf"]
LIVE = ableton_tags.NAMESPACES["ablFR"]


class AbletonTagTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name
        patcher = mock.patch.object(
            sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.root, "assets.db")
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def sample(self, relative):
        path = os.path.join(self.root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"unchanged audio")
        return path

    def test_transfer_path_check_rejects_links_and_surfaces_access_errors(self):
        target = Path(self.root) / "folder"
        target.mkdir()
        missing = target / "new.wav"
        ableton_tags._check_transfer_path(missing)
        original_lstat = Path.lstat

        def link_or_stat(path):
            if path == target:
                return SimpleNamespace(st_mode=stat.S_IFLNK, st_reparse_tag=0)
            return original_lstat(path)

        with mock.patch.object(Path, "lstat", autospec=True, side_effect=link_or_stat):
            with self.assertRaisesRegex(ValueError, "Linked transfer"):
                ableton_tags._check_transfer_path(missing)
        if os.name == "nt":
            def junction_or_stat(path):
                if path == target:
                    return SimpleNamespace(st_mode=stat.S_IFDIR,
                                           st_reparse_tag=stat.IO_REPARSE_TAG_MOUNT_POINT)
                return original_lstat(path)

            with mock.patch.object(Path, "lstat", autospec=True, side_effect=junction_or_stat):
                with self.assertRaisesRegex(ValueError, "Linked transfer"):
                    ableton_tags._check_transfer_path(missing)
        with mock.patch.object(Path, "lstat", autospec=True, side_effect=PermissionError("Access denied")):
            with self.assertRaisesRegex(PermissionError, "Access denied"):
                ableton_tags._check_transfer_path(missing)

    def sidecar(self, assignments, folder=None, name="test.xmp", collections=None):
        folder = folder or self.root
        info = os.path.join(folder, "Ableton Folder Info")
        os.makedirs(info, exist_ok=True)
        root = ET.Element("{adobe:ns:meta/}xmpmeta")
        description = ET.SubElement(ET.SubElement(root, f"{{{RDF}}}RDF"), f"{{{RDF}}}Description")
        bag = ET.SubElement(ET.SubElement(description, f"{{{LIVE}}}items"), f"{{{RDF}}}Bag")
        for filename, tags in assignments:
            item = ET.SubElement(bag, f"{{{RDF}}}li", {f"{{{RDF}}}parseType": "Resource"})
            ET.SubElement(item, f"{{{LIVE}}}filePath").text = filename
            keywords = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}keywords"), f"{{{RDF}}}Bag")
            for tag in tags:
                ET.SubElement(keywords, f"{{{RDF}}}li").text = tag
            for collection_id in (collections or {}).get(filename, ()):
                colors = item.find(f"{{{LIVE}}}colors")
                if colors is None:
                    colors = ET.SubElement(item, f"{{{LIVE}}}colors")
                    ET.SubElement(colors, f"{{{RDF}}}Bag")
                ET.SubElement(colors.find(f"{{{RDF}}}Bag"), f"{{{RDF}}}li").text = str(collection_id)
        ET.SubElement(description, "{http://ns.adobe.com/xap/1.0/}CreatorTool").text = "Ableton Index 12.4.7"
        path = os.path.join(info, name)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
        return path

    def test_exact_paths_hierarchy_case_and_unicode_are_preserved(self):
        first = self.sample(os.path.join("A", "Same C#.wav"))
        second = self.sample(os.path.join("B", "Same C#.wav"))
        tags = ["Sounds|Bass|Synth Bass", "Character|Énergie & Warm"]
        sidecar = self.sidecar([("A/Same C#.wav", tags), ("B/Same C#.wav", ["Sounds|Other"])])
        with open(sidecar, "rb") as handle:
            original = handle.read()
        with mock.patch.object(ableton_tags, "read_live_collection_labels", return_value={}):
            sorter_engine.index_existing_library(self.root)
        self.assertEqual(sorted(tags), sorter_engine.get_indexed_asset(first)["ableton_tags"])
        self.assertEqual(["Sounds|Other"], sorter_engine.get_indexed_asset(second)["ableton_tags"])
        self.assertNotIn("personal_tags", sorter_engine.get_indexed_asset(first))
        self.assertEqual(1, sorter_engine.count_indexed_assets(
            self.root, tag_filter="ableton:Sounds|Bass|Synth Bass"
        ))
        with open(sidecar, "rb") as handle:
            self.assertEqual(original, handle.read())
        with open(first, "rb") as handle:
            self.assertEqual(b"unchanged audio", handle.read())

    def test_rename_removal_and_deleted_sidecars_do_not_resurrect_tags(self):
        sample = self.sample("test.wav")
        sidecar = self.sidecar([("test.wav", ["Sounds|Old", "Character|Keep"])])
        sorter_engine.index_existing_library(self.root)
        sorter_engine.add_asset_tag(sample, "favorite")
        self.sidecar(
            [("test.wav", ["Sounds|Renamed", "Character|Keep"])],
            collections={"test.wav": [ableton_tags.RED_COLLECTION_ID]},
        )
        sorter_engine.index_existing_library(self.root)
        self.assertEqual(
            ["Character|Keep", "Sounds|Renamed"],
            sorter_engine.get_indexed_asset(sample)["ableton_tags"]
        )
        self.sidecar(
            [("test.wav", [])],
            collections={"test.wav": [ableton_tags.RED_COLLECTION_ID]},
        )
        sorter_engine.index_existing_library(self.root)
        self.assertEqual([], sorter_engine.get_indexed_asset(sample)["ableton_tags"])
        self.assertIn("favorite", sorter_engine.get_asset_tags(sample))
        self.sidecar(
            [("test.wav", ["Sounds|Again"])],
            collections={"test.wav": [ableton_tags.RED_COLLECTION_ID]},
        )
        sorter_engine.index_existing_library(self.root)
        os.remove(sidecar)
        sorter_engine.index_existing_library(self.root)
        self.assertEqual([], sorter_engine.get_indexed_asset(sample)["ableton_tags"])
        self.assertNotIn("favorite", sorter_engine.get_asset_tags(sample))

    def test_scan_subroot_reads_and_reconciles_ancestor_sidecar_assignments(self):
        sample = self.sample(os.path.join("library", "sample.wav"))
        self.sidecar([("library/sample.wav", ["Character|Ancestor"])])
        sorter_engine.index_existing_library(os.path.dirname(sample))
        self.assertEqual(["Character|Ancestor"], sorter_engine.get_indexed_asset(sample)["ableton_tags"])
        self.sidecar([("library/sample.wav", ["Sounds|Renamed"])])
        sorter_engine.index_existing_library(os.path.dirname(sample))
        self.assertEqual(["Sounds|Renamed"], sorter_engine.get_indexed_asset(sample)["ableton_tags"])
        self.sidecar([("library/sample.wav", [])])
        sorter_engine.index_existing_library(os.path.dirname(sample))
        self.assertEqual([], sorter_engine.get_indexed_asset(sample)["ableton_tags"])

    def test_reads_live_collection_membership_without_changing_live_tags(self):
        favorite = self.sample("Favorites.wav")
        other = self.sample("Other.wav")
        sidecar = self.sidecar(
            [("Favorites.wav", ["Sounds|Bass"]), ("Other.wav", ["Sounds|Keys"])],
            collections={"Favorites.wav": [ableton_tags.RED_COLLECTION_ID], "Other.wav": [2]},
        )
        with open(sidecar, "rb") as handle:
            original = handle.read()

        assignments = ableton_tags.read_sample_collection_ids([favorite, other])
        self.assertEqual(
            [ableton_tags.RED_COLLECTION_ID],
            assignments[os.path.normcase(os.path.abspath(favorite))],
        )
        self.assertEqual([2], assignments[os.path.normcase(os.path.abspath(other))])

        with mock.patch.object(ableton_tags, "read_live_collection_labels", return_value={}):
            sorter_engine.index_existing_library(self.root)
        self.assertEqual(["Sounds|Bass"], sorter_engine.get_indexed_asset(favorite)["ableton_tags"])
        self.assertEqual(["Sounds|Keys"], sorter_engine.get_indexed_asset(other)["ableton_tags"])
        self.assertIn("favorite", sorter_engine.get_asset_tags(favorite))
        self.assertEqual(
            ["Collection 1"], sorter_engine.get_indexed_asset(favorite)["collection_tags"]
        )
        self.assertEqual(
            ["Collection 2"], sorter_engine.get_indexed_asset(other)["collection_tags"]
        )
        with open(sidecar, "rb") as handle:
            self.assertEqual(original, handle.read())

    def test_collection_labels_parse_from_live_library_config(self):
        config_path = os.path.join(self.root, "Library.cfg")
        root = ET.Element("Ableton")
        ET.SubElement(
            root, "LabelInfo", Uri="color:colors=1", DisplayName="Favorites"
        )
        ET.SubElement(
            root, "LabelInfo", Uri="color:colors=2", DisplayName="Drums"
        )
        ET.ElementTree(root).write(config_path, encoding="utf-8")

        self.assertEqual(
            {1: "Favorites", 2: "Drums"},
            READ_LIVE_COLLECTION_LABELS(config_path),
        )

    def test_favorite_actions_sync_with_live_red_collection(self):
        sample = self.sample("Favorite.wav")
        self.sidecar(
            [("Favorite.wav", ["Sounds|Bass"])],
            collections={"Favorite.wav": [2]},
        )
        with mock.patch.object(
            ableton_tags, "read_live_collection_labels",
            return_value={1: "Favorites", 2: "Drums"},
        ):
            sorter_engine.index_existing_library(self.root)
            sorter_engine.add_asset_tag(sample, "favorite")
            self.assertEqual(
                [1, 2],
                ableton_tags.read_sample_collection_ids([sample])[
                    os.path.normcase(os.path.abspath(sample))
                ],
            )
            record = sorter_engine.get_indexed_asset(sample)
            self.assertIn("favorite", record["tags"])
            self.assertEqual(["Drums", "Favorites"], record["collection_tags"])
            self.assertEqual(["Sounds|Bass"], record["ableton_tags"])

            sorter_engine.remove_asset_tag(sample, "favorite")
            self.assertEqual(
                [2],
                ableton_tags.read_sample_collection_ids([sample])[
                    os.path.normcase(os.path.abspath(sample))
                ],
            )
            record = sorter_engine.get_indexed_asset(sample)
            self.assertNotIn("favorite", record["tags"])
            self.assertEqual(["Drums"], record["collection_tags"])
            self.assertEqual(["Sounds|Bass"], record["ableton_tags"])

    def test_collection_edit_preserves_other_colors_and_live_keywords(self):
        sample = self.sample("Collection.wav")
        sidecar = self.sidecar(
            [("Collection.wav", ["Sounds|Bass"])],
            collections={"Collection.wav": [2]},
        )

        add = ableton_tags.prepare_collection_edit(
            [sample], ableton_tags.RED_COLLECTION_ID,
        )
        backups = add.commit()
        self.assertEqual(1, len(backups))
        self.assertEqual(
            [ableton_tags.RED_COLLECTION_ID, 2],
            ableton_tags.read_sample_collection_ids([sample])[
                os.path.normcase(os.path.abspath(sample))
            ],
        )
        self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(sample))

        remove = ableton_tags.prepare_collection_edit(
            [sample], ableton_tags.RED_COLLECTION_ID, remove=True,
        )
        remove.commit()
        self.assertEqual(
            [2],
            ableton_tags.read_sample_collection_ids([sample])[
                os.path.normcase(os.path.abspath(sample))
            ],
        )
        self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(sample))

    def test_collection_batch_reads_folder_once_and_keeps_ancestor_paths_distinct(self):
        first = self.sample(os.path.join("A", "first.wav"))
        second = self.sample(os.path.join("A", "second.wav"))
        untouched = self.sample(os.path.join("B", "first.wav"))
        self.sidecar(
            [("A/first.wav", ["Sounds|Bass"]),
             ("A/second.wav", ["Character|Warm"]),
             ("B/first.wav", ["Sounds|Keys"])],
            collections={"A/first.wav": [2], "B/first.wav": [3]},
        )
        with mock.patch.object(ableton_tags, "_documents", wraps=ableton_tags._documents) as read:
            edit = ableton_tags.prepare_collection_edit([first, second], 1)
            self.assertEqual(1, read.call_count)
        edit.commit()
        memberships = ableton_tags.read_sample_collection_ids([first, second, untouched])
        self.assertEqual([1, 2], memberships[os.path.normcase(os.path.abspath(first))])
        self.assertEqual([1], memberships[os.path.normcase(os.path.abspath(second))])
        self.assertEqual([3], memberships[os.path.normcase(os.path.abspath(untouched))])
        self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(first))
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(second))

    def test_transfer_moves_live_collection_membership_and_preserves_other_colors(self):
        source = self.sample(os.path.join("incoming", "Collection.wav"))
        destination = os.path.join(self.root, "organized", "Collection.wav")
        self.sidecar(
            [("Collection.wav", ["Sounds|Bass"])],
            folder=os.path.dirname(source),
            collections={"Collection.wav": [ableton_tags.RED_COLLECTION_ID, 2]},
        )

        ableton_tags.transfer_sample(source, destination)

        self.assertFalse(os.path.exists(source))
        self.assertTrue(os.path.isfile(destination))
        self.assertEqual(
            [ableton_tags.RED_COLLECTION_ID, 2],
            ableton_tags.read_sample_collection_ids([destination])[
                os.path.normcase(os.path.abspath(destination))
            ],
        )
        self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(destination))
        self.assertEqual(
            [],
            ableton_tags.read_sample_collection_ids([source])[
                os.path.normcase(os.path.abspath(source))
            ],
        )

    def test_transfer_metadata_lookups_scale_with_sidecar_items_not_metadata_fields(self):
        source = self.sample(os.path.join("incoming", "sample.wav"))
        destination = os.path.join(self.root, "organized", "sample.wav")
        others = [(f"other-{index}.wav", ["Character|Warm"]) for index in range(80)]
        source_sidecar = self.sidecar(
            [("sample.wav", ["Sounds|Bass"]), *others],
            folder=os.path.dirname(source), collections={"sample.wav": [2]},
        )
        destination_sidecar = self.sidecar(
            [("sample.wav", ["Character|Bright"]), *others],
            folder=os.path.dirname(destination), collections={"sample.wav": [3]},
        )
        for path, tag in ((source_sidecar, "Sounds|Lead"), (destination_sidecar, "Sounds|Keys")):
            tree = ET.parse(path)
            item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
            hidden = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
            ET.SubElement(hidden, f"{{{RDF}}}li").text = tag
            tree.write(path, encoding="utf-8")

        with mock.patch.object(ableton_tags, "_key", wraps=ableton_tags._key) as path_key:
            ableton_tags.transfer_sample(source, destination)
        self.assertLessEqual(path_key.call_count, 4 * (len(others) + 1) * 2)
        metadata = ableton_tags.read_sample_metadata([source, destination])
        self.assertEqual(
            {"tags": ["Character|Bright", "Sounds|Bass"], "collection_ids": [2, 3],
             "hidden_tags": ["Sounds|Keys", "Sounds|Lead"]},
            metadata[os.path.normcase(os.path.abspath(destination))],
        )
        self.assertEqual(
            {"tags": [], "collection_ids": [], "hidden_tags": []},
            metadata[os.path.normcase(os.path.abspath(source))],
        )
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(
            os.path.join(os.path.dirname(destination), "other-0.wav"),
        ))
        with open(destination, "rb") as handle:
            self.assertEqual(b"unchanged audio", handle.read())

    def test_duplicate_restore_restores_each_files_live_collections(self):
        source = self.sample(os.path.join("incoming", "Sample.wav"))
        destination = self.sample(os.path.join("organized", "Sample.wav"))
        recovery = os.path.join(self.root, "recovery.audio")
        with open(recovery, "wb") as handle:
            handle.write(b"unchanged audio")
        self.sidecar(
            [("Sample.wav", ["Sounds|Bass"])],
            folder=os.path.dirname(source),
            collections={"Sample.wav": [ableton_tags.RED_COLLECTION_ID]},
        )
        self.sidecar(
            [("Sample.wav", ["Sounds|Bass"])],
            folder=os.path.dirname(destination),
            collections={"Sample.wav": [ableton_tags.RED_COLLECTION_ID, 2]},
        )
        os.remove(source)

        ableton_tags.restore_duplicate(
            source, destination, recovery,
            ["Sounds|Bass"], ["Sounds|Bass"], ["Sounds|Bass"],
            [ableton_tags.RED_COLLECTION_ID], [2],
            [ableton_tags.RED_COLLECTION_ID, 2],
        )

        self.assertEqual(
            [ableton_tags.RED_COLLECTION_ID],
            ableton_tags.read_sample_collection_ids([source])[
                os.path.normcase(os.path.abspath(source))
            ],
        )
        self.assertEqual(
            [2],
            ableton_tags.read_sample_collection_ids([destination])[
                os.path.normcase(os.path.abspath(destination))
            ],
        )

    def test_bad_sidecar_rolls_back_cache_and_reports_path(self):
        sample = self.sample("test.wav")
        sidecar = self.sidecar([("test.wav", ["Sounds|Keep"])])
        sorter_engine.index_existing_library(self.root)
        with open(sidecar, "w", encoding="utf-8") as handle:
            handle.write("<broken")
        with self.assertRaisesRegex(ValueError, "test.xmp"):
            sorter_engine.index_existing_library(self.root)
        self.assertEqual(["Sounds|Keep"], sorter_engine.get_indexed_asset(sample)["ableton_tags"])

    def test_sidecar_path_escape_is_rejected(self):
        for path in ("../outside.wav", r"..\outside.wav", os.path.abspath("outside.wav")):
            with self.subTest(path=path):
                self.sidecar([(path, ["Sounds|No"])])
                with self.assertRaises(ValueError):
                    ableton_tags.read_folder_tags(self.root)

    def test_cache_cannot_be_modified_with_local_tag_actions(self):
        sample = self.sample("test.wav")
        self.sidecar([("test.wav", ["Sounds|Keep"])])
        sorter_engine.index_existing_library(self.root)
        tag = "ableton:Sounds|Keep"
        for action in (
            lambda: sorter_engine.add_asset_tag(sample, tag),
            lambda: sorter_engine.remove_asset_tag(sample, tag),
            lambda: sorter_engine.bulk_update_asset_tags([sample], tag),
            lambda: sorter_engine.bulk_update_asset_tags([sample], tag, remove=True),
            lambda: sorter_engine.set_asset_tag_enabled(sample, tag, False),
        ):
            with self.assertRaisesRegex(ValueError, "read-only|App-only tags have been removed"):
                action()
        self.assertEqual(["Sounds|Keep"], sorter_engine.get_indexed_asset(sample)["ableton_tags"])

    def test_move_does_not_promote_live_cache_to_personal_tags(self):
        sample = self.sample("test.wav")
        self.sidecar([("test.wav", ["Sounds|Keep"])])
        sorter_engine.index_existing_library(self.root)
        sorter_engine.add_asset_tag(sample, "favorite")
        sorter_engine.set_asset_tag_enabled(sample, "favorite", False)
        tags = sorter_engine.get_asset_tags(sample)
        moved = os.path.join(self.root, "moved.wav")
        os.replace(sample, moved)
        sorter_engine.index_asset(moved, self.root, "test", 1.0, tags, previous_path=sample)
        record = sorter_engine.get_indexed_asset(moved)
        self.assertEqual([], record["ableton_tags"])
        self.assertNotIn("personal_tags", record)
        self.assertNotIn("favorite", record["tags"])
        self.assertNotIn("favorite", record["disabled_tags"])
        self.assertIsNone(sorter_engine.get_indexed_asset(sample))

    def test_reindex_ignores_cache_as_input_personal_tags(self):
        sample = self.sample("test.wav")
        self.sidecar([("test.wav", ["Sounds|Keep"])])
        sorter_engine.index_existing_library(self.root)
        sorter_engine.index_asset(
            sample, self.root, "test", 1.0, sorter_engine.get_asset_tags(sample)
        )
        self.sidecar([("test.wav", [])])
        sorter_engine.index_existing_library(self.root)
        self.assertFalse(any(tag.startswith("ableton:") for tag in sorter_engine.get_asset_tags(sample)))

    def test_edit_preserves_neighbor_metadata_and_creates_exact_backup(self):
        first = self.sample("first.wav")
        self.sample("neighbor.wav")
        path = self.sidecar([
            ("first.wav", ["Sounds|Original"]), ("neighbor.wav", ["Sounds|Neighbor"])
        ])
        tree = ET.parse(path)
        ET.SubElement(tree.getroot(), "{urn:test}untouched", {"id": "42"}).text = "keep"
        tree.write(path, encoding="utf-8")
        with open(path, "rb") as handle:
            original = handle.read()
        plan = ableton_tags.prepare_edit([first], "Character|Énergie & Warm")
        backups = plan.commit()
        self.assertEqual(1, len(backups))
        with open(backups[0], "rb") as handle:
            self.assertEqual(original, handle.read())
        self.assertEqual(
            ["Character|Énergie & Warm", "Sounds|Original"], ableton_tags.sample_tags(first)
        )
        self.assertEqual(
            ["Sounds|Neighbor"], ableton_tags.sample_tags(os.path.join(self.root, "neighbor.wav"))
        )
        self.assertEqual("keep", ET.parse(path).getroot().findtext("{urn:test}untouched"))

    def test_plain_tags_new_sidecars_rename_and_remove(self):
        sample = self.sample("new C#.wav")
        ableton_tags.prepare_edit([sample], "New Tag").commit()
        self.assertEqual(["Sounds|New Tag"], ableton_tags.sample_tags(sample))
        ableton_tags.prepare_edit(
            [sample], "New Tag", replacement="Character|Renamed"
        ).commit()
        self.assertEqual(["Character|Renamed"], ableton_tags.sample_tags(sample))
        ableton_tags.prepare_edit([sample], "Character|Renamed", remove=True).commit()
        self.assertEqual([], ableton_tags.sample_tags(sample))
        self.assertEqual({}, ableton_tags.prepare_edit([sample], "Missing", remove=True).changes)

    def test_batch_combines_ordered_actions_and_reports_net_changes_without_writing(self):
        first = self.sample("first.wav")
        second = self.sample("second.wav")
        sidecar = self.sidecar([
            ("first.wav", ["Sounds|Old", "Character|Keep"]),
            ("second.wav", ["Character|Keep"]),
        ])
        with open(sidecar, "rb") as handle:
            original = handle.read()
        plan = ableton_tags.prepare_batch([first, second, first], [
            ableton_tags.TagOperation("add", "Temporary"),
            ableton_tags.TagOperation("remove", "Temporary"),
            ableton_tags.TagOperation("rename", "Sounds|Old", "Sounds|Renamed"),
            ableton_tags.TagOperation("add", "Character|Keep"),
        ])
        self.assertEqual(((first, ("Sounds|Renamed",), ("Sounds|Old",)),), plan.sample_changes)
        self.assertEqual(1, plan.unchanged_count)
        self.assertEqual(1, len(plan.changes))
        with open(sidecar, "rb") as handle:
            self.assertEqual(original, handle.read())
        self.assertEqual(1, len(plan.commit()))
        self.assertEqual(["Character|Keep", "Sounds|Renamed"], ableton_tags.sample_tags(first))
        self.assertEqual(["Character|Keep"], ableton_tags.sample_tags(second))

    def test_batch_no_net_changes_creates_no_files(self):
        sample = self.sample("sample.wav")
        plan = ableton_tags.prepare_batch([sample], [
            ableton_tags.TagOperation("add", "Cancel"),
            ableton_tags.TagOperation("remove", "Cancel"),
        ])
        self.assertEqual({}, plan.changes)
        self.assertEqual((), plan.sample_changes)
        self.assertEqual(1, plan.unchanged_count)
        self.assertFalse(os.path.isdir(os.path.join(self.root, "Ableton Folder Info")))

    def test_batch_invalid_queue_or_samples_cannot_write(self):
        sample = self.sample("sample.wav")
        for operations in (
            [], [ableton_tags.TagOperation("unknown", "Tag")],
            [ableton_tags.TagOperation("rename", "Tag")],
            [ableton_tags.TagOperation("add", "Tag", "Other")],
            [ableton_tags.TagOperation("add", "Sounds||Invalid")],
        ):
            with self.subTest(operations=operations):
                with self.assertRaises(ValueError):
                    ableton_tags.prepare_batch([sample], operations)
        with self.assertRaises(ValueError):
            ableton_tags.prepare_batch([], [ableton_tags.TagOperation("add", "Tag")])
        self.assertFalse(os.path.isdir(os.path.join(self.root, "Ableton Folder Info")))

    def test_batch_rejects_audio_or_sidecar_changes_after_review(self):
        sample = self.sample("sample.wav")
        self.sidecar([("sample.wav", ["Sounds|Original"])])
        plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Planned")])
        self.sidecar([("sample.wav", ["Sounds|Concurrent"])])
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            plan.commit()
        plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Planned")])
        with open(sample, "ab") as handle:
            handle.write(b"external audio change")
        with self.assertRaisesRegex(ValueError, "sample changed"):
            plan.commit()
        self.assertEqual(["Sounds|Concurrent"], ableton_tags.sample_tags(sample))

    def test_conflicting_changes_and_added_sidecars_abort_before_writing(self):
        sample = self.sample("sample.wav")
        path = self.sidecar([("sample.wav", ["Sounds|Original"])])
        plan = ableton_tags.prepare_edit([sample], "Planned")
        self.sidecar([("sample.wav", ["Sounds|Concurrent"])])
        with self.assertRaisesRegex(ValueError, "changed"):
            plan.commit()
        self.assertEqual(["Sounds|Concurrent"], ableton_tags.sample_tags(sample))
        plan = ableton_tags.prepare_edit([sample], "Planned")
        self.sidecar([("sample.wav", ["Sounds|New file"])], name="another.xmp")
        with self.assertRaisesRegex(ValueError, "added or removed"):
            plan.commit()
        with open(path, "rb") as handle:
            self.assertNotIn(b"Planned", handle.read())

    def test_bulk_write_failure_rolls_back_written_sidecars(self):
        first = self.sample(os.path.join("A", "first.wav"))
        second = self.sample(os.path.join("B", "second.wav"))
        self.sidecar([("first.wav", ["Sounds|Original"])], folder=os.path.dirname(first))
        self.sidecar([("second.wav", ["Sounds|Original"])], folder=os.path.dirname(second))
        plan = ableton_tags.prepare_edit([first, second], "Planned")
        write = ableton_tags._atomic_write
        count = 0
        def fail_second(path, data):
            nonlocal count
            count += 1
            if count == 2:
                raise PermissionError("locked")
            return write(path, data)
        with mock.patch.object(ableton_tags, "_atomic_write", side_effect=fail_second):
            with self.assertRaises(PermissionError):
                plan.commit()
        self.assertEqual(["Sounds|Original"], ableton_tags.sample_tags(first))
        self.assertEqual(["Sounds|Original"], ableton_tags.sample_tags(second))

    def test_interrupted_batch_recovers_existing_and_new_sidecars(self):
        first = self.sample(os.path.join("A", "first.wav"))
        second = self.sample(os.path.join("B", "second.wav"))
        sidecar = self.sidecar([("first.wav", ["Sounds|Original"])], folder=os.path.dirname(first))
        with open(sidecar, "rb") as handle:
            original = handle.read()
        directory = os.path.join(self.root, "tag-recovery")
        plan = ableton_tags.prepare_batch([first, second], [ableton_tags.TagOperation("add", "Planned")])
        writes = 0
        def interrupt(phase):
            nonlocal writes
            if phase == "sidecar_written":
                writes += 1
                if writes == 2:
                    raise SystemExit("interrupted")
        with mock.patch.object(ableton_tags, "_tag_edit_checkpoint", side_effect=interrupt):
            with self.assertRaises(SystemExit):
                plan.commit(recovery_directory=directory)
        journals = ableton_tags.find_tag_edit_recovery(directory)
        self.assertEqual(1, len(journals))
        new_sidecar = next(path for path in plan.changes if plan.originals[path] is None)
        self.assertTrue(new_sidecar.exists())
        self.assertEqual(
            {"recovered": 1, "committed": 0, "errors": []},
            ableton_tags.recover_tag_edits(journals),
        )
        with open(sidecar, "rb") as handle:
            self.assertEqual(original, handle.read())
        self.assertFalse(new_sidecar.exists())
        self.assertEqual([], ableton_tags.find_tag_edit_recovery(directory))

    def test_tag_recovery_preserves_conflicts_and_blocks_another_save(self):
        first = self.sample(os.path.join("A", "first.wav"))
        second = self.sample(os.path.join("B", "second.wav"))
        other = self.sample(os.path.join("C", "other.wav"))
        directory = os.path.join(self.root, "tag-recovery")
        plan = ableton_tags.prepare_batch([first, second], [ableton_tags.TagOperation("add", "Planned")])
        writes = 0
        def interrupt(phase):
            nonlocal writes
            if phase == "sidecar_written":
                writes += 1
                if writes == 2:
                    raise SystemExit("interrupted")
        with mock.patch.object(ableton_tags, "_tag_edit_checkpoint", side_effect=interrupt):
            with self.assertRaises(SystemExit):
                plan.commit(recovery_directory=directory)
        journals = ableton_tags.find_tag_edit_recovery(directory)
        other_plan = ableton_tags.prepare_batch([other], [ableton_tags.TagOperation("add", "Other")])
        with self.assertRaisesRegex(ValueError, "previous tag save needs recovery"):
            other_plan.commit(recovery_directory=directory)
        changed, untouched = plan.changes
        untouched_bytes = untouched.read_bytes()
        changed.write_bytes(b"external metadata")
        result = ableton_tags.recover_tag_edits(journals)
        self.assertEqual(0, result["recovered"])
        self.assertIn("changed after interruption", result["errors"][0])
        self.assertEqual(b"external metadata", changed.read_bytes())
        self.assertEqual(untouched_bytes, untouched.read_bytes())
        self.assertTrue(os.path.exists(journals[0]))

    def test_tag_recovery_directory_access_failure_is_reported(self):
        directory = os.path.join(self.root, "tag-recovery")
        os.makedirs(directory)
        with mock.patch.object(ableton_tags.os, "scandir", side_effect=PermissionError("access denied")):
            with self.assertRaisesRegex(PermissionError, "access denied"):
                ableton_tags.find_tag_edit_recovery(directory)

    def test_committed_tag_batch_recovery_keeps_saved_changes(self):
        sample = self.sample("sample.wav")
        directory = os.path.join(self.root, "tag-recovery")
        plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Planned")])
        def interrupt(phase):
            if phase == "committed":
                raise SystemExit("interrupted")
        with mock.patch.object(ableton_tags, "_tag_edit_checkpoint", side_effect=interrupt):
            with self.assertRaises(SystemExit):
                plan.commit(recovery_directory=directory)
        result = ableton_tags.recover_tag_edits(ableton_tags.find_tag_edit_recovery(directory))
        self.assertEqual({"recovered": 0, "committed": 1, "errors": []}, result)
        self.assertEqual(["Sounds|Planned"], ableton_tags.sample_tags(sample))

    def test_committed_record_cleanup_failure_reports_saved_and_is_retryable(self):
        sample = self.sample("sample.wav")
        directory = Path(self.root) / "tag-recovery"
        plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Planned")])
        unlink = Path.unlink
        def fail_journal_cleanup(path, *args, **kwargs):
            if path.parent == directory and path.suffix == ".json":
                raise PermissionError("locked recovery record")
            return unlink(path, *args, **kwargs)
        with mock.patch.object(Path, "unlink", fail_journal_cleanup):
            with self.assertRaisesRegex(ableton_tags.TagEditSavedError, "Tags were saved"):
                plan.commit(recovery_directory=directory)
        self.assertEqual(["Sounds|Planned"], ableton_tags.sample_tags(sample))
        result = ableton_tags.recover_tag_edits(ableton_tags.find_tag_edit_recovery(directory))
        self.assertEqual({"recovered": 0, "committed": 1, "errors": []}, result)

    def test_invalid_tag_recovery_record_is_reported_and_retained(self):
        directory = Path(self.root) / "tag-recovery"
        directory.mkdir()
        record = directory / "broken.json"
        record.write_text("{broken", encoding="utf-8")
        result = ableton_tags.recover_tag_edits(ableton_tags.find_tag_edit_recovery(directory))
        self.assertEqual(0, result["recovered"])
        self.assertEqual(1, len(result["errors"]))
        self.assertTrue(record.exists())

    def test_tag_finalization_failure_retains_the_record_for_truthful_recovery(self):
        write = ableton_tags._atomic_write
        for after_write in (False, True):
            with self.subTest(after_write=after_write):
                sample = self.sample(os.path.join(str(after_write), "sample.wav"))
                directory = Path(self.root) / f"tag-recovery-{after_write}"
                plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Planned")])
                def fail_finalization(path, data):
                    if path.parent == directory and path.suffix == ".json" and b'"committed"' in data:
                        if after_write:
                            write(path, data)
                        raise OSError("finalization failed")
                    return write(path, data)
                with mock.patch.object(ableton_tags, "_atomic_write", side_effect=fail_finalization):
                    with self.assertRaisesRegex(OSError, "could not be finalized"):
                        plan.commit(recovery_directory=directory)
                result = ableton_tags.recover_tag_edits(ableton_tags.find_tag_edit_recovery(directory))
                self.assertEqual(0 if after_write else 1, result["recovered"])
                self.assertEqual(1 if after_write else 0, result["committed"])
                self.assertEqual([], result["errors"])
                self.assertEqual(["Sounds|Planned"] if after_write else [], ableton_tags.sample_tags(sample))

    def test_tag_recovery_survives_process_death_during_save_and_recovery(self):
        first = self.sample(os.path.join("A", "first.wav"))
        second = self.sample(os.path.join("B", "second.wav"))
        sidecar = self.sidecar([("first.wav", ["Sounds|Original"])], folder=os.path.dirname(first))
        with open(sidecar, "rb") as handle:
            original = handle.read()
        directory = os.path.join(self.root, "tag-recovery")
        script = """
import os, sys, ableton_tags
phase, first, second, directory = sys.argv[1:]
def checkpoint(name):
    if name == phase:
        os._exit(79)
ableton_tags._tag_edit_checkpoint = checkpoint
if phase == "sidecar_written":
    plan = ableton_tags.prepare_batch([first, second], [ableton_tags.TagOperation("add", "Planned")])
    plan.commit(recovery_directory=directory)
else:
    ableton_tags.recover_tag_edits(ableton_tags.find_tag_edit_recovery(directory))
"""
        for phase in ("sidecar_written", "sidecar_restored"):
            child = subprocess.run(
                [sys.executable, "-c", script, phase, first, second, directory],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(79, child.returncode, child.stderr)
        result = ableton_tags.recover_tag_edits(ableton_tags.find_tag_edit_recovery(directory))
        self.assertEqual({"recovered": 1, "committed": 0, "errors": []}, result)
        with open(sidecar, "rb") as handle:
            self.assertEqual(original, handle.read())
        self.assertEqual([], ableton_tags.sample_tags(second))

    def test_history_recovery_finds_tag_records_outside_library_and_recovers_them(self):
        sample = self.sample(os.path.join("external", "sample.wav"))
        library = os.path.join(self.root, "library")
        os.makedirs(library)
        config = os.path.join(self.root, "app-state", "config.json")
        with mock.patch.object(sorter_engine, "CONFIG_FILE", config):
            directory = sorter_engine.tag_edit_recovery_directory()
            plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Planned")])
            with mock.patch.object(ableton_tags, "_tag_edit_checkpoint", side_effect=SystemExit):
                with self.assertRaises(SystemExit):
                    plan.commit(recovery_directory=directory)
            journals = sorter_engine.find_library_recovery(library)
            self.assertEqual(1, len(journals))
            result = sorter_engine.recover_library_changes(journals)
        self.assertEqual({"recovered": 1, "committed_tags": 0, "errors": []}, result)
        self.assertEqual([], ableton_tags.sample_tags(sample))

    def test_copy_move_and_undo_preserve_manual_tags(self):
        source = self.sample(os.path.join("incoming", "sample.wav"))
        self.sidecar([("sample.wav", ["Sounds|Bass", "Character|Warm"])], folder=os.path.dirname(source))
        destination = os.path.join(self.root, "library", "renamed.wav")
        os.makedirs(os.path.dirname(destination))
        ableton_tags.transfer_sample(source, destination, copy=True)
        self.assertEqual(ableton_tags.sample_tags(source), ableton_tags.sample_tags(destination))
        moved = os.path.join(self.root, "library", "moved.wav")
        ableton_tags.transfer_sample(source, moved)
        self.assertFalse(os.path.exists(source))
        self.assertEqual([], ableton_tags.sample_tags(source))
        self.assertEqual(["Character|Warm", "Sounds|Bass"], ableton_tags.sample_tags(moved))
        ableton_tags.transfer_sample(moved, source)
        self.assertEqual(["Character|Warm", "Sounds|Bass"], ableton_tags.sample_tags(source))
        self.assertEqual([], ableton_tags.sample_tags(moved))
        with open(source, "rb") as handle:
            self.assertEqual(b"unchanged audio", handle.read())

    def test_copy_move_and_undo_preserve_hidden_live_tags(self):
        source = self.sample(os.path.join("incoming", "sample.wav"))
        sidecar = self.sidecar([("sample.wav", ["Sounds|Bass"])], folder=os.path.dirname(source))
        tree = ET.parse(sidecar)
        item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
        hidden = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
        ET.SubElement(hidden, f"{{{RDF}}}li").text = "Sounds|Lead"
        tree.write(sidecar, encoding="utf-8")
        destination = os.path.join(self.root, "library", "copy.wav")
        moved = os.path.join(self.root, "library", "moved.wav")
        os.makedirs(os.path.dirname(destination))

        def hidden_tags(path):
            return ableton_tags.read_sample_metadata([path])[os.path.normcase(os.path.abspath(path))]["hidden_tags"]

        ableton_tags.transfer_sample(source, destination, copy=True)
        self.assertEqual(["Sounds|Lead"], hidden_tags(source))
        self.assertEqual(["Sounds|Lead"], hidden_tags(destination))
        ableton_tags.transfer_sample(source, moved)
        self.assertEqual([], hidden_tags(source))
        self.assertEqual(["Sounds|Lead"], hidden_tags(moved))
        ableton_tags.transfer_sample(moved, source)
        self.assertEqual(["Sounds|Lead"], hidden_tags(source))
        self.assertEqual([], hidden_tags(moved))
        self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(source))

    def test_explicit_add_restores_hidden_tag_and_reports_change(self):
        sample = self.sample("sample.wav")
        sidecar = self.sidecar([("sample.wav", ["Sounds|Lead"])])
        tree = ET.parse(sidecar)
        item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
        hidden = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
        for tag in ("Sounds|Lead", "Character|Warm"):
            ET.SubElement(hidden, f"{{{RDF}}}li").text = tag
        tree.write(sidecar, encoding="utf-8")
        plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Sounds|Lead")])
        self.assertEqual(((sample, ("Sounds|Lead",), ()),), plan.sample_changes)
        self.assertEqual(0, plan.unchanged_count)
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([sample])[os.path.normcase(os.path.abspath(sample))]
        self.assertEqual(["Sounds|Lead"], metadata["tags"])
        self.assertEqual(["Character|Warm"], metadata["hidden_tags"])

    def test_add_then_remove_keeps_original_hidden_decision(self):
        sample = self.sample("sample.wav")
        ableton_tags.TagEdit({}, hidden_assignments={sample: {"Sounds|Lead"}}).commit()
        plan = ableton_tags.prepare_batch([sample], [
            ableton_tags.TagOperation("add", "Sounds|Lead"),
            ableton_tags.TagOperation("remove", "Sounds|Lead"),
        ])
        self.assertEqual((), plan.sample_changes)
        self.assertEqual({}, plan.changes)
        self.assertEqual(["Sounds|Lead"], ableton_tags.read_sample_metadata([sample])[
            os.path.normcase(os.path.abspath(sample))
        ]["hidden_tags"])

    def test_batch_removes_derived_tags_only_where_present(self):
        first = self.sample("first.wav")
        second = self.sample("second.wav")
        plan = ableton_tags.prepare_batch(
            [first, second], [ableton_tags.TagOperation("remove", "Type|One Shot")],
            derived_tags={first: {"Type|One Shot"}, second: set()},
        )
        self.assertEqual(((first, (), ("Type|One Shot",)),), plan.sample_changes)
        self.assertEqual(1, plan.unchanged_count)
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([first, second])
        self.assertEqual(["Type|One Shot"], metadata[os.path.normcase(first)]["hidden_tags"])
        self.assertEqual([], metadata[os.path.normcase(second)]["hidden_tags"])

    def test_new_sample_uses_existing_folder_sidecar_and_preserves_other_decisions(self):
        first = self.sample("first.wav")
        second = self.sample("second.wav")
        ableton_tags.TagEdit({}, hidden_assignments={first: {"Type|One Shot"}}).commit()
        info = os.path.join(self.root, "Ableton Folder Info")
        original_sidecars = {name for name in os.listdir(info) if name.endswith(".xmp")}
        plan = ableton_tags.prepare_batch(
            [second], [ableton_tags.TagOperation("rename", "Type|One Shot", "Sounds|New")],
            derived_tags={second: {"Type|One Shot"}},
        )
        plan.commit()
        self.assertEqual(original_sidecars, {name for name in os.listdir(info) if name.endswith(".xmp")})
        metadata = ableton_tags.read_sample_metadata([first, second])
        self.assertEqual(["Type|One Shot"], metadata[os.path.normcase(first)]["hidden_tags"])
        self.assertEqual(["Type|One Shot"], metadata[os.path.normcase(second)]["hidden_tags"])
        self.assertEqual(["Sounds|New"], metadata[os.path.normcase(second)]["tags"])

    def test_new_sample_mirrors_decisions_without_changing_other_records(self):
        first = self.sample("first.wav")
        second = self.sample("second.wav")
        paths = [
            self.sidecar([("first.wav", ["Sounds|A"])], name="first.xmp",
                         collections={"first.wav": [1]}),
            self.sidecar([("first.wav", ["Sounds|B"])], name="second.xmp",
                         collections={"first.wav": [2]}),
        ]
        originals = [ET.tostring(ET.parse(path).getroot().find(
            ".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)) for path in paths]
        plan = ableton_tags.prepare_batch(
            [second], [ableton_tags.TagOperation("add", "Type|Loop")],
            derived_tags={second: {"Type|One Shot"}},
        )
        self.assertEqual(2, len(plan.changes))
        self.assertEqual([], ableton_tags.sample_tags(second))
        plan.commit()
        ableton_tags.prepare_collection_edit([second], 3).commit()
        ableton_tags.prepare_batch([second], [ableton_tags.TagOperation("add", "Type|One Shot")]).commit()
        for path, original in zip(paths, originals):
            items = ET.parse(path).getroot().findall(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
            self.assertEqual(original, ET.tostring(items[0]))
            self.assertEqual((["Type|One Shot"], {3}, set()),
                             ableton_tags._metadata_from_items([(Path(path), items[1])]))
        self.assertEqual(["Sounds|A", "Sounds|B"], ableton_tags.sample_tags(first))
        self.assertEqual({Path(path) for path in paths},
                         set((Path(self.root) / "Ableton Folder Info").glob("*.xmp")))

    def test_batch_refuses_removing_or_renaming_inherited_tags(self):
        sample = self.sample("sample.wav")
        tag = "Sounds|Woodwind"
        for operation in (
            ableton_tags.TagOperation("remove", tag),
            ableton_tags.TagOperation("rename", tag, "Sounds|Other"),
        ):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(ValueError, "inherited from a folder"):
                    ableton_tags.prepare_batch(
                        [sample], [operation],
                        derived_tags={sample: {tag}}, inherited_tags={sample: {tag}},
                    )
        self.assertFalse(os.path.isdir(os.path.join(self.root, "Ableton Folder Info")))

    def test_mirrored_new_record_write_failure_restores_every_sidecar(self):
        sample = self.sample("new.wav")
        paths = [Path(self.sidecar([("other.wav", ["Character|Warm"])], name=f"{n}.xmp"))
                 for n in range(2)]
        originals = {path: path.read_bytes() for path in paths}
        plan = ableton_tags.prepare_edit([sample], "Type|Loop")
        original_write = ableton_tags._atomic_write
        failed = False

        def write(path, data):
            nonlocal failed
            if Path(path) == paths[1] and not failed:
                failed = True
                raise OSError("fixture write failure")
            return original_write(path, data)

        with mock.patch.object(ableton_tags, "_atomic_write", side_effect=write):
            with self.assertRaisesRegex(OSError, "fixture write failure"):
                plan.commit()
        self.assertEqual(originals, {path: path.read_bytes() for path in paths})
        self.assertEqual([], ableton_tags.sample_tags(sample))

    def test_explicit_type_add_previews_replacement_of_opposite_manual_and_derived_tags(self):
        sample = self.sample("sample.wav")
        self.sidecar([("sample.wav", ["Type|Loop", "Character|Warm"])])
        plan = ableton_tags.prepare_batch(
            [sample], [ableton_tags.TagOperation("add", "Type|One Shot")],
            derived_tags={sample: {"Type|Loop"}},
        )
        self.assertEqual(((sample, ("Type|One Shot",), ("Type|Loop",)),), plan.sample_changes)
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([sample])[os.path.normcase(sample)]
        self.assertEqual(["Character|Warm", "Type|One Shot"], metadata["tags"])
        self.assertEqual(["Type|Loop"], metadata["hidden_tags"])

    def test_explicit_type_add_refuses_inherited_opposite(self):
        sample = self.sample("sample.wav")
        with self.assertRaisesRegex(ValueError, "inherited from a folder"):
            ableton_tags.prepare_batch(
                [sample], [ableton_tags.TagOperation("add", "Type|One Shot")],
                derived_tags={sample: {"Type|Loop"}}, inherited_tags={sample: {"Type|Loop"}},
            )

    def test_explicit_type_change_does_not_choose_between_matching_sidecars(self):
        sample = self.sample("sample.wav")
        first = self.sidecar([("sample.wav", ["Type|Loop"])], name="first.xmp")
        second = self.sidecar([("sample.wav", ["Character|Warm"])], name="second.xmp")
        originals = [Path(path).read_bytes() for path in (first, second)]
        with self.assertRaisesRegex(ableton_tags.AmbiguousTagFileError, "several.*tag files"):
            ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Type|One Shot")])
        self.assertEqual(originals, [Path(path).read_bytes() for path in (first, second)])

    def test_batch_refuses_ambiguous_manual_and_hidden_removal_or_rename(self):
        sample = self.sample("sample.wav")
        tag = "Sounds|Lead"
        ableton_tags.TagEdit({sample: {tag}}, hidden_assignments={sample: {tag}}).commit()
        for operation in (
            ableton_tags.TagOperation("remove", tag),
            ableton_tags.TagOperation("rename", tag, "Sounds|Other"),
        ):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(ValueError, "both an assignment and a hidden decision"):
                    ableton_tags.prepare_batch([sample], [operation])
        plan = ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", tag)])
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([sample])[os.path.normcase(sample)]
        self.assertEqual([tag], metadata["tags"])
        self.assertEqual([], metadata["hidden_tags"])

    def test_batch_renames_derived_tags_and_preserves_ordered_noops(self):
        sample = self.sample("sample.wav")
        derived = {sample: {"Type|One Shot"}}
        plan = ableton_tags.prepare_batch([sample], [
            ableton_tags.TagOperation("remove", "Type|One Shot"),
            ableton_tags.TagOperation("add", "Type|One Shot"),
        ], derived_tags=derived)
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([sample])[os.path.normcase(sample)]
        self.assertEqual(["Type|One Shot"], metadata["tags"])
        self.assertEqual([], metadata["hidden_tags"])
        plan = ableton_tags.prepare_batch([sample], [
            ableton_tags.TagOperation("rename", "Type|One Shot", "Type|Loop"),
        ], derived_tags=derived)
        self.assertEqual(((sample, ("Type|Loop",), ("Type|One Shot",)),), plan.sample_changes)
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([sample])[os.path.normcase(sample)]
        self.assertEqual(["Type|Loop"], metadata["tags"])
        self.assertEqual(["Type|One Shot"], metadata["hidden_tags"])

    def test_single_edit_and_rename_restore_target_hidden_tag(self):
        first = self.sample("first.wav")
        second = self.sample("second.wav")
        ableton_tags.TagEdit(
            {second: ["Sounds|Old"]},
            hidden_assignments={first: {"Sounds|Lead"}, second: {"Sounds|Lead"}},
        ).commit()
        ableton_tags.prepare_edit([first], "Sounds|Lead").commit()
        plan = ableton_tags.prepare_batch([second], [
            ableton_tags.TagOperation("rename", "Sounds|Old", "Sounds|Lead")
        ])
        self.assertEqual(((second, ("Sounds|Lead",), ("Sounds|Old",)),), plan.sample_changes)
        plan.commit()
        metadata = ableton_tags.read_sample_metadata([first, second])
        for sample in (first, second):
            entry = metadata[os.path.normcase(os.path.abspath(sample))]
            self.assertEqual(["Sounds|Lead"], entry["tags"])
            self.assertEqual([], entry["hidden_tags"])

    def test_explicit_add_clears_matching_hidden_tag_from_all_sidecars(self):
        sample = self.sample("sample.wav")
        for name, tags in (("older.xmp", ["Sounds|Lead"]), ("live.xmp", [])):
            sidecar = self.sidecar([("sample.wav", tags)], name=name)
            tree = ET.parse(sidecar)
            item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
            bag = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
            ET.SubElement(bag, f"{{{RDF}}}li").text = "Sounds|Lead"
            tree.write(sidecar, encoding="utf-8")
        ableton_tags.prepare_batch([sample], [ableton_tags.TagOperation("add", "Sounds|Lead")]).commit()
        metadata = ableton_tags.read_sample_metadata([sample])[os.path.normcase(os.path.abspath(sample))]
        self.assertEqual(["Sounds|Lead"], metadata["tags"])
        self.assertEqual([], metadata["hidden_tags"])

    def test_edit_preserves_unrelated_tags_in_their_original_sidecars(self):
        sample = self.sample("sample.wav")
        old = self.sidecar(
            [("sample.wav", ["Sounds|Lead", "Character|Warm"])], name="old.xmp"
        )
        native = self.sidecar(
            [("sample.wav", ["Sounds|Lead", "Type|One Shot"])], name="native.xmp"
        )
        ableton_tags.prepare_batch([sample], [
            ableton_tags.TagOperation("remove", "Sounds|Lead"),
            ableton_tags.TagOperation("add", "Genres|House"),
        ]).commit()
        assigned = {}
        for path in (old, native):
            root = ET.parse(path).getroot()
            assigned[path] = {
                node.text for node in root.findall(
                    ".//ablFR:keywords/rdf:Bag/rdf:li", ableton_tags.NAMESPACES
                )
            }
        self.assertIn("Character|Warm", assigned[old])
        self.assertNotIn("Character|Warm", assigned[native])
        self.assertIn("Type|One Shot", assigned[native])
        self.assertNotIn("Type|One Shot", assigned[old])
        self.assertNotIn("Sounds|Lead", assigned[old] | assigned[native])
        self.assertIn("Genres|House", assigned[old] | assigned[native])

    def test_restoring_tag_preserves_other_hidden_decisions_in_place(self):
        sample = self.sample("sample.wav")
        old = self.sidecar([("sample.wav", [])], name="old.xmp")
        native = self.sidecar([("sample.wav", [])], name="native.xmp")
        for path, tags in (
            (old, ("Sounds|Lead", "Character|Warm")),
            (native, ("Sounds|Lead", "Type|One Shot")),
        ):
            tree = ET.parse(path)
            item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
            bag = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
            for tag in tags:
                ET.SubElement(bag, f"{{{RDF}}}li").text = tag
            tree.write(path, encoding="utf-8")
        ableton_tags.prepare_edit([sample], "Sounds|Lead").commit()
        for path, expected in ((old, {"Character|Warm"}), (native, {"Type|One Shot"})):
            root = ET.parse(path).getroot()
            hidden = {
                node.text for node in root.findall(
                    ".//ablFR:hideKeywords/rdf:Bag/rdf:li", ableton_tags.NAMESPACES
                )
            }
            self.assertEqual(expected, hidden)

    def test_restoring_hidden_tag_assigns_it_in_each_matching_sidecar(self):
        for mode in ("single", "batch"):
            with self.subTest(mode=mode):
                sample = self.sample(os.path.join(mode, "sample.wav"))
                folder = os.path.dirname(sample)
                old = self.sidecar(
                    [("sample.wav", ["Sounds|Lead", "Character|Warm"])], folder=folder, name="old.xmp"
                )
                native = self.sidecar(
                    [("sample.wav", ["Type|One Shot"])], folder=folder, name="native.xmp"
                )
                tree = ET.parse(native)
                item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
                bag = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
                ET.SubElement(bag, f"{{{RDF}}}li").text = "Sounds|Lead"
                tree.write(native, encoding="utf-8")
                with open(old, "rb") as handle:
                    old_bytes = handle.read()

                if mode == "single":
                    plan = ableton_tags.prepare_edit([sample], "Sounds|Lead")
                else:
                    plan = ableton_tags.prepare_batch(
                        [sample], [ableton_tags.TagOperation("add", "Sounds|Lead")]
                    )
                plan.commit()
                with open(old, "rb") as handle:
                    self.assertEqual(old_bytes, handle.read())
                for path, other_tag in ((old, "Character|Warm"), (native, "Type|One Shot")):
                    root = ET.parse(path).getroot()
                    item = root.find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
                    tags = {
                        node.text
                        for node in item.findall("ablFR:keywords/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
                    }
                    self.assertIn("Sounds|Lead", tags)
                    self.assertIn(other_tag, tags)
                    self.assertEqual(
                        [], item.findall("ablFR:hideKeywords/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
                    )

    def test_duplicate_with_hidden_live_tags_is_not_merged(self):
        for hidden_index in (0, 1):
            with self.subTest(hidden_index=hidden_index):
                source = self.sample("source.wav")
                destination = self.sample("destination.wav")
                sidecar = self.sidecar([("source.wav", []), ("destination.wav", [])])
                tree = ET.parse(sidecar)
                items = tree.getroot().findall(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
                hidden = ET.SubElement(ET.SubElement(items[hidden_index], f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
                ET.SubElement(hidden, f"{{{RDF}}}li").text = "Sounds|Lead"
                tree.write(sidecar, encoding="utf-8")
                with open(sidecar, "rb") as handle:
                    before = handle.read()
                with self.assertRaisesRegex(ValueError, "hidden Live tags"):
                    ableton_tags.transfer_sample(source, destination, duplicate=True)
                self.assertTrue(os.path.isfile(source))
                self.assertTrue(os.path.isfile(destination))
                with open(sidecar, "rb") as handle:
                    self.assertEqual(before, handle.read())

    def test_move_log_undo_restores_hidden_live_tags(self):
        source = self.sample(os.path.join("incoming", "sample.wav"))
        sidecar = self.sidecar([("sample.wav", [])], folder=os.path.dirname(source))
        tree = ET.parse(sidecar)
        item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
        hidden = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
        ET.SubElement(hidden, f"{{{RDF}}}li").text = "Sounds|Lead"
        tree.write(sidecar, encoding="utf-8")
        destination = os.path.join(self.root, "library", "sample.wav")
        os.makedirs(os.path.dirname(destination))
        ableton_tags.transfer_sample(source, destination)
        with mock.patch.object(sorter_engine, "MOVE_LOG_DIR", os.path.join(self.root, "logs")):
            log = sorter_engine._new_move_log_path()
            os.makedirs(os.path.dirname(log), exist_ok=True)
            with open(log, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "source": source, "destination": destination,
                    "destination_identity": sorter_engine._file_identity(destination),
                }) + "\n")
            result = sorter_engine.undo_move_log(log)
        self.assertEqual(1, result["restored"], result["errors"])
        self.assertTrue(os.path.isfile(source))
        self.assertFalse(os.path.exists(destination))
        metadata = ableton_tags.read_sample_metadata([source, destination])
        self.assertEqual(["Sounds|Lead"], metadata[os.path.normcase(os.path.abspath(source))]["hidden_tags"])
        self.assertEqual([], metadata[os.path.normcase(os.path.abspath(destination))]["hidden_tags"])

    def test_move_preserves_existing_destination_hidden_metadata(self):
        source = self.sample(os.path.join("incoming", "sample.wav"))
        destination = os.path.join(self.root, "library", "sample.wav")
        os.makedirs(os.path.dirname(destination))
        source_sidecar = self.sidecar([("sample.wav", [])], folder=os.path.dirname(source))
        destination_sidecar = self.sidecar(
            [("sample.wav", []), ("other.wav", ["Character|Warm"])],
            folder=os.path.dirname(destination),
        )
        for sidecar, tag in ((source_sidecar, "Sounds|Lead"), (destination_sidecar, "Sounds|Bass")):
            tree = ET.parse(sidecar)
            item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
            hidden = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
            ET.SubElement(hidden, f"{{{RDF}}}li").text = tag
            tree.write(sidecar, encoding="utf-8")

        ableton_tags.transfer_sample(source, destination)
        metadata = ableton_tags.read_sample_metadata([source, destination])
        self.assertEqual([], metadata[os.path.normcase(os.path.abspath(source))]["hidden_tags"])
        self.assertEqual(
            ["Sounds|Bass", "Sounds|Lead"],
            metadata[os.path.normcase(os.path.abspath(destination))]["hidden_tags"],
        )
        self.assertEqual(
            ["Character|Warm"], ableton_tags.sample_tags(os.path.join(self.root, "library", "other.wav"))
        )

    def test_hidden_only_transfer_failure_restores_audio_and_metadata(self):
        source = self.sample(os.path.join("incoming", "sample.wav"))
        sidecar = self.sidecar([("sample.wav", [])], folder=os.path.dirname(source))
        tree = ET.parse(sidecar)
        item = tree.getroot().find(".//ablFR:items/rdf:Bag/rdf:li", ableton_tags.NAMESPACES)
        hidden = ET.SubElement(ET.SubElement(item, f"{{{LIVE}}}hideKeywords"), f"{{{RDF}}}Bag")
        ET.SubElement(hidden, f"{{{RDF}}}li").text = "Sounds|Lead"
        tree.write(sidecar, encoding="utf-8")
        with open(sidecar, "rb") as handle:
            before = handle.read()
        destination = os.path.join(self.root, "library", "sample.wav")
        os.makedirs(os.path.dirname(destination))
        write = ableton_tags._atomic_write
        count = 0

        def fail_second(path, data):
            nonlocal count
            count += 1
            if count == 2:
                raise PermissionError("locked")
            return write(path, data)

        with mock.patch.object(ableton_tags, "_atomic_write", side_effect=fail_second):
            with self.assertRaises(PermissionError):
                ableton_tags.transfer_sample(source, destination)
        self.assertTrue(os.path.isfile(source))
        self.assertFalse(os.path.exists(destination))
        with open(sidecar, "rb") as handle:
            self.assertEqual(before, handle.read())
        self.assertEqual([], ableton_tags.read_sample_metadata([destination])[
            os.path.normcase(os.path.abspath(destination))
        ]["hidden_tags"])

    def test_metadata_failure_rolls_back_audio_move_and_copy(self):
        source = self.sample("sample.wav")
        self.sidecar([("sample.wav", ["Sounds|Bass"])])
        for copy in (False, True):
            destination = os.path.join(self.root, "destination.wav")
            with mock.patch.object(ableton_tags.TagEdit, "commit", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    ableton_tags.transfer_sample(source, destination, copy=copy)
            self.assertTrue(os.path.isfile(source))
            self.assertFalse(os.path.exists(destination))
            self.assertEqual(["Sounds|Bass"], ableton_tags.sample_tags(source))

    def test_duplicate_merge_keeps_both_assignments_and_clears_source(self):
        source = self.sample("source.wav")
        destination = self.sample("destination.wav")
        self.sidecar([
            ("source.wav", ["Sounds|Source"]), ("destination.wav", ["Sounds|Destination"])
        ])
        ableton_tags.transfer_sample(source, destination, duplicate=True)
        self.assertFalse(os.path.exists(source))
        self.assertEqual([], ableton_tags.sample_tags(source))
        self.assertEqual(
            ["Sounds|Destination", "Sounds|Source"], ableton_tags.sample_tags(destination)
        )

    def test_invalid_manual_tags_cannot_write_sidecars(self):
        sample = self.sample("sample.wav")
        for tag in ("", "Sounds||Empty", "Sounds|", "a" * 241, "Sounds|bad\nline", "ableton:Sounds|No"):
            with self.subTest(tag=tag):
                with self.assertRaises(ValueError):
                    ableton_tags.prepare_edit([sample], tag)
        self.assertFalse(os.path.isdir(os.path.join(self.root, "Ableton Folder Info")))

    def test_unsupported_bags_abort_without_clearing_cached_tags(self):
        sample = self.sample("sample.wav")
        for element in ("items", "keywords"):
            with self.subTest(element=element):
                path = self.sidecar([("sample.wav", ["Sounds|Keep"])])
                sorter_engine.index_existing_library(self.root)
                tree = ET.parse(path)
                node = tree.getroot().find(f".//ablFR:{element}/rdf:Bag", ableton_tags.NAMESPACES)
                node.tag = f"{{{RDF}}}Seq"
                tree.write(path, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Unsupported"):
                    sorter_engine.index_existing_library(self.root)
                with self.assertRaisesRegex(ValueError, "Unsupported"):
                    ableton_tags.prepare_edit([sample], "New")
                self.assertEqual(["Sounds|Keep"], sorter_engine.get_indexed_asset(sample)["ableton_tags"])

    def test_same_file_and_missing_duplicate_abort_without_removing_source(self):
        source = self.sample("source.wav")
        for destination, duplicate in (
            (source, False), (source, True),
            (os.path.join(self.root, "missing.wav"), True),
        ):
            with self.subTest(destination=destination, duplicate=duplicate):
                with self.assertRaises(ValueError):
                    ableton_tags.transfer_sample(source, destination, duplicate=duplicate)
                self.assertTrue(os.path.isfile(source))

    def test_cross_volume_move_and_failed_save_restore_audio(self):
        source = self.sample("source.wav")
        self.sidecar([("source.wav", ["Sounds|Source"])])
        destination = os.path.join(self.root, "other-volume", "destination.wav")
        os.makedirs(os.path.dirname(destination))
        with mock.patch.object(ableton_tags.os, "rename", side_effect=OSError(errno.EXDEV, "cross-device")):
            with mock.patch.object(ableton_tags.TagEdit, "commit", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    ableton_tags.transfer_sample(source, destination)
            self.assertTrue(os.path.isfile(source))
            self.assertFalse(os.path.exists(destination))
            ableton_tags.transfer_sample(source, destination)
        self.assertFalse(os.path.exists(source))
        self.assertEqual(["Sounds|Source"], ableton_tags.sample_tags(destination))
        self.assertEqual([], ableton_tags.sample_tags(source))

    def test_duplicate_merge_failure_restores_source_and_both_tag_sets(self):
        source = self.sample("source.wav")
        destination = self.sample("destination.wav")
        self.sidecar([
            ("source.wav", ["Sounds|Source"]), ("destination.wav", ["Sounds|Destination"])
        ])
        with mock.patch.object(ableton_tags.TagEdit, "commit", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                ableton_tags.transfer_sample(source, destination, duplicate=True)
        with open(source, "rb") as handle:
            self.assertEqual(b"unchanged audio", handle.read())
        self.assertEqual(["Sounds|Source"], ableton_tags.sample_tags(source))
        self.assertEqual(["Sounds|Destination"], ableton_tags.sample_tags(destination))

    def test_failed_rollback_reports_backup_and_continues_other_restores(self):
        samples = [self.sample(os.path.join(folder, "sample.wav")) for folder in ("A", "B", "C")]
        for sample in samples:
            self.sidecar([("sample.wav", ["Sounds|Original"])], folder=os.path.dirname(sample))
        plan = ableton_tags.prepare_edit(samples, "Planned")
        write = ableton_tags._atomic_write
        count = 0
        def fail_save_and_first_restore(path, data):
            nonlocal count
            count += 1
            if count in (3, 4):
                raise PermissionError("locked")
            return write(path, data)
        with mock.patch.object(ableton_tags, "_atomic_write", side_effect=fail_save_and_first_restore):
            with self.assertRaisesRegex(OSError, r"rollback incomplete:.*Backups:.*\.bak"):
                plan.commit()
        self.assertEqual(["Sounds|Original"], ableton_tags.sample_tags(samples[0]))
        self.assertEqual(["Sounds|Original", "Sounds|Planned"], ableton_tags.sample_tags(samples[1]))
        self.assertEqual(["Sounds|Original"], ableton_tags.sample_tags(samples[2]))


if __name__ == "__main__":
    unittest.main()
