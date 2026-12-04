import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import loop_rule_suggester
import sorter_engine
import tag_evidence


class LoopRuleSuggesterTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.tmp = fixture.name
        self._config = sorter_engine.CONFIG_FILE
        self._index = sorter_engine.ASSET_INDEX_FILE
        sorter_engine.CONFIG_FILE = os.path.join(self.tmp, "config.json")
        sorter_engine.ASSET_INDEX_FILE = os.path.join(self.tmp, "assets.db")
        sorter_engine.load_external_config()
        self.addCleanup(self._restore)
        self.library = os.path.join(self.tmp, "library")
        os.makedirs(self.library)

    def _restore(self):
        sorter_engine.CONFIG_FILE = self._config
        sorter_engine.ASSET_INDEX_FILE = self._index
        sorter_engine.load_external_config()

    def test_demo_track_does_not_count_as_a_loop_learning_example(self):
        path = os.path.join(self.library, "Samples", "Loops", "Demo Track Full Mix 120 BPM.wav")
        self.assertFalse(loop_rule_suggester._is_loop(
            path, self.library, tag_evidence.interpret_manual_tags(())))

    def _make_loops(self, word, role, count):
        paths = []
        for index in range(count):
            path = os.path.join(
                self.library, f"{word} {role} Loop 100 BPM {index}.wav"
            )
            Path(path).write_bytes(b"test")
            paths.append(path)
        return paths

    def test_previous_role_folder_is_not_evidence_for_the_loop(self):
        path = os.path.join(
            self.library, "Samples", "Loops", "Drums & Percussion", "bass_loop_120bpm.wav",
        )
        self.assertEqual("Bass & Low End", sorter_engine.loop_role_folder(path, self.library))

    def test_suggests_and_approves_a_reliable_loop_word(self):
        paths = self._make_loops("Agogo", "", 20)
        before = {path: Path(path).read_bytes() for path in paths}

        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)
        suggestion = next(item for item in suggestions if item["token"] == "agogo")
        self.assertEqual("Drums & Percussion", suggestion["target"])
        self.assertEqual(20, suggestion["count"])
        self.assertEqual(20, suggestion["evidence_total"])

        loop_rule_suggester.store_loop_role_suggestions(
            suggestions, library_root=self.library
        )
        novel = os.path.join(self.library, "Agogo Loop preview.wav")
        Path(novel).write_bytes(b"test")
        before[novel] = Path(novel).read_bytes()
        self.assertEqual(
            "Needs review",
            sorter_engine.loop_role_folder(novel, self.library),
        )
        candidate = sorter_engine.LOOP_ROLE_CANDIDATES[0]
        loop_rule_suggester.review_loop_role_suggestions(
            ((candidate["token"], candidate["target"], candidate["library_root"]),),
            "approved",
        )

        self.assertEqual(
            "Drums & Percussion",
            sorter_engine.loop_role_folder(novel, self.library),
        )
        self.assertEqual("approved", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])
        self.assertEqual(before, {path: Path(path).read_bytes() for path in before})
        loop_rule_suggester.remove_loop_role_hint("agogo")
        self.assertEqual({}, sorter_engine.LOOP_ROLE_HINTS)
        self.assertEqual("Needs review", sorter_engine.loop_role_folder(novel, self.library))
        self.assertEqual("removed", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])
        self.assertEqual("stopped", sorter_engine.LOOP_ROLE_CANDIDATES[0]["decision_reason"])
        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)
        self.assertEqual(
            0,
            loop_rule_suggester.store_loop_role_suggestions(
                suggestions, library_root=self.library
            ),
        )

    def test_targeted_check_matches_full_scan_for_the_selected_word(self):
        self._make_loops("Agogo", "", 20)
        self._make_loops("Wurli", "", 20)
        full = {s["token"]: s for s in loop_rule_suggester.suggest_loop_role_rules(self.library)}
        targeted = {
            s["token"]: s
            for s in loop_rule_suggester.suggest_loop_role_rules(self.library, only_words=["agogo"])
        }
        self.assertIn("wurli", full)
        self.assertNotIn("wurli", targeted)
        self.assertEqual(full["agogo"], targeted["agogo"])

    def test_app_folders_do_not_vote_and_names_alone_cannot_teach_new_words(self):
        folder = os.path.join(self.library, "Samples", "Loops", "Drums & Percussion")
        os.makedirs(folder)
        for index in range(20):
            Path(folder, f"Fresh Loop 100 BPM {index}.wav").write_bytes(b"test")
            Path(folder, f"Agogo Loop 100 BPM {index}.wav").write_bytes(b"test")
        found = {item["token"]: item for item in loop_rule_suggester.suggest_loop_role_rules(self.library)}
        self.assertNotIn("fresh", found, "The folder the app filed a loop into is not evidence.")
        self.assertEqual("Drums & Percussion", found["agogo"]["target"])
        self.assertEqual(20, found["agogo"]["would_sort"])

    def test_sound_word_contradicted_by_the_rest_of_the_name_is_not_suggested(self):
        self._make_loops("Vibes", "Drum", 20)
        found = {item["token"] for item in loop_rule_suggester.suggest_loop_role_rules(self.library)}
        self.assertNotIn("vibes", found)

    def test_word_that_would_sort_nothing_new_is_not_suggested(self):
        self._make_loops("Agogo", "Drum", 20)
        found = {item["token"] for item in loop_rule_suggester.suggest_loop_role_rules(self.library)}
        self.assertNotIn("agogo", found)

    def test_live_tags_can_teach_a_new_word_but_not_a_pack_name(self):
        for index in range(20):
            Path(self.library, f"Big Zorblax Loop {index}.wav").write_bytes(b"test")
            Path(self.library, f"Kvip {('Real', 'Afro', 'Deep')[index % 3]} Loop {index}.wav").write_bytes(b"test")
        for index in range(2):
            Path(self.library, f"Big Zorblax Loop plain {index}.wav").write_bytes(b"test")
            Path(self.library, f"Kvip Real Loop plain {index}.wav").write_bytes(b"test")

        def tags(paths):
            return {
                os.path.normcase(os.path.abspath(path)): ("Drums|Drum Loop",)
                for path in paths if "plain" not in path
            }
        with mock.patch.object(loop_rule_suggester.ableton_tags, "read_sample_assignments", side_effect=tags):
            found = {item["token"]: item for item in loop_rule_suggester.suggest_loop_role_rules(self.library)}
        self.assertEqual("Drums & Percussion", found["zorblax"]["target"])
        self.assertEqual("live_manual", found["zorblax"]["evidence_source"])
        self.assertEqual(2, found["zorblax"]["would_sort"])
        self.assertNotIn("kvip", found, "A word that starts most names is a pack name.")

    def test_conflicting_approved_clues_keep_a_loop_in_review(self):
        sorter_engine.LOOP_ROLE_HINTS = {
            "zorblax": "Drums & Percussion",
            "nebula": "Vocals",
        }
        path = os.path.join(self.library, "Zorblax Nebula Loop.wav")

        self.assertEqual(
            "Needs review",
            sorter_engine.loop_role_folder(path, self.library),
        )

    def test_mixed_loop_roles_do_not_meet_the_agreement_threshold(self):
        self._make_loops("Agogo", "", 20)
        self._make_loops("Agogo", "Vocal", 3)

        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)

        self.assertNotIn("agogo", {item["token"] for item in suggestions})

    def test_existing_learned_hint_does_not_train_new_hints(self):
        self._make_loops("Zorblax", "Nebula", 20)
        sorter_engine.LOOP_ROLE_HINTS = {"nebula": "Drums & Percussion"}
        self.assertNotIn("zorblax", {
            item["token"] for item in loop_rule_suggester.suggest_loop_role_rules(self.library)
        })

    def test_quarantined_loop_can_be_restored_and_rechecked(self):
        self._make_loops("Agogo", "", 20)
        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)
        loop_rule_suggester.store_loop_role_suggestions(suggestions, library_root=self.library)
        candidate = sorter_engine.LOOP_ROLE_CANDIDATES[0]
        selection = (candidate["token"], candidate["target"], candidate["library_root"])
        loop_rule_suggester.review_loop_role_suggestions((selection,), "rejected")
        loop_rule_suggester.store_loop_role_suggestions(suggestions, library_root=self.library)
        self.assertEqual("rejected", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])
        sorter_engine.restore_quarantined_suggestion("loop", *selection)
        self.assertEqual("stale", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])
        self.assertEqual({}, sorter_engine.LOOP_ROLE_HINTS)
        loop_rule_suggester.store_loop_role_suggestions(
            loop_rule_suggester.suggest_loop_role_rules(self.library), library_root=self.library
        )
        self.assertEqual("pending", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])

    def test_stopped_loop_can_be_restored_and_rechecked(self):
        self._make_loops("Agogo", "", 20)
        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)
        loop_rule_suggester.store_loop_role_suggestions(suggestions, library_root=self.library)
        candidate = sorter_engine.LOOP_ROLE_CANDIDATES[0]
        selection = (candidate["token"], candidate["target"], candidate["library_root"])
        loop_rule_suggester.review_loop_role_suggestions((selection,), "approved")
        loop_rule_suggester.remove_loop_role_hint(candidate["token"])
        self.assertEqual("removed", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])
        loop_rule_suggester.store_loop_role_suggestions(suggestions, library_root=self.library)
        self.assertEqual("removed", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])
        sorter_engine.restore_quarantined_suggestion("loop", *selection)
        self.assertEqual({}, sorter_engine.LOOP_ROLE_HINTS)
        loop_rule_suggester.store_loop_role_suggestions(
            loop_rule_suggester.suggest_loop_role_rules(self.library), library_root=self.library
        )
        self.assertEqual("pending", sorter_engine.LOOP_ROLE_CANDIDATES[0]["status"])

    def test_old_loop_suggestion_must_meet_current_agreement_before_approval(self):
        self._make_loops("Agogo", "", 20)
        self._make_loops("Agogo", "Vocal", 2)
        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library, min_share=0.90)
        loop_rule_suggester.store_loop_role_suggestions(suggestions, library_root=self.library)
        candidate = sorter_engine.LOOP_ROLE_CANDIDATES[0]
        selection = (candidate["token"], candidate["target"], candidate["library_root"])
        with self.assertRaisesRegex(ValueError, "no longer supported"):
            loop_rule_suggester.review_loop_role_suggestions((selection,), "approved")
        self.assertEqual({}, sorter_engine.LOOP_ROLE_HINTS)

    def test_scans_app_generated_no_key_info_loop_folders(self):
        sorter_engine.IGNORED_DIRECTORIES = ["No Key Info"]
        folder = os.path.join(
            self.library, "Samples", "Loops", "100-114 BPM", "No Key Info"
        )
        os.makedirs(folder)
        for index in range(20):
            Path(folder, f"Agogo Loop 100 BPM {index}.wav").write_bytes(b"test")

        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)
        layout = sorter_engine.recommend_loop_layout(self.library)

        agogo = next(item for item in suggestions if item["token"] == "agogo")
        self.assertEqual("Drums & Percussion", agogo["target"])
        self.assertEqual(20, layout["loops"])
        self.assertEqual(20, layout["role_taxonomy"]["total"])

    def test_keeps_ignoring_no_key_info_outside_generated_loop_folders(self):
        sorter_engine.IGNORED_DIRECTORIES = ["No Key Info"]
        folder = os.path.join(self.library, "Imported", "No Key Info")
        os.makedirs(folder)
        for index in range(20):
            Path(folder, f"Agogo Loop 100 BPM {index}.wav").write_bytes(b"test")

        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)

        self.assertNotIn("agogo", {item["token"] for item in suggestions})

    def test_loop_scans_ignore_folder_names_regardless_of_capitalization(self):
        sorter_engine.IGNORED_DIRECTORIES = ["No Key Info", "vendor"]
        folder = os.path.join(self.library, "Vendor")
        os.makedirs(folder)
        for index in range(20):
            Path(folder, f"Agogo Loop 100 BPM {index}.wav").write_bytes(b"test")
        self.assertNotIn("agogo", {
            item["token"] for item in loop_rule_suggester.suggest_loop_role_rules(self.library)
        })
        self.assertEqual(0, sorter_engine.recommend_loop_layout(self.library)["loops"])

    def test_cancelled_scan_does_not_return_partial_suggestions(self):
        self._make_loops("Agogo", "", 20)

        with self.assertRaisesRegex(ValueError, "saved suggestions were not changed"):
            loop_rule_suggester.suggest_loop_role_rules(
                self.library, should_cancel=lambda: True
            )

    def test_approval_rechecks_support_and_leaves_profile_unchanged_on_failure(self):
        paths = self._make_loops("Agogo", "", 20)
        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)
        loop_rule_suggester.store_loop_role_suggestions(
            suggestions, library_root=self.library
        )
        candidate = sorter_engine.LOOP_ROLE_CANDIDATES[0]
        before = Path(sorter_engine.CONFIG_FILE).read_bytes()
        for path in paths[1:]:
            os.unlink(path)

        with self.assertRaisesRegex(ValueError, "no longer supported"):
            loop_rule_suggester.review_loop_role_suggestions(
                ((candidate["token"], candidate["target"], candidate["library_root"]),),
                "approved",
            )

        self.assertEqual(before, Path(sorter_engine.CONFIG_FILE).read_bytes())
        self.assertEqual({}, sorter_engine.LOOP_ROLE_HINTS)

    def test_suggestions_are_not_duplicated_when_refreshed(self):
        self._make_loops("Agogo", "", 20)
        suggestions = loop_rule_suggester.suggest_loop_role_rules(self.library)

        self.assertEqual(
            1,
            loop_rule_suggester.store_loop_role_suggestions(
                suggestions, library_root=self.library
            ),
        )
        self.assertEqual(
            0,
            loop_rule_suggester.store_loop_role_suggestions(
                suggestions, library_root=self.library
            ),
        )
        saved = json.loads(Path(sorter_engine.CONFIG_FILE).read_text(encoding="utf-8"))
        self.assertEqual(1, len(saved["LOOP_ROLE_CANDIDATES"]))
        self.assertEqual("pending", saved["LOOP_ROLE_CANDIDATES"][0]["status"])
