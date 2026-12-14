"""Where the extensions find the RainbOS firmware repository and the shared tools that build them against its sdk/.

RAINBOS_MODEL names the model, by its id in rainbos-tools' models.py; by default it is ipod-4g-mono. The model's
firmware repository is the one its variable in models.py names (RAINBOS_FIRMWARE for the 4G mono, RAINBOS_3G_FIRMWARE
for the 3G), or else the repository of its name beside this one, such as rainbos-4g. RAINBOS_TOOLS names
rainbos-tools, whose build_ext.py builds an extension and whose testlib builds the test disks; by default it is
rainbos-tools beside this repository. Importing this puts the firmware's core/ and rainbos-tools on sys.path, so a
test can import paths, test_e2e and the other core test modules, and build_ext, and it sets RAINBOS_TOOLS so the
firmware's paths.py and core/build.py use the same rainbos-tools.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOOLS = Path(os.environ.get("RAINBOS_TOOLS", ROOT.parent / "rainbos-tools")).expanduser().resolve()
if not (TOOLS / "build_ext.py").exists():
    sys.exit(f"{TOOLS} is not rainbos-tools: check out https://github.com/rainbos-ipod/rainbos-tools beside this "
             "repository, or name it with RAINBOS_TOOLS")
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
from models import MODELS  # noqa: E402

# The model these extensions build and run for, by its id in rainbos-tools' models.py.
MODEL = os.environ.get("RAINBOS_MODEL", "ipod-4g-mono")
if MODEL not in MODELS:
    sys.exit(f"RAINBOS_MODEL is {MODEL!r}, not one of {', '.join(MODELS)}")
FIRMWARE = Path(os.environ.get(MODELS[MODEL].variable, ROOT.parent / MODELS[MODEL].firmware)).expanduser().resolve()
CORE = FIRMWARE / "core"
# The extension builder's command after the interpreter: run(sys.executable, *BUILD_EXT, "--stock", ..., FOLDER).
BUILD_EXT = (TOOLS / "build_ext.py", "--model", MODEL, "--firmware", FIRMWARE)

if not (CORE / "build.py").exists() or not (FIRMWARE / "sdk" / "apple.ld").exists():
    sys.exit(f"{FIRMWARE} is not {MODELS[MODEL].firmware}, the firmware repository for {MODEL}; name it with "
             f"{MODELS[MODEL].variable}")
os.environ["RAINBOS_TOOLS"] = str(TOOLS)
for path in (TOOLS, CORE):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
