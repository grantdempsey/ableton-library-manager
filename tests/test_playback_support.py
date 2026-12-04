import os
import array
import gc
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
import wave
import weakref
from types import SimpleNamespace
from unittest import mock

from audio_preview import AudioPreview, AutoPlaySelection, _IsolatedAudio, _StreamingAudio
import gui_theme
from audio_preview import SUPPORTED_AUDIO_EXTENSIONS
import waveform_preview


class PlaybackSupportTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("audio_preview._isolate_windows_audio", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_common_audio_extensions_are_supported(self):
        for extension in (".wav", ".aiff", ".mp3", ".flac", ".ogg", ".m4a", ".opus"):
            self.assertIn(extension, SUPPORTED_AUDIO_EXTENSIONS)

    def test_ableton_project_extensions_are_not_audio_extensions(self):
        for extension in (".adv", ".adg", ".als", ".amxd", ".asd"):
            self.assertNotIn(extension, SUPPORTED_AUDIO_EXTENSIONS)

    def test_default_player_opens_existing_file_without_shell(self):
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)

        with (
            mock.patch.object(gui_theme, "CURRENT_OS", "Darwin"),
            mock.patch.object(gui_theme.subprocess, "Popen") as popen,
        ):
            gui_theme.open_file_with_default_player(path)

        popen.assert_called_once_with(["open", path])

    def test_default_player_rejects_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            gui_theme.open_file_with_default_player("missing-audio.wav")

    def test_reveal_file_uses_native_file_manager_without_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sound with spaces.wav")
            with open(path, "wb"):
                pass
            for system, command in (
                ("Windows", f'explorer.exe /select,"{path}"'),
                ("Darwin", ["open", "-R", path]),
                ("Linux", ["xdg-open", folder]),
            ):
                with self.subTest(system=system), \
                        mock.patch.object(gui_theme, "CURRENT_OS", system), \
                        mock.patch.object(gui_theme.subprocess, "Popen") as popen:
                    gui_theme.reveal_file_in_explorer(path)
                    popen.assert_called_once_with(command)

    def test_reveal_file_reports_missing_files_and_launch_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "missing.wav")
            with self.assertRaises(FileNotFoundError):
                gui_theme.reveal_file_in_explorer(path)
            with open(path, "wb"):
                pass
            with mock.patch.object(gui_theme.subprocess, "Popen", side_effect=OSError("unavailable")):
                with self.assertRaisesRegex(OSError, "unavailable"):
                    gui_theme.reveal_file_in_explorer(path)

    def test_windows_wav_preview_is_async_and_stoppable(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        winsound = SimpleNamespace(
            SND_FILENAME=1, SND_ASYNC=2, SND_PURGE=4, SND_NODEFAULT=8,
            PlaySound=mock.Mock(),
        )
        preview = AudioPreview()

        with (
            mock.patch("audio_preview.platform.system", return_value="Windows"),
            mock.patch.dict(sys.modules, {"winsound": winsound}),
        ):
            self.assertFalse(preview.play(path))
            preview.stop()

        winsound.PlaySound.assert_any_call(path, 11)
        winsound.PlaySound.assert_any_call(None, 4)

    def test_windows_seek_plays_from_the_requested_offset_and_closes(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        preview = AudioPreview()
        winsound = SimpleNamespace(SND_PURGE=4, PlaySound=mock.Mock())
        with mock.patch("audio_preview.platform.system", return_value="Windows"), \
                mock.patch.dict(sys.modules, {"winsound": winsound}), \
                mock.patch("audio_preview._mci") as mci:
            preview.seek(path, 42.125)
            alias = preview._mci_alias
            preview.stop()
        self.assertEqual([
            mock.call(f'open "{path}" alias {alias}'),
            mock.call(f"set {alias} time format milliseconds"),
            mock.call(f"play {alias} from 42125"),
            mock.call(f"close {alias}"),
        ], mci.call_args_list)

    def test_seek_closes_windows_device_if_start_fails(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        preview = AudioPreview()
        winsound = SimpleNamespace(SND_PURGE=4, PlaySound=mock.Mock())
        with mock.patch("audio_preview.platform.system", return_value="Windows"), \
                mock.patch.dict(sys.modules, {"winsound": winsound}), \
                mock.patch("audio_preview._mci", side_effect=["", OSError("cannot seek"), ""]) as mci, \
                mock.patch("audio_preview.shutil.which", return_value=None):
            with self.assertRaisesRegex(OSError, "cannot seek"):
                preview.seek(path, 3)
        self.assertTrue(mci.call_args_list[-1].args[0].startswith("close alm"))
        self.assertIsNone(preview._mci_alias)

    def test_seeked_windows_playback_reports_when_it_finishes(self):
        preview = AudioPreview()
        preview._mci_alias = "almtest"
        with mock.patch("audio_preview._mci", side_effect=["playing", "stopped"]) as mci:
            self.assertTrue(preview.has_active_process)
            self.assertFalse(preview.has_active_process)
        self.assertEqual([mock.call("status almtest mode")] * 2, mci.call_args_list)

    def test_seek_reports_unsupported_formats_and_preserves_external_player(self):
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        preview = AudioPreview()
        with mock.patch("audio_preview.platform.system", return_value="Windows"), \
                mock.patch("audio_preview._mci", side_effect=OSError("unsupported")), \
                mock.patch("audio_preview.shutil.which", return_value=None):
            with self.assertRaisesRegex(OSError, "Seeking isn't available.*unsupported"):
                preview.seek(path, 2)
        preview._uses_default_player = True
        with self.assertRaisesRegex(OSError, "click the waveform again"):
            preview.seek(path, 2)

    def test_seek_falls_back_to_a_seekable_external_player(self):
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        preview = AudioPreview()
        process = mock.Mock()
        process.poll.return_value = None
        with mock.patch("audio_preview.platform.system", return_value="Linux"), \
                mock.patch("audio_preview.shutil.which", side_effect=lambda name: "ffplay" if name == "ffplay" else None), \
                mock.patch("audio_preview.subprocess.Popen", return_value=process) as popen:
            preview.seek(path, 12.5)
            preview.stop()
        self.assertEqual(
            ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-ss", "12.5", path],
            popen.call_args.args[0],
        )
        process.terminate.assert_called_once_with()

    def test_managed_external_player_can_be_stopped(self):
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        winsound = SimpleNamespace(
            SND_FILENAME=1, SND_ASYNC=2, SND_PURGE=4,
            PlaySound=mock.Mock(),
        )
        process = mock.Mock()
        process.poll.return_value = None
        preview = AudioPreview()

        def find_player(name):
            return "vlc.exe" if name == "vlc" else None

        with (
            mock.patch("audio_preview.platform.system", return_value="Windows"),
            mock.patch.dict(sys.modules, {"winsound": winsound}),
            mock.patch("audio_preview.shutil.which", side_effect=find_player),
            mock.patch("audio_preview.subprocess.Popen", return_value=process) as popen,
        ):
            self.assertFalse(preview.play(path))
            self.assertTrue(preview.has_active_process)
            preview.stop()

        popen.assert_called_once_with([
            "vlc.exe", "--intf", "dummy", "--play-and-exit",
            "--no-video", path,
        ])
        process.terminate.assert_called_once_with()

    def test_default_player_fallback_is_reported_as_external(self):
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        winsound = SimpleNamespace(
            SND_FILENAME=1, SND_ASYNC=2, SND_PURGE=4,
            PlaySound=mock.Mock(),
        )
        preview = AudioPreview()

        with (
            mock.patch("audio_preview.platform.system", return_value="Windows"),
            mock.patch.dict(sys.modules, {"winsound": winsound}),
            mock.patch("audio_preview.shutil.which", return_value=None),
            mock.patch("audio_preview.gui_theme.open_file_with_default_player") as default_player,
        ):
            self.assertTrue(preview.play(path))

        default_player.assert_called_once_with(path)

    def test_auto_play_does_not_open_an_uncontrolled_default_player(self):
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        with (
            mock.patch("audio_preview.platform.system", return_value="Windows"),
            mock.patch("audio_preview.shutil.which", return_value=None),
            mock.patch("audio_preview.gui_theme.open_file_with_default_player") as default_player,
        ):
            with self.assertRaisesRegex(OSError, "Choose Play sound to use your default player"):
                AudioPreview().play(path, allow_default_player=False)
        default_player.assert_not_called()

    def test_mac_auto_play_uses_stoppable_afplay(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        process = mock.Mock()
        process.poll.return_value = None
        preview = AudioPreview()
        with (
            mock.patch("audio_preview.platform.system", return_value="Darwin"),
            mock.patch("audio_preview.shutil.which", side_effect=lambda name: "afplay" if name == "afplay" else None),
            mock.patch("audio_preview.subprocess.Popen", return_value=process) as popen,
        ):
            self.assertFalse(preview.play(path, allow_default_player=False))
            preview.stop()
        popen.assert_called_once_with(["afplay", path])
        process.terminate.assert_called_once_with()

    def test_mac_auto_play_reports_when_no_controllable_player_is_available(self):
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)
        with (
            mock.patch("audio_preview.platform.system", return_value="Darwin"),
            mock.patch("audio_preview.shutil.which", return_value=None),
            mock.patch("audio_preview.gui_theme.open_file_with_default_player") as default_player,
        ):
            with self.assertRaisesRegex(OSError, "Choose Play sound"):
                AudioPreview().play(path, allow_default_player=False)
        default_player.assert_not_called()

    def test_auto_play_tracks_single_selection_without_replaying_refreshes(self):
        preview = mock.Mock()
        autoplay = AutoPlaySelection(preview)
        self.assertIsNone(autoplay.update(("one.wav",), False))
        self.assertEqual("one.wav", autoplay.update(("one.wav",), True))
        self.assertIsNone(autoplay.update(("one.wav",), True))
        self.assertEqual("two.wav", autoplay.update(("two.wav",), True))
        self.assertIsNone(autoplay.update(("one.wav", "two.wav"), True))
        preview.stop.assert_called_once_with()
        self.assertEqual("one.wav", autoplay.update(("one.wav",), True))
        self.assertEqual(
            [mock.call("one.wav", allow_default_player=False),
             mock.call("two.wav", allow_default_player=False),
             mock.call("one.wav", allow_default_player=False)],
            preview.play.call_args_list,
        )
        autoplay.update(("one.wav",), False)
        self.assertEqual("one.wav", autoplay.update(("one.wav",), True))

    def test_auto_play_stops_old_sound_and_reports_errors(self):
        preview = mock.Mock()
        preview.play.side_effect = [False, OSError("missing")]
        autoplay = AutoPlaySelection(preview)
        autoplay.update(("one.wav",), True)
        with self.assertRaisesRegex(OSError, "missing"):
            autoplay.update(("missing.wav",), True)
        preview.stop.assert_called_once_with()
        self.assertIsNone(autoplay.update(("missing.wav",), True))

    def test_preview_rejects_non_audio_files(self):
        with tempfile.NamedTemporaryFile(suffix=".als", delete=False) as handle:
            path = os.path.normpath(os.path.abspath(handle.name))
        self.addCleanup(os.unlink, path)

        with self.assertRaisesRegex(OSError, "not an audio file"):
            AudioPreview().play(path)


class EmbeddedPlaybackTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("audio_preview._isolate_windows_audio", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        import numpy
        import sounddevice
        import soundfile

        self.numpy = numpy
        self.sounddevice = sounddevice
        self.soundfile = soundfile
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.streams = []

        class Output:
            def __init__(stream, **settings):
                stream.settings = settings
                stream.closed = False
                stream.blocks = []
                stream.writing = threading.Event()
                stream.release = threading.Event()
                stream.release.set()
                stream.drained = False
                stream.fail_after = None
                self.streams.append(stream)

            def start(stream):
                pass

            def write(stream, data):
                stream.writing.set()
                if not stream.release.wait(5):
                    raise RuntimeError("Test output timed out")
                if stream.fail_after is not None and len(stream.blocks) >= stream.fail_after:
                    raise sounddevice.PortAudioError("Output device disconnected")
                stream.blocks.append(data.copy())
                return False

            def stop(stream, **_kwargs):
                stream.drained = True

            def abort(stream, **_kwargs):
                stream.release.set()

            def close(stream, **_kwargs):
                stream.closed = True

        self.output = Output
        patch = mock.patch("sounddevice.OutputStream", side_effect=Output)
        patch.start()
        self.addCleanup(patch.stop)

    def make_sound(self, name="sound.wav", *, subtype="FLOAT", frames=10000, channels=1):
        path = os.path.join(self.temp.name, name)
        values = self.numpy.sin(self.numpy.arange(frames) * 0.1) * 0.1
        data = self.numpy.column_stack([values * (index + 1) for index in range(channels)])
        self.soundfile.write(path, data, 8000, subtype=subtype)
        return path

    def test_isolated_worker_runs_native_stream_lifecycle_on_one_thread(self):
        path = self.make_sound()
        events = []
        output = self.output()
        for name in ("start", "write", "stop", "close"):
            method = getattr(output, name)

            def invoke(*args, _name=name, _method=method, **kwargs):
                events.append((_name, threading.get_ident()))
                return _method(*args, **kwargs)

            setattr(output, name, invoke)
        with mock.patch("sounddevice.OutputStream", return_value=output):
            player = _StreamingAudio(
                path, 0, run_inline=True,
                on_started=lambda: events.append(("ready", threading.get_ident())),
            )
        self.assertTrue(player.done.is_set())
        self.assertIsNone(player.error)
        self.assertEqual({threading.get_ident()}, {thread for _name, thread in events})
        self.assertEqual(["start", "ready"], [name for name, _thread in events[:2]])
        self.assertEqual("close", events[-1][0])
        self.assertTrue(player.audio.closed)

    def finish(self, preview):
        player = preview._stream_player
        self.assertTrue(player.done.wait(5), "Playback worker did not finish")
        self.assertIsNone(player.error)
        self.assertFalse(preview.has_active_process)
        self.assertTrue(self.streams[-1].closed)
        return player

    def test_real_decoders_play_wav_encodings_and_flac_without_external_players(self):
        for name, subtype in (("24.wav", "PCM_24"), ("32.wav", "PCM_32"),
                              ("float.wav", "FLOAT"), ("double.wav", "DOUBLE"),
                              ("sound.flac", "PCM_24")):
            with self.subTest(subtype=subtype, name=name):
                path = self.make_sound(name, subtype=subtype)
                with open(path, "rb") as handle:
                    original = handle.read()
                preview = AudioPreview()
                self.addCleanup(preview.stop)
                with mock.patch("audio_preview.gui_theme.open_file_with_default_player") as external:
                    self.assertFalse(preview.play(path, allow_default_player=False))
                    self.finish(preview)
                external.assert_not_called()
                output = self.streams[-1]
                self.assertTrue(output.drained)
                self.assertLessEqual(max(len(block) for block in output.blocks), 4096)
                decoded, _rate = self.soundfile.read(path, dtype="float32", always_2d=True)
                self.numpy.testing.assert_array_equal(
                    decoded, self.numpy.concatenate(output.blocks),
                )
                with open(path, "rb") as handle:
                    self.assertEqual(original, handle.read())

    def test_seek_uses_same_decoder_and_exact_frame_offset(self):
        path = self.make_sound(channels=2)
        preview = AudioPreview()
        self.addCleanup(preview.stop)
        with mock.patch("audio_preview._mci") as mci:
            preview.seek(path, 0.375)
            self.finish(preview)
        mci.assert_not_called()
        decoded, _rate = self.soundfile.read(path, dtype="float32", always_2d=True)
        self.numpy.testing.assert_array_equal(
            decoded[3000:], self.numpy.concatenate(self.streams[-1].blocks),
        )
        with self.assertRaisesRegex(OSError, "past the end"):
            preview.seek(path, 100)

    def test_stop_interrupts_output_and_replacing_sound_does_not_replay_old_audio(self):
        path = self.make_sound(frames=800000)
        old_audio = self.soundfile.SoundFile(path)
        original_read = old_audio.read
        with mock.patch.object(old_audio, "read", wraps=original_read) as reads:
            old_output = self.output()
            old_output.release.clear()
            preview = AudioPreview()
            self.addCleanup(preview.stop)
            with mock.patch("soundfile.SoundFile", return_value=old_audio), \
                    mock.patch("sounddevice.OutputStream", return_value=old_output):
                preview.play(path)
            old_player = preview._stream_player
            self.assertTrue(old_output.writing.wait(5))
            started = time.monotonic()
            preview.seek(path, 1)
            self.assertLess(time.monotonic() - started, 1)
            self.finish(preview)
            self.assertTrue(old_player.done.wait(5))
            self.assertTrue(old_audio.closed)
            self.assertTrue(old_output.closed)
            self.assertLessEqual(len(old_output.blocks), 1)
            self.assertTrue(all(call.args[0] <= 4096 for call in reads.call_args_list))
            self.assertFalse(old_output.drained)

    def test_stop_releases_sound_before_a_following_file_operation(self):
        path = self.make_sound()
        output = self.output()
        output.release.clear()
        preview = AudioPreview()
        self.addCleanup(preview.stop)
        with mock.patch("sounddevice.OutputStream", return_value=output):
            preview.play(path)
        player = preview._stream_player
        self.assertTrue(output.writing.wait(5))
        close = player.audio.close

        def delayed_close():
            time.sleep(0.05)
            close()

        with mock.patch.object(player.audio, "close", side_effect=delayed_close):
            preview.stop()
            self.assertTrue(player.audio.closed)
            self.assertTrue(player.done.is_set())
            os.rename(path, os.path.join(self.temp.name, "moved.wav"))

    def test_multichannel_preview_includes_all_channels_and_clips_only_output(self):
        path = self.make_sound(channels=4)
        preview = AudioPreview()
        self.addCleanup(preview.stop)
        preview.play(path)
        self.finish(preview)
        data, _rate = self.soundfile.read(path, dtype="float32", always_2d=True)
        expected = self.numpy.column_stack((data[:, ::2].mean(axis=1), data[:, 1::2].mean(axis=1)))
        self.numpy.testing.assert_array_equal(expected, self.numpy.concatenate(self.streams[-1].blocks))
        self.assertEqual(2, self.streams[-1].settings["channels"])

    def test_slow_read_keeps_stopping_visible_and_does_not_claim_file_is_released(self):
        path = self.make_sound()
        audio = self.soundfile.SoundFile(path)
        read = audio.read
        reading = threading.Event()
        release = threading.Event()
        owner = mock.Mock()
        messages = []
        preview = AudioPreview(owner, on_status=messages.append)
        self.addCleanup(preview.stop)
        self.addCleanup(release.set)

        def slow_read(*args, **kwargs):
            if audio.tell() > 0:
                reading.set()
                if not release.wait(5):
                    raise RuntimeError("Test read timed out")
            return read(*args, **kwargs)

        with mock.patch("soundfile.SoundFile", return_value=audio), \
                mock.patch.object(audio, "read", side_effect=slow_read):
            preview.play(path)
            player = preview._stream_player
            self.assertTrue(reading.wait(5))
            with self.assertRaisesRegex(OSError, "still stopping"):
                preview.stop()
            self.assertIs(player, preview._stream_player)
            self.assertIn("still stopping", messages[-1])
            owner.after_cancel.assert_not_called()
            release.set()
            self.assertTrue(player.done.wait(5))
            owner.after.call_args.args[1]()
            self.assertEqual("Preview stopped.", messages[-1])
            self.assertTrue(audio.closed)

    def test_invalid_samples_and_output_start_errors_are_explicit(self):
        path = os.path.join(self.temp.name, "invalid.wav")
        self.soundfile.write(path, self.numpy.array([0, self.numpy.nan]), 8000, subtype="FLOAT")
        with mock.patch("audio_preview.gui_theme.open_file_with_default_player") as external:
            with self.assertRaisesRegex(OSError, "invalid audio samples"):
                AudioPreview().play(path)
            external.assert_not_called()
        valid = self.make_sound()
        with mock.patch("sounddevice.OutputStream", side_effect=self.sounddevice.PortAudioError("No output device")):
            with self.assertRaisesRegex(OSError, "No output device"):
                AudioPreview().play(valid)

    def test_worker_failures_and_completion_are_reported_on_ui_thread(self):
        path = self.make_sound()
        owner = mock.Mock()
        messages = []
        preview = AudioPreview(owner, on_status=messages.append)
        self.addCleanup(preview.stop)
        output = self.output()
        output.fail_after = 1
        review_messages = []
        with mock.patch("sounddevice.OutputStream", return_value=output), \
                self.assertLogs("audio_preview", level="ERROR"):
            preview.play(path)
            preview.set_status_handler(review_messages.append)
            self.assertTrue(preview._stream_player.done.wait(5))
        with self.assertRaisesRegex(OSError, "Output device disconnected"):
            _active = preview.has_active_process
        owner.after.call_args.args[1]()
        self.assertIn("Output device disconnected", review_messages[-1])
        self.assertEqual([], messages)
        self.assertIsNone(preview._stream_player)
        preview.set_status_handler(messages.append)
        preview.play(path)
        self.finish(preview)
        owner.after.call_args.args[1]()
        self.assertEqual("Preview finished.", messages[-1])
        self.assertTrue(output.closed)


def _hold_preview_worker(connection, path, seconds, seeking):
    with open(path, "rb"):
        connection.send(("ready", None))
        time.sleep(60)


def _crash_preview_worker(connection, path, seconds, seeking):
    connection.send(("ready", None))
    connection.send(("finished", None))
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), 0xC0000374)
    os._exit(37)


def _incomplete_preview_worker(connection, path, seconds, seeking):
    connection.close()


def _unavailable_preview_worker(connection, path, seconds, seeking):
    connection.send(("unavailable", "Fixture decoder unavailable."))
    connection.close()


class IsolatedPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "sound.wav")
        with open(self.path, "wb") as handle:
            handle.write(b"fixture")

    def wait(self, event):
        self.assertTrue(event.wait(10), "Audio helper did not finish in time")

    def test_abrupt_native_helper_exit_does_not_close_the_review_window(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        messages, ticks = [], []
        preview = AudioPreview(root, on_status=messages.append)
        self.addCleanup(preview.stop)
        root.after(10, lambda: ticks.append(True))
        with mock.patch("audio_preview._preview_worker", _crash_preview_worker), \
                mock.patch("audio_preview._isolate_windows_audio", return_value=True), \
                mock.patch("performance_log.record"):
            preview.play(self.path, allow_default_player=False)
            player = preview._stream_player
            deadline = time.monotonic() + 10
            while preview._stream_player is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertIsNone(preview._stream_player)
        self.assertTrue(root.winfo_exists())
        self.assertTrue(ticks)
        self.assertTrue(player.done.is_set())
        self.assertIsNotNone(player.error)
        self.assertTrue(any("stopped unexpectedly" in message for message in messages), messages)
        self.assertFalse(any("finished" in message.lower() for message in messages), messages)
        if sys.platform == "win32":
            self.assertIn("0xC0000374", str(player.error))

    def test_switching_and_seeking_reap_previous_helpers_before_releasing_sounds(self):
        preview = AudioPreview()
        self.addCleanup(preview.stop)
        with mock.patch("audio_preview._preview_worker", _hold_preview_worker), \
                mock.patch("audio_preview._isolate_windows_audio", return_value=True):
            autoplay = AutoPlaySelection(preview)
            autoplay.update((self.path,), True)
            previous = preview._stream_player
            moved = self.path + ".renamed.wav"
            for index in range(8):
                self.wait(previous.ready)
                if index % 2:
                    preview.seek(self.path, index / 10)
                else:
                    path = os.path.join(self.temp.name, f"selected-{index}.wav")
                    with open(path, "wb") as handle:
                        handle.write(b"fixture")
                    autoplay.update((path,), True)
                self.assertTrue(previous.done.is_set())
                self.assertIsNone(previous._process)
                previous = preview._stream_player
            self.wait(previous.ready)
            preview.stop()
            self.assertTrue(previous.done.is_set())
            self.assertIsNone(previous._process)
            os.rename(self.path, moved)
            self.assertTrue(os.path.isfile(moved))
            self.assertFalse(preview.has_active_process)

    def test_slow_helper_reaping_blocks_replacement_until_cleanup_finishes(self):
        release = threading.Event()
        watching = threading.Event()
        watch = _IsolatedAudio._watch

        def delayed_watch(player, connection):
            watching.set()
            if not release.wait(10):
                raise RuntimeError("The test did not release helper cleanup.")
            watch(player, connection)

        preview = AudioPreview()
        self.addCleanup(preview.stop)
        self.addCleanup(release.set)
        with mock.patch("audio_preview._preview_worker", _hold_preview_worker), \
                mock.patch("audio_preview._isolate_windows_audio", return_value=True), \
                mock.patch.object(_IsolatedAudio, "_watch", delayed_watch):
            preview.play(self.path, allow_default_player=False)
            player = preview._stream_player
            try:
                self.wait(watching)
                with self.assertRaisesRegex(OSError, "Playback is still stopping"):
                    preview.play(self.path, allow_default_player=False)
                self.assertIs(player, preview._stream_player)
                self.assertTrue(player.cancel.is_set())
                self.assertFalse(player.done.is_set())
                self.assertTrue(preview.has_active_process)
            finally:
                release.set()
                self.wait(player.done)
            self.assertIsNone(player._process)
            preview.stop()
            self.assertFalse(preview.has_active_process)

    def test_clean_exit_without_completion_is_an_error(self):
        with mock.patch("audio_preview._preview_worker", _incomplete_preview_worker), \
                mock.patch("performance_log.record"):
            player = _IsolatedAudio(self.path, 0)
            self.wait(player.done)
        self.assertRegex(str(player.error), "without a completion report")
        self.assertIsNone(player._process)

    def test_unavailable_decoder_preserves_manual_fallback_but_never_opens_default_on_autoplay(self):
        for allow_default in (False, True):
            with self.subTest(allow_default=allow_default):
                messages = []
                preview = AudioPreview(on_status=messages.append)
                with mock.patch("audio_preview._preview_worker", _unavailable_preview_worker), \
                        mock.patch("audio_preview._isolate_windows_audio", return_value=True), \
                        mock.patch("audio_preview.shutil.which", return_value=None), \
                        mock.patch("audio_preview.gui_theme.open_file_with_default_player") as default:
                    preview.play(self.path, allow_default_player=allow_default)
                    self.wait(preview._stream_player.done)
                    self.assertFalse(preview.has_active_process)
                    preview._poll_stream()
                    self.assertEqual(allow_default, preview.uses_default_player)
                    if allow_default:
                        default.assert_called_once_with(self.path)
                        self.assertIn("close it there", messages[-1])
                    else:
                        default.assert_not_called()
                        self.assertIn("Auto-play isn't available", messages[-1])
                    preview.stop()


class WaveformPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def make_wav(self, name, frames, channels=1):
        path = os.path.join(self.temp.name, name)
        with wave.open(path, "wb") as handle:
            handle.setnchannels(channels)
            handle.setsampwidth(2)
            handle.setframerate(44100)
            handle.writeframes(frames)
        return path

    def test_silent_audible_and_right_channel_sounds(self):
        try:
            import soundfile
        except ImportError:
            self.skipTest("SoundFile is optional")
        for name, frames, audible, channels in (
            ("silent.wav", b"\0\0" * 100, False, 1),
            ("audible.wav", b"\0\x40" * 100, True, 1),
            ("right.wav", b"\0\0\0\x40" * 100, True, 2),
        ):
            with self.subTest(name=name):
                peaks, sampled = waveform_preview.read_waveform(
                    self.make_wav(name, frames, channels), buckets=10,
                )
                self.assertFalse(sampled)
                self.assertEqual(audible, any(low or high for low, high in peaks))

    def test_flac_and_float_wav_waveforms(self):
        try:
            import soundfile
        except ImportError:
            self.skipTest("SoundFile is optional")
        for name, subtype in (("sound.flac", "PCM_16"), ("sound.wav", "FLOAT")):
            with self.subTest(name=name):
                path = os.path.join(self.temp.name, name)
                soundfile.write(path, [0.0, 0.5, -0.5], 44100, subtype=subtype)
                peaks, sampled = waveform_preview.read_waveform(path)
                self.assertFalse(sampled)
                self.assertTrue(any(low < 0 or high > 0 for low, high in peaks))

    def test_mp3_aiff_and_ogg_waveforms(self):
        try:
            import soundfile
        except ImportError:
            self.skipTest("SoundFile is optional")
        for name, subtype in (("sound.mp3", "MPEG_LAYER_III"), ("sound.aiff", "PCM_16"),
                              ("sound.ogg", "VORBIS")):
            with self.subTest(name=name):
                path = os.path.join(self.temp.name, name)
                soundfile.write(path, [0.5, -0.5] * 2205, 44100, subtype=subtype)
                peaks, _sampled = waveform_preview.read_waveform(path)
                self.assertTrue(any(low < 0 or high > 0 for low, high in peaks))

    def test_extra_decoder_produces_bounded_waveform_for_unsupported_format(self):
        path = os.path.join(self.temp.name, "sound.m4a")
        with open(path, "wb") as handle:
            handle.write(b"fixture")
        samples = array.array("h", [0, 0, -8192, 16384, -4096, 4096])
        if sys.byteorder == "big":
            samples.byteswap()
        results = [
            mock.Mock(stdout=b"3.0\n"),
            mock.Mock(stdout=samples.tobytes()),
        ]
        with mock.patch.dict(sys.modules, {"soundfile": mock.Mock()}), \
                mock.patch.object(waveform_preview.shutil, "which", side_effect=lambda name: name), \
                mock.patch.object(waveform_preview.subprocess, "run", side_effect=results) as run, \
                mock.patch.object(waveform_preview, "_soundfile_waveform",
                                  side_effect=RuntimeError("Unsupported format")):
            peaks, sampled = waveform_preview.read_waveform(path, buckets=3)
        self.assertTrue(sampled)
        self.assertEqual([(0.0, 0.0), (-0.25, 0.5), (-0.125, 0.125)], peaks)
        self.assertIn("atrim=end_sample=262144", run.call_args.args[0][run.call_args.args[0].index("-af") + 1])
        self.assertEqual(20, run.call_args.kwargs["timeout"])

    def test_long_sound_reports_sampling_and_does_not_claim_full_silence(self):
        try:
            import soundfile
        except ImportError:
            self.skipTest("SoundFile is optional")
        frames = bytearray(1_280_000 * 2)
        frames[1500 * 2:1500 * 2 + 2] = b"\0\x40"
        peaks, sampled = waveform_preview.read_waveform(self.make_wav("long.wav", frames))
        self.assertTrue(sampled)
        self.assertFalse(any(low or high for low, high in peaks))

    def test_missing_and_invalid_sounds_raise_and_fallback_is_partial(self):
        invalid = self.make_wav("valid.wav", b"\0\0" * 10)
        bad = os.path.join(self.temp.name, "bad.wav")
        with open(bad, "wb") as handle:
            handle.write(b"not audio")
        for path in (bad, os.path.join(self.temp.name, "missing.wav")):
            with self.subTest(path=path), self.assertRaises((OSError, ValueError, RuntimeError)):
                waveform_preview.read_waveform(path)
        with mock.patch.dict(sys.modules, {"soundfile": None}):
            peaks, sampled = waveform_preview.read_waveform(invalid)
            self.assertTrue(sampled)
            self.assertFalse(any(low or high for low, high in peaks))
            with self.assertRaisesRegex(OSError, "Install SoundFile"):
                waveform_preview.read_waveform("sound.flac")

    def test_rapid_selection_and_close_ignore_old_worker_results(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        release = threading.Event()
        self.addCleanup(release.set)
        started = threading.Event()

        def read(path):
            if path == "first.wav":
                started.set()
                if not release.wait(5):
                    raise OSError("test worker timed out")
                return [(0.8, 0.8)], False
            return [(0.2, 0.2)], False

        def wait_until(predicate):
            deadline = time.monotonic() + 5
            while not predicate() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(predicate())

        with mock.patch.object(waveform_preview, "read_waveform", side_effect=read):
            preview = waveform_preview.WaveformPreview(root)
            preview.canvas.pack()
            preview.select(("first.wav",))
            wait_until(started.is_set)
            preview.select(("second.wav",))
            release.set()
            wait_until(lambda: preview._peaks is not None)
            self.assertEqual([(0.2, 0.2)], preview._peaks)
            preview.select(("second.wav", "first.wav"))
            self.assertIsNone(preview._peaks)
            preview.select(("third.wav",))
            preview.canvas.destroy()
            root.update()

    def test_waveform_reports_silence_partial_preview_and_errors(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        preview = waveform_preview.WaveformPreview(root)
        preview.canvas.pack()
        results = {
            "silent.wav": ([(0.0, 0.0)], False),
            "partial.wav": ([(0.0, 0.0)], True),
            "missing.wav": OSError("Sound not found"),
        }

        def read(path):
            result = results[path]
            if isinstance(result, OSError):
                raise result
            return result

        with mock.patch.object(waveform_preview, "read_waveform", side_effect=read):
            for path, expected in (
                ("silent.wav", "No signal in this sound."),
                ("partial.wav", "No signal in preview (partial)."),
                ("missing.wav", "Waveform unavailable: Sound not found"),
            ):
                preview.select((path,))
                deadline = time.monotonic() + 5
                while preview._message != expected and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertEqual(expected, preview._message)

    def test_closing_waveform_does_not_leave_tk_owned_by_its_worker(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        release = threading.Event()
        self.addCleanup(release.set)
        started = threading.Event()
        finished = threading.Event()

        def read(_path):
            started.set()
            try:
                if not release.wait(5):
                    raise OSError("The test did not release waveform reading.")
                return [(0.2, 0.2)], False
            finally:
                finished.set()

        with mock.patch.object(waveform_preview, "read_waveform", side_effect=read):
            preview = waveform_preview.WaveformPreview(root)
            preview.canvas.pack()
            preview.select(("sound.wav",))
            deadline = time.monotonic() + 5
            while not started.is_set() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertTrue(started.is_set())
            preview.canvas.destroy()
            reference = weakref.ref(preview)
            del preview
            gc.collect()
            try:
                self.assertIsNone(reference())
            finally:
                release.set()
                self.assertTrue(finished.wait(5))

    def test_audible_sampled_waveform_has_no_text_overlay(self):
        with mock.patch.object(waveform_preview.tk, "Canvas") as canvas_type:
            canvas = canvas_type.return_value
            canvas.winfo_width.return_value = 200
            canvas.winfo_height.return_value = 34
            preview = waveform_preview.WaveformPreview(mock.Mock())
            preview._results.put((preview._generation, ([(-0.5, 0.5)], True), None))
            preview._poll()

        self.assertEqual([(-0.5, 0.5)], preview._peaks)
        self.assertTrue(preview._sampled)
        self.assertEqual(2, canvas.create_line.call_count)
        canvas.create_text.assert_not_called()

    def test_clicking_waveform_seeks_selected_sound_and_clamps_edges(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        seek = mock.Mock()
        path = self.make_wav("seek.wav", b"\0\x40" * 44100)
        preview = waveform_preview.WaveformPreview(root, on_seek=seek)
        preview.canvas.pack(fill="x")
        preview.select((path,))
        deadline = time.monotonic() + 5
        while preview._duration is None and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        self.assertAlmostEqual(1.0, preview._duration)
        width = preview.canvas.winfo_width()
        for x in (-5, (width - 1) // 2, width + 10):
            preview._seek(SimpleNamespace(x=x))
        self.assertEqual(path, seek.call_args_list[0].args[0])
        self.assertEqual(0, seek.call_args_list[0].args[1])
        self.assertAlmostEqual(((width - 1) // 2) / (width - 1), seek.call_args_list[1].args[1])
        self.assertAlmostEqual(0.999, seek.call_args_list[2].args[1])
        preview.select(())
        preview._seek(SimpleNamespace(x=0))
        self.assertEqual(3, seek.call_count)


if __name__ == "__main__":
    unittest.main()
