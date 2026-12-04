from pathlib import Path
import sys

from PyInstaller.utils.hooks import get_module_file_attribute


module_dir = Path(get_module_file_attribute("sounddevice")).parent
library_dir = module_dir / "_sounddevice_data" / "portaudio-binaries"
suffix = ".dll" if sys.platform == "win32" else ".dylib"
binaries = [
    (str(path), str(library_dir.relative_to(module_dir)))
    for path in library_dir.glob("libportaudio*" + suffix)
    if "-asio" not in path.name
]
if not binaries:
    raise RuntimeError("The SoundDevice wheel's native PortAudio library is missing")
