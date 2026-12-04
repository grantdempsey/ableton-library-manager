import json
import os
import tempfile
import threading
import unittest
from contextlib import closing
from unittest import mock

import ableton_tags
import rule_suggester
import sorter_engine
import tag_evidence
import xo_filter


class TagEvidenceTests(unittest.TestCase):
    def test_key_identity_needs_a_root_and_mode(self):
        self.assertEqual("C#MIN", tag_evidence.key_identity("Dbmin"))
        self.assertEqual("A#MAJ", tag_evidence.key_identity("B\u266d Major"))
        self.assertIsNone(tag_evidence.key_identity("C"))
        self.assertIsNone(tag_evidence.key_identity("8A"))

    def test_folder_live_tags_read_back_as_their_folder_type_and_need_one_type_folder(self):
        for sound_type, tag in tag_evidence.TYPE_TO_LIVE_TAG.items():
            self.assertEqual(sound_type, tag_evidence.interpret_manual_tags([tag]).sound_type, tag)
        root = os.path.join("lib")
        kicks = os.path.join(root, "Samples", "One-Shots", "Kicks")
        self.assertEqual(
            (os.path.join("Samples", "One-Shots", "Kicks"), "Drums|Kick"),
            tag_evidence.folder_live_tag(
                [os.path.join(kicks, "a.wav"), os.path.join(kicks, "Pack", "b.wav")], root),
        )
        snares = os.path.join(root, "Samples", "One-Shots", "Snares", "c.wav")
        melodic = os.path.join(root, "Samples", "One-Shots", "Melodic & Synth One-Shots", "d.wav")
        self.assertIsNone(tag_evidence.folder_live_tag([os.path.join(kicks, "a.wav"), snares], root))
        self.assertIsNone(tag_evidence.folder_live_tag([melodic], root))
        self.assertIsNone(tag_evidence.folder_live_tag([os.path.join(kicks, "a.mid")], root))

    def test_verified_live_hierarchies_use_group_and_parent_semantics(self):
        examples = {
            "Drums|Kick": "Kicks", "Drums|Snare|Rim": "Snares",
            "Drums|Snare|Snare Hit": "Snares", "Drums|Hihat|Closed Hihat": "Hi-Hats",
            "Drums|Cymbal|Ride": "Cymbals", "Drums|Tom|Low Tom": "Toms",
            "Drums|Percussion|Bell": "Percussion", "Drums|Percussion|Snap": "Percussion",
            "Sounds|Bass|808 Bass": "808 & Sub Bass",
            "Sounds|Bass|Acoustic Bass": "Guitar & Bass Guitar",
            "Sounds|Piano & Keys|Synth Keys": "Keys & Piano",
            "Sounds|Strings|String Ensemble": "Strings & Orchestral",
            "Sounds|Voice|Vocal FX": "Vocals", "Sounds|Woodwind|Flute": "Brass & Winds",
            "Sounds|Guitar & Plucked|Synth Plucked": "Plucks & Synths",
            "Sounds|Mallets|Bell Chromatic": "Bells & Mallets",
            "Sounds|Ambience & FX|Field & Foley": "Foley",
            "Sounds|Ambience & FX|Atmosphere": "Ambience & Textures",
        }
        for tag, expected in examples.items():
            with self.subTest(tag=tag):
                evidence = tag_evidence.interpret_manual_tags([tag])
                self.assertEqual(expected, evidence.sound_type)
                self.assertEqual((tag,), evidence.assignments)
        evidence = tag_evidence.interpret_manual_tags(["Sounds|Bass", "Sounds|Bass|808 Bass"])
        self.assertEqual("808 & Sub Bass", evidence.sound_type)
        conflict = tag_evidence.interpret_manual_tags(["Drums|Kick", "Sounds|Voice|Choir"])
        self.assertIsNone(conflict.sound_type)
        self.assertEqual(("Kicks", "Vocals"), conflict.alternatives)
        for group in ("Genres", "Character", "Devices", "Function", "Format", "MIDI Tools", "Creator", "Key"):
            self.assertEqual((), tag_evidence.interpret_manual_tags([f"{group}|Kick"]).assignments)

    def test_manual_roles_are_not_sound_types_and_non_one_shots_are_protected(self):
        for tag in ("Type|Loop", "Drums|Drum Loop|Top Drum Loop", "Sounds|Loop"):
            evidence = tag_evidence.interpret_manual_tags([tag, "Drums|Snare|Rim"])
            self.assertTrue(evidence.is_loop)
            self.assertEqual("Snares", evidence.sound_type)
            self.assertIn(tag, evidence.assignments)
        for tag in ("Type|Impulse Response", "Type|Multisampled", "Type|Construction Kit", "Drums|Drum Kit|Hybrid Kit"):
            evidence = tag_evidence.interpret_manual_tags([tag, "Drums|Snare"])
            self.assertFalse(evidence.one_shot_eligible)
        evidence = tag_evidence.interpret_manual_tags(["Type|One Shot"])
        self.assertIsNone(evidence.sound_type)
        self.assertFalse(evidence.is_loop)
        self.assertEqual(("Type|One Shot",), evidence.assignments)

    def test_exact_leaf_mapping_and_non_sound_groups(self):
        evidence = tag_evidence.interpret_manual_tags(["Sounds|Drums|Snare", "Character|Kick", "Instrument|Bass"])
        self.assertEqual("Snares", evidence.sound_type)
        self.assertEqual(("Sounds|Drums|Snare",), evidence.assignments)
        for tags in (["Character|Kick"], ["Sounds|Snare|Unknown"], ["category:Snares"], ["name:kick"]):
            self.assertIsNone(tag_evidence.interpret_manual_tags(tags).sound_type)

    def test_conflicting_manual_types_do_not_resolve_by_order(self):
        for tags in (["Sounds|Kick", "Sounds|Snare"], ["Sounds|Snare", "Sounds|Kick"]):
            evidence = tag_evidence.interpret_manual_tags(tags)
            self.assertIsNone(evidence.sound_type)
            self.assertEqual(("Kicks", "Snares"), evidence.alternatives)

    def test_xo_keyword_classification_has_no_app_tag_input(self):
        self.assertIsNone(xo_filter.classify(
            os.path.join("library", "mystery.wav"), "library"
        )[0])
        self.assertEqual("Kicks", xo_filter.classify(
            os.path.join("library", "kick.wav"), "library"
        )[0])

    def test_percussion_advice_and_legacy_rule_targets_use_one_shot_tree(self):
        evidence = tag_evidence.interpret_manual_tags(["Drums|Percussion|Bell"])
        self.assertEqual(
            ("Samples", "One-Shots", "Percussion"),
            tag_evidence.suggested_folder(evidence.sound_type),
        )
        self.assertEqual(
            ("Samples", "One-Shots", "Percussion", "Shakers"),
            tag_evidence.one_shot_folder("Percussion/Shakers"),
        )


class TagEvidenceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name
        self.source = os.path.join(self.root, "incoming")
        self.destination = os.path.join(self.root, "library")
        os.makedirs(self.source)
        for name, value in (
            ("ASSET_INDEX_FILE", os.path.join(self.root, "assets.db")),
            ("CONFIG_FILE", os.path.join(self.root, "config.json")),
            ("DRUM_KEYWORDS", {r"\bkick\b": "Kicks"}),
            ("RULE_METADATA", {}), ("LEARNED_RULE_CANDIDATES", []),
        ):
            patcher = mock.patch.object(sorter_engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sample(self, name, tags=(), folder=None):
        path = os.path.join(folder or self.source, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"audio")
        for tag in tags:
            ableton_tags.prepare_edit([path], tag).commit()
        return path

    def run_sorter(self, preview=True, copy_mode=True, *, timeout=5):
        class Window:
            def after(self, _delay, callback):
                callback()
        completed = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            self.source, self.destination, Window(), lambda _text: None,
            lambda *_args: completed.set(), copy_mode=copy_mode, preview_only=preview
        )
        sorter.start_parallel_sort()
        finished = completed.wait(timeout)
        if not finished:
            sorter.cancel()
        sorter.worker_thread.join(10)
        self.assertTrue(finished, f"sorter did not complete within {timeout}s")
        self.assertFalse(sorter.worker_thread.is_alive())
        return sorter

    def pending_manual_candidate(self, token="Quasar", count=20, **thresholds):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        paths = [
            self.sample(f"{token} {index}.wav", ["Drums|Snare|Rim", "Type|One Shot"], catch_all)
            for index in range(count)
        ]
        thresholds.setdefault("min_files", 20)
        suggestions = rule_suggester.suggest_rules(self.source, **thresholds)
        candidate = next(item for item in suggestions if item["token"] == token.lower())
        with mock.patch.object(sorter_engine, "load_external_config"):
            rule_suggester.add_suggestions_as_candidates([candidate])
        return paths, candidate

    def test_loop_layout_tags_never_change_filename_plan_or_files(self):
        from pathlib import Path
        tagged = self.sample("mystery.wav", ["Type|Loop", "Key|C", "Key|Minor"])
        conflict = self.sample("groove 100 bpm Cmaj.wav", ["Type|One Shot", "Key|D", "Key|Minor"])
        self.sample("rhythm loop.wav", ["Key|C", "Key|D", "Key|Minor"])
        self.sample("incomplete loop.wav", ["Key|C"])
        self.sample("unknown loop.wav", ["Key|F", "Key|Major"])
        self.sample("same loop 110 bpm Dbmin.wav", ["Key|C\u266f", "Key|Minor"])
        self.sample("ignored.adg", ["Type|Loop", "Key|A", "Key|Minor"])
        before = {
            path: Path(path).read_bytes() for path in (tagged, conflict)
        }
        result = sorter_engine.recommend_loop_layout(self.source)
        self.assertEqual(5, result["loops"])
        with mock.patch.object(ableton_tags, "read_sample_assignments", return_value={}):
            filename_only = sorter_engine.recommend_loop_layout(self.source)
        self.assertEqual(result["layout"], filename_only["layout"])
        self.assertEqual(result["stats"], filename_only["stats"])
        for path, data in before.items():
            with open(path, "rb") as handle:
                self.assertEqual(data, handle.read())

    def test_loop_role_preview_uses_agreeing_hints_and_flags_ambiguity_without_writes(self):
        from pathlib import Path
        files = {
            "Drum Loop 100 BPM.wav": self.sample("Drum Loop 100 BPM.wav"),
            "Bass Loop 100 BPM.wav": self.sample("Bass Loop 100 BPM.wav"),
            "Vocal Loop 100 BPM.wav": self.sample("Vocal Loop 100 BPM.wav"),
            "Chord Loop 100 BPM.wav": self.sample("Chord Loop 100 BPM.wav"),
            "Mystery Loop 100 BPM.wav": self.sample(
                "Mystery Loop 100 BPM.wav", ["Sounds|Bass"]
            ),
            "Bass Drum Loop 100 BPM.wav": self.sample("Bass Drum Loop 100 BPM.wav"),
            "Unclear Loop 100 BPM.wav": self.sample("Unclear Loop 100 BPM.wav"),
            "pattern.wav": self.sample(
                "pattern.wav", folder=os.path.join(self.source, "Samples", "Loops", "Drums")
            ),
        }
        before = {path: Path(path).read_bytes() for path in files.values()}

        result = sorter_engine.recommend_loop_layout(self.source)

        roles = {
            os.path.basename(item["path"]): item["role"]
            for item in result["role_taxonomy"]["examples"]
        }
        self.assertEqual(8, result["role_taxonomy"]["total"])
        self.assertEqual("Drums & Percussion", roles["Drum Loop 100 BPM.wav"])
        self.assertEqual("Bass & Low End", roles["Bass Loop 100 BPM.wav"])
        self.assertEqual("Bass & Low End", roles["Mystery Loop 100 BPM.wav"])
        self.assertEqual("Vocals", roles["Vocal Loop 100 BPM.wav"])
        self.assertEqual("Melodic & Harmonic", roles["Chord Loop 100 BPM.wav"])
        self.assertEqual("Needs review", roles["Bass Drum Loop 100 BPM.wav"])
        self.assertEqual("Needs review", roles["Unclear Loop 100 BPM.wav"])
        self.assertEqual("Drums & Percussion", roles["pattern.wav"])
        self.assertEqual(2, result["role_taxonomy"]["categories"]["Needs review"])
        self.assertTrue(all(Path(path).read_bytes() == data for path, data in before.items()))

    def test_loop_names_outrank_one_shot_rules_and_instrument_words_fill_the_catch_all(self):
        kick_loop = self.sample("Kick Loop 120 BPM.wav")
        joined = self.sample("Lev3_Hihatloop_150_16.wav")
        misfiled = self.sample(
            "EN_150_Kick_Loop_Hard.wav",
            folder=os.path.join(self.source, "Samples", "One-Shots", "Kicks"))
        filed_kick = self.sample(
            "Big Kick.wav", folder=os.path.join(self.source, "Samples", "One-Shots", "Kicks"))
        one_shot = self.sample("Kick One Shot 120 BPM.wav")
        vocal_shot = self.sample("Vocal One Shot 120 BPM.wav", ["Sounds|Voice"])
        vocal = self.sample("BOS_Female_Ens_3_D_80.wav", ["Sounds|Voice"])
        crash = self.sample("CrashSplashR 045.wav", ["Drums|Cymbal"])
        unclear = self.sample("Synth Bass Drum 2.wav")

        records = {record["source"]: record for record in self.run_sorter().preview_records}

        def folder(path):
            return os.path.relpath(records[path]["destination"], self.destination)

        loops = os.path.join("Samples", "Loops", "Drums & Percussion")
        self.assertEqual(loops, folder(kick_loop))
        self.assertNotIn(joined, records)
        self.assertEqual(loops, folder(misfiled))
        self.assertEqual(os.path.join("Samples", "One-Shots", "Kicks"), folder(one_shot))
        self.assertEqual(os.path.join("Samples", "One-Shots", "Vocals & Chants"), folder(vocal_shot))
        self.assertEqual(os.path.join("Samples", "One-Shots", "Vocals & Chants"), folder(vocal))
        self.assertEqual(os.path.join("Samples", "One-Shots", "Cymbals & Crashes"), folder(crash))
        self.assertEqual("manual_live_category", records[vocal]["reason"])
        self.assertNotIn(unclear, records)
        self.assertTrue(os.path.isfile(joined) and os.path.isfile(unclear))
        self.assertNotIn(filed_kick, records)

    def test_stems_and_demo_tracks_are_sorted_without_guessing_ambiguous_names(self):
        vocal_stem = self.sample("KV_DVM_Male_Stem_2_E_85_15.wav", ["Sounds|Voice"])
        unnamed_stem = self.sample("Track Stem 2.wav")
        starter = self.sample("BOS_Songstarter_120.wav")
        full_mix = self.sample("Construction Kit Full Mix.wav")
        demo = self.sample("Ambient Selection - Demo.mp3")
        demo_song = self.sample("Pack Demo Track.wav")
        demo_sample = self.sample("Cymatics - Rim (Demo).wav")
        demo_loop = self.sample("Demo Drum Loop 120 BPM.wav", ["Drums|Percussion"])
        conflict = self.sample("Guitar Loop 120 BPM Bass.wav")
        tagged_stem = self.sample("Vocal Stem.wav", ["Type|One Shot", "Sounds|Voice"])

        sorter = self.run_sorter(preview=False)
        records = {record["source"]: record for record in sorter.operation_plan}
        def folder(path):
            return os.path.relpath(records[path]["destination"], self.destination)

        self.assertEqual(os.path.join("Samples", "Loops", "Vocals"), folder(vocal_stem))
        for path in (unnamed_stem, starter, full_mix, demo_sample, conflict):
            self.assertNotIn(path, records)
            self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.path.join(*sorter_engine.DEMO_FOLDER), folder(demo))
        self.assertEqual(os.path.join(*sorter_engine.DEMO_FOLDER), folder(demo_song))
        self.assertEqual(os.path.join("Samples", "Loops", "Drums & Percussion"), folder(demo_loop))
        self.assertEqual(os.path.join("Samples", "One-Shots", "Vocals & Chants"), folder(tagged_stem))
        self.assertTrue(os.path.exists(tagged_stem))
        self.assertEqual(2, sorter.stats[sorter_engine.DEMO_STAT])
        self.assertEqual("Samples/Demo Tracks", sorter_engine.explain_filename("Pack Demo Track.wav")["destination"])
        self.assertIsNone(sorter_engine.explain_filename("Vocal Stem.wav")["destination"])

    def test_existing_demo_and_stem_are_reorganized_once_and_custom_folders_remain(self):
        self.destination = self.source
        demo = self.sample("Pack Demo Track.wav", folder=os.path.join(
            self.source, "Samples", "Loops", "Needs review"))
        stem = self.sample("Female Stem.wav", ["Sounds|Voice"], folder=os.path.join(
            self.source, "Samples", "One-Shots", "Vocals & Chants"))
        custom = self.sample("Pack Demo Track.wav", folder=os.path.join(
            self.source, "Samples", "Loops", "My collection"))
        sorter = self.run_sorter(preview=False, copy_mode=False)
        destinations = {record["source"]: record["destination_path"] for record in sorter.operation_plan}
        self.assertEqual(os.path.join(self.source, *sorter_engine.DEMO_FOLDER, os.path.basename(demo)),
                         destinations[demo])
        self.assertEqual(os.path.join(self.source, "Samples", "Loops", "Vocals", os.path.basename(stem)),
                         destinations[stem])
        self.assertTrue(os.path.isfile(destinations[demo]))
        self.assertTrue(os.path.isfile(destinations[stem]))
        self.assertTrue(os.path.isfile(custom))
        again = self.run_sorter()
        self.assertNotIn(destinations[demo], {record["source"] for record in again.operation_plan})

    def test_demo_tracks_do_not_influence_loop_layout_recommendations(self):
        self.sample("Demo Track Full Mix 120 BPM.wav", folder=os.path.join(
            self.source, "Samples", "Loops", "Needs review"))
        result = sorter_engine.recommend_loop_layout(self.source)
        self.assertEqual(0, result["loops"])
        self.assertEqual(0, result["role_taxonomy"]["total"])

    def test_loop_audit_does_not_treat_substrings_as_loop_evidence(self):
        self.sample("Loopback Texture.wav")
        self.sample("Refill Ambience.wav")
        self.sample("Groovebox Bass.wav")

        result = sorter_engine.recommend_loop_layout(self.source)

        self.assertEqual(0, result["loops"])
        self.assertEqual(0, result["role_taxonomy"]["total"])

    def test_loop_layout_failure_and_cancellation_are_not_partial_successes(self):
        self.sample("loop.wav", ["Type|Loop"])
        with self.assertRaisesRegex(ValueError, "cancelled"):
            sorter_engine.recommend_loop_layout(self.source, should_cancel=lambda: True)
        from pathlib import Path
        next(Path(self.source, "Ableton Folder Info").glob("*.xmp")).write_bytes(b"<broken")
        with self.assertRaisesRegex(ValueError, "Invalid Ableton"):
            sorter_engine.recommend_loop_layout(self.source)

    def test_candidate_approval_blocks_changed_manual_tags_without_writing_config(self):
        paths, candidate = self.pending_manual_candidate()
        with open(sorter_engine.CONFIG_FILE, "rb") as handle:
            before = handle.read()
        ableton_tags.prepare_edit([paths[0]], "Drums|Snare|Rim", replacement="Drums|Kick").commit()
        with mock.patch.object(sorter_engine, "_write_config") as write:
            with self.assertRaisesRegex(ValueError, "no longer supported"):
                sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
            write.assert_not_called()
        with open(sorter_engine.CONFIG_FILE, "rb") as handle:
            self.assertEqual(before, handle.read())
        self.assertNotIn(candidate["pattern"], sorter_engine.DRUM_KEYWORDS)

    def test_deleted_support_and_unreadable_metadata_block_approval(self):
        paths, candidate = self.pending_manual_candidate()
        os.remove(paths[0])
        with self.assertRaisesRegex(ValueError, "no longer supported"):
            sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        self.sample(os.path.basename(paths[0]), ["Drums|Snare|Rim"], os.path.dirname(paths[0]))
        from pathlib import Path
        next(Path(os.path.dirname(paths[0]), "Ableton Folder Info").glob("*.xmp")).write_bytes(b"<broken")
        with self.assertRaisesRegex(ValueError, "Invalid Ableton"):
            sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            self.assertEqual("pending", json.load(handle)["LEARNED_RULE_CANDIDATES"][0]["status"])

    def test_bulk_approval_is_all_or_nothing_and_scans_each_scope_once(self):
        _paths, first = self.pending_manual_candidate()
        paths, second = self.pending_manual_candidate("Nebula")
        selections = ((first["token"], first["target"]), (second["token"], second["target"]))
        ableton_tags.prepare_edit([paths[0]], "Drums|Snare|Rim", replacement="Drums|Kick").commit()
        with mock.patch.object(rule_suggester, "suggest_rules", wraps=rule_suggester.suggest_rules) as scan:
            with self.assertRaisesRegex(ValueError, "no longer supported"):
                sorter_engine.review_learning_candidates(selections, "approved")
            self.assertEqual(1, scan.call_count)
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(["pending", "pending"], [item["status"] for item in saved["LEARNED_RULE_CANDIDATES"]])
        self.assertEqual({}, saved.get("DRUM_KEYWORDS", {}))
        ableton_tags.prepare_edit([paths[0]], "Drums|Kick", replacement="Drums|Snare|Rim").commit()
        with mock.patch.object(rule_suggester, "suggest_rules", wraps=rule_suggester.suggest_rules) as scan, mock.patch.object(
            sorter_engine, "load_external_config"
        ):
            sorter_engine.review_learning_candidates(selections, "approved")
            self.assertEqual(1, scan.call_count)
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(["approved", "approved"], [item["status"] for item in saved["LEARNED_RULE_CANDIDATES"]])
        self.assertEqual("Snares", saved["DRUM_KEYWORDS"][first["pattern"]])
        self.assertEqual("Snares", saved["DRUM_KEYWORDS"][second["pattern"]])

    def test_approval_preserves_scan_thresholds_and_refreshes_evidence_counts(self):
        paths, candidate = self.pending_manual_candidate(count=20, min_files=3, min_share=0.75)
        self.sample("Quasar extra.wav", ["Drums|Snare|Rim"], os.path.dirname(paths[0]))
        with mock.patch.object(sorter_engine, "load_external_config"):
            sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)["LEARNED_RULE_CANDIDATES"][0]
        self.assertEqual(21, saved["count"])
        self.assertEqual(21, saved["evidence_total"])
        self.assertEqual(20, saved["min_files"])
        self.assertEqual(0.95, saved["min_share"])
        self.assertEqual(os.path.abspath(self.source), saved["library_root"])

    def test_legacy_manual_suggestions_require_refresh_but_can_be_dismissed(self):
        _paths, candidate = self.pending_manual_candidate()
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        for field in ("library_root", "min_files", "min_share"):
            data["LEARNED_RULE_CANDIDATES"][0].pop(field)
        sorter_engine._write_config(data)
        with self.assertRaisesRegex(ValueError, "Refresh suggestions"):
            sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        suggestions = rule_suggester.suggest_rules(self.source, min_files=5)
        with mock.patch.object(sorter_engine, "load_external_config"):
            self.assertEqual(0, rule_suggester.add_suggestions_as_candidates(suggestions))
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            refreshed = json.load(handle)["LEARNED_RULE_CANDIDATES"]
        self.assertEqual(1, len(refreshed))
        self.assertEqual(os.path.abspath(self.source), refreshed[0]["library_root"])
        with mock.patch.object(rule_suggester, "revalidate_candidates") as validate, mock.patch.object(
            sorter_engine, "load_external_config"
        ):
            sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "rejected")
            validate.assert_not_called()

    def test_quarantined_one_shot_can_be_restored_and_rechecked(self):
        _paths, candidate = self.pending_manual_candidate()
        sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "rejected")
        found = rule_suggester.suggest_rules(self.source)
        rule_suggester.add_suggestions_as_candidates(found, library_root=self.source)
        self.assertEqual("rejected", sorter_engine.LEARNED_RULE_CANDIDATES[0]["status"])
        sorter_engine.restore_quarantined_suggestion(
            "one-shot", candidate["token"], candidate["target"], candidate["library_root"]
        )
        self.assertEqual("stale", sorter_engine.LEARNED_RULE_CANDIDATES[0]["status"])
        self.assertNotIn(candidate["pattern"], sorter_engine.DRUM_KEYWORDS)
        rule_suggester.add_suggestions_as_candidates(found, library_root=self.source)
        self.assertEqual("pending", sorter_engine.LEARNED_RULE_CANDIDATES[0]["status"])

    @mock.patch.object(sorter_engine, "load_external_config")
    def test_completed_refresh_retires_stale_evidence_then_revives_after_repair(self, _load):
        paths, candidate = self.pending_manual_candidate(count=20)
        ableton_tags.prepare_edit([paths[0]], "Drums|Snare|Rim", replacement="Drums|Kick").commit()
        found = rule_suggester.suggest_rules(self.source)
        rule_suggester.add_suggestions_as_candidates(found, library_root=self.source)
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)["LEARNED_RULE_CANDIDATES"][0]
        self.assertEqual("stale", saved["status"])
        self.assertFalse(sorter_engine.is_reviewable_learning_candidate(saved))
        with self.assertRaisesRegex(ValueError, "Pending learning candidate was not found"):
            sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        ableton_tags.prepare_edit([paths[0]], "Drums|Kick", replacement="Drums|Snare|Rim").commit()
        found = rule_suggester.suggest_rules(self.source)
        rule_suggester.add_suggestions_as_candidates(found, library_root=self.source)
        sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual("approved", saved["LEARNED_RULE_CANDIDATES"][0]["status"])
        self.assertEqual("Snares", saved["DRUM_KEYWORDS"][candidate["pattern"]])

    def test_config_changes_during_revalidation_are_not_overwritten(self):
        _paths, candidate = self.pending_manual_candidate()
        original = rule_suggester.revalidate_candidates
        def revalidate_then_change_profile(candidates):
            current = original(candidates)
            with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
                data = json.load(handle)
            data["XO_CUSTOM_TYPES"] = {"Keep": ["me"]}
            sorter_engine._write_config(data)
            return current
        with mock.patch.object(rule_suggester, "revalidate_candidates", side_effect=revalidate_then_change_profile):
            with self.assertRaisesRegex(ValueError, "profile changed"):
                sorter_engine.review_learning_candidate(candidate["token"], candidate["target"], "approved")
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual({"Keep": ["me"]}, saved["XO_CUSTOM_TYPES"])
        self.assertEqual("pending", saved["LEARNED_RULE_CANDIDATES"][0]["status"])

    def test_verified_drums_tags_flow_through_preview_xo_and_rule_learning(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        paths = [
            self.sample(f"Quasar {index}.wav", ["Drums|Snare|Rim", "Type|One Shot", "Genres|Ambient"], catch_all)
            for index in range(5)
        ]
        candidate = next(item for item in rule_suggester.suggest_rules(self.source, min_files=5) if item["token"] == "quasar")
        self.assertEqual("Snares", candidate["target"])
        self.assertEqual(5, candidate["count"])
        self.assertEqual(["Drums|Snare|Rim", "Type|One Shot"], candidate["evidence_tags"])
        records = {record["source"]: record for record in self.run_sorter().preview_records}
        proposal = records[paths[0]]["tag_suggestion"]
        self.assertEqual("Snares", proposal["sound_type"])
        self.assertTrue(proposal["destination"].endswith("Snares"))
        plan, stats = xo_filter.build_plan(self.source, use_live_tags=True)
        self.assertEqual(set(paths), set(plan["Snares"]))
        self.assertEqual(5, stats["manual_classified"])

    def test_roles_block_one_shot_suggestions_without_changing_normal_sorting(self):
        loop = self.sample("loopless.wav", ["Drums|Snare|Rim", "Type|Loop"])
        impulse = self.sample("impulse.wav", ["Drums|Snare|Rim", "Type|Impulse Response"])
        role = self.sample("kick.wav", ["Type|One Shot"])
        records = {record["source"]: record for record in self.run_sorter().preview_records}
        self.assertIsNone(records[loop]["tag_suggestion"]["destination"])
        self.assertNotIn(impulse, records)
        self.assertTrue(os.path.isfile(impulse))
        self.assertIn("role only", records[role]["tag_suggestion"]["status"])
        plan, stats = xo_filter.build_plan(self.source, use_live_tags=True)
        self.assertEqual({"Kicks": [role]}, plan)
        self.assertEqual(1, stats["loops_skipped"])
        self.assertEqual(0, stats["manual_conflicts"])
        self.assertIn("Type|Loop", next(item for item in stats["evidence"] if item["path"] == loop)["assignments"])

    def test_filename_rule_fallback_cannot_bypass_manual_loop_or_conflicting_type(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(5):
            self.sample(f"snare Quasar {index}.wav", ["Drums|Kick", "Type|Loop"], catch_all)
        self.assertEqual([], rule_suggester.suggest_rules(self.source, min_files=5))

    def test_partial_manual_disagreement_prevents_filename_only_candidate(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(5):
            self.sample(f"rain {index}.wav", folder=catch_all)
        self.sample("rain conflicting.wav", ["Drums|Kick", "Drums|Snare"], catch_all)
        self.assertNotIn("rain", {item["token"] for item in rule_suggester.suggest_rules(self.source, min_files=5)})

    def test_non_audio_tags_never_propose_audio_one_shot_destinations(self):
        rack = self.sample("mystery.adg", ["Drums|Snare|Rim"])
        records = {record["source"]: record for record in self.run_sorter().preview_records}
        self.assertIsNone(records[rack]["tag_suggestion"])

    def test_xo_folder_suggestions_honor_opted_in_manual_types_roles_and_errors(self):
        for index in range(5):
            self.sample(f"Quasar {index}.wav", ["Drums|Snare|Rim"])
            self.sample(f"Nebula {index}.wav", ["Drums|Kick", "Drums|Snare"])
            self.sample(f"Impulse {index}.wav", ["Type|Impulse Response"])
            self.sample(f"Orbit {index}.wav", ["Type|Loop"])
            self.sample(f"Mystery {index}.wav")
        default = {item["word"] for item in xo_filter.suggest_types(self.source, min_files=5)}
        self.assertIn("quasar", default)
        suggestions = xo_filter.suggest_types(
            self.source, min_files=5, use_live_tags=True, include_loops=False
        )
        self.assertFalse({"quasar", "nebula", "impulse", "orbit"} & {item["word"] for item in suggestions})
        from pathlib import Path
        next(Path(self.source, "Ableton Folder Info").glob("*.xmp")).write_bytes(b"<broken")
        with self.assertRaisesRegex(ValueError, "Invalid Ableton"):
            xo_filter.suggest_types(self.source, min_files=5, use_live_tags=True)

    def test_preview_reads_unindexed_sidecars_by_path_and_does_not_change_routing(self):
        first = self.sample("mystery.wav", ["Sounds|Drums|Snare", "Character|Warm"])
        other = self.sample("mystery.wav", ["Sounds|Kick"], os.path.join(self.source, "Other"))
        sorter = self.run_sorter()
        self.assertEqual([], sorter.operation_errors)
        records = {record["source"]: record for record in sorter.preview_records}
        self.assertEqual("Snares", records[first]["tag_suggestion"]["sound_type"])
        self.assertEqual("Kicks", records[other]["tag_suggestion"]["sound_type"])
        self.assertEqual("live_manual", records[first]["tag_suggestion"]["source"])
        self.assertTrue(records[first]["tag_suggestion"]["destination"].endswith("Snares"))
        self.assertTrue(records[first]["destination"].endswith("Snares"))
        self.assertEqual("manual_live_category", records[first]["reason"])
        self.assertIn("supports existing classification", records[first]["tag_suggestion"]["status"])
        self.assertTrue(os.path.isfile(first))
        self.assertFalse(os.path.exists(self.destination))

    def test_conflicts_are_held_for_review_and_removed_routing_tags_are_ignored(self):
        conflict = self.sample("kick.wav", ["Sounds|Snare"])
        ambiguous = self.sample("unknown.wav", ["Sounds|Kick", "Sounds|Snare"])
        routed = self.sample("override.wav", ["Sounds|Snare"])
        sorter_engine.index_asset(routed, self.source, "test", 1, ["type:loop"])
        sorter = self.run_sorter()
        records = {record["source"]: record for record in sorter.preview_records}
        self.assertNotIn(conflict, records)
        held = [item for item in sorter.reviewed_plan["skipped"] if item["reason"] == "tags_disagree"]
        self.assertEqual({conflict, ambiguous}, {item["source"] for item in held})
        self.assertEqual("type", held[0]["kind"])
        self.assertEqual("Snares", held[0]["live_says"])
        self.assertEqual(os.path.join("Samples", "One-Shots", "Kicks"), held[0]["planned_folder"])
        self.assertEqual(2, sorter.stats[sorter_engine.TAG_HOLD_STAT])
        self.assertNotIn(ambiguous, records)
        self.assertEqual("manual_live_category", records[routed]["reason"])
        self.assertEqual("supports existing classification", records[routed]["tag_suggestion"]["status"])

    def test_held_conflict_is_not_moved_and_custom_rule_folders_are_not_second_guessed(self):
        conflict = self.sample("kick.wav", ["Sounds|Snare"])
        agreeing = self.sample("kick.wav", ["Drums|Kick"], os.path.join(self.source, "Agree"))
        with mock.patch.dict(sorter_engine.DRUM_KEYWORDS, {r"\bzap\b": "My Zaps"}):
            custom = self.sample("zap.wav", ["Sounds|Snare"])
            sorter = self.run_sorter(preview=False)
        self.assertEqual([], sorter.operation_errors)
        self.assertTrue(os.path.isfile(conflict))
        kicks = os.path.join(self.destination, "Samples", "One-Shots", "Kicks")
        self.assertEqual(["kick.wav"], [name for name in os.listdir(kicks) if name.endswith(".wav")])
        self.assertEqual([conflict], [item["source"] for item in sorter.skipped_records
                                      if item["reason"] == "tags_disagree"])
        self.assertTrue(os.path.isfile(agreeing))
        self.assertNotIn(custom, [item["source"] for item in sorter.skipped_records])
        self.assertTrue(os.path.isfile(os.path.join(self.destination, "Samples", "One-Shots", "My Zaps", "zap.wav")))

    def test_already_filed_one_shot_that_disagrees_is_reported_not_moved(self):
        self.source = self.destination
        kicks = os.path.join(self.source, "Samples", "One-Shots", "Kicks")
        tagged = self.sample("mystery.wav", ["Drums|Snare"], kicks)
        fine = self.sample("other.wav", ["Drums|Kick"], kicks)
        sorter = self.run_sorter()
        held = [item for item in sorter.reviewed_plan["skipped"] if item["reason"] == "tags_disagree"]
        self.assertEqual([tagged], [item["source"] for item in held])
        self.assertTrue(held[0]["in_place"])
        self.assertEqual([], sorter.preview_records)
        self.assertTrue(os.path.isfile(tagged) and os.path.isfile(fine))

    def test_changed_reviewed_one_shot_does_not_inherit_the_old_placement(self):
        self.source = self.destination
        kicks = os.path.join(self.source, "Samples", "One-Shots", "Kicks")
        path = self.sample("kick_loop.wav", folder=kicks)
        sorter_engine.index_asset(path, kicks, "reviewed_sound_match", 1.0, [])
        with open(path, "ab") as handle:
            handle.write(b"changed")
        sorter = self.run_sorter()
        self.assertEqual([], sorter.operation_errors)
        record = next(item for item in sorter.preview_records if item["source"] == path)
        self.assertEqual("filename_override", record["reason"])
        self.assertTrue(record["destination"].startswith(os.path.join(self.source, "Samples", "Loops")))
        self.assertTrue(os.path.isfile(path))

    def test_new_explicit_loop_tag_can_change_an_old_reviewed_one_shot_placement(self):
        self.source = self.destination
        kicks = os.path.join(self.source, "Samples", "One-Shots", "Kicks")
        path = self.sample("kick_loop.wav", ["Type|Loop"], kicks)
        sorter_engine.index_asset(path, kicks, "reviewed_sound_match", 1.0, [])
        sorter = self.run_sorter()
        self.assertEqual([], sorter.operation_errors)
        self.assertEqual([path], [item["source"] for item in sorter.preview_records])
        self.assertIn(os.path.join("Samples", "Loops"), sorter.preview_records[0]["destination"])
        self.assertTrue(os.path.isfile(path))

    def test_real_copy_keeps_old_classification_until_rule_approved_and_preserves_tags(self):
        source = self.sample("mystery.wav", ["Sounds|Snare"])
        sorter = self.run_sorter(preview=False)
        self.assertEqual([], sorter.operation_errors)
        copied = os.path.join(self.destination, "Samples", "One-Shots", "Snares", "mystery.wav")
        self.assertTrue(os.path.isfile(copied))
        self.assertEqual(["Sounds|Snare"], ableton_tags.sample_tags(copied))
        self.assertEqual(["Sounds|Snare"], ableton_tags.sample_tags(source))

    def test_malformed_sidecars_report_abort_and_complete_instead_of_guessing(self):
        self.sample("mystery.wav", ["Sounds|Snare"])
        from pathlib import Path
        next(Path(self.source, "Ableton Folder Info").glob("*.xmp")).write_bytes(b"<broken")
        sorter = self.run_sorter()
        self.assertEqual([], sorter.preview_records)
        self.assertEqual("read_manual_live_tags", sorter.operation_errors[0]["operation"])
        self.assertFalse(os.path.exists(self.destination))

    def test_manual_evidence_can_propose_new_filename_word_without_auto_approval(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(6):
            self.sample(f"Quasar {index}.wav", ["Sounds|Snare"], catch_all)
        suggestions = rule_suggester.suggest_rules(self.source, min_files=5)
        candidate = next(item for item in suggestions if item["token"] == "quasar")
        self.assertEqual("Snares", candidate["target"])
        self.assertEqual(6, candidate["count"])
        self.assertEqual("live_manual", candidate["evidence_source"])
        self.assertEqual(["Sounds|Snare"], candidate["evidence_tags"])
        with mock.patch.object(sorter_engine, "load_external_config"):
            rule_suggester.add_suggestions_as_candidates([candidate])
        import json
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)["LEARNED_RULE_CANDIDATES"][0]
        self.assertEqual("pending", saved["status"])
        self.assertEqual(["Sounds|Snare"], saved["evidence_tags"])
        self.assertNotIn(candidate["pattern"], sorter_engine.DRUM_KEYWORDS)

    def test_mixed_unknown_character_and_conflicting_assignments_do_not_validate_rule(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(6):
            self.sample(f"Quasar {index}.wav", ["Sounds|Snare"], catch_all)
        self.sample("Quasar mixed.wav", ["Sounds|Kick", "Sounds|Snare"], catch_all)
        self.assertFalse(any(item["token"] == "quasar" for item in rule_suggester.suggest_rules(self.source, min_files=5)))
        for index in range(6):
            self.sample(f"Nebula {index}.wav", ["Character|Kick"], catch_all)
        self.assertFalse(any(item["token"] == "nebula" for item in rule_suggester.suggest_rules(self.source, min_files=5)))

    def test_existing_catch_all_no_move_still_exposes_evidence(self):
        self.source = self.destination
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        source = self.sample("mystery.wav", ["Sounds|Snare"], catch_all)
        records = self.run_sorter().preview_records
        self.assertEqual(1, len(records))
        self.assertTrue(records[0]["destination"].endswith("Snares"))
        self.assertTrue(records[0]["tag_suggestion"]["destination"].endswith("Snares"))

    def test_fresh_sidecars_not_stale_cache_supply_evidence(self):
        path = self.sample("unknown.wav", ["Character|Warm"])
        sorter_engine.index_asset(path, self.source, "test", 1, [])
        with closing(sorter_engine._asset_index_connection()) as connection:
            connection.execute(
                "INSERT INTO asset_tags(asset_path, tag, enabled, source) VALUES (?, ?, 1, 'ableton')",
                (path, "ableton:Sounds|Kick")
            )
            connection.commit()
        worker = self.run_sorter()
        self.assertEqual([], worker.preview_records)
        self.assertEqual("audio_category_unavailable", worker.skipped_records[0]["reason"])

    def test_exact_thresholds_count_untagged_samples_against_share(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(19):
            self.sample(f"Quasar {index}.wav", ["Sounds|Snare"], catch_all)
        self.assertEqual([], rule_suggester.suggest_rules(self.source))
        self.sample("Quasar 19.wav", ["Sounds|Snare"], catch_all)
        self.assertEqual(20, rule_suggester.suggest_rules(self.source)[0]["count"])
        for index in range(20, 27):
            self.sample(f"Quasar {index}.wav", ["Sounds|Snare"], catch_all)
        for index in range(27, 30):
            self.sample(f"Quasar {index}.wav", (), catch_all)
        self.assertEqual([], rule_suggester.suggest_rules(self.source))
        self.sample("Quasar 30.wav", (), catch_all)
        self.assertEqual([], rule_suggester.suggest_rules(self.source))

    def test_manual_learning_excludes_live_loops_but_ignores_removed_app_overrides(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(6):
            self.sample(f"Quasar Loop {index}.wav", ["Sounds|Snare"], catch_all)
            path = self.sample(f"Nebula {index}.wav", ["Sounds|Snare"], catch_all)
            sorter_engine.index_asset(path, catch_all, "test", 1, ["type:loop"])
            self.sample(f"Supernova {index}.wav", ["Sounds|Snare", "Sounds|Loop"], catch_all)
        candidates = rule_suggester.suggest_rules(self.source, min_files=5)
        self.assertEqual(["nebula"], [candidate["token"] for candidate in candidates])
        self.assertEqual(6, candidates[0]["count"])

    def test_tagged_loop_does_not_disappear_from_one_shot_agreement(self):
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        for index in range(20):
            self.sample(f"Quasar {index}.wav", ["Sounds|Snare"], catch_all)
        for index in range(2):
            self.sample(f"Quasar extra {index}.wav", ["Sounds|Snare", "Type|Loop"], catch_all)
        self.assertNotIn("quasar", {
            item["token"] for item in rule_suggester.suggest_rules(self.source)
        })

    def test_explicit_loop_tag_overrides_one_shot_filename_fallback(self):
        source = self.sample("mystery.wav", ["Sounds|Snare", "Sounds|Loop"])
        sorter = self.run_sorter()
        record = next(item for item in sorter.preview_records if item["source"] == source)
        self.assertIn(os.path.join("Samples", "Loops"), record["destination"])
        self.assertEqual("manual_live_category", record["reason"])
        self.assertTrue(os.path.isfile(source))

    def test_xo_manual_mode_is_opt_in_exact_path_and_conflict_aware(self):
        tagged = self.sample("kick.wav", ["Sounds|Snare"])
        neighbor = self.sample("kick.wav", ["Character|Warm"], os.path.join(self.source, "Other"))
        conflict = self.sample("ambiguous.wav", ["Sounds|Kick", "Sounds|Snare"])
        before, _ = xo_filter.build_plan(self.source)
        self.assertIn(tagged, before["Kicks"])
        self.assertNotIn("Snares", before)
        plan, stats = xo_filter.build_plan(self.source, use_live_tags=True)
        self.assertEqual([tagged], plan["Snares"])
        self.assertEqual([neighbor], plan["Kicks"])
        self.assertNotIn(conflict, [path for paths in plan.values() for path in paths])
        self.assertEqual(1, stats["manual_conflicts"])
        evidence = next(item for item in stats["evidence"] if item["path"] == tagged)
        self.assertEqual(["Sounds|Snare"], evidence["assignments"])
        self.assertIn("overrides keyword type Kicks", evidence["status"])
        self.assertEqual([], sorter_engine.LEARNED_RULE_CANDIDATES)
        output = os.path.join(self.root, "xo-output")
        result = xo_filter.build_folder(plan, output, self.source)
        self.assertEqual(0, result["failed"])
        self.assertTrue(os.path.isfile(os.path.join(output, "Snares", "kick.wav")))
        self.assertEqual(["Sounds|Snare"], ableton_tags.sample_tags(tagged))

    def test_xo_manual_loop_filter_ignores_removed_local_override_and_honors_selected_types(self):
        loop = self.sample("unknown.wav", ["Sounds|Snare", "Sounds|Loop"])
        override = self.sample("kick.wav", ["Sounds|Snare"])
        sorter_engine.index_asset(override, self.source, "test", 1, ["type:one-shot"])
        plan, stats = xo_filter.build_plan(self.source, use_live_tags=True)
        self.assertEqual(1, stats["loops_skipped"])
        self.assertEqual([override], plan["Snares"])
        included, _ = xo_filter.build_plan(
            self.source, use_live_tags=True, include_loops=True, selected_types={"Snares"}
        )
        self.assertEqual({loop, override}, set(included["Snares"]))
        self.assertEqual({"Snares"}, set(included))

    def test_xo_loop_role_only_is_explained_without_ambiguity_or_type_invention(self):
        source = self.sample("kick.wav", ["Sounds|Loop", "Character|Warm"])
        plan, stats = xo_filter.build_plan(self.source, use_live_tags=True)
        self.assertEqual({}, plan)
        self.assertEqual(1, stats["loops_skipped"])
        self.assertEqual(0, stats["manual_conflicts"])
        self.assertEqual(["Sounds|Loop"], stats["evidence"][0]["assignments"])
        included, _ = xo_filter.build_plan(self.source, use_live_tags=True, include_loops=True)
        self.assertEqual({"Kicks": [source]}, included)

    def test_xo_rereads_external_metadata_and_surfaces_invalid_sidecars(self):
        source = self.sample("unknown.wav", ["Sounds|Snare"])
        self.assertEqual([source], xo_filter.build_plan(self.source, use_live_tags=True)[0]["Snares"])
        ableton_tags.prepare_edit([source], "Sounds|Snare", replacement="Sounds|Kick").commit()
        self.assertEqual([source], xo_filter.build_plan(self.source, use_live_tags=True)[0]["Kicks"])
        from pathlib import Path
        next(Path(self.source, "Ableton Folder Info").glob("*.xmp")).write_bytes(b"<broken")
        with self.assertRaisesRegex(ValueError, "Invalid Ableton"):
            xo_filter.build_plan(self.source, use_live_tags=True)
        # Existing keyword-only behavior does not depend on sidecar readability.
        self.assertEqual({}, xo_filter.build_plan(self.source)[0])

    def test_approved_manual_rule_preview_move_and_undo_preserve_assignments(self):
        self.source = self.destination
        catch_all = os.path.join(self.source, "Samples", "One-Shots", "Other One-Shots")
        paths = [self.sample(f"Quasar {index}.wav", ["Sounds|Snare"], catch_all) for index in range(20)]
        candidate = rule_suggester.suggest_rules(self.source, min_files=5)[0]

        def reload_test_rules():
            with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
                data = json.load(handle)
            sorter_engine.DRUM_KEYWORDS = data.get("DRUM_KEYWORDS", sorter_engine.DRUM_KEYWORDS)
            sorter_engine.RULE_METADATA = data.get("RULE_METADATA", sorter_engine.RULE_METADATA)
            sorter_engine.LEARNED_RULE_CANDIDATES = data["LEARNED_RULE_CANDIDATES"]

        with mock.patch.object(sorter_engine, "load_external_config", side_effect=reload_test_rules):
            rule_suggester.add_suggestions_as_candidates([candidate])
            self.assertEqual("pending", sorter_engine.LEARNED_RULE_CANDIDATES[0]["status"])
            sorter_engine.review_learning_candidate("quasar", "Snares", "approved")
            self.assertEqual(["Sounds|Snare"], sorter_engine.LEARNED_RULE_CANDIDATES[0]["evidence_tags"])
        preview = self.run_sorter()
        self.assertEqual(20, len(preview.preview_records))
        self.assertTrue(all(record["reason"] == "filename_override" for record in preview.preview_records))
        self.assertTrue(all(record["tag_suggestion"]["status"] == "supports existing classification"
                            for record in preview.preview_records))
        moved = self.run_sorter(preview=False, copy_mode=False, timeout=30)
        self.assertEqual([], moved.operation_errors)
        for record in preview.preview_records:
            destination = os.path.join(record["destination"], record["filename"])
            self.assertTrue(os.path.isfile(destination))
            self.assertEqual(["Sounds|Snare"], ableton_tags.sample_tags(destination))
        result = sorter_engine.undo_move_log(moved.move_log_path)
        self.assertEqual(20, result["restored"])
        for path in paths:
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(["Sounds|Snare"], ableton_tags.sample_tags(path))


class TagReviewDialogTests(unittest.TestCase):
    def test_review_lists_held_sounds_sortably_and_reveals_the_selected_file(self):
        import tkinter as tk
        import gui_theme
        import tag_review_dialog
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk unavailable: {error}")
        self.addCleanup(root.destroy)
        root.withdraw()
        library = os.path.join(tempfile.gettempdir(), "library")
        records = [
            {"source": os.path.join(library, "Kicks", "b.wav"), "reason": "tags_disagree", "kind": "type",
             "in_place": False, "live_tags": ["Sounds|Snare"], "live_says": "Snares",
             "planned_folder": os.path.join("Samples", "One-Shots", "Kicks")},
            {"source": os.path.join(library, "Samples", "One-Shots", "Kicks", "a.wav"), "reason": "tags_disagree",
             "kind": "loop", "in_place": True, "live_tags": ["Type|Loop"], "live_says": "Loop",
             "planned_folder": os.path.join("Samples", "One-Shots", "Kicks")},
            {"source": "other.wav", "reason": "already_organized"},
        ]
        held = tag_review_dialog.held_records({"skipped": records})
        self.assertEqual(2, len(held))
        self.assertIn("2 sounds", tag_review_dialog.summary_card(held)[0])
        self.assertIn("how the app would file", tag_review_dialog.summary_card(held)[1])
        self.assertIsNone(tag_review_dialog.summary_card([]))
        with mock.patch.object(gui_theme, "center_window") as center:
            window = tag_review_dialog.open_tag_review(root, held, library)
        center.assert_called_once_with(window, root)
        intro = next(child for child in window.winfo_children()
                     if child.winfo_class() == "Label")
        self.assertIn("folder", intro.cget("text"))
        tree = next(child for child in window.winfo_children()
                    for child in [child, *child.winfo_children()] if child.winfo_class() == "Treeview")
        self.assertEqual("Kicks (already filed)", tree.set("1", "app"))
        self.assertTrue(tree.heading("sound", "text").endswith("<>"))
        window.tk.call(tree.heading("sound", "command"))
        self.assertEqual(["1", "0"], list(tree.get_children()))
        tree.selection_set("0")
        show = next(child for frame in window.winfo_children() for child in frame.winfo_children()
                    if child.winfo_class() == "Button" and child.cget("text") == "Show in folder")
        with mock.patch.object(gui_theme, "reveal_file_in_explorer") as reveal:
            show.invoke()
        reveal.assert_called_once_with(records[0]["source"])
        window.destroy()