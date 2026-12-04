"""Read which kind of rack a Live .adg preset holds so it can be filed where Live lists it."""

import gzip
import re
import zlib

DEFAULT_FOLDER = "Live Instrument Racks"
# Live's own User Library layout, so racks also appear under the matching browser category.
KIND_FOLDERS = {
    "InstrumentGroupDevice": ("Presets", "Instruments", "Instrument Rack"),
    "DrumGroupDevice": ("Presets", "Instruments", "Drum Rack"),
    "AudioEffectGroupDevice": ("Presets", "Audio Effects", "Audio Effect Rack"),
    "MidiEffectGroupDevice": ("Presets", "MIDI Effects", "MIDI Effect Rack"),
}
_HEAD_BYTES = 64 * 1024
_DEVICE = re.compile(rb"<(?:Device|GroupDevicePreset)>\s*<(\w+)|<Ableton\b[^>]*>\s*<(\w+GroupDevice)\b")


def rack_kind(path):
    """Return the rack device type stored in the file, or None when it cannot be read."""
    try:
        with gzip.open(path, "rb") as handle:
            head = handle.read(_HEAD_BYTES)
    except (OSError, EOFError, zlib.error):
        return None
    for match in _DEVICE.finditer(head):
        kind = (match.group(1) or match.group(2) or b"").decode("ascii", "ignore")
        if kind in KIND_FOLDERS:
            return kind
    return None


# What a rack is for, as a subfolder under its Live rack folder. Only one clear answer files it there.
INSTRUMENT_USES = {
    "Bass": ("bass", "808", "sub", "subs", "reese", "wub", "wobble"),
    "Leads": ("lead", "leads"),
    "Pads": ("pad", "pads"),
    "Keys & Piano": ("piano", "keys", "rhodes", "organ", "epiano"),
    "Plucks & Arps": ("pluck", "plucks", "arp", "arps", "seq", "sequence"),
    "Guitar": ("guitar", "guit"),
    "Strings & Orchestral": ("strings", "string", "orchestral", "violin", "cello"),
    "Brass & Winds": ("brass", "horn", "horns", "flute", "sax", "woodwind"),
    "Bells & Mallets": ("bell", "bells", "mallet", "mallets", "marimba", "vibraphone"),
    "Vocals": ("vocal", "vocals", "vox", "choir"),
    "Drums & Percussion": ("kick", "snare", "clap", "hat", "hats", "perc", "drum", "drums", "tom"),
    "FX & Textures": ("fx", "sfx", "texture", "textures", "noise", "riser", "sweep", "sweeps", "ambience"),
}
EFFECT_USES = {
    "Drums": (
        "drum", "drums", "drumkit", "kick", "kicks", "snare", "snares", "clap", "claps",
        "hat", "hats", "perc", "ride", "rides", "cymbal", "top loop",
    ),
    "Bass": ("bass", "sub", "808"),
    "Vocals": ("vox", "vocal", "vocals", "voice"),
    "Synths & Instruments": (
        "synth", "lead", "pluck", "pad", "chords", "arp", "piano", "keys", "guitar", "guit",
        "strings", "inst",
    ),
    "Mixing & Mastering": (
        "studio", "buss", "bus", "master", "mastering", "mix", "mixing", "stereo", "sidechain",
        "multiband", "limiter", "limiting", "glue", "dynamics", "compression", "compressor",
    ),
    "Reverb & Delay": ("reverb", "verb", "delay", "delays", "echo"),
    "Distortion & Saturation": (
        "distortion", "distort", "saturation", "saturate", "saturator", "overdrive", "bitcrush",
        "crusher", "fuzz",
    ),
    "Filter & Modulation": ("filter", "filterbank", "chorus", "phaser", "flanger", "panner", "lfo"),
}
_USES_BY_KIND = {"InstrumentGroupDevice": INSTRUMENT_USES, "AudioEffectGroupDevice": EFFECT_USES}
# Live 12 "Sounds|..." categories, mapped onto the instrument rack uses above.
_SOUND_TAG_USES = {
    "bass": "Bass", "lead": "Leads", "synth lead": "Leads", "pad": "Pads",
    "piano & keys": "Keys & Piano", "synth keys": "Keys & Piano",
    "guitar & plucked": "Guitar", "synth plucked": "Plucks & Arps", "synth rhythmic": "Plucks & Arps",
    "strings": "Strings & Orchestral", "brass": "Brass & Winds", "woodwind": "Brass & Winds",
    "winds": "Brass & Winds", "mallets": "Bells & Mallets", "voice": "Vocals", "voices": "Vocals",
    "percussive": "Drums & Percussion", "drums": "Drums & Percussion",
    "ambience & fx": "FX & Textures", "effects": "FX & Textures",
}


def _words(text):
    text = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", text)
    return f" {re.sub(r'[^a-z0-9]+', ' ', text.casefold()).strip()} "


def _matching_uses(text, uses):
    words = _words(text)
    return {use for use, hints in uses.items() if any(f" {hint} " in words for hint in hints)}


def tag_uses(tags):
    """Instrument rack uses named by Live 'Sounds' tags; the most specific tag wins."""
    found = set()
    for tag in tags:
        parts = [part.strip().casefold() for part in tag.split("|")]
        if len(parts) < 2 or parts[0] != "sounds":
            continue
        use = None
        for part in reversed(parts[1:]):
            use = _SOUND_TAG_USES.get(part)
            if use:
                break
        if use:
            found.add(use)
    return found


def rack_use(kind, name, tags=()):
    """Return (use folder or None, why) for a rack; any disagreement leaves it unfiled."""
    uses = _USES_BY_KIND.get(kind)
    if not uses:
        return None, ""
    stem = name.rsplit(".", 1)[0]
    tagged = tag_uses(tags) if kind == "InstrumentGroupDevice" else set()
    # An author's leading label ("VOX - Delay ...") says what the rack is for.
    prefix, separator, _rest = stem.partition(" - ")
    named = _matching_uses(prefix, uses) if separator else set()
    if len(named) != 1:
        named = _matching_uses(stem, uses)
    if len(tagged) > 1:
        return None, "Live tags name more than one use"
    if tagged and named and tagged != named:
        return None, "Live tags disagree with the name"
    if tagged:
        return next(iter(tagged)), "Live tags"
    if len(named) == 1:
        return next(iter(named)), "name"
    return None, "name names more than one use" if named else ""
