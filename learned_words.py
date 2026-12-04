"""Suggest optional filename words from sounds the user already chose."""

import os
import re
from collections import Counter

_CAMEL_CASE_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_STOPWORDS = frozenset((
    "aif", "aiff", "and", "bpm", "copy", "final", "flac", "for", "from", "mp3", "new",
    "ogg", "one", "sample", "samples", "shot", "sound", "sounds", "the", "untitled",
    "version", "wav", "with",
))
_MUSICAL_KEY = re.compile(r"[a-g](?:b|s|sharp|flat|maj|min|m)?")
MAX_WORDS = 12


def normalize(text):
    """Split CamelCase and punctuation into lowercase words."""
    return re.sub(r"[^a-z0-9]+", " ", _CAMEL_CASE_BOUNDARY.sub(" ", text).casefold()).strip()


def name_words(path):
    """Distinct meaningful words in a file name (without its extension)."""
    stem = os.path.splitext(os.path.basename(path))[0]
    return {
        word for word in normalize(stem).split()
        if len(word) >= 3 and not any(character.isdigit() for character in word)
        and word not in _STOPWORDS and not _MUSICAL_KEY.fullmatch(word)
    }


def suggest(example_paths, library_paths, *, limit=MAX_WORDS, cancel=None):
    """Words common in the examples and much rarer across the Library.

    Returns ``[{"word", "count", "total"}]`` where ``count`` is how many examples use
    the word and ``total`` how many Library sounds do. Nothing here judges quality.
    """
    examples = Counter()
    example_count = 0
    for path in example_paths:
        example_count += 1
        examples.update(name_words(path))
    if not examples:
        return []
    library = Counter()
    library_count = 0
    for index, path in enumerate(library_paths):
        if cancel is not None and index % 2048 == 0 and cancel():
            return []
        library_count += 1
        words = name_words(path)
        library.update(word for word in words if word in examples)
    minimum = max(3, round(example_count * 0.05))
    scored = []
    for word, count in examples.items():
        if count < minimum:
            continue
        lift = (count / example_count) / ((library[word] + 1) / (library_count + 1))
        if lift >= 3:
            scored.append((lift * count, word, count, library[word]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [{"word": word, "count": count, "total": total}
            for _score, word, count, total in scored[:limit]]


def matching(path, words):
    """The chosen words that appear in this file name."""
    found = name_words(path)
    return tuple(word for word in words if word in found)
