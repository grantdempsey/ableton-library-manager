import json
import os
import re
import tempfile
import threading
import unittest
from unittest import mock

import rule_suggester
import sorter_engine


class _Window:
    def after(self, _delay, callback):
        callback()


class RuleSuggesterTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.tmp = fixture.name
        self._config = sorter_engine.CONFIG_FILE
        self._index = sorter_engine.ASSET_INDEX_FILE
        sorter_engine.CONFIG_FILE = os.path.join(self.tmp, "cfg.json")
        sorter_engine.ASSET_INDEX_FILE = os.path.join(self.tmp, "idx.db")
        sorter_engine.load_external_config()
        self.addCleanup(self._restore)
        self.lib = os.path.join(self.tmp, "lib")
        self.catch_all = os.path.join(self.lib, "Samples", "One-Shots", "Other One-Shots")
        os.makedirs(self.catch_all)

    def _restore(self):
        sorter_engine.CONFIG_FILE = self._config
        sorter_engine.ASSET_INDEX_FILE = self._index
        sorter_engine.load_external_config()

    def _files(self, names, folder=None):
        for name in names:
            with open(os.path.join(folder or self.catch_all, name), "wb") as handle:
                handle.write(b"x")

    def test_suggests_reliable_word_with_new_folder(self):
        self._files([f"Pack - Rain {i}.wav" for i in range(20)])
        suggestions = rule_suggester.suggest_rules(self.lib)
        rain = [s for s in suggestions if s["token"] == "rain"]
        self.assertEqual(len(rain), 1)
        self.assertEqual(rain[0]["target"], "Nature")
        self.assertTrue(rain[0]["is_new_folder"])
        self.assertEqual(20, rain[0]["count"])
        self.assertEqual(20, rain[0]["min_files"])
        self.assertEqual(0.95, rain[0]["min_share"])

    def test_targeted_check_matches_full_scan_for_the_selected_word(self):
        self._files([f"Pack - Rain {i}.wav" for i in range(20)])
        self._files([f"Pack - Thunder {i}.wav" for i in range(20)])
        full = {s["token"]: s for s in rule_suggester.suggest_rules(self.lib)}
        targeted = {s["token"]: s for s in rule_suggester.suggest_rules(self.lib, only_words=["rain"])}
        self.assertIn("thunder", full)
        self.assertNotIn("thunder", targeted)
        self.assertEqual(full["rain"], targeted["rain"])

    def test_scans_only_the_library_catch_all_folder(self):
        nested_catch_all = os.path.join(self.catch_all, "nested")
        unrelated_catch_all = os.path.join(
            self.lib, "Samples", "Packs", "Other One-Shots")
        os.makedirs(nested_catch_all)
        os.makedirs(unrelated_catch_all)
        self._files([f"Pack - Rain {i}.wav" for i in range(20)])
        self._files(["Pack - Rain nested.wav"], folder=nested_catch_all)
        self._files([f"Pack - Rain unrelated {i}.wav" for i in range(20)], folder=unrelated_catch_all)

        rain = next(
            suggestion for suggestion in rule_suggester.suggest_rules(self.lib)
            if suggestion["token"] == "rain"
        )
        self.assertEqual(21, rain["count"])

    def test_already_filed_one_shots_are_judged_by_name_not_their_folder(self):
        percussion = os.path.join(self.lib, "Samples", "One-Shots", "Percussion")
        nature = os.path.join(self.lib, "Samples", "One-Shots", "Nature")
        os.makedirs(percussion)
        os.makedirs(nature)
        self._files([f"Pack - Tabla {i}.wav" for i in range(20)], folder=percussion)
        self._files([f"Pack - Thing {i}.wav" for i in range(20)], folder=nature)
        self._files([f"Pack - Conga Loop {i}.wav" for i in range(20)], folder=percussion)

        found = {s["token"]: s["target"] for s in rule_suggester.suggest_rules(self.lib)}
        self.assertEqual("Percussion", found.get("tabla"))
        self.assertNotIn("thing", found)
        self.assertNotIn("pack", found, "The folder a sound sits in must not become evidence.")
        self.assertNotIn("conga", found, "Loops filed among one-shots are not one-shot evidence.")

    def test_excluded_folder_is_not_scanned_regardless_of_capitalization(self):
        folder = os.path.join(self.catch_all, "Vendor")
        os.makedirs(folder)
        self._files([f"Pack - Rain {i}.wav" for i in range(20)], folder=folder)
        with mock.patch.object(sorter_engine, "IGNORED_DIRECTORIES", ["vendor"]):
            self.assertEqual([], rule_suggester.suggest_rules(self.lib))

    def test_the_folder_a_sound_sits_in_does_not_decide_its_suggestion(self):
        nested_nature = os.path.join(self.catch_all, "Nature")
        os.makedirs(nested_nature)
        self._files([f"Splash {index}.wav" for index in range(20)], folder=nested_nature)

        found = {suggestion["token"] for suggestion in rule_suggester.suggest_rules(self.lib)}

        self.assertNotIn("splash", found)

    def test_suggestion_refresh_reports_malformed_xo_folder_configuration(self):
        config = os.path.join(self.tmp, "invalid-profile.json")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write('{"XO_CUSTOM_TYPES":{"Custom":"not a list"}}')
        original_error = sorter_engine.XO_CONFIG_LOAD_ERROR
        self.addCleanup(setattr, sorter_engine, "XO_CONFIG_LOAD_ERROR", original_error)

        with mock.patch.object(sorter_engine, "CONFIG_FILE", config):
            with self.assertRaisesRegex(ValueError, "XO_CUSTOM_TYPES"):
                rule_suggester.suggest_rules(self.lib)

    def test_default_requires_twenty_files_and_explicit_lower_threshold_is_preserved(self):
        self._files([f"Pack - Rain {i}.wav" for i in range(19)])
        self.assertEqual([], rule_suggester.suggest_rules(self.lib))
        suggestions = rule_suggester.suggest_rules(self.lib, min_files=5)
        self.assertEqual(19, suggestions[0]["count"])
        self.assertEqual(5, suggestions[0]["min_files"])
        with self.assertRaisesRegex(ValueError, "no longer supported"):
            rule_suggester.revalidate_candidates([
                dict(suggestions[0], evidence_source="filename_vocabulary")
            ])
        self._files(["Pack - Rain 19.wav"])
        refreshed = rule_suggester.revalidate_candidates([
            dict(suggestions[0], evidence_source="filename_vocabulary")
        ])
        self.assertEqual(20, refreshed[0]["min_files"])

    def test_filename_evidence_requires_twenty_supporters_not_just_observations(self):
        self._files([f"Rain {index}.wav" for index in range(19)])
        self._files([f"Rain Conga conflict {index}.wav" for index in range(2)])
        self.assertEqual([], rule_suggester.suggest_rules(self.lib, min_share=0.90))
        self._files(["Rain 19.wav"])
        self.assertEqual([], rule_suggester.suggest_rules(self.lib))
        suggestions = rule_suggester.suggest_rules(self.lib, min_share=0.90)
        self.assertEqual(20, suggestions[0]["count"])
        self.assertEqual(22, suggestions[0]["evidence_total"])
        self._files(["Rain Conga conflict 2.wav"])
        self.assertEqual([], rule_suggester.suggest_rules(self.lib, min_share=0.90))

    def test_weak_words_do_not_contradict_and_unknown_words_need_live_tags(self):
        self._files([f"Conga Hit {index}.wav" for index in range(20)])
        self._files([f"Zorblax Kick {index}.wav" for index in range(20)])
        found = {s["token"]: s["target"] for s in rule_suggester.suggest_rules(self.lib)}
        self.assertEqual("Percussion", found.get("conga"))
        self.assertNotIn("zorblax", found, "A word only names share is not a rule by itself.")

    def test_ignores_rare_words_and_words_existing_rules_cover(self):
        self._files(["Pack - Rain 1.wav", "Pack - Rain 2.wav"] + [f"Kick {i}.wav" for i in range(8)])
        tokens = {s["token"] for s in rule_suggester.suggest_rules(self.lib)}
        self.assertNotIn("rain", tokens)
        self.assertNotIn("kick", tokens)

    def test_priority_preview_matches_actual_placement(self):
        self._files([f"Pack - Djembe {i}.wav" for i in range(20)])
        rule_suggester.add_suggestions_as_candidates(rule_suggester.suggest_rules(self.lib))
        preview = sorter_engine.suggest_rule_priority(r"\bdjembe\w*\b", "Percussion")
        sorter_engine.review_learning_candidate("djembe", "Percussion", "approved")
        ordered = sorter_engine._ordered_rule_patterns(
            {"DRUM_KEYWORDS": sorter_engine.DRUM_KEYWORDS, "RULE_METADATA": sorter_engine.RULE_METADATA})
        self.assertEqual(ordered.index(r"\bdjembe\w*\b") + 1, preview["position"])

    def test_custom_xo_type_and_learned_suggestions(self):
        import xo_filter
        self.addCleanup(xo_filter.apply_custom_types)
        xo_filter.save_custom_types({"Melodies": ["melody"], "Kicks": ["thump"]})
        self.assertEqual(xo_filter.classify(os.path.join(self.lib, "Pack - Melody 1.wav"), self.lib)[0], "Melodies")
        self.assertEqual(xo_filter.classify(os.path.join(self.lib, "Big Thump.wav"), self.lib)[0], "Kicks")
        xo_filter.save_custom_types({})
        self.assertIsNone(xo_filter.classify(os.path.join(self.lib, "Pack - Melody 1.wav"), self.lib)[0])
        self._files([f"Zzyx Pack - Quasar {i}.wav" for i in range(30)] + [f"Other Thing {i}.wav" for i in range(40)])
        words = [s["word"] for s in xo_filter.suggest_types(self.lib)]
        self.assertIn("quasar", words)

    def test_deleted_rule_can_be_suggested_again(self):
        self._files([f"Pack - Djembe {i}.wav" for i in range(20)])
        rule_suggester.add_suggestions_as_candidates(rule_suggester.suggest_rules(self.lib))
        sorter_engine.review_learning_candidate("djembe", "Percussion", "approved")
        self.assertEqual(rule_suggester.suggest_rules(self.lib), [])
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        data["DRUM_KEYWORDS"].pop(r"\bdjembe\w*\b")
        sorter_engine._write_config(data)
        sorter_engine.load_external_config()
        again = rule_suggester.suggest_rules(self.lib)
        self.assertEqual(rule_suggester.add_suggestions_as_candidates(again), 1)

    def test_suggestions_carry_a_sound_check_of_their_own_files(self):
        self._files([f"Pack - Rain {i}.wav" for i in range(20)])
        seen = {}

        def check(groups, root):
            seen.update(groups)
            return {key: {"state": "ok", "files": 20, "checked": 18, "agree": 2, "other": "Kicks"}
                    for key in groups}
        with mock.patch.object(rule_suggester.sound_match, "sound_check", side_effect=check):
            suggestions = rule_suggester.suggest_rules(self.lib)
        rain = next(s for s in suggestions if s["token"] == "rain")
        target, paths = next(group for group in seen.values() if group[0] == "Nature")
        self.assertEqual(20, len(paths))
        self.assertNotIn("_paths", rain)
        self.assertEqual(2, rain["sound_check"]["agree"])
        rule_suggester.add_suggestions_as_candidates(suggestions)
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)["LEARNED_RULE_CANDIDATES"]
        self.assertEqual("Kicks", next(c for c in saved if c["token"] == "rain")["sound_check"]["other"])

    def test_candidates_are_stored_once_as_pending(self):
        self._files([f"Pack - Djembe {i}.wav" for i in range(20)])
        suggestions = rule_suggester.suggest_rules(self.lib)
        self.assertEqual(rule_suggester.add_suggestions_as_candidates(suggestions), 1)
        self.assertEqual(rule_suggester.add_suggestions_as_candidates(suggestions), 0)
        with open(sorter_engine.CONFIG_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["LEARNED_RULE_CANDIDATES"][0]["status"], "pending")

    def test_approved_rule_moves_catch_all_files_on_organize(self):
        self._files([f"Pack - Djembe {i}.wav" for i in range(20)])
        self._files(["Shaker hit.wav"])
        suggestions = rule_suggester.suggest_rules(self.lib)
        rule_suggester.add_suggestions_as_candidates(suggestions)
        sorter_engine.review_learning_candidate("djembe", "Percussion", "approved")
        done = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            self.lib, self.lib, _Window(), lambda _m: None,
            lambda *_: done.set(), copy_mode=False)
        sorter.start_parallel_sort()
        finished = done.wait(30)
        if not finished:
            sorter.cancel()
        sorter.worker_thread.join(10)
        self.assertTrue(finished, "tagged stress Move did not complete within 30s")
        self.assertFalse(sorter.worker_thread.is_alive())
        percussion = os.path.join(self.lib, "Samples", "One-Shots", "Percussion")
        self.assertEqual(20, len([
            name for name in os.listdir(percussion)
            if os.path.isfile(os.path.join(percussion, name))
        ]))
        self.assertTrue(os.path.isfile(os.path.join(percussion, "Pack - Djembe 0.wav")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.lib, "Samples", "One-Shots", "Needs review", "Shaker hit.wav")))
        self.assertTrue(any(item["source"].endswith("Shaker hit.wav")
                            and item["reason"] == "review_folder_name" for item in sorter.operation_plan))
        self.assertFalse(os.path.exists(os.path.join(self.lib, "Percussion")))
    def test_loop_layout_applies_to_new_and_existing_loops(self):
        loops = os.path.join(self.lib, "Samples", "Loops", "100-114 BPM", "AMIN")
        custom = os.path.join(self.lib, "Samples", "Loops", "My Favorites")
        os.makedirs(loops)
        os.makedirs(custom)
        self._files(["Dark Loop 105 BPM Amin.wav"], folder=loops)
        self._files(["Keeper Loop 105 BPM Amin.wav"], folder=custom)
        self._files(["Fresh Loop 120 BPM Cmaj.wav"], folder=self.catch_all)
        sorter_engine.LOOP_LAYOUT = ["key", "bpm"]
        self.addCleanup(lambda: setattr(sorter_engine, "LOOP_LAYOUT", ["role"]))
        done = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            self.lib, self.lib, _Window(), lambda _m: None,
            lambda *_: done.set(), copy_mode=False)
        sorter.start_parallel_sort()
        self.assertTrue(done.wait(10))
        base = os.path.join(self.lib, "Samples", "Loops")
        self.assertTrue(os.path.exists(os.path.join(base, "AMIN", "100-114 BPM", "Dark Loop 105 BPM Amin.wav")))
        self.assertTrue(os.path.exists(os.path.join(base, "CMAJ", "115-129 BPM", "Fresh Loop 120 BPM Cmaj.wav")))
        self.assertTrue(os.path.exists(os.path.join(custom, "Keeper Loop 105 BPM Amin.wav")))

    def test_role_first_layout_routes_unclear_loops_to_review_folder(self):
        self._files(["Drum Loop 105 BPM.wav", "Mystery Loop 105 BPM.wav"])
        legacy = os.path.join(self.lib, "Samples", "Loops", "100-114 BPM", "AMIN")
        os.makedirs(legacy)
        self._files(["Legacy Drum Loop 105 BPM.wav"], folder=legacy)
        sorter_engine.LOOP_LAYOUT = ["role", "bpm"]
        sorter_engine.LOOP_ROLE_HINTS = {"drum": "Drums & Percussion"}
        self.addCleanup(lambda: setattr(sorter_engine, "LOOP_ROLE_HINTS", {}))
        self.addCleanup(lambda: setattr(sorter_engine, "LOOP_LAYOUT", ["role"]))
        done = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            self.lib, self.lib, _Window(), lambda _m: None,
            lambda *_: done.set(), copy_mode=False)
        sorter.start_parallel_sort()
        self.assertTrue(done.wait(10))
        base = os.path.join(self.lib, "Samples", "Loops")
        self.assertTrue(os.path.exists(os.path.join(
            base, "Drums & Percussion", "100-114 BPM", "Drum Loop 105 BPM.wav"
        )))
        self.assertTrue(os.path.exists(os.path.join(
            self.lib, "Samples", "One-Shots", "Needs review", "Mystery Loop 105 BPM.wav")))
        self.assertTrue(os.path.exists(os.path.join(
            base, "Drums & Percussion", "100-114 BPM", "Legacy Drum Loop 105 BPM.wav"
        )))
        self.assertFalse(os.path.exists(os.path.join(legacy, "Legacy Drum Loop 105 BPM.wav")))

    def test_numeric_tempo_after_loop_name_routes_without_bpm_suffix(self):
        cases = (
            ("ATYA_SKII_Drum_Loop_80_1.wav", "99 BPM and Below"),
            ("ATYA_SKII_Drum_Loop_130_1_UKG.wav", "130-149 BPM"),
        )
        for filename, expected_tempo_folder in cases:
            with self.subTest(filename=filename):
                f_lower = filename.lower()
                f_normalized = re.sub(r"[_#\-]", " ", f_lower)
                self.assertEqual(
                    ["Drums & Percussion", expected_tempo_folder],
                    sorter_engine.loop_subfolders(
                        f_normalized, f_lower, layout=["role", "bpm"],
                        role="Drums & Percussion",
                    ),
                )

    def test_layout_recommendation_recognizes_tempo_without_bpm_suffix(self):
        self._files(
            [f"Drum Loop 130_{index}.wav" for index in range(20)],
            folder=self.catch_all,
        )

        recommendation = sorter_engine.recommend_loop_layout(self.lib)

        self.assertEqual(["role"], recommendation["layout"])
        self.assertEqual(1.0, recommendation["stats"]["bpm"]["coverage"])

    def test_role_layout_migrates_generated_no_key_info_loop_folders(self):
        legacy = os.path.join(
            self.lib, "Samples", "Loops", "100-114 BPM", "No Key Info"
        )
        os.makedirs(legacy)
        self._files(["Legacy Drum Loop 105 BPM.wav"], folder=legacy)
        sorter_engine.IGNORED_DIRECTORIES = ["No Key Info"]
        sorter_engine.LOOP_LAYOUT = ["role"]
        sorter_engine.LOOP_ROLE_HINTS = {"drum": "Drums & Percussion"}
        self.addCleanup(lambda: setattr(sorter_engine, "LOOP_ROLE_HINTS", {}))
        self.addCleanup(lambda: setattr(sorter_engine, "LOOP_LAYOUT", ["role"]))
        done = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            self.lib, self.lib, _Window(), lambda _m: None,
            lambda *_: done.set(), copy_mode=False,
        )

        sorter.start_parallel_sort()

        self.assertTrue(done.wait(10))
        target = os.path.join(
            self.lib, "Samples", "Loops", "Drums & Percussion",
            "Legacy Drum Loop 105 BPM.wav",
        )
        self.assertTrue(os.path.isfile(target))
        self.assertFalse(os.path.exists(os.path.join(
            legacy, "Legacy Drum Loop 105 BPM.wav"
        )))

    def test_recommended_layout_stays_role_only_with_dense_or_sparse_tempo_and_key(self):
        self._files([f"Loop {90 + i} BPM {k}.wav" for i, k in enumerate(["A Min", "C Maj", "D Min", "F Maj"] * 3)])
        result = sorter_engine.recommend_loop_layout(self.lib)
        self.assertEqual(result["layout"], ["role"])
        self.assertEqual(1.0, result["stats"]["bpm"]["coverage"])
        self.assertEqual(1.0, result["stats"]["key"]["coverage"])
        self._files([f"Groove {i} loop {95 + i} bpm.wav" for i in range(30)], folder=self.catch_all)
        result = sorter_engine.recommend_loop_layout(self.lib)
        self.assertEqual(result["layout"], ["role"])

    def test_invalid_loop_layout_is_rejected(self):
        with self.assertRaises(ValueError):
            sorter_engine._validate_config({"LOOP_LAYOUT": ["bpm", "bpm"]})
        with self.assertRaises(ValueError):
            sorter_engine._validate_config({"LOOP_LAYOUT": ["pack"]})


if __name__ == "__main__":
    unittest.main()
