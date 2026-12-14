"""Where the extensions find the RainbOS firmware repository and the shared tools that build them against its sdk/.

RAINBOS_FIRMWARE names the firmware repository; by default it is rainbos-4g beside this repository. RAINBOS_TOOLS
names rainbos-tools, whose build_ext.py builds an extension and whose testlib builds the test disks; by default it is
rainbos-tools beside this repository. Importing this puts the firmware's core/ and rainbos-tools on sys.path, so a
test can import paths, test_e2e and the other core test modules, and build_ext, and it sets RAINBOS_TOOLS so the
firmware's paths.py and core/build.py use the same rainbos-tools.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIRMWARE = Path(os.environ.get("RAINBOS_FIRMWARE", ROOT.parent / "rainbos-4g")).expanduser().resolve()
CORE = FIRMWARE / "core"
TOOLS = Path(os.environ.get("RAINBOS_TOOLS", ROOT.parent / "rainbos-tools")).expanduser().resolve()
# The model these extensions build for, by its id in rainbos-tools' models.py.
MODEL = "ipod-4g-mono"
# The extension builder's command after the interpreter: run(sys.executable, *BUILD_EXT, "--stock", ..., FOLDER).
BUILD_EXT = (TOOLS / "build_ext.py", "--model", MODEL, "--firmware", FIRMWARE)

if not (CORE / "build.py").exists() or not (FIRMWARE / "sdk" / "apple.ld").exists():
    sys.exit(f"{FIRMWARE} is not the RainbOS firmware repository; name it with RAINBOS_FIRMWARE")
if not (TOOLS / "build_ext.py").exists():
    sys.exit(f"{TOOLS} is not rainbos-tools: check out https://github.com/rainbos-ipod/rainbos-tools beside this "
             "repository, or name it with RAINBOS_TOOLS")
os.environ["RAINBOS_TOOLS"] = str(TOOLS)
for path in (TOOLS, CORE):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
