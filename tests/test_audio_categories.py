import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np
import soundfile

import ableton_tags
import audio_categories
import library_jobs
import sorter_engine
import sound_match
import sample_types


class AudioCategoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.library = self.base / "Library"
        self.incoming = self.base / "Incoming"
        self.library.mkdir()
        self.incoming.mkdir()
        self.vectors = np.eye(sound_match.DIMENSIONS, dtype=np.float32)[:3]
        self.calls = []
        self.by_path = {}
        self.labels = ["Kicks", "Snares", "Hi-Hats"]
        references = {
            sound_match.ONE_SHOT: (self.labels, self.vectors),
            sound_match.LOOP: (["Drums & Percussion", "Bass & Low End", "Vocals"], self.vectors),
        }
        fixture = self

        class Listener:
            def fingerprint(self, path):
                fixture.calls.append(path)
                return fixture.by_path[path]

        for target, name, value in (
            (sorter_engine, "ASSET_INDEX_FILE", str(self.base / "assets.db")),
            (sorter_engine, "CONFIG_FILE", str(self.base / "config.json")),
            (sorter_engine, "MOVE_LOG_DIR", str(self.base / "moves")),
            (sorter_engine, "DRUM_KEYWORDS", sorter_engine._default_config()["DRUM_KEYWORDS"]),
            (sorter_engine, "RULE_METADATA", {}),
            (sorter_engine, "LOOP_LAYOUT", ["role"]),
            (sorter_engine, "LOOP_ROLE_HINTS", {}),
            (library_jobs, "coordinator", library_jobs.LibraryJobCoordinator(self.base / "jobs.lock")),
            (sound_match, "Listener", Listener),
            (sound_match, "runtime_problem", lambda: None),
            (sound_match, "model_ready", lambda: True),
            (audio_categories, "load_references", lambda: (references, self.reference_hash())),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def reference_hash():
        import hashlib
        return hashlib.sha256(audio_categories.reference_path().read_bytes()).hexdigest()

    def audio(self, name, *, label=0, directory=None, tags=()):
        path = (directory or self.incoming) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        time = np.arange(8000) / 8000
        soundfile.write(path, np.sin(2 * np.pi * 100 * time) * np.exp(-time * 20), 8000)
        self.by_path[str(path)] = self.vectors[label]
        for tag in tags:
            ableton_tags.prepare_edit([str(path)], tag).commit()
        return path

    def run_sort(self, *, preview=True, copy=True, approved=None, status=None):
        finished = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(self.incoming), str(self.library),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            status or (lambda _update: None), lambda *_args: finished.set(),
            preview_only=preview, copy_mode=copy, approved_plan=approved,
            smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(finished.wait(20))
        worker.worker_thread.join(20)
        self.assertFalse(worker.worker_thread.is_alive())
        self.assertEqual([], worker.operation_errors)
        return worker

    def cache(self, path, vector):
        info = path.stat()
        connection = sound_match._connect()
        try:
            with connection:
                connection.execute("INSERT OR REPLACE INTO fingerprints VALUES (?, ?, ?, ?)",
                                   (str(path), info.st_size, info.st_mtime_ns, vector.tobytes()))
        finally:
            connection.close()

    def test_audio_not_builtin_filename_rules_chooses_category_and_approved_copy_reuses_fingerprint(self):
        path = self.audio("kick.wav", label=1)
        preview = self.run_sort()
        record = preview.operation_plan[0]
        self.assertIn(os.path.join("One-Shots", "Snares"), record["destination_path"])
        self.assertEqual("audio_category", record["reason"])
        self.assertEqual([str(path)], self.calls)
        applied = self.run_sort(preview=False, approved=preview.reviewed_plan)
        self.assertEqual([str(path)], self.calls)
        self.assertEqual(1, applied.stats["Cached sound fingerprints reused"])
        self.assertEqual(1, applied.successful_files)
        destination = Path(record["destination_path"])
        self.assertEqual(path.read_bytes(), destination.read_bytes())
        self.assertFalse(ableton_tags.sample_tags(str(destination)))
        self.assertTrue(sound_match.is_fingerprinted(str(destination), known=sound_match.fingerprinted_paths()))

    def test_parallel_category_analysis_keeps_serial_plan_and_collision_order(self):
        first = self.audio("plain.wav", directory=self.incoming / "a")
        explicit = self.audio("plain.wav", directory=self.incoming / "b", tags=("Drums|Kick",))
        second = self.audio("plain.wav", directory=self.incoming / "c")
        for path, suffix in ((explicit, b"explicit"), (second, b"different")):
            with path.open("ab") as handle:
                handle.write(suffix)
        with mock.patch.object(os, "cpu_count", return_value=4):
            serial = self.run_sort()
        connection = sound_match._connect()
        try:
            with connection:
                connection.execute("DELETE FROM fingerprints")
        finally:
            connection.close()

        barrier = threading.Barrier(2)
        finished_second = threading.Event()
        fixture = self

        class ParallelListener:
            def fingerprint(self, path):
                barrier.wait(timeout=10)
                if path == str(first):
                    if not finished_second.wait(10):
                        raise RuntimeError("Second analysis did not finish")
                else:
                    finished_second.set()
                return fixture.by_path[path]

        with (mock.patch.object(os, "cpu_count", return_value=16),
              mock.patch.object(sound_match, "Listener", ParallelListener)):
            parallel = self.run_sort()
        self.assertTrue(finished_second.is_set())
        self.assertEqual(serial.reviewed_plan, parallel.reviewed_plan)
        self.assertEqual([str(first), str(explicit), str(second)],
                         [record["source"] for record in parallel.operation_plan])
        self.assertEqual(3, len({record["destination_path"] for record in parallel.operation_plan}))
        with mock.patch.object(os, "cpu_count", return_value=16):
            applied = self.run_sort(preview=False, approved=serial.reviewed_plan)
        self.assertEqual(3, applied.successful_files)
        for record in applied.operation_plan:
            self.assertEqual(Path(record["source"]).read_bytes(),
                             Path(record["destination_path"]).read_bytes())

    def test_changed_audio_during_parallel_category_analysis_aborts_import(self):
        path = self.audio("plain.wav")
        clear = self.audio("clear.wav", tags=("Drums|Kick",))
        fixture = self

        class ChangingListener:
            def fingerprint(self, source):
                with open(source, "ab") as handle:
                    handle.write(b"changed")
                return fixture.by_path[source]

        with mock.patch.object(sound_match, "Listener", ChangingListener):
            finished = threading.Event()
            worker = sorter_engine.ParallelLibrarySorter(
                str(self.incoming), str(self.library),
                SimpleNamespace(after=lambda _delay, callback: callback()),
                lambda _update: None, lambda *_args: finished.set(),
                copy_mode=True, smart_learning_enabled=False,
            )
            worker.start_parallel_sort()
            self.assertTrue(finished.wait(20))
            worker.worker_thread.join(20)
        self.assertTrue(worker.operation_errors)
        self.assertEqual("planning", worker.operation_errors[0]["operation"])
        self.assertTrue(path.is_file() and clear.is_file())
        self.assertFalse(worker._completed_plan_sources)
        self.assertFalse(any(self.library.rglob("*.wav")))

    def test_stopping_parallel_analysis_waits_for_workers_and_moves_nothing(self):
        paths = [self.audio(f"plain{number}.wav") for number in range(2)]
        both_started, release, finished = threading.Event(), threading.Event(), threading.Event()
        lock = threading.Lock()
        calls = []
        fixture = self

        class WaitingListener:
            def fingerprint(self, path):
                with lock:
                    calls.append(path)
                    if len(calls) == 2:
                        both_started.set()
                if not release.wait(10):
                    raise RuntimeError("Analysis was not released")
                return fixture.by_path[path]

        worker = sorter_engine.ParallelLibrarySorter(
            str(self.incoming), str(self.library),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _update: None, lambda *_args: finished.set(),
            copy_mode=True, smart_learning_enabled=False,
        )
        try:
            with (mock.patch.object(os, "cpu_count", return_value=16),
                  mock.patch.object(sound_match, "Listener", WaitingListener)):
                worker.start_parallel_sort()
                self.assertTrue(both_started.wait(10))
                worker.cancel()
                self.assertFalse(finished.wait(0.1))
                self.assertIsNone(library_jobs.coordinator.claim("another job"))
                release.set()
                self.assertTrue(finished.wait(20))
                worker.worker_thread.join(20)
        finally:
            release.set()
        self.assertTrue(worker.cancel_event.is_set())
        self.assertFalse(worker.operation_plan)
        self.assertTrue(all(path.is_file() for path in paths))
        self.assertFalse(any(self.library.rglob("*.wav")))

    def test_parallel_category_failure_leaves_only_failed_sound_for_review(self):
        good = self.audio("good.wav")
        bad = self.audio("bad.wav")
        fixture = self

        class FailingListener:
            def fingerprint(self, path):
                if path == str(bad):
                    raise ValueError("Decoder failed")
                return fixture.by_path[path]

        with (mock.patch.object(os, "cpu_count", return_value=16),
              mock.patch.object(sound_match, "Listener", FailingListener)):
            worker = self.run_sort(preview=False)
        self.assertTrue(good.is_file())
        self.assertTrue(bad.is_file())
        self.assertEqual(1, worker.successful_files)
        self.assertEqual("audio_category_unavailable", worker.skipped_records[0]["reason"])
        self.assertIn("Decoder failed", worker.skipped_records[0]["detail"])

    def test_uncertain_sound_is_not_moved_or_counted_as_a_success(self):
        from job_progress import format_job_summary
        self.incoming = self.library
        path = self.audio("kick.wav")
        self.by_path[str(path)] = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        worker = self.run_sort(preview=False)
        self.assertEqual([], worker.operation_plan)
        self.assertEqual(0, worker.successful_files)
        self.assertEqual("audio_category_uncertain", worker.skipped_records[0]["reason"])
        self.assertIn("Left in place for category review: 1", format_job_summary(worker.create_job_result()))
        self.assertTrue(path.is_file())

    def test_uncertain_import_preserves_subfolders_preview_and_move_undo(self):
        from job_progress import format_job_summary
        path = self.audio("pack/nested/plain.wav", tags=("Character|Warm",))
        original = path.read_bytes()
        self.by_path[str(path)] = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        destination = self.library / "Samples" / "Needs review" / "pack" / "nested" / path.name
        preview = self.run_sort(copy=False)
        self.assertEqual([str(destination)], [row["destination_path"] for row in preview.operation_plan])
        self.assertEqual("audio_category_uncertain", preview.operation_plan[0]["reason"])
        self.assertEqual(0.0, preview.operation_plan[0]["confidence"])
        self.assertTrue(path.is_file())
        self.assertFalse(destination.exists())
        applied = self.run_sort(preview=False, copy=False, approved=preview.reviewed_plan)
        self.assertFalse(path.exists())
        self.assertEqual(original, destination.read_bytes())
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(destination)))
        self.assertEqual(1, applied.successful_files)
        self.assertEqual(1, applied.stats["Samples imported to Needs review"])
        self.assertIn("Imported into Samples / Needs review: 1",
                      format_job_summary(applied.create_job_result()))
        self.assertTrue(sound_match.needs_category_review(str(destination), str(self.library)))
        self.incoming = self.library
        self.by_path[str(destination)] = self.by_path[str(path)]
        self.assertEqual([], self.run_sort(copy=False).operation_plan)
        self.assertEqual(1, sorter_engine.undo_move_log(applied.move_log_path)["restored"])
        self.assertEqual(original, path.read_bytes())

    def test_uncertain_import_copy_preserves_original_and_existing_destination(self):
        path = self.audio("plain.wav")
        self.by_path[str(path)] = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        existing = self.library / "Samples" / "Needs review" / path.name
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"existing sound")
        applied = self.run_sort(preview=False)
        destination = Path(applied.operation_plan[0]["destination_path"])
        self.assertNotEqual(existing, destination)
        self.assertEqual(b"existing sound", existing.read_bytes())
        self.assertEqual(path.read_bytes(), destination.read_bytes())
        self.assertEqual(1, applied.stats["Samples imported to Needs review"])
        self.assertTrue(sound_match.needs_category_review(str(destination), str(self.library)))

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_import_with_extended_source_imports_uncertain_audio_for_review_and_moves_clear_audio(self):
        folder = Path("\\\\?\\" + str(self.incoming) + "\\Folder with space ")
        uncertain = self.audio("plain.wav", directory=folder)
        clear = self.audio("clear.wav", directory=folder)
        clear_bytes = clear.read_bytes()
        self.addCleanup(os.rmdir, str(folder))
        info = folder / "Ableton Folder Info"
        recovery = info / "ALM Transfer Recovery"
        self.addCleanup(lambda: os.rmdir(str(info)) if info.is_dir() else None)
        self.addCleanup(lambda: os.rmdir(str(recovery)) if recovery.is_dir() else None)
        self.addCleanup(os.remove, str(uncertain))
        self.addCleanup(lambda: os.remove(str(clear)) if clear.exists() else None)
        self.by_path[str(uncertain)] = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        self.by_path[str(uncertain)[4:]] = self.by_path[str(uncertain)]
        self.by_path[str(clear)[4:]] = self.by_path[str(clear)]

        worker = self.run_sort(preview=False, copy=False)

        self.assertFalse(uncertain.exists())
        self.assertFalse(clear.exists())
        self.assertEqual(2, worker.successful_files)
        self.assertEqual(1, worker.stats["Samples imported to Needs review"])
        self.assertTrue((self.library / "Samples" / "One-Shots" / "Kicks" / clear.name).is_file())
        self.assertEqual(2, sorter_engine.undo_move_log(worker.move_log_path)["restored"])
        self.assertTrue(uncertain.is_file())
        self.assertEqual(clear_bytes, clear.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_import_with_extended_source_reports_unavailable_category_analysis(self):
        folder = Path("\\\\?\\" + str(self.incoming) + "\\Folder with space ")
        path = self.audio("plain.wav", directory=folder)
        self.addCleanup(os.rmdir, str(folder))
        self.addCleanup(os.remove, str(path))
        with mock.patch.object(sound_match, "runtime_problem", return_value="Audio check unavailable"):
            worker = self.run_sort(preview=False, copy=False)
        self.assertTrue(path.is_file())
        self.assertEqual(0, worker.successful_files)
        self.assertEqual("audio_category_unavailable", worker.skipped_records[0]["reason"])
        self.assertIn("Audio check unavailable", worker.skipped_records[0]["detail"])

    def test_direct_preview_plans_uncertain_import_without_changing_files(self):
        path = self.audio("plain.wav")
        self.by_path[str(path)] = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        worker = sorter_engine.ParallelLibrarySorter(
            str(self.incoming), str(self.library),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _message: None, lambda *_args: None,
            preview_only=True, smart_learning_enabled=False,
        )
        worker.process_single_file(str(path.parent), path.name)
        self.assertEqual(1, len(worker.preview_records))
        self.assertEqual("audio_category_uncertain", worker.preview_records[0]["reason"])
        self.assertIn(os.path.join("Samples", "Needs review"),
                      worker.preview_records[0]["destination_path"])
        self.assertTrue(path.is_file())
        self.assertFalse(Path(worker.preview_records[0]["destination_path"]).exists())

    def test_organize_previews_and_safely_migrates_legacy_unresolved_names(self):
        self.incoming = self.library
        path = self.audio("plain.wav", directory=self.library / "Samples" / "One-Shots" / "Other One-Shots",
                          tags=("Character|Warm",))
        self.by_path[str(path)] = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        original = path.read_bytes()
        sorter_engine.index_asset(str(path), str(path.parent), "audio_fallback", 0.3, [])
        preview = self.run_sort(copy=False)
        destination = self.library / "Samples" / "One-Shots" / "Needs review" / path.name
        self.assertEqual([str(destination)], [row["destination_path"] for row in preview.operation_plan])
        self.assertTrue(path.is_file(), "Preview must not rename an existing library folder")
        self.assertFalse(destination.exists())
        applied = self.run_sort(preview=False, copy=False, approved=preview.reviewed_plan)
        self.assertEqual(1, applied.successful_files)
        self.assertFalse(path.exists())
        self.assertEqual(original, destination.read_bytes())
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(destination)))
        self.assertTrue(sound_match.is_fingerprinted(str(destination), known=sound_match.fingerprinted_paths()))
        self.assertIsNotNone(sorter_engine.get_indexed_asset(str(destination)))
        self.assertEqual(1, applied.stats["Samples moved to Needs review"])
        from job_progress import format_job_summary
        self.assertIn("no sound category was assigned", format_job_summary(applied.create_job_result()))
        self.assertEqual([], self.run_sort(copy=False).operation_plan)
        self.assertEqual(1, sorter_engine.undo_move_log(applied.move_log_path)["restored"])
        self.assertEqual(original, path.read_bytes())
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(path)))

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_organize_with_extended_source_preserves_legacy_review_migration(self):
        self.incoming = self.library
        path = self.audio("plain.wav", directory=self.library / "Samples" / "One-Shots" / "Other One-Shots")
        uncertain = (self.vectors[0] + self.vectors[1]) / np.sqrt(2)
        self.by_path[str(path)] = uncertain
        self.by_path["\\\\?\\" + str(path)] = uncertain
        trailing = Path("\\\\?\\" + str(self.library) + "\\Folder with space ")
        trailing.mkdir()
        marker = trailing / "marker.txt"
        marker.write_text("fixture")
        self.addCleanup(os.rmdir, str(trailing))
        self.addCleanup(os.remove, str(marker))

        preview = self.run_sort(copy=False)
        destination = self.library / "Samples" / "One-Shots" / "Needs review" / path.name
        self.assertEqual([str(destination)], [row["destination_path"] for row in preview.operation_plan])
        applied = self.run_sort(preview=False, copy=False, approved=preview.reviewed_plan)
        self.assertEqual(1, applied.successful_files)
        self.assertTrue(destination.is_file())
        self.assertFalse(path.exists())

    def test_legacy_folder_name_change_does_not_hide_unavailable_audio_checks(self):
        self.incoming = self.library
        path = self.audio("plain.wav", directory=self.library / "Samples" / "One-Shots" / "Other One-Shots")
        updates = []
        with mock.patch.object(sound_match, "runtime_problem", return_value="Audio check unavailable"):
            preview = self.run_sort(copy=False, status=updates.append)
        self.assertEqual(1, len(preview.operation_plan))
        self.assertEqual("review_folder_name", preview.operation_plan[0]["reason"])
        self.assertTrue(path.is_file())
        self.assertEqual(1, preview.stats["Audio category checks unavailable"])
        self.assertTrue(any("Audio check unavailable" in str(update) for update in updates))

    def test_timing_cache_reuses_unchanged_sources_and_invalidates_changed_sources(self):
        path = self.audio("plain.wav")
        finding = {"kind": sample_types.ONE_SHOT, "reason": "Fading attack", "duration": 1.0}
        with mock.patch.object(sample_types, "analyze", return_value=finding) as analyze:
            self.run_sort()
            self.run_sort()
            self.assertEqual(1, analyze.call_count)
            before = path.stat()
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1000000000))
            self.run_sort()
            self.assertEqual(2, analyze.call_count)

    def test_verified_move_carries_timing_cache_to_destination(self):
        path = self.audio("plain.wav")
        worker = self.run_sort(preview=False, copy=False)
        destination = worker.operation_plan[0]["destination_path"]
        connection = sound_match._connect()
        try:
            rows = dict(connection.execute("SELECT path, finding FROM audio_types"))
        finally:
            connection.close()
        self.assertNotIn(os.path.normcase(str(path)), rows)
        self.assertIn(os.path.normcase(destination), rows)
        self.assertFalse(path.exists())

    def test_corrupt_timing_cache_is_reported_instead_of_trusted(self):
        path = self.audio("plain.wav")
        self.run_sort()
        connection = sound_match._connect()
        try:
            with connection:
                connection.execute("UPDATE audio_types SET finding = ?", ('["Loop"]',))
        finally:
            connection.close()
        messages = []
        worker = self.run_sort(status=messages.append)
        self.assertEqual(1, worker.stats["Audio type checks unavailable"])
        self.assertTrue(any(
            isinstance(message, str) and "Saved audio type analysis is damaged" in message
            for message in messages
        ))
        self.assertTrue(path.is_file())

    def test_saved_custom_override_and_manual_tag_conflicts_do_not_require_clap(self):
        path = self.audio("my_hit.wav", tags=("Drums|Kick",))
        with mock.patch.object(sorter_engine, "DRUM_KEYWORDS", {r"my.hit": "Snares"}):
            worker = self.run_sort(preview=False)
        self.assertFalse(self.calls)
        self.assertEqual([], worker.operation_plan)
        self.assertEqual("tags_disagree", worker.skipped_records[0]["reason"])
        self.assertTrue(path.is_file())

    def test_explicit_category_and_loop_type_route_without_fingerprinting(self):
        self.audio("misleading_kick.wav", tags=("Type|Loop", "Sounds|Bass"))
        worker = self.run_sort()
        self.assertIn(os.path.join("Loops", "Bass & Low End"), worker.operation_plan[0]["destination_path"])
        self.assertFalse(self.calls)

    def test_cache_survives_without_model_and_changed_audio_is_fingerprinted_again(self):
        path = self.audio("plain.wav")
        self.cache(path, self.vectors[1])
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        with mock.patch.object(sound_match, "model_ready", return_value=False):
            self.assertEqual("Snares", planner.classify(str(path), sound_match.ONE_SHOT)["label"])
        self.assertFalse(self.calls)
        before = path.stat()
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1000000000))
        self.assertEqual("Kicks", planner.classify(str(path), sound_match.ONE_SHOT)["label"])
        self.assertEqual([str(path)], self.calls)

    def test_non_axis_fingerprint_evidence_is_identical_after_cache_reuse(self):
        path = self.audio("plain.wav")
        vector = np.random.default_rng(413).normal(size=(7, sound_match.DIMENSIONS))[-1].astype(np.float32)
        vector /= np.linalg.norm(vector)
        self.by_path[str(path)] = vector
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        original = planner.classify(str(path), sound_match.ONE_SHOT)
        cached = planner.classify(str(path), sound_match.ONE_SHOT)
        self.assertEqual(original, cached)
        self.assertEqual([str(path)], self.calls)

    def test_automatic_folder_placements_are_not_trusted_examples_and_changed_tags_invalidate_snapshot(self):
        for number in range(3):
            automatic = self.audio(f"automatic{number}.wav", directory=self.library / "Samples" / "One-Shots" / "Kicks")
            self.cache(automatic, self.vectors[0])
        trusted = self.audio("trusted.wav", directory=self.library, tags=("Drums|Snare",))
        self.cache(trusted, self.vectors[1])
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        self.assertEqual([str(trusted)], [row["path"] for row in planner.state()["trusted"]])
        ableton_tags.prepare_edit([str(trusted)], "Drums|Kick").commit()
        with self.assertRaisesRegex(ValueError, "trusted category example changed"):
            planner.validate_references()

    def test_cancellation_keeps_completed_fingerprints_but_starts_no_moves(self):
        first = self.audio("a.wav")
        second = self.audio("b.wav")
        stop = threading.Event()
        planner = audio_categories.CategoryPlanner(str(self.library), cancel=stop.is_set)
        self.addCleanup(planner.close)
        planner.classify(str(first), sound_match.ONE_SHOT)
        stop.set()
        with self.assertRaises(sound_match.Cancelled):
            planner.classify(str(second), sound_match.ONE_SHOT)
        self.assertEqual([str(first)], self.calls)
        self.assertTrue(first.is_file() and second.is_file())

    def test_review_guess_uses_similar_explicitly_tagged_sound_without_changing_automatic_decision(self):
        vector = ((self.vectors[0] + self.vectors[1]) / np.sqrt(2)).astype(np.float32)
        for number in range(3):
            example = self.audio(f"example{number}.wav", directory=self.library,
                                 tags=("Drums|Snare",))
            self.cache(example, vector)
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        automatic = planner.classify_vector(vector, sound_match.ONE_SHOT)
        reviewed = planner.classify_vector(vector, sound_match.ONE_SHOT, include_review_guess=True)
        self.assertIsNone(automatic["label"])
        self.assertIsNone(reviewed["label"])
        self.assertEqual("Snares", reviewed["review_suggested"])
        self.assertEqual("similar Live-tagged sound", reviewed["review_basis"])

    def test_tagged_category_match_reports_its_own_similarity_and_margin(self):
        vector = (0.35 * self.vectors[0]
                  + np.sqrt(1 - 0.35 ** 2) * np.eye(sound_match.DIMENSIONS, dtype=np.float32)[3])
        for label, tags, example_vector in (
            ("kick", ("Drums|Kick",), vector), ("snare", ("Drums|Snare",), self.vectors[1]),
        ):
            for number in range(3):
                example = self.audio(f"{label}{number}.wav", directory=self.library, tags=tags)
                self.cache(example, example_vector.astype(np.float32))
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        finding = planner.classify_vector(vector, sound_match.ONE_SHOT)
        self.assertEqual("Kicks", finding["label"])
        self.assertEqual("live_tagged_examples", finding["evidence"])
        self.assertAlmostEqual(1.0, finding["similarity"], places=5)
        self.assertAlmostEqual(1.0, finding["margin"], places=5)

    def test_disagreeing_categories_keep_uncertainty_and_starter_score(self):
        vector = (0.35 * self.vectors[0]
                  + np.sqrt(1 - 0.35 ** 2) * np.eye(sound_match.DIMENSIONS, dtype=np.float32)[3])
        for label, tags, example_vector in (
            ("snare", ("Drums|Snare",), vector), ("kick", ("Drums|Kick",), self.vectors[2]),
        ):
            for number in range(3):
                example = self.audio(f"{label}{number}.wav", directory=self.library, tags=tags)
                self.cache(example, example_vector.astype(np.float32))
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        finding = planner.classify_vector(vector, sound_match.ONE_SHOT)
        self.assertIsNone(finding["label"])
        self.assertEqual("references_disagree", finding["evidence"])
        self.assertAlmostEqual(0.35, finding["similarity"], places=5)

    @unittest.skipUnless(os.name == "nt", "Windows cache paths can differ only in case")
    def test_self_exclusion_removes_all_case_aliases_of_a_trusted_sound(self):
        query = self.audio("query.wav", directory=self.library, tags=("Drums|Snare",))
        self.cache(query, self.vectors[0])
        self.cache(Path(str(query).upper()), self.vectors[0])
        for number in range(2):
            example = self.audio(f"snare_{number}.wav", directory=self.library, tags=("Drums|Snare",))
            self.cache(example, self.vectors[0])
        for number in range(3):
            example = self.audio(f"kick_{number}.wav", directory=self.library, tags=("Drums|Kick",))
            self.cache(example, self.vectors[2])
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        self.assertIsNone(planner.classify_vector(self.vectors[0], sound_match.ONE_SHOT)["label"])
        self.assertEqual("Kicks", planner.classify(str(query), sound_match.ONE_SHOT)["label"])

    def test_bad_cache_and_missing_model_are_explicit_issues_not_category_guesses(self):
        path = self.audio("kick.wav")
        planner = audio_categories.CategoryPlanner(str(self.library))
        self.addCleanup(planner.close)
        with mock.patch.object(sound_match, "model_ready", return_value=False):
            finding = planner.classify(str(path), sound_match.ONE_SHOT)
        self.assertIsNone(finding["label"])
        self.assertIn("not installed", finding["issue"])
        self.cache(path, np.zeros(2, dtype=np.float32))
        finding = planner.classify(str(path), sound_match.ONE_SHOT)
        self.assertIsNone(finding["label"])
        self.assertIn("damaged", finding["issue"])
