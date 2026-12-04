import json
import hashlib
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import build_app
import sound_match
import build_info
from verify_windows_bundle import is_bundled_library


class BuildInfoTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="identity-test-", dir=Path(__file__).parent)
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        for name in ("README.md", "USER-GUIDE.md", "requirements-audio.txt", "requirements-build.txt",
                     "app.py", "audio_category_references.json"):
            (self.root / name).write_text(name, encoding="utf-8")

    def test_hash_captures_source_bytes_and_filenames(self):
        original = build_info.source_hash(self.root)
        (self.root / "app.py").write_text("different", encoding="utf-8")
        self.assertNotEqual(original, build_info.source_hash(self.root))
        after = build_info.source_hash(self.root)
        (self.root / "app.py").rename(self.root / "renamed.py")
        self.assertNotEqual(after, build_info.source_hash(self.root))

    def test_build_identity_captures_hash_and_metadata(self):
        data = build_info.create_metadata(self.root)
        self.assertEqual(build_info.source_hash(self.root), data["source_sha256"])
        self.assertEqual("packaged", data["kind"])
        for key in ("built_at_utc", "python", "platform"):
            self.assertTrue(data[key])
        self.assertEqual(
            {"app.py", "README.md", "USER-GUIDE.md", "requirements-audio.txt", "requirements-build.txt",
             "audio_category_references.json"},
            set(data["source_manifest"]),
        )
        self.assertIn("untracked", data["git_dirty_scope"])

    def test_source_run_is_identified_as_development(self):
        with mock.patch.object(build_info.sys, "frozen", False, create=True):
            self.assertEqual("development", build_info.metadata()["kind"])
            self.assertIn("Development", build_info.display_version())

    def test_audio_validation_requires_the_collected_library_inside_the_package(self):
        package = self.root / "Player.app"
        library = package / "Contents" / "Frameworks" / "libportaudio.dylib"
        host_library = self.root / "libportaudio.dylib"
        other_library = library.with_name("another.dylib")
        self.assertTrue(is_bundled_library(library, package, [library]))
        self.assertFalse(is_bundled_library(host_library, package, [host_library]))
        self.assertFalse(is_bundled_library(other_library, package, [library]))

    @unittest.skipIf(os.name == "nt", "Creating symlinks requires Windows privileges.")
    def test_audio_validation_resolves_framework_links_but_rejects_host_links(self):
        package = self.root / "Player.app"
        resources = package / "Contents" / "Resources"
        frameworks = package / "Contents" / "Frameworks"
        resources.mkdir(parents=True)
        frameworks.mkdir()
        library = frameworks / "libportaudio.dylib"
        library.write_bytes(b"bundled")
        resource_link = resources / library.name
        resource_link.symlink_to(library)
        self.assertTrue(is_bundled_library(library, package, [resource_link]))
        host_library = self.root / library.name
        host_library.write_bytes(b"host")
        resource_link.unlink()
        resource_link.symlink_to(host_library)
        self.assertFalse(is_bundled_library(host_library, package, [resource_link]))

    def test_packaged_identity_and_missing_or_invalid_metadata(self):
        data = {"schema": 1, "kind": "packaged", "source_sha256": "a" * 64,
                "git_revision": "b" * 40, "git_dirty": True,
                "built_at_utc": "2026-01-01T00:00:00+00:00",
                "python": "3.14", "platform": "Windows"}
        path = self.root / "build_info.json"
        path.write_text(json.dumps(data))
        with mock.patch.object(build_info.sys, "frozen", True, create=True), \
             mock.patch.object(build_info.sys, "_MEIPASS", str(self.root), create=True):
            self.assertEqual(data, build_info.metadata())
            self.assertIn("dirty", build_info.display_version())
            data["version"] = build_info.VERSION
            path.write_text(json.dumps(data))
            self.assertIn(f"v{build_info.VERSION}", build_info.display_version())
            data["version"] = "not a version"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                build_info.metadata()
            path.write_text("{}")
            with self.assertRaises(ValueError):
                build_info.metadata()
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                build_info.metadata()

    def test_application_reports_missing_or_invalid_packaged_identity(self):
        app_path = Path(__file__).resolve().parent.parent / "AbletonLibraryManager.pyw"
        loader = importlib.machinery.SourceFileLoader("build_identity_app", str(app_path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        with mock.patch.object(build_info.sys, "frozen", True, create=True), \
                mock.patch.object(build_info.sys, "_MEIPASS", str(self.root), create=True):
            with self.assertLogs("build_identity_app", level="ERROR") as logs:
                self.assertEqual("Build identity unavailable", module.ProductionStudioManagerApp._display_version())
                (self.root / "build_info.json").write_text("{}", encoding="utf-8")
                self.assertEqual("Build identity unavailable", module.ProductionStudioManagerApp._display_version())
            self.assertEqual(2, len(logs.records))
        with mock.patch.object(build_info, "display_version", side_effect=RuntimeError("unexpected")):
            with self.assertRaisesRegex(RuntimeError, "unexpected"):
                module.ProductionStudioManagerApp._display_version()

    def test_build_marks_candidate_and_embeds_identity_without_compiling(self):
        identity = {"source_sha256": "a" * 64}
        model = self.root / "audio.int8.onnx"
        model.write_bytes(b"test model")
        with mock.patch.object(build_app, "__file__", str(self.root / "build_app.py")), \
             mock.patch.object(build_info, "create_metadata", return_value=identity), \
             mock.patch.object(build_info, "source_hash", return_value=identity["source_sha256"]), \
             mock.patch.object(sound_match, "MODEL_SIZE", model.stat().st_size), \
             mock.patch.object(sound_match, "MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest()), \
             mock.patch.object(sound_match, "downloaded_model_path", return_value=str(model)), \
             mock.patch.object(sound_match, "model_path", return_value=str(model)), \
             mock.patch.object(sound_match, "model_ready", return_value=True), \
             mock.patch.object(sound_match, "download_model") as download, \
             mock.patch.object(build_app.subprocess, "Popen") as compiler:
            compiler.return_value.pid = 123456
            compiler.return_value.wait.return_value = 0
            candidate = build_app.run_production_compiler_pipeline()
        download.assert_not_called()
        marker = json.loads((candidate / ".alm-candidate.json").read_text())
        self.assertEqual("complete", marker["state"])
        self.assertEqual(identity, json.loads((candidate / "build_info.json").read_text()))
        command = compiler.call_args.args[0]
        self.assertIn(f"{candidate / 'build_info.json'}{build_app.os.pathsep}.", command)
        self.assertIn(f"{self.root / 'USER-GUIDE.md'}{build_app.os.pathsep}.", command)
        self.assertIn("soundfile", command)
        self.assertIn("_soundfile_data", command)
        self.assertIn("sounddevice", command)
        self.assertIn("--additional-hooks-dir", command)
        self.assertIn("onnxruntime", command)
        license_args = [
            command[index + 1]
            for index, value in enumerate(command[:-1])
            if value == "--add-data" and "licenses" in command[index + 1]
        ]
        self.assertIn(f"{model}{build_app.os.pathsep}{sound_match.MODEL_BUNDLE_FOLDER}", command)
        self.assertIn("licenses/clap-model", [value.split(build_app.os.pathsep, 1)[1] for value in license_args])
        audio_license_args = [
            value for value in license_args
            if not value.endswith(("onnxruntime", "clap-model", "sounddevice", "portaudio"))
        ]
        listening_license_args = [value for value in license_args if value.endswith("licenses/onnxruntime")]
        self.assertEqual(2, len([
            value for value in license_args if value.endswith(("licenses/sounddevice", "licenses/portaudio"))
        ]))
        self.assertEqual(3, len(audio_license_args))
        self.assertEqual(
            {"COPYING", "LICENSE", "license_notes.md"},
            {Path(value.split(build_app.os.pathsep, 1)[0]).name
             for value in audio_license_args},
        )
        self.assertEqual(
            {"LICENSE", "ThirdPartyNotices.txt"},
            {Path(value.split(build_app.os.pathsep, 1)[0]).name
             for value in listening_license_args},
        )

    def test_build_rejects_same_size_corrupt_model_before_compiling(self):
        model = self.root / "audio.int8.onnx"
        model.write_bytes(b"evil")
        with mock.patch.object(build_app, "__file__", str(self.root / "build_app.py")), \
             mock.patch.object(build_info, "create_metadata", return_value={"source_sha256": "a" * 64}), \
             mock.patch.object(build_info, "source_hash", return_value="a" * 64), \
             mock.patch.object(sound_match, "MODEL_SIZE", 4), \
             mock.patch.object(sound_match, "MODEL_SHA256", hashlib.sha256(b"good").hexdigest()), \
             mock.patch.object(sound_match, "downloaded_model_path", return_value=str(model)), \
             mock.patch.object(sound_match, "model_path", return_value=str(model)), \
             mock.patch.object(sound_match, "model_ready", return_value=True), \
             mock.patch.object(sound_match, "download_model") as download, \
             mock.patch.object(build_app.subprocess, "Popen") as compiler:
            compiler.return_value.pid = 123456
            compiler.return_value.wait.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "audio analysis model.*damaged"):
                build_app.run_production_compiler_pipeline()
        download.assert_not_called()
        compiler.assert_not_called()
        self.assertEqual(b"evil", model.read_bytes())

    def test_changed_source_marks_build_failed(self):
        model = self.root / "audio.int8.onnx"
        model.write_bytes(b"test model")
        with mock.patch.object(build_app, "__file__", str(self.root / "build_app.py")), \
             mock.patch.object(build_info, "create_metadata", return_value={"source_sha256": "before"}), \
             mock.patch.object(build_info, "source_hash", return_value="after"), \
             mock.patch.object(sound_match, "MODEL_SIZE", model.stat().st_size), \
             mock.patch.object(sound_match, "MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest()), \
             mock.patch.object(sound_match, "downloaded_model_path", return_value=str(model)), \
             mock.patch.object(sound_match, "model_path", return_value=str(model)), \
             mock.patch.object(sound_match, "model_ready", return_value=True), \
             mock.patch.object(build_app.subprocess, "Popen") as compiler:
            compiler.return_value.pid = 123456
            compiler.return_value.wait.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "Source changed"):
                build_app.run_production_compiler_pipeline()
        candidate = next((self.root / "release_builds").glob("candidate-*"))
        self.assertEqual("failed", json.loads((candidate / ".alm-candidate.json").read_text())["state"])


if __name__ == "__main__":
    unittest.main()
