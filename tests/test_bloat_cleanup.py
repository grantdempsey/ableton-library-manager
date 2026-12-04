import array
import gzip
import json
import os
import math
import struct
import tempfile
import threading
import unittest
from unittest import mock
import wave
import zipfile

import ableton_tags
import sorter_engine
import sound_match
import clutter_priorities

try:
    import soundfile as _soundfile
except (ImportError, OSError):
    _soundfile = None


class BloatCleanupTests(unittest.TestCase):
    def test_folder_review_reads_indexed_audio_only_without_scanning_and_protects_favorites(self):
        chosen = self.add_asset(os.path.join("Samples", "Chosen", "A.wav"))
        nested = self.add_asset(os.path.join("Samples", "Chosen", "Nested", "B.flac"))
        favorite = self.add_asset(os.path.join("Samples", "Chosen", "Favorite.wav"), tags=("favorite",))
        missing = self.add_asset(os.path.join("Samples", "Chosen", "Missing.wav"))
        os.remove(missing)
        self.add_asset(os.path.join("Samples", "Chosen", "Notes.txt"))
        self.add_asset(os.path.join("Samples", "Chosen sibling", "Outside.wav"))
        protected = self.add_asset(os.path.join("Serum 2 Presets", "Tables", "Resource.wav"))
        unindexed = os.path.join(self.root, "Samples", "Chosen", "Unindexed.wav")
        with open(unindexed, "wb") as handle:
            handle.write(b"not indexed")
        info = os.stat(chosen)
        sorter_engine.save_bloat_review_decisions([{
            "path": chosen, "size": info.st_size, "modified_ns": info.st_mtime_ns, "decision": "keep",
        }])
        progress = mock.Mock()
        with mock.patch.object(sorter_engine, "analyze_bloat_candidates") as scan, \
                mock.patch.object(sorter_engine, "get_indexed_asset") as per_file_query:
            result = sorter_engine.collect_folder_review(
                self.root, os.path.dirname(chosen), progress_callback=progress,
            )
        self.assertEqual({chosen, nested, favorite}, {item["path"] for item in result["items"]})
        self.assertEqual(0, result["protected"])
        self.assertEqual([missing], [item["path"] for item in result["issues"]])
        self.assertTrue(all(item["evidence"] == "manual" for item in result["items"]))
        self.assertEqual("keep", next(item["decision"] for item in result["items"] if item["path"] == chosen))
        scan.assert_not_called()
        per_file_query.assert_not_called()
        progress.assert_called()
        whole = sorter_engine.collect_folder_review(self.root, self.root)
        self.assertNotIn(protected, {item["path"] for item in whole["items"]})
        self.assertEqual(1, whole["protected"])

    def test_folder_review_rejects_outside_or_missing_folders_and_honors_cancel(self):
        self.add_asset("Audio.wav")
        with self.assertRaises(ValueError):
            sorter_engine.collect_folder_review(self.root, self.temporary.name)
        with self.assertRaises(NotADirectoryError):
            sorter_engine.collect_folder_review(self.root, os.path.join(self.root, "Missing"))
        cancel = threading.Event()
        with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
            sorter_engine.collect_folder_review(
                self.root, self.root, cancel_event=cancel,
                progress_callback=lambda _message: cancel.set(),
            )
        with mock.patch.object(sorter_engine, "list_indexed_assets") as query:
            with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
                sorter_engine.collect_folder_review(self.root, self.root, cancel_event=cancel)
        query.assert_not_called()

    def test_folder_review_reports_linked_file_without_following_it(self):
        sound = self.add_asset("Linked.wav")
        check = sorter_engine._check_unlinked_path

        def verify(path):
            if os.fspath(path) == sound:
                raise ValueError("Linked paths are not supported")
            return check(path)

        with mock.patch.object(sorter_engine, "_check_unlinked_path", side_effect=verify):
            result = sorter_engine.collect_folder_review(self.root, self.root)
        self.assertEqual([], result["items"])
        self.assertEqual(sound, result["issues"][0]["path"])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = os.path.join(self.temporary.name, "library")
        self.cold_storage = os.path.join(self.temporary.name, "cold-storage")
        os.makedirs(self.root)
        self.index = os.path.join(self.temporary.name, "assets.db")
        self.logs = os.path.join(self.temporary.name, "logs")
        self.index_patch = mock.patch.object(sorter_engine, "ASSET_INDEX_FILE", self.index)
        self.log_patch = mock.patch.object(sorter_engine, "MOVE_LOG_DIR", self.logs)
        self.index_patch.start()
        self.log_patch.start()
        self.addCleanup(self.index_patch.stop)
        self.addCleanup(self.log_patch.stop)

    def test_review_priorities_are_neutral_unless_chosen_and_use_separate_folder_scopes(self):
        neutral = clutter_priorities.validate({})
        suggested = clutter_priorities.starter()
        path = os.path.join(self.root, "Samples", "One-Shots", "Sound FX", "laser.wav")
        folder = clutter_priorities.sound_folder(path, self.root, ["role"])
        self.assertEqual("Normal", clutter_priorities.lookup(neutral, folder))
        self.assertEqual("Review first", clutter_priorities.lookup(suggested, folder))
        for kind, expected in (("One-Shots", "Review first"), ("Loops", "Review last")):
            settings = clutter_priorities.validate({
                "One-Shots": {"Custom": "Review first"}, "Loops": {"Custom": "Review last"},
            })
            path = os.path.join(self.root, "Samples", kind, "Custom", "sound.wav")
            self.assertEqual(expected, clutter_priorities.lookup(
                settings, clutter_priorities.sound_folder(path, self.root, ["role"]),
            ))
        loop = os.path.join(self.root, "Samples", "Loops", "120 BPM", "Vocals", "C", "voice.wav")
        self.assertEqual(("Loops", "Vocals"), clutter_priorities.sound_folder(
            loop, self.root, ["bpm", "role", "key"],
        ))
        self.assertIsNone(clutter_priorities.sound_folder(loop, self.root, ["bpm", "key"]))
        outside = os.path.join(self.temporary.name, "elsewhere", "sound.wav")
        self.assertEqual("Normal", clutter_priorities.lookup(
            suggested, clutter_priorities.sound_folder(outside, self.root, ["role"]),
        ))

    def test_review_priority_saves_preserve_rules_and_reject_stale_or_invalid_edits(self):
        config = os.path.join(self.temporary.name, "config.json")
        with mock.patch.object(sorter_engine, "CONFIG_FILE", config):
            neutral = sorter_engine.load_clutter_review_priorities()
            original = sorter_engine._default_config()
            sorter_engine._write_config(original, create_backup=False)
            suggested = clutter_priorities.starter()
            sorter_engine.save_clutter_review_priorities(suggested, expected=neutral)
            with open(config, encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(suggested, saved.pop(clutter_priorities.CONFIG_KEY))
            self.assertEqual(original, saved)
            self.assertEqual(suggested, sorter_engine.load_clutter_review_priorities())
            with open(config, "rb") as handle:
                before = handle.read()
            with self.assertRaisesRegex(ValueError, "changed elsewhere"):
                sorter_engine.save_clutter_review_priorities(neutral, expected=neutral)
            with self.assertRaises(ValueError):
                sorter_engine.save_clutter_review_priorities(
                    {"Loops": {"Vocals": "Quarantine"}}, expected=suggested,
                )
            with open(config, "rb") as handle:
                self.assertEqual(before, handle.read())
            with open(config, "w", encoding="utf-8") as handle:
                handle.write("{broken")
            with self.assertRaises(ValueError):
                sorter_engine.load_clutter_review_priorities()

    def test_review_priorities_do_not_change_duplicate_evidence_or_cleanup_permission(self):
        first = self.add_asset(os.path.join("Samples", "One-Shots", "Foley", "a.wav"))
        second = self.add_asset(os.path.join("Samples", "One-Shots", "Foley", "b.wav"))
        for path in (first, second):
            with open(path, "wb") as handle:
                handle.write(b"same audio")
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
        config = os.path.join(self.temporary.name, "config.json")
        with mock.patch.object(sorter_engine, "CONFIG_FILE", config):
            before = sorter_engine.analyze_bloat_candidates(self.root, scan_audio=False)
            sorter_engine.save_clutter_review_priorities(
                clutter_priorities.starter(), expected=sorter_engine.load_clutter_review_priorities(),
            )
            after = sorter_engine.analyze_bloat_candidates(self.root, scan_audio=False)
        self.assertEqual(before["cleanup_candidates"], after["cleanup_candidates"])
        self.assertTrue(after["cleanup_candidates"])
        self.assertTrue(os.path.isfile(first))
        self.assertTrue(os.path.isfile(second))

    def test_quick_similar_groups_are_review_only_not_cleanup_candidates(self):
        first = self.add_asset(os.path.join("Samples", "first.wav"))
        second = self.add_asset(os.path.join("Samples", "second.wav"))
        with mock.patch.object(sound_match, "review_sound_groups",
                               return_value=[{"paths": [first, second], "scores": [None, 0.99]}]):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False, scan_audio=False,
            )
        self.assertEqual([[first, second]], report["similar_sound_groups"])
        self.assertEqual([], report["cleanup_candidates"])
        grouped = [item for item in report["review_candidates"] if item.get("similar_group")]
        self.assertEqual({first, second}, {item["path"] for item in grouped})
        self.assertTrue(all("Very similar one-shots" in item["reason"] for item in grouped))
        self.assertEqual({first: None, second: 0.99},
                         {item["path"]: item["similarity_score"] for item in grouped})
        self.assertTrue(all(item["similarity_reference"] == first for item in grouped))

    def test_duplicate_review_combines_exact_and_near_without_clutter_findings(self):
        first = self.add_wav_asset(os.path.join("One-Shots", "first.wav"), [1000, -1000] * 100)
        copy = self.add_wav_asset(os.path.join("One-Shots", "copy.wav"), [1000, -1000] * 100)
        near_first = self.add_wav_asset(os.path.join("Loops", "variation-one.wav"), [1000, -1000] * 101)
        near_second = self.add_wav_asset(os.path.join("Loops", "variation-two.wav"), [1000, -1000] * 102)
        clutter = self.add_asset(os.path.join("Loops", "Full Drum Loop 120 BPM.wav"))
        with mock.patch.object(sound_match, "review_sound_groups",
                               return_value=[{"paths": [near_first, near_second],
                                              "scores": [None, 0.99]}]) as groups:
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_audio=False, review_scope="duplicates",
            )
        groups.assert_called_once()
        self.assertEqual(1, report["summary"]["duplicate_groups"])
        self.assertEqual([[near_first, near_second]], report["similar_sound_groups"])
        paths = {item["path"] for item in report["review_candidates"]}
        self.assertTrue({near_first, near_second}.issubset(paths))
        self.assertNotIn(clutter, paths)
        cleanup = {item["path"] for item in report["cleanup_candidates"]}
        self.assertEqual(1, len(cleanup))
        self.assertTrue(cleanup.issubset({first, copy}))
        self.assertTrue(cleanup.isdisjoint({near_first, near_second}))

        with mock.patch.object(sound_match, "review_sound_groups") as groups:
            clutter_report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_audio=False, review_scope="clutter",
            )
        groups.assert_not_called()
        self.assertEqual([], clutter_report["duplicate_groups"])
        self.assertEqual([], clutter_report["similar_sound_groups"])
        self.assertEqual([], clutter_report["cleanup_candidates"])
        self.assertIn(clutter, {item["path"] for item in clutter_report["review_candidates"]})
        self.assertTrue(paths.isdisjoint({item["path"] for item in clutter_report["review_candidates"]}))

    def test_duplicate_scope_preserves_sampled_near_matches_while_clutter_skips_them(self):
        samples = [int(12000 * math.sin(index * 0.17)) for index in range(4096)]
        first = self.add_wav_asset(os.path.join("Kicks", "Kick A.wav"), samples)
        second = self.add_wav_asset(os.path.join("Kicks", "Kick B.wav"),
                                    [int(value * 0.9) for value in samples])
        with mock.patch.object(sound_match, "review_sound_groups", return_value=[]):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, review_scope="duplicates",
            )
            clutter = sorter_engine.analyze_bloat_candidates(
                self.root, review_scope="clutter",
            )
        self.assertTrue(report["near_duplicate_matches"])
        self.assertEqual({first, second}, {item["path"] for item in report["review_candidates"]})
        self.assertEqual([], report["cleanup_candidates"])
        self.assertEqual([], clutter["near_duplicate_matches"])
        self.assertEqual([], clutter["review_candidates"])
        with mock.patch.object(sorter_engine, "_file_identity",
                               side_effect=AssertionError("Near review must not hash full files")), \
                mock.patch.object(sound_match, "review_sound_groups",
                                  return_value=[{"paths": [first, second], "scores": [None, 0.99]}]):
            near = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False, review_scope="duplicates",
            )
        self.assertTrue(near["summary"]["duplicate_scan_skipped"])
        self.assertTrue(near["near_duplicate_matches"])
        self.assertEqual([[first, second]], near["similar_sound_groups"])
        self.assertEqual({first, second}, {item["path"] for item in near["review_candidates"]})
        self.assertTrue(all(item["evidence"] == "possible" for item in near["review_candidates"]))
        self.assertEqual([], near["cleanup_candidates"])

    def test_listening_priorities_are_clear_name_clues_not_cleanup_permissions(self):
        suggested = {
            self.add_asset("Loops/Song Starter 120 BPM.wav"): "full mix or song starter",
            self.add_asset("Loops/Full Drum Loop 120 BPM.wav"): "full kit",
            self.add_asset("Loops/Pluck Wet 120 BPM.wav"): "wet or reverberated",
        }
        excluded = {
            self.add_asset("Loops/Favorite Wet Loop.wav", tags=("favorite",)),
            self.add_asset("Loops/Top Loops/Drum Loop.wav"),
            self.add_asset("Loops/Full Drum Top Loop.wav"),
            self.add_asset("Loops/Dry Reverb Loop.wav"),
            self.add_asset("One-Shots/Wet Pluck.wav"),
            self.add_asset("Loops/Ambience/Wet Texture Loop.wav"),
        }
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, scan_audio=False,
        )
        candidates = {item["path"]: item for item in report["review_candidates"]}
        for path, clue in suggested.items():
            path = os.path.normpath(path)
            self.assertIn(clue, candidates[path]["reason"])
            self.assertEqual("clue", candidates[path]["evidence"])
            self.assertTrue(os.path.isfile(path))
        self.assertTrue(set(map(os.path.normpath, excluded)).isdisjoint(candidates))
        self.assertEqual([], report["cleanup_candidates"])

    def test_clutter_report_omits_favorites_from_findings_and_pack_details(self):
        favorite = self.add_asset(os.path.join("Loops", "Full Wet Drum Loop.wav"), tags=("favorite",))
        ordinary = self.add_asset(os.path.join("Loops", "Full Wet Drum Loop 2.wav"))
        self.add_als_project(
            "Favorite Set.als",
            """<Ableton><LiveSet><SampleRef><FileRef>
            <RelativePathType Value="6"/>
            <RelativePath Value="Loops/Full Wet Drum Loop.wav"/>
            </FileRef></SampleRef></LiveSet></Ableton>""",
        )
        for scan_audio in (False, True):
            with self.subTest(scan_audio=scan_audio):
                report = sorter_engine.analyze_bloat_candidates(
                    self.root, scan_audio=scan_audio, review_scope="clutter",
                    folder_average_size_bytes=1,
                )
                self.assertEqual({ordinary}, {item["path"] for item in report["review_candidates"]})
                self.assertEqual(1, report["summary"]["favorites_excluded_count"])
                self.assertEqual(1, report["summary"]["indexed_count"])
                self.assertNotIn(favorite, {
                    item["path"] for items in report["signal_buckets"].values() for item in items
                })
                for group in report["pack_review"]["large_audio_folders"]:
                    self.assertNotIn(favorite, group["example_paths"])
                    self.assertEqual(1, group["file_count"])
                self.assertEqual([], report["cleanup_candidates"])
                self.assertEqual(1, report["project_usage"]["matched_project_references"])
                self.assertEqual(0, report["project_usage"]["unmatched_project_references"])

    def test_clutter_excludes_serum_resources_but_keeps_independent_audio(self):
        resources = {
            self.add_asset(os.path.join("Serum 2 Presets", "Tables", "Starter.wav")),
            self.add_asset(os.path.join("sErUm 2 PrEsEtS", "Samples", "Starter.flac")),
            self.add_asset(os.path.join("Serum 2 Presets", "Multisamples", "Missing.wav")),
        }
        os.remove(os.path.join(self.root, "Serum 2 Presets", "Multisamples", "Missing.wav"))
        audio = {
            self.add_wav_asset(os.path.join("Samples", "One-Shots", "Serum Inspired", "Starter.wav"),
                               [1000, -1000] * 100),
            self.add_wav_asset(os.path.join("Samples", "Loops", "Starter.wav"),
                               [1000, -1000] * 101),
        }
        self.add_asset(os.path.join("Samples", "Starter Favorite.wav"), tags=("favorite",))
        self.add_als_project(
            "Serum Set.als",
            """<Ableton><LiveSet><SampleRef><FileRef>
            <RelativePathType Value="6"/>
            <RelativePath Value="Serum 2 Presets/Tables/Starter.wav"/>
            </FileRef></SampleRef></LiveSet></Ableton>""",
        )

        report = sorter_engine.analyze_bloat_candidates(
            self.root, review_scope="clutter", learned_words=("starter",),
        )

        self.assertEqual(audio, {item["path"] for item in report["review_candidates"]})
        self.assertEqual(2, report["summary"]["indexed_count"])
        self.assertEqual(3, report["summary"]["serum_excluded_count"])
        self.assertEqual(1, report["summary"]["favorites_excluded_count"])
        self.assertEqual(0, report["summary"]["unreadable_count"])
        self.assertEqual(2, report["summary"]["learned_word_match_count"])
        self.assertEqual(0, report["asset_audit"]["unindexed_audio_count"])
        self.assertEqual(0, report["asset_audit"]["missing_indexed_audio_count"])
        self.assertEqual(1, report["project_usage"]["matched_project_references"])
        self.assertEqual(0, report["project_usage"]["unmatched_project_references"])
        self.assertTrue(resources.isdisjoint({
            item["path"] for items in report["signal_buckets"].values() for item in items
        }))

    def test_serum_resources_are_excluded_from_duplicate_and_combined_reviews(self):
        resources = {
            self.add_wav_asset(os.path.join("Serum 2 Presets", folder, "copy.wav"),
                               [1000, -1000] * 100)
            for folder in ("Tables", "Samples", "Multisamples")
        }
        audio = {
            self.add_wav_asset(os.path.join("Samples", "first.wav"), [1000, -1000] * 100),
            self.add_wav_asset(os.path.join("Samples", "second.wav"), [1000, -1000] * 100),
        }

        for scope in ("duplicates", "all"):
            with self.subTest(scope=scope), mock.patch.object(
                sound_match, "review_sound_groups", return_value=[],
            ):
                report = sorter_engine.analyze_bloat_candidates(
                    self.root, review_scope=scope, scan_audio=False,
                )
                self.assertEqual(1, report["summary"]["duplicate_groups"])
                self.assertEqual(2, report["summary"]["indexed_count"])
                self.assertEqual(3, report["summary"]["serum_excluded_count"])
                cleanup = {item["path"] for item in report["cleanup_candidates"]}
                self.assertEqual(1, len(cleanup))
                self.assertTrue(cleanup.issubset(audio))
                self.assertTrue(resources.isdisjoint({
                    item["path"] for item in report["review_candidates"]
                }))
                self.assertTrue(resources.isdisjoint({
                    item["path"] for items in report["signal_buckets"].values() for item in items
                }))
        self.assertEqual(resources | audio, {
            item["path"] for item in sorter_engine.list_indexed_assets(library_root=self.root, limit=-1)
        })
        self.assertTrue(all(os.path.isfile(path) for path in resources | audio))

    def test_long_loop_priority_uses_real_duration_and_exempts_recordings(self):
        loop = self.add_wav_asset("Loops/Bass Loop.wav", [1000, -1000] * 16, sample_rate=1)
        boundary = self.add_wav_asset("Loops/Short Loop.wav", [1100, -1100] * 15, sample_rate=1)
        ambience = self.add_wav_asset("Loops/Ambience Loop.wav", [1200, -1200] * 17, sample_rate=1)
        field = self.add_wav_asset("Field Recordings/River Loop.wav", [1300, -1300] * 18, sample_rate=1)
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, long_audio_threshold_seconds=30,
        )
        reasons = {item["path"]: item["reason"] for item in report["review_candidates"]}
        self.assertIn("Long loop (32.0 seconds)", reasons[os.path.normpath(loop)])
        self.assertNotIn("Long loop", reasons.get(os.path.normpath(boundary), ""))
        for path in (ambience, field):
            path = os.path.normpath(path)
            self.assertNotIn("Long loop", reasons.get(path, ""))
            self.assertNotIn("Long audio", reasons.get(path, ""))
        self.assertEqual([], report["cleanup_candidates"])

    def test_clutter_keeps_length_findings_without_sampling_audio_and_reuses_headers(self):
        loop = self.add_wav_asset("Loops/Bass Loop.wav", [1000, -1000] * 16, sample_rate=1)
        options = dict(review_scope="clutter", scan_audio=True, long_audio_threshold_seconds=30)
        with mock.patch.object(sorter_engine, "_inspect_pcm_health") as inspect:
            report = sorter_engine.analyze_bloat_candidates(self.root, **options)
        inspect.assert_not_called()
        self.assertIn("Long loop (32.0 seconds)", report["review_candidates"][0]["reason"])
        self.assertEqual(1, report["summary"]["audio_length_checked_count"])
        self.assertEqual(0, report["summary"]["audio_health_checked_count"])
        import audio_duration
        with mock.patch.object(audio_duration, "_read_duration") as read:
            again = sorter_engine.analyze_bloat_candidates(self.root, **options)
        read.assert_not_called()
        self.assertEqual(0, report["summary"].pop("audio_clutter_cache_hit_count"))
        self.assertEqual(1, again["summary"].pop("audio_clutter_cache_hit_count"))
        self.assertEqual(report, again)
        self.assertTrue(os.path.isfile(loop))

    def test_clutter_includes_audio_content_hints_without_cleanup_permission(self):
        tone = [6000, -6000] * 500
        padded = self.add_wav_asset("padded.wav", tone + [0] * 11000, sample_rate=1000)
        gap = self.add_wav_asset("gap.wav", tone + [0] * 4000 + tone, sample_rate=1000)
        spike = self.add_wav_asset("spike.wav", [0] * 3000 + [16000] + [0] * 2999,
                                   sample_rate=1000)
        boundary_start = self.add_wav_asset(
            "boundary-start.wav", [12000] * 2999 + [0], sample_rate=1000,
        )
        boundary_end = self.add_wav_asset(
            "boundary-end.wav", [0] + [12000] * 2999, sample_rate=1000,
        )
        passage = [0] + [int(6000 * math.sin(index * 0.13)) for index in range(3998)] + [0]
        repeated = self.add_wav_asset("repeated.wav", passage * 8, sample_rate=1000)
        broken = self.add_asset("broken.wav")
        report = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        candidates = {item["path"]: item for item in report["review_candidates"]}
        for path, hint in (
            (padded, "Excessive dead space"),
            (gap, "Excessive dead space"),
            (spike, "Mostly quiet with a brief spike"),
            (repeated, "Repeated passage"),
            (broken, "Couldn't decode audio"),
        ):
            with self.subTest(hint=hint):
                self.assertIn(path, candidates)
                self.assertIn(hint, candidates[path]["reason"])
                self.assertEqual("clue", candidates[path]["evidence"])
                self.assertTrue(os.path.isfile(path))
        for path in (boundary_start, boundary_end):
            with self.subTest(path=path):
                self.assertNotIn(path, candidates)
                findings = sorter_engine._inspect_audio_clutter(path, _soundfile)
                self.assertFalse(any("Abrupt" in finding for finding in findings))
        self.assertEqual([], report["cleanup_candidates"])
        self.assertEqual([], report["near_duplicate_matches"])

    def test_audio_clutter_thresholds_preserve_short_pauses_quiet_tails_and_nonrepeating_audio(self):
        cases = (
            ("boundary", [6000] * 6000 + [0] * 6000, True),
            ("short-pause", [6000] * 1000 + [0] * 1999, False),
            ("small-fraction", [6000] * 2001 + [0] * 2000, False),
            ("quiet-tail", [6000] * 1000 + [10] * 3000, False),
            ("rhythmic-pauses", ([6000] * 100 + [0] * 900) * 5, False),
            ("both-edges", [0] * 3000 + [6000] * 6000 + [0] * 3000, True),
        )
        for name, samples, flagged in cases:
            path = self.add_wav_asset(name + ".wav", samples, sample_rate=1000)
            for decoder in (None, _soundfile):
                with self.subTest(name=name, decoder=decoder is not None):
                    reasons = sorter_engine._inspect_audio_clutter(path, decoder)
                    self.assertEqual(flagged, any("Excessive dead space" in reason for reason in reasons))
        ordinary = self.add_wav_asset("varied.wav",
                                     [int(6000 * math.sin(index * 0.137)) for index in range(32000)],
                                     sample_rate=1000)
        reasons = sorter_engine._inspect_audio_clutter(ordinary, _soundfile)
        self.assertFalse(any("Repeated passage" in reason for reason in reasons))

    def test_short_sound_tails_do_not_trigger_dead_space_but_real_gaps_still_do(self):
        cases = (
            ("short-tail", [6000] * 100 + [0] * 3900, False),
            ("ten-second-tail", [6000] * 1000 + [0] * 9000, False),
            ("longer-tail", [6000] * 1000 + [0] * 9001, True),
            ("short-internal-gap", [6000] * 1000 + [0] * 4000 + [6000] * 1000, True),
            ("short-leading-gap", [0] * 3000 + [6000] * 1000, True),
            ("short-edges", [0] * 1000 + [6000] * 1000 + [0] * 3000, False),
            ("silent", [0] * 4000, True),
        )
        numpy = sorter_engine._get_bloat_numpy()
        for name, samples, flagged in cases:
            path = self.add_wav_asset(name + ".wav", samples, sample_rate=1000)
            for engine in (None, numpy):
                for decoder in (None, _soundfile):
                    with self.subTest(name=name, decoder=decoder is not None, numpy=engine is not None), \
                            mock.patch.object(sorter_engine, "_get_bloat_numpy", return_value=engine):
                        reasons = sorter_engine._inspect_audio_clutter(path, decoder)
                        self.assertEqual(flagged, any("Excessive dead space" in reason for reason in reasons))

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_clutter_missing_mp3_decoder_is_unchecked_not_a_clutter_finding(self):
        path = self.add_asset("ordinary.mp3")
        formats = {name: description for name, description in _soundfile.available_formats().items()
                   if name != "MP3"}
        with mock.patch.object(_soundfile, "available_formats", return_value=formats):
            report = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertNotIn(path, {item["path"] for item in report["review_candidates"]})
        self.assertEqual(1, report["summary"]["audio_clutter_unavailable_count"])
        self.assertIn("does not support MP3", report["audio_clutter_unchecked"][0]["reason"])
        self.assertTrue(os.path.isfile(path))

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_clutter_failed_mp3_decode_is_unchecked_and_retried(self):
        path = self.add_asset("ordinary.mp3")
        for _ in range(2):
            report = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
            self.assertNotIn(path, {item["path"] for item in report["review_candidates"]})
            self.assertEqual(1, report["summary"]["audio_clutter_unavailable_count"])
            self.assertEqual(0, report["summary"]["audio_clutter_cache_hit_count"])
            self.assertIn("could not be decoded", report["audio_clutter_unchecked"][0]["reason"])
        self.assertEqual([], report["cleanup_candidates"])
        self.assertTrue(os.path.isfile(path))

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_clutter_decodes_supported_mp3_and_keeps_real_content_findings(self):
        if not _soundfile.check_format("MP3", "MPEG_LAYER_III"):
            self.skipTest("MP3 encoding is not supported by this decoder")
        samples = [0.2 * math.sin(index * 0.05) if index < 44100 else 0.0
                   for index in range(529200)]
        path = self.add_soundfile_asset("padded.mp3", samples, "MP3", "MPEG_LAYER_III", 44100)
        report = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(1, report["summary"]["audio_clutter_checked_count"])
        self.assertEqual(0, report["summary"]["audio_clutter_unavailable_count"])
        candidate = next(item for item in report["review_candidates"] if item["path"] == path)
        self.assertIn("Excessive dead space", candidate["reason"])
        self.assertNotIn("Couldn't decode", candidate["reason"])
        self.assertEqual([], report["cleanup_candidates"])
        with mock.patch.object(sorter_engine, "_audio_clutter_findings", side_effect=EOFError("Incomplete MP3 decode")):
            with self.assertRaisesRegex(sorter_engine._UnsupportedAudioFormat, "no audio-content judgment"):
                sorter_engine._inspect_audio_clutter(path, _soundfile)

    def test_clutter_cache_reuses_findings_and_reapplies_current_name_preferences(self):
        padded = self.add_wav_asset("padded.wav", [6000] * 1000 + [0] * 11000, sample_rate=1000)
        plain = self.add_wav_asset("plain.wav", [1000, -1000] * 2000, sample_rate=1000)
        cold = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        messages = []
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter") as inspect:
            warm = sorter_engine.analyze_bloat_candidates(
                self.root, review_scope="clutter", progress_callback=messages.append,
            )
            preferred = sorter_engine.analyze_bloat_candidates(
                self.root, review_scope="clutter", learned_words=("plain",),
            )
        inspect.assert_not_called()
        self.assertEqual(2, warm["summary"].pop("audio_clutter_cache_hit_count"))
        self.assertEqual(0, cold["summary"].pop("audio_clutter_cache_hit_count"))
        self.assertEqual(cold, warm)
        self.assertTrue(any("2 reused from saved checks" in text for text in messages))
        self.assertIn(padded, {item["path"] for item in warm["review_candidates"]})
        self.assertIn(plain, {item["path"] for item in preferred["review_candidates"]})
        self.assertEqual([], preferred["cleanup_candidates"])

    def test_clutter_cache_invalidates_audio_edits_and_analysis_versions(self):
        path = self.add_wav_asset("sound.wav", [12000] * 4000, sample_rate=1000)
        sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        before = os.stat(path)
        with open(path, "r+b") as sound:
            sound.seek(44)
            sound.write(struct.pack("<h", -12000))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        original = sorter_engine._inspect_audio_clutter
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", wraps=original) as inspect:
            sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(1, inspect.call_count)
        with mock.patch.object(sorter_engine, "_BLOAT_CLUTTER_CACHE_VERSION",
                               sorter_engine._BLOAT_CLUTTER_CACHE_VERSION + 1), \
                mock.patch.object(sorter_engine, "_inspect_audio_clutter", wraps=original) as inspect:
            sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(1, inspect.call_count)

    def test_clutter_rechecks_cached_short_tail_findings_from_previous_version(self):
        path = self.add_wav_asset("short-tail.wav", [6000] * 100 + [0] * 3900, sample_rate=1000)
        with mock.patch.object(sorter_engine, "_BLOAT_CLUTTER_CACHE_VERSION", 3), \
                mock.patch.object(sorter_engine, "_inspect_audio_clutter",
                                  return_value=["Excessive dead space: old result"]):
            old = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertIn(path, {item["path"] for item in old["review_candidates"]})
        report = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(0, report["summary"]["audio_clutter_cache_hit_count"])
        self.assertNotIn(path, {item["path"] for item in report["review_candidates"]})
        warm = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(1, warm["summary"]["audio_clutter_cache_hit_count"])

    def test_clutter_cache_reports_corruption_and_retries_failed_checks(self):
        path = self.add_wav_asset("sound.wav", [1000, -1000] * 2000, sample_rate=1000)

        def changed_failure(*_args, **_kwargs):
            with open(path, "r+b") as sound:
                sound.seek(44)
                sound.write(struct.pack("<h", 2000))
            raise OSError("Read failed after the sound changed")

        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", side_effect=changed_failure):
            changed = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertIn("changed", changed["audio_clutter_unchecked"][0]["reason"])
        self.assertFalse(any("Couldn't decode" in item["reason"] for item in changed["review_candidates"]))
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", side_effect=OSError("Cannot read")):
            failed = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(1, failed["summary"]["audio_clutter_unavailable_count"])
        original = sorter_engine._inspect_audio_clutter
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", wraps=original) as inspect:
            sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(path, inspect.call_args.args[0])
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                connection.execute("UPDATE bloat_clutter_cache SET findings_json = '{broken'")
        finally:
            connection.close()
        with self.assertRaisesRegex(ValueError, "has been cleared.*Run the check again"):
            sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        retry = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(0, retry["summary"]["audio_clutter_cache_hit_count"])
        self.assertEqual(1, retry["summary"]["audio_clutter_checked_count"])

    def test_clutter_reports_completed_files_and_long_file_progress_without_ordered_waiting(self):
        slow = self.add_wav_asset("a-slow.wav", [1000] * 4000, sample_rate=1000)
        self.add_wav_asset("b-fast.wav", [1000] * 4000, sample_rate=1000)
        started = threading.Event()
        release = threading.Event()
        messages = []
        caller = threading.get_ident()

        def inspect(path, _decoder, *, progress, **_kwargs):
            if path == slow:
                progress(25, 100)
                started.set()
                self.assertTrue(release.wait(3), "Progress waited for the first sound")
            else:
                self.assertTrue(started.wait(3))
            return []

        def report(message):
            self.assertEqual(caller, threading.get_ident())
            messages.append(message)
            if "Checking audio for clutter: 1 of 2 sounds" in message:
                release.set()

        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", side_effect=inspect):
            result = sorter_engine.analyze_bloat_candidates(
                self.root, review_scope="clutter", progress_callback=report,
            )
        self.assertTrue(any("reading a-slow.wav (25% of its audio)" in text for text in messages))
        self.assertEqual(2, result["summary"]["audio_clutter_checked_count"])

    def test_clutter_cancellation_retains_completed_checks_but_not_incomplete_audio(self):
        slow = self.add_wav_asset("a-slow.wav", [1000] * 4000, sample_rate=1000)
        self.add_wav_asset("b-fast.wav", [1000] * 4000, sample_rate=1000)
        started = threading.Event()
        cancel = threading.Event()

        def inspect(path, _decoder, *, cancel_event, progress, **_kwargs):
            if path == slow:
                progress(25, 100)
                started.set()
                self.assertTrue(cancel_event.wait(3), "The audio worker did not stop")
                raise sorter_engine.BloatAnalysisCancelled("Stopped inside the sound")
            self.assertTrue(started.wait(3))
            return []

        def report(message):
            if "Checking audio for clutter: 1 of 2 sounds" in message:
                cancel.set()

        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", side_effect=inspect), \
                mock.patch.object(sorter_engine.performance_log, "record") as timing:
            with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
                sorter_engine.analyze_bloat_candidates(
                    self.root, review_scope="clutter", cancel_event=cancel, progress_callback=report,
                )
        self.assertEqual("cancelled", timing.call_args.kwargs["outcome"])
        original = sorter_engine._inspect_audio_clutter
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", wraps=original) as inspect:
            retry = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual(1, inspect.call_count)
        self.assertEqual(slow, inspect.call_args.args[0])
        self.assertEqual(1, retry["summary"]["audio_clutter_cache_hit_count"])

    def test_clutter_accelerated_peaks_preserve_findings_for_mono_stereo_and_multichannel(self):
        numpy = sorter_engine._get_bloat_numpy()
        if numpy is None:
            self.skipTest("NumPy is not installed")
        for channels in (1, 2, 3):
            values = numpy.zeros((32000, channels), dtype="float32")
            values[1000:6000, -1] = 0.4
            values[8000:16000, -1] = 0.4
            values[-1, -1] = 0.4
            results = []
            for accelerated in (False, True):
                position = 0

                def read(count):
                    nonlocal position
                    self.assertLessEqual(count, 4096)
                    block = values[position:position + count]
                    position += count
                    return block if accelerated else block.tolist()

                results.append(sorter_engine._audio_clutter_findings(
                    len(values), 1000, channels, read, numpy if accelerated else None, None,
                ))
            with self.subTest(channels=channels):
                self.assertEqual(results[0], results[1])

    def test_audio_clutter_checks_all_channels_and_rejects_invalid_samples(self):
        if _soundfile is None:
            self.skipTest("SoundFile is not installed")
        stereo = self.add_soundfile_asset(
            "stereo.wav", [[0.0, 0.3 if index % 2 else -0.3] for index in range(6000)],
            "WAV", "FLOAT", sample_rate=1000,
        )
        self.assertFalse(any("dead space" in reason for reason in
                             sorter_engine._inspect_audio_clutter(stereo, _soundfile)))
        invalid = self.add_soundfile_asset("invalid.wav", [float("nan")] * 3000,
                                           "WAV", "FLOAT", sample_rate=1000)
        with self.assertRaisesRegex(ValueError, "invalid audio samples"):
            sorter_engine._inspect_audio_clutter(invalid, _soundfile)

    def test_audio_clutter_reading_is_bounded_and_can_stop_inside_a_sound(self):
        path = self.add_wav_asset("long.wav", [6000] * 10000, sample_rate=1000)
        event = threading.Event()
        with wave.open(path, "rb") as audio:
            def read(count):
                self.assertLessEqual(count, 4096)
                values = struct.unpack("<" + "h" * count, audio.readframes(count))
                event.set()
                return [[value / 32768] for value in values]
            with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
                sorter_engine._audio_clutter_findings(10000, 1000, 1, read, None, event)
            self.assertEqual(4096, audio.tell())

    def test_audio_clutter_keeps_changed_files_and_does_not_judge_unsupported_formats_or_favorites(self):
        path = self.add_wav_asset("padded.wav", [6000] * 1000 + [0] * 3000, sample_rate=1000)
        favorite = self.add_asset("favorite.wav", tags=("favorite",))
        unsupported = self.add_asset("unsupported.wma")
        inspect = sorter_engine._inspect_audio_clutter
        def change_after_read(source, *args, **kwargs):
            self.assertNotEqual(favorite, source)
            reasons = inspect(source, *args, **kwargs)
            with open(source, "ab") as handle:
                handle.write(b"changed")
            return reasons
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", side_effect=change_after_read):
            report = sorter_engine.analyze_bloat_candidates(self.root, review_scope="clutter")
        self.assertEqual([], report["review_candidates"])
        unchecked = {item["path"]: item["reason"] for item in report["audio_clutter_unchecked"]}
        self.assertIn("changed", unchecked[path])
        self.assertIn("format", unchecked[unsupported])
        self.assertNotIn(favorite, unchecked)
        self.assertEqual(2, report["summary"]["audio_clutter_unavailable_count"])
        self.assertTrue(os.path.isfile(path))
        connection = sorter_engine._asset_index_connection()
        try:
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM bloat_clutter_cache").fetchone()[0])
        finally:
            connection.close()

    def test_placement_only_findings_do_not_enter_clutter_but_real_clues_still_do(self):
        ordinary = self.add_wav_asset(os.path.join("Needs review", "texture.wav"), [1000, -1000] * 16)
        loop = self.add_wav_asset(os.path.join("Needs review", "Full Wet Bass Loop.wav"),
                                  [1000, -1000] * 16, sample_rate=1)
        for path in (ordinary, loop):
            sorter_engine.index_asset(path, self.root, "audio_fallback", 0.35, [])
        for scope in ("all", "clutter"):
            with self.subTest(scope=scope):
                report = sorter_engine.analyze_bloat_candidates(
                    self.root, scan_audio=False, scan_duplicates=False,
                    review_scope=scope, long_audio_threshold_seconds=30,
                )
                reasons = {item["path"]: item["reason"] for item in report["review_candidates"]}
                self.assertNotIn(ordinary, reasons)
                self.assertIn(loop, reasons)
                self.assertNotIn("placement", reasons[loop])
                self.assertTrue(sorter_engine.needs_placement_review(
                    {"reason": "audio_fallback", "confidence": 0.35},
                ))

    def test_bloat_analysis_can_be_cancelled_before_start(self):
        cancel_event = threading.Event()
        cancel_event.set()
        with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
            sorter_engine.analyze_bloat_candidates(
                self.root, cancel_event=cancel_event,
            )

    def test_bloat_analysis_can_be_cancelled_during_duplicate_hashing(self):
        for name in ("duplicate-a.wav", "duplicate-b.wav"):
            path = os.path.join(self.root, name)
            with open(path, "wb") as handle:
                handle.write(b"same file contents")
            sorter_engine.index_asset(path, self.root, "test", 1.0, [])

        cancel_event = threading.Event()

        def progress(message):
            if message == "Checking exact duplicates…":
                cancel_event.set()

        with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
            sorter_engine.analyze_bloat_candidates(
                self.root, scan_audio=False, progress_callback=progress,
                cancel_event=cancel_event,
            )

    def add_asset(self, name, tags=(), live_tag=None):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(name.encode())
        if "favorite" in tags:
            ableton_tags.prepare_collection_edit(
                [path], ableton_tags.RED_COLLECTION_ID,
            ).commit()
        sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, tags)
        if "favorite" in tags:
            sorter_engine.refresh_live_tag_cache([path])
        if live_tag:
            ableton_tags.prepare_edit([path], live_tag).commit()
            sorter_engine.refresh_live_tag_cache([path])
        return path

    def add_wav_asset(self, name, samples, sample_rate=44100):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        frames = struct.pack("<" + "h" * len(samples), *samples) if samples else b""
        with wave.open(path, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            handle.writeframes(frames)
        sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
        return path

    def add_flac_asset(self, name, samples, sample_rate=44100):
        if _soundfile is None:
            self.skipTest("SoundFile is not installed")
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _soundfile.write(
            path, samples, sample_rate, format="FLAC", subtype="PCM_16",
        )
        sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
        return path

    def add_soundfile_asset(
        self, name, samples, format_name, subtype, sample_rate=44100,
    ):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _soundfile.write(
            path, samples, sample_rate, format=format_name, subtype=subtype,
        )
        sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
        return path

    def add_als_project(self, name, xml, *, compressed=True):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        content = xml.encode("utf-8")
        if compressed:
            content = gzip.compress(content)
        with open(path, "wb") as handle:
            handle.write(content)
        return path

    def add_aiff_asset(
        self, name, samples, *, declared_frames=None, aifc=False, compression=b"NONE",
    ):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        exponent = math.floor(math.log2(44100))
        mantissa = round(44100 / (2 ** exponent) * (1 << 63))
        extended_rate = (exponent + 16383).to_bytes(2, "big") + mantissa.to_bytes(8, "big")
        common = (
            (1).to_bytes(2, "big")
            + (len(samples) if declared_frames is None else declared_frames).to_bytes(4, "big")
            + (16).to_bytes(2, "big")
            + extended_rate
        )
        form_type = b"AIFC" if aifc else b"AIFF"
        if aifc:
            common += compression + b"\x04test"

        def chunk(chunk_id, data):
            return (
                chunk_id + len(data).to_bytes(4, "big") + data
                + (b"\x00" if len(data) % 2 else b"")
            )

        sound_data = b"\x00" * 8 + struct.pack(">" + "h" * len(samples), *samples)
        body = form_type + chunk(b"COMM", common) + chunk(b"SSND", sound_data)
        with open(path, "wb") as handle:
            handle.write(b"FORM" + len(body).to_bytes(4, "big") + body)
        sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])
        return path

    def test_preview_protects_favorites_and_manual_live_tags(self):
        ordinary = self.add_asset("ordinary.wav")
        favorite = self.add_asset("favorite.wav", ["favorite"])
        live = self.add_asset("live.wav", live_tag="Sounds|Bass")

        plan = sorter_engine.plan_bloat_cleanup(
            [ordinary, favorite, live], self.cold_storage, library_root=self.root
        )

        self.assertEqual([ordinary], [entry["source"] for entry in plan["entries"]])
        self.assertEqual(2, len(plan["skipped"]))
        self.assertTrue(all(item["reason"].startswith("Protected:") for item in plan["skipped"]))

    def test_existing_quarantine_copy_is_replaced_and_both_versions_are_undoable(self):
        for identical in (False, True):
            with self.subTest(identical=identical):
                source = self.add_asset(f"Samples/collision-{identical}.wav", ["category:test"])
                destination = os.path.join(self.cold_storage, "Samples", os.path.basename(source))
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                with open(source, "rb") as handle:
                    incoming = handle.read()
                previous = incoming if identical else b"previous quarantine sound"
                with open(destination, "wb") as handle:
                    handle.write(previous)
                ableton_tags.prepare_edit([destination], "Sounds|Previous").commit()
                plan = sorter_engine.plan_bloat_cleanup(
                    [source], self.cold_storage, library_root=self.root,
                )
                self.assertEqual([], plan["skipped"])
                entry = plan["entries"][0]
                backup = entry["previous_destination"]
                self.assertFalse(os.path.exists(backup))
                result = sorter_engine.apply_bloat_cleanup(plan)
                self.assertEqual(1, result["moved"])
                self.assertEqual([], result["errors"])
                self.assertFalse(os.path.exists(source))
                with open(destination, "rb") as handle:
                    self.assertEqual(incoming, handle.read())
                with open(backup, "rb") as handle:
                    self.assertEqual(previous, handle.read())
                self.assertEqual(["Sounds|Previous"], ableton_tags.sample_tags(backup))
                self.assertIn("category:test", sorter_engine.get_indexed_asset(destination)["tags"])
                self.assertEqual([], ableton_tags.sample_tags(destination))
                restored = sorter_engine.undo_move_log(result["log_path"])
                self.assertEqual([], restored["errors"])
                self.assertEqual(2, restored["restored"])
                with open(source, "rb") as handle:
                    self.assertEqual(incoming, handle.read())
                with open(destination, "rb") as handle:
                    self.assertEqual(previous, handle.read())
                self.assertFalse(os.path.exists(backup))
                self.assertEqual(["Sounds|Previous"], ableton_tags.sample_tags(destination))

    def test_changed_quarantine_copy_is_not_replaced_after_preview(self):
        source = self.add_asset("Samples/collision.wav")
        destination = os.path.join(self.cold_storage, "Samples", "collision.wav")
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        with open(destination, "wb") as handle:
            handle.write(b"previous")
        plan = sorter_engine.plan_bloat_cleanup([source], self.cold_storage, library_root=self.root)
        self.assertEqual(1, len(plan["entries"]))
        with open(destination, "wb") as handle:
            handle.write(b"changed after preview")
        result = sorter_engine.apply_bloat_cleanup(plan)
        self.assertEqual(0, result["moved"])
        self.assertTrue(os.path.exists(source))
        self.assertFalse(os.path.exists(plan["entries"][0]["previous_destination"]))
        with open(destination, "rb") as handle:
            self.assertEqual(b"changed after preview", handle.read())
        self.assertIn("changed since preview", result["errors"][0])

    def test_failed_replacement_keeps_previous_quarantine_copy_for_recovery(self):
        source = self.add_asset("Samples/collision.wav")
        destination = os.path.join(self.cold_storage, "Samples", "collision.wav")
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        with open(destination, "wb") as handle:
            handle.write(b"previous")
        plan = sorter_engine.plan_bloat_cleanup([source], self.cold_storage, library_root=self.root)
        self.assertEqual(1, len(plan["entries"]))
        transfer = ableton_tags.transfer_sample

        def fail_incoming(first, second, **kwargs):
            if os.path.normcase(os.path.normpath(first)) == os.path.normcase(os.path.normpath(source)):
                raise PermissionError("incoming sound is locked")
            return transfer(first, second, **kwargs)

        with mock.patch.object(ableton_tags, "transfer_sample", side_effect=fail_incoming):
            result = sorter_engine.apply_bloat_cleanup(plan)
        backup = plan["entries"][0]["previous_destination"]
        self.assertEqual(0, result["moved"])
        self.assertTrue(os.path.exists(source))
        with open(backup, "rb") as handle:
            self.assertEqual(b"previous", handle.read())
        self.assertIn(backup, result["errors"][0])
        restored = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual([], restored["errors"])
        with open(destination, "rb") as handle:
            self.assertEqual(b"previous", handle.read())

    def test_replacement_refuses_late_backup_occupancy_and_new_favorite(self):
        for protection in ("occupied backup", "favorite"):
            with self.subTest(protection=protection):
                source = os.path.normpath(self.add_asset(f"{protection}.wav"))
                destination = os.path.join(self.cold_storage, os.path.basename(source))
                os.makedirs(self.cold_storage, exist_ok=True)
                with open(destination, "wb") as handle:
                    handle.write(b"previous")
                plan = sorter_engine.plan_bloat_cleanup(
                    [source], self.cold_storage, library_root=self.root,
                )
                backup = plan["entries"][0]["previous_destination"]
                if protection == "occupied backup":
                    os.makedirs(os.path.dirname(backup), exist_ok=True)
                    with open(backup, "wb") as handle:
                        handle.write(b"unrelated")
                else:
                    previous = sorter_engine.get_indexed_asset(source)
                    sorter_engine.index_asset(
                        source, previous["destination"], previous["reason"],
                        previous["confidence"], tags=["favorite"],
                    )
                result = sorter_engine.apply_bloat_cleanup(plan)
                self.assertEqual(0, result["moved"])
                self.assertTrue(result["errors"])
                self.assertIsNone(result["log_path"])
                self.assertTrue(os.path.exists(source))
                with open(destination, "rb") as handle:
                    self.assertEqual(b"previous", handle.read())
                if protection == "occupied backup":
                    with open(backup, "rb") as handle:
                        self.assertEqual(b"unrelated", handle.read())
                else:
                    self.assertFalse(os.path.exists(backup))

    def test_replacement_cancellation_finishes_only_the_current_pair_of_moves(self):
        for timing in ("before", "after backup"):
            with self.subTest(timing=timing):
                first = os.path.normpath(self.add_asset(f"{timing}-first.wav"))
                second = os.path.normpath(self.add_asset(f"{timing}-second.wav"))
                destination = os.path.join(self.cold_storage, os.path.basename(first))
                os.makedirs(self.cold_storage, exist_ok=True)
                with open(destination, "wb") as handle:
                    handle.write(b"previous")
                plan = sorter_engine.plan_bloat_cleanup(
                    [first, second], self.cold_storage, library_root=self.root,
                )
                cancel = threading.Event()
                transfer = ableton_tags.transfer_sample

                def cancel_after_backup(source, target, **kwargs):
                    result = transfer(source, target, **kwargs)
                    if os.path.normpath(source) == destination:
                        cancel.set()
                    return result

                if timing == "before":
                    cancel.set()
                with mock.patch.object(
                    ableton_tags, "transfer_sample", side_effect=cancel_after_backup,
                ):
                    result = sorter_engine.apply_bloat_cleanup(plan, cancel_event=cancel)
                self.assertTrue(result["cancelled"])
                self.assertEqual([], result["errors"])
                self.assertTrue(os.path.exists(second))
                self.assertEqual(0 if timing == "before" else 1, result["moved"])
                if timing == "before":
                    self.assertTrue(os.path.exists(first))
                    self.assertFalse(os.path.exists(plan["entries"][0]["previous_destination"]))
                else:
                    self.assertFalse(os.path.exists(first))
                    restored = sorter_engine.undo_move_log(result["log_path"])
                    self.assertEqual([], restored["errors"])
                    self.assertEqual(2, restored["restored"])
                with open(destination, "rb") as handle:
                    self.assertEqual(b"previous", handle.read())

    def test_undo_replacement_reports_occupied_paths_and_retains_both_versions(self):
        source = os.path.normpath(self.add_asset("collision.wav"))
        destination = os.path.join(self.cold_storage, "collision.wav")
        os.makedirs(self.cold_storage, exist_ok=True)
        with open(destination, "wb") as handle:
            handle.write(b"previous")
        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
        )
        result = sorter_engine.apply_bloat_cleanup(plan)
        backup = plan["entries"][0]["previous_destination"]
        with open(source, "wb") as handle:
            handle.write(b"unrelated")
        restored = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual(0, restored["restored"])
        self.assertEqual(2, restored["skipped"])
        self.assertEqual(2, len(restored["errors"]))
        self.assertTrue(all("occupied" in error for error in restored["errors"]))
        self.assertTrue(os.path.exists(result["log_path"]))
        self.assertTrue(os.path.exists(destination))
        with open(backup, "rb") as handle:
            self.assertEqual(b"previous", handle.read())
        with open(source, "rb") as handle:
            self.assertEqual(b"unrelated", handle.read())
        os.remove(source)
        retried = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual([], retried["errors"])
        self.assertEqual(2, retried["restored"])

    def test_quarantine_file_folder_conflict_is_left_for_attention(self):
        source = self.add_asset("Samples/nested/sound.wav")
        os.makedirs(self.cold_storage, exist_ok=True)
        blocked = os.path.join(self.cold_storage, "Samples")
        with open(blocked, "wb") as handle:
            handle.write(b"unrelated")
        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
        )
        self.assertEqual([], plan["entries"])
        self.assertIn("blocks the destination folder", plan["skipped"][0]["reason"])
        self.assertTrue(os.path.exists(source))
        with open(blocked, "rb") as handle:
            self.assertEqual(b"unrelated", handle.read())

    def test_apply_moves_audio_and_retains_index_tags_for_undo(self):
        source = self.add_asset("Samples/kick.wav", ["favorite"])
        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
            include_favorites=True,
        )

        result = sorter_engine.apply_bloat_cleanup(plan)

        destination = os.path.join(self.cold_storage, "Samples", "kick.wav")
        self.assertEqual(1, result["moved"])
        self.assertEqual(
            [os.path.normpath(os.path.abspath(source))],
            result["moved_paths"],
        )
        self.assertFalse(os.path.exists(source))
        self.assertTrue(os.path.exists(destination))
        self.assertIn("favorite", sorter_engine.get_indexed_asset(destination)["tags"])
        self.assertEqual([], result["errors"])
        with open(result["log_path"], encoding="utf-8") as handle:
            move_record = json.loads(handle.readline())
        self.assertEqual("archive", move_record["review_decision"])

        undo = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual(1, undo["restored"])
        self.assertTrue(os.path.exists(source))
        self.assertFalse(os.path.exists(destination))
        self.assertIn("favorite", sorter_engine.get_indexed_asset(source)["tags"])

    def test_quarantine_reuses_index_and_undo_reads_and_closes_on_every_exit(self):
        for outcome in ("complete", "cancelled", "invalid"):
            with self.subTest(outcome=outcome):
                paths = [self.add_asset(os.path.join(outcome, f"sample-{index}.wav"))
                         for index in range(3)]
                plan = sorter_engine.plan_bloat_cleanup(
                    paths, self.cold_storage, library_root=self.root,
                )
                if outcome == "invalid":
                    plan["entries"].insert(1, None)
                cancel = threading.Event()
                opened = []
                original_open = sorter_engine._asset_index_connection

                def track_open(**kwargs):
                    connection = original_open(**kwargs)
                    opened.append(connection)
                    return connection

                def progress(value):
                    if outcome == "cancelled" and value.completed == 1:
                        cancel.set()

                with mock.patch.object(sorter_engine, "_asset_index_connection", side_effect=track_open), \
                        mock.patch.object(sorter_engine.json, "loads", wraps=json.loads) as parse:
                    if outcome == "invalid":
                        with self.assertRaisesRegex(ValueError, "invalid entry"):
                            sorter_engine.apply_bloat_cleanup(plan)
                    else:
                        result = sorter_engine.apply_bloat_cleanup(
                            plan, cancel_event=cancel, progress_callback=progress,
                        )
                        self.assertEqual(3 if outcome == "complete" else 1, result["moved"])
                        self.assertEqual(outcome == "cancelled", result["cancelled"])
                        self.assertEqual([], result["errors"])
                    log_reads = sum(
                        isinstance(call.args[0], str)
                        and '"job_kind": "bloat_cleanup"' in call.args[0]
                        for call in parse.call_args_list
                    )
                self.assertEqual(3 if outcome == "complete" else 1, log_reads)
                self.assertEqual(2, len(opened))
                for connection in opened:
                    with self.assertRaisesRegex(sorter_engine.sqlite3.ProgrammingError, "closed database"):
                        connection.execute("SELECT 1")
                moved_paths = paths if outcome == "complete" else paths[:1]
                for path in moved_paths:
                    self.assertFalse(os.path.exists(path))
                for path in paths[len(moved_paths):]:
                    self.assertTrue(os.path.isfile(path))

    def test_quarantine_index_failure_keeps_recoverable_journal_and_closes_connection(self):
        source = self.add_asset(os.path.join("Samples", "recovery.wav"))
        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
        )
        opened = []
        original_open = sorter_engine._asset_index_connection

        def track_open(**kwargs):
            connection = original_open(**kwargs)
            opened.append(connection)
            return connection

        with mock.patch.object(sorter_engine, "_asset_index_connection", side_effect=track_open), \
                mock.patch.object(sorter_engine, "index_asset",
                                  side_effect=sorter_engine.sqlite3.OperationalError("Index unavailable")):
            result = sorter_engine.apply_bloat_cleanup(plan)
        self.assertEqual(0, result["moved"])
        self.assertIn("recovery retained", result["errors"][0])
        for connection in opened:
            with self.assertRaisesRegex(sorter_engine.sqlite3.ProgrammingError, "closed database"):
                connection.execute("SELECT 1")
        journals = ableton_tags.find_transfer_recovery(self.cold_storage)
        self.assertEqual(1, len(journals))
        recovered = sorter_engine.recover_library_transfers(journals)
        self.assertEqual({"recovered": 1, "errors": []}, recovered)
        destination = plan["entries"][0]["destination"]
        self.assertIsNone(sorter_engine.get_indexed_asset(source))
        self.assertIsNotNone(sorter_engine.get_indexed_asset(destination))
        self.assertEqual([], ableton_tags.find_transfer_recovery(self.cold_storage))
        self.assertEqual(1, sorter_engine.undo_move_log(result["log_path"])["restored"])
        self.assertTrue(os.path.isfile(source))

    def test_cold_storage_plan_reports_progress_and_can_be_cancelled(self):
        source = self.add_asset("Samples/kick.wav")
        cancel_event = threading.Event()
        updates = []

        def progress(update):
            updates.append(update)
            if update.completed == 0:
                cancel_event.set()

        with self.assertRaises(sorter_engine.BloatCleanupCancelled):
            sorter_engine.plan_bloat_cleanup(
                [source], self.cold_storage, library_root=self.root,
                progress_callback=progress, cancel_event=cancel_event,
            )

        self.assertEqual(0, updates[0].completed)
        self.assertEqual(1, updates[0].total)
        self.assertTrue(os.path.exists(source))

    def test_cold_storage_folder_preference_is_persisted(self):
        os.makedirs(self.cold_storage)
        config_path = os.path.join(self.temporary.name, "config.json")
        with mock.patch.object(sorter_engine, "CONFIG_FILE", config_path), \
                mock.patch.object(sorter_engine, "BLOAT_COLD_STORAGE_PATH", ""):
            sorter_engine.set_bloat_cold_storage_path(self.cold_storage)

            with open(config_path, encoding="utf-8") as handle:
                saved = json.load(handle)

            self.assertEqual(self.cold_storage, saved["BLOAT_COLD_STORAGE_PATH"])
            self.assertEqual(self.cold_storage, sorter_engine.BLOAT_COLD_STORAGE_PATH)

    def test_cold_storage_apply_can_stop_before_moving_any_sounds(self):
        source = self.add_asset("Samples/kick.wav")
        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
        )
        cancel_event = threading.Event()
        cancel_event.set()

        result = sorter_engine.apply_bloat_cleanup(
            plan, cancel_event=cancel_event,
        )

        self.assertTrue(result["cancelled"])
        self.assertEqual(0, result["moved"])
        self.assertTrue(os.path.exists(source))

    def test_cold_storage_apply_reports_partial_moves_when_cancelled(self):
        first = self.add_asset("Samples/first.wav")
        second = self.add_asset("Samples/second.wav")
        plan = sorter_engine.plan_bloat_cleanup(
            [first, second], self.cold_storage, library_root=self.root,
        )
        cancel_event = threading.Event()

        def progress(update):
            if update.completed == 1:
                cancel_event.set()

        result = sorter_engine.apply_bloat_cleanup(
            plan, progress_callback=progress, cancel_event=cancel_event,
        )

        self.assertTrue(result["cancelled"])
        self.assertEqual(1, result["moved"])
        self.assertEqual(1, len(result["moved_paths"]))
        self.assertFalse(os.path.exists(first))
        self.assertTrue(os.path.exists(second))
        undo = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual(1, undo["restored"])
        self.assertTrue(os.path.exists(first))

    def test_cold_storage_inside_library_is_rejected(self):
        source = self.add_asset("ordinary.wav")
        with self.assertRaisesRegex(ValueError, "outside"):
            sorter_engine.plan_bloat_cleanup(
                [source], os.path.join(self.root, "Cold Storage"),
                library_root=self.root,
            )

    def test_bloat_cleanup_plan_rejects_candidates_changed_since_report(self):
        source = self.add_asset("review.wav")
        file_stat = os.stat(source)
        with open(source, "wb") as handle:
            handle.write(b"changed after report")

        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
            expected_identities={
                source: (file_stat.st_size, file_stat.st_mtime_ns),
            },
        )

        self.assertEqual([], plan["entries"])
        self.assertEqual(
            "Source changed since bloat report", plan["skipped"][0]["reason"],
        )

    def test_apply_skips_sounds_favorited_after_preview(self):
        source = self.add_asset("Samples/kick.wav")
        plan = sorter_engine.plan_bloat_cleanup(
            [source], self.cold_storage, library_root=self.root,
        )
        ableton_tags.prepare_collection_edit(
            [source], ableton_tags.RED_COLLECTION_ID,
        ).commit()

        result = sorter_engine.apply_bloat_cleanup(plan)

        self.assertEqual(0, result["moved"])
        self.assertTrue(os.path.exists(source))
        self.assertIn("favorite", result["errors"][0])

    def test_apply_skips_duplicate_when_the_kept_copy_changed(self):
        keep = self.add_asset("Samples/a/kick.wav")
        duplicate = os.path.join(self.root, "Samples", "b", "kick.wav")
        os.makedirs(os.path.dirname(duplicate))
        with open(keep, "rb") as source, open(duplicate, "wb") as target:
            target.write(source.read())
        sorter_engine.index_asset(duplicate, os.path.dirname(duplicate), "test", 1.0, [])
        plan = sorter_engine.plan_bloat_cleanup(
            [duplicate], self.cold_storage, library_root=self.root,
            duplicate_keepers={duplicate: keep},
        )
        self.assertEqual(1, len(plan["entries"]))
        with open(keep, "wb") as handle:
            handle.write(b"edited after preview")

        result = sorter_engine.apply_bloat_cleanup(plan)

        self.assertEqual(0, result["moved"])
        self.assertTrue(os.path.exists(duplicate))
        self.assertIn("copy being kept", result["errors"][0])

    def test_apply_keeps_completed_moves_when_a_later_file_cannot_be_read(self):
        first = self.add_asset("Samples/first.wav")
        second = self.add_asset("Samples/second.wav")
        plan = sorter_engine.plan_bloat_cleanup(
            [first, second], self.cold_storage, library_root=self.root,
        )
        real_identity = sorter_engine._file_identity

        def identity(path, *args, **kwargs):
            if os.path.basename(path) == "second.wav":
                raise PermissionError("locked")
            return real_identity(path, *args, **kwargs)

        with mock.patch.object(sorter_engine, "_file_identity", side_effect=identity):
            result = sorter_engine.apply_bloat_cleanup(plan)

        self.assertEqual([os.path.normpath(os.path.abspath(first))], result["moved_paths"])
        self.assertTrue(os.path.exists(second))
        self.assertIn("locked", result["errors"][0])

    def test_learned_words_add_review_hints_but_never_cleanup_candidates(self):
        source = self.add_asset("Packs/Festival Bass.wav")
        other = self.add_asset("Festival/Bass.wav")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, learned_words=("Festival",),
        )

        candidates = {os.path.normcase(os.path.abspath(item["path"])): item
                      for item in report["review_candidates"]}
        candidate = candidates[os.path.normcase(os.path.abspath(source))]
        self.assertEqual(["festival"], candidate["learned_words"])
        self.assertIn("clutter you moved: festival", candidate["reason"])
        self.assertEqual("clue", candidate["evidence"])
        self.assertEqual([], candidates.get(os.path.normcase(os.path.abspath(other)), {}).get("learned_words", []),
                         "Folder names are not part of learned-word matches.")
        self.assertEqual(["festival"], report["summary"]["learned_words"])
        self.assertEqual(1, report["summary"]["learned_word_match_count"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_learned_words_do_not_protect_an_exact_duplicate(self):
        protected = self.add_asset("Bass/original.wav")
        candidate = self.add_asset("Copies/renamed.wav")
        with open(protected, "wb") as handle:
            handle.write(b"same audio")
        with open(candidate, "wb") as handle:
            handle.write(b"same audio")
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_audio=False, learned_words=("original", "renamed"),
        )

        self.assertEqual(
            [os.path.normpath(candidate)],
            [item["path"] for item in report["cleanup_candidates"]],
        )
        protected_review = next(
            item for item in report["review_candidates"]
            if os.path.normcase(os.path.abspath(item["path"]))
            == os.path.normcase(os.path.abspath(protected))
        )
        self.assertNotIn("protected_by_profile", protected_review)

    def test_rule_metadata_exclusions_are_validated(self):
        config = sorter_engine._default_config()
        config["RULE_METADATA"] = {
            next(iter(config["DRUM_KEYWORDS"])): {"exclude": ["["]}
        }
        with self.assertRaisesRegex(ValueError, "exclusion regex"):
            sorter_engine._validate_config(config)

    def test_bloat_report_groups_exact_duplicates_and_protects_favorite_copy(self):
        first = self.add_asset("Pack A/kick.wav")
        second = self.add_asset("Pack B/renamed.wav")
        favorite = self.add_asset("Pack C/favorite.wav", ["favorite"])
        with open(first, "wb") as handle:
            handle.write(b"same audio")
        with open(second, "wb") as handle:
            handle.write(b"same audio")
        with open(favorite, "wb") as handle:
            handle.write(b"same audio")
        for path in (first, second, favorite):
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0,
                                      ["favorite"] if path == favorite else [])

        report = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertEqual(3, report["summary"]["indexed_count"])
        self.assertEqual(1, report["summary"]["duplicate_groups"])
        self.assertEqual(2, report["summary"]["duplicate_candidate_count"])
        self.assertEqual(len(b"same audio") * 2, report["summary"]["reclaimable_bytes"])
        self.assertEqual(
            {os.path.normpath(first), os.path.normpath(second)},
            {item["path"] for item in report["duplicate_groups"][0]["candidates"]},
        )
        self.assertEqual(os.path.normpath(favorite), report["duplicate_groups"][0]["keep"])

    def test_bloat_report_counts_untagged_and_unclassified_as_signals(self):
        path = self.add_asset("review.wav")
        sorter_engine.index_asset(path, self.root, "", 1.0, [])

        report = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertEqual(1, report["summary"]["untagged_count"])
        self.assertEqual(1, report["summary"]["unclassified_count"])
        self.assertEqual(0, report["summary"]["reclaimable_bytes"])
        self.assertEqual([], report["cleanup_candidates"])
        self.assertEqual(
            [os.path.normpath(path)],
            [item["path"] for item in report["signal_buckets"]["metadata_cleanup"]],
        )

    def test_bloat_report_batches_large_tag_lookup(self):
        for index in range(1005):
            self.add_asset(f"Large Pack/sound-{index}.wav", ["reviewed"])

        report = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertEqual(1005, report["summary"]["indexed_count"])

    def test_bloat_report_can_skip_duplicate_hashing(self):
        self.add_asset("one.wav")
        self.add_asset("two.wav")

        with mock.patch.object(sorter_engine, "_file_identity") as identity:
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False
            )

        self.assertTrue(report["summary"]["duplicate_scan_skipped"])
        identity.assert_not_called()

    def test_fast_bloat_report_skips_audio_reads_and_marks_them_unchecked(self):
        self.add_wav_asset("sound.wav", [0, 100, -100, 0])

        with mock.patch.object(sorter_engine, "_inspect_wav_health") as inspect_wav:
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False, scan_audio=False,
            )

        inspect_wav.assert_not_called()
        self.assertTrue(report["summary"]["audio_analysis_skipped"])
        self.assertEqual(0, report["summary"]["audio_health_checked_count"])
        self.assertEqual([], report["near_duplicate_matches"])

    def test_full_audio_health_checks_run_concurrently_without_skipping_files(self):
        for index in range(4):
            self.add_wav_asset(f"Pack/sound-{index}.wav", [0, 100, -100, 0])
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        max_active = 0

        def inspect(_path):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            try:
                barrier.wait(timeout=5)
            finally:
                with lock:
                    active -= 1
            return {"supported": True, "issues": [], "fingerprint": None}

        progress = []
        with mock.patch.object(
            sorter_engine, "_inspect_wav_health", side_effect=inspect,
        ):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False, scan_audio=True,
                folder_average_size_bytes=None,
                long_audio_threshold_seconds=None,
                progress_callback=progress.append,
            )

        self.assertGreaterEqual(max_active, 2)
        self.assertEqual(4, report["summary"]["audio_health_checked_count"])
        self.assertTrue(any("Checking audio health: 4 of 4" in item for item in progress))

    def test_full_audio_health_checks_stop_cooperatively(self):
        path = self.add_wav_asset("sound.wav", [0, 100, -100, 0])
        cancel_event = threading.Event()

        def inspect(_path):
            cancel_event.set()
            return {"supported": True, "issues": [], "fingerprint": None}

        with mock.patch.object(
            sorter_engine, "_inspect_wav_health", side_effect=inspect,
        ):
            with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
                sorter_engine.analyze_bloat_candidates(
                    self.root, scan_duplicates=False, scan_audio=True,
                    cancel_event=cancel_event,
                )
        self.assertTrue(os.path.exists(path))

    def test_numpy_pcm_health_matches_python_fallback_across_sample_formats(self):
        if sorter_engine._get_bloat_numpy() is None:
            self.skipTest("NumPy is unavailable")

        class PCMBuffer:
            def __init__(self, data, sample_width, byteorder):
                self.data = data
                self.sample_width = sample_width
                self.byteorder = byteorder
                self.position = 0

            def getnchannels(self):
                return 2

            def getsampwidth(self):
                return self.sample_width

            def getframerate(self):
                return 44100

            def getnframes(self):
                return len(self.data) // (self.sample_width * 2)

            def setpos(self, frame):
                self.position = frame * self.sample_width * 2

            def readframes(self, frames):
                end = self.position + frames * self.sample_width * 2
                data = self.data[self.position:end]
                self.position = end
                return data

        sample_cases = [
            (1, "little", True),
            (1, "little", False),
            *((width, byteorder, False)
              for width in (2, 3, 4)
              for byteorder in ("little", "big")),
        ]
        for sample_width, byteorder, unsigned_8bit in sample_cases:
            full_scale = 1 << (sample_width * 8 - 1)
            sample_values = [
                -full_scale, -3, -1, 0, 1, 17, full_scale - 1,
            ] * 4
            for repeats in (1, 3000):
                encoded = bytearray()
                for value in sample_values * repeats:
                    if sample_width == 1 and unsigned_8bit:
                        encoded.append(value + 128)
                    elif sample_width == 1:
                        encoded.append(value & 0xFF)
                    else:
                        encoded.extend(value.to_bytes(
                            sample_width, byteorder, signed=True,
                        ))
                reader = PCMBuffer(bytes(encoded), sample_width, byteorder)
                accelerated = sorter_engine._inspect_pcm_health(
                    reader, byteorder=byteorder, unsigned_8bit=unsigned_8bit,
                )
                with mock.patch.object(
                    sorter_engine, "_get_bloat_numpy", return_value=None,
                ):
                    fallback = sorter_engine._inspect_pcm_health(
                        PCMBuffer(bytes(encoded), sample_width, byteorder),
                        byteorder=byteorder, unsigned_8bit=unsigned_8bit,
                    )
                with self.subTest(
                    sample_width=sample_width, byteorder=byteorder,
                    unsigned_8bit=unsigned_8bit, repeats=repeats,
                ):
                    self.assertEqual(fallback, accelerated)

    def test_near_audio_cache_reuses_identical_checks_without_changing_matches(self):
        for name in ("kick.wav", "copy.wav"):
            self.add_wav_asset(name, [0, 100, -100, 0] * 100)
        options = dict(scan_duplicates=False, scan_audio=True, review_scope="duplicates")
        cold = sorter_engine.analyze_bloat_candidates(self.root, **options)
        progress = []
        with mock.patch.object(sorter_engine, "_inspect_wav_health") as inspect:
            warm = sorter_engine.analyze_bloat_candidates(
                self.root, progress_callback=progress.append, **options,
            )
        inspect.assert_not_called()
        self.assertEqual(2, warm["summary"].pop("audio_health_cache_hit_count"))
        self.assertEqual(0, cold["summary"].pop("audio_health_cache_hit_count"))
        self.assertEqual(cold, warm)
        self.assertEqual([], warm["cleanup_candidates"])
        self.assertTrue(any("2 reused from saved checks" in text for text in progress))

    def test_near_audio_cache_rechecks_replaced_files_and_analysis_versions(self):
        path = self.add_wav_asset("sound.wav", [0, 100, -100, 0] * 100)
        options = dict(scan_duplicates=False, scan_audio=True, review_scope="duplicates")
        sorter_engine.analyze_bloat_candidates(self.root, **options)
        before = os.stat(path)
        replacement = path + ".replacement"
        with open(path, "rb") as source, open(replacement, "wb") as target:
            target.write(source.read())
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(replacement, path)
        original = sorter_engine._inspect_wav_health
        with mock.patch.object(sorter_engine, "_inspect_wav_health", wraps=original) as inspect:
            report = sorter_engine.analyze_bloat_candidates(self.root, **options)
        inspect.assert_called_once_with(path)
        self.assertEqual(0, report["summary"]["audio_health_cache_hit_count"])
        with mock.patch.object(sorter_engine, "_BLOAT_AUDIO_CACHE_VERSION", 2):
            with mock.patch.object(sorter_engine, "_inspect_wav_health", wraps=original) as inspect:
                sorter_engine.analyze_bloat_candidates(self.root, **options)
            inspect.assert_called_once_with(path)

    def test_near_audio_cache_does_not_hide_read_errors_or_cache_changed_sounds(self):
        path = self.add_wav_asset("sound.wav", [0, 100, -100, 0] * 100)
        options = dict(scan_duplicates=False, scan_audio=True, review_scope="duplicates")
        with mock.patch.object(sorter_engine, "_inspect_wav_health", side_effect=OSError("Cannot read")):
            failed = sorter_engine.analyze_bloat_candidates(self.root, **options)
        self.assertEqual(1, failed["summary"]["duplicate_audio_unchecked_count"])
        original = sorter_engine._inspect_wav_health

        def changing(sound):
            result = original(sound)
            timestamp = os.stat(sound).st_mtime_ns + 1_000_000
            os.utime(sound, ns=(timestamp, timestamp))
            return result

        with mock.patch.object(sorter_engine, "_inspect_wav_health", side_effect=changing):
            changed = sorter_engine.analyze_bloat_candidates(self.root, **options)
        self.assertEqual(1, changed["summary"]["duplicate_audio_unchecked_count"])
        with mock.patch.object(sorter_engine, "_inspect_wav_health", wraps=original) as inspect:
            retry = sorter_engine.analyze_bloat_candidates(self.root, **options)
        inspect.assert_called_once_with(path)
        self.assertEqual(1, retry["summary"]["audio_health_checked_count"])
        self.assertEqual(0, retry["summary"]["audio_health_cache_hit_count"])

    def test_near_audio_cache_corruption_is_reported_cleared_and_can_be_retried(self):
        self.add_wav_asset("sound.wav", [0, 100, -100, 0] * 100)
        options = dict(scan_duplicates=False, scan_audio=True, review_scope="duplicates")
        sorter_engine.analyze_bloat_candidates(self.root, **options)
        connection = sorter_engine._asset_index_connection()
        try:
            with connection:
                connection.execute("UPDATE bloat_audio_cache SET health_json = '{broken'")
        finally:
            connection.close()
        with self.assertRaisesRegex(ValueError, "has been cleared.*Run the check again"):
            sorter_engine.analyze_bloat_candidates(self.root, **options)
        retry = sorter_engine.analyze_bloat_candidates(self.root, **options)
        self.assertEqual(0, retry["summary"]["audio_health_cache_hit_count"])
        self.assertEqual(1, retry["summary"]["audio_health_checked_count"])

    def test_near_audio_cache_retains_finished_batches_after_cancellation(self):
        for number in range(130):
            self.add_wav_asset(f"sound-{number:03}.wav", [0, 100, -100, 0])
        options = dict(scan_duplicates=False, scan_audio=True, review_scope="duplicates")
        cancel = threading.Event()
        original = sorter_engine._inspect_wav_health

        def inspect(path):
            result = original(path)
            if path.endswith("sound-128.wav"):
                cancel.set()
            return result

        with mock.patch.object(sorter_engine, "_inspect_wav_health", side_effect=inspect):
            with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
                sorter_engine.analyze_bloat_candidates(self.root, cancel_event=cancel, **options)
        with mock.patch.object(sorter_engine, "_inspect_wav_health", wraps=original) as inspect:
            retry = sorter_engine.analyze_bloat_candidates(self.root, **options)
        self.assertEqual(2, inspect.call_count)
        self.assertEqual(128, retry["summary"]["audio_health_cache_hit_count"])
        self.assertEqual(130, retry["summary"]["audio_health_checked_count"])

    def test_fast_bloat_report_does_not_queue_name_and_size_matches(self):
        first = self.add_asset("Pack A/kick.wav")
        second = self.add_asset("Pack B/kick.wav")
        with open(first, "wb") as handle:
            handle.write(b"same size")
        with open(second, "wb") as handle:
            handle.write(b"different")
        sorter_engine.index_asset(first, self.root, "test", 1.0, [])
        sorter_engine.index_asset(second, self.root, "test", 1.0, [])

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False
        )

        self.assertEqual(1, report["summary"]["probable_duplicate_groups"])
        self.assertEqual([], report["review_candidates"])

    def test_fast_bloat_report_keeps_placement_metadata_out_of_review_candidates(self):
        path = self.add_asset("unhelpful.wav")
        sorter_engine.index_asset(path, self.root, "audio_fallback", 0.35, [])

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False
        )

        self.assertEqual([], report["review_candidates"])
        self.assertEqual(1, report["summary"]["low_confidence_count"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_review_evidence_uses_strongest_duplicate_signal(self):
        names_and_contents = (
            ("exact/one.wav", b"identical"),
            ("exact/two.wav", b"identical"),
            ("possible/a/same wet loop.wav", b"aaaa"),
            ("possible/b/same wet loop.wav", b"bbbb"),
            ("clue/unique wet loop.wav", b"unique clue"),
        )
        for name, content in names_and_contents:
            path = self.add_asset(name)
            with open(path, "wb") as handle:
                handle.write(content)
            sorter_engine.index_asset(path, self.root, "audio_fallback", 0.3, [])
        report = sorter_engine.analyze_bloat_candidates(self.root, scan_audio=False)
        candidates = report["review_candidates"]
        exact_paths = {item["path"] for item in report["cleanup_candidates"]}
        self.assertTrue(exact_paths)
        self.assertTrue(all(item["evidence"] == "exact" for item in candidates
                            if item["path"] in exact_paths))
        possible = [item for item in candidates if item["path"].endswith("same wet loop.wav")]
        self.assertEqual({"clue"}, {item["evidence"] for item in possible})
        self.assertTrue(all("probable duplicate" not in item["reason"] for item in possible))
        clue = next(item for item in candidates if item["path"].endswith("unique wet loop.wav"))
        self.assertEqual("clue", clue["evidence"])

    def test_bloat_review_candidate_shows_all_matching_reasons(self):
        first = self.add_asset("Exact/first.wav", ["reviewed"])
        second = self.add_asset("Exact/second.wav", ["reviewed"])
        for path in (first, second):
            with open(path, "wb") as audio:
                audio.write(b"same audio")
        sorter_engine.index_asset(first, self.root, "test", 1.0, ["reviewed"])
        sorter_engine.index_asset(
            second, self.root, "audio_fallback", 0.35, ["reviewed"],
        )

        report = sorter_engine.analyze_bloat_candidates(self.root)
        candidate = next(
            item for item in report["review_candidates"]
            if item["path"] == os.path.normpath(second)
        )

        self.assertNotIn("placement", candidate["reason"])
        self.assertIn("Exact content duplicate", candidate["reason"])
        self.assertEqual([os.path.normpath(second)], [
            item["path"] for item in report["cleanup_candidates"]
        ])

    def test_only_exact_duplicates_are_cleanup_candidates(self):
        exact_first = self.add_asset("Exact/first.wav")
        exact_duplicate = self.add_asset("Exact/second.wav")
        with open(exact_first, "wb") as handle:
            handle.write(b"same audio")
        with open(exact_duplicate, "wb") as handle:
            handle.write(b"same audio")
        probable_first = self.add_asset("Probable A/kick.wav")
        probable_second = self.add_asset("Probable B/kick.wav")
        with open(probable_first, "wb") as handle:
            handle.write(b"same size")
        with open(probable_second, "wb") as handle:
            handle.write(b"different")
        low_confidence = self.add_asset("review.wav")
        sorter_engine.index_asset(low_confidence, self.root, "audio_fallback", 0.35, [])
        for path in (exact_first, exact_duplicate, probable_first, probable_second):
            sorter_engine.index_asset(path, os.path.dirname(path), "test", 1.0, [])

        report = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertEqual(
            [os.path.normpath(exact_duplicate)],
            [item["path"] for item in report["cleanup_candidates"]],
        )
        self.assertEqual(
            {os.path.normpath(probable_second)},
            {item["path"] for item in report["signal_buckets"]["likely_redundant"]},
        )
        self.assertEqual(
            [os.path.normpath(low_confidence)],
            [item["path"] for item in report["signal_buckets"]["metadata_cleanup"]
             if "Generic placement" in item["reason"]],
        )
        self.assertNotIn(os.path.normpath(low_confidence), {
            item["path"] for item in report["review_candidates"]
        })
        self.assertNotIn(os.path.normpath(low_confidence), {
            item["path"] for item in report["cleanup_candidates"]
        })
        self.assertEqual([], report["signal_buckets"]["possibly_low_value"])

    def test_per_file_review_decisions_protect_or_suppress_changed_identity_only(self):
        first = self.add_asset("Exact/first.wav")
        duplicate = self.add_asset("Exact/second.wav")
        dismissed = self.add_asset(os.path.join("review", "dismissed wet loop.wav"))
        never_suggest = self.add_asset(os.path.join("review", "never wet loop.wav"))
        for path in (first, duplicate):
            with open(path, "wb") as handle:
                handle.write(b"same audio")
            sorter_engine.index_asset(path, self.root, "test", 1.0, [])
        sorter_engine.index_asset(dismissed, self.root, "audio_fallback", 0.35, [])
        sorter_engine.index_asset(never_suggest, self.root, "audio_fallback", 0.35, [])

        initial = sorter_engine.analyze_bloat_candidates(self.root)
        candidates = {item["path"]: item for item in initial["review_candidates"]}
        sorter_engine.save_bloat_review_decisions([
            {**candidates[os.path.normpath(duplicate)], "decision": "keep"},
            {**candidates[os.path.normpath(never_suggest)], "decision": "never"},
        ])

        reviewed = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertEqual(2, reviewed["summary"]["review_decision_count"])
        self.assertEqual([os.path.normpath(first)], [
            item["path"] for item in reviewed["cleanup_candidates"]
        ])
        self.assertIn(os.path.normpath(dismissed), {
            item["path"] for item in reviewed["review_candidates"]
        })
        self.assertNotIn(os.path.normpath(never_suggest), {
            item["path"] for item in reviewed["review_candidates"]
        })
        self.assertNotIn(os.path.normpath(duplicate), {
            item["path"] for item in reviewed["cleanup_candidates"]
        })

        with open(never_suggest, "wb") as handle:
            handle.write(b"changed")
        changed = sorter_engine.analyze_bloat_candidates(self.root)
        self.assertIn(os.path.normpath(never_suggest), {
            item["path"] for item in changed["review_candidates"]
        })

    def test_decision_history_appends_while_latest_state_is_updated(self):
        path = self.add_asset("review wet loop.wav")
        sorter_engine.index_asset(path, self.root, "audio_fallback", 0.35, [])
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        candidate = report["review_candidates"][0]

        sorter_engine.save_bloat_review_decisions([
            {**candidate, "decision": "keep"}
        ])
        sorter_engine.save_bloat_review_decisions([
            {**candidate, "decision": "never"}
        ])

        history = sorter_engine.load_bloat_review_decision_history([path])
        limited_history = sorter_engine.load_bloat_review_decision_history(
            [path], limit=1,
        )
        reviewed = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )

        self.assertEqual(
            ["never", "keep"],
            [event["decision"] for event in history["events"][os.path.normpath(path)]],
        )
        self.assertFalse(history["truncated"])
        self.assertEqual(["never"], [
            event["decision"]
            for event in limited_history["events"][os.path.normpath(path)]
        ])
        self.assertTrue(limited_history["truncated"])
        self.assertNotIn(os.path.normpath(path), {
            item["path"] for item in reviewed["review_candidates"]
        })

    def test_removing_saved_decisions_restores_review_and_keeps_history(self):
        first = self.add_asset("review-one wet loop.wav")
        second = self.add_asset("review-two wet loop.wav")
        for path in (first, second):
            sorter_engine.index_asset(path, self.root, "audio_fallback", 0.35, [])
        report = sorter_engine.analyze_bloat_candidates(self.root, scan_duplicates=False)
        candidates = {item["path"]: item for item in report["review_candidates"]}
        sorter_engine.save_bloat_review_decisions([
            {**candidates[os.path.normpath(first)], "decision": "keep"},
            {**candidates[os.path.normpath(second)], "decision": "never"},
        ])
        saved = sorter_engine.list_saved_bloat_review_decisions()["decisions"]
        with self.assertRaisesRegex(ValueError, "changed"):
            sorter_engine.clear_bloat_review_decisions([
                saved[0], {**saved[1], "decision": "keep"},
            ])
        self.assertEqual(2, len(sorter_engine.list_saved_bloat_review_decisions()["decisions"]))
        sorter_engine.clear_bloat_review_decisions(saved)
        self.assertEqual([], sorter_engine.list_saved_bloat_review_decisions()["decisions"])
        reviewed = sorter_engine.analyze_bloat_candidates(self.root, scan_duplicates=False)
        self.assertIn(os.path.normpath(second), {
            item["path"] for item in reviewed["review_candidates"]
        })
        self.assertTrue(sorter_engine.load_bloat_review_decision_history([first])["events"])

    def test_per_file_review_decisions_reject_stale_report_identity(self):
        path = self.add_asset("review wet loop.wav")
        sorter_engine.index_asset(path, self.root, "audio_fallback", 0.35, [])
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        item = report["review_candidates"][0]
        with open(path, "wb") as handle:
            handle.write(b"changed after report")

        with self.assertRaisesRegex(ValueError, "changed since analysis"):
            sorter_engine.save_bloat_review_decisions([
                {**item, "decision": "never"}
            ])

    def test_never_suggest_decision_does_not_suppress_exact_duplicate_cleanup(self):
        first = self.add_asset("a.wav")
        duplicate = self.add_asset("b.wav")
        for path in (first, duplicate):
            with open(path, "wb") as handle:
                handle.write(b"same audio")
            sorter_engine.index_asset(
                path, self.root, "audio_fallback", 0.35, [],
            )

        initial = sorter_engine.analyze_bloat_candidates(self.root)
        candidate = next(
            item for item in initial["review_candidates"]
            if item["path"] == os.path.normpath(duplicate)
        )
        sorter_engine.save_bloat_review_decisions([
            {**candidate, "decision": "never"}
        ])

        reviewed = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertIn(os.path.normpath(duplicate), {
            item["path"] for item in reviewed["cleanup_candidates"]
        })
        self.assertNotIn(os.path.normpath(duplicate), {
            item["path"] for item in reviewed["review_candidates"]
        })

    def test_wav_health_reports_silence_clipping_dc_offset_and_bad_files(self):
        silence = self.add_wav_asset("silence.wav", [0] * 4410)
        clipped = self.add_wav_asset("clipped.wav", [32767] * 4410)
        short = self.add_wav_asset("short.wav", [100])
        broken = self.add_asset("broken.wav")
        unsupported = self.add_asset("unsupported.m4a")

        report = sorter_engine.analyze_bloat_candidates(self.root, scan_duplicates=False)
        problems = {
            item["path"]: item["reason"]
            for item in report["signal_buckets"]["technical_problems"]
        }

        self.assertIn("Near-silence", problems[os.path.normpath(silence)])
        self.assertIn("Clipping risk", problems[os.path.normpath(clipped)])
        self.assertIn("DC offset", problems[os.path.normpath(clipped)])
        self.assertIn("Abnormally short duration", problems[os.path.normpath(short)])
        self.assertIn("Malformed or unreadable WAV", problems[os.path.normpath(broken)])
        self.assertNotIn(os.path.normpath(unsupported), problems)
        self.assertEqual(3, report["summary"]["audio_health_checked_count"])
        self.assertEqual(1, report["summary"]["audio_health_unsupported_count"])
        self.assertEqual(4, report["summary"]["technical_problem_count"])

    def test_wav_health_does_not_flag_normal_pcm_samples(self):
        normal = self.add_wav_asset("normal.wav", [1000, -1000] * 2205)

        report = sorter_engine.analyze_bloat_candidates(self.root, scan_duplicates=False)

        self.assertNotIn(normal, {
            item["path"] for item in report["signal_buckets"]["technical_problems"]
        })

    def test_aiff_pcm_health_and_supported_compressed_aifc_are_checked(self):
        clipped = self.add_aiff_asset("clipped.aiff", [32767] * 4410)
        broken = self.add_asset("broken.aif")
        truncated = self.add_aiff_asset(
            "truncated.aif", [1000], declared_frames=4410,
        )
        if (
            _soundfile is not None
            and "AIFF" in _soundfile.available_formats()
            and "ULAW" in _soundfile.available_subtypes("AIFF")
        ):
            compressed = self.add_soundfile_asset(
                "compressed.aifc", [0.0] * 4410, "AIFF", "ULAW",
            )
        else:
            compressed = self.add_aiff_asset(
                "compressed.aiff", [0] * 4410, aifc=True, compression=b"ulaw",
            )

        report = sorter_engine.analyze_bloat_candidates(self.root, scan_duplicates=False)
        problems = {
            item["path"]: item["reason"]
            for item in report["signal_buckets"]["technical_problems"]
        }

        self.assertIn("Clipping risk", problems[os.path.normpath(clipped)])
        self.assertIn("DC offset", problems[os.path.normpath(clipped)])
        self.assertIn("Malformed or unreadable AIFF", problems[os.path.normpath(broken)])
        self.assertIn("Malformed or unreadable AIFF", problems[os.path.normpath(truncated)])
        if (
            _soundfile is not None
            and "AIFF" in _soundfile.available_formats()
            and "ULAW" in _soundfile.available_subtypes("AIFF")
        ):
            self.assertIn("Near-silence", problems[os.path.normpath(compressed)])
            self.assertEqual(2, report["summary"]["audio_health_checked_count"])
            self.assertEqual(0, report["summary"]["audio_health_unsupported_count"])
        else:
            self.assertNotIn(os.path.normpath(compressed), problems)
            self.assertEqual(1, report["summary"]["audio_health_checked_count"])
            self.assertEqual(1, report["summary"]["audio_health_unsupported_count"])

    def test_long_wav_health_sampling_is_bounded_and_includes_file_end(self):
        samples = [0] * 69_999 + [32767]
        path = self.add_wav_asset("long.wav", samples)

        result = sorter_engine._inspect_wav_health(path)

        self.assertLess(result["sampled_values"], len(samples))
        self.assertIn("Clipping risk", " ".join(result["issues"]))

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_flac_health_reports_technical_findings_and_keeps_them_review_only(self):
        silence = self.add_flac_asset("silence.flac", [0.0] * 4410)
        clipped = self.add_flac_asset("clipped.flac", [1.0] * 4410)
        normal = self.add_flac_asset("normal.flac", [-0.5, 0.5] * 2205)
        broken = self.add_asset("broken.flac")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        problems = {
            item["path"]: item["reason"]
            for item in report["signal_buckets"]["technical_problems"]
        }

        self.assertIn("Near-silence", problems[os.path.normpath(silence)])
        self.assertIn("Clipping risk", problems[os.path.normpath(clipped)])
        self.assertIn("DC offset", problems[os.path.normpath(clipped)])
        self.assertIn("Malformed or unreadable FLAC", problems[os.path.normpath(broken)])
        self.assertNotIn(os.path.normpath(normal), problems)
        self.assertEqual(3, report["summary"]["audio_health_checked_count"])
        self.assertEqual([], report["cleanup_candidates"])
        self.assertIsNone(report["summary"]["audio_health_flac_decoder_error"])

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_long_flac_health_sampling_is_bounded_and_includes_file_end(self):
        samples = [0.0] * 69_999 + [1.0]
        path = self.add_flac_asset("long.flac", samples)

        result = sorter_engine._inspect_flac_health(path, _soundfile)

        self.assertLess(result["sampled_values"], len(samples))
        self.assertIn("Clipping risk", " ".join(result["issues"]))

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_flac_decoder_unavailability_is_reported_as_unchecked(self):
        path = self.add_flac_asset("unavailable.flac", [0.0] * 4410)
        real_import = __import__

        def import_without_soundfile(name, *args, **kwargs):
            if name == "soundfile":
                raise ImportError("decoder unavailable for test")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=import_without_soundfile):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
            )

        self.assertEqual(0, report["summary"]["audio_health_checked_count"])
        self.assertEqual(1, report["summary"]["audio_health_unsupported_count"])
        self.assertIn(
            "decoder unavailable for test",
            report["summary"]["audio_health_flac_decoder_error"],
        )
        self.assertIn(
            "decoder unavailable for test",
            report["summary"]["audio_health_decoder_error"],
        )
        self.assertNotIn(path, {
            item["path"] for item in report["signal_buckets"]["technical_problems"]
        })

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_decoder_supported_formats_are_health_checked(self):
        candidates = [
            ("compressed.aifc", "AIFF", "ULAW", 44100),
            ("decoded.mp3", "MP3", "MPEG_LAYER_III", 44100),
            ("decoded.ogg", "OGG", "VORBIS", 44100),
            ("decoded.opus", "OGG", "OPUS", 48000),
            ("decoded.caf", "CAF", "PCM_16", 44100),
            ("decoded.au", "AU", "ULAW", 44100),
        ]
        available_formats = _soundfile.available_formats()
        supported = [
            (name, format_name, subtype, sample_rate)
            for name, format_name, subtype, sample_rate in candidates
            if (
                format_name in available_formats
                and subtype in _soundfile.available_subtypes(format_name)
            )
        ]
        if not supported:
            self.skipTest("No candidate SoundFile format/subtype is available")
        samples = [
            0.25 * math.sin(2 * math.pi * 440 * index / 44100)
            for index in range(4410)
        ]
        for name, format_name, subtype, sample_rate in supported:
            self.add_soundfile_asset(
                name, samples, format_name, subtype, sample_rate,
            )
        broken_mp3 = None
        if (
            "MP3" in available_formats
            and "MPEG_LAYER_III" in _soundfile.available_subtypes("MP3")
        ):
            broken_mp3 = self.add_asset("broken.mp3")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )

        self.assertEqual(
            len(supported), report["summary"]["audio_health_checked_count"],
        )
        self.assertEqual(0, report["summary"]["audio_health_unsupported_count"])
        problems = {
            item["path"]: item["reason"]
            for item in report["signal_buckets"]["technical_problems"]
        }
        if broken_mp3 is None:
            self.assertEqual({}, problems)
        else:
            self.assertIn(
                "Malformed or unreadable MP3",
                problems[os.path.normpath(broken_mp3)],
            )

    @unittest.skipIf(_soundfile is None, "SoundFile is not installed")
    def test_sampled_cross_format_matches_are_review_only(self):
        samples = [1000, -1000] * 2205
        wav = self.add_wav_asset("WAV/loop.wav", samples)
        aiff = self.add_aiff_asset("AIFF/loop.aiff", samples)
        flac = self.add_flac_asset(
            "FLAC/loop.flac", [sample / 32768 for sample in samples],
        )
        different_samples = list(samples)
        different_samples[-1] = -999
        different_aiff = self.add_aiff_asset(
            "AIFF/different.aiff", different_samples,
        )
        different_rate = self.add_wav_asset(
            "WAV/different-rate.wav", samples, sample_rate=48000,
        )

        report = sorter_engine.analyze_bloat_candidates(self.root)
        groups = report["sampled_format_groups"]

        self.assertEqual(1, report["summary"]["sampled_format_match_groups"])
        self.assertEqual(3, report["summary"]["sampled_format_match_file_count"])
        self.assertEqual(
            {os.path.normpath(wav), os.path.normpath(aiff), os.path.normpath(flac)},
            {item["path"] for item in groups[0]["files"]},
        )
        self.assertNotIn(different_aiff, {
            item["path"] for item in groups[0]["files"]
        })
        self.assertNotIn(different_rate, {
            item["path"] for item in groups[0]["files"]
        })
        self.assertEqual(
            {os.path.normpath(wav), os.path.normpath(aiff), os.path.normpath(flac)},
            {item["path"] for item in report["signal_buckets"]["format_redundancy"]},
        )
        self.assertEqual([], report["cleanup_candidates"])

        fast_report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        self.assertTrue(fast_report["summary"]["duplicate_scan_skipped"])
        self.assertEqual(groups, fast_report["sampled_format_groups"])
        self.assertEqual([], fast_report["cleanup_candidates"])

    def test_large_audio_folder_signals_are_thresholded_review_only(self):
        folder = os.path.join(self.root, "Construction Kit Vol 1")
        paths = []
        for index, size in enumerate((10, 20, 30), start=1):
            path = self.add_asset(
                f"Construction Kit Vol 1/part-{index}.wav",
            )
            with open(path, "wb") as handle:
                handle.write(bytes([index]) * size)
            paths.append(path)
        ordinary_paths = []
        for index, size in enumerate((40, 50, 60), start=1):
            path = self.add_asset(f"Loops/100-114 BPM/loop-{index}.wav")
            with open(path, "wb") as handle:
                handle.write(bytes([index + 10]) * size)
            ordinary_paths.append(path)
        for index in range(2):
            self.add_asset(f"Small folder/sample-{index}.wav")
        self.add_asset("Small folder/notes.mid")

        report = sorter_engine.analyze_bloat_candidates(
            self.root,
            folder_average_size_bytes=20,
            long_audio_threshold_seconds=None,
        )

        self.assertEqual(2, report["summary"]["large_audio_folder_count"])
        self.assertEqual(1, report["summary"]["possible_kit_stem_folder_count"])
        folder_report = next(
            item for item in report["pack_review"]["large_audio_folders"]
            if item["path"] == os.path.normpath(folder)
        )
        self.assertEqual(os.path.normpath(folder), folder_report["path"])
        self.assertEqual(3, folder_report["file_count"])
        self.assertEqual(60, folder_report["total_bytes"])
        self.assertEqual(20, folder_report["average_bytes"])
        self.assertTrue(folder_report["kit_markers"])
        flagged = {
            item["path"]
            for item in report["signal_buckets"]["large_audio_folders"]
        }
        self.assertEqual(set(map(os.path.normpath, paths)), flagged)
        self.assertTrue(set(map(os.path.normpath, ordinary_paths)).isdisjoint(flagged))
        review_paths = {
            item["path"] for item in report["review_candidates"]
        }
        self.assertTrue(
            set(map(os.path.normpath, ordinary_paths)).isdisjoint(review_paths)
        )
        self.assertEqual([], report["cleanup_candidates"])

        above_threshold = sorter_engine.analyze_bloat_candidates(
            self.root,
            folder_average_size_bytes=51,
            long_audio_threshold_seconds=None,
        )
        self.assertEqual(0, above_threshold["summary"]["large_audio_folder_count"])

    def test_pack_threshold_boundary_and_kit_marker_word_boundaries(self):
        folders = ("Construction Kit", "Kitten Samples")
        for folder in folders:
            for index in range(3):
                path = self.add_asset(f"{folder}/sample-{index}.wav")
                with open(path, "wb") as handle:
                    handle.write(b"x" * 10)

        at_threshold = sorter_engine.analyze_bloat_candidates(
            self.root,
            scan_duplicates=False,
            folder_average_size_bytes=10,
            long_audio_threshold_seconds=None,
        )

        self.assertEqual(2, at_threshold["summary"]["large_audio_folder_count"])
        self.assertEqual(1, at_threshold["summary"]["possible_kit_stem_folder_count"])
        self.assertEqual(
            {os.path.normpath(os.path.join(self.root, "Construction Kit"))},
            {
                os.path.normpath(item["path"])
                for item in at_threshold["pack_review"]["large_audio_folders"]
                if item["kit_markers"]
            },
        )
        self.assertEqual(
            {
                os.path.normpath(os.path.join(self.root, "Construction Kit", f"sample-{index}.wav"))
                for index in range(3)
            },
            {
                item["path"]
                for item in at_threshold["signal_buckets"]["large_audio_folders"]
            },
        )
        self.assertEqual([], at_threshold["cleanup_candidates"])

        above_average = sorter_engine.analyze_bloat_candidates(
            self.root,
            scan_duplicates=False,
            folder_average_size_bytes=11,
            long_audio_threshold_seconds=None,
        )
        self.assertEqual(0, above_average["summary"]["large_audio_folder_count"])

    def test_long_audio_uses_available_duration_metadata_and_stays_review_only(self):
        long_audio = self.add_wav_asset(
            "Long recordings/ambience.wav",
            [1000, -1000, 1000, -1000],
            sample_rate=1,
        )
        unsupported = self.add_asset("Long recordings/unsupported.mp3")

        report = sorter_engine.analyze_bloat_candidates(
            self.root,
            folder_average_size_bytes=None,
            long_audio_threshold_seconds=3,
            scan_duplicates=False,
        )

        self.assertEqual(1, report["summary"]["long_audio_file_count"])
        self.assertEqual(
            os.path.normpath(long_audio),
            report["pack_review"]["long_audio_files"][0]["path"],
        )
        self.assertNotIn(unsupported, {
            item["path"] for item in report["signal_buckets"]["long_audio_files"]
        })
        self.assertEqual([], report["cleanup_candidates"])

    def test_stem_and_same_basename_format_groups_are_folder_local(self):
        full = self.add_asset("Pack/Song Full Mix 123bpm.wav")
        no_drums = self.add_asset("Pack/Song No Drums 123bpm.wav")
        other_folder = self.add_asset("Other/Song No Kick.wav")
        wav = self.add_asset("Pack/Hat.wav")
        aif = self.add_asset("Pack/Hat.aif")
        aiff = self.add_asset("Pack/Hat.aiff")
        full_loop = self.add_asset("Pack/Kit1 Full Loop.wav")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
            folder_average_size_bytes=None,
            long_audio_threshold_seconds=None,
        )

        self.assertEqual(1, report["summary"]["stem_variation_group_count"])
        stem_group = report["pack_review"]["stem_variation_groups"][0]
        self.assertEqual("song", stem_group["base_name"])
        self.assertEqual(
            {"Full mix", "No drums"},
            {item["name"] for item in stem_group["variants"]},
        )
        self.assertEqual(
            {os.path.normpath(full), os.path.normpath(no_drums)},
            {
                path for item in stem_group["variants"]
                for path in item["paths"]
            },
        )
        self.assertNotIn(other_folder, {
            path for item in stem_group["variants"]
            for path in item["paths"]
        })
        self.assertEqual(1, report["summary"]["same_name_format_group_count"])
        format_group = report["pack_review"]["same_name_format_groups"][0]
        self.assertEqual("hat", format_group["base_name"])
        self.assertEqual({"WAV", "AIFF"}, set(format_group["formats"]))
        self.assertEqual(2, report["summary"]["full_mix_file_count"])
        self.assertEqual(
            {os.path.normpath(full), os.path.normpath(full_loop)},
            {
                item["path"] for item in report["pack_review"]["full_mix_files"]
            },
        )
        self.assertEqual([], report["cleanup_candidates"])

        for bucket in ("stem_variations", "same_name_formats"):
            self.assertTrue(report["signal_buckets"][bucket])
            self.assertTrue(all(
                "review" in item["reason"].casefold()
                or "compare" in item["reason"].casefold()
                for item in report["signal_buckets"][bucket]
            ))

    def test_numbered_variant_families_are_report_only(self):
        numbered_paths = [
            self.add_asset(f"Claps/Clap_{index:02}.wav")
            for index in range(1, 5)
        ]
        self.add_asset("Chimes/Chime_01.wav")
        self.add_asset("Chimes/Chime_02.wav")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
            folder_average_size_bytes=None,
            long_audio_threshold_seconds=None,
        )

        self.assertEqual(1, report["summary"]["numbered_variant_group_count"])
        self.assertEqual(4, report["summary"]["numbered_variant_file_count"])
        family = report["pack_review"]["numbered_variant_groups"][0]
        self.assertEqual("clap", family["base_name"])
        self.assertEqual([1, 2, 3, 4], family["numbers"])
        self.assertTrue(set(map(os.path.normpath, numbered_paths)).isdisjoint({
            item["path"] for item in report["review_candidates"]
        }))
        self.assertEqual([], report["cleanup_candidates"])

    def test_near_audio_matches_are_bounded_review_only_waveform_pairs(self):
        samples = [1000, -1000] * 2205
        first = self.add_wav_asset("near/first.wav", samples)
        slightly_changed = list(samples)
        slightly_changed[699] = -900
        second = self.add_wav_asset("near/second.wav", slightly_changed)
        unrelated = [
            (index * 7919 % 20001) - 10000
            for index in range(len(samples))
        ]
        third = self.add_wav_asset("near/unrelated.wav", unrelated)

        report = sorter_engine.analyze_bloat_candidates(self.root)

        self.assertEqual(1, report["summary"]["near_duplicate_pair_count"])
        self.assertLessEqual(
            report["summary"]["near_duplicate_pair_checks"],
            sorter_engine._BLOAT_NEAR_DUPLICATE_MAX_PAIRS,
        )
        self.assertFalse(report["summary"]["near_duplicate_scan_truncated"])
        match = report["near_duplicate_matches"][0]
        self.assertEqual(
            {os.path.normpath(first), os.path.normpath(second)},
            {item["path"] for item in match["files"]},
        )
        self.assertGreaterEqual(
            match["similarity"],
            sorter_engine._BLOAT_NEAR_DUPLICATE_CORRELATION,
        )
        self.assertNotIn(third, {
            item["path"]
            for item in report["signal_buckets"]["near_duplicate_audio"]
        })
        self.assertEqual([], report["cleanup_candidates"])

    def test_kick_snare_review_pairs_are_role_matched_and_do_not_create_cleanup_candidates(self):
        samples = [1000, -1000] * 2205
        first = self.add_wav_asset("One-Shots/Kicks/Kick_01.wav", samples)
        changed = list(samples)
        changed[699] = -900
        second = self.add_wav_asset("One-Shots/Kicks/Kick_02.wav", changed)
        self.add_wav_asset(
            "One-Shots/Snares/Snare_01.wav",
            [(index * 7919 % 20001) - 10000 for index in range(len(samples))],
        )
        self.add_wav_asset(
            "One-Shots/Kicks/Kickback_01.wav",
            [(index * 3571 % 20001) - 10000 for index in range(len(samples))],
        )

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )

        self.assertEqual(1, report["summary"]["kick_snare_pair_count"])
        match = report["kick_snare_matches"][0]
        self.assertEqual("kick", match["role"])
        self.assertEqual("Sampled waveform match", match["match_type"])
        self.assertEqual(
            {os.path.normpath(first), os.path.normpath(second)},
            {item["path"] for item in match["files"]},
        )
        self.assertEqual([], report["cleanup_candidates"])
        self.assertTrue(all(
            item["path"] in {first, second}
            for item in report["review_candidates"]
            if "similarity for kicks" in item["reason"]
        ))

    def test_exact_kick_duplicates_are_comparison_pairs_without_changing_candidate_safety(self):
        samples = [500, -500] * 100
        first = self.add_wav_asset("Kicks/kick-a.wav", samples)
        second = self.add_wav_asset("Kicks/kick-b.wav", samples)

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_audio=False, scan_duplicates=True,
        )

        self.assertEqual(1, report["summary"]["kick_snare_pair_count"])
        match = report["kick_snare_matches"][0]
        self.assertEqual("Exact duplicate", match["match_type"])
        self.assertEqual(1.0, match["similarity"])
        self.assertEqual(
            {os.path.normpath(first), os.path.normpath(second)},
            {item["path"] for item in match["files"]},
        )
        self.assertEqual(1, len(report["cleanup_candidates"]))
        self.assertIn(
            os.path.normpath(report["cleanup_candidates"][0]["path"]),
            {os.path.normpath(first), os.path.normpath(second)},
        )

    def test_learned_word_hint_brings_similar_audio_into_review(self):
        samples = [1000, -1000] * 2205
        seed = os.path.normpath(self.add_wav_asset("Festival/festival source.wav", samples))
        same = os.path.normpath(self.add_wav_asset("other/same.wav", samples))
        changed = list(samples)
        changed[699] = -900
        protected = os.path.normpath(self.add_wav_asset("other/protected.wav", changed))
        unrelated = os.path.normpath(self.add_wav_asset(
            "other/unrelated.wav",
            [(index * 7919 % 20001) - 10000 for index in range(len(samples))],
        ))

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, learned_words=("festival",),
        )
        candidates = {item["path"]: item for item in report["review_candidates"]}

        self.assertEqual(["festival"], candidates[seed]["learned_words"])
        for path in (same, protected):
            self.assertEqual(["festival"], candidates[path]["related_learned_words"])
            self.assertIn(seed, candidates[path]["reason"])
            self.assertIn("Similar sampled audio", candidates[path]["reason"])
        self.assertEqual([], candidates[same]["learned_words"])
        self.assertNotIn(unrelated, candidates)
        self.assertEqual([], report["cleanup_candidates"])

        quick = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, scan_audio=False, learned_words=("festival",),
        )
        self.assertNotIn(same, {item["path"] for item in quick["review_candidates"]})

    def test_learned_word_hint_links_sampled_cross_format_audio(self):
        samples = [1000, -1000] * 2205
        seed = os.path.normpath(self.add_wav_asset("festival/festival source.wav", samples))
        peer = os.path.normpath(self.add_aiff_asset("other/peer.aiff", samples))

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, learned_words=("festival",),
        )
        candidates = {item["path"]: item for item in report["review_candidates"]}

        self.assertEqual(["festival"], candidates[peer]["related_learned_words"])
        self.assertIn(seed, candidates[peer]["reason"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_same_name_in_different_formats_alone_is_not_a_review_candidate(self):
        first = self.add_asset("other/hat.wav")
        second = self.add_asset("other/hat.aiff")
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False, scan_audio=False,
            folder_average_size_bytes=None, long_audio_threshold_seconds=None,
        )

        self.assertEqual(1, report["summary"]["same_name_format_group_count"])
        paths = {item["path"] for item in report["review_candidates"]}
        self.assertNotIn(os.path.normpath(first), paths)
        self.assertNotIn(os.path.normpath(second), paths)

    def test_learned_word_audio_pairs_are_prioritized_across_sample_rates(self):
        samples = [1000, -1000] * 2205
        self.add_wav_asset("other/a.wav", samples, sample_rate=22050)
        self.add_wav_asset("other/b.wav", samples, sample_rate=22050)
        self.add_wav_asset("festival/festival source.wav", samples)
        peer = os.path.normpath(self.add_wav_asset("other/peer.wav", samples))

        with mock.patch.object(sorter_engine, "_BLOAT_NEAR_DUPLICATE_MAX_PAIRS", 1):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False, learned_words=("festival",),
            )

        candidates = {item["path"]: item for item in report["review_candidates"]}
        self.assertEqual(["festival"], candidates[peer]["related_learned_words"])
        self.assertTrue(report["summary"]["near_duplicate_scan_truncated"])

    def test_near_audio_matches_small_duration_changes_but_rejects_larger_ones(self):
        samples = [
            round(
                12000
                * (0.5 + 0.5 * math.sin(2 * math.pi * 2 * index / 44100))
                * math.sin(2 * math.pi * 440 * index / 44100)
            )
            for index in range(22_050)
        ]
        first = self.add_wav_asset("duration/first.wav", samples)
        slightly_trimmed = self.add_wav_asset(
            "duration/trimmed.wav", samples[:-882],
        )
        substantially_shorter = self.add_wav_asset(
            "duration/short.wav", samples[:-2205],
        )

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )

        self.assertEqual(1, report["summary"]["near_duplicate_pair_count"])
        match = report["near_duplicate_matches"][0]
        self.assertEqual(
            {os.path.normpath(first), os.path.normpath(slightly_trimmed)},
            {item["path"] for item in match["files"]},
        )
        self.assertEqual("amplitude envelope", match["feature"])
        self.assertAlmostEqual(0.04, match["duration_difference"], places=2)
        self.assertNotIn(substantially_shorter, {
            item["path"]
            for item in report["signal_buckets"]["near_duplicate_audio"]
        })
        self.assertEqual([], report["cleanup_candidates"])

    def test_duration_tolerant_scores_preserve_each_offset_and_reuse_shorter_features(self):
        shorter = array.array("f", (math.sin(index * 0.31) for index in range(64)))
        longer = array.array("f", (math.sin((index - 2) * 0.31) for index in range(64)))

        def original_score(ratio):
            scores = []
            max_offset = (len(longer) - 1) * (1.0 - ratio)
            for offset in range(math.ceil(max_offset) + 1):
                samples = array.array("f")
                for index in range(len(shorter)):
                    position = min(len(longer) - 1, offset + index * ratio)
                    lower = int(position)
                    upper = min(lower + 1, len(longer) - 1)
                    fraction = position - lower
                    samples.append(
                        longer[lower] * (1.0 - fraction) + longer[upper] * fraction
                    )
                score = sorter_engine._waveform_correlation(shorter, samples)
                if score is not None:
                    scores.append(score)
            return max(scores, key=abs) if scores else None

        for ratio in (0.95, 0.97, 0.999):
            with self.subTest(ratio=ratio):
                expected = original_score(ratio)
                with mock.patch.object(
                    sorter_engine, "_prepare_waveform_correlation",
                    wraps=sorter_engine._prepare_waveform_correlation,
                ) as prepare:
                    result = sorter_engine._duration_tolerant_waveform_correlation(
                        shorter, longer, ratio,
                    )
                self.assertEqual(expected, result)
                self.assertEqual(1, sum(call.args[0] is shorter for call in prepare.call_args_list))

        silence = array.array("f", [0.0] * 64)
        self.assertIsNone(sorter_engine._duration_tolerant_waveform_correlation(
            silence, longer, 0.95,
        ))
        self.assertIsNone(sorter_engine._duration_tolerant_waveform_correlation(
            shorter, longer, 0.94,
        ))

    def test_near_audio_pair_comparison_limit_is_reported(self):
        samples = [1000, -1000] * 2205
        for name in ("first.wav", "second.wav", "third.wav"):
            self.add_wav_asset(name, samples)

        with mock.patch.object(
            sorter_engine, "_BLOAT_NEAR_DUPLICATE_MAX_PAIRS", 1,
        ):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
            )

        self.assertEqual(1, report["summary"]["near_duplicate_pair_checks"])
        self.assertTrue(report["summary"]["near_duplicate_scan_truncated"])

    def test_duration_pruning_does_not_spend_pair_budget_on_dissimilar_lengths(self):
        samples = [1000, -1000] * 22050
        first = self.add_wav_asset("durations/a-one-second.wav", samples)
        near = self.add_wav_asset(
            "durations/b-near-match.wav", samples + [1000, -1000] * 441,
        )
        self.add_wav_asset("durations/c-two-seconds.wav", samples * 2)
        self.add_wav_asset("durations/d-four-seconds.wav", samples * 4)

        with mock.patch.object(
            sorter_engine, "_BLOAT_NEAR_DUPLICATE_MAX_PAIRS", 1,
        ):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
            )

        self.assertEqual(1, report["summary"]["near_duplicate_pair_checks"])
        self.assertFalse(report["summary"]["near_duplicate_scan_truncated"])
        self.assertEqual(
            {os.path.normpath(first), os.path.normpath(near)},
            {
                path
                for match in report["near_duplicate_matches"]
                for path in (item["path"] for item in match["files"])
            },
        )
        self.assertEqual([], report["cleanup_candidates"])

    def test_project_usage_matches_active_sample_refs_and_stays_review_only(self):
        project_asset = self.add_asset("Project/Samples/kick.wav")
        user_library_asset = self.add_asset("Samples/user-library-snare.wav")
        additional_reference_asset = self.add_asset("Metadata/embedded.wav")
        unreferenced_asset = self.add_asset("Unused/texture.wav")
        self.add_als_project(
            "Project/Live Set.als",
            """
            <Ableton><LiveSet>
              <SampleRef><FileRef>
                <RelativePathType Value="3"/>
                <RelativePath Value="Samples/kick.wav"/>
              </FileRef></SampleRef>
              <SampleRef><FileRef>
                <RelativePathType Value="3"/>
                <RelativePath Value="Samples/kick.wav"/>
              </FileRef></SampleRef>
              <SampleRef><FileRef>
                <RelativePathType Value="6"/>
                <RelativePath Value="Samples/user-library-snare.wav"/>
              </FileRef></SampleRef>
              <SampleRef><FileRef>
                <RelativePathType Value="1"/>
                <Path Value="Z:/External/kick.wav"/>
              </FileRef></SampleRef>
              <DeviceFileRef><FileRef>
                <RelativePathType Value="3"/>
                <RelativePath Value="../Metadata/embedded.wav"/>
              </FileRef></DeviceFileRef>
              <SampleRef><SourceContext><OriginalFileRef><FileRef>
                <RelativePathType Value="3"/>
                <RelativePath Value="../Unused/texture.wav"/>
              </FileRef></OriginalFileRef></SourceContext></SampleRef>
            </LiveSet></Ableton>
            """,
        )
        self.add_als_project(
            "Backup/Older Set.als",
            """
            <Ableton><LiveSet><SampleRef><FileRef>
              <RelativePathType Value="3"/>
              <RelativePath Value="../Project/Samples/kick.wav"/>
            </FileRef></SampleRef></LiveSet></Ableton>
            """,
            compressed=False,
        )

        report = sorter_engine.analyze_bloat_candidates(self.root)
        usage = report["project_usage"]
        referenced = {item["path"]: item for item in usage["referenced_assets"]}

        self.assertEqual(2, usage["project_files_found"])
        self.assertEqual(2, usage["project_files_scanned"])
        self.assertEqual(5, usage["sample_file_references"])
        self.assertEqual(4, usage["matched_project_references"])
        self.assertEqual(1, usage["unmatched_project_references"])
        self.assertEqual(1, usage["additional_file_references"])
        self.assertEqual(1, usage["matched_additional_file_references"])
        self.assertEqual(0, usage["unmatched_additional_file_references"])
        self.assertEqual(1, usage["additional_reference_asset_count"])
        self.assertEqual(2, usage["referenced_asset_count"])
        self.assertEqual(2, usage["unreferenced_asset_count"])
        self.assertEqual(0, usage["unassessed_asset_count"])
        self.assertEqual(2, referenced[os.path.normpath(project_asset)]["project_count"])
        self.assertEqual(1, referenced[os.path.normpath(user_library_asset)]["project_count"])
        self.assertEqual(
            {os.path.normpath(additional_reference_asset),
             os.path.normpath(unreferenced_asset)},
            {item["path"] for item in usage["unreferenced_assets"]},
        )
        self.assertEqual(
            os.path.normpath(additional_reference_asset),
            usage["additional_referenced_assets"][0]["path"],
        )
        self.assertTrue(usage["project_scan_complete"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_project_pack_references_are_bounded_and_only_trusted_paths_match(self):
        pack_asset = self.add_asset("Samples/pack-sample.wav")
        relative_only_asset = self.add_asset("Samples/relative-only.wav")
        type6_set = b"""
            <Ableton><LiveSet><SampleRef><FileRef>
              <RelativePathType Value="6"/>
              <RelativePath Value="Samples/pack-sample.wav"/>
            </FileRef></SampleRef></LiveSet></Ableton>
        """
        relative_set = b"""
            <Ableton><LiveSet><SampleRef><FileRef>
              <RelativePathType Value="3"/>
              <RelativePath Value="../Samples/relative-only.wav"/>
            </FileRef></SampleRef></LiveSet></Ableton>
        """
        project_pack_path = os.path.join(self.root, "Bundle.alp")
        with zipfile.ZipFile(project_pack_path, "w") as project_pack:
            project_pack.writestr("Ableton Project/Set.als", type6_set)
            project_pack.writestr(
                "Ableton Project/Compressed Set.als", gzip.compress(type6_set),
            )
            project_pack.writestr("Ableton Project/Relative Set.als", relative_set)
            project_pack.writestr("../Unsafe.als", type6_set)

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        usage = report["project_usage"]
        referenced = usage["referenced_assets"]

        self.assertEqual(1, usage["project_packs_found"])
        self.assertEqual(1, usage["project_packs_scanned"])
        self.assertEqual(4, usage["project_pack_sets_found"])
        self.assertEqual(3, usage["project_pack_sets_scanned"])
        self.assertEqual(1, usage["project_pack_sets_skipped"])
        self.assertEqual(2, usage["matched_project_references"])
        self.assertEqual(1, usage["unmatched_project_references"])
        self.assertEqual(
            os.path.normpath(pack_asset), referenced[0]["path"],
        )
        self.assertEqual(2, referenced[0]["project_count"])
        self.assertFalse(any(
            item["path"] == os.path.normpath(relative_only_asset)
            for item in referenced
        ))
        self.assertFalse(usage["project_scan_complete"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_project_pack_entry_limit_keeps_assets_unassessed(self):
        self.add_asset("possibly-used.wav")
        project_pack_path = os.path.join(self.root, "Large.alp")
        with zipfile.ZipFile(project_pack_path, "w") as project_pack:
            project_pack.writestr("Set A.als", b"<Ableton/>")
            project_pack.writestr("Set B.als", b"<Ableton/>")

        with mock.patch.object(
            sorter_engine, "_BLOAT_PROJECT_PACK_MAX_ENTRIES", 1,
        ):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
            )
        usage = report["project_usage"]

        self.assertEqual(1, usage["project_packs_found"])
        self.assertEqual(0, usage["project_packs_scanned"])
        self.assertEqual(1, usage["project_packs_skipped"])
        self.assertTrue(usage["project_scan_limited"])
        self.assertEqual(1, usage["unassessed_asset_count"])
        self.assertEqual(0, usage["unreferenced_asset_count"])

    def test_external_project_root_is_explicit_and_does_not_expand_asset_audit(self):
        referenced_asset = self.add_asset("Samples/external-reference.wav")
        external_root = os.path.join(self.temporary.name, "external-projects")
        os.makedirs(external_root)
        with open(os.path.join(external_root, "outside-library.wav"), "wb") as audio:
            audio.write(b"not an indexed library asset")
        project_path = os.path.join(external_root, "Live Set.als")
        with open(project_path, "wb") as project:
            project.write(b"""
                <Ableton><LiveSet><SampleRef><FileRef>
                  <RelativePathType Value="6"/>
                  <RelativePath Value="Samples/external-reference.wav"/>
                </FileRef></SampleRef></LiveSet></Ableton>
            """)

        library_only = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
            additional_project_roots=[external_root],
        )
        usage = report["project_usage"]

        self.assertEqual(0, library_only["project_usage"]["project_files_found"])
        self.assertEqual(1, usage["external_project_files_found"])
        self.assertEqual(1, usage["external_project_files_scanned"])
        self.assertEqual([os.path.normpath(external_root)], usage["external_project_roots"])
        self.assertEqual(1, usage["matched_project_references"])
        self.assertEqual(
            os.path.normpath(referenced_asset),
            usage["referenced_assets"][0]["path"],
        )
        self.assertEqual(0, report["asset_audit"]["unindexed_audio_count"])
        with self.assertRaisesRegex(ValueError, "must not overlap"):
            sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
                additional_project_roots=[self.temporary.name],
            )
        nested_root = os.path.join(external_root, "nested")
        os.makedirs(nested_root)
        with self.assertRaisesRegex(ValueError, "must not overlap each other"):
            sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
                additional_project_roots=[external_root, nested_root],
            )

    def test_asset_audit_reports_unindexed_and_missing_audio_without_candidates(self):
        missing_indexed = self.add_wav_asset("missing.wav", [0] * 4410)
        os.remove(missing_indexed)
        indexed_audio = self.add_wav_asset("indexed.wav", [1000, -1000] * 2205)

        unindexed = os.path.join(self.root, "unindexed.wav")
        with wave.open(unindexed, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(44100)
            audio.writeframes(struct.pack("<" + "h" * 4410, *([1000] * 4410)))
        with open(unindexed + ".asd", "wb") as sidecar:
            sidecar.write(b"analysis")
        orphaned_sidecar = os.path.join(self.root, "missing.wav.asd")
        with open(orphaned_sidecar, "wb") as sidecar:
            sidecar.write(b"orphaned analysis")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        audit = report["asset_audit"]

        self.assertEqual(1, audit["unindexed_audio_count"])
        self.assertEqual(os.path.getsize(unindexed), audit["unindexed_audio_bytes"])
        self.assertEqual([unindexed], audit["unindexed_audio_paths"])
        self.assertEqual(1, audit["missing_indexed_audio_count"])
        self.assertEqual(
            [os.path.normpath(missing_indexed)],
            audit["missing_indexed_audio_paths"],
        )
        self.assertEqual(1, audit["orphaned_asd_sidecar_count"])
        self.assertEqual(
            [orphaned_sidecar], audit["orphaned_asd_sidecar_paths"],
        )
        self.assertEqual(2, audit["asset_type_counts"]["audio"])
        self.assertEqual(
            os.path.normpath(indexed_audio),
            audit["largest_indexed_audio"][0]["path"],
        )
        self.assertEqual(
            os.path.normpath(indexed_audio),
            audit["oldest_indexed_audio"][0]["path"],
        )
        self.assertTrue(audit["oldest_indexed_audio"][0]["modified_utc"])
        self.assertTrue(audit["scan_complete"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_asset_audit_inventories_imported_and_processed_roots_without_verdicts(self):
        samples = os.path.join(self.root, "Imported", "Pack", "Drums", "kick.wav")
        duration_sample = os.path.join(self.root, "Imported", "Pack", "duration.wav")
        notes = os.path.join(self.root, "Processed", "notes.txt")
        os.makedirs(os.path.dirname(samples))
        os.makedirs(os.path.dirname(notes))
        with open(samples, "wb") as audio:
            audio.write(b"audio payload")
        with wave.open(duration_sample, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(44100)
            audio.writeframes(b"\x00\x00" * 4410)
        with open(notes, "wb") as document:
            document.write(b"processed notes")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        inventory = report["asset_audit"]["legacy_folder_inventory"]
        roots = {item["name"]: item for item in inventory["roots"]}

        self.assertEqual({"Imported", "Processed"}, set(roots))
        self.assertEqual(2, roots["Imported"]["file_count"])
        self.assertEqual(
            len(b"audio payload") + os.path.getsize(duration_sample),
            roots["Imported"]["total_bytes"],
        )
        self.assertEqual({".wav": 2}, roots["Imported"]["extension_counts"])
        self.assertEqual(2, roots["Imported"]["nested_directory_count"])
        self.assertEqual(["Pack"], roots["Imported"]["top_level_folders"])
        self.assertEqual(2, roots["Imported"]["audio_file_count"])
        self.assertEqual(1, roots["Imported"]["audio_duration_files"])
        self.assertAlmostEqual(
            0.1, roots["Imported"]["audio_duration_seconds"], places=6,
        )
        self.assertEqual(1, roots["Imported"]["audio_duration_unreadable_count"])
        self.assertFalse(roots["Imported"]["audio_duration_scan_complete"])
        self.assertEqual(1, roots["Processed"]["file_count"])
        self.assertEqual({".txt": 1}, roots["Processed"]["extension_counts"])
        self.assertTrue(inventory["scan_complete"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_asset_audit_includes_empty_legacy_roots(self):
        os.makedirs(os.path.join(self.root, "Imported"))

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )

        inventory = report["asset_audit"]["legacy_folder_inventory"]
        self.assertEqual(1, len(inventory["roots"]))
        self.assertEqual("Imported", inventory["roots"][0]["name"])
        self.assertEqual(0, inventory["roots"][0]["file_count"])
        self.assertTrue(inventory["scan_complete"])

    def test_asset_audit_bounds_legacy_audio_duration_metadata_reads(self):
        imported = os.path.join(self.root, "Imported")
        os.makedirs(imported)
        for name in ("first.wav", "second.wav"):
            with wave.open(os.path.join(imported, name), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(44100)
                audio.writeframes(b"\x00\x00" * 441)

        with mock.patch.object(
            sorter_engine, "_BLOAT_LEGACY_DURATION_MAX_FILES", 1,
        ):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
            )

        inventory = report["asset_audit"]["legacy_folder_inventory"]
        root_inventory = inventory["roots"][0]
        self.assertEqual(2, root_inventory["audio_file_count"])
        self.assertEqual(1, root_inventory["audio_duration_checked_count"])
        self.assertEqual(1, root_inventory["audio_duration_files"])
        self.assertTrue(root_inventory["audio_duration_scan_limited"])
        self.assertFalse(root_inventory["audio_duration_scan_complete"])

    def test_asset_audit_marks_linked_legacy_files_incomplete(self):
        imported = os.path.join(self.root, "Imported")
        os.makedirs(imported)
        target = os.path.join(self.temporary.name, "outside.wav")
        with open(target, "wb") as audio:
            audio.write(b"external audio")
        linked_audio = os.path.join(imported, "linked.wav")
        try:
            os.symlink(target, linked_audio)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"File symlinks are unavailable: {error}")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )

        inventory = report["asset_audit"]["legacy_folder_inventory"]
        self.assertFalse(inventory["scan_complete"])
        self.assertFalse(inventory["roots"][0]["scan_complete"])
        self.assertGreater(inventory["roots"][0]["error_count"], 0)
        self.assertEqual(0, inventory["roots"][0]["file_count"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_asset_audit_verifies_archive_pairs_by_exact_file_contents(self):
        matching_archive = os.path.join(self.root, "Matching.zip")
        matching_directory = os.path.join(self.root, "Matching")
        matching_audio = os.path.join(matching_directory, "Samples", "loop.wav")
        os.makedirs(os.path.dirname(matching_audio))
        payload = b"the exact extracted audio bytes"
        with zipfile.ZipFile(matching_archive, "w") as archive:
            archive.writestr("Samples/loop.wav", payload)
        with open(matching_audio, "wb") as audio:
            audio.write(payload)
        sorter_engine.index_asset(
            matching_audio, os.path.dirname(matching_audio), "test", 1.0, [],
        )

        mismatching_archive = os.path.join(self.root, "Mismatching.zip")
        mismatching_directory = os.path.join(self.root, "Mismatching")
        os.makedirs(mismatching_directory)
        with zipfile.ZipFile(mismatching_archive, "w") as archive:
            archive.writestr("loop.wav", b"archive version")
        with open(os.path.join(mismatching_directory, "loop.wav"), "wb") as audio:
            audio.write(b"different extracted version")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        audit = report["asset_audit"]

        self.assertEqual(2, audit["archive_pair_candidate_count"])
        self.assertEqual(1, len(audit["verified_archive_pairs"]))
        pair = audit["verified_archive_pairs"][0]
        self.assertEqual(os.path.normpath(matching_archive), pair["archive_path"])
        self.assertEqual(
            os.path.normpath(matching_directory),
            pair["extracted_directory"],
        )
        self.assertEqual(1, pair["file_count"])
        self.assertEqual(len(payload), pair["bytes_verified"])
        self.assertTrue(audit["archive_pair_scan_complete"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_project_usage_without_live_sets_is_unknown_not_unreferenced(self):
        self.add_asset("possibly-used.wav")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        usage = report["project_usage"]

        self.assertEqual(0, usage["project_files_found"])
        self.assertEqual(0, usage["unreferenced_asset_count"])
        self.assertEqual(1, usage["unassessed_asset_count"])
        self.assertTrue(usage["project_scan_complete"])

    def test_project_usage_malformed_sets_do_not_make_assets_look_unreferenced(self):
        self.add_asset("possibly-used.wav")
        self.add_als_project("Broken.als", "<Ableton><LiveSet>")

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        usage = report["project_usage"]

        self.assertEqual(1, usage["project_files_found"])
        self.assertEqual(0, usage["project_files_scanned"])
        self.assertEqual(1, usage["project_files_unreadable"])
        self.assertEqual(0, usage["unreferenced_asset_count"])
        self.assertEqual(1, usage["unassessed_asset_count"])
        self.assertFalse(usage["project_scan_complete"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_project_xml_size_limit_is_explicit_and_never_cleanup_eligible(self):
        self.add_asset("possibly-used.wav")
        self.add_als_project(
            "Large Set.als",
            "<Ableton><LiveSet>" + ("<SampleRef/>" * 10) + "</LiveSet></Ableton>",
        )

        with mock.patch.object(sorter_engine, "_BLOAT_PROJECT_MAX_EXPANDED_BYTES", 8):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_duplicates=False,
            )
        usage = report["project_usage"]

        self.assertEqual(0, usage["project_files_scanned"])
        self.assertEqual(1, usage["project_files_skipped"])
        self.assertTrue(usage["project_scan_limited"])
        self.assertEqual(0, usage["unreferenced_asset_count"])
        self.assertEqual(1, usage["unassessed_asset_count"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_project_xml_doctype_is_rejected_and_marked_unassessed(self):
        self.add_asset("sample.wav")
        self.add_als_project(
            "Entity Set.als",
            '<!DOCTYPE Ableton [<!ENTITY sample "sample.wav">]>'
            '<Ableton><LiveSet><SampleRef><FileRef>'
            '<RelativePathType Value="3"/>'
            '<RelativePath Value="&sample;"/>'
            '</FileRef></SampleRef></LiveSet></Ableton>',
        )

        report = sorter_engine.analyze_bloat_candidates(
            self.root, scan_duplicates=False,
        )
        usage = report["project_usage"]

        self.assertEqual(0, usage["project_files_scanned"])
        self.assertEqual(1, usage["project_files_unreadable"])
        self.assertEqual(1, usage["unassessed_asset_count"])
        self.assertIn("document types are not supported", usage["scan_errors"][0]["reason"])
        self.assertEqual([], report["cleanup_candidates"])

    def test_pcm_decoder_sign_extends_24_bit_samples(self):
        big_endian = bytes.fromhex("800000ffffff0000007fffff")
        little_endian = bytes.fromhex("000080ffffff000000ffff7f")

        self.assertEqual(
            [-8_388_608, -1, 0, 8_388_607],
            list(sorter_engine._iter_pcm_samples(
                big_endian, 3, byteorder="big", unsigned_8bit=False,
            )),
        )
        self.assertEqual(
            [-8_388_608, -1, 0, 8_388_607],
            list(sorter_engine._iter_pcm_samples(
                little_endian, 3, byteorder="little", unsigned_8bit=False,
            )),
        )


if __name__ == "__main__":
    unittest.main()
