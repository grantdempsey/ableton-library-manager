import copy
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest import mock

import sorter_engine
import serum_presets
import library_jobs


class ImmediateWindow:
    def after(self, _delay, callback):
        callback()


class PresetRoutingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = temporary.name
        self.user_folder = os.path.join("Serum 2 Presets", "Presets", "User")
        for name in (
            "BPM_RANGES", "DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS",
            "IGNORED_DIRECTORIES", "SMART_LEARNING_ENABLED", "LEARNING_COUNTS",
            "LEARNED_RULE_CANDIDATES", "RULE_METADATA", "LOOP_LAYOUT",
            "LOOP_ROLE_HINTS", "LOOP_ROLE_CANDIDATES",
        ):
            patcher = mock.patch.object(
                sorter_engine, name, copy.deepcopy(getattr(sorter_engine, name))
            )
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (
            ("CONFIG_FILE", os.path.join(self.root, "config.json")),
            ("ASSET_INDEX_FILE", os.path.join(self.root, "assets.db")),
            ("CONFIG_BACKUP_DIR", os.path.join(self.root, "backups")),
            ("MOVE_LOG_DIR", os.path.join(self.root, "logs")),
        ):
            patcher = mock.patch.object(sorter_engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        jobs = mock.patch.object(
            library_jobs, "coordinator",
            library_jobs.LibraryJobCoordinator(Path(self.root) / "library_jobs.lock"),
        )
        jobs.start()
        self.addCleanup(jobs.stop)
        sorter_engine.load_external_config()

    def run_sorter(self, source, destination, *, preview_only=False, copy_mode=False):
        completed = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            source, destination, ImmediateWindow(), lambda _message: None,
            lambda _stats, _mode: completed.set(),
            preview_only=preview_only, copy_mode=copy_mode,
            smart_learning_enabled=False,
        )

        def finish():
            sorter.cancel()
            if sorter.worker_thread is not None:
                sorter.worker_thread.join(30)
                self.assertFalse(sorter.worker_thread.is_alive(), "sorter cleanup did not finish")

        self.addCleanup(finish)
        sorter.start_parallel_sort()
        self.assertIsNotNone(sorter.worker_thread)
        sorter.worker_thread.join(30)
        self.assertFalse(sorter.worker_thread.is_alive(), "sorter did not finish")
        self.assertTrue(completed.is_set(), "sorter did not report completion")
        self.assertEqual([], sorter.operation_errors)
        self.assertEqual(0, sorter.stats["Errors/Skipped Files"])
        return sorter

    def test_serum_presets_preview_copy_and_move_to_serum_folder(self):
        source = os.path.join(self.root, "incoming", "Synth Presets")
        destination = os.path.join(self.root, "library")
        os.makedirs(source)
        filenames = (
            "ATYYA_Bousy Flutter.SerumPreset",
            "ATYYA_Burrow.serumpreset",
            "ATYYA_Choppah.SERUMPRESET",
        )
        for filename in filenames:
            with open(os.path.join(source, filename), "wb") as handle:
                handle.write(filename.encode("ascii"))

        preview = self.run_sorter(source, destination, preview_only=True)
        self.assertEqual(len(filenames), len(preview.preview_records))
        for record in preview.preview_records:
            self.assertEqual(os.path.join(destination, self.user_folder, "Unsorted", "ATYYA"), record["destination"])
            self.assertEqual("file_extension", record["reason"])
            self.assertEqual(0.90, record["confidence"])
        self.assertFalse(os.path.exists(destination))

        for copy_mode in (True, False):
            with self.subTest(copy_mode=copy_mode):
                target = os.path.join(destination, "copy" if copy_mode else "move")
                sorter = self.run_sorter(source, target, copy_mode=copy_mode)
                self.assertEqual(
                    len(filenames), sorter.stats["Synth Presets & Wavetables (.fxp, .vital)"]
                )
                self.assertEqual(0, sorter.stats["Native Live Racks (.adg, .amxd, .alc, .adv)"])
                for filename in filenames:
                    with open(os.path.join(target, self.user_folder, "Unsorted", "ATYYA", filename), "rb") as handle:
                        self.assertEqual(filename.encode("ascii"), handle.read())
                    self.assertEqual(copy_mode, os.path.exists(os.path.join(source, filename)))

    def test_extension_routing_wins_over_flat_and_nested_sound_rules(self):
        sorter_engine.DRUM_KEYWORDS = {"kick": "Kicks", "shaker": "Percussion/Shakers"}
        source = os.path.join(self.root, "incoming")
        destination = os.path.join(self.root, "library")
        os.makedirs(source)
        cases = {
            "kick.SerumPreset": os.path.join(self.user_folder, "Unsorted", "Loose Presets"),
            "shaker.SerumPreset": os.path.join(self.user_folder, "Unsorted", "Loose Presets"),
            "shaker.fxp": os.path.join(self.user_folder, "Unsorted", "Loose Presets"),
            "shaker.fxb": "Serum Banks",
            "shaker.adg": "Live Instrument Racks",
            "shaker.amxd": "Max For Live Devices",
            "shaker.mid": "Midi",
            "shaker.wav": os.path.join("Samples", "One-Shots", "Percussion", "Shakers"),
        }
        for filename in cases:
            with open(os.path.join(source, filename), "wb") as handle:
                handle.write(b"preset")
        preview = self.run_sorter(source, destination, preview_only=True)
        records = {record["filename"]: record for record in preview.preview_records}
        self.assertEqual(set(cases), set(records))
        for filename, folder in cases.items():
            with self.subTest(filename=filename):
                self.assertEqual(os.path.join(destination, folder), records[filename]["destination"])
                self.assertEqual(
                    "filename_override" if filename.endswith(".wav") else "file_extension",
                    records[filename]["reason"],
                )
                self.assertEqual(
                    folder.replace(os.sep, "/"),
                    sorter_engine.explain_filename(filename)["destination"],
                )

    def test_missing_serum_default_can_be_restored_without_overwriting_custom_rules(self):
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        data["SYNTH_EXTS"].pop(".serumpreset", None)
        data["SYNTH_EXTS"][".fxp"] = "Custom FXP"
        sorter_engine._write_config(data)
        sorter_engine.load_external_config()
        missing = sorter_engine.missing_default_rules()
        self.assertEqual(serum_presets.USER_FOLDER, missing["SYNTH_EXTS"][".serumpreset"])
        self.assertNotIn(".fxp", missing["SYNTH_EXTS"])
        data["SYNTH_EXTS"].update(missing["SYNTH_EXTS"])
        sorter_engine._write_config(data)
        sorter_engine.load_external_config()
        self.assertEqual("Custom FXP", sorter_engine.SYNTH_EXTS[".fxp"])
        self.assertEqual(
            serum_presets.USER_FOLDER + "/Unsorted/ATYYA",
            sorter_engine.explain_filename("ATYYA_Currents.SerumPreset")["destination"],
        )

    def test_organize_recovers_misplaced_serum_presets_and_can_undo(self):
        library = os.path.join(self.root, "library")
        misplaced = os.path.join(library, "Live Instrument Racks", "ATYYA_Currents.SerumPreset")
        for folder, filename in (
            ("Live Instrument Racks", "ATYYA_Currents.SerumPreset"),
            ("Live Instrument Racks", "Serum Rack.adg"),
            ("Live Instrument Racks", "Other.fxp"),
            (os.path.join(self.user_folder, "Unsorted", "Loose Presets"), "Already Sorted.SerumPreset"),
        ):
            directory = os.path.join(library, folder)
            os.makedirs(directory, exist_ok=True)
            with open(os.path.join(directory, filename), "wb") as handle:
                handle.write(filename.encode("ascii"))
        preview = self.run_sorter(library, library, preview_only=True)
        target = os.path.join(library, self.user_folder, "Unsorted", "ATYYA")
        self.assertEqual(1, len(preview.preview_records))
        self.assertEqual(misplaced, preview.preview_records[0]["source"])
        self.assertEqual(target, preview.preview_records[0]["destination"])
        self.assertTrue(os.path.exists(misplaced))

        moved = self.run_sorter(library, library)
        destination = os.path.join(target, os.path.basename(misplaced))
        self.assertFalse(os.path.exists(misplaced))
        with open(destination, "rb") as handle:
            self.assertEqual(b"ATYYA_Currents.SerumPreset", handle.read())
        self.assertTrue(os.path.exists(os.path.join(library, "Live Instrument Racks", "Serum Rack.adg")))
        self.assertTrue(os.path.exists(os.path.join(library, "Live Instrument Racks", "Other.fxp")))
        self.assertEqual([], self.run_sorter(library, library, preview_only=True).preview_records)
        undo = sorter_engine.undo_move_log(moved.move_log_path)
        self.assertEqual(1, undo["restored"])
        self.assertEqual([], undo["errors"])
        self.assertTrue(os.path.exists(misplaced))

    @staticmethod
    def write_rack(path, device):
        import gzip
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with gzip.open(path, "wb") as handle:
            handle.write(
                b'<?xml version="1.0" encoding="UTF-8"?>\n<Ableton MajorVersion="5">\n'
                b"\t<GroupDevicePreset>\n\t\t<OverwriteProtectionNumber Value=\"2816\" />\n"
                b"\t\t<Device>\n\t\t\t<" + device + b' Id="0">\n\t\t\t</' + device + b">\n"
                b"\t\t</Device>\n\t</GroupDevicePreset>\n</Ableton>\n"
            )

    def test_organize_files_racks_by_their_type_and_can_undo(self):
        library = os.path.join(self.root, "library")
        flat = os.path.join(library, "Live Instrument Racks")
        effect = os.path.join(flat, "Wash.adg")
        instrument = os.path.join(flat, "Keys.adg")
        unreadable = os.path.join(flat, "Broken.adg")
        own_folder = os.path.join(library, "Presets", "Instruments", "Drum Rack", "My Kits", "Kit.adg")
        self.write_rack(effect, b"AudioEffectGroupDevice")
        self.write_rack(instrument, b"InstrumentGroupDevice")
        self.write_rack(own_folder, b"DrumGroupDevice")
        with open(unreadable, "wb") as handle:
            handle.write(b"not a rack")

        preview = self.run_sorter(library, library, preview_only=True)
        planned = {record["source"]: record for record in preview.preview_records}
        self.assertEqual({effect, instrument}, set(planned))
        self.assertEqual(
            os.path.join(library, "Presets", "Audio Effects", "Audio Effect Rack"),
            planned[effect]["destination"],
        )
        self.assertEqual(
            os.path.join(library, "Presets", "Instruments", "Instrument Rack", "Keys & Piano"),
            planned[instrument]["destination"],
        )
        self.assertEqual("rack_type", planned[effect]["reason"])

        moved = self.run_sorter(library, library)
        self.assertTrue(os.path.exists(
            os.path.join(library, "Presets", "Audio Effects", "Audio Effect Rack", "Wash.adg")))
        self.assertTrue(os.path.exists(unreadable))
        self.assertTrue(os.path.exists(own_folder))
        self.assertEqual([], self.run_sorter(library, library, preview_only=True).preview_records)
        undo = sorter_engine.undo_move_log(moved.move_log_path)
        self.assertEqual(2, undo["restored"])
        self.assertTrue(os.path.exists(effect) and os.path.exists(instrument))

    def test_racks_get_one_clear_use_folder_and_never_guess(self):
        import live_racks
        effect, instrument = "AudioEffectGroupDevice", "InstrumentGroupDevice"
        self.assertEqual(("Vocals", "name"), live_racks.rack_use(effect, "VOX - Delay and sit on top.adg"))
        self.assertEqual("Reverb & Delay", live_racks.rack_use(effect, "Delay - creates chords.adg")[0])
        self.assertEqual("Bass", live_racks.rack_use(instrument, "BA_ReeseBass_Skysia.adg")[0])
        self.assertEqual("FX & Textures", live_racks.rack_use(instrument, "NOISE FX - Big subs 1.adg")[0])
        self.assertIsNone(live_racks.rack_use(instrument, "SERUM BASS PLUCK RACK.adg")[0])
        self.assertIsNone(live_racks.rack_use(effect, "Liposuction.adg")[0])
        self.assertIsNone(live_racks.rack_use("DrumGroupDevice", "Bass Kit.adg")[0])
        self.assertEqual(
            ("Pads", "Live tags"),
            live_racks.rack_use(instrument, "Velvet Skies.adg", ["Sounds|Pad|Ambient Pad"]),
        )
        self.assertIsNone(live_racks.rack_use(instrument, "Big Bass.adg", ["Sounds|Pad"])[0])

    def test_racks_at_the_rack_folder_move_into_a_clear_use_folder_but_subfolders_stay(self):
        library = os.path.join(self.root, "library")
        rack_root = os.path.join(library, "Presets", "Audio Effects", "Audio Effect Rack")
        loose = os.path.join(rack_root, "VOX - Space.adg")
        unclear = os.path.join(rack_root, "Liposuction.adg")
        mine = os.path.join(rack_root, "Favourites", "Reverb - Big.adg")
        for path in (loose, unclear, mine):
            self.write_rack(path, b"AudioEffectGroupDevice")

        preview = self.run_sorter(library, library, preview_only=True)
        self.assertEqual(
            [(loose, os.path.join(rack_root, "Vocals"))],
            [(record["source"], record["destination"]) for record in preview.preview_records],
        )
        moved = self.run_sorter(library, library)
        self.assertTrue(os.path.exists(os.path.join(rack_root, "Vocals", "VOX - Space.adg")))
        self.assertTrue(os.path.exists(unclear) and os.path.exists(mine))
        self.assertEqual([], self.run_sorter(library, library, preview_only=True).preview_records)
        self.assertEqual(1, sorter_engine.undo_move_log(moved.move_log_path)["restored"])
        self.assertTrue(os.path.exists(loose))

    def test_live_sounds_tag_files_an_instrument_rack_by_use(self):
        import ableton_tags
        library = os.path.join(self.root, "library")
        rack = os.path.join(library, "Live Instrument Racks", "Velvet Skies.adg")
        self.write_rack(rack, b"InstrumentGroupDevice")
        ableton_tags.prepare_edit([rack], "Sounds|Pad").commit()
        preview = self.run_sorter(library, library, preview_only=True)
        self.assertEqual(
            os.path.join(library, "Presets", "Instruments", "Instrument Rack", "Pads"),
            preview.preview_records[0]["destination"],
        )

    def test_import_files_racks_by_type_unless_a_custom_rack_folder_is_set(self):
        source = os.path.join(self.root, "incoming")
        destination = os.path.join(self.root, "library")
        self.write_rack(os.path.join(source, "Arp.adg"), b"MidiEffectGroupDevice")
        preview = self.run_sorter(source, destination, preview_only=True)
        self.assertEqual(
            os.path.join(destination, "Presets", "MIDI Effects", "MIDI Effect Rack"),
            preview.preview_records[0]["destination"],
        )
        sorter_engine.NATIVE_EXTS[".adg"] = "My Racks"
        preview = self.run_sorter(source, destination, preview_only=True)
        self.assertEqual(os.path.join(destination, "My Racks"), preview.preview_records[0]["destination"])

    def test_recovery_honors_custom_serum_destination(self):
        library = os.path.join(self.root, "library")
        directory = os.path.join(library, "Live Instrument Racks", "Nested")
        os.makedirs(directory)
        filename = "shaker.SERUMPRESET"
        with open(os.path.join(directory, filename), "wb") as handle:
            handle.write(b"preset")
        sorter_engine.SYNTH_EXTS[".serumpreset"] = "Custom Serum"
        preview = self.run_sorter(library, library, preview_only=True)
        self.assertEqual(1, len(preview.preview_records))
        self.assertEqual(
            os.path.join(library, "Custom Serum"), preview.preview_records[0]["destination"]
        )
        self.assertEqual("file_extension", preview.preview_records[0]["reason"])

    def test_loose_presets_migrate_by_prefix_without_touching_serum_resources(self):
        library = os.path.join(self.root, "library")
        loose = os.path.join(library, "Serum Presets")
        os.makedirs(loose)
        resources = os.path.join(library, "Serum 2 Presets")
        protected = (
            os.path.join("Presets", "Factory", "Bass", "BS Factory.SerumPreset"),
            os.path.join("Presets", "User", "Bass", "Loose Presets", "BS Existing.fxp"),
            os.path.join("Tables", "User", "wavetable.wav"),
            os.path.join("Samples", "User", "kick.wav"),
            os.path.join("LFO Shapes", "User", "shape.lfo"),
        )
        for relative in protected:
            path = os.path.join(resources, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"unchanged")
        empty_resource = os.path.join(resources, "Curves", "User")
        os.makedirs(empty_resource)
        cases = {
            "808 - Alien.fxp": "Bass",
            "ARP - Arcade.fxp": "Arp",
            "BS Growl.fxp": "Bass",
            "CH - Chord.fxp": "Chord",
            "FX_Impact.fxp": "FX",
            "KEYS Piano.fxp": "Keys",
            "LD Lead.fxp": "Lead",
            "PD Soft.fxp": "Pad",
            "PL Bright.fxp": "Pluck",
            "SEQ - Pattern.fxp": "Sequence",
            "SYN_Saw.fxp": "Synth",
            "ATYYA_Bossy Flutter.SerumPreset": "Unsorted",
            "SAVEJ - BASS PLUCK.SerumPreset": "Unsorted",
            "Plucky Bass.fxp": "Bass",
        }
        for filename in cases:
            with open(os.path.join(loose, filename), "wb") as handle:
                handle.write(filename.encode("ascii"))

        preview = self.run_sorter(library, library, preview_only=True)
        records = {record["filename"]: record for record in preview.preview_records}
        self.assertEqual(set(cases), set(records))
        for filename, category in cases.items():
            pack = ("ATYYA" if filename.startswith("ATYYA") else
                    "SAVEJ" if filename.startswith("SAVEJ") else "Loose Presets")
            self.assertEqual(
                os.path.normpath(os.path.join(library, self.user_folder, category, pack)),
                records[filename]["destination"],
            )
        moved = self.run_sorter(library, library)
        for filename, category in cases.items():
            pack = ("ATYYA" if filename.startswith("ATYYA") else
                    "SAVEJ" if filename.startswith("SAVEJ") else "Loose Presets")
            path = os.path.normpath(os.path.join(library, self.user_folder, category, pack, filename))
            with open(path, "rb") as handle:
                self.assertEqual(filename.encode("ascii"), handle.read())
            self.assertFalse(os.path.exists(os.path.join(loose, filename)))
        for relative in protected:
            with open(os.path.join(resources, relative), "rb") as handle:
                self.assertEqual(b"unchanged", handle.read())
        self.assertTrue(os.path.isdir(empty_resource))
        self.assertEqual([], self.run_sorter(library, library, preview_only=True).preview_records)
        undo = sorter_engine.undo_move_log(moved.move_log_path)
        self.assertEqual(len(cases), undo["restored"])
        self.assertEqual([], undo["errors"])

    def test_user_presets_sort_by_metadata_folder_and_name_without_editing_bytes(self):
        library = Path(self.root) / "library"
        user = library / self.user_folder
        metadata = json.dumps({"tags": ["Bass", "Wavetable", "Mono"]}).encode("utf-8")
        native = b"XferJson\0" + struct.pack("<II", len(metadata), 0) + metadata + b"opaque-state"
        cases = {
            user / "Example Pack" / "Atmosphere.SerumPreset": (native, "Bass/Example Pack"),
            user / "Example Pack" / "Lead" / "Unlabeled.fxp": (b"preset", "Lead/Example Pack"),
            user / "Unsorted" / "SAVEJ NEUROBASS Growl.fxp": (b"preset", "Bass/SAVEJ"),
            user / "Unsorted" / "ATYYA_Mystery.SerumPreset": (b"preset", "Unsorted/ATYYA"),
            user / "Bass" / "Example Pack" / "LD Bright.fxp": (b"preset", "Lead/Example Pack"),
            user / "Unsorted" / "Black Octopus" / "SQ Triple Threat.fxp": (b"preset", "Sequence/Black Octopus"),
            user / "Unsorted" / "Example Pack" / "BA Deep.fxp": (b"preset", "Bass/Example Pack"),
            user / "Example Pack" / "Textures" / "Unlabeled.fxp": (b"preset", "Texture/Example Pack"),
        }
        for source, (contents, _folder) in cases.items():
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(contents)
        factory = library / "Serum 2 Presets" / "Presets" / "Factory" / "BS Factory.fxp"
        factory.parent.mkdir(parents=True)
        factory.write_bytes(b"factory")
        preview = self.run_sorter(str(library), str(library), preview_only=True)
        self.assertEqual(set(map(str, cases)), {record["source"] for record in preview.preview_records})
        for record in preview.preview_records:
            contents, folder = cases[Path(record["source"])]
            self.assertEqual(user / folder, Path(record["destination"]))
            self.assertEqual(contents, Path(record["source"]).read_bytes())
        moved = self.run_sorter(str(library), str(library))
        for source, (contents, folder) in cases.items():
            self.assertFalse(source.exists())
            self.assertEqual(contents, (user / folder / source.name).read_bytes())
        self.assertEqual(b"factory", factory.read_bytes())
        self.assertEqual([], self.run_sorter(str(library), str(library), preview_only=True).preview_records)
        self.assertEqual(len(cases), sorter_engine.undo_move_log(moved.move_log_path)["restored"])
        for source, (contents, _folder) in cases.items():
            self.assertEqual(contents, source.read_bytes())

    def test_nested_pack_subfolders_are_flattened_to_pack_root(self):
        source = Path(self.root) / self.user_folder / "Example Pack" / "Bass" / "Subbank"
        source.mkdir(parents=True)
        preset = source / "Deep Bass.fxp"
        preset.write_bytes(b"preset")

        preview = self.run_sorter(self.root, self.root, preview_only=True)

        self.assertEqual(1, len(preview.preview_records))
        self.assertEqual(
            Path(self.root) / self.user_folder / "Bass" / "Example Pack",
            Path(preview.preview_records[0]["destination"]),
        )

    def test_deep_user_presets_are_flattened_with_collisions_and_undo(self):
        library = Path(self.root) / "library"
        user = library / self.user_folder
        files = (
            user / "Unsorted" / "Black Octopus" / "Toolbox Vol 2" / "PRESETS" / "SQ Triple Threat.fxp",
            user / "Unsorted" / "Black Octopus" / "Another Pack" / "PRESETS" / "SQ Triple Threat.fxp",
        )
        for index, path in enumerate(files):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"preset {index}".encode())
        resource = files[0].parent / "dependent sample.wav"
        resource.write_bytes(b"resource")
        unrelated = library / "Other" / "a" / "b" / "c" / "d" / "e" / "f" / "kick.wav"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_bytes(b"unrelated")
        expected = user / "Sequence" / "Black Octopus"
        preview = self.run_sorter(str(library), str(library), preview_only=True)
        self.assertEqual(set(map(str, files)), {record["source"] for record in preview.preview_records})
        self.assertTrue(all(Path(record["destination"]) == expected for record in preview.preview_records))
        destinations = {Path(record["destination_path"]) for record in preview.preview_records}
        self.assertEqual(2, len(destinations))

        moved = self.run_sorter(str(library), str(library))
        self.assertEqual({b"preset 0", b"preset 1"}, {path.read_bytes() for path in destinations})
        self.assertEqual(b"resource", resource.read_bytes())
        self.assertEqual(b"unrelated", unrelated.read_bytes())
        self.assertEqual([], self.run_sorter(str(library), str(library), preview_only=True).preview_records)
        self.assertEqual(2, sorter_engine.undo_move_log(moved.move_log_path)["restored"])
        self.assertEqual([b"preset 0", b"preset 1"], [path.read_bytes() for path in files])

    def test_conflicting_or_invalid_native_metadata_is_not_guessed(self):
        self.assertEqual("Unsorted", serum_presets.category("LD Patch.SerumPreset", tags=["Bass", "Pad"]))
        self.assertEqual("Unsorted", serum_presets.category("SAVEJ Bass Pluck.fxp"))
        source = Path(self.root) / "invalid.SerumPreset"
        source.write_bytes(b"XferJson\0" + struct.pack("<II", 2 * 1024 * 1024, 0))
        with self.assertRaisesRegex(ValueError, "metadata length"):
            serum_presets.preset_tags(str(source))

    def test_profile_upgrade_persists_only_legacy_serum_destinations(self):
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        data["SYNTH_EXTS"].update({
            ".fxp": "Custom FXP", ".serumpreset": "Serum Presets", ".vital": "Vital Presets",
        })
        data["custom_setting"] = "preserved"
        sorter_engine._write_config(data)
        sorter_engine.load_external_config()
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(serum_presets.USER_FOLDER, saved["SYNTH_EXTS"][".serumpreset"])
        self.assertEqual("Custom FXP", saved["SYNTH_EXTS"][".fxp"])
        self.assertEqual("Serum Banks", saved["SYNTH_EXTS"][".fxb"])
        self.assertEqual("Vital Presets", saved["SYNTH_EXTS"][".vital"])
        self.assertEqual("preserved", saved["custom_setting"])
        self.assertEqual("Custom FXP", sorter_engine.explain_filename("BS Growl.fxp")["destination"])
        with mock.patch.object(sorter_engine, "_write_config") as writer:
            sorter_engine.load_external_config()
        writer.assert_not_called()

    def test_profile_upgrade_failure_does_not_publish_or_change_disk(self):
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        data["SYNTH_EXTS"][".fxp"] = "Serum Presets"
        sorter_engine._write_config(data)
        with open(sorter_engine.CONFIG_FILE, "rb") as handle:
            before = handle.read()
        memory = dict(sorter_engine.SYNTH_EXTS)
        with mock.patch.object(sorter_engine, "_write_config", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                sorter_engine.load_external_config()
        self.assertEqual(memory, sorter_engine.SYNTH_EXTS)
        with open(sorter_engine.CONFIG_FILE, "rb") as handle:
            self.assertEqual(before, handle.read())

    def test_serum_resource_root_is_protected_when_selected_directly(self):
        resources = os.path.join(self.root, "Serum 2 Presets")
        os.makedirs(os.path.join(resources, "Tables", "User"))
        with open(os.path.join(resources, "Tables", "User", "kick.wav"), "wb") as handle:
            handle.write(b"wavetable")
        self.assertEqual(
            [], self.run_sorter(resources, resources, preview_only=True).preview_records
        )

    def test_previously_nested_profile_upgrades_to_flat_resource_root(self):
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        data["SYNTH_EXTS"][".serumpreset"] = "Serum Presets/Serum 2 Presets/Presets/User"
        sorter_engine._write_config(data)
        sorter_engine.load_external_config()
        self.assertEqual(
            serum_presets.USER_FOLDER, sorter_engine.SYNTH_EXTS[".serumpreset"]
        )

    def test_nested_resource_root_requires_review_before_any_files_move(self):
        library = os.path.join(self.root, "library")
        os.makedirs(os.path.join(library, "Serum Presets", "Serum 2 Presets"))
        preset = os.path.join(library, "Serum Presets", "BS Growl.fxp")
        with open(preset, "wb") as handle:
            handle.write(b"preset")
        completed = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            library, library, ImmediateWindow(), lambda _message: None,
            lambda _stats, _mode: completed.set(),
        )
        sorter.start_parallel_sort()
        self.assertTrue(completed.wait(5))
        self.assertEqual(1, len(sorter.operation_errors))
        self.assertIn("reviewed relocation", sorter.operation_errors[0]["error"])
        self.assertTrue(os.path.exists(preset))
        self.assertFalse(os.path.exists(os.path.join(library, "Serum 2 Presets")))


if __name__ == "__main__":
    unittest.main()
