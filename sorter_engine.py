# sorter_engine.py - Piece 1: Core Configuration Matrices & Global State Setup
import os
import ntpath
import sys
import array
import gzip
import json
import re
import zlib
import hashlib
import stat
import shutil
import subprocess
import threading
import tempfile
import uuid
import time
import copy
import math
import bisect
import contextlib
import itertools
from functools import lru_cache, wraps
import sqlite3
import datetime
import wave
import zipfile
import xml.etree.ElementTree as ET
from xml.parsers import expat
from collections import Counter, deque
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from typing import Optional, Union
import ableton_tags
import tag_evidence
import live_racks
import serum_presets
import library_jobs
import library_state
import performance_log
import housekeeping
import archive_import
import clutter_priorities
from job_progress import JobOutcome, JobProgress, JobResult

# Core Shared Platform State Configuration Mapping
def _runtime_file(name):
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        directory = os.path.expanduser("~/Library/Application Support/AbletonLibraryManager")
        return os.path.join(directory, name)
    return os.path.join(library_state.user_data_directory(
        system=sys.platform, home=os.path.expanduser("~"), environment=os.environ,
    ), name)


CONFIG_FILE = _runtime_file("library_config.json")
ASSET_INDEX_FILE = _runtime_file("library_assets.db")
ACTIVE_LIBRARY_PATH = library_state.default_user_library()
BLOAT_COLD_STORAGE_PATH = ""
STATE_MIGRATION_WARNINGS = []
_STATE_MIGRATION_DONE = False
_DEFAULT_CONFIG_FILE = CONFIG_FILE
_DEFAULT_ASSET_INDEX_FILE = ASSET_INDEX_FILE
TAG_HOLD_STAT = "Left in place: Live tags disagree"
DEMO_STAT = "Demo tracks"
DEMO_FOLDER = ("Samples", "Demo Tracks")
AUDIO_EXTS = {
    ".wav", ".aif", ".aiff", ".aifc", ".flac", ".mp3", ".ogg", ".oga", ".m4a",
    ".aac", ".wma", ".opus", ".caf", ".au", ".snd"
}
_SOUNDFILE_FORMAT_BY_EXTENSION = {
    ".aifc": "AIFF",
    ".flac": "FLAC",
    ".mp3": "MP3",
    ".ogg": "OGG",
    ".oga": "OGG",
    ".opus": "OGG",
    ".caf": "CAF",
    ".au": "AU",
    ".snd": "AU",
}
SUPPORTED_PRESET_EXTS = {
    ".fxp", ".fxb", ".serumpreset", ".vital", ".adg", ".adv", ".alc",
    ".amxd", ".nki", ".nkm", ".nksf", ".aupreset", ".h2p", ".h2p2",
}
INDEXABLE_SOUND_EXTS = AUDIO_EXTS | {".mid", ".midi"}
INDEXABLE_SOUND_SUFFIXES = tuple(sorted(INDEXABLE_SOUND_EXTS))


def _sound_suffix_filter():
    # Comparing fixed-length endings is ~5x faster than one leading-wildcard LIKE per suffix.
    groups = {}
    for suffix in INDEXABLE_SOUND_SUFFIXES:
        groups.setdefault(len(suffix), []).append(suffix)
    sql = " OR ".join(
        f"LOWER(SUBSTR(a.path, -{length})) IN ({', '.join('?' for _suffix in suffixes)})"
        for length, suffixes in sorted(groups.items())
    )
    return sql, tuple(suffix for _length, suffixes in sorted(groups.items()) for suffix in suffixes)


_SOUND_SUFFIX_SQL, _SOUND_SUFFIX_PARAMS = _sound_suffix_filter()

# Global lookup lists initialized as empty targets for GUI thread mapping hooks
BPM_RANGES = []
DRUM_KEYWORDS = {}
SYNTH_EXTS = {}
NATIVE_EXTS = {}
IGNORED_DIRECTORIES = ["Ableton Folder Info", "Backup", "Crash Recovery", "Factory Packages"]
RULE_METADATA = {}
SMART_LEARNING_ENABLED = True
MIN_RULE_EVIDENCE = 20
LEARNING_COUNTS = {}
LEARNED_RULE_CANDIDATES = []
LOOP_LEVELS = ("role", "bpm", "key")
LOOP_LAYOUT = ["role"]
REVIEW_FOLDER = "Needs review"
ONE_SHOT_REVIEW_FOLDERS = frozenset({REVIEW_FOLDER.casefold(), "other one-shots"})
LOOP_ROLE_CATEGORIES = (
    "Drums & Percussion", "Bass & Low End", "Melodic & Harmonic",
    "Vocals", "FX, Texture & Ambience", "Kits, Stems & Phrases", REVIEW_FOLDER,
)
LOOP_ROLE_HINTS = {}
LOOP_ROLE_CANDIDATES = []
_ASSET_SCHEMA_READY = set()
_ASSET_SCHEMA_LOCK = threading.Lock()
_CONFIG_LOCK = threading.RLock()
_UNSPECIFIED_CONFIG = object()
CONFIG_LOAD_ERROR = None
XO_CONFIG_LOAD_ERROR = None


def serialized_config(function):
    @wraps(function)
    def synchronized(*args, **kwargs):
        with _CONFIG_LOCK:
            return function(*args, **kwargs)
    return synchronized

NESTING_GUARD_FOLDERS = {
    "samples", "one-shots", "loops", "percussion", "midi",
    "serum presets", "live instrument racks", "max for live devices",
}

def _default_learning_state():
    return {
        "SMART_LEARNING_ENABLED": True,
        "LEARNING_COUNTS": {},
        "LEARNED_RULE_CANDIDATES": [],
        "RULE_METADATA": {}
    }

def _default_config():
    return {
        "ACTIVE_LIBRARY_PATH": library_state.default_user_library(),
        "BLOAT_COLD_STORAGE_PATH": "",
        "BPM_RANGES": [[0, 99, "99 BPM and Below"], [100, 114, "100-114 BPM"],
                       [115, 129, "115-129 BPM"], [130, 149, "130-149 BPM"],
                       [150, 174, "150-174 BPM"], [175, 999, "175 BPM and Above"]],
        "DRUM_KEYWORDS": {
            "(?:^|[^a-zA-Z0-9])kick(?:s)?(?:$|[^a-zA-Z0-9])": "Kicks",
            "(?:^|[^a-zA-Z0-9])snare(?:s)?(?:$|[^a-zA-Z0-9])": "Snares",
            "(?:^|[^a-zA-Z0-9])(?:hi)?hat(?:s)?(?:$|[^a-zA-Z0-9])": "Hi-Hats",
            "(?:^|[^a-zA-Z0-9])open\\s*hat(?:$|[^a-zA-Z0-9])": "Hi-Hats",
            "(?:^|[^a-zA-Z0-9])closed\\s*hat(?:$|[^a-zA-Z0-9])": "Hi-Hats",
            "(?:^|[^a-zA-Z0-9])clap(?:s)?(?:$|[^a-zA-Z0-9])": "Claps",
            "(?:^|[^a-zA-Z0-9])rim(?:shot)?(?:$|[^a-zA-Z0-9])": "Snares",
            "(?:^|[^a-zA-Z0-9])tom(?:s)?(?:$|[^a-zA-Z0-9])": "Toms",
            "(?:^|[^a-zA-Z0-9])shaker(?:s)?(?:$|[^a-zA-Z0-9])": "Percussion/Shakers",
            "(?:^|[^a-zA-Z0-9])perc(?:ussion)?(?:$|[^a-zA-Z0-9])": "Percussion",
            "(?:^|[^a-zA-Z0-9])cym(?:bal)?(?:s)?(?:$|[^a-zA-Z0-9])": "Cymbals & Crashes",
            "(?:^|[^a-zA-Z0-9])808(?:s)?(?:$|[^a-zA-Z0-9])": "808 Sub Bass"
        },
        "SYNTH_EXTS": {".fxp": serum_presets.USER_FOLDER, ".fxb": "Serum Banks",
                       ".serumpreset": serum_presets.USER_FOLDER},
        "NATIVE_EXTS": {".adg": "Live Instrument Racks", ".amxd": "Max For Live Devices"},
        "IGNORED_DIRECTORIES": ["eastwest", "kontakt library", "spectrasonics", "steam",
                               "vstplugins", "common files"],
        "LOOP_LAYOUT": ["role"],
        "LOOP_ROLE_HINTS": {},
        "LOOP_ROLE_CANDIDATES": [],
        **_default_learning_state()
    }

def _validate_route_folder(folder):
    if not isinstance(folder, str) or not folder.strip():
        raise ValueError("Routing destination must be a non-empty relative folder.")
    parts = re.split(r"[/\\]", folder)
    if (ntpath.splitdrive(folder)[0] or folder.startswith(("/", "\\"))
            or any(part in (".", "..") or not part.strip()
                   or part.rstrip(" .") != part for part in parts)
            or any(character in folder for character in ('\x00', ':'))):
        raise ValueError(f"Routing destination must stay inside the selected library: {folder!r}")


def _resolved_route_path(path):
    resolved = os.path.realpath(path)
    if os.name == "nt":
        if resolved.startswith("\\\\?\\UNC\\"):
            resolved = "\\\\" + resolved[8:]
        elif resolved.startswith("\\\\?\\") and re.match(r"[a-zA-Z]:\\", resolved[4:]):
            resolved = resolved[4:]
    return os.path.normcase(resolved)


def _extended_windows_path(path):
    path = os.path.normpath(os.fspath(path))
    if os.name != "nt":
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def _same_filesystem_path(first, second):
    return (
        _resolved_route_path(os.path.abspath(first))
        == _resolved_route_path(os.path.abspath(second))
    )


class _WindowsExtendedPathRequired(Exception):
    pass


def _needs_windows_extended_path(error):
    if os.name != "nt" or getattr(error, "winerror", None) != 3 or not error.filename:
        return False
    _drive, tail = ntpath.splitdrive(os.fspath(error.filename))
    return any(
        part.rstrip(" .") != part
        for part in tail.replace("/", "\\").split("\\")
        if part
    )


def _numbered_filename(filename, counter):
    base, extension = os.path.splitext(filename)
    if not counter:
        return filename
    suffix = "duplicate_name" if counter == 1 else f"duplicate_name_{counter}"
    return f"{base} ({suffix}){extension}"


def _validate_destination(library_root, destination):
    destination = destination.replace("\\", os.sep).replace("/", os.sep)
    root = os.path.abspath(library_root)
    target = os.path.abspath(destination)
    try:
        lexical_inside = os.path.normcase(os.path.commonpath((root, target))) == os.path.normcase(root)
        resolved_root = _resolved_route_path(root)
        resolved_target = _resolved_route_path(target)
        resolved_inside = os.path.normcase(
            os.path.commonpath((resolved_root, resolved_target))
        ) == os.path.normcase(resolved_root)
    except ValueError:
        lexical_inside = resolved_inside = False
    if not lexical_inside or not resolved_inside:
        raise ValueError(f"Routing destination escapes the selected library: {destination}")
    path = Path(target)
    while os.path.normcase(str(path)) != os.path.normcase(root):
        junction = (
            os.name == "nt" and os.path.lexists(path)
            and path.lstat().st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
        )
        if path.is_symlink() or junction:
            raise ValueError(f"Linked routing destination is not supported: {path}")
        if path != Path(target) and os.path.lexists(path) and not path.is_dir():
            raise ValueError(f"A file blocks the destination folder: {path}")
        path = path.parent
    return os.path.normpath(destination)


def _validate_config(data):
    if not isinstance(data, dict):
        raise ValueError("Configuration must contain a JSON object.")
    bpm_ranges = data.get("BPM_RANGES", [])
    if not isinstance(bpm_ranges, list) or any(
        not isinstance(item, (list, tuple)) or len(item) != 3 or
        not isinstance(item[0], (int, float)) or not isinstance(item[1], (int, float)) or
        not isinstance(item[2], str)
        for item in bpm_ranges
    ):
        raise ValueError("BPM_RANGES must contain [minimum, maximum, label] entries.")
    for key in ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS"):
        if not isinstance(data.get(key, {}), dict):
            raise ValueError(f"{key} must be an object.")
        for folder in data.get(key, {}).values():
            _validate_route_folder(folder)
    if not isinstance(data.get("IGNORED_DIRECTORIES", []), list):
        raise ValueError("IGNORED_DIRECTORIES must be a list.")
    if any(not isinstance(value, str) or not value.strip()
           for value in data.get("IGNORED_DIRECTORIES", [])):
        raise ValueError("IGNORED_DIRECTORIES must contain nonempty folder names.")
    loop_role_hints = data.get("LOOP_ROLE_HINTS", {})
    if not isinstance(loop_role_hints, dict) or any(
        not isinstance(token, str) or not token.strip()
        or not isinstance(category, str) or category not in LOOP_ROLE_CATEGORIES[:-1]
        for token, category in loop_role_hints.items()
    ):
        raise ValueError("LOOP_ROLE_HINTS must map nonempty words to supported loop categories.")
    loop_role_candidates = data.get("LOOP_ROLE_CANDIDATES", [])
    if not isinstance(loop_role_candidates, list) or any(
        not isinstance(candidate, dict)
        or not isinstance(candidate.get("token"), str) or not candidate["token"].strip()
        or candidate.get("target") not in LOOP_ROLE_CATEGORIES[:-1]
        or candidate.get("status", "pending") not in {"pending", "approved", "rejected", "stale", "removed"}
        or not isinstance(candidate.get("library_root"), str)
        or not os.path.isabs(candidate["library_root"])
        or not isinstance(candidate.get("count"), int) or isinstance(candidate.get("count"), bool)
        or candidate["count"] < 1
        or not isinstance(candidate.get("evidence_total"), int)
        or isinstance(candidate.get("evidence_total"), bool)
        or candidate["evidence_total"] < candidate["count"]
        or not isinstance(candidate.get("examples"), list)
        or any(not isinstance(example, str) for example in candidate["examples"])
        or not isinstance(candidate.get("min_files"), int)
        or isinstance(candidate.get("min_files"), bool)
        or candidate["min_files"] < 1
        or not isinstance(candidate.get("min_share"), (int, float))
        or isinstance(candidate.get("min_share"), bool)
        or not 0 < candidate["min_share"] <= 1
        for candidate in loop_role_candidates
    ):
        raise ValueError("LOOP_ROLE_CANDIDATES must contain valid, scoped loop suggestions.")
    if not isinstance(data.get("LEARNING_COUNTS", {}), dict):
        raise ValueError("LEARNING_COUNTS must be an object.")
    if not isinstance(data.get("LEARNED_RULE_CANDIDATES", []), list):
        raise ValueError("LEARNED_RULE_CANDIDATES must be a list.")
    custom_types = data.get("XO_CUSTOM_TYPES", {})
    if not isinstance(custom_types, dict) or any(
        not isinstance(name, str) or not isinstance(words, list)
        or any(not isinstance(word, str) for word in words)
        for name, words in custom_types.items()
    ):
        raise ValueError("XO_CUSTOM_TYPES must map folder names to lists of keywords.")
    rule_metadata = data.get("RULE_METADATA", {})
    if not isinstance(rule_metadata, dict):
        raise ValueError("RULE_METADATA must be an object.")
    for pattern, metadata in rule_metadata.items():
        if not isinstance(pattern, str) or not isinstance(metadata, dict):
            raise ValueError("RULE_METADATA entries must map rule patterns to objects.")
        if "audio_override" in metadata and type(metadata["audio_override"]) is not bool:
            raise ValueError("RULE_METADATA audio_override must be true or false.")
        exclusions = metadata.get("exclude", [])
        if not isinstance(exclusions, list) or any(
            not isinstance(exclusion, str) or not exclusion for exclusion in exclusions
        ):
            raise ValueError(f"RULE_METADATA exclusions for {pattern!r} must be non-empty regex strings.")
        for exclusion in exclusions:
            try:
                re.compile(exclusion)
            except re.error as error:
                raise ValueError(
                    f"Invalid RULE_METADATA exclusion regex for {pattern!r}: {error}"
                ) from error
    active_library = data.get("ACTIVE_LIBRARY_PATH", library_state.default_user_library())
    if not isinstance(active_library, str) or not active_library.strip():
        raise ValueError("ACTIVE_LIBRARY_PATH must be a non-empty path.")
    cold_storage_path = data.get("BLOAT_COLD_STORAGE_PATH", "")
    if not isinstance(cold_storage_path, str):
        raise ValueError("The saved archive folder must be a folder path.")
    layout = data.get("LOOP_LAYOUT", ["role"])
    if (not isinstance(layout, list) or len(set(layout)) != len(layout)
            or any(level not in LOOP_LEVELS for level in layout)):
        raise ValueError("LOOP_LAYOUT must list each of 'role', 'bpm' and 'key' at most once.")
    clutter_priorities.validate(data.get(clutter_priorities.CONFIG_KEY, {}))
    return data


def _validate_config_with_xo_fallback(data):
    """Keep non-XO profile settings available without trusting malformed XO folders."""
    global XO_CONFIG_LOAD_ERROR
    try:
        return _validate_config(data)
    except ValueError as error:
        if not isinstance(data, dict) or "XO_CUSTOM_TYPES" not in str(error):
            raise
        safe_data = dict(data)
        safe_data.pop("XO_CUSTOM_TYPES", None)
        validated = _validate_config(safe_data)
        XO_CONFIG_LOAD_ERROR = f"XO folder configuration is invalid: {error}"
        return validated


@serialized_config
def load_external_config():
    """Reads configuration matrices directly from disk to keep UI settings synced."""
    global BPM_RANGES, DRUM_KEYWORDS, SYNTH_EXTS, NATIVE_EXTS, IGNORED_DIRECTORIES
    global RULE_METADATA
    global SMART_LEARNING_ENABLED, LEARNING_COUNTS, LEARNED_RULE_CANDIDATES, LOOP_LAYOUT
    global LOOP_ROLE_HINTS, LOOP_ROLE_CANDIDATES
    global ACTIVE_LIBRARY_PATH, CONFIG_LOAD_ERROR
    if not os.path.exists(CONFIG_FILE):
        _write_config(_default_config(), create_backup=False)
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            user_rules = _validate_config_with_xo_fallback(json.load(f))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        backup_path = f"{CONFIG_FILE}.bak"
        try:
            with open(backup_path, 'r', encoding='utf-8') as f:
                user_rules = _validate_config_with_xo_fallback(json.load(f))
            os.replace(backup_path, CONFIG_FILE)
        except (OSError, json.JSONDecodeError, ValueError) as backup_error:
            CONFIG_LOAD_ERROR = (
                f"Configuration is invalid ({error}) and no valid backup was found "
                f"({backup_error})."
            )
            raise ValueError(CONFIG_LOAD_ERROR) from error
    upgraded_serum_rules = False
    for extension in serum_presets.PRESET_EXTENSIONS:
        if user_rules.get("SYNTH_EXTS", {}).get(extension) in (
            "Serum Presets", "Serum Presets/Serum 2 Presets/Presets/User",
        ):
            user_rules["SYNTH_EXTS"][extension] = serum_presets.USER_FOLDER
            upgraded_serum_rules = True
    active_library = user_rules.get("ACTIVE_LIBRARY_PATH", library_state.default_user_library())
    if not os.path.isabs(active_library):
        active_library = os.path.abspath(active_library)
    if user_rules.get("ACTIVE_LIBRARY_PATH") != active_library:
        user_rules["ACTIVE_LIBRARY_PATH"] = active_library
    if upgraded_serum_rules:
        _write_config(user_rules)
    CONFIG_LOAD_ERROR = None
    return _apply_config_values(user_rules)


def _apply_config_values(user_rules):
    global BPM_RANGES, DRUM_KEYWORDS, SYNTH_EXTS, NATIVE_EXTS, IGNORED_DIRECTORIES
    global RULE_METADATA, SMART_LEARNING_ENABLED, LEARNING_COUNTS
    global LEARNED_RULE_CANDIDATES, LOOP_LAYOUT, ACTIVE_LIBRARY_PATH
    global BLOAT_COLD_STORAGE_PATH
    global LOOP_ROLE_HINTS, LOOP_ROLE_CANDIDATES
    BPM_RANGES = [tuple(x) for x in user_rules.get("BPM_RANGES", [])]
    DRUM_KEYWORDS = user_rules.get("DRUM_KEYWORDS", {})
    SYNTH_EXTS = user_rules.get("SYNTH_EXTS", {})
    NATIVE_EXTS = user_rules.get("NATIVE_EXTS", {})
    IGNORED_DIRECTORIES = user_rules.get("IGNORED_DIRECTORIES", [])
    SMART_LEARNING_ENABLED = bool(user_rules.get("SMART_LEARNING_ENABLED", True))
    LEARNING_COUNTS = user_rules.get("LEARNING_COUNTS", {})
    LEARNED_RULE_CANDIDATES = user_rules.get("LEARNED_RULE_CANDIDATES", [])
    RULE_METADATA = user_rules.get("RULE_METADATA", {})
    LOOP_LAYOUT = list(user_rules.get("LOOP_LAYOUT", ["role"]))
    LOOP_ROLE_HINTS = dict(user_rules.get("LOOP_ROLE_HINTS", {}))
    LOOP_ROLE_CANDIDATES = user_rules.get("LOOP_ROLE_CANDIDATES", [])
    active_library = user_rules.get("ACTIVE_LIBRARY_PATH", library_state.default_user_library())
    ACTIVE_LIBRARY_PATH = os.path.abspath(os.path.normpath(active_library))
    BLOAT_COLD_STORAGE_PATH = os.path.abspath(os.path.normpath(
        user_rules.get("BLOAT_COLD_STORAGE_PATH", "")
    )) if user_rules.get("BLOAT_COLD_STORAGE_PATH") else ""
    for index, pattern in enumerate(DRUM_KEYWORDS):
        RULE_METADATA.setdefault(pattern, {
            "priority": len(DRUM_KEYWORDS) - index,
            "enabled": True,
            "exclude": []
        })
    return user_rules


_apply_config_values(_default_config())
_BUILTIN_AUDIO_KEYWORDS = dict(DRUM_KEYWORDS)


def initialize_runtime_storage():
    """Migrate the current working/profile state before the app loads persisted settings."""
    global _STATE_MIGRATION_DONE, STATE_MIGRATION_WARNINGS
    if _STATE_MIGRATION_DONE:
        return list(STATE_MIGRATION_WARNINGS)
    if CONFIG_FILE != _DEFAULT_CONFIG_FILE or ASSET_INDEX_FILE != _DEFAULT_ASSET_INDEX_FILE:
        return []
    root = library_state.user_data_directory(
        system=sys.platform, home=os.path.expanduser("~"), environment=os.environ,
    )
    executable = sys.executable if getattr(sys, "frozen", False) else None
    roots = library_state.legacy_state_directories(
        executable=executable, source=__file__,
    )
    warnings = library_state.migrate_legacy_state(roots, root)
    STATE_MIGRATION_WARNINGS = list(warnings)
    _STATE_MIGRATION_DONE = True
    return list(warnings)


@serialized_config
def set_active_library_path(path):
    """Persist the app-wide User Library selection before publishing it in memory."""
    global ACTIVE_LIBRARY_PATH
    path = os.path.abspath(os.path.normpath(os.fspath(path)))
    if not os.path.isdir(path):
        raise ValueError(f"Choose an existing User Library folder: {path}")
    with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
        data = _validate_config(json.load(handle))
    data["ACTIVE_LIBRARY_PATH"] = path
    _write_config(data)
    ACTIVE_LIBRARY_PATH = path
    return path


@serialized_config
def set_bloat_cold_storage_path(path):
    """Remember the last folder chosen for Bloat cold storage."""
    global BLOAT_COLD_STORAGE_PATH
    path = os.path.abspath(os.path.normpath(os.fspath(path)))
    if not os.path.isdir(path):
        raise ValueError(f"Choose an existing archive folder: {path}")
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            data = _validate_config(json.load(handle))
    else:
        data = _default_config()
    data["BLOAT_COLD_STORAGE_PATH"] = path
    _write_config(data, create_backup=False)
    BLOAT_COLD_STORAGE_PATH = path
    return path

@serialized_config
def load_clutter_review_priorities():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("The saved profile must contain a JSON object.")
    return clutter_priorities.validate(data.get(clutter_priorities.CONFIG_KEY, {}))


@serialized_config
def save_clutter_review_priorities(settings, *, expected):
    settings = clutter_priorities.validate(settings)
    try:
        with open(CONFIG_FILE, "rb") as handle:
            original = handle.read()
    except FileNotFoundError:
        original = None
    data = json.loads(original) if original is not None else _default_config()
    _validate_config(data)
    if clutter_priorities.validate(data.get(clutter_priorities.CONFIG_KEY, {})) != expected:
        raise ValueError("Review priorities changed elsewhere. Cancel and reopen priorities to load them.")
    data[clutter_priorities.CONFIG_KEY] = settings
    _write_config(data, expected_content=original)
    return settings


@serialized_config
def _write_config(data, create_backup=True, *, expected_content=_UNSPECIFIED_CONFIG):
    """Writes configuration through a temporary file so interrupted writes do not corrupt it."""
    _validate_config(data)
    directory = os.path.dirname(os.path.abspath(CONFIG_FILE))
    os.makedirs(directory, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory,
            prefix=".library-config-", suffix=".tmp", delete=False
        ) as handle:
            temporary_path = handle.name
            json.dump(data, handle, indent=4)
            handle.flush()
            os.fsync(handle.fileno())
        if expected_content is not _UNSPECIFIED_CONFIG:
            current = None
            if os.path.exists(CONFIG_FILE):
                with open(CONFIG_FILE, "rb") as handle:
                    current = handle.read()
            if current != expected_content:
                raise ValueError("Rules or profile changed during review. Retry with current settings.")
        if create_backup and os.path.exists(CONFIG_FILE):
            shutil.copy2(CONFIG_FILE, f"{CONFIG_FILE}.bak")
            backup_config()
        os.replace(temporary_path, CONFIG_FILE)
    finally:
        if temporary_path is not None and os.path.exists(temporary_path):
            os.unlink(temporary_path)


@serialized_config
def save_ignored_directories(directories):
    """Persist exclusions before publishing them to the shared in-memory state."""
    with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
        data = _validate_config(json.load(handle))
    data["IGNORED_DIRECTORIES"] = sorted(set(directories) | {"No Key Info"})
    _write_config(data)
    _apply_config_values(data)


def ignored_directory_names():
    return {name.casefold() for name in IGNORED_DIRECTORIES}


def pending_legacy_exclusions():
    """Find unreviewed safety exclusions in registered legacy profiles."""
    with open(CONFIG_FILE, encoding="utf-8") as handle:
        current = _validate_config(json.load(handle))
    reviewed = current.get("LEGACY_EXCLUSIONS_REVIEWED", {})
    if not isinstance(reviewed, dict):
        raise ValueError("Legacy exclusion review settings must be a mapping.")
    existing = {value.casefold() for value in current.get("IGNORED_DIRECTORIES", [])}
    pending = []
    for path in library_state.legacy_profile_paths(os.path.dirname(os.path.abspath(CONFIG_FILE))):
        if not os.path.lexists(path):
            continue
        if os.path.islink(path) or not os.path.isfile(path):
            raise ValueError(f"Cannot safely review legacy profile: {path}")
        with open(path, "rb") as handle:
            contents = handle.read()
        digest = hashlib.sha256(contents).hexdigest()
        if reviewed.get(path) == digest:
            continue
        data = _validate_config(json.loads(contents))
        missing = sorted({
            value for value in data.get("IGNORED_DIRECTORIES", [])
            if value.casefold() not in existing
        })
        if missing:
            pending.append({"path": path, "digest": digest, "missing": missing})
    return pending


@serialized_config
def merge_legacy_exclusions(path, *, expected_digest=None):
    """Merge only safety exclusions, preserving the current profile's other settings."""
    path = os.path.abspath(os.fspath(path))
    if os.path.islink(path) or not os.path.isfile(path):
        raise ValueError("Choose an existing, unlinked legacy profile.")
    with open(path, "rb") as handle:
        contents = handle.read()
    digest = hashlib.sha256(contents).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("Legacy profile changed during review. Review it again.")
    legacy = _validate_config(json.loads(contents))
    with open(CONFIG_FILE, encoding="utf-8") as handle:
        current = _validate_config(json.load(handle))
    current["IGNORED_DIRECTORIES"] = sorted(
        set(current.get("IGNORED_DIRECTORIES", []))
        | set(legacy.get("IGNORED_DIRECTORIES", [])) | {"No Key Info"}
    )
    reviewed = current.setdefault("LEGACY_EXCLUSIONS_REVIEWED", {})
    if not isinstance(reviewed, dict):
        raise ValueError("Legacy exclusion review settings must be a mapping.")
    reviewed[path] = digest
    _write_config(current)
    _apply_config_values(current)
    return list(IGNORED_DIRECTORIES)

CONFIG_BACKUP_DIR = "config_backups"
CONFIG_BACKUP_LIMIT = 10
MOVE_LOG_DIR = "move_logs"

def _backup_dir():
    if os.path.isabs(CONFIG_BACKUP_DIR):
        return CONFIG_BACKUP_DIR
    return os.path.join(os.path.dirname(os.path.abspath(CONFIG_FILE)), CONFIG_BACKUP_DIR)

def _move_log_dir():
    if os.path.isabs(MOVE_LOG_DIR):
        return MOVE_LOG_DIR
    return os.path.join(os.path.dirname(os.path.abspath(ASSET_INDEX_FILE)), MOVE_LOG_DIR)

BEFORE_RESET_LABEL = "before-reset"
BEFORE_RESET_BACKUP_LIMIT = 5
RULE_KEYS = ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS", "RULE_METADATA", "LOOP_ROLE_HINTS")
RULE_CANDIDATE_KEYS = ("LEARNED_RULE_CANDIDATES", "LOOP_ROLE_CANDIDATES")


def _backup_label(path):
    stem = os.path.basename(path)[len("library_config_"):-len(".json")]
    parts = stem.split("_", 3)
    return parts[3] if len(parts) > 3 else ""


def backup_config(label=None):
    """Saves a timestamped copy of the rules file and keeps only the newest few.

    Labeled backups (such as the copy taken before a reset) are kept separately so
    routine saves can't push them out."""
    if not os.path.exists(CONFIG_FILE):
        return None
    os.makedirs(_backup_dir(), exist_ok=True)
    newest = [path for path in list_config_backups() if _backup_label(path) == (label or "")][:1]
    if newest:
        try:
            with open(newest[0], 'rb') as a, open(CONFIG_FILE, 'rb') as b:
                if a.read() == b.read():
                    return newest[0]
        except OSError:
            pass
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    suffix = f"_{label}" if label else ""
    target = os.path.join(_backup_dir(), f"library_config_{stamp}{suffix}.json")
    shutil.copy2(CONFIG_FILE, target)
    backups = list_config_backups()
    routine = [path for path in backups if not _backup_label(path)]
    labeled = [path for path in backups if _backup_label(path) == BEFORE_RESET_LABEL]
    for old in routine[CONFIG_BACKUP_LIMIT:] + labeled[BEFORE_RESET_BACKUP_LIMIT:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return target


def _rule_snapshot(data):
    approved = sorted(
        (key, str(candidate.get("token")), str(candidate.get("target")))
        for key in RULE_CANDIDATE_KEYS for candidate in data.get(key, [])
        if isinstance(candidate, dict) and candidate.get("status") == "approved"
    )
    return json.dumps({key: data.get(key) for key in RULE_KEYS}, sort_keys=True) + json.dumps(approved)


def summarize_rules(data):
    """Plain counts describing a rules file, for backup lists and restore results."""
    def approved(key):
        return sum(1 for candidate in data.get(key, [])
                   if isinstance(candidate, dict) and candidate.get("status") == "approved")
    return {
        "sound_rules": len(data.get("DRUM_KEYWORDS") or {}),
        "loop_clues": len(data.get("LOOP_ROLE_HINTS") or {}),
        "approved_suggestions": approved("LEARNED_RULE_CANDIDATES") + approved("LOOP_ROLE_CANDIDATES"),
    }


def describe_rule_summary(summary):
    def count(number, word):
        return f"{number} {word}{'' if number == 1 else 's'}"
    return ", ".join((count(summary["sound_rules"], "sound rule"),
                      count(summary["loop_clues"], "loop clue"),
                      count(summary["approved_suggestions"], "approved suggestion")))


def rule_backups():
    """Backups whose rules differ from the current ones, newest first, one per distinct rule set."""
    with open(CONFIG_FILE, encoding="utf-8") as handle:
        current = _rule_snapshot(json.load(handle))
    results, by_snapshot = [], {}
    for path in list_config_backups():
        try:
            with open(path, encoding="utf-8") as handle:
                data = _validate_config(json.load(handle))
        except (OSError, ValueError, TypeError):
            continue
        snapshot = _rule_snapshot(data)
        before_reset = _backup_label(path) == BEFORE_RESET_LABEL
        if snapshot == current:
            continue
        if snapshot in by_snapshot:
            by_snapshot[snapshot]["before_reset"] |= before_reset
            continue
        stamp = os.path.basename(path)[len("library_config_"):][:15]
        try:
            when = datetime.datetime.strptime(stamp, "%Y%m%d_%H%M%S")
        except ValueError:
            when = None
        by_snapshot[snapshot] = {"path": path, "when": when, "before_reset": before_reset,
                                 "summary": summarize_rules(data)}
        results.append(by_snapshot[snapshot])
    return results


@serialized_config
def restore_rules_from_backup(path):
    """Bring back only the rules from a backup; exclusions, layout and paths stay as they are now."""
    with open(path, encoding="utf-8") as handle:
        backup = _validate_config(json.load(handle))
    with open(CONFIG_FILE, encoding="utf-8") as handle:
        current = _validate_config(json.load(handle))
    for key in RULE_KEYS:
        if key in backup:
            current[key] = copy.deepcopy(backup[key])
    # Suggestions in use only stay "in use" while the restored rules still contain them.
    restored_rules = current.get("DRUM_KEYWORDS", {})
    restored_hints = current.get("LOOP_ROLE_HINTS", {})
    for key in RULE_CANDIDATE_KEYS:
        for candidate in current.get(key, []):
            if not isinstance(candidate, dict) or candidate.get("status") != "approved":
                continue
            present = (
                restored_hints.get(candidate.get("token")) == candidate.get("target")
                if key == "LOOP_ROLE_CANDIDATES"
                else candidate.get("pattern") in restored_rules
            )
            if not present:
                candidate["status"] = "stale"
                candidate["stale_reason"] = "Rules were restored from a backup without this; refresh to check it again."
    for key in RULE_CANDIDATE_KEYS:
        existing = current.setdefault(key, [])
        by_identity = {(c.get("token"), c.get("target")): c for c in existing if isinstance(c, dict)}
        for candidate in backup.get(key, []):
            if not isinstance(candidate, dict) or candidate.get("status") != "approved":
                continue
            match = by_identity.get((candidate.get("token"), candidate.get("target")))
            if match is None:
                existing.append(copy.deepcopy(candidate))
            else:
                match["status"] = "approved"
                match.pop("stale_reason", None)
                match.pop("decision_reason", None)
    _validate_config(current)
    _write_config(current)
    load_external_config()
    return summarize_rules(current)

def list_config_backups():
    """Backup file paths, newest first."""
    folder = _backup_dir()
    if not os.path.isdir(folder):
        return []
    return sorted(
        (os.path.join(folder, name) for name in os.listdir(folder)
         if name.startswith("library_config_") and name.endswith(".json")),
        reverse=True
    )

@serialized_config
def restore_config_backup(path):
    """Restores a backup, first saving the current rules so the restore itself can be reverted."""
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    _validate_config(data)
    _write_config(data)
    load_external_config()

def _default_rule_core(pattern):
    """First plain word of a rule pattern, e.g. 'kick' for both the \\bkick(s)?\\b and boundary-group styles."""
    cleaned = pattern.replace("(?:^|[^a-zA-Z0-9])", " ").replace("(?:$|[^a-zA-Z0-9])", " ")
    match = re.search(r"[a-z0-9]+", re.sub(r"\\[a-zA-Z]", " ", cleaned).lower())
    return match.group(0) if match else pattern

def missing_default_rules():
    """Built-in rules that are no longer present, in the style used by the user's own rules.
    A default sound rule counts as present if any rule sending to the same folder starts with the same word."""
    defaults = _default_config()
    missing = {}
    drum_absent = {}
    for pattern, folder in defaults["DRUM_KEYWORDS"].items():
        core = _default_rule_core(pattern)
        present = any(
            target == folder and core in _default_rule_core(existing)
            or existing == pattern
            for existing, target in DRUM_KEYWORDS.items()
        )
        if not present:
            style = pattern.replace("(?:^|[^a-zA-Z0-9])", "\\b").replace("(?:$|[^a-zA-Z0-9])", "\\b")
            drum_absent[style] = folder
    if drum_absent:
        missing["DRUM_KEYWORDS"] = drum_absent
    for key, current_rules in (("SYNTH_EXTS", SYNTH_EXTS), ("NATIVE_EXTS", NATIVE_EXTS)):
        absent = {k: v for k, v in defaults[key].items() if k not in current_rules}
        if absent:
            missing[key] = absent
    return missing

def suggestion_in_library(candidate, library, *, allow_unscoped=False):
    root = candidate.get("library_root")
    if not isinstance(root, str) or not root:
        return allow_unscoped
    return bool(library) and os.path.normcase(os.path.abspath(root)) == os.path.normcase(os.path.abspath(library))


def pending_rule_suggestion_counts(library):
    one_shots = sum(
        1 for candidate in LEARNED_RULE_CANDIDATES
        if is_reviewable_learning_candidate(candidate)
        and suggestion_in_library(candidate, library, allow_unscoped=True)
    )
    loops = sum(
        1 for candidate in LOOP_ROLE_CANDIDATES
        if candidate.get("status", "pending") == "pending"
        and suggestion_in_library(candidate, library)
    )
    return one_shots, loops


def library_status_summary():
    """Cheap snapshot for the Home tab."""
    summary = {"sounds": None, "rules": 0, "rules_enabled": 0, "suggestions": 0,
               "last_cleanup": None, "last_cleanup_files": 0, "backups": len(list_config_backups())}
    summary["rules"] = len(DRUM_KEYWORDS)
    summary["rules_enabled"] = sum(
        1 for pattern in DRUM_KEYWORDS if RULE_METADATA.get(pattern, {}).get("enabled", True)
    )
    one_shots, loops = pending_rule_suggestion_counts(ACTIVE_LIBRARY_PATH)
    summary["one_shot_suggestions"] = one_shots
    summary["loop_suggestions"] = loops
    summary["suggestions"] = one_shots + loops
    if os.path.exists(ASSET_INDEX_FILE):
        try:
            summary["sounds"] = count_indexed_assets(ACTIVE_LIBRARY_PATH)
        except sqlite3.Error:
            summary["sounds"] = None
    log = latest_move_log()
    if log:
        summary["last_cleanup_files"], summary["last_cleanup"] = describe_move_log(log)
    return summary

def _new_move_log_path():
    os.makedirs(_move_log_dir(), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    descriptor, path = tempfile.mkstemp(prefix=f"moves_{stamp}_", suffix=".jsonl", dir=_move_log_dir())
    os.close(descriptor)
    return path


_MOVE_LOG_LOCK = threading.RLock()


def _append_move_record(log_path, source, destination, **details):
    record_id = details.setdefault("record_id", uuid.uuid4().hex)
    with _MOVE_LOG_LOCK:
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(json.dumps({
                "source": os.path.normpath(source),
                "destination": os.path.normpath(destination), **details,
            }) + "\n")
            log.flush()
            os.fsync(log.fileno())
    return record_id


def _rename_zip_no_replace(source, destination):
    """Atomically rename without replacing a concurrently created recovery path."""
    if os.name == "nt":
        os.rename(source, destination)
        return
    import ctypes
    import errno

    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux"):
        rename = getattr(libc, "renameat2", None)
        if rename is None:
            raise OSError(errno.ENOTSUP, "Atomic no-replace ZIP moves are not supported")
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        result = rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1)
    elif sys.platform == "darwin":
        rename = getattr(libc, "renamex_np", None)
        if rename is None:
            raise OSError(errno.ENOTSUP, "Atomic no-replace ZIP moves are not supported")
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        result = rename(os.fsencode(source), os.fsencode(destination), 4)
    else:
        raise OSError(errno.ENOTSUP, "Atomic no-replace ZIP moves are not supported")
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), source, None, destination)


def archive_zip_for_undo(worker, path, expected_identity):
    """Move a fully imported ZIP aside atomically, retaining its original bytes for undo."""
    path = os.path.abspath(path)
    _check_unlinked_path(Path(path))
    if not os.path.isfile(path) or os.path.islink(path):
        raise ValueError(f"ZIP archive is no longer an unlinked file: {path}")
    identity = _file_identity(path)
    stat_before = os.stat(path, follow_symlinks=False)
    if (not _identity_matches(identity, expected_identity)
            or stat_before.st_dev != expected_identity.get("device")
            or stat_before.st_ino != expected_identity.get("inode")):
        raise ValueError(f"ZIP archive changed since staging; it was left in place: {path}")
    recovery = f"{path}.alm-undo-{uuid.uuid4().hex}.recovery"
    if os.path.lexists(recovery):
        raise FileExistsError(f"ZIP recovery path is already occupied: {recovery}")
    # Stop before logging so a cancelled ZIP never leaves a history record for a move that did not happen.
    if worker.cancel_event.is_set():
        raise InterruptedError(f"ZIP recovery cancelled before moving: {path}")
    worker.log_move(
        path, recovery, operation="zip_archive",
        destination_identity=identity, source_root=os.path.dirname(path),
        destination_root=os.path.dirname(recovery),
    )
    _rename_zip_no_replace(path, recovery)
    if os.path.lexists(path):
        raise OSError(
            f"ZIP was retained in recovery because its original path was concurrently occupied: {recovery}"
        )
    after = os.stat(recovery, follow_symlinks=False)
    if (not stat.S_ISREG(after.st_mode)
            or after.st_dev != expected_identity["device"]
            or after.st_ino != expected_identity["inode"]
            or not _identity_matches(_file_identity(recovery), expected_identity)):
        raise ValueError(
            f"ZIP changed during removal; the moved file was retained for manual recovery: {recovery}"
        )
    return recovery


def _save_move_records(path, records):
    with _MOVE_LOG_LOCK:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=os.path.dirname(os.path.abspath(path)),
                suffix=".tmp", delete=False,
            ) as handle:
                temporary = handle.name
                for record in records:
                    handle.write(json.dumps(record) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None and os.path.exists(temporary):
                os.unlink(temporary)


def _transfer_application(reason, confidence, tags, *, log_path=None, record_id=None, direction="forward"):
    return {
        "version": 1, "index": os.path.abspath(ASSET_INDEX_FILE),
        "reason": reason, "confidence": confidence, "tags": list(tags),
        "log_path": os.path.abspath(log_path) if log_path else None,
        "record_id": record_id, "direction": direction,
    }


class _MoveLogReadCache:
    """Reuse parsed append-only history only after verifying its complete existing bytes."""

    def __init__(self):
        self.path = None
        self.size = 0
        self.digest = None
        self.ends_with_newline = True
        self.records = []
        self.by_id = {}

    def read(self, path, record_id):
        with open(path, "rb") as handle:
            data = handle.read()
        incremental = (
            self.path == path and len(data) >= self.size
            and (len(data) == self.size or self.ends_with_newline)
            and hashlib.sha256(data[:self.size]).digest() == self.digest
        )
        suffix = data[self.size:] if incremental else data
        new_records = [json.loads(line) for line in suffix.decode("utf-8").split("\n") if line.strip()]
        if any(not isinstance(record, dict) for record in new_records):
            raise ValueError("Invalid recovery undo log entries; journal retained.")
        if not incremental:
            self.records = []
            self.by_id = {}
        self.records.extend(new_records)
        for record in new_records:
            key = record.get("record_id")
            if isinstance(key, str):
                self.by_id.setdefault(key, []).append(record)
        self.path = path
        self.size = len(data)
        self.digest = hashlib.sha256(data).digest()
        self.ends_with_newline = not data or data.endswith(b"\n")
        if isinstance(record_id, str):
            matching = self.by_id.get(record_id, [])
        else:
            matching = [record for record in self.records if record.get("record_id") == record_id]
        return self.records, matching


def _application_move_record(journal, *, log_cache=None):
    application = journal["application"]
    if (not isinstance(application, dict) or application.get("version") != 1
            or application.get("direction") not in {"forward", "undo"}
            or not isinstance(application.get("reason"), str)
            or not isinstance(application.get("confidence"), (int, float))
            or not isinstance(application.get("tags"), list)
            or not all(isinstance(tag, str) for tag in application["tags"])):
        raise ValueError("Invalid application recovery intent; journal retained.")
    mapped_index = library_state.resolve_legacy_path(
        application.get("index", ""), os.path.join(os.path.dirname(CONFIG_FILE), "legacy_path_aliases.json")
    )
    if not isinstance(mapped_index, str) or os.path.normcase(os.path.abspath(mapped_index)) != os.path.normcase(
        os.path.abspath(ASSET_INDEX_FILE)
    ):
        raise ValueError("Recovery belongs to a different index/profile; reopen the original manager folder.")
    ableton_tags._check_transfer_path(ASSET_INDEX_FILE)
    original_log_path = application.get("log_path")
    if original_log_path is None:
        if not journal["copy"] or application.get("record_id") is not None:
            raise ValueError("Move recovery is missing its undo record; journal retained.")
        return None, None
    log_path = library_state.resolve_legacy_path(
        original_log_path, os.path.join(os.path.dirname(CONFIG_FILE), "legacy_path_aliases.json")
    )
    if (not isinstance(log_path, str) or not os.path.isabs(log_path)
            or os.path.normcase(os.path.dirname(log_path)) != os.path.normcase(os.path.abspath(_move_log_dir()))
            or not os.path.basename(log_path).startswith("moves_")
            or not log_path.endswith(".jsonl")):
        raise ValueError("Recovery undo log is outside this profile; journal retained.")
    ableton_tags._check_transfer_path(log_path)
    if log_cache is not None:
        records, matching = log_cache.read(log_path, application.get("record_id"))
    else:
        with open(log_path, encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle if line.strip()]
        if any(not isinstance(record, dict) for record in records):
            raise ValueError("Invalid recovery undo log entries; journal retained.")
        matching = [record for record in records if record.get("record_id") == application.get("record_id")]
    if not application.get("record_id") or len(matching) != 1:
        raise ValueError("Recovery undo record is missing or ambiguous; journal retained.")
    record = matching[0]
    first, second = (
        ("destination", "source") if application["direction"] == "undo" else ("source", "destination")
    )
    if any(os.path.normcase(os.path.abspath(record[key])) != os.path.normcase(journal[target])
           for key, target in ((first, "source"), (second, "destination"))):
        raise ValueError("Recovery undo paths changed; journal retained.")
    identity = record.get("destination_identity") or (
        _file_identity(record["recovery"]) if record.get("operation") == "duplicate" else None
    )
    if identity is None or any(identity[key] != journal["source_identity"][key] for key in ("size", "sha256")):
        raise ValueError("Recovery undo identity changed; journal retained.")
    return records, record


def _reconcile_transfer_application(journal, outcome, *, connection=None, log_cache=None,
                                    fingerprint_connection=None):
    if journal.get("application") is None:
        return
    with _MOVE_LOG_LOCK:
        read_only = outcome == "validate" or (
            outcome == "committed" and journal["application"].get("direction") == "forward"
        )
        records, record = _application_move_record(journal, log_cache=log_cache if read_only else None)
        if outcome == "validate":
            return
        application = journal["application"]
        if outcome == "committed":
            destination = journal["destination"]
            try:
                index_connection = connection or _asset_index_connection()
                try:
                    index_asset(
                        destination, os.path.dirname(destination), application["reason"],
                        application["confidence"], application["tags"],
                        previous_path=journal["source"] if not journal["copy"] else None,
                        _connection=index_connection,
                    )
                    _cache_single_asset_live_metadata(index_connection, destination)
                    index_connection.commit()
                finally:
                    if connection is None:
                        index_connection.close()
            except (OSError, ValueError, sqlite3.Error) as error:
                raise OSError(f"Transfer audio committed but index reconciliation failed; recovery retained: {error}") from error
            ableton_tags._transfer_checkpoint("application_index_committed")
            fingerprint_path = os.path.join(os.path.dirname(ASSET_INDEX_FILE), "sound-listening", "fingerprints.db")
            if os.path.exists(fingerprint_path):
                try:
                    import sound_match
                    sound_match.reconcile_transfer(journal, connection=fingerprint_connection)
                except (OSError, ValueError, sqlite3.Error) as error:
                    raise OSError(
                        f"Transfer audio committed but fingerprint reconciliation failed; recovery retained: {error}"
                    ) from error
        if record is not None:
            if application["direction"] == "forward":
                if outcome == "rolled_back":
                    record["undo_complete"] = True
                    record["transfer_rolled_back"] = True
                    _save_move_records(application["log_path"], records)
            elif outcome == "committed":
                record["undo_files_restored"] = True
                record["undo_complete"] = True
                _save_move_records(application["log_path"], records)
            ableton_tags._transfer_checkpoint("application_undo_committed")


class _TransferReconciler:
    """Share one serialized index connection while retaining per-file commits."""

    def __init__(self):
        self.connection = None
        self.index_identity = None
        self.fingerprint_connection = None
        self.fingerprint_identity = None
        self.log_cache = _MoveLogReadCache()

    def __call__(self, journal, outcome):
        with _MOVE_LOG_LOCK:
            try:
                if outcome == "committed" and self.connection is None:
                    self.connection = _asset_index_connection(check_same_thread=False)
                    self.index_identity = self._index_identity()
                if self.connection is not None and self.index_identity != self._index_identity():
                    raise OSError("Library index changed during transfer; recovery is required.")
                fingerprint_path = os.path.join(
                    os.path.dirname(ASSET_INDEX_FILE), "sound-listening", "fingerprints.db"
                )
                if outcome == "committed" and self.fingerprint_connection is None and os.path.exists(fingerprint_path):
                    import sound_match
                    self.fingerprint_connection = sound_match._connect(check_same_thread=False)
                    self.fingerprint_identity = self._path_identity(fingerprint_path)
                if (self.fingerprint_connection is not None
                        and self.fingerprint_identity != self._path_identity(fingerprint_path)):
                    raise OSError("Fingerprint database changed during transfer; recovery is required.")
                return _reconcile_transfer_application(
                    journal, outcome, connection=self.connection, log_cache=self.log_cache,
                    fingerprint_connection=self.fingerprint_connection,
                )
            except (OSError, ValueError, sqlite3.Error):
                self.close()
                raise

    @staticmethod
    def _index_identity():
        return _TransferReconciler._path_identity(ASSET_INDEX_FILE)

    @staticmethod
    def _path_identity(path):
        path = os.path.abspath(path)
        info = os.stat(path, follow_symlinks=False)
        return os.path.normcase(path), info.st_dev, info.st_ino

    def close(self):
        if self.fingerprint_connection is not None:
            connection, self.fingerprint_connection = self.fingerprint_connection, None
            self.fingerprint_identity = None
            connection.close()
        if self.connection is not None:
            connection, self.connection = self.connection, None
            self.index_identity = None
            connection.close()


def recover_library_transfers(paths):
    """Recover files and replay their recorded index/undo changes before removing journals."""
    return ableton_tags.recover_transfers(paths, reconcile=_reconcile_transfer_application)


def tag_edit_recovery_directory():
    return os.path.join(os.path.dirname(os.path.abspath(CONFIG_FILE)), "tag_edit_recovery")


def find_library_recovery(library_root, *, stop=None):
    transfers = ableton_tags.find_transfer_recovery(library_root, stop=stop) if library_root else []
    if stop is not None and stop():
        raise ableton_tags.RecoveryScanStopped("Recovery check stopped. No files were changed.")
    return transfers + ableton_tags.find_tag_edit_recovery(tag_edit_recovery_directory())


def recover_library_changes(paths):
    tag_directory = os.path.normcase(os.path.abspath(tag_edit_recovery_directory()))
    tags, transfers = [], []
    for path in paths:
        target = tags if os.path.normcase(os.path.abspath(os.path.dirname(path))) == tag_directory else transfers
        target.append(path)
    transfer_result = recover_library_transfers(transfers)
    tag_result = ableton_tags.recover_tag_edits(tags)
    return {
        "recovered": transfer_result["recovered"] + tag_result["recovered"],
        "committed_tags": tag_result["committed"],
        "errors": transfer_result["errors"] + tag_result["errors"],
    }


def recover_startup_transfers(library_root):
    """Recover pending transfer journals in the active library and app move history."""
    journals = set()
    errors = []
    if os.path.lexists(library_root):
        try:
            journals.update(ableton_tags.find_transfer_recovery(library_root))
        except (OSError, ValueError) as error:
            errors.append(f"Could not scan active User Library for interrupted transfers: {error}")

    log_directory = _move_log_dir()
    if os.path.lexists(log_directory):
        try:
            ableton_tags._check_transfer_path(log_directory)
            for name in sorted(os.listdir(log_directory)):
                if not name.startswith("moves_") or not name.endswith(".jsonl"):
                    continue
                log_path = os.path.join(log_directory, name)
                try:
                    ableton_tags._check_transfer_path(log_path)
                    with open(log_path, encoding="utf-8") as handle:
                        records = [json.loads(line) for line in handle if line.strip()]
                    if any(not isinstance(record, dict) for record in records):
                        raise ValueError(f"Invalid move-log records: {log_path}")
                    alias_file = os.path.join(os.path.dirname(CONFIG_FILE), "legacy_path_aliases.json")
                    recovery_directories = set()
                    for record in records:
                        for key in ("source", "destination"):
                            sample = record.get(key)
                            if not isinstance(sample, str) or not os.path.isabs(sample):
                                continue
                            recovery_directory = (
                                Path(sample).absolute().parent / "Ableton Folder Info"
                                / ableton_tags._RECOVERY_FOLDER
                            )
                            recovery_directories.add(recovery_directory)
                    for recovery_directory in recovery_directories:
                        if not os.path.lexists(recovery_directory):
                            continue
                        ableton_tags._check_transfer_path(recovery_directory)
                        for journal_path in recovery_directory.glob("*.json"):
                            ableton_tags._check_transfer_path(journal_path)
                            with journal_path.open(encoding="utf-8") as journal_file:
                                journal = json.load(journal_file)
                            if not isinstance(journal, dict):
                                raise ValueError(f"Invalid transfer recovery journal: {journal_path}")
                            application = journal.get("application")
                            if not isinstance(application, dict):
                                continue
                            journal_log = application.get("log_path")
                            if not isinstance(journal_log, str):
                                continue
                            mapped_log = library_state.resolve_legacy_path(journal_log, alias_file)
                            if os.path.normcase(mapped_log) == os.path.normcase(os.path.abspath(log_path)):
                                journals.add(str(journal_path))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    errors.append(f"Could not inspect move history {log_path}: {error}")
        except (OSError, ValueError) as error:
            errors.append(f"Could not scan application move history: {error}")

    recovered = recover_library_transfers(sorted(journals))
    return {
        "journals_found": len(journals),
        "recovered": recovered["recovered"],
        "errors": errors + recovered["errors"],
    }


def _recover_move_log_transfers(log_path, records):
    pending = set()
    folders = set()
    for record in records:
        for key in ("source", "destination"):
            folders.add(Path(record[key]).absolute().parent / "Ableton Folder Info" / ableton_tags._RECOVERY_FOLDER)
    for folder in folders:
        ableton_tags._check_transfer_path(folder)
        for path in folder.glob("*.json"):
            ableton_tags._check_transfer_path(path)
            with path.open(encoding="utf-8") as handle:
                journal = json.load(handle)
            if not isinstance(journal, dict):
                raise ValueError(f"Invalid transfer recovery journal: {path}")
            application = journal.get("application")
            if isinstance(application, dict) and application.get("log_path") == os.path.abspath(log_path):
                pending.add(str(path))
    return recover_library_transfers(sorted(pending))

def latest_move_log():
    """Newest move log that still has something to undo, or None."""
    with _MOVE_LOG_LOCK:
        folder = _move_log_dir()
        if not os.path.isdir(folder):
            return None
        logs = sorted(
            (os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".jsonl")),
            reverse=True
        )
        for log in logs:
            if os.path.getsize(log) > 0 and describe_move_log(log)[0]:
                return log
        return None

def describe_move_log(log_path):
    """Returns (unresolved_file_count, created_text) for a move log."""
    with _MOVE_LOG_LOCK:
        with open(log_path, 'r', encoding='utf-8') as f:
            count = 0
            for line in f:
                if line.strip():
                    record = json.loads(line)
                    if not record.get("undo_complete") and not record.get("recovery_released"):
                        count += 1
        created = datetime.datetime.fromtimestamp(os.path.getmtime(log_path)).strftime("%b %d, %Y %I:%M %p")
        return count, created

def _move_log_has_recovery_journal(log_path, records):
    recovery_directories = set()
    for record in records:
        for key in ("source", "destination"):
            sample = record.get(key)
            if not isinstance(sample, str) or not os.path.isabs(sample):
                raise ValueError(f"Move history has an invalid {key} path.")
            recovery_directories.add(
                Path(sample).absolute().parent / "Ableton Folder Info"
                / ableton_tags._RECOVERY_FOLDER
            )
    alias_file = os.path.join(
        os.path.dirname(CONFIG_FILE), "legacy_path_aliases.json"
    )
    expected_log = os.path.normcase(os.path.abspath(log_path))
    expected_logs = {expected_log}
    if expected_log.endswith(".jsonl.undone"):
        expected_logs.add(expected_log[:-len(".undone")])
    elif expected_log.endswith(".jsonl"):
        expected_logs.add(expected_log + ".undone")
    for recovery_directory in recovery_directories:
        if not os.path.lexists(recovery_directory):
            continue
        ableton_tags._check_transfer_path(recovery_directory)
        for journal_path in recovery_directory.glob("*.json"):
            ableton_tags._check_transfer_path(journal_path)
            with journal_path.open(encoding="utf-8") as handle:
                journal = json.load(handle)
            if not isinstance(journal, dict):
                raise ValueError(f"Invalid transfer recovery journal: {journal_path}")
            application = journal.get("application")
            if application is None:
                continue
            if not isinstance(application, dict):
                raise ValueError(f"Invalid transfer recovery intent: {journal_path}")
            journal_log = application.get("log_path")
            if not isinstance(journal_log, str):
                continue
            mapped_log = library_state.resolve_legacy_path(journal_log, alias_file)
            if os.path.normcase(os.path.abspath(mapped_log)) in expected_logs:
                return True
    return False

def clear_resolved_move_history():
    """Removes only fully resolved move logs; transfer recovery data is untouched."""
    directory = _move_log_dir()
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return {"deleted": 0, "errors": []}

    deleted = 0
    kept_for_recovery = 0
    errors = []
    for entry in entries:
        if (
            not entry.name.startswith("moves_")
            or not (entry.name.endswith(".jsonl") or entry.name.endswith(".jsonl.undone"))
        ):
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            with _MOVE_LOG_LOCK:
                with open(entry.path, "r", encoding="utf-8") as handle:
                    records = [json.loads(line) for line in handle if line.strip()]
                if any(not isinstance(record, dict) for record in records):
                    raise ValueError("Move history contains an invalid entry.")
                if records and all(record.get("undo_complete") for record in records):
                    if _move_log_has_recovery_journal(entry.path, records):
                        kept_for_recovery += 1
                        continue
                    os.remove(entry.path)
                    deleted += 1
                    _remove_duplicate_copies(records)
        except (OSError, ValueError, TypeError) as error:
            errors.append(f"{entry.name}: {error}")
    return {
        "deleted": deleted, "kept_for_recovery": kept_for_recovery,
        "errors": errors,
    }


def delete_move_history():
    """Removes undo logs unless an unfinished transfer-recovery journal needs them."""
    directory = _move_log_dir()
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return {"deleted": 0, "kept_for_recovery": 0, "errors": []}

    deleted = 0
    kept_for_recovery = 0
    errors = []
    for entry in entries:
        if (
            not entry.name.startswith("moves_")
            or not (entry.name.endswith(".jsonl") or entry.name.endswith(".jsonl.undone"))
        ):
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            with _MOVE_LOG_LOCK:
                with open(entry.path, "r", encoding="utf-8") as handle:
                    records = [json.loads(line) for line in handle if line.strip()]
                if any(not isinstance(record, dict) for record in records):
                    raise ValueError("Move history contains an invalid entry.")
                if _move_log_has_recovery_journal(entry.path, records):
                    kept_for_recovery += 1
                    continue
                os.remove(entry.path)
                deleted += 1
                _remove_duplicate_copies(records)
        except (OSError, ValueError, TypeError) as error:
            errors.append(f"{entry.name}: {error}")
    return {
        "deleted": deleted, "kept_for_recovery": kept_for_recovery,
        "errors": errors,
    }


DUPLICATE_COPY_RETENTION_DAYS = 30
UNDONE_HISTORY_RETENTION_DAYS = 30
_ORPHAN_COPY_GRACE_SECONDS = 3600
_MOVE_LOG_STAMP = re.compile(r"moves_(\d{8}_\d{6})_")


def _is_duplicate_copy_name(name):
    return name.startswith("duplicate-") and name.endswith(".audio")


def _owned_duplicate_copy(path):
    if not isinstance(path, str):
        return False
    candidate = os.path.abspath(path)
    return (
        os.path.normcase(os.path.dirname(candidate))
        == os.path.normcase(os.path.abspath(_move_log_dir()))
        and _is_duplicate_copy_name(os.path.basename(candidate))
    )


def _remove_duplicate_copies(records, totals=None):
    """Delete app-owned undo copies named by duplicate records; missing copies are fine."""
    for record in records:
        path = record.get("recovery")
        if record.get("operation") != "duplicate" or not _owned_duplicate_copy(path):
            continue
        try:
            size = os.lstat(path).st_size
            os.remove(path)
        except FileNotFoundError:
            continue
        if totals is not None:
            totals["copies"] += 1
            totals["bytes"] += size


def _move_log_started(entry):
    match = _MOVE_LOG_STAMP.match(entry.name)
    if match:
        try:
            return datetime.datetime.strptime(match.group(1), "%Y%m%d_%H%M%S").timestamp()
        except ValueError:
            pass
    return entry.stat(follow_symlinks=False).st_mtime


def duplicate_copy_usage():
    """Count the saved copies that let removed duplicates be put back."""
    copies = size = 0
    try:
        entries = list(os.scandir(_move_log_dir()))
    except FileNotFoundError:
        entries = []
    for entry in entries:
        if _is_duplicate_copy_name(entry.name) and entry.is_file(follow_symlinks=False):
            copies += 1
            size += entry.stat(follow_symlinks=False).st_size
    return {"copies": copies, "bytes": size}


def release_duplicate_copies(*, older_than_days=None, now=None, progress=None, stop=None):
    """Free space used by duplicate undo copies, newest history kept when an age is given.

    Copies for duplicates that were already put back are always released. Other copies
    are released when their run is older than ``older_than_days`` (``None`` releases all);
    those duplicates can no longer be undone. History tied to unfinished recovery is kept.
    """
    now = time.time() if now is None else now
    totals = {"copies": 0, "bytes": 0, "kept_for_recovery": 0, "errors": [], "stopped": False}
    directory = _move_log_dir()
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return totals
    logs = [
        entry for entry in entries
        if entry.name.startswith("moves_")
        and (entry.name.endswith(".jsonl") or entry.name.endswith(".jsonl.undone"))
    ]
    referenced = set()
    for done, entry in enumerate(logs):
        if stop is not None and stop.is_set():
            totals["stopped"] = True
            return totals
        if progress is not None:
            progress(done, len(logs))
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            expired = (
                older_than_days is None
                or now - _move_log_started(entry) >= older_than_days * 86400
            )
            with _MOVE_LOG_LOCK:
                with open(entry.path, "r", encoding="utf-8") as handle:
                    records = [json.loads(line) for line in handle if line.strip()]
                if any(not isinstance(record, dict) for record in records):
                    raise ValueError("Move history contains an invalid entry.")
                copies = [
                    record for record in records
                    if record.get("operation") == "duplicate" and isinstance(record.get("recovery"), str)
                ]
                referenced.update(
                    os.path.normcase(os.path.abspath(record["recovery"])) for record in copies
                )
                release = [
                    record for record in copies
                    if (record.get("undo_complete") or expired)
                    and (not record.get("recovery_released") or os.path.lexists(record["recovery"]))
                ]
                if not release:
                    continue
                if _move_log_has_recovery_journal(entry.path, records):
                    totals["kept_for_recovery"] += 1
                    continue
                for record in release:
                    record["recovery_released"] = True
                _save_move_records(entry.path, records)
                _remove_duplicate_copies(release, totals)
        except (OSError, ValueError, TypeError) as error:
            totals["errors"].append(f"{entry.name}: {error}")
    if progress is not None:
        progress(len(logs), len(logs))
    if totals["errors"]:
        return totals
    # Copies left by an interrupted cleanup or deleted history are no longer reachable.
    for entry in entries:
        try:
            if (
                _is_duplicate_copy_name(entry.name)
                and entry.is_file(follow_symlinks=False)
                and os.path.normcase(os.path.abspath(entry.path)) not in referenced
                and now - entry.stat(follow_symlinks=False).st_ctime >= _ORPHAN_COPY_GRACE_SECONDS
            ):
                size = entry.stat(follow_symlinks=False).st_size
                os.remove(entry.path)
                totals["copies"] += 1
                totals["bytes"] += size
        except FileNotFoundError:
            continue
        except OSError as error:
            totals["errors"].append(f"{entry.name}: {error}")
    return totals


def tidy_move_history(*, now=None):
    """Automatic retention: expire old duplicate copies and fully undone history."""
    now = time.time() if now is None else now
    result = release_duplicate_copies(
        older_than_days=DUPLICATE_COPY_RETENTION_DAYS, now=now,
    )
    result["history_removed"] = 0
    try:
        entries = list(os.scandir(_move_log_dir()))
    except FileNotFoundError:
        return result
    for entry in entries:
        if not (entry.name.startswith("moves_") and entry.name.endswith(".jsonl.undone")):
            continue
        try:
            if (
                not entry.is_file(follow_symlinks=False)
                or now - _move_log_started(entry) < UNDONE_HISTORY_RETENTION_DAYS * 86400
            ):
                continue
            with _MOVE_LOG_LOCK:
                with open(entry.path, "r", encoding="utf-8") as handle:
                    records = [json.loads(line) for line in handle if line.strip()]
                if any(not isinstance(record, dict) for record in records):
                    raise ValueError("Move history contains an invalid entry.")
                if not all(record.get("undo_complete") for record in records):
                    continue
                if _move_log_has_recovery_journal(entry.path, records):
                    result["kept_for_recovery"] += 1
                    continue
                os.remove(entry.path)
                _remove_duplicate_copies(records, result)
                result["history_removed"] += 1
        except (OSError, ValueError, TypeError) as error:
            result["errors"].append(f"{entry.name}: {error}")
    return result


def undo_move_log(log_path, progress=None, *, record_ids=None):
    """Restore all or explicitly selected log entries without overwriting files."""
    with open(log_path, 'r', encoding='utf-8') as f:
        records = [json.loads(line) for line in f if line.strip()]
    if record_ids is not None:
        record_ids = set(record_ids)
        known_ids = {record.get("record_id") for record in records}
        if not record_ids or None in record_ids or not record_ids <= known_ids:
            raise ValueError("Select existing move-log record IDs before attempting undo.")
    selected_records = [
        record for record in records
        if record_ids is None or record.get("record_id") in record_ids
    ]
    results = {"restored": 0, "skipped": 0, "errors": []}
    recovered = _recover_move_log_transfers(log_path, selected_records)
    if recovered["errors"]:
        results["errors"].extend(recovered["errors"])
        return results
    if recovered["recovered"]:
        with open(log_path, encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle if line.strip()]
    pending_count = sum(
        1 for record in records
        if (record_ids is None or record.get("record_id") in record_ids)
        and not record.get("undo_complete")
    )
    progress_count = 0
    connection = None
    try:
        connection = _asset_index_connection()
    except (OSError, sqlite3.Error) as error:
        connection = None
        results["errors"].append(f"Undo index could not be opened: {error}")
    touched_dirs = set()
    completed = []
    for record in reversed(records):
        if record_ids is not None and record.get("record_id") not in record_ids:
            continue
        if record.get("undo_complete"):
            continue
        source, destination = record["source"], record["destination"]
        try:
            ableton_tags._check_transfer_path(source)
            ableton_tags._check_transfer_path(destination)
            if record.get("operation") == "zip_archive":
                expected = record.get("destination_identity")
                if expected is None:
                    results["errors"].append(
                        f"ZIP recovery entry has no identity; left for manual review: {destination}"
                    )
                    results["skipped"] += 1
                    continue
                if os.path.lexists(source):
                    source_matches = (
                        not os.path.islink(source) and os.path.isfile(source)
                        and _identity_matches(_file_identity(source), expected)
                    )
                    destination_matches = (
                        not os.path.islink(destination) and os.path.isfile(destination)
                        and _identity_matches(_file_identity(destination), expected)
                    )
                    if (source_matches and not os.path.lexists(destination)) or (
                        source_matches and destination_matches
                        and os.path.samefile(source, destination)
                    ):
                        record["undo_files_restored"] = True
                        record["undo_complete"] = True
                        results["restored"] += 1
                    else:
                        results["skipped"] += 1
                        results["errors"].append(
                            f"Original ZIP path is occupied or changed; recovery was kept: {source}"
                        )
                    continue
                if (not os.path.isfile(destination) or os.path.islink(destination)
                        or not _identity_matches(_file_identity(destination), expected)):
                    results["skipped"] += 1
                    results["errors"].append(
                        f"Recovered ZIP changed or is missing; left for manual review: {destination}"
                    )
                    continue
                os.link(destination, source)
                if (not os.path.isfile(source)
                        or not _identity_matches(_file_identity(source), expected)
                        or not os.path.samefile(source, destination)):
                    results["errors"].append(
                        f"ZIP restoration could not be verified; inspect both paths: {source}"
                    )
                    continue
                record["undo_files_restored"] = True
                record["undo_recovery_copy_retained"] = True
                record["undo_complete"] = True
                results["restored"] += 1
                continue
            already_restored = record.get("undo_files_restored", False)
            if (record.get("operation") != "duplicate" and not os.path.lexists(destination)
                    and os.path.isfile(source) and not os.path.islink(source)
                    and record.get("destination_identity") is not None
                    and _file_identity(source) == record["destination_identity"]):
                already_restored = True
            # A copy whose cleanup failed is still usable, so only a missing copy blocks undo.
            if (record.get("operation") == "duplicate" and not already_restored
                    and not os.path.isfile(record.get("recovery", ""))):
                results["skipped"] += 1
                results["errors"].append(
                    "The saved copy was removed to free up space, so this duplicate "
                    f"can't be put back: {source}"
                )
                continue
            if not already_restored:
                if os.path.lexists(source):
                    results["skipped"] += 1
                    results["errors"].append(
                        f"Original path is occupied; nothing was overwritten and recovery "
                        f"was retained: {source}. Moved file: {destination}"
                    )
                    continue
                if not os.path.lexists(destination):
                    results["skipped"] += 1
                    results["errors"].append(
                        f"Moved file is missing; undo entry retained for review: {destination}"
                    )
                    continue
            if record.get("operation") == "duplicate":
                if not already_restored and connection is not None and "expected_destination_personal" in record:
                    actual = dict(connection.execute(
                        "SELECT tag, enabled FROM asset_tags WHERE asset_path = ? AND source = 'personal'",
                        (destination,),
                    ))
                    if actual != record["expected_destination_personal"]:
                        raise ValueError("Duplicate destination app tags changed; recovery was retained.")
                if not already_restored and "expected_destination_live_collections" in record:
                    actual_collections = ableton_tags.read_sample_collection_ids([destination])[
                        os.path.normcase(os.path.abspath(destination))
                    ]
                    if actual_collections != record["expected_destination_live_collections"]:
                        raise ValueError(
                            "Duplicate destination Live Collections changed; recovery was retained."
                        )
                if not already_restored:
                    ableton_tags.restore_duplicate(
                        source, destination, record["recovery"],
                        record["source_live_tags"], record["destination_live_tags"],
                        record["merged_live_tags"],
                        record.get("source_live_collections"),
                        record.get("destination_live_collections"),
                        record.get("merged_live_collections"),
                    )
                    record["undo_files_restored"] = True
                    results["restored"] += 1
                if connection is not None:
                    for path, snapshot in (
                        (source, record.get("source_index")),
                        (destination, record.get("destination_index")),
                    ):
                        connection.execute("DELETE FROM asset_tags WHERE asset_path = ?", (path,))
                        connection.execute("DELETE FROM assets WHERE path = ?", (path,))
                        if snapshot is not None:
                            index_asset(
                                path, snapshot["destination"], snapshot["reason"],
                                snapshot["confidence"], snapshot["tags"] + snapshot["disabled_tags"],
                                _connection=connection,
                            )
                            stored_tags = snapshot.get("stored_tags")
                            if stored_tags is None:
                                stored_tags = [
                                    (tag, enabled,
                                     "ableton" if tag.startswith(ableton_tags.CACHE_PREFIX) else
                                     "generated" if tag.startswith(("category:", "name:")) else "personal")
                                    for enabled, values in ((1, snapshot["tags"]), (0, snapshot["disabled_tags"]))
                                    for tag in values
                                ]
                            connection.executemany(
                                "INSERT OR REPLACE INTO asset_tags (asset_path, tag, enabled, source) "
                                "VALUES (?, ?, ?, ?)",
                                [(path, tag, enabled, source) for tag, enabled, source in stored_tags],
                            )
                            _cache_single_asset_live_metadata(connection, path)
                    completed.append(record)
                continue
            expected = record.get("destination_identity")
            if expected is None:
                results["errors"].append(
                    f"Legacy undo entry has no destination identity; review and restore manually: {destination}"
                )
                results["skipped"] += 1
                continue
            restored_path = source if already_restored else destination
            if os.path.islink(restored_path) or _file_identity(restored_path) != expected:
                results["skipped"] += 1
                results["errors"].append(f"Destination changed since cleanup; left in place: {destination}")
                continue
            if not already_restored:
                os.makedirs(os.path.dirname(source), exist_ok=True)
                if connection is not None:
                    connection.commit()
                    for finished in completed:
                        finished["undo_complete"] = True
                previous = get_indexed_asset(destination)
                record.setdefault("record_id", uuid.uuid4().hex)
                with _MOVE_LOG_LOCK:
                    _save_move_records(log_path, records)
                application = _transfer_application(
                    previous["reason"] if previous else "undo_cleanup",
                    previous["confidence"] if previous else 1.0,
                    [tag for tag in previous["tags"] if not tag.startswith("category:")] if previous else [],
                    log_path=log_path, record_id=record["record_id"], direction="undo",
                )
                try:
                    ableton_tags.transfer_sample(
                        destination, source, application=application, reconcile=_reconcile_transfer_application,
                    )
                except (OSError, ValueError) as error:
                    if (not os.path.lexists(destination) and os.path.isfile(source)
                            and _file_identity(source) == expected):
                        record["undo_files_restored"] = True
                        results["restored"] += 1
                        raise OSError(
                            f"File restored but index update failed; recovery journal retained for retry: {error}"
                        ) from error
                    raise
                record["undo_files_restored"] = True
                record["undo_complete"] = True
                touched_dirs.add(os.path.dirname(destination))
                results["restored"] += 1
                completed.append(record)
                continue
            if connection is not None:
                connection.execute("SAVEPOINT undo_asset")
                try:
                    connection.execute(
                        "UPDATE assets SET path = ?, filename = ?, destination = ? WHERE path = ?",
                        (source, os.path.basename(source), os.path.dirname(source), destination)
                    )
                    connection.execute(
                        "DELETE FROM asset_tags WHERE asset_path = ? AND tag LIKE 'category:%'", (destination,))
                    connection.execute("UPDATE asset_tags SET asset_path = ? WHERE asset_path = ?", (source, destination))
                    _cache_single_asset_live_metadata(connection, source)
                    connection.execute("RELEASE SAVEPOINT undo_asset")
                    completed.append(record)
                except (sqlite3.Error, OSError, ValueError) as error:
                    connection.execute("ROLLBACK TO SAVEPOINT undo_asset")
                    connection.execute("RELEASE SAVEPOINT undo_asset")
                    results["errors"].append(f"File restored but index update failed for {source}: {error}")
        except (OSError, ValueError, sqlite3.Error) as error:
            results["errors"].append(f"{destination}: {error}")
        finally:
            progress_count += 1
            if progress and (
                progress_count % 200 == 0 or progress_count == pending_count
            ):
                progress(progress_count, pending_count)
    if connection is not None:
        try:
            connection.commit()
            for record in completed:
                record["undo_complete"] = True
        except sqlite3.Error as error:
            results["errors"].append(f"Files restored but index changes could not be saved: {error}")
        finally:
            connection.close()
    for folder in sorted(touched_dirs, key=len, reverse=True):
        try:
            os.rmdir(folder)
        except OSError:
            pass
    if (not results["errors"] and not results["skipped"]
            and all(record.get("undo_complete") for record in records)):
        with _MOVE_LOG_LOCK:
            os.replace(log_path, log_path + ".undone")
    elif any(record.get("undo_files_restored") or record.get("undo_complete") for record in records):
        try:
            _save_move_records(log_path, records)
        except OSError as error:
            results["errors"].append(f"Undo retry checkpoint could not be saved: {error}")
    return results

def _sidebar_cache_path():
    return os.path.join(os.path.dirname(os.path.abspath(ASSET_INDEX_FILE)), "sidebar_cache.json")

def _index_fingerprint():
    try:
        info = os.stat(ASSET_INDEX_FILE)
    except OSError:
        return None
    # With WAL, commits land in the -wal file long before the main file changes.
    try:
        wal = os.stat(ASSET_INDEX_FILE + "-wal")
    except OSError:
        return [info.st_mtime_ns, info.st_size]
    return [info.st_mtime_ns, info.st_size, wal.st_mtime_ns, wal.st_size]

def load_sidebar_snapshot(library_root):
    """Returns cached sidebar data if the asset index has not changed since it was saved."""
    try:
        with open(_sidebar_cache_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if (
            data.get("fingerprint") == _index_fingerprint()
            and data.get("library_root") == str(library_root)
            and data.get("version") == 2
        ):
            return {
                "static_counts": data["static_counts"],
                "favorites": data["favorites"],
                "tags": [(tag, count) for tag, count in data["tags"]],
            }
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None

def save_sidebar_snapshot(library_root, static_counts, favorites, tags, fingerprint):
    """Stores sidebar data. The fingerprint must be read before the data was queried."""
    if fingerprint is None:
        return
    payload = {
        "version": 2, "fingerprint": fingerprint, "library_root": str(library_root),
        "static_counts": static_counts, "favorites": favorites,
        "tags": [[tag, count] for tag, count in tags],
    }
    temp_path = _sidebar_cache_path() + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(temp_path, _sidebar_cache_path())
    except OSError:
        pass

LIVE_CATALOG_TAG_PREFIX = "live-catalog:"


def _catalog_tag_sql(alias):
    """Visible tag text for a live_catalog_tags row, matching the temp view."""
    return f"'ableton:' || SUBSTR({alias}.tag, {len(LIVE_CATALOG_TAG_PREFIX) + 1})"


def _catalog_row_visible_sql(alias):
    """Visibility rules for a live_catalog_tags row; shared with the temp view."""
    suffix_start = len(LIVE_CATALOG_TAG_PREFIX) + 1
    return (
        "NOT EXISTS (SELECT 1 FROM main.asset_tags m "
        f"WHERE m.asset_path = {alias}.asset_path AND m.enabled = 1 AND m.source = 'ableton' "
        f"AND m.tag = {_catalog_tag_sql(alias)}) "
        "AND (EXISTS (SELECT 1 FROM main.live_catalog_inherited_tags i "
        f"WHERE i.asset_path = {alias}.asset_path AND i.tag = {alias}.tag) "
        "OR NOT EXISTS (SELECT 1 FROM main.live_catalog_provenance p "
        f"WHERE p.asset_path = {alias}.asset_path) "
        "OR NOT EXISTS (SELECT 1 FROM main.live_hidden_tags h "
        f"WHERE h.asset_path = {alias}.asset_path "
        f"AND h.tag = SUBSTR({alias}.tag, {suffix_start})))"
    )


def _distinct_tags_sql(table, condition=""):
    # Hops between distinct values through the tag index instead of reading every row.
    where = f" AND {condition}" if condition else ""
    return (
        "WITH RECURSIVE t(tag) AS ("
        f"SELECT MIN(tag) FROM {table} WHERE 1{where} UNION ALL "
        f"SELECT (SELECT MIN(tag) FROM {table} WHERE tag > t.tag{where}) "
        "FROM t WHERE t.tag IS NOT NULL) SELECT tag FROM t WHERE tag IS NOT NULL"
    )


def _tag_filter_source(connection, tag_filter, *, catalog=True):
    """Rows of visible_asset_tags whose tag equals tag_filter after case folding and trimming.

    Resolving the few matching spellings first lets SQLite use the tag indexes;
    comparing folded tag values per row read every tag in the library.
    """
    value = tag_filter.strip().casefold()
    main_tags = [
        row[0] for row in connection.execute(
            f"SELECT tag FROM ({_distinct_tags_sql('main.asset_tags', 'enabled = 1')}) "
            "WHERE alm_casefold(TRIM(tag)) = ?",
            (value,),
        )
    ]
    catalog_tags = []
    # Catalog rows always read "ableton:..." so other filters never match them.
    if catalog and value.startswith("ableton:"):
        catalog_tags = [
            row[0] for row in connection.execute(
                f"SELECT tag FROM ({_distinct_tags_sql('main.live_catalog_tags')}) t "
                f"WHERE alm_casefold(TRIM({_catalog_tag_sql('t')})) = ?",
                (value,),
            )
        ]
    sql = (
        # DISTINCT/UNION: a sound tagged with two spellings must still appear once.
        "(SELECT DISTINCT asset_path FROM main.visible_asset_tags WHERE enabled = 1 "
        f"AND tag IN ({', '.join('?' for _tag in main_tags)})"
    )
    if catalog_tags:
        sql += (
            " UNION SELECT c.asset_path FROM main.live_catalog_tags c "
            f"WHERE c.tag IN ({', '.join('?' for _tag in catalog_tags)}) "
            f"AND {_catalog_row_visible_sql('c')}"
        )
    return sql + ")", main_tags + catalog_tags


def _visible_tag_exists(condition, parameters=()):
    """EXISTS over visible_asset_tags for asset alias a, without materializing the view.

    SQLite cannot push the correlated path into the UNION ALL temp view, so it
    would scan every catalog tag per query. Querying both sources directly keeps
    each check to indexed per-path lookups. ``condition`` uses ``{tag}``.
    """
    parameters = list(parameters)
    return (
        "(EXISTS (SELECT 1 FROM main.visible_asset_tags vt WHERE vt.asset_path = a.path "
        f"AND vt.enabled = 1 AND {condition.format(tag='vt.tag')}) "
        "OR EXISTS (SELECT 1 FROM main.live_catalog_tags vc WHERE vc.asset_path = a.path "
        f"AND {condition.format(tag=_catalog_tag_sql('vc'))} "
        f"AND {_catalog_row_visible_sql('vc')}))"
    ), parameters + parameters


def _catalog_view(connection):
    # A connection-local view keeps older builds' persistent view unchanged.
    connection.execute(
        "CREATE TEMP VIEW visible_asset_tags AS "
        "SELECT * FROM main.visible_asset_tags UNION ALL "
        f"SELECT c.asset_path, {_catalog_tag_sql('c')}, 1 AS enabled, "
        "'live_catalog' AS source FROM main.live_catalog_tags c "
        f"WHERE {_catalog_row_visible_sql('c')}"
    )
    return connection


def _asset_index_connection(*, check_same_thread=True):
    connection = sqlite3.connect(ASSET_INDEX_FILE, check_same_thread=check_same_thread)
    connection.create_function("alm_casefold", 1, str.casefold, deterministic=True)
    connection.create_function("alm_filename_key", 1, filename_key_identity, deterministic=True)
    schema_key = os.path.abspath(ASSET_INDEX_FILE)
    with _ASSET_SCHEMA_LOCK:
        schema_ready = schema_key in _ASSET_SCHEMA_READY
        if schema_ready:
            return _catalog_view(connection)
    try:
        # Write-ahead logging lets Library pages keep reading while a background job writes;
        # the default rollback journal makes readers fail with "database is locked" instead.
        connection.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass
    connection.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            path TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            size INTEGER NOT NULL,
            modified_time REAL NOT NULL,
            destination TEXT NOT NULL,
            classification_reason TEXT NOT NULL,
            confidence REAL NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS asset_tags (
            asset_path TEXT NOT NULL,
            tag TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            source TEXT NOT NULL DEFAULT 'personal',
            PRIMARY KEY (asset_path, tag),
            FOREIGN KEY (asset_path) REFERENCES assets(path) ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS live_catalog_tags (
            asset_path TEXT NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (asset_path, tag)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS live_hidden_tags (
            asset_path TEXT NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (asset_path, tag)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS live_catalog_derived_tags (
            asset_path TEXT NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (asset_path, tag)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS live_catalog_provenance (
            asset_path TEXT PRIMARY KEY
        )
    """)
    inherited_schema_exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'live_catalog_inherited_tags'"
    ).fetchone()
    connection.execute("""
        CREATE TABLE IF NOT EXISTS live_catalog_inherited_tags (
            asset_path TEXT NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (asset_path, tag)
        )
    """)
    if not inherited_schema_exists:
        connection.execute("DELETE FROM live_catalog_provenance")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_live_catalog_tags_tag_path "
        "ON live_catalog_tags (tag, asset_path)"
    )
    connection.execute("""
        CREATE TABLE IF NOT EXISTS audio_duration_cache (
            path TEXT PRIMARY KEY,
            size INTEGER NOT NULL,
            modified_time REAL NOT NULL,
            duration_seconds REAL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS bloat_audio_cache (
            path TEXT PRIMARY KEY,
            identity TEXT NOT NULL,
            health_json TEXT NOT NULL,
            health_sha256 TEXT NOT NULL,
            FOREIGN KEY (path) REFERENCES assets(path) ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS bloat_clutter_cache (
            path TEXT PRIMARY KEY,
            identity TEXT NOT NULL,
            findings_json TEXT NOT NULL,
            findings_sha256 TEXT NOT NULL,
            FOREIGN KEY (path) REFERENCES assets(path) ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS bloat_review_decisions (
            path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            modified_ns INTEGER NOT NULL,
            decision TEXT NOT NULL CHECK(decision IN ('keep', 'never')),
            updated_at TEXT NOT NULL,
            PRIMARY KEY (path, file_size, modified_ns)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS bloat_review_decision_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            modified_ns INTEGER NOT NULL,
            decision TEXT NOT NULL CHECK(decision IN ('keep', 'never')),
            created_at TEXT NOT NULL
        )
    """)
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_bloat_review_history_path_id "
        "ON bloat_review_decision_history (path, id DESC)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_asset_tags_enabled_tag_path "
        "ON asset_tags (enabled, tag, asset_path)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_asset_tags_path_enabled_tag "
        "ON asset_tags (asset_path, enabled, tag)"
    )
    # Browser pages sort by filename; matching indexes let LIMIT stop early.
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_assets_filename_nocase "
        "ON assets (filename COLLATE NOCASE, path COLLATE NOCASE, path)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_assets_filename_nocase_desc "
        "ON assets (filename COLLATE NOCASE DESC, path COLLATE NOCASE, path)"
    )
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(asset_tags)")
    }
    if "enabled" not in columns:
        connection.execute(
            "ALTER TABLE asset_tags ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1"
        )
    if "source" not in columns:
        connection.execute(
            "ALTER TABLE asset_tags ADD COLUMN source TEXT NOT NULL DEFAULT 'personal'"
        )
    # Writes here wait for any background writer, so skip them when already current;
    # otherwise the first Library page after launch can stall on "database is locked".
    generated_filter = (
        "(tag LIKE 'category:%' OR tag LIKE 'name:%') AND source <> 'generated'"
    )
    if connection.execute(
        f"SELECT 1 FROM asset_tags WHERE {generated_filter} LIMIT 1"
    ).fetchone():
        connection.execute(f"UPDATE asset_tags SET source = 'generated' WHERE {generated_filter}")
    view_sql = (
        "CREATE VIEW visible_asset_tags AS "
        "SELECT * FROM asset_tags WHERE source IN ('generated', 'ableton', 'collection')"
    )
    existing_view = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'view' AND name = 'visible_asset_tags'"
    ).fetchone()
    if not existing_view or existing_view[0] != view_sql:
        connection.execute("DROP VIEW IF EXISTS visible_asset_tags")
        connection.execute(view_sql)
    connection.commit()
    with _ASSET_SCHEMA_LOCK:
        _ASSET_SCHEMA_READY.add(schema_key)
    return _catalog_view(connection)


def save_bloat_review_decisions(decisions):
    """Persists per-file review choices only while their reported identities match."""
    normalized = {}
    for item in decisions:
        if not isinstance(item, dict):
            raise ValueError("Clutter review decisions must be mappings.")
        decision = item.get("decision")
        if decision not in {"keep", "never"}:
            raise ValueError("Persisted bloat review decision must be keep or never.")
        raw_path = item.get("path")
        if not isinstance(raw_path, (str, os.PathLike)) or not os.fspath(raw_path).strip():
            raise ValueError("Clutter review decision has an invalid path.")
        path = os.path.normpath(os.path.abspath(os.fspath(raw_path)))
        size = item.get("size")
        modified_ns = item.get("modified_ns")
        if (
            not path or not isinstance(size, int) or isinstance(size, bool) or size < 0
            or not isinstance(modified_ns, int) or isinstance(modified_ns, bool)
        ):
            raise ValueError("Clutter review decision has an invalid file identity.")
        normalized[path] = (size, modified_ns, decision)
    if not normalized:
        raise ValueError("Select at least one bloat review decision.")

    def validate_identity(path, size, modified_ns):
        if os.path.islink(path) or not os.path.isfile(path):
            raise ValueError(f"Clutter review file is missing or linked: {path}")
        file_stat = os.stat(path, follow_symlinks=False)
        if (file_stat.st_size, file_stat.st_mtime_ns) != (size, modified_ns):
            raise ValueError(f"Clutter review file changed since analysis: {path}")

    for path, decision_data in normalized.items():
        size, modified_ns = decision_data[:2]
        validate_identity(path, size, modified_ns)

    connection = _asset_index_connection()
    try:
        with connection:
            for path, decision_data in normalized.items():
                size, modified_ns = decision_data[:2]
                if connection.execute(
                    "SELECT 1 FROM assets WHERE path = ?", (path,)
                ).fetchone() is None:
                    raise ValueError(f"Clutter review file is no longer indexed: {path}")
                validate_identity(path, size, modified_ns)
            for path, (size, modified_ns, decision) in normalized.items():
                connection.execute(
                    """
                    INSERT INTO bloat_review_decision_history
                        (path, file_size, modified_ns, decision, created_at)
                    VALUES (?, ?, ?, ?, datetime('now'))
                    """,
                    (path, size, modified_ns, decision),
                )
                connection.execute(
                    """
                    INSERT INTO bloat_review_decisions
                        (path, file_size, modified_ns, decision, updated_at)
                    VALUES (?, ?, ?, ?, datetime('now'))
                    ON CONFLICT(path, file_size, modified_ns) DO UPDATE SET
                        decision=excluded.decision,
                        updated_at=excluded.updated_at
                    """,
                    (path, size, modified_ns, decision),
                )
    finally:
        connection.close()


def load_bloat_review_decision_history(paths, *, limit=1000):
    """Loads recent per-path decision events, bounded to keep review responsive."""
    if isinstance(paths, (str, os.PathLike)) or not isinstance(
        paths, (list, tuple, set)
    ):
        raise ValueError("Clutter decision history paths must be a collection.")
    if (
        not isinstance(limit, int) or isinstance(limit, bool) or limit < 1
    ):
        raise ValueError("Clutter decision history limit must be a positive integer.")
    normalized_paths = []
    seen_paths = set()
    for raw_path in paths:
        if not isinstance(raw_path, (str, os.PathLike)) or not os.fspath(raw_path).strip():
            raise ValueError("Clutter decision history has an invalid path.")
        path = os.path.normpath(os.path.abspath(os.fspath(raw_path)))
        if path not in seen_paths:
            seen_paths.add(path)
            normalized_paths.append(path)
    if not normalized_paths:
        return {"events": {}, "truncated": False}

    placeholders = ",".join("?" for _ in normalized_paths)
    connection = _asset_index_connection()
    try:
        rows = connection.execute(
            f"""
            SELECT path, file_size, modified_ns, decision, created_at
            FROM bloat_review_decision_history
            WHERE path IN ({placeholders})
            ORDER BY id DESC
            LIMIT ?
            """,
            (*normalized_paths, limit + 1),
        ).fetchall()
    finally:
        connection.close()

    truncated = len(rows) > limit
    events = {}
    for path, size, modified_ns, decision, created_at in rows[:limit]:
        events.setdefault(path, []).append({
            "size": size,
            "modified_ns": modified_ns,
            "decision": decision,
            "created_at": created_at,
        })
    return {"events": events, "truncated": truncated}


def _load_bloat_review_decisions():
    connection = _asset_index_connection()
    try:
        return {
            (row[0], row[1], row[2]): row[3]
            for row in connection.execute(
                "SELECT path, file_size, modified_ns, decision "
                "FROM bloat_review_decisions"
            )
        }
    finally:
        connection.close()

def list_saved_bloat_review_decisions(*, limit=1000, offset=0,
                                      sort_by="path", sort_reverse=False):
    """List existing saved decisions so they can be explicitly removed."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Decision limit must be a positive integer.")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("Decision offset must be a nonnegative integer.")
    if sort_by not in {"path", "file", "decision"} or not isinstance(sort_reverse, bool):
        raise ValueError("Invalid saved decision sort.")
    connection = _asset_index_connection()
    try:
        connection.create_function("decision_filename", 1, os.path.basename)
        column = {
            "path": "path",
            "file": "decision_filename(path)",
            "decision": "CASE WHEN decision = 'keep' THEN 'Keep' ELSE 'Don''t suggest again' END",
        }[sort_by]
        direction = "DESC" if sort_reverse else "ASC"
        rows = connection.execute(
            "SELECT path, file_size, modified_ns, decision FROM bloat_review_decisions "
            f"ORDER BY {column} COLLATE NOCASE {direction}, path COLLATE NOCASE, "
            "path, file_size, modified_ns LIMIT ? OFFSET ?", (limit + 1, offset),
        ).fetchall()
    finally:
        connection.close()
    return {
        "decisions": [
            {"path": path, "size": size, "modified_ns": modified_ns, "decision": decision}
            for path, size, modified_ns, decision in rows[:limit]
        ],
        "truncated": len(rows) > limit,
    }


def clear_bloat_review_decisions(decisions):
    """Remove only selected, unchanged saved decisions, atomically."""
    if not decisions:
        raise ValueError("Select at least one saved decision.")
    connection = _asset_index_connection()
    try:
        with connection:
            for item in decisions:
                cursor = connection.execute(
                    "DELETE FROM bloat_review_decisions "
                    "WHERE path = ? AND file_size = ? AND modified_ns = ? AND decision = ?",
                    (item["path"], item["size"], item["modified_ns"], item["decision"]),
                )
                if cursor.rowcount != 1:
                    raise ValueError("A saved decision changed. Refresh the list and try again.")
    finally:
        connection.close()


def index_asset(
    path, destination, reason, confidence, tags, previous_path=None,
    _connection=None
):
    """Stores classification and tags, optionally migrating an indexed file after a move."""
    tags = set(tags)
    file_stat = os.stat(path)
    normalized_path = os.path.normpath(path)
    normalized_previous_path = (
        os.path.normpath(previous_path) if previous_path else None
    )
    connection = _connection or _asset_index_connection()
    try:
        if normalized_previous_path and normalized_previous_path != normalized_path:
            previous_exists = connection.execute(
                "SELECT 1 FROM assets WHERE path = ?",
                (normalized_previous_path,)
            ).fetchone()
            if previous_exists:
                connection.execute(
                    "INSERT OR IGNORE INTO assets "
                    "SELECT ?, filename, size, modified_time, destination, "
                    "classification_reason, confidence, updated_at "
                    "FROM assets WHERE path = ?",
                    (normalized_path, normalized_previous_path)
                )
                connection.execute(
                    "INSERT OR IGNORE INTO asset_tags (asset_path, tag, enabled, source) "
                    "SELECT ?, tag, enabled, source FROM asset_tags WHERE asset_path = ? "
                    "AND source != 'ableton'",
                    (normalized_path, normalized_previous_path)
                )
                connection.execute(
                    "INSERT OR IGNORE INTO audio_duration_cache "
                    "(path, size, modified_time, duration_seconds) "
                    "SELECT ?, size, modified_time, duration_seconds "
                    "FROM audio_duration_cache WHERE path = ?",
                    (normalized_path, normalized_previous_path),
                )
                connection.execute(
                    "DELETE FROM audio_duration_cache WHERE path = ?",
                    (normalized_previous_path,),
                )
                connection.execute(
                    "DELETE FROM asset_tags WHERE asset_path = ?",
                    (normalized_previous_path,)
                )
                connection.execute(
                    "DELETE FROM assets WHERE path = ?",
                    (normalized_previous_path,)
                )
        connection.execute(
            """
            INSERT INTO assets
                (path, filename, size, modified_time, destination,
                 classification_reason, confidence, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(path) DO UPDATE SET
                filename=excluded.filename,
                size=excluded.size,
                modified_time=excluded.modified_time,
                destination=excluded.destination,
                classification_reason=excluded.classification_reason,
                confidence=excluded.confidence,
                updated_at=excluded.updated_at
            """,
            (normalized_path, os.path.basename(path), file_stat.st_size,
             file_stat.st_mtime, destination, reason, confidence)
        )
        generated_tags = sorted({
            tag for tag in tags
            if tag and (tag.startswith("category:") or tag.startswith("name:"))
        })
        if generated_tags:
            placeholders = ",".join("?" for _tag in generated_tags)
            connection.execute(
                f"DELETE FROM asset_tags WHERE asset_path = ? "
                f"AND source = 'generated' AND tag NOT IN ({placeholders})",
                [normalized_path, *generated_tags]
            )
        else:
            connection.execute(
                "DELETE FROM asset_tags WHERE asset_path = ? AND source = 'generated'",
                (normalized_path,)
            )
        connection.executemany(
            "INSERT OR IGNORE INTO asset_tags "
            "(asset_path, tag, enabled, source) VALUES (?, ?, 1, ?)",
            [
                (normalized_path, tag, "generated")
                for tag in sorted(set(tags))
                if tag and tag.startswith(("category:", "name:"))
            ]
        )
        if "favorite" in tags:
            connection.execute(
                "INSERT INTO asset_tags (asset_path, tag, enabled, source) "
                "VALUES (?, 'favorite', 1, 'collection') "
                "ON CONFLICT(asset_path, tag) DO UPDATE SET enabled = 1, source = 'collection'",
                (normalized_path,)
            )
        if _connection is None:
            connection.commit()
    finally:
        if _connection is None:
            connection.close()

def _prune_missing_assets(connection, library_root):
    """Removes confirmed-missing and AppleDouble metadata records within scope."""
    root = os.path.normpath(library_root)
    if not stat.S_ISDIR(os.stat(root).st_mode):
        raise NotADirectoryError(root)
    root_clause, parameters = _library_root_clause(root)
    paths = connection.execute(
        f"SELECT a.path FROM assets a WHERE {root_clause}", parameters
    ).fetchall()
    missing = []
    for (path,) in paths:
        if ableton_tags.is_metadata_stub(path):
            missing.append((path,))
            continue
        try:
            os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            missing.append((path,))
    connection.executemany(
        "DELETE FROM asset_tags WHERE asset_path = ?", missing
    )
    connection.executemany(
        "DELETE FROM live_catalog_tags WHERE asset_path = ?", missing
    )
    connection.executemany(
        "DELETE FROM live_hidden_tags WHERE asset_path = ?", missing
    )
    connection.executemany(
        "DELETE FROM live_catalog_derived_tags WHERE asset_path = ?", missing
    )
    connection.executemany(
        "DELETE FROM live_catalog_provenance WHERE asset_path = ?", missing
    )
    connection.executemany(
        "DELETE FROM live_catalog_inherited_tags WHERE asset_path = ?", missing
    )
    connection.executemany("DELETE FROM audio_duration_cache WHERE path = ?", missing)
    connection.executemany("DELETE FROM assets WHERE path = ?", missing)
    return len(missing)


def index_existing_library(library_root):
    """Synchronizes supported library files and removes confirmed-missing records."""
    root = os.path.normpath(library_root)
    if not stat.S_ISDIR(os.stat(root).st_mode):
        raise NotADirectoryError(root)
    indexed_count = 0
    scanned_paths = []
    live_assignments = {}
    collection_assignments = {}
    hidden_assignments = {}
    collection_labels = ableton_tags.read_live_collection_labels()
    stack = [root]
    visited = set()
    connection = _asset_index_connection()
    try:
        for ancestor in Path(os.path.abspath(root)).parents:
            for path, metadata in ableton_tags.read_folder_metadata(str(ancestor)).items():
                live_assignments.setdefault(path, set()).update(metadata["tags"])
                collection_assignments.setdefault(path, set()).update(
                    metadata["collection_ids"]
                )
                hidden_assignments.setdefault(path, set()).update(metadata["hidden_tags"])
        existing_assets = {
            row[0]: (row[1], row[2])
            for row in connection.execute(
                "SELECT path, size, modified_time FROM assets"
            )
        }
        while stack:
            current = stack.pop()
            normalized_current = os.path.normpath(current)
            if normalized_current in visited:
                continue
            visited.add(normalized_current)
            folder_metadata = ableton_tags.read_folder_metadata(normalized_current)
            for path, metadata in folder_metadata.items():
                live_assignments.setdefault(path, set()).update(metadata["tags"])
                collection_assignments.setdefault(path, set()).update(
                    metadata["collection_ids"]
                )
                hidden_assignments.setdefault(path, set()).update(metadata["hidden_tags"])
            entries = os.scandir(normalized_current)
            with entries:
                for entry in entries:
                    if ableton_tags.is_metadata_stub(entry.name):
                        continue
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.casefold() not in ignored_directory_names():
                            stack.append(entry.path)
                        continue
                    if not entry.is_file():
                        continue
                    extension = os.path.splitext(entry.name)[1].lower()
                    if extension not in INDEXABLE_SOUND_EXTS:
                        continue
                    file_stat = entry.stat()
                    normalized_path = os.path.normpath(entry.path)
                    indexed_count += 1
                    scanned_paths.append(normalized_path)
                    if existing_assets.get(normalized_path) == (
                        file_stat.st_size, file_stat.st_mtime
                    ):
                        continue
                    destination = os.path.dirname(entry.path)
                    tags = [f"category:{os.path.basename(destination)}"]
                    tags.extend(derive_filename_tags(entry.name))
                    index_asset(
                        entry.path, destination, "existing_library", 1.0,
                        sorted(set(tags)), _connection=connection
                    )
        _sync_live_tag_cache(
            connection, scanned_paths, live_assignments, collection_assignments,
            collection_labels, hidden_assignments,
        )
        _prune_missing_assets(connection, root)
        connection.commit()
        return indexed_count
    finally:
        connection.close()


def _sync_live_tag_cache(
    connection, paths, assignments, collection_assignments, collection_labels, hidden_assignments,
):
    """Rewrites Live-derived cache rows only for sounds whose sidecar values changed.

    A full rescan used to rewrite every sound, holding the write lock for the whole
    scan; unchanged sounds now cost one dictionary comparison instead.
    """
    cached = {}
    for asset_path, tag, enabled, source in connection.execute(
        "SELECT asset_path, tag, enabled, source FROM asset_tags "
        "WHERE source IN ('ableton', 'collection')"
    ):
        entry = cached.setdefault(asset_path, ([], []))
        entry[0 if source == "ableton" else 1].append((tag, enabled))
    hidden_cached = {}
    for asset_path, tag in connection.execute("SELECT asset_path, tag FROM live_hidden_tags"):
        hidden_cached.setdefault(asset_path, []).append(tag)
    for path in paths:
        normalized_path = os.path.normcase(os.path.abspath(path))
        tags = assignments.get(normalized_path, [])
        collection_ids = collection_assignments.get(normalized_path, [])
        collection_tags = {
            _collection_cache_tag(collection_id, collection_labels)
            for collection_id in collection_ids
        }
        if ableton_tags.RED_COLLECTION_ID in collection_ids:
            collection_tags.add("favorite")
        ableton_rows, collection_rows = cached.get(path, ((), ()))
        unchanged = (
            sorted(ableton_rows) == sorted((ableton_tags.CACHE_PREFIX + tag, 1) for tag in tags)
            and sorted(collection_rows) == sorted((tag, 1) for tag in collection_tags)
            and sorted(hidden_cached.get(path, ()))
            == sorted(hidden_assignments.get(normalized_path, ()))
        )
        if not unchanged:
            _cache_ableton_tags(
                connection, path, assignments, collection_assignments,
                collection_labels, hidden_assignments,
            )

def _collection_cache_tag(collection_id, collection_labels):
    label = str(collection_labels.get(collection_id, "")).strip()
    if not label:
        label = f"Collection {collection_id}"
    return "collection:" + label.replace("|", "/")


def _cache_ableton_tags(
    connection, path, assignments, collection_assignments=None, collection_labels=None,
    hidden_assignments=None,
):
    """Replaces Live keyword and Collection cache rows; sidecars remain authoritative."""
    collection_assignments = collection_assignments or {}
    collection_labels = collection_labels or {}
    normalized_path = os.path.normcase(os.path.abspath(path))
    connection.execute(
        "DELETE FROM asset_tags WHERE asset_path = ? AND source = 'ableton'", (path,)
    )
    connection.execute(
        "DELETE FROM asset_tags WHERE asset_path = ? AND source = 'collection'", (path,)
    )
    tags = assignments.get(normalized_path, [])
    connection.executemany(
        "INSERT INTO asset_tags (asset_path, tag, enabled, source) "
        "VALUES (?, ?, 1, 'ableton')",
        [(path, ableton_tags.CACHE_PREFIX + tag) for tag in tags]
    )
    collection_ids = collection_assignments.get(normalized_path, [])
    collection_tags = {
        _collection_cache_tag(collection_id, collection_labels)
        for collection_id in collection_ids
    }
    if ableton_tags.RED_COLLECTION_ID in collection_ids:
        collection_tags.add("favorite")
    connection.executemany(
        "INSERT INTO asset_tags (asset_path, tag, enabled, source) "
        "VALUES (?, ?, 1, 'collection') "
        "ON CONFLICT(asset_path, tag) DO UPDATE SET enabled = 1, source = 'collection'",
        [(path, tag) for tag in sorted(collection_tags)]
    )
    if hidden_assignments is not None:
        _cache_hidden_tags(connection, path, hidden_assignments.get(normalized_path, ()))


def _cache_hidden_tags(connection, path, hidden):
    connection.execute("DELETE FROM live_hidden_tags WHERE asset_path = ?", (path,))
    connection.executemany(
        "INSERT INTO live_hidden_tags (asset_path, tag) VALUES (?, ?)",
        [(path, tag) for tag in hidden],
    )


def _cache_single_asset_live_metadata(connection, path):
    normalized_path = os.path.normcase(os.path.abspath(path))
    metadata = ableton_tags.read_sample_metadata([path])[normalized_path]
    _cache_ableton_tags(
        connection, os.path.normpath(path),
        {normalized_path: metadata["tags"]},
        {normalized_path: metadata["collection_ids"]},
        ableton_tags.read_live_collection_labels(),
        {normalized_path: metadata["hidden_tags"]},
    )


def refresh_live_tag_cache(paths):
    """Refreshes only Live-derived rows after an explicit sidecar operation."""
    paths = tuple(paths)
    metadata = ableton_tags.read_sample_metadata(paths)
    assignments = {
        path: record["tags"] for path, record in metadata.items()
    }
    collection_assignments = {
        path: record["collection_ids"] for path, record in metadata.items()
    }
    hidden_assignments = {path: record["hidden_tags"] for path, record in metadata.items()}
    collection_labels = ableton_tags.read_live_collection_labels()
    connection = _asset_index_connection()
    try:
        for path in paths:
            if connection.execute(
                "SELECT 1 FROM assets WHERE path = ?", (os.path.normpath(path),)
            ).fetchone() is None:
                raise ValueError(f"Sound is no longer indexed: {path}")
            _cache_ableton_tags(
                connection, os.path.normpath(path), assignments,
                collection_assignments, collection_labels, hidden_assignments,
            )
        connection.commit()
    finally:
        connection.close()

def get_indexed_asset(path, *, _connection=None):
    """Returns one indexed asset with its visible tags, or None when not indexed."""
    connection = _connection if _connection is not None else _asset_index_connection()
    try:
        asset = connection.execute(
            "SELECT path, filename, size, modified_time, destination, "
            "classification_reason, confidence, updated_at FROM assets WHERE path = ?",
            (os.path.normpath(path),)
        ).fetchone()
        if asset is None:
            return None
        tag_rows = [
            row for row in connection.execute(
                "SELECT tag, enabled, source FROM visible_asset_tags WHERE asset_path = ? ORDER BY tag",
                (os.path.normpath(path),)
            )
        ]
        tags = [
            row[0] for row in tag_rows if row[1]
        ]
        disabled_tags = [
            row[0] for row in tag_rows if not row[1]
        ]
        return {
            "path": asset[0], "filename": asset[1], "size": asset[2],
            "modified_time": asset[3], "destination": asset[4],
            "reason": asset[5], "confidence": asset[6],
            "updated_at": asset[7], "tags": tags, "disabled_tags": disabled_tags,
            "ableton_tags": [
                row[0][len(ableton_tags.CACHE_PREFIX):] for row in tag_rows
                if row[1] and row[2] == "ableton"
            ],
            "collection_tags": [
                row[0][len("collection:"):] for row in tag_rows
                if row[1] and row[2] == "collection" and row[0].startswith("collection:")
            ]
        }
    finally:
        if _connection is None:
            connection.close()

def get_asset_tags(path):
    """Returns active classification, Live and favorite tags; legacy app tags stay dormant."""
    connection = _asset_index_connection()
    try:
        return [
            row[0] for row in connection.execute(
                "SELECT tag FROM visible_asset_tags WHERE asset_path = ? AND enabled = 1 "
                "AND source != 'live_catalog' ORDER BY tag",
                (os.path.normpath(path),)
            )
        ]
    finally:
        connection.close()

def _snapshot_indexed_asset(path):
    """Includes dormant rows only for lossless recovery, never for classification or display."""
    snapshot = get_indexed_asset(path)
    if snapshot is not None:
        connection = _asset_index_connection()
        try:
            snapshot["stored_tags"] = connection.execute(
                "SELECT tag, enabled, source FROM asset_tags WHERE asset_path = ? ORDER BY tag",
                (os.path.normpath(path),),
            ).fetchall()
        finally:
            connection.close()
    return snapshot

def get_all_indexed_asset_tags():
    """Loads enabled indexed tags once for a sorter run."""
    connection = _asset_index_connection()
    try:
        tags_by_path = {}
        for asset_path, tag in connection.execute(
            "SELECT asset_path, tag FROM visible_asset_tags "
            "WHERE enabled = 1 AND source != 'live_catalog' ORDER BY asset_path, tag"
        ):
            tags_by_path.setdefault(asset_path, []).append(tag)
        return tags_by_path
    finally:
        connection.close()

def _read_routing_tags():
    """Read routing inputs without creating, migrating or updating the index."""
    return _read_routing_index()[0]


def _read_routing_index():
    """Snapshot routing tags and approved sound placements without changing the index."""
    path = Path(ASSET_INDEX_FILE).absolute()
    if not path.exists():
        return {}, {}, {}
    snapshot = None
    connection = None
    try:
        with path.open("rb") as stream:
            wal_mode = stream.read(20)[18:20] == b"\x02\x02"
        if wal_mode:
            # Even mode=ro creates WAL bookkeeping in the original directory.
            wal = Path(str(path) + "-wal")
            for attempt in range(5):
                snapshot = tempfile.TemporaryDirectory(prefix="alm-routing-index-")
                try:
                    inputs = [path] + ([wal] if wal.exists() else [])
                    identities = {item: _file_identity(item) for item in inputs}
                    unchanged = True
                    for item in inputs:
                        copied = Path(snapshot.name) / item.name
                        shutil.copyfile(item, copied)
                        if _file_identity(copied)["sha256"] != identities[item]["sha256"]:
                            unchanged = False
                            break
                    if unchanged:
                        unchanged = wal.exists() == (wal in identities) and all(
                            _file_identity(item) == identity for item, identity in identities.items()
                        )
                    if unchanged:
                        break
                    snapshot.cleanup()
                    snapshot = None
                    if attempt == 4:
                        raise ValueError("Routing index changed while taking a read-only snapshot. Retry.")
                except (FileNotFoundError, PermissionError) as error:
                    if not error.filename or os.path.normcase(os.path.abspath(error.filename)) != os.path.normcase(str(wal)):
                        raise
                    snapshot.cleanup()
                    snapshot = None
                    if attempt == 4 and isinstance(error, PermissionError):
                        raise
                    if attempt == 4:
                        raise ValueError("Routing index changed while taking a read-only snapshot. Retry.") from error
                time.sleep(0.025 * (2 ** attempt))
            path = Path(snapshot.name) / path.name
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "asset_tags" not in tables:
            raise ValueError("Existing index has no asset_tags table; repair it before previewing.")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(asset_tags)")}
        if not {"asset_path", "tag"} <= columns:
            raise ValueError("Existing index has an unsupported tag schema.")
        filters = []
        if "enabled" in columns:
            filters.append("enabled = 1")
        if "source" in columns:
            filters.append("source IN ('generated', 'ableton', 'collection')")
        query = "SELECT asset_path, tag FROM asset_tags"
        if filters:
            query += " WHERE " + " AND ".join(filters)
        result = {}
        for asset_path, tag in connection.execute(query + " ORDER BY asset_path, tag"):
            result.setdefault(asset_path, []).append(tag)
        reviewed = {}
        classifications = {}
        if "assets" in tables:
            for asset_path, size, modified, destination, reason, confidence in connection.execute(
                "SELECT path, size, modified_time, destination, classification_reason, confidence FROM assets"
            ):
                key = os.path.normcase(os.path.abspath(asset_path))
                classifications[key] = (reason, confidence)
                if reason in {"reviewed_sound_match", "reviewed_sound_type"}:
                    reviewed[key] = (size, modified, os.path.normcase(os.path.abspath(destination)))
        return result, reviewed, classifications
    finally:
        if connection is not None:
            connection.close()
        if snapshot is not None:
            snapshot.cleanup()

def _parse_asset_search(search_text):
    """Splits simple browser syntax into positive and negative search constraints."""
    parsed = {"terms": [], "excluded_terms": [], "tags": [], "excluded_tags": [],
              "types": [], "bpms": [], "keys": [], "reasons": [],
              "excluded_types": [], "excluded_bpms": [], "excluded_keys": [],
              "excluded_reasons": [],
              "any_tags": [], "related_tags": [], "live_states": [], "missing_groups": []}
    for raw_token in re.findall(r'"[^"]+"|\S+', search_text.casefold()):
        token = raw_token.strip('"')
        excluded = token.startswith("-")
        if excluded:
            token = token[1:]
        if not token:
            continue
        name, separator, value = token.partition(":")
        target = None
        if separator and name in {"anytag", "relatedtag", "live", "missing-group"}:
            if excluded or not value:
                raise ValueError(f"Invalid discovery filter: {raw_token}")
            if name == "live" and value not in {"none", "tagged"}:
                raise ValueError("Use live:none or live:tagged.")
            if name == "relatedtag" and not value.startswith(ableton_tags.CACHE_PREFIX):
                raise ValueError("Related sound filters require a Live tag.")
            if name == "relatedtag":
                value = value.casefold()
            parsed[{
                "anytag": "any_tags", "relatedtag": "related_tags",
                "live": "live_states", "missing-group": "missing_groups",
            }[name]].append(value)
            continue
        if separator and name in {"tag", "type", "bpm", "key", "reason"}:
            target = {
                "tag": "tags", "type": "types", "bpm": "bpms",
                "key": "keys", "reason": "reasons"
            }[name]
        if target:
            (parsed[f"excluded_{target}"] if excluded else parsed[target]).append(value)
        else:
            parsed["excluded_terms" if excluded else "terms"].append(token)
    return parsed


def _discovery_clauses(parsed):
    """Shared predicates for results, counts, selection snapshots, and tag facets."""
    clauses, parameters = [], []
    if parsed["any_tags"]:
        clause, values = _visible_tag_exists(
            "alm_casefold({tag}) IN (" + ",".join("?" for _tag in parsed["any_tags"]) + ")",
            parsed["any_tags"],
        )
        clauses.append(clause)
        parameters.extend(values)
    if parsed["related_tags"]:
        clauses.append(
            "EXISTS (SELECT 1 FROM visible_asset_tags sr WHERE sr.asset_path = a.path "
            "AND sr.enabled = 1 AND sr.source IN ('ableton', 'live_catalog') "
            "AND alm_casefold(sr.tag) IN ("
            + ",".join("?" for _tag in parsed["related_tags"]) + ") "
            "AND NOT EXISTS (SELECT 1 FROM live_hidden_tags h JOIN asset_tags m "
            "ON m.asset_path = h.asset_path AND m.source = 'ableton' AND m.enabled = 1 "
            "AND m.tag = 'ableton:' || h.tag "
            "WHERE h.asset_path = sr.asset_path AND m.tag = sr.tag))"
        )
        parameters.extend(parsed["related_tags"])
    for state in parsed["live_states"]:
        # Catalog rows use source 'live_catalog', so the base view is equivalent here.
        clauses.append(
            ("NOT " if state == "none" else "")
            + "EXISTS (SELECT 1 FROM main.visible_asset_tags sl WHERE sl.asset_path = a.path "
            "AND sl.enabled = 1 AND sl.source = 'ableton')"
        )
    for group in parsed["missing_groups"]:
        if "|" in group or not group.strip():
            raise ValueError("Missing-group filters require a single Live group name.")
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM main.visible_asset_tags sg WHERE sg.asset_path = a.path "
            "AND sg.enabled = 1 AND sg.source = 'ableton' "
            "AND SUBSTR(alm_casefold(sg.tag), 1, ?) = ?)"
        )
        prefix = ableton_tags.CACHE_PREFIX + group + "|"
        parameters.extend([len(prefix), prefix])
    return clauses, parameters


def _asset_structured_value_clause(value, *, midi_file=False):
    if midi_file and value == "midi":
        return "(LOWER(a.path) LIKE '%.mid' OR LOWER(a.path) LIKE '%.midi')", []
    pattern = f"%{value}%"
    tag_clause, tag_parameters = _visible_tag_exists("alm_casefold({tag}) LIKE ?", [pattern])
    return (
        f"(alm_casefold(a.path) LIKE ? OR alm_casefold(a.destination) LIKE ? OR {tag_clause})",
        [pattern, pattern] + tag_parameters,
    )


def _structured_asset_clauses(parsed):
    clauses, parameters = [], []
    for prefix in ("", "excluded_"):
        for field in ("types", "bpms", "keys"):
            for value in parsed[f"{prefix}{field}"]:
                exact = _key_filter_clause(value) if field == "keys" else None
                clause, values = exact or _asset_structured_value_clause(
                    value, midi_file=field == "types")
                clauses.append(("NOT " if prefix else "") + clause)
                parameters.extend(values)
        for reason in parsed[f"{prefix}reasons"]:
            clauses.append(f"alm_casefold(a.classification_reason) {'!=' if prefix else '='} ?")
            parameters.append(reason)
    return clauses, parameters


def _asset_text_clauses(parsed):
    clauses, parameters = [], []
    for prefix in ("", "excluded_"):
        for term in parsed[f"{prefix}terms"]:
            pattern = f"%{term}%"
            tag_clause, tag_parameters = _visible_tag_exists("alm_casefold({tag}) LIKE ?", [pattern])
            clause = (
                "(alm_casefold(a.filename) LIKE ? OR alm_casefold(a.path) LIKE ? OR "
                f"alm_casefold(a.destination) LIKE ? OR {tag_clause})"
            )
            clauses.append(("NOT " if prefix else "") + clause)
            parameters.extend([pattern, pattern, pattern] + tag_parameters)
        for tag in parsed[f"{prefix}tags"]:
            tag_clause, tag_parameters = _visible_tag_exists("alm_casefold({tag}) = ?", [tag])
            clauses.append(("NOT " if prefix else "") + tag_clause)
            parameters.extend(tag_parameters)
    return clauses, parameters


def _library_root_clause(root_path, column="a.path"):
    """Returns a parameterized clause restricting paths to one directory tree."""
    if not root_path:
        return "", []
    normalized_root = os.path.normcase(os.path.normpath(root_path))
    prefix = os.path.join(normalized_root, "")
    escaped_prefix = prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return (
        f"(LOWER({column}) = LOWER(?) OR LOWER({column}) LIKE LOWER(?) ESCAPE '!')",
        [normalized_root, f"{escaped_prefix}%"],
    )


def _asset_scope_clause(library_root, exclude_path):
    root_clause, parameters = _library_root_clause(library_root)
    if exclude_path is not None:
        if not os.fspath(exclude_path):
            raise ValueError("An excluded sound path cannot be empty.")
        root_clause = f"{root_clause} AND a.path != ?" if root_clause else "a.path != ?"
        parameters.append(os.path.normpath(exclude_path))
    return root_clause, parameters


def refresh_live_catalog_tags(library_root, database, *, cancel=None):
    """Replace this library's read-only catalog snapshot atomically."""
    import live_catalog
    import live_tag_sync

    if not os.path.isdir(library_root):
        raise NotADirectoryError("The configured User Library is unavailable.")
    if not os.path.isfile(database):
        raise FileNotFoundError("The selected Live catalog is unavailable.")

    def check_cancel():
        if cancel is not None and cancel():
            raise live_catalog.CatalogCancelled()

    samples = live_catalog.read_catalog(database, cancel=cancel)
    check_cancel()
    connection = _asset_index_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        paths, folders = live_tag_sync._scope(connection, library_root)
        if not paths:
            return 0
        import ableton_tags
        sidecars = live_tag_sync._fingerprint(paths, folders)
        check_cancel()
        metadata = ableton_tags.read_sample_metadata(paths)
        check_cancel()
        indexed = {}
        for path in paths:
            key = os.path.normcase(os.path.abspath(path))
            if key in indexed and indexed[key] != path:
                raise ValueError("The library index contains ambiguous paths; catalog tags were not changed.")
            indexed[key] = path
        rows = set()
        derived_rows = set()
        inherited_rows = set()
        matched = set()
        for index, sample in enumerate(samples):
            if index % 1024 == 0:
                check_cancel()
            path = indexed.get(os.path.normcase(os.path.abspath(sample.path)))
            if path is None:
                continue
            matched.add(path)
            for tag in sample.non_auto + sample.automatic + sample.factory + sample.additional:
                rows.add((path, LIVE_CATALOG_TAG_PREFIX + tag))
            derived = set(sample.automatic + sample.factory)
            derived.update(
                detail[6:] for detail in sample.metadata_details
                if detail.startswith(("CKey: ", "IKey: "))
            )
            for tag in derived:
                derived_rows.add((path, LIVE_CATALOG_TAG_PREFIX + tag))
            for detail in sample.metadata_details:
                if detail.startswith("IKey: "):
                    inherited_rows.add((path, LIVE_CATALOG_TAG_PREFIX + detail[6:]))
        if paths and not matched:
            raise ValueError(
                "No indexed sounds matched this Live catalog. Check the selected database and library location."
            )
        check_cancel()
        clause, parameters = _library_root_clause(library_root, "asset_path")
        connection.execute(f"DELETE FROM live_catalog_tags WHERE {clause}", parameters)
        connection.execute(f"DELETE FROM live_catalog_derived_tags WHERE {clause}", parameters)
        connection.execute(f"DELETE FROM live_catalog_provenance WHERE {clause}", parameters)
        connection.execute(f"DELETE FROM live_catalog_inherited_tags WHERE {clause}", parameters)
        for path in paths:
            _cache_hidden_tags(
                connection, path,
                metadata[os.path.normcase(os.path.abspath(path))]["hidden_tags"],
            )
        rows = iter(rows)
        while True:
            batch = list(itertools.islice(rows, 1000))
            if not batch:
                break
            check_cancel()
            connection.executemany(
                "INSERT INTO live_catalog_tags (asset_path, tag) VALUES (?, ?)", batch
            )
        derived_rows = list(derived_rows)
        for start in range(0, len(derived_rows), 1000):
            check_cancel()
            connection.executemany(
                "INSERT INTO live_catalog_derived_tags (asset_path, tag) VALUES (?, ?)",
                derived_rows[start:start + 1000],
            )
        connection.executemany(
            "INSERT INTO live_catalog_provenance (asset_path) VALUES (?)",
            ((path,) for path in matched),
        )
        connection.executemany(
            "INSERT INTO live_catalog_inherited_tags (asset_path, tag) VALUES (?, ?)",
            inherited_rows,
        )
        check_cancel()
        if live_tag_sync._fingerprint(paths, folders) != sidecars:
            raise ValueError("Live metadata changed during catalog refresh; cached tags retained.")
        check_cancel()
        connection.commit()
        return len(matched)
    finally:
        connection.close()


def _asset_rows_with_tags(connection, rows, paths_only=False, include_durations=False):
    if paths_only:
        return list(dict.fromkeys(row[0] for row in rows))
    paths = [row[0] for row in rows]
    tags_by_path = {path: [] for path in paths}
    durations = {}
    for start in range(0, len(paths), 500):
        batch = paths[start:start + 500]
        placeholders = ",".join("?" for _ in batch)
        # Path-first ordering keeps each asset's tags sorted while allowing
        # SQLite to use the path index instead of scanning all enabled tags.
        tag_rows = connection.execute(
            f"SELECT asset_path, tag FROM visible_asset_tags "
            f"WHERE enabled = 1 AND asset_path IN ({placeholders}) ORDER BY asset_path, tag",
            batch
        ).fetchall()
        for path, tag in tag_rows:
            tags_by_path[path].append(tag)
        if include_durations:
            durations.update(connection.execute(
                f"SELECT d.path, d.duration_seconds FROM audio_duration_cache d "
                f"JOIN assets a ON a.path = d.path AND a.size = d.size "
                f"AND a.modified_time = d.modified_time "
                f"WHERE d.path IN ({placeholders})", batch,
            ).fetchall())
    return [
        {
            "path": path, "filename": filename, "destination": destination,
            "reason": reason, "confidence": confidence,
            "tags": tags_by_path[path],
            **({"duration_seconds": durations.get(path)} if include_durations else {}),
        }
        for path, filename, destination, reason, confidence in rows
    ]


def live_sound_types(paths, cancel=None):
    """Map each path to the single sound type its visible Live tags name (e.g. "Kicks"), when they agree.

    Read-only; paths without Live tags, or whose tags name several types, are left out.
    """
    paths = list(dict.fromkeys(paths))
    if not paths or not os.path.exists(ASSET_INDEX_FILE):
        return {}
    prefix = ableton_tags.CACHE_PREFIX
    tags_by_path = {}
    connection = _asset_index_connection()
    try:
        for start in range(0, len(paths), 500):
            if cancel and cancel():
                raise InterruptedError("Live sound types cancelled")
            batch = paths[start:start + 500]
            placeholders = ",".join("?" for _ in batch)
            for path, tag in connection.execute(
                f"SELECT asset_path, tag FROM visible_asset_tags WHERE enabled = 1 "
                f"AND tag LIKE 'ableton:%' AND asset_path IN ({placeholders})", batch,
            ):
                tags_by_path.setdefault(path, []).append(tag[len(prefix):])
    except sqlite3.Error:
        return {}
    finally:
        connection.close()
    types = {}
    for path, tags in tags_by_path.items():
        sound_type = tag_evidence.interpret_manual_tags(tags).sound_type
        if sound_type:
            types[path] = sound_type
    return types

def list_indexed_assets(
    search_text="", tag_filter="", favorites_only=False, limit=250, offset=0,
    library_root=None, count_only=False, paths_only=False, *,
    sort_by="filename", sort_reverse=False, include_durations=False, exclude_path=None,
):
    """Returns indexed assets; exclude_path removes an exact indexed path before paging."""
    if sort_by not in {"filename", "folder", "duration", "fingerprint"} or not isinstance(sort_reverse, bool):
        raise ValueError("Invalid library sort.")
    connection = _asset_index_connection()
    try:
        sort_column = "a.filename"
        if sort_by == "fingerprint":
            import sound_match

            # Read stored fingerprints in SQL; a Python check per row is ~5x slower on large libraries.
            unmarked_sql = "1"
            fingerprints = sound_match.database_path()
            if os.path.exists(fingerprints):
                try:
                    connection.execute("ATTACH DATABASE ? AS browser_fingerprints", (fingerprints,))
                    if connection.execute(
                        "SELECT 1 FROM browser_fingerprints.sqlite_master "
                        "WHERE type = 'table' AND name = 'fingerprints'"
                    ).fetchone():
                        unmarked_sql = "a.path NOT IN (SELECT path FROM browser_fingerprints.fingerprints)"
                except sqlite3.Error:
                    pass
            # Favorites sort ahead of fingerprinted sounds. Spellings come from the index and are
            # quoted as literals so every query shape below can reuse order_sql without parameters.
            spellings = [
                row[0] for row in connection.execute(
                    f"SELECT tag FROM ({_distinct_tags_sql('main.asset_tags', 'enabled = 1')}) "
                    "WHERE LOWER(TRIM(tag)) = 'favorite'"
                )
            ]
            not_favorite_sql = ""
            if spellings:
                quoted = ", ".join("'" + tag.replace("'", "''") + "'" for tag in spellings)
                not_favorite_sql = (
                    "(a.path NOT IN (SELECT asset_path FROM main.visible_asset_tags "
                    f"WHERE enabled = 1 AND tag IN ({quoted}))) "
                )
        if sort_by == "folder":
            # Libraries hold far fewer folders than sounds; caching avoids a relpath per row.
            folder_labels = {}

            def display_folder(destination):
                label = folder_labels.get(destination)
                if label is None:
                    if not library_root:
                        label = destination
                    else:
                        relative = os.path.relpath(destination, library_root)
                        label = "User Library" if relative == "." else relative
                    folder_labels[destination] = label
                return label
            connection.create_function("browser_folder", 1, display_folder, deterministic=True)
            sort_column = "browser_folder(a.destination)"
        direction = "DESC" if sort_reverse else "ASC"
        order_join = ""
        if sort_by == "duration":
            # One join per row is ~5x faster than evaluating a lookup twice in ORDER BY.
            order_join = (
                " LEFT JOIN audio_duration_cache dsort ON dsort.path = a.path "
                "AND dsort.size = a.size AND dsort.modified_time = a.modified_time"
            )
            order_sql = (
                f"dsort.duration_seconds IS NULL, dsort.duration_seconds {direction}, "
                "a.path COLLATE NOCASE, a.path"
            )
        elif sort_by == "fingerprint":
            # Favorites, then fingerprinted sounds, first (^) or last (v); names stay A-Z within each group.
            # Without Favorites the term is left out: SQLite reads ORDER BY (1) as "result column 1".
            order_sql = (
                (f"{not_favorite_sql}{direction}, " if not_favorite_sql else "")
                + f"({unmarked_sql}) {direction}, "
                "a.filename COLLATE NOCASE, a.path COLLATE NOCASE, a.path"
            )
        else:
            order_sql = f"{sort_column} COLLATE NOCASE {direction}, a.path COLLATE NOCASE, a.path"
        tag_source, tag_source_parameters = (
            _tag_filter_source(connection, tag_filter) if tag_filter.strip() else ("", [])
        )
        favorite_source, favorite_source_parameters = (
            _tag_filter_source(connection, "favorite", catalog=False) if favorites_only else ("", [])
        )
        clauses = []
        parameters = []
        root_clause, root_parameters = _asset_scope_clause(library_root, exclude_path)
        if root_clause:
            clauses.append(root_clause)
            parameters.extend(root_parameters)
        extension_clauses = _SOUND_SUFFIX_SQL
        clauses.append(f"({extension_clauses})")
        parameters.extend(_SOUND_SUFFIX_PARAMS)
        parsed = _parse_asset_search(search_text)
        discovery_clauses, discovery_parameters = _discovery_clauses(parsed)
        clauses.extend(discovery_clauses)
        parameters.extend(discovery_parameters)
        simple_collection = (
            not discovery_clauses
            and
            not parsed["terms"] and not parsed["excluded_terms"]
            and not parsed["tags"] and not parsed["excluded_tags"]
            and not parsed["bpms"] and not parsed["keys"]
            and not parsed["reasons"] and not parsed["excluded_types"]
            and not parsed["excluded_bpms"] and not parsed["excluded_keys"]
            and not parsed["excluded_reasons"] and len(parsed["types"]) == 1
            and not favorites_only and not tag_filter.strip()
        )
        if simple_collection:
            collection_type = parsed["types"][0]
            collection_clause, collection_parameters = (
                _asset_structured_value_clause(collection_type, midi_file=True)
                if collection_type in {"midi", "loop", "one-shot"} else ("", [])
            )
            if collection_clause:
                where_sql = (
                    f"{root_clause + ' AND ' if root_clause else ''}"
                    f"({extension_clauses}) AND ({collection_clause})"
                )
                query_parameters = (
                    root_parameters
                    + list(_SOUND_SUFFIX_PARAMS)
                    + collection_parameters
                )
                if count_only:
                    return connection.execute(
                        f"SELECT COUNT(*) FROM assets a WHERE {where_sql}",
                        query_parameters
                    ).fetchone()[0]
                rows = connection.execute(
                    f"""
                    SELECT a.path, a.filename, a.destination,
                           a.classification_reason, a.confidence
                    FROM assets a{order_join}
                    WHERE {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                    """,
                    query_parameters + [limit, offset]
                ).fetchall()
                return _asset_rows_with_tags(connection, rows, paths_only, include_durations)
        combined_collection_tag = (
            not discovery_clauses
            and
            bool(tag_filter.strip())
            and not favorites_only
            and not parsed["terms"] and not parsed["excluded_terms"]
            and not parsed["tags"] and not parsed["excluded_tags"]
            and not parsed["bpms"] and not parsed["keys"]
            and not parsed["reasons"] and not parsed["excluded_types"]
            and not parsed["excluded_bpms"] and not parsed["excluded_keys"]
            and not parsed["excluded_reasons"] and len(parsed["types"]) == 1
        )
        if combined_collection_tag:
            collection_type = parsed["types"][0]
            collection_clause, collection_parameters = (
                _asset_structured_value_clause(collection_type, midi_file=True)
                if collection_type in {"midi", "loop", "one-shot"} else ("", [])
            )
            if collection_clause:
                where_sql = (
                    f"{root_clause + ' AND ' if root_clause else ''}"
                    f"({extension_clauses}) AND ({collection_clause})"
                )
                query_parameters = (
                    list(tag_source_parameters)
                    + root_parameters
                    + list(_SOUND_SUFFIX_PARAMS)
                    + collection_parameters
                )
                if count_only:
                    return connection.execute(
                        f"""
                        SELECT COUNT(*) FROM assets a
                        JOIN {tag_source} tf ON tf.asset_path = a.path
                        WHERE {where_sql}
                        """,
                        query_parameters
                    ).fetchone()[0]
                rows = connection.execute(
                    f"""
                    SELECT a.path, a.filename, a.destination,
                           a.classification_reason, a.confidence
                    FROM assets a
                    JOIN {tag_source} tf ON tf.asset_path = a.path{order_join}
                    WHERE {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                    """,
                    query_parameters + [limit, offset]
                ).fetchall()
                return _asset_rows_with_tags(connection, rows, paths_only, include_durations)
        simple_tag_filter = (
            not search_text.strip() and bool(tag_filter.strip())
            and not favorites_only
        )
        if simple_tag_filter:
            where_sql = (
                f"{root_clause + ' AND ' if root_clause else ''}"
                f"({extension_clauses})"
            )
            query_parameters = (
                list(tag_source_parameters)
                + root_parameters
                + list(_SOUND_SUFFIX_PARAMS)
            )
            if count_only:
                return connection.execute(
                    f"""
                    SELECT COUNT(*) FROM assets a
                    JOIN {tag_source} tf ON tf.asset_path = a.path
                    WHERE {where_sql}
                    """,
                    query_parameters
                ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT a.path, a.filename, a.destination,
                       a.classification_reason, a.confidence
                FROM assets a
                JOIN {tag_source} tf ON tf.asset_path = a.path{order_join}
                WHERE {root_clause + ' AND ' if root_clause else ''}
                      ({extension_clauses})
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                query_parameters
                + [limit, offset]
            ).fetchall()
            return _asset_rows_with_tags(connection, rows, paths_only, include_durations)
        simple_favorites_filter = (
            not search_text.strip() and not tag_filter.strip()
            and favorites_only
        )
        if simple_favorites_filter:
            where_sql = (
                f"{root_clause + ' AND ' if root_clause else ''}"
                f"({extension_clauses})"
            )
            query_parameters = (
                list(favorite_source_parameters)
                + root_parameters
                + list(_SOUND_SUFFIX_PARAMS)
            )
            if count_only:
                return connection.execute(
                    f"""
                    SELECT COUNT(*) FROM assets a
                    JOIN {favorite_source} tf ON tf.asset_path = a.path
                    WHERE {where_sql}
                    """,
                    query_parameters
                ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT a.path, a.filename, a.destination,
                       a.classification_reason, a.confidence
                FROM assets a
                JOIN {favorite_source} tf ON tf.asset_path = a.path{order_join}
                WHERE {root_clause + ' AND ' if root_clause else ''}
                      ({extension_clauses})
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                query_parameters
                + [limit, offset]
            ).fetchall()
            return _asset_rows_with_tags(connection, rows, paths_only, include_durations)
        simple_browser_query = not (
            parsed["terms"] or parsed["excluded_terms"] or parsed["tags"]
            or parsed["excluded_tags"] or parsed["types"] or parsed["bpms"]
            or parsed["keys"] or parsed["reasons"] or parsed["excluded_types"]
            or parsed["excluded_bpms"] or parsed["excluded_keys"]
            or parsed["excluded_reasons"] or tag_filter.strip()
            or favorites_only or discovery_clauses
        )
        if simple_browser_query:
            if count_only:
                return connection.execute(
                    f"SELECT COUNT(*) FROM assets a WHERE "
                    f"{root_clause + ' AND ' if root_clause else ''}({extension_clauses})",
                    root_parameters + list(_SOUND_SUFFIX_PARAMS),
                ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT a.path, a.filename, a.destination, a.classification_reason,
                       a.confidence
                FROM assets a{order_join}
                WHERE {root_clause + ' AND ' if root_clause else ''}
                      ({extension_clauses})
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                root_parameters
                + list(_SOUND_SUFFIX_PARAMS)
                + [limit, offset]
            ).fetchall()
            return _asset_rows_with_tags(connection, rows, paths_only, include_durations)
        text_clauses, text_parameters = _asset_text_clauses(parsed)
        clauses.extend(text_clauses)
        parameters.extend(text_parameters)
        structured_clauses, structured_parameters = _structured_asset_clauses(parsed)
        clauses.extend(structured_clauses)
        parameters.extend(structured_parameters)
        tag_join = ""
        tag_join_parameters = []
        if tag_filter.strip():
            tag_join += (
                f" JOIN {tag_source} tf ON tf.asset_path = a.path"
            )
            tag_join_parameters.extend(tag_source_parameters)
        if favorites_only:
            tag_join += (
                f" JOIN {favorite_source} tfav ON tfav.asset_path = a.path"
            )
            tag_join_parameters.extend(favorite_source_parameters)
        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        if count_only:
            return connection.execute(
                f"SELECT COUNT(*) FROM assets a{tag_join} {where_clause}",
                tag_join_parameters + parameters
            ).fetchone()[0]
        rows = connection.execute(
            f"""
            SELECT a.path, a.filename, a.destination, a.classification_reason,
                   a.confidence
            FROM assets a
            {tag_join}{order_join}
            {where_clause}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            tag_join_parameters + parameters + [limit, offset]
        ).fetchall()
        return _asset_rows_with_tags(connection, rows, paths_only, include_durations)
    finally:
        connection.close()

def summarize_asset_selection(paths):
    """Aggregates cached assignments in bounded queries, rejecting stale selections."""
    paths = list(dict.fromkeys(os.path.normpath(path) for path in paths))
    live_counts = Counter()
    manual_live_counts = Counter()
    conflicting_live_counts = Counter()
    generated_counts = Counter()
    collection_counts = Counter()
    connection = _asset_index_connection()
    try:
        connection.execute("BEGIN")
        for start in range(0, len(paths), 500):
            batch = paths[start:start + 500]
            placeholders = ",".join("?" for _path in batch)
            indexed = {
                row[0] for row in connection.execute(
                    f"SELECT path FROM assets WHERE path IN ({placeholders})", batch
                )
            }
            missing = set(batch) - indexed
            if missing:
                raise ValueError(f"Selection is out of date; sound no longer indexed: {sorted(missing)[0]}")
            for tag, source, count in connection.execute(
                f"SELECT tag, source, COUNT(*) FROM visible_asset_tags "
                f"WHERE enabled = 1 AND asset_path IN ({placeholders}) GROUP BY tag, source",
                batch
            ):
                if source == "ableton":
                    hierarchy = tag[len(ableton_tags.CACHE_PREFIX):]
                    live_counts[hierarchy] += count
                    manual_live_counts[hierarchy] += count
                elif source == "generated":
                    generated_counts[tag] += count
                elif source == "collection" and tag.startswith("collection:"):
                    collection_counts[tag[len("collection:"):]] += count
                elif source == "live_catalog":
                    live_counts[tag[len(ableton_tags.CACHE_PREFIX):]] += count
            for tag, count in connection.execute(
                f"SELECT h.tag, COUNT(*) FROM live_hidden_tags h JOIN asset_tags a "
                "ON a.asset_path = h.asset_path AND a.tag = 'ableton:' || h.tag "
                "AND a.source = 'ableton' AND a.enabled = 1 "
                f"WHERE h.asset_path IN ({placeholders}) GROUP BY h.tag",
                batch,
            ):
                conflicting_live_counts[tag] += count
        return {
            "live_counts": dict(live_counts),
            "manual_live_counts": dict(manual_live_counts),
            "conflicting_live_counts": dict(conflicting_live_counts),
            "generated_counts": dict(generated_counts),
            "collection_counts": dict(collection_counts),
        }
    finally:
        connection.close()


def describe_shared_live_tag_search(path):
    """Return a related-sound query and the example's usable cached Live tags."""
    summary = summarize_asset_selection([path])
    hierarchies = sorted(
        (tag for tag in summary["live_counts"] if tag not in summary["conflicting_live_counts"]),
        key=str.casefold,
    )
    if not hierarchies:
        raise ValueError("This sound has no usable Live tags for a shared-tag search.")
    if any('"' in tag or any(ord(char) < 32 for char in tag) for tag in hierarchies):
        raise ValueError("A Live tag cannot be represented in search syntax.")
    return (
        " ".join(f'"relatedtag:{ableton_tags.CACHE_PREFIX}{tag}"' for tag in hierarchies),
        tuple(hierarchies),
    )


def build_shared_live_tag_search(path):
    """Build a related search; pass the example as exclude_path before paging."""
    return describe_shared_live_tag_search(path)[0]


def catalog_nonmanual_tags(paths):
    """Return snapshot tags that may remain after a manual assignment is removed."""
    paths = list(dict.fromkeys(os.path.normpath(path) for path in paths))
    result = {path: set() for path in paths}
    suffix_start = len(LIVE_CATALOG_TAG_PREFIX) + 1
    connection = _asset_index_connection()
    try:
        for start in range(0, len(paths), 500):
            batch = paths[start:start + 500]
            placeholders = ",".join("?" for _path in batch)
            ambiguous = connection.execute(
                f"SELECT c.asset_path FROM live_catalog_tags c WHERE c.asset_path IN ({placeholders}) "
                "AND NOT EXISTS (SELECT 1 FROM live_catalog_provenance p WHERE p.asset_path = c.asset_path) "
                "LIMIT 1",
                batch,
            ).fetchone()
            if ambiguous:
                raise ValueError(
                    "This older Live catalog snapshot does not identify tag sources. "
                    "Use Reload tags from Live before editing these sounds."
                )
            for path, tag in connection.execute(
                f"SELECT c.asset_path, SUBSTR(c.tag, {suffix_start}) "
                f"FROM live_catalog_tags c WHERE c.asset_path IN ({placeholders}) AND ("
                "EXISTS (SELECT 1 FROM live_catalog_derived_tags a "
                "WHERE a.asset_path = c.asset_path AND a.tag = c.tag) OR "
                "NOT EXISTS (SELECT 1 FROM asset_tags m WHERE m.asset_path = c.asset_path "
                "AND m.source = 'ableton' AND m.enabled = 1 "
                f"AND m.tag = 'ableton:' || SUBSTR(c.tag, {suffix_start})))",
                batch,
            ):
                result[path].add(tag)
        return result
    finally:
        connection.close()


def catalog_inherited_tags(paths):
    """Return folder-inherited tags recorded by the current catalog snapshot."""
    paths = list(dict.fromkeys(os.path.normpath(path) for path in paths))
    result = {path: set() for path in paths}
    suffix_start = len(LIVE_CATALOG_TAG_PREFIX) + 1
    connection = _asset_index_connection()
    try:
        for start in range(0, len(paths), 500):
            batch = paths[start:start + 500]
            placeholders = ",".join("?" for _path in batch)
            for path, tag in connection.execute(
                f"SELECT asset_path, SUBSTR(tag, {suffix_start}) "
                f"FROM live_catalog_inherited_tags WHERE asset_path IN ({placeholders})",
                batch,
            ):
                result[path].add(tag)
        return result
    finally:
        connection.close()


def list_indexed_tags(library_root=None, search_text="", favorites_only=False, *, exclude_path=None):
    """Returns distinct user-visible tags and their asset counts."""
    connection = _asset_index_connection()
    try:
        extension_clauses = _SOUND_SUFFIX_SQL
        root_clause, root_parameters = _asset_scope_clause(library_root, exclude_path)
        clauses = ["1 = 1"]
        cte_parameters = list(_SOUND_SUFFIX_PARAMS)
        parameters = []
        parsed = _parse_asset_search(search_text)
        discovery_clauses, discovery_parameters = _discovery_clauses(parsed)
        clauses.extend(discovery_clauses)
        parameters.extend(discovery_parameters)
        text_clauses, text_parameters = _asset_text_clauses(parsed)
        clauses.extend(text_clauses)
        parameters.extend(text_parameters)
        structured_clauses, structured_parameters = _structured_asset_clauses(parsed)
        clauses.extend(structured_clauses)
        parameters.extend(structured_parameters)
        if favorites_only:
            tag_clause, tag_parameters = _visible_tag_exists("LOWER(TRIM({tag})) = 'favorite'")
            clauses.append(tag_clause)
            parameters.extend(tag_parameters)
        if root_clause:
            clauses.append(root_clause)
            parameters.extend(root_parameters)
        return connection.execute(
            "WITH a AS MATERIALIZED (SELECT * FROM assets a "
            f"WHERE {extension_clauses}) "
            "SELECT t.tag, COUNT(*) FROM visible_asset_tags t "
            "JOIN a ON a.path = t.asset_path "
            f"WHERE t.enabled = 1 AND {' AND '.join(clauses)} "
            "GROUP BY t.tag ORDER BY t.tag COLLATE NOCASE",
            cte_parameters + parameters
        ).fetchall()
    finally:
        connection.close()

def count_indexed_assets(
    library_root=None, search_text="", tag_filter="", favorites_only=False, *, exclude_path=None
):
    """Returns the number of sound and MIDI records visible in the browser."""
    if search_text or tag_filter or favorites_only:
        return list_indexed_assets(
            search_text, tag_filter, favorites_only,
            library_root=library_root, count_only=True, exclude_path=exclude_path
        )
    connection = _asset_index_connection()
    try:
        extension_clauses = _SOUND_SUFFIX_SQL
        root_clause, root_parameters = _asset_scope_clause(library_root, exclude_path)
        root_sql = f" AND {root_clause}" if root_clause else ""
        return connection.execute(
            f"SELECT COUNT(*) FROM assets a WHERE ({extension_clauses}){root_sql}",
            list(_SOUND_SUFFIX_PARAMS)
            + root_parameters
        ).fetchone()[0]
    finally:
        connection.close()

def add_asset_tag(path, tag):
    """Adds an indexed sound to Live's red Favorites Collection."""
    normalized_tag = tag.strip().lower()
    if normalized_tag != "favorite":
        raise ValueError("App-only tags have been removed. Use Edit Live tags instead.")
    bulk_update_asset_tags([path], normalized_tag)

def remove_asset_tag(path, tag):
    """Removes an indexed sound from Live's red Favorites Collection."""
    if tag.strip().lower() != "favorite":
        raise ValueError("App-only tags have been removed. Use Edit Live tags instead.")
    bulk_update_asset_tags([path], "favorite", remove=True)

def bulk_update_asset_tags(paths, tag, enabled=True, remove=False):
    """Updates Live's red Favorites Collection for several indexed sounds."""
    normalized_tag = tag.strip().lower()
    if normalized_tag != "favorite":
        raise ValueError("App-only tags have been removed. Use Edit Live tags instead.")
    normalized_paths = sorted({os.path.normpath(path) for path in paths})
    if not normalized_paths:
        raise ValueError("Select at least one indexed sound.")
    connection = _asset_index_connection()
    try:
        connection.execute("BEGIN")
        for start in range(0, len(normalized_paths), 500):
            batch = normalized_paths[start:start + 500]
            placeholders = ",".join("?" for _path in batch)
            indexed_count = connection.execute(
                f"SELECT COUNT(*) FROM assets WHERE path IN ({placeholders})", batch
            ).fetchone()[0]
            if indexed_count != len(batch):
                raise ValueError("One or more selected sounds are no longer indexed. Refresh the Library.")
        collection_labels = ableton_tags.read_live_collection_labels()
        edit = ableton_tags.prepare_collection_edit(
            normalized_paths, ableton_tags.RED_COLLECTION_ID,
            remove=remove or not enabled,
        )
        edit.commit()
        metadata = ableton_tags.read_sample_metadata(normalized_paths)
        assignments = {path: record["tags"] for path, record in metadata.items()}
        collection_assignments = {
            path: record["collection_ids"] for path, record in metadata.items()
        }
        hidden_assignments = {path: record["hidden_tags"] for path, record in metadata.items()}
        for path in normalized_paths:
            _cache_ableton_tags(
                connection, path, assignments, collection_assignments, collection_labels,
                hidden_assignments,
            )
        connection.commit()
    finally:
        connection.close()

def set_asset_tag_enabled(path, tag, enabled):
    """Enables or disables an existing tag without deleting its assignment."""
    if tag.strip().lower().startswith(ableton_tags.CACHE_PREFIX):
        raise ValueError("Ableton tags are read-only here. Use Edit Live tags… or edit in Live and rescan.")
    if tag.strip().lower() == "favorite":
        bulk_update_asset_tags([path], "favorite", enabled=enabled)
        return
    if not tag.strip().lower().startswith(("category:", "name:")):
        raise ValueError("App-only tags have been removed. Use Edit Live tags instead.")
    connection = _asset_index_connection()
    try:
        result = connection.execute(
            "UPDATE asset_tags SET enabled = ? WHERE asset_path = ? AND tag = ?",
            (1 if enabled else 0, os.path.normpath(path), tag.strip().lower())
        )
        if result.rowcount == 0:
            raise ValueError("Tag is not assigned to this asset.")
        connection.commit()
    finally:
        connection.close()

def derive_filename_tags(filename):
    """Extracts conservative, searchable name tags without treating them as routing rules."""
    stem = os.path.splitext(filename.lower())[0]
    tokens = re.findall(r"[a-z0-9]+", stem)
    ignored = {"sample", "audio", "sound", "version", "final", "edit", "processed"}
    return [f"name:{token}" for token in tokens if len(token) >= 3 and token not in ignored]

def _repeated_folder_destination(root_path, source):
    relative_parts = os.path.relpath(source, root_path).split(os.sep)
    repaired_parts = []
    seen = set()
    repeated = set()
    for part in relative_parts[:-1]:
        key = part.lower()
        if key in NESTING_GUARD_FOLDERS:
            if key in seen:
                repeated.add(key)
                continue
            seen.add(key)
        repaired_parts.append(part)
    if not repeated:
        return None, repeated
    return os.path.normpath(os.path.join(root_path, *repaired_parts, relative_parts[-1])), repeated


def find_nested_folder_repairs(root_path):
    """Finds files whose canonical organization folders repeat in their relative path."""
    root_path = os.path.normpath(root_path)
    suggestions = []
    visited = set()
    stack = [root_path]
    while stack:
        current = os.path.normpath(stack.pop())
        if current in visited or "Ableton Folder Info" in current:
            continue
        visited.add(current)
        entries = list(os.scandir(current))
        for entry in entries:
            if ableton_tags.is_metadata_stub(entry.name):
                continue
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            proposed_path, repeated = _repeated_folder_destination(root_path, entry.path)
            if proposed_path is None or os.path.normcase(proposed_path) == os.path.normcase(entry.path):
                continue
            suggestions.append({
                "source": os.path.normpath(entry.path),
                "destination": proposed_path,
                "reason": "Repeated organization folder: " + ", ".join(sorted(repeated)),
            })
    return sorted(suggestions, key=lambda item: item["source"].lower())

def repair_nested_folder_files(suggestions, *, cancel_event=None, progress_callback=None):
    """Moves approved repair suggestions without overwriting existing files."""
    results = {"moved": 0, "moved_paths": [], "skipped": 0, "errors": []}
    log_path = None
    total = len(suggestions)
    for completed, suggestion in enumerate(suggestions, 1):
        if cancel_event is not None and cancel_event.is_set():
            break
        source = os.path.normpath(suggestion["source"])
        destination = os.path.normpath(suggestion["destination"])
        if not os.path.isfile(source) or os.path.exists(destination):
            results["skipped"] += 1
        else:
            try:
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                identity = _file_identity(source)
                if log_path is None:
                    log_path = _new_move_log_path()
                previous = get_indexed_asset(source)
                record_id = _append_move_record(log_path, source, destination, destination_identity=identity)
                application = _transfer_application(
                    previous["reason"] if previous else "nested_folder_repair",
                    previous["confidence"] if previous else 1.0,
                    previous["tags"] if previous else [],
                    log_path=log_path, record_id=record_id,
                )
                ableton_tags.transfer_sample(
                    source, destination, application=application, reconcile=_reconcile_transfer_application,
                )
                results["moved"] += 1
                results["moved_paths"].append(source)
            except (OSError, ValueError, sqlite3.Error) as error:
                results["errors"].append(f"{source}: {error}")
        if progress_callback is not None:
            progress_callback(completed, total)
    return results


def plan_bloat_cleanup(
    paths, cold_storage, *, library_root=None,
    include_favorites=False, include_live_tagged=False, expected_identities=None,
    duplicate_keepers=None, progress_callback=None, cancel_event=None,
):
    """Builds a reviewed, reversible move plan for selected library assets.

    Cold storage must be outside the active library so a later library scan cannot
    rediscover the archived files. Protected favorites and manually Live-tagged
    files are skipped unless the caller explicitly opts into each category.
    Existing quarantine files are replaced after saving their previous versions for undo.
    """
    unique_paths = tuple(dict.fromkeys(
        os.path.normpath(os.path.abspath(os.fspath(path))) for path in paths
    ))
    expected_identities = expected_identities or {}
    normalized_identities = {}
    for path, identity in expected_identities.items():
        normalized_path = os.path.normpath(os.path.abspath(os.fspath(path)))
        if (
            not isinstance(identity, (tuple, list)) or len(identity) != 2
            or not isinstance(identity[0], int) or isinstance(identity[0], bool)
            or identity[0] < 0
            or not isinstance(identity[1], int) or isinstance(identity[1], bool)
        ):
            raise ValueError("Clutter candidate identity is invalid.")
        normalized_identities[normalized_path] = (identity[0], identity[1])
    keepers = {
        os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(path)))):
            os.path.normpath(os.path.abspath(os.fspath(keep)))
        for path, keep in (duplicate_keepers or {}).items()
    }
    if not unique_paths:
        raise ValueError("Select at least one indexed sound to move to the archive folder.")
    if not isinstance(cold_storage, (str, os.PathLike)) or not os.fspath(cold_storage).strip():
        raise ValueError("Choose an archive folder.")
    cold_storage = os.path.normpath(os.path.abspath(os.fspath(cold_storage)))
    if os.path.lexists(cold_storage) and os.path.islink(cold_storage):
        raise ValueError("An archive folder cannot be a shortcut or linked folder.")
    if library_root is None:
        library_root = os.path.dirname(unique_paths[0])
    library_root = os.path.normpath(os.path.abspath(os.fspath(library_root)))
    try:
        if os.path.normcase(os.path.commonpath((library_root, cold_storage))) == os.path.normcase(library_root):
            raise ValueError("The archive folder must be outside the active User Library.")
        if os.path.normcase(os.path.commonpath((
            os.path.realpath(library_root), os.path.realpath(cold_storage)
        ))) == os.path.normcase(os.path.realpath(library_root)):
            raise ValueError("The archive folder must be outside the active User Library.")
    except ValueError as error:
        if str(error) == "The archive folder must be outside the active User Library.":
            raise
        # Different volumes are valid and are necessarily outside the library.
    os.makedirs(cold_storage, exist_ok=True)
    if not os.path.isdir(cold_storage):
        raise NotADirectoryError(cold_storage)

    entries = []
    skipped = []
    previous_versions = os.path.join(cold_storage, "Previous versions", uuid.uuid4().hex)
    live_collections = ableton_tags.read_sample_collection_ids(unique_paths)
    for index, source in enumerate(unique_paths):
        if progress_callback is not None:
            progress_callback(JobProgress(
                "Archive preview", "Checking selected sounds",
                index, len(unique_paths), "sounds", os.path.basename(source),
            ))
        _check_bloat_cleanup_cancelled(cancel_event)
        record = get_indexed_asset(source)
        if record is None:
            skipped.append({"source": source, "reason": "No longer indexed"})
            continue
        if os.path.islink(source) or not os.path.isfile(source):
            skipped.append({"source": source, "reason": "Source is missing or linked"})
            continue
        expected_identity = normalized_identities.get(source)
        if expected_identity is not None:
            file_stat = os.stat(source, follow_symlinks=False)
            if (file_stat.st_size, file_stat.st_mtime_ns) != expected_identity:
                skipped.append({
                    "source": source,
                    "reason": "Source changed since bloat report",
                })
                continue
        try:
            relative = os.path.relpath(source, library_root)
        except ValueError:
            skipped.append({"source": source, "reason": "Source is outside the active library"})
            continue
        if relative == os.pardir or relative.startswith(os.pardir + os.sep):
            skipped.append({"source": source, "reason": "Source is outside the active library"})
            continue
        protected = []
        if (("favorite" in record["tags"] or ableton_tags.RED_COLLECTION_ID in
             live_collections.get(os.path.normcase(os.path.abspath(source)), ()))
                and not include_favorites):
            protected.append("favorite")
        if any(tag.startswith(ableton_tags.CACHE_PREFIX) for tag in record["tags"]):
            if not include_live_tagged:
                protected.append("manual Live tags")
        if protected:
            skipped.append({
                "source": source,
                "reason": "Protected: " + " and ".join(protected),
            })
            continue
        destination = os.path.normpath(os.path.join(cold_storage, relative))
        replacement = {}
        try:
            _validate_destination(cold_storage, destination)
            if os.path.lexists(destination):
                if not os.path.isfile(destination):
                    raise ValueError("The quarantine path is not a regular file")
                previous_destination = os.path.normpath(os.path.join(previous_versions, relative))
                _validate_destination(cold_storage, previous_destination)
                replacement = {
                    "destination_identity": _file_identity(destination),
                    "previous_destination": previous_destination,
                }
        except (OSError, ValueError) as error:
            skipped.append({
                "source": source,
                "reason": f"Could not safely prepare the quarantine path: {error}",
            })
            continue
        source_identity = _file_identity(source)
        keep = keepers.get(os.path.normcase(source))
        if keep is not None and not _duplicate_keeper_matches(keep, source_identity):
            skipped.append({"source": source, "reason": "The copy being kept has changed or is missing"})
            continue
        entries.append({
            "source": source,
            "destination": destination,
            "filename": record["filename"],
            "tags": list(record["tags"]),
            "reason": record["reason"],
            "confidence": record["confidence"],
            "source_identity": source_identity,
            **replacement,
            **({"keep": keep} if keep is not None else {}),
        })
    if progress_callback is not None:
        progress_callback(JobProgress(
            "Archive preview", "Checking selected sounds",
            len(unique_paths), len(unique_paths), "sounds",
        ))
    return {
        "version": 1,
        "library_root": library_root,
        "cold_storage": cold_storage,
        "include_favorites": bool(include_favorites),
        "include_live_tagged": bool(include_live_tagged),
        "entries": entries,
        "skipped": skipped,
    }


def _duplicate_keeper_matches(keep, source_identity):
    """True when the retained copy of an exact duplicate still exists with the same content."""
    if not isinstance(keep, str) or os.path.islink(keep) or not os.path.isfile(keep):
        return False
    try:
        return _file_identity(keep)["sha256"] == source_identity["sha256"]
    except (OSError, KeyError, TypeError):
        return False


_BLOAT_WAV_SAMPLE_BUDGET = 65_536
_BLOAT_WAV_MAX_SAMPLE_WINDOWS = 64
_BLOAT_WAV_WAVEFORM_FEATURES = 64
_BLOAT_AUDIO_CACHE_VERSION = 1
_BLOAT_NEAR_DUPLICATE_MAX_PAIRS = 50_000
_BLOAT_NEAR_DUPLICATE_CORRELATION = 0.995
_BLOAT_NEAR_DUPLICATE_MIN_DURATION_RATIO = 0.95
_BLOAT_ONE_SHOT_MAX_DURATION_SECONDS = 3.0


def _bloat_one_shot_role(record):
    path = record["path"]
    text = " ".join((
        os.path.basename(os.path.dirname(path)),
        os.path.splitext(os.path.basename(path))[0],
        *(
            tag for tag in record.get("tags", [])
            if isinstance(tag, str)
        ),
    ))
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    roles = {
        role for role, pattern in (
            ("kick", r"(?<![a-z])kicks?\d*(?![a-z])"),
            ("snare", r"(?<![a-z])snares?\d*(?![a-z])"),
        )
        if re.search(pattern, text, flags=re.IGNORECASE)
    }
    return next(iter(roles)) if len(roles) == 1 else None
_BLOAT_WAV_MIN_DURATION_SECONDS = 0.01
_BLOAT_WAV_MAX_DURATION_SECONDS = 2 * 60 * 60
_BLOAT_FOLDER_MIN_AUDIO_FILES = 3
_BLOAT_DEFAULT_FOLDER_AVERAGE_BYTES = 5 * 1024 * 1024
_BLOAT_DEFAULT_LONG_AUDIO_SECONDS = 180
_BLOAT_WAV_NEAR_SILENCE_RMS = 0.001
_BLOAT_WAV_CLIPPING_PEAK = 0.999
_BLOAT_WAV_DC_OFFSET = 0.01
_BLOAT_PROJECT_MAX_FILES = 5000
_BLOAT_PROJECT_MAX_PACKS = 1000
_BLOAT_PROJECT_PACK_MAX_ENTRIES = 20_000
_BLOAT_PROJECT_PACK_MAX_COMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
_BLOAT_PROJECT_MAX_DIRECTORIES = 100_000
_BLOAT_LEGACY_DURATION_MAX_FILES = 1000
_BLOAT_PROJECT_MAX_COMPRESSED_BYTES = 64 * 1024 * 1024
_BLOAT_PROJECT_MAX_EXPANDED_BYTES = 64 * 1024 * 1024
_BLOAT_PROJECT_MAX_TOTAL_EXPANDED_BYTES = 512 * 1024 * 1024
_BLOAT_PROJECT_MAX_REFERENCES_PER_FILE = 100_000
_BLOAT_PROJECT_DETAIL_LIMIT = 20
_BLOAT_PROJECT_ERROR_DETAIL_LIMIT = 5
_BLOAT_ARCHIVE_PAIR_MAX_CANDIDATES = 50
_BLOAT_ARCHIVE_PAIR_MAX_ENTRIES = 10_000
_BLOAT_ARCHIVE_PAIR_MAX_BYTES = 512 * 1024 * 1024
_BLOAT_ARCHIVE_PAIR_MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
_BLOAT_ARCHIVE_PAIR_MAX_COMPRESSED_BYTES = 64 * 1024 * 1024


def _bloat_audio_identity(file_stat):
    return json.dumps((
        _BLOAT_AUDIO_CACHE_VERSION,
        _BLOAT_WAV_SAMPLE_BUDGET, _BLOAT_WAV_MAX_SAMPLE_WINDOWS,
        _BLOAT_WAV_WAVEFORM_FEATURES,
        file_stat.st_dev, file_stat.st_ino, file_stat.st_size,
        file_stat.st_mtime_ns, file_stat.st_ctime_ns,
    ))


# Bump when persisted finding rules change.
_BLOAT_CLUTTER_CACHE_VERSION = 4
_BLOAT_SHORT_SOUND_SECONDS = 10


def _bloat_clutter_identity(path):
    return json.dumps((
        _BLOAT_CLUTTER_CACHE_VERSION,
        *housekeeping.file_cache_identity(path),
    ))


def _bloat_cached_clutter(connection, path, payload, digest):
    try:
        if hashlib.sha256(payload.encode("utf-8")).hexdigest() != digest:
            raise ValueError("Saved analysis checksum does not match")
        findings = json.loads(payload)
        if not isinstance(findings, list) or any(not isinstance(item, str) for item in findings):
            raise ValueError("Saved findings are invalid")
        return findings
    except (ValueError, TypeError) as error:
        with connection:
            connection.execute("DELETE FROM bloat_clutter_cache WHERE path = ?", (path,))
        raise ValueError(
            f"Saved clutter analysis was damaged and has been cleared for {path}. "
            "Run the check again."
        ) from error


def _bloat_audio_health_json(health):
    value = dict(health)
    if value["fingerprint"] is not None:
        value["fingerprint"] = dict(value["fingerprint"])
        for name in ("waveform_signature", "amplitude_signature"):
            signature = value["fingerprint"].get(name)
            if signature is not None:
                value["fingerprint"][name] = signature.hex()
    payload = json.dumps(value, allow_nan=False)
    return payload, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _bloat_cached_audio_health(connection, path, payload, digest):
    try:
        if hashlib.sha256(payload.encode("utf-8")).hexdigest() != digest:
            raise ValueError("Saved analysis checksum does not match")
        value = json.loads(payload)
        if value["supported"] is not True:
            raise ValueError("Saved analysis is not a successful audio check")
        if value["fingerprint"] is not None:
            for name in ("waveform_signature", "amplitude_signature"):
                signature = value["fingerprint"].get(name)
                if signature is not None:
                    value["fingerprint"][name] = bytes.fromhex(signature)
        return value
    except (ValueError, TypeError, KeyError) as error:
        with connection:
            connection.execute("DELETE FROM bloat_audio_cache WHERE path = ?", (path,))
        raise ValueError(
            f"Saved audio analysis was damaged and has been cleared for {path}. "
            "Run the check again."
        ) from error


@contextlib.contextmanager
def _bloat_audio_cache_connection(enabled):
    connection = _asset_index_connection() if enabled else None
    try:
        yield connection
    finally:
        if connection is not None:
            connection.close()


_STEM_VARIATION_SUFFIXES = (
    (("no", "drums"), "No drums"),
    (("no", "kick"), "No kick"),
    (("no", "bass"), "No bass"),
    (("full", "mix"), "Full mix"),
    (("full", "loop"), "Full loop"),
    (("instrumental",), "Instrumental"),
    (("acapella",), "Acapella"),
    (("a", "cappella"), "Acapella"),
    (("vocals",), "Vocals"),
    (("vocal",), "Vocals"),
    (("vox",), "Vocals"),
    (("drums",), "Drums"),
    (("bass",), "Bass"),
    (("kick",), "Kick"),
    (("top",), "Top"),
    (("wet",), "Wet"),
    (("dry",), "Dry"),
    (("full",), "Full mix"),
)


def _stem_variation_parts(path):
    tokens = re.findall(
        r"[a-z0-9]+",
        os.path.splitext(os.path.basename(path))[0].casefold(),
    )
    while tokens and (
        tokens[-1].isdigit()
        or tokens[-1] == "bpm"
        or re.fullmatch(r"\d{2,3}bpm", tokens[-1])
    ):
        tokens.pop()
    for suffix, label in _STEM_VARIATION_SUFFIXES:
        if len(tokens) > len(suffix) and tuple(tokens[-len(suffix):]) == suffix:
            return " ".join(tokens[:-len(suffix)]), label
    return None


def _numbered_variant_parts(path):
    stem = os.path.splitext(os.path.basename(path))[0].casefold()
    match = re.fullmatch(r"(.+?)[\s._-]+(\d{1,4})", stem)
    if match is None:
        return None
    base_name = re.sub(r"[\W_]+", " ", match.group(1)).strip()
    if not base_name:
        return None
    return base_name, int(match.group(2))


def _bloat_recording_context(path, root):
    context = _name_words(os.path.relpath(path, root))
    return bool(re.search(r"\b(?:ambient|ambience|atmospheres?|textures?|field(?: recordings?)?|"
                          r"nature|rain|foley|soundscapes?)\b", context))


def _bloat_listening_reasons(record, root, duration):
    path = record["path"]
    name = _name_words(os.path.splitext(os.path.basename(path))[0])
    context = _name_words(os.path.relpath(path, root))
    tags = {tag.casefold().removeprefix(ableton_tags.CACHE_PREFIX.casefold())
            for tag in record["tags"]}
    loop = ("type|one shot" not in tags and not _ONE_SHOT_NAME_RE.search(context)
            and ("type|loop" in tags or name_says_loop(context)))
    reasons = []
    if re.search(r"\b(?:full ?mix|song ?starters?|construction kits?)\b", name):
        reasons.append("Name suggests a full mix or song starter; listen for combined parts "
                       "and decide whether it is useful for your workflow")
    if not loop:
        return reasons
    tops = (re.search(r"\b(?:top loops?|tops|hi hats?|hats|shakers?|percussion loops?)\b", context)
            or re.search(r"\b(?:percussion|perc)\b", name))
    if re.search(r"\b(?:full drums?|drums? loops?)\b", name) and not tops:
        reasons.append("Name suggests a drum loop; check whether it contains a full kit. "
                       "Compare with top loops if you want to choose your own kick and snare")
    if not _bloat_recording_context(path, root):
        if (re.search(r"\b(?:wet|reverb(?:ed)?|heavy delay)\b", name)
                and not re.search(r"\b(?:dry|no reverb|without reverb)\b", name)):
            reasons.append("Name suggests a wet or reverberated loop; audition its tail "
                           "and compare with a dry version if available")
        if duration is not None and duration > 30:
            reasons.append(f"Long loop ({duration:.1f} seconds); listen for built-in changes. "
                           "Length alone does not make it clutter")
    return reasons


class _UnsupportedAudioFormat(Exception):
    pass


class BloatAnalysisCancelled(RuntimeError):
    """Raised when a read-only Bloat analysis is stopped by the user."""


class BloatCleanupCancelled(RuntimeError):
    """Raised when cold-storage planning is stopped by the user."""


def _check_bloat_cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise BloatAnalysisCancelled("Clutter report stopped by the user.")


def collect_folder_review(library_root, folder, *, cancel_event=None, progress_callback=None):
    """Collect indexed audio for listening, without decoding it or judging its value."""
    root = os.path.abspath(library_root)
    folder = os.path.abspath(folder)
    if not os.path.isdir(root) or not os.path.isdir(folder):
        raise NotADirectoryError("The library and selected folder must both be available.")
    try:
        inside = os.path.normcase(os.path.commonpath((root, folder))) == os.path.normcase(root)
    except ValueError:
        inside = False
    if not inside:
        raise ValueError("Choose a folder inside the active User Library.")
    _check_unlinked_path(Path(folder))
    _check_bloat_cancelled(cancel_event)
    records = list_indexed_assets(library_root=folder, limit=-1)
    decisions = _load_bloat_review_decisions()
    items, issues = [], []
    protected = 0
    for index, record in enumerate(records, 1):
        _check_bloat_cancelled(cancel_event)
        path = record["path"]
        if os.path.splitext(path)[1].lower() in AUDIO_EXTS:
            if serum_presets.is_review_protected(path):
                protected += 1
            else:
                try:
                    _check_unlinked_path(Path(path))
                    info = os.stat(path, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError("Not a regular audio file")
                    items.append({
                        "path": path, "size": info.st_size, "modified_ns": info.st_mtime_ns,
                        "reason": "Chosen for listening review; no clutter finding",
                        "evidence": "manual", "tags": list(record["tags"]),
                        "decision": decisions.get((path, info.st_size, info.st_mtime_ns)),
                    })
                except (OSError, ValueError) as error:
                    issues.append({"path": path, "reason": str(error)})
        if progress_callback and (index % 128 == 0 or index == len(records)):
            progress_callback(f"Preparing folder review: {index:,} of {len(records):,} indexed files...")
    _check_bloat_cancelled(cancel_event)
    return {"items": items, "issues": issues, "protected": protected}


def _check_bloat_cleanup_cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise BloatCleanupCancelled("Archive preview stopped by the user.")


class _SoundFilePCMReader:
    def __init__(self, path, soundfile):
        self._audio = soundfile.SoundFile(path, mode="r")

    def getnchannels(self):
        return self._audio.channels

    def getsampwidth(self):
        return 4

    def getframerate(self):
        return self._audio.samplerate

    def getnframes(self):
        return self._audio.frames

    def setpos(self, frame):
        self._audio.seek(frame)

    def readframes(self, frame_count):
        samples = self._audio.read(
            frames=frame_count, dtype="int32", always_2d=True,
        )
        return samples.tobytes()

    def close(self):
        self._audio.close()


def _iter_pcm_samples(data, sample_width, *, byteorder, unsigned_8bit):
    if sample_width == 1:
        if unsigned_8bit:
            yield from (sample - 128 for sample in data)
        else:
            yield from (sample - 256 if sample >= 128 else sample for sample in data)
        return
    if sample_width in (2, 4):
        samples = array.array("h" if sample_width == 2 else "i")
        if samples.itemsize != sample_width:
            raise wave.Error(f"Unsupported PCM sample width: {sample_width} bytes")
        samples.frombytes(data)
        if byteorder != sys.byteorder:
            samples.byteswap()
        yield from samples
        return
    if sample_width == 3:
        for offset in range(0, len(data), 3):
            if byteorder == "little":
                sample = (
                    data[offset]
                    | (data[offset + 1] << 8)
                    | (data[offset + 2] << 16)
                )
            else:
                sample = (
                    (data[offset] << 16)
                    | (data[offset + 1] << 8)
                    | data[offset + 2]
                )
            yield sample - (1 << 24) if sample & (1 << 23) else sample
        return
    raise wave.Error(f"Unsupported PCM sample width: {sample_width} bytes")


_BLOAT_NUMPY_LOCK = threading.Lock()
_BLOAT_NUMPY_MODULE = None
_BLOAT_NUMPY_CHECKED = False


def _get_bloat_numpy():
    global _BLOAT_NUMPY_MODULE, _BLOAT_NUMPY_CHECKED
    with _BLOAT_NUMPY_LOCK:
        if not _BLOAT_NUMPY_CHECKED:
            _BLOAT_NUMPY_CHECKED = True
            try:
                import numpy
            except (ImportError, OSError):
                _BLOAT_NUMPY_MODULE = None
            else:
                _BLOAT_NUMPY_MODULE = numpy
    return _BLOAT_NUMPY_MODULE


def _decode_extended80(data):
    exponent_word = int.from_bytes(data[:2], "big")
    exponent = exponent_word & 0x7FFF
    mantissa = int.from_bytes(data[2:], "big")
    if exponent == 0x7FFF:
        raise wave.Error("AIFF sample rate is not finite")
    if exponent == 0 or mantissa == 0:
        return 0.0
    try:
        value = math.ldexp(mantissa / (1 << 63), exponent - 16383)
    except OverflowError as error:
        raise wave.Error("AIFF sample rate is out of range") from error
    return -value if exponent_word & 0x8000 else value


class _AiffPCMReader:
    def __init__(self, path):
        self._file = open(path, "rb")
        try:
            self._read_header()
        except BaseException:
            self._file.close()
            raise

    def _read_header(self):
        header = self._file.read(12)
        if len(header) != 12 or header[:4] != b"FORM":
            raise wave.Error("Not a valid AIFF container")
        form_end = 8 + int.from_bytes(header[4:8], "big")
        if form_end > os.fstat(self._file.fileno()).st_size or form_end < 12:
            raise EOFError("AIFF container is truncated")
        form_type = header[8:12]
        if form_type not in (b"AIFF", b"AIFC"):
            raise wave.Error("Unsupported FORM audio type")

        common = None
        sound = None
        offset = 12
        while offset < form_end:
            if form_end - offset < 8:
                raise wave.Error("Malformed AIFF chunk header")
            self._file.seek(offset)
            chunk_header = self._file.read(8)
            if len(chunk_header) != 8:
                raise EOFError("AIFF chunk header is truncated")
            chunk_id = chunk_header[:4]
            chunk_size = int.from_bytes(chunk_header[4:], "big")
            chunk_data_offset = offset + 8
            chunk_end = chunk_data_offset + chunk_size
            padded_end = chunk_end + (chunk_size & 1)
            if padded_end > form_end:
                raise EOFError("AIFF chunk extends beyond its container")

            if chunk_id == b"COMM":
                minimum_size = 22 if form_type == b"AIFC" else 18
                if chunk_size < minimum_size or common is not None:
                    raise wave.Error("Malformed AIFF common chunk")
                self._file.seek(chunk_data_offset)
                common = self._file.read(minimum_size)
                if len(common) != minimum_size:
                    raise EOFError("AIFF common chunk is truncated")
            elif chunk_id == b"SSND":
                if chunk_size < 8 or sound is not None:
                    raise wave.Error("Malformed AIFF sound-data chunk")
                self._file.seek(chunk_data_offset)
                sound_header = self._file.read(8)
                if len(sound_header) != 8:
                    raise EOFError("AIFF sound-data header is truncated")
                sound_offset = int.from_bytes(sound_header[:4], "big")
                if sound_offset > chunk_size - 8:
                    raise wave.Error("AIFF sound-data offset is invalid")
                sound = (
                    chunk_data_offset + 8 + sound_offset,
                    chunk_size - 8 - sound_offset,
                )
            offset = padded_end

        if common is None or sound is None:
            raise wave.Error("AIFF is missing a common or sound-data chunk")
        self.channels = int.from_bytes(common[:2], "big")
        self.frame_count = int.from_bytes(common[2:6], "big")
        sample_bits = int.from_bytes(common[6:8], "big")
        self.sample_rate = _decode_extended80(common[8:18])
        if self.channels <= 0 or self.sample_rate <= 0:
            raise wave.Error("AIFF has invalid channel or sample-rate metadata")
        if sample_bits not in (8, 16, 24, 32):
            raise _UnsupportedAudioFormat(f"Unsupported AIFF PCM width: {sample_bits} bits")
        self.sample_width = sample_bits // 8
        self.byteorder = "big"
        if form_type == b"AIFC":
            compression = common[18:22]
            if compression == b"sowt":
                self.byteorder = "little"
            elif compression != b"NONE":
                raise _UnsupportedAudioFormat(
                    f"Unsupported AIFC compression: {compression.decode('ascii', 'replace')}"
                )
        self._frame_width = self.channels * self.sample_width
        self._data_offset, data_bytes = sound
        if self.frame_count * self._frame_width > data_bytes:
            raise EOFError("AIFF sample data is truncated")

    def close(self):
        self._file.close()

    def getnchannels(self):
        return self.channels

    def getsampwidth(self):
        return self.sample_width

    def getframerate(self):
        return self.sample_rate

    def getnframes(self):
        return self.frame_count

    def setpos(self, frame):
        if frame < 0 or frame > self.frame_count:
            raise ValueError("AIFF frame position is outside the stream")
        self._file.seek(self._data_offset + frame * self._frame_width)

    def readframes(self, frame_count):
        return self._file.read(frame_count * self._frame_width)


def _inspect_pcm_health(audio, *, byteorder, unsigned_8bit):
    channels = audio.getnchannels()
    sample_width = audio.getsampwidth()
    sample_rate = audio.getframerate()
    frame_count = audio.getnframes()
    if channels <= 0 or sample_rate <= 0 or frame_count < 0:
        raise wave.Error("Audio has invalid channel or sample-rate metadata")
    if sample_width not in (1, 2, 3, 4):
        return {
            "supported": False, "issues": [], "sampled_values": 0,
            "fingerprint": None,
        }

    numpy = _get_bloat_numpy()
    duration = frame_count / sample_rate
    issues = []
    if frame_count == 0:
        issues.append("Empty audio contains no frames")
    elif duration < _BLOAT_WAV_MIN_DURATION_SECONDS:
        issues.append(f"Abnormally short duration ({duration:.3f} seconds)")
    elif duration > _BLOAT_WAV_MAX_DURATION_SECONDS:
        issues.append(f"Abnormally long duration ({duration:.1f} seconds)")
    if frame_count == 0:
        return {
            "supported": True, "issues": issues, "sampled_values": 0,
            "fingerprint": None,
        }

    frame_width = channels * sample_width
    max_sample_frames = max(1, _BLOAT_WAV_SAMPLE_BUDGET // channels)
    if frame_count <= max_sample_frames:
        window_frames = frame_count
        window_count = 1
    else:
        window_frames = min(
            2048,
            max(1, max_sample_frames // _BLOAT_WAV_MAX_SAMPLE_WINDOWS),
        )
        window_count = _BLOAT_WAV_MAX_SAMPLE_WINDOWS
    full_scale = 1 << (sample_width * 8 - 1)
    if numpy is None:
        channel_sums = [0] * channels
        channel_square_sums = [0.0] * channels
        envelope_square_sums = [0.0] * _BLOAT_WAV_WAVEFORM_FEATURES
        envelope_sample_counts = [0] * _BLOAT_WAV_WAVEFORM_FEATURES
    else:
        channel_sums = numpy.zeros(channels, dtype=numpy.int64)
        channel_square_sums = numpy.zeros(channels, dtype=numpy.float64)
        envelope_square_sums = numpy.zeros(
            _BLOAT_WAV_WAVEFORM_FEATURES, dtype=numpy.float64,
        )
        envelope_sample_counts = numpy.zeros(
            _BLOAT_WAV_WAVEFORM_FEATURES, dtype=numpy.int64,
        )
    peak = 0.0
    sampled_values = 0
    sampled_frames = 0
    fingerprint = hashlib.sha256()
    waveform_samples = []

    for index in range(window_count):
        start = (
            0 if window_count == 1 else
            (frame_count - window_frames) * index // (window_count - 1)
        )
        expected_frames = min(window_frames, frame_count - start)
        audio.setpos(start)
        data = audio.readframes(expected_frames)
        if len(data) != expected_frames * frame_width:
            raise EOFError("Audio sample data is truncated")
        if numpy is not None:
            if sample_width == 1:
                raw_values = numpy.frombuffer(data, dtype=numpy.uint8)
                if unsigned_8bit:
                    frame_values = raw_values.astype(numpy.int32) - 128
                else:
                    frame_values = numpy.where(
                        raw_values >= 128, raw_values.astype(numpy.int32) - 256,
                        raw_values,
                    )
            elif sample_width in (2, 4):
                sample_dtype = numpy.dtype(
                    f"{'<' if byteorder == 'little' else '>'}i{sample_width}"
                )
                frame_values = numpy.frombuffer(
                    data, dtype=sample_dtype,
                ).astype(numpy.int32)
            else:
                triplets = numpy.frombuffer(
                    data, dtype=numpy.uint8,
                ).reshape((-1, 3)).astype(numpy.int32)
                if byteorder == "little":
                    unsigned_values = (
                        triplets[:, 0]
                        | (triplets[:, 1] << 8)
                        | (triplets[:, 2] << 16)
                    )
                else:
                    unsigned_values = (
                        (triplets[:, 0] << 16)
                        | (triplets[:, 1] << 8)
                        | triplets[:, 2]
                    )
                frame_values = (unsigned_values ^ 0x800000) - 0x800000
            if frame_values.size != expected_frames * channels:
                raise EOFError("Audio sample data is incomplete")
            frame_values = frame_values.reshape((expected_frames, channels))
            normalized_values = frame_values.astype(numpy.float64) / full_scale
            flat_normalized = normalized_values.reshape(-1)
            channel_sums += frame_values.sum(axis=0, dtype=numpy.int64)
            squares = flat_normalized * flat_normalized
            # Seed cumsum to preserve the exact per-channel addition order.
            channel_square_sums = numpy.cumsum(
                numpy.vstack((channel_square_sums, squares.reshape((-1, channels)))),
                axis=0,
            )[-1]
            frame_indices = numpy.arange(start, start + expected_frames)
            envelope_bins = numpy.minimum(
                _BLOAT_WAV_WAVEFORM_FEATURES - 1,
                frame_indices * _BLOAT_WAV_WAVEFORM_FEATURES // frame_count,
            )
            sample_envelope_bins = numpy.repeat(envelope_bins, channels)
            boundaries = numpy.flatnonzero(
                sample_envelope_bins[1:] != sample_envelope_bins[:-1],
            ) + 1
            starts = numpy.concatenate(([0], boundaries))
            ends = numpy.concatenate((boundaries, [squares.size]))
            for begin, end in zip(starts, ends):
                envelope_bin = sample_envelope_bins[begin]
                envelope_square_sums[envelope_bin] = numpy.cumsum(
                    numpy.concatenate((
                        [envelope_square_sums[envelope_bin]], squares[begin:end],
                    )),
                )[-1]
            envelope_sample_counts += numpy.bincount(
                envelope_bins, minlength=_BLOAT_WAV_WAVEFORM_FEATURES,
            ) * channels
            waveform_samples.extend(flat_normalized.tolist())
            peak = max(peak, float(numpy.max(numpy.abs(normalized_values))))
            canonical_values = (
                frame_values << (32 - sample_width * 8)
            ).astype("<i4", copy=False)
            fingerprint.update(canonical_values.tobytes())
            sampled_values += expected_frames * channels
        else:
            values = _iter_pcm_samples(
                data, sample_width, byteorder=byteorder, unsigned_8bit=unsigned_8bit,
            )
            canonical_values = array.array("i")
            if canonical_values.itemsize != 4:
                raise wave.Error("Unsupported canonical PCM sample width")
            frames_remaining = expected_frames
            while frames_remaining:
                frame_index = start + expected_frames - frames_remaining
                envelope_bin = min(
                    _BLOAT_WAV_WAVEFORM_FEATURES - 1,
                    frame_index * _BLOAT_WAV_WAVEFORM_FEATURES // frame_count,
                )
                for channel in range(channels):
                    try:
                        value = next(values)
                    except StopIteration as error:
                        raise EOFError("Audio sample data is incomplete") from error
                    normalized = value / full_scale
                    waveform_samples.append(normalized)
                    envelope_square_sums[envelope_bin] += normalized * normalized
                    envelope_sample_counts[envelope_bin] += 1
                    channel_sums[channel] += value
                    channel_square_sums[channel] += normalized * normalized
                    peak = max(peak, abs(normalized))
                    canonical_values.append(value << (32 - sample_width * 8))
                    sampled_values += 1
                frames_remaining -= 1
            if sys.byteorder != "little":
                canonical_values.byteswap()
            fingerprint.update(canonical_values.tobytes())
        sampled_frames += expected_frames
        if numpy is None and next(values, None) is not None:
            raise EOFError("Audio sample data has an incomplete frame")

    if numpy is not None:
        channel_sums = channel_sums.tolist()
        channel_square_sums = channel_square_sums.tolist()
        envelope_square_sums = envelope_square_sums.tolist()
        envelope_sample_counts = envelope_sample_counts.tolist()

    waveform_signature = None
    amplitude_signature = None
    if len(waveform_samples) >= 16:
        feature_count = min(
            _BLOAT_WAV_WAVEFORM_FEATURES, len(waveform_samples),
        )
        feature_values = array.array(
            "f",
            (
                waveform_samples[
                    index * (len(waveform_samples) - 1) // (feature_count - 1)
                ]
                for index in range(feature_count)
            ),
        )
        waveform_signature = feature_values.tobytes()
        amplitude_signature = array.array(
            "f",
            (
                math.sqrt(total / count) if count else 0.0
                for total, count in zip(
                    envelope_square_sums, envelope_sample_counts,
                )
            ),
        ).tobytes()

    if sampled_values:
        mean_square = sum(channel_square_sums) / sampled_values
        if mean_square <= _BLOAT_WAV_NEAR_SILENCE_RMS ** 2:
            issues.append("Near-silence in sampled audio (RMS at or below -60 dBFS)")
        if peak >= _BLOAT_WAV_CLIPPING_PEAK:
            issues.append("Clipping risk in sampled audio (peak at or above 99.9% full scale)")
        if any(
            abs(total / sampled_frames) / full_scale >= _BLOAT_WAV_DC_OFFSET
            for total in channel_sums
        ):
            issues.append("DC offset in sampled audio (channel mean at or above 1% full scale)")
    return {
        "supported": True,
        "issues": issues,
        "sampled_values": sampled_values,
        "fingerprint": {
            "sample_rate": sample_rate,
            "channels": channels,
            "frames": frame_count,
            "sampled_values": sampled_values,
            "sha256": fingerprint.hexdigest(),
            "waveform_signature": waveform_signature,
            "amplitude_signature": amplitude_signature,
            "amplitude_coverage": sum(
                1 << index for index, count in enumerate(envelope_sample_counts) if count
            ),
        },
    }


def _prepare_waveform_correlation(values):
    if len(values) < 16:
        return None
    mean = sum(values) / len(values)
    centered = array.array("d", (value - mean for value in values))
    energy = sum(value * value for value in centered)
    return centered, energy


def _prepared_waveform_correlation(first, second):
    if first is None or second is None:
        return None
    first_centered, first_energy = first
    second_centered, second_energy = second
    if len(first_centered) != len(second_centered):
        return None
    denominator = math.sqrt(first_energy * second_energy)
    if denominator <= 1e-12:
        return None
    covariance = sum(
        left * right
        for left, right in zip(first_centered, second_centered)
    )
    return covariance / denominator


def _waveform_correlation(first, second):
    if len(first) != len(second):
        return None
    return _prepared_waveform_correlation(
        _prepare_waveform_correlation(first),
        _prepare_waveform_correlation(second),
    )


def _duration_tolerant_waveform_correlation(first, second, duration_ratio):
    if len(first) != len(second) or len(first) < 16:
        return None
    if duration_ratio < _BLOAT_NEAR_DUPLICATE_MIN_DURATION_RATIO:
        return None
    if duration_ratio >= 1.0:
        return _waveform_correlation(first, second)

    shorter, longer = first, second
    shorter_prepared = _prepare_waveform_correlation(shorter)
    max_offset = (len(longer) - 1) * (1.0 - duration_ratio)
    best_correlation = None
    for offset in range(math.ceil(max_offset) + 1):
        resampled = array.array("f")
        for index in range(len(shorter)):
            position = min(
                len(longer) - 1,
                offset + index * duration_ratio,
            )
            lower = int(position)
            upper = min(lower + 1, len(longer) - 1)
            fraction = position - lower
            resampled.append(
                longer[lower] * (1.0 - fraction)
                + longer[upper] * fraction
            )
        correlation = _prepared_waveform_correlation(
            shorter_prepared, _prepare_waveform_correlation(resampled),
        )
        if correlation is not None and (
            best_correlation is None
            or abs(correlation) > abs(best_correlation)
        ):
            best_correlation = correlation
    return best_correlation


def _inspect_wav_health(path):
    """Samples bounded PCM windows across a WAV and returns technical review signals."""
    with wave.open(path, "rb") as audio:
        if audio.getcomptype() != "NONE":
            return {
                "supported": False, "issues": [], "sampled_values": 0,
                "fingerprint": None,
            }
        return _inspect_pcm_health(
            audio, byteorder="little", unsigned_8bit=True,
        )


def _inspect_aiff_health(path):
    """Samples bounded PCM windows across AIFF/AIFC and returns review signals."""
    audio = _AiffPCMReader(path)
    try:
        return _inspect_pcm_health(
            audio,
            byteorder=audio.byteorder,
            unsigned_8bit=False,
        )
    finally:
        audio.close()


def _read_sampled_audio_health(path, inspect_with_soundfile):
    extension = os.path.splitext(path)[1].lower()
    format_name = (
        "WAV" if extension == ".wav"
        else "AIFF" if extension in (".aif", ".aiff", ".aifc")
        else _SOUNDFILE_FORMAT_BY_EXTENSION.get(extension)
    )
    if format_name is None:
        raise _UnsupportedAudioFormat("This audio format cannot be checked")
    if extension == ".wav":
        health = _inspect_wav_health(path)
        if not health["supported"]:
            health = inspect_with_soundfile(path, "WAV")
    elif extension in (".aif", ".aiff", ".aifc"):
        try:
            health = _inspect_aiff_health(path)
        except _UnsupportedAudioFormat:
            health = inspect_with_soundfile(path, "AIFF")
    else:
        health = inspect_with_soundfile(path, format_name)
    return health


def check_audio_problems(*, paths=(), folder=None, progress_callback=None, cancel_event=None,
                         paths_callback=None):
    """Yield scoped, sampled diagnostics without changing sounds or library metadata."""
    _check_bloat_cancelled(cancel_event)
    if folder is not None and paths:
        raise ValueError("Choose selected sounds or a folder, not both.")
    if folder is not None:
        folder = os.path.abspath(os.fspath(folder))
        if not os.path.isdir(folder):
            raise NotADirectoryError(folder)
        inputs = []
        if progress_callback:
            progress_callback("Finding audio files in the chosen folder…")

        def walk_error(error):
            raise error

        for directory, subdirectories, files in os.walk(folder, onerror=walk_error):
            _check_bloat_cancelled(cancel_event)
            subdirectories[:] = [name for name in subdirectories if name not in IGNORED_DIRECTORIES]
            for name in files:
                _check_bloat_cancelled(cancel_event)
                if os.path.splitext(name)[1].lower() in AUDIO_EXTS:
                    inputs.append(os.path.join(directory, name))
                    if progress_callback and len(inputs) % 1000 == 0:
                        progress_callback(f"Finding audio files: {len(inputs):,} found…")
    else:
        inputs = list(dict.fromkeys(os.path.abspath(os.fspath(path)) for path in paths))
    decoder = None

    def inspect_with_soundfile(path, format_name):
        nonlocal decoder
        if decoder is None:
            try:
                import soundfile
            except (ImportError, OSError) as error:
                raise _UnsupportedAudioFormat(f"Audio decoder unavailable: {error}") from error
            decoder = soundfile
        return _inspect_soundfile_health(path, decoder, format_name)

    total = len(inputs)
    if paths_callback:
        paths_callback(tuple(inputs))
    if progress_callback:
        progress_callback(f"Checking sampled audio: 0 of {total:,} sounds…")
    for number, path in enumerate(inputs, 1):
        _check_bloat_cancelled(cancel_event)
        try:
            before = _bloat_audio_identity(os.stat(path))
            health = _read_sampled_audio_health(path, inspect_with_soundfile)
            if before != _bloat_audio_identity(os.stat(path)):
                raise OSError("Sound changed during its check; run the check again")
        except _UnsupportedAudioFormat as error:
            result = {"path": path, "status": "Not supported", "issues": [str(error)]}
        except (OSError, EOFError, ValueError, wave.Error) as error:
            result = {"path": path, "status": "Couldn't check", "issues": [str(error)]}
        else:
            result = {
                "path": path,
                "status": "Possible problem" if health["issues"] else "No sampled problems",
                "issues": list(health["issues"]),
            }
            if not health["supported"]:
                result.update(status="Not supported", issues=["This encoding cannot be checked"])
        yield result
        if progress_callback:
            progress_callback(f"Checking sampled audio: {number:,} of {total:,} sounds…")
    _check_bloat_cancelled(cancel_event)


def _inspect_soundfile_health(path, soundfile, expected_format):
    """Samples bounded PCM windows for a supported SoundFile format."""
    if expected_format not in soundfile.available_formats():
        raise _UnsupportedAudioFormat(
            f"SoundFile does not support {expected_format}"
        )
    try:
        info = soundfile.info(path)
        if info.format != expected_format:
            raise wave.Error(
                f"Expected {expected_format}, found {info.format}"
            )
        if info.subtype not in soundfile.available_subtypes(info.format):
            raise _UnsupportedAudioFormat(
                f"SoundFile does not support {info.subtype} in {info.format}"
            )
        audio = _SoundFilePCMReader(path, soundfile)
        try:
            return _inspect_pcm_health(
                audio, byteorder=sys.byteorder, unsigned_8bit=False,
            )
        finally:
            audio.close()
    except soundfile.LibsndfileError as error:
        raise wave.Error(str(error)) from error


def _inspect_flac_health(path, soundfile):
    """Samples bounded PCM windows across FLAC and returns review signals."""
    return _inspect_soundfile_health(path, soundfile, "FLAC")


def _inspect_audio_clutter(path, soundfile, *, cancel_event=None, progress=None):
    """Read bounded blocks; findings are listening hints, not cleanup evidence."""
    numpy = _get_bloat_numpy()
    extension = os.path.splitext(path)[1].lower()
    if soundfile is not None:
        expected_format = _SOUNDFILE_FORMAT_BY_EXTENSION.get(extension)
        if expected_format is not None and expected_format not in soundfile.available_formats():
            raise _UnsupportedAudioFormat(f"The available audio support does not support {expected_format}")
        try:
            with soundfile.SoundFile(path) as audio:
                return _audio_clutter_findings(
                    audio.frames, audio.samplerate, audio.channels,
                    lambda count: audio.read(count, dtype="float32", always_2d=True),
                    numpy, cancel_event, progress=progress,
                )
        except (soundfile.LibsndfileError, EOFError) as error:
            if extension == ".mp3":
                raise _UnsupportedAudioFormat(
                    "MP3 could not be decoded with the available audio support; "
                    f"no audio-content judgment was made: {error}"
                ) from error
            if isinstance(error, EOFError):
                raise
            raise wave.Error(str(error)) from error
    if extension == ".wav":
        audio = wave.open(path, "rb")
        byteorder, unsigned_8bit = "little", True
    elif extension in (".aif", ".aiff", ".aifc"):
        audio = _AiffPCMReader(path)
        byteorder, unsigned_8bit = audio.byteorder, False
    else:
        raise _UnsupportedAudioFormat("Audio support is unavailable for this format")
    with contextlib.closing(audio):
        width, channels = audio.getsampwidth(), audio.getnchannels()
        if width not in (1, 2, 3, 4):
            raise _UnsupportedAudioFormat("This audio encoding cannot be checked")

        def read(count):
            data = audio.readframes(count)
            if len(data) != count * width * channels:
                raise EOFError("Audio sample data is truncated")
            values = array.array("f", (
                value / (1 << (width * 8 - 1))
                for value in _iter_pcm_samples(
                    data, width, byteorder=byteorder, unsigned_8bit=unsigned_8bit,
                )
            ))
            if numpy is not None:
                return numpy.asarray(values).reshape((count, channels))
            return [values[start:start + channels] for start in range(0, len(values), channels)]

        return _audio_clutter_findings(
            audio.getnframes(), audio.getframerate(), channels, read,
            numpy, cancel_event, progress=progress,
        )


def _audio_clutter_findings(frames, rate, channels, read, numpy, cancel_event, *, progress=None):
    if frames <= 0 or rate <= 0 or channels <= 0:
        raise ValueError("The file contains no audio or invalid audio metadata")
    if channels > 32:
        raise _UnsupportedAudioFormat("More than 32 audio channels cannot be checked")
    duration = frames / rate
    processed = 0
    peak = 0.0
    first_audible = last_audible = None
    quiet_run = longest_quiet = longest_completed_quiet = near_quiet_frames = 0
    repeat_frames = max(1, round(rate * 4))
    repeat_hash = hashlib.sha256()
    repeat_position = 0
    repeat_peak = 0.0
    repeat_counts = Counter()
    recent_repeats = deque()
    most_repeats = 0
    reported_at = time.monotonic()
    if progress:
        progress(0, frames)
    while processed < frames:
        _check_bloat_cancelled(cancel_event)
        count = min(4096, frames - processed)
        block = read(count)
        if len(block) != count or any(len(row) != channels for row in (block[0], block[-1])):
            raise EOFError("Audio sample data is incomplete")
        if numpy is not None:
            if not numpy.isfinite(block).all():
                raise ValueError("The file contains invalid audio samples")
            absolute = numpy.abs(block)
            if channels == 1:
                peaks = absolute[:, 0]
            elif channels == 2:
                peaks = numpy.maximum(absolute[:, 0], absolute[:, 1])
            else:
                peaks = numpy.max(absolute, axis=1)
            quiet = peaks <= 0.0001
            boundaries = numpy.flatnonzero(quiet[1:] != quiet[:-1]) + 1
            runs = zip(itertools.chain((0,), boundaries), itertools.chain(boundaries, (count,)))
            near_quiet_frames += int(numpy.count_nonzero(peaks <= 0.001))
        else:
            peaks = [max(abs(value) for value in row) for row in block]
            if not all(math.isfinite(value) for row in block for value in row):
                raise ValueError("The file contains invalid audio samples")
            quiet = [value <= 0.0001 for value in peaks]
            boundaries = [index for index in range(1, count) if quiet[index] != quiet[index - 1]]
            runs = zip([0, *boundaries], [*boundaries, count])
            near_quiet_frames += sum(value <= 0.001 for value in peaks)
        peak = max(peak, float(peaks.max()) if numpy is not None else max(peaks))
        for start, end in runs:
            if quiet[start]:
                quiet_run += int(end - start)
                longest_quiet = max(longest_quiet, quiet_run)
            else:
                longest_completed_quiet = max(longest_completed_quiet, quiet_run)
                if first_audible is None:
                    first_audible = processed + int(start)
                last_audible = processed + int(end) - 1
                quiet_run = 0
        if duration >= 30:
            start = 0
            while start < count:
                end = min(count, start + repeat_frames - repeat_position)
                section = block[start:end]
                encoded = (section.tobytes() if numpy is not None else
                           array.array("f", (value for row in section for value in row)).tobytes())
                repeat_hash.update(encoded)
                section_peaks = peaks[start:end]
                repeat_peak = max(repeat_peak, float(section_peaks.max()) if numpy is not None
                                  else max(section_peaks))
                repeat_position += end - start
                if repeat_position == repeat_frames:
                    key = repeat_hash.digest() if repeat_peak > 0.001 else None
                    if len(recent_repeats) == 256:
                        expired = recent_repeats.popleft()
                        if expired is not None:
                            repeat_counts[expired] -= 1
                            if not repeat_counts[expired]:
                                del repeat_counts[expired]
                    recent_repeats.append(key)
                    if key is not None:
                        repeat_counts[key] += 1
                        most_repeats = max(most_repeats, repeat_counts[key])
                    repeat_hash = hashlib.sha256()
                    repeat_position = 0
                    repeat_peak = 0.0
                start = end
        processed += count
        if progress and (processed == frames or time.monotonic() - reported_at >= 0.25):
            progress(processed, frames)
            reported_at = time.monotonic()
    _check_bloat_cancelled(cancel_event)
    findings = []
    leading = frames if first_audible is None else first_audible
    trailing = 0 if last_audible is None else frames - last_audible - 1
    padding = leading + trailing
    if duration <= _BLOAT_SHORT_SOUND_SECONDS and first_audible is not None:
        padding = leading
        dead_frames = max(padding, longest_completed_quiet)
    else:
        dead_frames = max(padding, longest_quiet)
    if dead_frames >= rate * 2 and dead_frames >= frames * 0.5:
        where = ("throughout the recording" if first_audible is None else
                 "before/after the sound" if padding >= longest_quiet else "inside the recording")
        findings.append(
            f"Excessive dead space: {dead_frames / rate:.1f} of {duration:.1f} seconds "
            f"({dead_frames / frames:.0%}) contain almost no audio {where}; listen before deciding"
        )
    if duration >= 2 and peak >= 0.1 and frames - near_quiet_frames <= rate * 0.05:
        findings.append(
            "Mostly quiet with a brief spike: almost all audio is very quiet and the louder "
            "part lasts at most 0.05 seconds; check whether it is useful"
        )
    if most_repeats >= 3:
        findings.append(
            f"Repeated passage: the same 4-second audio section occurs at least {most_repeats} "
            "times in this long recording; a shorter sample may suffice, but repetition may be intentional"
        )
    return findings


class _BloatProjectScanLimit(ValueError):
    pass


class _BloatProjectReader:
    def __init__(self, stream, limit):
        self._stream = stream
        self._limit = limit
        self.bytes_read = 0

    def read(self, size=-1):
        remaining = self._limit - self.bytes_read
        if size < 0:
            size = remaining + 1
        else:
            size = min(size, remaining + 1)
        data = self._stream.read(size)
        self.bytes_read += len(data)
        if self.bytes_read > self._limit:
            raise _BloatProjectScanLimit(
                "Ableton project XML exceeds the scan size limit"
            )
        return data


def _ableton_xml_tag(name):
    return name.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _read_ableton_file_references(path, max_expanded_bytes):
    reader = None
    compressed_stream = None
    references = []
    try:
        source_context = (
            open(path, "rb")
            if isinstance(path, (str, bytes, os.PathLike))
            else contextlib.nullcontext(path)
        )
        with source_context as source:
            is_compressed = source.read(2) == b"\x1f\x8b"
            source.seek(0)
            if is_compressed:
                compressed_stream = gzip.GzipFile(fileobj=source, mode="rb")
                stream = compressed_stream
            else:
                stream = source
            reader = _BloatProjectReader(stream, max_expanded_bytes)
            parser = expat.ParserCreate()
            parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

            def reject_document_type(*_):
                raise ValueError("Ableton project document types are not supported")

            parser.StartDoctypeDeclHandler = reject_document_type
            parser.ExternalEntityRefHandler = lambda *_: 0
            element_stack = []
            file_ref_stack = []
            root_seen = False

            def start_element(name, attributes):
                nonlocal root_seen
                tag = _ableton_xml_tag(name)
                ancestors = tuple(element_stack)
                if not element_stack:
                    if tag != "Ableton":
                        raise ValueError("Not an Ableton Live Set document")
                    root_seen = True
                element_stack.append(tag)
                if tag == "FileRef":
                    file_ref_stack.append({
                        "depth": len(element_stack),
                        "ancestors": ancestors,
                        "relative_path_type": None,
                        "relative_path": None,
                        "path": None,
                    })
                elif (
                    file_ref_stack
                    and len(element_stack) == file_ref_stack[-1]["depth"] + 1
                ):
                    if tag == "RelativePathType":
                        file_ref_stack[-1]["relative_path_type"] = attributes.get("Value")
                    elif tag == "RelativePath":
                        file_ref_stack[-1]["relative_path"] = attributes.get("Value")
                    elif tag == "Path":
                        file_ref_stack[-1]["path"] = attributes.get("Value")

            def end_element(name):
                tag = _ableton_xml_tag(name)
                if not element_stack or element_stack[-1] != tag:
                    raise ValueError("Malformed Ableton Live Set element nesting")
                if (
                    tag == "FileRef"
                    and file_ref_stack
                    and len(element_stack) == file_ref_stack[-1]["depth"]
                ):
                    reference = file_ref_stack.pop()
                    ancestors = reference["ancestors"]
                    if (
                        "OriginalFileRef" not in ancestors
                        and (
                            reference["relative_path"]
                            or reference["path"]
                        )
                    ):
                        if len(references) >= _BLOAT_PROJECT_MAX_REFERENCES_PER_FILE:
                            raise _BloatProjectScanLimit(
                                "Ableton project has too many file references"
                            )
                        references.append((
                            reference["relative_path_type"],
                            reference["relative_path"],
                            reference["path"],
                            "SampleRef" in ancestors,
                        ))
                element_stack.pop()

            parser.StartElementHandler = start_element
            parser.EndElementHandler = end_element
            while True:
                block = reader.read(64 * 1024)
                if not block:
                    parser.Parse(b"", True)
                    break
                parser.Parse(block, False)
            if not root_seen:
                raise ValueError("Ableton Live Set document is empty")
    except _BloatProjectScanLimit as error:
        return None, reader.bytes_read if reader is not None else 0, str(error), True
    except (
        OSError, EOFError, ValueError, expat.ExpatError, zlib.error, RecursionError,
        zipfile.BadZipFile, RuntimeError,
    ) as error:
        return None, reader.bytes_read if reader is not None else 0, str(error), False
    finally:
        if compressed_stream is not None:
            compressed_stream.close()
    return references, reader.bytes_read, None, False


def _project_path_key(path):
    return os.path.normcase(os.path.abspath(os.path.normpath(path)))


def _validate_external_project_roots(library_root, project_roots):
    if project_roots is None:
        return []
    if isinstance(project_roots, (str, os.PathLike)):
        project_roots = [project_roots]
    if not isinstance(project_roots, (list, tuple, set)):
        raise ValueError("Additional project roots must be a path or a collection of paths.")
    library_key = _project_path_key(library_root)
    roots = set()
    for candidate in project_roots:
        candidate = os.fspath(candidate)
        if not isinstance(candidate, str):
            raise ValueError("Additional project root paths must be text paths.")
        path = os.path.abspath(os.path.normpath(candidate))
        if os.path.islink(path) or not os.path.isdir(path):
            raise NotADirectoryError(path)
        path_key = _project_path_key(path)
        try:
            common = os.path.normcase(os.path.commonpath((library_key, path_key)))
        except ValueError:
            common = None
        if common in (library_key, path_key):
            raise ValueError(
                "Additional project roots must not overlap the selected User Library."
            )
        for existing in roots:
            existing_key = _project_path_key(existing)
            try:
                shared = os.path.normcase(
                    os.path.commonpath((existing_key, path_key))
                )
            except ValueError:
                shared = None
            if shared in (existing_key, path_key):
                raise ValueError("Additional project roots must not overlap each other.")
        roots.add(path)
    return sorted(roots, key=str.casefold)


def _ableton_reference_path_keys(
    project_path, library_root, library_root_key,
    relative_path_type, relative_path, absolute_path, *, allow_project_relative=True,
):
    if relative_path_type in (None, ""):
        path_type = None
    else:
        try:
            path_type = int(relative_path_type)
        except (TypeError, ValueError):
            path_type = -1
    project_directory = os.path.dirname(project_path)
    keys = set()
    for field, raw_value in (
        ("Path", absolute_path),
        ("RelativePath", relative_path),
    ):
        if not isinstance(raw_value, str) or not raw_value.strip() or "\x00" in raw_value:
            continue
        raw_path = raw_value.strip().replace("\\", os.sep).replace("/", os.sep)
        if os.path.isabs(raw_path):
            candidate = raw_path
        elif ntpath.isabs(raw_path):
            continue
        elif field == "RelativePath" and path_type == 6:
            candidate = os.path.join(library_root, raw_path)
        elif path_type in (None, 3):
            if not allow_project_relative:
                continue
            candidate = os.path.join(project_directory, raw_path)
        else:
            continue
        key = _project_path_key(candidate)
        try:
            inside_root = os.path.normcase(
                os.path.commonpath((library_root_key, key))
            ) == library_root_key
        except ValueError:
            inside_root = False
        if inside_root:
            keys.add(key)
    return keys


def _verify_archive_extracted_pair(
    archive_path, extracted_directory, max_bytes,
):
    try:
        compressed_size = os.path.getsize(archive_path)
    except OSError as error:
        return None, str(error), False, 0
    if compressed_size > _BLOAT_ARCHIVE_PAIR_MAX_COMPRESSED_BYTES:
        return None, "ZIP exceeds the compressed archive-pair scan limit", True, 0
    try:
        with zipfile.ZipFile(archive_path) as archive:
            infos = [
                info for info in archive.infolist()
                if not info.is_dir() and not info.filename.endswith(("/", "\\"))
            ]
            if len(infos) > _BLOAT_ARCHIVE_PAIR_MAX_ENTRIES:
                return None, "ZIP exceeds the archive-pair entry limit", True, 0
            archive_bytes = sum(info.file_size for info in infos)
            if archive_bytes > max_bytes:
                return None, "ZIP exceeds the archive-pair expanded-size limit", True, 0
        summary = archive_import.inspect_archive(archive_path)
        if summary["entries"] != len(infos):
            return None, "ZIP content changed during archive-pair inspection", False, 0
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        return None, str(error), False, 0

    extracted_files = {}
    visited_files = 0
    try:
        for directory, directories, filenames in os.walk(
            extracted_directory, topdown=True, followlinks=False,
        ):
            retained_directories = []
            for name in directories:
                path = os.path.join(directory, name)
                if os.path.islink(path):
                    return None, "Extracted folder contains a linked directory", True, 0
                retained_directories.append(name)
            directories[:] = retained_directories
            for filename in filenames:
                visited_files += 1
                if visited_files > _BLOAT_ARCHIVE_PAIR_MAX_ENTRIES:
                    return None, "Extracted folder exceeds the archive-pair entry limit", True, 0
                path = os.path.join(directory, filename)
                file_stat = os.lstat(path)
                if stat.S_ISLNK(file_stat.st_mode):
                    return None, "Extracted folder contains a linked file", True, 0
                if not stat.S_ISREG(file_stat.st_mode):
                    return None, "Extracted folder contains a non-regular file", True, 0
                relative_path = os.path.relpath(path, extracted_directory)
                key = relative_path.replace("\\", "/").casefold()
                if key in extracted_files:
                    return None, "Extracted folder has case-colliding paths", True, 0
                extracted_files[key] = (path, file_stat.st_size)
    except OSError as error:
        return None, str(error), False, 0

    names = [item["name"] for item in summary["files"]]
    if not names:
        return None, None, False, 0
    variants = [names]
    first_segments = {
        name.split("/", 1)[0].casefold()
        for name in names if "/" in name
    }
    if (
        len(first_segments) == 1
        and all("/" in name for name in names)
    ):
        common_segment = next(iter(first_segments))
        variants.append([
            name.split("/", 1)[1]
            if name.split("/", 1)[0].casefold() == common_segment
            else name
            for name in names
        ])

    bytes_checked = 0
    try:
        with zipfile.ZipFile(archive_path) as archive:
            infos = [
                info for info in archive.infolist()
                if not info.is_dir() and not info.filename.endswith(("/", "\\"))
            ]
            for names_variant in variants:
                expected = {
                    name.casefold(): (item["size"], info)
                    for name, item, info in zip(
                        names_variant, summary["files"], infos,
                    )
                }
                if (
                    len(expected) != len(infos)
                    or set(expected) != set(extracted_files)
                    or any(
                        expected[key][0] != extracted_files[key][1]
                        for key in expected if key in extracted_files
                    )
                ):
                    continue
                matches = True
                for key, (_size, info) in expected.items():
                    extracted_path = extracted_files[key][0]
                    with archive.open(info, "r") as archived, open(
                        extracted_path, "rb",
                    ) as extracted:
                        while True:
                            archived_chunk = archived.read(1024 * 1024)
                            extracted_chunk = extracted.read(1024 * 1024)
                            bytes_checked += len(archived_chunk)
                            if archived_chunk != extracted_chunk:
                                matches = False
                                break
                            if not archived_chunk:
                                break
                    if not matches:
                        break
                if matches:
                    return {
                        "archive_path": archive_path,
                        "extracted_directory": extracted_directory,
                        "file_count": len(infos),
                        "bytes_verified": archive_bytes,
                    }, None, False, bytes_checked
    except (
        OSError, RuntimeError, EOFError, NotImplementedError, zipfile.BadZipFile,
    ) as error:
        return None, str(error), False, bytes_checked
    return None, None, False, bytes_checked


def _scan_ableton_project_usage(
    library_root, records, additional_project_roots=(), *, scan_audio=True,
    progress_callback=None, cancel_event=None,
):
    _check_bloat_cancelled(cancel_event)
    root = os.path.abspath(library_root)
    additional_project_roots = _validate_external_project_roots(
        root, additional_project_roots,
    )
    root_key = _project_path_key(root)
    audio_records = [
        record for record in records
        if os.path.splitext(record["path"])[1].lower() in AUDIO_EXTS
    ]
    indexed_paths = {
        _project_path_key(record["path"]): record["path"]
        for record in audio_records
    }
    audio_records = [
        record for record in audio_records
        if not serum_presets.is_review_protected(record["path"])
    ]
    asset_audit = {
        "unindexed_audio_count": 0,
        "unindexed_audio_bytes": 0,
        "unindexed_audio_paths": [],
        "missing_indexed_audio_count": 0,
        "missing_indexed_audio_paths": [],
        "orphaned_asd_sidecar_count": 0,
        "orphaned_asd_sidecar_paths": [],
        "asset_type_counts": {
            "audio": 0,
            "MIDI": 0,
            "preset/native": 0,
            "Live Set/project pack": 0,
            "ZIP archive": 0,
        },
        "largest_indexed_audio": [],
        "oldest_indexed_audio": [],
        "archive_pair_candidate_count": 0,
        "verified_archive_pairs": [],
        "archive_pair_scan_complete": True,
        "archive_pair_scan_limited": False,
        "archive_pair_scan_error_count": 0,
        "archive_pair_scan_errors": [],
        "scan_complete": True,
        "scan_error_count": 0,
        "details_truncated": False,
        "scan_errors": [],
        "legacy_folder_inventory": {
            "roots": [], "scan_complete": True, "error_count": 0,
        },
    }
    legacy_roots = {}

    def legacy_root_for(path):
        try:
            relative = os.path.relpath(path, root)
        except ValueError:
            return None
        parts = relative.split(os.sep)
        if not parts or parts[0].casefold() not in {"imported", "processed"}:
            return None
        root_path = os.path.join(root, parts[0])
        return legacy_roots.setdefault(root_path, {
            "name": parts[0], "path": root_path, "file_count": 0,
            "total_bytes": 0, "extension_counts": {},
            "audio_file_count": 0, "audio_duration_seconds": 0.0,
            "audio_duration_files": 0, "audio_duration_checked_count": 0,
            "audio_duration_unreadable_count": 0,
            "audio_duration_scan_complete": True,
            "audio_duration_scan_limited": False,
            "nested_directory_count": 0, "max_depth": 0,
            "top_level_folders": [], "scan_complete": True, "error_count": 0,
        })

    def record_inventory_error(path, error):
        asset_audit["scan_complete"] = False
        asset_audit["scan_error_count"] += 1
        legacy = legacy_root_for(path)
        if legacy is not None:
            legacy["scan_complete"] = False
            legacy["audio_duration_scan_complete"] = False
            legacy["error_count"] += 1
            asset_audit["legacy_folder_inventory"]["scan_complete"] = False
            asset_audit["legacy_folder_inventory"]["error_count"] += 1
        if len(asset_audit["scan_errors"]) < _BLOAT_PROJECT_ERROR_DETAIL_LIMIT:
            asset_audit["scan_errors"].append({
                "path": os.fspath(path),
                "reason": str(error),
            })

    duration_soundfile = None
    duration_soundfile_checked = False

    def legacy_audio_duration(path):
        nonlocal duration_soundfile, duration_soundfile_checked
        extension = os.path.splitext(path)[1].lower()
        try:
            if extension == ".wav":
                with wave.open(path, "rb") as audio:
                    frames = audio.getnframes()
                    sample_rate = audio.getframerate()
                if frames >= 0 and sample_rate > 0:
                    return frames / sample_rate
            elif extension in {".aif", ".aiff", ".aifc"}:
                audio = _AiffPCMReader(path)
                try:
                    return audio.getnframes() / audio.getframerate()
                finally:
                    audio.close()
        except (_UnsupportedAudioFormat, EOFError, OSError, ValueError, wave.Error):
            pass

        if not duration_soundfile_checked:
            duration_soundfile_checked = True
            try:
                import soundfile as imported_soundfile
            except (ImportError, OSError):
                duration_soundfile = None
            else:
                duration_soundfile = imported_soundfile
        if duration_soundfile is None:
            return None
        try:
            info = duration_soundfile.info(path)
        except duration_soundfile.LibsndfileError:
            return None
        if info.frames < 0 or info.samplerate <= 0:
            return None
        duration = info.frames / info.samplerate
        return duration if math.isfinite(duration) else None

    indexed_audio_stats = []
    archive_pair_candidates = []
    for record in audio_records:
        _check_bloat_cancelled(cancel_event)
        path = record["path"]
        try:
            file_stat = os.lstat(path)
        except FileNotFoundError:
            asset_audit["missing_indexed_audio_count"] += 1
            if (
                len(asset_audit["missing_indexed_audio_paths"])
                < _BLOAT_PROJECT_DETAIL_LIMIT
            ):
                asset_audit["missing_indexed_audio_paths"].append(path)
        except OSError as error:
            record_inventory_error(path, error)
        else:
            if stat.S_ISLNK(file_stat.st_mode):
                record_inventory_error(path, "Indexed audio is a symbolic link")
            elif not stat.S_ISREG(file_stat.st_mode):
                asset_audit["missing_indexed_audio_count"] += 1
                if (
                    len(asset_audit["missing_indexed_audio_paths"])
                    < _BLOAT_PROJECT_DETAIL_LIMIT
                ):
                    asset_audit["missing_indexed_audio_paths"].append(path)
            else:
                indexed_audio_stats.append({
                    "path": path,
                    "size": file_stat.st_size,
                    "modified_ns": file_stat.st_mtime_ns,
                    "modified_utc": datetime.datetime.fromtimestamp(
                        file_stat.st_mtime, datetime.timezone.utc,
                    ).isoformat(timespec="seconds"),
                })

    usage = {
        "audio_asset_count": len(audio_records),
        "project_files_found": 0,
        "project_files_scanned": 0,
        "project_files_unreadable": 0,
        "project_files_skipped": 0,
        "external_project_files_found": 0,
        "external_project_files_scanned": 0,
        "external_project_roots": additional_project_roots,
        "project_packs_found": 0,
        "project_packs_scanned": 0,
        "project_packs_unreadable": 0,
        "project_packs_skipped": 0,
        "project_pack_sets_found": 0,
        "project_pack_sets_scanned": 0,
        "project_pack_sets_unreadable": 0,
        "project_pack_sets_skipped": 0,
        "sample_file_references": 0,
        "matched_project_references": 0,
        "unmatched_project_references": 0,
        "additional_file_references": 0,
        "matched_additional_file_references": 0,
        "unmatched_additional_file_references": 0,
        "additional_reference_asset_count": 0,
        "referenced_asset_count": 0,
        "unreferenced_asset_count": 0,
        "unassessed_asset_count": 0,
        "directory_scan_error_count": 0,
        "linked_directories_skipped": 0,
        "linked_project_files_skipped": 0,
        "expanded_xml_bytes_scanned": 0,
        "project_scan_complete": True,
        "project_scan_limited": False,
        "scan_errors": [],
        "referenced_assets": [],
        "additional_referenced_assets": [],
        "unreferenced_assets": [],
        "details_truncated": False,
    }
    project_references = {}
    project_reference_counts = {}
    additional_project_references = {}
    additional_project_reference_counts = {}
    expanded_bytes_total = 0
    visited_directories = 0

    def record_error(path, error):
        usage["project_scan_complete"] = False
        if len(usage["scan_errors"]) < _BLOAT_PROJECT_ERROR_DETAIL_LIMIT:
            usage["scan_errors"].append({
                "path": os.fspath(path),
                "reason": str(error),
            })

    def record_references(project_path, references, *, from_pack=False):
        project_key = _project_path_key(project_path)
        for path_type, relative_path, absolute_path, is_sample_reference in references:
            _check_bloat_cancelled(cancel_event)
            if is_sample_reference:
                usage["sample_file_references"] += 1
            else:
                usage["additional_file_references"] += 1
            matched_keys = {
                key
                for key in _ableton_reference_path_keys(
                    project_path, root, root_key,
                    path_type, relative_path, absolute_path,
                    allow_project_relative=not from_pack,
                )
                if key in indexed_paths
            }
            if not matched_keys:
                usage[
                    "unmatched_project_references"
                    if is_sample_reference
                    else "unmatched_additional_file_references"
                ] += 1
                continue
            project_map = (
                project_references
                if is_sample_reference else additional_project_references
            )
            count_map = (
                project_reference_counts
                if is_sample_reference else additional_project_reference_counts
            )
            for key in matched_keys:
                project_map.setdefault(key, set()).add(project_key)
                count_map[key] = count_map.get(key, 0) + 1
                usage[
                    "matched_project_references"
                    if is_sample_reference
                    else "matched_additional_file_references"
                ] += 1

    def scan_live_set(project_path, *, external=False):
        nonlocal expanded_bytes_total, stop_scan
        _check_bloat_cancelled(cancel_event)
        if (
            usage["project_files_found"] + usage["project_pack_sets_found"]
            >= _BLOAT_PROJECT_MAX_FILES
        ):
            usage["project_scan_complete"] = False
            usage["project_scan_limited"] = True
            record_error(project_path, "Ableton project file scan limit reached")
            stop_scan = True
            return
        usage["project_files_found"] += 1
        if external:
            usage["external_project_files_found"] += 1
        if os.path.islink(project_path):
            usage["linked_project_files_skipped"] += 1
            usage["project_files_skipped"] += 1
            usage["project_scan_complete"] = False
            record_error(project_path, "Linked Live Set was not scanned")
            return
        if not os.path.isfile(project_path):
            usage["project_files_skipped"] += 1
            usage["project_scan_complete"] = False
            record_error(project_path, "Non-regular Live Set file was not scanned")
            return
        try:
            compressed_size = os.path.getsize(project_path)
        except OSError as error:
            usage["project_files_unreadable"] += 1
            record_error(project_path, error)
            return
        if compressed_size > _BLOAT_PROJECT_MAX_COMPRESSED_BYTES:
            usage["project_files_skipped"] += 1
            usage["project_scan_complete"] = False
            usage["project_scan_limited"] = True
            record_error(project_path, "Compressed Live Set exceeds the scan size limit")
            return
        remaining_total = (
            _BLOAT_PROJECT_MAX_TOTAL_EXPANDED_BYTES - expanded_bytes_total
        )
        if remaining_total <= 0:
            usage["project_scan_complete"] = False
            usage["project_scan_limited"] = True
            record_error(project_path, "Total Ableton project XML scan limit reached")
            stop_scan = True
            return
        references, expanded_bytes, error, limited = _read_ableton_file_references(
            project_path,
            min(_BLOAT_PROJECT_MAX_EXPANDED_BYTES, remaining_total),
        )
        expanded_bytes_total += expanded_bytes
        usage["expanded_xml_bytes_scanned"] = expanded_bytes_total
        if error is not None:
            usage["project_scan_complete"] = False
            if limited:
                usage["project_scan_limited"] = True
                usage["project_files_skipped"] += 1
            else:
                usage["project_files_unreadable"] += 1
            record_error(project_path, error)
            if expanded_bytes_total >= _BLOAT_PROJECT_MAX_TOTAL_EXPANDED_BYTES:
                stop_scan = True
            return
        usage["project_files_scanned"] += 1
        if external:
            usage["external_project_files_scanned"] += 1
        record_references(project_path, references)

    def directory_error(error):
        usage["directory_scan_error_count"] += 1
        record_error(getattr(error, "filename", None) or library_root, error)
        record_inventory_error(getattr(error, "filename", None) or library_root, error)
        asset_audit["legacy_folder_inventory"]["scan_complete"] = False
        asset_audit["archive_pair_scan_complete"] = False

    stop_scan = False
    scanned_files = 0
    for directory, directories, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=directory_error,
    ):
        _check_bloat_cancelled(cancel_event)
        if serum_presets.is_resource_path(directory):
            directories[:] = []
            continue
        if _project_path_key(directory) == root_key:
            for name in directories:
                if name.casefold() in {"imported", "processed"}:
                    legacy_root_for(os.path.join(directory, name))
        visited_directories += 1
        if visited_directories > _BLOAT_PROJECT_MAX_DIRECTORIES:
            usage["project_scan_complete"] = False
            usage["project_scan_limited"] = True
            record_error(directory, "Ableton project directory scan limit reached")
            record_inventory_error(
                directory, "Library inventory directory limit reached",
            )
            asset_audit["legacy_folder_inventory"]["scan_complete"] = False
            break
        retained_directories = []
        sibling_directories = {}
        for name in sorted(directories, key=str.casefold):
            directory_path = os.path.join(directory, name)
            if serum_presets.is_resource_path(directory_path):
                continue
            if os.path.islink(directory_path):
                usage["linked_directories_skipped"] += 1
                usage["project_scan_complete"] = False
                asset_audit["archive_pair_scan_complete"] = False
                record_inventory_error(
                    directory_path, "Linked directory was not scanned",
                )
            else:
                retained_directories.append(name)
                sibling_directories[name.casefold()] = directory_path
        directories[:] = retained_directories
        relative_directory = os.path.relpath(directory, root)
        if relative_directory != ".":
            directory_parts = relative_directory.split(os.sep)
            if directory_parts[0].casefold() in {"imported", "processed"}:
                legacy = legacy_root_for(directory)
                depth = len(directory_parts) - 1
                legacy["max_depth"] = max(legacy["max_depth"], depth)
                if depth:
                    legacy["nested_directory_count"] += 1
                    if depth == 1 and len(legacy["top_level_folders"]) < 20:
                        folder_name = directory_parts[1]
                        if folder_name not in legacy["top_level_folders"]:
                            legacy["top_level_folders"].append(folder_name)

        for filename in sorted(filenames, key=str.casefold):
            _check_bloat_cancelled(cancel_event)
            file_path = os.path.join(directory, filename)
            if serum_presets.is_review_protected(file_path):
                continue
            scanned_files += 1
            if progress_callback and scanned_files % 10000 == 0:
                progress_callback(
                    f"Scanning projects and Library folders: {scanned_files:,} files checked…"
                )
            extension = os.path.splitext(filename)[1].lower()
            legacy = legacy_root_for(file_path)
            if legacy is not None:
                try:
                    legacy_stat = os.lstat(file_path)
                except OSError as error:
                    record_inventory_error(file_path, error)
                else:
                    if stat.S_ISLNK(legacy_stat.st_mode):
                        record_inventory_error(
                            file_path, "Linked file in legacy folder was not scanned",
                        )
                    elif stat.S_ISREG(legacy_stat.st_mode):
                        legacy["file_count"] += 1
                        legacy["total_bytes"] += legacy_stat.st_size
                        extensions = legacy["extension_counts"]
                        extension_key = extension or "(no extension)"
                        if extension_key in extensions:
                            extensions[extension_key] += 1
                        elif len(extensions) < 100:
                            extensions[extension_key] = 1
                        else:
                            extensions["(other extensions)"] = (
                                extensions.get("(other extensions)", 0) + 1
                            )
                        if extension in AUDIO_EXTS:
                            legacy["audio_file_count"] += 1
                            if not scan_audio:
                                legacy["audio_duration_scan_complete"] = False
                            elif (
                                legacy["audio_duration_checked_count"]
                                >= _BLOAT_LEGACY_DURATION_MAX_FILES
                            ):
                                legacy["audio_duration_scan_complete"] = False
                                legacy["audio_duration_scan_limited"] = True
                            else:
                                legacy["audio_duration_checked_count"] += 1
                                try:
                                    duration = legacy_audio_duration(file_path)
                                except (
                                    EOFError, OSError, ValueError, wave.Error,
                                    _UnsupportedAudioFormat,
                                ):
                                    duration = None
                                if duration is None:
                                    legacy["audio_duration_unreadable_count"] += 1
                                    legacy["audio_duration_scan_complete"] = False
                                else:
                                    legacy["audio_duration_seconds"] += duration
                                    legacy["audio_duration_files"] += 1
            if extension in AUDIO_EXTS:
                asset_audit["asset_type_counts"]["audio"] += 1
            elif extension in (".mid", ".midi"):
                asset_audit["asset_type_counts"]["MIDI"] += 1
            elif extension in SUPPORTED_PRESET_EXTS:
                asset_audit["asset_type_counts"]["preset/native"] += 1
            elif extension in (".als", ".alp"):
                asset_audit["asset_type_counts"]["Live Set/project pack"] += 1
            elif extension == ".zip":
                asset_audit["asset_type_counts"]["ZIP archive"] += 1
            if extension in AUDIO_EXTS:
                try:
                    file_stat = os.lstat(file_path)
                except OSError as error:
                    record_inventory_error(
                        file_path, error,
                    )
                else:
                    if stat.S_ISLNK(file_stat.st_mode):
                        record_inventory_error(
                            file_path, "Linked audio file was not scanned",
                        )
                    elif (
                        stat.S_ISREG(file_stat.st_mode)
                        and _project_path_key(file_path) not in indexed_paths
                    ):
                        asset_audit["unindexed_audio_count"] += 1
                        asset_audit["unindexed_audio_bytes"] += file_stat.st_size
                        if (
                            len(asset_audit["unindexed_audio_paths"])
                            < _BLOAT_PROJECT_DETAIL_LIMIT
                        ):
                            asset_audit["unindexed_audio_paths"].append(file_path)
            elif extension == ".asd":
                try:
                    sidecar_stat = os.lstat(file_path)
                except OSError as error:
                    record_inventory_error(file_path, error)
                else:
                    if stat.S_ISLNK(sidecar_stat.st_mode):
                        record_inventory_error(
                            file_path, "Linked analysis sidecar was not scanned",
                        )
                    elif stat.S_ISREG(sidecar_stat.st_mode):
                        audio_path = file_path[:-len(extension)]
                        audio_extension = os.path.splitext(audio_path)[1].lower()
                        if audio_extension in AUDIO_EXTS:
                            try:
                                audio_stat = os.lstat(audio_path)
                            except FileNotFoundError:
                                asset_audit["orphaned_asd_sidecar_count"] += 1
                                if (
                                    len(asset_audit["orphaned_asd_sidecar_paths"])
                                    < _BLOAT_PROJECT_DETAIL_LIMIT
                                ):
                                    asset_audit["orphaned_asd_sidecar_paths"].append(
                                        file_path
                                    )
                            except OSError as error:
                                record_inventory_error(audio_path, error)
                            else:
                                if stat.S_ISLNK(audio_stat.st_mode):
                                    record_inventory_error(
                                        audio_path,
                                        "Linked audio target of analysis sidecar "
                                        "was not scanned",
                                    )
                                elif not stat.S_ISREG(audio_stat.st_mode):
                                    asset_audit["orphaned_asd_sidecar_count"] += 1
                                    if (
                                        len(asset_audit["orphaned_asd_sidecar_paths"])
                                        < _BLOAT_PROJECT_DETAIL_LIMIT
                                    ):
                                        asset_audit["orphaned_asd_sidecar_paths"].append(
                                            file_path
                                        )
            elif extension == ".zip":
                if os.path.islink(file_path):
                    asset_audit["archive_pair_scan_complete"] = False
                    asset_audit["archive_pair_scan_error_count"] += 1
                else:
                    extracted_directory = sibling_directories.get(
                        os.path.splitext(filename)[0].casefold()
                    )
                    if extracted_directory is not None:
                        asset_audit["archive_pair_candidate_count"] += 1
                        if (
                            len(archive_pair_candidates)
                            >= _BLOAT_ARCHIVE_PAIR_MAX_CANDIDATES
                        ):
                            asset_audit["archive_pair_scan_complete"] = False
                            asset_audit["archive_pair_scan_limited"] = True
                        else:
                            archive_pair_candidates.append((
                                file_path, extracted_directory,
                            ))
            if extension == ".alp":
                if usage["project_packs_found"] >= _BLOAT_PROJECT_MAX_PACKS:
                    usage["project_scan_complete"] = False
                    usage["project_scan_limited"] = True
                    record_error(file_path, "Ableton project pack scan limit reached")
                    stop_scan = True
                    break
                usage["project_packs_found"] += 1
                if os.path.islink(file_path):
                    usage["project_packs_skipped"] += 1
                    usage["project_scan_complete"] = False
                    record_error(file_path, "Linked Ableton project pack was not scanned")
                    continue
                try:
                    compressed_size = os.path.getsize(file_path)
                except OSError as error:
                    usage["project_packs_unreadable"] += 1
                    record_error(file_path, error)
                    continue
                if compressed_size > _BLOAT_PROJECT_PACK_MAX_COMPRESSED_BYTES:
                    usage["project_packs_skipped"] += 1
                    usage["project_scan_complete"] = False
                    usage["project_scan_limited"] = True
                    record_error(file_path, "Compressed Ableton project pack exceeds the scan limit")
                    continue
                pack_sets = []
                pack_expanded_bytes = 0
                try:
                    with zipfile.ZipFile(file_path) as project_pack:
                        infos = project_pack.infolist()
                        if len(infos) > _BLOAT_PROJECT_PACK_MAX_ENTRIES:
                            raise _BloatProjectScanLimit(
                                "Ableton project pack exceeds the entry limit"
                            )
                        seen_pack_paths = set()
                        for info in infos:
                            if info.is_dir() or info.filename.endswith(("/", "\\")):
                                continue
                            if os.path.splitext(info.filename)[1].casefold() != ".als":
                                continue
                            usage["project_pack_sets_found"] += 1
                            if (
                                usage["project_files_found"]
                                + usage["project_pack_sets_found"]
                                > _BLOAT_PROJECT_MAX_FILES
                            ):
                                raise _BloatProjectScanLimit(
                                    "Ableton project file scan limit reached"
                                )
                            try:
                                member_parts = archive_import._safe_member_path(
                                    info.filename,
                                )
                            except ValueError as error:
                                usage["project_pack_sets_skipped"] += 1
                                usage["project_scan_complete"] = False
                                record_error(file_path, error)
                                continue
                            member_key = tuple(
                                part.casefold() for part in member_parts
                            )
                            if member_key in seen_pack_paths:
                                raise ValueError(
                                    "Ableton project pack contains duplicate member paths"
                                )
                            seen_pack_paths.add(member_key)
                            mode = (info.external_attr >> 16) & 0o170000
                            if stat.S_ISLNK(mode):
                                usage["project_pack_sets_skipped"] += 1
                                usage["project_scan_complete"] = False
                                record_error(
                                    file_path,
                                    f"Linked Live Set in project pack was not scanned: {info.filename}",
                                )
                                continue
                            remaining_total = (
                                _BLOAT_PROJECT_MAX_TOTAL_EXPANDED_BYTES
                                - expanded_bytes_total - pack_expanded_bytes
                            )
                            if (
                                info.file_size < 0
                                or info.file_size > _BLOAT_PROJECT_MAX_EXPANDED_BYTES
                                or info.file_size > remaining_total
                            ):
                                usage["project_pack_sets_skipped"] += 1
                                usage["project_scan_complete"] = False
                                usage["project_scan_limited"] = True
                                record_error(
                                    file_path,
                                    f"Embedded Live Set exceeds the scan limit: {info.filename}",
                                )
                                continue
                            pack_expanded_bytes += info.file_size
                            pack_sets.append(info)
                        usage["project_packs_scanned"] += 1
                        for info in pack_sets:
                            remaining_total = (
                                _BLOAT_PROJECT_MAX_TOTAL_EXPANDED_BYTES
                                - expanded_bytes_total
                            )
                            if remaining_total <= 0:
                                usage["project_scan_complete"] = False
                                usage["project_scan_limited"] = True
                                record_error(
                                    file_path,
                                    "Total Ableton project XML scan limit reached",
                                )
                                stop_scan = True
                                break
                            project_member = f"{file_path}!/{info.filename}"
                            try:
                                with project_pack.open(info) as member:
                                    references, expanded_bytes, error, limited = (
                                        _read_ableton_file_references(
                                            member,
                                            min(_BLOAT_PROJECT_MAX_EXPANDED_BYTES, remaining_total),
                                        )
                                    )
                            except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
                                references, expanded_bytes = None, 0
                                limited = False
                            expanded_bytes_total += expanded_bytes
                            usage["expanded_xml_bytes_scanned"] = expanded_bytes_total
                            if error is not None:
                                if limited:
                                    usage["project_pack_sets_skipped"] += 1
                                    usage["project_scan_limited"] = True
                                else:
                                    usage["project_pack_sets_unreadable"] += 1
                                usage["project_scan_complete"] = False
                                record_error(project_member, error)
                                continue
                            usage["project_pack_sets_scanned"] += 1
                            record_references(project_member, references, from_pack=True)
                        if stop_scan:
                            break
                except _BloatProjectScanLimit as error:
                    usage["project_packs_skipped"] += 1
                    usage["project_scan_complete"] = False
                    usage["project_scan_limited"] = True
                    record_error(file_path, error)
                except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
                    usage["project_packs_unreadable"] += 1
                    usage["project_scan_complete"] = False
                    record_error(file_path, error)
                if stop_scan:
                    break
                continue
            if extension != ".als":
                continue
            scan_live_set(os.path.join(directory, filename))
            if stop_scan:
                break
        if stop_scan:
            break

    if stop_scan:
        asset_audit["legacy_folder_inventory"]["scan_complete"] = False

    for project_root in additional_project_roots:
        if stop_scan:
            break
        def external_directory_error(error):
            usage["directory_scan_error_count"] += 1
            record_error(getattr(error, "filename", None) or project_root, error)

        for directory, directories, filenames in os.walk(
            project_root, topdown=True, followlinks=False,
            onerror=external_directory_error,
        ):
            _check_bloat_cancelled(cancel_event)
            visited_directories += 1
            if visited_directories > _BLOAT_PROJECT_MAX_DIRECTORIES:
                usage["project_scan_complete"] = False
                usage["project_scan_limited"] = True
                record_error(directory, "Ableton project directory scan limit reached")
                stop_scan = True
                break
            retained_directories = []
            for name in sorted(directories, key=str.casefold):
                directory_path = os.path.join(directory, name)
                if os.path.islink(directory_path):
                    usage["linked_directories_skipped"] += 1
                    usage["project_scan_complete"] = False
                    record_error(directory_path, "Linked project directory was not scanned")
                else:
                    retained_directories.append(name)
            directories[:] = retained_directories
            for filename in sorted(filenames, key=str.casefold):
                _check_bloat_cancelled(cancel_event)
                if os.path.splitext(filename)[1].casefold() == ".als":
                    scan_live_set(os.path.join(directory, filename), external=True)
                    if stop_scan:
                        break
            if stop_scan:
                break

    archive_pair_bytes_remaining = _BLOAT_ARCHIVE_PAIR_MAX_TOTAL_BYTES
    for archive_path, extracted_directory in archive_pair_candidates:
        _check_bloat_cancelled(cancel_event)
        if archive_pair_bytes_remaining <= 0:
            asset_audit["archive_pair_scan_complete"] = False
            asset_audit["archive_pair_scan_limited"] = True
            break
        pair, error, limited, bytes_checked = _verify_archive_extracted_pair(
            archive_path,
            extracted_directory,
            min(_BLOAT_ARCHIVE_PAIR_MAX_BYTES, archive_pair_bytes_remaining),
        )
        archive_pair_bytes_remaining -= bytes_checked
        if pair is not None:
            asset_audit["verified_archive_pairs"].append(pair)
        if error is not None:
            asset_audit["archive_pair_scan_complete"] = False
            asset_audit["archive_pair_scan_error_count"] += 1
            if (
                len(asset_audit["archive_pair_scan_errors"])
                < _BLOAT_PROJECT_ERROR_DETAIL_LIMIT
            ):
                asset_audit["archive_pair_scan_errors"].append({
                    "path": archive_path,
                    "reason": error,
                })
        if limited:
            asset_audit["archive_pair_scan_complete"] = False
            asset_audit["archive_pair_scan_limited"] = True
    asset_audit["largest_indexed_audio"] = sorted(
        indexed_audio_stats,
        key=lambda item: (-item["size"], item["path"].casefold()),
    )[:5]
    asset_audit["oldest_indexed_audio"] = sorted(
        indexed_audio_stats,
        key=lambda item: (item["modified_ns"], item["path"].casefold()),
    )[:5]
    if stop_scan:
        asset_audit["scan_complete"] = False
        asset_audit["archive_pair_scan_complete"] = False
    asset_audit["legacy_folder_inventory"]["roots"] = sorted(
        legacy_roots.values(), key=lambda item: item["path"].casefold(),
    )
    if (
        usage["project_files_scanned"] + usage["project_pack_sets_scanned"] == 0
    ):
        usage["unassessed_asset_count"] = len(audio_records)
        asset_audit["details_truncated"] = (
            asset_audit["unindexed_audio_count"]
            > len(asset_audit["unindexed_audio_paths"])
            or asset_audit["missing_indexed_audio_count"]
            > len(asset_audit["missing_indexed_audio_paths"])
            or asset_audit["orphaned_asd_sidecar_count"]
            > len(asset_audit["orphaned_asd_sidecar_paths"])
        )
        return usage, asset_audit

    referenced_records = []
    additional_referenced_records = []
    unreferenced_records = []
    for record in audio_records:
        _check_bloat_cancelled(cancel_event)
        key = _project_path_key(record["path"])
        projects = project_references.get(key)
        if projects:
            referenced_records.append(record)
            if len(usage["referenced_assets"]) < _BLOAT_PROJECT_DETAIL_LIMIT:
                ordered_projects = sorted(projects, key=str.casefold)
                usage["referenced_assets"].append({
                    "path": record["path"],
                    "project_count": len(projects),
                    "reference_count": project_reference_counts[key],
                    "projects": ordered_projects[:3],
                })
        else:
            unreferenced_records.append(record)
        additional_projects = additional_project_references.get(key)
        if additional_projects:
            additional_referenced_records.append(record)
            if (
                len(usage["additional_referenced_assets"])
                < _BLOAT_PROJECT_DETAIL_LIMIT
            ):
                ordered_projects = sorted(additional_projects, key=str.casefold)
                usage["additional_referenced_assets"].append({
                    "path": record["path"],
                    "project_count": len(additional_projects),
                    "reference_count": additional_project_reference_counts[key],
                    "projects": ordered_projects[:3],
                })
    usage["referenced_asset_count"] = len(referenced_records)
    usage["additional_reference_asset_count"] = len(
        additional_referenced_records
    )
    usage["unreferenced_asset_count"] = len(unreferenced_records)
    usage["unreferenced_assets"] = [
        {
            "path": record["path"],
            "reason": "No direct SampleRef match found in scanned Ableton Live Sets",
        }
        for record in unreferenced_records[:_BLOAT_PROJECT_DETAIL_LIMIT]
    ]
    usage["details_truncated"] = (
        len(referenced_records) > len(usage["referenced_assets"])
        or len(additional_referenced_records)
        > len(usage["additional_referenced_assets"])
        or len(unreferenced_records) > len(usage["unreferenced_assets"])
    )
    asset_audit["details_truncated"] = (
        asset_audit["unindexed_audio_count"]
        > len(asset_audit["unindexed_audio_paths"])
        or asset_audit["missing_indexed_audio_count"]
        > len(asset_audit["missing_indexed_audio_paths"])
        or asset_audit["orphaned_asd_sidecar_count"]
        > len(asset_audit["orphaned_asd_sidecar_paths"])
    )
    return usage, asset_audit


def needs_placement_review(record):
    """Saved routing evidence is missing or uncertain, regardless of the folder."""
    confidence = record.get("confidence")
    return not record.get("reason") or (confidence is not None and confidence < 0.5)


def _bloat_classification_review_reason(record):
    if record.get("reason") == "audio_fallback":
        return (
            "Generic placement: no drum or loop rule matched; routed to "
            "an unresolved folder (Needs review or older Other One-Shots), not a bloat clue"
        )
    if not record.get("reason"):
        return (
            "No routing rule matched; review tags and placement, not sound quality"
        )
    return (
        "Uncertain placement; review tags and placement, not sound quality"
    )


def analyze_bloat_candidates(
    library_root, *, scan_duplicates=True, scan_audio=True, additional_project_roots=(),
    folder_average_size_bytes: Optional[int] = _BLOAT_DEFAULT_FOLDER_AVERAGE_BYTES,
    long_audio_threshold_seconds: Optional[Union[int, float]] = _BLOAT_DEFAULT_LONG_AUDIO_SECONDS,
    progress_callback=None, learned_words=(), cancel_event=None, review_scope="all",
):
    """Returns explainable, read-only bloat signals for an indexed library.

    Exact duplicates are the only automatic reclaimable-space recommendation.
    Other signals produce review candidates, never a claim that a sound is safe
    to archive. Low-confidence and unclassified sounds are metadata signals,
    not evidence of poor quality or unwanted content.
    Review scopes keep duplicate comparisons separate from clutter findings;
    the default retains the legacy combined report for existing callers.
    Full audio-content listening hints are specific to the clutter scope.
    Serum presets, banks and their resource tree are excluded from every scope.
    """
    root = os.path.normpath(os.path.abspath(os.fspath(library_root)))
    if not os.path.isdir(root):
        raise NotADirectoryError(root)
    if not isinstance(scan_audio, bool):
        raise ValueError("Audio analysis selection must be a boolean.")
    if not isinstance(review_scope, str) or review_scope not in {"all", "clutter", "duplicates"}:
        raise ValueError("Review scope must be all, clutter, or duplicates.")
    if review_scope == "clutter":
        scan_duplicates = False
        scan_audio = False
    scan_audio_clutter = review_scope == "clutter"
    if folder_average_size_bytes is not None and (
        isinstance(folder_average_size_bytes, bool)
        or not isinstance(folder_average_size_bytes, int)
        or folder_average_size_bytes < 1
    ):
        raise ValueError("Folder average-size threshold must be a positive byte count.")
    if long_audio_threshold_seconds is not None and (
        isinstance(long_audio_threshold_seconds, bool)
        or not isinstance(long_audio_threshold_seconds, (int, float))
        or not math.isfinite(long_audio_threshold_seconds)
        or long_audio_threshold_seconds <= 0
    ):
        raise ValueError("Long-audio threshold must be a positive number of seconds.")
    if progress_callback is not None and not callable(progress_callback):
        raise ValueError("Progress callback must be callable.")
    if cancel_event is not None and not callable(getattr(cancel_event, "is_set", None)):
        raise ValueError("Clutter analysis cancellation must be a threading event.")
    _check_bloat_cancelled(cancel_event)
    import learned_words as learned_words_module
    chosen_words = tuple(dict.fromkeys(
        word for word in (learned_words_module.normalize(str(item)) for item in learned_words) if word
    ))
    if progress_callback:
        progress_callback("Loading the Library index…")
    _check_bloat_cancelled(cancel_event)
    records = list_indexed_assets(library_root=root, limit=-1)
    if progress_callback:
        progress_callback("Scanning project references and Library folders…")
    project_usage, asset_audit = _scan_ableton_project_usage(
        root, records, additional_project_roots, scan_audio=scan_audio,
        progress_callback=progress_callback, cancel_event=cancel_event,
    )
    indexed_count = len(records)
    records = [
        record for record in records
        if not serum_presets.is_review_protected(record["path"])
    ]
    serum_excluded = indexed_count - len(records)
    favorites_excluded = 0
    if review_scope == "clutter":
        indexed_count = len(records)
        records = [record for record in records if "favorite" not in record["tags"]]
        favorites_excluded = indexed_count - len(records)
    _check_bloat_cancelled(cancel_event)
    review_decisions = _load_bloat_review_decisions()
    summary = {
        "indexed_count": len(records),
        "indexed_bytes": 0,
        "favorites_excluded_count": favorites_excluded,
        "serum_excluded_count": serum_excluded,
        "duplicate_groups": 0,
        "duplicate_candidate_count": 0,
        "reclaimable_bytes": 0,
        "untagged_count": 0,
        "unclassified_count": 0,
        "low_confidence_count": 0,
        "unreadable_count": 0,
        "audio_health_checked_count": 0,
        "audio_health_cache_hit_count": 0,
        "audio_length_checked_count": 0,
        "audio_length_unavailable_count": 0,
        "audio_clutter_checked_count": 0,
        "audio_clutter_cache_hit_count": 0,
        "audio_clutter_unavailable_count": 0,
        "audio_clutter_finding_count": 0,
        "audio_clutter_skipped": not scan_audio_clutter,
        "audio_health_unsupported_count": 0,
        "audio_health_decoder_error": None,
        "audio_health_flac_decoder_error": None,
        "duplicate_audio_unchecked_count": 0,
        "technical_problem_count": 0,
        "duplicate_scan_skipped": not scan_duplicates,
        "audio_analysis_skipped": not scan_audio,
        "probable_duplicate_groups": 0,
        "near_duplicate_pair_count": 0,
        "near_duplicate_pair_checks": 0,
        "near_duplicate_scan_truncated": False,
        "kick_snare_pair_count": 0,
        "review_candidate_count": 0,
        "sampled_format_match_groups": 0,
        "sampled_format_match_file_count": 0,
        "review_decision_count": 0,
        "large_audio_folder_count": 0,
        "long_audio_file_count": 0,
        "stem_variation_group_count": 0,
        "stem_variation_file_count": 0,
        "same_name_format_group_count": 0,
        "numbered_variant_group_count": 0,
        "numbered_variant_file_count": 0,
        "full_mix_file_count": 0,
        "learned_words": list(chosen_words),
        "learned_word_match_count": 0,
    }
    signal_buckets = {
        "confirmed_redundant": [],
        "likely_redundant": [],
        "technical_problems": [],
        "possibly_low_value": [],
        "metadata_cleanup": [],
        "format_redundancy": [],
        "near_duplicate_audio": [],
        "large_audio_folders": [],
        "long_audio_files": [],
        "stem_variations": [],
        "same_name_formats": [],
        "audio_clutter": [],
    }
    bucket_items = {name: {} for name in signal_buckets}
    unreadable = []
    soundfile_module = None
    soundfile_decoder_checked = False
    soundfile_decoder_lock = threading.Lock()

    def get_soundfile_module():
        nonlocal soundfile_module, soundfile_decoder_checked
        with soundfile_decoder_lock:
            if not soundfile_decoder_checked:
                soundfile_decoder_checked = True
                try:
                    import soundfile as imported_soundfile
                except (ImportError, OSError) as error:
                    summary["audio_health_decoder_error"] = str(error)
                else:
                    soundfile_module = imported_soundfile
        return soundfile_module

    def inspect_with_soundfile(path, format_name):
        module = get_soundfile_module()
        if module is None:
            raise _UnsupportedAudioFormat(
                f"SoundFile decoder unavailable for {format_name}"
            )
        return _inspect_soundfile_health(path, module, format_name)

    def add_signal(bucket, record, reason):
        duplicate_bucket = bucket in {
            "confirmed_redundant", "likely_redundant", "format_redundancy", "near_duplicate_audio",
        }
        if not duplicate_bucket and "favorite" in record["tags"]:
            return
        if (review_scope == "clutter" and duplicate_bucket) or (
            review_scope == "duplicates" and not duplicate_bucket
        ):
            return
        path = record["path"]
        existing = bucket_items[bucket].get(path)
        if existing is not None:
            reasons = existing["reason"].split("; ")
            if reason not in reasons:
                existing["reason"] += "; " + reason
            return
        item = {
            "path": path,
            "tags": list(record.get("tags", [])),
            "reason": reason,
        }
        bucket_items[bucket][path] = item
        signal_buckets[bucket].append(item)

    by_size = {}
    audio_inputs = []
    audio_identities = {}
    cached_audio_health = {}
    if progress_callback:
        progress_callback(
            "Checking indexed sounds and audio files…"
            if scan_audio else "Reviewing indexed sounds without opening audio…"
        )
    for record_index, record in enumerate(records, 1):
        _check_bloat_cancelled(cancel_event)
        if progress_callback and (
            record_index % 1000 == 0 or record_index == len(records)
        ):
            progress_callback(
                f"Checking indexed sounds: {record_index:,} of {len(records):,}…"
            )
        tags = record["tags"]
        if not tags:
            summary["untagged_count"] += 1
            add_signal("metadata_cleanup", record, "No tags; review organization")
        if not record["reason"] or record["confidence"] is None:
            summary["unclassified_count"] += 1
            add_signal("metadata_cleanup", record, "Unclassified; review organization")
        if record["confidence"] is not None and record["confidence"] < 0.5:
            summary["low_confidence_count"] += 1
            add_signal(
                "metadata_cleanup", record,
                _bloat_classification_review_reason(record),
            )
        try:
            file_stat = os.stat(record["path"])
        except OSError as error:
            unreadable.append({
                "path": record["path"], "reason": str(error),
                "missing": isinstance(error, FileNotFoundError),
            })
            continue
        size = file_stat.st_size
        summary["indexed_bytes"] += size
        record["_size"] = size
        record["_modified_ns"] = file_stat.st_mtime_ns
        if chosen_words:
            record["_bloat_learned"] = learned_words_module.matching(record["path"], chosen_words)
            if record["_bloat_learned"]:
                summary["learned_word_match_count"] += 1
        saved_decision = review_decisions.get(
            (record["path"], size, file_stat.st_mtime_ns)
        )
        if saved_decision:
            record["_review_decision"] = saved_decision
            summary["review_decision_count"] += 1
        sized_record = dict(record)
        by_size.setdefault(size, []).append(sized_record)
        extension = os.path.splitext(record["path"])[1].lower()
        if (scan_audio or scan_audio_clutter) and extension in AUDIO_EXTS:
            audio_identities[record["path"]] = _bloat_audio_identity(file_stat)
        if scan_audio and extension in AUDIO_EXTS:
            format_name = (
                "WAV" if extension == ".wav"
                else "AIFF" if extension in (".aif", ".aiff", ".aifc")
                else _SOUNDFILE_FORMAT_BY_EXTENSION.get(extension)
            )
            if format_name is None:
                summary["audio_health_unsupported_count"] += 1
            else:
                audio_inputs.append((
                    record, sized_record, extension, format_name,
                ))

    def inspect_audio_health(item):
        record, _sized_record, extension, format_name = item
        _check_bloat_cancelled(cancel_event)
        try:
            path = record["path"]
            identity = audio_identities[path]
            if _bloat_audio_identity(os.stat(path)) != identity:
                raise OSError("Sound changed before its audio check; run the check again")
            cached = cached_audio_health.get(path)
            if cached is not None:
                return "cached", cached
            health = _read_sampled_audio_health(path, inspect_with_soundfile)
            if _bloat_audio_identity(os.stat(path)) != identity:
                raise OSError("Sound changed during its audio check; run the check again")
        except _UnsupportedAudioFormat as error:
            return "unsupported", error
        except (OSError, EOFError, ValueError, wave.Error) as error:
            return "error", error
        if not health["supported"]:
            return "unsupported", None
        return "checked", health

    if audio_inputs:
        audio_total = len(audio_inputs)
        audio_completed = 0
        audio_phase = "Checking sounds for near duplicates" if review_scope == "duplicates" else "Checking audio health"
        if progress_callback:
            progress_callback(
                f"{audio_phase}: 0 of {audio_total:,} sounds…"
            )
        with _bloat_audio_cache_connection(review_scope == "duplicates") as audio_cache, ThreadPoolExecutor(
            max_workers=min(4, audio_total),
            thread_name_prefix="bloat-audio",
        ) as executor:
            for batch_start in range(0, audio_total, 128):
                _check_bloat_cancelled(cancel_event)
                batch = audio_inputs[batch_start:batch_start + 128]
                cached_audio_health.clear()
                if audio_cache is not None:
                    paths = [item[0]["path"] for item in batch]
                    placeholders = ",".join("?" for _path in paths)
                    for path, identity, payload, digest in audio_cache.execute(
                        f"SELECT path, identity, health_json, health_sha256 "
                        f"FROM bloat_audio_cache WHERE path IN ({placeholders})", paths,
                    ).fetchall():
                        if identity == audio_identities[path]:
                            cached_audio_health[path] = _bloat_cached_audio_health(
                                audio_cache, path, payload, digest,
                            )
                cache_updates = []
                outcomes = executor.map(inspect_audio_health, batch)
                for item, (outcome, value) in zip(batch, outcomes):
                    _check_bloat_cancelled(cancel_event)
                    record, sized_record, extension, format_name = item
                    if review_scope == "duplicates" and outcome not in {"checked", "cached"}:
                        summary["duplicate_audio_unchecked_count"] += 1
                    if outcome == "unsupported":
                        summary["audio_health_unsupported_count"] += 1
                        if extension == ".flac":
                            summary["audio_health_flac_decoder_error"] = (
                                summary["audio_health_decoder_error"]
                            )
                    elif outcome == "error":
                        add_signal(
                            "technical_problems", record,
                            f"Malformed or unreadable {format_name}: {value}",
                        )
                    else:
                        summary["audio_health_checked_count"] += 1
                        if outcome == "cached":
                            summary["audio_health_cache_hit_count"] += 1
                        elif audio_cache is not None:
                            payload, digest = _bloat_audio_health_json(value)
                            cache_updates.append((
                                record["path"], audio_identities[record["path"]],
                                payload, digest,
                            ))
                        if value.get("fingerprint") is not None:
                            sized_record["_audio_fingerprint"] = value["fingerprint"]
                        for issue in value["issues"]:
                            add_signal("technical_problems", record, issue)
                    audio_completed += 1
                if cache_updates:
                    with audio_cache:
                        audio_cache.executemany(
                            "INSERT INTO bloat_audio_cache "
                            "(path, identity, health_json, health_sha256) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT(path) DO UPDATE SET identity=excluded.identity, "
                            "health_json=excluded.health_json, health_sha256=excluded.health_sha256",
                            cache_updates,
                        )
                if progress_callback and (
                    audio_completed % 1000 < len(batch)
                    or audio_completed == audio_total
                ):
                    progress_callback(
                        f"{audio_phase}: {audio_completed:,} of "
                        f"{audio_total:,} sounds"
                        + (f"; {summary['audio_health_cache_hit_count']:,} reused from saved checks"
                           if audio_cache is not None else "")
                        + "…"
                    )

    audio_lengths = {}
    if review_scope == "clutter":
        import audio_duration
        length_paths = [
            record["path"] for group in by_size.values() for record in group
            if os.path.splitext(record["path"])[1].lower() in AUDIO_EXTS
        ]
        audio_lengths = audio_duration.scan_durations(
            length_paths, cancel_event if cancel_event is not None else threading.Event(),
            progress=(lambda done, total: progress_callback(
                f"Checking sound lengths: {done:,} of {total:,} sounds…"
            )) if progress_callback else None,
        )
        _check_bloat_cancelled(cancel_event)
        summary["audio_length_checked_count"] = sum(
            seconds is not None for seconds in audio_lengths.values()
        )
        summary["audio_length_unavailable_count"] = sum(
            seconds is None for seconds in audio_lengths.values()
        )

    probable_groups = {}
    for size, candidates in by_size.items():
        for record in candidates:
            probable_groups.setdefault(
                (size, record["filename"].casefold()), []
            ).append(record)
    review_candidates = []
    review_reasons = {}
    review_candidates_by_path = {}

    evidence_rank = {"clue": 0, "possible": 1, "exact": 2}
    review_section = "clutter"

    def add_review_candidate(record, reason, *, force=False, evidence="clue"):
        if review_scope != "all" and review_scope != review_section:
            return None
        if review_section == "clutter" and "favorite" in record["tags"]:
            return None
        path = record["path"]
        if (
            (record.get("_review_decision") == "never" and not force)
            or "_size" not in record or "_modified_ns" not in record
        ):
            return None
        previous_reasons = review_reasons.get(path)
        if previous_reasons is not None:
            if reason not in previous_reasons:
                previous_reasons.add(reason)
                review_candidates_by_path[path]["reason"] += "; " + reason
            candidate = review_candidates_by_path[path]
            if evidence_rank[evidence] > evidence_rank[candidate["evidence"]]:
                candidate["evidence"] = evidence
            return candidate
        review_reasons[path] = {reason}
        candidate = {
            "path": path,
            "tags": list(record["tags"]),
            "reason": reason,
            "size": record["_size"],
            "modified_ns": record["_modified_ns"],
            "decision": record.get("_review_decision"),
            "evidence": evidence,
        }
        candidate["learned_words"] = list(record.get("_bloat_learned", ()))
        candidate["related_learned_words"] = []
        review_candidates.append(candidate)
        review_candidates_by_path[path] = candidate
        return candidate

    def add_related_waveform_review(seed, other):
        words = seed.get("_bloat_learned", ())
        if not words:
            return
        reason = (
            f"Similar sampled audio to {seed['path']} "
            f"(shares words with clutter you moved: {', '.join(words)}); compare both sounds"
        )
        candidate = add_review_candidate(other, reason, evidence="possible")
        if candidate is not None:
            related = candidate["related_learned_words"]
            related.extend(word for word in words if word not in related)

    if chosen_words:
        for record in records:
            _check_bloat_cancelled(cancel_event)
            words = record.get("_bloat_learned", ())
            if words:
                reason = "Name shares a word with clutter you moved: " + ", ".join(words)
                add_signal("possibly_low_value", record, reason)
                add_review_candidate(record, reason)

    audio_clutter_unchecked = []
    if scan_audio_clutter:
        clutter_inputs = [
            record for group in by_size.values() for record in group
            if os.path.splitext(record["path"])[1].lower() in AUDIO_EXTS
            and "favorite" not in record["tags"]
        ]
        decoder = get_soundfile_module() if clutter_inputs else None
        worker_cancel = threading.Event()
        active_audio = {}
        active_lock = threading.Lock()
        clutter_results = {}

        def inspect_clutter(record, cached):
            _check_bloat_cancelled(worker_cancel)
            path = record["path"]
            if os.path.splitext(path)[1].lower() not in {
                ".wav", ".aif", ".aiff", ".aifc", *_SOUNDFILE_FORMAT_BY_EXTENSION,
            }:
                return "unsupported", "This audio format cannot be checked", None

            def audio_progress(done, total):
                with active_lock:
                    active_audio[path] = (done, total)

            identity = None
            try:
                if _bloat_audio_identity(os.stat(path)) != audio_identities[path]:
                    return "changed", "Sound changed before its audio check; run the check again", None
                identity = _bloat_clutter_identity(path)
                if cached is not None and cached[0] == identity:
                    outcome, findings = "cached", cached[1]
                else:
                    outcome = "checked"
                    findings = _inspect_audio_clutter(
                        path, decoder, cancel_event=worker_cancel,
                        progress=audio_progress if progress_callback else None,
                    )
            except _UnsupportedAudioFormat as error:
                return "unsupported", str(error), None
            except (OSError, EOFError, ValueError, wave.Error) as error:
                outcome, findings = "error", str(error)
            if identity is None:
                return "changed", findings, None
            try:
                if _bloat_clutter_identity(path) != identity:
                    return "changed", "Sound changed during its audio check; run the check again", None
            except OSError as error:
                return "changed", str(error), None
            return outcome, findings, identity if outcome in {"checked", "cached"} else None

        if progress_callback:
            progress_callback(f"Checking audio for clutter: 0 of {len(clutter_inputs):,} sounds…")
        if clutter_inputs:
            started = time.perf_counter()
            phase_outcome = "failed"
            completed_count = 0
            try:
                with contextlib.closing(_asset_index_connection()) as cache, ThreadPoolExecutor(
                    max_workers=min(4, len(clutter_inputs)), thread_name_prefix="clutter-audio",
                ) as executor:
                    updates = []

                    def flush_checks():
                        if updates:
                            with cache:
                                cache.executemany(
                                    "INSERT INTO bloat_clutter_cache "
                                    "(path, identity, findings_json, findings_sha256) VALUES (?, ?, ?, ?) "
                                    "ON CONFLICT(path) DO UPDATE SET identity=excluded.identity, "
                                    "findings_json=excluded.findings_json, findings_sha256=excluded.findings_sha256",
                                    updates,
                                )
                            updates.clear()

                    def cached_inputs():
                        for start in range(0, len(clutter_inputs), 128):
                            _check_bloat_cancelled(cancel_event)
                            batch = clutter_inputs[start:start + 128]
                            paths = [record["path"] for record in batch]
                            placeholders = ",".join("?" for _ in paths)
                            cached = {
                                path: (identity, _bloat_cached_clutter(cache, path, payload, digest))
                                for path, identity, payload, digest in cache.execute(
                                    f"SELECT path, identity, findings_json, findings_sha256 "
                                    f"FROM bloat_clutter_cache WHERE path IN ({placeholders})", paths,
                                ).fetchall()
                            }
                            for record in batch:
                                yield record, cached.get(record["path"])

                    inputs = iter(cached_inputs())
                    pending = {}

                    def submit_next():
                        item = next(inputs, None)
                        if item is not None:
                            record, cached = item
                            pending[executor.submit(inspect_clutter, record, cached)] = record

                    last_reported = 0.0
                    try:
                        for _ in range(min(4, len(clutter_inputs))):
                            submit_next()
                        while pending:
                            _check_bloat_cancelled(cancel_event)
                            finished, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                            for future in finished:
                                record = pending.pop(future)
                                outcome, value, identity = future.result()
                                path = record["path"]
                                with active_lock:
                                    active_audio.pop(path, None)
                                clutter_results[path] = (outcome, value)
                                completed_count += 1
                                if outcome in {"checked", "cached"}:
                                    summary["audio_clutter_checked_count"] += 1
                                    if outcome == "cached":
                                        summary["audio_clutter_cache_hit_count"] += 1
                                    else:
                                        payload = json.dumps(value, allow_nan=False)
                                        updates.append((
                                            path, identity, payload,
                                            hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                                        ))
                                    if len(updates) >= 128:
                                        flush_checks()
                                else:
                                    summary["audio_clutter_unavailable_count"] += 1
                                submit_next()
                            if progress_callback and (
                                completed_count == len(clutter_inputs) or time.monotonic() - last_reported >= 0.25
                            ):
                                message = f"Checking audio for clutter: {completed_count:,} of {len(clutter_inputs):,} sounds"
                                reused = summary["audio_clutter_cache_hit_count"]
                                if reused:
                                    message += f"; {reused:,} reused from saved checks"
                                with active_lock:
                                    current = next(iter(active_audio.items()), None)
                                if current is not None:
                                    path, (done, total) = current
                                    message += f"; reading {os.path.basename(path)} ({done / total:.0%} of its audio)"
                                progress_callback(message + "…")
                                last_reported = time.monotonic()
                    finally:
                        worker_cancel.set()
                        flush_checks()
                phase_outcome = "completed"
            except BloatAnalysisCancelled:
                phase_outcome = "cancelled"
                raise
            finally:
                performance_log.record(
                    "clutter_audio_check", started, outcome=phase_outcome,
                    total=len(clutter_inputs), completed=completed_count,
                    cache_hits=summary["audio_clutter_cache_hit_count"],
                )
            for record in clutter_inputs:
                _check_bloat_cancelled(cancel_event)
                outcome, value = clutter_results[record["path"]]
                if outcome in {"checked", "cached"}:
                    reasons = value
                else:
                    audio_clutter_unchecked.append({"path": record["path"], "reason": value})
                    reasons = ([
                        f"Couldn't decode audio: {value}; it may be damaged or use an unsupported "
                        "encoding. Try another player before deciding"
                    ] if outcome == "error" else [])
                if reasons:
                    summary["audio_clutter_finding_count"] += 1
                for reason in reasons:
                    add_signal("audio_clutter", record, reason)
                    add_review_candidate(record, reason)

    folder_audio_groups = {}
    stem_groups = {}
    same_name_format_groups = {}
    numbered_groups = {}
    full_mix_files = []
    long_audio_files = []
    for sized_group in by_size.values():
        _check_bloat_cancelled(cancel_event)
        for record in sized_group:
            _check_bloat_cancelled(cancel_event)
            if "favorite" in record["tags"]:
                continue
            path = record["path"]
            extension = os.path.splitext(path)[1].lower()
            if extension not in AUDIO_EXTS:
                continue
            directory = os.path.dirname(path)
            directory_key = os.path.normcase(os.path.abspath(directory))
            folder_group = folder_audio_groups.setdefault(directory_key, {
                "path": directory, "files": [], "total_bytes": 0,
                "duration_seconds": 0.0, "duration_files": 0,
            })
            folder_group["files"].append(record)
            folder_group["total_bytes"] += record["_size"]
            fingerprint = record.get("_audio_fingerprint")
            duration = audio_lengths.get(path)
            if fingerprint and fingerprint["sample_rate"] > 0:
                duration = fingerprint["frames"] / fingerprint["sample_rate"]
            if duration is not None:
                folder_group["duration_seconds"] += duration
                folder_group["duration_files"] += 1
            if (
                duration is not None
                and long_audio_threshold_seconds is not None
                and duration >= long_audio_threshold_seconds
            ):
                reason = (
                    f"Long audio ({duration:.1f} seconds; selected review "
                    f"threshold {long_audio_threshold_seconds:g} seconds); "
                    "length alone does not mean it is unnecessary"
                )
                add_signal("long_audio_files", record, reason)
                if not _bloat_recording_context(path, root):
                    add_review_candidate(record, reason)
                long_audio_files.append({
                    "path": path, "size": record["_size"],
                    "duration_seconds": duration,
                })

            for reason in _bloat_listening_reasons(record, root, duration):
                add_signal("possibly_low_value", record, reason)
                add_review_candidate(record, reason)

            stem = os.path.splitext(os.path.basename(path))[0].casefold()
            same_name_format_groups.setdefault(
                (directory_key, stem), {},
            ).setdefault(
                "AIFF" if extension in (".aif", ".aiff", ".aifc")
                else extension.lstrip(".").upper(),
                [],
            ).append(record)
            variation = _stem_variation_parts(path)
            if variation is not None:
                base_name, variant = variation
                stem_groups.setdefault(
                    (directory_key, base_name), {},
                ).setdefault(variant, []).append(record)
                if variant in ("Full mix", "Full loop"):
                    full_mix_files.append({
                        "path": path,
                        "base_name": base_name,
                        "variant": variant,
                        "size": record["_size"],
                    })
            numbered = _numbered_variant_parts(path)
            if numbered is not None:
                base_name, number = numbered
                numbered_groups.setdefault(
                    (directory_key, base_name), {},
                ).setdefault(number, []).append(record)

    large_audio_folders = []
    for folder_group in folder_audio_groups.values():
        _check_bloat_cancelled(cancel_event)
        file_count = len(folder_group["files"])
        if (
            folder_average_size_bytes is None
            or file_count < _BLOAT_FOLDER_MIN_AUDIO_FILES
        ):
            continue
        average_bytes = folder_group["total_bytes"] / file_count
        if average_bytes < folder_average_size_bytes:
            continue
        relative_folder = os.path.relpath(folder_group["path"], root)
        path_segments = relative_folder.split(os.sep)
        kit_markers = [
            segment for segment in path_segments
            if re.search(
                r"\b(?:construction(?:\s+kit)?|kits?|stems?)\b",
                re.sub(r"[^a-z0-9]+", " ", segment.casefold()),
            )
        ]
        reason = (
            f"Folder average audio size {average_bytes / (1024 * 1024):.1f} MiB "
            f"exceeds the selected {folder_average_size_bytes / (1024 * 1024):.1f} "
            f"MiB threshold ({file_count:,} files, "
            f"{folder_group['total_bytes'] / (1024 * 1024):.1f} MiB total); "
            "size alone does not show whether sounds are redundant"
        )
        large_audio_folders.append({
            "path": folder_group["path"],
            "file_count": file_count,
            "total_bytes": folder_group["total_bytes"],
            "average_bytes": average_bytes,
            "duration_seconds": folder_group["duration_seconds"],
            "duration_files": folder_group["duration_files"],
            "kit_markers": kit_markers,
            "example_paths": [
                record["path"] for record in folder_group["files"][:5]
            ],
        })
        if kit_markers:
            for record in folder_group["files"]:
                add_signal("large_audio_folders", record, reason)
                add_review_candidate(record, reason)

    reported_stem_groups = []
    for (directory_key, base_name), variants in stem_groups.items():
        _check_bloat_cancelled(cancel_event)
        if len(variants) < 2:
            continue
        variant_names = sorted(variants, key=str.casefold)
        group_records = [
            record
            for variant in variant_names
            for record in variants[variant]
        ]
        reason = (
            "Possible stem variations in the same folder ("
            + ", ".join(variant_names)
            + "); compare the complete files and intended roles before archiving"
        )
        for record in group_records:
            add_signal("stem_variations", record, reason)
            add_review_candidate(record, reason)
        reported_stem_groups.append({
            "folder": os.path.dirname(group_records[0]["path"]),
            "base_name": base_name,
            "variants": [
                {
                    "name": variant,
                    "paths": [record["path"] for record in variants[variant]],
                }
                for variant in variant_names
            ],
            "file_count": len(group_records),
            "total_bytes": sum(record["_size"] for record in group_records),
        })

    reported_format_groups = []
    for (directory_key, base_name), formats in same_name_format_groups.items():
        _check_bloat_cancelled(cancel_event)
        if len(formats) < 2:
            continue
        group_records = [
            record for extension_records in formats.values()
            for record in extension_records
        ]
        reason = (
            "Same audio basename exists in multiple formats in this folder; "
            "compare full content and format needs before archiving"
        )
        for record in group_records:
            add_signal("same_name_formats", record, reason)
        reported_format_groups.append({
            "folder": os.path.dirname(group_records[0]["path"]),
            "base_name": base_name,
            "formats": sorted(formats),
            "paths": [record["path"] for record in group_records],
            "total_bytes": sum(record["_size"] for record in group_records),
        })

    reported_numbered_groups = []
    for (directory_key, base_name), numbers in numbered_groups.items():
        _check_bloat_cancelled(cancel_event)
        if len(numbers) < 3:
            continue
        group_records = [
            record for number_records in numbers.values()
            for record in number_records
        ]
        reported_numbered_groups.append({
            "folder": os.path.dirname(group_records[0]["path"]),
            "base_name": base_name,
            "numbers": sorted(numbers),
            "file_count": len(group_records),
            "total_bytes": sum(record["_size"] for record in group_records),
        })

    large_audio_folders.sort(
        key=lambda item: (-item["total_bytes"], item["path"].casefold()),
    )
    long_audio_files.sort(
        key=lambda item: (-item["duration_seconds"], item["path"].casefold()),
    )
    reported_stem_groups.sort(
        key=lambda item: (-item["total_bytes"], item["folder"].casefold(), item["base_name"]),
    )
    reported_format_groups.sort(
        key=lambda item: (-item["total_bytes"], item["folder"].casefold(), item["base_name"]),
    )
    reported_numbered_groups.sort(
        key=lambda item: (-item["total_bytes"], item["folder"].casefold(), item["base_name"]),
    )
    full_mix_files.sort(key=lambda item: item["path"].casefold())
    summary["large_audio_folder_count"] = len(large_audio_folders)
    summary["possible_kit_stem_folder_count"] = sum(
        bool(item["kit_markers"]) for item in large_audio_folders
    )
    summary["long_audio_file_count"] = len(long_audio_files)
    summary["stem_variation_group_count"] = len(reported_stem_groups)
    summary["stem_variation_file_count"] = sum(
        item["file_count"] for item in reported_stem_groups
    )
    summary["same_name_format_group_count"] = len(reported_format_groups)
    summary["numbered_variant_group_count"] = len(reported_numbered_groups)
    summary["numbered_variant_file_count"] = sum(
        item["file_count"] for item in reported_numbered_groups
    )
    summary["full_mix_file_count"] = len(full_mix_files)
    pack_review = {
        "folder_average_threshold_bytes": folder_average_size_bytes,
        "long_audio_threshold_seconds": long_audio_threshold_seconds,
        "large_audio_folders": large_audio_folders[:20],
        "long_audio_files": long_audio_files[:20],
        "stem_variation_groups": reported_stem_groups[:20],
        "same_name_format_groups": reported_format_groups[:20],
        "numbered_variant_groups": reported_numbered_groups[:20],
        "full_mix_files": full_mix_files[:20],
    }

    review_section = "duplicates"
    for (size, filename), group in sorted(probable_groups.items()):
        _check_bloat_cancelled(cancel_event)
        if len(group) < 2:
            continue
        protected = [
            record for record in group
            if record.get("_review_decision") == "keep"
            or "favorite" in record["tags"]
            or any(tag.startswith(ableton_tags.CACHE_PREFIX) for tag in record["tags"])
        ]
        ordered = sorted(
            group,
            key=lambda record: (
                0 if record not in protected else 1,
                len(os.path.relpath(record["path"], root)),
                record["path"].casefold(),
            ),
        )
        candidates = [record for record in ordered[1:] if record not in protected]
        if not candidates:
            continue
        summary["probable_duplicate_groups"] += 1
        for record in candidates:
            add_signal(
                "likely_redundant", record,
                "Same filename and size; review probable duplicate",
            )

    format_fingerprint_groups = {}
    for candidates in by_size.values():
        _check_bloat_cancelled(cancel_event)
        for record in candidates:
            _check_bloat_cancelled(cancel_event)
            fingerprint = record.get("_audio_fingerprint") if review_scope != "clutter" else None
            if fingerprint is None:
                continue
            fingerprint_key = (
                fingerprint["sample_rate"],
                fingerprint["channels"],
                fingerprint["frames"],
                fingerprint["sha256"],
            )
            format_fingerprint_groups.setdefault(fingerprint_key, []).append(record)
    sampled_format_groups = []
    for group in format_fingerprint_groups.values():
        _check_bloat_cancelled(cancel_event)
        formats = {
            (
                "AIFF"
                if os.path.splitext(record["path"])[1].lower() in (".aif", ".aiff")
                else os.path.splitext(record["path"])[1].lower()
            )
            for record in group
        }
        if len(formats) < 2:
            continue
        group = sorted(group, key=lambda record: record["path"].casefold())
        fingerprint = group[0]["_audio_fingerprint"]
        sampled_format_groups.append({
            "sample_rate": fingerprint["sample_rate"],
            "channels": fingerprint["channels"],
            "frames": fingerprint["frames"],
            "sampled_values": fingerprint["sampled_values"],
            "files": [
                {
                    "path": record["path"],
                    "format": (
                        "AIFF"
                        if os.path.splitext(record["path"])[1].lower() in (".aif", ".aiff")
                        else os.path.splitext(record["path"])[1][1:].upper()
                    ),
                    "size": record["_size"],
                }
                for record in group
            ],
        })
        summary["sampled_format_match_groups"] += 1
        summary["sampled_format_match_file_count"] += len(group)
        for record in group:
            reason = (
                "Same bounded decoded-sample windows across formats; "
                "review the complete audio before replacing either file"
            )
            add_signal("format_redundancy", record, reason)
            add_review_candidate(record, reason, evidence="possible")
        seeds = [record for record in group if record.get("_bloat_learned")]
        for record in group:
            _check_bloat_cancelled(cancel_event)
            seed = next((item for item in seeds if item["path"] != record["path"]), None)
            if seed is not None:
                add_related_waveform_review(seed, record)

    waveform_groups = {}
    for candidates in by_size.values():
        _check_bloat_cancelled(cancel_event)
        for record in candidates:
            _check_bloat_cancelled(cancel_event)
            fingerprint = record.get("_audio_fingerprint") if review_scope != "clutter" else None
            if fingerprint is None or not fingerprint.get("waveform_signature"):
                continue
            shape = (
                fingerprint["sample_rate"],
                fingerprint["channels"],
            )
            waveform_groups.setdefault(shape, []).append((record, fingerprint))

    near_duplicate_matches = []
    pair_checks = 0
    scan_truncated = False
    if progress_callback and scan_audio:
        progress_callback("Comparing sampled audio for possible matches…")
    for shape in sorted(
        waveform_groups,
        key=lambda shape: (
            not any(record.get("_bloat_learned") for record, _ in waveform_groups[shape]),
            shape,
        ),
    ):
        _check_bloat_cancelled(cancel_event)
        group = sorted(
            waveform_groups[shape],
            key=lambda item: (
                0 if item[0].get("_bloat_learned") else 1,
                item[0]["path"].casefold(),
            ),
        )
        features = []
        for record, fingerprint in group:
            _check_bloat_cancelled(cancel_event)
            samples = array.array("f")
            samples.frombytes(fingerprint["waveform_signature"])
            amplitude_samples = array.array("f")
            amplitude_signature = fingerprint.get("amplitude_signature")
            if amplitude_signature:
                amplitude_samples.frombytes(amplitude_signature)
            features.append((
                record, fingerprint, samples, amplitude_samples,
                _prepare_waveform_correlation(samples),
                (
                    _prepare_waveform_correlation(amplitude_samples)
                    if amplitude_samples else None
                ),
            ))
        duration_index = sorted(
            range(len(features)),
            key=lambda index: (
                features[index][1]["frames"],
                features[index][0]["path"].casefold(),
            ),
        )
        indexed_frames = [
            features[index][1]["frames"] for index in duration_index
        ]
        for first_index, (
            first, first_fingerprint, first_samples, first_amplitude_samples,
            first_prepared, first_amplitude_prepared,
        ) in enumerate(features):
            _check_bloat_cancelled(cancel_event)
            first_frames = first_fingerprint["frames"]
            minimum_frames = math.ceil(
                first_frames * _BLOAT_NEAR_DUPLICATE_MIN_DURATION_RATIO
            )
            maximum_frames = math.floor(
                first_frames / _BLOAT_NEAR_DUPLICATE_MIN_DURATION_RATIO
            )
            duration_start = bisect.bisect_left(indexed_frames, minimum_frames)
            duration_end = bisect.bisect_right(indexed_frames, maximum_frames)
            for duration_position in range(duration_start, duration_end):
                _check_bloat_cancelled(cancel_event)
                second_index = duration_index[duration_position]
                if second_index <= first_index:
                    continue
                (
                    second, second_fingerprint, second_samples,
                    second_amplitude_samples, second_prepared,
                    second_amplitude_prepared,
                ) = features[second_index]
                second_frames = second_fingerprint["frames"]
                duration_ratio = min(first_frames, second_frames) / max(
                    first_frames, second_frames,
                )
                if pair_checks >= _BLOAT_NEAR_DUPLICATE_MAX_PAIRS:
                    scan_truncated = True
                    break
                pair_checks += 1
                if progress_callback and pair_checks % 5000 == 0:
                    progress_callback(
                        f"Comparing sampled audio: {pair_checks:,} pairs checked…"
                    )
                same_samples = (
                    first_frames == second_frames
                    and first_fingerprint["sha256"] == second_fingerprint["sha256"]
                )
                if same_samples and not any(
                    record.get("_bloat_learned") for record in (first, second)
                ):
                    continue
                shorter_samples, longer_samples = (
                    (first_samples, second_samples)
                    if first_frames <= second_frames
                    else (second_samples, first_samples)
                )
                correlation = 1.0 if same_samples else (
                    _prepared_waveform_correlation(
                        first_prepared, second_prepared,
                    )
                    if first_frames == second_frames else
                    _duration_tolerant_waveform_correlation(
                        shorter_samples, longer_samples, duration_ratio,
                    )
                )
                feature_name = "waveform"
                if (
                    correlation is None
                    or abs(correlation) < _BLOAT_NEAR_DUPLICATE_CORRELATION
                ):
                    if not first_amplitude_samples or not second_amplitude_samples:
                        continue
                    shorter_amplitude, longer_amplitude = (
                        (first_amplitude_samples, second_amplitude_samples)
                        if first_frames <= second_frames
                        else (second_amplitude_samples, first_amplitude_samples)
                    )
                    correlation = (
                        _prepared_waveform_correlation(
                            first_amplitude_prepared,
                            second_amplitude_prepared,
                        )
                        if first_frames == second_frames else
                        _duration_tolerant_waveform_correlation(
                            shorter_amplitude, longer_amplitude, duration_ratio,
                        )
                    )
                    if (
                        correlation is None
                        or abs(correlation)
                        < _BLOAT_NEAR_DUPLICATE_CORRELATION
                    ):
                        continue
                    feature_name = "amplitude envelope"
                similarity = min(1.0, abs(correlation))
                duration_difference = 1.0 - duration_ratio
                reason = (
                    f"Bounded sampled {feature_name} similarity "
                    f"({similarity:.1%}; durations differ by "
                    f"{duration_difference:.1%}); review the complete audio"
                )
                match = {
                    "similarity": similarity,
                    "duration_difference": duration_difference,
                    "feature": feature_name,
                    "files": [
                        {
                            "path": record["path"],
                            "size": record["_size"],
                            "format": os.path.splitext(record["path"])[1][1:].upper(),
                            "duration_seconds": (
                                fingerprint["frames"]
                                / fingerprint["sample_rate"]
                            ),
                        }
                        for record, fingerprint in (
                            (first, first_fingerprint),
                            (second, second_fingerprint),
                        )
                    ],
                }
                near_duplicate_matches.append(match)
                summary["near_duplicate_pair_count"] += 1
                for record in (first, second):
                    add_signal("near_duplicate_audio", record, reason)
                    add_review_candidate(record, reason, evidence="possible")
                add_related_waveform_review(first, second)
                add_related_waveform_review(second, first)
            if scan_truncated:
                break
        if scan_truncated:
            break
    summary["near_duplicate_pair_checks"] = pair_checks
    summary["near_duplicate_scan_truncated"] = scan_truncated

    sized_records_by_path = {
        record["path"]: record
        for candidates in by_size.values()
        for record in candidates
    }
    kick_snare_matches = []
    seen_kick_snare_pairs = set()

    def add_kick_snare_match(first, second, *, similarity, feature, exact=False,
                             require_duration=False):
        first_path = first["path"]
        second_path = second["path"]
        first_key = os.path.normcase(os.path.abspath(first_path))
        second_key = os.path.normcase(os.path.abspath(second_path))
        pair_key = tuple(sorted((first_key, second_key)))
        if first_key == second_key or pair_key in seen_kick_snare_pairs:
            return
        role = _bloat_one_shot_role(first)
        if role is None or role != _bloat_one_shot_role(second):
            return

        def duration(record):
            fingerprint = record.get("_audio_fingerprint")
            if not fingerprint or not fingerprint.get("sample_rate"):
                return None
            return fingerprint["frames"] / fingerprint["sample_rate"]

        durations = (duration(first), duration(second))
        if require_duration and any(value is None for value in durations):
            return
        if any(
            value is not None and value > _BLOAT_ONE_SHOT_MAX_DURATION_SECONDS
            for value in durations
        ):
            return
        if (
            first.get("_review_decision") == "never"
            or second.get("_review_decision") == "never"
        ):
            return

        match_type = "Exact duplicate" if exact else f"Sampled {feature} match"
        reason = (
            f"{match_type} for {role}s; compare both sounds "
            f"({similarity:.1%} similarity)"
        )
        first_candidate = add_review_candidate(
            first, reason, evidence="exact" if exact else "possible",
        )
        second_candidate = add_review_candidate(
            second, reason, evidence="exact" if exact else "possible",
        )
        if first_candidate is None or second_candidate is None:
            return

        def file_details(record, candidate, audio_duration):
            return {
                "path": record["path"],
                "size": candidate["size"],
                "modified_ns": candidate["modified_ns"],
                "tags": list(candidate["tags"]),
                "decision": candidate["decision"],
                "format": os.path.splitext(record["path"])[1][1:].upper(),
                "duration_seconds": audio_duration,
            }

        seen_kick_snare_pairs.add(pair_key)
        kick_snare_matches.append({
            "role": role,
            "match_type": match_type,
            "similarity": similarity,
            "feature": feature,
            "files": [
                file_details(first, first_candidate, durations[0]),
                file_details(second, second_candidate, durations[1]),
            ],
        })

    for match in near_duplicate_matches:
        first_path, second_path = (item["path"] for item in match["files"])
        first = sized_records_by_path.get(first_path)
        second = sized_records_by_path.get(second_path)
        if first is not None and second is not None:
            add_kick_snare_match(
                first, second, similarity=match["similarity"],
                feature=match["feature"], require_duration=True,
            )

    import sound_match

    if progress_callback and review_scope != "clutter":
        progress_callback("Grouping very similar saved sound fingerprints; no new audio analysis…")
    similar_sound_groups = []
    scored_sound_groups = []
    if review_scope != "clutter":
        try:
            scored_sound_groups = sound_match.review_sound_groups(
                list(sized_records_by_path), root,
                cancel=None if cancel_event is None else cancel_event.is_set,
                progress=(lambda kind, done, total: progress_callback(
                    f"Comparing saved {kind} fingerprints: {done:,} of {total:,} sounds…"
                )) if progress_callback else None,
                include_scores=True,
            )
        except sound_match.Cancelled as error:
            raise BloatAnalysisCancelled() from error
    for number, group in enumerate(scored_sound_groups, 1):
        paths = group["paths"]
        similar_sound_groups.append(paths)
        group_name = f"Similar group {number}: {os.path.basename(paths[0])}"
        reason = "Very similar saved audio fingerprints. Compare useful variations; not verified duplicates."
        if all(sound_match.sound_kind(path, root) == sound_match.ONE_SHOT for path in paths):
            reason = ("Very similar one-shots from saved audio fingerprints; compare variations "
                      "and Favorite the useful ones. Similarity does not mean poor quality or exact duplication.")
        for path, similarity in zip(paths, group["scores"]):
            candidate = add_review_candidate(
                sized_records_by_path[path],
                reason,
                evidence="possible",
            )
            if candidate is not None:
                candidate["similar_group"] = group_name
                candidate["similarity_reference"] = paths[0]
                candidate["similarity_score"] = similarity
    summary["similar_sound_group_count"] = len(similar_sound_groups)

    if not scan_duplicates:
        summary["kick_snare_pair_count"] = len(kick_snare_matches)
        summary["unreadable_count"] = len(unreadable)
        signal_buckets["technical_problems"].extend(unreadable)
        summary["technical_problem_count"] = len(signal_buckets["technical_problems"])
        summary["review_candidate_count"] = len(review_candidates)
        return {
            "summary": summary,
            "duplicate_groups": [],
            "unreadable": unreadable,
            "review_candidates": review_candidates,
            "signal_buckets": signal_buckets,
            "project_usage": project_usage,
            "asset_audit": asset_audit,
            "sampled_format_groups": sampled_format_groups,
            "near_duplicate_matches": near_duplicate_matches,
            "kick_snare_matches": kick_snare_matches,
            "similar_sound_groups": similar_sound_groups,
            "pack_review": pack_review,
            "cleanup_candidates": [],
            "audio_clutter_unchecked": audio_clutter_unchecked,
        }

    if progress_callback:
        progress_callback("Checking exact duplicates…")
    digest_groups = {}
    digest_inputs = [
        (size, record)
        for size, candidates in by_size.items()
        if len(candidates) >= 2
        for record in candidates
    ]

    def hash_record(item):
        size, record = item
        try:
            return size, record, _file_identity(
                record["path"], cancel_event=cancel_event,
            )["sha256"], None
        except BloatAnalysisCancelled:
            raise
        except (OSError, ValueError) as error:
            return size, record, None, error

    if digest_inputs:
        with ThreadPoolExecutor(
            max_workers=min(4, len(digest_inputs)),
            thread_name_prefix="bloat-hash",
        ) as executor:
            hashed_records = executor.map(hash_record, digest_inputs)
            for hash_index, (size, record, digest, error) in enumerate(hashed_records, 1):
                _check_bloat_cancelled(cancel_event)
                if progress_callback and (
                    hash_index % 1000 == 0 or hash_index == len(digest_inputs)
                ):
                    progress_callback(
                        f"Checking exact duplicates: {hash_index:,} of "
                        f"{len(digest_inputs):,} files…"
                    )
                if error is not None:
                    unreadable.append({"path": record["path"], "reason": str(error)})
                    continue
                digest_groups.setdefault((size, digest), []).append(record)

    duplicate_groups = []
    for (size, digest), group in sorted(digest_groups.items()):
        if len(group) < 2:
            continue
        protected = [
            record for record in group
            if record.get("_review_decision") == "keep"
            or "favorite" in record["tags"]
            or any(tag.startswith(ableton_tags.CACHE_PREFIX) for tag in record["tags"])
        ]
        ordered = sorted(
            group,
            key=lambda record: (
                0 if record in protected else 1,
                len(os.path.relpath(record["path"], root)),
                record["path"].casefold(),
            ),
        )
        keep = ordered[0]
        candidates = [
            record for record in ordered[1:]
            if record not in protected
        ]
        if not candidates:
            continue
        summary["duplicate_groups"] += 1
        summary["duplicate_candidate_count"] += len(candidates)
        summary["reclaimable_bytes"] += size * len(candidates)
        duplicate_groups.append({
            "sha256": digest,
            "size": size,
            "keep": keep["path"],
            "protected": [record["path"] for record in protected],
            "candidates": [
                {
                    "path": record["path"],
                    "tags": list(record["tags"]),
                    "reason": "Exact content duplicate",
                }
                for record in candidates
            ],
        })
    for group in duplicate_groups:
        for item in group["candidates"]:
            add_signal(
                "confirmed_redundant", item, "Exact content duplicate",
            )
            add_review_candidate(
                sized_records_by_path[item["path"]], item["reason"], evidence="exact",
            )

    for group in duplicate_groups:
        first = sized_records_by_path.get(group["keep"])
        if first is None:
            continue
        for item in group["candidates"]:
            second = sized_records_by_path.get(item["path"])
            if second is not None:
                add_kick_snare_match(
                    first, second, similarity=1.0, feature="exact content",
                    exact=True,
                )

    summary["kick_snare_pair_count"] = len(kick_snare_matches)
    summary["unreadable_count"] = len(unreadable)
    signal_buckets["technical_problems"].extend(unreadable)
    summary["technical_problem_count"] = len(signal_buckets["technical_problems"])
    summary["review_candidate_count"] = len(review_candidates)
    return {
        "library_root": root,
        "summary": summary,
        "duplicate_groups": duplicate_groups,
        "unreadable": unreadable,
        "review_candidates": review_candidates,
        "signal_buckets": signal_buckets,
        "project_usage": project_usage,
        "asset_audit": asset_audit,
        "sampled_format_groups": sampled_format_groups,
        "near_duplicate_matches": near_duplicate_matches,
        "kick_snare_matches": kick_snare_matches,
        "similar_sound_groups": similar_sound_groups,
        "pack_review": pack_review,
        "cleanup_candidates": list(signal_buckets["confirmed_redundant"]),
        "audio_clutter_unchecked": audio_clutter_unchecked,
    }


def apply_bloat_cleanup(plan, *, progress_callback=None, cancel_event=None):
    """Applies a reviewed cold-storage plan using normal transfer recovery and undo."""
    if not isinstance(plan, dict) or plan.get("version") != 1:
        raise ValueError("Invalid archive move plan.")
    entries = plan.get("entries")
    if not isinstance(entries, list):
        raise ValueError("Archive move plan entries are invalid.")
    library_root = plan.get("library_root")
    cold_storage = plan.get("cold_storage")
    if not isinstance(library_root, str) or not isinstance(cold_storage, str):
        raise ValueError("Archive move plan folders are invalid.")
    library_root = os.path.normpath(os.path.abspath(library_root))
    cold_storage = os.path.normpath(os.path.abspath(cold_storage))
    results = {
        "moved": 0, "moved_paths": [], "skipped": 0,
        "errors": [], "log_path": None, "cancelled": False,
    }
    reconciler = _TransferReconciler()
    try:
        for index, entry in enumerate(entries):
            if progress_callback is not None:
                latest = (
                    os.path.basename(entry["source"])
                    if isinstance(entry, dict) and isinstance(entry.get("source"), str)
                    else None
                )
                progress_callback(JobProgress(
                    "Archive cleanup", "Moving approved sounds",
                    index, len(entries), "sounds", latest,
                ))
            if cancel_event is not None and cancel_event.is_set():
                results["cancelled"] = True
                break
            if not isinstance(entry, dict):
                raise ValueError("Archive move plan contains an invalid entry.")
            raw_source = entry.get("source")
            raw_destination = entry.get("destination")
            if not isinstance(raw_source, str) or not isinstance(raw_destination, str):
                raise ValueError("Archive move plan entry is incomplete.")
            source = os.path.normpath(os.path.abspath(raw_source))
            destination = os.path.normpath(os.path.abspath(raw_destination))
            expected = entry.get("source_identity")
            if not isinstance(expected, dict):
                raise ValueError("Archive move plan entry is incomplete.")
            try:
                source_inside = os.path.normcase(os.path.commonpath((library_root, source))) == os.path.normcase(library_root)
                destination_inside = os.path.normcase(os.path.commonpath((cold_storage, destination))) == os.path.normcase(cold_storage)
            except ValueError:
                source_inside = destination_inside = False
            if not source_inside or not destination_inside:
                raise ValueError("Archive move plan contains a path outside its reviewed folders.")
            if not os.path.isfile(source) or os.path.islink(source):
                results["skipped"] += 1
                results["errors"].append(f"Source is missing or linked: {source}")
                continue
            previous_destination = entry.get("previous_destination")
            destination_identity = entry.get("destination_identity")
            if (previous_destination is None) != (destination_identity is None):
                raise ValueError("Archive replacement plan is incomplete.")
            try:
                _validate_destination(cold_storage, destination)
            except (OSError, ValueError) as error:
                results["skipped"] += 1
                results["errors"].append(f"{source}: {error}")
                continue
            if previous_destination is not None:
                if not isinstance(previous_destination, str) or not isinstance(destination_identity, dict):
                    raise ValueError("Archive replacement plan is invalid.")
                previous_destination = os.path.normpath(os.path.abspath(previous_destination))
                _validate_destination(cold_storage, previous_destination)
                if os.path.normcase(previous_destination) == os.path.normcase(destination):
                    raise ValueError("The previous quarantine version must have a separate path.")
                try:
                    _validate_destination(cold_storage, destination)
                    if (not os.path.isfile(destination)
                            or _file_identity(destination) != destination_identity):
                        raise ValueError("Existing quarantine file changed since preview")
                    if os.path.lexists(previous_destination):
                        raise ValueError("Previous-version path is already occupied")
                except (OSError, ValueError) as error:
                    results["skipped"] += 1
                    results["errors"].append(f"{source}: {error}")
                    continue
            elif os.path.lexists(destination):
                results["skipped"] += 1
                results["errors"].append(f"Destination is already occupied: {destination}")
                continue
            try:
                current_identity = _file_identity(source)
            except OSError as error:
                results["skipped"] += 1
                results["errors"].append(f"{source}: {error}")
                continue
            if current_identity != expected:
                results["skipped"] += 1
                results["errors"].append(f"Source changed since preview: {source}")
                continue
            if "keep" in entry and not _duplicate_keeper_matches(entry["keep"], expected):
                results["skipped"] += 1
                results["errors"].append(f"The copy being kept has changed or is missing: {entry['keep']}")
                continue
            try:
                previous = get_indexed_asset(source, _connection=reconciler.connection)
                if previous is None:
                    raise ValueError(f"Source is no longer indexed: {source}")
                protected = []
                collections = ableton_tags.read_sample_collection_ids([source])
                if (("favorite" in previous["tags"] or ableton_tags.RED_COLLECTION_ID in
                     collections.get(os.path.normcase(os.path.abspath(source)), ()))
                        and not plan.get("include_favorites")):
                    protected.append("favorite")
                if not plan.get("include_live_tagged") and any(
                    tag.startswith(ableton_tags.CACHE_PREFIX) for tag in previous["tags"]
                ):
                    protected.append("manual Live tags")
                if protected:
                    results["skipped"] += 1
                    results["errors"].append(
                        f"Protected since preview ({' and '.join(protected)}): {source}"
                    )
                    continue
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                if results["log_path"] is None:
                    results["log_path"] = _new_move_log_path()
                if previous_destination is not None:
                    os.makedirs(os.path.dirname(previous_destination), exist_ok=True)
                    old_record = get_indexed_asset(destination, _connection=reconciler.connection)
                    old_record_id = _append_move_record(
                        results["log_path"], destination, previous_destination,
                        destination_identity=destination_identity, job_kind="bloat_cleanup",
                        review_decision="save_previous_quarantine",
                        source_root=cold_storage, destination_root=cold_storage,
                    )
                    old_application = _transfer_application(
                        old_record["reason"] if old_record else "previous_quarantine",
                        old_record["confidence"] if old_record else 1.0,
                        old_record["tags"] if old_record else [],
                        log_path=results["log_path"], record_id=old_record_id,
                    )
                    ableton_tags.transfer_sample(
                        destination, previous_destination, application=old_application,
                        reconcile=reconciler,
                    )
                    results.setdefault("replacement_backups", []).append(previous_destination)
                record_id = _append_move_record(
                    results["log_path"], source, destination,
                    destination_identity=expected, job_kind="bloat_cleanup",
                    review_decision="archive",
                    source_root=plan["library_root"], destination_root=plan["cold_storage"],
                )
                application = _transfer_application(
                    previous["reason"], previous["confidence"], previous["tags"],
                    log_path=results["log_path"], record_id=record_id,
                )
                ableton_tags.transfer_sample(
                    source, destination, application=application,
                    reconcile=reconciler,
                )
                results["moved"] += 1
                results["moved_paths"].append(source)
                if previous_destination is not None:
                    results["replaced"] = results.get("replaced", 0) + 1
            except (OSError, ValueError, sqlite3.Error) as error:
                detail = f"{source}: {error}"
                if previous_destination is not None:
                    detail += (
                        f"\nReview the replacement and any previous copy at {previous_destination} "
                        "in History / Recovery before retrying."
                    )
                results["errors"].append(detail)
    finally:
        reconciler.close()
    if progress_callback is not None and entries:
        progress_callback(JobProgress(
            "Archive cleanup", "Moving approved sounds",
            len(entries) if not results["cancelled"] else index,
            len(entries), "sounds",
        ))
    return results


@serialized_config
def set_smart_learning_enabled(enabled):
    """Persists the user's learning preference without changing active sorting rules."""
    global SMART_LEARNING_ENABLED
    enabled = bool(enabled)
    data = {}
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
    data["SMART_LEARNING_ENABLED"] = enabled
    _write_config(data)
    SMART_LEARNING_ENABLED = enabled

def build_learned_rule_pattern(token):
    """Builds and validates a safe word-based pattern for a candidate rule."""
    pattern = rf"\b{re.escape(token)}\w*\b"
    re.compile(pattern)
    return pattern

def iter_active_drum_rules():
    """Returns enabled rules in explicit priority order, retaining legacy rule order."""
    rules = []
    for pattern, folder in DRUM_KEYWORDS.items():
        metadata = RULE_METADATA.get(pattern, {})
        if metadata.get("enabled", True):
            rules.append((int(metadata.get("priority", 0)), pattern, folder, metadata))
    return [(pattern, folder, metadata) for _, pattern, folder, metadata in
            sorted(rules, key=lambda item: item[0], reverse=True)]

def audio_rule_is_override(pattern, folder, metadata=None):
    metadata = RULE_METADATA.get(pattern, {}) if metadata is None else metadata
    return metadata.get(
        "audio_override", _BUILTIN_AUDIO_KEYWORDS.get(pattern) != folder,
    )

def iter_audio_overrides():
    return [
        (pattern, folder, metadata) for pattern, folder, metadata in iter_active_drum_rules()
        if audio_rule_is_override(pattern, folder, metadata)
    ]

def explain_filename(filename, folder_path=""):
    """Shows how a filename would be sorted: the winning rule, other rules that also match, and rules blocked by an exclusion."""
    name = os.path.basename(filename.strip())
    ext = os.path.splitext(name)[1].lower()
    lowered = name.lower()
    normalized = re.sub(r'[_#\-]', ' ', lowered)
    folder_lower = folder_path.lower()
    result = {"filename": name, "file_type": None, "winner": None, "others": [], "excluded": [], "destination": None}
    if ext in NATIVE_EXTS:
        result["file_type"] = (ext, NATIVE_EXTS[ext])
        result["destination"] = NATIVE_EXTS[ext]
        return result
    if ext in SYNTH_EXTS:
        result["file_type"] = (ext, SYNTH_EXTS[ext])
        result["destination"] = serum_presets.destination(name, SYNTH_EXTS[ext])
        return result
    if ext in ('.mid', '.midi'):
        result["file_type"] = (ext, "Midi")
        result["destination"] = "Midi"
        return result
    if ext in AUDIO_EXTS and name_is_demo(name):
        result["demo"] = True
        result["destination"] = "/".join(DEMO_FOLDER)
        return result
    if ext in AUDIO_EXTS:
        result["audio"] = True
    for pattern, folder, metadata in iter_audio_overrides():
        hit = any(_safe_search(pattern, text) for text in (normalized, lowered, folder_lower) if text)
        if not hit:
            continue
        blocked = any(
            _safe_search(exclusion, text)
            for exclusion in metadata.get("exclude", [])
            for text in (normalized, lowered, folder_lower) if text
        )
        if blocked:
            result["excluded"].append((pattern, folder))
        elif result["winner"] is None:
            result["winner"] = (pattern, folder)
            if not result.get("loop"):
                result["destination"] = "Samples/One-Shots/" + folder
        else:
            result["others"].append((pattern, folder))
    return result

def _safe_search(pattern, text):
    try:
        return bool(re.search(pattern, text))
    except re.error:
        return False

def _pattern_samples(pattern, limit=24):
    """Builds example filenames that a rule pattern matches, for comparing rules."""
    try:
        import re._parser as parser
        import re._constants as const
    except ImportError:
        return []
    try:
        parsed = parser.parse(pattern)
    except re.error:
        return []

    def class_char(items):
        if any(op is const.NEGATE for op, _ in items):
            return " "
        for op, arg in items:
            if op is const.LITERAL:
                return chr(arg)
            if op is const.RANGE:
                return chr(arg[0])
            if op is const.CATEGORY:
                return " " if "SPACE" in str(arg) and "NOT" not in str(arg) else "1" if "DIGIT" in str(arg) else "a"
        return "a"

    def expand(items):
        results = [""]
        for op, arg in items:
            if op is const.LITERAL:
                options = [chr(arg)]
            elif op is const.IN:
                options = [class_char(arg)]
            elif op is const.ANY:
                options = ["a"]
            elif op is const.CATEGORY:
                options = [class_char([(op, arg)])]
            elif op is const.SUBPATTERN:
                options = expand(list(arg[-1]))
            elif op is const.BRANCH:
                options = [text for branch in arg[1] for text in expand(list(branch))]
            elif op in (const.MAX_REPEAT, const.MIN_REPEAT):
                low, _high, body = arg
                inner = expand(list(body))
                options = ([""] if low == 0 else []) + inner
            else:
                options = [""]
            results = list(dict.fromkeys(
                prefix + option for prefix in results for option in options
            ))[:limit]
        return results

    samples = []
    for sample in expand(list(parsed)):
        sample = sample.strip()
        if len(sample) >= 2 and sample not in samples:
            try:
                if re.search(pattern, sample) or re.search(pattern, sample.lower()):
                    samples.append(sample)
            except re.error:
                return []
    return samples

def _rule_matches(pattern, sample):
    try:
        return bool(re.search(pattern, sample) or re.search(pattern, sample.lower()))
    except re.error:
        return False

def _ordered_rule_patterns(data):
    """Returns every rule pattern from highest to lowest priority."""
    keywords = data.get("DRUM_KEYWORDS", {})
    metadata = data.get("RULE_METADATA", {})
    total = len(keywords)
    ranked = [
        (int(metadata.get(pattern, {}).get("priority", total - index)), index, pattern)
        for index, pattern in enumerate(keywords)
    ]
    return [pattern for _, _, pattern in sorted(ranked, key=lambda item: (-item[0], item[1]))]

def _apply_rule_order(data, ordered):
    """Stores a strictly descending, unique priority for every rule in order."""
    metadata = data.setdefault("RULE_METADATA", {})
    for position, pattern in enumerate(ordered):
        entry = metadata.setdefault(pattern, {"enabled": True, "exclude": []})
        entry["priority"] = len(ordered) - position

def plan_rule_placement(pattern, folder, data=None):
    """Chooses where a new rule belongs so it does not steal or lose files unexpectedly.

    A rule that is broader than the new one (it matches the new rule's examples
    but not the reverse) must rank below it, otherwise it would swallow its files.
    A rule that is more specific than the new one must stay above it.
    Returns (index, rules_to_stay_below, rules_to_stay_above) with index counted
    from the top of the current priority order.
    """
    if data is None:
        data = {"DRUM_KEYWORDS": DRUM_KEYWORDS, "RULE_METADATA": RULE_METADATA}
    ordered = [p for p in _ordered_rule_patterns(data) if p != pattern]
    metadata = data.get("RULE_METADATA", {})
    keywords = data.get("DRUM_KEYWORDS", {})
    new_samples = _pattern_samples(pattern)
    broader, narrower = [], []
    for index, other in enumerate(ordered):
        if keywords.get(other) == folder or not metadata.get(other, {}).get("enabled", True):
            continue
        other_samples = _pattern_samples(other)
        other_covers_new = any(_rule_matches(other, s) for s in new_samples)
        new_covers_other = any(_rule_matches(pattern, s) for s in other_samples)
        if other_covers_new and not new_covers_other:
            broader.append(index)
        elif new_covers_other and not other_covers_new:
            narrower.append(index)
    if broader:
        index = min(broader)
    elif narrower:
        index = max(narrower) + 1
    else:
        index = len(ordered)
    return (
        index,
        [ordered[i] for i in broader],
        [ordered[i] for i in narrower],
    )

def suggest_rule_priority(pattern, folder):
    """Previews where a new rule would rank, without changing anything."""
    index, broader, narrower = plan_rule_placement(pattern, folder)
    total = len([p for p in DRUM_KEYWORDS if p != pattern]) + 1
    return {"position": index + 1, "total": total, "above": broader, "below": narrower}

def _normalized_rule_metadata(keywords, metadata):
    normalized = {key: dict(value) for key, value in metadata.items()}
    for index, pattern in enumerate(keywords):
        normalized.setdefault(pattern, {
            "priority": len(keywords) - index, "enabled": True, "exclude": [],
        })
    return normalized

def _read_reviewed_rules():
    original = None
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "rb") as file:
            original = file.read()
        data = json.loads(original)
        _validate_config(data)
        keywords = dict(data.get("DRUM_KEYWORDS", {}))
        metadata = _normalized_rule_metadata(keywords, data.get("RULE_METADATA", {}))
    else:
        data = {}
        keywords = dict(DRUM_KEYWORDS)
        metadata = _normalized_rule_metadata(keywords, RULE_METADATA)
    reviewed_metadata = _normalized_rule_metadata(DRUM_KEYWORDS, RULE_METADATA)
    if keywords != DRUM_KEYWORDS or metadata != reviewed_metadata:
        raise ValueError(
            "Sorting rules changed outside this review. Refresh the rules and review "
            "the change again. No rule was saved."
        )
    data["DRUM_KEYWORDS"] = keywords
    data["RULE_METADATA"] = metadata
    return data, original

@serialized_config
def add_rule_with_smart_priority(pattern, folder):
    """Adds a rule, ranks it using plan_rule_placement, and persists the change."""
    re.compile(pattern)
    data, original = _read_reviewed_rules()
    index, broader, narrower = plan_rule_placement(pattern, folder, data)
    ordered = [p for p in _ordered_rule_patterns(data) if p != pattern]
    data["DRUM_KEYWORDS"][pattern] = folder
    data["RULE_METADATA"].setdefault(pattern, {"enabled": True, "exclude": []})
    data["RULE_METADATA"][pattern]["audio_override"] = True
    ordered.insert(index, pattern)
    _apply_rule_order(data, ordered)
    _write_config(data, expected_content=original)
    load_external_config()
    return {"position": index + 1, "total": len(ordered),
            "above": broader, "below": narrower}

@serialized_config
def move_rule(pattern, direction):
    """Moves a rule one step up (-1) or down (+1) in priority and persists it."""
    if pattern not in DRUM_KEYWORDS:
        raise ValueError("Rule pattern was not found.")
    data, original = _read_reviewed_rules()
    ordered = _ordered_rule_patterns(data)
    index = ordered.index(pattern)
    target = index + (-1 if direction < 0 else 1)
    if target < 0 or target >= len(ordered):
        return False
    ordered[index], ordered[target] = ordered[target], ordered[index]
    _apply_rule_order(data, ordered)
    _write_config(data, expected_content=original)
    load_external_config()
    return True

def find_rule_competitions():
    """Lists pairs of enabled rules that can match the same filename but sort it differently.

    Each item is (winner_pattern, loser_pattern, winner_folder, loser_folder, example).
    """
    competitions = []
    rules = iter_audio_overrides()
    samples = {pattern: _pattern_samples(pattern) for pattern, _, _ in rules}
    for index, (pattern, folder, _) in enumerate(rules):
        for other_pattern, other_folder, _ in rules[index + 1:]:
            if folder == other_folder:
                continue
            shared = [
                s for s in samples[pattern] + samples[other_pattern]
                if _rule_matches(pattern, s) and _rule_matches(other_pattern, s)
            ]
            if shared:
                competitions.append((pattern, other_pattern, folder, other_folder, shared[0]))
    return competitions

def find_shadowed_rules():
    """Enabled rules that can never win: every filename they match is already claimed by a higher-priority rule.

    Returns {pattern: [higher_pattern, ...]}. Judged from example filenames, so it errs on the side of silence.
    """
    shadowed = {}
    rules = iter_audio_overrides()
    for index, (pattern, _folder, _meta) in enumerate(rules):
        samples = [s for s in _pattern_samples(pattern) if _rule_matches(pattern, s)]
        if not samples or index == 0:
            continue
        higher = [(p, m) for p, _f, m in rules[:index] if not m.get("exclude")]
        if all(any(_rule_matches(p, s) for p, _m in higher) for s in samples):
            shadowed[pattern] = [p for p, _m in higher if any(_rule_matches(p, s) for s in samples)]
    return shadowed

@serialized_config
def set_rule_metadata(pattern, *, enabled=None, priority=None, exclude=None):
    """Updates lifecycle metadata for an existing rule and persists it."""
    if pattern not in DRUM_KEYWORDS:
        raise ValueError("Rule pattern was not found.")
    data, original = _read_reviewed_rules()
    metadata = data.setdefault("RULE_METADATA", {}).setdefault(pattern, {
        "priority": 0, "enabled": True, "exclude": []
    } if pattern not in RULE_METADATA else dict(RULE_METADATA[pattern]))
    if enabled is not None:
        metadata["enabled"] = bool(enabled)
        metadata["audio_override"] = bool(enabled)
    if priority is not None:
        metadata["priority"] = int(priority)
    if exclude is not None:
        if not isinstance(exclude, (list, tuple)) or any(
            not isinstance(item, str) or not item for item in exclude
        ):
            raise ValueError("Rule exclusions must be non-empty regex strings.")
        for item in exclude:
            try:
                re.compile(item)
            except re.error as error:
                raise ValueError(f"Invalid rule exclusion regex: {error}") from error
        metadata["exclude"] = list(exclude)
    _write_config(data, expected_content=original)
    load_external_config()

def is_reviewable_learning_candidate(candidate):
    """Keep retained historical candidates below today's support floor out of review."""
    count = candidate.get("count", 0)
    return (
        candidate.get("status", "pending") == "pending"
        and isinstance(count, int) and not isinstance(count, bool)
        and count >= MIN_RULE_EVIDENCE
    )


@serialized_config
def restore_quarantined_suggestion(kind, token, target, library_root):
    """Make an inactive suggestion eligible for rechecking, without enabling a rule."""
    keys = {"one-shot": "LEARNED_RULE_CANDIDATES", "loop": "LOOP_ROLE_CANDIDATES"}
    if kind not in keys:
        raise ValueError("Unknown suggestion type.")
    with open(CONFIG_FILE, "rb") as handle:
        original = handle.read()
    data = _validate_config(json.loads(original))
    allowed = {"rejected", "removed"} if kind == "loop" else {"rejected"}
    candidate = next((
        item for item in data.get(keys[kind], [])
        if item.get("token") == token and item.get("target") == target
        and item.get("library_root") == library_root
        and item.get("status") in allowed
    ), None)
    if candidate is None:
        raise ValueError("This suggestion is no longer in quarantine. Reopen the list.")
    candidate["status"] = "stale"
    candidate.pop("decision_reason", None)
    candidate["stale_reason"] = "Restored from quarantine; refresh to check current support."
    _write_config(data, expected_content=original)
    load_external_config()


@serialized_config
def record_learning_evidence(evidence, minimum_count=MIN_RULE_EVIDENCE):
    """Accumulates evidence and returns newly created review candidates."""
    global LEARNING_COUNTS, LEARNED_RULE_CANDIDATES
    if not SMART_LEARNING_ENABLED:
        return []

    data = {}
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)

    counts = data.setdefault("LEARNING_COUNTS", {})
    candidates = data.setdefault("LEARNED_RULE_CANDIDATES", [])
    created = []
    for (token, target), count in Counter(evidence).items():
        key = f"{token}|{target}"
        entry = counts.setdefault(key, {"token": token, "target": target, "count": 0})
        entry["count"] += count
        pending = next((
            c for c in candidates if c.get("token") == token and c.get("target") == target
            and c.get("status", "pending") == "pending"
        ), None)
        if pending is not None:
            if pending.get("evidence_source") not in {"live_manual", "filename_vocabulary"}:
                pending["count"] = entry["count"]
            continue
        if entry["count"] < minimum_count:
            continue
        candidate = {
            "token": token,
            "target": target,
            "count": entry["count"],
            "pattern": build_learned_rule_pattern(token),
            "status": "pending",
            "evidence_source": "historical_observations",
        }
        candidates.append(candidate)
        created.append(candidate)

    if created or evidence:
        data["LEARNING_COUNTS"] = counts
        data["LEARNED_RULE_CANDIDATES"] = candidates
        _write_config(data)
        load_external_config()
    return created

def review_learning_candidate(token, target, decision):
    """Approves or rejects one pending candidate and persists the decision."""
    review_learning_candidates(((token, target),), decision)


def review_learning_candidates(selections, decision, *, library_root=None):
    """Validate all selected candidates before persisting any rule or decision."""
    if decision not in {"approved", "rejected"}:
        raise ValueError("Candidate decision must be approved or rejected.")
    selections = tuple(dict.fromkeys(selections))
    if not selections:
        raise ValueError("Select at least one pending learning candidate.")
    data = {}
    original = None
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'rb') as f:
            original = f.read()
        data = json.loads(original)
    candidates = data.setdefault("LEARNED_RULE_CANDIDATES", [])
    matching = []
    for token, target in selections:
        matches = [
            item for item in candidates
            if item.get("token") == token and item.get("target") == target
            and item.get("status", "pending") == "pending"
            and (library_root is None or suggestion_in_library(item, library_root, allow_unscoped=True))
        ]
        if not matches:
            raise ValueError("Pending learning candidate was not found.")
        if library_root is not None and len(matches) != 1:
            raise ValueError("This suggestion has multiple matching records. Refresh suggestions before retrying.")
        matching.append(matches[0])
    if decision == "approved":
        if not all(is_reviewable_learning_candidate(candidate) for candidate in matching):
            raise ValueError(
                f"Suggestions require at least {MIN_RULE_EVIDENCE} supporting observations. "
                "Below-threshold historical suggestions cannot be approved."
            )
        import rule_suggester
        refreshed = rule_suggester.revalidate_candidates(matching)
        if not all(is_reviewable_learning_candidate(candidate) for candidate in refreshed):
            raise ValueError(
                f"Current evidence falls below {MIN_RULE_EVIDENCE} supporters. "
                "No selected suggestions were approved."
            )
        for candidate, current in zip(matching, refreshed):
            candidate.update(current)
            target = candidate["target"]
            data.setdefault("DRUM_KEYWORDS", {})[candidate["pattern"]] = target
            data.setdefault("RULE_METADATA", {})[candidate["pattern"]] = {
                "enabled": True, "exclude": [], "audio_override": True,
            }
            data["DRUM_KEYWORDS"] = {**DRUM_KEYWORDS, **data["DRUM_KEYWORDS"]}
            data["RULE_METADATA"] = {**RULE_METADATA, **data["RULE_METADATA"]}
            index, _, _ = plan_rule_placement(candidate["pattern"], target, data)
            ordered = [p for p in _ordered_rule_patterns(data) if p != candidate["pattern"]]
            ordered.insert(index, candidate["pattern"])
            _apply_rule_order(data, ordered)
    for candidate in matching:
        candidate["status"] = decision
        if decision == "rejected":
            candidate["decision_reason"] = "dismissed"
    current = None
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'rb') as f:
            current = f.read()
    if current != original:
        raise ValueError("Rules or profile changed during review. No selected suggestions were approved; retry.")
    _write_config(data, expected_content=original)
    load_external_config()

# sorter_engine.py - Piece 2: Class Initialization & Background Thread Routing
def _check_unlinked_path(path):
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        junction = (
            os.name == "nt" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
        )
        if stat.S_ISLNK(info.st_mode) or junction:
            raise ValueError(f"Linked paths are not supported: {part}")


class ParallelLibrarySorter:
    def __init__(self, src_path, dest_path, window_el, update_status_callback, done_callback=None, copy_mode=False,
                 smart_learning_enabled=None, preview_only=False, *, audio_only=False,
                 supported_only=False, approved_plan=None, result_callback=None,
                 additional_sources=()):
        """Initializes the multi-threaded file distribution and structural optimization engine."""
        self.src = os.path.normpath(src_path)
        self.source_roots = (self.src, *(os.path.normpath(path) for path in additional_sources))
        self.dest = os.path.normpath(dest_path)
        self.window = window_el
        self.update_status = update_status_callback
        self.done_callback = done_callback
        self.result_callback = result_callback
        self.copy_mode = copy_mode
        self.smart_learning_enabled = SMART_LEARNING_ENABLED if smart_learning_enabled is None else bool(smart_learning_enabled)
        self.preview_only = bool(preview_only)
        self.audio_only = bool(audio_only)
        self.supported_only = bool(supported_only)
        self.approved_plan = copy.deepcopy(approved_plan)
        self.reviewed_plan = None
        self.skipped_records = []
        self._scan_inventory = []
        
        self.total_files = 0
        self.processed_files = 0
        self.successful_files = 0
        self.job_operation = (
            "Organization"
            if os.path.normcase(self.src) == os.path.normcase(self.dest)
            else "Import"
        )
        self.raw_unmatched_tokens = []
        self.harvested_metadata = {}
        self._harvested_by_root = {}
        self.manual_live_assignments = {}
        self.audio_type_checks = {}
        self.audio_category_checks = {}
        self.category_planner = None
        self._audio_type_cache = None
        self.rack_live_assignments = {}
        self.preview_records = []
        self.operation_plan = []
        self._planning_only = False
        self._plan_lock = threading.Lock()
        self._reserved_destinations = {}
        self._planned_directories = set()
        self._completed_plan_sources = set()
        self._transfer_reconciler = None
        self.move_log_path = None
        self.lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.worker_thread = None
        self.cancel_requested_at = None
        self.phase_seconds = {}
        self._destination_metadata_folders = set()
        self._destination_metadata = {}
        self.operation_errors = []
        self.indexed_tags_by_path = {}
        self.indexed_tags_cache_loaded = False
        self.reviewed_placements_by_path = {}
        self.indexed_classifications_by_path = {}
        
        # Operational Analytics Register Ledger Matrix Tracking
        self.stats = {
            "Native Live Racks (.adg, .amxd, .alc, .adv)": 0, 
            "Synth Presets & Wavetables (.fxp, .vital)": 0, 
            "Loops Separated by BPM & Key": 0, 
            "One-Shots Grouped by Drum Type": 0, 
            "Samples moved to Needs review": 0,
            "Samples imported to Needs review": 0,
            DEMO_STAT: 0,
            "Skipped Duplicate Items": 0, 
            "Non-audio Files Excluded": 0,
            "ZIP Files Skipped": 0,
            "Errors/Skipped Files": 0,
            "New Metadata Rules Learned & Written": 0,
            "New Learning Candidates": 0,
            TAG_HOLD_STAT: 0,
            "Audio types checked": 0,
            "Audio types uncertain": 0,
            "Audio type checks unavailable": 0,
            "Audio categories need review": 0,
            "Audio category checks unavailable": 0,
            "Cached sound fingerprints reused": 0,
            "New sound fingerprints": 0,
            "Repeated folder files moved": 0,
            "Repeated folder collisions": 0,
        }

    def create_job_result(self):
        error_count = max(
            self.stats.get("Errors/Skipped Files", 0),
            len(self.operation_errors),
        )
        if self.cancel_event.is_set():
            outcome = JobOutcome.CANCELLED
        elif error_count:
            outcome = (
                JobOutcome.PARTIAL
                if self.successful_files
                else JobOutcome.FAILED
            )
        else:
            outcome = JobOutcome.COMPLETED
        return JobResult(
            operation=self.job_operation,
            outcome=outcome,
            processed=self.processed_files,
            succeeded=self.successful_files,
            total=self.total_files,
            error_count=error_count,
            preview=self.preview_only,
            copy_mode=self.copy_mode,
            counts=dict(self.stats),
        )

    def _notify_completion(self):
        if self.result_callback is not None:
            result = self.create_job_result()
            self.window.after(
                0, lambda result=result: self.result_callback(result)
            )
        elif self.done_callback is not None:
            self.window.after(
                0,
                lambda: self.done_callback(self.stats, self.copy_mode),
            )

    def start_parallel_sort(self, *, job_lease=None):
        """Spins up background threading networks to execute operations without freezing the UI."""
        lease = self._claim_job("Import/cleanup preview" if self.preview_only else "Import/cleanup", job_lease)
        if lease is None:
            return
        started = time.perf_counter()
        def background_execution_pipeline():
            try:
                planning_started = time.perf_counter()
                _validate_config({
                    "DRUM_KEYWORDS": DRUM_KEYWORDS, "SYNTH_EXTS": SYNTH_EXTS,
                    "NATIVE_EXTS": NATIVE_EXTS,
                })
                routing_state = self._routing_state()
                try:
                    metadata_before = self._metadata_state()
                except _WindowsExtendedPathRequired:
                    self.source_roots = tuple(
                        _extended_windows_path(root) for root in self.source_roots
                    )
                    metadata_before = self._metadata_state()
                nested_serum_root = os.path.join(self.dest, "Serum Presets", "Serum 2 Presets")
                if (any(serum_presets.is_user_folder(folder) for folder in SYNTH_EXTS.values())
                        and os.path.isdir(nested_serum_root)):
                    raise ValueError(
                        "The Serum 2 resource folder is still nested inside Serum Presets. "
                        "Complete the reviewed relocation of the entire Serum 2 Presets folder "
                        "to the User Library root before importing or organizing. "
                        "Do not merge resource folders; no files were moved."
                    )
                self.window.after(0, lambda: self.update_status("Reading Ableton tags…"))
                
                self._harvested_by_root = {
                    root: harvest_ableton_metadata(root) for root in self.source_roots
                }
                self.harvested_metadata = self._harvested_by_root[self.source_roots[0]]
                try:
                    (self.indexed_tags_by_path, self.reviewed_placements_by_path,
                     self.indexed_classifications_by_path) = _read_routing_index()
                    self.indexed_tags_cache_loaded = True
                    if any(root.startswith("\\\\?\\") for root in self.source_roots):
                        self.indexed_tags_by_path = {
                            _resolved_route_path(path): tags
                            for path, tags in self.indexed_tags_by_path.items()
                        }
                        self.reviewed_placements_by_path = {
                            _resolved_route_path(path): (
                                size, modified, _resolved_route_path(root),
                            )
                            for path, (size, modified, root)
                            in self.reviewed_placements_by_path.items()
                        }
                        self.indexed_classifications_by_path = {
                            _resolved_route_path(path): value
                            for path, value in self.indexed_classifications_by_path.items()
                        }
                except sqlite3.Error as error:
                    raise OSError(f"Cannot read saved routing/index tags; no files were moved: {error}") from error

                self.window.after(0, lambda: self.update_status("Scanning the Library…"))

                execution_manifest, self._scan_inventory, scan_skips = self._scan_manifest()
                self.skipped_records = list(scan_skips)
                self.stats["Non-audio Files Excluded"] = sum(
                    row["reason"] == "file_type_excluded" for row in scan_skips
                )
                if self.supported_only:
                    self.stats["ZIP Files Skipped"] = sum(
                        row["reason"] == "file_type_excluded"
                        and os.path.splitext(row["source"])[1].lower() == ".zip"
                        for row in scan_skips
                    )
                if self.cancel_event.is_set():
                    return
                self.total_files = len(execution_manifest)
                try:
                    self.manual_live_assignments = ableton_tags.read_sample_assignments(
                        os.path.join(folder, name) for folder, name in execution_manifest
                        if os.path.splitext(name)[1].lower() in AUDIO_EXTS
                    )
                    self.rack_live_assignments = ableton_tags.read_sample_assignments(
                        os.path.join(folder, name) for folder, name in execution_manifest
                        if os.path.splitext(name)[1].lower() == ".adg"
                    )
                except (OSError, ValueError) as error:
                    self.record_operation_error(self.src, self.dest, "read_manual_live_tags", error)
                    self.increment_stat_safe("Errors/Skipped Files")
                    self.window.after(0, lambda error=error: self.update_status(
                        f"Manual Live metadata could not be read; operation aborted: {error}"
                    ))
                    return
                
                audio_started = time.perf_counter()
                audio_sources = [
                    os.path.join(folder, name) for folder, name in execution_manifest
                    if os.path.splitext(name)[1].lower() in AUDIO_EXTS
                ]
                last_update = 0
                for index, source in enumerate(audio_sources):
                    if self.cancel_event.is_set():
                        return
                    now = time.monotonic()
                    if now - last_update >= 0.1:
                        update = JobProgress(
                            self.job_operation, "Checking loops and one-shots",
                            index, len(audio_sources), unit="sounds",
                        )
                        self.window.after(0, lambda status=update: self.update_status(status))
                        last_update = now
                    self._check_audio_type(source)
                if self.cancel_event.is_set():
                    return
                if audio_sources:
                    update = JobProgress(
                        self.job_operation, "Checking loops and one-shots",
                        len(audio_sources), len(audio_sources), unit="sounds",
                    )
                    self.window.after(0, lambda status=update: self.update_status(status))
                self.phase_seconds["audio_type_seconds"] = time.perf_counter() - audio_started
                self.window.after(0, lambda: self.update_status(
                    "Planning where each file will go…"
                ))
                operation_name = (
                    "Organization"
                    if os.path.normcase(self.src) == os.path.normcase(self.dest)
                    else "Import"
                )
                self._planning_only = True
                try:
                    self._plan_manifest(execution_manifest, operation_name)
                    if self.cancel_event.is_set():
                        return
                finally:
                    self._planning_only = False
                self.phase_seconds["planning_seconds"] = time.perf_counter() - planning_started
                validation_started = time.perf_counter()
                if self._routing_state() != routing_state:
                    raise ValueError(
                        "Routing settings changed during destination planning; no files were moved. Preview again."
                    )
                if self._metadata_state() != metadata_before:
                    raise ValueError("Source metadata changed during planning. Preview again; no files were moved.")
                if self.operation_errors or self.cancel_event.is_set():
                    return
                _, current_inventory, current_skips = self._scan_manifest()
                if self.cancel_event.is_set():
                    return
                if current_inventory != self._scan_inventory or current_skips != scan_skips:
                    raise ValueError("Source inventory changed during planning; no files were moved. Preview again.")
                for record in self.operation_plan:
                    self._validate_planned_inputs(record)
                if self._folder_metadata_state(self._destination_metadata_folders) != self._destination_metadata:
                    raise ValueError("Destination metadata changed during planning; no files were moved.")
                if self.category_planner is not None:
                    self.category_planner.validate_references()
                self.reviewed_plan = self._make_reviewed_plan(routing_state, metadata_before)
                if self.approved_plan is not None:
                    self.validate_approved_plan(self.approved_plan)
                self.phase_seconds["approval_validation_seconds"] = time.perf_counter() - validation_started
                if self.preview_only:
                    return

                transfer_started = time.perf_counter()
                manifest_paths = {os.path.join(folder, name) for folder, name in execution_manifest}
                held_paths = {row["source"] for row in self.skipped_records} & manifest_paths
                self.successful_files = self.total_files - len(self.operation_plan) - len(held_paths)
                if self.operation_plan and not self.preview_only:
                    # A duplicate may depend on an earlier planned copy/move of the same name.
                    groups = {}
                    for record in self.operation_plan:
                        groups.setdefault(self._destination_key(record["destination_path"]), []).append(record)
                    self.processed_files = self.total_files - len(self.operation_plan)
                    reconciler = _TransferReconciler()
                    self._transfer_reconciler = reconciler
                    try:
                        with ThreadPoolExecutor(max_workers=4) as executor:
                            batch_size = 256
                            grouped_records = list(groups.values())
                            for batch_start in range(0, len(grouped_records), batch_size):
                                if self.cancel_event.is_set():
                                    break
                                batch = grouped_records[batch_start:batch_start + batch_size]
                                futures = [
                                    executor.submit(self._execute_group, records)
                                    for records in batch
                                ]
                                for future in as_completed(futures):
                                    try:
                                        future.result()
                                    except Exception as worker_error:
                                        self.window.after(
                                            0,
                                            lambda error=worker_error: self.update_status(
                                                f"Could not process a file: {error}"
                                            )
                                        )
                    finally:
                        self._transfer_reconciler = None
                        reconciler.close()

                self.phase_seconds["transfer_seconds"] = time.perf_counter() - transfer_started
                if self.raw_unmatched_tokens and self.smart_learning_enabled and not self.preview_only:
                    try:
                        candidates = record_learning_evidence(self.raw_unmatched_tokens)
                        self.stats["New Learning Candidates"] = len(candidates)
                    except (OSError, ValueError, json.JSONDecodeError, re.error) as learning_error:
                        learning_message = str(learning_error)
                        self.window.after(0, lambda: self.update_status(
                            f"New sorting suggestions could not be saved: {learning_message}"))

                if not self.copy_mode and not self.preview_only:
                    self.window.after(0, lambda: self.update_status("Removing empty folders…"))
                    for root in self.source_roots:
                        force_delete_empty_folders(root)

                if (not self.preview_only and not self.cancel_event.is_set()
                        and (self.operation_plan or os.path.lexists(self.dest))):
                    try:
                        connection = _asset_index_connection()
                        try:
                            _prune_missing_assets(connection, self.dest)
                            connection.commit()
                        finally:
                            connection.close()
                    except (OSError, sqlite3.Error) as index_error:
                        self.record_operation_error(
                            self.dest, "", "index reconciliation", index_error
                        )
                        self.increment_stat_safe("Errors/Skipped Files")
                        self.window.after(
                            0, lambda error=index_error: self.update_status(
                                f"Library search data could not be updated: {error}"
                            )
                        )
                    
                operation_name = (
                    "Organization"
                    if os.path.normcase(self.src) == os.path.normcase(self.dest)
                    else "Import"
                )
                if self.cancel_event.is_set():
                    self.window.after(0, lambda name=operation_name: self.update_status(
                        f"{name} stopped. Review the summary; completed moves can be undone."
                    ))
                elif self.operation_errors:
                    self.window.after(0, lambda name=operation_name: self.update_status(
                        f"{name} finished with errors; review the summary."
                    ))
                else:
                    self.window.after(0, lambda name=operation_name: self.update_status(f"{name} complete."))
            except Exception as pipeline_err:
                self.record_operation_error(self.src, self.dest, "pipeline", pipeline_err)
                self.increment_stat_safe("Errors/Skipped Files")
                self.window.after(0, lambda error=pipeline_err: self.update_status(f"Error: {error}"))
            finally:
                try:
                    if self.category_planner is not None:
                        self.stats["Cached sound fingerprints reused"] = self.category_planner.cached
                        self.stats["New sound fingerprints"] = self.category_planner.fingerprinted
                        self.category_planner.close()
                        self.category_planner = None
                    if self._audio_type_cache is not None:
                        self._audio_type_cache.close()
                        self._audio_type_cache = None
                    self._record_performance(started)
                finally:
                    lease.release()
                    self._notify_completion()

        self._start_owned_thread(background_execution_pipeline, lease, "library-sorter")

    def _claim_job(self, label, inherited=None):
        try:
            if len(self.source_roots) > 1:
                roots = [os.path.abspath(root) for root in self.source_roots]
                comparison_roots = [_resolved_route_path(root) for root in roots]
                for root in roots:
                    _check_unlinked_path(Path(root))
                    if not os.path.isdir(root):
                        raise ValueError(f"Import source folder is unavailable: {root}")
                for index, first in enumerate(comparison_roots):
                    for second in comparison_roots[index + 1:]:
                        try:
                            common = os.path.commonpath((first, second))
                        except ValueError:
                            continue
                        if os.path.normcase(common) in (os.path.normcase(first), os.path.normcase(second)):
                            raise ValueError("Import source folders must not overlap.")
                destination = _resolved_route_path(os.path.abspath(self.dest))
                for root in comparison_roots:
                    try:
                        common = os.path.commonpath((root, destination))
                    except ValueError:
                        continue
                    if os.path.normcase(common) in (os.path.normcase(root), os.path.normcase(destination)):
                        raise ValueError(
                            "Mixed ZIP imports require source and destination folders that do not overlap."
                        )
            self._validate_audio_only_mode()
            if CONFIG_LOAD_ERROR or XO_CONFIG_LOAD_ERROR:
                raise ValueError(CONFIG_LOAD_ERROR or XO_CONFIG_LOAD_ERROR)
            pending = pending_legacy_exclusions() if os.path.isfile(CONFIG_FILE) else []
            if pending:
                names = sorted({name for entry in pending for name in entry["missing"]})
                raise ValueError(
                    "Previous Skip Folders settings need review before importing or organizing: "
                    + ", ".join(names) + ". Open Skip Folders > Review previous settings."
                )
        except (OSError, ValueError) as error:
            if inherited is not None:
                inherited.release()
            self.record_operation_error(self.src, self.dest, "Skip Folders safety check", error)
            self.increment_stat_safe("Errors/Skipped Files")
            self.window.after(0, lambda error=error: self.update_status(str(error)))
            self._notify_completion()
            return None
        lease = inherited if inherited is not None else library_jobs.coordinator.claim(label)
        if lease is not None and not lease.active:
            lease = None
        if lease is None:
            error = ValueError(
                f"Library is busy: {library_jobs.coordinator.active_label}. "
                "Wait for that operation to finish or cancel it before retrying."
            )
            self.record_operation_error(self.src, self.dest, "job ownership", error)
            self.increment_stat_safe("Errors/Skipped Files")
            self.window.after(0, lambda: self.update_status(str(error)))
            self._notify_completion()
        return lease

    def _start_owned_thread(self, target, lease, name):
        self.worker_thread = threading.Thread(target=target, name=name, daemon=False)
        try:
            self.worker_thread.start()
        except RuntimeError as error:
            lease.release()
            self.record_operation_error(self.src, self.dest, "worker startup", error)
            self.increment_stat_safe("Errors/Skipped Files")
            self._notify_completion()

    def cancel(self):
        """Requests cancellation without interrupting the file currently being processed."""
        if self.cancel_requested_at is None:
            self.cancel_requested_at = time.perf_counter()
        self.cancel_event.set()

    def _record_performance(self, started, operation=None):
        completed = len(self._completed_plan_sources)
        planned = len(self.operation_plan)
        transferred_bytes = sum(
            record["source_identity"]["size"] for record in self.operation_plan
            if record["source"] in self._completed_plan_sources and record["action"] != "duplicate"
        )
        if operation == "serum_resource_import":
            planned = self.total_files
            completed = (
                self.stats["Serum 2 Resource Files Copied"] + self.stats["Skipped Duplicate Items"]
                if not self.preview_only else 0
            )
            transferred_bytes = self._resource_bytes_copied
        elapsed = max(time.perf_counter() - started, 0.000001)
        cancelled = self.cancel_event.is_set()
        errors = self.stats["Errors/Skipped Files"]
        performance_log.record(
            operation or ("organize" if self.src == self.dest else "import"),
            started,
            outcome="cancelled" if cancelled else "failed" if errors else "completed",
            preview=self.preview_only, copy_mode=self.copy_mode,
            audio_only=self.audio_only,
            excluded_non_audio=self.stats["Non-audio Files Excluded"],
            total_files=self.total_files, processed_files=self.processed_files,
            planned_files=planned, completed_files=completed,
            transferred_bytes=transferred_bytes, errors=errors,
            files_per_second=completed / elapsed, bytes_per_second=transferred_bytes / elapsed,
            processed_files_per_second=self.processed_files / elapsed,
            cancellation_seconds=(
                max(0.0, time.perf_counter() - self.cancel_requested_at)
                if self.cancel_requested_at is not None else None
            ),
            **self.phase_seconds,
        )

    def is_running(self):
        """Returns whether the sorter worker is still active."""
        return self.worker_thread is not None and self.worker_thread.is_alive()

    def _accepts_file(self, filename):
        extension = os.path.splitext(filename)[1].lower()
        if self.audio_only:
            return extension in AUDIO_EXTS
        if self.supported_only:
            return extension in INDEXABLE_SOUND_EXTS or (
                extension in SUPPORTED_PRESET_EXTS
                and (extension in SYNTH_EXTS or extension in NATIVE_EXTS)
            )
        return True

    def _scan_manifest(self):
        manifest, inventory, skipped = [], [], []
        stack, visited = [(root, root) for root in self.source_roots], set()
        while stack:
            if self.cancel_event.is_set():
                return manifest, inventory, skipped
            if len(visited) >= 50000:
                raise ValueError("The scan exceeded its folder safety limit. No files were moved.")
            root, source_root = stack.pop()
            root = os.path.normpath(root)
            if root in visited or "Ableton Folder Info" in root:
                continue
            visited.add(root)
            depth_limit = 64 if serum_presets.user_relative_path(root) is not None else 6
            if len(Path(os.path.relpath(root, source_root)).parts) > depth_limit:
                skipped.append({"source": root, "reason": "depth_limit"})
                continue
            try:
                with os.scandir(root) as entries:
                    for entry in entries:
                        if ableton_tags.is_metadata_stub(entry.name):
                            continue
                        if entry.is_symlink():
                            skipped.append({"source": entry.path, "reason": "linked_content"})
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            ignored = [
                                ignore for ignore in IGNORED_DIRECTORIES
                                if ignore.strip()
                                and ignore.casefold() in entry.path.casefold()
                            ]
                            preserve_loop_fallback = (
                                ignored
                                and all(
                                    ignore.casefold() == "no key info"
                                    for ignore in ignored
                                )
                                and is_generated_loop_directory(source_root, entry.path)
                            )
                            if ignored and not preserve_loop_fallback:
                                skipped.append({"source": entry.path, "reason": "skip_folder"})
                            else:
                                stack.append((entry.path, source_root))
                        elif entry.is_file():
                            info = entry.stat(follow_symlinks=False)
                            inventory.append({
                                "source": entry.path, "size": info.st_size,
                                "modified_ns": info.st_mtime_ns,
                            })
                            if entry.name == "library_config.json" or entry.name.endswith((".py", ".pyw")):
                                skipped.append({"source": entry.path, "reason": "application_file"})
                            elif not self._accepts_file(entry.name):
                                skipped.append({"source": entry.path, "reason": "file_type_excluded"})
                            else:
                                manifest.append((root, entry.name))
                                if len(manifest) % 1000 == 0:
                                    self.window.after(0, lambda count=len(manifest): self.update_status(
                                        f"Scanning the Library… {count:,} files found"
                                    ))
            except OSError as error:
                raise OSError(f"Could not scan {root}; no files were moved: {error}") from error
        return (
            sorted(manifest, key=lambda item: (
                os.path.normcase(os.path.join(*item)).casefold(), os.path.join(*item),
            )),
            sorted(inventory, key=lambda item: item["source"]),
            sorted(skipped, key=lambda item: (item["source"], item["reason"])),
        )

    def _validate_planned_inputs(self, record):
        source, destination = record["source"], record["destination_path"]
        _validate_destination(self.dest, destination)
        try:
            source_identity = (
                _file_identity(source)
                if "sha256" in record["source_identity"]
                else _file_stat_identity(source)
            )
        except (OSError, ValueError) as error:
            raise ValueError(f"Source changed during planning; no files were moved: {source}") from error
        if not _identity_matches(source_identity, record["source_identity"]):
            raise ValueError(f"Source changed during planning; no files were moved: {source}")
        if record["action"] == "duplicate" and not record["provider"]:
            if not os.path.isfile(destination) or _file_identity(destination) != record["destination_identity"]:
                raise ValueError(f"Duplicate destination changed during planning: {destination}")
        elif record["action"] != "in_place" and os.path.lexists(destination):
            raise FileExistsError(f"Planned destination is now occupied: {destination}")

    def _check_audio_type(self, source):
        import sample_types
        import sound_match

        key = os.path.normcase(os.path.abspath(source))
        if key in self.audio_type_checks:
            return self.audio_type_checks[key]
        manual = tag_evidence.interpret_manual_tags(self.manual_live_assignments.get(key, ()))
        if sample_types.explicit_type(manual.assignments) or not manual.one_shot_eligible:
            self.audio_type_checks[key] = None
            return None
        _check_unlinked_path(Path(source))
        before = _file_stat_identity(source)
        if self._audio_type_cache is None:
            self._audio_type_cache = sound_match._connect()
        cached = False
        try:
            cached, finding = sample_types.read_cached_analysis(
                self._audio_type_cache, source, (before["size"], before["modified_ns"]),
            )
            if not cached:
                finding = sample_types.analyze(source, cancel=self.cancel_event.is_set)
        except sound_match.Cancelled:
            self.cancel_event.set()
            return None
        except (OSError, ValueError, RuntimeError) as error:
            finding = {"error": str(error)}
            self.increment_stat_safe("Audio type checks unavailable")
            self.window.after(0, lambda source=source, error=str(error): self.update_status(
                f"Could not check audio type for {source}: {error}. "
                "Using explicit tags and existing type clues; uncertain categories stay in place."
            ))
        if _file_stat_identity(source) != before:
            raise ValueError(f"Sound changed during audio type checking; no files were moved: {source}")
        if not cached and (finding is None or "error" not in finding):
            sample_types.save_cached_analysis(
                self._audio_type_cache, source, (before["size"], before["modified_ns"]), finding,
            )
        self.increment_stat_safe("Audio types checked")
        if finding is None:
            self.increment_stat_safe("Audio types uncertain")
        self.audio_type_checks[key] = finding
        return finding

    def _metadata_state(self):
        folders = set()
        def scan_error(error):
            if _needs_windows_extended_path(error):
                raise _WindowsExtendedPathRequired(error.filename) from error
            raise OSError(f"Could not inspect source metadata; no files were moved: {error}") from error
        for source_root in self.source_roots:
            source = Path(source_root).absolute()
            folders.update((source, *source.parents))
            if source.is_dir():
                for root, directories, files in os.walk(source, followlinks=False, onerror=scan_error):
                    if len(Path(root).relative_to(source).parts) >= 6:
                        directories[:] = [name for name in directories if name == "Ableton Folder Info"]
                    directories[:] = [
                        name for name in directories if not os.path.islink(os.path.join(root, name))
                        and (name == "Ableton Folder Info" or not any(
                            ignored.casefold() in os.path.join(root, name).casefold()
                            for ignored in IGNORED_DIRECTORIES if ignored.strip()
                        ))
                    ]
                    if "Ableton Folder Info" in Path(root).parts:
                        folders.add(Path(root).parent)
        sidecars = self._folder_metadata_state(folders)
        profile = None
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "rb") as handle:
                profile = hashlib.sha256(handle.read()).hexdigest()
        indexed_tags, reviewed_placements, classifications = _read_routing_index()
        return {
            "sidecars": sidecars, "profile_sha256": profile,
            "indexed_tags_sha256": hashlib.sha256(
                json.dumps(indexed_tags, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "reviewed_placements_sha256": hashlib.sha256(
                json.dumps(reviewed_placements, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "classifications_sha256": hashlib.sha256(
                json.dumps(classifications, sort_keys=True).encode("utf-8")
            ).hexdigest(),
        }

    def _plan_audio_category(self, source, source_root, manual, one_shot, is_loop, tags,
                             executor=None):
        import audio_categories
        import sound_match

        key = os.path.normcase(os.path.abspath(source))
        name = os.path.basename(source)
        normalized = _name_words(name)
        context = (normalized, name.lower(), os.path.dirname(source).lower())
        if not manual.one_shot_eligible:
            self.skipped_records.append({"source": source, "reason": "protected_audio_role"})
            return None
        if len(manual.alternatives) > 1:
            self._hold_for_tags(source, manual, "type", os.path.dirname(source), in_place=True)
            return None
        loop = not one_shot and (
            is_loop or name_says_loop(name)
            or (name_says_loop(os.path.dirname(source))
                and not _ONE_SHOT_NAME_RE.search(normalized))
            or any("loop" in tag.casefold() for tag in tags)
        )
        if not one_shot and not is_loop and name_is_demo(name):
            return os.path.join(self.dest, *DEMO_FOLDER), DEMO_STAT, "demo_track_name", 0.80
        override = next((
            folder for pattern, folder, metadata in iter_audio_overrides()
            if any(re.search(pattern, text) for text in context)
            and not any(re.search(exclusion, text)
                        for exclusion in metadata.get("exclude", []) for text in context)
        ), None)
        reason = "audio_category"
        label = None
        target = None
        if override is not None:
            reason = "filename_override"
            target = os.path.join(self.dest, *tag_evidence.one_shot_folder(override))
            if loop:
                plain = re.split(r"[/\\]", override)[-1]
                if plain in LOOP_ROLE_CATEGORIES[:-1]:
                    label = plain
                elif plain in tag_evidence.TYPE_TO_FOLDER.values():
                    label = audio_categories.ONE_SHOT_TO_LOOP.get(plain, "Melodic & Harmonic")
                elif not os.path.normcase(target).startswith(
                    os.path.normcase(os.path.join(self.dest, "Samples", "Loops", ""))
                ):
                    self.skipped_records.append({
                        "source": source, "reason": "audio_override_type_conflict",
                        "detail": "This override would put a loop in a one-shot folder. Edit the override first.",
                    })
                    self.increment_stat_safe("Audio categories need review")
                    return None
        elif manual.sound_type:
            label = tag_evidence.TYPE_TO_FOLDER[manual.sound_type]
            if loop:
                label = audio_categories.ONE_SHOT_TO_LOOP.get(label, "Melodic & Harmonic")
            reason = "manual_live_category"
        elif loop:
            try:
                parts = os.path.relpath(source, source_root).split(os.sep)
            except ValueError:
                parts = []
            if (len(parts) > 3 and [part.casefold() for part in parts[:2]] == ["samples", "loops"]
                    and parts[2] in LOOP_ROLE_CATEGORIES[:-1]):
                label, reason = parts[2], "existing_loop_layout"
            else:
                learned = {
                    role for token, role in LOOP_ROLE_HINTS.items()
                    if _hint_phrase(token) in _padded_words(" ".join(context))
                }
                if len(learned) == 1:
                    label, reason = learned.pop(), "loop_role_override"
        if loop and "role" not in LOOP_LAYOUT and target is None and label is None:
            return (
                os.path.join(self.dest, "Samples", "Loops",
                             *loop_subfolders(normalized, name.lower())),
                "Loops Separated by BPM & Key", "loop_layout", 0.80,
            )
        if target is None and label is None:
            if self.total_files:
                update = JobProgress(
                    self.job_operation, "Identifying sound categories",
                    min(self.processed_files, self.total_files), self.total_files,
                    latest=name,
                )
                self.window.after(0, lambda status=update: self.update_status(status))
            try:
                if self.category_planner is None:
                    self.category_planner = audio_categories.CategoryPlanner(
                        self.dest, cancel=self.cancel_event.is_set,
                    )
                kind = sound_match.LOOP if loop else sound_match.ONE_SHOT
                if executor is None:
                    finding = self.category_planner.classify(source, kind)
                else:
                    job = self.category_planner.start_classification(source, kind, executor)
                    finding = yield job
            except sound_match.Cancelled:
                self.cancel_event.set()
                return None
            self.audio_category_checks[key] = finding
            label = finding["label"]
            if label is None:
                issue = finding.get("issue")
                if not issue and not _same_filesystem_path(source_root, self.dest):
                    subfolders = os.path.relpath(
                        _extended_windows_path(os.path.dirname(source)),
                        _extended_windows_path(source_root),
                    ).split(os.sep)
                    if subfolders == ["."]:
                        subfolders = []
                    self.window.after(0, lambda source=source: self.update_status(
                        f"Importing into Samples / Needs review: {source}. "
                        "No sound category was assigned; source subfolders are preserved."
                    ))
                    return (
                        os.path.join(self.dest, "Samples", REVIEW_FOLDER, *subfolders),
                        "Samples imported to Needs review", "audio_category_uncertain", 0.0,
                    )
                relative = (
                    os.path.relpath(
                        _extended_windows_path(source), _extended_windows_path(self.dest),
                    ).split(os.sep)
                    if _same_filesystem_path(source_root, self.dest) else []
                )
                if (len(relative) >= 4
                        and [part.casefold() for part in relative[:3]]
                        == ["samples", "one-shots", "other one-shots"]):
                    if issue:
                        self.increment_stat_safe("Audio category checks unavailable")
                    self.window.after(0, lambda source=source, issue=issue: self.update_status(
                        f"Using Needs review instead of Other One-Shots: {source}. "
                        "Only the folder name changes; no sound category was assigned. "
                        + (issue or "The audio did not clearly match one category.")
                    ))
                    return (
                        os.path.join(self.dest, "Samples", "One-Shots", REVIEW_FOLDER, *relative[3:-1]),
                        "Samples moved to Needs review", "review_folder_name", 1.0,
                    )
                self.skipped_records.append({
                    "source": source,
                    "reason": "audio_category_unavailable" if issue else "audio_category_uncertain",
                    "detail": issue or "No clear category match. Listen and tag the sound, or add an override.",
                    "audio_category_check": copy.deepcopy(finding),
                })
                self.increment_stat_safe("Audio categories need review")
                if issue:
                    self.increment_stat_safe("Audio category checks unavailable")
                self.window.after(0, lambda source=source, issue=issue: self.update_status(
                    f"Left in place for category review: {source}. "
                    + (issue or "The audio did not clearly match one category.")
                ))
                return None
        if loop and label:
            target = os.path.join(
                self.dest, "Samples", "Loops",
                *loop_subfolders(normalized, name.lower(), role=label),
            )
        elif target is None:
            target = os.path.join(self.dest, *tag_evidence.one_shot_folder(label))
        if loop and override is not None and manual.sound_type:
            manual_folder = tag_evidence.TYPE_TO_FOLDER[manual.sound_type]
            expected = audio_categories.ONE_SHOT_TO_LOOP.get(manual_folder, "Melodic & Harmonic")
            if label != expected:
                self._hold_for_tags(source, manual, "type", target)
                return None
        return (
            target,
            "Loops Separated by BPM & Key" if loop else "One-Shots Grouped by Drum Type",
            reason,
            self.audio_category_checks.get(key, {}).get("similarity", 1.0),
        )

    @staticmethod
    def _folder_metadata_state(folders):
        sidecars = {}
        for folder in sorted(folders):
            metadata = folder / "Ableton Folder Info"
            _check_unlinked_path(metadata)
            if not metadata.exists():
                continue
            for path in sorted(metadata.iterdir()):
                if path.suffix.lower() != ".xmp" or ableton_tags.is_metadata_stub(path.name):
                    continue
                _check_unlinked_path(path)
                sidecars[str(path)] = _file_identity(path)
        return sidecars

    def _make_reviewed_plan(self, routing_state, metadata_state):
        plan = {
            "version": 1, "kind": "ordinary",
            "source_root": os.path.abspath(self.src), "destination_root": os.path.abspath(self.dest),
            "copy_mode": bool(self.copy_mode), "audio_only": self.audio_only,
            "supported_only": self.supported_only, "smart_learning": self.smart_learning_enabled,
            "settings": routing_state, "metadata": metadata_state,
            "destination_metadata": copy.deepcopy(self._destination_metadata),
            "inventory": sorted(self._scan_inventory, key=lambda item: item["source"]),
            "records": copy.deepcopy(self.operation_plan),
            "skipped": sorted(self.skipped_records, key=lambda item: (item["source"], item["reason"])),
            "learning_evidence": sorted(self.raw_unmatched_tokens),
            "audio_type_checks": copy.deepcopy(self.audio_type_checks),
            "audio_category_checks": copy.deepcopy(self.audio_category_checks),
            "audio_category_references": (
                copy.deepcopy(self.category_planner.state()) if self.category_planner is not None else None
            ),
            "total_files": self.total_files,
            "integration_limits": [
                "Copying or moving files does not change Live, Serum or XO preferences.",
                "Review copied presets in their plugin to verify sample/resource dependencies.",
            ],
        }
        if len(self.source_roots) > 1:
            plan["additional_source_roots"] = [
                os.path.abspath(root) for root in self.source_roots[1:]
            ]
        return plan

    def validate_approved_plan(self, plan):
        if not isinstance(plan, dict) or plan.get("version") != 1:
            raise ValueError("Unsupported approved plan. Generate a new preview.")
        if self.reviewed_plan is None or json.dumps(plan, sort_keys=True) != json.dumps(
            self.reviewed_plan, sort_keys=True,
        ):
            raise ValueError(
                "The approved plan is stale: inputs, metadata, settings or destinations changed. "
                "No files were transferred. Preview again."
            )

    def export_plan(self, path):
        if self.reviewed_plan is None or self.operation_errors or self.cancel_event.is_set():
            raise ValueError("Only complete, successful previews can be exported.")
        output = _resolved_route_path(os.path.abspath(os.fspath(path)))
        for root in (*self.source_roots, self.dest):
            base = _resolved_route_path(os.path.abspath(root))
            if (os.path.splitdrive(base)[0].casefold() == os.path.splitdrive(output)[0].casefold()
                    and os.path.commonpath((base, output)) == base):
                raise ValueError("Export the plan outside the source and destination libraries.")
        with open(output, "x", encoding="utf-8") as handle:
            try:
                json.dump(self.reviewed_plan, handle, indent=2, ensure_ascii=True, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            except (OSError, ValueError, TypeError):
                handle.close()
                os.unlink(output)
                raise

    def _validate_audio_only_mode(self):
        if not self.audio_only:
            return
        source = os.path.normcase(os.path.abspath(self.src))
        destination = os.path.normcase(os.path.abspath(self.dest))
        if (os.path.splitdrive(source)[0] == os.path.splitdrive(destination)[0]
                and os.path.commonpath((source, destination)) in (source, destination)):
            raise ValueError("Audio-only import requires separate, non-overlapping source and destination folders.")
        if serum_presets.is_resource_root(self.src):
            raise ValueError(
                "Complete Serum resource imports require the normal copy-only resource workflow. "
                "Turn off Audio samples only."
            )

    def get_metadata_drum_target(self, filename, metadata=None):
        """Cross-references file data maps against internal metadata arrays."""
        fn_lower = filename.lower()
        metadata = self.harvested_metadata if metadata is None else metadata
        if fn_lower in metadata:
            tags = metadata[fn_lower]
            tag_priority_map = [
                ('kick', 'Kicks'), ('snare', 'Snares'), ('hat', 'Hi-Hats'), 
                ('clap', 'Claps'), ('tom', 'Toms'), ('perc', 'Percussion'), 
                ('shaker', 'Percussion/Shakers'), ('vocal', 'Vocals & Chants'),
                ('vox', 'Vocals & Chants'), ('sub', '808 Sub Bass'), ('808', '808 Sub Bass'),
                ('bass', 'Synth Bass One-Shots'), ('pluck', 'Melodic & Synth One-Shots'),
                ('lead', 'Melodic & Synth One-Shots'), ('pad', 'Melodic & Synth One-Shots'),
                ('ambient', 'Cinematic & Ambience'), ('drone', 'Cinematic & Ambience'),
                ('texture', 'Cinematic & Ambience'), ('glitch', 'Glitches & Micro-Percussion'),
                ('fx', 'Sound FX'), ('effect', 'Sound FX')
            ]
            for target_key, folder_name in tag_priority_map:
                if any(target_key in t for t in tags): 
                    return folder_name, target_key
        return None, None

    def _source_root_for(self, source):
        source = os.path.normcase(os.path.abspath(source))
        for root in self.source_roots:
            base = os.path.normcase(os.path.abspath(root))
            try:
                if os.path.commonpath((base, source)) == base:
                    return root
            except ValueError:
                continue
        raise ValueError(f"File is outside the import source folders: {source}")

    def log_move(self, source, destination, **details):
        """Appends one move to the run's undo log as soon as it happens, so a crash still leaves a usable log."""
        with self.lock:
            if self.move_log_path is None:
                self.move_log_path = _new_move_log_path()
            if not details:
                details["destination_identity"] = _file_identity(destination)
            details.setdefault("job_kind", "organize" if self.src == self.dest else "import")
            if "source_root" not in details:
                details["source_root"] = self._source_root_for(source)
            details.setdefault("destination_root", self.dest)
            return _append_move_record(self.move_log_path, source, destination, **details)

    def retain_duplicate_for_undo(self, source, destination, tags):
        live_metadata = ableton_tags.read_sample_metadata([source, destination])
        ableton_tags.validate_duplicate_hidden_tags(
            live_metadata[os.path.normcase(os.path.abspath(source))]["hidden_tags"],
            live_metadata[os.path.normcase(os.path.abspath(destination))]["hidden_tags"],
        )
        os.makedirs(_move_log_dir(), exist_ok=True)
        descriptor, recovery = tempfile.mkstemp(prefix="duplicate-", suffix=".audio", dir=_move_log_dir())
        os.close(descriptor)
        try:
            shutil.copy2(source, recovery)
            source_tags = live_metadata[
                os.path.normcase(os.path.abspath(source))
            ]["tags"]
            destination_tags = live_metadata[
                os.path.normcase(os.path.abspath(destination))
            ]["tags"]
            source_collections = live_metadata[
                os.path.normcase(os.path.abspath(source))
            ]["collection_ids"]
            destination_collections = live_metadata[
                os.path.normcase(os.path.abspath(destination))
            ]["collection_ids"]
            source_index = _snapshot_indexed_asset(source)
            destination_index = _snapshot_indexed_asset(destination)
            expected_personal = {}
            for snapshot in (source_index, destination_index):
                if snapshot is not None:
                    for tag, enabled, tag_source in snapshot["stored_tags"]:
                        if tag_source == "personal":
                            expected_personal[tag] = enabled
            return self.log_move(
                source, destination, operation="duplicate", recovery=recovery,
                destination_identity=_file_identity(source),
                source_live_tags=source_tags, destination_live_tags=destination_tags,
                merged_live_tags=sorted(set(source_tags + destination_tags)),
                source_live_collections=source_collections,
                destination_live_collections=destination_collections,
                merged_live_collections=sorted(
                    set(source_collections + destination_collections)
                ),
                expected_destination_live_collections=sorted(
                    set(source_collections + destination_collections)
                ),
                source_index=source_index, destination_index=destination_index,
                expected_destination_personal=expected_personal,
            )
        except (OSError, ValueError, sqlite3.Error):
            os.remove(recovery)
            raise

    def increment_stat_safe(self, key):
        """Thread-safe counter increments for runtime statistics logging."""
        with self.lock:
            if key in self.stats: 
                self.stats[key] += 1

    def record_operation_error(self, source, destination, operation, error):
        """Retain an actionable per-file failure for the completion report."""
        with self.lock:
            self.operation_errors.append({
                "source": os.path.normpath(source) if source else "",
                "destination": os.path.normpath(destination) if destination else "",
                "operation": operation,
                "error_type": type(error).__name__,
                "error": str(error) or "Unknown file operation error"
            })

    def _plan_manifest(self, manifest, operation_name):
        # Prepare independent audio checks ahead, but reserve destinations in manifest order.
        workers = max(1, min(4, (os.cpu_count() or 2) // 4))
        pending = deque()
        iterator = iter(enumerate(manifest, 1))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="category") as executor:
            try:
                while pending or not self.cancel_event.is_set():
                    while len(pending) < workers and not self.cancel_event.is_set():
                        item = next(iterator, None)
                        if item is None:
                            break
                        index, (root, filename) = item
                        steps = self._process_single_file_steps(root, filename, executor)
                        try:
                            job = next(steps)
                        except StopIteration:
                            steps, job = None, None
                        pending.append((index, steps, job))
                    if not pending or self.cancel_event.is_set():
                        break
                    index, steps, job = pending.popleft()
                    if steps is not None:
                        if job is not None:
                            try:
                                finding = self.category_planner.finish_classification(job)
                            except Exception as error:
                                try:
                                    next_step = steps.throw(error)
                                except StopIteration:
                                    steps = None
                            else:
                                try:
                                    next_step = steps.send(finding)
                                except StopIteration:
                                    steps = None
                            if steps is not None and next_step is not None:
                                raise RuntimeError("Unexpected category planning step")
                        if steps is not None:
                            try:
                                next(steps)
                            except StopIteration:
                                pass
                            else:
                                raise RuntimeError("Unexpected destination planning step")
                    if index % 250 == 0 or index == self.total_files:
                        update = JobProgress(
                            operation_name, "Planning", min(self.processed_files, self.total_files),
                            self.total_files,
                        )
                        self.window.after(0, lambda status=update: self.update_status(status))
            finally:
                for _index, steps, _job in pending:
                    if steps is not None:
                        steps.close()

    def process_single_file(self, root, f):
        for _step in self._process_single_file_steps(root, f):
            raise RuntimeError("Unexpected single-file planning step")

    def _process_single_file_steps(self, root, f, executor=None):
        """Plan one file, or plan and execute it for single-file callers."""
        global BPM_RANGES, DRUM_KEYWORDS, SYNTH_EXTS, NATIVE_EXTS
        succeeded = False
        abandoned = False
        try:
            if self.cancel_event.is_set():
                return
            succeeded = True
            self._validate_audio_only_mode()
            f = str(f)
            f_lower = f.lower()
            root_lower = str(root).lower()
            
            # Extract the actual extension string from the tuple split
            ext_tuple = os.path.splitext(f_lower)
            ext = ext_tuple[1].strip() if len(ext_tuple) > 1 else ""
            if not self._accepts_file(f):
                self.increment_stat_safe("Non-audio Files Excluded")
                self.skipped_records.append({"source": os.path.join(root, f), "reason": "file_type_excluded"})
                return
            
            s_path = os.path.normpath(os.path.join(root, f))
            source_root = self._source_root_for(s_path)
            harvested_metadata = self._harvested_by_root.get(source_root, self.harvested_metadata)
            source_key = (
                _resolved_route_path(s_path)
                if s_path.startswith("\\\\?\\")
                else s_path
            )
            sort_user_preset = (
                serum_presets.user_relative_path(s_path) is not None
                and ext in serum_presets.PRESET_EXTENSIONS and ext in SYNTH_EXTS
                and serum_presets.is_user_folder(SYNTH_EXTS[ext])
            )
            if serum_presets.is_resource_path(root) and not sort_user_preset:
                self.skipped_records.append({"source": s_path, "reason": "serum_resource_preserved"})
                return
            repeated_destination, _repeated = _repeated_folder_destination(source_root, s_path)
            if (repeated_destination is not None and not self.copy_mode
                    and _same_filesystem_path(source_root, self.dest)):
                with self._plan_lock:
                    key = self._destination_key(repeated_destination)
                    if (os.path.lexists(repeated_destination) or key in self._reserved_destinations
                            or key in self._planned_directories):
                        self.skipped_records.append({
                            "source": s_path, "destination": repeated_destination,
                            "reason": "repeated_folder_collision",
                        })
                        self.increment_stat_safe("Repeated folder collisions")
                        return
                    target_dir = os.path.dirname(repeated_destination)
                    record = self._reserve_destination(s_path, target_dir, f)
                classification_key = os.path.normcase(os.path.abspath(source_key))
                reason, confidence = self.indexed_classifications_by_path.get(
                    classification_key, ("repeated_folder_repair", 1.0),
                )
                indexed_tags = self.indexed_tags_by_path.get(source_key, [])
                record.update({
                    "source": s_path, "filename": f, "destination": target_dir,
                    "reason": reason, "confidence": confidence, "tags": list(indexed_tags),
                    "stat_key": "Repeated folder files moved",
                    "repeated_folder_repair": True, "tag_suggestion": None,
                })
                self.operation_plan.append(record)
                if self.preview_only:
                    self.preview_records.append(record)
                if not self.preview_only and not self._planning_only:
                    self._execute_record(record)
                return
            target_dir = None
            stat_key = "Errors/Skipped Files"
            classification_reason = "unclassified"
            classification_confidence = 0.25
            if self.indexed_tags_cache_loaded:
                indexed_tags = self.indexed_tags_by_path.get(source_key, [])
            else:
                try:
                    indexed_tags = (
                        _read_routing_tags().get(source_key, [])
                        if self.preview_only else get_asset_tags(source_key)
                    )
                except sqlite3.Error:
                    indexed_tags = []
            tags = [
                tag for tag in list(harvested_metadata.get(f_lower, [])) + indexed_tags
                if not tag.startswith(("category:", "name:"))
            ]
            
            f_normalized = re.sub(r'[_#\-]', ' ', f_lower)
            manual = tag_evidence.interpret_manual_tags(
                self.manual_live_assignments.get(os.path.normcase(os.path.abspath(s_path)), ())
            )
            explicit_one_shot = any(
                tag.casefold() == "type|one shot" for tag in manual.assignments
            )
            if ext in AUDIO_EXTS and explicit_one_shot and manual.is_loop:
                succeeded = False
                self._hold_for_tags(s_path, manual, "one_shot", root, in_place=True)
                return
            audio_type = self._check_audio_type(s_path) if ext in AUDIO_EXTS else None
            if self.cancel_event.is_set():
                return
            audio_kind = audio_type.get("kind") if audio_type else None
            one_shot = explicit_one_shot or audio_kind == "One Shot"
            is_loop = manual.is_loop or audio_kind == "Loop"
            
            try:
                normalized_root = os.path.relpath(s_path, source_root)
            except ValueError:
                normalized_root = ""
            path_segments = [seg.lower() for seg in normalized_root.split(os.sep) if seg.strip()]

            # 🌟 INFINITE LOOP INCEPTION BLOCKER: 
            # If the source folder structure is already recursively looping, escape immediately!
            if path_segments.count("samples") > 1 or path_segments.count("loops") > 1 or path_segments.count("midi") > 1 or path_segments.count("percussion") > 1:
                return

            # 🌟 PARENT-FOLDER SAFETY GUARD:
            # If the file is ALREADY sitting inside one of your top-level organized system blocks,
            # DO NOT parse its folder name for keywords. This completely stops Percussion\Percussion loops.
            is_already_sorted = False
            relayout_loop = False
            if path_segments:
                top_level_folder = path_segments[0]
                if top_level_folder in ["percussion", "midi", "serum presets", "live instrument racks", "max for live devices"]:
                    is_already_sorted = True
                elif top_level_folder == "samples" and len(path_segments) > 1 and path_segments[1] == DEMO_FOLDER[1].casefold():
                    is_already_sorted = True
                elif top_level_folder == "samples" and len(path_segments) > 1 and path_segments[1] in ["one-shots", "loops"]:
                    # The catch-all folder is re-checked so new and existing rules can still claim its files.
                    is_catch_all = (len(path_segments) > 2 and path_segments[1] == "one-shots"
                                    and path_segments[2] in ONE_SHOT_REVIEW_FOLDERS)
                    reviewed = self.reviewed_placements_by_path.get(
                        os.path.normcase(os.path.abspath(source_key))
                    )
                    reviewed_one_shot = False
                    if reviewed is not None and path_segments[1] == "one-shots":
                        current = os.stat(s_path)
                        reviewed_one_shot = reviewed == (
                            current.st_size, current.st_mtime,
                            _resolved_route_path(os.path.abspath(root)),
                        )
                    # Re-check old loop-like names, but never undo an unchanged approved placement.
                    misfiled_loop = (path_segments[1] == "one-shots" and ext in AUDIO_EXTS
                                     and (is_loop or (not reviewed_one_shot and not one_shot
                                     and (name_says_loop(f) or
                                          (len(path_segments) == 4 and name_is_demo(f))))
                                     ))
                    is_already_sorted = not (is_catch_all or misfiled_loop)
                    if path_segments[1] == "loops" and one_shot:
                        is_already_sorted = False
                    # Loops in folders this app created follow the current loop layout; custom folders are left alone.
                    relayout_loop = (path_segments[1] == "loops" and ext in AUDIO_EXTS
                                     and not one_shot
                                     and is_generated_loop_folder(path_segments[2:-1]))

            recover_serum_preset = (
                bool(path_segments) and path_segments[0] == "live instrument racks"
                and ext == ".serumpreset" and ext in SYNTH_EXTS and ext not in NATIVE_EXTS
            )
            migrate_loose_serum_preset = (
                len(path_segments) == 2 and path_segments[0] == "serum presets"
                and ext in serum_presets.PRESET_EXTENSIONS and ext in SYNTH_EXTS
                and ext not in NATIVE_EXTS and serum_presets.is_user_folder(SYNTH_EXTS[ext])
            )
            # Racks file by the type stored inside them unless the user chose their own rack folder.
            rack_parts = None
            rack_use = None
            if ext == ".adg" and NATIVE_EXTS.get(ext, "").casefold() == live_racks.DEFAULT_FOLDER.casefold():
                rack_kind = live_racks.rack_kind(s_path)
                rack_parts = live_racks.KIND_FOLDERS.get(rack_kind)
                if rack_parts:
                    rack_use, _why = live_racks.rack_use(
                        rack_kind, f,
                        self.rack_live_assignments.get(os.path.normcase(os.path.abspath(s_path)), ()),
                    )
            in_place = _same_filesystem_path(source_root, self.dest)
            if rack_parts and in_place and path_segments[:3] == [part.lower() for part in rack_parts]:
                if not (rack_use and len(path_segments) == 4):
                    # Already in the right Live folder; keep any subfolders the user made there.
                    self.skipped_records.append({"source": s_path, "reason": "already_organized"})
                    return
            relayout_rack = rack_parts is not None and path_segments[:1] == ["live instrument racks"]
            if (is_already_sorted and not relayout_loop and not recover_serum_preset
                    and not migrate_loose_serum_preset and not relayout_rack):
                if in_place and ext in AUDIO_EXTS and path_segments[:2] == ["samples", "one-shots"]:
                    # Already filed one-shots never move here, but a contradicting Live tag is worth a look.
                    manual = tag_evidence.interpret_manual_tags(
                        self.manual_live_assignments.get(os.path.normcase(os.path.abspath(s_path)), ())
                    )
                    kind = tag_evidence.tag_disagreement(
                        manual, tag_evidence.planned_sound_types(root, self.dest), False)
                    if kind:
                        succeeded = False
                        self._hold_for_tags(s_path, manual, kind, root, in_place=True)
                return
            if ext in AUDIO_EXTS:
                succeeded = False
                route = yield from self._plan_audio_category(
                    s_path, source_root, manual, one_shot, is_loop, tags, executor,
                )
                if route is None:
                    return
                target_dir, stat_key, classification_reason, classification_confidence = route
                succeeded = True
            synth_target = ""
            if ext in SYNTH_EXTS:
                synth_target = serum_presets.destination(
                    f, SYNTH_EXTS[ext], source=s_path,
                    source_root=None if _same_filesystem_path(source_root, self.dest) else source_root,
                )

            if (not target_dir and ext in AUDIO_EXTS and not one_shot and not is_loop
                    and (relayout_loop or not is_already_sorted) and name_is_demo(f)):
                # A pack's demo song is a whole track; keep it out of the loop and one-shot folders.
                classification_reason = "demo_track_name"
                classification_confidence = 0.80
                target_dir = os.path.join(self.dest, *DEMO_FOLDER)
                stat_key = DEMO_STAT
            elif not target_dir and relayout_loop:
                classification_reason = "loop_name_or_metadata"
                classification_confidence = 0.80
                target_dir = os.path.join(
                    self.dest, "Samples", "Loops",
                    *loop_subfolders(
                        f_normalized, f_lower, role=loop_role_folder(s_path, source_root, tags)))
                stat_key = "Loops Separated by BPM & Key"
            elif not target_dir and ext in AUDIO_EXTS and not is_already_sorted and not one_shot and (
                is_loop or name_says_loop(f)
                or (path_segments[:2] != ["samples", "one-shots"]
                    and name_says_loop(*path_segments[:-1])
                    and not _ONE_SHOT_NAME_RE.search(_name_words(f)))
            ):
                # A loop name or loop folder outranks the one-shot sound rules.
                classification_reason = "loop_name_or_metadata"
                classification_confidence = 0.80
                target_dir = os.path.join(
                    self.dest, "Samples", "Loops",
                    *loop_subfolders(
                        f_normalized, f_lower, role=loop_role_folder(s_path, source_root, tags)))
                stat_key = "Loops Separated by BPM & Key"

            # 1. KEYWORD GRID OVERRIDE PATTERN SCAN
            grid_matched_folder = None
            if not is_already_sorted and not target_dir:
                for pattern, folder, metadata in iter_active_drum_rules():
                    excluded = any(
                        re.search(exclusion, f_normalized) or
                        re.search(exclusion, f_lower) or
                        re.search(exclusion, root_lower)
                        for exclusion in metadata.get("exclude", [])
                    )
                    if not excluded and (re.search(pattern, f_normalized) or
                                         re.search(pattern, f_lower) or
                                         re.search(pattern, root_lower)):
                        grid_matched_folder = folder
                        break
                    
            if grid_matched_folder:
                if ext in NATIVE_EXTS:
                    target_dir = os.path.join(self.dest, NATIVE_EXTS[ext])
                elif ext in SYNTH_EXTS:
                    target_dir = os.path.join(
                        self.dest, synth_target)
                elif ext in ('.mid', '.midi'):
                    target_dir = os.path.join(self.dest, "Midi")
                else:
                    target_dir = os.path.join(
                        self.dest, *tag_evidence.one_shot_folder(grid_matched_folder))

                if ext in NATIVE_EXTS or ext in SYNTH_EXTS or ext in ('.mid', '.midi'):
                    classification_reason = "file_extension"
                    classification_confidence = 0.90
                elif classification_reason == "unclassified":
                    classification_reason = "filename_rule"
                    classification_confidence = 0.95
                
                if ext in NATIVE_EXTS: stat_key = "Native Live Racks (.adg, .amxd, .alc, .adv)"
                elif ext in SYNTH_EXTS: stat_key = "Synth Presets & Wavetables (.fxp, .vital)"
                elif ext == '.mid' or ext == '.midi': stat_key = "Loops Separated by BPM & Key"
                else: stat_key = "One-Shots Grouped by Drum Type"

            # 2. ABLETON METADATA AUTO-TAG CHECK FALLBACK
            if not target_dir and ext in AUDIO_EXTS:
                meta_drum_folder, raw_tag = self.get_metadata_drum_target(f, harvested_metadata)
                if meta_drum_folder:
                    classification_reason = "ableton_metadata"
                    classification_confidence = 0.85
                    target_dir = os.path.join(
                        self.dest, *tag_evidence.one_shot_folder(meta_drum_folder))
                    stat_key = "One-Shots Grouped by Drum Type"
                    
                    try:
                        base_name_str = os.path.splitext(f_lower)[0]
                        base_clean = re.sub(r'[\d_\-]', ' ', base_name_str)
                        tokens = [t for t in base_clean.split() if len(t) >= 3]
                        if tokens:
                            with self.lock:
                                for token in tokens:
                                    self.raw_unmatched_tokens.append((token, meta_drum_folder))
                    except Exception:
                        pass

            # 3. CONTEXT-BASED GENERIC FALLBACK ROUTING
            if not target_dir:
                if ext in NATIVE_EXTS:
                    classification_reason = "file_extension"
                    classification_confidence = 0.90
                    target_dir = os.path.join(self.dest, NATIVE_EXTS.get(ext, "Live Instrument Racks"))
                    stat_key = "Native Live Racks (.adg, .amxd, .alc, .adv)"
                elif ext in SYNTH_EXTS:
                    classification_reason = "file_extension"
                    classification_confidence = 0.90
                    target_dir = os.path.join(
                        self.dest, synth_target)
                    stat_key = "Synth Presets & Wavetables (.fxp, .vital)"
                elif ext == '.mid' or ext == '.midi':
                    classification_reason = "file_extension"
                    classification_confidence = 0.90
                    target_dir = os.path.join(self.dest, "Midi")
                    stat_key = "Loops Separated by BPM & Key"
                elif ext in AUDIO_EXTS:
                    is_meta_loop = f_lower in harvested_metadata and any('loop' in t for t in harvested_metadata[f_lower])
                    has_bpm = re.search(r'\b\d{2,3}\s*(bpm|BPM)\b', f_normalized)
                    is_text_loop = any(k in f_normalized or k in root_lower for k in ['loop', 'fill', 'roll', 'groove']) or has_bpm
                    
                    if (not one_shot and (is_meta_loop or is_text_loop)
                            and not _ONE_SHOT_NAME_RE.search(_name_words(f))):
                        classification_reason = "loop_name_or_metadata"
                        classification_confidence = 0.80
                        target_dir = os.path.join(
                            self.dest, "Samples", "Loops",
                            *loop_subfolders(
                                f_normalized, f_lower, role=loop_role_folder(s_path, source_root, tags)))
                        stat_key = "Loops Separated by BPM & Key"
                    else:
                        type_folder = one_shot_type_folder(
                            f, *([] if path_segments[:2] == ["samples", "one-shots"] else path_segments[:-1]))
                        if type_folder:
                            classification_reason = "filename_type_words"
                            classification_confidence = 0.70
                            target_dir = os.path.join(self.dest, *type_folder)
                        else:
                            classification_reason = "audio_fallback"
                            classification_confidence = 0.35
                            target_dir = os.path.join(self.dest, "Samples", "One-Shots", REVIEW_FOLDER)
                        stat_key = "One-Shots Grouped by Drum Type"
                elif "presets" in root_lower or "instruments" in root_lower:
                    classification_reason = "parent_folder"
                    classification_confidence = 0.65
                    target_dir = os.path.join(self.dest, "Live Instrument Racks")
                    stat_key = "Native Live Racks (.adg, .amxd, .alc, .adv)"
                else:
                    self.skipped_records.append({"source": s_path, "reason": "unsupported_file_type"})
                    return

            if rack_parts:
                classification_reason = "rack_type"
                classification_confidence = 0.95
                target_dir = os.path.join(self.dest, *rack_parts, *([rack_use] if rack_use else []))
                stat_key = "Native Live Racks (.adg, .amxd, .alc, .adv)"

            target_dir = os.path.normpath(
                target_dir.replace("\\", os.sep).replace("/", os.sep)
            )
            manual = tag_evidence.interpret_manual_tags(
                self.manual_live_assignments.get(os.path.normcase(os.path.abspath(s_path)), ())
            )
            if ext in AUDIO_EXTS:
                kind = tag_evidence.tag_disagreement(
                    manual, tag_evidence.planned_sound_types(target_dir, self.dest),
                    stat_key == "Loops Separated by BPM & Key",
                )
                if kind:
                    # Your Live tags outrank a filename guess: leave the sound where it is for review.
                    succeeded = False
                    self._hold_for_tags(s_path, manual, kind, target_dir)
                    return
            if os.path.normpath(root) == target_dir and (
                not manual.assignments
            ):
                self.skipped_records.append({"source": s_path, "reason": "already_organized"})
                return
            tags = sorted(set(
                tags + derive_filename_tags(f) +
                [f"category:{os.path.basename(target_dir)}"]
            ))
            if executor is not None:
                yield None
            with self._plan_lock:
                record = self._reserve_destination(s_path, target_dir, f)
            record.update({
                "source": s_path, "filename": f, "destination": target_dir,
                "reason": classification_reason, "confidence": classification_confidence,
                "tags": tags, "stat_key": stat_key,
            })
            if audio_type is not None:
                record["audio_type_check"] = copy.deepcopy(audio_type)
            category_check = self.audio_category_checks.get(os.path.normcase(os.path.abspath(s_path)))
            if category_check is not None:
                record["audio_category_check"] = copy.deepcopy(category_check)
            self.operation_plan.append(record)
            if self.preview_only or self._planning_only:
                tag_suggestion = None
                if manual.assignments:
                    suggested = (
                        os.path.normpath(os.path.join(self.dest, *tag_evidence.suggested_folder(manual.sound_type)))
                        if manual.sound_type and not manual.is_loop and manual.one_shot_eligible and ext in AUDIO_EXTS else None
                    )
                    if ext not in AUDIO_EXTS:
                        status = "non-audio item; no audio one-shot destination suggested"
                    elif not manual.one_shot_eligible:
                        status = "manual kit, multisample or impulse-response role; no one-shot suggestion"
                    elif not manual.alternatives:
                        status = "manual role only; no sound type inferred"
                    elif not manual.sound_type:
                        status = "conflicting manual sound types: " + ", ".join(manual.alternatives)
                    elif manual.is_loop or stat_key == "Loops Separated by BPM & Key":
                        status = "loop routing retained; one-shot suggestion not applicable"
                        if manual.is_loop and stat_key != "Loops Separated by BPM & Key":
                            status = "manual loop assignment conflicts with one-shot plan; review required"
                        suggested = None
                    elif suggested == target_dir:
                        status = "supports existing classification"
                    elif classification_reason == "audio_fallback":
                        status = "suggested alternative to catch-all"
                    else:
                        status = "conflicts with existing classification; review required"
                    tag_suggestion = {
                        "source": "live_manual", "assignments": list(manual.assignments),
                        "sound_type": manual.sound_type, "destination": suggested, "status": status,
                    }
                record["tag_suggestion"] = tag_suggestion
                if self.preview_only:
                    self.preview_records.append(record)
                    if record["action"] == "duplicate":
                        self.increment_stat_safe("Skipped Duplicate Items")
                return

            self._execute_record(record)
        except GeneratorExit:
            abandoned = True
            raise
        except Exception as error:
            succeeded = False
            operation = (
                "planning" if self._planning_only else
                "preview" if self.preview_only else ("copy" if self.copy_mode else "move")
            )
            self.record_operation_error(
                locals().get("s_path", os.path.join(root, str(f))),
                locals().get("record", {}).get("destination_path", locals().get("target_dir", "")),
                operation,
                error
            )
            self.increment_stat_safe("Errors/Skipped Files")
        finally:
            if not self._planning_only and self.category_planner is not None:
                self.category_planner.close()
                self.category_planner = None
            if not self._planning_only and self._audio_type_cache is not None:
                self._audio_type_cache.close()
                self._audio_type_cache = None
            if not abandoned:
                with self.lock:
                    self.processed_files += 1
                    if self.preview_only and succeeded:
                        self.successful_files += 1

    def _hold_for_tags(self, source, manual, kind, planned_folder, *, in_place=False):
        self.skipped_records.append(tag_evidence.tag_hold_record(
            source, manual, kind, planned_folder, self.dest, in_place=in_place))
        self.increment_stat_safe(TAG_HOLD_STAT)

    @staticmethod
    def _destination_key(path):
        return os.path.abspath(path).casefold()

    @staticmethod
    def _routing_state():
        return json.dumps({
            "DRUM_KEYWORDS": DRUM_KEYWORDS, "RULE_METADATA": RULE_METADATA,
            "SYNTH_EXTS": SYNTH_EXTS, "NATIVE_EXTS": NATIVE_EXTS,
            "BPM_RANGES": BPM_RANGES, "LOOP_LAYOUT": LOOP_LAYOUT,
            "LOOP_ROLE_HINTS": LOOP_ROLE_HINTS,
            "IGNORED_DIRECTORIES": IGNORED_DIRECTORIES,
        })

    def _reserve_destination(self, source, target_dir, filename):
        if os.path.islink(source) or not os.path.isfile(source):
            raise ValueError(f"Source must be an existing, unlinked file: {source}")
        _validate_destination(
            self.dest, os.path.join(target_dir, filename),
        )
        directory = Path(os.path.abspath(target_dir))
        library = Path(os.path.abspath(self.dest))
        directory_keys = []
        while True:
            if os.path.lexists(directory) and not directory.is_dir():
                raise FileExistsError(f"A file blocks the planned destination folder: {directory}")
            directory_key = self._destination_key(directory)
            directory_keys.append(directory_key)
            reserved = self._reserved_destinations.get(directory_key)
            if reserved and reserved[1] is not None:
                raise FileExistsError(f"A planned file blocks the destination folder: {directory}")
            if directory == library:
                break
            directory = directory.parent
        folder = Path(target_dir).absolute()
        folders = {folder, *folder.parents} - self._destination_metadata_folders
        for metadata_folder in folders:
            _check_unlinked_path(metadata_folder / "Ableton Folder Info")
            ableton_tags.read_folder_tags(str(metadata_folder))
        self._destination_metadata.update(self._folder_metadata_state(folders))
        self._destination_metadata_folders.update(folders)
        source_identity = (
            _file_stat_identity(source) if self._planning_only else _file_identity(source)
        )
        source_content_identity = (
            source_identity if "sha256" in source_identity else None
        )
        self._planned_directories.update(directory_keys)
        counter = 0
        while True:
            if self.cancel_event.is_set():
                raise ValueError("Destination planning cancelled; no file was transferred.")
            name = _numbered_filename(filename, counter)
            destination = os.path.join(target_dir, name)
            if counter:
                _validate_destination(self.dest, destination)
            key = self._destination_key(destination)
            reserved = self._reserved_destinations.get(key)
            identity = None
            provider = None
            if reserved:
                destination, identity, provider = reserved
                if identity and "sha256" not in identity:
                    identity = _file_identity(provider or destination)
                    self._reserved_destinations[key] = (destination, identity, provider)
            elif key in self._planned_directories:
                pass
            elif os.path.lexists(destination):
                if os.path.isfile(destination):
                    identity = _file_identity(destination)
                self._reserved_destinations[key] = (destination, identity, None)
            else:
                self._reserved_destinations[key] = (destination, source_identity, source)
                return {
                    "destination_path": destination, "source_identity": source_identity,
                    "destination_identity": None, "provider": None,
                    "action": "copy" if self.copy_mode else "move",
                    "collision": "rename" if counter else "none",
                }
            if identity and "sha256" in identity:
                if source_content_identity is None:
                    source_content_identity = _file_identity(source)
                if (identity["size"], identity["sha256"]) == (
                    source_content_identity["size"], source_content_identity["sha256"]
                ):
                    if (provider is None and os.path.normcase(source) != os.path.normcase(destination)
                            and os.path.samefile(source, destination)):
                        raise ValueError(f"Source and destination refer to the same file: {destination}")
                    return {
                        "destination_path": destination, "source_identity": source_content_identity,
                        "destination_identity": identity, "provider": provider,
                        "action": "in_place" if os.path.normcase(source) == os.path.normcase(destination) else "duplicate",
                        "collision": "identical",
                    }
            counter += 1

    def _execute_group(self, records):
        for record in records:
            if self.cancel_event.is_set():
                return
            succeeded = False
            try:
                succeeded = self._execute_record(record) is not False
            except Exception as error:
                self.record_operation_error(
                    record["source"], record["destination_path"],
                    "copy" if self.copy_mode else "move", error,
                )
                self.increment_stat_safe("Errors/Skipped Files")
            finally:
                with self.lock:
                    if succeeded:
                        self.successful_files += 1
                    self.processed_files += 1
                    completed = self.processed_files
                    if completed % 25 == 0 or completed == self.total_files:
                        latest = os.path.basename(record["destination_path"])
                        operation_name = (
                            "Organization"
                            if os.path.normcase(self.src) == os.path.normcase(self.dest)
                            else "Import"
                        )
                        update = JobProgress(
                            operation_name,
                            "Organizing" if operation_name == "Organization" else "Importing",
                            completed,
                            self.total_files,
                            latest=latest,
                        )
                        self.window.after(
                            0, lambda status=update: self.update_status(status)
                        )

    def _execute_record(self, record):
        if self.cancel_event.is_set():
            return False
        if record["action"] == "in_place":
            return
        source, destination = record["source"], record["destination_path"]
        target_dir = os.path.dirname(destination)
        _validate_destination(self.dest, destination)
        duplicate = record["action"] == "duplicate"
        try:
            source_identity = (
                _file_identity(source)
                if "sha256" in record["source_identity"] or (not self.copy_mode and not duplicate)
                else _file_stat_identity(source)
            )
        except (OSError, ValueError) as error:
            raise ValueError(f"Source changed after planning; retry the operation: {source}") from error
        if not _identity_matches(source_identity, record["source_identity"]):
            raise ValueError(f"Source changed after planning; retry the operation: {source}")
        if duplicate:
            if record["provider"] and record["provider"] not in self._completed_plan_sources:
                raise ValueError(f"Planned duplicate depends on a file that was not transferred: {destination}")
            if not os.path.isfile(destination) or _file_identity(destination) != record["destination_identity"]:
                raise ValueError(f"Duplicate destination changed after planning: {destination}")
        elif os.path.lexists(destination):
            raise FileExistsError(f"Planned destination is now occupied; preview again: {destination}")
        os.makedirs(target_dir, exist_ok=True)
        _validate_destination(self.dest, destination)
        record_id = None
        if not self.copy_mode:
            if duplicate:
                record_id = self.retain_duplicate_for_undo(source, destination, record["tags"])
            else:
                record_id = self.log_move(source, destination, destination_identity=source_identity)
        application = _transfer_application(
            record["reason"], record["confidence"], record["tags"],
            log_path=self.move_log_path if record_id else None, record_id=record_id,
        )
        ableton_tags.transfer_sample(
            source, destination, copy=self.copy_mode, duplicate=duplicate,
            application=application,
            reconcile=self._transfer_reconciler or _reconcile_transfer_application,
        )
        self._completed_plan_sources.add(source)
        self.increment_stat_safe("Skipped Duplicate Items" if duplicate else record["stat_key"])

# sorter_engine.py - Piece 7: Low-Level Data Validation & XML Tag Harvesters
    def force_delete_empty_folders(self, target_path):
        """Class method wrapper hook that allows test runners to cleanly trigger 
        the structural folder scrub utility across targeted path strings.
        """
        return force_delete_empty_folders(target_path)


class SerumResourceImporter(ParallelLibrarySorter):
    """Copy resources unchanged while sorting User presets by type and pack."""

    def __init__(self, src_path, dest_path, window_el, update_status_callback, done_callback=None,
                 copy_mode=True, preview_only=False, *, approved_plan=None,
                 result_callback=None):
        super().__init__(
            src_path, dest_path, window_el, update_status_callback, done_callback,
            copy_mode=copy_mode, smart_learning_enabled=False, preview_only=preview_only,
            approved_plan=approved_plan, result_callback=result_callback,
        )
        self.job_operation = "Serum 2 resource import"
        self.stats.update({
            "Serum 2 Resource Files Copied": 0,
            "Serum 2 Resource Files Planned": 0,
            "Serum 2 Resource Folders Created": 0,
        })
        self._resource_bytes_copied = 0

    @staticmethod
    def _check_path(path):
        _check_unlinked_path(path)

    def _resource_plan(self):
        source = Path(os.path.abspath(self.src))
        target = Path(os.path.abspath(self.dest)) / "Serum 2 Presets"
        self._check_path(source)
        self._check_path(target)
        if not self.copy_mode:
            raise ValueError("Complete Serum 2 resource imports are copy-only; originals must be kept.")
        if not all((source / name).is_dir() for name in ("Presets", "Tables", "Samples")):
            raise ValueError(
                "Select the complete Serum 2 resource folder containing Presets, Tables and Samples, "
                "not an individual preset subfolder."
            )
        try:
            common = os.path.commonpath((str(source), str(target)))
        except ValueError:
            common = ""
        if os.path.normcase(common) in (os.path.normcase(str(source)), os.path.normcase(str(target))):
            raise ValueError("Serum source and destination must not overlap; no files were copied.")
        directories = [target]
        files = []
        planned_paths = set()
        stack = [source]
        while stack:
            if self.cancel_event.is_set():
                return [], []
            directory = stack.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    self._check_path(path)
                    destination = target / path.relative_to(source)
                    self._check_path(destination)
                    if entry.is_dir(follow_symlinks=False):
                        directories.append(destination)
                        stack.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        relative = path.relative_to(source)
                        if path.suffix.lower() == ".zip":
                            raise ValueError(
                                f"ZIP file found in the Serum resource folder: {path}. "
                                "Extract the pack and remove the ZIP from this folder before "
                                "importing the complete resource tree. No files were copied."
                            )
                        if (tuple(part.casefold() for part in relative.parts[:2]) == ("presets", "user")
                                and path.suffix.lower() in serum_presets.PRESET_EXTENSIONS):
                            destination = Path(os.path.abspath(self.dest)) / serum_presets.destination(
                                path.name, serum_presets.USER_FOLDER,
                                source=str(path), source_root=str(source / "Presets" / "User"),
                            ) / path.name
                            self._check_path(destination)
                            if destination.parent not in directories:
                                directories.append(destination.parent)
                        key = self._destination_key(str(destination))
                        if key in planned_paths:
                            raise FileExistsError(f"Multiple Serum resources map to the same destination: {destination}")
                        planned_paths.add(key)
                        identity = _file_identity(path)
                        duplicate = False
                        if destination.exists():
                            if not destination.is_file():
                                raise FileExistsError(f"A resource file conflicts with a folder: {destination}")
                            existing = _file_identity(destination)
                            duplicate = (identity["size"], identity["sha256"]) == (
                                existing["size"], existing["sha256"])
                            if not duplicate:
                                raise FileExistsError(
                                    f"Different resource file already exists: {destination}. "
                                    "Nothing was copied; choose a clean destination or resolve the conflict."
                                )
                        files.append((path, destination, identity, duplicate))
                    else:
                        raise ValueError(f"Unsupported resource entry: {path}")
        for directory in directories:
            self._check_path(directory)
            for parent in (directory, *directory.parents):
                if self._destination_key(str(parent)) in planned_paths:
                    raise NotADirectoryError(f"A planned resource folder conflicts with a preset file: {parent}")
                if parent.exists() and not parent.is_dir():
                    raise NotADirectoryError(f"A resource folder conflicts with a file: {parent}")
        return directories, files

    def _copy_resource(self, source, destination, identity):
        self._check_path(source)
        self._check_path(destination)
        if _file_identity(source) != identity:
            raise ValueError(f"Source changed after preview; not copied: {source}")
        with destination.open("xb") as output:
            try:
                with source.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output)
                output.flush()
                os.fsync(output.fileno())
                if _file_identity(source) != identity:
                    raise ValueError(f"Source changed during copy: {source}")
                copied = _file_identity(destination)
                if (copied["size"], copied["sha256"]) != (identity["size"], identity["sha256"]):
                    raise ValueError(f"Copied resource failed verification: {destination}")
            except (OSError, ValueError):
                output.close()
                destination.unlink()
                raise
        shutil.copystat(source, destination)

    def start_parallel_sort(self, *, job_lease=None):
        lease = self._claim_job("Serum resource preview" if self.preview_only else "Serum resource import", job_lease)
        if lease is None:
            return
        started = time.perf_counter()
        def pipeline():
            current_source = self.src
            current_destination = os.path.join(self.dest, "Serum 2 Presets")
            try:
                planning_started = time.perf_counter()
                self.window.after(0, lambda: self.update_status(
                    "Checking complete Serum 2 resource tree and destination conflicts…"
                ))
                directories, files = self._resource_plan()
                if self.cancel_event.is_set():
                    return
                self.phase_seconds["planning_seconds"] = time.perf_counter() - planning_started
                validation_started = time.perf_counter()
                if (directories, files) != self._resource_plan():
                    raise ValueError("Serum resource inputs changed during planning; no files were copied.")
                if self.cancel_event.is_set():
                    return
                self.total_files = len(files)
                self.reviewed_plan = {
                    "version": 1, "kind": "serum_resources",
                    "source_root": os.path.abspath(self.src), "destination_root": os.path.abspath(self.dest),
                    "copy_mode": bool(self.copy_mode),
                    "directories": [str(path) for path in directories],
                    "records": [{
                        "source": str(source), "destination_path": str(destination),
                        "source_identity": identity, "action": "duplicate" if duplicate else "copy",
                        "destination_identity": _file_identity(destination) if duplicate else None,
                    } for source, destination, identity, duplicate in files],
                    "settings": self._routing_state(), "skipped": [],
                    "integration_steps": [
                        "Select the copied Serum 2 Presets root as the plugin resource location.",
                        "Rescan Folders on Disk in Serum's preset browser after external changes.",
                        "Open a representative preset and verify its dependencies in Serum.",
                        "Original resources are retained; plugin preferences are not changed automatically.",
                    ],
                }
                if self.approved_plan is not None:
                    self.validate_approved_plan(self.approved_plan)
                self.phase_seconds["approval_validation_seconds"] = time.perf_counter() - validation_started
                transfer_started = time.perf_counter()
                if self.preview_only:
                    for source, destination, _identity, duplicate in files:
                        if self.cancel_event.is_set():
                            break
                        self.preview_records.append({
                            "source": str(source), "filename": str(source.relative_to(Path(os.path.abspath(self.src)))),
                            "destination": str(destination.parent),
                            "destination_path": str(destination),
                            "action": "duplicate" if duplicate else "copy",
                            "collision": "identical" if duplicate else "none",
                            "reason": "serum_resource_duplicate" if duplicate else "serum_resource_copy",
                            "confidence": 1.0, "tags": [],
                        })
                        key = "Skipped Duplicate Items" if duplicate else "Serum 2 Resource Files Planned"
                        self.increment_stat_safe(key)
                        self.processed_files += 1
                        self.successful_files += 1
                        if (
                            self.processed_files % 100 == 0
                            or self.processed_files == self.total_files
                        ):
                            update = JobProgress(
                                "Import", "Planning", self.processed_files, self.total_files,
                            )
                            self.window.after(
                                0, lambda status=update: self.update_status(status)
                            )
                elif not self.cancel_event.is_set():
                    for directory in directories:
                        if self.cancel_event.is_set():
                            break
                        self._check_path(directory)
                        if not directory.exists():
                            directory.mkdir(parents=True, exist_ok=True)
                            self.increment_stat_safe("Serum 2 Resource Folders Created")
                    for source, destination, identity, duplicate in files:
                        if self.cancel_event.is_set():
                            break
                        current_source = str(source)
                        current_destination = str(destination)
                        if duplicate:
                            self._check_path(source)
                            self._check_path(destination)
                            current = _file_identity(destination)
                            if (_file_identity(source) != identity
                                    or (current["size"], current["sha256"]) != (
                                        identity["size"], identity["sha256"])):
                                raise ValueError(f"Duplicate changed during import: {destination}")
                            self.increment_stat_safe("Skipped Duplicate Items")
                        else:
                            self._copy_resource(source, destination, identity)
                            self._resource_bytes_copied += identity["size"]
                            self.increment_stat_safe("Serum 2 Resource Files Copied")
                        self.processed_files += 1
                        self.successful_files += 1
                        if (
                            self.processed_files % 100 == 0
                            or self.processed_files == self.total_files
                        ):
                            count = self.processed_files
                            update = JobProgress(
                                "Import", "Importing Serum 2 files", count, self.total_files,
                            )
                            self.window.after(
                                0, lambda status=update: self.update_status(status)
                            )
                if not self.preview_only:
                    self.phase_seconds["transfer_seconds"] = time.perf_counter() - transfer_started
                message = (
                    "Serum 2 import cancelled; completed copies were kept, originals were not changed."
                    if self.cancel_event.is_set() else
                    "Serum 2 resource preview complete; no files changed."
                    if self.preview_only else
                    "Serum 2 resource import complete; User presets sorted by type and pack, other resource paths preserved."
                )
                self.window.after(0, lambda: self.update_status(message))
            except (OSError, ValueError) as error:
                self.record_operation_error(current_source, current_destination,
                                            "Serum 2 resource import", error)
                self.increment_stat_safe("Errors/Skipped Files")
                self.window.after(0, lambda error=error: self.update_status(
                    f"Serum 2 import stopped: {error}"
                ))
            finally:
                unexpected = sys.exc_info()[1]
                if unexpected is not None:
                    self.record_operation_error(
                        current_source, current_destination, "Serum 2 resource import",
                        f"Unexpected worker failure: {unexpected}",
                    )
                    self.increment_stat_safe("Errors/Skipped Files")
                try:
                    self._record_performance(started, "serum_resource_import")
                finally:
                    unexpected = sys.exc_info()[1]
                    if unexpected is not None:
                        self.record_operation_error(
                            self.src, self.dest, "Serum and ZIP import",
                            f"Unexpected worker failure: {unexpected}",
                        )
                        self.increment_stat_safe("Errors/Skipped Files")
                    lease.release()
                    self._notify_completion()

        self._start_owned_thread(pipeline, lease, "serum-resource-import")


class _BorrowedLibraryLease:
    def __init__(self, lease):
        self._lease = lease

    @property
    def active(self):
        return self._lease.active

    def release(self):
        pass


# ---------------------------------------------------------------------------------
# Low-Level Disk IO System Utilities (Sitting cleanly outside class scope)
# ---------------------------------------------------------------------------------

def _file_identity(filepath, cancel_event=None):
    with open(filepath, "rb") as handle:
        before = os.fstat(handle.fileno())
        if cancel_event is None:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        else:
            hasher = hashlib.sha256()
            while True:
                _check_bloat_cancelled(cancel_event)
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
            digest = hasher.hexdigest()
        after = os.fstat(handle.fileno())
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError(f"File changed while checking identity: {filepath}")
    return {"size": after.st_size, "sha256": digest, "modified_ns": after.st_mtime_ns}


def _file_stat_identity(filepath):
    info = os.stat(filepath, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file: {filepath}")
    return {"size": info.st_size, "modified_ns": info.st_mtime_ns}


def _identity_matches(current, expected):
    return (
        current["size"] == expected["size"]
        and current["modified_ns"] == expected["modified_ns"]
        and ("sha256" not in expected or current.get("sha256") == expected["sha256"])
    )


_KEY_PATTERN = (r'(?<!\w)([a-gA-G][#b]?m(?:in)?|'
                r'[a-gA-G][#b]?(?:maj)?|\d{1,2}[a-dB-D])(?!\w)')
_FILENAME_KEY_RE = re.compile(
    r"(?<![a-z0-9#])([a-g][#b]?)\s?(minor|major|min|maj|m)?(?![a-z0-9#])"
)


def filename_key_identity(path):
    """Canonical key (e.g. 'AMIN') named in a filename; a bare note is not a key."""
    stem = os.path.splitext(os.path.basename(path or ""))[0].casefold()
    found = {
        tag_evidence.key_identity(root + (mode or ""))
        for root, mode in _FILENAME_KEY_RE.findall(re.sub(r"[_\-.()\[\]]+", " ", stem))
        if mode
    }
    return found.pop() if len(found) == 1 else None


def _key_filter_clause(value):
    """Exact musical-key filter over filenames and Live's separate Key root/mode tags."""
    identity = tag_evidence.key_identity(value)
    if not identity:
        return None
    root, mode = identity[:-3], identity[-3:]
    roots = [
        ableton_tags.CACHE_PREFIX.casefold() + "key|" + spelling
        for spelling, pitch in tag_evidence.PITCHES.items() if pitch == root
    ]
    mode_tag = ableton_tags.CACHE_PREFIX.casefold() + "key|" + ("minor" if mode == "MIN" else "major")
    root_clause, root_values = _visible_tag_exists(
        "LOWER({tag}) IN (" + ",".join("?" for _ in roots) + ")", roots)
    mode_clause, mode_values = _visible_tag_exists("LOWER({tag}) = ?", [mode_tag])
    return (
        f"(COALESCE(alm_filename_key(a.path), '') = ? OR ({root_clause} AND {mode_clause}))",
        [identity, *root_values, *mode_values],
    )
_KEY_FOLDER_RE = re.compile(r'[a-g][#b]?m(?:in)?|[a-g][#b]?(?:maj)?|\d{1,2}[a-d]')
_LOOP_SOUND_TYPE_CATEGORIES = {
    **{name: "Drums & Percussion" for name in (
        "Kicks", "Snares", "Claps", "Hi-Hats", "Cymbals", "Toms", "Percussion",
    )},
    "808 & Sub Bass": "Bass & Low End",
    "Bass": "Bass & Low End",
    **{name: "Vocals" for name in ("Vocals",)},
    **{name: "FX, Texture & Ambience" for name in (
        "FX & Transitions", "Ambience & Textures", "Nature", "Foley",
    )},
    **{name: "Melodic & Harmonic" for name in (
        "Leads", "Pads", "Plucks & Synths", "Keys & Piano", "Guitar & Bass Guitar",
        "Strings & Orchestral", "Brass & Winds", "Bells & Mallets",
    )},
}
_PERCUSSION_WORDS = (
    "conga", "congas", "bongo", "bongos", "tabla", "dholak", "djembe", "cajon", "tambourine",
    "tamb", "timbale", "timbales", "cowbell", "guiro", "cabasa", "caxixi", "woodblock",
    "clave", "claves", "mridangam", "darbuka", "talking drum",
)
_LOOP_USE_HINTS = {
    "Drums & Percussion": (
        "drum", "drums", "percussion", "perc", "percs", "kick", "kicks", "snare", "snares",
        "clap", "claps", "hihat", "hihats", "hi hat", "hi hats", "hat", "hats", "cymbal",
        "cymbals", "tom", "toms", "shaker", "shakers", "rimshot", "top loop", "tops", "fill",
        "fills", "breakbeat", "breakbeats", *_PERCUSSION_WORDS,
    ),
    "Bass & Low End": ("bass", "basses", "bassline", "basslines", "sub", "808", "808s", "reese"),
    "Melodic & Harmonic": (
        "melodic", "melody", "melodies", "chord", "chords", "arp", "arps", "arpeggio", "lead",
        "leads", "pad", "pads", "pluck", "plucks", "synth", "synths", "piano", "pianos", "keys",
        "rhodes", "organ", "epiano", "electric piano", "harpsichord", "guitar", "guitars",
        "banjo", "mandolin", "ukulele", "sitar", "oud", "koto", "strings", "string", "violin",
        "violins", "viola", "cello", "cellos", "harp", "orchestral", "orchestra", "brass",
        "horn", "horns", "trumpet", "trombone", "sax", "saxophone", "flute", "flutes",
        "clarinet", "oboe", "woodwinds", "duduk", "bansuri", "dizi", "caval", "fujara", "bawu",
        "shakuhachi", "tin whistle", "accordion", "bell", "bells", "mallet", "mallets",
        "marimba", "xylophone", "vibraphone", "glockenspiel", "celesta", "kalimba", "music box",
    ),
    "Vocals": (
        "vocal", "vocals", "vox", "chant", "chants", "choir", "speech", "voice", "voices",
        "acapella", "acappella", "adlib", "adlibs", "female", "male", "vocoder",
    ),
    "FX, Texture & Ambience": (
        "fx", "sfx", "riser", "risers", "impact", "impacts", "transition", "transitions",
        "ambience", "ambient", "atmosphere", "atmos", "texture", "textures", "drone", "drones",
        "soundscape", "foley", "field recording", "noise", "sweep", "sweeps", "whoosh",
        "downlifter", "uplifter",
    ),
    "Kits, Stems & Phrases": (
        "construction kit", "stem", "stems", "phrase", "phrases", "songstarter", "songstarters",
        "song starter", "song starters", "full mix", "fullmix",
    ),
}
# Kit and stem words describe how a loop was made, so a named instrument decides its role.
_GENERAL_LOOP_ROLE = "Kits, Stems & Phrases"
# Filename words that name a one-shot's sound type, checked only after your own rules and
# Live tags have had their say. Drum words are left to the sound rules you control.
_ONE_SHOT_TYPE_HINTS = {
    "Vocals": (
        "vocal", "vocals", "vox", "voice", "voices", "choir", "chant", "chants", "acapella",
        "acappella", "adlib", "adlibs", "female", "male", "vocoder",
    ),
    "FX & Transitions": (
        "fx", "sfx", "riser", "risers", "impact", "impacts", "sweep", "sweeps", "whoosh",
        "downlifter", "uplifter", "transition", "transitions",
    ),
    "Ambience & Textures": (
        "ambience", "ambient", "atmosphere", "atmos", "drone", "drones", "texture", "textures",
        "soundscape",
    ),
    "Keys & Piano": ("piano", "pianos", "keys", "rhodes", "organ", "epiano", "electric piano", "harpsichord"),
    "Guitar & Bass Guitar": ("guitar", "guitars", "banjo", "mandolin", "ukulele", "sitar", "oud", "koto"),
    "Strings & Orchestral": (
        "strings", "string", "violin", "violins", "viola", "cello", "cellos", "harp", "orchestral",
        "orchestra", "pizzicato",
    ),
    "Brass & Winds": (
        "brass", "horn", "horns", "trumpet", "trombone", "tuba", "sax", "saxophone", "flute",
        "flutes", "clarinet", "oboe", "woodwind", "woodwinds", "duduk", "bansuri", "dizi", "caval",
        "fujara", "bawu", "shakuhachi", "tin whistle",
    ),
    "Bells & Mallets": (
        "bell", "bells", "mallet", "mallets", "marimba", "xylophone", "vibraphone",
        "glockenspiel", "celesta", "kalimba", "chime", "chimes", "music box",
    ),
    "Plucks & Synths": (
        "synth", "synths", "pluck", "plucks", "lead", "leads", "pad", "pads", "chord", "chords",
        "stab", "stabs",
    ),
    "Bass": ("bass", "reese"),
    "Cymbals": ("crash", "crashes", "ride", "rides", "splash", "china", "cymbal", "cymbals"),
    "Percussion": _PERCUSSION_WORDS,
    "Foley": ("foley", "footstep", "footsteps"),
    "Nature": ("rain", "thunder", "bird", "birds", "ocean", "waves", "forest"),
}
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_JOINED_LOOP_RE = re.compile(r"(?<![a-z0-9])([a-z]{2,})(loops?)(?![a-z])")
_LOOP_NAME_RE = re.compile(
    r"(?<![a-z0-9])(?:\d{2,3} ?bpm|loops?|stems?|songstarters?|song starters?|full ?mix)(?![a-z])")
_LOOP_WORD_RE = re.compile(r"(?<![a-z0-9])loops?(?![a-z])")
_ONE_SHOT_NAME_RE = re.compile(r"(?<![a-z])(?:one ?shots?|single ?shots?)(?![a-z])")
_DEMO_TRACK_RE = re.compile(r"(?<![a-z])(?:demo (?:track|song)|(?:track|song) demo)(?![a-z])")
_DEMO_SUFFIX_RE = re.compile(r"(?<![a-z])demo$")


def name_is_demo(name):
    """Recognize explicitly named demo tracks, or MP3 pack demos ending in 'demo'."""
    words = _name_words(os.path.splitext(name or "")[0])
    if _LOOP_WORD_RE.search(words) or _ONE_SHOT_NAME_RE.search(words):
        return False
    return bool(_DEMO_TRACK_RE.search(words) or (
        os.path.splitext(name or "")[1].casefold() == ".mp3" and _DEMO_SUFFIX_RE.search(words)
    ))


def _name_words(text):
    """Lower-case words of a name, with camelCase and joined 'Drumloop' words split apart."""
    words = re.sub(r"[^a-z0-9]+", " ", _CAMEL_RE.sub(" ", text or "").casefold())
    return _JOINED_LOOP_RE.sub(r"\1 \2", words)


def name_says_loop(*names):
    """Recognize loop, stem, song-starter, full-mix or BPM names unless explicitly one-shots."""
    words = " ".join(_name_words(name) for name in names if name)
    return bool(_LOOP_NAME_RE.search(words)) and not _ONE_SHOT_NAME_RE.search(words)


def _compound_words(padded):
    """Read 'synth bass' and 'sub bass' as bass rather than two competing sound types."""
    for phrase in (" synth bass ", " bass synth ", " sub bass ", " bass guitar "):
        padded = padded.replace(phrase, " bass ")
    return padded.replace(" future bass ", " ")


def one_shot_type_folder(*names):
    """The one-shot folder parts named by common instrument words, or None unless exactly one type is named."""
    padded = _compound_words(" " + " ".join(_name_words(name) for name in names if name) + " ")
    if " bass drum " in padded or " bassdrum " in padded:
        return None
    found = {
        sound_type for sound_type, hints in _ONE_SHOT_TYPE_HINTS.items()
        if any(_hint_phrase(hint) in padded for hint in hints)
    }
    if len(found) != 1:
        return None
    return tag_evidence.suggested_folder(found.pop())


def _padded_words(text):
    return f" {_name_words(text).strip()} "


_hint_phrase = lru_cache(maxsize=4096)(_padded_words)


@lru_cache(maxsize=8192)
def _relative_parent(directory, library_root):
    return os.path.relpath(directory, library_root)


def _classify_loop_use(path, library_root, evidence, assignments, *, include_learned_hints=True,
                       include_folders=True):
    """Suggest one broad use category only when evidence agrees."""
    manual_roles = {
        _LOOP_SOUND_TYPE_CATEGORIES[sound_type]
        for sound_type in evidence.alternatives
        if sound_type in _LOOP_SOUND_TYPE_CATEGORIES
    }
    for assignment in assignments:
        parts = [part.casefold() for part in assignment.split("|")]
        if len(parts) > 1 and parts[0] == "type" and parts[1] == "construction kit":
            manual_roles.add("Kits, Stems & Phrases")
        if len(parts) > 1 and parts[0] == "drums" and parts[1] == "drum loop":
            manual_roles.add("Drums & Percussion")

    parent = _relative_parent(os.path.dirname(path), library_root) if include_folders else ""
    parts = parent.split(os.sep)
    if len(parts) >= 2 and parts[0].casefold() == "samples" and parts[1].casefold() == "loops":
        # The app's own role folders are a previous guess, not evidence about the loop.
        parent = os.sep.join(part for part in parts[2:] if part not in LOOP_ROLE_CATEGORIES)
    padded_context = _compound_words(_padded_words(f"{os.path.basename(path)} {parent}"))
    filename_roles = {
        category for category, hints in _LOOP_USE_HINTS.items()
        if any(_hint_phrase(hint) in padded_context for hint in hints)
    }
    if include_learned_hints:
        filename_roles.update(
            category for token, category in LOOP_ROLE_HINTS.items()
            if _hint_phrase(token) in padded_context
        )
    if len(manual_roles | filename_roles) > 1:
        manual_roles.discard(_GENERAL_LOOP_ROLE)
        filename_roles.discard(_GENERAL_LOOP_ROLE)
    if len(manual_roles) > 1:
        return "Needs review", "conflicting manual role tags"
    if len(filename_roles) > 1:
        return "Needs review", "conflicting filename or folder hints"
    if manual_roles and filename_roles and manual_roles != filename_roles:
        return "Needs review", "manual tags disagree with filename or folder hints"
    if manual_roles:
        return next(iter(manual_roles)), "manual Ableton tags"
    if filename_roles:
        return next(iter(filename_roles)), "filename or folder hints"
    return "Needs review", "no clear role/use hint"


def loop_role_folder(path, library_root, tags=()):
    evidence = tag_evidence.interpret_manual_tags(tags)
    return _classify_loop_use(path, library_root, evidence, tags)[0]


def loop_bpm_folder(f_normalized, f_lower):
    match = re.search(r'(?<!\w)(\d{2,3})\s*bpm(?!\w)', f_normalized)
    if not match:
        match = re.search(
            r"\b(?:loops?|fills?|rolls?|grooves?)\s+(\d{2,3})\b",
            f_normalized,
        )
    if not match:
        match = re.search(r'(?<!\w)(\d{2,3})(?!\w)', f_lower)
    if match:
        try:
            bpm = int(match.group(1))
        except ValueError:
            return "Unsorted Tempos"
        if 40 <= bpm <= 250:
            for low, high, folder_name in BPM_RANGES:
                if low <= bpm <= high:
                    return folder_name
    return "Unsorted Tempos"


def loop_key_folder(f_normalized):
    match = re.search(_KEY_PATTERN, f_normalized)
    return match.group(1).upper() if match else "No Key Info"


def loop_subfolders(f_normalized, f_lower, layout=None, role="Needs review"):
    """Folder names under Samples/Loops for one loop, following the chosen layout."""
    parts = []
    for level in (LOOP_LAYOUT if layout is None else layout):
        if level == "role":
            parts.append(role)
        elif level == "bpm":
            parts.append(loop_bpm_folder(f_normalized, f_lower))
        else:
            parts.append(loop_key_folder(f_normalized))
    return parts


def is_generated_loop_folder(segments):
    """True when every folder level is one this app creates (BPM range, key, or its fallback)."""
    labels = {label.lower() for _low, _high, label in BPM_RANGES} | {"unsorted tempos", "no key info"}
    labels.update(category.casefold() for category in LOOP_ROLE_CATEGORIES)
    return all(seg in labels or _KEY_FOLDER_RE.fullmatch(seg) for seg in segments)


def is_generated_loop_directory(library_root, directory):
    """True for a directory entirely inside the app-managed loop layout."""
    try:
        segments = Path(os.path.relpath(directory, library_root)).parts
    except ValueError:
        return False
    return (
        len(segments) >= 3
        and segments[0].casefold() == "samples"
        and segments[1].casefold() == "loops"
        and is_generated_loop_folder(segment.casefold() for segment in segments[2:])
    )


def recommend_loop_layout(library_root, should_cancel=None):
    """Recommend flat role folders, retaining filename coverage for existing callers."""
    if not os.path.isdir(library_root):
        raise OSError("The configured User Library is unavailable. Check its location before scanning.")
    totals = {"loops": 0}
    found = {level: 0 for level in LOOP_LEVELS}
    distinct = {level: set() for level in LOOP_LEVELS}
    role_taxonomy = {
        "total": 0, "categories": {category: 0 for category in LOOP_ROLE_CATEGORIES},
        "examples": [],
    }
    paths = []
    ignored_names = ignored_directory_names()
    for dirpath, dirnames, filenames in os.walk(library_root):
        if should_cancel and should_cancel():
            raise ValueError("Loop layout recommendation was cancelled.")
        dirnames[:] = [
            name for name in dirnames
            if name.casefold() not in ignored_names
            or (
                name.casefold() == "no key info"
                and is_generated_loop_directory(
                    library_root, os.path.join(dirpath, name)
                )
            )
        ]
        for filename in filenames:
            if ableton_tags.is_metadata_stub(filename):
                continue
            if os.path.splitext(filename)[1].lower() not in AUDIO_EXTS:
                continue
            paths.append(os.path.normpath(os.path.join(dirpath, filename)))
    manual = ableton_tags.read_sample_assignments(paths)
    for path in paths:
        if should_cancel and should_cancel():
            raise ValueError("Loop layout recommendation was cancelled.")
        filename = os.path.basename(path)
        if name_is_demo(filename):
            continue
        f_lower = filename.lower()
        f_normalized = re.sub(r'[_#\-]', ' ', f_lower)
        has_bpm = re.search(r'\b\d{2,3}\s*(bpm|BPM)\b', f_normalized)
        filename_loop = bool(
            has_bpm
            or re.search(r"\b(?:loops?|fills?|rolls?|grooves?)\b", f_normalized)
            or name_says_loop(filename)
        )
        folder_loop = any(
            segment.casefold() in {"loop", "loops"}
            for segment in _relative_parent(os.path.dirname(path), library_root).split(os.sep)
        )
        loop_hint = filename_loop or folder_loop
        assignments = manual.get(os.path.normcase(os.path.abspath(path)), ())
        evidence = tag_evidence.interpret_manual_tags(assignments)
        if loop_hint or evidence.is_loop:
            role, basis = _classify_loop_use(path, library_root, evidence, assignments)
            role_taxonomy["total"] += 1
            role_taxonomy["categories"][role] += 1
            if len(role_taxonomy["examples"]) < 12:
                role_taxonomy["examples"].append({"path": path, "role": role, "basis": basis})
        if not filename_loop:
            continue
        totals["loops"] += 1
        bpm = loop_bpm_folder(f_normalized, f_lower)
        if bpm != "Unsorted Tempos":
            found["bpm"] += 1
            distinct["bpm"].add(bpm)
        key = loop_key_folder(f_normalized)
        if key != "No Key Info":
            found["key"] += 1
            distinct["key"].add(key)
    loops = totals["loops"]
    stats = {level: {"coverage": (found[level] / loops if loops else 0.0),
                     "folders": len(distinct[level])} for level in LOOP_LEVELS}
    role_total = role_taxonomy["total"]
    classified_roles = role_total - role_taxonomy["categories"]["Needs review"]
    stats["role"] = {
        "coverage": classified_roles / role_total if role_total else 0.0,
        "folders": sum(bool(count) for count in role_taxonomy["categories"].values()),
    }
    return {
        "layout": ["role"], "loops": loops, "stats": stats, "role_taxonomy": role_taxonomy,
    }


def force_delete_empty_folders(root_dir):
    """Recursively sweeps and clears out dead paths from storage blocks."""
    count = 0
    for root, dirs, _ in os.walk(root_dir, topdown=False):
        if serum_presets.is_resource_path(root):
            continue
        for d in dirs:
            dir_path = os.path.join(root, d)
            if serum_presets.is_resource_path(dir_path):
                continue
            try:
                if os.name == "nt":
                    os.chmod(dir_path, stat.S_IWRITE)
                if not os.listdir(dir_path):
                    os.rmdir(dir_path)
                    count += 1
            except Exception: pass
    return count

def harvest_ableton_metadata(src_directory):
    """Parses xmp.cfg metadata blocks to extract native project tags."""
    metadata_map = {}
    for root, dirs, files in os.walk(src_directory):
        if os.path.basename(root) == "Ableton Folder Info":
            cfg_path = os.path.join(root, "xmp.cfg")
            if not os.path.exists(cfg_path): continue
            try:
                tree = ET.parse(cfg_path)
                xml_root = tree.getroot()
                for content_tag in xml_root.findall('.//ContentExtId'):
                    filename = content_tag.get('Name')
                    if not filename: continue
                    tags_list = []
                    for tag_entry in content_tag.findall('.//Tag'):
                        tag_id = tag_entry.get('Id')
                        if tag_id: tags_list.append(tag_id.split('/')[-1].lower())
                    if tags_list:
                        normalized_name = os.path.normpath(filename).lower()
                        existing_tags = metadata_map.setdefault(normalized_name, [])
                        metadata_map[normalized_name] = sorted(
                            set(existing_tags + tags_list)
                        )
                        basename_key = os.path.basename(normalized_name)
                        if basename_key != normalized_name:
                            existing_basename_tags = metadata_map.setdefault(basename_key, [])
                            metadata_map[basename_key] = sorted(
                                set(existing_basename_tags + tags_list)
                            )
            except Exception: pass
    return metadata_map
