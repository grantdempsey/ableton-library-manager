"""Generate local CLAP category references with the paired, pinned text encoder."""
import argparse
import hashlib
import json
from pathlib import Path


REVISION = "59c01294eefe1dec2978aebbd6494c7eb1def888"
DESCRIPTIONS = {
    "one-shot": {
        "Kicks": ["a kick drum hit", "a bass drum sample"],
        "Snares": ["a snare drum hit", "a snare drum sample"],
        "Claps": ["a hand clap", "a clapping percussion sample"],
        "Hi-Hats": ["a hi hat cymbal hit", "a closed or open hi hat sample"],
        "Cymbals & Crashes": ["a crash cymbal ringing", "a ride or splash cymbal hit"],
        "Toms": ["a tom drum hit", "a low or high tom drum sample"],
        "Percussion": ["a shaker or tambourine", "a conga or bongo percussion hit"],
        "808 Sub Bass": ["a deep electronic sub bass tone", "an 808 bass sound"],
        "Bass": ["an isolated synthesizer bass note", "an electronic bass sound"],
        "Melodic & Synth One-Shots": ["a synthesizer lead or pluck note", "a synthesizer pad chord"],
        "Vocals & Chants": ["a person singing a vocal note", "a spoken or shouted human voice"],
        "Sound FX": ["an electronic sound effect or transition sweep", "a cinematic impact sound effect"],
        "Cinematic & Ambience": ["an atmospheric ambient soundscape", "a cinematic drone texture"],
        "Nature": ["a natural field recording of birds or animals", "rain, wind or flowing water"],
        "Foley": ["a recording of footsteps or objects moving", "an everyday object making a noise"],
        "Keys & Piano": ["an isolated piano note or chord", "an electric piano or organ note"],
        "Guitar": ["an isolated acoustic guitar note", "an electric guitar or bass guitar note"],
        "Strings & Orchestral": ["a violin or cello note", "an orchestral string ensemble"],
        "Brass & Winds": ["a trumpet or trombone note", "a flute or saxophone note"],
        "Bells & Mallets": ["a bell or chime ringing", "a marimba, xylophone or vibraphone note"],
    },
    "loop": {
        "Drums & Percussion": ["a repeating drum beat", "a repeating percussion rhythm"],
        "Bass & Low End": ["a solo repeating bass line", "a repeating electronic bass riff"],
        "Melodic & Harmonic": ["a repeating instrumental melody", "a repeating musical chord progression"],
        "Vocals": ["a repeating sung vocal phrase", "a repeating spoken vocal phrase"],
        "FX, Texture & Ambience": ["a repeating sound effect texture", "an atmospheric ambient sound loop"],
    },
}


def generate(model_directory, output):
    import numpy as np
    import onnxruntime
    from tokenizers import Tokenizer

    directory = Path(model_directory)
    model = directory / "text.onnx"
    tokenizer_file = directory / "tokenizer.json"
    tokenizer = Tokenizer.from_file(str(tokenizer_file))
    tokenizer.enable_truncation(max_length=77)
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 2
    session = onnxruntime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    references = {}
    for kind, categories in DESCRIPTIONS.items():
        references[kind] = {}
        for label, descriptions in categories.items():
            prompts = [f"This is a sound of {description}." for description in descriptions]
            encoded = tokenizer.encode_batch(prompts)
            vectors = session.run(None, {
                "input_ids": np.array([item.ids for item in encoded], dtype=np.int64),
                "attention_mask": np.array([item.attention_mask for item in encoded], dtype=np.int64),
            })[0]
            references[kind][label] = {
                "prompts": prompts,
                "vectors": [[round(float(value), 8) for value in row] for row in vectors],
            }
    data = {
        "version": 1,
        "model_revision": REVISION,
        "audio_model_sha256": "8a0a1b9830c29ba5c6eafecbf9ea1d91b93da247b257d71831ff3b975a91e0c0",
        "text_model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "tokenizer_sha256": hashlib.sha256(tokenizer_file.read_bytes()).hexdigest(),
        "license": "Apache-2.0; see licenses/clap-model",
        "references": references,
    }
    Path(output).write_text(json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_directory", help="Folder containing the pinned text.onnx and tokenizer.json")
    parser.add_argument("output")
    arguments = parser.parse_args()
    generate(arguments.model_directory, arguments.output)
