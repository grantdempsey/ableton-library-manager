import gc
import hashlib
import io
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest import mock

import gui_theme
import library_jobs
import live_catalog
import sorter_engine
import ableton_tags
import sound_match
import audio_categories
import sample_types

try:
    import numpy as np
except ImportError:  # pragma: no cover - numpy ships with the app
    np = None


FOLDERS = {"Kicks": 0, "Snares": 1, "Hi-Hats": 2}


class ListeningRefreshTests(unittest.TestCase):
    def test_library_lease_contention_retries_without_losing_event(self):
        import sound_match_dialog as dialogs

        window, owner = mock.Mock(), mock.Mock()
        window._root.return_value = owner
        window.after.return_value = "timer"
        monitor = dialogs._LibraryChangeMonitor(window, lambda: ("sound.wav",), lambda: False, mock.Mock())
        lease, thread = mock.Mock(), mock.Mock()
        thread.is_alive.return_value = False
        with mock.patch.object(dialogs.gui_theme, "claim_library_job", side_effect=[None, lease]), \
                mock.patch.object(dialogs.gui_theme, "start_background_job",
                                  side_effect=lambda _window, work, **_kw: (work(), thread)[1]), \
                mock.patch.object(dialogs, "_review_file_identity", return_value=(1, 2, 3, 4, 5)):
            monitor.changed()
            monitor.poll()
            self.assertTrue(monitor.pending)
            monitor.poll()
            monitor.poll()
        monitor.apply.assert_called_once()
        lease.release.assert_called_once()

    def test_destroy_releases_reconciliation_lease_after_worker_finishes(self):
        import sound_match_dialog as dialogs

        window, owner = mock.Mock(), mock.Mock()
        window._root.return_value = owner
        owner.bind.return_value = "subscription"
        window.after.return_value = "timer"
        started, release = threading.Event(), threading.Event()
        monitor = dialogs._LibraryChangeMonitor(window, lambda: ("sound.wav",), lambda: False, mock.Mock())
        lease = mock.Mock()

        def identity(_path):
            started.set()
            release.wait(5)
            return (1, 2, 3, 4, 5)

        def start(_window, work, **_kwargs):
            thread = threading.Thread(target=work)
            thread.start()
            return thread

        with mock.patch.object(dialogs.gui_theme, "claim_library_job", return_value=lease), \
                mock.patch.object(dialogs.gui_theme, "start_background_job", side_effect=start), \
                mock.patch.object(dialogs, "_review_file_identity", side_effect=identity):
            monitor.changed()
            monitor.poll()
            try:
                self.assertTrue(started.wait(5))
                monitor.destroy(SimpleNamespace(widget=window))
                lease.release.assert_not_called()
            finally:
                release.set()
                monitor.thread.join(5)
        self.assertFalse(monitor.thread.is_alive())
        lease.release.assert_called_once()

    def test_library_events_defer_coalesce_and_keep_unverifiable_paths(self):
        import sound_match_dialog as dialogs

        window, owner = mock.Mock(), mock.Mock()
        window._root.return_value = owner
        owner.bind.return_value = "subscription"
        window.after.return_value = "timer"
        window.winfo_exists.return_value = True
        root = os.path.abspath("library")
        paths = [os.path.join(root, name) for name in ("gone.wav", "protected.wav", "present.wav")]
        busy = [True]
        apply = mock.Mock()
        monitor = dialogs._LibraryChangeMonitor(window, lambda: paths, lambda: busy[0],
                                                apply, library_root=root)
        lease = mock.Mock()
        thread = mock.Mock()
        thread.is_alive.return_value = False

        def identity(path):
            if path == paths[0]:
                raise FileNotFoundError(path)
            if path == paths[1]:
                raise PermissionError(path)
            return (1, 2, 3, 4, 5)

        with mock.patch.object(dialogs.gui_theme, "claim_library_job", return_value=lease), \
                mock.patch.object(dialogs.gui_theme, "start_background_job",
                                  side_effect=lambda _window, work, **_kw: (work(), thread)[1]), \
                mock.patch.object(dialogs.os, "stat", return_value=SimpleNamespace(st_mode=0o040000)), \
                mock.patch.object(dialogs, "_review_file_identity", side_effect=identity):
            monitor.changed()
            monitor.poll()
            apply.assert_not_called()
            busy[0] = False
            monitor.poll()
            monitor.changed()
            monitor.poll()
            apply.assert_not_called()
            monitor.poll()
        states = apply.call_args.args[0]
        self.assertEqual("missing", states[paths[0]][0])
        self.assertEqual("unknown", states[paths[1]][0])
        self.assertEqual("present", states[paths[2]][0])
        self.assertEqual(2, lease.release.call_count)
        monitor.destroy(SimpleNamespace(widget=window))
        owner.unbind.assert_called_once_with("<<LibraryChanged>>", "subscription")

    def test_completed_rows_coalesce_count_refreshes(self):
        import sound_match_dialog as dialogs

        window = mock.Mock()
        window._move_refresh_pending = False
        window._completed_changes = []
        window._moving_rows = {"a.wav": "a", "b.wav": "b"}
        window.paths = {"a": "a.wav", "b": "b.wav"}
        window.items = {"a": {}, "b": {}}
        dialogs.ListeningWindow.handle(window, "move_completed", ("a.wav", "new-a.wav"))
        dialogs.ListeningWindow.handle(window, "move_completed", ("b.wav", "new-b.wav"))
        self.assertEqual({}, window.paths)
        window.after_idle.assert_called_once_with(window._refresh_completed_rows)
        dialogs.ListeningWindow._refresh_completed_rows(window)
        window.review_filters.apply.assert_called_once()

    def test_worker_failure_notifies_completed_moves_and_retains_problem_rows(self):
        import sound_match_dialog as dialogs

        window = mock.Mock()
        window._moving = True
        window._completed_changes = [("done.wav", "moved.wav"), ("tagged.wav", "tagged.wav")]
        window.on_moved = mock.Mock()
        window.tree.selection.return_value = ("failed",)
        with mock.patch.object(dialogs, "fingerprint_automatically") as fingerprint, \
                mock.patch.object(dialogs.messagebox, "showerror"):
            dialogs.ListeningWindow.handle(window, "failed", OSError("interrupted"))
        window.browser.winfo_toplevel.return_value.event_generate.assert_called_once_with(
            "<<LibraryChanged>>", when="tail",
        )
        window.on_moved.assert_called_once_with(("done.wav",))
        fingerprint.assert_called_once()
        window.review_filters.apply.assert_called_once()
        window.tree.delete.assert_not_called()
        self.assertIn("check History / Recovery", window.status.set.call_args.args[0])

    def test_cancelled_type_review_preserves_previous_results(self):
        import sound_match_dialog as dialogs

        window = mock.Mock()
        window.items = {"old": {"path": "old.wav"}}
        dialogs.ListeningWindow.show_review(window, {"cancelled": True, "items": []})
        self.assertIn("old", window.items)
        window.tree.delete.assert_not_called()
        self.assertIn("Previous suggestions remain", window.status.set.call_args.args[0])


def fake_vectors():
    generator = np.random.default_rng(7)
    return {name: generator.normal(size=sound_match.DIMENSIONS) for name in ("kick", "snare", "hat")}


class FakeListener:
    """Fingerprints from the word before '_' in the filename, so tests control how things sound."""
    calls = []

    def __init__(self):
        self.bases = fake_vectors()
        self.generator = np.random.default_rng(11)

    def fingerprint(self, path):
        FakeListener.calls.append(path)
        name = os.path.basename(path)
        if name.startswith("broken"):
            raise ValueError("unreadable")
        vector = self.bases[name.split("_")[0]] + self.generator.normal(scale=0.35, size=sound_match.DIMENSIONS)
        vector = vector.astype(np.float32)
        return vector / np.linalg.norm(vector)


class SoundMatchFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "Library")
        for target, attribute, value in (
            (sorter_engine, "ASSET_INDEX_FILE", os.path.join(self.temp.name, "data", "assets.db")),
            (sorter_engine, "CONFIG_FILE", os.path.join(self.temp.name, "data", "config.json")),
            (gui_theme, "USER_LIBRARY_PATH", self.root),
            (sound_match, "MIN_EXAMPLES", 5),
            (sound_match, "_cache", None),
            (sound_match, "_fingerprinted", {}),
            (library_jobs, "coordinator", library_jobs.LibraryJobCoordinator(
                os.path.join(self.temp.name, "library_jobs.lock"))),
        ):
            patcher = mock.patch.object(target, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        os.makedirs(os.path.dirname(sorter_engine.ASSET_INDEX_FILE))
        FakeListener.calls = []
        bases = fake_vectors()
        matrix = np.array([bases[word] / np.linalg.norm(bases[word])
                           for word in ("kick", "snare", "hat")], dtype=np.float32)
        references = {
            sound_match.ONE_SHOT: (["Kicks", "Snares", "Hi-Hats"], matrix),
            sound_match.LOOP: (["Drums & Percussion", "Bass & Low End", "Vocals"], matrix),
        }
        reference_hash = hashlib.sha256(audio_categories.reference_path().read_bytes()).hexdigest()
        patcher = mock.patch.object(audio_categories, "load_references", return_value=(references, reference_hash))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.paths = {}
        for folder, word in (("Kicks", "kick"), ("Snares", "snare"), ("Hi-Hats", "hat")):
            for number in range(8):
                self.add(folder, f"{word}_{number}.wav")
        self.misfiled = self.add("Hi-Hats", "kick_lost.wav")
        self.unsorted = self.add("Other One-Shots", "snare_loose.wav")
        self.broken = self.add("Kicks", "broken_file.wav")

    def add(self, folder, name):
        directory = os.path.join(self.root, "Samples", "One-Shots", folder)
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "wb") as handle:
            handle.write(name.encode())
        sorter_engine.index_asset(path, directory, "test", 1.0, [])
        self.paths[name] = path
        return path

    def listen(self, **options):
        return sound_match.listen(self.root, listener_factory=FakeListener, **options)

    def _forget(self, path):
        connection = sorter_engine._asset_index_connection()
        try:
            connection.execute("DELETE FROM assets WHERE path = ?", (path,))
            connection.commit()
        finally:
            connection.close()


@unittest.skipIf(np is None, "numpy is required for listening")
class SoundMatchTests(SoundMatchFixture):
    def test_serum_resources_are_not_listened_to_or_used_from_legacy_fingerprints(self):
        protected = self.add(os.path.join("Serum 2 Presets", "Samples"), "kick_serum.wav")
        self.assertNotIn(protected, sound_match.indexed_sounds(self.root))
        self.listen()
        self.assertNotIn(protected, FakeListener.calls)
        connection = sound_match._connect()
        try:
            info = os.stat(protected)
            with connection:
                connection.execute(
                    "INSERT INTO fingerprints (path, size, mtime_ns, vector) "
                    "SELECT ?, ?, ?, vector FROM fingerprints LIMIT 1",
                    (protected, info.st_size, info.st_mtime_ns),
                )
        finally:
            connection.close()
        sound_match._cache = None
        paths, _matrix = sound_match._fingerprints(self.root)
        self.assertNotIn(protected, paths)
        self.assertIn(self.misfiled, paths)

    def test_duplicate_folder_hint_prefers_category_match_without_new_audio_analysis(self):
        first = self.add("Bass", "kick_duplicate.wav")
        second = self.add("808 Sub Bass", "kick_duplicate.wav")
        self.listen()
        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector",
                               return_value={"label": "Bass"}), \
                mock.patch.object(sound_match, "Listener") as listener:
            hints = sound_match.duplicate_folder_hints(
                [[{"path": first}, {"path": second}]], self.root,
            )
        listener.assert_not_called()
        self.assertEqual("Likely better folder", hints[first]["label"])
        self.assertEqual("Other folder", hints[second]["label"])
        self.assertIn("Saved audio comparison favors Bass", hints[first]["detail"])

    def test_duplicate_folder_hint_uses_live_tags_without_requiring_fingerprints(self):
        first = self.add("Bass", "bass_duplicate.wav")
        second = self.add("808 Sub Bass", "bass_duplicate.wav")
        sorter_engine.ableton_tags.prepare_edit([first, second], "Sounds|Bass").commit()
        with mock.patch.object(audio_categories, "CategoryPlanner") as planner:
            hints = sound_match.duplicate_folder_hints(
                [[{"path": first}, {"path": second}]], self.root,
            )
        planner.assert_not_called()
        self.assertEqual("Likely better folder", hints[first]["label"])
        self.assertIn("Live tags point to Bass", hints[first]["detail"])

    def test_duplicate_folder_hints_do_not_choose_when_both_neither_or_different_categories_fit(self):
        for folders, labels, expected in (
            (("Bass", "Bass"), ("Bass", "Bass"), ("Both folders fit", "Both folders fit")),
            (("Kicks", "Snares"), ("Bass", "Bass"), ("Neither folder fits", "Neither folder fits")),
            (("Bass", "808 Sub Bass"), ("Bass", "808 Sub Bass"), ("Folder fits", "Folder fits")),
        ):
            with self.subTest(folders=folders, labels=labels):
                paths = [
                    self.add(folder, f"kick_duplicate_{index}.wav")
                    for index, folder in enumerate(folders)
                ]
                self.listen()
                with mock.patch.object(
                    audio_categories.CategoryPlanner, "classify_vector",
                    side_effect=[{"label": label} for label in labels],
                ):
                    hints = sound_match.duplicate_folder_hints(
                        [[{"path": path} for path in paths]], self.root,
                    )
                self.assertEqual(expected, tuple(hints[path]["label"] for path in paths))
                self.assertTrue(all(item["label"] != "Likely better folder" for item in hints.values()))

    def test_duplicate_folder_hints_hold_uncertain_missing_and_changed_evidence(self):
        first = self.add("Bass", "kick_duplicate.wav")
        second = self.add("808 Sub Bass", "kick_duplicate.wav")
        self.listen()
        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector",
                               side_effect=[{"label": "Bass"}, {"label": None}]):
            hints = sound_match.duplicate_folder_hints(
                [[{"path": first}, {"path": second}]], self.root,
            )
        self.assertEqual("Folder fits", hints[first]["label"])
        self.assertEqual("Not enough evidence", hints[second]["label"])
        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector",
                               return_value={"label": "Bass"}):
            info = os.stat(second)
            hints = sound_match.duplicate_folder_hints(
                [[{"path": first}, {"path": second, "size": info.st_size,
                                    "modified_ns": info.st_mtime_ns + 1}]], self.root,
            )
        self.assertEqual("Cannot check", hints[second]["label"])
        self.assertNotEqual("Likely better folder", hints[first]["label"])
        fresh = self.add("808 Sub Bass", "unfingerprinted.wav")
        hints = sound_match.duplicate_folder_hints([[{"path": fresh}]], self.root)
        self.assertEqual("Not enough evidence", hints[fresh]["label"])
        with mock.patch.object(audio_categories, "CategoryPlanner",
                               side_effect=ImportError("audio comparison package unavailable")):
            hints = sound_match.duplicate_folder_hints([[{"path": first}]], self.root)
        self.assertEqual("Cannot check", hints[first]["label"])
        self.assertIn("unavailable", hints[first]["detail"])

    def test_stopping_duplicate_folder_check_retains_completed_group_progress(self):
        paths = [self.add(folder, f"bass_duplicate_{index}.wav")
                 for index, folder in enumerate(("Bass", "808 Sub Bass", "Kicks", "Snares"))]
        sorter_engine.ableton_tags.prepare_edit(paths, "Sounds|Bass").commit()
        cancel = threading.Event()
        completed = []

        def progress(_done, _total, _phase, hints):
            if hints:
                completed.append(hints)
                cancel.set()

        with self.assertRaises(sound_match.Cancelled):
            sound_match.duplicate_folder_hints(
                [[{"path": path} for path in paths[:2]], [{"path": path} for path in paths[2:]]],
                self.root, cancel=cancel.is_set, progress=progress,
            )
        self.assertEqual(1, len(completed))
        self.assertEqual(set(paths[:2]), set(completed[0]))

    def test_duplicate_folder_hints_hold_conflicting_types_and_custom_folders(self):
        conflicted = self.add("Bass", "bass_conflict.wav")
        custom = self.add("My sounds", "bass_conflict.wav")
        assignments = {
            os.path.normcase(conflicted): ("Sounds|Bass", "Type|Loop", "Type|One Shot"),
            os.path.normcase(custom): ("Sounds|Bass",),
        }
        with mock.patch.object(sorter_engine.ableton_tags, "read_sample_assignments",
                               return_value=assignments):
            hints = sound_match.duplicate_folder_hints(
                [[{"path": conflicted}, {"path": custom}]], self.root,
            )
        self.assertEqual("Cannot check", hints[conflicted]["label"])
        self.assertIn("Conflicting", hints[conflicted]["detail"])
        self.assertEqual("Custom or review folder", hints[custom]["label"])

    def test_review_groups_exclude_stale_audio_and_do_not_chain(self):
        self.listen()
        paths = [self.paths[f"kick_{number}.wav"] for number in range(4)]
        connection = sound_match._connect()
        try:
            with connection:
                for path, angle in zip(paths, (0.0, 0.15, 0.30, 0.0)):
                    vector = np.zeros(sound_match.DIMENSIONS, dtype=np.float32)
                    vector[:2] = (np.cos(angle), np.sin(angle))
                    connection.execute("UPDATE fingerprints SET vector = ? WHERE path = ?",
                                       (vector.tobytes(), path))
        finally:
            connection.close()
        with open(paths[-1], "ab") as handle:
            handle.write(b"changed")
        self.assertEqual([paths[:2]], sound_match.review_sound_groups(paths, self.root))
        scored = sound_match.review_sound_groups(paths, self.root, include_scores=True)
        self.assertEqual(paths[:2], scored[0]["paths"])
        self.assertIsNone(scored[0]["scores"][0])
        self.assertAlmostEqual(float(np.cos(0.15)), scored[0]["scores"][1], places=6)
        with self.assertRaises(sound_match.Cancelled):
            sound_match.review_sound_groups(paths, self.root, cancel=lambda: True)

    def test_listening_resumes_skips_unchanged_and_forgets_removed_sounds(self):
        stopped = self.listen(cancel=lambda: len(FakeListener.calls) >= 5)
        self.assertTrue(stopped["stopped"])
        self.assertEqual(5, stopped["listened"])
        result = self.listen()
        self.assertEqual(stopped["total"] - 5, result["new"])
        self.assertEqual(1, result["unreadable"])
        self.assertFalse(result["stopped"])
        FakeListener.calls = []
        again = self.listen()
        self.assertEqual([], FakeListener.calls)
        self.assertEqual(again["total"], again["already"])
        self.assertEqual((again["total"], again["total"]), sound_match.listening_counts(self.root))
        broken = next(path for path in self.paths.values() if os.path.basename(path) == "broken_file.wav")
        stat = os.stat(broken)
        os.utime(broken, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        self.listen()
        self.assertEqual(["broken_file.wav"], [os.path.basename(path) for path in FakeListener.calls])
        os.remove(self.paths["snare_0.wav"])
        self._forget(self.paths["snare_0.wav"])
        self.listen()
        paths, _matrix = sound_match._fingerprints(self.root)
        self.assertNotIn(self.paths["snare_0.wav"], paths)
        self.assertIn(self.paths["snare_1.wav"], paths)

    def test_sounds_that_vanished_are_not_counted_as_already_listened(self):
        self.listen()
        os.remove(self.paths["snare_0.wav"])
        result = self.listen()
        self.assertEqual(1, result["unreadable"])
        self.assertEqual(result["total"] - 1, result["already"])

    def test_parallel_listening_keeps_progress_in_order_and_resumes_after_stop(self):
        lock = threading.Lock()

        class ParallelListener(FakeListener):
            workers = 3

            def fingerprint(self, path):
                with lock:
                    return super().fingerprint(path)

        seen = []
        stopped = sound_match.listen(
            self.root, listener_factory=ParallelListener,
            cancel=lambda: len(FakeListener.calls) >= 5,
            progress=lambda done, total, info: seen.append((done, total)),
        )
        self.assertTrue(stopped["stopped"])
        saved = len(sound_match._fingerprints(self.root)[0])
        self.assertEqual(stopped["listened"], saved)
        self.assertLess(saved, stopped["total"])
        self.assertEqual(list(range(len(seen))), [done for done, _total in seen])
        result = sound_match.listen(self.root, listener_factory=ParallelListener)
        self.assertFalse(result["stopped"])
        self.assertEqual(stopped["total"] - stopped["listened"] - stopped["unreadable"], result["new"])
        self.assertEqual((result["total"], result["total"]), sound_match.listening_counts(self.root))

    def test_review_flags_only_confident_mismatches_and_learns_from_live_tags(self):
        self.listen()
        summary = sound_match.review(self.root)
        self.assertEqual(6, summary["folders"])
        flagged = {item["path"]: item for item in summary["items"]}
        self.assertEqual({self.misfiled, self.unsorted}, set(flagged))
        self.assertEqual(("Hi-Hats", "Kicks", "Drums|Kick"), (
            flagged[self.misfiled]["label"], flagged[self.misfiled]["sounds_like"],
            flagged[self.misfiled]["live_tag"]))
        self.assertIsNone(flagged[self.unsorted]["label"])
        self.assertEqual("Snares", flagged[self.unsorted]["sounds_like"])

        # Your own Live tag says it's a kick, so it is no longer a disagreement.
        ableton_tags.prepare_edit([self.misfiled], "Drums|Kick").commit()
        flagged = {item["path"] for item in sound_match.review(self.root)["items"]}
        self.assertEqual({self.unsorted}, flagged)
        self.assertTrue(os.path.isfile(self.misfiled), "Accepting a type tag does not move the sound")
        self.assertEqual("Hi-Hats", sound_match.folder_label(self.misfiled, self.root))

    def test_review_excludes_missing_and_changed_fingerprints_even_when_cached(self):
        self.listen()
        self.assertEqual(2, len(sound_match.review(self.root)["items"]))
        os.remove(self.misfiled)
        with open(self.unsorted, "ab") as handle:
            handle.write(b"changed")
        os.remove(self.paths["kick_0.wav"])
        summary = sound_match.review(self.root)
        self.assertEqual(3, summary["outdated"])
        self.assertEqual([], summary["items"])
        self.assertEqual(23, summary["listened"])
        self.assertEqual(6, summary["examples"])

    def test_unresolved_review_includes_legacy_new_and_uncertain_samples_not_filed_mismatches(self):
        tagged = self.add("Needs review", "kick_tagged.wav")
        unclear = self.add("Needs review", "hat_unclear.wav")
        ableton_tags.prepare_edit([tagged], "Drums|Kick").commit()
        self.listen()
        info = os.stat(unclear)
        connection = sound_match._connect()
        try:
            with connection:
                connection.execute("INSERT OR REPLACE INTO fingerprints VALUES (?, ?, ?, ?)",
                                   (unclear, info.st_size, info.st_mtime_ns,
                                    np.eye(1, sound_match.DIMENSIONS, dtype=np.float32)[0].tobytes()))
        finally:
            connection.close()
        summary = sound_match.review(self.root, review_only=True)
        items = {item["path"]: item for item in summary["items"]}
        self.assertEqual({self.unsorted, tagged, unclear}, set(items))
        self.assertEqual(3, summary["listened"])
        self.assertEqual(0, summary["outdated"], "Out-of-scope sounds are not stale fingerprints")
        self.assertEqual("Kicks", items[tagged]["sounds_like"], "Filed folder still needs correction after tagging")
        self.assertIsNotNone(items[unclear]["sounds_like"])
        self.assertTrue(items[unclear]["tentative"])
        plan = sound_match.plan_suggested_moves([items[unclear], items[self.unsorted]], self.root)
        self.assertEqual({unclear, self.unsorted}, {item["source"] for item in plan["items"]})
        self.assertTrue(next(item for item in plan["items"] if item["source"] == unclear)["tentative"])
        self.assertTrue(os.path.isfile(unclear), "Preparing a guess never moves the source")
        self.assertIn(self.misfiled, {item["path"] for item in sound_match.review(self.root)["items"]})

    def test_default_category_review_includes_uncertain_placements_omitted_from_clutter(self):
        uncertain = self.add("Sound Fx", "snare_uncertain.wav")
        unclassified = self.add("Vocals", "kick_unclassified.wav")
        threshold = self.add("Sound Fx", "hat_threshold.wav")
        for path, reason, confidence in (
            (uncertain, "old_routing", 0.49),
            (unclassified, "", 0.9),
            (threshold, "old_routing", 0.5),
        ):
            sorter_engine.index_asset(path, os.path.dirname(path), reason, confidence, [])
        self.listen()
        with mock.patch.object(sorter_engine, "_inspect_audio_clutter", return_value=[]):
            report = sorter_engine.analyze_bloat_candidates(
                self.root, scan_audio=False, scan_duplicates=False,
                folder_average_size_bytes=None, long_audio_threshold_seconds=None,
                review_scope="clutter",
            )
        flagged = {item["path"] for item in report["review_candidates"]}
        self.assertNotIn(uncertain, flagged)
        self.assertNotIn(unclassified, flagged)
        self.assertNotIn(threshold, flagged)
        summary = sound_match.review(self.root, review_only=True)
        self.assertEqual({self.unsorted, uncertain, unclassified},
                         {item["path"] for item in summary["items"]})
        self.assertNotIn(self.misfiled, {item["path"] for item in summary["items"]})
        self.assertTrue(os.path.isfile(uncertain), "Review must not move a flagged sound")

    def test_selected_category_review_keeps_only_requested_sounds_even_in_filed_folders(self):
        self.listen()
        summary = sound_match.review(self.root, review_only=True, paths=(self.misfiled,))
        self.assertEqual([self.misfiled], [item["path"] for item in summary["items"]])
        self.assertEqual(1, summary["listened"])
        self.assertEqual(0, summary["outdated"])

    def test_category_review_omits_current_folder_matches_but_keeps_unresolved_tagged_sounds(self):
        matched = self.paths["kick_0.wav"]
        sorter_engine.index_asset(matched, os.path.dirname(matched), "old_routing", 0.49, [])
        tagged = self.add("Needs review", "kick_tagged.wav")
        ableton_tags.prepare_edit([tagged], "Drums|Kick").commit()
        self.listen()
        for paths in (None, (matched, tagged, self.misfiled)):
            with self.subTest(paths=paths):
                summary = sound_match.review(self.root, review_only=True, paths=paths)
                found = {item["path"] for item in summary["items"]}
                self.assertNotIn(matched, found)
                self.assertIn(tagged, found, "A matching tag must not hide an unresolved folder")
                if paths is not None:
                    self.assertIn(self.misfiled, found)

        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector", return_value={
            "label": None, "similarity": 0.2, "suggested": "Kicks",
            "review_suggested": "Kicks",
        }):
            summary = sound_match.review(self.root, review_only=True, paths=(matched, tagged))
        self.assertEqual([tagged], [item["path"] for item in summary["items"]],
                         "Tentative guesses must also omit already-matching folders")
        self.assertTrue(os.path.isfile(matched), "Filtering never changes the sound or its routing record")
        self.assertEqual(0.49, sorter_engine.get_indexed_asset(matched)["confidence"])

    def test_category_review_compares_the_folder_not_a_conflicting_live_tag(self):
        matched = self.paths["kick_0.wav"]
        ableton_tags.prepare_edit([matched], "Drums|Snare").commit()
        self.listen()
        summary = sound_match.review(self.root, review_only=True, paths=(matched, self.misfiled))
        self.assertEqual([self.misfiled], [item["path"] for item in summary["items"]])
        whole = sound_match.review(self.root)
        self.assertEqual({self.misfiled, self.unsorted}, {item["path"] for item in whole["items"]},
                         "Whole-library review must not offer a move back to the current folder")

    def test_review_reports_access_errors_instead_of_hiding_sounds(self):
        self.listen()
        stat_file = os.stat
        def guarded_stat(path, *args, **kwargs):
            if os.fspath(path) == self.misfiled:
                raise PermissionError("sound is inaccessible")
            return stat_file(path, *args, **kwargs)
        with mock.patch.object(sound_match.os, "stat", side_effect=guarded_stat):
            with self.assertRaisesRegex(PermissionError, "sound is inaccessible"):
                sound_match.review(self.root)

    def test_comparisons_report_invalid_live_metadata_instead_of_guessing_labels(self):
        self.listen()
        folder = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "Ableton Folder Info")
        os.makedirs(folder)
        sidecar = os.path.join(folder, "broken.xmp")
        with open(sidecar, "w", encoding="utf-8") as handle:
            handle.write("<invalid")
        groups = {"kick": ("Kicks", [self.paths["kick_0.wav"]])}
        for operation in (
            lambda: sound_match.review(self.root),
            lambda: sound_match.sound_check(groups, self.root),
            lambda: sound_match.sounds_like([self.paths["kick_0.wav"]], self.root),
        ):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(ValueError, "Could not read Live tags") as caught:
                    operation()
                self.assertIn(sidecar, str(caught.exception))

    def test_suggested_move_adds_live_tag_and_undo_preserves_sound(self):
        self.listen()
        self.assertTrue(sound_match.is_fingerprinted(self.misfiled))
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual("Drums|Kick", plan["items"][0]["live_tag"])
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = result["moved"][0]["destination"]
        self.assertFalse(os.path.exists(self.misfiled))
        self.assertIn("Drums|Kick", ableton_tags.sample_tags(destination))
        self.assertTrue(sound_match.is_fingerprinted(destination))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([], FakeListener.calls)
        self.assertEqual([], sorter_engine.undo_move_log(result["log_path"])["errors"])
        self.assertTrue(os.path.isfile(self.misfiled))
        self.assertIn("Drums|Kick", ableton_tags.sample_tags(self.misfiled))
        self.assertTrue(sound_match.is_fingerprinted(self.misfiled))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([], FakeListener.calls)

    def test_verified_copy_keeps_both_fingerprints_without_reanalysis(self):
        self.listen()
        source = self.paths["kick_0.wav"]
        destination = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "copy.wav")
        application = sorter_engine._transfer_application("test", 1.0, [])
        ableton_tags.transfer_sample(
            source, destination, copy=True, application=application,
            reconcile=sorter_engine._reconcile_transfer_application,
        )
        self.assertTrue(sound_match.is_fingerprinted(source))
        self.assertTrue(sound_match.is_fingerprinted(destination))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([], FakeListener.calls)

    def test_changed_audio_is_not_given_its_old_fingerprint_on_move(self):
        self.listen()
        source = self.paths["kick_0.wav"]
        with open(source, "ab") as handle:
            handle.write(b"changed")
        destination = os.path.join(self.root, "Samples", "One-Shots", "Snares", "kick_0.wav")
        result = sorter_engine.repair_nested_folder_files([{"source": source, "destination": destination}])
        self.assertEqual([], result["errors"])
        self.assertFalse(sound_match.is_fingerprinted(destination))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([destination], FakeListener.calls)

    def test_move_remembers_unreadable_audio_without_retrying_it(self):
        self.listen()
        destination = os.path.join(self.root, "Samples", "One-Shots", "Snares", "broken_file.wav")
        result = sorter_engine.repair_nested_folder_files([{"source": self.broken, "destination": destination}])
        self.assertEqual([], result["errors"])
        FakeListener.calls = []
        self.listen()
        self.assertEqual([], FakeListener.calls)
        self.assertFalse(sound_match.is_fingerprinted(destination))

    def test_destination_changed_after_transfer_is_not_given_old_fingerprint(self):
        self.listen()
        source = self.paths["kick_0.wav"]
        destination = os.path.join(self.root, "Samples", "One-Shots", "Snares", "kick_0.wav")
        reconcile = sound_match.reconcile_transfer
        def change_destination(journal, **kwargs):
            with open(destination, "ab") as handle:
                handle.write(b"changed")
            return reconcile(journal, **kwargs)
        with mock.patch.object(sound_match, "reconcile_transfer", side_effect=change_destination):
            result = sorter_engine.repair_nested_folder_files([{"source": source, "destination": destination}])
        self.assertTrue(result["errors"])
        self.assertEqual(1, len(ableton_tags.find_transfer_recovery(self.root)))
        self.assertFalse(sound_match.is_fingerprinted(destination))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([destination], FakeListener.calls)

    def test_bulk_import_moves_reuse_fingerprints_and_database_connection(self):
        self.listen()
        other_root = os.path.join(self.temp.name, "Incoming")
        folder = os.path.join(other_root, "Samples", "One-Shots", "Other One-Shots")
        os.makedirs(folder)
        sources = []
        for name in ("kick_import_one.wav", "kick_import_two.wav"):
            path = os.path.join(folder, name)
            with open(path, "wb") as handle:
                handle.write(name.encode())
            sorter_engine.index_asset(path, folder, "test", 1.0, [])
            sources.append(path)
        sound_match.listen(other_root, listener_factory=FakeListener)
        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            folder, self.root, SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _message: None, lambda *_args: done.set(), copy_mode=False,
            smart_learning_enabled=False,
        )
        with mock.patch.object(sorter_engine, "DRUM_KEYWORDS", {r"kick": "Kicks"}), \
                mock.patch.object(sound_match, "_connect", wraps=sound_match._connect) as connect:
            worker.start_parallel_sort()
            self.assertTrue(done.wait(30))
            worker.worker_thread.join(30)
            self.assertFalse(worker.worker_thread.is_alive())
        self.assertEqual([], worker.operation_errors)
        self.assertEqual(set(sources), worker._completed_plan_sources)
        self.assertEqual(1, sum(call.kwargs.get("check_same_thread") is False
                                for call in connect.call_args_list))
        destinations = [os.path.join(self.root, "Samples", "One-Shots", "Kicks", os.path.basename(path))
                        for path in sources]
        self.assertTrue(all(sound_match.is_fingerprinted(path) for path in destinations))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([], FakeListener.calls)

    def test_fingerprint_reconciliation_failure_retains_transfer_for_recovery(self):
        self.listen()
        source = self.paths["kick_0.wav"]
        destination = os.path.join(self.root, "Samples", "One-Shots", "Snares", "kick_0.wav")
        with mock.patch.object(sound_match, "reconcile_transfer", side_effect=sqlite3.OperationalError("locked")):
            result = sorter_engine.repair_nested_folder_files([{"source": source, "destination": destination}])
        self.assertTrue(result["errors"])
        journals = ableton_tags.find_transfer_recovery(self.root)
        self.assertEqual(1, len(journals))
        self.assertEqual({"recovered": 1, "errors": []}, sorter_engine.recover_library_transfers(journals))
        self.assertTrue(sound_match.is_fingerprinted(destination))
        FakeListener.calls = []
        self.listen()
        self.assertEqual([], FakeListener.calls)

    def test_suggested_moves_apply_multiple_reviewed_sounds_and_tags(self):
        self.listen()
        items = sound_match.review(self.root)["items"]
        self.assertEqual(2, len(items))
        plan = sound_match.plan_suggested_moves(items, self.root)
        self.assertEqual(2, len(plan["items"]))
        self.assertEqual([], plan["skipped"])
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertFalse(result["interrupted"])
        self.assertEqual(2, len(result["moved"]))
        for item, moved in zip(plan["items"], result["moved"]):
            self.assertFalse(os.path.exists(item["source"]))
            self.assertIn(item["live_tag"], ableton_tags.sample_tags(moved["destination"]))
        undo = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual([], undo["errors"])
        self.assertEqual(2, undo["restored"])

    def test_multiple_destination_sidecars_receive_new_records_and_preserve_existing_tags(self):
        self.listen()
        ableton_tags.prepare_edit([self.paths["kick_0.wav"]], "Drums|Kick").commit()
        info = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "Ableton Folder Info")
        original = next(os.path.join(info, name) for name in os.listdir(info) if name.endswith(".xmp"))
        shutil.copyfile(original, os.path.join(info, "another.xmp"))
        plan = sound_match.plan_suggested_moves(sound_match.review(self.root)["items"], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(2, len(plan["items"]))
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertEqual(2, len(result["moved"]))
        self.assertFalse(os.path.isfile(self.misfiled))
        self.assertEqual(["Drums|Kick"], ableton_tags.sample_tags(self.paths["kick_0.wav"]))
        for path in (original, os.path.join(info, "another.xmp")):
            documents = ableton_tags._documents(self.paths["kick_0.wav"])
            matches = ableton_tags._index_document_items({Path(path): documents[Path(path)]})
            moved = next(item["destination"] for item in result["moved"]
                         if item["source"] == self.misfiled)
            self.assertEqual(["Drums|Kick"], ableton_tags._metadata_from_items(
                matches[os.path.normcase(moved)])[0])

    def test_new_destination_sidecar_before_transfer_receives_the_same_decision(self):
        self.listen()
        plan = sound_match.plan_suggested_moves(sound_match.review(self.root)["items"], self.root)
        ableton_tags.prepare_edit([self.paths["kick_0.wav"]], "Drums|Kick").commit()
        info = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "Ableton Folder Info")
        original = next(os.path.join(info, name) for name in os.listdir(info) if name.endswith(".xmp"))
        shutil.copyfile(original, os.path.join(info, "another.xmp"))
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertFalse(result["interrupted"])
        self.assertEqual(2, len(result["moved"]))
        self.assertFalse(os.path.isfile(self.misfiled))

    def test_category_replacement_requires_approval_and_preserves_other_tags_and_favorites(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        tags = ("Sounds|Strings", "Drums|Hihat", "Drums|Kick", "Type|One Shot", "Character|Warm")
        for tag in tags:
            ableton_tags.prepare_edit([self.misfiled], tag).commit()
        ableton_tags.prepare_collection_edit([self.misfiled], ableton_tags.RED_COLLECTION_ID).commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        change = plan["items"][0]
        self.assertEqual({"Sounds|Strings", "Drums|Hihat"}, set(change["category_tags_to_remove"]))
        self.assertEqual(set(tags), set(ableton_tags.sample_tags(self.misfiled)))
        refused = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], refused["moved"])
        self.assertIn("Confirm", refused["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        plan["category_tag_changes_approved"] = True
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = change["destination"]
        self.assertEqual(
            {"Drums|Kick", "Type|One Shot", "Character|Warm"}, set(ableton_tags.sample_tags(destination)),
        )
        assignments = ableton_tags.read_sample_collection_ids([destination])
        self.assertIn(ableton_tags.RED_COLLECTION_ID, assignments[os.path.normcase(destination)])
        self.assertEqual(1, sorter_engine.undo_move_log(result["log_path"])["restored"])
        self.assertEqual(
            {"Drums|Kick", "Type|One Shot", "Character|Warm"}, set(ableton_tags.sample_tags(self.misfiled)),
        )

    def _set_review_catalog(self, *, automatic=(), inherited=()):
        database = os.path.join(self.temp.name, "Live-files-fixture.db")
        with open(database, "wb") as handle:
            handle.write(b"fixture")
        sample = live_catalog.CatalogSample(
            self.misfiled, tuple(inherited), tuple(automatic), (),
            metadata_details=tuple(f"IKey: {tag}" for tag in inherited),
        )
        with mock.patch.object(live_catalog, "read_catalog", return_value=(sample,)):
            sorter_engine.refresh_live_catalog_tags(self.root, database)

    def test_category_type_override_requires_approval_and_preserves_other_tags_and_favorites(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        for tag in ("Type|Loop", "Type|One Shot", "Sounds|Strings", "Character|Warm"):
            ableton_tags.prepare_edit([self.misfiled], tag).commit()
        ableton_tags.prepare_collection_edit([self.misfiled], ableton_tags.RED_COLLECTION_ID).commit()
        before = set(ableton_tags.sample_tags(self.misfiled))
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(before, set(ableton_tags.sample_tags(self.misfiled)))
        self.assertEqual(("Type|Loop",), plan["items"][0]["type_tags_to_remove"])
        self.assertEqual(("Sounds|Strings",), plan["items"][0]["category_tags_to_remove"])
        plan["category_tag_changes_approved"] = True
        refused = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], refused["moved"])
        self.assertIn("Loop / One Shot", refused["failed"][0]["error"])
        plan["type_tag_changes_approved"] = True
        cancelled = sound_match.apply_suggested_moves(plan, cancel=lambda: True)
        self.assertTrue(cancelled["cancelled"])
        self.assertEqual(before, set(ableton_tags.sample_tags(self.misfiled)))
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = result["moved"][0]["destination"]
        self.assertEqual({"Type|One Shot", "Drums|Kick", "Character|Warm"},
                         set(ableton_tags.sample_tags(destination)))
        self.assertIn(ableton_tags.RED_COLLECTION_ID,
                      ableton_tags.read_sample_collection_ids([destination])[os.path.normcase(destination)])

    def test_category_type_override_keeps_inherited_conflicts_and_changed_tags_blocked(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        self._set_review_catalog(inherited=("Type|Loop",))
        blocked = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], blocked["items"])
        self.assertIn("inherited", blocked["skipped"][0]["error"])
        self._set_review_catalog()
        ableton_tags.prepare_edit([self.misfiled], "Type|Loop").commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        plan["type_tag_changes_approved"] = True
        ableton_tags.prepare_edit([self.misfiled], "Character|Warm").commit()
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("changed after review", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))

    def test_category_preview_replaces_catalog_only_conflicting_type_only_after_approval(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        self._set_review_catalog(automatic=("Type|Loop",))
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(("Type|Loop",), plan["items"][0]["type_tags_to_remove"])
        refused = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], refused["moved"])
        self.assertIn("Confirm", refused["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        plan["type_tag_changes_approved"] = True
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        metadata = ableton_tags.read_sample_metadata(
            [result["moved"][0]["destination"]],
        )[os.path.normcase(result["moved"][0]["destination"])]
        self.assertIn("Type|One Shot", metadata["tags"])
        self.assertIn("Type|Loop", metadata["hidden_tags"])

    def test_category_preview_replaces_derived_tag_only_after_approval_and_preserves_hide_on_move(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        ableton_tags.prepare_edit([self.misfiled], "Character|Warm").commit()
        sorter_engine.refresh_live_tag_cache([self.misfiled])
        self._set_review_catalog(automatic=("Drums|Hihat",))
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(("Drums|Hihat",), plan["items"][0]["category_tags_to_remove"])
        refused = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], refused["moved"])
        self.assertIn("Confirm", refused["failed"][0]["error"])
        plan["category_tag_changes_approved"] = True
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = result["moved"][0]["destination"]
        metadata = ableton_tags.read_sample_metadata([destination])[os.path.normcase(destination)]
        self.assertEqual(["Character|Warm", "Drums|Kick"], metadata["tags"])
        self.assertEqual(["Drums|Hihat"], metadata["hidden_tags"])

    def test_category_preview_refuses_inherited_category_replacement(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        self._set_review_catalog(inherited=("Drums|Hihat",))
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["items"])
        self.assertIn("inherited", plan["skipped"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))

    def test_category_preview_refuses_hidden_manual_conflict_and_keeps_sidecars(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        ableton_tags.TagEdit(
            {self.misfiled: {"Drums|Hihat"}},
            hidden_assignments={self.misfiled: {"Drums|Hihat"}},
        ).commit()
        self._set_review_catalog(automatic=("Drums|Hihat",))
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["items"])
        self.assertIn("both an assignment and a hidden decision", plan["skipped"][0]["error"])
        metadata = ableton_tags.read_sample_metadata([self.misfiled])[os.path.normcase(self.misfiled)]
        self.assertEqual(["Drums|Hihat"], metadata["tags"])
        self.assertEqual(["Drums|Hihat"], metadata["hidden_tags"])

    def test_category_preview_rejects_existing_destination_metadata_for_derived_replacement(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        self._set_review_catalog(automatic=("Drums|Hihat",))
        destination = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "kick_lost.wav")
        ableton_tags.TagEdit({destination: {"Character|Ghost"}}).commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["items"])
        self.assertIn("already has Live metadata", plan["skipped"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        self.assertEqual(["Character|Ghost"], ableton_tags.sample_tags(destination))

    def test_category_approval_rechecks_destination_metadata_before_move(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        self._set_review_catalog(automatic=("Drums|Hihat",))
        plan = sound_match.plan_suggested_moves([item], self.root)
        plan["category_tag_changes_approved"] = True
        destination = plan["items"][0]["destination"]
        ableton_tags.TagEdit({destination: {"Character|Ghost"}}).commit()
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("already has Live metadata", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        self.assertEqual(["Character|Ghost"], ableton_tags.sample_tags(destination))

    def test_category_approval_rechecks_catalog_and_hidden_decisions_before_move(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        plan = sound_match.plan_suggested_moves([item], self.root)
        self._set_review_catalog(automatic=("Type|Loop",))
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("changed", result["failed"][0]["error"])
        self._set_review_catalog()
        plan = sound_match.plan_suggested_moves([item], self.root)
        ableton_tags.TagEdit({}, hidden_assignments={self.misfiled: {"Drums|Hihat"}}).commit()
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("changed", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))

    def test_category_replacement_rechecks_tags_and_edit_safety_before_moving(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        ableton_tags.prepare_edit([self.misfiled], "Sounds|Strings").commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        plan["category_tag_changes_approved"] = True
        cancelled = sound_match.apply_suggested_moves(plan, cancel=lambda: True)
        self.assertTrue(cancelled["cancelled"])
        self.assertTrue(os.path.isfile(self.misfiled))
        with mock.patch.object(sorter_engine, "catalog_inherited_tags",
                               return_value={self.misfiled: {"Sounds|Strings"}}):
            rejected = sound_match.plan_suggested_moves([item], self.root)
            self.assertEqual([], rejected["items"])
            self.assertIn("inherited", rejected["skipped"][0]["error"])
            result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("inherited", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        ableton_tags.prepare_edit([self.misfiled], "Character|Bright").commit()
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("Live tags changed after review", result["failed"][0]["error"])
        self.assertIn("Sounds|Strings", ableton_tags.sample_tags(self.misfiled))

    def test_category_replacement_reports_a_post_move_tag_failure_truthfully(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        ableton_tags.prepare_edit([self.misfiled], "Sounds|Strings").commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        plan["category_tag_changes_approved"] = True
        destination = plan["items"][0]["destination"]
        prepare = sound_match._prepare_move_tag_edit

        def fail_at_destination(path, change):
            if path == destination:
                raise OSError("Fixture tag file could not be saved")
            return prepare(path, change)

        with mock.patch.object(sound_match, "_prepare_move_tag_edit", side_effect=fail_at_destination):
            result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual(1, len(result["moved"]))
        self.assertTrue(result["interrupted"])
        self.assertIn("Moved, but", result["tag_failed"][0]["error"])
        self.assertFalse(os.path.exists(self.misfiled))
        self.assertEqual({"Sounds|Strings"}, set(ableton_tags.sample_tags(destination)))
        self.assertEqual(1, sorter_engine.undo_move_log(result["log_path"])["restored"])
        self.assertEqual({"Sounds|Strings"}, set(ableton_tags.sample_tags(self.misfiled)))

    def test_suggested_move_keeps_changed_files(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        ableton_tags.prepare_edit([self.misfiled], "Drums|Hihat").commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(("Drums|Hihat",), plan["items"][0]["category_tags_to_remove"])
        self.assertTrue(os.path.exists(self.misfiled))
        ableton_tags.prepare_edit([self.misfiled], "Drums|Hihat", remove=True).commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        with open(self.misfiled, "ab") as handle:
            handle.write(b"changed")
        result = sound_match.apply_suggested_moves(plan)
        self.assertIn("changed after review", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        self.assertFalse(os.path.exists(plan["items"][0]["destination"]))

    def test_category_move_tag_issues_name_the_conflict_and_the_recovery_tool(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        cases = ((("Type|Impulse Response",), "This special Type tag prevents a category move.", "Tag samples"),)
        for tags, summary, action in cases:
            with self.subTest(tags=tags), mock.patch.object(
                ableton_tags, "read_sample_assignments",
                return_value={os.path.normcase(self.misfiled): tags},
            ):
                plan = sound_match.plan_suggested_moves([item], self.root)
                self.assertEqual([], plan["items"])
                error = plan["skipped"][0]["error"]
                self.assertEqual(summary, error.partition("\n")[0])
                self.assertIn(action, error)
                self.assertIn("Suggested folder:", error)
                self.assertIn("Kicks", error)
                for tag in tags:
                    self.assertIn(tag.replace("|", " > "), error)
                self.assertTrue(os.path.isfile(self.misfiled))
        with mock.patch.object(ableton_tags, "read_sample_assignments", return_value={}):
            plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual([self.misfiled], [entry["source"] for entry in plan["items"]])

    def test_one_shot_tag_conflict_on_loop_names_the_type_not_the_category(self):
        source = self.add_loop("Needs review", "kick_loop.wav")
        info = os.stat(source)
        item = {"path": source, "sounds_like": "Drums & Percussion",
                "fingerprint_identity": (info.st_size, info.st_mtime_ns)}
        ableton_tags.prepare_edit([source], "Type|One Shot").commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(("Type|One Shot",), plan["items"][0]["type_tags_to_remove"])
        self.assertEqual("Type|Loop", plan["items"][0]["live_tag"])
        self.assertTrue(os.path.isfile(source))
        refused = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], refused["moved"])
        plan["type_tag_changes_approved"] = True
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual({"Type|Loop"}, set(ableton_tags.sample_tags(result["moved"][0]["destination"])))

    def test_suggestion_rejects_sound_changed_since_fingerprinting(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        with open(self.misfiled, "ab") as handle:
            handle.write(b"changed")
        plan = sound_match.plan_suggested_moves([item], self.root)
        self.assertEqual([], plan["items"])
        self.assertIn("changed since fingerprinting", plan["skipped"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))

    def test_suggested_move_marks_name_conflicts_preserves_both_and_can_undo(self):
        other = self.add("Other One-Shots", "kick_lost.wav")
        with open(other, "wb") as handle:
            handle.write(b"another sound")
        target = os.path.join(self.root, "Samples", "One-Shots", "Kicks")
        occupied = os.path.join(target, "kick_lost.wav")
        occupied_suffix = os.path.join(target, "kick_lost (duplicate_name).wav")
        occupied_second = os.path.join(target, "kick_lost (duplicate_name_2).wav")
        for path, content in ((occupied, b"existing"), (occupied_suffix, b"existing suffix"),
                              (occupied_second, b"second suffix")):
            with open(path, "wb") as handle:
                handle.write(content)
        self.listen()
        items = sound_match.review(self.root)["items"]
        first = next(item for item in items if item["path"] == self.misfiled)
        other_stat = os.stat(other)
        other_item = {**first, "path": other,
                      "fingerprint_identity": (other_stat.st_size, other_stat.st_mtime_ns)}
        plan = sound_match.plan_suggested_moves([first, other_item], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(["kick_lost (duplicate_name_3).wav", "kick_lost (duplicate_name_4).wav"],
                         [os.path.basename(item["destination"]) for item in plan["items"]])
        self.assertTrue(all(item["renamed"] for item in plan["items"]))
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertEqual(2, len(result["moved"]))
        with open(occupied, "rb") as handle:
            self.assertEqual(b"existing", handle.read())
        with open(occupied_suffix, "rb") as handle:
            self.assertEqual(b"existing suffix", handle.read())
        with open(occupied_second, "rb") as handle:
            self.assertEqual(b"second suffix", handle.read())
        for item in plan["items"]:
            self.assertIn("Drums|Kick", ableton_tags.sample_tags(item["destination"]))
        self.assertEqual(2, sorter_engine.undo_move_log(result["log_path"])["restored"])
        self.assertTrue(os.path.isfile(self.misfiled))
        with open(other, "rb") as handle:
            self.assertEqual(b"another sound", handle.read())

    def test_same_batch_name_conflict_preserves_first_name_and_extension(self):
        source = self.add("Hi-Hats", "kick_take_1.wav")
        other = self.add("Other One-Shots", "kick_take_1.wav")
        self.listen()
        source_stat = os.stat(source)
        first = {"path": source, "sounds_like": "Kicks",
                 "fingerprint_identity": (source_stat.st_size, source_stat.st_mtime_ns)}
        other_stat = os.stat(other)
        second = {**first, "path": other,
                  "fingerprint_identity": (other_stat.st_size, other_stat.st_mtime_ns)}
        plan = sound_match.plan_suggested_moves([first, second], self.root)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(["kick_take_1.wav", "kick_take_1 (duplicate_name).wav"],
                         [os.path.basename(item["destination"]) for item in plan["items"]])
        self.assertEqual([False, True], [item["renamed"] for item in plan["items"]])
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertEqual(2, len(result["moved"]))
        self.assertEqual(2, sorter_engine.undo_move_log(result["log_path"])["restored"])

    def test_organize_preserves_reviewed_one_shot_with_loop_in_name_after_scan(self):
        source = self.add("Other One-Shots", "kick_loop_1.wav")
        source_stat = os.stat(source)
        plan = sound_match.plan_suggested_moves([{
            "path": source, "sounds_like": "Kicks",
            "fingerprint_identity": (source_stat.st_size, source_stat.st_mtime_ns),
        }], self.root)
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = plan["items"][0]["destination"]
        sorter_engine.index_existing_library(self.root)
        for preview in (True, False):
            with self.subTest(preview=preview):
                done = threading.Event()
                worker = sorter_engine.ParallelLibrarySorter(
                    self.root, self.root,
                    SimpleNamespace(after=lambda _delay, callback: callback()),
                    lambda _message: None, lambda *_args: done.set(),
                    preview_only=preview, smart_learning_enabled=False,
                )
                worker.start_parallel_sort()
                self.assertTrue(done.wait(10))
                worker.worker_thread.join(10)
                self.assertFalse(worker.worker_thread.is_alive())
                self.assertEqual([], worker.operation_errors)
                self.assertNotIn(destination, [item["source"] for item in worker.operation_plan])
                self.assertTrue(os.path.isfile(destination))
                self.assertIn("Drums|Kick", ableton_tags.sample_tags(destination))

    def test_reviewed_one_shot_does_not_override_changed_audio_or_explicit_loop(self):
        destinations = []
        for name in ("kick_loop_changed.wav", "kick_loop_tagged.wav"):
            source = self.add("Other One-Shots", name)
            info = os.stat(source)
            plan = sound_match.plan_suggested_moves([{
                "path": source, "sounds_like": "Kicks",
                "fingerprint_identity": (info.st_size, info.st_mtime_ns),
            }], self.root)
            result = sound_match.apply_suggested_moves(plan)
            self.assertEqual([], result["failed"])
            self.assertEqual([], result["tag_failed"])
            destinations.append(plan["items"][0]["destination"])
        sorter_engine.index_existing_library(self.root)
        with open(destinations[0], "ab") as handle:
            handle.write(b"changed")
        ableton_tags.prepare_edit([destinations[1]], "Type|Loop").commit()

        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            self.root, self.root,
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _message: None, lambda *_args: done.set(),
            preview_only=True, smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(done.wait(10))
        worker.worker_thread.join(10)
        self.assertFalse(worker.worker_thread.is_alive())
        self.assertEqual([], worker.operation_errors)
        planned = {item["source"]: item["destination"] for item in worker.operation_plan}
        for destination in destinations:
            self.assertIn(destination, planned)
            self.assertIn(os.path.join("Samples", "Loops"), planned[destination])

    def test_numbered_destination_occupied_after_review_is_not_overwritten(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        occupied = os.path.join(self.root, "Samples", "One-Shots", "Kicks", os.path.basename(self.misfiled))
        with open(occupied, "wb") as handle:
            handle.write(b"original")
        plan = sound_match.plan_suggested_moves([item], self.root)
        destination = plan["items"][0]["destination"]
        with open(destination, "wb") as handle:
            handle.write(b"new arrival")
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertIn("Destination is now occupied", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(self.misfiled))
        with open(destination, "rb") as handle:
            self.assertEqual(b"new arrival", handle.read())

    def test_suggested_move_leaves_unstarted_items_after_stop(self):
        self.listen()
        items = sound_match.review(self.root)["items"]
        plan = sound_match.plan_suggested_moves(items, self.root)
        stopped = threading.Event()
        transfer = ableton_tags.transfer_sample
        def finish_one(*args, **kwargs):
            result = transfer(*args, **kwargs)
            stopped.set()
            return result
        with mock.patch.object(ableton_tags, "transfer_sample", side_effect=finish_one):
            result = sound_match.apply_suggested_moves(plan, cancel=stopped.is_set)
        self.assertEqual(1, len(result["moved"]))
        self.assertTrue(result["cancelled"])
        self.assertTrue(os.path.isfile(plan["items"][1]["source"]))

    def test_pending_tag_recovery_stops_before_review_or_move(self):
        self.listen()
        items = sound_match.review(self.root)["items"]
        plan = sound_match.plan_suggested_moves(items, self.root)
        recovery = sorter_engine.tag_edit_recovery_directory()
        os.makedirs(recovery)
        journal = os.path.join(recovery, "pending.json")
        with open(journal, "w", encoding="utf-8") as handle:
            handle.write("preserve")

        with self.assertRaisesRegex(ValueError, "previous tag save needs recovery"):
            sound_match.plan_suggested_moves(items, self.root)
        result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertTrue(result["interrupted"])
        self.assertIn("previous tag save needs recovery", result["failed"][0]["error"])
        self.assertIsNone(result["log_path"])
        self.assertTrue(all(os.path.isfile(item["source"]) for item in plan["items"]))
        self.assertTrue(all(not os.path.exists(item["destination"]) for item in plan["items"]))
        with open(journal, encoding="utf-8") as handle:
            self.assertEqual("preserve", handle.read())

    def test_tag_recovery_appearing_mid_batch_stops_before_next_move(self):
        self.listen()
        plan = sound_match.plan_suggested_moves(sound_match.review(self.root)["items"], self.root)
        recovery = sorter_engine.tag_edit_recovery_directory()
        journal = os.path.join(recovery, "pending.json")
        def finish_one(_source, _destination):
            os.makedirs(recovery, exist_ok=True)
            with open(journal, "w", encoding="utf-8") as handle:
                handle.write("preserve")
        result = sound_match.apply_suggested_moves(plan, completed=finish_one)
        self.assertEqual(1, len(result["moved"]))
        self.assertTrue(result["interrupted"])
        self.assertIn("previous tag save needs recovery", result["failed"][0]["error"])
        self.assertTrue(os.path.isfile(plan["items"][1]["source"]))
        self.assertFalse(os.path.exists(plan["items"][1]["destination"]))
        with open(journal, encoding="utf-8") as handle:
            self.assertEqual("preserve", handle.read())

    def test_unreadable_tag_recovery_stops_before_move(self):
        self.listen()
        plan = sound_match.plan_suggested_moves(sound_match.review(self.root)["items"], self.root)
        with mock.patch.object(ableton_tags, "find_tag_edit_recovery",
                               side_effect=PermissionError("cannot check recovery")):
            result = sound_match.apply_suggested_moves(plan)
        self.assertEqual([], result["moved"])
        self.assertTrue(result["interrupted"])
        self.assertIn("cannot check recovery", result["failed"][0]["error"])
        self.assertTrue(all(os.path.isfile(item["source"]) for item in plan["items"]))

    def test_tag_failure_reports_that_move_completed(self):
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        plan = sound_match.plan_suggested_moves([item], self.root)
        prepare = sound_match._prepare_move_tag_edit
        def fail_after_move(path, change):
            if path != change["source"]:
                raise ValueError("test failure")
            return prepare(path, change)
        with mock.patch.object(sound_match, "_prepare_move_tag_edit", side_effect=fail_after_move):
            result = sound_match.apply_suggested_moves(plan)
        self.assertEqual(1, len(result["moved"]))
        self.assertIn("Moved, but the suggested Live tag was not saved", result["tag_failed"][0]["error"])
        self.assertTrue(os.path.isfile(result["moved"][0]["destination"]))

    def test_tag_failure_stops_batch_and_preserves_unstarted_sounds(self):
        self.listen()
        plan = sound_match.plan_suggested_moves(sound_match.review(self.root)["items"], self.root)
        self.assertEqual(2, len(plan["items"]))
        prepare = sound_match._prepare_move_tag_edit
        def fail_after_move(path, change):
            if path != change["source"]:
                raise ValueError("test failure")
            return prepare(path, change)
        with mock.patch.object(sound_match, "_prepare_move_tag_edit", side_effect=fail_after_move):
            result = sound_match.apply_suggested_moves(plan)
        self.assertEqual(1, len(result["moved"]))
        self.assertEqual(1, len(result["tag_failed"]))
        self.assertTrue(result["interrupted"])
        self.assertTrue(os.path.isfile(plan["items"][1]["source"]))
        self.assertFalse(os.path.exists(plan["items"][1]["destination"]))

    def test_review_starter_references_do_not_require_previously_filed_examples(self):
        self.listen()
        with mock.patch.object(sound_match, "MIN_EXAMPLES", 50):
            summary = sound_match.review(self.root)
        self.assertEqual(6, summary["folders"])
        self.assertEqual({self.misfiled, self.unsorted}, {item["path"] for item in summary["items"]})

    def test_comparison_progress_reports_real_checked_counts(self):
        self.listen()
        updates = []
        sound_match.review(self.root, progress=lambda kind, done, total: updates.append((kind, done, total)))
        one_shots = [(done, total) for kind, done, total in updates if kind == sound_match.ONE_SHOT]
        self.assertEqual(0, one_shots[0][0])
        self.assertEqual(one_shots[-1][1], one_shots[-1][0])
        self.assertEqual(sorted(done for done, _ in one_shots), [done for done, _ in one_shots])

    def test_plan_misfits_flags_planned_folders_whose_sounds_disagree(self):
        kicks = os.path.join(self.root, "Samples", "One-Shots", "Kicks")
        records = [
            {"source": f"in/{n}.wav", "destination": kicks, "filename": f"{n}.wav"} for n in range(6)
        ] + [{"source": "in/x.wav", "destination_path": os.path.join(self.root, "Elsewhere", "x.wav")}]
        groups = sound_match.plan_targets(records, self.root)
        self.assertEqual(["Kicks"], list(groups))
        self.assertEqual(6, len(groups["Kicks"][1]))
        check = {"state": "ok", "files": 6, "checked": 6, "agree": 1, "other": "Snares"}
        with mock.patch.object(sound_match, "sound_check", return_value={"Kicks": check}) as called:
            found = sound_match.plan_misfits(records, self.root)
        self.assertEqual(groups, called.call_args.args[0])
        self.assertEqual([{"folder": "Kicks", "checked": 6, "agree": 1, "other": "Snares"}], found)
        with mock.patch.object(sound_match, "sound_check", return_value={"Kicks": dict(check, agree=5)}):
            self.assertEqual([], sound_match.plan_misfits(records, self.root))

    def test_sound_check_uses_shared_categories_without_requiring_filed_examples(self):
        kicks = [self.paths[f"kick_{n}.wav"] for n in range(3)]
        hats = [self.paths[f"hat_{n}.wav"] for n in range(3)]
        groups = {"kick": ("Kicks", kicks + [os.path.join(self.root, "missing.wav")]), "hat": ("Snares", hats)}
        self.assertEqual("off", sound_match.sound_check(groups, self.root)["kick"]["state"])
        self.assertEqual(("none", 0), sound_match.fingerprint_status(self.root)[:2])
        self.assertEqual(frozenset(), sound_match.fingerprinted_paths())
        self.listen(cancel=lambda: len(FakeListener.calls) >= 3)
        self.assertEqual("partial", sound_match.fingerprint_status(self.root)[0])
        self.listen()
        self.assertEqual("complete", sound_match.fingerprint_status(self.root)[0])
        self.assertTrue(sound_match.is_fingerprinted(kicks[0]))
        self.assertFalse(sound_match.is_fingerprinted(self.broken))

        checks = sound_match.sound_check(groups, self.root)
        self.assertEqual({"state": "ok", "files": 4, "checked": 3, "agree": 3, "other": None}, checks["kick"])
        self.assertEqual((3, 0, "Hi-Hats"), (checks["hat"]["checked"], checks["hat"]["agree"], checks["hat"]["other"]))
        with mock.patch.object(sound_match, "SOUND_CHECK_MINIMUM", 3):
            self.assertTrue(sound_match.sounds_disagree(checks["hat"]))
            self.assertFalse(sound_match.sounds_disagree(checks["kick"]))
        self.assertFalse(sound_match.sounds_disagree(checks["hat"]), "too few sounds to judge")
        with mock.patch.object(sound_match, "MIN_EXAMPLES", 50):
            self.assertEqual(checks["hat"], sound_match.sound_check(groups, self.root)["hat"])
        with mock.patch.object(sound_match, "runtime_problem", return_value="missing"):
            self.assertEqual("unavailable", sound_match.fingerprint_status(self.root)[0])

    def test_alike_many_keeps_each_sounds_closest_example_above_the_cutoff(self):
        seeds = [self.paths["kick_0.wav"], self.paths["kick_1.wav"]]
        self.assertEqual({}, sound_match.alike_many(seeds, self.root, threshold=0.5))
        self.listen()
        found = sound_match.alike_many(seeds, self.root, threshold=0.5, per_sound=3)
        self.assertTrue(found)
        self.assertLessEqual(len(found), 6)
        self.assertFalse(set(seeds) & set(found), "examples never match themselves")
        paths, matrix = sound_match._fingerprints(self.root)
        row = {path: index for index, path in enumerate(paths)}
        for match, (seed, score) in found.items():
            self.assertTrue(os.path.basename(match).startswith("kick"), match)
            self.assertGreaterEqual(score, 0.5)
        everything = sound_match.alike_many(seeds, self.root, threshold=0.5, per_sound=50)
        self.assertEqual({path for path in paths if os.path.basename(path).startswith("kick")} - set(seeds),
                         set(everything))
        for match, (seed, score) in everything.items():
            best = max(seeds, key=lambda example: float(matrix[row[example]] @ matrix[row[match]]))
            self.assertEqual(best, seed)
        self.assertEqual({}, sound_match.alike_many(seeds, self.root, threshold=1.01))
        with self.assertRaises(sound_match.Cancelled):
            sound_match.alike_many(seeds, self.root, cancel=lambda: True)

    def test_near_identical_groups_form_around_a_leader_and_keep_kinds_apart(self):
        def at(degrees):
            angle = np.radians(degrees)
            return np.array([np.cos(angle), np.sin(angle)], dtype=np.float32)

        names = ["a", "a2", "b", "b2", "c"]
        shots = [os.path.join(self.root, name + ".wav") for name in names]
        loop = os.path.join(self.root, "loop.wav")
        # a2 is 8 degrees from a, b 8 more, b2 6 more: a chain whose ends aren't near-identical.
        fingerprints = {
            sound_match.ONE_SHOT: (shots, np.stack([at(0), at(8), at(16), at(22), at(90)])),
            sound_match.LOOP: ([loop], np.stack([at(0)])),
        }
        with mock.patch.object(sound_match, "fingerprints_exist", return_value=True), \
                mock.patch.object(sound_match, "_fingerprints", side_effect=lambda root, kind: fingerprints[kind]), \
                mock.patch.object(sound_match, "sound_kind", side_effect=lambda path, root: (
                    sound_match.LOOP if path == loop else sound_match.ONE_SHOT)):
            groups = sound_match.near_identical_groups([*shots, loop], self.root)
            self.assertEqual([[shots[0], shots[1]], [shots[2], shots[3]]], groups)
            # The first sound given leads its group, so callers choose which one is kept.
            self.assertEqual([[shots[1], shots[0], shots[2]]],
                             sound_match.near_identical_groups([shots[1], shots[0], shots[2]], self.root))
            with self.assertRaises(sound_match.Cancelled):
                sound_match.near_identical_groups(shots, self.root, cancel=lambda: True)

    def test_live_types_group_sounds_only_when_live_tags_name_one_type(self):
        import favorite_suggestions
        kick, mixed, untagged = self.paths["kick_0.wav"], self.paths["snare_0.wav"], self.paths["hat_0.wav"]
        ableton_tags.prepare_edit([kick, mixed], "Drums|Kick").commit()
        ableton_tags.prepare_edit([mixed], "Drums|Snare").commit()
        sorter_engine.refresh_live_tag_cache([kick, mixed, untagged])
        self.assertEqual({kick: "Kicks"}, sorter_engine.live_sound_types([kick, mixed, untagged]))
        items = [{"path": kick, "groups": ("Words from your Favorites",)}, {"path": untagged, "groups": ()}]
        favorite_suggestions.add_live_types(items)
        self.assertEqual(("Words from your Favorites", "Live type: Kicks"), items[0]["groups"])
        self.assertEqual((), items[1]["groups"])
        with self.assertRaises(InterruptedError):
            sorter_engine.live_sound_types([kick], cancel=lambda: True)

    def test_sounds_like_needs_half_of_the_whole_selection(self):
        kicks = [self.paths[f"kick_{n}.wav"] for n in range(3)]
        self.assertIsNone(sound_match.sounds_like(kicks, self.root))
        self.listen()
        # Only five kick examples remain once the selection is left out, beside one misfiled kick.
        with mock.patch.object(sound_match, "CONFIDENT", 0.75):
            self.assertEqual({"label": "Kicks", "count": 3, "checked": 3},
                             sound_match.sounds_like(kicks, self.root))
            unknown = [os.path.join(self.root, f"new_{n}.wav") for n in range(4)]
            self.assertIsNone(sound_match.sounds_like(kicks + unknown, self.root))

    def test_similar_lists_closest_sounds_first_without_the_example(self):
        self.listen()
        matches = sound_match.similar(self.paths["kick_0.wav"], self.root, limit=8, listener_factory=FakeListener)
        names = [os.path.basename(match["path"]) for match in matches]
        self.assertNotIn("kick_0.wav", names)
        self.assertTrue(all(name.startswith("kick") for name in names), names)
        scores = [match["similarity"] for match in matches]
        self.assertEqual(sorted(scores, reverse=True), scores)

    def add_loop(self, category, name):
        directory = os.path.join(self.root, "Samples", "Loops", category)
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "wb") as handle:
            handle.write(name.encode())
        sorter_engine.index_asset(path, directory, "test", 1.0, [])
        self.paths[name] = path
        return path

    def test_loops_are_fingerprinted_after_one_shots_and_only_matched_with_loops(self):
        loops = [self.add_loop("Drums & Percussion", f"kick_loop{n}.wav") for n in range(4)]
        result = self.listen()
        self.assertEqual(len(loops), sum(1 for path in FakeListener.calls if path in loops))
        first_loop = min(FakeListener.calls.index(path) for path in loops)
        self.assertTrue(all(path not in loops for path in FakeListener.calls[:first_loop]))
        self.assertTrue(all(path in loops for path in FakeListener.calls[first_loop:]))
        self.assertEqual((result["total"], result["total"]), sound_match.listening_counts(self.root))
        self.assertEqual(len(loops), sound_match.listening_counts(self.root, sound_match.LOOP)[1])

        # Kick loops sound like kick one-shots here, but each kind is only compared with its own.
        loop_matches = sound_match.alike_many([loops[0]], self.root, threshold=0.5, per_sound=50)
        self.assertEqual(set(loops[1:]), set(loop_matches))
        shot_matches = sound_match.alike_many([self.paths["kick_0.wav"]], self.root, threshold=0.5, per_sound=50)
        self.assertTrue(shot_matches)
        self.assertFalse(set(loops) & set(shot_matches))
        similar = sound_match.similar(loops[0], self.root, limit=20, listener_factory=FakeListener)
        self.assertEqual(set(loops[1:]), {match["path"] for match in similar})

    def test_review_compares_loops_with_loop_categories(self):
        for category, word in (("Drums & Percussion", "kick"), ("Bass & Low End", "snare"), ("Vocals", "hat")):
            for number in range(6):
                self.add_loop(category, f"{word}_loop{number}.wav")
        misfiled = self.add_loop("Vocals", "kick_loopx.wav")
        unsorted = self.add_loop("Needs review", "snare_loopy.wav")
        self.listen()
        summary = sound_match.review(self.root)
        self.assertEqual(6, summary["folders"], "three one-shot folders and three loop categories")
        flagged = {item["path"]: item for item in summary["items"]}
        self.assertEqual({self.misfiled, self.unsorted, misfiled, unsorted}, set(flagged))
        self.assertEqual(("Vocals", "Drums & Percussion", None), (
            flagged[misfiled]["label"], flagged[misfiled]["sounds_like"], flagged[misfiled]["live_tag"]))
        self.assertEqual((None, "Bass & Low End"), (flagged[unsorted]["label"], flagged[unsorted]["sounds_like"]))
        self.assertEqual("Kicks", flagged[self.misfiled]["sounds_like"])
        nested = self.add_loop(os.path.join("120-129 BPM", "Needs review", "C"), "hat_nested.wav")
        self.listen()
        scoped = sound_match.review(self.root, review_only=True)
        self.assertEqual({self.unsorted, unsorted, nested}, {item["path"] for item in scoped["items"]})

        matched = self.add_loop("Drums & Percussion", "kick_matched.wav")
        sorter_engine.index_asset(matched, os.path.dirname(matched), "old_routing", 0.49, [])
        self.listen()
        scoped = sound_match.review(self.root, review_only=True)
        self.assertEqual({self.unsorted, unsorted, nested}, {item["path"] for item in scoped["items"]})
        selected = sound_match.review(self.root, review_only=True, paths=(matched, misfiled, unsorted))
        self.assertEqual({misfiled, unsorted}, {item["path"] for item in selected["items"]})

    def test_long_sounds_are_fingerprinted_from_start_middle_and_end(self):
        try:
            import soundfile
        except ImportError:
            self.skipTest("soundfile is required to read audio")
        rate = 8000
        path = os.path.join(self.temp.name, "long.wav")
        levels = np.repeat(np.array([0.1, 0.2, 0.3], dtype=np.float32), rate * 9)
        soundfile.write(path, np.concatenate([levels, np.full(rate * 3, 0.3, dtype=np.float32)]), rate)
        clips = sound_match.load_clips(path)
        self.assertEqual(3, len(clips))
        self.assertTrue(all(clip.size == sound_match.CLIP_SAMPLES for clip in clips))
        means = [float(clip.mean()) for clip in clips]
        self.assertLess(means[0], means[1])
        self.assertLess(means[1], means[2])
        self.assertAlmostEqual(0.3, means[2], places=2)

        short = os.path.join(self.temp.name, "short.wav")
        soundfile.write(short, np.full(rate * 4, 0.5, dtype=np.float32), rate)
        self.assertEqual(1, len(sound_match.load_clips(short)))
        self.assertEqual(sound_match.CLIP_SAMPLES, sound_match.load_clip(short).size)

    def test_packaged_app_prefers_its_bundled_model(self):
        self.assertEqual(sound_match.downloaded_model_path(), sound_match.model_path())
        bundle = os.path.join(self.temp.name, "bundle")
        model = os.path.join(bundle, sound_match.MODEL_BUNDLE_FOLDER, sound_match.MODEL_FILE)
        os.makedirs(os.path.dirname(model))
        with mock.patch.object(sound_match.sys, "_MEIPASS", bundle, create=True):
            self.assertEqual(sound_match.downloaded_model_path(), sound_match.model_path())
            with open(model, "wb") as handle:
                handle.write(b"model")
            self.assertEqual(model, sound_match.model_path())

    def test_download_installs_only_a_complete_verified_model(self):
        payload = b"model" * 1000

        class Response(io.BytesIO):
            headers = {"Content-Length": str(len(payload))}

        def opener(_request, timeout):
            return Response(payload)

        with mock.patch.object(sound_match, "MODEL_SIZE", len(payload)), \
                mock.patch.object(sound_match, "MODEL_SHA256", "0" * 64):
            with self.assertRaises(ValueError):
                sound_match.download_model(opener=opener)
            self.assertFalse(sound_match.model_ready())
            self.assertEqual([], os.listdir(sound_match.data_directory()))
        with mock.patch.object(sound_match, "MODEL_SIZE", len(payload)), \
                mock.patch.object(sound_match, "MODEL_SHA256", hashlib.sha256(payload).hexdigest()):
            with self.assertRaises(sound_match.Cancelled):
                sound_match.download_model(opener=opener, cancel=lambda: True)
            self.assertEqual([], os.listdir(sound_match.data_directory()))
            seen = []
            sound_match.download_model(opener=opener, progress=lambda done, total: seen.append(done))
            self.assertTrue(sound_match.model_ready())
            self.assertEqual(len(payload), seen[-1])
            self.listen()


class StubBrowser(tk.Frame):
    def __init__(self, master):
        super().__init__(master)
        self._live_batch_dialog = None
        self.edits = []
        self.batches = []
        self.played = []
        self._audio_preview = mock.Mock()
        self._audio_preview.uses_default_player = False
        from audio_preview import AutoPlaySelection
        self._auto_play = AutoPlaySelection(self._audio_preview)

    def _play_sound(self, path):
        self.played.append(path)

    def stop_sound(self):
        self._audio_preview.stop()

    def _edit_live_tags(self, paths, tag, action):
        self.edits.append((tuple(paths), tag, action))

    def _open_live_batch(self, paths=None):
        self.batches.append(tuple(paths))


@unittest.skipIf(np is None, "numpy is required for listening")
class ListeningWindowTests(SoundMatchFixture):
    def setUp(self):
        super().setUp()
        # Collect Tk variables left by earlier tests here, not later in a listening thread.
        gc.collect()
        try:
            self.tk = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display is unavailable: {error}")
        self.addCleanup(gc.collect)
        self.addCleanup(self.tk.destroy)
        self.tk.geometry("1000x700")
        self.browser = StubBrowser(self.tk)
        self.browser.pack()
        for attribute, value in (("Listener", FakeListener), ("model_ready", lambda: True),
                                 ("runtime_problem", lambda: None)):
            patcher = mock.patch.object(sound_match, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("showerror", "showinfo", "showwarning"):
            patcher = mock.patch(f"sound_match_dialog.messagebox.{name}")
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        import sound_match_dialog
        self.dialogs = sound_match_dialog
        self.addCleanup(self._finish_job)

    def _finish_job(self):
        job = self.dialogs._job
        if job is not None:
            job.stop_event.set()
            if job.thread is not None:
                job.thread.join(10)
        self.dialogs._job = None

    def wait(self, window, condition, seconds=10):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.tk.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def review_whole_library(self, window):
        self.wait(window, lambda: not window.running)
        window.scope_button.invoke()
        self.wait(window, lambda: not window.running)
        self.assertFalse(window.review_only)

    def invoke_sound_action(self, window, label):
        tree = window.tree
        row = (tree.selection() or tree.get_children())[0]
        tree.see(row)
        self.tk.update_idletasks()
        x, y, _width, _height = tree.bbox(row)
        with mock.patch("gui_theme.tk.Menu.tk_popup"):
            tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        tree.sound_menu.invoke(label)

    def test_context_favorites_and_quarantine_use_explicit_paths_and_keep_unmoved_rows(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        rows = window.tree.get_children()
        selected = tuple(window.paths[row] for row in rows)
        window.tree.selection_set(rows)
        with mock.patch.object(self.browser, "_update_favorites", return_value=True, create=True) as favorite:
            self.invoke_sound_action(window, "Add to Favorites")
        favorite.assert_called_once_with(selected, parent=window)
        organizer = mock.Mock()
        organizer.open_bloat_cleanup.return_value = True
        self.tk.organize_panel = organizer
        window.tree.selection_set(rows)
        self.invoke_sound_action(window, "Move to quarantine…")
        options = organizer.open_bloat_cleanup.call_args.kwargs
        self.assertEqual(selected, options["paths"])
        self.assertIs(window, options["dialog_parent"])
        self.assertTrue(window._quarantine_pending)
        window.checked_paths.update(selected)
        moved_path = os.path.join(os.path.dirname(selected[0]), ".", os.path.basename(selected[0]))
        if os.name == "nt":
            moved_path = moved_path.upper()
        options["on_complete"]((moved_path,), "One moved; the other sound needs review.")
        self.assertFalse(window._quarantine_pending)
        self.assertEqual({selected[1]}, window.checked_paths)
        self.assertEqual([selected[1]], window.selected_paths())
        self.assertEqual({selected[1]}, set(window.paths.values()))
        window.review_filters.apply()
        self.assertEqual(1, len(window.tree.get_children()))
        self.assertIn("needs review", window.status.get())

    def test_context_dialogs_keep_nested_modal_owner_and_restore_its_grab(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        window.geometry("660x460+120+120")
        self.tk.update()
        window.grab_set()
        window.tree.selection_set(window.tree.get_children())
        self.browser._live_batch_dialog = None

        def open_tags(_paths):
            self.browser._live_batch_dialog = tk.Toplevel(self.tk)

        row = window.tree.selection()[0]
        x, y, _width, _height = window.tree.bbox(row)
        with mock.patch.object(self.browser, "_open_live_batch", side_effect=open_tags), \
                mock.patch("gui_theme.tk.Menu.tk_popup",
                           side_effect=lambda *_position: window.tree.sound_menu.invoke("Edit Live tags…")):
            window.tree.event_generate("<Button-3>", x=x + 10, y=y + 5)
        editor = self.browser._live_batch_dialog
        self.assertIs(window, editor._dialog_owner)
        self.assertIs(editor, editor.grab_current())
        editor.destroy()
        self.browser._live_batch_dialog = None
        self.assertIs(window, window.grab_current())
        window.tree.selection_set(row)
        self.invoke_sound_action(window, "Find similar…")
        similar = next(child for child in window.winfo_children()
                       if isinstance(child, self.dialogs.SimilarSoundsWindow))
        self.addCleanup(lambda: similar.winfo_exists() and similar.close())
        self.tk.update_idletasks()
        self.assertIs(window, similar._dialog_owner)
        self.assertIs(similar, similar.grab_current())
        self.assertLess(abs(similar.winfo_rootx() + similar.winfo_width() / 2
                            - window.winfo_rootx() - window.winfo_width() / 2), 60)
        self.wait(similar, lambda: not similar.running)
        similar.close()
        self.assertIs(window, window.grab_current())

    def test_external_change_keeps_unverifiable_category_row_and_selection(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        rows = list(window.paths.items())
        missing, protected = rows[0][1], rows[1][1]
        window.tree.selection_set(rows[1][0])
        os.remove(missing)
        identity = self.dialogs._review_file_identity

        def restricted(path):
            if path == protected:
                raise PermissionError("test")
            return identity(path)

        with mock.patch.object(self.dialogs, "_review_file_identity", side_effect=restricted):
            self.tk.event_generate("<<LibraryChanged>>", when="tail")
            self.wait(window, lambda: missing not in window.paths.values())
        self.assertIn(protected, window.paths.values())
        self.assertEqual((rows[1][0],), window.tree.selection())
        self.assertIn("Showing 1 of 1", window.review_filters.feedback.get())
        window.close()
        self.assertTrue(window._library_monitor.closed)

    def test_external_change_also_reconciles_type_review(self):
        self.listen()
        with mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
            window = self.dialogs.ListeningWindow(self.browser, type_review=True)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        missing, protected = self.paths["kick_0.wav"], self.paths["kick_1.wav"]
        window.show_review({
            "items": [{"path": path, "current": "None", "kind": "One Shot", "reason": "test"}
                      for path in (missing, protected)],
            "cancelled": False, "checked": 2, "total": 2, "uncertain": 0, "issues": [],
        })
        os.remove(missing)
        identity = self.dialogs._review_file_identity

        def restricted(path):
            if path == protected:
                raise PermissionError("test")
            return identity(path)

        with mock.patch.object(self.dialogs, "_review_file_identity", side_effect=restricted):
            self.tk.event_generate("<<LibraryChanged>>", when="tail")
            self.wait(window, lambda: missing not in window.paths.values())
        self.assertEqual([protected], list(window.paths.values()))
        window.close()

    def test_empty_selected_review_distinguishes_matching_folders_from_missing_fingerprints(self):
        self.listen()
        for path, matching in ((self.paths["kick_0.wav"], True), (self.broken, False)):
            with self.subTest(matching=matching):
                window = self.dialogs.ListeningWindow(self.browser, paths=(path,))
                self.wait(window, lambda: not window.running)
                self.assertEqual([], list(window.paths.values()))
                text = window.status.get()
                if matching:
                    self.assertIn("Already-matching folders are omitted", text)
                    self.assertNotIn("prepare fresh comparisons", text)
                else:
                    self.assertIn("prepare fresh comparisons", text)
                    self.assertNotIn("Already-matching folders are omitted", text)
                window.close()

    @unittest.skipUnless(os.name == "nt", "Windows title-bar regression")
    def test_category_and_type_reviews_can_minimize_maximize_and_restore(self):
        self.listen()
        for type_review in (False, True):
            with self.subTest(type_review=type_review), \
                    mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
                window = self.dialogs.ListeningWindow(self.browser, type_review=type_review)
                self.tk.update()
                self.assertEqual("", window.transient())
                window.iconify()
                self.wait(window, lambda: window.state() == "iconic")
                window.deiconify()
                self.wait(window, lambda: window.state() == "normal")
                window.state("zoomed")
                self.wait(window, lambda: window.state() == "zoomed")
                window.state("normal")
                window.geometry("660x460")
                self.tk.update()
                self.assertGreater(window.tree.winfo_height(), 60)
                self.assertTrue(window.close_button.winfo_ismapped())
                window.close()

    def test_selected_placement_review_can_tag_and_preview_without_changing_other_sounds(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser, paths=(self.misfiled,))
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.wait(window, lambda: not window.running)
        self.assertEqual([self.misfiled], list(window.paths.values()))
        self.assertIn("selected", window.heading.cget("text").lower())
        self.invoke_sound_action(window, "Edit Live tags…")
        self.assertEqual([((self.misfiled,), "Drums|Kick", "add")], self.browser.edits)
        window.move_button.invoke()
        self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                      for child in window.winfo_children()))
        self.assertTrue(os.path.isfile(self.misfiled))
        self.assertTrue(os.path.isfile(self.unsorted))

    def test_default_review_keeps_uncertain_samples_visible_and_scope_changes_clear_old_results(self):
        self.listen()
        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector",
                               return_value={"label": None, "suggested": "Kicks",
                                             "similarity": 0.1, "evidence": "starter_categories"}):
            window = self.dialogs.ListeningWindow(self.browser)
            self.addCleanup(lambda: window.winfo_exists() and window.close())
            self.wait(window, lambda: not window.running)
            self.assertTrue(window.review_only)
            self.assertEqual([self.unsorted], list(window.paths.values()))
            row = window.tree.get_children()[0]
            self.assertEqual(("Kicks (best guess)", "Check first"), window.tree.item(row, "values")[2:])
            self.assertEqual("normal", window.move_button.cget("state"))
            self.invoke_sound_action(window, "Edit Live tags…")
            self.assertEqual([((self.unsorted,), "Drums|Kick", "add")], self.browser.edits)
            window.geometry("660x460")
            self.tk.update()
            self.assertGreater(window.tree.winfo_height(), 60)
            self.assertGreaterEqual(window.scope_button.winfo_width(), window.scope_button.winfo_reqwidth())
            self.assertLessEqual(window.scope_button.winfo_rootx() + window.scope_button.winfo_width(),
                                 window.winfo_rootx() + window.winfo_width())
            self.review_whole_library(window)
            self.assertFalse(window.tree.get_children())
            self.assertEqual({}, window.paths)
            window.scope_button.invoke()
            self.wait(window, lambda: not window.running)
            self.assertEqual([self.unsorted], list(window.paths.values()))
            self.assertIn("Best guess: Kicks", window.status.get())

    def test_category_match_explains_score_basis_at_minimum_size(self):
        self.listen()
        finding = {"label": "Kicks", "suggested": "Kicks", "similarity": 0.92,
                   "evidence": "live_tagged_examples"}
        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector", return_value=finding):
            window = self.dialogs.ListeningWindow(self.browser)
            self.addCleanup(lambda: window.winfo_exists() and window.close())
            self.wait(window, lambda: not window.running)
            row = window.tree.get_children()[0]
            window.tree.selection_set(row)
            window.geometry("660x460")
            self.tk.update()
            self.assertEqual("92%", window.tree.item(row, "values")[3])
            self.assertIn("Live-tagged examples", window.help.cget("text"))
            self.assertIn("not category accuracy", window.help.cget("text"))
            window.status.set("Could not refresh; previous suggestions were kept.")
            window.selection_changed()
            self.assertEqual("Could not refresh; previous suggestions were kept.", window.status.get())
            self.assertGreater(window.tree.winfo_height(), 60)
            self.assertTrue(window.close_button.winfo_ismapped())

    def test_best_guess_remains_visible_in_move_preview_and_cancel_preserves_file(self):
        self.listen()
        finding = {"label": None, "suggested": "Snares", "review_suggested": "Kicks",
                   "review_basis": "similar Live-tagged sound", "similarity": 0.1,
                   "evidence": "references_disagree"}
        with mock.patch.object(audio_categories.CategoryPlanner, "classify_vector", return_value=finding):
            window = self.dialogs.ListeningWindow(self.browser)
            self.addCleanup(lambda: window.winfo_exists() and window.close())
            self.wait(window, lambda: not window.running)
            row = window.tree.get_children()[0]
            self.assertEqual(("Kicks (best guess)", "Disagree"), window.tree.item(row, "values")[2:])
            window.move_button.invoke()
            self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                          for child in window.winfo_children()))
            review = next(child for child in window.winfo_children()
                          if isinstance(child, self.dialogs.SuggestedMovesReview))
            review.geometry("660x400")
            self.tk.update()
            preview_row = review.tree.get_children()[0]
            self.assertIn("Best guess; check first", review.tree.item(preview_row, "values")[3])
            review.tree.selection_set(preview_row)
            self.tk.update()
            self.assertIn("Best guess only", review.details.get("1.0", "end"))
            self.assertLessEqual(review.apply_button.winfo_rootx() + review.apply_button.winfo_width(),
                                 review.winfo_rootx() + review.winfo_width())
            review.destroy()
            self.assertTrue(os.path.isfile(self.unsorted))

    def automatic(self):
        patcher = mock.patch.dict(self.dialogs.AUTOMATIC, {"enabled": True})
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(self.dialogs._auto, {"paused": False, "rerun": False})
        patcher.start()
        self.addCleanup(patcher.stop)

    def finished(self, job):
        return lambda: not job.alive()

    def test_find_alike_before_fingerprints_offers_to_start_and_returns_the_grab(self):
        self.automatic()
        review = tk.Toplevel(self.tk)
        self.addCleanup(lambda: review.winfo_exists() and review.destroy())
        self.tk.update()
        review.grab_set()
        dialogs = self.dialogs
        done = []
        with mock.patch.object(dialogs, "listening_ready", return_value=False), \
                mock.patch("tab_matrix.ask_confirm", return_value=False) as ask:
            self.assertFalse(dialogs.find_alike(review, "example.wav", lambda *args: done.append(args)))
        self.assertIn("nothing is uploaded", ask.call_args.args[2])
        self.assertEqual("Fingerprint now", ask.call_args.args[3])
        self.assertIsNone(dialogs.active_job())
        self.assertIs(review, review.grab_current())
        with mock.patch.object(dialogs, "listening_ready", return_value=False), \
                mock.patch("tab_matrix.ask_confirm", return_value=True):
            self.assertFalse(dialogs.find_alike(review, "example.wav", lambda *args: done.append(args)))
        job = dialogs.active_job()
        self.assertIsNotNone(job)
        self.wait(review, self.finished(job))
        self.assertIs(review, review.grab_current())
        self.assertEqual([], done)

    def test_commands_wait_for_fingerprinting_then_run_or_ask_for_one_click(self):
        busy = [False]
        ran = []
        dialogs = self.dialogs
        with mock.patch.object(dialogs, "fingerprinting_in_progress", lambda: busy[0]), \
                mock.patch.object(dialogs, "_wait_progress", return_value=("Fingerprinting 3 of 9", (3, 9))):
            self.assertTrue(dialogs.after_fingerprinting(self.browser, "Report", "Why.", lambda: ran.append("now")))
            self.assertEqual(["now"], ran)

            busy[0] = True
            self.assertFalse(dialogs.after_fingerprinting(self.browser, "Report", "Why.", lambda: ran.append("auto")))
            first = dialogs._waiting["window"]
            self.tk.update()
            self.assertEqual("Fingerprinting 3 of 9", first.status.get())
            self.assertEqual(3, float(first.progress.cget("value")))
            # A second request replaces the first instead of stacking windows.
            dialogs.after_fingerprinting(self.browser, "Report", "Why.", lambda: ran.append("auto"))
            window = dialogs._waiting["window"]
            self.assertFalse(first.winfo_exists())
            window.geometry("380x230")
            self.tk.update()
            self.assertTrue(window.run_button.winfo_ismapped())
            busy[0] = False
            self.wait(window, lambda: not window.winfo_exists())
            self.assertEqual(["now", "auto"], ran)

            busy[0] = True
            dialogs.after_fingerprinting(self.browser, "Organize now", "Why.", lambda: ran.append("click"),
                                         start_automatically=False)
            window = dialogs._waiting["window"]
            self.assertIn("nothing changes until you do", window.message.cget("text"))
            busy[0] = False
            self.wait(window, lambda: window.ready)
            self.assertEqual("Organize now", window.run_button.cget("text"))
            self.assertEqual(["now", "auto"], ran, "changes wait for a click")
            window.run_button.invoke()
            self.assertEqual(["now", "auto", "click"], ran)
            self.assertIsNone(dialogs._waiting["window"])

            busy[0] = True
            dialogs.after_fingerprinting(self.browser, "Report", "Why.", lambda: ran.append("cancelled"))
            dialogs._waiting["window"].cancel()
            busy[0] = False
            self.tk.update()
            self.assertNotIn("cancelled", ran)
            self.assertIsNone(dialogs._waiting["window"])

    def test_fingerprinting_runs_after_scans_only_in_the_app_then_review_and_tag_at_minimum_size(self):
        self.assertEqual("idle", self.dialogs.fingerprint_automatically(self.browser))
        self.assertIsNone(self.dialogs.active_job())
        self.automatic()
        self.assertEqual("started", self.dialogs.fingerprint_automatically(self.browser))
        job = self.dialogs.active_job()
        self.wait(self.browser, self.finished(job))
        line, action, busy = self.dialogs.fingerprint_summary()
        self.assertFalse(busy)
        self.assertIsNone(action)
        self.assertIn("Fingerprinted 26 new or changed sounds", line)
        self.assertIn("1 couldn't be read", line)
        self.assertEqual("started", self.dialogs.fingerprint_automatically(self.browser))
        self.wait(self.browser, self.finished(self.dialogs.active_job()))
        self.assertIn("up to date for 27 sounds", self.dialogs.fingerprint_summary()[0])

        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.destroy())
        self.assertEqual("Review sound categories", window.title())
        self.review_whole_library(window)
        rows = {window.tree.set(item, "sound"): item for item in window.tree.get_children()}
        self.assertEqual({"kick_lost.wav", "snare_loose.wav"}, set(rows))
        self.assertIn("suggested category changes", window.status.get())
        self.assertFalse(window.action_button.winfo_manager())

        window.select_all_button.invoke()
        self.assertEqual(set(rows.values()), set(window.tree.selection()))
        window.tree.selection_set(rows["kick_lost.wav"])
        self.tk.update()
        window.tree.focus_force()
        window.tree.event_generate("<Control-a>")
        self.tk.update()
        self.assertEqual(set(rows.values()), set(window.tree.selection()))
        self.assertTrue(window.tree.bind("<Command-a>"))
        window.set_running(True)
        window.tree.selection_set(rows["kick_lost.wav"])
        window.tree.event_generate("<Control-a>")
        self.tk.update()
        self.assertEqual((rows["kick_lost.wav"],), window.tree.selection())
        self.assertEqual("disabled", window.select_all_button.cget("state"))
        window.set_running(False)

        window.tree.selection_set(rows["kick_lost.wav"])
        window.update_buttons()
        self.invoke_sound_action(window, "Edit Live tags…")
        self.assertEqual([((self.misfiled,), "Drums|Kick", "add")], self.browser.edits)
        window.tree.selection_set(tuple(rows.values()))
        self.invoke_sound_action(window, "Edit Live tags…")
        self.assertEqual([(self.misfiled, self.unsorted)], [tuple(sorted(batch)) for batch in self.browser.batches])
        first_selected = window.selected_paths()[0]
        with mock.patch.object(self.dialogs, "SimilarSoundsWindow") as similar:
            window.like_button.invoke()
        similar.assert_called_once_with(self.browser, first_selected, parent=window)
        window.play_button.invoke()
        self.assertEqual(1, len(self.browser.played))

        window.geometry("660x460")
        self.tk.update()
        self.assertEqual("Move samples…", window.move_button.cget("text"))
        self.assertFalse(hasattr(window, "tag_button"))
        self.assertEqual("Find similar…", window.like_button.cget("text"))
        right = window.winfo_rootx() + window.winfo_width()
        for button in (window.play_button, window.play_stop_button, window.move_button,
                       window.like_button, window.select_all_button,
                       window.close_button):
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(), right)
            self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
        self.assertGreater(window.tree.winfo_height(), 60)
        window.close()

    def test_review_shows_live_metadata_error_without_creating_suggestions(self):
        self.listen()
        folder = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "Ableton Folder Info")
        os.makedirs(folder)
        sidecar = os.path.join(folder, "broken.xmp")
        with open(sidecar, "w", encoding="utf-8") as handle:
            handle.write("<invalid")
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.wait(window, lambda: not window.running)
        self.assertIn("Could not read Live tags", window.status.get())
        self.assertFalse(window.tree.get_children())
        self.assertIn(sidecar, self.showerror.call_args.args[1])

    def test_review_moves_and_playback_update_results_after_apply(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        iid = next(iid for iid in window.tree.get_children() if window.paths[iid] == self.misfiled)
        window.tree.selection_set(iid)
        self.tk.update()
        self.assertEqual(self.misfiled, window.waveform._path)
        window.play_stop_button.invoke()
        self.browser._audio_preview.stop.assert_called()
        window.seek_waveform(self.misfiled, 1.5)
        self.browser._audio_preview.seek.assert_called_once_with(self.misfiled, 1.5)
        with mock.patch.object(self.dialogs, "fingerprint_automatically"):
            window.move_button.invoke()
            self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                          for child in window.winfo_children()))
            review = next(child for child in window.winfo_children()
                          if isinstance(child, self.dialogs.SuggestedMovesReview))
            review.geometry("660x400")
            self.tk.update()
            self.assertTrue(review.apply_button.winfo_ismapped())
            self.assertLessEqual(review.apply_button.winfo_rootx() + review.apply_button.winfo_width(),
                                 review.winfo_rootx() + review.winfo_width())
            self.assertFalse(os.path.exists(review.plan["items"][0]["destination"]))
            review.apply_button.invoke()
            self.wait(window, lambda: not window.running and "Moved 1 sounds" in window.status.get())
        self.assertNotIn(self.misfiled, window.paths.values())
        self.assertTrue(os.path.isfile(os.path.join(self.root, "Samples", "One-Shots", "Kicks", "kick_lost.wav")))
        self.assertIn("Live tags stay", window.status.get())
        window.close()

    def test_move_review_shows_duplicate_name_suffix_at_minimum_size(self):
        self.listen()
        destination = os.path.join(self.root, "Samples", "One-Shots", "Kicks",
                                   os.path.basename(self.misfiled))
        with open(destination, "wb") as handle:
            handle.write(b"different sound")
        item = next(item for item in sound_match.review(self.root)["items"]
                    if item["path"] == self.misfiled)
        plan = sound_match.plan_suggested_moves([item], self.root)
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.wait(window, lambda: not window.running)
        review = self.dialogs.SuggestedMovesReview(window, plan)
        self.addCleanup(lambda: review.winfo_exists() and review.destroy())
        review.geometry("660x400")
        self.tk.update()
        review.tree.selection_set(review.tree.get_children()[0])
        self.tk.update()
        renamed = os.path.join(os.path.dirname(destination), "kick_lost (duplicate_name).wav")
        self.assertIn(renamed, review.details.get("1.0", "end"))
        self.assertIn("Renamed to avoid a conflict", review.details.get("1.0", "end"))
        self.assertIn("Rename to kick_lost (duplicate_name).wav",
                      review.tree.item(review.tree.get_children()[0], "values")[3])
        self.assertIn("1 renamed", review.status.get())
        self.assertTrue(review.details.winfo_ismapped())
        self.assertGreater(review.tree.winfo_height(), 60)
        self.assertLessEqual(review.apply_button.winfo_rootx() + review.apply_button.winfo_width(),
                             review.winfo_rootx() + review.winfo_width())

    def test_select_all_reviews_and_applies_four_thousand_suggestions(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.wait(window, lambda: not window.running)
        item = next(iter(window.items.values()))
        items = [dict(item, path=os.path.join(self.root, f"sound_{n}.wav")) for n in range(4000)]
        window.set_running(True, determinate=False)
        window.show_review({"items": items, "listened": 4000, "examples": 30, "folders": 3})
        self.wait(window, lambda: not window.running, seconds=30)
        window.select_all_button.invoke()
        self.assertEqual(4000, len(window.tree.selection()))
        planned = [{"source": item["path"], "destination": item["path"] + ".moved", "live_tag": None}
                   for item in items]
        move_plan = {"root": self.root, "items": planned, "skipped": []}

        def apply(plan, *, cancel, progress, completed):
            moved = []
            for index, row in enumerate(plan["items"]):
                self.assertFalse(cancel())
                progress(index, len(plan["items"]), os.path.basename(row["source"]))
                completed(row["source"], row["destination"])
                moved.append({"source": row["source"], "destination": row["destination"]})
            return {"moved": moved, "failed": [], "tag_failed": [], "cancelled": False,
                    "interrupted": False, "log_path": None}

        with mock.patch.object(sound_match, "plan_suggested_moves", return_value=move_plan) as plan, \
                mock.patch.object(sound_match, "apply_suggested_moves", side_effect=apply) as applied, \
                mock.patch.object(self.dialogs, "fingerprint_automatically"):
            window.move_button.invoke()
            self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                          for child in window.winfo_children()), seconds=30)
            self.assertEqual({item["path"] for item in items},
                             {item["path"] for item in plan.call_args.args[0]})
            review = next(child for child in window.winfo_children()
                          if isinstance(child, self.dialogs.SuggestedMovesReview))
            self.wait(review, lambda: review.apply_button.cget("state") == "normal", seconds=30)
            self.assertIn("4,000 ready", review.status.get())
            review.apply_button.invoke()
            self.wait(window, lambda: not window.running, seconds=60)
            self.assertIs(move_plan, applied.call_args.args[0])
            self.assertEqual({}, window.paths)
            self.assertIn("Moved 4,000 sounds", window.status.get())
        window.close()

    def test_select_all_review_moves_updates_rows_while_batch_is_running(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        window.select_all_button.invoke()
        self.assertEqual(2, len(window.tree.selection()))
        second_started = threading.Event()
        release_second = threading.Event()
        transfer = ableton_tags.transfer_sample
        calls = []

        def pause_second(*args, **kwargs):
            calls.append(args[0])
            if len(calls) == 2:
                second_started.set()
                if not release_second.wait(20):
                    raise OSError("test timed out waiting to resume")
            return transfer(*args, **kwargs)

        try:
            with mock.patch.object(self.dialogs, "fingerprint_automatically"), \
                    mock.patch.object(ableton_tags, "transfer_sample", side_effect=pause_second):
                window.move_button.invoke()
                self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                              for child in window.winfo_children()))
                review = next(child for child in window.winfo_children()
                              if isinstance(child, self.dialogs.SuggestedMovesReview))
                self.assertEqual(2, len(review.plan["items"]))
                self.wait(review, lambda: review.apply_button.cget("state") == "normal")
                review.apply_button.invoke()
                self.wait(window, second_started.is_set)
                self.wait(window, lambda: calls[0] not in window.paths.values())
                self.tk.update()
                self.assertTrue(window.running)
                self.assertIn(calls[1], window.paths.values())
                self.assertIn("Showing 1 of 1", window.review_filters.feedback.get())
                release_second.set()
                self.wait(window, lambda: not window.running)
                self.assertEqual({}, window.paths)
                self.assertIn("Moved 2 sounds", window.status.get())
        finally:
            release_second.set()
        window.close()

    def test_move_batch_failure_keeps_problem_sound_visible(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        window.select_all_button.invoke()
        prepare = sound_match._prepare_move_tag_edit
        attempts = []

        def fail_second(path, item):
            if os.path.normcase(path) == os.path.normcase(item["destination"]):
                attempts.append(path)
                if len(attempts) == 2:
                    raise ValueError("test tag failure")
            return prepare(path, item)

        with mock.patch.object(self.dialogs, "fingerprint_automatically"), \
                mock.patch.object(sound_match, "_prepare_move_tag_edit", side_effect=fail_second):
            window.move_button.invoke()
            self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                          for child in window.winfo_children()))
            review = next(child for child in window.winfo_children()
                          if isinstance(child, self.dialogs.SuggestedMovesReview))
            self.assertEqual([], review.plan["skipped"])
            self.assertEqual(2, len(review.plan["items"]))
            second = review.plan["items"][1]
            self.wait(review, lambda: review.apply_button.cget("state") == "normal")
            review.apply_button.invoke()
            self.wait(window, lambda: not window.running)
        self.assertEqual([second["destination"]], list(window.paths.values()))
        self.assertEqual(second["destination"], attempts[1])
        self.assertTrue(os.path.isfile(second["destination"]))
        self.assertIn("Stopped because a sound needs attention", window.status.get())
        self.assertIn("test tag failure", self.showwarning.call_args.args[1])
        window.close()

    def test_category_replacement_preview_requires_explicit_consent_and_fits_minimum_size(self):
        original_scaling = float(self.tk.tk.call("tk", "scaling"))
        self.addCleanup(lambda: self.tk.tk.call("tk", "scaling", original_scaling))
        self.listen()
        items = sound_match.review(self.root)["items"]
        item = next(item for item in items if item["path"] == self.misfiled)
        ordinary = next(item for item in items if item["path"] == self.unsorted)
        ableton_tags.prepare_edit([self.misfiled], "Sounds|Strings").commit()
        plan = sound_match.plan_suggested_moves([ordinary, item], self.root)
        self.assertEqual([], plan["skipped"])
        with mock.patch.object(self.browser, "apply_moves", create=True) as apply:
            review = self.dialogs.SuggestedMovesReview(self.browser, plan)
            self.addCleanup(lambda: review.winfo_exists() and review.destroy())
            self.tk.update()
            self.assertEqual("disabled", review.apply_button.cget("state"))
            review.apply()
            apply.assert_not_called()
            self.assertTrue(review.winfo_exists())
            self.assertIn("Remove Sounds > Strings", review.details.get("1.0", "end"))
            self.assertIn("Add Drums > Kick", review.details.get("1.0", "end"))
            for scaling in (1.0, 1.5, 2.0):
                self.tk.tk.call("tk", "scaling", scaling)
                review.geometry("660x400")
                self.tk.update()
                self.assertGreater(review.tree.winfo_height(), 30)
                for control in (review.category_check, review.apply_button):
                    self.assertTrue(control.winfo_ismapped())
                    self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                         review.winfo_rootx() + review.winfo_width())
                    self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                         review.winfo_rooty() + review.winfo_height())
            review.category_check.invoke()
            self.assertEqual("normal", review.apply_button.cget("state"))
            review.category_check.invoke()
            self.assertEqual("disabled", review.apply_button.cget("state"))
            review.destroy()
            apply.assert_not_called()
            self.assertEqual({"Sounds|Strings"}, set(ableton_tags.sample_tags(self.misfiled)))
            review = self.dialogs.SuggestedMovesReview(self.browser, plan)
            self.tk.update()
            self.assertFalse(review.category_approval.get())
            review.category_check.invoke()
            review.apply_button.invoke()
            apply.assert_called_once()
            self.assertTrue(apply.call_args.args[0]["category_tag_changes_approved"])
            self.assertNotIn("category_tag_changes_approved", plan)

    def test_category_type_and_similar_reviews_filter_full_results_without_hidden_actions(self):
        for type_review in (False, True):
            with self.subTest(type_review=type_review):
                with mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
                    window = self.dialogs.ListeningWindow(self.browser, type_review=type_review)
                self.addCleanup(lambda window=window: window.winfo_exists() and window.close())
                summary = {
                    "checked": 120, "total": 120, "uncertain": 0, "issues": [], "cancelled": False,
                    "listened": 120, "folders": 1,
                    "items": [
                        {"path": os.path.join(self.root, f"sound-{index:03}.wav"),
                         "current": "One Shot folder", "kind": "Loop", "reason": "Repeated attacks",
                         "sounds_like": "Kick", "confidence": 0.9}
                        for index in range(120)
                    ],
                }
                window.set_running(True)
                window.show_review(summary)
                self.wait(window, lambda: not window.running)
                window.tree.selection_set("0", "119")
                window.review_filters.text.set("sound-119")
                window.review_filters.notify()
                self.assertEqual(("119",), window.tree.get_children())
                self.assertEqual([summary["items"][119]["path"]], window.selected_paths())
                window.tree.tk.call(window.tree.heading("sound", "command"))
                window.review_filters.text.set("")
                window.review_filters.notify()
                self.assertEqual(120, len(window.tree.get_children()))
                self.assertEqual({"0", "119"}, set(window.tree.selection()))
                window.close()
        with mock.patch.object(self.dialogs.SimilarSoundsWindow, "start"):
            window = self.dialogs.SimilarSoundsWindow(self.browser, self.misfiled)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        window.handle("done", [{"path": item["path"], "similarity": 0.9} for item in summary["items"]])
        window.review_filters.text.set("sound-119")
        window.review_filters.notify()
        self.assertEqual(("119",), window.tree.get_children())
        window.review_filters.reset()
        self.assertEqual(120, len(window.tree.get_children()))

    def test_filtered_move_preview_still_requires_consent_for_all_ready_sounds(self):
        plan = {
            "root": self.root, "skipped": [],
            "items": [
                {"source": self.misfiled, "destination": self.misfiled + ".moved",
                 "live_tag": "Drums|Kick", "category_tags_to_remove": ("Sounds|Strings",),
                 "tag_operations": (ableton_tags.TagOperation("remove", "Sounds|Strings"),
                                    ableton_tags.TagOperation("add", "Drums|Kick"))},
                {"source": self.unsorted, "destination": self.unsorted + ".moved", "live_tag": "Drums|Kick"},
            ],
        }
        with mock.patch.object(self.browser, "apply_moves", create=True) as apply:
            review = self.dialogs.SuggestedMovesReview(self.browser, plan)
            self.addCleanup(lambda: review.winfo_exists() and review.destroy())
            self.tk.update()
            review.review_filters.text.set(os.path.basename(self.unsorted))
            review.review_filters.notify()
            self.assertEqual(1, len(review.tree.get_children()))
            self.assertIn("ALL ready sounds", review.review_filters.feedback.get())
            self.assertEqual("disabled", review.apply_button.cget("state"))
            review.category_check.invoke()
            review.apply_button.invoke()
            self.assertEqual(plan["items"], apply.call_args.args[0]["items"])
            self.assertTrue(apply.call_args.args[0]["category_tag_changes_approved"])

    def test_type_review_shows_catalog_source_at_minimum_size(self):
        with mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
            window = self.dialogs.ListeningWindow(self.browser, type_review=True)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        window.geometry("660x460")
        window.set_running(True)
        window.show_review({
            "checked": 1, "total": 1, "uncertain": 0, "issues": [], "cancelled": False,
            "items": [{
                "path": self.misfiled, "current": "Loop", "kind": "One Shot",
                "reason": "One clear attack", "source_tags": (),
                "source_derived": ("Type|Loop",), "source_inherited": (), "source_hidden": (),
            }],
        })
        self.wait(window, lambda: not window.running)
        row = window.tree.get_children()[0]
        self.assertEqual("Loop (Live catalog)", window.tree.set(row, "now"))
        self.assertIn("Live catalog includes automatic tags", window.help.cget("text"))
        self.assertLessEqual(window.tree.winfo_rootx() + window.tree.winfo_width(),
                             window.winfo_rootx() + window.winfo_width())
        self.assertLessEqual(window.tree.winfo_rooty() + window.tree.winfo_height(),
                             window.winfo_rooty() + window.winfo_height())

    def type_review_window(self):
        with mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
            window = self.dialogs.ListeningWindow(self.browser, type_review=True)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        paths = (self.misfiled, self.unsorted, self.paths["hat_0.wav"])
        window.set_running(True)
        window.show_review({
            "checked": 3, "total": 3, "uncertain": 0, "issues": [], "cancelled": False,
            "items": [{"path": path, "current": "One Shot", "kind": "Loop",
                       "reason": "Repeated attacks", "source_tags": (), "source_derived": (),
                       "source_inherited": (), "source_hidden": (),
                       "identity": (os.stat(path).st_size, os.stat(path).st_mtime_ns)} for path in paths],
        })
        self.wait(window, lambda: not window.running)
        return window

    def test_category_and_type_workspace_preserves_checked_choices(self):
        window = self.type_review_window()
        row = window.tree.get_children()[0]
        window.tree.selection_set(row)
        window.check_selected()
        checked = set(window.checked_paths)
        with mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
            window.workspace_switch.invoke()
        self.tk.update()
        categories = self.browser._listening_window
        self.addCleanup(lambda: categories.winfo_exists() and categories.close())
        self.assertEqual("withdrawn", window.state())
        self.assertFalse(categories.type_review)
        self.assertFalse(categories.checked_paths)
        categories.workspace_switch.invoke()
        self.tk.update()
        self.assertEqual("withdrawn", categories.state())
        self.assertNotEqual("withdrawn", window.state())
        self.assertEqual(checked, window.checked_paths)
        window.set_running(True)
        self.assertEqual("disabled", window.workspace_switch.cget("state"))
        window.set_running(False)

    def test_similar_comparison_filters_missing_and_excluded_sounds(self):
        missing = os.path.join(self.root, "missing.wav")
        matches = [
            {"path": self.misfiled, "similarity": 1.0},
            {"path": missing, "similarity": 0.9},
            {"path": self.unsorted, "similarity": 0.8},
            {"path": self.paths["hat_0.wav"], "similarity": 0.7},
        ]
        result = self.dialogs._similar_matches(
            self.misfiled, self.root, limit=2, exclude=(self.unsorted,),
            similar=lambda *_args, **_kwargs: matches,
        )
        self.assertEqual([self.paths["hat_0.wav"]], [item["path"] for item in result])

    def test_type_review_checks_survive_audition_filters_and_only_checked_sounds_enter_batch(self):
        window = self.type_review_window()
        rows = window.tree.get_children()
        window.tree.selection_set(rows[0])
        self.tk.update()
        self.browser._audio_preview.reset_mock()
        x, y, width, height = window.tree.bbox(rows[1], "checked")
        window.tree.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
        window.tree.event_generate("<ButtonRelease-1>", x=x + width // 2, y=y + height // 2)
        self.tk.update()
        first_checked = window.paths[rows[1]]
        self.assertEqual({first_checked}, window.checked_paths)
        self.assertEqual((rows[0],), window.tree.selection())
        self.browser._audio_preview.play.assert_not_called()
        window.tree.selection_set(rows[2])
        self.tk.update()
        self.assertEqual({first_checked}, window.checked_paths)
        self.assertEqual([window.paths[rows[2]]], window.selected_paths())
        self.browser._audio_preview.play.assert_called_with(window.paths[rows[2]], allow_default_player=False)
        window.check_selected()
        checked = {first_checked, window.paths[rows[2]]}
        self.assertEqual(checked, window.checked_paths)
        window.review_filters.text.set(os.path.basename(window.paths[rows[0]]))
        window.review_filters.notify()
        self.tk.update()
        self.assertEqual(checked, window.checked_paths)
        self.assertEqual(1, len(window.tree.get_children()))
        self.assertEqual("normal", window.move_button.cget("state"))
        self.assertIn("2 checked", window.check_status.get())
        for tag_only in (False, True):
            with mock.patch.object(window, "start", return_value=True) as start, \
                    mock.patch("sample_types.plan_choices", return_value={"items": []}) as plan:
                window._review_choices(tag_only=tag_only)
                start.call_args.args[0]()
                self.assertEqual(checked, {item["path"] for item in plan.call_args.args[0]})
                self.assertEqual(tag_only, plan.call_args.kwargs["tag_only"])
            window.set_running(False)
            self.assertEqual(checked, window.checked_paths)
        window.check_shown()
        self.assertEqual(set(window.paths.values()), window.checked_paths)
        window.clear_checks()
        self.assertEqual(set(), window.checked_paths)
        self.assertEqual("disabled", window.move_button.cget("state"))
        self.assertEqual("disabled", window.tag_button.cget("state"))

    def test_type_review_cancel_keeps_checks_and_partial_completion_clears_only_successes(self):
        window = self.type_review_window()
        window.check_shown()
        checked = set(window.checked_paths)
        plan = sample_types.plan_choices(list(window.items.values()), self.root, tag_only=False)
        self.assertTrue(plan["items"])
        window.handle("move_plan", plan)
        self.tk.update()
        preview = next(child for child in window.winfo_children()
                       if isinstance(child, self.dialogs.SuggestedMovesReview))
        self.wait(preview, lambda: preview._rows_ready)
        self.assertEqual("disabled", window.move_button.cget("state"))
        preview.destroy()
        self.tk.update()
        self.assertEqual(checked, window.checked_paths)
        self.assertEqual("normal", window.move_button.cget("state"))
        first, failed, unstarted = tuple(window.paths.values())
        window.finish_moves({
            "moved": [{"source": first, "destination": os.path.join(self.root, "moved.wav")}],
            "tagged": [], "failed": [{"source": failed, "destination": failed, "error": "Locked"}],
            "tag_failed": [], "cancelled": True, "interrupted": False,
        })
        self.assertEqual({failed, unstarted}, window.checked_paths)
        self.assertEqual({failed, unstarted}, set(window.paths.values()))
        self.assertIn("2 checked", window.check_status.get())
        window.set_running(False)
        window.handle("failed", OSError("Preview could not finish"))
        self.assertEqual({failed, unstarted}, window.checked_paths)

    def test_type_review_check_controls_fit_minimum_size_at_multiple_scales(self):
        original_scale = float(self.tk.tk.call("tk", "scaling"))
        try:
            for scale in (1.0, 1.333333, 2.0):
                self.tk.tk.call("tk", "scaling", scale)
                window = self.type_review_window()
                window.geometry("660x520")
                self.tk.update()
                for button in (window.check_shown_button, window.clear_checks_button,
                               window.select_all_button, window.play_button, window.play_stop_button,
                               window.move_button, window.tag_button, window.like_button,
                               window.close_button, window.workspace_switch):
                    self.assertTrue(button.winfo_ismapped())
                    self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                    self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                         window.winfo_rootx() + window.winfo_width())
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                         window.winfo_rooty() + window.winfo_height())
                self.assertGreater(window.tree.winfo_height(), 40)
                window.close()
        finally:
            self.tk.tk.call("tk", "scaling", original_scale)

    def test_type_review_sorts_every_column_by_clicking_its_heading(self):
        with mock.patch.object(self.dialogs.ListeningWindow, "start_review"):
            window = self.dialogs.ListeningWindow(self.browser, type_review=True)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        window.geometry("1100x600")
        summary = {
            "checked": 120, "total": 120, "uncertain": 0, "issues": [], "cancelled": False,
            "items": [
                {"path": os.path.join(self.root, f"sound-{index:03}.wav"),
                 "current": "One Shot folder",
                 "kind": "One Shot" if index % 3 else "Loop",
                 "reason": "Single fading hit" if index % 5 else "Repeated attacks"}
                for index in range(120, 0, -1)
            ],
        }
        window.set_running(True)
        window.show_review(summary)
        self.wait(window, lambda: not window.running)
        window.focus_force()
        self.tk.update()
        tree = window.tree
        selected = tree.get_children()[30]
        tree.selection_set(selected)
        chosen = window.paths[selected]
        click_time = (int(time.monotonic() * 1000) + 1000) & 0xffffffff
        for column in tree["columns"]:
            with self.subTest(column=column):
                row = tree.get_children()[0]
                tree.see(row)
                self.tk.update()
                x, _y, width, _height = tree.bbox(row, column)
                x += width // 2
                y = 8
                self.assertEqual("heading", tree.identify_region(x, y))
                for reverse in (False, True):
                    tree.yview_moveto(1)
                    tree.event_generate("<Motion>", x=x, y=y)
                    tree.event_generate("<ButtonPress-1>", x=x, y=y, time=click_time)
                    self.tk.update()
                    tree.event_generate("<ButtonRelease-1>", x=x, y=y, time=click_time + 50)
                    click_time += 100
                    self.tk.update()
                    values = [tree.set(row, column) for row in tree.get_children()]
                    self.assertEqual(sorted(values, key=str.casefold, reverse=reverse), values)
                    self.assertFalse(window.checked_paths)
                    self.assertEqual([], self.browser.played)
                    self.assertEqual((selected,), tree.selection())
                    self.assertEqual([chosen], window.selected_paths())
                    self.assertTrue(
                        tree.heading(column, "text").endswith("v" if reverse else "^"),
                        f"Heading {tree.heading(column, 'text')!r}; reverse={reverse}; "
                        f"focus={window.focus_displayof()}; row={tree.identify_row(y)!r}; "
                        f"column={tree.identify_column(x)}",
                    )
                    self.assertIn("Sorted by", window.status.get())
                    self.assertEqual(0.0, tree.yview()[0])
                    if column == "now":
                        self.assertIn("All 120 suggestions have the same value: One Shot folder",
                                      window.status.get())
        tree.see(tree.get_children()[0])
        self.tk.update()
        x, _y, width, _height = tree.bbox(tree.get_children()[0], "#0")
        for direction in ("first", "last"):
            tree.event_generate("<Motion>", x=x + width // 2, y=8)
            tree.event_generate("<ButtonPress-1>", x=x + width // 2, y=8, time=click_time)
            self.tk.update()
            tree.event_generate(
                "<ButtonRelease-1>", x=x + width // 2, y=8, time=click_time + 50,
            )
            click_time += 1000
            self.tk.update()
            self.assertIn(f"marked sounds {direction}", window.status.get())
            self.assertEqual([chosen], window.selected_paths())

    def test_category_type_override_shows_exact_changes_and_requires_consent_at_minimum_size(self):
        scaling = self.tk.tk.call("tk", "scaling")
        self.addCleanup(self.tk.tk.call, "tk", "scaling", scaling)
        self.listen()
        item = next(item for item in sound_match.review(self.root)["items"] if item["path"] == self.misfiled)
        ableton_tags.prepare_edit([self.misfiled], "Type|Loop").commit()
        ableton_tags.prepare_edit([self.misfiled], "Sounds|Strings").commit()
        plan = sound_match.plan_suggested_moves([item], self.root)
        review = self.dialogs.SuggestedMovesReview(self.browser, plan)
        self.addCleanup(lambda: review.winfo_exists() and review.destroy())
        review.geometry("660x400")
        self.tk.update()
        row = review.tree.get_children()[0]
        self.assertIn("Remove Type > Loop", review.tree.set(row, "tag"))
        details = review.details.get("1.0", "end")
        self.assertIn("Remove Type > Loop", details)
        self.assertIn("Add Type > One Shot", details)
        self.assertIn("Add Drums > Kick", details)
        self.assertGreater(review.tree.winfo_height(), 30)
        self.assertTrue(review.apply_button.winfo_ismapped())
        self.assertEqual("disabled", review.apply_button.cget("state"))
        self.assertFalse(review.category_approval.get())
        for value in (1.0, 1.5, 2.0):
            self.tk.tk.call("tk", "scaling", value)
            review.geometry("660x400")
            self.tk.update()
            self.assertGreater(review.tree.winfo_height(), 30)
            for control in (review.category_check, review.apply_button):
                self.assertTrue(control.winfo_ismapped())
                self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                     review.winfo_rootx() + review.winfo_width())
                self.assertLessEqual(control.winfo_rooty() + control.winfo_height(),
                                     review.winfo_rooty() + review.winfo_height())
        with mock.patch.object(self.browser, "apply_moves", create=True) as apply:
            review.apply()
            apply.assert_not_called()
            review.category_check.invoke()
            self.assertEqual("normal", review.apply_button.cget("state"))
            review.apply_button.invoke()
            self.assertTrue(apply.call_args.args[0]["type_tag_changes_approved"])
            self.assertTrue(apply.call_args.args[0]["category_tag_changes_approved"])
            self.assertNotIn("type_tag_changes_approved", plan)
        self.assertTrue(os.path.isfile(self.misfiled))

    def test_multiple_sidecars_allow_selected_moves_at_minimum_size(self):
        self.listen()
        ableton_tags.prepare_edit([self.paths["kick_0.wav"]], "Drums|Kick").commit()
        info = os.path.join(self.root, "Samples", "One-Shots", "Kicks", "Ableton Folder Info")
        original = next(os.path.join(info, name) for name in os.listdir(info) if name.endswith(".xmp"))
        shutil.copyfile(original, os.path.join(info, "another.xmp"))
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        with mock.patch.object(self.dialogs, "fingerprint_automatically"):
            window.select_all_button.invoke()
            window.move_button.invoke()
            self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                          for child in window.winfo_children()))
            review = next(child for child in window.winfo_children()
                          if isinstance(child, self.dialogs.SuggestedMovesReview))
            self.assertEqual([], review.plan["skipped"])
            self.assertEqual(2, len(review.plan["items"]))
            review.geometry("660x400")
            self.tk.update()
            self.wait(review, lambda: review.apply_button.cget("state") == "normal")
            self.assertTrue(review.apply_button.winfo_ismapped())
            self.assertGreaterEqual(review.apply_button.winfo_height(), review.apply_button.winfo_reqheight())
            review.apply_button.invoke()
            self.wait(window, lambda: not window.running)
            self.assertEqual([], list(window.paths.values()))
            self.assertFalse(os.path.isfile(self.misfiled))
            self.assertFalse(os.path.isfile(self.unsorted))
            self.assertIn("2", window.status.get())

    def test_move_batch_stop_keeps_unstarted_sound_visible(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        window.geometry("660x460")
        window.select_all_button.invoke()
        first_done = threading.Event()
        release = threading.Event()
        actual_apply = sound_match.apply_suggested_moves

        def pause_after_first(plan, *, cancel, progress, completed):
            def after_move(source, destination):
                completed(source, destination)
                first_done.set()
                if not release.wait(20):
                    raise OSError("test timed out waiting to resume")
            return actual_apply(plan, cancel=cancel, progress=progress, completed=after_move)

        try:
            with mock.patch.object(self.dialogs, "fingerprint_automatically"), \
                    mock.patch.object(sound_match, "apply_suggested_moves", side_effect=pause_after_first):
                window.move_button.invoke()
                self.wait(window, lambda: any(isinstance(child, self.dialogs.SuggestedMovesReview)
                                              for child in window.winfo_children()))
                review = next(child for child in window.winfo_children()
                              if isinstance(child, self.dialogs.SuggestedMovesReview))
                unstarted = review.plan["items"][1]["source"]
                self.wait(review, lambda: review.apply_button.cget("state") == "normal")
                review.apply_button.invoke()
                self.wait(window, first_done.is_set)
                self.wait(window, lambda: len(window.paths) == 1)
                self.assertTrue(window.stop_button.winfo_ismapped())
                window.stop_button.invoke()
                release.set()
                self.wait(window, lambda: not window.running)
                self.assertEqual([unstarted], list(window.paths.values()))
                self.assertTrue(os.path.isfile(unstarted))
                self.assertIn("Stopped; unstarted sounds remain", window.status.get())
        finally:
            release.set()
        window.close()

    def test_large_review_prepares_results_in_cancellable_batches(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.wait(window, lambda: not window.running)
        item = next(iter(window.items.values()))
        previous = set(window.paths.values())
        summary = {"items": [dict(item) for _ in range(350)], "listened": 350, "examples": 30, "folders": 3}
        window.stop_event.clear()
        window.set_running(True, determinate=False)
        window.show_review(summary)
        self.assertTrue(window.running)
        self.assertEqual(100, len(window.tree.get_children()))
        self.assertIn("100 of 350", window.status.get())
        window.stop()
        self.wait(window, lambda: not window.running)
        self.assertGreaterEqual(len(window.tree.get_children()), 100)
        self.assertTrue(previous.issubset(set(window.paths.values())))
        self.assertIn("Stopped preparing results", window.status.get())
        window.close()

    def test_failed_scope_change_keeps_previous_results_and_selection(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.review_whole_library(window)
        original = dict(window.paths)
        selected = next(iter(original))
        window.tree.selection_set(selected)
        with mock.patch.object(sound_match, "review", side_effect=OSError("read failed")):
            window.change_scope()
            self.wait(window, lambda: not window.running)
        self.assertEqual(original, window.paths)
        self.assertEqual((selected,), window.tree.selection())
        self.assertIn("read failed", window.status.get())
        window.close()

    def test_matching_controls_fit_minimum_at_high_dpi(self):
        self.listen()
        window = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        self.wait(window, lambda: not window.running)
        original = float(self.tk.tk.call("tk", "scaling"))
        try:
            for scale in (1.0, 1.5, 2.0):
                with self.subTest(scale=scale):
                    self.tk.tk.call("tk", "scaling", scale)
                    window.geometry("660x460")
                    self.tk.update()
                    for button in (window.play_button, window.play_stop_button, window.move_button,
                                   window.like_button, window.select_all_button):
                        self.assertTrue(button.winfo_ismapped())
                        self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                        self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                             window.winfo_rootx() + window.winfo_width())
                    self.assertGreaterEqual(window.heading.winfo_width(), window.heading.winfo_reqwidth())
                    self.assertGreater(window.tree.winfo_height(), 30)
                    self.assertGreaterEqual(window.waveform.canvas.winfo_height(), 30)
        finally:
            self.tk.tk.call("tk", "scaling", original)
        window.close()

    def test_import_and_organize_completion_fingerprint_new_indexed_sounds(self):
        from job_progress import JobOutcome, JobResult
        from tab_import import ImportTab
        from tab_organize import OrganizeTab

        self.automatic()
        self.listen()
        for panel_class, method, operation, filename in (
            (ImportTab, "handle_pipeline_completion", "Import", "kick_imported.wav"),
            (OrganizeTab, "handle_execution_complete", "Organization", "kick_organized.wav"),
        ):
            with self.subTest(operation=operation):
                path = self.add("Kicks", filename)
                panel = mock.MagicMock()
                panel.winfo_toplevel.return_value = self.tk
                panel.active_sorter = None
                with mock.patch("tab_matrix.rescan_suggestions"), \
                        mock.patch("tab_import.messagebox.showinfo"), \
                        mock.patch("tab_organize.messagebox.showinfo"):
                    getattr(panel_class, method)(
                        panel, JobResult(operation, JobOutcome.COMPLETED, processed=1, succeeded=1, total=1)
                    )
                job = self.dialogs.active_job()
                self.assertIsNotNone(job)
                self.wait(self.browser, self.finished(job))
                self.assertTrue(sound_match.is_fingerprinted(path))

    def test_import_completion_respects_paused_fingerprinting(self):
        from job_progress import JobOutcome, JobResult
        from tab_import import ImportTab

        self.automatic()
        self.dialogs.pause_automatic()
        panel = mock.MagicMock()
        panel.winfo_toplevel.return_value = self.tk
        panel.active_sorter = None
        with mock.patch("tab_matrix.rescan_suggestions"), mock.patch("tab_import.messagebox.showinfo"):
            ImportTab.handle_pipeline_completion(panel, JobResult("Import", JobOutcome.COMPLETED))
        self.assertIsNone(self.dialogs.active_job())
        self.assertEqual("paused", self.dialogs.automatic_state())

    def test_stop_pauses_until_resumed_and_keeps_finished_work(self):
        self.automatic()
        slow = []

        class SlowListener(FakeListener):
            def fingerprint(self, path):
                slow.append(path)
                time.sleep(0.02)
                return super().fingerprint(path)

        with mock.patch.object(sound_match, "Listener", SlowListener):
            self.dialogs.fingerprint_automatically(self.browser)
            window = self.dialogs.ListeningWindow(self.browser)
            self.assertTrue(window.running)
            self.wait(window, lambda: len(slow) >= 3)
            window.stop_button.invoke()
            self.assertEqual("disabled", str(window.stop_button.cget("state")))
            self.wait(window, lambda: not window.running)
            self.assertIn("paused", window.status.get())
            saved = len(sound_match._fingerprints(self.root)[0])
            self.assertGreater(saved, 0)
            self.assertLess(saved, 26)
            checked, total = sound_match.listening_counts(self.root)
            self.assertIn(f"{checked:,} of {total:,} sounds have been checked so far", window.status.get())
            # A later scan doesn't restart paused work; Resume does.
            self.assertEqual("paused", self.dialogs.fingerprint_automatically(self.browser))
            self.assertEqual("Resume fingerprinting", window.action_button.cget("text"))
            window.action_button.invoke()
            self.assertTrue(window.running)
            self.wait(window, lambda: not window.running and not self.dialogs.active_job().alive())
        done, total = sound_match.listening_counts(self.root)
        self.assertEqual(done, total)
        self.assertIn("suggested categories", window.status.get())
        window.close()

    def test_closing_the_window_keeps_fingerprinting_and_reopening_follows_it(self):
        self.automatic()
        gate = threading.Event()
        self.addCleanup(gate.set)

        class GatedListener(FakeListener):
            def fingerprint(self, path):
                if len(FakeListener.calls) >= 3:
                    gate.wait(10)
                return super().fingerprint(path)

        progress_line = lambda: self.dialogs.sound_matching_state(False)[1] or ""
        with mock.patch.object(sound_match, "Listener", GatedListener):
            self.dialogs.fingerprint_automatically(self.browser)
            job = self.dialogs.active_job()
            window = self.dialogs.ListeningWindow(self.browser)
            self.wait(window, lambda: "close this window" in window.status.get())
            window.close()
            self.assertFalse(job.stop_event.is_set())
            self.assertTrue(job.alive())
            self.assertEqual(self.dialogs.SOUND_MATCHING_LABEL, self.dialogs.sound_matching_state(False)[0])
            self.assertTrue(progress_line().startswith("Fingerprinting sounds: "))
            self.assertIn("running", self.dialogs.fingerprint_summary()[1])
            # A scan that ends mid-run queues one more run instead of starting a second one.
            self.assertEqual("running", self.dialogs.fingerprint_automatically(self.browser))
            # Nobody reads the queue; progress must not pile up there.
            self.assertLessEqual(job.results.qsize(), 1)
            window = self.dialogs.ListeningWindow(self.browser)
            self.assertTrue(window.running)
            gate.set()
            self.wait(window, lambda: not window.running and self.dialogs.active_job() is not job
                      and not self.dialogs.active_job().alive())
        self.assertFalse(job.stop_event.is_set())
        self.assertEqual(sound_match.listening_counts(self.root)[1], sound_match.listening_counts(self.root)[0])
        self.wait(window, lambda: "suggested categories" in window.status.get())
        window.close()
        self.assertIsNone(self.dialogs.sound_matching_state(False)[1])

    def test_download_then_fingerprint_when_the_model_is_missing(self):
        self.automatic()
        ready = []
        with mock.patch.object(sound_match, "model_ready", lambda: bool(ready)), \
                mock.patch.object(sound_match, "download_model",
                                  side_effect=lambda progress, cancel: (progress(5, 10), ready.append(1))):
            self.assertEqual("no-model", self.dialogs.fingerprint_automatically(self.browser))
            line, action, _busy = self.dialogs.fingerprint_summary()
            self.assertIn("one-time 37 MB download", line)
            self.assertEqual("Download model (37 MB)", self.dialogs.FINGERPRINT_ACTIONS[action])
            self.dialogs.fingerprint_action(self.browser, action)
            self.wait(self.browser, lambda: self.dialogs.active_job().kind == "listen"
                      and not self.dialogs.active_job().alive())
        done, total = sound_match.listening_counts(self.root)
        self.assertEqual(done, total)

    def test_similar_window_lists_matches_and_edits_tags_together(self):
        self.listen()
        window = self.dialogs.SimilarSoundsWindow(self.browser, self.paths["hat_0.wav"], limit=5)
        self.wait(window, lambda: not window.running)
        names = [window.tree.set(item, "sound") for item in window.tree.get_children()]
        self.assertEqual(5, len(names))
        self.assertTrue(all(name.startswith("hat") for name in names), names)
        self.assertTrue(all(window.tree.set(item, "match").endswith("%") for item in window.tree.get_children()))
        example = self.paths["hat_0.wav"]
        self.assertEqual(example, window.original_preview.waveform._path)
        self.assertNotIn(example, window.paths.values())
        self.assertTrue(window.original_preview.winfo_ismapped())
        window.original_preview.play_button.invoke()
        self.assertEqual(example, self.browser.played[-1])
        window.select_all_button.invoke()
        self.assertEqual(5, len(window.tree.selection()))
        window.tree.selection_set(window.tree.get_children()[0])
        window.tree.focus_force()
        window.tree.event_generate("<Control-a>")
        self.tk.update()
        self.assertEqual(5, len(window.tree.selection()))
        self.assertTrue(window.tree.bind("<Command-a>"))
        window.tree.selection_set(window.tree.get_children()[:2])
        window.edit_tags()
        self.assertEqual(2, len(self.browser.batches[0]))
        window.close()

    def test_similar_comparison_and_long_status_fit_at_minimum_size(self):
        self.listen()
        window = self.dialogs.SimilarSoundsWindow(self.browser, self.paths["hat_0.wav"], limit=5)
        self.addCleanup(lambda: window.winfo_exists() and window.close())
        window.geometry("560x380")
        self.wait(window, lambda: not window.running)
        window.status.set("Auto-play failed: this sound could not be played. "
                          "Choose Play sound to try again in your default player.")
        self.tk.update()
        for widget in (window.original_preview, window.original_preview.waveform.canvas,
                       window.waveform.canvas, window.status_label, window.tree):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 window.winfo_rootx() + window.winfo_width())
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                 window.winfo_rooty() + window.winfo_height())
        self.assertGreaterEqual(window.status_label.winfo_height(), window.status_label.winfo_reqheight())
        self.assertGreaterEqual(window.tree.winfo_height(), 70)
        for geometry in ("560x380", "820x520"):
            window.geometry(geometry)
            self.tk.update()
            original = window.original_preview.waveform.canvas
            selected = window.waveform.canvas
            self.assertEqual((selected.winfo_width(), selected.winfo_height()),
                             (original.winfo_width(), original.winfo_height()))
            self.assertEqual(selected.winfo_rootx(), original.winfo_rootx())
            self.assertGreaterEqual(window.select_all_button.winfo_height(),
                                    window.select_all_button.winfo_reqheight())
            self.assertGreaterEqual(window.select_all_button.winfo_width(),
                                    window.select_all_button.winfo_reqwidth())

    def test_select_all_fits_while_similar_results_are_loading(self):
        self.listen()
        release = threading.Event()
        with mock.patch.object(sound_match, "similar", side_effect=lambda *a, **k: (
                release.wait(5) and [])):
            window = self.dialogs.SimilarSoundsWindow(self.browser, self.paths["hat_0.wav"], limit=5)
            try:
                window.geometry("560x380")
                self.tk.update()
                self.assertTrue(window.running)
                self.assertTrue(window.progress.winfo_ismapped())
                button = window.select_all_button
                self.assertGreaterEqual(button.winfo_height(), button.winfo_reqheight())
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
            finally:
                release.set()
                self.wait(window, lambda: not window.running)
                window.close()

    def test_sound_review_windows_autoplay_arrow_selection_and_stop_for_multiple(self):
        self.listen()
        for kind in ("folders", "similar"):
            with self.subTest(kind=kind):
                if kind == "folders":
                    window = self.dialogs.ListeningWindow(self.browser)
                else:
                    window = self.dialogs.SimilarSoundsWindow(self.browser, self.paths["hat_0.wav"], limit=5)
                self.addCleanup(lambda window=window: window.winfo_exists() and window.close())
                self.wait(window, lambda: not window.running)
                if kind == "folders":
                    self.review_whole_library(window)
                self.tk.update()
                tree = window.tree
                rows = tree.get_children()
                self.assertGreaterEqual(len(rows), 2)
                preview = self.browser._audio_preview
                preview.reset_mock()
                tree.focus(rows[0])
                tree.focus_force()
                self.tk.update()
                bounds = tree.bbox(rows[0], "sound")
                tree.event_generate("<Button-1>", x=bounds[0] + 5, y=bounds[1] + 5)
                tree.event_generate("<ButtonRelease-1>", x=bounds[0] + 5, y=bounds[1] + 5)
                self.tk.update()
                preview.play.assert_called_with(window.paths[rows[0]], allow_default_player=False)
                tree.event_generate("<Down>")
                self.tk.update()
                self.assertEqual((rows[1],), tree.selection())
                preview.play.assert_called_with(window.paths[rows[1]], allow_default_player=False)
                tree.event_generate("<Up>")
                self.tk.update()
                self.assertEqual((rows[0],), tree.selection())
                preview.play.assert_called_with(window.paths[rows[0]], allow_default_player=False)
                self.assertEqual(3, preview.play.call_count)
                preview.set_status_handler.assert_called_with(window.status.set)
                preview.set_status_handler.call_args.args[0]("Playback failed: output disconnected")
                self.assertIn("output disconnected", window.status.get())
                tree.selection_set(rows[:2])
                self.tk.update()
                preview.stop.assert_called()
                self.assertEqual(3, preview.play.call_count)
                preview.play.side_effect = OSError("Preview unavailable")
                tree.selection_set(rows[0])
                self.tk.update()
                self.assertIn("Auto-play failed: Preview unavailable", window.status.get())
                preview.play.side_effect = None
                window.close()

    def test_returning_to_sound_review_can_play_same_selected_sound(self):
        self.listen()
        folders = self.dialogs.ListeningWindow(self.browser)
        self.addCleanup(lambda: folders.winfo_exists() and folders.close())
        self.wait(folders, lambda: not folders.running)
        self.tk.update()
        row = folders.tree.get_children()[0]
        bounds = folders.tree.bbox(row, "sound")
        folders.tree.event_generate("<Button-1>", x=bounds[0] + 5, y=bounds[1] + 5)
        folders.tree.event_generate("<ButtonRelease-1>", x=bounds[0] + 5, y=bounds[1] + 5)
        self.tk.update()
        preview = self.browser._audio_preview
        original = folders.paths[row]
        preview.play.assert_called_with(original, allow_default_player=False)
        similar = self.dialogs.SimilarSoundsWindow(self.browser, self.paths["hat_0.wav"], limit=5)
        self.addCleanup(lambda: similar.winfo_exists() and similar.close())
        self.wait(similar, lambda: not similar.running)
        similar.tree.selection_set(similar.tree.get_children()[1])
        self.tk.update()
        self.assertNotEqual(original, preview.play.call_args.args[0])
        folders.tree.event_generate("<Button-1>", x=bounds[0] + 5, y=bounds[1] + 5)
        folders.tree.event_generate("<ButtonRelease-1>", x=bounds[0] + 5, y=bounds[1] + 5)
        self.tk.update()
        preview.play.assert_called_with(original, allow_default_player=False)
        similar.close()
        folders.close()


if __name__ == "__main__":
    unittest.main()
