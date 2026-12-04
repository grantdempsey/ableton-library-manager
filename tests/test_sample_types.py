import json
import os
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np
import soundfile as sf

import ableton_tags
import gui_theme
import library_jobs
import sample_types
import sorter_engine
import sound_match


class SampleTypeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "Library"
        self.root.mkdir()
        for module, name, value in (
            (sorter_engine, "ASSET_INDEX_FILE", str(self.base / "assets.db")),
            (sorter_engine, "CONFIG_FILE", str(self.base / "config.json")),
            (sorter_engine, "MOVE_LOG_DIR", str(self.base / "moves")),
            (sorter_engine, "DRUM_KEYWORDS", {r"\bkick\b": "Kicks"}),
            (sorter_engine, "RULE_METADATA", {}),
            (sorter_engine, "LOOP_LAYOUT", ["role"]),
            (gui_theme, "USER_LIBRARY_PATH", str(self.root)),
            (library_jobs, "coordinator", library_jobs.LibraryJobCoordinator(self.base / "lock")),
        ):
            patcher = mock.patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def audio(self, name, kind="One-Shots", pattern="hit", tags=()):
        rate = 8000
        duration = 4 if pattern == "rhythm" else 2
        data = np.zeros(round(rate * duration))
        if pattern in {"hit", "rhythm", "irregular"}:
            times = np.arange(0, duration, 0.5) if pattern == "rhythm" else (
                [0.02, 0.71, 1.5] if pattern == "irregular" else [0.02])
            pulse_time = np.arange(round(rate * 0.25)) / rate
            pulse = np.sin(2 * np.pi * 140 * pulse_time) * np.exp(-pulse_time * 35)
            for start in times:
                offset = round(start * rate)
                data[offset:offset + len(pulse)] += pulse[:len(data) - offset]
        elif pattern == "sustain":
            data = np.sin(2 * np.pi * 140 * np.arange(len(data)) / rate)
        path = self.root / "Samples" / kind / ("Drums & Percussion" if kind == "Loops" else "Kicks") / name
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(path, data, rate)
        sorter_engine.index_asset(str(path), str(path.parent), "fixture", 1.0, [])
        for tag in tags:
            ableton_tags.prepare_edit([str(path)], tag).commit()
        return path

    def finding(self, path, kind):
        info = path.stat()
        return {"path": str(path), "kind": kind, "reason": "Fixture evidence",
                "current": "Unconfirmed", "identity": (info.st_size, info.st_mtime_ns),
                "source_tags": tuple(ableton_tags.sample_tags(str(path)))}

    def organize(self, *, source=None, preview_only=True, copy_mode=False, approved_plan=None, status=None):
        finished = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(source or self.root), str(self.root),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            status or (lambda _message: None), lambda *_args: finished.set(),
            preview_only=preview_only, copy_mode=copy_mode, approved_plan=approved_plan,
            smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(finished.wait(10))
        worker.worker_thread.join(10)
        self.assertFalse(worker.worker_thread.is_alive())
        self.assertEqual([], worker.operation_errors)
        return worker

    def test_organize_checks_audio_automatically_before_planning_without_fingerprints_or_tag_writes(self):
        shot = self.audio("kick_loop_120.wav", "Loops")
        rhythm = self.audio("single_kick.wav", pattern="rhythm")
        originals = {path: path.read_bytes() for path in (shot, rhythm)}
        updates = []
        with mock.patch.object(sound_match, "listen", side_effect=AssertionError("CLAP must not run")):
            worker = self.organize(status=updates.append)
        destinations = {row["source"]: row for row in worker.operation_plan}
        self.assertIn(os.path.join("Samples", "One-Shots", "Kicks"),
                      destinations[str(shot)]["destination"])
        self.assertIn(os.path.join("Samples", "Loops"), destinations[str(rhythm)]["destination"])
        self.assertEqual("One Shot", destinations[str(shot)]["audio_type_check"]["kind"])
        self.assertEqual("Loop", destinations[str(rhythm)]["audio_type_check"]["kind"])
        phases = [update for update in updates if hasattr(update, "phase")]
        self.assertEqual(("Checking loops and one-shots", 0, 2),
                         (phases[0].phase, phases[0].completed, phases[0].total))
        self.assertTrue(any(update.phase == "Checking loops and one-shots"
                            and update.completed == 2 for update in phases))
        for path, data in originals.items():
            self.assertEqual(data, path.read_bytes())
            self.assertFalse(ableton_tags.sample_tags(str(path)))

    def test_import_uses_same_audio_types_in_preview_and_approved_copy(self):
        incoming = self.base / "Incoming"
        incoming.mkdir()
        shot = self.audio("kick_loop.wav", "Loops").rename(incoming / "kick_loop.wav")
        rhythm = self.audio("single_kick.wav", pattern="rhythm").rename(incoming / "single_kick.wav")
        preview = self.organize(source=incoming, copy_mode=True)
        destinations = {row["source"]: Path(row["destination_path"]) for row in preview.operation_plan}
        self.assertIn(os.path.join("Samples", "One-Shots"), str(destinations[str(shot)]))
        self.assertIn(os.path.join("Samples", "Loops"), str(destinations[str(rhythm)]))
        applied = self.organize(source=incoming, copy_mode=True, preview_only=False,
                                approved_plan=preview.reviewed_plan)
        self.assertEqual(2, applied.successful_files)
        for path in (shot, rhythm):
            self.assertTrue(path.is_file())
            self.assertEqual(path.read_bytes(), destinations[str(path)].read_bytes())

    def test_automatic_check_respects_explicit_types_and_uncertain_audio_fallback(self):
        shot = self.audio("kick_loop.wav", "Loops", tags=("Type|One Shot",))
        rhythm = self.audio("single_kick.wav", tags=("Type|Loop",))
        uncertain = self.audio("pad_loop.wav", pattern="sustain")
        with mock.patch.object(sample_types, "analyze", wraps=sample_types.analyze) as analyze:
            worker = self.organize()
        self.assertEqual([str(uncertain)], [call.args[0] for call in analyze.call_args_list])
        destinations = {row["source"]: row["destination"] for row in worker.operation_plan}
        self.assertIn(os.path.join("Samples", "One-Shots"), destinations[str(shot)])
        self.assertIn(os.path.join("Samples", "Loops"), destinations[str(rhythm)])
        self.assertNotIn(str(uncertain), destinations)
        self.assertTrue(any(row["source"] == str(uncertain)
                            and row["reason"].startswith("audio_category_")
                            for row in worker.skipped_records))
        self.assertEqual(1, worker.stats["Audio types uncertain"])

    def test_unavailable_audio_type_is_reported_instead_of_silently_assumed(self):
        from job_progress import format_job_summary

        path = self.audio("kick_loop.wav")
        updates = []
        with mock.patch.object(sample_types, "analyze", side_effect=OSError("Fixture decoder failure")):
            worker = self.organize(status=updates.append)
        self.assertEqual(1, worker.stats["Audio type checks unavailable"])
        self.assertTrue(any("Fixture decoder failure" in str(update) for update in updates))
        self.assertIn("Audio type could not be checked for 1", format_job_summary(worker.create_job_result()))
        self.assertIn("Fixture decoder failure",
                      worker.operation_plan[0]["audio_type_check"]["error"])
        self.assertTrue(path.is_file())

    def test_cancelling_automatic_audio_check_does_not_plan_or_move_files(self):
        paths = [self.audio(f"hit_{number}.wav") for number in range(2)]

        def stop(_path, *, cancel):
            cancel.__self__.set()
            raise sound_match.Cancelled()

        with mock.patch.object(sample_types, "analyze", side_effect=stop) as analyze:
            worker = self.organize(preview_only=False)
        self.assertEqual(1, analyze.call_count)
        self.assertTrue(worker.cancel_event.is_set())
        self.assertFalse(worker.operation_plan)
        self.assertEqual(0, worker.successful_files)
        self.assertTrue(all(path.is_file() for path in paths))

    def test_audio_evidence_ignores_names_and_leaves_uncertain_sounds_alone(self):
        shot = self.audio("loop_120_bpm.wav")
        rhythm = self.audio("single_kick.wav", pattern="rhythm")
        flac = self.audio("loop.flac")
        self.assertEqual(sample_types.ONE_SHOT, sample_types.analyze(str(shot))["kind"])
        self.assertEqual(sample_types.ONE_SHOT, sample_types.analyze(str(flac))["kind"])
        self.assertEqual(sample_types.LOOP, sample_types.analyze(str(rhythm))["kind"])
        for pattern in ("sustain", "silence", "irregular"):
            self.assertIsNone(sample_types.analyze(str(self.audio(pattern + ".wav", pattern=pattern))))
        with self.assertRaises(sound_match.Cancelled):
            sample_types.analyze(str(shot), cancel=lambda: True)

    def test_review_reuses_organizer_audio_checks_but_reads_current_tags_and_changed_audio(self):
        path = self.audio("plain.wav")
        with mock.patch.object(sample_types, "analyze", wraps=sample_types.analyze) as analyze:
            self.organize()
            self.assertEqual(1, analyze.call_count)
            first = sample_types.review(str(self.root))
            self.assertEqual([str(path)], [item["path"] for item in first["items"]])
            self.assertEqual(1, analyze.call_count, "Refinement should reuse the organizer's unchanged audio check")
            ableton_tags.prepare_edit([str(path)], "Type|Loop").commit()
            second = sample_types.review(str(self.root))
            self.assertEqual("Loop", second["items"][0]["current"])
            self.assertEqual("Loop (manual)", sample_types.current_type_label(second["items"][0]))
            self.assertEqual(1, analyze.call_count, "Current tags do not require decoding unchanged audio again")
            info = path.stat()
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1000000000))
            sample_types.review(str(self.root))
            self.assertEqual(2, analyze.call_count)

    def test_review_reports_tag_reading_and_stops_before_audio_when_cancelled(self):
        path = self.audio("a.wav")
        stop = threading.Event()
        phases = []
        original = ableton_tags.read_sample_assignments
        def read_then_stop(paths):
            self.assertEqual([("type_tags", 0, 1)], phases)
            result = original(paths)
            stop.set()
            return result
        with (
            mock.patch.object(ableton_tags, "read_sample_assignments", side_effect=read_then_stop),
            mock.patch.object(sample_types, "analyze") as analyze,
        ):
            paused = sample_types.review(
                str(self.root), cancel=stop.is_set,
                progress=lambda *phase: phases.append(phase),
            )
        self.assertTrue(paused["cancelled"])
        self.assertEqual((0, 1), (paused["checked"], paused["total"]))
        analyze.assert_not_called()
        with mock.patch.object(sound_match, "indexed_sounds") as indexed:
            paused = sample_types.review(str(self.root), cancel=stop.is_set)
        indexed.assert_not_called()
        self.assertTrue(paused["cancelled"])
        self.assertTrue(path.is_file())

    def test_cancelled_review_keeps_finished_uncertain_checks_for_resume(self):
        self.audio("a.wav", pattern="silence")
        self.audio("b.wav")
        stop = threading.Event()
        original = sample_types.analyze
        calls = []

        def finish_then_stop(path, *, cancel):
            calls.append(path)
            result = original(path, cancel=cancel)
            stop.set()
            return result

        with mock.patch.object(sample_types, "analyze", side_effect=finish_then_stop):
            paused = sample_types.review(str(self.root), cancel=stop.is_set)
        self.assertTrue(paused["cancelled"])
        self.assertEqual(1, paused["checked"])
        with mock.patch.object(sample_types, "analyze", wraps=original) as analyze:
            resumed = sample_types.review(str(self.root))
        self.assertEqual(2, resumed["checked"])
        self.assertEqual(1, analyze.call_count, "Finished uncertain analysis should be reusable too")

    def test_batched_envelopes_match_individual_blocks_with_stereo_and_partial_tails(self):
        original_blocks = sf.SoundFile.blocks

        def individual_blocks(audio, **kwargs):
            kwargs["blocksize"] = round(audio.samplerate * 0.01)
            return original_blocks(audio, **kwargs)

        for extension in ("wav", "flac"):
            for pattern in ("hit", "rhythm", "irregular"):
                with self.subTest(extension=extension, pattern=pattern):
                    path = self.audio(f"{pattern}.{extension}", pattern=pattern)
                    data, rate = sf.read(path)
                    data = data[:-13]
                    sf.write(path, np.column_stack((data, -data)), rate)
                    actual = sample_types.analyze(str(path))
                    with mock.patch.object(sf.SoundFile, "blocks", individual_blocks):
                        expected = sample_types.analyze(str(path))
                    self.assertEqual(expected, actual)

    def test_tag_only_replaces_contrary_type_preserves_other_tags_and_prevents_repeated_suggestion(self):
        path = self.audio("loop.wav", "Loops", tags=("Type|Loop", "Character|Warm"))
        finding = self.finding(path, sample_types.ONE_SHOT)
        plan = sample_types.plan_choices([finding], str(self.root), tag_only=True)
        self.assertEqual([], plan["skipped"])
        self.assertIn("Remove Type|Loop", plan["items"][0]["live_tag"])
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["moved"])
        self.assertEqual(1, len(result["tagged"]))
        self.assertTrue(path.is_file())
        self.assertEqual(["Character|Warm", "Type|One Shot"], ableton_tags.sample_tags(str(path)))
        self.assertNotIn(str(path), [item["path"] for item in sample_types.review(str(self.root))["items"]])
        worker = self.organize()
        self.assertFalse(any(item["source"] == str(path) for item in worker.operation_plan))
        self.assertTrue(path.is_file())
        self.assertTrue(any(item["source"] == str(path)
                            and item["reason"].startswith("audio_category_")
                            for item in worker.skipped_records))

    def test_review_includes_and_replaces_contrary_derived_type(self):
        path = self.audio("derived.wav")
        derived = {str(path): {"Type|Loop"}}
        with mock.patch.object(sorter_engine, "catalog_nonmanual_tags", return_value=derived):
            report = sample_types.review(str(self.root))
            finding = next(item for item in report["items"] if item["path"] == str(path))
            self.assertEqual("Loop", finding["current"])
            self.assertEqual("Loop (Live catalog)", sample_types.current_type_label(finding))
            plan = sample_types.plan_choices([finding], str(self.root), tag_only=True)
            self.assertIn("Remove Type|Loop", plan["items"][0]["live_tag"])
            with mock.patch.object(sample_types, "_catalog_snapshot", return_value=(derived[str(path)], set())):
                result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        metadata = ableton_tags.read_sample_metadata([str(path)])[os.path.normcase(str(path))]
        self.assertEqual(["Type|One Shot"], metadata["tags"])
        self.assertEqual(["Type|Loop"], metadata["hidden_tags"])

    def test_type_label_distinguishes_conflicting_and_inherited_sources(self):
        finding = {
            "current": "Conflicting type tags",
            "source_tags": ("Type|One Shot",),
            "source_derived": ("Type|Loop", "Type|One Shot"),
            "source_inherited": ("Type|Loop",),
            "source_hidden": ("Type|One Shot",),
        }
        self.assertEqual("Conflicting type tags (manual, folder)",
                         sample_types.current_type_label(finding))

    def test_conflicting_manual_types_remain_reviewable_and_only_opposite_is_removed(self):
        path = self.audio("conflict.wav", tags=("Type|Loop", "Type|One Shot", "Character|Warm"))
        finding = next(item for item in sample_types.review(str(self.root))["items"]
                       if item["path"] == str(path))
        self.assertEqual("Conflicting type tags", finding["current"])
        plan = sample_types.plan_choices([finding], str(self.root), tag_only=True)
        self.assertIn("Remove Type|Loop", plan["items"][0]["live_tag"])
        self.assertEqual([], sample_types.apply_choices(plan)["failed"])
        self.assertEqual(["Character|Warm", "Type|One Shot"], ableton_tags.sample_tags(str(path)))

    def test_changed_catalog_or_hidden_decisions_after_preview_block_type_save(self):
        for changed in ("catalog", "hidden"):
            with self.subTest(changed=changed):
                path = self.audio(f"{changed}.wav")
                plan = sample_types.plan_choices(
                    [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=True)
                if changed == "hidden":
                    ableton_tags.TagEdit({}, hidden_assignments={str(path): {"Character|Warm"}}).commit()
                    result = sample_types.apply_choices(plan)
                else:
                    with mock.patch.object(sample_types, "_catalog_snapshot",
                                           return_value=({"Type|Loop"}, set())):
                        result = sample_types.apply_choices(plan)
                self.assertEqual(1, len(result["failed"]))
                self.assertIn("changed after review", result["failed"][0]["error"])
                self.assertEqual([], ableton_tags.sample_tags(str(path)))

    def test_move_retains_approved_derived_type_removal(self):
        import live_catalog

        path = self.audio("derived-move.wav", "Loops")
        database = self.base / "Live-files-test.db"
        database.write_bytes(b"fixture")
        catalog = live_catalog.CatalogSample(str(path), (), ("Type|Loop",), ())
        with mock.patch.object(live_catalog, "read_catalog", return_value=(catalog,)):
            sorter_engine.refresh_live_catalog_tags(str(self.root), database)
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=False)
        self.assertEqual([], plan["skipped"])
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = result["moved"][0]["destination"]
        metadata = ableton_tags.read_sample_metadata([destination])[os.path.normcase(destination)]
        self.assertIn("Type|Loop", metadata["hidden_tags"])

    def test_tag_only_mirrors_new_records_in_existing_live_sidecars(self):
        existing = self.audio("existing.wav", tags=("Character|Warm",))
        target = self.audio("unmatched.wav")
        info = existing.parent / "Ableton Folder Info"
        sidecar = next(info.glob("*.xmp"))
        (info / "duplicate.xmp").write_bytes(sidecar.read_bytes())

        plan = sample_types.plan_choices(
            [self.finding(target, sample_types.ONE_SHOT)], str(self.root), tag_only=True,
        )

        self.assertEqual([], plan["skipped"])
        self.assertEqual([str(target)], [item["source"] for item in plan["items"]])
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([str(target)], [item["source"] for item in result["tagged"]])
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(existing)))
        self.assertEqual(["Type|One Shot"], ableton_tags.sample_tags(str(target)))
        self.assertEqual(2, len(list(info.glob("*.xmp"))))

    def test_tag_and_move_preserves_both_names_tags_undo_and_organize_agreement(self):
        path = self.audio("kick_loop_1.wav", "Loops", tags=("Type|Loop", "Drums|Kick"))
        occupied = self.audio("kick_loop_1.wav")
        original = occupied.read_bytes()
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=False)
        self.assertEqual([], plan["skipped"])
        destination = Path(plan["items"][0]["destination"])
        self.assertEqual("kick_loop_1 (duplicate_name).wav", destination.name)
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertEqual(1, len(result["moved"]))
        self.assertIn("Type|One Shot", ableton_tags.sample_tags(str(destination)))
        self.assertNotIn("Type|Loop", ableton_tags.sample_tags(str(destination)))
        self.assertEqual(original, occupied.read_bytes())
        sorter_engine.index_existing_library(str(self.root))
        self.assertNotIn(str(destination), [item["source"] for item in self.organize().operation_plan])
        self.assertEqual(1, sorter_engine.undo_move_log(result["log_path"])["restored"])
        self.assertTrue(path.is_file())

    def test_new_type_record_can_move_and_undo_into_multiple_source_sidecars(self):
        seed = self.audio("seed.wav", tags=("Character|Warm",))
        path = self.audio("unmatched.wav")
        info = seed.parent / "Ableton Folder Info"
        sidecar = next(info.glob("*.xmp"))
        (info / "duplicate.xmp").write_bytes(sidecar.read_bytes())
        original = path.read_bytes()
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.LOOP)], str(self.root), tag_only=False,
        )
        self.assertEqual([], plan["skipped"])
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        destination = Path(result["moved"][0]["destination"])
        self.assertEqual(original, destination.read_bytes())
        undo = sorter_engine.undo_move_log(result["log_path"])
        self.assertEqual([], undo["errors"])
        self.assertEqual(1, undo["restored"])
        self.assertEqual(original, path.read_bytes())
        self.assertEqual(["Type|Loop"], ableton_tags.sample_tags(str(path)))
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(seed)))
        self.assertEqual(2, len(list(info.glob("*.xmp"))))

    def test_bulk_type_save_handles_119_missing_records_in_six_sidecars(self):
        seed = self.audio("seed.wav", tags=("Character|Warm",))
        info = seed.parent / "Ableton Folder Info"
        original = next(info.glob("*.xmp")).read_bytes()
        for index in range(5):
            (info / f"existing-{index}.xmp").write_bytes(original)
        paths = [self.audio(f"unmatched-{index}.wav") for index in range(119)]
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT) for path in paths],
            str(self.root), tag_only=True,
        )
        self.assertEqual([], plan["skipped"])
        self.assertEqual(119, len(plan["items"]))
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertFalse(result["interrupted"])
        self.assertEqual(119, len(result["tagged"]))
        self.assertEqual(6, len(list(info.glob("*.xmp"))))
        self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(seed)))
        metadata = ableton_tags.read_sample_metadata([str(path) for path in paths])
        self.assertTrue(all(record["tags"] == ["Type|One Shot"] for record in metadata.values()))

    def test_mixed_preview_moves_sounds_missing_records_in_multiple_sidecars(self):
        good = self.audio("good.wav", "Loops", tags=("Character|Warm",))
        seed = self.audio("seed.wav", tags=("Character|Warm",))
        blocked = self.audio("blocked.wav")
        info = seed.parent / "Ableton Folder Info"
        sidecar = next(info.glob("*.xmp"))
        (info / "duplicate.xmp").write_bytes(sidecar.read_bytes())
        original = blocked.read_bytes()
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT) for path in (blocked, good)],
            str(self.root), tag_only=False,
        )
        self.assertEqual([], plan["skipped"])
        self.assertEqual([str(blocked), str(good)], [item["source"] for item in plan["items"]])
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertFalse(result["interrupted"])
        self.assertEqual([str(blocked), str(good)], [item["source"] for item in result["moved"]])
        self.assertEqual(original, Path(result["moved"][0]["destination"]).read_bytes())
        self.assertFalse(blocked.exists())

    def test_added_sidecar_before_save_receives_the_same_new_sound_decision(self):
        good = self.audio("good.wav", "Loops", tags=("Character|Warm",))
        seed = self.audio("seed.wav", tags=("Character|Warm",))
        blocked = self.audio("blocked.wav")
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT) for path in (blocked, good)],
            str(self.root), tag_only=True,
        )
        self.assertEqual(2, len(plan["items"]))
        info = seed.parent / "Ableton Folder Info"
        sidecar = next(info.glob("*.xmp"))
        (info / "duplicate.xmp").write_bytes(sidecar.read_bytes())
        original = blocked.read_bytes()
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertFalse(result["interrupted"])
        self.assertEqual([str(blocked), str(good)], [item["source"] for item in result["tagged"]])
        self.assertEqual(original, blocked.read_bytes())
        self.assertEqual(["Type|One Shot"], ableton_tags.sample_tags(str(blocked)))
        self.assertEqual(["Character|Warm", "Type|One Shot"], ableton_tags.sample_tags(str(good)))

    def test_tag_and_move_bounds_index_and_log_work_and_closes_the_batch(self):
        paths = [self.audio(f"sound-{index}.wav") for index in range(20)]
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT) for path in paths],
            str(self.root), tag_only=False,
        )
        close = sorter_engine._TransferReconciler.close
        with mock.patch.object(sorter_engine, "_asset_index_connection",
                               wraps=sorter_engine._asset_index_connection) as connections, \
                mock.patch.object(json, "loads", wraps=json.loads) as parses, \
                mock.patch.object(sorter_engine._TransferReconciler, "close",
                                  autospec=True, side_effect=close) as closed:
            result = sample_types.apply_choices(plan)
        self.assertEqual(20, len(result["moved"]))
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["tag_failed"])
        self.assertLess(connections.call_count, len(paths) * 4)
        self.assertLess(parses.call_count, len(paths) * 10)
        closed.assert_called_once()
        self.assertIsNone(closed.call_args.args[0].connection)
        self.assertEqual(20, sorter_engine.undo_move_log(result["log_path"])["restored"])
        self.assertTrue(all(path.is_file() for path in paths))

    def test_unclassified_one_shot_type_correction_uses_the_same_review_folder_as_loops(self):
        path = self.audio("plain.wav", "Loops")
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=False)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(self.root / "Samples" / "One-Shots" / "Needs review" / path.name,
                         Path(plan["items"][0]["destination"]))

    def test_preview_batches_shared_metadata_without_saving_tags(self):
        paths = [self.audio(f"hit_{number}.wav", tags=("Character|Warm",)) for number in range(12)]
        findings = [self.finding(path, sample_types.ONE_SHOT) for path in paths]
        with mock.patch.object(ableton_tags, "_read_folder_metadata",
                               wraps=ableton_tags._read_folder_metadata) as read:
            plan = sample_types.plan_choices(findings, str(self.root), tag_only=True)
        self.assertEqual([], plan["skipped"])
        self.assertEqual(12, len(plan["items"]))
        source_reads = sum(call.args == (str(paths[0].parent),) for call in read.call_args_list)
        self.assertLess(source_reads, len(paths), "Shared metadata should not be reparsed for every row")
        for path in paths:
            self.assertEqual(["Character|Warm"], ableton_tags.sample_tags(str(path)))
        for tag_only in (True, False):
            with self.subTest(tag_only=tag_only):
                batched = sample_types.plan_choices(findings, str(self.root), tag_only=tag_only)
                with mock.patch.object(
                    sample_types, "_preview_sources",
                    side_effect=lambda rows, *_args: ((row, None) for row in rows),
                ):
                    individual = sample_types.plan_choices(findings, str(self.root), tag_only=tag_only)
                self.assertEqual(individual, batched)

    def test_grouped_preview_validation_keeps_individual_tag_errors_visible(self):
        paths = [self.audio(f"hit_{number}.wav", tags=("Type|Loop",)) for number in range(2)]
        findings = [self.finding(path, sample_types.ONE_SHOT) for path in paths]
        def inherited(selected):
            return {path: {"Type|Loop"} if path == str(paths[0]) else set() for path in selected}
        with mock.patch.object(sorter_engine, "catalog_inherited_tags", side_effect=inherited):
            plan = sample_types.plan_choices(findings, str(self.root), tag_only=True)
        self.assertEqual([str(paths[1])], [item["source"] for item in plan["items"]])
        self.assertEqual(str(paths[0]), plan["skipped"][0]["source"])
        self.assertIn("inherited", plan["skipped"][0]["error"])
        self.assertEqual(["Type|Loop"], ableton_tags.sample_tags(str(paths[0])))

    def test_explicit_loop_type_outranks_one_shot_filename(self):
        path = self.audio("kick_one_shot.wav", pattern="rhythm")
        plan = sample_types.plan_choices([self.finding(path, sample_types.LOOP)],
                                        str(self.root), tag_only=True)
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        records = self.organize().operation_plan
        record = next(item for item in records if item["source"] == str(path))
        self.assertIn(os.path.join("Samples", "Loops"), record["destination_path"])

    def test_scan_reports_unreadable_cancellation_and_does_not_repeat_confirmed_tags(self):
        path = self.audio("kick.wav", tags=("Type|One Shot",))
        broken = self.audio("bad.wav")
        broken.write_bytes(b"not audio")
        report = sample_types.review(str(self.root))
        self.assertFalse(report["items"])
        self.assertEqual([str(broken)], [item["path"] for item in report["issues"]])
        self.assertTrue(sample_types.review(str(self.root), cancel=lambda: True)["cancelled"])
        self.assertTrue(path.is_file())

    def test_changed_tags_audio_and_occupied_destination_never_get_overwritten(self):
        path = self.audio("kick.wav", "Loops")
        finding = self.finding(path, sample_types.ONE_SHOT)
        plan = sample_types.plan_choices([finding], str(self.root), tag_only=True)
        ableton_tags.prepare_edit([str(path)], "Character|Warm").commit()
        result = sample_types.apply_choices(plan)
        self.assertTrue(result["failed"])
        self.assertNotIn("Type|One Shot", ableton_tags.sample_tags(str(path)))
        self.assertTrue(sample_types.plan_choices([finding], str(self.root), tag_only=True)["skipped"])
        plan = sample_types.plan_choices([self.finding(path, sample_types.ONE_SHOT)],
                                        str(self.root), tag_only=False)
        destination = Path(plan["items"][0]["destination"])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"new arrival")
        result = sample_types.apply_choices(plan)
        self.assertTrue(result["failed"])
        self.assertTrue(path.is_file())
        self.assertEqual(b"new arrival", destination.read_bytes())

    def test_tag_save_rechecks_snapshot_and_detects_changes_before_commit(self):
        path = self.audio("kick.wav", tags=("Character|Warm",))
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=True)
        prepare = ableton_tags.prepare_batch

        def change_after_preparation(*args, **kwargs):
            edit = prepare(*args, **kwargs)
            ableton_tags.prepare_edit([str(path)], "Character|Bright").commit()
            return edit

        with mock.patch.object(ableton_tags, "prepare_batch", side_effect=change_after_preparation):
            result = sample_types.apply_choices(plan)
        self.assertTrue(result["interrupted"])
        self.assertTrue(result["failed"])
        self.assertIn("Live metadata changed", result["failed"][0]["error"])
        self.assertEqual(["Character|Bright", "Character|Warm"], ableton_tags.sample_tags(str(path)))
        self.assertTrue(path.is_file())

    def test_in_place_save_uses_prepared_metadata_snapshot_instead_of_rereading_tags(self):
        path = self.audio("kick.wav", tags=("Character|Warm",))
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=True)
        with mock.patch.object(ableton_tags, "read_sample_assignments",
                               wraps=ableton_tags.read_sample_assignments) as reads:
            result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual(0, reads.call_count)
        self.assertEqual(["Character|Warm", "Type|One Shot"], ableton_tags.sample_tags(str(path)))

    @unittest.skipUnless(os.name == "nt", "Windows paths are case-insensitive")
    def test_in_place_destination_with_different_case_does_not_move(self):
        path = self.audio("kick.wav")
        plan = sample_types.plan_choices(
            [self.finding(path, sample_types.ONE_SHOT)], str(self.root), tag_only=True)
        plan["items"][0]["destination"] = str(path).upper()
        result = sample_types.apply_choices(plan)
        self.assertEqual([], result["failed"])
        self.assertEqual([], result["moved"])
        self.assertEqual(1, len(result["tagged"]))
        self.assertEqual(["Type|One Shot"], ableton_tags.sample_tags(str(path)))

    def test_cancel_before_approval_or_between_tagged_items_keeps_unstarted_sounds(self):
        paths = [self.audio(f"hit_{number}.wav") for number in range(2)]
        findings = [self.finding(path, sample_types.ONE_SHOT) for path in paths]
        with self.assertRaises(sound_match.Cancelled):
            sample_types.plan_choices(findings, str(self.root), tag_only=True, cancel=lambda: True)
        plan = sample_types.plan_choices(findings, str(self.root), tag_only=True)
        stopped = threading.Event()
        result = sample_types.apply_choices(plan, cancel=stopped.is_set,
                                           completed=lambda *_args: stopped.set())
        self.assertTrue(result["cancelled"])
        self.assertEqual(1, len(result["tagged"]))
        self.assertNotIn("Type|One Shot", ableton_tags.sample_tags(str(paths[1])))

    def test_conflicting_explicit_types_are_held_instead_of_resolved_by_guessing(self):
        path = self.audio("kick_loop.wav", tags=("Type|Loop", "Type|One Shot"))
        worker = self.organize()
        self.assertEqual([], worker.operation_plan)
        self.assertEqual([str(path)], [item["source"] for item in worker.skipped_records
                                      if item["reason"] == "tags_disagree"])
        self.assertTrue(path.is_file())

    def test_type_review_minimum_layout_cancel_tag_only_and_tag_and_move(self):
        from test_sound_match import StubBrowser
        import sound_match_dialog

        shot = self.audio("kick_loop.wav", "Loops", tags=("Type|Loop", "Drums|Kick"))
        rhythm = self.audio("single_kick.wav", pattern="rhythm")
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        browser = StubBrowser(root)
        browser.pack()

        def wait(condition):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not condition():
                root.update()
                time.sleep(0.01)
            self.assertTrue(condition())

        def preview(window):
            return next((child for child in window.winfo_children()
                         if isinstance(child, sound_match_dialog.SuggestedMovesReview)), None)

        with mock.patch.object(sound_match_dialog.messagebox, "showinfo"), \
                mock.patch.object(sound_match_dialog.messagebox, "showwarning"), \
                mock.patch.object(sound_match_dialog, "fingerprint_automatically"), \
                mock.patch.object(gui_theme.messagebox, "showwarning") as busy_warnings, \
                mock.patch.object(sound_match_dialog.messagebox, "showerror") as errors:
            window = sound_match_dialog.ListeningWindow(browser, type_review=True)
            self.assertTrue(window.running)
            wait(lambda: not window.running)
            self.assertEqual(2, len(window.items))
            window.geometry("660x460")
            root.update()
            for button in (window.move_button, window.tag_button, window.close_button,
                           window.select_all_button, window.like_button):
                self.assertTrue(button.winfo_ismapped())
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                     window.winfo_rootx() + window.winfo_width())
            self.assertGreater(window.tree.winfo_height(), 60)
            iid = next(iid for iid, path in window.paths.items() if path == str(shot))
            window.tree.selection_set(iid)
            root.update()
            window.check_selected()
            window.tag_button.invoke()
            self.assertIn("Preparing tag preview", window.status.get())
            self.assertIn("No tags or files have changed", window.status.get())
            self.assertEqual("Cancel preview", window.stop_button.cget("text"))
            wait(lambda: preview(window) is not None)
            review = preview(window)
            review.destroy()
            self.assertIn("Type|Loop", ableton_tags.sample_tags(str(shot)))
            window.tag_button.invoke()
            wait(lambda: preview(window) is not None)
            review = preview(window)
            wait(lambda: review._rows_ready)
            self.assertEqual("disabled", review.apply_button.cget("state"))
            self.assertIn("Remove conflicting type tags", review.category_check.cget("text"))
            review.category_check.invoke()
            self.assertEqual("normal", review.apply_button.cget("state"))
            self.assertIn("0 will move", review.status.get())
            self.assertIn("1 will only receive tags", review.status.get())
            review.apply_button.invoke()
            wait(lambda: not window.running)
            wait(lambda: not window._library_monitor.pending
                 and window._library_monitor.thread is None
                 and library_jobs.coordinator.active_label is None)
            self.assertTrue(shot.is_file())
            self.assertIn("Type|One Shot", ableton_tags.sample_tags(str(shot)))
            self.assertNotIn(str(shot), window.paths.values())
            self.assertEqual(set(), window.checked_paths)
            iid = next(iid for iid, path in window.paths.items() if path == str(rhythm))
            window.tree.selection_set(iid)
            root.update()
            window.check_selected()
            window.move_button.invoke()
            self.assertIn("Preparing tag-and-move preview", window.status.get())
            wait(lambda: preview(window) is not None)
            review = preview(window)
            wait(lambda: review.apply_button.cget("state") == "normal")
            self.assertIn("1 will move", review.status.get())
            self.assertIn("0 will only receive tags", review.status.get())
            destination = review.plan["items"][0]["destination"]
            deadline = time.monotonic() + 0.25
            while time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertNotEqual("Refreshing review results", library_jobs.coordinator.active_label)
            review.apply_button.invoke()
            wait(lambda: not window.running)
            self.assertFalse(
                rhythm.exists(),
                f"Apply status: {window.status.get()}; active job: "
                f"{library_jobs.coordinator.active_label!r}; errors: {errors.call_args_list}; "
                f"busy warnings: {busy_warnings.call_args_list}",
            )
            self.assertIn("Type|Loop", ableton_tags.sample_tags(destination))
            self.assertFalse(window.paths)
            self.assertIn("Saved type tags for", window.status.get())
            errors.assert_not_called()
            busy_warnings.assert_not_called()
            window.close()

    def test_type_review_waiting_stop_and_failure_stay_responsive_at_minimum_size(self):
        from test_sound_match import StubBrowser
        import sound_match_dialog

        path = self.audio("hit.wav")
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        browser = StubBrowser(root)
        browser.pack()

        def wait(condition):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not condition():
                root.update()
                time.sleep(0.01)
            self.assertTrue(condition())

        started = threading.Event()
        def pending(_root, *, cancel, progress):
            started.set()
            progress("type_tags", 0, 1)
            while not cancel():
                time.sleep(0.01)
            return {"items": [], "checked": 0, "total": 1, "uncertain": 0,
                    "issues": [], "cancelled": True}

        with mock.patch.object(sample_types, "review", side_effect=pending):
            window = sound_match_dialog.ListeningWindow(browser, type_review=True)
            self.addCleanup(lambda: window.winfo_exists() and window.close())
            window.geometry("660x460")
            wait(lambda: started.is_set() and "Reading current Live tags" in window.status.get())
            self.assertEqual("indeterminate", str(window.progress.cget("mode")))
            self.assertTrue(window.stop_button.winfo_ismapped())
            self.assertEqual("Stop checking", window.stop_button.cget("text"))
            window.handle("compare_progress", ("types", 0, 1))
            self.assertEqual("determinate", str(window.progress.cget("mode")))
            self.assertIn("Checking audio types", window.status.get())
            window.stop_button.invoke()
            self.assertIn("Stopping after the current audio or Live-tag read", window.status.get())
            wait(lambda: not window.running)
            self.assertIn("Stopped.", window.status.get())
            self.assertTrue(path.is_file())
            window.close()
        def pending_preview(items, _root, *, tag_only, cancel, progress):
            progress(0, len(items), os.path.basename(items[0]["path"]))
            while not cancel():
                time.sleep(0.01)
            raise sound_match.Cancelled()

        with mock.patch.object(sample_types, "plan_choices", side_effect=pending_preview):
            preparing = sound_match_dialog.ListeningWindow(browser, type_review=True)
            self.addCleanup(lambda: preparing.winfo_exists() and preparing.close())
            preparing.geometry("660x460")
            wait(lambda: not preparing.running)
            preparing.check_shown_button.invoke()
            preparing.move_button.invoke()
            wait(lambda: "Preview only" in preparing.status.get())
            self.assertTrue(preparing.stop_button.winfo_ismapped())
            self.assertEqual("Cancel preview", preparing.stop_button.cget("text"))
            preparing.stop_button.invoke()
            wait(lambda: not preparing.running)
            self.assertIn("No tags or files were changed", preparing.status.get())
            self.assertEqual([str(path)], list(preparing.paths.values()))
            self.assertFalse(ableton_tags.sample_tags(str(path)))
            preparing.close()
        with mock.patch.object(sample_types, "review", side_effect=OSError("Fixture read failure")), \
                mock.patch.object(sound_match_dialog.messagebox, "showerror") as error:
            failed = sound_match_dialog.ListeningWindow(browser, type_review=True)
            self.addCleanup(lambda: failed.winfo_exists() and failed.close())
            failed.geometry("660x460")
            wait(lambda: not failed.running)
            self.assertIn("Fixture read failure", failed.status.get())
            error.assert_called_once()
            self.assertTrue(failed.close_button.winfo_ismapped())
            self.assertTrue(path.is_file())
            failed.close()
