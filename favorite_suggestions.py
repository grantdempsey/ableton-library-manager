"""Local, review-first suggestions and guarded undo for Live Favorites."""

import hashlib
import json
import os
import sqlite3
import ableton_tags
import learned_words
import serum_presets
import sorter_engine
import sound_match
from job_progress import JobProgress


SOUNDS_LIKE_FAVORITES = "Sounds like your Favorites"
WORDS_FROM_FAVORITES = "Words from your Favorites"
GROUPS = (SOUNDS_LIKE_FAVORITES, WORDS_FROM_FAVORITES)
LIVE_TYPE_PREFIX = "Live type: "


def add_live_types(items, cancel=None):
    """Add a "Live type: X" group to items whose Live tags name one sound type; tags never decide a mark."""
    types = sorter_engine.live_sound_types([item["path"] for item in items], cancel=cancel)
    for item in items:
        sound_type = types.get(item["path"])
        if sound_type:
            item["groups"] = tuple(dict.fromkeys((*item.get("groups", ()), LIVE_TYPE_PREFIX + sound_type)))
    return types
_TAG_BATCH = 128


class ScanCancelled(Exception):
    pass


class BatchIncompleteError(RuntimeError):
    pass


class BatchConflictError(ValueError):
    pass


def _favorite_paths(root):
    paths = sorter_engine.list_indexed_assets(
        library_root=root, favorites_only=True, limit=-1, paths_only=True,
    )
    return [path for path in paths if not serum_presets.is_review_protected(path)]


def _indexed_audio(root):
    paths = sorter_engine.list_indexed_assets(library_root=root, limit=-1, paths_only=True)
    return [
        path for path in paths
        if os.path.splitext(path)[1].lower() in sorter_engine.AUDIO_EXTS
        and not serum_presets.is_review_protected(path)
    ]


def learn_words(library_root, cancel_event=None):
    """Filename words common in Live Favorites and rare elsewhere; nothing is chosen for the user."""
    root = os.path.abspath(library_root)
    if not os.path.isdir(root):
        raise ValueError("Choose an existing library first.")
    favorites = _favorite_paths(root)
    audio = _indexed_audio(root)
    cancel = None if cancel_event is None else cancel_event.is_set
    words = learned_words.suggest(favorites, audio, cancel=cancel)
    if cancel is not None and cancel():
        raise ScanCancelled()
    return {"favorite_count": len(favorites), "words": words}


def suggest(library_root, cancel_event=None, *, words=(), include_sound_matches=True,
            progress_callback=None):
    """Return sounds like a Favorite, plus optional chosen filename words; a match is not a quality judgment."""
    root = os.path.abspath(library_root)
    if not os.path.isdir(root):
        raise ValueError("Choose an existing library first.")
    words = tuple(dict.fromkeys(learned_words.normalize(word) for word in words if learned_words.normalize(word)))
    if cancel_event is not None and cancel_event.is_set():
        raise ScanCancelled()
    audio = _indexed_audio(root)
    if cancel_event is not None and cancel_event.is_set():
        raise ScanCancelled()
    results = []
    if words:
        favorite_keys = {os.path.normcase(os.path.abspath(path)) for path in _favorite_paths(root)}
        total = len(audio)
        if progress_callback is not None and total:
            progress_callback(JobProgress("Favorites", "Checking file names", 0, total))
        for index, path in enumerate(audio, 1):
            if index % _TAG_BATCH == 0:
                if cancel_event is not None and cancel_event.is_set():
                    raise ScanCancelled()
                if progress_callback is not None:
                    progress_callback(JobProgress("Favorites", "Checking file names", index, total))
            found = learned_words.matching(path, words)
            if not found or os.path.normcase(os.path.abspath(path)) in favorite_keys:
                continue
            relative = os.path.relpath(path, root)
            results.append({
                "path": path, "filename": os.path.basename(path),
                "folder": os.path.dirname(relative) or "User Library",
                "groups": (WORDS_FROM_FAVORITES,),
                "reason": "Name has " + ", ".join(found),
            })
        if progress_callback is not None and total:
            progress_callback(JobProgress("Favorites", "Checking file names", total, total))
    if cancel_event is not None and cancel_event.is_set():
        raise ScanCancelled()
    if include_sound_matches:
        _add_sounds_like_favorites(root, audio, results, cancel_event, progress_callback)
    try:
        add_live_types(results, cancel=None if cancel_event is None else cancel_event.is_set)
    except InterruptedError as error:
        raise ScanCancelled() from error
    return results


def _add_sounds_like_favorites(root, audio, results, cancel_event, progress_callback):
    """Add fingerprinted one-shots that sound like a Live Favorite; listening is advice only."""
    if not sound_match.fingerprints_exist():
        return
    favorites = _favorite_paths(root)
    if not favorites:
        return
    if progress_callback is not None:
        progress_callback(JobProgress("Favorites", "Comparing fingerprints with your Favorites", 0, 1))
    try:
        alike = sound_match.alike_many(
            favorites, root, threshold=sound_match.FAVORITE_ALIKE_THRESHOLD,
            cancel=None if cancel_event is None else cancel_event.is_set,
        )
    except sound_match.Cancelled as error:
        raise ScanCancelled() from error
    favorite_keys = {os.path.normcase(os.path.abspath(path)) for path in favorites}
    indexed = {os.path.normcase(os.path.abspath(path)): path for path in audio}
    listed = {os.path.normcase(os.path.abspath(item["path"])): item for item in results}
    for match, (seed, similarity) in sorted(alike.items(), key=lambda item: -item[1][1]):
        key = os.path.normcase(os.path.abspath(match))
        if key in favorite_keys or key not in indexed:
            continue
        reason = f"sounds like {os.path.basename(seed)} ({similarity:.0%})"
        item = listed.get(key)
        if item is not None:
            item["groups"] = tuple(dict.fromkeys((*item["groups"], SOUNDS_LIKE_FAVORITES)))
            item["reason"] = f"{item['reason']}, {reason}"
            continue
        path = indexed[key]
        relative = os.path.relpath(path, root)
        item = {
            "path": path, "filename": os.path.basename(path),
            "folder": os.path.dirname(relative) or "User Library",
            "groups": (SOUNDS_LIKE_FAVORITES,), "reason": reason[0].upper() + reason[1:],
        }
        listed[key] = item
        results.append(item)
    if progress_callback is not None:
        progress_callback(JobProgress("Favorites", "Comparing fingerprints with your Favorites", 1, 1))


def _connection():
    connection = sorter_engine._asset_index_connection()
    connection.execute(
        "CREATE TABLE IF NOT EXISTS favorite_suggestion_batches ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, root TEXT NOT NULL, "
        "state TEXT NOT NULL, data TEXT NOT NULL)"
    )
    connection.commit()
    return connection


def _snapshot(edit, after=False):
    inventories = {
        str(folder): sorted(str(path) for path in paths)
        for folder, paths in edit.inventories.items()
    }
    files = {
        str(path): None if data is None else hashlib.sha256(data).hexdigest()
        for path, data in edit.originals.items()
    }
    if after:
        for path, data in edit.changes.items():
            name = str(path)
            files[name] = hashlib.sha256(data).hexdigest()
            folder = str(path.parent)
            if name not in inventories[folder]:
                inventories[folder].append(name)
                inventories[folder].sort()
    return {"inventories": inventories, "files": files}


def _verify_snapshot(snapshot):
    for folder, expected in snapshot["inventories"].items():
        if os.path.islink(folder):
            raise ValueError(f"Live metadata folder is linked: {folder}")
        try:
            with os.scandir(folder) as entries:
                actual = sorted(
                    entry.path for entry in entries
                    if entry.name.lower().endswith(".xmp")
                    and not ableton_tags.is_metadata_stub(entry.name)
                )
        except FileNotFoundError:
            actual = []
        if actual != expected:
            raise ValueError(f"Live metadata changed; review again: {folder}")
    for path, expected in snapshot["files"].items():
        if os.path.islink(path):
            raise ValueError(f"Live metadata is linked: {path}")
        try:
            with open(path, "rb") as handle:
                actual = hashlib.file_digest(handle, "sha256").hexdigest()
        except FileNotFoundError:
            actual = None
        if actual != expected:
            raise ValueError(f"Live metadata changed; review again: {path}")


def _validate_index(connection, root, paths):
    for path in paths:
        if os.path.commonpath((root, os.path.abspath(path))) != root:
            raise ValueError(f"Sound is outside the active library: {path}")
        if connection.execute(
            "SELECT 1 FROM assets WHERE path = ?", (os.path.normpath(path),)
        ).fetchone() is None:
            raise ValueError(f"Sound is no longer indexed: {path}")


def add_favorites(library_root, paths):
    """Save only newly added favorites; retain a durable undo record."""
    root = os.path.abspath(library_root)
    paths = sorted(set(os.path.normpath(path) for path in paths))
    if not paths:
        raise ValueError("Check at least one sound.")
    connection = _connection()
    try:
        if connection.execute(
            "SELECT 1 FROM favorite_suggestion_batches WHERE root = ? "
            "AND state IN ('pending', 'undo_pending')",
            (root,),
        ).fetchone():
            raise ValueError("A previous Favorites update needs attention. Use Undo last batch first.")
        _validate_index(connection, root, paths)
        current = ableton_tags.read_sample_collection_ids(paths)
        new_paths = [
            path for path in paths
            if ableton_tags.RED_COLLECTION_ID not in current[os.path.normcase(os.path.abspath(path))]
        ]
        if not new_paths:
            sorter_engine.refresh_live_tag_cache(paths)
            return 0
        try:
            edit = ableton_tags.prepare_collection_edit(new_paths, ableton_tags.RED_COLLECTION_ID)
        except ableton_tags.AmbiguousTagFileError as error:
            raise ableton_tags.AmbiguousTagFileError(
                f"No Favorites were saved. Your review choices can be retried after resolving this sound.\n\n{error}"
            ) from error
        original = _snapshot(edit)
        now = ableton_tags.read_sample_collection_ids(new_paths)
        _verify_snapshot(original)
        if any(ableton_tags.RED_COLLECTION_ID in ids for ids in now.values()):
            raise ValueError("Favorites changed during review. Try again.")
        data = {
            "paths": new_paths,
            "fingerprints": {path: list(value) for path, value in edit.sample_fingerprints.items()},
            "before": original, "after": _snapshot(edit, after=True),
        }
        cursor = connection.execute(
            "INSERT INTO favorite_suggestion_batches (root, state, data) VALUES (?, 'pending', ?)",
            (root, json.dumps(data)),
        )
        batch_id = cursor.lastrowid
        connection.commit()
        try:
            edit.commit()
            sorter_engine.refresh_live_tag_cache(paths)
            connection.execute(
                "UPDATE favorite_suggestion_batches SET state = 'applied' WHERE id = ?", (batch_id,)
            )
            connection.commit()
        except (OSError, ValueError, sqlite3.Error) as error:
            raise BatchIncompleteError(
                f"Favorites update did not finish: {error}. Some Favorites may have changed. "
                "Use Undo last batch to check or recover this update."
            ) from error
        return len(new_paths)
    finally:
        connection.close()


def apply_review_choices(plan, favorites, *, progress_callback=None, cancel_event=None):
    """Save explicit Favorites first; only then run the separately recoverable reviewed moves."""
    paths = tuple(dict.fromkeys(favorites))
    archive = {
        os.path.normcase(os.path.abspath(item["source"])) for item in plan["entries"]
    }
    if any(os.path.normcase(os.path.abspath(path)) in archive for path in paths):
        raise ValueError("A sound cannot be a Favorite and selected to move to the archive folder.")
    result = {
        "moved": 0, "moved_paths": [], "skipped": 0, "errors": [], "log_path": None,
        "cancelled": False, "favorited_paths": [],
    }
    if cancel_event is not None and cancel_event.is_set():
        result["cancelled"] = True
        return result
    if paths:
        if progress_callback:
            progress_callback(JobProgress(
                "Refine", "Saving Favorites (this save cannot be interrupted)", 0, len(paths), "sounds",
            ))
        try:
            add_favorites(plan["library_root"], paths)
        except (OSError, ValueError, sqlite3.Error, BatchIncompleteError) as error:
            result["errors"].append(
                f"Favorites could not be fully verified; no sounds were moved. "
                f"Check Favorites in Live and use Undo last batch if needed: {error}"
            )
            return result
        result["favorited_paths"] = list(paths)
    if cancel_event is not None and cancel_event.is_set():
        result["cancelled"] = True
        return result
    try:
        moved = sorter_engine.apply_bloat_cleanup(
            plan, progress_callback=progress_callback, cancel_event=cancel_event,
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        result["uncertain"] = True
        result["errors"].append(
            f"Favorites were saved, but some moves may have completed before an error. "
            f"Check History / Recovery before retrying: {error}"
        )
        return result
    result.update(moved)
    return result


def undo_last_batch(library_root):
    root = os.path.abspath(library_root)
    connection = _connection()
    try:
        row = connection.execute(
            "SELECT id, state, data FROM favorite_suggestion_batches "
            "WHERE root = ? AND state IN ('pending', 'applied', 'undo_pending') "
            "ORDER BY id DESC LIMIT 1",
            (root,),
        ).fetchone()
        if row is None:
            raise ValueError("There is no Favorites suggestion batch to undo.")
        batch_id, state, raw = row
        data = json.loads(raw)
        if state == "pending":
            try:
                _verify_snapshot(data["before"])
            except ValueError:
                pass
            else:
                connection.execute(
                    "UPDATE favorite_suggestion_batches SET state = 'undone' WHERE id = ?", (batch_id,)
                )
                connection.commit()
                return 0
        _validate_index(connection, root, data["paths"])
        for path, fingerprint in data["fingerprints"].items():
            if os.path.islink(path) or list(ableton_tags._sample_fingerprint(path)) != fingerprint:
                raise ValueError(f"Sound changed since this batch; cannot undo: {path}")
        if state == "undo_pending":
            try:
                _verify_snapshot(data["undo_after"])
            except ValueError:
                pass
            else:
                sorter_engine.refresh_live_tag_cache(data["paths"])
                connection.execute(
                    "UPDATE favorite_suggestion_batches SET state = 'undone' WHERE id = ?",
                    (batch_id,),
                )
                connection.commit()
                return len(data["paths"])
        try:
            _verify_snapshot(data["after"])
        except ValueError as error:
            if state in ("pending", "undo_pending"):
                raise BatchConflictError(
                    f"Cannot safely recover this interrupted batch: {error}"
                ) from error
            raise
        edit = ableton_tags.prepare_collection_edit(
            data["paths"], ableton_tags.RED_COLLECTION_ID, remove=True,
        )
        _verify_snapshot(data["after"])
        data["undo_after"] = _snapshot(edit, after=True)
        connection.execute(
            "UPDATE favorite_suggestion_batches SET state = 'undo_pending', data = ? WHERE id = ?",
            (json.dumps(data), batch_id),
        )
        connection.commit()
        try:
            edit.commit()
            sorter_engine.refresh_live_tag_cache(data["paths"])
            connection.execute(
                "UPDATE favorite_suggestion_batches SET state = 'undone' WHERE id = ?", (batch_id,)
            )
            connection.commit()
        except (OSError, ValueError, sqlite3.Error) as error:
            raise BatchIncompleteError(
                f"Favorites undo did not finish: {error}. Use Undo last batch again "
                "to check or recover it."
            ) from error
        return len(data["paths"])
    finally:
        connection.close()


def forget_interrupted_batch(library_root):
    """Dismiss a conflicting recovery record without changing Live metadata."""
    root = os.path.abspath(library_root)
    connection = _connection()
    try:
        row = connection.execute(
            "SELECT id FROM favorite_suggestion_batches WHERE root = ? "
            "AND state IN ('pending', 'undo_pending') ORDER BY id DESC LIMIT 1",
            (root,),
        ).fetchone()
        if row is None:
            raise ValueError("There is no interrupted Favorites batch to dismiss.")
        connection.execute(
            "UPDATE favorite_suggestion_batches SET state = 'abandoned' WHERE id = ?", (row[0],)
        )
        connection.commit()
    finally:
        connection.close()
