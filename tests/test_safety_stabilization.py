import copy
import datetime
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import ableton_tags
from job_progress import JobOutcome, JobResult
import sorter_engine
from tab_organize import OrganizeTab


class ImmediateWindow:
    def after(self, _delay, callback):
        callback()


class SafetyStabilizationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name, value in (
            ("CONFIG_FILE", str(self.root / "profile.json")),
            ("ASSET_INDEX_FILE", str(self.root / "assets.db")),
            ("CONFIG_BACKUP_DIR", str(self.root / "backups")),
            ("MOVE_LOG_DIR", str(self.root / "logs")),
        ):
            patcher = mock.patch.object(sorter_engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("DRUM_KEYWORDS", "RULE_METADATA", "SYNTH_EXTS", "NATIVE_EXTS"):
            patcher = mock.patch.object(
                sorter_engine, name, copy.deepcopy(getattr(sorter_engine, name))
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_path_validation_reads_each_component_once_and_checks_again_next_time(self):
        path = self.root / "sound.wav"
        path.write_bytes(b"audio")
        original = Path.lstat
        with (
            mock.patch.object(Path, "lstat", autospec=True, side_effect=original) as inspect,
            mock.patch.object(Path, "is_symlink", autospec=True, side_effect=Path.is_symlink) as links,
            mock.patch.object(os.path, "lexists", wraps=os.path.lexists) as existence,
        ):
            sorter_engine._check_unlinked_path(path)
            sorter_engine._check_unlinked_path(path)
        self.assertEqual(
            [mock.call(part) for part in (path, *path.parents)] * 2,
            inspect.call_args_list,
        )
        links.assert_not_called()
        existence.assert_not_called()

    def test_path_validation_rejects_linked_ancestors_and_propagates_access_errors(self):
        path = self.root / "sound.wav"
        original = Path.lstat
        def linked_parent(part):
            if part == self.root:
                return SimpleNamespace(st_mode=stat.S_IFLNK, st_reparse_tag=0)
            return original(part)
        with mock.patch.object(Path, "lstat", autospec=True, side_effect=linked_parent):
            with self.assertRaisesRegex(ValueError, "Linked paths are not supported"):
                sorter_engine._check_unlinked_path(path)
        with mock.patch.object(Path, "lstat", side_effect=PermissionError("Access denied")):
            with self.assertRaisesRegex(PermissionError, "Access denied"):
                sorter_engine._check_unlinked_path(path)
        sorter_engine._check_unlinked_path(self.root / "missing" / "sound.wav")

    @unittest.skipUnless(os.name == "nt", "Windows junction check")
    def test_path_validation_rejects_junctions(self):
        path = self.root / "sound.wav"
        with mock.patch.object(Path, "lstat", return_value=SimpleNamespace(
            st_mode=stat.S_IFDIR, st_reparse_tag=stat.IO_REPARSE_TAG_MOUNT_POINT,
        )):
            with self.assertRaisesRegex(ValueError, "Linked paths are not supported"):
                sorter_engine._check_unlinked_path(path)

    def test_clear_resolved_move_history_preserves_pending_and_recovery_files(self):
        logs = Path(sorter_engine._move_log_dir())
        logs.mkdir()
        history_record = {
            "undo_complete": True,
            "source": str(self.root / "source.wav"),
            "destination": str(self.root / "destination.wav"),
        }
        completed = logs / "moves_completed.jsonl"
        completed.write_text(json.dumps(history_record) + "\n", encoding="utf-8")
        undone = logs / "moves_undone.jsonl.undone"
        undone.write_text(json.dumps(history_record) + "\n", encoding="utf-8")
        pending = logs / "moves_pending.jsonl"
        pending.write_text(json.dumps({"undo_complete": False}) + "\n", encoding="utf-8")
        recovery_log = logs / "moves_with_recovery.jsonl.undone"
        recovery_source = self.root / "source.wav"
        recovery_destination = self.root / "destination.wav"
        recovery_log.write_text(json.dumps({
            "undo_complete": True,
            "source": str(recovery_source),
            "destination": str(recovery_destination),
        }) + "\n", encoding="utf-8")
        recovery_folder = (
            self.root / "Ableton Folder Info" / ableton_tags._RECOVERY_FOLDER
        )
        recovery_folder.mkdir(parents=True)
        journal = recovery_folder / "transfer.json"
        journal.write_text(json.dumps({
            "application": {"log_path": str(recovery_log)},
        }), encoding="utf-8")
        invalid = logs / "moves_invalid.jsonl"
        invalid.write_text("{broken\n", encoding="utf-8")
        unrelated = logs / "transfer.json"
        unrelated.write_text('{"pending": true}', encoding="utf-8")

        result = sorter_engine.clear_resolved_move_history()

        self.assertEqual(2, result["deleted"])
        self.assertEqual(1, result["kept_for_recovery"])
        self.assertEqual(1, len(result["errors"]))
        self.assertFalse(completed.exists())
        self.assertFalse(undone.exists())
        self.assertTrue(pending.exists())
        self.assertTrue(recovery_log.exists())
        self.assertTrue(invalid.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue(journal.exists())

    def test_delete_move_history_removes_undo_logs_but_keeps_recovery_logs(self):
        logs = Path(sorter_engine._move_log_dir())
        logs.mkdir()
        source = self.root / "source.wav"
        destination = self.root / "destination.wav"
        source.write_bytes(b"source")
        destination.write_bytes(b"destination")
        ordinary = logs / "moves_old_undo.jsonl"
        ordinary.write_text(json.dumps({
            "undo_complete": False,
            "source": str(source),
            "destination": str(destination),
        }) + "\n", encoding="utf-8")
        recovery = logs / "moves_recovery.jsonl"
        recovery.write_text(json.dumps({
            "undo_complete": False,
            "source": str(source),
            "destination": str(destination),
        }) + "\n", encoding="utf-8")
        undone_recovery = logs / "moves_recovery_undone.jsonl.undone"
        undone_recovery.write_text(json.dumps({
            "undo_complete": False,
            "source": str(source),
            "destination": str(destination),
        }) + "\n", encoding="utf-8")
        recovery_folder = (
            self.root / "Ableton Folder Info" / ableton_tags._RECOVERY_FOLDER
        )
        recovery_folder.mkdir(parents=True)
        journal = recovery_folder / "transfer.json"
        journal.write_text(json.dumps({
            "application": {"log_path": str(recovery)},
        }), encoding="utf-8")
        undone_journal = recovery_folder / "transfer_undone.json"
        undone_journal.write_text(json.dumps({
            "application": {
                "log_path": str(undone_recovery).removesuffix(".undone"),
            },
        }), encoding="utf-8")

        result = sorter_engine.delete_move_history()

        self.assertEqual(1, result["deleted"])
        self.assertEqual(2, result["kept_for_recovery"])
        self.assertEqual([], result["errors"])
        self.assertFalse(ordinary.exists())
        self.assertTrue(recovery.exists())
        self.assertTrue(undone_recovery.exists())
        self.assertTrue(journal.exists())
        self.assertTrue(undone_journal.exists())
        self.assertTrue(source.exists())
        self.assertTrue(destination.exists())

    def _duplicate_log(self, name, *, undone=False, copy_bytes=b"copy"):
        logs = Path(sorter_engine._move_log_dir())
        logs.mkdir(exist_ok=True)
        copy_path = logs / f"duplicate-{name}.audio"
        copy_path.write_bytes(copy_bytes)
        log = logs / name
        log.write_text(json.dumps({
            "operation": "duplicate", "undo_complete": undone,
            "source": str(self.root / f"{name}-source.wav"),
            "destination": str(self.root / f"{name}-destination.wav"),
            "recovery": str(copy_path),
        }) + "\n", encoding="utf-8")
        return log, copy_path

    def test_delete_move_history_also_removes_saved_duplicate_copies(self):
        log, copy_path = self._duplicate_log("moves_20260101_000000_a.jsonl")

        result = sorter_engine.delete_move_history()

        self.assertEqual(1, result["deleted"])
        self.assertFalse(log.exists())
        self.assertFalse(copy_path.exists())

    def test_tidy_releases_undone_and_expired_copies_but_keeps_recent_undo(self):
        now = datetime.datetime(2026, 3, 1).timestamp()
        recent, recent_copy = self._duplicate_log("moves_20260225_120000_r.jsonl")
        expired, expired_copy = self._duplicate_log("moves_20260101_120000_e.jsonl", copy_bytes=b"12345")
        undone, undone_copy = self._duplicate_log("moves_20260228_120000_u.jsonl", undone=True)
        old_history, old_copy = self._duplicate_log(
            "moves_20260101_120000_o.jsonl.undone", undone=True,
        )
        orphan = Path(sorter_engine._move_log_dir()) / "duplicate-orphan.audio"
        orphan.write_bytes(b"lost")

        with mock.patch.object(sorter_engine, "_ORPHAN_COPY_GRACE_SECONDS", -10 ** 10):
            result = sorter_engine.tidy_move_history(now=now)

        self.assertEqual([], result["errors"])
        self.assertTrue(recent_copy.exists())
        self.assertEqual(1, sorter_engine.describe_move_log(str(recent))[0])
        self.assertFalse(expired_copy.exists())
        self.assertEqual(0, sorter_engine.describe_move_log(str(expired))[0])
        self.assertFalse(undone_copy.exists())
        self.assertTrue(undone.exists())
        self.assertFalse(old_history.exists())
        self.assertFalse(old_copy.exists())
        self.assertFalse(orphan.exists())
        self.assertEqual(1, result["history_removed"])
        self.assertEqual({"copies": 1, "bytes": 4}, sorter_engine.duplicate_copy_usage())

        undo = sorter_engine.undo_move_log(str(expired))
        self.assertEqual(0, undo["restored"])
        self.assertIn("saved copy was removed to free up space", undo["errors"][0])

    def test_undo_still_uses_a_released_copy_that_could_not_be_deleted(self):
        log, copy_path = self._duplicate_log("moves_20260101_000000_k.jsonl")
        record = json.loads(log.read_text(encoding="utf-8"))
        record["recovery_released"] = True
        log.write_text(json.dumps(record) + "\n", encoding="utf-8")

        result = sorter_engine.undo_move_log(str(log))

        self.assertTrue(copy_path.exists() or result["restored"])
        self.assertFalse(any("free up space" in error for error in result["errors"]))

    def test_release_duplicate_copies_stops_between_history_items(self):
        _log, copy_path = self._duplicate_log("moves_20260101_000000_s.jsonl")
        stop = threading.Event()
        stop.set()

        result = sorter_engine.release_duplicate_copies(stop=stop)

        self.assertTrue(result["stopped"])
        self.assertTrue(copy_path.exists())
        for key in ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS"):
            for folder in ("../outside", r"..\outside", "/absolute", r"C:\outside",
                           r"C:outside", r"\\server\share", "safe/../outside",
                           r".. \outside", "folder./outside", "", 42):
                with self.subTest(key=key, folder=folder):
                    with self.assertRaises(ValueError):
                        sorter_engine._validate_config({key: {"rule": folder}})
        sorter_engine._validate_config({
            "DRUM_KEYWORDS": {"shaker": r"Percussion\Shakers"},
            "SYNTH_EXTS": {".serumpreset": "Serum 2 Presets/Presets/User"},
        })

    def test_runtime_rejects_escape_even_when_rules_bypass_config_validation(self):
        incoming = self.root / "incoming"
        library = self.root / "library"
        incoming.mkdir()
        source = incoming / "lead.fxp"
        source.write_bytes(b"preset")
        sorter_engine.SYNTH_EXTS = {".fxp": "../outside"}
        for preview in (True, False):
            with self.subTest(preview=preview):
                sorter = sorter_engine.ParallelLibrarySorter(
                    str(incoming), str(library), ImmediateWindow(), lambda _: None, lambda *_: None,
                    copy_mode=False, preview_only=preview,
                )
                sorter.process_single_file(str(incoming), source.name)
                self.assertEqual(1, len(sorter.operation_errors))
                self.assertIn("destination", sorter.operation_errors[0]["error"].lower())
                self.assertEqual([], sorter.preview_records)
                self.assertTrue(source.exists())
                self.assertFalse((self.root / "outside").exists())

    def test_resolved_destination_rejects_linked_escape(self):
        library = self.root / "library"
        library.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        route = library / "Presets"
        try:
            route.symlink_to(outside, target_is_directory=True)
        except OSError as error:
            if os.name != "nt":
                self.skipTest(f"Creating a symlink is unavailable: {error}")
            import _winapi
            _winapi.CreateJunction(str(outside), str(route))
        source = self.root / "lead.fxp"
        source.write_bytes(b"preset")
        sorter_engine.SYNTH_EXTS = {".fxp": "Presets"}
        sorter = sorter_engine.ParallelLibrarySorter(
            str(self.root), str(library), ImmediateWindow(), lambda _: None, lambda *_: None,
            copy_mode=True,
        )
        sorter.process_single_file(str(self.root), source.name)
        self.assertEqual(1, len(sorter.operation_errors))
        self.assertFalse((outside / source.name).exists())

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_equivalent_windows_extended_paths_are_not_false_escapes(self):
        library = self.root / "library"
        library.mkdir()
        destination = library / "Presets" / "sample.fxp"
        realpath = os.path.realpath
        def prefixed_target(path):
            resolved = realpath(path)
            return "\\\\?\\" + resolved if os.fspath(path) == str(destination) else resolved
        with mock.patch.object(sorter_engine.os.path, "realpath", side_effect=prefixed_target):
            self.assertEqual(str(destination), sorter_engine._validate_destination(
                str(library), str(destination)
            ))

    def test_copy_failure_removes_partial_output_without_changing_original(self):
        source = self.root / "sample.wav"
        destination = self.root / "copy.wav"
        source.write_bytes(b"original audio")
        def partial_copy(input_file, output_file, *args, **kwargs):
            output_file.write(input_file.read(3))
            raise OSError("disk full fixture")
        with mock.patch.object(ableton_tags.shutil, "copyfileobj", side_effect=partial_copy):
            with self.assertRaisesRegex(OSError, "disk full fixture"):
                ableton_tags.transfer_sample(str(source), str(destination), copy=True)
        self.assertEqual(b"original audio", source.read_bytes())
        self.assertFalse(destination.exists())

    def test_existing_copy_destination_is_never_overwritten_or_removed(self):
        source = self.root / "sample.wav"
        destination = self.root / "copy.wav"
        source.write_bytes(b"source")
        destination.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            ableton_tags.transfer_sample(str(source), str(destination), copy=True)
        self.assertEqual(b"source", source.read_bytes())
        self.assertEqual(b"existing", destination.read_bytes())

    def test_failed_copy_metadata_preservation_removes_output(self):
        source = self.root / "sample.wav"
        destination = self.root / "copy.wav"
        source.write_bytes(b"source")
        with mock.patch.object(ableton_tags.shutil, "copystat", side_effect=OSError("metadata failure")):
            with self.assertRaisesRegex(OSError, "metadata failure"):
                ableton_tags.transfer_sample(str(source), str(destination), copy=True)
        self.assertFalse(destination.exists())
        self.assertEqual(b"source", source.read_bytes())

    def test_nested_routes_support_both_separators_and_preview_counts_once(self):
        source = self.root / "lead.fxp"
        source.write_bytes(b"preset")
        sorter_engine.SYNTH_EXTS = {".fxp": r"My Synth\Presets"}
        sorter = sorter_engine.ParallelLibrarySorter(
            str(self.root), str(self.root / "library"), ImmediateWindow(), lambda _: None,
            lambda *_: None, preview_only=True,
        )
        sorter.process_single_file(str(self.root), source.name)
        self.assertEqual([], sorter.operation_errors)
        self.assertEqual(1, sorter.processed_files)
        self.assertEqual(
            str(self.root / "library" / "My Synth" / "Presets"),
            sorter.preview_records[0]["destination"],
        )

    def test_cancel_during_scan_completes_exactly_once(self):
        incoming = self.root / "incoming"
        incoming.mkdir()
        (incoming / "kick.wav").write_bytes(b"sample")
        callbacks = []
        completed = threading.Event()
        sorter = sorter_engine.ParallelLibrarySorter(
            str(incoming), str(self.root / "library"), ImmediateWindow(), lambda _: None,
            lambda stats, mode: (callbacks.append((stats, mode)), completed.set()),
            copy_mode=True,
        )
        scandir = os.scandir
        def cancel_on_scan(path):
            sorter.cancel()
            return scandir(path)
        with mock.patch.object(sorter_engine, "harvest_ableton_metadata", return_value={}), mock.patch.object(
            sorter_engine, "get_all_indexed_asset_tags", return_value={}
        ), mock.patch.object(sorter_engine.os, "scandir", side_effect=cancel_on_scan):
            # Add a directory so the scanner observes cancellation on its next iteration.
            (incoming / "nested").mkdir()
            sorter.start_parallel_sort()
            sorter.worker_thread.join(5)
        self.assertFalse(sorter.is_running())
        self.assertTrue(completed.is_set())
        self.assertEqual(1, len(callbacks))
        self.assertFalse((self.root / "library").exists())

    def test_preview_never_calls_index_writer(self):
        source = self.root / "lead.fxp"
        source.write_bytes(b"preset")
        sorter = sorter_engine.ParallelLibrarySorter(
            str(self.root), str(self.root / "library"), ImmediateWindow(), lambda _: None,
            lambda *_: None, preview_only=True,
        )
        with mock.patch.object(sorter_engine, "index_asset", side_effect=OSError("index unavailable")) as writer:
            sorter.process_single_file(str(self.root), source.name)
        writer.assert_not_called()
        self.assertEqual(0, sorter.stats["Errors/Skipped Files"])
        self.assertEqual([], sorter.operation_errors)
        self.assertTrue(source.exists())

    def test_skipped_undo_can_be_retried_without_archiving_log(self):
        source = self.root / "incoming" / "sample.wav"
        source.parent.mkdir()
        source.write_bytes(b"obstruction")
        destination = self.root / "library" / "sample.wav"
        destination.parent.mkdir()
        destination.write_bytes(b"original")
        log = sorter_engine._new_move_log_path()
        sorter_engine._append_move_record(
            log, str(source), str(destination),
            destination_identity=sorter_engine._file_identity(destination),
        )
        result = sorter_engine.undo_move_log(log)
        self.assertEqual(1, result["skipped"])
        self.assertTrue(Path(log).exists())
        self.assertFalse(Path(log + ".undone").exists())
        source.unlink()
        result = sorter_engine.undo_move_log(log)
        self.assertEqual(1, result["restored"])
        self.assertEqual([], result["errors"])
        self.assertEqual(b"original", source.read_bytes())
        self.assertTrue(Path(log + ".undone").exists())

    def test_completed_duplicate_undo_is_not_repeated_on_retry(self):
        incoming = self.root / "incoming"
        incoming.mkdir()
        library = self.root / "library"
        target = library / "Samples" / "One-Shots" / "Kicks"
        target.mkdir(parents=True)
        sorter_engine.DRUM_KEYWORDS = {r"\bkick\b": "Kicks"}
        sorter = sorter_engine.ParallelLibrarySorter(
            str(incoming), str(library), ImmediateWindow(), lambda _: None, lambda *_: None,
        )
        duplicate = incoming / "kick_a.wav"
        duplicate.write_bytes(b"same audio")
        (target / duplicate.name).write_bytes(b"same audio")
        blocked = incoming / "kick_b.wav"
        blocked.write_bytes(b"other audio")
        for source in (duplicate, blocked):
            sorter.process_single_file(str(incoming), source.name)
        self.assertEqual([], sorter.operation_errors)
        blocked.write_bytes(b"obstruction")
        first = sorter_engine.undo_move_log(sorter.move_log_path)
        self.assertEqual(1, len(first["errors"]))
        self.assertIn("Original path is occupied", first["errors"][0])
        self.assertEqual((1, 1), (first["restored"], first["skipped"]))
        checkpoint = [json.loads(line) for line in Path(sorter.move_log_path).read_text().splitlines()]
        self.assertEqual(1, sum(bool(record.get("undo_complete")) for record in checkpoint))
        duplicate.write_bytes(b"edited after restored duplicate")
        blocked.unlink()
        second = sorter_engine.undo_move_log(sorter.move_log_path)
        self.assertEqual({"restored": 1, "skipped": 0, "errors": []}, second)
        self.assertEqual(b"edited after restored duplicate", duplicate.read_bytes())

    def test_undo_retries_index_reconciliation_after_files_were_restored(self):
        source = self.root / "incoming" / "sample.wav"
        destination = self.root / "library" / "sample.wav"
        destination.parent.mkdir()
        destination.write_bytes(b"audio")
        sorter_engine.index_asset(str(destination), str(destination.parent), "fixture", 1, [])
        log = sorter_engine._new_move_log_path()
        sorter_engine._append_move_record(
            log, str(source), str(destination),
            destination_identity=sorter_engine._file_identity(destination),
        )
        with mock.patch.object(sorter_engine, "_cache_ableton_tags", side_effect=OSError("index fixture")):
            first = sorter_engine.undo_move_log(log)
        self.assertEqual(1, first["restored"])
        self.assertTrue(first["errors"])
        self.assertTrue(source.exists())
        second = sorter_engine.undo_move_log(log)
        self.assertEqual({"restored": 0, "skipped": 0, "errors": []}, second)
        connection = sorter_engine._asset_index_connection()
        try:
            self.assertIsNotNone(connection.execute(
                "SELECT path FROM assets WHERE path = ?", (str(source),)
            ).fetchone())
            self.assertIsNone(connection.execute(
                "SELECT path FROM assets WHERE path = ?", (str(destination),)
            ).fetchone())
        finally:
            connection.close()

    def test_partial_undo_retry_recognizes_already_restored_entries(self):
        log = sorter_engine._new_move_log_path()
        sources = []
        for name in ("first.wav", "second.wav"):
            source = self.root / "incoming" / name
            source.parent.mkdir(exist_ok=True)
            destination = self.root / "library" / name
            destination.parent.mkdir(exist_ok=True)
            destination.write_bytes(name.encode("ascii"))
            sources.append(source)
            sorter_engine._append_move_record(
                log, str(source), str(destination),
                destination_identity=sorter_engine._file_identity(destination),
            )
        sources[0].write_bytes(b"obstruction")
        first = sorter_engine.undo_move_log(log)
        self.assertEqual((1, 1), (first["restored"], first["skipped"]))
        self.assertEqual(1, sorter_engine.describe_move_log(log)[0])
        # A completed undo must stay completed even if that restored source changes.
        sources[1].write_bytes(b"edited after successful undo")
        sources[0].unlink()
        second = sorter_engine.undo_move_log(log)
        self.assertEqual(1, second["restored"])
        self.assertEqual(0, second["skipped"])
        self.assertEqual([], second["errors"])
        self.assertTrue(Path(log + ".undone").exists())

    def test_failed_or_cancelled_organize_preview_cannot_report_clean_plan(self):
        for cancelled in (False, True):
            panel = mock.MagicMock()
            panel.preview_sorter.preview_records = []
            panel.preview_sorter.cancel_event.is_set.return_value = cancelled
            panel.preview_sorter.operation_errors = [] if cancelled else [{
                "source": "library", "destination": "", "operation": "pipeline", "error": "access denied",
            }]
            with self.subTest(cancelled=cancelled), mock.patch(
                "tab_organize.show_notice"
            ) as notice, mock.patch("tab_organize.themed_dialog") as start:
                result = JobResult(
                    "Organization",
                    JobOutcome.CANCELLED if cancelled else JobOutcome.FAILED,
                    processed=1,
                    total=1,
                    error_count=int(not cancelled),
                    preview=True,
                )
                OrganizeTab.show_preview_results(panel, result)
            self.assertNotEqual("No planned moves", notice.call_args.kwargs["heading"])
            self.assertIn("incomplete", notice.call_args.args[2].lower())
            start.assert_not_called()
            panel.execute_library_restructure.assert_not_called()
            self.assertEqual(0, panel.progress_bar.__setitem__.call_args.args[1])

    def test_failed_cleanup_warns_instead_of_reporting_success(self):
        panel = mock.MagicMock()
        panel.active_sorter.cancel_event.is_set.return_value = False
        panel.active_sorter.operation_errors = [{
            "source": "source.wav", "destination": "dest.wav",
            "operation": "move", "error": "access denied",
        }]
        with mock.patch(
            "tab_organize.messagebox.showwarning"
        ) as warning, mock.patch("tab_organize.messagebox.showinfo") as success:
            OrganizeTab.handle_execution_complete(
                panel,
                JobResult(
                    "Organization", JobOutcome.FAILED, processed=1, total=1,
                    error_count=1, counts={"Errors/Skipped Files": 1},
                ),
            )
        warning.assert_called_once()
        success.assert_not_called()
        self.assertIn("review", warning.call_args.args[1].lower())
        self.assertNotIn("verified clean", panel.status_lbl.config.call_args.kwargs["text"])

    def test_successful_and_cancelled_cleanup_have_distinct_outcomes(self):
        for cancelled in (False, True):
            panel = mock.MagicMock()
            panel.active_sorter.cancel_event.is_set.return_value = cancelled
            panel.active_sorter.operation_errors = []
            with self.subTest(cancelled=cancelled), mock.patch("tab_organize.messagebox.showwarning") as warning, mock.patch(
                "tab_organize.messagebox.showinfo"
            ) as success:
                OrganizeTab.handle_execution_complete(
                    panel,
                    JobResult(
                        "Organization",
                        JobOutcome.CANCELLED if cancelled else JobOutcome.COMPLETED,
                    ),
                )
            self.assertEqual(int(cancelled), warning.call_count)
            self.assertEqual(int(not cancelled), success.call_count)
            self.assertEqual(0 if cancelled else 100, panel.progress_bar.__setitem__.call_args.args[1])
            panel.winfo_toplevel().event_generate.assert_called_once_with(
                "<<LibraryChanged>>", when="tail"
            )


if __name__ == "__main__":
    unittest.main()
