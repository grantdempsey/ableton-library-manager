import os
import math
import platform
import shutil
import subprocess
import uuid
import logging
import threading
import time

import gui_theme


SUPPORTED_AUDIO_EXTENSIONS = {
    ".wav", ".aif", ".aiff", ".mp3", ".flac", ".ogg", ".oga", ".m4a",
    ".aac", ".wma", ".opus", ".caf", ".au", ".snd", ".mid", ".midi",
}


class AutoPlayUnavailable(OSError):
    pass


class _EmbeddedUnavailable(OSError):
    pass


class _StreamingAudio:
    BLOCK_FRAMES = 4096

    def __init__(self, path, seconds, *, run_inline=False, on_started=None):
        try:
            import numpy
            import sounddevice
            import soundfile
        except (ImportError, OSError) as error:
            raise _EmbeddedUnavailable(f"In-app audio support is unavailable: {error}") from error
        self.numpy = numpy
        self.sounddevice = sounddevice
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.error = None
        self._device_lock = threading.Lock()
        self.stream = None
        try:
            self.audio = soundfile.SoundFile(path)
        except (OSError, RuntimeError) as error:
            raise _EmbeddedUnavailable(f"The in-app decoder could not read this sound: {error}") from error
        try:
            if not 1 <= self.audio.channels <= 32:
                raise ValueError("This sound has too many channels for preview.")
            position = int(seconds * self.audio.samplerate)
            if self.audio.frames <= 0:
                raise ValueError("This sound contains no audio frames.")
            if position >= self.audio.frames:
                raise ValueError("The playback position is past the end of this sound.")
            self.audio.seek(position)
            first = self._read_block()
            self.stream = sounddevice.OutputStream(
                samplerate=self.audio.samplerate, channels=min(2, self.audio.channels),
                dtype="float32", blocksize=self.BLOCK_FRAMES,
            )
            self.stream.start()
            if on_started is not None:
                on_started()
            if run_inline:
                self._run(first)
            else:
                self.thread = threading.Thread(target=self._run, args=(first,), daemon=True)
                self.thread.start()
        except (OSError, RuntimeError, ValueError, sounddevice.PortAudioError) as error:
            if self.stream is not None:
                self.stream.close()
            self.audio.close()
            raise OSError(f"In-app playback could not start: {error}") from error

    def _read_block(self):
        count = min(self.BLOCK_FRAMES, self.audio.frames - self.audio.tell())
        data = self.audio.read(count, dtype="float32", always_2d=True)
        if len(data) != count:
            raise OSError("The sound could not be read completely.")
        if not self.numpy.isfinite(data).all():
            raise ValueError("The sound contains invalid audio samples.")
        if data.shape[1] > 2:
            # Audition all channels on ordinary stereo outputs, without changing the file.
            data = self.numpy.column_stack((
                data[:, ::2].mean(axis=1), data[:, 1::2].mean(axis=1),
            ))
        return self.numpy.ascontiguousarray(self.numpy.clip(data, -1.0, 1.0))

    def _run(self, data):
        try:
            while len(data) and not self.cancel.is_set():
                if self.stream.write(data):
                    raise OSError("The audio output could not keep up. Try playing the sound again.")
                if self.cancel.is_set():
                    break
                data = self._read_block()
            with self._device_lock:
                if not self.cancel.is_set():
                    self.stream.stop(ignore_errors=False)
        except (OSError, RuntimeError, ValueError, self.sounddevice.PortAudioError) as error:
            if not self.cancel.is_set():
                self.error = OSError(f"Playback failed: {error}")
                logging.getLogger(__name__).error("%s", self.error)
        finally:
            try:
                with self._device_lock:
                    self.stream.close(ignore_errors=False)
            except (OSError, RuntimeError, self.sounddevice.PortAudioError) as error:
                self.error = OSError(f"Could not close audio playback: {error}")
                logging.getLogger(__name__).error("%s", self.error)
            finally:
                try:
                    self.audio.close()
                except (OSError, RuntimeError) as error:
                    self.error = OSError(f"Could not close the sound file: {error}")
                    logging.getLogger(__name__).error("%s", self.error)
                finally:
                    self.done.set()

    def stop(self):
        self.cancel.set()
        with self._device_lock:
            if not self.stream.closed:
                try:
                    self.stream.abort(ignore_errors=False)
                except self.sounddevice.PortAudioError as error:
                    raise OSError(f"Could not stop audio playback: {error}") from error
        self.thread.join(timeout=0.5)
        if not self.done.is_set():
            raise OSError("Playback is still stopping. Wait a moment before changing this sound.")


def _isolate_windows_audio():
    return platform.system() == "Windows"


def _preview_worker(connection, path, seconds, seeking):
    """Keep Windows audio drivers and their memory outside the library process."""
    import multiprocessing

    parent = multiprocessing.parent_process()
    if parent is not None:
        def watch_parent():
            parent.join()
            os._exit(0)
        threading.Thread(target=watch_parent, daemon=True).start()
    try:
        try:
            player = _StreamingAudio(
                path, seconds, run_inline=True,
                on_started=lambda: connection.send(("ready", None)),
            )
        except _EmbeddedUnavailable as decoder_error:
            if not seeking and os.path.splitext(path)[1].lower() == ".wav":
                import winsound
                connection.send(("ready", None))
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
            else:
                alias = "alm" + uuid.uuid4().hex
                opened = False
                try:
                    _mci(f'open "{path}" alias {alias}')
                    opened = True
                    _mci(f"set {alias} time format milliseconds")
                    _mci(f"play {alias} from {int(seconds * 1000)}")
                    connection.send(("ready", None))
                    while _mci(f"status {alias} mode").lower() == "playing":
                        time.sleep(0.02)
                except OSError as error:
                    raise _EmbeddedUnavailable(f"{decoder_error} Windows audio reported: {error}") from error
                finally:
                    if opened:
                        _mci(f"close {alias}")
        else:
            if player.error is not None:
                raise player.error
        connection.send(("finished", None))
    except _EmbeddedUnavailable as error:
        connection.send(("unavailable", str(error)))
    except Exception as error:
        connection.send(("error", f"Playback failed: {error}"))
    finally:
        connection.close()


class _IsolatedAudio:
    def __init__(self, path, seconds, *, seeking=False):
        import multiprocessing

        self.cancel = threading.Event()
        self.done = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self._lock = threading.Lock()
        self._terminated = False
        self._error_reported = False
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        self._process = context.Process(
            target=_preview_worker, args=(sender, path, seconds, seeking), daemon=True,
        )
        try:
            self._process.start()
        except (OSError, RuntimeError):
            receiver.close()
            sender.close()
            self._process.close()
            raise
        sender.close()
        self.thread = threading.Thread(target=self._watch, args=(receiver,), daemon=True)
        try:
            self.thread.start()
        except RuntimeError:
            self._process.terminate()
            self._process.join()
            self._process.close()
            receiver.close()
            raise

    def _watch(self, connection):
        from multiprocessing.connection import wait

        started = time.perf_counter()
        finished = False
        try:
            while True:
                try:
                    ready = wait((connection, self._process.sentinel), timeout=0.1)
                    if connection not in ready:
                        if self._process.sentinel in ready:
                            break
                        if not self.ready.is_set() and time.perf_counter() - started > 15:
                            raise OSError("Audio preview did not start. Check your audio output and try again.")
                        continue
                    message = connection.recv()
                except EOFError:
                    break
                except OSError as error:
                    if getattr(error, "winerror", None) in {109, 232}:
                        break
                    raise
                if not isinstance(message, tuple) or len(message) != 2:
                    raise OSError("The audio preview returned an invalid response.")
                kind, detail = message
                if not isinstance(kind, str):
                    raise OSError("The audio preview returned an invalid response.")
                if kind == "ready" and detail is None:
                    self.ready.set()
                elif kind == "finished" and detail is None and self.ready.is_set():
                    finished = True
                elif kind in {"error", "unavailable"} and isinstance(detail, str):
                    self.error = _EmbeddedUnavailable(detail) if kind == "unavailable" else OSError(detail)
                else:
                    raise OSError("The audio preview returned an invalid response.")
        except (OSError, ValueError) as error:
            self.error = OSError(str(error))
            with self._lock:
                if self._process.is_alive():
                    self._terminated = True
                    self._process.terminate()
        finally:
            connection.close()
            self._process.join()
            code = self._process.exitcode
            with self._lock:
                if not self._terminated:
                    if code:
                        self.error = OSError(
                            f"Audio preview stopped unexpectedly (code 0x{code & 0xffffffff:08X}). "
                            "The app is still running. Try another sound or check your audio output."
                        )
                    elif not finished and self.error is None:
                        self.error = OSError("Audio preview ended without a completion report.")
                self._process.close()
                self._process = None
            try:
                if self.error is not None and not isinstance(self.error, _EmbeddedUnavailable):
                    logging.getLogger(__name__).error("%s", self.error)
                    import performance_log
                    performance_log.record(
                        "audio_preview", started, outcome="failed", exit_code=code,
                        output_started=self.ready.is_set(), error_type=type(self.error).__name__,
                    )
            finally:
                self.done.set()

    def stop(self):
        self.cancel.set()
        with self._lock:
            if self._process is not None and self._process.is_alive():
                self._terminated = True
                self._process.terminate()
        self.thread.join(timeout=0.5)
        if not self.done.is_set():
            raise OSError("Playback is still stopping. Wait a moment before changing this sound.")
        if (self.error is not None and not isinstance(self.error, _EmbeddedUnavailable)
                and not self._error_reported):
            self._error_reported = True
            raise self.error


def _mci(command):
    import ctypes

    winmm = ctypes.WinDLL("winmm")
    send = winmm.mciSendStringW
    send.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
    send.restype = ctypes.c_uint
    result = ctypes.create_unicode_buffer(256)
    error = send(command, result, len(result), None)
    if error:
        message = ctypes.create_unicode_buffer(256)
        winmm.mciGetErrorStringW(error, message, len(message))
        raise OSError(message.value or f"Windows audio error {error}")
    return result.value


def autoplay_error_message(error):
    if isinstance(error, AutoPlayUnavailable):
        return str(error)
    return f"Auto-play failed: {error} Choose Play sound to try again."


class AudioPreview:
    def __init__(self, parent=None, *, on_status=None):
        self._audio_process = None
        self._audio_path = None
        self._uses_default_player = False
        self._mci_alias = None
        self._stream_player = None
        self._parent = parent
        self._on_status = on_status
        self._poll_id = None
        self._isolated_request = None
        self._preview_phase = None

    def _start_embedded(self, path, seconds=0, *, allow_default_player=True, seeking=False):
        self._isolated_request = (path, seconds, allow_default_player, seeking)
        self._stream_player = (
            _IsolatedAudio(path, seconds, seeking=seeking) if _isolate_windows_audio()
            else _StreamingAudio(path, seconds)
        )
        self._preview_phase = None
        self._audio_path = path
        if self._parent is not None:
            self._poll_id = self._parent.after(50, self._poll_stream)

    def set_status_handler(self, on_status):
        self._on_status = on_status

    def _poll_stream(self):
        self._poll_id = None
        player = self._stream_player
        if player is None:
            return
        if not player.done.is_set():
            if isinstance(player, _IsolatedAudio) and self._on_status is not None:
                phase = "Playing preview." if player.ready.is_set() else "Starting audio preview..."
                if phase != self._preview_phase:
                    self._preview_phase = phase
                    self._on_status(phase)
            self._poll_id = self._parent.after(50, self._poll_stream)
            return
        self._stream_player = None
        self._audio_path = None
        if isinstance(player, _IsolatedAudio) and isinstance(player.error, _EmbeddedUnavailable):
            path, seconds, allow_default, seeking = self._isolated_request
            try:
                if seeking:
                    self._launch_seekable_player(path, seconds)
                else:
                    self._launch_broad_format_player(path, allow_default)
                self._audio_path = path
            except (OSError, subprocess.SubprocessError) as error:
                message = f"{player.error} {error}"
            else:
                message = ("Opened in your default player; close it there to stop playback."
                           if self._uses_default_player else "Playing preview in an external player.")
            if self._on_status is not None:
                self._on_status(message)
            elif self._audio_path is None:
                gui_theme.messagebox.showerror("Play sound", message, parent=self._parent)
            return
        if self._on_status is not None:
            message = "Preview stopped." if player.cancel.is_set() else "Preview finished."
            self._on_status(str(player.error) if player.error else message)
        elif player.error:
            gui_theme.messagebox.showerror("Play sound", str(player.error), parent=self._parent)

    @property
    def uses_default_player(self):
        return self._uses_default_player

    @property
    def has_active_process(self):
        if self._stream_player is not None:
            if self._stream_player.error and not (
                isinstance(self._stream_player, _IsolatedAudio)
                and isinstance(self._stream_player.error, _EmbeddedUnavailable)
            ):
                raise self._stream_player.error
            return not self._stream_player.done.is_set()
        if self._mci_alias is not None:
            return _mci(f"status {self._mci_alias} mode").lower() == "playing"
        return (
            self._audio_process is not None
            and self._audio_process.poll() is None
        )

    def play(self, file_path, *, allow_default_player=True):
        path = os.path.normpath(os.path.abspath(os.fspath(file_path)))
        if not os.path.isfile(path):
            raise OSError("The sound file could not be found.")
        extension = os.path.splitext(path)[1].lower()
        if extension not in SUPPORTED_AUDIO_EXTENSIONS:
            raise OSError(
                f"{extension or 'This file type'} is not an audio file that can be previewed."
            )
        try:
            self.stop()
            try:
                self._start_embedded(path, allow_default_player=allow_default_player)
            except _EmbeddedUnavailable as error:
                decoder_error = error
            else:
                return False
            if platform.system() == "Windows":
                if extension == ".wav":
                    import winsound
                    winsound.PlaySound(
                        path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                    )
                else:
                    self._launch_broad_format_player(path, allow_default_player)
            elif platform.system() == "Darwin":
                player = shutil.which("afplay")
                if player:
                    self._audio_process = subprocess.Popen([player, path])
                else:
                    self._launch_broad_format_player(path, allow_default_player)
            else:
                player = shutil.which("paplay") or shutil.which("aplay")
                if player:
                    self._audio_process = subprocess.Popen([player, path])
                else:
                    self._launch_broad_format_player(path, allow_default_player)
            self._audio_path = path
            return self._uses_default_player
        except AutoPlayUnavailable as error:
            raise AutoPlayUnavailable(f"{decoder_error} {error}") from error
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            raise OSError(f"Could not play the sound: {error}") from error

    def _launch_broad_format_player(self, path, allow_default_player):
        vlc = shutil.which("vlc") or shutil.which("vlc.exe")
        ffplay = shutil.which("ffplay") or shutil.which("ffplay.exe")
        mpv = shutil.which("mpv") or shutil.which("mpv.exe")
        if vlc:
            self._audio_process = subprocess.Popen(
                [vlc, "--intf", "dummy", "--play-and-exit", "--no-video", path]
            )
        elif ffplay:
            self._audio_process = subprocess.Popen(
                [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        elif mpv:
            self._audio_process = subprocess.Popen(
                [mpv, "--no-video", "--really-quiet", "--keep-open=no", path]
            )
        elif allow_default_player:
            self._uses_default_player = True
            gui_theme.open_file_with_default_player(path)
        else:
            raise AutoPlayUnavailable(
                "Auto-play isn't available for this format. "
                "Choose Play sound to use your default player."
            )

    def seek(self, file_path, seconds):
        """Start a sound at a chosen position using a controllable player."""
        path = os.path.normpath(os.path.abspath(os.fspath(file_path)))
        if not os.path.isfile(path):
            raise OSError("The sound file could not be found.")
        if os.path.splitext(path)[1].lower() not in SUPPORTED_AUDIO_EXTENSIONS:
            raise OSError("This file type cannot be previewed.")
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("The playback position is invalid.")
        if self._uses_default_player:
            self._uses_default_player = False
            raise OSError("Close the sound in your default player, then click the waveform again.")
        self.stop()
        try:
            self._start_embedded(path, seconds, allow_default_player=False, seeking=True)
        except _EmbeddedUnavailable as error:
            decoder_error = error
        else:
            return
        windows_error = None
        if platform.system() == "Windows":
            alias = "alm" + uuid.uuid4().hex
            try:
                _mci(f'open "{path}" alias {alias}')
                self._mci_alias = alias
                _mci(f"set {alias} time format milliseconds")
                _mci(f"play {alias} from {int(seconds * 1000)}")
            except OSError as error:
                windows_error = error
                if self._mci_alias is not None:
                    _mci(f"close {alias}")
                    self._mci_alias = None
            else:
                self._audio_path = path
                return
        try:
            self._launch_seekable_player(path, seconds)
        except OSError as error:
            detail = f" Windows audio reported: {windows_error}" if windows_error else ""
            raise OSError(f"{error} {decoder_error}{detail}") from error
        self._audio_path = path

    def _launch_seekable_player(self, path, seconds):
        ffplay = shutil.which("ffplay") or shutil.which("ffplay.exe")
        mpv = shutil.which("mpv") or shutil.which("mpv.exe")
        vlc = shutil.which("vlc") or shutil.which("vlc.exe")
        if ffplay:
            command = [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", "-ss", str(seconds), path]
        elif mpv:
            command = [mpv, "--no-video", "--really-quiet", "--keep-open=no", f"--start={seconds}", path]
        elif vlc:
            command = [vlc, "--intf", "dummy", "--play-and-exit", "--no-video", f"--start-time={seconds}", path]
        else:
            raise OSError("Seeking isn't available for this sound on this computer.")
        try:
            self._audio_process = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise OSError(f"Could not play from that position: {error}") from error

    def stop(self):
        if self._stream_player is not None:
            try:
                self._stream_player.stop()
            except OSError as error:
                if self._on_status is not None:
                    self._on_status(str(error))
                raise
            self._stream_player = None
        if self._poll_id is not None:
            self._parent.after_cancel(self._poll_id)
            self._poll_id = None
        if self._mci_alias is not None:
            _mci(f"close {self._mci_alias}")
            self._mci_alias = None
        if platform.system() == "Windows" and not _isolate_windows_audio():
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except (ImportError, RuntimeError):
                pass
        if self._audio_process is not None:
            try:
                if self._audio_process.poll() is None:
                    self._audio_process.terminate()
            except (OSError, subprocess.SubprocessError):
                pass
            self._audio_process = None
        self._audio_path = None
        self._uses_default_player = False


class AutoPlaySelection:
    def __init__(self, preview):
        self.preview = preview
        self._previous = None

    def update(self, paths, enabled):
        if not enabled:
            self._previous = None
            return None
        if len(paths) != 1:
            if self._previous is not None:
                self.preview.stop()
            self._previous = None
            return None
        path = paths[0]
        if path == self._previous:
            return None
        self._previous = path
        try:
            self.preview.play(path, allow_default_player=False)
        except (OSError, ValueError):
            self.preview.stop()
            raise
        return path
