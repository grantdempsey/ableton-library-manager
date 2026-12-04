import array
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import wave

import gui_theme
from audio_duration import _read_duration


MAX_WAVEFORM_BYTES = 60 * 1024 * 1024
MAX_FFMPEG_SAMPLES = 262144


def _wav_peaks(path, buckets):
    """Return bounded WAV peaks for the existing Library waveform."""
    try:
        if os.path.getsize(path) > MAX_WAVEFORM_BYTES:
            return []
        with wave.open(path, "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            data = handle.readframes(handle.getnframes())
    except (OSError, EOFError, wave.Error):
        return []
    if width == 2:
        samples = array.array("h")
        samples.frombytes(data[: len(data) - len(data) % 2])
        scale = 32768.0
    elif width == 3:
        count = len(data) // 3
        high = bytearray(count * 2)
        high[0::2] = data[1:count * 3:3]
        high[1::2] = data[2:count * 3:3]
        samples = array.array("h")
        samples.frombytes(bytes(high))
        scale = 32768.0
    elif width == 1:
        samples = array.array("b", (b - 128 for b in data))
        scale = 128.0
    else:
        return []
    if sys.byteorder == "big" and width in (2, 3):
        samples.byteswap()
    samples = samples[::channels] if channels > 1 else samples
    total = len(samples)
    if total == 0:
        return []
    buckets = min(buckets, total)
    peaks = []
    for index in range(buckets):
        chunk = samples[index * total // buckets:(index + 1) * total // buckets]
        if chunk:
            peaks.append((min(chunk) / scale, max(chunk) / scale))
    return peaks


def read_waveform(path, buckets=256):
    """Read all short sounds, or bounded windows across longer ones."""
    try:
        import soundfile
    except (ImportError, OSError):
        soundfile = None

    if soundfile is None and os.path.splitext(path)[1].lower() == ".wav":
        peaks = _wav_peaks(path, buckets)
        if not peaks:
            raise OSError("This WAV could not be read for a waveform.")
        return peaks, True
    if soundfile is not None:
        try:
            return _soundfile_waveform(soundfile, path, buckets)
        except (OSError, RuntimeError, ValueError) as error:
            if not os.path.isfile(path):
                raise
            problem = str(error)
    else:
        problem = "Install SoundFile to preview this format."
    try:
        return _ffmpeg_waveform(path, buckets)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip() if (
            isinstance(error, subprocess.CalledProcessError) and error.stderr
        ) else str(error)
        raise OSError(f"{problem} Additional audio decoder: {detail}") from error


def _soundfile_waveform(soundfile, path, buckets):
    with soundfile.SoundFile(path) as audio:
        frames = audio.frames
        if frames <= 0:
            raise ValueError("This sound contains no audio frames.")
        if audio.channels > 32:
            raise ValueError("This sound has too many channels for waveform preview.")
        count = min(buckets, frames)
        peaks = []
        sampled = False
        for index in range(count):
            start = index * frames // count
            end = (index + 1) * frames // count
            length = end - start
            if length <= 4096:
                windows = ((start, length),)
            else:
                sampled = True
                size = 1365
                windows = ((start, size), ((start + end - size) // 2, size),
                           (end - size, size))
            lows, highs = [], []
            for position, size in windows:
                audio.seek(position)
                data = audio.read(size, dtype="float32", always_2d=True)
                if len(data) != size:
                    raise OSError("The sound changed or could not be read completely.")
                low, high = float(data.min()), float(data.max())
                if not math.isfinite(low) or not math.isfinite(high):
                    raise ValueError("The sound contains invalid audio samples.")
                lows.append(low)
                highs.append(high)
            peaks.append((min(lows), max(highs)))
    return peaks, sampled


def _ffprobe_duration(path, probe):
    result = subprocess.run(
        [probe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, timeout=10, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        duration = float(result.stdout.strip())
    except ValueError as error:
        raise ValueError("The sound's duration could not be read.") from error
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("The sound's duration is invalid.")
    return duration


def _ffmpeg_waveform(path, buckets):
    ffmpeg = shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")
    probe = shutil.which("ffprobe") or shutil.which("ffprobe.exe")
    if not ffmpeg or not probe:
        raise OSError("FFmpeg and FFprobe are not installed; they can preview additional formats.")
    duration = _ffprobe_duration(path, probe)
    if duration > MAX_FFMPEG_SAMPLES:
        raise ValueError("The sound is too long for this waveform preview.")
    rate = 96000
    interval = duration / buckets
    window = 1024 / rate
    audio_filter = (
        f"aresample={rate},asetnsamples=n=1024:p=0,"
        f"aselect=lt(mod(t\\,{interval:.12g})\\,{window:.12g}),"
        f"atrim=end_sample={MAX_FFMPEG_SAMPLES}"
    )
    result = subprocess.run(
        [ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0",
         "-vn", "-sn", "-dn", "-af", audio_filter,
         "-ac", "2", "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1"],
        capture_output=True, timeout=20, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    samples = array.array("h")
    samples.frombytes(result.stdout[:len(result.stdout) - len(result.stdout) % 4])
    if sys.byteorder == "big":
        samples.byteswap()
    frames = len(samples) // 2
    if not frames:
        raise ValueError("The audio decoder returned no samples.")
    peaks = []
    count = min(buckets, frames)
    for index in range(count):
        chunk = samples[2 * (index * frames // count):2 * ((index + 1) * frames // count)]
        peaks.append((min(chunk) / 32768.0, max(chunk) / 32768.0))
    return peaks, True


class WaveformPreview:
    def __init__(self, parent, *, on_seek=None, height=34,
                 empty_message="Select one sound to see its waveform."):
        self.canvas = tk.Canvas(
            parent, height=height, bg=gui_theme.THEME["bg_dark"],
            highlightthickness=1, highlightbackground=gui_theme.THEME["border"],
        )
        self._on_seek = on_seek
        self._empty_message = empty_message
        self._duration = None
        self._path = None
        self._generation = 0
        self._running = False
        self._after_id = None
        self._results = queue.Queue()
        self._peaks = None
        self._sampled = False
        self._message = empty_message
        self.canvas.bind("<Configure>", self._draw)
        self.canvas.bind("<Destroy>", self._destroy)
        if on_seek is not None:
            self.canvas.bind("<Button-1>", self._seek)

    def select(self, paths):
        path = paths[0] if len(paths) == 1 else None
        if path == self._path:
            return
        self._path = path
        self._generation += 1
        self._peaks = None
        self._duration = None
        self.canvas.configure(cursor="")
        self._message = "Reading waveform…" if path else self._empty_message
        self._draw()
        if not self._running and path:
            if self._after_id is not None:
                self.canvas.after_cancel(self._after_id)
            self._after_id = self.canvas.after(80, self._start)

    def _start(self):
        self._after_id = None
        if self._running or self._path is None:
            return
        path, generation, results = self._path, self._generation, self._results
        seeking = self._on_seek is not None
        self._running = True

        def worker():
            reported = False
            try:
                try:
                    result = read_waveform(path)
                    if seeking:
                        duration = _read_duration(path)
                        if duration is None:
                            probe = shutil.which("ffprobe") or shutil.which("ffprobe.exe")
                            if probe:
                                try:
                                    duration = _ffprobe_duration(path, probe)
                                except (OSError, ValueError, subprocess.SubprocessError):
                                    duration = None
                        result = (*result, duration)
                except (OSError, ValueError, RuntimeError, EOFError, wave.Error) as error:
                    results.put((generation, None, str(error)))
                else:
                    results.put((generation, result, None))
                reported = True
            finally:
                if not reported:
                    results.put((generation, None, f"Unexpected waveform error: {sys.exc_info()[1]}"))

        threading.Thread(target=worker, daemon=True).start()
        self._after_id = self.canvas.after(30, self._poll)

    def _poll(self):
        self._after_id = None
        try:
            generation, result, error = self._results.get_nowait()
        except queue.Empty:
            self._after_id = self.canvas.after(30, self._poll)
            return
        self._running = False
        if generation == self._generation:
            if error is not None:
                self._message = f"Waveform unavailable: {error}"
            else:
                self._peaks, self._sampled = result[:2]
                if self._on_seek is not None:
                    self._duration = result[2]
                    if self._duration and self._duration > 0:
                        self.canvas.configure(cursor="hand2")
                if not any(low or high for low, high in self._peaks):
                    self._message = (
                        "No signal in preview (partial)." if self._sampled
                        else "No signal in this sound."
                    )
                elif self._on_seek is not None and not self._duration:
                    self._message = "Waveform shown; seeking unavailable."
                else:
                    self._message = ""
            self._draw()
        elif self._path is not None:
            self._after_id = self.canvas.after(80, self._start)

    def _seek(self, event):
        if self._path is None or self._peaks is None:
            return
        if self._duration is None or self._duration <= 0:
            self._message = "Can't seek: sound length unavailable."
            self._draw()
            return
        width = self.canvas.winfo_width()
        if width <= 1:
            return
        fraction = max(0.0, min(1.0, event.x / (width - 1)))
        # The very end has no audio to play.
        seconds = min(fraction * self._duration, max(0.0, self._duration - 0.001))
        self._on_seek(self._path, seconds)

    def _draw(self, _event=None):
        canvas = self.canvas
        canvas.delete("all")
        width, height = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
        middle = height / 2
        if self._peaks:
            canvas.create_line(0, middle, width, middle, fill=gui_theme.THEME["border"])
            for index, (low, high) in enumerate(self._peaks):
                x = index * (width - 1) / max(1, len(self._peaks) - 1)
                canvas.create_line(
                    x, middle - max(-1, min(1, high)) * (middle - 3),
                    x, middle - max(-1, min(1, low)) * (middle - 3) + 1,
                    fill=gui_theme.THEME["accent_neon"],
                )
        if self._message:
            canvas.create_text(
                6, middle, anchor="w", fill=gui_theme.THEME["fg_muted"], text=self._message,
            )

    def _destroy(self, event):
        if event.widget is self.canvas and self._after_id is not None:
            self.canvas.after_cancel(self._after_id)
            self._after_id = None


class OriginalSoundPreview(tk.Frame):
    """A reference sound that stays separate from a selectable results table."""

    def __init__(self, parent, *, on_play, on_seek):
        theme = gui_theme.THEME
        super().__init__(parent, bg=theme["bg_dark"])
        self.path = None
        header = tk.Frame(self, bg=theme["bg_dark"])
        header.pack(fill="x")
        self.label = tk.Label(
            header, text="Original", anchor="w", bg=theme["bg_dark"],
            fg=theme["fg_light"], font=("Segoe UI", 9),
        )
        self.label.pack(side="left", fill="x", expand=True)
        self.play_button = tk.Button(
            header, text="Play original", command=lambda: on_play(self.path),
            bg=theme["btn_secondary"], fg=theme["fg_light"],
            activebackground=theme["btn_secondary_hover"], activeforeground=theme["fg_light"],
            disabledforeground=theme["fg_muted"], bd=0, padx=10,
            font=("Segoe UI", 9, "bold"),
        )
        self.play_button.pack(side="right", padx=(6, 0))
        self.waveform = WaveformPreview(self, on_seek=on_seek)
        self.waveform.canvas.pack(fill="x")

    def set_path(self, path):
        self.path = path
        name = os.path.basename(path) if path else ""
        if len(name) > 25:
            name = name[:11] + "..." + name[-11:]
        self.label.configure(text=f"Original: {name}" if name else "Original")
        self.waveform.select((path,) if path else ())
