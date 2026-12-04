"""Conservative, exact manual Live sound-type evidence for routing and review."""
from dataclasses import dataclass
import os
import re


TYPE_TO_FOLDER = {
    "Kicks": "Kicks", "Snares": "Snares", "Claps": "Claps", "Hi-Hats": "Hi-Hats",
    "Cymbals": "Cymbals & Crashes", "Toms": "Toms", "Percussion": "Percussion",
    "808 & Sub Bass": "808 Sub Bass", "Bass": "Bass",
    "Leads": "Melodic & Synth One-Shots", "Pads": "Melodic & Synth One-Shots",
    "Plucks & Synths": "Melodic & Synth One-Shots", "Vocals": "Vocals & Chants",
    "FX & Transitions": "Sound FX", "Ambience & Textures": "Cinematic & Ambience",
    "Nature": "Nature", "Foley": "Foley", "Keys & Piano": "Keys & Piano",
    "Guitar & Bass Guitar": "Guitar", "Strings & Orchestral": "Strings & Orchestral",
    "Brass & Winds": "Brass & Winds", "Bells & Mallets": "Bells & Mallets",
}
_LABELS = {
    "kick": "Kicks", "snare": "Snares", "clap": "Claps", "hi-hat": "Hi-Hats",
    "cymbal": "Cymbals", "tom": "Toms", "percussion": "Percussion",
    "808": "808 & Sub Bass", "sub bass": "808 & Sub Bass", "synth bass": "Bass",
    "bass": "Bass", "lead": "Leads", "pad": "Pads", "pluck": "Plucks & Synths",
    "synth": "Plucks & Synths", "vocal": "Vocals", "sound fx": "FX & Transitions",
    "ambience": "Ambience & Textures", "texture": "Ambience & Textures",
    "nature": "Nature", "foley": "Foley", "piano": "Keys & Piano",
    "guitar": "Guitar & Bass Guitar", "strings": "Strings & Orchestral",
    "brass": "Brass & Winds", "bell": "Bells & Mallets",
    **{name.casefold(): name for name in TYPE_TO_FOLDER},
}
_DRUM_TYPES = {
    "kick": "Kicks", "snare": "Snares", "clap": "Claps", "hihat": "Hi-Hats",
    "cymbal": "Cymbals", "tom": "Toms", "percussion": "Percussion",
}
_SOUND_TYPES = {
    "bass": "Bass", "lead": "Leads", "pad": "Pads",
    "piano & keys": "Keys & Piano", "guitar & plucked": "Guitar & Bass Guitar",
    "strings": "Strings & Orchestral", "brass": "Brass & Winds", "woodwind": "Brass & Winds",
    "mallets": "Bells & Mallets", "voice": "Vocals",
}
_SOUND_SUBTYPES = {
    ("bass", "808 bass"): "808 & Sub Bass",
    ("bass", "electric bass"): "Guitar & Bass Guitar",
    ("bass", "acoustic bass"): "Guitar & Bass Guitar",
    ("bass", "upright bass"): "Guitar & Bass Guitar",
    ("guitar & plucked", "synth plucked"): "Plucks & Synths",
    ("ambience & fx", "atmosphere"): "Ambience & Textures",
    ("ambience & fx", "field & foley"): "Foley",
    ("ambience & fx", "impact"): "FX & Transitions",
    ("ambience & fx", "noise"): "FX & Transitions",
    ("ambience & fx", "sound fx"): "FX & Transitions",
    ("ambience & fx", "sweep"): "FX & Transitions",
}


@dataclass(frozen=True)
class ManualTagEvidence:
    sound_type: str | None
    assignments: tuple[str, ...]
    alternatives: tuple[str, ...]
    is_loop: bool
    one_shot_eligible: bool = True


_PITCHES = {
    "c": "C", "c#": "C#", "db": "C#", "d": "D", "d#": "D#", "eb": "D#",
    "e": "E", "fb": "E", "e#": "F", "f": "F", "f#": "F#", "gb": "F#",
    "g": "G", "g#": "G#", "ab": "G#", "a": "A", "a#": "A#", "bb": "A#",
    "b": "B", "cb": "B", "b#": "C",
}
PITCHES = _PITCHES


def key_identity(value):
    """Canonical comparison key; never derives a mode from a bare note."""
    value = value.strip().casefold().replace("\u266f", "#").replace("\u266d", "b")
    match = re.fullmatch(r"([a-g][#b]?)\s*(major|minor|maj|min|m)?", value)
    if not match:
        return None
    root, mode = match.groups()
    if root not in _PITCHES or mode is None:
        return None
    return _PITCHES[root] + ("MIN" if mode in {"minor", "min", "m"} else "MAJ")


def interpret_manual_tags(tags):
    """Interpret manual hierarchy semantics without flattening unrelated tag groups."""
    mapped = {}
    roles = []
    is_loop = False
    one_shot_eligible = True
    tags = sorted(set(tags))
    # A specific child refines its parent, rather than creating a second vote.
    most_specific = [tag for tag in tags if not any(other.startswith(tag + "|") for other in tags)]
    for tag in most_specific:
        parts = tag.split("|")
        if len(parts) < 2:
            continue
        group, category = (part.casefold() for part in parts[:2])
        sound_type = None
        if (group == "type" and category == "loop") or (
            group == "drums" and category == "drum loop"
        ) or (group == "sounds" and parts[-1].casefold() in {"loop", "loops"}):
            is_loop = True
            roles.append(tag)
        elif group == "type" and category == "one shot":
            roles.append(tag)
        elif (group == "type" and category in {"impulse response", "multisampled", "construction kit"}) or (
            group == "drums" and category == "drum kit"
        ):
            one_shot_eligible = False
            roles.append(tag)
        if group == "drums":
            sound_type = _DRUM_TYPES.get(category)
        elif group == "sounds":
            subtype = parts[2].casefold() if len(parts) > 2 else ""
            sound_type = _SOUND_SUBTYPES.get((category, subtype), _SOUND_TYPES.get(category))
            if not sound_type:
                sound_type = _LABELS.get(parts[-1].casefold())
        if sound_type:
            mapped.setdefault(sound_type, []).append(tag)
    alternatives = tuple(sorted(mapped))
    assignments = tuple(sorted(
        [tag for tags in mapped.values() for tag in tags] + roles
    ))
    return ManualTagEvidence(
        alternatives[0] if len(alternatives) == 1 else None, assignments, alternatives, is_loop, one_shot_eligible
    )


def one_shot_folder(folder):
    parts = tuple(re.split(r"[/\\]", folder))
    if parts[0].casefold() in {"shakers", "congas", "bongo"}:
        return ("Samples", "One-Shots", "Percussion", "Shakers")
    if len(parts) == 1 or parts[0].casefold() == "percussion":
        return ("Samples", "One-Shots", *parts)
    return parts


def suggested_folder(sound_type):
    return one_shot_folder(TYPE_TO_FOLDER[sound_type])


def planned_sound_types(folder, library_root):
    """Sound types a standard one-shot folder stands for; None for custom or catch-all folders."""
    try:
        relative = os.path.relpath(folder, library_root)
    except ValueError:
        return None
    parts = [part.casefold() for part in re.split(r"[/\\]", relative)]
    if len(parts) < 3 or parts[:2] != ["samples", "one-shots"]:
        return None
    types = frozenset(
        sound_type for sound_type, name in TYPE_TO_FOLDER.items() if name.casefold() == parts[2]
    )
    return types or None


def tag_disagreement(manual, planned_types, plan_is_loop):
    """Return the kind of clear disagreement between manual Live tags and the plan."""
    if not manual.assignments or not manual.one_shot_eligible:
        return None
    if plan_is_loop and any(tag.casefold() == "type|one shot" for tag in manual.assignments):
        return "one_shot"
    if manual.is_loop:
        return None if plan_is_loop else "loop"
    if plan_is_loop or not manual.alternatives or planned_types is None:
        return None
    return None if planned_types & set(manual.alternatives) else "type"


# The Live tag that says the same thing as a standard one-shot folder; only unambiguous folders.
TYPE_TO_LIVE_TAG = {
    "Kicks": "Drums|Kick", "Snares": "Drums|Snare", "Claps": "Drums|Clap",
    "Hi-Hats": "Drums|Hihat", "Cymbals": "Drums|Cymbal", "Toms": "Drums|Tom",
    "Percussion": "Drums|Percussion", "808 & Sub Bass": "Sounds|Bass|808 Bass",
    "Bass": "Sounds|Bass", "Keys & Piano": "Sounds|Piano & Keys",
    "Guitar & Bass Guitar": "Sounds|Guitar & Plucked", "Strings & Orchestral": "Sounds|Strings",
    "Bells & Mallets": "Sounds|Mallets", "Vocals": "Sounds|Voice",
    "Foley": "Sounds|Ambience & FX|Field & Foley",
    "Ambience & Textures": "Sounds|Ambience & FX|Atmosphere",
    "FX & Transitions": "Sounds|Ambience & FX|Sound FX",
}


def folder_live_tag(paths, library_root):
    """(folder, Live tag) when every path sits in the same standard one-shot type folder."""
    from sorter_engine import AUDIO_EXTS
    folders = set()
    for path in paths:
        if os.path.splitext(path)[1].lower() not in AUDIO_EXTS:
            return None
        try:
            parts = os.path.relpath(os.path.dirname(path), library_root).split(os.sep)
        except ValueError:
            return None
        folders.add(os.path.join(*parts[:3]))
    if len(folders) != 1:
        return None
    folder = folders.pop()
    types = planned_sound_types(os.path.join(library_root, folder), library_root)
    if not types or len(types) != 1:
        return None
    tag = TYPE_TO_LIVE_TAG.get(next(iter(types)))
    return (folder, tag) if tag else None


def tag_hold_record(source, manual, kind, planned_folder, library_root, *, in_place=False):
    try:
        planned = os.path.relpath(planned_folder, library_root)
    except ValueError:
        planned = planned_folder
    return {
        "source": source, "reason": "tags_disagree", "kind": kind, "in_place": bool(in_place),
        "live_tags": list(manual.assignments),
        "live_says": (
            "Loop" if kind == "loop" else "One-shot" if kind == "one_shot"
            else " or ".join(manual.alternatives)
        ),
        "planned_folder": planned,
    }


def describe_preview_evidence(record):
    proposal = record.get("tag_suggestion")
    if not proposal:
        return ""
    destination = proposal.get("destination")
    return (
        f"Manual Live tag suggestion: {destination or 'no single destination'}; "
        f"{proposal['status']}. Evidence: {', '.join(proposal['assignments'])}. "
        "Review only; the normal routing plan is unchanged."
    )
