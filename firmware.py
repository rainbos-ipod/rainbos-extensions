"""Where the extensions find the RainbOS firmware repository, whose core/build_ext.py builds them against its sdk/.

RAINBOS_FIRMWARE names the firmware repository; by default it is rainbos-4g beside this repository. Importing this
puts the firmware's core/ on sys.path, so a test can import paths, test_e2e and the other core test modules.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIRMWARE = Path(os.environ.get("RAINBOS_FIRMWARE", ROOT.parent / "rainbos-4g")).expanduser().resolve()
CORE = FIRMWARE / "core"

if not (CORE / "build_ext.py").exists():
    sys.exit(f"{FIRMWARE} is not the RainbOS firmware repository; name it with RAINBOS_FIRMWARE")
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
