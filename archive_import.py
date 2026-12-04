"""ZIP inspection and legacy staging helpers."""

import hashlib
import ntpath
import os
import re
import shutil
import stat
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath


MAX_ARCHIVE_ENTRIES = 100_000
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024 * 1024
SUPPORTED_ARCHIVE_EXTENSIONS = {
    ".wav", ".aif", ".aiff", ".aifc", ".flac", ".mp3", ".ogg", ".oga", ".m4a",
    ".aac", ".wma", ".opus", ".caf", ".au", ".snd", ".mid", ".midi",
    ".fxp", ".fxb", ".serumpreset", ".vital", ".adg", ".adv", ".alc", ".amxd",
}
MAX_ARCHIVE_WORKERS = 4


class ArchiveStageError(ValueError):
    def __init__(self, path, error):
        self.archive_path = path
        self.reason = str(error)
        super().__init__(f"{path}: {error}")


class UnsafeArchiveMember(ValueError):
    pass


def is_discoverable_zip(name):
    """Exclude recovery ZIPs created by older versions from folder imports."""
    return name.lower().endswith(".zip") and not re.search(
        r"\.alm-undo-[0-9a-f]{32}\.zip$", name, re.IGNORECASE,
    )


def _archive_identity(path):
    """Return a content and file identity, rejecting files changed during hashing."""
    if os.path.islink(path):
        raise ValueError(f"ZIP archive became a linked file: {path}")
    with open(path, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f"Expected a regular ZIP archive: {path}")
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
        after = os.fstat(handle.fileno())
    current = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(current.st_mode) or (
        before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev
    ) != (
        after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev
    ) or (after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev) != (
        current.st_size, current.st_mtime_ns, current.st_ino, current.st_dev
    ):
        raise ValueError(f"ZIP archive changed while checking identity: {path}")
    return {
        "size": after.st_size, "modified_ns": after.st_mtime_ns,
        "device": after.st_dev, "inode": after.st_ino, "sha256": digest,
    }


def _safe_member_path(name):
    if not isinstance(name, str) or "\x00" in name:
        raise UnsafeArchiveMember("ZIP contains an invalid member name.")
    normalized = name.replace("\\", "/")
    drive, _tail = ntpath.splitdrive(normalized)
    if drive or normalized.startswith("/"):
        raise UnsafeArchiveMember(f"ZIP member uses an absolute path: {name}")
    parts = tuple(part for part in PurePosixPath(normalized).parts if part not in ("", "."))
    if not parts or any(part == ".." for part in parts):
        raise UnsafeArchiveMember(f"ZIP member escapes the staging folder: {name}")
    return parts


def _is_empty_root_marker(info):
    mode = (info.external_attr >> 16) & 0o170000
    return (
        info.orig_filename == "/" and info.filename == "/"
        and info.is_dir() and info.file_size == 0
        and not stat.S_ISLNK(mode)
    )


def inspect_archive(path):
    """Validates one archive and returns a bounded content summary."""
    path = os.path.normpath(os.path.abspath(os.fspath(path)))
    if not os.path.isfile(path) or os.path.islink(path):
        raise FileNotFoundError(path)
    identity = _archive_identity(path)
    files = []
    seen = set()
    total_bytes = 0
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise ValueError(f"ZIP contains too many entries: {path}")
        for info in infos:
            if _is_empty_root_marker(info):
                continue
            try:
                parts = _safe_member_path(info.filename)
            except UnsafeArchiveMember as error:
                raise UnsafeArchiveMember(f"{path}: {error}") from error
            key = tuple(part.casefold() for part in parts)
            if key in seen:
                raise ValueError(f"ZIP contains duplicate paths: {info.filename}")
            seen.add(key)
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise ValueError(f"ZIP contains an unsupported symlink: {info.filename}")
            if info.is_dir() or info.filename.endswith(("/", "\\")):
                continue
            if info.file_size < 0:
                raise ValueError(f"ZIP contains an invalid file size: {info.filename}")
            total_bytes += info.file_size
            if total_bytes > MAX_ARCHIVE_BYTES:
                raise ValueError(f"ZIP is too large to stage safely: {path}")
            files.append({
                "name": "/".join(parts),
                "size": info.file_size,
                "supported": Path(parts[-1]).suffix.lower() in SUPPORTED_ARCHIVE_EXTENSIONS,
            })
    if _archive_identity(path) != identity:
        raise ValueError(f"ZIP archive changed while being inspected: {path}")
    return {
        "path": path,
        "identity": identity,
        "entries": len(files),
        "bytes": total_bytes,
        "supported": sum(1 for item in files if item["supported"]),
        "files": files,
    }


def _extract_archive(path, destination, summary=None):
    summary = summary or inspect_archive(path)
    identity = summary["identity"]
    if _archive_identity(path) != identity:
        raise ValueError(f"ZIP archive changed before extraction: {path}")
    os.makedirs(destination, exist_ok=True)
    root = os.path.realpath(destination)
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if _is_empty_root_marker(info):
                continue
            parts = _safe_member_path(info.filename)
            if info.is_dir() or info.filename.endswith(("/", "\\")):
                continue
            target = os.path.join(destination, *parts)
            resolved = os.path.realpath(target)
            if os.path.normcase(os.path.commonpath((root, resolved))) != os.path.normcase(root):
                raise UnsafeArchiveMember(f"ZIP member escapes the staging folder: {info.filename}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            written = 0
            with archive.open(info) as source, open(target, "xb") as output:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > info.file_size:
                        raise ValueError(f"ZIP member changed while extracting: {info.filename}")
                    output.write(chunk)
            if written != info.file_size:
                raise ValueError(f"ZIP member was truncated while extracting: {info.filename}")
    if _archive_identity(path) != identity:
        raise ValueError(f"ZIP archive changed during extraction: {path}")
    return summary


def stage_zip_files(paths, *, staging_root=None):
    """Validates and extracts multiple ZIPs into one disposable source tree."""
    paths = tuple(os.path.normpath(os.path.abspath(os.fspath(path))) for path in paths)
    if not paths:
        raise ValueError("No ZIP archives were selected.")

    def inspect_one(path):
        try:
            return inspect_archive(path)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, EOFError) as error:
            raise ArchiveStageError(path, error) from error

    def extract_one(item):
        path, root, summary = item
        try:
            return _extract_archive(path, root, summary)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, EOFError) as error:
            raise ArchiveStageError(path, error) from error

    workers = min(MAX_ARCHIVE_WORKERS, len(paths))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="zip-inspect") as executor:
        summaries = list(executor.map(inspect_one, paths))
    total_entries = sum(item["entries"] for item in summaries)
    total_bytes = sum(item["bytes"] for item in summaries)
    if total_entries > MAX_ARCHIVE_ENTRIES or total_bytes > MAX_ARCHIVE_BYTES:
        raise ValueError("The selected ZIP set exceeds the safe staging limits.")
    if staging_root is not None:
        staging_root = os.path.abspath(os.fspath(staging_root))
        for part in (Path(staging_root), *Path(staging_root).parents):
            junction = (
                os.name == "nt" and os.path.lexists(part)
                and part.lstat().st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
            )
            if part.is_symlink() or junction:
                raise ValueError(f"ZIP staging folder cannot contain linked paths: {part}")
    if staging_root is None:
        stage = tempfile.mkdtemp(prefix="alm-zip-import-")
    else:
        os.makedirs(staging_root, exist_ok=True)
        if os.path.islink(staging_root):
            raise ValueError(f"ZIP staging folder cannot be a linked path: {staging_root}")
        stage = tempfile.mkdtemp(prefix="alm-zip-import-", dir=staging_root)
    try:
        used_names = set()
        destinations = []
        archive_roots = {}
        summaries_by_path = {item["path"]: item for item in summaries}
        for path in paths:
            stem = Path(path).stem
            if os.name == "nt":
                stem = stem.rstrip(" .")
            stem = stem or "archive"
            name = stem
            suffix = 2
            while name.casefold() in used_names:
                name = f"{stem}-{suffix}"
                suffix += 1
            used_names.add(name.casefold())
            root = os.path.join(stage, name)
            archive_roots[path] = root
            destinations.append((path, root, summaries_by_path[path]))
        with ThreadPoolExecutor(
            max_workers=min(MAX_ARCHIVE_WORKERS, len(destinations)),
            thread_name_prefix="zip-extract",
        ) as executor:
            list(executor.map(extract_one, destinations))
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return {
        "stage": stage,
        "durable": staging_root is not None,
        "archives": summaries,
        "archive_roots": archive_roots,
        "entries": total_entries,
        "bytes": total_bytes,
        "supported": sum(item["supported"] for item in summaries),
    }


def stage_zip_folder(folder):
    """Stages top-level ZIP archives from a user-selected folder."""
    folder = os.path.normpath(os.path.abspath(os.fspath(folder)))
    if not os.path.isdir(folder):
        raise NotADirectoryError(folder)
    paths = sorted(
        os.path.join(folder, name)
        for name in os.listdir(folder)
        if is_discoverable_zip(name)
        and os.path.isfile(os.path.join(folder, name))
        and not os.path.islink(os.path.join(folder, name))
    )
    return stage_zip_files(paths)
