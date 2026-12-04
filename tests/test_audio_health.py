import os
import queue
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest import mock
import wave
from collections import deque

import audio_health_dialog
import gui_theme
import library_jobs
import sorter_engine


class AudioHealthRefreshTests(unittest.TestCase):
    def test_start_failure_refreshes_controls_without_changing_results(self):
        dialog = mock.Mock()
        dialog.busy = False
        dialog.paths = ("sound.wav",)
        dialog.results = {"sound.wav": {"status": "Possible problem"}}
        with mock.patch.object(gui_theme, "start_background_job",
                               side_effect=RuntimeError("thread unavailable")):
            audio_health_dialog.AudioHealthDialog.start(dialog)
        self.assertFalse(dialog.busy)
        self.assertEqual({"sound.wav": {"status": "Possible problem"}}, dialog.results)
        self.assertIn("Could not start", dialog.status.set.call_args.args[0])
        dialog.update_buttons.assert_called_once()

    def test_check_records_identity_only_when_file_is_unchanged(self):
        for after, expected in (((1,), "Possible problem"), ((2,), "Not checked this run")):
            with self.subTest(after=after):
                dialog = mock.Mock()
                dialog.busy = False
                dialog.paths = ("sound.wav",)
                dialog.folder = None
                dialog.messages = queue.Queue()
                dialog.pending_paths = deque()
                dialog.pending_previous = deque()
                dialog.results = {}
                dialog.add_result.side_effect = lambda row: dialog.results.update({row["path"]: row})
                def inspect(**options):
                    options["paths_callback"](dialog.paths)
                    yield {"path": "sound.wav", "status": "Possible problem", "issues": ["silence"]}
                with mock.patch.object(gui_theme, "start_background_job", return_value=object()) as start, \
                        mock.patch.object(sorter_engine, "check_audio_problems", side_effect=inspect), \
                        mock.patch.object(audio_health_dialog.sound_match_dialog, "_review_file_identity",
                                          side_effect=[(1,), after]):
                    audio_health_dialog.AudioHealthDialog.start(dialog)
                    start.call_args.args[1]()
                    audio_health_dialog.AudioHealthDialog.drain(dialog)
                    audio_health_dialog.AudioHealthDialog.drain(dialog)
                self.assertEqual(expected, dialog.results["sound.wav"]["status"])
                self.assertIn("silence", dialog.results["sound.wav"]["issues"])
                self.assertEqual((1,) if expected == "Possible problem" else None,
                                 dialog.results["sound.wav"].get("_identity"))

    def test_library_reconciliation_preserves_findings_and_marks_uncertain_unchecked(self):
        dialog = mock.Mock()
        dialog.results = {
            "changed.wav": {"path": "changed.wav", "status": "Possible problem",
                            "issues": ["Possible silence"], "_identity": (1,)},
            "protected.wav": {"path": "protected.wav", "status": "No sampled problems",
                              "issues": [], "_identity": (1,)},
        }
        dialog.add_result.side_effect = lambda row: dialog.results.update({row["path"]: row})
        audio_health_dialog.AudioHealthDialog._reconcile_library(dialog, {
            "changed.wav": ("present", (2,)), "protected.wav": ("unknown", None),
        })
        self.assertEqual("Not checked this run", dialog.results["changed.wav"]["status"])
        self.assertIn("Possible silence", dialog.results["changed.wav"]["issues"])
        self.assertEqual("Not checked this run", dialog.results["protected.wav"]["status"])
        self.assertIn("0 sounds checked", dialog.status.set.call_args.args[0])

    def test_failed_recheck_retains_previous_finding(self):
        dialog = mock.Mock()
        dialog.results = {"sound.wav": {
            "path": "sound.wav", "status": "Not checked this run",
            "issues": ["Previous check: Possible problem", "Possible silence"],
        }}
        dialog.tree.exists.return_value = True
        audio_health_dialog.AudioHealthDialog.add_result(dialog, {
            "path": "sound.wav", "status": "Couldn't check", "issues": ["Access denied"],
        })
        self.assertEqual("Couldn't check", dialog.results["sound.wav"]["status"])
        self.assertIn("Possible silence", dialog.results["sound.wav"]["issues"])
        self.assertIn("Access denied", dialog.results["sound.wav"]["issues"])

    def test_interrupted_recheck_retains_previous_finding_and_unchecked_inputs(self):
        dialog = mock.Mock()
        dialog.busy = False
        dialog.paths = ("first.wav", "second.wav")
        dialog.folder = None
        dialog.messages = queue.Queue()
        dialog.pending_paths = deque()
        dialog.pending_previous = deque()
        dialog.results = {
            "first.wav": {"path": "first.wav", "status": "Possible problem",
                          "issues": ["Possible silence"]},
        }
        dialog.add_result.side_effect = lambda row: dialog.results.update({row["path"]: row})
        with mock.patch.object(gui_theme, "start_background_job", return_value=object()):
            audio_health_dialog.AudioHealthDialog.start(dialog)
        dialog.messages.put(("done", "Stopped"))
        audio_health_dialog.AudioHealthDialog.drain(dialog)
        self.assertEqual("Not checked this run", dialog.results["first.wav"]["status"])
        self.assertIn("Possible problem", dialog.results["first.wav"]["issues"][0])
        self.assertEqual("Not checked this run", dialog.results["second.wav"]["status"])
        self.assertIn("0 sounds checked", dialog.status.set.call_args.args[0])
        self.assertIn("listed sounds not checked: 2", dialog.status.set.call_args.args[0])
        dialog.filters.reset.assert_not_called()
        dialog.tree.delete.assert_not_called()


class AudioHealthTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        coordinator = library_jobs.LibraryJobCoordinator(self.folder / "jobs.lock")
        patch = mock.patch.object(library_jobs, "coordinator", coordinator)
        patch.start()
        self.addCleanup(patch.stop)

    def wav(self, name):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(44100)
            audio.writeframes(b"\0\0" * 441)
        return str(path)

    def ui(self):
        root = tk.Tk()
        root.geometry("800x600+260+160")
        root.update()
        self.addCleanup(root.destroy)
        return root

    def wait(self, root, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            root.update()
            time.sleep(0.01)
        root.update()

    def test_scoped_folder_diagnostics_keep_failures_and_never_change_files(self):
        sound = self.wav("sound.wav")
        self.wav("Backup/ignored.wav")
        bad = self.folder / "bad.wav"
        bad.write_bytes(b"not audio")
        unsupported = self.folder / "sound.m4a"
        unsupported.write_bytes(b"not a supported encoding")
        before = {path: Path(path).read_bytes() for path in (sound, bad, unsupported)}
        progress = []
        with mock.patch.object(sorter_engine, "IGNORED_DIRECTORIES", ["Backup"]):
            results = list(sorter_engine.check_audio_problems(
                folder=self.folder, progress_callback=progress.append,
            ))
        by_path = {row["path"]: row for row in results}
        self.assertEqual(set(map(str, before)), set(by_path))
        self.assertEqual("Possible problem", by_path[sound]["status"])
        self.assertEqual("Couldn't check", by_path[str(bad)]["status"])
        self.assertEqual("Not supported", by_path[str(unsupported)]["status"])
        self.assertIn("3 of 3", progress[-1])
        for path, contents in before.items():
            self.assertEqual(contents, Path(path).read_bytes())

    def test_cancellation_preserves_finished_diagnostics_and_unchecked_files(self):
        paths = [self.wav("a.wav"), self.wav("b.wav")]
        cancel = threading.Event()
        inputs = []
        results = sorter_engine.check_audio_problems(
            paths=paths, cancel_event=cancel, paths_callback=inputs.extend,
        )
        self.assertEqual(paths[0], next(results)["path"])
        cancel.set()
        with self.assertRaises(sorter_engine.BloatAnalysisCancelled):
            next(results)
        self.assertEqual(paths, inputs)
        self.assertTrue(all(os.path.isfile(path) for path in paths))

    def test_window_filters_sorts_and_fits_expanded_controls_near_its_owner(self):
        root = self.ui()
        paths = [self.wav("z.wav"), self.wav("a.wav")]
        with mock.patch.object(audio_health_dialog, "AudioPreview"):
            dialog = audio_health_dialog.AudioHealthDialog(root, paths=paths)
        self.wait(root, lambda: not dialog.busy)
        dialog.window.geometry("640x480")
        dialog.filters.toggle()
        root.update()
        self.assertEqual(gui_theme.THEME["bg_dark"], dialog.window.cget("bg"))
        for button in (dialog.play_button, dialog.run_button, dialog.stop_button, dialog.close_button):
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                 dialog.window.winfo_rootx() + dialog.window.winfo_width())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 dialog.window.winfo_rooty() + dialog.window.winfo_height())
        self.assertGreater(dialog.tree.winfo_height(), 30)
        dialog.tree.selection_set(paths[0])
        root.tk.call(dialog.tree.heading("sound", "command"))
        self.assertEqual(paths[1], dialog.tree.get_children()[0])
        self.assertEqual((paths[0],), dialog.tree.selection())
        dialog.filters.text.set("a.wav")
        dialog.filters.notify()
        self.assertEqual((paths[1],), dialog.tree.get_children())
        dialog.filters.text.set("")
        dialog.filters.notify()
        self.assertEqual(set(paths), set(dialog.tree.get_children()))
        self.assertIn("2 sounds checked", dialog.status.get())
        dialog.close()

    def test_window_stop_keeps_partial_results_and_unchecked_rows(self):
        root = self.ui()
        paths = [self.wav("a.wav"), self.wav("b.wav")]

        def inspect(**options):
            options["paths_callback"](paths)
            yield {"path": paths[0], "status": "Possible problem", "issues": ["Possible silence"]}
            options["cancel_event"].wait(5)
            raise sorter_engine.BloatAnalysisCancelled()

        with mock.patch.object(sorter_engine, "check_audio_problems", side_effect=inspect), \
                mock.patch.object(audio_health_dialog, "AudioPreview"):
            dialog = audio_health_dialog.AudioHealthDialog(root, paths=paths)
            self.wait(root, lambda: dialog.results.get(paths[0], {}).get("status") == "Possible problem")
            dialog.stop_button.invoke()
            self.wait(root, lambda: not dialog.busy)
        self.assertEqual("Not checked this run", dialog.results[paths[1]]["status"])
        self.assertIn("Stopped", dialog.status.get())
        self.assertIn("listed sounds not checked: 1", dialog.status.get())
        dialog.close()

    def test_window_reports_failure_without_discarding_completed_rows(self):
        root = self.ui()
        path = self.wav("a.wav")

        def inspect(**options):
            options["paths_callback"]((path,))
            yield {"path": path, "status": "Couldn't check", "issues": ["Read failed"]}
            raise OSError("Folder became unavailable")

        with mock.patch.object(sorter_engine, "check_audio_problems", side_effect=inspect), \
                mock.patch.object(audio_health_dialog, "AudioPreview"):
            dialog = audio_health_dialog.AudioHealthDialog(root, paths=(path,))
            self.wait(root, lambda: not dialog.busy)
        self.assertEqual("Couldn't check", dialog.results[path]["status"])
        self.assertIn("Folder became unavailable", dialog.status.get())
        dialog.close()

    def test_failed_folder_recheck_preserves_previous_finding_and_selection(self):
        root = self.ui()
        path = self.wav("a.wav")
        with mock.patch.object(audio_health_dialog, "AudioPreview"):
            dialog = audio_health_dialog.AudioHealthDialog(root, folder=self.folder)
            self.wait(root, lambda: not dialog.busy)
            dialog.tree.selection_set(path)
            with mock.patch.object(sorter_engine, "check_audio_problems",
                                   side_effect=OSError("Folder unavailable")):
                dialog.start()
                self.wait(root, lambda: not dialog.busy)
        self.assertEqual((path,), dialog.tree.selection())
        self.assertEqual("Not checked this run", dialog.results[path]["status"])
        self.assertIn("Possible problem", dialog.results[path]["issues"][0])
        self.assertIn("Folder unavailable", dialog.status.get())
        dialog.close()

    def test_external_change_marks_missing_changed_and_unverifiable_findings_unchecked(self):
        root = self.ui()
        missing, changed, protected = [self.wav(name) for name in ("missing.wav", "changed.wav", "protected.wav")]
        with mock.patch.object(audio_health_dialog, "AudioPreview"):
            dialog = audio_health_dialog.AudioHealthDialog(root, paths=(missing, changed, protected))
            self.wait(root, lambda: not dialog.busy)
            previous = {path: tuple(dialog.results[path]["issues"])
                        for path in (missing, changed, protected)}
            self.assertTrue(all(previous.values()))
            dialog.tree.selection_set(protected)
            os.remove(missing)
            with open(changed, "ab") as sound:
                sound.write(b"changed")
            identity = audio_health_dialog.sound_match_dialog._review_file_identity

            def restricted(path):
                if path == protected:
                    raise PermissionError("test")
                return identity(path)

            with mock.patch.object(audio_health_dialog.sound_match_dialog, "_review_file_identity",
                                   side_effect=restricted):
                root.event_generate("<<LibraryChanged>>", when="tail")
                self.wait(root, lambda: all(dialog.results[path]["status"] == "Not checked this run"
                                            for path in (missing, changed, protected)))
        for path, issues in previous.items():
            self.assertTrue(set(issues).issubset(dialog.results[path]["issues"]))
        self.assertEqual((protected,), dialog.tree.selection())
        self.assertIn("listed sounds not checked: 3", dialog.status.get())
        dialog.close()
        self.assertTrue(dialog._library_monitor.closed)
