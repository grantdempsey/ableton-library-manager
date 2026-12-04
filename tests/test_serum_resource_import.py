import os
import json
from pathlib import Path
import stat
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import serum_presets
import performance_log
import library_jobs
import sorter_engine
from job_progress import JobOutcome, JobProgress, JobResult
from tab_import import ImportTab


class ImmediateWindow:
    def after(self, _delay, callback):
        callback()


class SerumResourceImportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for target, attribute, value in (
            (sorter_engine, "ASSET_INDEX_FILE", str(self.root / "assets.db")),
            (sorter_engine, "CONFIG_FILE", str(self.root / "config.json")),
        ):
            patcher = mock.patch.object(target, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(
            library_jobs,
            "coordinator",
            library_jobs.LibraryJobCoordinator(self.root / "library_jobs.lock"),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.source = self.root / "Xfer" / "Serum 2 Presets"
        self.library = self.root / "User Library"
        self.target = self.library / "Serum 2 Presets"
        for folder in ("Presets", "Tables", "Samples", "Curves", "LFO Shapes"):
            (self.source / folder / "User").mkdir(parents=True)
        self.contents = {
            "Presets/Factory/Bass/BS Factory.SerumPreset": b"factory-preset",
            "Presets/User/Custom Pack/BS Mine.fxp": b"user-preset",
            "Tables/User/kick.wav": b"wavetable-not-a-drum",
            "Samples/User/pad.wav": b"sample-not-a-pad-preset",
            "LFO Shapes/User/shape.lfo": b"lfo",
            "System/settings.json": b'{"setting": true}',
            "Arp Patterns/Factory/a/b/c/d/e/f/g/h/pattern.arp": b"deep-resource",
            ".hidden-resource": b"hidden",
            "ReadMe.txt": b"resource-instructions",
        }
        for relative, content in self.contents.items():
            path = self.source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.original = self.snapshot(self.source)
        self.copied = dict(self.original)
        self.copied[os.path.join("Presets", "User", "Bass", "Custom Pack", "BS Mine.fxp")] = self.copied.pop(
            os.path.join("Presets", "User", "Custom Pack", "BS Mine.fxp")
        )
        self.copied_contents = dict(self.contents)
        self.copied_contents["Presets/User/Bass/Custom Pack/BS Mine.fxp"] = self.copied_contents.pop(
            "Presets/User/Custom Pack/BS Mine.fxp"
        )

    @staticmethod
    def snapshot(root):
        return {
            str(path.relative_to(root)): (
                path.read_bytes(), path.stat().st_mtime_ns
            ) for path in root.rglob("*") if path.is_file()
        }

    def run_import(self, *, preview=False, copy_mode=True, source=None, library=None, status_updates=None):
        completed = threading.Event()
        callbacks = []
        status_updates = status_updates if status_updates is not None else []
        worker = sorter_engine.SerumResourceImporter(
            str(source or self.source), str(library or self.library),
            ImmediateWindow(), status_updates.append,
            lambda stats, mode: (callbacks.append((stats, mode)), completed.set()),
            preview_only=preview, copy_mode=copy_mode,
        )
        worker.start_parallel_sort()
        self.assertTrue(completed.wait(10), "resource import did not finish")
        self.assertIsNotNone(worker.worker_thread, status_updates)
        worker.worker_thread.join(5)
        self.assertEqual(1, len(callbacks))
        return worker

    def assert_source_unchanged(self):
        self.assertEqual(self.original, self.snapshot(self.source))
        self.assertTrue((self.source / "Curves" / "User").is_dir())

    def test_nested_zip_blocks_complete_resource_copy_without_changes(self):
        archive = self.source / "Tables" / "User" / "pack.ZIP"
        archive.write_bytes(b"pack")
        original = self.snapshot(self.source)
        for preview in (True, False):
            with self.subTest(preview=preview):
                worker = self.run_import(preview=preview)
                self.assertTrue(worker.operation_errors)
                self.assertIn("Extract the pack", worker.operation_errors[0]["error"])
                self.assertFalse(self.library.exists())
                self.assertEqual(original, self.snapshot(self.source))

    def test_preview_then_copy_preserves_every_resource_and_empty_folder(self):
        with mock.patch.object(sorter_engine, "index_asset") as index:
            preview_updates = []
            preview = self.run_import(preview=True, status_updates=preview_updates)
            self.assertEqual([], preview.operation_errors)
            self.assertEqual(len(self.contents), len(preview.preview_records))
            self.assertEqual(
                len(self.contents), preview.stats["Serum 2 Resource Files Planned"]
            )
            preview_progress = [
                update for update in preview_updates if isinstance(update, JobProgress)
            ]
            self.assertEqual(len(self.contents), preview_progress[-1].completed)
            self.assertEqual(len(self.contents), preview_progress[-1].total)
            self.assertFalse(self.library.exists())
            copy_updates = []
            copied = self.run_import(status_updates=copy_updates)
            index.assert_not_called()
        self.assertEqual([], copied.operation_errors)
        self.assertEqual(len(self.contents), copied.stats["Serum 2 Resource Files Copied"])
        copy_progress = [
            update for update in copy_updates if isinstance(update, JobProgress)
        ]
        self.assertEqual(len(self.contents), copy_progress[-1].completed)
        self.assertEqual(len(self.contents), copy_progress[-1].total)
        self.assertEqual(self.copied, self.snapshot(self.target))
        self.assertTrue((self.target / "Curves" / "User").is_dir())
        self.assertFalse((self.target / "Serum 2 Presets").exists())
        self.assertFalse((self.library / "Samples").exists())
        self.assert_source_unchanged()

    def test_repeat_copy_skips_identical_files_without_touching_destination(self):
        self.assertEqual([], self.run_import().operation_errors)
        previous = self.snapshot(self.target)
        (self.target / "Presets" / "User" / "Only In Library.fxp").write_bytes(b"keep")
        repeat = self.run_import()
        self.assertEqual([], repeat.operation_errors)
        self.assertEqual(0, repeat.stats["Serum 2 Resource Files Copied"])
        self.assertEqual(len(self.contents), repeat.stats["Skipped Duplicate Items"])
        for relative, identity in previous.items():
            path = self.target / relative
            self.assertEqual(identity, (path.read_bytes(), path.stat().st_mtime_ns))
        self.assertEqual(b"keep", (self.target / "Presets" / "User" / "Only In Library.fxp").read_bytes())
        self.assert_source_unchanged()

    def test_resource_copy_logs_real_counts_and_bytes_without_content(self):
        self.run_import()
        self.run_import()
        self.run_import(preview=True)
        with next(performance_log.log_directory().glob("*.jsonl")).open(encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle]
        self.assertEqual(3, len(records))
        self.assertEqual("serum_resource_import", records[0]["operation"])
        self.assertEqual(len(self.contents), records[0]["completed_files"])
        self.assertEqual(len(self.contents), records[0]["planned_files"])
        self.assertEqual(sum(map(len, self.contents.values())), records[0]["transferred_bytes"])
        self.assertEqual(len(self.contents), records[1]["completed_files"])
        self.assertEqual(0, records[1]["transferred_bytes"])
        self.assertTrue(records[2]["preview"])
        self.assertEqual(0, records[2]["completed_files"])
        self.assertEqual(0, records[2]["transferred_bytes"])
        self.assertEqual(len(self.contents), records[2]["processed_files"])
        self.assertNotIn("BS Mine", json.dumps(records))

    def test_conflict_aborts_entire_import_before_writing_any_resource(self):
        conflict = self.target / "Tables" / "User" / "kick.wav"
        conflict.parent.mkdir(parents=True)
        conflict.write_bytes(b"existing-different-table")
        for preview in (True, False):
            with self.subTest(preview=preview):
                worker = self.run_import(preview=preview)
                self.assertEqual(1, len(worker.operation_errors))
                self.assertIn("Different resource file", worker.operation_errors[0]["error"])
                self.assertEqual(0, worker.stats["Serum 2 Resource Files Copied"])
                self.assertEqual([], worker.preview_records)
                self.assertEqual(
                    [conflict], [p for p in self.target.rglob("*") if p.is_file()]
                )
                self.assertEqual(b"existing-different-table", conflict.read_bytes())
        self.assert_source_unchanged()

    def test_resource_directory_conflicting_with_file_aborts_before_copy(self):
        self.target.mkdir(parents=True)
        (self.target / "Presets").write_bytes(b"not-a-directory")
        worker = self.run_import()
        self.assertEqual(1, len(worker.operation_errors))
        self.assertEqual(0, worker.stats["Serum 2 Resource Files Copied"])
        self.assert_source_unchanged()

    def test_move_mode_is_rejected_without_changing_originals(self):
        worker = self.run_import(copy_mode=False)
        self.assertIn("copy-only", worker.operation_errors[0]["error"])
        self.assertFalse(self.library.exists())
        self.assert_source_unchanged()

    def test_incomplete_resource_root_is_rejected_explicitly(self):
        (self.source / "Tables" / "User" / "kick.wav").unlink()
        (self.source / "Tables" / "User").rmdir()
        (self.source / "Tables").rmdir()
        worker = self.run_import()
        self.assertIn("complete Serum 2 resource folder", worker.operation_errors[0]["error"])
        self.assertFalse(self.library.exists())

    def test_overlapping_paths_are_rejected(self):
        for source, library in (
            (self.source, self.source.parent),
            (self.source, self.source / "nested-library"),
        ):
            with self.subTest(library=library):
                worker = self.run_import(source=source, library=library)
                self.assertIn("overlap", worker.operation_errors[0]["error"])
        self.assert_source_unchanged()

    def test_copy_failure_removes_partial_output_and_reports_error(self):
        def partial_copy(source, destination):
            destination.write(source.read(2))
            raise OSError("disk full fixture")
        with mock.patch.object(sorter_engine.shutil, "copyfileobj", side_effect=partial_copy):
            worker = self.run_import()
        self.assertIn("disk full fixture", worker.operation_errors[0]["error"])
        self.assertEqual(0, worker.stats["Serum 2 Resource Files Copied"])
        self.assertEqual([], [p for p in self.target.rglob("*") if p.is_file()])
        self.assert_source_unchanged()

    def test_changed_source_is_rejected_before_copy(self):
        worker = sorter_engine.SerumResourceImporter(
            str(self.source), str(self.library), ImmediateWindow(), lambda _: None, lambda *_: None
        )
        source = self.source / "ReadMe.txt"
        identity = sorter_engine._file_identity(source)
        source.write_bytes(b"changed")
        destination = self.root / "not-created.txt"
        with self.assertRaisesRegex(ValueError, "Source changed"):
            worker._copy_resource(source, destination, identity)
        self.assertFalse(destination.exists())

    def test_file_appearing_after_plan_is_not_overwritten(self):
        worker = sorter_engine.SerumResourceImporter(
            str(self.source), str(self.library), ImmediateWindow(), lambda _: None, lambda *_: None
        )
        source = self.source / "ReadMe.txt"
        destination = self.root / "created-by-another-import.txt"
        destination.write_bytes(b"keep-concurrent-file")
        with self.assertRaises(FileExistsError):
            worker._copy_resource(source, destination, sorter_engine._file_identity(source))
        self.assertEqual(b"keep-concurrent-file", destination.read_bytes())
        self.assert_source_unchanged()

    def test_successful_copy_can_fill_an_existing_resource_tree(self):
        duplicate = self.target / "Tables" / "User" / "kick.wav"
        duplicate.parent.mkdir(parents=True)
        duplicate.write_bytes(self.contents["Tables/User/kick.wav"])
        worker = self.run_import()
        self.assertEqual([], worker.operation_errors)
        self.assertEqual(1, worker.stats["Skipped Duplicate Items"])
        self.assertEqual(len(self.contents) - 1, worker.stats["Serum 2 Resource Files Copied"])
        self.assertEqual(
            self.copied_contents, {str(p.relative_to(self.target)).replace(os.sep, "/"): p.read_bytes()
                            for p in self.target.rglob("*") if p.is_file()}
        )
        self.assert_source_unchanged()

    def test_new_type_pack_collisions_stop_before_any_resource_copy(self):
        for folder, contents in (("Bass", b"one"), ("BS", b"two")):
            source = self.source / "Presets" / "User" / folder / "Example Pack" / "Same.fxp"
            source.parent.mkdir(parents=True)
            source.write_bytes(contents)
        before = self.snapshot(self.source)
        worker = self.run_import()
        self.assertEqual(1, len(worker.operation_errors))
        self.assertIn("same destination", worker.operation_errors[0]["error"])
        self.assertFalse(self.library.exists())
        self.assertEqual(before, self.snapshot(self.source))

    def test_renamed_resource_root_still_sorts_user_presets_only(self):
        renamed = self.source.with_name("Custom Xfer Folder")
        self.source.rename(renamed)
        worker = self.run_import(source=renamed)
        self.assertEqual([], worker.operation_errors)
        self.assertEqual(self.copied, self.snapshot(self.target))
        self.assertEqual(self.original, self.snapshot(renamed))

    def test_preserved_directory_cannot_collide_with_a_sorted_preset(self):
        (self.source / "Presets" / "User" / "Bass" / "Custom Pack" / "BS Mine.fxp").mkdir(
            parents=True
        )
        worker = self.run_import()
        self.assertEqual(1, len(worker.operation_errors))
        self.assertIn("planned resource folder conflicts", worker.operation_errors[0]["error"])
        self.assertFalse(self.library.exists())
        self.assert_source_unchanged()

    def test_source_links_report_an_explicit_error_even_without_symlink_privilege(self):
        original = Path.lstat
        linked_path = self.source / "ReadMe.txt"
        def inspect(path):
            if path == linked_path:
                return SimpleNamespace(st_mode=stat.S_IFLNK, st_reparse_tag=0)
            return original(path)
        with mock.patch.object(
            Path, "lstat", autospec=True, side_effect=inspect
        ):
            worker = self.run_import()
        self.assertEqual(1, len(worker.operation_errors))
        self.assertIn("Linked paths are not supported", worker.operation_errors[0]["error"])
        self.assertFalse(self.library.exists())

    def test_cancel_before_start_writes_nothing(self):
        completed = threading.Event()
        worker = sorter_engine.SerumResourceImporter(
            str(self.source), str(self.library), ImmediateWindow(), lambda _: None,
            lambda *_: completed.set(),
        )
        worker.cancel()
        worker.start_parallel_sort()
        self.assertTrue(completed.wait(5))
        worker.worker_thread.join(5)
        self.assertEqual([], worker.operation_errors)
        self.assertFalse(self.library.exists())
        self.assert_source_unchanged()

    def test_resource_detection_is_not_triggered_by_loose_presets(self):
        self.assertTrue(serum_presets.is_resource_root(str(self.source)))
        self.assertFalse(serum_presets.is_resource_root(str(self.source / "Presets" / "User")))
        renamed = self.source.with_name("Custom Xfer Folder")
        self.source.rename(renamed)
        self.assertTrue(serum_presets.is_resource_root(str(renamed)))

    def test_linked_source_entry_is_rejected_without_following_it(self):
        link = self.source / "linked-resource"
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Creating a symlink is unavailable: {error}")
        worker = self.run_import()
        self.assertIn("Linked paths are not supported", worker.operation_errors[0]["error"])
        self.assertIn(str(link), worker.operation_errors[0]["error"])
        self.assertFalse(self.library.exists())

    def test_import_ui_auto_selects_resource_copy_worker(self):
        panel = mock.MagicMock()
        panel.active_sorter = None
        panel.src_dir_var.get.return_value = str(self.source)
        panel.dest_dir_var.get.return_value = str(self.library)
        panel.copy_mode_var.get.return_value = True
        with mock.patch("tab_import.SerumResourceImporter") as resources, mock.patch(
            "tab_import.ParallelLibrarySorter"
        ) as sounds:
            ImportTab._start_import(panel, preview=True)
        resources.return_value.start_parallel_sort.assert_called_once()
        self.assertTrue(resources.call_args.kwargs["preview_only"])
        sounds.assert_not_called()
        self.assertFalse(self.library.exists())

    def test_import_ui_move_selection_warns_instead_of_removing_source(self):
        panel = mock.MagicMock()
        panel.active_sorter = None
        panel.src_dir_var.get.return_value = str(self.source)
        panel.dest_dir_var.get.return_value = str(self.library)
        panel.copy_mode_var.get.return_value = False
        with mock.patch("tab_import.SerumResourceImporter") as resources, mock.patch(
            "tab_import.messagebox.showwarning"
        ) as warning:
            ImportTab._start_import(panel, preview=True)
        warning.assert_called_once()
        self.assertIn("Copy (keep originals)", warning.call_args.args[1])
        resources.assert_not_called()
        self.assertFalse(self.library.exists())
        self.assert_source_unchanged()

    def test_completion_reports_conflicts_as_warning_not_success(self):
        panel = mock.MagicMock()
        panel.active_sorter.preview_only = False
        panel.active_sorter.zip_finalization = None
        panel.active_sorter.cancel_event.is_set.return_value = False
        panel.active_sorter.operation_errors = [{
            "operation": "Serum 2 resource import", "source": str(self.source),
            "destination": str(self.target), "error": "Conflicting resource file",
        }]
        with mock.patch("tab_import.tab_matrix.rescan_suggestions"), mock.patch(
            "tab_import.messagebox.showwarning"
        ) as warning, mock.patch("tab_import.messagebox.showinfo") as success:
            ImportTab.handle_pipeline_completion(
                panel,
                JobResult(
                    "Import", JobOutcome.FAILED, error_count=1, copy_mode=True,
                    counts={"Errors/Skipped Files": 1},
                ),
            )
        warning.assert_called_once()
        self.assertIn("Import needs review", warning.call_args.args[1])
        success.assert_not_called()

    def test_completion_alerts_user_to_actual_destination_and_manual_setup(self):
        worker = self.run_import()
        panel = mock.MagicMock()
        panel.active_sorter = worker
        panel.dest_dir_var.get.return_value = str(self.root / "different-ui-value")
        with mock.patch("tab_import.tab_matrix.rescan_suggestions"), mock.patch(
            "tab_import.messagebox.showinfo"
        ) as notice:
            ImportTab.handle_pipeline_completion(panel, worker.create_job_result())
        text = notice.call_args.args[1]
        self.assertIn(str(self.target), text)
        self.assertIn("NEXT STEP: In Serum 2", text)
        self.assertIn("not its Presets/User subfolder", text)
        self.assertIn("Places", text)
        self.assertIn("preferences were not changed automatically", text)
        self.assertIn("does not verify that Serum 2 resolves", text)
        self.assertIn("check that its dependencies load", text)
        self.assertTrue(any(str(self.target) in call.args[0]
                            for call in panel.write_console_message.call_args_list))

    def test_preview_alert_shows_destination_without_claiming_setup_is_ready(self):
        worker = self.run_import(preview=True)
        panel = mock.MagicMock()
        panel.active_sorter = worker
        with mock.patch("tab_import.tab_matrix.rescan_suggestions"), mock.patch(
            "tab_import.messagebox.showinfo"
        ) as notice:
            ImportTab.handle_pipeline_completion(panel, worker.create_job_result())
        text = notice.call_args.args[1]
        self.assertIn(str(self.target), text)
        self.assertIn("Preview complete; no files were changed", text)
        self.assertNotIn("NEXT STEP", text)


if __name__ == "__main__":
    unittest.main()
