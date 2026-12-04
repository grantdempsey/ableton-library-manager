"""Conservative, local audio-type review; no changes without a separate approved plan."""
import os
import json
from pathlib import Path
import sqlite3

import ableton_tags
import sorter_engine
import sound_match
import tag_evidence


ONE_SHOT = "One Shot"
LOOP = "Loop"
MAX_SECONDS = 32
ANALYSIS_VERSION = 1


def explicit_type(tags):
    evidence = tag_evidence.interpret_manual_tags(tags)
    one_shot = any(tag.casefold() == "type|one shot" for tag in evidence.assignments)
    if one_shot and evidence.is_loop:
        return "Conflicting type tags"
    return ONE_SHOT if one_shot else LOOP if evidence.is_loop else None


def current_type_label(finding):
    sources = []
    manual = set(finding.get("source_tags", ()))
    inherited = set(finding.get("source_inherited", ()))
    catalog = (set(finding.get("source_derived", ()))
               - set(finding.get("source_hidden", ())) - inherited)
    for label, tags in (("manual", manual), ("Live catalog", catalog), ("folder", inherited)):
        if explicit_type(tags):
            sources.append(label)
    return f"{finding['current']} ({', '.join(sources)})" if sources else finding["current"]


def analyze(path, *, cancel=None):
    """Suggest only clear transient patterns; sustained and ambiguous sounds remain uncertain."""
    import numpy as np
    import soundfile as sf

    with sf.SoundFile(path) as audio:
        if not audio.frames or audio.samplerate <= 0 or audio.channels > 64:
            return None
        duration = audio.frames / audio.samplerate
        if duration < 0.05 or duration > MAX_SECONDS:
            return None
        block = max(1, round(audio.samplerate * 0.01))
        energy = []
        blocks_per_chunk = max(1, min(100, 65536 // (block * audio.channels)))
        for data in audio.blocks(blocksize=block * blocks_per_chunk, dtype="float32", always_2d=True):
            if cancel and cancel():
                raise sound_match.Cancelled()
            full = len(data) // block
            if full:
                frames = data[:full * block].reshape(full, block, audio.channels)
                energy.extend(np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=(1, 2))).tolist())
            if len(data) % block:
                energy.append(float(np.sqrt(np.mean(np.square(data[full * block:], dtype=np.float64)))))
    envelope = np.asarray(energy)
    if not np.all(np.isfinite(envelope)) or not envelope.size or envelope.max() < 1e-5:
        return None
    envelope = np.convolve(envelope, np.ones(3) / 3, mode="same")
    peak = float(envelope.max())
    novelty = np.maximum(0, np.diff(envelope, prepend=0))
    candidates = np.flatnonzero(novelty > max(float(novelty.max()) * 0.22, peak * 0.07))
    attacks = []
    for candidate in candidates:
        if not attacks or candidate - attacks[-1] >= 8:
            attacks.append(int(candidate))
        elif novelty[candidate] > novelty[attacks[-1]]:
            attacks[-1] = int(candidate)
    if len(attacks) == 1 and duration <= 6:
        attack = attacks[0]
        tail = envelope[max(attack + 1, len(envelope) - 10):]
        early = float(np.sum(envelope[:max(attack + 2, len(envelope) // 3)] ** 2))
        total = float(np.sum(envelope ** 2))
        if (attack <= 20 and tail.size and float(tail.max()) < peak * 0.06
                and early / max(total, 1e-20) >= 0.8):
            return {"kind": ONE_SHOT, "reason": "One clear attack followed by a fading tail",
                    "duration": duration}
    if len(attacks) >= 5 and duration >= 1:
        intervals = np.diff(attacks)
        period = int(round(float(np.median(intervals))))
        if 12 <= period <= 150 and np.max(np.abs(intervals - period)) <= max(2, period * 0.12):
            left, right = envelope[:-period], envelope[period:]
            if left.std() > peak * 0.04 and right.std() > peak * 0.04:
                repeat = float(np.corrcoef(left, right)[0, 1])
                if repeat >= 0.85 and float(np.percentile(envelope, 20)) < peak * 0.3:
                    return {"kind": LOOP, "reason": f"{len(attacks)} regularly spaced attacks with a repeating pattern",
                            "duration": duration}
    return None


def read_cached_analysis(connection, path, identity):
    row = connection.execute(
        "SELECT finding FROM audio_types WHERE path = ? AND size = ? AND mtime_ns = ? AND version = ?",
        (os.path.normcase(os.path.abspath(path)), *identity, ANALYSIS_VERSION),
    ).fetchone()
    if row is None:
        return False, None
    finding = json.loads(row[0])
    if finding is not None and (
            not isinstance(finding, dict) or finding.get("kind") not in (ONE_SHOT, LOOP)
            or not isinstance(finding.get("reason"), str)
            or type(finding.get("duration")) not in (int, float)
            or not 0 < finding["duration"] <= MAX_SECONDS):
        raise ValueError("Saved audio type analysis is damaged; clear it before checking again.")
    return True, finding


def save_cached_analysis(connection, path, identity, finding):
    save_cached_analyses(connection, [(path, identity, finding)])


def save_cached_analyses(connection, findings):
    with connection:
        connection.executemany(
            "INSERT OR REPLACE INTO audio_types VALUES (?, ?, ?, ?, ?)",
            ((os.path.normcase(os.path.abspath(path)), *identity, ANALYSIS_VERSION,
              json.dumps(finding, sort_keys=True, allow_nan=False))
             for path, identity, finding in findings),
        )


def review(root, *, cancel=None, progress=None):
    if not os.path.isdir(root):
        raise OSError("The active library is unavailable. Check its location first.")
    summary = {"items": [], "checked": 0, "total": 0, "uncertain": 0,
               "issues": [], "cancelled": False, "reused": 0}
    if cancel and cancel():
        summary["cancelled"] = True
        return summary
    paths = sound_match.indexed_sounds(root)
    summary["total"] = len(paths)
    if cancel and cancel():
        summary["cancelled"] = True
        return summary
    if not paths:
        raise ValueError("No indexed audio to check. Open the Library and scan it first.")
    if progress:
        progress("type_tags", 0, len(paths))
    tags = ableton_tags.read_sample_assignments(paths)
    if cancel and cancel():
        summary["cancelled"] = True
        return summary
    metadata = ableton_tags.read_sample_metadata(paths)
    derived = sorter_engine.catalog_nonmanual_tags(paths)
    inherited = sorter_engine.catalog_inherited_tags(paths)
    connection = sound_match._connect()
    pending = []
    try:
        return _review_paths(paths, tags, metadata, derived, inherited, root, summary, connection, pending, cancel, progress)
    finally:
        try:
            if pending:
                save_cached_analyses(connection, pending)
        finally:
            connection.close()


def _review_paths(paths, tags, metadata, derived, inherited, root, summary, connection, pending, cancel, progress):
    for index, path in enumerate(paths):
        if cancel and cancel():
            summary["cancelled"] = True
            break
        if progress:
            progress("types", index, len(paths))
        try:
            sorter_engine._check_unlinked_path(Path(path))
            before = os.stat(path)
            assignments = tuple(tags.get(os.path.normcase(os.path.abspath(path)), ()))
            hidden = set(metadata[os.path.normcase(os.path.abspath(path))]["hidden_tags"])
            visible = set(assignments) | (set(derived[path]) - hidden) | set(inherited[path])
            if not tag_evidence.interpret_manual_tags(visible).one_shot_eligible:
                summary["uncertain"] += 1
                continue
            identity = (before.st_size, before.st_mtime_ns)
            cached, finding = read_cached_analysis(connection, path, identity)
            if not cached:
                finding = analyze(path, cancel=cancel)
            after = os.stat(path)
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError("Sound changed while checking; check again.")
            if cached:
                summary["reused"] += 1
            else:
                pending.append((path, identity, finding))
                if len(pending) >= 128:
                    save_cached_analyses(connection, pending)
                    pending.clear()
            if finding is None:
                summary["uncertain"] += 1
                continue
            current = explicit_type(visible)
            folder_kind = LOOP if sound_match.sound_kind(path, root) == sound_match.LOOP else ONE_SHOT
            if current == finding["kind"]:
                continue
            summary["items"].append({
                **finding, "path": path, "current": current or f"{folder_kind} folder; no type tag",
                "source_tags": assignments,
                "source_derived": tuple(sorted(derived[path])),
                "source_inherited": tuple(sorted(inherited[path])),
                "source_hidden": tuple(sorted(hidden)),
                "identity": (after.st_size, after.st_mtime_ns),
            })
        except sound_match.Cancelled:
            summary["cancelled"] = True
            break
        except (OSError, ValueError, RuntimeError) as error:
            summary["issues"].append({"path": path, "error": str(error)})
        finally:
            summary["checked"] = index if summary["cancelled"] else index + 1
    return summary


def _operations(tags, kind, derived=()):
    operations = []
    for tag in tags:
        contrary = (
            tag_evidence.interpret_manual_tags([tag]).is_loop if kind == ONE_SHOT
            else tag.casefold() == "type|one shot"
        )
        if contrary:
            operations.append(ableton_tags.TagOperation("remove", tag, hide_if_missing=tag in derived))
    operations.append(ableton_tags.TagOperation("add", "Type|" + kind))
    return operations


def _preview_sources(items, root, cancel, progress):
    for start in range(0, len(items), 128):
        if cancel and cancel():
            raise sound_match.Cancelled()
        batch = items[start:start + 128]
        if progress:
            progress(start, len(items), os.path.basename(batch[0]["path"]))
        sources = []
        for finding in batch:
            source = os.path.abspath(finding["path"])
            if (finding["kind"] not in {ONE_SHOT, LOOP}
                    or not any(sound_match._under(source, folder)
                               for folder in (sound_match.one_shot_root(root), sound_match.loop_root(root)))):
                continue
            try:
                sorter_engine._check_unlinked_path(Path(source))
            except (OSError, ValueError):
                continue
            sources.append(source)
        snapshot = None
        if sources:
            try:
                tags = ableton_tags.read_sample_assignments(sources)
                metadata = ableton_tags.read_sample_metadata(sources)
                derived = sorter_engine.catalog_nonmanual_tags(sources)
                inherited = sorter_engine.catalog_inherited_tags(sources)
                connection = sorter_engine._asset_index_connection()
                try:
                    indexed = {row[0] for row in connection.execute(
                        f"SELECT path FROM assets WHERE path IN ({','.join('?' for _ in sources)})",
                        sources,
                    )}
                finally:
                    connection.close()
                snapshot = {"tags": tags, "metadata": metadata, "derived": derived, "inherited": inherited,
                            "indexed": indexed, "checked": set()}
            except (OSError, ValueError, sqlite3.Error):
                # Retry individually below so each failure stays attached to its own sample.
                snapshot = None
        if snapshot is not None:
            groups = {}
            for finding in batch:
                source = os.path.abspath(finding["path"])
                if source not in snapshot["indexed"]:
                    continue
                hidden = set(snapshot["metadata"][os.path.normcase(source)]["hidden_tags"])
                visible = (set(snapshot["tags"].get(os.path.normcase(source), ()))
                           | (snapshot["derived"][source] - hidden) | snapshot["inherited"][source])
                operations = tuple(_operations(sorted(visible), finding["kind"], snapshot["derived"][source]))
                groups.setdefault(operations, []).append(source)
            for operations, group in groups.items():
                if cancel and cancel():
                    raise sound_match.Cancelled()
                try:
                    ableton_tags.prepare_batch(
                        group, operations,
                        derived_tags={path: snapshot["derived"][path] for path in group},
                        inherited_tags={path: snapshot["inherited"][path] for path in group},
                    )
                except (OSError, ValueError, sqlite3.Error):
                    # The normal per-sample check below will report the affected rows.
                    continue
                snapshot["checked"].update(group)
        for finding in batch:
            yield finding, snapshot


def plan_choices(items, root, *, tag_only, cancel=None, progress=None):
    root = os.path.abspath(root)
    ableton_tags.check_tag_edit_recovery(sorter_engine.tag_edit_recovery_directory())
    plan = {"root": root, "items": [], "skipped": [], "tag_only": tag_only,
            "type_review": True, "reason": "reviewed_sound_type"}
    reserved = set()
    next_counters = {}
    for index, (finding, snapshot) in enumerate(_preview_sources(items, root, cancel, progress)):
        if cancel and cancel():
            raise sound_match.Cancelled()
        source = os.path.abspath(finding["path"])
        if progress:
            progress(index, len(items), os.path.basename(source))
        try:
            if not sound_match._under(source, sound_match.one_shot_root(root)) and not sound_match._under(
                source, sound_match.loop_root(root)
            ):
                raise ValueError("Sound is no longer inside this library's sample folders.")
            sorter_engine._check_unlinked_path(Path(source))
            if finding["kind"] not in {ONE_SHOT, LOOP}:
                raise ValueError("Unsupported sound type.")
            identity = sorter_engine._file_identity(source)
            if (identity["size"], identity["modified_ns"]) != finding["identity"]:
                raise ValueError("Sound changed since the audio check; check it again.")
            indexed = (source in snapshot["indexed"] if snapshot is not None
                       else sorter_engine.get_indexed_asset(source) is not None)
            if not indexed:
                raise ValueError("Sound is no longer indexed.")
            assignments = snapshot["tags"] if snapshot is not None else ableton_tags.read_sample_assignments([source])
            tags = tuple(assignments.get(os.path.normcase(source), ()))
            if tags != finding["source_tags"]:
                raise ValueError("Live tags changed since the audio check; check it again.")
            derived = (snapshot["derived"][source] if snapshot is not None
                       else sorter_engine.catalog_nonmanual_tags([source])[source])
            inherited = (snapshot["inherited"][source] if snapshot is not None
                         else sorter_engine.catalog_inherited_tags([source])[source])
            metadata = (snapshot["metadata"] if snapshot is not None
                        else ableton_tags.read_sample_metadata([source]))
            hidden = set(metadata[os.path.normcase(source)]["hidden_tags"])
            for key, actual in (("source_derived", derived), ("source_inherited", inherited),
                                ("source_hidden", hidden)):
                if key in finding and tuple(sorted(actual)) != finding[key]:
                    raise ValueError("Live tag decisions changed since the audio check; check it again.")
            visible = set(tags) | (set(derived) - hidden) | set(inherited)
            evidence = tag_evidence.interpret_manual_tags(visible)
            if not evidence.one_shot_eligible:
                raise ValueError("Existing Live type tags need review first.")
            if tag_only:
                target = os.path.dirname(source)
            elif finding["kind"] == LOOP:
                name = os.path.basename(source)
                target = os.path.join(root, "Samples", "Loops", *sorter_engine.loop_subfolders(
                    sorter_engine._name_words(name), name.lower(), role="Needs review",
                ))
            else:
                target = os.path.join(root, *(
                    tag_evidence.suggested_folder(evidence.sound_type) if evidence.sound_type
                    else ("Samples", "One-Shots", sorter_engine.REVIEW_FOLDER)
                ))
            destination = os.path.join(target, os.path.basename(source))
            original_key = os.path.normcase(destination)
            moving = os.path.normcase(destination) != os.path.normcase(source)
            counter = next_counters.get(original_key, 0) if moving else 0
            if moving:
                destination = os.path.join(target, sorter_engine._numbered_filename(
                    os.path.basename(source), counter))
                while os.path.lexists(destination) or os.path.normcase(destination) in reserved:
                    if cancel and cancel():
                        raise sound_match.Cancelled()
                    counter += 1
                    destination = os.path.join(target, sorter_engine._numbered_filename(
                        os.path.basename(source), counter))
            sorter_engine._validate_destination(root, destination)
            operations = _operations(sorted(visible), finding["kind"], derived)
            if snapshot is None or source not in snapshot["checked"]:
                ableton_tags.prepare_batch([source], operations,
                    derived_tags=sorter_engine.catalog_nonmanual_tags([source]),
                    inherited_tags=sorter_engine.catalog_inherited_tags([source]))
            if moving:
                ableton_tags.validate_tag_destination(destination, "Type|" + finding["kind"])
            plan["items"].append({
                "source": source, "destination": destination, "identity": identity,
                "tags": tags, "tag_operations": operations, "label": finding["kind"],
                "derived_tags": tuple(sorted(derived)), "inherited_tags": tuple(sorted(inherited)),
                "hidden_tags": tuple(sorted(hidden)),
                "live_tag": "; ".join(
                    ("Remove " if op.action == "remove" else "Add ") + op.tag for op in operations
                ),
                "renamed": counter > 0,
            })
            reserved.add(os.path.normcase(destination))
            if moving:
                next_counters[original_key] = counter + 1
        except (OSError, ValueError, sqlite3.Error) as error:
            plan["skipped"].append({"source": source, "error": str(error)})
    return plan


def _catalog_snapshot(connection, path):
    prefix_start = len(sorter_engine.LIVE_CATALOG_TAG_PREFIX) + 1
    ambiguous = connection.execute(
        "SELECT 1 FROM live_catalog_tags c WHERE c.asset_path = ? "
        "AND NOT EXISTS (SELECT 1 FROM live_catalog_provenance p WHERE p.asset_path = c.asset_path) LIMIT 1",
        (path,),
    ).fetchone()
    if ambiguous:
        raise ValueError("This older Live catalog snapshot does not identify tag sources. "
                         "Use Reload tags from Live before editing these sounds.")
    derived = {row[0] for row in connection.execute(
        f"SELECT SUBSTR(c.tag, {prefix_start}) FROM live_catalog_tags c WHERE c.asset_path = ? AND ("
        "EXISTS (SELECT 1 FROM live_catalog_derived_tags a "
        "WHERE a.asset_path = c.asset_path AND a.tag = c.tag) OR "
        "NOT EXISTS (SELECT 1 FROM asset_tags m WHERE m.asset_path = c.asset_path "
        "AND m.source = 'ableton' AND m.enabled = 1 "
        f"AND m.tag = 'ableton:' || SUBSTR(c.tag, {prefix_start})))", (path,))}
    inherited = {row[0] for row in connection.execute(
        f"SELECT SUBSTR(tag, {prefix_start}) FROM live_catalog_inherited_tags WHERE asset_path = ?",
        (path,))}
    return derived, inherited


def apply_choices(plan, *, cancel=None, progress=None, completed=None):
    """Apply individually recoverable tag edits and reuse journaled moves when needed."""
    reconciler = sorter_engine._TransferReconciler()
    connection = None
    try:
        if plan["items"]:
            connection = sorter_engine._asset_index_connection()
        return _apply_choices(plan, reconciler, connection, cancel=cancel, progress=progress, completed=completed)
    finally:
        if connection is not None:
            connection.close()
        reconciler.close()


def _apply_choices(plan, reconciler, connection, *, cancel=None, progress=None, completed=None):
    result = {"moved": [], "tagged": [], "failed": [], "tag_failed": [],
              "cancelled": False, "interrupted": False, "log_path": None}
    for index, item in enumerate(plan["items"]):
        if cancel and cancel():
            result["cancelled"] = True
            break
        if progress:
            progress(index, len(plan["items"]), os.path.basename(item["source"]))
        try:
            source = item["source"]
            derived, inherited = _catalog_snapshot(connection, source)
            hidden = ableton_tags.read_sample_metadata([source])[os.path.normcase(source)]["hidden_tags"]
            if (tuple(sorted(derived)) != item["derived_tags"]
                    or tuple(sorted(inherited)) != item["inherited_tags"]
                    or tuple(sorted(hidden)) != item["hidden_tags"]):
                raise ValueError("Live tag decisions changed after review. Preview again.")
            if os.path.normcase(source) != os.path.normcase(item["destination"]):
                ableton_tags.prepare_batch([source], item["tag_operations"],
                    derived_tags={source: derived}, inherited_tags={source: inherited},
                    expected_assignments={source: item["tags"]},
                    expected_hidden={source: item["hidden_tags"]})
        except (OSError, ValueError, sqlite3.Error) as error:
            result["failed"].append({"source": item["source"], "destination": item["destination"],
                                     "error": str(error)})
            continue
        if os.path.normcase(item["source"]) != os.path.normcase(item["destination"]):
            part = sound_match.apply_suggested_moves(
                {**plan, "items": [item], "log_path": result["log_path"]},
                cancel=cancel, completed=completed, _reconciler=reconciler)
            for key in ("moved", "failed", "tag_failed"):
                result[key].extend(part[key])
            result["log_path"] = part["log_path"] or result["log_path"]
            result["cancelled"] = part["cancelled"]
            result["interrupted"] = part["interrupted"]
            if result["cancelled"] or result["interrupted"]:
                break
            continue
        saved = False
        try:
            source = item["source"]
            ableton_tags.check_tag_edit_recovery(sorter_engine.tag_edit_recovery_directory())
            sorter_engine._check_unlinked_path(Path(source))
            if sorter_engine._file_identity(source) != item["identity"]:
                raise ValueError("Sound changed after review.")
            try:
                edit = ableton_tags.prepare_batch([source], item["tag_operations"],
                    derived_tags={source: derived}, inherited_tags={source: inherited},
                    expected_assignments={source: item["tags"]},
                    expected_hidden={source: item["hidden_tags"]})
            except ableton_tags.AmbiguousTagFileError as error:
                result["failed"].append({
                    "source": source, "destination": source, "error": str(error),
                })
                continue
            if sorter_engine._file_identity(source) != item["identity"]:
                raise ValueError("Sound or Live tags changed while preparing the save.")
            edit.commit(recovery_directory=sorter_engine.tag_edit_recovery_directory())
            saved = True
            sorter_engine.refresh_live_tag_cache([source])
            result["tagged"].append({"source": source, "destination": source})
            if completed:
                completed(source, source)
        except (OSError, ValueError, sqlite3.Error) as error:
            result["failed"].append({
                "source": item["source"], "destination": item["destination"],
                "error": ("Tags were saved; refresh/recovery needs attention: " if saved or
                          isinstance(error, ableton_tags.TagEditSavedError) else "") + str(error),
            })
            result["interrupted"] = True
            break
    return result
