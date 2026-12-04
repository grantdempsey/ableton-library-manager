import json
from pathlib import Path
import queue
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import library_state
import ableton_tags
import sorter_engine
from job_progress import JobOutcome, JobProgress, JobResult
from tab_import import ImportTab
from tab_exclusions import ExclusionsTab


class ImportRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.profile = self.root / "stable"
        self.profile.mkdir()
        for name, value in (
            ("CONFIG_FILE", str(self.profile / "library_config.json")),
            ("ASSET_INDEX_FILE", str(self.profile / "library_assets.db")),
            ("CONFIG_LOAD_ERROR", None), ("XO_CONFIG_LOAD_ERROR", None),
            ("IGNORED_DIRECTORIES", list(sorter_engine.IGNORED_DIRECTORIES)),
        ):
            patcher = mock.patch.object(sorter_engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.current = sorter_engine._default_config()
        self.current["IGNORED_DIRECTORIES"] = ["Keep current"]
        sorter_engine._write_config(self.current, create_backup=False)
        self.legacy = self.root / "old-build"
        self.legacy.mkdir()
        self.old = self.legacy / "library_config.json"
        self.old.write_text(json.dumps({"IGNORED_DIRECTORIES": ["MIDI STUFF"]}))

    def test_conflicting_legacy_skip_settings_block_sort_until_explicit_merge(self):
        library_state.migrate_legacy_state([self.legacy], self.profile)
        pending = sorter_engine.pending_legacy_exclusions()
        self.assertEqual(["MIDI STUFF"], pending[0]["missing"])
        worker = sorter_engine.ParallelLibrarySorter(
            str(self.root / "incoming"), str(self.root / "library"),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            mock.Mock(), mock.Mock(),
        )
        self.assertIsNone(worker._claim_job("Import"))
        self.assertIn("MIDI STUFF", worker.operation_errors[0]["error"])
        sorter_engine.merge_legacy_exclusions(
            self.old, expected_digest=pending[0]["digest"],
        )
        saved = json.loads(Path(sorter_engine.CONFIG_FILE).read_text())
        self.assertEqual(["Keep current", "MIDI STUFF", "No Key Info"], saved["IGNORED_DIRECTORIES"])
        self.assertEqual(self.current["DRUM_KEYWORDS"], saved["DRUM_KEYWORDS"])
        self.assertEqual([], sorter_engine.pending_legacy_exclusions())
        sorter_engine.load_external_config()
        self.assertIn("MIDI STUFF", sorter_engine.IGNORED_DIRECTORIES)
        sorter_engine.save_ignored_directories(["Keep current"])
        self.assertEqual([], sorter_engine.pending_legacy_exclusions())

    def test_changed_legacy_profile_requires_new_review(self):
        library_state.migrate_legacy_state([self.legacy], self.profile)
        digest = sorter_engine.pending_legacy_exclusions()[0]["digest"]
        self.old.write_text(json.dumps({"IGNORED_DIRECTORIES": ["changed"]}))
        original = Path(sorter_engine.CONFIG_FILE).read_bytes()
        with self.assertRaisesRegex(ValueError, "changed during review"):
            sorter_engine.merge_legacy_exclusions(self.old, expected_digest=digest)
        self.assertEqual(original, Path(sorter_engine.CONFIG_FILE).read_bytes())

    def test_registry_remembers_old_profile_when_next_build_has_no_local_state(self):
        library_state.migrate_legacy_state([self.legacy], self.profile)
        new_build = self.root / "new-build"
        new_build.mkdir()
        library_state.migrate_legacy_state([new_build], self.profile)
        self.assertEqual(str(self.old), sorter_engine.pending_legacy_exclusions()[0]["path"])

    def test_invalid_folder_entries_are_rejected_before_merging(self):
        self.old.write_text(json.dumps({"IGNORED_DIRECTORIES": [123]}))
        original = Path(sorter_engine.CONFIG_FILE).read_bytes()
        with self.assertRaisesRegex(ValueError, "folder names"):
            sorter_engine.merge_legacy_exclusions(self.old)
        self.assertEqual(original, Path(sorter_engine.CONFIG_FILE).read_bytes())

    def test_cancel_requests_safe_stop_without_enabling_another_import(self):
        worker = mock.Mock()
        worker.is_running.return_value = True
        panel = SimpleNamespace(
            active_sorter=worker, cancel_btn=mock.Mock(), write_console_message=mock.Mock(),
        )
        ImportTab.cancel_import(panel)
        worker.cancel.assert_called_once()
        panel.cancel_btn.config.assert_called_once_with(state="disabled")
        self.assertIn("Sound checks", panel.write_console_message.call_args.args[0])
        self.assertIn("Completed moves remain", panel.write_console_message.call_args.args[0])

    def test_editing_settings_during_import_does_not_enable_controls_or_hide_progress(self):
        panel = SimpleNamespace(
            reviewed_plan={"old": True}, _reviewed_settings=("old",),
            _import_pending=True, _undo_pending=False,
            apply_btn=mock.Mock(), preview_btn=mock.Mock(), export_btn=mock.Mock(),
            import_status_var=mock.Mock(),
        )
        ImportTab._invalidate_review(panel)
        self.assertIsNone(panel.reviewed_plan)
        panel.apply_btn.config.assert_not_called()
        panel.preview_btn.config.assert_not_called()
        panel.import_status_var.set.assert_not_called()
        panel.export_btn.config.assert_called_once_with(state="disabled")

    def test_exclusions_reload_before_editing_after_external_change(self):
        panel = SimpleNamespace(
            active_exclusions_set={"Old", "No Key Info"},
            refresh_exclusion_list=mock.Mock(), update_configuration_state=lambda: False,
            ent_pattern=mock.Mock(),
        )
        panel._refresh_external_exclusions = lambda: ExclusionsTab._refresh_external_exclusions(panel)
        with mock.patch.object(sorter_engine, "IGNORED_DIRECTORIES", ["New"]), \
                mock.patch("tab_exclusions.messagebox.showwarning") as warning:
            ExclusionsTab.add_exclusion_pattern(panel)
        self.assertEqual({"New", "No Key Info"}, panel.active_exclusions_set)
        panel.refresh_exclusion_list.assert_called_once()
        panel.ent_pattern.get.assert_not_called()
        warning.assert_called_once()

    def test_exclusion_removal_requires_fresh_review_after_confirmation(self):
        tree = mock.Mock()
        tree.selection.return_value = ("row",)
        tree.item.return_value = ("old",)
        panel = SimpleNamespace(
            active_exclusions_set={"Old", "No Key Info"}, tree=tree,
            _exclusion_rows={"row": {"Old"}}, update_configuration_state=lambda: False,
            refresh_exclusion_list=mock.Mock(), flush_changes_to_backend_memory=mock.Mock(),
            winfo_toplevel=lambda: None,
        )
        panel._refresh_external_exclusions = lambda: ExclusionsTab._refresh_external_exclusions(panel)

        def confirm(*_args):
            sorter_engine.IGNORED_DIRECTORIES = ["Old", "New"]
            return True

        with mock.patch.object(sorter_engine, "IGNORED_DIRECTORIES", ["Old"]), \
                mock.patch("tab_exclusions.ask_confirm", side_effect=confirm), \
                mock.patch("tab_exclusions.messagebox.showwarning") as warning:
            ExclusionsTab.remove_exclusion_pattern(panel)
        panel.flush_changes_to_backend_memory.assert_not_called()
        self.assertEqual({"Old", "New", "No Key Info"}, panel.active_exclusions_set)
        warning.assert_called_once()

    def test_partial_legacy_merge_refreshes_exclusions_after_failure(self):
        lease = mock.Mock()
        panel = SimpleNamespace(
            active_exclusions_set={"Old", "No Key Info"},
            update_configuration_state=lambda: False,
            winfo_toplevel=lambda: None,
            refresh_exclusion_list=mock.Mock(), configuration_notice=mock.Mock(),
        )
        entries = [
            {"path": "first", "digest": "one", "missing": ["First"]},
            {"path": "second", "digest": "two", "missing": ["Second"]},
        ]
        def merge(path, **_kwargs):
            if path == "second":
                raise ValueError("profile changed")
            sorter_engine.IGNORED_DIRECTORIES = ["Old", "First"]

        with mock.patch("tab_exclusions.gui_theme.claim_library_job", return_value=lease), \
                mock.patch.object(sorter_engine, "pending_legacy_exclusions", return_value=entries), \
                mock.patch.object(sorter_engine, "merge_legacy_exclusions", side_effect=merge), \
                mock.patch("tab_exclusions.ask_confirm", return_value=True), \
                mock.patch("tab_exclusions.messagebox.showerror") as error:
            ExclusionsTab.review_previous_settings(panel)
        self.assertEqual({"Old", "First", "No Key Info"}, panel.active_exclusions_set)
        panel.refresh_exclusion_list.assert_called_once()
        lease.release.assert_called_once()
        self.assertIn("1 profile(s) were merged", error.call_args.args[1])



    def test_audio_only_preview_and_copy_exclude_resources_and_preserve_originals(self):
        incoming = self.root / "MDrummer"
        incoming.mkdir()
        original = {}
        for suffix in sorter_engine.AUDIO_EXTS | {".mdDrumset", ".fxp", ".mid", ".json", ".txt"}:
            path = incoming / ("kick" + suffix.upper())
            path.write_bytes(("fixture " + suffix).encode())
            original[path] = path.read_bytes()
        samples = [str(path) for path in original if path.suffix.lower() in sorter_engine.AUDIO_EXTS]
        ableton_tags.prepare_edit(samples, "Drums|Kick").commit()
        source_snapshot = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in incoming.rglob("*") if path.is_file()
        }
        destination = self.root / "library"
        workers = []
        for preview in (True, False):
            completed = threading.Event()
            worker = sorter_engine.ParallelLibrarySorter(
                str(incoming), str(destination),
                SimpleNamespace(after=lambda _delay, callback: callback()),
                lambda _: None, lambda *_: completed.set(),
                copy_mode=True, audio_only=True, preview_only=preview,
                smart_learning_enabled=False,
            )
            worker.start_parallel_sort()
            self.assertTrue(completed.wait(30))
            worker.worker_thread.join()
            self.assertEqual([], worker.operation_errors)
            self.assertEqual(5, worker.stats["Non-audio Files Excluded"])
            self.assertEqual(len(sorter_engine.AUDIO_EXTS), worker.total_files)
            self.assertEqual(
                sorter_engine.AUDIO_EXTS,
                {Path(record["source"]).suffix.lower() for record in worker.operation_plan},
            )
            if preview:
                self.assertFalse(destination.exists())
            workers.append(worker)
        self.assertEqual(
            {r["source"]: r["destination_path"] for r in workers[0].preview_records},
            {r["source"]: r["destination_path"] for r in workers[1].operation_plan},
        )
        for path, contents in original.items():
            self.assertEqual(contents, path.read_bytes())
        self.assertEqual(source_snapshot, {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in incoming.rglob("*") if path.is_file()
        })
        for record in workers[1].operation_plan:
            self.assertEqual(original[Path(record["source"])], Path(record["destination_path"]).read_bytes())
        self.assertFalse(any(
            path.suffix.lower() in {".mddrumset", ".fxp", ".mid", ".json", ".txt"}
            for path in destination.rglob("*") if path.is_file()
            and "Ableton Folder Info" not in path.parts
        ))

    def test_audio_only_single_file_caller_cannot_route_a_drumset(self):
        source = self.root / "kick.mdDrumset"
        source.write_bytes(b"resource")
        worker = sorter_engine.ParallelLibrarySorter(
            str(self.root), str(self.root.parent / "other-library"),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            mock.Mock(), mock.Mock(), audio_only=True, copy_mode=True,
        )
        worker.process_single_file(str(self.root), source.name)
        self.assertEqual([], worker.operation_plan)
        self.assertEqual(1, worker.stats["Non-audio Files Excluded"])
        self.assertTrue(source.exists())

    def test_audio_only_rejects_overlapping_targets_before_work(self):
        for copy, destination in (
            (False, self.root / "nested"),
            (True, self.root),
            (True, self.root / "nested"),
        ):
            with self.subTest(copy=copy, destination=destination):
                done = mock.Mock()
                worker = sorter_engine.ParallelLibrarySorter(
                    str(self.root), str(destination),
                    SimpleNamespace(after=lambda _delay, callback: callback()),
                    mock.Mock(), done, audio_only=True, copy_mode=copy,
                )
                worker.start_parallel_sort()
                done.assert_called_once()
                self.assertIsNone(worker.worker_thread)
                self.assertEqual(1, len(worker.operation_errors))
                self.assertEqual([], worker.operation_plan)

    def test_import_ui_always_includes_supported_presets_in_move_preview(self):
        panel = mock.MagicMock()
        panel.active_sorter = None
        panel.winfo_toplevel.return_value._closing = False
        panel.src_dir_var.get.return_value = str(self.root)
        panel.dest_dir_var.get.return_value = str(self.root / "library")
        panel.copy_mode_var.get.return_value = False
        with mock.patch("tab_import.gui_theme.library_job_available", return_value=True), \
                mock.patch("tab_import.ParallelLibrarySorter") as worker:
            ImportTab._start_import(panel, preview=True)
        self.assertFalse(worker.call_args.kwargs["audio_only"])
        self.assertTrue(worker.call_args.kwargs["supported_only"])
        self.assertFalse(worker.call_args.kwargs["copy_mode"])
        self.assertTrue(worker.call_args.kwargs["preview_only"])

    def test_supported_import_previews_and_copies_midi(self):
        source = self.root / "incoming"
        source.mkdir()
        for name in ("kick.wav", "clip.mid", "clip.midi", "notes.txt"):
            (source / name).write_bytes(name.encode())
        ableton_tags.prepare_edit([str(source / "kick.wav")], "Drums|Kick").commit()
        destination = self.root / "library"
        plans = []
        for preview in (True, False):
            completed = threading.Event()
            worker = sorter_engine.ParallelLibrarySorter(
                str(source), str(destination),
                SimpleNamespace(after=lambda _delay, callback: callback()),
                lambda _: None, lambda *_: completed.set(),
                copy_mode=True, supported_only=True, preview_only=preview,
                smart_learning_enabled=False,
            )
            worker.start_parallel_sort()
            self.assertTrue(completed.wait(30))
            worker.worker_thread.join()
            self.assertEqual([], worker.operation_errors)
            plans.append({Path(item["source"]).name for item in worker.operation_plan})
        self.assertEqual({"kick.wav", "clip.mid", "clip.midi"}, plans[0])
        self.assertEqual(plans[0], plans[1])
        self.assertEqual({"clip.mid", "clip.midi"}, {
            path.name for path in destination.rglob("*")
            if path.suffix.lower() in {".mid", ".midi"}
        })

    def test_mixed_sources_plan_collisions_together_and_undo_both_roots(self):
        source = self.root / "incoming"
        stage = self.root / "staged"
        source.mkdir()
        stage.mkdir()
        loose = source / "clip.mid"
        extracted = stage / "clip.mid"
        loose.write_bytes(b"loose")
        extracted.write_bytes(b"archive")
        destination = self.root / "library"
        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(source), str(destination),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _: None, lambda *_: done.set(), copy_mode=False,
            supported_only=True, additional_sources=(str(stage),),
            smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(done.wait(30))
        worker.worker_thread.join()
        self.assertEqual([], worker.operation_errors)
        paths = {Path(record["destination_path"]) for record in worker.operation_plan}
        self.assertEqual(2, len(paths))
        self.assertEqual({b"loose", b"archive"}, {path.read_bytes() for path in paths})
        records = [json.loads(line) for line in Path(worker.move_log_path).read_text().splitlines()]
        self.assertEqual({str(source), str(stage)}, {record["source_root"] for record in records})
        self.assertFalse(sorter_engine.undo_move_log(worker.move_log_path)["errors"])
        self.assertEqual(b"loose", loose.read_bytes())
        self.assertEqual(b"archive", extracted.read_bytes())

    def test_mixed_preview_rejects_changes_in_either_source(self):
        source = self.root / "incoming"
        stage = self.root / "staged"
        source.mkdir()
        stage.mkdir()
        loose = source / "loose.mid"
        extracted = stage / "archive.mid"
        for path in (loose, extracted):
            path.write_bytes(b"original")
        destination = self.root / "library"
        for changed in (loose, extracted):
            with self.subTest(changed=changed):
                done = threading.Event()
                def make_worker(**options):
                    return sorter_engine.ParallelLibrarySorter(
                        str(source), str(destination),
                        SimpleNamespace(after=lambda _delay, callback: callback()),
                        lambda _: None, lambda *_: done.set(), copy_mode=True,
                        supported_only=True, additional_sources=(str(stage),),
                        smart_learning_enabled=False, **options,
                    )
                preview = make_worker(preview_only=True)
                preview.start_parallel_sort()
                self.assertTrue(done.wait(30))
                preview.worker_thread.join()
                self.assertEqual([], preview.operation_errors)
                changed.write_bytes(b"changed content")
                done.clear()
                worker = make_worker(approved_plan=preview.reviewed_plan)
                worker.start_parallel_sort()
                self.assertTrue(done.wait(30))
                worker.worker_thread.join()
                self.assertTrue(any("stale" in error["error"] for error in worker.operation_errors))
                self.assertFalse(destination.exists())
                changed.write_bytes(b"original")

    def test_mixed_sources_merge_identical_files_and_undo_both(self):
        source = self.root / "incoming"
        stage = self.root / "staged"
        source.mkdir()
        stage.mkdir()
        for root in (source, stage):
            (root / "clip.mid").write_bytes(b"same MIDI")
        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(source), str(self.root / "library"),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _: None, lambda *_: done.set(), copy_mode=False,
            supported_only=True, additional_sources=(str(stage),),
            smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(done.wait(30))
        worker.worker_thread.join()
        self.assertEqual([], worker.operation_errors)
        self.assertEqual({"move", "duplicate"}, {record["action"] for record in worker.operation_plan})
        self.assertEqual(1, len(list((self.root / "library").rglob("*.mid"))))
        self.assertFalse(sorter_engine.undo_move_log(worker.move_log_path)["errors"])
        self.assertEqual(b"same MIDI", (source / "clip.mid").read_bytes())
        self.assertEqual(b"same MIDI", (stage / "clip.mid").read_bytes())



    def test_mixed_preview_keeps_metadata_separate_for_identical_names(self):
        source = self.root / "incoming"
        stage = self.root / "staged"
        source.mkdir()
        stage.mkdir()
        for root in (source, stage):
            (root / "sound.wav").write_bytes(b"audio")
        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(source), str(self.root / "library"),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _: None, lambda *_: done.set(), copy_mode=True, preview_only=True,
            supported_only=True, additional_sources=(str(stage),),
            smart_learning_enabled=False,
        )
        metadata = {str(source): {"sound.wav": ["kick"]},
                    str(stage): {"sound.wav": ["snare"]}}
        ableton_tags.prepare_edit([str(source / "sound.wav")], "Drums|Kick").commit()
        ableton_tags.prepare_edit([str(stage / "sound.wav")], "Drums|Snare").commit()
        with mock.patch.object(sorter_engine, "harvest_ableton_metadata",
                               side_effect=lambda root: metadata[root]):
            worker.start_parallel_sort()
            self.assertTrue(done.wait(30))
            worker.worker_thread.join()
        self.assertEqual([], worker.operation_errors)
        destinations = {
            record["source"]: record["destination_path"]
            for record in worker.operation_plan
        }
        self.assertIn("Kicks", destinations[str(source / "sound.wav")])
        self.assertIn("Snares", destinations[str(stage / "sound.wav")])

    def test_mixed_sources_reject_overlapping_library_before_transfer(self):
        source = self.root / "incoming"
        stage = self.root / "staged"
        source.mkdir()
        stage.mkdir()
        (source / "loose.mid").write_bytes(b"loose")
        (stage / "archive.mid").write_bytes(b"archive")
        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(source), str(source / "library"),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _: None, lambda *_: done.set(), copy_mode=False,
            supported_only=True, additional_sources=(str(stage),),
            smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(done.wait(30))
        self.assertTrue(any("do not overlap" in item["error"] for item in worker.operation_errors))
        self.assertTrue((source / "loose.mid").exists())
        self.assertTrue((stage / "archive.mid").exists())
        self.assertFalse((source / "library").exists())

    def test_audio_only_move_preserves_resources_and_can_be_undone(self):
        incoming = self.root / "MDrummer"
        incoming.mkdir()
        audio = incoming / "kick.wav"
        resource = incoming / "kick.mdDrumset"
        audio.write_bytes(b"audio")
        resource.write_bytes(b"resource")
        ableton_tags.prepare_edit([str(audio)], "Drums|Kick").commit()
        done = threading.Event()
        worker = sorter_engine.ParallelLibrarySorter(
            str(incoming), str(self.root / "library"),
            SimpleNamespace(after=lambda _delay, callback: callback()),
            lambda _: None, lambda *_: done.set(), audio_only=True, copy_mode=False,
            smart_learning_enabled=False,
        )
        worker.start_parallel_sort()
        self.assertTrue(done.wait(30))
        worker.worker_thread.join()
        self.assertEqual([], worker.operation_errors)
        self.assertFalse(audio.exists())
        self.assertEqual(b"resource", resource.read_bytes())
        self.assertEqual(1, len(worker.operation_plan))
        self.assertEqual(
            {"restored": 1, "skipped": 0, "errors": []},
            sorter_engine.undo_move_log(worker.move_log_path),
        )
        self.assertEqual(b"audio", audio.read_bytes())
        self.assertEqual(b"resource", resource.read_bytes())

    def test_move_apply_warning_can_abort_without_creating_destination(self):
        panel = mock.MagicMock()
        panel.active_sorter = None
        panel._undo_pending = False
        panel.winfo_toplevel.return_value._closing = False
        panel.copy_mode_var.get.return_value = False
        panel.src_dir_var.get.return_value = str(self.root)
        panel.dest_dir_var.get.return_value = str(self.root / "destination")
        with mock.patch("tab_import.gui_theme.library_job_available", return_value=True), \
                mock.patch("tab_import.messagebox.askyesno", return_value=False) as confirm, \
                mock.patch("tab_import.ParallelLibrarySorter") as worker:
            ImportTab._start_import(panel, preview=False, approved_plan={"kind": "ordinary"})
        confirm.assert_called_once()
        worker.assert_not_called()
        self.assertFalse((self.root / "destination").exists())


    def test_undo_confirms_specific_log_and_uses_shared_background_job(self):
        log = self.root / "moves_1.jsonl"
        log.write_text(json.dumps({
            "source": str(self.root / "incoming" / "kick.wav"),
            "destination": str(self.root / "library" / "kick.wav"),
            "job_kind": "import", "record_id": "1", "copy_mode": False,
        }) + "\n")
        panel = SimpleNamespace(
            _undo_pending=False,
            _undo_results=queue.Queue(),
            _undo_messages=queue.Queue(),
            winfo_toplevel=lambda: SimpleNamespace(_closing=False),
            run_btn=mock.Mock(), undo_btn=mock.Mock(),
            preview_btn=mock.Mock(), apply_btn=mock.Mock(), export_btn=mock.Mock(),
        )
        def start(_owner, work, **kwargs):
            self.assertEqual("Undo Move import", kwargs["library_job"])
            work()
            return mock.Mock()
        result = {"restored": 1, "skipped": 0, "errors": []}
        with mock.patch("tab_import.gui_theme.library_job_available", return_value=True), \
                mock.patch("tab_import.filedialog.askopenfilename", return_value=str(log)), \
                mock.patch("tab_import.messagebox.askyesno", return_value=True) as confirm, \
                mock.patch("tab_import.gui_theme.start_background_job", side_effect=start), \
                mock.patch.object(sorter_engine, "undo_move_log", return_value=result) as undo:
            ImportTab.undo_move_import(panel)
        undo.assert_called_once()
        self.assertEqual(str(log), undo.call_args.args[0])
        self.assertTrue(callable(undo.call_args.kwargs["progress"]))
        undo.call_args.kwargs["progress"](1, 1)
        self.assertEqual(
            JobProgress("Import", "Moving back", 1, 1),
            panel._undo_messages.get_nowait(),
        )
        self.assertIn("Move import:", confirm.call_args.args[1])
        self.assertNotIn(str(log), confirm.call_args.args[1])
        self.assertIn("Undo this history item", confirm.call_args.args[0])
        self.assertIn("Copy imports cannot be undone", confirm.call_args.args[1])
        self.assertEqual((result, None), panel._undo_results.get_nowait())

    def test_selected_copy_history_cannot_be_confirmed_or_undone(self):
        log = self.root / "copy_1.jsonl"
        log.write_text(json.dumps({
            "source": str(self.root / "incoming" / "kick.wav"),
            "destination": str(self.root / "library" / "kick.wav"),
            "job_kind": "import", "record_id": "1", "copy_mode": True,
        }) + "\n")
        panel = SimpleNamespace(
            _undo_pending=False, _undo_results=queue.Queue(),
            winfo_toplevel=lambda: SimpleNamespace(_closing=False),
        )
        with mock.patch("tab_import.gui_theme.library_job_available", return_value=True), \
                mock.patch("tab_import.messagebox.askyesno") as confirm, \
                mock.patch("tab_import.messagebox.showerror") as error, \
                mock.patch.object(sorter_engine, "undo_move_log") as undo:
            ImportTab.undo_move_import(panel, str(log))
        confirm.assert_not_called()
        undo.assert_not_called()
        error.assert_called_once()
        self.assertIn("Copy imports cannot be undone", error.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
