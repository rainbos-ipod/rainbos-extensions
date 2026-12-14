"""What differs between models where an extension's test builds a firmware area and boots it in rainbow-emu.

firmware.py picks the model, by RAINBOS_MODEL. A test imports this after firmware and uses it for the parts that
differ: the files a run needs, the area with the core, rainbow-emu's options and the screen's height. The 4G mono's
area comes from the installer's command line, as before; the mini 2G's from rainbos-mini's core/area.py, until the
installer has the mini's model entry (ticket 0184); the 4G Color's from rainbos-color's core/area.py, until ticket
0186.
"""

import json
import sys

from firmware import CORE, MODEL
from paths import EMU, STOCK, TESTLIB
from test_e2e import run

FOUR_G = MODEL == "ipod-4g-mono"
COLOR = MODEL == "ipod-4g-color"
if FOUR_G:
    from paths import INSTALLER
    from test_e2e import AREA_BYTES
    NEEDS = (STOCK, EMU, INSTALLER, TESTLIB)
    # rainbow-emu's options: the 4G mono's board revision.
    EMU_ARGS = ("--board", "0x50013")
    SCREEN = range(128)
elif COLOR:
    import area as color_area
    from test_e2e import AREA_BYTES
    NEEDS = (STOCK, EMU, TESTLIB)
    EMU_ARGS = ("--model", "color")
    SCREEN = range(176)
else:
    import area as mini_area
    from paths import EMU_MODEL
    NEEDS = (STOCK, EMU, TESTLIB)
    EMU_ARGS = EMU_MODEL
    SCREEN = range(110)

# Whether the model's core plays the last slot of each WAV track, which Apple's WAV decoder drops: RainbOS 4G's WAV
# fix (ticket 0077), in its core/build.py as WAV_FIXES, which the 4G Color's core has had since ticket 0235.
import build as core_build  # noqa: E402
WAV_FIX = hasattr(core_build, "WAV_FIXES")


def build_area(work):
    """Builds the core into work/core and writes work/area.bin, Apple's firmware with the core. Returns its path."""
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", work / "core")
    core = work / "core/rainbos-core.json"
    out = work / "area.bin"
    if COLOR:
        out.write_bytes(color_area.build_area(STOCK.read_bytes(), [json.loads(core.read_text())], AREA_BYTES))
        return out
    if not FOUR_G:
        out.write_bytes(mini_area.from_files(STOCK, core))
        return out
    stock_area = work / "stock-area.bin"
    stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
    base = work / "base.bin"
    for p in (base, base.with_name(base.name + ".json")):
        p.unlink(missing_ok=True)
    run(INSTALLER, "backup", "--file", stock_area, "--out", base)
    run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", core, "--out", out)
    return out
