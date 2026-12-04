import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

import live_catalog
import sorter_engine


class LiveCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / "Live-files-test.db"
        connection = sqlite3.connect(self.database)
        try:
            connection.executescript(
                "CREATE TABLE files(file_id INTEGER, parent_id INTEGER, name TEXT, file_type INTEGER DEFAULT 0);"
                "CREATE TABLE keywords(file_id INTEGER, keyw_id INTEGER, is_auto INTEGER);"
                "CREATE TABLE metadata(file_id INTEGER, key INTEGER, value_id INTEGER);"
                "CREATE TABLE metadata_values(id INTEGER, value TEXT);"
            )
            root = os.path.abspath(os.sep)
            connection.executemany("INSERT INTO files(file_id,parent_id,name) VALUES (?, ?, ?)", [
                (1, 0, root), (2, 1, "Core Library"), (3, 2, "same.wav"),
                (4, 1, "Packs"), (5, 4, "same.wav"), (6, 0, "<keywords>"),
                (7, 6, "Sounds"), (8, 7, "Bass"), (9, 8, "Synth Bass"),
                (10, 4, "plain.wav"),
                (11, 6, "Genres"), (12, 11, "Hip Hop"), (13, 11, "Unused"),
            ])
            connection.executemany("INSERT INTO keywords VALUES (?, ?, ?)", [
                (3, 9, 1), (5, 8, 0)
            ])
            connection.execute("INSERT INTO metadata_values VALUES (1, 'Genres|Hip Hop')")
            connection.execute("INSERT INTO metadata VALUES (3, 1264941431, 1)")
            connection.commit()
        finally:
            connection.close()

    def test_reads_sources_exact_paths_and_genres_without_writing(self):
        before = hashlib.sha256(self.database.read_bytes()).digest()
        with mock.patch.object(sorter_engine, "_asset_index_connection", side_effect=AssertionError("Must not use manager index")):
            samples = live_catalog.read_catalog(self.database)
        self.assertEqual(3, len(samples))
        genres = [sample for sample in samples if "Genres|Hip Hop" in sample.tags]
        self.assertEqual(1, len(genres))
        self.assertEqual(("Sounds|Bass|Synth Bass",), genres[0].automatic)
        self.assertEqual((), genres[0].non_auto)
        non_auto = [sample for sample in samples if sample.non_auto]
        self.assertEqual(1, len(non_auto))
        self.assertNotEqual(genres[0].path, non_auto[0].path)
        self.assertEqual(before, hashlib.sha256(self.database.read_bytes()).digest())

    def test_catalog_read_can_be_cancelled_without_changing_database(self):
        before = hashlib.sha256(self.database.read_bytes()).digest()
        with self.assertRaises(live_catalog.CatalogCancelled):
            live_catalog.read_catalog(self.database, cancel=lambda: True)
        self.assertEqual(before, hashlib.sha256(self.database.read_bytes()).digest())

    def test_vocabulary_includes_unused_tags_and_catalog_includes_non_audio_items(self):
        connection = sqlite3.connect(self.database)
        try:
            for file_id, name, code in (
                (20, "rack.adg", "adg-"), (21, "clip.alc", "alc-"),
                (22, "notes.mid", "midi"), (23, "swing.agr", "agr-"),
                (24, "scale.ascl", "scl-"), (25, "device.amxd", "amp-")
            ):
                connection.execute(
                    "INSERT INTO files VALUES (?, 4, ?, ?)", (file_id, name, int.from_bytes(code.encode(), "big"))
                )
                connection.execute("INSERT INTO keywords VALUES (?, 12, 0)", (file_id,))
            connection.commit()
        finally:
            connection.close()
        self.assertIn("Genres|Unused", live_catalog.read_vocabulary(self.database))
        self.assertEqual(3, len(live_catalog.read_catalog(self.database)))
        items = live_catalog.read_catalog(self.database, include_other_items=True)
        self.assertEqual(9, len(items))
        self.assertEqual(
            {"Audio", "Rack", "Clip", "MIDI", "Groove", "Tuning", "Max device"},
            {item.item_type for item in items}
        )
        racks = [item for item in items if item.item_type == "Rack" and "Genres|Hip Hop" in item.tags]
        self.assertEqual(1, len(racks))
        self.assertTrue(racks[0].path.endswith("rack.adg"))

    def test_vocabulary_rejects_referenced_keyword_with_incomplete_hierarchy(self):
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("UPDATE files SET parent_id=999 WHERE file_id=8")
            connection.commit()
        finally:
            connection.close()

        with self.assertRaisesRegex(ValueError, "Incomplete Live catalog vocabulary hierarchy"):
            live_catalog.read_vocabulary(self.database)

    def test_additional_hierarchy_and_browser_fields_preserve_provenance(self):
        connection = sqlite3.connect(self.database)
        try:
            for index, (key, value) in enumerate((
                ("CKey", "Sounds|Bass"), ("IKey", "Devices|Generative"),
                ("HKey", "Character|Bright"), ("DvTy", "Instrument"),
                ("MxTy", "Max Note Generator"),
                ("UKey", "My Group|User label"),
            ), start=10):
                connection.execute("INSERT INTO metadata_values VALUES (?, ?)", (index, value))
                connection.execute(
                    "INSERT INTO metadata VALUES (3, ?, ?)", (int.from_bytes(key.encode(), "big"), index)
                )
            connection.commit()
        finally:
            connection.close()
        items = live_catalog.read_catalog(self.database)
        item = next(item for item in items if item.path.endswith(os.path.join("Core Library", "same.wav")))
        self.assertIn("Devices|Generative", item.additional)
        self.assertIn("IKey: Devices|Generative", item.metadata_details)
        self.assertNotIn("Character|Bright", item.additional)
        self.assertIn("HKey: Character|Bright", item.metadata_details)
        vocabulary = live_catalog.read_vocabulary(self.database)
        self.assertIn("Devices|Generative", vocabulary)
        self.assertIn("Character|Bright", vocabulary)
        self.assertIn("My Group|User label", vocabulary)
        self.assertIn("UKey: My Group|User label", item.metadata_details)
        self.assertNotIn("File extension|WAV", vocabulary)
        self.assertNotIn("Function|Instrument", vocabulary)
        self.assertNotIn("MIDI Tools|Generator", vocabulary)
        self.assertEqual((), item.non_auto)
        self.assertIn("File extension|WAV", item.fields)
        self.assertIn("Function|Instrument", item.fields)
        self.assertIn("MIDI Tools|Generator", item.fields)
        self.assertIn("DvTy: Instrument", item.metadata_details)
        self.assertIn("MxTy: Max Note Generator", item.metadata_details)
        self.assertNotIn("File extension|WAV", item.factory)
        self.assertFalse(any(tag.startswith("Format|") for tag in item.fields))

    def test_device_fields_match_live_labels_without_guessing_format_from_preset_extension(self):
        examples = (
            ("native.adv", "adv-", "Instrument", "device:ableton:instr:Operator", None, "Ableton"),
            ("rack.adg", "adg-", "Audio Effect", "device:ableton:audiofx:AudioEffectGroupDevice", None, "Ableton"),
            ("max-preset.adv", "adv-", "Midi Effect", "device:ableton:midifx:MxDeviceMidiEffect", None, "Max for Live"),
            ("max-instrument.adv", "adv-", "Instrument", "device:ableton:instr:MxDeviceInstrument", None, "Max for Live"),
            ("max-audio.adv", "adv-", "Audio Effect", "device:ableton:audiofx:MxDeviceAudioEffect", None, "Max for Live"),
            ("max-ref.adv", "adv-", "Instrument", "device:m4l:instr:pack@example", None, "Max for Live"),
            ("generator.amxd", "amp-", None, None, "Max Note Generator", "Max for Live"),
            ("transform.amxd", "amp-", None, None, "Max Note Transformation", "Max for Live"),
            ("unknown.adv", "adv-", None, None, None, None),
            ("external.adv", "adv-", "Instrument", "device:vst3:example", None, None),
            ("clip.alc", "alc-", None, "device:ableton:instr:Operator", None, None),
        )
        connection = sqlite3.connect(self.database)
        try:
            for file_id, (name, code, function, device_class, midi_tool, _format) in enumerate(examples, 20):
                connection.execute(
                    "INSERT INTO files VALUES (?, 4, ?, ?)", (file_id, name, int.from_bytes(code.encode(), "big"))
                )
                for offset, (key, value) in enumerate((("DvTy", function), ("DvCI", device_class), ("MxTy", midi_tool))):
                    if value is not None:
                        value_id = file_id * 10 + offset
                        connection.execute("INSERT INTO metadata_values VALUES (?, ?)", (value_id, value))
                        connection.execute("INSERT INTO metadata VALUES (?, ?, ?)", (
                            file_id, int.from_bytes(key.encode(), "big"), value_id
                        ))
            connection.commit()
        finally:
            connection.close()
        before = hashlib.sha256(self.database.read_bytes()).digest()
        items = live_catalog.read_catalog(self.database, include_other_items=True)
        by_name = {os.path.basename(item.path): item for item in items}
        for name, _code, function, device_class, midi_tool, device_format in examples:
            with self.subTest(name=name):
                item = by_name[name]
                formats = tuple(tag for tag in item.fields if tag.startswith("Format|"))
                self.assertEqual((f"Format|{device_format}",) if device_format else (), formats)
                self.assertIn(f"File extension|{name.split('.')[-1].upper()}", item.fields)
                if function:
                    self.assertIn(f"Function|{'MIDI Effect' if function == 'Midi Effect' else function}", item.fields)
                    self.assertIn(f"DvTy: {function}", item.metadata_details)
                if device_class:
                    self.assertIn(f"DvCI: {device_class}", item.metadata_details)
                if midi_tool:
                    self.assertIn(f"MIDI Tools|{'Generator' if midi_tool == 'Max Note Generator' else 'Transformation'}", item.fields)
                self.assertFalse(any(tag.startswith("Device type|") for tag in item.tags))
        combined = [
            item for item in items
            if {"Function|MIDI Effect", "Format|Max for Live"} <= set(item.fields)
        ]
        self.assertEqual(["max-preset.adv"], [os.path.basename(item.path) for item in combined])
        self.assertEqual(before, hashlib.sha256(self.database.read_bytes()).digest())

    def test_unknown_device_field_values_report_unsupported_schema(self):
        for key in ("DvTy", "MxTy"):
            with self.subTest(key=key):
                connection = sqlite3.connect(self.database)
                try:
                    connection.execute("DELETE FROM metadata WHERE file_id=3 AND key<>1264941431")
                    connection.execute("INSERT OR REPLACE INTO metadata_values VALUES (30, 'Future unknown value')")
                    connection.execute("INSERT INTO metadata VALUES (3, ?, 30)", (int.from_bytes(key.encode(), "big"),))
                    connection.commit()
                finally:
                    connection.close()
                with self.assertRaisesRegex(ValueError, "Unsupported Live catalog browser field"):
                    live_catalog.read_catalog(self.database)

    def test_unknown_schema_and_bad_hierarchy_are_errors_not_empty_success(self):
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("UPDATE files SET parent_id=3 WHERE file_id=2")
            connection.commit()
        finally:
            connection.close()
        with self.assertRaisesRegex(ValueError, "Cycle"):
            live_catalog.read_catalog(self.database)
        missing = Path(self.temporary.name) / "missing.db"
        with self.assertRaises(sqlite3.Error):
            live_catalog.read_catalog(missing)
        self.assertFalse(missing.exists())
