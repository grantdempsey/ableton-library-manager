"""Build a fresh isolated artifact without touching running apps or used output."""
from pathlib import Path
import json
import os
import subprocess
import sys
import uuid
from importlib.metadata import distribution

import build_info
import housekeeping


def run_production_compiler_pipeline():
    root = Path(__file__).resolve().parent
    output_root = root / "release_builds"
    output_root.mkdir(exist_ok=True)
    _, cleanup_errors = housekeeping.clean_candidates(output_root)
    for error in cleanup_errors:
        print(f"Candidate cleanup skipped: {error}", file=sys.stderr)
    candidate_id = uuid.uuid4().hex
    candidate = output_root / ("candidate-" + candidate_id)
    lock = output_root / ".candidate-locks" / (candidate_id + ".lock")
    with housekeeping.exclusive_lock(lock, blocking=True) as acquired:
        if not acquired:
            raise OSError("Could not lock build candidate")
        candidate.mkdir()
        marker = candidate / ".alm-candidate.json"
        compiler_pid = None
        def mark(state):
            marker.write_text(json.dumps({
                "version": 2, "id": candidate_id, "state": state,
                "pid": os.getpid(), "compiler_pid": compiler_pid,
            }), encoding="utf-8")
        mark("building")
        try:
            identity = build_info.create_metadata(root)
            metadata_file = candidate / "build_info.json"
            metadata_file.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
            audio_distribution = distribution("soundfile")
            audio_license_files = {
                item.name.lower(): Path(audio_distribution.locate_file(item))
                for item in audio_distribution.files or ()
                if item.name.lower() in {"copying", "license", "license_notes.md"}
            }
            required_audio_licenses = {"copying", "license", "license_notes.md"}
            if required_audio_licenses - audio_license_files.keys():
                raise RuntimeError("SoundFile/libSndFile license files are missing")
            playback_distribution = distribution("sounddevice")
            playback_licenses = [
                Path(playback_distribution.locate_file(item))
                for item in playback_distribution.files or ()
                if item.name.lower() == "license"
            ]
            if len(playback_licenses) != 1 or not playback_licenses[0].is_file():
                raise RuntimeError("SoundDevice license file is missing")
            listening_distribution = distribution("onnxruntime")
            listening_license_files = [
                Path(listening_distribution.locate_file(item))
                for item in listening_distribution.files or ()
                if item.name.lower() in {"license", "thirdpartynotices.txt"}
            ]
            if len(listening_license_files) != 2:
                raise RuntimeError("ONNX Runtime license files are missing")
            # Ship the verified listening model so fingerprinting runs without a download.
            import sound_match
            listening_model = Path(sound_match.downloaded_model_path())
            if not sound_match.model_ready() or Path(sound_match.model_path()) != listening_model:
                sound_match.download_model()
            if not sound_match.verify_model_file(listening_model):
                raise RuntimeError("The audio analysis model is damaged or incomplete; replace it before rebuilding")
            command = [
                sys.executable, "-m", "PyInstaller", "--onedir", "--windowed",
                "--name=AbletonLibraryManager",
                "--distpath", str(candidate / "dist"),
                "--workpath", str(candidate / "work"),
                "--specpath", str(candidate),
                "--add-data", f"{root / 'README.md'}{os.pathsep}.",
                "--add-data", f"{root / 'USER-GUIDE.md'}{os.pathsep}.",
                "--add-data", f"{root / 'audio_category_references.json'}{os.pathsep}.",
                "--add-data", f"{metadata_file}{os.pathsep}.",
                "--add-data", f"{listening_model}{os.pathsep}{sound_match.MODEL_BUNDLE_FOLDER}",
                "--add-data", f"{root / 'licenses' / 'clap-model'}{os.pathsep}licenses/clap-model",
                "--hidden-import", "soundfile",
                "--collect-all", "_soundfile_data",
                "--hidden-import", "sounddevice",
                "--additional-hooks-dir", str(root / "hooks"),
                "--add-data", f"{playback_licenses[0]}{os.pathsep}licenses/sounddevice",
                "--add-data", f"{root / 'licenses' / 'portaudio'}{os.pathsep}licenses/portaudio",
                "--hidden-import", "numpy",
                "--hidden-import", "onnxruntime",
                "--collect-binaries", "onnxruntime",
            ]
            for license_file in listening_license_files:
                if not license_file.is_file():
                    raise RuntimeError(f"ONNX Runtime license file is missing: {license_file}")
                command.extend([
                    "--add-data", f"{license_file}{os.pathsep}licenses/onnxruntime",
                ])
            for license_file in audio_license_files.values():
                if not license_file.is_file():
                    raise RuntimeError(f"SoundFile/libSndFile license file is missing: {license_file}")
                command.extend([
                    "--add-data", f"{license_file}{os.pathsep}licenses",
                ])
            command.append(str(root / "AbletonLibraryManager.pyw"))
            print(f"Building isolated candidate at {candidate}", flush=True)
            compiler = subprocess.Popen(command, cwd=root)
            compiler_pid = compiler.pid
            mark("building")
            returncode = compiler.wait()
            if returncode:
                raise subprocess.CalledProcessError(returncode, command)
            if build_info.source_hash(root) != identity["source_sha256"]:
                raise RuntimeError("Source changed during build; candidate is not valid")
            mark("complete")
        except BaseException:
            mark("failed")
            raise
    artifact = "AbletonLibraryManager.app" if sys.platform == "darwin" else "AbletonLibraryManager"
    print(f"Build complete: {candidate / 'dist' / artifact}")
    print("Smoke-test a copy. Inspect the final archive for private/runtime data before publication.")
    return candidate


if __name__ == "__main__":
    try:
        run_production_compiler_pipeline()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Build failed: {error}", file=sys.stderr)
        sys.exit(1)
