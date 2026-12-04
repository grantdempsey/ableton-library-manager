"""Suggest reviewable filename hints for broad loop folder categories.

Evidence comes only from filenames and the user's own Live tags, never from the folder a
loop sits in (after import that folder is the app's own earlier choice).

- A known sound word (shared vocabulary, e.g. "shaker") is suggested when at least
  min_files loops contain it, the rest of their names and tags rarely point to another
  role, and it would sort at least one loop that currently needs review.
- Any other word needs agreement from the user's manual Live tags and must not be a pack
  name; names alone are not enough because pack and marketing words repeat inside a pack.
"""
import json
import os
import re
from collections import Counter, defaultdict

import ableton_tags
import sorter_engine
import tag_evidence
import xo_filter

_SKIP_WORDS = {
    "loop", "loops", "fill", "fills", "roll", "rolls", "groove", "grooves",
    "pattern", "patterns", "bpm", "pack", "sample", "samples", "audio",
    "sound", "sounds", "stem", "stems", "mix", "dry", "wet",
}


def _is_loop(path, library_root, evidence):
    if sorter_engine.name_is_demo(os.path.basename(path)):
        return False
    filename = re.sub(r"[_#-]", " ", os.path.basename(path).casefold())
    filename_hint = bool(
        re.search(r"\b\d{2,3}\s*bpm\b", filename)
        or re.search(r"\b(?:loops?|fills?|rolls?|grooves?)\b", filename)
        or sorter_engine.name_says_loop(os.path.basename(path))
    )
    folder_hint = any(
        part.casefold() in {"loop", "loops"}
        for part in os.path.relpath(os.path.dirname(path), library_root).split(os.sep)
    )
    return filename_hint or folder_hint or evidence.is_loop


def _known_words():
    words = set(_SKIP_WORDS)
    for hints in sorter_engine._LOOP_USE_HINTS.values():
        for hint in hints:
            words.update(re.findall(r"[a-z]+", hint.casefold()))
    for token in sorter_engine.LOOP_ROLE_HINTS:
        words.update(re.findall(r"[a-z]+", token.casefold()))
    return words


def suggest_loop_role_rules(
    library_root, min_files=sorter_engine.MIN_RULE_EVIDENCE, min_share=0.95,
    should_cancel=None, only_words=None,
):
    """Find filename words that consistently name an already clear loop category.

    only_words limits the scan to files whose names contain one of those words; each
    word's support depends only on such files, so its result matches a full scan."""
    needles = tuple(word.casefold() for word in only_words) if only_words is not None else None
    root = os.path.abspath(library_root)
    if not os.path.isdir(root):
        raise ValueError("The Library is unavailable; saved loop suggestions were not changed.")
    if not isinstance(min_files, int) or isinstance(min_files, bool) or min_files < 1:
        raise ValueError("The minimum supporting file count must be a positive whole number.")
    if not isinstance(min_share, (int, float)) or isinstance(min_share, bool) or not 0 < min_share <= 1:
        raise ValueError("The required agreement must be greater than 0 and at most 1.")

    paths = []
    ignored_names = sorter_engine.ignored_directory_names()
    def scan_error(error):
        raise error

    for dirpath, dirnames, filenames in os.walk(root, onerror=scan_error):
        if should_cancel and should_cancel():
            raise ValueError("Loop suggestion scan was cancelled; saved suggestions were not changed.")
        dirnames[:] = [
            name for name in dirnames
            if name.casefold() not in ignored_names
            or (
                name.casefold() == "no key info"
                and sorter_engine.is_generated_loop_directory(
                    root, os.path.join(dirpath, name)
                )
            )
        ]
        for filename in filenames:
            if needles is not None and not any(needle in filename.casefold() for needle in needles):
                continue
            if ableton_tags.is_metadata_stub(filename):
                continue
            if os.path.splitext(filename)[1].casefold() not in sorter_engine.AUDIO_EXTS:
                continue
            paths.append(os.path.normpath(os.path.join(dirpath, filename)))

    assignments_by_path = ableton_tags.read_sample_assignments(paths)
    xo_filter.apply_custom_types()
    known_words = _known_words()
    observations = defaultdict(list)
    for path in paths:
        if should_cancel and should_cancel():
            raise ValueError("Loop suggestion scan was cancelled; saved suggestions were not changed.")
        assignments = assignments_by_path.get(os.path.normcase(os.path.abspath(path)), ())
        evidence = tag_evidence.interpret_manual_tags(assignments)
        if not _is_loop(path, root, evidence):
            continue
        role, basis = sorter_engine._classify_loop_use(
            path, root, evidence, assignments, include_learned_hints=False, include_folders=False
        )
        stem = os.path.splitext(os.path.basename(path))[0].casefold()
        words = set(re.findall(r"[a-z]{3,}", re.sub(r"[_#-]", " ", stem)))
        for word in words - known_words:
            observations[word].append((path, role, basis))

    suggestions = []
    for word, seen in observations.items():
        unsorted = [path for path, role, basis in seen if basis == "no clear role/use hint"]
        if not unsorted:
            continue  # Every loop with this word is already sorted, so a clue would change nothing.
        target = sorter_engine._LOOP_SOUND_TYPE_CATEGORIES.get(xo_filter.word_type(word))
        if target is not None:
            # A known sound word: count loops it agrees with or would newly sort.
            supporting = [path for path, role, basis in seen if role == target] + unsorted
            total = len(seen)
            source = "filename_vocabulary"
        else:
            tagged = Counter(role for _path, role, basis in seen if basis == "manual Ableton tags")
            if not tagged:
                continue
            target = tagged.most_common(1)[0][0]
            supporting = [
                path for path, role, basis in seen if basis == "manual Ableton tags" and role == target
            ]
            total = sum(1 for _path, role, _basis in seen if role != "Needs review")
            source = "live_manual"
            if xo_filter.looks_like_pack_name(word, (path for path, _role, _basis in seen)):
                continue
        if len(supporting) < min_files or len(supporting) / total < min_share:
            continue
        suggestions.append({
            "token": word,
            "target": target,
            "count": len(supporting),
            "evidence_total": total,
            "would_sort": len(unsorted),
            "evidence_source": source,
            "examples": [os.path.basename(path) for path in supporting[:3]],
            "library_root": root,
            "min_files": min_files,
            "min_share": min_share,
            "confidence": "High",
        })
    return sorted(suggestions, key=lambda item: (-item["would_sort"], -item["count"], item["token"]))


@sorter_engine.serialized_config
def store_loop_role_suggestions(suggestions, *, library_root):
    """Save current suggestions for review and retire unsupported pending ones."""
    root = os.path.normcase(os.path.abspath(library_root))
    if os.path.exists(sorter_engine.CONFIG_FILE):
        with open(sorter_engine.CONFIG_FILE, "r", encoding="utf-8") as handle:
            data = sorter_engine._validate_config(json.load(handle))
    else:
        data = sorter_engine._default_config()
    candidates = data.setdefault("LOOP_ROLE_CANDIDATES", [])
    known = {
        (item.get("token"), item.get("target"), os.path.normcase(os.path.abspath(item.get("library_root", "")))): item
        for item in candidates if isinstance(item, dict)
    }
    returned = {
        (item["token"], item["target"], root)
        for item in suggestions
    }
    for candidate in candidates:
        if candidate.get("status", "pending") != "pending":
            continue
        candidate_root = candidate.get("library_root")
        if isinstance(candidate_root, str) and os.path.normcase(os.path.abspath(candidate_root)) == root:
            key = (candidate.get("token"), candidate.get("target"), root)
            if key not in returned:
                candidate.update(status="stale", stale_reason="Not supported by the latest completed Library scan.")

    added = 0
    for suggestion in suggestions:
        key = (suggestion["token"], suggestion["target"], root)
        existing = known.get(key)
        if existing is not None and existing.get("status", "pending") not in {"pending", "stale"}:
            continue
        if suggestion["token"] in data.get("LOOP_ROLE_HINTS", {}):
            continue
        candidate = {**suggestion, "status": "pending"}
        if existing is None:
            candidates.append(candidate)
            known[key] = candidate
            added += 1
        else:
            existing.clear()
            existing.update(candidate)
    sorter_engine._write_config(data)
    sorter_engine.load_external_config()
    return added


def review_loop_role_suggestions(selections, decision):
    """Approve or dismiss suggestions after confirming current file support."""
    if decision not in {"approved", "rejected"}:
        raise ValueError("Suggestion decision must be approved or dismissed.")
    selections = tuple(dict.fromkeys(selections))
    if not selections:
        raise ValueError("Select at least one loop suggestion.")
    with open(sorter_engine.CONFIG_FILE, "rb") as handle:
        original = handle.read()
    data = sorter_engine._validate_config(json.loads(original))
    candidates = data.setdefault("LOOP_ROLE_CANDIDATES", [])
    selected = []
    for token, target, library_root in selections:
        candidate = next((
            item for item in candidates
            if item.get("token") == token and item.get("target") == target
            and item.get("library_root") == library_root
            and item.get("status", "pending") == "pending"
        ), None)
        if candidate is None:
            raise ValueError("A selected loop suggestion is no longer available. Refresh suggestions.")
        selected.append(candidate)

    approved_hints = {}
    if decision == "approved":
        scans = {}
        for candidate in selected:
            root = candidate.get("library_root")
            minimum = candidate.get("min_files")
            share = candidate.get("min_share")
            if (
                not isinstance(root, str) or not os.path.isabs(root) or not os.path.isdir(root)
                or not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 1
                or not isinstance(share, (int, float)) or isinstance(share, bool) or not 0 < share <= 1
            ):
                raise ValueError("A loop suggestion has no valid Library scan; refresh suggestions before approving.")
            minimum = max(minimum, sorter_engine.MIN_RULE_EVIDENCE)
            share = max(share, 0.95)
            key = (os.path.normcase(root), minimum, share)
            if key not in scans:
                words = {str(item.get("token")) for item in selected if item.get("library_root") == root}
                scans[key] = suggest_loop_role_rules(root, minimum, share, only_words=words)
            current = next((
                item for item in scans[key]
                if item["token"] == candidate.get("token")
                and item["target"] == candidate.get("target")
                and item["count"] >= sorter_engine.MIN_RULE_EVIDENCE
            ), None)
            if current is None:
                raise ValueError("A selected suggestion is no longer supported. Refresh and review the current examples.")
            approved_hints[candidate["token"]] = candidate["target"]

    _save_loop_role_review(original, selections, decision, approved_hints)


@sorter_engine.serialized_config
def _save_loop_role_review(original, selections, decision, approved_hints):
    with open(sorter_engine.CONFIG_FILE, "rb") as handle:
        current = handle.read()
    if current != original:
        raise ValueError("Rules or profile changed during review. Retry with current suggestions.")
    data = sorter_engine._validate_config(json.loads(current))
    candidates = data.setdefault("LOOP_ROLE_CANDIDATES", [])
    selected = []
    for token, target, library_root in selections:
        candidate = next((
            item for item in candidates
            if item.get("token") == token and item.get("target") == target
            and item.get("library_root") == library_root
            and item.get("status", "pending") == "pending"
        ), None)
        if candidate is None:
            raise ValueError("A selected loop suggestion is no longer available. Refresh suggestions.")
        selected.append(candidate)

    if decision == "approved":
        hints = data.setdefault("LOOP_ROLE_HINTS", {})
        for candidate in selected:
            target = approved_hints.get(candidate["token"])
            if target != candidate["target"]:
                raise ValueError("A selected suggestion was not rechecked against current files.")
            existing = hints.get(candidate["token"])
            if existing is not None and existing != target:
                raise ValueError(
                    f"The word '{candidate['token']}' already points to a different loop folder."
                )
            hints[candidate["token"]] = target
            candidate["status"] = "approved"
    else:
        for candidate in selected:
            candidate["status"] = "rejected"
            candidate["decision_reason"] = "dismissed"

    sorter_engine._write_config(data, expected_content=original)
    sorter_engine.load_external_config()


@sorter_engine.serialized_config
def remove_loop_role_hint(token):
    """Stop using an approved filename hint without moving any files."""
    with open(sorter_engine.CONFIG_FILE, "rb") as handle:
        original = handle.read()
    data = sorter_engine._validate_config(json.loads(original))
    hints = data.setdefault("LOOP_ROLE_HINTS", {})
    if token not in hints:
        raise ValueError("The selected loop suggestion is no longer active.")
    del hints[token]
    for candidate in data.setdefault("LOOP_ROLE_CANDIDATES", []):
        if candidate.get("token") == token and candidate.get("status") == "approved":
            candidate["status"] = "removed"
            candidate["decision_reason"] = "stopped"
    sorter_engine._write_config(data, expected_content=original)
    sorter_engine.load_external_config()
