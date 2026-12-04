import os
import ctypes
import errno
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import archive_import
import sorter_engine


class ArchiveImportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name

    def make_archive(self, name, members):
        path = os.path.join(self.root, name)
        with zipfile.ZipFile(path, "w") as archive:
            for member, contents in members.items():
                archive.writestr(member, contents)
        return path

    def test_batch_staging_preserves_pack_context_and_reports_supported_files(self):
        first = self.make_archive(
            "Pack One.zip",
            {
                "Samples/kick.wav": b"kick",
                "Samples/keys.aifc": b"keys",
                "docs/readme.txt": b"read me",
            },
        )
        second = self.make_archive(
            "Pack Two.zip",
            {"Loops/beat.wav": b"beat"},
        )
        result = archive_import.stage_zip_files([first, second])
        self.addCleanup(lambda: __import__("shutil").rmtree(result["stage"], ignore_errors=True))

        self.assertEqual(2, len(result["archives"]))
        self.assertEqual(3, result["supported"])
        self.assertTrue(os.path.isfile(os.path.join(result["stage"], "Pack One", "Samples", "kick.wav")))
        self.assertTrue(os.path.isfile(os.path.join(result["stage"], "Pack Two", "Loops", "beat.wav")))
        self.assertTrue(os.path.exists(first))
        self.assertTrue(os.path.exists(second))
        self.assertEqual(
            os.path.join(result["stage"], "Pack One"),
            result["archive_roots"][first],
        )

    @unittest.skipUnless(os.name == "nt", "Windows normalizes trailing spaces and dots")
    def test_windows_staging_handles_archive_names_with_trailing_spaces_or_dots(self):
        names = ("Pack .zip", "Pack..zip", "Pack.zip")
        paths = [
            self.make_archive(name, {
                "Alchemy Presets Free Sampler/Alchemy Presets - Installation and User Guide.pdf": name.encode(),
                "Samples/kick.wav": name.encode(),
            })
            for name in names
        ]
        for staging_root in (None, self.root):
            with self.subTest(staging_root=staging_root):
                result = archive_import.stage_zip_files(paths, staging_root=staging_root)
                self.addCleanup(lambda stage=result["stage"]: __import__("shutil").rmtree(stage, ignore_errors=True))
                roots = [result["archive_roots"][path] for path in paths]
                self.assertEqual(3, len({os.path.normcase(os.path.realpath(root)) for root in roots}))
                for path, root, name in zip(paths, roots, names):
                    self.assertEqual(name.encode(), Path(root, "Samples", "kick.wav").read_bytes())
                    self.assertTrue(os.path.isfile(path))

    def test_folder_staging_ignores_legacy_zip_recovery(self):
        archive = self.make_archive("pack.zip", {"kick.wav": b"kick"})
        self.make_archive("pack.zip.alm-undo-" + "a" * 32 + ".zip", {"old.wav": b"old"})
        result = archive_import.stage_zip_folder(self.root)
        self.addCleanup(lambda: __import__("shutil").rmtree(result["stage"], ignore_errors=True))
        self.assertEqual([archive], [item["path"] for item in result["archives"]])

    def test_missing_staging_folder_refuses_a_linked_ancestor_before_creation(self):
        archive = self.make_archive("pack.zip", {"kick.wav": b"audio"})
        ancestor = Path(self.root, "linked")
        ancestor.mkdir()
        staging = ancestor / "not-created"
        original = Path.is_symlink
        with mock.patch.object(
            Path, "is_symlink", autospec=True,
            side_effect=lambda path: path == ancestor or original(path),
        ):
            with self.assertRaisesRegex(ValueError, "linked paths"):
                archive_import.stage_zip_files([archive], staging_root=staging)
        self.assertFalse(staging.exists())
        self.assertTrue(os.path.isfile(archive))

    def test_path_traversal_is_rejected(self):
        archive = self.make_archive("unsafe.zip", {"../escape.wav": b"no"})

        with self.assertRaisesRegex(ValueError, "escapes"):
            archive_import.inspect_archive(archive)

    def test_batch_failure_identifies_the_archive_and_preserves_originals(self):
        good = self.make_archive("good.zip", {"kick.wav": b"audio"})
        bad = self.make_archive("bad.zip", {"../escape.wav": b"no"})
        with self.assertRaises(archive_import.ArchiveStageError) as caught:
            archive_import.stage_zip_files([good, bad])
        self.assertEqual(os.path.abspath(bad), caught.exception.archive_path)
        self.assertIn("escapes", caught.exception.reason)
        self.assertTrue(os.path.isfile(good))
        self.assertTrue(os.path.isfile(bad))

    def test_extraction_failure_identifies_archive(self):
        path = self.make_archive("failed.zip", {"kick.wav": b"audio"})
        with mock.patch.object(archive_import, "_extract_archive", side_effect=OSError("disk full")):
            with self.assertRaises(archive_import.ArchiveStageError) as caught:
                archive_import.stage_zip_files([path], staging_root=self.root)
        self.assertEqual(os.path.abspath(path), caught.exception.archive_path)
        self.assertIn("disk full", caught.exception.reason)
        self.assertTrue(os.path.isfile(path))

    def test_extract_rejects_existing_link_outside_staging(self):
        archive = self.make_archive("linked.zip", {"linked/escape.wav": b"no"})
        destination = Path(self.root, "stage")
        destination.mkdir()
        outside = Path(self.root, "outside")
        outside.mkdir()
        try:
            os.symlink(outside, destination / "linked", target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Cannot create a test symlink: {error}")
        with self.assertRaisesRegex(ValueError, "escapes"):
            archive_import._extract_archive(archive, destination)
        self.assertFalse((outside / "escape.wav").exists())

    def test_extract_rejects_resolved_path_outside_staging(self):
        archive = self.make_archive("redirected.zip", {"linked/escape.wav": b"no"})
        destination = Path(self.root, "stage")
        realpath = os.path.realpath

        def redirected(path):
            if os.fspath(path).endswith(os.path.join("linked", "escape.wav")):
                return os.path.join(self.root, "outside", "escape.wav")
            return realpath(path)

        with mock.patch.object(archive_import.os.path, "realpath", side_effect=redirected):
            with self.assertRaisesRegex(ValueError, "escapes"):
                archive_import._extract_archive(archive, destination)
        self.assertFalse(Path(self.root, "outside", "escape.wav").exists())

    def test_absolute_and_duplicate_paths_are_rejected(self):
        absolute = self.make_archive("absolute.zip", {"/escape.wav": b"no"})
        with self.assertRaisesRegex(ValueError, "absolute"):
            archive_import.inspect_archive(absolute)

        duplicate = os.path.join(self.root, "duplicate.zip")
        with zipfile.ZipFile(duplicate, "w") as archive:
            archive.writestr("kick.wav", b"one")
            archive.writestr("kick.wav", b"two")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            archive_import.inspect_archive(duplicate)

    def test_empty_root_directory_marker_is_ignored_when_staging(self):
        path = self.make_archive("root-marker.zip", {
            "/": b"",
            "Samples/kick.wav": b"kick",
        })
        result = archive_import.stage_zip_files([path], staging_root=self.root)
        self.addCleanup(lambda: __import__("shutil").rmtree(result["stage"], ignore_errors=True))
        self.assertEqual(1, result["entries"])
        self.assertEqual(b"kick", Path(result["stage"], "root-marker", "Samples", "kick.wav").read_bytes())
        self.assertTrue(os.path.isfile(path))

    def test_root_marker_does_not_allow_absolute_paths_or_nonempty_entries(self):
        for name, members in (
            ("absolute.zip", {"/": b"", "/escape.wav": b"no"}),
            ("nonempty-root.zip", {"/": b"not empty"}),
            ("double-root.zip", {"//": b""}),
        ):
            with self.subTest(name=name):
                path = self.make_archive(name, members)
                with self.assertRaisesRegex(ValueError, name + ".*absolute"):
                    archive_import.stage_zip_files([path], staging_root=self.root)
                self.assertTrue(os.path.isfile(path))

        backslash = os.path.join(self.root, "backslash-root.zip")
        with zipfile.ZipFile(backslash, "w") as archive:
            info = zipfile.ZipInfo("marker")
            info.filename = "\\"
            archive.writestr(info, b"")
        with self.assertRaisesRegex(ValueError, "absolute"):
            archive_import.stage_zip_files([backslash], staging_root=self.root)

        link = os.path.join(self.root, "root-link.zip")
        with zipfile.ZipFile(link, "w") as archive:
            info = zipfile.ZipInfo("/")
            info.create_system = 3
            info.external_attr = (0o120777 << 16)
            archive.writestr(info, b"")
        with self.assertRaisesRegex(ValueError, "absolute"):
            archive_import.stage_zip_files([link], staging_root=self.root)

    def test_staged_identity_detects_archive_changes(self):
        path = self.make_archive("changing.zip", {"Samples/kick.wav": b"kick"})
        summary = archive_import.inspect_archive(path)
        with open(path, "ab") as handle:
            handle.write(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            archive_import._extract_archive(path, os.path.join(self.root, "stage"), summary)

    def test_move_retains_archive_for_undo_and_restores_it(self):
        path = self.make_archive("undo.zip", {"Samples/kick.wav": b"kick"})
        expected = archive_import.inspect_archive(path)["identity"]
        log_path = os.path.join(self.root, "moves_test.jsonl")
        Path(log_path).write_text("")

        class Worker:
            move_log_path = log_path
            cancel_event = threading.Event()

            def log_move(self, source, destination, **details):
                return sorter_engine._append_move_record(
                    self.move_log_path, source, destination, **details,
                )

        recovery = sorter_engine.archive_zip_for_undo(
            Worker(), path, expected,
        )
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.isfile(recovery))
        self.assertEqual(
            {"size": expected["size"], "sha256": expected["sha256"]},
            {key: sorter_engine._file_identity(recovery)[key] for key in ("size", "sha256")},
        )
        with mock.patch.object(
            sorter_engine, "_asset_index_connection",
            return_value=sorter_engine.sqlite3.connect(":memory:"),
        ):
            result = sorter_engine.undo_move_log(log_path)
        self.assertEqual({"restored": 1, "skipped": 0, "errors": []}, result)
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(os.path.isfile(recovery))
        self.assertTrue(os.path.samefile(path, recovery))

    def test_archive_changed_after_staging_is_left_in_place(self):
        path = self.make_archive("changed.zip", {"Samples/kick.wav": b"kick"})
        expected = archive_import.inspect_archive(path)["identity"]
        log_path = os.path.join(self.root, "moves_changed.jsonl")
        Path(log_path).write_text("")

        class Worker:
            move_log_path = log_path
            cancel_event = threading.Event()

            def log_move(self, source, destination, **details):
                return sorter_engine._append_move_record(
                    self.move_log_path, source, destination, **details,
                )

        Path(path).write_bytes(b"concurrent replacement")
        with self.assertRaisesRegex(ValueError, "changed since staging"):
            sorter_engine.archive_zip_for_undo(Worker(), path, expected)
        self.assertEqual(b"concurrent replacement", Path(path).read_bytes())
        self.assertEqual("", Path(log_path).read_text())

    def test_recovery_path_created_after_check_is_not_replaced(self):
        path = self.make_archive("race.zip", {"Samples/kick.wav": b"kick"})
        original = Path(path).read_bytes()
        expected = archive_import.inspect_archive(path)["identity"]
        log_path = os.path.join(self.root, "moves_race.jsonl")
        Path(log_path).write_text("")
        raced = {}

        class Worker:
            cancel_event = threading.Event()

            def log_move(self, source, destination, **details):
                raced["path"] = destination
                Path(destination).write_bytes(b"concurrent recovery file")
                return sorter_engine._append_move_record(
                    log_path, source, destination, **details,
                )

        with self.assertRaises(FileExistsError):
            sorter_engine.archive_zip_for_undo(Worker(), path, expected)
        self.assertEqual(original, Path(path).read_bytes())
        self.assertEqual(b"concurrent recovery file", Path(raced["path"]).read_bytes())

    def test_posix_no_replace_uses_exclusive_atomic_rename(self):
        for platform, function, expected_args in (
            ("linux", "renameat2", (-100, b"source", -100, b"recovery", 1)),
            ("darwin", "renamex_np", (b"source", b"recovery", 4)),
        ):
            with self.subTest(platform=platform):
                def collision(*_args):
                    ctypes.set_errno(errno.EEXIST)
                    return -1
                rename = mock.Mock(side_effect=collision)
                libc = SimpleNamespace(**{function: rename})
                with mock.patch.object(sorter_engine.os, "name", "posix"), \
                        mock.patch.object(sorter_engine.sys, "platform", platform), \
                        mock.patch.object(ctypes, "CDLL", return_value=libc):
                    with self.assertRaises(FileExistsError):
                        sorter_engine._rename_zip_no_replace("source", "recovery")
                rename.assert_called_once_with(*expected_args)

    def test_missing_atomic_rename_fails_without_fallback(self):
        with mock.patch.object(sorter_engine.os, "name", "posix"), \
                mock.patch.object(sorter_engine.sys, "platform", "linux"), \
                mock.patch.object(ctypes, "CDLL", return_value=SimpleNamespace()), \
                mock.patch.object(sorter_engine.os, "rename") as rename, \
                mock.patch.object(sorter_engine.os, "link") as link:
            with self.assertRaises(OSError):
                sorter_engine._rename_zip_no_replace("source", "recovery")
        rename.assert_not_called()
        link.assert_not_called()

    def test_source_replaced_before_move_is_retained_and_reported(self):
        path = self.make_archive("source-race.zip", {"kick.wav": b"kick"})
        original = Path(path).read_bytes()
        expected = archive_import.inspect_archive(path)["identity"]
        log_path = os.path.join(self.root, "moves_source_race.jsonl")
        previous = os.path.join(self.root, "original-held-by-other-process")
        recovery = {}

        class Worker:
            cancel_event = threading.Event()

            def log_move(self, source, destination, **details):
                recovery["path"] = destination
                os.rename(source, previous)
                Path(source).write_bytes(b"concurrent replacement")
                return sorter_engine._append_move_record(
                    log_path, source, destination, **details,
                )

        with self.assertRaisesRegex(ValueError, "retained for manual recovery"):
            sorter_engine.archive_zip_for_undo(Worker(), path, expected)
        self.assertEqual(original, Path(previous).read_bytes())
        self.assertEqual(b"concurrent replacement", Path(recovery["path"]).read_bytes())

    def test_changed_or_occupied_archive_is_never_overwritten(self):
        path = self.make_archive("occupied.zip", {"Samples/kick.wav": b"kick"})
        expected = archive_import.inspect_archive(path)["identity"]
        log_path = os.path.join(self.root, "moves_occupied.jsonl")
        Path(log_path).write_text("")

        class Worker:
            move_log_path = log_path
            cancel_event = threading.Event()

            def log_move(self, source, destination, **details):
                return sorter_engine._append_move_record(
                    self.move_log_path, source, destination, **details,
                )

        recovery = sorter_engine.archive_zip_for_undo(Worker(), path, expected)
        Path(path).write_bytes(b"new concurrent file")
        with mock.patch.object(
            sorter_engine, "_asset_index_connection",
            return_value=sorter_engine.sqlite3.connect(":memory:"),
        ):
            result = sorter_engine.undo_move_log(log_path)
        self.assertEqual(0, result["restored"])
        self.assertEqual(1, result["skipped"])
        self.assertTrue(result["errors"])
        self.assertEqual(b"new concurrent file", Path(path).read_bytes())
        self.assertTrue(os.path.isfile(recovery))


if __name__ == "__main__":
    unittest.main()
