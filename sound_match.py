"""On-device CLAP fingerprints, similarity search, and category review.

Uses the LAION CLAP audio encoder (Apache-2.0) to turn each sound into a fingerprint, then a
category references shared with Import/Organize. Similarity and review remain advice until
explicitly approved.
"""
import hashlib
import math
import os
import sqlite3
import stat
import sys
import threading
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import serum_presets
import sorter_engine
import tag_evidence

MODEL_REVISION = "59c01294eefe1dec2978aebbd6494c7eb1def888"
MODEL_URL = (
    "https://huggingface.co/codebucketsolutions/clap-htsat-unfused-onnx/resolve/"
    f"{MODEL_REVISION}/audio.int8.onnx"
)
MODEL_PAGE = "https://huggingface.co/codebucketsolutions/clap-htsat-unfused-onnx"
MODEL_SHA256 = "8a0a1b9830c29ba5c6eafecbf9ea1d91b93da247b257d71831ff3b975a91e0c0"
MODEL_SIZE = 38401688
MODEL_FILE = "audio.int8.onnx"
SAMPLE_RATE = 48000
CLIP_SAMPLES = SAMPLE_RATE * 10
DIMENSIONS = 512
NEIGHBOURS = 10
SHARPNESS = 10.0
CONFIDENT = 0.9
MIN_EXAMPLES = 15
MAX_EXAMPLES = 400
LISTEN_EXTS = {".wav", ".aif", ".aiff", ".aifc", ".flac", ".mp3", ".ogg", ".oga"}


class Cancelled(Exception):
    pass


def data_directory():
    return os.path.join(os.path.dirname(sorter_engine.ASSET_INDEX_FILE), "sound-listening")


MODEL_BUNDLE_FOLDER = "sound-listening"


def bundled_model_path():
    """The model shipped inside the packaged app, or None when running from source."""
    base = getattr(sys, "_MEIPASS", None)
    return os.path.join(base, MODEL_BUNDLE_FOLDER, MODEL_FILE) if base else None


def downloaded_model_path():
    return os.path.join(data_directory(), MODEL_FILE)


def model_path():
    """Prefer the model shipped with the app, so fingerprinting needs no download."""
    bundled = bundled_model_path()
    if bundled and os.path.isfile(bundled):
        return bundled
    return downloaded_model_path()


def database_path():
    return os.path.join(data_directory(), "fingerprints.db")


def runtime_problem():
    """None when listening can run here, else a plain explanation (no heavy imports)."""
    import importlib.util

    for module in ("numpy", "onnxruntime", "soundfile"):
        if importlib.util.find_spec(module) is None:
            return f"Audio analysis isn't available in this copy of the app ({module} is missing)."
    return None


def model_ready():
    try:
        return os.path.getsize(model_path()) == MODEL_SIZE
    except OSError:
        return False


def verify_model_file(path):
    if os.path.getsize(path) != MODEL_SIZE:
        return False
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == MODEL_SHA256


def download_model(progress=None, cancel=None, opener=None):
    """Download and verify the listening model; a stopped or damaged download leaves nothing behind."""
    os.makedirs(data_directory(), exist_ok=True)
    target = downloaded_model_path()
    partial = target + ".part"
    request = urllib.request.Request(MODEL_URL, headers={"User-Agent": "AbletonLibraryManager"})
    digest = hashlib.sha256()
    done = 0
    try:
        with (opener or urllib.request.urlopen)(request, timeout=60) as response, open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length") or MODEL_SIZE)
            while True:
                if cancel is not None and cancel():
                    raise Cancelled()
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if done != MODEL_SIZE or digest.hexdigest() != MODEL_SHA256:
            raise ValueError("The download was incomplete or damaged. Nothing was installed; try again.")
        os.replace(partial, target)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    return target


MAX_CLIPS = 3


def _clip(data, rate):
    import numpy as np

    audio = data.mean(axis=1)
    if rate != SAMPLE_RATE and audio.size:
        count = max(1, int(round(audio.size * SAMPLE_RATE / rate)))
        audio = np.interp(
            np.linspace(0, audio.size - 1, count), np.arange(audio.size), audio
        ).astype(np.float32)
    audio = audio[:CLIP_SAMPLES]
    if audio.size == 0 or not np.any(audio):
        return None
    audio = np.tile(audio, max(1, CLIP_SAMPLES // audio.size))[:CLIP_SAMPLES]
    return np.pad(audio, (0, CLIP_SAMPLES - audio.size))


def load_clips(path):
    """10-second, 48 kHz mono clips to fingerprint: the start, plus the middle and end of longer sounds.

    Short sounds are repeated to fill the clip (the model's training setup). Measured on loops,
    averaging slices across a long sound matched its category better than the start alone."""
    import soundfile

    info = soundfile.info(path)
    clip_frames = int(info.samplerate * 10) + 1
    if info.frames <= 0:
        starts = [0]
    else:
        count = min(MAX_CLIPS, -(-int(info.frames) // clip_frames))
        last = max(0, int(info.frames) - clip_frames)
        starts = [round(last * index / (count - 1)) if count > 1 else 0 for index in range(count)]
    clips = []
    for start in starts:
        frames = min(clip_frames, int(info.frames) - start) if info.frames > 0 else -1
        data, rate = soundfile.read(path, start=start, frames=frames, dtype="float32", always_2d=True)
        clip = _clip(data, rate)
        if clip is not None:
            clips.append(clip)
    if not clips:
        raise ValueError("silent or empty")
    return clips


def load_clip(path):
    """The first clip load_clips would fingerprint."""
    return load_clips(path)[0]


class Listener:
    def __init__(self):
        import onnxruntime

        # Measured on the int8 model: a few sounds in flight at once (two threads each) roughly
        # doubles throughput over one sound at a time, while leaving half the cores for the app.
        cores = os.cpu_count() or 2
        self.workers = max(1, min(4, cores // 4))
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2 if self.workers > 1 else max(1, min(4, cores // 2))
        self.session = onnxruntime.InferenceSession(
            model_path(), options, providers=["CPUExecutionProvider"]
        )

    def fingerprint(self, path):
        import numpy as np

        vectors = []
        for clip in load_clips(path):
            vector = self.session.run(None, {"audio": clip[None]})[0][0].astype(np.float32)
            norm = float(np.linalg.norm(vector))
            if math.isfinite(norm) and norm:
                vectors.append(vector / norm)
        if not vectors:
            raise ValueError("no usable sound")
        vector = np.mean(vectors, axis=0)
        norm = float(np.linalg.norm(vector))
        if not math.isfinite(norm) or norm == 0:
            raise ValueError("no usable sound")
        return vector / norm


def _connect(*, check_same_thread=True):
    os.makedirs(data_directory(), exist_ok=True)
    connection = sqlite3.connect(database_path(), timeout=30, check_same_thread=check_same_thread)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS fingerprints (path TEXT PRIMARY KEY, size INTEGER, "
        "mtime_ns INTEGER, vector BLOB)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS unreadable (path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER)"
    )
    connection.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS audio_types (path TEXT PRIMARY KEY, size INTEGER, "
        "mtime_ns INTEGER, version INTEGER, finding TEXT NOT NULL)"
    )
    row = connection.execute("SELECT value FROM meta WHERE key = 'model'").fetchone()
    if row is None or row[0] != MODEL_SHA256:
        connection.execute("DELETE FROM fingerprints")
        connection.execute("DELETE FROM unreadable")
        connection.execute("INSERT OR REPLACE INTO meta VALUES ('model', ?)", (MODEL_SHA256,))
        connection.commit()
    return connection


ONE_SHOT = "one-shot"
LOOP = "loop"
KINDS = (ONE_SHOT, LOOP)


def one_shot_root(library_root):
    return os.path.join(library_root, "Samples", "One-Shots")


def loop_root(library_root):
    return os.path.join(library_root, "Samples", "Loops")


def _under(path, folder):
    return os.path.normcase(os.path.abspath(path)).startswith(
        os.path.normcase(os.path.join(os.path.abspath(folder), ""))
    )


def sound_kind(path, library_root):
    """Loops are only compared with loops, and everything else with one-shots."""
    return LOOP if _under(path, loop_root(library_root)) else ONE_SHOT


def _indexed(folder):
    clause, parameters = sorter_engine._library_root_clause(folder)
    connection = sorter_engine._asset_index_connection()
    try:
        rows = connection.execute(f"SELECT a.path FROM assets a WHERE {clause}", parameters).fetchall()
    finally:
        connection.close()
    return sorted(
        path for (path,) in rows
        if os.path.splitext(path)[1].lower() in LISTEN_EXTS
        and not serum_presets.is_review_protected(path)
    )


def indexed_one_shots(library_root):
    """Indexed audio under Samples/One-Shots that the listener can decode."""
    return _indexed(one_shot_root(library_root))


def indexed_sounds(library_root, kind=None):
    """Indexed one-shots, then loops (so one-shots are fingerprinted first); `kind` picks just one."""
    if kind == ONE_SHOT:
        return indexed_one_shots(library_root)
    if kind == LOOP:
        return _indexed(loop_root(library_root))
    return indexed_one_shots(library_root) + _indexed(loop_root(library_root))


def listening_counts(library_root, kind=None):
    """(listened, total) indexed sounds, without reading files; used to show where listening stands."""
    paths = indexed_sounds(library_root, kind)
    connection = _connect()
    try:
        known = {path for (path,) in connection.execute(
            "SELECT path FROM fingerprints UNION SELECT path FROM unreadable")}
    finally:
        connection.close()
    return sum(1 for path in paths if path in known), len(paths)


def fingerprint_counts(library_root):
    """(fingerprinted, total) one-shots and loops, or None when this copy can't fingerprint."""
    if runtime_problem():
        return None
    if not os.path.exists(database_path()):
        return 0, len(indexed_sounds(library_root))
    return listening_counts(library_root)


def listen(library_root, *, progress=None, cancel=None, listener_factory=None):
    """Fingerprint new or changed one-shots and loops; saved as it goes, so stopping keeps finished work."""
    global _cache
    paths = indexed_sounds(library_root)
    connection = _connect()
    try:
        # Files that couldn't be read are remembered too, so they count as done until they change.
        known = {
            path: (size, mtime) for path, size, mtime in
            connection.execute("SELECT path, size, mtime_ns FROM unreadable")
        }
        known.update(
            (path, (size, mtime)) for path, size, mtime in
            connection.execute("SELECT path, size, mtime_ns FROM fingerprints")
        )
        wanted = set(paths)
        root = os.path.normcase(os.path.join(os.path.abspath(library_root), ""))
        gone = [
            path for path in known
            if path not in wanted and os.path.normcase(os.path.abspath(path)).startswith(root)
        ]
        connection.executemany("DELETE FROM fingerprints WHERE path = ?", [(path,) for path in gone])
        connection.executemany("DELETE FROM unreadable WHERE path = ?", [(path,) for path in gone])
        connection.commit()
        todo = []
        missing = 0
        for path in paths:
            try:
                stat = os.stat(path)
            except OSError:
                missing += 1
                continue
            if known.get(path) != (stat.st_size, stat.st_mtime_ns):
                todo.append((path, stat.st_size, stat.st_mtime_ns))
        result = {"total": len(paths), "new": len(todo), "listened": 0, "unreadable": missing,
                  "already": len(paths) - len(todo) - missing, "stopped": False}
        if progress is not None:
            progress(0, len(todo), result)
        if not todo:
            return result
        listener = (listener_factory or Listener)()
        workers = max(1, int(getattr(listener, "workers", 1)))

        def fingerprint(path):
            try:
                return listener.fingerprint(path)
            except Exception:  # noqa: BLE001 - any undecodable file is skipped and counted
                return None
        batch, broken = [], []
        pool = ThreadPoolExecutor(workers, thread_name_prefix="listen") if workers > 1 else None
        try:
            step = workers * 4
            index = 0
            while index < len(todo):
                if cancel is not None and cancel():
                    result["stopped"] = True
                    break
                chunk = todo[index:index + step]
                paths_in_chunk = [path for path, _size, _mtime in chunk]
                vectors = pool.map(fingerprint, paths_in_chunk) if pool else map(fingerprint, paths_in_chunk)
                for (path, size, mtime), vector in zip(chunk, vectors):
                    index += 1
                    if vector is None:
                        result["unreadable"] += 1
                        broken.append((path, size, mtime))
                    else:
                        batch.append((path, size, mtime, vector.tobytes()))
                        result["listened"] += 1
                    if len(batch) + len(broken) >= 64:
                        _save(connection, batch, broken)
                    if progress is not None:
                        progress(index, len(todo), result)
                    if pool is None and index < len(todo) and cancel is not None and cancel():
                        break
                else:
                    continue
                result["stopped"] = True
                break
        finally:
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
        _save(connection, batch, broken)
        return result
    finally:
        connection.close()
        with _lock:
            _cache = None
            _fingerprinted.clear()


def _save(connection, batch, broken):
    if not batch and not broken:
        return
    connection.executemany("INSERT OR REPLACE INTO fingerprints VALUES (?, ?, ?, ?)", batch)
    connection.executemany("DELETE FROM unreadable WHERE path = ?", [(row[0],) for row in batch])
    connection.executemany("INSERT OR REPLACE INTO unreadable VALUES (?, ?, ?)", broken)
    connection.executemany("DELETE FROM fingerprints WHERE path = ?", [(row[0],) for row in broken])
    connection.commit()
    batch.clear()
    broken.clear()


_lock = threading.Lock()
_cache = None
_fingerprinted = {}


def reconcile_transfer(journal, *, connection=None):
    """Carry listening results across a verified committed transfer when the source is unchanged."""
    global _cache
    if (not os.path.exists(database_path())
            or os.path.splitext(journal["destination"])[1].lower() not in LISTEN_EXTS):
        return
    source, destination = journal["source"], journal["destination"]
    source_identity = journal["source_identity"]
    destination_identity = journal["destination_identity"] if journal["duplicate"] else journal["stage_identity"]
    info = os.stat(destination, follow_symlinks=False)
    if (destination_identity is None or not stat.S_ISREG(info.st_mode)
            or (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino) != (
                destination_identity["size"], destination_identity["modified_ns"],
                destination_identity["device"], destination_identity["inode"])):
        return
    own_connection = connection is None
    if connection is None:
        connection = _connect()
    try:
        with connection:
            type_source = os.path.normcase(os.path.abspath(source))
            type_destination = os.path.normcase(os.path.abspath(destination))
            type_row = connection.execute(
                "SELECT version, finding FROM audio_types WHERE path = ? AND size = ? AND mtime_ns = ?",
                (type_source, source_identity["size"], source_identity["modified_ns"]),
            ).fetchone()
            if type_row is not None:
                connection.execute(
                    "INSERT OR REPLACE INTO audio_types VALUES (?, ?, ?, ?, ?)",
                    (type_destination, info.st_size, info.st_mtime_ns, *type_row),
                )
                if not journal["copy"]:
                    connection.execute("DELETE FROM audio_types WHERE path = ?", (type_source,))
            row = connection.execute(
                "SELECT vector FROM fingerprints WHERE path = ? AND size = ? AND mtime_ns = ?",
                (source, source_identity["size"], source_identity["modified_ns"]),
            ).fetchone()
            if row is not None:
                connection.execute(
                    "INSERT OR REPLACE INTO fingerprints VALUES (?, ?, ?, ?)",
                    (destination, info.st_size, info.st_mtime_ns, row[0]),
                )
                connection.execute("DELETE FROM unreadable WHERE path = ?", (destination,))
                if not journal["copy"]:
                    connection.execute("DELETE FROM fingerprints WHERE path = ?", (source,))
            else:
                unreadable = connection.execute(
                    "SELECT 1 FROM unreadable WHERE path = ? AND size = ? AND mtime_ns = ?",
                    (source, source_identity["size"], source_identity["modified_ns"]),
                ).fetchone()
                if unreadable is not None:
                    existing = connection.execute(
                        "SELECT 1 FROM fingerprints WHERE path = ? AND size = ? AND mtime_ns = ?",
                        (destination, info.st_size, info.st_mtime_ns),
                    ).fetchone()
                    if existing is None:
                        connection.execute("DELETE FROM fingerprints WHERE path = ?", (destination,))
                        connection.execute(
                            "INSERT OR REPLACE INTO unreadable VALUES (?, ?, ?)",
                            (destination, info.st_size, info.st_mtime_ns),
                        )
                    if not journal["copy"]:
                        connection.execute("DELETE FROM unreadable WHERE path = ?", (source,))
    finally:
        if own_connection:
            connection.close()
        with _lock:
            _cache = None
            _fingerprinted.clear()


def fingerprinted_paths():
    """Case-normalised paths that have a stored fingerprint; cached until listening runs again.

    Cheap enough for table rendering: reads only paths, once, and never creates the database."""
    with _lock:
        known = _fingerprinted.get("paths")
    if known is not None:
        return known
    known = frozenset()
    if os.path.exists(database_path()):
        try:
            connection = sqlite3.connect(f"file:{database_path()}?mode=ro", uri=True, timeout=5)
            try:
                known = frozenset(
                    os.path.normcase(os.path.abspath(path))
                    for (path,) in connection.execute("SELECT path FROM fingerprints")
                )
            finally:
                connection.close()
        except sqlite3.Error:
            return frozenset()
    with _lock:
        _fingerprinted["paths"] = known
    return known


def is_fingerprinted(path, known=None):
    return os.path.normcase(os.path.abspath(path)) in (fingerprinted_paths() if known is None else known)


def _fingerprints(library_root, kind=ONE_SHOT, *, with_metadata=False):
    """(paths, matrix) for listened sounds of one kind under this library, cached until the next listen."""
    global _cache
    import numpy as np

    root = os.path.normcase(os.path.join(os.path.abspath(library_root), ""))
    with _lock:
        if _cache is not None and _cache[0] == root:
            result = _cache[1][kind]
            return (*result, _cache[2][kind]) if with_metadata else result
    empty = ([], np.zeros((0, DIMENSIONS), dtype=np.float32))
    if not os.path.exists(database_path()):
        return (*empty, {}) if with_metadata else empty
    connection = _connect()
    try:
        rows = [
            (path, vector, size, mtime_ns)
            for path, vector, size, mtime_ns in connection.execute(
                "SELECT path, vector, size, mtime_ns FROM fingerprints"
            )
            if os.path.normcase(os.path.abspath(path)).startswith(root)
            and not serum_presets.is_review_protected(path)
        ]
    finally:
        connection.close()
    by_kind, identities = {}, {}
    for each in KINDS:
        chosen = [(path, vector, size, mtime) for path, vector, size, mtime in rows
                  if sound_kind(path, library_root) == each]
        by_kind[each] = (
            [path for path, _vector, _size, _mtime in chosen],
            np.frombuffer(b"".join(vector for _path, vector, _size, _mtime in chosen), dtype=np.float32)
            .reshape(-1, DIMENSIONS) if chosen else empty[1],
        )
        identities[each] = {
            path: (size, mtime) for path, _vector, size, mtime in chosen
        }
    with _lock:
        _cache = (root, by_kind, identities)
    result = by_kind[kind]
    return (*result, identities[kind]) if with_metadata else result


def _standard_folders():
    folders = {}
    for sound_type, folder in tag_evidence.TYPE_TO_FOLDER.items():
        folders.setdefault(folder.casefold(), (folder, set()))[1].add(sound_type)
    return folders


def folder_label(path, library_root):
    """The standard one-shot folder a sound is filed in, or None for catch-all and custom folders."""
    try:
        parts = os.path.relpath(os.path.dirname(path), library_root).split(os.sep)
    except ValueError:
        return None
    if len(parts) < 3 or [part.casefold() for part in parts[:2]] != ["samples", "one-shots"]:
        return None
    entry = _standard_folders().get(parts[2].casefold())
    return entry[0] if entry else None


def loop_folder_label(path, library_root):
    """The loop category folder a loop is filed in, or None for Needs review and custom folders."""
    try:
        parts = os.path.relpath(os.path.dirname(path), library_root).split(os.sep)
    except ValueError:
        return None
    if len(parts) < 3 or [part.casefold() for part in parts[:2]] != ["samples", "loops"]:
        return None
    categories = {
        category.casefold(): category for category in sorter_engine.LOOP_ROLE_CATEGORIES
        if category != "Needs review"
    }
    return categories.get(parts[2].casefold())


def _duplicate_folder_advice(facts):
    expected = {item["expected"] for item in facts.values()}
    comparable = None not in expected and len(expected) == 1 and all(
        item["actual"] is not None for item in facts.values()
    )
    fits = [path for path, item in facts.items()
            if item["expected"] is not None and item["actual"] == item["expected"]]
    better = fits[0] if comparable and len(fits) == 1 and len(facts) > 1 else None
    result = {}
    for path, item in facts.items():
        if item.get("issue"):
            label, rank = "Cannot check", 4
            detail = item["issue"]
        elif item["expected"] is None:
            label, rank = "Not enough evidence", 3
            detail = "No clear saved category match. Listen before choosing a copy."
        else:
            category = item["expected"][1]
            detail = (f"Live tags point to {category}." if item["basis"] == "Live tags"
                      else f"{item['basis']} favors {category}.")
            if path == better:
                label, rank = "Likely better folder", 0
                detail += " Only this copy's folder matches. Nothing is marked automatically."
            elif better is not None:
                label, rank = "Other folder", 2
                detail += " Another copy's folder matches better. Listen before marking quarantine."
            elif path in fits:
                label, rank = ("Both folders fit" if comparable and len(facts) == 2 else "Folder fits"), 1
                detail += " There is no unique better copy; near matches can be different sounds."
            elif item["actual"] is None:
                label, rank = "Custom or review folder", 3
                detail += " This folder cannot be judged automatically."
            else:
                label, rank = ("Neither folder fits" if comparable and not fits and len(facts) == 2
                               else "Check folder"), 2
                detail += " Review placement rather than assuming either copy is correctly filed."
        result[path] = {"label": label, "detail": detail, "rank": rank}
    return result


def duplicate_folder_hints(groups, library_root, *, cancel=None, progress=None):
    """Compare folders using current manual tags and saved audio, without analyzing new audio."""
    import audio_categories

    groups = tuple(tuple(group) for group in groups)
    paths = tuple(dict.fromkeys(os.path.abspath(item["path"]) for group in groups for item in group))
    if progress:
        progress(0, len(paths), "Reading Live tags", None)
    if cancel and cancel():
        raise Cancelled()
    assignments = sorter_engine.ableton_tags.read_sample_assignments(paths)
    connection = _connect()
    planner = None
    facts, results = {}, {}
    try:
        for group in groups:
            for item in group:
                path = os.path.abspath(item["path"])
                if cancel and cancel():
                    raise Cancelled()
                if path in facts:
                    continue
                finding = {"actual": None, "expected": None}
                facts[path] = finding
                try:
                    sorter_engine._check_unlinked_path(Path(path))
                    info = os.stat(path)
                    if item.get("verification_pending") or (
                        item.get("size") is not None and item.get("modified_ns") is not None
                        and (info.st_size, info.st_mtime_ns) != (item["size"], item["modified_ns"])
                    ):
                        raise ValueError("Sound changed or could not be verified since the duplicate report.")
                    kind = sound_kind(path, library_root)
                    actual = (loop_folder_label(path, library_root) if kind == LOOP
                              else folder_label(path, library_root))
                    finding["actual"] = (kind, actual) if kind and actual else None
                    tags = assignments.get(os.path.normcase(path), ())
                    manual = tag_evidence.interpret_manual_tags(tags)
                    if (not manual.one_shot_eligible or len(manual.alternatives) > 1
                            or manual.is_loop and any(tag.casefold() == "type|one shot" for tag in tags)):
                        raise ValueError("Conflicting or protected Live sound tags need review.")
                    expected_kind = (LOOP if manual.is_loop else ONE_SHOT
                                     if any(tag.casefold() == "type|one shot" for tag in tags) else kind)
                    label = tag_evidence.TYPE_TO_FOLDER.get(manual.sound_type)
                    if label and expected_kind == LOOP:
                        label = audio_categories.ONE_SHOT_TO_LOOP.get(label, "Melodic & Harmonic")
                    finding["basis"] = "Live tags"
                    if label is None and expected_kind is not None:
                        cached = connection.execute(
                            "SELECT vector FROM fingerprints WHERE path = ? AND size = ? AND mtime_ns = ?",
                            (path, info.st_size, info.st_mtime_ns),
                        ).fetchone()
                        if cached is not None:
                            if planner is None:
                                if progress:
                                    progress(len(facts) - 1, len(paths), "Reading saved category examples", None)
                                planner = audio_categories.CategoryPlanner(library_root, cancel=cancel)
                            check = planner.classify_vector(
                                audio_categories._vector(cached[0]), expected_kind, exclude_path=path,
                            )
                            label = check["label"]
                            finding["basis"] = "Saved audio comparison"
                    if label and expected_kind:
                        finding["expected"] = (expected_kind, label)
                    after = os.stat(path)
                    if (after.st_size, after.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
                        raise ValueError("Sound changed while checking its folder.")
                except (ImportError, OSError, ValueError, sqlite3.Error) as error:
                    finding["expected"] = None
                    finding["issue"] = str(error)
            advice = _duplicate_folder_advice({os.path.abspath(item["path"]): facts[os.path.abspath(item["path"])]
                                               for item in group})
            results.update(advice)
            if progress:
                progress(len(facts), len(paths), "Comparing duplicate folders", advice)
        return results
    finally:
        if planner is not None:
            planner.close()
        connection.close()


def live_tag_for_folder(folder):
    entry = _standard_folders().get((folder or "").casefold())
    if not entry or len(entry[1]) != 1:
        return None
    return tag_evidence.TYPE_TO_LIVE_TAG.get(next(iter(entry[1])))


def _labels(paths, library_root, kind=ONE_SHOT):
    """Your Live type tag if it names one type, else the standard folder the sound is in.

    Loops use their loop category folder; Live's one-shot type tags don't name loop categories."""
    if kind == LOOP:
        return [loop_folder_label(path, library_root) for path in paths]
    try:
        manual = sorter_engine.ableton_tags.read_sample_assignments(paths)
    except (OSError, ValueError) as error:
        raise ValueError(
            "Could not read Live tags, so sounds could not be compared. "
            f"Check the folder in Live and try again. Details: {error}"
        ) from error
    labels = []
    for path in paths:
        tags = manual.get(os.path.normcase(os.path.abspath(path)), ())
        sound_type = tag_evidence.interpret_manual_tags(tags).sound_type if tags else None
        if sound_type in tag_evidence.TYPE_TO_FOLDER:
            labels.append(tag_evidence.TYPE_TO_FOLDER[sound_type])
        else:
            labels.append(folder_label(path, library_root))
    return labels


def _reference(labels):
    """Indexes of examples to learn from: up to MAX_EXAMPLES per folder, folders with enough examples."""
    by_label = {}
    for index, label in enumerate(labels):
        if label:
            by_label.setdefault(label, []).append(index)
    chosen = []
    for members in by_label.values():
        if len(members) < MIN_EXAMPLES:
            continue
        if len(members) > MAX_EXAMPLES:
            step = len(members) / MAX_EXAMPLES
            members = [members[int(i * step)] for i in range(MAX_EXAMPLES)]
        chosen.extend(members)
    return sorted(chosen)


def _votes(similarities, reference_labels):
    import numpy as np

    count = min(NEIGHBOURS, similarities.shape[1])
    nearest = np.argpartition(-similarities, count - 1, axis=1)[:, :count]
    results = []
    for row, indexes in enumerate(nearest):
        votes = Counter()
        for index in indexes:
            if similarities[row, index] > -1:
                votes[reference_labels[index]] += math.exp(SHARPNESS * float(similarities[row, index]))
        total = sum(votes.values())
        if not total:
            results.append((None, 0.0))
            continue
        label, weight = votes.most_common(1)[0]
        results.append((label, weight / total))
    return results


def needs_category_review(path, library_root):
    """Recognize unresolved sample folders, including the previous one-shot name."""
    try:
        parts = os.path.relpath(path, library_root).split(os.sep)
    except ValueError:
        return False
    if len(parts) < 3 or parts[0].casefold() != "samples":
        return False
    if parts[1].casefold() == sorter_engine.REVIEW_FOLDER.casefold():
        return True
    if len(parts) < 4:
        return False
    if parts[1].casefold() == "one-shots":
        return parts[2].casefold() in sorter_engine.ONE_SHOT_REVIEW_FOLDERS
    return (parts[1].casefold() == "loops"
            and sorter_engine.REVIEW_FOLDER.casefold() in {part.casefold() for part in parts[2:-1]})


def _placement_review_paths(library_root, cancel):
    clause, parameters = sorter_engine._library_root_clause(library_root)
    connection = sorter_engine._asset_index_connection()
    paths = set()
    try:
        for path, reason, confidence in connection.execute(
            f"SELECT a.path, a.classification_reason, a.confidence FROM assets a WHERE {clause}", parameters,
        ):
            if cancel and cancel():
                raise Cancelled()
            if sorter_engine.needs_placement_review({"reason": reason, "confidence": confidence}):
                paths.add(os.path.normcase(os.path.abspath(path)))
    finally:
        connection.close()
    return paths


def review(library_root, *, cancel=None, threshold=CONFIDENT, progress=None, review_only=False,
           paths=None):
    """Sounds whose sound confidently matches a different folder than the one they're in.

    One-shots are compared with one-shot folders and loops with loop categories."""
    import audio_categories

    summary = {"listened": 0, "examples": 0, "folders": 0, "outdated": 0, "items": [],
               "review_only": review_only, "selected_review": paths is not None}
    review_paths = ({os.path.normcase(os.path.abspath(path)) for path in paths}
                    if paths is not None else _placement_review_paths(library_root, cancel)
                    if review_only else set())
    planner = audio_categories.CategoryPlanner(library_root, cancel=cancel)
    try:
        for kind in KINDS:
            part = _review_kind(library_root, kind, cancel, threshold, planner=planner,
                                progress=progress, review_only=review_only,
                                review_paths=review_paths, selected_only=paths is not None)
            for key in ("listened", "examples", "folders", "outdated"):
                summary[key] += part[key]
            summary["items"].extend(part["items"])
        planner.validate_references()
    finally:
        planner.close()
    summary["items"].sort(key=lambda item: (item.get("tentative", False), -item["confidence"]))
    return summary


def _check_destination_metadata(destination):
    metadata = sorter_engine.ableton_tags.read_sample_metadata([destination])[os.path.normcase(destination)]
    if any(metadata.values()):
        raise ValueError(
            "The destination already has Live metadata for this name, although no sound is there. "
            "No sound was moved. Review that metadata in Ableton Live before trying again."
        )


def plan_suggested_moves(items, library_root, *, cancel=None, progress=None):
    """Prepare explicit, collision-free destinations without changing files."""
    import sample_types

    root = os.path.abspath(library_root)
    sorter_engine.ableton_tags.check_tag_edit_recovery(
        sorter_engine.tag_edit_recovery_directory()
    )
    planned, skipped, destinations, next_counters = [], [], set(), {}
    for index, item in enumerate(items):
        if cancel and cancel():
            raise Cancelled()
        source = os.path.abspath(item["path"])
        if progress:
            progress(index, len(items), os.path.basename(source))
        try:
            kind = sound_kind(source, root)
            source_root = loop_root(root) if kind == LOOP else one_shot_root(root)
            if not _under(source, source_root):
                raise ValueError("Sound is no longer in the expected library folder.")
            sorter_engine._check_unlinked_path(Path(source))
            if sorter_engine.get_indexed_asset(source) is None:
                raise ValueError("Sound is no longer indexed.")
            label = item["sounds_like"]
            if label is None:
                raise ValueError("No category suggested. Use Tag samples to choose a category, then Organize.")
            if kind == LOOP:
                if label not in sorter_engine.LOOP_ROLE_CATEGORIES[:-1]:
                    raise ValueError("This loop category is no longer available.")
                if "role" not in sorter_engine.LOOP_LAYOUT:
                    raise ValueError("The current loop layout has no role folder.")
                name = os.path.basename(source)
                normalized = sorter_engine._name_words(name)
                target = os.path.join(root, "Samples", "Loops", *sorter_engine.loop_subfolders(
                    normalized, name.lower(), role=label,
                ))
                tag = None
            else:
                entry = _standard_folders().get(label.casefold())
                if entry is None:
                    raise ValueError("This sound category is no longer available.")
                target = os.path.join(root, *tag_evidence.one_shot_folder(entry[0]))
                tag = live_tag_for_folder(entry[0])
            destination = os.path.join(target, os.path.basename(source))
            if os.path.normcase(source) == os.path.normcase(destination):
                raise ValueError("Sound is already in that folder.")
            filename = os.path.basename(source)
            original_key = os.path.normcase(os.path.abspath(destination))
            counter = next_counters.get(original_key, 0)
            while True:
                if cancel and cancel():
                    raise Cancelled()
                destination = os.path.join(target, sorter_engine._numbered_filename(filename, counter))
                key = os.path.normcase(os.path.abspath(destination))
                if key not in destinations and not os.path.lexists(destination):
                    break
                counter += 1
            sorter_engine._validate_destination(root, destination)
            _check_destination_metadata(destination)
            tags = sorter_engine.ableton_tags.read_sample_assignments([source]).get(
                os.path.normcase(source), ()
            )
            derived = sorter_engine.catalog_nonmanual_tags([source])[source]
            inherited = sorter_engine.catalog_inherited_tags([source])[source]
            metadata = sorter_engine.ableton_tags.read_sample_metadata([source])[os.path.normcase(source)]
            hidden = set(metadata["hidden_tags"])
            visible = set(tags) | (derived - hidden) | inherited
            manual = tag_evidence.interpret_manual_tags(visible)
            planned_types = tag_evidence.planned_sound_types(target, root)
            disagreement = tag_evidence.tag_disagreement(manual, planned_types, kind == LOOP)
            explicit_shot = any(tag.casefold() == "type|one shot" for tag in manual.assignments)
            protected_type = (
                not manual.one_shot_eligible or disagreement in ("loop", "one_shot")
                or (manual.is_loop and explicit_shot)
            )
            type_conflict = manual.one_shot_eligible and (
                disagreement in ("loop", "one_shot") or (manual.is_loop and explicit_shot)
            )
            category_conflict = len(manual.alternatives) > 1 or disagreement == "type"
            if (protected_type and not type_conflict) or (category_conflict and not tag and not type_conflict):
                if not manual.one_shot_eligible:
                    summary = "This special Type tag prevents a category move."
                    next_step = (
                        "Use Tag samples to review the special Type tag. If it is correct, "
                        "leave this sound in place rather than moving it as an ordinary sample."
                    )
                elif manual.is_loop and explicit_shot:
                    summary = "Both Loop and One Shot tags are set."
                    next_step = (
                        "Use Check Loop / One Shot tags to confirm one sound type, "
                        "then Organize if its folder needs to change. Reopen Review sound categories."
                    )
                elif disagreement in ("loop", "one_shot"):
                    summary = ("Loop tag conflicts with One-Shot placement." if disagreement == "loop"
                               else "One Shot tag conflicts with Loop placement.")
                    next_step = (
                        "Use Check Loop / One Shot tags to confirm the sound type. If the tag is correct, "
                        "use Organize to correct its folder instead. Reopen Review sound categories."
                    )
                else:
                    summary = ("Multiple Live sound categories need review." if len(manual.alternatives) > 1
                               else "Live sound category conflicts with this move.")
                    next_step = (
                        "Use Tag samples to review the sound-category tags. If the existing category "
                        "is correct, keep this sound in its current folder; otherwise correct the tags "
                        "and reopen Review sound categories."
                    )
                displayed_tags = ", ".join(tag.replace("|", " > ") for tag in manual.assignments)
                raise ValueError(
                    f"{summary}\nLive tags: {displayed_tags}\n"
                    f"Suggested folder: {os.path.relpath(target, root)}\nNext: {next_step}"
                )
            identity = sorter_engine._file_identity(source)
            if (identity["size"], identity["modified_ns"]) != item.get("fingerprint_identity"):
                raise ValueError("Sound changed since fingerprinting; scan and review it again.")
            change = {
                "source": source, "destination": destination,
                "identity": identity, "tags": tuple(tags),
                "live_tag": tag, "label": label, "renamed": counter > 0,
                "tentative": item.get("tentative", False),
                "category_derived_tags": tuple(sorted(derived)),
                "category_inherited_tags": tuple(sorted(inherited)),
                "category_hidden_tags": tuple(sorted(hidden)),
            }
            operations = []
            if type_conflict:
                operations = sample_types._operations(
                    sorted(visible), sample_types.LOOP if kind == LOOP else sample_types.ONE_SHOT, derived,
                )
                change["type_tags_to_remove"] = tuple(op.tag for op in operations if op.action == "remove")
                corrected = tag_evidence.interpret_manual_tags(
                    (visible - set(change["type_tags_to_remove"])) | {operations[-1].tag},
                )
                category_conflict = (len(corrected.alternatives) > 1 or
                                     tag_evidence.tag_disagreement(corrected, planned_types, kind == LOOP) == "type")
                if tag is None:
                    tag = operations[-1].tag
                    change["live_tag"] = tag
            if category_conflict and tag and planned_types:
                removals = tuple(
                    assigned for assigned in sorted(visible)
                    if (alternatives := tag_evidence.interpret_manual_tags([assigned]).alternatives)
                    and not planned_types.intersection(alternatives)
                )
                if removals:
                    change["category_tags_to_remove"] = removals
                    operations.extend(
                        sorter_engine.ableton_tags.TagOperation(
                            "remove", assigned, hide_if_missing=assigned in derived)
                        for assigned in removals
                    )
            if operations:
                if not any(op.action == "add" and op.tag == tag for op in operations):
                    operations.append(sorter_engine.ableton_tags.TagOperation("add", tag))
                change["tag_operations"] = operations
            if tag:
                for assigned in (
                    [op.tag for op in operations if op.action == "add"] if operations else [tag]
                ):
                    sorter_engine.ableton_tags.validate_tag_destination(destination, assigned)
                _prepare_move_tag_edit(source, change)
            planned.append(change)
            destinations.add(key)
            next_counters[original_key] = counter + 1
        except (OSError, ValueError, sqlite3.Error) as error:
            skipped.append({"source": source, "error": str(error)})
    return {"root": root, "items": planned, "skipped": skipped}


def _prepare_move_tag_edit(path, item):
    derived = sorter_engine.catalog_nonmanual_tags([path])
    inherited = sorter_engine.catalog_inherited_tags([path])
    if "category_derived_tags" in item and os.path.normcase(path) == os.path.normcase(item["source"]):
        if tuple(sorted(inherited[path])) != item["category_inherited_tags"]:
            raise ValueError("Live tags inherited from a folder changed after review. Preview again.")
        if tuple(sorted(derived[path])) != item["category_derived_tags"]:
            raise ValueError("Live catalog tags changed after review. Preview again.")
    return sorter_engine.ableton_tags.prepare_batch(
        [path], item.get("tag_operations") or [
            sorter_engine.ableton_tags.TagOperation("add", item["live_tag"])],
        derived_tags=derived, inherited_tags=inherited,
        expected_assignments={path: item["tags"]},
        expected_hidden=({path: item["category_hidden_tags"]}
                         if "category_hidden_tags" in item else None),
    )


def apply_suggested_moves(plan, *, cancel=None, progress=None, completed=None, _reconciler=None):
    """Move explicitly reviewed sounds, then add clear Live tags when possible."""
    reconciler = _reconciler if _reconciler is not None else sorter_engine._TransferReconciler()
    try:
        return _apply_suggested_moves(
            plan, reconciler, cancel=cancel, progress=progress, completed=completed,
        )
    finally:
        if _reconciler is None:
            reconciler.close()


def _apply_suggested_moves(plan, reconciler, *, cancel=None, progress=None, completed=None):
    root = plan["root"]
    result = {
        "moved": [], "failed": [], "tag_failed": [], "cancelled": False,
        "interrupted": False, "log_path": plan.get("log_path"),
    }
    for index, item in enumerate(plan["items"]):
        if cancel and cancel():
            result["cancelled"] = True
            break
        source, destination = item["source"], item["destination"]
        attempted = False
        if progress:
            progress(index, len(plan["items"]), os.path.basename(source))
        try:
            sorter_engine.ableton_tags.check_tag_edit_recovery(
                sorter_engine.tag_edit_recovery_directory()
            )
        except (OSError, ValueError) as error:
            result["failed"].append({
                "source": source, "destination": destination, "uncertain": False,
                "error": str(error),
            })
            result["interrupted"] = True
            break
        try:
            if (item.get("category_tags_to_remove")
                    and plan.get("category_tag_changes_approved") is not True):
                raise ValueError("Confirm the category tag changes in the move preview first.")
            if (item.get("type_tags_to_remove")
                    and plan.get("type_tag_changes_approved") is not True):
                raise ValueError("Confirm the Loop / One Shot tag replacement in the move preview first.")
            sorter_engine._check_unlinked_path(Path(source))
            sorter_engine._validate_destination(root, destination)
            if os.path.lexists(destination):
                raise ValueError("Destination is now occupied.")
            if "category_derived_tags" in item:
                _check_destination_metadata(destination)
            if sorter_engine._file_identity(source) != item["identity"]:
                raise ValueError("Sound changed after review.")
            tags = sorter_engine.ableton_tags.read_sample_assignments([source]).get(
                os.path.normcase(source), ()
            )
            if tuple(tags) != item["tags"]:
                raise ValueError("Live tags changed after review.")
            if "category_derived_tags" in item:
                inherited = sorter_engine.catalog_inherited_tags([source])[source]
                if tuple(sorted(inherited)) != item["category_inherited_tags"]:
                    raise ValueError("Live tags inherited from a folder changed after review. Preview again.")
                derived = sorter_engine.catalog_nonmanual_tags([source])[source]
                if tuple(sorted(derived)) != item["category_derived_tags"]:
                    raise ValueError("Live catalog tags changed after review. Preview again.")
                metadata = sorter_engine.ableton_tags.read_sample_metadata([source])[os.path.normcase(source)]
                if tuple(metadata["hidden_tags"]) != item["category_hidden_tags"]:
                    raise ValueError("Hidden Live tag decisions changed after review. Preview again.")
            previous = sorter_engine.get_indexed_asset(source, _connection=reconciler.connection)
            if previous is None:
                raise ValueError("Sound is no longer indexed.")
            if item["live_tag"] and ("category_derived_tags" in item or item.get("category_tags_to_remove")):
                _prepare_move_tag_edit(source, item)
            if item["live_tag"]:
                for tag in (
                    [op.tag for op in item["tag_operations"] if op.action == "add"]
                    if item.get("tag_operations") else [item["live_tag"]]
                ):
                    sorter_engine.ableton_tags.validate_tag_destination(destination, tag)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            sorter_engine._validate_destination(root, destination)
            if result["log_path"] is None:
                result["log_path"] = sorter_engine._new_move_log_path()
            record_id = sorter_engine._append_move_record(
                result["log_path"], source, destination, destination_identity=item["identity"],
                job_kind="organize", source_root=root, destination_root=root,
            )
            index_tags = [tag for tag in previous["tags"] if not tag.startswith("category:")]
            index_tags.append("category:" + item["label"])
            application = sorter_engine._transfer_application(
                plan.get("reason", "reviewed_sound_match"), previous["confidence"], index_tags,
                log_path=result["log_path"], record_id=record_id,
            )
            attempted = True
            sorter_engine.ableton_tags.transfer_sample(
                source, destination, application=application,
                reconcile=reconciler,
            )
        except (OSError, ValueError, sqlite3.Error) as error:
            uncertain = attempted and (not os.path.exists(source) or os.path.exists(destination))
            message = (
                f"Transfer may have completed; check History / Recovery before retrying: {error}"
                if uncertain else str(error)
            )
            result["failed"].append({
                "source": source, "destination": destination, "uncertain": uncertain, "error": message,
            })
            if uncertain:
                result["interrupted"] = True
                break
            continue
        result["moved"].append({"source": source, "destination": destination})
        if item["live_tag"]:
            saved = False
            try:
                edit = _prepare_move_tag_edit(destination, item)
                edit.commit(recovery_directory=sorter_engine.tag_edit_recovery_directory())
                saved = True
                sorter_engine.refresh_live_tag_cache([destination])
            except sorter_engine.ableton_tags.TagEditSavedError as error:
                result["tag_failed"].append({
                    "source": source, "destination": destination,
                    "error": f"Moved and tag saved, but tag recovery needs review: {error}",
                })
                result["interrupted"] = True
                break
            except (OSError, ValueError, sqlite3.Error) as error:
                message = (
                    "Moved and tag saved, but the index could not refresh; rescan the library"
                    if saved else "Moved, but the suggested Live tag was not saved"
                )
                result["tag_failed"].append({
                    "source": source, "destination": destination, "error": f"{message}: {error}",
                })
                result["interrupted"] = True
                break
        if completed:
            completed(source, destination)
    return result


def _review_kind(library_root, kind, cancel, threshold, *, planner, progress=None, review_only=False,
                 review_paths=(), selected_only=False):
    paths, matrix, identities = _fingerprints(library_root, kind, with_metadata=True)
    valid = []
    outdated = 0
    for index, path in enumerate(paths):
        if cancel is not None and cancel():
            raise Cancelled()
        key = os.path.normcase(os.path.abspath(path))
        if selected_only and key not in review_paths:
            continue
        if (review_only and not selected_only and key not in review_paths
                and not needs_category_review(path, library_root)):
            continue
        try:
            current = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            outdated += 1
            continue
        if stat.S_ISREG(current.st_mode) and (current.st_size, current.st_mtime_ns) == identities[path]:
            valid.append(index)
        else:
            outdated += 1
    if len(valid) != len(paths):
        paths = [paths[index] for index in valid]
        matrix = matrix[valid]
    labels = _labels(paths, library_root, kind)
    reference_labels, reference_matrix = planner.references[kind]
    summary = {
        "listened": len(paths), "examples": len(reference_labels), "folders": len(set(reference_labels)),
        "outdated": outdated, "items": [],
    }
    if progress:
        progress(kind, 0, len(paths))
    for start in range(0, len(paths), 256):
        if cancel is not None and cancel():
            raise Cancelled()
        stop = min(len(paths), start + 256)
        for row in range(start, stop):
            finding = planner.classify_vector(
                matrix[row], kind, exclude_path=paths[row], include_review_guess=review_only,
            )
            match, confidence = finding["label"], finding["similarity"]
            own = labels[row]
            if not review_only and (match is None or match == own):
                continue
            tentative = review_only and match is None
            if tentative:
                match = finding.get("review_suggested", finding["suggested"])
            if match is not None:
                current_folder = (loop_folder_label(paths[row], library_root) if kind == LOOP
                                  else folder_label(paths[row], library_root))
                if match == current_folder:
                    continue
            summary["items"].append({
                "path": paths[row], "label": own, "sounds_like": match,
                "confidence": confidence,
                "match_basis": ("Live-tagged examples"
                                if finding.get("evidence") == "live_tagged_examples" else "starter sounds"),
                "tentative": tentative,
                "guess_basis": finding.get("review_basis", "starter sounds") if tentative else None,
                "references_disagree": finding.get("evidence") == "references_disagree",
                "fingerprint_identity": identities[paths[row]],
                "live_tag": live_tag_for_folder(match) if match is not None and kind == ONE_SHOT else None,
            })
        if progress:
            progress(kind, stop, len(paths))
    return summary


SOUND_CHECK_MINIMUM = 5
SOUND_CHECK_AGREEMENT = 0.5


def fingerprint_status(library_root):
    """Where one-shot fingerprinting stands for the Rules tab's one-shot sound check: (state, listened, total).

    state is "unavailable" (this copy can't listen), "none" (nothing fingerprinted yet),
    "partial" or "complete"."""
    if runtime_problem():
        return "unavailable", 0, 0
    if not os.path.exists(database_path()):
        return "none", 0, len(indexed_one_shots(library_root))
    listened, total = listening_counts(library_root, ONE_SHOT)
    if not listened:
        return "none", 0, total
    return ("complete" if listened >= total else "partial"), listened, total


def sound_check(groups, library_root):
    """Compare saved fingerprints with the shared fixed and explicitly tagged categories."""
    import audio_categories

    def result(state, files, checked=0, agree=0, other=None):
        return {"state": state, "files": files, "checked": checked, "agree": agree, "other": other}
    sizes = {key: len(set(paths)) for key, (_target, paths) in groups.items()}
    off = {key: result("off", size) for key, size in sizes.items()}
    if not groups or runtime_problem() or not os.path.exists(database_path()):
        return off
    paths, matrix, identities = _fingerprints(library_root, with_metadata=True)
    if not paths:
        return off
    position = {os.path.normcase(os.path.abspath(path)): index for index, path in enumerate(paths)}
    rows = {
        key: sorted({
            position[found] for found in (os.path.normcase(os.path.abspath(path)) for path in files)
            if found in position
        })
        for key, (_target, files) in groups.items()
    }
    planner = audio_categories.CategoryPlanner(library_root)
    results = {}
    try:
        for key, (target, _files) in groups.items():
            votes = Counter()
            for index in rows[key]:
                path = paths[index]
                try:
                    sorter_engine._check_unlinked_path(Path(path))
                    info = os.stat(path)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                if (info.st_size, info.st_mtime_ns) != identities[path]:
                    continue
                label = planner.classify_vector(
                    matrix[index], ONE_SHOT, exclude_path=path,
                )["label"]
                if label is not None:
                    votes[label] += 1
            checked = sum(votes.values())
            agree = sum(count for label, count in votes.items() if label.casefold() == target.casefold())
            others = [(count, label) for label, count in votes.items() if label.casefold() != target.casefold()]
            results[key] = result("ok", sizes[key], checked, agree, max(others)[1] if others else None)
        planner.validate_references()
    finally:
        planner.close()
    return results


def sounds_disagree(check):
    """True when enough fingerprinted sounds were compared and most sound like another folder."""
    if not isinstance(check, dict) or check.get("state") != "ok":
        return False
    checked = check.get("checked") or 0
    return checked >= SOUND_CHECK_MINIMUM and (check.get("agree") or 0) / checked < SOUND_CHECK_AGREEMENT



def plan_targets(records, library_root):
    """Planned moves grouped by the standard one-shot folder they would land in: {folder: (folder, sources)}."""
    groups = {}
    for record in records:
        destination = record.get("destination_path") or os.path.join(
            record.get("destination", ""), record.get("filename", ""))
        folder = folder_label(destination, library_root)
        if folder:
            groups.setdefault(folder, (folder, []))[1].append(record["source"])
    return groups


def plan_misfits(records, library_root):
    """Planned one-shot folders whose incoming sounds mostly sound like another folder.

    Returns [{"folder", "checked", "agree", "other"}], largest first. Review-only: a plan is never changed."""
    checks = sound_check(plan_targets(records, library_root), library_root)
    found = [
        {"folder": folder, "checked": check["checked"], "agree": check["agree"], "other": check["other"]}
        for folder, check in checks.items() if sounds_disagree(check)
    ]
    return sorted(found, key=lambda item: (-item["checked"], item["folder"].casefold()))

# Measured on a 44k one-shot library: about 91% of pairs at 0.92+ share a type folder, 76% at 0.85+.
ALIKE_THRESHOLD = 0.92
FAVORITE_ALIKE_THRESHOLD = 0.85
CLUTTER_ALIKE_THRESHOLD = 0.9
ALIKE_PER_SOUND = 10


def fingerprints_exist():
    """Cheap check that this copy can listen and has made fingerprints (none are loaded)."""
    return runtime_problem() is None and os.path.exists(database_path())


def _fingerprint_rows(paths, fingerprinted):
    position = {os.path.normcase(os.path.abspath(path)): index for index, path in enumerate(fingerprinted)}
    return sorted({
        position[key] for key in (os.path.normcase(os.path.abspath(path)) for path in paths)
        if key in position
    })


def alike_many(seeds, library_root, *, threshold=ALIKE_THRESHOLD, per_sound=ALIKE_PER_SOUND, cancel=None):
    """Fingerprinted sounds of the same kind (one-shot or loop) that sound like any seed: {path: (seed, similarity)}.

    Each seed contributes its closest `per_sound` matches at or above `threshold`; a match keeps
    the seed it sounds most like. Seeds without fingerprints are skipped and seeds are never
    returned. Returns {} when fingerprints aren't available. Advice only.
    """
    if not seeds or not fingerprints_exist():
        return {}
    found = {}
    for kind in KINDS:
        chosen = [seed for seed in seeds if sound_kind(seed, library_root) == kind]
        if chosen:
            found.update(_alike_kind(chosen, library_root, kind, threshold, per_sound, cancel))
    return found


def _alike_kind(seeds, library_root, kind, threshold, per_sound, cancel):
    try:
        import numpy as np
        paths, matrix = _fingerprints(library_root, kind)
    except (ImportError, OSError, sqlite3.Error):
        return {}
    rows = _fingerprint_rows(seeds, paths)
    if not rows or len(paths) <= len(rows):
        return {}
    count = min(per_sound, len(paths) - len(rows))
    found = {}
    for start in range(0, len(rows), 256):
        if cancel is not None and cancel():
            raise Cancelled()
        chunk = rows[start:start + 256]
        similarities = matrix[np.array(chunk)] @ matrix.T
        similarities[:, rows] = -2.0
        nearest = np.argpartition(-similarities, count - 1, axis=1)[:, :count]
        for offset, seed in enumerate(chunk):
            for index in nearest[offset]:
                score = float(similarities[offset, index])
                if score >= threshold and score > found.get(paths[index], (None, -2.0))[1]:
                    found[paths[index]] = (paths[seed], score)
    return found


# On a 90k-sound library about 1 in 5 kicks has a twin at 0.98+, and 1 in 20 at 0.99+.
NEAR_IDENTICAL = 0.98


def review_sound_groups(paths, library_root, *, cancel=None, progress=None, include_scores=False):
    """Bounded neighbours matched directly to an anchor; optionally return their scores."""
    if len(paths) < 2 or not fingerprints_exist():
        return []
    import numpy as np

    wanted = {os.path.normcase(os.path.abspath(path)) for path in paths}
    groups = []
    projections = np.random.default_rng(413).normal(size=(DIMENSIONS, 4)).astype(np.float32)
    for kind in KINDS:
        stored, matrix, identities = _fingerprints(library_root, kind, with_metadata=True)
        valid = []
        for index, path in enumerate(stored):
            if cancel and cancel():
                raise Cancelled()
            if os.path.normcase(os.path.abspath(path)) not in wanted:
                continue
            try:
                sorter_engine._check_unlinked_path(Path(path))
                info = os.stat(path)
            except (FileNotFoundError, NotADirectoryError):
                continue
            if stat.S_ISREG(info.st_mode) and (info.st_size, info.st_mtime_ns) == identities[path]:
                valid.append(index)
        if len(valid) < 2:
            continue
        chosen = [stored[index] for index in valid]
        vectors = matrix[valid]
        if not np.isfinite(vectors).all():
            raise ValueError("Saved fingerprints are damaged. Fingerprint sounds again before reviewing groups.")
        projected = vectors @ projections
        order = np.argsort(projected, axis=0, kind="stable")
        positions = np.argsort(order, axis=0)
        assigned = np.zeros(len(chosen), dtype=bool)
        for anchor in range(len(chosen)):
            if cancel and cancel():
                raise Cancelled()
            if progress and anchor % 250 == 0:
                progress(kind, anchor, len(chosen))
            if assigned[anchor]:
                continue
            candidates = set()
            for axis in range(4):
                position = int(positions[anchor, axis])
                candidates.update(order[max(0, position - 16):position + 17, axis].tolist())
            nearby = np.array(sorted(index for index in candidates
                                     if index != anchor and not assigned[index]), dtype=np.intp)
            if not len(nearby):
                continue
            scores = vectors[nearby] @ vectors[anchor]
            members = nearby[scores >= NEAR_IDENTICAL]
            if not len(members):
                continue
            assigned[anchor] = True
            assigned[members] = True
            paths_in_group = [chosen[anchor], *(chosen[int(index)] for index in members)]
            if include_scores:
                groups.append({
                    "paths": paths_in_group,
                    "scores": [None, *(min(1.0, float(score)) for score in scores[scores >= NEAR_IDENTICAL])],
                })
            else:
                groups.append(paths_in_group)
        if progress:
            progress(kind, len(chosen), len(chosen))
    return groups


def near_identical_groups(paths, library_root, *, threshold=NEAR_IDENTICAL, cancel=None):
    """Groups of 2+ fingerprinted sounds among `paths` that sound almost the same, in `paths` order.

    Each group forms around its first sound, so a chain of slightly different sounds isn't merged,
    and one-shots are never grouped with loops. The first path of each group comes first in
    `paths`; callers order `paths` by which sound they'd keep. Advice only.
    """
    if len(paths) < 2 or not fingerprints_exist():
        return []
    import numpy as np

    groups = []
    for kind in KINDS:
        fingerprinted, matrix = _fingerprints(library_root, kind)
        if not fingerprinted:
            continue
        position = {os.path.normcase(os.path.abspath(path)): index for index, path in enumerate(fingerprinted)}
        chosen, rows, seen = [], [], set()
        for path in paths:
            key = os.path.normcase(os.path.abspath(path))
            if key in position and key not in seen and sound_kind(path, library_root) == kind:
                seen.add(key)
                chosen.append(path)
                rows.append(position[key])
        if len(rows) < 2:
            continue
        vectors = matrix[np.array(rows)]
        owner = np.full(len(rows), -1)
        for start in range(0, len(rows), 256):
            if cancel is not None and cancel():
                raise Cancelled()
            block = vectors[start:start + 256] @ vectors.T
            for offset in range(block.shape[0]):
                leader = start + offset
                if owner[leader] >= 0:
                    continue
                owner[leader] = leader
                members = np.nonzero((block[offset] >= threshold) & (owner < 0))[0]
                if members.size:
                    owner[members] = leader
                    groups.append([chosen[leader], *(chosen[index] for index in members)])
    return groups


def sounds_like(paths, library_root):
    """What a group of sounds sounds like, judged by the rest of the library.

    Returns {"label", "count", "checked"} when at least half of the whole group (not just its
    fingerprinted sounds) confidently sounds like one standard folder, else None. The group is
    left out of the examples so it can't agree with itself.
    """
    if not paths or not fingerprints_exist():
        return None
    try:
        import numpy as np
        fingerprinted, matrix = _fingerprints(library_root)
    except (ImportError, OSError, sqlite3.Error):
        return None
    rows = _fingerprint_rows(paths, fingerprinted)
    if not rows:
        return None
    excluded = set(rows)
    labels = _labels(fingerprinted, library_root)
    reference = _reference([None if index in excluded else label for index, label in enumerate(labels)])
    if len({labels[index] for index in reference}) < 3:
        return None
    reference_labels = [labels[index] for index in reference]
    votes = Counter()
    for start in range(0, len(rows), 256):
        chunk = np.array(rows[start:start + 256])
        for label, confidence in _votes(matrix[chunk] @ matrix[reference].T, reference_labels):
            if label is not None and confidence >= CONFIDENT:
                votes[label] += 1
    if not votes:
        return None
    label, count = max(votes.items(), key=lambda item: (item[1], item[0]))
    if count * 2 < len({os.path.normcase(os.path.abspath(path)) for path in paths}):
        return None
    return {"label": label, "count": count, "checked": len(rows)}


def similar(path, library_root, *, limit=50, listener_factory=None):
    """Listened sounds of the same kind (one-shots or loops) that sound most like this sound, best first."""
    import numpy as np

    paths, matrix = _fingerprints(library_root, sound_kind(path, library_root))
    if not paths:
        return []
    try:
        vector = matrix[paths.index(path)]
    except ValueError:
        vector = (listener_factory or Listener)().fingerprint(path)
    scores = matrix @ vector
    order = np.argsort(-scores)
    results = []
    for index in order:
        if paths[index] == path:
            continue
        results.append({"path": paths[index], "similarity": float(scores[index])})
        if len(results) >= limit:
            break
    return results
